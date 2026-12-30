> Historical design and evidence. For the January candidate see [the v7 review](mainnet-v7-review.md).

# Constella

## Prime constellation consensus with a rewarded prime gap search

Craig Derington and contributors · Technical draft 0.1 · November 20, 2026

### Abstract

Constella is an experimental proof-of-work currency with two mathematical
workloads. A sharechain searches for prime constellations and orders transactions.
A second workload submits prime-gap claims, rewarded from an escrow funded by
block issuance. Recent shares receive work-weighted PPLNS payments without a
custodial pool operator. A C node validates the network; a Go Explorer independently
implements validation and accounting; a Rust terminal wallet uses a C signing core.
Persistent local validation state supports restart and recovery without repeating
every historical proof on ordinary startup.

This draft specifies the implemented v5 design and its principal assumptions.
The live recovery testnet and experimental mainnet profile are separate networks.
Mainnet parameters are candidates until an exact release is frozen and approved.
Constella has not received an independent security audit. Internal tests,
public scrutiny and this paper do not provide independent assurance.

## 1. Purpose and prior work

The goal is to combine a verifiable monetary ledger with searches for structured
probable primes and gaps. The mathematical outputs are inspectable computational
results. They do not prove an unproved number-theory conjecture, promise a practical
application, or establish that this design consumes less energy for a given level
of network security than another protocol.

Primecoin introduced a cryptocurrency workload based on Cunningham and bi-twin
prime chains [1]. Riecoin uses prime constellations and is the closest comparison
to Constella's consensus search [2]. Gapcoin searches for large prime gaps [3].
These projects establish prior art for prime-search currencies. Constella's design
combines constellation shares, work-weighted on-chain payouts and an escrow-funded
gap lane. This combination is not a claim to have invented prime-based mining.

## 2. System and trust model

Every full node checks proof rules, parent linkage, serialization, signatures and
deterministic ledger transitions. Canonical history is the path with greatest
accumulated share work. There is no committee that authorizes transactions and no
trusted server that may mint a balance. The Explorer is a separate implementation
and public interface; the C node does not trust its database for consensus.

Adversaries may generate identities, choose proof inputs and public keys, send
malformed or expensive traffic, partition peers, manipulate permitted timestamps,
censor transactions and mine competing histories. Authentication establishes key
possession, not honest account answers or Sybil resistance. A wallet querying one
peer depends on that peer for liveness and account information; it is not receiving
a cryptographic account-state proof. Network majority-work assumptions, eclipse
resistance and concentration of optimized mining remain consequential risks.

Host compromise can disclose unencrypted spending keys and invalidate local
database assumptions. Storage checksums detect certain accidental faults; they do
not authenticate state supplied by an adversary. Initial synchronization validates
history. Public snapshot bootstrap is a separate proposal, not an implemented
shortcut or a mainnet capability.

## 3. Constellation shares and blocks

The candidate pattern is `(p, p+4, p+6, p+10, p+12, p+16)`. The search uses
`p = base(seed, bits) + 210*k`, with `p = 97 mod 210` and `0 <= k < 2^40`.
The base construction sets the requested high bit, places header-derived hash
material below it, and rounds to the required residue. Exact byte construction
is in `src/share.c` and the C/Go vectors.

The seed is BLAKE2b-256 of the first 116 serialized header bytes. It commits to
the previous share, time, payout public key, difficulty, network marker and payload
root. Changing a payout address or payload changes the search. A share identifier
is BLAKE2b-256 of the entire 124-byte header, including the offset `k`.

A valid share has at least four leading members passing the specified Fermat
base-2 probable-prime test. A block is an ordinary share reaching a higher tuple
threshold: five on the recovery testnet, six in the mainnet candidate. Blocks have
no separate header format. Expected block spacing depends on difficulty and the
conditional frequency of the additional probable primes. A four-second share
target is not a four-second block target, and observed quintuplet testnet block
frequency does not qualify sextuplet mainnet issuance timing. A later pattern
member cannot replace a failing earlier member in the required prefix.

The consensus predicate accepts probable primes, including any composite that
passes that predicate. Replacing it with a stronger primality test on the acceptance
path changes consensus. Independent certificates or stronger tests may be attached
to scientific presentation, with their own stated guarantees. The feasibility of
deliberately chosen pseudoprime strategies is an important design assumption and
must not be hidden behind the word "prime".

## 4. Ordering, difficulty and payload commitments

For a share with difficulty `b`, credited work is `floor(b^4 / 65536)`. The rule is
a protocol-defined approximation to the search effort for four leading probable
primes; it is not an exact hardware-independent measurement of energy or elapsed
time. Cumulative work uses saturating unsigned 64-bit arithmetic. Ties select the
lexicographically smaller 32-byte share identifier. Descendants need not be blocks
to contribute work or confirmations.

The target is four seconds per share. At eligible 32-share boundaries, the node
compares the parent-to-ancestor span with 128 seconds. A span below half the target
adds 32 difficulty bits; otherwise below 80% adds 8. A span above twice the target
subtracts 32; otherwise above 125% subtracts 8. Difficulty is clamped to 64-1024.
The source specifies the startup boundary and exact ancestor walk. This is not
Bitcoin's retarget algorithm or Riecoin's ASERT algorithm.

A share must have parent height plus one, the expected difficulty, and its profile's
version and marker. Time may be at most 7200 seconds ahead of a validator's current
clock and at most 600 seconds behind its parent. These allowances make accurate
clocks and time-manipulation testing important; they do not establish resistance
to all timestamp attacks.

Each share carries at most 16 transactions and two science claims. For a nonempty
payload, its root is BLAKE2b-256 of `CSTL-TXR`, serialized transactions, `CSTL-SCI`,
and serialized claims, in that order. Both tags are eight ASCII bytes. An empty
payload has an all-zero root. Declared list lengths must exactly match message
length. Proof verification, root recomputation, signatures and science validity
are independent conditions of share validity.

## 5. Transactions and accounts

A transaction is 152 bytes: 32-byte sender public key, 32-byte recipient public key,
unsigned 64-bit amount, fee and nonce, and a 64-byte signature. Integers are little
endian. One coin is 100000000 atomic units. Account addresses on the wire are raw
public keys. Human-readable address safety is a wallet concern and does not change
these consensus bytes.

The signature message is `CSTL-TX2 || chain_id || transaction_body`, where the body
is the first 88 transaction bytes. Signatures use Monocypher's EdDSA with BLAKE2b,
which is distinct from SHA-512-based RFC 8032 Ed25519 [4]. The v5 acceptance policy
rejects small-order sender keys before applying the shared cofactored verification
policy. C and Go must accept the same encodings and signatures.

An invalid signature makes the share invalid. A correctly signed transaction whose
amount is zero, funding is insufficient, nonce is wrong or arithmetic is unsupported
is skipped during deterministic ledger processing. Successful transfers debit
amount plus fee, credit the recipient, credit the containing share's miner with
the fee, and increment the sender nonce. Transactions are processed before the
containing share's block reward, so that reward cannot fund a transaction earlier
in the same share. Self-transfers and overlapping recipient/miner accounts follow
the same checked arithmetic. Reorganizations undo transfers and rewards.

Inclusion is reversible. A peer acknowledgement means receipt or mempool admission,
not payment finality. The current wallet saves signed bytes durably before broadcast
and retries those exact bytes after an uncertain acknowledgement. An authenticated
fresh sender nonce helps detect rollback; it does not turn a malicious peer's
account response into an independently verified balance.

## 6. Issuance and PPLNS

Every block issues 50 coins. The current candidate has no halving schedule or
economic hard supply cap. There is no monetary genesis allocation in the candidate
ledger. The numerical bounds of implementation types are not a substitute for a
long-term monetary policy. Any supply-policy change requires a protocol decision.

Thirty percent, or 15 coins, is divided by share-work weight across the last 256
shares of that block's ancestry, including the block. Integer rounding remainder
goes to the block finder. The remaining 35 coins enter the science escrow. The
reward rule is shared by all validators and has no custodial pool payout authority.
PPLNS does not itself prevent mining centralization, withholding or majority-work
attacks. Fees redistribute existing balances and do not create additional issuance.

An accounting invariant for representable valid history is:

`sum(account balances) + escrow = 50 coins * canonical block count`.

Science-paid totals describe distribution from issuance, not a second minting
source. Reward conservation, integer remainders and reversible state are tested
against replay implementations; rare arithmetic or allocation failures must halt
processing instead of silently producing a new monetary interpretation.

## 7. Prime gap science lane

A science claim is `(k, g)`, encoded as an unsigned 64-bit offset and unsigned
32-bit gap. It asserts that the region value plus `k` and that value plus `k+g`
pass Fermat base-2, with no interior integer passing that test. Accepted gap sizes
range from 384 to 4096, with `k < 2^40`. A gap in this consensus sense is not
automatically a mathematically certified gap between proven primes.

The 256-bit search region sets the top bit and incorporates 192 low bits from
`BLAKE2b-256(CSTL-SCI1 || anchor || miner)`. The anchor is the ancestor at
`floor((height-1)/256)*256`, with genesis used for the initial epoch. It belongs to
the submitting share's parent chain, not an unrelated current best tip. Each
miner's region is therefore bound to its address and an ancestry-specific epoch.

Repeated offsets within one share are invalid. Across shares in an epoch, only
the first `(miner, epoch, k)` occurrence receives payable credit. That occurrence
can participate in multiple later block windows, like an ordinary PPLNS share;
"deduplicated" does not mean it receives only one payment ever. Claim weight
doubles every 123 units above the minimum gap, with linear interpolation and a
cap of `2^40`.

After adding 35 coins on a block, the ledger releases ten percent of the resulting
escrow, using integer multiplication before division. Payable claims in the last
256 shares divide that release by weight; rounding remainder goes to the finder.
If no payable claims have weight, the release stays in escrow. Thus the often
quoted 315-coin post-release equilibrium assumes a qualifying science window on
each block; it is not a universal escrow cap. Counters that accumulate claim
participation across payout windows must not be advertised as unique discoveries.

## 8. Network identity and transport

Profiles are compiled explicitly. A transaction chain ID is the first eight bytes
of BLAKE2b-256 over little-endian version, block threshold, genesis difficulty and
genesis time. Wire magic and a share marker further distinguish profiles. The ID
does not commit every rule; changing an omitted parameter without a coordinated
profile change can still create an incompatible network.

The live recovery testnet has chain ID `743c9132822e62ea`, magic `0x52355443`,
marker 7 and genesis timestamp 1793577600. Craig selected a fresh mainnet genesis for November 30, 2026 at 00:00 UTC.
Its profile has ID `c3a06d881699acdf`, magic `0x4d355443`, marker 6 and timestamp
1795996800. The genesis ID is
`d7038d69d89efe5dd79c80cecfdd61771ac146e5644e39de3e225067398cc7fa`.
These selected constants require matching release qualification; they do not
by themselves approve a final release. Testnet funds and histories do
not migrate to mainnet.

Peers exchange ephemeral X25519 keys and persistent identity public keys, then sign
a transcript containing both ephemeral keys, both identities, wire magic and chain
ID. Directional keys derive from the shared secret and network-bound identity
context. Authenticated framing protects message metadata and payload. A peer's
network identity is distinct from its spending key. Small-order/invalid inputs,
reflection, cross-profile traffic, lengths and lifecycle behavior require common
C/Go tests. An identity is cheap to create and supplies no proof of honesty.

Peer discovery caches addresses, uses bounded new/tried tables, groups addresses
by network and limits connection resources. Operators need diverse independent
bootstrap paths. A second hostname on the same machine is not provider diversity.
The mainnet candidate embeds no approved public seed; operators must explicitly
configure peers until that deployment decision is made.

## 9. Persistence and recovery

The C implementation uses LMDB for durable verified history, indexes, accounting
progress and undo. The Go Explorer stores verified/canonical history and derived
tables in PostgreSQL. Ordinary restart restores committed local progress and
processes outstanding work. Explicit offline recovery handles import/reindex,
export and preserved backups; it must not silently treat another network's files
as its own. Historical flat-file releases and durable-storage releases have
different rollback constraints.

Local recovery trusts the previously validated state on the same protected host.
An exported database is not authenticated merely by carrying an internal checksum.
Any future third-party snapshot path must distinguish operator trust, validated
history, deterministic state commitments and background verification. State-only
bootstrap remains unimplemented and is not claimed by this release.

## 10. Implementation evidence and limits

November 2026 qualification replayed a frozen 523543-record historical testnet
capture, with canonical height 511990. Independent C/Go paths agreed on every
account and supported total; ordered fingerprints agreed across six SQL tables.
The capture had five accounts and four applied transactions, so its length does
not qualify large account populations or saturated transaction traffic.

Restored Explorer state loaded in 0.359 seconds on the measured AMD64 fixture
under a combined 4 GiB/two-CPU budget and 0.093 seconds on native ARM64. Recorded
restart cases reprocessed zero old raw records and had zero OOM events. These
are local fixture measurements, not end-to-end initial synchronization times,
physical power-cut guarantees or a cloud storage-service certification.

The recovery testnet began November 2. The November 20 morning sample showed
matching full tip and four account states across three miners and the public
cloud peer, with a fresh Explorer check. This is useful sampled operational
evidence, not continuous adversarial coverage. Full-host recovery at height
500000, long-term workload growth, bootstrap diversity and delivered operational
alerts remain separately tracked launch checks.

## 11. Custody, release and residual risk

Wallet seeds are unencrypted private files. Backups must be verified on a blank
disposable device using test funds before valuable use; transaction receipts must
be retained. Mainnet and testnet require separate key defaults, receipt stores,
data directories and databases. The candidate mainnet TUI uses generic Bech32m addresses with the cst prefix,
a byte version of 1 and the unchanged 32-byte public key. It rejects checksum,
network, version and canonical-padding errors before payment review. The expert
node CLI and low-level signing API still use raw keys; they do not gain that
human-entry protection. This address format is a candidate release choice. Confirmation-depth policy must account for
reorganization risk instead of presenting a universal finality guarantee.

A release binds exact source and rules to architecture-specific executable hashes,
dependency notices and tested deployment profiles. Checksums detect changes only
when their expected values arrive through an authenticated channel. They do not
identify the publisher by themselves. Public operators should start validation-only;
cloud relays keep mining and thermal sampling disabled. Mining requires genuine
fresh host telemetry, bounded resources and synchronized history.

Residual risks include probable-prime constructions, timestamp/difficulty games,
work-model assumptions, mining concentration, eclipse attacks, memory-safety bugs,
cross-language divergence, custody mistakes, dependency compromise, storage growth
and host failure. No paid independent audit is planned. Publication of this draft
invites criticism; it does not certify correctness. Unresolved critical defects
still block release. The maintainer's final launch decision must identify the
exact candidate, evidence and accepted remaining risks.

## 12. Reproduction and references

Source entry points are `src/share.c`, `src/chain.c`, `src/ledger.c`, `src/science.c`,
`src/tx.c`, `src/net.c`, `src/recovery.c`, `explorer/internal/consensus/`,
`explorer/internal/proto/`, `explorer/internal/signature/` and `wallet/`.
`tests/fixtures/network-profiles.json` contains public profile vectors. The
repository's protocol, recovery and launch records specify reproduction commands
and the limits of each result. A source archive identifies exact bytes; a Git
revision alone does not identify an uncommitted working-tree candidate.

1. Sunny King. *Primecoin: Cryptocurrency with Prime Number Proof-of-Work*.
   July 7, 2013. https://primecoin.io/primecoin-paper.pdf

2. The Riecoin Developers. *Riecoin Whitepaper*, sections on proof of work and
   prime constellations. https://riecoin.xyz/Whitepaper/

3. Gapcoin Project. *The Gapcoin project*. https://gapcoin-project.github.io/

4. Monocypher. *Public key signatures*, high-level EdDSA and low-level acceptance
   behavior. https://monocypher.org/manual/eddsa

5. Constella repository. *Recovery qualification*, *v5 protocol*, *network profile
   vectors* and *pre-mainnet launch status*. These implementation records accompany
   the exact release; historical observations retain their original network.
