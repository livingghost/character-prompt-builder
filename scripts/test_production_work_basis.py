"""Complete task publication consumes the actual common authoring work."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import authoring_work
import execution_contract as c
import production_compiler as compiler
import production_authoring
import production_authoring_work
import production_fixtures as fixtures
import production_inputs
import production_operations as workflow
import production_plan
import work_ledger
from production_diagnostics import ProductionError


class TaskWorkBasisTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root = base / 'studio'
        self.root.mkdir()
        self.enterContext(fixtures.scratch_home(base / 'home'))
        task = work_ledger.begin(self.root, 'Develop the shell observer.', ['Compose'])
        self.request = 'Show the shell observer crossing the gap.'
        fixtures.current_request(self.root, self.request)
        self.task = {'task_id': task['task_id'], 'route': 'development', 'features': [], 'sources': [],
            'delivery': {'path': 'prompt.txt', 'translation_notes': 'Use the authored scene.'},
            'criteria': [{'id': 'scene', 'strength': 'hard', 'text': 'The observer crosses the gap.'}],
            'world_views': []}
        fixtures.task(self.root, self.task, focus='character')
        (self.root / 'prompt.txt').write_text('The shell observer braces its rim across the gap.', encoding='utf-8')
        self.write_task()

    def write_task(self):
        (self.root / 'task.json').write_bytes(c.encoded(self.task))

    def define(self):
        value = {'identity': {'body': 'An articulated shell with an inset sensing ring.'},
                 'prior_scene': {'view': 'A cabinet study from above.'}}
        (self.root / 'definition.json').write_bytes(c.encoded(value))
        self.task['sources'].append({'id': 'observer-definition', 'path': 'definition.json',
            'role': 'definition', 'disposition': 'applied', 'locator': '/identity',
            'reason': 'The current definition of the observer.',
            'applications': [{'id': 'observer', 'pointer': '/identity',
                              'subjects': ['observer'], 'requirement': False}]})
        fixtures.bind_work_basis(self.root, self.task, focus='character')
        self.write_task()
        return value

    def compilation(self):
        result = compiler.compile_task(self.root, 'task.json')
        if result.directory is not None:
            import shutil
            self.addCleanup(shutil.rmtree, result.directory, ignore_errors=True)
        return result

    def test_partial_character_definition_can_be_completed_before_raw_publication(self):
        workflow.validate_task(self.task)
        partial = self.compilation()
        self.assertFalse(partial.report['publishable'])
        self.assertIn('AUTHORING_WORK_INCOMPLETE', {row['code'] for row in partial.report['diagnostics']})
        self.define()
        completed = workflow.prepare(self.root, 'task.json')
        saved = workflow.read_run(self.root, completed['run'])
        path = saved.prepared['task']['work_basis']
        dependency = next(row for row in saved.prepared['dependencies'] if row['path'] == path)
        self.assertEqual(saved.evidence.read(dependency['sha256']), (self.root / path).read_bytes())
        self.assertEqual(saved.consumer['instructions'], (self.root / 'prompt.txt').read_text(encoding='utf-8'))

    def test_shape_allows_unselected_basis_and_completion_names_its_owner(self):
        self.task.pop('work_basis')
        self.write_task()
        workflow.validate_task(self.task)
        result = self.compilation()
        diagnostic = next(row for row in result.report['diagnostics'] if row['code'] == 'AUTHORING_WORK_INCOMPLETE')
        self.assertEqual(diagnostic['pointer'], '$.work_basis')
        self.assertIn('extract WORK --basis', diagnostic['required_action'])
        self.assertFalse(result.report['formal_run_created'])

    def test_current_request_is_acquired_before_completion(self):
        self.define()
        path = self.root / self.task['work_basis']
        basis = authoring_work.revise_basis(c.load(path), request=None)
        path.write_bytes(c.encoded(basis))
        result = self.compilation()
        self.assertFalse(result.report['publishable'])
        self.assertIn('AUTHORING_WORK_INCOMPLETE', {row['code'] for row in result.report['diagnostics']})

    def test_explicit_supporting_setting_can_complete_without_a_character(self):
        self.request = 'Prepare only the empty station platform that supports the later character scene.'
        fixtures.bind_work_basis(self.root, self.task, request=self.request, focus='supporting-setting')
        (self.root / 'prompt.txt').write_text('An empty station platform under a glass roof.', encoding='utf-8')
        self.write_task()
        result = self.compilation()
        self.assertTrue(result.report['publishable'], result.report)
        basis = c.load(self.root / self.task['work_basis'])
        self.assertEqual((basis['focus'], basis['request'], basis['subjects']),
                         ('supporting-setting', self.request, {}))

    def test_raw_task_checks_selected_source_bytes_and_application_relations(self):
        self.define()
        original = copy.deepcopy(self.task)
        (self.root / 'replacement.json').write_bytes(c.encoded({'body': 'A different closed disc.'}))
        for change in ('bytes', 'subject'):
            with self.subTest(change=change):
                self.task = copy.deepcopy(original)
                source = next(row for row in self.task['sources'] if row['id'] == 'observer-definition')
                if change == 'bytes':
                    source['path'] = 'replacement.json'
                else:
                    source['applications'][0]['subjects'] = ['another-observer']
                self.write_task()
                result = self.compilation()
                self.assertFalse(result.report['publishable'])
                self.assertIn('AUTHORING_WORK_MISMATCH', {row['code'] for row in result.report['diagnostics']})

    def test_saved_candidate_and_public_task_use_the_same_acquired_work(self):
        self.define()
        draft = fixtures.authoring_inputs(self.root, 'task.json', 'draft', focus='character')
        saved = workflow.save(self.root, draft['choices_file'])['run']
        exported = production_inputs.build_inputs(self.root, None, draft['choices_file'], 'published')
        self.assertTrue(exported['ok'], exported)
        public = workflow.prepare(self.root, exported['inputs']['production-task']['path'])['run']
        first, second = workflow.read_run(self.root, saved), workflow.read_run(self.root, public)
        self.assertEqual(first.consumer['instructions'], second.consumer['instructions'])
        first_basis = c.load(self.root / first.prepared['task']['work_basis'])
        second_basis = c.load(self.root / second.prepared['task']['work_basis'])
        self.assertEqual(first_basis, second_basis)
        self.assertEqual(first_basis['subjects'], {'observer': ['observer']})

    def test_generation_requirement_survives_save_reopen_and_fresh_context(self):
        from input_evidence import InputEvidence
        from model_prompt_input_smoke_test import record
        import production_target
        self.define()
        requirement = {'prompt_input_modes': ['tag-based']}
        self.task['generation_model_requirements'] = copy.deepcopy(requirement)
        self.write_task()
        original = fixtures.authoring_inputs(self.root, 'task.json', 'requirement-draft', focus='character')
        saved = workflow.save(self.root, original['choices_file'])['run']
        self.assertEqual(workflow.read_run(self.root, saved).prepared['task']['generation_model_requirements'], requirement)
        for operation in ('amend', 'compose'):
            reopened = fixtures.authoring_inputs(self.root, None, 'reopened-' + operation,
                from_run=saved, operation=operation, focus='character')
            choices = c.load(self.root / reopened['choices_file'])
            self.assertEqual(choices['authoring']['task']['generation_model_requirements'], requirement)
            if operation == 'amend':
                command = [sys.executable, str(Path(__file__).with_name('execution_routes.py')), 'read',
                    '--root', str(self.root), '--choices', reopened['choices_file'], '--fresh-context',
                    '--page-bytes', '1000000']
                result = subprocess.run(command, cwd=self.root, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
                                        capture_output=True, text=True, encoding='utf-8', timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(json.loads(result.stdout)['index'])
            generation = {**choices['authoring']['task'], 'route': 'generation',
                          'execution': 'external', 'artifact': 'image'}
            (self.root / 'synthetic-model-evidence.txt').write_text('Fictional model input evidence.', encoding='utf-8')
            def selected(name, mode):
                model = record(mode)
                candidate = copy.deepcopy(choices)
                candidate['target'] = {'kind': 'external', 'model': {'requested': name,
                    'target': {'service': 'synthetic', 'model_identifier': name, 'operation': 'generation'},
                    'evidence': {'path': 'synthetic-model-evidence.txt', 'locator': 'whole'},
                    'prompt_input': model['prompt_input'],
                    **({'prompt_dialect': model['prompt_dialect']} if mode == 'tag-based' else {})}}
                projected = production_target.project(candidate, generation, self.root,
                    InputEvidence(self.root), 'projected-' + name)
                self.assertIsNotNone(projected['resolved_target'], projected['unresolved'])
                return production_inputs._target_gaps(candidate, generation, projected)
            for name in ('synthetic-first', 'synthetic-different'):
                self.assertFalse(selected(name, 'tag-based'))
            gaps = selected('synthetic-prose', 'descriptive')
            self.assertEqual(len(gaps), 1)
            self.assertEqual((gaps[0]['expected'], gaps[0]['actual']), (['tag-based'], 'descriptive'))
            self.assertIn('authoring.task.generation_model_requirements', gaps[0]['required_action'])

    def test_direct_external_generation_checks_commissioned_category(self):
        self.define()
        self.task.update(route='generation', execution='external', artifact='image',
                         generation_model_requirements={'prompt_input_modes': ['tag-based']})
        fixtures.external_image_input(self.root, self.task)
        fixtures.task(self.root, self.task, artifact='image', execution='external', focus='character')
        self.write_task()
        result = self.compilation()
        self.assertFalse(result.report['publishable'])
        mismatch = next(row for row in result.report['diagnostics']
                        if row.get('pointer') == '$.generation_model_requirements.prompt_input_modes')
        self.assertEqual((mismatch['expected'], mismatch['actual']), (['tag-based'], 'descriptive'))
        self.assertEqual(mismatch['file'], 'task.json')

    def test_explicit_requirement_withdrawal_after_reopen_preserves_source_and_allows_current_target(self):
        from input_evidence import InputEvidence
        from model_prompt_input_smoke_test import record
        import production_target
        self.define()
        requirement = {'prompt_input_modes': ['tag-based']}
        self.task['generation_model_requirements'] = copy.deepcopy(requirement)
        self.write_task()
        original = fixtures.authoring_inputs(self.root, 'task.json', 'restricted-design', focus='character')
        source_run = workflow.save(self.root, original['choices_file'])['run']
        source = workflow.read_run(self.root, source_run)
        source_task_bytes = c.encoded(source.prepared['task'])
        source_input_sha256 = source.prepared['input_sha256']

        request = 'Keep the shell design and withdraw the prior model-category restriction for the next edit.'
        (self.root / 'next-edit.txt').write_text(request, encoding='utf-8')
        reopened = fixtures.authoring_inputs(self.root, None, 'next-edit', from_run=source_run,
            operation='amend', request_file='next-edit.txt', focus='character')
        choices_path = self.root / reopened['choices_file']
        choices = c.load(choices_path)
        self.assertEqual(choices['authoring']['task']['generation_model_requirements'], requirement)
        choices['authoring']['task']['generation_model_requirements'] = None
        choices_path.write_bytes(c.encoded(choices))
        current_run = workflow.save(self.root, reopened['choices_file'])['run']
        current = workflow.read_run(self.root, current_run, force=True)
        self.assertIn('generation_model_requirements', current.prepared['task'])
        self.assertIsNone(current.prepared['task']['generation_model_requirements'])

        (self.root / 'current-editor-evidence.txt').write_text(
            'Synthetic current editor: descriptive instructions are supported for the declared edit operation.',
            encoding='utf-8')
        choices['target'] = {'kind': 'external', 'model': {'requested': 'synthetic-current-editor',
            'target': {'service': 'synthetic', 'model_identifier': 'current-editor', 'operation': 'edit'},
            'evidence': {'path': 'current-editor-evidence.txt', 'locator': 'whole'},
            'prompt_input': record('descriptive')['prompt_input']}}
        generation = {**current.prepared['task'], 'route': 'generation', 'execution': 'external', 'artifact': 'image'}
        projected = production_target.project(choices, generation, self.root,
            InputEvidence(self.root), 'current-editor-input')
        self.assertIsNotNone(projected['resolved_target'], projected['unresolved'])
        self.assertEqual(projected['resolved_target'].model['prompt_input']['mode'], 'descriptive')
        self.assertFalse(production_inputs._target_gaps(choices, generation, projected))
        restricted = {**generation, 'generation_model_requirements': requirement}
        mismatch = production_inputs._target_gaps(choices, restricted, projected)
        self.assertEqual([(row['expected'], row['actual']) for row in mismatch],
                         [(['tag-based'], 'descriptive')])

        retained = workflow.read_run(self.root, source_run, force=True)
        self.assertEqual(c.encoded(retained.prepared['task']), source_task_bytes)
        self.assertEqual(retained.prepared['input_sha256'], source_input_sha256)


class ApplicationProjectionOrderTests(unittest.TestCase):
    def work(self):
        task = production_authoring.seed(route='development', artifact='text',
            execution='authored', task_id='ordered-sources')
        choices = {'authoring': production_authoring.blank(task)}
        choices['authoring']['delivery']['content'] = 'The open shell turns toward the supported closed shell.'
        return authoring_work.begin_work(operation='compose',
            request='Show the two connected shell characters.',
            sources={'definitions': authoring_work.acquire_source(c.encoded({
                'front': 'An open shell with an inset ring.',
                'rear': 'A closed shell with a jointed support.'}), format='json')},
            applications={
                'z-front': {'source': 'definitions', 'pointer': '/front'},
                'a-rear': {'source': 'definitions', 'pointer': '/rear'}},
            subjects={'z-shell': ['z-front'], 'a-shell': ['z-front', 'a-rear']},
            content=choices)

    def request_work(self):
        work = self.work()
        direction = work['content']['authoring']['task']['direction']
        direction.update(purpose=work['basis']['request'],
                         intended_effect='Make the two connected characters clear.', basis=['definitions'])
        return work

    def test_current_request_projection_is_stable_before_catalog_acquisition(self):
        work = self.request_work()
        raw = work['basis']['request'].encode('utf-8')
        request_source = 'request:' + c.digest(raw)
        self.assertNotIn(request_source, work['basis']['sources'])
        work['content']['authoring']['task']['direction']['basis'].append(request_source)
        original = copy.deepcopy(work)

        first = production_authoring_work.project(work['basis'], work['content'], 'draft')
        choices, files, request = first
        task = choices['authoring']['task']
        production_plan.validate(task['direction'], task['sources'], task['criteria'], task_id=task['task_id'])
        self.assertEqual(task['direction']['basis'], ['definitions', request_source])
        self.assertEqual(request['source'], request_source)
        self.assertEqual(files[request['path'].removeprefix('draft/')], raw)
        self.assertEqual(choices['authoring']['source_files'][request['path']], c.digest(raw))
        self.assertEqual(choices['authoring']['delivery'], work['content']['authoring']['delivery'])
        self.assertEqual(production_authoring_work.project(work['basis'], choices, 'draft'), first)
        self.assertEqual(work, original)

    def test_replaced_request_retains_prior_acquisition_and_authored_input(self):
        work = self.request_work()
        previous_raw = work['basis']['request'].encode('utf-8')
        previous_source = 'request:' + c.digest(previous_raw)
        previous_record = authoring_work.acquire_source(previous_raw, origin={'kind': 'current-request'})
        current_request = 'Show the connected shells turning toward the light.\nKeep their existing forms.'
        current_raw = current_request.encode('utf-8')
        current_source = 'request:' + c.digest(current_raw)
        work['basis'] = authoring_work.revise_basis(work['basis'], request=current_request,
            sources={**work['basis']['sources'], previous_source: previous_record})
        direction = work['content']['authoring']['task']['direction']
        direction.update(purpose=current_request, basis=['definitions', previous_source, current_source])
        original = copy.deepcopy(work)

        choices, files, request = production_authoring_work.project(work['basis'], work['content'], 'draft')
        task = choices['authoring']['task']
        production_plan.validate(task['direction'], task['sources'], task['criteria'], task_id=task['task_id'])
        self.assertEqual(task['direction']['basis'], ['definitions', current_source])
        self.assertNotIn(previous_source, {row['id'] for row in task['sources']})
        self.assertEqual(files[request['path'].removeprefix('draft/')], current_raw)
        self.assertEqual(request['text'], current_request)
        self.assertEqual(choices['authoring']['delivery'], work['content']['authoring']['delivery'])
        self.assertEqual(authoring_work.source_bytes(work['basis']['sources'][previous_source]), previous_raw)
        self.assertEqual(work, original)

    def test_projection_does_not_hide_duplicate_authored_basis_sources(self):
        work = self.request_work()
        request_source = 'request:' + c.digest(work['basis']['request'].encode('utf-8'))
        work['content']['authoring']['task']['direction']['basis'] = ['definitions', 'definitions', request_source]
        choices, _, _ = production_authoring_work.project(work['basis'], work['content'], 'draft')
        task = choices['authoring']['task']
        self.assertEqual(task['direction']['basis'][:2], ['definitions', 'definitions'])
        with self.assertRaisesRegex(ValueError, 'direction basis: duplicate values'):
            production_plan.validate(task['direction'], task['sources'], task['criteria'], task_id=task['task_id'])

    def test_projection_is_stable_across_normal_basis_storage(self):
        work = self.work()
        stored_basis = c.decode(c.encoded(work['basis']))
        first = production_authoring_work.project(work['basis'], work['content'], 'draft')
        restored = production_authoring_work.project(stored_basis, work['content'], 'draft')
        self.assertEqual(authoring_work.digest(work['basis']), authoring_work.digest(stored_basis))
        self.assertEqual(first, restored)
        choices, files, _ = first
        source = next(row for row in choices['authoring']['task']['sources'] if row['id'] == 'definitions')
        self.assertEqual([item['id'] for item in source['applications']], ['a-rear', 'z-front'])
        self.assertEqual(source['applications'][1]['subjects'], ['a-shell', 'z-shell'])
        self.assertEqual(c.decode(files[source['path'].removeprefix('draft/')]),
            ['A closed shell with a jointed support.', 'An open shell with an inset ring.'])

    def test_public_task_checks_basis_owned_order_and_projected_values(self):
        work = self.work()
        choices, projected, _ = production_authoring_work.project(work['basis'], work['content'], 'draft')
        task = choices['authoring']['task']
        task['delivery'] = {'path': 'delivery.txt', 'translation_notes': None}
        files = {'draft/' + name: raw for name, raw in projected.items()}
        files[task['work_basis']] = c.encoded(work['basis'])
        files['delivery.txt'] = choices['authoring']['delivery']['content'].encode('utf-8')
        self.assertEqual(workflow.check_authoring_work(task, read=files.__getitem__)['subjects'],
                         ['a-shell', 'z-shell'])
        for changed in ('applications', 'values', 'both'):
            with self.subTest(changed=changed):
                current_task, current_files = copy.deepcopy(task), dict(files)
                source = next(row for row in current_task['sources'] if row['id'] == 'definitions')
                if changed in {'applications', 'both'}:
                    source['applications'].reverse()
                if changed in {'values', 'both'}:
                    current_files[source['path']] = c.encoded(list(reversed(c.decode(files[source['path']]))))
                with self.assertRaises(ProductionError) as caught:
                    workflow.check_authoring_work(current_task, read=current_files.__getitem__)
                self.assertEqual(caught.exception.diagnostic.code, 'AUTHORING_WORK_MISMATCH')


class CurrentSpecificationOwnerTests(unittest.TestCase):
    def setUp(self):
        import production_case_fixtures as cases
        from catalog_retrieval import runtime
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.enterContext(fixtures.scratch_home(base / 'home'))
        case = cases.create(base / 'studio', base / 'runtime')
        self.addCleanup(runtime.configure_pack_runtime, None)
        self.root, self.task = case['root'], case['task']

    def test_current_identity_is_checked_while_body_pose_can_change(self):
        root, task = self.root, self.task
        original = c.load(root / 'spec.json')
        changed = copy.deepcopy(original)
        changed['subjects'][0]['pose_and_body_geometry'] = 'The articulated torso turns toward the opening.'
        (root / 'spec.json').write_bytes(c.encoded(changed))
        read = lambda path: c.read(root / path)
        self.assertEqual(workflow.check_authoring_work(task, read=read)['subjects'], ['robot'])
        for value in ([], [{**changed['subjects'][0], 'identity': ['A newly defined solid disc.']}]):
            with self.subTest(subjects=value):
                changed['subjects'] = value
                (root / 'spec.json').write_bytes(c.encoded(changed))
                with self.assertRaises(ProductionError) as caught:
                    workflow.check_authoring_work(task, read=read)
                self.assertEqual(caught.exception.diagnostic.code, 'AUTHORING_WORK_MISMATCH')

    def test_supporting_setting_still_checks_an_applied_task_local_definition(self):
        root, task = self.root, self.task
        path = root / task['work_basis']
        basis = authoring_work.revise_basis(c.load(path), focus='supporting-setting')
        path.write_bytes(c.encoded(basis))
        read = lambda name: c.read(root / name)
        self.assertEqual(workflow.check_authoring_work(task, read=read)['subjects'], ['robot'])
        changed = c.load(root / 'spec.json')
        changed['subjects'][0]['identity'] = ['A different solid body with two lateral fins.']
        (root / 'spec.json').write_bytes(c.encoded(changed))
        with self.assertRaises(ProductionError) as caught:
            workflow.check_authoring_work(task, read=read)
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORING_WORK_MISMATCH')


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
