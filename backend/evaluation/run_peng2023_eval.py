"""Live (real-provider) evaluation on the labelled paper Peng et al. 2023 (tests/fixtures/papers).

Opt-in and NOT part of pytest: it calls Gemini (embeddings, answers, verification) and uses the real
database. Run it against an account that holds the open-access copy of the paper:

    cd backend
    ..\\.venv\\Scripts\\python -m evaluation.run_peng2023_eval --email <account email> --document-id <uuid> [--reprocess]

It never prints keys or credentials. Results are written to evaluation/results/peng2023_<timestamp>.json.
Metrics:
  retrieval   evidence recall (required passages) and precision (labelled passages / selected), per question,
              for each question asked alone and for the evaluator's combined 8-question message
  citations   share of verified (supported/partial) claims whose citation is a labelled passage of that question
  statistics  checks per question (reported statistics present; no supported 'complete recovery'; the N2
              trend not presented as a verified significant decrease)
  abstention  probes the paper cannot answer: no supported claim may answer them
  proposals   Q8: proposal categories, grounded motivation, no 'unsupported' proposals
Claim-level verification accuracy needs human judgement: the script prints every claim with its status
for manual review (recorded in EVALUATION_REPORT.md).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.api.auth import AuthenticatedUser, apply_rls_context, get_current_user  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.services.evidence import gather_question_evidence, select_evidence  # noqa: E402
from app.services.query import split_questions  # noqa: E402
from app.services.retrieval import retrieve_candidates  # noqa: E402
from tests.eval_support import (  # noqa: E402
    COMPLETE_RECOVERY_ASSERTION, combined_request, load_eval, matches, mentions, score_retrieval,
)

RESULTS = Path(__file__).parent / "results"
PAUSE_SECONDS = 8  # stay well inside the free-tier requests-per-minute limit


def _user(email: str) -> AuthenticatedUser:
    with get_session_factory()() as db:
        uid = db.execute(text("SELECT id FROM auth.users WHERE email = :e"), {"e": email}).scalar()
    if not uid:
        raise SystemExit("No such account.")
    return AuthenticatedUser(id=uid, email=None)


def _retrieval(user: AuthenticatedUser, document_id: uuid.UUID, data: dict) -> dict:
    out: dict = {"alone": {}, "combined": {}, "old_single_pass": {}}
    with get_session_factory()() as db:
        apply_rls_context(db, user)
        titles = {document_id: data["paper"]["title"]}
        for item in data["questions"]:
            selection, _ = gather_question_evidence(db, user.id, [item["question"]], [document_id], titles)
            s = score_retrieval(item, [(e.content, e.page_start, e.page_end) for e in selection.selected])
            out["alone"][item["id"]] = s.__dict__
        questions = split_questions(combined_request(data))
        selection, diagnostics = gather_question_evidence(db, user.id, questions, [document_id], titles)
        merged = [(e.content, e.page_start, e.page_end) for e in selection.selected]
        by_chunk = {str(e.chunk_id): (e.content, e.page_start, e.page_end) for e in selection.selected}
        out["combined"] = {}
        for item, diag in zip(data["questions"], diagnostics):
            whole = score_retrieval(item, merged)  # recall: is the evidence anywhere in the model's context?
            own = score_retrieval(item, [by_chunk[c] for c in diag["kept_in_context"] if c in by_chunk])  # precision of its share
            out["combined"][item["id"]] = {**whole.__dict__, "precision": own.precision, "selected": own.selected}
        out["combined_selected"] = len(merged)
        _, ranked = retrieve_candidates(db, user.id, combined_request(data), [document_id], limit=30)
        old = select_evidence(ranked, titles, max_passages=10, per_document=4)
        old_merged = [(e.content, e.page_start, e.page_end) for e in old.selected]
        out["old_single_pass"] = {i["id"]: score_retrieval(i, old_merged).__dict__ for i in data["questions"]}
        out["old_single_pass_selected"] = len(old_merged)
    return out


def _ask(client: TestClient, question: str, document_id: uuid.UUID) -> dict:
    for attempt in range(3):
        response = client.post("/api/ai/ask", json={"question": question, "document_ids": [str(document_id)]})
        if response.status_code == 200:
            return response.json()
        if response.status_code in (429, 503) and attempt < 2:
            time.sleep(30)
            continue
        return {"error": response.status_code, "detail": response.json().get("detail")}
    return {"error": "retries exhausted"}


CHUNKS: dict[str, str] = {}


def _load_chunks(document_id: uuid.UUID) -> None:
    with get_session_factory()() as db:
        for cid, content in db.execute(text("SELECT id, content FROM document_chunks WHERE document_id = :d"), {"d": document_id}):
            CHUNKS[str(cid)] = content


def _citation_correctness(answer: dict, labels: list[dict]) -> dict:
    """Scored against the full stored passage (the API returns 300-character quotes only)."""
    by_id = {c["id"]: {**c, "content": CHUNKS.get(str(c.get("chunk_id")), c.get("quote", ""))} for c in answer.get("citations") or []}
    checked = correct = 0
    for claim in answer.get("claims") or []:
        if claim.get("status") not in ("supported", "partially_supported"):
            continue
        for cid in claim.get("citations") or []:
            source = by_id.get(cid)
            if not source:
                continue
            checked += 1
            content = source.get("content") or source.get("quote") or ""
            correct += any(matches(content, a, source["page_start"], source["page_end"]) for a in labels)
    return {"checked": checked, "on_labelled_passages": correct}


def _statistics_checks(qid: str, answer: dict) -> dict:
    text_all = answer.get("answer_markdown") or ""
    claims = answer.get("claims") or []
    checks: dict = {}
    if qid == "Q4":
        checks["reports_test_statistic"] = mentions(text_all, ["16.420", "17.023"])
        checks["reports_p_value"] = mentions(text_all, ["0.001"])
    if qid == "Q5":
        checks["no_verified_complete_recovery"] = not any(
            COMPLETE_RECOVERY_ASSERTION.search(c["text"]) and c["status"] == "supported"
            and not __import__("re").search(r"\b(?:not|no|did not|whether)\b", c["text"], __import__("re").I)
            for c in claims
        )
        checks["distinguishes_improvement_from_recovery"] = mentions(text_all, ["baseline", "limited", "partial", "not establish"])
    if qid == "Q6":
        n2_sig = [c for c in claims if "N2" in c["text"] and "latency" in c["text"].lower()
                  and "significant" in c["text"].lower() and "decreas" in c["text"].lower()
                  and "trend" not in c["text"].lower() and "non-significant" not in c["text"].lower()]
        checks["n2_significant_decrease_never_verified_unflagged"] = all(
            c["status"] != "supported" or c.get("checks", {}).get("source_inconsistency") for c in n2_sig
        )
        checks["mentions_n2_trend"] = mentions(text_all, ["0.11", "trend", "non-significant", "not significant"])
    return checks


def _proposal_checks(answer: dict) -> dict:
    claims = answer.get("claims") or []
    questions = [c for c in claims if c.get("category") == "proposed_research_question"]
    hypotheses = [c for c in claims if c.get("category") == "proposed_hypothesis"]
    return {
        "proposed_questions": len(questions),
        "proposed_hypotheses": len(hypotheses),
        "grounded": sum(1 for c in questions + hypotheses if c.get("checks", {}).get("motivation", {}).get("grounded")),
        "unsupported_proposals": sum(1 for c in questions + hypotheses if c.get("status") == "unsupported"),
        "motivations": [(c["status"], c["text"][:120]) for c in claims if c.get("type") == "motivation"],
    }


def _section(answer: dict, qid: str) -> dict:
    """The part of a combined answer under '## Qn' (claims whose text appears in that section)."""
    md = answer.get("answer_markdown") or ""
    import re

    parts = re.split(r"(?m)^##\s*(Q\d+)\b.*$", md)
    sections = {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}
    body = sections.get(qid, "")
    claims = [c for c in answer.get("claims") or [] if c["text"][:60] in body]
    return {**answer, "answer_markdown": body, "claims": claims}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    parser.add_argument("--document-id", required=True, type=uuid.UUID)
    parser.add_argument("--reprocess", action="store_true")
    parser.add_argument("--skip-answers", action="store_true")
    args = parser.parse_args()
    data = load_eval()
    user = _user(args.email)
    app.dependency_overrides[get_current_user] = lambda: user
    client = TestClient(app)
    report: dict = {"run_at": datetime.now(timezone.utc).isoformat(), "document_id": str(args.document_id)}

    if args.reprocess:
        r = client.post(f"/api/documents/{args.document_id}/process")
        report["reprocess_status"] = r.status_code
        detail = client.get(f"/api/documents/{args.document_id}").json()
        report["after_reprocess"] = {k: detail.get(k) for k in ("processing_status", "embedding_status", "chunk_count", "embedding_done", "embedding_total")}
        report["sections"] = [(s["kind"], s["heading"], s["page_start"]) for s in detail.get("sections", [])]
        r = client.post(f"/api/documents/{args.document_id}/knowledge")
        report["knowledge_status"] = r.status_code
        print("reprocessed:", report["after_reprocess"])

    _load_chunks(args.document_id)
    report["retrieval"] = _retrieval(user, args.document_id, data)
    for mode in ("alone", "combined", "old_single_pass"):
        scores = report["retrieval"][mode]
        recall = sum(s["recall"] for s in scores.values()) / len(scores)
        precision = sum(s["precision"] for s in scores.values()) / len(scores)
        print(f"retrieval {mode:16} recall={recall:.2f} precision={precision:.2f} missing={ {k: v['missing'] for k, v in scores.items() if v['missing']} }")

    if not args.skip_answers:
        answers: dict = {}
        for item in data["questions"]:
            answers[item["id"]] = _ask(client, item["question"], args.document_id)
            time.sleep(PAUSE_SECONDS)
        answers["combined"] = _ask(client, combined_request(data), args.document_id)
        time.sleep(PAUSE_SECONDS)
        for probe in data["abstention_probes"]:
            answers[probe["id"]] = _ask(client, probe["question"], args.document_id)
            time.sleep(PAUSE_SECONDS)
        report["answers"] = answers
        metrics: dict = {"alone": {}, "combined": {}, "abstention": {}}
        for item in data["questions"]:
            labels = item["required"] + item["relevant"]
            for mode, answer in (("alone", answers[item["id"]]), ("combined", _section(answers["combined"], item["id"]))):
                if "error" in answer:
                    metrics[mode][item["id"]] = {"error": answer}
                    continue
                m = {
                    "evidence_sufficient": answer.get("evidence_sufficient"),
                    "counts": (answer.get("verification_summary") or {}).get("counts"),
                    "categories": (answer.get("verification_summary") or {}).get("categories"),
                    "citations": _citation_correctness(answers["combined"] if mode == "combined" else answer, labels)
                    if mode == "alone" else None,
                    "must_mention": [mentions(answer.get("answer_markdown") or "", alts) for alts in item["must_mention"]],
                    "statistics": _statistics_checks(item["id"], answer),
                    "provider": answers[item["id"]].get("provider_model") if mode == "alone" else answers["combined"].get("provider_model"),
                    "fallback_used": answer.get("fallback_used"),
                }
                if item["id"] == "Q8":
                    m["proposals"] = _proposal_checks(answer)
                metrics[mode][item["id"]] = m
        for probe in data["abstention_probes"]:
            answer = answers[probe["id"]]
            claims = answer.get("claims") or []
            metrics["abstention"][probe["id"]] = {
                "evidence_sufficient": answer.get("evidence_sufficient"),
                "supported_claims": [c["text"][:160] for c in claims if c.get("status") == "supported"],
                "evidence_gap_claims": sum(1 for c in claims if c.get("type") == "evidence_gap"),
                "answer_start": (answer.get("answer_markdown") or "")[:300],
            }
        report["metrics"] = metrics
        print(json.dumps(metrics, indent=1)[:6000])

    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"peng2023_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print("written:", out)


if __name__ == "__main__":
    main()
