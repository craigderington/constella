"""Read-only release diagnostic. Tests never require private packets or a daemon."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import mainnet_release_check as check


class ReleaseCheck(unittest.TestCase):
    def setUp(self):
        self.candidate = check.read(check.ROOT / 'release/mainnet-candidate.json')
        self.roadmap = check.read(check.ROOT / 'release/storage-roadmap.json')

    def assess(self, sources=None):
        blockers = []
        check.assess(self.candidate, self.roadmap, sources or {}, blockers)
        return '\n'.join(blockers)

    def test_profiles_and_identity_vectors(self):
        self.assertEqual(check.chain_id(5, 6, 384, 1795996800), 'c3a06d881699acdf')
        self.assertEqual(check.chain_id(5, 6, 384, 1798761600), '6eb22e34e13a3a2f')
        sources = check.profiles(check.ROOT)
        self.assertEqual(set(sources), {'node', 'explorer', 'wallet', 'node_image',
                                       'explorer_image', 'node_kit', 'smoke', 'wallet_qualification'})
        self.assertNotIn('disagrees with candidate', self.assess(sources))

    def test_extracted_kit_must_match_exact_pinned_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp)
            payload = kit / 'node'
            payload.write_bytes(b'original')
            digest = hashlib.sha256(payload.read_bytes()).hexdigest()
            manifest = kit / 'manifest.json'
            manifest.write_text(json.dumps({'files': {'node': digest}}))
            pin = hashlib.sha256(manifest.read_bytes()).hexdigest()
            sums = kit / 'SHA256SUMS'
            sums.write_text(f'{pin}  manifest.json\n{digest}  node\n')
            check.verify_unpacked(kit, pin)
            sums.write_text('')
            with self.assertRaisesRegex(ValueError, 'checksum list'):
                check.verify_unpacked(kit, pin)
            payload.write_bytes(b'modified')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                check.verify_unpacked(kit, pin)
            payload.rename(kit / 'extra')
            with self.assertRaisesRegex(ValueError, 'inventory mismatch'):
                check.verify_unpacked(kit, pin)
            payload.symlink_to(kit / 'extra')
            with self.assertRaisesRegex(ValueError, 'unsafe'):
                check.verify_unpacked(kit, pin)

    def test_timestamp_only_edit_is_refused(self):
        self.candidate['genesis_time'] = 1798761600
        self.candidate['chain_id'] = 'c3a06d881699acdf'
        problems = self.assess({'node': {'genesis_time': 1795996800}})
        self.assertIn('chain ID disagrees', problems)
        self.assertIn('node disagrees', problems)

    def test_full_genesis_and_wire_parameters_are_checked(self):
        self.assertEqual(check.genesis_id(5, 384, 1798761600, 6),
                         'b171ab8ed89f0a6af5222e30522067680a72d021875ff748f61c14e6634a0510')
        sources = check.profiles(check.ROOT)
        for field, value in [('marker', 7), ('wire_magic', '52355443'), ('share_k', 5)]:
            with self.subTest(field=field), patch.dict(self.candidate, {field: value}):
                problems = self.assess(sources)
                self.assertIn('node disagrees', problems)
                self.assertIn('explorer disagrees', problems)
        with patch.dict(self.candidate, genesis_id='aa' * 32):
            self.assertIn('genesis ID disagrees', self.assess())

    def test_bootstrap_count_is_per_host_not_per_string_or_port(self):
        self.assertIn('two distinct bootstrap', self.assess())
        self.candidate['bootstrap'] = ['ONE.example:7045', 'one.example.:7046']
        self.assertIn('two distinct bootstrap', self.assess())
        self.candidate['bootstrap'] = ['one.example:7045', 'two.example:7045']
        self.assertNotIn('bootstrap', self.assess())
        for bad in ('localhost:7045', '127.0.0.1:7045', 'two.example:0', 'two.example:65536',
                    'two.example:7045\n', 'not-a-host', 'peer.invalid:7045'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check.bootstrap_hosts(['one.example:7045', bad])

    def test_activation_requires_new_protocol_and_explicit_decisions(self):
        self.assertIn('network-wide earliest-start', self.assess())
        self.candidate.update(status='approved', launch_hold=None)
        self.assertIn('Candidate is held', self.assess())
        self.roadmap['cutover_requirements']['first_miner_public_relay'] = True
        self.assertIn('requirements changed', self.assess())
        del self.roadmap['mainnet_policy']
        self.assertIn('storage policy', self.assess())

    def test_single_target_for_current_profile_and_legacy_drift(self):
        self.candidate = check.read(check.ROOT / 'release/mainnet-v7.json')
        profiles = check.profiles(check.ROOT, current=True)
        self.assertEqual(set(profiles), {'node', 'miner', 'explorer', 'wallet'})
        self.assertNotIn('disagrees', self.assess(profiles))
        dates = check.activation_evidence(check.ROOT, profiles)
        self.assertEqual(dates['mining_not_before_utc'], '2027-01-01T05:00:00+00:00')
        self.assertTrue(dates['miner_time_checks_compatible'])
        self.assertTrue(dates['matches_target'])
        self.assertEqual(set(dates['times_utc'].values()), {check.TARGET.isoformat()})
        for profile in ('miner', 'node', 'explorer'):
            with patch.dict(profiles[profile], genesis_time=1795996800):
                self.assertFalse(check.activation_evidence(check.ROOT, profiles)['matches_target'])
                self.assertIn(profile + ' disagrees', self.assess(profiles))
        self.assertFalse(check.activation_evidence(check.ROOT, check.profiles(check.ROOT))['matches_target'])

    def test_v7_rejects_fixture_or_changed_activation(self):
        self.candidate = check.read(check.ROOT / 'release/mainnet-v7.json')
        self.assertEqual(self.candidate['chain_id'], check.chain_id(7, 6, 384, 1798761600))
        self.assertEqual(self.candidate['genesis_id'], check.genesis_id(7, 384, 1798761600, 9))
        for key, value in [('minimum_share_time', 1798761599), ('minimum_live_arrival_time', 0),
                           ('genesis_time', 1798761600.0), ('marker', 10), ('activation', 'local'),
                           ('share_size', 124), ('first_miner_public_relay', 0), ('go_tags', 'protocolv7,fixturev7')]:
            with self.subTest(field=key), patch.dict(self.candidate, {key: value}):
                self.assertIn('January profile mismatch: ' + key, self.assess())

    def test_ambiguous_miner_target_fails_closed(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / 'tools').mkdir()
            source = (check.ROOT / 'tools/mainnet-miner.py').read_text()
            (root / 'tools/mainnet-miner.py').write_text(source + '\nLAUNCH_TARGET_UTC = 1\n')
            with self.assertRaisesRegex(ValueError, 'ambiguous'):
                check.activation_evidence(root, check.profiles(check.ROOT))
            for changed in (source.replace('1798779600', '1798761600'),
                            source.replace('MINING_NOT_BEFORE_UTC', 'DISABLED'),
                            source + '\nMINING_NOT_BEFORE_UTC = 1798779600\n'):
                (root / 'tools/mainnet-miner.py').write_text(changed)
                with self.assertRaisesRegex(ValueError, 'operating window'):
                    check.activation_evidence(root, check.profiles(check.ROOT))

    def test_freeze_and_approval_require_boolean_values(self):
        self.candidate.update(network_frozen=1, mainnet_approved=True)
        self.roadmap.update(network_frozen=True, mainnet_approved='true')
        self.assertIn('Candidate lacks freeze', self.assess())
        self.assertIn('Roadmap lacks freeze', self.assess())

    def test_offline_m6_identity_cannot_be_promoted(self):
        self.candidate.update(network_frozen=True, mainnet_approved=True,
                              status='approved', launch_hold=False, qa_only=False)
        for field, value in (('chain_id', '36f50d32d358c7c1'),
                             ('genesis_id', '4dd630a479d6cc512cd155644ac61fdc9e0c931aeb6bdaefa2e4a502efc063eb')):
            with self.subTest(field=field), patch.dict(self.candidate, {field: value}):
                self.assertIn('M6 development chain or genesis is ineligible.', self.assess())

    def test_missing_or_duplicate_milestones(self):
        self.roadmap['milestones'] = [{'id': n, 'status': 'passed'} for n in (6, 6, 8)]
        problems = self.assess()
        self.assertIn('M6 missing or duplicate', problems)
        self.assertIn('M7 missing or duplicate', problems)

    def test_rehearsal_identity_stays_ineligible_even_with_flags_changed(self):
        self.candidate.update(genesis_time=1798761600, chain_id='6eb22e34e13a3a2f',
                              network_frozen=True, mainnet_approved=True, status='approved',
                              launch_hold=False)
        with patch.object(check, 'read', side_effect=[self.candidate, self.roadmap]), \
                patch.object(check, 'retained_review', return_value={'chain_id': 'c3a06d881699acdf'}), \
                patch.object(check, 'rehearsal', return_value={'chain_id': '6eb22e34e13a3a2f'}):
            report = check.report()
        self.assertEqual(report['status'], 'NO_GO')
        self.assertIn('Candidate still uses the QA-only identity.', report['blockers'])

    def test_missing_evidence_and_duplicate_json_keys_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'release').mkdir()
            (root / 'release/mainnet-v7.json').write_text('{"status":"held","status":"approved"}')
            report = check.report(root)
        self.assertEqual(report['status'], 'NO_GO')
        self.assertIn('duplicate JSON keys', json.dumps(report))
        self.assertTrue(any('review evidence unavailable' in b for b in report['blockers']))

    def test_changed_checksum_list_does_not_authorize_new_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / check.REVIEW).mkdir(parents=True)
            (root / check.REVIEW / 'REVIEW-SHA256SUMS').write_text('invalid')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                check.retained_review(root)


if __name__ == '__main__':
    unittest.main()
