"""Candidate totals become real independent local runs; no provider is called."""
from __future__ import annotations

import unittest
import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch

import candidate_preparation
import execution_contract as c
import production_case_fixtures as fixtures
import production_compiler as compiler
from production_diagnostics import ProductionError
import production_inputs as inputs
import production_operations as operations
import production_work_execution as work_execution
import production_work_plan as plans
import work_ledger
import production_report_view
import production_fixtures
from test_editable_generation import EditableGenerationTests


class DispatchWorkerTests(unittest.TestCase):
    def test_bounded_workers_keep_run_identity_and_private_diagnostics(self):
        import subprocess
        import threading
        from pathlib import Path
        root = Path.cwd()
        prepared = {'first': 'a.json', 'second': 'b.json', 'third': 'c.json'}
        started, third = threading.Barrier(2, timeout=10), threading.Event()

        def worker(argv, **kwargs):
            run = argv[argv.index('--run') + 1]
            self.assertEqual(argv[argv.index('--decisions-file') + 1], prepared[run])
            self.assertEqual(kwargs['cwd'], root.resolve())
            if run == 'third':
                third.set()
                raise OSError('private launcher output')
            self.assertFalse(third.is_set())
            started.wait()
            if run == 'first':
                self.assertTrue(third.wait(10))
                return subprocess.CompletedProcess(argv, 0, b'{"ok":true}', b'')
            return subprocess.CompletedProcess(argv, 3,
                b'{"diagnostics":[{"code":"CREDENTIAL_UNAVAILABLE","message":"private provider details"}]}',
                b'private stderr')

        with patch.object(subprocess, 'run', side_effect=worker) as invoke:
            results = work_execution.dispatch_many(root, prepared, jobs=2)
        self.assertEqual(list(results), list(prepared))
        self.assertEqual(invoke.call_count, 3)
        self.assertIsNone(results['first'])
        for run, code in [('second', 'CREDENTIAL_UNAVAILABLE'), ('third', 'EXECUTION_STOPPED')]:
            diagnostic = results[run].diagnostic.as_dict()
            self.assertEqual((diagnostic['run'], diagnostic['code']), (run, code))
            self.assertNotIn('private', json.dumps(diagnostic))


class CandidatePreparationTests(unittest.TestCase):
    setUpClass = classmethod(EditableGenerationTests.setUpClass.__func__)
    setUp = EditableGenerationTests.setUp
    editable = EditableGenerationTests.editable

    def total(self, count=25):
        prompt = self.editable()
        self.choices['authoring']['generation']['count'] = count
        fixtures.write(self.root / self.choice_path, self.choices)
        return prompt

    def approve(self, answer, authority):
        answer['reason'] = 'This artificial instruction covers the synthetic fixture only.'
        for stop in answer['stop_assessments']:
            stop.update(clear=True, evidence='The synthetic request meets the fixture conditions.')
        evidence = {key: authority['evidence'][key] for key in ('path', 'locator')}
        if 'approval' in answer:
            answer['approval'].update(actor=production_fixtures.ACTOR, mode='direct', evidence=evidence)
        else:
            answer['request_decision']['principal_approval'] = evidence
        production_fixtures.assess_rendition(answer['request_decision']['rendition_review'])

    def test_selected_dispatches_preserve_an_unselected_answer_and_recover_a_missing_worker(self):
        import production_store as store
        names = ['red', 'yellow', 'green']
        runs = {name: operations.prepare(self.root, 'task.json')['run'] for name in names}
        plan = plans.create(self.root, request={'items': [
            {'name': name, 'source': {'run': run}, 'result': {'scope': 'delivery-only'}}
            for name, run in runs.items()]})['plan']
        report = plans.advance(self.root, plan)
        authority = store.authority(self.root, self.task['task_id'])
        for item in report['items']:
            path = self.root / item['current']['answer_file']
            answer = c.load(path)
            self.approve(answer, authority)
            fixtures.write(path, answer)
        pending = c.load(self.root / plan)['items']['green']
        send = work_execution.dispatch_many

        def partial(root, requests, jobs):
            self.assertEqual(set(requests), {runs['red'], runs['yellow']})
            self.assertEqual(jobs, 2)
            return {**send(root, {runs['red']: requests[runs['red']]}, jobs),
                    runs['yellow']: OSError('The synthetic worker did not start.')}

        with patch.object(work_execution, 'dispatch_many', side_effect=partial) as dispatch:
            report = plans.advance(self.root, plan, items=names[:2], jobs=2)
            dispatch.assert_called_once()
        self.assertEqual([item['state'] for item in report['items']], ['needs-input', 'blocked'])
        self.assertEqual(c.load(self.root / plan)['items']['green'], pending)

        def claims():
            return [sum(row['event'] == 'dispatch-claim' for row in operations.read_run(self.root, run).rows)
                    for run in runs.values()]

        self.assertEqual(claims(), [1, 0, 0])
        report = plans.advance(self.root, plan, items=['yellow'], jobs=2)
        self.assertEqual(report['items'][0]['phase'], 'observe')
        self.assertEqual(claims(), [1, 1, 0])
        with patch.object(work_execution, 'dispatch_many', side_effect=AssertionError('duplicate claim')):
            plans.advance(self.root, plan, items=names[:2], jobs=2)
        self.assertEqual(claims(), [1, 1, 0])

    def test_dispatch_processes_settle_separate_synthetic_runs_and_keep_existing_claims(self):
        import production_store as store
        prepared, retained = {}, {}
        for _ in range(2):
            run = operations.prepare(self.root, 'task.json')['run']
            authority = store.authority(self.root, self.task['task_id'])
            draft = work_execution.draft(self.root, run)
            answer = draft['choices']
            self.approve(answer, authority)
            directory = self.root / 'decisions' / run
            prepared[run] = work_execution.prepare_dispatch(self.root, directory, answer, binding=draft['binding'])
            retained[run] = directory, answer, draft['binding']
            self.assertFalse(any(row['event'] == 'dispatch-claim' for row in operations.read_run(self.root, run).rows))
        self.assertEqual(len(prepared), 2)
        self.assertEqual(work_execution.dispatch_many(self.root, prepared, jobs=2), dict.fromkeys(prepared))
        for run, (directory, answer, binding) in retained.items():
            self.assertIsNone(work_execution.prepare_dispatch(self.root, directory, answer, binding=binding))
            events = [row['event'] for row in operations.read_run(self.root, run).rows]
            self.assertEqual(events.count('dispatch-claim'), 1)
            self.assertEqual(events.count('candidate'), 1)

    def test_one_source_prepares_twenty_and_five_with_independent_requests(self):
        self.total()
        original = (self.root / self.choice_path).read_bytes()
        result = operations.prepare(self.root, choices=self.choice_path)
        self.assertEqual([row['count'] for row in result['children']], [20, 5])
        self.assertEqual(len({row['run'] for row in result['children']}), 2)
        views = [operations.read_run(self.root, row['run']) for row in result['children']]
        for view, count in zip(views, [20, 5]):
            self.assertEqual(view.artifacts['execution-plan.json']['quantities'], {'submissions': 1, 'outputs': count})
            self.assertEqual(view.prepared['task']['generation']['count'], count)
            self.assertEqual(view.consumer['instructions'], fixtures.PROMPT)
            self.assertFalse(any(row['event'] in {'authorization', 'dispatch-claim', 'selection'} for row in view.rows))
        self.assertNotEqual(views[0].artifacts['execution-plan.json']['request_sha256'],
                            views[1].artifacts['execution-plan.json']['request_sha256'])
        self.assertEqual((self.root / self.choice_path).read_bytes(), original)
        shown = production_report_view.summarize(self.root, result, command='prepare')
        self.assertEqual(shown['quantity_plan']['requested_total'], 25)
        self.assertEqual([row['count'] for row in shown['children']], [20, 5])
        for row in shown['children']:
            current = row['next_action']
            while 'action_ref' in current:
                keys = current['action_ref'].removeprefix('#/').split('/')
                current = shown
                for key in keys:
                    current = current[int(key)] if isinstance(current, list) else current[key]
            self.assertIn(row['run'], current['argv'])

    def test_interrupted_publication_recovers_only_missing_children(self):
        self.total()
        original = compiler.publish_compilation
        calls = []
        def publish(root, compiled, **kwargs):
            calls.append(compiled.identity)
            if len(calls) == 2:
                raise OSError('synthetic publication interruption')
            return original(root, compiled, **kwargs)
        with patch.object(compiler, 'publish_compilation', side_effect=publish):
            with self.assertRaisesRegex(OSError, 'synthetic publication'):
                operations.prepare(self.root, choices=self.choice_path)
        [manifest_file] = (self.root / 'work/candidate-sets').glob('*/plan.json')
        manifest = c.load(manifest_file)
        first = operations.read_run(self.root, manifest['children'][0]['run'])
        before = first.manifest
        with patch.object(compiler, 'publish_compilation', wraps=original) as resumed:
            result = candidate_preparation.recover_partition(self.root, manifest['set_id'])
        self.assertEqual(resumed.call_count, 1)
        self.assertEqual(len(result['children']), 2)
        self.assertEqual(operations.read_run(self.root, first.prepared['run']).manifest, before)

    def test_published_child_registers_from_its_saved_input_after_interruption(self):
        prompt = self.total()
        register = compiler.store.register_run
        attempts = []
        def register_child(root, run, prepared, directory):
            attempts.append(run)
            if len(attempts) == 2:
                raise OSError('synthetic interruption after the child directory was published')
            return register(root, run, prepared, directory)
        with patch.object(compiler.store, 'register_run', side_effect=register_child):
            with self.assertRaisesRegex(OSError, 'after the child directory was published'):
                operations.prepare(self.root, choices=self.choice_path)
        [manifest_file] = (self.root / 'work/candidate-sets').glob('*/plan.json')
        manifest = c.load(manifest_file)
        first, pending = manifest['children']
        directory = operations.run_dir(self.root, pending['run'])
        retained = {name: (directory / name).read_bytes()
                    for name in ('prepared.json', 'execution-plan.json', 'request-contract.json', 'manifest.json')}
        with self.assertRaises(ProductionError) as observed:
            candidate_preparation.recover_partition(self.root, manifest['set_id'], prepare_missing=False)
        diagnostic = observed.exception.diagnostic
        self.assertEqual((diagnostic.code, diagnostic.details['run']), ('RUN_NOT_REGISTERED', pending['run']))
        self.assertIn('recover-publication --run ' + pending['run'], diagnostic.required_action)
        with self.assertRaisesRegex(ProductionError, 'differs from its reserved editable input'):
            compiler.recover_publication(self.root, pending['run'],
                expected_authoring={'choices_ref': {**manifest['choices'], 'sha256': '0' * 64}})
        self.assertEqual([row['run_id'] for row in compiler.store.runs(self.root)], [first['run']])

        prompt.write_text('The unrelated editable draft was changed after preparation.', encoding='utf-8')
        (self.root / self.choice_path).unlink()
        with (patch.object(inputs, 'compile_choices', side_effect=AssertionError('the published child is complete')),
              patch.object(compiler, 'publish_compilation', side_effect=AssertionError('the published child is complete')),
              patch.object(compiler.store, 'register_run', wraps=register) as recovered):
            result = candidate_preparation.recover_partition(self.root, manifest['set_id'])
            checked = candidate_preparation.recover_partition(self.root, manifest['set_id'], prepare_missing=False)
            self.assertEqual(recovered.call_count, 1)
        self.assertEqual(result['children'], manifest['children'])
        self.assertEqual(checked['children'], manifest['children'])
        self.assertFalse(result['external_effect'])
        self.assertEqual([row['run_id'] for row in compiler.store.runs(self.root)], attempts)
        self.assertEqual({name: (directory / name).read_bytes() for name in retained}, retained)
        self.assertEqual(operations.read_run(self.root, pending['run']).rows, [])

    def test_fixed_one_provider_prepares_three_real_independent_runs(self):
        def fixed_one(pack):
            path = pack / 'records/models.json'
            records = c.load(path)
            for model in records['records']:
                for profile in (model['execution_profile'], model['offerings'][0]['execution_profile']):
                    for mode in profile['modes'].values():
                        mode['controls']['count']['schema'] = {'type': 'integer', 'const': 1}
            fixtures.write(path, records)
        case = fixtures.create(self.base / 'single-studio', self.base / 'single-runtime', configure_pack=fixed_one)
        root = case['root']
        drafted = production_fixtures.authoring_inputs(root, 'task.json', 'editor')
        choices = c.load(root / drafted['choices_file'])
        choices['reading'] = {'reading_key': c.load(root / case['task']['route_reading'])['reading_key']}
        choices['authoring']['generation']['count'] = 3
        fixtures.write(root / drafted['choices_file'], choices)
        result = operations.prepare(root, choices=drafted['choices_file'])
        self.assertEqual([row['count'] for row in result['children']], [1, 1, 1])
        self.assertEqual(len({row['run'] for row in result['children']}), 3)
        for child in result['children']:
            loaded = operations.read_run(root, child['run'])
            self.assertEqual(loaded.artifacts['execution-plan.json']['quantities'], {'submissions': 1, 'outputs': 1})
            self.assertFalse(any(row['event'] == 'dispatch-claim' for row in loaded.rows))

    def test_work_plan_verifies_all_children_and_retains_separate_decision_owners(self):
        prompt = self.total()
        task = work_ledger.read_current(self.root)
        report = plans.create(self.root, request={'source': {'choices': self.choice_path},
            'result': {'scope': 'prepared-input'},
            'work_steps': {str(step['n']): 'results' for step in task['steps']}})
        result = operations.prepare(self.root, choices=self.choice_path)
        state = c.load(self.root / report['plan'])
        [entry] = state['items'].values()
        self.assertEqual(len(entry['quantity_children']), 2)
        self.assertTrue(all(not child['answers'] for child in entry['quantity_children'].values()))
        complete = plans.advance(self.root, report['plan'])
        self.assertEqual(complete['state'], 'complete', complete)
        prompt.write_text('Changed later source; no change to either prepared request.', encoding='utf-8')
        recovered = candidate_preparation.recover_partition(self.root, result['run'], prepare_missing=False)
        self.assertEqual(recovered['children'], result['children'])

    def test_other_child_pending_answer_is_reachable_without_answering_first_child(self):
        self.total()
        task = work_ledger.read_current(self.root)
        report = plans.create(self.root, request={'source': {'choices': self.choice_path},
            'result': {'scope': 'delivery-only'},
            'work_steps': {str(step['n']): 'results' for step in task['steps']}})
        result = operations.prepare(self.root, choices=self.choice_path)
        plans.advance(self.root, report['plan'])
        state = c.load(self.root / report['plan'])
        [entry] = state['items'].values()
        first, second = entry['quantity_children'].values()
        self.assertNotEqual(first['current']['answer_file'], second['current']['answer_file'])
        first_bytes = (self.root / first['current']['answer_file']).read_bytes()
        second_path = second['current']['answer_file']
        value = c.load(self.root / second_path)
        value['reason'] = 'Synthetic pending answer, retained without claiming approval.'
        plans.advance(self.root, report['plan'], answer_file=second_path, answer=value)
        self.assertEqual(c.load(self.root / second_path), value)
        self.assertEqual((self.root / first['current']['answer_file']).read_bytes(), first_bytes)
        plans.refresh(self.root, report['plan'])
        refreshed = c.load(self.root / report['plan'])
        [entry] = refreshed['items'].values()
        self.assertEqual({child['run'] for child in entry['quantity_children'].values()},
                         {child['run'] for child in result['children']})
        self.assertTrue(all(not any(row['event'] == 'dispatch-claim' for row in
            operations.read_run(self.root, child['run']).rows) for child in result['children']))

    def test_split_candidates_share_comparison_and_preserve_all_nonselection(self):
        import production_store as store
        import transport_synthetic

        def fixed_one(pack):
            path = pack / 'records/models.json'
            records = c.load(path)
            for model in records['records']:
                for profile in (model['execution_profile'], model['offerings'][0]['execution_profile']):
                    for mode in profile['modes'].values():
                        mode['controls']['count']['schema'] = {'type': 'integer', 'const': 1}
            fixtures.write(path, records)

        case = fixtures.create(self.base / 'compare-studio', self.base / 'compare-runtime', configure_pack=fixed_one)
        root = case['root']
        drafted = production_fixtures.authoring_inputs(root, 'task.json', 'editor')
        choices = c.load(root / drafted['choices_file'])
        choices['reading'] = {'reading_key': c.load(root / case['task']['route_reading'])['reading_key']}
        choices['authoring']['generation']['count'] = 3
        fixtures.write(root / drafted['choices_file'], choices)
        task = work_ledger.read_current(root)
        plan = plans.create(root, request={'source': {'choices': drafted['choices_file']},
            'result': {'scope': 'delivery-only'},
            'work_steps': {str(step['n']): 'results' for step in task['steps']}})['plan']
        prepared = operations.prepare(root, choices=drafted['choices_file'])
        runs = [child['run'] for child in prepared['children']]
        self.assertEqual(len(runs), 3)
        authority = store.authority(root, case['task']['task_id'])
        with patch.object(transport_synthetic, 'send', wraps=transport_synthetic.send) as send:
            report = plans.advance(root, plan)
            for _ in range(30):
                item = report['items'][0]
                if item['phase'] == 'selection':
                    break
                entry = c.load(root / plan)['items']['item-1']
                pending = [child for child in entry['quantity_children'].values()
                           if (child.get('current') or {}).get('answer_file')]
                self.assertTrue(pending, report)
                child = pending[-1]  # Complete later children first.
                phase = child['phase']
                answer_file = child['current']['answer_file']
                answer = c.load(root / answer_file)
                if phase == 'execution':
                    answer['reason'] = 'The synthetic instruction authorizes this exact fixture request.'
                    for stop in answer['stop_assessments']:
                        stop.update(clear=True, evidence='The synthetic instruction covers this request.')
                    if 'approval' in answer:
                        answer['approval'].update(actor=production_fixtures.ACTOR, mode='direct',
                            evidence={'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']})
                    else:
                        answer['request_decision']['principal_approval'] = {
                            'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']}
                    production_fixtures.assess_rendition(answer['request_decision']['rendition_review'])
                elif phase == 'observe':
                    answer['reviewer'] = production_fixtures.ACTOR
                    answer['observations'][0].update(observation='A synthetic PNG was inspected.',
                        interpretation='This verifies the local fixture only.', limitations=['No quality claim.'])
                elif phase == 'review':
                    for check in answer['checks'].values():
                        check.update(verdict='pass', reason='The actual synthetic PNG satisfies this fixture criterion.')
                    answer['conclusion'] = 'The inspected synthetic result meets the fixture criterion.'
                else:
                    self.fail(f'Unexpected child phase {phase}: {report}')
                report = plans.advance(root, plan, answer_file=answer_file, answer=answer)
            else:
                self.fail(f'The candidate set did not reach comparison: {report}')
            current = report['items'][0]['current']
            self.assertEqual(len(current['candidates']), 3)
            self.assertEqual({item['run'] for item in current['candidates']}, set(runs))
            self.assertEqual(send.call_count, 3)
            answer_file = current['answer_file']
            bad = {'keep': [4], 'use': None, 'actor': production_fixtures.ACTOR,
                   'reason': 'This number does not belong to this input.'}
            blocked = plans.advance(root, plan, answer_file=answer_file, answer=bad)
            self.assertEqual(blocked['items'][0]['state'], 'blocked')
            self.assertIn('displayed candidate numbers', blocked['items'][0]['diagnostic']['message'])
            self.assertTrue(all(not any(row['event'] == 'disposition' for row in store.event_rows(root, run))
                                for run in runs))
            answer = {'keep': [], 'use': None, 'actor': production_fixtures.ACTOR,
                      'reason': 'The synthetic reviewer keeps none of these results.'}
            rejected = plans.advance(root, plan, answer_file=answer_file, answer=answer)
            self.assertEqual(rejected['items'][0]['phase'], 'selection', rejected)
            self.assertIn('No candidate was kept', rejected['items'][0]['current']['reason'])
            self.assertTrue(all(item['evaluation']['disposition'] == 'not_selected'
                                for item in rejected['items'][0]['current']['candidates']))
            for run in runs:
                rows = store.event_rows(root, run)
                self.assertEqual(sum(row['event'] == 'dispatch-claim' for row in rows), 1)
                self.assertEqual(sum(row['event'] == 'disposition' for row in rows), 1)
                self.assertFalse(any(row['event'] in {'selection', 'adoption-result'} for row in rows))
            before = {run: store.event_rows(root, run) for run in runs}
            plans.advance(root, plan)
            self.assertEqual(send.call_count, 3)
            self.assertEqual(before, {run: store.event_rows(root, run) for run in runs})
            self.assertEqual(c.load(root / plan)['items']['item-1']['source']['choices'], drafted['choices_file'])
            import production_variation
            for candidate in current['candidates']:
                loaded = operations.read_run(root, candidate['run'])
                basis = production_variation._basis(loaded.rows, candidate['run'], [candidate['candidate']])
                self.assertEqual(basis[0]['candidate'], candidate['candidate'])
                self.assertIsNotNone(basis[0]['review'])

            answer['keep'] = [1, 3]
            answer['reason'] = 'Keep these two and use the third for the synthetic delivery.'
            shortlist = plans.advance(root, plan, answer_file=answer_file, answer=answer)
            self.assertEqual(shortlist['items'][0]['phase'], 'selection', shortlist)
            self.assertIn('shortlist is retained', shortlist['items'][0]['current']['reason'])
            answer['use'] = 3
            chosen = plans.advance(root, plan, answer_file=answer_file, answer=answer)
            self.assertEqual(chosen['items'][0]['phase'], 'curation', chosen)
            selected = c.load(root / plan)['items']['item-1']
            self.assertEqual(selected['selected_child_run'], current['candidates'][2]['run'])
            self.assertEqual(selected['candidate'], current['candidates'][2]['candidate'])
            self.assertEqual(send.call_count, 3)
            curation_file = chosen['items'][0]['current']['answer_file']
            curation = c.load(root / curation_file)
            self.assertEqual(curation['reason'], answer['reason'])
            curation['approval'].update(actor=production_fixtures.ACTOR, mode='direct',
                evidence={'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']})
            for stop in curation['stop_assessments']:
                stop.update(clear=True, evidence='The actual synthetic instruction covers delivery.')
            finished = plans.advance(root, plan, answer_file=curation_file, answer=curation)
            self.assertEqual(finished['state'], 'complete', finished)
            self.assertTrue(finished['verification']['ok'])
            for run in runs:
                events = store.event_rows(root, run)
                self.assertEqual(sum(row['event'] == 'dispatch-claim' for row in events), 1)
                self.assertEqual(sum(row['event'] == 'selection' for row in events),
                                 int(run == selected['selected_child_run']))
                self.assertFalse(any(row['event'] == 'adoption-result' for row in events))
            before = {run: store.event_rows(root, run) for run in runs}
            self.assertEqual(plans.inspect(root, plan)['state'], 'complete')
            self.assertEqual(plans.advance(root, plan)['state'], 'complete')
            self.assertEqual(before, {run: store.event_rows(root, run) for run in runs})
            self.assertEqual(send.call_count, 3)
            held_plan = c.load(root / plan)
            comparison = held_plan['items']['item-1']['evidence']['comparison']
            comparison_file = root / comparison['file']
            original = comparison_file.read_bytes()
            deferred = c.load(comparison_file)
            deferred['answer']['keep'] = [3]
            deferred['answer']['use'] = None
            c.atomic(comparison_file, c.encoded(deferred), replace=True)
            comparison['sha256'] = c.sha256_file(comparison_file)
            fixtures.write(root / plan, held_plan)
            with self.assertRaisesRegex(ValueError, 'selected use differs'):
                plans.inspect(root, plan)
            c.atomic(comparison_file, original, replace=True)
            damaged = c.load(comparison_file)
            damaged['binding']['candidates'].pop(0)
            damaged['answer']['keep'] = [2]
            damaged['answer']['use'] = 2
            c.atomic(comparison_file, c.encoded(damaged), replace=True)
            comparison['sha256'] = c.sha256_file(comparison_file)
            fixtures.write(root / plan, held_plan)
            with self.assertRaisesRegex(ValueError, 'complete actual candidate set'):
                plans.inspect(root, plan)
            c.atomic(comparison_file, original, replace=True)

    def test_one_provider_call_uses_the_same_comparison_and_nonselection(self):
        import production_store as store
        import transport_synthetic

        self.total(count=3)
        task = work_ledger.read_current(self.root)
        plan = plans.create(self.root, request={'source': {'choices': self.choice_path},
            'result': {'scope': 'delivery-only'},
            'work_steps': {str(step['n']): 'results' for step in task['steps']}})['plan']
        prepared = operations.prepare(self.root, choices=self.choice_path)
        run = prepared['run']
        self.assertFalse(prepared.get('children'))
        authority = store.authority(self.root, self.task['task_id'])
        with patch.object(transport_synthetic, 'send', wraps=transport_synthetic.send) as send:
            report = plans.advance(self.root, plan)
            for _ in range(20):
                item = report['items'][0]
                if item['phase'] == 'selection':
                    break
                phase, current = item['phase'], item['current']
                answer_file = current['answer_file']
                answer = c.load(self.root / answer_file)
                if phase == 'execution':
                    answer['reason'] = 'The synthetic instruction authorizes these fixture outputs.'
                    for stop in answer['stop_assessments']:
                        stop.update(clear=True, evidence='The synthetic instruction covers this request.')
                    if 'approval' in answer:
                        answer['approval'].update(actor=production_fixtures.ACTOR, mode='direct',
                            evidence={'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']})
                    else:
                        answer['request_decision']['principal_approval'] = {
                            'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']}
                    production_fixtures.assess_rendition(answer['request_decision']['rendition_review'])
                elif phase == 'observe':
                    answer['reviewer'] = production_fixtures.ACTOR
                    answer['observations'][0].update(observation='A synthetic PNG was inspected.',
                        interpretation='This verifies the local fixture only.', limitations=['No quality claim.'])
                elif phase == 'review':
                    for check in answer['checks'].values():
                        check.update(verdict='pass', reason='The inspected PNG satisfies the fixture criterion.')
                    answer['conclusion'] = 'The inspected synthetic result meets the fixture criterion.'
                else:
                    self.fail(f'Unexpected phase {phase}: {report}')
                report = plans.advance(self.root, plan, answer_file=answer_file, answer=answer)
            else:
                self.fail(f'The single run did not reach comparison: {report}')
            current = report['items'][0]['current']
            self.assertEqual(len(current['candidates']), 3)
            self.assertTrue(all(item['run'] == run for item in current['candidates']))
            self.assertEqual(send.call_count, 1)
            answer_file = current['answer_file']
            answer = {'keep': [], 'use': None, 'actor': production_fixtures.ACTOR,
                      'reason': 'The synthetic reviewer keeps none of these results.'}
            none = plans.advance(self.root, plan, answer_file=answer_file, answer=answer)
            self.assertEqual(none['items'][0]['phase'], 'selection', none)
            rows = store.event_rows(self.root, run)
            self.assertEqual(sum(row['event'] == 'disposition' for row in rows), 3)
            self.assertFalse(any(row['event'] in {'selection', 'adoption-result'} for row in rows))
            self.assertEqual(plans.advance(self.root, plan)['items'][0]['phase'], 'selection')
            self.assertEqual(rows, store.event_rows(self.root, run))
            self.assertEqual(send.call_count, 1)
            answer.update(keep=[2], use=None, reason='Keep the second synthetic result for later consideration.')
            deferred = plans.advance(self.root, plan, answer_file=answer_file, answer=answer)
            self.assertEqual(deferred['items'][0]['phase'], 'selection', deferred)
            held = c.load(self.root / plan)['items']['item-1']
            self.assertIsNone(held['candidate'])
            self.assertNotIn('curation', held['answers'])
            self.assertFalse(any(row['event'] in {'selection', 'adoption-result'} for row in store.event_rows(self.root, run)))
            self.assertEqual(send.call_count, 1)
            answer.update(use=2, reason='Use the second synthetic result for the requested delivery.')
            chosen = plans.advance(self.root, plan, answer_file=answer_file, answer=answer)
            self.assertEqual(chosen['items'][0]['phase'], 'curation', chosen)
            entry = c.load(self.root / plan)['items']['item-1']
            self.assertEqual(entry['candidate'], current['candidates'][1]['candidate'])
            self.assertEqual(c.load(self.root / chosen['items'][0]['current']['answer_file'])['reason'], answer['reason'])
            self.assertEqual(send.call_count, 1)

    def test_dispatcher_partial_capture_waits_before_comparing_all_candidates(self):
        import production_store as store
        import transport_synthetic

        self.total(count=3)
        task = work_ledger.read_current(self.root)
        plan = plans.create(self.root, request={'source': {'choices': self.choice_path},
            'result': {'scope': 'delivery-only'},
            'work_steps': {str(step['n']): 'results' for step in task['steps']}})['plan']
        run = operations.prepare(self.root, choices=self.choice_path)['run']
        authority = store.authority(self.root, self.task['task_id'])
        report = plans.advance(self.root, plan)
        self.assertEqual(report['items'][0]['phase'], 'execution')
        answer_file = report['items'][0]['current']['answer_file']
        answer = c.load(self.root / answer_file)
        answer['reason'] = 'The synthetic instruction authorizes this exact three-output request.'
        for stop in answer['stop_assessments']:
            stop.update(clear=True, evidence='The synthetic instruction covers this request.')
        if 'approval' in answer:
            answer['approval'].update(actor=production_fixtures.ACTOR, mode='direct',
                evidence={'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']})
        else:
            answer['request_decision']['principal_approval'] = {
                'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']}
        production_fixtures.assess_rendition(answer['request_decision']['rendition_review'])
        send = transport_synthetic.send
        def partial(*args):
            result = send(*args)
            return {**result, 'data': [result['data'][0],
                {'id': 'pending-2', 'pending': True}, {'id': 'pending-3', 'pending': True}]}
        with patch.object(transport_synthetic, 'send', side_effect=partial) as sent:
            first = plans.advance(self.root, plan, answer_file=answer_file, answer=answer)
            self.assertEqual(first['items'][0]['phase'], 'recovery', first)
            self.assertEqual(sum(row['event'] == 'candidate' for row in store.event_rows(self.root, run)), 1)
            self.assertFalse(any(row['event'] in {'review', 'selection'} for row in store.event_rows(self.root, run)))
            with patch.object(transport_synthetic, 'lookup', return_value=None):
                still_pending = plans.advance(self.root, plan)
            self.assertEqual(still_pending['items'][0]['phase'], 'recovery', still_pending)
            self.assertEqual(sent.call_count, 1)
            received = plans.advance(self.root, plan)
            self.assertEqual(received['items'][0]['phase'], 'observe', received)
            self.assertEqual(sum(row['event'] == 'candidate' for row in store.event_rows(self.root, run)), 3)
            self.assertEqual(sent.call_count, 1)

    def test_dispatcher_terminal_still_waits_for_each_returned_output_to_be_acquired(self):
        from types import SimpleNamespace
        import execution_lifecycle

        claim = {'event': 'dispatch-claim', 'sha256': 'claim', 'data': {'authorizations': ['grant']}}
        result = {'event': 'dispatch-results', 'data': {'claim': 'claim', 'provider_complete': True,
                  'returned_count': 2, 'expected_count': 3, 'files': [{'sha256': 'one'}]}}
        capture = {'event': 'capture-status', 'data': {'claim': 'claim'}}
        loaded = SimpleNamespace(prepared={'run': 'run', 'task': {'execution': 'dispatcher'}},
                                 rows=[claim, result, capture], lifecycle=object())
        with patch.object(execution_lifecycle, 'by_authorization', return_value={'status': 'complete'}):
            self.assertTrue(plans._result_pending(loaded))
            result['data']['files'].append({'sha256': 'two'})
            self.assertFalse(plans._result_pending(loaded))
        with patch.object(execution_lifecycle, 'by_authorization', return_value={'status': 'captured'}):
            self.assertTrue(plans._result_pending(loaded))

    def _terminal_shortfall_is_comparable_but_not_completed_work(self, returned):
        import production_execution as execution
        import production_store as store
        import transport_synthetic

        self.total(count=3)
        task = work_ledger.read_current(self.root)
        plan = plans.create(self.root, request={'source': {'choices': self.choice_path},
            'result': {'scope': 'delivery-only'},
            'work_steps': {str(step['n']): 'results' for step in task['steps']}})['plan']
        run = operations.prepare(self.root, choices=self.choice_path)['run']
        authority = store.authority(self.root, self.task['task_id'])
        original_send = transport_synthetic.send
        def short_response(*args):
            response = original_send(*args)
            return {**response, 'data': response['data'][:returned]}
        with patch.object(transport_synthetic, 'send', side_effect=short_response) as sent:
            report = plans.advance(self.root, plan)
            for _ in range(20):
                item = report['items'][0]
                if item['phase'] in {'selection', 'curation'}:
                    break
                phase, current = item['phase'], item['current']
                answer_file = current['answer_file']
                answer = c.load(self.root / answer_file)
                if phase == 'execution':
                    answer['reason'] = 'The synthetic instruction authorizes this three-output request.'
                    for stop in answer['stop_assessments']:
                        stop.update(clear=True, evidence='The synthetic instruction covers this request.')
                    if 'approval' in answer:
                        answer['approval'].update(actor=production_fixtures.ACTOR, mode='direct',
                            evidence={'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']})
                    else:
                        answer['request_decision']['principal_approval'] = {
                            'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']}
                    production_fixtures.assess_rendition(answer['request_decision']['rendition_review'])
                elif phase == 'observe':
                    answer['reviewer'] = production_fixtures.ACTOR
                    answer['observations'][0].update(observation='A synthetic PNG was inspected.',
                        interpretation='This verifies the local fixture only.', limitations=['No quality claim.'])
                elif phase == 'review':
                    for check in answer['checks'].values():
                        check.update(verdict='pass', reason='The PNG satisfies the fixture criterion.')
                    answer['conclusion'] = 'The inspected synthetic result meets the fixture criterion.'
                else:
                    self.fail(f'Unexpected phase {phase}: {report}')
                report = plans.advance(self.root, plan, answer_file=answer_file, answer=answer)
            else:
                self.fail(f'The acquired outputs did not reach comparison: {report}')
            current = report['items'][0]['current']
            counts = {'requested_outputs': 3, 'returned_outputs': returned, 'acquired_outputs': returned, 'final': True}
            status = execution.status(self.root, run)
            self.assertEqual(status['runs'][0]['output_counts'], counts)
            import production_status_view
            self.assertEqual(production_status_view.summary(self.root, status, run=run)['runs'][0]['output_counts'], counts)
            self.assertEqual({key: current['result_counts'][0][key] for key in counts}, counts)
            if returned > 1:
                self.assertEqual(len(current['candidates']), returned)
                answer = {'keep': [1], 'use': 1, 'actor': production_fixtures.ACTOR,
                          'reason': 'Use the first acquired image while recording the shortfall.'}
                chosen = plans.advance(self.root, plan, answer_file=current['answer_file'], answer=answer)
            else:
                chosen = report
            self.assertEqual(chosen['items'][0]['phase'], 'curation')
            curation_file = chosen['items'][0]['current']['answer_file']
            curation = c.load(self.root / curation_file)
            if returned == 1:
                curation['reason'] = 'Use the acquired image while recording the shortfall.'
            curation['approval'].update(actor=production_fixtures.ACTOR, mode='direct',
                evidence={'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']})
            for stop in curation['stop_assessments']:
                stop.update(clear=True, evidence='The synthetic instruction covers delivery.')
            result = plans.advance(self.root, plan, answer_file=curation_file, answer=curation)
            self.assertEqual(result['state'], 'work-required', result)
            self.assertEqual(result['items'][0]['state'], 'complete')
            self.assertEqual(result['remaining_work']['output_shortfalls'][0]['acquired_outputs'], returned)
            self.assertEqual(plans.inspect(self.root, plan)['state'], 'work-required')
            self.assertEqual(plans.advance(self.root, plan)['state'], 'work-required')
            self.assertEqual(sent.call_count, 1)

    def test_terminal_shortfall_is_comparable_but_not_completed_work(self):
        self._terminal_shortfall_is_comparable_but_not_completed_work(2)

    def test_terminal_shortfall_with_one_candidate_needs_no_comparison_form(self):
        self._terminal_shortfall_is_comparable_but_not_completed_work(1)

    def test_split_terminal_empty_child_does_not_hide_other_candidates(self):
        import production_store as store
        import transport_synthetic

        def fixed_one(pack):
            path = pack / 'records/models.json'
            records = c.load(path)
            for model in records['records']:
                for profile in (model['execution_profile'], model['offerings'][0]['execution_profile']):
                    for mode in profile['modes'].values():
                        mode['controls']['count']['schema'] = {'type': 'integer', 'const': 1}
            fixtures.write(path, records)
        case = fixtures.create(self.base / 'short-studio', self.base / 'short-runtime', configure_pack=fixed_one)
        root = case['root']
        drafted = production_fixtures.authoring_inputs(root, 'task.json', 'editor')
        choices = c.load(root / drafted['choices_file'])
        choices['reading'] = {'reading_key': c.load(root / case['task']['route_reading'])['reading_key']}
        choices['authoring']['generation']['count'] = 3
        fixtures.write(root / drafted['choices_file'], choices)
        task = work_ledger.read_current(root)
        plan = plans.create(root, request={'source': {'choices': drafted['choices_file']},
            'result': {'scope': 'delivery-only'},
            'work_steps': {str(step['n']): 'results' for step in task['steps']}})['plan']
        operations.prepare(root, choices=drafted['choices_file'])
        authority = store.authority(root, case['task']['task_id'])
        original_send = transport_synthetic.send
        sends = []
        def short_child(*args):
            response = original_send(*args)
            sends.append(True)
            return {**response, 'data': [], 'errors': [{'code': 'synthetic-empty',
                'message': 'This fixture child produced no image.'}]} if len(sends) == 1 else response
        with patch.object(transport_synthetic, 'send', side_effect=short_child):
            report = plans.advance(root, plan)
            for _ in range(30):
                if report['items'][0]['phase'] == 'selection':
                    break
                entry = c.load(root / plan)['items']['item-1']
                pending = [child for child in entry['quantity_children'].values()
                           if (child.get('current') or {}).get('answer_file')]
                self.assertTrue(pending, report)
                child = pending[0]
                answer_file = child['current']['answer_file']
                answer = c.load(root / answer_file)
                if child['phase'] == 'execution':
                    answer['reason'] = 'The synthetic instruction authorizes this fixture request.'
                    for stop in answer['stop_assessments']:
                        stop.update(clear=True, evidence='The synthetic instruction covers this request.')
                    if 'approval' in answer:
                        answer['approval'].update(actor=production_fixtures.ACTOR, mode='direct',
                            evidence={'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']})
                    else:
                        answer['request_decision']['principal_approval'] = {
                            'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']}
                    production_fixtures.assess_rendition(answer['request_decision']['rendition_review'])
                elif child['phase'] == 'observe':
                    answer['reviewer'] = production_fixtures.ACTOR
                    answer['observations'][0].update(observation='A synthetic PNG was inspected.',
                        interpretation='This verifies the local fixture only.', limitations=['No quality claim.'])
                elif child['phase'] == 'review':
                    for check in answer['checks'].values():
                        check.update(verdict='pass', reason='The PNG satisfies the fixture criterion.')
                    answer['conclusion'] = 'The inspected synthetic result meets the fixture criterion.'
                else:
                    self.fail(f'Unexpected child phase {child["phase"]}: {report}')
                report = plans.advance(root, plan, answer_file=answer_file, answer=answer)
            else:
                self.fail(f'The acquired child outputs did not reach comparison: {report}')
            current = report['items'][0]['current']
            self.assertEqual(len(current['candidates']), 2)
            self.assertEqual(sorted(item['acquired_outputs'] for item in current['result_counts']), [0, 1, 1])
            answer = {'keep': [1], 'use': 1, 'actor': production_fixtures.ACTOR,
                      'reason': 'Use an acquired image while retaining the missing child result.'}
            chosen = plans.advance(root, plan, answer_file=current['answer_file'], answer=answer)
            curation_file = chosen['items'][0]['current']['answer_file']
            curation = c.load(root / curation_file)
            curation['approval'].update(actor=production_fixtures.ACTOR, mode='direct',
                evidence={'path': authority['evidence']['path'], 'locator': authority['evidence']['locator']})
            for stop in curation['stop_assessments']:
                stop.update(clear=True, evidence='The synthetic instruction covers delivery.')
            result = plans.advance(root, plan, answer_file=curation_file, answer=curation)
            self.assertEqual(result['state'], 'work-required', result)
            self.assertEqual(result['remaining_work']['output_shortfalls'][0]['acquired_outputs'], 0)
            self.assertEqual(len(sends), 3)

    def test_public_plan_runtime_is_retained_in_generated_read_action(self):
        import production_workflow
        from catalog_retrieval.runtime import selected_pack_settings
        from production_input_adapters import runtime_arguments
        selected = runtime_arguments(selected_pack_settings())
        fixtures.write(self.root / 'new-request.txt', 'Create a new synthetic character image.')
        argv = ['production_workflow.py', 'plan', '--root', str(self.root),
            '--request-file', 'new-request.txt', '--scope', 'prepared-input',
            '--route', 'generation', '--execution', 'dispatcher', '--model', fixtures.MODEL_ID,
            '--service', 'synthetic']
        for key, values in selected.items():
            for value in values if isinstance(values, list) else [values]:
                argv.extend(['--' + key, value])
        output = io.StringIO()
        with patch('sys.argv', argv), redirect_stdout(output):
            self.assertEqual(production_workflow.main(), 0)
        created = json.loads(output.getvalue())
        progressed = plans.advance(self.root, created['plan'])
        actions = []
        def collect(value):
            if isinstance(value, dict):
                if 'argv' in value and any('execution_routes.py' in part for part in value['argv']):
                    actions.append(value['argv'])
                for item in value.values():
                    collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)
        collect(progressed)
        self.assertTrue(actions, progressed)
        for argv in actions:
            for key in ('state-file', 'cache-dir', 'managed-root'):
                self.assertEqual(argv[argv.index('--' + key) + 1], selected[key])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
