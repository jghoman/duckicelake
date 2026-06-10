"""STS vended credentials — `X-Iceberg-Access-Delegation: vended-credentials`
triggers MinIO AssumeRole. Response config map carries
s3.access-key-id / s3.secret-access-key / s3.session-token /
s3.credentials-expiration."""
from __future__ import annotations

import httpx
import pytest

from _lib.factories import basic_schema


def _create_table(http_client, catalog_name, namespace, name="t"):
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json={
            "name": name,
            "schema": {
                "type": "struct", "schema-id": 0,
                "fields": [
                    {"id": 1, "name": "id", "type": "long", "required": True},
                ],
            },
        },
    ).raise_for_status()


def test_load_table_without_delegation_returns_root_creds(
    http_client, catalog_name, namespace
):
    """No vended-credentials header — proxy returns root MinIO creds in
    the config map."""
    _create_table(http_client, catalog_name, namespace)
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables/t")
    cfg = r.json()["config"]
    assert cfg["s3.access-key-id"] == "minioadmin"
    assert "s3.session-token" not in cfg or not cfg.get("s3.session-token")


def test_load_table_with_delegation_returns_session_creds(
    http_client, catalog_name, namespace
):
    _create_table(http_client, catalog_name, namespace)
    r = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        headers={"X-Iceberg-Access-Delegation": "vended-credentials"},
    )
    assert r.status_code == 200
    cfg = r.json()["config"]
    assert "s3.access-key-id" in cfg
    assert "s3.secret-access-key" in cfg
    assert "s3.session-token" in cfg
    assert cfg["s3.session-token"], "session-token must be non-empty"
    # Vended creds must differ from the root keys.
    assert cfg["s3.access-key-id"] != "minioadmin"


def test_vended_creds_carry_expiration(http_client, catalog_name, namespace):
    _create_table(http_client, catalog_name, namespace)
    r = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        headers={"X-Iceberg-Access-Delegation": "vended-credentials"},
    )
    cfg = r.json()["config"]
    assert "s3.credentials-expiration" in cfg or "s3.token-expires-at-ms" in cfg, (
        f"vended creds response carries no expiration: {cfg}"
    )


def test_vended_creds_work_for_actual_s3_access(http_client, catalog_name, namespace):
    """Use the vended creds to GET a real object — proves the STS policy
    actually permits what's documented (table data files + metadata
    prefix)."""
    _create_table(http_client, catalog_name, namespace)
    # First trigger metadata write so something exists in the table's
    # metadata/ prefix.
    fresh = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables/t")
    metadata_loc = fresh.json()["metadata-location"]

    r = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        headers={"X-Iceberg-Access-Delegation": "vended-credentials"},
    )
    cfg = r.json()["config"]

    import boto3
    from botocore.config import Config

    import os
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["MINIO_ENDPOINT"],
        region_name="us-east-1",
        aws_access_key_id=cfg["s3.access-key-id"],
        aws_secret_access_key=cfg["s3.secret-access-key"],
        aws_session_token=cfg["s3.session-token"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    # `metadata_loc` is `s3://bucket/key` — parse it.
    assert metadata_loc.startswith("s3://")
    _, _, rest = metadata_loc.partition("s3://")
    bucket, _, key = rest.partition("/")
    obj = s3.get_object(Bucket=bucket, Key=key)
    assert obj["ResponseMetadata"]["HTTPStatusCode"] == 200


@pytest.mark.regression
def test_vended_creds_currently_always_write_capable(http_client, catalog_name, namespace):
    """summary.md flags this: regardless of caller scope (read vs write),
    the proxy vends write-capable creds. Pin the current behavior so a
    future RBAC-at-vend-time fix surfaces."""
    _create_table(http_client, catalog_name, namespace)
    r = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        headers={"X-Iceberg-Access-Delegation": "vended-credentials"},
    )
    cfg = r.json()["config"]

    import boto3
    from botocore.config import Config
    import os
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["MINIO_ENDPOINT"],
        region_name="us-east-1",
        aws_access_key_id=cfg["s3.access-key-id"],
        aws_secret_access_key=cfg["s3.secret-access-key"],
        aws_session_token=cfg["s3.session-token"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    # Verify we can write under the table's data prefix — should NOT
    # be possible if the proxy were properly scoping reads vs writes.
    key = f"data/{namespace}/t/data/_test_write_capability.bin"
    s3.put_object(Bucket="lakehouse", Key=key, Body=b"vended creds wrote this")
    # Clean up so we don't leave the marker.
    s3.delete_object(Bucket="lakehouse", Key=key)


def test_unknown_delegation_header_ignored(http_client, catalog_name, namespace):
    """An unrecognized delegation mode should either be ignored (no
    vended creds) or 400 — not 500."""
    _create_table(http_client, catalog_name, namespace)
    r = http_client.get(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        headers={"X-Iceberg-Access-Delegation": "made-up-mode"},
    )
    assert 200 <= r.status_code < 500
    if r.status_code == 200:
        cfg = r.json()["config"]
        # Unknown mode → fallback to root creds (no session token).
        assert "s3.session-token" not in cfg or not cfg.get("s3.session-token")
