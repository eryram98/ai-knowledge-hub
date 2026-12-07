# Architecture (one page)

AI Knowledge Hub is a governed, shared knowledge layer, not a chatbot. One FastAPI process owns the data and the
models. Every consumer reaches it the same way, over HTTP: the Streamlit UI, REST clients, the scripts (seed, eval,
warm-up), and later an MCP server. Scope and decisions: `docs/SPEC.md` and `docs/PROGRESS.md`.

## Components

| Layer | Modules (`backend/app/`) | What it does |
|---|---|---|
| API | `api/` | FastAPI endpoints, canonical errors `{code, message, details}`, upload size caps |
| Ingestion | `ingestion/` (Erynn: config, errors, queue, worker, status) | Validation, status lifecycle, in-memory queue + one worker thread, extraction, structure analysis, chunking |
| Indexing | `indexing/` | bge-small embeddings (CPU), one Chroma collection `kb_<kb_id>` per KB (cosine), BM25 per KB in memory |
| Retrieval | `retrieval/` | Per-KB vector + keyword lists, RRF merge (`k=60`, Ethan's code), cross-encoder re-ranker |
| Agent | `agent/` | LLM provider interface (Gemini), router, grounded answer prompt |
| Evaluation | `evaluation/` | Judge Agent (faithfulness, answer relevancy) |
| Operations | `operations/` | Query log, prices and cost, usage, KB enable/disable, provenance and freshness |
| Storage | `backend/instance/` (git-ignored) | SQLite (documents, history, texts, chunks, `query_log`, `kb_settings`), Chroma, uploads |
| Config | `config/`, `.env`, `data/corpus/MANIFEST.md` | KB names and descriptions, model prices, source URLs |

## Flow 1: ingestion (no LLM, $0)

```
POST /documents (UI or API) → validate (type, size, KB, duplicate policy) → SQLite: queued
  → queue → worker: extract (pypdf baseline | pdfplumber tables as Markdown, F8)
  → structure analysis → recommended strategy + reason (F9, rules, stored per document)
  → chunk (FixedSizeCharChunker 1000/200 | TableSafeChunker: one table per chunk, header repeated)
  → persist chunks (SQLite, chunk_type text|table) → embed (bge-small) → Chroma kb_<id>; BM25 rebuilt lazily
  → success (ingested_at) | failed (canonical code)
```

## Flow 2: question (2 LLM calls; a 3rd with the judge)

```
POST /ask → enabled KBs only (kb_settings, F12)
  → router, LLM call 1: KB descriptions + few-shots → JSON {kb_ids, reason}; none → off-topic reply, stop
  → per routed KB: vector top 20 (Chroma) + BM25 top 20
  → RRF merge of all lists → top 20 → cross-encoder ms-marco-MiniLM-L-6-v2 → best 10 (F7)
  → grounded answer, LLM call 2: chunks only, cite [n], else "not in the knowledge base"
  → sources + provenance: document, page, KB, source URL (MANIFEST), ingested_at, age, stale (F13)
  → query_log row: kb_ids, tokens per call, re-rank and total latency, estimated cost (F12)
POST /evaluate/answer (optional, LLM call 3) → Judge Agent scores 1-5 → tokens on the same query_log row
```

`POST /search` is the same retrieval without the router or any LLM call. The eval script and the warm-up use it.

## UI views (presentation only, not security)

The Streamlit UI has a sidebar **View as** switch. **Customer**: Library (enabled KBs and their ready documents,
read-only) and Ask (the answer, one routing line, cited sources). **Admin**: Ask with a collapsed "Technical
details" section, Documents (upload, delete, strategy) and Operations (quality, cost, KB switches). There is no
login: anyone can switch, and the REST API behind both views is the same and open. Hiding disabled KBs from the
Library stands in for "the KBs you have access to"; real per-user access is future work (below).

## MCP server (design only, not built)

Goal: other agents use the Hub as a tool instead of building their own pipeline, with the same governance.

| Tool | Calls | Returns | Cost |
|---|---|---|---|
| `search_knowledge(query, kb_ids=None, top_n=5)` | `POST /search` (re-ranked) | Chunks with document, page, KB, `chunk_type`, re-rank score | free, no LLM |
| `ask_knowledge(question)` | `POST /ask` | Answer, routed KBs and reason, cited sources with provenance, `no_answer`/`off_topic`, `query_id`, tokens and cost | 2 LLM calls |

A read-only resource `knowledge://kbs` (from `GET /kbs`) would let the agent see the KBs and their descriptions.

**How: a thin HTTP adapter.** A separate small process (the `mcp` Python SDK, stdio transport for a local agent
such as Claude Code; streamable HTTP later) maps each tool to the REST call, the way Streamlit does. The service
layer is not duplicated:
- One process keeps owning SQLite (single writer), the in-memory queue and the loaded models (embedder and
  cross-encoder, loaded once). A second process importing the backend would load them again and write the query
  log concurrently.
- Governance comes for free: disabled KBs are skipped, every `ask_knowledge` call lands in the query log with its
  cost, and sources carry provenance.
- Errors map one to one: the canonical body becomes an MCP tool error (`isError`) with the message;
  `llm_unavailable` keeps its retry hint.

**Small changes it would need:** the F13 provenance fields on `/search` hits (`/ask` already has them); a
`client` column in `query_log` (ui, api, mcp) so the Operations page can split usage by consumer (a schema
change); a new dependency (`mcp`).

**Not exposed to agents:** upload, delete and enable/disable. Administration stays with people in the UI.

**Later, in-process:** move the bodies of the `/ask` and `/search` handlers into a `knowledge_service` module that
FastAPI and an MCP endpoint in the same process both call. Rejected for now: a refactor of `api_app.py` a week
before the demo, for no gain to the demo.

## Future work

1. **MCP server**, as designed above.
2. **RBAC:** a per-caller KB allow-list, enforced before routing so the router never offers a KB the caller
   can't read; per-KB admin rights for upload, delete and disable.
3. **Graph retrieval:** entities and links (product → chip → policy) for multi-hop questions that chunks answer
   badly.
4. **SQL and spreadsheets:** structured sources queried by generated SQL, routed beside the document KBs, instead
   of being flattened into text.
5. **Table-trained re-ranker:** the MS MARCO cross-encoder ranks prose above Markdown tables (q04's table only
   reached #9). Fine-tune or pick a re-ranker trained on tables, or add the caption and document title to the pair.
6. **Publication-date freshness:** today "stale" means ingested more than 180 days ago. Use the document's own
   revision date (datasheet release history, policy revision date) and flag superseded versions.
7. **Durable job queue:** the queue is in memory, so an interrupted document must be re-uploaded. A SQLite-backed
   or external queue (with retries) would survive restarts and allow more than one worker.
8. **Per-user KB access via SSO groups:** sign-in (OIDC) and a group → KB mapping, so the Customer view lists
   and routes only the caller's KBs and the Admin view needs an admin group. Today's view switch is not security.
9. **Move or copy a document between KBs:** today a document is deleted and uploaded again into the other KB.
   A move would re-index its chunks into the target collection and BM25 index without re-extracting the file.
10. Also out of scope: duplicate handling beyond the current policy (F10), Azure deployment, production security.
