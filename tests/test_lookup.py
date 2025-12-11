import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest
from fastapi.testclient import TestClient

from app import db as db_module
from app import main as app_main
from app.main import LookupRequest, normalize_lot_code, normalize_upc
from ingestion.load_sample_data import SAMPLE_DATA_PATH, ingest


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    """Seed a temporary DuckDB with sample data and point the app at it."""
    db_path = tmp_path / "recalls.duckdb"
    ingest(data_path=SAMPLE_DATA_PATH, db_path=db_path)
    monkeypatch.setattr(app_main, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    return db_path


@pytest.fixture
def client(temp_db):
    return TestClient(app_main.app)


def test_normalize_upc():
    assert normalize_upc(" 0123-4567 8905 ") == "012345678905"
    with pytest.raises(ValueError):
        normalize_upc("abc")
    with pytest.raises(ValueError):
        normalize_upc("123456")  # too short


def test_normalize_lot_code():
    assert normalize_lot_code(" l2406s ") == "L2406S"
    assert normalize_lot_code("") is None
    assert normalize_lot_code(None) is None


def test_best_by_validation():
    req = LookupRequest(upc="012345678905", product_hint=None, lot_code=None, best_by_date="2025-01-15")

    assert req.best_by_date == "2025-01-15"
    with pytest.raises(ValueError):
        LookupRequest(upc="012345678905", product_hint=None, lot_code=None, best_by_date="15/01/2025")



def test_lookup_exact_match_with_lot_and_best_by(client):
    payload = {
        "upc": "012345678905",
        "lot_code": "l2406s",
        "best_by_date": "2025-01-15",
    }
    resp = client.post("/lookup", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "recalled"
    assert data["matches"], "Expected at least one recall match"
    match = data["matches"][0]
    assert "lot_code" in match["matched_fields"]
    assert "best_by" in match["matched_fields"]
    assert match["explanation"]


def test_lookup_lot_mismatch_still_returns_explanation(client):
    payload = {
        "upc": "012345678905",
        "lot_code": "WRONGLOT",
    }
    resp = client.post("/lookup", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "recalled"
    match = data["matches"][0]
    assert any("lot_code" in field for field in match["matched_fields"])
    assert match["explanation"]


def test_lookup_by_product_hint_only(client):
    payload = {
        "product_hint": "peanut butter",
    }
    resp = client.post("/lookup", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] in ("possible_match", "recalled")
    assert data["matches"]
