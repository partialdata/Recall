# Food Recall Lookup (MVP)

Local-first FastAPI service that looks up food recalls by UPC, returns evidence-backed matches, and provides a simple admin view of ingestion runs. Data lives in DuckDB and can be refreshed via a small ingestion script.

## Quickstart
- `python3 -m venv .venv && source .venv/bin/activate`
- `pip install -r requirements.txt`
- Load sample data: `python -m ingestion.load_sample_data`
- Or fetch fresh FDA recalls (last 90 days by default): `python -m ingestion.fda_ingest --days 90`
- Run API: `uvicorn app.main:app --reload --port 8000`
- Open docs: http://localhost:8000/docs
- Frontend (Next.js): see `web/` folder; run `npm install` and `npm run dev`

## Endpoints
- `POST /lookup` — UPC lookup with optional `product_hint` for fuzzy fallback, plus `lot_code` and `best_by_date` filters.
- `GET /recalls/search?q=...` — keyword search across brand/product/reason.
- `GET /admin/runs` — ingestion run history (source, counts, status).
- `GET /health` — liveness check.

### Example Queries
```bash
# Exact UPC hit (returns status=recalled)
curl -X POST http://localhost:8000/lookup -H "Content-Type: application/json" \
  -d '{"upc":"012345678905"}'

# Unknown UPC with fuzzy fallback using brand/product hint
curl -X POST http://localhost:8000/lookup -H "Content-Type: application/json" \
  -d '{"upc":"000000000000", "product_hint":"peanut butter"}'

# UPC with lot/best-by filtering (if present in recall)
curl -X POST http://localhost:8000/lookup -H "Content-Type: application/json" \
  -d '{"upc":"012345678905", "lot_code":"L2406S", "best_by_date":"2025-01-15"}'

# Keyword search
curl "http://localhost:8000/recalls/search?q=berry"
```

### Sample UPCs in the seed data
- Peanut butter (Salmonella): `012345678905`
- Frozen berry mix (Listeria): `009999111177`
- Chicken wrap (foreign matter): `078113000515`

## Data Pipeline (local)
- Seed ingestion: `python -m ingestion.load_sample_data`
- Live ingestion (FDA openFDA API): `python -m ingestion.fda_ingest --days 90 --max-records 1000`
  - If you see 500s from the API, lower the page size: `--page-limit 50` and/or chunk the window: `--chunk-days 14`
  - To target a specific date or filter, pass a custom query (bypasses date window): `--query 'report_date:[20251210+TO+20251210]'`
  - To fail the run if nothing is ingested, add `--fail-on-empty`
  - Provide your openFDA API key via env `OPENFDA_API_KEY` or `--api-key`
  - If you suspect sort is causing issues, omit it (default) or supply `--sort report_date:desc`
- Tables: `recalls_raw`, `recalls_normalized`, `ingestion_runs`
- Each ingestion run logs inserted/updated counts and status.
- To schedule, add a cron entry (example): `0 6 * * * /path/to/venv/bin/python -m ingestion.fda_ingest --days 90`

## Design Notes
- DuckDB keeps everything local by default; no external services required.
- UPC validation enforces 8–14 digits and strips spaces/hyphens.
- Evidence is stored and returned with citations (`citation_url`, `location`).
- Fallback search uses fuzzy scoring over brand/product/reason when UPC is unknown.
- Simple in-memory rate limiter (60 req/min per client) to guard the API.
- Lot/best-by filters are applied on UPC matches when data is present, and responses include matched fields + explanation traces (why a recall matched, including lot/best-by when available).
- The React/Next.js UI (in `web/`) calls the FastAPI backend at `http://127.0.0.1:8000` by default; set `NEXT_PUBLIC_API_BASE` to override.

## Frontend (Next.js + Tailwind)
- Location: `web/`
- Install deps: `cd web && npm install`
- Run dev server: `npm run dev` (defaults to http://localhost:3000)
- Env: set `NEXT_PUBLIC_API_BASE` if your API isn’t on `http://127.0.0.1:8000`
- Stack: Next 16, React 19.2, Tailwind, TypeScript, SWR for mutations.

## Safety & Scope
- Responses are informational only; no medical advice or diagnostics.
- No user accounts or alerting in this MVP.
- Keep OpenAI or other API keys out of the repo; use env vars if you extend the RAG pipeline.

## Future Enhancements
- Extend ingestion to pull real FDA/USDA feeds on a schedule.
- Add a small web UI for UPC entry and evidence display.
- Wire in embeddings/RAG for question answering over notice text.
