# Catasterism Observatory integration plan

Proposed December 8, 2026. Keep recovery testnet `743c9132822e62ea` running
through one million canonical shares and beyond until Craig approves cutover.
Build a live star map of existing verified work, then add optional peer telemetry.
Explore generalized compute in an isolated development lane. Mainnet remains
queued behind existing storage and release gates. Stages 1 and 2 now have local
implementations; deployed testnet services remain unchanged. Signed remote
observer aggregation and later stages remain planned.

## December 22 recovery canary preparation

The [Craig-run deployment guide](../deploy/testnet-recovery-1/observatory/README.md)
covers the Discoveries-only Explorer upgrade and subsequent validator telemetry.
The local AMD64 rehearsal used the November 2 recovery images, isolated Docker
networks and the service limits from the recovery profile. With 24 stored proofs,
one new proof at each transition advanced the tip through heights 25, 26, 27 and
28 across both upgrades and both rollbacks. Each Observatory step included 32
stream subscribers. One account was checked at each height. This finite rehearsal
leaves sustained host capacity and public proxy verification to the canary.

To repeat locally with the original packet and images already present, on a
Linux AMD64 Docker host with systemd and cgroup v2, choose a new build path:

```bash
dir=$(mktemp -d)
bash deploy/testnet-recovery-1/observatory/build.sh "$dir/build"
python3 -B tests/test_observatory_operator.py
python3 -B tests/observatory_rollout.py "$dir/build" "$dir/qa.json"
bash deploy/testnet-recovery-1/observatory/package.sh "$dir/build" "$dir/qa.json" "$dir"
```

## Local implementation and preview

The Explorer now includes `/observatory`, `/api/observatory/snapshot` and
`/api/observatory/events`. The browser renders a rotatable celestial sphere,
recent proof journal, payout-source contributions and gap-claim counts.
The feed contains at most 128 recent canonical proofs, with a 64-event resume
ring and at most 32 simultaneous streaming subscribers.

For a local preview from the repository root:

```sh
make observatory-preview
```

Open `http://127.0.0.1:3487/observatory`. Stop with Ctrl-C. This validates and
plays the existing 29-record recovery-testnet fixture, with no database, node
connection, key access or mining. The fixture ends at height 28 with one
canonical payout source and no gap claims; this sparse sky is fixture data,
not the current public network. Playback is explicitly labelled historical.

The normal Explorer enables the feature only with `EXPLORER_OBSERVATORY=1`.
It reads one independent, read-only SQL snapshot after coalesced commit
notifications, with a two-second query deadline and a 15-second reconciliation
tick. Canonical rows must match the published accounting tip and contiguous
recent ancestry. Browser subscriptions never query the database or touch the
validator's history/cache. Read failure retains the last view as unavailable.
Removing this environment option disables the worker and event feed on restart;
it does not migrate or change database formats.

Events distinguish canonical changes, reorgs, snapshot resets, connectivity
status and unavailable data. Startup, catchup and expired/foreign resume cursors
do not produce live discovery flares. Window eviction does not count as a
reorg. Streams have 10-second heartbeats, five-second write deadlines and a
90-second lifetime with automatic resume. Slow subscribers cannot retain
unbounded queues or hold indexing.

The [optional C telemetry and real-testnet node launcher](observatory-node.md)
now add authenticated peer stars and local proof propagation observations.
Run `make observatory-node` for that source on port 3489. P2P frames, rewards
and generalized workloads remain unchanged. The stored gap count uses the existing independently validated proof
pipeline; the preview's known-gap unit vector is a separate C/Go science check,
not a claim that the 29-record fixture contains gap-bearing shares.

## Public chain baseline

The [Explorer API](https://explorer.catasterism.xyz/api/stats) returned the
following on December 8 at approximately 19:37 UTC, or 2:37 p.m. Eastern:

| Measurement | Value |
| --- | --- |
| Network and chain | testnet, `743c9132822e62ea` |
| Canonical height | 761274 |
| Known records | 776986, including noncanonical history |
| Reward blocks | 8473 |
| Transactions | 15 |
| Science claims | 4337615 |
| Miner accounts with credited shares | 4, not a count of active or connected nodes |
| Recent share rate | 13 per minute over the API's five-minute window |
| Explorer peer | connected |
| Ledger check | `ok`, 4/4 accounts at height 761269, 19:37:14 UTC |
| Indexed tip update | 19:37:30 UTC |
| Last reward block | 19:28:12 UTC |

An earlier request returned height 761262; both samples showed progressing
indexing and fresh account checks. Public `/healthz` returned `ok`. These are
Explorer observations, not a fresh inspection of each miner or host. The
separate Stats dashboard returned HTTP 403 to the read-only HTTP request.

There are 238726 canonical shares left to one million. At a constant 13 per
minute, that is about 12.8 days, around December 21. The five-minute rate is
too short for a reliable arrival date. Add daily height samples and seven-day
growth estimates; do not schedule retirement from this extrapolation.

## Integration boundaries

Retain the C validator, existing prime and gap rules, payouts, network identities,
handshake and wire frames. Rendering, aggregation and public subscriptions run
outside the C validation loop. An unavailable Observatory must never hold
validation, mining, ledger persistence or shutdown.

Node identities and payout addresses are separate. `src/net.c` authenticates
a peer's `node.key` public identity; shares contain payout addresses. Several
nodes can share one payout address. The Explorer creates a temporary transport
identity per process. Four miner accounts cannot be drawn as four authenticated
peer nodes. Validation and relay nodes need stars without mining contributions.

Compute must operate without an Observatory server. An Explorer can aggregate
read-only observations, and local clients can use their own observer. Neither
becomes a work allocator or payment authority.

## Delivery sequence

| Stage | Implementation | Acceptance |
| --- | --- | --- |
| 1 | Browser Observatory using existing shares and claims | Real proof replay, fork reversal, reconnect and stale states; no invented peer graph |
| 2 | Optional C telemetry and local observer | Authenticated peer lifecycle, share events, failure isolation and measured resource cost |
| 3 | Multiple opt-in observers and live topology | Three isolated nodes correlate proofs; incomplete coverage and timing uncertainty stay visible |
| 4 | Terminal client and Omarchy Quickshell widget | Same API, clear offline, paused, validation-only and stale states |
| 5 | Testnet canary preparation and mainnet review | Exact artifacts, compatibility, resource/failure evidence and Craig-run upgrade/rollback procedures |
| 6 | Generalized compute experiment | One bounded workload in a local lab, explicit verification contract, unchanged network rewards |

Stages 1 through 5 are the proposed Observatory scope before mainnet review.
Stages 1 and 2 are implemented locally. Stage 3's signed remote observer
aggregation and cross-machine timing remain separate work.
Stage 6 can proceed alongside storage work; it does not become a launch
dependency merely by appearing here.

## Stage 1 connects the existing proof pipeline

Start with a local browser prototype driven by recorded real share and gap
fixtures. Existing `/api/stats`, `/api/blocks` and `/api/share/{id}` can provide
a coarse view, but cannot supply all live shares, peer links, work shards or
propagation. Initially label payout identities as discovery sources, separate
from peer stars, and identify the view as observer-centric.

Add proposed `explorer/internal/observatory/` for a versioned event model,
bounded recent state, snapshots and subscriptions. Instrument
`explorer/internal/indexer/indexer.go` and the corresponding recovery commit
path. Distinguish receipt, consensus validation, durable proof acceptance and
committed canonical accounting. Publish canonical/reorg events after the
relevant state transaction commits. Failed SQL commits must not produce
successful contribution or payment animations.

Startup replay must not look like new discoveries; offer separately labelled,
paced historical playback. Retract canonical credit after a reorg while
retaining observed valid side-branch proofs. Display consensus acceptance
separately from stronger probable-prime checks. Neither the current Fermat
rule nor the Explorer's `Certified` field is a formal primality certificate.

Extend `explorer/internal/web/server.go` with proposed `/observatory`,
`/api/observatory/snapshot` and `/api/observatory/events` routes. Use
Server-Sent Events, a bounded resume ring and explicit snapshot reset when a
cursor expires. Slow clients disconnect and resynchronize; they cannot retain
unbounded queues, replay lifetime history or block indexing.

Add templates/assets through `explorer/internal/web/ui.go`, including its asset
allowlist, bundle hash, representative render data and atomic reload tests.
Serve pinned assets with the existing bundle without third-party runtime
downloads. A celestial sphere can use stable identity-derived positions,
observed links and RTT-dependent pulse timing; its coordinates describe the
visualization, not astronomy or physical geography.

## Stage 2 adds local observations

Introduce proposed `src/observe.c` and `src/observe.h` with opt-in nonblocking
Unix datagram output to a local observer. Use fixed records, bounded work per
turn and drop counters. No synchronous event logging, per-event allocation,
full-socket retry or observer DNS in the validation loop. Output/setup failure
disables observation, not validation. Use a private owned socket directory,
validate ownership, and give the observer no node or payout private keys.

| Existing seam | Observation |
| --- | --- |
| `src/net.c`, completion of `finish_auth` | Authenticated public peer ID, session and connection direction |
| `src/net.c`, `drop` before wiping the slot | Session disconnect without attributing a reused slot to the old peer |
| `src/node.c`, `on_msg` and `submit_share` | Receipt and validation outcome associated with the inbound session |
| `src/node.c`, `on_accept` | Accepted proof, side-branch status and relay enqueue |
| `src/net.c`, outbound framing/write path | Separate relay enqueue from completed local socket write |
| `src/node.c`, successful ledger update | Canonical tip and reorg after committed accounting |
| `src/miner.c`, job/region changes | Aggregated local search activity, not per-candidate events |
| `src/node.c`, status reporting | Height, peers, actual duty/temperature when available, validation-only mode |

`on_connect` runs when transport authentication starts, so it cannot establish
an authenticated star. A successful socket write cannot establish remote
receipt or acceptance either.

Records carry schema version, network/genesis identity, observer ID, boot ID,
sequence, monotonic and wall-clock timestamps, kind and public session/proof
identifiers. Sequence gaps expose lost observations. Bound lengths and identity
cardinality. Public defaults exclude key material, private paths, transaction
contents and raw IP addresses.

Investigate passive Linux TCP RTT before adding ping messages; report it as
transport RTT and permit unknown values elsewhere. Share timestamps and request
durations are not RTT measurements. Future active probes would need their own
specified compatibility mechanism and mixed-version tests. Stages 1 through 3
require no new consensus P2P message types.

## Stage 3 correlates independent observers

Observers publish their own bounded view by operator opt-in, with an explicit
peer-identity disclosure policy. Knowing an endpoint locally does not authorize
publishing it. Use separate Observatory signing identities, initially pinned
observer admission, and domain-separated envelopes containing network, boot ID,
sequence and expiry. Signatures authenticate reporters, not report truth.

Remote aggregation stays outside consensus P2P. Bound bytes, rate, observer
count, TTL, edges and deduplication state. Display coverage: a neighbor list
does not establish links between neighbors, and address gossip does not prove
an active connection. One observer cannot reconstruct the whole network.

Correlate proof IDs across observers. Monotonic clocks order events within a
process; cross-machine latency requires clock uncertainty bounds. Initially
show arrival order with uncertainty and use local RTT for animation pacing.
Arrival order alone does not establish the causal propagation route. Draw work
shards only when a worker reports a defined search region.

## Stage 4 shares one interface across displays

Build a standalone terminal client separate from the spending wallet. The
Quickshell widget uses the same API for synchronization, peers, recent accepted
contribution and available local thermal/duty status. Follow the Omarchy plugin
workflow when implementing it; this plan installs no desktop files.

Distinguish locally found, valid, canonical, payable and paid results. Public
observations do not establish available compute or local temperature. Handle
absent validator sensors, held miners and stale data without implying zero
contribution or healthy operation.

## Resource and failure acceptance

These are proposed starting limits to measure, not qualified capacities:

- Added node observation buffers at most 256 KiB, with no lifetime event log.
  Preserve existing profile-specific binary size gates.
- Separate observer at most 128 MiB and 0.25 CPU, with a bounded event ring,
  at most 32 subscribers and fixed per-subscriber queues. Measure combined
  node/Explorer/PostgreSQL/observer use against the dedicated host budget.
- Public live state initially at most 1024 stars and 4096 edges, with explicit
  truncation and stale indicators. Bound identity churn independently.
- Optional sanitized diagnostic files rotate at a total 256 MiB ceiling;
  chain verification does not require lifetime gossip telemetry.
- Compare observation-on/off binaries on identical local workloads. Investigate
  repeatable validation-throughput regression above 5 percent; retain existing
  recovery and API latency gates.

Test collector death, full sockets, disk full, slow browsers, reconnect, node
restart, reused peer slots, forks, SQL commit failures, missing history, clock
skew and malformed/duplicate/replayed/foreign-network reports. Require identical
proof acceptance, ledger totals and payout outcomes with observation enabled.
Run appropriate C sanitizers, Go race/interop and browser/terminal checks during
implementation. Apply the Modern Go workflow before Go edits.

## Testnet operation and mainnet review

Keep current deployed binaries, keys, volumes, ports, mining holds and duties
in place during local development. Later, start with a separate read-only
observer/viewer. Introduce a compatible node telemetry canary only after local
qualification and Craig's operator action. No new public network or miner
redirection is part of the Observatory.

Before operator changes, supply exact versioned artifacts and commands,
expected health/ledger results, configuration backups and rollback. Observatory
rollback removes its process/configuration and restores the previous UI bundle.
Node rollback uses an explicitly tested compatible binary with original state;
never downgrade or overwrite a changed storage format. Craig alone operates
production. No push or deployment is part of this plan.

At one million canonical shares, capture a timestamped full-tip/all-account
checkpoint, defined host/resource observations and backup/restore evidence.
Retain existing physical-host recovery requirements. Height alone does not
pass them or trigger shutdown. This plan creates no unattended job.

Continue the [storage roadmap](../release/storage-roadmap.json): parent-state
development protocol/numeric widening, ten-year/native capacity qualification
and a new immutable review packet remain open. Preserve old packets. Include
the Observatory's exact C/Go/UI inputs, configuration, measured limits and
rollback in the new packet. Keep compatible telemetry evidence separate from
consensus-changing storage qualification.

## Generalized compute development lane

Use today's `src/science.c` region/search/check separation as a design reference.
`docs/science-lane.md` is an earlier registry/quorum draft, not the implemented
prime-gap architecture; this plan does not adopt that registry or quorum.

Define versioned verifiers, content-addressed inputs, deterministic integer
semantics, region/seed, result-size and verification-cost budgets, cancellation
and duplicate rules. Start with one allowlisted SAT assignment workload in a
disposable local multi-node lab. Use built-in workers or manually installed
executables. A received task never authorizes downloading/executing code.
Budget worker CPU/memory and retain thermal, pause and cancellation controls.

Keep task exchange in the experimental observer/worker processes. Peers announce
bounded task manifests and request content by hash from explicitly admitted
peers; the manifest binds workload/verifier versions, input hash, search region,
seed and limits. Workers select deterministic subregions locally from the task
and worker identity, accepting harmless overlap initially. No central assignment
service is required. Cap manifest lifetime, fetch size, retries and total active
tasks, and verify content hashes before work. Announcements cannot select a new
executable or verifier. Proving a satisfying assignment does not prove that a
worker searched its entire allocated region.

Checking a witness does not establish exhaustive search or elapsed effort.
Monte Carlo and quantized inference need their own adversarial verification
contracts. Replication/spot-check agreement cannot be presented as the same
guarantee as current consensus checks. Rendering consumes verification states;
it does not decide which work earns money.

Keep this lane unrewarded and outside deployed testnet consensus. Before a new
workload receives escrow or affects share work, specify eligibility, cost/weight
calibration, copying resistance, replay protection, verifier denial of service,
data availability, independent C/Go vectors and fork behavior in an isolated
protocol candidate. Such changes require their own network/release decision;
an Observatory release does not implicitly authorize them.
