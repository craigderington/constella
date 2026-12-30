> Historical design and evidence. For the January candidate see [the v7 review](mainnet-v7-review.md).

# Mainnet assumptions and risk decisions

This register accompanies the exact release. Paid independent review is not
planned. No risk is automatically accepted by time or a healthy testnet sample.
Craig reviews residual risks before mainnet. Reproduced critical/high defects
require remediation and regression evidence, or the release stays deferred.

| Topic | Behavior or assumption | Required disposition |
| --- | --- | --- |
| Probable primes | Fermat base-2 accepts passing composites | Assess chosen pseudoprime/search advantages; accepted outputs are not primality certificates |
| Work score | Difficulty-bit fourth power approximates quadruplet effort | Assess optimized-miner advantage and concentration |
| Clocks | Two-hour future allowance, parent minus 600 seconds, stepped retarget | Retain time/partition tests; assess manipulation assumptions |
| Finality | Work-based history can reorganize | Present inclusion/descendants and rollback; no absolute finality claim |
| Monetary rules | Fixed 50 coins per block, 30% PPLNS/70% escrow, no halving/cap | Approve exact policy and publish conservation/no-claims examples |
| Chain binding | Eight-byte tag omits some rule constants | Freeze all rules with source/profile/version |
| Peer answers | Authentication does not prove balances | Prefer a controlled full node and compare independent peers |
| Custody | Unencrypted seeds; expert node CLI uses raw keys | Checksummed TUI payment addresses, verified offline backups and retained receipts |
| Recovery | Trusts previously validated local storage | Never authenticate third-party state using a local checksum; state-only bootstrap is unimplemented |
| Capacity | Historical capture has few accounts/transactions | Measure supported workloads and disk/WAL/backpressure; retain expansion policy |
| Bootstrap | One cloud path presently serves testnet | Commission independent mainnet paths and test seed loss |
| Operations | Current hosts will switch sequentially from testnet to mainnet | Craig verifies retired testnet off-host archive/restore, stopped services/restart paths, retained-data disk headroom and mainnet commissioning; agents never access production |
| Assurance | Tests and documentation share project authorship | Disclose unaudited status, publish reproductions, invite voluntary scrutiny |

Final decisions record date, exact source/manifest hash, evidence, owner and
remaining limitations. This register does not approve deployment.
