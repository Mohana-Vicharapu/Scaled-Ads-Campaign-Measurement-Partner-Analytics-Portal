# backend/app/core/db.py
from contextlib import contextmanager
from app.core.config import settings

if settings.local_dev_mode:
    from app.core.dev_shim import LocalConnectionPool, LocalRedisClient

    pool = LocalConnectionPool()
    redis_client = LocalRedisClient()

    @contextmanager
    def get_cursor(commit: bool = False):
        with pool.connection() as conn:
            with conn.cursor(row_factory=True) as cur:
                yield cur
                if commit:
                    conn.commit()
else:
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
    import redis

    pool = ConnectionPool(conninfo=settings.database_url, min_size=2, max_size=20, open=False)
    redis_client = redis.Redis.from_url(settings.redis_url, decode_responses=True)

    @contextmanager
    def get_cursor(commit: bool = False):
        with pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                yield cur
                if commit:
                    conn.commit()
