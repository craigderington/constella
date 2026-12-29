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
        --user postgres --cap-drop ALL --security-opt no-new-privileges --read-only \
        --cpus 0.50 --memory 512m --memory-swap 512m --pids-limit 140 \
        --tmpfs /tmp:rw,noexec,size=240m,mode=1777 --workdir /tmp \
        --tmpfs /var/lib/postgresql/data:rw,size=8m \
        --mount "type=bind,source=$work,target=/qa,readonly" \
        --entrypoint sh "$image" -es "$port" <<'SH'
set -eu
test "$(ls /sys/class/net)" = lo
test "$(cat /sys/fs/cgroup/memory.max)" = 536870912
test "$(cat /sys/fs/cgroup/memory.swap.max)" = 0
test "$(cat /sys/fs/cgroup/cpu.max)" = '50000 100000'
test "$(cat /sys/fs/cgroup/pids.max)" = 140
export GOMAXPROCS=1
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
for round in blank afterkill reopen; do
    echo "Fixture upstream $port, follower $round"
    # On the second path let Explorer attach to an empty follower first.
    # Historical shares are never gossiped. The follower must announce its
    # new tip even if no recent share arrives to trigger a recovery request.
    if [ "$port" = 17046 ] && [ "$round" = blank ]; then
        kill -STOP "$primary"
    fi
    CONSTELLA_PORT=17047 CONSTELLA_PEERS=127.0.0.1:$port CONSTELLA_DATA=$PWD/fresh /qa/node >"node-$round.log" 2>&1 &
    peer=$!
    CONSTELLA_FIXTURE_TEST=isolated-pg16 /qa/explorer.test -test.run '^TestIsolatedRelay$' -test.timeout=90s -test.v >"check-$round.log" 2>&1 &
    explorer=$!
    if [ "$port" = 17046 ] && [ "$round" = blank ]; then
        tries=0
        until grep -qF 'p2p: connected to 127.0.0.1:17047' "check-$round.log"; do
            tries=$((tries + 1))
            if [ "$tries" -ge 50 ]; then cat "check-$round.log"; exit 1; fi
            sleep 0.1
        done
        sleep 1
        kill -CONT "$primary"
        echo 'Released upstream after Explorer connected'
    fi
    if ! wait "$explorer"; then
        cat source.log "node-$round.log" "check-$round.log"
        exit 1
    fi
    grep -F 'coverage=1/1 ready=' "check-$round.log"
    grep -q '^--- PASS: TestIsolatedRelay ' "check-$round.log"
    grep -q 'mining and thermal sampler disabled' "node-$round.log"
    if [ "$round" = blank ]; then
        # Crash only the disposable follower after a verified checkpoint.
        test -s fresh/node.key
        sha256sum fresh/node.key > identity.sha
        kill -KILL "$peer"
        status=0
        wait "$peer" || status=$?
        test "$status" = 137
        pg_ctl -w -l "$PWD/database.log" -m fast restart
    else
        sha256sum -c identity.sha
        kill -TERM "$peer"
        wait "$peer"
    fi
    test ! -e fresh/wallet.key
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
