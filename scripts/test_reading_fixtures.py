"""Check private reading preconditions through the actual delivery boundaries."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import execution_contract as c
import reading_fixtures as fixtures
import route_reading as reading


class ReadingContentFixtureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sources = self.root / 'sources'
        manifest = {'routes': {'generation': {'default_operation': 'prepare',
            'features': [], 'reads': ['current'], 'stages': []}}, 'features': {},
            'operation_contexts': {'prepare': {'reads': [], 'executions': {'dispatcher': []}}}}
        path = self.sources / reading.execution_routes.MANIFEST
        path.parent.mkdir(parents=True)
        path.write_bytes(c.encoded(manifest))
        self.first = b'First reading body.\n'
        self.second = b'Other reading body.\n'
        self.source = self.sources / reading.record_path('current')
        self.source.parent.mkdir(parents=True, exist_ok=True)
        self.write_source(self.first)
        # Only the source root is adapted. Every capture, output, source
        # recheck, issuance and record check is real.
        self.reader = SimpleNamespace(
            capture=partial(reading.capture, root=self.sources),
            issue=partial(reading.issue, root=self.sources),
            build_record=partial(reading.build_record, root=self.sources))
        self.enterContext(patch.object(fixtures, 'r', self.reader))
        self.enterContext(patch.dict(os.environ))

    def write_source(self, first):
        self.source.write_bytes(c.encoded({'sections': [
            {'id': 'first', 'body': first.decode('utf-8')},
            {'id': 'second', 'body': self.second.decode('utf-8')}]}))

    def ledger(self, name):
        return self.root / name / 'reads.jsonl'

    def read(self, name):
        return fixtures.fixture_reading(execution='dispatcher', ledger=self.ledger(name))

    def verify(self, name, record):
        reading.require_route_reading(record, root=self.sources, ledgers=[self.ledger(name)])
        self.assertEqual(len(reading.ledger_rows(self.ledger(name))), 1)

    def test_deliver_complete_originals_and_publish_independent_receipts(self):
        for name in ('first', 'second'):
            with patch.object(self.reader, 'issue', wraps=self.reader.issue) as issue:
                record = self.read(name)
            displayed = json.loads(issue.call_args.kwargs['stream'].getvalue())
            self.assertEqual([row['text'].encode() for row in displayed['body']], [self.first, self.second])
            self.assertEqual(displayed['reading']['key'], record['reading_key'])
            self.verify(name, record)
            for path in self.ledger(name).parent.rglob('*'):
                if path.is_file():
                    self.assertNotIn(self.first.rstrip(), path.read_bytes())

    def test_current_source_bytes_replace_a_same_size_same_mtime_edition(self):
        old = self.read('old')
        previous = self.source.stat()
        changed = b'Fresh reading body.\n'
        self.assertEqual(len(changed), len(self.first))
        self.write_source(changed)
        os.utime(self.source, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        self.assertEqual(self.source.stat().st_size, previous.st_size)
        self.assertEqual(self.source.stat().st_mtime_ns, previous.st_mtime_ns)
        with patch.object(self.reader, 'issue', wraps=self.reader.issue) as issue:
            current = self.read('current')
        self.assertNotEqual(current['reading_key'], old['reading_key'])
        displayed = json.loads(issue.call_args.kwargs['stream'].getvalue())
        self.assertEqual(displayed['body'][0]['text'].encode(), changed)
        self.verify('current', current)
        with self.assertRaises(reading.ReadingSourcesChanged):
            self.verify('old', old)

    def test_source_change_during_actual_output_still_refuses_issuance(self):
        self.read('seed')
        owner = self
        class ChangedOutput(io.StringIO):
            changed = False
            def flush(self):
                if not self.changed:
                    owner.write_source(b'Changed during actual output.\n')
                    self.changed = True
                return super().flush()
        stream = ChangedOutput()
        with patch.object(fixtures.io, 'StringIO', return_value=stream):
            with self.assertRaises(reading.ReadingSourcesChanged):
                self.read('interrupted')
        self.assertEqual(reading.ledger_rows(self.ledger('interrupted')), [])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
