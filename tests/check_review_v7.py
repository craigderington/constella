"""Compare C review builds against pinned public vectors and independent encoding."""
import hashlib
import json
from pathlib import Path
import struct
import sys

if not __debug__:
    sys.exit('Use Python without optimization')
fixture = json.loads(Path('tests/fixtures/network-v7.json').read_text())
for index, name, marker, start in [(7, 'mainnet', 9, 1798761600), (8, 'fixture', 10, 1767225600)]:
    info = json.loads((Path(sys.argv[1]) / f'info{index}.json').read_text())
    assert info == fixture[f'network_{name}_v7.h']
    genesis = struct.pack('<I36xQ32xHH72x', 7, start, 384, marker)
    assert len(genesis) == 156 and genesis.hex() == info['genesis']
    assert hashlib.blake2b(genesis, digest_size=32).hexdigest() == info['genesis_id']
    tag = struct.pack('<IIIQ', 7, 6, 384, start)
    assert hashlib.blake2b(tag, digest_size=32).hexdigest()[:16] == info['chain_id']
    print(name, info['chain_id'], info['genesis_id'])
