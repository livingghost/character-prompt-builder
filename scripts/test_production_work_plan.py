"""Commissioned work reaches its actual result through one recoverable plan."""
from __future__ import annotations

import copy
import errno
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import production_case_fixtures as f
import production_compiler as compiler
import production_operations as operations
import production_store as store
import production_work_plan as plans
import production_work_review as reviews
import production_curation as curation
import test_production_adoption as adoption
import test_production_authored as authored
import test_production_review as review_cases
import work_ledger
from production_fixtures import ACTOR
from production_diagnostics import ProductionError


class WorkPlanImageDependencyTests(unittest.TestCase):
    def request(self):
        return {'items': [
            {'name': 'initial', 'source': {'request': 'initial.txt', 'route': 'generation', 'execution': 'external'},
             'result': {'scope': 'delivery-only'}},
            {'name': 'finish', 'source': {'request': 'finish.txt', 'route': 'upscale', 'execution': 'external',
                                        'source_item': 'initial', 'scale': 2},
             'result': {'scope': 'delivery-only'}},
        ]}

    def test_source_item_adds_dependency_and_preserves_the_authored_request(self):
        request = self.request()
        before = copy.deepcopy(request)
        items = plans._request_shape(request)
        self.assertEqual(items[1]['after'], ['initial'])
        self.assertEqual(request, before)

    def test_missing_cyclic_and_conflicting_image_sources_are_rejected(self):
        for change in ({'source_item': 'absent'}, {'source_item': 'finish'},
                       {'source_run': 'another-run'}, {'source_image': 'another.png'}):
            with self.subTest(change=change):
                request = self.request()
                request['items'][1]['source'].update(change)
                with self.assertRaises(ValueError):
                    plans._request_shape(request)


class WorkPlanCandidateReviewTests(review_cases.ReviewCase):
    count = 2
    share_prepared_case = True

    @staticmethod
    def fixture_inputs(root, task):
        next(row for row in task['criteria'] if row['id'] == 'palette')['strength'] = 'advisory'
        return {}

    def delivery_plan(self):
        task = work_ledger.read_current(self.root)
        return plans.create(self.root, request={'source': {'run': self.run}, 'result': {'scope': 'delivery-only'},
            'work_steps': {str(step['n']): 'results' for step in task['steps']}})['plan']

    def test_comparison_accepts_an_omitted_advisory_check_and_preserves_an_advisory_failure(self):
        first, second = self.candidates
        self.record_review([('output', 'pass')], first)
        data = self.review_data([('output', 'pass'), ('palette', 'fail')], second, unresolved=[])
        data['repairs'] = [{'id': 'palette-change', 'decisions': [], 'observation_indices': [0],
            'operation': 'Try a lighter palette.', 'targets': ['delivery'], 'reason': 'Optional fixture improvement.'}]
        f.write(self.root / 'review.json', data)
        operations.review(self.root, self.run, 'review.json')
        path = self.delivery_plan()
        comparison = plans.advance(self.root, path)['items'][0]
        self.assertEqual(comparison['phase'], 'selection')
        candidates = comparison['current']['candidates']
        self.assertEqual([row['candidate'] for row in candidates], [first, second])
        partial, failed = [row['evaluation'] for row in candidates]
        self.assertEqual((partial['evaluation'], partial['unassessed_criteria']), ('partially_reviewed', ['palette']))
        self.assertEqual(failed['evaluation'], 'nonconforming')
        self.assertFalse(any(failed['selection_requirements'].values()))
        chosen = plans.advance(self.root, path, answer_file=comparison['current']['answer_file'],
            answer={'keep': [2], 'use': 2, 'actor': ACTOR, 'reason': 'The optional palette can remain unchanged.'})
        self.assertEqual(chosen['items'][0]['phase'], 'curation')
        file = chosen['items'][0]['current']['answer_file']
        answer = c.load(self.root / file)
        self.assertNotIn('owner_acceptance', answer)
        answer['approval'].update(actor=ACTOR, mode='direct',
            evidence={'path': 'fixture-authority-basis.txt', 'locator': 'whole'})
        completed = plans.advance(self.root, path, answer_file=file, answer=answer)
        self.assertEqual(completed['state'], 'complete', completed)
        self.assertEqual(self.state(first)['disposition'], 'not_selected')
        selected = self.state(second)
        self.assertEqual((selected['evaluation'], selected['disposition'], selected['owner_acceptance']),
                         ('nonconforming', 'selected', None))

    def test_comparison_waits_for_hard_assessment_then_leaves_findings_for_curation(self):
        self.record_review([('output', 'pass')], self.candidates[1])
        path = self.delivery_plan()
        observe = plans.advance(self.root, path)['items'][0]
        self.assertEqual(observe['phase'], 'observe')
        file = observe['current']['answer_file']
        observation = c.load(self.root / file)
        observation['reviewer'] = ACTOR
        observation['observations'][0].update(observation='A synthetic PNG was captured.',
            interpretation='Only fixture content was inspected.')
        review = plans.advance(self.root, path, answer_file=file, answer=observation)['items'][0]
        self.assertEqual(review['phase'], 'review')
        file = review['current']['answer_file']
        answer = c.load(self.root / file)
        answer['conclusion'] = 'The fixture dimensions still need assessment.'
        waiting = plans.advance(self.root, path, answer_file=file, answer=answer)['items'][0]
        self.assertEqual((waiting['phase'], waiting['current']['answer_file']), ('review', file))
        self.assertEqual(self.state()['selection_requirements']['unassessed_hard_criteria'], ['output'])
        answer['checks']['output'].update(verdict='indeterminate', reason='The fixture dimensions are unclear.')
        answer['unresolved'] = ['The fixture border needs a decision.']
        answer['conclusion'] = 'The synthetic reviewer cannot establish the dimensions.'
        comparison = plans.advance(self.root, path, answer_file=file, answer=answer)['items'][0]
        self.assertEqual(comparison['phase'], 'selection')
        state = comparison['current']['candidates'][0]['evaluation']
        self.assertEqual(state['unassessed_criteria'], ['palette'])
        self.assertEqual(state['selection_requirements'], {'unassessed_hard_criteria': [],
            'nonpassing_hard_criteria': ['output'], 'unresolved_indices': [0]})
        chosen = plans.advance(self.root, path, answer_file=comparison['current']['answer_file'],
            answer={'keep': [1], 'use': 1, 'actor': ACTOR, 'reason': 'Request a decision on the first fixture.'})
        self.assertEqual(chosen['items'][0]['phase'], 'curation')
        current = chosen['items'][0]['current']
        self.assertEqual(current['review_findings'], {'criteria': ['output'], 'unresolved': answer['unresolved']})
        self.assertIsNone(c.load(self.root / current['answer_file'])['owner_acceptance'])
        self.assertFalse(any(row['event'] == 'selection' for row in store.event_rows(self.root, self.run)))


class ItemProgressTests(unittest.TestCase):
    def setUp(self):
        import studio_workspace
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        studio_workspace.init(self.root, 'couriers', 'Synthetic character studies')
        items = []
        for name in ('station', 'harbor', 'meeting'):
            f.write(self.root / (name + '.txt'), 'A courier at the ' + name + '.')
            items.append({'name': name, 'source': {'request': name + '.txt', 'route': 'prompt-only'},
                          'result': {'scope': 'save'}})
        items[-1]['after'] = ['station', 'harbor']
        self.path = plans.create(self.root, request={'items': items, 'goal': 'Three separate studies.'})['plan']

    def test_selective_actions_resume_one_draft_and_leave_other_owners_unread(self):
        from unittest.mock import patch
        result = plans.advance(self.root, self.path, items=['station'], jobs=2)
        self.assertEqual(result['selected_items'], ['station'])
        self.assertEqual(result['next_action']['argv'][-4:], ['--item', 'station', '--jobs', '2'])
        first, = result['items']
        self.assertEqual(first['phase'], 'authoring')
        self.assertFalse((self.root / self.path).parent.joinpath('harbor').exists())
        station = c.load(self.root / self.path)['items']['station']
        original = c.read

        def read(file, *args, **kwargs):
            if 'station' in Path(file).parts:
                self.fail('A different draft was opened during a focused advance.')
            return original(file, *args, **kwargs)

        with patch.object(c, 'read', side_effect=read):
            result = plans.advance(self.root, self.path, items=['harbor', 'meeting'])
            self.assertEqual([row['name'] for row in result['items']], ['harbor', 'meeting'])
            self.assertEqual(result['items'][1]['current']['waiting_for'], ['station', 'harbor'])
            self.assertEqual(result['continuation_observation']['observed_items'], ['harbor', 'meeting'])
            inspected = plans.create(self.root, self.path, items=['harbor'])
            self.assertEqual(inspected['next_action']['argv'][-2:], ['--item', 'harbor'])
        self.assertEqual(station, c.load(self.root / self.path)['items']['station'])

    def test_saved_broad_action_is_scoped_to_the_inspected_item(self):
        state = c.load(self.root / self.path)
        state['items']['harbor']['current'] = {'next_action': plans.action(self.root, self.path)}
        f.write(self.root / self.path, state)
        report = plans.inspect(self.root, self.path, items=['harbor'])
        self.assertEqual(report['items'][0]['current']['next_action']['argv'][-2:], ['--item', 'harbor'])
        self.assertEqual(c.load(self.root / self.path), state)

    def test_invalid_selection_or_capacity_cannot_open_an_item(self):
        before = (self.root / self.path).read_bytes()
        for options in ({'items': ['harbor', 'other']}, {'jobs': 0}, {'jobs': -1}):
            with self.assertRaises(ValueError):
                plans.advance(self.root, self.path, **options)
        self.assertEqual(before, (self.root / self.path).read_bytes())

    def test_disjoint_changes_survive_while_shared_decisions_and_dependencies_conflict(self):
        def edit(name):
            return plans._PlanUpdate(self.root, self.path, items=[name])
        a, b, dependency, stale = [edit(name) for name in ('station', 'harbor', 'meeting', 'station')]
        for name, update in (('station', a), ('harbor', b)):
            update.state['items'][name]['phase'] = 'authoring'
            update.save()
        for update in (dependency, stale):
            with self.assertRaises(plans._PlanChanged) as blocked:
                update.save()
            action = blocked.exception.diagnostic.details['next_action']
            self.assertEqual(action['argv'][-2:], ['--item', update.items[0]])
        saved = c.load(self.root / self.path)['items']
        self.assertEqual([saved[name]['phase'] for name in ('station', 'harbor')], ['authoring'] * 2)
        a, b = edit('station'), edit('harbor')
        a.state['answers'] = {'initial-authority': {'file': 'synthetic.json'}}
        a.save()
        with self.assertRaises(plans._PlanChanged):
            b.save()


class WorkPlanTests(unittest.TestCase):
    setUpClass = classmethod(adoption.AdoptionTests.setUpClass.__func__)
    setUp = adoption.AdoptionTests.setUp

    def plan(self, scope='sheet', *, steps=True):
        task = work_ledger.read_current(self.root)
        request = {'source': {'run': self.run}, 'result': {'scope': scope}}
        if scope in {'sheet', 'catalog'}:
            request['result']['influence'] = 'identity'
        if steps:
            request['work_steps'] = {str(step['n']): 'results' for step in task['steps']}
        f.write(self.root / 'work-request.json', request)
        return plans.create(self.root, 'work-request.json')['plan']

    def answer(self, report):
        path = report['items'][0]['current']['answer_file']
        value = c.load(self.root / path)
        value['reason'] = 'The explicit synthetic instruction chooses this reviewed fixture for the selected use.'
        value['approval'].update(actor=ACTOR, mode=value['approval']['mode'] or 'direct',
            evidence={'path': 'adoption-basis.txt', 'locator': 'whole synthetic instruction'})
        for assessment in value['stop_assessments']:
            assessment.update(clear=True, evidence='The explicit synthetic instruction covers this use.')
        if 'continuity_decision' in value:
            value['continuity_decision'].update(character_id='robot', continuity='recurring')
        f.write(self.root / path, value)
        return path

    def test_one_answer_completes_selection_adoption_views_and_bound_work(self):
        with patch.object(compiler, 'acquire_publication', wraps=compiler.acquire_publication) as publication:
            path = self.plan()
            self.assertEqual(publication.call_count, 1)
        with patch.object(compiler, 'acquire_publication', wraps=compiler.acquire_publication) as publication:
            first = plans.advance(self.root, path)
            self.assertEqual(publication.call_count, 1)
        self.assertEqual(first['items'][0]['phase'], 'curation', first)
        self.answer(first)
        with patch.object(compiler, 'acquire_publication', wraps=compiler.acquire_publication) as publication:
            report = plans.advance(self.root, path)
            self.assertEqual(publication.call_count, 1)
        self.assertEqual(report['state'], 'complete', report)
        self.assertTrue(report['verification']['ok'])
        self.assertIsNone(work_ledger.read_current(self.root))
        events = store.event_rows(self.root, self.run)
        for event in ('selection', 'slot-acceptance', 'completion', 'adoption-result'):
            self.assertEqual(sum(row['event'] == event for row in events), 1)
        for operation in (plans.advance, plans.inspect, plans.refresh):
            with self.subTest(operation=operation.__name__), \
                 patch.object(compiler, 'acquire_publication', wraps=compiler.acquire_publication) as publication:
                again = operation(self.root, path)
                self.assertEqual(again['state'], 'complete')
                self.assertEqual(publication.call_count, 1)
        self.assertEqual(events, store.event_rows(self.root, self.run))

    def test_single_candidate_can_be_left_unselected_in_its_existing_answer(self):
        import transport_synthetic
        path = self.plan('delivery-only')
        with patch.object(transport_synthetic, 'send', side_effect=AssertionError('Nonselection must not resend')):
            first = plans.advance(self.root, path)
            self.assertEqual(first['items'][0]['phase'], 'curation')
            answer_file = first['items'][0]['current']['answer_file']
            answer = c.load(self.root / answer_file)
            self.assertEqual(answer['candidate_decision'], {'use': True, 'actor': None})
            answer['candidate_decision'] = {'use': False, 'actor': ACTOR}
            answer['reason'] = 'The inspected synthetic candidate is not kept.'
            declined = plans.advance(self.root, path, answer_file=answer_file, answer=answer)
            self.assertEqual(declined['items'][0]['phase'], 'selection', declined)
            self.assertIn('not selected', declined['items'][0]['current']['reason'])
            rows = store.event_rows(self.root, self.run)
            self.assertEqual(sum(row['event'] == 'disposition' for row in rows), 1)
            self.assertFalse(any(row['event'] in {'selection', 'adoption-result'} for row in rows))
            self.assertEqual(operations.candidate_state(self.root, self.run, self.candidate)['disposition'], 'not_selected')
            repeated = plans.advance(self.root, path)
            self.assertEqual(repeated['items'][0]['current']['answer_file'], answer_file)
            self.assertEqual(store.event_rows(self.root, self.run), rows)
            self.assertIsNotNone(work_ledger.read_current(self.root))
            answer['candidate_decision']['use'] = True
            answer['reason'] = 'The synthetic instruction now selects this reviewed result for delivery.'
            answer['approval'].update(actor=ACTOR, mode=answer['approval']['mode'] or 'direct',
                evidence={'path': 'adoption-basis.txt', 'locator': 'whole synthetic instruction'})
            for stop in answer['stop_assessments']:
                stop.update(clear=True, evidence='The synthetic instruction covers this use.')
            finished = plans.advance(self.root, path, answer_file=answer_file, answer=answer)
            self.assertEqual(finished['state'], 'complete', finished)
            self.assertEqual(sum(row['event'] == 'selection' for row in store.event_rows(self.root, self.run)), 1)

    def test_inline_answer_completes_existing_decision_and_replay_does_not_duplicate_events(self):
        path = self.plan()
        first = plans.advance(self.root, path)
        answer_file = first['items'][0]['current']['answer_file']
        unanswered = c.read(self.root / answer_file)
        self.answer(first)
        value = c.load(self.root / answer_file)
        c.atomic(self.root / answer_file, unanswered, replace=True)
        report = plans.advance(self.root, path, answer_file=answer_file, answer=value)
        self.assertEqual(report['state'], 'complete', report)
        self.assertEqual(c.load(self.root / answer_file), value)
        events = store.event_rows(self.root, self.run)
        self.assertEqual(plans.advance(self.root, path)['state'], 'complete')
        self.assertEqual(store.event_rows(self.root, self.run), events)
        with self.assertRaisesRegex(ValueError, 'current pending answer'):
            plans.advance(self.root, path, answer_file=answer_file, answer={})
        self.assertEqual(c.load(self.root / answer_file), value)
        self.assertEqual(store.event_rows(self.root, self.run), events)

    def test_inline_answer_rejects_a_file_outside_its_current_answer_owners(self):
        path = self.plan()
        plans.advance(self.root, path)
        other = self.root / 'unrelated-answer.json'
        f.write(other, {'reason': 'Unrelated authored content.'})
        before = c.read(other)
        with self.assertRaisesRegex(ValueError, 'current pending answer'):
            plans.advance(self.root, path, answer_file=other.name, answer={'reason': 'Do not publish.'})
        self.assertEqual(c.read(other), before)

    def test_existing_unbound_work_is_exposed_and_not_marked_from_guesswork(self):
        path = self.plan(steps=False)
        self.answer(plans.advance(self.root, path))
        report = plans.advance(self.root, path, items=['item-1'])
        self.assertEqual(report['state'], 'work-required', report)
        self.assertNotIn('--item', report['next_action']['argv'])
        self.assertTrue(report['remaining_work']['steps'])
        self.assertTrue(all(not row['done_at'] for row in work_ledger.read_current(self.root)['steps']))

    def test_another_item_can_join_before_independent_work_finishes(self):
        import production_plan_items
        path = self.plan(steps=False)
        self.answer(plans.advance(self.root, path))
        before = plans.advance(self.root, path)
        self.assertEqual(before['state'], 'work-required')
        f.write(self.root / 'another.txt', 'A second courier with a worn canvas bag.')
        added = production_plan_items.add(self.root, path, 'second', {
            'source': {'request': 'another.txt', 'route': 'prompt-only'}, 'result': {'scope': 'save'}})
        self.assertEqual(added['state'], 'active')
        self.assertEqual(added['items'][0]['name'], 'second')
        state = c.load(self.root / path)
        self.assertEqual(state['prior_checks'][-1]['remaining_work'], before['remaining_work'])
        self.assertEqual(state['items']['item-1']['status'], 'complete')
        self.assertIsNone(state['verification'])
        self.assertNotIn('remaining_work', state)

    def test_single_delivery_plan_reconciles_only_the_same_direct_work_completion(self):
        path = self.plan('delivery-only', steps=False)
        self.answer(plans.advance(self.root, path))
        waiting = plans.advance(self.root, path)
        self.assertEqual(waiting['state'], 'work-required')
        self.assertEqual(waiting['items'][0]['state'], 'complete')
        for step in work_ledger.read_current(self.root)['steps']:
            work_ledger.step_done(self.root, step['n'])
        other = f.copy_studio(self.root, self.root.parent / 'prepared-input-finish')

        closed = work_ledger.finish(self.root, self.run)
        journal = self.root / 'work/ledger.jsonl'
        task = work_ledger.task_path(self.root, closed['task_id'])
        before = c.read(journal), c.read(task), store.event_rows(self.root, self.run)
        for operation in (plans.advance, plans.inspect, plans.advance):
            completed = operation(self.root, path)
            self.assertEqual(completed['state'], 'complete')
            self.assertTrue(completed['verification']['ok'])
            self.assertEqual((c.read(journal), c.read(task), store.event_rows(self.root, self.run)), before)

        work_ledger.finish(other, self.run, scope='prepared-input')
        other_journal = c.read(other / 'work/ledger.jsonl')
        with self.assertRaisesRegex(ValueError, 'journal conflicts with the exact run evidence'):
            plans.advance(other, path)
        self.assertEqual(plans.inspect(other, path)['state'], 'work-required')
        self.assertEqual(c.read(other / 'work/ledger.jsonl'), other_journal)

    def test_formal_adoption_waits_for_open_work_question_before_closing(self):
        path = self.plan()
        question = work_ledger.block(self.root, 'Which synthetic archive note should accompany this result?')['questions'][-1]
        self.answer(plans.advance(self.root, path))
        waiting = plans.advance(self.root, path)
        self.assertEqual(waiting['state'], 'work-required', waiting)
        self.assertEqual(waiting['remaining_work']['questions'][0]['question_id'], question['question_id'])
        self.assertIsNotNone(work_ledger.read_current(self.root))
        events = store.event_rows(self.root, self.run)
        self.assertEqual(sum(row['event'] == 'adoption-result' for row in events), 1)
        work_ledger.respond(self.root, question['question_id'], 'Use the existing synthetic fixture note.', actor=ACTOR)
        completed = plans.advance(self.root, path)
        self.assertEqual(completed['state'], 'complete', completed)
        self.assertEqual(store.event_rows(self.root, self.run), events)

    def test_suspended_plan_finishes_only_its_actual_owner(self):
        path = self.plan()
        owner = work_ledger.read_current(self.root)['task_id']
        self.answer(plans.advance(self.root, path))
        work_ledger.suspend(self.root, reason='Continue independent fixture work while this result remains retained.')
        independent = work_ledger.begin(self.root, 'Unrelated synthetic task.', ['Keep this task open.'])
        completed = plans.advance(self.root, path)
        self.assertEqual(completed['state'], 'complete', completed)
        self.assertEqual(work_ledger.read_current(self.root), independent)
        self.assertEqual(c.load(work_ledger.task_path(self.root, owner))['work_state'], 'completed')

    def test_failed_view_validation_retains_results_without_closing_the_work(self):
        path = self.plan()
        self.answer(plans.advance(self.root, path))
        with patch('validate_studio.validate', return_value=['Synthetic inconsistent derived view']):
            blocked = plans.advance(self.root, path)
        self.assertEqual(blocked['state'], 'verification-required', blocked)
        self.assertFalse(blocked['verification']['ok'])
        self.assertIsNotNone(work_ledger.read_current(self.root))
        events = store.event_rows(self.root, self.run)
        completed = plans.advance(self.root, path)
        self.assertEqual(completed['state'], 'complete', completed)
        self.assertEqual(store.event_rows(self.root, self.run), events)

    def test_failed_projection_blocks_verified_milestone_even_when_studio_validation_passes(self):
        path = self.plan()
        task = work_ledger.read_current(self.root)
        work_ledger.bind_plan(self.root, task['task_id'], path, {str(step['n']): 'verified' for step in task['steps']})
        self.answer(plans.advance(self.root, path))
        failure = {'ok': False, 'diagnostics': [{'projection': 'gallery', 'message': 'Synthetic missing gallery input.'}]}
        with patch('studio_activity.refresh', return_value=failure), patch('validate_studio.validate', return_value=[]):
            blocked = plans.advance(self.root, path)
        self.assertEqual(blocked['state'], 'verification-required', blocked)
        self.assertFalse(blocked['verification']['ok'])
        self.assertIn(path, blocked['verification']['next_action']['argv'])
        self.assertTrue(all(not step['done_at'] for step in work_ledger.read_current(self.root)['steps']))
        events = store.event_rows(self.root, self.run)
        completed = plans.advance(self.root, path)
        self.assertEqual(completed['state'], 'complete', completed)
        self.assertEqual(store.event_rows(self.root, self.run), events)

    def test_prepare_only_finishes_without_selection_or_new_submission(self):
        import validate_studio
        path = self.plan('prepared-input')
        before = store.event_rows(self.root, self.run)
        import studio_workspace
        studio_workspace.add_character(self.root, 'other', 'general')
        (self.root / 'characters/other/sheet/sheet-data.json').unlink()
        self.assertTrue(any('characters/other: sheet/sheet-data.json' in error
                            for error in validate_studio.validate(self.root)))
        report = plans.advance(self.root, path)
        self.assertEqual(report['state'], 'complete', report)
        self.assertEqual(report['verification'], {'ok': True, 'scope': 'prepared-input'})
        self.assertEqual(before, store.event_rows(self.root, self.run))

    def test_plan_operations_detect_saved_publication_edits_between_calls(self):
        path = self.plan('prepared-input')
        self.assertEqual(plans.advance(self.root, path)['state'], 'complete')
        consumer = operations.run_dir(self.root, self.run) / 'consumer.json'
        original, before = consumer.read_bytes(), consumer.stat()
        self.assertTrue(original.endswith(b'\n'))
        consumer.write_bytes(original[:-1] + b'\t')
        os.utime(consumer, ns=(before.st_atime_ns, before.st_mtime_ns))
        request = {'source': {'run': self.run}, 'result': {'scope': 'prepared-input'}}
        calls = {'create': lambda: plans.create(self.root, request=request),
                 'inspect': lambda: plans.inspect(self.root, path),
                 'refresh': lambda: plans.refresh(self.root, path),
                 'advance': lambda: plans.advance(self.root, path)}
        for name, operation in calls.items():
            with self.subTest(operation=name), self.assertRaises(ProductionError) as caught:
                operation()
            self.assertEqual(caught.exception.diagnostic.code, 'ARTIFACT_CORRUPT')

    def test_plan_definition_change_does_not_retarget_saved_work(self):
        path = self.plan()
        definition = self.root / path
        definition = definition.parent / 'definition.json'
        value = c.load(definition)
        value['items'][0]['result']['scope'] = 'delivery-only'
        f.write(definition, value)
        with self.assertRaisesRegex(ValueError, 'definition changed'):
            plans.advance(self.root, path)

    def test_unchanged_answer_returns_normal_continuation_without_authorization_error(self):
        path = self.plan()
        owner = work_ledger.read_current(self.root)['task_id']
        owned_paths = (work_ledger.task_path(self.root, owner), self.root / 'work/current.json')
        owned_before = {file: file.read_bytes() for file in owned_paths}
        before = store.event_rows(self.root, self.run)
        one = plans.advance(self.root, path)
        two = plans.advance(self.root, path)
        self.assertEqual(one['items'][0]['current']['answer_file'], two['items'][0]['current']['answer_file'])
        self.assertIsNone(one['continuation_observation']['unchanged_since_previous'])
        self.assertTrue(two['continuation_observation']['unchanged_since_previous'])
        self.assertTrue(two['continuation_observation']['observed_now'])
        inspected = plans.inspect(self.root, path)
        self.assertFalse(inspected['continuation_observation']['observed_now'])
        self.assertNotEqual(two['state'], 'blocked')
        self.assertEqual(before, store.event_rows(self.root, self.run))
        self.assertEqual({file: file.read_bytes() for file in owned_paths}, owned_before)

    def test_finished_work_repairs_the_plan_after_an_interrupted_projection(self):
        path = self.plan('prepared-input')
        file = self.root / path
        publish = c.atomic

        def interrupted(target, raw, **kwargs):
            if target == file and c.decode(raw)['status'] == 'complete':
                raise OSError('Synthetic interruption after the work finish')
            return publish(target, raw, **kwargs)

        with patch.object(c, 'atomic', side_effect=interrupted), self.assertRaisesRegex(OSError, 'after the work finish'):
            plans.advance(self.root, path)
        stale = file.read_bytes()
        self.assertNotEqual(c.decode(stale)['status'], 'complete')
        self.assertIsNone(work_ledger.read_current(self.root))
        history = work_ledger.read_ledger(self.root)
        self.assertEqual(sum(e['event'] == 'finished' for e in history), 1)
        before = store.event_rows(self.root, self.run)
        with patch.object(plans, '_run', side_effect=AssertionError('repeated production')), \
                patch.object(work_ledger, 'finish_plan', side_effect=AssertionError('repeated completion')):
            self.assertEqual(plans.inspect(self.root, path)['state'], 'complete')
            self.assertEqual(file.read_bytes(), stale)
            report = plans.refresh(self.root, path)
            self.assertEqual(report['verification'], {'ok': True, 'scope': 'prepared-input'})
            self.assertEqual(c.load(file)['status'], 'complete')
            self.assertEqual(plans.advance(self.root, path)['state'], 'complete')
        self.assertEqual(work_ledger.read_ledger(self.root), history)
        self.assertEqual(store.event_rows(self.root, self.run), before)
        changed = c.decode(stale)
        changed['items']['item-1']['evidence'].clear()
        c.atomic_write_json(file, changed)
        with self.assertRaisesRegex(ValueError, 'differ from the finished task'):
            plans.advance(self.root, path)

    def test_repair_checks_the_saved_plan_before_projection_of_current_sheet_use(self):
        path = self.plan()
        self.answer(plans.advance(self.root, path))
        file = self.root / path
        publish = c.atomic

        def interrupted(target, raw, **kwargs):
            if target == file and c.decode(raw)['status'] == 'complete':
                raise OSError('Synthetic interruption after adoption')
            return publish(target, raw, **kwargs)

        with patch.object(c, 'atomic', side_effect=interrupted), self.assertRaisesRegex(OSError, 'after adoption'):
            plans.advance(self.root, path)
        state = c.load(file)
        state['items']['item-1'].pop('current_use', None)
        c.atomic_write_json(file, state)
        before = store.event_rows(self.root, self.run)
        with patch.object(curation, 'apply', side_effect=AssertionError('repeated adoption')):
            recovered = plans.advance(self.root, path)
        self.assertEqual(recovered['state'], 'complete')
        self.assertIn('current_use', recovered['items'][0])
        self.assertEqual(store.event_rows(self.root, self.run), before)

    def test_interrupted_task_after_journal_finish_recovers_without_repeating_effects(self):
        path = self.plan('prepared-input')
        with patch.object(work_ledger, '_save_finished_task', side_effect=OSError('Synthetic snapshot failure')), \
                self.assertRaisesRegex(OSError, 'snapshot failure'):
            plans.advance(self.root, path)
        history = work_ledger.read_ledger(self.root)
        self.assertEqual(history[-1]['event'], 'finished')
        with patch.object(plans, '_run', side_effect=AssertionError('repeated production')):
            self.assertEqual(plans.advance(self.root, path)['state'], 'complete')
        self.assertIsNone(work_ledger.read_current(self.root))
        self.assertEqual(work_ledger.read_ledger(self.root), history)

    def test_unbound_answer_is_preserved_without_becoming_a_new_decision(self):
        path = self.plan()
        folder = (self.root / path).parent / 'item-1'
        folder.mkdir(exist_ok=True)
        orphan = folder / 'curation.json'
        answer = {'reason': 'An unbound answer from a separate attempt.'}
        c.atomic_write_json(orphan, answer)
        waiting = plans.advance(self.root, path)
        opened = self.root / waiting['items'][0]['current']['answer_file']
        self.assertNotEqual(opened, orphan)
        self.assertEqual(c.load(orphan), answer)
        self.assertEqual(plans.advance(self.root, path)['items'][0]['phase'], 'curation')

    def test_inline_answer_preserves_an_edit_after_the_plan_opened(self):
        path = self.plan()
        pending = plans.advance(self.root, path)
        answer = self.answer(pending)
        before = (self.root / answer).read_bytes()
        with self.assertRaisesRegex(ProductionError, 'pending answer changed'):
            plans.advance(self.root, path, answer_file=answer, answer={'reason': 'A second writer.'})
        self.assertEqual((self.root / answer).read_bytes(), before)
        self.assertEqual(plans.advance(self.root, path)['state'], 'complete')

    def test_busy_work_writer_stops_and_preserves_the_pending_plan(self):
        path = self.plan('prepared-input')
        before = (self.root / path).read_bytes()
        update = plans._PlanUpdate(self.root, path)
        update.state['status'] = 'work-required'
        with work_ledger.task_update(self.root):
            self.assertEqual(plans.inspect(self.root, path)['state'], 'active')
            with self.assertRaisesRegex(ProductionError, 'Another operation is saving'):
                update.save()
        self.assertEqual((self.root / path).read_bytes(), before)
        self.assertEqual(plans.advance(self.root, path)['state'], 'complete')

    def test_plan_updates_compare_the_actual_acquired_revision(self):
        path = self.plan('prepared-input')
        first = plans._PlanUpdate(self.root, path)
        second = plans._PlanUpdate(self.root, path)
        first.state['status'] = 'work-required'
        second.state['status'] = 'blocked'
        first.save()
        with self.assertRaisesRegex(ProductionError, 'Another update changed this plan') as problem:
            second.save()
        self.assertEqual(problem.exception.diagnostic.details['next_action']['command'], 'plan')
        self.assertEqual(c.load(self.root / path), first.state)

    def test_interrupted_milestone_replay_restores_the_same_task_and_pointer(self):
        path = self.plan()
        plan = c.load(self.root / path)
        owner = plan['task_id']
        saved = work_ledger.task_path(self.root, owner)
        pointer = self.root / 'work/current.json'
        publish = c.atomic

        def interrupted(file, raw, **kwargs):
            if file == pointer:
                raise OSError('Synthetic interruption before current task publication')
            return publish(file, raw, **kwargs)

        with patch.object(c, 'atomic', side_effect=interrupted), \
                self.assertRaisesRegex(OSError, 'Synthetic interruption'):
            work_ledger.record_plan_stage(self.root, owner, 'results', plan['plan_id'], {'run': self.run})
        retained = c.load(saved)
        self.assertTrue(all(row['done_at'] for row in retained['steps']))
        self.assertTrue(all(row['done_at'] is None for row in c.load(pointer)['steps']))
        ledger = (self.root / 'work/ledger.jsonl').read_bytes()
        committed = saved.read_bytes()

        repeated = work_ledger.record_plan_stage(self.root, owner, 'results', plan['plan_id'], {'run': self.run})
        self.assertEqual(repeated, retained)
        self.assertEqual(saved.read_bytes(), committed)
        self.assertEqual(pointer.read_bytes(), c.encoded(retained))
        self.assertEqual((self.root / 'work/ledger.jsonl').read_bytes(), ledger)
        repaired = pointer.read_bytes()
        work_ledger.record_plan_stage(self.root, owner, 'results', plan['plan_id'], {'run': self.run})
        self.assertEqual(saved.read_bytes(), committed)
        self.assertEqual(pointer.read_bytes(), repaired)
        self.assertEqual((self.root / 'work/ledger.jsonl').read_bytes(), ledger)

    def test_an_unchanged_milestone_preserves_an_absent_current_pointer(self):
        path = self.plan()
        plan = c.load(self.root / path)
        owner = plan['task_id']
        saved = work_ledger.task_path(self.root, owner)
        pointer = self.root / 'work/current.json'
        pointer.unlink()
        before = saved.read_bytes()
        work_ledger.record_plan_stage(self.root, owner, 'prepared', plan['plan_id'], {'run': self.run})
        self.assertFalse(pointer.exists())
        self.assertIsNone(work_ledger.read_current(self.root))
        self.assertEqual(saved.read_bytes(), before)

    def test_typed_plan_selects_a_result_without_creating_or_authorizing_an_answer(self):
        import production_workflow
        parser = production_workflow.build_parser()
        args = parser.parse_args(['plan', '--root', str(self.root), '--run', self.run,
                                  '--scope', 'sheet', '--influence', 'identity'])
        request = plans.request_from_arguments(self.root, args)
        before = store.event_rows(self.root, self.run)
        report = plans.create(self.root, request=request)
        path = self.root / report['plan']
        self.assertEqual(c.load(path.parent / 'request.json'),
            {'source': {'run': self.run}, 'result': {'scope': 'sheet', 'influence': 'identity'}})
        self.assertEqual(before, store.event_rows(self.root, self.run))
        self.assertFalse((self.root / 'work/plan-request.json').exists())
        waiting = plans.advance(self.root, report['plan'])
        self.assertEqual(waiting['items'][0]['phase'], 'curation')
        self.assertEqual(c.load(self.root / waiting['items'][0]['current']['answer_file'])['reason'], '')
        self.assertEqual(before, store.event_rows(self.root, self.run))

    def test_typed_plan_rejects_mixed_declarations_before_work_effects(self):
        import production_workflow
        parser = production_workflow.build_parser()
        before = copy.deepcopy(work_ledger.read_current(self.root))
        for tail in (['--file', 'request.json', '--run', self.run, '--scope', 'sheet'],
                     ['--run', self.run, '--scope', 'sheet'],
                     ['--run', self.run, '--scope', 'sheet', '--influence', 'identity', '--feature', 'vocabulary']):
            args = parser.parse_args(['plan', '--root', str(self.root), *tail])
            with self.assertRaises(ValueError):
                plans.request_from_arguments(self.root, args)
        self.assertEqual(before, work_ledger.read_current(self.root))

    def test_typed_amend_scope_has_one_saved_owner_and_validates_before_work(self):
        import production_workflow
        parser = production_workflow.build_parser()
        f.write(self.root / 'revision.txt', 'Keep the selected subject and change only the numeric controls.')
        before = copy.deepcopy(work_ledger.read_current(self.root))
        args = parser.parse_args(['plan', '--root', str(self.root), '--request-file', 'revision.txt',
            '--from-run', self.run, '--scope', 'prepared-input', '--retain', 'identity',
            '--retain', 'target', '--change', 'controls.parameters'])
        request = plans.request_from_arguments(self.root, args)
        self.assertEqual(request['source']['change_scope'],
                         {'retain': ['identity', 'target'], 'change': ['controls.parameters']})
        self.assertEqual(before, work_ledger.read_current(self.root))
        for replacement in ({'run': self.run, 'change_scope': request['source']['change_scope']},
                            {**request['source'], 'operation': 'compose'},
                            {**request['source'], 'change_scope': {'retain': ['target'], 'change': ['target']}}):
            with self.subTest(source=replacement), self.assertRaises(ValueError):
                plans.create(self.root, request={'source': replacement, 'result': request['result']})
        self.assertEqual(before, work_ledger.read_current(self.root))

    def test_typed_plan_exposes_every_influence_owned_by_the_reference_contract(self):
        import contextlib
        import io
        import production_workflow
        from reference_contract import INTENDED_INFLUENCES
        parser = production_workflow.build_parser()
        for influence in INTENDED_INFLUENCES:
            args = parser.parse_args(['plan', '--root', str(self.root), '--run', self.run,
                                      '--scope', 'sheet', '--influence', influence])
            self.assertEqual(plans.request_from_arguments(self.root, args)['result']['influence'], influence)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(['plan', '--root', str(self.root), '--run', self.run,
                               '--scope', 'sheet', '--influence', 'scene'])

    def test_wrong_workspace_phase_returns_the_actual_candidate_observation_action(self):
        from production_diagnostics import ProductionError
        from production_workspace import workspace
        with self.assertRaises(ProductionError) as caught:
            workspace(self.root, self.run, phase='decision', candidate=self.candidate)
        diagnostic = caught.exception.diagnostic
        next_action = diagnostic.details['next_action']
        self.assertIn('observe', next_action['argv'])
        self.assertIn(self.candidate, next_action['argv'])
        self.assertIn('next_action', diagnostic.required_action)

    def test_direction_basis_error_names_the_actual_available_source_ids(self):
        import production_plan
        from production_diagnostics import ProductionError
        direction = copy.deepcopy(self.task['direction'])
        direction['basis'] = ['request-is-not-an-applied-source']
        with self.assertRaises(ProductionError) as caught:
            production_plan.validate(direction, self.task['sources'], self.task['criteria'])
        diagnostic = caught.exception.diagnostic
        self.assertEqual(diagnostic.pointer, '$.direction.basis')
        self.assertEqual(diagnostic.details['invalid_sources'], direction['basis'])
        self.assertEqual(diagnostic.details['available_sources'],
                         sorted(row['id'] for row in self.task['sources'] if row['disposition'] == 'applied'))
        self.assertIn('available_sources', diagnostic.required_action)

    def test_direction_criterion_error_names_the_actual_available_criterion_ids(self):
        import production_plan
        from production_diagnostics import ProductionError
        direction = copy.deepcopy(self.task['direction'])
        direction['decisions'][0]['criteria'] = ['A description is not the criterion ID.']
        with self.assertRaises(ProductionError) as caught:
            production_plan.validate(direction, self.task['sources'], self.task['criteria'])
        diagnostic = caught.exception.diagnostic
        self.assertEqual(diagnostic.pointer, '$.direction.decisions[0].criteria')
        self.assertEqual(diagnostic.details['invalid_criteria'], direction['decisions'][0]['criteria'])
        self.assertEqual(diagnostic.details['available_criteria'], sorted(row['id'] for row in self.task['criteria']))
        self.assertIn('available_criteria', diagnostic.required_action)

    def test_dependency_cycle_rejected_before_work_effects(self):
        request = {'items': [
            {'name': 'a', 'source': {'run': self.run}, 'result': {'scope': 'delivery-only'}, 'after': ['b']},
            {'name': 'b', 'source': {'run': self.run}, 'result': {'scope': 'delivery-only'}, 'after': ['a']}]}
        f.write(self.root / 'cycle.json', request)
        before = copy.deepcopy(work_ledger.read_current(self.root))
        with self.assertRaisesRegex(ValueError, 'cycle'):
            plans.create(self.root, 'cycle.json')
        self.assertEqual(before, work_ledger.read_current(self.root))

    def test_named_review_citations_bind_to_actual_criterion_and_candidate(self):
        draft = reviews.draft(self.root, self.run, self.candidate)
        answers = draft['choices']
        answers['reviewer'] = 'Synthetic observer'
        answers['observations'][0].update(observation='A local synthetic image is present.',
            interpretation='This establishes only fixture content.', limitations=['No image quality inference.'])
        for row in answers['checks'].values():
            row.update(verdict='pass', reason='Explicit synthetic test observation.')
        answers['conclusion'] = 'Synthetic local evidence assessed.'
        compiled = reviews.compile_answers(draft['binding'], answers)
        self.assertEqual(compiled['candidate'], self.candidate)
        self.assertTrue(all(row['observation_indices'] == [0] for row in compiled['checks']))
        answers['checks'][next(iter(answers['checks']))]['supports'] = ['missing']
        with self.assertRaisesRegex(ValueError, 'Supports'):
            reviews.compile_answers(draft['binding'], answers)

    def test_first_observer_receives_candidate_without_the_commission_or_criteria(self):
        draft = reviews.observe(self.root, self.run, self.candidate)
        self.assertEqual(set(draft['choices']), {'reviewer', 'observations'})
        self.assertEqual(draft['workspace']['phase'], 'observe')
        for field in ('criteria', 'basis', 'prepared_input', 'sources', 'source_context'):
            self.assertNotIn(field, draft['workspace'])
        self.assertTrue(draft['workspace']['candidate'])

    def test_changed_authority_refresh_keeps_the_previous_answer_and_requires_current_approval(self):
        path = self.plan()
        old = self.answer(plans.advance(self.root, path))
        original = (self.root / old).read_bytes()
        task = operations.read_run(self.root, self.run).prepared['task']['task_id']
        held = store.read_authority(self.root, task)
        current = copy.deepcopy(held.document)
        current['grants'][0]['revoked_at'] = c.now()
        f.write(self.root / 'revoked.json', current)
        store.import_authority(self.root, 'revoked.json', expected=held.event['sha256'])
        before = store.event_rows(self.root, self.run)
        blocked = plans.advance(self.root, path)
        self.assertEqual(blocked['state'], 'blocked', blocked)
        self.assertEqual(before, store.event_rows(self.root, self.run))
        fresh = plans.create(self.root, path)
        new = fresh['items'][0]['current']['answer_file']
        self.assertNotEqual(old, new)
        self.assertEqual((self.root / old).read_bytes(), original)
        self.assertEqual(fresh['items'][0]['current']['previous_answer'], old)
        self.assertFalse(c.load(self.root / new)['reason'])
        self.answer(fresh)
        complete = plans.advance(self.root, path)
        self.assertEqual(complete['state'], 'complete', complete)
        self.assertEqual(store.read_authority(self.root, task).document['grants'][0]['revoked_at'],
                         current['grants'][0]['revoked_at'])

    def test_invalid_source_result_is_rejected_before_binding_a_work_plan(self):
        f.write(self.root / 'invalid-request.json', {'source': {'run': self.run}, 'result': {'scope': 'save'}})
        before = copy.deepcopy(work_ledger.read_current(self.root))
        with self.assertRaisesRegex(ValueError, 'Image execution'):
            plans.create(self.root, 'invalid-request.json')
        self.assertEqual(before, work_ledger.read_current(self.root))

    def test_a_saved_complete_flag_does_not_supply_missing_formal_results(self):
        path = self.plan()
        state = c.load(self.root / path)
        state['items']['item-1']['status'] = 'complete'
        f.write(self.root / path, state)
        before = store.event_rows(self.root, self.run)
        with self.assertRaises(ValueError):
            plans.advance(self.root, path)
        self.assertEqual(before, store.event_rows(self.root, self.run))
        self.assertIsNotNone(work_ledger.read_current(self.root))

    def test_completed_plan_retry_preserves_a_later_withdrawal(self):
        path = self.plan()
        self.answer(plans.advance(self.root, path))
        self.assertEqual(plans.advance(self.root, path)['state'], 'complete')
        draft = curation.draft(self.root, {'kind': 'production', 'run': self.run, 'candidate': self.candidate},
                               {'scope': 'withdraw'})
        value = draft['choices']
        value['reason'] = 'The separate current synthetic instruction withdraws this canonical use.'
        value['approval'].update(actor=ACTOR, mode='direct',
            evidence={'path': 'adoption-basis.txt', 'locator': 'whole synthetic instruction'})
        for condition in value['stop_assessments']:
            condition.update(clear=True, evidence='This explicit synthetic withdrawal is current.')
        curation.apply(self.root, self.root / 'work/withdrawal', value, binding=draft['binding'])
        before = store.event_rows(self.root, self.run)
        result = plans.advance(self.root, path)
        self.assertEqual(result['state'], 'complete', result)
        self.assertEqual(result['items'][0]['current_use'], 'withdrawn')
        self.assertEqual(before, store.event_rows(self.root, self.run))


class WorkPlanDurabilityTests(unittest.TestCase):
    """A visible replacement does not settle a failed durable publication."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='work-plan-durability-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.task_id = '00000000-0000-4000-8000-000000000001'
        self.plan = 'work/plans/00000000-0000-4000-8000-000000000002/plan.json'
        self.steps = {'1': 'prepared'}
        task = {'task_id': self.task_id, 'work_state': 'active', 'questions': [],
                'steps': [{'n': 1, 'text': 'Prepare the selected work.', 'done_at': None}]}
        work_ledger.write_current(self.root, work_ledger.refreshed(task))
        c.atomic(self.root / self.plan, c.encoded({'status': 'active', 'task_id': self.task_id}))
        self.ledger = self.root / 'work/ledger.jsonl'
        c.atomic(self.ledger, b'')
        self.saved = work_ledger.task_path(self.root, self.task_id)
        self.pointer = self.root / 'work/current.json'
        self.original_pointer = self.pointer.read_bytes()
        self.flush_directory = c.fsync_dir

    def fail_task_flush_after_replacement(self, path):
        if path == self.saved.parent:
            retained = c.load(self.saved)
            self.assertEqual(retained['production_plan'], self.plan)
            self.assertEqual(retained['plan_steps'], self.steps)
            raise OSError(errno.EIO, 'Synthetic task directory flush failure after replacement')
        self.flush_directory(path)

    def test_binding_retry_completes_the_failed_directory_flush_before_updating_current(self):
        with patch.object(c, 'fsync_dir', side_effect=self.fail_task_flush_after_replacement), \
                self.assertRaisesRegex(OSError, 'task directory flush failure'):
            work_ledger.bind_plan(self.root, self.task_id, self.plan, self.steps)
        retained = self.saved.read_bytes()
        self.assertEqual(self.pointer.read_bytes(), self.original_pointer)
        flushed = []

        def flush(path):
            self.flush_directory(path)
            flushed.append(path)

        with patch.object(c, 'fsync_dir', side_effect=flush):
            result = work_ledger.bind_plan(self.root, self.task_id, self.plan, self.steps)
        self.assertIn(self.saved.parent, flushed)
        self.assertIn(self.pointer.parent, flushed)
        self.assertLess(flushed.index(self.saved.parent), flushed.index(self.pointer.parent))
        self.assertEqual(self.saved.read_bytes(), retained)
        self.assertEqual(c.load(self.saved), result)
        self.assertEqual(self.pointer.read_bytes(), c.encoded(result))
        self.assertEqual(self.ledger.read_bytes(), b'')

    def test_binding_retry_keeps_failing_when_its_directory_flush_still_fails(self):
        with patch.object(c, 'fsync_dir', side_effect=self.fail_task_flush_after_replacement):
            with self.assertRaisesRegex(OSError, 'task directory flush failure'):
                work_ledger.bind_plan(self.root, self.task_id, self.plan, self.steps)
            self.assertEqual(self.pointer.read_bytes(), self.original_pointer)
            with self.assertRaisesRegex(OSError, 'task directory flush failure'):
                work_ledger.bind_plan(self.root, self.task_id, self.plan, self.steps)
        self.assertEqual(self.pointer.read_bytes(), self.original_pointer)
        self.assertEqual(self.ledger.read_bytes(), b'')


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
