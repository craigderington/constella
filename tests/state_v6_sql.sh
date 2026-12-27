#!/usr/bin/env bash
# Disposable local PostgreSQL only, with no network or existing data mounts.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
qa=$(mktemp -d)
trap 'rm -rf "$qa"' EXIT
mkdir -p "$qa/explorer/internal/store" "$qa/tests/fixtures"
cp tests/fixtures/{state-v6.hex,sync-fork.state-v6,sync-fork.testnet-recovery-1} "$qa/tests/fixtures/"
(
  cd explorer
  export CGO_ENABLED=0 GOPROXY=off
  go test -buildvcs=false -mod=vendor -tags statev6 -c -o "$qa/store.test" ./internal/store
  go test -buildvcs=false -mod=vendor -tags protocolv5,recoverytestnet -c -o "$qa/recovery.test" ./internal/store
  go build -buildvcs=false -mod=vendor -tags statev6 -o "$qa/state-explorer" ./cmd/state-explorer
)
python3 - "$qa/history" <<'PY'
import pathlib,sys
lines=pathlib.Path("tests/fixtures/state-v6.hex").read_text().splitlines()
with open(sys.argv[1],"xb") as f:
    for i in (0,1,3,5):
        b=bytes.fromhex(lines[i])
        f.write(len(b).to_bytes(2,"little")+b)
PY
# This tree contains only test vectors and static programs.
chmod -R a+rX "$qa"
image='postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36'
docker --host unix:///var/run/docker.sock run --pull never --rm --network none \
  --memory 384m --memory-swap 384m --cpus 1 --pids-limit 100 \
  --tmpfs /tmp:rw,size=192m,mode=1777 --user postgres -v "$qa:/qa:ro" --entrypoint sh "$image" -ec '
umask 077
export HOME=/tmp/dev PGDATA=/tmp/dev/db PGHOST=/tmp/dev/run
mkdir -m 700 -p "$PGHOST"
initdb -D "$PGDATA" -A trust >/tmp/init.log
pg_ctl -w -l /tmp/pg.log -o "-k $PGHOST -c shared_buffers=32MB" start || { cat /tmp/pg.log; exit 1; }
createdb state_dev
cd /qa/explorer/internal/store
export EXPLORER_TEST_DB="host=127.0.0.1 user=postgres dbname=postgres sslmode=disable"
for suite in recovery store; do
  /qa/$suite.test -test.run "^TestDiskHistoryColdLookupMatchesValidatedMemoryChain$" -test.v >/tmp/history || { cat /tmp/history; exit 1; }
  cat /tmp/history
  grep -q "^--- PASS: TestDiskHistoryColdLookupMatchesValidatedMemoryChain " /tmp/history
done
/qa/store.test -test.run "TestStateV6AuthenticatedForkRestart|TestScienceClaimCounterSQLUndo" -test.v >/tmp/out || { cat /tmp/out; exit 1; }
cat /tmp/out
grep -q "^--- PASS: TestStateV6AuthenticatedForkRestart " /tmp/out
grep -q "^--- PASS: TestScienceClaimCounterSQLUndo " /tmp/out
unset EXPLORER_TEST_DB
export CONSTELLA_STATE_DEV_SOCKET=$PGHOST CONSTELLA_STATE_DEV_USER=postgres CONSTELLA_STATE_DEV_DATABASE=state_dev
/qa/state-explorer init /qa/history /tmp/dev/ledger
/qa/state-explorer run /tmp/dev/ledger > /tmp/before
pg_ctl -m fast -w -l /tmp/pg.log restart
/qa/state-explorer run /tmp/dev/ledger > /tmp/after
pg_ctl -m fast -w stop
for file in /tmp/before /tmp/after; do
  cat "$file"
  grep -q 422054660e703ca5f6b2d34a2da9fdfa51df98d733266273b7585a23cddcc539 "$file"
done'
