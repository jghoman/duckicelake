"""Table CRUD surface: create / load / head / list / drop / rename.

Schema bodies use the minimal valid Iceberg shape. Commit-action
coverage (append, overwrite, partition spec evolution, ...) lives in
the `commit_actions/` suite — this file checks just the CRUD surface.
"""
from __future__ import annotations

import secrets


def _table_body(name: str, *, fields: list[dict] | None = None) -> dict:
    fields = fields or [
        {"id": 1, "name": "id", "type": "int", "required": True},
        {"id": 2, "name": "v", "type": "string", "required": False},
    ]
    return {
        "name": name,
        "schema": {
            "type": "struct",
            "schema-id": 0,
            "fields": fields,
        },
    }


def test_list_tables_empty(http_client, catalog_name, namespace):
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables")
    assert r.status_code == 200
    assert r.json() == {"identifiers": []}


def test_create_table_minimal(http_client, catalog_name, namespace):
    r = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("t"),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["metadata"]["table-uuid"]
    assert body["metadata-location"].endswith(".metadata.json")


def test_head_table_exists(http_client, catalog_name, namespace):
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("t"),
    )
    r = http_client.head(f"/v1/{catalog_name}/namespaces/{namespace}/tables/t")
    assert r.status_code in (200, 204)


def test_head_table_missing(http_client, catalog_name, namespace):
    r = http_client.head(f"/v1/{catalog_name}/namespaces/{namespace}/tables/no_such")
    assert r.status_code == 404


def test_load_table_matches_create(http_client, catalog_name, namespace):
    create = http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("t"),
    )
    create.raise_for_status()
    loaded = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables/t")
    assert loaded.status_code == 200
    assert loaded.json()["metadata"]["table-uuid"] == create.json()["metadata"]["table-uuid"]


def test_list_tables_after_create(http_client, catalog_name, namespace):
    for n in ("a", "b", "c"):
        http_client.post(
            f"/v1/{catalog_name}/namespaces/{namespace}/tables",
            json=_table_body(n),
        )
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables")
    assert r.status_code == 200
    names = sorted(ident["name"] for ident in r.json()["identifiers"])
    assert names == ["a", "b", "c"]


def test_drop_table_without_purge(http_client, catalog_name, namespace):
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("t"),
    )
    r = http_client.delete(f"/v1/{catalog_name}/namespaces/{namespace}/tables/t")
    assert r.status_code in (200, 204)
    assert http_client.head(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t"
    ).status_code == 404


def test_drop_table_with_purge_clears_s3(http_client, catalog_name, namespace, s3_bucket):
    from _lib.state import s3_client

    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("t"),
    ).raise_for_status()

    prefix = f"data/{namespace}/t/"
    s3 = s3_client()
    pre = s3.list_objects_v2(Bucket=s3_bucket, Prefix=prefix).get("Contents", [])
    assert pre, f"expected metadata under {prefix} after create, found none"

    r = http_client.delete(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/t",
        params={"purgeRequested": "true"},
    )
    assert r.status_code in (200, 204), r.text
    post = s3.list_objects_v2(Bucket=s3_bucket, Prefix=prefix).get("Contents", [])
    assert not post, f"purge left {len(post)} objects under {prefix}"


def test_rename_table_same_namespace(http_client, catalog_name, namespace):
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body("orig"),
    ).raise_for_status()

    r = http_client.post(
        f"/v1/{catalog_name}/tables/rename",
        json={
            "source": {"namespace": [namespace], "name": "orig"},
            "destination": {"namespace": [namespace], "name": "renamed"},
        },
    )
    assert r.status_code in (200, 204), r.text

    assert http_client.head(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/orig"
    ).status_code == 404
    assert http_client.head(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables/renamed"
    ).status_code in (200, 204)


def test_create_table_with_random_name_uniqueness(
    http_client, catalog_name, namespace
):
    # Two distinct random names land as two distinct tables. Guards
    # against any name-truncation / collision in the proxy's identifier
    # handling.
    a = "t_" + secrets.token_hex(4)
    b = "t_" + secrets.token_hex(4)
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body(a),
    ).raise_for_status()
    http_client.post(
        f"/v1/{catalog_name}/namespaces/{namespace}/tables",
        json=_table_body(b),
    ).raise_for_status()
    r = http_client.get(f"/v1/{catalog_name}/namespaces/{namespace}/tables")
    names = {ident["name"] for ident in r.json()["identifiers"]}
    assert {a, b}.issubset(names)
