"""Input-derived variants and repeats of the current prepared-run contract."""
from __future__ import annotations
import production_workflow as production_workflow_cli
import production_fixtures as authoring_fixtures
import copy
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import execution_contract as c
import production_case_fixtures as fixtures
import production_variation as variation
import production_operations as workflow
import production_execution as execution
import production_store as store
from production_diagnostics import ProductionError, CompilationError


class CasePreparationTests(unittest.TestCase):
    def test_cold_only_selection_builds_once_and_copies_share_their_own_precondition(self):
        import os
        from catalog_retrieval import runtime
        built = []

        def build(base):
            root = base / 'studio'
            root.mkdir()
            built.append((base, Path(os.environ['CPB_HOME'])))
            (root / 'origin.txt').write_text(str(base), encoding='utf-8')
            return {'root': root, 'settings': None}, {'origin': str(base)}

        class Owner(unittest.TestCase):
            @fixtures.cold_case
            def cold(self):
                pass

            def warm(self):
                pass

        template = fixtures.CaseTemplate.for_class(Owner, build)
        self.addCleanup(Owner.doClassCleanups)
        settings = runtime.selected_pack_settings()
        for method in ('cold', 'warm', 'warm'):
            with tempfile.TemporaryDirectory() as temporary:
                base = Path(temporary).resolve()
                owner = Owner(method)
                try:
                    case, metadata = fixtures.CaseTemplate.for_test(owner, base, build, template)
                    source = base if method == 'cold' else template.base
                    self.assertEqual(built[-1], (source, source / 'home'))
                    self.assertEqual(len(built), 1 if method == 'cold' else 2)
                    self.assertEqual(case['root'], base / 'studio')
                    self.assertEqual((case['root'] / 'origin.txt').read_text(encoding='utf-8'), str(source))
                    self.assertEqual(metadata, {'origin': str(source)})
                    self.assertEqual(Path(os.environ['CPB_HOME']), base / 'home')
                finally:
                    owner.doCleanups()
                self.assertEqual(runtime.selected_pack_settings(), settings)


class VariationTests(unittest.TestCase):
    @staticmethod
    def build(base):
        case = fixtures.create(base / 'studio', base / 'runtime')
        return case, {'run': workflow.prepare(case['root'], 'task.json')['run']}

    @classmethod
    def setUpClass(cls):
        cls._case_template = fixtures.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        from production_compiler import published_preparation
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        case, metadata = fixtures.CaseTemplate.for_test(self, base, self.build, self._case_template)
        self.root = case['root']
        self.settings = case['settings']
        self.run = metadata['run']
        self.parent = published_preparation(self.root, self.run)

    def change(self, values):
        fixtures.write(self.root / 'changes.json', {'changes': values, 'reason': 'Explicit synthetic input variation.'})
        return variation.derive(self.root, self.run, changes_file='changes.json', prepare=True)

    def reference_changes(self, references, path):
        """The fixture author adds operative reference directions and reassesses their final text."""
        from smoke_fixtures import fixture_reference_prompt
        from studio_reference_fixtures import reference_retrieval
        task = c.load(self.root / 'task.json')
        prompt = fixture_reference_prompt((self.root / task['delivery']['path']).read_text(encoding='utf-8'), references)
        retrieval = (Path(path).parent / 'retrieval.json').as_posix()
        fixtures.write(self.root / retrieval, reference_retrieval(self.root, task, prompt, references))
        return {'references': {'path': path}, 'execution-mode': 'reference-guided',
                'prompt': prompt, 'retrieval-record': {'path': retrieval}}

    def identity_task(self):
        task = c.load(self.root / 'task.json')
        task['sources'][0]['identity'] = {'subject_ids': ['robot'], 'selectors': ['']}
        task['sources'][0]['applications'] = [{'id': 'brief', 'pointer': '',
            'subjects': ['robot'], 'requirement': False}]
        task['criteria'][0].update(evidence='image', identity_review=['robot'], identity_bindings=[{
            'source': 'brief', 'subject_ids': ['robot'], 'selectors': [''], 'treatment': 'preserve',
            'reason': 'Retain the original synthetic definition.', 'variation': None,
            'carriers': [{'kind': 'text', 'surface': 'primary', 'selection': {'text': 'synthetic robot', 'occurrence': 1}}]}])
        authoring_fixtures.bind_work_basis(self.root, task)
        return task

    @fixtures.cold_case
    def test_parameter_variant_needs_no_candidate_or_claim(self):
        child = self.change({'parameter:steps': 22})
        self.assertNotEqual(child['run'], self.run)
        self.assertNotEqual(child['input_sha256'], self.parent['input_sha256'])
        self.assertEqual(child['request_preview']['steps'], 22)
        self.assertEqual(store.event_rows(self.root, self.run), [])
        self.assertEqual(store.event_rows(self.root, child['run']), [])
        a = workflow.load_run(self.root, self.run)[1]
        b = workflow.load_run(self.root, child['run'])[1]
        self.assertEqual(a['runtime_snapshot']['sha256'], b['runtime_snapshot']['sha256'])
        self.assertEqual(b['parent']['kind'], 'variant')
        self.assertEqual(b['parent']['basis'], [])

    def test_repeat_retains_input_but_has_its_own_run(self):
        child = variation.derive(self.root, self.run, prepare=True)
        self.assertNotEqual(child['run'], self.run)
        self.assertEqual(child['input_sha256'], self.parent['input_sha256'])
        self.assertEqual(child['execution_plan']['request_sha256'], self.parent['execution_plan']['request_sha256'])
        self.assertEqual(store.event_rows(self.root, child['run']), [])

    def test_iteration_keeps_actual_failed_dispatch_and_recovers_the_same_claim(self):
        import transport_synthetic
        from pack_manager import pack_runtime_arguments
        argv = [sys.executable, str(Path(__file__).with_name('production_workflow.py')), 'iterate',
                '--root', str(self.root), '--from', self.run, '--out-dir', 'work/iteration-failure', '--view', 'full']

        def invoke(arguments):
            response = authoring_fixtures.run_entrypoint(arguments, cwd=self.root)
            self.assertIn(response.returncode, (0, 2, 3), response.stdout + response.stderr)
            return json.loads(response.stdout)

        opened = invoke([*argv, *pack_runtime_arguments(self.settings)])
        self.assertEqual(opened['state'], 'execution-decision-required', opened)
        self.assertIn('--state-file', opened['next_action']['argv'])
        answer = c.load(self.root / opened['answer_file'])
        held = store.read_authority(self.root, workflow.read_run(self.root, opened['run']).prepared['task']['task_id'])
        answer['reason'] = 'Synthetic trial failure recovery test; not user consent.'
        for assessment in answer['stop_assessments']:
            assessment.update(clear=True, evidence='Current explicit synthetic condition assessment.')
        if 'approval' in answer:
            answer['approval'] = {'actor': fixtures.ACTOR, 'mode': 'direct', 'evidence': held.document['evidence']}
        else:
            answer['request_decision']['principal_approval'] = held.document['evidence']
        authoring_fixtures.assess_rendition(answer['request_decision']['rendition_review'])
        fixtures.write(self.root / opened['answer_file'], answer)
        with patch.object(transport_synthetic, 'send', side_effect=TimeoutError('Synthetic unanswered send')) as send:
            failed = invoke(argv)
            self.assertEqual(send.call_count, 1)
        self.assertEqual(failed['state'], 'execution-status')
        self.assertFalse(failed['ok'])
        self.assertTrue(failed['external_effect'])
        self.assertFalse(failed['execution_completed'])
        self.assertEqual(failed['execution']['runs'][0]['submission'], 'outcome_unknown')
        with patch.object(transport_synthetic, 'send', side_effect=AssertionError('A resumed trial never sends again')):
            resumed = invoke(argv)
        self.assertEqual(resumed['run'], opened['run'])
        self.assertFalse(resumed['external_effect'])
        self.assertEqual(resumed['execution']['runs'][0]['submission'], 'outcome_unknown')
        self.assertEqual(len([row for row in store.event_rows(self.root, opened['run'])
                              if row['event'] == 'dispatch-claim']), 1)
        self.assertEqual(len(store.runs(self.root)), 2)

    def test_iteration_pending_inputs_retain_the_explicit_pack_runtime_on_resume(self):
        from pack_manager import pack_runtime_arguments
        draft = authoring_fixtures.authoring_inputs(self.root, None, 'work/iteration-inputs', from_run=self.run)
        path = draft['choices_file']
        choices = c.load(self.root / path)
        realization = choices['authoring']['task']['direction']['decisions'][0]['realization']
        original = realization['instructions']
        realization['instructions'] = None
        fixtures.write(self.root / path, choices)
        argv = [sys.executable, str(Path(__file__).with_name('production_workflow.py')), 'iterate',
                '--root', str(self.root), '--from', self.run, '--out-dir', 'work/iteration-runtime', '--view', 'full']
        response = authoring_fixtures.run_entrypoint([*argv, '--choices', path,
                                                     *pack_runtime_arguments(self.settings)], cwd=self.root)
        self.assertEqual(response.returncode, 2, response.stdout + response.stderr)
        pending = json.loads(response.stdout)
        self.assertEqual(pending['state'], 'inputs-required')
        self.assertIn('--state-file', pending['next_action']['argv'])
        self.assertEqual(pending['next_action']['argv'][pending['next_action']['argv'].index('--state-file') + 1],
                         str(self.settings.state_file))
        self.assertEqual(len(store.runs(self.root)), 1)
        realization['instructions'] = original
        fixtures.write(self.root / path, choices)
        # Omitted CLI runtime selectors recover the directory's explicit choice.
        response = authoring_fixtures.run_entrypoint(argv, cwd=self.root)
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        prepared = json.loads(response.stdout)
        self.assertEqual(prepared['state'], 'execution-decision-required', prepared)
        self.assertEqual(len(store.runs(self.root)), 2)

    def test_iteration_uses_registered_choices_runtime_without_cli_selectors(self):
        from production_input_adapters import runtime_arguments
        draft = authoring_fixtures.authoring_inputs(self.root, None, 'work/registered-iteration',
            from_run=self.run, runtime_arguments=runtime_arguments(self.settings))
        argv = [sys.executable, str(Path(__file__).with_name('production_workflow.py')), 'iterate',
                '--root', str(self.root), '--from', self.run, '--out-dir', 'work/registered-runtime',
                '--choices', draft['choices_file'], '--view', 'full']
        response = authoring_fixtures.run_entrypoint(argv, cwd=self.root)
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        prepared = json.loads(response.stdout)
        self.assertEqual(prepared['state'], 'execution-decision-required', prepared)
        action = prepared['next_action']['argv']
        self.assertEqual(action[action.index('--state-file') + 1], str(self.settings.state_file))
        state = c.load(self.root / prepared['iteration_file'])
        self.assertEqual(state['runtime_arguments'], runtime_arguments(self.settings))
        self.assertEqual(workflow.read_run(self.root, prepared['run']).artifacts['execution-plan.json']['model'],
                         fixtures.MODEL_ID)

    def test_case_copies_isolate_files_metadata_ledgers_and_synthetic_responses(self):
        import os
        import transport_synthetic
        template = self._case_template
        source, _ = template.prepared
        prompt = (source['root'] / 'prompt.txt').read_bytes()
        criterion = copy.deepcopy(source['task']['criteria'][0])
        for index in range(2):
            owner = unittest.FunctionTestCase(lambda: None)
            with tempfile.TemporaryDirectory() as temporary:
                try:
                    case, metadata = fixtures.CaseTemplate.for_test(
                        owner, Path(temporary), self.build, template)
                    self.assertEqual(case['pack'], source['pack'])
                    self.assertEqual(case['task']['criteria'][0], criterion)
                    self.assertEqual((case['root'] / 'prompt.txt').read_bytes(), prompt)
                    self.assertEqual(os.environ['CPB_READS_LEDGER'], str(case['root'] / 'work/reads.jsonl'))
                    self.assertEqual(transport_synthetic._ANSWERED, {})
                    self.assertEqual(transport_synthetic._DELETIONS, {})
                    workflow.read_run(case['root'], metadata['run'])
                    if index == 0:
                        (case['root'] / 'prompt.txt').write_bytes(b'Private test edit.\n')
                        case['task']['criteria'][0]['text'] = 'Private metadata edit.'
                        transport_synthetic._ANSWERED['private'] = {'data': []}
                        transport_synthetic._DELETIONS['private'] = {'deleted': True}
                finally:
                    owner.doCleanups()
        self.assertEqual((source['root'] / 'prompt.txt').read_bytes(), prompt)
        self.assertEqual(source['task']['criteria'][0], criterion)

    def test_declared_input_without_a_pinned_snapshot_stops_derivation_and_names_its_continuation(self):
        import types
        loaded = workflow.read_run(self.root, self.run)
        path = loaded.prepared['task']['delivery']['path']
        self.assertEqual(variation._captured(loaded, path), (self.root / path).read_bytes())
        unpinned = types.SimpleNamespace(evidence=loaded.evidence, prepared={'run': self.run,
            'dependencies': [row for row in loaded.prepared['dependencies'] if row['path'] != path]})
        with self.assertRaises(ProductionError) as caught:
            variation._captured(unpinned, path)
        found = caught.exception.diagnostic.as_dict()
        self.assertEqual((found['code'], found['file'], found['run'], found['pinned']),
                         ('EVIDENCE_SNAPSHOT_MISSING', path, self.run, 0))
        self.assertIn('Prepare a new run', found['required_action'])

    def test_unknown_field_creates_no_run(self):
        with self.assertRaises(ProductionError) as caught:
            self.change({'arbitrary-internal-path': 'not permitted'})
        self.assertEqual(caught.exception.diagnostic.code, 'CHANGES_UNKNOWN_FIELD')
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_wrong_parameter_type_creates_no_run(self):
        with self.assertRaises(ProductionError) as caught:
            self.change({'parameter:steps': 'twenty'})
        self.assertEqual(caught.exception.diagnostic.code, 'CHANGES_TYPE_INVALID')
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_no_op_creates_no_run(self):
        with self.assertRaises(ProductionError) as caught:
            self.change({'parameter:steps': 20})
        self.assertEqual(caught.exception.diagnostic.code, 'CHANGES_NO_OP')
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_prompt_change_requires_real_retrieval_reassessment(self):
        with self.assertRaises(CompilationError) as caught:
            self.change({'prompt': fixtures.PROMPT + ' A small blue square sits on the ground.'})
        self.assertEqual(len(store.runs(self.root)), 1)
        self.assertIn('retrieval', str(caught.exception.report).lower())

    def test_prompt_change_with_explicit_reassessment(self):
        from prompt_retrieval import settle_retrieval_record
        prompt = fixtures.PROMPT + ' The same robot remains alone.'
        record = c.load(self.root / 'retrieval.json')
        # Authored by this test fixture; the runtime never creates this judgment.
        record = settle_retrieval_record(record, prompt=prompt, plot=c.load(self.root / 'plot.json'))
        fixtures.write(self.root / 'reassessed-retrieval.json', record)
        child = self.change({'prompt': prompt, 'retrieval-record': {'path': 'reassessed-retrieval.json'}})
        self.assertEqual(child['request_preview']['prompt'], prompt)

    def prepare_plain_prompt(self):
        import production_reading_scope
        import route_reading
        task = c.load(self.root / 'task.json')
        task['generation'].pop('retrieval_record')
        task['generation'].pop('plot')
        specification = c.load(self.root / 'spec.json')
        specification['render_intent']['prompt_expression'] = 'flat graphic portrait'
        fixtures.write(self.root / 'spec.json', specification)
        authoring_fixtures.bind_work_basis(self.root, task, request='Keep the synthetic portrait and its background.')
        brief = next(row for row in task['sources'] if row['role'] == 'brief' and not row['applications'])
        task['direction']['decisions'][0]['basis'] = [brief['id']]
        plan = self.parent['execution_plan']
        issued = route_reading.issue(task['route'], task['features'], operation='prepare', execution=task['execution'],
            studio=self.root, stream=io.StringIO(), model=plan['model'], service=plan['service'],
            authoring_scope=production_reading_scope.from_task(self.root, task))
        fixtures.write(self.root / task['route_reading'], route_reading.draft_record(issued))
        fixtures.write(self.root / 'literal-task.json', task)
        return workflow.prepare(self.root, 'literal-task.json'), brief

    def test_open_saved_prompt_then_check_the_edited_file_with_its_reading(self):
        import execution_routes
        import route_reading
        parent, brief = self.prepare_plain_prompt()
        count = len(store.runs(self.root))
        destination = 'work/edits/portrait.txt'
        draft = self.root / destination
        cli = ['production_workflow.py', 'variant', '--root', str(self.root), '--from', parent['run']]
        with patch('sys.argv', [*cli, '--draft-prompt', destination, '--fresh-context', '--reason',
                'Use the approved surface.', '--task-id', c.load(self.root / 'task.json')['task_id']]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(production_workflow_cli.main(), 0, output.getvalue())
        opened = json.loads(output.getvalue())
        self.assertEqual(opened['prompt_source'].encode('utf-8'), draft.read_bytes())
        self.assertEqual(opened['prompt_source'], fixtures.PROMPT)
        self.assertEqual(opened['render_expression'], 'flat graphic portrait')
        shown = next(row for row in opened['source_materials'] if row['id'] == brief['id'])
        self.assertEqual(shown['text'], 'Keep the synthetic portrait and its background.')
        self.assertTrue(opened['criteria'])
        self.assertFalse(opened['formal_run_created'])
        self.assertFalse(opened['external_effect'])
        sections = {row['section_id']: row['text'] for row in opened['writing_guidance'] if 'section_id' in row}
        self.assertIn('Write the revised image', sections['write-the-revised-image'])
        self.assertIn('write-visual-instructions', sections)
        action = opened['next_action']['argv']
        preview = opened['preview_action']['argv']
        self.assertNotIn('--prepare', preview)
        self.assertIn('--state-file', preview)
        with self.assertRaisesRegex(ValueError, 'Finish the reading action'):
            route_reading.issued_for_snapshot(self.root, preview[preview.index('--reading-snapshot') + 1])
        with patch('sys.argv', action[1:]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(execution_routes.main(), 0, output.getvalue()[-2000:])
        body, control = output.getvalue().rsplit('\n=== READING CONTROL ===\n', 1)
        self.assertNotIn('#write-the-revised-image | body bytes', body)
        self.assertIn('model-guidance/', body)
        self.assertNotIn('references/runtime/production-diagnostic-navigation#', body)
        controls = json.loads(control)
        self.assertIsNone(controls['next_action'])
        key = controls['reading']['key']
        scope = route_reading.resolve_issuance(key, studio=self.root)['row']['authoring_scope']
        self.assertEqual(scope['profiles'], ['amend-rendition'])
        self.assertEqual(scope['observed_changes'], [])
        prompt = fixtures.PROMPT.replace('plain background', 'matte background')
        draft.write_bytes(prompt.encode('utf-8'))
        with self.assertRaises(FileExistsError):
            variation.draft_prompt(self.root, parent['run'], destination, reading_options={})
        with self.assertRaisesRegex(ValueError, 'Studio work directory'):
            variation.draft_prompt(self.root, parent['run'], 'production/portrait.txt', reading_options={})
        with patch('sys.argv', [*cli, '--draft-prompt', destination, '--prepare']), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            production_workflow_cli.main()
        with patch('sys.argv', preview[1:]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(production_workflow_cli.main(), 0, output.getvalue())
        self.assertEqual(json.loads(output.getvalue())['request_preview']['prompt'], prompt)
        self.assertEqual(len(store.runs(self.root)), count)

    def test_complete_prompt_file_and_stdin_apply_the_same_authored_changes_as_json(self):
        import route_reading
        parent, _ = self.prepare_plain_prompt()
        prompt = fixtures.PROMPT.replace('plain background', 'matte background') + '\r\nA tile reads "caf\u00e9".'
        reason = 'Use the approved background and tile.'
        (self.root / 'prompt.txt').write_bytes(prompt.encode('utf-8-sig'))
        fixtures.write(self.root / 'changes.json', {'changes': {'prompt': prompt}, 'reason': reason})
        with self.assertRaises(CompilationError) as missing:
            variation.derive(self.root, parent['run'], changes_file='changes.json')
        action = missing.exception.report['next_action']['argv']
        reading = route_reading.read_page(studio=self.root, snapshot_id=action[action.index('--snapshot') + 1],
            reading_context=action[action.index('--reading-context') + 1], page_bytes=1000000, stream=io.StringIO())
        key = reading['issued']['reading_key']
        self.assertEqual(reading['issued']['row']['authoring_scope']['observed_changes'], ['rendition.prompt'])
        expected = variation.derive(self.root, parent['run'], changes_file='changes.json', reading_key=key)
        for source in ('prompt.txt', '-'):
            with self.subTest(source=source), patch('sys.argv', ['production_workflow.py', 'variant', '--root',
                    str(self.root), '--from', parent['run'], '--prompt-file', source, '--reason', reason,
                    '--view', 'full', '--reading-key', key]), patch('sys.stdin', io.TextIOWrapper(
                    io.BytesIO(prompt.encode('utf-8')), encoding='utf-8')), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(production_workflow_cli.main(), 0, output.getvalue())
                result = json.loads(output.getvalue())
                self.assertEqual(result['request_preview']['prompt'], prompt)
                self.assertEqual(result['derivation']['changes'], expected['derivation']['changes'])
                self.assertEqual(result['required_checks'], expected['required_checks'])
                self.assertEqual({k: v for k, v in result['request_preview'].items() if k != 'request_id'},
                                 {k: v for k, v in expected['request_preview'].items() if k != 'request_id'})
                self.assertFalse(result['formal_run_created'])

    def test_literal_edit_retains_the_brief_cited_by_the_saved_decision(self):
        import route_reading
        parent, brief = self.prepare_plain_prompt()
        arguments = {'replace_text': ('plain background', 'matte background'), 'reason': 'Use the specified surface.'}
        with self.assertRaises(CompilationError) as gap:
            variation.derive(self.root, parent['run'], **arguments)
        action = gap.exception.report['next_action']['argv']
        snapshot = action[action.index('--snapshot') + 1]
        context = action[action.index('--reading-context') + 1]
        reading = route_reading.read_page(studio=self.root, snapshot_id=snapshot, reading_context=context,
            page_bytes=1000000, stream=io.StringIO())
        self.assertEqual(reading['issued']['row']['authoring_scope']['observed_changes'], ['rendition.passage'])
        child = variation.derive(self.root, parent['run'], **arguments,
                                 reading_key=reading['issued']['reading_key'], prepare=True)
        self.assertEqual(child['request_preview']['prompt'], fixtures.PROMPT.replace('plain background', 'matte background'))
        saved = workflow.read_run(self.root, child['run'])
        cited = next(row for row in saved.prepared['task']['sources'] if row['id'] == brief['id'])
        self.assertEqual(variation._captured(saved, cited['path']), (self.root / brief['path']).read_bytes())
        self.assertEqual(saved.prepared['task']['direction']['decisions'][0]['basis'], [brief['id']])
        self.assertEqual(store.event_rows(self.root, child['run']), [])

    def test_literal_edit_requires_a_unique_saved_passage_and_keeps_retrieval_validation(self):
        for passage in ('portrait missing from the source', 'a', ''):
            with self.subTest(passage=passage), self.assertRaises(ProductionError) as caught:
                variation.derive(self.root, self.run, replace_text=(passage, 'replacement'), reason='Adjust one word.')
            self.assertEqual(caught.exception.diagnostic.code, 'CHANGES_CONFLICT')
        with self.assertRaises(CompilationError) as caught:
            variation.derive(self.root, self.run, replace_text=('plain background', 'matte background'),
                             reason='Use the specified surface.')
        self.assertIn('retrieval', str(caught.exception.report['diagnostics']).lower())
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_repeat_in_new_task_retains_editable_inputs_and_its_verified_reading(self):
        import production_compiler as compiler
        import work_ledger
        source = 'work/fixture-editable.txt'
        original = b'The selected editable input.'
        (self.root / source).write_bytes(original)
        compiled = compiler.compile_task(self.root, 'task.json', source_inputs={source: original}, persist=True)
        parent = compiler.publish_compilation(self.root, compiled)
        (self.root / source).unlink()
        (self.root / 'work/reads.jsonl').unlink()
        work_ledger.suspend(self.root, reason='Continue the fixture in a separate work task.')
        task = work_ledger.begin(self.root, 'Prepare the same input.', ['Verify the saved request.'])
        child = variation.derive(self.root, parent['run'], task_id=task['task_id'], prepare=True)
        grandchild = variation.derive(self.root, child['run'], prepare=True)
        for result in (child, grandchild):
            saved = workflow.read_run(self.root, result['run'])
            self.assertEqual(saved.prepared['task']['task_id'], task['task_id'])
            self.assertIsNone(saved.prepared['task']['authority'])
            self.assertEqual(variation._captured(saved, source), original)
            self.assertEqual(result['execution_plan']['request_sha256'], parent['execution_plan']['request_sha256'])
            self.assertEqual(store.event_rows(self.root, result['run']), [])

    def test_editorial_update_allows_exact_repeat_and_requires_current_variant_reading(self):
        import route_reading
        reading = route_reading.require_task_reading
        def changed_document(path):
            raw = (route_reading.ROOT / path).read_bytes()
            if path == 'knowledge/references/runtime/authoring-work.json':
                document = c.decode(raw)
                for section in document['sections']:
                    section['body'] += '\nUpdated editorial guidance.\n'
                return c.encoded(document)
            return raw
        def current(record, **arguments):
            return reading(record, read_source=changed_document, **arguments)
        from runtime_snapshot import CompileRuntime
        with patch.object(route_reading, 'require_task_reading', side_effect=current):
            with patch.object(CompileRuntime, 'read_guidance', side_effect=AssertionError('repeat opened a guide')), \
                    patch.object(route_reading, '_model_material', side_effect=AssertionError('repeat opened a model card')):
                repeated = variation.derive(self.root, self.run, prepare=True)
            self.assertEqual(repeated['execution_plan']['request_sha256'], self.parent['execution_plan']['request_sha256'])
            self.assertEqual(workflow.read_run(self.root, repeated['run']).prepared['route_reading'],
                             workflow.read_run(self.root, self.run).prepared['route_reading'])
            with self.assertRaises(CompilationError) as gap:
                variation.derive(self.root, self.run, replace_text=('portrait', 'study'), reason='Change the image.')
            self.assertIn('READING_SOURCES_CHANGED', {row['code'] for row in gap.exception.report['diagnostics']})

    def test_declared_task_fields_allow_reassessment_without_an_image(self):
        fields = self.parent['execution_plan']['mutable_fields']
        self.assertTrue({'direction','criteria','source-materials','route-reading',
                         'scene-materials','world-views','moment-views','features',
                         'state-lineage','state-snapshot'} <= set(fields))
        task = copy.deepcopy(workflow.load_run(self.root, self.run)[1]['task'])
        task['direction']['decisions'][0]['note'] = 'An explicitly reassessed synthetic direction.'
        child = self.change({'direction': task['direction']})
        selected = workflow.read_run(self.root, child['run'])
        basis = c.decode(variation._captured(selected, selected.prepared['task']['work_basis']))
        expected = copy.deepcopy(task['direction'])
        expected['basis'] = [ident for ident in expected['basis'] if not ident.startswith('request:')]
        expected['basis'].append('request:' + basis['request_sha256'])
        self.assertEqual(selected.prepared['task']['direction'], expected)
        self.assertFalse(child['authorization_inherited'])

    def test_saved_field_schemas_validate_nested_identity_and_recording_values(self):
        from state_protocol import validate_against_schema
        task = self.identity_task()
        fields = workflow.read_run(self.root, self.run).artifacts['execution-plan.json']['mutable_fields']
        for field, name in [('criteria', 'criteria'), ('source-materials', 'sources'), ('recording', 'recording')]:
            with self.subTest(field=field):
                self.assertEqual(validate_against_schema(task[name], fields[field]['schema']), [])

    def test_cli_reassesses_identity_fields_from_retained_plan_without_changing_parent(self):
        import production_compiler as compiler
        task = self.identity_task()
        fixtures.write(self.root / 'identity-task.json', task)
        schema = c.load(Path(__file__).resolve().parents[1] / 'schemas/authoring/production-task.schema.json')
        # A retained field projection may omit its document context. The new
        # authored values still follow the current complete task contract.
        with patch.object(compiler, 'task_field_schema', side_effect=lambda name: copy.deepcopy(schema['properties'][name])):
            parent = workflow.prepare(self.root, 'identity-task.json')
        before = workflow.load_run(self.root, parent['run'])[1]
        parent_work = c.load(self.root / before['task']['work_basis'])
        parent_request = 'request:' + parent_work['request_sha256']
        plan_path = workflow.run_dir(self.root, parent['run']) / 'execution-plan.json'
        plan_bytes = plan_path.read_bytes()
        for field, name, changed_key in [('criteria', 'criteria', 'text'), ('source-materials', 'sources', 'reason')]:
            with self.subTest(field=field):
                value = copy.deepcopy(task[name])
                value[0][changed_key] += ' The synthetic wording is explicitly reassessed.'
                fixtures.write(self.root / 'changes.json', {'changes': {field: value}, 'reason': 'Synthetic identity reassessment.'})
                output = io.StringIO()
                argv = ['production_workflow.py', 'variant', '--root', str(self.root), '--from', parent['run'],
                        '--changes-file', 'changes.json', '--prepare']
                with patch.object(sys, 'argv', argv), redirect_stdout(output):
                    exit_code = production_workflow_cli.main()
                self.assertEqual(exit_code, 0, output.getvalue())
                child = json.loads(output.getvalue())
                prepared = workflow.load_run(self.root, child['run'])[1]
                if name == 'sources':
                    selected = workflow.read_run(self.root, child['run'])
                    retained = next(row for row in prepared['task']['sources'] if row['id'] == parent_request)
                    self.assertEqual(variation._captured(selected, retained['path']),
                                     parent_work['request'].encode('utf-8'))
                    current_sources = {row['id']: row for row in prepared['task']['sources']
                                       if row.get('applications') and row['id'] != parent_request}
                    expected_sources = {row['id']: row for row in value if row.get('applications')}
                    self.assertEqual(current_sources.keys(), expected_sources.keys())
                    for ident, row in current_sources.items():
                        expected = expected_sources[ident]
                        self.assertEqual({key: item for key, item in row.items() if key not in {'path', 'origin'}},
                                         {key: item for key, item in expected.items() if key not in {'path', 'origin'}})
                        self.assertEqual(variation._captured(selected, row['path']),
                                         (self.root / expected['path']).read_bytes())
                    work = c.decode(variation._captured(selected, prepared['task']['work_basis']))
                    self.assertEqual(work['request'], (self.root / 'changes.json').read_text(encoding='utf-8'))
                else:
                    self.assertEqual(prepared['task'][name], value)
                self.assertEqual(prepared['parent']['run'], parent['run'])
                self.assertEqual(store.event_rows(self.root, child['run']), [])
                self.assertFalse(child['authorization_inherited'])
        self.assertEqual(workflow.load_run(self.root, parent['run'])[1], before)
        self.assertEqual(plan_path.read_bytes(), plan_bytes)
        self.assertEqual(c.load(self.root / 'identity-task.json'), task)

    def test_invalid_nested_identity_values_report_field_errors_without_a_run(self):
        task = self.identity_task()
        criteria = copy.deepcopy(task['criteria'])
        criteria[0]['identity_bindings'][0]['subject_ids'] = [7]
        sources = copy.deepcopy(task['sources'])
        sources[0]['identity']['selectors'] = ['/invalid~2escape']
        conditional = copy.deepcopy(task['criteria'])
        conditional[0]['identity_bindings'][0]['treatment'] = 'authorized-variation'
        for field, value, fragment in [('criteria', criteria, 'subject_ids[0]'),
                                      ('source-materials', sources, 'selectors[0]'),
                                      ('criteria', conditional, '.variation')]:
            with self.subTest(field=field, invalid=fragment):
                with self.assertRaises(ProductionError) as caught:
                    self.change({field: value})
                diagnostic = caught.exception.diagnostic
                self.assertEqual((diagnostic.code, diagnostic.pointer), ('CHANGES_TYPE_INVALID', '$.changes.' + field))
                self.assertIn(fragment, diagnostic.message)
                self.assertIn('expected', diagnostic.required_action)
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_replaced_named_source_is_not_left_pointing_at_the_old_file(self):
        import authoring_work
        task = c.load(self.root/'task.json')
        task['sources'].append({'id':'intent-source','path':'creative-intent.json',
            'role':'intent','disposition':'applied','locator':'whole',
            'reason':'Synthetic authored intention source.'})
        authoring_fixtures.bind_work_basis(self.root, task)
        prior_basis = c.load(self.root / task['work_basis'])
        prior_source = copy.deepcopy(prior_basis['sources']['intent-source'])
        fixtures.write(self.root/'source-task.json', task)
        self.run = workflow.prepare(self.root, 'source-task.json')['run']
        fixtures.write(self.root/'new-intent.json', {'image_promise':'Reassessed synthetic protocol demonstration.'})
        (self.root/'creative-intent.json').unlink()
        child = self.change({'creative-intent':{'path':'new-intent.json'}})
        prepared = workflow.load_run(self.root, child['run'])[1]
        selected = next(x for x in prepared['task']['sources'] if x['id']=='intent-source')
        self.assertEqual(variation._captured(workflow.read_run(self.root, child['run']), selected['path']),
                         (self.root / 'new-intent.json').read_bytes())
        work = c.decode(variation._captured(workflow.read_run(self.root, child['run']), prepared['task']['work_basis']))
        self.assertEqual(work['operation'], 'amend')
        self.assertEqual(work['request'], (self.root / 'changes.json').read_text(encoding='utf-8'))
        self.assertEqual(work['baseline']['task'], task)
        self.assertEqual(authoring_work.source_bytes(work['sources']['intent-source']),
                         (self.root / 'new-intent.json').read_bytes())
        self.assertIn(prior_source, list(work['sources'].values()))
        self.assertEqual(work['applications']['intent-source']['source'], 'intent-source')
        self.assertNotIn('creative-intent.json', {d['path'] for d in prepared['dependencies'] if d['space']=='studio'})

    def test_specification_edit_updates_the_applied_definition_and_retains_its_original(self):
        import authoring_work
        before = workflow.read_run(self.root, self.run)
        original = c.decode(variation._captured(before, before.prepared['task']['work_basis']))
        original_definition = copy.deepcopy(original['sources']['task-subject:robot'])
        specification = c.load(self.root / 'spec.json')
        specification['subjects'][0]['identity'] = ['A synthetic robot with a segmented bronze chest plate.']
        fixtures.write(self.root / 'revised-specification.json', specification)
        child = self.change({'production-spec': {'path': 'revised-specification.json'}})
        saved = workflow.read_run(self.root, child['run'])
        basis = c.decode(variation._captured(saved, saved.prepared['task']['work_basis']))
        application = basis['applications'][basis['subjects']['robot'][0]]
        self.assertEqual(authoring_work.source_value(basis['sources'][application['source']], application['pointer']),
                         specification['subjects'][0]['identity'])
        self.assertIn(original_definition, list(basis['sources'].values()))
        self.assertNotEqual(basis['baseline']['documents']['production_spec']['subjects'][0]['identity'],
                            specification['subjects'][0]['identity'])
        self.assertEqual(workflow.read_run(self.root, self.run).prepared, before.prepared)

    def test_repeat_mismatch_does_not_publish_a_run(self):
        import production_compiler as compiler
        original = compiler.compile_task
        def changed(*args, **kwargs):
            result = original(*args, **kwargs)
            result.consumer['instructions'] = 'A different synthetic delivery.'
            return result
        with patch.object(compiler, 'compile_task', side_effect=changed):
            with self.assertRaisesRegex(ProductionError, 'REPEAT_INPUT_MISMATCH'):
                variation.derive(self.root, self.run, prepare=True)
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_parent_decisions_cannot_authorize_repeat(self):
        from test_production_execution import decisions
        path = decisions(self.root, self.run)
        child = variation.derive(self.root, self.run, prepare=True)
        with self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, child['run'], decisions_file=path)
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
        self.assertEqual(store.event_rows(self.root, child['run']), [])

    def test_missing_media_path_creates_no_run(self):
        with self.assertRaises(ProductionError) as caught:
            self.change({'references': {'path': 'missing-reference.json'}})
        diagnostic = caught.exception.diagnostic
        self.assertEqual((diagnostic.code, diagnostic.pointer, diagnostic.file),
                         ('CHANGES_PATH_INVALID', '$.changes.references.path', 'missing-reference.json'))
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_every_invalid_field_is_reported_at_once(self):
        with self.assertRaises(ProductionError) as caught:
            self.change({'parameter:steps': 'twenty', 'arbitrary-internal-path': 1})
        rows = caught.exception.diagnostic.details['diagnostics']
        # The fixture writes keys in sorted order; problems follow the file order.
        self.assertEqual([(row['code'], row['pointer']) for row in rows],
                         [('CHANGES_UNKNOWN_FIELD', '$.changes.arbitrary-internal-path'),
                          ('CHANGES_TYPE_INVALID', '$.changes.parameter:steps')])
        self.assertEqual(caught.exception.diagnostic.code, 'CHANGES_UNKNOWN_FIELD')
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_equal_json_in_the_same_directory_is_no_change(self):
        intent = c.load(self.root / 'creative-intent.json')
        (self.root / 'same-intent.json').write_text(json.dumps(intent, indent=4), encoding='utf-8')
        with self.assertRaises(ProductionError) as caught:
            self.change({'creative-intent': {'path': 'same-intent.json'}})
        self.assertEqual((caught.exception.diagnostic.code, caught.exception.diagnostic.pointer),
                         ('CHANGES_NO_OP', '$.changes.creative-intent'))

    def test_changes_from_stdin_equal_changes_from_a_file(self):
        value = {'changes': {'parameter:steps': 22}, 'reason': 'Explicit synthetic input variation.'}
        fixtures.write(self.root / 'changes.json', value)
        from_file = variation.derive(self.root, self.run, changes_file='changes.json')
        with patch('sys.stdin', io.TextIOWrapper(io.BytesIO(c.encoded(value)), encoding='utf-8')):
            from_stdin = variation.derive(self.root, self.run, changes_file='-')
        request = lambda result: {key: value for key, value in result['request_preview'].items() if key != 'request_id'}
        self.assertEqual(request(from_stdin), request(from_file))
        self.assertEqual(from_stdin['derivation']['changes'], from_file['derivation']['changes'])
        self.assertFalse(from_stdin['formal_run_created'])

    def test_target_fields_are_changed_by_retarget(self):
        specification = c.load(self.root / 'spec.json')
        specification['target_model'] = fixtures.ALTERNATE_MODEL_ID
        fixtures.write(self.root / 'other-spec.json', specification)
        for change, pointer in (({'model': fixtures.ALTERNATE_MODEL_ID}, '$.changes.model'),
                                ({'production-spec': {'path': 'other-spec.json'}}, '$.changes.production-spec.path')):
            with self.subTest(pointer=pointer):
                with self.assertRaises(ProductionError) as caught:
                    self.change(change)
                diagnostic = caught.exception.diagnostic
                self.assertEqual((diagnostic.code, diagnostic.pointer), ('TARGET_CHANGE_REQUIRED', pointer))
                self.assertIn('retarget --root', diagnostic.required_action)
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_transport_mode_change_is_revalidated_before_any_run(self):
        with self.assertRaises(CompilationError) as caught:
            self.change({'execution-mode': 'reference-guided'})
        self.assertIn('reference', json.dumps(caught.exception.report['diagnostics']).lower())
        self.assertEqual(len(store.runs(self.root)), 1)
        with self.assertRaises(ProductionError) as caught:
            self.change({'references': None})
        self.assertEqual((caught.exception.diagnostic.code, caught.exception.diagnostic.pointer),
                         ('CHANGES_NO_OP', '$.changes.references'))

    def test_observed_candidate_and_its_review_are_the_recorded_basis(self):
        from test_production_execution import decisions
        result = execution.execute(self.root, self.run, decisions_file=decisions(self.root, self.run))
        candidate = result['runs'][0]['candidates'][0]
        review = workflow.draft_review(self.root, self.run, candidate)
        review.update(reviewer='Synthetic fixture reviewer - not user approval',
            observations=[{'evidence': 'candidate', 'locator': {'kind': 'whole'},
                'observation': 'The local fixture is a decoded 32 by 32 PNG.',
                'interpretation': 'Synthetic protocol assertion only; no model quality is assessed.',
                'limitations': ['Only the local fixture is examined.']}],
            checks=[{'criterion': 'output', 'verdict': 'pass', 'observation_indices': [0],
                     'reason': 'Explicit synthetic fixture decision.'}],
            conclusion='Synthetic fixture review.', unresolved=[])
        fixtures.write(self.root / 'review.json', review)
        recorded = workflow.review(self.root, self.run, 'review.json')
        fixtures.write(self.root / 'changes.json', {'changes': {'parameter:steps': 22}, 'reason': 'Answer the reviewed synthetic candidate.'})
        child = variation.derive(self.root, self.run, changes_file='changes.json', prepare=True, candidates=[candidate])
        prepared = workflow.load_run(self.root, child['run'])[1]
        self.assertEqual(prepared['parent']['basis'], [{'candidate': candidate, 'review': recorded['sha256']}])

    def test_unknown_candidate_creates_no_input(self):
        fixtures.write(self.root / 'changes.json', {'changes': {'parameter:steps': 22}, 'reason': 'Synthetic change.'})
        with self.assertRaises(ProductionError) as caught:
            variation.derive(self.root, self.run, changes_file='changes.json', prepare=True, candidates=['f' * 64])
        self.assertEqual(caught.exception.diagnostic.code, 'CANDIDATE_NOT_FOUND')
        self.assertFalse((self.root / 'production' / 'inputs').exists())
        self.assertEqual(len(store.runs(self.root)), 1)

    def test_derived_inputs_are_published_inside_the_new_run(self):
        child = self.change({'parameter:steps': 22})
        prepared = workflow.load_run(self.root, child['run'])[1]
        prefix = f"production/runs/{child['run']}/inputs/"
        self.assertTrue(prepared['task_path'].startswith(prefix))
        owned = {d['path']: d['space'] for d in prepared['dependencies'] if d['path'].startswith(prefix)}
        expected = {prefix + 'task.json', prefix + 'parameters.json', prepared['task']['work_basis']}
        for source in prepared['task']['sources']:
            expected.add(source['path'])
            if source.get('origin') is not None:
                expected.add(source['origin']['path'])
        self.assertEqual(owned, {path: 'task-source' for path in expected})
        basis = c.load(self.root / prepared['task']['work_basis'])
        self.assertEqual(basis['request'], (self.root / 'changes.json').read_text(encoding='utf-8'))
        self.assertEqual(basis['baseline']['documents']['parameters']['steps'], 20)
        self.assertEqual(c.load(self.root / prefix / 'parameters.json')['steps'], 22)
        self.assertEqual(c.load(self.root / prefix / 'requested-changes.json')['changes'], {'parameter:steps': 22})
        workflow.assert_current(self.root, child['run'])
        repeated = variation.derive(self.root, child['run'], prepare=True)
        self.assertEqual(repeated['input_sha256'], child['input_sha256'])
        self.assertFalse((self.root / 'production' / 'inputs').exists())

    def test_unprepared_and_failed_derivations_leave_no_inputs(self):
        fixtures.write(self.root / 'changes.json', {'changes': {'parameter:steps': 22}, 'reason': 'Synthetic check only.'})
        checked = variation.derive(self.root, self.run, changes_file='changes.json')
        self.assertIsNone(checked['run']);self.assertIsNone(checked['execution_plan']['run'])
        with self.assertRaises(CompilationError):
            self.change({'prompt': fixtures.PROMPT + ' A small blue square sits on the ground.'})
        self.assertFalse((self.root / 'production' / 'inputs').exists())
        self.assertEqual(len(store.runs(self.root)), 1)
        staged = [path for path in (self.root / 'production' / 'staging').iterdir() if (path / 'failure.json').is_file()]
        self.assertEqual(len(staged), 1)
        self.assertTrue((staged[0] / 'inputs' / 'prompt.txt').is_file())

    def test_a_run_without_references_gains_a_prepared_reference_set(self):
        from generation_references import prepare_references
        from transport_synthetic import _png
        c.atomic(self.root / 'variants/palette.png', _png(32, 32, b'\x50\x78\xa0'))
        references = prepare_references([{'role': 'palette', 'source': {'kind': 'supplied-file', 'reference_id': 'synthetic-palette',
            'resolved_path': str(self.root / 'variants/palette.png')}}], model=fixtures.MODEL_ID,
            output_dir=self.root / 'variants/reference-preparation')
        fixtures.write(self.root / 'variants/references.json', references)
        child = self.change(self.reference_changes(references, 'variants/references.json'))
        self.assertEqual(len(child['request_preview']['inputs']['references']), 1)
        draft = variation.draft_prompt(self.root, child['run'], 'work/palette.txt', reading_options={})
        image, = draft['reference_images']
        self.assertEqual(image['attachment_number'], 1)
        displayed = Path(image['file'])
        self.assertTrue(displayed.is_relative_to(workflow.run_dir(self.root, child['run'])))
        self.assertEqual(displayed.read_bytes(), (self.root / 'variants/palette.png').read_bytes())
        self.assertEqual(len(list(workflow.run_dir(self.root, child['run']).glob('package.*.references'))), 1)
        self.assertNotIn('inputs', self.parent['request_preview'])

    def test_review_retains_shared_carrier_scopes_after_original_sources_are_removed(self):
        import shutil
        import production_evidence as media
        from generation_references import prepare_references
        from test_production_execution import decisions
        from transport_synthetic import _png
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">'
               '<path d="M0 0H32V32H0Z" fill="#5078a0"/></svg>').encode('utf-8')
        for name, mode, suffix, raw in (
            ('raster', 'multi-image', '.png', _png(32, 32, b'\x50\x78\xa0')),
            ('vector', 'multi-image', '.svg', svg),
            ('board', 'single-board', '.svg', svg),
        ):
            with self.subTest(name=name):
                folder = self.root / 'variants' / name
                source = folder / ('source' + suffix)
                c.atomic(source, raw)
                selections = [{'role': role,
                    'source': {'kind': 'supplied-file', 'reference_id': name + '-' + role,
                               'resolved_path': str(source)},
                    'subject_uses': [{'subject_id': 'robot', 'use': use, 'priority': 0}]}
                    for role, use in (('palette', 'local-color'), ('finish', 'surface-finish'))]
                references = prepare_references(selections, model=fixtures.MODEL_ID,
                    output_dir=folder / 'prepared', max_side=64, transport_mode=mode)
                fixtures.write(folder / 'references.json', references)
                child = self.change(self.reference_changes(references,
                    (folder / 'references.json').relative_to(self.root).as_posix()))
                run = child['run']
                result = execution.execute(self.root, run, decisions_file=decisions(self.root, run))
                self.assertTrue(result['execution_completed'], result.get('warnings'))
                candidate = result['runs'][0]['candidates'][0]
                directory, _, consumer, _ = workflow.load_run(self.root, run)
                self.assertNotIn('image_input', consumer)
                prepared = c.load(directory / 'package.json')['prepared_reference_set']
                shutil.rmtree(folder)
                draft = workflow.draft_review(self.root, run, candidate)
                basis_evidence = workflow.review_basis(self.root, run, candidate)['evidence']
                evidence_by_id = {item['id']: item for item in basis_evidence}
                self.assertIn('authoring-work', evidence_by_id)
                self.assertEqual(c.read(c.local(self.root, evidence_by_id['task-source:brief']['path'])),
                                 c.read(self.root / 'brief.md'))
                evidence = [item for item in basis_evidence if item['id'].startswith('delivered-reference:')]
                self.assertEqual([item['id'] for item in evidence],
                    ['delivered-reference:1', 'delivered-reference:2'])
                self.assertEqual(len({item['path'] for item in evidence}), 1)
                self.assertEqual(draft['observations'], [])
                self.assertTrue(all(check['verdict'] == 'not-assessed' for check in draft['checks']))
                assignments = [json.loads(item['relation'].split(': ', 1)[1]) for item in evidence]
                self.assertEqual([item['delivery']['attachment_number'] for item in assignments], [1, 1])
                self.assertEqual([item['delivery']['role'] for item in assignments], ['palette', 'finish'])
                for index, (item, assignment) in enumerate(zip(evidence, assignments, strict=True)):
                    selected = prepared['selected_references'][index]
                    self.assertEqual(assignment['source'], selected['source'])
                    self.assertEqual(assignment['derivation'], selected['transport']['derivation'])
                    self.assertEqual(assignment['delivery']['subject_uses'], selections[index]['subject_uses'])
                    self.assertEqual(assignment['delivery']['controls'], selected['authority']['controls'])
                    self.assertEqual(assignment['delivery']['must_not_control'], selected['authority']['must_not_control'])
                    pixels = c.read(c.local(self.root, item['path']))
                    measured = media.inspect(pixels, item['kind'])
                    self.assertEqual(measured['format'], 'PNG')
                    carrier = prepared['single_board'] if mode == 'single-board' else selected['transport']
                    self.assertEqual(c.digest(pixels), carrier['sha256'])
                    if suffix == '.svg':
                        self.assertEqual(assignment['source']['media_type'], 'image/svg+xml')
                        self.assertNotEqual(c.digest(pixels), assignment['source']['sha256'])
                    region = assignment['delivery']['region_pixels']
                    if mode == 'single-board':
                        self.assertEqual(region, prepared['single_board']['panels'][index]['box'])
                        locator = {'kind': 'image-region', 'x': region['x'] / measured['width'],
                            'y': region['y'] / measured['height'], 'width': region['width'] / measured['width'],
                            'height': region['height'] / measured['height']}
                    else:
                        self.assertIsNone(region)
                        locator = {'kind': 'whole'}
                    draft['observations'].append({'evidence': item['id'], 'locator': locator,
                        'observation': 'The saved synthetic reference carrier is a readable PNG.',
                        'interpretation': 'This observation concerns the declared ' + assignment['delivery']['role'] + ' use.',
                        'limitations': ['Candidate quality has not been assessed.']})
                draft.update(reviewer='Synthetic carrier reviewer',
                             conclusion='Prepared delivery remains inspectable within each source assignment.')
                fixtures.write(self.root / 'review.json', draft)
                recorded = workflow.review(self.root, run, 'review.json')
                self.assertEqual(recorded['data']['review']['evidence'], basis_evidence)
                self.assertEqual(len(recorded['data']['review']['observations']), 2)

    def test_changed_unreplaced_source_uses_the_selected_parent_revision(self):
        parent = workflow.read_run(self.root, self.run)
        original = variation._captured(parent, 'creative-intent.json')
        fixtures.write(self.root / 'creative-intent.json', {'image_promise': 'A different current author intent.'})
        current = (self.root / 'creative-intent.json').read_bytes()
        child = self.change({'parameter:steps': 22})
        self.assertEqual(variation._captured(workflow.read_run(self.root, child['run']), 'creative-intent.json'), original)
        self.assertEqual((self.root / 'creative-intent.json').read_bytes(), current)
        self.assertEqual(workflow.read_run(self.root, self.run).prepared, parent.prepared)

    def test_repeat_uses_captured_sources_after_original_files_disappear(self):
        parent = workflow.read_run(self.root, self.run)
        removed = []
        for row in parent.prepared['dependencies']:
            if row['space'] == 'studio' and row['path'] != 'work/reads.jsonl':
                selected = self.root / row['path']
                if selected.is_file():
                    selected.unlink()
                    removed.append(selected)
        child = variation.derive(self.root, self.run, prepare=True)
        self.assertEqual(child['input_sha256'], self.parent['input_sha256'])
        self.assertEqual(child['execution_plan']['request_sha256'], self.parent['execution_plan']['request_sha256'])
        self.assertTrue(removed)
        self.assertTrue(all(not path.exists() for path in removed))
        self.assertEqual(store.event_rows(self.root, child['run']), [])

    def test_explicit_document_replacement_uses_current_bytes_at_the_same_path(self):
        original = c.load(self.root / 'creative-intent.json')
        current = {**original, 'image_promise': 'The authored synthetic character has a deliberately revised image promise.'}
        fixtures.write(self.root / 'creative-intent.json', current)
        child = self.change({'creative-intent': {'path': 'creative-intent.json'}})
        selected = c.decode(variation._captured(workflow.read_run(self.root, child['run']), 'creative-intent.json'))
        self.assertEqual(selected, current)
        self.assertEqual(c.decode(variation._captured(workflow.read_run(self.root, self.run), 'creative-intent.json')), original)

    def test_reopened_choices_explicitly_reselect_current_original_source(self):
        import authoring_work
        task = c.load(self.root / 'task.json')
        task['sources'].append({'id': 'auxiliary-source', 'path': 'source.bin', 'role': 'design',
            'disposition': 'applied', 'locator': 'whole file', 'reason': 'Explicit synthetic source selection.'})
        fixtures.write(self.root / 'source.bin', 'Original selected content.\n')
        original = (self.root / 'source.bin').read_bytes()
        authoring_fixtures.bind_work_basis(self.root, task)
        original_path = next(row['path'] for row in task['sources'] if row['id'] == 'auxiliary-source')
        fixtures.write(self.root / 'source-task.json', task)
        parent = workflow.prepare(self.root, 'source-task.json')
        parent_prepared = workflow.read_run(self.root, parent['run']).prepared
        fixtures.write(self.root / 'source.bin', 'Current content explicitly selected for this draft.\n')
        current = (self.root / 'source.bin').read_bytes()
        draft = authoring_fixtures.authoring_inputs(self.root, None, 'work/reselect-source', from_run=parent['run'])
        choices = draft['choices']
        row = next(row for row in choices['authoring']['task']['sources'] if row['id'] == 'auxiliary-source')
        restored_path = row['path']
        self.assertEqual((self.root / restored_path).read_bytes(), original)
        basis = authoring_fixtures.acquire_application(self.root, draft['choices_file'],
            'current-auxiliary-source', current.decode('utf-8'), application='auxiliary-source')
        self.assertEqual(authoring_work.source_bytes(basis['sources']['auxiliary-source']), original)
        child = workflow.prepare(self.root, choices=draft['choices_file'])
        saved = workflow.read_run(self.root, child['run'])
        applied = next(row for row in saved.prepared['task']['sources'] if row['id'] == 'current-auxiliary-source')
        self.assertEqual(variation._captured(saved, applied['path']), current)
        saved_basis = c.decode(variation._captured(saved, draft['authoring_work']['basis']))
        self.assertEqual(authoring_work.source_bytes(saved_basis['sources']['auxiliary-source']), original)
        self.assertEqual(saved_basis['applications']['auxiliary-source']['source'], 'current-auxiliary-source')
        self.assertEqual(variation._captured(workflow.read_run(self.root, parent['run']), original_path), original)
        self.assertEqual(workflow.read_run(self.root, parent['run']).prepared, parent_prepared)
        self.assertEqual((self.root / restored_path).read_bytes(), original)
        self.assertEqual((self.root / 'source.bin').read_bytes(), current)

    def test_reopened_validation_retains_its_nested_graph_and_selects_current_replacements(self):
        import shutil
        import production_inputs
        import production_saved_inputs
        from input_evidence import InputEvidence
        parent = workflow.read_run(self.root, self.run)
        record = parent.artifacts['package.json']['request_validation']
        graph = {row['path']: parent.evidence.read(row['sha256'])
                 for row in parent.prepared['dependencies'] if row['path'].startswith('synthetic-validation/')}
        policy_path = record['execution_policy']['path']
        policy = c.decode(graph[policy_path])
        basis_path = policy['basis']['path']
        shutil.rmtree(self.root / 'synthetic-validation')
        draft = authoring_fixtures.authoring_inputs(self.root, None, 'work/retained-validation', from_run=self.run)
        self.assertEqual(draft['choices']['validation']['execution_policy'], '@run/' + self.run + '/' + policy_path)
        child = workflow.prepare(self.root, choices=draft['choices_file'])
        saved = workflow.read_run(self.root, child['run'])
        snapshots = saved.artifacts['package.json']['input_snapshots']
        self.assertEqual(InputEvidence._decode(snapshots['@run/' + self.run + '/' + basis_path]), graph[basis_path])
        self.assertFalse((self.root / 'synthetic-validation').exists())

        # Reopening this child consumes the graph it already owns. The named
        # source keeps its identity without rereading an ancestor publication.
        again = authoring_fixtures.authoring_inputs(self.root, None, 'work/validation-again', from_run=child['run'])
        with patch.object(production_saved_inputs, 'read_named', side_effect=AssertionError('ancestor source reread')):
            grandchild = workflow.prepare(self.root, choices=again['choices_file'])
        self.assertTrue(grandchild['formal_run_created'])
        self.assertEqual(again['choices']['validation'], draft['choices']['validation'])

        for path, raw in graph.items():
            c.atomic(self.root / path, raw)
        current_basis = b'Explicitly selected current synthetic interface evidence.\n'
        fixtures.write(self.root / basis_path, current_basis.decode('utf-8'))
        reference_path = policy['reference_instruction_transport']['contract']['path']
        reference = c.decode(graph[reference_path])
        reference['basis']['sha256'] = c.digest(current_basis)
        fixtures.write(self.root / reference_path, reference)
        policy['basis']['sha256'] = c.digest(current_basis)
        policy['reference_instruction_transport']['contract']['sha256'] = c.digest(c.encoded(reference))
        fixtures.write(self.root / policy_path, policy)
        choices = c.load(self.root / draft['choices_file'])
        choices['validation']['execution_policy'] = policy_path
        fixtures.write(self.root / draft['choices_file'], choices)
        changed = workflow.prepare(self.root, choices=draft['choices_file'])
        current = workflow.read_run(self.root, changed['run']).artifacts['package.json']
        self.assertEqual(current['request_validation']['execution_policy']['path'], policy_path)
        self.assertEqual(InputEvidence._decode(current['input_snapshots'][basis_path]), current_basis)
        self.assertEqual(parent.evidence.read(c.digest(graph[basis_path])), graph[basis_path])

    def test_retained_reference_graph_survives_removal_and_explicit_replacement_uses_current_media(self):
        import shutil
        from generation_references import prepare_references
        from transport_synthetic import _png
        folder = self.root / 'reference-revision'
        path = folder / 'source.png'
        old = _png(32, 32, b'\x50\x78\xa0')
        c.atomic(path, old)
        def reference_document(output):
            return prepare_references([{'role': 'palette', 'source': {'kind': 'supplied-file',
                'reference_id': 'synthetic-palette', 'resolved_path': str(path)}}],
                model=fixtures.MODEL_ID, output_dir=output)
        references = reference_document(folder / 'prepared')
        fixtures.write(folder / 'references.json', references)
        parent = self.change(self.reference_changes(references, 'reference-revision/references.json'))
        parent_run = parent['run']
        parent_prepared = workflow.read_run(self.root, parent_run).prepared
        shutil.rmtree(folder)
        try:
            repeated = variation.derive(self.root, parent_run, prepare=True)
        except CompilationError as exc:
            self.fail(json.dumps(exc.report['diagnostics'], indent=2))
        self.assertEqual(repeated['input_sha256'], parent['input_sha256'])
        repeated_set = workflow.read_run(self.root, repeated['run']).artifacts['package.json']['prepared_reference_set']
        self.assertEqual(repeated_set['selected_references'][0]['source']['sha256'], c.digest(old))
        self.assertFalse(folder.exists())
        import route_reading
        draft = variation.draft_prompt(self.root, parent_run, 'work/retained/prompt.txt', reading_options={})
        action = draft['next_action']['argv']
        reading = route_reading.read_page(studio=self.root, snapshot_id=action[action.index('--snapshot') + 1],
            reading_context=action[action.index('--reading-context') + 1], page_bytes=1000000, stream=io.StringIO())
        self.assertEqual(reading['issued']['row']['authoring_scope']['profiles'], ['amend-rendition'])
        self.assertFalse(folder.exists())
        new = _png(32, 32, b'\xa0\x78\x50')
        c.atomic(path, new)
        fixtures.write(folder / 'references.json', reference_document(folder / 'new-prepared'))
        fixtures.write(self.root / 'changes.json', {'changes': {'references': {'path': 'reference-revision/references.json'}},
            'reason': 'Select the current source revision explicitly.'})
        changed = variation.derive(self.root, parent_run, changes_file='changes.json', prepare=True)
        changed_set = workflow.read_run(self.root, changed['run']).artifacts['package.json']['prepared_reference_set']
        self.assertEqual(changed_set['selected_references'][0]['source']['sha256'], c.digest(new))
        self.assertEqual(workflow.read_run(self.root, parent_run).prepared, parent_prepared)

    def test_changed_installation_is_a_notice_for_a_variant_and_a_repeat(self):
        import shutil
        installation = Path(self.temp.name) / 'installation'
        pinned = workflow.read_run(self.root, self.run).implementation_dependencies
        for source in pinned:
            target = installation / source['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(workflow.ROOT / source['path'], target)
        # A schema is pinned by content, and the implementation index names it without a digest.
        changed = next(source['path'] for source in pinned if source['path'].startswith('schemas/'))
        schema = installation / changed
        schema.write_bytes(schema.read_bytes() + b'\n')
        with patch.object(workflow, 'ROOT', installation):
            varied = self.change({'parameter:steps': 22})
            repeated = variation.derive(self.root, self.run, prepare=True)
        for result in (varied, repeated):
            [notice] = result['runtime_warnings']
            self.assertEqual((notice['code'], notice['severity'], notice['file']),
                             ('IMPLEMENTATION_CHANGED', 'warning', changed))
        self.assertEqual(len(store.runs(self.root)), 3)


class RetainedUpscaleTests(unittest.TestCase):
    def test_repeat_keeps_upscale_source_and_validation_after_original_removal(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            self.enterContext(patch.dict(os.environ, {
                'CPB_READS_LEDGER': str(base / 'studio/work/reads.jsonl')}))
            root = fixtures.create(base / 'studio', base / 'runtime', with_upscale=True)['root']
            parent = workflow.prepare(root, fixtures.upscale_task(root))
            loaded = workflow.read_run(root, parent['run'])
            removed = []
            for source in loaded.prepared['dependencies']:
                path = root / source['path']
                if source['space'] == 'studio' and path.is_file() and source['path'] != 'work/reads.jsonl':
                    path.unlink()
                    removed.append(path)
            child = variation.derive(root, parent['run'], prepare=True)
            self.assertEqual(child['input_sha256'], parent['input_sha256'])
            self.assertEqual(child['execution_plan']['request_sha256'], parent['execution_plan']['request_sha256'])
            self.assertTrue(all(not path.exists() for path in removed))
            self.assertEqual(store.event_rows(root, child['run']), [])


class HierarchicalParameterTests(unittest.TestCase):
    def test_nested_control_is_changed_without_a_literal_dotted_key(self):
        import pack_manager
        original=fixtures.create_pack
        def nested(path,**kwargs):
            result=original(path,**kwargs);document=c.load(path/'records/models.json')
            for model in document['records']:
                for profile in [model['execution_profile'],*[offering['execution_profile'] for offering in model['offerings']]]:
                    for mode in profile['modes'].values():
                        control=mode['controls'].pop('settings')
                        control['schema']={'type':'integer','minimum':1,'maximum':10}
                        mode['controls']['settings.guidance']=control
            fixtures.write(path/'records/models.json',document);pack_manager.write_lock(path)
            return result
        with tempfile.TemporaryDirectory() as temporary,patch.object(fixtures,'create_pack',side_effect=nested):
            self.enterContext(patch.dict(os.environ, {
                'CPB_READS_LEDGER': str(Path(temporary) / 'studio/work/reads.jsonl')}))
            base=Path(temporary);root=fixtures.create(base/'studio',base/'runtime')['root']
            params=c.load(root/'parameters.json');params['settings']={'guidance':2};fixtures.write(root/'parameters.json',params)
            parent=workflow.prepare(root,'task.json')
            fixtures.write(root/'changes.json',{'changes':{'parameter:settings.guidance':3},'reason':'Synthetic nested control change.'})
            child=variation.derive(root,parent['run'],changes_file='changes.json',prepare=True)
            self.assertEqual(child['request_preview']['settings']['guidance'],3)
            self.assertNotIn('settings.guidance',child['request_preview'])
            self.assertEqual(parent['request_preview']['settings']['guidance'],2)
            self.assertEqual(store.event_rows(root,child['run']),[])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
