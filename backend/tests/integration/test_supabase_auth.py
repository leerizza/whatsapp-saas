"""UAT-001 with real Supabase tokens: sign-up, confirmation, sign-in and revoked membership."""

import html
import re
import time
from collections.abc import Iterator
from uuid import uuid4

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.integration.conftest import Urls, required

PASSWORD = f"Uji-{uuid4()}"
WORKSPACE = {"name": "Toko", "category": "retail", "timezone": "Asia/Jakarta"}


@pytest.fixture
def auth() -> Iterator[httpx.Client]:
    headers = {"apikey": required("VITE_SUPABASE_PUBLISHABLE_KEY")}
    with httpx.Client(base_url=required("VITE_SUPABASE_URL"), headers=headers) as client:
        yield client


@pytest.fixture
def api(urls: Urls) -> Iterator[TestClient]:
    settings = Settings.model_validate(
        {
            "database_url": urls.api,
            "supabase_jwt_issuer": required("SUPABASE_JWT_ISSUER"),
            "supabase_jwks_url": required("SUPABASE_JWKS_URL"),
        }
    )
    with TestClient(create_app(settings)) as client:
        yield client


def confirmation_link(email: str) -> str:
    """Reads the locally captured message (Mailpit). Nothing is sent outside this machine."""
    mailbox = required("LOCAL_MAILBOX_URL")
    for _ in range(50):
        found = httpx.get(f"{mailbox}/api/v1/search", params={"query": f"to:{email}"}).json()
        if found["messages"]:
            message = httpx.get(f"{mailbox}/api/v1/message/{found['messages'][0]['ID']}").json()
            links = re.findall(r'href="([^"]+/verify\?[^"]+)"', message["HTML"])
            assert links, "confirmation link not found in the message"
            return html.unescape(links[0])
        time.sleep(0.2)
    raise AssertionError("confirmation message did not arrive")


def sign_in(auth: httpx.Client, email: str) -> httpx.Response:
    return auth.post(
        "/auth/v1/token",
        params={"grant_type": "password"},
        json={"email": email, "password": PASSWORD},
    )


def new_user(auth: httpx.Client, name: str) -> tuple[str, dict[str, str]]:
    email = f"{name}-{uuid4().hex[:10]}@example.com"
    signed_up = auth.post("/auth/v1/signup", json={"email": email, "password": PASSWORD})
    assert signed_up.status_code == 200, signed_up.text
    assert "access_token" not in signed_up.json(), "email confirmation must be enabled (D3)"
    assert sign_in(auth, email).status_code == 400
    assert httpx.get(confirmation_link(email), follow_redirects=False).status_code in (302, 303)
    session = sign_in(auth, email)
    assert session.status_code == 200, session.text
    token: str = session.json()["access_token"]
    assert jwt.get_unverified_header(token)["alg"] == "ES256", "local signing keys (D5)"
    return email, {"Authorization": f"Bearer {token}"}


def test_real_session_and_revoked_member(auth: httpx.Client, api: TestClient) -> None:
    _, owner = new_user(auth, "owner")
    email, member = new_user(auth, "member")
    assert api.get("/api/v1/me", headers=member).json()["email"] == email
    tampered = {"Authorization": member["Authorization"][:-8] + "AAAAAAAA"}
    assert api.get("/api/v1/me", headers=tampered).status_code == 401

    workspace = api.post("/api/v1/workspaces", headers=owner, json=WORKSPACE).json()
    url, context = f"/api/v1/workspaces/{workspace['id']}", {"X-Workspace-ID": workspace["id"]}
    invitation = api.post(
        f"{url}/members",
        headers={**owner, **context, "Idempotency-Key": uuid4().hex},
        json={"email": email, "role": "ADMIN"},
    ).json()
    accepted = api.post(f"/api/v1/me/invitations/{invitation['id']}/accept", headers=member)
    assert accepted.status_code == 200
    assert api.get(url, headers={**member, **context}).status_code == 200

    member_id = api.get("/api/v1/me", headers=member).json()["user_id"]
    revoked = api.patch(
        f"{url}/members/{member_id}", headers={**owner, **context}, json={"status": "REVOKED"}
    )
    assert revoked.status_code == 200
    assert api.get(url, headers={**member, **context}).status_code == 404


def test_data_api_does_not_expose_the_app_schema(auth: httpx.Client) -> None:
    _, session = new_user(auth, "curious")
    for headers in (session, {}):
        response = auth.get(
            "/rest/v1/tenants", headers={**headers, "Accept-Profile": "app"}, params={"select": "*"}
        )
        assert response.status_code in (401, 403, 404, 406)
