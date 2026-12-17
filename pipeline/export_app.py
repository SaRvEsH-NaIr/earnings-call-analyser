"""Produce a fresh, portable public snapshot, never copying the source DB file."""

import hashlib
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from claims.models import GOLD, key, rows
from facts.schema import DB_PATH, METRICS

APP = Path("backend/data/app.sqlite")
COMPANIES = ("infosys", "asian_paints")
SCHEMA = """
CREATE TABLE claims(id INTEGER PRIMARY KEY, company TEXT, call_quarter TEXT, metric TEXT,
 comparison TEXT, low REAL, high REAL, period TEXT, period_type TEXT, basis TEXT,
 speaker TEXT, quote TEXT, page INTEGER, reviewed INTEGER CHECK(reviewed IN (0,1)));
CREATE TABLE verdicts(id INTEGER PRIMARY KEY REFERENCES claims, verdict TEXT, actual_value REAL,
 actual_period TEXT, actual_basis TEXT, fact_page INTEGER, latest_quarter_period TEXT,
 latest_quarter_value REAL, alt_basis_value REAL, alt_basis_verdict TEXT);
CREATE TABLE facts(company TEXT, period TEXT, metric TEXT, basis TEXT, value REAL, unit TEXT,
 page INTEGER, PRIMARY KEY(company,period,metric,basis));
"""
PRIVATE = re.compile(
    r"(?i)(?:[a-z]:[\\/]|/users/|/home/|https?://|[\w.+-]+@[\w.-]+\.\w+|AIza[\w-]{30}|sk-[\w-]{20}|gh[pousr]_|api[_ -]?key|password|bearer |PRIVATE KEY)"
)


def reviewed_keys() -> set[tuple[str, str]]:
    # Infosys blind labels were provided manually. Asian Paints blind labels were assisted.
    return {
        key(r)
        for r in rows(GOLD)
        if r.get("reviewed", r.get("source") != "blind" or r["company"] == "infosys")
    }


def export(db: Path = DB_PATH, destination: Path = APP) -> None:
    reviewed = reviewed_keys()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as file:
        temp = Path(file.name)
    try:
        with (
            closing(
                sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
            ) as src,
            closing(sqlite3.connect(temp)) as dst,
        ):
            src.row_factory = sqlite3.Row
            dst.executescript(SCHEMA)
            transcripts = {}
            for i, r in enumerate(
                src.execute(
                    "SELECT * FROM verdicts ORDER BY company, call_quarter, chunk_id, quote"
                ),
                1,
            ):
                company, q = r["company"], r["call_quarter"]
                if company not in COMPANIES or not re.fullmatch(r"FY\d\d_Q[1-4]", q):
                    raise ValueError("Unknown public transcript")
                stem = f"{company}_{q}"
                if stem not in transcripts:
                    transcripts[stem] = list(
                        rows(Path("data/processed") / company / f"{stem}.jsonl")
                    )
                chunk = transcripts[stem][int(r["chunk_id"].removeprefix(stem + "_"))]
                if (
                    r["speaker"] != chunk["speaker"]
                    or r["quote"] not in chunk["text"]
                    or r["metric"] not in METRICS
                ):
                    raise ValueError(f"Unverified source {r['chunk_id']}")
                dst.execute(
                    "INSERT INTO claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        i,
                        company,
                        q,
                        r["metric"],
                        r["comparison"],
                        r["low"],
                        r["high"],
                        r["period"],
                        r["period_type"],
                        r["basis"],
                        r["speaker"],
                        r["quote"],
                        r["page"],
                        key(r) in reviewed,
                    ),
                )
                dst.execute(
                    "INSERT INTO verdicts VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        i,
                        r["verdict"],
                        r["actual_value"],
                        r["actual_period"],
                        r["actual_basis"],
                        r["fact_page"],
                        r["latest_quarter_period"],
                        r["latest_quarter_value"],
                        r["alt_basis_value"],
                        r["alt_basis_verdict"],
                    ),
                )
            for r in src.execute(
                "SELECT company,period,metric,basis,value,unit,page FROM facts"
            ):
                if (
                    r["company"] not in COMPANIES
                    or r["metric"] not in METRICS
                    or r["unit"] != METRICS[r["metric"]]
                ):
                    raise ValueError("Unexpected fact")
                dst.execute("INSERT INTO facts VALUES (?,?,?,?,?,?,?)", tuple(r))
            dst.commit()
            if (
                any(PRIVATE.search(line) for line in dst.iterdump())
                or dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            ):
                raise ValueError("Snapshot failed public-data or integrity check")
            print(
                dst.execute(
                    "SELECT company,count(distinct call_quarter),count(*),sum(reviewed) FROM claims GROUP BY company"
                ).fetchall()
            )
        if not destination.exists() or temp.read_bytes() != destination.read_bytes():
            os.replace(temp, destination)
        print(destination, hashlib.sha256(destination.read_bytes()).hexdigest())
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    export()
