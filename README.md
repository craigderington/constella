# Constella

Constella is a cryptocurrency network that searches for prime constellations
and prime gaps. **Mainnet v7 is live** on chain `9f2becd0017a600e`.
A validation node independently checks the sharechain and relays valid data.
It runs without a wallet, mining hardware, Docker or a database server.

[Explorer](https://explorer.catasterism.xyz/) · [Stats](https://stats.catasterism.xyz/) · [Observatory](https://explorer.catasterism.xyz/observatory)

## Run a mainnet node

Use a regular user account on 64-bit Linux. Run `uname -m` to pick the
[validator download](https://catasterism.xyz/#run) for your CPU.

| Linux architecture | Version 1.0.0 | Archive SHA-256 |
| --- | --- | --- |
| `x86_64` (Intel or AMD) | [AMD64](https://catasterism.xyz/downloads/v1.0.0/constella-1.0.0-linux-amd64.tar.gz) | `a2eccf523fb65e81c9bc8f5347fad09bd0b5ad273808fd57bcd2d9f0f5bec573` |
| `aarch64` (64-bit ARM) | [ARM64](https://catasterism.xyz/downloads/v1.0.0/constella-1.0.0-linux-arm64.tar.gz) | `a4dd0dd941330e24d067a6fda1a2f16767e0c5ed348366416402af969a4734b2` |

From the directory where you saved the archive, check its hash against the
table, extract it and start the node. On ARM64 use `arm64` in place of `amd64`.

```sh
sha256sum constella-1.0.0-linux-amd64.tar.gz
```

If the hash matches, run these commands in a fresh directory containing the archive.

```sh
tar -xzf constella-1.0.0-linux-amd64.tar.gz
cd constella-1.0.0-linux-amd64
./constella
```

The launcher selects validation mode, configures both public peers and starts
the bundled static executable. It listens on **TCP 7045 on all IPv4 interfaces**.
Allow outbound connections. For outbound-only use, block inbound TCP 7045
at your firewall. No port forwarding is needed to sync.

Look for `validation-only`, chain `9f2becd0017a600e`, a positive `peers` count
and an increasing height (`h`). The first status line can take 30 seconds.
**`duty=0%` is correct** for a validator. Initial sync verifies historical shares
and can take longer as the chain grows.

Press **Ctrl+C** to stop. Run `./constella` again to resume. Your private
peer identity and database stay in `$HOME/.constella-node-mainnet-v7`.
Keep that directory private. Read the [operator guide](docs/node-operator.md)
for upgrades, backups, network checks and troubleshooting.

## Mainnet identity

| Setting | Value |
| --- | --- |
| Protocol | 7 |
| Chain ID | `9f2becd0017a600e` |
| Genesis ID | `49779ddff252a324863f0e86833ce54338eff8dfb8c727d75db5e914df9a8787` |
| Bootstrap peers | `explorer.catasterism.xyz:7045`, `relay2.catasterism.xyz:7045` |

The distribution is for validation and relay only. A validator earns no mining
rewards. You never need an operator's private release packet, signing key,
payout address or SSH access to join. Constella is experimental and has not
been independently audited. Disk use grows with chain history.

## Build a validator from source

Use a Linux C11 toolchain, GNU Make, GCC with static musl development files,
and the vendored sources. Select the mainnet target explicitly.

```sh
make v7-node CC=musl-gcc
./release/local/v7-service/v7-node --version
```

Expect `constella 1.0.0 protocol=7 network=mainnet chain=9f2becd0017a600e`.
The raw service binary requires explicit settings. Follow the
[source build instructions](docs/node-operator.md#start-a-source-build)
to supply them. Local builds may have different hashes from release binaries.

## Historical profiles and development

The root Compose file, plain `make` and older guides target historical networks.
Testnets `743c9132822e62ea` and `2094b0868a27b032` are retired. Never import
their databases, keys or receipts into mainnet. Testnet balances do not transfer.

The C validator, Go/PostgreSQL Explorer and Rust wallet are separate components.
Developers can run `make test`, `make recovery-test`, `make protocol-test` and
`make checkpoint-test` for local regressions. See [contributing](CONTRIBUTING.md),
[security](SECURITY.md), [storage considerations](docs/capacity.md),
[the MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
