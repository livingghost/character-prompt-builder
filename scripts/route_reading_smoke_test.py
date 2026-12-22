#!/usr/bin/env python3
"""Exercise complete reading evidence with synthetic local documents."""
from __future__ import annotations
import copy
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import execution_contract as c
import route_reading as r
from pack_cache import RuntimePackCatalog, RuntimePackEntry, RuntimePackResource


PARAGRAPH = 'The operator preserves the selected source and records the explicit decision before performing the requested operation.'


def _section(identifier: str, body: bytes) -> list[dict]:
    return [{'id': identifier, 'body': body.decode('utf-8')}]


def _body_bytes(sections: list[dict]) -> bytes:
    return ''.join(section['body'] for section in sections).encode('utf-8')


def _replace_body(sections: list[dict], old: bytes, new: bytes) -> list[dict]:
    return [{'id': section['id'], 'body': section['body'].replace(old.decode('utf-8'), new.decode('utf-8'))}
            for section in sections]


def _write_document(root: Path, document_id: str, sections: list[dict]) -> None:
    """Author canonical sections directly, without a Markdown or index fixture."""
    path = root / r.record_path(document_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(c.encoded({'sections': sections}))


def _document(root: Path, document_id: str):
    return r.DocumentReader(lambda path: (root / path).read_bytes()).acquire(document_id)


def _document_bytes(root: Path, document_id: str) -> bytes:
    return b''.join(section.raw for section in _document(root, document_id).sections)


def _selected_bytes(root: Path, document: dict) -> bytes:
    acquired = _document(root, document['document_id'])
    return b''.join(acquired.section(section['section_id']).raw for section in document['sections'])


class CanonicalSectionTests(unittest.TestCase):
    def test_verification_resolves_one_owned_scope_and_reacquires_the_next_operation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_document(root, 'current', _section('body', b'Opening body.\n'))
            manifest = {'routes': {'generation': {'default_operation': 'prepare',
                'features': [], 'reads': ['current'], 'stages': []}}, 'features': {},
                'operation_contexts': {'prepare': {'reads': [], 'executions': {'authored': []}}}}
            route_file = root / r.execution_routes.MANIFEST
            route_file.parent.mkdir(parents=True, exist_ok=True)
            route_file.write_bytes(c.encoded(manifest))
            ledger = root / 'reads.jsonl'
            issued = r.issue('generation', execution='authored', root=root,
                ledger=ledger, stream=io.StringIO(), key='a' * 32,
                at='2000-01-01T00:00:00Z', cwd='synthetic-fixture')
            record = r.draft_record(issued)
            with patch.object(r.execution_routes, 'resolve', wraps=r.execution_routes.resolve) as resolve:
                checked = r.require_route_reading(record, root=root, ledgers=[ledger])
            self.assertEqual(resolve.call_count, 1)
            self.assertEqual(checked, issued['row'])
            source = root / r.record_path('current')
            before = source.stat()
            source.write_bytes(source.read_bytes().replace(b'Opening', b'Closing'))
            os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertEqual(source.stat().st_size, before.st_size)
            self.assertEqual(source.stat().st_mtime_ns, before.st_mtime_ns)
            with patch.object(r.execution_routes, 'resolve', wraps=r.execution_routes.resolve) as resolve:
                with self.assertRaises(r.ReadingSourcesChanged):
                    r.require_route_reading(record, root=root, ledgers=[ledger])
            self.assertEqual(resolve.call_count, 1)

    def test_one_acquisition_retains_immutable_structure_without_sharing_exports(self):
        sections = (_section('opening', b'Opening.\n\n') +
                    _section('first', b'# First\nFull first body.\n\n') +
                    _section('second', b'## Second\nFull second body.\n'))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_document(root, 'current', sections)
            acquired = []
            def read(path):
                acquired.append(path)
                return (root / path).read_bytes()
            reader = r.DocumentReader(read)
            original = reader.acquire('current')
            expected = original.sections
            for _ in range(8):
                current = reader.acquire('current')
                self.assertIs(current, original)
                self.assertEqual(current.sections, expected)
                section = current.sections[0].metadata()
                section['sha256'] = 'Changed by caller'
                record = current.record
                record['size'] = 0
            self.assertEqual(original.sections, expected)
            self.assertEqual(original.record['size'], (root / r.record_path('current')).stat().st_size)
            self.assertEqual(acquired, [r.record_path('current')])
            self.assertEqual(b''.join(section.raw for section in original.sections), _body_bytes(sections))

    def test_explicit_sections_preserve_complete_body_bytes_and_independent_headings(self):
        sections = (_section('opening', b'Opening.\r\n\r\n') +
            _section('first', b'# Repeat ###\r\nFirst body.\r\n```md\r\n# Fenced example\r\n```\r\n') +
            _section('second', b'Repeat\r\n------\r\nSecond body.\r\n'
                b'## Presentation inside the same section\r\nMore full text.\r\n'
                b'~~~\r\nFenced setext\r\n======\r\n~~~\r\n') +
            _section('last', b'## Caf\xc3\xa9\r\nFinal body.\r\n'))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_document(root, 'current', sections)
            current = _document(root, 'current').sections
        self.assertEqual([section.section_id for section in current], ['opening', 'first', 'second', 'last'])
        self.assertEqual(b''.join(section.raw for section in current), _body_bytes(sections))
        for section, expected in zip(current, sections):
            self.assertEqual(section.raw, expected['body'].encode('utf-8'))
            self.assertEqual(section.metadata(), {'section_id': expected['id'],
                'sha256': c.digest(section.raw), 'size': len(section.raw)})

    def test_current_record_bytes_are_acquired_even_with_same_size_and_mtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = _section('stable', b'# First\nBody.\n')
            other = _section('stable', b'# Other\nBody.\n')
            _write_document(root, 'current', first)
            path = root / r.record_path('current')
            original_stat = path.stat()
            original = _document(root, 'current')
            _write_document(root, 'current', other)
            os.utime(path, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
            self.assertEqual(path.stat().st_size, original_stat.st_size)
            self.assertEqual(path.stat().st_mtime_ns, original_stat.st_mtime_ns)
            changed = _document(root, 'current')
            self.assertEqual(original.sections[0].section_id, changed.sections[0].section_id)
            self.assertEqual(changed.sections[0].raw, _body_bytes(other))
            self.assertNotEqual(original.sections[0].sha256, changed.sections[0].sha256)
            self.assertNotEqual(original.record['sha256'], changed.record['sha256'])

    def test_canonical_records_do_not_reuse_root_or_scope_decisions(self):
        sections = (_section('first', b'# First\nFirst body.\n\n') +
                    _section('other', b'# Other\nOther body.\n'))
        with tempfile.TemporaryDirectory() as directory:
            for name in ('left', 'right'):
                root = Path(directory) / name
                _write_document(root, 'current', sections)
                manifest = {'routes': {'generation': {'default_operation': 'adopt',
                    'features': [], 'reads': ['current'], 'stages': []}}, 'features': {},
                    'operation_contexts': {'adopt': {'reads': [], 'executions': {'authored': []}}},
                    'reading_scopes': {'adopt': {'documents': {'current': [
                        {'scopes': ['delivery-only'], 'sections': ['first'], 'reason': name + ' delivery'},
                        {'scopes': ['sheet'], 'sections': ['other'], 'reason': name + ' sheet'}]}}}}
                (root / r.execution_routes.MANIFEST).parent.mkdir(parents=True, exist_ok=True)
                (root / r.execution_routes.MANIFEST).write_bytes(c.encoded(manifest))
            for name, scope, expected in (('left', 'delivery-only', 'first'),
                                          ('left', 'sheet', 'other'),
                                          ('right', 'sheet', 'other')):
                resolved = r.execution_routes.resolve('generation', operation='adopt',
                    execution='authored', scope=scope, source_kind='production-candidate',
                    root=Path(directory) / name)
                owner = resolved['section_owners']['current'][0]
                self.assertEqual(owner['section_id'], expected)
                self.assertEqual(owner['reason'], name + (' delivery' if scope == 'delivery-only' else ' sheet'))
                self.assertIn('scope:' + scope, owner['selected_by'])

    def test_snapshot_navigation_and_delivery_use_only_canonical_section_bodies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sections = (_section('stable-first', b'# Same title\nFull first body.\n\n') +
                        _section('stable-second', b'## Same title\nFull second body.\n'))
            _write_document(root, 'current', sections)
            manifest = {'routes': {'generation': {'default_operation': 'prepare',
                'features': [], 'reads': ['current'], 'stages': []}}, 'features': {},
                'operation_contexts': {'prepare': {'reads': [], 'executions': {'authored': []}}}}
            (root / r.execution_routes.MANIFEST).parent.mkdir(parents=True, exist_ok=True)
            (root / r.execution_routes.MANIFEST).write_bytes(c.encoded(manifest))
            ledger = root / 'work/reads.jsonl'
            indexed = r.read_page(route='generation', execution='authored', root=root,
                ledger=ledger, navigation=True, stream=io.StringIO())
            record = root / r.record_path('current')
            original = record.read_bytes()
            record.unlink()
            expanded = r.read_page(snapshot_id=indexed['snapshot'], index_source='current',
                navigation=True, root=root, ledger=ledger, stream=io.StringIO())
            record.write_bytes(original)
            self.assertEqual([row['section_id'] for row in expanded['index'][0]['sections']],
                             ['stable-first', 'stable-second'])
            self.assertEqual([row['selector'] for row in expanded['index'][0]['sections']],
                             ['current#stable-first', 'current#stable-second'])
            self.assertTrue(all('heading' not in row for row in expanded['index'][0]['sections']))
            delivered = r.read_page(snapshot_id=indexed['snapshot'], root=root,
                ledger=ledger, stream=io.StringIO())
            self.assertEqual(''.join(row['text'] for row in delivered['body']).encode(), _body_bytes(sections))
            self.assertIsNotNone(delivered['reading'])


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'config').mkdir()
        (self.root/'notes').mkdir()
        self.manifest = {'operation_contexts': {name: {'reads': ['notes/always'],
            'executions': {mode: [] for mode in r.execution_routes.EXECUTIONS}}
            for name in r.execution_routes.OPERATIONS}, 'routes': {
            'development': {'default_operation':'author', 'features': [], 'reads': ['notes/work'], 'stages': []},
            'generation': {'default_operation':'prepare', 'features': [], 'reads': ['notes/work'], 'stages': []}},
            'features': {'extra': {'reads': ['notes/extra'], 'source_roles': []},
                         'prompt-dialect': {'reads': [], 'source_roles': []}},
            'reading_scopes': {operation: {'documents': {}} for operation in ('adopt', 'withdraw')}}
        (self.root/'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        # Bytes, not text: the read delivers exact bytes on every platform.
        (self.root/'SKILL.md').write_bytes(('# Skill\n\n'+PARAGRAPH+'\n').encode())
        _write_document(self.root, 'notes/always', _section('always', ('# Always\n\n'+PARAGRAPH+'\n').encode()))
        _write_document(self.root, 'notes/work', _section('work', ('# Work\n\n'+PARAGRAPH+'\n').encode()))
        _write_document(self.root, 'notes/extra', _section('extra', ('# Extra\n\n'+PARAGRAPH+'\n').encode()))
        self.ledger = self.root/'work/reads.jsonl'
    def issued(self, route='generation', features=None):
        return r.issue(route, features, root=self.root, ledger=self.ledger,
                       key='1'*32, at='2000-01-01T00:00:00Z', stream=io.StringIO(), execution='dispatcher')
    def record(self, route='generation', features=None):
        return r.build_record(self.issued(route, features), root=self.root, ledgers=[self.ledger])
    def verify(self, record):
        return r.require_route_reading(record,root=self.root,ledgers=[self.ledger],routes={'generation'})
    def test_ledger_reuses_checked_bytes_and_exports_independent_values(self):
        issued = self.issued()
        original = r.ledger_rows(self.ledger)
        with patch.object(c, 'read', wraps=c.read) as read, patch.object(c, 'decode', wraps=c.decode) as decode:
            first = r.ledger_rows(self.ledger)
            second = r.resolve_issuance(issued['reading_key'], ledgers=[self.ledger])
        self.assertEqual(read.call_count, 2)
        self.assertEqual(decode.call_count, 0)
        first[0]['documents'][0]['sections'][0]['sha256'] = '0' * 64
        second['row']['delivery']['bodies'].clear()
        self.assertEqual(r.ledger_rows(self.ledger), original)
        with self.assertRaises(TypeError):
            r._read_ledger(self.ledger).rows[0]['delivery']['bodies'].clear()

    def test_warm_ledger_rejects_same_size_same_mtime_corruption(self):
        self.issued()
        row = r.ledger_rows(self.ledger)[0]
        raw = self.ledger.read_bytes()
        before = self.ledger.stat()
        row['key_sha256'] = 'z' + row['key_sha256'][1:]
        changed = c.encoded(row)
        self.assertEqual(len(changed), len(raw))
        self.ledger.write_bytes(changed)
        os.utime(self.ledger, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, 'invalid SHA-256'):
            r.ledger_rows(self.ledger)
        for changed, error in ((raw[:-1], 'incomplete reading ledger'),
                               (raw + b'\n', 'empty reading ledger row'),
                               (raw[:-2] + b',"cwd":"duplicate"}\n', 'duplicate JSON key')):
            with self.subTest(error=error):
                self.ledger.write_bytes(changed)
                with self.assertRaisesRegex(ValueError, error):
                    r.ledger_rows(self.ledger)

    def test_key_lookup_rechecks_changed_bytes_in_an_unrelated_row(self):
        from read_context import public_call
        selected = self.issued()
        another = r.issue('generation', None, root=self.root, ledger=self.ledger,
                          key='2' * 32, stream=io.StringIO(), execution='dispatcher')
        record = r.draft_record(selected)
        raw = self.ledger.read_bytes()
        before = self.ledger.stat()
        with public_call(), patch.object(r, '_checked_ledger_row', wraps=r._checked_ledger_row) as check:
            issued = r.resolve_issuance(selected['reading_key'], ledgers=[self.ledger])
            self.assertEqual(r._find_row(record, [self.ledger]), issued['row'])
            self.assertEqual(check.call_count, 2)
            key = another['row']['key_sha256'].encode('ascii')
            self.ledger.write_bytes(raw.replace(key, b'z' * len(key)))
            os.utime(self.ledger, ns=(before.st_atime_ns, before.st_mtime_ns))
            with self.assertRaisesRegex(ValueError, 'invalid SHA-256'):
                r.resolve_issuance(selected['reading_key'], ledgers=[self.ledger])

    @unittest.skipUnless(hasattr(os, 'fork'), 'requires POSIX fork')
    def test_child_does_not_inherit_a_held_ledger_cache_lock(self):
        import select
        import signal
        self.issued()
        expected = r.ledger_rows(self.ledger)
        incoming, outgoing = os.pipe()
        lock = r._LEDGER_ROW_CACHE_LOCK
        lock.acquire()
        try:
            child = os.fork()
        finally:
            lock.release()
        if child == 0:
            os.close(incoming)
            try:
                independent = (not r._LEDGER_ROW_CACHE and r._LEDGER_ROW_CACHE_BYTES == 0
                               and r._LEDGER_ROW_CACHE_LOCK is not lock)
                valid = independent and r.ledger_rows(self.ledger) == expected
                os.write(outgoing, b'passed' if valid else b'cache was inherited')
            except BaseException as exc:
                os.write(outgoing, str(exc).encode('utf-8')[:1024])
            finally:
                os.close(outgoing)
                os._exit(0)
        os.close(outgoing)
        try:
            ready, _, _ = select.select([incoming], [], [], 10)
            if not ready:
                os.kill(child, signal.SIGKILL)
                self.fail('forked child blocked on the inherited ledger cache lock')
            self.assertEqual(os.read(incoming, 1024), b'passed')
        finally:
            os.close(incoming)
            os.waitpid(child, 0)
        self.assertEqual(r.ledger_rows(self.ledger), expected)

    def test_warm_ledger_rechecks_current_resource_path_ancestry(self):
        from read_context import public_call
        row = self.issued()['row']
        row['features'] = ['prompt-dialect']
        row['resources'] = {}
        assets = self.root / 'assets'
        assets.mkdir()
        for name in ('prompt-writing-guide', 'prompt-dialects'):
            path = 'assets/' + name + '.json'
            (self.root / path).write_bytes(b'{}')
            metadata = {'status': 'present', 'source_pack': 'synthetic-resource',
                        'path': path, 'sha256': c.digest(b'{}'), 'dialect': None}
            row['resources'][name] = metadata
            row['delivery']['bodies'].append({'body': {'kind': 'resource', 'resource': name,
                **metadata, 'source_sha256': metadata['sha256'], 'size': 2},
                'origin': {'key_sha256': row['key_sha256'], 'snapshot': None},
                'reused_from': None, 'source_body': None})
        self.ledger.write_bytes(c.encoded(row))
        raw = self.ledger.read_bytes()
        with public_call(), patch.object(r, 'ROOT', self.root):
            r.ledger_rows(self.ledger)
            r.resolve_issuance('1' * 32, ledgers=[self.ledger])
            assets.rename(self.root / 'retained-assets')
            try:
                assets.symlink_to(self.root / 'retained-assets', target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest('directory symlink creation is unavailable: ' + str(exc))
            self.assertEqual(self.ledger.read_bytes(), raw)
            with self.assertRaises(ValueError):
                r.ledger_rows(self.ledger)
            with self.assertRaises(ValueError):
                r.resolve_issuance('1' * 32, ledgers=[self.ledger])

    def test_issuance_appends_to_the_exact_locked_ledger_bytes(self):
        issued = self.issued()
        original = (json.dumps(issued['row'], ensure_ascii=False) + '\n').encode('utf-8')
        self.ledger.write_bytes(original)
        r.ledger_rows(self.ledger)
        r.issue('generation', root=self.root, ledger=self.ledger, key='2' * 32,
                at='2000-01-01T00:00:00Z', stream=io.StringIO(), execution='dispatcher')
        self.assertTrue(self.ledger.read_bytes().startswith(original))
        self.assertEqual(len(r.ledger_rows(self.ledger)), 2)

    def test_reused_body_exports_remain_independently_editable(self):
        first = self.issued()
        result = r.read_page(route='generation', features=['extra'], execution='dispatcher',
            root=self.root, ledger=self.ledger, stream=io.StringIO(),
            known_reading_keys=[first['reading_key']])
        published = r.resolve_issuance(result['issued']['reading_key'], ledgers=[self.ledger])
        bodies = result['issued']['row']['delivery']['bodies']
        reused = [item for item in bodies if item['reused_from'] is not None]
        self.assertTrue(reused)
        reused[0]['origin']['key_sha256'] = '0' * 64
        reused[0]['source_body']['sha256'] = '0' * 64
        self.assertEqual(r.resolve_issuance(result['issued']['reading_key'], ledgers=[self.ledger]), published)

    def expanded_index(self, indexed):
        rows = []
        for source in indexed['index']:
            detail = r.read_page(snapshot_id=indexed['snapshot'], index_source=source['selector'],
                navigation=True, root=self.root, ledger=self.ledger, stream=io.StringIO())
            self.assertEqual((detail['body'], detail['reading']), ([], None))
            rows.extend(detail['index'])
        return {**indexed, 'index': rows}
    def test_full_text_and_key(self):
        stream=io.StringIO()
        issued=r.issue('generation',root=self.root,ledger=self.ledger,stream=stream, execution='dispatcher')
        out=stream.getvalue()
        self.assertEqual(['notes/always','notes/work'],[x['document_id'] for x in issued['row']['documents']])
        for name in ('notes/always','notes/work'):
            self.assertIn(_document_bytes(self.root, name).decode('utf-8'), [item['text'] for item in json.loads(out)['body']])
        self.assertEqual(json.loads(out)['reading']['key'], issued['reading_key'])
    def test_route_and_feature_errors_explain_selection_before_delivery(self):
        cases = [
            (r.ROOT, 'generation', ['batch'],
             ["'batch' is a route", "select route 'batch'", 'remove --feature batch']),
            (self.root, 'generation', ['development'],
             ["'development' is a route", "select route 'development'", 'remove --feature development']),
            (self.root, 'extra', [],
             ["'extra' is a feature", 'choose a route from: development, generation', 'include --feature extra']),
            (self.root, 'unlisted-scope', [],
             ['unknown route: unlisted-scope', 'choose a route from: development, generation']),
            (self.root, 'generation', ['unlisted-scope'],
             ['unknown feature: unlisted-scope', 'choose a feature from: extra']),
        ]
        for root, route, features, expected in cases:
            with self.subTest(route=route, features=features):
                acquired = []
                def source(path):
                    acquired.append(path)
                    return (root / path).read_bytes()
                with self.assertRaises(ValueError) as resolved:
                    r.execution_routes.resolve(route, features, execution='dispatcher',
                                               root=root, read_source=source)
                message = str(resolved.exception)
                for fragment in [*expected, r.execution_routes.MANIFEST, 'SKILL.md']:
                    self.assertIn(fragment, message)
                self.assertEqual(acquired, [r.execution_routes.MANIFEST])
                for reader in (r.issue, r.read_page):
                    stream = io.StringIO()
                    with self.assertRaises(ValueError) as rejected:
                        reader(route=route, features=features, execution='dispatcher',
                               root=root, ledger=self.ledger, stream=stream)
                    self.assertEqual(str(rejected.exception), message)
                    self.assertEqual(stream.getvalue(), '')
                    self.assertFalse(self.ledger.exists())
                    self.assertFalse((self.ledger.parent / 'reading-snapshots').exists())
                    self.assertFalse((self.ledger.parent / 'readings').exists())
        corrected = r.read_page(route='development', features=['extra'], execution='dispatcher',
                                root=self.root, ledger=self.ledger, stream=io.StringIO())
        self.assertEqual(corrected['issued']['row']['route'], 'development')
        self.assertEqual(corrected['issued']['row']['features'], ['extra'])
        self.assertEqual([item['metadata']['document_id'] for item in corrected['body']],
                         ['notes/always', 'notes/work', 'notes/extra'])
    def test_only_a_failed_resource_blocks_a_reading(self):
        self.manifest['features']['prompt-dialect'] = {'reads': [], 'source_roles': []}
        (self.root/'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        other = {'severity': 'error', 'code': 'record-conflict', 'message': 'another pack'}
        failed = {'severity': 'error', 'code': 'resource-conflict', 'resource': 'prompt-dialects',
                  'pack_ids': ['pack-b'], 'message': 'packs disagree'}
        line = 'warning: pack pack-b is invalid (lock-extra-files: files not in pack.lock.json)'
        def catalog(*diagnostics):
            return RuntimePackCatalog(fingerprint='synthetic-empty', active_pack_count=0,
                                      entries=(), phrases={}, profiles={}, resources={},
                                      assets_by_canonical_record={}, diagnostics=diagnostics,
                                      warnings=(line,))
        with patch('catalog_retrieval.runtime.load_pack_catalog', return_value=catalog(other)):
            manifest, _ = r.capture('generation', ['prompt-dialect'], root=self.root, execution='dispatcher')
        self.assertEqual(manifest['resources'], {'prompt-writing-guide': {'status': 'unavailable'},
                                                 'prompt-dialects': {'status': 'unavailable'}})
        with patch('catalog_retrieval.runtime.load_pack_catalog', return_value=catalog(other, failed)):
            with self.assertRaisesRegex(ValueError, '^warning: pack pack-b is invalid'):
                r.capture('generation', ['prompt-dialect'], root=self.root, execution='dispatcher')

    def test_saved_request_operations_deliver_their_contract_without_all_authoring_families(self):
        self.manifest['features']['prompt-dialect'] = {'reads': [], 'source_roles': []}
        (self.root / r.execution_routes.MANIFEST).write_bytes(c.encoded(self.manifest))
        for operation in ('execute', 'review'):
            with self.subTest(operation=operation), patch.object(r, '_live_resource_reader',
                    side_effect=AssertionError('A saved request must not resolve live authoring resources')):
                issued = r.issue('generation', ['prompt-dialect'], root=self.root,
                    operation=operation, execution='external', ledger=self.ledger, stream=io.StringIO())
                record = r.draft_record(issued)
                self.assertEqual(record['resources'], {})
                self.assertIsNone(record['model'])
                verified = r.require_route_reading(record, root=self.root, ledgers=[self.ledger],
                    operation=operation, execution='external')
                self.assertEqual(sum(item['body']['size'] for item in verified['delivery']['bodies']),
                    sum(section['size'] for document in record['documents'] for section in document['sections']))

    def test_saved_request_reading_action_uses_saved_task_without_live_model_selection(self):
        from types import SimpleNamespace
        loaded = SimpleNamespace(prepared={'run': 'saved-run', 'task': {
            'route': 'generation', 'execution': 'external', 'features': ['body-plan', 'prompt-dialect']}})
        for operation in ('execute', 'review'):
            action = r.operation_reading_action(self.root, 'saved-run', operation=operation, loaded=loaded)
            self.assertEqual(action['command'], 'read')
            self.assertEqual(action['argv'][action['argv'].index('--operation') + 1], operation)
            self.assertEqual(action['argv'][action['argv'].index('--execution') + 1], 'external')
            self.assertNotIn('--model', action['argv'])
            self.assertNotIn('--model-file', action['argv'])
            argv = action['argv']
            self.assertIn('--all', argv)
            self.assertEqual(argv[argv.index('--view') + 1], 'text')
            self.assertEqual(argv[argv.index('--page-bytes') + 1], 'auto')
            self.assertEqual([argv[index + 1] for index, word in enumerate(argv) if word == '--feature'],
                             ['body-plan', 'prompt-dialect'])
        with self.assertRaisesRegex(ValueError, 'another run'):
            r.operation_reading_action(self.root, 'different-run', operation='review', loaded=loaded)
    def test_skill_names_every_route_and_feature(self):
        # The agent picks ROUTE and --feature from the list SKILL.md carries.
        self.assertEqual(r.execution_routes.unnamed(self.manifest,
            'route `generation`, features `extra` and `prompt-dialect`'),['development'])
        report=r.execution_routes.validate()
        self.assertEqual((report['ok'],report['errors']),(True,[]))
    def test_species_doctrine_comes_only_with_body_plan(self):
        manifest=c.load(r.ROOT/r.execution_routes.MANIFEST)
        species={'references/morphology-and-species-contracts','references/species-architecture'}
        carriers={name for group in ('features','routes') for name,entry in manifest[group].items()
                  if species & set(entry['reads'])}
        self.assertEqual(carriers,{'body-plan'})
        self.assertEqual(manifest['features']['recurring-identity']['reads'],[
            'references/character-identity-contract',
            'references/runtime/prompt-vocabulary',
        ])
    def test_a_route_reads_its_complete_operation_and_specialists(self):
        manifest = c.load(r.ROOT/r.execution_routes.MANIFEST)
        authored = r.execution_routes.resolve('prompt-only', execution='authored')
        expected = manifest['operation_contexts']['author']['reads'] + manifest['routes']['prompt-only']['reads']
        expected += manifest['operation_contexts']['author']['executions']['authored']
        expected += manifest['features']['render-contract']['reads']
        self.assertEqual({row['document_id'] for row in authored['reads']}, set(expected))
        self.assertEqual(authored['operation'], 'author')
        prepared = r.execution_routes.resolve('repose', execution='dispatcher')
        self.assertEqual(prepared['operation'], 'prepare')
        self.assertEqual(prepared['features'], ['generation-package','prompt-dialect','reference-delivery','render-contract','studio'])
        package = 'references/runtime/generation-package'
        self.assertIn(package, {row['document_id'] for row in prepared['reads']})
        external = r.execution_routes.resolve('generation', execution='external', operation='execute')
        paths = {row['document_id'] for row in external['reads']}
        self.assertIn('references/runtime/production-external-execution', paths)
        self.assertNotIn('references/runtime/production-dispatch', paths)
        self.assertNotIn(package, paths)
        packaged = r.execution_routes.resolve('generation', ['generation-package'], execution='external')
        self.assertIn(package, {row['document_id'] for row in packaged['reads']})
        self.assertNotIn('references/runtime/production-dispatch', {row['document_id'] for row in packaged['reads']})
        ordinary = r.execution_routes.resolve('generation', execution='external', operation='prepare')
        paths = {row['document_id'] for row in ordinary['reads']}
        self.assertIn('references/runtime/production-diagnostic-navigation', paths)
        self.assertNotIn('references/runtime/production-diagnostics', paths)
        self.assertNotIn('references/runtime/studio-placement', paths)
        placement = r.execution_routes.resolve('generation', ['studio-placement'], execution='external', operation='adopt',
                                              scope='studio-slot', source_kind='production-candidate')
        self.assertIn('references/runtime/studio-placement', {row['document_id'] for row in placement['reads']})
        self.assertEqual(placement['read_owners']['references/runtime/studio-placement'], ['feature:studio-placement'])
    def test_package_reading_requires_its_complete_artifact_contract(self):
        plain = r.issue('generation', execution='external', ledger=self.ledger, stream=io.StringIO())
        record = r.build_record(plain, ledgers=[self.ledger])
        with self.assertRaisesRegex(ValueError, 'features do not cover'):
            r.require_route_reading(record, execution='external', operation='prepare',
                features=['generation-package'], ledgers=[self.ledger])
        selected = r.issue('generation', ['generation-package'], execution='external',
                           ledger=self.ledger, stream=io.StringIO())
        record = r.build_record(selected, ledgers=[self.ledger])
        r.require_route_reading(record, execution='external', operation='prepare',
            features=['generation-package'], ledgers=[self.ledger])
        with self.assertRaisesRegex(ValueError, 'documents do not cover'):
            r.require_route_reading(record, execution='dispatcher', operation='execute',
                features=['generation-package'], ledgers=[self.ledger])
    def test_delivery_record_is_complete_at_issuance(self):
        issued = self.issued()
        record = r.draft_record(issued)
        self.assertEqual(set(record), r.MANIFEST_FIELDS | {'reading_key'})
        self.assertEqual(record['documents'], issued['row']['documents'])
        self.assertEqual(record['operation'], 'prepare')
        self.verify(record)
    def test_delivered_feature_superset_covers_current_selected_features(self):
        record = self.record(features=['extra'])
        r.require_route_reading(record, root=self.root, ledgers=[self.ledger], features=[])
        narrow = r.issue('generation', root=self.root, ledger=self.ledger, stream=io.StringIO(), execution='dispatcher')
        with self.assertRaisesRegex(ValueError, 'features do not cover'):
            r.require_route_reading(r.draft_record(narrow), root=self.root, ledgers=[self.ledger], features=['extra'])
    def test_delivery_record_is_published_from_its_issuance(self):
        issued = self.issued()
        path = r.write_draft(issued, self.ledger)
        original = path.read_bytes()
        self.assertEqual(r.write_draft(issued, self.ledger), path)
        self.assertEqual(path.read_bytes(), original)
        changed = c.load(path); changed['documents'][0]['sections'][0]['sha256'] = '0' * 64
        path.write_bytes(c.encoded(changed))
        with self.assertRaisesRegex(ValueError, 'differs from its issuance'):
            r.write_draft(issued, self.ledger)
    def test_cli_default_index_and_selected_pages_cover_complete_bodies_before_issuance(self):
        env={k:v for k,v in os.environ.items() if k!='CPB_READS_LEDGER'}
        state=self.root/'runtime'
        argv=[sys.executable,str(r.ROOT/'scripts/execution_routes.py'),'read','development',
              '--execution','authored',
              '--root',str(self.root),'--state-file',str(state/'state.json'),
              '--cache-dir',str(state/'cache'),'--managed-root',str(state/'managed')]
        ledger=self.root/'work/reads.jsonl'
        indexed=json.loads(self.cli_read(argv,cwd=self.root,environment=env))
        self.assertEqual(indexed['mode'],'index')
        self.assertEqual(indexed['body'],[])
        self.assertIsNone(indexed['reading'])
        self.assertIsNone(indexed['context_reuse'])
        self.assertEqual(indexed['progress']['delivered_bytes'],0)
        self.assertFalse(indexed['same_context_required'])
        self.assertFalse(ledger.exists())
        argv=indexed['actions']['next']['argv']
        self.assertIn('--all', argv)
        self.assertNotIn('--section', argv)
        delivered={}
        for page_number in range(64):
            output=self.cli_read(argv,cwd=self.root,environment=env)
            result=json.loads(output)
            page_bytes=0
            for segment in result['body']:
                header=segment['metadata']
                body=segment['text'].encode('utf-8')
                key=(header['kind'], header.get('document_id', header.get('path')), header.get('section_id'))
                self.assertEqual(len(body),header['end']-header['start'])
                self.assertEqual(len(delivered.get(key,b'')),header['start'])
                delivered[key]=delivered.get(key,b'')+body
                page_bytes+=len(body)
            self.assertLessEqual(page_bytes,r.DEFAULT_PAGE_BYTES)
            self.assertGreater(page_bytes,0)
            actions=result['actions']
            if result['reading'] is not None:
                break
            self.assertIsNone(result['reading'])
            self.assertIsNone(result['context_reuse'])
            self.assertFalse(ledger.exists())
            self.assertFalse((self.root/'work/readings').exists())
            argv=(actions['continue'] or actions['all'])['argv']
            self.assertEqual(argv[argv.index('--page-bytes')+1],str(r.DEFAULT_PAGE_BYTES))
        else:
            self.fail('Default continuation did not finish the route reading')
        self.assertGreater(page_number,0)
        self.assertTrue(result['reading']['record'].startswith('work/readings/development-'))
        draft=c.load(self.root/result['reading']['record'])
        self.assertEqual((draft['route'],draft['operation']),('development','author'))
        for document in draft['documents']:
            source = _document(r.ROOT, document['document_id'])
            for selected in document['sections']:
                section = source.section(selected['section_id'])
                self.assertEqual(delivered[('document-section', document['document_id'], section.section_id)], section.raw)
                self.assertEqual(selected, section.metadata())
        r.require_route_reading(draft,root=r.ROOT,ledgers=[ledger])

    def test_each_operation_delivers_its_complete_contract(self):
        required = {
            ('author', 'authored'): {'references/runtime/authoring-work', 'references/runtime/production-authoring',
                'references/runtime/production-authored-storage', 'references/runtime/production-direction'},
            ('save', 'authored'): {'references/runtime/authoring-work', 'references/runtime/production-authored-storage'},
            ('prepare', 'dispatcher'): {'references/runtime/authoring-work', 'references/runtime/production-preparation',
                'references/runtime/production-diagnostic-navigation'},
            ('prepare', 'external'): {'references/runtime/authoring-work', 'references/runtime/production-image-inputs',
                'references/runtime/production-external-inputs'},
            ('execute', 'dispatcher'): {'references/runtime/production-dispatch', 'references/runtime/production-permissions',
                'references/runtime/production-request-execution', 'references/runtime/production-recovery'},
            ('execute', 'external'): {'references/runtime/production-external-execution', 'references/runtime/production-permissions',
                'references/runtime/production-request-execution', 'references/runtime/production-recovery'},
            ('review', 'external'): {'references/runtime/authoring-work', 'references/runtime/production-review'},
            ('review', 'authored'): {'references/runtime/authoring-work', 'references/runtime/production-authored-storage'},
        }
        for (operation, execution), names in required.items():
            with self.subTest(operation=operation, execution=execution):
                manifest, bodies = r.capture('development', operation=operation, execution=execution)
                received = {}
                for meta, body in bodies:
                    if meta['kind'] == 'document-section':
                        received.setdefault(meta['document_id'], []).append((meta, body))
                self.assertEqual(manifest['execution'], execution)
                for name in names:
                    self.assertIn(name, received)
                    if not ((operation == 'execute' and name == 'references/runtime/production-permissions')
                            or (operation == 'review' and name == 'references/runtime/authoring-work')):
                        self.assertEqual(b''.join(body for _, body in received[name]), _document_bytes(r.ROOT, name))
                for document in manifest['documents']:
                    source = _document(r.ROOT, document['document_id'])
                    self.assertEqual(b''.join(body for _, body in received[document['document_id']]),
                                     _selected_bytes(r.ROOT, document))
                    for meta, body in received[document['document_id']]:
                        section = source.section(meta['section_id'])
                        self.assertEqual(body, section.raw)
                        self.assertEqual(meta['sha256'], c.digest(body))
                        self.assertEqual(meta['size'], len(body))
                if execution != 'dispatcher':
                    self.assertNotIn('references/runtime/production-dispatch', received)
        _, bodies = r.capture('prompt-only', operation='author', execution='authored')
        received = {meta['document_id'] for meta, _ in bodies if meta['kind'] == 'document-section'}
        self.assertFalse({'references/runtime/production-dispatch', 'references/runtime/production-adoption',
                          'references/runtime/production-external-inputs'} & received)

    def cli_read(self, argv, *, cwd, environment):
        run = subprocess.run(argv, cwd=cwd, env=environment, capture_output=True,
                             text=True, encoding='utf-8', check=False)
        self.assertEqual(run.returncode, 0, run.stdout[-2000:] + run.stderr)
        return run.stdout

    @classmethod
    def paged_installation(cls):
        """Own real CLI sources with a bounded synthetic corpus for process contracts."""
        retained = cls.__dict__.get('_paged_installation')
        if retained is not None:
            return retained
        import shutil

        temporary = tempfile.TemporaryDirectory(prefix='cpb-paged-installation-')
        cls.addClassCleanup(temporary.cleanup)
        base = Path(temporary.name)
        installation = base / "Synthetic installation with spaces and an apostrophe's"
        shutil.copytree(r.ROOT / 'scripts', installation / 'scripts',
                        ignore=shutil.ignore_patterns('__pycache__', 'test_*.py', '*_test.py', '*_fixtures.py'))
        for relative in ('config/pack-initialization.json', 'config/default-pack-state.json',
                         'schemas/pack-state.schema.json'):
            target = installation / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(r.ROOT / relative, target)
        documents = {
            'references/testing/paged-operation': ('operation', 140),
            'references/testing/paged-route': ('route', 90),
            'references/testing/paged-studio': ('studio', 2),
        }
        for identifier, (section, repeats) in documents.items():
            body = ('# Synthetic ' + section + ' reading\n\n' + (PARAGRAPH + '\n') * repeats).encode('utf-8')
            _write_document(installation, identifier, _section(section, body))
        manifest = c.load(r.ROOT / 'config/execution-routes.json')
        manifest['operation_contexts']['author']['reads'] = ['references/testing/paged-operation']
        manifest['operation_contexts']['author']['executions']['authored'] = []
        manifest['routes']['development']['reads'] = ['references/testing/paged-route']
        manifest['features']['studio']['reads'] = ['references/testing/paged-studio']
        (installation / 'config/execution-routes.json').write_bytes(c.encoded(manifest))
        cls._paged_installation = installation
        cls.addClassCleanup(delattr, cls, '_paged_installation')
        return installation

    def cli_reading_actions(self, output, *, installation, studio, ledger, runtime, roots, page_bytes):
        actions = json.loads(output)['actions']
        self.assertIn('replay', actions)
        expected_actions = {'continue', 'next', 'replay', 'restart', 'index'}
        if json.loads(output)['mode'] == 'index':
            expected_actions.add('all')
        self.assertEqual(set(actions), expected_actions)
        self.assertIn('restart', actions)
        for name, action in actions.items():
            if action is None:
                self.assertIn(name, {'continue', 'next', 'replay'})
                continue
            self.assertEqual(set(action), {'argv', 'command', 'reason'})
            argv = action['argv']
            self.assertEqual(argv[:3], [os.path.abspath(sys.executable),
                                       str(installation / 'scripts/execution_routes.py'), 'read'])
            self.assertTrue(action['reason'].strip())
            self.assertEqual(action['command'], 'read')
            expected = {'--root': str(studio), '--reading-ledger': str(ledger),
                        '--page-bytes': str(page_bytes)}
            for option, value in expected.items():
                self.assertEqual(argv.count(option), 1, argv)
                self.assertEqual(argv[argv.index(option) + 1], value, argv)
            for option in [*runtime, '--pack-root', '--discovery-root']:
                self.assertNotIn(option, argv)
            option = '--snapshot' if name in {'next', 'index', 'all'} else '--' + name
            self.assertEqual(argv.count(option), 1, argv)
            if name in {'next', 'all'}:
                self.assertIn('--all', argv)
            for fixed in ('development', '--feature', '--model', '--dialect'):
                self.assertNotIn(fixed, argv[3:])
        return actions

    def cli_reading_record(self, output, *, installation, studio, ledger):
        result = json.loads(output)
        self.assertIsNone(result['actions']['continue'])
        path = Path(result['reading']['record'])
        if not path.is_absolute():
            path = studio / path
        record = c.load(path)
        r.require_route_reading(record, root=installation, ledgers=[ledger], routes={'development'})
        self.assertEqual(record['operation'], 'author')
        return path, record

    def exercise_cli_paged_actions(self, *, explicit):
        import studio_workspace as studio_runtime

        installation = self.paged_installation()
        studio = self.root / "Studio with spaces and an apostrophe's"
        studio_runtime.init(studio, 'paged-reading', 'Paged reading fixture')
        first_cwd = studio / 'work/first caller' if not explicit else self.root / 'first caller'
        second_cwd = self.root / 'different caller'
        first_cwd.mkdir(parents=True)
        second_cwd.mkdir()
        home = self.root / 'initial default home'
        environment = {k: v for k, v in os.environ.items() if k != 'CPB_READS_LEDGER'}
        environment.update(CPB_HOME=str(home), PATH='')
        environment.pop('PYTHONDONTWRITEBYTECODE', None)
        page_bytes = 8192
        base = [sys.executable, str(installation / 'scripts/execution_routes.py'), 'read']
        start = [*base, 'development', '--execution', 'authored', '--all', '--page-bytes', str(page_bytes)]
        roots = []
        if explicit:
            selected = self.root / 'selected runtime with spaces'
            runtime = {'--state-file': str(selected / 'state.json'),
                       '--cache-dir': str(selected / 'cache'),
                       '--managed-root': str(selected / 'managed')}
            roots = [self.root / "first root's $literal", self.root / 'second root & extra']
            for path in roots:
                path.mkdir()
            start.extend(['--root', str(studio), '--feature', 'studio'])
            start.extend(word for option, value in runtime.items() for word in (option, value))
            start.extend(word for path in roots for word in ('--pack-root', str(path)))
            relative_ledger = Path('relative ledger') / 'reading evidence.jsonl'
            environment['CPB_READS_LEDGER'] = str(relative_ledger)
            ledger = first_cwd / relative_ledger
        else:
            runtime = {'--state-file': str(home / 'pack-state.json'),
                       '--cache-dir': str(home / 'cache'),
                       '--managed-root': str(home / 'packs')}
            ledger = studio / 'work/reads.jsonl'
        runtime = {option: str(Path(value).resolve()) for option, value in runtime.items()}
        roots = [path.resolve() for path in roots]
        expected = dict(installation=installation, studio=studio, ledger=ledger, runtime=runtime,
                        roots=roots, page_bytes=page_bytes)
        output = self.cli_read(start, cwd=first_cwd, environment=environment)
        actions = self.cli_reading_actions(output, **expected)
        self.assertIn('continue', actions)
        self.assertFalse(ledger.exists())
        cursor = json.loads(output)['cursor']
        snapshot_path = ledger.parent / 'reading-snapshots' / cursor.split(':')[0] / 'snapshot.json'
        snapshot_bytes = snapshot_path.read_bytes()
        snapshot = json.loads(snapshot_bytes)
        self.assertEqual(set(snapshot), {'manifest', 'root', 'runtime', 'task_id', 'model_file', 'nonce', 'bodies',
                                         'required_bodies', 'reused_bodies', 'known_readings', 'context_keys', 'read_owners', 'section_owners'})
        self.assertIsNone(snapshot['task_id'])
        self.assertEqual(snapshot['runtime'], {
            'state_file': runtime['--state-file'], 'cache_dir': runtime['--cache-dir'],
            'managed_root': runtime['--managed-root'],
            'discovery_roots': [str(installation / 'packs'), runtime['--managed-root'],
                                *[str(path) for path in roots]]})

        # Each offered argv runs unchanged in another cwd with different ambient
        # settings and no Python alias on PATH. The saved context owns this read.
        other_home = self.root / 'different ambient home'
        other_ledger = second_cwd / 'unrelated reads.jsonl'
        continued_environment = {**environment, 'CPB_HOME': str(other_home),
                                 'CPB_READS_LEDGER': str(other_ledger)}
        replay = self.cli_read(actions['replay']['argv'], cwd=second_cwd,
                               environment=continued_environment)
        headers = lambda text: [segment['metadata'] for segment in json.loads(text)['body']]
        self.assertEqual(headers(replay), headers(output))
        self.cli_reading_actions(replay, **expected)
        output = self.cli_read(actions['continue']['argv'], cwd=second_cwd,
                               environment=continued_environment)
        continuation_pages = 1
        self.assertTrue(any(header['start'] > 0 for header in headers(output)),
                        'The first continuation must split a synthetic section across processes.')
        actions = self.cli_reading_actions(output, **expected)
        if explicit:
            # A manually supplied cursor may omit runtime selectors. The next
            # offered commands must still name the runtime stored in the snapshot.
            self.assertIn('continue', actions)
            cursor = json.loads(output)['cursor']
            output = self.cli_read([*base, '--continue', cursor, '--root', str(studio),
                                    '--reading-ledger', str(ledger), '--page-bytes', str(page_bytes)],
                                   cwd=second_cwd, environment=continued_environment)
            continuation_pages += 1
            actions = self.cli_reading_actions(output, **expected)
        for _ in range(64):
            if actions['continue'] is None:
                break
            output = self.cli_read(actions['continue']['argv'], cwd=second_cwd,
                                   environment=continued_environment)
            continuation_pages += 1
            actions = self.cli_reading_actions(output, **expected)
        else:
            self.fail('Returned continuation commands did not finish the route reading')
        self.assertEqual(set(actions), {'continue', 'next', 'replay', 'restart', 'index'})
        self.assertIsNone(actions['continue'])
        self.assertGreaterEqual(continuation_pages, 3)
        path, record = self.cli_reading_record(output, installation=installation, studio=studio, ledger=ledger)
        self.assertEqual(record['features'], ['studio'] if explicit else [])
        first_record_bytes = path.read_bytes()
        replay = self.cli_read(actions['replay']['argv'], cwd=second_cwd,
                               environment=continued_environment)
        self.assertIsNone(self.cli_reading_actions(replay, **expected)['continue'])
        _, replay_record = self.cli_reading_record(replay, installation=installation, studio=studio, ledger=ledger)
        self.assertNotEqual(record['reading_key'], replay_record['reading_key'])
        self.assertEqual(path.read_bytes(), first_record_bytes)
        r.require_route_reading(record, root=installation, ledgers=[ledger])
        self.assertEqual(len(r.ledger_rows(ledger)), 2)
        reuse = json.loads(output)['context_reuse']
        reused = self.cli_read(reuse['operations']['author']['argv'], cwd=second_cwd,
                               environment=continued_environment)
        self.assertIsNone(json.loads(reused)['reading'])
        self.assertEqual(json.loads(reused)['mode'], 'index')
        reused = self.cli_read(json.loads(reused)['actions']['all']['argv'], cwd=second_cwd,
                               environment=continued_environment)
        reused_path, reused_record = self.cli_reading_record(reused, installation=installation, studio=studio, ledger=ledger)
        self.assertEqual(reused_record['documents'], record['documents'])
        self.assertNotEqual(reused_record['reading_key'], record['reading_key'])
        self.assertNotEqual(reused_path, path)
        self.assertEqual(json.loads(reused)['body'], [])
        self.assertEqual(json.loads(reused)['progress']['total_bytes'], 0)
        before = ledger.read_bytes()
        restart_action = json.loads(reused)['actions']['restart']
        self.assertNotIn('--known-reading', restart_action['argv'])
        restart = self.cli_read(restart_action['argv'], cwd=second_cwd,
                                environment=continued_environment)
        self.assertEqual(json.loads(restart)['mode'], 'index')
        self.assertEqual(json.loads(restart)['body'], [])
        self.assertIsNone(json.loads(restart)['reading'])
        self.cli_reading_actions(restart, **expected)
        restart = self.cli_read(json.loads(restart)['actions']['all']['argv'], cwd=second_cwd,
                                environment=continued_environment)
        restarted_headers = headers(restart)
        self.assertEqual(restarted_headers[0]['start'], 0)
        self.assertEqual(json.loads(restart)['progress']['reused_bytes'], 0)
        self.assertNotEqual(restarted_headers[0]['snapshot'], cursor.split(':')[0])
        self.cli_reading_actions(restart, **expected)
        self.assertEqual(ledger.read_bytes(), before)
        self.assertEqual(snapshot_path.read_bytes(), snapshot_bytes)
        self.assertFalse(other_ledger.exists())
        self.assertFalse((other_home / 'pack-state.json').exists())

    def test_cli_paged_actions_keep_explicit_runtime_roots_and_custom_ledger(self):
        self.exercise_cli_paged_actions(explicit=True)

    def test_cli_paged_actions_keep_default_runtime_and_discovered_studio(self):
        self.exercise_cli_paged_actions(explicit=False)

    def test_cursor_cli_rejects_start_selectors_before_model_lookup(self):
        import contextlib
        cases = [('development', '--continue', 'synthetic-cursor'),
                 ('--continue', 'synthetic-cursor', '--feature', 'extra'),
                 ('--continue', 'synthetic-cursor', '--model', 'synthetic-missing-model'),
                 ('--replay', 'synthetic-cursor', '--dialect', 'synthetic-family')]
        for words in cases:
            with self.subTest(words=words):
                args, parser = self.read_args(*words)
                with patch.object(r, '_selected_model') as lookup, contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises((ValueError, SystemExit)):
                        r.read_command(args, parser)
                lookup.assert_not_called()
        self.assertFalse((self.root / 'work/reading-snapshots').exists())

    def test_explicit_ledger_is_a_current_reading_location(self):
        import contextlib
        ledger = self.root / 'selected ledger/reads.jsonl'
        args, parser = self.read_args('development', '--all', '--reading-ledger', str(ledger), '--page-bytes', '1000000')
        with contextlib.redirect_stdout(io.StringIO()):
            result = r.read_command(args, parser)
        self.assertTrue(ledger.is_file())
        self.assertEqual(result['issued']['row']['route'], 'development')
        self.assertEqual(set(result['context_reuse']['operations']), {'author'})
        self.assertIn(str(ledger), result['context_reuse']['operations']['author']['argv'])

    def family_catalog(self):
        pack=self.root/'pack';(pack/'resources').mkdir(parents=True)
        rule='Synthetic rule for {} gives the rendition one clear priority and records it in the delivered prompt.'
        guide={'format':'synthetic','name':'Synthetic guide','description':'Synthetic fixture.','sections':[
            {'id':'every','title':'Every family','rules':[rule.format('every family')]},
            {'id':'first','title':'First family','dialects':['family-a'],'rules':[rule.format('the first family')]},
            {'id':'second','title':'Second family','dialects':['family-b'],'rules':[rule.format('the second family')]}]}
        family=lambda name:{'id':name,'name':name,'description':'Synthetic family.','tag_separator':', ',
                            'vocabularies':['synthetic'],
                            'block_order':['subject','scene']}
        dialects={'format':'character-prompt-builder-prompt-dialects','name':'Synthetic dialects',
                  'description':'Synthetic fixture.','dialects':[family('family-a'),family('family-b')]}
        (pack/'resources/guide.json').write_text(json.dumps(guide), encoding='utf-8')
        (pack/'resources/dialects.json').write_text(json.dumps(dialects), encoding='utf-8')
        self.manifest['features']['prompt-dialect']={'reads':[],'source_roles':[]}
        (self.root/'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        named=lambda name,relative:RuntimePackResource(name=name,path=pack/relative,media_type='application/json',
                                                       source_pack='synthetic-pack',relative_path=relative)
        catalog=RuntimePackCatalog(fingerprint='synthetic-family',active_pack_count=1,
                                   entries=(),phrases={},profiles={},assets_by_canonical_record={},diagnostics=(),
                                   resources={'prompt-writing-guide':named('prompt-writing-guide','resources/guide.json'),
                                              'prompt-dialects':named('prompt-dialects','resources/dialects.json')},
                                   pack_roots={'synthetic-pack':pack})
        return patch('catalog_retrieval.runtime.load_pack_catalog',return_value=catalog),guide
    def family_record(self, dialect, section):
        stream = io.StringIO()
        issued = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                         stream=stream, dialect=dialect, execution='dispatcher')
        return r.draft_record(issued), stream.getvalue()
    def test_model_family_reading_preserves_the_complete_selected_scope(self):
        catalog, self.guide = self.family_catalog()
        with catalog:
            record, out = self.family_record('family-a', 1)
            self.assertIn(self.guide['sections'][0]['rules'][0], out)
            self.assertIn(self.guide['sections'][1]['rules'][0], out)
            self.assertNotIn(self.guide['sections'][2]['rules'][0], out)
            self.assertEqual({row['dialect'] for row in record['resources'].values()}, {'family-a'})
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger], dialect='family-a')
            with self.assertRaisesRegex(ValueError, 'read the current model'):
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger], dialect='family-b')
            universal, out = self.family_record(None, 0)
            self.assertNotIn(self.guide['sections'][1]['rules'][0], out)
            r.require_route_reading(universal, root=self.root, ledgers=[self.ledger], dialect=None)
            with self.assertRaisesRegex(ValueError, 'read the current model'):
                r.require_route_reading(universal, root=self.root, ledgers=[self.ledger], dialect='family-a')
    def read_command_to_completion(self,args,parser,*,bodies=None):
        result=r.read_command(args,parser)
        if bodies is not None:bodies.extend(result['body'])
        while result['reading'] is None:
            args=parser.parse_args((result['actions']['continue'] or result['actions']['all'])['argv'][3:])
            result=r.read_command(args,parser)
            if bodies is not None:bodies.extend(result['body'])
        return result
    def test_read_command_without_a_target_selects_neutral_guidance(self):
        import contextlib
        catalog,self.guide=self.family_catalog()
        out=io.StringIO();bodies=[]
        with catalog,patch.dict(os.environ),contextlib.redirect_stdout(out):
            os.environ.pop('CPB_READS_LEDGER',None)
            result=self.read_command_to_completion(*self.read_args('generation'),bodies=bodies)
        draft=c.load(self.root/result['reading']['record'])
        self.assertEqual({x['dialect'] for x in draft['resources'].values()},{None})
        delivered=''.join(segment['text'] for segment in bodies)
        self.assertIn(self.guide['sections'][0]['rules'][0],delivered)
        for section in self.guide['sections'][1:]:
            self.assertNotIn(section['rules'][0],delivered)
    def test_paged_family_reading_issues_its_family(self):
        catalog,self.guide=self.family_catalog()
        with catalog:
            stream=io.StringIO()
            result=r.read_page(route='generation',features=['prompt-dialect'],page_bytes=300,dialect='family-a',
                               root=self.root,ledger=self.ledger,stream=stream, execution='dispatcher')
            while 'issued' not in result:
                result=r.read_page(cursor=result['cursor'],page_bytes=300,root=self.root,ledger=self.ledger,stream=stream)
        self.assertNotIn(self.guide['sections'][2]['rules'][0],stream.getvalue())
        self.assertEqual({x['dialect'] for x in result['issued']['row']['resources'].values()},{'family-a'})
    def test_read_command_takes_the_family_from_the_model_record(self):
        import argparse
        import contextlib
        import generation_references as prepare_generation_references
        catalog,self.guide=self.family_catalog()
        parser=argparse.ArgumentParser();r.add_read_arguments(parser)
        state=self.root/'runtime'
        args=parser.parse_args(['generation','--execution','dispatcher','--root',str(self.root),'--model','synthetic-model',
                                '--state-file',str(state/'state.json'),'--cache-dir',str(state/'cache'),
                                '--managed-root',str(state/'managed')])
        out=io.StringIO()
        from model_prompt_input_fixtures import prompt_input
        record=('synthetic-model',{'id':'synthetic-model','prompt_dialect':'family-b',
                'prompt_input':prompt_input('tag-based',vocabularies=('synthetic',))})
        with (catalog,patch.object(prepare_generation_references,'resolve_model_record',return_value=record),
              patch.dict(os.environ),contextlib.redirect_stdout(out)):
            os.environ.pop('CPB_READS_LEDGER',None)
            result=self.read_command_to_completion(args,parser)
        self.assertNotIn(self.guide['sections'][1]['rules'][0],out.getvalue())
        draft=c.load(self.root/result['reading']['record'])
        self.assertEqual({x['dialect'] for x in draft['resources'].values()},{'family-b'})
        self.assertEqual(draft['model']['id'], 'synthetic-model')
        self.assertEqual(draft['model']['record_sha256'], c.content_id(record[1]))

    def test_selected_model_and_service_guidance_cannot_change_under_a_receipt(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, _ = self.family_catalog()
        self.enterContext(catalog)
        model = {'id': 'synthetic-renderer',
                 'prompt_input': prompt_input('descriptive'),
                 'offerings': [{'service': 'interface-a', 'model_identifier': 'render-a'},
                               {'service': 'interface-b', 'model_identifier': 'render-b'}]}
        with patch.object(r, '_selected_model', return_value=(model['id'], model)):
            output = io.StringIO()
            issued = r.issue('generation', root=self.root, ledger=self.ledger,
                             model=model['id'], service='interface-a', stream=output, execution='dispatcher')
        record = r.draft_record(issued)
        self.assertIn('render-a', output.getvalue())
        self.assertNotIn('render-b', output.getvalue())
        r.require_model_reading(record, model_record=model, service='interface-a', resource_reader=r._live_resource_reader())
        with self.assertRaisesRegex(ValueError, 'different service'):
            r.require_model_reading(record, model_record=model, service='interface-b', resource_reader=r._live_resource_reader())
        changed = copy.deepcopy(model); changed['recommended_positive_prompt'] = 'A changed recommendation.'
        with self.assertRaisesRegex(ValueError, 'model edition'):
            r.require_model_reading(record, model_record=changed, service='interface-a', resource_reader=r._live_resource_reader())

    def test_complete_model_guidance_covers_a_selected_offering(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, _ = self.family_catalog()
        self.enterContext(catalog)
        model = {'id': 'synthetic-options',
                 'prompt_input': prompt_input('descriptive'),
                 'offerings': [{'service': 'interface-a', 'model_identifier': 'render-a'},
                               {'service': 'interface-b', 'model_identifier': 'render-b'}]}
        with patch.object(r, '_selected_model', return_value=(model['id'], model)):
            issued = r.issue('generation', root=self.root, ledger=self.ledger,
                             model=model['id'], stream=io.StringIO(), execution='dispatcher')
        record = r.draft_record(issued)
        r.require_model_reading(record, model_record=model, service='interface-b', resource_reader=r._live_resource_reader())
        self.assertIsNone(record['model']['service'])

    def test_construction_defers_writing_and_rendition_delivers_it_before_issuing(self):
        scope = {'stage': 'definition', 'composition': 'compose', 'source_formats': ['text'],
                 'documents': [], 'render_operation': 'generation', 'conditions': []}
        self.exercise_staged_writing_delivery(scope)

    def test_combined_amendment_delivers_writing_only_at_its_stage_with_real_receipts(self):
        scope = self.amendment_scope(['amend-depiction', 'amend-references', 'amend-rendition'],
            ['depiction', 'references', 'rendition'], stage='depiction')
        self.exercise_staged_writing_delivery(scope)

    def test_known_retarget_amendment_keeps_model_and_defers_writing_with_real_receipts(self):
        scope = self.amendment_scope(['amend-depiction', 'amend-references', 'amend-rendition', 'retarget'],
            ['depiction', 'references', 'rendition', 'target'], stage='depiction', conditions=['target-change'])
        self.exercise_staged_writing_delivery(scope)

    def test_recorded_broad_resources_do_not_block_current_issuance_or_lookup(self):
        catalog, guide = self.family_catalog()
        scope = self.amendment_scope(['amend-depiction', 'amend-rendition'],
            ['depiction', 'rendition'], stage='depiction')
        earlier = []
        with catalog:
            for stage in ('definition', 'depiction'):
                stream = io.StringIO()
                # The earlier policy selected complete writing originals here.
                # Deliver and issue them normally; do not construct a receipt.
                with patch.object(r, '_knowledge_requirements', return_value={'writing': True, 'model': True}):
                    issued = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                        execution='dispatcher', authoring_scope={**scope, 'stage': stage},
                        dialect='family-a', stream=stream)
                text = ''.join(row['text'] for row in json.loads(stream.getvalue())['body'])
                self.assertIn(guide['sections'][0]['rules'][0], text)
                self.assertIn(guide['sections'][1]['rules'][0], text)
                earlier.append(issued)
            original = self.ledger.read_bytes()
            self.assertEqual(len(r.ledger_rows(self.ledger)), 2)
            current = r.read_page(route='generation', features=['prompt-dialect'], root=self.root,
                ledger=self.ledger, execution='dispatcher', authoring_scope=scope,
                dialect='family-a', page_bytes=100000, stream=io.StringIO())
            self.assertIsNotNone(current['reading'])
            self.assertEqual(current['progress']['reused_bytes'], 0)
            self.assertEqual(current['progress']['delivered_bytes'], current['progress']['required_bytes'])
            self.assertEqual(current['issued']['row']['resources'], {})
            self.assertTrue(self.ledger.read_bytes().startswith(original))
            for issued in [*earlier, current['issued']]:
                self.assertEqual(r.resolve_issuance(issued['reading_key'], ledgers=[self.ledger]), issued)
            record = r.draft_record(current['issued'])
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger], authoring_scope=scope)
            with self.assertRaises(r.ReadingSourcesChanged):
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger],
                    authoring_scope={**scope, 'stage': 'rendition'}, dialect='family-a')
            _write_document(self.root, 'notes/work', _section('work', b'# Work\nA changed current contract.\n'))
            with self.assertRaises(r.ReadingSourcesChanged):
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger], authoring_scope=scope)
            partial = r.draft_record(earlier[0])
            partial['resources'].pop('prompt-dialects')
            with self.assertRaisesRegex(ValueError, 'resource set'):
                r.validate_record_content(partial)
            incomplete = copy.deepcopy(earlier[0]['row'])
            incomplete['delivery']['bodies'] = [row for row in incomplete['delivery']['bodies']
                                               if row['body']['kind'] != 'resource']
            with self.assertRaisesRegex(ValueError, 'does not cover all required bodies'):
                r._validate_delivery(incomplete)

    def test_broad_earlier_stage_read_still_checks_current_writing_family_and_sources(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, _ = self.family_catalog()
        scope = self.amendment_scope(['amend-depiction', 'amend-rendition'],
            ['depiction', 'rendition'], stage='depiction')
        model = {'id': 'broad-reading-model', 'prompt_dialect': 'family-a',
                 'prompt_input': prompt_input('tag-based', vocabularies=('synthetic',)),
                 'offerings': [{'service': 'interface-a', 'model_identifier': 'render-a'},
                               {'service': 'interface-b', 'model_identifier': 'render-b'}]}
        with catalog:
            with patch.object(r, '_knowledge_requirements', return_value={'writing': True, 'model': True}):
                issued = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                    execution='dispatcher', authoring_scope=scope, model_record=model,
                    service='interface-a', stream=io.StringIO())
            record = r.draft_record(issued)
            current = {**scope, 'stage': 'rendition'}
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger],
                authoring_scope=current, model_record=model, service='interface-a')
            forbidden = lambda name: self.fail('Construction acquired a writing resource: ' + name)
            r.require_model_reading(record, model_record=model, service='interface-a', resource_reader=forbidden)
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger],
                authoring_scope=scope, model_record=model, service='interface-a', resource_reader=forbidden)
            with self.assertRaisesRegex(ValueError, 'read the current model or prompt family'):
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger],
                    authoring_scope=current, model_record=model, service='interface-a', dialect='family-b')
            with self.assertRaisesRegex(r.ReadingSourcesChanged, 'different service'):
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger],
                    authoring_scope=current, model_record=model, service='interface-b')
            for changed in ({**model, 'prompt_dialect': 'family-b'},
                            {**model, 'recommended_positive_prompt': 'An added current recommendation.'}):
                with self.subTest(model_change=changed), self.assertRaisesRegex(r.ReadingSourcesChanged, 'model edition'):
                    r.require_route_reading(record, root=self.root, ledgers=[self.ledger],
                        authoring_scope=current, model_record=changed, service='interface-a')
            guide_path = self.root / 'pack/resources/guide.json'
            changed = c.load(guide_path)
            changed['sections'][0]['rules'].append('A new required writing rule.')
            guide_path.write_bytes(c.encoded(changed))
            with self.assertRaises(r.ReadingSourcesChanged):
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger],
                    authoring_scope=current, model_record=model, service='interface-a')

    def exercise_staged_writing_delivery(self, scope):
        from model_prompt_input_fixtures import prompt_input
        catalog, guide = self.family_catalog()
        self.manifest['reading_scopes']['authoring'] = {'documents': {}}
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        model = {'id': 'defined-model', 'prompt_dialect': 'family-a',
                 'prompt_input': prompt_input('tag-based', vocabularies=('synthetic',))}
        with catalog:
            for stage in ('definition', 'depiction'):
                with (self.subTest(stage=stage), patch.object(r, '_live_resource_reader',
                        side_effect=AssertionError('Construction does not author a rendition'))):
                    defined = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                        stream=io.StringIO(), execution='dispatcher', model_record=model,
                        authoring_scope={**scope, 'stage': stage})
                self.assertEqual(defined['row']['resources'], {})
                self.assertEqual(defined['row']['model']['id'], model['id'])
            definition = r.draft_record(defined)
            forbidden = lambda name: self.fail('Construction acquired a writing resource: ' + name)
            r.require_route_reading(definition, root=self.root, ledgers=[self.ledger],
                authoring_scope=scope, model_record=model, dialect='family-a', resource_reader=forbidden)
            for stage in ('rendition', 'prepare'):
                with self.subTest(stage=stage):
                    current_scope = {**scope, 'stage': stage}
                    operation = 'prepare' if stage == 'prepare' else 'author'
                    with self.assertRaises(r.ReadingSourcesChanged):
                        r.require_route_reading(definition, root=self.root, ledgers=[self.ledger],
                            authoring_scope=current_scope, operation=operation, model_record=model, dialect='family-a')
                    with patch.object(r, '_selected_model', return_value=(model['id'], model)):
                        result = r.read_page(route='generation', features=['prompt-dialect'],
                            execution='dispatcher', root=self.root, ledger=self.ledger, stream=io.StringIO(),
                            model=model['id'], authoring_scope=current_scope,
                            known_reading_keys=[defined['reading_key']], page_bytes=300)
                        segments = list(result['body'])
                        self.assertIsNone(result['reading'])
                        while result['reading'] is None:
                            result = r.read_page(cursor=result['cursor'], page_bytes=300,
                                root=self.root, ledger=self.ledger, stream=io.StringIO())
                            segments.extend(result['body'])
                    self.assertGreater(result['progress']['reused_bytes'], 0)
                    self.assertEqual(result['progress']['remaining_bytes'], 0)
                    current = r.draft_record(result['issued'])
                    self.assertEqual(set(current['resources']), {'prompt-writing-guide', 'prompt-dialects'})
                    text = ''.join(row['text'] for row in segments)
                    self.assertIn(guide['sections'][0]['rules'][0], text)
                    self.assertIn(guide['sections'][1]['rules'][0], text)
                    self.assertNotIn(guide['sections'][2]['rules'][0], text)
                    r.require_route_reading(current, root=self.root, ledgers=[self.ledger],
                        authoring_scope=current_scope, operation=operation, model_record=model, dialect='family-a')
                    with patch.object(r, '_selected_model', return_value=(model['id'], model)):
                        fresh = r.read_page(route='generation', features=['prompt-dialect'],
                            execution='dispatcher', root=self.root, ledger=self.ledger, stream=io.StringIO(),
                            model=model['id'], authoring_scope=current_scope, page_bytes=300)
                        fresh_bytes = sum(len(row['text'].encode('utf-8')) for row in fresh['body'])
                        while fresh['reading'] is None:
                            self.assertEqual(fresh['progress']['reused_bytes'], 0)
                            fresh = r.read_page(cursor=fresh['cursor'], page_bytes=300,
                                root=self.root, ledger=self.ledger, stream=io.StringIO())
                            fresh_bytes += sum(len(row['text'].encode('utf-8')) for row in fresh['body'])
                    self.assertEqual(fresh['progress']['reused_bytes'], 0)
                    self.assertEqual(fresh_bytes, fresh['progress']['required_bytes'])
                    fresh_record = r.draft_record(fresh['issued'])
                    self.assertEqual(fresh_record['documents'], current['documents'])
                    self.assertEqual(fresh_record['resources'], current['resources'])
            self.assertEqual(definition, r.draft_record(defined))

    def test_unknown_definition_sources_or_target_change_keep_current_writing_guidance(self):
        catalog, _ = self.family_catalog()
        self.manifest['reading_scopes']['authoring'] = {'documents': {}}
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        with catalog:
            for condition in ('unknown-sources', 'target-change'):
                with self.subTest(condition=condition):
                    scope = {'stage': 'definition', 'composition': 'compose', 'source_formats': ['text'],
                             'documents': [], 'render_operation': 'generation', 'conditions': [condition]}
                    issued = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                        stream=io.StringIO(), execution='dispatcher', authoring_scope=scope)
                    self.assertEqual(set(issued['row']['resources']), {'prompt-writing-guide', 'prompt-dialects'})

    def amendment_scope(self, profiles, changes, *, stage='rendition', conditions=None):
        self.manifest['reading_scopes']['amendment'] = {'documents': {}}
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        return {'stage': stage, 'composition': 'amend', 'source_formats': ['text'],
                'documents': [], 'render_operation': 'generation', 'conditions': sorted(conditions or []),
                'change_scope': {'retain': ['identity'], 'change': changes},
                'profiles': sorted(profiles), 'observed_changes': [], 'change_conflicts': [], 'comparison_notices': []}

    def test_controls_reading_keeps_exact_model_controls_without_new_writing_guides(self):
        from model_prompt_input_fixtures import prompt_input
        self.manifest['features']['prompt-dialect'] = {'reads': [], 'source_roles': []}
        model = {'id': 'controlled-model', 'prompt_dialect': 'family-a',
                 'prompt_input': prompt_input('tag-based', vocabularies=('synthetic',)),
                 'offerings': [{'service': 'interface-a', 'model_identifier': 'controlled-a'}]}
        for stage in ('rendition', 'prepare'):
            scope = self.amendment_scope(['amend-controls'], ['controls.parameters'], stage=stage)
            with (self.subTest(stage=stage),
                  patch.object(r, '_live_resource_reader', side_effect=AssertionError('Unchanged wording needs no writing guide acquisition'))):
                issued = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                    stream=io.StringIO(), execution='dispatcher', model_record=model,
                    service='interface-a', authoring_scope=scope)
                record = r.draft_record(issued)
                self.assertEqual(record['resources'], {})
                self.assertEqual(record['model']['id'], model['id'])
                forbidden = lambda name: self.fail('Unchanged writing resource was acquired: ' + name)
                r.require_model_reading(record, model_record=model, service='interface-a', resource_reader=forbidden)
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger], authoring_scope=scope,
                    model_record=model, service='interface-a', dialect='family-a', resource_reader=forbidden)
                changed = copy.deepcopy(model)
                changed['recommended_positive_prompt'] = 'Changed selected model knowledge.'
                with self.assertRaisesRegex(r.ReadingSourcesChanged, 'model edition'):
                    r.require_model_reading(record, model_record=changed, service='interface-a', resource_reader=forbidden)

    def test_recording_reading_defers_model_card_but_final_model_validation_remains(self):
        from model_prompt_input_fixtures import prompt_input
        self.manifest['features']['prompt-dialect'] = {'reads': [], 'source_roles': []}
        model = {'id': 'recorded-model', 'prompt_dialect': 'family-a',
                 'prompt_input': prompt_input('tag-based', vocabularies=('synthetic',))}
        scope = self.amendment_scope(['amend-recording'], ['recording.slot'], stage='depiction')
        with patch.object(r, '_live_resource_reader', side_effect=AssertionError('Recording does not author wording')):
            issued = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                stream=io.StringIO(), execution='dispatcher', model_record=model, authoring_scope=scope)
            record = r.draft_record(issued)
            self.assertEqual(record['resources'], {})
            self.assertIsNone(record['model'])
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger], authoring_scope=scope,
                                   model_record=model, dialect='family-a')
            with self.assertRaisesRegex(r.ReadingSourcesChanged, 'complete selected model guidance'):
                r.require_model_reading(record, model_record=model, resource_reader=lambda name: None)
            final_scope = {**scope, 'stage': 'prepare'}
            with self.assertRaisesRegex(r.ReadingSourcesChanged, 'complete selected model guidance'):
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger], authoring_scope=final_scope,
                                       operation='prepare', model_record=model, dialect='family-a')
            final = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                stream=io.StringIO(), execution='dispatcher', model_record=model, authoring_scope=final_scope)
            r.require_model_reading(r.draft_record(final), model_record=model, resource_reader=lambda name: None)
            self.assertEqual(final['row']['resources'], {})
            self.assertEqual(final['row']['model']['id'], model['id'])

    def test_retarget_mixed_and_unknown_amendments_deliver_current_writing_guidance(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, guide = self.family_catalog()
        model = {'id': 'changed-target', 'prompt_dialect': 'family-b',
                 'prompt_input': prompt_input('tag-based', vocabularies=('synthetic',))}
        selections = [(['retarget'], ['target'], []),
                      (['amend-controls', 'amend-rendition'], ['controls.parameters', 'rendition'], []),
                      (['amend-controls'], ['controls.parameters'], ['target-change']),
                      (['amend-recording'], ['recording.slot'], ['unknown-sources'])]
        with catalog:
            for profiles, changes, conditions in selections:
                with self.subTest(profiles=profiles, conditions=conditions):
                    scope = self.amendment_scope(profiles, changes, conditions=conditions)
                    output = io.StringIO()
                    issued = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                        stream=output, execution='dispatcher', model_record=model, authoring_scope=scope)
                    self.assertEqual(set(issued['row']['resources']), {'prompt-writing-guide', 'prompt-dialects'})
                    self.assertEqual(issued['row']['model']['id'], model['id'])
                    self.assertIn(guide['sections'][2]['rules'][0], output.getvalue())
                    self.assertNotIn(guide['sections'][1]['rules'][0], output.getvalue())

    def test_narrow_amendment_issues_its_current_scope_from_a_broader_known_reading(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, _ = self.family_catalog()
        model = {'id': 'same-target', 'prompt_dialect': 'family-a',
                 'prompt_input': prompt_input('tag-based', vocabularies=('synthetic',))}
        with catalog:
            full = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                stream=io.StringIO(), execution='dispatcher', model_record=model)
            scope = self.amendment_scope(['amend-controls'], ['controls.parameters'], stage='prepare')
            record = r.draft_record(full)
            source = self.root / 'pack/resources/guide.json'
            guide = c.load(source)
            guide['sections'][0]['rules'].append('An additional complete writing rule.')
            source.write_bytes(c.encoded(guide))
            # The original receipt keeps its original scope. A current scoped
            # read creates a new receipt without reauthoring or mutating it.
            with self.assertRaises(r.ReadingSourcesChanged):
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger], authoring_scope=scope,
                                       model_record=model, dialect='family-a')
            with patch.object(r, '_selected_model', return_value=(model['id'], model)):
                result = r.read_page(route='generation', features=['prompt-dialect'], execution='dispatcher',
                    operation='prepare', root=self.root, ledger=self.ledger, stream=io.StringIO(),
                    model=model['id'], authoring_scope=scope, known_reading_keys=[full['reading_key']])
            self.assertEqual(result['body'], [])
            current = r.draft_record(result['issued'])
            self.assertEqual(current['resources'], {})
            self.assertEqual(current['authoring_scope'], scope)
            self.assertEqual(record, r.draft_record(full))
            forbidden = lambda name: self.fail('The current controls amendment acquired unrelated writing guidance')
            r.require_model_reading(current, model_record=model, resource_reader=forbidden)

    def test_acquired_model_file_retains_its_complete_scope_across_pages(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, _ = self.family_catalog()
        self.enterContext(catalog)
        model = {'id': 'synthetic-acquired', 'prompt_input': prompt_input('descriptive'),
                 'recommended_positive_prompt': 'A complete acquired instruction.'}
        source = self.root / 'acquired-model.json'
        source.write_bytes(c.encoded(model))
        stream = io.StringIO()
        result = r.read_page(route='generation', root=self.root, ledger=self.ledger,
                             model_file=source, page_bytes=200, stream=stream, execution='dispatcher')
        while 'issued' not in result:
            result = r.read_page(cursor=result['cursor'], root=self.root, ledger=self.ledger,
                                 page_bytes=200, stream=stream)
        record = r.draft_record(result['issued'])
        r.require_model_reading(record, model_record=model, resource_reader=r._live_resource_reader())
        pages = [json.loads(line) for line in stream.getvalue().splitlines()]
        segments = [item for page in pages for item in page['body']
                    if item['metadata']['kind'] == 'model']
        delivered = b''
        for item in segments:
            metadata = item['metadata']
            self.assertEqual(metadata['start'], len(delivered))
            delivered += item['text'].encode('utf-8')
            self.assertEqual(metadata['end'], len(delivered))
        _, bodies = r.capture('generation', execution='dispatcher', model_file=source, root=self.root)
        expected = next(raw for metadata, raw in bodies if metadata['kind'] == 'model')
        self.assertEqual(delivered, expected)
        self.assertIn(model['recommended_positive_prompt'], delivered.decode('utf-8'))
        self.assertEqual(record['model']['record_sha256'], c.content_id(model))

    def test_direct_issue_retains_acquired_model_file_and_record(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, _ = self.family_catalog()
        self.enterContext(catalog)
        model = {'id': 'synthetic-direct-model', 'prompt_input': prompt_input('descriptive'),
                 'recommended_positive_prompt': 'Retain this complete acquired model recommendation.',
                 'offerings': [{'service': 'selected-host', 'model_identifier': 'selected-renderer'},
                               {'service': 'other-host', 'model_identifier': 'other-renderer'}]}
        source = self.root / 'direct-model.json'
        source.write_bytes(c.encoded(model))
        for selected in ({'model_file': source}, {'model_record': model}):
            with self.subTest(source=next(iter(selected))):
                output = io.StringIO()
                issued = r.issue('generation', root=self.root, ledger=self.ledger,
                                 execution='external', service='selected-host', stream=output, **selected)
                record = r.draft_record(issued)
                self.assertEqual(record['execution'], 'external')
                self.assertEqual(record['model']['record_sha256'], c.content_id(model))
                self.assertEqual(record['model']['service'], 'selected-host')
                self.assertIn(model['recommended_positive_prompt'], output.getvalue())
                self.assertIn('selected-renderer', output.getvalue())
                self.assertNotIn('other-renderer', output.getvalue())
                r.require_model_reading(record, model_record=model, service='selected-host',
                                        resource_reader=r._live_resource_reader())

    def test_direct_issue_rechecks_the_actual_acquired_model_source(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, _ = self.family_catalog()
        self.enterContext(catalog)
        model = {'id': 'synthetic-changing-model', 'prompt_input': prompt_input('descriptive')}
        source = self.root / 'changing-model.json'
        source.write_bytes(c.encoded(model))
        class SourceChange(io.StringIO):
            def flush(sink):
                changed = {**model, 'recommended_positive_prompt': 'A different source edition.'}
                source.write_bytes(c.encoded(changed))
                super().flush()
        with self.assertRaisesRegex(ValueError, 'reading sources changed'):
            r.issue('generation', execution='external', root=self.root, ledger=self.ledger,
                    model_file=source, stream=SourceChange())
        self.assertFalse(self.ledger.exists())

    def test_studio_status_shares_partial_reading_and_fresh_context_actions(self):
        import studio_workspace as studio
        import work_ledger
        import production_authoring_state
        self.enterContext(patch.object(production_authoring_state, 'ROOT', self.root))
        studio_root = self.root / 'studio'
        studio.init(studio_root, 'reading-continuation', 'Reading continuation')
        work_ledger.begin(studio_root, 'Save an authored description.', ['Compose'])
        result = r.read_page(route='development', studio=studio_root, root=self.root, ledger=self.ledger,
                             page_bytes=100, stream=io.StringIO(), execution='authored')
        rendered = studio.status(studio_root)
        self.assertIn('Read the current route in a new context:', rendered)
        self.assertIn('--restart', rendered)
        self.assertIn('--fresh-context', rendered)
        while 'issued' not in result:
            result = r.read_page(cursor=result['cursor'], studio=studio_root, root=self.root, ledger=self.ledger,
                                 page_bytes=1000000, stream=io.StringIO())
        r.write_draft(result['issued'], self.ledger, studio=studio_root, snapshot=result['snapshot'])
        report = production_authoring_state.inspect(studio_root)
        selected = next(row for row in report['readings'] if row['current'])
        self.assertEqual(selected['state'], 'recorded')
        self.assertEqual(selected['next_actions'], [])
        self.assertIn('--restart', selected['fresh_context_action']['argv'])
        self.assertIn('Read the complete contract for a new context:', studio.status(studio_root))
    def read_args(self,*words):
        import argparse
        parser=argparse.ArgumentParser();r.add_read_arguments(parser)
        state=self.root/'runtime'
        scope = [] if any(option in words for option in ('--continue', '--replay', '--restart', '--snapshot')) else ['--execution', 'authored' if 'development' in words else 'dispatcher']
        return parser.parse_args([*words,*scope,'--root',str(self.root),'--state-file',str(state/'state.json'),
                                  '--cache-dir',str(state/'cache'),'--managed-root',str(state/'managed')]),parser
    def test_read_command_takes_a_prompt_family_without_a_model_record(self):
        import contextlib
        catalog,self.guide=self.family_catalog()
        out=io.StringIO()
        with catalog,patch.dict(os.environ),contextlib.redirect_stdout(out):
            os.environ.pop('CPB_READS_LEDGER',None)
            result=self.read_command_to_completion(*self.read_args('generation','--dialect','family-a'))
            with self.assertRaisesRegex(ValueError,"unknown dialect 'family-c'; the prompt-dialects resource carries: family-a, family-b"):
                self.read_command_to_completion(*self.read_args('generation','--dialect','family-c'))
        self.assertIn(self.guide['sections'][1]['rules'][0],out.getvalue())
        self.assertNotIn(self.guide['sections'][2]['rules'][0],out.getvalue())
        draft=c.load(self.root/result['reading']['record'])
        self.assertEqual({x['dialect'] for x in draft['resources'].values()},{'family-a'})
        row=next(x for x in r.ledger_rows(self.root/'work/reads.jsonl') if x['key_sha256']==c.digest(draft['reading_key'].encode()))
        self.assertEqual(row['resources'],draft['resources'])
    def test_an_unknown_model_names_catalog_families_and_the_external_target_repair(self):
        import generation_references as prepare_generation_references
        catalog,self.guide=self.family_catalog()
        models=[RuntimePackEntry(kind='model',category=None,record={'id':name},source_pack='synthetic-pack',
                                 source_root=self.root/'pack',source_file='models/synthetic.json')
                for name in ('synthetic-model-b','synthetic-model-a')]
        refused=ValueError("unknown model 'family-a'; use a model record from an enabled pack")
        with catalog as loader,patch.object(prepare_generation_references,'resolve_model_record',side_effect=refused):
            loader.return_value=replace(loader.return_value,entries=tuple(models))
            with self.assertRaises(ValueError) as caught:
                r.read_command(*self.read_args('generation','--model','family-a'))
        self.assertIn("unknown model 'family-a'; use a model record from an enabled pack; "
                         'model ids: synthetic-model-a, synthetic-model-b; a prompt-only read can name the prompt family '
                         'instead with --dialect ID: family-a, family-b', str(caught.exception))
        for instruction in ('--model-file FILE', 'target.kind external', 'returned reading action',
                            'production-external-inputs.md', 'do not invent a catalog ID or undisclosed backend'):
            self.assertIn(instruction, str(caught.exception))
    def test_a_selected_family_activates_its_writing_feature(self):
        catalog, guide = self.family_catalog()
        with catalog:
            record, bodies = r.capture('generation', root=self.root, dialect='family-a', execution='dispatcher')
        self.assertIn('prompt-dialect', record['features'])
        self.assertTrue(any(meta['kind'] == 'resource' and guide['sections'][1]['rules'][0].encode() in raw
                            for meta, raw in bodies))
    def test_ledger_has_only_key_hash(self):
        issued=self.issued()
        self.assertNotIn(issued['reading_key'],self.ledger.read_text(encoding='utf-8'))
        self.assertEqual(c.digest(issued['reading_key'].encode()),r.ledger_rows(self.ledger)[0]['key_sha256'])
    def test_same_version_reusable(self):
        record=self.record()
        self.assertEqual(self.verify(record),self.verify(record))

    def test_current_scope_preserves_an_unneeded_changed_specialist(self):
        record = self.record(features=['extra'])
        _write_document(self.root, 'notes/extra', _section('extra', b'# Changed specialist\nA different specialist source.\n'))
        r.require_route_reading(record, root=self.root, ledgers=[self.ledger], features=[])
        issued = r.resolve_issuance(record['reading_key'], ledgers=[self.ledger])
        self.assertEqual(r.build_record(issued, root=self.root, ledgers=[self.ledger], features=[]), record)
        copied = self.root / 'copied/reads.jsonl'
        r.copy_issuance(record, copied, root=self.root, ledgers=[self.ledger])
        self.assertEqual(r.ledger_rows(copied), r.ledger_rows(self.ledger))
        with self.assertRaises(r.ReadingSourcesChanged) as failure:
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger], features=['extra'])
        self.assertEqual([row['document_id'] for row in failure.exception.changes], ['notes/extra'])
        self.assertEqual(failure.exception.as_dict()['code'], 'READING_SOURCES_CHANGED')
        from production_diagnostics import from_exception
        diagnostic = from_exception(failure.exception, phase='authoring', file='choices.json')
        self.assertEqual(diagnostic['changes'], failure.exception.changes)
        self.assertEqual(diagnostic['code'], 'READING_SOURCES_CHANGED')
        self.assertEqual(diagnostic['file'], 'choices.json')
        self.assertEqual(diagnostic['required_action'], failure.exception.required_action)

    def test_same_context_read_issues_current_scope_without_repeated_bodies(self):
        issued = self.issued()
        before = self.ledger.read_bytes()
        reused = r.read_page(route='generation', root=self.root, ledger=self.ledger, stream=io.StringIO(),
                             operation='save', execution='dispatcher', known_reading_keys=[issued['reading_key']])
        self.assertTrue(reused['same_context_required'])
        self.assertEqual(reused['body'], [])
        self.assertEqual(reused['issued']['row']['operation'], 'save')
        self.assertNotEqual(reused['issued']['reading_key'], issued['reading_key'])
        self.assertTrue(self.ledger.read_bytes().startswith(before))
        self.assertEqual(reused['progress']['reused_bytes'], reused['progress']['required_bytes'])
        changed = _section('work', b'# Changed work\nA current source.\n')
        _write_document(self.root, 'notes/work', changed)
        current = r.read_page(route='generation', root=self.root, ledger=self.ledger, stream=io.StringIO(),
                              operation='save', execution='dispatcher', known_reading_keys=[issued['reading_key']])
        self.assertEqual([item['metadata']['document_id'] for item in current['body']], ['notes/work'])
        self.assertEqual(current['body'][0]['text'].encode(), _body_bytes(changed))
        self.assertEqual(current['progress']['reused_bodies'], 1)
        r.require_route_reading(r.draft_record(current['issued']), root=self.root, ledgers=[self.ledger])

    def test_phase_continuation_combines_multiple_complete_readings_and_keeps_origins(self):
        for name in ('prepare', 'execute', 'review', 'adopt'):
            path = 'notes/' + name
            _write_document(self.root, path, _section(name.lower(), ('# ' + name + '\nComplete ' + name + ' contract.\n').encode()))
            self.manifest['operation_contexts'][name]['reads'].append(path)
        self.manifest['operation_contexts']['review']['reads'] += ['notes/prepare', 'notes/execute']
        self.manifest['operation_contexts']['adopt']['reads'] += ['notes/prepare', 'notes/review']
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        prepared = self.root / 'prepared-request.json'
        original = b'{"prompt":"The retained character choice.","seed":31}\n'
        prepared.write_bytes(original)
        keys, seen = [], set()
        delivered = 0
        for operation in ('prepare', 'execute', 'review', 'adopt'):
            output = io.StringIO()
            result = r.read_page(route='generation', operation=operation, execution='dispatcher',
                                 root=self.root, ledger=self.ledger, stream=output, known_reading_keys=keys,
                                 **({'scope': 'studio-slot', 'source_kind': 'production-candidate'} if operation == 'adopt' else {}))
            response = json.loads(output.getvalue())
            paths = [item['metadata']['document_id'] for item in response['body']]
            self.assertTrue(paths)
            self.assertFalse(set(paths) & seen)
            self.assertEqual(response['reading']['key'], result['issued']['reading_key'])
            self.assertIsNone(response['actions']['continue'])
            seen.update(paths)
            delivered += result['progress']['total_bytes']
            keys = result['context_reuse']['known_reading_keys']
            record = r.draft_record(result['issued'])
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger], operation=operation)
            self.assertEqual(prepared.read_bytes(), original)
        self.assertEqual(delivered, sum(len(_document_bytes(self.root, path)) for path in seen))
        adopted = result['issued']['row']
        first = r.resolve_issuance(keys[0], ledgers=[self.ledger])['row']
        work = next(item for item in adopted['delivery']['bodies'] if item['body']['document_id'] == 'notes/work')
        self.assertEqual(work['origin']['key_sha256'], first['key_sha256'])
        self.assertNotEqual(work['reused_from'], first['key_sha256'])
        copied = self.root / 'isolated-copy/reads.jsonl'
        r.copy_issuance(r.draft_record(result['issued']), copied, root=self.root, ledgers=[self.ledger])
        r.require_route_reading(r.draft_record(result['issued']), root=self.root, ledgers=[copied])
        self.assertEqual(r.ledger_rows(copied)[0]['delivery'], adopted['delivery'])

    def test_partial_delivery_never_supplies_known_bodies_and_fresh_read_ignores_ledger(self):
        partial = r.read_page(route='generation', execution='dispatcher', root=self.root,
                              ledger=self.ledger, stream=io.StringIO(), page_bytes=17)
        self.assertIsNone(partial['reading'])
        self.assertIsNone(partial['context_reuse'])
        self.assertFalse(partial['same_context_required'])
        with self.assertRaisesRegex(ValueError, 'no issuance row'):
            r.read_page(route='generation', execution='dispatcher', root=self.root, ledger=self.ledger,
                        stream=io.StringIO(), known_reading_keys=['a' * 32])
        complete = r.read_page(cursor=partial['cursor'], root=self.root, ledger=self.ledger,
                               stream=io.StringIO(), page_bytes=10000)
        self.assertTrue(complete['same_context_required'])
        fresh = r.read_page(route='generation', execution='dispatcher', root=self.root,
                            ledger=self.ledger, stream=io.StringIO())
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertFalse(fresh['same_context_required'])
        self.assertEqual(fresh['progress']['total_bytes'], complete['progress']['total_bytes'])
        self.assertEqual(fresh['progress']['total_bytes'], fresh['progress']['required_bytes'])
        self.assertEqual(len(fresh['body']), len(fresh['issued']['row']['documents']))

    def test_context_delta_replay_and_interruption_preserve_complete_union(self):
        issued = self.issued()
        self.manifest['operation_contexts']['execute']['reads'].append('notes/extra')
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        first = r.read_page(route='generation', operation='execute', execution='dispatcher',
                            root=self.root, ledger=self.ledger, stream=io.StringIO(),
                            known_reading_keys=[issued['reading_key']], page_bytes=31)
        replay = r.read_page(cursor=first['cursor'], replay=True, root=self.root, ledger=self.ledger,
                             stream=io.StringIO(), page_bytes=11)
        self.assertEqual(replay['body'][0]['metadata']['start'], 0)
        self.assertEqual(replay['body'][0]['metadata']['document_id'], 'notes/extra')
        self.assertEqual(len(r.ledger_rows(self.ledger)), 1)
        complete = r.read_page(cursor=replay['cursor'], root=self.root, ledger=self.ledger,
                               stream=io.StringIO(), page_bytes=10000)
        self.assertEqual(complete['progress']['page_to'], first['progress']['page_to'])
        self.assertIsNone(complete['reading'])
        while complete['reading'] is None:
            complete = r.read_page(cursor=complete['cursor'], root=self.root, ledger=self.ledger,
                                   stream=io.StringIO(), page_bytes=10000)
        self.assertEqual(complete['progress']['reused_bodies'], 2)
        self.assertEqual(complete['progress']['delivered_bytes'], len(_document_bytes(self.root, 'notes/extra')))
        r.require_route_reading(r.draft_record(complete['issued']), root=self.root,
                                ledgers=[self.ledger], operation='execute')
        again = r.read_page(cursor=complete['cursor'], replay=True, root=self.root,
                            ledger=self.ledger, stream=io.StringIO(), page_bytes=10000)
        self.assertNotEqual(again['issued']['reading_key'], complete['issued']['reading_key'])
        self.assertEqual(again['issued']['row']['documents'], complete['issued']['row']['documents'])

    def test_changed_reused_source_during_new_body_delivery_never_issues_current_receipt(self):
        issued = self.issued()
        self.manifest['operation_contexts']['execute']['reads'].append('notes/extra')
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        first = r.read_page(route='generation', operation='execute', execution='dispatcher',
                            root=self.root, ledger=self.ledger, stream=io.StringIO(),
                            known_reading_keys=[issued['reading_key']], page_bytes=11)
        _write_document(self.root, 'notes/work', _section('work', b'# Changed during delivery\nCurrent source.\n'))
        output = io.StringIO()
        with self.assertRaises(r.ReadingSourcesChanged) as failed:
            r.read_page(cursor=first['cursor'], root=self.root, ledger=self.ledger,
                        stream=output, page_bytes=10000)
        self.assertEqual(len(r.ledger_rows(self.ledger)), 1)
        response = json.loads(output.getvalue())
        self.assertFalse(response['ok'])
        self.assertIsNone(response['reading'])
        self.assertEqual(response['changes'][0]['document_id'], 'notes/work')
        self.assertNotIn('--known-reading', failed.exception.actions['restart']['argv'])

    def test_model_family_service_and_resource_changes_deliver_their_current_bodies(self):
        from model_prompt_input_fixtures import prompt_input
        catalog, _ = self.family_catalog()
        models = {name: {'id': name, 'prompt_dialect': family,
                         'prompt_input': prompt_input('tag-based', vocabularies=('synthetic',)),
                         'offerings': [{'service': 'host-a', 'model_identifier': name + '-a'},
                                       {'service': 'host-b', 'model_identifier': name + '-b'}]}
                  for name, family in (('model-a', 'family-a'), ('model-b', 'family-b'))}
        def read(name, keys, service='host-a'):
            return r.read_page(route='generation', features=['prompt-dialect'], execution='dispatcher',
                               root=self.root, ledger=self.ledger, stream=io.StringIO(), model=name,
                               service=service, known_reading_keys=keys, page_bytes=100000)
        with catalog, patch.object(r, '_selected_model', side_effect=lambda name: (name, models[name])):
            first = read('model-a', [])
            switched = read('model-b', [first['issued']['reading_key']])
            self.assertEqual([item['metadata']['kind'] for item in switched['body']], ['resource', 'resource', 'model'])
            self.assertEqual(switched['progress']['reused_bodies'], 2)
            service = read('model-b', switched['context_reuse']['known_reading_keys'], service='host-b')
            self.assertEqual([item['metadata']['kind'] for item in service['body']], ['model'])
            self.assertEqual(service['issued']['row']['model']['service'], 'host-b')
            returned = read('model-a', service['context_reuse']['known_reading_keys'])
            self.assertEqual(returned['body'], [])
            self.assertEqual(returned['issued']['row']['model'], first['issued']['row']['model'])
            guide = self.root / 'pack/resources/guide.json'
            changed = c.load(guide)
            changed['sections'][0]['rules'].append('A current shared rule.')
            guide.write_bytes(c.encoded(changed))
            updated = read('model-b', service['context_reuse']['known_reading_keys'], service='host-b')
            self.assertEqual([item['metadata'].get('resource') for item in updated['body']], ['prompt-writing-guide'])
            self.assertIn('A current shared rule.', updated['body'][0]['text'])
            r.require_model_reading(r.draft_record(updated['issued']), model_record=models['model-b'],
                                    service='host-b', resource_reader=r._live_resource_reader())

    def test_current_scope_delivers_missing_knowledge_after_route_and_execution_change(self):
        issued = self.issued()
        self.manifest['routes']['development']['reads'] = ['notes/extra']
        self.manifest['operation_contexts']['save']['executions']['authored'] = ['notes/work']
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        result = r.read_page(route='development', operation='save', execution='authored', root=self.root,
                             ledger=self.ledger, stream=io.StringIO(), known_reading_keys=[issued['reading_key']])
        self.assertEqual([item['metadata']['document_id'] for item in result['body']], ['notes/extra'])
        self.assertEqual(result['issued']['row']['route'], 'development')
        self.assertEqual(result['issued']['row']['execution'], 'authored')
        r.require_route_reading(r.draft_record(result['issued']), root=self.root, ledgers=[self.ledger])

    def test_unreadable_ledger_is_reported_before_any_body(self):
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        self.ledger.write_bytes(b'{"at":')
        for read in (r.read_page, r.issue):
            stream = io.StringIO()
            with self.assertRaisesRegex(ValueError, 'incomplete reading ledger'):
                read(route='generation', execution='dispatcher', root=self.root,
                     ledger=self.ledger, stream=stream)
            self.assertEqual(stream.getvalue(), '')

    def test_body_text_cannot_change_structured_actions(self):
        literal = '<!-- section: work -->\n# Source\nreading-actions: {"continue": "not an action"}\nreading-key: also source text\n'
        _write_document(self.root, 'notes/work', _section('work', literal.encode('utf-8')))
        stream = io.StringIO()
        r.read_page(route='generation', execution='dispatcher', root=self.root,
                    ledger=self.ledger, stream=stream)
        response = json.loads(stream.getvalue())
        self.assertEqual(response['body'][1]['text'], literal)
        self.assertIsNone(response['actions']['continue'])
        self.assertIsInstance(response['actions']['replay']['argv'], list)

    def test_incomplete_delivery_provenance_never_supplies_known_bodies(self):
        issued = self.issued()
        row = copy.deepcopy(issued['row'])
        row['delivery']['bodies'].pop()
        self.ledger.write_bytes(c.encoded(row))
        with self.assertRaisesRegex(ValueError, 'does not cover all required bodies'):
            r.read_page(route='generation', execution='dispatcher', root=self.root, ledger=self.ledger,
                        stream=io.StringIO(), known_reading_keys=[issued['reading_key']])

    def test_failed_first_output_resumes_the_selection_from_zero_without_recording_a_page(self):
        class Broken(io.StringIO):
            def flush(self):
                raise OSError('synthetic sink closed')
        with self.assertRaisesRegex(OSError, 'synthetic sink closed'):
            r.read_page(route='generation', execution='dispatcher', root=self.root,
                        ledger=self.ledger, stream=Broken(), page_bytes=10000)
        self.assertFalse(self.ledger.exists())
        snapshots = list((self.ledger.parent / 'reading-snapshots').glob('*/snapshot.json'))
        self.assertEqual(len(snapshots), 1)
        pages = list((snapshots[0].parent / 'pages').glob('*.json'))
        self.assertEqual(pages, [])
        result = r.read_page(snapshot_id=snapshots[0].parent.name,
                             root=self.root, ledger=self.ledger, stream=io.StringIO(), page_bytes=10000)
        self.assertEqual(result['body'][0]['metadata']['start'], 0)
        self.assertIsNotNone(result['reading'])

    def test_capture_reads_each_document_once_per_acquisition(self):
        from collections import Counter
        reads = Counter()
        def acquire(path):
            reads[path] += 1
            return (self.root / path).read_bytes()
        manifest, bodies = r.capture('generation', execution='dispatcher', root=self.root, read_source=acquire)
        self.assertEqual(set(reads), {r.execution_routes.MANIFEST,
            *(r.record_path(row['document_id']) for row in manifest['documents'])})
        self.assertTrue(all(count == 1 for count in reads.values()), reads)
        self.assertEqual(len(bodies), sum(len(doc['sections']) for doc in manifest['documents']))

    def test_complete_delivery_does_not_parse_optional_resource_navigation(self):
        catalog, _ = self.family_catalog()
        with catalog, patch.object(r, '_json_headings',
                side_effect=AssertionError('Complete delivery does not need a navigation index')):
            manifest, expected = r.capture('generation', ['prompt-dialect'], execution='dispatcher',
                dialect='family-a', root=self.root)
            page = r.read_page(route='generation', features=['prompt-dialect'], execution='dispatcher',
                dialect='family-a', root=self.root, ledger=self.ledger, stream=io.StringIO(), page_bytes=80)
            shown = ''.join(item['text'] for item in page['body'])
            while page['reading'] is None:
                page = r.read_page(cursor=page['cursor'], root=self.root, ledger=self.ledger,
                                   stream=io.StringIO(), page_bytes=80)
                shown += ''.join(item['text'] for item in page['body'])
            self.assertEqual(shown.encode('utf-8'), b''.join(raw for _, raw in expected))
            self.assertTrue(any(meta['kind'] == 'resource' for meta, _ in expected))
            self.assertEqual(r.draft_record(page['issued'])['resources'], manifest['resources'])

    def test_model_guidance_serialization_ignores_dictionary_insertion_order(self):
        from model_prompt_input_fixtures import prompt_input
        model = {'id': 'synthetic-ordering-model', 'prompt_input': prompt_input('descriptive'),
                 'recommended_positive_prompt': 'A selected subject.'}
        first, body = r._model_material(model, None)
        reordered = json.loads(json.dumps(model, sort_keys=True))
        second, reordered_body = r._model_material(reordered, None)
        self.assertEqual((first, body), (second, reordered_body))

    def test_document_update_names_each_changed_document(self):
        record = self.record(features=['extra'])
        original_record = c.content_id(record)
        original_ledger = self.ledger.read_bytes()
        for name in ('always', 'work'):
            _write_document(self.root, 'notes/' + name,
                            _section(name, (PARAGRAPH + ' changed').encode('utf-8')))
        with self.assertRaises(r.ReadingSourcesChanged) as failure:
            self.verify(record)
        error = failure.exception
        self.assertEqual(str(error), 'reading documents do not cover the current operation and execution; '
                         'read their complete contract: notes/always, notes/work')
        self.assertEqual([row['document_id'] for row in error.changes], ['notes/always', 'notes/work'])
        self.assertTrue(all(row['kind'] == 'document' and row['change'] == 'modified'
                            for row in error.changes))
        from production_diagnostics import from_exception
        diagnostic = from_exception(error, phase='route-reading')
        self.assertEqual(diagnostic['message'], str(error))
        self.assertEqual(diagnostic['changes'], error.changes)
        self.assertEqual(diagnostic['required_action'], error.required_action)
        self.assertEqual(c.content_id(record), original_record)
        self.assertEqual(self.ledger.read_bytes(), original_ledger)
    def test_unrelated_issuance_preserves_record(self):
        record=self.record(); before=c.content_id(record)
        r.issue('development',root=self.root,ledger=self.ledger,stream=io.StringIO(), execution='authored')
        self.verify(record); self.assertEqual(before,c.content_id(record))
    def test_route_is_not_inferred(self):
        record=self.record('development')
        with self.assertRaisesRegex(ValueError,'route must'): self.verify(record)
    def test_feature_mismatch(self):
        record=self.record();record['features']=['extra']
        with self.assertRaises(ValueError): self.verify(record)
    def test_equivalent_operation_coverage_reuses_actual_delivery(self):
        issued = r.issue('development', operation='author', root=self.root, ledger=self.ledger, stream=io.StringIO(), execution='authored')
        record = r.draft_record(issued)
        row = r.require_route_reading(record, root=self.root, ledgers=[self.ledger], operation='save')
        self.assertEqual(row['operation'], 'author')
    def test_current_operation_requires_its_complete_contract(self):
        self.manifest['operation_contexts']['execute']['reads'].append('notes/execute')
        _write_document(self.root, 'notes/execute', _section('execute', b'# Execute\n\nThe send and recovery contract.\n'))
        (self.root/'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        record = self.record()
        with self.assertRaisesRegex(ValueError, 'current operation'):
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger], operation='execute')
        issued = r.issue('generation', operation='execute', root=self.root, ledger=self.ledger, stream=io.StringIO(), execution='dispatcher')
        r.require_route_reading(r.draft_record(issued), root=self.root, ledgers=[self.ledger], operation='execute')
    def test_operation_metadata_cannot_be_reassigned_to_another_delivery(self):
        record = self.record(); record['operation'] = 'author'
        with self.assertRaisesRegex(ValueError, 'issuance'):
            self.verify(record)
    def test_execution_coverage_uses_required_sources_and_preserves_issuance(self):
        for name in r.execution_routes.OPERATIONS:
            self.manifest['operation_contexts'][name]['executions']['dispatcher'] = ['notes/dispatcher']
        _write_document(self.root, 'notes/dispatcher', _section('dispatcher', b'# Dispatcher\n\nRetain exact transport and authentication recovery.\n'))
        (self.root/'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        issued = r.issue('generation', execution='external', root=self.root, ledger=self.ledger, stream=io.StringIO())
        record = r.draft_record(issued)
        with self.assertRaisesRegex(ValueError, 'current operation and execution'):
            r.require_route_reading(record, root=self.root, ledgers=[self.ledger], execution='dispatcher')
        complete = self.record()
        row = r.require_route_reading(complete, root=self.root, ledgers=[self.ledger], execution='external')
        self.assertEqual(row['execution'], 'dispatcher')
        changed = copy.deepcopy(complete); changed['execution'] = 'external'
        with self.assertRaisesRegex(ValueError, 'documents|issuance'):
            self.verify(changed)
    def test_markdown_and_nonprose_are_delivered_as_complete_source_bytes(self):
        raw = _section('work', b'# Heading\n\n| field | value |\n| --- | --- |\n| A | **B** |\n\n```text\nliteral [link](source.md)\n```\n')
        _write_document(self.root, 'notes/work', raw)
        stream = io.StringIO()
        issued = r.issue('generation', root=self.root, ledger=self.ledger, stream=stream, execution='dispatcher')
        self.assertIn(_body_bytes(raw).decode('utf-8'), [item['text'] for item in json.loads(stream.getvalue())['body']])
        self.verify(r.draft_record(issued))
    def test_corrupt_ledger_is_not_ignored(self):
        record=self.record();self.ledger.write_bytes(self.ledger.read_bytes()+b'{')
        with self.assertRaisesRegex(ValueError,'incomplete'):self.verify(record)
    def test_conflicting_key_row_is_not_ignored(self):
        record=self.record(); row=r.ledger_rows(self.ledger)[0];row['route']='development'
        self.ledger.write_bytes(self.ledger.read_bytes()+c.encoded(row))
        with self.assertRaisesRegex(ValueError,'issuance'):self.verify(record)
    def test_output_failure_prevents_key(self):
        class Broken(io.StringIO):
            def flush(self): raise OSError('synthetic sink closed')
        with self.assertRaises(OSError):r.issue('generation',root=self.root,ledger=self.ledger,stream=Broken(), execution='dispatcher')
        self.assertFalse(self.ledger.exists())
    def test_index_lists_exact_sections_without_delivering_or_issuing(self):
        raw = (_section('opening', b'Opening.\r\n\r\n') +
               _section('work', b'# Work\r\n\r\n```markdown\r\n## Example only\r\n```\r\n\r\n') +
               _section('required-detail', b'## Required detail\r\nText.\r\n\r\n') +
               _section('final-condition', b'Final condition\r\n---------------\r\nLast bytes.\r\n'))
        _write_document(self.root, 'notes/work', raw)
        output = io.StringIO()
        indexed = r.read_page(route='generation', execution='dispatcher', navigation=True,
                             root=self.root, ledger=self.ledger, stream=output)
        self.assertEqual((indexed['mode'], indexed['body'], indexed['reading'], indexed['context_reuse']),
                         ('index', [], None, None))
        self.assertNotIn('Text.', output.getvalue())
        self.assertEqual(indexed['progress']['delivered_bytes'], 0)
        self.assertFalse(self.ledger.exists())
        work = next(row for row in indexed['index'] if row['document_id'] == 'notes/work')
        self.assertEqual(work['selected_by'], ['route:generation'])
        self.assertEqual(work['sections'], [])
        self.assertEqual(work['section_count'], 4)
        self.assertFalse(work['sections_expanded'])
        self.assertTrue(all(key in indexed['selection_reasons'] for key in work['selection_reason_ids']))
        expanded = self.expanded_index(indexed)
        work = next(row for row in expanded['index'] if row['document_id'] == 'notes/work')
        self.assertEqual([row['section_id'] for row in work['sections']],
                         ['opening', 'work', 'required-detail', 'final-condition'])
        self.assertEqual(sum(row['bytes'] for row in work['sections']), len(_body_bytes(raw)))
        self.assertEqual(work['remaining_bytes'], len(_body_bytes(raw)))
        self.assertIsNone(indexed['actions']['continue'])
        self.assertIsNone(indexed['actions']['replay'])
        self.assertIn('--all', indexed['actions']['next']['argv'])

    def test_out_of_order_section_delivery_and_all_preserve_complete_exact_coverage(self):
        raw=(_section('work', b'# Work\nOpening.\n\n') + _section('first', b'## First\nFirst condition.\n\n') + _section('last', b'## Last\nLast condition.\n'))
        _write_document(self.root, 'notes/work', raw)
        indexed=r.read_page(route='generation',execution='dispatcher',navigation=True,
                            root=self.root,ledger=self.ledger,stream=io.StringIO())
        indexed=self.expanded_index(indexed)
        selector=indexed['index'][-1]['sections'][-1]['selector']
        result=r.read_page(snapshot_id=indexed['snapshot'],section=selector,root=self.root,
                           ledger=self.ledger,stream=io.StringIO())
        self.assertIsNone(result['reading'])
        self.assertFalse(result['same_context_required'])
        self.assertIsNone(result['actions']['continue'])
        self.assertIsNotNone(result['actions']['next'])
        self.assertIn('--all', result['actions']['next']['argv'])
        self.assertFalse(self.ledger.exists())
        segments=list(result['body'])
        result=r.read_page(snapshot_id=indexed['snapshot'],root=self.root,ledger=self.ledger,
                           stream=io.StringIO(),page_bytes=10000)
        self.assertTrue(result['same_context_required'])
        segments.extend(result['body'])
        while result['reading'] is None:
            result=r.read_page(cursor=result['cursor'],root=self.root,ledger=self.ledger,
                               stream=io.StringIO(),page_bytes=10000)
            segments.extend(result['body'])
        for document_id in ('notes/always', 'notes/work'):
            for section in _document(self.root, document_id).sections:
                chunks = sorted((item['metadata']['start'], item['text'].encode('utf-8'))
                    for item in segments if item['metadata']['document_id'] == document_id
                    and item['metadata']['section_id'] == section.section_id)
                self.assertEqual(b''.join(body for _, body in chunks), section.raw)
                self.assertEqual(sum(len(body) for _, body in chunks), section.size)
        self.assertEqual(result['remaining_bytes'],0)
        self.assertIsNone(result['actions']['next'])
        self.verify(r.draft_record(result['issued']))

    def test_known_reading_index_and_fresh_context_preserve_distinct_knowledge(self):
        issued=self.issued()
        indexed=r.read_page(route='generation',execution='dispatcher',navigation=True,
                            root=self.root,ledger=self.ledger,stream=io.StringIO(),
                            known_reading_keys=[issued['reading_key']])
        self.assertEqual(indexed['progress']['remaining_bytes'],0)
        self.assertEqual(indexed['progress']['reused_bodies'],2)
        self.assertTrue(all(source['state'] == 'known' and source['remaining_bytes'] == 0
                            for source in indexed['index']))
        self.assertIsNone(indexed['reading'])
        self.assertEqual(len(r.ledger_rows(self.ledger)),1)
        complete=r.read_page(snapshot_id=indexed['snapshot'],root=self.root,ledger=self.ledger,
                             stream=io.StringIO())
        self.assertEqual(complete['body'],[])
        self.assertEqual(len(r.ledger_rows(self.ledger)),2)
        for item in complete['issued']['row']['delivery']['bodies']:
            self.assertEqual(item['origin']['key_sha256'],issued['row']['key_sha256'])
        fresh=r.read_page(route='generation',execution='dispatcher',navigation=True,
                          root=self.root,ledger=self.ledger,stream=io.StringIO())
        self.assertIsNone(fresh['reading'])
        self.assertEqual(fresh['progress']['reused_bytes'],0)
        self.assertEqual(fresh['progress']['remaining_bytes'],fresh['progress']['required_bytes'])
        self.assertEqual(len(r.ledger_rows(self.ledger)),2)

    def test_sections_retain_the_selected_family_and_complete_model_bytes(self):
        from model_prompt_input_fixtures import prompt_input
        catalog,_=self.family_catalog()
        model_file=self.root/'selected-model.json'
        model_file.write_bytes(c.encoded({'id':'synthetic-model','prompt_dialect':'family-b',
            'prompt_input':prompt_input('tag-based',vocabularies=('synthetic',))}))
        with catalog:
            indexed=r.read_page(route='generation',features=['prompt-dialect'],execution='dispatcher',
                navigation=True,model_file=model_file,root=self.root,ledger=self.ledger,stream=io.StringIO())
            indexed=self.expanded_index(indexed)
            manifest,bodies=r.capture('generation',['prompt-dialect'],execution='dispatcher',
                                      model_file=model_file,root=self.root)
            expected={meta['sha256']:raw for meta,raw in bodies}
            actual={}
            selectors=[section['selector'] for source in indexed['index'] for section in source['sections']]
            for number,selector in enumerate(reversed(selectors)):
                result=r.read_page(snapshot_id=indexed['snapshot'],section=selector,root=self.root,
                                   ledger=self.ledger,stream=io.StringIO(),page_bytes=1000000)
                for item in result['body']:
                    meta=item['metadata']
                    actual.setdefault(meta['sha256'],[]).append((meta['start'],item['text'].encode('utf-8')))
                if number<len(selectors)-1:
                    self.assertIsNone(result['reading'])
            self.assertIsNotNone(result['reading'])
            for digest,chunks in actual.items():
                self.assertEqual(b''.join(raw for _,raw in sorted(chunks)),expected[digest])
            self.assertEqual(result['issued']['row']['resources'],manifest['resources'])
            self.assertEqual(result['issued']['row']['model'],manifest['model'])
            r.require_route_reading(r.draft_record(result['issued']),root=self.root,
                                     ledgers=[self.ledger],dialect='family-b')

    def test_out_of_order_section_recovery_preserves_selected_continuation_and_work(self):
        import production_authoring_state
        import studio_workspace as studio
        import work_ledger
        self.enterContext(patch.object(production_authoring_state, 'ROOT', self.root))
        studio_root=self.root.resolve()/'studio'
        studio.init(studio_root,'section-continuation','Section continuation')
        work_ledger.begin(studio_root,'Keep the authored choices and continue the source reading.',['Compose'])
        work_before=(studio_root/'work/current.json').read_bytes()
        _write_document(self.root, 'notes/work', _section('work', b'# Work\n\n') + _section('detail', ('## Detail\n'+PARAGRAPH*3+'\n').encode()))
        indexed=r.read_page(route='generation',execution='dispatcher',navigation=True,
                            studio=studio_root,root=self.root,ledger=self.ledger,stream=io.StringIO())
        indexed=self.expanded_index(indexed)
        r.read_page(snapshot_id=indexed['snapshot'],section=indexed['index'][-1]['sections'][-1]['selector'],
                    page_bytes=8192,studio=studio_root,root=self.root,ledger=self.ledger,stream=io.StringIO())
        result=r.read_page(snapshot_id=indexed['snapshot'],section=indexed['index'][0]['sections'][0]['selector'],
                           page_bytes=17,studio=studio_root,root=self.root,ledger=self.ledger,stream=io.StringIO())
        report=production_authoring_state.inspect(studio_root)
        selected=next(row for row in report['readings'] if row['current'])
        self.assertEqual(selected['state'],'partial')
        self.assertEqual(selected['mode'],'section')
        self.assertEqual(selected['delivered_bytes'],result['progress']['delivered_bytes'])
        self.assertGreater(selected['delivered_bytes'],17)
        self.assertEqual(selected['remaining_bytes'],result['remaining_bytes'])
        self.assertTrue(selected['same_context_required'])
        self.assertTrue(result['same_context_required'])
        self.assertEqual(selected['next_actions'][0]['argv'],result['actions']['continue']['argv'])
        self.assertNotIn('--known-reading',selected['fresh_context_action']['argv'])
        self.assertEqual((studio_root/'work/current.json').read_bytes(),work_before)
        # Losing only the navigation pointer retains all source delivery and
        # opens the index without guessing which source offset was selected.
        (self.ledger.parent/'reading-snapshots'/indexed['snapshot']/'continuation.json').unlink()
        recovered=production_authoring_state.inspect(studio_root)
        selected=next(row for row in recovered['readings'] if row['current'])
        self.assertEqual(selected['mode'],'index')
        self.assertEqual(selected['delivered_bytes'],result['progress']['delivered_bytes'])
        self.assertIn('--snapshot',selected['next_actions'][0]['argv'])
        self.assertNotIn('--section',selected['next_actions'][0]['argv'])

    def test_sections_recheck_current_sources_before_complete_issuance(self):
        indexed=r.read_page(route='generation',execution='dispatcher',navigation=True,
                            root=self.root,ledger=self.ledger,stream=io.StringIO())
        r.read_page(snapshot_id=indexed['snapshot'],section=indexed['index'][-1]['selector'],
                    root=self.root,ledger=self.ledger,stream=io.StringIO())
        _write_document(self.root, 'notes/always', _section('always', b'# Changed current condition\n'))
        with self.assertRaises(r.ReadingSourcesChanged) as failure:
            r.read_page(snapshot_id=indexed['snapshot'],root=self.root,ledger=self.ledger,
                        stream=io.StringIO(),page_bytes=10000)
        self.assertEqual(failure.exception.changes[0]['document_id'],'notes/always')
        self.assertIn('--restart',failure.exception.actions['restart']['argv'])
        self.assertFalse(self.ledger.exists())

    def test_small_replay_of_complete_reading_finishes_that_page_before_issuance(self):
        first=r.read_page(route='generation',execution='dispatcher',root=self.root,
                          ledger=self.ledger,stream=io.StringIO())
        replay=r.read_page(cursor=first['cursor'],replay=True,page_bytes=8,
                           root=self.root,ledger=self.ledger,stream=io.StringIO())
        self.assertEqual(replay['remaining_bytes'],0)
        self.assertIsNone(replay['reading'])
        self.assertIsNotNone(replay['actions']['continue'])
        self.assertEqual(len(r.ledger_rows(self.ledger)),1)
        complete=r.read_page(cursor=replay['cursor'],page_bytes=10000,
                             root=self.root,ledger=self.ledger,stream=io.StringIO())
        self.assertEqual(complete['progress']['page_from'], {'body': 0, 'offset': 8})
        self.assertEqual(complete['progress']['page_to'],first['progress']['page_to'])
        self.assertNotEqual(complete['reading']['key'],first['reading']['key'])

    def test_unicode_paging_is_lossless(self):
        raw=_section('work', (PARAGRAPH+' cafﾃｩ\n').encode())
        _write_document(self.root, 'notes/work', raw)
        stream=io.StringIO();result=r.read_page(route='generation',page_bytes=13,root=self.root,ledger=self.ledger,stream=stream, execution='dispatcher')
        ranges=list(result['delivered'])
        while result['remaining_bytes']:
            self.assertNotIn('issued',result)
            self.assertFalse(self.ledger.exists())
            result=r.read_page(cursor=result['cursor'],page_bytes=13,root=self.root,ledger=self.ledger,stream=stream)
            ranges.extend(result['delivered'])
        for name in ('notes/always','notes/work'):
            original=_document_bytes(self.root, name)
            chunks=[original[x['start']:x['end']] for x in ranges if x['document_id']==name]
            self.assertEqual(b''.join(chunks),original)
            for chunk in chunks:chunk.decode('utf-8')
        self.assertIn('issued',result)
    def test_replay_then_continue(self):
        first=r.read_page(route='generation',page_bytes=23,root=self.root,ledger=self.ledger,stream=io.StringIO(), execution='dispatcher')
        replay=r.read_page(cursor=first['cursor'],replay=True,page_bytes=8,root=self.root,ledger=self.ledger,stream=io.StringIO())
        self.assertEqual(replay['delivered'][0]['start'],0)
        self.assertEqual(replay['remaining_bytes'],first['remaining_bytes'])
        self.assertEqual(replay['progress']['replay_remaining_bytes'],15)
        resumed=r.read_page(cursor=replay['cursor'],page_bytes=10000,root=self.root,ledger=self.ledger,stream=io.StringIO())
        self.assertEqual((resumed['progress']['page_from'],resumed['progress']['page_to']),
                         ({'body': 0, 'offset': 8}, {'body': 0, 'offset': 23}))
        self.assertIsNone(resumed['reading'])
    def test_cursor_cannot_skip(self):
        result=r.read_page(route='generation',page_bytes=23,root=self.root,ledger=self.ledger,stream=io.StringIO(), execution='dispatcher')
        with self.assertRaises(ValueError):r.read_page(cursor=result['snapshot']+':'+('0'*64),root=self.root,ledger=self.ledger,stream=io.StringIO())
        self.assertFalse(self.ledger.exists())
    def test_final_replay_issues_new_key(self):
        result=r.read_page(route='generation',root=self.root,ledger=self.ledger,stream=io.StringIO(), execution='dispatcher')
        new=r.read_page(cursor=result['cursor'],replay=True,root=self.root,ledger=self.ledger,stream=io.StringIO())
        self.assertNotEqual(result['issued']['reading_key'],new['issued']['reading_key'])
    def test_stale_snapshot_never_issues(self):
        result=r.read_page(route='generation',page_bytes=13,root=self.root,ledger=self.ledger,stream=io.StringIO(), execution='dispatcher')
        _write_document(self.root, 'notes/work', _section('work', (PARAGRAPH+' New source.').encode('utf-8')))
        with self.assertRaises(r.ReadingSourcesChanged) as failure:
            r.read_page(cursor=result['cursor'],page_bytes=10000,root=self.root,ledger=self.ledger,stream=io.StringIO())
        self.assertEqual(failure.exception.changes[0]['document_id'], 'notes/work')
        restart = failure.exception.as_dict()['actions']['restart']['argv']
        self.assertIn('--restart', restart)
        self.assertEqual(restart[restart.index('--reading-ledger') + 1], str(self.ledger))
        self.assertFalse(self.ledger.exists())
    def test_invalid_page_budget(self):
        with self.assertRaises(ValueError):r.read_page(route='generation',page_bytes=0,root=self.root,ledger=self.ledger, execution='dispatcher')

    def test_manifest_digest_binds_manifest_bytes_not_the_last_source(self):
        manifest_path = self.root / r.execution_routes.MANIFEST
        first = r.execution_routes.resolve('generation', execution='dispatcher', root=self.root)
        expected = c.digest(manifest_path.read_bytes())
        self.assertEqual(first['manifest_sha256'], expected)
        _write_document(self.root, 'notes/work', _section('work', b'# Changed document\nIts independent source edition.\n'))
        changed_document = r.execution_routes.resolve('generation', execution='dispatcher', root=self.root)
        self.assertEqual(changed_document['manifest_sha256'], expected)
        self.assertNotEqual(first['reads'][-1]['sections'][0]['sha256'], changed_document['reads'][-1]['sections'][0]['sha256'])
        self.manifest['features']['extra']['source_roles'] = ['declared-role']
        manifest_path.write_bytes(c.encoded(self.manifest))
        changed_manifest = r.execution_routes.resolve('generation', execution='dispatcher', root=self.root)
        self.assertNotEqual(changed_manifest['manifest_sha256'], expected)
        self.assertEqual(changed_manifest['manifest_sha256'], c.digest(manifest_path.read_bytes()))

    def test_operation_profiles_refine_selected_features_and_execution_without_new_scope(self):
        raw = (_section('work', b'# Work\nSource opening.\n\n') +
               _section('common', b'## Common\nCommon authority.\n\n') +
               _section('prepare', b'## Prepare\nExact input and recovery.\n\n') +
               _section('execute', b'## Execute\nPerform the actual send.\n'))
        _write_document(self.root, 'notes/work', raw)
        self.manifest['features']['complete'] = {'reads': ['notes/work'], 'source_roles': []}
        self.manifest['reading_scopes']['prepare'] = {'documents': {'notes/work': [
            {'sections': ['common'], 'reason': 'Preserve the common authority.'},
            {'sections': ['prepare'], 'reason': 'Prepare the exact input.', 'executions': ['dispatcher']},
            {'whole_source': True, 'reason': 'The complete specialist was explicitly selected.',
             'features_any': ['complete']}],
            'notes/extra': [{'whole_source': True, 'reason': 'Only when extra is actually selected.'}]}}
        (self.root / r.execution_routes.MANIFEST).write_bytes(c.encoded(self.manifest))
        record, bodies = r.capture('generation', execution='dispatcher', root=self.root)
        self.assertIsNone(record['scope']); self.assertIsNone(record['source_kind'])
        self.assertNotIn('notes/extra', [item['document_id'] for item in record['documents']])
        selected = [(meta, body) for meta, body in bodies if meta.get('document_id') == 'notes/work']
        self.assertEqual([meta['section_id'] for meta, _ in selected], ['common', 'prepare'])
        self.assertEqual(b''.join(body for _, body in selected), _body_bytes(raw[1:3]))
        external, external_bodies = r.capture('generation', execution='external', root=self.root)
        self.assertNotIn(b'## Prepare', b''.join(body for _, body in external_bodies))
        complete, complete_bodies = r.capture('generation', ['complete'], execution='dispatcher', root=self.root)
        self.assertEqual(b''.join(body for meta, body in complete_bodies if meta.get('document_id') == 'notes/work'), _body_bytes(raw))
        self.assertEqual(_selected_bytes(self.root, complete['documents'][-1]), _body_bytes(raw))
        ordinary, ordinary_bodies = r.capture('generation', operation='execute', execution='dispatcher', root=self.root)
        self.assertEqual(b''.join(body for meta, body in ordinary_bodies if meta.get('document_id') == 'notes/work'), _body_bytes(raw))

    def test_actual_prepare_profile_retains_complete_boundaries_and_excludes_later_procedures(self):
        resolved = r.execution_routes.resolve('generation',
            ['vocabulary', 'sparse-retrieval', 'performance-language', 'unlisted-interface'],
            operation='prepare', execution='dispatcher')
        by_path = {path: {row['section_id'] for row in sections}
                   for path, sections in resolved['section_owners'].items()}
        self.assertTrue({'form-a-prompt-from-an-image', 'form-a-prompt-from-an-idea',
                         'preserve-accepted-variation-at-its-declared-scope', 'worked-depictions',
                         'an-image-of-an-action-is-not-the-action'} <= by_path['references/runtime/production-direction'])
        self.assertFalse({'observe-and-repair', 'a-failure-must-leave-an-actionable-record'}
                         & by_path['references/runtime/production-direction'])
        self.assertTrue({'verification-and-host-forwarding', 'preview-a-prepared-request', 'failure-policy'}
                        <= by_path['references/runtime/generation-package'])
        self.assertNotIn('capture-and-recover-the-provider-result', by_path['references/runtime/generation-package'])
        self.assertFalse({'authorization-and-execution-records', 'add-authority-for-selected-canonical-use',
                          'reuse-stop-judgments-for-the-same-selected-image'}
                         & by_path['references/runtime/production-permissions'])
        self.assertNotIn('display-publication-ownership', by_path['references/runtime/studio'])
        self.assertNotIn('upload-the-selected-media-for-one-generation', by_path['references/runtime/reference-delivery'])
        self.assertNotIn('external-image-work', by_path['references/runtime/render-contract'])
        self.assertNotIn('design-a-trial', by_path['references/runtime/model-evidence'])
        for path in ('references/prompt-knowledge-boundary',
                     'references/performance-language-specification', 'references/runtime/prompt-vocabulary'):
            source = _document_bytes(r.ROOT, path)
            selected = next(item for item in resolved['reads'] if item['document_id'] == path)
            self.assertEqual(_selected_bytes(r.ROOT, selected), source)
        external = r.execution_routes.resolve('generation', operation='prepare', execution='external')
        self.assertIn('external-image-work',
                      {row['section_id'] for row in external['section_owners']['references/runtime/render-contract']})

    def test_saved_operation_profiles_read_execution_and_review_without_reopening_authoring(self):
        executed = r.execution_routes.resolve('character-sheet', operation='execute', execution='dispatcher')
        owners = executed['section_owners']
        self.assertNotIn('references/runtime/authorial-intent', owners)
        self.assertNotIn('templates/narrative/design/design-template', owners)
        self.assertNotIn('generation-package-1',
                         {row['section_id'] for row in owners['references/runtime/generation-package']})
        self.assertTrue({'execute-the-prepared-request', 'capture-and-recover-the-provider-result',
                         'forward-the-exact-verified-input', 'failure-policy'} <=
                        {row['section_id'] for row in owners['references/runtime/generation-package']})
        for path in ('references/runtime/production-request-execution',
                     'references/runtime/production-dispatch', 'references/runtime/production-recovery'):
            raw = _document_bytes(r.ROOT, path)
            selected = next(item for item in executed['reads'] if item['document_id'] == path)
            self.assertEqual(_selected_bytes(r.ROOT, selected), raw)
        reviewed = r.execution_routes.resolve('character-sheet', operation='review', execution='dispatcher')
        self.assertIn('references/runtime/authorial-intent', reviewed['section_owners'])
        self.assertNotIn('templates/narrative/design/design-template', reviewed['section_owners'])
        raw = _document_bytes(r.ROOT, 'references/runtime/production-review')
        selected = next(item for item in reviewed['reads'] if item['document_id'] == 'references/runtime/production-review')
        self.assertEqual(_selected_bytes(r.ROOT, selected), raw)
        self.assertTrue({'observe-and-repair', 'preserve-accepted-variation-at-its-declared-scope'} <=
                        {row['section_id'] for row in reviewed['section_owners']['references/runtime/production-direction']})

    def test_saved_operation_scope_covers_all_routes_and_preserves_unmanaged_specialists(self):
        manifest = c.load(r.ROOT / r.execution_routes.MANIFEST)
        for route in manifest['routes']:
            for execution in r.execution_routes.EXECUTIONS:
                for operation in ('execute', 'review'):
                    with self.subTest(route=route, execution=execution, operation=operation):
                        resolved = r.execution_routes.resolve(route, operation=operation, execution=execution)
                        self.assertTrue(resolved['reads'])
                        self.assertTrue(all(row['sections'] for row in resolved['reads']))
                        self.assertEqual(set(resolved['section_owners']), {row['document_id'] for row in resolved['reads']})
        ordinary = r.execution_routes.resolve('generation', ['geometry'], operation='review', execution='external')
        specialist = manifest['features']['geometry']['reads'][0]
        raw = _document_bytes(r.ROOT, specialist)
        selected = next(item for item in ordinary['reads'] if item['document_id'] == specialist)
        self.assertEqual(_selected_bytes(r.ROOT, selected), raw)

    def test_prepared_execution_retains_judgment_and_reopens_complete_construction_for_edits(self):
        features = ['unlisted-interface', 'body-plan', 'performance-language', 'finishing']
        executed = r.execution_routes.resolve('generation', features,
            operation='execute', execution='external')
        owners = {path: {row['section_id'] for row in sections}
                  for path, sections in executed['section_owners'].items()}
        for path in ('references/runtime/production-request-execution',
                     'references/runtime/production-external-execution',
                     'references/runtime/production-recovery', 'references/prompt-knowledge-boundary'):
            selected = next(row for row in executed['reads'] if row['document_id'] == path)
            self.assertEqual(_selected_bytes(r.ROOT, selected), _document_bytes(r.ROOT, path))
        self.assertTrue({'protected-criteria-across-runs', 'authorization-and-execution-records',
                         'stored-decisions-and-current-authority'} <=
                        owners['references/runtime/production-permissions'])
        self.assertTrue({'read-the-rendition-back-before-it-is-sent', 'final-request-dictionary-evidence'} <=
                        owners['references/runtime/prompt-writing-guide'])
        self.assertIn('9-evidence-for-a-performance-judgment',
                      owners['references/performance-language-specification'])
        self.assertTrue({'17-resolved-morphology-for-a-shot', '19-which-authority-settles-what',
                         '20-review-checklist'} <= owners['references/morphology-and-species-contracts'])
        self.assertIn('carry-the-construction-through-the-selected-interface',
                      owners['references/finishing-layers-specification'])
        for path in ('references/species-architecture', 'references/creative-core'):
            self.assertNotIn(path, owners)
        ordinary = r.execution_routes.resolve('generation', operation='execute', execution='external')
        self.assertNotIn('references/morphology-and-species-contracts', ordinary['section_owners'])

        with patch.object(r, '_live_resource_reader', return_value=lambda name: None):
            first = r.read_page(route='generation', features=features, operation='execute',
                execution='external', root=r.ROOT, ledger=self.ledger,
                stream=io.StringIO(), page_bytes=1000000)
            # Returning to editable authoring must deliver the previously deferred original
            # construction, even when the complete execution reading is already known.
            editing = r.read_page(route='generation', features=features, operation='prepare',
                execution='external', root=r.ROOT, ledger=self.ledger,
                stream=io.StringIO(), page_bytes=1000000,
                known_reading_keys=[first['reading']['key']])
            for path in ('references/species-architecture', 'references/creative-core'):
                delivered = b''.join(row['text'].encode('utf-8') for row in editing['body']
                                     if row['metadata']['document_id'] == path)
                self.assertEqual(delivered, _document_bytes(r.ROOT, path))
            for path in ('references/performance-language-specification',
                         'references/morphology-and-species-contracts',
                         'references/finishing-layers-specification'):
                selected = next(row for row in editing['issued']['row']['documents']
                                if row['document_id'] == path)
                self.assertEqual(_selected_bytes(r.ROOT, selected), _document_bytes(r.ROOT, path))
            r.require_route_reading(r.draft_record(editing['issued']), root=r.ROOT,
                ledgers=[self.ledger], features=features, execution='external', operation='prepare')
        reviewed = r.execution_routes.resolve('generation', features,
            operation='review', execution='external')
        for path in ('references/species-architecture', 'references/creative-core',
                     'references/finishing-layers-specification'):
            selected = next(row for row in reviewed['reads'] if row['document_id'] == path)
            self.assertEqual(_selected_bytes(r.ROOT, selected), _document_bytes(r.ROOT, path))

    def test_review_preserves_observation_contracts_and_reopens_complete_construction(self):
        features = ['body-plan', 'geometry', 'performance-language', 'production-spec',
                    'prompt-dialect', 'reference-delivery', 'render-contract', 'studio', 'vocabulary']
        reviewed = r.execution_routes.resolve('generation', features,
            operation='review', execution='external')
        owners = {path: {row['section_id'] for row in sections}
                  for path, sections in reviewed['section_owners'].items()}
        required = {
            'references/runtime/prompt-vocabulary': {
                'activation', 'resolve-the-active-dictionary', 'read-a-finished-prompt', 'data-contract'},
            'references/morphology-and-species-contracts': {
                '2-ownership-and-precedence', '5-body-regions-and-topology', '6-counts-and-instance-identity',
                '12-expression-and-communication-grammar', '14-identity-versus-state',
                '17-resolved-morphology-for-a-shot', '18-coverage-planning', '19-which-authority-settles-what',
                '20-review-checklist', '22-frame-character-per-part-measurement-and-accessory-geometry'},
            'references/performance-language-specification': {
                '1-why-coordinated-channels-matter', '2-ownership-and-stability',
                '4-source-observation-questions', '41-target-and-relationship', '42-eyes-lids-brows-and-optics',
                '43-mouth-jaw-tongue-beak-muzzle-and-faceplate',
                '44-cheeks-skin-fur-feathers-surface-color-and-physiology',
                '45-head-neck-shoulders-spine-torso-and-center-of-gravity',
                '46-arms-hands-paws-claws-manipulators-legs-and-feet', '47-distance-and-contact',
                '48-rhythm-and-phase', '5-declared-channels-and-subject-specific-interpretation',
                '6-interpretation-discipline', '9-evidence-for-a-performance-judgment',
                'state-grounded-application-and-observed-review'},
            'references/production-specification': {
                'ownership-boundary', 'stateless', 'object-only-scenes', 'state-aware', 'subject-record',
                'layout-and-local-views', 'performance-language', 'camera-framing-contract',
                'garment-and-growth-contracts', 'visible-coverage-and-structural-coherence',
                'subject-morphology-resolution', 'rendering-intent'},
        }
        deferred = {
            'references/runtime/prompt-vocabulary': {
                'define-a-character-with-usable-wording', 'select-wording-for-a-tag-based-model', 'search'},
            'references/morphology-and-species-contracts': {
                '16-fictional-species-workflow', '21-public-exchange-and-local-ownership'},
            'references/performance-language-specification': {
                '7-search-projection', '8-prompt-projection', '10-reference-corpus-cue-harvesting',
                'human-garment-recovery-and-adult-social-cue-collection'},
            'references/production-specification': {'state-aware-compilation', 'prompt-assembly'},
        }
        for path, sections in required.items():
            self.assertTrue(sections <= owners[path], path)
            self.assertFalse(deferred[path] & owners[path], path)
        for path in ('references/runtime/production-review', 'references/prompt-knowledge-boundary',
                     'references/species-architecture', 'references/prompt-composition-geometry',
                     'references/camera-framing-contract'):
            selected = next(row for row in reviewed['reads'] if row['document_id'] == path)
            self.assertEqual(_selected_bytes(r.ROOT, selected), _document_bytes(r.ROOT, path))
        with patch.object(r, '_live_resource_reader', return_value=lambda name: None):
            first = r.read_page(route='generation', features=features, operation='review',
                execution='external', root=r.ROOT, ledger=self.ledger,
                stream=io.StringIO(), page_bytes=1000000)
            self.assertIsNotNone(first['reading'])
            editing = r.read_page(route='generation', features=features, operation='prepare',
                execution='external', root=r.ROOT, ledger=self.ledger,
                stream=io.StringIO(), page_bytes=1000000,
                known_reading_keys=[first['reading']['key']])
            delivered = {(row['metadata']['document_id'], row['metadata']['section_id']):
                         row['text'].encode('utf-8') for row in editing['body']}
            for path, sections in deferred.items():
                document = _document(r.ROOT, path)
                for section in sections:
                    self.assertEqual(delivered[path, section], document.section(section).raw)
                selected = next(row for row in editing['issued']['row']['documents']
                                if row['document_id'] == path)
                self.assertEqual(_selected_bytes(r.ROOT, selected), _document_bytes(r.ROOT, path))
            r.require_route_reading(r.draft_record(editing['issued']), root=r.ROOT,
                ledgers=[self.ledger], features=features, execution='external', operation='prepare')

    def test_sparse_foundation_expands_to_complete_finishing_with_only_missing_bytes(self):
        path = 'references/finishing-layers-specification'
        raw = _document_bytes(r.ROOT, path)
        with patch.object(r, '_live_resource_reader', return_value=lambda name: None):
            first = r.read_page(route='generation', features=['sparse-retrieval'], execution='dispatcher',
                root=r.ROOT, ledger=self.ledger, stream=io.StringIO(), page_bytes=1000000)
            chosen = next(item for item in first['issued']['row']['documents'] if item['document_id'] == path)
            foundation = sum(section['size'] for section in chosen['sections'])
            self.assertEqual({section['section_id'] for section in chosen['sections']}, {
                'visual-construction-and-finishing', '1-purpose', '2-the-five-finishing-layers',
                '3-composition-order', 'visibility-and-surface-order', 'large-form-interval-and-degree',
                'color-and-value-as-a-shared-construction', 'shape-and-mark-as-one-drawing-grammar',
                '8-resolve-competition-and-choose-a-realizable-method', '9-observation-contract',
                '10-layer-specific-cautions'})
            self.assertGreater(foundation, 0)
            self.assertLess(foundation, len(raw))
            self.assertEqual(len(_selected_bytes(r.ROOT, chosen)), foundation)
            indexed = r.read_page(route='generation', features=['sparse-retrieval', 'finishing'],
                execution='dispatcher', root=r.ROOT, ledger=self.ledger, stream=io.StringIO(), navigation=True,
                known_reading_keys=[first['reading']['key']])
            self.assertIsNone(indexed['reading'])
            self.assertEqual(indexed['remaining_bytes'], len(raw) - foundation)
            current = r.read_page(snapshot_id=indexed['snapshot'], root=r.ROOT, ledger=self.ledger,
                stream=io.StringIO(), page_bytes=1000000)
            self.assertEqual({item['metadata']['document_id'] for item in current['body']}, {path})
            self.assertEqual(sum(len(item['text'].encode()) for item in current['body']), len(raw) - foundation)
            r.require_route_reading(r.draft_record(current['issued']), root=r.ROOT, ledgers=[self.ledger],
                                   features=['sparse-retrieval', 'finishing'], execution='dispatcher', operation='prepare')
            fresh = r.read_page(route='generation', features=['sparse-retrieval', 'finishing'],
                execution='dispatcher', root=r.ROOT, ledger=self.ledger, stream=io.StringIO(), navigation=True)
            self.assertEqual(fresh['progress']['reused_bytes'], 0)
            self.assertEqual(fresh['remaining_bytes'], fresh['progress']['required_bytes'])

    def test_public_source_index_expands_navigation_without_issuing_or_counting_delivery(self):
        import argparse
        import contextlib
        with patch.object(r, '_live_resource_reader', return_value=lambda name: None):
            indexed = r.read_page(route='generation', execution='dispatcher', root=r.ROOT,
                ledger=self.ledger, stream=io.StringIO(), navigation=True)
            source = next(row for row in indexed['index'] if row['document_id'] == 'references/runtime/authoring-work')
            self.assertFalse(source['sections_expanded'])
            self.assertEqual(source['sections'], [])
            arguments = [*indexed['actions']['index']['argv'][3:], '--index-source', source['selector']]
            parser = argparse.ArgumentParser(); r.add_read_arguments(parser)
            with contextlib.redirect_stdout(io.StringIO()), patch.object(r, '_configure_runtime', return_value=None):
                detailed = r.read_command(parser.parse_args(arguments), parser)
            self.assertEqual(detailed['index_source'], source['selector'])
            self.assertEqual((detailed['body'], detailed['reading']), ([], None))
            self.assertEqual(detailed['progress']['delivered_bytes'], 0)
            self.assertEqual(detailed['progress']['required_bytes'], indexed['progress']['required_bytes'])
            self.assertTrue(detailed['index'][0]['sections_expanded'])
            self.assertEqual(len(detailed['index'][0]['sections']), source['section_count'])
            self.assertEqual(len(detailed['selection_reasons']), 1)
            for section in detailed['index'][0]['sections']:
                self.assertEqual(section['selection_reason_ids'], ['1'])
            self.assertFalse(self.ledger.exists())
            with self.assertRaisesRegex(ValueError, 'unknown source index selector'):
                r.read_page(snapshot_id=indexed['snapshot'], index_source='not-a-source', navigation=True,
                    root=r.ROOT, ledger=self.ledger, stream=io.StringIO())



class SectionIdentityBoundaryTests(unittest.TestCase):
    """Exercise public continuations without a document-global byte identity."""

    setUp = ReadingTests.setUp

    def test_stable_selector_delivers_its_own_body_from_local_zero(self):
        _write_document(self.root, 'notes/work',
            _section('first', b'# Duplicate title\nFirst body.\n') +
            _section('second', b'# Duplicate title\nSecond body.\n'))
        indexed = r.read_page(route='generation', execution='dispatcher', navigation=True,
            root=self.root, ledger=self.ledger, stream=io.StringIO())
        page = r.read_page(snapshot_id=indexed['snapshot'], section='notes/work#second',
            page_bytes=9, root=self.root, ledger=self.ledger, stream=io.StringIO())
        self.assertEqual(page['progress']['page_from'], {'body': 2, 'offset': 0})
        self.assertEqual(page['progress']['page_to'], {'body': 2, 'offset': 9})
        self.assertEqual(page['body'][0]['metadata']['start'], 0)
        self.assertEqual(page['body'][0]['metadata']['section_id'], 'second')
        shown = page['body'][0]['text']
        page = r.read_page(cursor=page['cursor'], page_bytes=10000,
            root=self.root, ledger=self.ledger, stream=io.StringIO())
        shown += ''.join(item['text'] for item in page['body'])
        self.assertEqual(shown.encode(), _document(self.root, 'notes/work').section('second').raw)
        self.assertIsNone(page['reading'])
        complete = r.read_page(snapshot_id=indexed['snapshot'], page_bytes=10000,
            root=self.root, ledger=self.ledger, stream=io.StringIO())
        self.assertEqual([item['metadata']['section_id'] for item in complete['body']], ['always', 'first'])
        r.require_route_reading(r.draft_record(complete['issued']), root=self.root, ledgers=[self.ledger])

    def test_rehashed_cursor_cannot_skip_or_substitute_section_local_delivery(self):
        partial = r.read_page(route='generation', execution='dispatcher', page_bytes=8,
            root=self.root, ledger=self.ledger, stream=io.StringIO())
        folder = r._snapshot_dir(self.ledger, partial['snapshot'])
        original = c.load(folder / 'pages' / (partial['cursor'].split(':')[1] + '.json'))
        snapshot = c.load(folder / 'snapshot.json')
        cases = []
        skipped = copy.deepcopy(original)
        skipped['to'] = {'body': 1, 'offset': 0}
        cases.append(skipped)
        jumped = copy.deepcopy(original)
        jumped['from'] = {'body': 1, 'offset': 0}
        cases.append(jumped)
        outside = copy.deepcopy(original)
        outside['ranges'][0]['end'] = snapshot['bodies'][0]['size'] + 1
        cases.append(outside)
        different = copy.deepcopy(original)
        different['ranges'][0]['section_id'] = 'work'
        cases.append(different)
        boolean = copy.deepcopy(original)
        boolean['from']['offset'] = False
        cases.append(boolean)
        for number, page in enumerate(cases):
            with self.subTest(case=number):
                key = c.content_id(page)
                path = folder / 'pages' / (key + '.json')
                path.write_bytes(c.encoded(page))
                try:
                    with self.assertRaises(ValueError):
                        r.read_page(cursor=partial['snapshot'] + ':' + key,
                            root=self.root, ledger=self.ledger, stream=io.StringIO())
                finally:
                    path.unlink()
                self.assertFalse(self.ledger.exists())
        complete = r.read_page(cursor=partial['cursor'], page_bytes=10000,
            root=self.root, ledger=self.ledger, stream=io.StringIO())
        self.assertIsNotNone(complete['reading'])

    def test_issued_section_identity_hash_size_order_and_scope_are_bound(self):
        _write_document(self.root, 'notes/work',
            _section('first', b'# First\nFirst body.\n') +
            _section('second', b'# Second\nSecond body.\n'))
        issued = r.issue('generation', execution='dispatcher', root=self.root,
                         ledger=self.ledger, stream=io.StringIO())
        record = r.draft_record(issued)
        changed_records = []
        for field, value in (('section_id', 'other'), ('sha256', '0' * 64), ('size', 1)):
            changed = copy.deepcopy(record)
            changed['documents'][1]['sections'][0][field] = value
            changed_records.append(changed)
        changed = copy.deepcopy(record)
        changed['documents'][1]['document_id'] = 'notes/other'
        changed_records.append(changed)
        changed = copy.deepcopy(record)
        changed['documents'][1]['sections'].reverse()
        changed_records.append(changed)
        changed = copy.deepcopy(record)
        changed['documents'].reverse()
        changed_records.append(changed)
        changed = copy.deepcopy(record)
        changed['operation'], changed['scope'], changed['source_kind'] = 'adopt', 'sheet', 'production-candidate'
        changed_records.append(changed)
        for number, changed in enumerate(changed_records):
            with self.subTest(case=number), self.assertRaises(ValueError):
                r.require_route_reading(changed, root=self.root, ledgers=[self.ledger])
        r.require_route_reading(record, root=self.root, ledgers=[self.ledger])

    def test_generated_markdown_is_not_a_second_runtime_source(self):
        issued = r.issue('generation', execution='dispatcher', root=self.root,
                         ledger=self.ledger, stream=io.StringIO())
        (self.root / 'notes/work.md').write_bytes(b'# Unrelated display file\n')
        record = r.draft_record(issued)
        r.require_route_reading(record, root=self.root, ledgers=[self.ledger])
        reused = r.read_page(route='generation', execution='dispatcher', root=self.root,
            ledger=self.ledger, stream=io.StringIO(), known_reading_keys=[issued['reading_key']])
        self.assertEqual(reused['body'], [])
        self.assertEqual(reused['progress']['reused_bytes'], reused['progress']['required_bytes'])

    def test_current_matching_delivery_can_be_reused_from_either_known_key(self):
        first = r.issue('generation', execution='dispatcher', root=self.root,
                        ledger=self.ledger, stream=io.StringIO())
        other = r.read_page(route='generation', execution='dispatcher', root=self.root,
                            ledger=self.ledger, stream=io.StringIO())
        keys = [first['reading_key'], other['reading']['key']]
        for known in (keys, list(reversed(keys))):
            current = r.read_page(route='generation', execution='dispatcher', root=self.root,
                ledger=self.ledger, stream=io.StringIO(), known_reading_keys=known)
            self.assertEqual(current['body'], [])
            self.assertEqual(current['progress']['reused_bytes'], current['progress']['required_bytes'])
            r.require_route_reading(r.draft_record(current['issued']), root=self.root, ledgers=[self.ledger])

    def test_reordered_sections_during_delivery_require_a_new_snapshot(self):
        sections = (_section('first', b'# First\nFirst body.\n') +
                    _section('second', b'# Second\nSecond body.\n'))
        _write_document(self.root, 'notes/work', sections)
        partial = r.read_page(route='generation', execution='dispatcher', page_bytes=8,
            root=self.root, ledger=self.ledger, stream=io.StringIO())
        _write_document(self.root, 'notes/work', list(reversed(sections)))
        with self.assertRaises(r.ReadingSourcesChanged) as refused:
            r.read_page(cursor=partial['cursor'], page_bytes=10000,
                root=self.root, ledger=self.ledger, stream=io.StringIO())
        self.assertEqual(refused.exception.changes[0]['document_id'], 'notes/work')
        self.assertEqual(refused.exception.changes[0]['change'], 'reordered')
        self.assertFalse(self.ledger.exists())
        fresh = r.read_page(route='generation', execution='dispatcher', root=self.root,
            ledger=self.ledger, stream=io.StringIO())
        self.assertEqual([row['metadata']['section_id'] for row in fresh['body']], ['always', 'second', 'first'])
        r.require_route_reading(r.draft_record(fresh['issued']), root=self.root, ledgers=[self.ledger])


class CurrentStageResponsibilityTests(unittest.TestCase):
    """Deliver edit decisions now and complete mechanical procedures at their owner."""

    def selection(self, stage=None, *, operation=None, execution='external', features=None):
        scope = None if stage is None else {
            'stage': stage, 'composition': 'compose',
            'source_formats': ['image', 'json', 'text'], 'documents': ['production_spec'],
            'render_operation': 'imageInference',
            'conditions': ['comparison-baseline', 'image-source', 'production-spec',
                           'references', 'semantic-edit'],
        }
        result = r.execution_routes.resolve('generation',
            ['semantic-instruction-edit'] if features is None else features,
            execution=execution, operation=operation, authoring_scope=scope)
        return {item['document_id']: {part['section_id']: part for part in item['sections']}
                for item in result['reads']}

    def assert_complete(self, selected, document, section):
        original = _document(r.ROOT, document).section(section)
        self.assertEqual(selected[document][section], original.metadata())

    def test_character_scale_owner_reaches_open_work_and_informs_review(self):
        import production_reading_scope

        document = 'references/runtime/production-direction'
        source = _document(r.ROOT, document)
        framing = 'choose-framing-from-the-intended-effect'
        framing_link = ('(#' + framing + ')').encode('ascii')

        def direction(route, execution, stage, conversational):
            scope = None
            if stage != 'review':
                if conversational:
                    scope = production_reading_scope.conversation(stage=stage, no_sources=True)
                else:
                    scope = {'stage': stage, 'composition': 'compose', 'source_formats': [],
                             'documents': [], 'render_operation': 'generation', 'conditions': []}
            _, bodies = r.capture(route, execution=execution, authoring_scope=scope,
                                  operation='review' if stage == 'review' else 'author')
            return {meta['section_id']: raw for meta, raw in bodies if meta.get('document_id') == document}

        for route, execution, conversational in (('prompt-only', 'authored', True),
                                                  ('prompt-only', 'authored', False),
                                                  ('generation', 'external', False),
                                                  ('generation', 'dispatcher', False)):
            for stage in ('definition', 'depiction', 'rendition', 'review'):
                if conversational and stage == 'review':
                    continue  # Conversation reviews the actual input at rendition.
                with self.subTest(execution=execution, conversation=conversational, stage=stage):
                    selected = direction(route, execution, stage, conversational)
                    if stage in ('definition', 'depiction'):
                        self.assertEqual(selected[framing], source.section(framing).raw)
                        for owner in ('choose-an-open-depiction', 'form-a-prompt-from-an-idea'):
                            self.assertIn(framing_link, selected[owner])
                    else:
                        self.assertNotIn('choose-an-open-depiction', selected)
                    if stage == 'rendition':
                        carry = 'carry-the-chosen-depiction-into-the-input'
                        self.assertEqual(selected[carry], source.section(carry).raw)
                    if stage == 'review' or (conversational and stage == 'rendition'):
                        self.assertIn(framing_link, selected['review-the-complete-input'])

    def test_literal_amendment_reads_the_retained_prompt_and_its_revision_contract(self):
        import argparse
        import authoring_work
        import production_reading_scope
        parser = argparse.ArgumentParser()
        r.add_read_arguments(parser)
        work = authoring_work.begin_work(operation='amend',
            request='Change the label to amber and the handle to blue. Keep everything else.',
            baseline={'prompt': 'A red label and a white handle.'})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'work.json'
            args = ['prompt-only', '--work', str(path), '--stage', 'rendition']
            c.atomic(path, c.encoded(work))
            ordinary = r._conversation_selection(parser.parse_args(args))
            chosen = r._conversation_selection(parser.parse_args([*args, '--condition', 'literal-amendment']))
            self.assertEqual(ordinary['conditions'], [])
            self.assertEqual(chosen['conditions'], ['literal-amendment'])
            with self.assertRaisesRegex(ValueError, 'rendition'):
                r._conversation_selection(parser.parse_args([*args[:-1], 'depiction', '--condition', 'literal-amendment']))
            c.atomic(path, c.encoded(authoring_work.begin_work(operation='compose')), replace=True)
            with self.assertRaisesRegex(ValueError, 'baseline'):
                r._conversation_selection(parser.parse_args([*args, '--condition', 'literal-amendment']))

        def read(scope, *features):
            result = r.execution_routes.resolve('prompt-only', ['revision-guidance', *features],
                                                 execution='authored', authoring_scope=scope)
            return {item['document_id']: {part['section_id']: part for part in item['sections']}
                    for item in result['reads']}

        brief = read(chosen)
        for section in ('apply-sources-to-this-candidate', 'write-the-revised-image',
                        'complete-the-received-input', 'inspect-and-deliver'):
            self.assert_complete(brief, 'references/runtime/authoring-work', section)
        self.assert_complete(brief, 'references/runtime/revision-contract', 'read-and-deliver-the-result')
        self.assertNotIn('references/runtime/production-variation', brief)
        self.assertNotIn('references/runtime/render-contract', brief)
        self.assertIn('references/runtime/production-variation', read(ordinary))
        targeted = read(chosen, 'prompt-dialect')
        self.assert_complete(targeted, 'references/runtime/render-contract', 'read-the-models-guidance')
        self.assert_complete(targeted, 'references/runtime/render-contract', 'prompt-input')
        for owner in ('references/runtime/prompt-writing-guide', 'references/runtime/prompt-weighting'):
            self.assertEqual(targeted[owner], read(ordinary, 'prompt-dialect')[owner])
        for formats, conditions in ((['image'], []), (['binary'], []), (['text'], ['target-change']),
                                    (['json'], []), (['text'], ['render-intent'])):
            with self.subTest(formats=formats, conditions=conditions):
                broader = production_reading_scope.conversation(stage='rendition', composition='amend',
                    source_formats=formats, conditions=conditions)
                explicit = production_reading_scope.conversation(stage='rendition', composition='amend',
                    source_formats=formats, conditions=[*conditions, 'literal-amendment'])
                self.assertEqual(read(explicit), read(broader))

    def test_rendition_retains_edit_meaning_and_current_context_contract(self):
        selected = self.selection('rendition')
        document = 'references/runtime/semantic-instruction-edit'
        for section in ('instruction-editing-of-an-existing-image',
                        'resolve-the-intended-change', 'answer-the-draft-and-prepare',
                        'author-and-bind-the-task', 'retain-rendering-and-retrieval-evidence',
                        'select-the-model-and-transport'):
            self.assert_complete(selected, document, section)
        for section in ('start-from-the-accepted-image',
                        'prepare-supplied-references-for-dispatch',
                        'execute-through-an-external-host', 'review-and-transferable-findings'):
            self.assertNotIn(section, selected[document])
        for stage in ('definition', 'depiction', 'rendition', 'prepare'):
            with self.subTest(stage=stage):
                current = self.selection(stage)
                self.assert_complete(current, 'references/runtime/production-workflow',
                                     'read-the-current-stage')
                self.assert_complete(current, 'references/runtime/production-authoring',
                                     'keep-the-reading-at-its-current-scope')
                self.assert_complete(current, 'references/runtime/production-authoring',
                                     'preserve-authored-authority')
        self.assertNotIn(document, self.selection('rendition', features=[]))

    def test_moved_edit_procedures_are_complete_at_their_actual_operation(self):
        document = 'references/runtime/semantic-instruction-edit'
        cases = (
            (self.selection('definition'), 'start-from-the-accepted-image'),
            (self.selection('prepare', execution='dispatcher'),
             'prepare-supplied-references-for-dispatch'),
            (self.selection(operation='execute'), 'execute-through-an-external-host'),
            (self.selection(operation='review'), 'review-and-transferable-findings'),
        )
        for selected, section in cases:
            with self.subTest(section=section):
                self.assert_complete(selected, document, section)
        self.assertNotIn('prepare-supplied-references-for-dispatch',
                         self.selection('prepare')[document])

    def test_manual_reader_contract_stays_complete_outside_ordinary_stage_actions(self):
        document = 'references/runtime/production-authoring'
        manual = ('read-the-required-source-bodies', 'choose-a-source-range',
                  'deliver-every-required-byte', 'recover-an-interrupted-source-delivery',
                  'preserve-reading-scope-and-evidence', 'reuse-complete-knowledge-in-this-context',
                  'rebuild-knowledge-in-a-fresh-context')
        direct = self.selection(operation='author')
        prepared = self.selection(operation='prepare')
        staged = self.selection('rendition')
        for section in manual:
            with self.subTest(section=section):
                self.assert_complete(direct, document, section)
                self.assert_complete(prepared, document, section)
                self.assertNotIn(section, staged[document])


class AuthoringScopeTests(unittest.TestCase):
    """Keep current staged work separate from historical delivery evidence."""

    def setUp(self):
        ReadingTests.setUp(self)
        self.raw = ((_section('work', b'# Work\n\nShared authoring contract.\n\n') + _section('definition', b'## Definition\n\nEstablish the requested subject.\n\n') + _section('depiction', b'## Depiction\n\nDevelop the intended depiction.\n\n') + _section('image-source', b'## Image source\n\nPreserve selected source authority and exclusions.\n\n') + _section('wording', b'## Wording\n\nWrite the actual selected prompt.\n\n') + _section('native-request', b'## Native request\n\nBind carriers without rewriting the chosen content.\n')))
        _write_document(self.root, 'notes/work', self.raw)
        self.manifest['reading_scopes']['authoring'] = {'documents': {
            'notes/work': [
                {'sections': ['work'], 'reason': 'The common contract applies at every stage.'},
                {'stages': ['definition'], 'sections': ['definition'], 'reason': 'Define the subject now.'},
                {'stages': ['depiction'], 'sections': ['depiction'], 'reason': 'Develop the picture now.'},
                {'stages': ['depiction'], 'conditions_any': ['image-source'], 'sections': ['image-source'],
                 'reason': 'A selected image retains its scoped source authority.'},
                {'stages': ['rendition'], 'sections': ['wording'], 'reason': 'Write the selected depiction now.'},
                {'stages': ['prepare'], 'sections': ['native-request'], 'reason': 'Bind the prepared request now.'}],
            'notes/always': [{'stages': ['definition', 'depiction'], 'whole_source': True,
                                 'reason': 'Resolve source meanings while defining and depicting.'}],
            'notes/unselected': [{'whole_source': True, 'reason': 'Only the selected specialist owns this source.'}]}}
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))

    def scope(self, stage='definition', conditions=None):
        return {'stage': stage, 'composition': 'compose', 'source_formats': ['text'],
                'documents': [], 'render_operation': 'generation', 'conditions': sorted(conditions or [])}

    def start(self, stage='definition', **kwargs):
        return r.read_page(route='generation', execution='external', root=self.root, ledger=self.ledger,
            stream=io.StringIO(), page_bytes=1000000, authoring_scope=self.scope(stage), **kwargs)

    def test_selected_stage_preserves_exact_text_and_unmanaged_specialist(self):
        result = self.start(features=['extra'])
        bodies = {}
        for item in result['body']:
            identifier = item['metadata']['document_id']
            bodies[identifier] = bodies.get(identifier, '') + item['text']
        text = ''.join(bodies.values())
        self.assertIn('Establish the requested subject.', text)
        self.assertNotIn('Develop the intended depiction.', text)
        self.assertNotIn('Bind carriers without rewriting', text)
        self.assertEqual(bodies['notes/extra'], _document_bytes(self.root, 'notes/extra').decode('utf-8'))
        self.assertNotIn('notes/unselected', bodies)
        record = r.draft_record(result['issued'])
        self.assertEqual(record['authoring_scope'], self.scope())
        for document in record['documents']:
            source = _document(self.root, document['document_id'])
            for part in document['sections']:
                self.assertEqual(part, source.section(part['section_id']).metadata())
        r.require_route_reading(record, root=self.root, ledgers=[self.ledger])

    def test_source_conditions_add_selected_image_contract_only_when_applicable(self):
        for conditions, expected in (([], False), (['image-source'], True), (['unknown-sources'], True)):
            with self.subTest(conditions=conditions):
                scope = self.scope('depiction', conditions)
                manifest, bodies = r.capture('generation', execution='external', root=self.root, authoring_scope=scope)
                self.assertEqual(b'Preserve selected source authority' in b''.join(raw for _, raw in bodies), expected)
                self.assertEqual(manifest['authoring_scope'], scope)
        prepared = self.start('prepare')
        self.assertEqual(prepared['metadata']['operation'], 'prepare')
        self.assertNotIn('notes/always', {item['metadata']['document_id'] for item in prepared['body']})

    def test_current_stage_requires_its_sections_and_whole_source_read_can_cover_them(self):
        definition = r.draft_record(self.start()['issued'])
        with self.assertRaises(r.ReadingSourcesChanged) as missing:
            r.require_route_reading(definition, root=self.root, ledgers=[self.ledger],
                authoring_scope=self.scope('prepare'), operation='prepare')
        comparison = missing.exception.as_dict()['scope_comparison']
        self.assertIn({'field': 'authoring_scope.stage', 'before': 'definition', 'required': 'prepare'},
                      comparison['changed_inputs'])
        self.assertEqual([row['section_id'] for row in comparison['required_new_bodies']], ['native-request'])
        native = _document(self.root, 'notes/work').section('native-request')
        self.assertEqual(comparison['reading_estimate']['additional_bytes'], len(native.raw))
        whole = r.issue('generation', execution='external', root=self.root, ledger=self.ledger, stream=io.StringIO())
        r.require_route_reading(r.draft_record(whole), root=self.root, ledgers=[self.ledger],
            authoring_scope=self.scope('prepare'), operation='prepare')
        changed = copy.deepcopy(definition)
        changed['authoring_scope']['stage'] = 'depiction'
        with self.assertRaisesRegex(ValueError, 'issuance differs'):
            r.require_route_reading(changed, root=self.root, ledgers=[self.ledger])
        for operation in ('execute', 'review'):
            with self.assertRaisesRegex(ValueError, 'own reading action'):
                r.capture('generation', execution='external', operation=operation, root=self.root,
                    authoring_scope=self.scope())

    def test_stage_change_reuses_only_explicit_current_context_sections(self):
        first = self.start()
        second = self.start('depiction', known_reading_keys=[first['reading']['key']])
        self.assertGreater(second['progress']['reused_bytes'], 0)
        self.assertGreater(second['progress']['delivered_bytes'], 0)
        text = ''.join(item['text'] for item in second['body'])
        self.assertIn('Develop the intended depiction.', text)
        self.assertNotIn('Establish the requested subject.', text)
        self.assertNotIn('Shared authoring contract.', text)
        fresh = self.start('depiction', navigation=True)
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertEqual(fresh['remaining_bytes'], second['progress']['required_bytes'])
        self.assertFalse(fresh['same_context_required'])

    def test_public_choices_and_restart_keep_current_stage_without_inheriting_knowledge(self):
        import argparse
        import contextlib
        import production_reading_scope
        import studio_workspace
        studio = self.root / 'studio'
        studio_workspace.init(studio, 'stage-reading', 'Synthetic authoring stages')
        task = {'route': 'generation', 'execution': 'external', 'features': []}
        choices = {'target': None}
        def command(words):
            parser = argparse.ArgumentParser(); r.add_read_arguments(parser)
            args = parser.parse_args(words)
            with contextlib.redirect_stdout(io.StringIO()), patch.object(r, 'ROOT', self.root), \
                 patch.object(r, '_configure_runtime', return_value=None):
                return r.read_command(args, parser)
        with patch.object(production_reading_scope, 'from_choices', return_value=(self.scope(), task, choices)) as acquire:
            indexed = command(['--root', str(studio), '--choices', 'work/input/choices.json',
                               '--reading-ledger', str(self.ledger)])
        acquire.assert_called_once_with(studio, 'work/input/choices.json', include_choices=True)
        self.assertEqual(indexed['metadata']['authoring_scope'], self.scope())
        first = command(indexed['actions']['all']['argv'][3:])
        self.assertIn('--choices', first['context_reuse']['operations']['author']['argv'])
        record = c.load(Path(first['reading']['record_absolute']))
        self.assertEqual(record['authoring_scope'], self.scope())
        with patch.object(production_reading_scope, 'from_choices',
                          return_value=(self.scope('depiction'), task, choices)) as reacquire:
            fresh = command(first['actions']['restart']['argv'][3:])
        reacquire.assert_called_once_with(studio, 'work/input/choices.json', include_choices=True)
        self.assertEqual(fresh['metadata']['authoring_scope'], self.scope('depiction'))
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertEqual(fresh['remaining_bytes'], fresh['progress']['required_bytes'])
        self.assertFalse(fresh['same_context_required'])
        self.assertIsNone(fresh['reading'])
        snapshot = c.load(self.ledger.parent / 'reading-snapshots' / fresh['snapshot'] / 'snapshot.json')
        self.assertEqual(snapshot['choices'], 'work/input/choices.json')


class ScopedReadingTests(unittest.TestCase):
    """Prove destination/source contracts and exact same-context section reuse."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'config').mkdir()
        (self.root / 'notes').mkdir()
        self.ledger = self.root / 'work/reads.jsonl'
        self.document = 'notes/contract'
        self.raw = (_section('contract', b'# Contract\nOriginal source opening.\n\n') + _section('common', b'## Common\nThe common condition.\n\n') + _section('slot', b'## Slot\nThe complete slot decision and recovery.\n\n') + _section('sheet', b'## Sheet\nThe complete canonical approval and recovery.\n\n') + _section('catalog', b'## Catalog\nThe exact new catalog destination and retry.\n\n') + _section('imported', b'## Imported\nThe imported source approval and recovery.\n\n') + _section('withdrawal', b'## Withdrawal\nThe actual ending decision and historical proof.\n'))
        _write_document(self.root, self.document, self.raw)
        base = {'reads': [self.document], 'executions': {mode: [] for mode in r.execution_routes.EXECUTIONS}}
        def selection(heading, *, scopes=None, sources=None):
            value = {'sections': [heading], 'reason': 'Complete ' + heading + ' contract, including its authority and recovery.'}
            if scopes is not None:
                value['scopes'] = scopes
            if sources is not None:
                value['source_kinds'] = sources
            return value
        self.manifest = {
            'operation_contexts': {name: copy.deepcopy(base) for name in r.execution_routes.OPERATIONS},
            'routes': {'development': {'default_operation': 'author', 'reads': [], 'features': [], 'stages': []},
                       'adoption': {'default_operation': 'adopt', 'reads': [], 'features': [], 'stages': []}},
            'features': {},
            'reading_scopes': {
                'adopt': {'documents': {self.document: [selection('common'),
                    selection('slot', scopes=['delivery-only', 'studio-slot']),
                    selection('sheet', scopes=['sheet', 'catalog'], sources=['production-candidate']),
                    selection('imported', scopes=['sheet', 'catalog'], sources=['imported-iteration']),
                    selection('catalog', scopes=['catalog'])]}},
                'withdraw': {'documents': {self.document: [selection('common'), selection('withdrawal')]}}}}
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))

    def start(self, scope='studio-slot', source_kind='production-candidate', **kwargs):
        return r.read_page(route='adoption', operation='adopt', execution='dispatcher',
                          scope=scope, source_kind=source_kind, root=self.root, ledger=self.ledger,
                          stream=io.StringIO(), **kwargs)

    def finish(self, indexed, *, root=None, ledger=None, page_bytes=16384, publish_record=False):
        pages, total, response = [], 0, indexed
        while True:
            response = r.read_page(snapshot_id=indexed['snapshot'] if not pages else None,
                cursor=response['cursor'] if pages else None, root=root or self.root,
                ledger=ledger or self.ledger, stream=io.StringIO(), page_bytes=page_bytes,
                publish_record=publish_record)
            pages.append(response)
            for item in response['body']:
                meta = item['metadata']; raw = item['text'].encode('utf-8')
                if meta['kind'] == 'document-section':
                    section = _document(root or self.root, meta['document_id']).section(meta['section_id'])
                    self.assertEqual(section.raw[meta['start']:meta['end']], raw)
                    self.assertEqual(section.sha256, meta['sha256'])
                    self.assertEqual(section.size, meta['total'])
                total += len(raw)
            if response['reading'] is not None:
                break
            self.assertNotIn('issued', response)
            self.assertIsNotNone(response['actions']['continue'])
            self.assertLess(len(pages), 100)
        return response, pages, total

    def test_operation_destinations_and_source_owners_are_independent(self):
        for source_kind in r.execution_routes.SOURCE_KINDS:
            for scope in ('studio-slot', 'sheet', 'catalog'):
                with self.subTest(scope=scope, source_kind=source_kind):
                    record, bodies = r.capture('adoption', operation='adopt', execution='dispatcher',
                        scope=scope, source_kind=source_kind, root=self.root)
                    self.assertEqual((record['scope'], record['source_kind']), (scope, source_kind))
                    text = b''.join(raw for _, raw in bodies)
                    self.assertNotIn(b'## Withdrawal', text)
                    self.assertEqual(b'## Catalog' in text, scope == 'catalog')
                    self.assertEqual(b'## Imported' in text, scope != 'studio-slot' and source_kind == 'imported-iteration')
        with self.assertRaisesRegex(ValueError, '--scope.*--source-kind'):
            r.capture('adoption', execution='dispatcher', root=self.root)
        with self.assertRaisesRegex(ValueError, 'withdraw reading uses --scope sheet'):
            r.capture('adoption', operation='withdraw', execution='dispatcher', scope='catalog',
                      source_kind='production-candidate', root=self.root)
        record, bodies = r.capture('adoption', operation='withdraw', execution='dispatcher', scope='sheet',
                                  source_kind='production-candidate', root=self.root)
        self.assertIn(b'## Withdrawal', b''.join(raw for _, raw in bodies))
        self.assertEqual(record['operation'], 'withdraw')

    def test_complete_selected_sections_issue_only_after_every_required_byte(self):
        indexed = self.start(navigation=True)
        self.assertIsNone(indexed['reading'])
        self.assertFalse(self.ledger.exists())
        for source in indexed['index']:
            self.assertTrue(source['sections'])
            for section in source['sections']:
                self.assertTrue(section['selection_reason_ids'])
                self.assertTrue(all(key in indexed['selection_reasons'] for key in section['selection_reason_ids']))
                self.assertGreater(section['bytes'], 0)
        result, pages, total = self.finish(indexed, page_bytes=13, publish_record=True)
        self.assertGreater(len(pages), 1)
        record = c.load(Path(result['reading']['record_absolute']))
        self.assertEqual((record['scope'], record['source_kind']), ('studio-slot', 'production-candidate'))
        document = record['documents'][0]
        acquired = _document(self.root, self.document)
        self.assertEqual(document, {'document_id': self.document,
            'sections': [acquired.section(name).metadata() for name in ('common', 'slot')]})
        self.assertEqual(total, sum(section['size'] for section in document['sections']))
        r.require_route_reading(record, root=self.root, ledgers=[self.ledger], scope='studio-slot',
                              source_kind='production-candidate')
        changed = copy.deepcopy(record)
        changed['documents'][0]['sections'] = changed['documents'][0]['sections'][:1]
        with self.assertRaisesRegex(ValueError, 'issuance differs'):
            r.require_route_reading(changed, root=self.root, ledgers=[self.ledger])
        row = copy.deepcopy(result['issued']['row'])
        row['delivery']['bodies'].pop()
        with self.assertRaisesRegex(ValueError, 'does not cover'):
            r._validate_delivery(row)

    def test_known_whole_source_covers_selected_sections_with_original_witness(self):
        whole = r.issue('development', execution='dispatcher', root=self.root, ledger=self.ledger, stream=io.StringIO())
        indexed = self.start(scope='sheet', navigation=True, known_reading_keys=[whole['reading_key']])
        self.assertIsNone(indexed['reading'])
        self.assertEqual(indexed['progress']['remaining_bytes'], 0)
        result, pages, delivered = self.finish(indexed)
        self.assertEqual(delivered, 0)
        for part in result['issued']['row']['delivery']['bodies']:
            self.assertEqual(part['origin']['key_sha256'], whole['row']['key_sha256'])
            self.assertEqual(part['source_body'], part['body'])
            self.assertIn(part['body']['section_id'], ('common', 'sheet'))
            section = _document(self.root, self.document).section(part['body']['section_id'])
            self.assertEqual(part['body'], {'kind': 'document-section', 'document_id': self.document,
                                          **section.metadata()})
        r.require_route_reading(r.draft_record(whole), root=self.root, ledgers=[self.ledger],
                              operation='adopt', scope='sheet', source_kind='production-candidate')

    def test_scope_expansion_delivers_only_missing_sections(self):
        slot = self.start()
        slot_record = r.draft_record(slot['issued'])
        with self.assertRaises(r.ReadingSourcesChanged) as missing:
            r.require_route_reading(slot_record, root=self.root, ledgers=[self.ledger],
                                  scope='sheet', source_kind='production-candidate')
        self.assertEqual(missing.exception.changes[0]['change'], 'scope-expanded')
        self.assertEqual(missing.exception.changes[0]['missing_sections'], ['sheet'])
        comparison = missing.exception.as_dict()['scope_comparison']
        self.assertEqual(comparison['changed_inputs'], [
            {'field': 'scope', 'before': 'studio-slot', 'required': 'sheet'}])
        self.assertEqual([row['section_id'] for row in comparison['required_new_bodies']], ['sheet'])
        reason_ids = comparison['required_new_bodies'][0]['selection_reason_ids']
        self.assertTrue(reason_ids)
        self.assertTrue(all(comparison['selection_reasons'][key] for key in reason_ids))
        common = _document(self.root, self.document).section('common')
        required_sheet = _document(self.root, self.document).section('sheet')
        estimate = comparison['reading_estimate']
        self.assertEqual(estimate['matching_previous_bytes'], len(common.raw))
        self.assertEqual(estimate['additional_bytes'], len(required_sheet.raw))
        self.assertEqual(estimate['required_bytes'], len(common.raw) + len(required_sheet.raw))
        self.assertIn('explicit live reading context', estimate['meaning'])
        sheet = self.start(scope='sheet', known_reading_keys=[slot['reading']['key']])
        self.assertEqual([row['metadata']['section_id'] for row in sheet['body']], ['sheet'])
        self.assertTrue(sheet['body'][0]['text'].startswith('## Sheet'))
        catalog = self.start(scope='catalog', known_reading_keys=[slot['reading']['key'], sheet['reading']['key']])
        self.assertEqual([row['metadata']['section_id'] for row in catalog['body']], ['catalog'])
        self.assertTrue(catalog['body'][0]['text'].startswith('## Catalog'))
        indexed = r.read_page(route='development', execution='dispatcher', navigation=True,
            root=self.root, ledger=self.ledger, stream=io.StringIO(),
            known_reading_keys=[slot['reading']['key'], sheet['reading']['key'], catalog['reading']['key']])
        self.assertGreater(indexed['progress']['reused_bytes'], 0)
        self.assertGreater(indexed['progress']['remaining_bytes'], 0)
        result, pages, total = self.finish(indexed, page_bytes=17)
        text = ''.join(item['text'] for page in pages for item in page['body'])
        self.assertIn('# Contract', text)
        self.assertIn('## Imported', text)
        self.assertIn('## Withdrawal', text)
        self.assertNotIn('## Common', text)
        self.assertNotIn('## Slot', text)
        self.assertEqual(total + result['progress']['reused_bytes'], len(_body_bytes(self.raw)))
        self.assertEqual(result['context_reuse']['curation_scopes'], [])
        self.assertIn('reading_action', result['context_reuse']['curation_guidance'])
        r.require_route_reading(r.draft_record(result['issued']), root=self.root, ledgers=[self.ledger])

    def test_edition_diagnostic_is_repeatable_and_counts_only_changed_complete_bodies(self):
        slot = self.start()
        record = r.draft_record(slot['issued'])
        ledger = self.ledger.read_bytes()
        _write_document(self.root, self.document,
            _replace_body(self.raw, b'The common condition.', b'The changed common condition.'))
        previous = None
        for _ in range(3):
            with self.assertRaises(r.ReadingSourcesChanged) as failed:
                r.require_route_reading(record, root=self.root, ledgers=[self.ledger])
            diagnostic = failed.exception.as_dict()
            self.assertEqual(diagnostic['changes'][0]['change'], 'modified')
            comparison = diagnostic['scope_comparison']
            self.assertEqual(comparison['changed_inputs'], [])
            self.assertEqual([row['section_id'] for row in comparison['required_new_bodies']], ['common'])
            changed = _document(self.root, self.document).section('common')
            retained = _document(self.root, self.document).section('slot')
            self.assertEqual(comparison['reading_estimate']['additional_bytes'], len(changed.raw))
            self.assertEqual(comparison['reading_estimate']['matching_previous_bytes'], len(retained.raw))
            if previous is not None:
                self.assertEqual(diagnostic, previous)
            previous = diagnostic
        self.assertEqual(self.ledger.read_bytes(), ledger)

    def test_fresh_context_rereads_and_unrelated_source_change_reuses_current_sections(self):
        first = self.start(scope='sheet')
        indexed = self.start(scope='sheet', navigation=True)
        self.assertEqual(indexed['progress']['reused_bytes'], 0)
        self.assertEqual(indexed['remaining_bytes'], first['progress']['required_bytes'])
        fresh, pages, total = self.finish(indexed)
        self.assertEqual(total, first['progress']['required_bytes'])
        _write_document(self.root, self.document, self.raw + _section('unselected-note', b'Unrelated source maintenance.\n'))
        changed = self.start(scope='sheet', known_reading_keys=[fresh['reading']['key']])
        self.assertEqual(changed['progress']['reused_bytes'], changed['progress']['required_bytes'])
        self.assertEqual(changed['progress']['delivered_bytes'], 0)
        self.assertEqual(changed['issued']['row']['documents'], fresh['issued']['row']['documents'])
        r.require_route_reading(r.draft_record(changed['issued']), root=self.root, ledgers=[self.ledger])
        partial = self.start(scope='sheet', page_bytes=11)
        _write_document(self.root, self.document, self.raw)
        unchanged = r.read_page(cursor=partial['cursor'], root=self.root, ledger=self.ledger,
            stream=io.StringIO(), page_bytes=10000)
        self.assertIsNotNone(unchanged['reading'])
        partial = self.start(scope='sheet', page_bytes=11)
        _write_document(self.root, self.document, _replace_body(self.raw, b'The common condition.', b'The current condition.'))
        before = self.ledger.read_bytes()
        with self.assertRaises(r.ReadingSourcesChanged):
            r.read_page(cursor=partial['cursor'], root=self.root, ledger=self.ledger,
                        stream=io.StringIO(), page_bytes=10000)
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_added_earlier_sections_leave_required_bodies_and_issuance_independent(self):
        whole = r.issue('development', execution='dispatcher', root=self.root, ledger=self.ledger, stream=io.StringIO())
        prefix = _section('new-preface', b'# New preface\nAn unrelated maintenance note.\n\n')
        _write_document(self.root, self.document, prefix + self.raw)
        indexed = self.start(scope='sheet', navigation=True, known_reading_keys=[whole['reading_key']])
        self.assertEqual(indexed['body'], [])
        self.assertEqual(indexed['progress']['same_context_new_bytes'], 0)
        self.assertEqual(indexed['progress']['fresh_context_bytes'], indexed['progress']['reused_bytes'])
        self.assertTrue(all(row['state'] == 'known' for row in indexed['index']))
        self.assertTrue(all(row['selection_scope'] == 'selected-sections' for row in indexed['index']))
        result, pages, total = self.finish(indexed)
        self.assertEqual(total, 0)
        for item in result['issued']['row']['delivery']['bodies']:
            self.assertEqual(item['origin']['key_sha256'], whole['row']['key_sha256'])
            self.assertEqual(item['source_body'], item['body'])
            section = _document(self.root, self.document).section(item['body']['section_id'])
            self.assertEqual(item['body']['sha256'], c.digest(section.raw))
        r.require_route_reading(r.draft_record(result['issued']), root=self.root, ledgers=[self.ledger])
        fresh = self.start(scope='sheet')
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertEqual(fresh['progress']['delivered_bytes'], indexed['progress']['fresh_context_bytes'])

    def test_changed_selected_section_delivers_only_that_section_and_retains_others(self):
        first = self.start(scope='catalog')
        replacement = b'The revised canonical approval has its own recovery.'
        current = _replace_body(self.raw, b'The complete canonical approval and recovery.', replacement)
        _write_document(self.root, self.document, current)
        second = self.start(scope='catalog', known_reading_keys=[first['reading']['key']])
        self.assertEqual(len(second['body']), 1)
        self.assertEqual(second['body'][0]['text'], '## Sheet\n' + replacement.decode() + '\n\n')
        self.assertGreater(second['progress']['reused_bytes'], 0)
        self.assertEqual(second['progress']['total_bytes'], len(second['body'][0]['text'].encode()))
        fresh_parts = [item for item in second['issued']['row']['delivery']['bodies'] if item['reused_from'] is None]
        self.assertEqual([part['body']['section_id'] for part in fresh_parts], ['sheet'])
        r.require_route_reading(r.draft_record(second['issued']), root=self.root, ledgers=[self.ledger])
        third = self.start(scope='catalog', known_reading_keys=[second['reading']['key']])
        self.assertEqual(third['body'], [])
        self.assertEqual(third['progress']['reused_bytes'], third['progress']['required_bytes'])

    def test_reordered_duplicate_headings_keep_their_ids_and_original_delivery(self):
        raw = _replace_body(_replace_body(self.raw, b'## Common', b'## Repeated heading'), b'## Sheet', b'## Repeated heading')
        _write_document(self.root, self.document, raw)
        first = self.start(scope='sheet')
        sections = {section['id']: section for section in raw}
        order = ['contract', 'sheet', 'slot', 'common', 'catalog', 'imported', 'withdrawal']
        current = [sections[identifier] for identifier in order]
        _write_document(self.root, self.document, current)
        indexed = self.start(scope='sheet', navigation=True, known_reading_keys=[first['reading']['key']])
        visible = [part for source in indexed['index'] for part in source['sections']]
        self.assertEqual([part['section_id'] for part in visible], ['sheet', 'common'])
        self.assertEqual([part['selector'] for part in visible], [None, None])
        self.assertEqual(indexed['progress']['same_context_new_bytes'], 0)
        result, _, delivered = self.finish(indexed)
        self.assertEqual(delivered, 0)
        for body in result['issued']['row']['delivery']['bodies']:
            self.assertEqual(body['origin']['key_sha256'], first['issued']['row']['key_sha256'])
            self.assertEqual(body['body'], body['source_body'])
        fresh = self.start(scope='sheet')
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertEqual(''.join(row['text'] for row in fresh['body']), sections['sheet']['body'] + sections['common']['body'])

    def test_scope_expansion_across_source_edit_reads_only_new_required_section(self):
        first = self.start()
        _write_document(self.root, self.document, _section('earlier-note', b'# Earlier note\nA new opening.\n\n') + self.raw)
        expanded = self.start(scope='sheet', known_reading_keys=[first['reading']['key']])
        self.assertEqual([row['metadata']['section_id'] for row in expanded['body']], ['sheet'])
        self.assertTrue(expanded['body'][0]['text'].startswith('## Sheet\n'))
        self.assertNotIn('## Common', expanded['body'][0]['text'])
        r.require_route_reading(r.draft_record(expanded['issued']), root=self.root, ledgers=[self.ledger])

    def test_document_id_separates_evidence_and_heading_changes_keep_the_section_identity(self):
        first = self.start(scope='sheet')
        other = 'notes/other'
        _write_document(self.root, other, self.raw)
        for entry in self.manifest['operation_contexts'].values():
            entry['reads'] = [other]
        for profile in self.manifest['reading_scopes'].values():
            profile['documents'][other] = profile['documents'].pop(self.document)
        (self.root / 'config/execution-routes.json').write_bytes(c.encoded(self.manifest))
        changed = self.start(scope='sheet', known_reading_keys=[first['reading']['key']])
        self.assertEqual(changed['progress']['reused_bytes'], 0)
        self.assertTrue(all(item['metadata']['document_id'] == other for item in changed['body']))
        _write_document(self.root, other, _replace_body(self.raw, b'## Common', b'## Renamed common'))
        renamed = self.start(scope='sheet', known_reading_keys=[changed['reading']['key']])
        self.assertEqual([row['metadata']['section_id'] for row in renamed['body']], ['common'])
        self.assertTrue(renamed['body'][0]['text'].startswith('## Renamed common'))
        delivered = [item['body'] for item in renamed['issued']['row']['delivery']['bodies'] if item['reused_from'] is None]
        self.assertEqual([body['section_id'] for body in delivered], ['common'])
        self.assertGreater(renamed['progress']['reused_bytes'], 0)

    def test_section_provenance_and_current_content_cannot_be_substituted(self):
        first = self.start(scope='catalog')
        current = _section('earlier-note', b'# Earlier note\nA new opening.\n\n') + self.raw
        _write_document(self.root, self.document, current)
        indexed = self.start(scope='catalog', navigation=True, known_reading_keys=[first['reading']['key']])
        snapshot = c.load(self.ledger.parent / 'reading-snapshots' / indexed['snapshot'] / 'snapshot.json')
        damaged = copy.deepcopy(snapshot)
        damaged['reused_bodies'][0]['source_body']['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'complete source issuance'):
            r._check_reused_bodies(damaged, self.ledger)
        damaged = copy.deepcopy(snapshot)
        damaged['required_bodies'][0]['sha256'] = '0' * 64
        _, acquired = r.capture('adoption', operation='adopt', execution='dispatcher', scope='catalog',
                               source_kind='production-candidate', root=self.root)
        self.assertFalse(r._current_bodies(acquired, damaged['required_bodies']))
        _write_document(self.root, self.document, _replace_body(current, b'The common condition.', b'The changed condition.'))
        with self.assertRaises(r.ReadingSourcesChanged):
            self.finish(indexed)

    def test_scope_change_delivers_only_the_new_originals_to_a_context_with_a_completed_reading(self):
        first = self.start(scope='studio-slot')
        updated = self.start(scope='sheet', known_reading_keys=[first['reading']['key']])
        self.assertGreater(updated['progress']['reused_bytes'], 0)
        self.assertEqual([row['metadata']['section_id'] for row in updated['body']], ['sheet'])
        fresh = self.start(scope='sheet')
        self.assertEqual({row['metadata']['section_id'] for row in fresh['body']}, {'common', 'sheet'})

    def test_section_hash_edit_cannot_substitute_for_original_delivered_body_bytes(self):
        whole = r.issue('development', execution='dispatcher', root=self.root, ledger=self.ledger, stream=io.StringIO())
        current = _replace_body(self.raw, b'The common condition.', b'The changed common condition.')
        _write_document(self.root, self.document, current)
        changed_section = _document(self.root, self.document).section('common')
        row = copy.deepcopy(whole['row'])
        body = next(item['body'] for item in row['delivery']['bodies'] if item['body']['section_id'] == 'common')
        body['sha256'] = changed_section.sha256
        body['size'] = changed_section.size
        self.ledger.write_bytes(c.encoded(row))
        with self.assertRaisesRegex(ValueError, 'body|section|delivery'):
            self.start(scope='sheet', known_reading_keys=[whole['reading_key']])
        self.assertEqual(len(self.ledger.read_text(encoding='utf-8').splitlines()), 1)

    def test_cursor_reads_the_originals_and_persists_only_delivery_positions(self):
        first = self.start(scope='sheet', page_bytes=11)
        last = r.read_page(cursor=first['cursor'], root=self.root, ledger=self.ledger,
                           stream=io.StringIO(), page_bytes=10000)
        actual = ''.join(item['text'] for page in (first, last) for item in page['body'])
        original = _document(self.root, self.document)
        self.assertEqual(actual.encode(), original.section('common').raw + original.section('sheet').raw)
        self.assertEqual(last['issued']['row']['delivery']['snapshot'], first['snapshot'])
        folder = self.ledger.parent / 'reading-snapshots' / first['snapshot']
        for path in folder.rglob('*'):
            if path.is_file():
                self.assertEqual(path.suffix, '.json')
                self.assertNotIn(b'The common condition.', path.read_bytes())
        self.assertFalse((self.ledger.parent / 'reading-content').exists())

    def test_missing_original_stops_continuation_and_offers_restart(self):
        first = self.start(scope='sheet', page_bytes=11)
        (self.root / r.record_path(self.document)).unlink()
        stream = io.StringIO()
        with self.assertRaises(r.ReadingSourcesChanged):
            r.read_page(cursor=first['cursor'], root=self.root, ledger=self.ledger,
                        stream=stream, page_bytes=10000)
        response = json.loads(stream.getvalue())
        self.assertFalse(response['ok'])
        self.assertIsNone(response['reading'])
        self.assertIn('--restart', response['actions']['restart']['argv'])
        _write_document(self.root, self.document, self.raw)
        self.assertIsNotNone(self.start(scope='sheet')['issued'])

    def test_actual_curation_contracts_exclude_other_procedures_and_keep_recovery(self):
        expected = {
            'studio-slot': {'select-a-reviewed-result-and-finish', 'acceptance-completion-and-recovery',
                           'accept-an-existing-candidate-for-its-studio-slot', 'studio-slot-selection-authority'},
            'sheet': {'adopt-the-selected-image-as-a-reusable-reference', 'canonical-adoption-authority',
                      'reuse-stop-judgments-for-the-same-selected-image', 'resume-a-retained-canonical-adoption',
                      'recover-the-recorded-adoption-evidence', 'canonical-image-scope'},
            'catalog': {'register-the-selected-candidate-in-the-catalog', 'catalog-publication-and-reuse',
                        'catalog-registration-recovery'},
        }
        for scope, needed in expected.items():
            resolved = r.execution_routes.resolve('adoption', execution='dispatcher', scope=scope,
                                                 source_kind='production-candidate')
            anchors = {part['section_id'] for values in resolved['section_owners'].values() for part in values}
            self.assertTrue(needed <= anchors, (scope, needed - anchors))
            self.assertFalse({'service-authentication', 'display-publication-ownership',
                'story-timeline-projection', 'input-and-scope', 'register-an-imported-catalog-reference',
                'withdraw-current-canonical-reuse'} & anchors)
            if scope == 'studio-slot':
                self.assertNotIn('author-one-canonical-adoption-decision', anchors)
                self.assertNotIn('canonical-image-scope', anchors)
            if scope == 'sheet':
                self.assertNotIn('register-the-selected-candidate-in-the-catalog', anchors)
                self.assertNotIn('catalog-publication-and-reuse', anchors)
        imported = r.execution_routes.resolve('adoption', execution='external', scope='sheet', source_kind='imported-iteration')
        anchors = {part['section_id'] for values in imported['section_owners'].values() for part in values}
        self.assertIn('input-and-scope', anchors)
        self.assertIn('record-a-missing-generation-package', anchors)
        self.assertNotIn('author-one-canonical-adoption-decision', anchors)

    def test_actual_fresh_contract_pages_and_explicit_scope_transition(self):
        ledgers = {}
        readings = {}
        measured = {}
        for scope in ('studio-slot', 'sheet', 'catalog'):
            ledger = self.root / scope / 'reads.jsonl'; ledgers[scope] = ledger
            indexed = r.read_page(route='adoption', operation='adopt', execution='dispatcher', scope=scope,
                source_kind='production-candidate', root=r.ROOT, ledger=ledger, stream=io.StringIO(), navigation=True)
            result, pages, delivered = self.finish(indexed, root=r.ROOT, ledger=ledger, publish_record=True)
            measured[scope] = {'bytes': delivered, 'pages': len(pages)}
            self.assertLess(delivered, 112905 // 2)
            self.assertLessEqual(len(pages), 3)
            readings[scope] = result
            r.require_route_reading(c.load(Path(result['reading']['record_absolute'])), ledgers=[ledger],
                                  scope=scope, source_kind='production-candidate')
        slot = readings['studio-slot']
        self.assertEqual(set(slot['context_reuse']['operations']), {'adopt'})
        self.assertTrue(all(item['source_kind'] == 'production-candidate'
                            for item in slot['context_reuse']['curation_scopes']))
        self.assertFalse(any(item['operation'] == 'adopt' and item['scope'] == 'studio-slot'
                             for item in slot['context_reuse']['curation_scopes']))
        self.assertEqual(slot['context_reuse']['curation_scopes'], [])
        self.assertEqual(slot['context_reuse']['arguments'], ['--known-reading', slot['reading']['key']])
        indexed = r.read_page(route='adoption', operation='adopt', execution='dispatcher', scope='sheet',
            source_kind='production-candidate', root=r.ROOT, ledger=ledgers['studio-slot'], stream=io.StringIO(),
            known_reading_keys=[slot['reading']['key']], navigation=True)
        self.assertGreater(indexed['progress']['reused_bytes'], 0)
        self.assertGreater(indexed['remaining_bytes'], 0)
        result, pages, delivered = self.finish(indexed, root=r.ROOT, ledger=ledgers['studio-slot'])
        self.assertLess(delivered, measured['sheet']['bytes'])
        self.assertEqual(delivered + result['progress']['reused_bytes'], measured['sheet']['bytes'])

    def test_public_draft_read_action_and_fresh_restart_preserve_both_axes(self):
        import argparse
        import contextlib
        import studio_workspace
        studio_root = self.root / 'studio'
        studio_workspace.init(studio_root, 'scoped-reading', 'Synthetic scoped reading')
        action = r.curation_action(studio_root, execution='dispatcher', scope='sheet')
        self.assertNotIn('--known-reading', action['argv'])
        self.assertEqual(action['argv'][action['argv'].index('--source-kind') + 1], 'production-candidate')
        def command(words):
            parser = argparse.ArgumentParser(); r.add_read_arguments(parser)
            args = parser.parse_args(words)
            with contextlib.redirect_stdout(io.StringIO()), patch.object(r, '_configure_runtime', return_value=None):
                return r.read_command(args, parser)
        indexed = command(action['argv'][3:])
        self.assertEqual((indexed['metadata']['scope'], indexed['metadata']['source_kind']), ('sheet', 'production-candidate'))
        self.assertEqual(indexed['mode'], 'all')
        self.assertTrue(indexed['body'])
        self.assertIsNone(indexed['actions']['next'])
        first = indexed
        fresh = command(first['actions']['restart']['argv'][3:])
        self.assertEqual((fresh['metadata']['scope'], fresh['metadata']['source_kind']), ('sheet', 'production-candidate'))
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertEqual(fresh['progress']['remaining_bytes'], fresh['progress']['required_bytes'])
        self.assertIsNone(fresh['reading'])

    def test_interrupted_snapshot_reconstruction_keeps_scope_and_source_kind(self):
        import production_authoring_state
        import studio_workspace
        import work_ledger
        studio_root = self.root / 'studio'
        studio_workspace.init(studio_root, 'scoped-recovery', 'Synthetic scoped recovery')
        work_ledger.begin(studio_root, 'Choose the retained image.', ['Read and decide'])
        before = (studio_root / 'work/current.json').read_bytes()
        indexed = r.read_page(route='adoption', operation='adopt', execution='dispatcher', scope='sheet',
            source_kind='production-candidate', root=self.root, studio=studio_root, ledger=self.ledger,
            stream=io.StringIO(), navigation=True)
        snapshot = self.ledger.parent / 'reading-snapshots' / indexed['snapshot'] / 'snapshot.json'
        snapshot.unlink()
        state = production_authoring_state.inspect(studio_root)
        row = next(item for item in state['readings'] if item['current'])
        action = row['next_actions'][0]['argv']
        self.assertEqual(action[action.index('--scope') + 1], 'sheet')
        self.assertEqual(action[action.index('--source-kind') + 1], 'production-candidate')
        self.assertNotIn('--known-reading', action)
        self.assertEqual((studio_root / 'work/current.json').read_bytes(), before)


class DraftRuntimeReadingTests(unittest.TestCase):
    def test_explicit_runtime_drives_inspection_stage_read_and_prepare_with_registered_default_retained(self):
        import production_case_fixtures as cases
        import production_fixtures as fixtures
        import production_input_adapters as adapters
        import production_authoring_state
        import production_inputs
        from catalog_retrieval import runtime
        from pack_runtime_cli import PackRuntimeContext

        temporary = tempfile.TemporaryDirectory(prefix='cpb-reading-runtime-')
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.enterContext(fixtures.scratch_home(base / 'home'))
        self.addCleanup(runtime.configure_pack_runtime, None)

        def local_preferences(pack):
            declaration = c.load(pack / 'pack.json')
            declaration['content']['resource_bindings']['model-selection-preferences'] = 'resources/preferences.json'
            cases.write(pack / 'pack.json', declaration)
            cases.write(pack / 'resources/preferences.json', {
                'artifact_type': 'model-selection-preferences', 'entries': []})

        case = cases.create(base / 'studio', base / 'registered', configure_pack=local_preferences)
        root = case['root']
        registered = adapters.runtime_arguments(case['settings'])
        draft = fixtures.authoring_inputs(root, 'task.json', 'work/input', runtime_arguments=registered)
        production_inputs.build_inputs(root, None, draft['choices_file'], 'work/built', runtime_arguments=registered)
        published = {path.relative_to(root).as_posix(): path.read_bytes()
                     for path in (root / 'work/built').rglob('*') if path.is_file()}
        _, selected, _ = cases.synthetic_catalog(base / 'selected', configure_pack=local_preferences)
        editions = []
        for settings, arguments in (
                (case['settings'], []),
                (selected, PackRuntimeContext(selected, ()).command_arguments())):
            with self.subTest(explicit=bool(arguments)):
                for phase in ('inspect-inputs', 'stage-inputs'):
                    inspected = subprocess.run([sys.executable, str(r.ROOT / 'scripts/production_workflow.py'), phase,
                        '--root', str(root), '--choices', draft['choices_file'], '--fresh-context', '--view', 'full',
                        *(['--stage', 'prepare'] if phase == 'stage-inputs' else []), *arguments],
                        capture_output=True, text=True, encoding='utf-8')
                    self.assertEqual(inspected.returncode, 0, inspected.stdout[-2000:] + inspected.stderr)
                    report = json.loads(inspected.stdout)
                    currents = [row.get('working_copy', row) for row in report['inputs']
                                if row.get('choices') == draft['choices_file']]
                    self.assertTrue(currents)
                    for current in currents:
                        self.assertEqual(adapters.runtime_settings(current['runtime_arguments']), settings)
                        self.assertEqual(adapters.runtime_settings(current['assembly_basis']['runtime_arguments']), settings)
                    for action in [report['fresh_context_action'], current['fresh_context_action']]:
                        for name, value in PackRuntimeContext(settings, ()).options().items():
                            self.assertEqual(action['args'][name], value)
                # Follow the emitted action without repairing its runtime. Only
                # select a structured display large enough for this local test.
                command = list(report['fresh_context_action']['argv'])
                command[command.index('--view') + 1] = 'json'
                command[command.index('--page-bytes') + 1] = '1000000'
                read = subprocess.run(command, capture_output=True, text=True, encoding='utf-8')
                self.assertEqual(read.returncode, 0, read.stdout[-2000:] + read.stderr)
                result = json.loads(read.stdout)
                self.assertIsNotNone(result['reading'])
                snapshot_id = result['cursor'].split(':')[0]
                snapshot = c.load(root / 'work/reading-snapshots' / snapshot_id / 'snapshot.json')
                self.assertEqual(snapshot['runtime'], {
                    'state_file': str(settings.state_file), 'cache_dir': str(settings.cache_dir),
                    'managed_root': str(settings.managed_root),
                    'discovery_roots': [str(path) for path in settings.roots]})
                runtime.configure_pack_runtime(settings)
                model = next(entry.record for entry in runtime.load_entries() if entry.record['id'] == cases.MODEL_ID)
                expected, _ = r._model_material(model, 'synthetic')
                self.assertEqual(snapshot['manifest']['model'], expected)
                record = c.load(root / result['reading']['record'])
                r.require_model_edition(record, model, 'synthetic')
                editions.append(expected)
                original_snapshot = (root / 'work/reading-snapshots' / snapshot_id / 'snapshot.json').read_bytes()
                restart = [*result['actions']['restart']['argv'], '--all']
                restarted = subprocess.run(restart, capture_output=True, text=True, encoding='utf-8')
                self.assertEqual(restarted.returncode, 0, restarted.stdout[-2000:] + restarted.stderr)
                restarted_result = json.loads(restarted.stdout)
                self.assertIsNotNone(restarted_result['reading'])
                restarted_snapshot = c.load(root / 'work/reading-snapshots' /
                                            restarted_result['snapshot'] / 'snapshot.json')
                self.assertEqual(restarted_snapshot['runtime'], snapshot['runtime'])
                self.assertEqual(restarted_snapshot['manifest']['model'], expected)
                restarted_record = c.load(root / restarted_result['reading']['record'])
                r.require_model_edition(restarted_record, model, 'synthetic')
                self.assertEqual((root / 'work/reading-snapshots' / snapshot_id / 'snapshot.json').read_bytes(),
                                 original_snapshot)
        self.assertEqual(editions[0]['record_sha256'], editions[1]['record_sha256'])
        self.assertNotEqual(editions[0]['guidance_sha256'], editions[1]['guidance_sha256'])
        self.assertEqual({name: (root / name).read_bytes() for name in published}, published)
        self.assertEqual(production_authoring_state.registered_runtime_arguments(root, draft['choices_file']), registered)
        prepared = subprocess.run([sys.executable, str(r.ROOT / 'scripts/production_workflow.py'), 'prepare',
            '--root', str(root), '--choices', draft['choices_file'],
            *PackRuntimeContext(selected, ()).command_arguments()],
            capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(prepared.returncode, 0, prepared.stdout[-2000:] + prepared.stderr)
        self.assertTrue(json.loads(prepared.stdout)['ok'])


class RetainedAmendmentReadingTests(unittest.TestCase):
    """Follow a scoped same-context read into an actual prepared request."""

    def test_changed_unused_guide_does_not_return_after_scoped_control_reading(self):
        import pack_manager
        import production_case_fixtures as cases
        import production_fixtures as fixtures
        import production_inputs
        import production_operations as workflow
        from catalog_retrieval import runtime
        temporary = tempfile.TemporaryDirectory(prefix='cpb-reading-amend-')
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.enterContext(fixtures.scratch_home(base / 'home'))
        self.enterContext(patch.dict(os.environ, {'CPB_READS_LEDGER': str(base / 'reads.jsonl')}))
        self.addCleanup(runtime.configure_pack_runtime, None)

        def local_guide(pack):
            declaration = c.load(pack / 'pack.json')
            declaration['content']['resource_bindings']['prompt-writing-guide'] = 'resources/guide.json'
            declaration['capabilities'].append('prompt-writing-guide')
            cases.write(pack / 'pack.json', declaration)
            raw = (r.ROOT / 'packs/commons/resources/prompt-writing-guide/guide.json').read_bytes()
            (pack / 'resources/guide.json').write_bytes(raw)

        case = cases.create(base / 'studio', base / 'runtime', configure_pack=local_guide)
        root, task = case['root'], case['task']
        # This controls fixture has no new plot or retrieval decision. Its
        # unchanged subject and rendering remain in the authored specification.
        for field in ('plot', 'retrieval_record', 'creative_intent'):
            task['generation'].pop(field)
        task['direction']['decisions'] = []
        fixtures.bind_work_basis(root, task, focus='character')
        cases.write(root / 'task.json', task)
        parent = workflow.prepare(root, 'task.json')
        parent_reading = workflow.read_run(root, parent['run']).prepared['route_reading']
        self.assertEqual(parent_reading['resources']['prompt-writing-guide']['source_pack'], cases.PACK_ID)
        original_key = parent_reading['reading_key']

        guide = c.load(case['pack'] / 'resources/guide.json')
        guide['description'] += ' Additional synthetic writing-maintenance context.'
        cases.write(case['pack'] / 'resources/guide.json', guide)
        pack_manager.write_lock(case['pack'])
        runtime.configure_pack_runtime(case['settings'])
        draft = fixtures.authoring_inputs(root, None, 'work/control-amend', from_run=parent['run'],
            operation='amend', stage='prepare', change_scope={
                'retain': ['identity', 'rendition', 'target'], 'change': ['controls.parameters']})
        choices = c.load(root / draft['choices_file'])
        choices['reading']['reading_key'] = original_key
        with cases.edit_document(root, choices, 'parameters') as parameters:
            parameters['steps'] = 22
        cases.write(root / draft['choices_file'], choices)
        view = production_inputs.authoring_view(root, draft['choices_file'])
        self.assertEqual(view['authoring_scope']['profiles'], ['amend-controls'])
        gap = next(row for row in view['unresolved'] if row['code'] == 'TARGET_GUIDANCE_REQUIRED')
        self.assertIn('--choices', gap['next_action']['argv'])
        scope, selected = view['authoring_scope'], view['choices']['target']
        current = r.read_page(route=view['task']['route'], features=view['task']['features'], operation='prepare',
            execution='dispatcher', studio=root, stream=io.StringIO(), page_bytes=1000000,
            authoring_scope=scope, choices_path=draft['choices_file'], model=selected['model'],
            service=selected.get('service'), known_reading_keys=[original_key])
        self.assertTrue(all(item['metadata']['kind'] == 'document-section' for item in current['body']))
        self.assertLess(current['progress']['same_context_new_bytes'], current['progress']['fresh_context_bytes'])
        self.assertEqual(current['issued']['row']['resources'], {})
        choices['reading']['reading_key'] = current['reading']['key']
        cases.write(root / draft['choices_file'], choices)

        prepared = workflow.prepare(root, choices=draft['choices_file'])
        held = workflow.read_run(root, prepared['run'])
        self.assertEqual(prepared['request_preview']['steps'], 22)
        self.assertEqual(held.prepared['route_reading']['authoring_scope']['profiles'], ['amend-controls'])
        self.assertEqual(held.prepared['route_reading']['resources'], {})
        self.assertEqual(held.artifacts['package.json']['route_reading'], held.prepared['route_reading'])
        self.assertEqual(held.artifacts['request-contract.json']['request']['prompt'], cases.PROMPT)
        self.assertEqual(workflow.read_run(root, parent['run']).artifacts['request-contract.json']['request']['steps'], 20)

        known = r.read_page(route=view['task']['route'], features=view['task']['features'], operation='prepare',
            execution='dispatcher', studio=root, stream=io.StringIO(), page_bytes=1000000,
            authoring_scope=scope, model=selected['model'], service=selected.get('service'),
            known_reading_keys=[current['reading']['key']])
        self.assertEqual(known['body'], [])
        self.assertEqual(known['progress']['same_context_new_bytes'], 0)

        fresh = r.read_page(route=view['task']['route'], features=view['task']['features'], operation='prepare',
            execution='dispatcher', studio=root, stream=io.StringIO(), page_bytes=1000000,
            authoring_scope=scope, model=selected['model'], service=selected.get('service'))
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertEqual(fresh['progress']['delivered_bytes'], fresh['progress']['fresh_context_bytes'])
        with cases.edit_document(root, choices, 'parameters') as parameters:
            parameters['steps'] = -1
        rejected = production_inputs.compile_choices(root, draft['choices_file'])
        self.assertFalse(rejected.report['publishable'])
        self.assertTrue(rejected.report['diagnostics'])


class ContextReadingTests(unittest.TestCase):
    """Explicit model-context reuse and bounded delivery keep complete evidence."""

    setUp = ReadingTests.setUp

    def choice_owner(self):
        import production_inputs
        self.manifest['reading_scopes']['authoring'] = {'documents': {}}
        (self.root / r.execution_routes.MANIFEST).write_bytes(c.encoded(self.manifest))
        task = {'route': 'generation', 'execution': 'authored', 'features': []}
        choices = production_inputs.draft_choices(task)
        choices['authoring_stage'] = 'definition'
        directory = self.root / 'draft'
        directory.mkdir()
        c.atomic(directory / 'choices.json', c.encoded(choices))
        c.atomic(directory / 'context.json', c.encoded({'task_content': task}))
        return choices

    def command(self, words, *, stream=None):
        import argparse
        import contextlib
        parser = argparse.ArgumentParser()
        r.add_read_arguments(parser)
        with patch.object(r, 'ROOT', self.root), patch.object(r, '_configure_runtime', return_value=None), \
             contextlib.redirect_stdout(stream if stream is not None else io.StringIO()):
            return r.read_command(parser.parse_args(words), parser)

    def test_compact_cli_pages_preserve_complete_sources_index_replay_and_source_capacity(self):
        work = _document_bytes(self.root, 'notes/work')
        _write_document(self.root, 'notes/work', _section('work', work * 80))
        expected = _document_bytes(self.root, 'notes/always') + _document_bytes(self.root, 'notes/work')

        def command(words):
            stream = io.StringIO()
            result = self.command(words, stream=stream)
            return result, json.loads(stream.getvalue())

        result, response = command(['generation', '--execution', 'dispatcher', '--root', str(self.root),
            '--all', '--fresh-context', '--page-bytes', '6000', '--host-page-bytes', '2048'])
        first = b''.join(item['text'].encode('utf-8') for item in response['body'])
        self.assertEqual(len(first), 2048)
        self.assertEqual(response['page_sizing']['source_bytes'], 2048)
        self.assertIsNone(response['reading'])
        self.assertNotIn('all', response['actions'])
        self.assertEqual(response['selection_summary']['action_ref'], '#/actions/index')
        self.assertNotIn('by_selection', response['selection_summary'])

        indexed, index_response = command(response['actions']['index']['argv'][3:])
        self.assertEqual(index_response['body'], [])
        self.assertIsNone(index_response['reading'])
        self.assertEqual(index_response['selection_summary'], result['selection_summary'])
        self.assertTrue(index_response['selection_summary']['by_selection'])
        self.assertTrue(index_response['selection_reasons'])
        self.assertIn('all', index_response['actions'])
        self.assertFalse(self.ledger.exists())

        replay = list(response['actions']['replay']['argv'][3:])
        replay[replay.index('--page-bytes') + 1] = '512'
        _, replay_response = command(replay)
        self.assertEqual(b''.join(item['text'].encode('utf-8') for item in replay_response['body']), first[:512])
        self.assertGreater(replay_response['progress']['replay_remaining_bytes'], 0)
        self.assertIsNotNone(replay_response['actions']['continue'])
        self.assertIsNone(replay_response['reading'])

        delivered = bytearray(first)
        while response['reading'] is None:
            result, response = command(response['actions']['continue']['argv'][3:])
            body = b''.join(item['text'].encode('utf-8') for item in response['body'])
            self.assertLessEqual(len(body), 2048)
            delivered.extend(body)
        self.assertEqual(delivered, expected)
        self.assertEqual(response['progress']['remaining_bytes'], 0)
        self.assertEqual(response['reading']['key'], result['issued']['reading_key'])
        r.require_route_reading(r.draft_record(result['issued']), root=self.root, ledgers=[self.ledger],
                               operation='prepare', execution='dispatcher')

    def test_three_choices_reuse_one_completed_context_with_independent_bindings(self):
        original = self.choice_owner()
        names = ['draft', 'second', 'third']
        for name in names[1:]:
            (self.root / name).mkdir()
            c.atomic(self.root / name / 'choices.json', c.encoded(original))
            c.atomic(self.root / name / 'context.json', (self.root / 'draft/context.json').read_bytes())
        work = _document_bytes(self.root, 'notes/work')
        _write_document(self.root, 'notes/work', _section('work', work * 50))
        base = ['--root', str(self.root), '--bind-choices', '--all', '--page-bytes', '4096']
        first = self.command([*base, '--choices', 'draft/choices.json', '--fresh-context'])
        while first['reading'] is None:
            first = self.command(first['actions']['continue']['argv'][3:])
        context = first['reading_context']
        bound = {'draft': first['reading']['key']}
        for name in names[1:]:
            stream = io.StringIO()
            result = self.command([*base, '--choices', name + '/choices.json', '--reading-context', context],
                                  stream=stream)
            response = json.loads(stream.getvalue())
            self.assertEqual(response['body'], [])
            self.assertEqual(response['progress']['reused_bytes'], first['progress']['required_bytes'])
            self.assertEqual(response['progress']['same_context_new_bytes'], 0)
            self.assertTrue(response['choices_binding']['bound'])
            self.assertEqual(response['choices_binding']['choices'], name + '/choices.json')
            self.assertIsNone(response['actions']['replay'])
            self.assertEqual(response['context_reuse']['arguments'], ['--reading-context', context])
            bound[name] = result['reading']['key']
            for saved_name, key in bound.items():
                expected = copy.deepcopy(original)
                expected['reading']['reading_key'] = key
                self.assertEqual(c.load(self.root / saved_name / 'choices.json'), expected)
        self.assertEqual(len(set(bound.values())), 3)
        fresh = self.command([*base, '--choices', 'third/choices.json', '--fresh-context'])
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertTrue(fresh['body'])
        self.assertIsNone(fresh['reading'])

    def read(self, *, context=None, page_bytes=16384, host_page_bytes=None, operation='prepare', features=None):
        pages = []
        result = r.read_page(route='generation', operation=operation, execution='dispatcher',
            scope='sheet' if operation == 'adopt' else None,
            source_kind='production-candidate' if operation == 'adopt' else None,
            features=features, root=self.root, ledger=self.ledger, stream=io.StringIO(),
            reading_context=context, page_bytes=page_bytes, host_page_bytes=host_page_bytes)
        pages.append(result)
        while result['reading'] is None:
            result = r.read_page(cursor=result['cursor'], root=self.root, ledger=self.ledger,
                stream=io.StringIO(), reading_context=context, page_bytes=page_bytes,
                host_page_bytes=host_page_bytes)
            pages.append(result)
        return result, pages

    def test_one_context_selects_complete_sections_across_actual_operations(self):
        context = 'a' * 32
        byte_counts = []
        for operation in ('author', 'prepare', 'execute', 'review', 'adopt'):
            result, pages = self.read(context=context, operation=operation,
                                      features=['extra'] if operation == 'adopt' else None)
            self.assertEqual(result['selection_summary']['operation'], operation)
            self.assertEqual(result['issued']['row']['operation'], operation)
            self.assertEqual(result['context_reuse']['arguments'], ['--reading-context', context])
            byte_counts.append(sum(len(item['text'].encode()) for page in pages for item in page['body']))
            r.require_route_reading(r.draft_record(result['issued']), root=self.root, ledgers=[self.ledger],
                operation=operation, execution='dispatcher',
                scope='sheet' if operation == 'adopt' else None,
                source_kind='production-candidate' if operation == 'adopt' else None)
        self.assertGreater(byte_counts[0], 0)
        self.assertEqual(byte_counts[1:4], [0, 0, 0])
        self.assertEqual(byte_counts[-1], len(_document_bytes(self.root, 'notes/extra')))
        self.assertEqual(result['reuse_selection']['automatic_readings'], 4)

    def test_conflicting_start_flags_return_nonmutating_exact_cursor_recovery(self):
        import contextlib
        partial = self.command(['generation', '--root', str(self.root), '--execution', 'dispatcher',
                                '--all', '--fresh-context', '--page-bytes', '40'])
        argv = partial['actions']['continue']['argv'][3:]
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        bad = [*argv, '--execution', 'external', '--feature', 'extra', '--model', 'unknown-target']
        with self.assertRaises(r.ReadingInvocationConflict) as caught:
            self.command(bad)
        failure = caught.exception.as_dict()
        self.assertEqual(failure['code'], 'READING_INVOCATION_CONFLICT')
        resume = failure['actions']['resume']['argv']
        self.assertEqual(resume[resume.index('--continue') + 1], partial['cursor'])
        self.assertEqual(resume[resume.index('--reading-context') + 1], partial['reading_context'])
        self.assertFalse({'--execution', '--feature', '--model'} & set(resume))
        self.assertEqual(before, {str(p.relative_to(self.root)): p.read_bytes()
                                  for p in self.root.rglob('*') if p.is_file()})
        output = io.StringIO()
        with patch.object(r, 'ROOT', self.root), patch.object(sys, 'argv', ['execution_routes.py', 'read', *bad]), \
             contextlib.redirect_stdout(output):
            status = r.execution_routes.main()
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(output.getvalue())['actions'], failure['actions'])
        continued = self.command(resume[3:])
        self.assertEqual(continued['snapshot'], partial['snapshot'])
        self.assertEqual(continued['progress']['delivered_bytes'], 80)
        self.assertEqual(continued['reading_context'], partial['reading_context'])

    def test_conflict_never_restores_an_unselected_or_fresh_context(self):
        partial = self.command(['generation', '--root', str(self.root), '--execution', 'dispatcher',
                                '--all', '--fresh-context', '--page-bytes', '40'])
        words = partial['actions']['continue']['argv'][3:]
        at = words.index('--reading-context')
        without_context = words[:at] + words[at + 2:]
        for extra in (['--execution', 'dispatcher'], ['--fresh-context']):
            with self.subTest(extra=extra), self.assertRaises(r.ReadingInvocationConflict) as caught:
                self.command([*without_context, *extra])
            failure = caught.exception.as_dict()
            self.assertNotIn('resume', failure['actions'])
            restarted = self.command(failure['actions']['restart']['argv'][3:])
            self.assertNotEqual(restarted['reading_context'], partial['reading_context'])
            self.assertEqual(restarted['progress']['reused_bytes'], 0)
            self.assertEqual(restarted['progress']['delivered_bytes'], 40)
            self.assertIsNone(restarted['reading'])

    def test_conflict_with_damaged_snapshot_does_not_offer_a_guessed_action(self):
        partial = self.command(['generation', '--root', str(self.root), '--execution', 'dispatcher',
                                '--all', '--fresh-context', '--page-bytes', '40'])
        folder = r._snapshot_dir(self.ledger, partial['snapshot'])
        original = c.load(folder / 'snapshot.json')
        original['root'] = '/unrelated-synthetic-source'
        (folder / 'snapshot.json').write_bytes(c.encoded(original))
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with self.assertRaises(r.ReadingInvocationConflict) as caught:
            self.command([*partial['actions']['continue']['argv'][3:], '--feature', 'extra'])
        failure = caught.exception.as_dict()
        self.assertEqual(failure['actions'], {})
        self.assertIn('snapshot address mismatch', failure['recovery_unavailable'])
        self.assertEqual(before, {str(p.relative_to(self.root)): p.read_bytes()
                                  for p in self.root.rglob('*') if p.is_file()})

    def test_conflict_without_a_snapshot_context_requires_a_fresh_read(self):
        partial = self.command(['generation', '--root', str(self.root), '--execution', 'dispatcher',
                                '--all', '--page-bytes', '40'])
        self.assertIsNone(partial.get('reading_context'))
        with self.assertRaises(r.ReadingInvocationConflict) as caught:
            self.command([*partial['actions']['continue']['argv'][3:], '--execution', 'external'])
        actions = caught.exception.as_dict()['actions']
        self.assertEqual(set(actions), {'restart'})
        restarted = self.command(actions['restart']['argv'][3:])
        self.assertIsNotNone(restarted['reading_context'])
        self.assertEqual(restarted['progress']['delivered_bytes'], 40)
        self.assertEqual(restarted['progress']['reused_bytes'], 0)

    def test_conflicting_restart_keeps_complete_delivery_and_starts_fresh(self):
        partial = self.command(['generation', '--root', str(self.root), '--execution', 'dispatcher',
                                '--all', '--fresh-context', '--page-bytes', '40'])
        with self.assertRaises(r.ReadingInvocationConflict) as caught:
            self.command(['--root', str(self.root), '--restart', partial['cursor'], '--all',
                          '--reading-context', partial['reading_context'], '--execution', 'external',
                          '--page-bytes', '40'])
        actions = caught.exception.as_dict()['actions']
        self.assertEqual(set(actions), {'restart'})
        self.assertIn('--all', actions['restart']['argv'])
        restarted = self.command(actions['restart']['argv'][3:])
        self.assertEqual(restarted['mode'], 'all')
        self.assertEqual(restarted['progress']['delivered_bytes'], 40)
        self.assertNotEqual(restarted['reading_context'], partial['reading_context'])

    def test_fresh_or_unspecified_context_does_not_reuse_persisted_history(self):
        original, _ = self.read(context='a' * 32)
        for context in (None, 'b' * 32):
            result, _ = self.read(context=context)
            self.assertEqual(result['progress']['reused_bytes'], 0)
            self.assertEqual(result['progress']['delivered_bytes'], original['progress']['required_bytes'])
        parser = __import__('argparse').ArgumentParser()
        r.add_context_arguments(parser)
        first = r.resolve_context_options(parser.parse_args(['--fresh-context']))
        second = r.resolve_context_options(parser.parse_args(['--fresh-context']))
        self.assertNotEqual(first['reading_context'], second['reading_context'])
        self.assertEqual(r.resolve_context_options(parser.parse_args([]))['reading_context'], None)

    def test_partial_delivery_and_failed_output_never_enter_the_automatic_registry(self):
        context = 'c' * 32
        partial = r.read_page(route='generation', operation='prepare', execution='dispatcher',
            root=self.root, ledger=self.ledger, stream=io.StringIO(), reading_context=context, page_bytes=40)
        self.assertIsNone(partial['reading'])
        self.assertEqual(r._context_keys(self.ledger, context, self.root), [])
        result, _ = self.read(context=context)
        self.assertEqual(result['progress']['reused_bytes'], 0)
        class FailedOutput(io.StringIO):
            def flush(self):
                raise OSError('synthetic interrupted output')
        with self.assertRaises(OSError):
            r.read_page(route='generation', operation='prepare', execution='dispatcher',
                root=self.root, ledger=self.ledger, stream=FailedOutput(), reading_context='d' * 32)
        self.assertEqual(r._context_keys(self.ledger, 'd' * 32, self.root), [])

    def test_changed_document_is_delivered_without_repeating_unchanged_documents(self):
        context = 'e' * 32
        first, _ = self.read(context=context)
        changed = _document_bytes(self.root, 'notes/work') + b'A newly required source sentence.\n'
        _write_document(self.root, 'notes/work', _section('work', changed))
        result, pages = self.read(context=context)
        delivered = [item for page in pages for item in page['body']]
        self.assertEqual([item['metadata']['document_id'] for item in delivered], ['notes/work'])
        self.assertEqual(delivered[0]['text'].encode(), changed)
        self.assertEqual(result['progress']['reused_bytes'], len(_document_bytes(self.root, 'notes/always')))
        self.assertNotEqual(first['issued']['row']['documents'], result['issued']['row']['documents'])

    def test_continuation_and_plan_navigation_keep_an_explicit_context_boundary(self):
        context = 'f' * 32
        partial = r.read_page(route='generation', operation='prepare', execution='dispatcher',
            root=self.root, ledger=self.ledger, stream=io.StringIO(), reading_context=context, page_bytes=40)
        with self.assertRaisesRegex(ValueError, 'another reading context'):
            r.read_page(cursor=partial['cursor'], root=self.root, ledger=self.ledger, stream=io.StringIO())
        action = partial['actions']['continue']
        report = {'next_action': {'argv': [sys.executable, str(r.ROOT / 'scripts/production_workflow.py'),
            'advance', '--root', str(self.root)], 'command': 'advance'},
            'iteration_action': {'argv': [sys.executable, str(r.ROOT / 'scripts/production_workflow.py'),
                'iterate', '--root', str(self.root), '--from', 'saved-run'], 'command': 'iterate'},
            'items': [{'current': {'reading_action': action,
                                  'fresh_context_action': partial['actions']['restart']}}]}
        retained = copy.deepcopy(report)
        same = r.decorate_context(report, reading_context=context)
        self.assertEqual(same['iteration_action']['argv'][-2:], ['--reading-context', context])
        self.assertIn('--continue', same['items'][0]['current']['reading_action']['argv'])
        self.assertIn('--fresh-context', same['items'][0]['current']['fresh_context_action']['argv'])
        new = r.decorate_context(report, reading_context='0' * 32, fresh_context=True)
        argv = new['items'][0]['current']['reading_action']['argv']
        self.assertIn('--restart', argv)
        self.assertNotIn('--continue', argv)
        self.assertEqual(argv[argv.index('--reading-context') + 1], '0' * 32)
        fresh_argv = new['items'][0]['current']['fresh_context_action']['argv']
        self.assertNotIn('--fresh-context', fresh_argv)
        self.assertEqual(fresh_argv[fresh_argv.index('--reading-context') + 1], '0' * 32)
        self.assertEqual(report, retained)
        self.assertEqual(new['next_action']['argv'][-2:], ['--reading-context', '0' * 32])
        self.assertEqual(new['iteration_action']['argv'][-2:], ['--reading-context', '0' * 32])
        unspecified = r.decorate_context(report)
        argv = unspecified['items'][0]['current']['reading_action']['argv']
        self.assertIn('--restart', argv)
        self.assertIn('--all', argv)
        self.assertNotIn('--continue', argv)
        self.assertNotIn('--reading-context', argv)
        legacy = r.read_page(route='generation', operation='prepare', execution='dispatcher',
            root=self.root, ledger=self.ledger, stream=io.StringIO(), page_bytes=40)
        fresh_legacy = r.decorate_context({'reading_action': legacy['actions']['continue']})
        self.assertIn('--restart', fresh_legacy['reading_action']['argv'])

    def test_auto_pages_respect_declared_host_capacity_and_preserve_complete_bytes(self):
        original = _document_bytes(self.root, 'notes/work')
        _write_document(self.root, 'notes/work', _section('work', original * 1000))
        fixed, fixed_pages = self.read()
        automatic, auto_pages = self.read(page_bytes='auto', host_page_bytes=65536)
        self.assertGreater(len(fixed_pages), len(auto_pages))
        self.assertEqual(fixed['progress']['required_bytes'], automatic['progress']['required_bytes'])
        self.assertEqual(''.join(item['text'] for page in fixed_pages for item in page['body']),
                         ''.join(item['text'] for page in auto_pages for item in page['body']))
        self.assertTrue(all(sum(len(item['text'].encode()) for item in page['body']) <= 65536 for page in auto_pages))
        self.assertEqual(r.page_budget('auto', 10 ** 9)[0], r.MAX_AUTO_PAGE_BYTES)
        self.assertEqual(r.page_budget('auto')[0], r.DEFAULT_PAGE_BYTES)
        self.assertEqual(r.page_budget(100000, 2048)[0], 2048)

    def test_reading_measurements_count_delta_pages_and_reuse_once(self):
        from types import SimpleNamespace
        events = []
        current = SimpleNamespace(event=lambda name, **facts: events.append((name, facts)),
                                  artifact=lambda *args, **kwargs: None)
        context = '1' * 32
        with patch.object(r._operation_context, 'current', return_value=current):
            first, pages = self.read(context=context, page_bytes=40)
            second, more = self.read(context=context, page_bytes=40)
        self.assertEqual(sum(value['delivered_bytes'] for _, value in events), first['progress']['required_bytes'])
        self.assertEqual(sum(value['reused_bytes'] for _, value in events), second['progress']['required_bytes'])
        self.assertEqual(sum(value['delivered_pages'] for _, value in events), len(pages))
        self.assertEqual(len(more), 1)

    def test_public_complete_read_binds_only_its_exact_choices_and_retains_authored_content(self):
        original = self.choice_owner()
        other = self.root / 'other-choices.json'
        c.atomic(other, c.encoded(original))
        command = ['--root', str(self.root), '--choices', 'draft/choices.json', '--bind-choices', '--all']
        result = self.command([*command, '--fresh-context', '--page-bytes', '40'])
        self.assertIsNone(c.load(self.root / 'draft/choices.json')['reading']['reading_key'])
        while result['reading'] is None:
            result = self.command(result['actions']['continue']['argv'][3:])
        self.assertTrue(result['choices_binding']['bound'])
        expected = copy.deepcopy(original)
        expected['reading']['reading_key'] = result['reading']['key']
        self.assertEqual(c.load(self.root / 'draft/choices.json'), expected)
        self.assertEqual(c.load(other), original)
        repeated = self.command([*command, '--reading-context', result['reading_context']])
        self.assertEqual(repeated['body'], [])
        self.assertTrue(repeated['choices_binding']['bound'])
        self.assertEqual(c.load(self.root / 'draft/choices.json')['reading']['reading_key'], repeated['reading']['key'])
        restarted = self.command(repeated['actions']['restart']['argv'][3:] + ['--all'])
        self.assertNotEqual(restarted['reading_context'], repeated['reading_context'])
        self.assertEqual(restarted['progress']['reused_bytes'], 0)
        self.assertTrue(restarted['choices_binding']['bound'])

    def test_separate_ledger_binding_retains_canonical_broad_history_and_exact_issuance(self):
        self.choice_owner()
        catalog, _ = ReadingTests.family_catalog(self)
        scope = ReadingTests.amendment_scope(self, ['amend-depiction', 'amend-rendition'],
            ['depiction', 'rendition'], stage='depiction')
        with catalog:
            with patch.object(r, '_knowledge_requirements', return_value={'writing': True, 'model': True}):
                earlier = r.issue('generation', ['prompt-dialect'], root=self.root, ledger=self.ledger,
                    execution='authored', authoring_scope=scope, dialect='family-a', stream=io.StringIO())
            original = self.ledger.read_bytes()
            separate = self.root / 'separate/reads.jsonl'
            result = self.command(['--root', str(self.root), '--choices', 'draft/choices.json',
                '--bind-choices', '--all', '--fresh-context', '--reading-ledger', str(separate),
                '--page-bytes', '100000'])
            self.assertTrue(result['choices_binding']['bound'])
            self.assertEqual(result['progress']['reused_bytes'], 0)
            self.assertEqual(result['progress']['delivered_bytes'], result['progress']['required_bytes'])
            self.assertTrue(self.ledger.read_bytes().startswith(original))
            self.assertEqual(r.ledger_rows(self.ledger), [earlier['row'], result['issued']['row']])
            self.assertEqual(r.ledger_rows(separate), [result['issued']['row']])
            choices = c.load(self.root / 'draft/choices.json')
            self.assertEqual(choices['reading']['reading_key'], result['reading']['key'])
            with patch.dict(os.environ, {'CPB_HOME': str(self.root / 'fresh-home')}):
                os.environ.pop('CPB_READS_LEDGER', None)
                resolved = r.resolve_issuance(choices['reading']['reading_key'], studio=self.root)
                self.assertEqual(resolved, result['issued'])
                r.require_route_reading(r.draft_record(resolved), root=self.root, studio=self.root)

    def test_concurrent_choices_edit_retains_reading_without_overwriting_the_changed_owner(self):
        original = self.choice_owner()
        result = self.command(['--root', str(self.root), '--choices', 'draft/choices.json', '--bind-choices',
                               '--all', '--fresh-context', '--page-bytes', '40'])
        changed = copy.deepcopy(original)
        changed['authoring']['task']['features'] = ['extra']
        c.atomic(self.root / 'draft/choices.json', c.encoded(changed), replace=True)
        while result['reading'] is None:
            result = self.command(result['actions']['continue']['argv'][3:])
        self.assertFalse(result['choices_binding']['bound'])
        self.assertEqual(result['choices_binding']['reason'], 'choices-changed')
        repair = result['choices_binding']['next_action']['argv']
        self.assertEqual(repair[2], 'inspect-inputs')
        self.assertEqual(repair[repair.index('--reading-context') + 1], result['reading_context'])
        self.assertEqual(c.load(self.root / 'draft/choices.json'), changed)
        current = self.command(['--root', str(self.root), '--choices', 'draft/choices.json', '--bind-choices',
                                '--all', '--reading-context', result['reading_context']])
        self.assertTrue(current['choices_binding']['bound'])
        self.assertEqual([item['metadata']['document_id'] for item in current['body']], ['notes/extra'])


class TextReadingOutputTests(unittest.TestCase):
    """Retained JSON and plain bodies share one source-delivery boundary."""

    setUp = ReadingTests.setUp
    command = ContextReadingTests.command
    choice_owner = ContextReadingTests.choice_owner

    def displayed(self, words):
        stream = io.StringIO()
        result = self.command(words, stream=stream)
        text = stream.getvalue()
        controls = json.loads(text.rsplit('\n=== READING CONTROL ===\n', 1)[1])
        response = c.load(Path(controls['response_file'])) if 'response_file' in controls else result
        return result, text, controls, response

    def test_workspace_and_plan_delivery_share_only_the_explicit_live_context(self):
        from types import SimpleNamespace
        import production_workspace
        source = _document_bytes(self.root, 'notes/work') * 200
        _write_document(self.root, 'notes/work', _section('work', source))
        prepared = {'run': 'saved-run', 'task': {
            'route': 'generation', 'execution': 'external', 'features': []}}
        loaded = SimpleNamespace(prepared=prepared)
        context = 'a' * 32

        def finish(action):
            bodies, outputs, result = [], [], None
            while action is not None:
                result, output, controls, _ = self.displayed(action['argv'][3:])
                outputs.append(output)
                bodies.extend(row['text'].encode('utf-8') for row in result['body'])
                action = controls['next_action']
            self.assertIsNotNone(result['reading'])
            return result, b''.join(bodies), outputs

        initial = r.decorate_context(r.operation_reading_action(self.root, 'saved-run',
            operation='execute', loaded=loaded), reading_context=context)
        first, delivered, outputs = finish(initial)
        self.assertEqual(delivered, _document_bytes(self.root, 'notes/always') + source)
        self.assertGreater(len(outputs), 1)
        self.assertTrue(all('\n=== READING CONTROL ===\n' in output for output in outputs))

        original_resolve = r.execution_routes.resolve
        with patch.object(r.execution_routes, 'resolve',
                side_effect=lambda *args, **kwargs: original_resolve(*args, **kwargs, root=self.root)):
            workspace = production_workspace._reading(self.root, prepared, 'decision')
        same = r.decorate_context(workspace, reading_context=context)
        reused, delivered_again, repeated_outputs = finish(same['read_action'])
        self.assertEqual(delivered_again, b'')
        self.assertEqual(len(repeated_outputs), 1)
        self.assertEqual(reused['progress']['reused_bytes'], first['progress']['required_bytes'])
        self.assertEqual(reused['issued']['row']['documents'], first['issued']['row']['documents'])

        fresh = r.decorate_context(workspace, reading_context='b' * 32, fresh_context=True)
        restarted, repeated, _ = finish(fresh['read_action'])
        self.assertEqual(repeated, delivered)
        self.assertEqual(restarted['progress']['reused_bytes'], 0)
        self.assertNotEqual(restarted['reading_context'], reused['reading_context'])

    def test_workspace_and_curation_navigation_accept_and_carry_the_context(self):
        import production_workflow
        from cli_invocation import python_argv
        script = r.ROOT / 'scripts/production_workflow.py'
        for command, extra in [('workspace', ['--phase', 'input']),
                               ('draft-acceptance', ['--candidate', 'candidate', '--out', 'accept.json']),
                               ('draft-adoption', ['--candidate', 'candidate', '--out', 'adopt.json'])]:
            with self.subTest(command=command):
                action = {'argv': python_argv(script, command, '--root', str(self.root),
                                             '--run', 'saved-run', *extra)}
                carried = r.decorate_context(action, reading_context='c' * 32,
                                             host_page_bytes=12000)
                args = production_workflow.build_parser().parse_args(carried['argv'][2:])
                self.assertEqual(args.reading_context, 'c' * 32)
                self.assertEqual(args.host_page_bytes, 12000)
                next_action = r.decorate_context(r.operation_reading_action(self.root, 'saved-run',
                    operation='execute', loaded=__import__('types').SimpleNamespace(prepared={
                        'run': 'saved-run', 'task': {'route': 'generation', 'execution': 'external', 'features': []}})),
                    **r.resolve_context_options(args))
                self.assertEqual(next_action['argv'][next_action['argv'].index('--reading-context') + 1], 'c' * 32)
                self.assertNotIn('--fresh-context', next_action['argv'])

    def test_stage_start_gives_returned_actions_a_new_empty_context(self):
        import production_workflow
        parser = production_workflow.build_parser()
        self.choice_owner()
        action = {'argv': [sys.executable, str(r.ROOT / 'scripts/execution_routes.py'), 'read',
                           '--root', str(self.root), '--choices', 'draft/choices.json', '--all', '--view', 'text']}
        for command, extra in [('plan', []), ('advance', []), ('inspect-inputs', ['--choices', 'draft/choices.json']),
                               ('draft-inputs', ['--operation', 'compose', '--out-dir', 'work/draft']),
                               ('stage-inputs', ['--choices', 'draft/choices.json', '--stage', 'definition'])]:
            with self.subTest(command=command):
                args = [command, '--root', str(self.root), *extra]
                start = r.resolve_context_options(parser.parse_args(args))
                self.assertTrue(start['fresh_context'])
                context = start['reading_context']
                active = r.decorate_context(action, **start)
                _, _, first, _ = self.displayed(active['argv'][3:])
                self.assertEqual(first['reading_context'], context)
                self.assertGreater(first['progress']['delivered_bytes'], 0)
                self.assertEqual(first['progress']['reused_bytes'], 0)
                self.assertIsNotNone(first['reading'])
                same = r.resolve_context_options(parser.parse_args([*args, '--reading-context', context]))
                _, _, repeated, reused = self.displayed(r.decorate_context(action, **same)['argv'][3:])
                self.assertEqual(reused['body'], [])
                self.assertEqual(repeated['progress']['reused_bytes'], first['progress']['required_bytes'])
                self.assertNotEqual(r.resolve_context_options(parser.parse_args(args))['reading_context'], context)

    def test_bound_reading_offers_the_next_stage_only_after_the_last_page(self):
        import production_workflow
        self.choice_owner()
        args = ['--root', str(self.root), '--choices', 'draft/choices.json', '--bind-choices',
                '--fresh-context', '--all', '--view', 'text', '--page-bytes', 'auto', '--host-page-bytes', '80']
        _, _, page, _ = self.displayed(args)
        context = page['reading_context']
        self.assertIsNone(page['reading'])
        while page['next_action']:
            self.assertNotIn('after_reading', page)
            _, _, page, _ = self.displayed(page['next_action']['argv'][3:])
        self.assertTrue(page['choices_binding']['bound'])
        self.assertIsNone(page['next_action'])
        self.assertTrue(page['after_reading']['requires_author_input'])
        command = production_workflow.build_parser().parse_args(page['after_reading']['argv'][2:])
        self.assertEqual((command.command, command.stage, command.choices),
                         ('stage-inputs', 'depiction', 'draft/choices.json'))
        self.assertEqual(command.reading_context, context)
        self.assertEqual(command.host_page_bytes, 80)
        self.assertEqual(c.load(self.root / command.choices)['authoring_stage'], 'definition')

    def test_conversation_handoff_reads_current_work_with_the_same_context(self):
        import authoring_work
        self.manifest['reading_scopes']['authoring'] = {'documents': {}}
        self.manifest['reading_scopes']['conversation'] = {'documents': {}}
        self.manifest['conversation_context'] = {'reads': ['notes/always']}
        self.manifest['routes']['prompt-only'] = self.manifest['routes']['development']
        (self.root / r.execution_routes.MANIFEST).write_bytes(c.encoded(self.manifest))
        work = self.root / 'work.json'
        draft = authoring_work.begin_work(operation='compose', request='A potter shaping a bowl.')
        work.write_bytes(c.encoded(draft))
        args = ['--work', str(work), '--stage', 'definition', '--feature', 'extra', '--condition', 'state',
                '--reading-ledger', str(self.ledger), '--fresh-context', '--all', '--view', 'text',
                '--page-bytes', 'auto', '--host-page-bytes', '95']
        context = None
        for stage in ('definition', 'depiction', 'rendition'):
            result, _, page, _ = self.displayed(args)
            while page['next_action']:
                self.assertNotIn('after_reading', page)
                result, _, page, _ = self.displayed(page['next_action']['argv'][3:])
            self.assertIsNotNone(page['reading'])
            self.assertIsNone(page['next_action'])
            scope = result['metadata']['authoring_scope']
            self.assertEqual(scope['stage'], stage)
            self.assertIn('state', scope['conditions'])
            self.assertIn('extra', result['metadata']['features'])
            if context:
                self.assertEqual(page['reading_context'], context)
                self.assertIn('multiple-results', scope['conditions'])
                self.assertGreater(page['progress']['reused_bytes'], 0)
            else:
                context = page['reading_context']
                draft['content']['model_input'] = {'count': 3}
                work.write_bytes(c.encoded(draft))
            if stage == 'rendition':
                self.assertNotIn('after_reading', page)
            else:
                args = page['after_reading']['argv'][3:]
                self.assertEqual(args[args.index('--host-page-bytes') + 1], '95')

    def test_auto_text_boundaries_preserve_originals_and_explicit_limits(self):
        self.assertEqual(r.AUTO_TEXT_PAGE_BYTES, 24576)
        self.assertEqual(r.DEFAULT_PAGE_BYTES, 16384)
        prefix = _document_bytes(self.root, 'notes/always')
        work = b'# Work\n' + b'a' * (24575 - len(prefix) - len(b'# Work\n'))
        work += '\u03a9'.encode('utf-8') + b' End of original.\n' * 900
        _write_document(self.root, 'notes/work', _section('work', work))
        words = ['generation', '--execution', 'dispatcher', '--root', str(self.root), '--all', '--fresh-context']
        for flags, expected in [(['--page-bytes', 'auto'], 24576),
                                (['--page-bytes', 'auto', '--host-page-bytes', '8192'], 8192),
                                (['--page-bytes', '12000'], 12000)]:
            with self.subTest(flags=flags):
                pending = [*words, '--view', 'text', *flags]
                received = bytearray()
                while pending is not None:
                    _, _, controls, response = self.displayed(pending)
                    self.assertEqual(response['page_sizing']['source_bytes'], expected)
                    page = b''.join(row['text'].encode('utf-8') for row in response['body'])
                    self.assertLessEqual(len(page), expected)
                    received.extend(page)
                    action = controls['next_action']
                    if action is not None:
                        self.assertGreaterEqual(len(page), expected - 3)
                        self.assertIsNone(controls['reading'])
                    pending = action['argv'][3:] if action else None
                self.assertEqual(received, prefix + work)
                self.assertIsNotNone(controls['reading'])
        json_page = self.command([*words, '--page-bytes', 'auto'])
        self.assertEqual(sum(len(row['text'].encode('utf-8')) for row in json_page['body']), 16384)

    def test_one_text_read_delivers_every_outstanding_section_in_order(self):
        first = b'# First\n' + b'Opening material.\n' * 1200
        middle = b'## Middle\nPreviously selected section.\n'
        last = b'## Last\n' + b'Closing material.\n' * 1200
        _write_document(self.root, 'notes/work',
                        _section('first', first) + _section('middle', middle) + _section('last', last))
        index = self.command(['generation', '--execution', 'dispatcher', '--root', str(self.root)])
        scope = ['--root', str(self.root), '--snapshot', index['snapshot']]
        self.command([*scope, '--section', 'notes/work#middle'])
        _, output, controls, _ = self.displayed([*scope, '--all', '--view', 'text'])
        self.assertIn(first.decode(), output)
        self.assertIn(last.decode(), output)
        self.assertLess(output.index(first.decode()), output.index(last.decode()))
        self.assertNotIn(middle.decode(), output)
        self.assertEqual(output.count('=== READING CONTROL ==='), 1)
        self.assertEqual(controls['progress']['remaining_bytes'], 0)
        self.assertIsNotNone(controls['reading']['key'])
        self.assertIsNone(controls['next_action'])
        self.assertNotIn('response_file', controls)

    def test_text_index_keeps_stable_section_ids_beside_duplicate_display_titles(self):
        raw = (_section('first-rule', b'# Repeated title\nFirst complete rule.\n\n') +
               _section('second-rule', b'## Repeated title\nSecond complete rule.\n'))
        _write_document(self.root, 'notes/work', raw)
        result, _, _, initial = self.displayed(['generation', '--execution', 'dispatcher',
                                              '--root', str(self.root), '--view', 'text'])
        source = next(row for row in result['index'] if row['document_id'] == 'notes/work')
        _, text, controls, response = self.displayed([
            *initial['actions']['index']['argv'][3:], '--index-source', source['selector'], '--view', 'text'])
        display = json.loads(text.split('\n=== READING CONTROL ===\n', 1)[0])
        sections = display['sources'][0]['sections']
        self.assertEqual([row['section_id'] for row in sections], ['first-rule', 'second-rule'])
        self.assertEqual([row['selector'] for row in sections], ['notes/work#first-rule', 'notes/work#second-rule'])
        self.assertEqual(response['body'], [])
        self.assertIsNone(controls['reading'])
        self.assertFalse(self.ledger.exists())

    def test_full_plain_bodies_and_saved_json_keep_ranges_context_and_new_response_files(self):
        raw = _section('work', ('# Work\r\n\r\nOne synthetic \u03a9 character.\r\n'
               'Literal JSON: {"actions": {"continue": "source text only"}}\r\n'
               'A path: source\\input.txt\r\n').encode('utf-8'))
        _write_document(self.root, 'notes/work', raw)
        expected = _document_bytes(self.root, 'notes/always') + _body_bytes(raw)
        result, text, controls, response = self.displayed(['generation', '--execution', 'dispatcher', '--response-dir', str(self.root / 'exports'),
            '--root', str(self.root), '--fresh-context', '--view', 'text', '--page-bytes', '80'])
        self.assertEqual(response['body'], [])
        self.assertIsNone(controls['reading'])
        self.assertIn('notes/work', text)
        for reason in response['selection_reasons'].values():
            self.assertIn(reason, text)
        context, files, delivered = result['reading_context'], {}, bytearray()
        while controls['next_action'] is not None:
            path = Path(controls['response_file'])
            files[path] = path.read_bytes()
            argv = controls['next_action']['argv']
            self.assertIn('--view', argv)
            self.assertEqual(argv[argv.index('--view') + 1], 'text')
            self.assertEqual(argv[argv.index('--reading-context') + 1], context)
            result, text, controls, response = self.displayed(argv[3:])
            self.assertNotIn(Path(controls['response_file']), files)
            for row in response['body']:
                body = row['text'].encode('utf-8')
                self.assertIn(body, text.encode('utf-8'))
                self.assertEqual(len(body), row['metadata']['end'] - row['metadata']['start'])
                delivered.extend(body)
            self.assertEqual(controls['reading_context'], context)
            self.assertEqual(controls['same_context_required'], result['same_context_required'])
            self.assertEqual(controls['progress'], {key: result['progress'][key] for key in
                ('required_bytes', 'reused_bytes', 'delivered_bytes', 'remaining_bytes',
                 'fresh_context_bytes', 'same_context_new_bytes')})
        self.assertEqual(delivered, expected)
        self.assertIsNotNone(controls['reading'])
        self.assertEqual(controls['progress']['remaining_bytes'], 0)
        self.assertTrue(all(path.read_bytes() == original for path, original in files.items()))
        r.require_route_reading(r.draft_record(result['issued']), root=self.root, ledgers=[self.ledger])
        self.assertIn('--view', response['actions']['replay']['argv'])
        self.assertIn('--response-dir', response['context_reuse']['operations']['prepare']['argv'])
        previous_path = Path(controls['response_file'])
        previous_bytes = previous_path.read_bytes()
        _, _, replayed, _ = self.displayed(response['actions']['replay']['argv'][3:])
        self.assertNotEqual(replayed['response_file'], str(previous_path))
        self.assertEqual(previous_path.read_bytes(), previous_bytes)

    def test_same_context_reuse_is_visible_and_fresh_context_redelivers(self):
        words = ['generation', '--execution', 'dispatcher', '--root', str(self.root), '--all', '--view', 'text']
        first, _, _, _ = self.displayed([*words, '--fresh-context'])
        _, text, controls, response = self.displayed([*words, '--reading-context', first['reading_context']])
        self.assertEqual(response['body'], [])
        self.assertTrue(controls['same_context_required'])
        self.assertGreater(controls['progress']['reused_bytes'], 0)
        self.assertEqual(controls['progress']['delivered_bytes'], 0)
        fresh, _, controls, response = self.displayed([*words, '--fresh-context'])
        self.assertNotEqual(fresh['reading_context'], first['reading_context'])
        self.assertEqual(controls['progress']['reused_bytes'], 0)
        self.assertTrue(response['body'])
        self.assertNotIn('response_file', controls)
        self.assertFalse((self.ledger.parent / 'reading-responses').exists())

    def test_text_display_preserves_source_newlines_on_a_translating_host(self):
        raw = _section('work', b'# Work\r\nOriginal CRLF.\r\nOriginal LF.\n')
        _write_document(self.root, 'notes/work', raw)
        buffer = io.BytesIO()
        stream = io.TextIOWrapper(buffer, encoding='utf-8', newline='\r\n')
        self.addCleanup(stream.close)
        self.command(['generation', '--execution', 'dispatcher', '--root', str(self.root),
                      '--all', '--view', 'text'], stream=stream)
        self.assertIn(_body_bytes(raw), buffer.getvalue())
        self.assertNotIn(b'\r\r\n', buffer.getvalue())

    def test_failed_host_body_flush_issues_no_reading_or_completed_page(self):
        class FailedOutput(io.StringIO):
            def flush(self):
                raise OSError('Synthetic host body flush failed.')
        with self.assertRaisesRegex(OSError, 'host body flush failed'):
            self.command(['generation', '--execution', 'dispatcher', '--root', str(self.root),
                          '--all', '--fresh-context', '--view', 'text'], stream=FailedOutput())
        self.assertFalse(self.ledger.exists())
        folder = self.ledger.parent
        self.assertFalse(list((folder / 'reading-contexts').glob('*.json')))
        snapshot_path = next((folder / 'reading-snapshots').glob('*/snapshot.json'))
        coverage = r.snapshot_coverage(snapshot_path.parent, c.load(snapshot_path))
        self.assertEqual(coverage['delivered_bytes'], 0)
        self.assertEqual(coverage['remaining_bytes'], coverage['total_bytes'])
        self.assertFalse((folder / 'reading-responses').exists())

    def test_failed_binding_displays_its_complete_repair_and_preserves_edits(self):
        original = self.choice_owner()
        result, _, controls, _ = self.displayed(['--root', str(self.root), '--choices', 'draft/choices.json',
            '--bind-choices', '--all', '--fresh-context', '--view', 'text', '--page-bytes', '80'])
        changed = copy.deepcopy(original)
        changed['authoring']['task']['features'] = ['extra']
        c.atomic(self.root / 'draft/choices.json', c.encoded(changed), replace=True)
        while result['reading'] is None:
            result, text, controls, response = self.displayed(controls['next_action']['argv'][3:])
        self.assertFalse(controls['choices_binding']['bound'])
        self.assertNotIn('after_reading', controls)
        self.assertEqual(controls['choices_binding'], response['choices_binding'])
        self.assertIn('required_action', controls['choices_binding'])
        repair = controls['choices_binding']['next_action']['argv']
        self.assertEqual(repair[repair.index('--reading-context') + 1], controls['reading_context'])
        self.assertIn('choices-changed', text)
        self.assertEqual(c.load(self.root / 'draft/choices.json'), changed)

    def test_early_read_error_is_displayed_without_creating_a_file(self):
        stream = io.StringIO()
        with self.assertRaisesRegex(ValueError, 'unknown route'):
            self.command(['absent', '--execution', 'dispatcher', '--root', str(self.root),
                          '--all', '--view', 'text'], stream=stream)
        controls = json.loads(stream.getvalue().rsplit('\n=== READING CONTROL ===\n', 1)[1])
        self.assertNotIn('response_file', controls)
        self.assertFalse(controls['ok'])
        self.assertIn('unknown route', controls['error'])
        self.assertIsNone(controls['reading'])
        self.assertFalse(self.ledger.exists())

    def displayed_conflict(self, words, partial):
        import contextlib
        stream = io.StringIO()
        with patch.object(r, 'ROOT', self.root), \
             patch.object(sys, 'argv', ['execution_routes.py', 'read', *words]), \
             contextlib.redirect_stdout(stream):
            status = r.execution_routes.main()
        self.assertEqual(status, 1)
        text = stream.getvalue()
        self.assertEqual(text.count('\n=== READING CONTROL ===\n'), 1)
        controls = json.loads(text.rsplit('\n=== READING CONTROL ===\n', 1)[1])
        response = c.load(Path(controls['response_file']))
        for output in (controls, response):
            self.assertFalse(output['ok'])
            self.assertIsNone(output['reading'])
            self.assertEqual(output['code'], 'READING_INVOCATION_CONFLICT')
            self.assertEqual(output['owner'], {'snapshot': partial['snapshot'],
                'choices': 'draft/choices.json', 'reading_ledger': str(self.ledger.absolute()),
                'reading_context': partial['reading_context']})
        for key in ('code', 'owner', 'error', 'required_action', 'actions'):
            self.assertEqual(controls[key], response[key])
        self.assertEqual(response['body'], [])
        self.assertFalse(self.ledger.exists())
        for action in controls['actions'].values():
            argv = action['argv']
            self.assertEqual(argv[argv.index('--view') + 1], 'text')
            self.assertEqual(argv[argv.index('--response-dir') + 1], str(self.root / 'responses'))
            self.assertFalse({'--execution', '--feature', '--model'} & set(argv))
        return controls, response

    def test_text_invocation_conflict_retains_owner_and_same_context_resume(self):
        original = self.choice_owner()
        for selector in ('--continue', '--snapshot'):
            with self.subTest(selector=selector):
                partial, _, controls, _ = self.displayed(['--root', str(self.root),
                    '--choices', 'draft/choices.json', '--bind-choices', '--all', '--fresh-context',
                    '--view', 'text', '--response-dir', str(self.root / 'responses'), '--page-bytes', '40'])
                words = controls['next_action']['argv'][3:]
                if selector == '--snapshot':
                    at = words.index('--continue')
                    words[at:at + 2] = ['--snapshot', partial['snapshot']]
                    words.append('--all')
                snapshot = r._snapshot_dir(self.ledger, partial['snapshot'])
                before = {p.name: p.read_bytes() for p in snapshot.iterdir() if p.is_file()}
                controls, _ = self.displayed_conflict([
                    *words, '--execution', 'external', '--feature', 'extra', '--model', 'unknown-target'], partial)
                self.assertEqual(set(controls['actions']), {'resume', 'restart'})
                self.assertIn('actions.resume.argv', controls['required_action'])
                self.assertIn('actions.restart.argv', controls['required_action'])
                self.assertEqual(before, {p.name: p.read_bytes() for p in snapshot.iterdir() if p.is_file()})
                self.assertEqual(c.load(self.root / 'draft/choices.json'), original)
                resume = controls['actions']['resume']['argv']
                self.assertEqual(resume[resume.index(selector) + 1],
                                 partial['cursor'] if selector == '--continue' else partial['snapshot'])
                continued, _, _, _ = self.displayed(resume[3:])
                self.assertEqual(continued['snapshot'], partial['snapshot'])
                self.assertEqual(continued['reading_context'], partial['reading_context'])
                self.assertEqual(continued['progress']['delivered_bytes'], 80)

    def test_text_invocation_conflict_retains_fresh_context_restart_without_resume(self):
        self.choice_owner()
        partial, _, controls, _ = self.displayed(['--root', str(self.root),
            '--choices', 'draft/choices.json', '--bind-choices', '--all', '--fresh-context',
            '--view', 'text', '--response-dir', str(self.root / 'responses'), '--page-bytes', '40'])
        words = controls['next_action']['argv'][3:]
        at = words.index('--reading-context')
        without_context = words[:at] + words[at + 2:]
        for extra in (['--execution', 'external'], ['--fresh-context'],
                      ['--reading-context', '0' * 32, '--feature', 'extra']):
            with self.subTest(extra=extra):
                controls, _ = self.displayed_conflict([*without_context, *extra], partial)
                self.assertEqual(set(controls['actions']), {'restart'})
                self.assertIn('actions.restart.argv', controls['required_action'])
                self.assertNotIn('actions.resume.argv', controls['required_action'])
                restart = controls['actions']['restart']['argv']
                self.assertIn('--fresh-context', restart)
                self.assertNotIn('--reading-context', restart)
                restarted, _, _, _ = self.displayed(restart[3:])
                self.assertNotEqual(restarted['reading_context'], partial['reading_context'])
                self.assertEqual(restarted['progress']['reused_bytes'], 0)
                self.assertEqual(restarted['progress']['delivered_bytes'], 40)
                self.assertIsNone(restarted['reading'])

    def test_warnings_diagnostics_and_non_json_stderr_remain_visible(self):
        import contextlib
        output = io.StringIO()
        display = r.TextReadingOutput(self.root / 'responses', output)
        display.begin([], {})
        value = {'ok': True, 'mode': 'all', 'warnings': ['Synthetic evidence limitation.'],
                 'diagnostics': [{'code': 'synthetic-diagnostic', 'required_action': 'Inspect the selected source.',
                                  'actual': {'argv': ['python', 'execution_routes.py', 'read']}}]}
        display.finish(value)
        controls = json.loads(output.getvalue().rsplit('\n=== READING CONTROL ===\n', 1)[1])
        self.assertEqual(controls['warnings'], value['warnings'])
        self.assertEqual(controls['diagnostics'], value['diagnostics'])
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), patch.object(sys, 'argv', [
                'execution_routes.py', 'read', '--view', 'text', '--execution', 'invalid']), \
                self.assertRaises(SystemExit) as rejected:
            r.execution_routes.main()
        self.assertEqual(rejected.exception.code, 2)
        self.assertIn('invalid choice', stderr.getvalue())
        self.assertFalse(self.ledger.exists())


if __name__=='__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main(verbosity=2)
