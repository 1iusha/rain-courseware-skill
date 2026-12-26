import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from pypdf import PdfWriter

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/organize_courseware.py'


class Organizer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def make(self, name, width=300):
        doc = PdfWriter()
        doc.add_blank_page(width=width, height=400)
        file = self.folder / name
        doc.write(str(file))
        return file.read_bytes()

    def organize(self, *args, success=True):
        result = subprocess.run([sys.executable, SCRIPT, '--dir', '.', '--json', 'report.json',
                                 *args], cwd=self.folder, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        if success:
            return json.loads((self.folder / 'report.json').read_text(encoding='utf8'))

    allow_small = ('--min-pages','1','--min-kb','0','--min-kb-per-page','0')

    def test_preview_and_recovery(self):
        data = self.make('单页.pdf')
        self.assertIsNone(self.organize()[0]['review_path'])
        self.assertEqual((self.folder/'单页.pdf').read_bytes(),data)
        row = self.organize('--apply')[0]
        self.assertTrue(row['needs_review'])
        self.assertFalse(row['deleted'])
        self.assertEqual(Path(row['review_path']).read_bytes(), data)

    def test_keep_original(self):
        data = self.make('章节.pdf')
        (self.folder/'章节 -2.pdf').write_bytes(data)
        report = self.organize('--apply',*self.allow_small)
        self.assertEqual([r['file'] for r in report if r['needs_review']], ['章节 -2.pdf'])
        self.assertEqual(len(self.organize(*self.allow_small)),1)

    def test_swap(self):
        a, b = self.make('A.pdf'), self.make('B.pdf', 310)
        (self.folder/'map.json').write_text('{"A.pdf":"B.pdf","B.pdf":"A"}')
        self.organize('--apply',*self.allow_small,'--name-map','map.json')
        self.assertEqual((self.folder/'A.pdf').read_bytes(),b)
        self.assertEqual((self.folder/'B.pdf').read_bytes(),a)

    def test_rollback_on_collision(self):
        a = self.make('A.pdf')
        (self.folder/'X.pdf').mkdir()
        (self.folder/'map.json').write_text('{"A.pdf":"X"}')
        self.organize('--apply',*self.allow_small,'--name-map','map.json',success=False)
        self.assertEqual((self.folder/'A.pdf').read_bytes(),a)
