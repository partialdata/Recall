import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "recalls.duckdb"


@dataclass
class Recall:
    recall_id: str
    source: str
    title: str
    recall_date: Optional[str]
    brand: Optional[str]
    product: Optional[str]
    upcs: List[str]
    hazard: Optional[str]
    reason: Optional[str]
    actions: Optional[str]
    distribution: Optional[str]
    url: Optional[str]
    evidence: List[Dict[str, Any]]
    lot_codes: List[str]
    best_by_dates: List[str]


def get_connection(db_path: Path = DB_PATH) -> duckdb.DuckDBPyConnection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(db_path.as_posix())
    return conn


def ensure_db(conn: duckdb.DuckDBPyConnection) -> None:
    """Create tables and ensure newer columns exist (lot/best_by)."""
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
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS recall_chunks (
            recall_id VARCHAR,
            chunk_id INTEGER,
            text VARCHAR,
            embedding FLOAT[],
            PRIMARY KEY (recall_id, chunk_id)
        );
        """
    )


def _ensure_column(conn: duckdb.DuckDBPyConnection, table: str, col: str, col_type: str) -> None:
    info = conn.execute(f"PRAGMA table_info('{table}')").fetchall()
    names = {row[1] for row in info}
    if col not in names:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type};")


def row_to_recall(row: Sequence[Any]) -> Recall:
    evidence_raw = row[12] if len(row) > 12 else "[]"
    try:
        evidence = json.loads(evidence_raw) if evidence_raw else []
    except json.JSONDecodeError:
        evidence = []
    upc_list = row[6] or []
    lot_codes = row[13] if len(row) > 13 else []
    best_by_dates = row[14] if len(row) > 14 else []
    # DuckDB returns lists as Python lists
    return Recall(
        recall_id=row[0],
        source=row[1],
        title=row[2],
        recall_date=row[3].isoformat() if row[3] else None,
        brand=row[4],
        product=row[5],
        upcs=upc_list,
        hazard=row[7],
        reason=row[8],
        actions=row[9],
        distribution=row[10],
        url=row[11],
        evidence=evidence,
        lot_codes=lot_codes or [],
        best_by_dates=best_by_dates or [],
    )


def fetch_all_recalls(conn: duckdb.DuckDBPyConnection) -> List[Recall]:
    rows = conn.execute(
        """
        SELECT recall_id, source, title, recall_date, brand, product, upcs,
               hazard, reason, actions, distribution, url, evidence, lot_codes, best_by_dates
        FROM recalls_normalized
        """
    ).fetchall()
    return [row_to_recall(row) for row in rows]


def find_by_upc(
    conn: duckdb.DuckDBPyConnection, normalized_upc: str
) -> List[Recall]:
    rows = conn.execute(
        """
        SELECT recall_id, source, title, recall_date, brand, product, upcs,
               hazard, reason, actions, distribution, url, evidence, lot_codes, best_by_dates
        FROM recalls_normalized
        WHERE list_contains(upcs, ?)
        """,
        [normalized_upc],
    ).fetchall()
    return [row_to_recall(row) for row in rows]


def search_recalls(
    conn: duckdb.DuckDBPyConnection, query: str
) -> List[Tuple[Recall, float]]:
    """Simple case-insensitive search by brand/product/reason."""
    like_query = f"%{query.lower()}%"
    rows = conn.execute(
        """
        SELECT recall_id, source, title, recall_date, brand, product, upcs,
               hazard, reason, actions, distribution, url, evidence, lot_codes, best_by_dates
        FROM recalls_normalized
        WHERE lower(coalesce(brand, '')) LIKE ?
           OR lower(coalesce(product, '')) LIKE ?
           OR lower(coalesce(reason, '')) LIKE ?
        """,
        [like_query, like_query, like_query],
    ).fetchall()
    recalls = [row_to_recall(row) for row in rows]
    scores: List[Tuple[Recall, float]] = []
    q = query.lower()
    for recall in recalls:
        haystack = " ".join(
            filter(
                None,
                [
                    (recall.brand or "").lower(),
                    (recall.product or "").lower(),
                    (recall.reason or "").lower(),
                ],
            )
        )
        # Ratio based score to prioritize tighter matches
        overlap = len(set(q.split()) & set(haystack.split()))
        score = overlap / max(1, len(q.split()))
        scores.append((recall, score))
    scores.sort(key=lambda x: x[1], reverse=True)
    return scores


def get_run_history(conn: duckdb.DuckDBPyConnection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT run_id, source, started_at, completed_at, status,
               inserted_count, updated_count, message
        FROM ingestion_runs
        ORDER BY started_at DESC
        """
    ).fetchall()
    history: List[Dict[str, Any]] = []
    for row in rows:
        history.append(
            {
                "run_id": row[0],
                "source": row[1],
                "started_at": row[2].isoformat() if row[2] else None,
                "completed_at": row[3].isoformat() if row[3] else None,
                "status": row[4],
                "inserted_count": row[5],
                "updated_count": row[6],
                "message": row[7],
            }
        )
    return history
