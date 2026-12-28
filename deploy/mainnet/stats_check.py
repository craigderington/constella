#!/usr/bin/env python3
"""Read-only Stats cutover check. Use alongside web_check.py with the same packet."""
import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

# Load the companion checker from this bundle even in isolated Python mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from web_check import ORIGIN, decode, fresh, identity, require
finally:
    sys.path.pop(0)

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
    require(all(type(row[k]) is int and row[k] >= 0 for k in
                ("height", "ledger_check_height", "blocks", "txs", "miners", "escrow", "sci_paid", "sci_claims"))
            and type(row["shares_per_min"]) in (int, float) and 0 <= row["shares_per_min"] < float("inf"),
            "invalid Stats counters")
    require(type(blocks["total_items"]) is int and isinstance(blocks["items"], list) and
            type(blocks["page"]) is int and blocks["page"] == 1 and
            type(blocks["page_size"]) is int and blocks["page_size"] == 25 and
            len(blocks["items"]) == min(25, row["blocks"]), "incomplete Stats block page")
    if phase == "genesis":
        require(after is None and row["tip"] == genesis and row["last_block_at"] is None and
                all(row[k] == 0 for k in ("height", "ledger_check_height", "blocks", "txs",
                                          "escrow", "sci_paid", "sci_claims", "miners", "shares_per_min"))
                and blocks["total_items"] == 0 and blocks["items"] == [], "expected empty genesis")
    else:
        require(phase == "active" and after is not None and height > after >= 0 and
                row["ledger_check_height"] == height and row["tip"] != genesis and
                row["miners"] > 0 and re.fullmatch("[0-9a-f]{64}", row["tip"]) and
                int(row["tip"], 16) > 0, "missing or invalid advancement")
        require(0 <= row["blocks"] <= height and blocks["total_items"] == row["blocks"] and
                bool(blocks["items"]) == bool(row["blocks"]), "inconsistent block enrichment")
        previous = height + 1
        for b in blocks["items"]:
            require(b["chain_id"] == chain and b["main_chain"] is True and
                    type(b["height"]) is int and 0 < b["height"] < previous and
                    re.fullmatch("[0-9a-f]{64}", b["block_id"]) and
                    int(b["block_id"], 16) and (b["height"] != height or b["block_id"] == row["tip"]),
                    "wrong chain, order or tip in Stats blocks")
            previous = b["height"]
    result = {k: row[k] for k in ("chain_id", "height", "tip", "ledger_check_height", "fetched_at",
                                  "blocks", "txs", "escrow", "sci_paid", "sci_claims")}
    result["recent_blocks"] = [[b["height"], b["block_id"]] for b in blocks["items"]]
    return result


def compare_web(result, web, genesis, public, rehearsal):
    require(web["phase"] == "active" and web["qa_only"] is rehearsal and web["genesis_id"] == genesis
            and web["endpoint"] == (ORIGIN if public else "http://127.0.0.1:3073")
            and web["chain_id"] == result["chain_id"] and web["tip"] == result["tip"]
            and fresh(web["check_at"], 120) and web["check_height"] == web["height"]
            and web["check_count"] == web["check_total"] and re.fullmatch("[1-9][0-9]*", web["check_count"])
            and web["recent_blocks"][:25] == result["recent_blocks"]
            and all(web[k] == str(result[k]) for k in ("height", "blocks", "txs", "escrow", "sci_paid", "sci_claims")),
            "Stats and Explorer need the same fresh, fully checked checkpoint and totals")


def check(read, chain, genesis, phase, after=None):
    status, snapshots, blocks = (decode(read("/api/chain/" + name, "application/json"))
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
    parser.add_argument("--web-result", type=Path, help="fresh web_check.py JSON for the same active checkpoint")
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
        chain, genesis = identity(decode(args.manifest.read_text()), args.rehearsal, args.public)
        require((args.phase == "active") == bool(args.web_result), "use --web-result for active checks only")
        result = check(read, chain, genesis, args.phase, args.after)
        if args.web_result:
            compare_web(result, decode(args.web_result.read_text()), genesis, args.public, args.rehearsal)
    except (OSError, KeyError, IndexError, TypeError, AttributeError, ValueError) as error:
        parser.exit(1, f"STATS CHECK FAILED: {error}\n")
    print(json.dumps(dict(result, phase=args.phase, endpoint=url, qa_only=args.rehearsal)))


if __name__ == "__main__":
    main()
