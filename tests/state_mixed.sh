#!/usr/bin/env bash
# Disk-backed, offline synthetic LMDB workload. No existing data mounted.
set -euo pipefail
cd "$(dirname "$0")/.."
accounts=${1:-100000}
if [[ $# -gt 1 || ( $accounts != 100000 && $accounts != 250000 ) ]]; then
    echo "Use 100000 or 250000 accounts" >&2
    exit 2
fi
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
musl-gcc -DMIXED_ACCOUNTS="$accounts" -O2 -std=c11 -D_GNU_SOURCE -static -pthread -Isrc -o "$d/probe" \
    tests/state_mixed.c src/state_tree.c src/state_lmdb.c src/state_commitment.c \
    src/blake2b.c src/vendor/monocypher.c src/vendor/lmdb/mdb.c src/vendor/lmdb/midl.c
chmod 0555 "$d/probe"
image='postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36'
sha256sum tests/state_mixed.c tests/state_mixed.sh tests/state_mixed_reference.py \
    src/state_tree.c src/state_lmdb.c src/state_commitment.c
run_case() {
    local mode=$1
    shift
    docker --host unix:///var/run/docker.sock run --pull never --rm --network none \
        --user postgres --cap-drop ALL --security-opt no-new-privileges \
        --cpus 0.5 --pids-limit 12 "$@" --workdir /tmp --entrypoint sh \
        -v "$d/probe:/probe:ro" "$image" -ec '
        cd /sys/fs/cgroup
        echo "mode=$1 arch=$(uname -m) memory.max=$(cat memory.max) memory.swap.max=$(cat memory.swap.max) cpu.max=$(cat cpu.max)"
        if test "$1" = limited; then
            test "$(cat memory.max)" = 536870912
            test "$(cat memory.swap.max)" = 0
        else
            test "$(cat memory.max)" = max
        fi
        cd /tmp
        /probe "$1"
        cat /sys/fs/cgroup/memory.events
        grep -qx "oom 0" /sys/fs/cgroup/memory.events
        grep -qx "oom_kill 0" /sys/fs/cgroup/memory.events
        ' sh "$mode" | tee "$d/$mode.log" | sed -u "s/^/[$mode] /"
}
run_case limited --memory 512m --memory-swap 512m &
limited=$!
run_case reference &
reference=$!
status=0
wait "$limited" || status=1
wait "$reference" || status=1
test "$status" = 0
python3 -B tests/state_mixed_reference.py "$accounts" "$d/limited.log" "$d/reference.log"
echo 'PASS matching roots at load, mixed updates, dirty process loss and full reopened scan'
