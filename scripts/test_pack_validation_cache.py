"""Acquired pack validation retains exact content and independent report owners."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
import mimetypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import MappingProxyType
import unittest
from unittest.mock import patch

from builder_inputs import BuilderInputs, FileInput, capture
import pack_manager as packs
import pack_validation_cache as memo
import resource_policy
import state_protocol


class AcquiredPackValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builder = capture(packs.ROOT)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / 'pack'
        self.enterContext(patch.object(memo, '_STATE', ({}, 0)))
        self.manifest = packs.initialize_pack(self.root, name='Synthetic validation owner', release='2026.11.07.1')
        self.manifest['content']['resource_globs'] = ['resources/**/*']
        self.manifest['content']['resource_bindings'] = {'synthetic-policy': 'resources/policy.json'}
        packs.atomic_write_json(self.root / 'pack.json', self.manifest)
        packs.atomic_write_json(self.root / 'records/light.json', {
            'kind': 'module', 'category': 'lighting', 'records': [{
                'id': 'synthetic-validation-light', 'label': 'Synthetic A',
                'curation_status': 'vocabulary', 'category': 'lighting',
                'prompt': 'Controlled synthetic light.', 'domains': ['shared'], 'tags': ['synthetic'],
                'search_terms': [{'phrase': 'synthetic light', 'facet': 'lighting',
                                 'weight': 1, 'source': 'author'}]}]})
        packs.atomic_write_json(self.root / 'resources/policy.json', {'synthetic': True})
        packs.write_lock(self.root)

    def acquired(self):
        return packs.PackInput.read(self.root)

    def validate(self, inputs=None, **options):
        return memo.validate_acquired_pack(inputs or self.acquired(), self.builder, **options)

    def codes(self, report):
        return {issue.code for issue in report.issues}

    def test_same_acquired_bytes_reuse_immutable_values_and_own_report_containers(self):
        first = self.validate()
        second = self.validate()
        self.assertTrue(first.valid, first.to_dict())
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertIs(first.manifest, second.manifest)
        self.assertIs(first.records[0].record, second.records[0].record)
        self.assertIsNot(first.records, second.records)
        first.records.clear()
        first.resource_files.clear()
        first.resource_bindings.clear()
        first.issues.append(packs.PackIssue('error', 'private-report', 'Only this caller.'))
        self.assertTrue(second.valid)
        self.assertEqual(len(second.records), 1)
        self.assertEqual(second.resource_bindings, {'synthetic-policy': 'resources/policy.json'})
        with self.assertRaises(TypeError):
            second.records[0].record['label'] = 'Changed shared value'
        self.assertTrue(self.validate().valid)

    def test_same_size_same_mtime_edit_revalidates_invalid_content_and_its_repair(self):
        before = self.validate()
        path = self.root / 'records/light.json'
        metadata = path.stat()
        raw = path.read_bytes()
        changed = raw.replace(b'Synthetic A', b'Synthetic B')
        self.assertNotEqual(raw, changed)
        self.assertEqual(len(raw), len(changed))
        path.write_bytes(changed)
        os.utime(path, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
        self.assertEqual(path.stat().st_mtime_ns, metadata.st_mtime_ns)
        invalid = self.validate()
        repeated = self.validate()
        self.assertFalse(invalid.valid)
        self.assertIn('lock-file-mismatch', self.codes(invalid))
        self.assertEqual(invalid.records[0].record['label'], 'Synthetic B')
        self.assertIs(invalid.manifest, repeated.manifest)
        self.assertEqual(before.records[0].record['label'], 'Synthetic A')
        packs.write_lock(self.root)
        repaired = self.validate()
        self.assertTrue(repaired.valid, repaired.to_dict())
        self.assertEqual(repaired.records[0].record['label'], 'Synthetic B')

    def test_same_size_same_mtime_schema_bytes_change_the_captured_validator(self):
        selected = 'schemas/pack-record-file.schema.json'
        path = self.base / 'acquired-schema.json'
        def source():
            # The supplied schema source owns this acquired edition at its
            # installation-relative name; no installed schema is modified.
            files = tuple(FileInput(item.path, path.read_bytes()) if item.path == selected else item
                          for item in self.builder.files)
            return BuilderInputs(self.builder.root, files)
        path.write_bytes(b'{"type":"object"}\n')
        initial = source()
        first = memo.validate_acquired_pack(self.acquired(), initial)
        self.assertTrue(first.valid, first.to_dict())
        metadata = path.stat()
        path.write_bytes(b'{"type":"string"}\n')
        os.utime(path, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
        self.assertEqual(path.stat().st_size, metadata.st_size)
        self.assertEqual(path.stat().st_mtime_ns, metadata.st_mtime_ns)
        revised = source()
        self.assertNotEqual(initial.fingerprint, revised.fingerprint)
        second = memo.validate_acquired_pack(self.acquired(), revised)
        self.assertFalse(second.valid)
        self.assertIn('schema', self.codes(second))
        self.assertTrue(memo.validate_acquired_pack(self.acquired(), initial).valid)

    def test_captured_edition_survives_later_edits_without_filesystem_reads(self):
        acquired = self.acquired()
        path = self.root / 'records/light.json'
        path.write_bytes(path.read_bytes().replace(b'Synthetic A', b'Synthetic B'))
        with patch.object(Path, 'open', side_effect=AssertionError('uncaptured file read')):
            old = self.validate(acquired)
        self.assertTrue(old.valid, old.to_dict())
        self.assertEqual(old.records[0].record['label'], 'Synthetic A')
        self.assertFalse(self.validate().valid)

    def test_mutable_input_memo_and_mappings_cannot_poison_a_retained_result(self):
        acquired = self.acquired()
        files, nodes, issues = dict(acquired.files), dict(acquired.nodes), []
        borrowed = replace(acquired, files=files, nodes=nodes, issues=issues)
        borrowed._documents['pack.json'] = {'unrelated': 'mutable caller value'}
        first = self.validate(borrowed)
        self.assertTrue(first.valid)
        self.assertEqual(first.pack_id, self.manifest['pack_id'])
        nodes['empty-current-directory'] = 'directory'
        changed_nodes = self.validate(borrowed)
        self.assertIsNot(first.manifest, changed_nodes.manifest)
        issues.append(packs.PackIssue('error', 'captured-link', 'Current acquired issue.', 'redirect'))
        damaged = self.validate(borrowed)
        self.assertIn('captured-link', self.codes(damaged))
        files.pop('records/light.json')
        nodes.pop('records/light.json')
        removed = self.validate(borrowed)
        self.assertEqual(removed.records, [])
        self.assertEqual(len(first.records), 1)
        self.assertTrue(first.valid)

    def test_root_existence_and_diagnostic_paths_are_distinct(self):
        first = self.validate()
        missing = packs.PackInput.read(self.base / 'missing')
        absent = self.validate(missing)
        self.assertIn('missing-pack-root', self.codes(absent))
        self.assertEqual(absent.root, self.base / 'missing')
        self.assertTrue(first.valid)
        shifted = replace(self.acquired(), root=self.base / 'another-owner',
                          issues=(packs.PackIssue('error', 'owned-issue', 'A captured issue.'),))
        other = self.validate(shifted)
        self.assertEqual(other.root, shifted.root)
        self.assertIn('owned-issue', self.codes(other))
        self.assertNotEqual(first.root, other.root)

    def test_lock_flags_and_captured_commons_policy_never_share_a_result(self):
        (self.root / 'pack.lock.json').unlink()
        regular = self.acquired()
        self.assertTrue(self.validate(regular).valid)
        self.assertIn('missing-lock', self.codes(self.validate(regular, require_lock=True)))
        self.manifest['pack_id'] = packs.COMMONS_PACK_ID
        packs.atomic_write_json(self.root / 'pack.json', self.manifest)
        same_id = self.acquired()
        self.assertFalse(same_id.commons)
        self.assertIn('missing-lock', self.codes(self.validate(same_id, require_lock=True)))
        captured_core = replace(same_id, commons=True)
        self.assertTrue(self.validate(captured_core, require_lock=True).valid)
        self.assertIn('missing-lock', self.codes(self.validate(same_id, require_lock=True)))
        packs.write_lock(self.root)
        path = self.root / 'resources/policy.json'
        path.write_bytes(b'{"synthetic":false}\n')
        self.assertFalse(self.validate(verify_lock=True).valid)
        self.assertTrue(self.validate(verify_lock=False).valid)

    def test_mime_policy_is_captured_before_reusing_a_validation(self):
        first = self.validate()
        self.assertTrue(first.valid)
        with patch.dict(mimetypes.types_map, {'.json': 'application/x-synthetic-validation'}):
            self.assertEqual(packs._media_type(Path('item.json')), 'application/x-synthetic-validation')
            changed = self.validate()
            self.assertFalse(changed.valid)
            self.assertIn('lock-file-mismatch', self.codes(changed))
        self.assertTrue(self.validate().valid)

    def test_replaced_resource_validator_observes_each_external_change(self):
        self.assertTrue(self.validate().valid)
        external = self.base / 'external-policy.txt'
        external.write_text('First external condition.', encoding='utf-8')
        def selected(value):
            return [external.read_text(encoding='utf-8')]
        with patch.dict(resource_policy.KNOWN_RESOURCE_VALIDATORS, {'synthetic-policy': selected}):
            first = self.validate()
            external.write_text('Later external condition.', encoding='utf-8')
            second = self.validate()
        self.assertTrue(any('First external condition.' in issue.message for issue in first.issues))
        self.assertTrue(any('Later external condition.' in issue.message for issue in second.issues))
        self.assertTrue(self.validate().valid)

    def test_absent_builder_and_replaced_validator_keep_ordinary_execution(self):
        acquired = self.acquired()
        self.validate(acquired)
        calls = []
        def observed(inputs, **options):
            calls.append(inputs)
            return packs.validate_pack_input(inputs, **options)
        for builder in (None, self.builder):
            memo.validate_acquired_pack(acquired, builder, validator=observed)
            memo.validate_acquired_pack(acquired, builder, validator=observed)
        self.assertEqual(calls, [acquired] * 4)

    def test_replaced_schema_owner_method_is_observed_after_an_existing_hit(self):
        self.assertTrue(self.validate().valid)
        with patch.object(state_protocol.SchemaDocuments, 'validate', return_value=['Current replacement rejects.']) as changed:
            first = self.validate()
            calls = changed.call_count
            second = self.validate()
            self.assertGreater(changed.call_count, calls)
        self.assertFalse(first.valid)
        self.assertFalse(second.valid)
        self.assertTrue(any('Current replacement rejects.' in issue.message for issue in second.issues))
        self.assertTrue(self.validate().valid)

    def test_replaced_builder_accessor_cannot_inherit_a_prior_schema_success(self):
        self.assertTrue(self.validate().valid)
        read_bytes = BuilderInputs.read_bytes
        selected = 'pack-record-file.schema.json'
        def read(source, path):
            return b'{"type":"string"}' if Path(path).name == selected else read_bytes(source, path)
        with patch.object(BuilderInputs, 'read_bytes', read):
            self.assertFalse(self.validate().valid)
            self.assertFalse(self.validate().valid)
        self.assertTrue(self.validate().valid)

    def test_runtime_import_binds_policy_before_the_first_patched_derivation(self):
        command = '''
import sys
import pack_cache
assert 'pack_validation_cache' in sys.modules
import pack_validation_cache as memo
import pack_manager as packs
import state_protocol
from builder_inputs import capture
from unittest.mock import patch
source = capture(packs.ROOT)
inputs = packs.PackInput.read(packs.ROOT / 'packs/commons')
assert not memo._STATE[0]
with patch.object(state_protocol.SchemaDocuments, 'validate', return_value=['Current owner replacement.']):
    assert not memo.validate_acquired_pack(inputs, source).valid
    assert not memo._STATE[0]
assert memo.validate_acquired_pack(inputs, source).valid
assert memo._STATE[0]
'''
        completed = subprocess.run([sys.executable, '-c', command], cwd=Path(__file__).parent,
                                   capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_force_renews_one_result_and_entry_and_byte_bounds_allow_cold_revalidation(self):
        acquired = self.acquired()
        first = self.validate(acquired)
        forced = self.validate(acquired, force=True)
        self.assertEqual(first.to_dict(), forced.to_dict())
        self.assertIsNot(first.manifest, forced.manifest)
        self.assertIs(self.validate(acquired).manifest, forced.manifest)
        with patch.object(memo, '_MAX_ENTRIES', 1):
            missing = packs.PackInput.read(self.base / 'missing')
            self.validate(missing)
            again = self.validate(acquired)
            self.assertIsNot(again.manifest, forced.manifest)
            self.assertLessEqual(len(memo._STATE[0]), 1)
        with patch.object(memo, '_STATE', ({}, 0)), patch.object(memo, '_MAX_BYTES', 1):
            self.assertTrue(self.validate(acquired).valid)
            self.assertEqual(memo._STATE, ({}, 0))

    def test_memory_charge_includes_immutable_containers_and_dataclass_attributes(self):
        text = 'A retained synthetic payload.' * 300
        frozen = memo.owned_json.freeze({'children': [text]})
        proxy = MappingProxyType({'owned': frozen})
        self.assertGreaterEqual(memo._size(proxy, set()),
                                sys.getsizeof(proxy) + sys.getsizeof(dict(proxy)) +
                                sys.getsizeof(frozen) + sys.getsizeof(frozen['children']) +
                                sys.getsizeof(text))
        acquired = next(item for item in self.acquired().files.values() if item.text)
        self.assertGreaterEqual(memo._size(acquired, set()),
                                sys.getsizeof(acquired) + sys.getsizeof(vars(acquired)) +
                                sys.getsizeof(acquired.text))

    def test_concurrent_producers_return_complete_independent_results(self):
        acquired = self.acquired()
        barrier = threading.Barrier(4)
        def validate(index):
            barrier.wait(timeout=10)
            return self.validate(acquired)
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(validate, range(4)))
        self.assertTrue(all(result.valid for result in results))
        self.assertEqual([result.to_dict() for result in results], [results[0].to_dict()] * 4)
        results[0].records.clear()
        self.assertTrue(all(len(result.records) == 1 for result in results[1:]))
        self.assertLessEqual(memo._STATE[1], memo._MAX_BYTES)
        self.assertTrue(self.validate(acquired).valid)


class PackInputTraversalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / 'pack'
        self.root.mkdir()

    def test_acquisition_preserves_relative_order_empty_directories_and_current_bytes(self):
        contents = {
            'records/a/item.json': b'{"label":"first"}',
            'records/a.json': b'{"label":"second"}',
            'records/Z.json': b'{"label":"third"}',
            'resources/policy.txt': 'A synthetic policy: \u89d2'.encode('utf-8'),
        }
        for relative, raw in contents.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        (self.root / 'resources/empty').mkdir()
        acquired = packs.PackInput.read(self.root)
        self.assertEqual(list(acquired.files), sorted(contents))
        self.assertEqual({name: item.bytes_for_capture(lambda _: self.fail('text was reopened'))
                          for name, item in acquired.files.items()}, contents)
        self.assertEqual({name for name, kind in acquired.nodes.items() if kind == 'directory'},
                         {'records', 'records/a', 'resources', 'resources/empty'})

        changed = self.root / 'records/a.json'
        metadata = changed.stat()
        changed.write_bytes(contents['records/a.json'].replace(b'second', b'fourth'))
        os.utime(changed, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
        (self.root / 'records/Z.json').unlink()
        (self.root / 'resources/empty').rmdir()
        (self.root / 'records/new.json').write_bytes(b'{}')
        current = packs.PackInput.read(self.root)
        self.assertNotEqual(current.files['records/a.json'].sha256,
                            acquired.files['records/a.json'].sha256)
        self.assertNotIn('records/Z.json', current.files)
        self.assertNotIn('resources/empty', current.nodes)
        self.assertIn('records/new.json', current.files)
        self.assertEqual(acquired.files['records/a.json'].text, contents['records/a.json'].decode('utf-8'))

    def test_file_directory_and_broken_links_are_reported_without_acquiring_targets(self):
        outside = self.base / 'outside'
        outside.mkdir()
        (outside / 'original.txt').write_text('Outside source.', encoding='utf-8')
        try:
            (self.root / 'directory-link').symlink_to(outside, target_is_directory=True)
            (self.root / 'file-link').symlink_to(outside / 'original.txt')
            (self.root / 'missing-link').symlink_to(outside / 'missing.txt')
        except OSError as exc:
            self.skipTest('symbolic links are unavailable: ' + str(exc))
        acquired = packs.PackInput.read(self.root)
        self.assertEqual(acquired.files, {})
        self.assertEqual(dict(acquired.nodes), {name: 'link' for name in
                         ('directory-link', 'file-link', 'missing-link')})
        self.assertEqual([(issue.code, issue.path) for issue in acquired.issues],
                         [('symbolic-link', name) for name in
                          ('directory-link', 'file-link', 'missing-link')])

    def test_link_inserted_after_enumeration_is_rechecked_before_acquisition(self):
        nested = self.root / 'a'
        nested.mkdir()
        (nested / 'inside.txt').write_text('Inside source.', encoding='utf-8')
        later = self.root / 'z.txt'
        later.write_text('Original source.', encoding='utf-8')
        outside = self.base / 'outside.txt'
        outside.write_text('Outside source.', encoding='utf-8')
        probe = self.base / 'probe-link'
        try:
            probe.symlink_to(outside)
        except OSError as exc:
            self.skipTest('symbolic links are unavailable: ' + str(exc))
        probe.unlink()
        scandir = os.scandir

        @contextmanager
        def interleaved(directory):
            if Path(directory) == nested:
                later.unlink()
                later.symlink_to(outside)
            with scandir(directory) as entries:
                children = list(entries)
            for entry in children:
                entry.stat(follow_symlinks=False)
            yield iter(children)

        with patch.object(packs.os, 'scandir', interleaved):
            acquired = packs.PackInput.read(self.root)
        self.assertEqual(list(acquired.files), ['a/inside.txt'])
        self.assertEqual(acquired.nodes['z.txt'], 'link')
        self.assertEqual([(issue.code, issue.path) for issue in acquired.issues],
                         [('symbolic-link', 'z.txt')])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
