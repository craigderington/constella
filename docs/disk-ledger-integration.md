> December 4, 2026: the local experimental snapshot/archive/partition lifecycle
> is implemented. See [formats, commands, rollback and limits](storage-lifecycle.md).
> The earlier proposal text below remains design context; public activation and
> ten-year capacity qualification are still pending.

# Owned disk accounts and offline validator integration

December 4, 2026. The C portion of storage milestone 2 passes local integration
tests. The [Explorer account/SQL integration](authenticated-sql-integration.md)
now also passes local differential qualification. The existing recovery testnet
is untouched and mainnet remains [queued](mainnet-queue.md). The subsequent
[snapshot/archive lifecycle](storage-lifecycle.md) is implemented locally; new
protocol commitments and long-term capacity qualification remain open.

## Implemented behavior

`ledger_read_account` returns an owned account value with distinct found,
absent and local-error results. Shared payment, reward and science arithmetic
uses owned reads/writes. The default RAM backend remains available as the
ordinary existing-profile backend. The experimental backend is compiled only
with `CONSTELLA_STATE_LEDGER=1` and attached explicitly to an empty ledger with
`ledger_disk_open` after validated chain storage is open.

The disk ledger never populates `ledger_t.a` or its all-account hash index.
Accounts and authenticated tree nodes are read from LMDB. Each transition has
a fixed bounded change journal; no per-height journal or account list is kept
in application RAM. OS-managed mmap pages and overall process/cgroup memory
still require measurement on the intended hardware.

One synchronous transaction commits:

- Account preimages and changed Merkle nodes.
- The monetary totals leaf and complete retained continuation-context leaves.
- Context preimages, tip/height, network/genesis binding and account/leaf counts.
- An address-based undo journal with before-values and prior nonexistence.
- The published checkpoint and tree root.

Read/write/commit failures abort the transaction and reload a complete committed
prefix. Node and mempool callers distinguish local read failure from an unfunded
account. Mempool revalidation preserves announcements on local read errors.
Current-tip account/nonce requests are held when the ledger tip differs from
the chain tip, including a different branch at the same height.

Zero-balance accounts retain their nonces. Reorg undo can restore *prior
nonexistence* only through its integrity-checked journal; it must reproduce the
entire previous checkpoint/root before committing. All required undo records
are preflighted before beginning a reorg. There is no fixed reorganization
depth cutoff, and old undo remains on disk. Bounded archive-backed retention
and pruning are not implemented by this step.

The continuation range starts at the epoch boundary needed to reconstruct the
oldest reward/science window. For the current 256-share parameters this is at
most 511 shares. Ordinary append changes one new context record and expires old
records at epoch boundaries. Undo restores missing context from retained,
validated history. Restart verifies the bounded context against that history
and restores accounting without lifetime proof replay or all-account loading.

## Storage and trust boundary

The separate development ledger directory uses the experimental state-tree
store with a `ledger_records` namespace. Checkpoints are `DLG1` records: the
entry index, network, genesis, exact tip, height, counts, map root, monetary
totals and a domain-separated integrity checksum. Journals are `DUN1` records
binding both complete before/after checkpoints plus unique changed addresses.
All scalars and records have explicit lengths/byte order; no C struct layout
is serialized. Exact offsets and limits are implemented in `ledger_disk.inc`.

This is a checkpoint of work validated by the local process. Its Merkle root
and checksums do not independently authenticate a third-party snapshot or prove
the history behind an untrusted root. Existing share headers do not commit
this state. Parent-state commitments, root verification on each fork and a
distinct development network remain separate protocol work.

Standard network builds do not select this backend and do not migrate existing
recovery databases. The prototype refuses a nonempty generic state store that
lacks a matching ledger checkpoint. Context/undo corruption, missing records,
wrong network/genesis, stale bases and account preimages inconsistent with the
root fail closed; data is not silently reset or truncated.

## Local development commands

Run isolated integration tests:

```sh
make disk-ledger-test
```

The offline validator has no node main loop, peer listener, miner or wallet
commands. `init` copies a raw fixture into a **new** private directory and writes
a network/genesis-bound development marker. It refuses an existing destination.
`run` requires that marker, private permissions and no wallet/node identity or
peer-state files. It refuses symlink directories and foreign markers.

```sh
./constella-state-dev init tests/fixtures/sync-fork.testnet-v5 /tmp/constella-state-example-NEW
./constella-state-dev run /tmp/constella-state-example-NEW
```

The mainnet-profile variant is also an **offline QA tool**, for replaying existing
public deterministic payment fixtures on a clone; it does not launch mainnet:

```sh
make constella-state-dev-mainnet disk-ledger-audit-mainnet
python3 -B tools/qualify-disk-ledger.py \
  --fixture release/local/economic-growth-EXAMPLE/16384.history \
  --out release/local/ten-year-storage-EXAMPLE/economic-NEW \
  --expected-accounts 16385 --expected-txs 32768
```

The QA tool's 2-GiB map is an address-space limit, not a resident-memory claim
or a production ten-year configuration. Input history is read-only and hashed
before/after; all new data belongs to the explicit output directory. Retain
partial output on failure and use another new output directory for a retry.

## Local qualification

- The frozen pre-owned C ledger is retained under
  `tests/fixtures/ledger-v5-before-owned.c`, with separately renamed symbols.
  Tests compare every account and all totals with that independent baseline.
- Rebuild tests independently reconstruct the complete tree in another store,
  reversing account insertion order and including totals and all context.
- Synthetic accounting tests cover self-payments, fee aliases, skipped nonces,
  science dedup, epoch/window boundaries, same-height forks and a deep reorg.
  They do not claim synthetic records have valid proofs/signatures.
- Real retained proof fixtures validate and restart without old proof replay.
- Eighteen before/after-write faults, a failed commit and process exit on both
  sides of real commits preserve atomic prefixes through deep undo/reapplication.
- Missing/corrupt journals, wrong network binding and corrupted account
  preimages are refused. Mempool tests distinguish IO failure from absence.
- CLI tests cover import/restart, unchanged source, overwrite/marker/network/
  permission/symlink/private-identity refusal, and absence without false errors.
- Clang ASan/UBSan passed the complete C disk-ledger fault suite.
- Existing C regressions, recovery tests, all six protocol profiles and real
  C/Go race/interop/flood checks passed. The state-map C/Go/Python tests passed.

The real December 1 fixture passed in the new offline validator: 2049 fully
validated shares, 16385 accounts and 32768 applied payments. Every account and
total matched the frozen original ledger. Python independently reconstructed
all 16643 state leaves (including 257 context records) and both map/checkpoint
hashes. Initial validation plus state construction took 209.462 s; a subsequent
warm restart restored the identical checkpoint in 0.032 s. This is a local
sample, not cold hardware, deployment latency or service-budget qualification.
Allocated chain/ledger LMDB files were 9048064 and 20770816 bytes; source-copy
and other files are additional. Raw input hashes were unchanged.
A full stopped-directory copy had identical chain/ledger data-file hashes and
restored the same checkpoint in 0.034 s on this host. This is not an off-host,
cross-architecture or physical disk-loss restore qualification.

Evidence is retained at
`release/local/ten-year-storage-EXAMPLE/economic-16384/summary.json` and the
integration summary beside it. Original mainnet packets remain unchanged.

The local v5 executable is 272568 bytes under the existing 294912-byte gate.
The historical legacy size check failed at 215192 bytes; a separately built
pre-change baseline using the same local compiler/flags is also 215192 bytes.
This is an existing local legacy-builder/gate mismatch, not a passing size
claim or a changed threshold. Pinned release-builder/native qualification is
still required before any new release.

## Remaining work

The Go owned SQL integration and subsequent snapshot/archive lifecycle now
have separate local implementations and qualification records. Public activation,
archive failure-domain qualification and full hardware/capacity work remain.
Before a new public protocol, widen the 32-bit science-claim counter and qualify
the other numeric/growth limits in the [ten-year plan](ten-year-storage.md).
