"""Process a single company's calls, caching each completed Gemini response."""

import argparse
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

from checker.store import run_all
from claims.extract import (
    KEYWORDS,
    TIMEOUT_SECONDS,
    analyst_context,
    make_drafts,
    request_claims,
)
from claims.models import GOLD, key, rows
from claims.review import DELETED
from ingest.chunker import TranscriptChunk, process_transcript
from pipeline.export_app import COMPANIES, reviewed_keys


def process(company: str) -> None:
    if company not in COMPANIES:
        raise ValueError("Choose one company")
    load_dotenv()
    model = os.environ["GEMINI_MODEL"]
    cache = Path("db/pipeline") / company / model
    cache.mkdir(parents=True, exist_ok=True)
    reviewed = reviewed_keys()
    data = {
        key(r): {**r, "reviewed": key(r) in reviewed}
        for r in rows(GOLD)
        if r["company"] == company
    }
    blocked = {key(r) for r in rows(DELETED)} if DELETED.exists() else set()
    blocked.update(
        (r["chunk_id"], r["original_quote"])
        for r in data.values()
        if "original_quote" in r
    )
    processed = Path("data/processed") / company
    for pdf in sorted((Path("data") / company).glob("FY??_Q?/transcript.pdf")):
        period = pdf.parent.name
        path = processed / f"{company}_{period}.jsonl"
        if not path.exists():
            process_transcript(pdf, company, period, path)
    files = sorted(processed.glob(f"{company}_FY??_Q?.jsonl"))
    if not files:
        raise SystemExit("No transcripts found")
    options = types.HttpOptions(
        timeout=TIMEOUT_SECONDS * 1000, retry_options=types.HttpRetryOptions(attempts=1)
    )
    called = False
    with genai.Client(
        api_key=os.environ["GEMINI_API_KEY"], http_options=options
    ) as client:
        for path in files:
            previous = None
            for index, line in enumerate(path.read_text(encoding="utf8").splitlines()):
                if not line.strip():
                    continue
                chunk = TranscriptChunk.model_validate_json(line)
                question = analyst_context(chunk, previous)
                previous = chunk
                if (
                    chunk.company != company
                    or path.stem != f"{company}_{chunk.quarter}"
                ):
                    raise ValueError(f"Unexpected transcript metadata in {path}")
                if chunk.speaker_role != "management" or not KEYWORDS.search(
                    chunk.text
                ):
                    continue
                cid = f"{path.stem}_{index}"
                checkpoint = cache / f"{cid}.json"
                if not checkpoint.exists():
                    if called:
                        time.sleep(4)
                    called = True
                    print(cid, flush=True)
                    result = request_claims(
                        client,
                        model,
                        chunk,
                        cid,
                        question=question,
                        failed_path=cache / "failed.jsonl",
                    )
                    if result is None:
                        raise SystemExit(
                            "Request failed. Rerun to resume from cached chunks."
                        )
                    drafts = [
                        {"chunk_id": cid, **c.model_dump(), "reviewed": False}
                        for c in make_drafts(result, chunk)
                    ]
                    tmp = checkpoint.with_suffix(".tmp")
                    tmp.write_text(json.dumps(drafts), encoding="utf8")
                    tmp.replace(checkpoint)
                for row in json.loads(checkpoint.read_text(encoding="utf8")):
                    if key(row) in blocked:
                        continue
                    # A shorter quote for an already labelled commitment is the same claim.
                    if any(
                        r["chunk_id"] == cid
                        and r["metric"] == row["metric"]
                        and (r["quote"] in row["quote"] or row["quote"] in r["quote"])
                        for r in data.values()
                    ):
                        continue
                    data.setdefault(key(row), row)
    missing = {p.stem for p in files} - {
        r["chunk_id"].rsplit("_", 1)[0] for r in data.values()
    }
    if missing:
        raise SystemExit(
            f"No claims for {sorted(missing)}. Review transcripts before publishing."
        )
    output = cache / "claims.jsonl"
    output.write_text(
        "".join(json.dumps(r) + "\n" for r in data.values()), encoding="utf8"
    )
    run_all(output)
    print(
        f"Checked {len(files)} calls for {company}. Export with python -m pipeline.export_app"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("company", choices=COMPANIES)
    process(parser.parse_args().company)
