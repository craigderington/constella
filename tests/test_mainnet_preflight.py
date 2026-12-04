"""Validate scope and secret exclusion without Docker or a production host."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('preflight', ROOT/'deploy/mainnet/preflight.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class Preflight(unittest.TestCase):
    def containers(self):
        result = []
        for role in module.ROLES:
            result.append({'Id': role, 'Name': role, 'Image': 'sha256:'+'a'*64,
                'State': {'Running': True, 'OOMKilled': False}, 'RestartCount': 0,
                'Mounts': [{'Destination': '/data', 'Name': 'constella-recovery-1-node-data'}] if role == 'node' else [],
                'Config': {'Env': ['CONSTELLA_MINE=0', 'CONSTELLA_PORT=7044', 'DB_PASSWORD=private-test-value'],
                           'Labels': {'com.docker.compose.project': 'constella-recovery-1', 'com.docker.compose.service': role}},
                'HostConfig': {'RestartPolicy': {'Name': 'unless-stopped'}, 'Memory': 1,
                               'MemorySwap': 1, 'NanoCpus': 1, 'PortBindings': {}},
                'NetworkSettings': {'Networks': {}}})
        return result

    def test_expected_scope_and_secret_exclusion(self):
        data = self.containers()
        module.validate(data)
        self.assertNotIn('private-test-value', str(module.summarize(data[2])))
        self.assertNotIn('Env', module.summarize(data[2]))

    def test_wrong_network_project_mining_storage_and_public_database_refused(self):
        mutations = [
            lambda d: d[0]['Config']['Labels'].update({'com.docker.compose.project': 'unrelated'}),
            lambda d: d[0]['Config'].update(Env=['CONSTELLA_MINE=1', 'CONSTELLA_PORT=7044']),
            lambda d: d[0]['Config'].update(Env=['CONSTELLA_MINE=0', 'CONSTELLA_PORT=7045']),
            lambda d: d[0]['Mounts'][0].update(Name='mainnet-data'),
            lambda d: d[2]['HostConfig'].update(PortBindings={'5432/tcp': [{'HostPort': '5432'}]}),
            lambda d: d[1]['State'].update(Running=False),
        ]
        for mutation in mutations:
            data = copy.deepcopy(self.containers())
            mutation(data)
            with self.assertRaises(ValueError):
                module.validate(data)

if __name__ == '__main__':
    unittest.main()
