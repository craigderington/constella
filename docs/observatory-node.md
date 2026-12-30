# Node telemetry and the live peer sky

The optional C build reports authenticated peer identities and local proof
traffic to a private Unix socket. The browser draws actual observed peer pairs
and distinguishes receipt, local acceptance, queued relay and completed local
socket writes. A write does not establish remote receipt or acceptance.

## Connect a local observer to recovery testnet

From the repository root:

```sh
make observatory-node
```

Open `http://127.0.0.1:3489/observatory`. This starts a new local validation-only
node on recovery testnet `743c9132822e62ea`, using
`explorer.catasterism.xyz:7044` as its explicit bootstrap. It does not start the
historical preview. Peer stars can appear before initial chain validation has
finished. Highest local height is this observer's validated state, not the
network's current height. Initial history is marked historical and does not
produce discovery flares. The standalone observer has no database or canonical
proof index, so its Discoveries button is disabled.

The launcher sets `CONSTELLA_MINE=0`; mining workers, temperature sampling and
spending-wallet creation remain disabled. It creates separate private marked
state under `constella-data-observatory/`, and a temporary private receiver
directory. It never reuses existing miner data or keys and refuses unmarked,
foreign or unsafe state. Existing deployment services and testnet miners are
not changed. Initial history download, validation and disk growth still consume
resources; this local launcher is not a dedicated-host capacity qualification.

Ctrl-C stops both owned processes and removes their runtime socket. Validated
node history remains for the next run. Do not delete that history to restart.
No background service or automatic restart is installed.

If either local port is occupied, the launcher reports it before starting a
node. To choose different ports or state after building:

```sh
python3 tools/observatory-node.py --port 3490 --p2p-port 17045 --state ./constella-data-observatory-alt
```

The original `make observatory-preview` remains historical playback on port
3487. The two commands serve different sources. The node launcher opens only a
loopback HTTP listener, advertises no new public endpoint, and never changes
firewalls or production configuration.

## Integrate an existing local node and Explorer

Build `constella-testnet-recovery-1-observe` explicitly. Ordinary node builds
compile observation hooks out. Set `CONSTELLA_OBSERVE_SOCKET` to the absolute
path of an already running receiver's socket. Both node and receiver must run
under the same Unix UID; the immediate socket directory must be owned and
private, and the socket must have mode 0600. A separate receiver can run with:

```sh
mkdir -m 700 /tmp/constella-observer-local
./constella-observatory --observatory-socket /tmp/constella-observer-local/observe.sock --observatory-listen 127.0.0.1:3489
```

The normal indexed Explorer can receive the same local format when
`EXPLORER_OBSERVATORY=1` and `EXPLORER_OBSERVATORY_SOCKET` names its private
socket. Its Peer network and Discoveries buttons keep node identities separate
from payout identities. Only one receiver can bind a socket path. Existing
sockets are never automatically unlinked or taken over.

Native Linux telemetry is implemented. The [two-phase recovery deployment](../deploy/testnet-recovery-1/observatory/README.md)
adds an opt-in Compose overlay with a private same-UID socket after the
Discoveries-only canary. The base stack remains unchanged. Craig alone operates production. To roll back
local observation, stop its launcher, or stop the receiver and remove the
node's observation setting at the next deliberate restart. Keep original node
storage and keys. No database or wire-format migration is involved.

## Observation guarantees and limits

Peer-up records are emitted after signature verification and session key
derivation, not merely after a TCP connection. The node's public transport
identity is separate from its payout address. Short-lived authenticated wallet
clients are peer identities too; stars do not prove a count of physical
machines, miners or independent operators.

Each peer session has a bounded queue of 32 proof completion markers. A queued
event means bytes entered the output queue; a written event is emitted only
after the complete encrypted frame has been accepted by local socket writes.
Dropping a connection cannot turn an unfinished marker into a written event.
An overflowing marker queue loses observations, not proofs or network output.

The emitter uses nonblocking Unix datagrams, fixed 224-byte records and a
256-record-per-second cap. It has no per-event allocation, JSON, file log or
retry loop. A missing, full or restarted collector never holds the node's
validation loop. Loss counters and sequence gaps expose incomplete telemetry.
Receiver reconnection is retried at most every five seconds; periodic node and
peer samples rebuild the view after loss without restarting the node.

The receiver verifies Linux Unix credentials, admits the same UID only, binds
each active node boot to its sending process, and rejects foreign-network,
malformed, stale and replayed records. Unexpected passed file descriptors are
closed. This authenticates a local reporting process, not the truth of its
reports. Remote report transport, independent observer signatures and global
network discovery remain separate work.

Live state is bounded to eight local reporters, 32 peer sessions per reporter
and 64 recent proof observations. Changes are published at most five times per
second. A reporter or link becomes stale after 15 seconds without a sample;
stale links are retained briefly as unknown rather than being claimed live.
Coverage limits and observation loss are shown explicitly. The API preserves
individual reporter/session observations. The sky combines parallel sessions
and reports from both ends into one visual peer pair, so it does not count
duplicate reports as extra connections.

Passive Linux TCP RTT is sampled without adding P2P ping messages. Unknown RTT
stays unknown. Animation is slowed for visibility. Events carry per-process
monotonic timestamps, but cross-machine propagation duration and causal paths
are not inferred from arrival order. All existing P2P frames, proof rules and
reward accounting remain unchanged. Telemetry contains public node/proof IDs,
not IP addresses, private keys, spending addresses or transaction payloads.

## Local record format

`CSTLOBS1` is a local datagram ABI, not a consensus protocol. Integers are little
endian; records are exactly 224 bytes, with zero reserved bytes.

| Offset | Bytes | Meaning |
| --- | --- | --- |
| 0 | 8 | `CSTLOBS1` |
| 8 | 8 | Chain ID |
| 16 | 32 | Genesis ID |
| 48 | 16 | Random process boot ID |
| 64 | 8 | Attempted observation sequence |
| 72 | 8 | Local monotonic nanoseconds |
| 80 | 8 | Wall-clock Unix seconds |
| 88 | 1 | Kind from `src/observe.h` |
| 89 | 1 | Inbound, mining, sample or historical flags |
| 90 | 2 | Reserved |
| 92 | 4 | Observed proof height or local committed height |
| 96 | 8 | Connection session, zero for local-only observations |
| 104 | 32 | Reporting node public identity |
| 136 | 32 | Authenticated peer public identity, otherwise zero |
| 168 | 32 | Proof/tip ID, otherwise zero |
| 200 | 8 | Cumulative dropped observations |
| 208 | 4 | Passive RTT microseconds, UINT32_MAX if unknown |
| 212 | 2 | Local result/tuple code, interpreted by kind |
| 214 | 10 | Reserved |

## Verification

```sh
make observatory-test
```

The C test checks encoding, private paths, rate limiting and a full socket. The
isolated three-node lab searches one real proof with the bounded C QA helper,
then checks receipt, acceptance, queueing and writes through A to B to C.
All nodes run validation-only. It also checks unauthenticated sockets, collector
restart without node restart, and stale reporter handling. It uses no external
peers and stops all owned processes.

Go tests cover the binary boundary, node/peer identity separation, boot/session
replay, admission bounds, stale links, Unix credentials and passed-descriptor
cleanup. The core C regressions and Go race suite pass locally. Native ARM,
long-duration performance and combined host resource qualification remain open.
