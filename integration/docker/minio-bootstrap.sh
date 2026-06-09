#!/bin/sh
# Wait for MinIO to be reachable, then create the bucket. Idempotent —
# safe to re-run on every `up`. Exits 0 once the bucket exists.
set -eu

MC=/usr/bin/mc
ALIAS=local
ENDPOINT="http://minio:9000"
ACCESS_KEY="${MINIO_ROOT_USER:-minioadmin}"
SECRET_KEY="${MINIO_ROOT_PASSWORD:-minioadmin}"
BUCKET="${MINIO_BUCKET:-lakehouse}"

echo "[minio-init] waiting for ${ENDPOINT}"
i=0
until "$MC" alias set "$ALIAS" "$ENDPOINT" "$ACCESS_KEY" "$SECRET_KEY" >/dev/null 2>&1; do
    i=$((i + 1))
    if [ "$i" -ge 60 ]; then
        echo "[minio-init] giving up after 60 attempts" >&2
        exit 1
    fi
    sleep 1
done

if "$MC" ls "$ALIAS/$BUCKET" >/dev/null 2>&1; then
    echo "[minio-init] bucket '$BUCKET' already exists"
else
    "$MC" mb "$ALIAS/$BUCKET"
    echo "[minio-init] created bucket '$BUCKET'"
fi
