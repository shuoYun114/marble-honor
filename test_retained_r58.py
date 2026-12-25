"""只有 r58 发布包和锁定报告时也能复验，不能用报告代替实际读取。"""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import build_dsu as dsu
from test_build_dsu import make_archive


class RetainedTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / dsu.NAME.replace('-r2.zip', '-r58-background-freezer-metadata-trial.zip')
        self.sidecar = self.archive.with_suffix('.verification.json')
        data, pins = make_archive(force_zip64=True)
        self.archive.write_bytes(data)
        report = dsu.archive_report(self.archive, pins, self.archive.name)
        self.sidecar.write_text(json.dumps(report))
        self.pin = sha256(self.sidecar.read_bytes()).hexdigest()

    def run_cli(self, verify=True, missing=None):
        argv = ['build_dsu.py', '--r58-background', '--output-dir', str(self.root)]
        if verify:
            argv.append('--verify')
        if missing is None:
            missing = FileNotFoundError(2, 'missing', str(dsu.ROOT/'work/dsu/r55-recovery-trial/system-verification.json'))
        with mock.patch('sys.argv', argv), mock.patch.object(dsu, 'r58_inputs', side_effect=missing), \
                mock.patch.object(dsu, 'R58_PUBLISHED_REPORT_SHA256', self.pin, create=True):
            dsu.main()

    def test_verify_retained_only(self):
        before = {p: p.stat().st_mtime_ns for p in self.root.iterdir()}
        with mock.patch.object(dsu, 'check_archive', wraps=dsu.check_archive) as checked:
            self.run_cli()
            checked.assert_called_once()
            self.assertEqual(set(checked.call_args.args[1]), {p+'_a' for p in dsu.IMAGES})
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.root.iterdir()}, before)

    def test_no_build_or_bad_input_fallback(self):
        with self.assertRaises(FileNotFoundError): self.run_cli(verify=False)
        with self.assertRaisesRegex(ValueError, 'corrupt'): self.run_cli(missing=ValueError('corrupt'))
        with self.assertRaises(FileNotFoundError):
            self.run_cli(missing=FileNotFoundError(2, 'missing', str(dsu.ROOT/'linux-dsu/r58-background-trial/system-verification.json')))

    def test_modified_report_or_archive(self):
        report = self.sidecar.read_bytes()
        self.sidecar.write_bytes(report + b' ')
        with self.assertRaises(ValueError): self.run_cli()
        self.sidecar.write_bytes(report)
        content = self.archive.read_bytes()
        self.archive.write_bytes(content + b'unexpected')
        with self.assertRaises(ValueError): self.run_cli()
        self.archive.write_bytes(content[:6] + b'\x08' + content[7:])
        with self.assertRaisesRegex(ValueError, 'local ZIP header'): self.run_cli()
