import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import prepare_mainnet_site as site
sys.path.pop(0)


class SiteDrafts(unittest.TestCase):
    def test_drafts_are_separate_and_verifiable(self):
        source = site.SITE / 'index.html'
        original = source.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'pages'
            site.prepare(out)
            maintenance = (out / 'maintenance/index.html').read_text()
            live = (out / 'after-verification/index.html').read_text()
            self.assertIn('Keep miners paused', maintenance)
            self.assertNotIn('live chain', maintenance)
            self.assertNotIn(site.CHAIN, maintenance)
            for page in (maintenance, live):
                self.assertIn('href="https://catasterism.xyz/"', page)
                self.assertNotIn('launch-clock', page)
                self.assertNotIn('743c9132822e62ea', page)
                self.assertEqual(page.count('<main '), 1)
            for text in ('quadruplet / sextuplet', site.CHAIN, site.GENESIS, 'not been independently audited',
                         'https://explorer.catasterism.xyz/observatory', 'https://stats.catasterism.xyz',
                         'Observed testnet', 'Testnet balances, keys and receipts'):
                self.assertIn(text, live)
            lines = (out / 'SHA256SUMS').read_text().splitlines()
            self.assertEqual(len(lines), 10)
            for line in lines:
                digest, name = line.split('  ')
                self.assertEqual(hashlib.sha256((out / name).read_bytes()).hexdigest(), digest)
            with self.assertRaises(FileExistsError):
                site.prepare(out)
        self.assertEqual(source.read_bytes(), original)

    def test_rejects_source_drift_and_public_destination(self):
        network = json.loads((ROOT / 'release/mainnet-v7.json').read_text())
        page = (site.SITE / 'index.html').read_text()
        for key, value in [('block_k', 5), ('chain_id', 'f' * 16), ('genesis_time', 0)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                site.render(page, network | {key: value})
        with self.assertRaises(ValueError):
            site.render(page.replace('743c9132822e62ea', 'unknown'), network)
        with self.assertRaises(ValueError):
            site.prepare(site.SITE / 'draft')
