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
