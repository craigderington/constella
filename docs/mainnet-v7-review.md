# Reviewing the January service candidate

The ordinary protocol 7 review builds remain restricted. The service targets explicitly select a durable validator, a separate miner, a checkpoint client, the Go Explorer service and a matching wallet. All outputs are unapproved. Use disposable environments only.

On a native Linux runner with the pinned PostgreSQL image, matching Rust musl target, locked dependencies, musl compiler and Go toolchain available, run from the source root.

```sh
set -eu
unset EXPLORER_TEST_DB
case "$(uname -m)" in
  aarch64) arch=arm64 ;;
  x86_64) arch=amd64 ;;
  *) exit 1 ;;
esac
work=$(mktemp -d)
make v7-services v7-wallet-test V7_OUT="$work/bin" WALLET_TARGET="$(uname -m)-unknown-linux-musl"
bash tests/v7_services.sh "$work/bin"
python3 -IB tools/package-v7.py --arch "$arch" --binaries "$work/bin" --out "$work/review"
```

Require fresh and restart agreement on the full genesis and zero-account ledger. Verify the wallet profile, service roles, static linkage and image inventory. Keep the review digest separately. A clean-checkout check cannot prove where a supplied executable was built. Retain the exact source and native build logs with each inventory.

The isolated drill does not start mining, reach public relays, or exercise a funded transaction. See [the evidence requirements](mainnet-evidence-reuse.md).
