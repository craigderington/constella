# Recovery testnet at 500,000 shares

The recovery corpus is a regression baseline for replay, warm restart and account reconciliation. See [native recovery qualification](recovery-qualification.md) for measurements and hardware limits.

For a repeat, freeze an immutable public history export. Record its length and SHA-256. Compare a full replay against a durable reopen and an independent SQL import. Require identical canonical tip, balances, nonces and totals. Retain elapsed time, memory peak, disk usage and any restart errors.

A testnet result cannot establish v7 capacity, a production disk budget or off-host recovery.
