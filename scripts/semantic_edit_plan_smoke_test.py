"""Generic edit bindings and external production recovery on real local images."""
from __future__ import annotations

import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import production_case_fixtures as cases
import semantic_edit_plan as edits
import image_input as inputs
from model_prompt_input_fixtures import prompt_input

REFERENCE_DIRECTION = ('Use Image {{reference:design:attachment_number}} for {{reference:design:controls}}; '
                       'retain {{reference:scene:controls}} from Image {{reference:scene:attachment_number}}.')
PROMPT = ('Edit the cafe interior. Change the wall color behind the vase. ' + REFERENCE_DIRECTION)
PROMPT_FINAL = ('Edit the cafe interior. Change the wall color behind the vase. '
                'Use Image 2 for vase geometry; retain composition, camera framing from Image 1.')
BOARD_REFERENCE_DIRECTION = ('Image {{reference:scene:attachment_number}} supplies {{reference:scene:controls}}. '
    'Image {{reference:design:attachment_number}} supplies {{reference:design:controls}}.')
TARGET = {'service': 'synthetic-host', 'model_identifier': 'vendor:example-editor@1', 'operation': 'edit'}


def png(color, size=(24, 16)):
    from PIL import Image
    output = io.BytesIO()
    Image.new('RGB', size, color).save(output, format='PNG')
    return output.getvalue()


def write(root, name, value):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value if isinstance(value, bytes) else c.encoded(value))


def sync_external_prompt(root, plan, body=PROMPT):
    """Author the complete synthetic delivery and saved request from shared text."""
    from request_contract import put
    external = plan['external_request']
    request = c.load(root / external['file'])
    prompt = body
    put(request, external['prompt_field'], prompt)
    write(root, external['file'], request)
    write(root, 'prompt.txt', prompt.encode('utf-8'))
    return prompt


def reauthor_bound_text(binding):
    """Recompute source transformation for an intentional malformed-text probe."""
    external = binding['external_request']
    external.pop('reference_text')
    request, record = inputs.resolve_request_text(binding, external, external['request'])
    external.update(request=request, reference_text=record, request_sha256=c.content_id(request))


def setup_plan(root):
    """A generic product scene and construction view, with synthetic evidence."""
    root.mkdir(parents=True, exist_ok=True)
    write(root, 'scene.png', png((20, 80, 100)))
    write(root, 'design.png', png((120, 30, 80), (32, 24)))
    write(root, 'model-evidence.json', {'synthetic': True, 'requested': 'Example Editor 1',
                                      'catalog_status': 'missing', 'offered_target': TARGET})
    write(root, 'upload-evidence.json', {'synthetic': True, 'images': [
        {'source_sha256': c.sha256_file(root / 'scene.png'), 'image_id': 'synthetic-scene'},
        {'source_sha256': c.sha256_file(root / 'design.png'), 'image_id': 'synthetic-design'}]})
    write(root, 'request.json', {'model': TARGET['model_identifier'], 'operation': TARGET['operation'],
                                'prompt': PROMPT, 'count': 1, 'images': ['synthetic-scene', 'synthetic-design']})
    write(root, 'prompt.txt', PROMPT.encode('utf-8'))
    plan = {'artifact_type': 'semantic-edit-plan', 'source': 'scene',
            'edit': {'target': 'wall behind the vase', 'change': 'replace the wall color',
                     'preserve': ['vase geometry', 'camera framing'], 'required_reference_roles': ['scene', 'geometry']},
            'model': {'requested': 'Example Editor 1', 'catalog_status': 'missing', 'catalog_model': None,
                      'prompt_input': prompt_input('descriptive'),
                      'target': copy.deepcopy(TARGET), 'evidence': {'path': 'model-evidence.json',
                      'sha256': c.sha256_file(root / 'model-evidence.json'), 'locator': 'whole synthetic lookup'}},
            'references': [
                {'id': 'scene', 'role': 'scene', 'file': 'scene.png', 'use_for': ['composition', 'camera framing'],
                 'do_not_transfer': ['old wall color']},
                {'id': 'design', 'role': 'geometry', 'file': 'design.png', 'use_for': ['vase geometry'],
                 'do_not_transfer': ['reference pose', 'reference background']}],
            'review_criteria': ['wall', 'geometry'],
            'external_request': {'file': 'request.json', 'model_field': ['model'], 'prompt_field': ['prompt'],
                                 'count_field': ['count'], 'operation_field': ['operation'], 'count': 1,
                                 'reference_fields': [
                                     {'reference': ident, 'field': ['images', i], 'value': 'synthetic-' + ident,
                                      'evidence': {'path': 'upload-evidence.json',
                                      'sha256': c.sha256_file(root / 'upload-evidence.json'),
                                      'locator': 'synthetic image ' + str(i)}} for i, ident in enumerate(('scene', 'design'))]}}
    edit = {key: plan.pop(key) for key in ('source', 'edit', 'review_criteria')}
    edit['artifact_type'] = 'semantic-edit-plan'
    plan['artifact_type'] = 'image-input-plan'
    write(root, 'edit-plan.json', edit)
    sync_external_prompt(root, plan)
    write(root, 'image-input.json', plan)
    return plan


def setup_text_only_plan(root):
    """An exact synthetic image request with no source image or media field."""
    root.mkdir(parents=True, exist_ok=True)
    target = {'service': 'synthetic-host', 'model_identifier': 'vendor:example-generator@1', 'operation': 'generate'}
    prompt = 'A blue glass vase stands on a square table.'
    write(root, 'model-evidence.json', {'synthetic': True, 'offered_target': target})
    write(root, 'request.json', {'model': target['model_identifier'], 'operation': target['operation'],
                                'prompt': prompt, 'count': 1})
    write(root, 'request-schema.json', {'type': 'object', 'additionalProperties': False,
        'required': ['model', 'operation', 'prompt', 'count'],
        'properties': {'model': {'const': target['model_identifier']}, 'operation': {'const': 'generate'},
                       'prompt': {'type': 'string', 'minLength': 1}, 'count': {'type': 'integer', 'minimum': 1}}})
    write(root, 'prompt.txt', prompt.encode('utf-8'))
    plan = {'artifact_type': 'image-input-plan',
        'model': {'requested': 'Example Generator 1', 'catalog_status': 'missing', 'catalog_model': None,
            'prompt_input': prompt_input('descriptive'),
            'target': target, 'evidence': {'path': 'model-evidence.json',
                'sha256': c.sha256_file(root / 'model-evidence.json'), 'locator': 'whole synthetic target'}},
        'references': [], 'external_request': {'file': 'request.json',
            'sha256': c.sha256_file(root / 'request.json'), 'model_field': ['model'], 'operation_field': ['operation'],
            'prompt_field': ['prompt'], 'count_field': ['count'], 'count': 1, 'reference_fields': [],
            'schema': {'path': 'request-schema.json', 'sha256': c.sha256_file(root / 'request-schema.json'),
                       'pointer': []}}}
    write(root, 'image-input.json', plan)
    return plan


def synthetic_external_record(plan, model_id='example-editor'):
    """An explicit catalog target for binding tests, not provider evidence."""
    model = plan['model']
    return {'id': model_id, 'prompt_input': copy.deepcopy(model['prompt_input']),
            **({'prompt_dialect': model['prompt_dialect']} if 'prompt_dialect' in model else {}),
            'supports_negative_prompt': True,
            'offerings': [{**{key: model['target'][key] for key in ('service', 'model_identifier')},
                'request_keys': {'prompt': ['prompt'], 'negative prompt': ['negative_text']}}]}


class SemanticEditPlanTests(unittest.TestCase):
    """Private plan mutations against a class-owned default pack runtime."""

    @staticmethod
    def build(base):
        from catalog_retrieval import runtime
        runtime.configure_pack_runtime(None)
        root = base / 'studio'
        plan = setup_plan(root)
        return {'root': root, 'settings': runtime.selected_pack_settings()}, {'plan': plan}

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        case, metadata = cases.CaseTemplate.for_test(self, Path(self.temp.name), self.build, self._case_template)
        self.root = case['root']
        self.plan = metadata['plan']

    def validate(self):
        return inputs.validate(self.plan, self.root)

    def test_public_cli_accepts_nested_relative_paths(self):
        import contextlib
        write(self.root, 'plans/edit-plan.json', c.load(self.root / 'edit-plan.json'))
        write(self.root, 'plans/image-input.json', c.load(self.root / 'image-input.json'))
        output = io.StringIO()
        arguments = ['semantic_edit_plan.py', 'plans/edit-plan.json',
            '--image-input', 'plans/image-input.json', '--root', str(self.root),
            '--out', 'bindings/edit.json']
        with patch('sys.argv', arguments), contextlib.redirect_stdout(output):
            self.assertEqual(edits.main(), 0, output.getvalue())
        result = json.loads(output.getvalue())
        self.assertTrue(result['ok'])
        self.assertEqual(result['binding'], str(self.root / 'bindings/edit.json'))
        edits.validate_binding(c.load(self.root / 'bindings/edit.json'))
        # A backslash path is refused with the /-separated form to write, as every studio file option does.
        refused = io.StringIO()
        arguments = ['semantic_edit_plan.py', 'plans\\edit-plan.json',
            '--image-input', 'plans/image-input.json', '--root', str(self.root), '--out', 'bindings/other.json']
        with patch('sys.argv', arguments), contextlib.redirect_stdout(refused):
            self.assertNotEqual(edits.main(), 0)
        diagnostic = json.loads(refused.getvalue())['diagnostics'][0]
        self.assertEqual(diagnostic['code'], 'INPUT_SCHEMA_INVALID')
        self.assertIn('plans/edit-plan.json', diagnostic['required_action'])
        self.assertFalse((self.root / 'bindings/other.json').exists())

    def test_binding_keeps_generic_roles_exact_target_and_all_original_hashes(self):
        result = self.validate()
        self.assertEqual(result['status'], 'prepared-not-generated')
        self.assertEqual(result['model']['catalog_status'], 'missing')
        self.assertIsNone(result['model']['catalog_model'])
        self.assertEqual(result['model']['requested'], 'Example Editor 1')
        self.assertEqual([x['role'] for x in result['references']], ['scene', 'geometry'])
        self.assertEqual(result['references'][1]['sha256'], c.sha256_file(self.root / 'design.png'))
        self.assertEqual(result['external_request']['schema_validation'],
                         {'mode': 'bounded-probe', 'unmeasured': ['schema-unavailable']})
        inputs.validate_binding(result)

    def test_reference_context_preserves_captured_meaning_without_authoring_admission(self):
        bound = self.validate()
        expected = inputs.request_context(bound)
        retained = copy.deepcopy(bound)
        retained['external_request']['retained_authoring_detail'] = {
            'note': 'Synthetic captured metadata outside current authoring admission.'}
        retained['binding_sha256'] = c.content_id(
            {key: value for key, value in retained.items() if key != 'binding_sha256'})
        before = c.encoded(retained)
        context = inputs.request_context(retained)
        self.assertEqual(context, {**expected, 'binding_sha256': retained['binding_sha256']})
        self.assertEqual(c.encoded(retained), before)
        context['references'][0]['use_for'].append('an independent display annotation')
        self.assertEqual(c.encoded(retained), before)

        current = copy.deepcopy(self.plan)
        current['external_request']['retained_authoring_detail'] = copy.deepcopy(
            retained['external_request']['retained_authoring_detail'])
        boundaries = {
            'new-preparation': lambda: inputs.validate(current, self.root),
            'complete-binding': lambda: inputs.validate_binding(retained),
            'dispatcher-request': lambda: inputs.require_prepared(
                retained, {}, model_id='synthetic-model', target=TARGET),
            'external-authority': lambda: inputs.require_external_authority(retained, {}),
            'external-scope': lambda: inputs.external_scope_projection(retained, recipient='synthetic-host'),
            'external-delivery': lambda: inputs.external_delivery(
                retained, run_directory=self.root, read_object=lambda key: b''),
        }
        for name, operation in boundaries.items():
            with self.subTest(boundary=name), self.assertRaisesRegex(ValueError, 'image input plan:'):
                operation()

    def test_reference_context_rejects_broken_seals_and_invalid_source_hashes(self):
        bound = self.validate()
        changed = copy.deepcopy(bound)
        changed['references'][0]['use_for'].append('changed influence')
        with self.assertRaisesRegex(ValueError, 'binding integrity mismatch'):
            inputs.request_context(changed)
        for field, value in (('status', 'generated'), ('plan_sha256', 'not-a-digest')):
            with self.subTest(field=field):
                changed = copy.deepcopy(bound)
                changed[field] = value
                changed['binding_sha256'] = c.content_id(
                    {key: item for key, item in changed.items() if key != 'binding_sha256'})
                with self.assertRaises(ValueError):
                    inputs.request_context(changed)
        changed = copy.deepcopy(bound)
        changed['references'][0]['sha256'] = 'not-a-digest'
        changed['binding_sha256'] = c.content_id(
            {key: value for key, value in changed.items() if key != 'binding_sha256'})
        with self.assertRaises(ValueError):
            inputs.request_context(changed)

    def test_saved_external_input_preserves_request_and_media_without_authoring_admission(self):
        bound = self.validate()
        objects = {c.sha256_file(path): path.read_bytes() for path in self.root.iterdir() if path.is_file()}
        expected = inputs.external_delivery(bound, run_directory=self.root, read_object=objects.__getitem__)
        retained = copy.deepcopy(bound)
        retained['external_request']['retained_authoring_detail'] = {
            'note': 'Synthetic captured metadata outside current authoring admission.'}
        retained['binding_sha256'] = c.content_id(
            {key: value for key, value in retained.items() if key != 'binding_sha256'})
        before = c.encoded(retained)
        view = inputs.external_input_view(retained, run_directory=self.root, read_object=objects.__getitem__)
        self.assertEqual(view, expected)
        view['request']['prompt'] = 'An independent display annotation.'
        self.assertEqual(c.encoded(retained), before)
        with self.assertRaisesRegex(ValueError, 'image input plan:'):
            inputs.external_delivery(retained, run_directory=self.root, read_object=objects.__getitem__)

        changed = copy.deepcopy(retained)
        changed['external_request']['request']['prompt'] += ' A changed request.'
        changed['binding_sha256'] = c.content_id(
            {key: value for key, value in changed.items() if key != 'binding_sha256'})
        with self.assertRaisesRegex(ValueError, 'request hash'):
            inputs.external_input_view(changed, run_directory=self.root, read_object=objects.__getitem__)
        with self.assertRaisesRegex(ValueError, 'media checksum'):
            inputs.external_input_view(retained, run_directory=self.root, read_object=lambda key: b'changed')

    def test_revision_scopes_compare_words_across_new_request_files(self):
        before = self.validate()
        retained = copy.deepcopy(before)
        plan = copy.deepcopy(self.plan)
        evidence = plan['model']['evidence']
        write(self.root, 'copied-model-evidence.json', (self.root / evidence['path']).read_bytes())
        evidence['path'] = 'copied-model-evidence.json'
        request = c.load(self.root / 'request.json')
        request['prompt'] += ' Use a pale blue wall.'
        write(self.root, 'revised-request.json', request)
        plan['external_request']['file'] = 'revised-request.json'
        after = inputs.validate(plan, self.root)
        compared = inputs.revision_scopes(before, after)
        self.assertEqual(compared['scopes'], ['delivery'])
        self.assertTrue({'request.json', 'revised-request.json', 'model-evidence.json',
                         'copied-model-evidence.json'} <= set(compared['paths']))
        self.assertEqual(before, retained)

    def test_revision_scopes_keep_nontext_changes_in_execution(self):
        before = self.validate()
        original_request = (self.root / 'request.json').read_bytes()
        original_image = (self.root / 'design.png').read_bytes()
        for change in ('service', 'model', 'operation', 'count', 'native-control',
                       'unbound-text', 'reference-image', 'reference-use'):
            with self.subTest(change=change):
                plan = copy.deepcopy(self.plan)
                request = c.decode(original_request)
                request['prompt'] += ' Use a pale blue wall.'
                if change == 'service':
                    plan['model']['target']['service'] = 'another-synthetic-host'
                elif change == 'model':
                    plan['model']['target']['model_identifier'] = request['model'] = 'vendor:other-editor@1'
                elif change == 'operation':
                    plan['model']['target']['operation'] = request['operation'] = 'another-edit'
                elif change == 'count':
                    plan['external_request']['count'] = request['count'] = 2
                elif change == 'native-control':
                    request['quality'] = 'high'
                elif change == 'unbound-text':
                    request['other_instructions'] = 'Add a cup.'
                elif change == 'reference-image':
                    write(self.root, 'design.png', png((70, 20, 40), (32, 24)))
                else:
                    plan['references'][1]['do_not_transfer'].append('color')
                write(self.root, 'request.json', request)
                after = inputs.validate(plan, self.root)
                self.assertEqual(inputs.revision_scopes(before, after)['scopes'], ['delivery', 'execution'])
                (self.root / 'design.png').write_bytes(original_image)

    def test_revision_scopes_negative_text_is_delivery(self):
        self.plan['external_request']['negative_field'] = ['negative_text']
        request = c.load(self.root / 'request.json')
        request['negative_text'] = 'A printed label.'
        write(self.root, 'request.json', request)
        before = self.validate()
        request['negative_text'] = 'A printed label or a watermark.'
        write(self.root, 'request.json', request)
        self.assertEqual(inputs.revision_scopes(before, self.validate())['scopes'], ['delivery'])

    def test_revision_uncomparable_input_retains_dependency_scope(self):
        import production_operations as workflow
        before_input = self.validate()
        request = c.load(self.root / 'request.json')
        request['prompt'] += ' Use a pale blue wall.'
        write(self.root, 'revised-request.json', request)
        plan = copy.deepcopy(self.plan)
        plan['external_request']['file'] = 'revised-request.json'
        after_input = inputs.validate(plan, self.root)
        task = {'delivery': {'path': 'prompt.txt'}, 'sources': [], 'criteria': [],
                'image_input': 'image-input.json', 'direction': {
                    'purpose': 'Synthetic scene.', 'intended_effect': 'Visible wall color.', 'basis': [],
                    'action_slice': None, 'limitations': [], 'decisions': [], 'source_allowances': []}}
        before = {'task': task, 'task_path': 'task.json', 'dependencies': [
            {'space': 'studio', 'path': 'image-input.json', 'sha256': before_input['plan_sha256']},
            {'space': 'studio', 'path': 'request.json', 'sha256': before_input['external_request']['sha256']}]}
        after = {'task': copy.deepcopy(task), 'task_path': 'task.json', 'dependencies': [
            {'space': 'studio', 'path': 'image-input.json', 'sha256': after_input['plan_sha256']},
            {'space': 'studio', 'path': 'revised-request.json', 'sha256': after_input['external_request']['sha256']}]}
        self.assertEqual(workflow.changed_scopes(before, after, before_inputs=before_input,
                         after_inputs=after_input), ['delivery'])
        invalid = copy.deepcopy(after_input)
        invalid['external_request'].pop('prompt_check')
        for value in (None, invalid):
            with self.subTest(input=value is None):
                self.assertIsNone(inputs.revision_scopes(before_input, value))
                self.assertEqual(workflow.changed_scopes(before, after, before_inputs=before_input,
                                 after_inputs=value), ['execution'])

    def test_external_review_covers_pixels_and_every_request_field(self):
        from production_request import draft_external_decision, check_external_authorization
        from production_fixtures import ACTOR, assess_rendition
        from production_store import CurrentAuthority
        binding = self.validate()
        decision = draft_external_decision(binding, actor=ACTOR)
        assess_rendition(decision['rendition_review'])
        grant = {'id': 'synthetic-grant', 'submission_validation_modes': ['bounded-probe'], 'request_scope': None}
        write(self.root, 'principal.txt', b'Synthetic individual instruction for this one complete input.')
        issuer = 'SYNTHETIC TEST FIXTURE'
        decision['principal_approval'] = {
            'request_sha256': binding['external_request']['request_sha256'], 'principal': issuer,
            'evidence': {'path': 'principal.txt', 'sha256': c.sha256_file(self.root / 'principal.txt'), 'locator': 'whole'}}
        prepared = {'task': {'task_id': 'synthetic-input-task', 'production_id': 'synthetic-input'}}
        authority = CurrentAuthority('synthetic-input-task', {'data': {'authority': {'issuer': issuer}}}, ())

        def authorization(value):
            consumer = {'image_input': value}
            request = {'actor': ACTOR, 'request_decision': copy.deepcopy(decision), 'payload': {
                'consumer_sha256': c.content_id(consumer), 'recipient': 'synthetic-host',
                'count': value['external_request']['count'], 'image_input_sha256': value['binding_sha256'],
                'external_request_sha256': value['external_request']['request_sha256'], 'target': value['model']['target']}}
            return consumer, request

        check_external_authorization(*authorization(binding), grant, root=self.root, prepared=prepared, authority=authority)
        request_path = self.root / self.plan['external_request']['file']
        original_request, original_image = request_path.read_bytes(), (self.root / 'design.png').read_bytes()
        for change in ('native-negative', 'native-parameter', 'additional-text', 'supplied-image', 'reference-scope'):
            with self.subTest(change=change):
                request = c.decode(original_request)
                plan = copy.deepcopy(self.plan)
                if change == 'native-negative':
                    request['negative_prompt'] = 'No printed label.'
                elif change == 'native-parameter':
                    request['quality'] = 'high'
                elif change == 'additional-text':
                    request['instructions'] = 'Place a small cup beside the vase.'
                elif change == 'supplied-image':
                    write(self.root, 'design.png', png((70, 20, 40), (32, 24)))
                else:
                    plan['references'][1]['do_not_transfer'].append('color')
                write(self.root, 'request.json', request)
                changed = inputs.validate(plan, self.root)
                self.assertNotEqual(changed['binding_sha256'], binding['binding_sha256'])
                with self.assertRaisesRegex(ValueError, 'another complete model input'):
                    check_external_authorization(*authorization(changed), grant, root=self.root,
                                                 prepared=prepared, authority=authority)
                request_path.write_bytes(original_request)
                (self.root / 'design.png').write_bytes(original_image)

    def test_missing_required_reference_role_is_rejected(self):
        edit = c.load(self.root / 'edit-plan.json')
        edit['edit']['required_reference_roles'].append('surface-material')
        with self.assertRaisesRegex(ValueError, 'missing required reference roles'):
            edits.validate(edit, self.validate())

    def test_external_delegation_does_not_cover_another_model_reference_or_recipient(self):
        import request_scope
        binding = self.validate()
        scope = {'plan': copy.deepcopy(self.plan['model']['evidence']), 'cases': [
            request_scope.build_external_case(binding, recipient='synthetic-host', identifier='scene',
                productions=['scene'], variations={}, review_criteria=[])]}

        def assess(value, recipient='synthetic-host'):
            return request_scope.assess_external(scope, case_id='scene', binding=value, recipient=recipient,
                production='scene', modes=['bounded-probe'])

        self.assertEqual(assess(binding)['state'], 'delegated-ready')
        originals = {name: (self.root / name).read_bytes() for name in
                     ('request.json', 'model-evidence.json', 'design.png', 'upload-evidence.json')}
        for change in ('model', 'reference-image', 'reference-scope', 'recipient'):
            with self.subTest(change=change):
                plan = copy.deepcopy(self.plan)
                if change == 'model':
                    plan['model']['target']['model_identifier'] = 'vendor:another-editor@1'
                    write(self.root, 'model-evidence.json', {'synthetic': True, 'offered_target': plan['model']['target']})
                    plan['model']['evidence']['sha256'] = c.sha256_file(self.root / 'model-evidence.json')
                    request = c.decode(originals['request.json'])
                    request['model'] = plan['model']['target']['model_identifier']
                    write(self.root, 'request.json', request)
                elif change == 'reference-image':
                    write(self.root, 'design.png', png((70, 20, 40), (32, 24)))
                    upload = c.decode(originals['upload-evidence.json'])
                    upload['images'][1]['source_sha256'] = c.sha256_file(self.root / 'design.png')
                    write(self.root, 'upload-evidence.json', upload)
                    for row in plan['external_request']['reference_fields']:
                        row['evidence']['sha256'] = c.sha256_file(self.root / 'upload-evidence.json')
                elif change == 'reference-scope':
                    plan['references'][1]['do_not_transfer'].append('color')
                changed = inputs.validate(plan, self.root)
                result = assess(changed, 'another-host' if change == 'recipient' else 'synthetic-host')
                self.assertEqual(result['state'], 'principal-decision-required')
                expected = 'target-outside-scope' if change == 'model' else 'fixed-field-changed'
                self.assertIn(expected, {row['code'] for row in result['scope_blockers']})
                for name, raw in originals.items():
                    (self.root / name).write_bytes(raw)

    def test_duplicate_or_missing_source_reference_is_rejected(self):
        self.plan['references'][1]['id'] = 'scene'
        with self.assertRaisesRegex(ValueError, 'duplicate reference id'):
            self.validate()
        self.plan = setup_plan(self.root)
        edit = c.load(self.root / 'edit-plan.json')
        edit['source'] = 'absent'
        with self.assertRaisesRegex(ValueError, 'scene role'):
            edits.validate(edit, self.validate())

    def test_references_need_actual_decodable_images(self):
        write(self.root, 'design.png', b'not image pixels')
        with self.assertRaisesRegex(ValueError, 'actual image'):
            self.validate()

    def test_reference_free_plan_requires_a_complete_external_request(self):
        from state_protocol import validate_against_schema
        schema = c.load(inputs.SCHEMA)
        for request in ('null', 'absent', 'incomplete'):
            self.plan = setup_text_only_plan(self.root)
            if request == 'absent':
                self.plan.pop('external_request')
            else:
                self.plan['external_request'] = None if request == 'null' else {}
            with self.subTest(request=request):
                errors = validate_against_schema(self.plan, schema)
                self.assertTrue(any('external_request' in error for error in errors), errors)
                with self.assertRaisesRegex(ValueError, 'external_request'):
                    self.validate()

    def test_text_only_external_binding_pins_request_and_schema(self):
        from state_protocol import validate_against_schema
        self.plan = setup_text_only_plan(self.root)
        for name in ('scene.png', 'design.png', 'upload-evidence.json'):
            (self.root / name).unlink()
        self.assertEqual(validate_against_schema(self.plan, c.load(inputs.SCHEMA)), [])
        binding = self.validate()
        self.assertEqual(binding['references'], [])
        self.assertEqual(inputs.reference_bindings(self.plan), [])
        external = binding['external_request']
        self.assertEqual(external['request'], c.load(self.root / 'request.json'))
        self.assertEqual(external['sha256'], c.sha256_file(self.root / 'request.json'))
        self.assertEqual(external['schema']['sha256'], c.sha256_file(self.root / 'request-schema.json'))
        self.assertEqual(external['schema_validation'], {'mode': 'target-schema', 'unmeasured': []})
        inputs.validate_binding(binding)
        changed = copy.deepcopy(binding)
        changed['external_request']['request']['prompt'] = 'An uncommitted different instruction.'
        with self.assertRaisesRegex(ValueError, 'integrity mismatch'):
            inputs.validate_binding(changed)

    def test_reference_free_plan_rejects_declared_media_fields(self):
        from state_protocol import validate_against_schema
        media = copy.deepcopy(self.plan['external_request']['reference_fields'][:1])
        self.plan = setup_text_only_plan(self.root)
        self.plan['external_request']['reference_fields'] = media
        errors = validate_against_schema(self.plan, c.load(inputs.SCHEMA))
        self.assertEqual(errors, ['$.external_request.reference_fields: array is longer than maxItems'])
        with self.assertRaisesRegex(ValueError, 'reference_fields: array is longer than maxItems'):
            self.validate()

    def test_text_only_binding_cannot_supply_a_semantic_edit_source(self):
        self.plan = setup_text_only_plan(self.root)
        with self.assertRaisesRegex(ValueError, 'source must name a reference with the scene role'):
            edits.validate(c.load(self.root / 'edit-plan.json'), self.validate())

    def test_pinned_reference_change_is_rejected(self):
        self.plan['references'][1]['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.validate()

    def test_scope_types_and_explicit_conflicts_are_rejected(self):
        self.plan['references'][1]['use_for'] = 'shape'
        with self.assertRaisesRegex(ValueError, 'image input plan'):
            self.validate()
        self.plan = setup_plan(self.root)
        self.plan['references'][1]['do_not_transfer'] = ['vase geometry']
        with self.assertRaisesRegex(ValueError, 'allows and forbids'):
            self.validate()

    def test_paths_cannot_escape_the_studio(self):
        self.plan['references'][1]['file'] = '../design.png'
        with self.assertRaises(ValueError):
            self.validate()

    def test_external_request_cannot_substitute_model_or_upload(self):
        request = c.load(self.root / 'request.json')
        request['model'] = 'vendor:different-editor@1'
        write(self.root, 'request.json', request)
        with self.assertRaisesRegex(ValueError, 'substitutes'):
            self.validate()
        request['model'] = TARGET['model_identifier']
        request['images'].reverse()
        write(self.root, 'request.json', request)
        with self.assertRaisesRegex(ValueError, 'reference is missing or changed'):
            self.validate()

    def test_external_request_cannot_drop_or_add_undeclared_images(self):
        self.plan['external_request']['reference_fields'].pop()
        with self.assertRaisesRegex(ValueError, 'every selected reference'):
            self.validate()
        self.plan = setup_plan(self.root)
        request = c.load(self.root / 'request.json')
        request['images'].append('unselected-image')
        write(self.root, 'request.json', request)
        with self.assertRaisesRegex(ValueError, 'undeclared or missing reference'):
            self.validate()

    def test_media_overlap_names_both_references_and_complete_paths(self):
        fields = self.plan['external_request']['reference_fields']
        source_path = ['messages', 0, 'content', 1, 'image_url', 'url']
        fields[0]['field'] = source_path
        for conflicting_path in (source_path, source_path[:-1]):
            fields[1]['field'] = conflicting_path
            with self.subTest(path=conflicting_path):
                with self.assertRaises(ValueError) as raised:
                    self.validate()
                self.assertEqual(str(raised.exception),
                    'external media fields overlap without identical bytes and value: '
                    f"reference 'design' at {json.dumps(conflicting_path)} conflicts with "
                    f"reference 'scene' at {json.dumps(source_path)}")

    def test_media_control_overlap_names_reference_and_complete_paths(self):
        external = self.plan['external_request']
        media_path = ['messages', 0, 'content', 1, 'image_url', 'url']
        prompt_path = ['messages', 0, 'content']
        external['prompt_field'] = prompt_path
        external['reference_fields'][0]['field'] = media_path
        with self.assertRaises(ValueError) as raised:
            self.validate()
        self.assertEqual(str(raised.exception),
            f"external request fields overlap: reference 'scene' at {json.dumps(media_path)} "
            f'conflicts with request field {json.dumps(prompt_path)}')

    def test_nested_media_objects_cannot_hide_an_unbound_array_entry(self):
        request = c.load(self.root / 'request.json')
        request['images'] = [{'uri': value} for value in request['images']]
        for row in self.plan['external_request']['reference_fields']:
            row['field'].append('uri')
        write(self.root, 'request.json', request)
        sync_external_prompt(self.root, self.plan)
        self.validate()
        request = c.load(self.root / 'request.json')
        request['images'].append({'uri': 'unbound-extra-image'})
        write(self.root, 'request.json', request)
        with self.assertRaisesRegex(ValueError, 'undeclared or missing reference'):
            self.validate()

    def test_nested_mixed_content_checks_every_image_field_and_keeps_text_entries(self):
        request = c.load(self.root / 'request.json')
        scene, design = request.pop('images')
        request['messages'] = [
            {'content': [{'text': 'Synthetic text content'}, {'image_url': {'url': scene}}]},
            {'content': [{'image_url': {'url': design}}, {'text': 'More synthetic text'}]}]
        fields = self.plan['external_request']['reference_fields']
        fields[0]['field'] = ['messages', 0, 'content', 1, 'image_url', 'url']
        fields[1]['field'] = ['messages', 1, 'content', 0, 'image_url', 'url']
        write(self.root, 'request.json', request)
        sync_external_prompt(self.root, self.plan)
        self.validate()
        request = c.load(self.root / 'request.json')
        request['messages'].append({'content': [{'text': 'Text stays valid'},
            {'image_url': {'url': 'unbound-extra-image'}}]})
        write(self.root, 'request.json', request)
        with self.assertRaisesRegex(ValueError, 'undeclared or missing reference'):
            self.validate()

    def test_authored_prompt_is_preserved_with_reference_scope(self):
        binding = self.validate()
        self.assertEqual(binding['external_request']['request']['prompt'], PROMPT_FINAL)
        self.assertEqual(binding['references'][0]['use_for'], ['composition', 'camera framing'])
        self.assertEqual(binding['references'][1]['do_not_transfer'], ['reference pose', 'reference background'])

    def test_internal_reference_identifiers_and_paths_do_not_change_authored_prompt(self):
        self.plan['references'][0]['subject_uses'] = [{'subject_id': 'subject-first', 'use': 'identity', 'priority': 0}]
        self.plan['references'][1]['subject_uses'] = [{'subject_id': 'subject-first', 'use': 'identity', 'priority': 1}]
        before = self.validate()
        renamed = copy.deepcopy(self.plan)
        for index, (reference, field) in enumerate(zip(renamed['references'], renamed['external_request']['reference_fields'])):
            reference['id'] = 'asset-' + str(index + 7)
            field['reference'] = reference['id']
            reference['subject_uses'][0]['subject_id'] = 'subject-renamed'
            target = 'relocated/source-' + str(index + 4) + '.png'
            write(self.root, target, (self.root / reference['file']).read_bytes())
            reference['file'] = target
        renamed['external_request']['file'] = 'relocated/request.json'
        request = c.load(self.root / 'request.json')
        request['prompt'] = request['prompt'].replace('reference:scene:', 'reference:asset-7:').replace(
            'reference:design:', 'reference:asset-8:')
        write(self.root, renamed['external_request']['file'], request)
        after = inputs.validate(renamed, self.root)
        self.assertEqual(after['external_request']['request'], before['external_request']['request'])
        self.assertEqual([row['sha256'] for row in after['references']], [row['sha256'] for row in before['references']])
        self.assertEqual(after['external_request']['request']['prompt'], PROMPT_FINAL)
        self.assertNotEqual(after['binding_sha256'], before['binding_sha256'])
        self.assertEqual([row['subject_uses'][0]['priority'] for row in after['references']], [0, 1])

    def test_reference_bindings_can_be_inspected_before_the_saved_request(self):
        import contextlib
        import reference_delivery
        fields = self.plan['external_request']['reference_fields']
        fields[0]['field'] = ['source_image']
        fields[1]['field'] = ['reference_image']
        (self.root / 'request.json').unlink()
        rows = inputs.reference_bindings(self.plan)
        self.assertEqual([row['request_field'] for row in rows], [['source_image'], ['reference_image']])
        self.assertEqual(rows[0]['must_not_control'], ['old wall color'])
        write(self.root, 'image-input.json', self.plan)
        output = io.StringIO()
        with patch('sys.argv', ['reference_delivery.py', '--image-input-plan', str(self.root / 'image-input.json')]), \
                contextlib.redirect_stdout(output):
            self.assertEqual(reference_delivery.main(), 0)
        self.assertEqual(json.loads(output.getvalue())['bindings'], rows)

    def test_external_array_reordering_changes_actual_locator_bytes_by_stable_use(self):
        request = c.load(self.root / 'request.json')
        request['images'].reverse()
        for field in self.plan['external_request']['reference_fields']:
            field['field'][-1] = 1 - field['field'][-1]
        write(self.root, 'request.json', request)
        bound = self.validate()
        self.assertEqual(bound['external_request']['request']['prompt'],
            'Edit the cafe interior. Change the wall color behind the vase. '
            'Use Image 1 for vase geometry; retain composition, camera framing from Image 2.')
        self.assertEqual([row['attachment_number'] for row in inputs.reference_bindings(self.plan)], [2, 1])
        self.assertEqual(bound['external_request']['reference_text']['channels']['prompt']['source_text'], PROMPT)
        self.assertEqual(bound['external_request']['request_sha256'], c.content_id(bound['external_request']['request']))
        self.assertNotEqual(bound['external_request']['request_sha256'], bound['external_request']['sha256'])
        inputs.validate_binding(bound)

    def test_selected_reference_contribution_changes_actual_external_request(self):
        from reference_contract import authority_for
        self.plan['references'] = self.plan['references'][:1]
        self.plan['references'][0]['role'] = 'pose-camera'
        self.plan['external_request']['reference_fields'] = self.plan['external_request']['reference_fields'][:1]
        request = c.load(self.root / 'request.json')
        request['images'] = request['images'][:1]
        source = 'Image {{reference:scene:attachment_number}} supplies {{reference:scene:controls}}. A close action scene.'
        request['prompt'] = source
        write(self.root, 'request.json', request)
        outputs = []
        for scope in ('target pose and body gesture', 'target camera framing and crop'):
            authority = authority_for('adopted-reference', 'pose-camera', selected_controls=[scope])
            self.plan['references'][0].update(use_for=authority['controls'], do_not_transfer=authority['must_not_control'])
            bound = self.validate()
            external = bound['external_request']
            self.assertEqual(external['request']['prompt'], 'Image 1 supplies ' + scope + '. A close action scene.')
            self.assertEqual(external['reference_text']['channels']['prompt']['source_text'], source)
            self.assertEqual(external['request_sha256'], c.content_id(external['request']))
            self.assertNotIn('must not', external['request']['prompt'])
            self.assertNotIn('silhouette', external['request']['prompt'])
            inputs.validate_binding(bound)
            outputs.append(external)
        self.assertEqual(outputs[0]['sha256'], outputs[1]['sha256'])
        self.assertNotEqual(outputs[0]['request_sha256'], outputs[1]['request_sha256'])

    def test_reference_binding_field_paths_require_valid_components(self):
        for path in ([], [''], [True], [-1], ['image', {}]):
            current = copy.deepcopy(self.plan)
            current['external_request']['reference_fields'][0]['field'] = path
            with self.subTest(path=path), self.assertRaises(ValueError):
                inputs.reference_bindings(current)

    def test_missing_catalog_record_cannot_masquerade_as_defined(self):
        self.plan['model']['catalog_status'] = 'defined'
        with self.assertRaisesRegex(ValueError, 'catalog record'):
            self.validate()

    def test_acquired_schema_checks_actual_media_dimensions_and_unknown_keywords(self):
        schema = {'type': 'object', 'required': ['model', 'prompt', 'images'],
                  'properties': {'model': {'const': TARGET['model_identifier']}, 'prompt': {'type': 'string'},
                                 'images': {'type': 'array', 'minItems': 2, 'maxItems': 2}},
                  'x-constraints': [{'operation': 'width', 'parameters': ['images'], 'scope': 'each', 'minimum': 16}],
                  'x-unmeasured-rendering': True}
        write(self.root, 'schema-evidence.json', {'schema': json.dumps(schema)})
        self.plan['external_request']['schema'] = {'path': 'schema-evidence.json',
            'sha256': c.sha256_file(self.root / 'schema-evidence.json'), 'pointer': ['schema']}
        result = self.validate()
        self.assertEqual(result['external_request']['schema_validation']['mode'], 'target-schema')
        self.assertIn('$.x-unmeasured-rendering', result['external_request']['schema_validation']['unmeasured'])
        write(self.root, 'design.png', png((0, 0, 0), (8, 24)))
        with self.assertRaisesRegex(ValueError, 'violates acquired schema'):
            self.validate()

    def test_dispatch_reference_binding_rejects_reorder_scope_loss_and_target_change(self):
        self.plan['external_request'] = None
        self.plan['model'].update(catalog_status='defined', catalog_model='example-editor')
        record = synthetic_external_record(self.plan)
        with patch('generation_references.resolve_model_record', return_value=(record['id'], record)):
            binding = self.validate()
        prepared = {'transport_mode': 'multi-image', 'selected_references': [
            {'source': {'sha256': row['sha256']}, 'role': row['role'],
             'authority': {'controls': row['use_for'], 'must_not_control': row['do_not_transfer']}}
            for row in binding['references']]}
        inputs.require_prepared(binding, prepared, model_id='example-editor', target=TARGET)
        for change in ('order', 'scope', 'missing'):
            current = copy.deepcopy(prepared)
            if change == 'order':
                current['selected_references'].reverse()
            elif change == 'scope':
                current['selected_references'][1]['authority']['must_not_control'] = []
            else:
                current['selected_references'].pop()
            with self.subTest(change=change), self.assertRaises(ValueError):
                inputs.require_prepared(binding, current, model_id='example-editor', target=TARGET)
        with self.assertRaisesRegex(ValueError, 'compiled target'):
            inputs.require_prepared(binding, prepared, model_id='another-editor', target=TARGET)

    def test_external_preview_does_not_relax_dispatcher_plan_requirements(self):
        from state_protocol import validate_against_schema
        from model_rendition import review_requirements
        from production_request import external_intent
        schema = c.load(edits.ROOT / 'schemas/authoring/production-execution-plan.schema.json')
        binding = self.validate()
        external = binding['external_request']
        consumer = {'instructions': PROMPT, 'image_input': binding}
        handoff = {'recipient': TARGET['service'], 'method': 'manual',
                   'consumer_sha256': c.content_id(consumer), 'targets': ['delivery']}
        operations = [{'operation': 'direction', 'targets': handoff['targets'],
                       'payload': {key: handoff[key] for key in ('recipient', 'method', 'consumer_sha256')}},
                      external_intent(consumer, handoff['recipient'])]
        value = {'run': None, 'execution': 'external', 'input_sha256': '0' * 64,
                 'request_sha256': binding['binding_sha256'], 'operations': operations,
                 'external_effects': [{'operation': 'send', 'count': 1, 'outputs': 1}],
                 'handoff': handoff,
                 'readiness': {'state': 'authorization_required', 'executable': False, 'diagnostics': []},
                 'request': external['request'], 'service': TARGET['service'],
                 'model': TARGET['model_identifier'], 'quantities': {'submissions': 1, 'outputs': 1},
                 'prepared_request_sha256': external['sha256'],
                 'model_identity': external.get('model_identity'), 'validation': external['schema_validation'],
                 'review_requirements': review_requirements()}
        self.assertEqual(validate_against_schema(value, schema), [])
        value['execution'] = 'dispatcher'
        value.pop('validation')
        value.pop('handoff')
        errors = validate_against_schema(value, schema)
        for field in ('recording', 'transport', 'handoff', 'validation', 'mutable_fields'):
            self.assertTrue(any('requires ' + repr(field) in error for error in errors), errors)

    def test_new_scene_references_need_no_scene_source_or_edit_contract(self):
        self.plan['references'][0].update(id='subject-a', role='identity')
        self.plan['references'][1].update(id='subject-b', role='identity')
        for field, ident in zip(self.plan['external_request']['reference_fields'], ('subject-a', 'subject-b')):
            field['reference'] = ident
        sync_external_prompt(self.root, self.plan, PROMPT.replace('reference:scene:', 'reference:subject-a:').replace(
            'reference:design:', 'reference:subject-b:'))
        binding = self.validate()
        self.assertNotIn('source', binding)
        self.assertNotIn('edit', binding)
        self.assertEqual([row['role'] for row in binding['references']], ['identity', 'identity'])
        with self.assertRaisesRegex(ValueError, 'scene role'):
            edits.validate(c.load(self.root / 'edit-plan.json'), binding)

    def test_endpoint_or_tool_model_identity_does_not_require_a_model_parameter(self):
        request = c.load(self.root / 'request.json')
        request.pop('model')
        write(self.root, 'request.json', request)
        self.plan['external_request']['model_field'] = None
        for kind in ('endpoint', 'tool'):
            self.plan['external_request']['model_identity'] = {
                'kind': kind, 'value': 'synthetic/' + kind + '/example-editor',
                'evidence': copy.deepcopy(self.plan['model']['evidence'])}
            binding = self.validate()
            self.assertNotIn('model', binding['external_request']['request'])
            self.assertEqual(binding['external_request']['model_identity']['kind'], kind)
        self.plan['external_request'].pop('model_identity')
        with self.assertRaisesRegex(ValueError, 'model_identity'):
            self.validate()

    def test_one_attachment_keeps_multiple_logical_roles_with_the_same_bytes(self):
        self.plan['references'][1]['file'] = 'scene.png'
        self.plan['external_request']['reference_fields'][1].update(field=['images', 0], value='synthetic-scene')
        request = c.load(self.root / 'request.json')
        request['images'] = ['synthetic-scene']
        write(self.root, 'request.json', request)
        sync_external_prompt(self.root, self.plan)
        binding = self.validate()
        self.assertEqual(len(binding['references']), 2)
        self.assertEqual(len(binding['external_request']['request']['images']), 1)
        self.plan['references'][1]['file'] = 'design.png'
        with self.assertRaisesRegex(ValueError, 'identical bytes'):
            self.validate()

    def test_four_logical_subject_references_name_their_three_actual_carriers(self):
        write(self.root, 'outfit.png', png((90, 60, 30)))
        refs = []
        fields = []
        uploads = []
        for ident, subject, use, name, number in (
            ('a-face', 'a', 'identity', 'scene.png', 0),
            ('a-outfit', 'a', 'outfit', 'scene.png', 0),
            ('b-face', 'b', 'identity', 'design.png', 1),
            ('b-outfit', 'b', 'outfit', 'outfit.png', 2),
        ):
            refs.append({'id': ident, 'role': use, 'file': name, 'use_for': [subject + ' ' + use + ' construction'],
                'do_not_transfer': ['source pose', 'source background'],
                'subject_uses': [{'subject_id': subject, 'use': use, 'priority': 0}]})
            fields.append({'reference': ident, 'field': ['images', number], 'value': 'synthetic-image-' + str(number),
                'evidence': {'path': 'upload-evidence.json', 'sha256': '0' * 64, 'locator': 'image ' + str(number)}})
            uploads.append({'source_sha256': c.sha256_file(self.root / name), 'value': fields[-1]['value']})
        write(self.root, 'upload-evidence.json', {'synthetic': True, 'uploads': uploads})
        for row in fields:
            row['evidence']['sha256'] = c.sha256_file(self.root / 'upload-evidence.json')
        self.plan['references'] = refs
        self.plan['external_request']['reference_fields'] = fields
        request = c.load(self.root / 'request.json')
        request['images'] = ['synthetic-image-' + str(index) for index in range(3)]
        write(self.root, 'request.json', request)
        body = ('Two characters converse across a desk. '
                'Image {{reference:a-face:attachment_number}} supplies {{reference:a-face:controls}}; '
                'Image {{reference:a-outfit:attachment_number}} supplies {{reference:a-outfit:controls}}. '
                'Image {{reference:b-face:attachment_number}} supplies {{reference:b-face:controls}}; '
                'Image {{reference:b-outfit:attachment_number}} supplies {{reference:b-outfit:controls}}. '
                'Give both characters the new conversational poses and desk setting.')
        prompt = sync_external_prompt(self.root, self.plan, body)
        binding = self.validate()
        self.assertEqual(len(binding['references']), 4)
        self.assertEqual(len(binding['external_request']['request']['images']), 3)
        self.assertEqual(prompt, body)
        self.assertEqual(binding['external_request']['request']['prompt'],
            'Two characters converse across a desk. Image 1 supplies a identity construction; '
            'Image 1 supplies a outfit construction. Image 2 supplies b identity construction; '
            'Image 3 supplies b outfit construction. Give both characters the new conversational poses and desk setting.')
        self.assertEqual([row['request_field'] for row in inputs.reference_bindings(self.plan)],
                         [['images', 0], ['images', 0], ['images', 1], ['images', 2]])

    def test_subject_assignments_cannot_drift_after_reference_preparation(self):
        self.plan['external_request'] = None
        self.plan['model'].update(catalog_status='defined', catalog_model='example-editor')
        self.plan['references'][0]['subject_uses'] = [{'subject_id': 'a', 'use': 'identity', 'priority': 0}]
        record = synthetic_external_record(self.plan)
        with patch('generation_references.resolve_model_record', return_value=(record['id'], record)):
            binding = self.validate()
        prepared = {'transport_mode': 'multi-image', 'selected_references': [
            {'source': {'sha256': row['sha256']}, 'role': row['role'],
             'authority': {'controls': row['use_for'], 'must_not_control': row['do_not_transfer']},
             'subject_uses': copy.deepcopy(row.get('subject_uses', []))} for row in binding['references']]}
        inputs.require_prepared(binding, prepared, model_id='example-editor', target=TARGET)
        for key, value in (('subject_id', 'b'), ('use', 'outfit'), ('priority', 1)):
            current = copy.deepcopy(prepared)
            current['selected_references'][0]['subject_uses'][0][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'subject uses'):
                inputs.require_prepared(binding, current, model_id='example-editor', target=TARGET)

    def test_saved_json_and_actual_recorded_host_call_are_separate_evidence(self):
        binding = self.validate()
        self.assertEqual(inputs.submission_evidence(binding, None, None), {'status': 'not-provided'})
        selector = {'path': 'request.json', 'sha256': c.sha256_file(self.root / 'request.json'),
                    'locator': 'whole', 'request_pointer': [], 'model_identity_pointer': None}
        read = lambda path: (self.root / path).read_bytes()
        with self.assertRaisesRegex(ValueError, 'not evidence of an actual host call'):
            inputs.submission_evidence(binding, selector, read)
        call = {'synthetic': True, 'call_id': 'synthetic-call-1', 'arguments': copy.deepcopy(binding['external_request']['request'])}
        write(self.root, 'host-call.json', call)
        selector.update(path='host-call.json', sha256=c.sha256_file(self.root / 'host-call.json'), request_pointer=['arguments'])
        self.assertEqual(inputs.submission_evidence(binding, selector, read)['status'], 'matched-recorded-call')
        call['arguments']['prompt'] += ' A different instruction.'
        write(self.root, 'host-call.json', call)
        selector['sha256'] = c.sha256_file(self.root / 'host-call.json')
        with self.assertRaisesRegex(ValueError, 'differs from the prepared request'):
            inputs.submission_evidence(binding, selector, read)

    def test_recorded_endpoint_identity_must_match_the_selected_target(self):
        request = c.load(self.root / 'request.json')
        request.pop('model')
        write(self.root, 'request.json', request)
        self.plan['external_request'].update(model_field=None, model_identity={
            'kind': 'tool', 'value': 'synthetic_tool', 'evidence': copy.deepcopy(self.plan['model']['evidence'])})
        binding = self.validate()
        call = {'synthetic': True, 'tool': 'synthetic_tool', 'arguments': copy.deepcopy(binding['external_request']['request'])}
        write(self.root, 'host-call.json', call)
        selector = {'path': 'host-call.json', 'sha256': c.sha256_file(self.root / 'host-call.json'),
                    'locator': 'whole', 'request_pointer': ['arguments'], 'model_identity_pointer': ['tool']}
        read = lambda path: (self.root / path).read_bytes()
        self.assertEqual(inputs.submission_evidence(binding, selector, read)['status'], 'matched-recorded-call')
        call['tool'] = 'different_tool'
        write(self.root, 'host-call.json', call)
        selector['sha256'] = c.sha256_file(self.root / 'host-call.json')
        with self.assertRaisesRegex(ValueError, 'endpoint or tool differs'):
            inputs.submission_evidence(binding, selector, read)


class ExternalPromptInputTests(unittest.TestCase):
    """Independent request files against one immutable synthetic pack."""

    @staticmethod
    def build(base):
        from catalog_retrieval.runtime import configure_pack_runtime
        import pack_manager as packs
        root = base / 'studio'
        runtime = base / 'runtime'
        pack = cases.create_pack(runtime / 'pack')
        manifest = c.load(pack / 'pack.json')
        manifest['content']['resource_bindings'].update({
            'prompt-vocabulary': 'resources/vocabulary.json',
            'prompt-dialects': 'resources/dialects.json'})
        write(pack, 'pack.json', manifest)
        write(pack, 'resources/vocabulary.json', {
            'format': 'character-prompt-builder-prompt-vocabulary',
            'name': 'Synthetic external vocabulary',
            'description': 'Fictional local terms for exact external input tests.',
            'categories': [{'id': 'depiction', 'name': 'Depiction',
                            'description': 'Materials and markings used by this fixture.',
                            'entries': [{'term': term} for term in
                                        ('ribbed glass', 'striped fabric', 'raised tentacles', 'lettering', 'watermark')]
                                       + [{'term': 'oil paint', 'prompt_role': 'rendering-treatment'}]}]})
        write(pack, 'resources/dialects.json', {
            'format': 'character-prompt-builder-prompt-dialects',
            'name': 'Synthetic external dialects',
            'description': 'A fictional external input grammar and vocabulary family.',
            'dialects': [{'id': 'fixture-external', 'name': 'External fixture',
                          'description': 'A fictional tag input for binding tests.',
                          'vocabularies': ['fixture-vocabulary'],
                          'tag_separator': 'comma and space',
                          'block_order': ['content', 'optional controls']}]})
        packs.write_lock(pack)
        settings = packs.default_settings(extra_roots=[pack], state_file=runtime / 'state.json',
            cache_dir=runtime / 'cache', managed_root=runtime / 'managed')
        packs.save_state(settings.state_file, {'pack_roots': [], 'enabled_packs': [cases.PACK_ID]})
        configure_pack_runtime(settings)
        plan = setup_text_only_plan(root)
        return {'root': root, 'settings': settings, 'pack': pack}, {'plan': plan}

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        case, metadata = cases.CaseTemplate.for_test(self, Path(self.temp.name), self.build, self._case_template)
        self.root = case['root']
        self.plan = metadata['plan']

    def request(self, value):
        write(self.root, 'request.json', value)
        self.plan['external_request']['sha256'] = c.sha256_file(self.root / 'request.json')

    def receipt(self, value):
        write(self.root, 'retrieval.json', value)
        self.plan['external_request']['vocabulary_record'] = {
            'path': 'retrieval.json', 'sha256': c.sha256_file(self.root / 'retrieval.json'),
            'locator': 'vocabulary for the exact synthetic external request'}

    def tag_plan(self, *, text='ribbed glass, striped fabric', negative='lettering',
                 model_id=None, syntax='literal'):
        from prompt_vocabulary_selection import search_selection
        model = self.plan['model']
        model['prompt_input'] = prompt_input('tag-based', vocabularies=('fixture-vocabulary',),
                                             forms=('tags', 'natural-language'))
        model['prompt_dialect'] = 'fixture-external'
        external = self.plan['external_request']
        external.update(negative_field=['negative_text'],
                        prompt_syntax={'default': syntax, 'control': None})
        request = c.load(self.root / 'request.json')
        request.update(prompt=text, negative_text=negative)
        self.request(request)
        schema = c.load(self.root / 'request-schema.json')
        schema['properties']['negative_text'] = {'type': 'string'}
        write(self.root, 'request-schema.json', schema)
        external['schema']['sha256'] = c.sha256_file(self.root / 'request-schema.json')
        record = {'id': model_id or model['target']['model_identifier'],
                  'prompt_input': model['prompt_input'], 'prompt_dialect': model['prompt_dialect']}
        selection = search_selection(prompt=text, negative=negative, model_record=record, syntax=syntax)
        receipt = {'artifact_type': 'prompt-retrieval-record', 'elements': [], 'vocabulary': selection}
        self.receipt(receipt)
        return record, receipt

    def test_tag_request_reruns_search_and_captures_receipt_without_a_plot(self):
        from prompt_vocabulary_selection import search_selection
        _record, receipt = self.tag_plan()
        self.assertEqual(receipt['vocabulary']['unresolved'], [])
        read_paths = []
        def read(path):
            read_paths.append(path)
            return (self.root / path).read_bytes()
        with patch('prompt_vocabulary_selection.search_selection', wraps=search_selection) as search:
            bound = inputs.validate(self.plan, self.root, read=read)
        self.assertEqual(search.call_count, 1)
        self.assertEqual(read_paths.count('retrieval.json'), 1)
        check = bound['external_request']['prompt_check']
        self.assertEqual(check['state'], 'vocabulary-checked')
        self.assertEqual(check['vocabulary'], receipt['vocabulary'])
        with patch('catalog_retrieval.runtime.load_pack_catalog', side_effect=AssertionError('mutable source')):
            inputs.validate_binding(bound)

    def test_selected_vocabulary_is_projected_once_and_still_checks_exact_text(self):
        import production_external_inputs as external_inputs
        import production_target
        from input_evidence import InputEvidence

        self.tag_plan()
        self.plan['external_request']['vocabulary_record']['locator'] = 'whole'
        task = {'execution': 'external', 'route': 'generation'}
        external = external_inputs.draft(self.plan, c.load(self.root / 'request.json'), root=self.root)
        selected = production_target.extract(task, {'task': copy.deepcopy(task)}, external)
        self.assertEqual(selected['vocabulary_record'], 'retrieval.json')
        self.assertNotIn('vocabulary_record', external['image_input']['external_request'])
        choices = {'target': selected, 'external': external}
        reader = InputEvidence(self.root)
        projected = production_target.project(choices, task, self.root, reader, 'built')
        self.assertEqual(projected['unresolved'], [])
        mapped = projected['choices']['external']
        self.assertEqual(mapped['image_input']['external_request']['vocabulary_record'],
                         {'path': 'retrieval.json', 'locator': 'whole'})
        _, report = external_inputs.build(mapped, task, reader, self.root, 'built',
                                          b'ribbed glass, striped fabric', derived_files=projected['files'])
        self.assertEqual(report['prompt_check']['state'], 'vocabulary-checked')
        changed = copy.deepcopy(mapped)
        changed['request']['negative_text'] = 'watermark'
        with self.assertRaisesRegex(ValueError, 'different text, model, syntax or dictionary'):
            external_inputs.build(changed, task, InputEvidence(self.root), self.root, 'built',
                                  b'ribbed glass, striped fabric', derived_files=projected['files'])

        conflict = copy.deepcopy(choices)
        conflict['external']['image_input']['external_request']['vocabulary_record'] = {
            'path': 'another.json', 'locator': 'whole'}
        refused = production_target.project(conflict, task, self.root, InputEvidence(self.root), 'built')
        self.assertEqual(refused['unresolved'][0]['cause'], 'conflicting-vocabulary-selection')

    def test_reference_scope_expands_before_tag_grammar_vocabulary_and_immutable_replay(self):
        from prompt_vocabulary_selection import search_selection, resolve_authored
        from reference_contract import authority_for
        record, receipt = self.tag_plan(text='ribbed glass, striped fabric')
        write(self.root, 'sample.png', png((30, 60, 90)))
        self.plan['references'] = [{'id': 'gesture', 'role': 'pose', 'file': 'sample.png',
            'use_for': authority_for('adopted-reference', 'pose-camera',
                selected_controls=['target pose and body gesture'],
                control_expressions={'target pose and body gesture': 'raised tentacles'})['controls'],
            'do_not_transfer': []}]
        external = self.plan['external_request']
        external['reference_fields'] = [{'reference': 'gesture', 'field': ['images', 0],
            'value': 'sample.png', 'local_file': True}]
        schema = c.load(self.root / 'request-schema.json')
        schema['properties']['images'] = {'type': 'array', 'items': {'type': 'string'}}
        write(self.root, 'request-schema.json', schema)
        external['schema']['sha256'] = c.sha256_file(self.root / 'request-schema.json')
        source = 'reference_{{reference:gesture:attachment_number}}, {{reference:gesture:controls}}, striped fabric'
        actual = 'reference_1, raised tentacles, striped fabric'
        request = c.load(self.root / 'request.json')
        request.update(prompt=source, images=['sample.png'])
        self.request(request)
        receipt['vocabulary'] = search_selection(prompt=actual, negative='lettering', model_record=record, syntax='literal')
        receipt['vocabulary'] = resolve_authored(receipt['vocabulary'], 'reference_1',
            'This native-style locator points to the one supplied synthetic image.')
        self.receipt(receipt)
        with patch('prompt_vocabulary_selection.search_selection', wraps=search_selection) as search:
            bound = inputs.validate(self.plan, self.root)
        self.assertEqual(search.call_args.kwargs['prompt'], actual)
        self.assertEqual(bound['external_request']['request']['prompt'], actual)
        self.assertEqual(bound['external_request']['reference_text']['channels']['prompt']['source_text'], source)
        self.assertEqual(bound['external_request']['request_sha256'], c.content_id(bound['external_request']['request']))
        for name in ('request.json', 'sample.png', 'retrieval.json', 'request-schema.json'):
            (self.root / name).unlink()
        with patch('catalog_retrieval.runtime.load_pack_catalog', side_effect=AssertionError('mutable source')):
            inputs.validate_binding(bound)
        changed = copy.deepcopy(bound)
        changed['references'][0]['use_for'] = ['camera framing']
        changed['binding_sha256'] = c.content_id({key: value for key, value in changed.items() if key != 'binding_sha256'})
        with self.assertRaisesRegex(ValueError, 'reference input'):
            inputs.validate_binding(changed)

    def test_authored_expression_remains_available_after_actual_search(self):
        from prompt_vocabulary_selection import resolve_authored
        _record, receipt = self.tag_plan(text='ribbed glass, three translucent cobalt prisms')
        self.assertTrue(receipt['vocabulary']['unresolved'])
        with self.assertRaisesRegex(ValueError, 'choose an existing term'):
            inputs.validate(self.plan, self.root)
        receipt['vocabulary'] = resolve_authored(receipt['vocabulary'], 'three translucent cobalt prisms',
            'The retrieved shape and color tags do not preserve this exact material, color and count together.')
        self.receipt(receipt)
        bound = inputs.validate(self.plan, self.root)
        selected = bound['external_request']['prompt_check']['vocabulary']['entries']
        self.assertTrue(any(row['choice']['kind'] == 'authored' for row in selected))

    def test_missing_search_and_changed_negative_cannot_prepare(self):
        _record, receipt = self.tag_plan()
        self.receipt({'artifact_type': 'prompt-retrieval-record', 'elements': []})
        with self.assertRaisesRegex(ValueError, 'searched vocabulary selection'):
            inputs.validate(self.plan, self.root)
        self.receipt(receipt)
        request = c.load(self.root / 'request.json')
        request['negative_text'] = 'watermark'
        self.request(request)
        with self.assertRaisesRegex(ValueError, 'different text, model, syntax or dictionary'):
            inputs.validate(self.plan, self.root)

    def test_editable_vocabulary_diagnostic_keeps_single_prompt_owner_and_exact_bytes(self):
        import production_external_inputs as external_inputs
        from input_evidence import InputEvidence
        from production_diagnostics import ProductionError

        self.tag_plan(text='ribbed glass\n', negative='lettering\n')
        request = c.load(self.root / 'request.json')
        choice = external_inputs.draft(self.plan, request, root=self.root)
        choice['request'].update(prompt='An earlier native positive value.', negative_text='text')
        write(self.root, 'prompt.txt', b'ribbed glass\n')
        write(self.root, 'choices.json', {'external': choice})
        sources = {'prompt_source': {'file': 'prompt.txt', 'pointer': None},
                   'request_source': {'file': 'choices.json', 'pointer': ['external', 'request']}}
        before = copy.deepcopy(choice)

        def build(delivery=b'ribbed glass\n', **locations):
            return external_inputs.build(choice, {}, InputEvidence(self.root), self.root,
                                         'built', delivery, **locations)

        with self.assertRaises(ProductionError) as raised:
            build(**sources)
        diagnostic = raised.exception.diagnostic.as_dict()
        self.assertEqual((diagnostic['code'], diagnostic['file'], diagnostic['pointer']),
                         ('INPUT_CONSISTENCY_ERROR', 'choices.json', '/external/request/negative_text'))
        self.assertEqual(diagnostic['context_differences'], [{
            'field': 'negative_sha256', 'kind': 'negative text',
            'recorded': c.digest(b'lettering'), 'current': c.digest(b'text'),
            'input': {'file': 'choices.json', 'pointer': '/external/request/negative_text'}}])
        self.assertEqual(diagnostic['input_sources']['prompt_sha256'], {'file': 'prompt.txt', 'pointer': None})
        self.assertIn('prompt_retrieval.py --search-vocabulary', diagnostic['required_action'])
        self.assertEqual(choice, before)

        choice['request']['negative_text'] = 'lettering\n'
        original = build()
        located = build(**sources)
        self.assertEqual(located, original)
        actual = c.decode(located[0]['external-request.json'])
        self.assertEqual((actual['prompt'], actual['negative_text']), ('ribbed glass', 'lettering'))
        self.assertEqual(choice['request']['prompt'], 'An earlier native positive value.')

        with self.assertRaises(ProductionError) as raised:
            build(b'ribbed glass\r\nwith internal\r\ndifference\n', **sources)
        diagnostic = raised.exception.diagnostic.as_dict()
        self.assertEqual((diagnostic['file'], diagnostic['pointer']), ('prompt.txt', None))
        self.assertEqual([row['field'] for row in diagnostic['context_differences']], ['prompt_sha256'])
        self.assertEqual(diagnostic['context_differences'][0]['current'],
                         c.digest(b'ribbed glass\r\nwith internal\r\ndifference'))

    def test_selected_request_file_is_the_diagnostic_owner_after_plan_opening(self):
        import production_external_inputs as external_inputs
        from input_evidence import InputEvidence
        from production_diagnostics import ProductionError

        self.tag_plan()
        request = c.load(self.root / 'request.json')
        request['negative_text'] += ', text'
        self.request(request)
        write(self.root, 'image-input.json', self.plan)
        with self.assertRaises(ProductionError) as raised:
            external_inputs.build({'image_input': 'image-input.json'}, {}, InputEvidence(self.root),
                self.root, 'built', request['prompt'].encode('utf-8'),
                request_source={'file': 'choices.json', 'pointer': ['external', 'request']})
        diagnostic = raised.exception.diagnostic.as_dict()
        self.assertEqual((diagnostic['file'], diagnostic['pointer']), ('request.json', '/negative_text'))

    def test_saved_vocabulary_diagnostic_names_captured_request_without_live_resources(self):
        from production_diagnostics import ProductionError

        self.tag_plan()
        bound = inputs.validate(self.plan, self.root)
        changed = copy.deepcopy(bound)
        selected = changed['external_request']['prompt_check']['vocabulary']
        selected['context']['negative_sha256'] = c.digest(b'lettering\n')
        changed['binding_sha256'] = c.content_id({key: value for key, value in changed.items()
                                                 if key != 'binding_sha256'})
        with patch('catalog_retrieval.runtime.load_pack_catalog', side_effect=AssertionError('mutable source')):
            inputs.validate_binding(bound)
            with self.assertRaises(ProductionError) as raised:
                inputs.validate_binding(changed)
        diagnostic = raised.exception.diagnostic.as_dict()
        self.assertEqual((diagnostic['file'], diagnostic['pointer']), ('request.json', '/negative_text'))
        self.assertEqual([row['field'] for row in diagnostic['context_differences']], ['negative_sha256'])
        self.assertNotIn('choices.json', str(diagnostic))

    def test_actual_negative_and_grammar_follow_the_declared_fields(self):
        from production_diagnostics import ProductionError
        from prompt_vocabulary_selection import search_selection
        record, receipt = self.tag_plan()
        request = c.load(self.root / 'request.json')
        request['negative_text'] = 7
        self.request(request)
        with self.assertRaisesRegex(ValueError, 'negative prompt must be text'):
            inputs.validate(self.plan, self.root)
        request.update(negative_text='lettering', controls={'text_mode': 'weighted'})
        self.request(request)
        external = self.plan['external_request']
        external['prompt_syntax'] = {'default': 'literal', 'control': {
            'field': ['controls', 'text_mode'],
            'values': [{'value': 'weighted', 'syntax': 'compel'}]}}
        schema = c.load(self.root / 'request-schema.json')
        schema['properties']['controls'] = {'type': 'object', 'properties': {
            'text_mode': {'type': 'string'}}}
        write(self.root, 'request-schema.json', schema)
        external['schema']['sha256'] = c.sha256_file(self.root / 'request-schema.json')
        with self.assertRaises(ProductionError) as raised:
            inputs.validate(self.plan, self.root)
        diagnostic = raised.exception.diagnostic.as_dict()
        self.assertEqual((diagnostic['file'], diagnostic['pointer']), ('request.json', '/controls/text_mode'))
        self.assertEqual(diagnostic['context_differences'], [{
            'field': 'syntax', 'kind': 'prompt grammar', 'recorded': 'literal', 'current': 'compel',
            'input': {'file': 'request.json', 'pointer': '/controls/text_mode'}}])
        receipt['vocabulary'] = search_selection(prompt=request['prompt'],
            negative=request['negative_text'], model_record=record, syntax='compel')
        self.receipt(receipt)
        bound = inputs.validate(self.plan, self.root)
        self.assertEqual(bound['external_request']['prompt_check']['syntax'], 'compel')
        request['controls']['text_mode'] = 'unknown'
        self.request(request)
        with self.assertRaisesRegex(ValueError, 'no declared grammar'):
            inputs.validate(self.plan, self.root)
        self.plan['external_request']['negative_field'] = ['prompt']
        with self.assertRaisesRegex(ValueError, 'fields overlap'):
            inputs.validate(self.plan, self.root)

    def test_custom_nested_fields_follow_the_acquired_schema(self):
        self.tag_plan()
        request = c.load(self.root / 'request.json')
        request['instructions'] = {'paint': request.pop('prompt')}
        request['controls'] = {'avoid': request.pop('negative_text')}
        self.request(request)
        external = self.plan['external_request']
        external.update(prompt_field=['instructions', 'paint'], negative_field=['controls', 'avoid'])
        schema = c.load(self.root / 'request-schema.json')
        schema['required'].remove('prompt')
        schema['properties'].pop('prompt')
        schema['properties'].pop('negative_text')
        schema['properties']['instructions'] = {'type': 'object', 'required': ['paint'],
                                                'properties': {'paint': {'type': 'string'}}}
        schema['properties']['controls'] = {'type': 'object', 'required': ['avoid'],
                                           'properties': {'avoid': {'type': 'string'}}}
        write(self.root, 'request-schema.json', schema)
        external['schema']['sha256'] = c.sha256_file(self.root / 'request-schema.json')
        bound = inputs.validate(self.plan, self.root)
        self.assertEqual(bound['external_request']['schema_validation']['mode'], 'target-schema')
        channels = bound['external_request']['prompt_check']['vocabulary']['entries']
        self.assertTrue(any(row['channel'] == 'negative' and row['term'] == 'lettering' for row in channels))

    def test_unresolved_guidance_keeps_the_actual_request_and_unknown_evidence(self):
        contract = {'mode': 'unresolved', 'forms': [], 'vocabularies': [], 'basis': []}
        self.plan['model']['prompt_input'] = contract
        with patch('prompt_vocabulary_selection.search_selection', side_effect=AssertionError('no tag evidence')):
            bound = inputs.validate(self.plan, self.root)
        self.assertEqual(bound['model']['prompt_input'], contract)
        self.assertEqual(bound['external_request']['request'], c.load(self.root / 'request.json'))
        self.assertEqual(bound['external_request']['schema_validation']['mode'], 'target-schema')
        self.assertEqual(bound['external_request']['prompt_check']['state'], 'syntax-checked')
        self.assertIsNone(bound['external_request']['prompt_check']['vocabulary'])
        with patch('catalog_retrieval.runtime.load_pack_catalog', side_effect=AssertionError('mutable source')):
            inputs.validate_binding(bound)

    def test_unresolved_guidance_still_checks_native_parameters_and_text_grammar(self):
        self.plan['model']['prompt_input'] = {'mode': 'unresolved', 'forms': [], 'vocabularies': [], 'basis': []}
        external = self.plan['external_request']
        external.update(prompt_syntax={'default': 'compel', 'control': None},
                        negative_field=['negative_text'])
        schema = c.load(self.root / 'request-schema.json')
        schema['properties'].update(negative_text={'type': 'string'}, steps={'type': 'integer', 'maximum': 20})
        write(self.root, 'request-schema.json', schema)
        external['schema']['sha256'] = c.sha256_file(self.root / 'request-schema.json')
        request = c.load(self.root / 'request.json')
        request.update(prompt='(ribbed glass)1.2', negative_text='lettering', steps=21)
        self.request(request)
        with self.assertRaisesRegex(ValueError, 'violates acquired schema'):
            inputs.validate(self.plan, self.root)
        request['steps'] = 20
        self.request(request)
        inputs.validate(self.plan, self.root)
        for channel in ('prompt', 'negative_text'):
            changed = {**request, channel: '(ribbed glass:1.2)'}
            self.request(changed)
            with self.subTest(channel=channel), self.assertRaisesRegex(ValueError, 'violates its declared target'):
                inputs.validate(self.plan, self.root)

    def test_absent_text_surface_cannot_accept_instruction_requests(self):
        self.plan['model']['prompt_input'] = prompt_input('none')
        with self.assertRaisesRegex(ValueError, 'without a prompt surface cannot bind text fields'):
            inputs.validate(self.plan, self.root)

    def test_descriptive_input_inspects_declared_grammar_without_a_dictionary(self):
        external = self.plan['external_request']
        external.update(prompt_syntax={'default': 'compel', 'control': None},
                        negative_field=['negative_text'])
        request = c.load(self.root / 'request.json')
        request.update(prompt='(ribbed glass)1.2', negative_text='lettering')
        self.request(request)
        schema = c.load(self.root / 'request-schema.json')
        schema['properties']['negative_text'] = {'type': 'string'}
        write(self.root, 'request-schema.json', schema)
        external['schema']['sha256'] = c.sha256_file(self.root / 'request-schema.json')
        with patch('prompt_vocabulary_selection.search_selection', side_effect=AssertionError('not a tag input')):
            bound = inputs.validate(self.plan, self.root)
            self.assertEqual(bound['external_request']['prompt_check']['state'], 'syntax-checked')
            self.assertIsNone(bound['external_request']['prompt_check']['vocabulary'])
            inputs.validate_binding(bound)
            for field in ('prompt', 'negative_text'):
                malformed = copy.deepcopy(request)
                malformed[field] = '(ribbed glass:1.2)'
                self.request(malformed)
                with self.subTest(channel=field), self.assertRaisesRegex(ValueError, 'violates its declared target'):
                    inputs.validate(self.plan, self.root)
                altered = copy.deepcopy(bound)
                altered['external_request']['request'] = malformed
                altered['external_request']['sha256'] = c.content_id(malformed)
                reauthor_bound_text(altered)
                altered['binding_sha256'] = c.content_id({key: value for key, value in altered.items()
                                                         if key != 'binding_sha256'})
                with self.subTest(saved_channel=field), self.assertRaisesRegex(ValueError, 'violates its declared target'):
                    inputs.validate_binding(altered)
            bound['external_request'].pop('prompt_check')
            bound['binding_sha256'] = c.content_id({key: value for key, value in bound.items()
                                                   if key != 'binding_sha256'})
            with self.assertRaisesRegex(ValueError, 'requires its prompt check'):
                inputs.validate_binding(bound)

    def test_defined_catalog_input_and_exact_offering_are_authoritative(self):
        self.tag_plan(model_id='synthetic-tag-external')
        self.plan['model'].update(catalog_status='defined', catalog_model='synthetic-tag-external')
        record = synthetic_external_record(self.plan, 'synthetic-tag-external')
        with patch('generation_references.resolve_model_record', return_value=(record['id'], record)):
            bound = inputs.validate(self.plan, self.root)
            self.assertEqual(bound['external_request']['prompt_check']['model'], record['id'])
            changed = copy.deepcopy(self.plan)
            changed['model']['prompt_input'] = prompt_input('descriptive')
            changed['model'].pop('prompt_dialect')
            changed['external_request'].pop('vocabulary_record')
            with self.assertRaisesRegex(ValueError, 'contract differs'):
                inputs.validate(changed, self.root)
            changed = copy.deepcopy(self.plan)
            changed['model']['target']['model_identifier'] = 'synthetic:another-version'
            with self.assertRaisesRegex(ValueError, 'selected catalog offering'):
                inputs.validate(changed, self.root)
            changed = copy.deepcopy(self.plan)
            changed['external_request']['negative_field'] = None
            with self.assertRaisesRegex(ValueError, 'unbound negative'):
                inputs.validate(changed, self.root)

    def test_known_exact_target_cannot_be_relabelled_as_missing_descriptive(self):
        from catalog_retrieval.runtime import load_pack_catalog
        from types import SimpleNamespace
        original = load_pack_catalog()
        self.tag_plan(model_id='synthetic-tag-external')
        record = synthetic_external_record(self.plan, 'synthetic-tag-external')
        catalog = SimpleNamespace(entries=[SimpleNamespace(kind='model', record=record)],
                                  resources=original.resources)
        with patch('catalog_retrieval.runtime.load_pack_catalog', return_value=catalog):
            bound = inputs.validate(self.plan, self.root)
            self.assertEqual(bound['model']['catalog_status'], 'defined')
            self.assertEqual(bound['model']['catalog_model'], record['id'])
            changed = copy.deepcopy(self.plan)
            changed['model']['prompt_input'] = prompt_input('descriptive')
            changed['model'].pop('prompt_dialect')
            changed['external_request'].pop('vocabulary_record')
            with self.assertRaisesRegex(ValueError, 'contract differs'):
                inputs.validate(changed, self.root)

    def test_exact_catalog_tag_guidance_is_derived_before_public_plan_validation(self):
        from catalog_retrieval.runtime import load_pack_catalog
        from types import SimpleNamespace
        original = load_pack_catalog()
        self.tag_plan(model_id='synthetic-tag-external')
        record = synthetic_external_record(self.plan, 'synthetic-tag-external')
        catalog = SimpleNamespace(entries=[SimpleNamespace(kind='model', record=record)],
                                  resources=original.resources)
        self.plan['model'].pop('prompt_input')
        self.plan['model'].pop('prompt_dialect')
        with patch('catalog_retrieval.runtime.load_pack_catalog', return_value=catalog), \
                patch('generation_references.resolve_model_record', return_value=(record['id'], record)):
            selected, _offering = inputs._model_contract(self.plan['model'])
            self.assertEqual(selected, record)
            self.assertEqual(self.plan['model']['prompt_input'], record['prompt_input'])
            self.assertEqual(self.plan['model']['prompt_dialect'], record['prompt_dialect'])
            self.assertEqual(self.plan['model']['catalog_model'], record['id'])
            bound = inputs.validate(self.plan, self.root)
            self.assertEqual(bound['external_request']['prompt_check']['state'], 'vocabulary-checked')
            self.plan['external_request'].pop('vocabulary_record')
            with self.assertRaisesRegex(ValueError, 'vocabulary_record'):
                inputs.validate(self.plan, self.root)

    def test_catalog_grammar_uses_the_applied_render_mode(self):
        from render_contract_fixtures import profile
        from render_contract_lib import operation_intent
        self.tag_plan(model_id='synthetic-tag-external', syntax='compel')
        self.plan['model'].update(catalog_status='defined', catalog_model='synthetic-tag-external')
        record = synthetic_external_record(self.plan, 'synthetic-tag-external')
        interface = profile()
        interface['modes']['text-to-image']['prompt_syntax'] = {'default': 'compel', 'control': None}
        record['offerings'][0]['execution_profile'] = interface
        prompt = c.load(self.root / 'request.json')['prompt']
        write(self.root, 'prompt.txt', prompt.encode())
        task = {'execution': 'external', 'artifact': 'image', 'delivery': {'path': 'prompt.txt'},
                'sources': [{'path': 'render-intent.json', 'role': 'render-intent', 'disposition': 'applied'}]}
        read = lambda base, path: (base / path).read_bytes()
        with patch('generation_references.resolve_model_record', return_value=(record['id'], record)):
            write(self.root, 'render-intent.json', operation_intent('text-to-image'))
            bound = inputs.validate(self.plan, self.root, task=task)
            inputs.external_documents(self.root, task, read, inputs=bound)
            write(self.root, 'render-intent.json', operation_intent('reference-guided'))
            bound = inputs.validate(self.plan, self.root, task=task)
            with self.assertRaisesRegex(ValueError, 'grammar differs.*render mode'):
                inputs.external_documents(self.root, task, read, inputs=bound)

    def test_external_tag_rendering_resolves_the_applied_source_once(self):
        from production_external_inputs import draft

        prompt = 'ribbed glass, oil paint'
        self.tag_plan(text=prompt, negative='oil paint')
        instruction = 'Paint this in oils.'
        write(self.root, 'brief.txt', instruction.encode())
        write(self.root, 'work-basis.json', {'request': instruction})
        task = {'execution': 'external', 'artifact': 'image', 'work_basis': 'work-basis.json',
                'delivery': {'path': 'prompt.txt'}, 'sources': [
                    {'id': 'request:' + c.digest(instruction.encode()), 'path': 'brief.txt',
                     'role': 'brief', 'disposition': 'applied'}]}
        write(self.root, 'prompt.txt', prompt.encode())
        rendering = {'artifact_type': 'render-intent', 'execution_mode': 'text-to-image',
            'preset': None, 'axes': {'medium': 'oil painting'}, 'presentation': 'single painting',
            'selection': {'chosen_by': 'agent', 'reason': 'Synthetic provenance conflict.',
                          'basis': {'kind': 'user-request', 'quote': instruction}},
            'prompt_expression': 'oil paint', 'regional_overrides': []}
        write(self.root, 'render-intent.json', rendering)
        with self.assertRaisesRegex(ValueError, 'oil paint.*basis'):
            inputs.validate(self.plan, self.root, task=task)
        task['sources'].append({'path': 'render-intent.json', 'role': 'render-intent', 'disposition': 'applied'})
        paths = []
        def read(path):
            paths.append(path)
            return (self.root / path).read_bytes()
        with self.assertRaisesRegex(ValueError, 'user-request rendering basis.*selected by the user'):
            inputs.validate(self.plan, self.root, read=read, task=task)
        rendering['selection'].update(chosen_by='user', reason='The brief specifies oil paint.')
        write(self.root, 'render-intent.json', rendering)
        paths.clear()
        bound = inputs.validate(self.plan, self.root, read=read, task=task)
        self.assertEqual(paths.count('render-intent.json'), 1)
        self.assertEqual(bound['external_request']['render_intent'], rendering)
        reopened = draft(bound, bound['external_request']['request'])
        self.assertNotIn('render_intent', reopened['image_input']['external_request'])

    def test_bound_check_is_required_and_matches_the_immutable_request(self):
        self.tag_plan()
        bound = inputs.validate(self.plan, self.root)
        for change in ('missing', 'negative'):
            altered = copy.deepcopy(bound)
            if change == 'missing':
                altered['external_request'].pop('prompt_check')
            else:
                altered['external_request']['request']['negative_text'] = 'watermark'
                reauthor_bound_text(altered)
            altered['binding_sha256'] = c.content_id({key: value for key, value in altered.items()
                                                     if key != 'binding_sha256'})
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'vocabulary check'):
                inputs.validate_binding(altered)

    def test_bound_prompt_problem_is_rejected_after_integrity_is_recomputed(self):
        self.tag_plan()
        bound = inputs.validate(self.plan, self.root)
        bound['external_request']['prompt_check']['findings'].append({
            'severity': 'problem', 'check': 'synthetic-review-probe',
            'message': 'A grammar failure was recorded but must not be accepted.', 'terms': []})
        bound['binding_sha256'] = c.content_id({key: value for key, value in bound.items()
                                               if key != 'binding_sha256'})
        with self.assertRaisesRegex(ValueError, 'grammar failure was recorded'):
            inputs.validate_binding(bound)

    def test_bound_prompt_inspection_requires_findings_and_matches_its_parsed_text(self):
        self.tag_plan()
        bound = inputs.validate(self.plan, self.root)
        for change in ('missing-findings', 'missing-constraints', 'changed-channels'):
            altered = copy.deepcopy(bound)
            report = altered['external_request']['prompt_check']
            if change == 'missing-findings':
                report.pop('findings')
            elif change == 'missing-constraints':
                report.pop('model_constraints')
            else:
                report['channels']['positive'] = None
            altered['binding_sha256'] = c.content_id({key: value for key, value in altered.items()
                                                     if key != 'binding_sha256'})
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'external prompt check'):
                inputs.validate_binding(altered)

    def test_bound_prompt_reparses_both_channels_with_clean_recorded_findings(self):
        self.tag_plan(syntax='sdEmbeds')
        bound = inputs.validate(self.plan, self.root)
        for channel, field in (('prompt', 'prompt'), ('negative', 'negative_text')):
            altered = copy.deepcopy(bound)
            external = altered['external_request']
            malformed = '(ribbed glass'
            external['request'][field] = malformed
            external['prompt_check']['vocabulary']['context'][channel + '_sha256'] = c.digest(malformed.encode())
            external['sha256'] = c.content_id(external['request'])
            reauthor_bound_text(altered)
            self.assertEqual(external['prompt_check']['findings'], [])
            altered['binding_sha256'] = c.content_id({key: value for key, value in altered.items()
                                                     if key != 'binding_sha256'})
            with self.subTest(channel=channel), self.assertRaisesRegex(ValueError, 'unclosed group'):
                inputs.validate_binding(altered)

    def test_bound_prompt_rechecks_pinned_model_limits_without_a_live_catalog(self):
        self.tag_plan(model_id='synthetic-tag-external')
        self.plan['model'].update(catalog_status='defined', catalog_model='synthetic-tag-external')
        record = synthetic_external_record(self.plan, 'synthetic-tag-external')
        record.update(max_positive_prompt_chars=100, max_negative_prompt_chars=80)
        with patch('generation_references.resolve_model_record', return_value=(record['id'], record)):
            bound = inputs.validate(self.plan, self.root)
        self.assertEqual(bound['external_request']['prompt_check']['model_constraints'], {
            'max_positive_prompt_chars': 100, 'max_negative_prompt_chars': 80,
            'supports_negative_prompt': True})
        with patch('catalog_retrieval.runtime.load_pack_catalog', side_effect=AssertionError('mutable source')):
            inputs.validate_binding(bound)
            bound['external_request']['prompt_check']['model_constraints']['max_positive_prompt_chars'] = 3
            bound['binding_sha256'] = c.content_id({key: value for key, value in bound.items()
                                                   if key != 'binding_sha256'})
            with self.assertRaisesRegex(ValueError, 'limit is 3'):
                inputs.validate_binding(bound)

    def test_bound_valid_conditioning_notes_remain_usable_without_a_live_catalog(self):
        self.tag_plan(text='("ribbed glass", "striped fabric").and()', syntax='compel')
        bound = inputs.validate(self.plan, self.root)
        self.assertTrue(any(row['severity'] == 'note'
                            for row in bound['external_request']['prompt_check']['findings']))
        with patch('catalog_retrieval.runtime.load_pack_catalog', side_effect=AssertionError('mutable source')):
            inputs.validate_binding(bound)


class SemanticEditSuppliedDispatchTests(unittest.TestCase):
    """Public scoped preparation, real carrier bytes and frozen dispatcher evidence."""

    @staticmethod
    def build(base):
        return cases.create(base / 'studio', base / 'runtime'), {}

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        import generation_references as refs
        self.refs = refs
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.case, _ = cases.CaseTemplate.for_test(self, self.base, self.build, self._case_template)
        self.root = self.case['root']
        self.model = cases.MODEL_ID
        self.plan = setup_plan(self.root)
        self.plan['external_request'] = None
        write(self.root, 'prompt.txt', PROMPT.encode('utf-8'))
        self.plan['model'].update(catalog_status='defined', catalog_model=self.model,
            target={'service': 'synthetic', 'model_identifier': 'synthetic:robot', 'operation': 'generate'})
        write(self.root, 'model-evidence.json', {'synthetic': True, 'model': self.plan['model']['target']})
        self.plan['model']['evidence']['sha256'] = c.sha256_file(self.root / 'model-evidence.json')
        write(self.root, 'image-input.json', self.plan)

    def prepare(self, **kwargs):
        return self.refs.prepare_image_input_references(self.plan, studio=self.root,
            output_dir=self.base / 'carriers', **kwargs)

    def ordinary_selections(self):
        return [{'role': row['role'], 'source': {'kind': 'supplied-file',
            'reference_id': row['id'], 'resolved_path': str(self.root / row['file'])}}
            for row in self.plan['references']]

    def assert_review_sources_and_carriers(self, draft, references, directory, evidence):
        selected = references['selected_references']
        original = [item for item in evidence if item['id'].startswith('input-reference:')]
        delivered = [item for item in evidence if item['id'].startswith('delivered-reference:')]
        self.assertEqual(len(original), len(selected))
        self.assertEqual(len(delivered), len(selected))
        self.assertEqual(draft['observations'], [])
        self.assertEqual(draft['evidence'], [])
        self.assertTrue(all(row['verdict'] == 'not-assessed' for row in draft['checks']))
        for index, (source_item, delivered_item, reference) in enumerate(zip(original, delivered, selected, strict=True)):
            self.assertEqual(source_item['kind'], 'image')
            self.assertEqual(c.sha256_file(self.root / source_item['path']), reference['source']['sha256'])
            assignment = json.loads(delivered_item['relation'].split(': ', 1)[1])
            scope = assignment['delivery']
            self.assertEqual(assignment['source']['sha256'], reference['source']['sha256'])
            self.assertEqual(assignment['derivation'], reference['transport']['derivation'])
            self.assertEqual(scope['role'], reference['role'])
            self.assertEqual(scope['controls'], reference['authority']['controls'])
            self.assertEqual(scope['must_not_control'], reference['authority']['must_not_control'])
            self.assertEqual(scope.get('subject_uses', []), reference.get('subject_uses', []))
            board = references['single_board']
            carrier = board if board is not None else reference['transport']
            self.assertEqual(scope['attachment_number'], 1 if board is not None else index + 1)
            self.assertEqual(scope['region_pixels'], board['panels'][index]['box'] if board is not None else None)
            saved = self.root / delivered_item['path']
            saved.resolve().relative_to(directory.resolve())
            self.assertEqual(delivered_item['kind'], 'image')
            self.assertEqual(c.sha256_file(saved), carrier['sha256'])
            self.assertNotEqual(carrier['sha256'], reference['source']['sha256'])
        expected_files = 1 if references['single_board'] is not None else len(selected)
        self.assertEqual(len({item['path'] for item in delivered}), expected_files)
        return delivered

    def external_carrier_fixture(self, mode):
        import production_fixtures as fixture
        external = setup_plan(self.root)
        if mode == 'multi-image':
            for row, color in zip(external['references'], ('#145064', '#781e50'), strict=True):
                row['file'] = row['id'] + '.svg'
                svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="24" viewBox="0 0 32 24">'
                       '<rect width="32" height="24" fill="' + color + '"/></svg>')
                write(self.root, row['file'], svg.encode('utf-8'))
        selections = [{'role': row['role'], 'source': {'kind': 'supplied-file',
            'reference_id': row['id'], 'resolved_path': str(self.root / row['file'])}}
            for row in external['references']]
        references = self.refs.prepare_references(selections, model=self.model,
            output_dir=self.base / 'external-carriers', max_side=12 if mode == 'multi-image' else 96,
            transport_mode=mode)
        external['prepared_references'] = 'external-references.json'
        write(self.root, external['prepared_references'], references)
        values = ['synthetic-board'] if mode == 'single-board' else ['synthetic-scene', 'synthetic-design']
        request = c.load(self.root / 'request.json')
        request['images'] = values
        write(self.root, 'request.json', request)
        carriers = [references['single_board']] if mode == 'single-board' else [row['transport'] for row in references['selected_references']]
        write(self.root, 'upload-evidence.json', {'synthetic': True, 'carriers': [
            {'image_id': value, 'sha256': row['sha256']} for value, row in zip(values, carriers, strict=True)]})
        for index, (row, reference, field) in enumerate(zip(external['references'], references['selected_references'],
                                                          external['external_request']['reference_fields'], strict=True)):
            row.update(use_for=reference['authority']['controls'],
                       do_not_transfer=reference['authority']['must_not_control'])
            attachment = 0 if mode == 'single-board' else index
            field.update(field=['images', attachment], value=values[attachment])
            field['evidence']['sha256'] = c.sha256_file(self.root / 'upload-evidence.json')
        body = BOARD_REFERENCE_DIRECTION if mode == 'single-board' else REFERENCE_DIRECTION
        sync_external_prompt(self.root, external, body + ' Show a blue vase on a table.')
        write(self.root, 'external-input.json', external)
        task = copy.deepcopy(self.case['task'])
        task.pop('generation')
        task.pop('recording')
        task.update(execution='external', image_input='external-input.json')
        from reading_fixtures import task_reading
        task_reading(self.root, task)
        task['sources'] = [source for source in task['sources'] if 'definition_owner' not in source]
        fixture.bind_work_basis(self.root, task, focus='supporting-setting')
        write(self.root, 'external-task.json', task)
        return external, references, carriers

    def check_external_carrier_review(self, mode):
        import production_operations as workflow
        import production_fixtures as fixture
        from production_diagnostics import ProductionError
        external, references, carriers = self.external_carrier_fixture(mode)
        mappings = inputs.reference_bindings(external, base=self.root)
        for index, mapping in enumerate(mappings):
            self.assertEqual(mapping['attachment_number'], 1 if mode == 'single-board' else index + 1)
            self.assertEqual(mapping['request_field'], ['images', 0 if mode == 'single-board' else index])
            expected_region = references['single_board']['panels'][index]['box'] if mode == 'single-board' else None
            self.assertEqual(mapping['region_pixels'], expected_region)
            self.assertEqual(mapping['controls'], external['references'][index]['use_for'])
        run = workflow.prepare(self.root, 'external-task.json')['run']
        fixture.handoff(self.root, run, 'synthetic-host', 'manual')
        token = fixture.grant(self.root, run, workflow.external_intent(self.root, run, 1))
        workflow.claim_external(self.root, run, 1, token)
        write(self.root, 'external-result.png', png((80, 120, 40)))
        candidate = workflow.capture(self.root, run, 'external-result.png', 'Synthetic local result for reference comparison.')
        directory, _, _, _ = workflow.load_run(self.root, run)
        draft = workflow.draft_review(self.root, run, candidate['sha256'])
        basis = workflow.review_basis(self.root, run, candidate['sha256'])
        delivered = self.assert_review_sources_and_carriers(draft, references, directory, basis['evidence'])
        for index, item in enumerate(delivered):
            scope = json.loads(item['relation'].split(': ', 1)[1])['delivery']
            self.assertEqual(scope['request_field'], ['images', 0 if mode == 'single-board' else index])
        authored = copy.deepcopy(draft)
        authored['reviewer'] = 'Synthetic source and delivery reviewer'
        authored['observations'] = [{'evidence': item['id'], 'locator': {'kind': 'whole'},
            'observation': 'The saved synthetic reference is a readable image.',
            'interpretation': 'Its bytes remain available within the assigned reference scope.',
            'limitations': ['Candidate quality is unassessed.']} for item in basis['evidence']]
        authored['conclusion'] = 'Source and prepared carrier observations are recorded separately.'
        write(self.root, 'external-review.json', authored)
        recorded = workflow.review(self.root, run, 'external-review.json')
        self.assertEqual(recorded['data']['review']['evidence'], basis['evidence'])
        self.assertEqual([row['sha256'] for row in recorded['data']['evidence']],
                         [c.sha256_file(self.root / item['path']) for item in basis['evidence']])
        # The historical review owns its pixels after the prepared live paths change.
        for carrier in carriers:
            path = Path(carrier['resolved_path'])
            path.rename(path.with_name('saved-original-' + path.name))
        self.assertEqual(workflow.draft_review(self.root, run, candidate['sha256']), draft)
        for carrier in carriers:
            Path(carrier['resolved_path']).write_bytes(png((1, 2, 3)))
        for reference in external['references']:
            (self.root / reference['file']).unlink()
        self.assertEqual(workflow.draft_review(self.root, run, candidate['sha256']), draft)
        frozen = self.root / delivered[0]['path']
        original_bytes = frozen.read_bytes()
        for damage in ('changed', 'missing'):
            with self.subTest(saved_carrier=damage):
                if damage == 'changed':
                    frozen.write_bytes(png((10, 20, 30)))
                else:
                    frozen.unlink()
                try:
                    with self.assertRaises(ProductionError) as caught:
                        workflow.draft_review(self.root, run, candidate['sha256'])
                    expected = {'ARTIFACT_CORRUPT', 'EVIDENCE_SNAPSHOT_CORRUPT'} if damage == 'changed' else {
                        'ARTIFACT_MISSING', 'EVIDENCE_SNAPSHOT_MISSING'}
                    self.assertIn(caught.exception.diagnostic.code, expected)
                finally:
                    frozen.write_bytes(original_bytes)

    def test_reference_context_keeps_prepared_sources_and_rejects_assignment_drift(self):
        external, references, _ = self.external_carrier_fixture('multi-image')
        binding = inputs.validate(external, self.root)
        context = inputs.request_context(binding)
        for actual, selected, authored in zip(context['references'], references['selected_references'],
                                               binding['references'], strict=True):
            self.assertEqual(actual['source'], selected['source'])
            self.assertEqual(actual['sha256'], selected['source']['sha256'])
            self.assertEqual(actual['role'], selected['role'])
            self.assertEqual(actual['use_for'], selected['authority']['controls'])
            self.assertEqual(actual['do_not_transfer'], selected['authority']['must_not_control'])
            self.assertEqual(actual['subject_uses'], authored.get('subject_uses', []))
        for change in ('count', 'order', 'source-hash', 'role', 'scope', 'subject-use'):
            with self.subTest(change=change):
                changed = copy.deepcopy(binding)
                selected = changed['prepared_reference_set']['selected_references']
                if change == 'count':
                    selected.pop()
                elif change == 'order':
                    selected.reverse()
                elif change == 'source-hash':
                    selected[0]['source']['sha256'] = '0' * 64
                elif change == 'role':
                    selected[0]['role'] = 'style'
                elif change == 'scope':
                    selected[0]['authority']['controls'].append('changed influence')
                else:
                    selected[0]['subject_uses'] = [{'subject_id': 'fixture-subject',
                        'use': 'identity', 'priority': 1}]
                changed['binding_sha256'] = c.content_id(
                    {key: value for key, value in changed.items() if key != 'binding_sha256'})
                with self.assertRaises(ValueError):
                    inputs.request_context(changed)

    def test_external_board_review_keeps_sources_panels_and_frozen_carrier(self):
        self.check_external_carrier_review('single-board')

    def test_external_rasterized_review_keeps_sources_and_frozen_carriers(self):
        self.check_external_carrier_review('multi-image')

    def test_external_prepared_binding_rejects_different_carriers_in_one_field(self):
        external, _, carriers = self.external_carrier_fixture('multi-image')
        self.assertNotEqual(carriers[0]['sha256'], carriers[1]['sha256'])
        fields = external['external_request']['reference_fields']
        fields[1].update(field=list(fields[0]['field']), value=fields[0]['value'])
        request = c.load(self.root / 'request.json')
        request['images'] = request['images'][:1]
        write(self.root, 'request.json', request)
        with self.assertRaisesRegex(ValueError, 'overlap'):
            inputs.validate(external, self.root)

    def test_external_schema_uses_single_board_dimensions_and_bytes(self):
        from PIL import Image
        external, _, carriers = self.external_carrier_fixture('single-board')
        carrier_bytes = Path(carriers[0]['resolved_path']).read_bytes()
        with Image.open(io.BytesIO(carrier_bytes)) as board:
            self.assertEqual(board.size, (96, 96))
        source_sizes = [(self.root / row['file']).stat().st_size for row in external['references']]
        self.assertGreater(len(carrier_bytes), max(source_sizes))
        for operation, bounds, accepted in (
            ('width', {'maximum': 32}, False),
            ('width', {'minimum': 64, 'maximum': 96}, True),
            ('height', {'minimum': 64, 'maximum': 96}, True),
            ('fileSize', {'maximum': max(source_sizes)}, False),
            ('fileSize', {'minimum': len(carrier_bytes), 'maximum': len(carrier_bytes)}, True),
        ):
            with self.subTest(operation=operation, bounds=bounds, accepted=accepted):
                schema = {'type': 'object', 'x-constraints': [
                    {'operation': operation, 'parameters': ['images'], 'scope': 'each', **bounds}]}
                write(self.root, 'media-schema.json', schema)
                external['external_request']['schema'] = {'path': 'media-schema.json',
                    'sha256': c.sha256_file(self.root / 'media-schema.json'), 'pointer': []}
                if accepted:
                    binding = inputs.validate(external, self.root)
                    self.assertEqual(binding['external_request']['schema_validation'],
                                     {'mode': 'target-schema', 'unmeasured': []})
                else:
                    with self.assertRaisesRegex(ValueError, 'violates acquired schema'):
                        inputs.validate(external, self.root)

    @cases.cold_case
    def test_public_cli_derives_model_files_and_exact_scopes_without_selection_json(self):
        import contextlib
        import prepare_generation_references as references_cli
        from pack_runtime_cli import PackRuntimeContext
        output = self.root / 'prepared.json'
        write(self.root, 'plans/image-input.json', self.plan)
        arguments = ['--studio', str(self.root), '--image-input-plan-file', 'plans/image-input.json',
            '--output-dir', str(self.base / 'carriers'), '--out', str(output)]
        arguments += PackRuntimeContext(self.case['settings'], (self.case['pack'],)).command_arguments()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(references_cli.main(arguments), 0)
        self.refs.configure_pack_runtime(self.case['settings'])
        value = c.load(output)
        self.assertEqual(value['target_model'], self.model)
        self.assertEqual(value['image_input_binding'], inputs.validate(self.plan, self.root))
        self.assertEqual([row['source']['reference_id'] for row in value['selected_references']], ['scene', 'design'])
        for expected, actual in zip(self.plan['references'], value['selected_references']):
            self.assertEqual(actual['authority'], {'controls': expected['use_for'],
                                                   'must_not_control': expected['do_not_transfer']})
        from reference_delivery import bindings
        rows = bindings(value['transport_mode'], value['selected_references'], value['single_board'])
        self.assertEqual([row['attachment_number'] for row in rows], [1, 2])

    def test_external_binding_keeps_canonical_studio_provenance_and_its_scope(self):
        import studio_reference
        import production_operations as workflow
        import production_execution as execution
        import production_fixtures as fixture
        from sheet_artifacts_smoke_test import accepted
        sheet = self.root / 'characters/robot/sheet/sheet-data.json'
        accepted(sheet)
        source = studio_reference.current_source(self.root, 'robot', 'canon.primary')
        prepared = self.refs.prepare_references([{'role': 'identity', 'source': source}],
            model=self.model, output_dir=self.base / 'adopted-reference-carriers')
        write(self.root, 'canonical-references.json', prepared)
        external = setup_plan(self.root)
        row = prepared['selected_references'][0]
        external['references'] = [{'id': 'adopted', 'role': row['role'],
            'file': Path(source['resolved_path']).relative_to(self.root).as_posix(),
            'use_for': row['authority']['controls'], 'do_not_transfer': row['authority']['must_not_control'],
            'subject_uses': row.get('subject_uses', [])}]
        external['prepared_references'] = 'canonical-references.json'
        external['external_request']['reference_fields'] = external['external_request']['reference_fields'][:1]
        external['external_request']['reference_fields'][0]['reference'] = 'adopted'
        request = c.load(self.root / 'request.json')
        request['images'] = request['images'][:1]
        write(self.root, 'request.json', request)
        write(self.root, 'upload-evidence.json', {'synthetic': True, 'source_sha256': source['sha256'],
                                                'image_id': 'synthetic-scene'})
        external['external_request']['reference_fields'][0]['evidence']['sha256'] = c.sha256_file(self.root / 'upload-evidence.json')
        sync_external_prompt(self.root, external,
            'Use Image {{reference:adopted:attachment_number}} for {{reference:adopted:controls}}.')
        binding = inputs.validate(external, self.root)
        selected = binding['prepared_reference_set']['selected_references'][0]
        self.assertEqual(selected['source'], source)
        self.assertEqual(selected['source']['kind'], 'studio-artifact')
        self.assertEqual(inputs.request_context(binding)['references'][0]['source']['acceptance_sha256'], source['acceptance_sha256'])
        changed = copy.deepcopy(external)
        changed['references'][0]['use_for'].append('unapproved current outfit')
        with self.assertRaisesRegex(ValueError, 'authority differs'):
            inputs.validate(changed, self.root)
        task = copy.deepcopy(self.case['task'])
        task.pop('generation')
        task.pop('recording')
        task.update(execution='external', image_input='external-input.json')
        write(self.root, 'external-input.json', external)
        from reading_fixtures import task_reading
        task_reading(self.root, task)
        for task_source in task['sources']:
            task_source.pop('definition_owner', None)
        fixture.bind_work_basis(self.root, task)
        write(self.root, 'external-task.json', task)
        run = workflow.prepare(self.root, 'external-task.json')['run']
        self.assertEqual(workflow.impact(self.root, run).get('provenance'), [])
        fixture.handoff(self.root, run, 'synthetic-host', 'manual')
        token = fixture.grant(self.root, run, workflow.external_intent(self.root, run, 1))
        claim = workflow.claim_external(self.root, run, 1, token)
        directory, snapshot, _, _ = workflow.load_run(self.root, run)
        archive = directory / 'image-input.references'
        proof = studio_reference.validate_source(source, active=False, source_archive=archive / 'sources')
        self.assertEqual(proof['acceptance']['artifact']['artifact_id'], source['artifact_id'])
        proof_prefix = archive.relative_to(self.root).as_posix() + '/'
        records = [row for row in snapshot['dependencies'] if row['path'].startswith(proof_prefix)]
        self.assertGreater(len(records), 3)
        self.assertTrue(any('/sheet/' in row['path'] for row in records))
        for record in records:
            self.assertEqual(record['space'], 'evidence')
            self.assertEqual(c.object_read(directory, record['sha256']), (self.root / record['path']).read_bytes())
        accepted(sheet, marker='new-adoption', color=(40, 80, 120))
        with self.assertRaisesRegex(ValueError, 'no longer matches'):
            inputs.validate(external, self.root)
        import shutil
        shutil.rmtree(sheet.parent / '.fills')
        # The recorded proof has all transitive files and needs no live source.
        studio_reference.validate_source(source, active=False, source_archive=archive / 'sources')
        write(self.root, 'external-result.png', png((80, 120, 40)))
        workflow.capture(self.root, run, 'external-result.png', 'Synthetic recovered external result.')
        write(self.root, 'external-response.json', {'synthetic': True, 'status': 'received'})
        settled = workflow.receive_external(self.root, run, response_file='external-response.json',
            artifacts=['external-result.png'], final=True, reason='Synthetic result after the live adoption changed.')
        self.assertTrue(settled['execution_completed'])
        self.assertEqual(settled['request_evidence']['status'], 'not-provided')
        execution.resume(self.root, run)

    def test_external_binding_keeps_state_origin_subject_without_optional_subject_uses(self):
        from multi_subject_reference_smoke_test import selection_for
        from state_generation_smoke_test import _load_graph
        from state_protocol import finalize_artifact
        ordinary = self.refs.prepare_references([{'role': 'identity', 'source': {
            'kind': 'supplied-file', 'reference_id': 'state-face',
            'resolved_path': str(self.root / 'scene.png')}}], model=self.model,
            output_dir=self.base / 'state-source-carriers')
        selection = selection_for(_load_graph(), feature='left-ear-anchor')
        selection['selected_references'][0]['source'] = ordinary['selected_references'][0]['source']
        selection['selected_references'][0].pop('subject_uses')
        prepared = self.refs.prepare_state_reference_selection(finalize_artifact(selection), model=self.model,
            output_dir=self.base / 'state-carriers')
        write(self.root, 'state-references.json', prepared)
        external = setup_plan(self.root)
        row = prepared['selected_references'][0]
        external['references'] = [{'id': 'state-face', 'role': row['role'], 'file': 'scene.png',
            'use_for': row['authority']['controls'], 'do_not_transfer': row['authority']['must_not_control']}]
        external['prepared_references'] = 'state-references.json'
        external['external_request']['reference_fields'] = external['external_request']['reference_fields'][:1]
        external['external_request']['reference_fields'][0]['reference'] = 'state-face'
        request = c.load(self.root / 'request.json')
        request['images'] = request['images'][:1]
        write(self.root, 'request.json', request)
        body = ('Show the character from Image {{reference:state-face:attachment_number}} walking beside a stone wall. '
                'Preserve {{reference:state-face:controls}}, including the left ear detail.')
        prompt = sync_external_prompt(self.root, external, body)
        binding = inputs.validate(external, self.root)
        self.assertNotIn('subject_uses', binding['references'][0])
        self.assertEqual(inputs.request_context(binding)['references'][0]['subject_id'], 'C01')
        self.assertEqual(prompt, body)
        self.assertEqual(binding['external_request']['request']['prompt'],
            'Show the character from Image 1 walking beside a stone wall. Preserve '
            + ', '.join(row['authority']['controls']) + ', including the left ear detail.')
        import production_operations as workflow
        archive = self.base / 'review-objects'
        c.object_store(archive, (self.root / 'scene.png').read_bytes())
        evidence = workflow._review_reference_evidence(archive, 'fixture', {'image_input': binding},
            {'dependencies': [], 'task': {'sources': []}},
            artifacts={}, read_object=lambda key: c.object_read(archive, key))
        scope = json.loads(evidence[0]['relation'].split(': ', 1)[1])
        self.assertEqual(scope['subject_id'], 'C01')
        self.assertEqual(scope['subject_uses'], [])
        self.assertIn('consumer.json#/image_input/external_request/reference_fields/0', evidence[0]['limitations'][0])
        self.assertIn('consumer.json#/image_input/prepared_reference_set', evidence[0]['limitations'][0])

    def test_empty_authored_exclusions_remain_empty_only_in_the_bound_branch(self):
        from state_protocol import finalize_artifact, validate_artifact
        self.plan['references'][1]['do_not_transfer'] = []
        value = self.prepare()
        self.assertEqual(value['selected_references'][1]['authority']['must_not_control'], [])
        unbound = copy.deepcopy(value)
        unbound.pop('image_input_binding')
        unbound = finalize_artifact(unbound)
        self.assertFalse(validate_artifact(unbound)['ok'])
        with self.assertRaises(ValueError):
            self.refs.validate_prepared_reference_set(unbound)
        with self.assertRaisesRegex(ValueError, 'must not be empty'):
            self.refs._validate_authority(value['selected_references'][1]['authority'], 'ordinary authority')

    def test_bound_rows_reject_resealed_scope_role_order_identity_and_file_drift(self):
        value = self.prepare()
        for change in ('scope', 'role', 'order', 'identity', 'omission'):
            current = copy.deepcopy(value)
            if change == 'scope':
                current['selected_references'][1]['authority']['controls'] = ['scene lighting']
            elif change == 'role':
                current['selected_references'][1]['role'] = 'style'
            elif change == 'order':
                current['selected_references'].reverse()
            elif change == 'identity':
                current['selected_references'][1]['source']['reference_id'] = 'another-design'
            else:
                current['selected_references'].pop()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.refs.finalize_prepared_reference_set(current, model=self.model)
        write(self.root, 'design.png', png((1, 2, 3)))
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            self.refs.validate_prepared_reference_set(value)

    def test_exact_model_external_and_state_owners_cannot_be_substituted(self):
        with self.assertRaisesRegex(ValueError, 'differs from the image input plan'):
            self.prepare(model='grok-imagine-image-2.0')
        self.plan['model']['target']['model_identifier'] = 'synthetic:other-model'
        with self.assertRaisesRegex(ValueError, 'offering'):
            self.prepare()
        self.plan['model']['target']['model_identifier'] = 'synthetic:robot'
        self.plan['model']['target']['operation'] = 'instruction-edit'
        with self.assertRaisesRegex(ValueError, "expected 'generate', received 'instruction-edit'"):
            self.prepare()
        self.plan['model']['target']['operation'] = 'generate'
        bound = inputs.validate(self.plan, self.root)
        with self.assertRaises(ValueError):
            self.refs.validate_prepared_references([], model=self.model,
                image_input_binding=bound, reference_selection={})
        with self.assertRaises(ValueError):
            self.refs.validate_prepared_references([], model=self.model,
                image_input_binding=bound, reference_use_plan={})
        external = setup_plan(self.root)
        external['model'] = copy.deepcopy(self.plan['model'])
        write(self.root, 'model-evidence.json', {'synthetic': True, 'offered_target': external['model']['target']})
        external['model']['evidence']['sha256'] = c.sha256_file(self.root / 'model-evidence.json')
        request = c.load(self.root / 'request.json')
        request.update(model=external['model']['target']['model_identifier'],
                       operation=external['model']['target']['operation'])
        write(self.root, 'request.json', request)
        with self.assertRaisesRegex(ValueError, 'external_request null'):
            self.refs.prepare_image_input_references(external, studio=self.root, output_dir=self.base / 'external')

    def test_pinned_and_concurrently_changed_files_fail_before_a_scoped_set_is_published(self):
        self.plan['references'][1]['sha256'] = c.sha256_file(self.root / 'design.png')
        write(self.root, 'design.png', png((1, 2, 3)))
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.prepare()
        self.plan['references'][1].pop('sha256')
        original = self.refs._preflight_selection_item
        def change_file(raw, index):
            if index == 1:
                write(self.root, 'design.png', png((3, 2, 1)))
            return original(raw, index)
        with patch.object(self.refs, '_preflight_selection_item', side_effect=change_file):
            with self.assertRaisesRegex(ValueError, 'changed during reference preparation'):
                self.prepare()

    def test_ordinary_supplied_path_keeps_conservative_authority_and_rejects_scope_injection(self):
        selected = self.ordinary_selections()
        ordinary = self.refs.prepare_references(selected, model=self.model, output_dir=self.base / 'ordinary')
        self.assertNotIn('image_input_binding', ordinary)
        self.assertEqual(ordinary['selected_references'][1]['authority'], self.refs.conservative_authority('geometry'))
        self.refs.validate_prepared_reference_set(ordinary)
        selected[1]['authority'] = {'controls': ['vase geometry'], 'must_not_control': ['scene lighting']}
        with self.assertRaisesRegex(ValueError, 'invalid shape'):
            self.refs.prepare_references(selected, model=self.model, output_dir=self.base / 'injected')
        selected = self.ordinary_selections()
        selected[1]['source']['kind'] = 'pack-artifact'
        with self.assertRaisesRegex(ValueError, 'Reference Use Plan'):
            self.refs.prepare_references(selected, model=self.model, output_dir=self.base / 'pack')

    def test_frozen_reference_bundle_keeps_binding_and_verifies_without_original_studio(self):
        import shutil
        from generation_payload_builder import materialize_cli_reference_bundle
        from reference_delivery import bindings
        self.plan['references'][1]['do_not_transfer'] = []
        original = self.prepare(transport_mode='single-board')
        staging = self.base / 'portable'
        staging.mkdir()
        value, _ = materialize_cli_reference_bundle(original, model=self.model,
            source_root=self.root, staging_root=staging, companion_name='image.references')
        self.assertEqual(value['image_input_binding'], original['image_input_binding'])
        moved = self.base / 'moved'
        shutil.move(staging, moved)
        shutil.rmtree(self.root)
        self.refs.configure_pack_runtime(None)
        with patch.object(self.refs, 'resolve_model_record', side_effect=AssertionError('Frozen evidence needs no live model')):
            self.assertEqual(self.refs.validate_prepared_reference_content(value, package_root=moved), value)
        self.assertEqual([row['attachment_number'] for row in bindings('single-board', value['selected_references'],
                                                                     value['single_board'])], [1, 1])
        source = moved / 'image.references' / 'sources' / value['selected_references'][1]['source']['sha256']
        source.write_bytes(png((4, 5, 6)))
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            self.refs.validate_prepared_reference_content(value, package_root=moved)

    def object_task(self, model_name=None, **reference_options):
        import production_fixtures
        import studio_workspace as studio
        import production_spec
        import prompt_plot
        import prompt_retrieval
        from reading_fixtures import fixture_reading
        from render_contract_fixtures import intent
        from request_validation_fixtures import fixture_validation
        from reference_delivery import bindings
        from model_rendition import resolve_reference_text
        prepared_references = self.prepare(**reference_options)
        source_prompt = ('Edit the cafe interior. Change the wall color behind the vase. ' +
            (BOARD_REFERENCE_DIRECTION if prepared_references['transport_mode'] == 'single-board' else REFERENCE_DIRECTION))
        resolved_prompt = resolve_reference_text(source_prompt, bindings(
            prepared_references['transport_mode'], prepared_references['selected_references'], prepared_references['single_board']))['text']
        write(self.root, 'prompt.txt', source_prompt.encode('utf-8'))
        task = self.case['task']
        task['features'] = ['semantic-instruction-edit', 'instruction-edit']
        task['semantic_edit'] = 'edit-plan.json'
        task['image_input'] = 'image-input.json'
        task['sources'] += [{'id': 'source-scene', 'path': 'scene.png', 'role': 'accepted-source',
            'disposition': 'applied', 'locator': 'whole', 'reason': 'Synthetic product scene selected for this edit.'}]
        task['criteria'] += [{'id': ident, 'strength': 'hard', 'text': text, 'evidence': 'image',
                                 'origin': {'kind': 'user-request'}, 'observation': {'scope': 'observable'}}
            for ident, text in [('wall', 'The wall change is visible.'), ('geometry', 'The vase geometry remains fixed.')]]
        spec = production_spec.load(production_spec.TEMPLATE)
        spec.update(source_brief='Edit the cafe interior wall.', target_model=model_name or self.model,
                    image_promise='A repainted cafe wall behind the existing vase.',
                    render_intent=intent(resolved_prompt, 'instruction-edit'))
        spec['scene']['environment'] = 'A ceramic vase on a cafe table with a painted wall behind it.'
        spec['constraints']['construction_invariants'] = ['Preserve the vase geometry and source framing.']
        write(self.root, 'spec.json', spec)
        plot = c.load(self.root / 'plot.json')
        plot['story'] = [{'id': 's1', 'beat': 'A ceramic vase stands against a repainted cafe wall.', 'visibility': 'visible'}]
        plot['derived'] = [{'kind': kind, 'statement': statement, 'from': ['s1']} for kind, statement in (
            ('shows', 'one ceramic vase'), ('placement', 'on the existing cafe table'),
            ('composition', 'retain the source framing'), ('must_preserve', 'retain the vase geometry'))]
        plot['derived'].append({'kind': 'free', 'statement': 'The new wall color is the selected change.'})
        plot['approved']['content_sha256'] = prompt_plot.content_sha256(plot)
        write(self.root, 'plot.json', plot)
        retrieval = c.load(self.root / 'retrieval.json')
        retrieval['elements'][0]['composed_wording'] = resolved_prompt
        write(self.root, 'retrieval.json', prompt_retrieval.settle_retrieval_record(retrieval, prompt=resolved_prompt, plot=plot))
        write(self.root, 'validation.json', fixture_validation(self.root, self.model,
            reference_mode='authored-rendition', service='synthetic'))
        write(self.root, 'references.json', prepared_references)
        task['generation'].update(references='references.json', continuity={})
        studio.add_character(self.root, 'product-scene', 'general')
        task['recording'].update(character='product-scene', slot='candidate', subject_map={}, sheet_panel=False)
        write(self.root, 'reading.json', fixture_reading(route=task['route'], features=task['features'], model=self.model,
                                                        studio=self.root, ledger=self.root / 'work/reads.jsonl', execution=task['execution']))
        production_fixtures.bind_work_basis(self.root, task, request=source_prompt, focus='supporting-setting')
        write(self.root, 'task.json', task)
        return task

    def test_object_only_dispatcher_prepares_exact_scopes_and_recovers_frozen_evidence(self):
        import production_operations as workflow
        import production_execution as execution
        import execution_lifecycle as accounting
        import transport_synthetic
        from production_compiler import check_task
        from test_production_execution import decisions
        from generation_payload_validation import verify_content
        self.object_task()
        check = check_task(self.root, 'task.json')
        self.assertTrue(check['ok'], check)
        self.assertIn('vase geometry', check['request_preview']['prompt'])
        run = workflow.prepare(self.root, 'task.json')['run']
        directory, prepared, consumer, _ = workflow.load_run(self.root, run)
        package = c.load(directory / 'package.json')
        self.assertEqual(package['production_spec']['subjects'], [])
        self.assertEqual(package['visual_continuity']['subjects'], {})
        self.assertEqual(package['prepared_reference_set']['image_input_binding'], consumer['image_input'])
        result = execution.execute(self.root, run, decisions_file=decisions(self.root, run))
        self.assertEqual(result['runs'][0]['capture'], 'complete')
        for name in ('scene.png', 'design.png', 'edit-plan.json', 'image-input.json', 'model-evidence.json'):
            (self.root / name).unlink()
        verify_content(package, package_root=directory)
        before = accounting.summary(self.root)
        with patch.object(transport_synthetic, 'send', side_effect=AssertionError('Recovery must not send again')):
            execution.resume(self.root, run)
        self.assertEqual(accounting.summary(self.root), before)
        self.assertEqual((before['submissions'], before['captured_outputs']), (1, 1))

    def test_bound_dispatcher_review_keeps_sources_and_board_after_live_inputs_are_removed(self):
        import shutil
        import production_operations as workflow
        import production_execution as execution
        from test_production_execution import decisions
        self.object_task(transport_mode='single-board', max_side=96)
        references = c.load(self.root / 'references.json')
        run = workflow.prepare(self.root, 'task.json')['run']
        result = execution.execute(self.root, run, decisions_file=decisions(self.root, run))
        self.assertTrue(result['execution_completed'], result.get('warnings'))
        directory, _, consumer, _ = workflow.load_run(self.root, run)
        self.assertIn('image_input', consumer)
        shutil.rmtree(self.base / 'carriers')
        for name in ('scene.png', 'design.png'):
            (self.root / name).unlink()
        candidate = result['runs'][0]['candidates'][0]
        draft = workflow.draft_review(self.root, run, candidate)
        basis = workflow.review_basis(self.root, run, candidate)
        self.assert_review_sources_and_carriers(draft, references, directory, basis['evidence'])

    def test_alias_declared_target_still_seals_the_request(self):
        import production_operations as workflow
        import production_execution as execution
        from production_compiler import check_task
        from test_production_execution import decisions
        self.object_task(model_name='synthetic robot fixture')
        check = check_task(self.root, 'task.json')
        self.assertTrue(check['ok'], check)
        run = workflow.prepare(self.root, 'task.json')['run']
        directory = workflow.load_run(self.root, run)[0]
        package = c.load(directory / 'package.json')
        self.assertEqual(package['model'], 'synthetic robot fixture')
        result = execution.execute(self.root, run, decisions_file=decisions(self.root, run))
        self.assertEqual(result['runs'][0]['capture'], 'complete')

    def test_task_cannot_change_or_drop_the_plan_that_owns_prepared_scopes(self):
        from production_compiler import check_task
        task = self.object_task()
        self.plan['references'][1]['use_for'] = ['different geometry scope']
        write(self.root, 'image-input.json', self.plan)
        check = check_task(self.root, 'task.json')
        self.assertFalse(check['ok'])
        self.assertIn('prepared image input binding differs', str(check))
        task.pop('semantic_edit')
        task.pop('image_input')
        task['features'].remove('semantic-instruction-edit')
        from reading_fixtures import fixture_reading
        write(self.root, 'reading.json', fixture_reading(route=task['route'], features=task['features'], model=self.model,
                                                        studio=self.root, ledger=self.root / 'work/reads.jsonl', execution=task['execution']))
        write(self.root, 'task.json', task)
        check = check_task(self.root, 'task.json')
        self.assertFalse(check['ok'])
        self.assertIn('scoped image references require', str(check))


class SemanticEditProductionTests(unittest.TestCase):
    @staticmethod
    def build(base):
        import production_fixtures as fixture
        import work_ledger as ledger
        import os
        from catalog_retrieval import runtime
        runtime.configure_pack_runtime(None)
        settings = runtime.selected_pack_settings()
        root = base / 'studio'
        plan = setup_plan(root)
        os.environ['CPB_READS_LEDGER'] = str(root / 'work/reads.jsonl')
        entry = ledger.begin(root, 'Synthetic product background editing', ['prepare', 'review'])
        task = {'task_id': entry['task_id'], 'route': 'generation',
                     'features': ['semantic-instruction-edit', 'instruction-edit'],
                     'sources': [{'id': 'source-scene', 'path': 'scene.png', 'role': 'accepted-source',
                                  'disposition': 'applied', 'locator': 'whole', 'reason': 'Synthetic product scene.'},
                                 {'id': 'product-design', 'path': 'design.png', 'role': 'reference-images',
                                  'disposition': 'applied', 'locator': 'whole', 'reason': 'Synthetic geometry reference.'}],
                     'delivery': {'path': 'prompt.txt',
                                  'translation_notes': 'Synthetic instruction uses explicit reference roles.'},
                     'criteria': [{'id': 'wall', 'strength': 'hard', 'text': 'Requested wall edit is visible.'},
                                  {'id': 'geometry', 'strength': 'hard', 'text': 'Product geometry remains stable.'}],
                     'world_views': [], 'semantic_edit': 'edit-plan.json', 'image_input': 'image-input.json'}
        fixture.task(root, task, artifact='image', execution='external', focus='supporting-setting')
        for row in task['criteria']:
            row['evidence'] = 'image'
        write(root, 'task.json', task)
        return {'root': root, 'settings': settings, 'task': task}, {'plan': plan}

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        import production_fixtures as fixture
        self.fixture = fixture
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        case, metadata = cases.CaseTemplate.for_test(
            self, Path(self.temp.name), self.build, self._case_template)
        self.root, self.task, self.plan = case['root'], case['task'], metadata['plan']

    def prepared(self):
        import production_operations as workflow
        result = workflow.prepare(self.root, 'task.json')
        run = result['run']
        self.fixture.handoff(self.root, run, 'synthetic-host', 'manual')
        token = self.fixture.grant(self.root, run, workflow.external_intent(self.root, run, 1))
        return run, token

    def test_shared_source_keeps_distinct_reference_scopes_in_review(self):
        import production_operations as workflow
        self.plan['references'][1]['file'] = 'scene.png'
        self.plan['external_request']['reference_fields'][1]['value'] = 'synthetic-scene'
        request = c.load(self.root / 'request.json')
        request['images'][1] = 'synthetic-scene'
        write(self.root, 'request.json', request)
        write(self.root, 'upload-evidence.json', {'synthetic': True, 'images': [
            {'source_sha256': c.sha256_file(self.root / 'scene.png'), 'image_id': 'synthetic-scene'}
            for _ in self.plan['references']]})
        for field in self.plan['external_request']['reference_fields']:
            field['evidence']['sha256'] = c.sha256_file(self.root / 'upload-evidence.json')
        write(self.root, 'image-input.json', self.plan)
        run, token = self.prepared()
        workflow.claim_external(self.root, run, 1, token)
        write(self.root, 'output.png', png((90, 110, 130)))
        candidate = workflow.capture(self.root, run, 'output.png', 'Synthetic shared-source scope test.')
        review = workflow.draft_review(self.root, run, candidate['sha256'])
        all_evidence = workflow.review_basis(self.root, run, candidate['sha256'])['evidence']
        source_evidence = [item for item in all_evidence if item['id'].startswith('input-reference:')]
        self.assertEqual([item['id'] for item in source_evidence], ['input-reference:scene', 'input-reference:design'])
        self.assertEqual(source_evidence[0]['path'], source_evidence[1]['path'])
        scopes = [json.loads(item['relation'].split(': ', 1)[1]) for item in source_evidence]
        self.assertEqual([item['role'] for item in scopes], ['scene', 'geometry'])
        self.assertEqual(scopes[0]['use_for'], self.plan['references'][0]['use_for'])
        self.assertEqual(scopes[1]['use_for'], self.plan['references'][1]['use_for'])
        for index, item in enumerate(source_evidence):
            self.assertIn('consumer.json#/image_input/external_request/reference_fields/' + str(index), item['limitations'][0])
        review['reviewer'] = 'Synthetic shared-reference reviewer'
        review['observations'] = [
            {'evidence': item['id'], 'locator': {'kind': 'whole'},
             'observation': 'The archived source is a readable synthetic PNG.',
             'interpretation': 'This observation addresses the assigned ' + scopes[index]['role'] + ' scope.',
             'limitations': ['Synthetic scope-retention test.']}
            for index, item in enumerate(source_evidence)
        ]
        review['conclusion'] = 'Both source scopes remain distinct; candidate criteria await assessment.'
        write(self.root, 'review.json', review)
        recorded = workflow.review(self.root, run, 'review.json')
        self.assertEqual(recorded['data']['review']['evidence'], all_evidence)
        self.assertEqual(len(recorded['data']['review']['observations']), 2)

    def update_authority(self, authority):
        import production_store as store
        prior = store.authority_record(self.root, self.task['task_id'])
        write(self.root, 'amended-authority.json', authority)
        store.import_authority(self.root, 'amended-authority.json', expected=prior['sha256'])

    def new_scene_task(self):
        import production_spec
        from render_contract_fixtures import intent
        from reading_fixtures import fixture_reading
        self.task.pop('semantic_edit')
        self.task['features'] = []
        next(source for source in self.task['sources']
             if source['id'] == 'source-scene')['role'] = 'reference-images'
        for index, row in enumerate(self.plan['references']):
            subject = 'a' if index == 0 else 'b'
            row['role'] = 'identity'
            row['subject_uses'] = [{'subject_id': subject, 'use': 'identity', 'priority': 0}]
            self.task['criteria'].append({'id': 'identity-' + subject, 'strength': 'hard', 'evidence': 'image',
                'text': 'Compare the complete original reference for synthetic subject ' + subject + '.',
                'identity_review': [subject],
                'identity_bindings': [{'source': 'reference:' + row['id'], 'subject_ids': [subject],
                    'selectors': [''], 'treatment': 'preserve',
                    'reason': 'The synthetic fixture author retains this reference identity in the new scene.',
                    'carriers': [{'kind': 'reference', 'reference': row['id'], 'use': 'identity'}],
                    'variation': None}],
                                             'origin': {'kind': 'user-request'}, 'observation': {'scope': 'observable'}})
        spec = production_spec.draft(model=self.plan['model']['requested'], brief='Synthetic scene using two source identities.',
            subject='a', kind='robot', render_intent=intent(PROMPT, 'reference-guided'))
        spec['subjects'][0]['identity'] = 'Synthetic robot A with the original form supplied by the scene reference.'
        second = copy.deepcopy(spec['subjects'][0])
        second['id'] = 'b'
        second['identity'] = 'Synthetic robot B with the original form supplied by the design reference.'
        spec['subjects'].append(second)
        write(self.root, 'external-spec.json', spec)
        self.task['sources'].append({'id': 'specification', 'path': 'external-spec.json', 'role': 'production-spec',
            'disposition': 'applied', 'locator': 'whole', 'reason': 'Explicit synthetic new scene specification.'})
        write(self.root, 'reading.json', fixture_reading(route=self.task['route'], features=[], studio=self.root,
            ledger=self.root / 'work/reads.jsonl', execution=self.task['execution']))
        self.task['route_reading'] = 'reading.json'
        sync_external_prompt(self.root, self.plan)
        write(self.root, 'image-input.json', self.plan)
        self.fixture.bind_work_basis(self.root, self.task,
            request='Create a synthetic scene using the two supplied robot identities.', focus='character')
        write(self.root, 'task.json', self.task)
        return spec

    def test_ordinary_external_reference_generation_uses_the_shared_binding(self):
        import production_operations as workflow
        from production_compiler import check_task
        self.new_scene_task()
        check = check_task(self.root, 'task.json')
        self.assertTrue(check['ok'], check)
        run, token = self.prepared()
        consumer = workflow.load_run(self.root, run)[2]
        self.assertNotIn('semantic_edit', consumer)
        self.assertEqual([row['subject_uses'][0]['subject_id'] for row in consumer['image_input']['references']], ['a', 'b'])
        claim = workflow.claim_external(self.root, run, 1, token)
        self.assertEqual(claim['data']['image_input_sha256'], consumer['image_input']['binding_sha256'])

    def test_text_only_external_check_prepare_and_settlement_keep_exact_request(self):
        import production_operations as workflow
        from production_compiler import check_task
        from reading_fixtures import fixture_reading
        self.plan = setup_text_only_plan(self.root)
        self.task.pop('semantic_edit')
        self.task['features'] = []
        self.task['sources'] = []
        self.task['criteria'] = [{'id': 'vase', 'strength': 'hard', 'evidence': 'image',
                                 'text': 'Inspect the vase and table in the returned image.',
                                     'origin': {'kind': 'user-request'}, 'observation': {'scope': 'observable'}}]
        self.task['delivery']['translation_notes'] = 'Exact synthetic text-only image request.'
        write(self.root, 'reading.json', fixture_reading(route=self.task['route'], features=[], studio=self.root,
            ledger=self.root / 'work/reads.jsonl', execution=self.task['execution']))
        self.task['route_reading'] = 'reading.json'
        self.fixture.bind_work_basis(self.root, self.task, focus='supporting-setting')
        write(self.root, 'task.json', self.task)
        request = c.load(self.root / 'request.json')
        checked = check_task(self.root, 'task.json')
        self.assertTrue(checked['ok'], checked)
        self.assertEqual(checked['request_preview'], request)
        run, token = self.prepared()
        _, snapshot, consumer, _ = workflow.load_run(self.root, run)
        self.assertNotIn('semantic_edit', consumer)
        binding = consumer['image_input']
        inputs.validate_binding(binding)
        self.assertEqual(binding['references'], [])
        self.assertEqual(binding['external_request']['reference_fields'], [])
        self.assertEqual(binding['external_request']['request'], request)
        dependencies = {row['path'] for row in snapshot['dependencies']}
        self.assertTrue({'image-input.json', 'model-evidence.json', 'request.json', 'request-schema.json'} <= dependencies)
        self.assertTrue({'scene.png', 'design.png', 'upload-evidence.json'}.isdisjoint(dependencies))
        claim = workflow.claim_external(self.root, run, 1, token)
        self.assertEqual(claim['data']['image_input_sha256'], binding['binding_sha256'])
        self.assertEqual(claim['data']['external_request_sha256'], c.sha256_file(self.root / 'request.json'))
        self.assertEqual(claim['data']['target'], self.plan['model']['target'])
        write(self.root, 'output.png', png((10, 60, 100)))
        workflow.capture(self.root, run, 'output.png', 'Synthetic local image for exact-call verification.')
        write(self.root, 'host-response.json', {'synthetic': True, 'status': 'received'})
        write(self.root, 'host-call.json', {'synthetic': True, 'call_id': 'synthetic-text-call', 'arguments': request})
        result = workflow.receive_external(self.root, run, response_file='host-response.json', artifacts=['output.png'],
            submission_file='host-call.json', request_pointer=['arguments'],
            final=True, reason='Synthetic host-call and result records.')
        self.assertTrue(result['execution_completed'])
        self.assertEqual(result['request_evidence']['status'], 'matched-recorded-call')

    def test_reference_free_external_submission_requires_complete_author_review(self):
        import production_operations as workflow
        from reading_fixtures import fixture_reading
        self.plan = setup_text_only_plan(self.root)
        self.task.pop('semantic_edit')
        self.task['features'] = []
        self.task['sources'] = []
        write(self.root, 'reading.json', fixture_reading(route=self.task['route'], features=[], studio=self.root,
            ledger=self.root / 'work/reads.jsonl', execution=self.task['execution']))
        self.task['route_reading'] = 'reading.json'
        self.fixture.bind_work_basis(self.root, self.task, focus='supporting-setting')
        write(self.root, 'task.json', self.task)
        run = workflow.prepare(self.root, 'task.json')['run']
        self.fixture.handoff(self.root, run, 'synthetic-host', 'manual')
        intent = workflow.external_intent(self.root, run, 1)
        draft = workflow.draft_authorization(self.root, run, 'fixture-grant', intent)
        review = draft['request_decision']['rendition_review']
        self.assertEqual(review['input_sha256'], intent['payload']['image_input_sha256'])
        self.assertEqual(review['binding_ids'], [])
        self.assertTrue(all(item['conclusion'] is None and item['reason'] == '' for item in review['assessments']))
        draft['reason'] = 'Explicit synthetic reference-free request assessment.'
        self.fixture.assess_rendition(review)
        before = workflow.load_run(self.root, run)[3]
        for change in ('no-decision', 'missing-criterion', 'different-author',
                       'not-satisfied', 'unmeasured', 'wrong-input'):
            with self.subTest(change=change):
                altered = copy.deepcopy(draft)
                if change == 'no-decision':
                    altered.pop('request_decision')
                elif change == 'missing-criterion':
                    altered['request_decision']['rendition_review']['assessments'].pop()
                elif change == 'different-author':
                    altered['request_decision']['rendition_review']['reviewer'] = 'another author'
                elif change in {'not-satisfied', 'unmeasured'}:
                    assessment = next(item for item in altered['request_decision']['rendition_review']['assessments']
                                      if item['criterion'] == 'finished-image')
                    assessment.update(conclusion=change,
                        reason='Synthetic reviewer leaves the requested change and preservation conflict unresolved.')
                else:
                    altered['request_decision']['rendition_review']['input_sha256'] = intent['payload']['external_request_sha256']
                with self.assertRaises(ValueError):
                    workflow.authorize_value(self.root, run, altered, evidence_files=[])
                self.assertEqual(workflow.load_run(self.root, run)[3], before)
        token = self.fixture.grant(self.root, run, intent)
        self.assertEqual(workflow.claim_external(self.root, run, 1, token)['data']['image_input_sha256'],
                         intent['payload']['image_input_sha256'])

    def test_external_image_requires_an_exact_request_while_nonimage_submission_keeps_its_contract(self):
        import production_operations as workflow
        from production_compiler import check_task
        from reading_fixtures import fixture_reading
        self.task.pop('semantic_edit')
        self.task.pop('image_input')
        self.task['features'] = []
        self.task['sources'] = []
        write(self.root, 'reading.json', fixture_reading(route=self.task['route'], features=[], studio=self.root,
            ledger=self.root / 'work/reads.jsonl', execution=self.task['execution']))
        self.task['route_reading'] = 'reading.json'
        self.fixture.bind_work_basis(self.root, self.task, focus='supporting-setting')
        write(self.root, 'task.json', self.task)
        checked = check_task(self.root, 'task.json')
        self.assertFalse(checked['ok'])
        self.assertIn('image_input', str(checked['diagnostics']))
        self.task['artifact'] = 'text'
        for item in self.task['criteria']:
            item['evidence'] = 'text'
        write(self.root, 'task.json', self.task)
        run = workflow.prepare(self.root, 'task.json')['run']
        self.fixture.handoff(self.root, run, 'synthetic-host', 'manual')
        intent = workflow.external_intent(self.root, run, 1)
        draft = workflow.draft_authorization(self.root, run, 'fixture-grant', intent)
        self.assertNotIn('request_decision', draft)
        token = self.fixture.grant(self.root, run, intent)
        self.assertEqual(workflow.claim_external(self.root, run, 1, token)['data']['count'], 1)

    def test_check_and_prepare_keep_authored_reference_instructions(self):
        import production_operations as workflow
        from production_compiler import check_task
        self.new_scene_task()
        check = check_task(self.root, 'task.json')
        self.assertTrue(check['ok'], check)
        prepared = workflow.prepare(self.root, 'task.json')
        self.assertTrue(prepared['ok'], prepared)
        self.assertEqual(prepared['request_preview']['prompt'], PROMPT_FINAL)

    def test_external_specification_and_render_checks_are_not_dispatcher_only(self):
        from production_compiler import check_task
        spec = self.new_scene_task()
        for change in ('unknown-subject', 'model', 'render-expression', 'invalid-spec'):
            current = copy.deepcopy(spec)
            if change == 'unknown-subject':
                current['subjects'][1]['id'] = 'not-b'
            elif change == 'model':
                current['target_model'] = 'different-model'
            elif change == 'render-expression':
                current['render_intent']['prompt_expression'] = 'An instruction absent from delivery.'
            else:
                current.pop('scene')
            write(self.root, 'external-spec.json', current)
            source = next(row for row in self.task['sources'] if row['id'] == 'specification')
            source['path'] = 'external-spec.json'
            request = c.load(self.root / self.task['work_basis'])['request']
            self.fixture.bind_work_basis(self.root, self.task, request=request)
            write(self.root, 'task.json', self.task)
            with self.subTest(change=change):
                check = check_task(self.root, 'task.json')
                self.assertFalse(check['ok'], check)
                self.assertIn('external-image-contract', str(check))

    def test_external_shared_generation_inputs_need_no_dispatcher_parameters(self):
        import production_operations as workflow
        from production_compiler import check_task
        self.new_scene_task()
        self.task['sources'] = [row for row in self.task['sources'] if row['role'] != 'production-spec']
        write(self.root, 'state-graphs.json', [])
        self.task['generation'] = {'production_spec': 'external-spec.json', 'state_graphs': 'state-graphs.json'}
        request = c.load(self.root / self.task['work_basis'])['request']
        self.fixture.bind_work_basis(self.root, self.task, request=request)
        write(self.root, 'task.json', self.task)
        check = check_task(self.root, 'task.json')
        self.assertTrue(check['ok'], check)
        expected = c.load(self.root / 'request.json')
        expected['prompt'] = PROMPT_FINAL
        self.assertEqual(check['request_preview'], expected)
        run, token = self.prepared()
        prepared = workflow.load_run(self.root, run)[1]
        self.assertIn('external-spec.json', [row['path'] for row in prepared['dependencies']])
        self.assertIn('state-graphs.json', [row['path'] for row in prepared['dependencies']])
        workflow.claim_external(self.root, run, 1, token)

    def test_external_settlement_records_actual_call_comparison(self):
        import production_operations as workflow
        self.new_scene_task()
        run, token = self.prepared()
        claim = workflow.claim_external(self.root, run, 1, token)
        write(self.root, 'output.png', png((10, 60, 100)))
        workflow.capture(self.root, run, 'output.png', 'Synthetic local result, no quality claim.')
        write(self.root, 'host-response.json', {'synthetic': True, 'status': 'received'})
        write(self.root, 'host-call.json', {'synthetic': True, 'call_id': 'synthetic-call-1',
            'arguments': workflow.load_run(self.root, run)[2]['image_input']['external_request']['request']})
        result = workflow.receive_external(self.root, run, response_file='host-response.json', artifacts=['output.png'],
            submission_file='host-call.json', request_pointer=['arguments'],
            final=True, reason='Synthetic host-call and result records.')
        self.assertTrue(result['execution_completed'])
        self.assertEqual(result['request_evidence']['status'], 'matched-recorded-call')

    def test_one_source_edit_needs_no_auxiliary_image(self):
        import production_operations as workflow
        self.plan['references'] = self.plan['references'][:1]
        edit = c.load(self.root / 'edit-plan.json')
        edit['edit']['required_reference_roles'] = ['scene']
        write(self.root, 'edit-plan.json', edit)
        self.plan['external_request']['reference_fields'] = self.plan['external_request']['reference_fields'][:1]
        request = c.load(self.root / 'request.json')
        request['images'] = request['images'][:1]
        self.task['sources'] = [source for source in self.task['sources']
                                if source['id'] == 'source-scene']
        write(self.root, 'request.json', request)
        sync_external_prompt(self.root, self.plan,
            'Edit the cafe interior. Change the wall color behind the vase. '
            'Use Image {{reference:scene:attachment_number}} for {{reference:scene:controls}}.')
        write(self.root, 'image-input.json', self.plan)
        self.fixture.bind_work_basis(self.root, self.task, focus='supporting-setting')
        write(self.root, 'task.json', self.task)
        (self.root / 'design.png').unlink()
        run, token = self.prepared()
        consumer = workflow.load_run(self.root, run)[2]
        self.assertEqual(len(consumer['image_input']['references']), 1)
        self.assertEqual(consumer['image_input']['external_request']['request']['images'], ['synthetic-scene'])
        self.assertEqual(workflow.claim_external(self.root, run, 1, token)['data']['count'], 1)

    def test_scene_must_match_the_applied_task_source(self):
        from production_diagnostics import DEFAULT_ACTION, ProductionError
        next(source for source in self.task['sources']
             if source['id'] == 'source-scene')['path'] = 'design.png'
        with self.assertRaisesRegex(ProductionError, 'applied accepted-source') as caught:
            edits.task_binding(self.root, self.task, lambda base, path: (base / path).read_bytes())
        diagnostic = caught.exception.diagnostic
        self.assertEqual((diagnostic.phase, diagnostic.pointer, diagnostic.file),
                         ('semantic-edit', '$.source', 'edit-plan.json'))
        self.assertNotEqual(diagnostic.required_action, DEFAULT_ACTION)
        self.assertIn('accepted-source', diagnostic.required_action)
        self.assertEqual(diagnostic.details['reference_sha256'], c.sha256_file(self.root / 'scene.png'))

    def test_scene_carrier_at_another_path_matches_the_accepted_source_by_its_bytes(self):
        # A prepared reference set delivers the scene from a derived carrier
        # path; the same bytes identify the applied accepted-source.
        write(self.root, 'carriers/sources/scene-copy', (self.root / 'scene.png').read_bytes())
        self.plan['references'][0]['file'] = 'carriers/sources/scene-copy'
        write(self.root, 'image-input.json', self.plan)
        result = edits.task_binding(self.root, self.task, lambda base, path: (base / path).read_bytes())
        self.assertEqual(result['source'], 'scene')
        write(self.root, 'carriers/sources/scene-copy', png((200, 10, 10)))
        with self.assertRaisesRegex(ValueError, 'applied accepted-source'):
            edits.task_binding(self.root, self.task, lambda base, path: (base / path).read_bytes())

    def test_undeclared_review_criterion_names_its_repair(self):
        from production_diagnostics import DEFAULT_ACTION, ProductionError
        self.task['criteria'] = self.task['criteria'][:1]
        with self.assertRaises(ProductionError) as caught:
            edits.task_binding(self.root, self.task, lambda base, path: (base / path).read_bytes())
        diagnostic = caught.exception.diagnostic
        self.assertEqual((diagnostic.phase, diagnostic.pointer), ('semantic-edit', '$.review_criteria'))
        self.assertEqual(diagnostic.details['criteria'], ['geometry'])
        self.assertNotEqual(diagnostic.required_action, DEFAULT_ACTION)
        self.assertIn('review_criteria in edit-plan.json', diagnostic.required_action)

    def test_editable_plan_names_each_unanswered_part_together(self):
        plan = {'artifact_type': 'semantic-edit-plan', 'source': 'scene',
                'edit': {'target': None, 'change': None, 'preserve': None, 'required_reference_roles': ['scene']},
                'review_criteria': None}
        entries = edits.unresolved(plan, path='draft/edit-plan.json', criteria=self.task['criteria'])
        self.assertEqual([row['field'] for row in entries],
                         ['task_changes.semantic_edit.' + part for part in
                          ('edit.target', 'edit.change', 'edit.preserve', 'review_criteria')])
        for row in entries:
            self.assertEqual((row['code'], row['reason'], row['file']),
                             ('AUTHORED_CHOICE_REQUIRED', 'authored-choice-required', 'draft/edit-plan.json'))
            self.assertIn('draft/edit-plan.json', row['required_action'])
        plan['edit'].update(target='wall', change='paint it', preserve=[])
        plan['review_criteria'] = ['wall', 'absent']
        entries = edits.unresolved(plan, path='draft/edit-plan.json', criteria=self.task['criteria'])
        self.assertEqual([row['field'] for row in entries], ['task_changes.semantic_edit.review_criteria'])
        self.assertIn('absent', entries[0]['message'])
        plan['review_criteria'] = ['wall']
        self.assertEqual(edits.unresolved(plan, path='draft/edit-plan.json', criteria=self.task['criteria']), [])

    def test_external_readiness_requires_exact_current_submission_authority(self):
        import production_operations as workflow
        import production_execution as execution
        import execution_lifecycle as lifecycle
        from production_diagnostics import ProductionError
        run = workflow.prepare(self.root, 'task.json')['run']
        directory, prepared, _, _ = workflow.load_run(self.root, run)
        plan = c.load(directory / 'execution-plan.json')
        self.assertEqual(plan['readiness']['state'], 'authorization_required')

        def status_without_events():
            before = workflow.load_run(self.root, run)[3]
            result = workflow.status(self.root, run)['runs'][0]
            self.assertEqual(workflow.load_run(self.root, run)[3], before)
            self.assertEqual(result['submission'], 'unclaimed')
            self.assertFalse(result['send_started'])
            return result

        initial = status_without_events()
        self.assertEqual(initial['readiness'], 'authorization_required')
        self.assertEqual(initial['next_action']['command'], 'draft-execution')
        choices = execution.draft_execution(self.root, run, 'fixture-grant')['choices']
        self.assertEqual([item['operation'] for item in choices['decisions']], ['direction', 'submit'])
        self.fixture.grant(self.root, run, plan['operations'][0])
        directed = status_without_events()
        self.assertEqual(directed['readiness'], 'authorization_required')
        self.assertEqual(directed['next_action']['command'], 'draft-execution')
        for choice in choices['decisions']:
            choice['reason'] = 'Explicit synthetic fixture execution decision, not user consent.'
            if choice['operation'] == 'submit':
                authority = c.load(self.root / self.task['authority'])
                choice['request_decision']['principal_approval'] = {
                    'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']}
                self.fixture.assess_rendition(choice['request_decision']['rendition_review'])
        write(self.root, 'execution-decisions.json', choices)
        execution.authorize_decisions(self.root, run, 'execution-decisions.json', prepared, plan)
        ready = status_without_events()
        self.assertEqual(ready['readiness'], 'ready')
        self.assertEqual(ready['next_action']['command'], 'execute')
        self.assertFalse({'handoff', 'external-claim'} & {row['event'] for row in workflow.load_run(self.root, run)[3]})

        authority = c.load(self.root / self.task['authority'])
        authority['grants'][0]['submission_validation_modes'] = ['target-schema']
        self.update_authority(authority)
        narrowed = status_without_events()
        self.assertEqual(narrowed['readiness'], 'authorization_required')
        self.assertIn('GRANT_SCOPE_EXCEEDED', {item['code'] for item in narrowed['readiness_diagnostics']})
        with self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, run)
        self.assertEqual(caught.exception.diagnostic.code, 'GRANT_SCOPE_EXCEEDED')
        self.assertEqual(lifecycle.summary(self.root)['submissions'], 0)

    def test_bounded_probe_uses_actual_validation_mode_authority(self):
        import production_operations as workflow
        import execution_lifecycle as lifecycle
        from production_diagnostics import ProductionError
        authority = c.load(self.root / self.task['authority'])
        authority['grants'][0]['submission_validation_modes'] = ['target-schema']
        write(self.root, self.task['authority'], authority)
        run = workflow.prepare(self.root, 'task.json')['run']
        self.fixture.handoff(self.root, run, 'synthetic-host', 'manual')
        intent = workflow.external_intent(self.root, run, 1)
        with self.assertRaises(ProductionError) as caught:
            self.fixture.grant(self.root, run, intent)
        self.assertEqual(caught.exception.diagnostic.code, 'GRANT_SCOPE_EXCEEDED')
        self.assertEqual(lifecycle.summary(self.root)['submissions'], 0)
        authority['grants'][0]['submission_validation_modes'] = ['bounded-probe']
        self.update_authority(authority)
        token = self.fixture.grant(self.root, run, intent)
        self.assertEqual(workflow.claim_external(self.root, run, 1, token)['data']['count'], 1)

    def test_changed_validation_mode_authority_blocks_a_prepared_claim(self):
        import production_operations as workflow
        import execution_lifecycle as lifecycle
        from production_diagnostics import ProductionError
        run, token = self.prepared()
        authority = c.load(self.root / self.task['authority'])
        authority['grants'][0]['submission_validation_modes'] = ['target-schema']
        self.update_authority(authority)
        with self.assertRaises(ProductionError) as caught:
            workflow.claim_external(self.root, run, 1, token)
        self.assertEqual(caught.exception.diagnostic.code, 'GRANT_SCOPE_EXCEEDED')
        self.assertEqual(lifecycle.summary(self.root)['submissions'], 0)

    def test_external_request_cannot_use_an_unassessed_dispatcher_scope(self):
        import production_operations as workflow
        import execution_lifecycle as lifecycle
        from production_diagnostics import ProductionError
        authority = c.load(self.root / self.task['authority'])
        authority['grants'][0]['request_scope'] = {
            'plan': {'path': 'model-evidence.json', 'sha256': c.sha256_file(self.root / 'model-evidence.json'),
                     'locator': 'whole synthetic declaration'},
            'cases': [{'id': 'synthetic-dispatcher-case', 'productions': [self.task['production_id']],
                       'targets': [{'target': TARGET, 'execution': {key: '0' * 64 for key in (
                           'service_execution_sha256', 'offering_contract_sha256', 'transport_sha256')}}],
                       'fixed': {}, 'variations': {}, 'review_criteria': []}]}
        write(self.root, self.task['authority'], authority)
        run = workflow.prepare(self.root, 'task.json')['run']
        self.fixture.handoff(self.root, run, 'synthetic-host', 'manual')
        request = workflow.draft_authorization(self.root, run, 'fixture-grant',
                                              workflow.external_intent(self.root, run, 1))
        request['reason'] = 'Assess this synthetic external request under the explicitly selected dispatcher case.'
        request['request_decision']['case'] = 'synthetic-dispatcher-case'
        self.fixture.assess_rendition(request['request_decision']['rendition_review'])
        write(self.root, 'outside-contract-authorization.json', request)
        with self.assertRaises(ProductionError) as caught:
            workflow.authorize(self.root, run, 'outside-contract-authorization.json')
        self.assertEqual(caught.exception.diagnostic.code, 'GRANT_SCOPE_EXCEEDED')
        self.assertIn('target-outside-scope', str(caught.exception))
        self.assertEqual(lifecycle.summary(self.root)['submissions'], 0)

    def external_delegation(self, run):
        import production_execution as execution
        import production_store as store
        report = execution.draft_execution(self.root, run, 'fixture-grant')
        scope = report['request_scope_template']['scope']
        write(self.root, 'delegated-edit.txt',
              b'Synthetic instruction: revise this scene prompt while retaining its references and one-output count.')
        basis = {'path': 'delegated-edit.txt', 'locator': 'whole'}
        scope['plan'] = basis
        case = scope['cases'][0]
        case['fixed'].pop('prompt')
        case['variations']['prompt'] = {'kind': 'authored-content', 'source': basis, 'criterion': 'scene-edit'}
        case['review_criteria'] = ['scene-edit']
        authority = copy.deepcopy(store.authority(self.root, self.task['task_id']))
        authority['grants'][0].update(mode='delegated', request_scope=scope)
        self.update_authority(authority)
        return case['id']

    def external_scope_choices(self, run, case):
        import production_execution as execution
        report = execution.draft_execution(self.root, run, 'fixture-grant')
        self.assertFalse(report['principal_approval_required'])
        choices = report['choices']
        for choice in choices['decisions']:
            choice['reason'] = 'Synthetic delegated scene edit within the recorded instruction.'
            if choice['operation'] == 'submit':
                decision = choice['request_decision']
                decision['case'] = case
                decision['assessments'] = [{'criterion': 'scene-edit', 'conclusion': 'satisfied',
                    'reason': 'This synthetic prompt changes the wall while retaining the declared scene and geometry references.'}]
                self.fixture.assess_rendition(decision['rendition_review'])
        return choices

    def test_external_delegation_carries_a_reviewed_revision_and_managed_id_without_another_approval(self):
        import production_operations as workflow
        import production_execution as execution
        import production_store as store
        target = {**self.plan['model']['target'], 'service': 'runware', 'operation': 'imageInference'}
        self.plan['model']['target'] = target
        write(self.root, 'model-evidence.json', {'synthetic': True, 'offered_target': target})
        self.plan['model']['evidence']['sha256'] = c.sha256_file(self.root / 'model-evidence.json')
        request = c.load(self.root / 'request.json')
        request['operation'] = target['operation']
        write(self.root, 'request.json', request)
        write(self.root, 'image-input.json', self.plan)
        run = workflow.prepare(self.root, 'task.json')['run']
        before = (workflow.run_dir(self.root, run) / 'prepared.json').read_bytes()
        first_binding = workflow.read_run(self.root, run).consumer['image_input']
        first_id = first_binding['external_request']['request']['taskUUID']
        case = self.external_delegation(run)
        captured = copy.deepcopy(store.authority(self.root, self.task['task_id']))
        revised = 'Edit the cafe interior. Paint the wall behind the vase blue. ' + REFERENCE_DIRECTION
        sync_external_prompt(self.root, self.plan, revised)
        revision = workflow.prepare(self.root, 'task.json')['run']
        self.assertNotEqual(revision, run)
        choices = self.external_scope_choices(revision, case)
        write(self.root, 'delegated-decisions.json', choices)
        loaded = workflow.read_run(self.root, revision)
        self.assertNotEqual(loaded.consumer['image_input']['external_request']['request']['taskUUID'], first_id)
        execution.authorize_decisions(self.root, revision, 'delegated-decisions.json', loaded.prepared,
                                      loaded.artifacts['execution-plan.json'])
        result = workflow.status(self.root, revision)['runs'][0]
        self.assertEqual(result['readiness'], 'ready')
        self.assertEqual(store.authority(self.root, self.task['task_id']), captured)
        self.assertEqual((workflow.run_dir(self.root, run) / 'prepared.json').read_bytes(), before)
        self.assertFalse(any(row['event'] == 'external-claim' for row in workflow.load_run(self.root, revision)[3]))

    def test_external_scope_blocks_unreviewed_content_and_unauthorized_count_before_a_claim(self):
        import production_operations as workflow
        import production_execution as execution
        from production_diagnostics import ProductionError
        run = workflow.prepare(self.root, 'task.json')['run']
        case = self.external_delegation(run)
        choices = self.external_scope_choices(run, case)
        submit = next(row for row in choices['decisions'] if row['operation'] == 'submit')
        submit['request_decision']['assessments'][0]['conclusion'] = 'unmeasured'
        write(self.root, 'unmeasured-decisions.json', choices)
        loaded = workflow.read_run(self.root, run)
        with self.assertRaises(ProductionError) as refused:
            execution.authorize_decisions(self.root, run, 'unmeasured-decisions.json', loaded.prepared,
                                          loaded.artifacts['execution-plan.json'])
        self.assertEqual(refused.exception.diagnostic.code, 'AUTHORIZATION_REQUIRED')
        request = c.load(self.root / 'request.json')
        request['count'] = 2
        write(self.root, 'request.json', request)
        self.plan['external_request']['count'] = 2
        write(self.root, 'image-input.json', self.plan)
        revision = workflow.prepare(self.root, 'task.json')['run']
        choices = self.external_scope_choices(revision, case)
        write(self.root, 'outside-decisions.json', choices)
        loaded = workflow.read_run(self.root, revision)
        with self.assertRaises(ProductionError) as refused:
            execution.authorize_decisions(self.root, revision, 'outside-decisions.json', loaded.prepared,
                                          loaded.artifacts['execution-plan.json'])
        self.assertEqual(refused.exception.diagnostic.code, 'GRANT_SCOPE_EXCEEDED')
        self.assertIn('fixed-field-changed', str(refused.exception))
        self.assertFalse(any(row['event'] in {'authorization', 'external-claim'}
                             for row in workflow.load_run(self.root, revision)[3]))

    def test_external_individual_approval_is_optional_under_delegation_and_exact_when_selected(self):
        import production_operations as workflow
        import production_execution as execution
        import production_store as store
        from production_diagnostics import ProductionError
        run = workflow.prepare(self.root, 'task.json')['run']
        report = execution.draft_execution(self.root, run, 'fixture-grant')
        self.assertTrue(report['principal_approval_required'])
        unanswered = report['choices']
        for choice in unanswered['decisions']:
            choice['reason'] = 'Synthetic input assessed, but no current instruction selected.'
            if choice['operation'] == 'submit':
                self.fixture.assess_rendition(choice['request_decision']['rendition_review'])
        write(self.root, 'unanswered-decisions.json', unanswered)
        loaded = workflow.read_run(self.root, run)
        with self.assertRaises(ProductionError) as refused:
            execution.authorize_decisions(self.root, run, 'unanswered-decisions.json', loaded.prepared,
                                          loaded.artifacts['execution-plan.json'])
        self.assertEqual(refused.exception.diagnostic.code, 'AUTHORIZATION_REQUIRED')
        write(self.root, 'principal-instruction.txt', b'Explicit synthetic instruction approving this one prepared request.')
        issuer = store.authority(self.root, self.task['task_id'])['issuer']
        approval = execution.draft_principal_approval(self.root, run, 'principal-instruction.txt', issuer)['choices']
        scope_case = self.external_delegation(run)
        choices = self.external_scope_choices(run, scope_case)
        submit = next(row for row in choices['decisions'] if row['operation'] == 'submit')
        submit['request_decision']['principal_approval'] = {'path': 'principal.json', 'locator': 'whole'}
        write(self.root, 'individual-decisions.json', choices)
        loaded = workflow.read_run(self.root, run)
        for approved in (None, False):
            approval['approval'] = {'approved': approved, 'scope': '' if approved is None else 'Synthetic declined request.'}
            write(self.root, 'principal.json', approval)
            with self.assertRaises(ProductionError):
                execution.authorize_decisions(self.root, run, 'individual-decisions.json', loaded.prepared,
                                              loaded.artifacts['execution-plan.json'])
        approval['approval'] = {'approved': True, 'scope': 'Synthetic approval of this prepared request.'}
        write(self.root, 'principal.json', approval)
        execution.authorize_decisions(self.root, run, 'individual-decisions.json', loaded.prepared,
                                      loaded.artifacts['execution-plan.json'])
        self.assertEqual(workflow.status(self.root, run)['runs'][0]['readiness'], 'ready')
        changed = copy.deepcopy(approval)
        changed['binding']['request_sha256'] = '0' * 64
        write(self.root, 'different-principal.json', changed)
        submit['request_decision']['principal_approval']['path'] = 'different-principal.json'
        write(self.root, 'different-individual-decisions.json', choices)
        with self.assertRaises(ValueError):
            execution.authorize_decisions(self.root, run, 'different-individual-decisions.json', loaded.prepared,
                                          loaded.artifacts['execution-plan.json'])

    def test_check_prepare_external_capture_and_resume_keep_exact_input_and_result(self):
        import production_operations as workflow
        import production_execution as execution
        import execution_lifecycle as lifecycle
        from production_compiler import check_task
        result = check_task(self.root, 'task.json')
        self.assertTrue(result['ok'], result)
        actual = c.load(self.root / 'request.json')
        actual['prompt'] = PROMPT_FINAL
        self.assertEqual(result['request_preview'], actual)
        run, token = self.prepared()
        _, prepared, consumer, _ = workflow.load_run(self.root, run)
        bound = consumer['image_input']
        self.assertEqual(bound['references'][1]['sha256'], c.sha256_file(self.root / 'design.png'))
        self.assertIn('design.png', [x['path'] for x in prepared['dependencies']])
        claim = workflow.claim_external(self.root, run, 1, token)
        self.assertEqual(claim['data']['target'], TARGET)
        self.assertEqual(claim['data']['external_request_sha256'], c.content_id(actual))
        self.assertEqual(workflow.claim_external(self.root, run, 1, token)['sha256'], claim['sha256'])
        output = png((40, 120, 70))
        write(self.root, 'output.png', output)
        (self.root / 'scene.png').unlink()
        candidate = workflow.capture(self.root, run, 'output.png', 'Synthetic returned pixels; no model-quality claim.')
        self.assertEqual(workflow.capture(self.root, run, 'output.png', 'Repeated synthetic receipt.')['sha256'], candidate['sha256'])
        write(self.root, 'host-response.json', {'synthetic': True, 'output_sha256': c.digest(output),
            'cost': {'currency': 'USD', 'amount': '0'}})
        self.assertTrue(workflow.receive_external(self.root, run, response_file='host-response.json',
            artifacts=['output.png'], cost_pointer=['cost'], final=True,
            reason='Synthetic external host receipt of one local PNG.')['execution_completed'])
        before = lifecycle.summary(self.root)
        execution.resume(self.root, run)
        self.assertEqual(lifecycle.summary(self.root), before)
        self.assertEqual((before['submissions'], before['captured_outputs']), (1, 1))
        review = workflow.draft_review(self.root, run, candidate['sha256'])
        self.assertTrue(all(x['verdict'] == 'not-assessed' for x in review['checks']))
        self.assertEqual(review['observations'], [])
        all_evidence = workflow.review_basis(self.root, run, candidate['sha256'])['evidence']
        evidence = [item for item in all_evidence
                    if item['id'].startswith('input-reference:')]
        self.assertEqual([item['id'] for item in evidence], ['input-reference:scene', 'input-reference:design'])
        self.assertEqual(review['evidence'], [])
        for item, reference in zip(evidence, bound['references']):
            self.assertEqual(c.sha256_file(self.root / item['path']), reference['sha256'])
            for value in reference['use_for'] + reference['do_not_transfer']:
                self.assertIn(value, item['relation'])
        (self.root / 'design.png').unlink()
        self.assertEqual(workflow.draft_review(self.root, run, candidate['sha256']), review)
        review['reviewer'] = 'Synthetic reference-comparison fixture'
        review['observations'] = [{
            'evidence': item['id'], 'locator': {'kind': 'whole'},
            'observation': 'The archived input is a readable synthetic PNG.',
            'interpretation': 'This verifies access to prepared source bytes.',
            'limitations': ['Synthetic source access only.']
        } for item in evidence]
        review['conclusion'] = 'Source observations recorded; candidate criteria remain unassessed.'
        write(self.root, 'review.json', review)
        recorded = workflow.review(self.root, run, 'review.json')
        self.assertEqual(recorded['data']['review']['checks'], review['checks'])
        self.assertEqual([item['sha256'] for item in recorded['data']['evidence']],
                         [c.sha256_file(self.root / item['path']) for item in all_evidence])

    def test_changed_original_reference_keeps_the_saved_external_claim(self):
        import production_operations as workflow
        import production_execution as execution
        import execution_lifecycle as lifecycle
        run, token = self.prepared()
        saved = workflow.read_run(self.root, run).consumer['image_input']
        write(self.root, 'design.png', png((1, 2, 3)))
        claim = workflow.claim_external(self.root, run, 1, token)
        self.assertEqual(claim['data']['image_input_sha256'], saved['binding_sha256'])
        delivery = execution.external_instruction(self.root, run, claim=claim)['host_request']
        self.assertEqual(delivery['request'], saved['external_request']['request'])
        reference = delivery['references'][1]
        self.assertEqual(c.sha256_file(Path(reference['file'])), saved['references'][1]['sha256'])
        self.assertNotEqual(c.sha256_file(self.root / 'design.png'), reference['sha256'])
        self.assertEqual(lifecycle.summary(self.root)['submissions'], 1)

    def test_claim_count_and_delivery_prompt_must_match_exact_request(self):
        import production_operations as workflow
        run, _ = self.prepared()
        with self.assertRaisesRegex(ValueError, 'claim count'):
            workflow.external_intent(self.root, run, 2)
        other = Path(self.temp.name) / 'other'
        plan = setup_plan(other)
        task = copy.deepcopy(self.task)
        write(other, 'prompt.txt', ('Different instruction. ' + REFERENCE_DIRECTION).encode('utf-8'))
        with self.assertRaisesRegex(ValueError, 'production delivery'):
            edits.task_binding(other, task, lambda base, path: (base / path).read_bytes())


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
