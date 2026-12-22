"""Exercise stage selection and fresh continuation through the public input CLI."""
from __future__ import annotations

import copy
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import production_case_fixtures as cases
import production_fixtures as fixtures
import production_inputs as inputs
import production_operations as workflow
import production_reading_scope as reading_scope
import production_report_view as views
import route_reading
import studio_workspace as studio
import work_ledger
import production_change_scope as change_scope
import authoring_work
import test_production_adoption as adoption_cases
import test_production_pack_reference as pack_reference_cases


class AmendmentScopeTests(unittest.TestCase):
    """Exercise actual editable owners independently of source-delivery receipts."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='cpb-amend-scope-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        task = {'task_id': 'scope', 'production_id': 'scope', 'route': 'character-sheet',
            'features': ['recurring-identity', 'body-plan'], 'artifact': 'image',
            'execution': 'dispatcher', 'sources': [], 'criteria': [],
            'direction': {'purpose': 'Synthetic view', 'basis': []},
            'recording': {'slot': 'front'}}
        self.before = {'authoring_stage': 'depiction',
            'target': {'kind': 'catalog', 'model': 'synthetic:model', 'service': 'synthetic'},
            'authoring': {'task': task, 'delivery': {'content': 'Synthetic figure.', 'translation_notes': None},
                'documents': {'parameters': {'steps': 20}, 'production_spec': {
                    'subjects': [{'id': 'subject', 'domain': 'human', 'identity': {'name': 'Synthetic'},
                                  'pose_and_body_geometry': 'Front view.'}],
                    'scene': 'Empty studio.'}},
                'generation': {'count': 1, 'seed': 7, 'continuity': {'subject': 'recurring'},
                    'render_intent': {'execution_mode': 'generation'}},
                'references': None, 'upscale': None, 'source_files': {}},
            'external': None, 'visual': None, 'validation': None, 'reading': {'reading_key': None},
            'task_changes': {}}

    def scope(self, *, change, retain=(), edit=None):
        current = copy.deepcopy(self.before)
        if edit:
            edit(current)
        basis = authoring_work.begin_work(operation='amend', request='Synthetic amendment.',
            baseline=self.before)['basis']
        basis['change_scope'] = {'retain': list(retain), 'change': list(change)}
        scope = reading_scope.selection(self.root, current, current['authoring']['task'], basis=basis)
        return scope, current, basis

    def test_binary_rendering_source_is_reported_unresolved_without_its_bytes(self):
        image = b'\x89PNG\r\n\x1a\nSynthetic source.'
        basis = authoring_work.begin_work(operation='compose',
            sources={'bad-render': authoring_work.acquire_source(image, format='binary')},
            applications={'bad-render-use': {'source': 'bad-render', 'pointer': ''}})['basis']
        task = {'sources': [{'id': 'bad-render', 'role': 'render-intent', 'path': 'render.bin'}]}
        scope = {'stage': 'rendition'}
        current = inputs._current_input(self.root, 'work/draft/choices.json', self.before, basis, task,
            {'resolved_target': None, 'unresolved': []}, {}, [], scope, None)
        rendering = next(row for row in current['native_choices']['render_intents']
                         if row['owner'] == 'basis.applications.bad-render-use')
        self.assertEqual(rendering['unresolved'], 'The selected rendering document is binary.')
        self.assertNotIn(basis['sources']['bad-render']['data'], json.dumps(current))

    def test_retained_controls_detect_a_json_type_change_inside_parameters(self):
        self.before['authoring']['documents']['parameters'] = {'options': [False]}

        def edit(current):
            current['authoring']['documents']['parameters']['options'] = [0]

        scope, _, _ = self.scope(change=['rendition'], retain=['controls'], edit=edit)
        self.assertEqual(scope['observed_changes'], ['controls.parameters'])
        self.assertEqual(scope['change_conflicts'], ['controls'])

    def test_view_change_preserves_definition_and_stage_does_not_expand_it(self):
        def edit(current):
            current['authoring']['documents']['production_spec']['subjects'][0]['pose_and_body_geometry'] = 'Side view.'
        scope, current, basis = self.scope(change=['depiction.view'], retain=['identity', 'target'], edit=edit)
        self.assertEqual(scope['profiles'], ['amend-depiction'])
        self.assertEqual(scope['observed_changes'], ['depiction'])
        self.assertFalse(scope['change_conflicts'])
        current['authoring_stage'] = 'definition'
        selected = reading_scope.selection(self.root, current, current['authoring']['task'], basis=basis)
        self.assertEqual(selected['profiles'], scope['profiles'])

    def test_definition_and_view_edits_select_writing_before_the_rendition_changes(self):
        import execution_routes
        from knowledge_documents import DocumentReader

        self.before['authoring']['task'].update(route='generation', features=['prompt-dialect'])
        reader = DocumentReader(lambda name: (execution_routes.ROOT / name).read_bytes())
        writing = ('references/runtime/prompt-writing-guide', 'references/runtime/prompt-weighting')
        originals = {path: [section.metadata() for section in reader.acquire(path).sections] for path in writing}
        cases = (
            ('definition', 'amend-definition', {'identity': {'name': 'Revised synthetic subject'}}),
            ('depiction.view', 'amend-depiction', {'pose_and_body_geometry': 'Side view.'}),
        )
        for change, profile, revised_subject in cases:
            with self.subTest(change=change):
                def edit(current):
                    current['authoring']['documents']['production_spec']['subjects'][0].update(revised_subject)

                depiction_scope, current, basis = self.scope(change=[change], edit=edit)
                task = current['authoring']['task']
                self.assertEqual(depiction_scope['profiles'], [profile])
                depiction = execution_routes.resolve(task['route'], task['features'], execution=task['execution'],
                    authoring_scope=depiction_scope, document_reader=reader)
                self.assertFalse(set(writing) & depiction['section_owners'].keys())

                current['authoring_stage'] = reading_scope.next_stage(depiction_scope)
                self.assertEqual(current['authoring_stage'], 'rendition')
                rendition_scope = reading_scope.selection(self.root, current, task, basis=basis)
                self.assertEqual(rendition_scope['profiles'], [profile])
                self.assertEqual(current['authoring']['delivery'], self.before['authoring']['delivery'])
                rendition = execution_routes.resolve(task['route'], task['features'], execution=task['execution'],
                    authoring_scope=rendition_scope, document_reader=reader)
                selected = {row['document_id']: row['sections'] for row in rendition['reads']
                            if row['document_id'] in writing}
                self.assertEqual(selected, originals)

    def test_prompt_file_scope_expands_when_another_rendition_field_changes(self):
        def edit(current):
            current['authoring']['delivery']['content'] = 'A new rendering of the same subject.'
            current['authoring']['documents']['negative'] = 'A second visible subject.'
        scope, _, _ = self.scope(change=['rendition.prompt'], edit=edit)
        self.assertEqual(scope['observed_changes'], ['rendition'])
        import execution_routes
        scope['stage'] = 'prepare'
        result = execution_routes.resolve('generation', execution='dispatcher', authoring_scope=scope)
        workflow = next(row for row in result['reads'] if row['document_id'] == 'references/runtime/production-workflow')
        self.assertIn('edit-and-produce-the-requested-artifact', {row['section_id'] for row in workflow['sections']})

    def test_prompt_only_classification_is_independent_of_other_changed_owners(self):
        def edit(current):
            current['authoring']['delivery']['content'] = 'A changed synthetic figure.'
            current['authoring']['documents']['parameters']['steps'] = 21
            current['authoring']['task']['recording']['slot'] = 'side'
        scope, current, basis = self.scope(
            change=['rendition.prompt', 'controls.parameters', 'recording.slot'], edit=edit)
        self.assertEqual(scope['observed_changes'], ['controls.parameters', 'recording', 'rendition.prompt'])
        self.assertEqual(scope['profiles'], ['amend-controls', 'amend-recording', 'amend-rendition'])
        for _ in range(3):
            self.assertEqual(reading_scope.selection(self.root, current,
                current['authoring']['task'], basis=basis), scope)
        current['authoring']['documents']['negative'] = 'A second visible subject.'
        expanded = reading_scope.selection(self.root, current, current['authoring']['task'], basis=basis)
        self.assertEqual(expanded['observed_changes'], ['controls.parameters', 'recording', 'rendition'])

    def test_actual_definition_edit_enlarges_scope_and_reports_retention_conflict(self):
        def edit(current):
            current['authoring']['documents']['production_spec']['subjects'][0]['identity']['name'] = 'Changed'
        scope, current, _ = self.scope(change=['depiction.view'], retain=['identity'], edit=edit)
        self.assertEqual(scope['profiles'], ['amend-definition', 'amend-depiction'])
        self.assertEqual(scope['change_conflicts'], ['identity'])
        report = reading_scope.projection(current, current['authoring']['task'], [], scope=scope)
        self.assertFalse(report['structural_ready'])
        self.assertIn('work-basis.json', report['unresolved'][0]['required_action'])

    def test_literal_edit_scope_compares_the_entire_rendition_and_other_owners(self):
        request = json.dumps({'replace_text': {'old': 'figure', 'new': 'statue'}, 'reason': 'Correct one noun.'})
        basis = authoring_work.begin_work(operation='amend', request=request, baseline=self.before)['basis']
        basis['change_scope'] = {'retain': [], 'change': ['rendition']}
        current = copy.deepcopy(self.before)
        authored = current['authoring']
        authored['delivery']['content'] = 'Synthetic statue.'
        def observed():
            return reading_scope.selection(self.root, current, authored['task'], basis=basis)['observed_changes']
        self.assertEqual(observed(), ['rendition.passage'])
        authored['delivery']['content'] += ' Extra.'
        self.assertEqual(observed(), ['rendition'])
        authored['delivery']['content'] = 'Synthetic statue.'
        authored['delivery']['translation_notes'] = 'Revised translation.'
        self.assertEqual(observed(), ['rendition'])
        authored['generation']['seed'] = 42
        self.assertEqual(observed(), ['controls.parameters', 'rendition'])

    def test_parameter_file_bytes_select_only_control_knowledge(self):
        (self.root / 'parameters.json').write_bytes(c.encoded({'steps': 30}))
        def edit(current):
            current['authoring']['documents']['parameters'] = {'file': 'parameters.json'}
        scope, current, _ = self.scope(change=['controls.parameters'], retain=['identity', 'finish'], edit=edit)
        self.assertEqual(scope['profiles'], ['amend-controls'])
        self.assertEqual(scope['observed_changes'], ['controls.parameters'])
        self.assertFalse(reading_scope.matches({'changes_any': ['controls', 'controls.render-intent']}, scope))
        self.assertEqual(reading_scope.initial_stage(scope['change_scope']), 'rendition')
        current['authoring_stage'] = 'rendition'
        report = reading_scope.projection(current, current['authoring']['task'], [], scope=scope)
        self.assertEqual(report['remaining_stages'], ['prepare'])

    def test_resolution_instruction_keeps_finish_but_remains_a_control_change(self):
        from render_contract_lib import validate_intent
        from state_protocol import read_schema, validate_against_schema
        schema = read_schema(Path(__file__).resolve().parents[1] / 'schemas/render-intent.schema.json')
        original = copy.deepcopy(self.before)
        for owner in ('generation', 'specification', 'applied-render-intent'):
            with self.subTest(owner=owner):
                self.before = copy.deepcopy(original)
                self.before['authoring']['generation'].pop('render_intent')

                def set_render(current, value):
                    validate_intent(value, prompt='Synthetic figure.')
                    self.assertEqual(validate_against_schema(value, schema), [])
                    if owner == 'generation':
                        current['authoring']['generation']['render_intent'] = value
                    elif owner == 'specification':
                        current['authoring']['documents']['production_spec']['render_intent'] = value
                    else:
                        raw = c.encoded(value)
                        path = 'render-' + c.digest(raw) + '.json'
                        (self.root / path).write_bytes(raw)
                        current['authoring']['task'].update(execution='external', sources=[{
                            'id': 'rendering', 'path': path, 'role': 'render-intent',
                            'disposition': 'applied', 'locator': 'Complete rendering declaration',
                            'reason': 'Selected rendering for the synthetic image.'}])
                        current['authoring']['source_files'][path] = c.digest(raw)

                render = {'artifact_type': 'render-intent', 'execution_mode': 'text-to-image',
                    'preset': None, 'axes': {'linework': 'continuous contours'},
                    'presentation': 'single illustration',
                    'selection': {'chosen_by': 'user', 'reason': 'Synthetic rendering choice.'},
                    'prompt_expression': 'Synthetic figure.', 'regional_overrides': []}
                set_render(self.before, copy.deepcopy(render))
                resolution = {'quote': 'Please use a portrait canvas.', 'width': 896, 'height': 1152}

                def edit(current):
                    set_render(current, {**render, 'resolution_request': resolution})

                scope, current, basis = self.scope(change=['controls.parameters'], retain=['finish', 'references'], edit=edit)
                self.assertEqual(scope['observed_changes'], ['controls.parameters'])
                self.assertEqual(scope['profiles'], ['amend-controls'])
                self.assertFalse(scope['change_conflicts'])
                self.assertFalse(reading_scope.matches({'changes_any': ['controls.render-intent']}, scope))

                basis['change_scope'] = {'retain': ['controls'], 'change': ['rendition']}
                scope = reading_scope.selection(self.root, current, current['authoring']['task'], basis=basis)
                self.assertEqual(scope['change_conflicts'], ['controls'])

                set_render(current, {**render, 'resolution_request': resolution,
                                     'axes': {'linework': 'broken contours'}})
                basis['change_scope'] = {'retain': ['finish'], 'change': ['controls.parameters']}
                scope = reading_scope.selection(self.root, current, current['authoring']['task'], basis=basis)
                self.assertEqual(scope['observed_changes'], ['controls.parameters', 'controls.render-intent'])
                self.assertEqual(scope['change_conflicts'], ['finish'])

    def test_reference_addition_reads_actual_carrier_and_only_reference_knowledge(self):
        (self.root / 'reference.bin').write_bytes(b'synthetic-carrier')
        def edit(current):
            current['authoring']['references'] = {'additional_references': [
                {'id': 'side', 'role': 'identity', 'source': {'kind': 'supplied-file',
                 'reference_id': 'side', 'resolved_path': 'reference.bin'}}], 'image_input': None}
        scope, _, _ = self.scope(change=['references'], retain=['identity'], edit=edit)
        self.assertEqual(scope['profiles'], ['amend-references'])
        self.assertEqual(scope['observed_changes'], ['references'])
        self.assertEqual(reading_scope.next_stage(scope), 'prepare')

    def test_target_changes_cannot_hide_behind_parameter_declaration(self):
        def edit(current):
            current['target']['model'] = 'synthetic:other'
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['identity'], edit=edit)
        self.assertEqual(scope['profiles'], ['amend-controls', 'retarget'])

    def test_an_explicit_execution_mode_change_has_its_own_amendment_owner(self):
        self.before['target']['execution_mode'] = 'text-to-image'
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['target'], edit=lambda current:
            current['target'].update(execution_mode='instruction-edit'))
        self.assertEqual(scope['observed_changes'], ['execution'])
        self.assertEqual(scope['profiles'], ['amend-controls', 'amend-execution'])
        self.assertEqual(scope['change_conflicts'], [])

    def test_route_and_features_select_contracts_without_claiming_content_changes(self):
        import execution_routes
        previous = reading_scope._selected_target_identity(self.root, self.before['target'],
            self.before['authoring']['task'], {})
        def edit(current):
            current['authoring']['task'].update(route='generation', features=['recurring-identity', 'geometry'])
        _, current, basis = self.scope(change=['depiction', 'references'],
            retain=['identity', 'target', 'finish', 'controls'], edit=edit)
        scope = reading_scope.selection(self.root, current, current['authoring']['task'], basis=basis,
            context={'derived_from': {'source_run': {'target_identity': previous}}})
        self.assertEqual(scope['observed_changes'], ['route'])
        self.assertEqual(scope['profiles'], ['amend-depiction', 'amend-references'])
        self.assertNotIn('target-change', scope['conditions'])
        self.assertFalse(scope['change_conflicts'])
        self.assertFalse(reading_scope.matches({'changes_any': ['controls.render-intent']}, scope))
        resolved = execution_routes.resolve('generation', current['authoring']['task']['features'],
            execution='dispatcher', authoring_scope=scope)
        for path in ('references/prompt-composition-geometry', 'references/camera-framing-contract'):
            source = next(row for row in resolved['reads'] if row['document_id'] == path)
            self.assertEqual(source['sections'], [section.metadata() for section in execution_routes.DocumentReader(lambda name: (execution_routes.ROOT / name).read_bytes()).acquire(path).sections])
            self.assertIn('feature:geometry', resolved['read_owners'][path])
        self.assertIn('references/runtime/image-generation', resolved['read_owners'])

    def test_revision_authoring_is_read_for_actual_wording_work(self):
        import execution_routes
        from knowledge_documents import DocumentReader
        reader = DocumentReader(lambda name: (execution_routes.ROOT / name).read_bytes())
        for changes, observed, expected in ((['rendition'], ['rendition.passage'], True),
                                             (['depiction'], [], True), (['recording.slot'], [], False),
                                             (['controls.parameters'], [], False)):
            with self.subTest(changes=changes):
                scope, _, _ = self.scope(change=changes)
                scope.update(stage='prepare', observed_changes=observed)
                resolved = execution_routes.resolve('generation', execution='dispatcher',
                    authoring_scope=scope, document_reader=reader)
                authoring = next(row for row in resolved['reads']
                                 if row['document_id'] == 'references/runtime/authoring-work')
                ids = [row['section_id'] for row in authoring['sections']]
                self.assertEqual('write-the-revised-image' in ids, expected)

    def test_combined_amendment_returns_complete_originals_at_their_owning_stage(self):
        import execution_routes
        from knowledge_documents import DocumentReader
        reader = DocumentReader(lambda name: (execution_routes.ROOT / name).read_bytes())
        features = ['body-plan', 'finishing', 'performance-language', 'unlisted-interface']
        writing = ['references/runtime/prompt-writing-guide', 'references/runtime/prompt-weighting',
                   'references/runtime/production-external-inputs']
        transport = {'bind-the-actual-transport', 'retain-source-and-carrier-evidence',
                     'bind-external-media', 'bind-a-hosted-carrier-url'}
        finishing = {
            'rendition': {'visual-construction-and-finishing', '1-purpose', '2-the-five-finishing-layers',
                          '8-resolve-competition-and-choose-a-realizable-method',
                          'carry-the-construction-through-the-selected-interface', '10-layer-specific-cautions'},
            'prepare': {'visual-construction-and-finishing', '1-purpose', '2-the-five-finishing-layers',
                        'carry-the-construction-through-the-selected-interface', '9-observation-contract',
                        '10-layer-specific-cautions'}}
        retained_morphology = {'morphology-and-species-contracts', '1-purpose', '2-ownership-and-precedence',
                              '14-identity-versus-state', '17-resolved-morphology-for-a-shot',
                              '19-which-authority-settles-what'}

        def complete(selected, document_id, section_ids=None):
            original = reader.acquire(document_id)
            self.assertEqual([row['section_id'] for row in selected[document_id]],
                             [section.section_id for section in original.sections
                              if section_ids is None or section.section_id in section_ids])
            for row in selected[document_id]:
                raw = original.section(row['section_id']).raw
                self.assertEqual((row['sha256'], row['size']), (c.digest(raw), len(raw)))

        for target_change in (False, True):
            changes = ['depiction', 'references', 'rendition'] + (['target'] if target_change else [])
            edit = (lambda current: current['target'].update(model='synthetic:next')) if target_change else None
            scope, _, _ = self.scope(change=changes, retain=['identity', 'finish'], edit=edit)
            if target_change:
                self.assertIn('retarget', scope['profiles'])
                self.assertIn('target-change', scope['conditions'])
            for stage in ('depiction', 'rendition', 'prepare', 'depiction'):
                with self.subTest(target_change=target_change, stage=stage):
                    current = {**scope, 'stage': stage}
                    resolved = execution_routes.resolve('generation', features, execution='external',
                        authoring_scope=current, document_reader=reader)
                    selected = {row['document_id']: row['sections'] for row in resolved['reads']}
                    complete(selected, 'references/performance-language-specification')
                    complete(selected, 'references/finishing-layers-specification', finishing.get(stage))
                    references = {row['section_id'] for row in selected['references/runtime/reference-delivery']}
                    rendering = {row['section_id'] for row in selected['references/runtime/render-contract']}
                    direction = {row['section_id'] for row in selected['references/runtime/production-direction']}
                    self.assertIn('reference-identities-and-coverage', references)
                    self.assertIn('read-the-models-guidance', rendering)
                    if stage == 'depiction':
                        self.assertFalse(set(writing) & selected.keys())
                        self.assertNotIn('author-the-consumed-reference-direction', references)
                        self.assertNotIn('prompt-input', rendering)
                        complete(selected, 'references/creative-core')
                        self.assertTrue({'choose-the-expression', 'choose-framing-from-the-intended-effect',
                            'form-a-prompt-from-an-image', 'record-the-production-direction'} <= direction)
                        morphology = {row['section_id'] for row in selected['references/morphology-and-species-contracts']}
                        self.assertTrue({'5-body-regions-and-topology', '6-counts-and-instance-identity',
                            '7-limbs-hands-feet-digits-claws-and-terminal-structures', '20-review-checklist'} <= morphology)
                    else:
                        for name in writing:
                            complete(selected, name)
                        self.assertIn('author-the-consumed-reference-direction', references)
                        self.assertIn('prompt-input', rendering)
                        complete(selected, 'references/morphology-and-species-contracts', retained_morphology)
                        self.assertEqual(direction, {'production-direction', 'carry-the-chosen-depiction-into-the-input',
                            'keep-authoring-context-out-of-consumer-instructions',
                            'read-and-apply-a-visual-source',
                            'carry-the-selected-image-contribution-into-the-input'})
                        if stage == 'rendition':
                            complete(selected, 'references/creative-core', {'creative-core', 'meaning-before-vocabulary'})
                        else:
                            self.assertNotIn('references/creative-core', selected)
                    self.assertEqual(transport & references, transport if stage == 'prepare' else set())

            for stage in ('depiction', 'rendition', 'prepare'):
                unresolved = {**scope, 'stage': stage,
                    'conditions': sorted(set(scope['conditions']) | {'unknown-sources'})}
                resolved = execution_routes.resolve('generation', features, execution='external',
                    authoring_scope=unresolved, document_reader=reader)
                selected = {row['document_id']: row['sections'] for row in resolved['reads']}
                for name in writing:
                    complete(selected, name)
                complete(selected, 'references/finishing-layers-specification')
                complete(selected, 'references/creative-core')
                references = {row['section_id'] for row in selected['references/runtime/reference-delivery']}
                self.assertTrue(transport <= references)
                morphology = {row['section_id'] for row in selected['references/morphology-and-species-contracts']}
                self.assertIn('7-limbs-hands-feet-digits-claws-and-terminal-structures', morphology)
                direction = {row['section_id'] for row in selected['references/runtime/production-direction']}
                self.assertTrue({'read-and-apply-a-visual-source',
                    'carry-the-chosen-depiction-into-the-input'} <= direction)
                construction = {'choose-the-expression', 'form-a-prompt-from-an-image',
                                'record-the-production-direction'}
                if stage == 'depiction':
                    self.assertTrue(construction <= direction)
                else:
                    self.assertFalse(construction & direction)

        for change in ('definition', 'controls.render-intent'):
            scope, _, _ = self.scope(change=[change])
            scope['stage'] = 'prepare'
            resolved = execution_routes.resolve('generation', features, execution='external',
                authoring_scope=scope, document_reader=reader)
            selected = {row['document_id']: row['sections'] for row in resolved['reads']}
            complete(selected, 'references/finishing-layers-specification')
            complete(selected, 'references/creative-core')
            if change == 'definition':
                complete(selected, 'references/morphology-and-species-contracts')

    def test_artifact_changes_keep_the_model_and_their_own_retention(self):
        scope, _, _ = self.scope(change=['references'], retain=['target', 'execution'],
            edit=lambda current: current['authoring']['task'].update(artifact='text'))
        self.assertEqual(scope['observed_changes'], ['execution'])
        self.assertEqual(scope['profiles'], ['amend-execution', 'amend-references'])
        self.assertEqual(scope['change_conflicts'], ['execution'])

    def test_an_executor_change_without_its_input_contract_remains_conservative(self):
        scope, _, _ = self.scope(change=['execution'], retain=['target'],
            edit=lambda current: current['authoring']['task'].update(execution='external'))
        self.assertEqual(scope['observed_changes'], ['execution', 'unknown'])
        self.assertEqual(scope['profiles'], sorted(change_scope.PROFILES))
        self.assertEqual(scope['comparison_notices'][0]['cause'], 'execution-input-contract-unavailable')

    def test_actual_external_target_fields_select_retarget_knowledge(self):
        self.before['authoring']['task']['execution'] = 'external'
        self.before['target'] = {'kind': 'external', 'model': {'target': {
            'model_identifier': 'synthetic:model', 'service': 'synthetic', 'operation': 'image'}}}
        previous = reading_scope._selected_target_identity(self.root, self.before['target'],
            self.before['authoring']['task'], {})
        for key, value in (('model_identifier', 'synthetic:other'), ('service', 'other'), ('operation', 'edit')):
            with self.subTest(key=key):
                _, current, basis = self.scope(change=['references'], retain=['target'],
                    edit=lambda current: current['target']['model']['target'].update({key: value}))
                scope = reading_scope.selection(self.root, current, current['authoring']['task'], basis=basis,
                    context={'derived_from': {'source_run': {'target_identity': previous}}})
                if key == 'operation':
                    self.assertNotIn('target-change', scope['conditions'])
                    self.assertEqual(scope['observed_changes'], ['execution'])
                    self.assertEqual(scope['profiles'], ['amend-execution', 'amend-references'])
                    self.assertEqual(scope['change_conflicts'], [])
                else:
                    self.assertIn('target-change', scope['conditions'])
                    self.assertEqual(scope['observed_changes'], ['target'])
                    self.assertEqual(scope['profiles'], ['amend-references', 'retarget'])
                    self.assertEqual(scope['change_conflicts'], ['target'])

    def test_compose_baseline_target_selection_has_the_same_read_and_compile_scope(self):
        import execution_routes
        baseline = copy.deepcopy(self.before)
        baseline['authoring']['task'].update(route='generation', execution='external',
                                              features=['unlisted-interface'])
        baseline['target'] = None
        baseline['external'] = None
        current = copy.deepcopy(baseline)
        current['authoring_stage'] = 'prepare'
        current['target'] = {'kind': 'catalog', 'model': 'synthetic:current',
                             'service': 'synthetic', 'operation': 'image'}
        task = copy.deepcopy(current['authoring']['task'])
        task.update(work_basis='work-basis.json', image_input='image-input.json')
        (self.root / 'image-input.json').write_bytes(c.encoded({'references': [], 'model': {
            'catalog_status': 'defined', 'catalog_model': 'synthetic:current',
            'target': {'service': 'synthetic', 'model_identifier': 'synthetic:wire', 'operation': 'image'}}}))

        def compare(previous, expected_change):
            baseline['target'] = previous
            basis = authoring_work.begin_work(operation='compose', request='Synthetic commission.',
                                               baseline=baseline)['basis']
            (self.root / 'work-basis.json').write_bytes(c.encoded(basis))
            (self.root / 'context.json').write_bytes(c.encoded({'task_content': task,
                'authoring_work': {'basis': 'work-basis.json'}}))
            (self.root / 'choices.json').write_bytes(c.encoded(current))
            issued, _ = reading_scope.from_choices(self.root, 'choices.json')
            compiled = reading_scope.from_task(self.root, task)
            self.assertEqual('target-change' in issued['conditions'], expected_change)
            self.assertEqual('target-change' in compiled['conditions'], expected_change)
            for scope in (issued, compiled):
                selected = execution_routes.resolve('generation', task['features'], execution='external',
                                                    authoring_scope=scope)
                evidence = next(row for row in selected['reads']
                                if row['document_id'] == 'references/runtime/model-evidence')
                section_ids = {row['section_id'] for row in evidence['sections']}
                self.assertEqual('compare-inputs-and-change-the-target' in section_ids, expected_change)
            # Deliver the actual choices-derived scope, then verify it against
            # the independently derived published-task scope as compilation does.
            delivered = route_reading.issue('generation', task['features'], execution='external',
                operation='prepare', studio=self.root, stream=io.StringIO(), authoring_scope=issued)
            route_reading.require_task_reading(route_reading.draft_record(delivered), task=task, studio=self.root)

        compare(None, False)
        compare({'kind': 'catalog', 'model': 'synthetic:current', 'service': 'synthetic'}, False)
        compare({'kind': 'catalog', 'model': 'synthetic:current', 'service': 'synthetic', 'operation': 'image'}, False)
        compare({'kind': 'catalog', 'model': 'synthetic:current', 'service': 'synthetic', 'operation': 'different'}, False)
        compare({'kind': 'catalog', 'model': 'synthetic:other', 'service': 'synthetic', 'operation': 'image'}, True)
        compare({'kind': 'catalog', 'model': 'synthetic:current', 'service': 'other', 'operation': 'image'}, True)
        compare({'kind': 'acquired', 'model_file': 'missing-prior-model.json', 'service': 'synthetic'}, True)

    def test_recording_only_starts_at_binding_and_keeps_existing_content(self):
        scope, _, _ = self.scope(change=['recording.slot'], retain=['identity', 'target'],
            edit=lambda current: current['authoring']['task']['recording'].update(slot='side'))
        self.assertEqual(scope['profiles'], ['amend-recording'])
        self.assertEqual(reading_scope.initial_stage(scope['change_scope']), 'prepare')

    def test_unreadable_actual_document_cannot_prove_retention(self):
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['identity'],
            edit=lambda current: current['authoring']['documents'].update(parameters={'file': 'absent.json'}))
        self.assertEqual(scope['profiles'], sorted(change_scope.PROFILES))
        self.assertIn('unknown', scope['observed_changes'])
        self.assertEqual(scope['comparison_notices'][0]['cause'], 'selected-owner-unreadable')

    def test_authored_context_field_is_not_a_generated_witness(self):
        self.before['authoring']['documents']['creative_intent'] = {'context': {'purpose': 'Initial'}}
        scope, _, _ = self.scope(change=['controls.parameters'],
            edit=lambda current: current['authoring']['documents']['creative_intent']['context'].update(purpose='Changed'))
        self.assertIn('amend-depiction', scope['profiles'])
        self.assertIn('depiction', scope['observed_changes'])

    def test_native_parameter_and_negative_fields_follow_explicit_request_paths(self):
        self.before['external'] = {'image_input': {'references': [],
            'external_request': {'prompt_field': ['sentence'], 'negative_field': ['avoid'],
                                 'model_field': ['engine']}},
            'request': {'sentence': None, 'engine': None, 'avoid': 'blur', 'native': {'quality': 2}},
            'source_files': {}, 'media_slots': []}
        scope, _, _ = self.scope(change=['controls.parameters'],
            edit=lambda current: current['external']['request']['native'].update(quality=3))
        self.assertEqual(scope['profiles'], ['amend-controls'])
        self.assertEqual(scope['observed_changes'], ['controls.parameters'])
        scope, _, _ = self.scope(change=['controls.parameters'],
            edit=lambda current: current['external']['request'].update(avoid='glare'))
        self.assertEqual(scope['profiles'], ['amend-controls', 'amend-rendition'])

    def test_vocabulary_evidence_change_is_rendition_not_a_model_or_numeric_control_change(self):
        (self.root / 'vocabulary-one.json').write_bytes(c.encoded({'words': ['first']}))
        (self.root / 'vocabulary-two.json').write_bytes(c.encoded({'words': ['second']}))
        self.before['external'] = {'image_input': {'references': [], 'external_request': {
            'prompt_field': ['sentence'], 'model_field': ['engine'],
            'vocabulary_record': {'path': 'vocabulary-one.json'}}},
            'request': {'sentence': 'A subject.', 'engine': 'synthetic:model',
                        'native': {'guidance': 3.5, 'steps': 20}},
            'source_files': {}, 'media_slots': []}
        scope, _, _ = self.scope(change=['rendition'], retain=['target', 'controls'], edit=lambda current:
            current['external']['image_input']['external_request']['vocabulary_record'].update(path='vocabulary-two.json'))
        self.assertEqual(scope['observed_changes'], ['rendition'])
        self.assertFalse(scope['change_conflicts'])

    def test_external_upload_and_prompt_mapping_changes_keep_their_owners(self):
        from semantic_edit_plan_smoke_test import setup_plan
        import production_external_inputs
        plan = setup_plan(self.root)
        self.before['external'] = production_external_inputs.draft(plan, c.load(self.root / 'request.json'), root=self.root)
        def uploaded(current):
            transport = current['external']['image_input']['references'][0]['transport']
            transport['value'] = 'synthetic-reupload'
            (self.root / 'reupload.json').write_bytes(c.encoded({'image_id': transport['value']}))
            transport['evidence'] = {'path': 'reupload.json', 'locator': 'whole synthetic response'}
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['references'], edit=uploaded)
        self.assertEqual(scope['profiles'], ['amend-controls', 'amend-references'])
        self.assertEqual(scope['change_conflicts'], ['references'])
        scope, _, _ = self.scope(change=['controls.parameters'], edit=lambda current:
            current['external']['image_input']['external_request'].update(prompt_field=['other_text']))
        self.assertEqual(scope['profiles'], ['amend-controls', 'retarget'])
        self.assertIn('target', scope['observed_changes'])

    def test_reference_decisions_outside_attachment_rows_are_compared(self):
        self.before['authoring']['references'] = {'additional_references': [], 'image_input': None,
            'reference_use_plan': {'items': [], 'surface_lighting': {'decision': 'Original'},
                                   'unavailable_record_uses': []}}
        scope, _, _ = self.scope(change=['controls.parameters'], edit=lambda current:
            current['authoring']['references']['reference_use_plan']['surface_lighting'].update(decision='Revised'))
        self.assertEqual(scope['profiles'], ['amend-controls', 'amend-references'])

    def test_upload_url_and_authored_negative_bytes_have_actual_change_owners(self):
        raw = b'synthetic-upload'
        (self.root / 'carrier.bin').write_bytes(raw)
        self.before['authoring']['task']['upload_sources'] = [{'file': 'carrier.bin', 'url': 'https://invalid.example/original'}]
        self.before['authoring']['source_files']['carrier.bin'] = c.digest(raw)
        scope, _, _ = self.scope(change=['controls.parameters'], edit=lambda current:
            current['authoring']['task']['upload_sources'][0].update(url='https://invalid.example/revised'))
        self.assertIn('references', scope['observed_changes'])
        raw = b'synthetic original negative'
        (self.root / 'negative.txt').write_bytes(raw)
        self.before['authoring']['task']['authored'] = {'prompt_field': ['text'], 'negative': {'path': 'negative.txt'}}
        self.before['authoring']['source_files']['negative.txt'] = c.digest(raw)
        (self.root / 'negative.txt').write_bytes(b'synthetic revised negative')
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['rendition'])
        self.assertIn('rendition', scope['observed_changes'])
        self.assertEqual(scope['change_conflicts'], ['rendition'])

    def test_identity_source_relocation_preserves_scope_but_bytes_and_authority_do_not(self):
        raw = c.encoded({'identity': 'Synthetic fixed definition'})
        (self.root / 'original.json').write_bytes(raw)
        (self.root / 'relocated.json').write_bytes(raw)
        source = {'id': 'canonical', 'path': 'original.json', 'role': 'definition', 'disposition': 'applied',
            'locator': 'whole source', 'reason': 'Synthetic definition authority.',
            'identity': {'subject_ids': ['subject'], 'selectors': [''], 'authority': {
                'reference': 'canonical', 'use_for': ['identity'], 'controls': ['identity'],
                'intended_influence': ['identity'], 'do_not_transfer': [],
                'subject_uses': [{'subject_id': 'subject', 'use': 'identity', 'priority': 1}]}}}
        self.before['authoring']['task']['sources'] = [source]
        self.before['authoring']['source_files']['original.json'] = c.digest(raw)
        def relocate(current):
            current['authoring']['task']['sources'][0]['path'] = 'relocated.json'
            current['authoring']['source_files']['relocated.json'] = c.digest(raw)
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['identity', 'source-authority'], edit=relocate)
        self.assertEqual(scope['profiles'], ['amend-controls'])
        self.assertEqual(scope['observed_changes'], [])
        (self.root / 'relocated.json').write_bytes(c.encoded({'identity': 'Changed definition'}))
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['identity'], edit=relocate)
        self.assertIn('amend-definition', scope['profiles'])
        self.assertIn('identity', scope['change_conflicts'])
        def authority(current):
            current['authoring']['task']['sources'][0]['identity']['authority']['controls'] = ['identity', 'pose']
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['source-authority'], edit=authority)
        self.assertIn('source-authority', scope['observed_changes'])
        self.assertIn('source-authority', scope['change_conflicts'])

    def test_basis_reference_replacement_uses_the_saved_baseline_witness(self):
        original = b'original synthetic reference'
        replacement = b'replaced synthetic reference'
        (self.root / 'original.txt').write_bytes(original)
        (self.root / 'replacement.txt').write_bytes(replacement)
        row = {'id': 'reference', 'path': 'original.txt', 'role': 'reference',
            'disposition': 'applied', 'locator': 'whole source',
            'reason': 'Synthetic reference.', 'applications': []}
        self.before['authoring']['task']['sources'] = [row]
        self.before['authoring']['source_files']['original.txt'] = c.digest(original)
        basis = authoring_work.begin_work(operation='amend', request='Synthetic amendment.',
            baseline=self.before)['basis']
        basis['sources'] = {'reference': authoring_work.acquire_source(original, origin={'source': row})}
        basis['change_scope'] = {'retain': ['references'], 'change': ['controls.parameters']}
        current = copy.deepcopy(self.before)
        current['authoring']['task']['sources'][0]['path'] = 'replacement.txt'
        current['authoring']['source_files'] = {'replacement.txt': c.digest(replacement)}
        basis['sources']['reference'] = authoring_work.acquire_source(replacement,
            origin={'source': current['authoring']['task']['sources'][0]})
        scope = reading_scope.selection(self.root, current, current['authoring']['task'], basis=basis)
        self.assertEqual(scope['observed_changes'], ['references'])
        self.assertEqual(scope['profiles'], ['amend-controls', 'amend-references'])
        self.assertEqual(scope['change_conflicts'], ['references'])

    def test_current_reference_bytes_override_an_unchanged_saved_measurement(self):
        raw = b'original-synthetic-carrier'
        (self.root / 'carrier.bin').write_bytes(raw)
        self.before['authoring']['references'] = {'additional_references': [
            {'id': 'side', 'role': 'identity', 'source': {'kind': 'supplied-file',
                'reference_id': 'side', 'resolved_path': 'carrier.bin'}}], 'image_input': None,
            'source_files': {'carrier.bin': {'sha256': c.digest(raw), 'media_type': 'image/png'}}}
        (self.root / 'carrier.bin').write_bytes(b'replaced-synthetic-carrier')
        scope, _, _ = self.scope(change=['controls.parameters'], retain=['references'])
        self.assertIn('amend-references', scope['profiles'])
        self.assertEqual(scope['change_conflicts'], ['references'])

    def test_unclassified_structured_field_expands_instead_of_being_ignored(self):
        scope, _, _ = self.scope(change=['controls.parameters'],
            edit=lambda current: current['authoring']['generation'].update(future_control={'value': 1}))
        self.assertEqual(scope['profiles'], sorted(change_scope.PROFILES))
        self.assertEqual(scope['comparison_notices'][0]['cause'], 'unclassified-structured-owner')

    def test_unscoped_existing_work_keeps_its_complete_authoring_contract(self):
        basis = authoring_work.begin_work(operation='amend', request='Synthetic amendment.',
            baseline=self.before)['basis']
        scope = reading_scope.selection(self.root, self.before, self.before['authoring']['task'], basis=basis)
        self.assertNotIn('change_scope', scope)

    def test_conflicting_or_unknown_declared_owners_are_not_silently_ignored(self):
        for value in ({'retain': ['identity'], 'change': ['definition']},
                      {'retain': [], 'change': ['guess-from-prompt']},
                      {'retain': [], 'change': []}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                reading_scope.validate_change_scope(value)

    def test_final_task_derives_the_same_actual_parameter_scope(self):
        scope, current, basis = self.scope(change=['controls.parameters'], retain=['identity', 'target'],
            edit=lambda value: value['authoring']['documents']['parameters'].update(steps=25))
        task = copy.deepcopy(current['authoring']['task'])
        generation = copy.deepcopy(current['authoring']['generation'])
        for name, value in current['authoring']['documents'].items():
            path = name + '.json'
            (self.root / path).write_bytes(c.encoded(value))
            generation[name] = path
        generation.update(model=current['target']['model'], service=current['target']['service'])
        (self.root / 'delivery.txt').write_text(current['authoring']['delivery']['content'], encoding='utf-8')
        (self.root / 'work-basis.json').write_bytes(c.encoded(basis))
        task.update(generation=generation, delivery={'path': 'delivery.txt', 'translation_notes': None},
                    work_basis='work-basis.json')
        final = reading_scope.from_task(self.root, task)
        self.assertEqual(final['profiles'], scope['profiles'])
        self.assertEqual(final['observed_changes'], scope['observed_changes'])
        specification = c.load(self.root / 'production_spec.json')
        specification['subjects'][0]['identity']['name'] = 'Changed outside the choices'
        (self.root / 'production_spec.json').write_bytes(c.encoded(specification))
        from production_diagnostics import ProductionError
        with self.assertRaises(ProductionError) as raised:
            reading_scope.from_task(self.root, task)
        self.assertIn('identity', str(raised.exception))


class CrossExecutorScopeTests(unittest.TestCase):
    """Transfer unchanged native values without merging distinct authored choices."""

    def setUp(self):
        from production_authoring import blank
        self.temporary = tempfile.TemporaryDirectory(prefix='cpb-cross-executor-scope-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        task = {'task_id': 'transfer', 'production_id': 'transfer', 'route': 'generation',
            'features': [], 'artifact': 'image', 'execution': 'dispatcher', 'sources': [],
            'criteria': [], 'direction': {'purpose': 'Synthetic unchanged transfer.', 'basis': []}}
        authored = blank(task)
        authored['delivery'] = {'content': 'Synthetic subject.', 'translation_notes': None}
        authored['documents'] = {'negative': 'blur', 'parameters': {'quality': 2, 'options': [False]},
                                 'retrieval_record': {'selected': ['subject'], 'settled': 'prior'}}
        authored['generation'] = {'count': 3, 'seed': 17, 'negative_transport': 'separate-field',
                                  'continuity': {'subject': 'one-off'}}
        self.before = {'authoring_stage': 'prepare', 'authoring': authored,
            'target': {'kind': 'catalog', 'model': 'synthetic:model', 'service': 'synthetic'},
            'external': None, 'task_changes': {}, 'visual': None, 'validation': None,
            'reading': {'reading_key': None}}
        self.current = copy.deepcopy(self.before)
        self.current['authoring']['task']['execution'] = 'external'
        self.current['authoring']['documents'] = {}
        self.current['authoring']['generation'] = {'continuity': {'subject': 'one-off'}}
        model = {'offerings': [{'service': 'synthetic', 'model_identifier': 'native:model',
            'execution_profile': {'modes': {'text-to-image': {'controls': {
                'randomizer': {'binding': 'dispatch-seed'}}}}}}]}
        (self.root / 'model.json').write_bytes(c.encoded(model))
        (self.root / 'vocabulary.json').write_bytes(c.encoded(
            {'selected': ['subject'], 'settled': 'current'}))
        self.current['target']['vocabulary_record'] = 'vocabulary.json'
        self.current['external'] = {'image_input': {'references': [], 'model': {
            'catalog_status': 'defined', 'catalog_model': 'synthetic:model',
            'target': {'service': 'synthetic', 'model_identifier': 'native:model'},
            'evidence': {'path': 'model.json', 'sha256': c.digest(c.encoded(model))}},
            'external_request': {'prompt_field': ['sentence'], 'negative_field': ['avoid'],
                'model_field': ['engine'], 'operation_field': ['action'],
                'count_field': ['outputs'], 'count': 3,
                'vocabulary_record': {'path': 'vocabulary.json'}}},
            'request': {'sentence': 'Synthetic subject.', 'avoid': 'blur', 'engine': 'native:model',
                'action': 'render', 'outputs': 3, 'randomizer': 17, 'quality': 2, 'options': [False]},
            'media_slots': [], 'source_files': {}, 'source_uploads': [], 'reference_delivery': None}
        self.basis = authoring_work.begin_work(operation='amend',
            request='Use a host tool for the same selected input.', baseline=self.before)['basis']
        self.basis['change_scope'] = {'retain': [name for name in change_scope.RETAIN_SCOPES
                                               if name not in {'target', 'execution'}],
                                    'change': ['execution']}

    def compare(self, current=None, basis=None):
        current = self.current if current is None else current
        return change_scope.evaluate(self.root, current, current['authoring']['task'],
                                     self.basis if basis is None else basis)

    def test_unregistered_contract_keeps_target_knowledge_for_equal_authored_content(self):
        result = self.compare()
        self.assertEqual(result['observed_changes'], ['execution', 'target'])
        self.assertEqual(result['profiles'], ['amend-execution', 'retarget'])
        self.assertEqual(result['change_conflicts'], [])
        self.assertEqual(result['comparison_notices'], [])

    def test_creative_native_control_and_identity_changes_still_conflict(self):
        edits = (
            ('positive', 'rendition', 'rendition',
             lambda value: value['external']['request'].update(sentence='Changed subject.')),
            ('negative', 'rendition', 'rendition',
             lambda value: value['external']['request'].update(avoid='glare')),
            ('seed', 'controls.parameters', 'controls',
             lambda value: value['external']['request'].update(randomizer=18)),
            ('quality', 'controls.parameters', 'controls',
             lambda value: value['external']['request'].update(quality=3)),
            ('boolean-type', 'controls.parameters', 'controls',
             lambda value: value['external']['request'].update(options=[0])),
            ('undeclared-native-field', 'controls.parameters', 'controls',
             lambda value: value['external']['request'].update(new_control='authored')),
            ('continuity', 'definition', 'identity',
             lambda value: value['authoring']['generation']['continuity'].update(subject='recurring')),
            ('missing-continuity', 'definition', 'identity',
             lambda value: value['authoring']['generation'].pop('continuity')),
        )
        for name, owner, retained, edit in edits:
            with self.subTest(name=name):
                current = copy.deepcopy(self.current)
                edit(current)
                result = self.compare(current)
                self.assertIn(owner, result['observed_changes'])
                self.assertEqual(result['change_conflicts'], [retained])
                self.assertEqual(result['comparison_notices'], [])
        current = copy.deepcopy(self.current)
        current['external']['request']['outputs'] = 2
        current['external']['image_input']['external_request']['count'] = 2
        self.assertEqual(self.compare(current)['change_conflicts'], ['controls'])

    def test_native_model_change_remains_a_target_change(self):
        basis = authoring_work.begin_work(operation='amend', baseline=self.current,
            request='Change a numeric setting only.')['basis']
        basis['change_scope'] = {'retain': ['target', 'controls'], 'change': ['recording']}
        current = copy.deepcopy(self.current)
        current['external']['request']['engine'] = 'native:other-model'
        result = self.compare(current, basis)
        self.assertEqual(result['observed_changes'], ['target'])
        self.assertEqual(result['change_conflicts'], ['target'])

    def test_operation_field_mapping_change_keeps_the_target_contract_owner(self):
        basis = authoring_work.begin_work(operation='amend', baseline=self.current,
            request='Change execution while retaining the native input contract.')['basis']
        basis['change_scope'] = {'retain': ['target', 'controls', 'rendition'], 'change': ['execution']}
        current = copy.deepcopy(self.current)
        request = current['external']['request']
        request['alternate_action'] = request.pop('action')
        current['external']['image_input']['external_request']['operation_field'] = ['alternate_action']
        result = self.compare(current, basis)
        self.assertEqual(result['observed_changes'], ['target'])
        self.assertEqual(result['change_conflicts'], ['target'])
        self.assertEqual(result['profiles'], ['amend-execution', 'retarget'])

    def test_added_reference_still_requires_its_declared_owner(self):
        raw = b'synthetic-reference-bytes'
        (self.root / 'reference.bin').write_bytes(raw)
        self.current['external']['image_input']['references'] = [{'id': 'ref', 'role': 'identity',
            'file': 'reference.bin', 'use_for': ['subject'], 'do_not_transfer': []}]
        result = self.compare()
        self.assertIn('references', result['observed_changes'])
        self.assertEqual(result['change_conflicts'], ['references'])

    def test_missing_native_binding_cannot_prove_unchanged_controls(self):
        self.current['external']['image_input'] = None
        result = self.compare()
        self.assertEqual(result['observed_changes'], ['unknown'])
        self.assertEqual(result['profiles'], sorted(change_scope.PROFILES))
        self.assertEqual(result['comparison_notices'][0]['cause'], 'selected-owner-unreadable')

    def test_external_generation_retains_continuity_without_dispatcher_controls(self):
        import production_input_preflight
        task = self.current['authoring']['task']
        self.assertEqual(production_input_preflight.generation_fields(self.root, self.current, task), [])
        self.current['authoring']['generation']['seed'] = 17
        gaps = production_input_preflight.generation_fields(self.root, self.current, task)
        self.assertEqual([row['field'] for row in gaps], ['authoring.generation.seed'])


class ProjectedCrossExecutorScopeTests(unittest.TestCase):
    """Read, inspect and compiled scope share the actual registered host mapping."""

    @classmethod
    def setUpClass(cls):
        from production_target_smoke_test import CatalogHostTests
        CatalogHostTests.setUpClass.__func__(cls)

    def setUp(self):
        from production_target_smoke_test import CatalogHostTests
        from production_authoring import blank
        import production_external_inputs
        CatalogHostTests.setUp(self)
        task = {'task_id': 'transfer', 'production_id': 'transfer', 'route': 'generation',
            'features': [], 'artifact': 'image', 'execution': 'dispatcher', 'sources': [],
            'criteria': [], 'direction': {'purpose': 'Synthetic unchanged transfer.', 'basis': []}}
        authored = blank(task)
        authored['delivery'] = {'content': 'A synthetic copper figure.', 'translation_notes': None}
        authored['documents'] = {'parameters': {'width': 1024, 'height': 1024,
                                              'settings': {'quality': 'medium'}}}
        authored['generation'] = {'count': 3, 'seed': None, 'continuity': {'subject': 'one-off'}}
        self.before = {'authoring_stage': 'prepare', 'authoring': authored,
            'target': {'kind': 'catalog', 'model': 'gpt-image-2.5-flare', 'service': 'runware'},
            'external': None, 'task_changes': {}, 'visual': None, 'validation': None,
            'reading': {'reading_key': None}}
        self.current = copy.deepcopy(self.before)
        self.current['authoring']['task']['execution'] = 'external'
        self.current['authoring']['documents'] = {}
        self.current['authoring']['generation'] = {'continuity': {'subject': 'one-off'}}
        self.current['external'] = production_external_inputs.template()
        self.current['external']['request'] = {'model': 'openai:gpt-image@2.5-flare',
            'positivePrompt': authored['delivery']['content'], 'numberResults': 3,
            **authored['documents']['parameters']}
        self.basis = authoring_work.begin_work(operation='amend', baseline=self.before,
            request='Use a host tool for the same selected input.')['basis']
        self.basis['change_scope'] = {'retain': [name for name in change_scope.RETAIN_SCOPES if name != 'execution'],
                                    'change': ['execution']}
        (self.root / 'work-basis.json').write_bytes(c.encoded(self.basis))
        (self.root / 'context.json').write_bytes(c.encoded({
            'task_content': self.current['authoring']['task'],
            'authoring_work': {'basis': 'work-basis.json'}}))
        (self.root / 'choices.json').write_bytes(c.encoded(self.current))

    def assert_transfer(self, result):
        self.assertEqual(result['observed_changes'], ['execution'])
        self.assertEqual(result['profiles'], ['amend-execution'])
        self.assertEqual(result['change_conflicts'], [])
        self.assertEqual(result['comparison_notices'], [])

    def test_unbound_draft_read_and_inspection_use_virtual_projected_evidence(self):
        import production_target
        original = copy.deepcopy(self.current)
        with self.source.using():
            projected = production_target.project(self.current, self.current['authoring']['task'],
                self.root, self.reader, 'built', source=self.source)
            self.assertEqual(projected['unresolved'], [])
            inspection = inputs.projected_scope(self.root, projected, self.reader, 'built', basis=self.basis)
            read, _ = reading_scope.from_choices(self.root, 'choices.json')
        self.assert_transfer(inspection)
        self.assert_transfer(read)
        self.assertEqual(self.current, original)
        self.assertIsNone(self.current['external']['image_input'])
        self.assertFalse((self.root / 'built').exists())
        self.assertFalse((self.root / 'view').exists())

    def test_execution_read_delivers_current_model_and_binding_without_unchanged_writing(self):
        features = ['generation-package', 'prompt-dialect', 'reference-delivery', 'render-contract', 'studio']
        with self.source.using():
            scope, task = reading_scope.from_choices(self.root, 'choices.json')
            self.assertNotIn('target-change', scope['conditions'])
            issued = route_reading.issue('generation', features, execution='external', studio=self.root,
                stream=io.StringIO(), operation='prepare', authoring_scope=scope,
                model=self.current['target']['model'], service=self.current['target']['service'])
        self.assertEqual(issued['row']['resources'], {})
        self.assertEqual(issued['row']['model']['id'], self.current['target']['model'])
        documents = {row['document_id']: row for row in issued['row']['documents']}
        self.assertTrue({'references/runtime/production-external-inputs',
            'references/runtime/production-permissions', 'references/runtime/production-preparation',
            'references/runtime/production-image-inputs',
            'references/runtime/render-contract'} <= set(documents))
        self.assertFalse({'references/runtime/prompt-writing-guide',
                          'references/runtime/prompt-weighting',
                          'references/runtime/reference-delivery',
                          'references/runtime/generation-package'} & set(documents))
        from knowledge_documents import DocumentReader
        reader = DocumentReader(lambda name: (inputs.ROOT / name).read_bytes())
        for path, document in documents.items():
            for section in document['sections']:
                self.assertEqual(section, reader.acquire(path).section(section['section_id']).metadata())

    def test_changed_model_mapping_schema_and_unreadable_evidence_keep_broader_knowledge(self):
        import production_target
        from input_evidence import InputEvidence

        def change_schema_type(value, files):
            document = c.decode(files['target/provider-schema.json'])

            def replace(value):
                items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else []
                for key, item in items:
                    if type(item) is bool:
                        value[key] = int(item)
                        return True
                    if type(item) is int and item in (0, 1):
                        value[key] = bool(item)
                        return True
                    if replace(item):
                        return True
                return False

            self.assertTrue(replace(document['schema']))
            files['target/provider-schema.json'] = c.encoded(document)

        edits = {
            'model': lambda value, files: value['external']['request'].update(model='another:native-model'),
            'mapping': lambda value, files: value['external']['image_input']['external_request'].update(
                prompt_field=['differentPrompt']),
            'syntax': lambda value, files: value['external']['image_input']['external_request'].update(
                prompt_syntax={**value['external']['image_input']['external_request']['prompt_syntax'],
                               'default': 'compel'}),
            'schema': lambda value, files: files.update({'target/provider-schema.json': c.encoded({'schema': {}})}),
            'schema-type': change_schema_type,
            'evidence': lambda value, files: files.pop('target/model.json'),
        }
        for name, edit in edits.items():
            with self.subTest(name=name), self.source.using():
                reader = InputEvidence(self.root)
                projected = production_target.project(self.current, self.current['authoring']['task'],
                    self.root, reader, 'built', source=self.source)
                edit(projected['choices'], projected['files'])
                scope = inputs.projected_scope(self.root, projected, reader, 'built', basis=self.basis)
                self.assertIn('retarget', scope['profiles'])
                self.assertTrue('target' in scope['observed_changes'] or 'unknown' in scope['observed_changes'])
                self.assertTrue(route_reading._knowledge_requirements({'authoring_scope': scope})['writing'])

    def test_prompt_change_still_requires_writing_and_retention_review(self):
        import production_target
        current = copy.deepcopy(self.current)
        current['external']['request']['positivePrompt'] = 'A changed synthetic figure.'
        with self.source.using():
            projected = production_target.project(current, current['authoring']['task'],
                self.root, self.reader, 'built', source=self.source)
            scope = inputs.projected_scope(self.root, projected, self.reader, 'built', basis=self.basis)
        self.assertEqual(scope['observed_changes'], ['execution', 'rendition'])
        self.assertEqual(scope['change_conflicts'], ['rendition'])
        self.assertEqual(scope['profiles'], ['amend-execution', 'amend-rendition'])
        self.assertTrue(route_reading._knowledge_requirements({'authoring_scope': scope})['writing'])

    def test_compiled_binding_reopens_without_treating_managed_task_identity_as_a_control(self):
        import image_input
        import production_external_inputs
        import production_target
        task = copy.deepcopy(self.current['authoring']['task'])
        prompt = self.current['authoring']['delivery']['content'].encode()
        with self.source.using():
            projected = production_target.project(self.current, task, self.root, self.reader,
                                                   'built', source=self.source)
            files, report = production_external_inputs.build(projected['choices']['external'], task,
                self.reader, self.root, 'built', prompt, derived_files=projected['files'])
            self.assertEqual(report['state'], 'materialized')
            for path, raw in files.items():
                destination = self.root / 'built' / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(raw)
            binding = image_input.validate(c.decode(files['image-input.json']), self.root, prepare_host_call=True)
            self.assertIn('taskUUID', binding['external_request']['request'])
            (self.root / 'prepared-binding.json').write_bytes(c.encoded(binding))
            (self.root / 'delivery.txt').write_bytes(prompt)
            task.update(image_input='prepared-binding.json', work_basis='work-basis.json',
                generation={'continuity': {'subject': 'one-off'}},
                delivery={'path': 'delivery.txt', 'translation_notes': None})
            first = reading_scope.from_task(self.root, task)
            previous_id = binding['external_request']['request']['taskUUID']
            adapter = image_input.external_transport(binding)
            changed = adapter.prepare_external_task(
                adapter.editable_external_request(binding['external_request']['request']),
                binding['model']['target']['operation'])
            self.assertNotEqual(changed['taskUUID'], previous_id)
            self.assertEqual(adapter.editable_external_request(changed),
                             adapter.editable_external_request(binding['external_request']['request']))
            renewed = copy.deepcopy(binding)
            renewed['external_request']['request'] = changed
            (self.root / 'prepared-binding.json').write_bytes(c.encoded(renewed))
            self.assert_transfer(reading_scope.from_task(self.root, task))
            from production_diagnostics import ProductionError
            for field, value, owner in [('model', 'different:native-model', 'target'),
                    ('positivePrompt', 'A different synthetic figure.', 'rendition'),
                    ('numberResults', 4, 'controls')]:
                with self.subTest(field=field):
                    altered = copy.deepcopy(binding)
                    altered['external_request']['request'][field] = value
                    if field == 'numberResults':
                        altered['external_request']['count'] = value
                    (self.root / 'prepared-binding.json').write_bytes(c.encoded(altered))
                    if field == 'positivePrompt':
                        with self.assertRaisesRegex(ValueError, 'external request text differs'):
                            reading_scope.from_task(self.root, task)
                        continue
                    with self.assertRaises(ProductionError) as raised:
                        reading_scope.from_task(self.root, task)
                    self.assertIn(owner, str(raised.exception))
        self.assert_transfer(first)


class ExternalRenderingScopeTests(unittest.TestCase):
    """Compare schema-valid applied documents through the public source projector."""

    def setUp(self):
        from production_authoring import blank
        self.temporary = tempfile.TemporaryDirectory(prefix='cpb-external-render-scope-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        task = {'task_id': 'external-scope', 'production_id': 'external-scope',
            'route': 'generation', 'features': [], 'artifact': 'image', 'execution': 'external',
            'sources': [], 'criteria': [], 'direction': {'purpose': 'Synthetic source comparison.', 'basis': []}}
        self.before = {'authoring_stage': 'rendition', 'authoring': blank(task),
            'target': {'kind': 'catalog', 'model': 'synthetic:model', 'service': 'synthetic'},
            'external': None, 'task_changes': {}, 'visual': None}
        self.before['authoring']['delivery']['content'] = 'Synthetic object with continuous contours.'
        self.initial_basis = authoring_work.begin_work(operation='compose',
            request='Keep the selected treatment. Please use a portrait canvas.')['basis']
        self.resolution = {'quote': 'Please use a portrait canvas.', 'width': 896, 'height': 1152}
        self.intent = {'artifact_type': 'render-intent', 'execution_mode': 'text-to-image'}
        self.finish = {**self.intent, 'preset': None, 'axes': {'linework': 'continuous contours'},
            'presentation': 'single illustration',
            'selection': {'chosen_by': 'user', 'reason': 'Synthetic declared treatment.'},
            'prompt_expression': 'continuous contours', 'regional_overrides': []}

    def apply(self, choices, basis, value, *, role='render-intent', pointer='', source='rendering'):
        import image_input
        import production_authoring_work
        from state_protocol import read_schema, validate_against_schema
        raw = c.encoded(value)
        row = {'id': source, 'path': source + '.json', 'role': role, 'disposition': 'applied',
            'locator': 'Selected complete document.', 'reason': 'Synthetic declared source.',
            'applications': [{'id': source + '-selection', 'pointer': pointer, 'subjects': [], 'requirement': False}]}
        basis = production_authoring_work.acquire_source_row(basis, row, raw)
        choices, files, _ = production_authoring_work.project(basis, choices, '.')
        for path, data in files.items():
            selected = self.root / path
            selected.parent.mkdir(parents=True, exist_ok=True)
            selected.write_bytes(data)
        selected = next(item for item in choices['authoring']['task']['sources'] if item['id'] == source)
        document = c.decode((self.root / selected['path']).read_bytes())
        image_input.validate_external_document(document, role)
        render = document['render_intent'] if role == 'production-spec' else document
        schema = read_schema(Path(__file__).resolve().parents[1] / 'schemas/render-intent.schema.json')
        self.assertEqual(validate_against_schema(render, schema), [])
        return choices, basis

    def amend(self, before, acquired, *, retain=('finish', 'references'), change=('controls.parameters',)):
        basis = authoring_work.begin_work(operation='amend', request=acquired['request'],
            baseline=before, sources=acquired['sources'], applications=acquired['applications'],
            subjects=acquired['subjects'], requirements=acquired['requirements'])['basis']
        basis['change_scope'] = {'retain': list(retain), 'change': list(change)}
        return basis

    def compare(self, choices, basis, *, read_source=None):
        return change_scope.evaluate(self.root, choices, choices['authoring']['task'], basis,
                                     read_source=read_source)

    def test_new_operation_and_resolution_source_preserves_unselected_finish(self):
        basis = self.amend(self.before, self.initial_basis, retain=('finish', 'references', 'target'))
        current, basis = self.apply(self.before, basis, {**self.intent, 'resolution_request': self.resolution})
        result = self.compare(current, basis)
        self.assertEqual(result['observed_changes'], ['controls.parameters'])
        self.assertEqual(result['profiles'], ['amend-controls'])
        self.assertEqual(result['change_conflicts'], [])
        self.assertEqual(result['comparison_notices'], [])
        basis['change_scope'] = {'retain': ['controls'], 'change': ['rendition']}
        self.assertEqual(self.compare(current, basis)['change_conflicts'], ['controls'])

    def test_rating_change_uses_the_parameter_owner_and_preserves_rendering(self):
        before, acquired = self.apply(self.before, self.initial_basis, {**self.intent, 'rating': 'general'})
        basis = self.amend(before, acquired, retain=('finish', 'references', 'target'))
        current, basis = self.apply(before, basis, {**self.intent, 'rating': 'sensitive'})
        result = self.compare(current, basis)
        self.assertEqual(result['observed_changes'], ['controls.parameters'])
        self.assertEqual(result['profiles'], ['amend-controls'])
        self.assertEqual(result['change_conflicts'], [])

    def test_saved_external_comparison_restores_applied_rating(self):
        import image_input
        import model_authoring_policy as policy
        from model_prompt_input_fixtures import prompt_input
        from test_model_authoring_policy import offering, selection

        rendering = {'artifact_type': 'render-intent', 'execution_mode': 'text-to-image',
                     'rating': 'general'}
        (self.root / 'spec.json').write_bytes(c.encoded({
            'target_model': 'synthetic:model', 'render_intent': rendering}))
        evidence = self.root / 'model-evidence.txt'
        evidence.write_bytes(c.encoded({'id': 'synthetic:model',
                                        'recommended_positive_prompt': 'masterpiece'}))
        model = {'catalog_status': 'defined', 'catalog_model': 'synthetic:model',
                 'target': {'service': 'synthetic', 'model_identifier': 'synthetic:model',
                            'operation': 'imageInference'},
                 'evidence': {'path': evidence.name, 'sha256': c.sha256_file(evidence), 'locator': 'whole'},
                 'prompt_input': prompt_input('tag-based', vocabularies=('test-vocabulary',)),
                 'prompt_dialect': 'test-family'}
        native = {'model': 'synthetic:model', 'positivePrompt': 'masterpiece, general, solo',
                  'negativePrompt': 'lowres', 'numberResults': 1,
                  'CFGScale': 6, 'steps': 30, 'width': 1024, 'height': 1024}
        external = {'file': 'request.json', 'model_field': ['model'], 'operation_field': None,
                    'count_field': ['numberResults'], 'count': 1,
                    'prompt_field': ['positivePrompt'], 'negative_field': ['negativePrompt'],
                    'prompt_syntax': {'default': 'sdEmbeds', 'control': None},
                    'authoring_policy': policy.binding(selection(), offering()),
                    'render_intent': rendering}
        plan = {'artifact_type': 'image-input-plan', 'model': model,
                'external_request': external}
        exact, rendered = image_input.resolve_request_text(
            plan, external, native, prompt='solo', recommended_positive='masterpiece')
        external.pop('render_intent')
        external.update(request=exact, reference_text=rendered)
        (self.root / 'plan.json').write_bytes(c.encoded(plan))
        (self.root / 'prompt.txt').write_text('solo', encoding='utf-8')
        task = copy.deepcopy(self.before['authoring']['task'])
        task.update(image_input='plan.json', generation={'production_spec': 'spec.json'},
                    delivery={'path': 'prompt.txt', 'translation_notes': None},
                    sources=[{'id': 'rendering', 'path': 'spec.json', 'role': 'production-spec',
                              'disposition': 'applied'}])
        self.assertEqual(rendered['channels']['prompt']['source_text'], 'solo')
        with patch('model_authoring_policy.render_channels', wraps=policy.render_channels) as rendered:
            result = reading_scope.task_selection(self.root, task,
                lambda path: (self.root / path).read_bytes(), compare_amend=True)
        self.assertEqual(rendered.call_args.kwargs['recommended_positive'], 'masterpiece')
        self.assertEqual(result['target']['model'], 'synthetic:model')

    def test_operation_change_has_a_control_owner_without_reopening_finish(self):
        before, acquired = self.apply(self.before, self.initial_basis, self.intent)
        basis = self.amend(before, acquired)
        current, basis = self.apply(before, basis, {**self.intent, 'execution_mode': 'image-to-image'})
        result = self.compare(current, basis)
        self.assertEqual(result['observed_changes'], ['controls.parameters'])
        self.assertEqual(result['change_conflicts'], [])
        basis['change_scope'] = {'retain': ['controls'], 'change': ['rendition']}
        self.assertEqual(self.compare(current, basis)['change_conflicts'], ['controls'])

    def test_applied_specification_changes_reach_their_actual_owners(self):
        import production_spec
        specification = production_spec.draft(model='synthetic:model', brief='Synthetic source comparison.',
            subject='subject', kind='human', render_intent=self.finish)
        specification['subjects'][0]['identity'] = {'name': 'Synthetic subject'}
        before, acquired = self.apply(self.before, self.initial_basis, specification, role='production-spec')
        cases = (
            ('rating', 'controls.parameters', 'finish',
             lambda value: value['render_intent'].update(rating='sensitive')),
            ('resolution', 'controls.parameters', 'finish',
             lambda value: value['render_intent'].update(resolution_request=self.resolution)),
            ('finish', 'controls.render-intent', 'finish',
             lambda value: value['render_intent']['axes'].update(linework='broken contours')),
            ('identity', 'definition', 'identity',
             lambda value: value['subjects'][0]['identity'].update(name='Changed synthetic subject')),
            ('depiction', 'depiction', 'depiction',
             lambda value: value['scene'].update(environment='A synthetic stage.')),
            ('target', 'target', 'target', lambda value: value.update(target_model='synthetic:other')),
        )
        for name, expected, retained, edit in cases:
            with self.subTest(owner=name):
                value = copy.deepcopy(specification)
                edit(value)
                basis = self.amend(before, acquired, retain=(retained, 'references'))
                current, basis = self.apply(before, basis, value, role='production-spec')
                result = self.compare(current, basis)
                self.assertEqual(result['observed_changes'], [expected])
                self.assertEqual(result['change_conflicts'], [] if expected == 'controls.parameters' else [retained])
                self.assertEqual(result['comparison_notices'], [])

    def test_editable_specification_supersedes_its_generated_template_path(self):
        import production_spec
        original = production_spec.draft(model='synthetic:model', brief='Synthetic source comparison.',
            subject='subject', kind='human', render_intent=self.finish)
        original['subjects'][0]['identity'] = {'name': 'Synthetic subject'}
        self.before['authoring']['documents']['production_spec'] = copy.deepcopy(original)
        retained = c.encoded(original)
        (self.root / 'earlier-generated-spec.json').write_bytes(retained)
        basis = self.amend(self.before, self.initial_basis,
            retain=('identity', 'target', 'finish', 'references'), change=('depiction', 'rendition.prompt'))
        current = copy.deepcopy(self.before)
        current['authoring']['documents']['production_spec']['scene']['environment'] = 'A revised synthetic setting.'
        current['authoring']['delivery']['content'] += ' Beside a copper railing.'
        task = copy.deepcopy(current['authoring']['task'])
        task['generation'] = {'production_spec': 'earlier-generated-spec.json'}
        result = change_scope.evaluate(self.root, current, task, basis)
        self.assertEqual(result['observed_changes'], ['depiction', 'rendition.prompt'])
        self.assertEqual(result['profiles'], ['amend-depiction', 'amend-rendition'])
        self.assertEqual(result['change_conflicts'], [])
        self.assertEqual(result['comparison_notices'], [])
        self.assertEqual((self.root / 'earlier-generated-spec.json').read_bytes(), retained)

    def test_editable_specification_keeps_independent_applied_conflicts(self):
        import production_spec
        original = production_spec.draft(model='synthetic:model', brief='Synthetic source comparison.',
            subject='subject', kind='human', render_intent=self.finish)
        before, acquired = self.apply(self.before, self.initial_basis, original,
                                      role='production-spec', source='independent-specification')
        before['authoring']['documents']['production_spec'] = copy.deepcopy(original)
        basis = self.amend(before, acquired, change=('depiction',))
        current = copy.deepcopy(before)
        current['authoring']['documents']['production_spec']['scene']['environment'] = 'A conflicting synthetic setting.'
        result = self.compare(current, basis)
        self.assertEqual(result['observed_changes'], ['unknown'])
        self.assertEqual(result['profiles'], sorted(change_scope.PROFILES))
        self.assertEqual(result['comparison_notices'][0]['cause'], 'selected-owner-unreadable')
        self.assertIn('conflicting applied Production Specifications', result['comparison_notices'][0]['message'])

    def test_source_pointer_uses_selected_bytes_and_retained_original(self):
        before, acquired = self.apply(self.before, self.initial_basis,
            {'intent': self.finish, 'unselected': 'original'}, pointer='/intent')
        source = next(row for row in before['authoring']['task']['sources'] if row['id'] == 'rendering')
        (self.root / source['path']).unlink()
        (self.root / source['origin']['path']).unlink()
        basis = self.amend(before, acquired)
        current, basis = self.apply(before, basis,
            {'intent': self.finish, 'unselected': 'changed sibling'}, pointer='/intent')
        self.assertEqual(self.compare(current, basis)['observed_changes'], [])
        current, basis = self.apply(current, basis,
            {'intent': {**self.finish, 'resolution_request': self.resolution}, 'unselected': 'changed sibling'},
            pointer='/intent')
        result = self.compare(current, basis)
        self.assertEqual(result['observed_changes'], ['controls.parameters'])
        self.assertEqual(result['change_conflicts'], [])
        self.assertEqual(result['comparison_notices'], [])

    def test_supplied_reader_owns_current_source_bytes(self):
        before, acquired = self.apply(self.before, self.initial_basis, self.finish)
        basis = self.amend(before, acquired)
        current, basis = self.apply(before, basis, {**self.finish, 'resolution_request': self.resolution})
        source = next(row for row in current['authoring']['task']['sources'] if row['id'] == 'rendering')
        captured = {source['path']: (self.root / source['path']).read_bytes()}
        changed = {**self.finish, 'resolution_request': self.resolution, 'axes': {'linework': 'broken contours'}}
        (self.root / source['path']).write_bytes(c.encoded(changed))
        result = self.compare(current, basis, read_source=lambda path: captured[path])
        self.assertEqual(result['observed_changes'], ['controls.parameters'])
        self.assertEqual(result['change_conflicts'], [])
        captured[source['path']] = c.encoded(changed)
        result = self.compare(current, basis, read_source=lambda path: captured[path])
        self.assertEqual(result['observed_changes'], ['controls.parameters', 'controls.render-intent'])
        self.assertEqual(result['change_conflicts'], ['finish'])

    def test_retained_source_hash_cannot_be_replaced_by_live_bytes(self):
        before, _ = self.apply(self.before, self.initial_basis, self.finish)
        basis = self.amend(before, self.initial_basis)
        source = next(row for row in before['authoring']['task']['sources'] if row['id'] == 'rendering')
        (self.root / source['path']).write_bytes(c.encoded({**self.intent, 'resolution_request': self.resolution}))
        result = self.compare(before, basis)
        self.assertEqual(result['observed_changes'], ['unknown'])
        self.assertEqual(result['comparison_notices'][0]['cause'], 'selected-owner-unreadable')
        self.assertIn('retained render-intent source differs from its acquired bytes',
                      result['comparison_notices'][0]['message'])

    def test_conflicting_applied_documents_remain_unresolved(self):
        import image_input
        import production_spec
        specification = production_spec.draft(model='synthetic:model', brief='Synthetic source comparison.',
            subject='subject', kind='human', render_intent=self.finish)
        before, acquired = self.apply(self.before, self.initial_basis, specification,
                                      role='production-spec', source='specification')
        basis = self.amend(before, acquired)
        current, basis = self.apply(before, basis, {**self.finish, 'axes': {'linework': 'broken contours'}})
        with self.assertRaisesRegex(ValueError, 'differs from the applied Production Specification'):
            image_input.external_render_intent(current['authoring']['task'], lambda path: (self.root / path).read_bytes())
        result = self.compare(current, basis)
        self.assertEqual(result['observed_changes'], ['unknown'])
        self.assertIn('differs from the applied Production Specification', result['comparison_notices'][0]['message'])


class ExternalAmendmentConvergenceTests(unittest.TestCase):
    """Exercise saved image editing through reading, binding and final compilation."""

    def setUp(self):
        from test_production_external_retarget import ExternalRetargetTests
        ExternalRetargetTests.setUp(self)

    def prepare_source(self):
        from test_production_external_retarget import ExternalRetargetTests
        ExternalRetargetTests.prepare_source(self)

    def test_prompt_amendment_reuses_complete_context_without_growing_scope(self):
        (self.root / 'amend-request.txt').write_text(
            'Keep the vase scene and replace the wall color with green.', encoding='utf-8')
        draft = inputs.draft_inputs(self.root, None, 'work/wording-amend', from_run=self.run,
            operation='amend', request_file='amend-request.txt', focus='supporting-setting',
            stage='prepare', change_scope={'retain': [], 'change': ['rendition.prompt']})
        path = draft['choices_file']
        choices = c.load(self.root / path)
        prompt = self.root / choices['authoring']['delivery']['file']
        prompt.write_text(prompt.read_text(encoding='utf-8') + ' The wall color is green.', encoding='utf-8')
        context = 'ab' * 16
        prior_scope, prior_documents = None, None
        for index in range(3):
            with self.subTest(iteration=index):
                scope, task, current = reading_scope.from_choices(self.root, path, include_choices=True)
                self.assertEqual(scope['observed_changes'], ['rendition.prompt'])
                self.assertEqual(scope['profiles'], ['amend-rendition'])
                if prior_scope is not None:
                    self.assertEqual(scope, prior_scope)
                reading = route_reading.read_page(route=task['route'], features=task['features'],
                    execution='external', operation='prepare', authoring_scope=scope,
                    studio=self.root, stream=io.StringIO(), reading_context=context,
                    page_bytes=10000000, choices_path=path, bind_choices=True,
                    choices_sha256=inputs.reading_choice_identity(current))
                self.assertIsNotNone(reading['reading'])
                self.assertTrue(reading['choices_binding']['bound'], reading['choices_binding'])
                if prior_documents is not None:
                    self.assertEqual(reading['issued']['row']['documents'], prior_documents)
                    self.assertEqual(reading['body'], [])
                    self.assertEqual(reading['progress']['same_context_new_bytes'], 0)
                    self.assertEqual(reading['progress']['reused_bytes'], reading['progress']['required_bytes'])
                observed = []
                derive = reading_scope.from_task

                def final_scope(root, final_task, **arguments):
                    result = derive(root, final_task, **arguments)
                    observed.append(result)
                    return result

                with patch.object(reading_scope, 'from_task', side_effect=final_scope):
                    compiled = inputs.compile_choices(self.root, path, persist=False)
                self.assertTrue(compiled.report['publishable'], compiled.report)
                self.assertTrue(observed)
                self.assertTrue(all(item == scope for item in observed), observed)
                prior_scope, prior_documents = scope, reading['issued']['row']['documents']
        fresh = route_reading.read_page(route=task['route'], features=task['features'],
            execution='external', operation='prepare', authoring_scope=scope,
            studio=self.root, stream=io.StringIO(), reading_context='cd' * 16,
            navigation=True, page_bytes=10000000)
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertEqual(fresh['progress']['remaining_bytes'], fresh['progress']['required_bytes'])


class RetainedAmendmentCompilationTests(unittest.TestCase):
    setUpClass = classmethod(adoption_cases.AdoptionTests.setUpClass.__func__)
    setUp = adoption_cases.AdoptionTests.setUp

    def test_route_change_requires_current_contract_and_preserves_final_target_validation(self):
        declaration = {'retain': ['identity', 'target', 'finish', 'controls'],
                       'change': ['depiction', 'references']}
        draft = inputs.draft_inputs(self.root, None, 'work/route-amend', from_run=self.run,
            operation='amend', change_scope=declaration)
        path = draft['choices_file']
        choices = c.load(self.root / path)
        choices['authoring']['task']['route'] = 'batch'
        choices['authoring_stage'] = 'prepare'
        cases.write(self.root / path, choices)
        before = inputs.compile_choices(self.root, path, persist=False)
        self.assertFalse(before.report['publishable'])
        view = inputs.authoring_view(self.root, path)
        scope, task = view['authoring_scope'], view['task']
        self.assertEqual(scope['observed_changes'], ['route'])
        self.assertEqual(scope['profiles'], ['amend-depiction', 'amend-references'])
        self.assertNotIn('target-change', scope['conditions'])
        self.assertTrue(any(row['code'] == 'TARGET_GUIDANCE_REQUIRED' for row in view['unresolved']))
        target = choices['target']
        issued = route_reading.issue(task['route'], task['features'], execution=task['execution'],
            studio=self.root, stream=io.StringIO(), operation='prepare', authoring_scope=scope,
            model=target['model'], service=target.get('service'))
        choices['reading']['reading_key'] = issued['reading_key']
        cases.write(self.root / path, choices)
        final_scopes = []
        derive = reading_scope.from_task
        def observe(root, task, **inputs):
            result = derive(root, task, **inputs)
            final_scopes.append(result)
            return result
        with patch.object(reading_scope, 'from_task', side_effect=observe):
            compiled = inputs.compile_choices(self.root, path, persist=False)
        self.assertTrue(compiled.report['publishable'], compiled.report)
        self.assertTrue(final_scopes)
        self.assertEqual(final_scopes[-1]['profiles'], ['amend-depiction', 'amend-references'])
        self.assertEqual(final_scopes[-1]['observed_changes'], ['route'])
        choices['target']['service'] = 'unselected-service'
        cases.write(self.root / path, choices)
        rejected = inputs.compile_choices(self.root, path, persist=False)
        self.assertFalse(rejected.report['publishable'])

    def test_actual_parameter_edit_prepares_with_the_same_narrow_final_scope(self):
        declaration = {'retain': ['identity', 'target', 'rendition', 'depiction', 'references', 'finish'],
                       'change': ['controls.parameters']}
        draft = inputs.draft_inputs(self.root, None, 'work/controls-amend', from_run=self.run,
            operation='amend', change_scope=declaration)
        path = draft['choices_file']
        choices = c.load(self.root / path)
        parameters = cases.read_document(self.root, choices, 'parameters')
        retained_prompt = (self.root / choices['authoring']['delivery']['file']).read_bytes()
        self.assertEqual(draft['current_input']['text']['prompt'].encode('utf-8'), retained_prompt)
        self.assertEqual(draft['current_input']['native_choices']['parameters'], parameters)
        self.assertEqual(draft['current_input']['target']['selection'], choices['target'])
        self.assertEqual(draft['current_input']['change_scope'], declaration)
        previous = parameters['steps']
        parameters['steps'] += 1
        cases.write_document(self.root, choices, 'parameters', parameters)
        choices.update(authoring_stage='prepare', reading={'reading_key': None})
        cases.write(self.root / path, choices)
        view = inputs.authoring_view(self.root, path)
        scope, task = view['authoring_scope'], view['task']
        self.assertEqual(view['current_input']['text']['prompt'].encode('utf-8'), retained_prompt)
        self.assertEqual(view['current_input']['native_choices']['parameters']['steps'], previous + 1)
        self.assertEqual(scope['profiles'], ['amend-controls'])
        self.assertEqual(scope['observed_changes'], ['controls.parameters'])
        self.assertFalse(scope['comparison_notices'])
        target = choices['target']
        issued = route_reading.issue(task['route'], task['features'], execution=task['execution'],
            studio=self.root, stream=io.StringIO(), operation='prepare', authoring_scope=scope,
            model=target['model'], service=target.get('service'))
        choices['reading']['reading_key'] = issued['reading_key']
        cases.write(self.root / path, choices)
        final_scopes = []
        derive = reading_scope.from_task
        def observe(root, task, **inputs):
            result = derive(root, task, **inputs)
            final_scopes.append(result)
            return result
        with patch.object(reading_scope, 'from_task', side_effect=observe):
            compiled = inputs.compile_choices(self.root, path, persist=False)
        self.assertTrue(compiled.report['publishable'], compiled.report)
        self.assertTrue(final_scopes)
        self.assertEqual(final_scopes[-1]['profiles'], ['amend-controls'])
        self.assertEqual(final_scopes[-1]['observed_changes'], ['controls.parameters'])
        self.assertFalse(final_scopes[-1]['change_conflicts'])
        self.assertFalse(final_scopes[-1]['comparison_notices'])
        self.assertEqual(cases.read_document(self.root, choices, 'parameters')['steps'], previous + 1)

    def test_recording_only_saved_amendment_keeps_rendition_and_controls(self):
        declaration = {'retain': ['target', 'controls', 'rendition'], 'change': ['recording.slot']}
        draft = inputs.draft_inputs(self.root, None, 'work/recording-amend', from_run=self.run,
            operation='amend', change_scope=declaration)
        path = draft['choices_file']
        choices = c.load(self.root / path)
        expected = (self.root / choices['authoring']['delivery']['file']).read_bytes()
        current = draft['current_input']
        self.assertEqual((draft['authoring_stage']['stage'], current['stage']), ('prepare', 'prepare'))
        self.assertEqual(current['text']['prompt'].encode('utf-8'), expected)
        self.assertEqual(current['native_choices']['parameters'], cases.read_document(self.root, choices, 'parameters'))
        self.assertEqual(current['target']['selection'], choices['target'])
        self.assertEqual(current['change_scope'], declaration)
        before = (self.root / path).read_bytes()
        inspected = inputs.inspect_inputs(self.root, choices_path=path)
        self.assertEqual(inspected['current_input']['text']['prompt'].encode('utf-8'), expected)
        self.assertEqual((self.root / path).read_bytes(), before)


class PackReferenceAmendmentCompilationTests(unittest.TestCase):
    def setUp(self):
        pack_reference_cases.PackReferenceRunTests.setUp(self)
        self.run = self.prepared_run

    test_pack_reference_parameter_amendment_keeps_its_actual_identity_owner = (
        RetainedAmendmentCompilationTests.test_actual_parameter_edit_prepares_with_the_same_narrow_final_scope)


class StageCliTests(unittest.TestCase):
    # Most cases own scope/JSON semantics. Cases that continue from a fresh
    # context or recover selected runtime paths opt into actual child processes.
    process_boundary = False

    def setUp(self):
        from catalog_retrieval import runtime
        self.temporary = tempfile.TemporaryDirectory(prefix='cpb-stage-inputs-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.enterContext(fixtures.scratch_home(self.base / 'home'))
        self.enterContext(runtime.using_pack_runtime(None))
        self.root = studio.init(self.base / 'studio', 'stage-inputs', 'Synthetic stage continuation')
        self.work = work_ledger.begin(self.root, 'Compose a synthetic local description.', ['Compose'])
        self.request = fixtures.current_request(self.root, 'Compose a synthetic scene of an empty workshop.')

    def command(self, name, *arguments):
        argv = [sys.executable, str(inputs.ROOT / 'scripts/production_workflow.py'), name,
                '--root', str(self.root), *arguments, '--view', 'full']
        return self.follow(argv)

    def follow(self, argv):
        completed = self.invoke(argv)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def invoke(self, argv):
        if self.process_boundary:
            return subprocess.run(argv, cwd=self.root, env=dict(os.environ), capture_output=True,
                                  text=True, encoding='utf-8', timeout=60, check=False)
        return fixtures.run_entrypoint(argv, cwd=self.root, env=dict(os.environ))

    def check_choices(self, path):
        result = self.invoke([sys.executable, str(inputs.ROOT / 'scripts/production_workflow.py'),
            'check', '--root', str(self.root), '--choices', path])
        return result.returncode, json.loads(result.stdout)

    def draft(self, directory='work/draft', *, execution='authored', focus='supporting-setting'):
        return self.command('draft-inputs', '--route', 'development' if execution == 'authored' else 'generation',
            '--artifact', 'text' if execution == 'authored' else 'image', '--execution', execution,
            '--operation', 'compose', '--request-file', self.request, '--focus', focus,
            '--out-dir', directory)

    def choose(self, path, stage):
        return self.command('stage-inputs', '--choices', path, '--stage', stage)

    def read(self, path):
        result = self.follow([sys.executable, str(inputs.ROOT / 'scripts/execution_routes.py'),
            'read', '--root', str(self.root), '--choices', path, '--page-bytes', '1000000'])
        self.assertEqual(result['body'], [])
        self.assertIsNone(result['reading'])
        self.assertEqual(result['progress']['reused_bytes'], 0)
        while result['reading'] is None:
            action = result['actions'].get('continue') or result['actions']['all']
            result = self.follow(action['argv'])
        return result

    def store_key(self, path, key):
        choices = c.load(self.root / path)
        choices['reading']['reading_key'] = key
        (self.root / path).write_bytes(c.encoded(choices))

    def sources(self, path):
        folder = self.root / Path(path).parent
        return {file.relative_to(folder).as_posix(): file.read_bytes()
                for file in folder.rglob('*') if file.is_file() and file != self.root / path}

    def test_new_text_and_image_drafts_start_with_definition(self):
        for execution, focus in (('authored', 'character'), ('external', 'character'),
                                 ('authored', 'supporting-setting'), ('external', 'supporting-setting')):
            with self.subTest(execution=execution, focus=focus):
                self.request = fixtures.current_request(self.root,
                    'Create a friendly adult wolf baker.' if focus == 'character'
                    else 'Compose a synthetic scene of an empty workshop.')
                drafted = self.draft('work/' + execution + '-' + focus, execution=execution, focus=focus)
                choices = c.load(self.root / drafted['choices_file'])
                self.assertEqual(choices['authoring_stage'], 'definition')
                self.assertEqual(drafted['authoring_stage']['stage'], 'definition')
                self.assertIsNone(choices['reading']['reading_key'])
                self.assertFalse(drafted['external_effect'])
                action = next(row for row in drafted['next_actions'] if row.get('operation') == 'read')
                bodies = []
                while action is not None:
                    completed = self.invoke(action['argv'])
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    body, control = completed.stdout.rsplit('\n=== READING CONTROL ===\n', 1)
                    self.assertIn(' | body bytes ', body)
                    bodies.append(body)
                    delivery = json.loads(control)
                    action = delivery['next_action']
                body = ''.join(bodies)
                for section in ('choose-framing-from-the-intended-effect',
                                'form-a-prompt-from-an-idea', 'record-the-production-direction'):
                    self.assertIn('references/runtime/production-direction#' + section + ' | body bytes ', body)
                self.assertEqual(delivery['progress']['remaining_bytes'], 0)
                record = c.load(self.root / delivery['reading']['record'])
                self.assertEqual(record['authoring_scope']['stage'], 'definition')
                route_reading.validate_record_content(record)

    def test_stage_actions_page_complete_sources_before_binding_the_reading(self):
        self.process_boundary = True
        path = self.draft(execution='external')['choices_file']
        for stage in ('rendition', 'prepare'):
            with self.subTest(stage=stage):
                report = self.follow([sys.executable, str(inputs.ROOT / 'scripts/production_workflow.py'),
                    'stage-inputs', '--root', str(self.root), '--choices', path, '--stage', stage, '--fresh-context'])
                action = report['next_action']
                self.assertEqual(action['args']['page-bytes'], 'auto')
                choices_before = c.load(self.root / path)
                bodies, pages = {}, 0
                while action is not None:
                    completed = self.invoke(action['argv'])
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    text, control = completed.stdout.encode('utf-8').rsplit(b'\n=== READING CONTROL ===\n', 1)
                    page_bytes = 0
                    for match in re.finditer(rb'^=== ([^\n]+) \| body bytes (\d+):(\d+) ===\n', text, re.M):
                        source, start, end = match.groups()
                        existing = bodies.setdefault(source.decode('utf-8'), bytearray())
                        self.assertEqual(len(existing), int(start))
                        size = int(end) - int(start)
                        existing.extend(text[match.end():match.end() + size])
                        page_bytes += size
                    self.assertGreater(page_bytes, 0)
                    self.assertLessEqual(page_bytes, route_reading.AUTO_TEXT_PAGE_BYTES)
                    delivery = json.loads(control)
                    if delivery['progress']['remaining_bytes']:
                        self.assertGreaterEqual(page_bytes, route_reading.AUTO_TEXT_PAGE_BYTES - 3)
                    pages += 1
                    self.assertEqual(delivery['reading_context'], report['reading_context']['id'])
                    self.assertEqual(delivery['progress']['reused_bytes'], 0)
                    self.assertEqual(delivery['progress']['delivered_bytes'], sum(map(len, bodies.values())))
                    action = delivery['next_action']
                    current = c.load(self.root / path)
                    self.assertEqual(current['authoring'], choices_before['authoring'])
                    if delivery['progress']['remaining_bytes']:
                        self.assertIsNone(delivery['reading'])
                        self.assertIsNone(current['reading']['reading_key'])
                        self.assertIsNotNone(action)
                    else:
                        self.assertIsNotNone(delivery['reading'])
                        self.assertTrue(delivery['choices_binding']['bound'])
                        self.assertEqual(current['reading']['reading_key'], delivery['reading']['key'])
                        self.assertIsNone(action)
                self.assertGreater(pages, 1)
                snapshot = c.load(self.root / 'work/reading-snapshots' / delivery['snapshot'] / 'snapshot.json')
                expected = {}
                for source in snapshot['bodies']:
                    name = (source['document_id'] + '#' + source['section_id']
                            if source['kind'] == 'document-section' else source.get('path', source['kind']))
                    expected[name] = (source['size'], source['sha256'])
                self.assertEqual({name: (len(body), c.digest(bytes(body))) for name, body in bodies.items()}, expected)
                self.assertEqual(delivery['progress']['required_bytes'], sum(map(len, bodies.values())))
                route_reading.validate_record_content(c.load(self.root / delivery['reading']['record']))

        report = self.follow([sys.executable, str(inputs.ROOT / 'scripts/production_workflow.py'),
            'stage-inputs', '--root', str(self.root), '--choices', path, '--stage', 'rendition', '--fresh-context',
            '--page-bytes', '12000', '--host-page-bytes', '6000'])
        action = report['next_action']
        for option, value in (('--page-bytes', '12000'), ('--host-page-bytes', '6000')):
            self.assertEqual(action['argv'][action['argv'].index(option) + 1], value)
        completed = self.invoke(action['argv'])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        text, control = completed.stdout.rsplit('\n=== READING CONTROL ===\n', 1)
        delivery = json.loads(control)
        self.assertEqual(delivery['progress']['delivered_bytes'], 6000)
        self.assertIsNone(delivery['reading'])
        continued = delivery['next_action']['argv']
        self.assertEqual(continued[continued.index('--page-bytes') + 1], '6000')

    def test_rendition_delivers_revision_guidance_for_compose_from_run(self):
        task = self.direct_task()
        self.scoped_task_reading(task, 'prepare')
        status, saved = self.direct_prepare()
        self.assertEqual(status, 0, saved)
        sources = {'fresh': ('--route', 'development', '--artifact', 'text', '--execution', 'authored'),
                   'retained': ('--from-run', saved['run'])}
        for kind, source in sources.items():
            with self.subTest(kind=kind):
                draft = self.command('draft-inputs', *source, '--operation', 'compose', '--stage', 'rendition',
                    '--request-file', self.request, '--focus', 'supporting-setting', '--out-dir', 'work/' + kind)
                choices = c.load(self.root / draft['choices_file'])
                basis = c.load(self.root / draft['current_input']['editable']['basis'])
                self.assertEqual(basis['baseline'] is not None, kind == 'retained')
                current = draft['current_input']
                self.assertIn(authoring_work.rendition_action('compose'), current['instruction'])
                prompt_path = self.root / choices['authoring']['delivery']['file']
                prompt_before = prompt_path.read_bytes()
                self.assertEqual(current['text']['prompt'].encode('utf-8'), prompt_before)
                index = self.follow([sys.executable, str(inputs.ROOT / 'scripts/execution_routes.py'), 'read',
                    '--root', str(self.root), '--choices', draft['choices_file'], '--fresh-context',
                    '--page-bytes', '1000000'])
                scope = index['metadata']['authoring_scope']
                self.assertEqual((scope['composition'], scope['stage']), ('compose', 'rendition'))
                document = next(row for row in index['index']
                                if row.get('document_id') == 'references/runtime/authoring-work')
                section = next((row for row in document['sections']
                                if row['section_id'] == 'write-the-revised-image'), None)
                self.assertEqual(section is not None, kind == 'retained')
                self.assertEqual('comparison-baseline' in scope['conditions'], kind == 'retained')
                if section is not None:
                    page = self.follow([*index['section_selection']['argv'], '--section', section['selector']])
                    body = ''.join(item['text'] for item in page['body']).encode('utf-8')
                    self.assertEqual(c.digest(body), section['content_sha256'])
                self.assertEqual(prompt_path.read_bytes(), prompt_before)

    def test_inspection_finishes_the_required_scope_after_an_explicit_section(self):
        drafted = self.draft()
        path = drafted['choices_file']
        original = self.sources(path)
        indexed = self.follow([sys.executable, str(inputs.ROOT / 'scripts/execution_routes.py'),
            'read', '--root', str(self.root), '--choices', path, '--page-bytes', '1000000', '--fresh-context'])
        self.assertEqual(indexed['mode'], 'index')
        section = self.follow([*indexed['section_selection']['argv'],
                               '--section', indexed['index'][0]['selector']])
        self.assertEqual(section['mode'], 'section')
        self.assertIsNone(section['actions']['continue'])
        self.assertGreater(section['progress']['remaining_bytes'], 0)
        unselected = self.command('inspect-inputs', '--choices', path)
        former_page = next(row for row in unselected['readings'] if row['snapshot'] == indexed['snapshot'])
        restarted = former_page['next_actions'][0]['argv']
        self.assertIn('--restart', restarted)
        self.assertTrue(unselected['reading_context']['fresh'])
        self.assertEqual(restarted[restarted.index('--reading-context') + 1], unselected['reading_context']['id'])
        self.assertNotIn(indexed['reading_context'], restarted)
        inspected = self.command('inspect-inputs', '--choices', path, '--reading-context', indexed['reading_context'])
        retained = next(row for row in inspected['readings'] if row['snapshot'] == indexed['snapshot'])
        completed = self.follow(retained['next_actions'][0]['argv'])
        self.assertEqual(completed['mode'], 'all')
        self.assertIsNotNone(completed['reading'])
        self.assertEqual(completed['progress']['remaining_bytes'], 0)
        delivered = sum(len(row['text'].encode('utf-8'))
                        for result in (section, completed) for row in result['body'])
        self.assertEqual(delivered, indexed['progress']['required_bytes'])
        record = c.load(self.root / completed['reading']['record'])
        route_reading.validate_record_content(record)
        self.assertEqual(self.sources(path), original)

    def test_prepare_repair_carries_explicit_context_until_bodies_are_bound(self):
        self.process_boundary = True
        self.direct_task()
        draft = self.command('draft-inputs', '--task', 'task.json', '--operation', 'compose',
            '--request-file', self.request, '--focus', 'supporting-setting', '--out-dir', 'work/ready',
            '--stage', 'rendition')
        path = draft['choices_file']

        def deliver(action):
            bodies = {}
            while True:
                result = self.invoke(action['argv'])
                self.assertEqual(result.returncode, 0, result.stderr)
                text, control = result.stdout.encode('utf-8').rsplit(b'\n=== READING CONTROL ===\n', 1)
                for match in re.finditer(rb'^=== ([^\n]+) \| body bytes (\d+):(\d+) ===\n', text, re.M):
                    source, start, end = match.groups()
                    existing = bodies.setdefault(source.decode('utf-8'), bytearray())
                    self.assertEqual(len(existing), int(start))
                    existing.extend(text[match.end():match.end() + int(end) - int(start)])
                delivery = json.loads(control)
                if delivery['reading'] is not None:
                    self.assertTrue(delivery['choices_binding']['bound'], delivery)
                    self.assertEqual(delivery['progress']['remaining_bytes'], 0)
                    self.assertEqual(delivery['progress']['delivered_bytes'], sum(map(len, bodies.values())))
                    return delivery, bodies
                action = delivery['next_action']

        writing = self.command('inspect-inputs', '--choices', path, '--fresh-context', '--page-bytes', '16000')
        first, known = deliver(writing['fresh_context_action'])
        context = writing['reading_context']['id']
        self.assertEqual(first['reading_context'], context)
        original = self.sources(path)
        prepare = [sys.executable, str(inputs.ROOT / 'scripts/production_workflow.py'), 'prepare',
                   '--root', str(self.root), '--choices', path]
        early = self.invoke([*prepare, '--reading-context', context, '--page-bytes', '16000'])
        self.assertNotEqual(early.returncode, 0)
        blocked = json.loads(early.stdout)
        self.assertEqual(blocked['next_action']['stage'], 'prepare')
        self.assertEqual(blocked['next_action']['args']['reading-context'], context)
        for view in (blocked, c.load(self.root / blocked['full_report'])):
            diagnostic = next(row for row in view['diagnostics'] if row['code'] == 'TARGET_GUIDANCE_REQUIRED')
            self.assertIn('next_action', diagnostic['required_action'])
        stage = self.follow(blocked['next_action']['argv'])
        self.assertEqual(stage['authoring_stage']['stage'], 'prepare')
        self.assertEqual(stage['next_action']['args']['reading-context'], context)
        continued, delta = deliver(stage['next_action'])
        self.assertEqual(continued['reading_context'], context)
        self.assertGreater(continued['progress']['reused_bytes'], 0)

        reopened = self.command('inspect-inputs', '--choices', path, '--fresh-context', '--page-bytes', '16000')
        fresh, all_bodies = deliver(reopened['fresh_context_action'])
        self.assertNotEqual(fresh['reading_context'], context)
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertEqual(fresh['progress']['delivered_bytes'], continued['progress']['required_bytes'])
        self.assertEqual(delta, {source: body for source, body in all_bodies.items() if known.get(source) != body})
        self.assertTrue(delta)
        self.assertEqual(self.sources(path), original)
        saved = self.follow([*prepare, '--reading-context', fresh['reading_context'], '--view', 'full'])
        self.assertTrue(saved['formal_run_created'])

    def test_stage_transitions_keep_sources_and_only_clear_a_changed_stage_key(self):
        drafted = self.draft()
        path = drafted['choices_file']
        reading = self.read(path)
        key = reading['reading']['key']
        original_sources = self.sources(path)
        original = c.load(self.root / path)
        for stage in ('definition', 'depiction', 'rendition', 'prepare'):
            with self.subTest(stage=stage):
                self.store_key(path, key)
                previous = c.load(self.root / path)
                report = self.choose(path, stage)
                changed = c.load(self.root / path)
                expected = copy.deepcopy(previous)
                if previous['authoring_stage'] != stage:
                    expected.update(authoring_stage=stage, reading={'reading_key': None})
                self.assertEqual(changed, expected)
                self.assertEqual(report['authoring_stage']['stage'], stage)
                self.assertEqual(self.sources(path), original_sources)
                self.assertEqual(changed['authoring'], original['authoring'])
                self.store_key(path, key)
                before = (self.root / path).read_bytes()
                self.choose(path, stage)
                self.assertEqual((self.root / path).read_bytes(), before)

    def test_saved_scoped_amendment_exposes_retained_text_and_author_only_image(self):
        task = self.direct_task()
        image = b'\x89PNG\r\n\x1a\nSynthetic acquired image source.'
        (self.root / 'board.png').write_bytes(image)
        task['sources'].append({'id': 'board', 'path': 'board.png', 'role': 'reference',
            'disposition': 'applied', 'locator': 'whole image', 'reason': 'Two selected visual uses.',
            'applications': [
                {'id': 'design', 'pointer': '', 'subjects': [], 'requirement': False,
                 'scope': 'Use the left side for materials.'},
                {'id': 'layout', 'pointer': '', 'subjects': [], 'requirement': False,
                 'scope': 'Use the right side for framing.'}]})
        fixtures.bind_work_basis(self.root, task, focus='supporting-setting')
        cases.write(self.root / 'task.json', task)
        expected = (self.root / 'delivery.txt').read_bytes()
        draft = self.command('draft-inputs', '--task', 'task.json', '--operation', 'amend',
            '--change', 'rendition.prompt', '--retain', 'references', '--request-file', self.request,
            '--focus', 'supporting-setting', '--out-dir', 'work/current-input')
        path = draft['choices_file']
        current = draft['current_input']
        self.assertEqual(current['text']['prompt'].encode('utf-8'), expected)
        self.assertEqual(current['change_scope'], {'retain': ['references'], 'change': ['rendition.prompt']})
        self.assertEqual(current['applications']['design']['scope'], 'Use the left side for materials.')
        self.assertEqual(current['applications']['layout']['scope'], 'Use the right side for framing.')
        self.assertEqual(current['sources']['board']['sha256'], c.digest(image))
        self.assertEqual((self.root / current['sources']['board']['path']).read_bytes(), image)
        self.assertNotIn('data', current['sources']['board'])
        self.assertEqual(current['references']['selections'], [])
        self.assertEqual(current['target']['state'], 'not-selected')
        self.assertIn('declared change scope', current['instruction'])
        self.assertIn(authoring_work.rendition_action('amend'), current['instruction'])

        # The default CLI view exposes the same current input and refreshes
        # the actual retained file without changing its bytes.
        command = [sys.executable, str(inputs.ROOT / 'scripts/production_workflow.py'),
                   'inspect-inputs', '--root', str(self.root), '--choices', path]
        summary = self.follow(command)
        self.assertEqual(summary['current_input']['text']['prompt'].encode('utf-8'), expected)
        self.assertEqual(summary['current_input']['applications'], current['applications'])
        self.assertEqual((self.root / c.load(self.root / path)['authoring']['delivery']['file']).read_bytes(), expected)
        refreshed = self.follow([*current['refresh_action']['argv'], '--view', 'full'])
        self.assertEqual(refreshed['current_input']['text']['prompt'].encode('utf-8'), expected)
        staged = self.follow([sys.executable, str(inputs.ROOT / 'scripts/production_workflow.py'),
                              'stage-inputs', '--root', str(self.root), '--choices', path, '--stage', 'prepare'])
        self.assertEqual(staged['current_input']['stage'], 'prepare')
        self.assertEqual(staged['current_input']['text']['prompt'].encode('utf-8'), expected)
        self.assertEqual(staged['current_input']['applications'], current['applications'])
        self.assertIn(authoring_work.rendition_action('amend', prepare=True),
                      staged['current_input']['instruction'])

    def test_rendition_inspection_shows_unfinished_native_reference_choices(self):
        draft = self.command('draft-inputs', '--route', 'generation', '--artifact', 'image',
            '--execution', 'external', '--operation', 'compose', '--request-file', self.request,
            '--focus', 'supporting-setting', '--stage', 'rendition', '--out-dir', 'work/selected')
        path = draft['choices_file']
        choices = c.load(self.root / path)
        self.assertIsNone(c.load(self.root / draft['current_input']['editable']['basis'])['baseline'])
        self.assertIn(authoring_work.rendition_action('compose'), draft['current_input']['instruction'])
        prompt = 'Previously authored detail.\n'
        (self.root / choices['authoring']['delivery']['file']).write_text(prompt, encoding='utf-8')
        (self.root / 'board.png').write_bytes(b'\x89PNG\r\n\x1a\nSynthetic board source.')
        rows = [{'id': 'pose', 'role': 'scene', 'file': 'board.png', 'use_for': ['pose'],
                 'do_not_transfer': ['identity']},
                {'id': 'palette', 'role': 'palette', 'file': 'board.png', 'use_for': ['palette'],
                 'do_not_transfer': ['pose']}]
        choices['external']['image_input'] = {'artifact_type': 'image-input-plan',
            'references': rows, 'external_request': None}
        choices['external']['request'] = {'width': 640, 'height': 960, 'count': 2, 'image': None}
        choices['external']['media_slots'] = [['image']]
        render = {'execution_mode': 'generation', 'rating': 'general',
                  'resolution_request': {'width': 640, 'height': 960}, 'preset': 'retained-finish'}
        cases.write_document(self.root, choices, 'production_spec', {'render_intent': render})
        cases.write(self.root / path, choices)
        inspected = self.command('inspect-inputs', '--choices', path)
        current = inspected['current_input']
        self.assertEqual(current['text']['prompt'].encode('utf-8'),
                         (self.root / choices['authoring']['delivery']['file']).read_bytes())
        self.assertIn(authoring_work.rendition_action('compose'), current['instruction'])
        self.assertEqual(current['references']['selections'][0]['choices']['references'], rows)
        self.assertEqual(current['native_choices']['external_request'], choices['external']['request'])
        self.assertEqual(current['native_choices']['external_media_slots'], [['image']])
        self.assertIn({'owner': 'authoring.documents.production_spec.render_intent', 'value': render},
                      current['native_choices']['render_intents'])
        self.assertEqual(current['target']['state'], 'not-selected')
        self.assertTrue(any(row['field'] == 'target' for row in current['unresolved']))
        self.assertTrue(any(row['field'] == 'external.image_input.external_request' for row in current['unresolved']))
        self.assertEqual([slot['reference_id'] for slot in current['references']['wording_slots']], ['pose', 'palette'])
        self.assertEqual((self.root / choices['authoring']['delivery']['file']).read_text(encoding='utf-8'), prompt)

        # Inspection does not assign an unregistered reference ID to the
        # editable selection or present a transient one as an existing marker.
        choices['external']['image_input']['references'][1].pop('id')
        cases.write(self.root / path, choices)
        second = self.command('inspect-inputs', '--choices', path)['current_input']
        self.assertNotIn('id', second['references']['selections'][0]['choices']['references'][1])
        self.assertEqual([slot['reference_id'] for slot in second['references']['wording_slots']], ['pose'])

    def test_current_input_distinguishes_virtual_projection_from_acquired_source_file(self):
        task = self.direct_task()
        original = {'a': 'selected text', 'b': 'unselected text'}
        cases.write(self.root / 'source.json', original)
        task['sources'].append({'id': 'source', 'path': 'source.json', 'role': 'reference',
            'disposition': 'applied', 'locator': 'whole source', 'reason': 'Selected source.',
            'applications': [{'id': 'selected', 'pointer': '', 'subjects': [], 'requirement': False,
                              'scope': 'Use only the current selection.'}]})
        fixtures.bind_work_basis(self.root, task, focus='supporting-setting')
        cases.write(self.root / 'task.json', task)
        draft = self.command('draft-inputs', '--task', 'task.json', '--operation', 'amend',
            '--change', 'rendition.prompt', '--request-file', self.request,
            '--focus', 'supporting-setting', '--out-dir', 'work/virtual')
        path = draft['choices_file']
        basis_path = self.root / 'work/virtual/work-basis.json'
        basis = c.load(basis_path)
        basis['applications']['selected']['pointer'] = '/a'
        cases.write(basis_path, basis)
        current = self.command('inspect-inputs', '--choices', path)['current_input']
        source = current['sources']['source']
        self.assertEqual(current['applications']['selected']['value'], original['a'])
        self.assertEqual(source['availability'], 'acquired-file')
        self.assertEqual(c.digest((self.root / source['path']).read_bytes()), source['sha256'])
        self.assertEqual((source['applied_state'], source['applied_path']), ('virtual', None))

        # An absent or changed on-disk original is never advertised as the
        # captured source. Its selected JSON remains available from the basis.
        choices = c.load(self.root / path)
        previous = next(row for row in choices['authoring']['task']['sources'] if row['id'] == 'source')
        candidates = {source['path'], source['original_path'], previous['path'],
                      (previous.get('origin') or {}).get('path')}
        for name in candidates - {None}:
            file = self.root / name
            if file.is_file():
                file.unlink()
        missing = self.command('inspect-inputs', '--choices', path)['current_input']
        self.assertEqual(missing['applications']['selected']['value'], original['a'])
        self.assertEqual((missing['sources']['source']['availability'], missing['sources']['source']['path']),
                         ('basis-only', None))

    def test_fresh_inspection_reacquires_the_current_stage_without_prior_knowledge(self):
        self.process_boundary = True
        path = self.draft()['choices_file']
        first = self.read(path)
        self.store_key(path, first['reading']['key'])
        self.choose(path, 'depiction')
        before = (self.root / path).read_bytes(), self.sources(path)
        report = self.command('inspect-inputs', '--choices', path)
        self.assertEqual(report['authoring_stage']['stage'], 'depiction')
        self.assertEqual(report['context']['input']['authoring_stage']['stage'], 'depiction')
        action = report['fresh_context_action']
        self.assertIn('--choices', action['argv'])
        self.assertNotIn('--known-reading', action['argv'])
        self.assertNotIn('--restart', action['argv'])
        fresh = self.follow([*action['argv'], '--view', 'json'])
        self.assertEqual(fresh['metadata']['authoring_scope']['stage'], 'depiction')
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertGreater(fresh['remaining_bytes'], 0)
        self.assertEqual((self.root / path).read_bytes(), before[0])
        self.assertEqual(self.sources(path), before[1])

    def test_saved_scope_without_choices_restarts_with_bounded_complete_delivery(self):
        self.process_boundary = True
        path = self.draft()['choices_file']
        scope, task = reading_scope.from_choices(self.root, path)
        self.root = studio.init(self.base / 'scope-only-studio', 'saved-scope', 'Synthetic saved scope')
        work_ledger.begin(self.root, 'Resume the saved reading scope.', ['Read'])
        first = route_reading.read_page(route=task['route'], features=task['features'],
            operation=reading_scope.operation(scope['stage'], task['execution']),
            execution=task['execution'], authoring_scope=scope, studio=self.root,
            ledger=self.root / 'work/reads.jsonl', stream=io.StringIO(), publish_record=True)
        inspected = self.command('inspect-inputs')
        retained = next(row for row in inspected['readings'] if row['snapshot'] == first['snapshot'])
        self.assertIsNone(retained['choices'])
        action = retained['fresh_context_action']
        self.assertIn('--restart', action['argv'])
        self.assertIn('--all', action['argv'])
        self.assertNotIn('--known-reading', action['argv'])
        fresh = self.follow(action['argv'])
        self.assertNotEqual(fresh['snapshot'], first['snapshot'])
        self.assertEqual(fresh['mode'], 'all')
        self.assertEqual(fresh['metadata']['authoring_scope'], scope)
        delivered = 0
        while True:
            self.assertEqual(fresh['progress']['reused_bytes'], 0)
            size = sum(len(row['text'].encode('utf-8')) for row in fresh['body'])
            self.assertGreater(size, 0)
            self.assertLessEqual(size, route_reading.DEFAULT_PAGE_BYTES)
            delivered += size
            if fresh['reading'] is not None:
                break
            self.assertIsNotNone(fresh['actions']['continue'])
            fresh = self.follow(fresh['actions']['continue']['argv'])
        self.assertEqual(delivered, fresh['progress']['required_bytes'])
        self.assertEqual(fresh['progress']['remaining_bytes'], 0)
        route_reading.validate_record_content(c.load(self.root / fresh['reading']['record']))

    def test_early_check_returns_incomplete_content_to_its_current_stage(self):
        path = self.draft()['choices_file']
        reading = self.read(path)
        self.store_key(path, reading['reading']['key'])
        original = (self.root / path).read_bytes(), self.sources(path)
        status, checked = self.check_choices(path)
        self.assertNotEqual(status, 0)
        self.assertFalse(checked['publishable'])
        self.assertFalse(checked['formal_run_created'])
        self.assertTrue(any(row.get('field') == 'authoring.delivery.content'
                            for row in checked['diagnostics']))
        self.assertTrue(any(row.get('code') == 'TARGET_GUIDANCE_REQUIRED'
                            for row in checked['diagnostics']))
        self.assertEqual(checked['next_action'].get('command'), 'inspect-inputs')
        resumed = self.follow(checked['next_action']['argv'])
        self.assertEqual(resumed['authoring_stage']['stage'], 'definition')
        self.assertFalse(resumed['authoring_stage']['final_inputs_ready'])
        self.assertEqual((self.root / path).read_bytes(), original[0])
        self.assertEqual(self.sources(path), original[1])

    def test_check_still_advances_complete_content_to_final_scope(self):
        self.direct_task()
        drafted = self.command('draft-inputs', '--task', 'task.json', '--operation', 'compose',
            '--request-file', self.request, '--focus', 'supporting-setting', '--out-dir', 'work/ready')
        path = drafted['choices_file']
        reading = self.read(path)
        self.store_key(path, reading['reading']['key'])
        status, checked = self.check_choices(path)
        self.assertNotEqual(status, 0)
        self.assertFalse(checked['publishable'])
        self.assertFalse(checked['formal_run_created'])
        self.assertEqual(checked['next_action']['stage'], 'prepare')
        resumed = self.follow(checked['next_action']['argv'])
        self.assertEqual(resumed['authoring_stage']['stage'], 'prepare')
        final = self.read(path)
        self.store_key(path, final['reading']['key'])
        status, checked = self.check_choices(path)
        self.assertEqual(status, 0, checked)
        self.assertTrue(checked['publishable'])

    def test_new_action_slice_requires_its_undelivered_contract(self):
        path = self.draft()['choices_file']
        self.choose(path, 'depiction')
        first = self.read(path)
        self.store_key(path, first['reading']['key'])
        choices = c.load(self.root / path)
        choices['authoring']['task']['direction']['action_slice'] = {
            'phase': 'A fixture shutter is midway through closing.',
            'before': 'The fixture shutter was open.', 'after': 'The fixture shutter is closed.',
            'relations': [], 'not_verified': ['No image observation is claimed.']}
        (self.root / path).write_bytes(c.encoded(choices))
        report = self.command('inspect-inputs', '--choices', path)
        self.assertIn('action-slice', report['authoring_scope']['conditions'])
        diagnostics = report['authoring_stage']['unresolved']
        missing = [row for row in diagnostics if row.get('code') == 'TARGET_GUIDANCE_REQUIRED']
        self.assertTrue(missing, diagnostics)
        action = missing[0]['next_action']
        self.assertIn(path, action['argv'])
        fresh = self.follow([*action['argv'], '--view', 'json'])
        self.assertIn('action-slice', fresh['metadata']['authoring_scope']['conditions'])
        current = self.read(path)
        self.store_key(path, current['reading']['key'])
        restored = self.command('inspect-inputs', '--choices', path)
        self.assertFalse(any(row.get('code') == 'TARGET_GUIDANCE_REQUIRED'
                             for row in restored['authoring_stage']['unresolved']))

    def test_summary_keeps_every_current_answer_and_locates_later_stage_omissions(self):
        current = [{'field': 'definition.' + str(number), 'code': 'CURRENT_ANSWER',
                    'message': 'Answer this actual definition field.'} for number in range(12)]
        later = [{'field': 'prepare.' + str(number), 'code': 'LATER_INPUT',
                  'message': 'Resolve this final input when preparing.'} for number in range(35)]
        stage = {'stage': 'definition', 'purpose': 'Establish the fixture definition.',
            'structural_ready': False, 'final_inputs_ready': False, 'unresolved': current, 'pending': later,
            'meaning': 'No artistic completion is inferred.'}
        row = {'state': 'choices', 'kind': 'draft-inputs', 'directory': 'work/draft',
            'choices': 'work/draft/choices.json', 'current': True, 'unresolved': current + later,
            'authoring_stage': stage, 'next_actions': []}
        report = {'state': 'authoring-state', 'task_id': self.work['task_id'], 'inputs': [row],
            'authoring_stage': stage, 'context': {'work': {}, 'input': row}, 'next_actions': []}
        result = views.authoring_state(self.root, report)
        self.assertEqual({row['field'] for row in result['diagnostics']}, {row['field'] for row in current})
        for displayed in (result['authoring_stage'], result['inputs'][0]['authoring_stage'],
                          result['context']['input']['authoring_stage']):
            self.assertEqual(displayed['pending_summary']['total'], len(later))
            self.assertIn('/authoring_stage/pending', displayed['pending_summary']['full_report'])
            self.assertEqual(len(displayed['diagnostic_ids']), len(current))

    def test_registered_runtime_survives_stage_and_fresh_read_then_prepares_current_choices(self):
        self.process_boundary = True
        from catalog_retrieval import runtime
        from production_input_adapters import runtime_arguments, runtime_settings
        case = cases.create(self.base / 'model-studio', self.base / 'selected-runtime')
        self.root = case['root']
        settings = case['settings']
        arguments = {'state-file': str(settings.state_file.resolve()),
            'cache-dir': str(settings.cache_dir.resolve()),
            'managed-root': str(settings.managed_root.resolve()),
            'pack-root': [str(case['pack'].resolve())]}
        original_task = (self.root / 'task.json').read_bytes()
        saved = workflow.prepare(self.root, 'task.json')['run']
        loaded = workflow.read_run(self.root, saved)
        original_run = {path.relative_to(loaded.directory).as_posix(): path.read_bytes()
                        for path in loaded.directory.rglob('*') if path.is_file()}
        self.request = fixtures.current_request(self.root)
        flags = [word for name, value in arguments.items()
                 for item in (value if isinstance(value, list) else [value])
                 for word in ('--' + name, str(item))]
        drafted = self.command('draft-inputs', '--from-run', saved, '--operation', 'amend',
            '--request-file', self.request, '--out-dir', 'work/current', *flags)
        path = drafted['choices_file']
        runtime.configure_pack_runtime(None)
        report = self.choose(path, 'prepare')
        self.assertEqual(report['authoring_stage']['stage'], 'prepare')
        action = report['fresh_context_action']
        resolved_arguments = runtime_arguments(runtime_settings(arguments))
        for name, value in resolved_arguments.items():
            self.assertEqual(action['args'][name], value)
        indexed = self.follow([*action['argv'], '--view', 'json'])
        self.assertEqual(indexed['metadata']['model']['id'], case['model'])
        self.assertEqual(indexed['progress']['reused_bytes'], 0)
        result = indexed
        while result['reading'] is None:
            action = result['actions'].get('continue') or result['actions']['all']
            result = self.follow(action['argv'])
        self.store_key(path, result['reading']['key'])
        inspected = self.command('inspect-inputs', '--choices', path)
        prepare = next(item for item in inspected['next_actions'] if item.get('command') == 'prepare')
        for name, value in resolved_arguments.items():
            self.assertEqual(prepare['args'][name], value)
        completed = self.follow([*prepare['argv'], '--view', 'full'])
        self.assertTrue(completed['ok'], completed)
        self.assertNotEqual(completed['run'], saved)
        self.assertEqual((self.root / 'task.json').read_bytes(), original_task)
        self.assertEqual({path.relative_to(loaded.directory).as_posix(): path.read_bytes()
                          for path in loaded.directory.rglob('*') if path.is_file()}, original_run)

    def direct_task(self):
        task = {'task_id': self.work['task_id'], 'route': 'development', 'features': [], 'sources': [],
            'delivery': {'path': 'delivery.txt', 'translation_notes': None},
            'criteria': [{'id': 'meaning', 'strength': 'hard', 'text': 'The text describes an empty workshop.'}],
            'world_views': []}
        fixtures.task(self.root, task, focus='supporting-setting')
        (self.root / 'delivery.txt').write_text('An empty workshop after the rain.\n', encoding='utf-8')
        (self.root / 'task.json').write_bytes(c.encoded(task))
        return task

    def scoped_task_reading(self, task, stage, *, conditions=(), source_formats=()):
        scope = {'stage': stage, 'composition': 'compose', 'source_formats': sorted(source_formats),
            'documents': [], 'render_operation': 'generation', 'conditions': sorted(conditions)}
        issued = route_reading.issue(task['route'], task['features'], execution=task['execution'],
            studio=self.root, stream=io.StringIO(), authoring_scope=scope)
        (self.root / task['route_reading']).write_bytes(c.encoded(route_reading.draft_record(issued)))

    def direct_prepare(self):
        result = self.invoke([sys.executable, str(inputs.ROOT / 'scripts/production_workflow.py'),
            'prepare', '--root', str(self.root), '--task', 'task.json', '--view', 'full'])
        return result.returncode, json.loads(result.stdout)

    def test_public_direct_task_requires_final_scope_and_accepts_its_complete_scoped_reading(self):
        task = self.direct_task()
        for stage in ('definition', 'depiction', 'rendition'):
            with self.subTest(stage=stage):
                self.scoped_task_reading(task, stage)
                status, report = self.direct_prepare()
                self.assertNotEqual(status, 0, report)
                self.assertFalse(report['formal_run_created'])
                self.assertTrue(any(row['phase'] == 'route-reading' and row['state'] == 'failed'
                                    for row in report['checks']), report)
        self.scoped_task_reading(task, 'prepare')
        status, report = self.direct_prepare()
        self.assertEqual(status, 0, report)
        self.assertTrue(report['formal_run_created'])
        self.assertEqual(report['state'], 'finished')

    def test_public_direct_task_rederives_selected_image_requirements_from_current_sources(self):
        task = self.direct_task()
        self.scoped_task_reading(task, 'prepare')
        # A genuinely selected binary source changes the applicable knowledge;
        # the old receipt's no-image declaration cannot choose final sufficiency.
        (self.root / 'image.png').write_bytes(b'\x89PNG\r\n\x1a\nSynthetic acquired image source.')
        task['sources'].append({'id': 'selected-image', 'path': 'image.png', 'role': 'reference',
            'disposition': 'applied', 'locator': 'whole image', 'reason': 'Current selected appearance source.'})
        fixtures.bind_work_basis(self.root, task, focus='supporting-setting')
        (self.root / 'task.json').write_bytes(c.encoded(task))
        status, report = self.direct_prepare()
        self.assertNotEqual(status, 0, report)
        self.assertFalse(report['formal_run_created'])
        self.assertTrue(any(row['phase'] == 'route-reading' and row['state'] == 'failed'
                            for row in report['checks']), report)
        self.scoped_task_reading(task, 'prepare', conditions=['image-source'], source_formats=['image'])
        status, report = self.direct_prepare()
        self.assertEqual(status, 0, report)
        self.assertTrue(report['formal_run_created'])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main(verbosity=2)
