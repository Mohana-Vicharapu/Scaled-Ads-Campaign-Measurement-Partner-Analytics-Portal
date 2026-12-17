# backend/tests/test_portal.py
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.core.db import get_cursor, pool, redis_client
from app.core.security import hash_api_key
from app.main import app
from app.services.stats import evaluate_ab_test


# ---------------------------------------------------------------------------
# 1. Statistical Engine Unit Tests (SRM Gate & Z-Test)
# ---------------------------------------------------------------------------
def test_srm_quarantines_statistically_significant_lift():
    # Severe traffic split imbalance: 60,000 control vs 40,000 treatment (chi-sq = 4000 > 10.828)
    res = evaluate_ab_test(ctrl_impr=60_000, ctrl_conv=3_000, treat_impr=40_000, treat_conv=2_800)
    assert res.srm_detected is True
    assert res.srm_chi_square > 10.828
    assert res.p_value < 0.05
    # Must NOT mark significant when SRM is detected
    assert res.is_significant is False


def test_clean_split_detects_true_positive_lift():
    res = evaluate_ab_test(ctrl_impr=50_000, ctrl_conv=2_500, treat_impr=50_000, treat_conv=2_850)
    assert res.srm_detected is False
    assert res.is_significant is True
    assert res.relative_lift_pct == 14.0


def test_zero_conversions_handles_zero_standard_error():
    res = evaluate_ab_test(ctrl_impr=1_000, ctrl_conv=0, treat_impr=1_000, treat_conv=0)
    assert res.z_score == 0.0
    assert res.p_value == 1.0
    assert res.is_significant is False


# ---------------------------------------------------------------------------
# 2. Live PostgreSQL + Redis Integration Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def client():
    pool.open()
    with TestClient(app) as c:
        yield c
    pool.close()


@pytest.fixture()
def tenant_credentials():
    raw_key = f"test_partner_key_{uuid.uuid4().hex}"
    key_hash = hash_api_key(raw_key)

    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO advertisers (account_name, industry, region, key_hash)
            VALUES (%s, %s, %s, %s)
            RETURNING advertiser_id
            """,
            ("Test Tenant Corp", "SaaS", "NA", key_hash),
        )
        advertiser_id = cur.fetchone()["advertiser_id"]

        cur.execute(
            """
            INSERT INTO campaigns (advertiser_id, campaign_name, channel, experiment_group)
            VALUES (%s, %s, %s, %s)
            RETURNING campaign_id
            """,
            (advertiser_id, "Search Control", "Search", "control"),
        )
        campaign_id = cur.fetchone()["campaign_id"]

    yield {"api_key": raw_key, "advertiser_id": advertiser_id, "campaign_id": campaign_id}

    # Cleanup tenant keys in Redis
    redis_client.delete(f"ratelimit:sw:{advertiser_id}")
    for k in redis_client.scan_iter(match=f"kpi:{advertiser_id}:*"):
        redis_client.delete(k)


# ---------------------------------------------------------------------------
# 3. End-to-End API Integration Tests
# ---------------------------------------------------------------------------
def test_exact_decimal_ingestion_and_idempotent_replay(client, tenant_credentials):
    headers = {
        "X-API-Key": tenant_credentials["api_key"],
        "Idempotency-Key": f"idem-{uuid.uuid4().hex}",
    }
    payload = [
        {
            "event_id": f"evt_{uuid.uuid4().hex[:16]}",
            "campaign_id": tenant_credentials["campaign_id"],
            "metric_date": "2025-05-10",
            "impressions": 1000,
            "clicks": 100,
            "conversions": 10,
            "spend": "19.9999",
            "revenue": "149.5025",
        }
    ]

    # First submission inserts row
    r1 = client.post("/v1/events/batch", json=payload, headers=headers)
    assert r1.status_code == 202
    assert r1.json()["inserted"] == 1
    assert r1.json()["idempotent_replay"] is False
    assert "X-Request-ID" in r1.headers

    # Retry with same Idempotency-Key returns cached response without duplicate insert
    r2 = client.post("/v1/events/batch", json=payload, headers=headers)
    assert r2.status_code == 202
    assert r2.json()["inserted"] == 1
    assert r2.json()["idempotent_replay"] is True

    # Verify KPI endpoint reflects exact NUMERIC precision and populates Redis cache
    k1 = client.get("/v1/analytics/kpis", headers={"X-API-Key": tenant_credentials["api_key"]})
    assert k1.status_code == 200
    assert k1.json()["cache"] == "MISS"
    assert Decimal(str(k1.json()["spend"])) == Decimal("19.9999")
    assert Decimal(str(k1.json()["revenue"])) == Decimal("149.5025")

    k2 = client.get("/v1/analytics/kpis", headers={"X-API-Key": tenant_credentials["api_key"]})
    assert k2.json()["cache"] == "HIT"


def test_funnel_invariant_rejected_at_validation(client, tenant_credentials):
    bad_payload = [
        {
            "event_id": f"evt_{uuid.uuid4().hex[:16]}",
            "campaign_id": tenant_credentials["campaign_id"],
            "metric_date": "2025-05-10",
            "impressions": 50,
            "clicks": 75,  # Invalid: clicks > impressions
            "conversions": 5,
            "spend": "10.00",
            "revenue": "20.00",
        }
    ]
    resp = client.post(
        "/v1/events/batch",
        json=bad_payload,
        headers={"X-API-Key": tenant_credentials["api_key"]},
    )
    assert resp.status_code == 422


def test_sliding_window_rate_limit_enforced(client, tenant_credentials, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_min", 3)
    headers = {"X-API-Key": tenant_credentials["api_key"]}

    for _ in range(3):
        res = client.get("/v1/analytics/kpis", headers=headers)
        assert res.status_code == 200

    blocked = client.get("/v1/analytics/kpis", headers=headers)
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "60"
