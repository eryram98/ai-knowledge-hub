# AI Knowledge Hub: final-demo build plan (Dec 1 to Dec 7, 2026)

Final demo: **Tue Dec 8**. Starting point: `main` at `b9dfc4a` (F0-F6, launcher, delete merged; F7-F13 not started).

**Ground rules for every phase**
- New Claude Code session per phase (`/clear`). Plan mode first, approve the plan, then switch to auto-accept edits.
- One `ethan/<feature>` branch per phase off up-to-date `main`. Claude Code commits; you push, open the PR and merge ("Create a merge commit"), then pull `main` before the next phase.
- Everything Claude writes goes in PROGRESS.md's AI-written code list. Coach mode is formally ended (Phase 0 records this).
- Before merging each phase: run all three test suites + Ruff, and do the 2-minute manual check listed for that phase.

| Phase | Day | What | Model / effort |
|---|---|---|---|
| 0 | Tue Dec 1 | Re-plan docs, end coach mode, certified question set | Opus 5.5, medium |
| 1 | Tue-Wed | Judge Agent + baseline metrics (F11) | Opus 5.5, high |
| 2 | Wed-Thu | Table Challenge + strategy recommendation (F8, F9) | Opus 5.5, high |
| 3 | Thu | Re-ranking (F7) + before/after eval | Opus 5.5, high |
| 4 | Fri | Operations: tokens/cost, KB enable/disable, provenance/freshness (F12, F13) | Opus 5.5, high |
| 5 | Sat-Sun | Demo hardening, docs, MCP as architecture, video | Opus 5.5, medium |
| Buffer | Mon Dec 7 | Rehearse, record backup video, no new features | n/a |

Cut order if behind: drop the Phase 5 polish first, then the Phase 4 dashboard charts (keep the numbers), never the Table Challenge, re-ranking or Judge Agent (sponsor minimum).

---

## Phase 0: re-plan and certified questions

```
Read AGENTS.md, docs/SPEC.md and docs/PROGRESS.md.

Context: the final demo is 2026-12-08. Ethan can no longer write the coach pieces himself, so coach mode
is ended: Claude Code builds F7-F13 to the decisions below. Record that as a decision (Ethan, 2026-12-01).

Branch: ethan/final-plan from up-to-date main. Docs and data only, no code.

1. Update SPEC.md and PROGRESS.md with this scope and order:
   Phase 1 F11 certified questions + Judge Agent; Phase 2 F8 Table Challenge + F9 strategy
   recommendation; Phase 3 F7 re-ranking; Phase 4 F12 token/cost visibility, KB enable/disable,
   F13 provenance + one freshness indicator; Phase 5 demo hardening.
   Out of scope, documented as future work: F10 duplicate handling beyond the current policy, a working
   MCP server (architecture only), RBAC, graph retrieval, SQL/spreadsheet querying.
2. Record these decisions (owner Ethan, 2026-12-01) with the rejected alternatives:
   - F8: table-as-unit chunks. Detect PDF tables (pdfplumber), emit each table as Markdown with the
     header row repeated in every chunk when a table must be split by rows; non-table text keeps the
     fixed-size baseline. Rejected: row-level chunks (lose cross-row context), LLM table summaries
     (ingestion cost and latency, and exact values can drift).
   - F9: rule-based structure analysis per document (pages, table count and share of text in tables,
     heading density, average line length) mapped to a recommended strategy with a one-line reason,
     shown on the Documents page. Rejected: LLM-based recommendation (cost, non-deterministic).
   - F7: cross-encoder re-ranker cross-encoder/ms-marco-MiniLM-L-6-v2 on CPU; RRF top 20 in,
     re-ranked top 10 out; RERANK_ENABLED toggle for before/after. Rejected: bge-reranker-base
     (about 4x slower on CPU), LLM re-ranking (cost per query).
   - F11: Judge Agent = Gemini call per answer scoring Faithfulness (claims supported by cited chunks)
     and Answer Relevancy, 1-5 with a one-line reason, JSON output; retrieval metrics (hit@5,
     context recall against expected sources) computed without an LLM. Rejected: RAGAS dependency
     (heavy, many LLM calls per question).
   - F12: one query log row per /ask in SQLite (kb_ids, tokens in/out per call, latency, estimated cost
     from per-model prices in config); ingestion token cost is 0 (local embeddings) and shown as such.
   - F13: provenance = document, page, KB, source URL from MANIFEST, ingested-at; freshness = age
     since ingestion with a stale flag past a configurable number of days.
3. Certified question set: extend data/eval/eval_set.jsonl to about 15 questions (keep q01-q08 ids):
   at least 5 hardware, 5 policy, 2 table questions, 1 two-KB, 1 off-topic, 1 paraphrase without
   shared keywords. Each needs expected_kb, expected_source, expected_answer, and a new field
   "certified": false until the PMs or sponsor sign off. Write them only from the indexed documents;
   show me each question with the page you took it from.
4. Fill in any blank MANIFEST source URLs you can verify from the files' own text; list the rest.

Commit, don't push. Show me the summary.
```

**You must be able to explain:** why the certified set exists before the changes (a fixed baseline to measure the Table Challenge and re-ranker against), and why "certified" is false until humans sign off.

---

## Phase 1: Judge Agent and baseline (F11)

```
Read docs/FINAL_PLAN.md first; this is Phase 1.

Read AGENTS.md, SPEC.md, PROGRESS.md. Build F11 per the recorded decision.
Branch: ethan/f11-judge from up-to-date main.

- backend/app/evaluation/ (or the existing structure's equivalent): a Judge Agent behind the existing
  LLM provider interface. Input: question, answer, the cited chunks' text, expected answer. Output JSON:
  faithfulness 1-5, answer_relevancy 1-5, unsupported_claims list, reason. Invalid JSON → one retry,
  then recorded as judge_error (never crash the run).
- scripts/run_eval.py: add --judge (off by default). Per question record routing correct, hit@5,
  context recall (share of expected sources in the top 5), judge scores, tokens and latency.
  Summary table + a JSON run file in data/eval/runs/ (git-ignored). Ask before running if the run
  exceeds 20 LLM calls, and print the planned call count first.
- POST /evaluate/answer (optional body: question, answer, sources) so the UI can judge one answer;
  Ask page gets a "Judge this answer" button showing the two scores and the reason.
- Tests: mock the LLM everywhere; judge parsing, retry, judge_error, eval aggregation, the endpoint,
  the UI button.
- Run the full eval once with --judge after I approve the call count; put the numbers in
  PROGRESS.md "Evaluation numbers" as the BASELINE row (fixed-size chunks, no re-ranker).

Run all three test suites and Ruff. Commit, don't push. Summary with the baseline numbers.
```

**Manual check:** ask one question in the UI, click Judge, and read whether the reason makes sense. **Explain:** Faithfulness vs Answer Relevancy (an answer can be relevant but unfaithful), and why an LLM judge needs a human-certified set behind it.

---

## Phase 2: Table Challenge and strategy recommendation (F8, F9)

```
Read AGENTS.md, SPEC.md, PROGRESS.md. Build F8 and F9 per the recorded decisions.
Branch: ethan/f8-tables from up-to-date main. New dependency: pdfplumber (approved).

F8:
- A table-aware PDF extractor beside PdfTextExtractor (keep the baseline). Tables become Markdown
  blocks with a caption line "Table from <document>, page N"; text outside tables flows to the
  existing fixed-size chunker.
- A table-safe chunker: one chunk per table when it fits the size limit; otherwise split by rows,
  repeating the header row in each chunk. Chunk metadata: chunk_type = text | table.
- INGESTION_CHUNKING_STRATEGY = baseline | table_aware (default table_aware), recorded per document.
- Measure both strategies on the hw_datasheets and it_policies corpora: chunk count, index size on
  disk, table chunk count, and the Phase 1 eval (hit@5 + context recall; judge only if I approve).
  Write a before/after table into PROGRESS.md and docs/TABLE_CHALLENGE.md (method, numbers, the
  q04 approvals-table question and the flash-memory example before and after, limitations).
F9:
- A structure analyzer run after extraction: pages, table count, share of characters in tables,
  heading density, average line length → recommended strategy + one-line reason, stored per
  document and returned by GET /documents/{id} and the list.
- Documents page: show "Recommended strategy" and "Applied strategy" columns and the reason.
Reseed: tell me before wiping the dev DB; seed_corpus.py must use the new default.
Tests for extractor, chunker (header repeat, oversize table, no tables), analyzer rules, API fields, UI.
Run all suites and Ruff. Commit, don't push. Summary with the before/after numbers.
```

**Manual check:** ask "Who has to approve a request for a user's data in a criminal investigation?" and "How much flash memory does the Pico have?" and compare with October. **Explain:** why header repetition fixes the split-row problem, and the index-size cost you measured.

---

## Phase 3: re-ranking (F7)

```
Read AGENTS.md, SPEC.md, PROGRESS.md. Build F7 per the recorded decision.
Branch: ethan/f7-rerank from up-to-date main.

- A Reranker interface with a cross-encoder implementation (sentence-transformers CrossEncoder,
  cross-encoder/ms-marco-MiniLM-L-6-v2, CPU, loaded once at startup like the embedder, offline-safe).
- /ask and /search: RRF top RERANK_CANDIDATES (20) → re-rank → top 10. RERANK_ENABLED (default true).
  /search returns both the RRF order and the re-ranked order with scores so the UI can show movement.
- Ask page: show each source's RRF rank and re-ranked position.
- Measure: eval with and without re-ranking (table_aware chunks both times): hit@5, context recall,
  latency added per query. Add rows to PROGRESS.md evaluation numbers.
- Tests with a fake reranker (no model download in tests); one opt-in real-model test like the
  existing RUN_MODEL_TESTS pattern.
Run all suites and Ruff. Commit, don't push. Summary with numbers and added latency.
```

**Explain:** RRF merges by rank; the cross-encoder reads question and chunk together, so it can push down a "junk #1". Know the latency it added.

---

## Phase 4: operations (F12, F13, KB enable/disable)

```
Read AGENTS.md, SPEC.md, PROGRESS.md. Build F12, F13 and KB enable/disable per the decisions.
Branch: ethan/f12-ops from up-to-date main.

- Query log table: timestamp, question hash and text, routed kb_ids, tokens in/out per LLM call (route,
  answer, judge), latency, estimated cost (prices per model in config, documented with source and date).
- GET /usage: totals and per KB (tokens, cost, query count, average latency) for today / all time;
  ingestion shows 0 model tokens (local embeddings) plus chunk counts.
- KB enable/disable: stored flag; PATCH /kbs/{kb_id} {"enabled": bool}; the router and /search skip
  disabled KBs; if every KB is disabled, /ask returns the no-answer reply. Fix the known 3+ KB router
  fallback issue while here.
- F13: sources carry source URL (from MANIFEST), ingested_at and age; a stale flag past
  FRESHNESS_STALE_DAYS (default 180). Documents page shows age; Ask sources show "ingested N days ago".
- UI: an Operations page with KB toggles, usage totals, per-KB table, and cost per query.
Tests for all of it. Run all suites and Ruff. Commit, don't push. Summary.
```

**Explain:** why cost is shown next to quality, and what disabling a KB does to routing.

---

## Phase 5: demo hardening

```
Read AGENTS.md, SPEC.md, PROGRESS.md. Branch: ethan/demo-final from up-to-date main.

- Update docs/DEMO_SCRIPT.md for Dec 8: the flow is Documents (strategy recommendation) → upload →
  Ask (routing reason, re-ranked cited sources, provenance/freshness) → Judge → table question before/
  after → off-topic → Operations (tokens, cost, KB disable then re-ask). Include exact questions and
  fallbacks if Gemini is slow.
- docs/ARCHITECTURE.md: one page, including how an MCP server would expose search_knowledge and ask
  tools over the same service layer (design only), and the future-work list.
- start_demo.bat: warm-up step (load embedder + re-ranker, one /search call) and an offline check.
- Rerun the full eval with judge (ask me first) and record the FINAL row.
- README quick start for a fresh clone. Trim PROGRESS.md under 150 lines.
Run all suites and Ruff. Commit, don't push. Summary.
```

**Then, by hand (Mon Dec 7):** rehearse twice on the presenting laptop, record the backup video while Gemini is fast, update the deck's numbers from the FINAL eval row.
