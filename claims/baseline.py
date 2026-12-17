"""Evaluate original or revised extraction on blind chunks only."""

import argparse
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

from claims.compare import compare
from claims.extract import (
    KEYWORDS,
    TIMEOUT_SECONDS,
    analyst_context,
    make_drafts,
    request_claims,
)
from claims.models import GOLD, append, rows
from ingest.chunker import TranscriptChunk

OUT = Path("eval/results/claims_baseline")


def run(client: genai.Client, model: str, *, revised: bool = False) -> None:
    out = OUT.with_name("claims_revised") if revised else OUT
    gold = [r for r in rows(GOLD) if r.get("source") == "blind"]
    ids = dict.fromkeys(r["chunk_id"] for r in gold)
    out.mkdir(parents=True, exist_ok=True)
    log = out / "responses.jsonl"
    saved = {r["chunk_id"]: r for r in rows(log)} if log.exists() else {}
    called = False
    for n, cid in enumerate(ids, 1):
        if cid in saved:
            if saved[cid]["model"] != model:
                raise ValueError("Saved baseline uses a different model")
            continue
        stem, index = cid.rsplit("_", 1)
        company = stem.rsplit("_", 2)[0]
        path = Path("data/processed") / company / f"{stem}.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        i = int(index)
        chunk = TranscriptChunk.model_validate_json(lines[i])
        previous = (
            TranscriptChunk.model_validate_json(lines[i - 1])
            if i and lines[i - 1].strip()
            else None
        )
        question = analyst_context(chunk, previous) if revised else ""
        if chunk.speaker_role != "management" or not KEYWORDS.search(chunk.text):
            raise ValueError(f"Filtered chunk: {cid}")
        if called:
            time.sleep(4)
        called = True
        print(f"[{n}/{len(ids)}] {cid}", flush=True)
        result = request_claims(
            client,
            model,
            chunk,
            cid,
            original=not revised,
            question=question,
            failed_path=out / "failed.jsonl",
        )
        if result is None:
            raise RuntimeError("Incomplete baseline. Rerun to resume.")
        drafts = [
            dict(chunk_id=cid, **d.model_dump()) for d in make_drafts(result, chunk)
        ]
        saved[cid] = {
            "chunk_id": cid,
            "model": model,
            "used_question": bool(question),
            "response": result.model_dump(),
            "drafts": drafts,
        }
        append(log, saved[cid])
    predictions = [d for cid in ids for d in saved[cid]["drafts"]]
    (out / "predictions.jsonl").write_text(
        "".join(json.dumps(d) + "\n" for d in predictions), encoding="utf-8"
    )
    scores = compare(gold, predictions, blind=True)
    (out / "scores.json").write_text(
        json.dumps(dict(model=model, chunks=len(ids), **scores), indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revised", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    options = types.HttpOptions(
        timeout=TIMEOUT_SECONDS * 1000, retry_options=types.HttpRetryOptions(attempts=1)
    )
    with genai.Client(
        api_key=os.environ["GEMINI_API_KEY"], http_options=options
    ) as client:
        run(client, os.environ["GEMINI_MODEL"], revised=args.revised)
