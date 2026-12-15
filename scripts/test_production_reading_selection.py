"""Keep scoped knowledge attached to actual editable source and target owners."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import authoring_work
import execution_contract as c
import execution_routes
import production_inputs
import production_reading_scope as scope


class ReadingSelectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='cpb-reading-selection-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.task = {'route': 'generation', 'execution': 'dispatcher', 'sources': [],
                     'direction': {'source_allowances': []}, 'criteria': []}
        self.choices = {'authoring_stage': 'depiction', 'target': None,
            'task_changes': {}, 'external': None,
            'authoring': {'task': {}, 'delivery': {'content': 'Synthetic authored text.',
                'translation_notes': None}, 'documents': {}, 'generation': {},
                'references': None, 'upscale': None, 'source_files': {}}}

    def selected(self, *, context=None, basis=None):
        return scope.selection(self.root, self.choices, self.task, context=context, basis=basis)

    def test_conversation_work_derives_actual_inputs_before_text(self):
        source = authoring_work.acquire_source(b'\x00synthetic-image', format='binary')
        work = authoring_work.begin_work(operation='compose', request='Use the supplied design.',
            sources={'design': source}, content={'prompt': '', 'model_input': {
                'count': 3, 'images': [{'source': 'design'}]}})
        selected = scope.from_work(work, stage='rendition')
        self.assertEqual(selected['source_formats'], ['image'])
        self.assertEqual(selected['composition'], 'compose')
        self.assertTrue({'image-source', 'references', 'multiple-results'}.issubset(selected['conditions']))
        work['content']['model_input']['images'] = []
        selected = scope.from_work(work, stage='rendition')
        self.assertEqual(selected['source_formats'], ['binary'])
        self.assertNotIn('references', selected['conditions'])
        self.assertIn('unknown-sources', selected['conditions'])

    def test_bound_wording_keeps_changed_and_author_only_source_interpretation(self):
        source = authoring_work.acquire_source(b'\x00synthetic-board', format='binary')
        work = authoring_work.begin_work(operation='compose', request='Use these selected source contributions.',
            sources={'board': source}, applications={
                'design': {'source': 'board', 'pointer': '', 'scope': 'The adopted design in the first region.'},
                'action': {'source': 'board', 'pointer': '', 'scope': 'The body arrangement in the second region.'}},
            content={'prompt': '', 'model_input': {'images': [
                {'source': 'board', 'applications': ['design', 'action']}]}})

        def sections(stage):
            selected = scope.from_work(work, stage=stage)
            resolved = execution_routes.resolve('prompt-only', execution='authored',
                operation='author', authoring_scope=selected)
            return selected, {(document, row['section_id']) for document, rows in
                              resolved['section_owners'].items() for row in rows}

        source_reading = ('references/visual-reference-activation-and-transport', 'semantic-reading')
        completion = ('references/runtime/authoring-work', 'complete-the-received-input')
        initial, initial_sections = sections('rendition')
        self.assertIn(source_reading, initial_sections)
        work['content']['prompt'] = (
            'Use Image {{reference:design:attachment_number}} for '
            '{{reference:design:controls|the design from its first region}} and '
            '{{reference:action:controls|the body arrangement from its second region}}.')
        ready, ready_sections = sections('rendition')
        self.assertIn(source_reading, ready_sections)
        self.assertIn(completion, ready_sections)
        self.assertIn(('references/runtime/production-direction', 'carry-the-chosen-depiction-into-the-input'),
                      ready_sections)

        # Opening the picture again retains its source interpretation even
        # when the current prompt already contains bound reference directions.
        for stage in ('definition', 'depiction'):
            reopened, reopened_sections = sections(stage)
            self.assertIn(source_reading, reopened_sections)

        work['basis']['applications']['design']['scope'] = 'A changed source contribution in the second region.'
        _, changed_sections = sections('rendition')
        self.assertIn(source_reading, changed_sections)
        self.assertIn(('references/runtime/production-direction', 'read-and-apply-a-visual-source'),
                      changed_sections)

        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><circle cx="10" cy="10" r="4"/></svg>'
        work['basis']['sources']['study'] = authoring_work.acquire_source(svg)
        work['basis']['applications']['atmosphere'] = {
            'source': 'study', 'pointer': '', 'scope': 'The observed atmosphere for interpretation only.'}
        mixed, mixed_sections = sections('rendition')
        self.assertEqual(mixed['source_formats'], ['image'])
        self.assertIn(source_reading, mixed_sections)

    def test_author_only_svg_acquired_as_text_delivers_image_source_guidance(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><circle cx="10" cy="10" r="4"/></svg>'
        image = self.root / 'diagram.svg'
        image.write_text(svg, encoding='utf-8')
        request = self.root / 'request.txt'
        request.write_text('Use this diagram to develop an observer.', encoding='utf-8')
        work_file = self.root / 'work.json'
        authoring_script = execution_routes.ROOT / 'scripts/authoring_work.py'
        begin = subprocess.run([sys.executable, str(authoring_script), 'begin', '--operation', 'compose',
            '--request', str(request), '--source', f'diagram={image}', '--application', 'design=diagram#',
            '--out', str(work_file)], cwd=self.root, text=True, encoding='utf-8', capture_output=True)
        self.assertEqual(begin.returncode, 0, begin.stdout + begin.stderr)
        actual = json.loads(work_file.read_text(encoding='utf-8'))
        acquired = actual['basis']['sources']['diagram']
        self.assertEqual(acquired['format'], 'text')
        self.assertEqual(authoring_work.source_bytes(acquired), svg.encode('utf-8'))
        selected = scope.from_work(actual, stage='depiction')
        self.assertEqual(selected['source_formats'], ['image'])
        self.assertIn('image-source', selected['conditions'])
        self.assertNotIn('references', selected['conditions'])

        script = execution_routes.ROOT / 'scripts/execution_routes.py'
        reading = subprocess.run([sys.executable, str(script), 'read', '--work', str(work_file),
            '--stage', 'depiction', '--reading-ledger', str(self.root / 'reads.jsonl'), '--all',
            '--page-bytes', '1000000'], cwd=self.root, text=True, encoding='utf-8', capture_output=True)
        self.assertEqual(reading.returncode, 0, reading.stdout + reading.stderr)
        result = json.loads(reading.stdout)
        self.assertIsNotNone(result['reading'])
        self.assertEqual(result['metadata']['authoring_scope'], selected)
        delivered = {(row['metadata'].get('document_id'), row['metadata'].get('section_id')): row['text']
                     for row in result['body']}
        self.assertIn(('references/runtime/production-direction', 'form-a-prompt-from-an-image'), delivered)
        self.assertIn(('references/runtime/production-direction', 'read-and-apply-a-visual-source'), delivered)
        self.assertIn(('references/visual-reference-activation-and-transport', 'semantic-reading'), delivered)
        self.assertNotIn('references/runtime/reference-delivery', {doc for doc, _ in delivered})
        self.assertEqual(json.loads(work_file.read_text(encoding='utf-8')), actual)

        # An image can inform the selected depiction without becoming an attachment.
        # Rendition still reads the source but does not reopen its construction.
        rendition = scope.from_work(actual, stage='rendition')
        resolved = execution_routes.resolve('prompt-only', execution='authored',
            operation='author', authoring_scope=rendition)
        direction = {row['section_id'] for row in
                     resolved['section_owners']['references/runtime/production-direction']}
        self.assertIn('read-and-apply-a-visual-source', direction)
        self.assertIn('carry-the-selected-image-contribution-into-the-input', direction)
        self.assertNotIn('form-a-prompt-from-an-image', direction)
        self.assertNotIn('references/runtime/reference-delivery', resolved['section_owners'])

    def test_conversation_amendment_keeps_actual_baseline_and_source_selection(self):
        work = authoring_work.begin_work(operation='amend', request='Change the selected output count.',
            baseline={'prompt': 'A synthetic scene.', 'model_input': {'count': 1, 'images': []}})
        changed = authoring_work.edit_value(work, '/model_input/count', 2)
        selected = scope.from_work(changed, stage='rendition')
        self.assertEqual(selected['composition'], 'amend')
        self.assertIn('multiple-results', selected['conditions'])
        self.assertEqual(changed['basis']['baseline']['model_input']['count'], 1)

    def test_conversation_work_rejects_an_unacquired_image_source(self):
        work = authoring_work.begin_work(operation='compose', request='A synthetic scene.',
            content={'prompt': '', 'model_input': {'images': [{'source': 'missing'}]}})
        with self.assertRaisesRegex(ValueError, 'acquired work sources'):
            scope.from_work(work, stage='rendition')

    def references(self, **changes):
        return {'transport_mode': 'multi-image', 'max_side': 1536,
            'reference_use_plan': None, 'reference_selection': None,
            'additional_references': [], 'image_input': {},
            'zero_reference_reason': None, 'source_files': {}, **changes}

    def sections(self, selected, path):
        resolved = execution_routes.resolve(self.task['route'], execution=self.task['execution'],
                                             authoring_scope=selected)
        return {row['section_id'] for row in resolved['section_owners'].get(path, [])}

    def assert_image_knowledge(self, selected, expected=True):
        self.assertEqual('references' in selected['conditions'], expected)
        self.assertEqual('image-source' in selected['conditions'], expected)
        sections = self.sections(selected, 'references/runtime/production-direction')
        self.assertEqual('form-a-prompt-from-an-image' in sections, expected)
        self.assertEqual('read-and-apply-a-visual-source' in sections, expected)

    def test_input_composition_is_delivered_before_the_first_draft(self):
        for stage in ('definition', 'depiction'):
            for supplied in (False, True):
                with self.subTest(stage=stage, supplied=supplied):
                    self.choices['authoring_stage'] = stage
                    self.choices['authoring']['references'] = self.references(
                        additional_references=[{'source': {'kind': 'supplied-file',
                            'resolved_path': 'design.png'}}] if supplied else [])
                    sections = self.sections(self.selected(), 'references/runtime/production-direction')
                    self.assertIn('carry-the-chosen-depiction-into-the-input', sections)
                    self.assertEqual('carry-the-selected-image-contribution-into-the-input'
                                     in sections, supplied)

    def test_pack_and_state_reference_choices_select_the_image_contract(self):
        cases = [self.references(reference_use_plan={'items': [
            {'source': {'kind': 'pack-artifact'}, 'canonical_record_id': 'synthetic-record'}]}),
            self.references(reference_selection={'selected_references': [
                {'source': {'kind': 'supplied-file', 'resolved_path': 'state.png'},
                 'subject_id': 'synthetic-subject', 'binding_id': 'state-binding'}]}),
            self.references(additional_references=[
                {'source': {'kind': 'supplied-file', 'resolved_path': 'direct.png'}}]),
            self.references(image_input={'references': [{'id': 'image', 'file': 'image.png'}]})]
        for references in cases:
            with self.subTest(references=references):
                self.choices['authoring']['references'] = references
                self.assert_image_knowledge(self.selected())

    def test_reference_witnesses_and_deselected_native_rows_are_not_selection(self):
        self.choices['authoring']['references'] = self.references(
            source_files={'old.png': {'sha256': '0' * 64, 'media_type': 'image/png'}})
        self.assert_image_knowledge(self.selected(), False)
        self.choices['authoring']['references'].update(
            reference_use_plan={'items': [{'source': {'kind': 'pack-artifact'}}]},
            image_input={'references': []})
        self.assert_image_knowledge(self.selected(), False)

    def test_external_canonical_choices_own_selection_instead_of_transport_rows(self):
        self.task['execution'] = 'external'
        self.choices['external'] = {'image_input': {'references': []},
            'reference_delivery': {'choices': self.references(reference_use_plan={'items': [
                {'source': {'kind': 'pack-artifact'}}]})}}
        self.assert_image_knowledge(self.selected())
        self.choices['external']['reference_delivery']['choices'] = self.references()
        self.choices['external']['image_input']['references'] = [{'id': 'old', 'transport': {}}]
        self.assert_image_knowledge(self.selected(), False)

    def test_selected_external_file_reads_current_reference_rows_and_reports_unknown(self):
        self.task['execution'] = 'external'
        self.choices['external'] = {'image_input': 'plan.json'}
        self.task['image_input'] = 'plan.json'
        plan = self.root / 'plan.json'
        plan.write_bytes(c.encoded({'references': []}))
        self.assert_image_knowledge(self.selected(), False)
        plan.write_bytes(c.encoded({'references': [{'id': 'selected', 'file': 'image.png'}]}))
        self.assert_image_knowledge(self.selected())
        plan.write_text('not json', encoding='utf-8')
        unreadable = self.selected()
        self.assert_image_knowledge(unreadable)
        self.assertIn('unknown-sources', unreadable['conditions'])
        plan.unlink()
        self.assertIn('unknown-sources', self.selected()['conditions'])

    def test_current_inline_or_authored_selection_replaces_an_original_task_path(self):
        self.task['image_input'] = 'no-longer-selected.json'
        self.choices['external'] = {'image_input': {'references': []}}
        self.assert_image_knowledge(self.selected(), False)
        self.choices['external'] = None
        self.choices['authoring']['references'] = self.references()
        self.assert_image_knowledge(self.selected(), False)
        self.choices['authoring']['references'] = None
        self.assertIn('unknown-sources', self.selected()['conditions'])

    def test_nested_identity_variation_keeps_its_source_contract(self):
        self.task['criteria'] = [{'id': 'criterion', 'identity_bindings': [
            {'source': 'definition', 'treatment': 'authorized-variation', 'variation': 'allowed'}]}]
        selected = self.selected()
        self.assertIn('accepted-variation', selected['conditions'])
        self.assertIn('preserve-accepted-variation-at-its-declared-scope',
            self.sections(selected, 'references/runtime/production-direction'))
        self.task['criteria'][0]['identity_bindings'][0]['treatment'] = 'preserve'
        self.assertNotIn('accepted-variation', self.selected()['conditions'])
        self.task['direction']['source_allowances'] = [{'source': 'definition', 'allowance': 'declared'}]
        self.assertIn('accepted-variation', self.selected()['conditions'])

    def previous(self, *, model='fixture-model', service='fixture-service', operation='imageInference'):
        return {'derived_from': {'source_run': {'target_identity': {
            'model': model, 'service': service, 'operation': operation,
            'route': self.task['route'], 'execution': self.task['execution']}}}}

    def test_external_model_identity_is_compared_separately_from_native_operation(self):
        self.task['execution'] = 'external'
        self.choices['target'] = {'kind': 'external', 'model': {'requested': 'Fixture model',
            'target': {'model_identifier': 'fixture-model', 'service': 'fixture-service',
                       'operation': 'imageInference'},
            'evidence': {'path': 'provider.txt', 'locator': 'Fixture contract'}}}
        previous = self.previous()
        self.assertNotIn('target-change', self.selected(context=previous)['conditions'])
        self.choices['target']['model']['target']['operation'] = 'imageEdit'
        changed = self.selected(context=previous)
        self.assertNotIn('target-change', changed['conditions'])
        self.choices['target']['model']['target']['model_identifier'] = 'another-model'
        changed = self.selected(context=previous)
        self.assertIn('target-change', changed['conditions'])
        self.assertIn('select-and-change-the-target',
            self.sections(changed, 'references/runtime/production-authoring'))

    def test_catalog_compares_model_and_offering_without_acquiring_an_execution_runtime(self):
        self.choices['target'] = {'kind': 'catalog', 'model': 'fixture-model', 'service': 'fixture-service'}
        previous = self.previous()
        with patch('production_target._runtime', side_effect=AssertionError('Do not acquire a runtime')):
            self.assertNotIn('target-change', self.selected(context=previous)['conditions'])
            self.choices['target']['operation'] = 'imageEdit'
            self.assertNotIn('target-change', self.selected(context=previous)['conditions'])
            self.choices['target']['operation'] = 'imageInference'
            self.task['execution'] = 'external'
            self.assertNotIn('target-change', self.selected(context=previous)['conditions'])
            self.choices['target']['service'] = 'another-service'
            self.assertIn('target-change', self.selected(context=previous)['conditions'])

    def test_acquired_target_compares_the_record_identity_not_its_file_path(self):
        self.task['execution'] = 'authored'
        self.choices['target'] = {'kind': 'acquired', 'model_file': 'model.json', 'service': 'fixture-service'}
        path = self.root / 'model.json'
        path.write_bytes(c.encoded({'id': 'fixture-model', 'revision': 'new-guidance'}))
        previous = self.previous()
        self.assertNotIn('target-change', self.selected(context=previous)['conditions'])
        path.write_bytes(c.encoded({'id': 'another-model'}))
        self.assertIn('target-change', self.selected(context=previous)['conditions'])
        path.unlink()
        self.assertIn('target-change', self.selected(context=previous)['conditions'])

    def test_file_selected_external_target_uses_its_declared_native_identity(self):
        self.task['execution'] = 'external'
        self.choices['external'] = {'image_input': 'plan.json'}
        (self.root / 'plan.json').write_bytes(c.encoded({'references': [], 'model': {'target': {
            'model_identifier': 'fixture-model', 'service': 'fixture-service', 'operation': 'imageInference'}}}))
        self.assertNotIn('target-change', self.selected(context=self.previous())['conditions'])

    def test_acquired_source_formats_and_new_semantic_edits_keep_image_knowledge(self):
        source = authoring_work.acquire_source(b'\x89PNG\r\n\x1a\nfixture', format='binary')
        basis = {'operation': 'amend', 'sources': {'image': source},
                 'applications': {'selected': {'source': 'image', 'pointer': ''}}}
        selected = self.selected(basis=basis)
        self.assertEqual(selected['source_formats'], ['image'])
        self.assertIn('image-source', selected['conditions'])
        self.assertEqual(selected['composition'], 'amend')
        self.choices['task_changes']['semantic_edit'] = {'base_image': 'selected.png'}
        self.assertTrue({'semantic-edit', 'image-source', 'references'} <= set(self.selected()['conditions']))

    def test_selected_specification_keeps_its_rendering_contract_after_file_resolution(self):
        from input_evidence import InputEvidence
        from production_authoring import read_editable
        self.choices['authoring_stage'] = 'rendition'
        specification = {'render_intent': {'artifact_type': 'render-intent',
            'execution_mode': 'generation', 'prompt_expression': 'An achromatic illustration.'}}
        (self.root / 'specification.json').write_bytes(c.encoded({'chosen': specification}))
        self.choices['authoring']['documents']['production_spec'] = {
            'file': 'specification.json', 'field': ['chosen']}
        self.choices['authoring']['generation']['render_intent'] = None
        selected = self.selected()
        self.assertIn('production-spec', selected['conditions'])
        self.assertIn('represent-the-selected-design',
            self.sections(selected, 'references/runtime/render-contract'))
        resolved, _, missing = read_editable(self.choices['authoring'], InputEvidence(self.root))
        self.assertEqual(missing, [])
        self.assertEqual(resolved['documents']['production_spec'], specification)
        resolved_choices = {**self.choices, 'authoring': resolved}
        self.assertEqual(scope.selection(self.root, resolved_choices, self.task), selected)

    def test_top_level_visual_owner_keeps_the_same_contract_as_its_compiled_document(self):
        self.choices['visual'] = {'purpose': 'image', 'basis': {'path': 'decision.txt', 'locator': 'whole'},
            'subjects': {}, 'production_spec': 'specification.json', 'prepared_reference_set': 'references.json'}
        selected = self.selected()
        self.assertIn('state', selected['conditions'])
        self.assertIn('an-image-of-an-action-is-not-the-action',
            self.sections(selected, 'references/runtime/production-direction'))
        self.choices['visual'] = None
        self.choices['authoring']['documents']['visual_continuity'] = {'file': 'visual.json'}
        self.assertEqual(selected['conditions'], self.selected()['conditions'])

    def test_applied_specification_source_keeps_its_contract_without_a_generation_document(self):
        self.task['execution'] = 'external'
        self.task['sources'] = [{'id': 'selected-specification', 'role': 'production-spec',
            'disposition': 'applied', 'path': 'specification.json'}]
        selected = self.selected()
        self.assertIn('production-spec', selected['conditions'])
        self.assertIn('select-a-production-specification',
            self.sections(selected, 'references/runtime/production-authoring'))
        self.task['sources'][0]['disposition'] = 'considered-not-used'
        self.assertNotIn('production-spec', self.selected()['conditions'])

    def test_from_choices_and_resolved_selection_derive_the_same_conditions(self):
        self.task['execution'] = 'external'
        self.choices['external'] = {'image_input': 'plan.json'}
        (self.root / 'plan.json').write_bytes(c.encoded({'references': [{'id': 'image', 'file': 'image.png'}],
            'model': {'target': {'model_identifier': 'fixture-model', 'service': 'fixture-service',
                                 'operation': 'imageInference'}}}))
        self.choices['authoring']['task']['criteria'] = [{'identity_bindings': [
            {'treatment': 'authorized-variation'}]}]
        context = {'task_content': copy.deepcopy(self.task), **self.previous()}
        (self.root / 'choices.json').write_bytes(c.encoded(self.choices))
        (self.root / 'context.json').write_bytes(c.encoded(context))
        selected, task = scope.from_choices(self.root, 'choices.json')
        current_task = production_inputs._chosen_task(context['task_content'], self.choices)
        self.assertEqual(task, current_task)
        self.assertEqual(selected, scope.selection(self.root, self.choices, current_task, context=context))
        self.assertTrue({'references', 'image-source', 'accepted-variation'} <= set(selected['conditions']))
        self.assertNotIn('target-change', selected['conditions'])

    def test_finished_input_binding_does_not_reopen_authoring_procedures(self):
        """A fresh preparation still reads its contracts, not earlier choices."""
        from knowledge_documents import DocumentReader
        import route_reading

        self.task['execution'] = 'external'
        self.choices['authoring_stage'] = 'prepare'
        selected = self.selected()
        features = ['sdxl', 'body-plan', 'garment-growth', 'performance-language',
                    'prompt-dialect', 'vocabulary']
        resolved = execution_routes.resolve('generation', features, execution='external',
            operation='prepare', authoring_scope=selected)
        sections = {path: {row['section_id'] for row in rows}
                    for path, rows in resolved['section_owners'].items()}
        self.assertNotIn('resume-input-authoring',
                         sections['references/runtime/production-authoring'])
        self.assertNotIn('select-wording-for-a-tag-based-model',
                         sections['references/runtime/prompt-vocabulary'])
        self.assertNotIn('sampling-behavior',
                         sections['references/adapters/sdxl-comfyui'])
        self.assertIn('prepare-one-complete-input',
                      sections['references/runtime/production-preparation'])
        self.assertIn('read-the-current-stage',
                      sections['references/runtime/production-workflow'])
        self.assertIn('model-and-negative-transport',
                      sections['references/runtime/image-generation'])
        self.assertIn('editable-selections-and-compiled-evidence',
                      sections['references/runtime/model-evidence'])
        self.assertIn('preserve-authored-authority',
                      sections['references/runtime/production-authoring'])
        self.assertEqual(route_reading._knowledge_requirements(
            {'authoring_scope': selected}), {'writing': True, 'model': True})

        # Reopening expression must restore its complete specialist originals.
        self.choices['authoring_stage'] = 'rendition'
        rendition = execution_routes.resolve('generation', features, execution='external',
            authoring_scope=self.selected())
        reader = DocumentReader(lambda path: (execution_routes.ROOT / path).read_bytes())
        for path in ('references/adapters/sdxl-comfyui',
                     'references/performance-language-specification'):
            self.assertEqual({row['section_id'] for row in rendition['section_owners'][path]},
                             {row.section_id for row in reader.acquire(path).sections})

        # Actual media still expands final binding, even after context loss.
        self.choices['authoring_stage'] = 'prepare'
        self.choices['external'] = {'image_input': {'references': [
            {'id': 'selected', 'file': 'reference.png'}]}}
        image_scope = self.selected()
        self.assertIn('bind-the-actual-transport',
                      self.sections(image_scope, 'references/runtime/reference-delivery'))


class ConversationReadingTests(unittest.TestCase):
    """Exercise standalone readings against the actual source owners."""

    def sections(self, stage, *, formats=None, conditions=None, features=(), composition='compose',
                 no_sources=False):
        selected = scope.conversation(stage=stage, composition=composition,
            source_formats=formats, conditions=conditions,
            no_sources=no_sources,
            reference_delivery='reference-delivery' in features)
        result = execution_routes.resolve('prompt-only', list(features), operation='author',
            execution='authored', authoring_scope=selected)
        return selected, {path: {row['section_id'] for row in rows}
                          for path, rows in result['section_owners'].items()}

    def test_direct_entry_keeps_source_authority_and_conditional_media_use(self):
        common = {
            'references/runtime/authoring-work': {
                'begin-from-the-current-request', 'apply-sources-to-this-candidate',
                'compose-or-amend-actual-content'},
            'references/runtime/production-direction': {
                'judge-requirements-and-realizations', 'read-and-apply-a-visual-source',
                'carry-the-chosen-depiction-into-the-input', 'keep-authoring-context-out-of-consumer-instructions',
                'carry-the-selected-image-contribution-into-the-input'},
            'references/runtime/prompt-only-core': {
                'read-for-conversational-authoring', 'author-or-assess-the-depiction', 'knowledge-and-sources'},
            'references/runtime/prompt-composition': {
                'image-intent-and-anchor-integrity', 'carry-scene-intent-into-depiction'},
            'references/visual-reference-activation-and-transport': {
                'semantic-reading', 'role-map', 'reference-to-prompt-synthesis', 'surface-and-lighting'},
            'references/runtime/render-contract': {
                'rendering-choices-and-execution-controls', 'read-the-models-guidance',
                'represent-the-selected-design'},
        }
        open_work = {
            'references/runtime/production-direction': {
                'establish-the-character-for-this-use', 'translate-established-facts-into-the-current-appearance',
                'form-a-prompt-from-an-image',
                'choose-an-open-depiction', 'form-a-prompt-from-an-idea', 'choose-framing-from-the-intended-effect',
                'choose-the-expression', 'worked-depictions'},
            'references/runtime/prompt-composition': {
                'whole-image-art-direction', 'select-the-depiction', 'representation-grammar',
                'construction-order', 'catalog-retrieval-and-inspection', 'creative-latitude-and-interaction'},
            'references/runtime/prompt-only-core': {'develop-the-open-proposal'},
        }
        for stage in ('depiction', 'rendition'):
            for delivered in (False, True):
                features = ['reference-delivery', 'recurring-identity'] if delivered else ['recurring-identity']
                with self.subTest(stage=stage, delivered=delivered):
                    selected, docs = self.sections(stage, formats=['image', 'text'], features=features)
                    self.assertEqual('references' in selected['conditions'], delivered)
                    self.assertIn('image-source', selected['conditions'])
                    for path, required in common.items():
                        self.assertTrue(required <= docs[path], (path, required - docs[path]))
                    self.assertEqual('write-visual-instructions' in docs['references/runtime/authoring-work'],
                                     stage == 'rendition')
                    self.assertIn('rendered-reference-transfer-boundary', docs['references/character-identity-contract'])
                    self.assertEqual('references/runtime/reference-delivery' in docs, delivered)
                    if delivered:
                        reference = docs['references/runtime/reference-delivery']
                        self.assertTrue({'selection-and-authority', 'resolve-the-attributes-needed-by-this-image'} <= reference)
                        self.assertEqual('author-the-consumed-reference-direction' in reference, stage == 'rendition')
                    for path, sections in open_work.items():
                        if stage == 'depiction':
                            self.assertTrue(sections <= docs[path], (path, sections - docs[path]))
                        else:
                            self.assertFalse(sections & docs[path], path)
                    if stage == 'rendition':
                        self.assertIn('review-the-complete-input', docs['references/runtime/production-direction'])
                        self.assertIn('prompt-input', docs['references/runtime/render-contract'])

    def test_saved_creation_and_reference_amendment_read_the_current_stage(self):
        path = 'references/runtime/production-direction'
        open_construction = {'establish-the-character-for-this-use',
            'translate-established-facts-into-the-current-appearance', 'form-a-prompt-from-an-image'}
        for stage in ('definition', 'depiction', 'rendition', 'prepare'):
            for amend in (False, True):
                for unknown in (False, True):
                    with self.subTest(stage=stage, amend=amend, unknown=unknown):
                        conditions = ['image-source', 'references']
                        if unknown:
                            conditions.append('unknown-sources')
                        current = {'stage': stage, 'composition': 'amend' if amend else 'compose',
                            'source_formats': ['image'], 'documents': [], 'render_operation': 'generation',
                            'conditions': conditions}
                        if amend:
                            current.update(change_scope={'retain': ['identity'], 'change': ['references']},
                                profiles=['amend-references'], observed_changes=[], change_conflicts=[],
                                comparison_notices=[])
                        resolved = execution_routes.resolve('generation', execution='external',
                            authoring_scope=current)
                        direction = {r['section_id'] for r in resolved['section_owners'][path]}
                        if stage == 'rendition':
                            writing = resolved['section_owners']['references/runtime/authoring-work']
                            self.assertIn('write-visual-instructions', {r['section_id'] for r in writing})
                        self.assertIn('read-and-apply-a-visual-source', direction)
                        if stage in ('rendition', 'prepare'):
                            self.assertFalse(direction & open_construction)
                            self.assertIn('carry-the-selected-image-contribution-into-the-input', direction)
                        else:
                            self.assertIn('form-a-prompt-from-an-image', direction)
                            if not amend:
                                self.assertIn('translate-established-facts-into-the-current-appearance', direction)
                        core = {r['section_id'] for r in resolved['section_owners']
                                .get('references/runtime/prompt-only-core', [])}
                        self.assertEqual('develop-the-open-proposal' in core,
                                         not amend and stage in ('definition', 'depiction'))

    def test_depiction_amendments_reopen_construction_only_at_its_stage(self):
        for stage in ('depiction', 'rendition', 'prepare'):
            for unknown in (False, True):
                with self.subTest(stage=stage, unknown=unknown):
                    conditions = ['image-source', 'references']
                    if unknown:
                        conditions.append('unknown-sources')
                    current = {'stage': stage, 'composition': 'amend', 'source_formats': ['image'],
                        'documents': [], 'render_operation': 'generation', 'conditions': conditions,
                        'change_scope': {'retain': ['identity'], 'change': ['depiction']},
                        'profiles': ['amend-depiction'], 'observed_changes': [],
                        'change_conflicts': [], 'comparison_notices': []}
                    resolved = execution_routes.resolve('generation', execution='external',
                        authoring_scope=current)
                    sections = {path: {r['section_id'] for r in rows} for path, rows in
                                resolved['section_owners'].items()}
                    direction = sections['references/runtime/production-direction']
                    self.assertIn('read-and-apply-a-visual-source', direction)
                    self.assertEqual('choose-the-expression' in direction, stage == 'depiction')
                    self.assertEqual('develop-the-open-proposal' in
                                     sections['references/runtime/prompt-only-core'], stage == 'depiction')

    def test_definition_amendment_returns_to_rendition_without_reopening_definition(self):
        for stage in ('definition', 'depiction', 'rendition', 'prepare'):
            with self.subTest(stage=stage):
                current = {'stage': stage, 'composition': 'amend', 'source_formats': ['image'],
                    'documents': [], 'render_operation': 'generation',
                    'conditions': ['image-source', 'references', 'unknown-sources'],
                    'change_scope': {'retain': [], 'change': ['definition']},
                    'profiles': ['amend-definition'], 'observed_changes': [],
                    'change_conflicts': [], 'comparison_notices': []}
                resolved = execution_routes.resolve('generation', execution='external', authoring_scope=current)
                selected = {path: {r['section_id'] for r in rows} for path, rows in
                            resolved['section_owners'].items()}
                direction = selected['references/runtime/production-direction']
                self.assertIn('read-and-apply-a-visual-source', direction)
                self.assertEqual('establish-the-character-for-this-use' in direction,
                                 stage in ('definition', 'depiction'))
                self.assertEqual('translate-established-facts-into-the-current-appearance' in direction,
                                 stage in ('definition', 'depiction'))
                self.assertEqual('develop-the-open-proposal' in
                                 selected['references/runtime/prompt-only-core'],
                                 stage in ('definition', 'depiction'))

    def test_source_reading_retains_whole_visual_evidence_and_actual_carriers(self):
        from knowledge_documents import DocumentReader
        reader = DocumentReader(lambda path: (execution_routes.ROOT / path).read_bytes())
        direction = reader.acquire('references/runtime/production-direction')
        source = direction.section('read-and-apply-a-visual-source').raw.decode()
        # These are independent parts of the source interpretation: assigned scope,
        # whole-picture relationships, evidence limits, and source text vs sample.
        for passage in ('assigned role and scope', 'Read the whole before selecting',
                        'freedom to choose content',
                        'source-based understanding', 'hidden construction',
                        'an actual prompt or reusable template'):
            self.assertIn(passage, source)
        open_work = direction.section('form-a-prompt-from-an-image').raw.decode()
        for passage in ('When content choices remain open', 'substituting a subject',
                        'reference arrives after a first result'):
            self.assertIn(passage, open_work)
        carry = direction.section('carry-the-selected-image-contribution-into-the-input').raw.decode()
        self.assertIn('authoring-only image', carry)
        self.assertIn('supported text or other usable fields', carry)
        self.assertIn('For a delivered', carry)
        self.assertIn('supported native fields', carry)

    def test_source_free_known_text_unknown_and_explicit_visual_features(self):
        visual = 'references/visual-reference-activation-and-transport'
        direction = 'references/runtime/production-direction'
        for stage in ('depiction', 'rendition'):
            for kind in ('text', 'source-free', 'unknown'):
                with self.subTest(stage=stage, kind=kind):
                    kwargs = {'formats': ['text']} if kind == 'text' else {'no_sources': True} if kind == 'source-free' else {}
                    selected, docs = self.sections(stage, **kwargs)
                    self.assertEqual(visual in docs, kind == 'unknown')
                    self.assertEqual('read-and-apply-a-visual-source' in docs[direction], kind == 'unknown')
                    self.assertEqual('form-a-prompt-from-an-image' in docs[direction],
                                     kind == 'unknown' and stage == 'depiction')
                    self.assertEqual('establish-the-character-for-this-use' in docs[direction],
                                     stage == 'depiction')
                    self.assertEqual('unknown-sources' in selected['conditions'], kind == 'unknown')
                    self.assertEqual('references/runtime/reference-delivery' in docs, kind == 'unknown')
            for feature in ('references', 'visual-evidence'):
                with self.subTest(stage=stage, feature=feature):
                    _, docs = self.sections(stage, formats=['text'], features=[feature])
                    self.assertTrue({'semantic-reading', 'role-map', 'reference-to-prompt-synthesis',
                                     'surface-and-lighting'} <= docs[visual])

    def test_amendment_and_comparison_use_the_actual_baseline_at_the_needed_stage(self):
        path = 'references/runtime/authoring-work'
        for stage in ('definition', 'depiction', 'rendition'):
            with self.subTest(stage=stage):
                _, docs = self.sections(stage, formats=['text'], composition='amend')
                self.assertIn('compose-or-amend-actual-content', docs[path])
                self.assertEqual('write-the-revised-image' in docs[path], stage != 'definition')
        _, plain = self.sections('rendition', formats=['text'])
        _, compare = self.sections('rendition', formats=['text'], conditions=['comparison-baseline'])
        self.assertNotIn('write-the-revised-image', plain[path])
        self.assertIn('write-the-revised-image', compare[path])

    def test_source_facts_select_shared_knowledge_without_artifact_operations(self):
        selected, definition = self.sections('definition', formats=['json', 'image'],
            features=['reference-delivery', 'recurring-identity'])
        self.assertTrue({'image-source', 'references'} <= set(selected['conditions']))
        self.assertIn('author-or-assess-the-depiction', definition['references/runtime/prompt-only-core'])
        self.assertIn('form-a-prompt-from-an-image', definition['references/runtime/production-direction'])
        self.assertIn('judge-requirements-and-realizations', definition['references/runtime/production-direction'])
        self.assertIn('carry-the-chosen-depiction-into-the-input', definition['references/runtime/production-direction'])
        self.assertIn('construct-the-character-in-the-scene', definition['references/character-identity-contract'])
        self.assertNotIn('bind-exact-identity-carriers', definition['references/character-identity-contract'])
        self.assertIn('selection-and-authority', definition['references/runtime/reference-delivery'])
        self.assertNotIn('record-selected-reference-uses', definition['references/runtime/reference-delivery'])
        for path in ('references/runtime/production-authoring', 'references/runtime/production-workflow',
                     'references/runtime/production-authored-storage', 'references/derived-visual-evidence'):
            self.assertNotIn(path, definition)

        _, rendition = self.sections('rendition', formats=['json', 'image'],
            features=['reference-delivery', 'recurring-identity'])
        self.assertIn('review-the-complete-input', rendition['references/runtime/production-direction'])
        self.assertIn('rendition-and-delivery', rendition['references/runtime/prompt-only-core'])
        self.assertIn('author-the-consumed-reference-direction', rendition['references/runtime/reference-delivery'])
        self.assertNotIn('bind-reference-wording-to-prepared-media', rendition['references/runtime/reference-delivery'])
        self.assertNotIn('saved-prompt-artifacts', rendition['references/runtime/prompt-only-core'])

    def test_unknown_is_conservative_and_no_sources_is_an_explicit_alternative(self):
        unknown, unknown_docs = self.sections('definition')
        self.assertEqual(unknown['source_formats'], ['unknown'])
        self.assertIn('unknown-sources', unknown['conditions'])
        self.assertIn('form-a-prompt-from-an-image', unknown_docs['references/runtime/production-direction'])
        self.assertIn('references/runtime/reference-delivery', unknown_docs)
        absent = scope.conversation(stage='definition', no_sources=True)
        result = execution_routes.resolve('prompt-only', execution='authored', authoring_scope=absent)
        direction = result['section_owners']['references/runtime/production-direction']
        self.assertNotIn('form-a-prompt-from-an-image', {row['section_id'] for row in direction})
        self.assertNotIn('references/runtime/reference-delivery', result['section_owners'])
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            scope.conversation(stage='rendition', no_sources=True, reference_delivery=True)

    def test_other_authoring_routes_keep_the_conversation_core(self):
        selected = scope.conversation(stage='rendition', source_formats=['image'],
                                      reference_delivery=True)
        for route in ('composition', 'reference-artifacts', 'generation', 'repose', 'revise'):
            with self.subTest(route=route):
                resolved = execution_routes.resolve(route, execution='authored',
                    operation='author', authoring_scope=selected)
                sections = {row['section_id'] for row in
                            resolved['section_owners']['references/runtime/prompt-only-core']}
                self.assertIn('rendition-and-delivery', sections)
                self.assertNotIn('saved-prompt-artifacts', sections)
                self.assertNotIn('references/runtime/production-authored-storage', resolved['section_owners'])

    def test_selected_adapters_keep_negative_channel_guidance(self):
        from knowledge_documents import DocumentReader
        reader = DocumentReader(lambda path: (execution_routes.ROOT / path).read_bytes())
        for feature, adapter, meaningful_text in (
                ('novelai', 'novelai', 'negative transport and field'),
                ('midjourney', 'midjourney-niji', '`--no`'),
                ('instruction-edit', 'instruction-edit', 'single prose channel')):
            with self.subTest(feature=feature):
                _, sections = self.sections('rendition', formats=['text'], features=[feature])
                path = 'references/adapters/' + adapter
                self.assertIn('negative-transport', sections[path])
                self.assertIn(meaningful_text, reader.acquire(path).section('negative-transport').raw.decode())

    def test_saved_work_keeps_the_extracted_recording_contracts(self):
        selected = {'stage': 'rendition', 'composition': 'compose', 'source_formats': ['image'],
                    'documents': [], 'render_operation': 'generation',
                    'conditions': ['image-source', 'references']}
        resolved = execution_routes.resolve('generation', execution='external', authoring_scope=selected)
        sections = {path: {row['section_id'] for row in rows}
                    for path, rows in resolved['section_owners'].items()}
        self.assertIn('edit-recorded-content', sections['references/runtime/authoring-work'])
        self.assertIn('inspect-and-export-recorded-content', sections['references/runtime/authoring-work'])
        self.assertIn('bind-reference-wording-to-prepared-media', sections['references/runtime/reference-delivery'])
        for route in ('reference-artifacts', 'generation', 'repose'):
            self.assertIn('references/runtime/prompt-only-core',
                execution_routes.resolve(route, execution='external', operation='author')['section_owners'])

    def test_saved_staging_and_target_deferral_are_unchanged(self):
        import route_reading
        base = {'stage': 'definition', 'composition': 'compose', 'source_formats': ['text'],
                'documents': [], 'render_operation': 'generation', 'conditions': []}
        self.assertEqual(scope.initial_stage(None), 'definition')
        self.assertEqual(scope.initial_stage({'retain': ['identity'], 'change': ['depiction']}), 'depiction')
        self.assertEqual(scope.initial_stage({'retain': ['identity'], 'change': ['rendition']}), 'rendition')
        for stage, next_stage in zip(scope.STAGES, ('depiction', 'rendition', 'prepare', None)):
            selected = {**base, 'stage': stage}
            self.assertEqual(scope.next_stage(selected), next_stage)
            self.assertEqual(route_reading._knowledge_requirements({'authoring_scope': selected})['writing'],
                             stage in {'rendition', 'prepare'})
        saved = {**base, 'stage': 'rendition'}
        for conditions in ([], ['render-intent']):
            saved['conditions'] = conditions
            docs = execution_routes.resolve('prompt-only', execution='authored', authoring_scope=saved)['section_owners']
            rendering = {row['section_id'] for row in docs['references/runtime/render-contract']}
            self.assertEqual('represent-the-selected-design' in rendering, bool(conditions))

    @staticmethod
    def call(argv, *, ok=True):
        completed = subprocess.run(argv, cwd=execution_routes.ROOT, text=True, encoding='utf-8', capture_output=True)
        if ok and completed.returncode:
            raise AssertionError(completed.stdout + '\n' + completed.stderr)
        if not ok and completed.returncode == 0:
            raise AssertionError('Expected a rejected invocation: ' + completed.stdout)
        return json.loads(completed.stdout)

    def test_cli_continuation_reuse_and_conflict_diagnostics(self):
        with tempfile.TemporaryDirectory(prefix='cpb-conversation-cli-') as directory:
            ledger = str(Path(directory) / 'reads.jsonl')
            base = [sys.executable, str(execution_routes.ROOT / 'scripts/execution_routes.py'), 'read']
            first = self.call([*base, 'prompt-only', '--delivery', 'conversation', '--stage', 'definition',
                '--source-format', 'image', '--source-format', 'json', '--feature', 'reference-delivery',
                '--condition', 'multiple-results', '--fresh-context', '--reading-ledger', ledger,
                '--all', '--page-bytes', '32768'])
            self.assertIsNone(first['reading'])
            self.assertEqual(first['metadata']['authoring_scope']['composition'], 'compose')
            conflicted = self.call([*first['actions']['continue']['argv'], '--stage', 'rendition'], ok=False)
            self.assertIn('fixes its', conflicted['error'])
            current = first
            while current['reading'] is None:
                current = self.call((current['actions']['continue'] or current['actions']['all'])['argv'])
            first_record = c.load(Path(current['reading']['record_absolute']))
            from state_protocol import read_schema, validate_against_schema
            schema = read_schema(execution_routes.ROOT / 'schemas/route-reading.schema.json')
            self.assertEqual(validate_against_schema(first_record, schema), [])
            self.assertEqual(first_record['authoring_scope']['source_formats'], ['image', 'json'])
            next_stage = current['context_reuse']['authoring_stages']['rendition']['argv']
            current = self.call([*next_stage, '--all'])
            while current['reading'] is None:
                current = self.call((current['actions']['continue'] or current['actions']['all'])['argv'])
            second_record = c.load(Path(current['reading']['record_absolute']))
            self.assertEqual(second_record['authoring_scope']['stage'], 'rendition')
            self.assertEqual(second_record['authoring_scope']['conditions'], first_record['authoring_scope']['conditions'])
            self.assertGreater(current['progress']['reused_bytes'], 0)
            restarted = self.call([*current['actions']['restart']['argv'], '--all'])
            self.assertEqual(restarted['metadata']['authoring_scope'], second_record['authoring_scope'])
            self.assertEqual(restarted['progress']['reused_bytes'], 0)
            while restarted['reading'] is None:
                restarted = self.call((restarted['actions']['continue'] or restarted['actions']['all'])['argv'])
            conflict = self.call([*base, '--choices', 'missing.json', '--delivery', 'conversation',
                                  '--stage', 'definition'], ok=False)
            self.assertIn('--choices owns its authoring scope', conflict['error'])

    def test_selected_target_activates_guide_even_without_a_named_family(self):
        import route_reading
        from model_prompt_input_fixtures import prompt_input
        root = execution_routes.ROOT
        paths = {'prompt-writing-guide': root / 'packs/commons/resources/prompt-writing-guide/guide.json',
                 'prompt-dialects': root / 'packs/commons/resources/prompt-dialects/dialects.json'}
        def resources(name):
            raw = paths[name].read_bytes()
            return {'source_pack': 'commons', 'path': paths[name].relative_to(root).as_posix(),
                    'sha256': c.digest(raw)}, raw
        model = {'id': 'fixture-neutral-model',
            'prompt_input': prompt_input('descriptive'),
            'recommended_positive_prompt': 'Retain this complete target recommendation.',
            'offerings': [{'service': 'fixture-host', 'model_identifier': 'fixture-target'}]}
        with tempfile.TemporaryDirectory(prefix='cpb-conversation-model-') as directory:
            model_file = Path(directory) / 'model.json'
            model_file.write_bytes(c.encoded(model))
            for target in ({'model_record': model}, {'model_file': model_file}, {'dialect': 'novelai'}):
                with self.subTest(target=next(iter(target))):
                    record, bodies = route_reading.capture('reference-artifacts', execution='authored',
                        operation='author', resource_reader=resources, **target)
                    self.assertIn('prompt-dialect', record['features'])
                    self.assertEqual(set(record['resources']), {'prompt-writing-guide', 'prompt-dialects'})
                    self.assertEqual(record['resources']['prompt-writing-guide']['status'], 'present')
                    delivered = [raw for meta, raw in bodies if meta['kind'] == 'resource'
                                 and meta['resource'] == 'prompt-writing-guide'][0]
                    self.assertTrue(json.loads(delivered)['sections'])
                    if 'dialect' not in target:
                        self.assertIsNone(record['resources']['prompt-writing-guide']['dialect'])
                        card = [raw for meta, raw in bodies if meta['kind'] == 'model'][0]
                        self.assertIn(b'Retain this complete target recommendation.', card)
            record, _ = route_reading.capture('reference-artifacts', execution='authored',
                operation='review', resource_reader=resources, model_record=model)
            self.assertEqual(record['resources']['prompt-writing-guide']['status'], 'present')

    def test_direct_depiction_and_rendition_deliver_the_applicable_target_guide(self):
        import route_reading
        from knowledge_documents import DocumentReader
        from model_prompt_input_fixtures import prompt_input
        root = execution_routes.ROOT
        paths = {'prompt-writing-guide': root / 'packs/commons/resources/prompt-writing-guide/guide.json',
                 'prompt-dialects': root / 'packs/commons/resources/prompt-dialects/dialects.json'}
        def resources(name):
            raw = paths[name].read_bytes()
            return {'source_pack': 'commons', 'path': paths[name].relative_to(root).as_posix(),
                    'sha256': c.digest(raw)}, raw
        model = {'id': 'fixture-tag-model', 'prompt_dialect': 'novelai',
                 'prompt_input': prompt_input('tag-based', vocabularies=('fixture',)),
                 'recommended_positive_prompt': 'Keep the complete selected target guidance.',
                 'offerings': [{'service': 'fixture-host', 'model_identifier': 'fixture-target'}]}
        reader = DocumentReader(lambda path: (root / path).read_bytes())
        guide = reader.acquire('references/runtime/prompt-writing-guide')
        original = json.loads(paths['prompt-writing-guide'].read_bytes())
        cases = [('model', {'model_record': model}, 'novelai'),
                 ('family', {'dialect': 'novelai'}, 'novelai'),
                 ('feature', {'features': ['prompt-dialect']}, None)]
        for stage in ('depiction', 'rendition'):
            selected = scope.conversation(stage=stage, source_formats=['text'])
            for name, target, family in cases:
                with self.subTest(stage=stage, target=name):
                    record, bodies = route_reading.capture('prompt-only', execution='authored',
                        operation='author', authoring_scope=selected, resource_reader=resources, **target)
                    self.assertIn('prompt-dialect', record['features'])
                    self.assertEqual(set(record['resources']), {'prompt-writing-guide', 'prompt-dialects'})
                    guide_bodies = {meta['section_id']: raw for meta, raw in bodies
                                    if meta['kind'] == 'document-section'
                                    and meta['document_id'] == 'references/runtime/prompt-writing-guide'}
                    self.assertEqual(guide_bodies, {part.section_id: part.raw for part in guide.sections})
                    captured = {meta['resource']: json.loads(raw) for meta, raw in bodies if meta['kind'] == 'resource'}
                    self.assertEqual(record['resources']['prompt-writing-guide']['dialect'], family)
                    self.assertEqual(len(captured['prompt-writing-guide']['sections']), len(original['sections']))
                    for actual, source in zip(captured['prompt-writing-guide']['sections'], original['sections']):
                        expected = source if not source.get('dialects') or family in source['dialects'] else {
                            'id': source['id'], 'dialects': source['dialects']}
                        self.assertEqual(actual, expected)
                    dialects = {row['id'] for row in captured['prompt-dialects']['dialects']}
                    self.assertEqual(dialects, {family} if family else set())
                    if name == 'model':
                        cards = [raw for meta, raw in bodies if meta['kind'] == 'model']
                        self.assertEqual(len(cards), 1)
                        self.assertIn(b'Keep the complete selected target guidance.', cards[0])
            portable, _ = route_reading.capture('prompt-only', execution='authored',
                operation='author', authoring_scope=selected, resource_reader=resources)
            self.assertNotIn('prompt-dialect', portable['features'])
            self.assertEqual(portable['resources'], {})
            self.assertNotIn('references/runtime/prompt-writing-guide',
                             {row['document_id'] for row in portable['documents']})

    def test_paged_direct_entry_delivers_full_originals_and_reuses_only_current_bodies(self):
        import io
        import route_reading
        from knowledge_documents import DocumentReader
        root = execution_routes.ROOT
        paths = {'prompt-writing-guide': root / 'packs/commons/resources/prompt-writing-guide/guide.json',
                 'prompt-dialects': root / 'packs/commons/resources/prompt-dialects/dialects.json'}
        def resources(name):
            raw = paths[name].read_bytes()
            return {'source_pack': 'commons', 'path': paths[name].relative_to(root).as_posix(),
                    'sha256': c.digest(raw)}, raw
        def body_key(meta):
            if meta['kind'] == 'document-section':
                return ('document-section', meta['document_id'], meta['section_id'])
            if meta['kind'] == 'resource':
                return ('resource', meta['resource'])
            return ('model', meta['id'])
        features = ['recurring-identity', 'novelai']
        def selected(stage):
            return scope.conversation(stage=stage, source_formats=['text'])
        def expected(stage):
            _, bodies = route_reading.capture('prompt-only', features, execution='authored', operation='author',
                authoring_scope=selected(stage), dialect='novelai', resource_reader=resources)
            return {body_key(meta): raw for meta, raw in bodies}
        def finish(result, ledger):
            chunks = {}
            pages = 0
            while True:
                pages += 1
                for item in result['body']:
                    meta, raw = item['metadata'], item['text'].encode('utf-8')
                    key = body_key(meta)
                    current = chunks.setdefault(key, bytearray())
                    self.assertEqual(meta['start'], len(current), key)
                    current.extend(raw)
                    self.assertEqual(meta['end'], len(current), key)
                if result['reading'] is not None:
                    break
                result = route_reading.read_page(cursor=result['cursor'], root=root, ledger=ledger,
                    page_bytes=4096, stream=io.StringIO())
            self.assertGreater(pages, 1)
            return result, {key: bytes(value) for key, value in chunks.items()}
        with tempfile.TemporaryDirectory(prefix='cpb-conversation-direct-') as directory:
            ledger = Path(directory) / 'reads.jsonl'
            with patch.object(route_reading, '_live_resource_reader', return_value=resources):
                first_expected, next_expected = expected('depiction'), expected('rendition')
                originals = DocumentReader(lambda path: (root / path).read_bytes())
                for key, raw in {**first_expected, **next_expected}.items():
                    if key[0] == 'document-section':
                        self.assertEqual(raw, originals.acquire(key[1]).section(key[2]).raw, key)
                first, first_bodies = finish(route_reading.read_page(route='prompt-only', features=features,
                    execution='authored', operation='author', authoring_scope=selected('depiction'),
                    dialect='novelai', root=root, ledger=ledger, page_bytes=4096, stream=io.StringIO()), ledger)
                self.assertEqual(first_bodies, first_expected)
                self.assertEqual(first['progress']['reused_bytes'], 0)
                continued, new_bodies = finish(route_reading.read_page(route='prompt-only', features=features,
                    execution='authored', operation='author', authoring_scope=selected('rendition'),
                    dialect='novelai', root=root, ledger=ledger, page_bytes=4096, stream=io.StringIO(),
                    known_reading_keys=[first['reading']['key']]), ledger)
                missing = {key: raw for key, raw in next_expected.items() if first_expected.get(key) != raw}
                self.assertEqual(new_bodies, missing)
                self.assertGreater(continued['progress']['reused_bytes'], 0)
                fresh, fresh_bodies = finish(route_reading.read_page(route='prompt-only', features=features,
                    execution='authored', operation='author', authoring_scope=selected('rendition'),
                    dialect='novelai', root=root, ledger=ledger, page_bytes=4096, stream=io.StringIO()), ledger)
                self.assertEqual(fresh['progress']['reused_bytes'], 0)
                self.assertEqual(fresh_bodies, next_expected)

    def test_deferred_family_survives_the_snapshot_and_next_stage(self):
        import argparse
        import contextlib
        import io
        import route_reading
        root = execution_routes.ROOT
        paths = {'prompt-writing-guide': root / 'packs/commons/resources/prompt-writing-guide/guide.json',
                 'prompt-dialects': root / 'packs/commons/resources/prompt-dialects/dialects.json'}
        def resources(name):
            raw = paths[name].read_bytes()
            return {'source_pack': 'commons', 'path': paths[name].relative_to(root).as_posix(),
                    'sha256': c.digest(raw)}, raw
        with tempfile.TemporaryDirectory(prefix='cpb-conversation-family-') as directory:
            ledger = Path(directory) / 'reads.jsonl'
            parser = argparse.ArgumentParser()
            route_reading.add_read_arguments(parser)
            args = parser.parse_args(['prompt-only', '--delivery', 'conversation', '--stage', 'definition',
                '--source-format', 'text', '--dialect', 'novelai', '--reading-ledger', str(ledger),
                '--all', '--page-bytes', '1000000'])
            with (patch.object(route_reading, '_configure_runtime', return_value=None),
                  patch.object(route_reading, '_live_resource_reader', return_value=resources),
                  contextlib.redirect_stdout(io.StringIO())):
                first = route_reading.read_command(args, parser)
                self.assertIsNotNone(first['reading'])
                self.assertEqual(first['metadata']['authoring_scope']['stage'], 'definition')
                self.assertEqual(first['metadata']['model'], None)
                action = first['context_reuse']['authoring_stages']['rendition']['argv']
                self.assertEqual(action[action.index('--dialect') + 1], 'novelai')
                next_args = parser.parse_args([*action[3:], '--all'])
                second = route_reading.read_command(next_args, parser)
            self.assertIsNotNone(second['reading'])
            completed = c.load(Path(second['reading']['record_absolute']))
            self.assertEqual(completed['resources']['prompt-writing-guide']['dialect'], 'novelai')

    def test_unknown_sources_reuse_does_not_assert_a_reference_image(self):
        import argparse
        import contextlib
        import io
        import route_reading
        with tempfile.TemporaryDirectory(prefix='cpb-conversation-unknown-') as directory:
            ledger = Path(directory) / 'reads.jsonl'
            parser = argparse.ArgumentParser()
            route_reading.add_read_arguments(parser)
            args = parser.parse_args(['prompt-only', '--delivery', 'conversation', '--stage', 'definition',
                '--reading-ledger', str(ledger), '--all', '--page-bytes', '1000000'])
            with patch.object(route_reading, '_configure_runtime', return_value=None), contextlib.redirect_stdout(io.StringIO()):
                first = route_reading.read_command(args, parser)
                selection = first['metadata']['authoring_scope']
                self.assertEqual(selection['conditions'], ['unknown-sources'])
                self.assertIn('reference-delivery', first['metadata']['features'])
                action = first['context_reuse']['authoring_stages']['rendition']['argv']
                args = parser.parse_args([*action[3:], '--all'])
                second = route_reading.read_command(args, parser)
            self.assertEqual(second['metadata']['authoring_scope']['conditions'], ['unknown-sources'])
            self.assertIn('reference-delivery', second['metadata']['features'])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main(verbosity=2)
