#!/usr/bin/env bash
# Only the new 8 MiB tmpfs can be written. No existing database is mounted.
set -euo pipefail
cd "$(dirname "$0")/.."
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
musl-gcc -O2 -std=c11 -D_GNU_SOURCE -static -pthread -Isrc -o "$d/fault" \
    tests/state_storage_fault.c src/state_tree.c src/state_lmdb.c src/state_commitment.c \
    src/blake2b.c src/vendor/monocypher.c src/vendor/lmdb/mdb.c src/vendor/lmdb/midl.c
chmod 0555 "$d/fault"
image='postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36'
docker --host unix:///var/run/docker.sock run --pull never --rm --network none --read-only \
    --user postgres --cap-drop ALL --security-opt no-new-privileges \
    --memory 128m --memory-swap 128m --cpus 0.50 --pids-limit 8 \
    --tmpfs /tmp:rw,noexec,size=8m,mode=1777 --workdir /tmp \
    --entrypoint /fault -v "$d/fault:/fault:ro" "$image"
