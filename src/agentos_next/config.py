from functools import lru_cache

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGENTOS_", env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+asyncpg://agentos_app:agentos_app@localhost:5432/agentos"
    migration_database_url: str = "postgresql+asyncpg://agentos:agentos@localhost:5432/agentos"
    jwt_issuer: str = "https://agentos.local"
    jwt_audience: str = "agentos-api"
    jwt_algorithm: str = "HS256"
    jwt_signing_key: str = Field(default="development-only-change-me", repr=False)
    policy_version: str = "m0-policy@1"
    opa_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8181")
    opa_fail_open: bool = False
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = Field(default="agentos", repr=False)
    minio_secret_key: str = Field(default="agentos-dev-secret", repr=False)
    minio_secure: bool = False
    minio_bucket: str = "agentos-artifacts"


@lru_cache
def get_settings() -> Settings:
    return Settings()
