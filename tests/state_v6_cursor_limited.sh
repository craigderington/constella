#!/usr/bin/env bash
# Bounded memory and CPU, private tmpfs. Measures correctness under limits,
# not persistent-storage latency. Only the test ELF and public fixture enter.
set -euo pipefail
bin=$(realpath "$1")
q=$(mktemp -d)
trap 'rm -rf "$q"' EXIT
install -m 0444 tests/fixtures/sync-fork.state-v6 "$q/history"
install -m 0555 "$bin" "$q/cursor"
img=postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36
docker --host unix:///var/run/docker.sock run --pull never --rm --network none --read-only \
  --cap-drop ALL --security-opt no-new-privileges --user postgres \
  --tmpfs /tmp:rw,noexec,size=64m,mode=1777 --memory 512m --memory-swap 512m \
  --cpus 0.50 --pids-limit 16 --workdir /tmp --entrypoint sh \
  -v "$q/cursor:/cursor:ro" -v "$q/history:/history:ro" "$img" -ec '
  cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.swap.max /sys/fs/cgroup/cpu.max
  mkdir /tmp/real
  cp /history /tmp/real/shares.state-v6-dev
  CONSTELLA_REINDEX=1 /cursor /tmp/real /tmp/deep
  cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events'
