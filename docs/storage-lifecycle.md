# Local snapshot, pruning and partition lifecycle

Implemented December 4, 2026 behind the experimental authenticated-state
backends. The existing recovery testnet continues unchanged. Mainnet stays
queued and unapproved. These are local development tools; Craig alone operates
production. No production migration, deployment or Git push is part of this work.

The current-state Merkle tree authenticates balances, nonces, share counters,
totals and reward/science continuation. Snapshots persist a checkpoint; archives
preserve old payloads and undo; pruning removes their hot copies; PostgreSQL
partitions make that removal transactional and manageable. Current accounts,
including zero-balance accounts and nonces, and ancestry/routing metadata remain.
Their growth still requires a measured budget.

## Snapshot formats and verification

`CSTLSNP1` is the common C/Go compact current-state format. It contains a fixed
216-byte header, sorted 56-byte account records, a counted continuation of at
most 511 full share messages, and a BLAKE2b-256 trailer. It binds network,
genesis, full tip, height, work, record/account counts, monetary totals, map root
and checkpoint commitment. It excludes keys, identities, host paths and Explorer
reporting fields. Both implementations export the same bytes at the same tip.
The native checker reconstructs the entire authenticated map in a disposable
on-disk database under explicit byte/account limits.

An internally valid compact file is **assumed**, not historically verified.
Existing share headers do not commit to account-state roots. The native verifier
starts an isolated empty development directory, validates proofs and accounting
from genesis to the exact pinned tip, and compares the resulting complete common
checkpoint/work. It never attaches untrusted balances to a running node. Its
private durable verification marker binds the input digest and expected root;
interruption can resume against those same inputs. A mismatch is held and both
stores remain available for investigation. Normal run/export/prune commands
refuse a verifying or failed destination. There is no fast provisional native
serving or background worker scheduler in this release.

`CSTL-PACK1` SQL snapshots contain 16 explicitly allowlisted logical tables,
including reporting fields, raw proofs, canonical metadata and full undo. Each
payload is a stream of u32-big-endian lengths plus JSON rows. The canonical JSON
manifest binds every section's byte count, row count and SHA256. Readers require
an external manifest pin and enforce nonzero limits, a fixed file allowlist,
regular files, no symlinks/traversal, no extra sections and complete EOF/digests.
There is no decompression. Export uses a consistent SQL snapshot and creates a
new fsynced bundle; the manifest is published last. Interrupted destinations
and staging directories remain for diagnosis and cannot be silently overwritten.

SQL import creates a **new schema in one transaction**, validates every account
and context against the checkpoint, and publishes status `assumed`. Ordinary
Store open and authenticated-account/history readers refuse it. Verification
uses a distinct initially empty schema and independently replays all historical
proofs/accounting. Each budgeted invocation records its cursor durably. It
compares all logical tables, account/reporting fields, totals, roots and proof
progress before atomic promotion to `verified`, with basis
`independent-genesis-replay`. Mismatch becomes `failed`; transient database or
availability errors keep resumable progress. A recomputed root over false
balances cannot pass this replay check. Verification state is not transferable
as publisher trust.

SQL bundles currently include **complete history**. Export from a pruned source
requires explicit `restore-history` first, including canonical undo. This uses
bounded working memory but can require lifetime history, temporary disk and WAL.
Compact common exports work from current state after pruning, but do not import
Explorer historical indexes. No reduction in total genesis-validation work or
trusted fast bootstrap is claimed.

## Archive publication and pruning

SQL `archive-range` writes two immutable bundles from the same consistent read,
including every retained fork in the range, proof records, public outcomes and
canonical undo. Manifests bind the range and canonical boundary IDs. Before
pruning, both full copies must verify, every source row must still have the same
count/length/digest, boundary IDs must still match, and a locally exported snapshot
witness must cover the prefix on the same canonical branch. Pruning proceeds in
contiguous old ranges outside continuation context. Dependent partitions detach
and drop, undo moves out of the hot store, and the coverage/undo floor publishes
in one transaction. Failure rolls back the complete SQL operation.

Native `CSTLCOL1` segments use namespace/key-addressed records with network and
genesis binding, record hashes and an entire-file hash. Two fsynced, fully
verified, create-only copies precede publication of compact archive locators in
LMDB. A compact snapshot witness must equal the locally validated checkpoint.
All accepted old payloads, including side branches, and old canonical undo are
eligible; bounded context, current state and ID/canonical routing indexes remain
hot. Older parent/header/work reads resolve the archived entry records.
Chain and account state occupy **two LMDB environments**: their pruning commits
are individually atomic, not one cross-environment transaction. Failure may
leave safe partial pruning; each published locator already has two durable
copies and the current checkpoint remains unchanged. Retrying with the same
roots is supported; changing archive-root configuration is refused.

Both backends require different filesystem devices for the two copies by
default. `--qa-same-filesystem` explicitly permits disposable local testing only.
Different devices are an enforceable minimum, not proof of separate hosts,
credentials, power or backup failure domains. Offhost copying, monitoring,
retention and recovery exercises remain operator/capacity qualification work.
Keep archives while any database or backup references them. There is no archive
garbage collector in this version.

SQL lookup currently scans the requested segment with bounded row buffers;
rehydration restores a complete range. Segment sizing therefore affects recovery
latency, SQL/WAL work and temporary space. Native maintenance also scans retained
metadata to select old records. These paths need larger-history timing and I/O
qualification; they are not claimed to have constant work in lifetime height.

A missing or corrupt copy falls back to the other verified copy. Losing both
returns an explicit recoverable archive-unavailable error. A missing old record
is never treated as proof that a branch or account is absent. Deep reorganization
preflight reads all required journals before rewind; a retention boundary is
never a finality rule. Restoring availability permits retry. SQL rehydrates an
old range transactionally when new branch data enters it. Archived journals
validate both before/after checkpoints and regenerate the new branch normally.

LMDB pruning frees pages for reuse; it does not immediately shrink `data.mdb`.
A separately rehearsed stopped compact-copy/restore procedure is needed to
reclaim its physical file size. The native development tool can explicitly
remove its own copied flat input fixture after successful pruning. The original
corpus is untouched. The Go offline harness retains its pinned full input file;
its directory footprint is not a pruned-validator capacity measurement.

## PostgreSQL layout and coverage

Migration copies into a **new schema** and leaves the source intact for rollback.
Shares, transactions, claims, payouts, science payouts and verified proof blobs
are height-range partitioned. Composite height keys/FKs preserve relationships;
a retained global share route binds ID, height and raw hash. Transaction/claim
UID checks bind share ID and row index. Migration compares every logical row in
both directions with `EXCEPT ALL` before committing. New writes create or hydrate
the required ranges. The default serving backend remains unchanged.

`/api/coverage` describes hot/cold height ranges and manifest identities without
private archive paths. Historical queries conservatively return explicit cold
coverage when any required history is archived; this version does not present
a transparent archive-backed address search. A current authenticated account
can still be returned with `txs:null`, `payouts:null` and `historical_coverage`.
Share/database availability failures return 503 rather than a false 404. A
current balance and complete searchable lifetime history are distinct readiness
conditions.

## Local commands and rollback

Build testnet-v5 tools with `make state-sql-dev constella-state-dev`; use
`make state-sql-dev-mainnet constella-state-dev-mainnet` only for an isolated
mainnet-profile fixture. Commands expose no HTTP/P2P listener, wallet or miner.
Select a private local Unix-socket PostgreSQL fixture explicitly:

```sh
export CONSTELLA_STATE_DEV_SOCKET=/absolute/private/postgres/socket
export CONSTELLA_STATE_DEV_DATABASE=state_dev
export CONSTELLA_STATE_DEV_USER=constella
./constella-state-explorer-dev init /absolute/public.history /new/private/sql-source
./constella-state-explorer-dev run /new/private/sql-source
```

The database must satisfy the CLI's development-name guard; destinations must
be new private directories. Substitute actual reviewed pins and explicit budgets
below. They are inputs, not values to learn silently from a downloaded bundle.

```text
state-explorer common-export DIR NEW_FILE MAX_BYTES MAX_ACCOUNTS
state-explorer snapshot-export DIR NEW_BUNDLE MAX_BYTES MAX_ROWS
state-explorer snapshot-import BUNDLE EXTERNAL_MANIFEST_SHA256 NEW_DIR
state-explorer snapshot-verify DIR MAX_RECORDS
state-explorer snapshot-status DIR
state-explorer partition-copy SOURCE_DIR NEW_DIR HEIGHT_SPAN
state-explorer archive-range DIR LOW NEW_A NEW_B MAX_BYTES MAX_ROWS
state-explorer prune-range DIR LOW A B ARCHIVE_PIN SNAPSHOT SNAPSHOT_PIN
state-explorer coverage DIR
state-explorer restore-range DIR LOW
state-explorer restore-history DIR MAX_UNDO

constella-state-dev snapshot-export DIR NEW_FILE MAX_BYTES
constella-state-dev snapshot-check FILE MAX_BYTES MAX_ACCOUNTS
constella-state-dev verify-snapshot FILE RAW_HISTORY NEW_DIR MAX_BYTES MAX_ACCOUNTS
constella-state-dev verify-resume FILE DIR MAX_BYTES MAX_ACCOUNTS
constella-state-dev prune DIR BEFORE_HEIGHT EXISTING_A EXISTING_B WITNESS MAX_BYTES
```

Expected results: import says `assumed` and `serving:false`; ordinary run is
held. Budgeted SQL verification says `verifying` with advancing cursor, then
`verified`. Native integrity check says `assumed`; independent replay says
`verified`. After partitioning/pruning, tip/root/checkpoint/totals stay identical,
coverage changes to cold, and missing archives produce availability errors.
`restore-history` returns all archived payloads and canonical undo to SQL and
sets the undo floor to zero. It is a deliberate expensive recovery/export action.

Migration rollback: use the untouched source development schema/marker, retaining
both destinations and their pins. Pruning rollback: restore archive availability
first, then materialize SQL history under an explicit undo/disk budget. Native
pruning remains usable through archive locators; a stopped full pre-prune backup
or independent genesis replay into a new directory supplies an unpruned rollback.
Never delete a referenced archive or rewrite a failed verification marker to
force service. A failed import schema is transactionally absent; successful
assumed imports and failed replay stores remain isolated. Inspect their exact
random schema names before any deliberate fixture cleanup.

## Qualification and remaining gates

Run `make state-lifecycle-test` with `EXPLORER_TEST_DB` set to a disposable SQL
fixture. It includes native ledger/archive tests and race-enabled SQL snapshot,
partition and archive tests. `tools/qualify-storage-lifecycle.py` runs finite
real-proof C/Go lifecycle comparisons; all destinations are new and failures
retain logs. Evidence for this implementation is under
`release/local/storage-lifecycle-EXAMPLE/`.

No ten-year disk bound, native ARM run, sustained cold-query latency, cgroup
memory peak, Lightsail IOPS or offhost archive availability is established by
these local fixtures. Parent-state commitments, reviewed 64-bit science counters,
network activation, automatic archive transport, compact SQL bootstrap and
full-hardware exhaustion/restore qualification remain separate work. Keep the
20-GiB reserve and storage alerts in the hosting plan; an 80-GiB disk is not a
ten-year full archive. This implementation enables measured lifecycle tests;
it does not authorize production activation.

The December 4 real-proof fixture contains 2,049 accepted shares, 16,385 accounts
and 32,768 payments. C and Go compact exports are byte-identical at 1,587,044
bytes (SHA256 `3fa9671e9a0ffc7f77232f411d55764105d427f38d4292d3834c2405b58c9e9f`).
Both independently replayed from genesis. The common map root remains
`17bbed5b2c6cc0f41eb228840418b00aac9bd5472f9e0fba8ebe5eef8bba02ea`.

Pruning the first range leaves 1,794 hot SQL share rows and 1,794 hot journals,
with undo floor 255 and all 2,049 ID routes retained. It preserves all current
accounts, 33,285 map nodes, totals, tip and checkpoint. Restoration compared all
16 logical tables against the untouched source. After PostgreSQL restart and a
cold-schema backup restored into a separate database, archive retrieval and full
history materialization passed. The restored state matched every account, every
map node, six public tables and 64 public account proofs against original replay.
A stopped native pruned-directory copy also reopened successfully. The 450-share
retention-crossing fork tests use explicitly synthetic storage/accounting inputs;
their success is not a claim of generating long competing proof-valid branches.

The primary fixture used a private 384-MiB, 0.25-CPU PostgreSQL container; the
complete functional/race suite used a separate private 384-MiB, one-CPU fixture.
Their archive mirrors deliberately shared a filesystem for QA. Restart timings
use warm local OS caches. Current relation/WAL/archive/file measurements are
separate in `storage-metrics.json`; the full SQL bundles are 78,539,089 bytes each.
Small-fixture partition overhead is material, and LMDB files retain their
allocated pages. These numbers do not establish a production disk saving, peak
combined RAM or a ten-year operating profile.
