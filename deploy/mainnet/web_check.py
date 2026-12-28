#!/usr/bin/env python3
"""Read-only checks of the January Explorer and Observatory. Never authorizes release."""

import argparse
import hashlib
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ORIGIN = "https://explorer.catasterism.xyz"
TARGET = 1798761600
CARDS = {
    "/og-explorer.jpg": "ae76f9d6bd7392623a310150e376a1310c1df25637536fad3b0b35962db0fe76",
    "/og-observatory.jpg": "52ddab551ee0fdbf862592b5bf1e9928bcbf2d23484356a035fc324cfc3f2fd0",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def decode(data):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items), "duplicate JSON fields")
        return obj
    return json.loads(data, object_pairs_hook=unique)


def identity(packet, rehearsal, public):
    require(type(packet["genesis_time"]) is int and packet["genesis_time"] == TARGET,
            "not January 1, 2027 at midnight UTC")
    if rehearsal:
        require(not public and packet["qa_only"] is True, "rehearsal requires loopback and a QA-only identity")
    else:
        require(packet.get("qa_only", False) is False and
                packet["network"] == "mainnet-v7" and packet["explorer"] == ORIGIN,
                "wrong mainnet profile or Explorer")
    for field in ("network_frozen", "mainnet_approved"):
        require(packet[field] is (not rehearsal), f"unexpected {field} for selected mode")
    chain, genesis = packet["chain_id"], packet["genesis_id"]
    require(re.fullmatch("[0-9a-f]{16}", chain) and int(chain, 16) and
            re.fullmatch("[0-9a-f]{64}", genesis) and int(genesis, 16),
            "malformed chain or genesis ID")
    if not rehearsal:
        pins = dict(protocol_version=7, marker=9, share_size=156, block_k=6, share_k=4,
                    genesis_bits=384, p2p_port=7045, minimum_share_time=TARGET,
                    minimum_live_arrival_time=TARGET)
        require(chain == "9f2becd0017a600e" and
                genesis == "49779ddff252a324863f0e86833ce54338eff8dfb8c727d75db5e914df9a8787" and
                packet.get("activation") == "network_wide_earliest_start" and
                packet.get("wire_magic") == "4d375443" and
                all(type(packet.get(k)) is int and packet[k] == v for k, v in pins.items()),
                "wrong January review identity or activation")
        require(packet.get("launch_hold") is False and packet.get("status") == "approved",
                "held network")
    return chain, genesis


def fresh(timestamp, seconds):
    age = datetime.now(timezone.utc) - datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return -5 <= age.total_seconds() < seconds


def ledger(stats, blocks, chain, genesis, phase, after):
    m = stats["meta"]
    require(all(re.fullmatch(r"0|[1-9][0-9]*", m[k]) for k in
                ("height", "known", "blocks", "txs", "escrow", "sci_paid", "sci_claims",
                 "check_height", "check_count", "check_total")) and
            type(stats["miners"]) is int and type(stats["shares_per_min"]) in (int, float)
            and 0 <= stats["shares_per_min"] < float("inf"), "invalid Explorer counters")
    h = int(m["height"])
    require(m["network"] == "mainnet" and m["chain_id"] == chain and m["peer"] == "true",
            "wrong Explorer network or disconnected peer")
    require(m["check"] == "ok" and fresh(m["check_at"], 120) and fresh(m["updated_at"], 300),
            "incomplete or stale ledger verification")
    if phase == "genesis":
        require(after is None and m["tip"] == genesis and stats["miners"] == 0 and stats["shares_per_min"] == 0
                and all(m[k] == "0" for k in ("height", "known", "blocks", "txs", "escrow", "sci_paid",
                                             "sci_claims", "check_height", "check_count", "check_total")),
                "expected empty genesis and a fresh successful 0/0 probe")
    else:
        require(phase == "active" and after is not None and h > after >= 0 and
                re.fullmatch("[0-9a-f]{64}", m["tip"]) and int(m["tip"], 16) and m["tip"] != genesis and
                int(m["known"]) >= h and 0 <= int(m["blocks"]) <= h and stats["miners"] > 0 and
                re.fullmatch("[1-9][0-9]*", m["check_count"]) and m["check_count"] == m["check_total"]
                and m["check_height"] == str(h),
                "expected advancing non-genesis tip and full ledger verification")
    require(isinstance(blocks, list) and len(blocks) == min(int(m["blocks"]), 50),
            "inconsistent recent blocks, retry if the tip moved")
    previous = h + 1
    for block in blocks:
        require(block["main"] is True and block["block"] is True and
                type(block["height"]) is int and 0 < block["height"] < previous and
                re.fullmatch("[0-9a-f]{64}", block["id"]) and int(block["id"], 16) and
                (block["height"] != h or block["id"] == m["tip"]),
                "noncanonical recent blocks")
        previous = block["height"]
    return m


def projection(state, chain, genesis, meta, peers):
    height = int(meta["height"])
    require(state["ready"] is True and state["connected"] is True and state["mode"] == "live"
            and fresh(state["indexer_at"], 30), "Observatory unavailable or stale")
    require(state["network"] == "mainnet" and state["chain"] == chain and state["genesis"] == genesis
            and state["tip"] == meta["tip"] and type(state["height"]) is int and state["height"] == height,
            "Observatory network or tip mismatch, retry if the tip moved")
    proofs = state["proofs"]
    require(isinstance(proofs, list) and len(proofs) == min(height, 128), "wrong proof count")
    tip = meta["tip"]
    for i, proof in enumerate(proofs):
        require(type(proof["height"]) is int and proof["height"] == height - i and
                proof["id"] == tip and re.fullmatch("[0-9a-f]{64}", proof["prev"]) and
                int(proof["prev"], 16) and (proof["prev"] == genesis) == (proof["height"] == 1),
                "broken proof window")
        tip = proof["prev"]
    require(height > len(proofs) or tip == genesis, "wrong first proof parent")
    t = state["telemetry"]
    require(t["enabled"] is peers, "unexpected telemetry mode")
    if not peers:
        require(not (t["nodes"] or t["links"] or t["traces"]), "unexpected public telemetry")
        return
    observers = [n for n in t["nodes"] if n["observer"] and n["active"]]
    require(len(observers) == 1 and observers[0]["mining"] is False and observers[0]["height"] == height
            and observers[0]["tip"] == meta["tip"] and fresh(t["receiver_at"], 30),
            "expected one validation-only observer at the same tip")
    require(t["loss"] is False and t["truncated"] is False and t["rejected"] == "0", "degraded telemetry")
    if height:
        require(any(link["active"] and link["observer"] == observers[0]["id"] for link in t["links"]),
                "no authenticated observer link")


def check(get, chain, genesis, phase, after=None, peers=False):
    def read(path, mime, verify_headers=False):
        with get(path) as r:
            require(r.status == 200 and r.headers.get_content_type() == mime, f"bad response on {path}")
            if verify_headers:
                require(r.headers.get_all("X-Constella-Chain-ID") == [chain] and
                        r.headers.get_all("X-Constella-Genesis") == [genesis], f"wrong identity on {path}")
            data = r.read(2**20 + 1)
            require(len(data) <= 2**20, f"oversized response on {path}")
            return data

    require(read("/healthz", "text/plain").strip() == b"ok", "unhealthy Explorer")
    for page, card in (("/", "/og-explorer.jpg"), ("/observatory", "/og-observatory.jpg")):
        html = read(page, "text/html").decode()
        require('<span class="net-name">Mainnet</span>' in html and f'chain <code>{chain}</code>' in html
                and 'class="launch"' not in html and (page == "/" or 'id="obs-canvas"' in html),
                f"missing mainnet UI on {page}")
        require(f'property="og:image" content="{ORIGIN}{card}"' in html and
                f'name="twitter:image" content="{ORIGIN}{card}"' in html and
                hashlib.sha256(read(card, "image/jpeg")).hexdigest() == CARDS[card], f"wrong card on {page}")
    stats = decode(read("/api/stats", "application/json", True))
    blocks = decode(read("/api/blocks", "application/json", True))
    meta = ledger(stats, blocks, chain, genesis, phase, after)
    state = decode(read("/api/observatory/snapshot", "application/json"))
    projection(state, chain, genesis, meta, peers)
    start = time.monotonic()
    with get("/api/observatory/events") as stream:
        require(stream.status == 200 and stream.headers.get_content_type() == "text/event-stream"
                and stream.readline(128).strip() == b": connected", "missing SSE connection")
        for _ in range(10):
            line = stream.readline(2**20)
            if line.startswith(b"data: "):
                event = decode(line[6:])
                require(event["kind"] == "reset" and time.monotonic() - start < 5, "invalid or buffered SSE")
                projection(event["state"], chain, genesis, meta, peers)
                result = {k: meta[k] for k in ("chain_id", "height", "tip", "check_at", "check_height",
                                               "check_count", "check_total", "blocks", "txs", "escrow",
                                               "sci_paid", "sci_claims")}
                result["recent_blocks"] = [[b["height"], b["id"]] for b in blocks]
                return result
        raise ValueError("missing SSE reset")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("genesis", "active"))
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--rehearsal", action="store_true")
    parser.add_argument("--public", action="store_true")
    parser.add_argument("--port", type=int, default=3073)
    parser.add_argument("--peers", action="store_true")
    parser.add_argument("--after", type=int)
    args = parser.parse_args()
    if not (1 <= args.port <= 65535) or (not args.rehearsal and args.port != 3073):
        parser.error("custom loopback ports are for rehearsals only")
    url = ORIGIN if args.public else f"http://127.0.0.1:{args.port}"
    # Never send a loopback request through a configured proxy or follow a redirect.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        packet = decode(args.manifest.read_text())
        chain, genesis = identity(packet, args.rehearsal, args.public)
        result = check(lambda path: opener.open(url + path, timeout=8), chain, genesis,
                       args.phase, args.after, args.peers)
    except (OSError, AttributeError, KeyError, ValueError, TypeError) as error:
        parser.exit(1, f"WEB CHECK FAILED: {error}\n")
    print(json.dumps(dict(result, genesis_id=genesis, qa_only=args.rehearsal, phase=args.phase,
                          peers=args.peers, endpoint=url)))


if __name__ == "__main__":
    main()
