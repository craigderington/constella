#!/usr/bin/env python3
"""Read-only Stats cutover check. Use alongside web_check.py with the same packet."""
import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

from web_check import fresh, identity, require

CARD = "c926cb9dab42602909758b12df6705c3b8f423bc3b39d5f2da366e0813af680f"
HOST = "stats.catasterism.xyz"


def validate(status, snapshots, blocks, chain, genesis, phase, after=None):
    row = status["latest"]
    require(status["healthy"] is True and status["stale"] is False and
            status["ledger_disagreement"] is False and row["ok"] is True and
            row["network"] == "mainnet" and row["chain_id"] == chain and row["peer"] is True and
            row["ledger_check"] == "ok", "wrong network, failed poll or unhealthy ledger")
    require(fresh(row["fetched_at"], 100) and fresh(row["stats_updated_at"], 120),
            "no recent scheduler poll or stale Explorer")
    require(snapshots["items"] and snapshots["items"][0] == row and
            all(s["chain_id"] == chain and s["network"] == "mainnet" for s in snapshots["items"]),
            "mixed poll identities or newer poll, retry on a stable reading")
    height = row["height"]
    require(type(height) is int and type(row["ledger_check_height"]) is int,
            "invalid height")
    if phase == "genesis":
        require(after is None and row["tip"] == genesis and row["last_block_at"] is None and
                all(row[k] == 0 for k in ("height", "ledger_check_height", "blocks", "txs",
                                          "escrow", "sci_paid", "sci_claims", "miners", "shares_per_min"))
                and blocks["total_items"] == 0 and blocks["items"] == [], "expected empty genesis")
    else:
        require(phase == "active" and height > 0 and (after is None or height > after >= 0) and
                0 < row["ledger_check_height"] <= height and row["tip"] != genesis and
                len(row["tip"]) == 64 and bytes.fromhex(row["tip"]).hex() == row["tip"] and
                int(row["tip"], 16) > 0, "missing or invalid advancement")
        require(all(0 < b["height"] <= height for b in blocks["items"]) and
                (row["blocks"] == 0 or blocks["items"]), "inconsistent block enrichment")
    return {k: row[k] for k in ("chain_id", "height", "tip", "ledger_check_height", "fetched_at")}


def check(read, chain, genesis, phase, after=None):
    status, snapshots, blocks = (json.loads(read("/api/chain/" + name, "application/json"))
                                 for name in ("status", "snapshots", "blocks"))
    result = validate(status, snapshots, blocks, chain, genesis, phase, after)
    html = read("/", "text/html").decode()
    require("mainnet" in html.lower() and ("Genesis verified" in html) == (phase == "genesis"),
            "wrong mainnet heading")
    require("https://stats.catasterism.xyz/og-stats.jpg" in html and
            hashlib.sha256(read("/og-stats.jpg", "image/jpeg")).hexdigest() == CARD, "wrong Stats card")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("genesis", "active"))
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--after", type=int)
    parser.add_argument("--public", action="store_true")
    parser.add_argument("--rehearsal", action="store_true")
    args = parser.parse_args()
    url = "https://" + HOST if args.public else "http://127.0.0.1:8089"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def read(path, mime):
        request = urllib.request.Request(url + path, headers={"Host": HOST, "User-Agent": "ConstellaReadiness/1"})
        with opener.open(request, timeout=8) as response:
            require(response.status == 200 and response.headers.get_content_type() == mime,
                    f"unexpected response from {path}")
            data = response.read(2**20 + 1)
            require(len(data) <= 2**20, f"oversized response from {path}")
            return data

    try:
        chain, genesis = identity(json.loads(args.manifest.read_text()), args.rehearsal, args.public)
        result = check(read, chain, genesis, args.phase, args.after)
    except (OSError, KeyError, IndexError, TypeError, AttributeError, ValueError) as error:
        parser.exit(1, f"STATS CHECK FAILED: {error}\n")
    print(json.dumps(dict(result, phase=args.phase, endpoint=url, qa_only=args.rehearsal)))


if __name__ == "__main__":
    main()
