"""Offline packet fixtures. No credentials, Docker or real operator records."""
from datetime import datetime, timezone
import hashlib
import io
import json
import tarfile
from pathlib import Path
import tempfile
import shutil
import subprocess
import unittest
from unittest.mock import patch

from tools import mainnet_packet as packet
from tools import mainnet_release_check as release


class Inventory(unittest.TestCase):
    def test_source_missing_changed_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(packet, 'SOURCE_CHECKS', ('fixture',)):
            base = Path(tmp)
            archive = base / 'source.tar.gz'
            source = base / 'fixture'
            source.write_text('new')
            with tarfile.open(archive, 'w:gz') as handle:
                handle.add(source, arcname='fixture')
            self.assertEqual(packet.source_differences(archive, base), [])
            source.write_text('old')
            self.assertEqual(packet.source_differences(archive, base), ['fixture'])
            with tarfile.open(archive, 'w:gz') as handle:
                handle.add(source, arcname='elsewhere')
            self.assertEqual(packet.source_differences(archive, base), ['fixture'])
            with tarfile.open(archive, 'w:gz') as handle:
                for name in ('fixture', './fixture'):
                    handle.add(source, arcname=name)
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                packet.source_differences(archive, base)

    def test_inventory_exact_membership_and_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data = base / 'data'
            data.write_bytes(b'sample')
            entry = packet.digest(data) + '  ./data\n'
            sums = base / 'SHA256SUMS'
            sums.write_text(entry)
            self.assertEqual(packet.inventory(base), (packet.digest(sums), {'data': packet.digest(data)}))
            for bad in (entry*2, entry.replace('./data', '../data'), '', 'bad  ./data\n'):
                sums.write_text(bad)
                with self.assertRaises(ValueError):
                    packet.inventory(base)
            sums.write_text(entry)
            data.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                packet.inventory(base)
            data.unlink()
            data.symlink_to(sums)
            with self.assertRaisesRegex(ValueError, 'linked'):
                packet.inventory(base)

    def test_image_config_and_executable_are_bound_to_the_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'images.tar'
            info = dict(images={}, files={}, revision='1'*40, network={'chain_id':'fixture'})

            def add(archive, name, raw, mode=0o644):
                entry = tarfile.TarInfo(name)
                entry.mode, entry.size = mode, len(raw)
                archive.addfile(entry, io.BytesIO(raw))

            def build(mine):
                def blob(value):
                    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
                    pin = hashlib.sha256(raw).hexdigest()
                    add(tar, 'blobs/sha256/' + pin, raw)
                    return dict(size=len(raw), digest='sha256:' + pin)

                refs = []
                with tarfile.open(path, 'w') as tar:
                    for role, (binary, entry) in packet.ROLES.items():
                        content = binary.encode()
                        info['files'][binary] = hashlib.sha256(content).hexdigest()
                        buf = io.BytesIO()
                        with tarfile.open(fileobj=buf, mode='w') as layer:
                            add(layer, entry, content, 0o755)
                        config = dict(Labels={'org.constella.chain':'fixture', 'org.constella.role':role,
                                              'org.constella.profile':'mainnet-v7-candidate',
                                              'org.constella.release-approved':'false',
                                              'org.opencontainers.image.revision':info['revision']},
                                      Entrypoint=['/'+entry], Env=['CONSTELLA_MINE='+mine])
                        desc = blob(dict(config=blob(dict(config=config, os='linux', architecture='amd64')),
                                         layers=[blob(buf.getvalue())]))
                        info['images'][role] = dict(id=desc['digest'], binary=binary)
                        refs.append(desc)
                    add(tar, 'index.json', json.dumps(dict(manifests=refs)).encode())

            build('0')
            actual = packet.image_metadata(path, 'amd64', info)
            self.assertTrue(all(r['approval_label']=='false' for r in actual.values()))
            with self.assertRaisesRegex(ValueError, 'descriptor'):
                packet.image_metadata(path, 'arm64', info)
            info['files']['v7-node'] = 'a'*64
            with self.assertRaisesRegex(ValueError, 'executable'):
                packet.image_metadata(path, 'amd64', info)
            build('1')
            with self.assertRaisesRegex(ValueError, 'mining off'):
                packet.image_metadata(path, 'amd64', info)

    def test_missing_packet_and_indexes_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with patch.object(release, 'retained_review', return_value={}), \
                    patch.object(release, 'rehearsal', return_value={}):
                for args in (dict(packet_dir=directory), dict(records=directory),
                             dict(allowed_signers=directory)):
                    report = release.report(**args)
                    self.assertFalse(report['decision_consistent'])
                    self.assertEqual(report['status'], 'NO_GO')
                    self.assertTrue(any('verification failed' in b for b in report['blockers']))


class Decision(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.now = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
        self.when = '2026-01-02T10:00:00Z'
        self.miner = dict(node_image='sha256:'+'c'*64, temperature_image='sha256:'+'b'*64,
                          sensor_name='fixture', cap_celsius=65, checkpoint_sha256='a'*64,
                          payout_public_key='f'*64)
        self.network = dict(chain_id='synthetic', genesis_id='1'*64, status='approved', launch_hold=False,
                            mainnet_approved=True, network_frozen=True, first_miner_payout='f'*64,
                            qualified_miners={'TON618': self.miner}, first_miner='TON618',
                            first_miner_public_relay=False, bootstrap=['a.example:7045','b.example:7045'])
        self.roadmap = dict(network_frozen=True, mainnet_approved=True, mainnet_policy=packet.POLICY)
        self.build = dict(images={role:dict(id=self.miner['node_image'], profile='mainnet-v7',
                          approval_label='true') for role in packet.ROLES},
                          approved=True, purpose='mainnet-v7', checkpoint_sha256='a'*64)
        self.info = dict(packet_sha256='e'*64, provenance_verified=True, source_differences=[],
                         builds={arch:self.build for arch in packet.ARCHES},
                         temperature_image=self.miner['temperature_image'])
        (self.base / 'release').mkdir()
        self.decision = dict(operator='Craig', decision='approve', packet_sha256=self.info['packet_sha256'],
                             storage_policy=packet.POLICY, decided_utc=self.when,
                             window_start_utc='2026-01-02T11:00:00Z', window_end_utc='2026-01-02T13:00:00Z',
                             records_sha256={}, manifest_sha256=self.write('release/mainnet-v7', self.network),
                             roadmap_sha256=self.write('release/storage-roadmap', self.roadmap))
        for name in packet.evidence.FIELDS:
            report = self.base / (name + '.report')
            report.write_text('test data ' + name)
            record = packet.evidence.template(name, self.network)
            record.update(packet_sha256=self.info['packet_sha256'], operator='test',
                          measured_utc=self.when, report_sha256=packet.digest(report))
            if name == 'relay':
                for i, path in enumerate(record['paths']):
                    path.update(failure_domain=str(i), public_ips=[['8.8.8.8','1.1.1.1'][i]],
                                external_tcp=True, blank_sync_alone=True, height=0,
                                tip=self.network['genesis_id'], ledger_sha256='a'*64)
            elif name == 'fleet':
                record.update(payout_public_key='f'*64, duty_percent=25)
            elif name == 'restore':
                record.update(backup_host='a', restore_host='b', source_checkpoint='a'*64,
                              restored_checkpoint='a'*64, source_rows_sha256='c'*64, restored_rows_sha256='c'*64)
            elif name == 'alerts':
                record.update(dict.fromkeys(packet.evidence.FIELDS[name].split()[:-1], self.when))
            elif name == 'capacity':
                record.update(native_architectures=list(packet.ARCHES), mixed_load_seconds=100,
                              free_after_restore_bytes=30*2**30, oom_events=0, api_p95_ms=30,
                              api_p99_ms=45, restart_agreement_s=35, measured_s=dict.fromkeys(packet.evidence.TIMINGS,1),
                              limits_s=dict.fromkeys(packet.evidence.TIMINGS,2))
            for k in record:
                if record[k] is None:
                    record[k] = True
            self.decision['records_sha256'][name] = self.write(name, record)

    def write(self, name, value):
        path = self.base / (name + '.json')
        path.write_text(json.dumps(value))
        return packet.digest(path)

    def verify(self, **changes):
        with patch.object(packet, 'signed_decision', return_value=self.decision | changes):
            return packet.verify_decision(self.base, self.network, self.roadmap, self.info, self.base, None, self.now)

    def test_each_record_checked_before_decision(self):
        def results():
            return packet.record_status(self.base, self.network, self.info['packet_sha256'], self.now)
        self.assertTrue(all(s.startswith('consistent,') for s in results().values()))
        (self.base / 'capacity.report').write_bytes(b'altered')
        (self.base / 'restore.json').unlink()
        self.assertEqual({k for k, v in results().items() if v.startswith('missing')}, {'restore', 'capacity'})

    def test_bindings_and_window(self):
        self.assertEqual(self.verify(), self.decision)
        for edit in (dict(operator='other'), dict(decision='hold'), dict(storage_policy='other'),
                     dict(roadmap_sha256='0'*64), dict(manifest_sha256='9'*64), dict(packet_sha256='a'*64),
                     dict(window_end_utc='2026-01-02T12:00:00Z'), dict(records_sha256={}),
                     dict(records_sha256=dict.fromkeys(packet.evidence.FIELDS)),
                     dict(decided_utc='2026-01-02T12:00:01Z')):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.verify(**edit)
        with self.assertRaises(ValueError):
            packet.signed_decision(self.base, self.base / 'untrusted')

    @unittest.skipUnless(shutil.which('ssh-keygen'), 'OpenSSH unavailable')
    def test_detached_signature_requires_correct_message_and_signer(self):
        # Disposable test key and a non-approval message. Never consult a user key or agent.
        records = self.base / 'private'
        records.mkdir()
        key = self.base / 'test-key'
        subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(key)], check=True)
        allowed = self.base / 'signers'
        public = key.with_suffix('.pub').read_text()
        allowed.write_text('Craig ' + public)
        path = records / 'decision.json'
        path.write_text('{"decision":"hold"}')
        subprocess.run(['ssh-keygen','-q','-Y','sign','-n','constella-mainnet-v7','-f',str(key),str(path)],
                       check=True, env={'PATH':'/usr/bin:/bin'})
        self.assertEqual(packet.signed_decision(records, allowed), {'decision':'hold'})
        allowed.write_text('other ' + public)
        with self.assertRaisesRegex(ValueError, 'signature'):
            packet.signed_decision(records, allowed)
        allowed.write_text('Craig ' + public)
        path.write_text('{"decision":"changed"}')
        with self.assertRaisesRegex(ValueError, 'signature'):
            packet.signed_decision(records, allowed)

    def test_changed_record_and_changed_report(self):
        for name in packet.evidence.FIELDS:
            for suffix in ('.json', '.report'):
                path = self.base / (name + suffix)
                original = path.read_bytes()
                path.write_bytes(original + b' ')
                with self.subTest(name=name, suffix=suffix), self.assertRaises(ValueError):
                    self.verify()
                path.write_bytes(original)

    def test_review_images_miner_mismatch_and_hold_rejected(self):
        for obj, edit in ((self.info, {'provenance_verified':False}),
                          (self.info, {'source_differences':['src/ledger_disk.inc']}),
                          (self.build, {'approved':False}), (self.build, {'purpose':'isolated integration tests'}),
                          (self.build['images']['miner'], {'approval_label':'false'}),
                          (self.build['images']['validator'], {'profile':'mainnet-v7-candidate'}),
                          (self.network, {'launch_hold':True}), (self.roadmap, {'network_frozen':False}),
                          (self.miner, {'node_image':'sha256:'+'a'*64}), (self.miner, {'cap_celsius':91}),
                          (self.miner, {'checkpoint_sha256':'e'*64})):
            with self.subTest(edit=edit), patch.dict(obj, edit), self.assertRaises(ValueError):
                self.verify()
