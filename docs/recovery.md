# Durable restart recovery — next-testnet candidate

Craig selected LMDB and approved a measured node executable increase on November
1, 2026. Recovery is required in the **next testnet before mainnet**. The previous
November 5 mainnet target is deferred. This source work is local and unreleased;
the next testnet's genesis, identity, release images and launch date are not set.
Existing network constants remain unchanged for interoperability tests.

## Restart behavior

The C v5 node keeps raw accepted messages, validated ancestry, ID/canonical
indexes, current account state and reorg undo in `state.lmdb/` in its existing
data directory. Proof acceptance and its progress commit in one synchronous LMDB
transaction. Accounting commits touched accounts, totals, undo and its own tip
atomically. A process can die between those transactions: the next process
restores accounting and applies only the outstanding canonical suffix.

The Explorer retains equivalent verified indexes and accounting checkpoints in
its existing PostgreSQL database. A separate raw-input cursor advances with
validated proof acceptance. The accounting checkpoint can safely lag proof
progress. A lost commit reply is resolved from committed state, rather than
crediting accounts twice. Only one indexer can own a database's recovery writer
session; losing that session, including a PostgreSQL restart, stops the old
indexer. Its supervisor can then start a new process from committed state.

Ordinary restart reads current accounts and bounded reward/science ancestry
(at most 512 shares). It does **not** verify old prime proofs, scan all raw
history, or replay historical accounting. Older reorg undo lives on disk;
the 64-entry memory cache is an optimization, not a reorg-depth consensus rule.
Missing undo or damaged/incompatible state stops recovery with an error. There
is no automatic fallback to a lifetime replay or silent deletion of data.

Checksums cover typed records, progress, network identity and account state.
These detect accidental damage; they do not authenticate storage against an
attacker who can replace state and its checksums. Never load another party's
unvalidated checkpoint as trusted local state. A rules/encoding change requires
an explicit recovery-version change and reviewed migration/rebuild procedure.

Newcomer snapshot synchronization is a separate
[November 3 design proposal](snapshot-synchronization.md). It specifies an
explicit trust boundary and eventual independent historical validation; it is
not implemented by the restart recovery or offline rebuild commands below.

The current account set still grows in RAM. Database size, retained undo,
unconfirmed retry queues, current-account capacity and host memory/storage need
long-term qualification. This change does not establish a two-year capacity or
restart-time guarantee. Rejected/unconfirmed node retry queues remain ephemeral;
wallet receipts reannounce transactions after restart. Confirmed coin state is
durable. Cloud nodes stay validation-only, with `CONSTELLA_MINE=0`.

## Offline rebuild and migration

Rebuild is explicit and potentially expensive. Preserve the source, old images,
identities, configuration and a complete backup first. Use a **new destination**
for a complete rebuild. All commands below are offline examples for a reviewed
matching-network binary, not instructions to restart the stopped old network.
Craig alone runs production commands.

The v5 executable gate is 288 KiB. Pinned-builder measurements are 248184 bytes
for AMD64 and 260304 bytes for ARM64, with the same stack protection, FORTIFY,
RELRO and non-executable stack. The legacy 192-KiB gate remains separate. An
ARM64 footprint measurement under emulation is not native runtime qualification.

Build the C testnet tool with `make constella-recovery`. Stop the source node
before export; the tool takes its exclusive storage lock. Both outputs must be
new paths; existing destinations are refused:

```sh
./constella-recovery export /backup/stopped-node-copy /backup/history.raw
./constella-recovery reindex /backup/history.raw /recovery/new-node-data
```

Export preserves accepted side branches and parent-first arrival order. The
rebuild validates every imported proof, then reconstructs accounting. It never
rewrites the source file. Do not point it at another network's directory. The
tool is compiled for the current testnet profile; it is not a mainnet tool.

An old `shares.testnet-v5` file is not automatically replayed by normal startup.
For an interrupted reindex, the node can resume the committed legacy byte cursor
on the preserved destination copy with `CONSTELLA_REINDEX=1`; remove that setting
afterward. A truncated/invalid source is refused intact. Once import completes,
LMDB contains the raw messages too, so the import file can be archived outside
the working directory. Do not delete LMDB to force a rebuild.

For Explorer, create a separate empty PostgreSQL database with the intended
owner, and supply its DSN through a private environment. Then run the matching
binary offline:

```sh
EXPLORER_DB="$RECOVERY_DB_DSN" ./constella-explorer -reindex-from /backup/history.raw
```

This command opens no HTTP listener or node connection. It verifies unknown
records and may be explicitly rerun on the same interrupted-import destination;
already committed records are recognized. Existing derived SQL state without a
usable durable checkpoint is refused. Never reset an old database's tables in
place to make it load. A raw-only source must be parent ordered; unordered input
requires an explicit ordered rebuild, not a skipped input cursor.

## Backup, restore and rollback

For the node, stop the process and copy the **entire data directory**, including
`state.lmdb/data.mdb`, node identity and peer metadata, preserving ownership and
private modes. Keep keys private. Do not copy a changing `data.mdb` with ordinary
file tools, or mix files from different backup points. Restore to a new offline
directory; start a matching-network binary validation-only and compare full tip,
all account balances/nonces and totals with independent nodes before mining.

For Explorer, back up the **whole database**, including every `constella_*`
table, with a consistent `pg_dump -Fc` or a qualified PostgreSQL backup. A dump
of only `shares` deliberately loses the recovery indexes/checkpoints and needs
explicit reindex. Restore the complete dump into a separate database with
`pg_restore --exit-on-error`, then perform the same tip/account checks. Backups
must be copied off-host and periodically restored; a local backup beside the
database does not cover loss of that disk. Database networking stays private.

A node's `CONSTELLA_DB_MAP_MB` defaults to 32768 (allowed 64–65536). This is a
virtual-address map ceiling, not preallocated RAM, a disk reservation, or an
80-GB-instance storage budget. Monitor actual allocated disk for LMDB,
PostgreSQL/WAL, logs and backups, plus free space/inodes and daily growth.
Increase a map ceiling only while the node is stopped and after checking the
host budget. Map/disk exhaustion stops writes; it never acknowledges an
uncommitted proof or erases the last committed checkpoint.

Rollback never downgrades a durable directory in place. Keep the previous image
and its compatible pre-upgrade data/database backup. A legacy node does not read
new LMDB-only history; exporting and replaying that history is an explicit
recovery operation. For a new testnet, keep old network volumes separate from
the new identity. Restore an older checkpoint validation-only, catch up from
independent peers, and verify before enabling mining. Do not run two writers on
one data directory/database, and do not reuse a spending key as a P2P identity.

## Qualification

The November 1/2 candidate passed native ARM execution and complete 523543-record
recovery/capacity checks. Full state and every SQL row match an independent fresh
reference. Cold-file-cache Explorer restore measured 0.359s under combined
4GiB/2CPU limits and 0.093s on native ARM, with zero old records revalidated.
See [results, exact scope and remaining limits](recovery-qualification.md).

Run `make recovery-test` and `make test checkpoint-test protocol-test`, then the
Explorer SQL/race suite with an isolated `EXPLORER_TEST_DB`. The optional
`tests/recovery_lifecycle.py --explorer PATH --out NEW_DIRECTORY` owns a unique
local PostgreSQL container/volume and tests process loss, database restart and
full backup restore. It never connects to a live peer or operator database.

`tools/recovery/Dockerfile` uses the pinned Alpine C builder. Its default target
runs backend tests; `--target footprint` only measures binaries and must not be
reported as runtime qualification. Native AMD64 and ARM64 CI remain required for
the final release artifacts. The earlier ARM64 emulator rejected LMDB shared
locking with ENOSYS; actual native execution subsequently passed without a
backend workaround.

The current tests cover real public v5 proof restart with proof validation
forbidden, atomic proof/accounting progress, epoch accounting differentials,
deep persistent undo, process loss on both sides of commits, exclusive writers,
map-full rollback, corrupt state refusal and offline export/import.

The frozen large-history C/Go/SQL comparison, native ARM and resource-limited
restart/restore checks are complete for this candidate. Continue qualification
of physical power/disk failure on the deployed filesystem and growing account,
fork/undo and long-term disk budgets. Record source/image digests,
full tips, accounts, timings, memory and disk, then complete independent source
review and observation. Mainnet remains blocked by these and the other
[readiness gates](mainnet-readiness.md).
