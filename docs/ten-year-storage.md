> December 4, 2026: the local experimental snapshot/archive/partition lifecycle
> is implemented. See [formats, commands, rollback and limits](storage-lifecycle.md).
> The earlier proposal text below remains design context; public activation and
> ten-year capacity qualification are still pending.

# Ten-year storage architecture

**December 27, 2026.** [Milestone 6 passed on the isolated development profile](state-v6-development.md).
Milestone 7 remains open. No public network or service has switched protocols.

Active December 3, 2026, following Craig's explicit approval. Mainnet cutover is
[queued](mainnet-queue.md); the existing recovery testnet continues unchanged.
Implement and qualify changes locally before deciding how to introduce them
on a public network. This document distinguishes implementation from targets;
the machine-readable milestone record is `release/storage-roadmap.json`.

## Required result

An ordinary validator must not retain every historical payment, science claim,
account version and undo record indefinitely. It must retain current consensus
state on disk with bounded memory caches, independently validate new shares,
and recover through a preferred branch that crosses its local retention range.
Archival nodes preserve complete historical verification data. The Explorer
retains searchable coverage under a separately measured PostgreSQL budget.

Neither a Merkle root nor a snapshot removes the need for data availability,
initial validation, growing current state, backups, or database maintenance.
The target is bounded local *historical* storage, with explicitly budgeted
growth in live accounts and retained chain metadata. No fixed total disk-size
promise is possible without bounding those quantities too.

## Network and trust contracts

Existing v3/v4/v5/recovery-testnet profiles, raw wire encodings, signatures,
proof-of-work seeds, databases and immutable packets remain unchanged during
foundation development. The disk backend is compiled only with the explicit
`CONSTELLA_STATE_LEDGER=1` development flag. Shared account arithmetic and node/
mempool readers now use owned account values, with existing profiles covered by
regression/interop tests; their default storage backend and wire rules remain
unchanged. No development executable is deployed.
Do not reinterpret an old `tx_root` as a Merkle root or replace the local XOR
recovery checksum with a publicly authenticated state commitment by renaming it.

A future protocol revision must commit to the **parent's validated state**.
The current share's proof determines whether it is a reward block, which affects
resulting balances and escrow. Placing the resulting state root in that same
share's proof seed would create a circular dependency. A child can instead
commit to the already determined parent state, including its parent tip ID.
Genesis requires a specified no-parent sentinel in its header; it cannot commit
to a checkpoint containing its own not-yet-known genesis ID. Compute the initial
checkpoint after establishing that genesis ID, then require its commitment in
the first child. Root validation must occur against the appropriate fork's
parent, not just the local canonical tip. This is a development-protocol design
requirement, not a change to any existing genesis or share encoding.

State commitments bind an exact network/genesis, parent tip/height, schema,
account count, account contents, monetary totals, and all reward/science
continuation context. Include balance and nonce and any field that affects
future validation; exclude Go-only Explorer reporting fields from the common
consensus encoding. Specify encodings and vectors in C, Go and an independent
oracle before assigning a new network identity or activating new rules.

A root proves correspondence to committed data, not validity of the history
that produced it. Snapshot consumers must identify the basis for accepting the
root. Independently validated imports and provisional imports with separate
background historical validation are different states. Provisional must never
be reported as fully validated, and validation failures must stop serving it.
No automatic trust in one publisher, a majority of peers, or a downloaded hash.

## Authenticated current-state map

The experimental implementation uses a compressed binary radix Merkle tree
over 256-bit keys and 256-bit value digests. Empty paths are implicit. A tree
with N records contains exactly N leaves and N-1 branches, rather than storing
256 physical nodes per account. Replacing a value overwrites the affected
current nodes; it does not accumulate a persistent historical version of the
tree. Updates and root publication must be atomic in the owning transaction.
Undo/checkpoint retention is an independent, bounded design problem.

Locations are `u16be(depth) || masked_prefix[32]`. Depths 0..255 represent
branches; depth 256 represents a full-key leaf. A reference is the location
followed by its 32-byte hash. A branch stores left and right references; a leaf
stores its 32-byte value digest. References must have zero unused prefix bits.
Children must extend their parent's prefix, with left bit 0 and right bit 1.
Compress every unary path so roots are independent of insertion/deletion order.

Hash encodings, using BLAKE2b-256 and literal ASCII domains without NULs:

| Item | Hashed bytes |
| --- | --- |
| Leaf | `CSTL-STATE1-LEAF || location[34] || value_digest[32]` |
| Branch | `CSTL-STATE1-BRANCH || location[34] || left_ref[66] || right_ref[66]` |
| Nonempty root | `CSTL-STATE1-ROOT || root_ref[66]` |
| Empty root | `CSTL-STATE1-EMPTY` |

An empty reference has depth 257 and zero prefix/hash. It is only a root or
empty proof terminal, never a branch child. The root wrapper commits to subtree
position as well as contents. This is essential to sound absence proofs.

An inclusion proof supplies the leaf value digest and sibling references on
its path. An absence proof supplies an empty tree or a terminal subtree whose
committed prefix differs from the queried key. Every proof is relative to an
externally established root. It does not authenticate that root itself.

The proof encoding is `STP1 || terminal_ref[66] || value_digest[32] ||
u16be(step_count) || steps`. Each step is `u16be(parent_depth) || sibling_ref`;
steps run root to terminal, with strictly increasing depths. Absence values
are zero. Maximum depth is 256, maximum encoded proof 17512 bytes. Reject extra
bytes, invalid prefixes, unary branches, impossible depths and tampered roots.
Database read failures and missing/corrupt nodes are local errors, never
evidence that a queried account does not exist.

Typed experimental commitments are implemented in `state_commitment.c` and
Go `statetree/commitment.go`, with independent Python vectors. Keys hash
`CSTL-STATE1-KEY || kind_u8 || logical_key[32]`. Kind 0 is an account address;
kind 1 is the all-zero singleton totals key; kind 2 uses 24 zero bytes followed
by the context height as u64 big endian. Values hash these exact encodings:

| Value | Domain and data |
| --- | --- |
| Account | `CSTL-STATE1-ACCOUNT || address[32] || balance_u64le || nonce_u64le || shares_u64le` |
| Totals | `CSTL-STATE1-TOTALS || escrow_u64le || txs_u64le || sci_paid_u64le || blocks_u64le || sci_claims_u64le` |
| Context | `CSTL-STATE1-CONTEXT || height_u64le || share_id[32] || raw_length_u32le || raw` |
| Checkpoint | `CSTL-STATE1-CHECKPOINT || network[8] || genesis[32] || tip[32] || height_u64le || account_count_u64le || record_count_u64le || map_root[32]` |

All domains are literal ASCII without NULs. Context input is bounded at 4096
bytes; a future larger share format requires deliberate review. Existing
32-bit counters can be widened without changing values for this encoding; no
existing protocol/storage counter is changed by these helpers. The checkpoint
digest is separate from the map root and binds network, genesis and claimed
coverage. Encoders do not establish that totals or continuation context are
complete or valid. The isolated C and SQL ledgers now validate transitions and
schema context locally; untrusted snapshot acceptance remains milestone 3.

The C LMDB adapter uses a new development directory and format marker. It refuses
an existing unrelated environment. Node/root writes use synchronous LMDB commit;
any write failure poisons and aborts the transaction. The explicit map limit is
independent of the old recovery backend's 32/64-GiB defaults. This adapter does
not open, migrate, prune or modify any deployed node's recovery database.

Current account preimages are also stored on disk, addressed directly by public
address, with owned reads and an authenticated tree lookup on every read.
Preimages, changed nodes and root publication share one transaction. Failure
poisons that transaction. The API retains zero balances and their nonces;
removing an apparently empty account could re-enable old signed payments.
The Go account API exposes the same owned records and commitment checks with
an external transactional storage interface. These APIs are implemented, but
the standard network builds still use their original storage backends. An
[offline C validator](disk-ledger-integration.md) now integrates owned account
IO, authenticated state, bounded continuation context, atomic checkpoints and
address-based disk undo without an all-account heap map. The
[offline Explorer SQL backend](authenticated-sql-integration.md) now provides
the same shared arithmetic, authenticated owned reads, atomic public outcomes,
bounded continuation, durable undo and matching C/Go/Python roots. Both are
explicit development backends. The standard serving Explorer retains its
original current-account cache until a separate service activation is prepared.

## Ordinary validator and archive storage

Integrate disk-backed accounts with owned reads and a bounded dirty cache.
Validation must obtain the same results on hot/cold cache paths. Account
preimages, tree changes, monetary totals, continuation context, undo and the
published accounting tip belong to one atomic transition. Reference full replay
remains the test oracle, not the ordinary restart strategy. Historical account
versions are retained only under explicit undo/checkpoint policy.

Initially keep existing raw history while validating authenticated roots.
Pruning is enabled only after archive-backed recovery passes. A retention window
is a local policy, never a consensus finality limit. A better-work branch that
crosses it must trigger held validation and fetch/revalidation from a verified
checkpoint or genesis; it must not be rejected because data is absent locally.
Unavailable archives produce an explicit recoverable availability failure.

Archive immutable height-range segments with network/genesis, full boundary
IDs, exact record counts, lengths and hashes; bound decoding and decompression.
Preserve side-branch data needed for the advertised archive coverage and define
how a requested noncanonical branch is fetched. A hash checks obtained bytes;
it does not guarantee they remain available. Preserve at least two independently
stored complete archive copies and exercise a missing/corrupt-copy recovery.
Do not delete local history merely because one upload returned success.

Keep required headers/work/ancestry indexes behind disk lookups. Header/index
growth remains in the budget even when payload history is pruned. A snapshot
must contain the complete deterministic continuation context, not just balances.
Current rules can need up to 512 prior shares; derive and test the actual bound
across reward windows, epoch boundaries, duplicate claims and reorganizations.

## Explorer and PostgreSQL

Keep PostgreSQL. Separate current account/validation state from historical
search tables. Design height-range partitioning jointly with share IDs, unique
constraints, foreign keys, fork updates and durable validation indexes; existing
`id` primary keys cannot simply be declared range-partitioned without review.
Historical address/transaction lookups need explicit cross-partition indexes or
an archive lookup path. Display coverage gaps; missing history is not zero use.

Partitioning provides maintenance units, not compression or permission to
delete source history. Cold-tier movement needs measured query behavior and
verified source archives. Set bounded WAL retention, backup retention and query
budgets, and schedule compatible PostgreSQL upgrades over the ten-year horizon.
Each migration must preserve a full rebuild/validation path and a rollback plan.

## Numerical qualification targets

These are engineering targets for local qualification, not measured guarantees
or a new hardware purchase. Start with the already planned 4-GiB/two-vCPU host;
retain node 512 MiB, Explorer 1536 MiB and PostgreSQL 384 MiB service budgets.
Account caches and tree paths must not scale with account cardinality. Exercise
100k and 1m accounts; extend until the declared supported live-state limit is
measured. Record disk bytes per current account and per update, including undo.

Use ten 365-day years: 78,840,000 canonical shares at target spacing, before
forks; at most sixteen payments/share gives 1,261,440,000 canonical payment
slots at that spacing. Target spacing is not a strict wall-clock ingestion cap.
Test empty, typical and full payload mixes, maximum science lanes, forks and
adversarial account creation. Fixtures that bypass proof validation must be
labelled as storage/accounting tests, not whole-system consensus qualification.

For every declared operating profile, report active payload, current-state,
header/index, undo, SQL/index, retained WAL, archive and backup bytes separately.
Include temporary restore/reindex copies and OS/images/logs. Keep the existing
20-GiB free-space planning reserve and 60/70/80% investigation/action/critical
thresholds for the current host. Do not claim 80 GiB is a ten-year full archive.
Generated cumulative WAL is not retained WAL.

Retain API p95/p99 <=2s, current serving agreement after restart <=60s, and
declared catch-up limits. Add measured initial validation, snapshot export/import,
archive-backed deep-reorg and blank-host restore times with explicit maxima
before qualification; record cold as well as warm results. Check fixed service
limits on matching hardware, native AMD64/ARM64 and sustained mixed workloads.

## Implementation milestones and release gate

1. Preserve mainnet queue; implement authenticated C/Go current-state map,
   independent root/proof vectors, transactional storage and fault regressions.
2. Specify typed consensus leaves/checkpoint bindings; integrate disk-backed
   accounts and tree transitions behind a separate development mode. Differential
   replay, forks and restart must match all original accounts/totals.
3. Implement bounded, authenticated snapshot export/import, coverage/lifecycle
   states and resumable independent historical validation. Refuse partial or
   foreign-chain imports and retain source data on every failure.
4. Implement segmented archives, verified retrieval, bounded undo/checkpoint
   retention and opt-in local pruning, including retention-crossing reorgs.
5. Implement Explorer historical partition/migration and cold-coverage handling,
   with every-row rebuild comparison and migration rollback.
6. Specify/implement parent-state commitments on a distinct development network;
   widen derived counters where required; qualify C/Go/wallet interoperability,
   fork state validation and network refusal.
7. Qualify the ten-year profile and actual growth limits; test exhaustion,
   corruption, process/DB loss, unavailable archives, native platforms and restore.
8. Revisit genesis/activation, repeat affected release checks, and prepare a new
   immutable mainnet packet for Craig. Never deploy or push on his behalf.

No milestone is complete merely because a design is written. Passing map proofs
does not qualify snapshots, pruning, the new protocol or ten-year capacity.

The December 4 integration review also identified a concrete counter gate:
`ledger_t.sci_claims` and the current Go equivalent are uint32. A science claim
can count again in a later reward block's payout window, so this counter is not
bounded by the number of unique stored claims. At the maximum 512 counted claims
per reward block, uint32 accommodates only 8388607 complete such blocks before
the next addition can fail. This is an admissible stress envelope, not a forecast
of block frequency. Development v6 uses 64-bit counts with C and Go overflow tests.
The isolated v5 integration preserves its historical semantics. Repeat these
checks for the eventual release and qualify the remaining growth limits.

## Initial implementation evidence

The isolated state-map tests compare incremental C/Go changes with an independent
sorted Python rebuild. Nine map vectors cover empty, singleton, first/last-bit
splits, updates, collapse and absence. Twenty-four typed vectors cover namespace
separation, maximum integers, bounded context and every checkpoint binding.
Regressions include 256-step paths, tampered/truncated/extra-byte proofs,
disk account ownership, raw-record/node corruption, missing nodes, abort,
process loss before commit, map exhaustion and explicit larger-map reopening.

The first 100000-account local synthetic storage probe created every account,
updated all accounts, closed/reopened the database and checked every balance,
nonce and share count. Its root exactly matched the independent Python full
rebuild. It retained 199999 tree nodes, allocated 74297344 bytes including account
preimages and LMDB overhead, and observed 88092 KiB maximum process RSS. Two
write passes took 65.922 s; all post-reopen reads took 2.411 s. These are local
storage-engine measurements, including OS-managed mmap pages, not cgroup memory,
physical cold disk, whole-system performance, native ARM or million-account
qualification. The reference process's memory is excluded. Evidence is retained
at `release/local/ten-year-storage-EXAMPLE/scale-100000/summary.json`.

Reproduce focused tests from the repository root:

```sh
make state-tree-test
```

The optional `bench_state_tree` accepts a **new disposable directory** and an
account count up to one million. It is not a mining/validator executable and
must never be pointed at deployed node storage. The reference rebuild and
evidence collection are deliberately separate from the ordinary storage API.
