"""Check private reading preconditions through the actual delivery boundaries."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from collections import OrderedDict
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
        # recheck, body publication, issuance and record check is real.
        self.reader = SimpleNamespace(
            capture=partial(reading.capture, root=self.sources),
            issue=partial(reading.issue, root=self.sources),
            build_record=partial(reading.build_record, root=self.sources))
        self.enterContext(patch.object(fixtures, 'r', self.reader))
        self.enterContext(patch.object(fixtures, '_ISSUED_CONTENT', OrderedDict()))
        self.enterContext(patch.dict(os.environ))

    def write_source(self, first):
        self.source.write_bytes(c.encoded({'sections': [
            {'id': 'first', 'body': first.decode('utf-8')},
            {'id': 'second', 'body': self.second.decode('utf-8')}]}))

    def ledger(self, name):
        return self.root / name / 'reads.jsonl'

    def read(self, name):
        return fixtures.fixture_reading(execution='dispatcher', ledger=self.ledger(name))

    def body(self, name, raw=None):
        return self.ledger(name).parent / 'reading-content/objects' / c.digest(raw or self.first)

    def verify(self, name, record):
        reading.require_route_reading(record, root=self.sources, ledgers=[self.ledger(name)])
        self.assertEqual(len(reading.ledger_rows(self.ledger(name))), 1)

    def test_private_copies_still_output_every_body_and_issue_each_ledger(self):
        with patch.object(c, 'object_store', wraps=c.object_store) as store:
            first = self.read('first')
        self.assertGreater(store.call_count, 0)
        with patch.object(self.reader, 'issue', wraps=self.reader.issue) as issue, \
                patch.object(c, 'object_store', wraps=c.object_store) as store:
            second = self.read('second')
        self.assertEqual(issue.call_count, 1)
        self.assertEqual(store.call_count, 0)
        delivered = json.loads(issue.call_args.kwargs['stream'].getvalue())
        self.assertEqual([item['text'].encode('utf-8') for item in delivered['body']],
                         [self.first, self.second])
        self.assertEqual(delivered['reading']['key'], second['reading_key'])
        self.verify('first', first)
        self.verify('second', second)
        self.body('first').write_bytes(b'Changed in the first private fixture.')
        self.assertEqual(self.body('second').read_bytes(), self.first)
        self.assertEqual(fixtures._ISSUED_CONTENT[c.digest(self.first)], self.first)
        third = self.read('third')
        self.assertEqual(self.body('third').read_bytes(), self.first)
        self.verify('third', third)

    def test_current_source_bytes_replace_a_same_size_same_mtime_edition(self):
        old = self.read('old')
        previous = self.source.stat()
        changed = b'Fresh reading body.\n'
        self.assertEqual(len(changed), len(self.first))
        self.write_source(changed)
        os.utime(self.source, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        self.assertEqual(self.source.stat().st_size, previous.st_size)
        self.assertEqual(self.source.stat().st_mtime_ns, previous.st_mtime_ns)
        with patch.object(c, 'object_store', wraps=c.object_store) as store:
            current = self.read('current')
        self.assertGreater(store.call_count, 0)
        self.assertNotEqual(current['reading_key'], old['reading_key'])
        self.assertEqual(self.body('current', changed).read_bytes(), changed)
        self.assertFalse(self.body('current').exists())
        self.verify('current', current)
        with self.assertRaises(reading.ReadingSourcesChanged):
            self.verify('old', old)

    def test_existing_corrupt_body_reaches_actual_issue_before_it_is_repaired(self):
        self.read('seed')
        target = self.body('corrupt')
        target.parent.mkdir(parents=True)
        damaged = b'Existing damaged object.'
        target.write_bytes(damaged)
        original = self.reader.issue
        def issue(*args, **kwargs):
            self.assertEqual(target.read_bytes(), damaged)
            return original(*args, **kwargs)
        with patch.object(self.reader, 'issue', side_effect=issue) as called:
            record = self.read('corrupt')
        self.assertEqual(called.call_count, 1)
        self.assertEqual(target.read_bytes(), self.first)
        self.verify('corrupt', record)

    def test_existing_symlink_reaches_actual_issue_and_never_changes_its_target(self):
        self.read('seed')
        outside = self.root / 'outside.txt'
        outside.write_bytes(b'Unrelated retained bytes.')
        target = self.body('linked')
        target.parent.mkdir(parents=True)
        try:
            target.symlink_to(outside)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(str(exc))
        with patch.object(self.reader, 'issue', wraps=self.reader.issue) as issue:
            with self.assertRaisesRegex(ValueError, 'symbolic link'):
                self.read('linked')
        self.assertEqual(issue.call_count, 1)
        self.assertTrue(target.is_symlink())
        self.assertEqual(outside.read_bytes(), b'Unrelated retained bytes.')
        self.assertEqual(reading.ledger_rows(self.ledger('linked')), [])

    def test_source_change_during_actual_output_still_refuses_issuance(self):
        self.read('seed')
        before = fixtures._ISSUED_CONTENT.copy()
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
        self.assertEqual(fixtures._ISSUED_CONTENT, before)

    def test_cold_scope_performs_actual_publication_then_restores_reuse(self):
        self.read('seed')
        with fixtures.cold_reading_content(), \
                patch.object(c, 'object_store', wraps=c.object_store) as store:
            cold = self.read('cold')
        self.assertGreater(store.call_count, 0)
        self.verify('cold', cold)
        with patch.object(c, 'object_store', wraps=c.object_store) as store:
            warm = self.read('warm')
        self.assertEqual(store.call_count, 0)
        self.verify('warm', warm)

    def test_evicted_content_uses_real_publication_without_changing_delivery(self):
        with patch.object(fixtures, '_CONTENT_LIMIT', len(self.first)):
            first = self.read('first')
            self.assertLessEqual(sum(map(len, fixtures._ISSUED_CONTENT.values())), len(self.first))
            with patch.object(c, 'object_store', wraps=c.object_store) as store:
                second = self.read('second')
            self.assertGreater(store.call_count, 0)
            self.assertLessEqual(sum(map(len, fixtures._ISSUED_CONTENT.values())), len(self.first))
        self.assertEqual(second, first)
        self.assertEqual(self.body('second').read_bytes(), self.first)
        self.assertEqual(self.body('second', self.second).read_bytes(), self.second)
        self.verify('second', second)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
