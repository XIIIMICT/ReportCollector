import json
from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ReportCollector API"
    log_file: str = "logs/reportcollector.log"
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    postgres_user: str | None = None
    postgres_password: str | None = None
    postgres_db: str | None = None
    postgres_host: str | None = None
    postgres_port: int | None = None
    postgres_schema: str | None = None
    # The external corporate dictionaries of «Логистика». Production uses the
    # real `dict` schema; the tests point at their own schema so they never
    # create or modify the external tables.
    logistics_dict_schema: str = Field(default="dict", validation_alias="LOGISTICS_DICT_SCHEMA")
    # «Логистика» reads USD rates from the corporate `raw` dump; tests point it
    # at their own schema so they never touch the operator's tables.
    logistics_raw_schema: str = Field(default="raw", validation_alias="LOGISTICS_RAW_SCHEMA")
    # The external corporate dictionaries of «Мэппинги». Defaults to the same
    # `dict` schema; tests point at their own schema so they never modify it.
    mappings_dict_schema: str = Field(default="dict", validation_alias="MAPPINGS_DICT_SCHEMA")
    database_pool_size: int = Field(default=10, validation_alias="DATABASE_POOL_SIZE", ge=1)
    database_max_overflow: int = Field(default=10, validation_alias="DATABASE_MAX_OVERFLOW", ge=0)
    database_pool_timeout_seconds: float = Field(default=10.0, validation_alias="DATABASE_POOL_TIMEOUT_SECONDS", gt=0)
    database_pool_recycle_seconds: int = Field(default=1800, validation_alias="DATABASE_POOL_RECYCLE_SECONDS", ge=-1)
    database_statement_timeout_ms: int = Field(default=60_000, validation_alias="DATABASE_STATEMENT_TIMEOUT_MS", gt=0)
    database_lock_timeout_ms: int = Field(default=30_000, validation_alias="DATABASE_LOCK_TIMEOUT_MS", gt=0)
    export_worker_concurrency: int = Field(default=1, validation_alias="EXPORT_WORKER_CONCURRENCY", ge=1, le=8)
    import_worker_concurrency: int = Field(default=1, validation_alias="IMPORT_WORKER_CONCURRENCY", ge=1, le=4)
    valkey_url: str = Field(default="redis://127.0.0.1:6379/0", validation_alias="VALKEY_URL")
    keycloak_enabled: bool = Field(default=False, validation_alias="KEYCLOAK_ENABLED")
    auth_secret: str = ""
    auth_seed_admin_email: str | None = None
    auth_seed_admin_password: str | None = None
    auth_identity_ttl: int = Field(default=60, validation_alias="AUTH_IDENTITY_TTL")
    renovation_import_max_bytes: int = Field(
        default=256 * 1024 * 1024,
        validation_alias="RENOVATION_IMPORT_MAX_BYTES",
        gt=0,
    )
    renovation_upload_timeout_seconds: float = Field(
        default=300.0, validation_alias="RENOVATION_UPLOAD_TIMEOUT_SECONDS", gt=0
    )
    # Phase 9: per-category cap on preflight issue lists. Exact totals are still
    # returned, so truncating the JSON never hides how many issues a file has.
    renovation_import_issue_limit: int = Field(default=1000, validation_alias="RENOVATION_IMPORT_ISSUE_LIMIT", gt=0)
    # Number of trusted reverse proxies in front of the app. 0 (default) means
    # X-Forwarded-For is ignored and the rate limiter keys on the socket peer;
    # N>0 makes it take the client from the Nth-from-right XFF entry.
    trusted_proxy_hops: int = Field(default=0, validation_alias="TRUSTED_PROXY_HOPS")
    # Auth requests per client IP per minute. The production default stays 20;
    # isolated CI stacks raise it because every browser test signs in anew.
    auth_rate_limit_max: int = Field(default=20, validation_alias="AUTH_RATE_LIMIT_MAX", gt=0)
    # Defaults to local dev origins. In the compose stack the value is derived
    # from AUTH_APP_ORIGIN (the single source of the app host); here it matters
    # only when running the backend on the host outside compose.
    backend_cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5000", "http://127.0.0.1:5000"]
    )

    @model_validator(mode="after")
    def validate_settings(self) -> Settings:
        if self.database_url is None:
            missing = [
                name
                for name, value in {
                    "POSTGRES_USER": self.postgres_user,
                    "POSTGRES_PASSWORD": self.postgres_password,
                    "POSTGRES_DB": self.postgres_db,
                    "POSTGRES_HOST": self.postgres_host,
                    "POSTGRES_PORT": self.postgres_port,
                    "POSTGRES_SCHEMA": self.postgres_schema,
                }.items()
                if value is None or value == ""
            ]
            if missing:
                msg = f"Не заданы обязательные переменные: {', '.join(missing)}."
                raise ValueError(msg)
        if len(self.auth_secret) < 32:
            msg = "AUTH_SECRET должен содержать не менее 32 символов."
            raise ValueError(msg)
        if bool(self.auth_seed_admin_email) != bool(self.auth_seed_admin_password):
            msg = "AUTH_SEED_ADMIN_EMAIL и AUTH_SEED_ADMIN_PASSWORD должны задаваться вместе."
            raise ValueError(msg)
        return self

    @field_validator("backend_cors_origins", mode="before")
    @classmethod
    def parse_backend_cors_origins(cls, value: object) -> object:
        """
        Parse env/list input, then strip trailing slashes from every origin.

        The browser never sends a slash in Origin. Parsing first and normalizing
        afterwards keeps the comma-separated form consistent with the JSON form.
        """
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                try:
                    value = json.loads(stripped)
                except json.JSONDecodeError:
                    return value
            else:
                value = [origin.strip() for origin in stripped.split(",") if origin.strip()]
        if isinstance(value, (list, tuple)):
            return [str(origin).rstrip("/") for origin in value if str(origin).strip()]
        return value

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.database_url is not None:
            return self.database_url

        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()
