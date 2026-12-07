# SPEC: Centralized GenAI Knowledge Platform and Enterprise Knowledge Agent

Source of truth for scope, architecture and the feature order. The running log is
`docs/PROGRESS.md`. The working rules are `AGENTS.md`.

Sponsor: MSE Technology. Course: BUAN/MIS 6399, Fall 2026.
Milestones: progress-report demo **2026-10-27** (solid MVP). Final demo and sponsor
walkthrough **2026-12-08**. The final build plan, phase by phase, is `docs/FINAL_PLAN.md`;
section 6 below holds its scope and "Done when".

## 1. Goal, users and value

**Goal.** Build a shared, governed knowledge layer that several consumers use the
same way: a Streamlit UI, a REST API and a routing Knowledge Agent. Documents go into
separate knowledge bases (KBs). A question is routed to the right KB or KBs without
the user choosing, answered from retrieved passages only, and returned with visible
sources.

**Users.**
- Knowledge admins upload documents into a KB and watch them get processed.
- Employees ask questions and get grounded answers with sources.
- Developers and other agents call the same layer through the REST API (and, in
  future, MCP).

**Value for MSE Technology.**
- One ingestion and retrieval layer instead of a separate chatbot per team.
- Answers are traceable to a document and page, so they can be checked.
- KBs stay separate but are searchable together, so it scales to more domains.
- The evaluation numbers (routing accuracy, hit@5 and later faithfulness) show
  whether answers can be trusted.
- The Table Challenge result shows how to handle table-heavy technical documents.

### Sponsor minimum (what the final demo must show)
1. Two separate, independently searchable KBs built from public PDF, TXT and MD files.
2. A displayed chunking and indexing strategy recommendation per document.
3. One working Table Challenge approach, measured against the naive baseline.
4. Hybrid retrieval: BM25 plus vector search, merged with RRF, then re-ranked.
5. A routing Knowledge Agent that picks the right KB or KBs.
6. Grounded answers with visible sources.
7. Later: certified questions, a Judge Agent, provenance, a freshness indicator, and
   token and cost visibility.

## 2. Stack and how to run

| Layer | Choice |
|---|---|
| Language | Python 3.11, project `.venv` |
| API | FastAPI (slim: `fastapi` + `uvicorn` + `python-multipart`, from F1) |
| Database | SQLite, single writer, local. Dev DB at `backend/instance/ingestion.sqlite3` (git-ignored). No migrations: a schema change means deleting the dev DB. |
| Text extraction | pypdf (baseline), pdfplumber `0.11.10` for tables (`table_aware`, F8), plain TXT and MD |
| Embeddings | `BAAI/bge-small-en-v1.5`, local on CPU, via sentence-transformers (from F2). 384 dimensions, normalized; the bge query instruction goes on queries only. The model name is a code constant, not `.env`. |
| Vector store | Chroma, persistent on disk at `backend/instance/chroma/` (git-ignored), one collection `kb_<kb_id>` per KB, cosine distance, vectors from our embedder (Chroma's own embedder is off). Chunk text stays in SQLite. |
| Keyword search | BM25 (`rank-bm25`), one in-memory index per KB and chunker, built lazily from SQLite chunks of `success` documents |
| LLM | Gemini Flash (the current model from AI Studio's model list) through the Gemini API free tier, behind a provider interface. Claude Haiku or Ollama can be swapped in through `.env`. |
| UI | Streamlit, HTTP-only client of the API |
| Tests | `unittest`. The LLM is mocked in every test. |
| Lint | Ruff, rules E and F (added at the start of F1) |

**KBs** are config-driven through `INGESTION_ALLOWED_KB_IDS`:
- `it_policies`: public university IT policies and procedures.
- `hw_datasheets`: public hardware datasheets.

Both topics are pending PM confirmation.

**Planned dependencies.** Each is added in its feature, and Ethan confirms it when it
is added.

| Feature | Dependency |
|---|---|
| F1 | `fastapi`, `uvicorn`, `python-multipart` (replace `fastapi[standard]`), `httpx` (TestClient), `ruff` |
| F2 | `sentence-transformers==6.1.0`, `torch==2.14.1`, `chromadb==1.5.9`, `rank-bm25==0.2.2` (Chroma also pulls in `uvicorn[standard]`, opentelemetry, kubernetes and grpcio) |
| F4 | `google-genai==2.28.0` (2.31.0 was less than two weeks old on 2026-10-20) |
| F5 | `streamlit==1.65.0` (needs 1.37 or later for `st.fragment(run_every=...)`; 1.66.x was less than two weeks old on 2026-10-22). Adds about 255 MB to the venv. |
| F8 | `pdfplumber==0.11.10` (approved by Ethan; 0.11.11 was under two weeks old on 2026-12-01). Pulls in `pdfminer.six` and `pypdfium2`. |
| F7 | none: the cross-encoder runs through the existing `sentence-transformers` |
| F12, F13 | none |

**How to run** (Windows PowerShell, repo root):

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env    # then set GEMINI_API_KEY and check the KB IDs
.venv\Scripts\python -m unittest discover -s backend\tests
.venv\Scripts\python -m unittest discover -s ui\tests     # UI tests + headless smoke test (F5)
.venv\Scripts\python -m unittest discover -s scripts\tests  # seed and eval script tests (F6)
.venv\Scripts\python -m ruff check backend ui scripts
.venv\Scripts\python -m uvicorn api.api_app:create_app --factory --app-dir backend\app --port 8000
.venv\Scripts\python -m streamlit run ui\app.py          # UI (F5), second terminal, API must be running
```

**Indexing notes (F2).**
- The install is large: a fresh venv from requirements.txt measured 1,334 MB (torch is
  506 MB of that) and took about 6.5 minutes on the dev laptop.
- PyPI's Windows torch wheels are CPU-only. **On Linux**, install the CPU wheel first, or
  pip pulls the multi-GB CUDA build:
  `pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu`, then
  `pip install -r requirements.txt`.
- The first processed document downloads bge-small (about 128 MB) into the Hugging Face
  cache, `%USERPROFILE%\.cache\huggingface`. Once it is cached, set `HF_HUB_OFFLINE=1`
  for the demo so a network hiccup can't stop model loading.
- The model loads on the first document, not at startup (about 10 s on the dev laptop).
- Changing the embedding model means deleting `backend/instance/chroma/` and
  re-processing: the vector index refuses a collection built with another model.
- The opt-in real-model test: `$env:RUN_MODEL_TESTS='1'` then
  `.venv\Scripts\python -m unittest discover -s backend\tests -p test_indexing_model_integration.py`.

The last command starts the API at `http://127.0.0.1:8000`, with interactive docs at
`/docs`. The background worker starts and stops with it. Run **one process only**: no
`--workers`. Each process would get its own in-memory queue and worker thread.
Uploaded files go to `backend/instance/uploads/<document_id>/` (git-ignored). On startup,
documents still `processing` from a crashed or killed run are marked `failed`
(`internal_failure`, "interrupted by server restart") and their vectors removed;
re-upload them to process again. An embedding or indexing error fails the document with
`indexing_failure`.

**Chunking strategy (F8, F9).** `INGESTION_CHUNKING_STRATEGY` = `table_aware` (default) or `baseline`, applied when a
document is processed and stored with it; `scripts\seed_corpus.py --strategy baseline` reseeds with the baseline.
Every document also gets a rule-based recommendation (shown on the Documents page). `scripts\index_stats.py` prints
chunk and table-chunk counts and the index size on disk. Method, numbers and limitations: `docs/TABLE_CHALLENGE.md`.

**Re-ranking (F7).** `RERANK_ENABLED` (default true) and `RERANK_CANDIDATES` (1-100, default 20) in `.env`. RRF keeps
its top `RERANK_CANDIDATES`; the cross-encoder `cross-encoder/ms-marco-MiniLM-L-6-v2` (a code constant, CPU, through
sentence-transformers) scores each (question, chunk) pair, and `/ask` sends the best 10 to the model. The model
(about 90 MB) downloads into the Hugging Face cache on first use and loads once per process on the first query
(about 2-12 s); after that `HF_HUB_OFFLINE=1` works. If it fails, `/ask` uses the RRF order and says so
(`rerank.error`). It adds about 1.1 s per query (median, warm, 2026-12-01). Opt-in real-model test:
`$env:RUN_MODEL_TESTS='1'` then `.venv\Scripts\python -m unittest discover -s backend\tests -p test_retrieval_reranker_model.py`.
Numbers: `docs/TABLE_CHALLENGE.md`, "Re-ranking (F7)".

**Operations (F12, F13).** Every `/ask` writes one row to the `query_log` table (same SQLite file; created if missing,
so the dev DB needs no reseed): time, question, routed `kb_ids`, outcome, tokens in and out per LLM call (route,
answer, and judge when `POST /evaluate/answer` names the `/ask`'s `query_id`), re-rank latency, total latency and the
estimated cost. Cost = input tokens x input price + output tokens x output price (thinking tokens are output tokens),
from `config/model_prices.json` (`MODEL_PRICES_PATH` overrides it). **Prices (USD per 1M tokens, paid tier, Standard),
from https://aistudio.google.com/docs/pricing (ai.google.dev/gemini-api/docs/pricing redirects there), checked
2026-12-01:** `gemini-3.5-flash-lite` $0.30 in / $2.50 out; `gemini-3.8-flash` and `gemini-3.6-flash` $0.75 / $3.75
through 2026-12-31 ($1.50 / $7.50 from 2027-01-01). The free tier this project uses is billed $0, so every cost shown is
what the same calls would cost on the paid tier. A model without a price gets a null cost and is listed. Ingestion makes
no LLM calls (local bge-small embeddings and the local cross-encoder), so it shows 0 model tokens and $0. The
`kb_settings` table stores the KB enable/disable flag (no row = enabled). A disabled KB keeps its documents and still
takes uploads, but `/ask` offers only enabled KBs to the router (few-shot examples naming a disabled KB drop out, as for
an unconfigured KB) and `/search` skips it; with every KB disabled, `/ask` returns the no-answer sentence without an LLM
call. A routing fallback searches every enabled KB, however many (more than 2 is accepted for a fallback only).
Provenance: each `/ask` source and document carries `source_url` (from `data/corpus/MANIFEST.md`, matched by KB and
file name, null when blank or not listed; re-read when the file changes), `ingested_at` (when processing reached
`success`), `age_days` and `stale` (age past `FRESHNESS_STALE_DAYS`, default 180). Freshness is age since ingestion,
not the document's publication date, and reseeding resets it.

**UI (F5).** The Streamlit command above opens `http://localhost:8501` in one of two views, picked by a sidebar
"View as" switch (Customer by default, kept in `st.session_state`). **Customer:** Library (enabled KBs and their
ready documents, read-only; a disabled KB is hidden) and Ask (the answer, one routing line, the cited sources).
**Admin:** Ask (the same, plus a collapsed "Technical details" section), Documents and Operations (F12). The switch
is a view, not security: there is no login and the API behind both views is the same (`docs/ARCHITECTURE.md`). It
reads `API_BASE_URL` from `.env` (default `http://127.0.0.1:8000`) and
talks to the API over HTTP only; nothing under `ui/` imports a backend module (a test checks
this). Usage statistics are off in `.streamlit/config.toml`, which Streamlit reads when started
from the repo root. The status table refreshes every 2 s while a document of the selected KB is
queued or processing, and stops when all are done. The smoke test in `ui\tests` starts
`streamlit run ui\app.py` headless on a free port and checks `/_stcore/health`.

**LLM (F4).** `.env` sets `LLM_PROVIDER` (`gemini`), `GEMINI_MODEL` (default
`gemini-3.5-flash-lite`), `GEMINI_API_KEY`, `GEMINI_ROUTER_THINKING` and `GEMINI_ANSWER_THINKING`
(default `minimal` for both), `GEMINI_TIMEOUT_SECONDS` (per attempt, default 20) and `LLM_MAX_RETRIES` (default 3; 429, 503, 504 and network
errors are retried after 2, 4, 8 s plus jitter, then `/ask` returns 503 `llm_unavailable`). The Gemini client is created on the first `/ask`, so the app
starts without a key. KB display names and descriptions live in the committed
`config/kb_descriptions.json` (`KB_DESCRIPTIONS_PATH` overrides it). A configured KB without an
entry stops the app at startup. The grounding prompt is in `backend/app/agent/agent_answer.py`;
Ethan approved it on 2026-10-20, so changing it needs his approval. The routing prompt is in
`backend/app/agent/agent_router.py` (Ethan's design, approved 2026-10-22; same rule).
`llm.generate(..., thinking=...)` takes a per-call thinking level (`None` for the model's default, or
`minimal`, `low`, `medium`, `high`, sent as Gemini's `thinking_level`). Both steps default to `minimal`. `gemini-3.8-flash` rejects `minimal` with a 400, so switching
back to it means setting both thinking variables to `low`.
How routing works and why: `docs/ROUTER_EXPLAINED.md`.

**API (F1).** Every error uses the canonical body `{code, message, details}` (plus
`field` or `file_name` when relevant). Status codes: `unknown_kb`, `validation_failed`
and `batch_limit_exceeded` → 400; `not_found` → 404; `file_too_large` → 413;
`internal_failure` → 500; `not_implemented` → 501; `llm_unavailable` → 503 with
`Retry-After: 30` (F4).

| Endpoint | Returns |
|---|---|
| `POST /documents` (multipart: `kb_id`, one or more `files`) | 202 with per-file accepted or rejected results, even if every file was rejected. Every accepted file is enqueued. A request-level problem (unknown KB, too many files, body over the size cap) returns the canonical error instead. |
| `GET /documents?kb_id=` | `{documents: [...]}`, newest first, without history |
| `GET /documents/status?document_id=a&document_id=b` | Batch status: counts, progress, `missing_document_ids` |
| `GET /documents/{id}` | Status, timestamps, `failure_code`, `failure_reason` and history. F8/F9 (also on every `GET /documents` entry): `chunking_strategy` (applied), `recommended_strategy`, `recommendation_reason`, `structure` `{page_count, table_count, table_char_share, heading_density, avg_line_length}`, `chunk_count`, `table_chunk_count`; all null until the document is processed |
| `GET /kbs` | `{kbs: [{kb_id, name, description, enabled, counts: {queued, processing, success, failed}, total}]}` in config order. `name` and `description` come from `config/kb_descriptions.json` (F4); `enabled` is the stored flag (F12, default true). |
| `PATCH /kbs/{kb_id}` (JSON: `{"enabled": bool}`, a JSON boolean only) | F12: stores the flag and returns the KB as `GET /kbs` lists it. 400 `unknown_kb` for a KB that isn't configured, 400 `validation_failed` for anything but a boolean. |
| `GET /usage` | F12: `{generated_at, today_since, today, all_time, per_kb: [{kb_id, name, enabled, today, all_time}], unrouted: {today, all_time}, ingestion: [{kb_id, name, documents, chunks, table_chunks, model_tokens: 0, estimated_cost_usd: 0}], ingestion_note, recent_queries (newest 20), prices: {source, checked_on, tier, models}, price_note, latest_eval}`. Each period is `{queries, judge_only_calls, errors, input_tokens, output_tokens, tokens_by_step: {route, answer, judge}, estimated_cost_usd, cost_per_query_usd, average_latency_ms, average_rerank_latency_ms, unpriced_rows}`. "Today" starts at local midnight. A two-KB question counts in both KBs' rows. `latest_eval` is the newest `data/eval/runs/` file that asked every eval-set question (partial runs skipped), else the newest PROGRESS.md "Evaluation numbers" row, else null; its `estimated_cost_per_question_usd` needs a run file written after F12 (per-question calls), else null. |
| `POST /search` (JSON: `query`, optional `kb_ids` (default: every configured KB), `top_k` 1-100 (default `RETRIEVAL_TOP_K`, 20), `top_n` 1-100 (default 10), `chunker` (default null = each document's own chunks, whatever strategy processed it; a name searches only that chunker), `rerank` (default `RERANK_ENABLED`)) | Debug retrieval evidence, no LLM (F3): `{query, kb_ids, skipped_kb_ids, chunker, top_k, top_n, results: {kb_id: {vector: [...], keyword: [...]}}, merged, merge_error}`; disabled KBs (F12) are skipped, named or by default, and listed in `skipped_kb_ids`. A hit is `{chunk_id, rank, score, source, text, document_id, original_filename, page_start, page_end, kb_id, chunk_type}`, from `success` documents only. `merged` is `merge_ranked_lists` over every KB's two lists. If the merge raises, `merged` is null and `merge_error` holds the canonical error (`not_implemented` until RRF exists), still with 200 and the raw lists. F7: when re-ranking, `merged` holds max(`top_n`, `RERANK_CANDIDATES`) hits in RRF order, and `reranked` the best `top_n` by cross-encoder score, each hit with `rrf_rank`, `rerank_score` and `rerank_rank` (null when re-ranking is off or failed); `rerank` = `{enabled, applied, model, candidates, top_n, latency_ms, error}`. |
| `POST /evaluate/answer` (JSON: `question`, `answer`, optional `sources` `[{number, chunk_id, cited}]` from `/ask`, optional `expected_answer`, optional `query_id` from `/ask` (F12: the judge's tokens and cost go on that query log row; without it or for an unknown id, on a row of their own); the response adds `query_id`, the row used) | F11: the Judge Agent scores the answer against the full text of the cited chunks (every given chunk if none is cited): `{faithfulness, answer_relevancy, unsupported_claims, reason, judge_error, attempts, judged_chunk_ids, missing_chunk_ids, usage}`. Scores are 1-5. A judge reply that is still unusable after one retry gives 200 with `judge_error` set and null scores. Unknown chunk IDs are listed in `missing_chunk_ids`. 400 for a blank question or answer; 503 `llm_unavailable`; 500 for other LLM errors. Thinking level `GEMINI_JUDGE_THINKING` (default `low`). |
| `POST /ask` (JSON: `question`, 1-2000 chars) | F4: `route()` → retrieval for the routed KBs (`RETRIEVAL_TOP_K` per list) → `merge_ranked_lists` (top 10; F7: top `RERANK_CANDIDATES`, then the cross-encoder keeps the best 10) → grounded answer. `{question, answer, no_answer, off_topic, all_kbs_disabled, sources: [{number, chunk_id, document_id, document, page_start, page_end, kb_id, chunk_type, rrf_rank, rerank_score, snippet, cited, source_url, ingested_at, age_days, stale}], kb_ids, disabled_kb_ids, route_reason, routing_fallback, rerank: {enabled, applied, model, candidates, top_n, latency_ms, error}, usage: {input_tokens, output_tokens, calls: [{step, model, input_tokens, output_tokens}]}, query_id}`. F12: only enabled KBs are routed; every KB disabled → the no-answer sentence, `all_kbs_disabled` true, no LLM call; `query_id` is the query log row (null if logging failed, which never fails the request). Off-topic (no KB routed): an answer listing the KB descriptions, no retrieval and no answer call. No hits: the no-answer sentence without an answer call. 501 `not_implemented` until `route()` exists; 503 `llm_unavailable` when the LLM stays rate-limited or unavailable after the retries; 500 if `route()` breaks its contract or the LLM call fails otherwise. |

**Data layout.**
- `data/corpus/<kb_id>/`: public documents, downloaded by hand. Git-ignored.
- `data/corpus/MANIFEST.md`: committed. Lists title, file, URL and KB for each file.
- `data/eval/eval_set.jsonl`: committed evaluation set (section 5).

## 3. Constraints

- **Public data only.** No sponsor documents. Every corpus file is listed in
  MANIFEST.md with its public URL.
- **Laptop-local.** Everything runs on one Windows laptop: local embeddings, local
  Chroma, SQLite. The only network call is the hosted LLM.
- **Cost.** The target is $0 (free tier), with a hard cap of about $10 for the
  semester. Any run over 20 LLM calls needs Ethan's approval and an estimate first.
- **Gemini free-tier data use.** Google may use prompts sent on the free tier to
  improve its products. That is acceptable because every document and question is
  public. Never send personal information.
- **Rate limits.** On HTTP 429 the provider retries with exponential backoff. If the
  retries run out, the API returns a clear rate-limit error and the UI shows it as
  such, not as a generic failure.
- **Streamlit deviation.** The Phase 1 deck committed to a JavaScript UI. The sponsor
  approved flexibility, so the UI is Streamlit. This is recorded as a deviation in
  PROGRESS.md. Because Streamlit only talks HTTP to the API, a JavaScript UI could
  replace it later without backend changes.
- **Out of scope** (documented as future work, not built; decided 2026-12-01):
  - F10 duplicate handling beyond the current policy (`INGESTION_DUPLICATE_POLICY`, `allow`
    in the dev setup).
  - A working MCP server. Only the architecture is documented (`docs/ARCHITECTURE.md`): how an
    MCP server would expose `search_knowledge` and `ask_knowledge` tools over the same service layer.
  - RBAC, graph retrieval, SQL or spreadsheet querying.
  - Azure deployment, production security.

## 4. Architecture

```
upload (UI/API) → intake + validation → SQLite status (queued)
      → queue → worker: extract → chunk → persist → embed + index (Chroma, BM25)
question (UI/API) → router (which KB?) → per-KB vector + BM25 search
      → merge (RRF, top 20) → cross-encoder re-rank (top 10, F7) → LLM answer from chunks only
      → answer + sources (document, page, KB, source URL, ingested-at) + routed KB
      → query log (tokens, latency, estimated cost; F12) → optional Judge Agent (F11)
```

**Coach mode ended (Ethan, 2026-12-01).** Ethan can no longer write the coach pieces
before the final demo, so Claude Code builds F7-F13 to the decisions recorded in PROGRESS.md
(2026-12-01) and lists them in its AI-written code list. Ethan still has to explain each
decision in the oral Q&A; `docs/FINAL_PLAN.md` lists, per phase, what Ethan must be able to explain.

| Part | What it does | Coach mode (ended 2026-12-01) | Owner | Status |
|---|---|---|---|---|
| Ingestion core | config, errors, metadata contract, upload intake, queue, worker, status lifecycle | No | Erynn (tasks 1-3), Ethan (kb_id) | Done |
| Extraction | TXT, MD, pypdf PDF baseline | No | Ethan | Done |
| Table Challenge | table-aware extractor and table-safe chunker beside the baseline, measured against it | Was yes; Claude builds | Ethan | F8 (Phase 2) |
| Chunking baseline | fixed-size character chunker, persisted per chunker name | No | Ethan | Done |
| Strategy recommendation | analyze each document's structure and recommend a chunking and indexing strategy, shown in the UI | Was yes; Claude builds | Ethan | F9 (Phase 2) |
| Embeddings and indexing | bge-small embeddings, per-KB Chroma collection, per-KB BM25 index | No | Ethan | F2 |
| Retrieval plumbing | per-KB vector and keyword search returning separate ranked lists | No | Ethan | F3 |
| Hybrid merge (RRF) | merge the two ranked lists | Yes (Ethan wrote it) | Ethan | Done (F3) |
| Re-ranking | re-rank the merged list with a local cross-encoder | Was yes; Claude built | Ethan | Done (F7) |
| Query routing | pick the KB or KBs for a question | Was yes; Claude wrote it to Ethan's design | Ethan | Done (F4); skips disabled KBs and the 3+ KB fallback is fixed (F12) |
| Agent and LLM | provider interface (Gemini by default), grounded prompt, no-answer path | No | Ethan | F4 |
| API | FastAPI endpoints for upload, status, inventory and ask | No | Ethan | F1, F4 |
| UI | Streamlit Documents and Ask pages | No | Ethan (Claude-built) | F5 |
| Evaluation | certified eval set, routing accuracy, hit@5, context recall, Judge Agent (faithfulness, answer relevancy) | No | Ethan | Done (F6, F11) |
| Operations | query log, token and cost visibility, KB enable/disable, Operations page | No | Ethan (Claude-built) | Done (F12) |
| Provenance and freshness | source URL, ingested-at, age and stale flag on sources and documents | No | Ethan (Claude-built) | Done (F13) |

## 5. Quality and evaluation

**Evaluation set.** The file is `data/eval/eval_set.jsonl` (committed), one JSON
object per line:

```json
{"id": "q01", "question": "...", "expected_kb": "it_policies", "expected_source": "<file name from MANIFEST.md>", "expected_answer": "...", "tags": ["table"], "certified": false}
```

`expected_kb` is a KB ID, a list of KB IDs for questions that span KBs, or `"none"`
for off-topic questions. For off-topic questions `expected_source` is `null` and
`expected_answer` describes the "not in the knowledge base" reply.

**Certified question set (F11, 2026-12-01).** 15 questions, `q01`-`q15`: at least 5 hardware,
5 policy, 2 table, 1 two-KB, 1 off-topic and 1 paraphrase that shares no keywords with its
source. Every question was written from a page of an indexed document. `tags` is a list from
`table`, `paraphrase`, `two_kb`, `off_topic` (empty for a plain question), so results can be
reported per group. `certified` is `false` until the PMs or the sponsor have checked the
question and expected answer against the source; only they set it to `true`. The set is fixed
before F8 and F7 change retrieval, so it measures their effect against a stable baseline. A
test in `scripts/tests` checks the set's shape and coverage.

**Reported numbers.** Each run's numbers are logged in PROGRESS.md with the date and
commit.
- **Routing accuracy:** the share of questions whose routed KB set equals
  `expected_kb`.
- **Retrieval hit@5:** the share of on-topic questions where `expected_source` appears
  among the top 5 retrieved chunks' documents.
- **Context recall** (F11): the share of `expected_source` documents found among the top 5
  chunks' documents (1 or 0 for one source, 0, 0.5 or 1 for two). No LLM.
- **Faithfulness and answer relevancy** (F11): the Judge Agent scores each answer 1-5 with a
  one-line reason: faithfulness = its claims are supported by the cited chunks; relevancy = it
  answers the question asked.
- **Table Challenge** (F8): hit@5 and context recall on the `table` questions, chunk count,
  table chunk count and index size on disk, baseline against `table_aware`.
- **Re-ranking** (F7): hit@5 and context recall with and without re-ranking, plus the latency
  it adds per query. Hit@10 (the expected document among the 10 sources the model sees) is reported
  beside them as a diagnostic, because re-ranking can move a source from the top 5 to #6-#10.

## 6. Features in order

Each feature is sized for one session and ends with every check passing and a commit.

### MVP for 2026-10-27

**F1: HTTP API.**
- *First, as a separate chore commit:*
  - Add Ruff (rules E and F) and `ruff check backend` to the checks.
  - Replace `fastapi[standard]` with slim `fastapi` + `uvicorn` + `python-multipart`.
- *Done when:*
  - A FastAPI app starts with one command.
  - `POST /documents` takes one or more files plus `kb_id`. It stores the files,
    calls the existing upload service, and returns per-file accepted or rejected
    results.
  - Every accepted file is enqueued automatically.
  - The worker thread starts with the app and stops cleanly on shutdown.
  - `GET /documents/{id}` and a batch status endpoint return the status service's
    output.
  - `GET /kbs` lists the configured KBs with document counts by status.
  - `GET /documents?kb_id=` lists the inventory.
  - Every error response uses the canonical error payload.
  - The `kb_placeholder_a/b` defaults are replaced by `it_policies,hw_datasheets` in
    the config, `.env.example` and the tests.
  - API tests run through FastAPI's TestClient.

**F2: Indexing.**
- *Done when:*
  - After chunking, the worker embeds the persisted chunks with bge-small and writes
    them to the KB's Chroma collection and BM25 index.
  - Re-processing a document replaces its entries, with no duplicates.
  - An indexing failure marks the document `failed` with a canonical code.
  - Tests use a small fake embedder; there is no model download in the test suite.
  - One manual run on a real file is recorded in PROGRESS.md.

**F3: Retrieval plumbing.**
- *Done when:*
  - For a given KB, vector search and keyword search each return a separate ranked
    list of `(chunk_id, score, rank)` with chunk text and source metadata.
  - A merge-function interface (signature, docstring, `NotImplementedError`) and its
    tests exist. Claude writes the interface and tests because this spec asks for
    them. **Ethan implements RRF (coach mode).**

**F4: Answer endpoint.**
- *Done when:*
  - `POST /ask {question}` runs routing (a router interface plus tests written by
    Claude; routing logic written by Claude to Ethan's design, because coach mode is
    paused until after Oct 27 (decided 2026-10-22); Ethan reviews and may rewrite it
    after Oct 27), then retrieval and merge for the routed KBs, then the LLM provider.
  - The answer is grounded only in the retrieved chunks.
  - The response contains the answer, sources (document, page, KB, chunk), the routed
    KB or KBs, and a `no_answer` flag.
  - Off-topic questions return a "not in the knowledge base" answer.
  - A 429 is retried with backoff and then reported as a rate-limit error.
  - The provider is chosen through `.env`. Gemini is the default.
  - Every test mocks the provider.

**F5: Streamlit UI.**
- *Done when:*
  - The Documents page has a KB picker, multi-file upload, per-file
    accepted/rejected results, a status table that refreshes itself through
    `st.fragment(run_every=...)` while anything is queued or processing, and failure
    reasons.
  - The Ask page keeps the question in its box and shows the answer, the routed KBs with the router's reason on
    one line, and the cited sources (document, page, link), plus loading, empty, no-answer, rate-limit and
    error states. The Admin view adds every source the model saw, latency and tokens under "Technical details".
  - A sidebar "View as" switch shows the Customer view (Library, Ask) or the Admin view (Ask, Documents,
    Operations); the Library lists enabled KBs and their ready documents only.
  - The UI talks to the API over HTTP only and imports no backend modules.
  - A Streamlit smoke test (the app imports and starts headless) is added to the
    checks.

**F6: Demo readiness.**
- *Done when:*
  - A seed script ingests everything in `data/corpus/` through the API.
  - `data/eval/eval_set.jsonl` has 5-8 questions covering both KBs and one off-topic
    question.
  - An evaluation script prints routing accuracy and hit@5. It asks before making
    more than 20 LLM calls.
  - The demo script (section 7) is written.
  - A fallback plan exists: a recorded backup video, a pre-seeded DB, and the
    rate-limit plan.
  - Numbers are logged in PROGRESS.md.

### Final build for 2026-12-08 (re-planned 2026-12-01)

Coach mode has ended (section 4): Claude builds every piece below to the decisions recorded in
PROGRESS.md on 2026-12-01. Phases run in this order, one `ethan/<feature>` branch each, off
up-to-date `main`. The step-by-step prompts and manual checks are in `docs/FINAL_PLAN.md`.
If time runs short, cut Phase 5 polish first, then Phase 4 charts (keep the numbers); never F8,
F7 or F11.

**Phase 0: re-plan (2026-12-01).** This spec and PROGRESS.md updated, decisions recorded, the
certified question set (section 5) written, MANIFEST URLs checked.

**Phase 1, F11: Certified questions and Judge Agent.**
- *Done when:*
  - A Judge Agent behind the LLM provider interface takes the question, answer, cited chunks'
    text and expected answer, and returns JSON: `faithfulness` 1-5, `answer_relevancy` 1-5,
    `unsupported_claims`, `reason`. Invalid JSON gets one retry, then is recorded as
    `judge_error`; a run never crashes on it.
  - `scripts/run_eval.py --judge` (off by default) records per question: routing correct,
    hit@5, context recall, judge scores, tokens and latency; prints a summary table and writes a
    JSON run file to `data/eval/runs/` (git-ignored). It prints the planned call count and asks
    before more than 20 LLM calls.
  - `POST /evaluate/answer` judges one answer; the Ask page has a "Judge this answer" button
    showing both scores and the reason.
  - The BASELINE row (fixed-size chunks, no re-ranker) is in PROGRESS.md's evaluation numbers.
  - Every test mocks the LLM.

**Phase 2, F8: Table Challenge.**
- *Done when:*
  - A table-aware PDF extractor (pdfplumber) sits beside `PdfTextExtractor`. Each table becomes
    a Markdown block with a caption line "Table from <document>, page N"; text outside tables
    goes to the existing fixed-size chunker.
  - A table-safe chunker emits one chunk per table when it fits the size limit; otherwise it
    splits by rows and repeats the header row in every chunk. Chunks carry
    `chunk_type` = `text` or `table`.
  - `INGESTION_CHUNKING_STRATEGY` = `baseline` or `table_aware` (default `table_aware`), recorded
    per document; `seed_corpus.py` uses the default.
  - Both strategies are measured on both KBs: chunk count, table chunk count, index size on
    disk, hit@5 and context recall (the judge only if Ethan approves the calls). The results are
    in PROGRESS.md and `docs/TABLE_CHALLENGE.md` (method, numbers, q04 and a flash-memory
    example before and after, limitations).

**Phase 2, F9: Strategy recommendation.**
- *Done when:*
  - A rule-based structure analyzer runs after extraction: page count, table count, share of
    characters in tables, heading density, average line length → a recommended strategy with a
    one-line reason, stored per document.
  - `GET /documents` and `GET /documents/{id}` return it; the Documents page shows
    "Recommended strategy", "Applied strategy" and the reason.

**Phase 3, F7: Re-ranking.**
- *Done when:*
  - A `Reranker` interface with a cross-encoder implementation
    (`cross-encoder/ms-marco-MiniLM-L-6-v2`, CPU, loaded once like the embedder, offline-safe).
  - `/ask` and `/search` take the RRF top `RERANK_CANDIDATES` (20), re-rank, and keep the top
    10. `RERANK_ENABLED` (default true) switches it off for before/after runs. `/search`
    returns both orders with scores; the Ask page's "Technical details" (Admin view) shows each source's
    RRF rank and re-ranked position.
  - The eval is run with and without re-ranking (`table_aware` chunks both times): hit@5,
    context recall and the latency added per query are logged.
  - Tests use a fake re-ranker; one opt-in real-model test follows the `RUN_MODEL_TESTS`
    pattern.

**Phase 4, F12: Token and cost visibility, and KB enable/disable.**
- *Done when:*
  - Each `/ask` writes one query log row in SQLite: timestamp, question, routed `kb_ids`,
    tokens in and out per LLM call (route, answer, judge), latency and estimated cost from
    per-model prices in config (with their source and date).
  - `GET /usage` returns totals and per-KB figures (tokens, cost, query count, average latency)
    for today and all time. Ingestion shows 0 model tokens (embeddings are local) and its chunk
    counts.
  - KBs can be disabled: a stored flag, `PATCH /kbs/{kb_id}` with `{"enabled": bool}`; the
    router and `/search` skip disabled KBs; with every KB disabled, `/ask` returns the no-answer
    reply. The 3+ KB router fallback issue is fixed.
  - An Operations page shows the KB toggles, usage totals, the per-KB table and cost per query.

**Phase 4, F13: Provenance and freshness.**
- *Done when:*
  - Sources carry the document, page, KB, source URL (from MANIFEST.md), `ingested_at` and age.
  - A document is flagged stale past `FRESHNESS_STALE_DAYS` (default 180). The Documents page
    shows each document's age ("Last updated", stale flagged); the Library shows "Updated N days ago"; the
    Ask page's "Technical details" (Admin view) shows each source's ingestion age.

**Phase 5: Demo hardening.**
- *Done when:*
  - `docs/DEMO_SCRIPT.md` covers the Dec 8 flow with exact questions and fallbacks.
  - `docs/ARCHITECTURE.md` (one page) includes the MCP design and the future-work list.
  - `start_demo.bat` warms up the embedder and re-ranker and checks offline mode (`scripts/warm_up.py`: one
    free `/search` per enabled KB, with the API started with `HF_HUB_OFFLINE=1`).
  - The full eval with the judge is rerun (after Ethan approves the calls) and logged as FINAL.
  - A README quick start works from a fresh clone.

**Not built (future work):** F10 duplicate handling beyond the current policy, a working MCP
server, RBAC, graph retrieval, SQL or spreadsheet querying (section 3).

## 7. Milestone checkpoints

### Demo script (both milestones)

1. Show both KBs and their documents.
2. Upload a new file and watch its status go from queued to processing to success.
3. Ask one question per KB and show the routing and the sources.
4. Ask an off-topic question and show the "not in the knowledge base" answer.
5. Show the table baseline failure as the motivation for the next milestone. On
   Dec 8, show the Table Challenge result instead.

### Oct 27 readiness checklist

- [ ] F1-F6 done, all checks green on the demo branch.
- [ ] `data/corpus/` has documents for both KBs, all listed in MANIFEST.md.
- [ ] The seed script has run on a clean DB, and every document is `success`.
- [ ] The evaluation script has run, and routing accuracy and hit@5 are logged.
- [ ] Demo script rehearsed end to end at least twice.
- [ ] One table question prepared that the baseline answers badly.
- [ ] Fallbacks: a recorded backup video of the full demo, a copy of the seeded DB and
      Chroma directory, a plan for a Gemini rate limit (wait or switch provider via
      `.env`), and offline screenshots.
- [ ] GEMINI_API_KEY works on the demo laptop, and the free-tier quota hasn't been
      used up that day.

### Dec 8 readiness checklist

- [ ] F7, F8, F9, F11, F12, F13 and KB enable/disable done; F10 and the rest of the
      out-of-scope list documented as future work.
- [ ] Table Challenge results table (baseline against the table-aware method) in the
      slides.
- [ ] Evaluation numbers with re-ranking and Judge faithfulness logged.
- [ ] Demo script updated, rehearsed, and recorded as a backup video.
- [ ] Seed data and fallback DB and Chroma snapshot refreshed.
- [ ] Sponsor walkthrough notes: architecture, decisions, deviations, future work
      (graph retrieval, SQL, RBAC, Azure, production security, MCP).
- [ ] Ethan has rehearsed the oral Q&A on the former coach-mode pieces (RRF, routing,
      Table Challenge, strategy recommendation, re-ranking), using `docs/FINAL_PLAN.md`.
