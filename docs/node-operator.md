# Running a validation node

Verify the kit digest against a separately authenticated source. Inspect its manifest and network before creating state. Use a separate private directory for each network. A validator needs no payout key or temperature helper.

For the [recovery testnet](testnet-recovery-1.md), inspect `python3 node-kit.py --help` in the verified kit. Initialize only an unused state directory with an explicit recovery peer. Confirm chain `743c9132822e62ea` and compare the full tip against an independently verified checkpoint before relying on balances.

For January, follow [the v7 service review](mainnet-v7-review.md). A historical node kit cannot authorize a January deployment. Preserve state and stop synchronization on any network or ledger mismatch.
