# backend/app/core/dev_shim.py
"""Lightweight local-dev shim (SQLite + thread-safe in-memory Redis) used ONLY when
LOCAL_DEV_MODE=true so developers can run the full portal without Docker/Postgres/Redis.
Production and CI always use real psycopg_pool + Redis.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
import fnmatch
import hashlib
import hmac
import random
import re
import sqlite3
import threading
import time
import uuid

from app.core.config import settings

DEMO_RAW_API_KEY = "acme_live_partner_secret_key_998877"


def _hash_key(raw_key: str) -> str:
    return hmac.new(
        settings.api_key_pepper.encode("utf-8"),
        raw_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class LocalRedisClient:
    """Thread-safe in-memory Redis subset supporting sliding-window rate limits,
    singleflight NX PX locks, TTL keys, scan_iter, and dirty sets.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._kv: dict[str, tuple[str, float | None]] = {}
        self._zsets: dict[str, list[tuple[float, str]]] = {}
        self._sets: dict[str, set[str]] = {}

    def _purge_if_expired(self, key: str) -> None:
        entry = self._kv.get(key)
        if entry is not None:
            _, exp = entry
            if exp is not None and time.time() >= exp:
                del self._kv[key]

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> str | None:
        with self._lock:
            self._purge_if_expired(key)
            entry = self._kv.get(key)
            return entry[0] if entry is not None else None

    def set(self, key: str, value: str, nx: bool = False, px: int | None = None) -> bool:
        with self._lock:
            self._purge_if_expired(key)
            if nx and key in self._kv:
                return False
            exp = (time.time() + px / 1000.0) if px is not None else None
            self._kv[key] = (value, exp)
            return True

    def setex(self, key: str, seconds: int, value: str) -> bool:
        with self._lock:
            self._kv[key] = (value, time.time() + seconds)
            return True

    def delete(self, *keys: str) -> int:
        deleted = 0
        with self._lock:
            for k in keys:
                if k in self._kv:
                    del self._kv[k]
                    deleted += 1
                if k in self._zsets:
                    del self._zsets[k]
                    deleted += 1
                if k in self._sets:
                    del self._sets[k]
                    deleted += 1
        return deleted

    def scan_iter(self, match: str = "*"):
        with self._lock:
            all_keys = list(self._kv.keys())
            matched = []
            for k in all_keys:
                self._purge_if_expired(k)
                if k in self._kv and fnmatch.fnmatch(k, match):
                    matched.append(k)
            return iter(matched)

    def sadd(self, key: str, *values: str) -> int:
        with self._lock:
            s = self._sets.setdefault(key, set())
            before = len(s)
            s.update(values)
            return len(s) - before

    def smembers(self, key: str) -> set[str]:
        with self._lock:
            return set(self._sets.get(key, set()))

    def srem(self, key: str, *values: str) -> int:
        with self._lock:
            s = self._sets.get(key)
            if not s:
                return 0
            removed = 0
            for v in values:
                if v in s:
                    s.remove(v)
                    removed += 1
            return removed

    def scard(self, key: str) -> int:
        with self._lock:
            return len(self._sets.get(key, set()))

    def eval(self, _script: str, numkeys: int, *args) -> int:
        # Implements SLIDING_WINDOW_LUA atomically
        assert numkeys == 1
        key = str(args[0])
        now = float(args[1])
        window = float(args[2])
        limit = int(args[3])
        member = str(args[4])

        with self._lock:
            items = self._zsets.setdefault(key, [])
            cutoff = now - window
            items[:] = [(score, m) for score, m in items if score > cutoff]
            if len(items) >= limit:
                return 0
            items.append((now, member))
            return 1


class LocalCursor:
    def __init__(self, conn: sqlite3.Connection, dict_rows: bool = True) -> None:
        self._conn = conn
        self._cur = conn.cursor()
        self._dict_rows = dict_rows
        self._last_cols: list[str] = []

    def execute(self, query: str, params: tuple | list = ()) -> "LocalCursor":
        q = query.strip()
        if q.upper().startswith("REFRESH MATERIALIZED VIEW"):
            return self

        # Translate PostgreSQL constructs for SQLite execution
        q = re.sub(r"::NUMERIC", " * 1.0", q, flags=re.IGNORECASE)
        q = q.replace("%s", "?")

        converted_params = []
        for p in params:
            if isinstance(p, Decimal):
                converted_params.append(format(p, "f"))
            elif isinstance(p, date):
                converted_params.append(p.isoformat())
            else:
                converted_params.append(p)

        self._cur.execute(q, tuple(converted_params))
        if self._cur.description:
            self._last_cols = [desc[0] for desc in self._cur.description]
        else:
            self._last_cols = []
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        if self._dict_rows:
            return self._normalize_dict_row(dict(zip(self._last_cols, row)))
        return row

    def fetchall(self):
        rows = self._cur.fetchall()
        if self._dict_rows:
            return [self._normalize_dict_row(dict(zip(self._last_cols, r))) for r in rows]
        return rows

    @staticmethod
    def _normalize_dict_row(row: dict) -> dict:
        for col in ("spend", "revenue"):
            if col in row and row[col] is not None:
                row[col] = f"{Decimal(str(row[col])):.4f}"
        return row

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._cur.close()


class LocalConnectionWrapper:
    def __init__(self, conn: sqlite3.Connection, lock: threading.RLock) -> None:
        self._conn = conn
        self._lock = lock

    def cursor(self, row_factory=None):
        return LocalCursor(self._conn, dict_rows=row_factory is not None)

    def commit(self) -> None:
        self._conn.commit()


class LocalConnectionPool:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    def open(self) -> None:
        with self._lock:
            if self._conn is not None:
                return
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._init_schema_and_seed(conn)
            self._conn = conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @contextmanager
    def connection(self):
        if self._conn is None:
            self.open()
        with self._lock:
            yield LocalConnectionWrapper(self._conn, self._lock)

    def _init_schema_and_seed(self, conn: sqlite3.Connection) -> None:
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE advertisers (
                advertiser_id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_name TEXT NOT NULL,
                industry TEXT NOT NULL,
                region TEXT NOT NULL,
                key_hash TEXT UNIQUE NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE campaigns (
                campaign_id INTEGER PRIMARY KEY AUTOINCREMENT,
                advertiser_id INTEGER NOT NULL REFERENCES advertisers(advertiser_id),
                campaign_name TEXT NOT NULL,
                channel TEXT NOT NULL CHECK (channel IN ('Search', 'Display', 'YouTube', 'Shopping')),
                experiment_group TEXT NOT NULL DEFAULT 'control' CHECK (experiment_group IN ('control', 'treatment')),
                status TEXT NOT NULL DEFAULT 'active'
            );

            CREATE TABLE ad_events_raw (
                event_id TEXT NOT NULL,
                advertiser_id INTEGER NOT NULL REFERENCES advertisers(advertiser_id),
                campaign_id INTEGER NOT NULL,
                metric_date TEXT NOT NULL,
                impressions INTEGER NOT NULL CHECK (impressions >= 0),
                clicks INTEGER NOT NULL CHECK (clicks >= 0 AND clicks <= impressions),
                conversions INTEGER NOT NULL CHECK (conversions >= 0 AND conversions <= clicks),
                spend REAL NOT NULL CHECK (spend >= 0),
                revenue REAL NOT NULL CHECK (revenue >= 0),
                ingested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (event_id, metric_date)
            );

            CREATE VIEW mv_advertiser_kpi_summary AS
            SELECT
                e.advertiser_id,
                c.channel,
                c.experiment_group,
                SUM(e.impressions) AS total_impressions,
                SUM(e.clicks) AS total_clicks,
                SUM(e.conversions) AS total_conversions,
                ROUND(SUM(e.spend), 4) AS total_spend,
                ROUND(SUM(e.revenue), 4) AS total_revenue
            FROM ad_events_raw e
            JOIN campaigns c ON c.campaign_id = e.campaign_id AND c.advertiser_id = e.advertiser_id
            GROUP BY e.advertiser_id, c.channel, c.experiment_group;
            """
        )

        # Seed realistic multi-channel partner data for Acme Global Retail
        key_hash = _hash_key(DEMO_RAW_API_KEY)
        cur.execute(
            "INSERT INTO advertisers (account_name, industry, region, key_hash) VALUES (?, ?, ?, ?)",
            ("Acme Global Retail", "E-Commerce", "APAC", key_hash),
        )
        adv_id = cur.lastrowid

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
        cmap: dict[tuple[str, str], int] = {}
        for name, ch, grp in campaigns:
            cur.execute(
                "INSERT INTO campaigns (advertiser_id, campaign_name, channel, experiment_group) VALUES (?, ?, ?, ?)",
                (adv_id, name, ch, grp),
            )
            cmap[(ch, grp)] = cur.lastrowid

        rng = random.Random(42)
        base_date = date(2026, 1, 10)
        rows = []

        # Balanced 50/50 paired splits for Search (sig lift), Display (inconclusive), Shopping (sig lift)
        paired_specs = [
            ("Search", 360, (900, 2800), (0.048, 0.068), (0.085, 0.098), (0.106, 0.122), (0.65, 1.20), (42.0, 68.0)),
            ("Display", 140, (1800, 4800), (0.010, 0.018), (0.040, 0.044), (0.041, 0.045), (0.30, 0.55), (30.0, 48.0)),
            ("Shopping", 110, (700, 2100), (0.038, 0.055), (0.095, 0.108), (0.116, 0.132), (0.55, 0.95), (52.0, 82.0)),
        ]
        for ch, pair_count, impr_rng, ctr_rng, ctrl_cvr_rng, treat_cvr_rng, cpc_rng, aov_rng in paired_specs:
            for _ in range(pair_count):
                dt = (base_date + timedelta(days=rng.randint(0, 320))).isoformat()
                base_impr = rng.randint(*impr_rng)
                for grp, cvr_rng in (("control", ctrl_cvr_rng), ("treatment", treat_cvr_rng)):
                    impr = max(100, base_impr + rng.randint(-12, 12))
                    clicks = int(impr * rng.uniform(*ctr_rng))
                    conversions = int(clicks * rng.uniform(*cvr_rng))
                    spend = round(clicks * rng.uniform(*cpc_rng), 4)
                    revenue = round(conversions * rng.uniform(*aov_rng), 4)
                    rows.append((f"evt_{uuid.uuid4().hex[:24]}", adv_id, cmap[(ch, grp)], dt, impr, clicks, conversions, spend, revenue))

        # Intentional 65/35 SRM anomaly on YouTube to demonstrate automatic quarantine
        for _ in range(540):
            dt = (base_date + timedelta(days=rng.randint(0, 320))).isoformat()
            grp = "control" if rng.random() < 0.65 else "treatment"
            impr = rng.randint(2500, 7500)
            clicks = int(impr * rng.uniform(0.012, 0.024))
            conversions = int(clicks * rng.uniform(0.032, 0.048))
            spend = round(clicks * rng.uniform(0.35, 0.75), 4)
            revenue = round(conversions * rng.uniform(34.0, 58.0), 4)
            rows.append((f"evt_{uuid.uuid4().hex[:24]}", adv_id, cmap[("YouTube", grp)], dt, impr, clicks, conversions, spend, revenue))

        cur.executemany(
            """
            INSERT INTO ad_events_raw (
                event_id, advertiser_id, campaign_id, metric_date,
                impressions, clicks, conversions, spend, revenue
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
