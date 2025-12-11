import argparse
import datetime as dt
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import requests

from app.db import DB_PATH, ensure_db, get_connection

API_URL = "https://api.fda.gov/food/enforcement.json"


def normalize_lot_code(value: str) -> str:
    return value.strip().upper()


def extract_best_by_dates(text: str) -> List[str]:
    """Find date-like strings and normalize to YYYY-MM-DD when possible."""
    candidates: List[str] = []
    patterns = [
        r"(\d{4})[-/](\d{2})[-/](\d{2})",  # YYYY-MM-DD or YYYY/MM/DD
        r"(\d{2})[-/](\d{2})[-/](\d{4})",  # MM-DD-YYYY or MM/DD/YYYY
        r"(\d{8})",  # YYYYMMDD
    ]
    for pat in patterns:
        for match in re.findall(pat, text):
            if isinstance(match, tuple):
                if len(match[0]) == 4:  # YYYY, MM, DD
                    y, m, d = match
                elif len(match[2]) == 4:  # MM, DD, YYYY
                    m, d, y = match
                else:
                    continue
            else:
                raw = match
                y, m, d = raw[:4], raw[4:6], raw[6:]
            try:
                iso = dt.date(int(y), int(m), int(d)).isoformat()
                candidates.append(iso)
            except ValueError:
                continue
    # dedupe preserve order
    seen = set()
    output: List[str] = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            output.append(c)
    return output


def extract_upcs(texts: List[str]) -> List[str]:
    """Pull plausible UPC-like digit strings from free text."""
    upc_re = re.compile(r"\b(\d{8,14})\b")
    found = []
    for text in texts:
        if not text:
            continue
        found.extend(upc_re.findall(text))
    # Deduplicate while preserving order
    seen = set()
    upcs: List[str] = []
    for code in found:
        if code not in seen:
            seen.add(code)
            upcs.append(code)
    return upcs


def parse_date(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    try:
        return dt.datetime.strptime(raw, "%Y%m%d").date().isoformat()
    except ValueError:
        return None


def normalize_record(entry: Dict[str, Any]) -> Dict[str, Any]:
    recall_id = entry.get("recall_number") or entry.get("event_id")
    product = entry.get("product_description") or "Food product"
    reason = entry.get("reason_for_recall")
    distribution = entry.get("distribution_pattern")
    url = f'https://api.fda.gov/food/enforcement.json?search=recall_number:"{recall_id}"'

    code_info = entry.get("code_info", "") or ""
    lot_codes = [normalize_lot_code(c) for c in re.split(r"[;,/]", code_info) if c.strip()]
    best_by_dates: List[str] = extract_best_by_dates(code_info)

    upcs = extract_upcs(
        [
            entry.get("product_description", ""),
            entry.get("code_info", ""),
            entry.get("more_code_info", ""),
        ]
    )

    evidence: List[Dict[str, Any]] = []
    if reason:
        evidence.append(
            {
                "label": "Reason",
                "text": reason,
                "citation_url": url,
                "location": "reason_for_recall",
            }
        )
    if distribution:
        evidence.append(
            {
                "label": "Distribution",
                "text": distribution,
                "citation_url": url,
                "location": "distribution_pattern",
            }
        )

    return {
        "recall_id": str(recall_id),
        "source": "FDA",
        "title": product,
        "recall_date": parse_date(entry.get("report_date")),
        "brand": entry.get("recalling_firm"),
        "product": product,
        "upcs": upcs,
        "hazard": entry.get("classification"),
        "reason": reason,
        "actions": None,
        "distribution": distribution,
        "url": url,
        "evidence": evidence,
        "lot_codes": lot_codes,
        "best_by_dates": best_by_dates,
    }


def parse_next_link(link_header: Optional[str]) -> Optional[int]:
    """Extract the next skip value from RFC5988 Link header if present."""
    if not link_header:
        return None
    # Example: <https://api.fda.gov/food/enforcement.json?search=...&limit=5&skip=5>; rel="next"
    for part in link_header.split(","):
        if 'rel="next"' in part:
            start = part.find("<")
            end = part.find(">")
            if start == -1 or end == -1:
                continue
            url = part[start + 1 : end]
            parsed = urlparse(url)
            qs = parse_qs(parsed.query)
            if "skip" in qs:
                try:
                    return int(qs["skip"][0])
                except (ValueError, IndexError):
                    return None
    return None


def fetch_recalls(
    search_query: str,
    max_records: int = 1000,
    page_limit: int = 100,
    max_retries: int = 3,
    sort: Optional[str] = None,
    api_key: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Pull recall records from openFDA using a search query and pagination."""
    records: List[Dict[str, Any]] = []
    skip = 0
    while True:
        params = {
            "search": search_query,
            "limit": page_limit,
            "skip": skip,
        }
        if sort:
            params["sort"] = sort
        if api_key:
            params["api_key"] = api_key
        last_error: Optional[Exception] = None
        for attempt in range(max_retries):
            try:
                resp = requests.get(API_URL, params=params, timeout=30)
                if resp.status_code == 404:
                    batch = []
                    break
                resp.raise_for_status()
                data = resp.json()
                batch = data.get("results", [])
                # Look for next skip hint from Link header to avoid deep skip errors
                next_skip = parse_next_link(resp.headers.get("link"))
                if next_skip is not None:
                    skip = next_skip
                else:
                    skip += len(batch)
                break
            except requests.HTTPError as exc:
                resp = exc.response
                detail = ""
                if resp is not None:
                    detail = f" (status={resp.status_code}, body={resp.text[:200]})"
                last_error = Exception(f"HTTPError{detail}")
                if attempt == max_retries - 1:
                    raise last_error
                time.sleep(1.5 * (attempt + 1))
            except Exception as exc:
                last_error = exc
                if attempt == max_retries - 1:
                    raise
                time.sleep(1.5 * (attempt + 1))
        else:
            if last_error:
                raise last_error
            batch = []

        if not batch:
            break
        records.extend(batch)
        if len(records) >= max_records or len(batch) < page_limit:
            break
        time.sleep(0.25)
    return records[:max_records]


def window_ranges(start: dt.date, end: dt.date, chunk_days: int) -> List[Tuple[str, str]]:
    ranges: List[Tuple[str, str]] = []
    cursor = start
    while cursor <= end:
        window_end = min(cursor + dt.timedelta(days=chunk_days - 1), end)
        ranges.append((cursor.strftime("%Y%m%d"), window_end.strftime("%Y%m%d")))
        cursor = window_end + dt.timedelta(days=1)
    return ranges


def upsert_recall(conn, recall: Dict[str, Any]) -> Tuple[bool, str]:
    """Insert or replace a recall. Returns (is_insert, recall_id)."""
    now = dt.datetime.now(dt.timezone.utc)
    recall_id = recall["recall_id"]
    raw_json = json.dumps(recall)

    existing = conn.execute(
        "SELECT 1 FROM recalls_raw WHERE recall_id = ?", [recall_id]
    ).fetchone()

    conn.execute("DELETE FROM recalls_raw WHERE recall_id = ?", [recall_id])
    conn.execute(
        """
        INSERT INTO recalls_raw
        (recall_id, source, retrieved_at, raw_json)
        VALUES (?, ?, ?, ?)
        """,
        [recall_id, recall.get("source"), now, raw_json],
    )

    conn.execute("DELETE FROM recalls_normalized WHERE recall_id = ?", [recall_id])
    conn.execute(
        """
        INSERT INTO recalls_normalized (
            recall_id, source, title, recall_date, brand, product, upcs, hazard,
            reason, actions, distribution, url, evidence, lot_codes, best_by_dates, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            recall_id,
            recall.get("source"),
            recall.get("title"),
            recall.get("recall_date"),
            recall.get("brand"),
            recall.get("product"),
            recall.get("upcs"),
            recall.get("hazard"),
            recall.get("reason"),
            recall.get("actions"),
            recall.get("distribution"),
            recall.get("url"),
            json.dumps(recall.get("evidence", [])),
            recall.get("lot_codes", []),
            recall.get("best_by_dates", []),
            now,
        ],
    )
    return (existing is None, recall_id)


def record_run(
    conn,
    run_id: str,
    source: str,
    inserted: int,
    updated: int,
    status: str,
    message: str,
    started_at: dt.datetime,
) -> None:
    now_utc = dt.datetime.now(dt.timezone.utc)
    conn.execute(
        """
        INSERT INTO ingestion_runs (
            run_id, source, started_at, completed_at, status,
            inserted_count, updated_count, message
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            run_id,
            source,
            started_at,
            now_utc,
            status,
            inserted,
            updated,
            message,
        ],
    )


def ingest(
    days: int = 90,
    max_records: int = 1000,
    db_path=DB_PATH,
    page_limit: int = 100,
    chunk_days: int = 30,
    query: Optional[str] = None,
    fail_on_empty: bool = False,
    api_key: Optional[str] = None,
    sort: Optional[str] = None,
) -> None:
    db_path = Path(db_path)
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    start_str = start.strftime("%Y%m%d")
    end_str = end.strftime("%Y%m%d")
    ranges = window_ranges(start, end, chunk_days)

    raw_records: List[Dict[str, Any]] = []
    failed_windows: List[str] = []
    search_query = query or f"report_date:[{start_str}+TO+{end_str}]"

    if query:
        try:
            raw_records = fetch_recalls(
                search_query,
                max_records=max_records,
                page_limit=page_limit,
                sort=sort,
                api_key=api_key,
            )
        except Exception as exc:
            failed_windows.append(f"custom-query: {exc}")
            print(f"[openfda] failed custom query: {exc}")
    else:
        for window_start, window_end in ranges:
            window_query = f"report_date:[{window_start}+TO+{window_end}]"
            try:
                batch = fetch_recalls(
                    window_query,
                    max_records=max_records - len(raw_records),
                    page_limit=page_limit,
                    sort=sort or "report_date:desc",
                    api_key=api_key,
                )
                raw_records.extend(batch)
                if len(raw_records) >= max_records:
                    break
            except Exception as exc:
                msg = f"{window_start} to {window_end}: {exc}"
                print(f"Warning: failed to fetch window {msg}")
                failed_windows.append(msg)
    normalized = [normalize_record(r) for r in raw_records if r.get("recall_number")]

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(db_path)
    ensure_db(conn)
    run_id = f"fda-{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}"
    inserted = 0
    updated = 0
    started_at = dt.datetime.now(dt.timezone.utc)
    status = "success"
    message = (
        f"Fetched {len(normalized)} FDA recall records ({start_str} to {end_str})"
        if not query
        else f"Fetched {len(normalized)} FDA recall records (custom query)"
    )
    if failed_windows:
        message += f"; failed windows: {len(failed_windows)}"
    if fail_on_empty and len(normalized) == 0:
        status = "failed"
        message = (
            message
            + "; no records ingested and fail_on_empty is enabled"
        )
    try:
        for rec in normalized:
            is_insert, _ = upsert_recall(conn, rec)
            if is_insert:
                inserted += 1
            else:
                updated += 1
        record_run(
            conn=conn,
            run_id=run_id,
            source="fda",
            inserted=inserted,
            updated=updated,
            status=status,
            message=message,
            started_at=started_at,
        )
    finally:
        conn.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ingest FDA recall data from the public openFDA API."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=90,
        help="Number of days back from today to fetch (default: 90).",
    )
    parser.add_argument(
        "--max-records",
        type=int,
        default=1000,
        help="Maximum records to ingest (default: 1000).",
    )
    parser.add_argument(
        "--page-limit",
        type=int,
        default=100,
        help="Page size for API requests (default: 100). Lower if you hit server errors.",
    )
    parser.add_argument(
        "--chunk-days",
        type=int,
        default=30,
        help="Split the date range into N-day chunks to reduce API load (default: 30).",
    )
    parser.add_argument(
        "--query",
        type=str,
        default=None,
        help='Custom openFDA search query (overrides date window). Example: report_date:[20251210+TO+20251210]',
    )
    parser.add_argument(
        "--fail-on-empty",
        action="store_true",
        help="Treat zero ingested records as a failed run.",
    )
    parser.add_argument(
        "--api-key",
        type=str,
        default=None,
        help="openFDA API key (or set OPENFDA_API_KEY env var).",
    )
    parser.add_argument(
        "--sort",
        type=str,
        default=None,
        help='Optional sort, e.g. "report_date:desc". If omitted, no sort is sent for custom queries.',
    )
    parser.add_argument(
        "--db-file",
        type=str,
        default=str(DB_PATH),
        help="Path to DuckDB file.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    api_key = args.api_key or os.environ.get("OPENFDA_API_KEY")
    ingest(
        days=args.days,
        max_records=args.max_records,
        db_path=args.db_file,
        page_limit=args.page_limit,
        chunk_days=args.chunk_days,
        query=args.query,
        fail_on_empty=args.fail_on_empty,
        api_key=api_key,
        sort=args.sort,
    )
    if args.query:
        print(
            f"Loaded FDA recalls for query '{args.query}' (max {args.max_records}) into {args.db_file}"
        )
    else:
        print(
            f"Loaded FDA recalls for last {args.days} days (max {args.max_records}) into {args.db_file}"
        )


if __name__ == "__main__":
    main()
