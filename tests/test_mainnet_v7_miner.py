"""The v7 helper must start held even with an old persistent volume."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

import test_mainnet_miner as baseline
from test_mainnet_miner import ROOT, miner


class JanuaryCommissioning(baseline.LinuxCommissioning):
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
        helper['State']['Health'] = {'Status': 'healthy'}
        helper['Config']['Entrypoint'] = self.config['services']['temperature']['entrypoint']
        return node, helper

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
        import hashlib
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
