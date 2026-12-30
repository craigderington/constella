#!/usr/bin/env bash
# Genesis-only drill, no public listener, real keys, upstream or mining permission.
set -euo pipefail
cd "$(dirname "$0")/.."
qa=$(mktemp -d)
trap 'rm -rf -- "$qa"' EXIT
if [ "$#" = 0 ]; then
    make v7-services V7_OUT="$qa"
else
    cp "$1"/v7-{node,miner,checkpoint,explorer} "$qa/"
    if test -x "$1/v7-wallet"; then cp "$1/v7-wallet" "$qa/"; fi
fi
chmod 755 "$qa" "$qa"/v7-*
image=postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36
docker --host unix:///var/run/docker.sock run --rm --pull never --network none -i \
    --user postgres --read-only --cap-drop ALL --security-opt no-new-privileges \
    --memory 768m --memory-swap 768m --pids-limit 128 --cpus 1 \
    --tmpfs /tmp:rw,noexec,size=256m,mode=1777 --tmpfs /var/lib/postgresql/data:rw,size=8m \
    --mount "type=bind,source=$qa,target=/qa,readonly" --workdir /tmp \
    --entrypoint sh "$image" -es <tests/v7_services_inner.sh > "$qa/observations"
python3 -IB - "$qa/observations" <<'PY'
import json,sys,runpy
from pathlib import Path
from datetime import datetime
checks=runpy.run_path('deploy/mainnet/web_check.py')
manifest=json.loads(Path('release/mainnet-v7.json').read_text())
chain,genesis=manifest['chain_id'],manifest['genesis_id']
rows=iter(Path(sys.argv[1]).read_text().splitlines())
for stage in ('fresh','restart'):
    started=int(next(rows))
    checkpoint,stats,blocks,state=[json.loads(next(rows)) for _ in range(4)]
    assert checkpoint==dict(chain_id=chain,tip=genesis,height=0,accounts={'0'*63+'1':dict(amount='0',nonce='0',next='0')})
    meta=checks['ledger'](stats,blocks,chain,genesis,'genesis',None)
    assert datetime.fromisoformat(meta['check_at'].replace('Z','+00:00')).timestamp()>=started
    checks['projection'](state,chain,genesis,meta,False)
    print(stage,chain,genesis,'PASS checkpoint, Explorer, Observatory, 0/0 ledger')
assert not list(rows)
PY
