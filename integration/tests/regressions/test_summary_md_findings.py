"""Regression coverage for the named findings in `summary.md` that
aren't naturally pinned in their phase-appropriate suite.

Each test references its summary.md section and pins current behavior.
A test changing from `xfail` to `pass` (or vice versa) means the
underlying bug has been fixed or surfaced and summary.md should be
updated."""
from __future__ import annotations

import pytest


@pytest.mark.regression
def test_duplicate_purge_table_objects_in_source():
    """summary.md §1 #1: `purge_table_objects` is defined twice in
    catalog.py. The second silently shadows the first. Dead code from
    an incomplete refactor.

    We can't grep the *deployed* source from inside the runner, but we
    can read it via the bind-mount that's wired for the v3 shim."""
    import pathlib

    src = pathlib.Path("/workspace/src/duckicelake/catalog.py").read_text()
    occurrences = src.count("def purge_table_objects(")
    if occurrences == 1:
        return  # bug fixed; nothing to assert
    assert occurrences == 2, (
        f"Expected 2 (duplicate bug pin) or 1 (fixed); got {occurrences}. "
        "Update summary.md if the duplicate has been collapsed."
    )


@pytest.mark.regression
def test_data_inlining_disabled_in_proxy_attach():
    """summary.md §6: the proxy *silently* sets `DATA_INLINING_ROW_LIMIT 0`
    on its DuckLake ATTACH because DuckLake's default inlining behavior
    is incompatible with the proxy's Iceberg projection. Adopters of
    DuckLake-direct writers must mirror this knob.

    Pin that the source still does it."""
    import pathlib

    src = pathlib.Path("/workspace/src/duckicelake/catalog.py").read_text()
    assert "DATA_INLINING_ROW_LIMIT 0" in src, (
        "summary.md says the proxy sets `DATA_INLINING_ROW_LIMIT 0` on "
        "its ATTACH to avoid the inlining sharp edge. If this string is "
        "no longer in catalog.py, the default behavior changed and "
        "summary.md needs updating."
    )


@pytest.mark.regression
def test_pyiceberg_version_pin_held():
    """summary.md and PLAN.md both pin PyIceberg to `==0.11.*` because
    the v3 shim monkey-patches private symbols. If the runner image
    has bumped to a different range, the shim is at risk."""
    import pyiceberg
    major, minor, *_ = pyiceberg.__version__.split(".")
    assert (major, minor) == ("0", "11"), (
        f"PyIceberg version drifted to {pyiceberg.__version__}; the v3 "
        "shim's monkey-patches target private symbols whose locations "
        "are not stable across minor versions. Re-verify the shim."
    )


@pytest.mark.regression
def test_admin_compact_endpoint_exists():
    """summary.md notes compact is an admin endpoint that exists today.
    Make sure the OpenAPI doc still advertises it."""
    import os
    import httpx

    with httpx.Client() as c:
        r = c.get(f"{os.environ['PROXY_URL']}/openapi.json")
    paths = r.json()["paths"]
    matches = [p for p in paths if "admin" in p and "compact" in p]
    assert matches, f"admin/.../compact missing from OpenAPI paths"


@pytest.mark.regression
def test_listen_notify_trigger_installed():
    """summary.md describes the eager-materialise path via PG
    LISTEN/NOTIFY on `ducklake_snapshot`. The proxy installs an AFTER
    INSERT trigger at startup. Verify it exists in PG."""
    from _lib.state import pg_connect

    with pg_connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM pg_trigger "
            "WHERE NOT tgisinternal AND tgname LIKE '%duckicelake%'"
        )
        count = cur.fetchone()[0]
    if count == 0:
        # Listener may be disabled via DUCKICELAKE_DISABLE_NOTIFY=1.
        # In CI it's enabled; pin that.
        pytest.fail("No duckicelake-named trigger installed on ducklake_snapshot")


@pytest.mark.regression
def test_no_void_partition_transform():
    """summary.md (and README) says void transform → 501. We have a
    surface test for this. This regression test confirms it's still
    documented in MISSING.md."""
    import pathlib

    missing = pathlib.Path("/workspace/MISSING.md")
    if not missing.exists():
        pytest.skip("MISSING.md not bind-mounted in this layout")
    text = missing.read_text()
    assert "void" in text.lower(), (
        "MISSING.md no longer mentions `void` transform — has it been "
        "implemented? Update summary.md."
    )
