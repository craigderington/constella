#!/usr/bin/env python3
"""Build unapproved v7 review images from static integration-test artifacts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ROLES = {'validator': 'v7-node', 'miner': 'v7-miner', 'explorer': 'v7-explorer'}


def output(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arch', choices=['amd64', 'arm64'], required=True)
    parser.add_argument('--binaries', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    arch, out = args.arch, args.out.resolve()
    revision = output('git', 'rev-parse', 'HEAD')
    require(not output('git', 'status', '--porcelain', '--untracked-files=no'), 'dirty source checkout')
    network = json.loads((ROOT / 'release/mainnet-v7.json').read_text())
    require(network['chain_id'] == '9f2becd0017a600e' and network['launch_hold'] is True,
            'this packager is only for the held January review')
    out.mkdir(parents=True, exist_ok=False)
    images = {}
    with tempfile.TemporaryDirectory() as directory:
        ctx = Path(directory)
        for name in [*ROLES.values(), 'v7-wallet', 'v7-checkpoint']:
            src = args.binaries / name
            require(src.is_file() and not src.is_symlink(), 'missing or linked artifact ' + name)
            path = ctx / name
            shutil.copyfile(src, path)
            path.chmod(0o755)
            header = path.read_bytes()[:20]
            machine = {'amd64': 62, 'arm64': 183}[arch]
            require(header[:6] == b'\x7fELF\x02\x01' and int.from_bytes(header[18:20], 'little') == machine,
                    'incorrect architecture ' + name)
            require('INTERP' not in output('readelf', '-lW', path) and
                    '(NEEDED)' not in output('readelf', '-dW', path), 'dynamic executable ' + name)
            shutil.copy2(path, out / name)
        for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md'):
            shutil.copy2(ROOT / name, ctx)
            shutil.copy2(ROOT / name, out)
        runpy.run_path(str(ROOT / 'tools/package-node-kit.py'))['licenses'](ctx)
        require(not any(p.is_symlink() for p in (ctx / 'licenses').rglob('*')), 'linked license')
        shutil.copytree(ctx / 'licenses', out / 'licenses')
        shutil.copy2(ctx / 'rust-dependencies.json', out)
        for role, name in ROLES.items():
            iid = out / (role + '.id')
            subprocess.run(['docker', 'build', '--network=none', '--platform=linux/' + arch,
                            '--build-arg', 'VCS_REF=' + revision, '--target', role,
                            '-f', ROOT / 'tools/mainnet-candidate/Dockerfile.v7',
                            '--iidfile', iid, ctx], check=True)
            image = iid.read_text().strip()
            info = json.loads(output('docker', 'image', 'inspect', image))[0]
            labels = info['Config']['Labels']
            require(info['Architecture'] == arch and labels['org.constella.role'] == role and
                    labels['org.constella.release-approved'] == 'false' and
                    labels['org.constella.chain'] == network['chain_id'] and
                    labels['org.opencontainers.image.revision'] == revision, 'incorrect image metadata')
            images[role] = dict(id=info['Id'], binary=name)
        subprocess.run(['docker', 'save', '-o', out / 'images.tar',
                        *(entry['id'] for entry in images.values())], check=True)
    record = dict(revision=revision, architecture=arch, network=network, images=images,
                  mainnet_approved=False, purpose='isolated integration tests',
                  files={str(p.relative_to(out)): digest(p) for p in sorted(out.rglob('*')) if p.is_file()})
    (out / 'candidate.json').write_text(json.dumps(record, indent=2) + '\n')
    print('Review inventory SHA256', digest(out / 'candidate.json'))


if __name__ == '__main__':
    main()
