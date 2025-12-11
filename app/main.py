import time
from difflib import SequenceMatcher
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.db import (
    DB_PATH,
    Recall,
    ensure_db,
    fetch_all_recalls,
    find_by_upc,
    get_connection,
    get_run_history,
    search_recalls,
)
from app.rate_limit import SlidingWindowRateLimiter

app = FastAPI(
    title="Food Recall Lookup",
    version="0.1.0",
    description="Local-first UPC recall lookup with citations",
)

limiter = SlidingWindowRateLimiter(limit=60, window_seconds=60)


class Evidence(BaseModel):
    label: Optional[str] = None
    text: Optional[str] = None
    citation_url: Optional[str] = Field(None, alias="url")
    location: Optional[str] = None


class RecallMatch(BaseModel):
    recall_id: str
    source: Optional[str] = None
    title: Optional[str] = None
    recall_date: Optional[str] = None
    brand: Optional[str] = None
    product: Optional[str] = None
    hazard: Optional[str] = None
    reason: Optional[str] = None
    actions: Optional[str] = None
    distribution: Optional[str] = None
    url: Optional[str] = None
    evidence: List[Evidence] = []
    match_type: Literal["exact", "fuzzy"]
    score: float


class LookupRequest(BaseModel):
    upc: str = Field(..., description="UPC digits, spaces and hyphens allowed")
    product_hint: Optional[str] = Field(
        None, description="Optional brand/product keywords to improve fallback search"
    )


class LookupResponse(BaseModel):
    status: Literal["recalled", "not_found", "possible_match"]
    matches: List[RecallMatch]
    message: str


class SearchResponse(BaseModel):
    results: List[RecallMatch]


def normalize_upc(raw: str) -> str:
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        raise ValueError("UPC must contain digits")
    if len(digits) < 8 or len(digits) > 14:
        raise ValueError("UPC must be between 8 and 14 digits after normalization")
    return digits


def to_match(recall: Recall, match_type: Literal["exact", "fuzzy"], score: float) -> RecallMatch:
    evidence = [
        Evidence(
            label=item.get("label"),
            text=item.get("text"),
            url=item.get("citation_url"),
            location=item.get("location"),
        )
        for item in recall.evidence
    ]
    return RecallMatch(
        recall_id=recall.recall_id,
        source=recall.source,
        title=recall.title,
        recall_date=recall.recall_date,
        brand=recall.brand,
        product=recall.product,
        hazard=recall.hazard,
        reason=recall.reason,
        actions=recall.actions,
        distribution=recall.distribution,
        url=recall.url,
        evidence=evidence,
        match_type=match_type,
        score=round(score, 3),
    )


def fuzzy_candidates(all_recalls: List[Recall], query: str, limit: int = 3) -> List[RecallMatch]:
    scores: List[RecallMatch] = []
    for recall in all_recalls:
        haystack = " ".join(
            [
                recall.brand or "",
                recall.product or "",
                recall.reason or "",
                recall.hazard or "",
            ]
        )
        ratio = SequenceMatcher(None, query.lower(), haystack.lower()).ratio()
        scores.append(to_match(recall, match_type="fuzzy", score=ratio))
    scores.sort(key=lambda m: m.score, reverse=True)
    return scores[:limit]


def db_dependency():
    conn = get_connection(DB_PATH)
    ensure_db(conn)
    try:
        yield conn
    finally:
        conn.close()


@app.middleware("http")
async def apply_rate_limit(request: Request, call_next):
    client_ip = request.client.host if request.client else "unknown"
    allowed, retry_after = limiter.allow(client_ip)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={
                "detail": "Rate limit exceeded. Please wait before retrying.",
                "retry_after_seconds": retry_after,
            },
        )
    start = time.time()
    response = await call_next(request)
    response.headers["X-Request-Duration-ms"] = str(int((time.time() - start) * 1000))
    return response


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/lookup", response_model=LookupResponse)
async def lookup(request: LookupRequest, conn=Depends(db_dependency)):
    try:
        normalized_upc = normalize_upc(request.upc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    matches = find_by_upc(conn, normalized_upc)
    if matches:
        return LookupResponse(
            status="recalled",
            matches=[to_match(m, match_type="exact", score=1.0) for m in matches],
            message="Exact UPC match found.",
        )

    # Fallback: use product hint or all recalls to offer best-effort matches
    recalls = fetch_all_recalls(conn)
    hint = request.product_hint or normalized_upc
    candidates = fuzzy_candidates(recalls, hint)
    if candidates:
        return LookupResponse(
            status="possible_match",
            matches=candidates,
            message="No explicit UPC match; showing closest recall candidates.",
        )

    return LookupResponse(
        status="not_found",
        matches=[],
        message="No recall found for this UPC. Consider searching by brand or product name.",
    )


@app.get("/recalls/search", response_model=SearchResponse)
async def search(q: str, limit: int = 5, conn=Depends(db_dependency)):
    if not q:
        raise HTTPException(status_code=400, detail="Query cannot be empty")
    scored = search_recalls(conn, q)
    matches = [to_match(item[0], match_type="fuzzy", score=item[1]) for item in scored[:limit]]
    return SearchResponse(results=matches)


@app.get("/admin/runs")
async def admin_runs(conn=Depends(db_dependency)):
    return {"runs": get_run_history(conn)}
