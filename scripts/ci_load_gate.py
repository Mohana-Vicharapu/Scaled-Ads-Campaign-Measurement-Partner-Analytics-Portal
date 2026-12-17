# scripts/ci_load_gate.py
import asyncio
from datetime import date
import os
import statistics
import sys
import time
import uuid

import httpx

from app.core.db import get_cursor, pool, redis_client
from app.core.security import hash_api_key
from app.workers.mv_refresher import refresh_once

API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")
P95_INGEST_BUDGET_MS = float(os.getenv("P95_INGEST_BUDGET_MS", "150.0"))
P95_READ_BUDGET_MS = float(os.getenv("P95_READ_BUDGET_MS", "15.0"))
MAX_MV_REFRESH_MS = float(os.getenv("MAX_MV_REFRESH_MS", "2500.0"))


def setup_ci_tenant() -> tuple[str, int, int]:
    raw_key = f"ci_gate_key_{uuid.uuid4().hex}"
    key_hash = hash_api_key(raw_key)

    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO advertisers (account_name, industry, region, key_hash)
            VALUES (%s, %s, %s, %s)
            RETURNING advertiser_id
            """,
            ("CI Perf Tenant", "Tech", "Global", key_hash),
        )
        advertiser_id = cur.fetchone()["advertiser_id"]

        cur.execute(
            """
            INSERT INTO campaigns (advertiser_id, campaign_name, channel, experiment_group)
            VALUES (%s, %s, %s, %s)
            RETURNING campaign_id
            """,
            (advertiser_id, "CI Benchmark Search", "Search", "control"),
        )
        campaign_id = cur.fetchone()["campaign_id"]

    redis_client.delete(f"ratelimit:sw:{advertiser_id}")
    return raw_key, advertiser_id, campaign_id


async def measure_budgets() -> None:
    pool.open()
    try:
        api_key, _advertiser_id, campaign_id = setup_ci_tenant()
        headers = {"X-API-Key": api_key}

        async with httpx.AsyncClient(base_url=API_BASE_URL, timeout=10.0) as client:
            ingest_latencies = []

            async def send_batch(batch_idx: int):
                events = [
                    {
                        "event_id": f"ci_{batch_idx}_{i}_{uuid.uuid4().hex[:8]}",
                        "campaign_id": campaign_id,
                        "metric_date": date(2025, 6, 15).isoformat(),
                        "impressions": 100,
                        "clicks": 10,
                        "conversions": 1,
                        "spend": "5.2500",
                        "revenue": "25.0000",
                    }
                    for i in range(50)
                ]
                t0 = time.perf_counter()
                resp = await client.post("/v1/events/batch", json=events, headers=headers)
                elapsed_ms = (time.perf_counter() - t0) * 1000
                assert resp.status_code == 202, f"Unexpected status: {resp.status_code} {resp.text}"
                ingest_latencies.append(elapsed_ms)

            await asyncio.gather(*[send_batch(b) for b in range(20)])

            t_mv = time.perf_counter()
            refreshed = await asyncio.to_thread(refresh_once)
            mv_refresh_ms = (time.perf_counter() - t_mv) * 1000
            assert refreshed, "Expected dirty advertiser flag in Redis after ingestion"

            warm = await client.get("/v1/analytics/kpis", headers=headers)
            assert warm.status_code == 200
            assert warm.json()["impressions"] == 100_000

            read_latencies = []

            async def read_kpi():
                t0 = time.perf_counter()
                resp = await client.get("/v1/analytics/kpis", headers=headers)
                elapsed_ms = (time.perf_counter() - t0) * 1000
                assert resp.status_code == 200
                assert resp.json()["cache"] == "HIT"
                read_latencies.append(elapsed_ms)

            await asyncio.gather(*[read_kpi() for _ in range(50)])

        ingest_latencies.sort()
        read_latencies.sort()
        p95_ingest = ingest_latencies[int(len(ingest_latencies) * 0.95) - 1]
        p95_read = read_latencies[int(len(read_latencies) * 0.95) - 1]

        print(
            f"Ingest p50={statistics.median(ingest_latencies):.2f}ms | p95={p95_ingest:.2f}ms (budget < {P95_INGEST_BUDGET_MS}ms)"
        )
        print(f"MV Refresh Convergence={mv_refresh_ms:.2f}ms (budget < {MAX_MV_REFRESH_MS}ms)")
        print(
            f"Cached Read p50={statistics.median(read_latencies):.2f}ms | p95={p95_read:.2f}ms (budget < {P95_READ_BUDGET_MS}ms)"
        )

        failures = []
        if p95_ingest > P95_INGEST_BUDGET_MS:
            failures.append(f"p95 ingest {p95_ingest:.2f}ms > {P95_INGEST_BUDGET_MS}ms")
        if mv_refresh_ms > MAX_MV_REFRESH_MS:
            failures.append(f"MV refresh {mv_refresh_ms:.2f}ms > {MAX_MV_REFRESH_MS}ms")
        if p95_read > P95_READ_BUDGET_MS:
            failures.append(f"p95 cached read {p95_read:.2f}ms > {P95_READ_BUDGET_MS}ms")

        if failures:
            print("PERFORMANCE BUDGET FAILED:", "; ".join(failures), file=sys.stderr)
            sys.exit(1)

        print("All CI latency and staleness budgets passed.")
    finally:
        pool.close()


if __name__ == "__main__":
    asyncio.run(measure_budgets())
