"""Interactively review drafts and append validated gold claims."""

from pathlib import Path

from pydantic import ValidationError

from claims.models import GOLD, RAW, Claim, append, key, rows

DELETED = Path("eval/claims_deleted.jsonl")


def review() -> None:
    seen = set()
    for path in (GOLD, DELETED):
        if path.exists():
            for row in rows(path):
                seen.add(key(row))
                if "original_quote" in row:
                    seen.add((row["chunk_id"], row["original_quote"]))
    GOLD.touch(exist_ok=True)
    for draft in rows(RAW):
        if key(draft) in seen:
            continue
        current = draft.copy()
        while True:
            print(f"\n{draft['chunk_id']}")
            for field in Claim.model_fields:
                print(f"{field}: {current.get(field)}")
            action = input("[a]ccept [e]dit [d]elete [q]uit > ").strip().lower()
            if action == "q":
                return
            if action == "d":
                append(
                    DELETED, {"chunk_id": draft["chunk_id"], "quote": draft["quote"]}
                )
                break
            if action == "e":
                for field in Claim.model_fields:
                    value = input(f"{field} [{current.get(field)}] > ")
                    if value:
                        current[field] = None if value.lower() == "null" else value
            elif action != "a":
                continue
            try:
                claim = Claim.model_validate(current)
            except ValidationError as exc:
                print(exc)
                continue
            gold = {"chunk_id": draft["chunk_id"], **claim.model_dump()}
            if key(gold) in seen:
                print(
                    "This quote has already been reviewed. Edit or delete this draft."
                )
                continue
            if "source" in draft:
                gold["source"] = draft["source"]
            changed = [f for f in Claim.model_fields if gold[f] != draft.get(f)]
            if changed:
                gold.update(edited=True, edited_fields=changed)
            if "quote" in changed:
                gold["original_quote"] = draft["quote"]
            append(GOLD, gold)
            seen.add(key(gold))
            break
        seen.add(key(draft))
    print("Review complete")


if __name__ == "__main__":
    review()
