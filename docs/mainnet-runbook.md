# Mainnet operator runbook

The November commands and image references are retired. Use the [January checklist](mainnet-cutover-2027-01-01.md) and the approved private inventory. Each role must have its own verified data path and pinned images.

1. Compare the signed release digest, clock and public network pins across the fleet. Check the [evidence index](mainnet-evidence-reuse.md) against the same packet.
2. Preserve the recovery archive and prove restoration on a different machine. Record the last recovery checkpoint, account totals and database rows.
3. Verify both validation-only relays, the internal databases and web endpoints. Leave the first miner held until the time, ledger, custody and thermal checks all succeed.
4. After the first accepted proof, compare both relays, the wallet, Explorer, Observatory and Stats on the same canonical height.

If any step fails, record UTC, release digest and last agreed height. Follow the [host recovery procedure](mainnet-host-reuse-cutover.md). Never mix networks in a single volume.
