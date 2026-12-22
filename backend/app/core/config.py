"""Typed settings. Unsafe messaging configuration prevents startup (SECURITY, UAT-033)."""

import re
from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    # hide_input_in_errors: a startup failure must not print a connection string.
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    app_env: Literal["local", "test", "staging", "production"] = "local"
    messaging_mode: Literal["MOCK", "META_TEST"] = "MOCK"
    enable_production_send: bool = False

    database_url: SecretStr
    supabase_jwt_issuer: str = Field(min_length=1)
    supabase_jwks_url: str = Field(min_length=1)
    supabase_jwt_audience: str = Field(default="authenticated", min_length=1)
    cors_origins: Annotated[tuple[str, ...], NoDecode] = ("http://localhost:5173",)

    # WhatsApp (Sprint 1). Server configuration only; tenants never supply tokens (D10).
    # The webhook secret and verify token are needed in both modes: MOCK webhooks are signed too.
    meta_app_secret: SecretStr | None = None
    meta_webhook_verify_token: SecretStr | None = None
    # No default: the Graph API version is verified against the official docs before use.
    meta_graph_api_version: str | None = None
    meta_test_waba_id: str | None = None
    meta_test_phone_number_id: str | None = None
    meta_test_access_token: SecretStr | None = None
    meta_test_recipient_allowlist: Annotated[tuple[str, ...], NoDecode] = ()
    # Who answers META_TEST calls (D25). KAPSO is Kapso's Meta-compatible proxy, used only for
    # the sandbox test send; the access token then holds the Kapso API key.
    meta_test_provider: Literal["META", "KAPSO"] = "META"
    # Key for the keyed hash of suppressed identifiers. Needed by the worker in every mode;
    # `make setup` generates one. Changing it orphans existing suppressions.
    suppression_hash_key: SecretStr | None = Field(default=None, min_length=32)

    # Private storage for uploaded contact files (FR-05, D23). Server configuration only:
    # the service key never leaves this process and no page ever receives a storage URL.
    supabase_url: str | None = None
    supabase_service_role_key: SecretStr | None = None
    import_bucket: str = Field(default="contact-imports", min_length=1)
    # 10 MiB and 30 days are the values TDD and SECURITY name (D23).
    import_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    import_retention_days: int = Field(default=30, ge=1)

    @field_validator("enable_production_send")
    @classmethod
    def production_send_is_disabled(cls, value: bool) -> bool:
        if value:
            raise ValueError("production sending is not available in this package")
        return value

    @field_validator("cors_origins", "meta_test_recipient_allowlist", mode="before")
    @classmethod
    def split_list(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(item.strip() for item in value.split(",") if item.strip())
        return value

    @field_validator("cors_origins")
    @classmethod
    def no_wildcard_origin(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any("*" in origin for origin in value):
            raise ValueError("CORS origins must be explicit")
        return value

    @field_validator(
        "meta_app_secret",
        "meta_webhook_verify_token",
        "meta_graph_api_version",
        "meta_test_waba_id",
        "meta_test_phone_number_id",
        "meta_test_access_token",
        "suppression_hash_key",
        "supabase_url",
        "supabase_service_role_key",
        mode="before",
    )
    @classmethod
    def empty_is_unset(cls, value: object) -> object:
        # An empty line in .env means "not configured", as in MOCK.
        return None if value == "" else value

    @field_validator("meta_test_recipient_allowlist")
    @classmethod
    def allowlist_is_e164(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not E164.fullmatch(number) for number in value):
            raise ValueError("allowlisted test recipients must be E.164 numbers")
        return value

    @field_validator("meta_graph_api_version")
    @classmethod
    def graph_version_format(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"v\d{1,3}\.\d", value):
            raise ValueError("META_GRAPH_API_VERSION must look like v00.0")
        return value

    @model_validator(mode="after")
    def meta_test_is_complete(self) -> Self:
        """META_TEST without every setting would fail later, mid-send. Refuse to start instead."""
        if self.messaging_mode == "META_TEST":
            required = {
                "META_APP_SECRET": self.meta_app_secret,
                "META_WEBHOOK_VERIFY_TOKEN": self.meta_webhook_verify_token,
                "META_GRAPH_API_VERSION": self.meta_graph_api_version,
                "META_TEST_WABA_ID": self.meta_test_waba_id,
                "META_TEST_PHONE_NUMBER_ID": self.meta_test_phone_number_id,
                "META_TEST_ACCESS_TOKEN": self.meta_test_access_token,
                "META_TEST_RECIPIENT_ALLOWLIST": self.meta_test_recipient_allowlist,
            }
            missing = sorted(name for name, value in required.items() if not value)
            if missing:
                raise ValueError(f"META_TEST needs {', '.join(missing)}")
        elif self.meta_test_provider != "META":
            raise ValueError("META_TEST_PROVIDER applies only when MESSAGING_MODE is META_TEST")
        return self


E164 = re.compile(r"\+[1-9]\d{6,14}")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
