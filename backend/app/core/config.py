# backend/app/core/config.py
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql://ads_user:ads_pass@postgres:5432/ads_analytics"
    redis_url: str = "redis://redis:6379/0"
    api_key_pepper: str = "replace-with-32-byte-secret-in-prod"
    rate_limit_per_min: int = 120
    cache_ttl_seconds: int = 60
    mv_refresh_debounce_seconds: float = 10.0
    async_mv_refresh: bool = False
    local_dev_mode: bool = False


settings = Settings()
