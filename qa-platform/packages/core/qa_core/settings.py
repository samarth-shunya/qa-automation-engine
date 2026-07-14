"""Central settings, env-driven. Identical config object across all services."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # database
    database_url: str = "postgresql+psycopg://qa:qa@postgres:5432/qa"

    # redis (broker + result backend + pub/sub)
    redis_url: str = "redis://redis:6379/0"

    # object storage (MinIO local, GCS/S3 prod — S3-compatible API)
    s3_endpoint_url: str | None = "http://minio:9000"
    # Public URL used in presigned URLs returned to the browser.
    # Must differ from s3_endpoint_url when MinIO runs inside Docker
    # (browser can't reach the Docker-internal hostname).
    s3_public_url: str | None = None
    s3_region: str = "us-east-1"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "qa-platform"
    s3_presign_ttl_seconds: int = 900  # 15 min

    # mobsf
    mobsf_url: str = "http://mobsf:8000"
    mobsf_api_key: str = ""

    # gemini
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-lite-latest"

    # limits
    max_apk_mb: int = 300
    jadx_timeout_s: int = 120
    jadx_mem_mb: int = 512
    mobsf_timeout_s: int = 90


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
