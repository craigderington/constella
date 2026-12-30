# Evidence and scope

Use `python3 -IB tools/mainnet_evidence.py init "$NEW_PRIVATE_DIRECTORY"` only for a new directory. Each JSON record names a matching original report with the same stem and a `.report` extension. Keep reports private.

| Record | Evidence to preserve |
| --- | --- |
| relay | Independent public routes, external TCP and a blank follower synchronized on each path alone |
| fleet | Payout recovery, clocks, temperature holds, reboot and duty |
| capacity | Both architectures, joint workload, forks, service latency, timing limits and memory and disk headroom |
| restore | Off-host blank restore, full account and row comparison, independent archive loss and cold verification |
| alerts | Delivery of both fault and recovery with recipient confirmation |
| packet | Verified native kits, provenance, services, custody, advisory review and rollback |

Run `python3 -IB tools/mainnet_evidence.py check "$RECORDS" --packet-sha256 "$DIGEST"`. Verify the origin and scope of each report independently. Reuse a prior result only when the tested inputs and claimed scope still match.
