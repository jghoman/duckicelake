"""Ops endpoints: /healthz, /readyz, /metrics. These are not under
/v1/{prefix} and are auth-exempt per the README's "auth-exempt routes"
list. Always-on, always-public."""
from __future__ import annotations

import httpx
import pytest


def test_healthz_200(proxy_url):
    # Unauthenticated client on purpose — healthz must be reachable
    # without a bearer token even when the auth profile is enabled.
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/healthz")
    assert r.status_code == 200


def test_readyz_200(proxy_url):
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/readyz")
    assert r.status_code == 200


def test_metrics_prometheus_exposition(proxy_url):
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    # Standard prometheus_client exposition format: at least one
    # `# HELP` and one `# TYPE` line.
    assert "# HELP " in body
    assert "# TYPE " in body


def test_metrics_contains_duckicelake_series(proxy_url, http_client, catalog_name):
    # Issue a request so a per-endpoint histogram has at least one
    # observation, then look for known proxy series. Names are not
    # part of any public contract; this test pins them so silent
    # rename / removal shows up as a CI failure.
    http_client.get(f"/v1/config?warehouse={catalog_name}")
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/metrics")
    body = r.text
    assert "process_resident_memory_bytes" in body or "process_virtual_memory_bytes" in body
    # The duckicelake-specific series — at least one of these has to
    # exist or our observability story is broken.
    expected_any = [
        "duckicelake_",
        "http_request",
        "request_duration_seconds",
    ]
    assert any(needle in body for needle in expected_any), body[:2000]


def test_openapi_json_reachable(proxy_url):
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/openapi.json")
    assert r.status_code == 200
    spec = r.json()
    assert spec["openapi"].startswith("3.")
    # Smoke-check that the catalog endpoints exist in the spec.
    assert "/v1/config" in spec["paths"]
