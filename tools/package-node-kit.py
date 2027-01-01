#!/usr/bin/env python3
"""Prepare a self-contained native node kit locally; never publish or approve it."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
MAINNET_DEPLOY = (
    'compose.yml', 'compose.v7.yml', 'relay-mini.env.example', 'compose.miner.yml', 'compose.miner-v7.yml', 'compose.observatory.yml', 'compose.peers.yml',
    'compose.stats.yml', 'compose.relay.yml', 'mainnet.env.example', 'commission.py', 'preflight.py', 'stats_check.py', 'web_check.py',
)
MAINNET_DOCS = (
    'whitepaper.md', 'mainnet-readiness.md', 'mainnet-runbook.md', 'pre-mainnet-status.md',
    'launch-risks.md', 'mainnet-host-reuse-cutover.md', 'mainnet-launch-decisions.md',
    'mainnet-cutover-2027-01-01.md', 'mainnet-queue.md', 'mainnet-protocol-readiness.md',
    'mainnet-fleet-readiness.md', 'mainnet-web-readiness.md', 'mainnet-stats-readiness.md',
    'mainnet-dec27-validation.md', 'mainnet-evidence-reuse.md', 'ten-year-storage.md',
    'state-v6-development.md', '500k-recovery-qualification.md',
    'mainnet-review-2026-12-28.md', 'mainnet-v7-review.md', 'mainnet-network-handoff.md', 'mainnet-packet-check.md',
    'authenticated-sql-integration.md', 'catasterism-observatory.md',
    'disk-ledger-integration.md', 'economic-growth-qualification.md',
    'observatory-node.md', 'recovery-qualification.md', 'recovery.md',
    'snapshot-synchronization.md', 'storage-lifecycle.md', 'testnet-recovery-1.md',
)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load(path):
    return json.loads(path.read_text())


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def operator_files():
    # Never walk a directory where an operator may have saved a real env file.
    return (['deploy/mainnet/' + name for name in MAINNET_DEPLOY] +
            ['docs/' + name for name in MAINNET_DOCS] +
            ['release/storage-roadmap.json', 'release/mainnet-candidate.json', 'release/mainnet-v7.json',
             'tools/mainnet-miner.py', 'tools/mainnet_evidence.py', 'tools/mainnet_release_check.py',
             'tools/mainnet_packet.py', 'tools/mainnet_assembly.py', 'tools/mainnet_images.py',
             'deploy/public-testnet/Dockerfile.temperature',
             'deploy/public-testnet/temperature.sh'])


def copy_operator_files(out):
    for name in operator_files():
        path = ROOT / name
        require(path.is_file() and path.resolve() == path, 'unsafe or missing operator input: ' + name)
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, out / name)


def source_archive(out):
    spec = importlib.util.spec_from_file_location('recovery_package', ROOT / 'tools/package-recovery-testnet.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    additional = ['docs/node-operator.md', 'tests/test_review_v7.c', 'tests/check_review_v7.py',
                  'tests/review_relay.sh', 'tests/review_relay.c', 'tests/test_mainnet_evidence.py',
                  'tests/test_mainnet_v7_miner.py', 'tests/test_mainnet_packet.py', 'tests/test_mainnet_assembly.py', 'tests/review_checkpoint.sh',
                  'tests/test_mainnet_commission.py', 'tests/test_mainnet_site.py',
                  'tools/prepare_mainnet_site.py']
    files = sorted({n for n in module.source_files() if not n.startswith('deploy/mainnet/')}
                   | set(operator_files()) | set(additional))
    with tarfile.open(out, 'x') as archive:
        for name in files:
            path = ROOT / name
            require(path.resolve() == path and path.is_file(), 'unsafe source input: ' + name)
            require(path.name.lower() not in ('agents.md', 'claude.md') and path.suffix not in ('.env', '.key', '.pem'), 'private source input')
            info = archive.gettarinfo(str(path), arcname=name)
            info.mtime = info.uid = info.gid = 0
            info.uname = info.gname = ''
            with path.open('rb') as stream:
                archive.addfile(info, stream)
    return {name: sha(ROOT / name) for name in files}


def licenses(out):
    shutil.copytree(ROOT / 'third_party', out / 'licenses/third_party')
    for name, file in [('Monocypher', ROOT / 'src/vendor/MONOCYPHER-LICENCE.md'), ('LMDB', ROOT / 'src/vendor/lmdb/LICENSE')]:
        target = out / 'licenses' / name
        target.mkdir(parents=True)
        shutil.copy2(file, target / file.name)
    metadata = json.loads(subprocess.check_output(['cargo', 'metadata', '--manifest-path', str(ROOT / 'wallet/Cargo.toml'), '--all-features', '--locked', '--offline', '--format-version', '1']))
    inventory = []
    for package in metadata['packages']:
        directory = Path(package['manifest_path']).parent
        inventory.append({k: package.get(k) for k in ('name', 'version', 'license', 'source')})
        candidates = list(directory.glob('LICENSE*')) + list(directory.glob('COPYING*'))
        if package.get('license_file'):
            candidates.append(directory / package['license_file'])
        for notice in sorted(set(candidates)):
            if notice.is_file() and notice.resolve().is_relative_to(directory.resolve()):
                target = out / 'licenses' / (package['name'] + '-' + package['version'])
                target.mkdir(exist_ok=True)
                shutil.copy2(notice, target / notice.name)
    for notice in (ROOT / 'explorer/vendor').rglob('*'):
        if notice.is_file() and any(word in notice.name.upper() for word in ('LICENSE', 'LICENCE', 'COPYING', 'PATENTS')):
            target = out / 'licenses/go' / notice.relative_to(ROOT / 'explorer/vendor')
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(notice, target)
    (out / 'rust-dependencies.json').write_text(json.dumps(inventory, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--network', choices=['recovery-testnet', 'mainnet'], required=True)
    parser.add_argument('--architecture', choices=['amd64', 'arm64'], required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--origin-packet', type=Path, help='checked frozen recovery-testnet packet')
    parser.add_argument('--artifacts', type=Path, help='mainnet native artifact directory from smoke test')
    parser.add_argument('--wallet', type=Path)
    parser.add_argument('--smoke', type=Path)
    parser.add_argument('--wallet-evidence', type=Path)
    parser.add_argument('--native-evidence', type=Path, help='additional passed native ARM build/test record')
    args = parser.parse_args()
    out = args.out.resolve()
    require(not out.exists() and not Path(str(out) + '.tar.gz').exists(), 'never overwrite a kit or archive')
    provenance = {}
    if args.network == 'recovery-testnet':
        require(args.origin_packet is not None, 'supply the immutable recovery-testnet packet')
        origin = args.origin_packet.resolve()
        release = load(origin / 'release.json')
        require(release['qualification']['status'] == 'passed', 'unqualified source packet')
        network = dict(release['network'], p2p_port=7044)
        network['independently_audited'] = False
        require(network['chain_id'] == '743c9132822e62ea', 'wrong source packet')
        # A public validator kit needs no spending wallet or Explorer. Keep the
        # historical wallet/dependencies out of this new onboarding bundle.
        source_names = {'constella': 'constella-testnet-recovery-1', 'constella-recovery': 'constella-recovery-testnet-1',
                        'checkpoint-client': 'checkpoint-client'}
        files = {target: origin / args.architecture / name for target, name in source_names.items()}
        for target, name in source_names.items():
            require(sha(files[target]) == release['artifacts'][args.architecture + '/' + name]['sha256'], 'frozen artifact mismatch: ' + name)
        require(sha(origin / 'source.tar') == release['source_archive_sha256'], 'frozen source mismatch')
        provenance = {'origin_manifest_sha256': sha(origin / 'release.json'), 'source_state': release['source_state'],
                      'base_revision': release['base_revision'], 'qualification': release['qualification']['checks']}
        provenance['scope'] = 'Frozen November 2 C validator, recovery and checkpoint tools; no old wallet/Explorer executable. Source archive retains its historical dependency versions.'
    else:
        require(all([args.artifacts, args.wallet, args.smoke, args.wallet_evidence]), 'mainnet requires native artifacts, wallet and both qualification reports')
        network = load(ROOT / 'release/mainnet-candidate.json')
        require(not network['mainnet_approved'], 'this tool prepares candidates only')
        smoke, wallet = load(args.smoke), load(args.wallet_evidence)
        require(smoke['status'] == wallet['status'] == 'passed', 'qualification has not passed')
        require(not any(smoke['cleanup'].values()), 'smoke fixtures not cleaned')
        require(smoke['host_architecture'] == wallet['architecture'], 'mixed smoke/wallet reference architectures')
        for evidence in (smoke, wallet):
            for name, expected in evidence['source_sha256'].items():
                require(sha(ROOT / name) == expected, 'qualified source changed: ' + name)
        files = {name: args.artifacts / name for name in ('constella', 'constella-recovery', 'constella-explorer', 'checkpoint-client')}
        files['constella-wallet'] = args.wallet
        native = load(args.native_evidence) if args.native_evidence else None
        if args.architecture == 'arm64':
            require(native is not None and native['status'] == 'passed' and native['architecture'] == 'aarch64', 'passed native ARM evidence required')
            require(not any(native['cleanup'].values()), 'native fixtures not cleaned')
            require(native['existing_before'] == native['existing_after'], 'native host workloads changed')
            for name, expected in native['source_sha256'].items():
                require(sha(ROOT / name) == expected, 'native source changed: ' + name)
            expected_artifacts = native['artifacts']
        else:
            require(smoke['host_architecture'] == 'x86_64', 'AMD64 qualification required')
            expected_artifacts = smoke['native_artifacts']
        required = set(files) if args.architecture == 'arm64' else set(files) - {'constella-wallet'}
        require(set(expected_artifacts) == required, 'incomplete or unexpected native artifact inventory')
        for name, info in expected_artifacts.items():
            require(sha(files[name]) == info['sha256'], 'qualified native binary changed: ' + name)
        if args.architecture == 'amd64':
            require(sha(args.wallet) == wallet['binary']['sha256'], 'qualified wallet changed')
        provenance = {'base_revision': smoke['revision'], 'source_state': 'local working-tree snapshot; not a published Git release',
                      'smoke_sha256': sha(args.smoke), 'wallet_qualification_sha256': sha(args.wallet_evidence),
                      'native_qualification': 'isolated fixture smoke, wallet tests and profile checks; final release gates remain open'}
        if native:
            provenance['native_arm_evidence_sha256'] = sha(args.native_evidence)
    out.mkdir(parents=True, mode=0o755)
    (out / 'bin').mkdir()
    for name, source in files.items():
        headers = subprocess.check_output(['readelf', '-lW', str(source)], text=True)
        require('INTERP' not in headers, 'non-static artifact: ' + name)
        machine = subprocess.check_output(['readelf', '-h', str(source)], text=True)
        require(('AArch64' if args.architecture == 'arm64' else 'Advanced Micro Devices X86-64') in machine, 'wrong ELF architecture')
        shutil.copy2(source, out / 'bin' / name)
        (out / 'bin' / name).chmod(0o755)
    require((out / 'bin/constella').stat().st_size <= 294912, 'node size gate exceeded')
    if args.network == 'recovery-testnet':
        shutil.copy2(origin / 'source.tar', out / 'source.tar')
        shutil.copytree(origin / 'licenses', out / 'licenses')
    else:
        provenance['source_sha256'] = source_archive(out / 'source.tar')
        licenses(out)
    for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md'):
        shutil.copy2(ROOT / name, out / name)
    shutil.copy2(ROOT / 'tools/node-kit.py', out / 'node-kit.py')
    (out / 'README.md').write_text((ROOT / 'docs/node-operator.md').read_text())
    (out / 'network.json').write_text(json.dumps(network, indent=2) + '\n')
    (out / 'Dockerfile').write_text('FROM scratch\nCOPY bin/constella /constella\nCOPY licenses /licenses\nENV CONSTELLA_DATA=/data CONSTELLA_MINE=0\nENTRYPOINT ["/constella"]\n')
    if args.network == 'mainnet':
        (out / 'Dockerfile.explorer').write_text('FROM scratch\nCOPY bin/constella-explorer /explorer\nCOPY licenses /licenses\nENTRYPOINT ["/explorer"]\n')
        copy_operator_files(out)
        for name in operator_files():
            require(sha(out / name) == provenance['source_sha256'][name], 'operator input changed: ' + name)
    (out / '.dockerignore').write_text('**\n!Dockerfile\n!Dockerfile.explorer\n!bin/\n!bin/constella\n!bin/constella-explorer\n!licenses/\n!licenses/**\n!deploy/\n!deploy/public-testnet/\n!deploy/public-testnet/temperature.sh\n')
    manifest = {'format': 1, 'kind': 'native_node_kit', 'network': network, 'architecture': args.architecture,
                'provenance': provenance, 'files': {str(p.relative_to(out)): sha(p) for p in sorted(out.rglob('*')) if p.is_file()}}
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    checksums = ''.join(sha(p) + '  ' + str(p.relative_to(out)) + '\n'
                        for p in sorted(out.rglob('*')) if p.is_file() and p.name != 'SHA256SUMS')
    (out / 'SHA256SUMS').write_text(checksums)
    with tarfile.open(str(out) + '.tar.gz', 'x:gz') as archive:
        archive.add(out, arcname=out.name)
    (Path(str(out) + '.tar.gz.sha256')).write_text(sha(Path(str(out) + '.tar.gz')) + '  ' + out.name + '.tar.gz\n')
    print(json.dumps({'kit': str(out), 'chain_id': network['chain_id'], 'manifest_sha256': sha(out / 'manifest.json'), 'archive_sha256': sha(Path(str(out) + '.tar.gz'))}, indent=2))


if __name__ == '__main__':
    main()
