# M7 mixed LMDB storage workload

Run either size from the project root on a Linux Docker host with cgroup v2,
Python 3, GNU coreutils, musl-gcc and the locally cached image pinned in
`tests/state_mixed.sh`.

```sh
tests/state_mixed.sh 100000
tests/state_mixed.sh 250000
```

Each invocation compiles a static native probe and runs two fresh containers
concurrently, each with 0.5 CPU and no network. The only bind mount is the
read-only probe. The unprivileged process creates a new database on the
container's writable disk layer. Docker removes it on exit. No running node,
wallet, existing database, credentials, or private environment file is needed.

| Accounts | Ordinary updates | Additional hot updates | Hot accounts | Missing reads | Limited batch | Pressure during recovery |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100,000 | 100,000 | 25,000 | 1,000 | 6,250 | 512 | 400 MiB |
| 250,000 | 250,000 | 62,500 | 1,250 | 15,625 | 2,048 | 320 MiB |

The limited container has a 512 MiB hard memory cap and zero swap. The
reference container has no Docker memory limit and uses 4,096 ordinary
operations per transaction. Each batch also includes the scheduled hot
updates and absence reads. Both use synchronous commits. The 512 MiB LMDB
map setting bounds the address space of the data file. Linux controls mmap
page residency. Smaller transactions bound concurrent dirty work. These
paired runs change both batch size and cgroup settings, so throughput
differences cannot be assigned to the memory cap alone.

1. Load distinct synthetic accounts. Verify the account count and exactly
   `2N - 1` tree nodes.
2. Visit every account once by a deterministic permutation. Increment its
   balance, nonce and share counter, interleaving hot writes and absent reads.
   Check the counts again. Use the cumulative cgroup peak at `mixed` to
   calculate normal headroom. The instantaneous `anon_bytes` and `cache_bytes`
   are snapshots of the cgroup `anon` and `file` counters.
3. Close the database. For the limited case, allocate and touch the stated
   extra anonymous memory. A child process reopens the database, changes
   512 accounts, verifies that its uncommitted root differs and exits without
   cleanup. Reopen in the parent and require the exact pre-crash root and
   counts. The `crash_reopen` duration includes allocation, child startup,
   the dirty batch, process exit, reopening and root verification.
4. With the extra pressure still present, read every account and compare
   balance, nonce and shares against closed-form expected values. Confirm
   the root again. Outside both cgroups, an independent sorted Python rebuild
   checks every recorded root. Its memory is excluded from native measurements.

Expect exit 0, no OOM or OOM kill, and a final `PASS` line after both full
rebuild comparisons. A positive `max` counter records cgroup reclaim pressure
and should be reviewed separately from OOM. Keep failed logs for diagnosis.
The process-loss test exercises an uncommitted write transaction on the
same host. It does not establish power-loss durability, off-host recovery,
cold-cache timing, production serving latency, consensus throughput, or
ten-year storage qualification.

## December 27 AMD64 measurements

Both sizes matched the independent full rebuild at all checkpoints. No process
ran out of memory. Results are from one shared workstation under concurrent
load. Times are seconds. Normal peak covers loading and mixed updates before
the additional pressure allocation.

| Accounts | Case | Load | Mixed | Normal peak MiB | Recovery | Full scan | Final file MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 100,000 | Limited | 177.010 | 245.283 | 98.19 | 2.518 | 12.642 | 77.64 |
| 100,000 | Reference | 77.381 | 115.028 | 176.95 | 0.061 | 11.014 | 128.55 |
| 250,000 | Limited | 269.831 | 302.368 | 281.08 | 1.960 | 627.380 | 220.19 |
| 250,000 | Reference | 224.310 | 311.441 | 359.46 | 0.067 | 11.462 | 270.12 |

The 250,000-account limited run had 230.92 MiB normal headroom. Holding
320 MiB of additional anonymous memory reached the cgroup limit during
recovery. The scan completed with 887,303 `max` events and no OOM kills.
Two direct reads to preserve a private synthetic snapshot overlapped about
32 seconds of that final scan. The high cost of the scan warrants a separate
evaluation of read-ahead and memory pressure before sizing services.

Private logs and checksums are under `release/local/` in
`state-mixed-100k-20261227-Y73f2zdK` and
`state-mixed-250k-20261227-6g1Kl8ke`. The preliminary 100,000-account run
predated the final wrapper and is excluded from the table.
