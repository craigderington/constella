"""Offline image assembly and refusal tests. No actual releases."""
import io
import tempfile
import tarfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from tools import mainnet_images as m


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.network = m.check.read(m.ROOT/'release/mainnet-v7.json')
        self.files = {n:n.encode() for n in m.BINARIES}
        self.labels = {'org.constella.chain':self.network['chain_id'],
                       'org.constella.profile':'mainnet-v7-candidate',
                       'org.constella.release-approved':'false',
                       'org.opencontainers.image.revision':'1'*40}

    def test_deterministic_and_offline_verifier(self):
        for arch in ('amd64','arm64'):
            roles,data=m.images(arch,self.files,{'licenses/test':b'test'},self.labels)
            self.assertEqual((roles,data),m.images(arch,self.files,{'licenses/test':b'test'},self.labels))
            path=self.root/'images.tar'
            path.write_bytes(data)
            kit=dict(revision='1'*40,network=self.network,images=roles,
                     files={n:m.sha(b) for n,b in self.files.items()})
            checked=m.packet.image_metadata(path,arch,kit)
            self.assertEqual(set(checked),{'miner','validator','explorer'})
            self.assertTrue(all(d['approval_label']=='false' for d in checked.values()))
            kit['files']['v7-miner']='0'*64
            with self.assertRaisesRegex(ValueError,'wrong service executable'):
                m.packet.image_metadata(path,arch,kit)

    def test_bad_platform_and_bad_digest(self):
        for value in (b'x',b'\x7fELF\x02\x01'+b'\0'*12+b'\xb7\0'):
            (self.root/'v7-node').write_bytes(value)
            (self.root/'SHA256SUMS').write_text(m.sha(value)+'  v7-node\n')
            with self.assertRaisesRegex(ValueError,'wrong hash or platform'):
                m.native(self.root,62)

    def test_refuse_links_and_unknown_paths(self):
        (self.root/'v7-wallet').symlink_to(self.root/'SHA256SUMS')
        for name in ('v7-wallet','../secret','wallet.key'):
            (self.root/'SHA256SUMS').write_text('0'*64+'  '+name+'\n')
            with self.assertRaises(ValueError):
                m.native(self.root,62)

    def test_current_candidate_fails_closed(self):
        for mode in ('plan','build'):
            out=self.root/mode
            with self.assertRaisesRegex(ValueError,'development version'):
                m.prepare(SimpleNamespace(mode=mode,out=out,plan_sha256='0'*64))
            self.assertFalse(out.exists())

    def test_version_change_cannot_clear_hold(self):
        with self.assertRaisesRegex(ValueError,'reviewed and frozen'):
            m.release_checks(self.network,'1.0.0','build','a'*64)
        with self.assertRaisesRegex(ValueError,'independent build plan'):
            m.release_checks(self.network,'1.0.0','build',None)

    def test_review_must_be_held(self):
        with self.assertRaisesRegex(ValueError,'held manifest'):
            m.release_checks(dict(self.network,launch_hold=False),'1.0.0','review',None)

    def test_unsafe_archive_member(self):
        with self.assertRaises(ValueError):
            m.archive({'../key':(b'bad',0o600)})
