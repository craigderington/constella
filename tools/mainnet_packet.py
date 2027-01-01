"""Offline v7 inventory and decision checks. Never run code from a packet."""
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

if __package__:
    from . import mainnet_evidence as evidence
    from .mainnet_release_check import parse_json
else:
    import mainnet_evidence as evidence
    from mainnet_release_check import parse_json

require = evidence.require
digest = evidence.digest
ROLES = {'validator': ('v7-node', 'constella'), 'miner': ('v7-miner', 'constella'),
         'explorer': ('v7-explorer', 'explorer')}
ARCHES = {'amd64': 62, 'arm64': 183}
POLICY = 'approved_for_reviewed_mainnet_packet'
SOURCE_CHECKS = (
    'Makefile', 'src/version.h', 'src/network_mainnet_v7.h', 'src/params.h', 'src/main.c',
    'src/ledger_disk.inc', 'src/chain.c', 'explorer/internal/proto/network_mainnet_v7.go',
    'explorer/internal/proto/proto.go', 'wallet/src/model.rs', 'tools/mainnet-miner.py',
    'release/mainnet-v7.json', 'release/storage-roadmap.json', 'deploy/mainnet/compose.yml',
    'deploy/mainnet/compose.stats.yml', 'deploy/mainnet/compose.v7.yml',
)


def service_version(root):
    """The v5 testnet packaging tools own release/VERSION."""
    header = (root / 'src/version.h').read_text()
    definitions = re.findall(r'^[ \t]*#[ \t]*define[ \t]+CONSTELLA_V7_VERSION\b(.*)$',
                             header, re.MULTILINE)
    require(len(definitions) == 1, 'missing or ambiguous v7 version')
    match = re.fullmatch(r'"([1-9][0-9]*\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))"',
                         definitions[0].strip())
    require(match, 'invalid v7 service release version')
    return match[1]


def source_differences(archive, root):
    """Compare selected build and launch inputs without unpacking untrusted paths."""
    found = set()
    with tarfile.open(archive, 'r:gz') as contents:
        seen = set()
        for member in contents:
            path = Path(member.name)
            require(not path.is_absolute() and '..' not in path.parts and path not in seen and
                    (member.isfile() or member.isdir()), 'unsafe or duplicate source member')
            seen.add(path)
            name = path.as_posix()
            if name in SOURCE_CHECKS:
                source = root / name
                if member.isfile() and source.is_file() and member.size == source.stat().st_size and (
                        hashlib.file_digest(contents.extractfile(member), 'sha256').hexdigest() == digest(source)):
                    found.add(name)
    return sorted(set(SOURCE_CHECKS) - found)


def inventory(directory):
    """Read the existing GNU SHA256SUMS layout, including unlisted-file checks."""
    require(directory.is_dir() and not directory.is_symlink(), 'unsafe packet directory')
    files = {}
    for path in directory.rglob('*'):
        require(not path.is_symlink() and (path.is_dir() or path.is_file()), 'linked or special packet entry')
        if path.is_file():
            require(path.stat().st_nlink == 1, 'hard-linked packet member')
            files[path.relative_to(directory).as_posix()] = path
    sums = files.pop('SHA256SUMS')
    expected = {}
    for line in sums.read_text().splitlines():
        pin, sep, name = line.partition('  ')
        name = name.removeprefix('./')
        require(sep and evidence.pin(pin) and name in files and name not in expected,
                'unknown, invalid or repeated inventory entry')
        expected[name] = pin
    require(files.keys() == expected.keys(), 'unlisted packet files')
    for name, path in files.items():
        require(digest(path) == expected[name], 'file digest mismatch: ' + name)
    return digest(sums), expected


def image_metadata(path, arch, info, *, expected_version=None):
    """Follow each exact OCI image ID to the role config and executable bytes."""
    source = {'fileobj': path} if isinstance(path, io.BytesIO) else {'name': path}
    with tarfile.open(mode='r:', **source) as archive:
        members = {}
        for entry in archive:
            require(entry.name not in members and (entry.isfile() or entry.isdir()), 'unsafe image archive')
            members[entry.name] = entry

        def data(name):
            item = members[name]
            require(item.isfile() and item.size <= 128 * 2**20, 'invalid image member')
            return archive.extractfile(item).read()

        def blob(ref):
            pin = ref['digest']
            require(re.fullmatch('sha256:[0-9a-f]{64}', pin), 'bad OCI digest')
            raw = data('blobs/sha256/' + pin[7:])
            require(len(raw) == ref['size'] and hashlib.sha256(raw).hexdigest() == pin[7:],
                    'image blob differs from descriptor')
            return raw

        items = parse_json(data('index.json'))['manifests']
        refs = {item['digest']: item for item in items}
        require(len(items) == len(refs) == len(ROLES) and info['images'].keys() == ROLES.keys()
                and {i['id'] for i in info['images'].values()} == refs.keys(), 'service image set differs')
        labels_by_role = {}
        for role, (binary, entrypoint) in ROLES.items():
            image = info['images'][role]
            require(image['binary'] == binary, 'unexpected binary for ' + role)
            index = parse_json(blob(refs[image['id']]))
            if 'manifests' in index:
                choices = [m for m in index['manifests'] if m['platform']['architecture'] == arch
                           and m['platform']['os'] == 'linux']
                require(len(choices) == 1, 'missing or ambiguous native image')
                index = parse_json(blob(choices[0]))
            config = parse_json(blob(index['config']))
            cfg = config['config']
            labels = cfg['Labels']
            require(config['architecture'] == arch and config['os'] == 'linux' and
                    cfg['Entrypoint'] == ['/' + entrypoint] and not cfg.get('Cmd') and
                    labels['org.constella.role'] == role and
                    labels['org.constella.chain'] == info['network']['chain_id'] and
                    labels['org.opencontainers.image.revision'] == info['revision'], 'service descriptor mismatch')
            if expected_version is not None:
                require(labels.get('org.opencontainers.image.version') == expected_version and
                        labels.get('org.constella.build-source-sha256') == info['build_source_sha256'],
                        'service version or source mismatch')
            if role == 'validator':
                require([v for v in cfg['Env'] if v.startswith('CONSTELLA_MINE=')] == ['CONSTELLA_MINE=0'],
                        'validator must default to mining off')
            binaries = []
            for layer in index['layers']:
                with tarfile.open(fileobj=io.BytesIO(blob(layer)), mode='r|*') as contents:
                    for item in contents:
                        require(not item.name.startswith('/') and '..' not in Path(item.name).parts,
                                'unsafe layer path')
                        if item.isdir():
                            continue
                        require(item.isfile() and (item.name.startswith('licenses/') or item.name == entrypoint),
                                'unexpected service image file')
                        if item.name == entrypoint:
                            require(item.mode & 0o111 and item.size <= 64 * 2**20, 'invalid executable')
                            binaries.append(hashlib.file_digest(contents.extractfile(item), 'sha256').hexdigest())
            require(binaries == [info['files'][binary]], 'wrong service executable')
            labels_by_role[role] = {'id': image['id'], 'profile': labels['org.constella.profile'],
                                    'approval_label': labels['org.constella.release-approved']}
        return labels_by_role


def runtime_inventory(directory, root):
    """Check the supporting archives by image ID, including the miner helper."""
    runtime = directory / 'runtime'
    pins = {}
    for name in ('temp', 'stats'):
        value = (runtime / (name + '.id')).read_text().strip()
        require(re.fullmatch('sha256:[a-f0-9]{64}', value), 'missing runtime ID')
        pins[name] = value
    expected_refs = set()
    for compose in ('compose.yml', 'compose.stats.yml'):
        expected_refs.update(re.findall(r'^\s*image:\s+((?:postgres|httpd):[^\s]+@sha256:[a-f0-9]{64})$',
                                        (root / 'deploy/mainnet' / compose).read_text(), re.MULTILINE))
    third_party = set()
    for line in (runtime / 'third-party.txt').read_text().splitlines():
        ref, pin, arch = line.split()
        require(arch == 'amd64' and ref in expected_refs and ref.endswith('@' + pin) and
                re.fullmatch('sha256:[a-f0-9]{64}', pin),
                'unexpected runtime pin')
        expected_refs.remove(ref)
        third_party.add(pin)
    require(len(third_party) == 3 and not expected_refs, 'require both databases and proxy')
    for archive, expected in [('services', third_party), ('temperature', {pins['temp']}), ('stats', {pins['stats']})]:
        with tarfile.open(runtime / (archive + '.tar'), 'r:') as images:
            names = set()
            for member in images:
                require(member.name not in names and (member.isfile() or member.isdir()) and
                        not member.name.startswith('/') and '..' not in Path(member.name).parts, 'unsafe runtime archive')
                names.add(member.name)
                if member.isfile() and member.name.startswith('blobs/sha256/'):
                    require(hashlib.file_digest(images.extractfile(member), 'sha256').hexdigest() ==
                            Path(member.name).name, 'corrupt runtime blob')
            items = parse_json(images.extractfile('index.json').read())['manifests']
            require(len(items) == len(expected) and {i['digest'] for i in items} == expected,
                    'runtime image set differs')

            def descriptor(ref):
                require(re.fullmatch('sha256:[0-9a-f]{64}', ref), 'bad runtime descriptor')
                return parse_json(images.extractfile('blobs/sha256/' + ref[7:]).read())

            for pin in expected:
                image = descriptor(pin)
                if 'manifests' in image:
                    platforms = [m for m in image['manifests'] if m['platform']['architecture'] == 'amd64'
                                 and m['platform']['os'] == 'linux']
                    require(len(platforms) == 1, 'missing or ambiguous runtime platform')
                    image = descriptor(platforms[0]['digest'])
                config = descriptor(image['config']['digest'])
                require(config['architecture'] == 'amd64' and config['os'] == 'linux' and
                        image['layers'] and all(re.fullmatch('sha256:[a-f0-9]{64}', layer['digest']) and
                        'blobs/sha256/' + layer['digest'][7:] in names for layer in image['layers']),
                        'missing runtime layer or wrong architecture')
    return pins


def inspect(directory, candidate, root):
    packet, files = inventory(directory)
    # Historical review kits predate the final packet format. They can still be
    # inspected, but can never be used as a decision-eligible inspection.
    held = (candidate.get('status') == 'review' and candidate.get('launch_hold') is True
            and candidate.get('mainnet_approved') is False)
    if not held:
        if __package__:
            from . import mainnet_assembly as assembly
        else:
            import mainnet_assembly as assembly
        assembly.verify_provenance(directory, files, root)
    revision = (directory / 'commit').read_text().strip()
    require(re.fullmatch('[a-f0-9]{40}', revision), 'invalid build revision')
    builds = {}
    for arch, machine in ARCHES.items():
        prefix = arch + '-review/'
        base = directory / prefix
        info = evidence.read(base / 'candidate.json')
        require(info['architecture'] == arch and info['revision'] == revision and
                json.dumps(info['network'], sort_keys=True) == json.dumps(candidate, sort_keys=True),
                'kit and selected network or revision differ')
        require(info['files'] == {name[len(prefix):]: value for name, value in files.items()
                                 if name.startswith(prefix) and name != prefix + 'candidate.json'},
                'kit and packet inventories disagree')
        for binary in ('v7-wallet', 'v7-checkpoint', 'v7-miner', 'v7-node', 'v7-explorer'):
            with (base / binary).open('rb') as stream:
                header = stream.read(20)
            require(header[:6] == b'\x7fELF\x02\x01' and int.from_bytes(header[18:], 'little') == machine,
                    'wrong native architecture: ' + binary)
        if not held:
            require(info.get('build_source_sha256') == files['build-source.tar.gz'],
                    'kit build source mismatch')
        images = image_metadata(base / 'images.tar', arch, info,
                                expected_version=None if held else service_version(root))
        for role, image in images.items():
            require((base / (role + '.id')).read_text().strip() == image['id'], 'image ID mismatch')
        builds[arch] = dict(images=images, approved=info['mainnet_approved'], purpose=info['purpose'],
                            checkpoint_sha256=info['files']['v7-checkpoint'], wallet_sha256=info['files']['v7-wallet'])
    for name in ('runtime/temperature.tar', 'runtime/stats.tar', 'runtime/services.tar', 'source.tar.gz'):
        require(files.get(name), 'missing ' + name)
    runtime = runtime_inventory(directory, root)
    return dict(packet_sha256=packet, revision=revision, files=len(files), builds=builds,
                provenance_verified=not held,
                source_differences=source_differences(directory / 'source.tar.gz', root),
                temperature_image=runtime['temp'], stats_image=runtime['stats'])


def record_status(records, candidate, packet_sha256, now):
    """Expose each outstanding operator task without printing private report contents."""
    results = {}
    for name in evidence.FIELDS:
        try:
            evidence.check_record(records, name, candidate, packet_sha256, now)
            results[name] = 'consistent, signature and scope still required'
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            results[name] = 'missing or inconsistent'
    return results


def signed_decision(records, allowed_signers):
    """Verify detached SSH signatures offline. No key agent, signing, or host access."""
    require(records.is_dir() and not records.is_symlink(), 'unsafe records directory')
    path = records / 'decision.json'
    signature = records / 'decision.json.sig'
    require(not allowed_signers.resolve().is_relative_to(records.resolve()),
            'signer trust cannot come from the records')
    for file in (path, signature, allowed_signers):
        require(file.is_file() and not file.is_symlink() and 0 < file.stat().st_size <= 65536,
                'missing or unsafe ' + file.name)
    data = path.read_bytes()
    try:
        checked = subprocess.run(['ssh-keygen', '-Y', 'verify', '-f', str(allowed_signers),
                                  '-I', 'Craig', '-n', 'constella-mainnet-v7', '-s', str(signature)],
                                 input=data, capture_output=True, timeout=10)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('signature verification timed out') from exc
    require(checked.returncode == 0, 'invalid operator signature')
    return parse_json(data)


def verify_artifacts(candidate, roadmap, packet):
    """Check the assembled release inputs. This cannot authorize a launch."""
    require(packet.get('provenance_verified') is True, 'missing verified assembly provenance')
    require(packet['source_differences'] == [], 'reviewed source inputs differ from packet')
    require(candidate['status'] == 'approved' and candidate['launch_hold'] is False and
            all(obj[k] is True for obj in (candidate, roadmap) for k in ('mainnet_approved', 'network_frozen')),
            'freeze or approval missing')
    require(packet['builds'].keys() == ARCHES.keys(), 'missing native kits')
    for kit in packet['builds'].values():
        require(kit['images'].keys() == ROLES.keys() and kit['approved'] is True and kit['purpose'] == 'mainnet-v7' and
                all(i['approval_label'] == 'true' and i['profile'] == 'mainnet-v7'
                    for i in kit['images'].values()), 'unapproved service inventory or image')
    amd = packet['builds']['amd64']
    miner = candidate['qualified_miners']['TON618']
    require(miner['payout_public_key'] == candidate['first_miner_payout'] and
            miner['node_image'] == amd['images']['miner']['id'] and
            miner['checkpoint_sha256'] == amd['checkpoint_sha256'] and
            miner['temperature_image'] == packet['temperature_image'] and
            re.fullmatch('sha256:[0-9a-f]{64}', miner['temperature_image']) and
            type(miner['cap_celsius']) is int and 40 <= miner['cap_celsius'] <= 90 and
            isinstance(miner['sensor_name'], str) and miner['sensor_name'].strip(), 'TON618 inventory mismatch')


def verify_decision(root, candidate, roadmap, packet, records, allowed_signers, now):
    """Check a signed decision and all six original reports against the inspected kit."""
    verify_artifacts(candidate, roadmap, packet)
    decision = signed_decision(records, allowed_signers)
    require(decision['operator'] == 'Craig' and decision['decision'] == 'approve' and
            decision['storage_policy'] == roadmap['mainnet_policy'] == POLICY and
            decision['manifest_sha256'] == digest(root / 'release/mainnet-v7.json') and
            decision['roadmap_sha256'] == digest(root / 'release/storage-roadmap.json') and
            decision['packet_sha256'] == packet['packet_sha256'], 'decision does not bind this release')
    when = evidence.stamp(decision['decided_utc'])
    require(when <= now and evidence.stamp(decision['window_start_utc']) <= now <
            evidence.stamp(decision['window_end_utc']), 'decision outside operator window')
    require(decision['records_sha256'].keys() == evidence.FIELDS.keys(), 'expected six operator records')
    for name in evidence.FIELDS:
        require(evidence.pin(decision['records_sha256'][name]), 'missing signed record digest: ' + name)
        evidence.check_record(records, name, candidate, packet['packet_sha256'], when,
                              expected=decision['records_sha256'][name])
    return decision
