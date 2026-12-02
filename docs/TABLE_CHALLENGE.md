# Table Challenge (F8) and strategy recommendation (F9)

Measured 2026-12-01 on `ethan/f8-tables` (code `0255bda`; the eval script's `--ids`/`--pause` options came
after it and don't change any metric). Both knowledge bases, both strategies, the 15-question set
`q01`-`q15` (`certified: false` until the PMs or sponsor sign off).

## The problem

The baseline extracts PDF text with pypdf and cuts it into 1000-character windows with 200 characters of
overlap. pypdf flattens a table into one cell per line, and the window ignores rows, so a row can end up
far from its column names, or in a different chunk from them. `q04` ("Who has to approve a request for a
user's data in a criminal investigation at UT Dallas?") had never been answered: the approvals table in
`Process_UserData.pdf` never reached the top 5.

## Method (decisions recorded 2026-12-01)

**Table-as-unit chunks** (`INGESTION_CHUNKING_STRATEGY=table_aware`, the default; `baseline` keeps the old path).

1. **Extraction** (`TableAwarePdfExtractor`, pdfplumber 0.11.10, beside `PdfTextExtractor`). pdfplumber
   finds ruled tables. Each one becomes a Markdown table in the page text, in reading order. Text outside
   tables goes through the same normalization as before.
   - Merged header cells are spread over the columns they cover, by x-position, and stacked header rows
     are joined per column. The pico datasheet's 3-row header becomes columns like
     `Maximum VBUS current @5V (mA) / Temperature (°C) / 85`, so every column carries its full meaning.
   - A table that starts at the bottom of one page and continues at the top of the next is merged. When
     the first part is header-only (q10: header on page 14, rows on page 15), its header is mapped onto
     the second part's columns by x-position. pdfplumber has no cross-page support, so this is our own
     heuristic.
   - Not counted as tables: boxes with fewer than 2 filled columns, a header with no rows, and boxed
     lists where most rows fill one cell. Page-number boxes and the numbered procedure list in
     `Process_UserData.pdf` are examples; they stay text.
   - The document's own title line just above a table ("Table 2. Popcorn running on the VGA board ...")
     is kept for the caption.
2. **Chunking** (`TableSafeChunker`, beside `FixedSizeCharChunker`).
   - Each table becomes one chunk: `Table from <document>, page N[: <title>]`, then the Markdown table.
   - A table over the 1000-character limit is split between rows. The caption, header row and separator
     are repeated in every piece, so no row is read without its column names. A single row over the
     limit gets its own chunk; rows are never cut.
   - Text between tables gets the baseline windows (same size and overlap).
   - Every chunk is tagged `chunk_type` = `text` or `table` (SQLite, Chroma metadata, `/search` hits and
     `/ask` sources).
3. **Retrieval** searches each document's own chunks whatever its strategy (the default `chunker` is now
   "all"), so one KB can mix strategies. Embeddings, BM25, RRF and the prompts are unchanged.

**Strategy recommendation (F9).** After extraction, a rule-based analyzer measures:
- pages
- table count
- share of characters in tables
- headings per 1,000 words
- average line length outside tables

It maps them to a strategy and a one-line reason (first matching rule wins):
- no text, or not a PDF → baseline
- no tables → baseline
- tables hold ≥ 15% of the text → table_aware
- 3 or more tables → table_aware
- tables and average line under 45 characters → table_aware
- otherwise → baseline

For a baseline-processed PDF it still runs table detection, so the advice doesn't depend on the strategy
that was applied. It is stored per document, returned by `GET /documents` and `GET /documents/{id}`, and
shown on the Documents page with the applied strategy.

| Document | Pages | Tables | Table text | Recommended | Reason (short) |
|---|---|---|---|---|---|
| pico-datasheet.pdf | 31 | 7 | 6% | table_aware | 7 tables; windows would cut rows from headers |
| RP-008299 Pico 2 datasheet | 24 | 4 | 3% | table_aware | 4 tables |
| RP-008312 Pico W datasheet | 26 | 2 | 1% | **baseline** | only 2 small tables in running prose |
| RP-009950 product guide | 8 | 2 | 38% | table_aware | tables hold 38% of the text |
| Process_UserData.pdf | 2 | 1 | 32% | table_aware | 1 table holds 32% of the text |
| policiespyramidnew.pdf | 1 | 0 | 0% | baseline | no ruled tables |
| policy-utdbp3096.pdf | 13 | 0 | 0% | baseline | no ruled tables |

The thresholds were set by looking at this corpus once, so they fit these 7 documents and are not
validated beyond them. The Pico W row is the one document with tables where the recommendation (baseline)
differs from the default applied strategy (table_aware), which is useful on the Documents page. The two
it_policies PDFs without tables also show recommended baseline against applied table_aware. For them,
table_aware changes only the text extractor (pdfplumber instead of pypdf), because there is no table to keep
whole. (Corrected 2026-12-01; this paragraph first named Pico W as the only difference.)

## Results

Same corpus (7 documents; the 52.9 MB Pi 5 brief is over the 25 MB limit), both seeded from scratch with
`seed_corpus.py [--strategy baseline]`. Eval through `/ask` with the Judge Agent (`gemini-3.5-flash-lite`).

### Index

| | Baseline | Table-aware | Change |
|---|---|---|---|
| Chunks (hw_datasheets / it_policies) | 204 (160 / 44) | 207 (162 / 45) | +3 (+1.5%) |
| Table chunks | 0 | 18 (16 / 2) | |
| Characters in chunks | 201,505 | 188,241 | −6.6% |
| Chroma directory on disk | 1,159,496 B | 1,159,496 B | 0 |
| SQLite DB (with WAL) | 585,728 B | 569,344 B | −2.8% |
| BM25 | in memory | in memory | |
| Seed time (7 documents) | 102 s | 75 s | −27 s |

**Index-size cost: none measurable.**
- Chroma's directory is the same size to the byte. Its index files appear to grow in fixed blocks (not
  verified), so 3 extra vectors don't show.
- There are fewer characters overall. Markdown tables are denser than pypdf's one-cell-per-line text,
  and pdfplumber's text differs from pypdf's.
- The real cost is ingestion CPU: pdfplumber takes about 30-50 s per datasheet, against under a second
  for pypdf. Seeding with `table_aware` is still faster than seeding with `baseline`, because F9 also
  runs pdfplumber on baseline PDFs to make its recommendation.

### Retrieval and answers (15 questions, one full run each)

| Run | Routing | Hit@5 | Context recall | Table questions hit@5 | Faithfulness | Answer relevancy | Passed |
|---|---|---|---|---|---|---|---|
| BASELINE (F11, 2026-12-01, `1fbf6df`) | 15/15 | 13/14 | 0.93 | 4/5 | 4.92 (n=13) | 4.62 (n=13) | not measured |
| BASELINE rerun (this branch) | 15/15 | 13/14 | 0.93 | 4/5 | 5.00 (n=14) | 5.00 (n=14) | 14/15 |
| **TABLE_AWARE** | 15/15 | **14/14** | **1.00** | **5/5** | 5.00 (n=14) | 5.00 (n=14) | 14/15 |

The baseline rerun hit the free tier's rate limit three times: q15's `/ask` failed, and q06 and q07 were
not judged. Those three were asked again 1 minute later (`--ids q06,q07,q15 --pause 10`), and the row
above uses that second attempt. Without it the row reads routing 14/15, hit@5 12/14 and judged n=11
(run file `eval_20261201_194423.json`; the retry is `eval_20261201_194524.json`). The table-aware runs
used `--pause 8` and had no errors.

A run passes when it is routed right, the expected source is in the top 5, the model answers (no "not in
the knowledge base" reply), and the judge gives faithfulness ≥ 4 and relevancy ≥ 4.

### Table questions, 3 runs each per strategy

Retrieval is deterministic; the answer model and the judge are not. Each table question was asked 3 times
per strategy: once in the full run, and twice with `--tag table --repeat 2`.

| Question | Baseline: hit@5 | Baseline: passed | Table-aware: hit@5 | Table-aware: passed |
|---|---|---|---|---|
| q04 approvals table (criminal investigation) | 0/3 | 0/3 | **3/3** | 0/3 |
| q09 DORMANT VBUS current (Table 4) | 3/3 | 3/3 | 3/3 | 3/3 |
| q10 Popcorn at 85 °C, table across pages 14-15 | 3/3 | 3/3 | 3/3 | 3/3 |
| q11 production lifetime (product guide) | 3/3 | 2/3 | 3/3 | 3/3 |
| q14 HR investigation approver | 3/3 | 3/3 | 3/3 | 3/3 |
| **Total** | 12/15 | 11/15 | **15/15** | 12/15 |

q11's one baseline failure was the answer model saying "not in the knowledge base" although its source was
retrieved. That is answer-model variance, not chunking. q11's table-aware 3/3 is too few runs to credit
to F8.

## q04 before and after

**Before (baseline).** pypdf turns the table into one cell per line:

```
Purpose User(s) involved Authorized
requestor
Authorized
approver
...
Criminal
investigation
Any UTD Police UTD Attorney Document chain
of custody
```

The row's values are no longer under their column names, and the chunk is never retrieved. The top 5 are
all from the long policy `policy-utdbp3096.pdf` (3/3 runs), and the answer is "The knowledge base doesn't
contain this."

**After (table_aware).** The table is two chunks (it is 1,213 characters, over the 1,000 limit), each with
the header:

```
Table from Process_UserData.pdf, page 1
| Purpose | User(s) involved | Authorized requestor | Authorized approver | Additional requirements |
| --- | --- | --- | --- | --- |
| Legal issues (Litigation hold, etc.) | Any | UTD Attorney or UT System OGC | None needed | Document chain of custody |
| Criminal investigation | Any | UTD Police | UTD Attorney | Document chain of custody |
...
```

- For the q04 question this chunk is **vector rank 1 of the KB** (cosine 0.749, the best match).
- It is not in BM25's top 20, because the long policy wins on "user", "data" and "request".
- RRF ranks a chunk found by only one list low, so it ends up **#13 after the merge**. `/ask` sends the
  top 10 to the model, so the model never sees it.
- `Process_UserData.pdf` does reach the top 5, through its process-steps text chunk at #2. That is why
  hit@5 counts q04 as a hit (hit@5 counts documents) while the answer is still "The knowledge base
  doesn't contain this" (3/3).

**Conclusion.** F8 made the right chunk findable and self-explaining. What is left is a ranking problem,
which is what F7 is for: the cross-encoder reads question and chunk together, over the RRF top 20, and the
table chunk is inside that top 20 (#13). F7's result is in the next section.

## Re-ranking (F7): q04 before and after

Measured 2026-12-01 on `ethan/f7-rerank` (code `507ec43`), same dev DB (`table_aware`, 207 chunks), same 15
questions. Re-ranking off = `RERANK_ENABLED=false` (the RRF top 10 go to the model, as above). On = RRF keeps its top
20, the cross-encoder `cross-encoder/ms-marco-MiniLM-L-6-v2` (CPU) scores each (question, chunk) pair, and the best 10
go to the model in that order. Each mode: one full run with the judge, plus the 5 table questions twice more.

**q04, where its chunks sit** (the same in all 3 runs per mode; retrieval is deterministic):

| | Table chunk (`Process_UserData.pdf`, the approvals table) | Top 5 sources | Answer |
|---|---|---|---|
| Off (RRF) | RRF #13: not among the 10 the model sees | 4 × `policy-utdbp3096.pdf` + the process-steps text chunk of `Process_UserData.pdf` (#2) | "The knowledge base doesn't contain this." **3/3** |
| On | RRF #13 → **#9** (score 1.15): the model sees it as source [9] | 5 × `policy-utdbp3096.pdf` (scores 3.36 to 1.88); the process-steps chunk falls out of the top 10 | "For a criminal investigation, the UTD Attorney is the authorized approver to request a user's data [9]." **3/3**, faithfulness 5, relevancy 5 |

So the target case works: the cross-encoder read the question with the table chunk, which RRF had ranked low
because BM25 never found it, and lifted it into the model's context. The answer names the approver and cites the
table. It did not lift it to #1: the cross-encoder still scores the long policy's prose ("user", "data", "request")
higher, and a Markdown table is unlike the web passages it was trained on.

**What that costs on the metrics.** hit@5 counts the top 5 sources' documents. With re-ranking, q04's document is at
#9, so q04 is now a MISS although it is answered; the pass rule needs hit@5, so q04 still "fails" 0/3. q07 (two KBs)
is the same: the cross-encoder puts eight policy chunks above the two Pico W chunks (#9, #10), and the answer still
covers both parts (citing #10). hit@10 (is the expected document among the 10 the model sees) is 14/14 in both modes. The metric and pass
rule were fixed before this run and are not changed after seeing the results.

| Run | Hit@5 | Context recall | Hit@10 | Faithfulness | Answer relevancy | Passed (full run) | Table questions: hit@5 / passed, 3 runs each |
|---|---|---|---|---|---|---|---|
| Re-ranking off | 14/14 | 1.00 | 14/14 | 5.00 (n=14) | 4.86 (n=14) | 14/15 | 15/15 / 12/15 (q04 0/3, no-answer) |
| **Re-ranking on** | 12/14 | 0.89 | 14/14 | 5.00 (n=14) | 5.00 (n=14) | 13/15 | 12/15 / 12/15 (q04 0/3, answered but hit@5 MISS) |

Routing 15/15 in both. q09, q10, q11 and q14 pass 3/3 in both modes; q11's table chunk (product guide) moves from RRF
#5 to #1.

**Latency** (warm: the eval's first call is a `/search` that loads the model). Re-ranking adds a median **1,097 ms**
per `/ask` (n=14, max 1,828 ms; the table runs: median 1,029 ms, n=10). By KB: it_policies 0.65-0.78 s,
hw_datasheets 1.0-1.8 s, because datasheet chunks are longer and the model reads up to 512 tokens per pair. `/ask`
end to end: median 1.4 s off, 2.4 s on (Gemini's own time varies more than that). A free `/search`-only check of the
14 questions, 3 times each, gave a median of 1,091 ms (642-2,174 ms). The first query after a start loads the model:
about 2 s when the files are in the disk cache, 12 s on the first start (that call also loaded the embedder).

**Takeaway for the demo.** Re-ranking stays on (`RERANK_ENABLED=true`, the default): it answers the table question
that both earlier rows could not answer, and the Ask page shows the move as "RRF #13 → #9". The honest caveat:
hit@5 drops from 14/14 to 12/14, because the cross-encoder prefers the long policy's prose to table and short
datasheet chunks; both lost hits are still in the model's top 10 and answered.

Reproduce (API from the repo root, `HF_HUB_OFFLINE=1` once the model is cached; restart between modes):

```powershell
$env:RERANK_ENABLED='false'   # then start the API
.venv\Scripts\python scripts\run_eval.py --judge --pause 8 --label RERANK-OFF                                  # 43 calls
.venv\Scripts\python scripts\run_eval.py --judge --tag table --repeat 2 --pause 8 --no-progress                 # 30 calls
$env:RERANK_ENABLED='true'    # restart the API, then the same two commands with --label RERANK-ON
```

Run files: `data/eval/runs/eval_20261201_214532.json`, `_214740` (off), `_215050`, `_215308` (on). Each source in them
carries `rrf_rank`, `rerank_score` and `chunk_type`.

## q10 before and after (table split across pages 14-15)

**Before (baseline).** pypdf gives the header, then a footer and the next page's header, then the rows as
bare numbers:

```
Table 2.
Popcorn running on the VGA board (...) with power saving *︎_disabled_*︎ (GPIO23 pulled high)
Average VBUS current @5V (mA) Maximum VBUS current @5V (mA)
Temperature (°C) Temperature (°C)
Pico board
Electrical specification 13

Raspberry Pi Pico Datasheet
−25 25 85 −25 25 85
...
Mean 90.8 88.9 91.0 95.0 93.5 95.5
```

On this corpus the 1000-character window happened to hold the whole table. The model worked out that the
sixth number is "maximum at 85 °C" and answered 95.5 mA correctly in 3/3 runs, citing source [2].

**After (table_aware).** One chunk, merged across the page break, every column self-describing:

```
Table from pico-datasheet.pdf, pages 14-15: Table 2. Popcorn running on the VGA board (...) with power saving *︎_disabled_*︎ (GPIO23 pulled high)
| Pico board | Average VBUS current @5V (mA) / Temperature (°C) / −25 | ... | Maximum VBUS current @5V (mA) / Temperature (°C) / 85 |
| --- | --- | --- | --- | --- | --- | --- |
| Mean | 90.8 | 88.9 | 91.0 | 95.0 | 93.5 | 95.5 |
```

Correct in 3/3 runs, now citing source [1]: the table chunk ranks first. q10 did not fail under the
baseline here, so the honest claim is not "q10 fixed". The claims are:
- the value no longer depends on where a window happens to start;
- the column a number belongs to is written down instead of inferred.

**Flash-memory example (q02, "How much on-board QSPI flash does the Raspberry Pi Pico 2 have?").** The
answer ("4 MB") is in running text ("The on-board 4MB QSPI flash can be (re)programmed ..."), not in a
table. Both strategies answer it in every run. F8 leaves running text alone, as intended.

## Limitations

- Only ruled tables. Tables drawn without lines, and tables in scanned PDFs (no OCR), are not found.
  pdfplumber found 18-22 raw tables per datasheet, but only 2-7 per document pass our filters.
- The header is guessed from position: the first row, plus following rows whose first cell is blank, at
  most 4.
- Cross-page merging is a heuristic: the last table ends in the bottom quarter of one page and the next
  starts in the top quarter of the next. Two unrelated tables in those places with the same column count
  would be merged.
- Text beside a table (a multi-column layout) is placed after the table.
- Text outside tables comes from pdfplumber, not pypdf, so text chunks also changed slightly (−6.6%
  characters). The comparison is "table-aware pipeline vs. baseline pipeline", not tables alone.
- pdfplumber is slow on large datasheets (about 30-50 s each, in the background worker).
- Markdown files keep their pipe tables as text (`table_aware` only changes PDFs).
- Hit@5 counts documents, not chunks. q04 shows this can overstate success: the document was found but
  the table chunk was not passed to the model.
- One run per question for most numbers; 3 runs for the table questions. The judge is not fully
  consistent: it scored q04's identical "not in the knowledge base" answer relevancy 5 once and 1 twice.
- Thresholds were set on this 7-document corpus. The question set is not certified yet.

## Rejected alternatives

- **Row-level chunks** (one chunk per row): lose cross-row context (a "Mean" row, or comparing rows) and
  multiply chunk count.
- **LLM table summaries at ingestion:** ingestion cost and latency (an LLM call per table, against the $0
  target), and exact values can drift in a summary.
- **camelot / tabula:** extra heavy dependencies (Ghostscript, Java). pdfplumber was approved and is pure
  Python.
- **LLM-based strategy recommendation (F9):** cost and non-deterministic. Rules are free, repeatable and
  explainable.

## How to reproduce

```powershell
.venv\Scripts\python scripts\seed_corpus.py --yes --strategy baseline   # wipes the dev DB
.venv\Scripts\python scripts\index_stats.py --label baseline
# start the API, then:
.venv\Scripts\python scripts\run_eval.py --judge --pause 8 --label BASELINE-rerun          # 43 LLM calls
.venv\Scripts\python scripts\run_eval.py --judge --tag table --repeat 2 --pause 8 --no-progress   # 30 calls
# stop the API, then the same with the default strategy:
.venv\Scripts\python scripts\seed_corpus.py --yes
.venv\Scripts\python scripts\index_stats.py --label table_aware
```

Run files are in `data/eval/runs/` (git-ignored): `index_stats_*_20261201_*.json` and
`eval_20261201_1944*`/`1947*` (baseline), `eval_20261201_1951*`/`1953*` (table-aware).
