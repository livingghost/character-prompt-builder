"""Pack acquisition, pure construction, and persistence use one input owner."""
from __future__ import annotations
import runtime_paths

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from builder_inputs import BuilderInputs, FileInput
import pack_cache as cache
import pack_manager as packs
import pack_release_gate as release_gate
import runtime_snapshot
import sparse_discovery_eval
import validate_reference_corpus as reference_corpus
from catalog_retrieval import runtime
from state_protocol import schema_read_scope


class PackReadModelTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(cache, '_CATALOG_STATE', ({}, 0)))
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.root = self.base / 'pack'
        self.manifest = packs.initialize_pack(self.root, name='Synthetic acquired catalog', release='2026.11.07.1')
        self.manifest['content']['resource_globs'] = ['resources/**/*']
        self.manifest['content']['resource_bindings'] = {'synthetic-policy': 'resources/policy.json'}
        self.settings = runtime_paths.PackSettings((self.root,), self.base / 'state.json', self.base / 'cache',
                                          self.base / 'managed', self.base / 'quarantine')
        packs.save_state(self.settings.state_file, {'enabled_packs': [self.manifest['pack_id']]})
        self.variant('A')

    def variant(self, value):
        packs.atomic_write_json(self.root / 'pack.json', self.manifest)
        packs.atomic_write_json(self.root / 'records/lighting.json', {
            'kind': 'module', 'category': 'lighting', 'records': [{
                'id': 'synthetic-acquired-light', 'label': 'Synthetic ' + value,
                'curation_status': 'vocabulary', 'category': 'lighting',
                'prompt': 'Controlled synthetic light ' + value + '.',
                'domains': ['shared'], 'tags': ['synthetic'],
                'search_terms': [{'phrase': 'synthetic light ' + value, 'facet': 'lighting',
                                  'weight': 1, 'source': 'author'}],
            }],
        })
        packs.atomic_write_json(self.root / 'resources/policy.json', {'synthetic': value})
        packs.write_lock(self.root)

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in self.root.rglob('*') if p.is_file()}

    def restore(self, values):
        for relative, raw in values.items():
            packs.atomic(self.root / relative, raw, replace=True)

    def fixed(self, catalog, *, records=(), resources=()):
        """Fix the runtime of a compilation that bound these records and named resources."""
        source = runtime_snapshot.CompileRuntime.from_catalog(catalog, self.settings)
        index = runtime_snapshot.acquired_index(catalog)
        pack = self.manifest['pack_id']
        pinned = {item['path']: item['sha256'] for item in index['packs'][0]['files']}
        sources = {entry['record']['id']: entry['source_file'] for entry in index['entries']}
        binding = {
            'records': [{'id': ident, 'role': 'retrieval', 'pack': pack, 'path': sources[ident],
                         'sha256': pinned[sources[ident]]} for ident in records],
            'resources': [{'name': name, 'role': 'lookup', 'pack': pack, 'path': index['resources'][name]['path'],
                           'sha256': pinned[index['resources'][name]['path']]} for name in resources],
            'evidence': []}
        return runtime_snapshot.fixed_inputs(source, index, binding, looked_up=set(resources))

    def label(self, catalog):
        return next(e.record['label'] for e in catalog.entries if e.record['id'] == 'synthetic-acquired-light')

    def test_changed_source_cannot_be_published_under_another_input_fingerprint(self):
        original = self.files()
        before = packs.active_snapshot(self.settings)
        fingerprint = cache._expected_fingerprint(before, builder=cache.capture_builder_inputs(cache.ROOT).fingerprint)
        derive = cache._derive_catalog
        injections = []

        def change_after_acquisition(inputs, named_fingerprint, builder):
            self.assertEqual(inputs.snapshot, before)
            self.assertEqual(named_fingerprint, fingerprint)
            self.variant('B')
            injections.append(True)
            return derive(inputs, named_fingerprint, builder)

        with patch.object(cache, '_derive_catalog', side_effect=change_after_acquisition):
            report, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(injections, [True])
        self.assertEqual(self.label(catalog), 'Synthetic A')
        self.assertEqual(report['fingerprint'], fingerprint)
        with closing(sqlite3.connect(report['cache_path'])) as connection:
            stored = dict(connection.execute('SELECT key, value FROM meta'))
            row = json.loads(connection.execute('SELECT record_json FROM records').fetchone()[0])
        self.assertEqual(json.loads(stored['snapshot_json']), before)
        self.assertEqual(row['label'], 'Synthetic A')
        self.assertFalse(cache.cache_status(self.settings)['fresh'])
        changed = self.files()
        self.restore(original)
        warm, restored = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertFalse(warm['rebuilt'])
        self.assertEqual(self.label(restored), 'Synthetic A')
        self.restore(changed)
        following, current = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertTrue(following['rebuilt'])
        self.assertNotEqual(following['fingerprint'], fingerprint)
        self.assertEqual(self.label(current), 'Synthetic B')

    def test_each_selected_file_is_acquired_once_for_cold_construction(self):
        opened = Counter()
        original_open = Path.open

        def record_open(path, *args, **kwargs):
            if self.root in path.parents:
                opened[path.relative_to(self.root).as_posix()] += 1
            return original_open(path, *args, **kwargs)

        expected = set(self.files())
        with patch.object(Path, 'open', record_open):
            report, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertTrue(report['rebuilt'])
        self.assertEqual(self.label(catalog), 'Synthetic A')
        self.assertEqual(opened, Counter({name: 1 for name in expected}))

    def test_fresh_and_forced_builds_return_owned_values_without_database_readback(self):
        derive = cache._derive_catalog
        built = []

        def retain(inputs, fingerprint, builder, **kwargs):
            value = derive(inputs, fingerprint, builder, **kwargs)
            built.append((inputs, value))
            return value

        for force in (False, True):
            with self.subTest(force=force):
                with patch.object(cache, '_derive_catalog', side_effect=retain), patch.object(
                        cache, '_connect_readonly', side_effect=AssertionError('A completed build owns its values')):
                    report, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True, force=force)
                inputs, value = built[-1]
                self.assertTrue(report['rebuilt'])
                self.assertIs(catalog.inputs, inputs)
                self.assertIs(catalog.entries[0].record, value.records[0][1].record)
                self.assertIs(catalog.validations, value.validations)
                self.assertEqual(catalog.active_pack_count, report['active_pack_count'])
                with self.assertRaises(TypeError):
                    catalog.entries[0].record['search_terms'][0]['weight'] = 99
                with closing(sqlite3.connect(report['cache_path'])) as connection:
                    self.assertEqual(connection.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                    saved = json.loads(connection.execute('SELECT record_json FROM records').fetchone()[0])
                self.assertEqual(saved, catalog.entries[0].record)
        self.assertEqual(len(built), 2)
        with patch.object(cache, '_CATALOG_STATE', ({}, 0)):
            report, reopened = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertFalse(report['rebuilt'])
        self.assertEqual(catalog, reopened)

    def test_built_and_reopened_catalogs_keep_identical_order_and_nested_views(self):
        from pack_smoke_test import _asset_record_file
        from search_discovery import extract_record_facets, flatten_text
        from catalog_retrieval.core import _field_text
        from catalog_retrieval.retrieval import search_entries
        document = json.loads((self.root / 'records/lighting.json').read_text(encoding='utf-8'))
        first = document['records'][0]
        first['curation_status'] = 'curated'
        first['defaults'] = {'zeta': 'Late synthetic light',
                             'alpha': [{'zulu': 'Hard light', 'alpha': 'Soft light'}]}
        first['search_terms'] = [
            {'phrase': 'shared light', 'facet': 'lighting', 'weight': 0.7, 'source': 'last-source'},
            {'phrase': 'shared light', 'facet': 'lighting', 'weight': 1.2, 'source': 'strong-source'},
            {'phrase': 'shared light', 'facet': 'lighting', 'weight': 0.7, 'source': 'first-source'},
        ]
        second = {**first, 'id': 'another-synthetic-light', 'label': 'Another light',
                  'search_terms': [{'phrase': 'shared light', 'facet': 'lighting', 'weight': 0.7, 'source': 'author'}]}
        document['records'].append(second)
        packs.atomic_write_json(self.root / 'records/lighting.json', document)
        packs.atomic_write_json(self.root / 'resources/guide.json', {'synthetic': 'Canonical light guide'})
        for identifier in ('z-light-guide', 'a-light-guide'):
            _asset_record_file(self.root / 'records' / (identifier + '.json'),
                               identifier, 'synthetic-acquired-light')
        self.manifest['content']['resource_bindings']['another-policy'] = 'resources/policy.json'
        self.manifest['content']['resource_globs'].append('resources/empty/')
        packs.atomic_write_json(self.root / 'pack.json', self.manifest)
        packs.write_lock(self.root)
        fresh, direct = cache.refresh_runtime_catalog(self.settings, quiet=True)
        # Reopen the persisted edition independently of the retained model.
        with patch.object(cache, '_CATALOG_STATE', ({}, 0)):
            warm, reopened = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertTrue(fresh['rebuilt'])
        self.assertFalse(warm['rebuilt'])
        self.assertEqual(direct, reopened)
        self.assertEqual([entry.record['id'] for entry in direct.entries],
                         ['a-light-guide', 'another-synthetic-light', 'synthetic-acquired-light', 'z-light-guide'])
        self.assertEqual([entry.record['id'] for entry in direct.assets_by_canonical_record['synthetic-acquired-light']],
                         ['a-light-guide', 'z-light-guide'])
        self.assertEqual([row['source'] for row in direct.phrases['shared light']],
                         ['strong-source', 'author', 'last-source', 'first-source'])
        for attribute in ('phrases', 'profiles', 'resources', 'pack_roots', 'pack_reports', 'assets_by_canonical_record'):
            with self.subTest(attribute=attribute):
                self.assertEqual(list(getattr(direct, attribute)), list(getattr(reopened, attribute)))
                with self.assertRaises(TypeError):
                    getattr(direct, attribute)['changed'] = None
        self.assertTrue(direct.profiles)
        self.assertTrue(direct.pack_reports[self.manifest['pack_id']]['warnings'])
        for left, right in zip(direct.entries, reopened.entries):
            self.assertEqual(json.dumps(left.record), json.dumps(right.record))
            self.assertEqual(flatten_text(left.record), flatten_text(right.record))
            self.assertEqual(extract_record_facets(left.kind, left.category, left.record),
                             extract_record_facets(right.kind, right.category, right.record))
            self.assertEqual(_field_text(left.record, ('defaults', 'search_terms')),
                             _field_text(right.record, ('defaults', 'search_terms')))
        for attribute in ('profiles', 'pack_reports', 'diagnostics'):
            self.assertEqual(json.dumps(getattr(direct, attribute)),
                             json.dumps(getattr(reopened, attribute)))
        record = next(entry.record for entry in direct.entries
                      if entry.record['id'] == 'synthetic-acquired-light')
        self.assertEqual(list(record['defaults']), ['alpha', 'zeta'])
        self.assertEqual(list(record['defaults']['alpha'][0]), ['alpha', 'zulu'])
        with self.assertRaises(TypeError):
            record['defaults']['alpha'][0]['alpha'] = 'Changed nested value'
        results = []
        for catalog in (direct, reopened):
            with runtime.using_pack_catalog(self.settings, catalog):
                results.append(search_entries(runtime.load_entries(), 'shared soft light',
                    kinds={'module'}, categories={'lighting'}, domain=None, limit=5, diverse=False))
        self.assertTrue(results[0])
        self.assertEqual(results[0], results[1])

    def test_complete_profile_and_record_share_canonical_children_within_the_build(self):
        path = self.root / 'records/lighting.json'
        document = json.loads(path.read_text(encoding='utf-8'))
        profile = {
            'aliases': ['soft blue light', 'controlled gray light', 'close-up lighting'],
            'outcome_summary': 'Controlled light for a synthetic portrait.',
            'discovery_group': 'synthetic-lights',
            'facets': {'lighting': ['soft'], 'color_design': ['blue']},
            'anchor_signature': {},
        }
        document['records'][0]['search_profile'] = profile
        packs.atomic_write_json(path, document)
        packs.write_lock(self.root)
        with patch.object(cache, 'build_search_profile', side_effect=AssertionError('complete profile rederived')):
            report, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        record = catalog.entries[0].record
        derived = catalog.profiles[record['id']]
        authored = catalog.validations[self.manifest['pack_id']].records[0].record['search_profile']
        self.assertEqual(list(authored['facets']), ['lighting', 'color_design'])
        self.assertEqual(list(derived['facets']), ['color_design', 'lighting'])
        for name in ('aliases', 'facets', 'anchor_signature'):
            self.assertIs(derived[name], record['search_profile'][name])
        self.assertEqual(authored, profile)
        with self.assertRaises(TypeError):
            derived['facets']['lighting'].append('changed')
        with patch.object(cache, '_CATALOG_STATE', ({}, 0)):
            reopened = cache.load_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(catalog, reopened)
        self.assertEqual(json.dumps(derived), json.dumps(reopened.profiles[record['id']]))

    def test_repeated_catalog_owns_fresh_inputs_without_hydrating_derived_data_again(self):
        first = cache.load_runtime_catalog(self.settings, quiet=True)
        with patch.object(cache, 'capture_builder_inputs', wraps=cache.capture_builder_inputs) as builder, \
                patch.object(cache, 'acquire_runtime_inputs', wraps=cache.acquire_runtime_inputs) as acquire, \
                patch.object(cache, '_connect_readonly', side_effect=AssertionError('derived catalog reopened')):
            report, second = cache.refresh_runtime_catalog(self.settings, quiet=True)
        builder.assert_called_once_with(cache.ROOT)
        acquire.assert_called_once_with(self.settings)
        self.assertFalse(report['rebuilt'])
        self.assertEqual(first, second)
        self.assertIsNot(first, second)
        self.assertIsNot(first.inputs, second.inputs)
        self.assertIsNot(first.builder_inputs, second.builder_inputs)
        self.assertIsNot(first.inputs.packs[self.manifest['pack_id']],
                         second.inputs.packs[self.manifest['pack_id']])
        self.assertIs(first.entries, second.entries)
        self.assertIs(first.phrases, second.phrases)
        self.assertFalse(second.validations)
        held = cache._retained_catalog(second.builder_inputs, second.fingerprint)
        self.assertIsNone(held.inputs)
        self.assertIsNone(held.builder_inputs)
        self.assertIsNone(held.resource_reader)
        self.assertEqual(held.warnings, ())
        self.assertFalse(held.validations)
        with self.assertRaises(TypeError):
            held.validations['changed'] = None
        with self.assertRaises(TypeError):
            second.entries[0].record['search_terms'][0]['weight'] = 99

    def test_retained_model_uses_current_sources_when_disposable_sqlite_is_damaged(self):
        report, first = cache.refresh_runtime_catalog(self.settings, quiet=True)
        path = Path(report['cache_path'])
        before = path.stat()
        path.write_bytes(b'!' * before.st_size)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        with patch.object(cache, '_connect_readonly', side_effect=AssertionError('derived file became source')):
            second = cache.load_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(first, second)
        self.assertIsNot(first.inputs, second.inputs)
        repaired, third = cache.refresh_runtime_catalog(self.settings, quiet=True, force=True)
        self.assertTrue(repaired['rebuilt'])
        self.assertEqual(first, third)
        with closing(sqlite3.connect(path)) as connection:
            self.assertEqual(connection.execute('PRAGMA integrity_check').fetchone(), ('ok',))

    def test_forced_cache_refresh_replaces_the_retained_policy_result(self):
        first = cache.load_runtime_catalog(self.settings, quiet=True)
        original = cache.validate_pack_input

        def reject(inputs, **options):
            result = original(inputs, **options)
            result.issues.append(packs.PackIssue('error', 'synthetic-policy', 'Current forced policy rejects.'))
            return result

        with patch.object(cache, 'validate_pack_input', side_effect=reject) as validate:
            refreshed = cache.refresh_cache(self.settings, force=True)
        self.assertTrue(refreshed['rebuilt'])
        self.assertGreater(validate.call_count, 0)
        rejected = cache.load_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(rejected.entries, ())
        self.assertTrue(any(row['code'] == 'invalid-enabled-pack' for row in rejected.diagnostics))
        _, restored = cache.refresh_runtime_catalog(self.settings, quiet=True, force=True)
        self.assertEqual(self.label(first), 'Synthetic A')
        self.assertEqual(restored.entries, first.entries)
        self.assertIsNot(restored.entries, first.entries)

    def test_forced_publication_prevents_earlier_read_or_build_from_registering(self):
        validate = cache.validate_pack_input

        def reject(inputs, **options):
            result = validate(inputs, **options)
            result.issues.append(packs.PackIssue('error', 'synthetic-policy', 'New forced policy rejects.'))
            return result

        for acquisition in ('database-read', 'fresh-build'):
            with self.subTest(acquisition=acquisition):
                report, first = cache.refresh_runtime_catalog(self.settings, quiet=True, force=True)
                cache._CATALOG_STATE = ({}, 0)
                if acquisition == 'fresh-build':
                    Path(report['cache_path']).unlink()
                acquired, release = threading.Event(), threading.Event()
                remember = cache._remember_catalog
                result, errors = [], []

                def pause(builder, catalog, *args, **kwargs):
                    if threading.current_thread() is reader:
                        acquired.set()
                        if not release.wait(15):
                            raise AssertionError('catalog publication did not release the earlier reader')
                    return remember(builder, catalog, *args, **kwargs)

                def read():
                    try:
                        result.append(cache.load_runtime_catalog(self.settings, quiet=True))
                    except BaseException as error:
                        errors.append(error)

                reader = threading.Thread(target=read)
                with patch.object(cache, '_remember_catalog', side_effect=pause):
                    reader.start()
                    try:
                        self.assertTrue(acquired.wait(15), errors)
                        with patch.object(cache, 'validate_pack_input', side_effect=reject):
                            forced = cache.refresh_cache(self.settings, force=True)
                        self.assertTrue(forced['rebuilt'])
                    finally:
                        release.set()
                        reader.join(15)
                self.assertFalse(reader.is_alive())
                self.assertEqual(errors, [])
                self.assertEqual(self.label(result[0]), self.label(first))
                current = cache.load_runtime_catalog(self.settings, quiet=True)
                self.assertEqual(current.entries, ())
                self.assertTrue(any(row['code'] == 'invalid-enabled-pack' for row in current.diagnostics))

    def test_retained_diagnostics_render_the_receiving_runtime_and_quiet_policy(self):
        missing = '01a00396-052e-75c4-9734-9cc9fd12123a'
        state = {'enabled_packs': [self.manifest['pack_id'], missing]}
        packs.save_state(self.settings.state_file, state)
        first = cache.load_runtime_catalog(self.settings, quiet=True)
        alternate = replace(self.settings, state_file=self.base / 'other-state.json',
                            managed_root=self.base / 'other-managed')
        packs.save_state(alternate.state_file, state)
        output = io.StringIO()
        with patch.object(cache, '_REPORTED_WARNINGS', set()), redirect_stderr(output), \
                patch.object(cache, '_connect_readonly', side_effect=AssertionError('same derived model reopened')):
            second = cache.load_runtime_catalog(alternate, quiet=True)
            self.assertEqual(output.getvalue(), '')
            loud = cache.load_runtime_catalog(alternate)
        self.assertEqual(first.fingerprint, second.fingerprint)
        self.assertIs(first.entries, second.entries)
        self.assertIn(str(self.settings.state_file), '\n'.join(first.warnings))
        self.assertIn(str(alternate.state_file), '\n'.join(second.warnings))
        self.assertNotIn(str(self.settings.state_file), '\n'.join(second.warnings))
        self.assertIn(loud.warnings[0], output.getvalue())

    def test_catalog_models_do_not_cross_pack_or_builder_roots(self):
        first = cache.load_runtime_catalog(self.settings, quiet=True)
        other_root = self.base / 'other-pack'
        shutil.copytree(self.root, other_root)
        other = replace(self.settings, roots=(other_root,), cache_dir=self.base / 'other-cache')
        second = cache.load_runtime_catalog(other, quiet=True)
        self.assertNotEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(second.entries[0].source_root, other_root)
        self.assertEqual(second.resources['synthetic-policy'].path, other_root / 'resources/policy.json')
        elsewhere = replace(first.builder_inputs, root=self.base / 'other-builder')
        self.assertEqual(elsewhere.fingerprint, first.builder_inputs.fingerprint)
        self.assertIsNone(cache._retained_catalog(elsewhere, first.fingerprint))
        self.assertEqual(first.entries[0].source_root, self.root)

    def test_model_reuse_checks_same_size_and_mtime_schema_changes(self):
        source = cache.capture_builder_inputs(cache.ROOT)
        selected = 'schemas/pack-record-file.schema.json'
        path = self.base / 'schema.json'
        path.write_bytes(b'{"type":"object"}\n')

        def capture(_):
            return BuilderInputs(source.root, tuple(
                FileInput(item.path, path.read_bytes()) if item.path == selected else item
                for item in source.files))

        with patch.object(cache, 'capture_builder_inputs', side_effect=capture):
            first = cache.load_runtime_catalog(self.settings, quiet=True)
            metadata = path.stat()
            path.write_bytes(b'{"type":"string"}\n')
            os.utime(path, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
            self.assertEqual(path.stat().st_size, metadata.st_size)
            self.assertEqual(path.stat().st_mtime_ns, metadata.st_mtime_ns)
            second = cache.load_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(self.label(first), 'Synthetic A')
        self.assertNotEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(second.entries, ())

    def test_model_reuse_does_not_hide_a_new_pack_link(self):
        first = cache.load_runtime_catalog(self.settings, quiet=True)
        source = self.root / 'records/lighting.json'
        outside = self.base / 'redirected.json'
        source.rename(outside)
        try:
            source.symlink_to(outside)
        except OSError as error:
            self.skipTest('file links are unavailable: ' + str(error))
        with self.assertRaises(packs.PackError):
            cache.load_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(self.label(first), 'Synthetic A')

    def test_model_count_bound_evicts_old_values_without_mutating_live_owners(self):
        held = []
        with patch.object(cache, '_CATALOG_MAX_ENTRIES', 2):
            for label in ('A', 'B', 'C'):
                self.variant(label)
                held.append(cache.load_runtime_catalog(self.settings, quiet=True))
                self.assertLessEqual(len(cache._CATALOG_STATE[0]), 2)
        self.assertIsNone(cache._retained_catalog(held[0].builder_inputs, held[0].fingerprint))
        self.assertEqual([self.label(item) for item in held], ['Synthetic A', 'Synthetic B', 'Synthetic C'])
        entries, charged = cache._CATALOG_STATE
        self.assertEqual(charged, sum(row[1] for row in entries.values()))
        self.assertLessEqual(charged, cache._CATALOG_MAX_BYTES)

    def test_oversized_catalog_remains_usable_without_retention(self):
        with patch.object(cache, '_CATALOG_MAX_BYTES', 1):
            first = cache.load_runtime_catalog(self.settings, quiet=True)
            with patch.object(cache, '_read_runtime_catalog', wraps=cache._read_runtime_catalog) as read:
                second = cache.load_runtime_catalog(self.settings, quiet=True)
            read.assert_called_once()
            self.assertEqual(cache._CATALOG_STATE, ({}, 0))
        self.assertEqual(first, second)
        self.assertIsNot(first.entries, second.entries)

    def test_concurrent_readers_share_only_the_immutable_derived_model(self):
        first = cache.load_runtime_catalog(self.settings, quiet=True)
        with patch.object(cache, '_connect_readonly', side_effect=AssertionError('shared model reopened')):
            with ThreadPoolExecutor(max_workers=3) as pool:
                values = list(pool.map(lambda _: cache.load_runtime_catalog(self.settings, quiet=True), range(3)))
        self.assertEqual(len({id(item.inputs) for item in values}), 3)
        self.assertEqual(len({id(item.builder_inputs) for item in values}), 3)
        for item in values:
            self.assertEqual(item, first)
            self.assertIs(item.entries, first.entries)

    @unittest.skipUnless(hasattr(os, 'fork'), 'fork is unavailable on this platform')
    def test_forked_reader_replaces_a_lock_held_by_another_parent_thread(self):
        import select
        import signal

        first = cache.load_runtime_catalog(self.settings, quiet=True)
        original_lock = cache._CATALOG_LOCK
        held, release = threading.Event(), threading.Event()

        def hold():
            with original_lock:
                held.set()
                release.wait(15)

        owner = threading.Thread(target=hold)
        owner.start()
        read_end, write_end = os.pipe()
        process = None
        try:
            self.assertTrue(held.wait(10))
            process = os.fork()
            if process == 0:
                os.close(read_end)
                try:
                    empty = not cache._CATALOG_STATE[0]
                    independent_lock = cache._CATALOG_LOCK is not original_lock
                    value = cache.load_runtime_catalog(self.settings, quiet=True)
                    payload = {'empty': empty, 'independent_lock': independent_lock,
                               'label': self.label(value)}
                    os.write(write_end, json.dumps(payload).encode('utf-8'))
                    os._exit(0)
                except BaseException as error:
                    os.write(write_end, json.dumps({'error': repr(error)}).encode('utf-8'))
                    os._exit(1)
            os.close(write_end)
            write_end = None
            ready = select.select([read_end], [], [], 10)[0]
            if not ready:
                os.kill(process, signal.SIGKILL)
            _, status = os.waitpid(process, 0)
            process = None
            self.assertTrue(ready, 'child retained the parent registry lock')
            result = json.loads(os.read(read_end, 65536))
            self.assertEqual(status, 0, result)
            self.assertEqual(result, {'empty': True, 'independent_lock': True,
                                      'label': self.label(first)})
        finally:
            if process:
                os.kill(process, signal.SIGKILL)
                os.waitpid(process, 0)
            os.close(read_end)
            if write_end is not None:
                os.close(write_end)
            release.set()
            owner.join(15)
        self.assertFalse(owner.is_alive())

    def test_warm_cache_removed_before_open_reacquires_current_inputs(self):
        original, _ = cache.refresh_runtime_catalog(self.settings, quiet=True)
        refresh = cache._refresh_inputs
        removed = []

        def remove_before_open(*args, **kwargs):
            report, built, generation = refresh(*args, **kwargs)
            if not removed:
                self.assertIsNone(built)
                Path(report['cache_path']).unlink()
                self.variant('B')
                removed.append(report['fingerprint'])
            return report, built, generation

        with patch.object(cache, '_refresh_inputs', side_effect=remove_before_open):
            report, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(removed, [original['fingerprint']])
        self.assertTrue(report['rebuilt'])
        self.assertNotEqual(report['fingerprint'], original['fingerprint'])
        self.assertEqual(self.label(catalog), 'Synthetic B')
        self.assertEqual(catalog.fingerprint, report['fingerprint'])

    def test_release_gate_and_corpus_share_validation_within_one_fresh_read(self):
        self.settings.managed_root.mkdir()
        packs.save_state(self.settings.state_file, {
            'pack_roots': [str(self.root)], 'enabled_packs': [self.manifest['pack_id']],
        })
        opened, validated = Counter(), Counter()
        original_open, validate = Path.open, packs.validate_pack_input
        refresh = cache.refresh_runtime_catalog
        catalogs = []

        def record_open(path, *args, **kwargs):
            if self.root in path.parents:
                opened[path.relative_to(self.root).as_posix()] += 1
            return original_open(path, *args, **kwargs)

        def record_validation(inputs, **kwargs):
            validated[inputs.root] += 1
            return validate(inputs, **kwargs)

        def capture_catalog(*args, **kwargs):
            report, catalog = refresh(*args, **kwargs)
            catalogs.append(catalog)
            return report, catalog

        expected = set(self.files())
        with patch.object(Path, 'open', record_open), \
                patch.object(cache, 'validate_pack_input', side_effect=record_validation), \
                patch.object(packs, 'validate_pack_input', side_effect=record_validation), \
                patch.object(release_gate, 'refresh_runtime_catalog', side_effect=capture_catalog):
            report = release_gate.run_release_gate(
                self.root, state_file=self.settings.state_file,
                cache_dir=self.settings.cache_dir, managed_root=self.settings.managed_root,
            )
            records, errors, count = reference_corpus._pack_record_closure(self.root, catalog=catalogs[0])
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual((errors, count), ([], 1))
        self.assertEqual(records['synthetic-acquired-light'][2]['label'], 'Synthetic A')
        self.assertEqual(opened, Counter({name: 1 for name in expected}))
        self.assertEqual(validated, Counter({self.root: 1}))
        result = catalogs[0].validations[self.manifest['pack_id']]
        with self.assertRaises(AttributeError):
            result.lock_present = False
        with self.assertRaises(TypeError):
            result.records[0].record['label'] = 'Mutated'

        path = self.root / 'records/lighting.json'
        info = path.stat()
        raw = path.read_bytes()
        changed = raw.replace(b'Synthetic A', b'Synthetic B')
        self.assertEqual(len(raw), len(changed))
        path.write_bytes(changed)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        following = release_gate.run_release_gate(
            self.root, state_file=self.settings.state_file,
            cache_dir=self.settings.cache_dir, managed_root=self.settings.managed_root,
        )
        self.assertFalse(following['ok'])
        self.assertTrue(any('lock-file-mismatch' in error for error in following['errors']))

    def test_real_sparse_gate_reuses_catalog_and_independent_evaluation_reads_new_sources(self):
        sparse_name = 'sparse-discovery-evaluation'
        record_id = 'synthetic-acquired-light'
        self.manifest['content']['resource_bindings'].update({
            sparse_name: 'resources/sparse.json',
            'release-evaluation-contract': 'resources/release.json',
        })
        packs.atomic_write_json(self.root / 'resources/sparse.json', {
            'purpose': 'Synthetic acquired-catalog evaluation.', 'case_count': 1,
            'cases': [{'id': 'owned-search', 'mode': 'search', 'query': 'synthetic light A',
                       'kinds': ['module'], 'categories': ['lighting'], 'limit': 1,
                       'expected_top_ids': [record_id]}],
        })
        packs.atomic_write_json(self.root / 'resources/release.json', {
            'sparse_discovery': {'resource': sparse_name, 'expected_case_count': 1},
        })
        self.variant('A')
        self.settings.managed_root.mkdir()
        packs.save_state(self.settings.state_file, {
            'pack_roots': [str(self.root)], 'enabled_packs': [self.manifest['pack_id']],
        })
        acquired = Counter()
        read, refresh = packs.AcquiredFile.read, cache.refresh_runtime_catalog
        catalogs = []

        def record_read(path, relative):
            if self.root in path.parents:
                acquired[relative] += 1
            return read(path, relative)

        def capture_catalog(*args, **kwargs):
            report, catalog = refresh(*args, **kwargs)
            catalogs.append(catalog)
            return report, catalog

        expected = Counter({name: 1 for name in self.files()})
        with patch.object(packs.AcquiredFile, 'read', side_effect=record_read), \
                patch.object(release_gate, 'refresh_runtime_catalog', side_effect=capture_catalog):
            report = release_gate.run_release_gate(
                self.root, state_file=self.settings.state_file,
                cache_dir=self.settings.cache_dir, managed_root=self.settings.managed_root,
            )
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['executed_suite_count'], 1)
        self.assertTrue(report['suites']['sparse_discovery']['coverage_complete'])
        self.assertEqual(acquired, expected)

        source = self.root / 'records/lighting.json'
        raw = source.read_bytes()
        changed = raw.replace(record_id.encode(), b'synthetic-replaced-light')
        self.assertEqual(len(changed), len(raw))
        source.write_bytes(changed)
        packs.write_lock(self.root)
        catalog = catalogs[0]
        with runtime.using_pack_runtime(self.settings):
            with patch.object(packs.AcquiredFile, 'read', side_effect=AssertionError('supplied catalog was reacquired')):
                retained = sparse_discovery_eval.evaluate(catalog=catalog)
            self.assertTrue(retained['ok'], retained['failures'])
            self.assertEqual(retained['cases'][0]['observed']['result_ids'], [record_id])
            acquired.clear()
            with patch.object(packs.AcquiredFile, 'read', side_effect=record_read):
                fresh = sparse_discovery_eval.evaluate()
            self.assertFalse(fresh['ok'])
            self.assertTrue(fresh['coverage_complete'])
            self.assertEqual(fresh['missing_expected_ids'], {'owned-search': [record_id]})
            self.assertEqual(fresh['cases'][0]['observed']['result_ids'], ['synthetic-replaced-light'])
            self.assertEqual(acquired, expected)

    def test_warm_corpus_validation_uses_captured_pack_and_schema_inputs(self):
        source = cache.capture_builder_inputs(cache.ROOT)
        relative = 'schemas/pack-record-file.schema.json'
        changed = json.loads(source.read_bytes(relative))
        changed['not'] = {}
        strict = BuilderInputs(source.root, tuple(
            FileInput(item.path, json.dumps(changed).encode('utf-8')) if item.path == relative else item
            for item in source.files))
        with patch.object(cache, 'capture_builder_inputs', return_value=strict):
            cache.refresh_runtime_catalog(self.settings, quiet=True)
            report, strict_catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertFalse(report['rebuilt'])
        self.assertFalse(strict_catalog.validations)
        with patch.object(Path, 'open', side_effect=AssertionError('captured validation reopened a file')):
            strict_result = cache.validate_catalog_pack(strict_catalog, self.root)
        self.assertFalse(strict_result.valid)

        cache.refresh_runtime_catalog(self.settings, quiet=True)
        report, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertFalse(report['rebuilt'])
        self.assertFalse(catalog.validations)
        self.variant('B')
        with patch.object(Path, 'open', side_effect=AssertionError('corpus closure reopened a file')):
            records, errors, count = reference_corpus._pack_record_closure(self.root, catalog=catalog)
        self.assertEqual((errors, count), ([], 1))
        self.assertEqual(records['synthetic-acquired-light'][2]['label'], 'Synthetic A')
        fresh, errors, _ = reference_corpus._pack_record_closure(self.root, pack_roots=catalog.pack_roots)
        self.assertEqual(errors, [])
        self.assertEqual(fresh['synthetic-acquired-light'][2]['label'], 'Synthetic B')

    def test_corpus_closure_preserves_raw_dependency_record_ambiguity(self):
        dependency = self.base / 'dependency'
        dependency_manifest = packs.initialize_pack(dependency, name='Synthetic dependency', release='2026.11.07.1')
        shutil.copyfile(self.root / 'records/lighting.json', dependency / 'records/lighting.json')
        packs.write_lock(dependency)
        self.manifest['dependencies'] = [{'pack_id': dependency_manifest['pack_id']}]
        self.variant('A')
        packs.save_state(self.settings.state_file, {
            'pack_roots': [str(self.root), str(dependency)],
            'enabled_packs': [self.manifest['pack_id'], dependency_manifest['pack_id']],
        })
        _, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(len(catalog.entries), 1)
        with patch.object(Path, 'open', side_effect=AssertionError('built corpus closure reopened a file')):
            _, errors, count = reference_corpus._pack_record_closure(self.root, catalog=catalog)
        self.assertEqual(count, 2)
        self.assertTrue(any('ambiguous across packs' in error for error in errors), errors)

    def test_validation_and_derivation_need_no_live_pack_files(self):
        with schema_read_scope():
            inputs = packs.acquire_runtime_inputs(self.settings)
            builder = cache.capture_builder_inputs(cache.ROOT).fingerprint
            fingerprint = cache._expected_fingerprint(inputs.snapshot, builder=builder)
            shutil.rmtree(self.root)
            built = cache._derive_catalog(inputs, fingerprint, builder)
        self.assertEqual(built.records[0][1].record['label'], 'Synthetic A')
        self.assertEqual(built.resources[0].relative_path, 'resources/policy.json')
        database = self.base / 'independent.sqlite3'
        with patch.object(packs, 'acquire_runtime_inputs', side_effect=AssertionError('writer acquired source')):
            cache._create_database(database, built)
        with closing(sqlite3.connect(database)) as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM records').fetchone()[0], 1)

    def test_new_read_detects_same_size_and_mtime_content_drift(self):
        first, _ = cache.refresh_runtime_catalog(self.settings, quiet=True)
        path = self.root / 'records/lighting.json'
        info = path.stat()
        raw = path.read_bytes()
        changed = raw.replace(b'Synthetic A', b'Synthetic B')
        self.assertEqual(len(raw), len(changed))
        path.write_bytes(changed)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        second, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertNotEqual(first['fingerprint'], second['fingerprint'])
        self.assertEqual(catalog.entries, ())
        self.assertTrue(any(row['code'] == 'invalid-enabled-pack' for row in catalog.diagnostics))

    def test_acquired_values_and_runtime_catalog_are_isolated(self):
        inputs = packs.acquire_runtime_inputs(self.settings)
        pack = inputs.packs[self.manifest['pack_id']]
        self.assertIs(pack.parameter_document('./resources/policy.json'), pack.json('resources/policy.json'))
        with self.assertRaises(ValueError):
            pack.parameter_document('../policy.json')
        with self.assertRaises(TypeError):
            inputs.state['enabled_packs'].clear()
        with self.assertRaises(TypeError):
            pack.json('records/lighting.json')['records'][0]['label'] = 'Mutated'
        with self.assertRaises(TypeError):
            inputs.discovered[self.manifest['pack_id']].manifest['content']['record_globs'].append('other/*')
        _, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        with self.assertRaises(TypeError):
            catalog.entries[0].record['label'] = 'Mutated'
        other_root = self.base / 'other-pack'
        shutil.copytree(self.root, other_root)
        other = replace(self.settings, roots=(other_root,), cache_dir=self.base / 'other-cache')
        other_catalog = cache.load_runtime_catalog(other, quiet=True)
        self.assertNotEqual(catalog.fingerprint, other_catalog.fingerprint)
        self.assertEqual(self.label(other_catalog), 'Synthetic A')

    def test_disabled_pack_only_contributes_its_manifest(self):
        other = self.base / 'disabled-pack'
        disabled = packs.initialize_pack(other, name='Synthetic disabled source', release='2026.11.07.1')
        (other / 'records/unreadable.json').write_text('{', encoding='utf-8')
        settings = replace(self.settings, roots=(self.root, other))
        packs.save_state(settings.state_file, {'enabled_packs': [self.manifest['pack_id']],
                                              'disabled_packs': [disabled['pack_id']]})
        original_open = Path.open
        opened = []

        def reject_disabled_content(path, *args, **kwargs):
            if other in path.parents:
                opened.append(path.relative_to(other).as_posix())
                self.assertEqual(path, other / 'pack.json')
            return original_open(path, *args, **kwargs)

        with patch.object(Path, 'open', reject_disabled_content):
            catalog = cache.load_runtime_catalog(settings, quiet=True)
        self.assertEqual(opened, ['pack.json'])
        self.assertEqual(self.label(catalog), 'Synthetic A')

    def test_fixed_inputs_use_catalog_inputs_after_live_source_changes(self):
        catalog = cache.load_runtime_catalog(self.settings, quiet=True)
        original = self.files()
        self.variant('B')
        payload, files = self.fixed(catalog, records=['synthetic-acquired-light'], resources=['synthetic-policy'])
        self.assertEqual([entry['record']['label'] for entry in payload['entries']], ['Synthetic A'])
        self.assertEqual(set(payload['resources']), {'synthetic-policy'})
        pack = self.manifest['pack_id']
        self.assertEqual(set(files), {(pack, 'pack.json'), (pack, 'records/lighting.json'), (pack, 'resources/policy.json')})
        for (_, relative), raw in files.items():
            self.assertEqual(raw, original[relative])
        self.assertEqual(self.label(cache.load_runtime_catalog(self.settings, quiet=True)), 'Synthetic B')

    def test_pack_globs_have_portable_segment_semantics(self):
        (self.root / 'resources/empty').mkdir()
        (self.root / 'resources/nested').mkdir()
        (self.root / 'resources/nested/fixture.json').write_text('{}', encoding='utf-8')
        inputs = packs.PackInput.read(self.root)
        lighting = ['records/lighting.json']
        resources = ['resources/nested/fixture.json', 'resources/policy.json']
        examples = {
            'records/*.json': lighting, 'records/**/*.json': lighting,
            '**/*.json': ['pack.json', 'pack.lock.json', *lighting, *resources],
            'resources/**/*': resources, 'resources/**': [], '**': [], 'resources/': [],
            'records/[al]*.json': lighting, 'missing/*': [], 'RECORDS/*.json': [],
        }
        for pattern, expected in examples.items():
            with self.subTest(pattern=pattern):
                actual, issues = inputs.expand([pattern])
                self.assertEqual([path.relative_to(self.root).as_posix() for path in actual], expected)
                self.assertEqual([issue.code for issue in issues],
                                 ['empty-glob'] if pattern in {'missing/*', 'RECORDS/*.json'} else [])
                self.assertEqual(packs._expand_globs(self.root, [pattern]), (actual, issues))
        for pattern in ('records/**name.json', '../*', '/records/*'):
            with self.subTest(pattern=pattern):
                actual, issues = inputs.expand([pattern])
                self.assertEqual(actual, [])
                self.assertEqual([issue.code for issue in issues], ['unsafe-glob'])

    def test_empty_directory_changes_invalidate_derived_glob_diagnostics(self):
        self.manifest['content']['resource_globs'].append('resources/empty/')
        packs.atomic_write_json(self.root / 'pack.json', self.manifest)
        packs.write_lock(self.root)
        first, before = cache.refresh_runtime_catalog(self.settings, quiet=True)

        def empty_globs(catalog):
            return [row for row in catalog.pack_reports[self.manifest['pack_id']]['warnings']
                    if row['code'] == 'empty-glob']

        self.assertEqual(len(empty_globs(before)), 1)
        (self.root / 'resources/empty').mkdir()
        second, after = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertTrue(second['rebuilt'])
        self.assertNotEqual(first['fingerprint'], second['fingerprint'])
        self.assertEqual(empty_globs(after), [])
        forced, checked = cache.refresh_runtime_catalog(self.settings, quiet=True, force=True)
        self.assertEqual(second['fingerprint'], forced['fingerprint'])
        self.assertEqual(after.pack_reports, checked.pack_reports)

    def binary_catalog(self):
        self.manifest['content']['resource_bindings']['synthetic-binary'] = 'resources/blob.bin'
        packs.atomic_write_json(self.root / 'pack.json', self.manifest)
        raw = b'\xff\x00synthetic acquired binary'
        (self.root / 'resources/blob.bin').write_bytes(raw)
        packs.write_lock(self.root)
        return cache.load_runtime_catalog(self.settings, quiet=True), raw

    def test_binary_capture_verifies_content_at_its_explicit_read_boundary(self):
        catalog, original = self.binary_catalog()
        _, files = self.fixed(catalog, resources=['synthetic-binary'])
        self.assertEqual(files[(self.manifest['pack_id'], 'resources/blob.bin')], original)
        (self.root / 'resources/blob.bin').write_bytes(b'\xffchanged')
        with self.assertRaises(runtime_snapshot.ProductionError) as caught:
            self.fixed(catalog, resources=['synthetic-binary'])
        self.assertEqual(caught.exception.diagnostic.code, 'PACK_CONTENT_MISMATCH')

    def test_binary_capture_rejects_file_and_directory_links_introduced_after_acquisition(self):
        catalog, original = self.binary_catalog()
        blob = self.root / 'resources/blob.bin'
        outside = self.base / 'outside.bin'
        outside.write_bytes(original)
        blob.unlink()
        try:
            blob.symlink_to(outside)
        except (OSError, NotImplementedError) as exc:
            self.skipTest('symbolic links are unavailable: ' + str(exc))
        with self.assertRaises(runtime_snapshot.ProductionError):
            self.fixed(catalog, resources=['synthetic-binary'])
        blob.unlink()
        blob.write_bytes(original)
        resources = self.root / 'resources'
        moved = self.base / 'moved-resources'
        resources.rename(moved)
        resources.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(runtime_snapshot.ProductionError):
            self.fixed(catalog, resources=['synthetic-binary'])

    def test_inventory_refuses_a_missing_pack_root(self):
        with self.assertRaises(packs.PackError):
            packs.inventory_rows(self.base / 'missing-pack')

    def test_explicit_state_created_at_read_is_not_replaced_by_first_use_selection(self):
        settings = replace(self.settings, initialize_all_discovered=True)
        settings.state_file.unlink()
        read = Path.read_text
        reads = []

        def create_before_read(path, *args, **kwargs):
            if path == settings.state_file:
                reads.append(path)
                packs.atomic_write_json(path, {'pack_roots': [], 'enabled_packs': [],
                                              'disabled_packs': [self.manifest['pack_id']]})
            return read(path, *args, **kwargs)

        with patch.object(Path, 'read_text', create_before_read):
            inputs = packs.acquire_runtime_inputs(settings)
        self.assertEqual(reads, [settings.state_file])
        self.assertEqual(inputs.state['enabled_packs'], [])
        self.assertEqual(inputs.selected, ())

    def test_schema_evaluation_consumes_the_bytes_named_by_the_builder_fingerprint(self):
        source = cache.capture_builder_inputs(cache.ROOT)
        relative = 'schemas/pack-record-file.schema.json'
        changed = json.loads(source.read_bytes(relative))
        changed['not'] = {}
        strict = BuilderInputs(source.root, tuple(
            FileInput(item.path, json.dumps(changed).encode('utf-8')) if item.path == relative else item
            for item in source.files))
        with patch.object(cache, 'capture_builder_inputs', return_value=strict):
            rejected, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertEqual(catalog.entries, ())
        self.assertTrue(any(row['code'] == 'invalid-enabled-pack' for row in catalog.diagnostics))
        accepted, catalog = cache.refresh_runtime_catalog(self.settings, quiet=True)
        self.assertNotEqual(rejected['fingerprint'], accepted['fingerprint'])
        self.assertEqual(self.label(catalog), 'Synthetic A')


class CatalogDerivationTests(unittest.TestCase):
    def test_profile_completeness_observes_all_aliases(self):
        class InvalidAlias:
            def __str__(self):
                raise ValueError('invalid later alias')

        profile = {'aliases': ['first light', 'second light', 'third light', InvalidAlias()],
                   'outcome_summary': 'Synthetic outcome', 'discovery_group': 'synthetic',
                   'facets': {'lighting': ['soft']}, 'anchor_signature': {}}
        with self.assertRaisesRegex(ValueError, 'invalid later alias'):
            cache._runtime_profile_is_complete(profile)
        profile['aliases'] = ['grey pelt', 'gray fur', 'third light']
        self.assertFalse(cache._runtime_profile_is_complete(profile))
        profile['aliases'].append('fourth light')
        self.assertTrue(cache._runtime_profile_is_complete(profile))

    def test_retained_size_counts_shared_owned_containers_once(self):
        key = 'synthetic nested values'
        text = 'unique retained payload'
        number = 34567
        shared = cache.freeze({key: [text, number]})
        graph = (shared, shared)
        objects = (graph, shared, key, shared[key], text, number)
        seen = set()
        self.assertEqual(cache._catalog_size(graph, seen), sum(sys.getsizeof(item) for item in objects))
        self.assertEqual(seen, {id(item) for item in objects})
        self.assertEqual(cache._catalog_size(graph, seen), 0)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
