# PROGRESS: running log

Current state only, newest first. Scope and "Done when" live in `docs/SPEC.md`. Full session logs,
measurements and the reasoning behind older decisions are in `docs/PROGRESS_ARCHIVE.md`: don't read
it unless you need that detail, and then Grep it.

## Now

- **Branch:** `ethan/f12-ops`, local-only, from `main` (`d9d4a69`, F7 merged as PR #15).
- **Current feature:** none. Phase 4 done (2026-12-01): F12 query log, `GET /usage`, KB enable/disable (`PATCH /kbs/{kb_id}`), 3+ KB fallback fix, F13 provenance and freshness, Operations page. No LLM calls made; the dev DB gets two new tables (`query_log`, `kb_settings`) on the next API start, no reseed.
- **Next (final demo 2026-12-08):** Ethan pushes `ethan/f12-ops` and opens the PR; Phase 5 demo hardening (its FINAL eval run is the first to record per-question calls, so the Operations page gets an eval cost per question). Backup video still not recorded.
- **Waiting on people:** PMs or sponsor to certify `q01`-`q15` (all `certified: false`); someone to confirm the blank MANIFEST URLs (7 of 9 blank, so most sources show no link). **Ethan by hand:** your `.env` line 11 points at the deleted `docs/decisions.md`.
- **Live risks:** Gemini latency varies (1-79 s per `/ask`; warm up first); free-tier quota (each `/ask` is 2 calls; back-to-back eval runs hit the rate limit, use `--pause 8`); the first query after a start loads the cross-encoder (2-12 s; Phase 5 warm-up). Final demo 2026-12-08. Old countdown: archive.

## Features

| # | Feature | Status | Branch | Commit |
|---|---|---|---|---|
| F0 | Project setup: AGENTS.md, SPEC.md, PROGRESS.md | Done | `ethan/project-setup` | `f8be5c7` |
| F1 | HTTP API (+ Ruff, slim FastAPI, real KB IDs) | Done | `ethan/f1-api` | `1693e82`, `f077c3c`, `4e7eae5`, `1aeffe8`, `c1df404` |
| F2 | Indexing: bge-small, Chroma and BM25 per KB | Done | `ethan/f2-indexing` | `a922552` |
| F3 | Retrieval plumbing + merge interface (RRF by Ethan, coach) | Done | `ethan/f3-retrieval` | `2b0566e`, `c6bddbe`, `6123769` |
| F4 | `/ask`: routing (Claude to Ethan's design), grounded Gemini answer, sources | Done | `ethan/f4-ask` | `1aa5866`, `8f8f8cd`, `4fe7ab2`, `79b878e` (PR #6) |
| F5 | Streamlit UI: Documents and Ask pages | Done | `ethan/f5-ui` | `3e557c8` |
| F6 | Demo readiness: seed, eval set and script, demo script, fallbacks | Done (video not recorded) | `ethan/f6-demo` | `3418beb` (PR #9) |
| - | Demo launcher: `start_demo.bat`, `stop_demo.bat`, added 2026-10-26 | Done | `ethan/demo-launcher` | `153dff4` (PR #10) |
| - | Delete a document (API + UI), added 2026-10-27 | Done | `ethan/delete-document` | `74198cd` (PR #11) |
| - | Phase 0: final re-plan, certified set (15 q), MANIFEST URLs, 2026-12-01 | Done | `ethan/final-plan` | `b129162` (PR #12) |
| F11 | Certified questions and Judge Agent | Done (questions not certified yet) | `ethan/f11-judge` | `1fbf6df` + docs commit |
| F8 | Table Challenge (Claude built; coach mode ended) | Done | `ethan/f8-tables` | `0255bda` + this commit |
| F9 | Strategy recommendation (Claude built) | Done | `ethan/f8-tables` | `0255bda` + this commit |
| F7 | Re-ranking (Claude built) | Done | `ethan/f7-rerank` | `507ec43` + this commit |
| F12 | Token and cost visibility, KB enable/disable, Operations page (Claude built) | Done | `ethan/f12-ops` | this commit |
| F13 | Provenance and one freshness indicator (Claude built) | Done | `ethan/f12-ops` | this commit |
| - | Demo hardening (script, ARCHITECTURE.md with MCP design, warm-up, FINAL eval) | Phase 5 | | |
| F10 | Duplicate handling beyond the current policy | Out of scope (future work) | | |

Earlier work (tasks 1-3 by Erynn, extraction, chunking, kb_id) and the old task-list mapping: see the archive.

## Decisions (current, one line each; reasoning and superseded rows in the archive)

- **Coach mode ended (Ethan, 2026-12-01):** Ethan can't write the coach pieces before Dec 8, so Claude builds F7-F13 to the decisions below and lists them as AI-written; Ethan must still explain them (FINAL_PLAN.md). Supersedes the 2026-10-22 pause and the AI split.
- **Final scope (Ethan, 2026-12-01):** Phase 1 F11; 2 F8 + F9; 3 F7; 4 F12, KB enable/disable, F13; 5 hardening. Future work only: F10 beyond the current policy, a working MCP server (architecture only), RBAC, graph retrieval, SQL/spreadsheet querying.
- **F8 (Ethan, 2026-12-01):** table-as-unit chunks: pdfplumber tables as Markdown, header row repeated in every chunk when split by rows; non-table text keeps the fixed-size baseline. Rejected: row-level chunks (lose cross-row context), LLM table summaries (ingestion cost and latency; exact values can drift).
- **F9 (Ethan, 2026-12-01):** rule-based structure analysis per document (pages, table count and share of text in tables, heading density, average line length) → recommended strategy + one-line reason on the Documents page. Rejected: LLM recommendation (cost, non-deterministic).
- **F7 (Ethan, 2026-12-01):** cross-encoder `cross-encoder/ms-marco-MiniLM-L-6-v2` on CPU; RRF top 20 in, top 10 out; `RERANK_ENABLED` toggle. Rejected: `bge-reranker-base` (about 4x slower on CPU), LLM re-ranking (cost per query).
- **F11 (Ethan, 2026-12-01):** Judge Agent = one Gemini call per answer scoring Faithfulness and Answer Relevancy 1-5 with a one-line reason, JSON; hit@5 and context recall computed without an LLM. Rejected: RAGAS (heavy, many LLM calls per question).
- **F12 (Ethan, 2026-12-01):** one SQLite query log row per `/ask` (kb_ids, tokens in/out per call, latency, estimated cost from per-model prices in config); ingestion token cost shown as 0 (local embeddings).
- **F13 (Ethan, 2026-12-01):** provenance = document, page, KB, source URL from MANIFEST, ingested-at; freshness = age since ingestion, stale past a configurable number of days.
- **F12/F13 build (Claude, 2026-12-01):** prices in `config/model_prices.json` (Google's paid-tier page, checked 2026-12-01; free tier is $0, so costs are paid-tier estimates); one `query_log` row per `/ask` incl. off-topic, all-disabled and LLM-error outcomes; the judge joins its `/ask` row via `query_id` (else its own row); a two-KB question counts in both KBs' rows; "today" = local midnight; a disabled KB still takes uploads; few-shots naming a disabled KB drop out (existing rule, prompt text unchanged); a fallback may exceed 2 KBs; `ingested_at` = time of `success`, stale = age > `FRESHNESS_STALE_DAYS` (180); MANIFEST matched by KB + file name; latest eval = newest full run file, else PROGRESS; additive tables, no reseed.
- **F7 build (Claude, 2026-12-01):** cross-encoder sees the chunk text only (no document name); model loads once on first use like the embedder (warm-up is Phase 5); `/search` keeps `merged` = RRF (all candidates) and adds `reranked` + a per-request `rerank` override; RRF keeps max(top_n, `RERANK_CANDIDATES`); a model failure is logged and falls back to RRF order (`rerank.error`, canonical body); raw logit scores shown; hit@5 and the pass rule left unchanged after seeing the results (hit@10 reported as a diagnostic only).
- **F8 build (Claude, 2026-12-01):** pdfplumber 0.11.10 (0.11.11 under two weeks old); table chunk limit = the text chunk size (1000); header = row 0 + following rows with a blank first cell (max 4), merged cells spread by x-position; cross-page merge when a table ends in the bottom quarter and the next starts in the top quarter (header-only part mapped by x, else same column count); caption adds the document's own "Table N." title; a boxed list (most rows one filled cell) stays text.
- **Retrieval across strategies (Claude, 2026-12-01):** `Retriever` and `/search` default to `chunker=None` = every document's own chunks (a document is processed once, with one strategy), so `/ask` sees both strategies; an explicit `chunker` still narrows. `chunk_type` on hits and `/ask` sources.
- **F9 rules (Claude, 2026-12-01):** non-PDF or no tables → baseline; table text ≥ 15% or ≥ 3 tables → table_aware; tables + avg line < 45 chars → table_aware; else baseline. Baseline PDFs still get pdfplumber table detection so advice doesn't depend on the applied strategy; an analyzer failure is recorded, never fails the document. Thresholds set on this corpus.
- **Eval pass rule (Claude, 2026-12-01):** a run passes when routed right, hit@5, answered (not no-answer) and, with the judge, faithfulness and relevancy ≥ 4. `run_eval.py --tag/--repeat` give pass rates; `--ids/--pause` re-ask rate-limited questions (used once for the BASELINE rerun, disclosed).
- **F11 build (Claude, 2026-12-01):** the eval script judges through `POST /evaluate/answer` (it stays an HTTP client); the judge sees the full text of the cited chunks (every given chunk if none is cited); off-topic questions aren't judged; an answer without claims scores faithfulness 5, and declining when the chunks hold the answer scores relevancy 1; `GEMINI_JUDGE_THINKING` defaults to `low`; the eval table gains Context recall and Answer relevancy columns.
- **Stack:** Python 3.11 `.venv`; FastAPI (slim); SQLite, single writer, WAL, no migrations; Chroma per KB; BM25 per KB; bge-small on CPU; Gemini free tier behind a provider interface.
- **UI:** Streamlit as an HTTP-only client (a deviation from the Phase 1 deck's JavaScript UI; the sponsor approved flexibility). Owner: Ethan, built by Claude.
- **Cost:** $0 target, about $10 cap for the semester; ask before any run over 20 LLM calls.
- **Data:** public documents only in `data/corpus/<kb_id>/` (git-ignored), with `MANIFEST.md` committed; eval set at `data/eval/eval_set.jsonl`.
- **KBs:** `it_policies` and `hw_datasheets`, config-driven, topics pending PM confirmation; names and descriptions in `config/kb_descriptions.json`.
- **Workflow:** AGENTS.md rules, SPEC.md as the source of truth, `ethan/<feature>` branches off `main`, ask before push, merge or PR. Repo lives in `C:\dev` (not OneDrive).
- **Model:** `gemini-3.5-flash-lite`, `minimal` thinking for both steps (`generate(..., thinking=)` sends Gemini's `thinking_level`), 20 s per-attempt timeout, all overridable in `.env`.
- **LLM retries:** 429, 503, 504 and network errors, `LLM_MAX_RETRIES` (3) with 2/4/8 s backoff, then 503 `llm_unavailable` with `Retry-After: 30`.
- **Router:** LLM classification from the KB descriptions with 4 few-shots and a JSON reply; an invalid reply falls back to every KB; examples only for configured KBs; no repair of bad ids.
- **`/ask`:** 501 until `route()` exists; 503 when the LLM stays unavailable; other LLM errors and a contract-breaking `route()` → 500. Merged top 10 in the prompt; no hits → the no-answer sentence without a call; every prompted chunk returned with `cited`, `chunk_type` and a 300-character snippet.
- **Prompts:** the grounding prompt (`agent_answer.py`) and routing prompt (`agent_router.py`) are approved; changing either needs Ethan's approval. The judge prompt (`evaluation_judge.py`, F11) is not approved yet.
- **Merge contract:** `merge_ranked_lists(ranked_lists, k=60, top_n=10)` → `fused_score` and `sources`, ties by `chunk_id`; ValueError for a bad `k` or `top_n`; repeats and extra fields not policed.
- **Retrieval:** Chroma filter `document_id $in` the `success` IDs plus a SQLite check, ranks reassigned 1..n; `/search` returns 200 with the raw lists when the merge fails (`merge_error`), `kb_ids` default every KB, `top_k`/`top_n` 1-100, `chunker` default every chunker; `RetrievalConfig` (`RETRIEVAL_TOP_K`, 20) separate from Erynn's `IngestionConfig`.
- **Index layout:** collection `kb_<kb_id>`, cosine, our embedder only, the model name recorded and a mismatch refused; Chroma at `backend/instance/chroma/` beside the DB.
- **BM25:** chunks of `success` documents only, invalidated when a document finishes; a hit is any chunk sharing a query term.
- **Pipeline:** `DocumentProcessor` requires an indexer and marks success only after indexing.
- **Uploads:** 202 with per-file results; a request-body cap plus a per-file chunked copy; sanitized base names; `temp_file_path` never sent to clients; source stays `"UI"`. On startup, queued documents are re-enqueued; documents left processing are failed with `internal_failure` ("interrupted by server restart").
- **Lint:** Ruff rules E and F, line length 120, E402 ignored in `backend/tests`.
- **Dev DB:** reseeded 2026-12-01 with `table_aware` from `data/corpus/` (7 documents, RP2040 not on disk, Pi 5 brief too big); duplicate policy is `allow`, so don't re-upload indexed files.
- **PDF baseline:** pypdf text layer, no OCR. `PdfTextExtractor` and `FixedSizeCharChunker` stay as the Table Challenge baseline (`INGESTION_CHUNKING_STRATEGY=baseline`); `table_aware` registers beside them.

## Known issues

- Chroma test flake: `InternalError: Error finding id` from `collection.query`, rare (about 1 in 10 full runs, more in looped API tests). Re-run; never seen on the real server.
- `gemini-3.8-flash` rejects `minimal` thinking (400; set both thinking variables to `low`). `gemini-2.5-flash` is listed but returns 404 for this key.
- The Gemini SDK seems to send the client timeout as the server deadline (unverified), so a call slower than 20 s becomes a retried 504.
- `AskApiTestCase` reads `.env`; setting the thinking variables (now also `GEMINI_JUDGE_THINKING`) there would break its assertions.
- Eval cost per question shows "—" until the next full eval run: run files before F12 kept only token totals, not per-call tokens. Eval `/ask` calls land in the query log like any other question, so they dominate usage figures.
- `merge_ranked_lists` accepts a NaN or infinite `k` (not reachable from `/search`).
- The API never closes its Chroma client, so the Chroma directory can't be deleted while it runs.
- `test_task1_ingestion_core.py` has `# ... existing code ...` markers and one test (since `294b052`).
- The in-memory queue isn't durable: an interrupted document must be re-uploaded. The upload size cap is per request (about 501 MB by default); the per-file limit applies while copying.
- The global Python has drifted from the pins (always use `.venv\Scripts\python`). Module headers say "Python 3.6 compatible" and `.idea/misc.xml` points at 3.6; fix headers when touching files.
- UI: the KB table on Documents refreshes only on a full rerun; the status table refreshes every 2 s while needed.
- UI: `ui/ui_messages.py` copies the error codes, so a new code needs a line there (otherwise the API's message shows). `.streamlit/config.toml` is read only when Streamlit starts from the repo root, and its 25 MB must match `INGESTION_MAX_FILE_SIZE_MB`.
- Re-ranking lowers hit@5 to 12/14: the cross-encoder ranks `policy-utdbp3096.pdf` prose above q04's table chunk (#9) and q07's Pico W chunks (#9, #10). Both are among the 10 the model sees and both are answered, but hit@5 and the pass rule count them as misses. Re-ranking adds about 0.7 s (it_policies) to 1.0-1.8 s (hw_datasheets, longer chunks) per query on CPU.
- The judge is not consistent: it scored q04's identical decline relevancy 5 once and 1 twice (2026-12-01). The judge prompt is still unapproved. Old DB copies in `backend/instance_backup/` predate the F8 columns and won't open with the new code.
- Latency by time of day: `/ask` 29-79 s at about 11:30 and 1.4-2.0 s at 14:36 on 2026-10-22 (the 8-question run, row in the archive); on 2026-12-01 at 17:14 the first `/ask` took 110 s, then median 2.3 s with some 18-26 s. Cause unconfirmed.
- `/ask` snippets can start mid-word (overlapping chunks); cosmetic.
- Expected test noise: pypdf "invalid pdf header"/"EOF marker" lines and Streamlit "missing ScriptRunContext" warnings.

## Open questions

For Erynn:
1. `backend/app/uploads/Project Scope.pdf` is tracked. If it's sponsor or course material, it breaks the public-data rule. *Rec:* untrack it and ignore the folder.
2. Switch your interpreter to Python 3.11 with a project `.venv` (PyCharm points at 3.6). *Rec:* yes.
3. `.idea/` is tracked. *Rec:* untrack it and add it to `.gitignore`.
4. Review the F5 PR (`ui/`), especially the Documents page. F4 added `name`/`description` to `/kbs` and the `llm_unavailable` code; F5 uses both.

For Ethan:
5. Have the PMs confirmed the KB topics? (Only config and corpus change.)
6. Confirm the AI-written code list; pre-2026-10-20 entries are inferred from commits.
7. Still open: PR review and CI with Erynn, `httpx` vs `httpx2`, retiring the unused stage contracts.
8. Who certifies `q01`-`q15`, and by when? *Rec:* Benson and Nityanand check each against the page listed in the archive's 2026-12-01 entry by Dec 4, before the BASELINE row is quoted as certified. q11's sources disagree (Pico W datasheet: available until at least January 2028; product guide: production lifetime January 2036); *Rec:* the certifier picks, and the expected answer names both.
9. F7 trade-off: re-ranking answers q04 (3/3) but lowers hit@5 to 12/14. *Rec:* keep `RERANK_ENABLED=true` (sponsor minimum, fixes the demo's table question), keep hit@5 as defined, and quote hit@10 beside it in the slides; don't tune the metric after seeing results.

## Evaluation numbers

| Date | Commit | Eval set size | Routing accuracy | Hit@5 | Context recall | Faithfulness | Answer relevancy | Notes |
|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | 507ec43-dirty | 15 | 100% (15/15) | 86% (12/14) | 0.89 | 5.00 (n=14) | 5.00 (n=14) | **RERANK-ON** (F7: cross-encoder over the RRF top 20, top 10 to the model; `table_aware` chunks): **q04 answered for the first time, 3/3** ("the UTD Attorney is the authorized approver [9]"; its table chunk RRF #13 → #9), but hit@5 counts it MISS (expected document now #9) and q07 too (Pico W chunk #9-#10; both parts still answered); hit@10 14/14; passed 13/15; table questions hit@5 12/15 and passed 12/15 over 3 runs (q04 0/3 on hit@5 only); re-rank latency median 1,097 ms (max 1,828; table runs 1,029), `/ask` median 1.4 → 2.4 s; 58186 tokens (12946 judge); `--pause 8`, no errors. "-dirty" was only the OFF run's PROGRESS row. Detail: `docs/TABLE_CHALLENGE.md` |
| 2026-12-01 | 507ec43 | 15 | 100% (15/15) | 100% (14/14) | 1.00 | 5.00 (n=14) | 4.86 (n=14) | **RERANK-OFF** (same code, `RERANK_ENABLED=false`; reproduces TABLE_AWARE): q04 no-answer 3/3 (relevancy 3, 1, 5); hit@10 14/14; passed 14/15; table questions hit@5 15/15, passed 12/15 over 3 runs; 62920 tokens (16610 judge); latency median 1.4 s, max 17.8 s (q06, Gemini); `--pause 8`, no errors |
| 2026-12-01 | 0255bda + eval-script options | 15 | 100% (15/15) | **100% (14/14)** | **1.00** | 5.00 (n=14) | 5.00 (n=14) | **TABLE_AWARE** (pdfplumber tables as Markdown chunks; 207 chunks, 18 table chunks; Chroma 1,159,496 B unchanged, SQLite -2.8%); table questions hit@5 5/5, and 15/15 over 3 runs each; table pass rate 12/15 (q04 0/3: document in top 5 but its table chunk is RRF #13, so no-answer; F7 target); 62773 tokens (16402 judge); latency median 1.4 s; `--pause 8`, no errors. Detail: `docs/TABLE_CHALLENGE.md` |
| 2026-12-01 | 0255bda | 15 | 100% (15/15) | 93% (13/14) | 0.93 | 5.00 (n=14) | 5.00 (n=14) | **BASELINE rerun** on this branch (`--strategy baseline`; 204 chunks, 0 table chunks); table questions hit@5 4/5, 12/15 over 3 runs; table pass rate 11/15 (q04 0/3 MISS, q11 2/3 a no-answer); q06/q07 judge and q15 `/ask` hit the rate limit and were re-asked once with `--ids --pause 10` (raw first pass: 14/15, 12/14, n=11); 67144 tokens incl. retry |
| 2026-12-01 | 1fbf6df | 15 | 100% (15/15) | 93% (13/14) | 0.93 | 4.92 (n=13) | 4.62 (n=13) | **BASELINE**; table questions hit@5 80% (4/5); 65653 tokens (15890 judge); latency median 2.3 s, max 110.0 s; asked 17:13:47-17:17:45 local; 1 judge error(s): q06 `llm_unavailable` after the retries (its hit@5 counts); q04 MISS again: no-answer, judge relevancy 1; q11 faith 4 rel 4: the answer cited the Pico W datasheet's "at least January 2028", not the guide's January 2036; q01 took 110 s (cold start). "-dirty" was only Ethan's uncommitted FINAL_PLAN.md edit |

## AI-written code

Every file or function written or substantially changed by an AI assistant. Ethan's own coach-mode
code is never on this list; coach pieces Claude wrote while coach mode was paused are.

| Date | Files | Tool | Reviewed by | Notes |
|---|---|---|---|---|
| 2026-12-01 | `backend/app/operations/` (all 7 modules, new); `config/model_prices.json`; `api_app.py` (`/ask` logging, disabled KBs, provenance, `query_id`; `PATCH /kbs/{kb_id}`, `GET /usage`; `/search` `skipped_kb_ids`; `_checked_routing` 3+ KB fix; judge logging); `route()` docstring; `count_success_by_kb` in the artifact repository; `ui/views/operations.py` (new), Documents age/source/searchable columns, Ask provenance and badges, `app.py`; `ApiClient.set_kb_enabled`/`usage`/`query_id`; `run_eval.py` (`query_id`, per-question `calls`); `test_operations_units.py`, `test_api_operations.py` (new) + UI and script test additions; `.env.example`; SPEC operations section | Claude Code | Ethan (to review) | F12, F13 |
| 2026-12-01 | `retrieval/retrieval_reranker.py` (new); `RERANK_*` in `retrieval_config.py`; re-ranking in `/ask` and `/search` (`api_app.py`); `rrf_rank`/`rerank_score` in `agent_answer.sources_for`; Ask-page rank labels and note; `ApiClient.search`; `run_eval.py` (re-rank fields, `warm_up`); `retrieval_fakes.py`, `test_api_rerank.py`, `test_retrieval_reranker.py`, `test_retrieval_reranker_model.py` + test additions; `.env.example`; TABLE_CHALLENGE "Re-ranking (F7)" | Claude Code | Ethan (to review) | F7 |
| 2026-12-01 | `ingestion_table_extraction.py`, `ingestion_structure_analysis.py`, `ingestion_strategy.py` (new); `TableSafeChunker` and `table_caption` in `ingestion_chunking.py`; `ingestion_pipeline.py` (strategy, analyzer); artifact repository (3 columns, `chunk_type`, `get_document_strategies`, `list_kb_chunks(None)`); `chunking_strategy` in Erynn's `ingestion_config_manager.py`; `chunk_type` in `indexing_vector_index.py`, `retrieval_retriever.py` (`ALL_CHUNKERS` default), `agent_answer.sources_for`; `/search` chunker and `_with_strategies` in `api_app.py`; Documents-page strategy table; `seed_corpus.py --strategy`, `run_eval.py` (`--tag/--repeat/--ids/--pause`, pass rates), `index_stats.py`; `pdf_fixtures.build_layout_pdf`; 3 new test files + test additions; `.env.example`; `docs/TABLE_CHALLENGE.md` | Claude Code | Ethan (to review), Erynn (her config) | F8, F9 |
| 2026-12-01 | `backend/app/evaluation/evaluation_judge.py`; `POST /evaluate/answer` in `api_app.py`; `judge_thinking` in `agent_config.py`, `.env.example`; `ApiClient.evaluate_answer`, the Judge section on the Ask page; `scripts/run_eval.py` (`--judge`, `--label`, context recall, per-tag summary, new table columns); `test_evaluation_judge.py`, `test_api_evaluate.py`, config, UI and eval test additions | Claude Code | Ethan (to review; approve the judge prompt) | F11 |
| 2026-12-01 | `data/eval/eval_set.jsonl` (q09-q15, `tags`, `certified`); `test_eval_set_file_is_valid` in `scripts/tests/test_run_eval.py`; MANIFEST URL check; SPEC re-plan; AGENTS.md coach-mode paragraph (ended); this file | Claude Code | Ethan; PMs or sponsor (questions) | Phase 0 |
| 2026-10-27 | `DELETE /kbs/{kb_id}/documents/{document_id}` and cleanup in `api_app.py`; `delete_document` in the status repository (Erynn's); `document_busy` in the error model and `api_errors.py`; `ApiClient.delete_document`, `document_busy` text and the Delete section on Documents; `test_api_delete_document.py` and UI test additions | Claude Code | Ethan (to review), Erynn (her repository and error model) | Delete document |
| 2026-10-26 | `scripts/start_demo.ps1`, `scripts/stop_demo.ps1`, `start_demo.bat`, `stop_demo.bat`; DEMO_SCRIPT "Quick start"; `logs/` in `.gitignore` | Claude Code | Ethan (to review) | Demo launcher |
| 2026-10-22 | `scripts/` (`demo_common`, `seed_corpus`, `run_eval`, 2 test files); `data/eval/eval_set.jsonl`; `docs/DEMO_SCRIPT.md`; `ApiClient.document_statuses` and its test; `ruff.toml`, `.gitignore`, AGENTS.md and SPEC.md check lines | Claude Code | Ethan (to review) | F6 |
| 2026-10-22 | All of `ui/` (app, config, API client, messages, both views, 6 test files); `.streamlit/config.toml`; UI lines in `requirements.txt`, `.env.example`, `ruff.toml`; SPEC and AGENTS.md check edits; `/finish-feature` SKILL.md; this trim and `PROGRESS_ARCHIVE.md` | Claude Code | Ethan (to review), Erynn (PR) | F5 and docs |
| 2026-10-22 | 504 retry (`agent_gemini.py`); thinking and timeout config (`agent_config.py`); `thinking` in `answer_question`, **`route()`** and `/ask`; `.env.example`; tests in 6 agent/API test files; SPEC and ROUTER_EXPLAINED edits | Claude Code | Ethan (to review) | F4 reliability follow-up |
| 2026-10-22 | **`route()`** and the rest of `agent_router.py`; per-call `thinking` in `agent_llm.py` and `agent_gemini.py`; `FakeLlm.thinking_levels`; router, Gemini, LLM and `/ask` tests; `docs/ROUTER_EXPLAINED.md`; MANIFEST rows; AGENTS.md and SPEC edits | Claude Code | Ethan (after Oct 27; may rewrite `route()`) | F4 routing, coach piece built while paused |
| 2026-10-20 | `backend/app/agent/` (`agent_llm`, `agent_gemini`, `agent_config`, `agent_answer`, the `agent_router` interface); `config/kb_descriptions.json`; `POST /ask` and agent wiring in `api_app.py`; `Retry-After` and 501/503 in `api_errors.py`; `llm_unavailable`; agent and `/ask` tests; requirements LLM group; `.env.example` | Claude Code | Ethan (to review) | F4 plumbing |
| 2026-10-20 | `test_retrieval_merge.py` (`TestMergeArgumentValidation`, decorator cleanup, docstring) and `test_api_search.py` real-merge and not-implemented tests (not the `merge_ranked_lists` body or checks, which Ethan wrote) | Claude Code | Ethan (to review) | F3 RRF and follow-up |
| 2026-10-20 | `backend/app/retrieval/` (config, retriever, the merge interface only); `POST /search`; Chroma `document_ids` filter; `list_success_document_ids`, `get_chunk_hits`; `not_implemented`; retrieval and `/search` tests | Claude Code | Ethan (to review) | F3 |
| 2026-10-20 | `backend/app/indexing/` (four modules); indexing step in `ingestion_pipeline.py`; `list_kb_chunks`; worker `on_finished`; `indexing_failure`; F2 wiring in `api_app.py`; indexing tests and F2 test additions; requirements indexing group | Claude Code | Ethan (to review) | F2 |
| 2026-10-20 | `backend/app/api/` (`api_app`, `api_errors`, `api_uploads`); API and inventory tests; `list_documents` and counts in the status repository and service; upload service ID helpers; `not_found`; `ruff.toml`; Ruff fixes; KB defaults; requirements | Claude Code | Ethan (to review) | F1 |
| 2026-10-20 | `AGENTS.md`, `CLAUDE.md`, `docs/SPEC.md`, `docs/PROGRESS.md`, `/decide` and `/finish-feature` skills, `.gitignore` additions, `data/corpus/MANIFEST.md` | Claude Code | Ethan | Docs and config only |
| 2026-10-15 | `ingestion_chunking.py`, `ingestion_artifact_repository.py`, `ingestion_pipeline.py`, worker wiring, tests (`4feb83c`); `kb_id` in metadata contract, status repository, upload service, config, stage contracts, tests (`2e44595`); CLAUDE.md, skills, task list, decision log (`2649814`, replaced by this setup) | Claude Code (inferred) | Ethan | To confirm |
| 2026-10-14 | `ingestion_text_extraction.py`, `pdf_fixtures.py`, extraction tests, SQLite test fix (`ee39d42`, `2faa164`) | Claude Code (inferred) | Ethan | To confirm |
| 2026-10-10 to 10-14 | Tasks 1-3 modules and tests (`294b052`, `f10217f`, `07ddd77`) | AI agent, per `294b052` | Erynn | Erynn to confirm how much |
