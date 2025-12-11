import time
from difflib import SequenceMatcher
from typing import List, Literal, Optional
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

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
from app.qa_service import retrieve_chunks
from app.rate_limit import SlidingWindowRateLimiter

app = FastAPI(
    title="Food Recall Lookup",
    version="0.1.0",
    description="Local-first UPC recall lookup with citations",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
    evidence: List[Evidence] = Field(default_factory=list)
    lot_codes: List[str] = Field(default_factory=list)
    best_by_dates: List[str] = Field(default_factory=list)
    match_type: Literal["exact", "fuzzy"]
    score: float
    matched_fields: List[str] = Field(default_factory=list)
    explanation: Optional[str] = None


class LookupRequest(BaseModel):
    upc: Optional[str] = Field(None, description="UPC digits, spaces and hyphens allowed")
    product_hint: Optional[str] = Field(
        None, description="Optional brand/product keywords to improve fallback search"
    )
    lot_code: Optional[str] = Field(
        None, description="Optional lot/batch code to filter affected units"
    )
    best_by_date: Optional[str] = Field(
        None, description="Optional best-by/expiration date to filter affected units"
    )

    @field_validator("lot_code")
    def normalize_lot(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        normalized = v.strip().upper()
        return normalized or None

    @field_validator("best_by_date")
    def normalize_best_by(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        candidate = v.strip()
        if not candidate:
            return None
        # Accept ISO-like formats; raise on invalid to avoid noisy filters
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError as exc:
            raise ValueError("best_by_date must be ISO-like, e.g., 2025-01-15") from exc
        return parsed.date().isoformat()


class LookupResponse(BaseModel):
    status: Literal["recalled", "not_found", "possible_match"]
    matches: List[RecallMatch]
    message: str


class SearchResponse(BaseModel):
    results: List[RecallMatch]


class QARequest(BaseModel):
    question: str
    upc: Optional[str] = None
    product_hint: Optional[str] = None
    lot_code: Optional[str] = None
    best_by_date: Optional[str] = None


class QAChunk(BaseModel):
    text: str
    score: float


class QAResponse(BaseModel):
    recall_id: str
    recall_title: Optional[str]
    chunks: List[QAChunk]


def normalize_upc(raw: str) -> str:
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        raise ValueError("UPC must contain digits")
    if len(digits) < 8 or len(digits) > 14:
        raise ValueError("UPC must be between 8 and 14 digits after normalization")
    return digits


def normalize_lot_code(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip().upper()
    return cleaned or None


def match_best_by(candidate: Optional[str], known: List[str]) -> bool:
    if not candidate or not known:
        return False
    return candidate in known


def build_explanation(
    recall: Recall,
    match_type: Literal["exact", "fuzzy"],
    score: float,
    lot_code: Optional[str] = None,
    best_by: Optional[str] = None,
) -> tuple[List[str], str]:
    matched: List[str] = []
    if match_type == "exact":
        matched.append("upc")
    if lot_code:
        if recall.lot_codes and lot_code in [lc.upper() for lc in recall.lot_codes]:
            matched.append("lot_code")
        else:
            matched.append("lot_code (not listed)")
    if best_by:
        if match_best_by(best_by, recall.best_by_dates):
            matched.append("best_by")
        else:
            matched.append("best_by (not listed)")
    explanation = f"Matched via {', '.join(matched) if matched else match_type} (score={round(score,3)})"
    return matched, explanation


def to_match(
    recall: Recall,
    match_type: Literal["exact", "fuzzy"],
    score: float,
    lot_code: Optional[str] = None,
    best_by: Optional[str] = None,
) -> RecallMatch:
    matched_fields, explanation = build_explanation(
        recall, match_type, score, lot_code, best_by
    )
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
        lot_codes=recall.lot_codes,
        best_by_dates=recall.best_by_dates,
        match_type=match_type,
        score=round(score, 3),
        matched_fields=matched_fields,
        explanation=explanation,
    )


def fuzzy_candidates(
    all_recalls: List[Recall],
    query: str,
    limit: int = 3,
    lot_code: Optional[str] = None,
    best_by: Optional[str] = None,
) -> List[RecallMatch]:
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
        scores.append(
            to_match(
                recall,
                match_type="fuzzy",
                score=ratio,
                lot_code=lot_code,
                best_by=best_by,
            )
        )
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
    if not any([request.upc, request.product_hint, request.lot_code, request.best_by_date]):
        raise HTTPException(
            status_code=400,
            detail="Provide at least one of: upc, product_hint, lot_code, best_by_date",
        )

    normalized_upc: Optional[str] = None
    if request.upc:
        try:
            normalized_upc = normalize_upc(request.upc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    lot_filter = normalize_lot_code(request.lot_code)
    best_by_filter = request.best_by_date

    matches = find_by_upc(conn, normalized_upc) if normalized_upc else []
    if matches:
        filtered: List[Recall] = []
        for rec in matches:
            if lot_filter and rec.lot_codes:
                normalized_lots = [normalize_lot_code(lc) for lc in rec.lot_codes]
                if lot_filter not in normalized_lots:
                    continue
            if best_by_filter and rec.best_by_dates:
                if best_by_filter not in rec.best_by_dates:
                    continue
            filtered.append(rec)
        final_matches = filtered if filtered else matches
        return LookupResponse(
            status="recalled",
            matches=[
                to_match(
                    m,
                    match_type="exact",
                    score=1.0,
                    lot_code=lot_filter,
                    best_by=best_by_filter,
                )
                for m in final_matches
            ],
            message="Exact UPC match found."
            + (
                " Filtered by lot/best-by."
                if lot_filter or best_by_filter
                else ""
            ),
        )

    # Fallback: use product hint or all recalls to offer best-effort matches
    recalls = fetch_all_recalls(conn)
    hint = request.product_hint or lot_filter or best_by_filter or (normalized_upc or "")
    if not hint:
        raise HTTPException(status_code=400, detail="No query terms provided")
    candidates = fuzzy_candidates(
        recalls,
        hint,
        lot_code=lot_filter,
        best_by=best_by_filter,
    )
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
    matches = [
        to_match(item[0], match_type="fuzzy", score=item[1]) for item in scored[:limit]
    ]
    return SearchResponse(results=matches)


@app.get("/admin/runs")
async def admin_runs(conn=Depends(db_dependency)):
    return {"runs": get_run_history(conn)}


@app.post("/qa", response_model=List[QAResponse])
async def qa(request: QARequest, conn=Depends(db_dependency)):
    # Reuse lookup logic to find candidate recalls
    lookup_payload = LookupRequest(
        upc=request.upc,
        product_hint=request.product_hint,
        lot_code=request.lot_code,
        best_by_date=request.best_by_date,
    )
    lookup_result = await lookup(lookup_payload, conn)
    if not lookup_result.matches:
        raise HTTPException(status_code=404, detail="No recalls found for the query")

    embedder = None  # uses default local embedder; swap with OpenAI later
    responses: List[QAResponse] = []
    for match in lookup_result.matches:
        recall = next(
            r for r in fetch_all_recalls(conn) if r.recall_id == match.recall_id
        )
        chunks = retrieve_chunks(
            recall=recall,
            question=request.question,
            lot_code=request.lot_code,
            best_by=request.best_by_date,
            embedder=embedder,
            top_k=3,
        )
        responses.append(
            QAResponse(
                recall_id=recall.recall_id,
                recall_title=recall.title,
                chunks=[QAChunk(**c) for c in chunks],
            )
        )
    return responses
