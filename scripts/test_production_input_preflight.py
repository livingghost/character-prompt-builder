"""Current input discovery names an executable repair before deriving a draft."""
from __future__ import annotations

import copy
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import production_authoring
import production_fixtures as fixtures
import production_input_preflight as preflight
import production_inputs
from production_diagnostics import ProductionError
import work_ledger
from test_production_report_view import resolved_action


class InputPreflightTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root = base / 'studio'
        self.root.mkdir()
        self.enterContext(fixtures.scratch_home(base / 'home'))
        work = work_ledger.begin(self.root, 'Develop a quiet traveler.', ['Compose the character.'])
        self.task = production_authoring.seed(route='prompt-only', artifact='text', execution='authored',
                                              task_id=work['task_id'])

    def test_retained_decision_constructor_preserves_meaning_and_leaves_unknown_realization_unanswered(self):
        source = copy.deepcopy(self.task)
        source['direction']['decisions'] = [
            {'basis': ['brief'], 'expression': 'A calm traveler holding a cup.',
             'criteria': ['presence'], 'depends_on': [], 'deviations': []},
            {'id': 'decision-1', 'basis': [], 'expression': 'Keep the cup visible.',
             'realization': {'method': 'authored instruction', 'instructions': 'Hold the cup in both hands.',
                             'capability_source': None, 'limitations': []},
             'criteria': ['presence'], 'depends_on': [], 'deviations': []}]
        before = copy.deepcopy(source)
        restored = production_authoring.restored_direction(source)
        self.assertEqual(source, before)
        self.assertEqual(restored['direction']['decisions'][1], before['direction']['decisions'][1])
        first = restored['direction']['decisions'][0]
        self.assertEqual(first['id'], 'decision-1-2')
        self.assertEqual({key: first[key] for key in before['direction']['decisions'][0]},
                         before['direction']['decisions'][0])
        self.assertEqual(first['realization'], {'method': None, 'instructions': None,
                                               'capability_source': None, 'limitations': []})
        self.assertEqual(production_authoring.restored_direction(restored), restored)
        preflight.require_shape(restored, schema_path=preflight.TASK_SCHEMA,
            file='current-draft.json', root=self.root, operation='draft-inputs')
        authored = production_authoring.blank(restored)
        unresolved = production_authoring.unresolved(authored, restored)
        fields = {row['field'] for row in unresolved}
        for key in ('method', 'instructions'):
            self.assertIn('authoring.task.direction.decisions.0.realization.' + key, fields)

    def test_draft_publication_compares_sources_but_not_its_generated_projection(self):
        from input_evidence import InputEvidence
        source = self.root / 'request.txt'
        source.write_text('A traveler.', encoding='utf-8')
        reader = InputEvidence(self.root)
        reader.select('request.txt')
        with production_inputs._staged_files(self.root, 'work/new', {'parameters.json': b'{}'}, reader=reader) as staged:
            staged.select('work/new/parameters.json')
        # A target projection may refine a generated parameters file before
        # the complete draft is published.
        production_inputs._publish(self.root, 'work/new', {'parameters.json': b'{"steps":30}'}, reader=reader)
        self.assertEqual((self.root / 'work/new/parameters.json').read_bytes(), b'{"steps":30}')

        another = InputEvidence(self.root)
        another.select('request.txt')
        source.write_text('A different traveler.', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'input reference bytes differ'):
            production_inputs._publish(self.root, 'work/other', {'parameters.json': b'{}'}, reader=another)
        self.assertFalse((self.root / 'work/other').exists())

    def test_inspection_carries_the_supplied_context_only_to_returned_actions(self):
        context = 'a' * 32
        read = ['/python', '/skill/scripts/execution_routes.py', 'read', 'generation']
        report = {'next_actions': [{'argv': read, 'operation': 'read'}],
                  'fresh_context_action': {'argv': read, 'operation': 'read'}}
        with patch.object(production_inputs, 'inspect_inputs', return_value=report):
            invocation = fixtures.run_entrypoint([sys.executable,
                str(production_inputs.ROOT / 'scripts/production_workflow.py'), 'inspect-inputs',
                '--root', str(self.root), '--reading-context', context, '--view', 'full'], cwd=self.root)
        self.assertEqual(invocation.returncode, 0, invocation.stdout + invocation.stderr)
        result = json.loads(invocation.stdout)
        self.assertEqual(result['next_actions'][0]['argv'][-2:], ['--reading-context', context])
        self.assertIn('--fresh-context', result['fresh_context_action']['argv'])
        self.assertEqual(result['reading_context']['id'], context)
        self.assertEqual(report['next_actions'][0]['argv'], read)

    def test_missing_fields_name_current_owner_pointer_and_repair_before_writing(self):
        for field, pointer in [('delivery', '/delivery'), ('source_allowances', '/direction/source_allowances')]:
            with self.subTest(field=field):
                task = copy.deepcopy(self.task)
                (task['direction'] if field == 'source_allowances' else task).pop(field)
                path = self.root / 'selected-task.json'
                path.write_bytes(c.encoded(task))
                before = path.read_bytes()
                with self.assertRaises(ProductionError) as caught:
                    production_inputs.draft_inputs(self.root, 'selected-task.json', 'work/revision', operation='compose')
                report = caught.exception.diagnostic.as_dict()
                self.assertEqual(report['pointer'], pointer)
                self.assertEqual(report['file'], 'selected-task.json')
                self.assertEqual(report['current_operation'], 'draft-inputs')
                self.assertEqual(report['guidance']['schema'], preflight.TASK_SCHEMA)
                self.assertEqual(report['repair_owner']['file'], 'selected-task.json')
                self.assertIn('type', report['expected'])
                self.assertEqual(path.read_bytes(), before)
                self.assertFalse((self.root / 'work/revision').exists())
        # The offered command creates a current scaffold without modifying the
        # selected invalid input or inventing its unanswered creative choices.
        run = subprocess.run(report['repair_action']['argv'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        rebuilt = json.loads(run.stdout)
        choices = c.load(self.root / rebuilt['choices_file'])
        self.assertIn('source_allowances', choices['authoring']['task']['direction'])
        self.assertEqual((self.root / 'selected-task.json').read_bytes(), before)

    def test_saved_task_repair_targets_new_work_and_preserves_meaningful_scope(self):
        task = copy.deepcopy(self.task)
        task.pop('delivery')
        with self.assertRaises(ProductionError) as caught:
            preflight.require_shape(task, schema_path=preflight.TASK_SCHEMA, file='saved/task.json',
                root=self.root, operation='draft-inputs', source_run='retained-run')
        report = caught.exception.diagnostic.as_dict()
        self.assertEqual(report['selected_input']['run'], 'retained-run')
        self.assertEqual(report['repair_owner']['kind'], 'new-draft')
        self.assertIsNone(report['repair_owner']['file'])
        self.assertEqual(report['preservation']['historical_run'], 'retained unchanged')
        self.assertNotIn('--from-run', report['repair_action']['argv'])

    def test_initial_draft_validates_choices_before_opening_explicit_work(self):
        root = self.root / 'new-studio'
        root.mkdir()
        (root / 'request.txt').write_text('A patient traveler holding a cup.', encoding='utf-8')
        with self.assertRaises(ProductionError) as missing:
            production_inputs.draft_inputs(root, None, 'work/missing-route', operation='compose',
                artifact='image', execution='external', new_task='Draw the traveler.',
                request_file='request.txt')
        report = missing.exception.diagnostic.as_dict()
        self.assertEqual(report['cause'], 'missing-route-selection')
        self.assertEqual(report['repair_owner'], {'kind': 'invocation', 'option': '--route'})
        self.assertIn('generation', report['available_routes'])
        self.assertEqual(report['repair_action']['unanswered_selections'], ['route'])
        self.assertIn('--new-task', report['repair_action']['argv'])
        self.assertIn('request.txt', report['repair_action']['argv'])
        self.assertIsNone(work_ledger.read_current(root))
        self.assertFalse((root / 'work/missing-route').exists())
        with self.assertRaises(ValueError):
            production_inputs.draft_inputs(root, None, 'work/refused', operation='compose',
                route='not-a-route', artifact='image', execution='external',
                new_task='Draw the traveler.', request_file='request.txt')
        self.assertIsNone(work_ledger.read_current(root))
        self.assertFalse((root / 'work/refused').exists())
        result = production_inputs.draft_inputs(root, None, 'work/initial', operation='compose',
            route='generation', artifact='image', execution='external',
            new_task='Draw the traveler.', request_file='request.txt')
        task = work_ledger.read_current(root)
        choices = c.load(root / result['choices_file'])
        self.assertEqual(choices['authoring']['task']['task_id'], task['task_id'])
        self.assertEqual(task['goal'], 'Draw the traveler.')
        self.assertEqual(choices['authoring']['task']['artifact'], 'image')
        self.assertEqual(choices['authoring']['task']['execution'], 'external')
        self.assertFalse((root / 'production/records.sqlite3').exists())
        before = c.encoded(task)
        with self.assertRaises(ProductionError) as caught:
            production_inputs.draft_inputs(root, None, 'work/conflict', operation='compose',
                route='generation', artifact='image', execution='external',
                new_task='Draw a different traveler.', request_file='request.txt')
        self.assertEqual(caught.exception.diagnostic.code, 'WORK_TASK_ALREADY_OPEN')
        self.assertEqual(c.encoded(work_ledger.read_current(root)), before)
        self.assertFalse((root / 'work/conflict').exists())

    def test_work_ledger_file_repairs_the_selector_without_rewriting_its_owner(self):
        selected = work_ledger.task_path(self.root, self.task['task_id'])
        relative = selected.relative_to(self.root).as_posix()
        before = selected.read_bytes()
        (self.root / 'request.txt').write_text('A quiet traveler beside a window.', encoding='utf-8')
        with self.assertRaises(ProductionError) as caught:
            production_inputs.draft_inputs(self.root, relative, 'work/wrong-owner', operation='compose',
                route='generation', artifact='image', execution='external',
                request_file='request.txt', stage='definition')
        report = caught.exception.diagnostic.as_dict()
        self.assertEqual(report['cause'], 'wrong-input-owner')
        self.assertEqual(report['repair_owner'], {'kind': 'invocation', 'option': '--task'})
        action = report['repair_action']
        self.assertNotIn('--task', action['argv'])
        for option, value in [('route', 'generation'), ('artifact', 'image'), ('execution', 'external'),
                              ('task-id', self.task['task_id']), ('request-file', 'request.txt')]:
            self.assertEqual(action['argv'][action['argv'].index('--' + option) + 1], value)
        self.assertFalse(action['requires_author_input'])
        repaired = fixtures.run_entrypoint(action['argv'], cwd=self.root)
        self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
        choices = c.load(self.root / json.loads(repaired.stdout)['choices_file'])
        self.assertEqual(choices['authoring']['task']['artifact'], 'image')
        self.assertEqual(choices['authoring']['task']['execution'], 'external')
        self.assertEqual(selected.read_bytes(), before)
        self.assertFalse((self.root / 'work/wrong-owner').exists())

        for work_selection in ({'task_id': '11111111-1111-4111-8111-111111111111'},
                               {'new_task': 'Draw another traveler.'}):
            with self.subTest(work_selection=work_selection):
                with self.assertRaises(ProductionError) as explicit:
                    production_inputs.draft_inputs(self.root, relative, 'work/explicit-owner',
                        operation='compose', route='generation', artifact='image', execution='external',
                        request_file='request.txt', **work_selection)
                diagnostic = explicit.exception.diagnostic.as_dict()
                argv = diagnostic['repair_action']['argv']
                key, value = next(iter(work_selection.items()))
                option = '--' + key.replace('_', '-')
                self.assertEqual(argv[argv.index(option) + 1], value)
                if key == 'new_task':
                    self.assertNotIn('--task-id', argv)
                self.assertEqual(selected.read_bytes(), before)

    def test_rebuild_retains_declared_target_and_marks_only_unknown_selections(self):
        runtime = {'state-file': '/selected/state.json', 'cache-dir': '/selected/cache',
                   'managed-root': '/selected/packs', 'pack-root': ['/selected/source']}
        selected = {'artifact': 'image', 'execution': 'external', 'model': 'selected-model',
                    'service': 'selected-service', 'request-file': 'request.txt', 'feature': ['vocabulary']}
        with self.assertRaises(ProductionError) as caught:
            preflight.require_shape({}, schema_path=preflight.TASK_SCHEMA, file='incomplete.json',
                root=self.root, operation='draft-inputs', selections=selected, runtime_arguments=runtime)
        action = caught.exception.diagnostic.as_dict()['repair_action']
        self.assertTrue(action['requires_author_input'])
        self.assertEqual(action['unanswered_selections'], ['route'])
        for option, value in {**selected, **runtime}.items():
            expected = value[0] if isinstance(value, list) else value
            self.assertEqual(action['argv'][action['argv'].index('--' + option) + 1], expected)
        self.assertNotIn('prompt-only', action['argv'])
        self.assertNotIn('authored', action['argv'])
        self.assertIn('<route>', action['argv'])

    def test_public_cli_serializes_nested_schema_repairs_in_full_and_summary(self):
        cli = Path(__file__).with_name('production_workflow.py')
        for field, pointer in [('delivery', '/delivery'), ('source_allowances', '/direction/source_allowances')]:
            task = copy.deepcopy(self.task)
            (task['direction'] if field == 'source_allowances' else task).pop(field)
            path = self.root / 'selected-task.json'
            path.write_bytes(c.encoded(task))
            original = path.read_bytes()
            for command in ('inspect-inputs', 'draft-inputs'):
                for view in ('full', 'summary'):
                    with self.subTest(field=field, command=command, view=view):
                        argv = [sys.executable, str(cli), command, '--root', str(self.root),
                                '--task', 'selected-task.json', '--view', view]
                        if command == 'draft-inputs':
                            argv.extend(['--operation', 'compose', '--out-dir', 'work/new-input'])
                        completed = fixtures.run_entrypoint(argv, cwd=Path.cwd())
                        self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
                        report = json.loads(completed.stdout)
                        problem = report['diagnostics'][0]
                        self.assertEqual(problem['pointer'], pointer)
                        self.assertEqual(problem['file'], 'selected-task.json')
                        self.assertEqual(problem['repair_owner']['file'], 'selected-task.json')
                        self.assertIn('type', problem['expected'])
                        repair = resolved_action(report, problem['repair_action'])
                        self.assertIn('draft-inputs', repair['argv'])
                        if view == 'summary':
                            complete = c.load(self.root / report['full_report'])
                            self.assertEqual(complete['diagnostics'][0]['pointer'], pointer)
                        self.assertEqual(path.read_bytes(), original)
                        self.assertFalse((self.root / 'work/new-input').exists())

    def test_choices_delivery_and_direction_gaps_have_public_pointers(self):
        for field, pointer in [('delivery', '/authoring/delivery'),
                              ('source_allowances', '/authoring/task/direction/source_allowances')]:
            with self.subTest(field=field):
                choices = production_inputs.draft_choices(self.task)
                owner = choices['authoring'] if field == 'delivery' else choices['authoring']['task']['direction']
                owner.pop(field)
                with self.assertRaises(ProductionError) as caught:
                    production_inputs.read_choices(choices, file='work/draft/choices.json', root=self.root)
                report = caught.exception.diagnostic.as_dict()
                self.assertEqual(report['pointer'], pointer)
                self.assertIn('repair_action', report)

    def test_repair_opens_needed_work_before_the_scaffold_in_an_inactive_studio(self):
        root = self.root / 'inactive-studio'
        root.mkdir()
        task = copy.deepcopy(self.task)
        task.pop('delivery')
        selected = root / 'selected-task.json'
        selected.write_bytes(c.encoded(task))
        original = selected.read_bytes()
        cli = Path(__file__).with_name('production_workflow.py')
        diagnosed = subprocess.run([sys.executable, str(cli), 'inspect-inputs', '--root', str(root),
            '--task', 'selected-task.json', '--view', 'summary'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(diagnosed.returncode, 2, diagnosed.stdout + diagnosed.stderr)
        report = json.loads(diagnosed.stdout)
        problem = report['diagnostics'][0]
        action = resolved_action(report, problem['repair_action'])
        self.assertEqual(action['operation'], 'begin-work')
        self.assertIsNone(work_ledger.read_current(root))
        opened = subprocess.run(action['argv'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)
        scaffold = subprocess.run(resolved_action(report, action['next_action'])['argv'],
                                  capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(scaffold.returncode, 0, scaffold.stdout + scaffold.stderr)
        choices = c.load(root / json.loads(scaffold.stdout)['choices_file'])
        self.assertIn('source_allowances', choices['authoring']['task']['direction'])
        self.assertEqual(selected.read_bytes(), original)
        self.assertFalse((root / 'production/records.sqlite3').exists())

    def test_route_role_gap_is_early_and_uses_source_acquisition(self):
        result = production_inputs.draft_inputs(self.root, None, 'work/intent', operation='compose',
            route='prompt-only', artifact='text', execution='authored', features=['authorial-intent'])
        gaps = [row for row in result['unresolved'] if row.get('cause') == 'missing-applied-source-role']
        self.assertEqual([row['role'] for row in gaps], ['authorial-intent'])
        gap = gaps[0]
        self.assertEqual(gap['source_row_example']['disposition'], 'applied')
        self.assertIn('acquire-source', gap['repair_action']['argv'])
        self.assertIn('work/intent/choices.json', gap['repair_action']['argv'])
        self.assertEqual(result['authoring_guide']['source_requirements']['missing'], ['authorial-intent'])
        task = copy.deepcopy(self.task)
        task['features'] = ['authorial-intent']
        task['sources'] = [dict(gap['source_row_example'], disposition='considered-not-used')]
        self.assertEqual(preflight.source_roles(self.root, task)['missing'], ['authorial-intent'])
        task['sources'][0]['disposition'] = 'applied'
        self.assertEqual(preflight.source_roles(self.root, task)['missing'], [])

    def test_standalone_and_retained_sources_do_not_offer_unregistered_choices(self):
        task = copy.deepcopy(self.task)
        task['features'] = ['authorial-intent']
        standalone = preflight.missing_source_roles(self.root, task, task_path='selected-task.json')[0]
        self.assertEqual(standalone['repair_owner'],
            {'kind': 'production-task', 'file': 'selected-task.json', 'pointer': '/sources'})
        self.assertNotIn('--choices', standalone['repair_action']['argv'])
        self.assertIn('selected-task.json', standalone['required_action'])
        retained = preflight.missing_source_roles(self.root, task, source_run='retained-run')[0]
        self.assertEqual(retained['repair_owner']['kind'], 'new-draft')
        self.assertIn('--from-run', retained['repair_action']['argv'])
        self.assertIn('retained-run', retained['repair_action']['argv'])
        self.assertNotIn('--choices', retained['repair_action']['argv'])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
