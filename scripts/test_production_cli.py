"""Run the public generation commands and every example scenario from another CWD without a real service."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import production_fixtures


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples/generation/build_example.py'
CLI = [sys.executable, str(ROOT / 'scripts/production_workflow.py')]


class PublicCLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cpb-cli-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        home = production_fixtures.scratch_home_dir(self.base / 'home')
        self.env = {**os.environ, 'CPB_HOME': str(home)}

    def call(self, args, *, code=0, stdin=None):
        result = subprocess.run(args, cwd=self.base, env=self.env, capture_output=True, text=True, timeout=300,
                                encoding='utf-8', input=stdin)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_example_prepare_check_status_variant_repeat_from_another_cwd(self):
        workspace = self.base / 'synthetic case'
        example = self.call([sys.executable, str(EXAMPLE), '--out', str(workspace)])
        args = example['prepare_argv']
        check = args.copy()
        check[2] = 'check'
        self.assertTrue(self.call(check)['publishable'])
        studio = workspace / 'studio'
        self.assertFalse((studio / 'production/records.sqlite3').exists())
        prepared = self.call(args)
        # Every file the prepare operation recorded is at its published place, with its content.
        prepare_log = next(row for row in self.call(CLI + ['logs', '--root', str(studio), '--run', prepared['run']])['operations']
                           if row['metadata']['arguments']['command'] == 'prepare')
        artifacts = json.loads((Path(prepare_log['path']) / 'artifacts.json').read_text(encoding='utf-8'))
        import hashlib
        self.assertTrue(any(Path(item['path']).name == 'prepared.json' for item in artifacts))
        for item in artifacts:
            self.assertEqual(hashlib.sha256(Path(item['path']).read_bytes()).hexdigest(), item['sha256'], item['path'])
        status = self.call(CLI + ['status', '--root', str(studio)])
        self.assertEqual(status['runs'][0]['run'], prepared['run'])
        (studio / 'changes.json').write_text(json.dumps({'changes': {'parameter:steps': 22}, 'reason': 'Synthetic CLI fixture.'}), encoding='utf-8')
        varied = self.call(CLI + ['variant', '--root', str(studio), '--from', prepared['run'], '--changes-file', 'changes.json', '--prepare'])
        self.assertEqual(varied['request_preview']['steps'], 22)
        repeated = self.call(CLI + ['repeat', '--root', str(studio), '--from', prepared['run'], '--prepare'])
        self.assertEqual(repeated['input_sha256'], prepared['input_sha256'])
        self.assertNotEqual(repeated['run'], prepared['run'])
        logs = self.call(CLI + ['logs', '--root', str(studio)])
        self.assertGreaterEqual(len(logs['operations']), 5)
        # Replacement remains explicit, and refusal names the exact safe repair.
        draft = CLI + ['draft-execution', '--root', str(studio), '--run', prepared['run'], '--grant', 'fixture-grant', '--out', 'decisions.json']
        self.call(draft)
        original_draft = (studio / 'decisions.json').read_bytes()
        refused = self.call(draft, code=2)['diagnostics'][0]
        self.assertEqual((refused['code'], refused['file']), ('OUTPUT_ALREADY_EXISTS', 'decisions.json'))
        self.assertIn('--replace', refused['required_action'])
        self.assertIn('repair_action', refused)
        self.assertEqual((studio / 'decisions.json').read_bytes(), original_draft)
        broken = self.call(CLI + ['check', '--root', str(studio), '--task', 'missing-task.json'], code=2)
        self.assertEqual(broken['diagnostics'][0]['code'], 'INPUT_UNREADABLE')

    def test_every_command_and_option_has_help(self):
        sys.path.insert(0, str(ROOT / 'scripts'))
        import production_workflow
        parser = production_workflow.build_parser()
        commands = next(action for action in parser._actions if action.dest == 'command').choices
        self.assertEqual([(name, action.dest) for name, child in commands.items() for action in child._actions
                          if action.dest != 'help' and not action.help], [])
        self.assertEqual(len({commands[name].description for name in ('variant', 'repeat', 'retarget')}), 3)
        self.assertTrue(all(child.description for child in commands.values()))

    def test_single_request_plan_from_another_cwd_needs_no_json_envelope(self):
        studio = self.base / 'typed plan studio'
        initialized = subprocess.run([sys.executable, str(ROOT / 'scripts/studio.py'), 'init', '--out', str(studio),
                   '--studio-id', 'typed-plan', '--title', 'Synthetic typed plan'],
                   cwd=self.base, env=self.env, capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(initialized.returncode, 0, initialized.stdout + initialized.stderr)
        brief = 'Save a descriptive prompt for the explicit synthetic fixture.\n'
        (studio / 'request.txt').write_text(brief, encoding='utf-8')
        report = self.call(CLI + ['plan', '--root', str(studio), '--request-file', str(studio / 'request.txt'),
                                 '--route', 'prompt-only', '--scope', 'save'])
        plan = studio / report['plan']
        request = json.loads((plan.parent / 'request.json').read_text(encoding='utf-8'))
        self.assertEqual(request, {'source': {'request': 'request.txt', 'route': 'prompt-only'},
                                   'result': {'scope': 'save'}})
        self.assertFalse((studio / 'work/plan-request.json').exists())
        self.assertEqual((studio / 'request.txt').read_text(encoding='utf-8'), brief)
        self.assertEqual(report['items'][0]['phase'], 'source')

    def test_status_help_explains_every_readiness_and_disposition_value(self):
        sys.path.insert(0, str(ROOT / 'scripts'))
        import production_workflow
        schema = json.loads((ROOT / 'schemas/authoring/production-status.schema.json').read_text(encoding='utf-8'))
        parser = production_workflow.build_parser()
        shown = next(action for action in parser._actions if action.dest == 'command').choices['status'].format_help()
        for axis, explained in (('readiness', production_workflow.READINESS_HELP),
                                ('task_disposition', production_workflow.DISPOSITION_HELP)):
            self.assertEqual(sorted(explained), sorted(schema['$defs'][axis]['enum']))
            for name in explained:
                self.assertIn(f'  {name} ', shown)

    def scenario(self, name: str) -> list[tuple[list[str], int, dict]]:
        """Build one example scenario and run the commands it prints, in order."""
        out = self.base / name
        built = self.call([sys.executable, str(EXAMPLE), '--out', str(out), '--include-' + name])
        results = []
        for argv in built['scenario']['next']:
            completed = subprocess.run(argv, cwd=self.base, env=self.env, capture_output=True, text=True, timeout=300, encoding='utf-8')
            results.append((argv, completed.returncode, json.loads(completed.stdout) if completed.stdout.strip() else {}))
        return results

    def test_each_example_scenario(self):
        names = ['prompt-change', 'reference', 'reference-retarget', 'sheet', 'scope-shortage', 'outcome-unknown',
                 'partial-review', 'log-export']
        with ThreadPoolExecutor(max_workers=3) as pool:
            done = dict(zip(names, pool.map(self.scenario, names)))
        codes = {name: [code for _, code, _ in rows] for name, rows in done.items()}
        self.assertEqual(codes, {'prompt-change': [0], 'reference': [0], 'reference-retarget': [0, 0], 'sheet': [0], 'scope-shortage': [0, 3],
                                 'outcome-unknown': [4, 0], 'partial-review': [0, 0, 0],
                                 'log-export': [0, 0, 0]})
        output = {name: [value for _, _, value in rows] for name, rows in done.items()}
        self.assertTrue(output['prompt-change'][0]['request_preview']['prompt'].endswith('stays alone in the frame.'))
        self.assertEqual(len(output['reference'][0]['request_preview']['inputs']['references']), 1)
        retried = output['reference-retarget'][1]
        self.assertEqual(retried['request_preview']['model'], 'synthetic:alternate')
        self.assertEqual(retried['request_preview']['prompt'],
            'A blue robot carrying a small yellow toolbox. Image 1 supplies permanent character identity, '
            'species and stable anatomy, permanent marking layout, stable hair, mane, fur-tuft, '
            'body-fur distribution, and grooming topology.')
        self.assertEqual(len(retried['request_preview']['inputs']['references']), 1)
        sheet = output['sheet'][0]['runs'][0]
        self.assertEqual((sheet['registration'], output['sheet'][0]['execution_completed']), ('registered', True))
        self.assertEqual(output['scope-shortage'][1]['diagnostics'][0]['missing'], ['decision:expression'])
        self.assertEqual(output['outcome-unknown'][0]['runs'][0]['submission'], 'outcome_unknown')
        self.assertEqual(output['outcome-unknown'][1]['outcome'], 'not_executed')
        self.assertEqual([row['disposition'] for row in (output['partial-review'][0], output['partial-review'][2])], ['pending', 'not_selected'])
        self.assertEqual(output['partial-review'][2]['unassessed_criteria'], ['output'])
        studio = self.base / 'partial-review' / 'studio'
        task = json.loads((studio / 'review/task.json').read_text('utf-8'))
        basis = json.loads((studio / task['work_basis']).read_text('utf-8'))
        review = json.loads((studio / 'review/review.json').read_text('utf-8'))
        colour = next(item for item in task['criteria'] if item['id'] == 'colour')
        self.assertIn(colour['origin']['quote'], basis['request'])
        self.assertIn(colour['origin']['quote'], (studio / task['delivery']['path']).read_text('utf-8'))
        failed = next(item for item in review['checks'] if item['criterion'] == 'colour')
        self.assertEqual({review['observations'][i]['evidence'] for i in failed['observation_indices']},
                         {'candidate', 'task-source:request:' + basis['request_sha256']})
        self.assertEqual(output['log-export'][2]['excluded'][-1], 'stdout.log and stderr.log console output')


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
