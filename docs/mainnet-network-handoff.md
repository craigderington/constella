# Network handoff

The primary validator hosts the Explorer stack. The second public validator uses a separate host and independent upstream connectivity. Both serve P2P on TCP 7045 and disable mining. Never publish the PostgreSQL, Stats database or miner management interfaces.

For each relay, record the externally observed addresses and failure domain. From outside the hosting networks, use a clean follower restricted to that relay alone. Compare the full chain and genesis identifiers, height, tip and ledger digest. Repeat with fresh state and only the other endpoint. Confirm recovery after losing either path. DNS lookup or an HTTP test alone establishes no ledger agreement.

Keep the [first miner](mainnet-fleet-readiness.md) separate. Follow the [January checklist](mainnet-cutover-2027-01-01.md) before routing public traffic.
