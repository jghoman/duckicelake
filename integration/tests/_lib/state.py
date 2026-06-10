"""Per-test state helpers: ephemeral namespace creation + S3/PG admin handles.

The proxy is shared across tests in a session. To keep tests independent,
each test reserves its own randomly-named namespace via the `namespace`
fixture in conftest. Helpers here are the building blocks.
"""
from __future__ import annotations

import os
import secrets
import string

import boto3
from botocore.config import Config
import psycopg


_NS_ALPHABET = string.ascii_lowercase + string.digits


def random_namespace(prefix: str = "it") -> str:
    """Short alphanumeric namespace name, prefixed for grep-ability in PG."""
    suffix = "".join(secrets.choice(_NS_ALPHABET) for _ in range(8))
    return f"{prefix}_{suffix}"


def s3_client():
    """boto3 S3 client pointed at the in-stack MinIO."""
    return boto3.client(
        "s3",
        endpoint_url=os.environ["MINIO_ENDPOINT"],
        region_name="us-east-1",
        aws_access_key_id=os.environ["MINIO_ACCESS_KEY"],
        aws_secret_access_key=os.environ["MINIO_SECRET_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def pg_connect() -> psycopg.Connection:
    """Sync psycopg connection to the DuckLake metastore. Caller closes."""
    return psycopg.connect(
        host=os.environ["PG_HOST"],
        port=int(os.environ["PG_PORT"]),
        user=os.environ["PG_USER"],
        dbname=os.environ["PG_DATABASE"],
        autocommit=True,
    )


def purge_s3_prefix(bucket: str, prefix: str) -> int:
    """Best-effort delete every object under `prefix`. Returns count."""
    s3 = s3_client()
    deleted = 0
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if not keys:
            continue
        s3.delete_objects(Bucket=bucket, Delete={"Objects": keys})
        deleted += len(keys)
    return deleted
