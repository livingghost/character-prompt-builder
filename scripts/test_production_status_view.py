"""Public navigation retains rework paths without repeating full decision material."""
from __future__ import annotations
import production_workflow as production_workflow_cli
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
import production_case_fixtures as fixtures
import production_acceptance
import production_execution as execution
import production_fixtures
import production_inputs
import production_status_view
import production_operations as workflow
import transport_synthetic
from test_production_execution import decisions
from test_production_report_view import resolved_action


def action_values(report, value):
    """Follow public root pointers before comparing actionable continuation trees."""
    if isinstance(value, dict):
        return {key: action_values(report, child) for key, child in resolved_action(report, value).items()}
    if isinstance(value, list):
        return [action_values(report, child) for child in value]
    return value


class StatusViewTests(unittest.TestCase):
    @staticmethod
    def build_case(base):
        return fixtures.create(base / 'studio', base / 'runtime'), {}

    @staticmethod
    def capture(root):
        run = workflow.prepare(root, 'task.json')['run']
        result = execution.execute(root, run, decisions_file=decisions(root, run))
        return run, result['runs'][0]['candidates'][0]

    @classmethod
    def build_captured(cls, base):
        from studio_activity import operation
        with operation(base / 'studio'):
            case, _ = cls.build_case(base)
            return case, cls.capture(case['root'])

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.template = fixtures.CaseTemplate.for_class(cls, cls.build_case)
        cls.captured_template = fixtures.CaseTemplate.for_class(cls, cls.build_captured)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self._case = None

    @property
    def case(self):
        if self._case is None:
            self._case, _ = fixtures.CaseTemplate.for_test(
                self, self.base, self.build_case, getattr(type(self), 'template', None))
        return self._case

    @property
    def root(self):
        return self.case['root']

    def cli(self, *arguments):
        result = production_fixtures.run_entrypoint(
            [sys.executable, production_workflow_cli.__file__, *arguments], cwd=Path.cwd())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def current_action(self, run):
        report = self.cli('status', '--root', str(self.root), '--run', run)
        return action_values(report, report['runs'][0]['next_action'])

    def captured(self):
        if self._case is not None:
            return self.capture(self.root)
        self._case, result = fixtures.CaseTemplate.for_test(
            self, self.base, self.build_captured, getattr(type(self), 'captured_template', None))
        return result

    def review(self, run, candidate, *, assessed=True, conclusion='The observed fixture is retained.'):
        value = workflow.draft_review(self.root, run, candidate)
        value.update(reviewer='Synthetic technical reviewer',
            observations=[{'evidence': 'candidate', 'locator': {'kind': 'whole'},
                'observation': 'The retained protocol fixture is a readable PNG.',
                'interpretation': 'Technical fixture observation only.',
                'limitations': ['No artistic inference.']}],
            conclusion=conclusion)
        if assessed:
            for check in value['checks']:
                check.update(verdict='pass', observation_indices=[0], reason='Observed synthetic output.')
        fixtures.write(self.root / 'review.json', value)
        return workflow.review(self.root, run, 'review.json')

    @fixtures.cold_case
    def test_custom_review_survives_partial_edit_and_log_cleanup_with_explicit_alternatives(self):
        run, candidate = self.captured()
        custom = 'work/review-in-progress.json'
        self.cli('draft-review', '--root', str(self.root), '--run', run,
                 '--candidate', candidate, '--out', custom)
        self.cli('logs-cleanup', '--root', str(self.root), '--before', '9999-01-01', '--apply')
        (self.root / custom).write_text('{"candidate":', encoding='utf-8')
        report = self.cli('status', '--root', str(self.root), '--run', run)
        state = report['runs'][0]
        self.assertEqual(state['integrity'], 'intact')
        self.assertEqual(state['candidates'], [candidate])
        continuation = action_values(report, state['next_action'])
        self.assertEqual(continuation['command'], 'status')
        self.assertEqual(continuation['draft'], custom)
        self.assertIn('incomplete or unreadable', continuation['reason'])
        for context in continuation['read_context']:
            self.assertEqual(context['argv'][-2:], ['--candidate', candidate])
        self.assertEqual((self.root / custom).read_text(encoding='utf-8'), '{"candidate":')
        second = 'work/another-review.json'
        self.cli('draft-review', '--root', str(self.root), '--run', run,
                 '--candidate', candidate, '--out', second)
        action = self.current_action(run)
        self.assertEqual(action['command'], 'status')
        self.assertNotIn('draft', action)
        self.assertEqual({item['draft'] for item in action['alternatives']}, {custom, second})
        self.assertFalse(any(row['event'] == 'review' for row in workflow.read_run(self.root, run).rows))

    def test_recorded_review_changes_basis_without_erasing_old_draft(self):
        run, candidate = self.captured()
        custom = 'work/first-review.json'
        self.cli('draft-review', '--root', str(self.root), '--run', run,
                 '--candidate', candidate, '--out', custom)
        before = (self.root / custom).read_bytes()
        self.review(run, candidate, assessed=False)
        report = self.cli('status', '--root', str(self.root), '--run', run)
        action = action_values(report, report['runs'][0]['next_action'])
        self.assertEqual(action['command'], 'draft-review')
        self.assertNotEqual(action['draft'], custom)
        self.assertEqual((self.root / custom).read_bytes(), before)
        self.assertIn(custom, [item['path'] for item in report['current_task']['authoring']['decision_drafts']])

    def test_explicit_run_keeps_unrelated_decision_history_in_the_complete_report(self):
        import production_authoring_state
        import production_report_view
        run = workflow.prepare(self.root, 'task.json')['run']
        other = workflow.prepare(self.root, 'task.json')['run']
        task_id = workflow.read_run(self.root, run).prepared['task']['task_id']
        paths = []
        for number in range(64):
            path = f'work/retained-review-{number:03d}.json'
            fixtures.write(self.root / path, {'synthetic': 'Retained unfinished review decisions.'})
            production_authoring_state.remember_decision_draft(self.root, task_id,
                run if number < 12 else other, 'review', path)
            paths.append(path)
        ledger_before = (self.root / 'work/ledger.jsonl').read_bytes()
        events_before = workflow.read_run(self.root, run).rows
        drafts_before = {path: (self.root / path).read_bytes() for path in paths}
        complete = execution.status(self.root, run)
        workflow.schema_check(complete, 'status')
        found = complete['current_task']['authoring']['decision_drafts']
        self.assertEqual(len(found), 64)
        self.assertEqual({row['relation'] for row in found if row['run'] == other}, {'task-history'})
        result = production_report_view.present(self.root, complete, command='status', run=run)
        workflow.schema_check(result, 'status-summary')
        authoring = result['current_task']['authoring']
        self.assertEqual(len(authoring['decision_drafts']), 8)
        self.assertTrue(all(row['run'] == run and row['relation'] == 'selected-run'
                            for row in authoring['decision_drafts']))
        self.assertEqual(authoring['decision_drafts_summary'], {'total': 64, 'omitted': 56,
            'matching': 12, 'unrelated': 52,
            'full_report': result['full_report'] + '#/current_task/authoring/decision_drafts'})
        self.assertEqual(c.load(self.root / result['full_report']), complete)
        self.assertEqual((self.root / 'work/ledger.jsonl').read_bytes(), ledger_before)
        self.assertEqual(workflow.read_run(self.root, run).rows, events_before)
        self.assertEqual({path: (self.root / path).read_bytes() for path in paths}, drafts_before)
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False, indent=2).encode('utf-8')), 32 * 1024)

    def test_unregistered_canonical_review_remains_available(self):
        run, candidate = self.captured()
        identity = c.content_id({'run': run, 'candidate': candidate, 'basis': None,
                                'grant': None, 'scope': None})[:24]
        path = f'production/decisions/{run}/review/{identity}.json'
        fixtures.write(self.root / path, workflow.draft_review(self.root, run, candidate))
        before = (self.root / path).read_bytes()
        action = self.current_action(run)
        self.assertEqual((action['command'], action['draft']), ('review', path))
        self.assertEqual((self.root / path).read_bytes(), before)

    def test_reused_path_and_competing_publisher_never_offer_another_candidate_draft(self):
        task = c.load(self.root / 'task.json')
        task['generation']['count'] = 2
        task['recording'] = None
        fixtures.write(self.root / 'task.json', task)
        run = workflow.prepare(self.root, 'task.json')['run']
        first, second = execution.execute(self.root, run,
            decisions_file=decisions(self.root, run))['runs'][0]['candidates']
        reused = 'work/reused-review.json'
        self.cli('draft-review', '--root', str(self.root), '--run', run,
                 '--candidate', first, '--out', reused)
        (self.root / reused).unlink()
        self.cli('draft-review', '--root', str(self.root), '--run', run,
                 '--candidate', second, '--out', reused)
        raced = 'work/competing-review.json'
        write = production_workflow_cli._write_new
        def competing_writer(root, out, value):
            if value['candidate'] == first:
                production_workflow_cli._write_decision_draft(root, run, 'review', out,
                    workflow.draft_review(root, run, second), candidate=second)
            write(root, out, value)
        with patch.object(production_workflow_cli, '_write_new', side_effect=competing_writer):
            with self.assertRaises(ValueError):
                production_workflow_cli._write_decision_draft(self.root, run, 'review', raced,
                    workflow.draft_review(self.root, run, first), candidate=first)
        report = self.cli('status', '--root', str(self.root), '--run', run)
        action = action_values(report, report['runs'][0]['next_action'])
        options = {item['read_context'][0]['argv'][-1]: item for item in action['alternatives']}
        self.assertEqual(options[first]['command'], 'draft-review')
        self.assertNotIn(options[first]['draft'], {reused, raced})
        self.assertEqual(options[second]['command'], 'status')
        self.assertEqual({item['draft'] for item in options[second]['alternatives']}, {reused, raced})
        for path in (reused, raced):
            self.assertEqual(c.load(self.root / path)['candidate'], second)
        self.assertFalse(any(row['event'] == 'review' for row in workflow.read_run(self.root, run).rows))

    def test_custom_acceptance_and_selection_remain_separate_explicit_choices(self):
        run, candidate = self.captured()
        self.review(run, candidate)
        acceptance, selection = 'work/acceptance.json', 'work/selection.json'
        self.cli('draft-acceptance', '--root', str(self.root), '--run', run,
                 '--candidate', candidate, '--out', acceptance)
        action = self.current_action(run)
        self.assertEqual((action['command'], action['draft']), ('accept', acceptance))
        authority = execution.status(self.root, run)['runs'][0]['authority']
        document = copy.deepcopy(authority['document'])
        another = copy.deepcopy(document['grants'][0])
        another['id'] = 'another-selection-grant'
        document['grants'].append(another)
        fixtures.write(self.root / authority['source_path'], document)
        self.cli('authority-import', '--root', str(self.root), '--file', authority['source_path'],
                 '--expected-event', authority['event_sha256'])
        action = self.current_action(run)
        self.assertEqual((action['command'], action['draft']), ('accept', acceptance))
        self.cli('draft-selection', '--root', str(self.root), '--run', run,
                 '--candidate', candidate, '--out', selection)
        action = self.current_action(run)
        self.assertEqual(action['command'], 'status')
        self.assertNotIn('draft', action)
        self.assertEqual({(item['command'], item['draft']) for item in action['alternatives']},
                         {('accept', acceptance), ('select', selection)})
        self.review(run, candidate, conclusion='A new technical review of the retained fixture.')
        action = self.current_action(run)
        self.assertEqual(action['command'], 'draft-acceptance')
        self.assertNotIn(action['draft'], {acceptance, selection})
        self.assertTrue((self.root / acceptance).is_file())
        self.assertTrue((self.root / selection).is_file())

    def test_custom_slot_acceptance_tracks_placement_without_overwriting_prior_draft(self):
        import studio_placement
        run, candidate = self.captured()
        self.review(run, candidate)
        previous, current = 'work/first-slot-acceptance.json', 'work/moved-slot-acceptance.json'
        self.cli('draft-acceptance', '--root', str(self.root), '--run', run,
                 '--candidate', candidate, '--scope', 'studio-slot', '--out', previous)
        original = (self.root / previous).read_bytes()
        action = self.current_action(run)
        self.assertEqual((action['command'], action['draft']), ('accept', previous))

        placement = studio_placement.draft(self.root, 'robot', 'it-0001', 'scene.delivery')
        placement.update(by='Synthetic fixture curator', at='2026-11-11T00:00:00Z',
                         reason='Retain this fixture image under the authored scene destination.')
        studio_placement.reassign(self.root, placement)
        report = self.cli('status', '--root', str(self.root), '--run', run)
        action = action_values(report, report['runs'][0]['next_action'])
        self.assertEqual(action['command'], 'draft-acceptance')
        self.assertNotEqual(action['draft'], previous)
        self.assertTrue(all(item.get('draft') != previous for item in action.get('alternatives', [])))
        self.assertIn(previous, [item['path'] for item in report['current_task']['authoring']['decision_drafts']])

        self.cli('draft-acceptance', '--root', str(self.root), '--run', run,
                 '--candidate', candidate, '--scope', 'studio-slot', '--out', current)
        action = self.current_action(run)
        self.assertEqual((action['command'], action['draft']), ('accept', current))
        self.assertNotEqual(c.load(self.root / previous)['expected_placement'],
                            c.load(self.root / current)['expected_placement'])
        self.assertEqual((self.root / previous).read_bytes(), original)

    def test_custom_outcome_continues_original_claim_without_another_send(self):
        run = workflow.prepare(self.root, 'task.json')['run']
        with patch.object(transport_synthetic, 'send', side_effect=TimeoutError('Synthetic unanswered send')) as send:
            execution.execute(self.root, run, decisions_file=decisions(self.root, run))
            execution.resume(self.root, run)
            self.assertEqual(send.call_count, 1)
        custom = 'work/provider-outcome.json'
        draft = self.cli('draft-outcome', '--root', str(self.root), '--run', run, '--out', custom)
        before = workflow.read_run(self.root, run).rows
        action = self.current_action(run)
        self.assertEqual(action['command'], 'resume')
        self.assertEqual(action['argv'][-2:], ['--outcome-file', custom])
        self.assertEqual(c.load(self.root / custom)['claim'], draft['claim'])
        self.assertEqual(workflow.read_run(self.root, run).rows, before)

    def test_open_work_reports_draft_edits_and_keeps_each_saved_run_continuation(self):
        waiting = workflow.prepare(self.root, 'task.json')['run']
        sent, _ = self.captured()
        task = c.load(self.root / 'task.json')
        brief = self.root / next(source['path'] for source in task['sources'] if source['id'] == 'brief')
        brief.write_bytes(brief.read_bytes() + b'\nA later synthetic edit.\n')
        report = execution.status(self.root)
        workflow.schema_check(report, 'status')
        runs = {item['run']: item for item in report['runs']}
        self.assertEqual(runs[waiting]['readiness'], 'authorization_required')
        self.assertEqual(runs[waiting]['freshness_diagnostics'], [])
        self.assertEqual([item['code'] for item in runs[waiting]['freshness_notices']], ['SOURCE_CHANGED'])
        self.assertEqual(runs[waiting]['next_action']['command'], 'draft-execution')
        # The sent run reports the edit and still continues from its retained candidate.
        self.assertEqual(runs[sent]['readiness'], 'ready')
        self.assertEqual(runs[sent]['next_action']['command'], 'draft-review')
        self.assertIsNone(runs[sent]['authorization_requirements'])
        self.assertIsNotNone(runs[waiting]['authorization_requirements'])
        # Open runs left by closed work are compared when they are selected by their ID.
        import work_ledger
        task = work_ledger.read_current(self.root)
        task['work_state'] = 'completed'
        work_ledger.save_task(self.root, task)
        left = next(item for item in execution.status(self.root)['runs'] if item['run'] == waiting)
        self.assertEqual((left['readiness'], left['freshness_diagnostics']), ('unchecked', []))
        self.assertEqual(left['next_action']['command'], 'status')
        self.assertEqual(left['next_action']['argv'][-2:], ['--run', waiting])
        chosen = execution.status(self.root, waiting)['runs'][0]
        self.assertEqual(chosen['readiness'], 'authorization_required')
        self.assertEqual(chosen['freshness_diagnostics'], [])
        self.assertEqual([item['code'] for item in chosen['freshness_notices']], ['SOURCE_CHANGED'])
        # A sent one keeps its own continuation without the comparison.
        kept = next(item for item in execution.status(self.root)['runs'] if item['run'] == sent)
        self.assertEqual((kept['readiness'], kept['freshness_diagnostics']), ('unchecked', []))
        self.assertEqual(kept['next_action']['command'], 'draft-review')

    def test_saved_run_and_new_preparation_keep_their_respective_inputs_after_draft_edits(self):
        draft = authoring_fixtures.authoring_inputs(self.root, 'task.json', 'authored')
        run = workflow.prepare(self.root, choices=draft['choices_file'])['run']
        prepared = workflow.read_run(self.root, run).prepared
        source = self.root / prepared['authoring']['source_map']['authoring.delivery']['file']
        source.write_bytes(source.read_bytes() + b'\nA later synthetic addition.\n')
        state = execution.status(self.root, run)['runs'][0]
        self.assertEqual(state['readiness'], 'authorization_required')
        self.assertEqual(state['freshness_diagnostics'], [])
        self.assertIn('SOURCE_CHANGED', [item['code'] for item in state['freshness_notices']])
        action = state['next_action']
        self.assertEqual((action['command'], action['argv'][-4:-2]), ('draft-execution', ['--run', run]))
        # The run's own task file is its published copy and does not hold the edit.
        self.assertNotEqual(prepared['task_path'], 'task.json')
        again = workflow.prepare(self.root, choices=draft['choices_file'])['run']
        self.assertIn('A later synthetic addition.',
                      workflow.read_run(self.root, again).artifacts['package.json']['generation_payload']['prompt'])
        self.assertNotIn('A later synthetic addition.',
                         workflow.read_run(self.root, run).artifacts['package.json']['generation_payload']['prompt'])
        (self.root / draft['choices_file']).unlink()
        restored = execution.status(self.root, run)['runs'][0]['next_action']
        self.assertEqual(restored, action)

    def test_removed_published_draft_is_no_longer_a_branch_of_the_work(self):
        import shutil
        import production_authoring_state
        authoring_fixtures.authoring_inputs(self.root, 'task.json', 'work/first')
        authoring_fixtures.authoring_inputs(self.root, 'task.json', 'work/second')
        report = production_authoring_state.inspect(self.root)
        self.assertTrue(report['selection_required'])
        self.assertEqual({row['directory'] for row in report['inputs']}, {'work/first', 'work/second'})
        shutil.rmtree(self.root / 'work/first')
        report = production_authoring_state.inspect(self.root)
        self.assertFalse(report['selection_required'])
        self.assertEqual([(row['directory'], row['state']) for row in report['inputs']], [('work/second', 'choices')])
        authoring = execution.status(self.root)['current_task']['authoring']
        self.assertEqual([row['directory'] for row in authoring['inputs']], ['work/second'])

    def test_changed_guidance_stays_future_work_until_the_saved_source_is_selected_or_edited(self):
        from knowledge_documents import record_path
        import production_authoring_state
        import production_report_view
        import route_reading
        import work_ledger
        draft = authoring_fixtures.authoring_inputs(self.root, 'task.json', 'work/saved-input')
        path = draft['choices_file']
        run = workflow.prepare(self.root, choices=path)['run']
        loaded = workflow.read_run(self.root, run)
        before = execution.status(self.root, run)
        self.assertEqual(before['current_task']['focus'], 'execution')
        kept = {file.relative_to(loaded.directory).as_posix(): file.read_bytes()
                for file in loaded.directory.rglob('*') if file.is_file()}
        task_path = work_ledger.task_path(self.root, loaded.prepared['task']['task_id'])
        task_bytes = task_path.read_bytes()
        choices_bytes = (self.root / path).read_bytes()
        reading_bytes = (self.root / 'work/reads.jsonl').read_bytes()
        document = next(item for item in loaded.prepared['route_reading']['documents']
                        if item['document_id'] == 'references/runtime/production-preparation')
        canonical_path = record_path(document['document_id'])
        original = c.load(route_reading.ROOT / canonical_path)
        selected = next(section for section in original['sections']
                        if section['id'] == document['sections'][0]['section_id'])
        selected['body'] += '\nCurrent synthetic preparation guidance changed.\n'
        changed = self.base / 'changed-current-guidance.json'
        changed.write_bytes(c.encoded(original))
        require = route_reading.require_route_reading

        def current_source(name):
            return (changed if name == canonical_path else route_reading.ROOT / name).read_bytes()

        def verify_current(record, **arguments):
            return require(record, **{**arguments, 'read_source': current_source})

        with patch.object(route_reading, 'require_route_reading', side_effect=verify_current):
            full = execution.status(self.root, run)
            workflow.schema_check(full, 'status')
            current = full['current_task']
            self.assertEqual(current['focus'], 'execution')
            self.assertFalse(current['authoring']['pending'])
            row = next(item for item in current['authoring']['inputs'] if item['current'])
            self.assertFalse(row['changed_since_save'])
            self.assertEqual(row['prepared_run'], run)
            future = row['future_authoring']
            self.assertEqual([item['code'] for item in future['unresolved']], ['TARGET_GUIDANCE_REQUIRED'])
            self.assertEqual([item['document_id'] for item in future['unresolved'][0]['source_changes']['changes']],
                             [document['document_id']])
            self.assertEqual(future['authoring_stage']['stage'], 'prepare')
            self.assertIn(path, future['fresh_context_action']['argv'])
            self.assertEqual(full['runs'][0]['readiness'], before['runs'][0]['readiness'])
            self.assertEqual(full['runs'][0]['readiness_diagnostics'], before['runs'][0]['readiness_diagnostics'])
            self.assertEqual(full['runs'][0]['next_action'], before['runs'][0]['next_action'])
            result = production_report_view.present(self.root, full, command='status', run=run)
            workflow.schema_check(result, 'status-summary')
            self.assertFalse(any(item.get('code') == 'TARGET_GUIDANCE_REQUIRED' for item in result['blockers']))
            self.assertTrue(any(item.get('code') == 'AUTHORIZATION_REQUIRED' for item in result['blockers']))
            self.assertEqual(resolved_action(result, result['current_task']['preparation_completion'])['argv'],
                             current['preparation_completion']['argv'])
            self.assertIn('/future_authoring', result['current_task']['authoring']['inputs'][0]['future_authoring']['full_report'])
            self.assertEqual(c.load(self.root / result['full_report']), full)
            self.assertEqual(task_path.read_bytes(), task_bytes)
            self.assertEqual((self.root / path).read_bytes(), choices_bytes)
            self.assertEqual((self.root / 'work/reads.jsonl').read_bytes(), reading_bytes)

            selected = production_authoring_state.inspect(self.root, choices=path, run=run)
            self.assertTrue(selected['pending'])
            self.assertIn(path, selected['fresh_context_action']['argv'])
            self.assertEqual([item['code'] for item in selected['authoring_stage']['unresolved']],
                             ['TARGET_GUIDANCE_REQUIRED'])
            self.assertNotIn('future_authoring', next(item for item in selected['inputs'] if item['current']))
            self.assertTrue(selected['stage_actions'])

            source = self.root / loaded.prepared['authoring']['source_map']['authoring.delivery']['file']
            source.write_bytes(source.read_bytes() + b'\nA later synthetic source edit.\n')
            edited = execution.status(self.root, run)
            self.assertEqual(edited['current_task']['focus'], 'authoring')
            authoring = edited['current_task']['authoring']
            self.assertTrue(authoring['pending'])
            self.assertIn(path, authoring['fresh_context_action']['argv'])
            self.assertTrue(authoring['stage_actions'])
            row = next(item for item in authoring['inputs'] if item['current'])
            self.assertTrue(row['changed_since_save'])
            self.assertNotIn('future_authoring', row)
            edited_summary = production_status_view.summary(self.root, edited, run=run)
            self.assertTrue(any(item.get('code') == 'TARGET_GUIDANCE_REQUIRED'
                                for item in edited_summary['blockers']))
            self.assertEqual(edited['runs'][0]['next_action'], before['runs'][0]['next_action'])
            self.assertEqual({file.relative_to(loaded.directory).as_posix(): file.read_bytes()
                              for file in loaded.directory.rglob('*') if file.is_file()}, kept)
            self.assertEqual(task_path.read_bytes(), task_bytes)
            self.assertEqual((self.root / 'work/reads.jsonl').read_bytes(), reading_bytes)

    def test_preparation_reading_that_no_longer_verifies_is_a_notice(self):
        run = workflow.prepare(self.root, 'task.json')['run']
        (self.root / 'work/reads.jsonl').write_bytes(b'')
        state = execution.status(self.root, run)['runs'][0]
        workflow.schema_check(execution.status(self.root, run), 'status')
        self.assertEqual(state['freshness_diagnostics'], [])
        [notice] = state['freshness_notices']
        self.assertEqual((notice['severity'], notice['phase']), ('warning', 'freshness'))
        self.assertNotEqual(state['readiness'], 'blocked')
        result = execution.execute(self.root, run, decisions_file=decisions(self.root, run))
        self.assertTrue(result['execution_completed'])

    def test_selected_status_links_to_run_logs_without_scanning_operations(self):
        import operation_context
        settings = self.case['settings']
        runtime = ['--state-file', str(settings.state_file.resolve()), '--cache-dir', str(settings.cache_dir.resolve()),
                   '--managed-root', str(settings.managed_root.resolve()), '--pack-root', str(self.case['pack'].resolve())]
        run = self.cli('prepare', '--root', str(self.root), '--task', 'task.json', *runtime)['run']
        with patch.object(operation_context, '_log_folders', side_effect=AssertionError('log history scanned')):
            summary = self.cli('status', '--root', str(self.root), '--run', run)
            full = c.load(self.root / summary['full_report'])
        workflow.schema_check(full, 'status')
        workflow.schema_check(summary, 'status-summary')
        action = summary['runs'][0]['logs_action']
        self.assertEqual(action, full['runs'][0]['logs_action'])
        self.assertEqual(action['command'], 'logs')
        self.assertEqual(action['argv'][2:], ['logs', '--root', str(self.root), '--run', run])
        self.assertNotIn('log_count', summary['runs'][0])
        self.assertNotIn('logs', full['runs'][0])
        operations = self.cli(*action['argv'][2:])['operations']
        self.assertIn('prepare', [row['metadata']['arguments']['command'] for row in operations])
        self.assertTrue(all(row['metadata']['context']['run'] == run for row in operations))

    def test_an_unimported_authority_edit_is_reported_before_execution(self):
        from production_diagnostics import ProductionError
        run = workflow.prepare(self.root, 'task.json')['run']
        state = execution.status(self.root, run)['runs'][0]
        self.assertIsNone(state['authority']['source_edited'])
        self.assertNotIn('AUTHORITY_SOURCE_NOT_IMPORTED', [item['code'] for item in state['readiness_diagnostics']])
        decision_file = decisions(self.root, run)
        source = state['authority']['source_path']
        path = self.root / source
        imported = path.read_bytes()
        # The author adds a grant in the file and forgets to import it.
        document = json.loads(imported)
        document['grants'].append({**copy.deepcopy(document['grants'][0]), 'id': 'added-in-file-only'})
        fixtures.write(path, document)
        state = execution.status(self.root, run)['runs'][0]
        edited = state['authority']['source_edited']
        self.assertEqual((edited['path'], edited['imported_sha256']), (source, c.digest(imported)))
        self.assertEqual(edited['current_sha256'], c.digest(path.read_bytes()))
        self.assertIn('changed after its import', state['authority']['update_action']['reason'])
        [warning] = [item for item in state['readiness_diagnostics'] if item['code'] == 'AUTHORITY_SOURCE_NOT_IMPORTED']
        self.assertEqual((warning['severity'], warning['file']), ('warning', source))
        self.assertIn('authority-import', warning['required_action'])
        drafted = execution.draft_execution(self.root, run, 'fixture-grant')
        self.assertEqual(drafted['authority']['source_edited'], edited)
        chosen = c.load(self.root / decision_file)
        for item in chosen['decisions']:
            item['grant'] = 'added-in-file-only'
        fixtures.write(self.root / decision_file, chosen)
        with self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, run, decisions_file=decision_file)
        self.assertTrue(caught.exception.diagnostic.required_action.startswith(source + ' changed after its import'))
        self.assertEqual(caught.exception.diagnostic.details['authority_source_edited'], edited)
        # Restoring the imported bytes clears the report.
        path.write_bytes(imported)
        self.assertIsNone(execution.status(self.root, run)['runs'][0]['authority']['source_edited'])

    def test_unsent_run_without_registered_authority_names_its_initial_draft(self):
        case = fixtures.create(self.base / 'unregistered', self.base / 'unregistered-runtime', with_authority=False)
        run = workflow.prepare(case['root'], 'task.json')['run']
        state = execution.status(case['root'], run)['runs'][0]
        self.assertEqual(state['readiness'], 'authorization_required')
        self.assertIsNone(state['authority']['event_sha256'])
        action = state['authority']['update_action']
        self.assertEqual(action['command'], 'draft-initial-authority')
        self.assertEqual(action['argv'][action['argv'].index('--run') + 1], run)
        self.assertIn('--out', action['argv'])
        self.assertTrue(state['readiness_diagnostics'][0]['required_action'].startswith(
            'The work task has no registered authority: import it first'))

    def test_summary_keeps_state_and_executable_full_evidence_without_mutation(self):
        draft = authoring_fixtures.authoring_inputs(self.root, 'task.json', 'authored')
        run = workflow.prepare(self.root, choices=draft['choices_file'])['run']
        full = execution.status(self.root, run)
        before = copy.deepcopy(full)
        result = production_status_view.summary(self.root, full, run=run)
        workflow.schema_check(result, 'status-summary')
        original_requirements = full['runs'][0]['authorization_requirements']
        protected = result['runs'][0]['authorization_requirements']['protected_criteria']
        self.assertEqual(action_values(result, protected), original_requirements['protected_criteria'])
        from production_report_view import VALUE_LIMIT, authorization_requirements
        many = copy.deepcopy(original_requirements)
        many['protected_criteria']['changes'] = [
            {'id': 'criterion-' + str(index), 'before': None, 'after': {'text': 'Synthetic criterion.'}}
            for index in range(VALUE_LIMIT + 2)]
        many['requirements'].append({'operation': 'submit', 'targets': ['output'],
            'selected_grant': 'protected-fixture', 'selected_actor': 'assistant', 'eligible': False,
            'candidates': [{'grant': 'protected-fixture', 'actor': 'assistant', 'operations': ['submit'],
                'eligible': False, 'granted': ['output'], 'missing': [],
                'diagnostics': [{'code': 'GRANT_SCOPE_EXCEEDED', 'cause': 'protected-criteria-changed'}]}],
            'diagnostics': []})
        bounded = copy.deepcopy(result)
        bounded['runs'][0]['authorization_requirements'] = authorization_requirements(many)
        workflow.schema_check(bounded, 'status-summary')
        changes = bounded['runs'][0]['authorization_requirements']['protected_criteria']['changes']
        self.assertEqual((len(changes['items']), changes['total'], changes['omitted']),
                         (VALUE_LIMIT, VALUE_LIMIT + 2, 2))
        self.assertEqual(bounded['runs'][0]['authorization_requirements']['requirements'][-1]['ineligible_reasons'],
                         {'protected-criteria': 1})
        for unknown_owner in (bounded['runs'][0]['authorization_requirements'],
                              bounded['runs'][0]['authorization_requirements']['protected_criteria']):
            unknown_owner['unowned_field'] = True
            with self.assertRaisesRegex(ValueError, 'unexpected properties'):
                workflow.schema_check(bounded, 'status-summary')
            del unknown_owner['unowned_field']
        self.assertEqual(full, before)
        self.assertEqual(result['diagnostics'], full['diagnostics'])
        for field in ('submissions', 'captured_outputs', 'usage_complete'):
            self.assertEqual(result['execution_records'][field], full['execution_records'][field])
        for field in ('staging_details', 'unregistered_publications'):
            self.assertEqual(result['inventory'][field]['total'], len(full[field]))
        actual = result['runs'][0]
        original = full['runs'][0]
        for field in ('readiness', 'submission', 'capture', 'task_disposition', 'next_action',
                      'readiness_diagnostics'):
            self.assertEqual(action_values(result, actual[field]), original[field])
        self.assertEqual(actual['authority']['event_sha256'], original['authority']['event_sha256'])
        self.assertNotIn('document', actual['authority'])
        self.assertIn('document', original['authority'])
        self.assertEqual(result['current_task']['authoring']['pending'], full['current_task']['authoring']['pending'])
        self.assertEqual(action_values(result, result['current_task']['authoring']['next_actions']),
                         full['current_task']['authoring']['next_actions'])
        public = self.cli('status', '--root', str(self.root), '--run', run)
        workflow.schema_check(public, 'status-summary')
        saved = c.load(self.root / public['full_report'])
        workflow.schema_check(saved, 'status')
        self.assertEqual(saved['runs'][0]['authority']['document'], original['authority']['document'])
        action = resolved_action(public, public['details_action'])['argv']
        retrieved = subprocess.run(action, capture_output=True, text=True, encoding='utf-8',
                                   env=dict(os.environ), check=False)
        self.assertEqual(retrieved.returncode, 0, retrieved.stdout + retrieved.stderr)
        complete = json.loads(retrieved.stdout)
        workflow.schema_check(complete, 'status')
        self.assertEqual(complete['runs'][0]['authority']['document'], original['authority']['document'])

    def test_multiple_candidates_each_offer_their_own_continuation(self):
        task = c.load(self.root / 'task.json')
        task['generation']['count'] = 2
        task['recording'] = None
        fixtures.write(self.root / 'task.json', task)
        run = workflow.prepare(self.root, 'task.json')['run']
        result = execution.execute(self.root, run, decisions_file=decisions(self.root, run))
        state = result['runs'][0]
        self.assertEqual(len(state['candidates']), 2)
        action = state['next_action']
        self.assertTrue(action['requires_author_input'])
        self.assertEqual(action['command'], 'status')
        alternatives = action['alternatives']
        self.assertEqual(len(alternatives), 2)
        candidates = set()
        for option in alternatives:
            self.assertEqual(option['command'], 'draft-review')
            candidates.add(option['argv'][option['argv'].index('--candidate') + 1])
            self.assertEqual([context['argv'][context['argv'].index('--phase') + 1]
                              for context in option['read_context']], ['observe', 'review'])
        self.assertEqual(candidates, set(state['candidates']))
        self.assertFalse(any(row['event'] == 'selection' for row in workflow.read_run(self.root, run).rows))

    def test_editing_review_draft_does_not_hide_saved_candidate_or_redirect_context(self):
        run = workflow.prepare(self.root, 'task.json')['run']
        result = execution.execute(self.root, run, decisions_file=decisions(self.root, run))
        original = result['runs'][0]
        action = original['next_action']
        path = self.root / action['draft']
        path.parent.mkdir(parents=True, exist_ok=True)
        for authored in ('{"candidate":', json.dumps({'candidate': '0' * 64})):
            path.write_text(authored, encoding='utf-8')
            state = execution.status(self.root, run)['runs'][0]
            self.assertEqual(state['integrity'], 'intact')
            self.assertEqual(state['candidates'], original['candidates'])
            self.assertEqual(state['next_action']['draft'], action['draft'])
            self.assertEqual(state['next_action']['read_context'], action['read_context'])

    def test_delivery_scope_and_work_diagnostics_are_independent_of_slot_navigation(self):
        run = workflow.prepare(self.root, 'task.json')['run']
        result = execution.execute(self.root, run, decisions_file=decisions(self.root, run))
        candidate = result['runs'][0]['candidates'][0]
        review = workflow.draft_review(self.root, run, candidate)
        review.update(reviewer='Synthetic technical reviewer',
            observations=[{'evidence': 'candidate', 'locator': {'kind': 'whole'},
                'observation': 'The synthetic protocol fixture saved its 32 by 32 PNG.',
                'interpretation': 'Technical fixture observation; no artistic claim.',
                'limitations': ['Synthetic service only.']}],
            checks=[{'criterion': 'output', 'verdict': 'pass', 'observation_indices': [0],
                     'reason': 'The synthetic fixture has its declared dimensions.'}],
            conclusion='Technical output is available.', unresolved=[])
        fixtures.write(self.root / 'review.json', review)
        workflow.review(self.root, run, 'review.json')
        with patch.object(production_acceptance, 'slot_state', side_effect=ValueError('Unreadable slot view.')):
            state = execution.status(self.root, run)['runs'][0]
        self.assertEqual(state['integrity'], 'intact')
        action = state['next_action']
        self.assertEqual(action['command'], 'draft-acceptance')
        self.assertEqual(action['argv'][action['argv'].index('--scope') + 1], 'delivery-only')
        self.assertIn('Unreadable slot view', action['alternatives'][0]['reason'])
        choice = production_acceptance.draft(self.root, run, candidate)
        choice['reason'] = 'Deliver this explicitly reviewed technical fixture.'
        fixtures.write(self.root / 'acceptance.json', choice)
        production_acceptance.accept(self.root, run, decision_file='acceptance.json')
        import work_ledger
        with patch.object(work_ledger, 'finish_state', side_effect=OSError('Unreadable work completion.')):
            report = execution.status(self.root, run)
        self.assertFalse(report['ok'])
        self.assertEqual(report['runs'][0]['integrity'], 'intact')
        self.assertEqual(report['runs'][0]['task_disposition'], 'completed')
        self.assertEqual(report['current_task']['next_actions'][0]['command'], 'show')
        self.assertEqual(report['current_task']['diagnostics'][0]['phase'], 'work-finish')


class InputPublicationRecoveryTests(unittest.TestCase):
    """Follow a failed public draft's owning recovery, without opening work twice."""

    def setUp(self):
        import work_ledger
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / 'studio'
        self.root.mkdir()
        self.enterContext(production_fixtures.scratch_home(self.base / 'home'))
        pack, settings, _ = fixtures.synthetic_catalog(self.base / 'runtime')
        self.runtime = ['--state-file', str(settings.state_file), '--cache-dir', str(settings.cache_dir),
                        '--managed-root', str(settings.managed_root), '--pack-root', str(pack)]
        self.request = '  Synthetic request: a quiet traveler with a blue cup.\r\nKeep the current request.\r\n'.encode()
        (self.root / 'request.txt').write_bytes(self.request)
        self.directory = 'work/initial-input'
        self.start = [sys.executable, production_workflow_cli.__file__, 'draft-inputs',
            '--root', str(self.root), '--operation', 'compose', '--route', 'generation',
            '--artifact', 'image', '--execution', 'external', '--model', fixtures.MODEL_ID,
            '--service', 'synthetic', '--request-file', 'request.txt',
            '--new-task', 'Develop this explicit synthetic request.', '--out-dir', self.directory,
            *self.runtime]
        self.assertIsNone(work_ledger.read_current(self.root))

    def invoke(self, argv, *, code=0):
        result = production_fixtures.run_entrypoint(argv, cwd=self.base)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def failure(self, report):
        problem = c.load(self.root / report['full_report'])['diagnostics'][0]
        original = problem['original_diagnostic']
        for field in ('code', 'message', 'phase', 'file', 'pointer', 'blocked_checks'):
            self.assertEqual(problem[field], original[field])
        return problem, action_values(report, report['next_action'])

    def one_work(self):
        import work_ledger
        task = work_ledger.read_current(self.root)
        opened = [json.loads(line) for line in (self.root / 'work/ledger.jsonl').read_text(encoding='utf-8').splitlines()
                  if json.loads(line)['event'] == 'opened']
        self.assertEqual([row['task_id'] for row in opened], [task['task_id']])
        self.assertFalse((self.root / 'production/records.sqlite3').exists())
        return task

    def resume_unpublished(self, report):
        import production_authoring_state as state
        problem, action = self.failure(report)
        task_id = self.one_work()['task_id']
        self.assertFalse((self.root / self.directory).exists())
        registration = state._input_registration(self.root, task_id, self.directory)
        held_runtime = registration['details']['runtime_arguments']
        self.assertEqual(action['command'], 'draft-inputs')
        self.assertNotIn('--new-task', action['argv'])
        for option, value in [('task-id', task_id), ('route', 'generation'), ('artifact', 'image'),
                              ('execution', 'external'), ('model', fixtures.MODEL_ID),
                              ('service', 'synthetic'), ('out-dir', self.directory)]:
            self.assertEqual(action['argv'][action['argv'].index('--' + option) + 1], value)
        request = action['argv'][action['argv'].index('--request-file') + 1]
        self.assertEqual((self.root / request).read_bytes(), self.request)
        resumed = self.invoke(action['argv'])
        choices = c.load(self.root / resumed['choices_file'])
        self.assertEqual(choices['authoring']['task']['task_id'], task_id)
        self.assertEqual(choices['authoring']['task']['artifact'], 'image')
        self.assertEqual(choices['authoring']['task']['execution'], 'external')
        self.assertEqual(state._input_registration(self.root, task_id, self.directory)
                         ['details']['runtime_arguments'], held_runtime)
        self.assertEqual(self.one_work()['task_id'], task_id)
        self.assertEqual(c.load(self.root / resumed['context_file'])['current_request']['text'].encode(), self.request)
        return problem

    def test_changed_source_failure_resumes_the_captured_request_in_the_same_work(self):
        publish = production_inputs._publish
        changed = b'A different live request written after acquisition.\n'

        def change_before_publication(*args, **kwargs):
            (self.root / 'request.txt').write_bytes(changed)
            return publish(*args, **kwargs)

        with patch.object(production_inputs, '_publish', side_effect=change_before_publication) as call:
            failed = self.invoke(self.start, code=2)
        self.assertEqual(call.call_count, 1)
        problem = self.resume_unpublished(failed)
        self.assertIn('input reference bytes differ', problem['message'])
        self.assertEqual((self.root / 'request.txt').read_bytes(), changed)

    def test_rename_failure_returns_public_same_task_recovery(self):
        with patch.object(c, 'publish_directory', side_effect=OSError('Synthetic rename failure.')) as rename:
            failed = self.invoke(self.start, code=4)
        self.assertEqual(rename.call_count, 1)
        problem = self.resume_unpublished(failed)
        self.assertEqual(problem['code'], 'ARTIFACT_PUBLISH_FAILED')
        self.assertEqual(problem['message'], 'Synthetic rename failure.')

    def test_failure_after_rename_inspects_the_existing_publication_without_rebuilding(self):
        publish = c.publish_directory

        def fail_after_publication(stage, target):
            publish(stage, target)
            raise OSError('Synthetic failure after the directory was published.')

        with patch.object(c, 'publish_directory', side_effect=fail_after_publication) as rename:
            failed = self.invoke(self.start, code=4)
        self.assertEqual(rename.call_count, 1)
        problem, action = self.failure(failed)
        self.assertEqual(problem['message'], 'Synthetic failure after the directory was published.')
        task_id = self.one_work()['task_id']
        self.assertEqual(action['command'], 'inspect-inputs')
        directory = self.root / self.directory
        before = {path.relative_to(directory).as_posix(): path.read_bytes()
                  for path in directory.rglob('*') if path.is_file()}
        self.assertIn('choices.json', before)
        inspected = self.invoke(action['argv'])
        self.assertEqual(c.load(directory / 'choices.json')['authoring']['task']['task_id'], task_id)
        self.assertEqual({path.relative_to(directory).as_posix(): path.read_bytes()
                          for path in directory.rglob('*') if path.is_file()}, before)
        self.assertEqual(self.one_work()['task_id'], task_id)
        self.assertNotEqual((inspected.get('next_action') or {}).get('command'), 'draft-inputs')

    def test_missing_registration_keeps_the_original_failure_and_uses_owner_inspection(self):
        import production_authoring_state as state
        import work_ledger
        from production_diagnostics import ProductionError
        original = ProductionError('SOURCE_CHANGED', 'Synthetic selected source changed.',
            phase='input-capture', file='request.txt', pointer='$', expected='selected', actual='changed',
            required_action='Inspect the actual source change.')
        expected = original.diagnostic.as_dict()

        def remove_registration_and_fail(stage, target):
            task_id = work_ledger.read_current(self.root)['task_id']
            path = state._directory(self.root, task_id) / ('draft-inputs-' + c.content_id(self.directory) + '.json')
            path.unlink()
            raise original

        with patch.object(c, 'publish_directory', side_effect=remove_registration_and_fail):
            failed = self.invoke(self.start, code=2)
        problem, action = self.failure(failed)
        self.assertEqual(problem['original_diagnostic'], expected)
        self.assertEqual((problem['expected'], problem['actual']), ('selected', 'changed'))
        self.assertEqual(action['command'], 'inspect-inputs')
        self.assertNotIn('--new-task', action['argv'])
        self.invoke(action['argv'])
        self.assertFalse((self.root / self.directory).exists())
        self.one_work()


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
