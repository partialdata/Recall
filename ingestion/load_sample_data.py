import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "recalls.duckdb"
SAMPLE_DATA_PATH = ROOT / "data" / "sample_recalls.json"


def ensure_db(conn: duckdb.DuckDBPyConnection) -> None:
    """Create tables if they do not exist."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS recalls_raw (
            recall_id VARCHAR PRIMARY KEY,
            source VARCHAR,
            retrieved_at TIMESTAMP,
            raw_json JSON
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS recalls_normalized (
            recall_id VARCHAR PRIMARY KEY,
            source VARCHAR,
            title VARCHAR,
            recall_date DATE,
            brand VARCHAR,
            product VARCHAR,
            upcs VARCHAR[],
            hazard VARCHAR,
            reason VARCHAR,
            actions VARCHAR,
            distribution VARCHAR,
            url VARCHAR,
            evidence JSON,
            lot_codes VARCHAR[],
            best_by_dates VARCHAR[],
            updated_at TIMESTAMP
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ingestion_runs (
            run_id VARCHAR PRIMARY KEY,
            source VARCHAR,
            started_at TIMESTAMP,
            completed_at TIMESTAMP,
            status VARCHAR,
            inserted_count INTEGER,
            updated_count INTEGER,
            message VARCHAR
        );
        """
    )
    _ensure_column(conn, "recalls_normalized", "lot_codes", "VARCHAR[]")
    _ensure_column(conn, "recalls_normalized", "best_by_dates", "VARCHAR[]")


def _ensure_column(conn: duckdb.DuckDBPyConnection, table: str, col: str, col_type: str) -> None:
    info = conn.execute(f"PRAGMA table_info('{table}')").fetchall()
    names = {row[1] for row in info}
    if col not in names:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type};")


def load_dataset(data_path: Path) -> List[Dict[str, Any]]:
    if not data_path.exists():
        raise FileNotFoundError(f"Sample data not found at {data_path}")
    return json.loads(data_path.read_text())


def upsert_recall(
    conn: duckdb.DuckDBPyConnection, recall: Dict[str, Any]
) -> Tuple[bool, str]:
    """Insert or replace a recall. Returns (is_insert, recall_id)."""
    recall_id = recall["recall_id"]
    now = dt.datetime.now(dt.timezone.utc)
    raw_json = json.dumps(recall)

    # Track whether record existed
    existing = conn.execute(
        "SELECT 1 FROM recalls_raw WHERE recall_id = ?", [recall_id]
    ).fetchone()

    # Remove old rows to simulate an UPSERT for DuckDB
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
    conn: duckdb.DuckDBPyConnection,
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


def ingest(data_path: Path = SAMPLE_DATA_PATH, db_path: Path = DB_PATH) -> None:
    data = load_dataset(data_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(db_path.as_posix())
    ensure_db(conn)

    run_id = f"local-sample-{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}"
    inserted = 0
    updated = 0
    started_at = dt.datetime.now(dt.timezone.utc)
    try:
        for recall in data:
            is_insert, _ = upsert_recall(conn, recall)
            if is_insert:
                inserted += 1
            else:
                updated += 1
        record_run(
            conn=conn,
            run_id=run_id,
            source="sample",
            inserted=inserted,
            updated=updated,
            status="success",
            message="Loaded sample recall dataset",
            started_at=started_at,
        )
    finally:
        conn.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Load sample recall data into DuckDB for local testing."
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        default=SAMPLE_DATA_PATH,
        help="Path to a JSON file containing recall records.",
    )
    parser.add_argument(
        "--db-file",
        type=Path,
        default=DB_PATH,
        help="Path to the DuckDB file to populate.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ingest(args.data_file, args.db_file)
    print(f"Loaded data from {args.data_file} into {args.db_file}")


if __name__ == "__main__":
    main()
