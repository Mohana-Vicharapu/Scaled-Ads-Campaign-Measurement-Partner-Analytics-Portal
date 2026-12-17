# scripts/maintain_partitions.py
from datetime import date
import os

import psycopg

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://ads_user:ads_pass@localhost:5432/ads_analytics")


def get_quarter_bounds(year: int, quarter: int) -> tuple[str, date, date]:
    start_month = (quarter - 1) * 3 + 1
    start_date = date(year, start_month, 1)
    if quarter == 4:
        end_date = date(year + 1, 1, 1)
    else:
        end_date = date(year, start_month + 3, 1)
    table_name = f"ad_events_{year}_q{quarter}"
    return table_name, start_date, end_date


def ensure_upcoming_partitions(quarters_ahead: int = 4) -> None:
    today = date.today()
    current_quarter = (today.month - 1) // 3 + 1
    year = today.year
    quarter = current_quarter

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM ad_events_default")
            spilled = cur.fetchone()[0]
            if spilled > 0:
                raise RuntimeError(
                    f"ad_events_default contains {spilled} rows. Migrate spilled rows before creating new partitions."
                )

            for _ in range(quarters_ahead + 1):
                table_name, start_dt, end_dt = get_quarter_bounds(year, quarter)
                cur.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {table_name}
                    PARTITION OF ad_events_raw
                    FOR VALUES FROM ('{start_dt.isoformat()}') TO ('{end_dt.isoformat()}');
                    """
                )
                print(f"Verified partition {table_name} [{start_dt} -> {end_dt})")

                quarter += 1
                if quarter > 4:
                    quarter = 1
                    year += 1
        conn.commit()


if __name__ == "__main__":
    ensure_upcoming_partitions(quarters_ahead=4)
