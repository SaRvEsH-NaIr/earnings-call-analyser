"""Read-only CallScope API. Run with one worker for the in-process rate limit."""

import math
import os
import sqlite3
import time
from collections import deque
from contextlib import closing
from pathlib import Path
from threading import Lock

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from retrieval.answer import Answer, answer

DB = Path(__file__).parent / "data/app.sqlite"
app = FastAPI(title="CallScope")
origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
if os.getenv("VERCEL_ORIGIN"):
    origins.append(os.environ["VERCEL_ORIGIN"].rstrip("/"))
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    expose_headers=["Retry-After"],
)


class Health(BaseModel):
    status: str


class Company(BaseModel):
    company: str
    quarters: list[str]


class Summary(BaseModel):
    total: int
    Met: int = 0
    Exceeded: int = 0
    Missed: int = 0
    Pending: int = 0
    Cant_verify: int = 0


class Card(BaseModel):
    id: int
    company: str
    call_quarter: str
    metric: str
    comparison: str
    low: float | None
    high: float | None
    period: str | None
    period_type: str | None
    basis: str
    speaker: str
    quote: str
    page: int
    reviewed: bool
    verdict: str
    actual_value: float | None
    actual_period: str | None
    actual_basis: str | None
    fact_page: int | None
    latest_quarter_period: str | None
    latest_quarter_value: float | None
    alt_basis_value: float | None
    alt_basis_verdict: str | None
    unit: str


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    question: str = Field(min_length=1, max_length=600)
    company: str = Field(min_length=1, max_length=60)
    quarter: str = Field(pattern=r"^FY\d\d_Q[1-4]$")


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, params).fetchall()


@app.get("/api/health")
def health() -> Health:
    query("SELECT id FROM claims LIMIT 1")
    return Health(status="ok")


@app.get("/api/companies")
def companies() -> list[Company]:
    groups = {}
    for company, quarter in query(
        "SELECT DISTINCT company,call_quarter FROM claims ORDER BY 1,2"
    ):
        groups.setdefault(company, []).append(quarter)
    return [Company(company=k, quarters=v) for k, v in groups.items()]


@app.get("/api/summary")
def summary(company: str, quarter: str) -> Summary:
    counts = dict(
        query(
            """SELECT verdict,count(*) FROM claims JOIN verdicts USING(id)
        WHERE company=? AND call_quarter=? GROUP BY verdict""",
            (company, quarter),
        )
    )
    return Summary(total=sum(counts.values()), **counts)


@app.get("/api/claims")
def claims(company: str, quarter: str) -> list[Card]:
    records = query(
        """SELECT c.*,v.*, (SELECT unit FROM facts f WHERE f.metric=c.metric LIMIT 1) unit
        FROM claims c JOIN verdicts v USING(id) WHERE company=? AND call_quarter=?
        ORDER BY c.page,c.metric DESC,c.id""",
        (company, quarter),
    )
    return [Card.model_validate(dict(row)) for row in records]


requests: dict[str, deque[float]] = {}
lock = Lock()


def throttle(visitor: str) -> None:
    with lock:
        now = time.monotonic()
        for ip in list(requests):
            times = requests[ip]
            while times and times[0] <= now - 3600:
                times.popleft()
            if not times:
                del requests[ip]
        if visitor not in requests and len(requests) >= 10000:
            raise HTTPException(429, "Chat capacity reached. Try later.")
        history = requests.setdefault(visitor, deque())
        if len(history) >= 10:
            raise HTTPException(
                429,
                "Ten questions per hour. Try again later.",
                headers={"Retry-After": str(math.ceil(history[0] + 3600 - now))},
            )
        history.append(now)


@app.post("/api/chat")
def chat(body: Question, request: Request, response: Response) -> Answer:
    if not query(
        "SELECT 1 FROM claims WHERE company=? AND call_quarter=? LIMIT 1",
        (body.company, body.quarter),
    ):
        raise HTTPException(404, "Unknown call")
    visitor = request.client.host if request.client else "unknown"
    if os.getenv("RENDER") == "true":
        visitor = request.headers.get("x-forwarded-for", visitor).split(",")[-1].strip()
    throttle(visitor)
    response.headers["Cache-Control"] = "no-store"
    try:
        return answer(body.question, body.company, body.quarter)
    except httpx.HTTPStatusError as err:
        if err.response.status_code == 429:
            raise HTTPException(
                429, "The model quota is exhausted. Try later."
            ) from None
        raise HTTPException(503, "The call analyst is unavailable.") from None
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, OSError):
        raise HTTPException(
            503, "The call analyst is unavailable. Please try later."
        ) from None
