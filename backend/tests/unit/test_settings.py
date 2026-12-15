"""UAT-033: unsafe configuration must prevent startup."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

BASE = {
    "database_url": "postgresql+psycopg://app_api:hunter2@localhost/postgres",
    "supabase_jwt_issuer": "http://127.0.0.1:54321/auth/v1",
    "supabase_jwks_url": "http://127.0.0.1:54321/auth/v1/.well-known/jwks.json",
}


def test_mock_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MESSAGING_MODE", raising=False)
    assert Settings.model_validate(BASE).messaging_mode == "MOCK"


@pytest.mark.parametrize(
    "unsafe",
    [
        {"messaging_mode": "PRODUCTION"},
        {"messaging_mode": "LIVE"},
        {"messaging_mode": ""},
        {"enable_production_send": "true"},
        {"cors_origins": "*"},
    ],
)
def test_unsafe_configuration_is_refused(unsafe: dict[str, str]) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate({**BASE, **unsafe})
    assert "hunter2" not in str(error.value)


def test_environment_variables_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in BASE.items():
        monkeypatch.setenv(name.upper(), value)
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173, http://127.0.0.1:5173")
    settings = Settings()
    assert settings.cors_origins == ("http://localhost:5173", "http://127.0.0.1:5173")
    assert "hunter2" not in repr(settings)
