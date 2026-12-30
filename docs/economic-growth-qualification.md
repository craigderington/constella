# Economic workload and storage qualification

December 1, 2026. Finite local AMD64 economic-growth qualification passed;
the capacity launch gate remains open for the larger scope below. The November30
immutable review packet is unchanged.

Earlier evidence separately covered a large, sparsely transacted testnet history
and one million C accounting records. This campaign adds real signed payments,
new signing accounts, mainnet proof validation, P2P ingestion, durable node state,
Explorer SQL indexing and recovery in one isolated workload.

## Workload and acceptance

The public deterministic test miner obtains an actual six-prime mainnet block
at the unchanged 384-bit genesis difficulty. It funds distinct signing accounts
with sixteen transactions per share. Each new account then sends one payment
back, exercising signature verification, account allocation, nonces and fees.
Each recipient must finish with balance 599 atomic units and nonce 1; total
balances plus science escrow must equal 50 coins per accepted block. No keys
or funds from a live network are used. Science claims, forks and adversarial
recovery faults beyond those below are outside this particular workload.

Run a 256-recipient pilot, then larger recipient counts. The same validated
funding block can be reused as input to a fresh isolated history; no accounts
are injected and no proof checks are bypassed. All message and difficulty
limits are the actual selected mainnet rules.

| Service | Memory / swap maximum | CPU maximum |
| --- | --- | --- |
| Node | 512 MiB / no extra swap | 0.50 |
| Explorer | 1536 MiB / no extra swap | 0.50 |
| PostgreSQL | 384 MiB / no extra swap | 0.25 |

These are the proposed production service limits. Local disk/CPU hardware is
not Lightsail, and these limits do not simulate cloud IOPS or total host memory.
The disposable sender and independent reference tools have separate budgets;
they are excluded from candidate service measurements. PostgreSQL is accessible
only on the fixture's private internal bridge. No host ports are published and
both bridges lack an external gateway.

Acceptance checks, fixed before the economic run:

- Exact mainnet node, Explorer and recovery executables from the current review
  kit; binary, helper, source and input hashes retained in the report.
- Every SQL account balance, nonce and share count and all economic totals
  equal the independent full-path C reference; every payment applies.
- API p95 and p99 at most two seconds, including Docker probe overhead.
  Record responses during ingestion as well as a mixed 100-query sample after it.
- Post-ingestion indexing/account agreement within 180 seconds. Restarts must
  recover serving agreement within 60 seconds. Report ingestion throughput
  separately; a burst is not a sustained arrival-rate qualification.
- No OOM kills. Record each service's cgroup peak memory, CPU counters, node
  allocated disk, PostgreSQL relations/database footprint and WAL generated.
- Forced Explorer process loss, PostgreSQL restart and clean node restart;
  a database trigger rejects reconstruction of already verified proofs.
- Complete SQL dump restored into another disposable database, with every field
  in all six public tables hash-equal. Durable C state must match every reference
  account; the exact recovery executable must export the identical raw history.
- Preserve failures separately and remove only fixture-owned containers,
  anonymous database volumes and networks. Keep evidence and node copies local.

`tests/economic_fixture.c` generates/sends the workload. The manual driver is
`tools/qualify-economic-growth.py`; its `--plumbing-only` mode explicitly makes
no economic-growth claim. Reports belong under ignored
`release/local/economic-growth-EXAMPLE/`, separately from frozen release inputs.

## Local reproduction

Use new directories and files for every attempt. From the repository root:

```sh
python3 tools/build-economic-qa.py --out release/local/economic-tools-NEW
mkdir release/local/economic-generator-NEW
release/local/economic-tools-NEW/economic-fixture generate \
  release/local/economic-generator-NEW \
  release/local/economic-NEW.history 256
python3 tools/qualify-economic-growth.py \
  --kit release/local/mainnet-cutover-EXAMPLE/release-review/constella-mainnet-20261130-linux-amd64 \
  --fixture release/local/economic-NEW.history \
  --generator release/local/economic-tools-NEW/economic-fixture \
  --oracle release/local/economic-tools-NEW/replay-audit \
  --node-audit release/local/economic-tools-NEW/recovery-audit \
  --out release/local/economic-services-NEW
```

The initial six-prime funding search can take minutes or longer. To avoid
repeating it, pass a previously validated history as the final optional argument
to `generate`; only its first framed record is reused. The generator accepts
recipient counts divisible by sixteen, between sixteen and 65536 inclusive.
Keep public test seeds separate from all real keys. This helper does not run
through the public mainnet mining-release guard; its own network is isolated
and it must never be pointed at public endpoints.

Transaction timestamps retain four-second spacing. The generator chooses their
base near its start time, bounded so the final timestamp is at most 6000 seconds
ahead at generation start. This allows accelerated local ingestion under the
unchanged two-hour future-time limit; it is not a test of real-time arrival
spacing. Delayed runs can become historical: nodes intentionally suppress live
gossip for shares older than ten minutes. Regenerate timestamps/proofs or use an
explicit historical-sync rehearsal rather than misreporting missing gossip as
validation failure.

## December 1 results

The 257-account/512-payment pilot, 4097-account/8192-payment run and
16385-account/32768-payment run passed. The two larger cases used the final
sender fix and all acceptance checks above, including
fresh post-restart peer checks, independent Python raw/transaction-row checks
and a copied stopped-node restore. Every share used unchanged 384-bit difficulty.

| Observation | 257-account pilot | 4097-account run | 16385-account run |
| --- | --- | --- | --- |
| Applied payments | 512 | 8192 | 32768 |
| Real shares | 33 | 513 | 2049 |
| Ingestion seconds | 9.73 | 203.90 | 566.10 |
| Stats-query p99 during ingestion/catch-up | 0.742 s | 1.260 s | 0.249 s |
| Mixed-query p99 after catch-up | 0.607 s | 0.182 s | 0.183 s |
| Loaded node cgroup peak | 11.03 MiB | 14.61 MiB | 26.75 MiB |
| Loaded Explorer cgroup peak | 21.35 MiB | 23.95 MiB | 33.73 MiB |
| Loaded PostgreSQL cgroup peak | 89.68 MiB | 140.37 MiB | 274.60 MiB |
| Added allocated node storage | 274432 B | 3850240 B | 15294464 B |
| Added SQL relations/indexes | 1187840 B | 10715136 B | 41164800 B |
| Generated WAL above empty baseline | 1474616 B | 23866504 B | 103291192 B |
| SQL custom dump | — | 3993137 B | 15836988 B |

The original pilot checked recovered state but accepted the persisted health
label without requiring its timestamp to advance. The later run requires a
fresh peer check after each restart. The two larger cases passed those checks
in 12.09–21.12 seconds. Their catch-up plus fresh final check took 11.74s and
10.57s after ingestion. These
times include waiting for the Explorer's twenty-second check cycle, measured
after the corresponding Docker start/restart command returned. Initial runtime
recovery is also recorded in the retained logs. Memory values above are loaded
cgroup peaks, including charged file cache, not process RSS or total host RAM.

Earlier attempts are retained: fixture directory ownership, historical gossip
suppression, a plumbing-only restart probe above two seconds, the >64-account
`sample` health label, and the bulk sender reusing a wallet API's single ten-second
deadline. Only the fixture sender changed to renew a bounded deadline for each
exchange. The node/Explorer/wallet release binaries and capacity thresholds did
not change. The failed sender assertion produced container exit139; no core
was captured (`core_pattern` is `|/bin/false`). Source/API timing and the successful
longer retry support the sender-deadline diagnosis. Candidate services remained
running with no recorded OOM at that failure.

Reports and complete failed-attempt logs are in ignored
`release/local/economic-growth-EXAMPLE/`. The consolidated review is
`capacity-review/README.md` and `capacity-review/summary.json` in that directory.
Verify the hash-bound evidence from that evidence directory with
`sha256sum -c capacity-review/EVIDENCE-SHA256SUMS`.
All fixture containers, anonymous PostgreSQL volumes and internal bridges were
removed; evidence and stopped-node copies remain local. The exact November30 review packet
remains unchanged and unapproved. No physical-host recovery, production operation,
testnet retirement, public mining or release publication occurred.

## Remaining capacity decision

Successful finite runs establish their measured workload, not a 90-day or
one-year operating envelope. Record supported account count, transaction rate,
history size and recovery time together before declaring capacity qualified.
Do not derive a guaranteed disk lifetime from one small database, linear account
extrapolation, or WAL LSN growth alone. Include retained testnet/Stats volumes,
retirement archives, mainnet history/indexes/undo, WAL and backup/restore space.

The storage budget needs an explicit operating envelope. As a planning
illustration only, the two larger samples added 1723–1778 bytes of combined node
and SQL relations per payment at their particular account/payload mix. Sixteen
transactions per four-second share is four per second, or 31104000 over 90 days.
Straight-line multiplication gives 49.91–51.50 GiB of active node/SQL growth,
before retained archives, backup/restore copies and WAL peaks. The accepted
November30 inventory had 55.96 GiB free; reserving 20 GiB leaves 35.96 GiB before new
retirement archives. That illustration already exceeds that planning allowance.
It is not a validated forecast, worst-case bound or guaranteed disk lifetime;
vacuum/bloat, forks, claims, account mix and long-history behavior remain
unqualified. Cumulative generated WAL must not be confused with retained WAL.
The written 90-day/year requirement remains in force unless Craig explicitly
reviews a different initial operating scope; today's finite pass does not waive it.

Before actual cutover, Craig measures remaining bytes and inodes after the
retirement archives are present. Initial operational planning reserves at least
20 GiB free, alerts before that boundary, and holds further commissioning if
headroom is insufficient. Increasing account/history cardinality or operating
outside measured throughput requires a new qualification and resource review.
The delivered-alert test and physical host verification remain separate items.
