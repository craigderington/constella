# Native ARM and full-history recovery qualification

The subsequent [recovery testnet launch packet](testnet-recovery-1.md) uses fresh
chain ID `743c9132822e62ea` and marker 7. The captured historical records remain
on their original v5 identity: deliberately incompatible with the new chain.
The storage/accounting/proof implementations qualified below are retained. The
identity preparation adds compile-time profiles, moves Go's genesis time into
each profile, and extends foreign-history filename rejection; it does not change
the qualified recovery formats or accounting algorithms. Separate six-profile
signature/history/handshake/race tests and new-identity restart/SQL-restore/Compose
checks supplement the captured-history evidence. Neither dataset is represented
as a full import into a different genesis.

Recorded November 2, 2026: **passed for the captured full history and the local
unreleased recovery candidate**. No new network was launched. This does not
approve mainnet or guarantee capacity for an arbitrary future workload.

The candidate is an uncommitted working tree based on `a224902`; source and
executable hashes are preserved in the local qualification reports. Production
runtime sources were held unchanged during the runs. LMDB is the vendored
0.9.37 release. The native ARM node measures **260304 bytes**, within the
approved 294912-byte gate, with existing hardening retained.

## Complete input and correctness

The frozen public capture contains **523543 records**, 80626098 bytes, SHA256:

```text
d7fefe1eb9c49474c9ab8bf3d8d7fc9a6a11e80cc3d820f29787ff30b1f07c4f
```

Its canonical height is **511990**, with 5509 reward blocks, five accounts,
four applied transactions and 1047075 stored science claims. Full tip:

```text
f8168fbbbbc35e5a1d2af815c87dd03b874c1c5c83caaf5b040a22169e24453c
```

Native C independently validated the complete capture and compared incremental
accounting with full ledger replay. Native Go independently validated the same
complete capture into the durable PostgreSQL backend. A fresh, separate AMD64
full-path Go reference also validated every record and rebuilt all accounting
and SQL; that reference took 5541.82 seconds. All implementations agreed on
every account balance/nonce/share count and every supported total.

Ordered fingerprints matched **every row** of shares, transactions, claims,
accounts, payouts and science payouts, including Go-only derived account fields.
The resulting full checkpoints were restored on both architectures and compared
again against that fresh reference. No downloaded/unvalidated checkpoint was
substituted for proof validation.

## Restart and capacity results

All routine restart cases processed **zero old raw records**. The C audit aborts
if old proof verification is called; the Explorer fixture forbids verified-index
inserts. Each architecture exercised a proof-ahead/accounting-behind checkpoint,
repeated fresh processes, actual PostgreSQL restart and complete backup restore.

| Measurement | AMD64, combined 4 GiB / 2 CPUs | Native ARM, combined 1280 MiB / 1.5 CPUs |
| --- | ---: | ---: |
| Explorer ordinary state restore | 0.168 s | 0.054 s |
| Explorer after test database restart | 0.159 s | 0.058 s |
| Explorer after file-cache eviction | **0.359 s** | **0.093 s** |
| Explorer load after backup restore | 0.186 s | 0.161 s |
| C state restore after fixture-file eviction | 0.047 s | 0.008 s |
| Offline HTTP query p95, 100 sequential requests | 0.145 s | 0.055 s |
| Largest recorded parent cgroup memory peak | 2.588 GiB | approximately 1.250 GiB |
| OOM events / OOM kills | 0 / 0 | 0 / 0 |

Pass gates were <=60 seconds for restored local state, <=2 seconds API p95,
bounded 512-node history cache, exact state/SQL equality and no OOM. The native
low-memory run reclaimed file cache at its configured limit without OOM. Memory
peaks include charged file cache and are collected across cgroup lifetimes, not
only post-GC heap readings. The reference process has its own 2-GiB/one-CPU budget
and is not a production-memory measurement.

Native ARM means Linux/aarch64 execution in the homelab VM, not QEMU. Native
pinned C builds, C storage/recovery regressions, Go vet and the complete v5
SQL/race suite passed. A separate complete C run also operated at **512 MiB and
half a CPU**. The original homelab container identities, images, start times,
restart counts, running/OOM fields were independently verified unchanged.

Cold-file tests flush and advise eviction of **only stopped, owned fixture
files**; PostgreSQL is restarted with empty shared buffers. No global host cache
clear or live service restart is used. These are process/database/file-cache
tests, not a physical power-cut or a Lightsail hardware/IOPS certification.

## Storage and throughput

At this snapshot, restored Explorer schema/index storage is **1127211008 bytes**
(1.050 GiB); the freshly ingested schema measured **1367826432 bytes** (1.274 GiB).
The C LMDB directory occupies approximately **364 MiB**. The full PostgreSQL
custom-format backup is approximately **335 MiB**. Test PostgreSQL directory
totals around 2.6–2.9 GiB include **two database copies and WAL**, not one serving
database. OS/images, logs, backup staging and reserve space are additional.

Native Go's complete, durable initial import took **2495.73 seconds**. The local
AMD64 filesystem was substantially slower for synchronous per-record imports
(the first 10000 Go records took 11m49s). Its fresh full-path reference completed;
the duplicate slow initial-import experiment was then deliberately stopped and
recorded as incomplete. It is **not** a full AMD64 genesis-import pass. AMD64
restart/restore capacity used the complete, locally validated native checkpoints
and the fresh independent reference. Ordinary restart does not repeat import.

At four seconds per canonical share and this observed fork/workload mix, a
linear two-year projection is roughly 31 copies of this snapshot. This is a
planning estimate, not qualification: account growth, transaction payloads,
undo, bloat, WAL and backup retention change the result. The 80-GB deployment
needs off-host backups and storage alerts, with an expansion/retention decision
well before exhaustion. Use 60% usage as an investigation threshold, 70% as a
capacity-action threshold and 80% as critical. Never delete verified state or
undo automatically to reclaim space.

## Reproduce and review

The optional drivers are `tools/qualify-recovery-native.py`,
`tools/qualify-recovery-native-go.py`, and
`tools/qualify-recovery-capacity.py`; `--help` lists their explicit input/output
and homelab options. `tests/recovery_audit.c` counts actual proof verification;
`TestFullHistoryRecoveryAudit` checks durable progress, complete state, SQL and
HTTP queries. `tools/cache_evict.go` is Linux-only qualification tooling.

Raw captures, archives, source manifests, resource samples and machine reports
remain local/ignored under `release/local/recovery-qualification-EXAMPLE/`.
Authoritative results are `native-arm/`, `native-go-build/`, `full-native-go/`,
`full-amd64-restored/` and `full-native-cold/`. For `native-arm-512/`, retain the
original failed bookkeeping log and read `qualification-result.json`: all
functional checks, exit/no-OOM, source hashes and snapshot capture succeeded;
the controller mistakenly inspected a parallel QA container after its removal.
Independent reconciliation verified all artifacts and the five original
homelab containers. The future-run selector was corrected. Small driver pilot
failures and the intentionally stopped slow-import experiment remain recorded.

This closes native execution and captured-full-history restart/restore capacity
for this candidate. Long-term account/workload growth, physical failure and
matching deployed-host observation remain separate qualification work. The next testnet still
requires its reviewed network identity, exact release artifacts, verified
off-host backups/alerts and Craig's operator launch packet. Existing mining
remains held; mainnet's former November 5 target remains deferred.
