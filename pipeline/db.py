# pipeline/db.py
from __future__ import annotations

import duckdb
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pipeline_runs (
  run_id TEXT PRIMARY KEY,
  started_at TIMESTAMP,
  finished_at TIMESTAMP,
  status TEXT,              -- 'running' | 'success' | 'fail'
  source TEXT,
  error TEXT,
  fetched_count INTEGER,
  inserted_raw_count INTEGER,
  upserted_recalls_count INTEGER
);

CREATE TABLE IF NOT EXISTS raw_payloads (
  source TEXT NOT NULL,
  source_record_id TEXT NOT NULL,
  fetched_at TIMESTAMP NOT NULL,
  payload_json JSON NOT NULL,
  PRIMARY KEY (source, source_record_id)
);

CREATE TABLE IF NOT EXISTS recalls (
  source TEXT NOT NULL,
  source_record_id TEXT NOT NULL,
  title TEXT,
  recall_date DATE,
  url TEXT,
  description TEXT,
  classification TEXT,
  status TEXT,
  company TEXT,
  product TEXT,
  updated_at TIMESTAMP NOT NULL,
  PRIMARY KEY (source, source_record_id)
);

-- Project 2: UPC exact-match lookup table
CREATE TABLE IF NOT EXISTS recall_upcs (
  upc TEXT NOT NULL,                 -- store as 12-digit string
  source TEXT NOT NULL,
  source_record_id TEXT NOT NULL,
  added_at TIMESTAMP NOT NULL,
  PRIMARY KEY (upc, source, source_record_id)
);
"""

def connect(db_path: str | Path) -> duckdb.DuckDBPyConnection:
    db_path = str(db_path)
    con = duckdb.connect(db_path)
    con.execute("PRAGMA threads=4;")
    con.execute(SCHEMA_SQL)
    return con
