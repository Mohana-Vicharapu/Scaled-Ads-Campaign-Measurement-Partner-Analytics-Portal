-- Scaled Ads Campaign Measurement & Partner Analytics Portal
-- PostgreSQL 16 Partitioned Schema with Exact NUMERIC(14, 4) Precision

CREATE TABLE IF NOT EXISTS advertisers (
    advertiser_id SERIAL PRIMARY KEY,
    account_name VARCHAR(120) NOT NULL,
    industry VARCHAR(60) NOT NULL,
    region VARCHAR(50) NOT NULL,
    key_hash CHAR(64) UNIQUE NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id SERIAL PRIMARY KEY,
    advertiser_id INT NOT NULL REFERENCES advertisers(advertiser_id),
    campaign_name VARCHAR(160) NOT NULL,
    channel VARCHAR(40) NOT NULL CHECK (channel IN ('Search', 'Display', 'YouTube', 'Shopping')),
    experiment_group VARCHAR(20) NOT NULL DEFAULT 'control' CHECK (experiment_group IN ('control', 'treatment')),
    status VARCHAR(20) NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS ad_events_raw (
    event_id VARCHAR(64) NOT NULL,
    advertiser_id INT NOT NULL REFERENCES advertisers(advertiser_id),
    campaign_id INT NOT NULL,
    metric_date DATE NOT NULL,
    impressions INT NOT NULL CHECK (impressions >= 0),
    clicks INT NOT NULL CHECK (clicks >= 0 AND clicks <= impressions),
    conversions INT NOT NULL CHECK (conversions >= 0 AND conversions <= clicks),
    spend NUMERIC(14, 4) NOT NULL CHECK (spend >= 0),
    revenue NUMERIC(14, 4) NOT NULL CHECK (revenue >= 0),
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (event_id, metric_date)
) PARTITION BY RANGE (metric_date);

-- 2025 Quarterly Partitions
CREATE TABLE IF NOT EXISTS ad_events_2025_q1 PARTITION OF ad_events_raw FOR VALUES FROM ('2025-01-01') TO ('2025-04-01');
CREATE TABLE IF NOT EXISTS ad_events_2025_q2 PARTITION OF ad_events_raw FOR VALUES FROM ('2025-04-01') TO ('2025-07-01');
CREATE TABLE IF NOT EXISTS ad_events_2025_q3 PARTITION OF ad_events_raw FOR VALUES FROM ('2025-07-01') TO ('2025-10-01');
CREATE TABLE IF NOT EXISTS ad_events_2025_q4 PARTITION OF ad_events_raw FOR VALUES FROM ('2025-10-01') TO ('2026-01-01');

-- 2026 Quarterly Partitions
CREATE TABLE IF NOT EXISTS ad_events_2026_q1 PARTITION OF ad_events_raw FOR VALUES FROM ('2026-01-01') TO ('2026-04-01');
CREATE TABLE IF NOT EXISTS ad_events_2026_q2 PARTITION OF ad_events_raw FOR VALUES FROM ('2026-04-01') TO ('2026-07-01');
CREATE TABLE IF NOT EXISTS ad_events_2026_q3 PARTITION OF ad_events_raw FOR VALUES FROM ('2026-07-01') TO ('2026-10-01');
CREATE TABLE IF NOT EXISTS ad_events_2026_q4 PARTITION OF ad_events_raw FOR VALUES FROM ('2026-10-01') TO ('2027-01-01');

CREATE TABLE IF NOT EXISTS ad_events_default PARTITION OF ad_events_raw DEFAULT;

CREATE INDEX IF NOT EXISTS idx_ad_events_date_brin ON ad_events_raw USING BRIN (metric_date) WITH (pages_per_range = 32);
CREATE INDEX IF NOT EXISTS idx_ad_events_tenant_campaign ON ad_events_raw (advertiser_id, campaign_id, metric_date);

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_advertiser_kpi_summary AS
SELECT
    e.advertiser_id,
    c.channel,
    c.experiment_group,
    SUM(e.impressions) AS total_impressions,
    SUM(e.clicks) AS total_clicks,
    SUM(e.conversions) AS total_conversions,
    SUM(e.spend) AS total_spend,
    SUM(e.revenue) AS total_revenue
FROM ad_events_raw e
JOIN campaigns c ON c.campaign_id = e.campaign_id AND c.advertiser_id = e.advertiser_id
GROUP BY e.advertiser_id, c.channel, c.experiment_group;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_kpi_unique ON mv_advertiser_kpi_summary (advertiser_id, channel, experiment_group);
