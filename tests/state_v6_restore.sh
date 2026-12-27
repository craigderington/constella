#!/usr/bin/env bash
# Run via make state-v6-restore-test. Source and restore are separate offline
# containers. Transfer only the explicitly exported snapshot files between them.
set -euo pipefail
test "$#" = 1
qa=$(realpath "$1")
test -x "$qa/validator" && test -x "$qa/explorer" && test -f "$qa/history"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
umask 077
image='postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36'
run=(docker --host unix:///var/run/docker.sock run --pull never --rm --network none
     --user postgres --cap-drop ALL --security-opt no-new-privileges
     --memory 512m --memory-swap 512m --cpus 1 --pids-limit 100
     --workdir /tmp --entrypoint sh -v "$qa:/qa:ro")
if [[ ${STATE_RESTORE_TMPFS:-0} == 1 ]]; then
    run+=(--tmpfs /tmp:rw,noexec,size=224m,mode=1777)
    echo "QA tmpfs mode, no storage latency or power-loss claims"
fi
start='
set -eu
umask 077
mkdir -m 700 /tmp/runqa
cd /tmp/runqa
export HOME=$PWD PGDATA=$PWD/db PGHOST=$PWD/sock
mkdir -m 700 "$PGHOST"
export CONSTELLA_STATE_DEV_SOCKET=$PGHOST CONSTELLA_STATE_DEV_USER=postgres CONSTELLA_STATE_DEV_DATABASE=state_dev
initdb -D "$PGDATA" -A trust --no-locale >/tmp/init.log
pg_ctl -w -l /tmp/pg.log -o "-k $PGHOST -c shared_buffers=32MB -c listen_addresses=" start >&2
createdb state_dev
'
"${run[@]}" "$image" -ec "$start"'
/qa/validator init /qa/history native > native.json
/qa/validator snapshot-export native native.bin 16777216 >&2
/qa/explorer init /qa/history sql >&2
/qa/explorer run sql > sql.json
/qa/explorer common-export sql common.bin 16777216 10000 >&2
cmp native.bin common.bin
/qa/explorer snapshot-export sql bundle 16777216 100000 > bundle.json
pg_ctl -m fast -w stop >&2
tar cf - common.bin bundle bundle.json native.json sql.json
' >"$tmp/export.tar"
sha256sum "$tmp/export.tar" | cut -d" " -f1
"${run[@]}" -i "$image" -ec "$start"'
tar xf -
cat native.json sql.json
pin=$(cut -d\" -f4 bundle.json)
test "${#pin}" = 64
head -c 160 common.bin > truncated.bin
if /qa/validator snapshot-check truncated.bin 16777216 10000 >&2; then exit 1; fi
if /qa/explorer snapshot-import bundle "$(printf %064d 0)" invalid >&2; then exit 1; fi
test ! -e invalid
echo "truncated native snapshot and wrong SQL pin refused" >&2
/qa/validator verify-snapshot common.bin /qa/history native 16777216 10000
/qa/explorer snapshot-import bundle "$pin" restored
if /qa/explorer run restored >held.out 2>held.err; then echo "unverified state served" >&2; exit 1; fi
grep -q "serving held" held.err
cat held.err >&2
/qa/explorer snapshot-verify restored 5
pg_ctl -m fast -w -l /tmp/pg.log restart >&2
/qa/explorer snapshot-verify restored 1000
/qa/explorer run restored
pg_ctl -m fast -w stop >&2
cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events >&2
' <"$tmp/export.tar" >"$tmp/reports"
python3 -I -B - "$tmp/reports" <<'PY'
import json,sys
reports=[json.loads(line) for line in open(sys.argv[1])]
c,go,verified,held,prefix,resumed,restored=reports
assert c['height']==28 and c['network']=='36f50d32d358c7c1'
assert c['accounts']==28 and c['checkpoint']=='a054de4343a531201b0ef9e57e7b4d9d141f4eded20e1eec8afed6d3c7ff3c88'
assert verified['status']=='verified'
assert held['status']=='assumed' and held['serving'] is False
assert prefix['Status']=='verifying' and prefix['Cursor']==5 and resumed['Status']=='verified'
for r in [go,verified,restored]:
    for key in ['network','tip','height','accounts','map_root','checkpoint','blocks','txs','escrow']:
        assert r[key]==c[key], (key,r[key],c[key])
    assert r.get('sci_paid',r.get('science_paid'))==c['science_paid']
    assert r.get('sci_claims',r.get('science_claims'))==c['science_claims']
print(json.dumps(dict(result='passed',basis='two local disposable containers',checkpoint=c['checkpoint'],
    accounts=c['accounts'],height=c['height'],prefix=prefix['Cursor'],status=resumed['Status'])))
PY
