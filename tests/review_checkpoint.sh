#!/usr/bin/env bash
# Verify the v7 read-only account client against synthetic responses on loopback.
# Only the disposable container may listen, with no external network or keys.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
make -f Makefile -f - review-checkpoint OUT="$work" <<'MAKE'
review-checkpoint:
	$(CC) $(CFLAGS) -DCONSTELLA_NETWORK=7 -Isrc -o "$(OUT)/client" $(CORE) src/state_tree.c src/state_commitment.c deploy/monitoring/checkpoint_client.c $(LDFLAGS)
	$(CC) $(CFLAGS) -DCONSTELLA_NETWORK=7 -Isrc -o "$(OUT)/fixture" $(CORE) src/state_tree.c src/state_commitment.c deploy/monitoring/checkpoint_fixture.c $(LDFLAGS)
MAKE
chmod 755 "$work" "$work/client" "$work/fixture"
image=postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36
docker --host unix:///var/run/docker.sock run --pull never --rm -i --network none \
    --user postgres --cap-drop ALL --security-opt no-new-privileges --read-only \
    --cpus 1 --memory 128m --memory-swap 128m --pids-limit 32 \
    --tmpfs /tmp:rw,noexec,size=8m,mode=1777 --workdir /tmp \
    --mount "type=bind,source=$work,target=/qa,readonly" \
    --entrypoint sh "$image" -es > "$work/results" <<'SH'
set -eu
export CONSTELLA_PRIVATE_NET=1
address=$(printf '%064d' 1)
mode=0
for expected in 0 3 3 1 1 1 0 1 1 3; do
    port=$((17700 + mode))
    /qa/fixture "$port" "$mode" >fixture.log 2>&1 &
    server=$!
    for attempt in $(seq 1 40); do
        status=0
        timeout 8 /qa/client "127.0.0.1:$port" "$address" >result 2>error || status=$?
        grep -q 'connection failed' error || break
        sleep 0.05
    done
    kill -TERM "$server"
    wait "$server"
    if [ "$status" != "$expected" ] || grep -q 'connection failed' error; then
        cat fixture.log error >&2
        echo "Unexpected mode $mode status $status" >&2
        exit 1
    fi
    if [ "$expected" = 0 ]; then cat result; else test ! -s result; fi
    echo "PASS mode $mode status $status" >&2
    mode=$((mode + 1))
done
SH
python3 -IB - "$work/results" <<'PYTHON'
import json
from pathlib import Path
import sys

packet = json.loads(Path('release/mainnet-v7.json').read_text())
active, genesis = map(json.loads, Path(sys.argv[1]).read_text().splitlines())
for row in (active, genesis):
    if row['chain_id'] != packet['chain_id'] or row['accounts'] != {
            '0' * 63 + '1': {'amount': '0', 'nonce': '0', 'next': '0'}}:
        sys.exit('checkpoint identity or account mismatch')
if genesis['height'] != 0 or genesis['tip'] != packet['genesis_id']:
    sys.exit('incorrect genesis checkpoint')
if active['height'] != 42 or active['tip'] == genesis['tip']:
    sys.exit('incorrect synthetic non-genesis checkpoint')
print('PASS v7 checkpoint identity, account and fault responses')
PYTHON
