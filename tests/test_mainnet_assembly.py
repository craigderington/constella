"""Offline assembly checks. No real signer, approvals, engine or remote access."""
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools import mainnet_assembly as a


class Assembly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stage = self.root / 'stage'
        self.out = self.root / 'out'
        self.build = self.root / 'build.tar.gz'
        self.final = self.stage / 'source.tar.gz'
        for path in a.REQUIRED:
            file = self.stage / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('fixture')
        sources = dict.fromkeys(a.BUILD_INPUTS, b'fixture')
        sources['src/version.h'] = b'#define CONSTELLA_V7_VERSION "1.0.0"\n'
        sources['release/mainnet-v7.json'] = json.dumps(dict(
            status='approved', launch_hold=False, mainnet_approved=True, network_frozen=True)).encode()
        sources['release/storage-roadmap.json'] = json.dumps(dict(mainnet_policy=a.packet.POLICY)).encode()
        sources['tools/mainnet-miner.py'] = b'QUALIFIED_MANIFEST_SHA256 = None\n'
        self.sources = sources
        for name, value in sources.items():
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(value)
        self.archive(self.build)
        self.archive(self.final)

    def archive(self, path, **changes):
        with tarfile.open(path, 'w:gz') as tar:
            for name, data in (self.sources | changes).items():
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))

    def test_build_to_final_source(self):
        self.assertEqual(a.compare_sources(self.build, self.final, self.root), [])
        pin = b"QUALIFIED_MANIFEST_SHA256 = '" + b'a'*64 + b"'\n"
        target = 'tools/mainnet-miner.py'
        self.archive(self.final, **{target:pin})
        (self.root / target).write_bytes(pin)
        self.assertEqual(a.compare_sources(self.build, self.final, self.root), [target])
        self.archive(self.final, **{target:pin + b'changed\n'})
        with self.assertRaisesRegex(ValueError, 'guard changed'):
            a.compare_sources(self.build, self.final, self.root)
        for name in ('src/ledger_disk.inc', 'explorer/extra.go', 'wallet/src/model.rs'):
            self.archive(self.final, **{name:b'changed'})
            with self.assertRaisesRegex(ValueError, 'rebuild required'):
                a.compare_sources(self.build, self.final, self.root)

    def test_both_snapshots_must_match_checkout_for_build_inputs(self):
        for item in ('wallet/Cargo.lock', 'src/node.c', 'deploy/mainnet/compose.miner-v7.yml'):
            self.archive(self.build, **{item:b'changed together'})
            self.archive(self.final, **{item:b'changed together'})
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, 'differs from checkout'):
                a.compare_sources(self.build, self.final, self.root)
        self.archive(self.build)
        self.archive(self.final)
        (self.root / 'src/added.c').write_bytes(b'extra build input')
        with self.assertRaisesRegex(ValueError, 'src/added.c'):
            a.compare_sources(self.build, self.final, self.root)
        del self.sources['tools/mainnet_packet.py']
        self.archive(self.build)
        self.archive(self.final)
        with self.assertRaisesRegex(ValueError, 'incomplete build sources'):
            a.compare_sources(self.build, self.final, self.root)

    def test_executable_mode_changes_are_not_a_pin_change(self):
        with tarfile.open(self.final, 'w:gz') as tar:
            for name, data in self.sources.items():
                entry = tarfile.TarInfo(name)
                entry.mode = 0o755 if name == 'tools/mainnet-miner.py' else 0o644
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))
        with self.assertRaisesRegex(ValueError, 'mode change'):
            a.compare_sources(self.build, self.final, self.root)

    def seal(self):
        def hashes(base, names):
            return ''.join(a.packet.digest(base / n) + '  ' + n + '\n' for n in sorted(names))
        for folder in ('site', 'monitor'):
            base = self.stage / folder
            names = {p.relative_to(base).as_posix() for p in base.rglob('*')
                     if p.is_file() and not p.name.endswith('SHA256SUMS')}
            hold = {name for name in names if name.startswith('held-recovery/')}
            (base / 'SHA256SUMS').write_text(hashes(base, names - hold))
            if hold:
                (base / 'HOLD-SHA256SUMS').write_text(hashes(base, hold))
        (self.stage / 'commit').write_text('1'*40)
        (self.stage / 'build-source.tar.gz').write_bytes(self.build.read_bytes())
        report = dict(build_revision='1'*40, build_source_sha256=a.packet.digest(self.build),
                      final_source_sha256=a.packet.digest(self.final), changed_after_build=[])
        (self.stage / 'provenance.json').write_text(json.dumps(report))

    def inventory(self):
        files = {p.relative_to(self.stage).as_posix(): a.packet.digest(p)
                 for p in self.stage.rglob('*') if p.is_file() and p != self.stage / 'SHA256SUMS'}
        (self.stage / 'SHA256SUMS').write_text(''.join(pin + '  ' + n + '\n' for n, pin in files.items()))
        return files

    def test_inspection_separates_held_and_qualified_packets(self):
        self.seal()
        runtime = self.stage / 'runtime'
        runtime.mkdir()
        for name in ('temperature.tar', 'services.tar', 'stats.tar'):
            (runtime / name).write_bytes(b'fixture')
        for held in (False, True):
            candidate = dict(status='review' if held else 'approved', launch_hold=held,
                             mainnet_approved=not held)
            for arch, machine in a.packet.ARCHES.items():
                base = self.stage / (arch + '-review')
                files = {}
                for binary in ('v7-wallet', 'v7-checkpoint', 'v7-miner', 'v7-node', 'v7-explorer'):
                    (base / binary).write_bytes(b'\x7fELF\x02\x01' + bytes(12) + machine.to_bytes(2, 'little'))
                    files[binary] = a.packet.digest(base / binary)
                (base / 'candidate.json').write_text(json.dumps(dict(architecture=arch, files=files,
                    build_source_sha256=a.packet.digest(self.build),
                    revision='1'*40, network=candidate, mainnet_approved=not held, purpose='fixture')))
            if held:
                (self.stage / 'build-source.tar.gz').unlink()
                (self.stage / 'provenance.json').unlink()
            self.inventory()
            with patch.object(a.packet, 'image_metadata', return_value={}), \
                 patch.object(a.packet, 'runtime_inventory', return_value=dict(temp='test', stats='test')):
                result = a.packet.inspect(self.stage, candidate, self.root)
                self.assertIs(result['provenance_verified'], not held)
                if held:
                    with self.assertRaisesRegex(ValueError, 'missing verified assembly provenance'):
                        a.packet.verify_artifacts(candidate, {}, result)

    def test_new_outer_inventory_does_not_attest_to_false_provenance(self):
        self.seal()
        a.verify_provenance(self.stage, self.inventory(), self.root)
        path = self.stage / 'provenance.json'
        actual = json.loads(path.read_bytes())
        for key in actual:
            path.write_text(json.dumps(actual | {key:'wrong'}))
            self.inventory()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'inconsistent assembly provenance'):
                a.packet.inspect(self.stage, {'status':'approved'}, self.root)

    def test_missing_release_components_and_stale_nested_hashes(self):
        self.seal()
        for name in ('build-source.tar.gz', 'provenance.json', 'companion/apache/robots.txt',
                     'monitor/capacity.py', 'site/held-recovery/index.html'):
            path = self.stage / name
            data = path.read_bytes()
            path.unlink()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'missing required'):
                a.verify_provenance(self.stage, self.inventory(), self.root)
            path.write_bytes(data)
        for name in ('monitor/capacity.py', 'site/after-verification/index.html'):
            path = self.stage / name
            path.write_text('changed')
            with self.assertRaisesRegex(ValueError, 'component inventory'):
                a.verify_provenance(self.stage, self.inventory(), self.root)
            path.write_text('fixture')
        (self.stage / 'companion/apache/httpd.conf').write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'empty required'):
            a.verify_provenance(self.stage, self.inventory(), self.root)

    def test_unsafe_or_private_contents(self):
        for name in ('../escape','/absolute','src/AGENTS.md','CLAUDE.md','x.key',
                     'site/.env.production', 'runtime/keys/id_ecdsa', 'runtime/credentials.json',
                     'site/.env.local', 'companion/RECORDS/packet.json', 'x.key/data', 'X:bad',
                     'records/relay.report', 'keys/.env', 'x\ny', 'decision.json.sig'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                a.safe_name(Path(name))
        (self.stage / 'runtime').mkdir(exist_ok=True)
        link = self.stage / 'runtime' / 'link'
        link.hardlink_to(self.build)
        with self.assertRaisesRegex(ValueError, 'hard-linked stage'):
            a.collect(self.stage)
        link.unlink()
        link.symlink_to(self.build)
        with self.assertRaises(ValueError):
            a.collect(self.stage)

    def test_held_and_incomplete_inputs_leave_nothing(self):
        name = 'release/mainnet-v7.json'
        manifest = self.root / name
        held = dict(json.loads(self.sources[name]), launch_hold=True)
        manifest.write_text(json.dumps(held))
        with self.assertRaisesRegex(ValueError, 'held or unapproved'):
            a.prepare(self.stage, self.build, self.out, self.root)
        self.assertFalse(self.out.exists())
        manifest.write_bytes(self.sources[name])
        with self.assertRaises((ValueError, KeyError)):
            a.prepare(self.stage, self.build, self.out, self.root)
        self.assertFalse(self.out.exists())

    def test_assembly_does_not_sign_and_refuses_extra_blockers(self):
        def inspect(work, network, root):
            sha, files = a.packet.inventory(work)
            self.assertIn('provenance.json', files)
            self.assertIn('build-source.tar.gz', files)
            return dict(packet_sha256=sha, files=len(files))
        pending = [a.check.PENDING_PACKET, a.check.PENDING_POLICY]
        with patch.object(a.packet, 'inspect', side_effect=inspect), \
             patch.object(a.packet, 'verify_artifacts') as verify, \
             patch.object(a.check, 'report') as check:
            check.return_value = {'blockers': pending + ['unqualified miner']}
            with self.assertRaisesRegex(ValueError, 'unqualified miner'):
                a.prepare(self.stage, self.build, self.out, self.root)
            self.assertFalse(self.out.exists())
            check.return_value = {'blockers':pending}
            result = a.prepare(self.stage, self.build, self.out, self.root)
            self.assertEqual(result['status'], 'UNSIGNED_REQUIRES_OPERATOR_REVIEW')
            self.assertEqual(a.packet.inventory(self.out)[0], result['packet_sha256'])
            self.assertEqual(verify.call_count, 2)
            self.assertFalse((self.out / 'decision.json').exists())
            with self.assertRaisesRegex(ValueError, 'new private output'):
                a.prepare(self.stage, self.build, self.out, self.root)
