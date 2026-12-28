from pathlib import Path
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy/mainnet'))
import commission as c


def records(*addresses):
    return [(None, None, None, None, (addr, 7045)) for addr in addresses]


class Commission(unittest.TestCase):
    def test_dns_only(self):
        with patch.object(socket, 'getaddrinfo', side_effect=[records('8.8.8.8'), records('1.1.1.1')]), \
                patch.object(socket, 'create_connection') as dial:
            self.assertFalse(c.relay(False)['gaps'])
            dial.assert_not_called()

    def test_skip_incomplete_shared_or_unsafe_dns(self):
        for second in [socket.gaierror(), records('8.8.8.8'), records('127.0.0.1'),
                       records('2606:4700:4700::1111'), records('1.1.1.1', 'fd00::1')]:
            with patch.object(socket, 'getaddrinfo', side_effect=[records('8.8.8.8'), second]), \
                    patch.object(socket, 'create_connection') as dial:
                self.assertTrue(c.relay(True)['gaps'])
                dial.assert_not_called()

    def test_external_checks_each_address(self):
        with patch.object(socket, 'getaddrinfo', side_effect=[
                records('8.8.8.8'), records('1.1.1.1', '2606:4700:4700::1111')]), \
                patch.object(socket, 'create_connection', side_effect=[
                    MagicMock(), MagicMock(), TimeoutError()]) as dial:
            report = c.relay(True)
            self.assertEqual(report['tcp_connected'], ['8.8.8.8', '1.1.1.1'])
            self.assertTrue(report['gaps'])
            self.assertEqual(dial.call_count, 3)

    def test_headroom(self):
        gb = 1024**3
        with patch('os.statvfs', return_value=SimpleNamespace(
                f_bavail=50, f_frsize=gb, f_blocks=100, f_favail=100, f_files=100)):
            self.assertFalse(c.reserve('.', 0, 0)['gaps'])
            self.assertIn('investigate', c.reserve('.', 10*gb, 0)['gaps'][0])
            self.assertIn('capacity action', c.reserve('.', 0, 70)['gaps'][0])
            self.assertIn('critical', c.reserve('.', 30*gb, 0)['gaps'][0])
            self.assertIn('below 20 GiB reserve', c.reserve('.', 30*gb+1, 0)['gaps'])
            with self.assertRaises(ValueError):
                c.reserve('.', -1, 0)

    @patch.object(c.platform, 'node', return_value='TON618.local')
    @patch.object(c.platform, 'system', return_value='Linux')
    @patch.object(c.platform, 'machine', return_value='x86_64')
    @patch.object(c.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='yes'))
    def test_sensor_and_host(self, clock, machine, system, node):
        name = MagicMock()
        name.read_text.return_value = 'k10temp\n'
        sample = (name.parent / 'temp1_input').read_text
        with patch.object(Path, 'glob', return_value=[name]) as sensors:
            sample.return_value = '42000'
            self.assertFalse(c.ton618('k10temp', 80)['gaps'])
            for value in ['80000', '0', '999']:
                sample.return_value = value
                self.assertTrue(c.ton618('k10temp', 80)['gaps'])
            sample.return_value = '42000'
            sensors.return_value = [name, name]
            self.assertTrue(c.ton618('k10temp', 80)['gaps'])
            sensors.return_value = [name]
            clock.return_value.stdout = 'no'
            self.assertTrue(c.ton618('k10temp', 80)['gaps'])
            clock.return_value.stdout = 'yes'
            node.return_value = 'wolf359'
            self.assertTrue(c.ton618('k10temp', 80)['gaps'])
