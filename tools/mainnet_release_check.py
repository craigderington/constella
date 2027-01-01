#!/usr/bin/env python3
"""Offline January release diagnostic. Never issues launch authorization."""
import argparse
import datetime as dt
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import struct
import sys
import tarfile

PENDING_POLICY = 'Requalify the changed or missing storage policy against the final release decision.'
PENDING_PACKET = 'Service, wallet, image and kit qualification outstanding. Supply the authenticated packet and records.'
ROOT = Path(__file__).resolve().parents[1]
TARGET = dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)
OPERATOR_START = dt.datetime(2027, 1, 1, 5, tzinfo=dt.timezone.utc)
REVIEW = Path('release/local/mainnet-cutover-20261129/release-review')
QA = Path('release/local/mainnet-prep-20261223/jan01-utc-qa/qa-only.json')
# Local provenance anchors from the December queue and QA checksum lists.
REVIEW_SUMS = '62e75ac1f9c5f97ea009c1c83f00b95fdd2587964c1875d4fd30f67f7a37b244'
QA_SUM = 'f66ff320cbe5dd695fe8f9850ea2a71e4e0f1093a5bc495d5b51814eb955fbfc'
IDENTITY = ('genesis_time', 'chain_id', 'genesis_id', 'network_frozen', 'mainnet_approved')


def parse_json(data):
    def unique(items):
        data = dict(items)
        if len(data) != len(items):
            raise ValueError('duplicate JSON keys')
        return data
    return json.loads(data, object_pairs_hook=unique)


def read(path):
    return parse_json(path.read_bytes())


def verify(path, expected):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError('checksum mismatch for ' + path.name)


def verify_unpacked(directory, manifest_digest):
    """Check the extracted kit against the pinned manifest and its exact inventory."""
    manifest = directory / 'manifest.json'
    if directory.is_symlink() or manifest.is_symlink() or not manifest.is_file():
        raise ValueError('unsafe historical kit or manifest')
    verify(manifest, manifest_digest)
    files = read(manifest)['files']
    if not isinstance(files, dict) or not files or {'manifest.json', 'SHA256SUMS'} & files.keys():
        raise ValueError('invalid historical inventory')
    found = set()
    for entry in directory.rglob('*'):
        if entry.is_symlink() or not (entry.is_dir() or entry.is_file()):
            raise ValueError('unsafe historical file')
        if entry.is_file():
            found.add(entry.relative_to(directory).as_posix())
    if found != files.keys() | {'manifest.json', 'SHA256SUMS'}:
        raise ValueError('historical inventory mismatch')
    for name, digest in files.items():
        verify(directory / name, digest)
    entries = {**files, 'manifest.json': manifest_digest}
    expected = ''.join(f'{digest}  {name}\n' for name, digest in sorted(entries.items()))
    if (directory / 'SHA256SUMS').read_bytes() != expected.encode():
        raise ValueError('historical checksum list mismatch')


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
        verify_unpacked(review / package['name'], package['manifest_sha256'])
    return {**{k: summary['network'][k] for k in IDENTITY}, 'historical_only': True,
            'verified_archives': [p['architecture'] for p in index]}


def rehearsal(root):
    verify(root / QA, QA_SUM)
    return read(root / QA)


def chain_id(version, block_k, bits, timestamp):
    # v5 tx_chain_tag, independently mirrored in explorer/internal/proto.
    packed = struct.pack('<IIIQ', version, block_k, bits, timestamp)
    return hashlib.blake2b(packed, digest_size=32).hexdigest()[:16]


def genesis_id(version, bits, timestamp, marker):
    # Parent commitments add 32 zero bytes to the genesis sentinel.
    padding = 72 if version in (6, 7) else 40
    share = struct.pack(f'<I36xQ32xHH{padding}x', version, timestamp, bits, marker)
    return hashlib.blake2b(share, digest_size=32).hexdigest()


def bootstrap_hosts(endpoints):
    """Check the node kit's hostname/IPv4 syntax offline. DNS and failover need a drill."""
    if not isinstance(endpoints, list):
        raise ValueError('expected a bootstrap list')
    hosts = set()
    for endpoint in endpoints:
        if not isinstance(endpoint, str) or not re.fullmatch(r'[A-Za-z0-9.-]+:[1-9][0-9]{0,4}', endpoint):
            raise ValueError('invalid bootstrap endpoint')
        host, port = endpoint.lower().split(':')
        host = host.removesuffix('.')
        if int(port) > 65535 or not host or len(host) > 253:
            raise ValueError('invalid bootstrap host or port')
        if re.fullmatch(r'[0-9.]+', host):
            address = ipaddress.IPv4Address(host)
            if not address.is_global or address.is_multicast:
                raise ValueError('nonpublic bootstrap address')
        elif ('.' not in host or host.endswith(('.local', '.localhost', '.invalid', '.test')) or
              any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                  for label in host.split('.'))):
            raise ValueError('invalid public bootstrap hostname')
        hosts.add(host)
    return sorted(hosts)


def profiles(root, *, current=False):
    def one(path, pattern):
        matches = re.findall(pattern, (root / path).read_text(), re.MULTILINE)
        if len(matches) != 1:
            raise ValueError('missing or ambiguous profile pin in ' + path)
        return matches[0]

    def native(path, common, names, syntax):
        version, block, bits, timestamp, marker, share = [
            int(one(common if i in (2, 5) else path, syntax % name)) for i, name in enumerate(names)]
        return {'chain_id': chain_id(version, block, bits, timestamp), 'genesis_time': timestamp,
                'genesis_id': genesis_id(version, bits, timestamp, marker), 'marker': marker,
                'protocol_version': version, 'block_k': block, 'share_k': share, 'genesis_bits': bits}

    if current:
        node = 'src/network_mainnet_v7.h'
        go = 'explorer/internal/proto/network_mainnet_v7.go'
        common = ('SHARE_VERSION', 'NETWORK_BLOCK_K', 'GENESIS_BITS', 'GENESIS_TIME', 'NETWORK_MARKER', 'SHARE_K')
        mirror = ('ShareVersion', 'BlockK', 'GenesisBits', 'GenesisTime', 'NetworkMarker', 'ShareK')
        def wallet(constant, size):
            return one('wallet/src/model.rs', r'^#\[cfg\(feature = "mainnet-v7"\)\]\s+pub const ' +
                       constant + r': &str = "([0-9a-f]{' + str(size) + r'})";')
        return {
            'node': native(node, 'src/params.h', common, r'^#define\s+%s\s+(\d+)(?:ULL)?\b') | {
                'wire_magic': one(node, r'^#define\s+NET_MAGIC\s+0x([0-9a-f]{8})u\b'),
                'chain_file': one(node, r'^#define\s+CHAIN_FILE\s+"([^"]+)"'),
            },
            'explorer': native(go, 'explorer/internal/proto/proto.go', mirror, r'^\s*%s\s*=\s*(\d+)\b') | {
                'wire_magic': one(go, r'^\s*Magic\s*=\s*0x([0-9a-f]{8})\b'),
            },
            'miner': {
                'chain_id': one('tools/mainnet-miner.py', r"^REVIEW_CHAIN = '([0-9a-f]{16})'"),
                'genesis_id': one('tools/mainnet-miner.py', r"^REVIEW_GENESIS = '([0-9a-f]{64})'"),
                'genesis_time': int(one('tools/mainnet-miner.py', r"^LAUNCH_TARGET_UTC = (\d+)\b")),
            },
            'wallet': {'chain_id': wallet('CHAIN', 16), 'genesis_id': wallet('GENESIS_ID', 64)},
        }

    return {
        'node': native('src/network_mainnet_v5.h', 'src/params.h',
                       ('SHARE_VERSION', 'NETWORK_BLOCK_K', 'GENESIS_BITS', 'GENESIS_TIME', 'NETWORK_MARKER', 'SHARE_K'),
                       r'^#define\s+%s\s+(\d+)(?:ULL)?\b') | {
            'wire_magic': one('src/network_mainnet_v5.h', r'^#define\s+NET_MAGIC\s+0x([0-9a-fA-F]{8})u\b').lower(),
            'chain_file': one('src/network_mainnet_v5.h', r'^#define\s+CHAIN_FILE\s+"([^"]+)"'),
        },
        'explorer': native('explorer/internal/proto/network_mainnet_v5.go', 'explorer/internal/proto/proto.go',
                           ('ShareVersion', 'BlockK', 'GenesisBits', 'GenesisTime', 'NetworkMarker', 'ShareK'),
                           r'^\s*%s\s*=\s*(\d+)\b') | {
            'wire_magic': one('explorer/internal/proto/network_mainnet_v5.go',
                              r'^\s*Magic\s*=\s*0x([0-9a-fA-F]{8})\b').lower(),
        },
        'wallet': {'chain_id': one('wallet/src/model.rs',
                    r'^#\[cfg\(feature = "mainnet"\)\]\s+pub const CHAIN: &str = "([0-9a-f]{16})";')},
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


def assess(candidate, roadmap, sources, blockers, *, decision_verified=False):
    requirements = roadmap['cutover_requirements']
    target = int(TARGET.timestamp())
    if (requirements.get('activation') != 'network_wide_earliest_start' or
            requirements.get('minimum_share_time') != target or
            requirements.get('minimum_live_arrival_time') != target or
            requirements.get('target_utc') != TARGET.strftime('%Y-%m-%dT%H:%M:%SZ') or
            requirements.get('first_miner') != 'TON618' or
            requirements.get('first_miner_public_relay') is not False or
            requirements.get('minimum_independent_bootstrap_paths') != 2):
        blockers.append('Cutover requirements changed. Reconcile the decision record before review.')
    v7 = candidate.get('network') == 'mainnet-v7' and candidate.get('protocol_version') == 7
    if candidate.get('protocol_version') == 5:
        blockers.append('v5 lacks the required network-wide earliest-start rule.')
    if not v7 and (candidate.get('network') != 'mainnet-v5' or candidate.get('protocol_version') != 5):
        blockers.append('Unsupported candidate. Requalify this diagnostic with any protocol change.')
    if candidate.get('qa_only', False) is not False:
        blockers.append('QA identity is ineligible.')
    if (candidate.get('chain_id') == '36f50d32d358c7c1' or
            candidate.get('genesis_id') == '4dd630a479d6cc512cd155644ac61fdc9e0c931aeb6bdaefa2e4a502efc063eb'):
        blockers.append('M6 development chain or genesis is ineligible.')
    if candidate.get('genesis_time') != int(TARGET.timestamp()):
        blockers.append('Candidate genesis misses the January UTC target.')
    if candidate.get('launch_hold') is not False or candidate.get('status') != 'approved':
        blockers.append('Candidate is held or lacks approved status.')
    if v7:
        expected = dict(c_profile=7, go_tags='protocolv7', wallet_feature='mainnet-v7', marker=9,
                        wire_magic='4d375443', chain_file='shares.mainnet-v7', block_k=6, share_k=4,
                        genesis_bits=384, share_size=156, p2p_port=7045, explorer='https://explorer.catasterism.xyz',
                        activation='network_wide_earliest_start', minimum_share_time=target,
                        minimum_live_arrival_time=target, first_miner='TON618', first_miner_public_relay=False,
                        genesis_time=target, protocol_version=7)
        for field, value in expected.items():
            if type(candidate.get(field)) is not type(value) or candidate[field] != value:
                blockers.append('January profile mismatch: ' + field)
        if not re.fullmatch(r'[a-f0-9]{64}', candidate.get('first_miner_payout') or '') or not int(candidate['first_miner_payout'], 16):
            blockers.append('TON618 commissioning and verified payout key are missing.')
    elif (candidate.get('c_profile'), candidate.get('go_tags'), candidate.get('wallet_feature'),
            candidate.get('p2p_port'), candidate.get('explorer')) != (
            4, 'protocolv5,mainnet', 'mainnet', 7045, 'https://explorer.catasterism.xyz'):
        blockers.append('Unexpected v5 build selectors, P2P port or Explorer origin.')
    try:
        if len(bootstrap_hosts(candidate.get('bootstrap'))) < 2:
            blockers.append('Fewer than two distinct bootstrap hosts. Verify independent reachability separately.')
    except ValueError as exc:
        blockers.append(f'Invalid bootstrap configuration ({exc})')
    if not re.fullmatch('[a-f0-9]{64}', candidate['genesis_id']):
        blockers.append('Malformed genesis ID.')
    if any(type(candidate.get(k)) is not int for k in ('protocol_version', 'block_k', 'genesis_bits', 'genesis_time', 'marker')):
        blockers.append('Protocol parameters must be integers.')
    else:
        if candidate['chain_id'] != chain_id(candidate['protocol_version'], candidate['block_k'],
                                              candidate['genesis_bits'], candidate['genesis_time']):
            blockers.append('Candidate chain ID disagrees with protocol parameters.')
        if candidate['genesis_id'] != genesis_id(candidate['protocol_version'], candidate['genesis_bits'],
                                                  candidate['genesis_time'], candidate['marker']):
            blockers.append('Candidate genesis ID disagrees with protocol parameters.')
    for name, pins in sources.items():
        if any(candidate.get(k) != v for k, v in pins.items()):
            blockers.append(name + ' disagrees with candidate.')
    for name, source in [('Candidate', candidate), ('Roadmap', roadmap)]:
        if source.get('network_frozen') is not True or source.get('mainnet_approved') is not True:
            blockers.append(name + ' lacks freeze or approval.')
    if roadmap.get('mainnet_policy') == 'queued_pending_storage_architecture_and_new_release_review':
        blockers.append('Storage policy keeps mainnet queued.')
    elif not (v7 and decision_verified):
        blockers.append(PENDING_POLICY)
    stages = {}
    for number in range(6, 9):
        statuses = [m['status'] for m in roadmap['milestones'] if type(m['id']) is int and m['id'] == number]
        stages[number] = statuses[0] if len(statuses) == 1 else 'missing or duplicate'
        if stages[number] != 'passed':
            blockers.append(f'M{number} {stages[number]}')
    return stages


def activation_evidence(root, sources):
    """Describe enforced time pins without invoking Docker or a miner."""
    source = (root / 'tools/mainnet-miner.py').read_text()
    targets = re.findall(r'^LAUNCH_TARGET_UTC\s*=\s*(\d+)\b', source, re.MULTILINE)
    checks = re.findall(r"network\.get\('genesis_time'\)\s*==\s*LAUNCH_TARGET_UTC\b", source)
    if len(targets) != 1 or len(checks) != 1:
        raise ValueError('requalify missing or ambiguous miner launch target')
    floors = re.findall(r'^MINING_NOT_BEFORE_UTC\s*=\s*(\d+)\s*(?:#.*)?$', source, re.MULTILINE)
    if floors != [str(int(OPERATOR_START.timestamp()))]:
        raise ValueError('missing, ambiguous or incorrect miner operating window')
    times = {'protocol_target': int(TARGET.timestamp()), 'miner_target': int(targets[0])}
    for name in ('node', 'explorer', 'miner'):
        if name not in sources:
            continue
        times[name + '_profile'] = sources[name]['genesis_time']
    return {
        'mining_not_before_utc': OPERATOR_START.isoformat(),
        'times_utc': {k: dt.datetime.fromtimestamp(v, dt.timezone.utc).isoformat() for k, v in times.items()},
        'miner_time_checks_compatible': times['miner_target'] == times.get('miner_profile', times['miner_target']),
        'matches_target': len(set(times.values())) == 1,
    }


def report(root=ROOT, *, current=True, packet_dir=None, records=None, allowed_signers=None):
    blockers = []
    result = {'target_utc': TARGET.strftime('%Y-%m-%dT%H:%M:%SZ'), 'blockers': blockers}
    for key, check in [('review', retained_review), ('qa', rehearsal), ('profiles', lambda r: profiles(r, current=current))]:
        try:
            result[key] = check(root)
        except (OSError, ValueError, KeyError, TypeError, struct.error) as exc:
            blockers.append(f'{key} evidence unavailable or invalid ({exc})')
    if 'profiles' in result:
        try:
            result['activation'] = activation_evidence(root, result['profiles'])
            if result['activation']['times_utc']['miner_target'] != TARGET.isoformat():
                blockers.append('Miner launch target disagrees with January UTC.')
            if not result['activation']['miner_time_checks_compatible']:
                blockers.append('Miner release requires two different genesis times.')
        except (OSError, ValueError, KeyError, OverflowError, TypeError) as exc:
            blockers.append(f'Miner launch target unavailable or invalid ({exc})')
    try:
        path = 'release/mainnet-v7.json' if current else 'release/mainnet-candidate.json'
        result['manifest'] = path
        candidate = read(root / path)
        if current and candidate.get('network') != 'mainnet-v7':
            blockers.append('January review requires mainnet-v7.')
        roadmap = read(root / 'release/storage-roadmap.json')
        result['requirements'] = roadmap['cutover_requirements']
        result['candidate'] = {k: candidate[k] for k in (*IDENTITY, 'status', 'bootstrap')}
        verified = False
        if packet_dir is not None or records is not None or allowed_signers is not None:
            if __package__:
                from . import mainnet_packet as packet
            else:
                # Python -I excludes the directory of the script from sys.path.
                sys.path.insert(0, str(ROOT / 'tools'))
                import mainnet_packet as packet
            try:
                if not current or packet_dir is None:
                    raise ValueError('expected a v7 packet directory')
                result['packet'] = packet.inspect(packet_dir, candidate, root)
                if records is not None:
                    result['records'] = packet.record_status(records, candidate, result['packet']['packet_sha256'],
                                                             dt.datetime.now(dt.timezone.utc))
                if allowed_signers is not None:
                    if records is None:
                        raise ValueError('provide the records alongside the independent public signer list')
                    if allowed_signers.resolve().is_relative_to(packet_dir.resolve()):
                        raise ValueError('signer trust cannot come from the packet')
                    packet.verify_decision(root, candidate, roadmap, result['packet'], records,
                                           allowed_signers, dt.datetime.now(dt.timezone.utc))
                    verified = True
            except (ValueError, OSError, AttributeError, KeyError, TypeError, OverflowError,
                    IndexError, EOFError, tarfile.TarError) as exc:
                blockers.append(f'Packet or decision verification failed ({exc})')
            result['decision_consistent'] = verified
        result['milestones'] = assess(candidate, roadmap, result.get('profiles', {}), blockers,
                                      decision_verified=verified)
        if current:
            # Source agreement is only one part of qualification. Never infer
            # service eligibility or a release pin from a set of manifest flags.
            miner = (root / 'tools/mainnet-miner.py').read_text()
            pins = re.findall(r'^QUALIFIED_MANIFEST_SHA256\s*=\s*(.*)$', miner, re.MULTILINE)
            digest = hashlib.sha256((root / path).read_bytes()).hexdigest()
            if pins not in ([repr(digest)], ['"' + digest + '"']):
                blockers.append('Miner has no independently qualified release manifest pin.')
            if not verified:
                blockers.append(PENDING_PACKET)
        for key, description in (('qa', 'QA-only'), ('review', 'historical review')):
            if any(candidate[field] == result.get(key, {}).get(field) for field in ('chain_id', 'genesis_id')):
                blockers.append(f'Candidate still uses the {description} identity.')
    except (OSError, ValueError, KeyError, TypeError, AttributeError, struct.error) as exc:
        blockers.append(f'Candidate or roadmap unavailable or invalid ({exc})')
    result['status'] = 'NO_GO' if blockers else 'REQUIRES_OPERATOR_REVIEW'
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--historical-v5', action='store_true', help='inspect the retained November profile')
    parser.add_argument('--packet-dir', type=Path, help='inspect the unpacked kit without running its contents')
    parser.add_argument('--records', type=Path, help='private directory with decision and all six original reports and indexes')
    parser.add_argument('--allowed-signers', type=Path, help='independent OpenSSH public signer list for Craig')
    args = parser.parse_args()
    result = report(current=not args.historical_v5, packet_dir=args.packet_dir,
                    records=args.records, allowed_signers=args.allowed_signers)
    print(json.dumps(result, indent=2))
    raise SystemExit(1 if result['blockers'] else 0)
