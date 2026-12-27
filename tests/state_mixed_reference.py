"""Check native mixed-load roots against a separate full rebuild outside the cgroup."""
from pathlib import Path
import struct
import sys

from test_state_tree import digest, rebuild


def oracle(count, updated):
    # Use closed-form totals instead of replaying the C update order.
    accounts = {}
    for i in range(1, count + 1):
        address = i.to_bytes(32, "little")
        key = digest("CSTL-STATE1-KEY", b"\x00" + address)
        balance, nonce, shares = 3*i, i, 1
        if updated:
            hot = (25 if i <= 1000 else 0) if count == 100000 else (50 if i <= 1250 else 0)
            balance += 1 + 7*hot
            nonce += 1 + hot
            shares += 2*(1 + hot)
        accounts[key] = digest("CSTL-STATE1-ACCOUNT", address + struct.pack("<QQQ", balance, nonce, shares))
    return rebuild(accounts).hex()


def check(path, roots):
    rows = [dict(item.split("=", 1) for item in line.split())
            for line in path.read_text().splitlines() if line.startswith("phase=")]
    if [row["phase"] for row in rows] != ["load", "mixed", "crash_reopen", "full_scan"]:
        raise ValueError(f"{path}: missing, duplicate or unordered measurements")
    if [row["root"] for row in rows] != roots:
        raise ValueError(f"{path}: LMDB roots disagree with independent rebuild")
    print(f"{path.name}: full rebuild matched all four phases")


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in ("100000", "250000"):
        raise SystemExit("Supply account count and limited and reference run logs")
    count = int(sys.argv[1])
    expected = [oracle(count, False)] + [oracle(count, True)] * 3
    print("reference initial", expected[0], "final", expected[1])
    for filename in sys.argv[2:]:
        check(Path(filename), expected)
