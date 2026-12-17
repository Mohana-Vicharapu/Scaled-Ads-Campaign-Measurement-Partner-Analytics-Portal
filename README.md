# AdPulse — Scaled Ads Campaign Measurement & Partner Analytics Portal

**Creator:** Mohana Vicharapu  
**Email:** [2420030059cse@gmail.com](mailto:2420030059cse@gmail.com)

A production-hardened, multi-tenant ad attribution and A/B experimentation portal built with **FastAPI**, **PostgreSQL 16** (declarative quarterly partitioning + materialized views), **Redis 7** (atomic Lua sliding-window rate limiting + singleflight stampede locks), **Angular 19 Signals**, and **Prometheus / Grafana** observability.

---

## Key Production Guarantees

- **Exact Billing Precision (`Decimal` + `NUMERIC(14, 4)`):** Eliminates IEEE-754 floating-point drift end-to-end from Pydantic validation to PostgreSQL storage.
- **Database-Enforced Funnel Invariants:** `CHECK` constraints enforce `0 <= conversions <= clicks <= impressions` at both API validation and database layers.
- **Atomic Sliding-Window Rate Limiting:** Redis Lua script (`ZREMRANGEBYSCORE` + `ZCARD` + `ZADD`) prevents fixed-window boundary bursts per tenant.
- **Peppered HMAC-SHA256 Authentication:** Server-peppered API key hashing verified in constant time via `hmac.compare_digest`.
- **Singleflight Cache Stampede Protection:** Concurrent cache misses coalesce behind a short-lived Redis `SET NX PX` lease.
- **SRM-Gated A/B Experimentation:** 1-df Chi-Square Sample Ratio Mismatch check ($\alpha_{\text{SRM}} = 0.001$, $\chi^2 > 10.828$) automatically quarantines biased splits before surfacing conversion lift.
- **Idempotent Ingestion & Debounced MV Refresh:** `ON CONFLICT (event_id, metric_date) DO NOTHING RETURNING event_id` paired with `Idempotency-Key` replay caching and an async Redis-coordinated materialized view worker.
- **End-to-End Observability:** `X-Request-ID` request tracing, structured latency logs, and `/metrics` Prometheus instrumentation.

---

## Quickstart (Full Production Stack via Docker Compose)

```bash
docker compose up --build -d
```

Seed 25,000 realistic multi-channel events (including a simulated SRM anomaly on `YouTube` and clean lift on `Search` / `Shopping`) and benchmark p95 cache latency:

```bash
pip install -r backend/requirements.txt
python scripts/seed_and_benchmark.py
```

Open the portal at **http://localhost:4200** (Demo Key: `acme_live_partner_secret_key_998877`).

---

## Quick Local Run (Without Docker)

### 1. Start the Backend (Local Dev Mode)
```bash
cd backend
pip install -r requirements-dev.txt
set LOCAL_DEV_MODE=true
set PYTHONPATH=.
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2. Start the Angular Portal
```bash
cd frontend
npm install
npm start
```
Visit **http://localhost:4200**.

---

## Deploying to GitHub

1. Initialize and push to your GitHub repository:
   ```bash
   git init
   git add .
   git commit -m "feat: Scaled Ads Measurement & Partner Analytics Portal"
   git branch -M main
   git remote add origin https://github.com/<your-username>/<your-repo>.git
   git push -u origin main
   ```
2. **Continuous Integration (`.github/workflows/ci.yml`):** Automatically spins up live PostgreSQL 16 and Redis 7 service containers, applies `database/schema.sql`, runs `ruff` + `pytest`, verifies the Angular production build, and enforces p95 latency budgets (`scripts/ci_load_gate.py`).
3. **GitHub Pages Portal (`.github/workflows/deploy-pages.yml`):** Enable **Settings → Pages → Source: GitHub Actions** in your repository to automatically publish the interactive UI portal. When hosted statically without a backend, the portal gracefully enters **Interactive Sandbox** mode so reviewers can explore channels, funnel metrics, SRM quarantine banners, and idempotent ingestion interactively.
