# pipeline/sources/openfda_food.py
from __future__ import annotations

import requests
from datetime import datetime
from typing import Iterable, Dict, Any, Optional

SOURCE_NAME = "openfda_food_enforcement"
BASE_URL = "https://api.fda.gov/food/enforcement.json"

def _parse_yyyymmdd(s: Optional[str]):
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y%m%d").date()
    except ValueError:
        return None

def fetch_food_enforcement_records(
    *,
    limit_total: int = 5000,
    page_size: int = 1000,
    skip_start: int = 0,
    api_key: Optional[str] = None,
) -> Iterable[Dict[str, Any]]:
    """
    Fetch records from FDA openFDA food enforcement endpoint.
    Uses skip/limit paging.
    """
    session = requests.Session()
    headers = {"User-Agent": "recall-pipeline/0.1 (github.com/yourname)"}
    fetched = 0
    skip = skip_start

    while fetched < limit_total:
        page_limit = min(page_size, limit_total - fetched)

        params = {"limit": page_limit, "skip": skip}
        if api_key:
            params["api_key"] = api_key

        resp = session.get(BASE_URL, params=params, headers=headers, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        results = data.get("results", [])
        if not results:
            break

        for r in results:
            yield r

        fetched += len(results)
        skip += len(results)

def normalize_record(r: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize key fields: title/date/url/description (+ a few nice extras).
    openFDA records contain fields like:
      - recall_number (good stable id)
      - report_date (YYYYMMDD)
      - product_description, reason_for_recall
      - classification, status, recalling_firm
      - (often no canonical URL in these records)
    """
    source_record_id = (
        r.get("recall_number")
        or r.get("event_id")
        or r.get("id")
        or str(hash(str(r)))
    )

    title = r.get("product_description") or r.get("reason_for_recall") or "FDA Food Recall"
    description = r.get("reason_for_recall") or r.get("product_description")
    recall_date = _parse_yyyymmdd(r.get("report_date"))

    # Many enforcement records don't include a public URL; keep it nullable.
    url = r.get("url") or None

    return {
        "source_record_id": source_record_id,
        "title": title,
        "description": description,
        "recall_date": recall_date,
        "url": url,
        "classification": r.get("classification"),
        "status": r.get("status"),
        "company": r.get("recalling_firm"),
        "product": r.get("product_description"),
    }
