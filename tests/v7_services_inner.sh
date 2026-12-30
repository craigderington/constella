set -eu
test "$(ls /sys/class/net)" = lo
umask 077
mkdir -m 700 /tmp/drill
cd /tmp/drill
export HOME=$PWD PGDATA=$PWD/pg PGHOST=$PWD/socket
mkdir -m 700 "$PGHOST"
export CONSTELLA_DATA=$PWD/node CONSTELLA_PORT=7045 CONSTELLA_MINE=0 CONSTELLA_DUTY=0
export CONSTELLA_PEERS=127.0.0.1:1 CONSTELLA_PRIVATE_NET=0 CONSTELLA_CHAIN_ID=9f2becd0017a600e
export EXPLORER_CHAIN_ID=$CONSTELLA_CHAIN_ID EXPLORER_NODE=127.0.0.1:7045 EXPLORER_HTTP=127.0.0.1:13071
export EXPLORER_DB="host=$PGHOST user=postgres dbname=genesis" EXPLORER_OBSERVATORY=1 GOMAXPROCS=1
refuse() {
    code=0
    timeout 5 "$@" >reject.log 2>&1 || code=$?
    test "$code" = 1 && grep -Eq 'v7 requires explicit|matching EXPLORER_CHAIN_ID' reject.log || { cat reject.log >&2; exit 1; }
}
refuse env CONSTELLA_MINE=1 /qa/v7-node
refuse env CONSTELLA_CHAIN_ID=743c9132822e62ea /qa/v7-node
refuse env CONSTELLA_REINDEX=1 /qa/v7-node
refuse /qa/v7-miner
refuse env CONSTELLA_MINE=1 /qa/v7-miner
refuse env CONSTELLA_MINE=1 CONSTELLA_TEMP_FILE=/thermal/mining_cpu_millidegrees \
    CONSTELLA_TEMP_MAX=91 CONSTELLA_THREADS=2 CONSTELLA_BATTERY_PAUSE=1 \
    CONSTELLA_DUTY=25 CONSTELLA_ADDR="$(printf '%064d' 1)" /qa/v7-miner
refuse env EXPLORER_CHAIN_ID=743c9132822e62ea /qa/v7-explorer
test ! -e "$CONSTELLA_DATA"
initdb -D "$PGDATA" -A trust --no-locale >init.log
address=$(printf '%064d' 1)
for round in fresh restart; do
    pg_ctl -w -l "$PWD/db.log" -o "-k $PGHOST -c shared_buffers=32MB -c listen_addresses=" start >&2
    if [ "$round" = fresh ]; then createdb genesis; fi
    /qa/v7-node >node.log 2>&1 &
    peer=$!
    i=0
    until /qa/v7-checkpoint 127.0.0.1:7045 "$address" >checkpoint 2>checkpoint.log; do
        i=$((i+1))
        if [ "$i" -gt 15 ]; then cat checkpoint.log node.log >&2; exit 1; fi
        sleep 1
    done
    kill -0 "$peer" || { cat node.log >&2; exit 1; }
    grep -q 'validation-only' node.log
    test ! -e "$CONSTELLA_DATA/wallet.key"
    date +%s
    cat checkpoint
    if test -x /qa/v7-wallet; then
        /qa/v7-wallet --wallet-core balance 127.0.0.1:7045 "$address" |grep -q '"balance":"0"'
    fi
    /qa/v7-explorer >explorer.log 2>&1 &
    web=$!
    url=http://127.0.0.1:13071/api
    i=0
    until wget -T 3 -qO stats "$url/stats" 2>fetch.log && grep -Eq '"check": *"ok"' stats && grep -Eq '"peer": *"true"' stats &&
        { test "$round" = fresh || ! grep -Fq "$last_check" stats; } &&
        wget -T 3 -qO state "$url/observatory/snapshot" && grep -Eq '"connected": *true' state; do
        i=$((i+1))
        if [ "$i" -gt 60 ]; then tail -n10 explorer.log node.log fetch.log >&2; cat stats >&2; exit 1; fi
        sleep 1
    done
    last_check=$(grep -oE '"check_at": *"[^"]+"' stats)
    test -n "$last_check"
    wget -T 3 -qO blocks "$url/blocks"
    for f in stats blocks state; do tr -d '\n' < "$f"; echo; done
    kill -TERM "$web"; wait "$web"
    kill -TERM "$peer"; wait "$peer"
    pg_ctl -w stop >&2
done
