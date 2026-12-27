#!/usr/bin/env bash
# Synthetic current-account microbenchmark only. No validator, history or archive.
set -euo pipefail
cd "$(dirname "$0")/.."
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
musl-gcc -O2 -std=c11 -D_GNU_SOURCE -static -pthread -Isrc -o "$d/probe" \
    tests/state_capacity.c src/state_tree.c src/state_lmdb.c src/state_commitment.c \
    src/blake2b.c src/vendor/monocypher.c src/vendor/lmdb/mdb.c src/vendor/lmdb/midl.c
chmod 0555 "$d/probe"
image='postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36'
# /tmp lives on the new container's disk layer. No data directories are mounted.
docker --host unix:///var/run/docker.sock run --pull never --rm --network none \
    --user postgres --cap-drop ALL --security-opt no-new-privileges \
    --memory 512m --memory-swap 512m --cpus 0.50 --pids-limit 32 \
    --workdir /tmp --entrypoint sh -v "$d/probe:/probe:ro" "$image" -ec '
    test "$(cat /sys/fs/cgroup/memory.max)" = 536870912
    cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.swap.max
    /probe "$@"
    cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events
    ' sh "$@"
