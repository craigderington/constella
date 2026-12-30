# Stats acceptance

The Stats runtime is packaged separately. Pin the reviewed application, scheduler, proxy configuration and dependencies in the same release packet. Render the Stats overlay after the v7 and Observatory overlays. Keep both databases private. Verify the chain and full genesis on each poll, including block enrichment.

With an approved manifest and private output directory, run the following checks from the source root.

```sh
python3 -B deploy/mainnet/stats_check.py genesis --manifest "$MANIFEST"
python3 -B deploy/mainnet/web_check.py active --manifest "$MANIFEST" --after 0 > "$checks/local.json"
python3 -B deploy/mainnet/stats_check.py active --manifest "$MANIFEST" --after 0 --web-result "$checks/local.json"
```

Run the genesis check before releasing the first miner. Run the active pair after the first proof. Repeat through the public routes with `--public` and a separate result file. Require a fresh scheduler sample, complete ledger coverage, matching height and tip, and consistent blocks. If the scheduler disagrees, stop publication and preserve the last valid sample and both databases.
