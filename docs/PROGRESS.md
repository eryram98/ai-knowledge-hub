# PROGRESS: running log

Current state only, newest first. Scope and "Done when" live in `docs/SPEC.md`. Full session logs,
measurements and the reasoning behind older decisions are in `docs/PROGRESS_ARCHIVE.md`: don't read
it unless you need that detail, and then Grep it.

## Now

- **Branch:** `ethan/answer-emphasis`, local-only, from `main` (`17e6a18`, after PR #22).
- **Current feature:** none. Ask page answer emphasis is done: answer first and larger, routing line as a caption under it (not pushed).
- **Next (final demo 2026-12-08):** restart the API so the new KB name loads (MANIFEST is re-read per request), then click through DEMO_SCRIPT once; MSE Technology's colours (question 10) wait until after the demo; Dec 7: rehearse twice (`docs/DEMO_SCRIPT.md`), record the backup video, copy "Numbers for the deck" into the slides.
- **Waiting on people:** PMs or sponsor to certify `q01`-`q15` (all `certified: false`); someone to confirm the Pico W datasheet URL (the last blank one for an indexed document; the Pi 5 brief isn't indexed). **Ethan by hand:** your `.env` line 11 points at the deleted `docs/decisions.md`.
- **Live risks:** Gemini latency varies (2-4 s on 2026-12-01 evening, 18-110 s at bad times; warm up first); free-tier quota (each `/ask` is 2 calls; back-to-back eval runs hit the rate limit, use `--pause 8`); the first query after a start loads the models (2-12 s; `start_demo.bat` now warms both up for free). A KB left disabled after a rehearsal stays disabled (the warm-up flags it). Final demo 2026-12-08. Old countdown: archive.

## Features (earlier work, tasks 1-3, extraction, chunking, kb_id: see the archive)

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
| F12 | Token and cost visibility, KB enable/disable, Operations page (Claude built) | Done | `ethan/f12-ops` | `f35a4be` (PR #16) |
| F13 | Provenance and one freshness indicator (Claude built) | Done | `ethan/f12-ops` | `f35a4be` (PR #16) |
| - | Phase 5 demo hardening: use case, DEMO_SCRIPT, ARCHITECTURE.md (MCP design), warm-up, FINAL eval, README | Done (by hand: rehearsal, video, fresh-clone test of the README) | `ethan/demo-final` | `b9d9a81` + this commit |
| - | UI polish: theme, logo, taglines, example questions, no emojis (2026-12-03) | Done (MSE colours pending) | `ethan/ui-polish` | `2739ad4` (PR #18) |
| - | Customer and Admin views, Library, Technical details, Operations charts (2026-12-06) | Done | `ethan/customer-admin-views` | `5701d5a`..`b0dc812` (PR #20) |
| - | Ask page answer emphasis: answer first and larger, routing as a caption (2026-12-08) | Done | `ethan/answer-emphasis` | this commit |
| F10 | Duplicate handling beyond the current policy | Out of scope (future work) | | |

## Decisions (current, one line each; reasoning and superseded rows in the archive)

- **Coach mode ended (Ethan, 2026-12-01):** Ethan can't write the coach pieces before Dec 8, so Claude builds F7-F13 to the decisions below and lists them as AI-written; Ethan must still explain them (FINAL_PLAN.md). Supersedes the 2026-10-22 pause and the AI split.
- **Final scope (Ethan, 2026-12-01):** Phase 1 F11; 2 F8 + F9; 3 F7; 4 F12, KB enable/disable, F13; 5 hardening. Future work only: F10 beyond the current policy, a working MCP server (architecture only), RBAC, graph retrieval, SQL/spreadsheet querying.
- **F8 (Ethan, 2026-12-01):** table-as-unit chunks: pdfplumber tables as Markdown, header row repeated in every chunk when split by rows; non-table text keeps the fixed-size baseline. Rejected: row-level chunks (lose cross-row context), LLM table summaries (ingestion cost and latency; exact values can drift).
- **F9 (Ethan, 2026-12-01):** rule-based structure analysis per document (pages, table count and share of text in tables, heading density, average line length) → recommended strategy + one-line reason on the Documents page. Rejected: LLM recommendation (cost, non-deterministic).
- **F7 (Ethan, 2026-12-01):** cross-encoder `cross-encoder/ms-marco-MiniLM-L-6-v2` on CPU; RRF top 20 in, top 10 out; `RERANK_ENABLED` toggle. Rejected: `bge-reranker-base` (about 4x slower on CPU), LLM re-ranking (cost per query).
- **F11 (Ethan, 2026-12-01):** Judge Agent = one Gemini call per answer scoring Faithfulness and Answer Relevancy 1-5 with a one-line reason, JSON; hit@5 and context recall computed without an LLM. Rejected: RAGAS (heavy, many LLM calls per question).
- **F12 (Ethan, 2026-12-01):** one SQLite query log row per `/ask` (kb_ids, tokens in/out per call, latency, estimated cost from per-model prices in config); ingestion token cost shown as 0 (local embeddings).
- **F13 (Ethan, 2026-12-01):** provenance = document, page, KB, source URL from MANIFEST, ingested-at; freshness = age since ingestion, stale past a configurable number of days.
- **Customer and Admin views (Ethan, 2026-12-06; supersedes "no other UI changes before the demo"):** sidebar "View as" (Customer default, `st.session_state`), no login, a view not security (help tooltip, ARCHITECTURE.md). Customer: Library + Ask (answer, one routing line, cited sources); Admin: Ask + collapsed Technical details, Documents, Operations; Admin opens on Ask; the Ask page is shared so a switch keeps the answer. Library hides disabled KBs (stands in for access). `paddingTop` skipped: Streamlit 1.65 has no such option and custom CSS is ruled out (Ethan). Future work: move/copy documents between KBs, per-user KB access via SSO groups. Supersedes "show every source on Ask" (2026-10-22) for customers: they see cited sources only, Admin's Technical details lists all. Claude's small calls: table snippets rebuilt one row per line (the API flattens whitespace; raw text if the shape doesn't fit), plain monospace; Library as a list, not a grid (long file names); charts in Altair with teal `#008C74` / orange `#C46A16`, one step stronger than the theme so they pass the palette validator on the paper background.
- **Ask answer emphasis (Ethan, 2026-12-08):** both views show the answer first (bordered, "Answer" caption, each line a `####` heading, no CSS), then the routing line as a caption ("Routed to X · reason", badges kept), then Sources. Claude's small calls: per-line headings so list answers stay uniform; an answer with a table or code fence stays body size; separator " — " → " · ".
- **MANIFEST URLs and KB name (Ethan, 2026-12-06, PR #21):** five URLs from Ethan's web lookup (Pico 2 datasheet, Microcontrollers product guide, UTDBP3096 verified; `Process_UserData` = the web version of the procedure, not the PDF; `policiespyramidnew` = likely source page, not confirmed to host it); Pico W stays blank. KB display name "hardware datasheets" → "Hardware datasheets" (`config/kb_descriptions.json`, read at API start, so restart the API). This also capitalises the approved answer prompt's source headers ("knowledge base: Hardware datasheets"); no other prompt text changed. Historical docs (archive, old measurements) keep the old spelling.
- **UI look (Ethan + Claude, 2026-12-03):** theme only through `.streamlit/config.toml` (no custom CSS), one locked light look for the projector; no emojis or decorative icons (Ethan: "too artificial"), only the sidebar page icons; MSE Technology colours wanted, but no logo (no sponsor asset in the repo) and no guessing: the web search found several companies named MSE, so Erynn confirms. Fonts load from Google Fonts in the browser and fall back to sans-serif offline. `[client] toolbarMode = "minimal"` (Ethan, 2026-12-06): hides the developer menu and Deploy button on the projector.
- **Phase 5 (Claude, 2026-12-01):** the two-KB demo question is "For a customer demo, which wireless chip does the Pico W use, and must confidential data be encrypted when sent over a hotel wireless network?", not Ethan's "Can I connect a Pico W to the company network for a customer demo?": the policies have no rule on connecting devices, and `/search` put no policy chunk above #10 for it (`/search` can't check routing, so the new one was asked 3 times: both KBs 3/3). Warm-up = `scripts/warm_up.py` (one free `/search` per enabled KB, a pass = vector hits + re-rank applied; offline proven because `start_demo` starts the API with `HF_HUB_OFFLINE=1`), then the existing Gemini warm-up question is kept (key, quota and latency check, 2 calls, lands in the query log). MCP = thin HTTP adapter over the REST API, not an in-process refactor (single SQLite writer, models loaded once).
- **F12/F13 build (Claude, 2026-12-01):** prices in `config/model_prices.json` (Google's paid-tier page, checked 2026-12-01; free tier is $0, so costs are paid-tier estimates); one `query_log` row per `/ask` incl. off-topic, all-disabled and LLM-error outcomes; the judge joins its `/ask` row via `query_id` (else its own row); a two-KB question counts in both KBs' rows; "today" = local midnight; a disabled KB still takes uploads; few-shots naming a disabled KB drop out (existing rule, prompt text unchanged); a fallback may exceed 2 KBs; `ingested_at` = time of `success`, stale = age > `FRESHNESS_STALE_DAYS` (180); MANIFEST matched by KB + file name; latest eval = newest full run file, else PROGRESS; additive tables, no reseed.
- **F7 build (Claude, 2026-12-01):** cross-encoder sees the chunk text only (no document name); model loads once on first use like the embedder (warm-up is Phase 5); `/search` keeps `merged` = RRF (all candidates) and adds `reranked` + a per-request `rerank` override; RRF keeps max(top_n, `RERANK_CANDIDATES`); a model failure is logged and falls back to RRF order (`rerank.error`, canonical body); raw logit scores shown; hit@5 and the pass rule left unchanged after seeing the results (hit@10 reported as a diagnostic only).
- **F8 build (Claude, 2026-12-01):** pdfplumber 0.11.10 (0.11.11 under two weeks old); table chunk limit = the text chunk size (1000); header = row 0 + following rows with a blank first cell (max 4), merged cells spread by x-position; cross-page merge when a table ends in the bottom quarter and the next starts in the top quarter (header-only part mapped by x, else same column count); caption adds the document's own "Table N." title; a boxed list (most rows one filled cell) stays text.
- **Retrieval across strategies (Claude, 2026-12-01):** `Retriever` and `/search` default to `chunker=None` = every document's own chunks (a document is processed once, with one strategy), so `/ask` sees both strategies; an explicit `chunker` still narrows. `chunk_type` on hits and `/ask` sources.
- **F9 rules (Claude, 2026-12-01):** non-PDF or no tables → baseline; table text ≥ 15% or ≥ 3 tables → table_aware; tables + avg line < 45 chars → table_aware; else baseline. Baseline PDFs still get pdfplumber table detection so advice doesn't depend on the applied strategy; an analyzer failure is recorded, never fails the document. Thresholds set on this corpus.
- **Eval pass rule (Claude, 2026-12-01):** a run passes when routed right, hit@5, answered (not no-answer) and, with the judge, faithfulness and relevancy ≥ 4. `run_eval.py --tag/--repeat` give pass rates; `--ids/--pause` re-ask rate-limited questions (used once for the BASELINE rerun, disclosed).
- **F11 build (Claude, 2026-12-01):** the eval script judges through `POST /evaluate/answer` (it stays an HTTP client); the judge sees the full text of the cited chunks (every given chunk if none is cited); off-topic questions aren't judged; an answer without claims scores faithfulness 5, and declining when the chunks hold the answer scores relevancy 1; `GEMINI_JUDGE_THINKING` defaults to `low`; the eval table gains Context recall and Answer relevancy columns.
- **Implementation decisions also in SPEC.md section 2** (stack, model, LLM retries, `/ask`, merge contract, retrieval, index layout, BM25, pipeline, uploads, lint, workflow): one-line versions moved to the archive 2026-12-01, "Decisions moved from PROGRESS.md (Phase 5 trim)".
- **UI:** Streamlit as an HTTP-only client (a deviation from the Phase 1 deck's JavaScript UI; the sponsor approved flexibility). Owner: Ethan, built by Claude.
- **Cost and data:** $0 target, about $10 cap for the semester; ask before any run over 20 LLM calls. Public documents only in `data/corpus/<kb_id>/` (git-ignored), with `MANIFEST.md` committed; eval set at `data/eval/eval_set.jsonl`.
- **KBs:** `it_policies` and `hw_datasheets`, config-driven, topics pending PM confirmation; names and descriptions in `config/kb_descriptions.json`.
- **Router:** LLM classification from the KB descriptions with 4 few-shots and a JSON reply; an invalid reply falls back to every KB; examples only for configured KBs; no repair of bad ids.
- **Prompts:** the grounding prompt (`agent_answer.py`) and routing prompt (`agent_router.py`) are approved; changing either needs Ethan's approval. The judge prompt (`evaluation_judge.py`, F11) is not approved yet.
- **Dev DB:** reseeded 2026-12-01 with `table_aware` from `data/corpus/` (7 documents, RP2040 not on disk, Pi 5 brief too big); duplicate policy is `allow`, so don't re-upload indexed files.
- **PDF baseline:** pypdf text layer, no OCR. `PdfTextExtractor` and `FixedSizeCharChunker` stay as the Table Challenge baseline (`INGESTION_CHUNKING_STRATEGY=baseline`); `table_aware` registers beside them.

## Known issues

- Chroma test flake: `InternalError: Error finding id` from `collection.query`, rare (about 1 in 10 full runs, more in looped API tests). Re-run; never seen on the real server. 2026-12-06: one backend error in 1 of 8 runs, no backend change, traceback not captured (presumably this flake).
- `gemini-3.8-flash` rejects `minimal` thinking (400; set both thinking variables to `low`). `gemini-2.5-flash` is listed but returns 404 for this key.
- The Gemini SDK seems to send the client timeout as the server deadline (unverified), so a call slower than 20 s becomes a retried 504.
- `AskApiTestCase` reads `.env`; setting the thinking variables (now also `GEMINI_JUDGE_THINKING`) there would break its assertions.
- `merge_ranked_lists` accepts a NaN or infinite `k` (not reachable from `/search`).
- The API never closes its Chroma client, so the Chroma directory can't be deleted while it runs.
- `test_task1_ingestion_core.py` has `# ... existing code ...` markers and one test (since `294b052`).
- The in-memory queue isn't durable: an interrupted document must be re-uploaded. The upload size cap is per request (about 501 MB by default); the per-file limit applies while copying.
- The global Python has drifted from the pins (always use `.venv\Scripts\python`). Module headers say "Python 3.6 compatible" and `.idea/misc.xml` points at 3.6; fix headers when touching files.
- UI: the KB table on Documents refreshes only on a full rerun; the status table refreshes every 2 s while needed.
- UI: `ui/ui_messages.py` copies the error codes, so a new code needs a line there (otherwise the API's message shows). `.streamlit/config.toml` is read only when Streamlit starts from the repo root, and its 25 MB must match `INGESTION_MAX_FILE_SIZE_MB`.
- Re-ranking lowers hit@5 to 12/14: the cross-encoder ranks `policy-utdbp3096.pdf` prose above q04's table chunk (#9) and q07's Pico W chunks (#9, #10). Both are among the 10 the model sees and both are answered, but hit@5 and the pass rule count them as misses. Re-ranking adds about 0.7 s (it_policies) to 1.0-1.8 s (hw_datasheets, longer chunks) per query on CPU.
- The judge is not consistent: it scored q04's identical decline relevancy 5 once and 1 twice (2026-12-01). The judge prompt is still unapproved. Old DB copies in `backend/instance_backup/` predate the F8 columns and won't open with the new code.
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
10. For Erynn (sponsor contact): MSE Technology's brand colours (hex) or the exact website; the search found several companies named MSE (one in Butte, Montana). *Rec:* ask the sponsor this week; the swap is the colour lines in `.streamlit/config.toml`.

## Evaluation numbers

| Date | Commit | Eval set size | Routing accuracy | Hit@5 | Context recall | Faithfulness | Answer relevancy | Notes |
|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | b9d9a81-dirty | 15 | 100% (15/15) | 86% (12/14) | 0.89 | 5.00 (n=14) | 5.00 (n=14) | **FINAL** (`table_aware` + re-ranking, the demo setup): hit@10 14/14; passed 13/15 (q04 and q07 MISS on hit@5 only, both answered: q04 "approved by the UTD Attorney [9]", table chunk RRF #13 → #9); table questions hit@5 4/5, all 5 judged 5/5; re-rank on, applied 14/15 (q08 off-topic), median 1071 ms (max 1818 ms); 58243 tokens (12970 judge), est. $0.00145 per question incl. judge (paid-tier prices, $0 billed); latency median 2.7 s, max 3.6 s; asked 22:39:11-22:41:52 local, `--pause 8`, no errors. "-dirty" = uncommitted docs only. Run file `eval_20261201_224202.json` |
| 2026-12-01 | 507ec43-dirty | 15 | 100% (15/15) | 86% (12/14) | 0.89 | 5.00 (n=14) | 5.00 (n=14) | **RERANK-ON** (F7: cross-encoder over the RRF top 20, top 10 to the model; `table_aware` chunks): **q04 answered for the first time, 3/3** ("the UTD Attorney is the authorized approver [9]"; its table chunk RRF #13 → #9), but hit@5 counts it MISS (expected document now #9) and q07 too (Pico W chunk #9-#10; both parts still answered); hit@10 14/14; passed 13/15; table questions hit@5 12/15 and passed 12/15 over 3 runs (q04 0/3 on hit@5 only); re-rank latency median 1,097 ms (max 1,828; table runs 1,029), `/ask` median 1.4 → 2.4 s; 58186 tokens (12946 judge); `--pause 8`, no errors. "-dirty" was only the OFF run's PROGRESS row. Detail: `docs/TABLE_CHALLENGE.md` |
| 2026-12-01 | 507ec43 | 15 | 100% (15/15) | 100% (14/14) | 1.00 | 5.00 (n=14) | 4.86 (n=14) | **RERANK-OFF** (same code, `RERANK_ENABLED=false`; reproduces TABLE_AWARE): q04 no-answer 3/3 (relevancy 3, 1, 5); hit@10 14/14; passed 14/15; table questions hit@5 15/15, passed 12/15 over 3 runs; 62920 tokens (16610 judge); latency median 1.4 s, max 17.8 s (q06, Gemini); `--pause 8`, no errors |
| 2026-12-01 | 0255bda + eval-script options | 15 | 100% (15/15) | **100% (14/14)** | **1.00** | 5.00 (n=14) | 5.00 (n=14) | **TABLE_AWARE** (pdfplumber tables as Markdown chunks; 207 chunks, 18 table chunks; Chroma 1,159,496 B unchanged, SQLite -2.8%); table questions hit@5 5/5, and 15/15 over 3 runs each; table pass rate 12/15 (q04 0/3: document in top 5 but its table chunk is RRF #13, so no-answer; F7 target); 62773 tokens (16402 judge); latency median 1.4 s; `--pause 8`, no errors. Detail: `docs/TABLE_CHALLENGE.md` |
| 2026-12-01 | 1fbf6df | 15 | 100% (15/15) | 93% (13/14) | 0.93 | 4.92 (n=13) | 4.62 (n=13) | **BASELINE**; table questions hit@5 80% (4/5); 65653 tokens (15890 judge); latency median 2.3 s, max 110.0 s; asked 17:13:47-17:17:45 local; 1 judge error(s): q06 `llm_unavailable` after the retries (its hit@5 counts); q04 MISS again: no-answer, judge relevancy 1; q11 faith 4 rel 4: the answer cited the Pico W datasheet's "at least January 2028", not the guide's January 2036; q01 took 110 s (cold start). "-dirty" was only Ethan's uncommitted FINAL_PLAN.md edit |

## Numbers for the deck (Dec 8)

Quote these. Runs are 2026-12-01 on the 15-question set (`certified: false` until the PMs or sponsor sign off).
FINAL = `eval_20261201_224202.json` (code `b9d9a81`, `table_aware` + re-ranking, the demo setup).

| Metric | Value | Source |
|---|---|---|
| Routing accuracy | 100% (15/15), in every run since BASELINE; two-KB demo question 3/3 to both KBs | FINAL; Phase 5 check |
| Hit@5 | 86% (12/14) with re-ranking; 100% (14/14) without; 93% (13/14) baseline chunks | FINAL; RERANK-OFF; BASELINE |
| Hit@10 (the 10 the model sees) | 14/14 | FINAL (also RERANK-ON/OFF) |
| Context recall | 0.89; 1.00 without re-ranking; 0.93 baseline | FINAL; RERANK-OFF; BASELINE |
| Faithfulness / answer relevancy (judge, 1-5) | 5.00 / 5.00 (n=14); baseline 4.92 / 4.62 (n=13) | FINAL; BASELINE |
| Passed (routed, hit@5, answered, judge ≥ 4) | 13/15 (q04, q07 fail hit@5 only; both answered) | FINAL |
| Table questions | hit@5 baseline 12/15 → table_aware 15/15 (3 runs each); pass rate 11/15 → 12/15 → 12/15 with re-ranking; FINAL: 4/5 hit@5, all 5 answered, judged 5/5 | TABLE_CHALLENGE.md; FINAL |
| q04 before / after | baseline: not answered 0/3; table_aware: chunk is vector #1 but RRF #13, not answered 0/3; + re-ranking: RRF #13 → #9, answered 3/3 and in FINAL | TABLE_CHALLENGE.md; FINAL |
| `/ask` latency | median 2.7 s (max 3.6 s) with re-ranking; 1.4 s without | FINAL; RERANK-OFF |
| Re-ranking added latency | median 1,071 ms (max 1,818 ms); it_policies about 0.7 s, hw_datasheets 1.0-1.8 s | FINAL |
| Cost per question | est. $0.00145 incl. judge (3,018 `/ask` tokens per question); full 15-question eval with judge $0.022; billed $0 (free tier); ingestion $0 (local models) | FINAL via `GET /usage`; prices `config/model_prices.json` |
| Chunks | 207 (hw 162 / it 45), 18 table chunks (16 / 2), 7 documents; baseline 204 and 0; Chroma size unchanged (1,159,496 B) | TABLE_CHALLENGE.md, `index_stats.py` |
| Tests | 690: backend 533 (6 opt-in skipped), UI 97, scripts 60; Ruff clean | Checks 2026-12-06 on `main` after PR #20 and #21 |

## AI-written code

Every file or function written or substantially changed by an AI assistant. Ethan's own coach-mode
code is never on this list; coach pieces Claude wrote while coach mode was paused are.

| Date | Files | Tool | Reviewed by | Notes |
|---|---|---|---|---|
| 2026-12-08 | `ui/views/ask.py` (`emphasize_answer`, `show_answer` order, routing separator); `ui/tests/test_ui_pages.py` (`in_page_order`, customer routing/order assertions, list-and-table answer test) | Claude Code | Ethan (to review) | Ask answer emphasis |
| 2026-12-06 | `ui/app.py` (View as, navigation); `ui/ui_view.py`, `ui/ui_format.py`, `ui/views/library.py` (new); `ui/views/ask.py` (customer layout, `table_snippet`, Technical details, compact judge), `documents.py` (columns, Advice chip, Manage documents), `operations.py` (card rows, formatting, Details, charts); `ui/tests/test_ui_format.py` (new), `test_ui_pages.py` (view, Library, chart tests; Ask tests moved to Admin), `ui_fakes.py` (documents per KB); DEMO_SCRIPT flow, ARCHITECTURE UI views + future work; SPEC UI paragraph, F5, F7, F13; then (PR #21) MANIFEST URLs and notes, `kb_descriptions.json` name, the name in `agent_fakes.py` and 6 assertions in 4 backend test files; KB name in DEMO_SCRIPT | Claude Code | Ethan (to review) | Customer and Admin views, MANIFEST, KB name |
| 2026-12-03 | `.streamlit/config.toml` theme; `ui/assets/logo.svg`, `logo_icon.svg` (new); `ui/app.py` (logo, sidebar tagline); taglines and example questions (`use_example`) in `ui/views/ask.py`, captions in `documents.py`, `operations.py`; plain status labels in `ui_messages.py`; `test_example_fills_the_question_box_and_can_be_picked_again` and two label assertions in `test_ui_pages.py` | Claude Code | Ethan (to review) | UI polish |
| 2026-12-01 | `scripts/warm_up.py`, `scripts/tests/test_warm_up.py` (new); warm-up step in `scripts/start_demo.ps1`; `README.md`, `docs/ARCHITECTURE.md` (new); `docs/DEMO_SCRIPT.md` (rewritten for Dec 8); this file's numbers list and trim | Claude Code | Ethan (to review) | Phase 5 |
| 2026-12-01 | `backend/app/operations/` (all 7 modules, new); `config/model_prices.json`; `api_app.py` (`/ask` logging, disabled KBs, provenance, `query_id`; `PATCH /kbs/{kb_id}`, `GET /usage`; `/search` `skipped_kb_ids`; `_checked_routing` 3+ KB fix; judge logging); `route()` docstring; `count_success_by_kb` in the artifact repository; `ui/views/operations.py` (new), Documents age/source/searchable columns, Ask provenance and badges, `app.py`; `ApiClient.set_kb_enabled`/`usage`/`query_id`; `run_eval.py` (`query_id`, per-question `calls`); `test_operations_units.py`, `test_api_operations.py` (new) + UI and script test additions; `.env.example`; SPEC operations section | Claude Code | Ethan (to review) | F12, F13 |
| 2026-12-01 | `retrieval/retrieval_reranker.py` (new); `RERANK_*` in `retrieval_config.py`; re-ranking in `/ask` and `/search` (`api_app.py`); `rrf_rank`/`rerank_score` in `agent_answer.sources_for`; Ask-page rank labels and note; `ApiClient.search`; `run_eval.py` (re-rank fields, `warm_up`); `retrieval_fakes.py`, `test_api_rerank.py`, `test_retrieval_reranker.py`, `test_retrieval_reranker_model.py` + test additions; `.env.example`; TABLE_CHALLENGE "Re-ranking (F7)" | Claude Code | Ethan (to review) | F7 |
| 2026-12-01 | `ingestion_table_extraction.py`, `ingestion_structure_analysis.py`, `ingestion_strategy.py` (new); `TableSafeChunker` and `table_caption` in `ingestion_chunking.py`; `ingestion_pipeline.py` (strategy, analyzer); artifact repository (3 columns, `chunk_type`, `get_document_strategies`, `list_kb_chunks(None)`); `chunking_strategy` in Erynn's `ingestion_config_manager.py`; `chunk_type` in `indexing_vector_index.py`, `retrieval_retriever.py` (`ALL_CHUNKERS` default), `agent_answer.sources_for`; `/search` chunker and `_with_strategies` in `api_app.py`; Documents-page strategy table; `seed_corpus.py --strategy`, `run_eval.py` (`--tag/--repeat/--ids/--pause`, pass rates), `index_stats.py`; `pdf_fixtures.build_layout_pdf`; 3 new test files + test additions; `.env.example`; `docs/TABLE_CHALLENGE.md` | Claude Code | Ethan (to review), Erynn (her config) | F8, F9 |
| 2026-12-01 | `backend/app/evaluation/evaluation_judge.py`; `POST /evaluate/answer` in `api_app.py`; `judge_thinking` in `agent_config.py`, `.env.example`; `ApiClient.evaluate_answer`, the Judge section on the Ask page; `scripts/run_eval.py` (`--judge`, `--label`, context recall, per-tag summary, new table columns); `test_evaluation_judge.py`, `test_api_evaluate.py`, config, UI and eval test additions | Claude Code | Ethan (to review; approve the judge prompt) | F11 |
| 2026-12-01 | `data/eval/eval_set.jsonl` (q09-q15, `tags`, `certified`); `test_eval_set_file_is_valid` in `scripts/tests/test_run_eval.py`; MANIFEST URL check; SPEC re-plan; AGENTS.md coach-mode paragraph (ended); this file | Claude Code | Ethan; PMs or sponsor (questions) | Phase 0 |
| 2026-10-10 to 10-27 | Rows for F1-F6, routing, extraction, chunking, tasks 1-3, demo launcher, delete document: moved to `PROGRESS_ARCHIVE.md`, "AI-written code (rows before 2026-10-26)" | | | Moved 2026-12-01 and 2026-12-06 to keep this file under 150 lines |
