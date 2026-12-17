# Scaled-Ads-Campaign-Measurement-Partner-Analytics-Portal
Full-stack web dashboard in TypeScript, Angular, PostgreSQL, and Python REST APIs tracking campaign ROI, impressions, CTR, and conversion lift across simulated advertiser accounts. Designed normalized SQL schemas, indexing strategies, and automated pipelines for sub-second query responses and self-service stakeholder reporting.

# Scaled Ads Campaign Measurement & Partner Analytics Portal

Production-ready multi-tenant ads measurement API and self-service partner dashboard built with **PostgreSQL 16**, **Redis 7**, **FastAPI (Python 3.12)**, **Angular Signals**, and **Prometheus/Grafana**.

## Key Architecture & Hardening

- **Exact Billing Precision**: `NUMERIC(14, 4)` in PostgreSQL and `Decimal` validation in Pydantic to prevent floating-point drift.
- **Partitioned & Indexed Storage**: Quarterly declarative partitions on `ad_events_raw` with a `BRIN` index on `metric_date`, composite `B-Tree` lookups on `(advertiser_id, campaign_id, metric_date)`, and `mv_advertiser_kpi_summary`.
- **Auth & Atomic Rate Limiting**: Server-peppered `HMAC-SHA256` API keys paired with a Redis Lua sliding-window limiter (`ratelimit:sw:{tenant_id}`).
- **Idempotent Ingestion**: `Idempotency-Key` response caching plus `ON CONFLICT ... DO NOTHING RETURNING event_id` deduplication.
- **Debounced MV Refresh & Stampede Protection**: `POST /v1/events/batch` marks `mv:kpi:dirty_advertisers` in Redis; `app.workers.mv_refresher` refreshes the materialized view concurrently and invalidates affected tenant keys. Read paths use Redis `SET NX PX` singleflight locks.
- **SRM-Gated Experimentation**: Two-proportion z-test gated by a strict χ² > 10.828 (\(\alpha_{\text{SRM}} = 0.001\)) Sample Ratio Mismatch check.
- **Observability**: `X-Request-ID` tracing, `/metrics` via `prometheus-fastapi-instrumentator`, alert rules, and Grafana dashboard JSON.

## Repository Layout

```text
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py
│   │   ├── api/{ingestion.py,analytics.py}
│   │   ├── core/{config.py,db.py,security.py}
│   │   ├── services/stats.py
│   │   └── workers/mv_refresher.py
│   └── tests/test_portal.py
├── database/schema.sql
├── frontend/src/app/
│   ├── dashboard/dashboard.component.ts
│   └── services/analytics.store.ts
├── observability/
│   ├── grafana-dashboard.json
│   └── prometheus-alerts.yml
├── scripts/
│   ├── ci_load_gate.py
│   ├── maintain_partitions.py
│   └── seed_and_benchmark.py
├── docker-compose.yml
└── .github/workflows/ci.yml
```

## Quickstart (Local Stack)

1. **Start PostgreSQL, Redis, API, and MV refresher**
   ```bash
   docker compose up --build -d
   ```

2. **Ensure upcoming quarterly partitions exist**
   ```bash
   DATABASE_URL=postgresql://ads_user:ads_pass@localhost:5432/ads_analytics \
     python scripts/maintain_partitions.py
   ```

3. **Seed synthetic data & run latency benchmark**
   ```bash
   DATABASE_URL=postgresql://ads_user:ads_pass@localhost:5432/ads_analytics \
   API_BASE_URL=http://localhost:8000 \
     python scripts/seed_and_benchmark.py
   ```

## API Contract

| Method | Path | Headers | Notes |
| :--- | :--- | :--- | :--- |
| `POST` | `/v1/events/batch` | `X-API-Key`, optional `Idempotency-Key` | Returns `202 Accepted` with `received`, `inserted`, `duplicates_ignored`, `idempotent_replay`. Marks tenant dirty for MV refresh. |
| `GET` | `/v1/analytics/kpis` | `X-API-Key`, optional `?channel=` | Returns aggregated KPIs and `cache` status (`HIT`, `HIT_COALESCED`, `MISS`). |
| `GET` | `/v1/analytics/experiment-lift` | `X-API-Key`, optional `?channel=` | Returns CVR lift, z-score, p-value, SRM $\chi^2$, and `is_significant` (always `false` if SRM is detected). |
| `GET` | `/metrics` | — | Prometheus scrape endpoint. |

## Verification & CI Gates

```bash
ruff check backend/ scripts/
pytest backend/tests/ -v
python scripts/ci_load_gate.py
```

Default CI budgets in `scripts/ci_load_gate.py`:
- Batch ingestion p95 `< 150 ms`
- Cached KPI read p95 `< 15 ms`
- MV refresh + cache invalidation convergence `<= 2500 ms`


## Quickstart (VS Code / No Docker Required)

1. **Create Python virtual environment & install backend dependencies**
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   cd ..
   ```

2. **Install Angular frontend dependencies**
   ```powershell
   cd frontend
   npm install
   cd ..
   ```

3. **Start both servers (`LOCAL_DEV_MODE=true`)**
   ```powershell
   .\start-local.ps1
   ```
   - **Partner Portal UI:** `http://localhost:4200/` (Demo Key: `acme_live_partner_secret_key_998877`)
   - **FastAPI Backend:** `http://127.0.0` and `http://127.0.0`
