"""Run-bound authority authoring, literal instructions and shared judgments.

Every instruction and approval here is an explicit synthetic fixture. The
transport is local; these checks establish no real user consent or live send.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import production_authority_drafts as drafts
import production_case_fixtures as fixtures
import production_decisions
import production_execution as execution
import production_operations as workflow
import production_store as store
import transport_synthetic
from production_diagnostics import ProductionError
from production_fixtures import ACTOR
from test_production_execution import decisions


class AuthorityDraftTests(unittest.TestCase):
    @staticmethod
    def build(base):
        case = fixtures.create(base / 'studio', base / 'runtime', with_upscale=True)
        return case, {'run': workflow.prepare(case['root'], 'task.json')['run']}

    @classmethod
    def setUpClass(cls):
        cls._case_template = fixtures.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.case, metadata = fixtures.CaseTemplate.for_test(self, Path(temporary.name), self.build,
                                                           self._case_template)
        self.root, self.run = self.case['root'], metadata['run']
        self.loaded = workflow.read_run(self.root, self.run)
        self.task_id = self.loaded.prepared['task']['task_id']

    def authority(self):
        return store.read_authority(self.root, self.task_id)

    def import_full(self, value):
        fixtures.write(self.root / 'changed-authority.json', value)
        return store.import_authority(self.root, 'changed-authority.json', expected=self.authority().event['sha256'])

    def approval(self, *, approved=True):
        (self.root / 'actual-instruction.txt').write_bytes(
            b'Explicit synthetic principal instruction for this prepared request. Not user consent.\r\n')
        report = execution.draft_principal_approval(self.root, self.run, 'actual-instruction.txt',
                                                    self.authority().document['issuer'])
        value = report['choices']
        if approved is not None:
            value['approval'] = {'approved': approved, 'scope': 'Explicit synthetic approval of this one request.'}
        fixtures.write(self.root / 'principal-approval.json', value)
        return value

    def update(self, *, evidence='principal-approval.json'):
        report = execution.draft_authority_update(self.root, self.run, evidence)
        value = report['choices']
        for item in value['grants']:
            item.update(actor=ACTOR, mode='direct', reason='Explicit synthetic authority addition. Not user consent.')
            if item['operation'] == 'submit':
                item['submission_validation_modes'] = [report['required_validation_mode']]
        return value

    def import_update(self, value, *, expected=None, report_changes=False):
        fixtures.write(self.root / 'authority-update.json', value)
        return store.import_authority(self.root, 'authority-update.json',
            expected=expected or value['expected_event'], report_changes=report_changes)

    def stopped_decisions(self):
        value = copy.deepcopy(self.authority().document)
        value['stop_conditions'] = [
            {'id': 'single-trial', 'text': 'The synthetic instruction still permits this one trial.'},
            {'id': 'preserve-history', 'text': 'The existing synthetic preparation remains intact.'}]
        self.import_full(value)
        path = decisions(self.root, self.run)
        return path, c.load(self.root / path)

    def stopped_upscale(self):
        self.stopped_decisions()
        run = workflow.prepare(self.root, fixtures.upscale_task(self.root))['run']
        path = decisions(self.root, run)
        choices = c.load(self.root / path)
        for item in choices['shared_stop_assessments']:
            item.update(clear=True, evidence='Explicit synthetic evidence of the original condition for this upscale.')
        fixtures.write(self.root / path, choices)
        return run, path

    def change_stop_text(self):
        value = copy.deepcopy(self.authority().document)
        value['stop_conditions'][0]['text'] = 'A changed synthetic condition under the same id.'
        return self.import_full(value)

    def test_initial_authority_guidance_and_registered_update_keep_their_owners(self):
        import production_document_contracts as contracts
        held = self.authority()
        before = copy.deepcopy(held.event)
        with tempfile.TemporaryDirectory() as temporary:
            empty_root = Path(temporary)
            initial = store.authority_snapshot(empty_root, self.task_id, None)
            self.assertIsNone(initial['document'])
            self.assertIsNone(initial['event_sha256'])
            self.assertIsNone(initial['source_path'])
            action = initial['update_action']
            self.assertEqual(action['command'], 'authority-import')
            self.assertNotIn('--expected-event', action['argv'])
            explain = contracts.explain_action('authority')
            self.assertIn(explain['shown'], action['reason'])
            self.assertIn('first import', action['reason'])
            self.assertIn('draft-authority-update', action['reason'])
            completed = subprocess.run(explain['argv'], text=True, capture_output=True, encoding='utf-8')
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            contract = json.loads(completed.stdout)
            self.assertEqual(contract['schema'], 'schemas/authoring/production-authority.schema.json')
            self.assertIn('templates/realization/production-authority.json', contract['example_paths'])
            self.assertEqual(list(empty_root.iterdir()), [])
        current = store.authority_snapshot(self.root, self.task_id, held, run=self.run)
        action = current['update_action']
        self.assertEqual(action['command'], 'authority-import')
        self.assertEqual(action['argv'][action['argv'].index('--expected-event') + 1], before['sha256'])
        self.assertEqual(current['document'], held.document)
        self.assertEqual(current['event_sha256'], before['sha256'])
        self.assertIn('observed predecessor', action['reason'])
        self.assertNotIn('first import', action['reason'])
        self.assertEqual(self.authority().event, before)

    def protected_change(self):
        """Prepare an explicitly authored change, retaining a real same-series baseline."""
        from production_fixtures import bind_work_basis
        task = c.load(self.root / 'task.json')
        unchanged = copy.deepcopy(task['criteria'][0])
        changing = {**unchanged, 'id': 'changing', 'text': 'The original explicit synthetic requirement.'}
        removed = {**unchanged, 'id': 'removed', 'text': 'A former explicit synthetic requirement.'}
        baseline = None
        for name, criteria in (
                ('criteria-baseline.json', [unchanged, changing, removed]),
                ('criteria-changed.json', [unchanged, {**changing, 'text': 'The newly authorized synthetic requirement.'},
                    {**unchanged, 'id': 'added', 'text': 'An additional explicit hard synthetic requirement.'}])):
            value = copy.deepcopy(task)
            value['criteria'] = criteria
            bind_work_basis(self.root, value, request='Explicit synthetic requirements for ' + name + '. Not user consent.')
            fixtures.write(self.root / name, value)
            selected = workflow.prepare(self.root, name)['run']
            if baseline is None:
                baseline = selected
        self.run = selected
        self.loaded = workflow.read_run(self.root, self.run)
        current = copy.deepcopy(self.authority().document)
        current['grants'][0]['protected_criteria'] = ['output', 'changing', 'removed', 'added']
        self.import_full(current)
        return baseline

    def test_protected_criteria_are_visible_before_execute_and_refusal_keeps_every_record(self):
        import production_report_view
        import production_workspace
        baseline = self.protected_change()
        held = self.authority()
        original = workflow.read_run(self.root, baseline).prepared
        original_bytes = (workflow.run_dir(self.root, baseline) / 'prepared.json').read_bytes()
        report = execution.draft_execution(self.root, self.run, 'fixture-grant')
        requirements = report['authorization_requirements']
        direction = requirements['requirements'][0]
        self.assertEqual(requirements['state'], 'action-required')
        self.assertFalse(direction['eligible'])
        problem = direction['diagnostics'][0]
        self.assertEqual((problem['code'], problem['cause']), ('INPUT_CONSISTENCY_ERROR', 'protected-criteria-changed'))
        self.assertEqual((problem['grant'], problem['comparison_run'], problem['production_id']),
                         ('fixture-grant', baseline, original['task']['production_id']))
        self.assertEqual((problem['file'], problem['pointer']), ('changed-authority.json', '/grants/0/protected_criteria'))
        self.assertEqual(problem['repair_action']['command'], 'authority-import')
        before = {item['id']: item for item in original['task']['criteria']}
        after = {item['id']: item for item in self.loaded.prepared['task']['criteria']}
        self.assertEqual(problem['changes'], [{'id': key, 'before': before.get(key), 'after': after.get(key)}
                         for key in ('added', 'changing', 'removed')])
        for guidance in (
                production_workspace.workspace(self.root, self.run, phase='decision'),
                execution.draft_authority_update(self.root, self.run),
                execution.status(self.root, self.run)['runs'][0]):
            with self.subTest(view=sorted(guidance)):
                needs = guidance['authorization_requirements']
                self.assertEqual(needs['state'], 'action-required')
                self.assertEqual(needs['protected_criteria']['comparison_run'], baseline)
                compact = production_report_view.authorization_requirements(needs)
                self.assertEqual(compact['requirements'][0]['ineligible_reasons'], {'protected-criteria': 1})
                self.assertEqual(compact['requirements'][0]['missing_targets'], [])
                self.assertEqual(compact['protected_criteria']['changes'], problem['changes'])
        path = decisions(self.root, self.run)
        with patch.object(transport_synthetic, 'send') as send, self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, self.run, decisions_file=path)
        send.assert_not_called()
        self.assertEqual(caught.exception.diagnostic.details['changes'], problem['changes'])
        self.assertEqual(store.event_rows(self.root, self.run), [])
        self.assertEqual(self.authority().event, held.event)
        self.assertEqual((workflow.run_dir(self.root, baseline) / 'prepared.json').read_bytes(), original_bytes)

    def test_authored_addition_can_preserve_invariants_and_authorize_the_actual_change(self):
        self.protected_change()
        previous = copy.deepcopy(self.authority().document['grants'][0])
        criteria = copy.deepcopy(self.loaded.prepared['task']['criteria'])
        self.approval()
        update = self.update()
        direction = next(item for item in update['grants'] if item['operation'] == 'direction')
        direction['protected_criteria'] = ['output']
        self.import_update(update)
        held = self.authority()
        self.assertEqual(held.document['grants'][0], previous)
        report = execution.draft_execution(self.root, self.run, 'fixture-grant')
        self.assertFalse(report['authorization_requirements']['requirements'][0]['eligible'])
        old = report['authorization_requirements']['requirements'][0]['diagnostics'][0]
        self.assertIsNone(old['file'])
        self.assertEqual(old['repair_owner']['event_sha256'], held.event['sha256'])
        self.assertEqual(old['repair_action']['command'], 'draft-authority-update')
        self.assertIn(self.run, old['repair_action']['argv'])
        value = c.load(self.root / decisions(self.root, self.run))
        for choice in value['decisions']:
            choice['grant'] = next(item['id'] for item in update['grants'] if item['operation'] == choice['operation'])
        fixtures.write(self.root / 'changed-decisions.json', value)
        with patch.object(transport_synthetic, 'send', wraps=transport_synthetic.send) as send:
            result = execution.execute(self.root, self.run, decisions_file='changed-decisions.json')
        self.assertTrue(result['execution_completed'])
        self.assertEqual(send.call_count, 1)
        self.assertEqual(workflow.read_run(self.root, self.run).prepared['task']['criteria'], criteria)
        self.assertTrue(all(item['strength'] == 'hard' for item in criteria))

    def test_revision_compares_its_parent_and_an_independent_series_has_no_prior_constraint(self):
        from pack_manager import generate_uuid7
        self.protected_change()
        revised = copy.deepcopy(self.loaded.prepared['task'])
        revised['criteria'][0]['text'] = 'A further explicit synthetic revision.'
        with self.assertRaises(ProductionError) as caught:
            workflow.validate_protected_criteria(self.root, self.loaded.prepared,
                self.authority().document['grants'][0], revised=revised, authority=self.authority())
        problem = caught.exception.diagnostic.as_dict()
        self.assertEqual((problem['comparison'], problem['comparison_run'], problem['operation']),
                         ('revision', self.run, 'edit'))
        self.assertEqual([item['id'] for item in problem['changes']], ['output'])
        task = c.load(self.root / 'criteria-changed.json')
        task['production_id'] = generate_uuid7()
        task['criteria'].append({**task['criteria'][0], 'id': 'removed',
                                'text': 'The independent series declares its own explicit requirement.'})
        fixtures.write(self.root / 'independent-series.json', task)
        separate = workflow.prepare(self.root, 'independent-series.json')['run']
        report = execution.draft_execution(self.root, separate, 'fixture-grant')
        self.assertEqual(report['authorization_requirements']['state'], 'covered')
        comparison = report['authorization_requirements']['protected_criteria']
        self.assertIsNone(comparison['comparison_run'])
        self.assertEqual(comparison['changes'], [])

    def test_instruction_bytes_and_derived_reference_bindings_are_retained_without_approval(self):
        raw = '\ufeff  明示した合成指示。\r\nKeep these exact spaces.  \r\n'.encode('utf-8')
        (self.root / 'literal.txt').write_bytes(raw)
        prior = self.authority().event
        report = execution.draft_principal_approval(self.root, self.run, 'literal.txt', prior['data']['authority']['issuer'])
        value = report['choices']
        self.assertEqual(value['instruction']['text'].encode('utf-8'), raw)
        self.assertEqual(value['instruction']['sha256'], c.digest(raw))
        self.assertEqual(value['approval'], {'approved': None, 'scope': ''})
        payload = self.loaded.artifacts['execution-plan.json']['operations'][-1]['payload']
        self.assertEqual(value['binding']['request_sha256'], payload['request_sha256'])
        self.assertEqual(value['binding']['target'], payload['request_contract']['sealed']['target'])
        self.assertEqual(value['binding']['references']['bindings'], payload['request_contract']['sealed']['bindings'])
        self.assertEqual(value['binding']['references']['media'], payload['request_contract']['sealed']['media'])
        self.assertEqual(self.authority().event, prior)
        self.assertEqual(store.event_rows(self.root, self.run), [])

    def criteria_reselection_case(self):
        from production_fixtures import bind_work_basis
        task = c.load(self.root / 'task.json')
        task['criteria'].append({**task['criteria'][0], 'id': 'retired',
            'text': 'The former explicitly protected synthetic requirement.'})
        bind_work_basis(self.root, task, request='Explicit synthetic baseline commission. Not user consent.')
        fixtures.write(self.root / 'criteria-before.json', task)
        baseline = workflow.prepare(self.root, 'criteria-before.json')['run']
        authority = copy.deepcopy(self.authority().document)
        authority['grants'][0]['protected_criteria'] = ['output', 'retired']
        untouched = copy.deepcopy(authority['grants'][0])
        untouched.update(id='unchanged-grant', protected_criteria=['output'])
        authority['grants'].append(untouched)
        self.import_full(authority)
        changed = copy.deepcopy(task)
        changed['criteria'][1] = {**changed['criteria'][1], 'id': 'replacement',
            'text': 'The newly commissioned explicit synthetic requirement.'}
        bind_work_basis(self.root, changed, request='Explicit synthetic replacement commission. Not user consent.')
        fixtures.write(self.root / 'criteria-after.json', changed)
        (self.root / 'changed-commission.txt').write_text(
            'Explicit synthetic instruction replacing the former requirement and retaining output. Not user consent.\n',
            encoding='utf-8')
        return baseline, changed, untouched

    def criteria_update(self, baseline):
        value = execution.draft_authority_update(self.root, baseline, 'changed-commission.txt',
            phase='criteria', criteria_file='criteria-after.json')['choices']
        for item in value['criteria_reselection']['replacements']:
            item.update(protected_criteria=['output', 'replacement'],
                reason='The explicit synthetic changed commission replaces only the retired requirement.')
        return value

    def test_criteria_reselection_continues_same_task_and_keeps_history_and_untouched_grants(self):
        from production_compiler import check_task
        completed = execution.execute(self.root, self.run, decisions_file=decisions(self.root, self.run))
        self.assertTrue(completed['execution_completed'])
        historical_events = store.event_rows(self.root, self.run)
        baseline, changed, untouched = self.criteria_reselection_case()
        original = (workflow.run_dir(self.root, baseline) / 'prepared.json').read_bytes()
        before = self.authority().event
        blocked = check_task(self.root, 'criteria-after.json')
        problem = next(item for item in blocked['diagnostics'] if item.get('undeclared_criteria'))
        self.assertEqual(problem['undeclared_criteria'], ['retired'])
        self.assertIn('criteria', problem['repair_action']['argv'])
        update = self.criteria_update(baseline)
        self.assertEqual([item['grant'] for item in update['criteria_reselection']['replacements']], ['fixture-grant'])
        self.assertEqual(self.authority().event, before)
        result = self.import_update(update, report_changes=True)
        self.assertEqual(result['changed_grants'], {'added': [], 'removed': [], 'revoked': [], 'updated': ['fixture-grant']})
        held = self.authority()
        self.assertEqual(held.document['grants'][1], untouched)
        self.assertEqual(held.document['stop_conditions'], before['data']['authority']['stop_conditions'])
        self.assertEqual(held.document['grants'][0]['criteria_basis']['criteria'], changed['criteria'])
        self.assertEqual({key: value for key, value in held.document['grants'][0].items()
                          if key not in {'protected_criteria', 'criteria_basis'}},
                         {key: value for key, value in before['data']['authority']['grants'][0].items()
                          if key != 'protected_criteria'})
        self.assertEqual((workflow.run_dir(self.root, baseline) / 'prepared.json').read_bytes(), original)
        run = workflow.prepare(self.root, 'criteria-after.json')['run']
        prepared = workflow.read_run(self.root, run).prepared
        self.assertEqual(prepared['task']['task_id'], self.task_id)
        self.assertEqual(prepared['task']['production_id'], changed['production_id'])
        self.assertEqual(prepared['task']['criteria'], changed['criteria'])
        needs = execution.draft_execution(self.root, run, 'fixture-grant')['authorization_requirements']
        self.assertEqual(needs['state'], 'covered')
        # Imported criterion proof, not a live mutable file, remains authoritative.
        (self.root / 'criteria-after.json').unlink()
        workflow.validate_protected_criteria(self.root, prepared, held.document['grants'][0], authority=held)
        history = store.event_rows(self.root, 'authority:' + self.task_id)
        self.assertIn(before, history)
        self.assertEqual(history[-1]['sha256'], held.event['sha256'])
        self.assertEqual(store.event_rows(self.root, self.run), historical_events)
        historical = execution.status(self.root, self.run)['runs'][0]
        self.assertEqual((historical['integrity'], historical['capture'], historical['registration']),
                         ('intact', 'complete', 'registered'))

    def test_reselected_new_criterion_remains_protected_at_direction_and_edit_boundaries(self):
        from production_fixtures import bind_work_basis
        baseline, changed, _ = self.criteria_reselection_case()
        self.import_update(self.criteria_update(baseline))
        run = workflow.prepare(self.root, 'criteria-after.json')['run']
        loaded = workflow.read_run(self.root, run)
        revised = copy.deepcopy(changed)
        revised['criteria'][1]['text'] = 'An unauthorized different requirement under the same id.'
        with self.assertRaises(ProductionError) as caught:
            workflow.validate_protected_criteria(self.root, loaded.prepared, self.authority().document['grants'][0],
                revised=revised, authority=self.authority())
        self.assertEqual(caught.exception.diagnostic.details['comparison'], 'authority-criteria-basis')
        self.assertEqual([item['id'] for item in caught.exception.diagnostic.details['changes']], ['replacement'])
        bind_work_basis(self.root, revised, request='Synthetic future changed realization, with no authority update.')
        fixtures.write(self.root / 'criteria-drifted.json', revised)
        drifted = workflow.prepare(self.root, 'criteria-drifted.json')['run']
        requirements = execution.draft_execution(self.root, drifted, 'fixture-grant')['authorization_requirements']
        self.assertTrue(all(not item['eligible'] for item in requirements['requirements']))
        self.assertEqual({item['operation'] for item in requirements['diagnostics']}, {'direction', 'submit'})
        path = decisions(self.root, drifted)
        with patch.object(transport_synthetic, 'send') as send, self.assertRaises(ProductionError):
            execution.execute(self.root, drifted, decisions_file=path)
        send.assert_not_called()
        self.assertEqual(store.event_rows(self.root, drifted), [])

    def test_reselected_grant_cannot_cross_task_or_production_ownership(self):
        from pack_manager import generate_uuid7
        from production_fixtures import bind_work_basis
        baseline, changed, _ = self.criteria_reselection_case()
        wrong = copy.deepcopy(changed)
        wrong['task_id'] = 'another-task'
        fixtures.write(self.root / 'foreign-criteria.json', wrong)
        with self.assertRaises(ProductionError) as caught:
            execution.draft_authority_update(self.root, baseline, 'changed-commission.txt',
                phase='criteria', criteria_file='foreign-criteria.json')
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
        self.import_update(self.criteria_update(baseline))
        wrong = copy.deepcopy(changed)
        wrong['production_id'] = generate_uuid7()
        bind_work_basis(self.root, wrong, request='Explicit separate synthetic production.')
        fixtures.write(self.root / 'other-production.json', wrong)
        run = workflow.prepare(self.root, 'other-production.json')['run']
        requirements = execution.draft_execution(self.root, run, 'fixture-grant')['authorization_requirements']
        self.assertTrue(all(not item['eligible'] for item in requirements['requirements']))
        self.assertTrue(all(item['code'] == 'GRANT_SCOPE_EXCEEDED' for item in requirements['diagnostics']))
        self.assertEqual({item['operation'] for item in requirements['diagnostics']}, {'direction', 'submit'})

    def test_criteria_reselection_refuses_source_drift_missing_evidence_and_unrelated_changes(self):
        baseline, changed, _ = self.criteria_reselection_case()
        update = self.criteria_update(baseline)
        before = self.authority().event
        cases = []
        absent = copy.deepcopy(update); absent['evidence']['path'] = None; cases.append(absent)
        unanswered = copy.deepcopy(update); unanswered['criteria_reselection']['replacements'][0]['reason'] = ''; cases.append(unanswered)
        dropped = copy.deepcopy(update); dropped['criteria_reselection']['replacements'][0]['protected_criteria'] = ['replacement']; cases.append(dropped)
        unknown = copy.deepcopy(update); unknown['criteria_reselection']['replacements'][0]['protected_criteria'].append('invented'); cases.append(unknown)
        foreign = copy.deepcopy(update); foreign['criteria_reselection']['production_id'] = 'another-production'; cases.append(foreign)
        omitted = copy.deepcopy(update); omitted['criteria_reselection']['replacements'].append(
            {'grant': 'unchanged-grant', 'protected_criteria': ['output'], 'reason': 'Unrelated grant change.'}); cases.append(omitted)
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ProductionError):
                self.import_update(value)
            self.assertEqual(self.authority().event, before)
        changed['criteria'][1]['text'] += ' Changed after drafting.'
        fixtures.write(self.root / 'criteria-after.json', changed)
        with self.assertRaises(ProductionError) as caught:
            self.import_update(update)
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
        self.assertEqual(self.authority().event, before)

    def test_criteria_reselection_rejects_stale_and_repeated_updates_and_noop_drafts(self):
        baseline, _, _ = self.criteria_reselection_case()
        update = self.criteria_update(baseline)
        self.import_update(update)
        current = self.authority().event
        with self.assertRaises(ProductionError) as caught:
            self.import_update(update)
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORITY_UPDATE_CONFLICT')
        with self.assertRaises(ProductionError) as caught:
            self.import_update(update, expected=current['sha256'])
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORITY_UPDATE_CONFLICT')
        with self.assertRaises(ProductionError) as caught:
            execution.draft_authority_update(self.root, baseline, 'changed-commission.txt',
                phase='criteria', criteria_file='criteria-after.json')
        self.assertEqual(caught.exception.diagnostic.code, 'INPUT_ARGUMENT_INVALID')
        self.assertEqual(self.authority().event, current)

    def test_criteria_reselection_reads_the_current_choices_override_owner(self):
        baseline, changed, _ = self.criteria_reselection_case()
        before = workflow.read_run(self.root, baseline).prepared['task']
        choices = {'authoring': {'task': copy.deepcopy(before)},
                   'task_changes': {'criteria': copy.deepcopy(changed['criteria'])}}
        fixtures.write(self.root / 'criteria-choices.json', choices)
        report = execution.draft_authority_update(self.root, baseline, 'changed-commission.txt',
            phase='criteria', criteria_file='criteria-choices.json')
        selection = report['choices']['criteria_reselection']
        self.assertEqual(selection['source']['locator'], '/task_changes/criteria')
        self.assertEqual(selection['criteria'], changed['criteria'])
        self.assertEqual(c.load(self.root / 'criteria-choices.json'), choices)
        for item in selection['replacements']:
            item.update(protected_criteria=['output', 'replacement'], reason='Explicit synthetic replacement judgment.')
        self.import_update(report['choices'])
        self.assertEqual(self.authority().document['grants'][0]['criteria_basis']['criteria'], changed['criteria'])

    def test_execution_draft_replace_retains_prior_bytes_and_resets_current_judgments(self):
        path, previous = self.stopped_decisions()
        previous['shared_stop_assessments'][0].update(clear=True, evidence='Actual synthetic earlier evidence.')
        fixtures.write(self.root / path, previous)
        raw = (self.root / path).read_bytes()
        self.change_stop_text()
        with self.assertRaises(ProductionError) as caught:
            production_decisions.expand(self.root, self.run, previous, self.loaded, self.authority(), file=path)
        repair = caught.exception.diagnostic.details['repair_action']
        self.assertIn('--replace', repair['argv'])
        self.assertIn(path, repair['argv'])
        fresh = execution.draft_execution(self.root, self.run)['choices']
        with self.assertRaises(ProductionError) as caught:
            production_decisions.write_draft(self.root, self.run, path, fresh)
        self.assertEqual(caught.exception.diagnostic.code, 'OUTPUT_ALREADY_EXISTS')
        self.assertEqual((self.root / path).read_bytes(), raw)
        saved = production_decisions.write_draft(self.root, self.run, path, fresh, replace=True)
        self.assertTrue(saved['replaced'])
        self.assertEqual((self.root / saved['previous_draft']['path']).read_bytes(), raw)
        current = c.load(self.root / path)
        self.assertNotEqual(current['stop_conditions_sha256'], previous['stop_conditions_sha256'])
        self.assertTrue(all(not item['clear'] and not item['evidence'] for item in current['shared_stop_assessments']))
        self.assertTrue(all(not item['reason'] for item in current['decisions']))
        self.assertEqual(store.event_rows(self.root, self.run), [])

    def test_execution_draft_replace_refuses_foreign_invalid_and_immutable_documents(self):
        fresh = execution.draft_execution(self.root, self.run)['choices']
        foreign = copy.deepcopy(fresh); foreign['run'] = 'another-run'
        other_request = copy.deepcopy(fresh); other_request['request_sha256'] = '0' * 64
        for raw in (c.encoded(foreign), c.encoded(other_request), b'{invalid', b'{}'):
            with self.subTest(raw=raw):
                (self.root / 'occupied.json').write_bytes(raw)
                with self.assertRaises(ProductionError):
                    production_decisions.write_draft(self.root, self.run, 'occupied.json', fresh, replace=True)
                self.assertEqual((self.root / 'occupied.json').read_bytes(), raw)
        prepared_path = f'production/runs/{self.run}/prepared.json'
        before = (self.root / prepared_path).read_bytes()
        with self.assertRaises(ProductionError):
            production_decisions.write_draft(self.root, self.run, prepared_path, fresh, replace=True)
        self.assertEqual((self.root / prepared_path).read_bytes(), before)
        for folder in (self.root / 'production', workflow.run_dir(self.root, self.run)):
            key = c.object_store(folder, c.encoded(fresh))
            relative = (folder / 'objects' / key).relative_to(self.root).as_posix()
            with self.assertRaises(ProductionError):
                production_decisions.write_draft(self.root, self.run, relative, fresh, replace=True)
            self.assertEqual(c.object_read(folder, key), c.encoded(fresh))

    def test_public_execution_replace_command_follows_the_stale_draft_repair(self):
        path, _ = self.stopped_decisions()
        previous = (self.root / path).read_bytes()
        self.change_stop_text()
        command = production_decisions.refresh_action(self.root, self.run, path)['argv']
        completed = subprocess.run([*command, '--view', 'summary'], capture_output=True,
                                   text=True, encoding='utf-8')
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        result = json.loads(completed.stdout)
        self.assertTrue(result['replaced'])
        self.assertEqual(result['decisions_file'], path)
        self.assertEqual((self.root / result['previous_draft']['path']).read_bytes(), previous)
        self.assertEqual(c.load(self.root / path)['stop_conditions_sha256'],
                         c.content_id(self.authority().document['stop_conditions']))
        self.assertEqual(result['next_action']['command'], 'execute')
        self.assertEqual(store.event_rows(self.root, self.run), [])

    def test_public_criteria_reselection_command_exposes_current_changes_and_import_action(self):
        baseline, _, _ = self.criteria_reselection_case()
        prior = self.authority().event
        command = [sys.executable, str(Path(__file__).with_name('production_workflow.py')),
            'draft-authority-update', '--root', str(self.root), '--run', baseline, '--phase', 'criteria',
            '--criteria-file', 'criteria-after.json', '--approval-evidence', 'changed-commission.txt',
            '--out', 'criteria-cli-update.json', '--view', 'summary']
        completed = subprocess.run(command, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result['phase'], 'criteria')
        self.assertEqual({item['id'] for item in result['criteria_changes']}, {'retired', 'replacement'})
        self.assertEqual([item['id'] for item in result['affected_grants']], ['fixture-grant'])
        self.assertEqual(result['next_action']['command'], 'authority-import')
        self.assertIn(prior['sha256'], result['next_action']['argv'])
        self.assertEqual(self.authority().event, prior)
        value = c.load(self.root / result['draft_file'])
        self.assertIsNone(value['criteria_reselection']['replacements'][0]['protected_criteria'])

    def test_absent_empty_invalid_and_wrong_principal_instructions_cannot_produce_approval(self):
        for raw in (b'', b' \t\r\n', b'\xff'):
            with self.subTest(raw=raw):
                (self.root / 'invalid.txt').write_bytes(raw)
                with self.assertRaises(ProductionError):
                    execution.draft_principal_approval(self.root, self.run, 'invalid.txt',
                                                        self.authority().document['issuer'])
        with self.assertRaises(ProductionError):
            execution.draft_principal_approval(self.root, self.run, 'missing.txt', self.authority().document['issuer'])
        (self.root / 'instruction.txt').write_text('Explicit synthetic instruction.', encoding='utf-8')
        with self.assertRaises(ProductionError) as caught:
            execution.draft_principal_approval(self.root, self.run, 'instruction.txt', 'another-principal')
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
        self.assertEqual(caught.exception.diagnostic.details['expected'], self.authority().document['issuer'])

    def test_public_summary_supplies_usable_principal_evidence_for_the_next_update(self):
        (self.root / 'instruction.txt').write_text('Explicit synthetic trial instruction. Not user consent.', encoding='utf-8')
        prior = self.authority().event
        argv = [sys.executable, str(Path(__file__).with_name('production_workflow.py')),
            'draft-principal-approval', '--root', str(self.root), '--run', self.run,
            '--instruction-file', 'instruction.txt', '--actor', self.authority().document['issuer'],
            '--out', 'work/approval.json', '--view', 'summary']
        completed = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        report = json.loads(completed.stdout)
        selection = report['approval_selection']
        self.assertEqual(selection['locator'], 'whole')
        approval = c.load(self.root / selection['path'])
        self.assertIsNone(approval['approval']['approved'])
        self.assertEqual(self.authority().event, prior)
        approval['approval'] = {'approved': True, 'scope': 'Explicit synthetic approval of this prepared trial request.'}
        fixtures.write(self.root / selection['path'], approval)
        updated = self.import_update(self.update(evidence=selection['path']))
        self.assertNotEqual(updated['sha256'], prior['sha256'])

    def test_unanswered_authority_draft_retains_issuer_operations_and_no_effect(self):
        prior = self.authority().event
        report = execution.draft_authority_update(self.root, self.run)
        value = report['choices']
        self.assertEqual(value['issuer'], prior['data']['authority']['issuer'])
        self.assertEqual(value['expected_event'], prior['sha256'])
        intents = self.loaded.artifacts['execution-plan.json']['operations']
        self.assertEqual([(item['operation'], item['targets']) for item in value['grants']],
                         [(item['operation'], item['targets']) for item in intents])
        self.assertTrue(all(item['actor'] is None and item['mode'] is None and item['reason'] == ''
                            for item in value['grants']))
        self.assertEqual(self.authority().event, prior)
        with self.assertRaises(ProductionError) as caught:
            self.import_update(value)
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_REQUIRED')
        self.assertEqual(self.authority().event, prior)

    def test_declined_and_unanswered_structured_approvals_cannot_import_even_complete_grants(self):
        prior = self.authority().event
        for approved in (None, False):
            with self.subTest(approved=approved):
                self.approval(approved=approved)
                update = self.update()
                with self.assertRaises(ProductionError) as caught:
                    self.import_update(update)
                self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_REQUIRED')
                declaration = copy.deepcopy(prior['data']['authority'])
                declaration['evidence'] = {'path': 'principal-approval.json', 'locator': 'whole'}
                with self.assertRaises(ProductionError):
                    self.import_full(declaration)
                self.assertEqual(self.authority().event, prior)

    def test_import_adds_exact_grants_preserves_existing_authority_and_reports_only_changes(self):
        self.approval()
        prior = self.authority().event
        update = self.update()
        update['additional_stop_conditions'] = [{'id': 'new-condition', 'text': 'Explicit synthetic new restriction.'}]
        # The retained literal instruction and earlier authority evidence do not
        # depend on an original source file remaining available.
        (self.root / 'actual-instruction.txt').unlink()
        (self.root / prior['data']['authority']['evidence']['path']).unlink()
        report = self.import_update(update, report_changes=True)
        held = self.authority()
        self.assertEqual(held.document['issuer'], prior['data']['authority']['issuer'])
        self.assertEqual(held.document['grants'][:len(prior['data']['authority']['grants'])],
                         prior['data']['authority']['grants'])
        self.assertEqual([item['operations'] for item in held.document['grants'][-2:]], [['direction'], ['submit']])
        self.assertEqual(held.document['stop_conditions'], update['additional_stop_conditions'])
        self.assertEqual(report['changed_grants'], {'added': [item['id'] for item in update['grants']],
                                                   'updated': [], 'removed': [], 'revoked': []})
        self.assertNotIn('changed_grants', held.event)
        self.assertEqual(store.event_rows(self.root, self.run), [])
        snapshot = store.authority_snapshot(self.root, self.task_id, held, run=self.run)
        self.assertEqual(snapshot['update_action']['command'], 'draft-authority-update')
        self.assertIn(self.run, snapshot['update_action']['argv'])

    def test_current_issuer_and_both_predecessors_remain_required(self):
        self.approval()
        update = self.update()
        wrong = copy.deepcopy(update)
        wrong['issuer'] = 'replacement-principal'
        with self.assertRaises(ProductionError) as caught:
            self.import_update(wrong)
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
        self.assertEqual(caught.exception.diagnostic.pointer, '/issuer')
        changed = copy.deepcopy(self.authority().document)
        changed['grants'][0]['protected_criteria'] = ['identity']
        latest = self.import_full(changed)
        for expected in (update['expected_event'], latest['sha256']):
            with self.subTest(expected=expected), self.assertRaises(ProductionError) as caught:
                self.import_update(update, expected=expected)
            self.assertEqual(caught.exception.diagnostic.code, 'AUTHORITY_UPDATE_CONFLICT')
        self.assertEqual(self.authority().event['sha256'], latest['sha256'])

    def test_unchanged_delegated_grant_keeps_captured_scope_when_its_original_source_moves(self):
        from production_request import delegation_template
        value = copy.deepcopy(self.authority().document)
        scope = delegation_template(self.loaded.prepared, self.loaded.artifacts['execution-plan.json']['operations'],
                                     value)['scope']
        (self.root / 'delegation-plan.txt').write_text('Explicit synthetic scope instruction.', encoding='utf-8')
        scope['plan'] = {'path': 'delegation-plan.txt', 'locator': 'whole'}
        value['grants'][0]['request_scope'] = scope
        self.import_full(value)
        previous = copy.deepcopy(self.authority().document['grants'][0])
        self.approval()
        update = self.update()
        (self.root / 'delegation-plan.txt').unlink()
        self.import_update(update)
        held = self.authority()
        self.assertEqual(held.document['grants'][0], previous)
        evidence = next(item for item in held.evidence if item['path'] == 'delegation-plan.txt')
        self.assertEqual(c.digest(evidence['raw']), previous['request_scope']['plan']['sha256'])

    def test_additions_refuse_changed_run_targets_and_existing_grant_identifiers(self):
        self.approval()
        original = self.update()
        prior = self.authority().event
        for change in ('input', 'request', 'targets', 'grant-id'):
            with self.subTest(change=change):
                value = copy.deepcopy(original)
                if change in {'input', 'request'}:
                    value[change + '_sha256'] = '0' * 64
                elif change == 'targets':
                    value['grants'][0]['targets'] = ['purpose']
                else:
                    value['grants'][0]['id'] = prior['data']['authority']['grants'][0]['id']
                with self.assertRaises(ProductionError) as caught:
                    self.import_update(value)
                self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
                self.assertEqual(self.authority().event, prior)

    def test_changed_selected_instruction_is_not_silently_repinned(self):
        value = self.approval()
        update = self.update()
        value['approval']['scope'] += ' Additional synthetic scope.'
        fixtures.write(self.root / 'principal-approval.json', value)
        with self.assertRaises(ProductionError) as caught:
            self.import_update(update)
        self.assertEqual(caught.exception.diagnostic.pointer, '$.evidence.sha256')

    def test_principal_approval_is_rechecked_against_the_exact_run_before_a_send(self):
        approved = self.approval()
        path = decisions(self.root, self.run)
        value = c.load(self.root / path)
        value['decisions'][-1]['request_decision']['principal_approval'] = {
            'path': 'principal-approval.json', 'locator': 'whole'}
        fixtures.write(self.root / path, value)
        for change in ('run', 'request', 'references', 'actor', 'instruction', 'unapproved'):
            with self.subTest(change=change):
                altered = copy.deepcopy(approved)
                if change == 'run':
                    altered['binding']['run'] = 'another-run'
                elif change == 'request':
                    altered['binding']['request_sha256'] = '0' * 64
                elif change == 'references':
                    altered['binding']['references']['bindings'] = [{'reference_number': 1}]
                elif change == 'actor':
                    altered['actor'] = ACTOR
                elif change == 'instruction':
                    altered['instruction']['text'] += ' Changed words.'
                else:
                    altered['approval']['approved'] = None
                fixtures.write(self.root / 'principal-approval.json', altered)
                with patch.object(transport_synthetic, 'send') as send, self.assertRaises(ProductionError):
                    execution.execute(self.root, self.run, decisions_file=path)
                send.assert_not_called()
                self.assertEqual(store.event_rows(self.root, self.run), [])

    def test_compact_authorization_retains_captured_instruction_after_live_source_disappears(self):
        path = decisions(self.root, self.run)
        held = self.authority()
        selected = held.document['evidence']
        captured = next(item for item in held.evidence
                        if item['path'] == selected['path'] and item['locator'] == selected['locator'])
        (self.root / selected['path']).unlink()
        with patch.object(transport_synthetic, 'send') as send:
            production_decisions.authorize(self.root, self.run, path, self.loaded.prepared,
                                            self.loaded.artifacts['execution-plan.json'])
        send.assert_not_called()
        events = store.event_rows(self.root, self.run)
        self.assertTrue(events)
        self.assertTrue(all(row['event'] == 'authorization' for row in events))
        submitted = next(row for row in events if row['data']['request']['operation'] == 'submit')
        approval = submitted['data']['request']['request_decision']['principal_approval']
        self.assertEqual(approval, {'request_sha256': self.loaded.artifacts['execution-plan.json']['request_sha256'],
                                   'principal': held.document['issuer'],
                                   'evidence': {**selected, 'sha256': captured['sha256']}})
        evidence = next(item for item in submitted['data']['files'] if item['purpose'] == 'principal-approval')
        self.assertEqual(store.verify_evidence(self.root, evidence), captured['raw'])
        self.assertFalse((self.root / selected['path']).exists())

    def test_shared_judgments_expand_into_complete_independent_authorization_events(self):
        path, value = self.stopped_decisions()
        self.assertEqual([item['id'] for item in value['shared_stop_assessments']],
                         ['single-trial', 'preserve-history'])
        self.assertTrue(all(not item['clear'] and item['evidence'] == '' for item in value['shared_stop_assessments']))
        for item in value['shared_stop_assessments']:
            item.update(clear=True, evidence='Explicit shared synthetic assessment: ' + item['id'])
        override = {'id': 'single-trial', 'clear': True, 'evidence': 'Distinct synthetic submission evidence.'}
        value['decisions'][-1]['additional_stop_assessments'] = [override]
        fixtures.write(self.root / path, value)
        execution.execute(self.root, self.run, decisions_file=path)
        events = [item for item in store.event_rows(self.root, self.run) if item['event'] == 'authorization']
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]['data']['request']['stop_assessments'], value['shared_stop_assessments'])
        expected = [override, value['shared_stop_assessments'][1]]
        self.assertEqual(events[1]['data']['request']['stop_assessments'], expected)
        self.assertTrue(all('shared_stop_assessments' not in item['data']['request'] for item in events))
        with patch.object(transport_synthetic, 'send', side_effect=AssertionError('Recovery cannot resend')):
            execution.resume(self.root, self.run)

    def test_individual_false_judgment_overrides_clear_shared_judgment_without_partial_events(self):
        path, value = self.stopped_decisions()
        for item in value['shared_stop_assessments']:
            item.update(clear=True, evidence='Explicit shared synthetic assessment.')
        value['decisions'][-1]['additional_stop_assessments'] = [
            {'id': 'single-trial', 'clear': False, 'evidence': 'The synthetic submission condition is active.'}]
        fixtures.write(self.root / path, value)
        with patch.object(transport_synthetic, 'send') as send, self.assertRaises(ValueError):
            execution.execute(self.root, self.run, decisions_file=path)
        send.assert_not_called()
        self.assertEqual(store.event_rows(self.root, self.run), [])

    def test_operation_specific_additions_cover_an_unshared_condition_and_duplicates_are_refused(self):
        path, value = self.stopped_decisions()
        second = value['shared_stop_assessments'].pop()
        value['shared_stop_assessments'][0].update(clear=True, evidence='Explicit shared synthetic trial evidence.')
        for choice in value['decisions']:
            choice['additional_stop_assessments'] = [{**second, 'clear': True,
                'evidence': 'Explicit synthetic preservation evidence for ' + choice['operation']}]
        requests = production_decisions.expand(self.root, self.run, value, self.loaded, self.authority())
        self.assertEqual([len(request['stop_assessments']) for request in requests], [2, 2])
        for duplicate_shared in (True, False):
            changed = copy.deepcopy(value)
            destination = (changed['shared_stop_assessments'] if duplicate_shared
                           else changed['decisions'][0]['additional_stop_assessments'])
            destination.append(copy.deepcopy(destination[0]))
            fixtures.write(self.root / path, changed)
            with patch.object(transport_synthetic, 'send') as send, self.assertRaises(ProductionError):
                execution.execute(self.root, self.run, decisions_file=path)
            send.assert_not_called()
            self.assertEqual(store.event_rows(self.root, self.run), [])

    def test_same_condition_id_with_changed_text_requires_reassessment(self):
        path, choices = self.stopped_decisions()
        for item in choices['shared_stop_assessments']:
            item.update(clear=True, evidence='Explicit assessment of the original synthetic condition.')
        fixtures.write(self.root / path, choices)
        changed = copy.deepcopy(self.authority().document)
        changed['stop_conditions'][0]['text'] = 'Changed synthetic requirement with the same id.'
        self.import_full(changed)
        with patch.object(transport_synthetic, 'send') as send, self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, self.run, decisions_file=path)
        send.assert_not_called()
        self.assertEqual(caught.exception.diagnostic.pointer, '$.stop_conditions_sha256')
        self.assertEqual(store.event_rows(self.root, self.run), [])

    def test_recorded_authorizations_refuse_changed_conditions_before_upload_and_accept_new_assessments(self):
        run, path = self.stopped_upscale()
        loaded = workflow.read_run(self.root, run)
        execution.authorize_decisions(self.root, run, path, loaded.prepared,
                                       loaded.artifacts['execution-plan.json'])
        recorded = store.event_rows(self.root, run)
        self.assertEqual([item['event'] for item in recorded], ['authorization', 'authorization'])
        self.change_stop_text()
        with patch.object(transport_synthetic, 'upload_media') as upload, \
                patch.object(transport_synthetic, 'send') as send, self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, run)
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
        self.assertEqual(caught.exception.diagnostic.pointer, '$.stop_assessments')
        upload.assert_not_called()
        send.assert_not_called()
        self.assertEqual(store.event_rows(self.root, run), recorded)
        refreshed = c.load(self.root / decisions(self.root, run))
        for item in refreshed['shared_stop_assessments']:
            item.update(clear=True, evidence='Explicit new synthetic assessment of the current condition text.')
        fixtures.write(self.root / path, refreshed)
        result = execution.execute(self.root, run, decisions_file=path)
        self.assertTrue(result['execution_completed'])
        self.assertEqual(store.event_rows(self.root, run)[:len(recorded)], recorded)

    def test_changed_conditions_after_claim_refuse_the_first_upload(self):
        import execution_lifecycle
        run, path = self.stopped_upscale()
        begin = execution_lifecycle.begin_step

        def change_before_upload(*args, **kwargs):
            self.assertEqual(kwargs['operation'], 'upload')
            self.change_stop_text()
            return begin(*args, **kwargs)

        with patch.object(execution_lifecycle, 'begin_step', side_effect=change_before_upload), \
                patch.object(transport_synthetic, 'upload_media') as upload, \
                patch.object(transport_synthetic, 'send') as send, self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, run, decisions_file=path)
        self.assertEqual(caught.exception.diagnostic.pointer, '$.stop_assessments')
        upload.assert_not_called()
        send.assert_not_called()
        rows = store.event_rows(self.root, run)
        self.assertEqual(len([row for row in rows if row['event'] == 'dispatch-claim']), 1)
        self.assertFalse(any(row['event'] == 'external-step' for row in rows))

    def test_changed_condition_during_upload_refuses_send_and_keeps_original_receipts(self):
        run, path = self.stopped_upscale()
        upload = transport_synthetic.upload_media
        original_receipts = []

        def change_after_upload(*args, **kwargs):
            result = upload(*args, **kwargs)
            original_receipts.extend(row for row in store.event_rows(self.root, run) if row['event'] == 'authorization')
            self.change_stop_text()
            return result

        with patch.object(transport_synthetic, 'upload_media', side_effect=change_after_upload) as uploaded, \
                patch.object(transport_synthetic, 'send') as send, self.assertRaises(ProductionError) as caught:
            execution.execute(self.root, run, decisions_file=path)
        self.assertEqual(caught.exception.diagnostic.code, 'AUTHORIZATION_MISMATCH')
        self.assertEqual(caught.exception.diagnostic.pointer, '$.stop_assessments')
        self.assertEqual(uploaded.call_count, 1)
        send.assert_not_called()
        rows = store.event_rows(self.root, run)
        self.assertEqual([row for row in rows if row['event'] == 'authorization'], original_receipts)
        self.assertEqual([row['data']['operation'] for row in rows if row['event'] == 'external-step'], ['upload'])

    def test_unchanged_condition_definitions_in_new_authority_event_allow_send_once(self):
        run, path = self.stopped_upscale()
        upload = transport_synthetic.upload_media
        send = transport_synthetic.send

        def update_other_authority_after_upload(*args, **kwargs):
            result = upload(*args, **kwargs)
            value = copy.deepcopy(self.authority().document)
            value['stop_conditions'].reverse()
            value['grants'].append({**copy.deepcopy(value['grants'][0]), 'id': 'another-synthetic-grant',
                                    'actor': 'another-synthetic-actor'})
            self.import_full(value)
            return result

        with patch.object(transport_synthetic, 'upload_media', side_effect=update_other_authority_after_upload) as uploaded, \
                patch.object(transport_synthetic, 'send', wraps=send) as sent:
            result = execution.execute(self.root, run, decisions_file=path)
        self.assertTrue(result['execution_completed'])
        self.assertEqual((uploaded.call_count, sent.call_count), (1, 1))
        with patch.object(transport_synthetic, 'send', side_effect=AssertionError('Recovery cannot resend')):
            execution.resume(self.root, run)


class InitialAuthorityNavigationTests(unittest.TestCase):
    """Actual public navigation with synthetic instructions and no model send."""

    @staticmethod
    def build(base):
        case = fixtures.create(base / 'studio', base / 'runtime', with_authority=False)
        return case, {'run': workflow.prepare(case['root'], 'task.json')['run']}

    @classmethod
    def setUpClass(cls):
        cls._case_template = fixtures.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.case, metadata = fixtures.CaseTemplate.for_test(self, Path(temporary.name), self.build,
                                                           self._case_template)
        self.root, self.run = self.case['root'], metadata['run']
        self.loaded = workflow.read_run(self.root, self.run)
        self.task_id = self.loaded.prepared['task']['task_id']
        self.prepared_bytes = (self.loaded.directory / 'prepared.json').read_bytes()
        self.request_bytes = (self.loaded.directory / 'execution-plan.json').read_bytes()

    def cli(self, *arguments, code=0):
        argv = [sys.executable, str(Path(__file__).with_name('production_workflow.py')), *arguments]
        return self.action({'argv': argv}, code=code)

    def action(self, action, *, code=0):
        result = subprocess.run(action['argv'], cwd=self.root.parent, capture_output=True,
                                text=True, encoding='utf-8', timeout=60)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def open_authority_draft(self):
        from test_production_report_view import resolved_action
        workspace = self.cli('workspace', '--root', str(self.root), '--run', self.run,
                             '--phase', 'decision', '--fresh-context')
        action = workspace['next_action']
        self.assertEqual(action['command'], 'draft-initial-authority')
        self.assertEqual(action, resolved_action(workspace, workspace['authority']['update_action']))
        self.assertIn('--reading-context', action['argv'])
        report = self.action(action)
        self.assertEqual(report['next_action']['command'], 'authority-import')
        self.assertNotIn('--expected-event', report['next_action']['argv'])
        self.assertIn('--reading-context', report['next_action']['argv'])
        return report, action

    def complete(self, report, evidence):
        document = c.load(self.root / report['draft_file'])
        document.update(issuer='EXPLICIT SYNTHETIC PRINCIPAL',
            evidence={'path': evidence, 'locator': 'the literal synthetic instruction'},
            stop_conditions=[{'id': 'synthetic-scope', 'text': 'The synthetic scope still applies.'}])
        for grant in document['grants']:
            grant.update(actor=ACTOR, mode='direct')
            if 'submit' in grant['operations']:
                grant['submission_validation_modes'] = [report['required_validation_mode']]
        fixtures.write(self.root / report['draft_file'], document)
        return document

    def assert_prepared_and_execution_unchanged(self):
        self.assertEqual((self.loaded.directory / 'prepared.json').read_bytes(), self.prepared_bytes)
        self.assertEqual((self.loaded.directory / 'execution-plan.json').read_bytes(), self.request_bytes)
        self.assertEqual(store.event_rows(self.root, self.run), [])

    def test_public_initial_draft_preserves_partial_answers_then_imports_local_evidence(self):
        from test_production_report_view import resolved_action
        report, action = self.open_authority_draft()
        status = self.cli('status', '--root', str(self.root), '--run', self.run)
        self.assertEqual(resolved_action(status, status['runs'][0]['next_action'])['command'], 'draft-initial-authority')
        self.assertEqual(report['required_validation_mode'], self.loaded.artifacts['execution-plan.json']['validation']['mode'])
        self.assertIn('$.grants[1].submission_validation_modes', report['unanswered'])
        initial = c.load(self.root / report['draft_file'])
        self.assertIsNone(initial['issuer'])
        self.assertTrue(all(row['actor'] is None and row['mode'] is None for row in initial['grants']))
        initial['issuer'] = 'EXPLICIT SYNTHETIC PRINCIPAL'
        fixtures.write(self.root / report['draft_file'], initial)
        partial_bytes = (self.root / report['draft_file']).read_bytes()
        reopened = self.action(action)
        self.assertFalse(reopened['created'])
        self.assertEqual((self.root / report['draft_file']).read_bytes(), partial_bytes)
        self.assertNotIn('$.issuer', reopened['unanswered'])
        refused = self.action(reopened['next_action'], code=2)
        self.assertEqual(refused['next_action']['command'], 'authority-import')
        self.assertIsNone(store.read_authority(self.root, self.task_id, required=False))
        self.assert_prepared_and_execution_unchanged()
        raw = b'Explicit synthetic authority for this fixture. Not actual user consent.\r\n'
        (self.root / 'actual-instruction.txt').write_bytes(raw)
        document = self.complete(reopened, 'actual-instruction.txt')
        original = (self.root / report['draft_file']).read_bytes()
        imported = self.action(reopened['next_action'])
        self.assertEqual(imported['evidence_acquisition']['path'], 'actual-instruction.txt')
        self.assertFalse(imported['evidence_acquisition']['reference_derived'])
        self.assertEqual(store.read_authority(self.root, self.task_id).document, document)
        self.assertEqual((self.root / report['draft_file']).read_bytes(), original)
        self.assert_prepared_and_execution_unchanged()

    def test_external_evidence_is_retained_verbatim_without_rewriting_authored_permission(self):
        report, _ = self.open_authority_draft()
        source = self.root.parent / 'explicit outside instruction.txt'
        raw = '  Explicit synthetic instruction: mêmes limites.\r\nNot actual user consent.  \r\n'.encode('utf-8')
        source.write_bytes(raw)
        document = self.complete(report, str(source))
        original = (self.root / report['draft_file']).read_bytes()
        imported = self.action(report['next_action'])
        acquired = imported['evidence_acquisition']
        self.assertEqual(acquired['source'], str(source))
        self.assertEqual(acquired['sha256'], c.digest(raw))
        self.assertEqual(acquired['path'], 'production/objects/' + c.digest(raw))
        self.assertEqual((self.root / acquired['path']).read_bytes(), raw)
        self.assertEqual(source.read_bytes(), raw)
        self.assertEqual((self.root / report['draft_file']).read_bytes(), original)
        held = store.read_authority(self.root, self.task_id)
        expected = copy.deepcopy(document)
        expected['evidence']['path'] = acquired['path']
        self.assertEqual(held.document, expected)
        self.assertEqual(next(row['raw'] for row in held.evidence if row['purpose'] == 'authority-source'), original)
        self.assertEqual(next(row['raw'] for row in held.evidence if row['purpose'] == 'authority-declaration'), raw)
        source.unlink()
        self.assertEqual(store.read_authority(self.root, self.task_id).document, expected)
        self.assert_prepared_and_execution_unchanged()

    def test_missing_and_empty_selected_evidence_resume_the_same_import(self):
        report, _ = self.open_authority_draft()
        source = self.root.parent / 'not-yet-available.txt'
        self.complete(report, str(source))
        original = (self.root / report['draft_file']).read_bytes()
        failed = self.action(report['next_action'], code=2)
        problem = failed['diagnostics'][0]
        self.assertEqual((problem['file'], problem['pointer'], problem['source']),
                         (report['draft_file'], '$.evidence.path', str(source)))
        retry = failed['next_action']
        self.assertEqual(retry['argv'], report['next_action']['argv'])
        self.assertIsNone(store.read_authority(self.root, self.task_id, required=False))
        source.write_bytes(b' \r\n')
        empty = self.action(retry, code=3)
        self.assertEqual(empty['diagnostics'][0]['code'], 'AUTHORIZATION_REQUIRED')
        self.assertEqual(empty['next_action']['argv'], retry['argv'])
        self.assertIsNone(store.read_authority(self.root, self.task_id, required=False))
        raw = b'Explicit synthetic authority evidence now available. Not actual user consent.\n'
        source.write_bytes(raw)
        imported = self.action(empty['next_action'])
        self.assertEqual(imported['evidence_acquisition']['sha256'], c.digest(raw))
        self.assertEqual((self.root / report['draft_file']).read_bytes(), original)
        self.assertEqual(len(store.read_history(self.root, 'authority:' + self.task_id).rows), 1)
        self.assert_prepared_and_execution_unchanged()


class CapturedInstructionSelectionTests(unittest.TestCase):
    """Select synthetic retained readings without creating an authorization."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.payload = {'external_request_sha256': c.digest(b'Synthetic prepared request')}
        self.issuer = 'SYNTHETIC TEST PRINCIPAL'

    def authority(self, readings):
        evidence = tuple({'path': path, 'sha256': c.digest(raw), 'locator': locator,
                          'purpose': purpose, 'raw': raw}
                         for path, locator, raw, purpose in readings)
        return store.CurrentAuthority('synthetic-task',
            {'data': {'authority': {'issuer': self.issuer}}}, evidence)

    def select(self, authority, *, path='instruction.txt', locator='whole'):
        from production_request import assessment_source
        return assessment_source(self.root, self.payload, authority=authority, path=path, locator=locator)

    def test_exact_captured_instruction_survives_missing_and_changed_live_file(self):
        raw = 'Synthetic instruction: m\u00eames limites.\r\n'.encode('utf-8')
        held = self.authority([('instruction.txt', 'whole', raw, 'authority-declaration')])
        expected = {'request_sha256': self.payload['external_request_sha256'], 'principal': self.issuer,
                    'evidence': {'path': 'instruction.txt', 'sha256': c.digest(raw), 'locator': 'whole'}}
        self.assertEqual(self.select(held), expected)
        self.assertFalse((self.root / 'instruction.txt').exists())
        (self.root / 'instruction.txt').write_bytes(b'A changed live instruction.')
        self.assertEqual(self.select(held), expected)

    def test_locator_selects_one_saved_reading_and_duplicate_purposes_keep_its_identity(self):
        raw = b'Explicit synthetic first instruction.'
        held = self.authority([
            ('instruction.txt', 'first-instruction', raw, 'authority-declaration'),
            ('instruction.txt', 'first-instruction', raw, 'request-scope'),
            ('instruction.txt', 'later-instruction', b'Different synthetic instruction.', 'authority-declaration')])
        result = self.select(held, locator='first-instruction')
        self.assertEqual(result['evidence'], {'path': 'instruction.txt', 'sha256': c.digest(raw),
                                              'locator': 'first-instruction'})

    def test_different_saved_bytes_for_the_same_selector_are_ambiguous_even_with_a_live_file(self):
        first, second = b'First synthetic instruction.', b'Different synthetic instruction.'
        held = self.authority([('instruction.txt', 'whole', first, 'authority-declaration'),
                               ('instruction.txt', 'whole', second, 'request-scope')])
        (self.root / 'instruction.txt').write_bytes(second)
        with self.assertRaises(ProductionError) as caught:
            self.select(held)
        diagnostic = caught.exception.diagnostic
        self.assertEqual(diagnostic.code, 'AUTHORIZATION_MISMATCH')
        self.assertEqual(diagnostic.file, 'instruction.txt')
        self.assertEqual(diagnostic.details['locator'], 'whole')
        self.assertEqual(diagnostic.details['captured_sha256'], sorted([c.digest(first), c.digest(second)]))
        self.assertIn('exact digest', diagnostic.required_action)

    def test_new_uncaptured_instruction_uses_its_current_bytes(self):
        raw = b'Explicit synthetic new individual approval.'
        (self.root / 'new-instruction.txt').write_bytes(raw)
        held = self.authority([('instruction.txt', 'whole', b'Other synthetic instruction.', 'authority-declaration')])
        selected = self.select(held, path='new-instruction.txt', locator='selected approval')
        self.assertEqual(selected['evidence'], {'path': 'new-instruction.txt', 'sha256': c.digest(raw),
                                               'locator': 'selected approval'})


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
