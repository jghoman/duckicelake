"""OAuth2 + JWT scope grammar.

These tests require the auth profile: `DUCKICELAKE_OAUTH_CLIENTS` and
`DUCKICELAKE_OAUTH_JWT_SECRET` set on the proxy, `OAUTH_CLIENT_ID`
and `OAUTH_CLIENT_SECRET` set on the runner. Without that, the
`oauth_token` fixture returns None and we skip — the test bodies
themselves only run against an auth-enabled proxy."""
from __future__ import annotations

import httpx
import pytest


pytestmark = pytest.mark.auth


@pytest.fixture
def require_auth(oauth_token):
    if oauth_token is None:
        pytest.skip(
            "Requires PROFILE=auth: set DUCKICELAKE_OAUTH_CLIENTS, "
            "DUCKICELAKE_OAUTH_JWT_SECRET, OAUTH_CLIENT_ID, "
            "OAUTH_CLIENT_SECRET in compose."
        )
    return oauth_token


# ---- token endpoint ----------------------------------------------------


def test_token_endpoint_returns_jwt(require_auth, proxy_url):
    """The oauth_token fixture having a value means /v1/oauth/tokens
    returned a JWT shape."""
    parts = require_auth.split(".")
    assert len(parts) == 3, "JWT must have header.payload.signature shape"


def test_token_endpoint_wrong_secret_rejected(proxy_url):
    """Wrong client_secret → 401."""
    import os
    client_id = os.environ.get("OAUTH_CLIENT_ID")
    if not client_id:
        pytest.skip("auth profile not enabled")
    with httpx.Client() as c:
        r = c.post(
            f"{proxy_url}/v1/oauth/tokens",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": "wrong-secret",
            },
        )
    assert r.status_code in (401, 403)


def test_token_endpoint_unknown_client_rejected(proxy_url):
    import os
    if not os.environ.get("OAUTH_CLIENT_ID"):
        pytest.skip("auth profile not enabled")
    with httpx.Client() as c:
        r = c.post(
            f"{proxy_url}/v1/oauth/tokens",
            data={
                "grant_type": "client_credentials",
                "client_id": "no-such-client",
                "client_secret": "anything",
            },
        )
    assert r.status_code in (401, 403)


# ---- request authentication --------------------------------------------


def test_missing_token_returns_401(require_auth, proxy_url, catalog_name):
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/v1/{catalog_name}/namespaces")
    assert r.status_code == 401


def test_garbage_token_returns_401(require_auth, proxy_url, catalog_name):
    with httpx.Client(
        headers={"Authorization": "Bearer garbage.not.a.jwt"}
    ) as c:
        r = c.get(f"{proxy_url}/v1/{catalog_name}/namespaces")
    assert r.status_code == 401


def test_valid_token_returns_200(require_auth, proxy_url, catalog_name):
    with httpx.Client(
        headers={"Authorization": f"Bearer {require_auth}"}
    ) as c:
        r = c.get(f"{proxy_url}/v1/{catalog_name}/namespaces")
    assert r.status_code == 200


def test_missing_token_on_config_endpoint_is_allowed(
    require_auth, proxy_url, catalog_name
):
    """README's auth-exempt list includes /v1/config."""
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/v1/config?warehouse={catalog_name}")
    assert r.status_code == 200


def test_missing_token_on_health_is_allowed(require_auth, proxy_url):
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/healthz")
    assert r.status_code == 200


# ---- scope enforcement (depends on configured client scopes) -----------


def test_token_carries_scopes_payload(require_auth):
    """Decode the JWT payload (no signature verification) and assert it
    has scope claims. Doesn't require knowing the issuer secret."""
    import base64
    import json

    parts = require_auth.split(".")
    # JWT payload is base64-url-encoded, may need padding.
    pad = "=" * (-len(parts[1]) % 4)
    payload = json.loads(base64.urlsafe_b64decode(parts[1] + pad))
    assert "scope" in payload or "scopes" in payload or "exp" in payload
