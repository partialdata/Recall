# Food Recall Lookup (MVP)

Local-first FastAPI service that looks up food recalls by UPC, returns evidence-backed matches, and provides a simple admin view of ingestion runs. Data lives in DuckDB and can be refreshed via a small ingestion script.

## Quickstart (Backend)
1) `python3 -m venv .venv && source .venv/bin/activate`
2) `pip install -r requirements.txt`
3) Load data (choose one):
   - Sample data (local only): `python -m ingestion.load_sample_data`
   - Fresh FDA data (manual, requires API key): `OPENFDA_API_KEY=... python -m ingestion.fda_ingest --days 90 --max-records 1000`
     - If you see 500s: lower page size (`--page-limit 50`) and chunk days (`--chunk-days 14`)
     - Target a specific date: `--query 'report_date:[YYYYMMDD+TO+YYYYMMDD]'`
     - Fail on empty: `--fail-on-empty`
4) Run API: `uvicorn app.main:app --reload --port 8000`
5) Open docs: http://localhost:8000/docs

## Quickstart (Frontend)
1) `cd web`
2) `npm install`
3) `npm run dev` (http://localhost:3000)
4) If your API is not on `http://127.0.0.1:8000`, set `NEXT_PUBLIC_API_BASE` accordingly before `npm run dev`

## Endpoints
- `POST /lookup` — UPC lookup with optional `product_hint` for fuzzy fallback, plus `lot_code` and `best_by_date` filters.
- `GET /recalls/search?q=...` — keyword search across brand/product/reason.
- `POST /qa` — question answering over recall text (local embeddings), uses the same lookup context (UPC/product/lot/best-by).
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

## Manual Data Refresh (local-first)
- Sample data (offline): `python -m ingestion.load_sample_data`
- FDA openFDA API (manual, uses your key):  
  `OPENFDA_API_KEY=... python -m ingestion.fda_ingest --days 90 --max-records 1000 --page-limit 50 --chunk-days 14`
  - Custom date window: `--query 'report_date:[YYYYMMDD+TO+YYYYMMDD]'`
  - Fail on empty: `--fail-on-empty`
  - Sort override if needed: `--sort report_date:desc`
- Tables: `recalls_raw`, `recalls_normalized`, `ingestion_runs`
- Run history: `SELECT * FROM ingestion_runs ORDER BY started_at DESC;`
- API uses only local DuckDB; no live calls during lookup/search/qa.

## Design Notes
- DuckDB keeps everything local by default; no external services required.
- UPC validation enforces 8–14 digits and strips spaces/hyphens.
- Evidence is stored and returned with citations (`citation_url`, `location`).
- Fallback search uses fuzzy scoring over brand/product/reason when UPC is unknown.
- Simple in-memory rate limiter (60 req/min per client) to guard the API.
- Lot/best-by filters are applied on UPC matches when data is present, and responses include matched fields + explanation traces (why a recall matched, including lot/best-by when available).
- The React/Next.js UI (in `web/`) calls the FastAPI backend at `http://127.0.0.1:8000` by default; set `NEXT_PUBLIC_API_BASE` to override.
- RAG/Q&A: `/qa` reuses lookup context (UPC/product/lot/best-by), builds text chunks from recall fields/evidence, embeds them, and returns top-matching snippets for your question so answers stay grounded in the actual notice.

## How RAG works here (and why)
- Retrieval first: `/qa` finds recalls via the existing lookup (UPC, product hint, lot/best-by), then chunks their text (title, reason, actions, distribution, evidence, and your question) into small pieces.
- Embeddings: chunks and your question are embedded (local deterministic embedder by default; you can swap in OpenAI later) and scored with cosine similarity.
- Results: the top chunks per recall are returned with scores to ground answers in real notice text, reducing hallucinations and improving coverage when UPC/lot data is missing.
- Local-first: no external calls during `/qa`; embeddings are computed on the fly today, with a `recall_chunks` table scaffolded if you want to precompute/store vectors during ingestion.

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
