#!/usr/bin/env python3
"""Exercise target ownership using declared local fixtures and no image provider."""
from __future__ import annotations

import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import execution_target
import generation_payload_builder as builder
import image_input
from input_evidence import InputEvidence
import pack_manager as packs
from pack_cache import load_runtime_catalog
import production_case_fixtures as fixtures
import production_external_inputs as external_inputs
import production_target as target
from model_prompt_input_fixtures import prompt_input
from runtime_snapshot import CompileRuntime


class TargetProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.home = Path(cls.temp.name)
        environment = patch.dict(os.environ, {'CPB_HOME': str(cls.home / 'runtime-home')})
        environment.start()
        cls.addClassCleanup(environment.stop)
        pack = fixtures.create_pack(cls.home / 'packs/synthetic', with_alternate=True,
            with_upscale=True, with_alternate_upscale=True)
        settings = packs.default_settings(extra_roots=[pack], state_file=cls.home / 'state.json',
            cache_dir=cls.home / 'cache', managed_root=cls.home / 'managed',
            default_enabled_packs=[fixtures.PACK_ID])
        packs.save_state(settings.state_file, {'pack_roots': [], 'enabled_packs': [fixtures.PACK_ID],
            'disabled_packs': [], 'pack_order': [fixtures.PACK_ID]})
        cls.source = CompileRuntime.from_catalog(load_runtime_catalog(settings), settings)

    def setUp(self):
        self.temp_work = tempfile.TemporaryDirectory(dir=self.home)
        self.addCleanup(self.temp_work.cleanup)
        self.root = Path(self.temp_work.name)
        self.reader = InputEvidence(self.root)
        self.task = {'route': 'generation', 'execution': 'dispatcher',
            'generation': {'model': fixtures.MODEL_ID, 'service': 'synthetic', 'count': 2, 'seed': 17},
            'sources': [{'id': 'unusual-spec-name', 'role': 'production-spec'},
                        {'id': 'model-card', 'role': 'design'},
                        {'id': 'model-direction', 'role': 'design'}],
            'direction': {'decisions': [{'expression': 'The actual authored depiction.', 'note': 'Synthetic author reason.'}],
                          'source_allowances': []},
            'criteria': [{'id': 'preserve', 'text': 'Keep the authored composition.'}],
            'authority': 'original-authority.json'}
        self.authored = {'task': copy.deepcopy(self.task),
            'generation': copy.deepcopy(self.task['generation']),
            'delivery': {'content': fixtures.PROMPT},
            'documents': {'production_spec': {'target_model': fixtures.MODEL_ID,
                'brief': 'Keep the authored brief.'}, 'parameters': {'steps': 20}},
            'references': None, 'upscale': None}
        self.source_values = {'unusual-spec-name': {'target_model': fixtures.MODEL_ID,
                'brief': 'Keep the applied source.'},
            'model-card': {'target_model': fixtures.MODEL_ID,
                'claim': 'This is independently acquired author content.'},
            'model-direction': 'Keep the author direction.'}
        self.source_bytes = {}
        for source in self.task['sources']:
            source['path'] = source['id'] + '.json'
            raw = c.encoded(self.source_values[source['id']])
            (self.root / source['path']).write_bytes(raw)
            self.source_bytes[source['path']] = raw
        self.authored['task'] = copy.deepcopy(self.task)

    def assert_acquired_sources_unchanged(self):
        for path, raw in self.source_bytes.items():
            self.assertEqual((self.root / path).read_bytes(), raw)

    def project(self, selection, *, authored=True, task=None, external=None):
        choices = {'target': selection, 'external': external}
        if authored:
            choices['authoring'] = self.authored
        return target.project(choices, task or self.task, self.root, self.reader, 'built', source=self.source)

    def test_extract_removes_only_target_projections(self):
        original = copy.deepcopy((self.task, self.authored))
        selected = target.extract(self.task, self.authored, None)
        self.assertEqual(selected, {'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': 'synthetic'})
        self.assertEqual(self.authored['generation'], {'count': 2, 'seed': 17})
        self.assertNotIn('target_model', self.authored['documents']['production_spec'])
        self.assert_acquired_sources_unchanged()
        self.assertEqual(self.task['sources'], original[0]['sources'])
        for field in ('direction', 'criteria', 'authority'):
            self.assertEqual(self.task[field], original[0][field])

    def test_switch_derives_canonical_ids_and_card_without_rewriting_author_content(self):
        target.extract(self.task, self.authored, None)
        before = copy.deepcopy((self.task, self.authored))
        result = self.project({'kind': 'catalog', 'model': 'synthetic alternate fixture', 'service': 'synthetic'})
        self.assertEqual(result['unresolved'], [])
        self.assertEqual((self.task, self.authored), before)
        built = result['choices']['authoring']
        self.assertEqual(result['task']['generation']['model'], fixtures.ALTERNATE_MODEL_ID)
        self.assertEqual(built['generation'], {'model': fixtures.ALTERNATE_MODEL_ID,
            'service': 'synthetic', 'count': 2, 'seed': 17})
        self.assertEqual(built['documents']['production_spec']['target_model'], fixtures.ALTERNATE_MODEL_ID)
        self.assert_acquired_sources_unchanged()
        self.assertEqual(result['task']['sources'], self.task['sources'])
        self.assertEqual(built['documents']['parameters'], {'steps': 20})
        self.assertEqual(built['delivery']['content'], fixtures.PROMPT)
        for field in ('direction', 'criteria', 'authority'):
            self.assertEqual(result['task'][field], self.task[field])
        knowledge = result['knowledge']
        self.assertEqual(result['resolved_target'].offering['model_identifier'], 'synthetic:alternate')
        self.assertEqual(knowledge['service'], result['resolved_target'].offering['service'])
        self.assertEqual(knowledge['parameter_schema'], result['resolved_target'].parameter_schema)
        self.assertIn('natural-language', knowledge['prompt_input']['forms'])
        self.assertFalse(knowledge['requires_vocabulary_search'])
        self.assertIsNone(knowledge['assessment'])
        self.assertNotIn('reading_key', knowledge)
        self.assertNotIn('authorization', knowledge)

    def test_required_service_is_not_selected_from_single_offering(self):
        result = self.project({'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': None})
        self.assertEqual([row['field'] for row in result['unresolved']], ['target.service'])
        self.assertIsNone(result['resolved_target'])
        self.assertEqual(result['files'], {})

    def test_saved_execution_target_selects_one_owned_offering(self):
        resolved = builder.resolve_target(fixtures.MODEL_ID, 'synthetic', source=self.source)
        saved = c.decode(c.encoded(execution_target.record(resolved)), owned=True)
        self.assertNotIn('offering', saved)
        self.assertEqual(saved['selected_service'], 'synthetic')
        self.assertEqual(saved['model'], resolved.model)
        selected = execution_target.offering(saved)
        self.assertIs(selected, saved['model']['offerings'][0])
        self.assertEqual(execution_target.offering_pointer(saved), '/model/offerings/0')
        restored = builder.resolve_execution_target(saved, source=self.source)
        self.assertEqual(restored.offering, resolved.offering)
        self.assertEqual(restored.service, resolved.service)
        self.assertEqual(restored.transport_sha256, resolved.transport_sha256)
        multiple = c.decode(c.encoded(saved))
        other = copy.deepcopy(multiple['model']['offerings'][0])
        other['service'] = 'another-service'
        multiple['model']['offerings'].insert(0, other)
        self.assertIs(execution_target.offering(multiple), multiple['model']['offerings'][1])
        self.assertEqual(execution_target.offering_pointer(multiple), '/model/offerings/1')

    def test_saved_execution_target_rejects_changed_selection_and_duplicate_services(self):
        resolved = builder.resolve_target(fixtures.MODEL_ID, 'synthetic', source=self.source)
        saved = execution_target.record(resolved)
        changed = c.decode(c.encoded(saved))
        changed['selected_service'] = 'another-service'
        with self.assertRaisesRegex(ValueError, 'selects no offering'):
            builder.resolve_execution_target(changed, source=self.source)
        changed = c.decode(c.encoded(saved))
        changed['model']['offerings'].append(copy.deepcopy(changed['model']['offerings'][0]))
        with self.assertRaisesRegex(ValueError, 'repeats offering service'):
            execution_target.offering(changed)
        changed = c.decode(c.encoded(saved))
        changed['model']['execution_profile']['id'] = 'a-different-host-profile'
        self.assertEqual(execution_target.offering(changed), resolved.offering)
        with self.assertRaisesRegex(ValueError, 'model differs'):
            builder.resolve_execution_target(changed, source=self.source)
        changed = c.decode(c.encoded(saved))
        changed['service']['label'] = 'A different saved service'
        with self.assertRaisesRegex(ValueError, 'service or transport differs'):
            builder.resolve_execution_target(changed, source=self.source)

    def test_unknown_model_returns_unresolved_without_replacement(self):
        result = self.project({'kind': 'catalog', 'model': 'not-a-fixture-model', 'service': 'synthetic'})
        self.assertEqual((result['unresolved'][0]['code'], result['unresolved'][0]['reason']),
                         ('AUTHORED_CHOICE_REQUIRED', 'target-evidence-required'))
        self.assertIsNone(result['resolved_target'])
        self.assertEqual(result['choices']['authoring'], self.authored)

    def test_explicit_assessment_conditions_produce_no_permission_or_quality_claim(self):
        selected = {'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': 'synthetic',
            'assessment': {'use_cases': ['synthetic-example'], 'mode': 'text-to-image', 'reference_count': 0}}
        result = self.project(selected)
        self.assertEqual(result['unresolved'], [])
        assessment = result['knowledge']['assessment'][0]
        self.assertEqual(assessment['input_compatibility']['status'], 'compatible')
        self.assertFalse(assessment['content_permission_assessed'])
        self.assertFalse(assessment['visual_quality_assessed'])
        self.assertEqual(selected['assessment']['use_cases'], ['synthetic-example'])

    def test_upscale_selection_preserves_source_scale_controls_and_validation(self):
        self.task.update(route='upscale', upscale={'service': 'synthetic'})
        self.task.pop('generation')
        self.authored.update(task=copy.deepcopy(self.task), generation=None,
            upscale={'model': fixtures.UPSCALE_MODEL_ID, 'source': 'original.png', 'scale_factor': 4,
                'settings': {}, 'guidance_prompt': None, 'request_validation': 'original-validation.json'})
        before = copy.deepcopy(self.authored['upscale'])
        selected = target.extract(self.task, self.authored, None)
        self.assertEqual(selected['model'], fixtures.UPSCALE_MODEL_ID)
        selected['model'] = fixtures.ALTERNATE_UPSCALE_MODEL_ID
        result = self.project(selected)
        self.assertEqual(result['unresolved'], [])
        self.assertEqual(result['choices']['authoring']['upscale'],
            {**before, 'model': fixtures.ALTERNATE_UPSCALE_MODEL_ID})
        self.assertEqual(result['task']['upscale']['service'], 'synthetic')

    def test_mode_geometry_and_scale_choices_use_the_selected_interface(self):
        from types import SimpleNamespace
        from PIL import Image
        import production_target_geometry as sizes
        from production_report_view import _target_knowledge
        modes = {}
        for name, multiple in [('text-to-image', 8), ('image-to-image', 64)]:
            modes[name] = {'controls': {key: {'status': 'required', 'binding': 'package',
                'schema': {'type': 'integer', 'multipleOf': multiple}}
                for key in ('width', 'height')}}
        resolved = SimpleNamespace(model={'size_hints': {'2:3': '832x1216'}}, offering={
            'request_keys': {'width': ['width'], 'height': ['height']},
            'execution_profile': {'modes': modes}})
        selection = {'execution_mode': 'image-to-image', 'parameters': {'width': 840, 'height': 1216}}
        geometry = sizes.geometry(resolved, selection, {'authoring': {}})
        self.assertEqual(geometry['current']['status'], 'refused')
        self.assertEqual(geometry['current']['problems'][0]['parameter'], 'width')
        self.assertEqual(geometry['modes']['text-to-image']['width']['schema']['multipleOf'], 8)
        selection['execution_mode'] = 'text-to-image'
        self.assertEqual(sizes.geometry(resolved, selection, {'authoring': {}})['current']['status'], 'checked')
        self.assertEqual(_target_knowledge({'model': 'fixture', 'geometry': geometry})['geometry'], geometry)

        Image.new('RGB', (80, 120), 'blue').save(self.root / 'input.png')
        upscale = SimpleNamespace(model={'supported_scale_factors': [2, 4, 8]}, offering={
            'parameter_keys': {'scale': 'scale'}, 'constraints': {'upscale_factor': {'one_of': [2, 4, 8]}},
            'execution_profile': {'modes': {'upscale': {'controls': {'scale': {
                'schema': {'type': 'integer', 'enum': [2, 4]}}}}}}})
        shown = sizes.upscale(upscale, {'authoring': {'upscale': {'source': 'input.png', 'scale_factor': 2}}}, self.reader)
        self.assertEqual([x['factor'] for x in shown['scale_options']], [2, 4])
        self.assertEqual(shown['output_dimensions'], {'width': 160, 'height': 240})
        self.assertEqual((shown['source']['width'], shown['source']['height']), (80, 120))

    def test_prepared_and_projected_targets_share_exact_identity(self):
        projected = self.project({'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': 'synthetic'})
        current = target.projected_identity(projected)
        plan = {'model': fixtures.MODEL_ID, 'service': 'synthetic', 'request_sha256': 'a' * 64}
        package = {'request_validation': {'target': {'operation': 'generate'}}}
        self.assertEqual(current, target.prepared_identity(self.task, plan, {}, package))
        self.assertIsNone(target.prepared_identity(self.task, {**plan, 'request_sha256': None}, {}, package))
        external_task = {'route': 'generation', 'execution': 'external'}
        external = self.project({'kind': 'catalog', 'model': fixtures.MODEL_ID,
            'service': 'synthetic', 'operation': 'generate'}, task=external_task, external=self.external_choices())
        current = target.projected_identity(external)
        external_plan = {**plan, 'model': current['model']}
        consumer = {'image_input': external['choices']['external']['image_input']}
        self.assertEqual(current, target.prepared_identity(external_task, external_plan, consumer, None))
        self.assertEqual(current['model'], 'synthetic:robot')

    def test_target_guidance_distinguishes_available_inputs_from_request_check(self):
        result = self.project({'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': 'synthetic'})
        readiness = result['knowledge']['readiness']
        self.assertEqual(readiness['parameter_profile']['status'], 'available')
        self.assertEqual(readiness['service_operation']['status'], 'available')
        self.assertEqual(readiness['validation_evidence']['status'], 'required')
        self.assertEqual(readiness['request_check']['status'], 'not-performed')
        self.assertEqual([row['code'] for row in readiness['unresolved']], ['VALIDATION_EVIDENCE_REQUIRED'])

    def test_target_summary_includes_only_the_selected_models_authoring_policy(self):
        from production_report_view import _target_knowledge
        from test_model_authoring_policy import selection
        base = builder.resolve_package_target(fixtures.MODEL_ID, 'synthetic', source=self.source)
        model = copy.deepcopy(base.model)
        model['authoring_policy'] = 'synthetic-policy'
        selected = target.AcquiredTarget(base.model_id, model, base.offering, base.service,
                                         base.transport, base.parameter_schema)
        evidence = selection()
        evidence['policy']['id'] = model['authoring_policy']
        with patch('model_authoring_policy.resolve', return_value=evidence) as resolve:
            card = target._knowledge(selected, {'kind': 'catalog', 'model': fixtures.MODEL_ID,
                                                 'service': 'synthetic'})
        resolve.assert_called_once_with(model)
        shown = _target_knowledge(card)['authoring_policy']
        self.assertEqual(shown['policy'], evidence['policy'])
        self.assertEqual(shown['source'], evidence['source'])
        self.assertIn('render_intent.rating', shown['rating_guidance'])
        self.assertIn('width and height together', shown['resolution_guidance'])
        no_policy = self.project({'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': 'synthetic'})
        self.assertNotIn('authoring_policy', no_policy['knowledge'])

    def test_selector_only_task_remains_supported(self):
        self.task['generation']['production_spec'] = 'original-spec.json'
        result = self.project({'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': 'synthetic'}, authored=False)
        self.assertEqual(result['unresolved'], [])
        self.assertNotIn('authoring', result['choices'])
        self.assertEqual(result['task'], self.task)

    def test_authored_portable_and_supplied_model_keep_their_meaning(self):
        task = {'execution': 'authored', 'route': 'development'}
        result = self.project(None, task=task, authored=False)
        self.assertEqual(result['unresolved'], [])
        self.assertIsNone(result['knowledge'])
        record = {'id': 'acquired-fixture', 'prompt_input': prompt_input('descriptive'),
            'prompt_style': 'Retain this independently acquired author guidance.'}
        (self.root / 'acquired.json').write_bytes(c.encoded(record))
        selected = {'kind': 'acquired', 'model_file': 'acquired.json', 'service': None,
            'parameters': {'explicit': 'authored'}, 'syntax': 'literal'}
        result = self.project(selected, task=task, authored=False)
        self.assertEqual(result['unresolved'], [])
        self.assertEqual(result['task']['authored']['target'], {
            'model_file': 'acquired.json', 'parameters': {'explicit': 'authored'}, 'syntax': 'literal'})
        self.assertEqual(result['resolved_target'].model, record)
        self.assertNotIn(record['prompt_style'], str(result['knowledge']))
        self.assertIn('acquired.json', self.reader.read_paths)

    def test_explicit_portable_choice_clears_only_prior_compiled_target(self):
        task = {'execution': 'authored', 'route': 'development', 'authored': {
            'target': {'model': fixtures.MODEL_ID, 'service': 'synthetic'},
            'requirements': ['Preserve the original authored instruction.']}}
        choices = {'target': None, 'authoring': {'task': copy.deepcopy(task)}}
        previous = copy.deepcopy((task, choices))
        result = target.project(choices, task, self.root, self.reader, 'portable', source=self.source)
        self.assertEqual(result['unresolved'], [])
        for projected in (result['task'], result['choices']['authoring']['task']):
            self.assertEqual(projected['authored'], {'requirements': ['Preserve the original authored instruction.']})
        self.assertEqual((task, choices), previous)
        self.assertIsNone(result['resolved_target'])

    def external_choices(self):
        return {'image_input': {'artifact_type': 'image-input-plan', 'references': [],
            'external_request': {'model_field': ['model'], 'prompt_field': ['prompt'],
                'prompt_syntax': {'default': 'literal', 'control': None}, 'count_field': ['count'],
                'operation_field': None, 'count': 2}},
            'request': {'model': None, 'prompt': None, 'count': None, 'steps': 20},
            'media_slots': [], 'source_files': {}, 'source_uploads': [], 'reference_delivery': None}

    def test_catalog_external_uses_same_target_evidence_and_preserves_native_controls(self):
        task = {'route': 'generation', 'execution': 'external'}
        external = self.external_choices()
        before = copy.deepcopy(external)
        result = self.project({'kind': 'catalog', 'model': fixtures.ALTERNATE_MODEL_ID,
            'service': 'synthetic', 'operation': 'generate'}, task=task, external=external)
        self.assertEqual(result['unresolved'], [])
        self.assertEqual(external, before)
        model = result['choices']['external']['image_input']['model']
        self.assertEqual(model['target'], {'service': 'synthetic',
            'model_identifier': 'synthetic:alternate', 'operation': 'generate'})
        self.assertEqual(c.decode(result['files']['target/model.json'])['id'], fixtures.ALTERNATE_MODEL_ID)
        self.assertEqual(model['evidence']['sha256'], c.digest(result['files']['target/model.json']))
        self.assertEqual(result['resolved_target'].transport.__name__, 'transport_synthetic')
        with self.source.using():
            files, trace = external_inputs.build(result['choices']['external'], task, self.reader,
                self.root, 'built', fixtures.PROMPT.encode(), derived_files=result['files'])
        self.assertEqual(trace['state'], 'materialized')
        self.assertEqual(trace['request'], {'model': 'synthetic:alternate', 'prompt': fixtures.PROMPT,
            'count': 2, 'steps': 20})
        self.assertEqual(files['target/model.json'], result['files']['target/model.json'])

    def test_host_request_derives_image_inference_for_unindexed_model_without_schema(self):
        """The provider host cannot infer an unknown model's task from its ID."""
        import transport_runware
        resolved = builder.resolve_package_target(fixtures.MODEL_ID, 'synthetic', source=self.source)
        host_target = target.AcquiredTarget(resolved.model_id, resolved.model, resolved.offering,
                                            transport=transport_runware)
        task = {'route': 'generation', 'execution': 'external'}
        selection = {'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': 'synthetic'}
        files = {}
        external = external_inputs.template()
        external['request'] = {'width': 800, 'height': 640, 'negative_prompt': 'synthetic exclusion'}
        external = external_inputs.derive_host_choices(external, host_target, 'built', files)
        external['image_input']['model'] = target._external_model(selection, host_target, 'built', files)
        with self.source.using():
            _, report = external_inputs.build(external, task, self.reader, self.root, 'built',
                                               fixtures.PROMPT.encode(), derived_files=files)
        self.assertEqual(report['state'], 'materialized')
        self.assertEqual(report['schema_validation']['mode'], 'bounded-probe')
        self.assertEqual(report['request']['taskType'], 'imageInference')
        self.assertEqual(report['request']['model'], resolved.offering['model_identifier'])
        self.assertEqual(report['request']['prompt'], fixtures.PROMPT)
        self.assertEqual(report['request']['negative_prompt'], 'synthetic exclusion')
        self.assertEqual((report['request']['width'], report['request']['height']), (800, 640))

    def test_prompt_only_definition_derives_the_selected_models_writing_feature(self):
        import production_inputs
        resolved = builder.resolve_package_target(fixtures.MODEL_ID, 'synthetic', source=self.source)
        model = copy.deepcopy(resolved.model)
        model['prompt_dialect'] = 'synthetic-family'
        selected = target.AcquiredTarget(resolved.model_id, model, resolved.offering)
        task = {'route': 'prompt-only', 'execution': 'authored', 'features': ['vocabulary']}
        choices = {'target': {'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': None},
                   'authoring': {'task': copy.deepcopy(task)}, 'authoring_stage': 'definition'}
        with patch.object(target, '_resolve', return_value=(selected, None)), \
             patch.object(target, '_knowledge', return_value={}):
            projected = target.project(choices, task, self.root, self.reader, 'built')
            self.assertEqual(projected['unresolved'], [])
            expected = ['vocabulary', 'prompt-dialect']
            self.assertEqual(projected['task']['features'], expected)
            self.assertEqual(projected['choices']['authoring']['task']['features'], expected)
            action = production_inputs._reading_action(self.root, projected['task'], projected['choices'],
                                                       choices_path='work/draft/choices.json')
            self.assertEqual(action['args']['feature'], expected)
            self.assertEqual(action['args']['model'], fixtures.MODEL_ID)
            self.assertEqual(action['argv'].count('prompt-dialect'), 1)
            again = target.project(projected['choices'], projected['task'], self.root, self.reader, 'built')
            self.assertEqual(again['task']['features'], expected)
        self.assertEqual(task['features'], ['vocabulary'])
        self.assertEqual(choices['authoring']['task']['features'], ['vocabulary'])

    def test_automatic_host_mapping_uses_the_single_selected_vocabulary_record(self):
        import transport_runware
        resolved = builder.resolve_package_target(fixtures.MODEL_ID, 'synthetic', source=self.source)
        tag_model = copy.deepcopy(resolved.model)
        tag_model['prompt_input'] = prompt_input('tag-based', vocabularies=('synthetic-vocabulary',))
        tag_model['prompt_dialect'] = 'synthetic-family'
        host = target.AcquiredTarget(resolved.model_id, tag_model, resolved.offering, transport=transport_runware)
        task = {'route': 'generation', 'execution': 'external'}
        selected = {'kind': 'catalog', 'model': fixtures.MODEL_ID, 'service': 'synthetic',
                    'vocabulary_record': 'settled.json'}
        choices = {'target': selected, 'external': external_inputs.template()}
        with patch.object(target, '_resolve', return_value=(host, None)), \
                patch.object(target, '_knowledge', return_value={}):
            projected = target.project(choices, task, self.root, self.reader, 'built')
            self.assertEqual(projected['unresolved'], [])
            binding = projected['choices']['external']['image_input']['external_request']
            self.assertEqual(binding['vocabulary_record'], {'path': 'settled.json', 'locator': 'whole'})
            self.assertIsNone(choices['external']['image_input'])
            without = copy.deepcopy(choices)
            del without['target']['vocabulary_record']
            gaps = target.project(without, task, self.root, self.reader, 'built')['unresolved']
        self.assertEqual(gaps[0]['field'], 'target.vocabulary_record')
        self.assertIn('--search-vocabulary', gaps[0]['required_action'])

    def test_external_evidence_and_native_binding_survive_extraction_and_projection(self):
        (self.root / 'interface.txt').write_text('Explicit synthetic interface evidence.', encoding='utf-8')
        external = self.external_choices()
        external['image_input']['model'] = {'requested': 'Independent synthetic target',
            'catalog_status': 'missing', 'catalog_model': None,
            'target': {'service': 'unlisted-synthetic', 'model_identifier': 'unlisted:fixture', 'operation': 'infer'},
            'evidence': {'path': 'interface.txt', 'locator': 'whole'},
            'prompt_input': prompt_input('descriptive')}
        authored = copy.deepcopy(self.authored)
        task = {'route': 'generation', 'execution': 'external'}
        authored['task'] = copy.deepcopy(task)
        selected = target.extract(task, authored, external)
        self.assertNotIn('model', external['image_input'])
        self.assertEqual(external_inputs.unresolved(external), [])
        self.assertEqual(selected['kind'], 'external')
        result = target.project({'target': selected, 'authoring': authored, 'external': external},
            task, self.root, self.reader, 'built', source=self.source)
        self.assertEqual(result['unresolved'], [])
        model = result['choices']['external']['image_input']['model']
        self.assertEqual(model['target'], selected['model']['target'])
        self.assertEqual(model['evidence']['sha256'], c.sha256_file(self.root / 'interface.txt'))
        self.assertEqual(result['choices']['external']['request'], external['request'])
        self.assertEqual(result['choices']['external']['image_input']['external_request'],
            external['image_input']['external_request'])
        self.assertIsNone(result['resolved_target'].transport)

    def test_external_without_prompt_classification_builds_an_explicit_unresolved_contract(self):
        (self.root / 'interface.txt').write_text('Explicit synthetic interface evidence.', encoding='utf-8')
        selected = {'kind': 'external', 'model': {'requested': 'Independent synthetic target',
            'target': {'service': 'unlisted-synthetic', 'model_identifier': 'unlisted:fixture', 'operation': 'infer'},
            'evidence': {'path': 'interface.txt', 'locator': 'whole'}}}
        before = copy.deepcopy(selected)
        task = {'route': 'generation', 'execution': 'external'}
        result = self.project(selected, task=task, external=self.external_choices())
        self.assertEqual(result['unresolved'], [])
        self.assertEqual(selected, before)
        expected = {'mode': 'unresolved', 'forms': [], 'vocabularies': [], 'basis': []}
        model = result['choices']['external']['image_input']['model']
        self.assertEqual(model['prompt_input'], expected)
        self.assertEqual(model['evidence'], {'path': 'interface.txt', 'locator': 'whole',
            'sha256': c.sha256_file(self.root / 'interface.txt')})
        self.assertEqual(model['catalog_status'], 'missing')
        knowledge = result['knowledge']
        self.assertEqual(knowledge['prompt_input'], expected)
        self.assertEqual(knowledge['prompt_input']['mode'], 'unresolved')
        with self.source.using():
            files, trace = external_inputs.build(result['choices']['external'], task, self.reader,
                self.root, 'built', fixtures.PROMPT.encode(), derived_files=result['files'])
        self.assertEqual(trace['state'], 'materialized')
        self.assertEqual(trace['request']['prompt'], fixtures.PROMPT)
        self.assertEqual(trace['prompt_check']['state'], 'syntax-checked')
        self.assertIsNone(trace['prompt_check']['vocabulary'])
        self.assertEqual(c.decode(files['image-input.json'])['model']['prompt_input'], expected)

    def test_external_exact_catalog_interface_supplies_omitted_prompt_guidance(self):
        (self.root / 'interface.txt').write_text('Explicit synthetic interface evidence.', encoding='utf-8')
        selected = {'kind': 'external', 'model': {'requested': 'Synthetic exact interface',
            'target': {'service': 'synthetic', 'model_identifier': 'synthetic:robot', 'operation': 'generate'},
            'evidence': {'path': 'interface.txt', 'locator': 'whole'}}}
        task = {'route': 'generation', 'execution': 'external'}
        result = self.project(selected, task=task, external=self.external_choices())
        self.assertEqual(result['unresolved'], [])
        model = result['choices']['external']['image_input']['model']
        self.assertEqual(model['catalog_status'], 'defined')
        self.assertEqual(model['catalog_model'], fixtures.MODEL_ID)
        self.assertEqual(model['prompt_input'], result['resolved_target'].model['prompt_input'])
        self.assertEqual(result['knowledge']['prompt_input']['mode'], 'descriptive')
        with self.source.using():
            files, trace = external_inputs.build(result['choices']['external'], task, self.reader,
                self.root, 'built', fixtures.PROMPT.encode(), derived_files=result['files'])
        self.assertEqual(trace['state'], 'materialized')
        self.assertEqual(c.decode(files['image-input.json'])['model'], model)

    def test_external_omission_and_override_cannot_create_a_catalog_text_surface(self):
        (self.root / 'interface.txt').write_text('Explicit synthetic interface evidence.', encoding='utf-8')
        selected = {'kind': 'external', 'model': {'requested': 'Synthetic exact upscale interface',
            'target': {'service': 'synthetic', 'model_identifier': 'synthetic:upscale', 'operation': 'upscale'},
            'evidence': {'path': 'interface.txt', 'locator': 'whole'}}}
        task = {'route': 'generation', 'execution': 'external'}
        result = self.project(selected, task=task, external=self.external_choices())
        self.assertEqual(result['unresolved'], [])
        model = result['choices']['external']['image_input']['model']
        self.assertEqual(model['catalog_model'], fixtures.UPSCALE_MODEL_ID)
        self.assertEqual(model['prompt_input']['mode'], 'none')
        self.assertEqual(result['knowledge']['prompt_input']['mode'], 'none')
        with self.source.using(), self.assertRaisesRegex(ValueError, 'without a prompt surface'):
            external_inputs.build(result['choices']['external'], task, self.reader,
                self.root, 'built', fixtures.PROMPT.encode(), derived_files=result['files'])
        selected['model']['prompt_input'] = prompt_input('descriptive')
        conflict = self.project(selected, task=task, external=self.external_choices())
        self.assertEqual(conflict['unresolved'][0]['reason'], 'target-evidence-required')
        self.assertIn('contract differs', conflict['unresolved'][0]['message'])
        self.assertIsNone(conflict['resolved_target'])

    def test_external_malformed_prompt_declaration_is_not_treated_as_absent(self):
        (self.root / 'interface.txt').write_text('Explicit synthetic interface evidence.', encoding='utf-8')
        selected = {'kind': 'external', 'model': {'requested': 'Independent synthetic target',
            'target': {'service': 'unlisted-synthetic', 'model_identifier': 'unlisted:fixture', 'operation': 'infer'},
            'evidence': {'path': 'interface.txt', 'locator': 'whole'}}}
        for declaration in (None, {}, {'mode': 'descriptive', 'forms': ['natural-language'],
                                       'vocabularies': [], 'basis': []}):
            with self.subTest(declaration=declaration):
                selected['model']['prompt_input'] = declaration
                result = self.project(selected, task={'route': 'generation', 'execution': 'external'},
                    external=self.external_choices())
                self.assertEqual(result['unresolved'][0]['reason'], 'target-evidence-required')
                self.assertIn('prompt_input', result['unresolved'][0]['message'])
                self.assertIsNone(result['resolved_target'])

    def test_external_evidence_pin_is_checked_without_inventing_replacement(self):
        (self.root / 'interface.txt').write_text('Updated synthetic evidence.', encoding='utf-8')
        selected = {'kind': 'external', 'model': {'requested': 'Synthetic interface',
            'target': {'service': 'unlisted-synthetic', 'model_identifier': 'unlisted:fixture', 'operation': 'infer'},
            'evidence': {'path': 'interface.txt', 'sha256': c.digest(b'Previous evidence.'), 'locator': 'whole'},
            'prompt_input': prompt_input('descriptive')}}
        result = self.project(selected, task={'route': 'generation', 'execution': 'external'},
            external=self.external_choices())
        self.assertEqual((result['unresolved'][0]['code'], result['unresolved'][0]['reason']),
                         ('AUTHORED_CHOICE_REQUIRED', 'target-evidence-required'))
        self.assertIn('changed', result['unresolved'][0]['message'])
        self.assertIsNone(result['resolved_target'])

    def test_external_public_plan_selects_its_target_and_retains_native_choices(self):
        task = {'route': 'generation', 'execution': 'external'}
        existing = self.project({'kind': 'catalog', 'model': fixtures.MODEL_ID,
            'service': 'synthetic', 'operation': 'generate'}, task=task, external=self.external_choices())
        with self.source.using():
            files, _ = external_inputs.build(existing['choices']['external'], task, self.reader,
                self.root, 'built', fixtures.PROMPT.encode(), derived_files=existing['files'])
        for path, raw in files.items():
            c.atomic(self.root / 'built' / path, raw)
        original = {path: (self.root / 'built' / path).read_bytes() for path in files}
        choices = {'target': None, 'external': {'image_input': 'built/image-input.json'}}
        result = target.project(choices, task, self.root, self.reader, 'next', source=self.source)
        self.assertEqual(result['unresolved'], [])
        self.assertEqual(result['choices']['target'], {'kind': 'catalog', 'model': fixtures.MODEL_ID,
            'service': 'synthetic', 'operation': 'generate'})
        self.assertIsNone(choices['target'])
        self.assertEqual(result['choices']['external']['request']['steps'], 20)
        self.assertEqual(original, {path: (self.root / 'built' / path).read_bytes() for path in files})
        choices['target'] = {'kind': 'catalog', 'model': fixtures.ALTERNATE_MODEL_ID,
            'service': 'synthetic', 'operation': 'generate'}
        switched = target.project(choices, task, self.root, self.reader, 'next', source=self.source)
        self.assertEqual(switched['unresolved'], [])
        self.assertEqual(switched['choices']['external']['image_input']['model']['target']['model_identifier'],
            'synthetic:alternate')
        self.assertEqual(switched['choices']['external']['request']['steps'], 20)


class CatalogHostTests(unittest.TestCase):
    """Known offering projection, using local evidence and no provider calls."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        base = Path(cls.temp.name)
        pack = Path(__file__).resolve().parents[1] / 'packs/commons'
        identifier = c.load(pack / 'pack.json')['pack_id']
        settings = packs.default_settings(extra_roots=[pack], state_file=base / 'state.json',
            cache_dir=base / 'cache', managed_root=base / 'managed', default_enabled_packs=[identifier])
        packs.save_state(settings.state_file, {'pack_roots': [], 'enabled_packs': [identifier],
            'disabled_packs': [], 'pack_order': [identifier]})
        cls.source = CompileRuntime.from_catalog(load_runtime_catalog(settings), settings)

    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.reader = InputEvidence(self.root)

    def test_real_catalog_generation_derives_host_request_and_keeps_independent_controls(self):
        task = {'route': 'generation', 'execution': 'external'}
        external = external_inputs.template()
        external['request'] = {'width': 1024, 'height': 1024, 'settings': {'quality': 'medium'}}
        choices = {'target': {'kind': 'catalog', 'model': 'gpt-image-2.5-flare', 'service': 'runware'},
                   'authoring': {'task': copy.deepcopy(task)}, 'external': external}
        original = copy.deepcopy(choices)
        with self.source.using():
            projected = target.project(choices, task, self.root, self.reader, 'built', source=self.source)
            self.assertEqual(projected['unresolved'], [])
            files, report = external_inputs.build(projected['choices']['external'], task, self.reader,
                self.root, 'built', b'A copper lighthouse on a quiet coast.', derived_files=projected['files'])
        self.assertEqual(choices, original)
        self.assertEqual(report['state'], 'materialized')
        self.assertEqual(report['model']['target']['operation'], 'imageInference')
        self.assertEqual(report['request']['model'], 'openai:gpt-image@2.5-flare')
        self.assertEqual(report['request']['positivePrompt'], 'A copper lighthouse on a quiet coast.')
        self.assertEqual((report['request']['width'], report['request']['height'], report['request']['settings']['quality']),
                         (1024, 1024, 'medium'))
        self.assertNotIn('taskType', report['request'])
        self.assertEqual(report['schema_validation']['mode'], 'target-schema')
        self.assertEqual(c.decode(files['external-request.json']), report['request'])

    def test_real_catalog_upscale_uses_selected_source_and_prompt_free_schema(self):
        from PIL import Image
        image = self.root / 'source.png'
        Image.new('RGB', (12, 10), 'blue').save(image)
        media = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
        (self.root / 'upload.json').write_bytes(c.encoded({'mediaUUID': media}))
        task = {'route': 'upscale', 'execution': 'external'}
        upscale = {'source': 'source.png', 'scale_factor': 4, 'settings': {}, 'guidance_prompt': None,
                   'render_intent': {'artifact_type': 'render-intent', 'execution_mode': 'upscale'}}
        external = external_inputs.template()
        external['image_input'] = {'artifact_type': 'image-input-plan', 'external_request': None,
            'references': [{'id': 'upscale-source', 'transport': {'value': media,
                'evidence': {'path': 'upload.json', 'locator': '$["mediaUUID"]'}}}]}
        choices = {'target': {'kind': 'catalog', 'model': 'real-esrgan', 'service': 'runware'},
            'authoring': {'task': copy.deepcopy(task), 'upscale': upscale}, 'external': external}
        with self.source.using():
            projected = target.project(choices, task, self.root, self.reader, 'built', source=self.source)
            self.assertEqual(projected['unresolved'], [])
            files, report = external_inputs.build(projected['choices']['external'], task, self.reader,
                self.root, 'built', b'Enlarge the actual selected image.', derived_files=projected['files'])
            binding = image_input.validate(c.decode(files['image-input.json']), self.root,
                read=lambda path: (files[path.removeprefix('built/')] if path.startswith('built/')
                                   else (self.root / path).read_bytes()))
            image_input.validate_binding(binding)
        self.assertEqual(report['request'], {'model': 'runware:504@1', 'upscaleFactor': 4,
                                             'inputs': {'image': media}})
        self.assertEqual(report['schema_validation']['mode'], 'target-schema')
        self.assertEqual(report['prompt_check']['state'], 'no-prompt')
        self.assertEqual(report['references'][0]['sha256'], c.sha256_file(image))
        invalid = copy.deepcopy(choices)
        invalid['authoring']['upscale']['scale_factor'] = 3
        with self.source.using(), self.assertRaisesRegex(Exception, 'scale factor'):
            target.project(invalid, task, self.root, InputEvidence(self.root), 'other', source=self.source)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
