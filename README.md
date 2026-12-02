# AI Knowledge Hub

A governed, shared knowledge layer: documents go into separate knowledge bases (KBs), a routing Knowledge Agent
picks the right KB or KBs for each question, and the answer comes only from retrieved passages, with cited
sources, provenance and cost. The Streamlit UI, the REST API and (as a design) an MCP server all use the same
layer. Capstone for BUAN/MIS 6399, Fall 2026, sponsored by MSE Technology. All documents are public.

## Use case

Picture a hardware company that sells products built on the Raspberry Pi Pico. Two teams need answers from
documents:

- **Product support** answers customer questions about the boards: pins, power, wireless, dimensions. Its agent
  uses the `hw_datasheets` KB (public Raspberry Pi datasheets and the product guide).
- **Internal IT help** answers employees' questions about data handling, encryption, acceptable use and who
  approves access. Its agent uses the `it_policies` KB. Public UT Dallas IT policies stand in for the company's
  own, which we can't publish.

Both teams call the same Hub instead of building two pipelines. They share one ingestion pipeline, one hybrid
search, one router, one evaluation method and one cost view. Each KB can still be governed on its own: it can be
switched off, measured and traced to its sources. Some questions need both KBs at once. Example: *"For a customer
demo, which wireless chip does the Pico W use, and must confidential data be encrypted when sent over a hotel
wireless network?"* The router sends it to both KBs. The answer cites the Pico W datasheet (Infineon CYW43439)
and the security policy (yes, over unsecured networks such as hotel Wi-Fi).

## Quick start (fresh clone, Windows)

You need Python 3.11, Git, about 2 GB of disk, and a free Gemini API key from https://aistudio.google.com/apikey.
Run in PowerShell:

```powershell
git clone https://github.com/eryram98/ai-knowledge-hub.git
cd ai-knowledge-hub
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt   # about 1.3 GB and 6-7 minutes (CPU torch)
copy .env.example .env                                    # then open .env and set GEMINI_API_KEY=...
```

1. **Corpus.** `data/corpus/` is git-ignored. Put the files listed in `data/corpus/MANIFEST.md` into
   `data/corpus/hw_datasheets/` and `data/corpus/it_policies/`. Most rows have no URL yet, so ask Ethan for the
   files or download them by title.
2. **Seed.** Run `.venv\Scripts\python scripts\seed_corpus.py`. It asks before wiping `backend\instance\`, starts
   the API, processes every file and stops. The first document downloads the bge-small embedder (about 128 MB).
   The whole seed takes 1-2 minutes. The Pi 5 brief is rejected as too large, which is expected.
3. **Cache the re-ranker once, online.** The demo launcher runs offline, so download the cross-encoder (about
   90 MB) first:
   ```powershell
   .venv\Scripts\python -m uvicorn api.api_app:create_app --factory --app-dir backend\app --port 8000   # terminal 1
   .venv\Scripts\python scripts\warm_up.py                                                               # terminal 2
   ```
   Every KB should print `OK`. Then stop the API with Ctrl+C.
4. **Start.** Double-click `start_demo.bat`. It checks `.venv`, `.env` and the ports, then starts the API and the
   UI with `HF_HUB_OFFLINE=1`. It runs the free warm-up (one `/search` per KB, plus an offline check) and one
   warm-up question (2 Gemini calls), then opens http://localhost:8501. Stop everything with `stop_demo.bat`.

**Checks** (all must pass):

```powershell
.venv\Scripts\python -m unittest discover -s backend\tests
.venv\Scripts\python -m unittest discover -s ui\tests
.venv\Scripts\python -m unittest discover -s scripts\tests
.venv\Scripts\python -m ruff check backend ui scripts
```

**Evaluation** (makes LLM calls, about 43 with the judge; the script asks first):
`.venv\Scripts\python scripts\run_eval.py --judge --pause 8`.

## Documents

| File | What's in it |
|---|---|
| `docs/SPEC.md` | Source of truth: goal, stack, API, features and "Done when" |
| `docs/ARCHITECTURE.md` | Components, both flows, the MCP design, future work |
| `docs/DEMO_SCRIPT.md` | The Dec 8 demo, step by step, with fallbacks |
| `docs/TABLE_CHALLENGE.md` | Table Challenge (F8), strategy recommendation (F9), re-ranking (F7): method and numbers |
| `docs/ROUTER_EXPLAINED.md` | How routing works and why |
| `docs/PROGRESS.md` | Status, decisions, known issues, evaluation numbers, the numbers for the deck |
| `AGENTS.md` | Working rules for AI coding assistants on this repo |

Team: Ethan (LLM and backend), Erynn (ingestion core, repo owner), Benson and Nityanand (project managers).
