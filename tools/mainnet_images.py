#!/usr/bin/env python3
"""Assemble deterministic OCI kits from two checked native builds. No daemon, signing or publishing."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile

if __package__:
    from . import mainnet_packet as packet, mainnet_release_check as check
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import mainnet_packet as packet
    import mainnet_release_check as check

ROOT = check.ROOT
require = packet.require
OCI = 'application/vnd.oci.image.'
BINARIES = {'v7-checkpoint', 'v7-wallet'} | {n for n, _ in packet.ROLES.values()}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def archive(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w', format=tarfile.PAX_FORMAT) as tar:
        for name, (data, mode) in sorted(files.items()):
            require(not name.startswith('/') and '..' not in Path(name).parts, 'unsafe archive path')
            item = tarfile.TarInfo(name)
            item.size, item.mode = len(data), mode
            tar.addfile(item, io.BytesIO(data))
    return buf.getvalue()


def native(directory, machine):
    sums = directory / 'SHA256SUMS'
    require(sums.is_file() and not sums.is_symlink(), 'missing native inventory')
    files = {}
    for line in sums.read_text().splitlines():
        pin, sep, name = line.partition('  ')
        require(sep and name in BINARIES and name not in files, 'unsafe native inventory')
        path = directory / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 64 << 20,
                'missing, linked or oversized binary')
        data = path.read_bytes()
        require(pin == sha(data) and data[:6] == b'\x7fELF\x02\x01' and
                int.from_bytes(data[18:20], 'little') == machine, 'wrong hash or platform for ' + name)
        with tempfile.NamedTemporaryFile() as f:
            f.write(data)
            f.flush()
            info = subprocess.check_output(['readelf', '-lWd', f.name], text=True,
                                           env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}, timeout=15)
        require('INTERP' not in info and '(NEEDED)' not in info and 'LOAD' in info, 'not static: '+name)
        files[name] = data
    require(files.keys() == BINARIES, 'incomplete native binaries')
    return files


def images(arch, binaries, notices, labels):
    blobs, descriptors, roles = {}, [], {}

    def add(media, raw):
        h = sha(raw)
        blobs['blobs/sha256/'+h] = raw, 0o644
        return {'mediaType': OCI+media, 'digest': 'sha256:'+h, 'size': len(raw)}

    for role, (binary, entry) in packet.ROLES.items():
        contents = {name: (data, 0o644) for name, data in notices.items()}
        contents[entry] = binaries[binary], 0o755
        layer = add('layer.v1.tar', archive(contents))
        cfg = {'Entrypoint': ['/'+entry], 'Labels': {**labels, 'org.constella.role': role}}
        if role == 'validator':
            cfg['Env'] = ['CONSTELLA_MINE=0']
            cfg['ExposedPorts'] = {'7045/tcp': {}}
        if role == 'explorer':
            cfg['ExposedPorts'] = {'3071/tcp': {}}
        platform = dict(os='linux', architecture=arch)
        config = add('config.v1+json', encode(dict(**platform, config=cfg,
                     rootfs={'type':'layers', 'diff_ids':[layer['digest']]})))
        manifest = add('manifest.v1+json', encode(dict(schemaVersion=2,
                       mediaType=OCI+'manifest.v1+json', config=config, layers=[layer])))
        descriptors.append(dict(manifest, platform=platform))
        roles[role] = dict(binary=binary, id=manifest['digest'])
    blobs['oci-layout'] = encode({'imageLayoutVersion':'1.0.0'}), 0o644
    blobs['index.json'] = encode(dict(schemaVersion=2, mediaType=OCI+'index.v1+json',
                                      manifests=descriptors)), 0o644
    return roles, archive(blobs)


def release_checks(network, version, mode, expected):
    require(network['network']=='mainnet-v7' and network['chain_id']=='9f2becd0017a600e',
            'wrong v7 identity')
    if mode == 'review':
        require(network['launch_hold'] is True and network['mainnet_approved'] is False,
                'review requires held manifest')
        return
    require(re.fullmatch(r'[1-9][0-9]*\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', version),
            'development version cannot produce release images')
    if mode == 'build':
        require(re.fullmatch('[a-f0-9]{64}', expected or ''), 'independent build plan digest required')
        require(network['status']=='approved' and network['launch_hold'] is False and
                network['mainnet_approved'] is True and network['network_frozen'] is True,
                'release must be independently reviewed and frozen')
        diagnostic = check.report(ROOT, current=True)
        require(set(diagnostic['blockers']) == {check.PENDING_POLICY, check.PENDING_PACKET},
                'unresolved pre-decision checks: '+repr(diagnostic['blockers']))
        require(check.read(ROOT/'release/storage-roadmap.json')['mainnet_policy']==packet.POLICY,
                'unqualified storage policy')


def prepare(args):
    network = check.read(ROOT/'release/mainnet-v7.json')
    version = packet.service_version(ROOT)
    release_checks(network, version, args.mode, args.plan_sha256)
    source = packet.digest(args.build_source)
    require(re.fullmatch('[a-f0-9]{40}', args.revision), 'invalid build revision')
    if args.mode != 'review':
        # Source must be from the named build commit, before the permitted late changes.
        require(subprocess.check_output(['git','rev-parse','--verify',args.revision+'^{commit}'],
                text=True, cwd=ROOT).strip()==args.revision, 'unresolved build revision')
        from importlib import import_module
        assembly = import_module('.mainnet_assembly', __package__) if __package__ else import_module('mainnet_assembly')
        index = assembly.source_index(args.build_source)
        required = {'src/version.h', 'tools/mainnet_images.py', 'tools/mainnet_packet.py'}
        require(required <= index.keys(), 'missing build version or producer')
        git = subprocess.check_output(['git','ls-tree','-rz',args.revision], cwd=ROOT)
        tracked = {}
        for item in git.rstrip(b'\0').split(b'\0'):
            desc, name = item.split(b'\t',1)
            mode, kind, obj = desc.split()
            tracked[name.decode()] = (mode, kind, obj)
        with tarfile.open(args.build_source,'r:gz') as tar:
            for member in tar:
                if member.isdir():
                    continue
                name = Path(member.name).as_posix()
                mode, kind, obj = tracked[name]
                require(kind==b'blob' and mode in (b'100644',b'100755') and
                        bool(member.mode & 0o111)==(mode==b'100755'), 'wrong source mode')
                actual = subprocess.check_output(['git','hash-object','--stdin'],cwd=ROOT,
                                                 input=tar.extractfile(member).read()).strip()
                require(actual==obj, 'build revision differs: '+name)
        for name in required:
            require(index[name][0]==packet.digest(ROOT/name), 'producer or version changed')
        require(args.final_source, 'final checkout source snapshot required')
        assembly.compare_sources(args.build_source, args.final_source, ROOT)
    require(not args.out.exists() and not args.out.is_symlink(), 'use a fresh output path')
    approved = args.mode != 'review'
    labels = {'org.opencontainers.image.revision': args.revision,
              'org.opencontainers.image.version': version, 'org.constella.build-source-sha256': source,
              'org.constella.chain': network['chain_id'],
              'org.constella.profile': 'mainnet-v7' if approved else 'mainnet-v7-candidate',
              'org.constella.release-approved': 'true' if approved else 'false'}
    plan = dict(version=version, revision=args.revision, build_source_sha256=source,
                producer_sha256=packet.digest(Path(__file__)), architectures={})
    with tempfile.TemporaryDirectory(dir=args.out.parent) as stage:
        stage = Path(stage)
        legal = stage/'notices'
        legal.mkdir()
        runpy.run_path(str(ROOT/'tools/package-node-kit.py'))['licenses'](legal)
        for name in ('LICENSE','THIRD_PARTY_NOTICES.md'):
            shutil.copyfile(ROOT/name, legal/name)
        notices = {}
        for path in sorted(legal.rglob('*')):
            require(not path.is_symlink(), 'linked notice')
            if path.is_file() and path.name!='rust-dependencies.json':
                key = path.relative_to(legal).as_posix()
                notices[key if key.startswith('licenses/') else 'licenses/'+key] = path.read_bytes()
        kits = stage/'kits'
        kits.mkdir()
        for arch, machine in packet.ARCHES.items():
            files = native(getattr(args,arch),machine)
            # Reject stale binaries before even calculating planned release IDs.
            # The actual --version and startup checks still run in isolation.
            for binary, _ in packet.ROLES.values():
                require(b'\0'+version.encode()+b'\0' in files[binary],
                        'missing v7 version marker in '+arch+'/'+binary)
            roles, raw = images(arch,files,notices,labels)
            record = dict(binaries={n:sha(data) for n,data in files.items()},
                          images=roles, archive_sha256=sha(raw),
                          dependencies_sha256=packet.digest(legal/'rust-dependencies.json'))
            plan['architectures'][arch] = record
            if args.mode == 'plan':
                # Verify the exact planned OCI descriptors and layer contents
                # without exporting images before production approval.
                info = dict(revision=args.revision, network=network, images=roles,
                            files=record['binaries'], build_source_sha256=source)
                packet.image_metadata(io.BytesIO(raw), arch, info, expected_version=version)
                continue  # Only IDs and digests leave memory.
            target = kits/(arch+'-review')
            shutil.copytree(legal,target)
            for name, data in files.items():
                path = target/name
                path.write_bytes(data)
                path.chmod(0o700)
            (target/'images.tar').write_bytes(raw)
            for role, ref in roles.items():
                (target/(role+'.id')).write_text(ref['id']+'\n')
            kit = dict(architecture=arch, revision=args.revision, network=network, images=roles,
                       mainnet_approved=approved, build_source_sha256=source,
                       purpose='mainnet-v7' if approved else 'isolated integration tests',
                       files={p.relative_to(target).as_posix():packet.digest(p)
                              for p in sorted(target.rglob('*')) if p.is_file()})
            packet.image_metadata(target/'images.tar', arch, kit, expected_version=version)
            (target/'candidate.json').write_bytes(encode(kit)+b'\n')
        report = encode(plan)+b'\n'
        if args.mode=='build':
            require(sha(report)==args.plan_sha256, 'inputs differ from independent plan')
            miner = network['qualified_miners']['TON618']
            amd = plan['architectures']['amd64']
            require(miner['node_image']==amd['images']['miner']['id'] and
                    miner['checkpoint_sha256']==amd['binaries']['v7-checkpoint'],
                    'TON618 image or checkpoint mismatch')
        if args.mode=='plan':
            with args.out.open('xb') as f:
                f.write(report)
        else:
            (kits/'build-plan.json').write_bytes(report)
            require(not args.out.exists() and not args.out.is_symlink(), 'output appeared during build')
            kits.rename(args.out)
        print(args.mode, 'plan SHA256', sha(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['review','plan','build'])
    parser.add_argument('--revision',required=True)
    parser.add_argument('--plan-sha256')
    parser.add_argument('--final-source',type=Path)
    for name in ('amd64','arm64','build-source','out'):
        parser.add_argument('--'+name,type=Path,required=True)
    os.umask(0o077)
    try:
        prepare(parser.parse_args())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, tarfile.TarError) as exc:
        parser.exit(1,'Image assembly refused: '+str(exc)+'\n')
