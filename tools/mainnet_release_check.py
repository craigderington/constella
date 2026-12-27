#!/usr/bin/env python3
"""Offline January release diagnostic. Never issues launch authorization."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
TARGET = dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)
REVIEW = Path('release/local/mainnet-cutover-20261129/release-review')
QA = Path('release/local/mainnet-prep-20261223/jan01-utc-qa/qa-only.json')
# Local provenance anchors from the December queue and QA checksum lists.
REVIEW_SUMS = '62e75ac1f9c5f97ea009c1c83f00b95fdd2587964c1875d4fd30f67f7a37b244'
QA_SUM = 'f66ff320cbe5dd695fe8f9850ea2a71e4e0f1093a5bc495d5b51814eb955fbfc'
IDENTITY = ('genesis_time', 'chain_id', 'genesis_id', 'network_frozen', 'mainnet_approved')


def read(path):
    def unique(items):
        data = dict(items)
        if len(data) != len(items):
            raise ValueError('duplicate JSON keys')
        return data
    return json.loads(path.read_text(), object_pairs_hook=unique)


def verify(path, expected):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError('checksum mismatch for ' + path.name)


def retained_review(root):
    review = root / REVIEW
    sums = review / 'REVIEW-SHA256SUMS'
    verify(sums, REVIEW_SUMS)
    for line in sums.read_text().splitlines():
        digest, name = line.split()
        verify(review / name, digest)
    summary = read(review / 'summary.json')
    index = read(review / 'index.json')
    if index != summary['packages'] or sorted(p['architecture'] for p in index) != ['amd64', 'arm64']:
        raise ValueError('unexpected historical package index')
    for package in index:
        verify(review / (package['name'] + '.tar.gz'), package['archive_sha256'])
        verify(review / package['name'] / 'manifest.json', package['manifest_sha256'])
    return {**{k: summary['network'][k] for k in IDENTITY}, 'historical_only': True,
            'verified_archives': [p['architecture'] for p in index]}


def rehearsal(root):
    verify(root / QA, QA_SUM)
    return read(root / QA)


def chain_id(version, block_k, bits, timestamp):
    # v5 tx_chain_tag, independently mirrored in explorer/internal/proto.
    packed = struct.pack('<IIIQ', version, block_k, bits, timestamp)
    return hashlib.blake2b(packed, digest_size=32).hexdigest()[:16]


def profiles(root):
    def one(path, pattern):
        matches = re.findall(pattern, (root / path).read_text(), re.MULTILINE)
        if len(matches) != 1:
            raise ValueError('missing or ambiguous profile pin in ' + path)
        return matches[0]

    def native(path, common, names, syntax):
        version, block, bits, timestamp = [
            int(one(common if i == 2 else path, syntax % name)) for i, name in enumerate(names)]
        return {'chain_id': chain_id(version, block, bits, timestamp), 'genesis_time': timestamp}

    return {
        'node': native('src/network_mainnet_v5.h', 'src/params.h',
                       ('SHARE_VERSION', 'NETWORK_BLOCK_K', 'GENESIS_BITS', 'GENESIS_TIME'),
                       r'^#define\s+%s\s+(\d+)(?:ULL)?\b'),
        'explorer': native('explorer/internal/proto/network_mainnet_v5.go', 'explorer/internal/proto/proto.go',
                           ('ShareVersion', 'BlockK', 'GenesisBits', 'GenesisTime'), r'^\s*%s\s*=\s*(\d+)\b'),
        'wallet': {'chain_id': one('wallet/src/model.rs',
                    r'^#\[cfg\(feature = "mainnet"\)\]\s+pub const CHAIN: &str = "([0-9a-f]{16})";')},
        'miner': {
            'chain_id': one('tools/mainnet-miner.py', r"network\['chain_id'\] == '([0-9a-f]{16})'"),
            'genesis_id': one('tools/mainnet-miner.py', r"network\['genesis_id'\] == '([0-9a-f]{64})'"),
            'genesis_time': int(one('tools/mainnet-miner.py', r"network\['genesis_time'\] == (\d+)\b")),
        },
        'node_kit': {'chain_id': one('tools/node-kit.py',
                     r"\['chain_id'\] in \('743c9132822e62ea', '([0-9a-f]{16})'\)")},
        'smoke': {
            'chain_id': one('tools/smoke-mainnet-candidate.py', r"^CHAIN = '([0-9a-f]{16})'"),
            'genesis_id': one('tools/smoke-mainnet-candidate.py', r"^GENESIS = '([0-9a-f]{64})'"),
        },
        'wallet_qualification': {'chain_id': one('tools/qualify-mainnet-wallet.py',
                                 r"profile\['chain_id'\] != '([0-9a-f]{16})'")},
        **{name + '_image': {'chain_id': one('tools/mainnet-candidate/Dockerfile.' + name,
                                             r'network=mainnet chain=([0-9a-f]{16})\b')}
           for name in ('node', 'explorer')},
    }


def assess(candidate, roadmap, sources, blockers):
    if candidate.get('network') != 'mainnet-v5' or candidate.get('protocol_version') != 5:
        blockers.append('Unsupported candidate. Requalify this v5 diagnostic with any protocol change.')
    if candidate.get('qa_only', False) is not False:
        blockers.append('QA identity is ineligible.')
    if candidate.get('genesis_time') != int(TARGET.timestamp()):
        blockers.append('Candidate genesis misses the January UTC target.')
    if candidate.get('launch_hold') or candidate.get('status') != 'approved':
        blockers.append('Candidate is held or lacks approved status.')
    if not re.fullmatch('[a-f0-9]{64}', candidate['genesis_id']):
        blockers.append('Malformed genesis ID.')
    if candidate['chain_id'] != chain_id(candidate['protocol_version'], candidate['block_k'],
                                          candidate['genesis_bits'], candidate['genesis_time']):
        blockers.append('Candidate chain ID disagrees with v5 parameters.')
    for name, pins in sources.items():
        if any(candidate.get(k) != v for k, v in pins.items()):
            blockers.append(name + ' disagrees with candidate.')
    for name, source in [('Candidate', candidate), ('Roadmap', roadmap)]:
        if source.get('network_frozen') is not True or source.get('mainnet_approved') is not True:
            blockers.append(name + ' lacks freeze or approval.')
    if roadmap.get('mainnet_policy', '').startswith('queued'):
        blockers.append('Storage policy keeps mainnet queued.')
    stages = {}
    for number in range(6, 9):
        statuses = [m['status'] for m in roadmap['milestones'] if type(m['id']) is int and m['id'] == number]
        stages[number] = statuses[0] if len(statuses) == 1 else 'missing or duplicate'
        if stages[number] != 'passed':
            blockers.append(f'M{number} {stages[number]}')
    return stages


def report(root=ROOT):
    blockers = []
    result = {'target_utc': TARGET.strftime('%Y-%m-%dT%H:%M:%SZ'), 'blockers': blockers}
    for key, check in [('review', retained_review), ('qa', rehearsal), ('profiles', profiles)]:
        try:
            result[key] = check(root)
        except (OSError, ValueError, KeyError, TypeError, struct.error) as exc:
            blockers.append(f'{key} evidence unavailable or invalid ({exc})')
    try:
        candidate = read(root / 'release/mainnet-candidate.json')
        roadmap = read(root / 'release/storage-roadmap.json')
        result['candidate'] = {k: candidate[k] for k in (*IDENTITY, 'status')}
        result['milestones'] = assess(candidate, roadmap, result.get('profiles', {}), blockers)
        for key, description in (('qa', 'QA-only'), ('review', 'historical review')):
            if candidate['chain_id'] == result.get(key, {}).get('chain_id'):
                blockers.append(f'Candidate still uses the {description} identity.')
    except (OSError, ValueError, KeyError, TypeError, AttributeError, struct.error) as exc:
        blockers.append(f'Candidate or roadmap unavailable or invalid ({exc})')
    result['status'] = 'NO_GO' if blockers else 'REQUIRES_OPERATOR_REVIEW'
    return result


if __name__ == '__main__':
    result = report()
    print(json.dumps(result, indent=2))
    raise SystemExit(1 if result['blockers'] else 0)
