# December 27 development network review

**Release decision remains NO GO.** This is the isolated implementation for
[storage milestone 6](ten-year-storage.md#implementation-milestones-and-release-gate).
The existing recovery network continues. The November packet, January v5
rehearsal and this development identity are all ineligible for deployment.

## Reproduce locally

From the repository root on Linux with the vendored Go module, cached Rust
dependencies, C toolchain, musl-gcc and the local pinned postgres:16-alpine
image, run the following. The scripts use disposable data and no external
peers. They never take a production database URL.

```sh
unset EXPLORER_TEST_DB
export GOPROXY=off
make state-v6-test state-v6-disk-test
(cd explorer && go test -race -count=1 -mod=vendor -tags statev6 ./...)
(cd wallet && cargo test --locked --offline --features statev6)
bash tests/state_v6_sql.sh
bash tests/state_storage_fault.sh
TMPDIR="$PWD/release/local" make state-capacity-test
bash tests/state_capacity_limited.sh 500000
python3 -B -m unittest discover -s tests -p 'test_mainnet*.py'
python3 -B tools/mainnet_release_check.py
```

Use a disk-backed scratch directory for the million-account run. The final
command should exit **1** while the release remains held. The diagnostic checks
the v5 packet only. Requalify it for any new protocol. For rollback, stop the
local test and discard only its temporary data. Omit the development profile
on subsequent builds. No existing data migration or service change is involved.

## Protocol under test

* Select C profile 6, Go tag `statev6` or Rust feature `statev6`. Test parameters
  use January 1 at 00:00 UTC, chain ID `36f50d32d358c7c1`, version 6, marker 8,
  magic `0x4d365443`, block K 6 and no seed. Both public executables prevent
  using this profile for normal service. Wallet commands use a public test key.
* The 156-byte share places a 32-byte parent checkpoint at offset 116. The
  proof seed covers bytes 0 through 147. The last eight bytes encode k in
  little-endian order. Only genesis can use the zero parent sentinel.
* Each implementation follows the submitted parent's validated ancestry, checks
  the links and computes the [typed state commitment](ten-year-storage.md).
  Bind network, genesis, parent ID and height, counts, totals, accounts and
  continuation. At height h, start at the science epoch containing
  `max(1, h - max(PPLNS_N, SCI_WINDOW) + 1)` and include through h. There
  are no continuation records at genesis. Siblings can have different states.
* The provisional activation rule rejects a share timestamp before genesis or
  arrival before genesis, including unknown parents. A zero clock is reserved
  for historical replay. Craig selected this rule for [v7 review](mainnet-v7-review.md). A timestamp
  check cannot establish when a miner began work.
* C and Go count science payouts with checked 64-bit arithmetic in v6. LMDB
  uses LED2 and UND2 with little-endian 64-bit counts. Legacy profiles retain
  their original 32-bit accounting and LED1/UND1. The tests cross the 32-bit
  boundary and cover undo, restart, snapshot and overflow behavior.

## Observed results

The fixed fork vectors include correct work on the wrong parent state and
backdated work. Both were rejected. Direct replay, out-of-order replay, C LMDB,
Go and a PostgreSQL restart produced the same height-three checkpoint.

```text
422054660e703ca5f6b2d34a2da9fdfa51df98d733266273b7585a23cddcc539
```

C and Go agree on the separate signed wallet fixture. The sender lacks funds,
so the transaction is included without transferring value. Changed signatures,
foreign transactions and foreign handshake signatures fail. The SQL suite also
exercises cold lookup and orphan replay for recovery and development histories.
The Rust suite passed 21 unit and three integration tests with two ignored.
No production wallets, real payouts or live peer connectivity were tested.

**Follow-up on December 27.** The original C and Go replay implementations
remain as test references. [Incremental validation and recovery](mainnet-dec27-validation.md)
now cover ordinary extensions on both clients. C uses a separate disk ledger
to follow a different validated parent. Go still replays an alternate branch
and keeps the account map in RAM. Whole-service limits remain unqualified.

## M7 partial results on local AMD64

The artificial 2 MiB LMDB map ran out of space after 1,600 accounts. Reopening
preserved the exact root and enlarging the map allowed retry. Separately, a
killed writer and a failed commit on a full 8 MiB tmpfs each preserved the last
1,000 accounts and root. After freeing space, all 3,000 records verified.

The account probe inserts 5,000 accounts per transaction and checks counts,
roots and a sample every 997 accounts at each reopen. These figures exclude
history, undo, SQL, WAL, backups and other services. Peak RSS includes mapped
files. Timings reflect concurrent local builds.

| Accounts | LMDB file bytes | Peak RSS KiB, uncapped |
| ---: | ---: | ---: |
| 100,000 | 116,748,288 | 152,844 |
| 250,000 | 251,133,952 | 316,544 |
| 500,000 | 425,095,168 | 516,180 |
| 750,000 | 573,292,544 | 679,228 |
| 1,000,000 | 710,094,848 | 826,836 |

The final run reached 1,999,999 tree nodes. The one-million-account root
survived reopen. Peak RSS was about 807 MiB. This unrestricted process alone
cannot establish whether a validator fits the 512 MiB budget.

At four seconds per share, ten 365-day years give 78,840,000 canonical
shares. The development encoding ranges from 160 bytes empty to 2,616 bytes
with 16 payments and two claims. That gives 11.75 to 192.08 GiB of raw
canonical payload alone. The upper case exceeds the 80 GiB host even before
the 20 GiB reserve, forks, indices and backups. This is a stress scenario.
The supported payload mix, live-account limit, hot retention, independently
recoverable archive and observed space reserve remain open.

The second run used a 512 MiB cgroup limit, half a CPU and zero swap.
At 500,000 accounts its root matched the uncapped run. Peak cgroup memory
was 534,536,192 bytes (509.77 MiB) with zero OOM events. This includes file
cache. It provides very little measured margin and lacks consensus, peers
and the rest of the validator. Do not infer a supported production limit.

## Evidence

Local private evidence is in `release/local/state-v6-EXAMPLE/`.
Run the following from the repository root to verify the selected logs,
development source snapshot and review notes. The list excludes exploratory
builds and superseded attempts. These hashes detect changes to local files.
They carry no release signature or approval.

```sh
(cd release/local/state-v6-EXAMPLE && sha256sum -c SHA256SUMS)
```
