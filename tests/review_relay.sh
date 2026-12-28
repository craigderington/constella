#!/usr/bin/env bash
# Two independent runs with exactly one available upstream, never a public listener.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
make review-relay-fixture RELAY_QA="$work"
cp tests/fixtures/sync-fork.fixture-v7 "$work/history"
chmod 755 "$work" "$work/node" "$work/explorer.test"
chmod 444 "$work/history"
image=postgres:16-alpine@sha256:f4610795587492cd4fb887c2dc3de301b813278bb6f616992061141b5f15ac36
for port in 17045 17046; do
    docker --host unix:///var/run/docker.sock run --pull never --rm -i --network none \
        --user postgres --cap-drop ALL --security-opt no-new-privileges \
        --cpus 2 --memory 1024m --memory-swap 1024m --pids-limit 140 \
        --tmpfs /tmp:rw,noexec,size=420m,mode=1777 --workdir /tmp \
        --mount "type=bind,source=$work,target=/qa,readonly" \
        --entrypoint sh "$image" -es "$port" <<'SH'
set -eu
port=$1
umask 077
mkdir -m 700 /tmp/qa
cd /tmp/qa
export HOME=$PWD PGDATA=$PWD/pg PGHOST=$PWD/socket
mkdir -m 700 "$PGHOST" source fresh
initdb -D "$PGDATA" -A trust --no-locale >init.log
pg_ctl -w -l "$PWD/database.log" -o "-k $PGHOST -c shared_buffers=32MB -c listen_addresses=" start
createdb fixture
cp /qa/history source/shares.fixture-v7
chmod 600 source/shares.fixture-v7
CONSTELLA_REINDEX=1 CONSTELLA_PORT=$port CONSTELLA_DATA=$PWD/source /qa/node >source.log 2>&1 &
primary=$!
sleep 1
kill -0 "$primary" || { cat source.log; exit 1; }
for round in blank reopen; do
    echo "Fixture upstream $port, follower $round"
    CONSTELLA_PORT=17047 CONSTELLA_PEERS=127.0.0.1:$port CONSTELLA_DATA=$PWD/fresh /qa/node >"node-$round.log" 2>&1 &
    peer=$!
    if ! CONSTELLA_FIXTURE_TEST=isolated-pg16 /qa/explorer.test -test.run '^TestIsolatedRelay$' -test.timeout=90s -test.v >"check-$round.log" 2>&1; then
        cat source.log "node-$round.log" "check-$round.log"
        exit 1
    fi
    grep -F 'coverage=1/1 ready=' "check-$round.log"
    grep -q '^--- PASS: TestIsolatedRelay ' "check-$round.log"
    grep -q 'mining and thermal sampler disabled' "node-$round.log"
    kill -TERM "$peer"
    wait "$peer"
    test ! -e fresh/wallet.key
    if [ "$round" = blank ]; then pg_ctl -w -l "$PWD/database.log" -m fast restart; fi
done
kill -TERM "$primary"
wait "$primary"
test ! -e source/wallet.key
pg_ctl -m fast -w stop
cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events
grep -qx 'oom 0' /sys/fs/cgroup/memory.events
grep -qx 'oom_kill 0' /sys/fs/cgroup/memory.events
echo "PASS v7 fixture upstream $port"
SH
done
