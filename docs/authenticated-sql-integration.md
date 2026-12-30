> December 4, 2026: the local experimental snapshot/archive/partition lifecycle
> is implemented. See [formats, commands, rollback and limits](storage-lifecycle.md).
> The earlier proposal text below remains design context; public activation and
> ten-year capacity qualification are still pending.

# Authenticated SQL accounts and offline Explorer

December 4, 2026. Storage milestone 2 now includes a separate Explorer SQL
backend. It uses the same account, totals, continuation and checkpoint
commitments as the [C disk ledger](disk-ledger-integration.md). The existing
recovery testnet continues and mainnet remains [queued](mainnet-queue.md).

## Implemented behavior

`consensus.ResumeOwnedAccumulator` retains totals and bounded reward/science
context. `PrepareOwned` obtains owned account values from a caller's SQL
transaction and shares the existing payment/reward/science arithmetic. The
original full replay and RAM accumulator remain available as reference/default
implementations. A private read error propagates as an error; it cannot become
an absent sender or a skipped payment. Committing an owned update retains no
account map or transaction reader.

`Store.OpenAuthenticated` explicitly selects the development backend. Existing
derived state is refused. Ordinary `Store.Open`, Explorer serving, node builds
and existing database recovery formats never select or migrate to it.

One SQL transaction per share contains the following changes:

- Existing public account rows and checksums, with authenticated owned reads.
- Changed Merkle nodes, totals and the required continuation preimages.
- Public share/transaction/claim statuses and reward/science payout rows.
- The exact network/genesis/tip checkpoint, account/leaf counts and metadata.
- An integrity-checked, address-based undo record binding both checkpoints.

Writers acquire the existing advisory transaction lock and lock the checkpoint.
RAM advancement follows SQL COMMIT. A lost reply or stale local checkpoint
forces reconciliation from the persisted checkpoint, preventing double credit.
SQL statement failures roll back the complete transition. Account queries use
one repeatable-read transaction and require an explicit expected tip, including
the branch identity at the same height. Found and absent results both require
a verified Merkle path; missing/corrupt records return an error.

No complete account map is retained. The per-share account read/write bound is
818 with current parameters, independent of chain age. Merkle path IO uses a
bounded recursive query and a transaction-local cache capped at 524,288 nodes.
Dirty nodes flush in arrays of at most 4,096 records. Physical record counters
are maintained by statement triggers over changed rows, so restart checks do
not require scanning every account or historical journal. Process, driver,
database buffers and total cgroup memory still need separate measurement.

Continuation context contains at most 511 shares with current parameters. An
ordinary extension adds one record; epoch transitions expire older context.
Undo restores older context from retained verified history and must reproduce
the entire previous Merkle reference before COMMIT. Deep reorg journals are
preflighted before the first rewind. There is no fixed reorg cutoff; all raw
history and canonical undo remain on disk until archive-backed pruning is
qualified. Successfully rewound journals are consumed before a new branch is
accounted.

Common account commitments intentionally omit Go-only `blocks` and `earned`
reporting fields. A separate checksum covers every SQL account field. The
checkpoint and reporting checksums describe locally validated work; they do not
authenticate an untrusted downloaded snapshot. Existing headers do not commit
state roots. Schema guards prevent accidental legacy writers, not a database
administrator who can change triggers or set the writer's transaction variable.

## Local development commands

Use a disposable database, never an existing Explorer database:

```sh
EXPLORER_TEST_DB='postgres://USER:PASSWORD@127.0.0.1:PORT/DISPOSABLE_DB?sslmode=disable' \
  make state-sql-test
make state-sql-dev
```

The offline tool accepts only a private local Unix socket. Its parent directory
must belong to the invoking user with mode 0700 and contain no symlink path.
The database must be named `state_dev` or begin with `constella_state_dev_`.
Initialization creates a random, previously nonexistent development schema;
it never replaces, drops or migrates another schema. It copies the raw history
to a new private directory, pins its SHA-256 and saves a network/genesis-bound
development marker. Existing directories and identity/peer files are refused.

```sh
CONSTELLA_STATE_DEV_SOCKET=/tmp/PRIVATE_CLUSTER/socket \
CONSTELLA_STATE_DEV_DATABASE=state_dev \
CONSTELLA_STATE_DEV_USER=constella \
  ./constella-state-explorer-dev init \
    tests/fixtures/sync-fork.testnet-v5 /tmp/constella-sql-example-NEW
./constella-state-explorer-dev run /tmp/constella-sql-example-NEW
```

`make state-sql-dev-mainnet` builds the corresponding offline QA tool for the
queued v5 economic fixture. This does not start or approve mainnet. Neither
tool has a server, peer, mining, wallet or production deployment command.

The SQL accounting backend resumes using a checkpoint and bounded ancestry;
it does not reload all accounts or replay lifetime accounting. The **offline
fixture harness** additionally checksums and scans its pinned source file on
each invocation, looking up already verified records rather than revalidating
their proofs. Its total invocation time is therefore not a constant-time
production startup claim. A normal service integration and archive-aware
source ingestion remain separate work.

For a locally restored copy, preserve the complete schema, including functions,
triggers, counters, verified history, undo and checkpoint tables. A SQL dump
must include post-data objects. Validate the restored checkpoint and compare
accounts, roots and public outcomes before using it. The experimental backend
has no automatic migration or repair path: preserve corrupt data for diagnosis
and rebuild into a separate destination from validated source.

## Qualification and remaining work

Tests cover original arithmetic across reward/science epochs, restart,
deep/same-height forks, SQL statement failures, corrupt accounts/tree/context/
journals/foreign checkpoints, stale COMMIT publication, connection termination,
legacy-state refusal and development destination guards. Full replay remains
the independent accounting oracle; the old writer is never modified to match
the new backend. CI is prepared to run the isolated SQL suite under the race
detector on both native architectures; no remote CI execution is claimed.

The finite mainnet-v5 fixture has 2,049 real proof-validated shares, 16,385
accounts and 32,768 payments. Every SQL account, all 33,285 stored Merkle nodes
and the six public data tables match original Go replay. The full root and
checkpoint also match the frozen original C ledger and independent Python
reconstruction:

```text
map root    17bbed5b2c6cc0f41eb228840418b00aac9bd5472f9e0fba8ebe5eef8bba02ea
checkpoint  2fa593ec7efd6bbfb89b7929b643a1ce847af5f059203037f6f596e7dfa7c558
```

Evidence is retained under
`release/local/ten-year-storage-EXAMPLE/explorer-sql/`. This is local AMD64
finite-corpus evidence, not ten-year, sustained-load, ARM, Lightsail IOPS,
pruning, snapshot bootstrap or production qualification. Initial replay took
293.603 seconds on the private local fixture. The final-build replay took
502.900 seconds while the complete SQL regression suite shared the limited
database; native child-process peak RSS was 24,444 KiB. Its 20 schema tables
and their indexes/TOAST occupied 56,541,184 bytes, excluding WAL, cluster
overhead, source-copy files and backups. After a Postgres restart, the final
tool resumed the same checkpoint in 3.006 seconds. A separate database restored
from the complete schema dump passed the same exhaustive account/node/public
table audit and resumed in 4.876 seconds. These observations are not service-level
guarantees. SQL undo and
historical tables are still unbounded on disk. The standard serving Explorer
still retains its original current-account cache until explicit future service
activation. Storage milestones 3–7 remain required before a new mainnet review.

The six-profile flood suite initially failed its unchanged three-second cycle
limit twice (3.523 and 3.567 seconds on different profiles). The final complete
run passed every original flood limit, all Go race suites and real C/Go
interoperability. Both failed attempts and fixture/setup corrections are kept
in the evidence; no timing limit or release gate was waived. The complete
Explorer suite with SQL enabled and the dedicated SQL race/fault suites passed.
The task-owned network-isolated Postgres container and its anonymous volume were
removed after qualification; source copies, the SQL backup and evidence remain.
