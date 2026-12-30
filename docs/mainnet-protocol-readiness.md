# January protocol checks

Use `release/mainnet-v7.json` for the identity under review. Protocol 7 uses marker 9, a 156-byte share and wire magic `4d375443`. The expected chain is `9f2becd0017a600e`. Compare the full genesis hash in every component.

Run `make review-v7-test` to check identity agreement, restart, foreign-state rejection and the validation cursor. Run `bash tests/review_relay.sh` with the pinned local PostgreSQL image for the separate positive-height fixture. The fixture cannot serve as a bootstrap peer for mainnet.

Check the service configuration separately using [the v7 rehearsal](mainnet-v7-review.md). Review live ingress at the earliest allowed time, parent-state validation across forks, wallet network separation and rejection of earlier testnet data.
