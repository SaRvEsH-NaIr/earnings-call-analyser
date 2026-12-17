"""Score field accuracy on matched claims and report unmatched rows."""

import argparse
from collections import defaultdict, deque
from collections.abc import Iterable
from pathlib import Path

from claims.models import GOLD, key, rows

FIELDS = ("metric", "comparison", "low", "high", "period", "period_type", "basis")


def contained_quote(a: str, b: str) -> bool:
    shorter, longer = sorted((a.strip(), b.strip()), key=len)
    return len(shorter.split()) >= 5 and shorter in longer


def compare(
    gold: Iterable[dict],
    predictions: Iterable[dict],
    blind: bool = False,
    *,
    relaxed: bool = False,
) -> dict:
    selected = [row for row in gold if not blind or row.get("source") == "blind"]
    chunks = {row["chunk_id"] for row in selected}
    pending = defaultdict(deque)
    for row in predictions:
        if not blind or row["chunk_id"] in chunks:
            pending[key(row)].append(row)

    # Reserve exact matches before considering unique, same-chunk containment.
    pairs = []
    remaining = []
    for row in selected:
        queue = pending[key(row)]
        if queue:
            pairs.append((row, queue.popleft()))
        else:
            remaining.append(row)
    exact = len(pairs)
    correct = dict.fromkeys(FIELDS, 0)
    matched = 0
    complete = 0
    missed = []
    for row in remaining:
        identity = key(row)
        if relaxed:
            candidates = [
                k
                for k, queue in pending.items()
                if queue and k[0] == identity[0] and contained_quote(k[1], identity[1])
            ]
            if len(candidates) == 1:
                candidate = candidates[0]
                eligible = sum(
                    other["chunk_id"] == candidate[0]
                    and contained_quote(other["quote"], candidate[1])
                    for other in remaining
                )
                if eligible == 1 and len(pending[candidate]) == 1:
                    pairs.append((row, pending[candidate].popleft()))
                    continue
        missed.append(identity)
        print("Missed", *identity)
    for row, prediction in pairs:
        identity = key(row)
        matched += 1
        print("Matched" if identity == key(prediction) else "Contained", *identity)
        complete += all(f in prediction and prediction[f] == row[f] for f in FIELDS)
        for field in FIELDS:
            if field in prediction and prediction[field] == row[field]:
                correct[field] += 1
            else:
                print(
                    f"  {field}: gold={row[field]!r}, predicted={prediction.get(field, '<missing>')!r}"
                )
    extra = [identity for identity, queue in pending.items() for _ in queue]
    for identity in extra:
        print("Extra", *identity)
    print(
        f"Matched: {matched}  Missed gold: {len(missed)}  Extra predictions: {len(extra)}"
    )
    accuracy = {}
    for field, count in correct.items():
        accuracy[field] = count / matched if matched else None
        score = f"{accuracy[field]:.1%}" if matched else "N/A"
        print(f"{field}: {score} ({count}/{matched})")
    total = matched + len(extra)
    precision = matched / total if total else None
    recall = matched / len(selected) if selected else None
    f1 = 2 * matched / (total + len(selected)) if total + len(selected) else None
    print(f"Exact: {exact}  All fields correct: {complete}/{len(selected)}")
    print(f"Precision: {precision}  Recall: {recall}  F1: {f1}")
    return {
        "exact": exact,
        "complete": complete,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "accuracy": accuracy,
        "matched": matched,
        "missed": len(missed),
        "extra": len(extra),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--blind", action="store_true")
    parser.add_argument(
        "--relaxed",
        action="store_true",
        help="Allow unique quote containment within a chunk (minimum five words)",
    )
    args = parser.parse_args()
    compare(rows(GOLD), rows(args.predictions), args.blind, relaxed=args.relaxed)


if __name__ == "__main__":
    main()
