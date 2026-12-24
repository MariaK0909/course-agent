"""Проверка двух записанных серий, без нового запуска модели."""
import contextlib
import io
from pathlib import Path
import shutil
import tempfile
import unittest

from experiments import prepare_run
from experiments import verify_final as vf


class ArchivedResults(unittest.TestCase):
    def test_scored_records_cover_same_cases(self):
        with contextlib.redirect_stdout(io.StringIO()):
            groups = vf.load_verified()
        self.assertEqual(sum(map(len, groups.values())), 240)
        self.assertEqual([len(groups[x]) for x in ('V1','V1.1','V2')], [75,75,75])
        self.assertEqual(sum(r['calls'] for g in groups.values() for r in g), 369)
        self.assertEqual(sum(r['tokens'] for g in groups.values() for r in g), 388094)
        changes = [(x['id'], x['repeat']) for x,y in zip(groups['V1'], groups['V1.1'])
                   if x['success'] != y['success']]
        self.assertEqual(changes, [('E27',2)])
        fixes = [r for r in groups['V2'] if r['first_error']]
        self.assertEqual(len(fixes),3)
        for row in fixes:
            self.assertEqual(row['id'],'E12')
            self.assertTrue(row['success'])
            self.assertEqual(row['first_error'],'missing_evidence')
            self.assertFalse(row['turns'][0]['changes'])

    def test_source_transfer(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'results'
            shutil.copytree(vf.ROOT/'results',out)
            prompt = out/'prompt_v1_1'/'prompt.txt'
            text = prompt.read_text(encoding="utf-8")
            prompt.write_bytes(text.replace("\n","\r\n").encode())
            vf.check_snapshots(out)
            prompt.write_text(text+"changed", encoding="utf-8")
            with self.assertRaises(ValueError):
                vf.check_snapshots(out)

    def test_target_name(self):
        for name in ('..','a/b','a.b',''):
            with self.assertRaises(ValueError):
                prepare_run.prepare(name)
