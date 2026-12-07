# Demo script (final demo, 2026-12-08)

About 7 minutes of live demo. Every question below was run against the seeded dev DB on 2026-12-01. The table and
off-topic questions are the eval set's q04 and q08 (`data/eval/eval_set.jsonl`), so `scripts\run_eval.py` scores
them. The two-KB question is not in the set: it was asked 3 times by hand. Numbers
to quote are in `docs/PROGRESS.md`, "Numbers for the deck". Architecture and future work: `docs/ARCHITECTURE.md`.

## Use case (say this first, 30 s)

A hardware company sells products built on the Raspberry Pi Pico. Its **product-support agent** answers customer
questions from the `hw_datasheets` KB (public Raspberry Pi datasheets). Its **internal IT help agent** answers
employees from the `it_policies` KB. Public UT Dallas IT policies stand in for the company's own, which can't be
public. Both teams call **the same Hub** instead of building two pipelines: one ingestion pipeline, one hybrid
search, one router, one evaluation method, one cost view, and each KB governed on its own. Some questions need
both, which is step 3.

## Before you present

**The night before**
1. Seeded state: `.venv\Scripts\python scripts\seed_corpus.py` (asks before wiping). Every file ends `success`;
   the RPi 5 brief is `rejected: file_too_large`, which is expected.
2. With the API stopped, copy `backend\instance\` to `backend\instance_backup\`. This is the fallback and the
   way to undo the step 2 upload after a rehearsal.
3. Rehearse twice with a stopwatch, then restore the backup.

**30 minutes ahead**
1. Double-click `start_demo.bat`. The warm-up must print `OK` for both KBs and `Offline check passed`, and the
   warm-up question should take under 10 s. The first search takes about 15 s (it loads both models); that is
   expected. A `DISABLED` line means a KB was left off after a rehearsal: switch
   it on in Operations (View as Admin).
2. View as **Admin**, Operations page: both KBs switched on. Then switch back to **Customer** and open
   Library: the app should start the demo there.
3. Create the upload file: `Set-Content $env:TEMP\pico2-notes.txt "The Raspberry Pi Pico 2 uses the RP2350 microcontroller with dual Arm Cortex-M33 cores at 150 MHz and 520 kB of SRAM."`
4. Open the backup video and the screenshots in another window, in case you need them.

**If Gemini is slow (every step):** the UI waits up to 180 s with a spinner. Keep talking over it, using the
fallback line for that step, and don't click twice. If a "busy" message appears (503 `llm_unavailable` after 3
retries), wait 30 s and ask once more. If it still fails, switch to the screenshot or video for that step and
say so. Measured: `/ask` usually takes 2-4 s, but has taken 18-110 s at bad times.

## The flow

The app opens in the **Customer** view (sidebar: **View as** Customer, pages Library and Ask). Halfway through you
switch **View as** to **Admin** (pages Ask, Documents, Operations). Say once: "This switch is a view, not
security: there's no login yet; real per-user access is future work."

### Part A: the customer

#### 1. Library (30 s)

- Library page: one card per knowledge base, with its description and its ready documents ("Updated N days ago",
  and a **Source** link for `pico-datasheet.pdf` from `MANIFEST.md`).
- Say: a customer sees what they can ask about, nothing technical. A switched-off KB disappears from here (we'll
  see it in step 8); that stands in for "the KBs you have access to".
- *Fallback line:* none needed (no LLM).

#### 2. Ask across both KBs (1 min)

- Ask page: click the first "Try one" example, **Pico W chip + hotel Wi-Fi rule** (**For a customer demo, which
  wireless chip does the Pico W use, and must confidential data be encrypted when sent over a hotel wireless
  network?**), then **Ask**. The spinner shows the seconds.
- Expected (3 of 3 runs on 2026-12-01, about 3.3 s each): one line, **Routed to IT policies, hardware
  datasheets** — "Requires the wireless chip specification from the hardware datasheet and data encryption rules
  from IT policies." Answer: "The Pico W uses an Infineon CYW43439 wireless chip [2][3]. Yes, confidential data
  must be encrypted during transmission over unsecured networks such as a hotel wireless network [1]."
- Point at: the routing line (the agent picked both KBs, the customer picked none), and **Sources**: only the
  cited ones, [1] `policy-utdbp3096.pdf` p. 5–6, [2] Pico W datasheet p. 18, [3] p. 5. Open one: the passage and,
  when listed, its source link.
- *Fallback line:* "It's making two LLM calls: one to route, one to answer from the retrieved chunks only.
  Retrieval and re-ranking are local and take about 1-2 s."

#### 3. Off-topic (20 s)

- Click **Banana bread?** (**What is a good recipe for banana bread?**), then **Ask**.
- Expected: **Routed to no knowledge base** with an **Off-topic** badge, no sources, and a reply saying it isn't
  in the knowledge base, listing what the KBs cover. One LLM call (the router), no retrieval, no answer call, so
  nothing is made up.
- *Fallback line:* "Only the router runs here; when no KB fits, we stop before retrieval."

#### 4. The table question (45 s)

- Click **Who approves data in a criminal case** (**Who has to approve a request for a user's data in a criminal
  investigation at UT Dallas?**), then **Ask**.
- Expected (FINAL run and 3 of 3 F7 runs): routed to **IT policies**; "For a criminal investigation at UT Dallas,
  the request must be approved by the UTD Attorney [9]." The wording varies. Open source **[9]**
  `Process_UserData.pdf` p. 1: the table shows one row per line, starting "Table from Process_UserData.pdf, page 1"
  then "| Purpose | User(s) involved | Authorized requestor | Authorized approver | ...".
- Say: the answer came from a table. How it got there is in the admin view, next.
- *Fallback line:* "Retrieval is deterministic, so the table chunk is in the 10 the model sees every time; only
  the answer wording varies."

### Part B: the admin

#### 5. Same answer, technical details (1 min)

- Sidebar: **View as** → **Admin**. You stay on Ask, with the same answer, and a collapsed **Technical details**
  section appears under the sources. Open it.
- Point at the retrieval table: [9] `Process_UserData.pdf` **RRF #13 → #9**, cited; the other nine sources
  (not cited) with their ranks, re-rank scores and chunk ids; the note "Re-ranked: the top 20 search results were
  scored again ... and the best 10 kept" (hover the **?** for the cross-encoder's name); latency, tokens and the
  tokens of each call (route, answer).
- Say the Table Challenge story in three lines:
  - *Baseline:* pypdf flattened the table to one cell per line, and the question was never answered (0 of 3).
  - *Table Challenge:* each table becomes one Markdown chunk with its header and a caption. Now the chunk is the
    KB's #1 vector match, but BM25 misses it and RRF puts it at #13, outside the 10 the model sees.
  - *Re-ranking:* the cross-encoder reads question and chunk together and lifts it to #9, so it's answered.
- Honest caveat, if asked: hit@5 counts that document as a miss (it is #9, not top 5); hit@10 is 14/14.
- *Fallback line:* if it answered "not in the knowledge base", the table shows the chunk at #9 anyway: the answer
  model declined although the chunk was there.

#### 6. Judge the answer (30 s)

- In **Technical details**, click **Judge this answer**. Expected: two badges, **Faithfulness 5/5** and
  **Answer relevancy 5/5** (the FINAL run judged all five table questions 5/5). **Judge's reason** opens the
  one-line reason and the judge's tokens.
- Say: the Judge Agent is a separate LLM call. It checks every claim against the cited chunks' full text
  (faithfulness) and whether the answer addresses the question (relevancy). Its tokens go on the same query log
  row. The eval set is meant to be certified by people, because an LLM judge isn't fully consistent.
- *Fallback line:* "The judge is a third LLM call. The FINAL eval run scored all 14 on-topic answers this way",
  then quote the FINAL faithfulness and relevancy.

#### 7. Documents: strategy recommendation and an upload (1.5 min)

- Documents page, KB `hardware datasheets`. The documents table: status, **Last updated** ("N days ago") and the
  **Open** source link for `pico-datasheet.pdf`.
- **Chunking strategy**: the **Pico W row** has the orange **Differs** chip: applied `Table-aware`, recommended
  `Baseline (fixed-size)`, reason "Only 2 small tables (1% of the text) in running prose; fixed-size chunks are
  enough." Compare it with `pico-datasheet.pdf`: "7 tables (6% of the text); fixed-size windows would cut rows
  off from their headers."
- Say: every document gets a free, rule-based structure analysis (tables, share of text in tables, headings,
  line length) and a recommendation with a reason. We apply `table_aware` by default and flag where the advice
  differs. No LLM, so it's deterministic and costs nothing.
- Open **Manage documents** → **Upload** and add `%TEMP%\pico2-notes.txt`. Its status goes Queued → Processing →
  Ready by itself (refreshing every 2 s, stopping when done). Its recommendation is `Baseline`: "Not a PDF:
  table-aware extraction only changes PDFs, so fixed-size chunks." Ingestion makes no LLM calls, so it costs $0.
  Duplicates are allowed, so upload it only once; restore `backend\instance_backup\` after a rehearsal.
- *Fallback line:* "Processing runs in a background worker; a text file takes a few seconds." If it sits in
  Queued for more than 30 s, move on and come back.

#### 8. Operations: cost next to quality, then turn a KB off (1.5 min)

- Operations page. **Quality**: the FINAL eval numbers (routing 100%, hit@5 86%, context recall 0.89,
  faithfulness and relevancy 5.00 / 5) and "Latest eval: FINAL, Dec 1, 22:42, 15 questions." **Cost**: est. cost
  per question (eval) **$0.0015** and per /ask (live). Say: the free tier is billed $0; these are what the same
  calls would cost on Gemini's paid tier, using prices from Google's pricing page (checked 2026-12-01).
- **Usage**, Today: the questions just asked and the four charts: cost and tokens per KB (the two-KB question
  counts in both), tokens per step (route, answer, judge; output is a thin cap because answers are short), and
  the latency of the recent questions. The tables behind them are under **Details** (Ingestion shows 0 model
  tokens).
- Switch **IT policies** off. Then **View as** → **Customer**: the Library now shows only hardware datasheets.
  On Ask, click the step 2 example again and **Ask**. Expected: routed to **hardware datasheets** only, with an
  orange **Not searched, switched off: IT policies** badge. The answer names the CYW43439 and adds "The provided
  sources do not contain information regarding whether confidential data must be encrypted when sent over a hotel
  wireless network." (1 run, 2026-12-01, 3.5 s.)
- **View as** → **Admin**, Operations, switch **IT policies** on again. *Don't skip this:* a disabled KB stays
  disabled after a restart.
- Say: each KB can be governed on its own. It keeps its documents but isn't routed to or searched, and the same
  switch would apply to any consumer (UI, REST, or an MCP tool).
- *Fallback line:* "Disabling is a stored flag, so the router simply isn't offered that KB." Toggling is
  instant; only the re-ask needs Gemini.

### Close (15 s)

The same layer serves the UI, the REST API and, as designed in `docs/ARCHITECTURE.md`, an MCP server
(`search_knowledge`, `ask_knowledge`). Future work: per-user KB access via SSO groups (today's view switch is not
security), moving documents between KBs, graph retrieval, SQL and spreadsheets, a table-trained re-ranker,
publication-date freshness, a durable job queue.

## Fallbacks

**Gemini slow or busy:** see "If Gemini is slow" above. If the quota is used up, switch the model in `.env`
(`GEMINI_MODEL=gemini-3.8-flash` also needs all three thinking variables set to `low`), restart with
`stop_demo.bat` and `start_demo.bat`, and the warm-up runs again.

**API down:** the UI says it can't reach the API. Run `stop_demo.bat`, then `start_demo.bat` (about 20 s with
the warm-up). If the data looks wrong, stop, replace `backend\instance\` with `backend\instance_backup\`, and
start again. Last resort: re-seed (`scripts\seed_corpus.py`, about 2 minutes).

**Warm-up says a model failed offline:** start the API once without `HF_HUB_OFFLINE` (the manual start in
`README.md`, step 3) to download it, then use `start_demo.bat` again.

**Backup video and screenshots** (record on Dec 7 while Gemini is fast; not in the repo): the whole flow above,
plus a screenshot of each answer with its sources expanded and of the Operations page. If the API or Gemini
can't recover within a minute, switch to them and say so; don't present a recording as live.

**A wrong answer live:** say so, open the sources to show what was retrieved, and move on. The evaluation
numbers in `docs/PROGRESS.md` are the honest picture.

## Manual start (if the launcher fails)

```powershell
# Terminal 1: API (one process only, no --workers)
$env:HF_HUB_OFFLINE = '1'
.venv\Scripts\python -m uvicorn api.api_app:create_app --factory --app-dir backend\app --port 8000
# Terminal 2: warm-up (free), then the UI at http://localhost:8501
.venv\Scripts\python scripts\warm_up.py --api-offline
.venv\Scripts\python -m streamlit run ui\app.py
```
