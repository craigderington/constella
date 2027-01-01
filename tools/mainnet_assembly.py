#!/usr/bin/env python3
"""Offline assembly of already qualified v7 components. Never builds, signs or deploys."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tarfile
import tempfile

if __package__:
    from . import mainnet_packet as packet, mainnet_release_check as check
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import mainnet_packet as packet
    import mainnet_release_check as check

require = packet.require
LATE = {'release/mainnet-v7.json', 'release/storage-roadmap.json', 'tools/mainnet-miner.py'}
BUILD_INPUTS = set(packet.SOURCE_CHECKS) | {
    'src/node.c', 'src/ledger.c', 'src/state_lmdb.c', 'src/net.c',
    'wallet/Cargo.toml', 'wallet/Cargo.lock', 'wallet/build.rs', 'wallet/backend.c',
    'wallet/src/main.rs', 'explorer/go.mod', 'explorer/go.sum', 'explorer/vendor/modules.txt',
    'explorer/cmd/explorer/service_v7.go', 'tools/mainnet-candidate/Dockerfile.v7',
    'tools/mainnet_assembly.py', 'tools/mainnet_images.py', 'tools/mainnet_packet.py', 'tools/mainnet_release_check.py',
    'tools/mainnet_evidence.py', 'deploy/monitoring/checkpoint_client.c',
    'deploy/mainnet/compose.miner-v7.yml', 'deploy/mainnet/compose.relay.yml',
    'deploy/mainnet/compose.observatory.yml', 'deploy/public-testnet/temperature.sh',
    'deploy/public-testnet/Dockerfile.temperature',
}
SOURCE_TREES = ('src', 'explorer/cmd', 'explorer/internal', 'explorer/vendor', 'wallet/src', 'deploy/mainnet')
SITE_ASSETS = {'index.html', 'robots.txt', 'sitemap.xml', 'favicon.svg', 'og-catasterism.jpg'}
REQUIRED = {
    'commit', 'source.tar.gz', 'companion/apache/httpd.conf', 'companion/apache/rules.conf',
    'companion/apache/robots.txt', 'monitor/capacity.py', 'monitor/constella-recovery-storage.service',
    'monitor/constella-recovery-storage.timer', 'monitor/SHA256SUMS', 'site/SHA256SUMS',
    'site/HOLD-SHA256SUMS', 'amd64-review/candidate.json', 'arm64-review/candidate.json',
} | {f'site/{phase}/{name}' for phase in ('maintenance', 'held-recovery', 'after-verification')
     for name in SITE_ASSETS}
FOLDERS = {'runtime', 'site', 'companion', 'monitor', 'amd64-review', 'arm64-review'}
GENERATED = {'build-source.tar.gz', 'provenance.json'}
PRIVATE = {'.git', '.ssh', '.aws', 'records', 'keys', 'agents.md', 'claude.md', 'decision.json',
           'decision.json.sig', 'allowed_signers', 'id_rsa', 'id_ed25519', 'id_dsa', 'id_ecdsa',
           'credentials.json', 'credentials', '.netrc', '.npmrc', 'secrets'}


def safe_name(path):
    require(path.parts and not path.is_absolute() and '..' not in path.parts and
            not re.search(r'[\\:\x00-\x1f\x7f]', path.as_posix()), 'unsafe or private input path')
    for part in path.parts:
        name = part.lower()
        require(name not in PRIVATE and not name.startswith('id_ed25519_') and not name.endswith(
                ('.report', '.key', '.env', '.pem', '.p12', '.pfx', '.sql.gz', '.dump', '.ppk')) and
                ('.env.' not in name or name.endswith('.env.example')), 'unsafe or private input path')


def stage_name(rel):
    safe_name(rel)
    require(rel.as_posix() in {'commit', 'source.tar.gz', 'README.md'} or rel.parts[0] in FOLDERS,
            'unexpected stage member: ' + rel.as_posix())


def source_index(path):
    # Never unpack or run the contents of either snapshot.
    result, seen = {}, set()
    with tarfile.open(path, 'r:gz') as tar:
        for member in tar:
            name = Path(member.name)
            safe_name(name)
            require(name not in seen and not member.mode & 0o6000, 'duplicate or privileged source')
            seen.add(name)
            if member.isdir():
                continue
            require(member.isfile(), 'linked or special source')
            result[name.as_posix()] = (hashlib.file_digest(tar.extractfile(member), 'sha256').hexdigest(),
                                       member.mode & 0o111)
    require(BUILD_INPUTS <= result.keys(), 'incomplete build sources')
    return result


def compare_sources(build, final, root):
    a = source_index(build)
    b = source_index(final)
    changed = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
    require(changed <= LATE, 'rebuild required, source differences: ' + ', '.join(sorted(changed - LATE)))
    require(all(a[k][1] == b[k][1] for k in changed), 'unexpected executable mode change')
    if 'tools/mainnet-miner.py' in changed:
        def without_pin(path):
            with tarfile.open(path, 'r:gz') as tar:
                member, = [m for m in tar if Path(m.name).as_posix() == 'tools/mainnet-miner.py']
                code = tar.extractfile(member).read()
            normalized, count = re.subn(rb'^QUALIFIED_MANIFEST_SHA256 = (?:None|[\'"][a-f0-9]{64}[\'"])$',
                                        b'QUALIFIED_MANIFEST_SHA256 = None', code, flags=re.MULTILINE)
            require(count == 1, 'missing or ambiguous independent pin')
            return normalized
        require(without_pin(build) == without_pin(final), 'miner guard changed beyond the independent pin')
    # Compare both snapshots with trusted checkout inputs. Two identically
    # truncated archives, or two with the same substituted file, are insufficient.
    expected = set(BUILD_INPUTS)
    for tree in SOURCE_TREES:
        expected.update(p.relative_to(root).as_posix() for p in (root / tree).rglob('*')
                        if p.is_file() and '__pycache__' not in p.parts and p.suffix not in {'.pyc', '.o'})
    prefixes = tuple(tree + '/' for tree in SOURCE_TREES)
    expected.update(k for k in b if k.startswith(prefixes))
    for name in sorted(expected):
        path = root / name
        require(name in b and path.is_file() and path.resolve() == path.absolute() and
                b[name][0] == packet.digest(path), 'final source differs from checkout: ' + name)
    return sorted(changed)


def collect(stage):
    require(stage.is_dir() and not stage.is_symlink(), 'expected a private input directory')
    paths = {}
    for source in stage.rglob('*'):
        rel = source.relative_to(stage)
        require(not source.is_symlink() and (source.is_file() or source.is_dir()), 'unsafe stage member')
        if source.is_dir():
            safe_name(rel)
            continue
        name = rel.as_posix()
        stage_name(rel)
        require(source.stat().st_nlink == 1, 'hard-linked stage member')
        paths[name] = source
    require(REQUIRED <= paths.keys(), 'missing required components')
    return paths


def verify_components(directory, files):
    """Bind both website inventories and the monitor to the sealed outer hashes."""
    for folder, lists in [('site', ('SHA256SUMS', 'HOLD-SHA256SUMS')), ('monitor', ('SHA256SUMS',))]:
        expected = {name for name in files if name.startswith(folder + '/')}
        expected -= {folder + '/' + name for name in lists}
        seen = set()
        for filename in lists:
            for line in (directory / folder / filename).read_text().splitlines():
                pin, sep, rel = line.partition('  ')
                name = folder + '/' + rel.removeprefix('./')
                require(sep and name in expected and name not in seen and files[name] == pin,
                        'inconsistent component inventory: ' + folder)
                if folder == 'site':
                    require(name.startswith('site/held-recovery/') == (filename == 'HOLD-SHA256SUMS'),
                            'wrong website phase inventory')
                seen.add(name)
        require(seen == expected, 'incomplete component inventory: ' + folder)


def verify_provenance(directory, files, root):
    """Reconstruct the comparison independently even for a third-party packet."""
    require(REQUIRED | GENERATED <= files.keys(), 'missing required release components')
    for name in files:
        if name not in GENERATED:
            stage_name(Path(name))
    require(all((directory / name).stat().st_size > 0 for name in REQUIRED | GENERATED),
            'empty required release component')
    verify_components(directory, files)
    changed = compare_sources(directory / 'build-source.tar.gz', directory / 'source.tar.gz', root)
    expected = dict(build_revision=(directory / 'commit').read_text().strip(),
                    build_source_sha256=files['build-source.tar.gz'],
                    final_source_sha256=files['source.tar.gz'], changed_after_build=changed)
    require(check.read(directory / 'provenance.json') == expected, 'inconsistent assembly provenance')


def prepare(stage, build_source, out, root=check.ROOT):
    require(not out.exists() and not out.is_symlink() and not out.resolve().is_relative_to(stage.resolve()),
            'use a new private output directory outside the inputs')
    network = check.read(root / 'release/mainnet-v7.json')
    roadmap = check.read(root / 'release/storage-roadmap.json')
    require(network['status'] == 'approved' and network['launch_hold'] is False and
            network['mainnet_approved'] is True and network['network_frozen'] is True,
            'held or unapproved network, refusing assembly')
    require(roadmap['mainnet_policy'] == packet.POLICY, 'storage policy still queued or unknown')
    require(build_source.is_file() and not build_source.is_symlink(), 'missing original build sources')
    paths = collect(stage)
    with tempfile.TemporaryDirectory(dir=out.parent) as work:
        private = Path(work) / 'packet'
        private.mkdir(mode=0o700)
        for name, source in paths.items():
            target = private / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            target.chmod(0o700 if source.stat().st_mode & 0o111 else 0o600)
        original = private / 'build-source.tar.gz'
        shutil.copyfile(build_source, original)
        final = private / 'source.tar.gz'
        changes = compare_sources(original, final, root)
        provenance = dict(build_revision=(private / 'commit').read_text().strip(),
                          build_source_sha256=packet.digest(original),
                          final_source_sha256=packet.digest(final), changed_after_build=changes)
        (private / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
        lines = [packet.digest(p) + '  ' + p.relative_to(private).as_posix() + '\n'
                 for p in sorted(private.rglob('*')) if p.is_file()]
        (private / 'SHA256SUMS').write_text(''.join(lines))
        inspected = packet.inspect(private, network, root)
        packet.verify_artifacts(network, roadmap, inspected)
        # The signature and records must come after the packet digest exists.
        # Require the independently pinned miner and all pre-decision checks.
        result = check.report(root, current=True)
        require(set(result['blockers']) == {check.PENDING_POLICY, check.PENDING_PACKET},
                'unresolved release checks: ' + repr(result['blockers']))
        require(not out.exists() and not out.is_symlink(), 'output appeared during assembly')
        private.rename(out)
        return {'status': 'UNSIGNED_REQUIRES_OPERATOR_REVIEW', 'packet_sha256': inspected['packet_sha256'],
                'files': inspected['files'], 'provenance': provenance}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('--stage', '--build-source', '--out'):
        parser.add_argument(flag, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        print(json.dumps(prepare(args.stage, args.build_source, args.out), indent=2))
    except (KeyError, TypeError, ValueError, AttributeError, OSError, EOFError, tarfile.TarError) as exc:
        parser.exit(1, f'Assembly refused: {exc}\n')


if __name__ == '__main__':
    main()
