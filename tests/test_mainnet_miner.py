"""Mainnet mining gates use synthetic input only; no live sensor or miner."""
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('mainnet_miner', ROOT / 'tools/mainnet-miner.py')
miner = importlib.util.module_from_spec(spec); spec.loader.exec_module(miner)


class Gates(unittest.TestCase):
    def checkpoint(self, height=42):
        network = json.loads((ROOT / 'release/mainnet-candidate.json').read_text())
        now = dt.datetime.fromtimestamp(network['genesis_time'], dt.timezone.utc)
        tip = 'ab' * 32 if height else network['genesis_id']
        public = {'meta': {'network': 'mainnet', 'chain_id': network['chain_id'], 'tip': tip, 'height': str(height),
                          'peer': 'true', 'check': 'ok', 'check_count': '1' if height else '0',
                          'check_height': str(height), 'check_total': '1' if height else '0',
                          'updated_at': now.isoformat(), 'check_at': now.isoformat()}}
        if not height:
            public['meta'].update(check_height='0', escrow='0', txs='0', sci_paid='0', sci_claims='0', blocks='0')
        local = {'chain_id': network['chain_id'], 'tip': tip, 'height': height,
                 'accounts': {'aa'*32: {'amount':'0','nonce':'0','next':'0'}}}
        return public, local, network, now

    def test_fresh_full_checkpoint(self):
        self.assertTrue(miner.checkpoint_ok(*self.checkpoint()))

    def test_followers_need_exact_full_post_genesis_check(self):
        for height in ('0', '41', '43', 42, None):
            args = self.checkpoint()
            args[0]['meta']['check_height'] = height
            self.assertFalse(miner.checkpoint_ok(*args))
        for count in ('0', '+1', '01', True, 1.5):
            args = self.checkpoint()
            args[0]['meta'].update(check_total=count, check_count=count)
            self.assertFalse(miner.checkpoint_ok(*args))
        args = self.checkpoint()
        args[0]['meta']['tip'] = args[1]['tip'] = args[2]['genesis_id']
        self.assertFalse(miner.checkpoint_ok(*args))
        for value in (None, '-1', str(2**64), True):
            args = self.checkpoint()
            args[1]['accounts']['aa'*32]['nonce'] = value
            self.assertFalse(miner.checkpoint_ok(*args))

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

    def test_bootstrap_only_on_selected_host_with_commissioned_payout(self):
        payout = 'ab' * 32
        policy = dict(first_miner='TON618', first_miner_public_relay=False, first_miner_payout=payout)
        miner.check_first_miner(policy, 'ton618.home', payout)
        for name in ('wolf359', 'ton618-backup', 'relay', ''):
            with self.subTest(name=name), self.assertRaises(ValueError):
                miner.check_first_miner(policy, name, payout)
        for edit in (dict(first_miner='Wolf359'), dict(first_miner_public_relay=True),
                     dict(first_miner_payout='ef' * 32), dict(first_miner_payout=None)):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                miner.check_first_miner(policy | edit, 'TON618', payout)
        with self.assertRaises(ValueError):
            miner.check_first_miner({}, 'TON618', payout)

    def test_genesis_time_boundary_and_fail_closed(self):
        start = dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)
        for delta in (-1, 0, 1):
            public, local, network, _ = self.checkpoint(0)
            now = start + dt.timedelta(seconds=delta)
            network['genesis_time'] = int(start.timestamp())
            public['meta'].update(updated_at=now.isoformat(), check_at=now.isoformat())
            self.assertEqual(miner.checkpoint_ok(public, local, network, now, genesis=True), delta >= 0)
        for invalid in (None, -1, 0, True, '1798761600', 1798761600.0):
            self.assertFalse(miner.genesis_reached({'genesis_time': invalid}, start))
        self.assertFalse(miner.genesis_reached({}, start))

    def test_genesis_requires_real_probe_and_empty_ledger(self):
        self.assertFalse(miner.checkpoint_ok(*self.checkpoint(1), genesis=True))
        for key in ('check_height', 'check_count', 'check_total', 'blocks', 'txs', 'escrow', 'sci_claims', 'sci_paid'):
            args = self.checkpoint(0)
            args[0]['meta'][key] = '1'
            self.assertFalse(miner.checkpoint_ok(*args, genesis=True), key)
        args = self.checkpoint(0)
        args[1]['accounts'] = {}
        self.assertFalse(miner.checkpoint_ok(*args, genesis=True))

    def test_hold_and_future_genesis_refuse_before_docker(self):
        network = json.loads((ROOT / 'release/mainnet-candidate.json').read_text())
        network.update(mainnet_approved=True, network_frozen=True, genesis_time=4102444800)
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / 'synthetic.json'
            for hold, start, message in [('queued', 4102444800, 'launch hold'),
                                         (None, 1798761600, 'launch hold'), ('', 1798761600, 'launch hold'),
                                         (False, 1795996800, 'wrong genesis time for January target'),
                                         (False, 1798761600, 'requalify after any identity change'),
                                         (False, 4102444800, 'genesis time'), (False, 1, 'wrong genesis')]:
                manifest.write_text(json.dumps(dict(network, launch_hold=hold, genesis_time=start)))
                result = subprocess.run(['python3', str(ROOT / 'tools/mainnet-miner.py'), 'release',
                    '--env-file','/nonexistent/never-read.env', '--manifest',str(manifest),
                    '--expected-image','sha256:'+'a'*64], capture_output=True,text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_v7_identity_and_unqualified_pin(self):
        network = json.loads((ROOT / 'release/mainnet-v7.json').read_text())
        miner.check_release_identity(network)
        for k, v in [('genesis_time', 1798761600.0), ('minimum_live_arrival_time', 0),
                     ('minimum_share_time', 1798761599), ('chain_id', 'fc1d8c0f5e9350d7'),
                     ('genesis_id', 'ab'*32), ('activation', 'clock_only')]:
            with self.subTest(field=k), self.assertRaises(ValueError):
                miner.check_release_identity(network | {k: v})
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / 'manufactured.json'
            manifest.write_text(json.dumps(network | dict(network_frozen=True, mainnet_approved=True,
                                                          launch_hold=False, status='approved')))
            run = subprocess.run(['python3', str(ROOT / 'tools/mainnet-miner.py'), 'release',
                '--env-file', '/nonexistent', '--manifest', str(manifest),
                '--expected-image', 'sha256:'+'a'*64], capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('no independently qualified packet pin', run.stderr)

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


class LinuxCommissioning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Compose only renders a local template. No daemon or real .env is needed.
        cls.network = json.loads((ROOT / 'release/mainnet-candidate.json').read_text())
        env = dict(PATH=os.environ['PATH'], HOME=os.environ.get('HOME', '/tmp'),
                   MAINNET_NODE_IMAGE='sha256:' + 'a'*64, MAINNET_TEMP_IMAGE='sha256:' + 'b'*64,
                   MAINNET_MINING_ADDRESS='c'*64, MAINNET_PEERS=','.join(cls.network['bootstrap']),
                   MAINNET_SENSOR_NAME='coretemp')
        cls.config = json.loads(subprocess.check_output([
            'docker', 'compose', '--env-file', '/dev/null', '-f',
            str(ROOT / 'deploy/mainnet/compose.miner.yml'), 'config', '--format', 'json'], env=env))

    def pair(self):
        def container(service):
            spec = self.config['services'][service]
            return {
                'Config': {'Labels': {'com.docker.compose.project': self.config['name'],
                                      'com.docker.compose.service': service},
                           'Env': [k + '=' + v for k, v in spec['environment'].items()]},
                'State': {'Running': True, 'OOMKilled': False}, 'Image': spec['image'],
                'HostConfig': {'NetworkMode': spec.get('network_mode'), 'RestartPolicy': {'Name': spec['restart']},
                               'MemorySwap': int(spec['memswap_limit']),
                               'Memory': int(spec['mem_limit']), 'NanoCpus': int(float(spec['cpus']) * 1e9),
                               'ReadonlyRootfs': spec['read_only']},
                'Mounts': [{'Destination': v['target'], 'Type': v['type'], 'RW': not v.get('read_only'),
                            'Name': self.config['volumes'][v['source']]['name']} for v in spec['volumes']],
            }
        node = container('node')
        [port] = self.config['services']['node']['ports']
        node['NetworkSettings'] = {'Ports': {str(port['target']) + '/' + port['protocol']:
                                             [{'HostIp': port['host_ip'], 'HostPort': port['published']}]}}
        return node, container('temperature')

    def test_rendered_pair(self):
        miner.check_commissioning(self.config, self.network, *self.pair())

    def test_runtime_drift_refuses_release(self):
        for alter in (
            lambda n, h: n['Config']['Env'].append('CONSTELLA_ADDR=' + 'd'*64),
            lambda n, h: n['Config']['Env'].append('CONSTELLA_DUTY=100'),
            lambda n, h: n['HostConfig']['RestartPolicy'].update(Name='always'),
            lambda n, h: n['HostConfig'].update(Memory=0),
            lambda n, h: n['HostConfig'].update(MemorySwap=-1),
            lambda n, h: n['Config']['Env'].append('CONSTELLA_ADVERTISE=public.invalid:7045'),
            lambda n, h: n['Config']['Labels'].update({'org.constella.chain': '743c9132822e62ea'}),
            lambda n, h: n['Config']['Labels'].update({'org.constella.release-approved': 'false'}),
            lambda n, h: n['Config']['Labels'].update({'org.constella.profile': 'mainnet-v5-candidate'}),
            lambda n, h: n['NetworkSettings']['Ports']['7045/tcp'].append({'HostIp': '::', 'HostPort': '7045'}),
            lambda n, h: n['Mounts'][0].update(Name='testnet'),
            lambda n, h: h.update(Image='sha256:' + 'd'*64),
            lambda n, h: h['State'].update(Running=False),
            lambda n, h: h['HostConfig'].update(NetworkMode='host'),
            lambda n, h: h['Config']['Env'].append('SOURCE_FILE=/tmp/override'),
            lambda n, h: h['Mounts'][0].update(RW=False),
        ):
            pair = self.pair()
            alter(*pair)
            with self.subTest(edit=alter.__code__.co_firstlineno), self.assertRaises(ValueError):
                miner.check_commissioning(self.config, self.network, *pair)

    def test_unapproved_peers_and_inherited_duty_refused_even_when_running_as_configured(self):
        for key, value in [('CONSTELLA_PEERS', 'example.invalid:7045'), ('CONSTELLA_DUTY', '100')]:
            config = json.loads(json.dumps(self.config))
            config['services']['node']['environment'][key] = value
            node, helper = self.pair()
            node['Config']['Env'].append(key + '=' + value)
            with self.assertRaises(ValueError):
                miner.check_commissioning(config, self.network, node, helper)


if __name__ == '__main__': unittest.main()
