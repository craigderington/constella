"""Offline image assembly and refusal tests. No actual releases."""
import gzip
import io
import json
import tempfile
import tarfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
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

    def test_version_is_specific_to_v7(self):
        version=m.packet.service_version(m.ROOT)
        self.assertNotEqual(version,(m.ROOT/'release/VERSION').read_text().strip())
        m.release_checks(self.network,version,'plan',None)
        for bad in ('0.1.0-rc.1','1.0.0-rc.2','1.0','unknown','1.00.0',''):
            for mode in ('plan','build'):
                with self.subTest(version=bad,mode=mode), self.assertRaisesRegex(ValueError,'development version'):
                    m.release_checks(self.network,bad,mode,'0'*64)
        (self.root/'src').mkdir()
        for value in ('', '#define CONSTELLA_V7_VERSION "1.0.0"\n'*2,
                      '#define CONSTELLA_V7_VERSION "1.0.0-rc.1"'):
            (self.root/'src/version.h').write_text(value)
            with self.assertRaises(ValueError):
                m.packet.service_version(self.root)

    def test_bound_image_version_and_source(self):
        labels = self.labels | {'org.opencontainers.image.version':'1.0.0',
                                'org.constella.build-source-sha256':'a'*64}
        roles,data=m.images('amd64',self.files,{},labels)
        path=self.root/'images.tar'
        path.write_bytes(data)
        kit=dict(revision='1'*40,network=self.network,images=roles,
                 files={n:m.sha(b) for n,b in self.files.items()},build_source_sha256='a'*64)
        self.assertEqual(m.packet.image_metadata(path,'amd64',kit,expected_version='1.0.0'),
                         m.packet.image_metadata(io.BytesIO(data),'amd64',kit,expected_version='1.0.0'))
        with self.assertRaisesRegex(ValueError,'version or source'):
            m.packet.image_metadata(path,'amd64',kit,expected_version='1.0.1')
        kit['build_source_sha256']='b'*64
        with self.assertRaisesRegex(ValueError,'version or source'):
            m.packet.image_metadata(path,'amd64',kit,expected_version='1.0.0')

    def test_plan_and_build_agree_for_non_executable_fixtures(self):
        """Exercise both paths with inert bytes. Never use a checkout binary or a live approval."""
        from tools import mainnet_assembly as assembly
        src=self.root/'src'
        src.mkdir()
        (self.root/'release').mkdir()
        (self.root/'tools').mkdir()
        for name in ('src/version.h','tools/mainnet_images.py','tools/mainnet_packet.py'):
            (self.root/name).write_bytes((m.ROOT/name).read_bytes())
        for name in ('LICENSE','THIRD_PARTY_NOTICES.md'):
            (self.root/name).write_text('fixture')
        revision='1'*40
        contents=b'fixture only\n'
        source=self.root/'build.tar.gz'
        source.write_bytes(gzip.compress(m.archive({'fixture':(contents,0o644)})))
        tracked=b'100644 blob synthetic\tfixture\0'
        def git(cmd,**kwargs):
            return {'rev-parse':revision, 'ls-tree':tracked, 'hash-object':b'synthetic'}[cmd[1]]
        index={name:(m.packet.digest(self.root/name),0)
               for name in ('src/version.h','tools/mainnet_images.py','tools/mainnet_packet.py')}
        def licenses(path):
            (path/'rust-dependencies.json').write_text('[]')
        filename=self.root/'release/mainnet-v7.json'
        network=dict(self.network,status='review',launch_hold=True,network_frozen=False)
        filename.write_text(json.dumps(network))
        (self.root/'release/storage-roadmap.json').write_text(json.dumps({'mainnet_policy':m.packet.POLICY}))
        args=SimpleNamespace(mode='plan',out=self.root/'plan.json',amd64='amd64',arm64='arm64',
                             revision=revision,build_source=source,final_source=source,plan_sha256=None)
        version=m.packet.service_version(self.root).encode()
        inputs={name:b'fixture only\0'+version+b'\0'+name.encode() for name in m.BINARIES}
        with (patch.object(m,'ROOT',self.root),
              patch.object(m.subprocess,'check_output',side_effect=git),
              patch.object(m.runpy,'run_path',return_value={'licenses':licenses}),
              patch.object(assembly,'source_index',return_value=index),
              patch.object(assembly,'compare_sources',return_value=[]),
              patch.object(m,'native',return_value=inputs),
              patch.object(m.check,'report',return_value={'blockers':[m.check.PENDING_POLICY,m.check.PENDING_PACKET]})):
            m.prepare(args)
            plan=json.loads(args.out.read_bytes())
            self.assertFalse(list(self.root.rglob('images.tar')))
            args.plan_sha256=m.packet.digest(args.out)
            args.mode='build'
            args.out=self.root/'fixture-kits'
            with self.assertRaisesRegex(ValueError,'reviewed and frozen'):
                m.prepare(args)
            self.assertFalse(args.out.exists())
            amd=plan['architectures']['amd64']
            miner={'node_image':amd['images']['miner']['id'],'checkpoint_sha256':amd['binaries']['v7-checkpoint']}
            network.update(status='approved',launch_hold=False,network_frozen=True,mainnet_approved=True,
                           qualified_miners={'TON618':miner})
            filename.write_text(json.dumps(network))
            with patch.object(args,'plan_sha256','0'*64), self.assertRaisesRegex(ValueError,'independent plan'):
                m.prepare(args)
            self.assertFalse(args.out.exists())
            m.prepare(args)
            for arch in m.packet.ARCHES:
                base=args.out/(arch+'-review')
                self.assertEqual(m.packet.digest(base/'images.tar'),plan['architectures'][arch]['archive_sha256'])
                kit=json.loads((base/'candidate.json').read_bytes())
                self.assertEqual(kit['images'],plan['architectures'][arch]['images'])
                self.assertTrue(kit['mainnet_approved'])
                for image in m.packet.image_metadata(base/'images.tar',arch,kit).values():
                    self.assertEqual((image['profile'],image['approval_label']),('mainnet-v7','true'))

    def test_version_change_cannot_clear_hold(self):
        held = dict(self.network, status='approved', launch_hold=True,
                    network_frozen=True, mainnet_approved=True)
        with self.assertRaisesRegex(ValueError,'reviewed and frozen'):
            m.release_checks(held,'1.0.0','build','a'*64)
        with self.assertRaisesRegex(ValueError,'independent build plan'):
            m.release_checks(held,'1.0.0','build',None)

    def test_review_must_be_held(self):
        with self.assertRaisesRegex(ValueError,'held manifest'):
            m.release_checks(dict(self.network,launch_hold=False),'1.0.0','review',None)

    def test_unsafe_archive_member(self):
        with self.assertRaises(ValueError):
            m.archive({'../key':(b'bad',0o600)})
