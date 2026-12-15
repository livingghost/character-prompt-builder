"""Retarget exact external requests while retaining applicable authored evidence."""
from __future__ import annotations
import production_fixtures as authoring_fixtures

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import authoring_work
import execution_routes
from catalog_retrieval.runtime import configure_pack_runtime, load_pack_catalog
import production_fixtures as fixtures
import production_inputs as inputs
import production_reading_scope as reading_scope
import production_store as store
import production_variation as variation
import production_operations as workflow
from production_diagnostics import ProductionError
import route_reading
from semantic_edit_plan_smoke_test import PROMPT, PROMPT_FINAL, TARGET, setup_plan, write
import transport_synthetic
import work_ledger


class ExternalRetargetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='external-retarget-')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / 'studio'
        self.enterContext(fixtures.scratch_home(self.base / 'home'))
        configure_pack_runtime(None)
        self.addCleanup(configure_pack_runtime, None)
        self.enterContext(patch.object(transport_synthetic, 'send',
            side_effect=AssertionError('External retarget preparation must not send a request.')))
        self.prepare_source()

    def prepare_source(self, *, authority=True, missing_submit=False):
        self.plan = setup_plan(self.root)
        work = work_ledger.begin(self.root, 'Synthetic external retarget comparison', ['prepare', 'review'])
        write(self.root, 'brief.md', b'Preserve the vase geometry and camera framing; change only the wall color.\n')
        write(self.root, 'author-notes.json', {'author_note': 'Keep this original artistic choice.',
            'mentioned_model': TARGET['model_identifier']})
        task = {'task_id': work['task_id'], 'route': 'generation',
            'features': ['semantic-instruction-edit', 'instruction-edit'],
            'sources': [
                {'id': 'brief', 'path': 'brief.md', 'role': 'design', 'disposition': 'applied',
                    'locator': 'whole', 'reason': 'The synthetic authored commission supplies the preservation scope.'},
                {'id': 'model-card', 'path': 'author-notes.json', 'role': 'design', 'disposition': 'applied',
                    'locator': 'whole', 'reason': 'The source identifier does not make author notes generated target guidance.'},
                {'id': 'scene', 'path': 'scene.png', 'role': 'accepted-source', 'disposition': 'applied',
                    'locator': 'whole', 'reason': 'The synthetic scene supplies the camera framing.'},
                {'id': 'design', 'path': 'design.png', 'role': 'reference-images', 'disposition': 'applied',
                    'locator': 'whole', 'reason': 'The synthetic construction image supplies the vase geometry.'}],
            'delivery': {'path': 'prompt.txt', 'translation_notes': 'Retain the exact authored external instruction.'},
            'criteria': [{'id': 'wall', 'strength': 'hard', 'text': 'Inspect the requested wall color change.'},
                         {'id': 'geometry', 'strength': 'hard', 'text': 'Inspect the preserved vase geometry.'}],
            'world_views': [], 'semantic_edit': 'edit-plan.json', 'image_input': 'image-input.json'}
        self.request = 'Compare the explicitly selected external interface while preserving the supplied vase-scene edit and reference uses.'
        fixtures.current_request(self.root, self.request)
        fixtures.task(self.root, task, artifact='image', execution='external', focus='supporting-setting')
        for criterion in task['criteria']:
            criterion['evidence'] = 'image'
        task['direction'].update(purpose='Retain the authored edit and preservation scope across the interface choice.',
            basis=['brief'], decisions=[{
                'id': 'expression', 'basis': ['brief'],
                'expression': 'Preserve the existing scene and object geometry.',
                'realization': {'method': 'authored instruction', 'instructions': PROMPT,
                    'capability_source': None, 'limitations': ['Synthetic fixture only.']},
                'note': 'The synthetic commission fixes the framing.',
                'criteria': ['wall', 'geometry'], 'depends_on': [], 'deviations': []}])
        if not authority:
            task['authority'] = None
        elif missing_submit:
            declaration = c.load(self.root / task['authority'])
            declaration['grants'][0]['operations'].remove('submit')
            declaration['grants'][0]['submission_validation_modes'] = []
            write(self.root, task['authority'], declaration)
        write(self.root, 'task.json', task)
        self.task = task
        self.parent = workflow.prepare(self.root, 'task.json')
        self.run = self.parent['run']
        self.loaded = workflow.read_run(self.root, self.run)

    def draft(self):
        result = authoring_fixtures.authoring_inputs(self.root, None, 'edit', from_run=self.run,
                                                     focus='supporting-setting')
        self.assertEqual(result['unresolved'], [], result)
        return result['choices_file'], c.load(self.root / result['choices_file'])

    def test_repeat_external_request_keeps_exact_saved_input_and_independent_run(self):
        before = {path.relative_to(self.loaded.directory).as_posix(): path.read_bytes()
                  for path in self.loaded.directory.rglob('*') if path.is_file()}
        result = variation.derive(self.root, self.run, prepare=True)
        child = workflow.read_run(self.root, result['run'])
        self.assertNotEqual(result['run'], self.run)
        self.assertEqual(result['input_sha256'], self.parent['input_sha256'])
        self.assertEqual(child.artifacts['execution-plan.json']['request'],
                         self.loaded.artifacts['execution-plan.json']['request'])
        self.assertEqual(child.artifacts['execution-plan.json']['request_sha256'],
                         self.loaded.artifacts['execution-plan.json']['request_sha256'])
        self.assertEqual(child.prepared['route_reading'], self.loaded.prepared['route_reading'])
        self.assertEqual(child.prepared['parent']['kind'], 'repeat')
        self.assertFalse(result['authorization_inherited'])
        self.assertEqual(store.event_rows(self.root, result['run']), [])
        self.assertEqual(before, {path.relative_to(self.loaded.directory).as_posix(): path.read_bytes()
                                for path in self.loaded.directory.rglob('*') if path.is_file()})

    def test_external_repeat_uses_retained_request_and_images_after_live_sources_disappear(self):
        for name in ('prompt.txt', 'request.json', 'image-input.json', 'scene.png', 'design.png'):
            (self.root / name).unlink()
        result = variation.derive(self.root, self.run, prepare=True)
        child = workflow.read_run(self.root, result['run'])
        self.assertEqual(child.consumer['image_input'], self.loaded.consumer['image_input'])
        self.assertEqual(child.artifacts['execution-plan.json']['request_sha256'],
                         self.loaded.artifacts['execution-plan.json']['request_sha256'])
        for reference in child.consumer['image_input']['references']:
            self.assertEqual(child.evidence.read(reference['sha256']),
                             self.loaded.evidence.read(reference['sha256']))

    def test_repeat_renews_registered_host_identity_and_keeps_all_native_controls(self):
        import image_input
        import uuid
        target = {**self.plan['model']['target'], 'service': 'runware', 'operation': 'imageInference'}
        self.plan['model']['target'] = target
        write(self.root, 'model-evidence.json', {'synthetic': True, 'offered_target': target})
        self.plan['model']['evidence']['sha256'] = c.sha256_file(self.root / 'model-evidence.json')
        request = c.load(self.root / 'request.json')
        request['operation'] = target['operation']
        write(self.root, 'request.json', request)
        write(self.root, 'image-input.json', self.plan)
        parent = workflow.prepare(self.root, 'task.json')
        repeated = variation.derive(self.root, parent['run'], prepare=True)
        old = parent['execution_plan']['request']
        new = repeated['execution_plan']['request']
        self.assertNotEqual(new['taskUUID'], old['taskUUID'])
        self.assertEqual(uuid.UUID(new['taskUUID']).version, 4)
        self.assertEqual({key: value for key, value in old.items() if key != 'taskUUID'},
                         {key: value for key, value in new.items() if key != 'taskUUID'})
        loaded = workflow.read_run(self.root, repeated['run'])
        self.assertEqual(image_input.external_recovery(loaded.consumer['image_input'])['arguments'],
                         {'taskUUID': new['taskUUID']})
        self.assertEqual(store.event_rows(self.root, parent['run']), [])
        self.assertEqual(store.event_rows(self.root, repeated['run']), [])

    def test_public_from_run_constructs_current_decisions_without_editing_historical_publication(self):
        """Seal a separate synthetic earlier producer's task before registering it."""
        import production_compiler as compiler
        from pack_manager import generate_uuid7
        run = generate_uuid7()
        directory = self.root / 'production/runs' / run
        prepared = copy.deepcopy(self.loaded.prepared)
        prepared.pop('envelope_sha256')
        prepared['run'] = run
        old = prepared['task']['direction']['decisions'][0]
        old.pop('id')
        old.pop('realization')
        historical_task = c.encoded(prepared['task'])
        for dependency in prepared['dependencies']:
            if dependency['path'] == prepared['task_path']:
                dependency.update(sha256=c.digest(historical_task), size=len(historical_task))
        prepared['input_sha256'] = compiler.input_digest(prepared, self.loaded.consumer)
        prepared['envelope_sha256'] = c.content_id(prepared)
        files = {item['path']: c.read(self.loaded.directory / item['path']) for item in self.loaded.manifest['files']}
        plan = c.decode(files['execution-plan.json'])
        plan.update(run=run, input_sha256=prepared['input_sha256'])
        files.update({'prepared.json': c.encoded(prepared), 'execution-plan.json': c.encoded(plan),
                      'objects/' + c.digest(historical_task): historical_task})
        manifest = {'complete': True, 'files': []}
        for name, raw in files.items():
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            manifest['files'].append({'path': name, 'sha256': c.digest(raw), 'size': len(raw)})
        (directory / 'manifest.json').write_bytes(c.encoded(manifest))
        store.register_run(self.root, run, prepared, directory)
        before = {path.relative_to(directory).as_posix(): path.read_bytes() for path in directory.rglob('*') if path.is_file()}
        self.assertNotIn('realization', workflow.read_run(self.root, run).prepared['task']['direction']['decisions'][0])
        result = authoring_fixtures.run_entrypoint([sys.executable,
            str(Path(__file__).with_name('production_workflow.py')), 'draft-inputs', '--root', str(self.root),
            '--from-run', run, '--operation', 'amend', '--out-dir', 'work/restored', '--view', 'full'], cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        choices = inputs.read_choices(c.load(self.root / report['choices_file']),
                                     file=report['choices_file'], root=self.root)
        decision = choices['authoring']['task']['direction']['decisions'][0]
        self.assertEqual(decision['id'], 'decision-1')
        self.assertEqual({key: decision[key] for key in old}, old)
        for key in ('method', 'instructions'):
            self.assertIsNone(decision['realization'][key])
            self.assertIn('authoring.task.direction.decisions.0.realization.' + key,
                          {item['field'] for item in report['unresolved']})
        inspection = inputs.inspect_inputs(self.root, choices_path=report['choices_file'])
        self.assertNotIn('INPUT_CONSISTENCY_ERROR', {item.get('code') for item in inspection.get('diagnostics', [])})
        self.assertEqual(before, {path.relative_to(directory).as_posix(): path.read_bytes()
                                 for path in directory.rglob('*') if path.is_file()})

    def _iteration_answer(self, path, run):
        answer = c.load(self.root / path)
        answer['reason'] = 'Explicit synthetic instruction for this saved trial; not user consent.'
        held = store.read_authority(self.root, workflow.read_run(self.root, run).prepared['task']['task_id'])
        for assessment in answer['stop_assessments']:
            assessment.update(clear=True, evidence='Explicit synthetic current condition evidence.')
        if 'approval' in answer:
            answer['approval'] = {'actor': fixtures.ACTOR, 'mode': 'direct', 'evidence': held.document['evidence']}
        else:
            answer['request_decision']['principal_approval'] = held.document['evidence']
        fixtures.assess_rendition(answer['request_decision']['rendition_review'])
        write(self.root, path, answer)

    def _iterate_cli(self, directory, *arguments):
        result = authoring_fixtures.run_entrypoint([sys.executable,
            str(Path(__file__).with_name('production_workflow.py')), 'iterate', '--root', str(self.root),
            '--from', self.run, '--out-dir', directory, *arguments, '--view', 'full'], cwd=self.root)
        self.assertIn(result.returncode, (0, 2, 3), result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_iteration_reuses_one_run_and_claim_through_answer_handoff_and_actual_receipt(self):
        from semantic_edit_plan_smoke_test import png
        opened = self._iterate_cli('work/retry')
        self.assertEqual(opened['state'], 'execution-decision-required')
        child = opened['run']
        self.assertIn('form_guidance', opened)
        self.assertEqual(len(store.runs(self.root)), 2)
        self._iteration_answer(opened['answer_file'], child)
        handoff = self._iterate_cli('work/retry')
        self.assertEqual(handoff['state'], 'host-call-required')
        self.assertEqual(handoff['host_request']['request'], self.loaded.artifacts['execution-plan.json']['request'])
        after_claim = store.event_rows(self.root, child)
        pending = self._iterate_cli('work/retry')
        self.assertEqual(pending['state'], 'host-result-required')
        self.assertNotIn('host_request', pending)
        self.assertEqual(store.event_rows(self.root, child), after_claim)
        write(self.root, 'received.png', png((30, 60, 90)))
        write(self.root, 'received.json', {'synthetic': True, 'status': 'complete'})
        write(self.root, pending['answer_file'], {'response_file': 'received.json', 'artifacts': ['received.png'],
            'image_pointers': [], 'final': True, 'reason': 'Synthetic final image response.'})
        received = self._iterate_cli('work/retry')
        self.assertEqual(received['state'], 'result-received')
        self.assertEqual(len(received['receipt']['candidates']), 1)
        completed = store.event_rows(self.root, child)
        again = self._iterate_cli('work/retry')
        self.assertEqual(again['state'], 'result-received')
        self.assertEqual(store.event_rows(self.root, child), completed)
        self.assertEqual(len(store.runs(self.root)), 2)
        self.assertEqual(len([row for row in completed if row['event'] == 'external-claim']), 1)

    def test_iteration_without_current_authority_returns_the_unanswered_declaration(self):
        self.root = self.base / 'without-authority'
        self.prepare_source(authority=False)
        self.assertIsNone(store.read_authority(self.root, self.task['task_id'], required=False))
        opened = self._iterate_cli('work/first-authority')
        self.assertEqual(opened['state'], 'authority-required', opened)
        self.assertEqual(opened['draft_state'], 'unapproved')
        self.assertIsNotNone(opened['run'])
        self.assertEqual(opened['next_action']['command'], 'iterate')
        answer = c.load(self.root / opened['answer_file'])
        self.assertIsNone(answer['issuer'])
        self.assertIsNone(answer['evidence']['path'])
        self.assertIsNone(store.read_authority(self.root, self.task['task_id'], required=False))
        self.assertEqual(store.event_rows(self.root, opened['run']), [])

    def test_iteration_rebinds_unchanged_answers_after_unrelated_authority_addition(self):
        self.root = self.base / 'missing-submit'
        self.prepare_source(missing_submit=True)
        opened = self._iterate_cli('work/authority-refresh')
        self.assertEqual(opened['state'], 'execution-decision-required', opened)
        self._iteration_answer(opened['answer_file'], opened['run'])
        authored_bytes = (self.root / opened['answer_file']).read_bytes()
        state_path = self.root / opened['iteration_file']
        old_binding = c.load(state_path)['answers']['execution']['binding']
        self.assertIn('submit', old_binding['missing_operations'])
        held = store.read_authority(self.root, self.task['task_id'])
        declaration = copy.deepcopy(held.document)
        extra = copy.deepcopy(declaration['grants'][0])
        extra.update(id='unrelated-edit-grant', operations=['edit'], targets=['delivery'])
        declaration['grants'].append(extra)
        write(self.root, 'unrelated-authority.json', declaration)
        store.import_authority(self.root, 'unrelated-authority.json', expected=held.event['sha256'])
        current = store.read_authority(self.root, self.task['task_id']).event['sha256']
        self.assertNotEqual(current, old_binding['authority'])
        resumed = self._iterate_cli('work/authority-refresh')
        self.assertEqual(resumed['state'], 'host-call-required', resumed)
        record = c.load(state_path)['answers']['execution']
        self.assertEqual(record['file'], opened['answer_file'])
        self.assertEqual((self.root / record['file']).read_bytes(), authored_bytes)
        self.assertEqual(record['binding']['authority'], current)
        self.assertEqual({key: value for key, value in record['binding'].items() if key != 'authority'},
                         {key: value for key, value in old_binding.items() if key != 'authority'})
        self.assertEqual(len([row for row in store.event_rows(self.root, opened['run'])
                              if row['event'] == 'external-claim']), 1)

    def test_iteration_recovers_its_committed_authority_import_with_the_original_answer(self):
        self.root = self.base / 'authority-interrupted'
        self.prepare_source(missing_submit=True)
        opened = self._iterate_cli('work/authority-import')
        self._iteration_answer(opened['answer_file'], opened['run'])
        authored_bytes = (self.root / opened['answer_file']).read_bytes()
        original = c.atomic

        def interrupted(path, *args, **kwargs):
            if path.name == 'authority.json' and 'execution-records' in path.parts:
                raise OSError('Synthetic interruption after committed authority import.')
            return original(path, *args, **kwargs)

        with patch.object(c, 'atomic', side_effect=interrupted):
            failed = self._iterate_cli('work/authority-import')
        self.assertFalse(failed['ok'])
        self.assertEqual(store.event_rows(self.root, opened['run']), [])
        resumed = self._iterate_cli('work/authority-import')
        self.assertEqual(resumed['state'], 'host-call-required', resumed)
        self.assertEqual((self.root / opened['answer_file']).read_bytes(), authored_bytes)
        again = self._iterate_cli('work/authority-import')
        self.assertEqual(again['state'], 'host-result-required')
        self.assertEqual(len([row for row in store.event_rows(self.root, opened['run'])
                              if row['event'] == 'external-claim']), 1)

    def test_iteration_literal_edit_reuses_applicable_current_scope_for_the_one_changed_prompt(self):
        opened = self._iterate_cli('work/word-edit', '--replace-text', 'wall color', 'wall hue',
                                  '--reason', 'Use the requested synthetic wording.')
        self.assertEqual(opened['state'], 'execution-decision-required', opened)
        path = opened['choices_file']
        choices = c.load(self.root / path)
        self.assertEqual((self.root / choices['authoring']['delivery']['file']).read_text(encoding='utf-8'),
                         PROMPT.replace('wall color', 'wall hue'))
        self.assertEqual(len(store.runs(self.root)), 2)
        continued = self._iterate_cli('work/word-edit')
        self.assertEqual(continued['state'], 'execution-decision-required', continued)
        child = workflow.read_run(self.root, continued['run'])
        self.assertEqual(child.artifacts['execution-plan.json']['request']['prompt'],
                         PROMPT_FINAL.replace('wall color', 'wall hue'))
        self.assertEqual(child.prepared['task']['criteria'], self.task['criteria'])
        self.assertEqual(store.event_rows(self.root, child.prepared['run']), [])

    def test_iteration_prepares_selected_editable_choices_in_the_same_saved_branch(self):
        from semantic_edit_plan_smoke_test import png
        path, choices = self.draft()
        prompt = self.root / choices['authoring']['delivery']['file']
        prompt.write_bytes(PROMPT.replace('wall color', 'wall hue').encode('utf-8'))
        result = self._iterate_cli('work/chosen-trial', '--choices', path)
        self.assertEqual(result['state'], 'execution-decision-required', result)
        child = workflow.read_run(self.root, result['run'])
        self.assertEqual(child.prepared['parent']['run'], self.run)
        self.assertEqual(child.artifacts['execution-plan.json']['request']['prompt'],
                         PROMPT_FINAL.replace('wall color', 'wall hue'))
        self.assertEqual(store.event_rows(self.root, child.prepared['run']), [])
        self._iteration_answer(result['answer_file'], result['run'])
        handoff = self._iterate_cli('work/chosen-trial')
        self.assertEqual(handoff['state'], 'host-call-required', handoff)
        self.assertEqual(handoff['host_request']['request']['prompt'],
                         PROMPT_FINAL.replace('wall color', 'wall hue'))
        write(self.root, 'chosen-result.png', png((90, 60, 30)))
        write(self.root, 'chosen-response.json', {'synthetic': True, 'state': 'complete'})
        write(self.root, 'chosen-receipt.json', {'response_file': 'chosen-response.json',
            'artifacts': ['chosen-result.png'], 'image_pointers': [], 'final': True,
            'reason': 'The synthetic edited trial returned its actual saved image.'})
        received = self._iterate_cli('work/chosen-trial', '--receipt-file', 'chosen-receipt.json')
        self.assertEqual(received['state'], 'result-received', received)
        self.assertTrue(received['receipt']['execution_completed'])
        self.assertEqual(len(received['receipt']['candidates']), 1)
        events = store.event_rows(self.root, result['run'])
        repeated = self._iterate_cli('work/chosen-trial', '--receipt-file', 'chosen-receipt.json')
        self.assertEqual(repeated['receipt']['candidates'], received['receipt']['candidates'])
        self.assertEqual(store.event_rows(self.root, result['run']), events)

    def test_iteration_fresh_context_reads_current_changed_input_before_preparation(self):
        opened = self._iterate_cli('work/fresh-edit', '--replace-text', 'wall color', 'wall hue',
                                  '--reason', 'Explicit synthetic wording after a handoff.', '--fresh-context')
        self.assertEqual(opened['state'], 'inputs-required', opened)
        self.assertIsNone(opened['run'])
        self.assertEqual(len(store.runs(self.root)), 1)
        action = opened['reading_action']['argv']
        self.assertIn('--reading-context', action)
        self.assertNotIn('--fresh-context', action)
        self.assertEqual(action[action.index('--reading-context') + 1], opened['reading_context']['id'])
        read = authoring_fixtures.run_entrypoint(action, cwd=self.root)
        self.assertEqual(read.returncode, 0, read.stdout + read.stderr)
        continued = self._iterate_cli('work/fresh-edit', '--reading-context', opened['reading_context']['id'])
        self.assertEqual(continued['state'], 'execution-decision-required', continued)
        self.assertEqual(len(store.runs(self.root)), 2)

    def test_iteration_recovers_published_run_after_local_state_write_interruption(self):
        import production_iteration as iteration
        original = iteration._save

        def interrupted(path, state):
            if state['prepared']:
                raise OSError('Synthetic interruption after prepared run publication.')
            return original(path, state)

        with patch.object(iteration, '_save', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'Synthetic interruption'):
                iteration.iterate(self.root, self.run, 'work/interrupted')
        reserved = c.load(self.root / 'work/interrupted/iteration.json')['run']
        self.assertEqual(len(store.runs(self.root)), 2)
        resumed = self._iterate_cli('work/interrupted')
        self.assertEqual(resumed['run'], reserved)
        self.assertEqual(resumed['state'], 'execution-decision-required')
        self.assertEqual(len(store.runs(self.root)), 2)

    def choose(self, choices, *, model=None, operation=None):
        selected = choices['target']['model']
        selected['requested'] = 'Explicit alternate synthetic external interface'
        if model is not None:
            selected['target']['model_identifier'] = model
        if operation is not None:
            selected['target']['operation'] = operation
        write(self.root, 'alternate-model-evidence.json', {'synthetic': True,
            'offered_target': selected['target'],
            'statement': 'This fixture explicitly declares the same native fields and references for the selected target.'})
        selected['evidence'] = {'path': 'alternate-model-evidence.json', 'locator': 'whole synthetic interface declaration'}

    def test_saved_external_target_switch_preserves_authored_sources_criteria_and_upload_evidence(self):
        parent_files = {path.relative_to(self.loaded.directory).as_posix(): path.read_bytes()
            for path in self.loaded.directory.rglob('*') if path.is_file()}
        choices_path, choices = self.draft()
        basis_path = Path(choices_path).parent / 'work-basis.json'
        inherited_basis = c.load(self.root / basis_path)
        self.choose(choices, model='vendor:example-editor@2')
        write(self.root, choices_path, choices)
        result = variation.retarget(self.root, self.run, choices=choices_path,
            reason='Synthetic explicit comparison of external model editions.', prepare=True)
        child = workflow.read_run(self.root, result['run'])
        request = child.artifacts['execution-plan.json']['request']
        self.assertEqual(request['model'], 'vendor:example-editor@2')
        self.assertEqual(request['operation'], TARGET['operation'])
        self.assertEqual(request['prompt'], PROMPT_FINAL)
        self.assertEqual(request['images'], ['synthetic-scene', 'synthetic-design'])
        self.assertEqual(child.prepared['task']['criteria'], self.task['criteria'])
        expected_direction = copy.deepcopy(self.loaded.prepared['task']['direction'])
        request_id = 'request:' + c.digest(self.request.encode('utf-8'))
        expected_direction['basis'].append(request_id)
        self.assertEqual(child.prepared['task']['direction'], expected_direction)
        request_source = next(row for row in child.prepared['task']['sources'] if row['id'] == request_id)
        self.assertEqual((self.root / request_source['path']).read_text(encoding='utf-8'),
                         self.request)
        self.assertEqual(child.prepared['authority']['grants'], self.loaded.prepared['authority']['grants'])
        old_references = self.loaded.consumer['image_input']['references']
        references = child.consumer['image_input']['references']
        self.assertEqual(len(references), len(old_references))
        for reference, original in zip(references, old_references, strict=True):
            self.assertEqual({key: value for key, value in reference.items() if key != 'file'},
                             {key: value for key, value in original.items() if key != 'file'})
            self.assertNotEqual(reference['file'], original['file'])
            source = self.loaded.evidence.read(original['sha256'])
            self.assertEqual((self.root / reference['file']).read_bytes(), source)
            self.assertEqual(child.evidence.read(reference['sha256']), source)
        old_fields = self.loaded.consumer['image_input']['external_request']['reference_fields']
        fields = child.consumer['image_input']['external_request']['reference_fields']
        self.assertEqual(len(fields), len(old_fields))
        for field, original in zip(fields, old_fields, strict=True):
            self.assertEqual({key: value for key, value in field.items() if key != 'evidence'},
                             {key: value for key, value in original.items() if key != 'evidence'})
            evidence, old_evidence = field['evidence'], original['evidence']
            self.assertEqual({key: value for key, value in evidence.items() if key != 'path'},
                             {key: value for key, value in old_evidence.items() if key != 'path'})
            self.assertNotEqual(evidence['path'], old_evidence['path'])
            upload = self.loaded.evidence.read(old_evidence['sha256'])
            self.assertEqual((self.root / evidence['path']).read_bytes(), upload)
            self.assertEqual(child.evidence.read(evidence['sha256']), upload)
        self.assertEqual(child.consumer['semantic_edit']['edit'], self.loaded.consumer['semantic_edit']['edit'])
        dependency = next(row for row in child.prepared['dependencies'] if row['path'] == basis_path.as_posix())
        captured_basis = c.decode(child.evidence.read(dependency['sha256']))
        self.assertEqual(captured_basis['sources']['model-card'], inherited_basis['sources']['model-card'])
        self.assertEqual(captured_basis['applications'], inherited_basis['applications'])
        sources = {row['id']: row for row in child.prepared['task']['sources']}
        notes = c.load(self.root / sources['model-card']['path'])
        self.assertEqual(notes, {'author_note': 'Keep this original artistic choice.',
            'mentioned_model': TARGET['model_identifier']})
        self.assertEqual(authoring_work.source_value(captured_basis['sources']['model-card']), notes)
        lineage = child.prepared['parent']
        self.assertEqual((lineage['kind'], lineage['run']), ('retarget', self.run))
        self.assertEqual(lineage['input_sha256'], self.loaded.prepared['input_sha256'])
        self.assertEqual(lineage['request_sha256'], self.loaded.artifacts['execution-plan.json']['request_sha256'])
        self.assertFalse(result['authorization_inherited'])
        self.assertFalse(result['external_effect'])
        self.assertEqual(store.event_rows(self.root, self.run), [])
        self.assertEqual(store.event_rows(self.root, result['run']), [])
        self.assertEqual(parent_files, {path.relative_to(self.loaded.directory).as_posix(): path.read_bytes()
            for path in self.loaded.directory.rglob('*') if path.is_file()})
        self.assertEqual(c.load(self.root / 'request.json')['model'], TARGET['model_identifier'])
        self.assertEqual(c.load(self.root / 'image-input.json')['model'], self.plan['model'])

    def test_external_operation_is_part_of_the_target(self):
        choices_path, choices = self.draft()
        self.choose(choices, operation='instruction-edit')
        write(self.root, choices_path, choices)
        result = variation.retarget(self.root, self.run, choices=choices_path,
            reason='Synthetic explicit operation change on the same external model.', prepare=True)
        child = workflow.read_run(self.root, result['run'])
        self.assertEqual(child.artifacts['execution-plan.json']['request']['operation'], 'instruction-edit')
        self.assertEqual(child.prepared['parent']['changes'][0]['field'], 'target')
        self.assertEqual(child.prepared['parent']['changes'][0]['after']['operation'], 'instruction-edit')
        self.assertEqual(store.event_rows(self.root, result['run']), [])

    def test_same_external_target_has_no_retarget_transition(self):
        choices_path, _ = self.draft()
        with self.assertRaises(ProductionError) as caught:
            variation.retarget(self.root, self.run, choices=choices_path,
                reason='Synthetic unchanged target check.', prepare=True)
        self.assertEqual(caught.exception.diagnostic.code, 'RETARGET_NO_OP')
        self.assertEqual(len(store.runs(self.root)), 1)
        self.assertEqual(store.event_rows(self.root, self.run), [])

    def test_external_saved_prompt_read_keeps_input_contracts_and_expands_for_changes(self):
        opened = variation.draft_prompt(self.root, self.run, 'work/scope/next.txt', reading_options={})
        path = opened['choices_file']
        original = c.load(self.root / path)

        def selected(choices):
            write(self.root, path, choices)
            scope, task = reading_scope.from_choices(self.root, path)
            manifest = execution_routes.resolve(task['route'], task['features'], execution='external',
                                                authoring_scope=scope)
            return scope, {row['document_id']: row for row in manifest['reads']}

        scope, docs = selected(original)
        self.assertEqual(scope['profiles'], ['amend-rendition'])
        self.assertEqual(scope['observed_changes'], [])
        self.assertNotIn('references/runtime/production-authoring', docs)
        self.assertEqual([row['section_id'] for row in docs['references/runtime/authoring-work']['sections']],
                         ['complete-the-received-input', 'write-visual-instructions', 'write-the-revised-image'])
        self.assertIn('references/prompt-knowledge-boundary', docs)
        self.assertIn('references/runtime/production-external-inputs', docs)
        self.assertIn('references/runtime/semantic-instruction-edit', docs)
        self.assertIn('references/adapters/instruction-edit', docs)
        self.assertEqual(route_reading._knowledge_requirements({'authoring_scope': scope}),
                         {'writing': True, 'model': True})

        changes = (
            ('controls', lambda choices: choices['external']['image_input']['external_request'].__setitem__('count', 2)),
            ('references', lambda choices: choices['external']['image_input']['references'][0]['use_for'].append('style')),
            ('target', lambda choices: choices['target']['model']['target'].__setitem__('model_identifier', 'vendor:other@2')),
        )
        for owner, change in changes:
            with self.subTest(owner=owner):
                edited = copy.deepcopy(original)
                change(edited)
                changed_scope, changed_docs = selected(edited)
                self.assertNotEqual(changed_scope['profiles'], ['amend-rendition'])
                self.assertIn('references/runtime/production-authoring', changed_docs)
                if owner == 'target':
                    self.assertIn('target-change', changed_scope['conditions'])

        # Missing source evidence must not be mistaken for a fixed owner.
        missing = copy.deepcopy(original)
        missing['external']['image_input']['references'][0]['file'] = 'missing-reference.png'
        missing_scope, missing_docs = selected(missing)
        self.assertNotEqual(missing_scope['profiles'], ['amend-rendition'])
        self.assertIn('references/runtime/production-authoring', missing_docs)

    def test_catalog_external_saved_prompt_compares_the_saved_catalog_selection(self):
        from catalog_retrieval.runtime import using_pack_runtime
        from pack_manager import default_settings, initialize_pack, write_lock

        # Prepare an actual catalog-backed external run without submitting it.
        model = copy.deepcopy(next(entry.record for entry in load_pack_catalog().entries
                     if entry.kind == 'model' and entry.record['id'] == 'gpt-image-2.5-flare'))
        model.update(id='synthetic-external-runtime-model', label='Synthetic isolated catalog model', aliases=[])
        runtime = fixtures.scratch_home_dir(self.base / 'selected-runtime')
        pack = runtime / 'model-pack'
        manifest = initialize_pack(pack, name='Synthetic external variant runtime')
        (pack / 'records/models.json').write_bytes(c.encoded({'kind': 'model', 'records': [model]}))
        manifest['content']['resource_globs'] = ['resources/**/*']
        (pack / 'pack.json').write_bytes(c.encoded(manifest))
        for row in model['offerings']:
            resource = pack / row['schema_snapshot']
            resource.parent.mkdir(parents=True, exist_ok=True)
            schema = c.load(Path(__file__).resolve().parents[1] / 'packs/commons' / row['schema_snapshot'])
            schema['model_id'] = model['id']
            resource.write_bytes(c.encoded(schema))
        write_lock(pack)
        state = c.load(runtime / 'pack-state.json')
        state['enabled_packs'].append(manifest['pack_id'])
        (runtime / 'pack-state.json').write_bytes(c.encoded(state))
        settings = default_settings(state_file=runtime / 'pack-state.json',
            cache_dir=runtime / 'cache', managed_root=runtime / 'packs', extra_roots=[pack])
        offering = next(row for row in model['offerings'] if row['service'] == 'runware')
        plan = c.load(self.root / 'image-input.json')
        write(self.root, 'catalog-evidence.json', model)
        plan['model'] = {'requested': model['id'], 'catalog_status': 'defined',
            'catalog_model': model['id'], 'prompt_input': copy.deepcopy(model['prompt_input']),
            'target': {'service': 'runware', 'model_identifier': offering['model_identifier'],
                       'operation': 'imageInference'},
            'evidence': {'path': 'catalog-evidence.json', 'sha256': c.sha256_file(self.root / 'catalog-evidence.json'),
                         'locator': 'whole catalog record'}}
        plan['external_request']['prompt_field'] = ['positivePrompt']
        # This fixture claims the catalog offering, including its native count field.
        plan['external_request']['count_field'] = ['numberResults']
        write(self.root, 'image-input.json', plan)
        request = c.load(self.root / 'request.json')
        request.update(model=offering['model_identifier'], operation='imageInference',
                       positivePrompt=request.pop('prompt'),
                       numberResults=plan['external_request']['count'])
        write(self.root, 'request.json', request)
        with using_pack_runtime(settings):
            parent = workflow.prepare(self.root, 'task.json')
            opened = variation.draft_prompt(self.root, parent['run'], 'work/catalog/next.txt',
                reading_options={}, settings=settings)
        path = opened['choices_file']

        # The returned continuation retains that selection in a fresh process,
        # even when its ambient home enables only the shipped default packs.
        cold_home = fixtures.scratch_home_dir(self.base / 'cold-home')
        inspected = subprocess.run(opened['next_action']['argv'], cwd=self.root,
            env={**os.environ, 'CPB_HOME': str(cold_home), 'PYTHONDONTWRITEBYTECODE': '1'},
            capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(inspected.returncode, 0, inspected.stdout[-3000:] + inspected.stderr)
        self.assertFalse([row for row in json.loads(inspected.stdout)['diagnostics']
                          if row.get('field') == 'target'], inspected.stdout[-5000:])

        scope, task, original = reading_scope.from_choices(self.root, path, include_choices=True)
        context = c.load(self.root / Path(path).parent / 'context.json')
        basis = c.load(self.root / Path(path).parent / 'work-basis.json')
        self.assertEqual(context['derived_from']['source_run']['target_identity']['model'],
                         offering['model_identifier'])
        self.assertEqual(basis['baseline']['target']['model'], model['id'])
        self.assertNotEqual(model['id'], offering['model_identifier'])
        self.assertNotIn('target-change', scope['conditions'])
        self.assertEqual(scope['profiles'], ['amend-rendition'])
        manifest = execution_routes.resolve(task['route'], task['features'], execution='external', authoring_scope=scope)
        self.assertNotIn('references/runtime/production-authoring', {row['document_id'] for row in manifest['reads']})

        # Cold continuation reads the same persisted baseline, not process state.
        code = ('import json,sys; from pathlib import Path; import production_reading_scope as s; '
                'print(json.dumps(s.from_choices(Path(sys.argv[1]),sys.argv[2])[0]))')
        fresh = subprocess.run([sys.executable, '-c', code, str(self.root), path], cwd=self.root,
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': str(Path(__file__).parent)},
            capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertEqual(json.loads(fresh.stdout), scope)

        for field, value in (('model', 'gpt-image-2.5-sunburst'), ('service', 'different-service'),
                             ('operation', 'different-operation'), ('execution_mode', 'reference-guided')):
            with self.subTest(field=field):
                changed = copy.deepcopy(original)
                changed['target'][field] = value
                write(self.root, path, changed)
                selected, selected_task = reading_scope.from_choices(self.root, path)
                if field in {'model', 'service'}:
                    self.assertIn('retarget', selected['profiles'])
                    self.assertIn('target-change', selected['conditions'])
                else:
                    self.assertIn('amend-execution', selected['profiles'])
                    self.assertIn('execution', selected['observed_changes'])
                    self.assertNotIn('retarget', selected['profiles'])
                    self.assertNotIn('target-change', selected['conditions'])
                broad = execution_routes.resolve(selected_task['route'], selected_task['features'],
                                                 execution='external', authoring_scope=selected)
                self.assertIn('references/runtime/production-authoring', {row['document_id'] for row in broad['reads']})

        # A real native operation mapping edit is a target change even if the
        # chosen catalog model and offering are unchanged.
        changed = copy.deepcopy(original)
        changed['external']['image_input']['external_request']['operation_field'] = None
        write(self.root, path, changed)
        selected, _ = reading_scope.from_choices(self.root, path)
        self.assertIn('target', selected['observed_changes'])
        self.assertIn('retarget', selected['profiles'])

        # An unreadable old selection or a different saved offering retains
        # target knowledge. A native operation value has its execution owner.
        unreadable = copy.deepcopy(basis)
        unreadable['baseline']['target'] = {'kind': 'acquired', 'model_file': 'missing-model.json',
                                             'service': 'runware'}
        self.assertIn('target-change', reading_scope.selection(self.root, original, task,
            basis=unreadable, context=context)['conditions'])
        contradictory = copy.deepcopy(context)
        contradictory['derived_from']['source_run']['target_identity']['operation'] = 'different-operation'
        self.assertNotIn('target-change', reading_scope.selection(self.root, original, task,
            basis=basis, context=contradictory)['conditions'])
        contradictory['derived_from']['source_run']['target_identity']['service'] = 'different-service'
        self.assertIn('target-change', reading_scope.selection(self.root, original, task,
            basis=basis, context=contradictory)['conditions'])
        self.assertEqual(store.event_rows(self.root, parent['run']), [])

    def test_external_prompt_draft_reopens_retained_bytes_and_prepares_the_current_edit(self):
        # The saved run, not a subsequently edited live source, owns the baseline.
        (self.root / 'prompt.txt').write_text('Changed live source; not the saved request.', encoding='utf-8')
        destination = 'work/prompt-edit/next.txt'
        opened = variation.draft_prompt(self.root, self.run, destination, reading_options={},
                                        reason='Revise the synthetic wording.')
        path = opened['choices_file']
        choices = c.load(self.root / path)
        self.assertEqual((self.root / destination).read_text(encoding='utf-8'), PROMPT)
        self.assertEqual(opened['prompt_source'], PROMPT)
        self.assertEqual(choices['authoring']['delivery']['file'], destination)
        self.assertNotIn('content', choices['authoring']['delivery'])
        self.assertEqual(choices['authoring']['task']['criteria'], self.task['criteria'])
        self.assertEqual(choices['target']['model']['target'], TARGET)
        self.assertFalse(opened['formal_run_created'])
        self.assertFalse(opened['external_effect'])
        self.assertIn(path, opened['preview_action']['argv'])
        with self.assertRaises(FileExistsError):
            variation.draft_prompt(self.root, self.run, destination, reading_options={})

        revised = PROMPT.replace('wall color', 'wall hue')
        (self.root / destination).write_bytes(revised.encode('utf-8'))
        def read_fresh():
            read = subprocess.run([sys.executable, str(Path(__file__).with_name('execution_routes.py')), 'read',
                '--root', str(self.root), '--choices', path, '--fresh-context', '--all', '--bind-choices',
                '--view', 'text', '--page-bytes', '1000000'], cwd=self.root,
                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True,
                encoding='utf-8', timeout=60)
            self.assertEqual(read.returncode, 0, read.stdout[-3000:] + read.stderr)
        def check_current():
            return subprocess.run([*opened['preview_action']['argv'], '--view', 'full'], cwd=self.root,
                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True,
                encoding='utf-8', timeout=60)
        read_fresh()
        self.assertIsNotNone(c.load(self.root / path)['reading']['reading_key'])
        early = check_current()
        self.assertEqual(early.returncode, 2, early.stdout[-3000:] + early.stderr)
        diagnostic = next(item for item in json.loads(early.stdout)['diagnostics']
                          if item.get('code') == 'TARGET_GUIDANCE_REQUIRED')
        action = diagnostic['next_action']
        self.assertEqual((action['operation'], action['stage']), ('stage-inputs', 'prepare'))
        stage = subprocess.run(action['argv'], cwd=self.root,
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True,
            encoding='utf-8', timeout=60)
        self.assertEqual(stage.returncode, 0, stage.stdout[-3000:] + stage.stderr)
        read_fresh()
        check = check_current()
        self.assertEqual(check.returncode, 0, check.stdout[-5000:] + check.stderr)
        self.assertTrue(json.loads(check.stdout)['ok'])
        child_result = workflow.prepare(self.root, choices=path)
        child = workflow.read_run(self.root, child_result['run'])
        request = child.artifacts['execution-plan.json']['request']
        self.assertEqual(request['prompt'], PROMPT_FINAL.replace('wall color', 'wall hue'))
        self.assertEqual({key: value for key, value in request.items() if key != 'prompt'},
                         {key: value for key, value in self.loaded.artifacts['execution-plan.json']['request'].items()
                          if key != 'prompt'})
        self.assertEqual(request['model'], TARGET['model_identifier'])
        self.assertEqual(request['images'], ['synthetic-scene', 'synthetic-design'])
        self.assertEqual(child.prepared['task']['criteria'], self.task['criteria'])
        self.assertEqual(store.event_rows(self.root, self.run), [])
        self.assertEqual(store.event_rows(self.root, child_result['run']), [])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main(verbosity=2)
