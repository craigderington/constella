> Historical design and evidence. For the January candidate see [the v7 review](mainnet-v7-review.md).

# What the December 27 results mean for January 1

**Keep recovery running. The current packet cannot start the requested network.**
The [read-only diagnostic](../tools/mainnet_release_check.py) now exposes the
actual UTC dates in `activation.times_utc`. It finds two incompatible checks in
the [miner release command](../tools/mainnet-miner.py). The operator target is
January 1 at 00:00 UTC. The only qualified identity that the current code
recognizes has a November 30 genesis. Signing off on that packet or changing a
date in a JSON file would still leave the other check unsatisfied.

See the [December 28 decision record](mainnet-review-2026-12-28.md) for the
subsequent protocol and miner decisions. The [eight December 27 findings](mainnet-protocol-readiness.md#december-27-findings-and-closure-evidence)
include overlapping checks on the same decision. The immediate engineering
issues are qualifying the new protocol under load and packaging a working
release for the right network. The [recovery results](mainnet-evidence-reuse.md)
provide a baseline and show which operations have already been demonstrated.

## Public recovery checks

Public reads only on December 27 UTC. All three services reported recovery
identity `743c9132822e62ea`. The two Explorer/Observatory pairs agreed on the
**full** tip ID. Stats polls once a minute, so compare a saved Stats tip
with the Explorer record at that height.

| Explorer updated UTC | Tip | Accounts checked | Checked height | Blocks | Transactions |
| --- | ---: | ---: | ---: | ---: | ---: |
| 19:55:13 | 1,163,883 | 7/7 | 1,163,881 | 12,753 | 15 |
| 19:58:33 | 1,163,932 | 7/7 | 1,163,930 | 12,754 | 15 |

Stats reported healthy, fresh data and no ledger disagreement at 19:55 and
19:58. The [19:58 share](https://explorer.catasterism.xyz/api/share/21e41fa8d130cf42a0d4a80c35081acfd983d9df6f902658ba32f202cea2cdf8)
matched its reported height 1,163,924, full ID and canonical status. The public
Stats endpoint required the documented readiness client in this environment.
The first generic request returned HTTP 403.

Observatory was connected and ready with zero rejected telemetry events in
both samples. Its loss flag was true. In `explorer/internal/observatory/telemetry.go`
a sequence gap or increased drop counter latches this flag. These samples do
not date the gap or demonstrate missing ledger data. Follow the coordinated
restart rehearsal in [web readiness](mainnet-web-readiness.md) and keep the
optional peer overlay out until qualified. No production services were restarted.

## Changes to development validation

* **C.** The v6 LMDB build maintains a private, durable branch position in
  `validation-v6`. It reuses the disk ledger transition and authenticated undo
  records to reach the submitted parent. The candidate never becomes the
  canonical tip during that calculation. A repeated or ordinary extension
  needs only the changed suffix. Noncanonical history uses bounded recursive
  traversal. Wrong-parent proofs remain invalid. Missing storage returns a
  local error. Flat-file validation remains a full replay reference.
* **Go.** A warm extension stages the account changes, totals and expiring
  reward records, then publishes the update after the history write succeeds.
  A failed write leaves the previous checkpoint intact. Canonical SQL recovery
  reads batches of at most 64. A different parent still requires replay of
  that branch. The working tree and accounts still grow with live state.
* **Storage cost.** The separate C validation database duplicates state and
  undo. Its 2 GiB LMDB map is an experimental ceiling. Include this database
  in disk and restore budgets and implement bounded retention before release.
  Switching repeatedly between long forks can still be expensive on both clients.

## Reproduce on an isolated workstation

Use the prerequisites in [development setup](state-v6-development.md).
The live recovery services, a wallet and remote credentials are unnecessary.

```sh
unset EXPLORER_TEST_DB
export GOPROXY=off
make state-v6-test state-v6-disk-test
make state-v6-cursor-capped-test
# Also exercise durable commits on the workstation filesystem.
TMPDIR="$PWD/release/local" make state-v6-cursor-test
(cd explorer && go test -race -count=1 -mod=vendor -tags statev6 ./...)
bash tests/state_v6_sql.sh
make state-v6-restore-test
STATE_RESTORE_TMPFS=1 make state-v6-restore-test
bash tests/state_mixed.sh 100000
bash tests/state_mixed.sh 250000
python3 -B -m unittest discover -s tests -p 'test_mainnet*.py'
python3 -B tools/mainnet_release_check.py
```

The final command must exit 1 with the current packet. All other commands
use development profiles or isolated tests. The harnesses clean up their
own temporary files. To stop a test, interrupt that local command. Omit the
development build flags for ordinary builds. No public rollback is needed.

### Measured scope

1. **Branch agreement.** The C test imports 29 proof-valid records before
   using synthetic accounting entries with two science claims per share.
   The synthetic history has 1,794 entries and a reorganization 768 shares
   deep. The run under 512 MiB, half a CPU and zero swap used tmpfs. It
   compared 54 checkpoints against replay. With a latched stop at entry 801,
   the in-memory cursor stayed unavailable. A verified reopen recovered that
   exact entry and continued to height 1,026. An early test incorrectly read
   the in-memory cursor while stopped. The revised test checks both refusal
   during shutdown and the exact committed position after reopening. Disk
   latency and power-loss durability are outside this result. A separate run
   on the local persistent Btrfs filesystem passed the same interruption,
   reopening and fork assertions. Independent
   C and Go replay and incremental validation agreed on both branch tips.

   | Synthetic height | Checkpoint |
   | --- | --- |
   | 1,025 | `3057011eeb3962d8d982552ca9599f588b212896a17c65a9c0ed424a2384d051` |
   | 1,026 | `7229a016358b8a5d6dc50ead1739a5e0e1b02b410eb9d0d4d3ea29715ee5dd8f` |

2. **Go.** The 780-share mixed replay covers a payment, reward counters,
   context expiry, a broken ancestor, failed inserts and cold history reads.
   The development race suite and targeted PostgreSQL 16 tests passed.
3. **Clean restore.** Separate disposable containers use freshly initialized
   PostgreSQL clusters. The first exports matching native and SQL compact
   files and an SQL snapshot. The second has only the binaries, fixed public
   history and exported material. It independently verifies the native state,
   denies ordinary reads of assumed SQL state, stops and restarts PostgreSQL
   after five records, resumes verification and agrees at height 28 with
   28 accounts. The repeated tmpfs run also rejected a truncated native
   snapshot and an incorrect SQL manifest pin. The common checkpoint was
   `a054de4343a531201b0ef9e57e7b4d9d141f4eded20e1eec8afed6d3c7ff3c88`.
   This is a same-host exercise with no independent archive failure domain.
4. **Mixed writes.** See the [workload](../tests/state_mixed.md). The
   100,000-account run made 125,000 updates. With a 512 MiB limit, 512
   writes per commit and no swap, normal peak was 98.19 MiB. With 400 MiB
   of deliberate additional pressure it peaked at 494.67 MiB. The process-loss
   and reopen phase took 2.518 seconds. A full read checked every account.
   The limited and reference roots agreed with an independent rebuild.
   Shared workstation timings are observations only.

### Recovery under pressure

The 250,000-account workload completed 312,500 updates. Ordinary peak
memory was 281.08 MiB. The limited process then reserved another 320 MiB
of artificial pressure for the recovery phase. The cgroup reached 512 MiB
and reported 887,303 limit events with zero OOM kills. Recovery of the
committed root after losing a writer took 1.960 seconds. Checking every
account then took **627.380 seconds**. The unpressured reference, using a
different write batch size, took 11.462 seconds for its scan. All roots and
individual balances, nonces and share counts agreed. The extra pressure and
concurrent I/O make these lab measurements unsuitable as serving estimates.
Two direct read-only copies of the quiescent synthetic file overlapped the
scan for about 32 seconds. Both hashes agreed.

A separate diagnostic used a private copy with LMDB `MDB_NORDAHEAD`.
Its full check took 79.885 seconds and agreed on every account. Cache state
differed from the original run. For a closer comparison, four fresh containers
then sampled the same 4,096 dispersed accounts on copies of the same database,
with half a CPU, 512 MiB, zero swap and the same 320 MiB reservation.

| Read setting in test order | Sample seconds | Reported device read bytes |
| --- | ---: | ---: |
| Default | 8.411 | 3,774,152,704 |
| Random access | 1.730 | 284,192,768 |
| Random access | 1.839 | 283,910,144 |
| Default | 8.748 | 4,572,176,384 |

The byte counts include file setup and use a single device line to avoid
double-counting the mapped filesystem. Repeat on target hardware with
normal traffic, sequential recovery and mixed writes before choosing the
production setting. No runtime optimization was enabled by this experiment.

## What can change the decision

Complete whole-service qualification under the [storage budgets](ten-year-storage.md#numerical-qualification-targets)
including native ARM64, sustained joint load, disk retention, off-host archive
loss and coordinated recovery. Confirm activation semantics, qualify a fresh
release identity, run the actual miner and service preflights against one
immutable packet, and obtain Craig's decision on its digest. The existing
development identities cannot be promoted. Use the [December 30 review](mainnet-cutover-2027-01-01.md#december-30-go-no-go-review)
before any operator action. There is no scheduled activation.

## Native test handoff

The private local source kit is
`release/local/m7-dev-EXAMPLE/state-v6-qa.tar.gz`. It contains source,
public fixtures and an offline runner. It cannot activate a node or authorize
a release. The kit excludes credentials, operational databases and production
configuration. It covers the C and Go components only. Rust, the real fleet
and full service qualification are separate.

Use an isolated native Linux QA host with musl-gcc, GNU Make, Go 1.26 or
later, Python 3 and GNU coreutils. The optional container runs require local
Docker with cgroup v2 and the pinned PostgreSQL 16 Alpine image in the native
architecture. Confirm that the Linux host itself is native before recording
an ARM64 result. Emulated success is insufficient. Use a fresh scratch directory
on the intended storage medium and record that medium with the results.

```bash
set -euo pipefail
kit=state-v6-qa.tar.gz
echo "dab66de4996ba16648772c1264a50b5fd468cb68a931e733620317385af098d6  $kit" | sha256sum -c -
work=$(mktemp -d)
tar -xzf "$kit" -C "$work"
for phase in core containers accounts; do
  bash "$work/state-v6-qa/run-local.sh" "$phase" 2>&1 | tee "$work/$phase.log"
done
```

Expect each phase to finish with its architecture and an offline PASS.
Preserve the three logs and the archive digest. On failure, retain the log
and leave other services untouched. The scratch directory is disposable.
These steps involve no remote login and no operator action on production.


The archived core and container phases passed on this AMD64 workstation
after fresh extraction. The two account sizes were run from matching source
in the workspace. The [December 28 native ARM64 results](mainnet-review-2026-12-28.md#native-arm64-and-cross-host-recovery)
use the newer December 28 handoff with its own source digest. Keep the
two kits' evidence separate.

### Local evidence

From the workspace root, verify the selected source kit, saved service
responses, profile checks, mixed-workload reports and component logs.

```bash
(cd release/local/m7-dev-EXAMPLE && sha256sum --quiet -c SHA256SUMS && python3 -I -B verify.py)
```

The local checksum list detects file changes. It has no release authority.
Earlier test attempts remain outside this list. Those include the incorrect
interruption assertion, an unreadable container fixture before copying it
with explicit permissions and development vector generation.

The tested archive predates the appended results table in
`tests/state_mixed.md`. The evidence folder retains the updated document.
All source, fixture and executable-script inputs match the tested archive.
