"""Read-only release diagnostic. Tests never require private packets or a daemon."""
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
        self.assertEqual(set(sources), {'node', 'explorer', 'wallet', 'miner', 'node_image',
                                       'explorer_image', 'node_kit', 'smoke', 'wallet_qualification'})
        self.assertNotIn('disagrees with candidate', self.assess(sources))

    def test_timestamp_only_edit_is_refused(self):
        self.candidate['genesis_time'] = 1798761600
        self.candidate['chain_id'] = 'c3a06d881699acdf'
        problems = self.assess({'node': {'genesis_time': 1795996800}})
        self.assertIn('chain ID disagrees', problems)
        self.assertIn('node disagrees', problems)

    def test_miner_date_constraints_are_visible_even_with_approvals(self):
        profiles = check.profiles(check.ROOT)
        dates = check.activation_evidence(check.ROOT, profiles)
        self.assertEqual(dates['times_utc']['miner_target'], check.TARGET.isoformat())
        self.assertFalse(dates['miner_time_checks_compatible'])
        self.assertFalse(dates['matches_target'])
        for profile in ('miner', 'node', 'explorer'):
            profiles[profile]['genesis_time'] = int(check.TARGET.timestamp())
        self.assertTrue(check.activation_evidence(check.ROOT, profiles)['matches_target'])

    def test_ambiguous_miner_target_fails_closed(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / 'tools').mkdir()
            source = (check.ROOT / 'tools/mainnet-miner.py').read_text()
            (root / 'tools/mainnet-miner.py').write_text(source + '\nLAUNCH_TARGET_UTC = 1\n')
            with self.assertRaisesRegex(ValueError, 'ambiguous'):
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
            (root / 'release/mainnet-candidate.json').write_text('{"status":"held","status":"approved"}')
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
