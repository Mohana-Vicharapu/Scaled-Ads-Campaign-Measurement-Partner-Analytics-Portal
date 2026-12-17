# backend/app/workers/mv_refresher.py
import asyncio
import logging
import signal
import time

from app.core.config import settings
from app.core.db import get_cursor, pool, redis_client

logger = logging.getLogger("ads-portal.mv-refresher")

DIRTY_SET_KEY = "mv:kpi:dirty_advertisers"
REFRESH_LOCK_KEY = "mv:kpi:refresh_lock"
DEBOUNCE_SECONDS = float(getattr(settings, "mv_refresh_debounce_seconds", 10.0))
POLL_INTERVAL_SECONDS = 2.0


def invalidate_advertisers(advertiser_ids: list[str]) -> None:
    for adv_id in advertiser_ids:
        keys = list(redis_client.scan_iter(match=f"kpi:{adv_id}:*"))
        if keys:
            redis_client.delete(*keys)


def refresh_once() -> bool:
    dirty_ids = list(redis_client.smembers(DIRTY_SET_KEY))
    if not dirty_ids:
        return False

    # Coalesce concurrent worker ticks with a short-lived Redis lease
    acquired = redis_client.set(REFRESH_LOCK_KEY, "1", nx=True, px=60_000)
    if not acquired:
        return False

    started = time.perf_counter()
    try:
        with get_cursor(commit=True) as cur:
            cur.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_advertiser_kpi_summary")

        # Only remove IDs that were present before the refresh started
        redis_client.srem(DIRTY_SET_KEY, *dirty_ids)
        invalidate_advertisers(dirty_ids)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.info(
            "mv_refreshed advertisers=%s duration_ms=%s",
            len(dirty_ids),
            elapsed_ms,
        )
        return True
    finally:
        redis_client.delete(REFRESH_LOCK_KEY)


async def run_worker(stop_event: asyncio.Event) -> None:
    pool.open()
    logger.info("mv_refresher_started debounce_s=%s", DEBOUNCE_SECONDS)
    try:
        while not stop_event.is_set():
            dirty_count = redis_client.scard(DIRTY_SET_KEY)
            if dirty_count > 0:
                await asyncio.sleep(DEBOUNCE_SECONDS)
                await asyncio.to_thread(refresh_once)
            else:
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
    finally:
        pool.close()
        logger.info("mv_refresher_stopped")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop_event = asyncio.Event()
    loop = asyncio.new_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    try:
        loop.run_until_complete(run_worker(stop_event))
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        loop.close()


if __name__ == "__main__":
    main()
