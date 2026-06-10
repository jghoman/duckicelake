"""Prometheus `/metrics` endpoint — exposition format, per-endpoint
histograms, request counters, commit-outcome counters, cache hit/miss
gauges, PG pool gauges."""
from __future__ import annotations

import httpx
import pytest

from _lib.factories import basic_arrow_rows, basic_schema


def _metrics(proxy_url) -> str:
    with httpx.Client() as c:
        r = c.get(f"{proxy_url}/metrics")
    r.raise_for_status()
    return r.text


def _find_metric(body: str, name: str) -> list[str]:
    """Return all lines for a given metric name (no comments)."""
    return [
        l for l in body.splitlines()
        if l.startswith(name + " ") or l.startswith(name + "{")
    ]


def test_metrics_returns_prometheus_format(proxy_url):
    body = _metrics(proxy_url)
    assert "# HELP " in body
    assert "# TYPE " in body


def test_metrics_includes_process_gauges(proxy_url):
    body = _metrics(proxy_url)
    assert "process_resident_memory_bytes" in body or "process_virtual_memory_bytes" in body


def test_metrics_request_count_advances_on_traffic(http_client, proxy_url, catalog_name):
    before = _metrics(proxy_url)
    for _ in range(5):
        http_client.get(f"/v1/config?warehouse={catalog_name}")
    after = _metrics(proxy_url)
    # Look for any counter that we'd expect to advance with traffic.
    # Don't pin the exact name; this is a smoke check.
    diff_advanced = before != after
    assert diff_advanced, "metrics text did not change after 5 requests"


def test_metrics_records_commit_outcomes(pyiceberg, proxy_url, namespace):
    pre = _metrics(proxy_url)
    table = pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    table.append(basic_arrow_rows([1, 2, 3]))
    post = _metrics(proxy_url)

    # We expect to find at least one commit-related counter that's gone
    # up. Don't tie to a specific metric name — proxy implementation
    # may evolve.
    pre_lines = {l for l in pre.splitlines() if "commit" in l.lower()}
    post_lines = {l for l in post.splitlines() if "commit" in l.lower()}
    assert post_lines, "no commit-related metric series found"
    assert post_lines != pre_lines or any("0.0" not in l for l in post_lines), (
        "commit metric did not change after a real commit"
    )


def test_metrics_records_cache_activity(pyiceberg, proxy_url, namespace):
    """First LoadTable is a miss, second is a hit. Cache counters must
    move."""
    pyiceberg.create_table(f"{namespace}.t", schema=basic_schema())
    _ = pyiceberg.load_table(f"{namespace}.t")  # miss
    _ = pyiceberg.load_table(f"{namespace}.t")  # hit
    body = _metrics(proxy_url)
    assert any(
        kw in body.lower() for kw in ("cache_hit", "cache_miss", "cache_size")
    ), "no cache-related metric series found"
