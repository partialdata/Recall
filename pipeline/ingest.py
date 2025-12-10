# pipeline/ingest.py
from __future__ import annotations

import argparse
import json
import uuid
from datetime import datetime, timezone

from pipeline.db import connect
from pipeline.sources.openfda_food import (
    SOURCE_NAME,
    fetch_food_enforcement_records,
    normalize_record,
)

def utcnow():
    return datetime.now(timezone.utc)

def main():
    p = argparse.ArgumentParser(description="Recall pipeline ingestion")
    p.add_argument("--db", default="recalls.duckdb", help="Path to DuckDB file")
    p.add_argument("--limit", type=int, default=2000, help="Total records to fetch")
    p.add_argument("--page-size", type=int, default=1000, help="API page size (<=1000)")
    p.add_argument("--skip", type=int, default=0, help="Start paging at this skip offset")
    p.add_argument("--api-key", default=None, help="openFDA API key (optional)")
    args = p.parse_args()

    run_id = str(uuid.uuid4())
    started = utcnow()

    con = connect(args.db)
    con.execute(
        """
        INSERT INTO pipeline_runs (run_id, started_at, status, source, fetched_count, inserted_raw_count, upserted_recalls_count)
        VALUES (?, ?, 'running', ?, 0, 0, 0)
        """,
        [run_id, started, SOURCE_NAME],
    )

    fetched_count = 0
    inserted_raw = 0
    upserted = 0

    try:
        records = list(
            fetch_food_enforcement_records(
                limit_total=args.limit,
                page_size=args.page_size,
                skip_start=args.skip,
                api_key=args.api_key,
            )
        )
        fetched_count = len(records)

        fetched_at = utcnow()

        # Insert raw payloads (idempotent via PK)
        for r in records:
            source_record_id = r.get("recall_number") or r.get("event_id") or r.get("id") or str(hash(str(r)))
            con.execute(
                """
                INSERT OR IGNORE INTO raw_payloads (source, source_record_id, fetched_at, payload_json)
                VALUES (?, ?, ?, ?::JSON)
                """,
                [SOURCE_NAME, source_record_id, fetched_at, json.dumps(r)],
            )
            inserted_raw += con.rowcount if con.rowcount is not None else 0

        # Upsert normalized recalls
        for r in records:
            n = normalize_record(r)
            con.execute(
                """
                INSERT INTO recalls (source, source_record_id, title, recall_date, url, description, classification, status, company, product, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (source, source_record_id) DO UPDATE SET
                  title=excluded.title,
                  recall_date=excluded.recall_date,
                  url=excluded.url,
                  description=excluded.description,
                  classification=excluded.classification,
                  status=excluded.status,
                  company=excluded.company,
                  product=excluded.product,
                  updated_at=excluded.updated_at
                """,
                [
                    SOURCE_NAME,
                    n["source_record_id"],
                    n["title"],
                    n["recall_date"],
                    n["url"],
                    n["description"],
                    n["classification"],
                    n["status"],
                    n["company"],
                    n["product"],
                    utcnow(),
                ],
            )
            upserted += 1

        finished = utcnow()
        con.execute(
            """
            UPDATE pipeline_runs
               SET finished_at=?,
                   status='success',
                   fetched_count=?,
                   inserted_raw_count=?,
                   upserted_recalls_count=?
             WHERE run_id=?
            """,
            [finished, fetched_count, inserted_raw, upserted, run_id],
        )

        # Print “screenshotable” run summary
        row = con.execute(
            """
            SELECT run_id, started_at, finished_at, status, source,
                   fetched_count, inserted_raw_count, upserted_recalls_count
              FROM pipeline_runs
             WHERE run_id=?
            """,
            [run_id],
        ).fetchone()

        print("\n=== Pipeline Run Summary ===")
        print(f"run_id: {row[0]}")
        print(f"started_at: {row[1]}")
        print(f"finished_at: {row[2]}")
        print(f"status: {row[3]}")
        print(f"source: {row[4]}")
        print(f"fetched_count: {row[5]}")
        print(f"inserted_raw_count: {row[6]}")
        print(f"upserted_recalls_count: {row[7]}")
        print("============================\n")

    except Exception as e:
        finished = utcnow()
        con.execute(
            """
            UPDATE pipeline_runs
               SET finished_at=?,
                   status='fail',
                   error=?
             WHERE run_id=?
            """,
            [finished, repr(e), run_id],
        )
        raise

if __name__ == "__main__":
    main()
