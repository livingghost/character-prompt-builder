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
import production_operations as operations
import production_work_plan as plans
import work_ledger
import production_report_view
import production_fixtures
from test_editable_generation import EditableGenerationTests


class CandidatePreparationTests(unittest.TestCase):
    setUpClass = classmethod(EditableGenerationTests.setUpClass.__func__)
    setUp = EditableGenerationTests.setUp
    editable = EditableGenerationTests.editable

    def total(self, count=25):
        prompt = self.editable()
        self.choices['authoring']['generation']['count'] = count
        fixtures.write(self.root / self.choice_path, self.choices)
        return prompt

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
