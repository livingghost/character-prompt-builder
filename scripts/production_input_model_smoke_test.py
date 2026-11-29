#!/usr/bin/env python3
"""Build real local input contracts with an explicitly synthetic model interface."""
import production_fixtures as authoring_fixtures
import copy
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

import execution_contract as c
from input_evidence import InputEvidence
import production_inputs as inputs
import production_input_adapters as adapters
import production_case_fixtures as fixtures
import production_execution as execution
import tempfile
import request_validation


def model_input_case(base):
    case, metadata = fixtures.prepared_package_case(base)
    root = case['root']; spec = metadata['spec']
    package = execution.compiled(root, metadata['run'])[4]
    reading = c.load(root / spec['route_reading'])
    fixtures.write(root / 'production-spec.json', package['production_spec'])
    fixtures.write(root / 'prepared-references.json', package['prepared_reference_set'])
    validation = package['request_validation']
    visual = copy.deepcopy(package['visual_continuity'])
    visual['basis'].pop('sha256')
    visual.update(production_spec='production-spec.json', prepared_reference_set='prepared-references.json')
    drafted = authoring_fixtures.authoring_inputs(root, 'task.json', 'editor')
    choices = drafted['choices']
    choices.update(reading={'reading_key': reading['reading_key']}, visual=visual,
        validation={'mode': validation['mode'], 'contract': validation['contract']['path'],
            'evidence': validation['evidence']['path'], 'execution_policy': validation['execution_policy']['path']})
    fixtures.write(root / drafted['choices_file'], choices)
    return case, {**metadata, 'choice_path': drafted['choices_file'], 'choices': choices,
                  'target': validation['target']}


class ModelInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._model_template = fixtures.CaseTemplate.for_class(cls, model_input_case)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.case, metadata = fixtures.CaseTemplate.for_test(self, self.base, model_input_case, self._model_template)
        self.root = self.case['root']; self.spec = metadata['spec']; self.run = metadata['run']
        self.data = execution.compiled(self.root, self.run)
        self.package = self.data[4]; self.package_path = self.data[0] / 'package.json'
        self.composition = self.package['composition_prompt']; self.decision_file = None
        self.assertEqual(self.spec['route'], 'generation')
        self.assertEqual(self.spec['artifact'], 'image')
        self.choice_path = metadata['choice_path']; self.choices = metadata['choices']; self.target = metadata['target']

    def write(self, path, value):
        (self.root / path).write_bytes(c.encoded(value))

    def build(self):
        self.write(self.choice_path, self.choices)
        return inputs.build_inputs(self.root, None, self.choice_path, 'built')

    @fixtures.cold_case
    def test_visual_and_validation_are_built_from_selected_evidence(self):
        result = self.build()
        self.assertTrue(result['ok'])
        visual = c.load(self.root / result['inputs']['visual-continuity']['path'])
        validation = c.load(self.root / result['inputs']['request-validation']['path'])
        self.assertEqual(visual, self.package['visual_continuity'])
        self.assertEqual(validation, self.package['request_validation'])
        self.assertNotIn('source_sha256', str(self.choices['visual']))
        self.assertNotIn('service_execution_sha256', self.choices['validation'])
        snapshot = c.load(self.root / result['inputs']['input-snapshots']['path'])
        request_validation.require(validation, InputEvidence(None, snapshots=snapshot, live=False))

    def test_preserves_an_explicit_undecided_single_subject(self):
        subject = next(iter(self.choices['visual']['subjects'].values()))
        subject['continuity'] = 'undecided'
        subject['character_id'] = None
        result = self.build()
        visual = c.load(self.root / result['inputs']['visual-continuity']['path'])
        actual = next(iter(visual['subjects'].values()))
        self.assertEqual(actual['continuity'], 'undecided')
        self.assertIsNone(actual['character_id'])

    def refused(self, message):
        """The build stops before publication and returns the continuity problem with its repair."""
        result = self.build()
        self.assertFalse(result['ok'])
        self.assertEqual(result['state'], 'draft')
        [entry] = result['unresolved']
        self.assertEqual((entry['code'], entry['phase']), ('INPUT_CONSISTENCY_ERROR', 'visual-continuity'))
        self.assertIn(message, entry['message'])
        self.assertIn('visual in editable choices', entry['required_action'])
        self.assertFalse((self.root / 'built').exists())

    def test_an_unselected_subject_is_not_inferred(self):
        self.choices['visual']['subjects'] = {}
        self.refused('continuity subjects must match production subjects exactly')

    def test_no_recurring_identity_is_invented_for_two_subjects(self):
        spec = copy.deepcopy(self.package['production_spec'])
        second = copy.deepcopy(spec['subjects'][0])
        second['id'] = 'synthetic-second-subject'
        spec['subjects'].append(second)
        self.write('production-spec.json', spec)
        original = next(iter(self.choices['visual']['subjects'].values()))
        self.choices['visual']['subjects'][second['id']] = dict(original, continuity='recurring', character_id='synthetic-character')
        # One report holds the panel rule and every subject's problem, including the identity it does not invent.
        self.refused('a sheet panel requires exactly one production subject')
        self.refused('synthetic-second-subject: recurring needs an accepted identity image')

    def test_forged_basis_hash_is_not_silently_repaired(self):
        self.choices['visual']['basis']['sha256'] = 'a' * 64
        self.refused('visual basis choice')

    def test_validation_evidence_must_cover_the_selected_target(self):
        path = self.choices['validation']['contract']
        contract = c.load(self.root / path)
        contract['target'] = dict(self.target, model_identifier='another-synthetic-model')
        self.write(path, contract)
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse((self.root / 'built').exists())

    def test_corrupt_schema_evidence_does_not_change_validation_mode(self):
        self.write(self.choices['validation']['evidence'], {})
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse((self.root / 'built').exists())

    def test_supplied_unknowns_cannot_remove_unmeasured_conditions(self):
        validation_path = self.root / self.spec['generation']['request_validation']
        validation_before = validation_path.read_bytes()
        package_before = self.package_path.read_bytes()
        self.choices['validation']['unmeasured'] = []
        result = self.build()
        self.assertFalse(result['ok'])
        self.assertEqual(result['state'], 'draft')
        self.assertEqual(result['inputs'], {})
        diagnostic = result['diagnostics'][0]
        self.assertEqual(diagnostic['code'], 'INPUT_CONSISTENCY_ERROR')
        self.assertEqual(diagnostic['file'], self.choice_path)
        self.assertIn('$.validation', diagnostic['message'])
        self.assertEqual(diagnostic['guidance']['schema'],
                         'schemas/authoring/production-input-draft.schema.json')
        self.assertFalse(result['external_effect'])
        self.assertFalse((self.root / 'built').exists())
        self.assertEqual(validation_path.read_bytes(), validation_before)
        self.assertEqual(self.package_path.read_bytes(), package_before)

    def test_prepared_reference_integrity_is_checked(self):
        prepared = copy.deepcopy(self.package['prepared_reference_set'])
        prepared['prepared_reference_set_sha256'] = 'f' * 64
        self.write('prepared-references.json', prepared)
        with self.assertRaises(ValueError):
            self.build()

    def test_next_prepare_keeps_selected_runtime_and_names_built_inputs(self):
        from pack_manager import default_settings
        settings = default_settings(state_file=self.base / 'pack-state.json',
                                    cache_dir=self.base / 'cache',
                                    managed_root=self.base / 'managed')
        context = {'state-file': str(settings.state_file), 'cache-dir': str(settings.cache_dir),
                   'managed-root': str(settings.managed_root), 'pack-root': []}
        result = inputs.build_inputs(self.root, None, self.choice_path, 'built', runtime_arguments=context)
        self.assertEqual([item['operation'] for item in result['next_actions']], ['prepare', 'draft-execution', 'execute'])
        action = result['next_actions'][0]
        self.assertEqual(action['args']['root'], str(self.root))
        for key, value in context.items():
            self.assertEqual(action['args'][key], value)
        built_task = c.load(self.root / result['inputs']['production-task']['path'])
        self.assertEqual(built_task['generation']['visual_continuity'], 'built/visual-continuity.json')
        self.assertEqual(built_task['generation']['request_validation'], 'built/request-validation.json')
        saved = c.load(self.root / 'built/input-report.json')
        self.assertEqual(saved['next_actions'], result['next_actions'])
        self.assertFalse(result['execution_ready'])

    def test_missing_selected_evidence_is_reported_before_preparation_and_can_be_restored(self):
        selected_validation = copy.deepcopy(self.choices['validation'])
        self.choices['visual'] = None
        self.choices['validation'] = None
        result = self.build()
        self.assertFalse(result['ok'])
        self.assertNotIn('request-validation', result['inputs'])
        self.assertEqual([row['code'] for row in result['unresolved']], ['VALIDATION_EVIDENCE_REQUIRED'])
        self.assertFalse((self.root / 'built').exists())
        self.choices['validation'] = selected_validation
        result = self.build()
        self.assertTrue(result['ok'], result)
        task = c.load(self.root / result['inputs']['production-task']['path'])
        self.assertEqual(c.load(self.root / task['generation']['request_validation']), self.package['request_validation'])
        self.assertEqual(task['criteria'], self.spec['criteria'])
        self.assertEqual((self.root / task['delivery']['path']).read_text(encoding='utf-8'), self.package['composition_prompt'])
        action = result['next_actions'][0]
        self.assertEqual(action['operation'], 'prepare')
        self.assertEqual(action['requires'], ['Complete the declared delivery, source and authority files.'])

    def test_side_effect_entrypoints_are_not_called(self):
        import production_operations as production_workflow
        with (patch.object(production_workflow, 'prepare', side_effect=AssertionError('prepare')),
              patch.object(production_workflow, 'authorize', side_effect=AssertionError('authorize'))):
            self.assertTrue(self.build()['ok'])

    def test_target_projection_and_compilation_acquire_one_current_runtime(self):
        from catalog_retrieval import runtime
        import pack_cache
        import production_compiler as compiler
        import read_context

        for warm in (False, True):
            with self.subTest(warm=warm), runtime.using_pack_runtime(self.case['settings']):
                if warm:
                    runtime.load_pack_catalog()
                with (read_context.public_call(),
                      patch.object(pack_cache, 'capture_builder_inputs', wraps=pack_cache.capture_builder_inputs) as builder,
                      patch.object(pack_cache, 'acquire_runtime_inputs', wraps=pack_cache.acquire_runtime_inputs) as acquire,
                      patch.object(inputs.production_target, 'project', wraps=inputs.production_target.project) as project,
                      patch.object(compiler, 'compile_task', wraps=compiler.compile_task) as compile_task):
                    compiled = inputs.compile_choices(self.root, self.choice_path)
                if compiled.directory is not None:
                    self.addCleanup(shutil.rmtree, compiled.directory, ignore_errors=True)
                self.assertTrue(compiled.report['ok'], compiled.report)
                self.assertEqual(builder.call_count, 1)
                self.assertEqual(acquire.call_count, 1)
                owned = compile_task.call_args.kwargs['runtime_inputs'].runtime
                self.assertIs(project.call_args.kwargs['source'], owned)
                self.assertEqual(compiled.rendered['request']['model'], 'synthetic:robot')

    @fixtures.cold_case
    def test_pack_change_between_target_and_compile_is_rejected_at_publication(self):
        from catalog_retrieval import runtime
        import production_compiler as compiler
        import production_store as store
        import read_context
        import runtime_snapshot
        from production_diagnostics import ProductionError

        path = self.case['pack'] / 'records/models.json'
        original = path.read_bytes()
        changed = original.replace(b'Local synthetic image fixture', b'Other synthetic image fixture')
        self.assertNotEqual(original, changed)
        self.assertEqual(len(original), len(changed))
        info = path.stat()
        before = store.runs(self.root)
        compile_task = compiler.compile_task

        def change_before_compile(*args, **kwargs):
            path.write_bytes(changed)
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertEqual(path.stat().st_mtime_ns, info.st_mtime_ns)
            self.assertEqual(path.stat().st_size, info.st_size)
            return compile_task(*args, **kwargs)

        with runtime.using_pack_runtime(self.case['settings']), read_context.public_call():
            with patch.object(compiler, 'compile_task', side_effect=change_before_compile):
                compiled = inputs.compile_choices(self.root, self.choice_path, persist=True)
            self.assertTrue(compiled.report['ok'], compiled.report)
            self.assertEqual(compiled.runtime_read.file_bytes[(fixtures.PACK_ID, 'records/models.json')], original)
            with (patch.object(runtime_snapshot, 'require_current', wraps=runtime_snapshot.require_current) as current,
                  self.assertRaises(ProductionError) as caught):
                compiler.publish_compilation(self.root, compiled)
            current.assert_called_once()
            self.assertEqual(caught.exception.diagnostic.code, 'PACK_CONTENT_MISMATCH')
            self.assertEqual(store.runs(self.root), before)
            self.assertFalse((self.root / 'production/runs' / compiled.identity).exists())


class ObservedPackInputTests(unittest.TestCase):
    """The public input command resolves observed schemas through active pack selectors."""

    def setUp(self):
        import tempfile
        import production_case_fixtures as cases
        import production_fixtures
        import pack_manager
        from catalog_retrieval import runtime
        from catalog_retrieval.retrieval import inspect_record
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.enterContext(production_fixtures.scratch_home(self.base / 'home'))
        self.case = cases.create(self.base / 'studio', self.base / 'runtime')
        self.root = self.case['root']
        self.addCleanup(runtime.configure_pack_runtime, None)
        self.schema_relative = 'resources/model-schemas/example-editor.json'
        document = c.load(self.case['pack'] / 'records/models.json')
        offering = document['records'][0]['offerings'][0]
        offering['schema_snapshot'] = self.schema_relative
        self.snapshot = {'artifact_type': 'observed-parameter-schema', 'model_id': cases.MODEL_ID,
            'service': offering['service'], 'model_identifier': offering['model_identifier'],
            'observed_at': offering['observed_at'], 'source': 'Synthetic observed-schema fixture; no provider contacted.',
            'schema': {'type': 'object', 'properties': {'model': {'const': offering['model_identifier']},
                                                      'count': {'type': 'integer', 'minimum': 1, 'maximum': 4}}}}
        cases.write(self.case['pack'] / 'records/models.json', document)
        cases.write(self.case['pack'] / self.schema_relative, self.snapshot)
        cases.write(self.case['pack'] / 'resources/model-schemas/duplicate.json', self.snapshot)
        pack_manager.write_lock(self.case['pack'])
        runtime.configure_pack_runtime(self.case['settings'])
        inspected = inspect_record(runtime.load_entries(), cases.MODEL_ID)
        selected = inspected['record']['offerings'][0]
        self.selector = '@pack/' + inspected['source_pack'] + '/' + selected['schema_snapshot']
        self.target = {'service': selected['service'], 'model_identifier': selected['model_identifier'], 'operation': 'generate'}
        from reading_fixtures import fixture_reading
        reading = fixture_reading(route='generation', studio=self.root, ledger=self.root/'work/reads.jsonl',
                                  model=cases.MODEL_ID, service='synthetic', execution='dispatcher')
        cases.write(self.root / self.case['task']['route_reading'], reading)
        policy = c.load(self.root / 'validation.json')['execution_policy']['path']
        drafted = authoring_fixtures.authoring_inputs(self.root, 'task.json', 'editor')
        self.choice_path = drafted['choices_file']
        self.choices = drafted['choices']
        self.choices.update(reading={'reading_key': reading['reading_key']}, visual=None,
            validation={'mode': 'target-schema', 'contract': self.selector, 'evidence': self.selector,
                        'execution_policy': policy})
        self.original_task = (self.root / 'task.json').read_bytes()

    def cli(self, destination='built'):
        import json
        import subprocess
        import sys
        from pack_runtime_cli import PackRuntimeContext
        (self.root / self.choice_path).write_bytes(c.encoded(self.choices))
        command = [sys.executable, '-B', str(Path(__file__).with_name('production_workflow.py')),
            'build-inputs', '--root', str(self.root), '--choices', self.choice_path,
            '--out-dir', destination, '--view', 'full']
        command += PackRuntimeContext(self.case['settings'], (self.case['pack'],)).command_arguments()
        process = subprocess.run(command, cwd=Path(__file__).resolve().parents[1],
                                 capture_output=True, text=True, encoding='utf-8', timeout=60)
        result = json.loads(process.stdout)
        self.assertEqual((self.root / 'task.json').read_bytes(), self.original_task)
        return process.returncode, result

    def test_public_build_inputs_selects_and_snapshots_active_pack_observation(self):
        import shutil
        code, result = self.cli()
        self.assertEqual(code, 0, result)
        self.assertTrue(result['ok'])
        self.assertFalse(result['execution_ready'])
        record = c.load(self.root / result['inputs']['request-validation']['path'])
        self.assertEqual(record['contract'], record['evidence'])
        self.assertEqual(record['contract'], {'path': self.selector,
            'sha256': c.sha256_file(self.case['pack'] / self.schema_relative)})
        snapshots = c.load(self.root / result['inputs']['input-snapshots']['path'])
        self.assertIn(self.selector, snapshots)
        shutil.rmtree(self.case['pack'])
        request_validation.require(record, InputEvidence(None, snapshots=snapshots, live=False),
                                   expected_target=self.target)

    def test_public_selectors_reject_objects_absolute_paths_escape_and_inactive_roots(self):
        choices = copy.deepcopy(self.choices)
        invalid = [({'path': self.selector}, 'object'),
                   (str(self.case['pack'] / self.schema_relative), 'absolute'),
                   (self.selector.replace('/resources/', '/../resources/'), 'escape'),
                   ('@pack/019a0290-1234-789a-8123-0123456789ac/' + self.schema_relative, 'inactive')]
        for selector, name in invalid:
            self.choices = copy.deepcopy(choices)
            self.choices['validation'].update(contract=selector, evidence=selector)
            with self.subTest(name=name):
                code, result = self.cli(name)
                self.assertNotEqual(code, 0, result)
                self.assertFalse((self.root / name).exists())

    def test_public_observation_keeps_one_pack_owner_and_raw_schema_needs_acquisition(self):
        (self.root / 'copied-observation.json').write_bytes(c.encoded(self.snapshot))
        (self.root / 'raw-schema.json').write_bytes(c.encoded(self.snapshot['schema']))
        original = copy.deepcopy(self.choices)
        cases = [('copied-observation.json', 'copied-observation.json', 'active pack'),
                 (self.selector, self.selector.replace('example-editor.json', 'duplicate.json'), 'own evidence'),
                 ('raw-schema.json', 'raw-schema.json', 'target schema contract')]
        for index, (contract, evidence, message) in enumerate(cases):
            self.choices = copy.deepcopy(original)
            self.choices['validation'].update(contract=contract, evidence=evidence)
            destination = 'refused-' + str(index)
            with self.subTest(contract=contract, evidence=evidence):
                code, result = self.cli(destination)
                self.assertNotEqual(code, 0, result)
                self.assertIn(message, str(result))
                self.assertFalse((self.root / destination).exists())


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
