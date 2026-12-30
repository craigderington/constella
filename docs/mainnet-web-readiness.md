# Explorer and Observatory for January 1, 2027

**HOLD for 00:00:00 UTC.** Keep recovery testnet running. Craig operates production.
The [January plan](mainnet-cutover-2027-01-01.md) and [protocol review](mainnet-protocol-readiness.md)
still require a final identity, qualified release, storage work and approval.
No template, timer or successful web check starts mining or authorizes routing.

## What is staged

- `deploy/mainnet/compose.observatory.yml` enables Discoveries within the same
  Explorer process on port 3073, reading committed proofs from the new database.
  The default has no telemetry socket, peer graph or relay instrument changes.
  The base cloud budget stays at 1.25 CPUs and 2432 MiB before Stats, Docker,
  proxy, host and cache. Postgres stays on its internal network.
- The optional `compose.peers.yml` adds a private 1 MiB tmpfs for socket
  telemetry. Only Explorer writes the mount. The validator stays at zero
  mining and duty. The observer-capable mainnet node, socket ownership,
  restart behavior and loss rates still need final release qualification. The overlay
  uses UID 0 with all capabilities dropped and read-only root filesystems.
  Never substitute the recovery image or its socket. Leave this overlay out
  until its separate review passes.
- The new Explorer identifies both `/api/stats` and `/api/blocks` with
  `X-Constella-Chain-ID` and `X-Constella-Genesis` from its compiled profile.
  The JSON contract includes an empty array before the first reward block.
  Verify both headers through the proxy. Preserve streaming on
  `/api/observatory/events` without buffering or caching.
- Mainnet pages omit the countdown. Their original social card bytes and
  metadata are checked. Partial page refreshes on mainnet require a matching
  chain ID. The new Observatory UI stops accepting data if the chain changes.
  Announce a full page reload when reusing the hostname. Old Observatory
  JavaScript already open in a tab lacks the new client check.

## Offline and disposable checks

Run from the repository root. The Python tests use synthetic HTTP responses and
render Compose with fake values. The Go SQL tests need a disposable
`EXPLORER_TEST_DB` or they skip. Keep the production DSN out of test runs.

```sh
python3 -B -m unittest discover -s tests -p 'test_mainnet_web*.py' -v
(cd explorer && env -u EXPLORER_TEST_DB go test -race -mod=vendor -tags protocolv7 ./internal/web ./internal/observatory)
(cd explorer && env -u EXPLORER_TEST_DB go test -race -mod=vendor -tags protocolv5,recoverytestnet ./internal/web ./internal/observatory)
python3 -B deploy/mainnet/web_check.py genesis --manifest release/mainnet-v7.json
```

The last command must exit 1 before any HTTP request for the held v7 candidate.
For an isolated January rehearsal with a matching disposable validator and a
separate Explorer listening on loopback, set `EXPLORER_OBSERVATORY=1` and use
the QA-only identity. Adjust the rehearsal port to match the sandbox.

```sh
python3 -B deploy/mainnet/web_check.py genesis --rehearsal --port 3073 \
  --manifest release/local/mainnet-prep-EXAMPLE/jan01-utc-qa/qa-only.json
```

Expect `qa_only=true`, height 0, the QA genesis tip, and a fresh successful
0/0 accounting check. The rehearsal refuses public mode. Local qualification
covered the Go HTTP routes, real card files, SSE reset and a disposable
Postgres 16 fixture seeded from the saved January zero-height metadata with
refreshed fixture timestamps. A separate live local QA stack exercised zero-height telemetry.
The active phase has synthetic cases. Repeat all checks against the final packet and live topology.

## Conditional operator procedure

Use these commands only after the [host reuse procedure](mainnet-host-reuse-cutover.md)
and [v7 release review](mainnet-v7-review.md) allow commissioning.
The November runbook commands are historical. Follow the [network handoff](mainnet-network-handoff.md). Preserve the
maintenance route. Verify authenticated release evidence, original backup restore and
fresh volumes first. Include these overlays and checker in the next reviewed
kit. The example assumes the current project name and paths still apply.
Requalify the project, profile and checker if the final kit changes them.

Set `MAINNET_ENV` to an absolute path to the new private mode-0600 cloud
environment file with verified full local image IDs. Start from a clean shell
with no inherited Compose, image, database or mail overrides. Set
`MANIFEST` to the absolute path to the authenticated final network record.
The checker expects `network=mainnet-v7`, `genesis_time=1798761600`, the exact
`chain_id` and `genesis_id`, `explorer=https://explorer.catasterism.xyz`, and
both `network_frozen` and `mainnet_approved` true, `status=approved` and
an explicit boolean `launch_hold=false`. Flags are a sanity check.
Never edit an old record to satisfy them. Use the same ordered file list
throughout, including the separately reviewed Stats overlay when applicable.

```sh
set -eu
: "${MANIFEST:?authenticated final network record required}"
mainnet_web() {
  docker --host unix:///var/run/docker.sock compose --env-file "${MAINNET_ENV:?private cloud environment required}" \
    -p constella-mainnet-v7 -f deploy/mainnet/compose.yml -f deploy/mainnet/compose.v7.yml \
    -f deploy/mainnet/compose.observatory.yml -f deploy/mainnet/compose.stats.yml "$@"
}
mainnet_web config --quiet
mainnet_web up -d --no-build --pull never postgres explorer
# Only for the approved peer overlay, first verify the receiver as described below.
mainnet_web up -d --no-build --pull never node
mainnet_web ps
python3 -B deploy/mainnet/web_check.py genesis --manifest "$MANIFEST"
```

For reviewed peer telemetry only, insert `-f deploy/mainnet/compose.peers.yml`
after the Observatory overlay, pin `MAINNET_OBSERVER_NODE_IMAGE` in the private
environment and add `--peers` to every check. Require one fresh nonmining
observer and an authenticated link once the chain advances. Start Explorer
before the node. In the privileged host shell insert this check between the
two startup commands for the peer overlay only.

```sh
receiver=$(docker --host unix:///var/run/docker.sock inspect \
  --format '{{range .Mounts}}{{if eq .Destination "/run/observe"}}{{.Source}}{{end}}{{end}}' \
  "$(mainnet_web ps -q explorer)")
test -n "$receiver"
for attempt in $(seq 1 60) ; do
  if test -S "$receiver/events.sock" ; then break ; fi
  sleep 1
done
test -S "$receiver/events.sock"
```

In the December 27 isolated January lab, starting the receiver first gave
zero loss, zero rejects and an active nonmining observer. Restarting only
Explorer while the observer continued to send caused the peer check to
fail with `loss=true`. Stats recovered, and the fresh 0/0 check passed.
The receiver remembers gaps and previously dropped events. Retain the
evidence. Never clear this flag to satisfy a launch check. Keep the optional
overlay off pending a qualified failure and restart procedure. If a planned
prelaunch restart is needed, hold all miners, stop scheduler and observer
first, restore Explorer and verify the socket, then restore the same
observer identity and recheck the ledger before starting the scheduler.
A second isolated drill used this sequence, retained the validator volume
and both databases, and confirmed the same observer ID, zero rejects,
no loss and a new successful Stats poll. The private script is
`release/local/january-readiness-EXAMPLE/ordered.sh`. It runs only in
the local lab. The failure case is retained in `restart.log`.
Unexpected gaps after public use require incident review.

Before first proof, expect a healthy peer, exact empty genesis, 0/0, zero
miners and rewards, both cards, a live empty projection and unbuffered SSE.
Test the public route only after its approved switch to 127.0.0.1:3073.
Do not expose 3073 or either database to the internet. Flush obsolete HTML,
API and event caches. Recheck after the designated first miner is released
through its own guard. Replace 0 with the prior observed height on later runs.

```sh
python3 -B deploy/mainnet/web_check.py genesis --manifest "$MANIFEST" --public
# After the separate first-miner release and first accepted proof
python3 -B deploy/mainnet/web_check.py active --manifest "$MANIFEST" --after 0
python3 -B deploy/mainnet/web_check.py active --manifest "$MANIFEST" --after 0 --public
```

Require an advancing tip, a fresh positive full account check at that exact
height, consistent
canonical blocks and contiguous Observatory proofs. A proof can precede the
first reward block. Retry a racing tip across separate requests from scratch.
Keep additional miners held if results disagree or remain stale.

## Fallback

Before commissioning, no rollback is needed. Before public use, hold miners,
keep maintenance routing and stop Stats polling under its own procedure. Stop
only the newly commissioned services and preserve evidence. Use a fresh private
backup directory and verify the dump before stopping Postgres.

```sh
: "${BACKUP_DIR:?new private backup directory required}"
umask 077
set -C
mainnet_web stop node explorer
mainnet_web exec -T postgres pg_dump -U constella -d explorer_mainnet_v7 -Fc > "$BACKUP_DIR/explorer.dump"
mainnet_web exec -T postgres pg_restore -l < "$BACKUP_DIR/explorer.dump" > "$BACKUP_DIR/explorer.toc"
test -s "$BACKUP_DIR/explorer.toc"
sha256sum "$BACKUP_DIR/explorer.dump" > "$BACKUP_DIR/explorer.dump.sha256"
mainnet_web stop postgres
```

Keep both networks' volumes, stopped node archives and receipts. An archive
listing still needs a separate restore drill. Follow the host reuse procedure
for any deliberate restoration of the old testnet routes. After public use,
preserve mainnet history, hold affected work and coordinate recovery with Craig.
Never substitute testnet history or replay genesis.
