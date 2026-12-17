# ResearchMind evaluation report (2026-12-16)

These results come from real services: Gemini `gemini-3.5-flash-lite` and `gemini-embedding-2`
(1,536 dimensions), the Groq fallback `openai/gpt-oss-20b`, OpenAlex, Supabase Postgres and Storage. The
inputs were real open-access papers, imported through Research Mode into the throwaway demo account. No
user-owned documents were sent to any provider. Mocked tests are reported separately at the end.

The evaluation set is small: 7 papers on one topic (sleep deprivation and working memory). The numbers
below describe this set only and are not general accuracy figures.

## 1. Research Mode: search and import

| Check | Result |
|---|---|
| OpenAlex search ("sleep deprivation working memory") | 19 results: 9 with an open-access PDF link, 16 with an abstract |
| Semantic Scholar | **Not validated.** It returned HTTP 429 without a key, and the app reported this in the response notes. |
| Imports (7) | 3 full text. 3 fell back to abstract-only because the listed PDF link was blocked or was a landing page (Wiley, J Neurosci, PMC). 1 had no PDF. |
| Duplicate import (same DOI) | Refused with 409 |
| "Already imported" marking on a repeat search | 7/7 (an earlier run marked 4/7 because OpenAlex returned a different result set) |
| Pipeline after import | 7/7 ready; every passage embedded (24/34/18 passages for the full texts); knowledge graph ready |
| Abstract-only provenance | All abstract-only passages are stored with `extraction_method=abstract` and `source_type=external_abstract` |
| Catalogue metadata kept over PDF guesses | Yes (title, authors, DOI) |

**Failure cases found:**
- Two Frontiers PDFs: no abstract detected (layout not recognised).
- Abstract-only records showed "signi?cant": the ﬁ ligature could not be drawn in the generated PDF's
  font. **Fixed** with NFKC normalisation and a test. The 4 records imported before the fix still contain "?".
- Front-matter passages (title and author block) are stored as evidence and can rank highly.

## 2. Knowledge graph

| Check | Result |
|---|---|
| Quote-verified relations stored | 98 (14 entities on average per paper) |
| Quote found word for word in its stored passage | 98/98 |
| Quote found on the recorded **physical PDF page**, checked independently by re-reading the stored PDF | 98/98 (after Unicode-normalising ligatures in the checking script) |
| Relations rejected because their quote was not in the passage | 1–2 per run (verification working as designed) |
| Hand review of 22 random relations | The relation types and entities were correct. Direction labels were wrong in 2 of the 22. |

**Failure case: direction of null results.** "N2 amplitude decreased … did not reach statistical
significance" was labelled `decrease`, and a non-significant trend was labelled `increase`. **Fixed** by a
deterministic rule (null or non-significant wording → `no_effect`). After re-extraction: 14 decrease,
4 increase, 5 no_effect, 1 none.

## 3. Links between papers (agree / contradict)

The 24 findings were labelled by hand into outcome categories (reaction time, working-memory
performance, ERP, fMRI, attention). A link counts as correct if both findings measure a comparable outcome.

| Method | Links made | Precision (same outcome) | Recall |
|---|---|---|---|
| Original rule (shared words) | 1 | 0/1. It linked reaction time with memory capacity. | ≈ 0 |
| Embedding similarity of the outcome variables (analysis only) | depends on cut-off | ≤ 0.60 at any useful cut-off. Mean similarity was 0.683 for comparable pairs and 0.671 for non-comparable ones. | — |
| **Model proposes pairs + deterministic direction check (shipped)** | 1, 4, 4 over 3 runs | **1.00** | Low and variable: all 3 reaction-time pairs, but at most 1 of about 10 working-memory agreements |

The shipped links include the real disagreement over reaction time: one night of sleep deprivation
reported no reaction-time impairment, while 24 h reported significantly slower responses. They are
labelled as model-proposed and direction-checked. If the AI is unavailable, the previous links are now
kept instead of being wiped (fixed after a live Gemini 503).

## 4. Graph-assisted retrieval

For 4 questions, the selected passages were compared with and without the graph stage (8 passages each).

- **Before the fix:** the graph changed 1 of 8 passages in 2 questions. In one case it pushed out a
  directly relevant P3 results passage in favour of a procedure caption. The fused candidate list was
  cut to 30 before reranking. **Fixed:** the candidate pool is now the union of all stages.
- **After the fix:** 1 of 32 passages differed, a neutral swap.
- **Conclusion:** on this set, the graph stage does **not** measurably improve evidence selection for
  ordinary questions. Its demonstrated value is structured comparison (section 3) and per-finding
  provenance in the UI.

## 5. Answer generation and claim verification

Two real questions were asked against the project: reaction time, and working-memory components. The
verdict on every claim was reviewed by hand against the papers.

**Run 1 (before fixes):** 27 claims.

| Error type | Count | Example |
|---|---|---|
| **False "supported"** | 1 | "mean reaction time increased **significantly** 507→542 ms". The paper reports the change as **not significant** (P = 0.133). The model cited the table and the discussion, not the non-significance sentence, and the semantic verifier agreed. |
| Blended claim accepted | 1 | A finding about filtering efficiency was attributed to a 36 h study that did not test filtering. |
| False alarm: negation | 4 | Whole-sentence polarity check misfired on "impaired X, **but not** Y". |
| False alarm: list lead-ins | 2 | "Several studies report…:" counted as an uncited claim. |
| False alarm: abbreviation split | 1 | Claim split at "vs." |
| False alarm: numbers | 1 | "SD21 h" in the source not recognised as 21. |

**Fixes (each with a regression test built from the real failing text):**
- clause-level polarity;
- aim and purpose sentences excluded from polarity;
- near-best sentence agreement;
- lead-ins skipped;
- abbreviation-aware sentence splitting;
- numbers attached to labels and leading-decimal p-values (".001");
- **a new counter-evidence check:** a claim of significance is downgraded when the same paper reports
  the result as non-significant, even outside the cited passages.

**Run 2 (after the first fixes):** 21 claims. The negation false alarms dropped from 4 to 1. The
remaining case, where an aim sentence was chosen as the closest match, was then fixed and covered by a
regression test but **not re-run live**. The lead-in and abbreviation errors are gone. A false alarm on
"p<.001" versus "0.001" was fixed the same way (test only). The number check now **catches** the blended "36 h"
filtering claim, which is marked unsupported. In this run the model did not repeat the "significantly"
overstatement, so the counter-evidence check is validated by its test, not by a live answer.

**Still present (known):**
- Uncited overview sentences and meta-limitations ("the evidence is limited by…") are marked unsupported.
  This is noisy but conservative.
- The semantic verifier is the same small model that writes the answer. It does not check the evidence
  independently, so it is used only as advice.

## 6. Experiments and reports

| Check | Result |
|---|---|
| Real experiment plan (hypothesis: TSD reduces filtering efficiency but not capacity) | 18 claims: 9 supported, 8 uncertain, 1 contradicted |
| Motivating evidence | 9 items, all supported, each with its paper, page and source type. The contradicted claim was not included. |
| Result linked to evidence | Only supported claims from the same project are accepted (unsupported → 422) |
| Real literature-review report | Claim verification stored (`answer_id`). The 1 rejected sentence is shown with "⚠ not supported"; 3 are marked "(unverified)". The limitations section discloses the abstract-only sources and the failed claims. |

**Quality issue (open):** motivating evidence can include a study's aims or inclusion criteria, because
these are verified but they are not findings. Every item in this run came from one paper (the hypothesis-focused retrieval).

## 7. Reliability incidents seen live

- Gemini returned 503 once and the Groq fallback returned 400 `json_validate_failed`, so the request failed.
  **Fixed:** the fallback retries once without strict JSON mode, with a test.
- The OpenAlex budget is shared per IP without a key, and results can change between identical queries.

## 8. Test suites

| Suite | Result |
|---|---|
| Backend pytest (mocked AI, real Postgres integration) | 146 passed |
| Vitest | 26 passed |
| Playwright (real browser, keyless backend) | 13 passed, 1 skipped (sign-up through the UI needs email confirmation) |
| Frontend lint and typecheck | clean |

Mocked tests prove control flow, security and regression behaviour. They do **not** prove answer
quality; only sections 1–6 speak to that.

## 9. Security review (read-only agent)

| Severity | Finding | Status |
|---|---|---|
| High | SSRF through DNS rebinding in the open-access download | **Fixed:** resolve once, require public addresses, connect to the pinned IP with TLS SNI and certificate check; IP literals and non-443 ports refused; `trust_env=False`. Validated live against PLOS. |
| Medium | Unvalidated `external_url` rendered as a link (javascript:) | **Fixed:** server keeps http(s) URLs only (PDF links https only); frontend checks the scheme again |
| Medium | Import trusted client-supplied metadata (provenance spoofing, prompt-injection text) | **Fixed:** the server re-fetches the record by its catalogue ID; client fields are ignored |
| Medium | Import cost abuse | **Partly fixed:** the AI rate limit (30 per 10 min) now also applies to imports. There is no per-day cap yet. |
| Low | OpenAlex key could appear in httpx INFO logs | **Fixed:** httpx logger set to WARNING |
| Low | Results could cite verified claims from another of the user's projects | **Fixed:** claims must come from the experiment's own project |
| Low | Viewer `quote` text was unbounded | **Fixed:** capped at 300 characters (rendered as text, so no XSS) |

## 10. What would make this a reliable research assistant

1. A larger, multi-field evaluation set with hand-labelled expected evidence, run regularly.
2. An independent verifier (a different, stronger model) for the semantic pass.
3. Higher recall for links between papers, measured against hand labels.
4. Better PDF structure extraction (for example GROBID) for missing abstracts and front-matter noise.
