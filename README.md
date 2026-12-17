# CallScope

**Did management deliver on its guidance?** CallScope pairs earnings-call quotes with the results for the period management promised. Each card shows the target, the reported figure and where to find both in the source documents.

[Open CallScope](https://callscope-earnings.onrender.com/) · [Architecture](#architecture) · [Evaluation](#evaluation) · [Run locally](#running-the-app)

![CallScope showing Infosys FY26 guidance, actual results and an Iris answer with transcript citations](docs/images/callscope.png)

## Follow a promise from call to results

1. **Choose Infosys and Q1 FY26.** The tracker groups repeated guidance into one card. Expand **Also stated by** to see where another speaker made the same commitment.
2. **Check the target period.** In the Q1 call, management gave guidance for the full financial year. CallScope compares it with FY26 results, even though the statement appears under Q1.
3. **Trace the evidence.** The call and results page numbers on each card point to the underlying documents.

| FY26 target from the Q1 call | Guidance | FY26 result | Verdict | Sources |
| --- | ---: | ---: | --- | --- |
| Year-over-year revenue growth in constant currency | 1–3% | 3.1% | **Exceeded** | Call p. 3 · Fact sheet p. 1 |
| Operating margin | 20–22% | 20.3% | **Met** | Call p. 3 · Fact sheet p. 4 |

**Ask Iris** what management said about operating margins. The cited answer in the screenshot gives a quarterly margin of **20.8%**. The card shows **20.3%** for the full year. The two figures answer different questions.

## Architecture

```mermaid
flowchart TB
    subgraph prep["Prepare the data offline"]
        T[Transcript PDFs] --> C[Speaker turns with page numbers]
        C --> G[Gemini claim extraction]
        F[Fact sheets and results PDFs] --> D[Financial facts]
        G --> V[Python verdict checker]
        D --> V
        V --> S[(Published SQLite snapshot)]
        D --> S
        C --> I[Transcript indexing]
        I --> Q[(Qdrant)]
    end
    subgraph live["Serve the app on Render"]
        UI[React dashboard] <-->|HTTP| API[FastAPI]
        API -->|Browse claims| S
        API -->|Ask Iris| R[BM25 passage ranking]
        Q -->|Management excerpts for one call| R
        R --> L[Gemini answer]
        L -->|Answer and source references| API
    end
```

### How the data moves

- **Extract.** [PyMuPDF splits each transcript](ingest/chunker.py) into speaker turns. The [pipeline](pipeline/run_all.py) filters candidate management statements and caches Gemini responses, including those with no claims.
- **Verify.** The [checker](checker/verdict.py) matches company, metric, target period and reporting basis. It applies inclusive thresholds and accounts for metrics where lower is better. A missing annual result stays **Pending**. The latest quarter provides context only. **Can’t verify** covers cases such as a missing target period.
- **Publish.** The [exporter](pipeline/export_app.py) packages claims, facts and verdicts for the [read-only API](backend/main.py). The snapshot covers 12 calls from Q1 FY26 through Q2 FY27, with 33 Infosys statements and 8 Asian Paints statements. Browsing uses no model calls.
- **Answer.** [Iris](retrieval/answer.py) retrieves management excerpts for the selected call, ranks passages with BM25 and asks Gemini to answer from the excerpts. The API maps source references back to transcript pages.

## Coverage and review

Coverage depends on the supported metrics and the guidance management discloses.
An unreviewed extraction may misidentify the metric, target or period.
Claims without hand review carry `reviewed: false` and display **Unreviewed**.
The initial Infosys labels were manually supplied or reviewed. The seven assisted
Asian Paints labels remain unreviewed. An explicit `reviewed` flag in the gold JSONL
overrides that convention. Keep the gold set separate from newly extracted drafts.

## Running the app

The web app uses the deployed API by default. From `web/` run `npm ci`, then
`npm run dev`. Use `npm run build` for production. Set `VITE_API_URL` to the backend
origin without /api to override it. Never put secrets in a Vite variable.

For local API development run `python -m uvicorn backend.main:app --port 8000`
from the repo root. Set `VITE_API_URL=http://127.0.0.1:8000` in `web/.env.local`
and restart Vite. For quota-free local chat set both `CALLSCOPE_LOCAL=1` and
`CALLSCOPE_EXTRACTIVE=1` in the API process. This uses local transcript chunks
and returns cited passages. The ten-question regression test checks expected
speakers and page spans in this mode. It does not grade generated prose.

Render uses `pip install -r backend/requirements.txt` and
`uvicorn backend.main:app --host 0.0.0.0 --port $PORT --workers 1 --no-proxy-headers`.
Set `QDRANT_URL`, `QDRANT_API_KEY`, `GEMINI_MODEL`, `GEMINI_API_KEY`, and optionally
`QDRANT_COLLECTION` on Render. Set `VERCEL_ORIGIN` to the exact HTTPS origin of the frontend. Local Vite origins on port 5173 are enabled. The chat route limits each
visitor IP to 10 requests per rolling hour. Counters reset on process restart.
The app retrieves management excerpts for one call from Qdrant and ranks short
windows with BM25 in Python. Gemini selects supporting sources and the server
renders their page spans. The Evaluation page reports saved benchmarks, including
the separate hybrid search baseline described below.

## Rebuilding the data (optional)

The original PDFs, credentials and working database are excluded from Git.
Place each transcript.pdf alongside fact_sheet.pdf (Infosys) or results.pdf
(Asian Paints) under `data/<company>/FYxx_Qn/`. See [metric notes](data/NOTES.md).
Install the development dependencies and run `python -m facts.load` first.

### One company per run

From the repo root, activate the Python 3.12 virtual environment, install
`requirements-dev.txt`, and configure `GEMINI_API_KEY` and `GEMINI_MODEL` in
the ignored root `.env`. The following commands consume quota. Run **one** at a
time and check remaining quota before starting another company.

```powershell
python -m pipeline.run_all infosys
# Separate run for Asian Paints
python -m pipeline.run_all asian_paints
```

The pipeline reuses processed JSONL or chunks missing calls from
`data/<company>/FYxx_Qn/transcript.pdf`. It expects the existing facts database
and `eval/claims_gold.jsonl`. It caches successful chunks, including empty results,
under `db/pipeline/<company>/<model>/`. Rerun the same command to resume. Gold
claims take precedence. Verdicts are upserted by chunk ID and quote hash.
Changing transcripts or prompts requires a fresh checkpoint directory.
This command does not embed transcripts, rebuild financial facts or deploy the app.

### Public snapshot

```powershell
python -m pipeline.export_app
```

This rebuilds `backend/data/app.sqlite` from the current verdicts and facts.
It checks transcript quotes and speakers, omits internal paths, logs and credentials,
and scans exported fields for private data. Review new source material for public
release before committing the snapshot. The Render web service reads this file
in read-only mode from the Git branch `codex/callscope`. Updating a local database
does not update that branch. Only publish a reviewed snapshot on that branch.

## Evaluation

- [Hybrid retrieval](eval/results/baseline.json) scored 90% hit@3, 50% precision@1 and 0.6833 MRR on ten questions. This benchmark uses Gemini embeddings and FastEmbed BM25 with reciprocal rank fusion in Qdrant.
- [Extraction](eval/results/claims_comparison.json) compares the original and revised prompts with strict and relaxed quote matching.
- [Verdict checks](eval/results/verdict_cc_fix.json) matched 21 of 21 reference verdicts after correcting the constant-currency lookup.

These are small development sets. The results do not establish accuracy on new companies.
Run `python -m pytest -q` and `ruff check .` from the repository root after installing
`requirements-dev.txt`. Tests requiring missing local documents are skipped.
From `web/`, run `node --test promises.test.mjs` to check grouping.
