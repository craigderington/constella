"""The v7 helper must start held even with an old persistent volume."""
import datetime as dt
import json
import hashlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import os
import subprocess
import tempfile
from pathlib import Path

import test_mainnet_miner as baseline
from test_mainnet_miner import ROOT, miner


class JanuaryCommissioning(baseline.LinuxCommissioning):
    def test_operator_midnight_is_independent_of_genesis(self):
        network = self.network
        start = dt.datetime.fromisoformat('2027-01-01T00:00:00-05:00')
        genesis = dt.datetime.fromisoformat('2027-01-01T00:00:00+00:00')
        self.assertTrue(miner.genesis_reached(network, genesis))
        self.assertFalse(miner.release_time_reached(network, genesis))
        self.assertFalse(miner.release_time_reached(network, start - dt.timedelta(microseconds=1)))
        self.assertTrue(miner.release_time_reached(network, start))
        self.assertTrue(miner.release_time_reached(network, start.astimezone(dt.timezone.utc)))
        self.assertFalse(miner.release_time_reached(network, start.replace(tzinfo=None)))
        self.assertFalse(miner.release_time_reached({}, start))
        self.assertFalse(miner.release_time_reached(dict(genesis_time=int(start.timestamp()) + 1), start))

    @classmethod
    def setUpClass(cls):
        cls.network = json.loads((ROOT / 'release/mainnet-v7.json').read_text())
        env = dict(PATH=os.environ['PATH'], HOME=os.environ.get('HOME', '/tmp'),
                   MAINNET_NODE_IMAGE='sha256:' + 'a'*64, MAINNET_TEMP_IMAGE='sha256:' + 'b'*64,
                   MAINNET_MINING_ADDRESS='c'*64, MAINNET_PEERS=','.join(cls.network['bootstrap']),
                   MAINNET_SENSOR_NAME='coretemp')
        cls.config = json.loads(subprocess.check_output([
            'docker', 'compose', '--env-file', '/dev/null', '-f',
            str(ROOT / 'deploy/mainnet/compose.miner-v7.yml'), 'config', '--format', 'json'], env=env))

    def pair(self):
        node, helper = super().pair()
        node['Config']['Labels'].update({'org.constella.chain': self.network['chain_id'],
                                         'org.constella.profile': 'mainnet-v7',
                                         'org.constella.role': 'miner',
                                         'org.constella.release-approved': 'true'})
        helper['State']['Health'] = {'Status': 'healthy'}
        helper['Config']['Entrypoint'] = self.config['services']['temperature']['entrypoint']
        return node, helper

    def test_missing_release_labels_reject_mining(self):
        for label in ('role', 'profile', 'chain', 'release-approved'):
            node, helper = self.pair()
            del node['Config']['Labels']['org.constella.' + label]
            with self.subTest(label=label), self.assertRaises(ValueError):
                miner.check_commissioning(self.config, self.network, node, helper)

    def test_helper_must_be_healthy_and_run_reviewed_entrypoint(self):
        for change in ('unhealthy', 'wrong_entrypoint'):
            node, helper = self.pair()
            if change == 'unhealthy':
                helper['State']['Health']['Status'] = 'unhealthy'
            else:
                helper['Config']['Entrypoint'] = ['/bin/sh', '/temperature.sh']
            with self.subTest(change=change), self.assertRaises(ValueError):
                miner.check_commissioning(self.config, self.network, node, helper)

    def test_helper_restart_revokes_prior_link_before_sampling(self):
        services = self.config['services']
        self.assertEqual(services['node']['environment']['CONSTELLA_CHAIN_ID'], self.network['chain_id'])
        self.assertEqual(services['node']['depends_on']['temperature']['condition'], 'service_healthy')
        entry = services['temperature']['entrypoint']
        self.assertEqual(entry[:2], ['/bin/sh', '-ec'])
        setup, separator, rest = entry[2].partition('exec /bin/sh /temperature.sh')
        self.assertTrue(separator and not rest.strip())
        for mode in ('absent', 'valid', 'dangling', 'regular'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                target = root / 'cpu_millidegrees'
                alias = root / 'mining_cpu_millidegrees'
                if mode == 'valid':
                    target.write_text('fixture')
                if mode in ('valid', 'dangling'):
                    alias.symlink_to(target.name)
                if mode == 'regular':
                    alias.write_text('unexpected')
                script = setup.replace('/thermal/', './').replace('/tmp/hold-initialized', './hold-initialized')
                self.assertNotIn('/thermal/', script)
                run = subprocess.run([*entry[:2], script], cwd=tmp)
                self.assertEqual(run.returncode == 0, mode != 'regular')
                self.assertEqual((root / 'hold-initialized').is_file(), mode != 'regular')
                self.assertFalse(alias.is_symlink())
                self.assertEqual(alias.exists(), mode == 'regular')
                if mode == 'valid':
                    self.assertEqual(target.read_text(), 'fixture')

    def test_host_artifacts_bound_to_independent_packet(self):
        node, helper = self.pair()
        record = dict(payout_public_key='c'*64, node_image=node['Image'],
                      temperature_image=helper['Image'], sensor_name='coretemp',
                      cap_celsius=80, checkpoint_sha256='d'*64)
        policy = self.network | dict(first_miner_payout='c'*64, qualified_miners={'TON618': record})
        self.assertEqual(miner.qualified_pair(policy, 'ton618.local', node, helper), 'd'*64)
        for key, value in [('node_image', 'sha256:'+'1'*64), ('temperature_image', None),
                           ('sensor_name', 'other'), ('cap_celsius', 81), ('cap_celsius', 80.0),
                           ('payout_public_key', 'f'*64), ('checkpoint_sha256', '0'*64)]:
            changed = policy | {'qualified_miners': {'TON618': record | {key: value}}}
            with self.subTest(field=key), self.assertRaises(ValueError):
                miner.qualified_pair(changed, 'TON618', node, helper)
        for packet, host in [(self.network, 'TON618'), (policy, 'wolf359'),
                             (policy | dict(first_miner_payout=None), 'TON618')]:
            with self.assertRaises(ValueError):
                miner.qualified_pair(packet, host, node, helper)

    def test_checkpoint_client_must_match_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'client'
            path.write_text("""#!/bin/sh
test "$1" = 127.0.0.1:7045 || exit 1
printf '{"requested":"%s"}' "$2"
""")
            path.chmod(0o700)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(miner.read_checkpoint(path, digest, 'c'*64), {'requested': 'c'*64})
            link = Path(tmp) / 'other'
            link.symlink_to(path)
            with self.assertRaises(OSError):
                miner.read_checkpoint(link, digest, 'c'*64)
            path.write_text("""#!/bin/sh
echo '{"height":0,"height":1}'
""")
            with self.assertRaisesRegex(ValueError, 'wrong checkpoint client'):
                miner.read_checkpoint(path, digest, 'c'*64)
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                miner.read_checkpoint(path, hashlib.sha256(path.read_bytes()).hexdigest(), 'c'*64)


class SignedWindow(unittest.TestCase):
    """Simulated inputs only. Do not load a key, run Docker, or create an alias."""

    def setUp(self):
        self.floor = miner.MINING_NOT_BEFORE_UTC
        self.now = dt.datetime.fromtimestamp(self.floor, dt.timezone.utc)
        self.manifest = b'synthetic verifier input'
        self.network = dict(genesis_time=miner.LAUNCH_TARGET_UTC)
        self.args = SimpleNamespace(packet_dir=Path('example-packet'), records=Path('example-records'),
                                    allowed_signers=Path('independent-public-list'))
        self.decision = dict(manifest_sha256=hashlib.sha256(self.manifest).hexdigest(),
                             decided_utc='2027-01-01T04:00:00Z', window_start_utc='2027-01-01T04:45:00Z',
                             window_end_utc='2027-01-01T05:01:00Z')

    def verify(self, decision, when=None, error=None, blocked=False):
        # Keep verification mocked at its public boundary. No change to the
        # real manifest pin, launch hold, approved state, keys or reports.
        with patch.object(sys, 'path', [str(ROOT / 'tools'), *sys.path]):
            import mainnet_packet as packet
            import mainnet_release_check as check

            def assessment(network, roadmap, sources, blockers, *, decision_verified):
                self.assertTrue(decision_verified)
                if blocked:
                    blockers.append('M7 pending')

            with (patch.object(packet, 'inspect', return_value={}),
                  patch.object(packet, 'verify_decision', return_value=decision, side_effect=error) as verify,
                  patch.object(check, 'assess', side_effect=assessment),
                  patch.object(check, 'profiles', return_value={}),
                  patch.object(miner, 'dt') as clock):
                clock.datetime.now.return_value = when or self.now
                result = miner.release_window(self.args, self.network, self.manifest)
                verify.assert_called_once()
                return result

    def test_signed_times_and_operating_floor(self):
        record, start, end = self.verify(self.decision)
        self.assertIs(record, self.decision)
        self.assertEqual((start, end), (self.floor, self.floor + 60))
        miner.require_window(start, end, self.now)
        miner.require_window(start, end, self.now + dt.timedelta(seconds=59, microseconds=999999))
        for clock in (self.now.replace(tzinfo=None), self.now - dt.timedelta(microseconds=1),
                      self.now + dt.timedelta(seconds=60), self.now + dt.timedelta(hours=1)):
            with self.subTest(clock=clock), self.assertRaisesRegex(ValueError, 'window'):
                miner.require_window(start, end, clock)

    def test_later_start_decision_and_fractional_bounds_round_inward(self):
        for key in ('window_start_utc', 'decided_utc'):
            record = self.decision | {key: '2027-01-01T05:00:02.100Z',
                                      'window_end_utc': '2027-01-01T05:00:06.900Z'}
            with self.assertRaisesRegex(ValueError, 'window'):
                self.verify(record, self.now + dt.timedelta(seconds=2, microseconds=990000))
            self.assertEqual(self.verify(record, self.now + dt.timedelta(seconds=3))[1:],
                             (self.floor + 3, self.floor + 6))
            with self.assertRaisesRegex(ValueError, 'window'):
                self.verify(record, self.now + dt.timedelta(seconds=6))

    def test_refuse_invalid_binding_and_closed_windows(self):
        for decision in (None, self.decision | dict(manifest_sha256='0'*64),
                         self.decision | dict(window_end_utc='2027-01-01T05:00:00Z'),
                         self.decision | dict(window_start_utc='2027-01-01T05:05:00Z'),
                         self.decision | dict(window_start_utc='2027-01-01T05:00:00.0000001Z'),
                         self.decision | dict(window_end_utc='2027-01-01T05:00:00')):
            with self.subTest(decision=decision), self.assertRaises(ValueError):
                self.verify(decision)
        with self.assertRaisesRegex(ValueError, 'signature'):
            self.verify(None, error=ValueError('invalid operator signature'))
        with self.assertRaisesRegex(ValueError, 'M7'):
            self.verify(self.decision, blocked=True)

    def test_real_verifier_rejects_unqualified_packet_before_signature(self):
        with patch.object(sys, 'path', [str(ROOT / 'tools'), *sys.path]):
            import mainnet_packet as packet
            with (patch.object(packet, 'inspect', return_value={}),
                  patch.object(packet, 'signed_decision', side_effect=AssertionError('unexpected signature')),
                  self.assertRaisesRegex(ValueError, 'provenance')):
                miner.release_window(self.args, self.network, self.manifest)

    def test_missing_inputs_and_packet_supplied_trust_refused(self):
        for name in vars(self.args):
            with self.subTest(name=name), patch.object(self.args, name, None), self.assertRaises(ValueError):
                miner.release_window(self.args, self.network, self.manifest)
        self.args.allowed_signers = self.args.packet_dir / 'signers'
        with self.assertRaisesRegex(ValueError, 'signer trust'):
            miner.release_window(self.args, self.network, self.manifest)

    def test_helper_rechecks_clock_even_if_host_preflight_passed(self):
        start, end = self.floor, self.floor + 5
        miner.require_window(start, end, self.now)
        # Execute only the numeric guard and a marker using shell builtins.
        script = 'date() { echo "$fake"; }; ' + miner.helper_time_guard(start, end) + 'echo marker'
        for reading, expected in [(start - 1, False), (start, True), (end - 1, True), (end, False),
                                  (end + 1, False), ('missing', False), ('', False)]:
            with self.subTest(reading=reading):
                result = subprocess.run(['/bin/sh', '-eu', '-c', script], env={'fake':str(reading)},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, expected)
                self.assertEqual(result.stdout.strip(), 'marker' if expected else '')

    def test_emergency_hold_never_requests_a_decision(self):
        for project, name in [(miner.REVIEW_PROJECT, 'mainnet-v7'), (miner.PROJECT, 'mainnet-candidate')]:
            image = 'sha256:' + 'a'*64
            args = ['miner', 'hold', '--manifest', str(ROOT / 'release' / (name + '.json')),
                    '--env-file', '/nonexistent', '--expected-image', image]
            config = dict(services=dict(node={}, temperature={}))
            node = dict(Image=image, State=dict(Running=True, OOMKilled=False),
                        Config=dict(Labels={'com.docker.compose.project': project},
                                    Env=['CONSTELLA_MINE=1', 'CONSTELLA_ADDR='+'a'*64,
                                         'CONSTELLA_TEMP_FILE=/thermal/mining_cpu_millidegrees']))
            with (self.subTest(project=project), patch.object(sys, 'argv', args),
                  patch.object(miner, 'release_window', side_effect=AssertionError('unexpected release')),
                  patch.object(subprocess, 'check_output',
                               side_effect=[json.dumps(config), 'node', json.dumps([node]), '']) as mock,
                  patch('builtins.print')):
                miner.main()
                self.assertEqual(mock.call_args.args[0][-3:], ['rm','-f','/thermal/mining_cpu_millidegrees'])
