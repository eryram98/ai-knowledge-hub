# PROGRESS: running log

Current state only, newest first. Scope and "Done when" live in `docs/SPEC.md`. Full session logs,
measurements and the reasoning behind older decisions are in `docs/PROGRESS_ARCHIVE.md`: don't read
it unless you need that detail, and then Grep it.

## Now

- **Branch:** `ethan/f8-tables`, local-only, from `main` (`d1ea50f`, F11 merged as PR #13).
- **Current feature:** Phase 2, F8 Table Challenge + F9 recommendation. Files: new `ingestion_table_extraction.py`, `ingestion_structure_analysis.py`, `ingestion_strategy.py`; `TableSafeChunker`; pipeline, artifact repository (3 columns), retriever default, `/documents` fields, Documents page, `seed_corpus.py --strategy`, `run_eval.py --tag/--repeat`, `index_stats.py`. Risks: pdfplumber is ~40 s per datasheet; header guessed from position; schema change needs the dev DB wiped (reseed); retrieval now searches every chunker.
- **Next (final demo 2026-12-08):** Phase 2 F8 Table Challenge + F9 recommendation; Phase 3 F7 re-ranking; Phase 4 F12 usage and cost, KB enable/disable, F13 provenance and freshness; Phase 5 demo hardening. Backup video still not recorded.
- **Waiting on people:** PMs or sponsor to certify `q01`-`q15` (all `certified: false`); someone to confirm the blank MANIFEST URLs.
- **Ethan by hand:** your `.env` line 11 points at the deleted `docs/decisions.md`.
- **Live risks:** Gemini latency varies (1-79 s per `/ask`; warm up first); free-tier quota (each `/ask` is 2 calls); baseline retrieval splits datasheet tables. Final demo 2026-12-08. Old countdown: archive.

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
| F8 | Table Challenge (Claude builds; coach mode ended) | Phase 2 | | |
| F9 | Strategy recommendation (Claude builds) | Phase 2 | | |
| F7 | Re-ranking (Claude builds) | Phase 3 | | |
| F12 | Token and cost visibility, KB enable/disable | Phase 4 | | |
| F13 | Provenance and one freshness indicator | Phase 4 | | |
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
- **Eval set format (Claude, 2026-12-01):** added `tags` (`table`, `paraphrase`, `two_kb`, `off_topic`) to report groups without hand lists, and `certified` (false until the PMs or sponsor sign off).
- **F11 build (Claude, 2026-12-01):** the eval script judges through `POST /evaluate/answer` (it stays an HTTP client); the judge sees the full text of the cited chunks (every given chunk if none is cited); off-topic questions aren't judged; an answer without claims scores faithfulness 5, and declining when the chunks hold the answer scores relevancy 1; `GEMINI_JUDGE_THINKING` defaults to `low`; the eval table gains Context recall and Answer relevancy columns.
- **Delete document (Ethan, 2026-10-27):** hard delete, in order: SQLite rows (the source of truth), Chroma vectors by `document_id`, BM25 invalidate, stored upload file; each cleanup step safe to re-run; 404 unknown, 409 while queued or processing. Rejected: soft delete (a deleted-status filter in every read path adds risk and there's no recovery need yet; revisit with versioning in November) and vectors-first (a crash would leave a document that looks present but returns nothing; SQLite-first leaves only orphaned index entries a re-run can clean).
- **Demo launcher (2026-10-26):** background processes via `cmd /c` with log redirects; PIDs in `logs/demo.pids` (git-ignored); busy ports are reported, never killed; Streamlit runs `--server.headless true` (the script opens the browser itself).
- **Stack:** Python 3.11 `.venv`; FastAPI (slim); SQLite, single writer, WAL, no migrations; Chroma per KB; BM25 per KB; bge-small on CPU; Gemini free tier behind a provider interface.
- **UI:** Streamlit as an HTTP-only client (a deviation from the Phase 1 deck's JavaScript UI; the sponsor approved flexibility). Owner: Ethan, built by Claude.
- **Cost:** $0 target, about $10 cap for the semester; ask before any run over 20 LLM calls.
- **Data:** public documents only in `data/corpus/<kb_id>/` (git-ignored), with `MANIFEST.md` committed; eval set at `data/eval/eval_set.jsonl`.
- **KBs:** `it_policies` and `hw_datasheets`, config-driven, topics pending PM confirmation; names and descriptions in `config/kb_descriptions.json`.
- **Workflow:** AGENTS.md rules, SPEC.md as the source of truth, `ethan/<feature>` branches off `main`, ask before push, merge or PR. Repo lives in `C:\dev` (not OneDrive).
- **Model:** `gemini-3.5-flash-lite`, `minimal` thinking for both steps (`generate(..., thinking=)` sends Gemini's `thinking_level`), 20 s per-attempt timeout, all overridable in `.env`.
- **LLM retries:** 429, 503, 504 and network errors, `LLM_MAX_RETRIES` (3) with 2/4/8 s backoff, then 503 `llm_unavailable` with `Retry-After: 30`.
- **Router:** LLM classification from the KB descriptions with 4 few-shots and a JSON reply; an invalid reply falls back to every KB; examples only for configured KBs; no repair of bad ids.
- **`/ask` errors:** 501 until `route()` exists; 503 when the LLM stays unavailable; other LLM errors and a contract-breaking `route()` → 500.
- **`/ask` answer:** merged top 10 in the prompt; no hits → the no-answer sentence without a call; every prompted chunk returned with `cited` and a 300-character snippet.
- **Prompts:** the grounding prompt (`agent_answer.py`) and routing prompt (`agent_router.py`) are approved; changing either needs Ethan's approval. The judge prompt (`evaluation_judge.py`, F11) is not approved yet.
- **Merge contract:** `merge_ranked_lists(ranked_lists, k=60, top_n=10)` → `fused_score` and `sources`, ties by `chunk_id`; ValueError for a bad `k` or `top_n`; repeats and extra fields not policed.
- **Vector filter:** Chroma `document_id $in` the `success` IDs, plus a SQLite check; ranks reassigned 1..n.
- **`/search`:** returns 200 with the raw lists when the merge fails (`merge_error`); `kb_ids` defaults to every KB; `top_k`/`top_n` 1-100.
- **Retrieval config:** `RetrievalConfig` (`RETRIEVAL_TOP_K`, 20), separate from Erynn's `IngestionConfig`.
- **Index layout:** collection `kb_<kb_id>`, cosine, our embedder only, the model name recorded and a mismatch refused; Chroma at `backend/instance/chroma/` beside the DB.
- **BM25:** chunks of `success` documents only, invalidated when a document finishes; a hit is any chunk sharing a query term.
- **Pipeline:** `DocumentProcessor` requires an indexer and marks success only after indexing.
- **Uploads:** 202 with per-file results; a request-body cap plus a per-file chunked copy; sanitized base names; `temp_file_path` never sent to clients; source stays `"UI"`.
- **Startup:** queued documents are re-enqueued; documents left processing are failed with `internal_failure` ("interrupted by server restart").
- **Lint:** Ruff rules E and F, line length 120, E402 ignored in `backend/tests`.
- **Dev DB:** rebuilt 2026-10-22 from `data/corpus/` without RP2040; duplicate policy is `allow`, so don't re-upload indexed files.
- **PDF baseline:** pypdf text layer, no OCR. `PdfTextExtractor` and `FixedSizeCharChunker` stay as the Table Challenge baseline.

## Known issues

- Chroma test flake: `InternalError: Error finding id` from `collection.query`, rare (about 1 in 10 full runs, more in looped API tests). Re-run; never seen on the real server.
- `gemini-3.8-flash` rejects `minimal` thinking (400; set both thinking variables to `low`). `gemini-2.5-flash` is listed but returns 404 for this key.
- The Gemini SDK seems to send the client timeout as the server deadline (unverified), so a call slower than 20 s becomes a retried 504.
- `AskApiTestCase` reads `.env`; setting the thinking variables (now also `GEMINI_JUDGE_THINKING`) there would break its assertions.
- With 3 or more KBs, the router fallback would exceed the 2-KB cap and `/ask` would return 500.
- `merge_ranked_lists` accepts a NaN or infinite `k` (not reachable from `/search`).
- The RPi 5 product brief (52.9 MB) is over the 25 MB limit, so it isn't indexed.
- The API never closes its Chroma client, so the Chroma directory can't be deleted while it runs.
- `test_task1_ingestion_core.py` has `# ... existing code ...` markers and one test (since `294b052`).
- The in-memory queue isn't durable: an interrupted document must be re-uploaded.
- The upload size cap is per request (about 501 MB by default); the per-file limit applies while copying.
- The global Python has drifted from the pins (always use `.venv\Scripts\python`). Module headers say "Python 3.6 compatible" and `.idea/misc.xml` points at 3.6; fix headers when touching files.
- UI: the KB table on Documents refreshes only on a full rerun; the status table refreshes every 2 s while needed.
- UI: `ui/ui_messages.py` copies the error codes, so a new code needs a line there (otherwise the API's message shows).
- UI: `.streamlit/config.toml` is read only when Streamlit starts from the repo root, and its 25 MB must match `INGESTION_MAX_FILE_SIZE_MB`.
- q04 (approvers table in `Process_UserData.pdf`) misses hit@5 and gets the no-answer reply (2026-10-22 and the 2026-12-01 BASELINE): the table-heavy short document loses to the long policy. Demo step 5 uses it; F8 and F7 should move it. The other 4 table questions hit.
- Latency by time of day: `/ask` 29-79 s at about 11:30 and 1.4-2.0 s at 14:36 on 2026-10-22; on 2026-12-01 at 17:14 the first `/ask` took 110 s, then median 2.3 s with some 18-26 s. Cause unconfirmed.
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

## Evaluation numbers

| Date | Commit | Eval set size | Routing accuracy | Hit@5 | Context recall | Faithfulness | Answer relevancy | Notes |
|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | 1fbf6df | 15 | 100% (15/15) | 93% (13/14) | 0.93 | 4.92 (n=13) | 4.62 (n=13) | **BASELINE**; table questions hit@5 80% (4/5); 65653 tokens (15890 judge); latency median 2.3 s, max 110.0 s; asked 17:13:47-17:17:45 local; 1 judge error(s): q06 `llm_unavailable` after the retries (its hit@5 counts); q04 MISS again: no-answer, judge relevancy 1; q11 faith 4 rel 4: the answer cited the Pico W datasheet's "at least January 2028", not the guide's January 2036; q01 took 110 s (cold start). "-dirty" was only Ethan's uncommitted FINAL_PLAN.md edit |
| 2026-10-22 | 0ec3924-dirty | 8 | 100% (8/8) | 86% (6/7) | not measured | not run | not run | 24624 tokens; latency median 1.8 s, max 13.0 s; asked 14:36:08-14:36:32 local; q04 missed: top 5 were all `policy-utdbp3096.pdf`, so no-answer |

## AI-written code

Every file or function written or substantially changed by an AI assistant. Ethan's own coach-mode
code is never on this list; coach pieces Claude wrote while coach mode was paused are.

| Date | Files | Tool | Reviewed by | Notes |
|---|---|---|---|---|
| 2026-12-01 | `backend/app/evaluation/evaluation_judge.py`; `POST /evaluate/answer` in `api_app.py`; `judge_thinking` in `agent_config.py`, `.env.example`; `ApiClient.evaluate_answer`, the Judge section on the Ask page; `scripts/run_eval.py` (`--judge`, `--label`, context recall, per-tag summary, new table columns); `test_evaluation_judge.py`, `test_api_evaluate.py`, config, UI and eval test additions | Claude Code | Ethan (to review; approve the judge prompt) | F11 |
| 2026-12-01 | `data/eval/eval_set.jsonl` (q09-q15, `tags`, `certified`); `test_eval_set_file_is_valid` in `scripts/tests/test_run_eval.py`; MANIFEST URL check; SPEC re-plan; AGENTS.md coach-mode paragraph (ended); this file | Claude Code | Ethan; PMs or sponsor (questions) | Phase 0 |
| 2026-10-27 | `DELETE /kbs/{kb_id}/documents/{document_id}` and cleanup in `api_app.py`; `delete_document` in the status repository (Erynn's); `document_busy` in the error model and `api_errors.py`; `ApiClient.delete_document`, `document_busy` text and the Delete section on Documents; `test_api_delete_document.py` and UI test additions | Claude Code | Ethan (to review), Erynn (her repository and error model) | Delete document |
| 2026-10-26 | `scripts/start_demo.ps1`, `scripts/stop_demo.ps1`, `start_demo.bat`, `stop_demo.bat`; DEMO_SCRIPT "Quick start"; `logs/` in `.gitignore` | Claude Code | Ethan (to review) | Demo launcher |
| 2026-10-22 | `scripts/` (`demo_common`, `seed_corpus`, `run_eval`, 2 test files); `data/eval/eval_set.jsonl`; `docs/DEMO_SCRIPT.md`; `ApiClient.document_statuses` and its test; `ruff.toml`, `.gitignore`, AGENTS.md and SPEC.md check lines | Claude Code | Ethan (to review) | F6 |
| 2026-10-22 | All of `ui/` (app, config, API client, messages, both views, 6 test files); `.streamlit/config.toml`; UI lines in `requirements.txt`, `.env.example`, `ruff.toml`; SPEC and AGENTS.md check edits; `/finish-feature` SKILL.md; this trim and `PROGRESS_ARCHIVE.md` | Claude Code | Ethan (to review), Erynn (PR) | F5 and docs |
| 2026-10-22 | 504 retry (`agent_gemini.py`); thinking and timeout config (`agent_config.py`); `thinking` in `answer_question`, **`route()`** and `/ask`; `.env.example`; tests in 6 agent/API test files; SPEC and ROUTER_EXPLAINED edits | Claude Code | Ethan (to review) | F4 reliability follow-up |
| 2026-10-22 | **`route()`** and the rest of `agent_router.py`; per-call `thinking` in `agent_llm.py` and `agent_gemini.py`; `FakeLlm.thinking_levels`; router, Gemini, LLM and `/ask` tests; `docs/ROUTER_EXPLAINED.md`; MANIFEST rows; AGENTS.md and SPEC edits | Claude Code | Ethan (after Oct 27; may rewrite `route()`) | F4 routing, coach piece built while paused |
| 2026-10-20 | `backend/app/agent/` (`agent_llm`, `agent_gemini`, `agent_config`, `agent_answer`, the `agent_router` interface); `config/kb_descriptions.json`; `POST /ask` and agent wiring in `api_app.py`; `Retry-After` and 501/503 in `api_errors.py`; `llm_unavailable`; agent and `/ask` tests; requirements LLM group; `.env.example` | Claude Code | Ethan (to review) | F4 plumbing |
| 2026-10-20 | `test_retrieval_merge.py`: `TestMergeArgumentValidation`, decorator cleanup, docstring (not the checks in `merge_ranked_lists`, which Ethan wrote) | Claude Code | Ethan (to review) | F3 RRF follow-up |
| 2026-10-20 | `test_api_search.py`: real-merge and patched not-implemented tests (not the `merge_ranked_lists` body, which Ethan wrote) | Claude Code | Ethan (to review) | F3 RRF |
| 2026-10-20 | `backend/app/retrieval/` (config, retriever, the merge interface only); `POST /search`; Chroma `document_ids` filter; `list_success_document_ids`, `get_chunk_hits`; `not_implemented`; retrieval and `/search` tests | Claude Code | Ethan (to review) | F3 |
| 2026-10-20 | `backend/app/indexing/` (four modules); indexing step in `ingestion_pipeline.py`; `list_kb_chunks`; worker `on_finished`; `indexing_failure`; F2 wiring in `api_app.py`; indexing tests and F2 test additions; requirements indexing group | Claude Code | Ethan (to review) | F2 |
| 2026-10-20 | `backend/app/api/` (`api_app`, `api_errors`, `api_uploads`); API and inventory tests; `list_documents` and counts in the status repository and service; upload service ID helpers; `not_found`; `ruff.toml`; Ruff fixes; KB defaults; requirements | Claude Code | Ethan (to review) | F1 |
| 2026-10-20 | `AGENTS.md`, `CLAUDE.md`, `docs/SPEC.md`, `docs/PROGRESS.md`, `/decide` and `/finish-feature` skills, `.gitignore` additions, `data/corpus/MANIFEST.md` | Claude Code | Ethan | Docs and config only |
| 2026-10-15 | `ingestion_chunking.py`, `ingestion_artifact_repository.py`, `ingestion_pipeline.py`, worker wiring, tests (`4feb83c`) | Claude Code (inferred) | Ethan | To confirm |
| 2026-10-15 | `kb_id` in metadata contract, status repository, upload service, config, stage contracts, tests (`2e44595`) | Claude Code (inferred) | Ethan | To confirm |
| 2026-10-15 | CLAUDE.md, skills, task list, decision log (`2649814`) | Claude Code (inferred) | Ethan | Replaced by this setup |
| 2026-10-14 | `ingestion_text_extraction.py`, `pdf_fixtures.py`, extraction tests, SQLite test fix (`ee39d42`, `2faa164`) | Claude Code (inferred) | Ethan | To confirm |
| 2026-10-10 to 10-14 | Tasks 1-3 modules and tests (`294b052`, `f10217f`, `07ddd77`) | AI agent, per `294b052` | Erynn | Erynn to confirm how much |
