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


META_TEST = {
    **BASE,
    "messaging_mode": "META_TEST",
    "meta_app_secret": "app-secret-value",
    "meta_webhook_verify_token": "verify-token-value",
    "meta_graph_api_version": "v99.0",
    "meta_test_waba_id": "waba-test",
    "meta_test_phone_number_id": "pn-test",
    "meta_test_access_token": "token-value-not-real",
    "meta_test_recipient_allowlist": "+6281200000001, +6281200000002",
}


def test_complete_meta_test_configuration_starts() -> None:
    settings = Settings.model_validate(META_TEST)
    assert settings.meta_test_recipient_allowlist == ("+6281200000001", "+6281200000002")
    for secret in ("app-secret-value", "verify-token-value", "token-value-not-real"):
        assert secret not in repr(settings)


@pytest.mark.parametrize(
    "name",
    [
        "meta_app_secret",
        "meta_webhook_verify_token",
        "meta_graph_api_version",
        "meta_test_waba_id",
        "meta_test_phone_number_id",
        "meta_test_access_token",
        "meta_test_recipient_allowlist",
    ],
)
def test_incomplete_meta_test_configuration_is_refused(name: str) -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate({**META_TEST, name: ""})
    assert name.upper() in str(error.value) or "META_GRAPH_API_VERSION" in str(error.value)
    for secret in ("app-secret-value", "verify-token-value", "token-value-not-real", "hunter2"):
        assert secret not in str(error.value)


@pytest.mark.parametrize(
    "bad",
    [
        {"meta_test_recipient_allowlist": "081200000001"},
        {"meta_test_recipient_allowlist": "+62 812 0000"},
        {"meta_graph_api_version": "latest"},
    ],
)
def test_malformed_meta_settings_are_refused(bad: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({**META_TEST, **bad})


def test_empty_meta_values_mean_unset_in_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "META_APP_SECRET",
        "META_WEBHOOK_VERIFY_TOKEN",
        "META_GRAPH_API_VERSION",
        "META_TEST_WABA_ID",
        "META_TEST_PHONE_NUMBER_ID",
        "META_TEST_ACCESS_TOKEN",
        "META_TEST_RECIPIENT_ALLOWLIST",
    ):
        monkeypatch.setenv(name, "")
    settings = Settings.model_validate(BASE)
    assert settings.meta_graph_api_version is None
    assert settings.meta_test_recipient_allowlist == ()


def test_kapso_is_a_meta_test_provider_only() -> None:
    """D25: the Kapso sandbox is chosen inside META_TEST, never in MOCK, and its key stays
    secret like a Meta token."""
    assert Settings.model_validate(META_TEST).meta_test_provider == "META"
    kapso = Settings.model_validate(
        {**META_TEST, "meta_test_provider": "KAPSO", "meta_test_access_token": "kapso-key-x"}
    )
    assert kapso.meta_test_provider == "KAPSO"
    assert "kapso-key-x" not in repr(kapso)
    with pytest.raises(ValidationError, match="only when MESSAGING_MODE is META_TEST"):
        Settings.model_validate({**BASE, "meta_test_provider": "KAPSO"})
    with pytest.raises(ValidationError):
        Settings.model_validate({**META_TEST, "meta_test_provider": "https://example.com"})


def test_compose_passes_every_messaging_setting_to_the_containers() -> None:
    """compose.yaml lists each variable by name, so a new setting left out of it silently
    falls back to its default inside the containers. META_TEST_PROVIDER was missed once:
    the containers then sent the Kapso key's requests to Meta's host (D25)."""
    from pathlib import Path

    compose = Path(__file__).resolve().parents[3] / "compose.yaml"
    if not compose.exists():
        pytest.skip("compose.yaml is not part of this checkout")
    content = compose.read_text()
    names = [
        name.upper()
        for name in Settings.model_fields
        if name.startswith(("meta_", "messaging_")) or name == "suppression_hash_key"
    ]
    missing = [name for name in names if f"{name}:" not in content]
    assert missing == []
