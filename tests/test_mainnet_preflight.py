"""Validate scope and secret exclusion without Docker or a production host."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('preflight', ROOT/'deploy/mainnet/preflight.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class Preflight(unittest.TestCase):
    def containers(self):
        result = []
        for role, mib, cpu in [('node', 512, 500000000), ('explorer', 1536, 500000000),
                               ('postgres', 384, 250000000)]:
            mounts = []
            if role != 'explorer':
                name, dest = ('node-data', '/data') if role == 'node' else ('pgdata', '/var/lib/postgresql/data')
                mounts.append(dict(Name='constella-recovery-1-' + name, Destination=dest, RW=True, Type='volume'))
            result.append({'Id': role, 'Name': role, 'Image': 'sha256:'+'a'*64,
                'State': {'Running': True, 'OOMKilled': False}, 'RestartCount': 0,
                'Mounts': mounts,
                'Config': {'Env': ['CONSTELLA_MINE=0', 'CONSTELLA_PORT=7044', 'DB_PASSWORD=private-test-value'],
                           'Labels': {'com.docker.compose.project': 'constella-recovery-1', 'com.docker.compose.service': role}},
                'HostConfig': {'RestartPolicy': {'Name': 'unless-stopped'}, 'Memory': mib << 20,
                               'MemorySwap': mib << 20, 'NanoCpus': cpu, 'PortBindings': {}},
                'NetworkSettings': {'Networks': {} if role == 'node' else {'database': {'NetworkID': 'db'}}}})
        result[2]['State']['Health'] = {'Status': 'healthy'}
        return result

    def test_expected_scope_and_secret_exclusion(self):
        data = self.containers()
        data[2]['State']['Health'] = {'Status': 'healthy', 'Log': ['private-test-value']}
        module.validate(data)
        self.assertNotIn('private-test-value', str(module.summarize(data[2])))
        self.assertNotIn('Env', module.summarize(data[2]))

    def test_actual_database_bridge_is_private_and_exclusive(self):
        data = self.containers()
        record = dict(Id='db', Internal=True, Containers={'postgres': {}, 'explorer': {}})
        with patch.object(module, 'run', return_value=json.dumps([record])) as run:
            self.assertEqual(module.private_database(data), 'db')
            run.assert_called_once_with(module.DOCKER + ['network', 'inspect', 'db'])
            for changed in (dict(Id='foreign'), dict(Internal=False),
                            dict(Containers={'postgres': {}, 'explorer': {}, 'other': {}})):
                run.return_value = json.dumps([record | changed])
                with self.assertRaises(ValueError):
                    module.private_database(data)

    def test_version_probe_accepts_only_the_two_known_recovery_images_entrypoints(self):
        node = self.containers()[0]
        expected = 'constella test protocol=5 network=testnet chain=743c9132822e62ea'
        with patch.object(module, 'run', return_value=expected) as run:
            for path in ('/constella', '/node'):
                node['Path'] = path
                self.assertEqual(module.node_version(node), expected)
                run.assert_called_with(module.DOCKER + ['exec', node['Id'], path, '--version'])
            run.return_value = expected + 'ff'
            with self.assertRaises(ValueError):
                module.node_version(node)
            run.reset_mock()
            node['Path'] = '/unknown'
            with self.assertRaises(ValueError):
                module.node_version(node)
            run.assert_not_called()

    def test_wrong_network_project_mining_storage_and_public_database_refused(self):
        mutations = [
            lambda d: d[0]['Config']['Labels'].update({'com.docker.compose.project': 'unrelated'}),
            lambda d: d[0]['Config'].update(Env=['CONSTELLA_MINE=1', 'CONSTELLA_PORT=7044']),
            lambda d: d[0]['Config'].update(Env=['CONSTELLA_MINE=0', 'CONSTELLA_PORT=7045']),
            lambda d: d[0]['Mounts'][0].update(Name='mainnet-data'),
            lambda d: d[2]['Mounts'][0].update(Name='other-pgdata'),
            lambda d: d[2]['Mounts'][0].update(RW=False),
            lambda d: d[2]['State'].pop('Health'),
            lambda d: d[0]['HostConfig'].update(NanoCpus=1000000000),
            lambda d: d[2]['HostConfig'].update(Memory=512 << 20, MemorySwap=512 << 20),
            lambda d: d[2]['HostConfig'].update(PortBindings={'5432/tcp': [{'HostPort': '5432'}]}),
            lambda d: d[1]['State'].update(Running=False),
            lambda d: d[0]['State'].update(Paused=True),
            lambda d: d[2]['State'].update(Health={'Status': 'starting'}),
            lambda d: d[1]['HostConfig'].update(MemorySwap=-1),
            lambda d: d[0]['HostConfig'].update(NanoCpus=0),
            lambda d: d[0]['Config']['Env'].append('CONSTELLA_TEMP_FILE=/thermal/readout'),
            lambda d: d[2]['NetworkSettings'].update(Ports={'5432/tcp': [{'HostPort': '5432'}]}),
            lambda d: d[0]['NetworkSettings']['Networks'].update(database={}),
            lambda d: d[2]['NetworkSettings']['Networks'].update(extra={}),
        ]
        for mutation in mutations:
            data = copy.deepcopy(self.containers())
            mutation(data)
            with self.assertRaises(ValueError):
                module.validate(data)

if __name__ == '__main__':
    unittest.main()
