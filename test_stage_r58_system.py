"""核验 r58 后台冻结和两份电话框架标记的合并产物以及独立回读要求。"""
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import build_dsu
import inspect_marble_version as versions
import preflight_r58 as flight
import stage_r58_system as stage
from verify_dsu_r18 import verify_paths


class BackgroundTests(TestCase):
    def test_baseline_and_pins(self):
        previous = stage.baseline()
        self.assertEqual(previous[0]['system'],stage.IMAGE)
        for key in ('REPORT','SYSTEM_REPORT'):
            with patch.object(stage,key,'0'*64), self.assertRaises(ValueError):
                stage.baseline()
        with patch.object(stage,'MODULES',(stage.freezer,stage.card,stage.card)), self.assertRaises(ValueError):
            stage.system_plan()
        with self.assertRaises(ValueError): stage.system_plan('r57-carrier')
        self.assertEqual(set(stage.system_plan()[0]),{
            'system/framework/'+jar+'.jar'+suffix for suffix in ('','.fsv_meta')
            for jar in ('services','telephony-common','hnTelephony-common')})

    def test_staged_changes_only(self):
        pins = stage.system_plan()[1]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            before, after = root/'before', root/'after'
            source, destination = root/'source.tar', root/'destination.tar'
            with tarfile.open(source,'w') as archive:
                for name in ('.','system','system/framework'):
                    entry = tarfile.TarInfo(name)
                    entry.type = tarfile.DIRTYPE
                    entry.mode = 0o755
                    archive.addfile(entry)
                for path in (*pins,stage.MAGIC):
                    data = stage.read(stage.IMAGE,path)
                    entry = tarfile.TarInfo('./'+path)
                    entry.mode, entry.size = 0o644, len(data)
                    archive.addfile(entry,BytesIO(data))
            stage.stage_system(source,destination)
            for path in (source,destination):
                with self.assertRaises(FileExistsError): stage.stage_system(source,path)
            for archive,path in ((source,before),(destination,after)):
                with tarfile.open(archive) as tar: tar.extractall(path,filter='data')
            report = verify_paths('system',before,after,stage.RELEASE)
            self.assertEqual(report['payload_sha256'],pins)
            self.assertEqual(report['modified_paths'],sorted(pins))
            self.assertEqual(report['added_paths'],[])
            with patch.object(stage,'read',side_effect=lambda image,p:(image/p).read_bytes()):
                stage.check_payloads(after)
                for name in (*pins,stage.MAGIC):
                    file = after/name
                    saved = file.read_bytes()
                    file.write_bytes((before/name).read_bytes() if name!=stage.MAGIC else b'drift')
                    with self.assertRaises(ValueError): stage.check_payloads(after)
                    file.write_bytes(saved)

    def test_full_combination_only(self):
        versions_by_name = {v:k for k,v in versions.VERSIONS.items()}
        baseline, updated = versions_by_name['r57-carrier'], versions_by_name[stage.RELEASE]
        changes = [i for i in range(len(updated)) if baseline[i]!=updated[i]]
        self.assertEqual({versions.FILES[i]:updated[i] for i in changes},stage.system_plan()[1])
        for mask in range(1,(1<<len(changes))-1):
            mixed = list(baseline)
            for bit,i in enumerate(changes):
                if mask & (1<<bit): mixed[i] = updated[i]
            self.assertNotIn(tuple(mixed),versions.VERSIONS)

    def test_preflight_separate_from_mounted(self):
        pin = stage.baseline()[1]['system_a']
        with TemporaryDirectory() as tmp, patch.object(flight,'WORK',Path(tmp)):
            trial = Path(tmp)/'r58-background-trial/system-verification.json'
            trial.parent.mkdir()
            pre = Path(tmp)/'r58-background-preflight/preflight.json'
            pre.parent.mkdir()
            early, mounted = (flight.expected_report(pin,flag) for flag in (False,True))
            pre.write_text(json.dumps(early))
            image = pre.with_name('system.img')
            with patch.object(flight,'verify_image') as verify, patch.object(flight,'check_payloads') as check:
                flight.verify_candidate(image)
                verify.assert_called_once_with(image,stage.RELEASE,flight.SIZE,flight.DIGEST)
                check.assert_called_once_with(image)
                for bad in (mounted,early|{'mounted_readback':0},early|{'comparison':{}},early|{'sha256':'0'*64}):
                    pre.write_text(json.dumps(bad))
                    with self.assertRaises(ValueError): flight.verify_candidate(image)
            for bad in (early,mounted|{'mounted_readback':1},mounted|{'added_paths':['x']},
                        mounted|{'baseline':{}},mounted|{'payload_sha256':{}},mounted|{'bytes':0}):
                trial.write_text(json.dumps(bad))
                with self.assertRaises(ValueError): build_dsu.r58_inputs()
            trial.write_text(json.dumps(mounted))
            images,verified,name = build_dsu.r58_inputs()
            self.assertEqual(images['system'],trial.with_name('system.img'))
            self.assertEqual(verified['system_a'],mounted)
            self.assertTrue(name.endswith('-r58-background-freezer-metadata-trial.zip'))
            previous,old_records,_ = stage.baseline()
            for key in ('system_ext','product','vendor','odm'):
                self.assertEqual(images[key],previous[key])
                self.assertEqual(verified[key+'_a'],old_records[key+'_a'])

    def test_archive_location(self):
        for output in (None,'local'):
            argv = ['build_dsu.py','--r58-background','--verify']
            if output: argv.extend(['--output-dir',output])
            with patch('sys.argv',argv), patch.object(build_dsu,'r58_inputs',return_value=({}, {}, 'sample')), \
                    patch.object(build_dsu,'build_or_verify') as build:
                build_dsu.main()
                build.assert_called_once_with(Path(output) if output else flight.WORK/'DSU',True,{}, {},'sample')

    @skipIf(os.geteuid()==0,'试装包只允许普通用户构建')
    def test_block_publish_on_mount_error(self):
        for folder in ('preflight','trial'):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                shutil.copyfile('build_dsu_r58.sh',root/'build_dsu_r58.sh')
                img = Path('linux-dsu')/('r58-background-'+folder)/'system.img'
                (root/img).parent.mkdir(parents=True)
                (root/img).touch()
                proc = subprocess.run(['bash','-c','''
                    python3() { return 0; }
                    fsck.erofs() { echo "fsck $*"; }
                    bash() { echo "readback $*"; return 73; }
                    source ./build_dsu_r58.sh
                '''],cwd=root,text=True,capture_output=True)
                self.assertEqual(proc.returncode,73,proc.stderr)
                self.assertEqual(proc.stdout.splitlines(),[f'fsck --extract {img}',
                    f'readback verify_dsu_r18.sh system r58-background linux-dsu/r57-carrier-trial/system.img {img}'])
