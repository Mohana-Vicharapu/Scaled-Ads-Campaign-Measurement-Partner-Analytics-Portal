# backend/app/api/ingestion.py
from datetime import date
from decimal import Decimal
import json
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, status
from pydantic import BaseModel, Field, model_validator

from app.core.config import settings
from app.core.db import get_cursor, redis_client
from app.core.security import authenticate_tenant

router = APIRouter(prefix="/v1/events", tags=["Ingestion"])


class AdEvent(BaseModel):
    event_id: str = Field(..., min_length=8, max_length=64)
    campaign_id: int
    metric_date: date
    impressions: int = Field(..., ge=0)
    clicks: int = Field(..., ge=0)
    conversions: int = Field(..., ge=0)
    spend: Decimal = Field(..., ge=Decimal("0.00"), max_digits=14, decimal_places=4)
    revenue: Decimal = Field(..., ge=Decimal("0.00"), max_digits=14, decimal_places=4)

    @model_validator(mode="after")
    def validate_funnel(self):
        if self.clicks > self.impressions:
            raise ValueError("clicks cannot exceed impressions")
        if self.conversions > self.clicks:
            raise ValueError("conversions cannot exceed clicks")
        return self


def invalidate_tenant_cache(advertiser_id: int) -> None:
    keys = list(redis_client.scan_iter(match=f"kpi:{advertiser_id}:*"))
    if keys:
        redis_client.delete(*keys)


@router.post("/batch", status_code=status.HTTP_202_ACCEPTED)
def ingest_batch(
    events: List[AdEvent],
    idempotency_key: Optional[str] = Header(None, min_length=8, max_length=128),
    tenant: dict = Depends(authenticate_tenant),
):
    tenant_id = tenant["advertiser_id"]

    if idempotency_key:
        idem_redis_key = f"idem:batch:{tenant_id}:{idempotency_key}"
        cached_resp = redis_client.get(idem_redis_key)
        if cached_resp:
            return {**json.loads(cached_resp), "idempotent_replay": True}

    rows = [
        (
            e.event_id,
            tenant_id,
            e.campaign_id,
            e.metric_date,
            e.impressions,
            e.clicks,
            e.conversions,
            e.spend,
            e.revenue,
        )
        for e in events
    ]

    inserted = 0
    with get_cursor(commit=True) as cur:
        for row in rows:
            cur.execute(
                """INSERT INTO ad_events_raw
                   (event_id, advertiser_id, campaign_id, metric_date,
                    impressions, clicks, conversions, spend, revenue)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (event_id, metric_date) DO NOTHING
                   RETURNING event_id""",
                row,
            )
            if cur.fetchone():
                inserted += 1

        if inserted > 0 and not settings.async_mv_refresh:
            cur.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_advertiser_kpi_summary")

    if inserted > 0:
        if settings.async_mv_refresh:
            redis_client.sadd("mv:kpi:dirty_advertisers", str(tenant_id))
        else:
            invalidate_tenant_cache(tenant_id)

    result = {
        "received": len(events),
        "inserted": inserted,
        "duplicates_ignored": len(events) - inserted,
        "idempotent_replay": False,
    }
    if idempotency_key:
        redis_client.setex(f"idem:batch:{tenant_id}:{idempotency_key}", 86_400, json.dumps(result))

    return result
