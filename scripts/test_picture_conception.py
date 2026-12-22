"""Independent exercise evidence and retries at the public command boundary."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import execution_contract as c
import picture_conception
from state_protocol import read_schema, validate_against_schema


ROOT = Path(__file__).resolve().parents[1]


class PictureConceptionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.brief = self.root / 'brief.txt'
        self.prompt = self.root / 'first.txt'
        self.reading = self.root / 'reading.txt'
        self.out = self.root / 'trial.json'
        self.brief.write_bytes(b'An artist trimming a paper pattern.\r\n')
        self.prompt.write_bytes(b'The artist holds the paper flat.\r\nScissors follow the line.  \n')
        self.reading.write_bytes(b'One hand holds the paper while the other cuts.')
        self.args = ['record', '--request', self.brief, '--prompt', self.prompt,
                     '--out', self.out, '--reading']

    def cli(self, *args, data=None, succeeds=True):
        run = subprocess.run([sys.executable, str(ROOT / 'scripts/picture_conception.py'), *map(str, args)],
                             cwd=self.root, env=dict(os.environ, CPB_HOME=str(self.root / 'home')),
                             capture_output=True, input=data, timeout=30)
        self.assertEqual(run.returncode == 0, succeeds, (run.stdout, run.stderr))
        result = json.loads(run.stdout)
        self.assertIs(result['ok'], succeeds)
        return result

    def test_record_keeps_exact_text_and_identical_retry_keeps_first_publication(self):
        self.reading.write_bytes('The artist cuts along a café sign.\r\n'.encode())
        report = self.cli(*self.args, '-', data=self.reading.read_bytes())
        self.assertEqual(report['state'], 'created')
        value = c.load(self.out)
        schema = read_schema(ROOT / 'schemas/authoring/picture-conception.schema.json')
        self.assertEqual(validate_against_schema(value, schema), [])
        texts = {k: f.read_bytes().decode() for k, f in (
            ('unrelated_request', self.brief), ('prompt', self.prompt), ('reading', self.reading))}
        self.assertEqual(value, {'artifact_type': 'picture-conception', **texts, 'sha256': c.content_id(texts)})
        self.assertEqual(report['sha256'], value['sha256'])
        before = self.out.stat()
        retry = self.cli(*self.args, self.reading)
        self.assertEqual(retry, {**report, 'state': 'unchanged'})
        self.assertTrue(os.path.samestat(before, self.out.stat()))
        self.assertEqual(self.out.stat().st_mtime_ns, before.st_mtime_ns)
        self.prompt.write_bytes(b'A later revision.')
        self.assertEqual(self.cli('check', self.out), {**report, 'state': 'verified'})
        error = self.cli(*self.args, self.reading, succeeds=False)['diagnostics'][0]
        self.assertEqual(error['code'], 'OUTPUT_ALREADY_EXISTS')
        self.assertIn('--out', error['required_action'])
        self.assertEqual(c.load(self.out), value)

    def test_rejects_incomplete_input_before_publication(self):
        for raw in (b' \r\n', b'\xff'):
            with self.subTest(raw=raw):
                error = self.cli(*self.args, '-', data=raw, succeeds=False)['diagnostics'][0]
                self.assertIn('--reading', error['required_action'])
                self.assertFalse(self.out.exists())

    def test_check_reports_changed_or_incomplete_record_without_repairing_it(self):
        original, _ = picture_conception.record(self.brief, self.prompt, self.reading, self.out)
        for change in ({'reading': 'Changed.'}, {'prompt': None}, {'unrelated_request': ''},
                       {'extra': True}, {'artifact_type': 'other'}, {'sha256': '0' * 64}):
            with self.subTest(change=change):
                raw = c.encoded({**original, **change})
                self.out.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, 'INPUT_CONSISTENCY_ERROR'):
                    picture_conception.check(self.out)
                self.assertEqual(self.out.read_bytes(), raw)

    def test_concurrent_recorders_keep_one_complete_first_response(self):
        from concurrent.futures import ThreadPoolExecutor
        other = self.root / 'other.txt'
        other.write_bytes(b'A pair of shears on a cutting mat.')
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(picture_conception.record, self.brief, path, self.reading, self.out)
                       for path in (self.prompt, other)]
        winner, = [f.result() for f in futures if not f.exception()]
        loser, = [f.exception() for f in futures if f.exception()]
        self.assertEqual(loser.diagnostic.code, 'OUTPUT_ALREADY_EXISTS')
        self.assertEqual(winner, (picture_conception.check(self.out), 'created'))
