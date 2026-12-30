> December 4, 2026: the local experimental snapshot/archive/partition lifecycle
> is implemented. See [formats, commands, rollback and limits](storage-lifecycle.md).
> The earlier proposal text below remains design context; public activation and
> ten-year capacity qualification are still pending.

> December 3, 2026 — Craig queued mainnet cutover and selected the ten-year
> storage architecture as the active project. Keep the existing recovery testnet
> running; do not retire it or commission mainnet. Existing packets are retained
> unchanged. See [the active storage plan](ten-year-storage.md) and
> [mainnet queue](mainnet-queue.md). Older timing and retirement instructions below
> apply only if Craig later resumes and approves cutover.

# Snapshot synchronization proposal

Recorded November 3, 2026. **Design and implementation plan; not an implemented
or approved bootstrap mode.** Craig requested work on newcomer synchronization
while recovery testnet `743c9132822e62ea` grows toward height 500,000. That live
history and its planned reboot test remain the baseline. Develop and qualify
snapshots using separate local fixtures and new data directories.

## Intended result

A new operator can obtain an authenticated public checkpoint, catch up with the
network, and independently validate the earlier history afterward. Show clearly
whether historical validation is pending, complete, or failed. Ordinary restart
continues to use the node's own durable state and never starts an unsolicited
historical rebuild.

The first prototype is a complete-history bootstrap bundle, not a compact
state-only snapshot. This can reduce time before catch-up without claiming to
reduce total historical download or validation work. A compact snapshot is a
later storage/synchronization project with additional requirements below.

## Existing implementation and the trust boundary

- C recovery restores accepted messages, ancestry/indexes, accounts and undo
  from LMDB. Explorer restores equivalent state and derived indexes from
  PostgreSQL. These are checkpoints of work the local process already validated;
  they are not network snapshot importers. See [recovery](recovery.md).
- `src/share.h` commits transactions and science claims through `tx_root`.
  It contains no commitment to the resulting account state. A genuine base
  share hash therefore does not prove that a supplied balance table is correct.
- Recovery record hashes and the XOR account accumulators in
  `src/ledger_lmdb.inc` and `explorer/internal/store/recovery.go` detect local
  corruption. They are not publisher authentication or a suitable substitute
  for a reviewed public snapshot commitment.
- Reward/science continuation needs ancestry as well as balances. Current
  recovery reconstructs up to 512 shares of context, including the earlier
  science claims in the applicable epoch. Tail length must be derived from the
  rules version, not guessed from a fixed count of recent blocks.
- C and Go store different local account/index details. A common-state digest
  needs an explicit schema; their current database hashes are not interchangeable.

Snapshot trust must be explicit. A checksum supplied by the same untrusted
download server authenticates nothing. A signature authenticates the publisher,
not the correctness of that publisher's accounting. Several agreeing peers or
several keys controlled by the same operator do not establish independent trust.

## Proposed testnet policy

Snapshot import is an explicit operator choice. Genesis validation remains
available. Pin an approved manifest digest through an authenticated release or
an explicitly selected publisher key; never silently learn trust from a mirror,
peer count, DNS answer or the downloaded bundle itself. The exact publisher/key
policy remains a release decision; this document provisions no signing keys.

Require matching exports from independently replayed C and Go reference states
at the **same full base hash** before approving a test bundle. This gives
implementation diversity. Two implementations run by Craig still share an
operator and do not constitute independent publisher governance.

Default policy for the prototype:

1. Import into a new, isolated, offline destination. No mining or wallet/account
   service is enabled by the import tool.
2. After import checks and provisional-state support are qualified, permit
   validation/catch-up while independently rebuilding history in a separate
   state store with a bounded resource budget.
3. Mark the base as assumed until the independent replay reaches that exact
   hash and the complete specified state/context digests match. A matching tip
   alone is insufficient. Mining stays disabled until this verification passes.
4. Existing clients that cannot distinguish provisional account state must not
   receive it as an ordinary verified balance. Keep those replies unavailable
   until verified, or add an explicitly reviewed client/protocol capability.
5. On mismatch, stop use of provisional state, preserve both stores and the
   evidence, and report failure. Never change the expected digest to match the
   downloaded state or quietly continue with it.

An opt-in trusted bootstrap is a client feature, not a change to valid shares,
balances, fork choice, or chain identity. Adding a state commitment to consensus
would be a different proposal requiring separate review and network planning.

## Bundle and state commitment

Specify a versioned logical export before designing a native database importer.
Do not distribute an operator backup as a public snapshot. Public bundles have
a strict allowlist; exclude wallet/spending keys, node identities, credentials,
private environment/configuration, peer metadata and host-specific paths.

The approved manifest must bind:

- Format/rules/recovery versions, chain ID and complete genesis hash.
- Base share hash, height and cumulative work. Height is not a unique identity;
  cumulative work supplied in a manifest is not independently proved by a signature.
- Export progress showing that accepted proof state and accounting refer to
  the same canonical base; no mixed snapshots from two commit points.
- A deterministic digest over all common account fields and ledger totals,
  including balances, nonces, share counters, escrow and science/accounting
  counters. Define Go-only reporting fields separately and verify them too when
  packaging an Explorer index.
- A digest of required ancestry, reward and science deduplication context, plus
  the complete-history/index/undo sections required by this first format.
- Every payload's digest, byte length and record count, compatible software
  revisions, and the manifest's authentication policy.

Use domain-separated cryptographic hashing over an unambiguous, versioned
encoding with explicit integer widths and byte order. Sort common accounts by
raw address and reject duplicate addresses, noncanonical records, overflow,
trailing data, unknown required sections and inconsistent counts. Do not sign
an ambiguous pretty-printed JSON document or use the existing XOR accumulator
as the public authentication root. Define fixed vectors before freezing a format.

Export from a stopped disposable source copy initially. Later online export
requires a qualified consistent read transaction and bounded writer/storage
impact. Never stop a live miner just to obtain a development fixture.

Import verifies authentication and declared limits, then validates contents in
a staging directory. Refuse existing destinations, symlinks, path traversal,
special files and unsafe archive expansion. Bound both compressed and expanded
sizes, record counts, memory, disk and processing time. Flush payloads and the
directory before atomic publication. Never overwrite an operator's current
database or copy someone else's private identity into a new node.

## Validation lifecycle and forks

Persist explicit states: staging, assumed/catching-up, verifying-history,
verified, or failed. Persist base hash and independent validation progress.
Process/database restart resumes those states and cursors without repeating
already committed work or mislabeling assumed history as validated.

Background validation uses a distinct directory/database and exclusive writer.
The current C recovery implementation has process-global storage state; a
separate worker process is the initial isolation direction, not a second writer
opened through the existing API. Budget combined foreground/background CPU,
RAM, disk, I/O and temporary duplication. Background validation must not starve
current-chain validation or recreate the old PostgreSQL connection exhaustion.

Validate every required historical proof and accounting transition from genesis.
At the pinned base hash, compare the common-state digest, required tail/context
and reporting state. Promote to verified only after an atomic durable record of
that result. Resume ordinary incremental catch-up without changing fork choice.

A snapshot base is not finality. Before verification completes, a preferred
branch that diverges before the base invalidates that provisional path: hold
its use and recover through independently validated history or another approved
base. Never reject a valid higher-work branch merely because it predates the
snapshot. Complete-history prototypes retain historical records and undo;
compact snapshots cannot assume that support exists automatically.

## Explorer coverage and compact snapshots

An account checkpoint does not contain historical transactions, payout rows,
search results or all Explorer indexes. Track current-state readiness separately
from historical-index completeness. Missing coverage must be visible and must
not be reported as zero historical activity. A public Explorer bootstrap needs
its own qualified derived-index export or historical index reconstruction.

The current chain APIs assume retained ancestry, canonical-height lookup,
historical message serving and reorg undo. Loading balances plus a recent tail
cannot satisfy those contracts. Before a compact format is implemented, specify
and test partial-history serving, chain/locator behavior, ancestry and work
verification, fetching older branches, undo reconstruction and base-crossing
reorganizations. Constella's prime-proof verification also has a real CPU cost;
do not assume a Bitcoin-style header download is cheap or sufficient here.

Keeping full history in the first format avoids adding an undocumented pruning
boundary. Compact bootstrap and pruning remain separate milestones, not claimed
features of the present recovery release.

## Work while the live chain grows

| Milestone | Concrete deliverable and exit condition |
| --- | --- |
| 1. State specification | Common C/Go state schema, canonical digest vectors, authentication/threat model, consistent export boundary, and test fixtures from separate replayed stores; no import bypass yet |
| 2. Offline bundle prototype | Key-free complete-history export, manifest verification and staged import into a new store; exact state equality with genesis replay, rejection cases and atomic publication demonstrated |
| 3. Catch-up and independent verification | Explicit provisional status, isolated background worker, restartable progress, held mining/account replies, mismatch shutdown and correct promotion after common-hash equality |
| 4. Capacity and networking | Native AMD64/ARM64 qualification on declared limits; progressively 10/25/100 peers, staggered and simultaneous joins, connection churn, latency, seed loss and partitions |
| 5. Newcomer rehearsal | Fresh testnet node bootstrap from a separately approved bundle, measured against genesis sync; operator instructions, rollback and independent review before any live rollout |
| 6. Compact format | Separate design/qualification for partial history, reorgs, proof/index coverage and history availability, informed by the complete-history measurements |

The live 500,000-height reboot remains its own qualification: capture full tip,
accounts, counts and database sizes; Craig reboots Lightsail; verify durable
restart, bounded unfinished-tail catch-up and measured time to healthy service.
Do not install snapshot code on that baseline to accelerate a failing restart.
The existing retired 523,543-record fixture can qualify historical-format tools;
it is foreign to the new testnet and must never be represented as its snapshot.

## Required failure and performance evidence

Cover forged/unapproved manifests and publisher keys, recomputed checksums over
false balances/nonces, foreign genesis/chain/version, same-height wrong branch,
stale bases, mismatched progress, truncated/oversized/duplicate records, missing
reward/epoch context, tampered totals, path traversal and secret leakage.

Exercise process loss during export, download, import, publication and background
validation; PostgreSQL restart, disk/map exhaustion, validation mismatch,
base-crossing reorgs, snapshot-server loss and recovery from a previously failed
attempt. Original data must survive every refusal. Prove provisional state never
looks fully verified to wallets or the monitoring/account-agreement checks.

Compare snapshot and genesis paths at a common full hash, including ordinary
transactions/nonces, competing branches, payout windows, science epoch
boundaries and duplicate claims. Include many accounts/transactions in addition
to the small-account historical fixture. Record total downloaded bytes, import
and usable/fully-verified timings, proof counts, p95/p99 serving latency and lag,
peak combined RAM, storage/WAL growth and cleanup behavior. Set numerical
acceptance limits on declared hardware before a deployment qualification run;
do not extrapolate a timing from the current small account set into a guarantee.

## Primary reference

Bitcoin Core's [AssumeUTXO design](https://github.com/bitcoin/bitcoin/blob/master/doc/design/assumeutxo.md)
separates snapshot catch-up from background historical validation and durable
promotion. Its [usage documentation](https://github.com/bitcoin/bitcoin/blob/master/doc/assumeutxo.md)
also describes pinned snapshot hashes, temporary storage duplication and the
limits for historical indexes. These inform this proposal; Constella uses an
account/share/science model and cannot reuse a Bitcoin UTXO snapshot format.
