"""Saved authored work and edited sources expose the same next action at each entry."""
from __future__ import annotations
import production_workflow as production_workflow_cli
import production_fixtures as authoring_fixtures

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import production_authoring_state as authoring
import production_fixtures as fixtures
import production_inputs as inputs
import production_operations as workflow
import session_entry_points
import studio_workspace as studio
import work_ledger
import production_case_fixtures as cases
from authored_case_fixtures import AuthoredContinuationFixture


class AuthoredContinuationTests(AuthoredContinuationFixture, unittest.TestCase):
    def test_saved_delivery_is_the_same_continuation_in_work_and_production_status(self):
        saved = workflow.save(self.root, self.choices_path)
        current = authoring.current_task(self.root)
        self.assertEqual(current['focus'], 'authored')
        self.assertEqual(current['authoring']['saved']['run'], saved['run'])
        self.assertEqual(current['authoring']['saved']['authored']['missing'], ['delivery'])
        self.assertEqual(current['next_actions'][0]['command'], 'deliver')
        status = workflow.status(self.root)
        workflow.schema_check(status, 'status')
        projected = status['current_task']
        self.assertEqual(projected['focus'], current['focus'])
        self.assertEqual(projected['next_actions'][0]['argv'], current['next_actions'][0]['argv'])

    @unittest.skipUnless(os.name == 'nt', 'Windows 8.3 path aliases require Windows')
    def test_short_path_alias_uses_the_same_canonical_continuation(self):
        buffer = ctypes.create_unicode_buffer(1024)
        available = ctypes.windll.kernel32.GetShortPathNameW(str(self.root.parent), buffer, len(buffer))
        if not available:
            self.skipTest('8.3 short names are unavailable on this volume')
        alias = Path(buffer.value) / self.root.name
        workflow.save(alias, self.choices_path)
        current = authoring.current_task(alias)
        projected = workflow.status(alias)['current_task']
        self.assertEqual(projected['next_actions'][0]['argv'], current['next_actions'][0]['argv'])
        self.assertEqual(projected['next_actions'][0]['argv'][4], str(self.root.resolve()))

    def test_editing_the_source_takes_priority_over_delivering_the_previous_revision(self):
        saved = workflow.save(self.root, self.choices_path)
        self.write(self.choices['authoring']['delivery']['file'],
                   'A brass key rests beside a folded map on a wooden table.\n')
        current = authoring.current_task(self.root)
        self.assertEqual(current['focus'], 'authoring')
        self.assertTrue(current['authoring']['saved']['working_changes'])
        self.assertEqual(current['next_actions'][0]['command'], 'save')
        self.assertEqual(current['authoring']['saved']['run'], saved['run'])
        self.assertEqual(workflow.read_run(self.root, saved['run']).consumer['instructions'],
                         'A brass key rests on a wooden table.\n')

    def test_session_command_exposes_saved_text_without_suggesting_external_recovery(self):
        saved = workflow.save(self.root, self.choices_path)
        startup = session_entry_points.authoring_lines(self.root)
        command = next(line.partition(': ')[2] for line in startup if line.startswith('Inspect saved inputs: '))
        inspected = subprocess.run(command, shell=True, cwd=self.root.parent, capture_output=True,
                                   text=True, encoding='utf-8', check=False)
        self.assertEqual(inspected.returncode, 0, inspected.stdout + inspected.stderr)
        report = json.loads(inspected.stdout)
        self.assertEqual(report['saved']['run'], saved['run'])
        text = '\n'.join(authoring.session_lines(self.root, work_ledger.read_current(self.root), report=report))
        self.assertEqual(text.count('Saved input choices:'), 1)
        self.assertEqual(text.count('Saved authored revision: ' + saved['run']), 1)
        self.assertIn('Requested results still pending: delivery', text)
        self.assertIn('Continue saved work:', text)
        self.assertNotIn('production_workflow.py resume', text)

    def test_completed_revision_still_exposes_its_open_work_task_closure(self):
        saved = workflow.save(self.root, self.choices_path)
        workflow.deliver(self.root, saved['run'], destination='exports/description.txt')
        workflow.complete(self.root, saved['run'])
        current = authoring.current_task(self.root)
        self.assertEqual(current['authoring']['saved']['task_disposition'], 'completed')
        action = current['next_actions'][0]
        self.assertEqual(action['command'], 'finish')
        self.assertIn('--studio', action['argv'])
        work_ledger.step_done(self.root, 1)
        work_ledger.finish(self.root, saved['run'])
        self.assertIsNone(authoring.current_task(self.root))

    def test_reopened_work_inspects_all_new_drafts_without_rechecking_the_previous_revision(self):
        self.choices['reading']['reading_key'] = ''
        self.write(self.choices_path, self.choices)
        work_ledger.reopen(self.root, 1, reason='Revise the commissioned descriptions.', actor='Synthetic author')
        selected = {
            authoring_fixtures.authoring_inputs(self.root, 'task.json', 'revised-' + name)['choices_file']
            for name in ('first', 'second', 'third')
        }
        before = (self.root / self.choices_path).read_bytes()
        observed = []
        original = authoring._input

        def inspect_input(root, record, **kwargs):
            observed.append(record['details']['directory'])
            return original(root, record, **kwargs)

        with patch.object(authoring, '_input', side_effect=inspect_input):
            report = authoring.inspect(self.root)
        self.assertEqual({row['choices'] for row in report['inputs']}, selected)
        self.assertEqual({row['choices'] for row in report['input_options']}, selected)
        self.assertTrue(report['selection_required'])
        self.assertNotIn(str(Path(self.choices_path).parent), observed)
        retained = next(row for row in report['comparison_inputs'] if row['choices'] == self.choices_path)
        self.assertIn('--choices', retained['action']['argv'])
        self.assertIn(self.choices_path, retained['action']['argv'])
        printed = subprocess.run([sys.executable, '-B', str(Path(production_workflow_cli.__file__)),
            'inspect-inputs', '--root', str(self.root)], cwd=self.root,
            capture_output=True, text=True, encoding='utf-8', check=False, timeout=45)
        self.assertEqual(printed.returncode, 0, printed.stdout + printed.stderr)
        summary = json.loads(printed.stdout)
        self.assertEqual({row['choices'] for row in summary['inputs']}, selected)
        self.assertNotIn(self.choices_path, c.encoded(summary['diagnostics']).decode('utf-8'))
        historical = authoring.inspect(self.root, choices=self.choices_path)
        self.assertEqual([row['choices'] for row in historical['inputs']], [self.choices_path])
        self.assertTrue(any(row['field'] == 'reading.reading_key' for row in historical['inputs'][0]['unresolved']))
        self.assertEqual((self.root / self.choices_path).read_bytes(), before)

    def test_current_plan_keeps_every_selected_item_including_a_retained_revision_source(self):
        import production_work_plan as plans
        stale = authoring_fixtures.authoring_inputs(self.root, 'task.json', 'old-comparison')['choices_file']
        self.write(stale, '{ invalid retained comparison input')
        work_ledger.reopen(self.root, 1, reason='Produce three requested descriptions.', actor='Synthetic author')
        selected = [self.choices_path] + [
            authoring_fixtures.authoring_inputs(self.root, 'task.json', 'selected-' + name)['choices_file']
            for name in ('second', 'third')
        ]
        plan = plans.create(self.root, request={'items': [
            {'name': 'description-' + str(number), 'source': {'choices': path},
             'result': {'scope': 'save'}} for number, path in enumerate(selected)
        ]})
        self.assertIn('plan', plan)
        report = authoring.inspect(self.root)
        self.assertEqual({row['choices'] for row in report['inputs']}, set(selected))
        self.assertEqual({row['choices'] for row in report['input_options']}, set(selected))
        self.assertEqual(report['diagnostics'], [])
        self.assertEqual([row['choices'] for row in report['comparison_inputs']], [stale])

    def test_explicit_choices_inspection_does_not_read_an_unselected_broken_sibling(self):
        sibling = authoring_fixtures.authoring_inputs(self.root, 'task.json', 'broken-sibling')['choices_file']
        self.write(sibling, '{ invalid unselected input')
        with patch.object(authoring, '_input', wraps=authoring._input) as observed:
            report = authoring.inspect(self.root, choices=self.choices_path)
        self.assertEqual([row['choices'] for row in report['inputs']], [self.choices_path])
        self.assertEqual(report['diagnostics'], [])
        self.assertEqual(observed.call_count, 1)
        self.assertEqual([row['choices'] for row in report['comparison_inputs']], [sibling])


class RegisteredRuntimeContinuationTests(unittest.TestCase):
    """A draft's registered runtime owns its current target and reading guidance."""

    @staticmethod
    def build(base):
        case = cases.create(base / 'studio', base / 'runtime', with_alternate=True)
        task_path = cases.alternate_task(case['root'])
        return case, {'task_path': task_path}

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, cls.build)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.case, metadata = cases.CaseTemplate.for_test(self, base, self.build, self._case_template)
        self.root = self.case['root']
        self.task_path = metadata['task_path']
        settings = self.case['settings']
        self.runtime_arguments = {'state-file': str(settings.state_file),
            'cache-dir': str(settings.cache_dir), 'managed-root': str(settings.managed_root),
            'pack-root': [str(self.case['pack'])]}
        self.model = cases.ALTERNATE_MODEL_ID

    @staticmethod
    def resolved_runtime(values):
        from production_input_adapters import runtime_settings
        return runtime_settings(values)

    def action_runtime(self, args):
        from pack_runtime_cli import resolve_pack_runtime
        return resolve_pack_runtime(production_workflow_cli.build_parser(), args).settings

    def draft(self, directory='edit', *, source_run=None, registered=True):
        result = authoring_fixtures.authoring_inputs(self.root, self.task_path if source_run is None else None,
            directory, from_run=source_run,
            runtime_arguments=self.runtime_arguments if registered else None)
        self.assertEqual(result['unresolved'], [], result)
        return result['choices_file']

    def inspect_command(self, choices_path=None, *, runtime_arguments=None):
        command = [sys.executable, '-B', str(Path(production_workflow_cli.__file__)),
                   'inspect-inputs', '--root', str(self.root), '--view', 'full']
        if choices_path is not None:
            command.extend(('--choices', choices_path))
        for name, value in (runtime_arguments or {}).items():
            for item in value if isinstance(value, list) else [value]:
                command.extend(('--' + name, str(item)))
        return command

    def inspect_cli(self, choices_path=None, *, runtime_arguments=None):
        completed = subprocess.run(self.inspect_command(choices_path, runtime_arguments=runtime_arguments),
            cwd=self.root, env=dict(os.environ), capture_output=True, text=True, encoding='utf-8',
            check=False, timeout=45)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def follow_cli(self, argv):
        command = list(argv)
        if command[1] != '-B':
            command.insert(1, '-B')
        # The operator selects compact presentation; every source and runtime
        # argument is used exactly as the preceding public action supplied it.
        if '--view' not in command:
            command.extend(('--view', 'summary'))
        completed = subprocess.run(command, cwd=self.root, env=dict(os.environ), capture_output=True,
            text=True, encoding='utf-8', check=False, timeout=45)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertNotIn('unknown model', completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def source_snapshot(self):
        # Inspection may append its operation log; inputs, pointers, reading
        # records and every immutable run must keep their exact bytes.
        return {path.relative_to(self.root).as_posix(): path.read_bytes()
                for path in self.root.rglob('*')
                if path.is_file() and path.relative_to(self.root).parts[0] != 'logs'}

    def change_guidance(self):
        import pack_manager
        path = self.case['pack'] / 'records/models.json'
        models = c.load(path)
        next(row for row in models['records'] if row['id'] == self.model)['label'] = 'Current synthetic alternate guidance'
        c.atomic(path, c.encoded(models), replace=True)
        pack_manager.write_lock(self.case['pack'])

    def other_runtime_arguments(self):
        import pack_manager
        import production_case_fixtures as cases
        base = self.root.parent / 'other-runtime'
        pack = cases.create_pack(base / 'packs/example')
        settings = pack_manager.default_settings(state_file=base / 'state.json', cache_dir=base / 'cache',
            managed_root=base / 'managed', extra_roots=[pack])
        pack_manager.save_state(settings.state_file, c.load(self.case['settings'].state_file))
        return {'state-file': str(settings.state_file), 'cache-dir': str(settings.cache_dir),
                'managed-root': str(settings.managed_root), 'pack-root': [str(pack)]}

    def read_choices(self, choices_path, *, page_bytes):
        command = [sys.executable, '-B', str(Path(production_workflow_cli.__file__).with_name('execution_routes.py')),
            'read', '--root', str(self.root), '--choices', choices_path, '--all',
            '--page-bytes', str(page_bytes), '--view', 'json']
        completed = subprocess.run(command, cwd=self.root.parent, env=dict(os.environ),
            capture_output=True, text=True, encoding='utf-8', check=False, timeout=45)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def reading_registration(self, snapshot):
        records = authoring._records(self.root, work_ledger.read_current(self.root)['task_id'], [])
        return next(row for row in records if row['kind'] == 'route-reading'
                    and row['details']['snapshot'] == snapshot), records

    def test_recorded_receipt_display_does_not_resolve_its_runtime(self):
        import route_reading
        choices_path = self.draft()
        delivered = self.read_choices(choices_path, page_bytes=10_000_000)
        self.assertIsNotNone(delivered['reading'])
        row, records = self.reading_registration(delivered['snapshot'])
        before = self.source_snapshot()
        with patch.object(route_reading, '_runtime_context',
                          side_effect=AssertionError('A saved receipt does not acquire an executable runtime.')):
            history = authoring._reading(self.root, row, records)
        self.assertEqual(history['state'], 'recorded')
        self.assertEqual(history['remaining_bytes'], 0)
        self.assertEqual(history['next_actions'], [])
        self.assertIn(str(self.root / delivered['reading']['record']), history['records'])
        action = history['fresh_context_action']['argv']
        self.assertEqual(action[action.index('--choices') + 1], choices_path)
        self.assertNotIn('--restart', action)
        self.assertNotIn('--known-reading', action)
        snapshot = c.load(Path(row['details']['ledger']).parent / 'reading-snapshots' /
                          delivered['snapshot'] / 'snapshot.json')
        self.assertEqual(route_reading._runtime_context(snapshot['runtime']).settings,
                         self.resolved_runtime(self.runtime_arguments))
        self.assertEqual(set(snapshot['runtime']),
                         {'state_file', 'cache_dir', 'managed_root', 'discovery_roots'})
        self.assertEqual(self.source_snapshot(), before)

    def test_partial_reading_reacquires_current_choices_when_its_runtime_is_unavailable(self):
        import route_reading
        choices_path = self.draft()
        first = self.read_choices(choices_path, page_bytes=256)
        self.assertGreater(first['remaining_bytes'], 0)
        self.assertIsNone(first['reading'])
        row, records = self.reading_registration(first['snapshot'])
        choices = c.load(self.root / choices_path)
        choices['authoring_stage'] = 'rendition'
        c.atomic(self.root / choices_path, c.encoded(choices), replace=True)
        before = self.source_snapshot()
        with patch.object(route_reading, '_runtime_context',
                          side_effect=ValueError('The saved runtime cannot be acquired.')):
            history = authoring._reading(self.root, row, records)
        self.assertEqual(history['state'], 'partial')
        self.assertFalse(history['continuation_available'])
        self.assertEqual(history['next_actions'], [history['fresh_context_action']])
        self.assertEqual(self.source_snapshot(), before)
        action = history['fresh_context_action']['argv']
        self.assertIn('--choices', action)
        self.assertNotIn('--restart', action)
        self.assertNotIn('--known-reading', action)
        completed = subprocess.run([*action, '--view', 'json'], cwd=self.root.parent,
            env=dict(os.environ), capture_output=True, text=True, encoding='utf-8', check=False, timeout=45)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        fresh = json.loads(completed.stdout)
        self.assertNotEqual(fresh['snapshot'], first['snapshot'])
        self.assertEqual(fresh['metadata']['authoring_scope']['stage'], 'rendition')
        self.assertEqual(fresh['metadata']['model']['id'], self.model)
        self.assertEqual(fresh['progress']['reused_bytes'], 0)
        self.assertGreater(fresh['progress']['delivered_bytes'], 0)
        after = self.source_snapshot()
        self.assertEqual({path: after[path] for path in before}, before)

    @cases.cold_case
    def test_cli_explicit_runtime_observes_unbound_inputs_and_keeps_the_reading_action(self):
        saved = workflow.prepare(self.root, self.task_path)
        choices_path = self.draft('reopened', source_run=saved['run'], registered=False)
        self.change_guidance()
        original = self.source_snapshot()
        without_runtime = self.inspect_cli(choices_path)
        missing = next(row for row in without_runtime['inputs'] if row.get('choices') == choices_path)
        self.assertIn('target-evidence-required', [row.get('reason') for row in missing['unresolved']])
        report = self.inspect_cli(choices_path, runtime_arguments=self.runtime_arguments)
        draft = next(row for row in report['inputs'] if row.get('choices') == choices_path)
        self.assertEqual(self.resolved_runtime(draft['runtime_arguments']), self.resolved_runtime(self.runtime_arguments))
        self.assertEqual(self.resolved_runtime(draft['assembly_basis']['runtime_arguments']),
                         self.resolved_runtime(self.runtime_arguments))
        self.assertEqual(draft['route_scope']['model'], self.model)
        self.assertNotIn('target-evidence-required', [row.get('reason') for row in draft['unresolved']])
        reading = next(row for row in draft['unresolved'] if row['code'] == 'TARGET_GUIDANCE_REQUIRED')
        action = reading['next_action']
        self.assertEqual(action['args']['model'], self.model)
        action_runtime = {key: action['args'][key] for key in
                          ('state-file', 'cache-dir', 'managed-root', 'pack-root', 'discovery-root')
                          if key in action['args']}
        self.assertEqual(self.resolved_runtime(action_runtime), self.resolved_runtime(self.runtime_arguments))
        for path in self.resolved_runtime(self.runtime_arguments).roots:
            self.assertIn(str(path), action['argv'])
        self.assertTrue(report['pending'])
        self.assertEqual(self.source_snapshot(), original)

    @cases.cold_case
    def test_cli_explicit_runtime_selects_named_choices_and_restores_the_caller(self):
        from catalog_retrieval import runtime
        choices_path = self.draft()
        self.change_guidance()
        other = self.other_runtime_arguments()
        original = self.source_snapshot()
        report = self.inspect_cli(choices_path, runtime_arguments=other)
        draft = next(row for row in report['inputs'] if row.get('choices') == choices_path)
        self.assertIn('target-evidence-required', [row.get('reason') for row in draft['unresolved']])
        self.assertEqual(self.resolved_runtime(draft['runtime_arguments']), self.resolved_runtime(other))
        self.assertEqual(self.resolved_runtime(draft['assembly_basis']['runtime_arguments']),
                         self.resolved_runtime(other))
        self.assertEqual(authoring.registered_runtime_arguments(self.root, choices_path), self.runtime_arguments)
        runtime.configure_pack_runtime(None)
        caller = runtime.selected_pack_settings()
        parser = production_workflow_cli.build_parser()
        args = parser.parse_args(self.inspect_command(choices_path, runtime_arguments=other)[3:])
        inputs.command(args, parser)
        self.assertEqual(runtime.selected_pack_settings(), caller)
        self.assertNotIn(self.model, [entry.record.get('id') for entry in runtime.load_pack_catalog().entries])
        self.assertEqual(self.source_snapshot(), original)

    def test_cli_unbound_ready_inputs_keep_runtime_in_the_preparation_action(self):
        choices_path = self.draft(registered=False)
        original = self.source_snapshot()
        report = self.inspect_cli(choices_path, runtime_arguments=self.runtime_arguments)
        draft = next(row for row in report['inputs'] if row.get('choices') == choices_path)
        self.assertEqual(draft['unresolved'], [])
        action = next(row for row in draft['next_actions'] if row['command'] == 'prepare')
        parsed = production_workflow_cli.build_parser().parse_args(action['argv'][2:])
        self.assertEqual(parsed.choices, choices_path)
        self.assertEqual(parsed.state_file, Path(self.runtime_arguments['state-file']))
        self.assertEqual(parsed.cache_dir, Path(self.runtime_arguments['cache-dir']))
        self.assertEqual(parsed.managed_root, Path(self.runtime_arguments['managed-root']))
        self.assertEqual(self.action_runtime(parsed), self.resolved_runtime(self.runtime_arguments))
        self.assertEqual(self.source_snapshot(), original)

    def test_public_inspect_check_prepare_and_fresh_status_keep_the_selected_runtime(self):
        choices_path = self.draft(registered=False)
        original = self.source_snapshot()
        report = self.inspect_cli(choices_path, runtime_arguments=self.runtime_arguments)
        source = next(row for row in report['inputs'] if row.get('choices') == choices_path)
        check = list(next(row for row in source['next_actions'] if row['command'] == 'prepare')['argv'])
        check[2] = 'check'
        checked = self.follow_cli(check)
        self.assertTrue(checked['ok'])
        self.assertTrue(checked['publishable'])
        prepared = self.follow_cli(checked['next_action']['argv'])
        self.assertTrue(prepared['ok'])
        self.assertEqual(prepared['next_action']['command'], 'status')
        self.assertNotIn('--state-file', prepared['next_action']['argv'])
        sealed = {path: raw for path, raw in self.source_snapshot().items()
                  if path.startswith('production/runs/')}
        status = self.follow_cli(prepared['next_action']['argv'])
        self.assertEqual(status['current_task']['focus'], 'execution')
        draft = next(row for row in status['current_task']['authoring']['inputs']
                     if row.get('choices') == choices_path)
        self.assertEqual(draft['diagnostic_ids'], [])
        self.assertEqual(draft['prepared_run'], prepared['run'])
        self.assertFalse(status['current_task']['authoring']['pending'])
        loaded = workflow.read_run(self.root, prepared['run'])
        self.assertEqual(loaded.prepared['runtime_snapshot']['settings']['state_file'],
                         self.runtime_arguments['state-file'])
        self.assertEqual(loaded.prepared['authoring']['choices_ref']['path'], choices_path)
        self.assertEqual(loaded.rows, [])
        for path, raw in original.items():
            if (path.startswith(str(Path(choices_path).parent) + '/') or '/authoring/' in path
                    or path in {'work/reads.jsonl', self.task_path}):
                self.assertEqual((self.root / path).read_bytes(), raw, path)
        discovered = self.inspect_cli(choices_path)
        current = next(row for row in discovered['inputs'] if row.get('choices') == choices_path)
        self.assertEqual(current['unresolved'], [])
        self.assertEqual(current['runtime_arguments']['state-file'], self.runtime_arguments['state-file'])
        self.assertEqual(current['assembly_basis']['runtime_arguments']['state-file'],
                         self.runtime_arguments['state-file'])
        self.assertEqual({path: raw for path, raw in self.source_snapshot().items()
                          if path.startswith('production/runs/')}, sealed)

    def test_public_check_without_runtime_uses_the_registered_producer(self):
        choices_path = self.draft()
        checked = self.follow_cli([sys.executable, str(Path(production_workflow_cli.__file__)),
            'check', '--root', str(self.root), '--choices', choices_path])
        self.assertTrue(checked['publishable'])
        args = production_workflow_cli.build_parser().parse_args(checked['next_action']['argv'][2:])
        self.assertEqual(args.state_file, Path(self.runtime_arguments['state-file']))
        self.assertEqual([path.resolve() for path in args.pack_root], [Path(value).resolve() for value in self.runtime_arguments['pack-root']])
        prepared = self.follow_cli(checked['next_action']['argv'])
        status = self.follow_cli(prepared['next_action']['argv'])
        self.assertFalse(status['current_task']['authoring']['pending'])

    def test_prepared_runtime_applies_only_to_its_exact_choices_and_authored_files(self):
        from catalog_retrieval import runtime
        choices_path = self.draft('published', registered=False)
        other_choices = self.draft('other-branch', registered=False)
        saved = workflow.prepare(self.root, choices=choices_path)
        runtime.configure_pack_runtime(None)
        report = self.inspect_cli()
        branches = {row['choices']: row for row in report['inputs']}
        self.assertEqual(branches[choices_path]['unresolved'], [])
        self.assertIn('target-evidence-required',
            [row.get('reason') for row in branches[other_choices]['unresolved']])
        captured = self.source_snapshot()
        choices = c.load(self.root / choices_path)
        prompt = self.root / choices['authoring']['delivery']['file']
        prompt.write_text(prompt.read_text(encoding='utf-8') + '\nChanged current authored source.\n', encoding='utf-8')
        changed = self.inspect_cli(choices_path)
        current = next(row for row in changed['inputs'] if row.get('choices') == choices_path)
        self.assertIn('target-evidence-required', [row.get('reason') for row in current['unresolved']])
        self.assertIsNone(current['assembly_basis']['runtime_arguments'])
        for path, raw in captured.items():
            if path.startswith('production/') or '/authoring/' in path or path.endswith('/context.json'):
                self.assertEqual((self.root / path).read_bytes(), raw, path)
        self.assertEqual(workflow.read_run(self.root, saved['run']).rows, [])

    def test_cli_mixed_runtime_branches_keep_their_own_target_resolution(self):
        from catalog_retrieval import runtime
        import production_target
        saved = workflow.prepare(self.root, self.task_path)
        bound = self.draft('registered', source_run=saved['run'])
        unbound = self.draft('unbound', source_run=saved['run'], registered=False)
        bound_again = self.draft('registered-again', source_run=saved['run'])
        other = self.other_runtime_arguments()
        original = self.source_snapshot()
        report = self.inspect_cli(runtime_arguments=other)
        branches = {row['choices']: row for row in report['inputs']}
        self.assertEqual(branches[bound]['unresolved'], [])
        self.assertEqual(branches[bound_again]['unresolved'], [])
        self.assertIn('target-evidence-required', [row.get('reason') for row in branches[unbound]['unresolved']])
        self.assertEqual(self.resolved_runtime(branches[bound]['assembly_basis']['runtime_arguments']),
                         self.resolved_runtime(self.runtime_arguments))
        self.assertEqual(self.resolved_runtime(branches[unbound]['assembly_basis']['runtime_arguments']),
                         self.resolved_runtime(other))
        self.assertTrue(report['selection_required'])
        for option in report['input_options']:
            expected = other if option['choices'] == unbound else self.runtime_arguments
            args = production_workflow_cli.build_parser().parse_args(option['action']['argv'][2:])
            self.assertEqual(args.state_file, Path(expected['state-file']).resolve())
            self.assertEqual(self.action_runtime(args), self.resolved_runtime(expected))
        source_observations, catalog_observations = [], []
        source_run, target_runtime = inputs._source_run, production_target._runtime
        def observe_source(root, selected, *, read_run=None):
            if selected is not None and not isinstance(read_run, inputs.SourceRuns):
                source_observations.append(selected)
            return source_run(root, selected, read_run=read_run)
        def observe_runtime(source):
            if source is None:
                catalog_observations.append(runtime.selected_pack_settings().state_file)
            return target_runtime(source)
        parser = production_workflow_cli.build_parser()
        args = parser.parse_args(self.inspect_command(runtime_arguments=other)[3:])
        with (patch.object(inputs, '_source_run', side_effect=observe_source),
              patch.object(production_target, '_runtime', side_effect=observe_runtime)):
            inputs.command(args, parser)
        self.assertEqual(source_observations, [saved['run']])
        self.assertCountEqual(catalog_observations,
            [Path(self.runtime_arguments['state-file']), Path(other['state-file'])])
        self.assertEqual(self.source_snapshot(), original)

    def test_plan_draft_reopens_the_producers_resolved_pack_roots(self):
        from dataclasses import replace
        import shutil

        import pack_manager
        import production_work_plan as plans
        from catalog_retrieval import runtime
        from production_input_adapters import runtime_settings

        settings = self.case['settings']
        bundled = pack_manager.ROOT / 'packs'
        previous = self.root.parent / 'previous-installation' / 'packs'
        shutil.copytree(bundled / 'commons', previous / 'commons')
        manifest_path = previous / 'commons' / 'pack.json'
        manifest = c.load(manifest_path)
        manifest['description'] = 'Commons in the earlier synthetic installation.'
        c.atomic(manifest_path, c.encoded(manifest), replace=True)
        earlier_settings = replace(settings, roots=tuple(previous if path == bundled else path
                                                         for path in settings.roots))
        cases.write(self.root / 'new-request.txt', 'A robot reads a map.')
        with runtime.using_pack_runtime(earlier_settings):
            plan = plans.create(self.root, request={'items': [{'name': 'map',
                'source': {'request': 'new-request.txt', 'route': 'generation', 'execution': 'external',
                           'model': self.model, 'service': 'synthetic', 'features': ['unlisted-interface']},
                'result': {'scope': 'delivery-only'}}]})
            item = plans.advance(self.root, plan['plan'])['items'][0]
        choices_path = item['source']['choices']
        task_id = work_ledger.read_current(self.root)['task_id']
        registrations = self.root / 'work' / 'tasks' / task_id / 'authoring'
        pointer = next(path for path in registrations.glob('draft-inputs-*.json')
                       if c.load(path)['details']['directory'] == Path(choices_path).parent.as_posix())
        registration = c.load(pointer)
        self.assertEqual(tuple(Path(path) for path in registration['details']['runtime_arguments']['discovery-root']),
                         earlier_settings.roots)

        report = self.inspect_cli(choices_path)
        draft = next(row for row in report['inputs'] if row.get('choices') == choices_path)
        self.assertEqual(draft['route_scope']['model'], self.model)
        self.assertNotIn('target-evidence-required', [row.get('reason') for row in draft['unresolved']])
        action = draft['fresh_context_action']
        argv = action['argv']
        self.assertEqual(tuple(Path(argv[index + 1]) for index, argument in enumerate(argv)
                               if argument == '--discovery-root'), earlier_settings.roots)
        self.assertNotIn('--pack-root', argv)

        exact = draft['assembly_basis']['runtime_arguments']
        selected_settings = runtime_settings(exact)
        self.assertEqual(selected_settings.roots, earlier_settings.roots)
        discovered, issues = pack_manager.discover_packs(selected_settings)
        self.assertEqual(discovered[pack_manager.COMMONS_PACK_ID].root, previous / 'commons')
        self.assertNotIn('duplicate-pack-id', [issue.code for issue in issues])
        conflicting = replace(selected_settings, roots=(*selected_settings.roots, bundled))
        discovered, issues = pack_manager.discover_packs(conflicting)
        self.assertNotIn(pack_manager.COMMONS_PACK_ID, discovered)
        self.assertIn('duplicate-pack-id', [issue.code for issue in issues])

        choices = self.root / choices_path
        changed = c.load(choices)
        changed['target']['model'] = 'missing-synthetic-model'
        c.atomic(choices, c.encoded(changed), replace=True)
        again = self.inspect_cli(choices_path)
        draft = next(row for row in again['inputs'] if row.get('choices') == choices_path)
        self.assertIn('target-evidence-required', [row.get('reason') for row in draft['unresolved']])
        self.assertEqual(c.load(pointer), registration)

    def test_cli_inspection_rejects_partial_runtime_selection(self):
        choices_path = self.draft(registered=False)
        original = self.source_snapshot()
        command = self.inspect_command(choices_path, runtime_arguments={
            'state-file': self.runtime_arguments['state-file']})
        completed = subprocess.run(command, cwd=self.root, env=dict(os.environ), capture_output=True,
            text=True, encoding='utf-8', check=False, timeout=45)
        self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
        self.assertIn('--state-file, --cache-dir, and --managed-root must be supplied together', completed.stderr)
        self.assertEqual(self.source_snapshot(), original)

    def test_authoring_without_editable_choices_does_not_acquire_unrelated_runs(self):
        earlier = workflow.prepare(self.root, self.task_path)['run']
        current = workflow.prepare(self.root, self.task_path)['run']
        observed = []
        def acquire(identifier):
            observed.append(identifier)
            return workflow.read_run(self.root, identifier)
        report = authoring.inspect(self.root, read_run=acquire)
        self.assertEqual(report['inputs'], [])
        self.assertEqual(report['diagnostics'], [])
        self.assertEqual(set(observed), {current})
        self.assertNotIn(earlier, observed)

    def test_fresh_default_status_resolves_the_prepared_drafts_registered_model(self):
        choices_path = self.draft()
        saved = workflow.prepare(self.root, choices=choices_path)
        original = (self.root / choices_path).read_bytes()
        command = [sys.executable, str(Path(production_workflow_cli.__file__)), 'status', '--root', str(self.root),
                   '--run', saved['run']]
        completed = subprocess.run(command, cwd=self.root, env=dict(os.environ),
            capture_output=True, text=True, encoding='utf-8', check=False, timeout=45)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        status = json.loads(completed.stdout)
        current = status['current_task']
        draft = next(row for row in current['authoring']['inputs'] if row.get('choices') == choices_path)
        self.assertEqual(draft['route_scope']['model'], self.model)
        self.assertEqual(draft['diagnostic_ids'], [])
        self.assertEqual(draft['prepared_run'], saved['run'])
        self.assertFalse(current['authoring']['pending'])
        self.assertEqual(current['focus'], 'execution')
        self.assertEqual((self.root / choices_path).read_bytes(), original)
        self.assertEqual(workflow.read_run(self.root, saved['run']).rows, [])

    @cases.cold_case
    def test_reopened_choices_use_current_registered_guidance_and_restore_the_callers_runtime(self):
        from catalog_retrieval import runtime
        import pack_manager
        saved = workflow.prepare(self.root, self.task_path)
        choices_path = self.draft('reopened', source_run=saved['run'])
        original = (self.root / choices_path).read_bytes()
        ledger = self.root / 'work/reads.jsonl'
        prior_readings = ledger.read_bytes()
        models_path = self.case['pack'] / 'records/models.json'
        models = c.load(models_path)
        next(row for row in models['records'] if row['id'] == self.model)['label'] = 'Current synthetic alternate guidance'
        c.atomic(models_path, c.encoded(models), replace=True)
        pack_manager.write_lock(self.case['pack'])
        runtime.configure_pack_runtime(None)
        ambient = runtime.selected_pack_settings()
        report = inputs.inspect_inputs(self.root)
        draft = next(row for row in report['inputs'] if row.get('choices') == choices_path)
        self.assertNotIn('target-evidence-required', [row.get('reason') for row in draft['unresolved']])
        reading = next(row for row in draft['unresolved'] if row['code'] == 'TARGET_GUIDANCE_REQUIRED')
        action = reading['next_action']
        self.assertEqual(action['args']['model'], self.model)
        for key, value in self.runtime_arguments.items():
            self.assertEqual(action['args'][key], value)
        self.assertEqual(runtime.selected_pack_settings(), ambient)
        self.assertNotIn(self.model, [entry.record.get('id') for entry in runtime.load_pack_catalog().entries])
        self.assertEqual((self.root / choices_path).read_bytes(), original)
        self.assertEqual(ledger.read_bytes(), prior_readings)
        self.assertTrue(report['pending'])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main(verbosity=2)
