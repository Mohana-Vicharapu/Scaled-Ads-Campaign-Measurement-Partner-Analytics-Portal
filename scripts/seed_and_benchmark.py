# scripts/seed_and_benchmark.py
import asyncio
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import hmac
import os
import random
import statistics
import time
import uuid

import httpx
import psycopg

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://ads_user:ads_pass@localhost:5432/ads_analytics")
API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")
API_KEY_PEPPER = os.getenv("API_KEY_PEPPER", "replace-with-32-byte-secret-in-prod")

DEMO_RAW_API_KEY = "acme_live_partner_secret_key_998877"


def hash_api_key(raw_key: str) -> str:
    return hmac.new(API_KEY_PEPPER.encode("utf-8"), raw_key.encode("utf-8"), hashlib.sha256).hexdigest()


def seed_database(num_events: int = 25_000) -> None:
    print(f"Connecting to PostgreSQL and seeding {num_events:,} ad events...")
    key_hash = hash_api_key(DEMO_RAW_API_KEY)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO advertisers (account_name, industry, region, key_hash)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (key_hash) DO UPDATE SET is_active = TRUE
                RETURNING advertiser_id
                """,
                ("Acme Global Retail", "E-Commerce", "APAC", key_hash),
            )
            advertiser_id = cur.fetchone()[0]

            campaigns = [
                ("Search - Brand Exact (Control)", "Search", "control"),
                ("Search - Smart Bidding v2 (Treatment)", "Search", "treatment"),
                ("YouTube - In-Stream (Control)", "YouTube", "control"),
                ("YouTube - Shorts Hook (Treatment)", "YouTube", "treatment"),
                ("Display - Retargeting Core (Control)", "Display", "control"),
                ("Display - Dynamic Creative (Treatment)", "Display", "treatment"),
                ("Shopping - Standard Feed (Control)", "Shopping", "control"),
                ("Shopping - PMax Signal Boost (Treatment)", "Shopping", "treatment"),
            ]
            campaign_map = {}
            for name, channel, group in campaigns:
                cur.execute(
                    """
                    INSERT INTO campaigns (advertiser_id, campaign_name, channel, experiment_group)
                    VALUES (%s, %s, %s, %s)
                    RETURNING campaign_id
                    """,
                    (advertiser_id, name, channel, group),
                )
                campaign_map[(channel, group)] = cur.fetchone()[0]

            rng = random.Random(42)
            base_date = date(2025, 1, 15)
            rows = []

            paired_specs = [
                ("Search", int(num_events * 0.22), (800, 3000), (0.04, 0.07), (0.08, 0.10), (0.105, 0.125)),
                ("Display", int(num_events * 0.08), (1500, 4500), (0.01, 0.018), (0.04, 0.044), (0.041, 0.045)),
                ("Shopping", int(num_events * 0.06), (700, 2100), (0.035, 0.055), (0.09, 0.105), (0.11, 0.13)),
            ]
            for channel, pairs, impr_rng, ctr_rng, ctrl_cvr, treat_cvr in paired_specs:
                for _ in range(pairs):
                    metric_date = base_date + timedelta(days=rng.randint(0, 320))
                    base_impr = rng.randint(*impr_rng)
                    for group, cvr_rng in (("control", ctrl_cvr), ("treatment", treat_cvr)):
                        impr = max(100, base_impr + rng.randint(-12, 12))
                        clicks = int(impr * rng.uniform(*ctr_rng))
                        conversions = int(clicks * rng.uniform(*cvr_rng))
                        spend = Decimal(str(round(clicks * rng.uniform(0.45, 1.35), 4)))
                        revenue = Decimal(str(round(conversions * rng.uniform(28.0, 65.0), 4)))
                        rows.append(
                            (
                                f"evt_{uuid.uuid4().hex[:24]}",
                                advertiser_id,
                                campaign_map[(channel, group)],
                                metric_date,
                                impr,
                                clicks,
                                conversions,
                                spend,
                                revenue,
                            )
                        )

            yt_count = max(1, num_events - len(rows))
            for _ in range(yt_count):
                metric_date = base_date + timedelta(days=rng.randint(0, 320))
                group = "control" if rng.random() < 0.65 else "treatment"  # Intentional SRM
                impr = rng.randint(2000, 8000)
                clicks = int(impr * rng.uniform(0.01, 0.025))
                conversions = int(clicks * rng.uniform(0.03, 0.05))
                spend = Decimal(str(round(clicks * rng.uniform(0.45, 1.35), 4)))
                revenue = Decimal(str(round(conversions * rng.uniform(28.0, 65.0), 4)))
                rows.append(
                    (
                        f"evt_{uuid.uuid4().hex[:24]}",
                        advertiser_id,
                        campaign_map[("YouTube", group)],
                        metric_date,
                        impr,
                        clicks,
                        conversions,
                        spend,
                        revenue,
                    )
                )

            with cur.copy(
                """
                COPY ad_events_raw (
                    event_id, advertiser_id, campaign_id, metric_date,
                    impressions, clicks, conversions, spend, revenue
                ) FROM STDIN
                """
            ) as copy:
                for row in rows:
                    copy.write_row(row)

            cur.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_advertiser_kpi_summary")
        conn.commit()
    print(f"Seed complete. Demo API Key: {DEMO_RAW_API_KEY}")


async def run_latency_benchmark(concurrency: int = 25, total_requests: int = 100) -> None:
    print(f"\nBenchmarking GET /v1/analytics/kpis ({total_requests} requests, concurrency={concurrency})...")
    headers = {"X-API-Key": DEMO_RAW_API_KEY}
    latencies_ms = []
    cache_statuses = {"HIT": 0, "HIT_COALESCED": 0, "MISS": 0}

    semaphore = asyncio.Semaphore(concurrency)

    async def fetch(client: httpx.AsyncClient):
        async with semaphore:
            t0 = time.perf_counter()
            resp = await client.get(f"{API_BASE_URL}/v1/analytics/kpis", headers=headers)
            elapsed_ms = (time.perf_counter() - t0) * 1000
            if resp.status_code == 200:
                latencies_ms.append(elapsed_ms)
                status_tag = resp.json().get("cache", "MISS")
                cache_statuses[status_tag] = cache_statuses.get(status_tag, 0) + 1

    async with httpx.AsyncClient(timeout=10.0) as client:
        await asyncio.gather(*[fetch(client) for _ in range(total_requests)])

    latencies_ms.sort()
    p50 = statistics.median(latencies_ms)
    p95 = latencies_ms[int(len(latencies_ms) * 0.95) - 1]
    print(f"Cache Breakdown : {cache_statuses}")
    print(f"p50 Latency     : {p50:.2f} ms")
    print(f"p95 Latency     : {p95:.2f} ms")


if __name__ == "__main__":
    seed_database(25_000)
    asyncio.run(run_latency_benchmark(concurrency=25, total_requests=100))
