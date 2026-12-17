"""Evidence Verification Engine, reranker, evidence selection and verified-answer persistence.

Adversarial cases: fabricated numbers behind valid citations, citations that do not support the
claim, misquotes, dropped qualifiers, uncited conclusions, conflicting papers, abstract-only sources
used for method detail, and papers omitted by the context budget. No network calls."""
import uuid
from typing import Any

import pytest
from sqlalchemy import select, text

from app.api.auth import apply_rls_context
from app.models.intelligence import DocumentChunk
from app.services.ai.errors import AIQuotaError
from app.services.ai.providers import FailoverChatProvider, last_chat_model, set_providers
from app.services.evidence import select_evidence
from app.services.rerank import LocalReranker
from app.services.research import build_sources_block, validate_output
from app.services.retrieval import Evidence
from app.services.vector_store import PgVectorStore
from app.services.verification import extract_claims, find_contradictions, verify_answer
from tests.test_intelligence import FakeChat, FakeEmbeddings, build_topic_paper, process

DOC_A, DOC_B = uuid.uuid4(), uuid.uuid4()
SLEEP = (
    "Participants who slept eight hours recalled 23% more words than the sleep-deprived group (n = 48). "
    "These results suggest that sleep may support memory consolidation in adolescents."
)
SHIFT = "Night-shift work did not reduce recall accuracy among hospital staff in our sample of 120 nurses."
SHIFT_OPPOSITE = "Night-shift work reduced recall accuracy among hospital staff in the sample of nurses."


def ev(content: str, document_id: uuid.UUID = DOC_A, title: str = "Sleep paper", **extra: Any) -> Evidence:
    return Evidence(
        chunk_id=uuid.uuid4(), document_id=document_id, document_title=title, filename="p.pdf",
        page_start=3, page_end=3, section_kind="results", heading="Results", content=content, score=0.5, **extra,
    )


class Verifier:
    """Fake second-model verifier returning fixed verdicts per claim number."""

    model = "fake-verifier"

    def __init__(self, verdicts: dict[int, str] | None = None, default: str = "supported") -> None:
        self.verdicts, self.default, self.calls = verdicts or {}, default, 0

    def complete_json(self, system: str, user: str, max_tokens: int = 3000, schema: dict | None = None) -> dict:
        self.calls += 1
        numbers = [int(line.split(":")[0][1:]) for line in user.split("Claims:\n")[1].splitlines() if line.startswith("C")]
        return {"results": [{"claim": n, "status": self.verdicts.get(n, self.default), "reason": "fake"} for n in numbers]}


@pytest.fixture(autouse=True)
def reset_providers():
    set_providers()
    yield
    set_providers()


def run(answer: str, labelled: dict[str, Evidence], verifier: Verifier | None = None, claims=None):
    if verifier:
        set_providers(chat=FakeChat(), verifier=verifier)
    return verify_answer(answer, claims, labelled, build_sources_block(labelled))


def status_of(result, fragment: str) -> str:
    return next(c.status for c in result.claims if fragment in c.text)


# Claim extraction

def test_claims_are_sentence_level_with_their_own_citations():
    claims = extract_claims(
        "## Findings\n- Sleep improved recall by 23% [S1]. Shift work did not reduce accuracy [S2].\n"
        "Interpretation: sleep may matter more than schedule.\nHypothesis: longer sleep improves recall.\n"
        "The passages do not report the dataset size.\nSleep cures insomnia in every adult.",
        [{"text": "Sleep cures insomnia in every adult.", "type": "interpretation"}],
    )
    assert [c.citations for c in claims] == [["S1"], ["S2"], [], [], [], []]
    # The last sentence is uncited and unlabelled: the model calling it "interpretation" does not exempt it.
    assert [c.claim_type for c in claims] == ["finding", "finding", "interpretation", "hypothesis", "evidence_gap", "finding"]


def test_marker_after_full_stop_belongs_to_previous_sentence():
    claims = extract_claims("Sleep improved recall in adolescents. [S1] Exercise helped older adults [S2].", None)
    assert claims[0].citations == ["S1"] and claims[1].citations == ["S2"]


# Adversarial verification

def test_supported_claim_passes_with_semantic_and_deterministic_agreement():
    result = run("Participants who slept eight hours recalled 23% more words [S1].", {"S1": ev(SLEEP)}, Verifier())
    assert status_of(result, "recalled 23%") == "supported"
    assert result.summary["method"] == "deterministic+semantic"


def test_fabricated_percentage_with_valid_citation_is_unsupported_even_if_verifier_agrees():
    result = run("Sleeping eight hours improved recall by 41% [S1].", {"S1": ev(SLEEP)}, Verifier(default="supported"))
    claim = result.claims[0]
    assert claim.status == "unsupported" and "41" in claim.checks["numbers"]["missing_from_sources"]
    assert "(⚠ not supported by the cited sources)" in result.verified_markdown


def test_real_citation_that_does_not_support_the_claim():
    labelled = {"S1": ev(SLEEP)}
    result = run("Exercise lowers blood pressure in older adults [S1].", labelled, Verifier(default="unsupported"))
    assert result.claims[0].status == "unsupported"
    # Without a semantic verifier the same claim is never marked supported.
    set_providers()
    assert run("Exercise lowers blood pressure in older adults [S1].", labelled).claims[0].status == "uncertain"


def test_incorrect_quotation_is_rejected_and_correct_quote_accepted():
    bad = run('The authors wrote that "sleep guarantees memory consolidation" [S1].', {"S1": ev(SLEEP)}, Verifier())
    assert bad.claims[0].status == "unsupported" and bad.claims[0].checks["quotes"]["not_found"]
    good = run('The authors wrote that "sleep may support memory consolidation" [S1].', {"S1": ev(SLEEP)}, Verifier())
    assert good.claims[0].status == "supported" and good.claims[0].checks["quotes"]["checked"] == 1


def test_missing_qualifier_overstated_claim_is_only_partially_supported():
    result = run("Sleep proves memory consolidation in adolescents [S1].", {"S1": ev(SLEEP)}, Verifier(default="supported"))
    assert result.claims[0].checks["overstated"] is True
    assert result.claims[0].status == "partially_supported"


def test_uncited_conclusion_is_unsupported_and_interpretation_is_labelled():
    result = run(
        "Sleep deprivation causes long-term dementia in teenagers.\nInterpretation: schools could start later.",
        {"S1": ev(SLEEP)},
        Verifier(),
    )
    assert status_of(result, "dementia") == "unsupported"
    assert status_of(result, "schools") == "not_applicable"


def test_negated_evidence_contradicts_claim():
    result = run("Night-shift work reduced recall accuracy among hospital staff [S1].", {"S1": ev(SHIFT, DOC_B)})
    assert result.claims[0].checks["negation_mismatch"] is True
    assert result.claims[0].status == "contradicted"


def test_conflicting_findings_across_papers_are_detected():
    labelled = {"S1": ev(SHIFT, DOC_A, "Paper A"), "S2": ev(SHIFT_OPPOSITE, DOC_B, "Paper B")}
    found = find_contradictions(labelled)
    assert found and found[0]["sources"] == ["S1", "S2"] and found[0]["kind"] == "polarity"
    # Same-paper sentences are never reported as cross-paper contradictions.
    assert find_contradictions({"S1": ev(SHIFT, DOC_A), "S2": ev(SHIFT_OPPOSITE, DOC_A)}) == []


def test_abstract_only_source_cannot_support_method_detail():
    abstract = ev(SLEEP, source_type="external_abstract", extraction_method="abstract")
    result = run("The sample included n = 48 participants who slept eight hours [S1].", {"S1": abstract}, Verifier())
    assert result.claims[0].checks["abstract_only_detail"] is True
    assert result.claims[0].status == "partially_supported"


def test_verification_failure_of_model_degrades_to_deterministic_unverified():
    set_providers(chat=FakeChat(), verifier=FakeChat(error=AIQuotaError()))
    result = verify_answer("Participants recalled 23% more words [S1].", None, {"S1": ev(SLEEP)}, "<sources/>")
    assert result.summary["method"] == "deterministic" and result.claims[0].status == "uncertain"


def test_validate_output_marks_sufficiency_only_with_verified_support():
    labelled = {"S1": ev(SLEEP)}
    set_providers(chat=FakeChat(), verifier=Verifier(default="unsupported"))
    rejected = validate_output({"answer_markdown": "Sleep raised recall by 23% in adults [S1].", "evidence_sufficient": True}, labelled, "s")
    assert rejected.evidence_sufficient is False and any("failed verification" in x for x in rejected.limitations)
    set_providers(chat=FakeChat(), verifier=Verifier())
    accepted = validate_output({"answer_markdown": "Participants recalled 23% more words [S1].", "evidence_sufficient": True}, labelled, "s")
    assert accepted.evidence_sufficient is True


# Reranker and evidence selection

def test_reranker_and_threshold_drop_irrelevant_nearest_neighbours():
    relevant = ev(SLEEP, semantic_score=0.78)
    unrelated = ev("Tungsten melts at very high temperatures in furnaces.", DOC_B, "Metals", semantic_score=0.52)
    ranked = LocalReranker().rerank("Does sleep improve memory consolidation?", [unrelated, relevant])
    assert ranked[0].chunk_id == relevant.chunk_id
    selection = select_evidence(ranked, {DOC_A: "Sleep paper", DOC_B: "Metals"})
    assert [e.chunk_id for e in selection.selected] == [relevant.chunk_id]
    assert selection.excluded_papers == [
        {"document_id": str(DOC_B), "document_title": "Metals", "reason": "no passage met the relevance threshold"}
    ]


def test_context_budget_omission_is_disclosed_not_silent():
    big = [ev("x " * 1500 + f"sleep {i}", uuid.uuid4(), f"Paper {i}") for i in range(4)]
    titles = {e.document_id: e.document_title for e in big}
    selection = select_evidence(big, titles, char_budget=7000, min_relevance=None)
    assert len(selection.selected) == 2
    reasons = {p["document_title"]: p["reason"] for p in selection.excluded_papers}
    assert reasons == {"Paper 2": "relevant passages excluded by the context budget", "Paper 3": "relevant passages excluded by the context budget"}


def test_passages_are_never_truncated_in_the_prompt():
    long_passage = "word " * 700 + "FINAL-QUALIFIER only in adolescents."
    assert "FINAL-QUALIFIER only in adolescents." in build_sources_block({"S1": ev(long_passage)})


def test_failover_discloses_which_model_answered():
    ok = FakeChat(response={"answer_markdown": "x"})
    FailoverChatProvider([FakeChat(error=AIQuotaError()), ok]).complete_json("s", "u")
    assert last_chat_model() == ("fake-chat", True)


# Database: embedding-model isolation and persisted verified answers

@pytest.fixture
def alice(make_user):
    return make_user()


@pytest.fixture
def bob(make_user):
    return make_user()


def test_vector_search_never_mixes_embedding_models(db_session, alice):
    document_id = process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    apply_rls_context(db_session, alice)
    chunks = list(db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document_id)))
    store = PgVectorStore(db_session)
    vectors = FakeEmbeddings().embed([c.content for c in chunks])
    store.upsert(alice.id, {chunks[0].id: vectors[0]}, "model-old")
    store.upsert(alice.id, {c.id: v for c, v in zip(chunks[1:], vectors[1:])}, "model-new")
    query = vectors[0]
    new = {c.chunk_id for c in store.search(alice.id, query, [document_id], 50, "model-new")}
    old = {c.chunk_id for c in store.search(alice.id, query, [document_id], 50, "model-old")}
    assert chunks[0].id not in new and old == {chunks[0].id}
    assert set(store.similarities(alice.id, query, [chunks[0].id], "model-new")) == set()


def test_answers_are_persisted_with_claims_and_isolated(client_for, db_session, alice, bob):
    process(db_session, alice, build_topic_paper("Sleep and Memory", "sleep"))
    set_providers(
        chat=FakeChat(response={
            "answer_markdown": "Our results show that sleep strongly predicts performance [S1]. Sleep raises IQ by 30% [S1].",
            "evidence_sufficient": True,
        }),
        verifier=Verifier(),
    )
    client = client_for(alice)
    answer = client.post("/api/ai/ask", json={"question": "Does sleep predict performance?"}).json()
    statuses = [c["status"] for c in answer["claims"]]
    assert statuses == ["supported", "unsupported"]  # fabricated 30% rejected despite the verifier
    stored = client.get(f"/api/answers/{answer['answer_id']}").json()
    assert [c["status"] for c in stored["claims"]] == statuses
    assert stored["evidence"][0]["content"] and stored["verification_summary"]["method"] == "deterministic+semantic"
    assert [a["id"] for a in client.get("/api/answers").json()] == [answer["answer_id"]]
    assert client_for(bob).get(f"/api/answers/{answer['answer_id']}").status_code == 404
    assert client_for(bob).get("/api/answers").json() == []
    assert client.delete(f"/api/answers/{answer['answer_id']}").status_code == 204
    db_session.execute(text("RESET ROLE"))
    remaining = db_session.execute(text("SELECT count(*) FROM public.answer_claims WHERE answer_id = :id"), {"id": answer["answer_id"]}).scalar()
    assert remaining == 0


# Regressions found by real-paper evaluation (texts taken from the evaluated open-access papers)

def test_clause_level_polarity_does_not_flag_but_not_constructions():
    from app.services.verification import polarity_mismatch

    src = "Sleep deprivation, compared with full night sleep, impaired emotional working memory accuracy, but not reaction times."
    assert not polarity_mismatch("Full-night sleep deprivation also impairs emotional working memory accuracy.", src)
    assert polarity_mismatch("Sleep deprivation did not impair emotional working memory accuracy.", src)
    src2 = "The sleep-deprived participants, but not the controls, responded faster to positive than to negative pictures."
    assert not polarity_mismatch("Sleep-deprived participants responded faster to positive than to negative pictures.", src2)
    src3 = "Results showed neither type of sleep deprivation reduced visual working memory capacity."
    assert not polarity_mismatch("Neither TSD nor PSD reduces visual working memory capacity.", src3)


def test_sentence_splitter_keeps_abbreviations_and_skips_lead_ins():
    claims = extract_claims(
        "Several studies report slower responses:\n"
        "Durations differed (e.g. 1 night vs. 4 nights of restriction) across the studies [S1].",
    )
    assert [c.text for c in claims] == ["Durations differed (e.g. 1 night vs. 4 nights of restriction) across the studies [S1]."]


def test_numbers_attached_to_labels_in_sources_are_found():
    labelled = {"S1": ev("Thirty-two young males were divided into 4 groups, control, SD21 h, SD45 h and SD69 h.")}
    result = verify_answer("Groups were deprived for 21, 45 and 69 hours [S1].", [], labelled, "", )
    assert result.claims[0].checks["numbers"]["missing_from_sources"] == []


def test_significance_claim_contradicted_by_same_paper_beyond_cited_passages():
    table = ev("TABLE 1 Performance data at baseline and after 36 h-TSD. Mean Reaction time (ms) 507.26 (82.04) 542.77 (103.73)")
    other = {"content": "The mean reaction time was longer in the 36 h-TSD state than at baseline with a trend to increase "
                        "[F(1,13) = 2.563, P = 0.133] but without significant differences.",
             "page_start": 4, "page_end": 4, "document_id": DOC_A}
    answer = "The mean reaction time increased significantly from a baseline of 507.26 ms to 542.77 ms after 36 h of TSD [S1]."
    set_providers(verifier=Verifier())  # the real failure: the second model called this 'supported'
    assert verify_answer(answer, [], {"S1": table}, "").claims[0].status == "supported"
    result = verify_answer(answer, [], {"S1": table}, "", counter_lookup=lambda docs: [other])
    claim = result.claims[0]
    assert claim.status in ("uncertain", "contradicted") and "non-significant" in claim.reason
    assert claim.checks["null_result_counter_evidence"]["page_start"] == 4
    # Without counter-evidence the deterministic result is unchanged (no false alarm on other measures).
    unrelated = {**other, "content": "P2 latency did not differ between sessions."}
    assert "null_result_counter_evidence" not in verify_answer(answer, [], {"S1": table}, "", counter_lookup=lambda d: [unrelated]).claims[0].checks


def test_polarity_ignores_aim_sentences_when_a_finding_sentence_agrees():
    passage = ("The aim of this study was to examine the effects of one night of total sleep deprivation and 4 nights of "
               "partial sleep deprivation on visual working memory capacity. Results showed neither type of sleep "
               "deprivation reduced visual working memory capacity.")
    result = verify_answer("Neither one night of total sleep deprivation nor 4 nights of partial sleep deprivation reduces "
                           "visual working memory capacity [S1].", [], {"S1": ev(passage)}, "")
    assert result.claims[0].checks["negation_mismatch"] is False


def test_leading_decimal_p_values_match():
    result = verify_answer("Median reaction time was impaired (p < 0.001) [S1].", [],
                           {"S1": ev("Both measures did show significant impairments (median RT: p<.001).")}, "")
    assert result.claims[0].checks["numbers"]["missing_from_sources"] == []
