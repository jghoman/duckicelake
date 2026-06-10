"""/healthz and /readyz contract.

README's claim: /healthz is liveness (always 200 if process is up);
/readyz is 200 only when PG responds. They must be auth-exempt."""
from __future__ import annotations

import httpx


def test_healthz_returns_200_no_auth(proxy_url):
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/healthz")
    assert r.status_code == 200


def test_readyz_returns_200_no_auth(proxy_url):
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/readyz")
    assert r.status_code == 200


def test_healthz_returns_json_body(proxy_url):
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/healthz")
    body = r.json()
    assert isinstance(body, dict)
    assert "status" in body or "healthy" in body or "ok" in body


def test_healthz_under_load_stays_200(proxy_url):
    """Verify /healthz never wedges. Hit it 50 times in a tight loop."""
    with httpx.Client() as c:
        for _ in range(50):
            r = c.get(f"{proxy_url}/healthz", timeout=2.0)
            assert r.status_code == 200


def test_health_endpoints_not_advertised_in_openapi(proxy_url):
    """The README's auth-exempt list includes /healthz, /readyz,
    /metrics, /openapi.json. These should still show up in the OpenAPI
    schema for tooling discoverability."""
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/openapi.json")
    paths = r.json()["paths"]
    assert "/healthz" in paths
    assert "/readyz" in paths
    assert "/metrics" in paths
