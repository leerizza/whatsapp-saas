"""Typed settings. Unsafe messaging configuration prevents startup (SECURITY, UAT-033)."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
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

    @field_validator("enable_production_send")
    @classmethod
    def production_send_is_disabled(cls, value: bool) -> bool:
        if value:
            raise ValueError("production sending is not available in this package")
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(item.strip() for item in value.split(",") if item.strip())
        return value

    @field_validator("cors_origins")
    @classmethod
    def no_wildcard_origin(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any("*" in origin for origin in value):
            raise ValueError("CORS origins must be explicit")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
