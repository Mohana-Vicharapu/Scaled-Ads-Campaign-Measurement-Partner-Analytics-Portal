# backend/app/api/analytics.py
from dataclasses import asdict
import json
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import settings
from app.core.db import get_cursor, redis_client
from app.core.security import authenticate_tenant
from app.services.stats import evaluate_ab_test

router = APIRouter(prefix="/v1/analytics", tags=["Analytics"])


@router.get("/kpis")
def get_kpis(
    channel: Optional[str] = Query(None),
    tenant: dict = Depends(authenticate_tenant),
):
    tenant_id = tenant["advertiser_id"]
    cache_key = f"kpi:{tenant_id}:{channel or 'all'}"
    lock_key = f"lock:{cache_key}"

    cached = redis_client.get(cache_key)
    if cached:
        return {**json.loads(cached), "cache": "HIT"}

    # Singleflight lock so concurrent cache misses don't stampede PostgreSQL
    acquired = redis_client.set(lock_key, "1", nx=True, px=3000)
    if not acquired:
        time.sleep(0.05)
        cached_retry = redis_client.get(cache_key)
        if cached_retry:
            return {**json.loads(cached_retry), "cache": "HIT_COALESCED"}

    try:
        query = """
            SELECT
                COALESCE(SUM(total_impressions), 0) AS impressions,
                COALESCE(SUM(total_clicks), 0) AS clicks,
                COALESCE(SUM(total_conversions), 0) AS conversions,
                COALESCE(SUM(total_spend), 0) AS spend,
                COALESCE(SUM(total_revenue), 0) AS revenue,
                CASE WHEN SUM(total_impressions) > 0
                     THEN ROUND((SUM(total_clicks)::NUMERIC / SUM(total_impressions)) * 100, 2)
                     ELSE 0 END AS ctr_percent,
                CASE WHEN SUM(total_spend) > 0
                     THEN ROUND(((SUM(total_revenue) - SUM(total_spend)) / SUM(total_spend)) * 100, 2)
                     ELSE 0 END AS roi_percent
            FROM mv_advertiser_kpi_summary
            WHERE advertiser_id = %s
        """
        params: list = [tenant_id]
        if channel:
            query += " AND channel = %s"
            params.append(channel)

        with get_cursor() as cur:
            cur.execute(query, tuple(params))
            payload = dict(cur.fetchone())

        payload["account_name"] = tenant["account_name"]
        redis_client.setex(cache_key, settings.cache_ttl_seconds, json.dumps(payload, default=str))
        return {**payload, "cache": "MISS"}
    finally:
        if acquired:
            redis_client.delete(lock_key)


@router.get("/experiment-lift")
def get_experiment_lift(
    channel: Optional[str] = Query(None),
    tenant: dict = Depends(authenticate_tenant),
):
    query = """
        SELECT experiment_group,
               COALESCE(SUM(total_impressions), 0) AS impr,
               COALESCE(SUM(total_conversions), 0) AS conv
        FROM mv_advertiser_kpi_summary
        WHERE advertiser_id = %s
    """
    params: list = [tenant["advertiser_id"]]
    if channel:
        query += " AND channel = %s"
        params.append(channel)
    query += " GROUP BY experiment_group"

    with get_cursor() as cur:
        cur.execute(query, tuple(params))
        groups = {row["experiment_group"]: row for row in cur.fetchall()}

    ctrl = groups.get("control", {"impr": 0, "conv": 0})
    treat = groups.get("treatment", {"impr": 0, "conv": 0})
    try:
        result = evaluate_ab_test(ctrl["impr"], ctrl["conv"], treat["impr"], treat["conv"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return asdict(result)


@router.get("/channels")
def get_channel_breakdown(tenant: dict = Depends(authenticate_tenant)):
    tenant_id = tenant["advertiser_id"]
    with get_cursor() as cur:
        cur.execute(
            """
            SELECT
                channel,
                experiment_group,
                COALESCE(SUM(total_impressions), 0) AS impressions,
                COALESCE(SUM(total_clicks), 0) AS clicks,
                COALESCE(SUM(total_conversions), 0) AS conversions,
                COALESCE(SUM(total_spend), 0) AS spend,
                COALESCE(SUM(total_revenue), 0) AS revenue
            FROM mv_advertiser_kpi_summary
            WHERE advertiser_id = %s
            GROUP BY channel, experiment_group
            ORDER BY channel, experiment_group
            """,
            (tenant_id,),
        )
        rows = cur.fetchall()

        cur.execute(
            """
            SELECT campaign_id, campaign_name, channel, experiment_group, status
            FROM campaigns
            WHERE advertiser_id = %s
            ORDER BY campaign_id
            """,
            (tenant_id,),
        )
        campaigns = cur.fetchall()

    by_channel: dict[str, dict] = {}
    for row in rows:
        ch = row["channel"]
        bucket = by_channel.setdefault(
            ch,
            {
                "channel": ch,
                "impressions": 0,
                "clicks": 0,
                "conversions": 0,
                "spend": 0.0,
                "revenue": 0.0,
                "ctrl_impr": 0,
                "ctrl_conv": 0,
                "treat_impr": 0,
                "treat_conv": 0,
            },
        )
        bucket["impressions"] += int(row["impressions"])
        bucket["clicks"] += int(row["clicks"])
        bucket["conversions"] += int(row["conversions"])
        bucket["spend"] += float(row["spend"])
        bucket["revenue"] += float(row["revenue"])
        if row["experiment_group"] == "control":
            bucket["ctrl_impr"] += int(row["impressions"])
            bucket["ctrl_conv"] += int(row["conversions"])
        else:
            bucket["treat_impr"] += int(row["impressions"])
            bucket["treat_conv"] += int(row["conversions"])

    channels_out = []
    for ch, b in by_channel.items():
        impr = b["impressions"]
        clicks = b["clicks"]
        spend = b["spend"]
        rev = b["revenue"]
        ctr = round((clicks / impr) * 100, 2) if impr > 0 else 0.0
        roi = round(((rev - spend) / spend) * 100, 2) if spend > 0 else 0.0

        exp_summary = None
        if b["ctrl_impr"] > 0 and b["treat_impr"] > 0:
            exp_summary = asdict(
                evaluate_ab_test(b["ctrl_impr"], b["ctrl_conv"], b["treat_impr"], b["treat_conv"])
            )

        channels_out.append(
            {
                "channel": ch,
                "impressions": impr,
                "clicks": clicks,
                "conversions": b["conversions"],
                "spend": f"{spend:.4f}",
                "revenue": f"{rev:.4f}",
                "ctr_percent": ctr,
                "roi_percent": roi,
                "experiment": exp_summary,
            }
        )

    return {"account_name": tenant["account_name"], "channels": channels_out, "campaigns": campaigns}
