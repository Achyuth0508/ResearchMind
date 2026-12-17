"""Permanent regression evaluation on a real paper (Peng et al. 2023, CC BY) with manually labelled
supporting passages for the eight questions of the independent evaluation.

Offline and deterministic: real PDF → real extraction/sections/chunking → keyword retrieval in Postgres
(rolled back) and the local reranker. No AI provider is called; the live counterpart is
`evaluation/run_peng2023_eval.py`. Thresholds are the measured values after the fix, so any
regression in section detection, query decomposition, reranking or selection fails here.
"""
from __future__ import annotations

import uuid
from dataclasses import replace

import pytest
from sqlalchemy import select

from app.api.auth import apply_rls_context
from app.models.intelligence import DocumentChunk
from app.services.evidence import gather_question_evidence, select_evidence, select_for_questions
from app.services.pdf.pipeline import process_pdf
from app.services.query import split_questions
from app.services.rerank import LocalReranker, content_terms
from app.services.retrieval import Evidence
from app.services.statistics import find_statistical_conflicts, abbreviations
from app.services.verification import claim_category, verify_answer
from tests.eval_support import combined_request, load_eval, score_retrieval
from tests.test_intelligence import process
from tests.test_verification import Verifier
from app.services.ai.providers import set_providers

DATA = load_eval()
QUESTIONS = {q["id"]: q for q in DATA["questions"]}


@pytest.fixture(scope="module")
def processed():
    return process_pdf(DATA["pdf_bytes"])


@pytest.fixture(autouse=True)
def reset_providers():
    set_providers()
    yield
    set_providers()


def _evidence(processed, doc_id=None) -> list[Evidence]:
    doc_id = doc_id or uuid.uuid4()
    return [
        Evidence(chunk_id=uuid.uuid4(), document_id=doc_id, document_title=DATA["paper"]["title"], filename="peng.pdf",
                 page_start=c.page_start, page_end=c.page_end, section_kind=c.section_kind, heading=c.heading,
                 content=c.content, score=0.0, source_type="upload")
        for c in processed.chunks
    ]


def _find(evidence: list[Evidence], anchor: str) -> Evidence:
    return next(e for e in evidence if " ".join(anchor.split()).lower() in " ".join(e.content.split()).lower())


# Document structure

def test_sections_of_a_journal_layout_are_classified(processed):
    kinds = {s.heading: s.kind for s in processed.sections if s.heading}
    assert kinds["Abstract"] == "abstract"  # structured abstract without an 'Abstract' heading
    assert processed.abstract and processed.abstract.startswith("Introduction:")
    for heading in ("2.3. Experimental procedures", "2.4. EEG recordings", "2.5. Data analysis",
                    "2.6. Statistical analysis of data from the NS", "2.7. Statistical analysis of data from the SD"):
        assert kinds[heading] == "methods", heading
    for heading in ("3.1.1. Behavioral performance", "3.2.2. The N2 component", "3.2.3. The P3 component"):
        assert kinds[heading] == "results", heading
    assert kinds["4. Discussion"] == "discussion" and kinds["5. Conclusion"] == "conclusion"


def test_statistical_passages_are_indexed_with_their_section_and_page(processed):
    ev = _evidence(processed)
    n2 = _find(ev, "showed a decreasing trend after the 8 h RS (p = 0.11)")
    assert (n2.section_kind, n2.page_start) == ("results", 6)
    participants = _find(ev, "The present study included 42 healthy male college students")
    assert participants.section_kind == "methods"


def test_short_identifiers_are_matchable_terms():
    assert {"n2", "p3", "rs", "tsd"} <= content_terms("N2 latency and P3 amplitude after RS following TSD")


# Query decomposition

def test_the_evaluators_combined_message_splits_into_its_eight_questions():
    parts = split_questions(combined_request(DATA))
    assert len(parts) == 8
    for part, item in zip(parts, DATA["questions"]):
        assert item["question"][:40] in part


def test_a_single_question_is_not_split():
    q = QUESTIONS["Q4"]["question"]
    assert split_questions(q) == [q]


# Retrieval recall / precision (labelled)

def test_each_question_alone_retrieves_its_required_evidence_offline(processed):
    """Reranker + selection over every chunk (keyword-free, no embeddings): isolates ranking quality."""
    evidence = _evidence(processed)
    scores = []
    for item in DATA["questions"]:
        selection, _ = select_for_questions(
            [item["question"]], lambda q, _v: LocalReranker().rerank(q, evidence), {evidence[0].document_id: "Peng"}, 1
        )
        scores.append(score_retrieval(item, [(e.content, e.page_start, e.page_end) for e in selection.selected]))
    missing = {s.question: s.missing for s in scores if s.missing}
    assert not missing, missing
    assert sum(s.precision for s in scores) / len(scores) >= 0.25


def test_combined_request_offline_gives_every_question_its_evidence(processed):
    evidence = _evidence(processed)
    selection, _ = select_for_questions(
        split_questions(combined_request(DATA)), lambda q, _v: LocalReranker().rerank(q, evidence),
        {evidence[0].document_id: "Peng"}, 1,
    )
    merged = [(e.content, e.page_start, e.page_end) for e in selection.selected]
    missing = {i["id"]: score_retrieval(i, merged).missing for i in DATA["questions"] if score_retrieval(i, merged).missing}
    assert not missing, missing


def test_combined_request_retrieves_evidence_for_every_question(db_session, make_user):
    """The evaluator's exact failure: one message with eight questions over one paper (keyword mode)."""
    user = make_user()
    document_id = process(db_session, user, DATA["pdf_bytes"], filename="peng2023.pdf")
    apply_rls_context(db_session, user)
    questions = split_questions(combined_request(DATA))
    selection, diagnostics = gather_question_evidence(
        db_session, user.id, questions, [document_id], {document_id: DATA["paper"]["title"]}
    )
    merged = [(e.content, e.page_start, e.page_end) for e in selection.selected]
    scores = {item["id"]: score_retrieval(item, merged) for item in DATA["questions"]}
    recall = sum(s.recall for s in scores.values()) / len(scores)
    assert recall == 1.0, {k: s.missing for k, s in scores.items() if s.missing}
    assert len(selection.selected) > 10  # the old per-paper cap allowed 4 passages for all eight questions
    assert len(diagnostics) == 8 and all(d["selected_chunk_ids"] for d in diagnostics)


def test_old_single_pass_retrieval_misses_what_the_evaluator_reported(db_session, make_user):
    """Documents the original failure mode so the comparison in EVALUATION_REPORT.md stays reproducible."""
    from app.services.retrieval import retrieve_candidates

    user = make_user()
    document_id = process(db_session, user, DATA["pdf_bytes"], filename="peng2023.pdf")
    apply_rls_context(db_session, user)
    _, ranked = retrieve_candidates(db_session, user.id, combined_request(DATA), [document_id], limit=30)
    old = select_evidence(ranked, {document_id: "Peng"}, max_passages=10, per_document=4)
    merged = [(e.content, e.page_start, e.page_end) for e in old.selected]
    recall = sum(score_retrieval(item, merged).recall for item in DATA["questions"]) / len(DATA["questions"])
    assert len(old.selected) == 4 and recall < 0.6


# Statistical interpretation and source consistency

def _lookup(evidence: list[Evidence]):
    def lookup(_docs):
        return [{"chunk_id": str(e.chunk_id), "content": e.content, "page_start": e.page_start, "page_end": e.page_end,
                 "document_id": e.document_id, "section_kind": e.section_kind} for e in evidence]
    return lookup


def test_discussion_claim_of_significant_n2_decrease_is_flagged_as_source_inconsistency(processed):
    evidence = _evidence(processed)
    discussion = _find(evidence, "induced a significant decrease in N2 latency and a significant increase in P3 amplitude")
    set_providers(verifier=Verifier())  # the semantic verifier agrees with the discussion wording
    answer = "Following recovery sleep, the researchers observed a significant decrease in N2 latency [S1]."
    result = verify_answer(answer, [], {"S1": discussion}, "", counter_lookup=_lookup(evidence))
    claim = result.claims[0]
    assert claim.status == "partially_supported"
    detail = claim.checks["source_inconsistency"]
    assert detail["source_says"] == "trend" and "p = 0.11" in detail["p_values"] and detail["pages"] == "p. 6"
    assert "source inconsistency" in result.verified_markdown
    assert any(c["kind"] == "internal" for c in result.contradictions)


def test_p3_part_of_the_same_sentence_is_not_flagged(processed):
    evidence = _evidence(processed)
    discussion = _find(evidence, "induced a significant decrease in N2 latency and a significant increase in P3 amplitude")
    set_providers(verifier=Verifier())
    answer = "After recovery sleep, P3 amplitude increased significantly [S1]."
    claim = verify_answer(answer, [], {"S1": discussion}, "", counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "supported" and "source_inconsistency" not in claim.checks


def test_trend_reported_as_significant_against_its_own_citation_is_contradicted(processed):
    evidence = _evidence(processed)
    results = _find(evidence, "showed a decreasing trend after the 8 h RS")
    set_providers(verifier=Verifier())
    answer = "N2 latency decreased significantly after 8 h of recovery sleep [S1]."
    claim = verify_answer(answer, [], {"S1": results}, "", counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "contradicted" and "trend" in claim.reason


def test_trend_reported_as_trend_passes(processed):
    evidence = _evidence(processed)
    results = _find(evidence, "showed a decreasing trend after the 8 h RS")
    set_providers(verifier=Verifier())
    answer = "N2 latency showed only a non-significant decreasing trend after 8 h of recovery sleep (p = 0.11) [S1]."
    claim = verify_answer(answer, [], {"S1": results}, "", counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "supported" and "statistics" not in claim.checks


def test_complete_recovery_claim_is_not_accepted_from_improvement_statistics(processed):
    evidence = _evidence(processed)
    results = _find(evidence, "were restored after the 8 h RS")
    set_providers(verifier=Verifier())
    answer = "Eight hours of recovery sleep completely restored working-memory accuracy to baseline levels [S1]."
    result = verify_answer(answer, [], {"S1": results}, "", counter_lookup=_lookup(evidence))
    claim = result.claims[0]
    assert claim.status == "partially_supported" and claim.checks["recovery"]
    assert "complete recovery" in result.verified_markdown


def test_improvement_claim_is_not_flagged_as_complete_recovery(processed):
    evidence = _evidence(processed)
    results = _find(evidence, "were restored after the 8 h RS")
    set_providers(verifier=Verifier())
    answer = "Accuracy improved significantly after 8 h of recovery sleep compared with the sleep-deprived state [S1]."
    claim = verify_answer(answer, [], {"S1": results}, "", counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "supported" and "recovery" not in claim.checks


def test_accuracy_decrease_after_deprivation_is_not_a_false_alarm(processed):
    evidence = _evidence(processed)
    results = _find(evidence, "For accuracy (F(1, 37) = 16.420")
    set_providers(verifier=Verifier())
    answer = "In the SD group, accuracy decreased significantly after 36 h of total sleep deprivation (p < 0.001) [S1]."
    claim = verify_answer(answer, [], {"S1": results}, "", counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "supported" and "statistics" not in claim.checks


def test_conflict_finder_on_the_full_paper(processed):
    passages = [{"content": c.content, "page_start": c.page_start, "page_end": c.page_end, "document_id": "d",
                 "section_kind": c.section_kind} for c in processed.chunks]
    ab = abbreviations([p["content"] for p in passages])
    assert ab["rs"] == "recovery sleep" and ab["tsd"] == "total sleep deprivation"
    n2 = find_statistical_conflicts("RS induced a significant decrease in N2 latency.", passages, ab)
    assert [(c["source_label"], c["p_values"]) for c in n2] == [("trend", ["p = 0.11"])]
    assert find_statistical_conflicts("P3 amplitude increased significantly after RS.", passages, ab) == []
    assert find_statistical_conflicts("Accuracy decreased significantly after 36 h of TSD.", passages, ab) == []


# Output categories: proposals are not unsupported findings

Q8_ANSWER = """## Q8
Proposed question: Does the restorative effect of 8 h of recovery sleep depend on working-memory load?
Motivation: the authors did not assess working memory performance using tasks of varying difficulty [S1].
Follow-up research question 2: Do female participants recover differently after 8 h of recovery sleep?
This is motivated by the study including only male volunteers [S1].
Testable hypothesis: Female participants will show a different P3 amplitude recovery pattern than male participants after 8 h of recovery sleep.
Motivation: the sample included only male volunteers [S1]."""


def test_research_proposals_get_proposal_categories_with_verified_motivation(processed):
    evidence = _evidence(processed)
    limitations = _find(evidence, "The present study has some limitations")
    set_providers(verifier=Verifier())
    result = verify_answer(Q8_ANSWER, [], {"S1": limitations}, "", counter_lookup=_lookup(evidence))
    by_type = [(c.claim_type, c.status, claim_category(c.claim_type, c.status)) for c in result.claims]
    assert [t for t, _, _ in by_type] == ["question", "motivation", "question", "motivation", "hypothesis", "motivation"]
    assert all(s != "unsupported" for _, s, _ in by_type)
    proposals = [c for c in result.claims if c.claim_type in ("question", "hypothesis")]
    assert all(c.status == "not_applicable" and c.checks["motivation"]["grounded"] for c in proposals)
    assert result.summary["categories"]["proposed_research_question"] == 2
    assert result.summary["categories"]["proposed_hypothesis"] == 1
    assert result.summary["counts"]["unsupported"] == 0


def test_proposal_without_any_motivation_is_marked_ungrounded():
    result = verify_answer("Proposed question: Would a nap help?", [], {}, "")
    claim = result.claims[0]
    assert claim.claim_type == "question" and claim.status == "not_applicable"
    assert claim.checks["motivation"]["grounded"] is False and "No motivation" in claim.reason


def test_motivation_citing_an_unrelated_passage_is_unsupported(processed):
    evidence = _evidence(processed)
    methods = _find(evidence, "we used three tasks: a 2-back pronunciation")
    set_providers(verifier=Verifier(default="unsupported"))
    answer = "Proposed question: Does load matter?\nMotivation: the authors tested only male volunteers [S1]."
    result = verify_answer(answer, [], {"S1": methods}, "")
    question, motivation = result.claims
    assert motivation.status == "unsupported" and claim_category(motivation.claim_type, motivation.status) == "unsupported_factual_assertion"
    assert question.checks["motivation"]["grounded"] is False


def test_statement_that_evidence_is_missing_is_an_evidence_gap_not_an_unsupported_claim():
    result = verify_answer("Participant group counts and total numbers are not provided in the text.", [], {}, "")
    assert result.claims[0].claim_type == "evidence_gap" and result.claims[0].status == "not_applicable"


# Failures found in the live (Gemini) run, kept as regressions

def test_partial_eta_squared_is_not_read_as_a_p_value(processed):
    evidence = _evidence(processed)
    results = _find(evidence, "There was no main effect of sleep state on the amplitude of N2")
    set_providers(verifier=Verifier())
    claim = verify_answer("There was no main effect of sleep state on the amplitude of N2 [S1].", [], {"S1": results}, "",
                          counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "supported" and "statistics" not in claim.checks


def test_p3_claim_is_not_matched_to_an_n2_sentence(processed):
    evidence = _evidence(processed)
    p3 = _find(evidence, "For P3 amplitude, there was a significant main effect of sleep state")
    set_providers(verifier=Verifier())
    answer = "After 8 h of RS, the P3 amplitude was restored (p = 0.015) [S1]."
    claim = verify_answer(answer, [], {"S1": p3}, "", counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "supported" and "statistics" not in claim.checks


def test_sentence_mixing_significant_wording_and_the_trend_is_flagged(processed):
    evidence = _evidence(processed)
    abstract = _find(evidence, "we observed a significant decrease in N2 latency after 8 h of RS")
    results = _find(evidence, "showed a decreasing trend after the 8 h RS")
    set_providers(verifier=Verifier())
    answer = ('Following 8 h of RS, the researchers observed a "significant decrease in N2 latency" [S1] '
              "(noting a decreasing trend at p = 0.11 [S2]).")
    claim = verify_answer(answer, [], {"S1": abstract, "S2": results}, "", counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "partially_supported" and claim.checks["source_inconsistency"]["source_says"] == "trend"


def test_list_enumerators_are_not_numbers_to_verify(processed):
    evidence = _evidence(processed)
    limitations = _find(evidence, "The present study has some limitations")
    set_providers(verifier=Verifier())
    answer = "The authors list limitations: (1) only male volunteers and (2) no tasks of varying difficulty [S1]."
    claim = verify_answer(answer, [], {"S1": limitations}, "").claims[0]
    assert claim.checks["numbers"]["missing_from_sources"] == [] and claim.status == "supported"


def test_unlabelled_inferred_limitation_is_an_interpretation(processed):
    evidence = _evidence(processed)
    methods = _find(evidence, "The present study included 42 healthy male college students")
    set_providers(verifier=Verifier(default="unsupported"))  # the live verifier rejected it as a finding
    answer = "Limitations inferred from the experimental design include the homogeneous sample of male students [S1]."
    claim = verify_answer(answer, [], {"S1": methods}, "").claims[0]
    assert claim.claim_type == "interpretation" and claim.status == "not_applicable"
    assert claim_category(claim.claim_type, claim.status) == "evidence_based_interpretation"


# Regressions from the second live run (combined message)

def test_attributed_abstract_wording_with_a_connective_is_still_flagged(processed):
    """'Additionally, the abstract reports ...' was verified unflagged: the connective and the attribution
    phrase were taken as the measure's distinctive terms, so no results sentence matched."""
    evidence = _evidence(processed)
    abstract = _find(evidence, "Introduction: The detrimental effects of sleep deprivation")
    set_providers(verifier=Verifier())
    answer = 'Additionally, the abstract reports a "significant decrease in N2 latency after 8 h of RS" [S1].'
    claim = verify_answer(answer, [], {"S1": abstract}, "", counter_lookup=_lookup(evidence)).claims[0]
    assert claim.status == "partially_supported"
    assert claim.checks["source_inconsistency"]["source_says"] == "trend"
    assert claim.reason.startswith("The sentence accurately repeats the paper's own wording, but source inconsistency")


def test_long_multi_question_answers_are_semantically_checked_in_full(processed):
    """The verifier saw only the first 25 claims; later motivations were reported as 'semantic verification
    unavailable' and every proposal looked ungrounded."""
    evidence = _evidence(processed)
    limitation = _find(evidence, "included only male volunteers")
    verifier = Verifier()
    set_providers(verifier=verifier)
    facts = " ".join(f"The study included only male volunteers [S1]." for _ in range(30))
    answer = facts + "\n\nProposed question: Do women recover differently after recovery sleep?\nMotivation: the study included only male volunteers [S1]."
    result = verify_answer(answer, [], {"S1": limitation}, "", counter_lookup=_lookup(evidence))
    assert verifier.calls == 2
    assert not any("semantic verification unavailable" in (c.reason or "") for c in result.claims)
    proposal = next(c for c in result.claims if c.claim_type == "question")
    assert proposal.checks["motivation"]["grounded"] is True
