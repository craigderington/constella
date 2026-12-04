"""Mainnet mining gates use synthetic input only; no live sensor or miner."""
import datetime as dt
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('mainnet_miner', ROOT / 'tools/mainnet-miner.py')
miner = importlib.util.module_from_spec(spec); spec.loader.exec_module(miner)


class Gates(unittest.TestCase):
    def checkpoint(self, height=42):
        now = dt.datetime.now(dt.timezone.utc)
        network = json.loads((ROOT / 'release/mainnet-candidate.json').read_text())
        tip = 'ab' * 32 if height else network['genesis_id']
        public = {'meta': {'network': 'mainnet', 'chain_id': network['chain_id'], 'tip': tip, 'height': str(height),
                          'peer': 'true', 'check': 'ok', 'check_count': '1' if height else '0',
                          'check_total': '1' if height else '0', 'updated_at': now.isoformat(), 'check_at': now.isoformat()}}
        local = {'chain_id': network['chain_id'], 'tip': tip, 'height': height,
                 'accounts': {'aa'*32: {'amount':'0','nonce':'0','next':'0'}}}
        return public, local, network, now

    def test_fresh_full_checkpoint(self):
        self.assertTrue(miner.checkpoint_ok(*self.checkpoint()))

    def test_network_tip_partial_stale_and_future_refuse(self):
        for key, value in [('network','testnet'), ('chain_id','743c9132822e62ea'), ('tip','cd'*32),
                           ('check_count','0'), ('peer','false'), ('height','41')]:
            public, local, network, now = self.checkpoint()
            public['meta'][key] = value
            self.assertFalse(miner.checkpoint_ok(public,local,network,now))
        for seconds in (-91, 5):
            public,local,network,now = self.checkpoint()
            public['meta']['check_at'] = (now + dt.timedelta(seconds=seconds)).isoformat()
            self.assertFalse(miner.checkpoint_ok(public,local,network,now))

    def test_genesis_needs_explicit_flag_exact_hash_and_zero_accounts(self):
        args = self.checkpoint(0)
        self.assertFalse(miner.checkpoint_ok(*args))
        self.assertTrue(miner.checkpoint_ok(*args, genesis=True))
        args[1]['accounts']['aa'*32]['amount'] = '1'
        self.assertFalse(miner.checkpoint_ok(*args, genesis=True))

    def test_current_candidate_refuses_release_before_docker(self):
        result = subprocess.run(['python3', str(ROOT / 'tools/mainnet-miner.py'), 'release',
            '--env-file','/nonexistent/never-read.env', '--manifest', str(ROOT / 'release/mainnet-candidate.json'),
            '--expected-image','sha256:'+'a'*64], capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('not approved/frozen',result.stderr)

    def test_retired_candidate_cannot_release_even_with_approval_flags(self):
        network = json.loads((ROOT / 'release/mainnet-candidate.json').read_text())
        network.update(chain_id='e46fea4617869975', mainnet_approved=True, network_frozen=True)
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / 'retired-network.json'
            manifest.write_text(json.dumps(network))
            result = subprocess.run(['python3', str(ROOT / 'tools/mainnet-miner.py'), 'release',
                '--env-file', '/nonexistent/never-read.env', '--manifest', str(manifest),
                '--expected-image', 'sha256:'+'a'*64], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('wrong profile', result.stderr)


if __name__ == '__main__': unittest.main()
