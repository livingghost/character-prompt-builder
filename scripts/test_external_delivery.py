"""Saved external media delivery, with synthetic local files and no host calls."""
from __future__ import annotations
import production_workflow as production_workflow_cli
import production_fixtures as authoring_fixtures

import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import execution_contract as c
import image_input
import production_external_inputs as authored
import production_fixtures as fixtures
import production_case_fixtures as cases
from catalog_retrieval.runtime import configure_pack_runtime
from input_evidence import InputEvidence
from semantic_edit_plan_smoke_test import (PROMPT, PROMPT_FINAL, BOARD_REFERENCE_DIRECTION,
                                           png, setup_plan, sync_external_prompt, write)


def author_local_plan(root, plan):
    """Bind each fixture's native local paths to its own copied source files."""
    request = c.load(root / 'request.json')
    values = ['scene.png', str(root / 'design.png')]
    request['images'] = values
    request['independent_control'] = 'scene.png'
    for row, value in zip(plan['external_request']['reference_fields'], values, strict=True):
        row.pop('evidence', None)
        row.update(local_file=True, value=value)
    write(root, 'request.json', request)
    sync_external_prompt(root, plan, PROMPT + ' The literal label is scene.png.')
    write(root, 'image-input.json', plan)


class DeliveryFixture:
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='saved-external-delivery-')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / 'studio'
        self.directory = self.root / 'saved-run'
        self.enterContext(fixtures.scratch_home(self.base / 'home'))
        configure_pack_runtime(None)
        self.addCleanup(configure_pack_runtime, None)
        self.plan = setup_plan(self.root)

    def local_plan(self):
        author_local_plan(self.root, self.plan)

    def capture_binding(self, *, extra=()):
        captured = {}

        def read(path):
            raw = (self.root / path).read_bytes()
            captured[c.digest(raw)] = raw
            return raw

        binding = image_input.validate(self.plan, self.root, read=read)
        for raw in [*captured.values(), *extra]:
            c.object_store(self.directory, raw)
        return binding

    def delivery(self, binding):
        return image_input.external_delivery(binding, run_directory=self.directory,
            read_object=lambda key: c.object_read(self.directory, key))


class ExternalDeliveryTests(DeliveryFixture, unittest.TestCase):
    def test_declared_local_fields_use_saved_pixels_after_original_files_disappear(self):
        self.local_plan()
        binding = self.capture_binding()
        before = copy.deepcopy(binding)
        pixels = [(self.root / row['file']).read_bytes() for row in binding['references']]
        (self.root / 'scene.png').write_bytes(png((1, 2, 3)))
        (self.root / 'design.png').rename(self.root / 'moved-design.png')
        for name in ('request.json', 'prompt.txt', 'image-input.json', 'model-evidence.json'):
            (self.root / name).unlink()
        with patch('production_store.stable_bytes', side_effect=AssertionError('No live source read')):
            delivery = self.delivery(binding)
        self.assertEqual(binding, before)
        self.assertEqual(delivery['request']['prompt'], before['external_request']['request']['prompt'])
        self.assertEqual(delivery['request']['independent_control'], 'scene.png')
        self.assertEqual([Path(path).read_bytes() for path in delivery['request']['images']], pixels)
        self.assertEqual([row['file'] for row in delivery['references']], delivery['request']['images'])
        self.assertEqual([row['role'] for row in delivery['reference_bindings']], ['scene', 'geometry'])

    def test_saved_carrier_paths_are_canonical(self):
        self.local_plan()
        binding = self.capture_binding()
        delivery = self.delivery(binding)
        for item in delivery['media']:
            path = Path(item['path'])
            self.assertTrue(path.is_file())
            self.assertEqual(path, path.resolve())

    def test_provider_values_remain_opaque_even_when_spelled_as_a_source_filename(self):
        request = c.load(self.root / 'request.json')
        request['images'] = ['scene.png', 'https://example.invalid/design.png']
        for row, value in zip(self.plan['external_request']['reference_fields'], request['images'], strict=True):
            row['value'] = value
        write(self.root, 'request.json', request)
        binding = self.capture_binding()
        (self.root / 'scene.png').unlink()
        (self.root / 'design.png').unlink()
        delivery = self.delivery(binding)
        request['prompt'] = PROMPT_FINAL
        self.assertEqual(delivery['request'], request)
        self.assertTrue(all(Path(row['file']).is_file() for row in delivery['references']))

    def test_local_path_must_contain_the_selected_delivery_bytes(self):
        self.local_plan()
        self.plan['external_request']['reference_fields'][0]['value'] = 'design.png'
        request = c.load(self.root / 'request.json')
        request['images'][0] = 'design.png'
        write(self.root, 'request.json', request)
        with self.assertRaisesRegex(ValueError, 'local file differs from its selected delivery carrier'):
            image_input.validate(self.plan, self.root)

    def test_local_choice_derives_paths_and_redrafts_without_upload_evidence(self):
        choice = authored.draft(self.plan, c.load(self.root / 'request.json'))
        for row in choice['image_input']['references']:
            row['transport'] = {'local_file': True}
        files, report = authored.build(choice, {}, InputEvidence(self.root), self.root,
            'built', PROMPT.encode('utf-8'))
        plan = c.decode(files['image-input.json'])
        request = c.decode(files['external-request.json'])
        self.assertEqual(request['images'], ['scene.png', 'design.png'])
        fields = plan['external_request']['reference_fields']
        self.assertTrue(all(row['local_file'] is True and 'evidence' not in row for row in fields))
        redraft = authored.draft(plan, request)
        self.assertEqual(redraft['source_uploads'], [])
        self.assertEqual([row['transport'] for row in redraft['image_input']['references']],
            [{'local_file': True, 'field': ['images', index]} for index in range(2)])
        self.assertEqual(report['schema_validation']['mode'], 'bounded-probe')

    def test_reopening_redirects_source_owners_and_keeps_provider_values_and_text(self):
        request = c.load(self.root / 'request.json')
        request['images'][0] = 'scene.png'
        self.plan['external_request']['reference_fields'][0]['value'] = 'scene.png'
        request['independent_control'] = 'model-evidence.json'
        choice = authored.draft(self.plan, request, root=self.root)
        mapping = {name: 'retained/' + name for name in
            ('scene.png', 'design.png', 'model-evidence.json', 'upload-evidence.json')}
        moved = authored.relocate_sources(choice, mapping)
        self.assertEqual(moved['request'], choice['request'])
        refs = moved['image_input']['references']
        self.assertEqual(refs[0]['file'], 'retained/scene.png')
        self.assertEqual(refs[0]['transport']['value'], 'scene.png')
        self.assertEqual(refs[0]['transport']['uploaded_file'], 'retained/scene.png')
        self.assertEqual(refs[0]['transport']['evidence']['path'], 'retained/upload-evidence.json')
        self.assertEqual(moved['image_input']['model']['evidence']['path'], 'retained/model-evidence.json')
        self.assertEqual(moved['source_uploads'], choice['source_uploads'])
        self.assertNotEqual(moved, choice)

    def test_saved_delivery_still_respects_the_acquired_native_schema(self):
        self.local_plan()
        schema = {'type': 'object', 'properties': {'images': {
            'const': ['scene.png', str(self.root / 'design.png')]}}}
        write(self.root, 'request-schema.json', schema)
        self.plan['external_request']['schema'] = {'path': 'request-schema.json',
            'sha256': c.sha256_file(self.root / 'request-schema.json'), 'pointer': []}
        binding = self.capture_binding()
        (self.root / 'request-schema.json').unlink()
        with self.assertRaisesRegex(ValueError, 'saved external delivery violates acquired schema'):
            self.delivery(binding)

    def test_board_delivery_keeps_one_saved_carrier_and_independent_panel_roles(self):
        import production_case_fixtures as cases
        import generation_references as refs
        cases.synthetic_catalog(self.base / 'runtime')
        self.plan = setup_plan(self.root)
        selected = [{'role': row['role'], 'source': {'kind': 'supplied-file',
            'reference_id': row['id'], 'resolved_path': str(self.root / row['file'])}}
            for row in self.plan['references']]
        prepared = refs.prepare_references(selected, model=cases.MODEL_ID,
            output_dir=self.base / 'carriers', max_side=96, transport_mode='single-board')
        write(self.root, 'references.json', prepared)
        self.plan['prepared_references'] = 'references.json'
        board = prepared['single_board']
        request = c.load(self.root / 'request.json')
        request['images'] = [board['resolved_path']]
        write(self.root, 'request.json', request)
        for row, reference, field in zip(self.plan['references'], prepared['selected_references'],
                                        self.plan['external_request']['reference_fields'], strict=True):
            row.update(use_for=reference['authority']['controls'],
                       do_not_transfer=reference['authority']['must_not_control'])
            field.pop('evidence')
            field.update(field=['images', 0], value=board['resolved_path'], local_file=True)
        sync_external_prompt(self.root, self.plan, BOARD_REFERENCE_DIRECTION)
        board_bytes = Path(board['resolved_path']).read_bytes()
        binding = self.capture_binding(extra=[board_bytes])
        Path(board['resolved_path']).unlink()
        (self.root / 'scene.png').unlink()
        (self.root / 'design.png').unlink()
        delivery = self.delivery(binding)
        self.assertEqual(len(delivery['media']), 1)
        self.assertEqual(Path(delivery['request']['images'][0]).read_bytes(), board_bytes)
        self.assertEqual([row['attachment_number'] for row in delivery['reference_bindings']], [1, 1])
        self.assertEqual([row['region_pixels'] for row in delivery['reference_bindings']],
                         [panel['box'] for panel in board['panels']])
        self.assertTrue(all(row['sha256'] != board['sha256'] for row in delivery['references']))


class ExternalExecutionDeliveryTests(DeliveryFixture, unittest.TestCase):
    """Use the public run lifecycle with independently received host evidence."""

    @staticmethod
    def build(base):
        import os
        import work_ledger
        from catalog_retrieval import runtime
        runtime.configure_pack_runtime(None)
        root = base / 'studio'
        plan = setup_plan(root)
        author_local_plan(root, plan)
        work = work_ledger.begin(root, 'Synthetic saved-media execution', ['prepare', 'review'])
        task = {'task_id': work['task_id'], 'route': 'generation',
            'features': ['semantic-instruction-edit', 'instruction-edit'],
            'sources': [{'id': 'scene', 'path': 'scene.png', 'role': 'accepted-source',
                'disposition': 'applied', 'locator': 'whole', 'reason': 'Synthetic scene.'},
                {'id': 'geometry', 'path': 'design.png', 'role': 'reference-images',
                 'disposition': 'applied', 'locator': 'whole', 'reason': 'Synthetic geometry.'}],
            'delivery': {'path': 'prompt.txt', 'translation_notes': 'Keep the exact synthetic instruction.'},
            'criteria': [{'id': 'wall', 'strength': 'hard', 'text': 'Inspect the wall edit.'},
                         {'id': 'geometry', 'strength': 'hard', 'text': 'Inspect preserved vase geometry.'}],
            'world_views': [], 'semantic_edit': 'edit-plan.json', 'image_input': 'image-input.json'}
        with patch.dict(os.environ, {'CPB_READS_LEDGER': str(root / 'work/reads.jsonl')}):
            fixtures.task(root, task, artifact='image', execution='external', focus='supporting-setting')
        for row in task['criteria']:
            row['evidence'] = 'image'
        write(root, 'task.json', task)
        return {'root': root, 'settings': runtime.selected_pack_settings()}, {'plan': plan}

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='saved-external-delivery-')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        case, metadata = cases.CaseTemplate.for_test(self, self.base, self.build, self._case_template)
        self.root = case['root']
        self.directory = self.root / 'saved-run'
        self.plan = metadata['plan']
        # Absolute native image arguments belong to this test's source copy.
        self.local_plan()

    def _claimed_run(self, count):
        import production_operations as workflow
        self.plan['external_request']['count'] = count
        request = c.load(self.root / 'request.json')
        request['count'] = count
        write(self.root, 'request.json', request)
        write(self.root, 'image-input.json', self.plan)
        run = workflow.prepare(self.root, 'task.json')['run']
        fixtures.handoff(self.root, run, 'synthetic-host', 'manual')
        token = fixtures.grant(self.root, run, workflow.external_intent(self.root, run, count))
        workflow.claim_external(self.root, run, count, token)
        return run

    def _outcome_statement(self, run):
        import production_execution as execution
        import production_operations as workflow
        import execution_lifecycle as lifecycle

        loaded = workflow.read_run(self.root, run)
        state = next(iter(lifecycle.derive(loaded.rows, loaded.prepared, run).values()))
        statement = execution.draft_outcome(self.root, run)
        write(self.root, 'host-observation.json', {'synthetic': True, 'isError': True,
            'observation': 'The synthetic host did not invoke the provider.'})
        write(self.root, 'operator-observation.txt',
              'Synthetic executor observation: this claimed host call was never invoked.\n')
        statement.update(actor=state['actor'],
            reason='The synthetic executor witnessed stopping before the host invocation.',
            evidence=[{'path': 'host-observation.json', 'locator': 'complete synthetic observation'},
                      {'path': 'operator-observation.txt', 'locator': 'complete synthetic executor statement'}])
        write(self.root, 'outcome.json', statement)
        return statement

    def test_external_outcome_cli_retains_evidence_and_repeats_without_a_new_effect(self):
        import production_execution as execution
        import production_operations as workflow
        from production_diagnostics import ProductionError

        run = self._claimed_run(1)
        before = workflow.read_run(self.root, run)
        prepared = before.prepared
        statement = self._outcome_statement(run)
        action = execution.resume(self.root, run)['runs'][0]['next_action']
        self.assertEqual(action['command'], 'receive-external')
        draft_action = action['alternatives'][0]
        self.assertEqual(draft_action['command'], 'draft-outcome')
        drafted = fixtures.run_entrypoint(draft_action['argv'], cwd=self.root)
        self.assertEqual(drafted.returncode, 0, drafted.stdout + drafted.stderr)
        draft = json.loads(drafted.stdout)
        self.assertEqual((draft['run'], draft['claim'], draft['outcome']),
                         (statement['run'], statement['claim'], 'not_executed'))
        self.assertEqual(draft['evidence'], [{'path': '', 'locator': ''}])
        write(self.root, draft_action['draft'], statement)
        continuation = execution.status(self.root, run)['runs'][0]['next_action']['alternatives'][0]
        self.assertEqual(continuation['argv'][-2:], ['--outcome-file', draft_action['draft']])
        result = fixtures.run_entrypoint(continuation['argv'], cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report['execution_completed'])
        item = execution.status(self.root, run)['runs'][0]
        self.assertEqual((item['submission'], item['settlement_open'], item['capture']),
                         ('not_executed', False, 'none'))
        self.assertEqual(item['next_action']['command'], 'repeat')
        self.assertEqual(item['effects'], [{'step': 'external-send', 'operation': 'send', 'result': 'not_executed'}])
        saved = workflow.read_run(self.root, run)
        self.assertEqual(saved.prepared, prepared)
        self.assertFalse(execution.external_settlement_open(saved))
        effect = next(row for row in saved.rows if row['event'] == 'external-effect-result')
        self.assertEqual(len(effect['data']['evidence']), 3)
        for evidence in effect['data']['evidence']:
            self.assertEqual(saved.evidence.read(evidence['sha256']), (self.root / evidence['path']).read_bytes())
        self.assertEqual(sum(row['event'] == 'external-claim' for row in saved.rows), 1)
        self.assertFalse(any(row['event'] in {'candidate', 'execution-result'} for row in saved.rows))
        again = fixtures.run_entrypoint(continuation['argv'], cwd=self.root)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(workflow.read_run(self.root, run).rows, saved.rows)
        with self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, run)
        self.assertEqual(caught.exception.diagnostic.code, 'DISPATCH_ALREADY_CLAIMED')
        # Edited evidence cannot replace the first statement. Ordinary resume
        # still reads its captured bytes after the editable originals disappear.
        write(self.root, 'operator-observation.txt', 'A different later statement.\n')
        with self.assertRaises(ProductionError) as changed:
            execution.resume(self.root, run, outcome_file=draft_action['draft'])
        self.assertEqual(changed.exception.diagnostic.code, 'SETTLEMENT_CONFLICT')
        (self.root / 'operator-observation.txt').unlink()
        self.assertEqual(execution.resume(self.root, run)['runs'][0]['submission'], 'not_executed')
        self.assertEqual(workflow.read_run(self.root, run).rows, saved.rows)

    def test_external_outcome_requires_its_claim_actor_and_actual_evidence(self):
        import production_execution as execution
        import production_operations as workflow
        from production_diagnostics import ProductionError

        run = self._claimed_run(1)
        statement = self._outcome_statement(run)
        other = self._claimed_run(1)
        before = workflow.read_run(self.root, run).rows
        for name, replacement in (('claim', execution.draft_outcome(self.root, other)['claim']),
                                  ('actor', 'unrelated-synthetic-actor'), ('evidence', [])):
            with self.subTest(field=name):
                write(self.root, 'outcome.json', {**statement, name: replacement})
                with self.assertRaises(ValueError) as caught:
                    execution.resume(self.root, run, outcome_file='outcome.json')
                if name == 'actor':
                    self.assertIsInstance(caught.exception, ProductionError)
                    self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
                self.assertEqual(workflow.read_run(self.root, run).rows, before)
                self.assertEqual(execution.resume(self.root, run)['runs'][0]['submission'], 'outcome_unknown')

    def test_external_outcome_cannot_erase_saved_partial_responses_or_candidates(self):
        import production_execution as execution
        import production_operations as workflow
        from production_diagnostics import ProductionError

        for observed in ('response', 'candidate'):
            with self.subTest(observed=observed):
                run = self._claimed_run(1)
                self._outcome_statement(run)
                if observed == 'response':
                    write(self.root, 'pending-response.json', {'synthetic': True, 'status': 'pending'})
                    workflow.receive_external(self.root, run, response_file='pending-response.json',
                        final=False, reason='Synthetic saved provider acceptance with no acquired image yet.')
                else:
                    write(self.root, 'received.png', png((20, 40, 60)))
                    workflow.capture(self.root, run, 'received.png', 'Synthetic returned result.')
                before = workflow.read_run(self.root, run).rows
                with self.assertRaises(ProductionError) as caught:
                    execution.resume(self.root, run, outcome_file='outcome.json')
                self.assertEqual(caught.exception.diagnostic.code, 'OUTCOME_STATEMENT_CONFLICT')
                self.assertEqual(workflow.read_run(self.root, run).rows, before)

    def test_external_result_cannot_replace_a_recorded_non_execution(self):
        import production_execution as execution
        import production_operations as workflow
        from production_diagnostics import ProductionError

        run = self._claimed_run(1)
        self._outcome_statement(run)
        execution.resume(self.root, run, outcome_file='outcome.json')
        before = workflow.read_run(self.root, run).rows
        write(self.root, 'received.png', png((20, 40, 60)))
        write(self.root, 'received.json', {'synthetic': True, 'status': 'complete'})
        for operation in (lambda: workflow.capture(self.root, run, 'received.png', 'Contradictory synthetic result.'),
                          lambda: workflow.receive_external(self.root, run, response_file='received.json',
                              artifacts=['received.png'], final=True, reason='Contradictory synthetic response.')):
            with self.assertRaises(ProductionError) as caught:
                operation()
            self.assertEqual(caught.exception.diagnostic.code, 'SETTLEMENT_CONFLICT')
            self.assertEqual(workflow.read_run(self.root, run).rows, before)

    def test_runware_host_recovers_its_saved_uuid_and_rejects_another_task(self):
        import uuid
        import production_execution as execution
        import production_operations as workflow
        import transport_runware
        from test_runware_transport import mcp_image_reply

        target = {**self.plan['model']['target'], 'service': 'runware', 'operation': 'imageInference'}
        self.plan['model']['target'] = target
        write(self.root, 'model-evidence.json', {'synthetic': True, 'offered_target': target})
        self.plan['model']['evidence']['sha256'] = c.sha256_file(self.root / 'model-evidence.json')
        request = c.load(self.root / 'request.json')
        request['operation'] = target['operation']
        write(self.root, 'request.json', request)
        write(self.root, 'image-input.json', self.plan)
        prepared = workflow.prepare(self.root, 'task.json')
        run = prepared['run']
        task_uuid = prepared['execution_plan']['request']['taskUUID']
        self.assertEqual(uuid.UUID(task_uuid).version, 4)
        self.assertNotIn('taskUUID', c.load(self.root / 'request.json'))
        binding = workflow.read_run(self.root, run).consumer['image_input']
        self.assertEqual(binding['external_transport'], 'runware')
        self.enterContext(patch('service_profile.active_service',
                                side_effect=AssertionError('A prepared host call uses its saved adapter')))
        with patch.object(transport_runware, 'external_recovery', return_value=None):
            with self.assertRaisesRegex(ValueError, 'external host lookup'):
                image_input.validate_binding(binding)
        editable = authored.draft(binding, binding['external_request']['request'], root=self.root)
        self.assertNotIn('taskUUID', editable['request'])
        with patch.object(transport_runware, 'send', side_effect=AssertionError('Local preparation and recovery must not send')):
            decisions = cases.fill_decisions(self.root, run, 'synthetic-runware-decisions.json')
            instruction = execution.execute(self.root, run, decisions_file=decisions)
            self.assertEqual(instruction['host_request']['request']['taskUUID'], task_uuid)
            self.assertEqual(instruction['host_request']['request']['taskType'], 'imageInference')
            self.assertEqual(instruction['host_request']['request']['safety'], {'checkContent': False})
            self.assertEqual(instruction['host_request']['recovery']['arguments'], {'taskUUID': task_uuid})
            pending = execution.resume(self.root, run)
            workflow.schema_check(pending, 'status')
            from production_status_view import summary
            workflow.schema_check(summary(self.root, pending, run=run), 'status-summary')
            [status] = pending['runs']
        self.assertEqual(status['submission'], 'outcome_unknown')
        self.assertEqual(status['next_action']['host_lookup'], instruction['host_request']['recovery'])
        before = list(workflow.read_run(self.root, run).rows)
        write(self.root, 'received.png', png((20, 40, 60)))
        response = {'taskType': 'getTaskDetails', 'taskUUID': str(uuid.uuid4()),
                    'response': {'data': [{'taskUUID': task_uuid, 'imageUUID': 'synthetic-output'}]}}
        write(self.root, 'received.json', response)
        with self.assertRaisesRegex(ValueError, 'another prepared request') as wrong_task:
            workflow.receive_external(self.root, run, response_file='received.json', artifacts=['received.png'],
                                       final=True, reason='Synthetic wrong-task response.')
        self.assertIn('saved host_lookup', wrong_task.exception.diagnostic.required_action)
        self.assertEqual(workflow.read_run(self.root, run).rows, before)

        result_row = {'taskUUID': task_uuid, 'imageUUID': 'synthetic-output', 'seed': 12, 'cost': 0.003,
                      'imageURL': 'https://images.example.test/result.png'}
        write(self.root, 'immediate.json', mcp_image_reply([result_row]))
        observed = workflow.receive_external(self.root, run, response_file='immediate.json', artifacts=[], final=False,
            reason='Synthetic immediate response arrived before the image was acquired.',
            returned_outputs_pointer=['data'], output_id_pointers=[['data', 0, 'imageUUID']],
            output_seed_pointers=[['data', 0, 'seed']])
        self.assertEqual(observed['output_counts'], {'requested_outputs': 1, 'returned_outputs': 1,
                                                    'acquired_outputs': 0, 'final': False})
        immediate = (self.root / 'immediate.json').read_bytes()
        saved = workflow.read_run(self.root, run)
        self.assertEqual(saved.evidence.read(c.digest(immediate)), immediate)

        response['taskUUID'] = task_uuid
        response['response']['data'] = [result_row]
        write(self.root, 'received.json', {'content': [{'type': 'text',
            'text': 'Task details:\n\n' + c.encoded(response).decode()}]})
        received = workflow.receive_external(self.root, run, response_file='received.json', artifacts=['received.png'],
            final=True, reason='Synthetic lookup for the saved task.',
            returned_outputs_pointer=['response', 'data'],
            output_id_pointers=[['response', 'data', 0, 'imageUUID']])
        self.assertTrue(received['execution_completed'])
        rows = workflow.read_run(self.root, run).rows
        self.assertEqual(sum(row['event'] == 'external-claim' for row in rows), 1)
        [candidate] = [row for row in rows if row['event'] == 'candidate']
        self.assertEqual(candidate['data']['output_identity']['value'], 'synthetic-output')

    def test_same_pixels_with_distinct_provider_ids_remain_distinct_and_partial_retry_recovers(self):
        import base64
        import execution_lifecycle as lifecycle
        import production_operations as workflow

        # The host contract authorizes two results for this synthetic run.
        self.plan['external_request']['count'] = 2
        request = c.load(self.root / 'request.json')
        request['count'] = 2
        write(self.root, 'request.json', request)
        write(self.root, 'image-input.json', self.plan)
        run = workflow.prepare(self.root, 'task.json')['run']
        fixtures.handoff(self.root, run, 'synthetic-host', 'manual')
        token = fixtures.grant(self.root, run, workflow.external_intent(self.root, run, 2))
        workflow.claim_external(self.root, run, 2, token)

        pixels = png((25, 50, 75))
        encoded = base64.b64encode(pixels).decode('ascii')
        write(self.root, 'host-response.json', {'images': [
            {'id': 'provider-result-a', 'seed': 12, 'data': encoded},
            {'id': 'provider-result-b', 'seed': 13, 'data': encoded}], 'status': 'complete'})
        first = workflow.receive_external(self.root, run, response_file='host-response.json',
            image_pointers=[['images', 0, 'data']],
            output_id_pointers=[['images', 0, 'id'], ['images', 1, 'id']],
            acquired_output_id_pointers=[['images', 0, 'id']],
            returned_outputs_pointer=['images'],
            output_seed_pointers=[['images', 0, 'seed'], ['images', 1, 'seed']],
            final=False, reason='Synthetic first output arrived; the host call remains in progress.')
        self.assertEqual(len(first['candidates']), 1)

        completed = workflow.receive_external(self.root, run, response_file='host-response.json',
            image_pointers=[['images', 1, 'data'], ['images', 0, 'data']],
            output_id_pointers=[['images', 0, 'id'], ['images', 1, 'id']],
            acquired_output_id_pointers=[['images', 1, 'id'], ['images', 0, 'id']],
            returned_outputs_pointer=['images'],
            output_seed_pointers=[['images', 0, 'seed'], ['images', 1, 'seed']],
            final=True, reason='Synthetic host response reports both output IDs as complete.')
        rows = workflow.read_run(self.root, run).rows
        candidates = [row for row in rows if row['event'] == 'candidate']
        self.assertTrue(completed['execution_completed'])
        self.assertEqual(len(candidates), 2)
        self.assertEqual([row['data']['output_identity']['value'] for row in candidates],
                         ['provider-result-a', 'provider-result-b'])
        self.assertNotEqual(candidates[0]['sha256'], candidates[1]['sha256'])
        self.assertEqual([row['data']['files'][0]['sha256'] for row in candidates], [c.digest(pixels)] * 2)
        self.assertEqual(completed['provider_output_ids'], ['provider-result-a', 'provider-result-b'])
        self.assertEqual(completed['output_seeds'], [12, 13])
        self.assertEqual(len(completed['received']), 2)
        state = lifecycle.summary(self.root, run=run)
        self.assertEqual((state['submissions'], state['captured_outputs']), (1, 2))

        retried = workflow.receive_external(self.root, run, response_file='host-response.json',
            image_pointers=[['images', 1, 'data'], ['images', 0, 'data']],
            output_id_pointers=[['images', 0, 'id'], ['images', 1, 'id']],
            acquired_output_id_pointers=[['images', 1, 'id'], ['images', 0, 'id']],
            returned_outputs_pointer=['images'],
            output_seed_pointers=[['images', 0, 'seed'], ['images', 1, 'seed']],
            final=True, reason='Synthetic host response reports both output IDs as complete.')
        self.assertEqual(retried['candidates'], completed['candidates'])
        self.assertEqual(len([row for row in workflow.read_run(self.root, run).rows
                              if row['event'] == 'candidate']), 2)
        self.assertEqual(lifecycle.summary(self.root, run=run)['submissions'], 1)

    def test_terminal_short_response_keeps_requested_returned_acquired_and_final_separate(self):
        import execution_lifecycle as lifecycle
        import production_operations as workflow

        run = self._claimed_run(2)
        pixels = png((15, 35, 55))
        write(self.root, 'host-output.png', pixels)
        write(self.root, 'host-response.json', {'outputs': [{'id': 'short-provider-id', 'seed': 77}]})
        kwargs = dict(response_file='host-response.json', artifacts=['host-output.png'],
            output_id_pointers=[['outputs', 0, 'id']],
            acquired_output_id_pointers=[['outputs', 0, 'id']],
            returned_outputs_pointer=['outputs'],
            output_seed_pointers=[['outputs', 0, 'seed']], final=True,
            reason='The synthetic provider reports a terminal short result.')
        result = workflow.receive_external(self.root, run, **kwargs)
        self.assertEqual(result['output_counts'], {'requested_outputs': 2, 'returned_outputs': 1,
                                                  'acquired_outputs': 1, 'final': True})
        self.assertFalse(result['execution_completed'])
        self.assertEqual(result['provider_output_ids'], ['short-provider-id'])
        self.assertEqual(result['output_seeds'], [77])
        before = workflow.read_run(self.root, run).rows
        replay = workflow.receive_external(self.root, run, **kwargs)
        self.assertEqual(replay['candidates'], result['candidates'])
        self.assertEqual(workflow.read_run(self.root, run).rows, before)
        self.assertEqual(lifecycle.summary(self.root, run=run)['submissions'], 1)

    def test_separate_partial_responses_accumulate_ids_and_actual_seeds(self):
        import production_execution as execution
        import production_operations as workflow

        run = self._claimed_run(2)
        for index, name in enumerate(('first', 'second')):
            write(self.root, name + '.png', png((10 + index, 30, 70)))
            write(self.root, name + '.json', {'outputs': [{'id': name, 'seed': 81 + index}]})
            result = workflow.receive_external(self.root, run, response_file=name + '.json',
                artifacts=[name + '.png'], returned_outputs_pointer=['outputs'],
                output_id_pointers=[['outputs', 0, 'id']],
                output_seed_pointers=[['outputs', 0, 'seed']], final=index == 1,
                reason='Synthetic separate partial response; no provider was called.')
        self.assertEqual(result['output_counts'], {'requested_outputs': 2, 'returned_outputs': 2,
                                                   'acquired_outputs': 2, 'final': True})
        self.assertEqual(result['response_output_counts'], {'returned_outputs': 1, 'final': True})
        self.assertEqual(result['provider_output_ids'], ['first', 'second'])
        self.assertEqual(result['output_seed_records'], [
            {'provider_output_id': 'first', 'seed': 81}, {'provider_output_id': 'second', 'seed': 82}])
        self.assertTrue(result['execution_completed'])
        status_report = execution.status(self.root, run)
        workflow.schema_check(status_report, 'status')
        from production_status_view import summary
        workflow.schema_check(summary(self.root, status_report, run=run), 'status-summary')
        [status] = status_report['runs']
        self.assertEqual(status['output_counts'], result['output_counts'])
        self.assertEqual(status['capture'], 'complete')
        self.assertFalse(status['settlement_open'])
        before = workflow.read_run(self.root, run).rows
        replay = workflow.receive_external(self.root, run, response_file='second.json',
            artifacts=['second.png'], returned_outputs_pointer=['outputs'],
            output_id_pointers=[['outputs', 0, 'id']],
            output_seed_pointers=[['outputs', 0, 'seed']], final=True,
            reason='The same output was received again with a new explanatory note.')
        self.assertTrue(replay['execution_completed'])
        self.assertEqual(workflow.read_run(self.root, run).rows, before)

    def test_final_provider_response_keeps_missing_download_recoverable(self):
        import execution_lifecycle as lifecycle
        import production_execution as execution
        import production_operations as workflow

        run = self._claimed_run(2)
        write(self.root, 'first.png', png((5, 25, 45)))
        write(self.root, 'final-response.json', {'outputs': [{'id': 'one'}, {'id': 'two'}]})
        first = workflow.receive_external(self.root, run, response_file='final-response.json',
            artifacts=['first.png', 'missing.png'], returned_outputs_pointer=['outputs'],
            output_id_pointers=[['outputs', 0, 'id'], ['outputs', 1, 'id']],
            final=True, reason='The provider is done but one image download is missing.')
        self.assertFalse(first['execution_completed'])
        [pending] = execution.status(self.root, run)['runs']
        self.assertTrue(pending['settlement_open'])
        self.assertEqual(pending['capture'], 'partial')
        self.assertTrue(pending['output_counts']['final'])
        write(self.root, 'missing.png', png((15, 35, 55)))
        recovered = workflow.receive_external(self.root, run, response_file='final-response.json',
            artifacts=['missing.png'], returned_outputs_pointer=['outputs'],
            output_id_pointers=[['outputs', 0, 'id'], ['outputs', 1, 'id']],
            acquired_output_id_pointers=[['outputs', 1, 'id']],
            final=True, reason='Downloaded the already returned second output; no new host call.')
        self.assertTrue(recovered['execution_completed'])
        self.assertEqual(recovered['output_counts'], {'requested_outputs': 2, 'returned_outputs': 2,
                                                     'acquired_outputs': 2, 'final': True})
        self.assertEqual(recovered['output_seeds'], [])
        self.assertEqual(recovered['output_seed_records'], [])
        rows = workflow.read_run(self.root, run).rows
        self.assertEqual(sum(row['event'] == 'external-claim' for row in rows), 1)
        self.assertEqual(sum(row['event'] == 'external-effect-result' for row in rows), 1)
        self.assertEqual(lifecycle.summary(self.root, run=run)['submissions'], 1)
        [complete] = execution.status(self.root, run)['runs']
        self.assertFalse(complete['settlement_open'])
        self.assertEqual(complete['capture'], 'complete')

    def test_seed_inventory_does_not_invent_values_for_an_earlier_output(self):
        import production_operations as workflow

        run = self._claimed_run(2)
        write(self.root, 'one.png', png((20, 50, 80)))
        write(self.root, 'one.json', {'outputs': [{'id': 'no-seed'}]})
        workflow.receive_external(self.root, run, response_file='one.json', artifacts=['one.png'],
            returned_outputs_pointer=['outputs'], output_id_pointers=[['outputs', 0, 'id']],
            final=False, reason='The first synthetic output has no seed evidence.')
        write(self.root, 'two.png', png((30, 60, 90)))
        write(self.root, 'two.json', {'outputs': [{'id': 'has-seed', 'seed': 0}]})
        result = workflow.receive_external(self.root, run, response_file='two.json', artifacts=['two.png'],
            returned_outputs_pointer=['outputs'], output_id_pointers=[['outputs', 0, 'id']],
            output_seed_pointers=[['outputs', 0, 'seed']],
            final=True, reason='The second synthetic output reports its exact seed.')
        self.assertTrue(result['execution_completed'])
        self.assertEqual(result['output_seeds'], [0])
        self.assertEqual(result['output_seed_records'], [{'provider_output_id': 'has-seed', 'seed': 0}])

    def test_different_anonymous_responses_do_not_claim_a_unique_returned_total(self):
        import production_execution as execution
        import production_operations as workflow

        run = self._claimed_run(2)
        for index in range(2):
            name = f'anonymous-{index}'
            write(self.root, name + '.png', png((20 + index, 50, 80)))
            write(self.root, name + '.json', {'outputs': [{'download': name + '.png'}]})
            result = workflow.receive_external(self.root, run, response_file=name + '.json',
                artifacts=[name + '.png'], returned_outputs_pointer=['outputs'], final=index == 1,
                reason='Synthetic output evidence without a stable provider ID.')
        self.assertIsNone(result['output_counts']['returned_outputs'])
        self.assertEqual(result['output_counts']['acquired_outputs'], 2)
        self.assertFalse(result['execution_completed'])
        [status] = execution.status(self.root, run)['runs']
        self.assertTrue(status['settlement_open'])
        self.assertEqual(len(status['unresolved_response_identities']), 2)

    def test_excess_returns_and_missing_local_file_are_retained_in_receipt(self):
        import execution_lifecycle as lifecycle
        import production_operations as workflow

        run = self._claimed_run(1)
        pixels = png((25, 50, 75))
        write(self.root, 'returned-b.png', pixels)
        write(self.root, 'returned-c.png', pixels)
        write(self.root, 'host-response.json', {'outputs': [
            {'id': 'returned-a', 'seed': 10}, {'id': 'returned-b', 'seed': 20},
            {'id': 'returned-c', 'seed': 30}]})
        result = workflow.receive_external(self.root, run, response_file='host-response.json',
            artifacts=['missing-returned-a.png', 'returned-b.png', 'returned-c.png'],
            output_id_pointers=[['outputs', 0, 'id'], ['outputs', 1, 'id'], ['outputs', 2, 'id']],
            acquired_output_id_pointers=[['outputs', 0, 'id'], ['outputs', 1, 'id'], ['outputs', 2, 'id']],
            returned_outputs_pointer=['outputs'],
            output_seed_pointers=[['outputs', 0, 'seed'], ['outputs', 1, 'seed'], ['outputs', 2, 'seed']],
            final=True, reason='The provider returned three outputs; the first local file was unavailable.')
        self.assertEqual(result['output_counts'], {'requested_outputs': 1, 'returned_outputs': 3,
                                                   'acquired_outputs': 2, 'final': True})
        self.assertFalse(result['execution_completed'])
        self.assertEqual(result['provider_output_ids'], ['returned-a', 'returned-b', 'returned-c'])
        self.assertEqual(result['output_seeds'], [10, 20, 30])
        self.assertEqual(result['acquisition_failures'], [{'artifact': 'missing-returned-a.png',
            'provider_output_id': 'returned-a', 'reason': 'returned file is not present in the Studio'}])
        rows = workflow.read_run(self.root, run).rows
        candidates = [row for row in rows if row['event'] == 'candidate']
        self.assertEqual([row['data']['output_identity']['value'] for row in candidates],
                         ['returned-b', 'returned-c'])
        self.assertEqual([row['data']['files'][0]['sha256'] for row in candidates], [c.digest(pixels)] * 2)
        self.assertEqual(lifecycle.summary(self.root, run=run)['captured_outputs'], 2)

    def test_receive_external_cli_help_exposes_exact_provider_selectors(self):
        parser = production_workflow_cli.build_parser()
        command = next(action for action in parser._actions if action.dest == 'command').choices['receive-external']
        help_text = ' '.join(command.format_help().split())
        for option in ('--output-id-pointer', '--acquired-output-id-pointer',
                       '--returned-outputs-pointer', '--output-seed-pointer'):
            self.assertIn(option, help_text)

    def test_from_run_draft_and_preparation_keep_saved_external_inputs_without_originals(self):
        import production_inputs
        import production_operations as workflow
        run = workflow.prepare(self.root, 'task.json')['run']
        original = copy.deepcopy(workflow.read_run(self.root, run).consumer['image_input'])
        for name in ('scene.png', 'design.png', 'image-input.json', 'request.json',
                     'model-evidence.json', 'prompt.txt', 'edit-plan.json', 'task.json'):
            (self.root / name).unlink()
        draft = authoring_fixtures.authoring_inputs(self.root, None, 'continued', from_run=run,
                                                   focus='supporting-setting')
        self.assertEqual(draft['unresolved'], [], draft)
        choices = c.load(self.root / draft['choices_file'])
        for reference in choices['external']['image_input']['references']:
            self.assertTrue((self.root / reference['file']).is_file())
            self.assertTrue(reference['transport']['local_file'])
            self.assertNotIn('value', reference['transport'])
        child = workflow.prepare(self.root, choices=draft['choices_file'])['run']
        binding = workflow.read_run(self.root, child).consumer['image_input']
        self.assertEqual(binding['external_request']['request']['prompt'], original['external_request']['request']['prompt'])
        self.assertEqual([row['sha256'] for row in binding['references']],
                         [row['sha256'] for row in original['references']])
        self.assertEqual([row['role'] for row in binding['references']],
                         [row['role'] for row in original['references']])

    def test_public_reopen_distinguishes_saved_input_images_from_captured_output(self):
        import subprocess
        import sys
        import production_operations as workflow
        import work_ledger

        def invoke(argv):
            completed = subprocess.run(argv, cwd=self.root, capture_output=True,
                text=True, encoding='utf-8', timeout=45)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            return json.loads(completed.stdout)

        def production(command, *arguments):
            return invoke([sys.executable, str(Path(__file__).with_name('production_workflow.py')),
                           command, '--root', str(self.root), *arguments])

        run = workflow.prepare(self.root, 'task.json')['run']
        fixtures.handoff(self.root, run, 'synthetic-host', 'manual')
        token = fixtures.grant(self.root, run, workflow.external_intent(self.root, run, 1))
        workflow.claim_external(self.root, run, 1, token)
        pixels = png((25, 50, 75))
        write(self.root, 'output.png', pixels)
        captured = workflow.capture(self.root, run, 'output.png', 'Synthetic local fixture; no provider call.')
        (self.root / 'output.png').unlink()
        parent = workflow.read_run(self.root, run)
        before = copy.deepcopy(parent.rows)
        expected_inputs = [row['sha256'] for row in parent.consumer['image_input']['references']]
        inspected = production('inspect-inputs', '--from-run', run, '--view', 'full', '--fresh-context')
        context = inspected['reading_context']['id']
        reuse = inspected['source_run']['input_reuse']
        self.assertFalse(reuse['automatic_output_selection'])
        self.assertIn('saved authored inputs', reuse['meaning'])
        self.assertIn('no re-entry', reuse['meaning'])
        [output] = reuse['captured_outputs']
        self.assertEqual((output['candidate'], output['artifact']), (captured['sha256'], 'image'))
        [selected_file] = output['files']
        self.assertEqual(selected_file, {'path': f'production/runs/{run}/objects/{c.digest(pixels)}',
                                        'sha256': c.digest(pixels), 'size': len(pixels)})
        self.assertEqual((self.root / selected_file['path']).read_bytes(), pixels)
        self.assertEqual(invoke(reuse['read_action']['argv'])['runs'][0]['candidates'], [captured['sha256']])

        work_ledger.suspend(self.root, reason='Keep the captured parent while opening explicit follow-up work.')
        write(self.root, 'follow-up.txt', b'Change only the fixture wall color in the captured output.')
        draft = production('draft-inputs', '--from-run', run, '--operation', 'amend',
            '--new-task', 'Synthetic follow-up to the captured result.', '--request-file', 'follow-up.txt',
            '--out-dir', 'follow-up', '--focus', 'supporting-setting', '--reading-context', context)
        self.assertEqual(draft['reading_context']['id'], context)
        for key, value in reuse.items():
            self.assertEqual(draft['derived_from']['source_run']['input_reuse'][key], value, key)
        choices = c.load(self.root / draft['choices_file'])
        references = choices['external']['image_input']['references']
        self.assertEqual([c.sha256_file(self.root / row['file']) for row in references], expected_inputs)
        self.assertNotIn(selected_file['sha256'], expected_inputs)
        self.assertEqual(choices['authoring']['task']['criteria'], parent.prepared['task']['criteria'])
        self.assertIsNone(choices['authoring']['task']['authority'])
        prompt = self.root / choices['authoring']['delivery']['file']
        self.assertEqual(prompt.read_bytes(), (parent.directory / 'delivery.txt').read_bytes())

        owner = draft['authoring_guide']['source_acquisition']
        self.assertEqual(owner['schema_pointer'], '/properties/sources/items')
        row = {'id': 'captured-output', 'path': selected_file['path'], 'role': 'reference-images',
               'disposition': 'considered-not-used', 'locator': 'whole image',
               'reason': 'The fixture author retains this candidate; its current reference use is undecided.'}
        write(self.root, owner['source_row_file'], row)
        invoke(owner['argv'])
        acquired = c.load(self.root / 'follow-up/work-basis.json')['sources']['captured-output']
        self.assertEqual(acquired['origin']['source'], row)
        self.assertNotIn('identity', acquired['origin']['source'])
        after = c.load(self.root / draft['choices_file'])
        self.assertEqual(after['external'], choices['external'])
        self.assertIsNone(after['authoring']['task']['authority'])
        explain = production('explain-inputs', '--choices', draft['choices_file'],
                             '--field', 'external.image_input.references')
        self.assertEqual(explain['fields'][0]['field'], 'external.image_input.references')
        self.assertEqual(workflow.read_run(self.root, run).rows, before)

    def test_manual_claim_refuses_an_unusable_native_projection_before_committing(self):
        import production_operations as workflow
        schema = {'type': 'object', 'properties': {'images': {
            'const': c.load(self.root / 'request.json')['images']}}}
        write(self.root, 'request-schema.json', schema)
        self.plan['external_request']['schema'] = {'path': 'request-schema.json',
            'sha256': c.sha256_file(self.root / 'request-schema.json'), 'pointer': []}
        write(self.root, 'image-input.json', self.plan)
        run = workflow.prepare(self.root, 'task.json')['run']
        fixtures.handoff(self.root, run, 'synthetic-host', 'manual')
        token = fixtures.grant(self.root, run, workflow.external_intent(self.root, run, 1))
        with self.assertRaisesRegex(ValueError, 'saved external delivery violates acquired schema'):
            workflow.claim_external(self.root, run, 1, token)
        self.assertFalse(any(row['event'] == 'external-claim' for row in workflow.read_run(self.root, run).rows))

    def test_canonical_board_draft_survives_deleted_svg_sources_and_panel_carriers(self):
        import shutil
        import generation_references as refs
        import production_case_fixtures as cases
        import production_inputs
        import production_operations as workflow
        cases.synthetic_catalog(self.base / 'runtime')
        task = c.load(self.root / 'task.json')
        sources = {row['id']: row for row in task['sources']}
        for row, source, color in zip(self.plan['references'], [sources['scene'], sources['geometry']],
                                       ('#145064', '#781e50'), strict=True):
            row['file'] = row['id'] + '.svg'
            source['path'] = row['file']
            write(self.root, row['file'], ('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="24" '
                'viewBox="0 0 32 24"><rect width="32" height="24" fill="' + color + '"/></svg>').encode('utf-8'))
        selected = [{'role': row['role'], 'source': {'kind': 'supplied-file',
            'reference_id': row['id'], 'resolved_path': str(self.root / row['file'])}}
            for row in self.plan['references']]
        prepared = refs.prepare_references(selected, model=cases.MODEL_ID,
            output_dir=self.base / 'carriers', max_side=96, transport_mode='single-board')
        write(self.root, 'references.json', prepared)
        self.plan['prepared_references'] = 'references.json'
        request = c.load(self.root / 'request.json')
        request['images'] = [prepared['single_board']['resolved_path']]
        write(self.root, 'request.json', request)
        for row, selected, field in zip(self.plan['references'], prepared['selected_references'],
                                       self.plan['external_request']['reference_fields'], strict=True):
            row.update(use_for=selected['authority']['controls'],
                       do_not_transfer=selected['authority']['must_not_control'])
            self.assertNotEqual(selected['source']['sha256'], selected['transport']['sha256'])
            field.update(field=['images', 0], value=request['images'][0])
        sync_external_prompt(self.root, self.plan,
            'Edit the scene panel wall color. ' + BOARD_REFERENCE_DIRECTION)
        write(self.root, 'image-input.json', self.plan)
        from reading_fixtures import task_reading
        task_reading(self.root, task)
        fixtures.bind_work_basis(self.root, task,
            request='Edit the cafe scene panel while preserving the original vase geometry.',
            focus='supporting-setting')
        write(self.root, 'task.json', task)
        from production_diagnostics import CompilationError
        try:
            run = workflow.prepare(self.root, 'task.json')['run']
        except CompilationError as exc:
            self.fail(json.dumps(exc.report['diagnostics'], indent=2))
        for name in ('scene.svg', 'design.svg', 'references.json', 'image-input.json', 'request.json',
                     'model-evidence.json', 'prompt.txt', 'edit-plan.json', 'task.json'):
            (self.root / name).unlink()
        shutil.rmtree(self.base / 'carriers')
        draft = authoring_fixtures.authoring_inputs(self.root, None, 'continued-board', from_run=run,
                                                   focus='supporting-setting')
        self.assertEqual(draft['unresolved'], [], draft)
        try:
            child = workflow.prepare(self.root, choices=draft['choices_file'])['run']
        except CompilationError as exc:
            self.fail(json.dumps(exc.report['diagnostics'], indent=2))
        loaded = workflow.read_run(self.root, child)
        binding = loaded.consumer['image_input']
        self.assertEqual(binding['prepared_reference_set']['transport_mode'], 'single-board')
        self.assertEqual([row['sha256'] for row in binding['references']],
                         [row['source']['sha256'] for row in prepared['selected_references']])
        delivery = image_input.external_delivery(binding, run_directory=loaded.directory,
                                                 read_object=loaded.evidence.read)
        self.assertEqual(len(delivery['request']['images']), 1)
        self.assertEqual([row['role'] for row in delivery['reference_bindings']], ['scene', 'geometry'])

    def test_execute_and_receive_share_saved_local_arguments_after_authoring_edits(self):
        import production_case_fixtures as cases
        import production_execution as execution
        import production_operations as workflow
        import production_workspace
        run = workflow.prepare(self.root, 'task.json')['run']
        expected = production_workspace.workspace(self.root, run, phase='input')['prepared_input']
        drafted = execution.draft_execution(self.root, run)
        self.assertEqual(drafted['host_request']['request'], expected['request'])
        decisions = cases.fill_decisions(self.root, run, 'decisions.json')
        for name in ('scene.png', 'design.png', 'image-input.json', 'request.json',
                     'model-evidence.json', 'prompt.txt', 'edit-plan.json', 'task.json'):
            (self.root / name).unlink()
        result = execution.execute(self.root, run, decisions_file=decisions)
        request = result['host_request']['request']
        self.assertEqual(request, expected['request'])
        self.assertTrue(all(Path(path).is_file() for path in request['images']))
        write(self.root, 'host-call.json', {'synthetic': True, 'arguments': request, 'call_id': 'fixture-call'})
        write(self.root, 'host-response.json', {'synthetic': True, 'status': 'complete',
            'outputs': [{'id': 'cli-provider-result', 'seed': 51}]})
        write(self.root, 'output.png', png((25, 50, 75)))
        received = workflow.receive_external(self.root, run, response_file='host-response.json',
            artifacts=['output.png'], submission_file='host-call.json', request_pointer=['arguments'],
            final=True, reason='Synthetic local host observation; no provider call.')
        self.assertTrue(received['execution_completed'])
        self.assertEqual(received['request_evidence']['status'], 'matched-recorded-call')
        self.assertEqual(received['request_evidence']['submitted_request_sha256'], c.content_id(request))

    def test_public_receive_external_outside_artifact_reuses_the_result_after_copy(self):
        import subprocess
        import sys
        import execution_lifecycle as lifecycle
        import production_case_fixtures as cases
        import production_execution as execution
        import production_operations as workflow

        run = workflow.prepare(self.root, 'task.json')['run']
        decisions = cases.fill_decisions(self.root, run, 'decisions.json')
        execution.execute(self.root, run, decisions_file=decisions)
        write(self.root, 'host-response.json', {'synthetic': True, 'status': 'complete',
            'outputs': [{'id': 'cli-provider-result', 'seed': 51}]})
        pixels = png((25, 50, 75))
        outside = self.base / 'host-output.png'
        outside.write_bytes(pixels)
        write(self.root, 'already-local.png', pixels)
        before = copy.deepcopy(workflow.read_run(self.root, run).rows)
        cli = [sys.executable, str(Path(__file__).with_name('production_workflow.py'))]
        receive = cli + ['receive-external', '--root', str(self.root), '--run', run,
            '--response', 'host-response.json', '--reason', 'Synthetic returned image; no provider call.',
            '--output-id-pointer', '["outputs",0,"id"]',
            '--acquired-output-id-pointer', '["outputs",0,"id"]',
            '--returned-outputs-pointer', '["outputs"]',
            '--output-seed-pointer', '["outputs",0,"seed"]']
        failed = subprocess.run(receive + ['--artifact', 'already-local.png', '--artifact', str(outside)],
            cwd=self.base, capture_output=True, text=True, encoding='utf-8', timeout=45)
        self.assertEqual(failed.returncode, 2, failed.stdout + failed.stderr)
        [diagnostic] = json.loads(failed.stdout)['diagnostics']
        self.assertEqual((diagnostic['code'], diagnostic['run']), ('INPUT_SCHEMA_INVALID', run))
        self.assertTrue(Path(diagnostic['file']).samefile(outside))
        self.assertTrue(Path(diagnostic['root']).samefile(self.root))
        self.assertIn('Copy the existing received file into the studio', diagnostic['required_action'])
        self.assertIn('same --run and --response', diagnostic['required_action'])
        self.assertIn('no regeneration', diagnostic['required_action'])
        self.assertEqual(workflow.read_run(self.root, run).rows, before)
        state = lifecycle.summary(self.root, run=run)
        self.assertEqual((state['submissions'], state['captured_outputs']), (1, 0))
        parser = production_workflow_cli.build_parser()
        command = next(action for action in parser._actions if action.dest == 'command').choices['receive-external']
        help_text = ' '.join(command.format_help().split())
        self.assertIn('inside the Studio', help_text)
        self.assertIn('same run', help_text)
        self.assertIn('no regeneration', help_text)

        # Preserve the returned bytes; only their local placement changes.
        write(self.root, 'evidence/host-output.png', outside.read_bytes())
        received = subprocess.run(receive + ['--artifact', 'evidence/host-output.png'],
            cwd=self.base, capture_output=True, text=True, encoding='utf-8', timeout=45)
        self.assertEqual(received.returncode, 0, received.stdout + received.stderr)
        receipt = json.loads(received.stdout)
        self.assertTrue(receipt['execution_completed'])
        self.assertEqual(receipt['output_counts'], {'requested_outputs': 1, 'returned_outputs': 1,
                                                   'acquired_outputs': 1, 'final': True})
        self.assertEqual(receipt['provider_output_ids'], ['cli-provider-result'])
        self.assertEqual(receipt['output_seeds'], [51])
        rows = workflow.read_run(self.root, run).rows
        self.assertEqual(len([row for row in rows if row['event'] == 'external-claim']), 1)
        [candidate] = [row for row in rows if row['event'] == 'candidate']
        self.assertEqual(candidate['data']['output_identity']['value'], 'cli-provider-result')
        self.assertEqual(candidate['data']['files'][0]['sha256'], c.digest(pixels))
        state = lifecycle.summary(self.root, run=run)
        self.assertEqual((state['submissions'], state['captured_outputs']), (1, 1))
        self.assertEqual(outside.read_bytes(), pixels)

    def test_public_parallel_external_tasks_receive_reverse_order_without_resending(self):
        import subprocess
        import sys
        import execution_lifecycle as lifecycle
        import production_case_fixtures as cases
        import production_operations as workflow
        import work_ledger

        def invoke(script, arguments, *, code=0, json_output=True):
            result = subprocess.run([sys.executable, str(Path(__file__).with_name(script)), *arguments],
                cwd=self.root, capture_output=True, text=True, encoding='utf-8', timeout=45)
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
            return json.loads(result.stdout) if json_output else result.stdout

        def production(command, *arguments, code=0):
            return invoke('production_workflow.py', [command, '--root', str(self.root), *arguments], code=code)

        task_a = work_ledger.require_open(self.root)['task_id']
        run_a = production('prepare', '--task', 'task.json')['run']
        decisions_a = cases.fill_decisions(self.root, run_a, 'decisions-a.json')
        call_a = production('execute', '--run', run_a, '--decisions-file', decisions_a, '--view', 'full')
        self.assertEqual(call_a['state'], 'host-call-required')
        invoke('work_ledger.py', ['suspend', '--studio', str(self.root), '--reason',
            'Keep A waiting for its synthetic host result while opening independent B.'], json_output=False)
        invoke('work_ledger.py', ['begin', '--studio', str(self.root), '--goal',
            'Independent synthetic image B.', '--step', 'Receive and inspect B.'], json_output=False)
        task_b = work_ledger.require_open(self.root)['task_id']
        write(self.root, 'prompt-b.txt', b'A green glass bowl stands on a round table.')
        spec_b = {'task_id': task_b, 'route': 'generation', 'features': ['generation-package'],
            'sources': [], 'delivery': {'path': 'prompt-b.txt', 'translation_notes': 'Exact synthetic B request.'},
            'criteria': [{'id': 'output-b', 'strength': 'hard', 'text': 'Inspect the actual B image.'}],
            'world_views': []}
        fixtures.external_image_input(self.root, spec_b)
        fixtures.task(self.root, spec_b, artifact='image', execution='external', focus='supporting-setting')
        write(self.root, 'task-b.json', spec_b)
        run_b = production('prepare', '--task', 'task-b.json')['run']
        decisions_b = cases.fill_decisions(self.root, run_b, 'decisions-b.json')
        call_b = production('execute', '--run', run_b, '--decisions-file', decisions_b, '--view', 'full')
        self.assertEqual(call_b['state'], 'host-call-required')
        self.assertNotEqual(task_a, task_b)
        self.assertNotEqual(run_a, run_b)
        self.assertNotEqual(call_a['host_request']['claim'], call_b['host_request']['claim'])
        self.assertNotEqual(call_a['host_request']['request'], call_b['host_request']['request'])
        active_before = (self.root / 'work/current.json').read_bytes()
        suspended_before = work_ledger.task_path(self.root, task_a).read_bytes()
        cases_by_label = {
            'a': (run_a, task_a, decisions_a, call_a, png((25, 50, 75))),
            'b': (run_b, task_b, decisions_b, call_b, png((150, 100, 50))),
        }
        received = {}
        # The second claim returns first. A then arrives while B is still active.
        for label in ('b', 'a'):
            run, task_id, decisions, call, pixels = cases_by_label[label]
            write(self.root, label + '-call.json', {'synthetic': True, 'call_id': 'fixture-' + label,
                                                  'arguments': call['host_request']['request']})
            write(self.root, label + '-response.json', {'synthetic': True, 'call_id': 'fixture-' + label,
                                                       'status': 'complete'})
            write(self.root, label + '-output.png', pixels)
            arguments = ['--run', run, '--response', label + '-response.json',
                '--artifact', label + '-output.png', '--call', label + '-call.json',
                '--request-pointer', '["arguments"]', '--reason', 'Synthetic reverse-order response for ' + label + '.']
            result = production('receive-external', *arguments)
            self.assertTrue(result['execution_completed'])
            self.assertEqual(result['request_evidence']['status'], 'matched-recorded-call')
            self.assertEqual(result['request_evidence']['submitted_request_sha256'],
                             c.content_id(call['host_request']['request']))
            [candidate] = result['candidates']
            received[run] = candidate
            loaded = workflow.read_run(self.root, run)
            self.assertEqual(loaded.prepared['task']['task_id'], task_id)
            [claim] = [row for row in loaded.rows if row['event'] == 'external-claim']
            self.assertEqual(claim['sha256'], call['host_request']['claim'])
            [candidate_row] = [row for row in loaded.rows if row['event'] == 'candidate']
            self.assertEqual(candidate_row['sha256'], candidate)
            self.assertEqual(candidate_row['data']['files'][0]['sha256'], c.digest(pixels))
            observed = production('workspace', '--run', run, '--candidate', candidate, '--phase', 'observe')
            self.assertEqual(observed['run'], run)
            self.assertEqual(Path(observed['candidate']['files'][0]['path']).read_bytes(), pixels)
            state = production('status', '--run', run)['runs'][0]
            self.assertEqual((state['run'], state['task_id'], state['candidates']), (run, task_id, [candidate]))
            before_retry = copy.deepcopy(loaded.rows)
            self.assertEqual(production('receive-external', *arguments)['candidates'], [candidate])
            refused = production('execute', '--run', run, '--decisions-file', decisions, code=4)
            self.assertIn('DISPATCH_ALREADY_CLAIMED', [row['code'] for row in refused['diagnostics']])
            self.assertEqual(workflow.read_run(self.root, run).rows, before_retry)
            self.assertEqual(lifecycle.summary(self.root, run=run)['submissions'], 1)
            self.assertEqual(work_ledger.require_open(self.root)['task_id'], task_b)
        self.assertNotEqual(received[run_a], received[run_b])
        status = production('status')
        self.assertEqual({row['run']: row['candidates'] for row in status['runs']},
                         {run: [candidate] for run, candidate in received.items()})
        self.assertEqual(lifecycle.summary(self.root)['submissions'], 2)
        self.assertEqual((self.root / 'work/current.json').read_bytes(), active_before)
        self.assertEqual(work_ledger.task_path(self.root, task_a).read_bytes(), suspended_before)

    def test_manual_claim_command_exposes_the_same_saved_host_instruction(self):
        import production_execution as execution
        import production_operations as workflow
        run = workflow.prepare(self.root, 'task.json')['run']
        fixtures.handoff(self.root, run, 'synthetic-host', 'manual')
        token = fixtures.grant(self.root, run, workflow.external_intent(self.root, run, 1))
        (self.root / 'scene.png').unlink()
        output = io.StringIO()
        with redirect_stdout(output), patch('sys.argv', ['production_workflow.py', 'claim-external',
                '--root', str(self.root), '--run', run, '--count', '1', '--authorization', token]):
            result = production_workflow_cli.main()
        self.assertEqual(result, 0, output.getvalue())
        instruction = json.loads(output.getvalue())
        self.assertEqual(instruction['artifact_type'], 'external-execution-instruction')
        loaded = workflow.read_run(self.root, run)
        claim = workflow.find(loaded.rows, 'external-claim')
        self.assertNotIn('host_request', claim)
        self.assertEqual(instruction, execution.external_instruction(self.root, run, claim=claim))
        self.assertTrue(all(Path(path).is_file() for path in instruction['host_request']['request']['images']))


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
