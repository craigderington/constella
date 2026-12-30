# January 1 cutover checklist

The earliest start is 2027-01-01 00:00 UTC, or December 31 at 19:00 US Eastern time. The proposed staging window begins at 23:40 UTC and ends at 23:45 UTC. This schedule grants no operating authority.

## Before the window

- Resolve the [protocol checks](mainnet-protocol-readiness.md), [storage qualification](ten-year-storage.md) and independent review of the complete packet.
- Confirm an off-host restore, alert and recovery delivery, separate bootstrap paths and [miner safety](mainnet-fleet-readiness.md).
- Verify [Explorer and Observatory](mainnet-web-readiness.md), [Stats](mainnet-stats-readiness.md) and the public status page against the same identity. Preserve recovery service until the authorized transition.

## At staging

Use [the host checklist](mainnet-host-reuse-cutover.md). Verify matching genesis on both paths, height zero and complete zero-account coverage. Keep wallets and mining held. Check fresh time synchronization and the actual public proxy responses.

## At and after the earliest start

Require explicit approval for the reviewed release and the separate first-miner release. Withhold additional miners until both validators and all web services agree on the first accepted proof. On disagreement preserve evidence and halt the affected work.
