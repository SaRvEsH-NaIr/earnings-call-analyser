# CallScope | Earnings Call Analyser

[Open CallScope](https://callscope-earnings.onrender.com/) · [API health](https://callscope-earnings-api.onrender.com/api/health)

CallScope tracks guidance from Infosys and Asian Paints across six quarters each
(FY26 Q1 through FY27 Q2). The bundled SQLite snapshot contains 41 statements,
33 from Infosys and 8 from Asian Paints. The UI groups repeated promises within
a call. Browsing claims and verdicts requires no model calls.

## How it works

The claim tracker displays public management guidance and the result for the promised
period. A latest-quarter value is context only while an annual result is pending.
Claims without hand review carry `reviewed: false` and display **Unreviewed**.
The initial Infosys labels were manually supplied or reviewed. The seven assisted
Asian Paints labels remain unreviewed. An explicit `reviewed` flag in the gold JSONL
overrides that convention. Keep the gold set separate from newly extracted drafts.

PyMuPDF splits transcripts by speaker. Gemini extracts structured guidance from
candidate management statements. A Python checker compares targets with reported
figures from financial PDFs. Coverage depends on the supported metrics and the
guidance management discloses. Unreviewed extractions can contain mistakes.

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

## One company per run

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

## Public snapshot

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
