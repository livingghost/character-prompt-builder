"""Synthetic actual-input cases; these tests make no provider quality claims."""
from __future__ import annotations

import copy
from contextlib import nullcontext
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

import authoring_input as inputs
import authoring_work as work
import execution_contract as c
from model_prompt_input_fixtures import prompt_input
from render_contract_fixtures import control, profile


def image_bytes(color: str = 'blue') -> bytes:
    stream = io.BytesIO()
    Image.new('RGB', (7, 5), color).save(stream, format='PNG')
    return stream.getvalue()


def model() -> dict:
    """A local interface declaration, independent of any real model family."""
    declared = profile()
    for mode in declared['modes'].values():
        mode['controls']['width']['schema'] = {'type': 'integer', 'minimum': 16, 'maximum': 2048, 'multipleOf': 16}
        mode['controls']['height']['schema'] = {'type': 'integer', 'minimum': 16, 'maximum': 2048, 'multipleOf': 16}
        mode['controls']['numberResults']['schema']['maximum'] = 4
    return {'id': 'synthetic-hinged-observer', 'prompt_input': prompt_input('descriptive'),
            'max_reference_images': 4, 'max_outputs': 3,
            'reference_input_media_types': ['image/png', 'image/svg+xml'],
            'execution_profile': copy.deepcopy(declared),
            'offerings': [{'service': 'synthetic', 'model_identifier': 'synthetic:observer',
                'request_keys': {'model': ['engine'], 'prompt': ['input.text'],
                    'negative prompt': ['input.negative'], 'reference images': ['input.images'],
                    'seed image': ['input.source']},
                'constraints': {'reference_images': {'max': 3}}, 'observed_at': '2000-01-01',
                'execution_profile': declared}]}


def candidate(*, content: dict | None = None, sources: dict | None = None,
              selection: dict | None = None, request: str = 'Show the hinged observer beside the opening.') -> dict:
    actual = {'model_record': model(), 'model_input': selection or {'parameters': {'width': 1024, 'height': 1536}}}
    if content is not None:
        actual.update(copy.deepcopy(content))
    return work.begin_work(operation='compose', request=request,
                           sources=sources or {}, content=actual)


def source(raw: bytes, path: str = '/source/observer.png') -> dict:
    return work.acquire_source(raw, format='binary', origin={'path': path, 'description': 'Synthetic acquired source.'})


def completed(actual: dict) -> dict:
    """Add an acquired definition so the candidate can cross delivery boundaries."""
    result = copy.deepcopy(actual)
    result['basis'] = work.revise_basis(result['basis'],
        sources={**result['basis']['sources'],
                 'definition': work.acquire_source('An observer with an articulated hinge.')},
        applications={'definition': {'source': 'definition', 'pointer': ''}},
        subjects={'observer': ['definition']})
    return result


def cli(root: Path, argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([str(value) for value in argv], cwd=root,
        env={**os.environ, 'CPB_HOME': str(root / 'home')},
        text=True, encoding='utf-8', capture_output=True, timeout=30)


class AuthoringInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_several_checked_texts_and_parameters_share_one_unchanged_input(self):
        import authoring_turn
        actual = candidate(content={'prompt': 'A paper star.'}, selection={
            'service': 'synthetic', 'mode': 'text-to-image', 'parameters': {'width': 1024, 'height': 1024}})
        before = copy.deepcopy(actual)
        variants = {'original': {}, 'revision': {'replace': [['paper', 'metal']]}}
        settings = {'narrow': {'width': 768}, 'square': {'width': 1024}}
        cases = authoring_turn._matrix(actual, variants, settings)
        self.assertEqual([(case['request_fields']['input']['text'], case['request_fields']['width'],
                           case['request_fields']['height']) for case in cases],
                         [(text, width, 1024) for text in ('A paper star.', 'A metal star.')
                          for width in (768, 1024)])
        with self.assertRaisesRegex(ValueError, 'invalid-width'):
            authoring_turn._matrix(actual, variants, {**settings, 'invalid-width': {'width': 77}})
        self.assertEqual(actual, before)

    def test_depiction_choice_precedes_rendition_and_stays_at_its_authoring_owner(self):
        text = 'A long brass vane casts a fine shadow on a curved dial.'
        actual = candidate(request='A weather instrument.', content={'prompt': text})
        slate = {'reading': 'The pointer nearly touches the last mark on the scale.',
                 'shadow': 'The silhouette of the vane completes the curve of the dial.'}
        actual['basis'] = work.revise_basis(actual['basis'], proposals=slate)
        draft = inputs.resolve_input(actual)
        self.assertIn('/basis/depiction/selected', [item['path'] for item in draft['unresolved']])
        for options in ({'for_rendition': True}, {'require_prompt': True}):
            with self.assertRaises(inputs.AuthoringInputError) as caught:
                inputs.materialize_input(actual, self.root, **options)
            self.assertEqual(caught.exception.report['errors'][0]['path'], '/basis/depiction/selected')
        self.assertFalse((self.root / 'assemblies.jsonl').exists())
        for key in ('shadow', 'reading'):
            actual['basis'] = work.revise_basis(actual['basis'], choose=key)
            view = inputs.materialize_input(actual, self.root, for_rendition=True)
            task = inputs.rendition_task(view, work_path=self.root / 'work.json', out_dir=self.root)
            self.assertEqual(task['writing_context']['selected_depiction'], slate[key])
            self.assertEqual(task['request_fields']['input']['text'], text)
            self.assertEqual(task['prompt'], text)
            self.assertEqual(task['request'], 'A weather instrument.')
            self.assertNotIn(slate['reading' if key == 'shadow' else 'shadow'], json.dumps(task))
        self.assertEqual(len((self.root / 'assemblies.jsonl').read_text(encoding='utf-8').splitlines()), 2)

    def test_cli_selection_applies_scoped_images_without_prompt_and_rejects_partial_writes(self):
        script = Path(__file__).with_name('authoring_work.py')
        request, board = self.root / 'request.txt', self.root / 'board.png'
        request.write_text('Use both selected parts of the board.\n', encoding='utf-8')
        board.write_bytes(image_bytes())
        work_file, out = self.root / 'work.json', self.root / 'input'

        def command(*args, expected=0):
            result = cli(self.root, [sys.executable, script, *args])
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            return json.loads(result.stdout)

        started = command('begin', '--operation', 'compose', '--request', request,
                          '--source', f'board={board}', '--application', 'shape=board#',
                          '--application', 'view=board#', '--application-scope', 'shape=Upper panel, shell.',
                          '--application-scope', 'view=Lower panel, viewpoint.', '--out', work_file)
        draft_path = Path(started['selection_draft'])
        task = started['selection_task']
        self.assertEqual(task['artifact_type'], 'authoring-input-selection-task')
        self.assertEqual(task['request'].encode('utf-8'), request.read_bytes())
        self.assertEqual(task['sources']['board']['origin']['path'], str(board))
        self.assertEqual(task['applications']['shape']['scope'], 'Upper panel, shell.')
        self.assertEqual(task['editable']['selection']['path'], str(draft_path))
        self.assertNotIn('prompt', task['editable'])
        self.assertIn('select-input', task['apply_command'])
        draft = json.loads(draft_path.read_bytes())
        self.assertEqual(draft['selection'], {})
        self.assertEqual(json.loads(work_file.read_bytes())['content'], {})

        draft['selection'] = {'model_record': model(), 'model_input': {'service': 'synthetic'}}
        draft_path.write_bytes(c.encoded(draft))
        partial = command('select-input', work_file, '--file', draft_path, '--out-dir', out)
        self.assertNotIn('rendition_task', partial)
        self.assertNotIn('Write', partial['authoring_action'])
        self.assertIn('guidance', partial['authoring_action'])
        self.assertEqual(partial['target']['model_id'], model()['id'])
        self.assertNotIn('prompt', json.loads(work_file.read_bytes())['content'])
        self.assertTrue((out / 'input-view.json').is_file())

        command('select-input', work_file, '--draft', draft_path)
        draft = json.loads(draft_path.read_bytes())
        draft['selection']['model_input'].update(mode='reference-guided',
            parameters={'width': 1024, 'height': 1536}, count=2,
            images=[{'source': 'board', 'id': 'board-image', 'applications': ['shape', 'view']}])
        draft_path.write_bytes(c.encoded(draft))
        handoff = command('select-input', work_file, '--file', draft_path, '--out-dir', out, '--for-rendition')
        task = json.loads(Path(handoff['rendition_task']).read_bytes())
        self.assertEqual(task['prompt'], '')
        self.assertEqual(task['images'][0]['applications'], ['shape', 'view'])
        self.assertEqual((out / task['images'][0]['path']).read_bytes(), board.read_bytes())
        self.assertEqual([row['binding']['controls'][0] for row in task['images'][0]['application_bindings']],
                         ['Upper panel, shell.', 'Lower panel, viewpoint.'])
        self.assertEqual(task['parameters'], {'width': 1024, 'height': 1536})
        self.assertEqual(task['count'], 2)
        self.assertIn('image or region assignments', task['authoring_action'])
        context = handoff['writing_context']
        self.assertEqual(context, task['writing_context'])
        self.assertEqual(context['request'].encode('utf-8'), request.read_bytes())
        self.assertEqual(context['current_text'], {'prompt': '', 'negative': ''})
        self.assertEqual(context['baseline_role'], 'none')
        self.assertIsNone(context['baseline'])
        self.assertEqual(context['source_context'], [])
        self.assertEqual([use['scope'] for use in context['selected_images'][0]['applications']],
                         ['Upper panel, shell.', 'Lower panel, viewpoint.'])
        self.assertEqual(context['selected_images'][0]['request_field'], ['input', 'images', 0])
        native = {tuple(row['request_field']): row['value'] for row in context['native_fields']}
        self.assertEqual(native[('width',)], 1024)
        self.assertEqual(native[('height',)], 1536)
        self.assertEqual(native[('numberResults',)], 2)
        saved = work_file.read_bytes()
        # A response-lost retry is safe; an intervening interface edit is not.
        command('select-input', work_file, '--file', draft_path, '--out-dir', out, '--for-rendition')
        self.assertEqual(json.loads(work_file.read_bytes()), json.loads(saved))
        current = json.loads(saved)
        current['content']['model_input']['count'] = 3
        work_file.write_bytes(c.encoded(current))
        saved = work_file.read_bytes()
        previous_outputs = {path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}
        rejected = command('select-input', work_file, '--file', draft_path, '--out-dir', out, expected=1)
        self.assertEqual(rejected['errors'][0]['path'], '/base_sha256')
        self.assertEqual(work_file.read_bytes(), saved)

        command('select-input', work_file, '--draft', draft_path)
        draft = json.loads(draft_path.read_bytes())
        draft['selection']['model_input']['images'][0]['applications'] = ['absent']
        draft_path.write_bytes(c.encoded(draft))
        rejected = command('select-input', work_file, '--file', draft_path, '--out-dir', out, expected=1)
        self.assertIn('absent from basis.applications', json.dumps(rejected))
        self.assertEqual(work_file.read_bytes(), saved)

        draft['selection']['model_input']['images'][0]['applications'] = []
        draft_path.write_bytes(c.encoded(draft))
        rejected = command('select-input', work_file, '--file', draft_path, '--out-dir', out,
                           '--for-rendition', expected=1)
        self.assertIn('requires scoped applications', json.dumps(rejected))
        self.assertEqual(work_file.read_bytes(), saved)
        command('select-input', work_file, '--draft', draft_path)
        clean = json.loads(draft_path.read_bytes())
        for change in ({'prompt': 'A forbidden second owner.'}, {'weighting': []},
                       {'model_input': {'count': 0}}):
            with self.subTest(change=change):
                bad = copy.deepcopy(clean)
                bad['selection'].update(change)
                draft_path.write_bytes(c.encoded(bad))
                rejected = command('select-input', work_file, '--file', draft_path, '--out-dir', out, expected=1)
                self.assertTrue(rejected['errors'][0]['required_action'])
                self.assertEqual(work_file.read_bytes(), saved)
        self.assertEqual({path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()},
                         previous_outputs)

    def test_selection_uses_new_source_context_without_replacing_unrelated_content(self):
        actual = work.begin_work(operation='compose', request='Use the current study.',
            sources={'study': source(image_bytes())},
            applications={'view': {'source': 'study', 'pointer': '', 'scope': 'Original scope.'}},
            content={'prompt': 'Previously authored wording.\r\n', 'documents': {'definition': 'Original.'}})
        draft = work.input_selection(actual)
        draft['selection'] = {'model_record': {'id': 'unmapped-target'},
                              'model_input': {'images': [{'source': 'study', 'applications': ['view']}]}}
        newer = copy.deepcopy(actual)
        replacement = source(image_bytes('green'))
        newer['basis'] = work.revise_basis(newer['basis'], sources={'study': replacement},
            applications={'view': {'source': 'study', 'pointer': '', 'scope': 'Revised scope.'}})
        newer['content']['prompt'] = 'An independently revised wording.\n'
        newer['content']['documents']['definition'] = 'Revised definition.'
        updated = work.apply_input_selection(newer, draft)
        view = inputs.resolve_input(updated)
        binding = view['images'][0]['application_bindings'][0]['binding']
        self.assertEqual(binding['controls'], ['Revised scope.'])
        self.assertEqual(binding['source']['sha256'], replacement['sha256'])
        self.assertEqual(updated['basis'], newer['basis'])
        self.assertEqual(updated['content']['prompt'], newer['content']['prompt'])
        self.assertEqual(updated['content']['documents'], newer['content']['documents'])

    def test_cli_selection_preserves_imports_and_amendment_baselines(self):
        script = Path(__file__).with_name('authoring_work.py')
        original = {'prompt': 'Imported text with exact spacing.\r\n', 'negative': 'A constraint.\n',
                    'documents': {'definition': 'An existing definition.'}, 'model_record': {'id': 'before'},
                    'model_input': {'count': 1}}
        content_file = self.root / 'content.json'
        content_file.write_bytes(c.encoded(original))

        def command(*args):
            result = cli(self.root, [sys.executable, script, *args])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        for operation in ('compose', 'amend'):
            with self.subTest(operation=operation):
                work_file = self.root / (operation + '.json')
                started = command('begin', '--operation', operation,
                                  '--content' if operation == 'compose' else '--baseline', content_file,
                                  '--out', work_file)
                draft_path = Path(started['selection_draft'])
                draft = json.loads(draft_path.read_bytes())
                self.assertEqual(set(draft['selection']), {'model_record', 'model_input'})
                draft['selection']['model_record']['id'] = 'after'
                draft_path.write_bytes(c.encoded(draft))
                command('select-input', work_file, '--file', draft_path, '--out-dir', self.root / (operation + '-input'))
                current = json.loads(work_file.read_bytes())
                self.assertEqual({key: current['content'][key] for key in ('prompt', 'negative', 'documents')},
                                 {key: original[key] for key in ('prompt', 'negative', 'documents')})
                if operation == 'amend':
                    self.assertEqual(current['basis']['baseline'], original)

    def test_cli_input_refuses_collisions_before_writing_any_outputs(self):
        script = Path(__file__).with_name('authoring_work.py')
        actual = work.begin_work(operation='compose', request='Keep the actual owner.',
                                 content={'prompt': 'Retained exact text.\n'})
        names = ('input-view.json', 'resolved-prompt.txt', 'resolved-negative.txt', 'request-fields.json',
                 'rendition-task.json', 'assemblies.jsonl', 'sources/retained.json', 'assemblies/retained.json')
        for index, name in enumerate(names):
            with self.subTest(name=name):
                out = self.root / str(index)
                work_file = out / name
                work_file.parent.mkdir(parents=True)
                saved = c.encoded(actual)
                work_file.write_bytes(saved)
                before = {path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}
                result = cli(self.root, [sys.executable, script, 'input', work_file, '--out-dir', out])
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn('must differ from generated input output paths', result.stderr)
                self.assertEqual(work_file.read_bytes(), saved)
                self.assertEqual({path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()},
                                 before)

    def test_failed_selection_publication_preserves_existing_views_and_journal(self):
        script = Path(__file__).with_name('authoring_work.py')
        actual = work.begin_work(operation='compose', request='Keep the existing input.',
                                 content={'model_record': {'id': 'before'}, 'prompt': 'Existing wording.'})
        work_file, out, draft_file = self.root / 'work.json', self.root / 'input', self.root / 'selection.json'
        work_file.write_bytes(c.encoded(actual))

        def call(*args, expected=0):
            result = cli(self.root, [sys.executable, script, *args])
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            return json.loads(result.stdout)

        call('select-input', work_file, '--draft', draft_file)
        call('select-input', work_file, '--file', draft_file, '--out-dir', out)
        current = work_file.read_bytes()
        draft = json.loads(draft_file.read_bytes())
        draft['selection']['model_record']['id'] = 'after'
        draft_file.write_bytes(c.encoded(draft))
        (out / 'rendition-task.json').mkdir()
        before = {path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}
        refused = call('select-input', work_file, '--file', draft_file, '--out-dir', out,
                       '--for-rendition', expected=1)
        self.assertEqual(refused['errors'][0]['path'], '/input/rendition-task.json')
        self.assertEqual(work_file.read_bytes(), current)
        self.assertEqual({path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}, before)
        self.assertEqual(json.loads((out / 'input-view.json').read_bytes())['target']['model_id'], 'before')

    def test_selection_publication_rolls_back_if_work_commit_fails(self):
        actual = work.begin_work(operation='compose', request='Keep the existing input.',
                                 content={'model_record': {'id': 'before'}})
        out, stage, work_file = self.root / 'input', self.root / 'stage', self.root / 'work.json'
        work_file.write_bytes(c.encoded(actual))
        view = inputs.materialize_input(actual, out)
        work._write_input_files(view, out)
        before = {path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}
        journal = (out / 'assemblies.jsonl').read_bytes()
        draft = work.input_selection(actual)
        draft['selection']['model_record']['id'] = 'after'
        updated = work.apply_input_selection(actual, draft)
        stage.mkdir()
        (stage / 'assemblies.jsonl').write_bytes(journal)
        staged = inputs.materialize_input(updated, stage)
        work._write_input_files(staged, stage)
        with patch.object(work.c, 'atomic_write_json', side_effect=OSError('synthetic commit failure')):
            with self.assertRaisesRegex(OSError, 'synthetic commit failure'):
                work._publish_selection_input(stage, out, work_file, updated, journal, work_file.read_bytes())
        self.assertEqual(json.loads(work_file.read_bytes()), actual)
        self.assertEqual({path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}, before)

    def test_selection_rolls_back_failures_after_output_or_work_rename(self):
        for name in ('input-view.json', 'work.json'):
            with self.subTest(name=name):
                case = self.root / name.replace('.', '-')
                case.mkdir()
                out, stage, work_file = case / 'input', case / 'stage', case / 'work.json'
                actual = work.begin_work(operation='compose', request='Keep the existing input.',
                                         content={'model_record': {'id': 'before'}})
                work_file.write_bytes(c.encoded(actual))
                original = work_file.read_bytes()
                view = inputs.materialize_input(actual, out)
                work._write_input_files(view, out)
                before = {path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}
                journal = (out / 'assemblies.jsonl').read_bytes()
                draft = work.input_selection(actual)
                draft['selection']['model_record']['id'] = 'after'
                updated = work.apply_input_selection(actual, draft)
                stage.mkdir()
                (stage / 'assemblies.jsonl').write_bytes(journal)
                staged = inputs.materialize_input(updated, stage)
                work._write_input_files(staged, stage)
                target = out / name if name == 'input-view.json' else work_file
                atomic = work.c.atomic
                raised = False

                def fail_after_replace(path, raw, **options):
                    nonlocal raised
                    atomic(path, raw, **options)
                    if path == target and not raised:
                        raised = True
                        raise OSError('synthetic post-rename failure')

                with patch.object(work.c, 'atomic', side_effect=fail_after_replace):
                    with self.assertRaisesRegex(OSError, 'synthetic post-rename failure'):
                        work._publish_selection_input(stage, out, work_file, updated, journal, original)
                self.assertTrue(raised)
                self.assertEqual(work_file.read_bytes(), original)
                self.assertEqual({path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}, before)

    def test_selection_publication_refuses_a_simultaneous_external_work_edit(self):
        actual = work.begin_work(operation='compose', request='Keep the existing input.',
                                 content={'model_record': {'id': 'before'}, 'prompt': 'Old wording.'})
        out, stage, work_file = self.root / 'input', self.root / 'stage', self.root / 'work.json'
        work_file.write_bytes(c.encoded(actual))
        original = work_file.read_bytes()
        view = inputs.materialize_input(actual, out)
        work._write_input_files(view, out)
        before = {path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}
        journal = (out / 'assemblies.jsonl').read_bytes()
        draft = work.input_selection(actual)
        draft['selection']['model_record']['id'] = 'after'
        updated = work.apply_input_selection(actual, draft)
        stage.mkdir()
        (stage / 'assemblies.jsonl').write_bytes(journal)
        staged = inputs.materialize_input(updated, stage)
        work._write_input_files(staged, stage)
        concurrent = copy.deepcopy(actual)
        concurrent['content']['prompt'] = 'A concurrent wording edit.'
        atomic = work.c.atomic

        def write_and_edit(path, raw, **options):
            atomic(path, raw, **options)
            if path == out / 'input-view.json':
                work_file.write_bytes(c.encoded(concurrent))

        with patch.object(work.c, 'atomic', side_effect=write_and_edit):
            with self.assertRaises(work.AuthoringWorkError) as error:
                work._publish_selection_input(stage, out, work_file, updated, journal, original)
        self.assertIn('changed during input publication', str(error.exception))
        self.assertEqual(json.loads(work_file.read_bytes()), concurrent)
        self.assertEqual({path.relative_to(out): path.read_bytes() for path in out.rglob('*') if path.is_file()}, before)

    def test_native_input_exists_before_any_prose_without_compiling_a_fake_prompt(self):
        actual = candidate()
        original = copy.deepcopy(actual)
        with patch('render_contract_lib.compile_contract', side_effect=AssertionError('No pre-prose render contract')):
            view = inputs.resolve_input(actual)
        self.assertEqual(actual, original)
        self.assertEqual(view['request'], actual['basis']['request'])
        self.assertEqual(view['prompt'], '')
        self.assertNotIn('prompt', view['content'])
        self.assertEqual(view['mode'], 'text-to-image')
        self.assertEqual(view['parameters'], {'width': 1024, 'height': 1536})
        self.assertEqual((view['count'], view['count_source']), (1, 'default-single-operation'))
        self.assertEqual(view['request_fields'], {
            'width': 1024, 'height': 1536, 'numberResults': 1,
            'engine': 'synthetic:observer', 'input': {'text': ''}})
        self.assertTrue(any(row['path'] == '/content/prompt' for row in view['unresolved']))
        self.assertEqual(view['target']['prompt_input']['mode'], 'descriptive')
        with self.assertRaisesRegex(ValueError, 'actual prompt'):
            inputs.resolve_input(actual, require_prompt=True)

    def test_exact_text_and_native_values_survive_final_projection_and_materialization(self):
        text = '  The observer carries an émail marker.\r\nIts hinge remains open.\n'
        negative = '\r\nA detached marker.  '
        settings = {'stack': [None, False, {'amount': 0.125, 'text': 'free native text ' * 300}],
                    'empty': {}, 'ranges': [[2, 4], [7, 11]]}
        actual = candidate(content={'prompt': text, 'negative': negative,
                                    'documents': {'selected': {'unchanged': [1, 2]}}},
                           selection={'parameters': {'width': 1024, 'height': 1536, 'settings': settings}, 'count': 2})
        resolved = inputs.resolve_input(actual, require_prompt=True)
        materialized = inputs.materialize_input(actual, self.root / 'input', require_prompt=True)
        self.assertEqual(resolved['request_fields'], materialized['request_fields'])
        self.assertEqual(resolved['request_fields']['input'], {'text': text, 'negative': negative})
        self.assertEqual(resolved['request_fields']['settings'], settings)
        self.assertEqual(materialized['content'], actual['content'])
        self.assertEqual(materialized['request_fields']['numberResults'], 2)
        self.assertNotIn('approved', materialized)
        self.assertNotIn('quality', materialized)

    def test_deleted_and_replaced_originals_never_replace_captured_image_bytes(self):
        first, second = image_bytes('blue'), image_bytes('green')
        original = self.root / 'original.png'
        original.write_bytes(first)
        actual = candidate(content={'prompt': 'The observer turns.'},
            sources={'original': source(original.read_bytes(), str(original)),
                     'deleted': source(second, str(self.root / 'deleted.png'))},
            selection={'mode': 'reference-guided', 'images': [
                {'source': 'original'},
                {'source': 'deleted'}]})
        original.write_bytes(image_bytes('red'))
        output = self.root / 'portable-input'
        read_bytes = Path.read_bytes

        def read_acquired_outputs(path):
            if path in {original, self.root / 'deleted.png'}:
                raise AssertionError('Original source files are not inputs')
            return read_bytes(path)

        with patch.object(Path, 'read_bytes', read_acquired_outputs):
            view = inputs.materialize_input(actual, output)
        self.assertEqual(view['request_fields']['input']['images'], ['<UPLOAD_IMAGE_1>', '<UPLOAD_IMAGE_2>'])
        self.assertEqual([row['id'] for row in view['images']], ['original', 'deleted'])
        self.assertEqual((output / view['images'][0]['path']).read_bytes(), first)
        self.assertEqual((output / view['images'][1]['path']).read_bytes(), second)
        for row in view['images']:
            self.assertFalse(Path(row['path']).is_absolute())
            self.assertEqual(row['dimensions'], {'width': 7, 'height': 5})
        self.assertEqual(view['images'][0]['request_field'], ['input', 'images', 0])
        self.assertNotIn('data', json.dumps(view['sources']))

    def test_source_selection_reordering_removal_and_substitution_rederive_bindings(self):
        sources = {'one': source(image_bytes('blue')), 'two': source(image_bytes('green'))}
        rows = [{'source': 'one'},
                {'source': 'two'}]
        actual = candidate(content={'prompt': 'The observer reaches.'}, sources=sources,
                           selection={'mode': 'reference-guided', 'images': rows, 'count': 2})
        initial = inputs.resolve_input(actual)
        reordered = work.edit_value(actual, '/model_input/images', list(reversed(rows)))
        later = inputs.resolve_input(reordered)
        self.assertEqual([row['source'] for row in later['images']], ['two', 'one'])
        self.assertEqual(later['images'][0]['sha256'], initial['images'][1]['sha256'])
        self.assertEqual(later['images'][0]['request_field'], ['input', 'images', 0])
        removed = work.edit_value(reordered, '/model_input/images/1', operation='remove')
        single = inputs.resolve_input(removed)
        self.assertEqual(len(single['request_fields']['input']['images']), 1)
        self.assertEqual(set(single['sources']), {'one', 'two'})
        replaced_sources = copy.deepcopy(actual['basis']['sources'])
        replaced_sources['one'] = source(image_bytes('red'))
        substituted = copy.deepcopy(actual)
        substituted['basis'] = work.revise_basis(actual['basis'], sources=replaced_sources)
        changed = inputs.resolve_input(substituted)
        self.assertNotEqual(initial['images'][0]['sha256'], changed['images'][0]['sha256'])
        self.assertEqual(initial['images'][1], changed['images'][1])
        self.assertEqual(changed['content'], initial['content'])
        replaced_sources.pop('one')
        substituted['basis'] = work.revise_basis(actual['basis'], sources=replaced_sources)
        with self.assertRaisesRegex(ValueError, 'images/0/source.*absent'):
            inputs.resolve_input(substituted)

    def test_equal_bytes_and_repeated_sources_keep_their_authored_attachment_rows(self):
        raw = image_bytes()
        actual = candidate(sources={'first': source(raw, '/first.png'), 'second': source(raw, '/second.png')},
            selection={'mode': 'reference-guided', 'images': [
                {'source': 'first'},
                {'source': 'second'},
                {'source': 'first', 'id': 'first-repeat'}]})
        view = inputs.materialize_input(actual, self.root / 'input')
        self.assertEqual([row['attachment'] for row in view['images']], [1, 2, 3])
        self.assertEqual([row['source'] for row in view['images']], ['first', 'second', 'first'])
        self.assertEqual(len({row['path'] for row in view['images']}), 1)
        self.assertEqual(len(list((self.root / 'input' / 'sources').iterdir())), 1)

    def test_attachment_markers_reach_all_delivery_surfaces_and_follow_reordering(self):
        board = '{{reference:board:attachment_number}}'
        study = '{{reference:study:attachment_number}}'
        prompt = ('  In panel A of image ' + board + ' borrow the hinge; in panel B of image '
                  + board + ' borrow the ring. Image ' + study + ' sets the light.\r\n')
        negative = 'Avoid the image ' + study + ' border.\n'
        selected = [{'source': 'sheet', 'id': 'board'}, {'source': 'study'}]
        actual = completed(candidate(content={'prompt': prompt, 'negative': negative},
            sources={'sheet': source(image_bytes('blue')), 'study': source(image_bytes('green'))},
            selection={'mode': 'reference-guided', 'images': selected}))
        original = copy.deepcopy(actual)
        expected = prompt.replace(board, '1').replace(study, '2')
        expected_negative = negative.replace(study, '2')
        view = inputs.resolve_input(actual, require_prompt=True)
        self.assertEqual(view['content'], actual['content'])
        self.assertEqual((view['prompt'], view['negative']), (expected, expected_negative))
        self.assertEqual(view['request_fields']['input']['text'], expected)
        self.assertEqual(view['request_fields']['input']['negative'], expected_negative)
        self.assertEqual(view['reference_text']['prompt']['source_text'], prompt)
        trace = view['reference_text']['prompt']['trace']
        self.assertEqual([row['reference_id'] for row in trace], ['board', 'board', 'study'])
        for row in trace:
            source_range, target_range = row['source_range'], row['target_range']
            self.assertEqual(prompt[source_range['start']:source_range['end']],
                             '{{reference:' + row['reference_id'] + ':attachment_number}}')
            self.assertEqual(expected[target_range['start']:target_range['end']], row['text'])
        self.assertFalse(any(key in view for key in ('approved', 'semantic_approval')))

        changed = work.edit_value(actual, '/model_input/images', list(reversed(selected)))
        reordered = inputs.resolve_input(changed, require_prompt=True)
        self.assertEqual(reordered['prompt'], prompt.replace(board, '2').replace(study, '1'))
        self.assertEqual(reordered['negative'], negative.replace(study, '1'))
        self.assertEqual([row['id'] for row in reordered['images']], ['study', 'board'])
        self.assertEqual([row['sha256'] for row in reordered['images']],
                         [row['sha256'] for row in reversed(view['images'])])
        self.assertEqual(reordered['content']['prompt'], prompt)
        self.assertEqual(actual, original)

        work_file, input_dir = self.root / 'work.json', self.root / 'input'
        work_file.write_bytes(c.encoded(actual))
        original_bytes = work_file.read_bytes()
        script = Path(__file__).with_name('authoring_work.py')
        package_script = Path(__file__).with_name('build_prompt_artifacts.py')
        package = self.root / 'package'

        def command(program, *args):
            result = cli(self.root, [sys.executable, program, *args])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        draft = command(script, 'input', work_file, '--out-dir', input_dir)
        self.assertEqual(Path(draft['prompt_file']).read_bytes(), expected.encode('utf-8'))
        self.assertEqual(Path(draft['negative_file']).read_bytes(), expected_negative.encode('utf-8'))
        final = command(script, 'input', work_file, '--out-dir', input_dir, '--complete')
        self.assertEqual(Path(final['prompt_file']).read_bytes(), expected.encode('utf-8'))
        self.assertEqual(Path(final['negative_file']).read_bytes(), expected_negative.encode('utf-8'))
        prompt_file, negative_file, source_file = (self.root / 'prompt.txt', self.root / 'negative.txt',
                                                   self.root / 'authored.txt')
        command(script, 'export', work_file, '--out', prompt_file)
        command(script, 'export', work_file, '--pointer', '/negative', '--out', negative_file)
        command(script, 'extract', work_file, '--out', source_file)
        command(package_script, '--work', work_file, '--out-dir', package)
        self.assertEqual(final['prompt'], expected)
        self.assertEqual(final['negative'], expected_negative)
        self.assertEqual(final['reference_text'], view['reference_text'])
        self.assertEqual(json.loads((input_dir / 'input-view.json').read_bytes())['prompt'], expected)
        self.assertEqual(json.loads((input_dir / 'request-fields.json').read_bytes())['input']['text'], expected)
        self.assertEqual(prompt_file.read_bytes(), expected.encode('utf-8'))
        self.assertEqual(negative_file.read_bytes(), expected_negative.encode('utf-8'))
        self.assertEqual((package / 'final-prompt.txt').read_bytes(), expected.encode('utf-8'))
        self.assertEqual((package / 'final-negative.txt').read_bytes(), expected_negative.encode('utf-8'))
        self.assertEqual(json.loads((package / 'input/request-fields.json').read_bytes())['input']['text'], expected)
        self.assertEqual(source_file.read_bytes(), prompt.encode('utf-8'))
        self.assertEqual((package / 'authoring-work.json').read_bytes(), original_bytes)
        self.assertEqual(work_file.read_bytes(), original_bytes)

    def test_cli_scoped_board_uses_handoff_reorder_edit_and_exact_export(self):
        script = Path(__file__).with_name('authoring_work.py')
        request = self.root / 'request.txt'
        request.write_bytes('Use both panels for the observer.\r\nKeep the separate light study.\n'.encode())
        board, study, definition = self.root / 'board.png', self.root / 'study.png', self.root / 'definition.txt'
        board.write_bytes(image_bytes('blue'))
        study.write_bytes(image_bytes('green'))
        definition.write_text('An articulated observer with a connected ring.', encoding='utf-8')
        board_row = {'source': 'board', 'id': 'board-image', 'applications': ['shell', 'ring']}
        study_row = {'source': 'study', 'id': 'study-image', 'applications': ['light']}
        prompt = ('Use image {{reference:shell:attachment_number}} for '
                  '{{reference:shell:controls|the jointed shell from the upper panel}}. '
                  'Image {{reference:ring:attachment_number}} also has the ring. '
                  'For image {{reference:light:attachment_number}}, '
                  '{{reference:light:controls|follow the pale rim light}}.\r\n')
        negative = 'Avoid the frame around image {{reference:study-image:attachment_number}}.\n'
        selected = {'mode': 'reference-guided', 'parameters': {'width': 1024, 'height': 1536},
                    'count': 2, 'images': [board_row, study_row]}
        content = self.root / 'content.json'
        content.write_bytes(c.encoded({'model_record': model(), 'model_input': selected,
                                       'prompt': prompt, 'negative': negative}))
        work_file, out = self.root / 'work.json', self.root / 'input'

        def command(*args, expected=0):
            result = cli(self.root, [sys.executable, script, *args])
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            return json.loads(result.stdout)

        command('begin', '--operation', 'compose', '--request', request,
                '--source', f'board={board}', '--source', f'study={study}',
                '--source', f'definition={definition}', '--application', 'identity=definition#',
                '--subject', 'observer=identity', '--application', 'shell=board#',
                '--application', 'ring=board#', '--application', 'light=study#',
                '--application-scope', 'shell=upper panel, observer shell geometry',
                '--application-scope', 'ring=lower panel, observer ring construction',
                '--application-scope', 'light=whole study, scene lighting',
                '--content', content, '--out', work_file)
        initial = command('input', work_file, '--out-dir', out, '--for-rendition')
        task = json.loads(Path(initial['rendition_task']).read_bytes())
        self.assertEqual(task['artifact_type'], 'authoring-rendition-task')
        self.assertEqual(task['state'], 'intermediate')
        self.assertEqual(task['request'].encode(), request.read_bytes())
        self.assertEqual(task['editable']['prompt'], {'path': str(work_file), 'pointer': '/content/prompt'})
        self.assertEqual(task['authored_parameters'], selected['parameters'])
        self.assertEqual(task['parameters'], selected['parameters'])
        self.assertEqual(task['count'], 2)
        self.assertEqual(task['request_fields']['input']['images'], ['<UPLOAD_IMAGE_1>', '<UPLOAD_IMAGE_2>'])
        self.assertEqual((out / task['images'][0]['path']).read_bytes(), board.read_bytes())
        self.assertEqual((out / task['images'][1]['path']).read_bytes(), study.read_bytes())
        self.assertEqual([row['binding']['reference_id'] for row in task['images'][0]['application_bindings']],
                         ['shell', 'ring'])
        self.assertEqual([row['binding']['attachment_number'] for row in task['images'][0]['application_bindings']],
                         [1, 1])
        ring = next(row for row in task['reference_bindings'] if row['binding']['reference_id'] == 'ring')
        self.assertEqual(ring['binding']['reference_id'], 'ring')
        self.assertEqual([span['field'] for span in ring['consumed_spans']['prompt']], ['attachment_number'])
        shell = task['images'][0]['application_bindings'][0]
        self.assertEqual(shell['binding']['controls'], ['upper panel, observer shell geometry'])
        self.assertEqual(shell['binding']['source']['sha256'], task['images'][0]['sha256'])
        self.assertEqual(shell['binding_sha256'], c.content_id(shell['binding']))
        span = next(row for row in shell['consumed_spans']['prompt'] if row['field'] == 'controls')
        self.assertEqual(span['binding_sha256'], shell['binding_sha256'])
        self.assertEqual(prompt[span['source_range']['start']:span['source_range']['end']],
                         '{{reference:shell:controls|the jointed shell from the upper panel}}')
        self.assertEqual(task['prompt'][span['target_range']['start']:span['target_range']['end']], span['text'])
        self.assertIn('direct prose or native fields', task['binding_consumption'])
        initial_text = task['prompt']

        command('context', work_file, '--application-scope', 'shell=upper panel, revised observer joint')
        changed_report = command('input', work_file, '--out-dir', out, '--for-rendition')
        changed = json.loads(Path(changed_report['rendition_task']).read_bytes())
        updated_shell = changed['images'][0]['application_bindings'][0]
        self.assertNotEqual(updated_shell['binding_sha256'], shell['binding_sha256'])
        self.assertEqual(updated_shell['consumed_spans']['prompt'][-1]['binding_sha256'],
                         updated_shell['binding_sha256'])
        self.assertEqual(changed['prompt'], initial_text)
        self.assertEqual(changed['images'][0]['application_bindings'][1]['binding_sha256'], ring['binding_sha256'])

        reordered_file = self.root / 'ordered-images.json'
        reordered_file.write_bytes(c.encoded([study_row, board_row]))
        command('edit', work_file, '--pointer', '/model_input/images', '--value-file', reordered_file)
        reordered_report = command('input', work_file, '--out-dir', out, '--for-rendition')
        reordered = json.loads(Path(reordered_report['rendition_task']).read_bytes())
        self.assertEqual([image['id'] for image in reordered['images']], ['study-image', 'board-image'])
        self.assertEqual([row['binding']['attachment_number'] for row in reordered['images'][1]['application_bindings']],
                         [2, 2])
        self.assertIn('Use image 2', reordered['prompt'])
        self.assertIn('For image 1', reordered['prompt'])
        self.assertEqual(reordered['negative'], 'Avoid the frame around image 1.\n')
        self.assertEqual(reordered['authored_parameters'], selected['parameters'])

        final_authored = prompt.replace('also has the ring',
            'also has {{reference:ring:controls|the inset copper ring}}')
        authored_file = self.root / 'completed-prompt.txt'
        authored_file.write_bytes(final_authored.encode())
        command('edit', work_file, '--pointer', '/prompt', '--text-file', authored_file)
        handoff = command('input', work_file, '--out-dir', out, '--for-rendition')
        final_task = json.loads(Path(handoff['rendition_task']).read_bytes())
        ring_traces = next(row for row in final_task['reference_bindings']
                           if row['binding']['reference_id'] == 'ring')['consumed_spans']['prompt']
        self.assertEqual([span['field'] for span in ring_traces], ['attachment_number', 'controls'])
        continued = command('input', work_file, '--out-dir', out)
        self.assertEqual(continued['prompt'], final_task['prompt'])
        self.assertFalse((out / 'rendition-task.json').exists())
        self.assertTrue(any((out / 'assemblies').glob('*.json')))
        command('input', work_file, '--out-dir', out, '--for-rendition')
        self.assertTrue((out / 'rendition-task.json').is_file())
        complete = command('input', work_file, '--out-dir', out, '--complete')
        self.assertFalse((out / 'rendition-task.json').exists())
        exported = self.root / 'exported.txt'
        command('export', work_file, '--out', exported)
        self.assertEqual(complete['prompt'].encode(), exported.read_bytes())
        self.assertEqual(final_task['prompt'].encode(), exported.read_bytes())
        self.assertEqual(Path(complete['prompt_file']).read_bytes(), exported.read_bytes())
        self.assertEqual(json.loads(work_file.read_bytes())['content']['prompt'], final_authored)
        self.assertEqual(final_task['negative'], complete['negative'])
        self.assertEqual(final_task['request_fields']['input']['text'], complete['prompt'])

    def test_scoped_binding_rejects_bad_ownership_and_ambiguous_names(self):
        actual = candidate(sources={'board': source(image_bytes('blue')),
                                    'other': source(image_bytes('green'))},
                           selection={'mode': 'reference-guided', 'images': []})
        actual['basis'] = work.revise_basis(actual['basis'], applications={
            'first': {'source': 'board', 'pointer': '', 'scope': 'first panel, form'},
            'second': {'source': 'board', 'pointer': '', 'scope': 'second panel, color'},
            'missing-scope': {'source': 'board', 'pointer': ''},
            'other-use': {'source': 'other', 'pointer': '', 'scope': 'lighting'},
        })
        valid = [{'source': 'board', 'id': 'board-image', 'applications': ['first', 'second']},
                 {'source': 'other', 'id': 'other-image', 'applications': ['other-use']}]
        bindings = inputs.reference_bindings(actual['basis'], valid)
        self.assertEqual([row['reference_id'] for row in bindings],
                         ['board-image', 'first', 'second', 'other-image', 'other-use'])
        self.assertEqual([row['attachment_number'] for row in bindings], [1, 1, 1, 2, 2])
        examples = [
            ([{'source': 'board', 'applications': ['absent']}], 'absent from basis.applications'),
            ([{'source': 'board', 'applications': ['other-use']}], 'different acquired source'),
            ([{'source': 'board', 'applications': ['missing-scope']}], 'requires its authored nonempty scope'),
            ([{'source': 'board', 'id': 'a', 'applications': ['first']},
              {'source': 'board', 'id': 'b', 'applications': ['first']}], 'more than one physical attachment'),
            ([{'source': 'board', 'id': 'board-image', 'applications': ['first']},
              {'source': 'other', 'id': 'first', 'applications': ['other-use']}], 'collides with another physical'),
            ([{'source': 'board', 'id': 'a', 'applications': ['first', 'first']}], 'application id repeats'),
        ]
        for rows, message in examples:
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, message):
                inputs.reference_bindings(actual['basis'], rows)
        # The actual input command must reject these same conflicts, not only
        # the pure helper used by reading-scope derivation.
        invalid_file = self.root / 'invalid-work.json'
        script = Path(__file__).with_name('authoring_work.py')
        for rows, message in (examples[0], examples[1], examples[4]):
            invalid = work.edit_value(actual, '/model_input/images', rows)
            invalid_file.write_bytes(c.encoded(invalid))
            result = cli(self.root, [sys.executable, script, 'input', invalid_file,
                                     '--out-dir', self.root / 'invalid-output', '--for-rendition'])
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(message, json.dumps(json.loads(result.stdout)))
        self.assertFalse((self.root / 'invalid-output').exists())
        with self.assertRaisesRegex(ValueError, 'wording markers ambiguous'):
            inputs.reference_bindings(actual['basis'], [
                {'source': 'board', 'id': 'a', 'applications': []},
                {'source': 'other', 'id': 'a:controls|words', 'applications': []}])
        # A natural application ID matching its own physical ID is one use,
        # retaining both existing location markers and scoped wording markers.
        basis = work.revise_basis(actual['basis'], applications={
            'board': {'source': 'board', 'pointer': '', 'scope': 'panel, observer form'}})
        same = inputs.reference_bindings(basis, [{'source': 'board', 'applications': ['board']}])
        self.assertEqual(len(same), 1)
        from model_rendition import resolve_reference_text
        text = '{{reference:board:attachment_number}} {{reference:board:controls|hinged form}}'
        self.assertEqual(resolve_reference_text(text, same)['text'], '1 hinged form')

    def test_direct_scope_marker_records_the_exact_consumed_binding(self):
        actual = work.begin_work(operation='compose', request='Use this study.',
            sources={'board': source(image_bytes())},
            applications={'shape': {'source': 'board', 'pointer': '', 'scope': 'upper panel, observer form'}},
            content={'prompt': '{{reference:shape:controls}}',
                     'model_input': {'images': [{'source': 'board', 'applications': ['shape']}]}})
        view = inputs.resolve_input(actual)
        binding = view['images'][0]['application_bindings'][0]
        trace = view['reference_text']['prompt']['trace'][0]
        self.assertEqual(view['prompt'], 'upper panel, observer form')
        self.assertEqual(trace['binding_sha256'], c.content_id(binding['binding']))
        self.assertEqual(binding['consumed_spans']['prompt'], [trace])

    def test_verbatim_scope_use_follows_marker_form_across_edits_and_channels(self):
        actual = work.begin_work(operation='compose', request='Keep the coat and the literal badge.',
            sources={'board': source(image_bytes())},
            applications={'coat': {'source': 'board', 'pointer': '', 'scope': 'Mira, wardrobe record'}},
            content={'prompt': 'Image {{reference:coat:attachment_number}}. {{reference:coat:controls}}.',
                     'negative': 'Avoid {{reference:coat:controls|Mira, wardrobe record}}.',
                     'model_input': {'images': [{'source': 'board', 'applications': ['coat']}]}})
        context = inputs.writing_context(inputs.resolve_input(actual))
        occurrence, = context['verbatim_scope_uses']
        self.assertEqual(occurrence['channel'], 'prompt')
        span = occurrence['target_range']
        self.assertEqual(context['current_text']['prompt'][span['start']:span['end']], 'Mira, wardrobe record')
        revised = work.edit_value(actual, '/prompt',
            'Use {{reference:coat:controls|the green coat}} in Image {{reference:coat:attachment_number}}. '
            'Print "Mira" on the badge.')
        revised = work.edit_value(revised, '/negative', '{{reference:coat:controls}}')
        context = inputs.writing_context(inputs.resolve_input(revised))
        self.assertEqual(context['current_text']['prompt'], 'Use the green coat in Image 1. Print "Mira" on the badge.')
        occurrence, = context['verbatim_scope_uses']
        self.assertEqual((occurrence['channel'], occurrence['text']), ('negative', 'Mira, wardrobe record'))
        self.assertEqual(revised['basis']['applications']['coat']['scope'], 'Mira, wardrobe record')

    def test_tag_grammar_and_native_values_remain_author_owned(self):
        prompt = 'hinged shell, (pivot ring:1.2), open field\r\n'
        negative = '(detached ring:1.1), rough border\n'
        actual = work.begin_work(operation='compose', request='Emphasize the pivot ring and use 24 steps.',
            content={'model_record': {'id': 'partial-tag-target', 'prompt_dialect': 'synthetic-tags',
                       'prompt_input': prompt_input('tag-based', vocabularies=('synthetic-tags',))},
                     'weighting': 'sdEmbeds', 'prompt': prompt, 'negative': negative,
                     'model_input': {'parameters': {'steps': 24}}})
        view = inputs.materialize_input(actual, self.root / 'tag-input', for_rendition=True)
        task = inputs.rendition_task(view, work_path=self.root / 'work.json', out_dir=self.root / 'tag-input')
        self.assertEqual(task['prompt'], prompt)
        self.assertEqual(task['negative'], negative)
        self.assertEqual(task['weighting'], 'sdEmbeds')
        self.assertEqual(task['authored_parameters'], {'steps': 24})
        self.assertEqual(actual['content']['prompt'], prompt)

    def test_rendition_handoff_requires_scopes_only_for_selected_images(self):
        image = source(image_bytes())
        actual = work.begin_work(operation='compose', request='Make an image.',
            sources={'board': image},
            content={'model_record': {'id': 'uncataloged-target'}, 'model_input': {
                'images': [{'source': 'board'}], 'parameters': {'custom': {'scale': 0.4}},
                'count': 2, 'seed': 42}})
        # Ordinary partial input still supports physical attachments without scopes.
        view = inputs.materialize_input(actual, self.root / 'ordinary')
        self.assertEqual(view['images'][0]['id'], 'board')
        with self.assertRaisesRegex(ValueError, 'requires scoped applications'):
            inputs.materialize_input(actual, self.root / 'handoff', for_rendition=True)
        self.assertFalse((self.root / 'handoff').exists())
        actual['basis'] = work.revise_basis(actual['basis'], applications={
            'board': {'source': 'board', 'pointer': '', 'scope': 'panel, shape'}})
        actual['content']['model_input']['images'][0]['applications'] = ['board']
        view = inputs.materialize_input(actual, self.root / 'handoff', for_rendition=True)
        task = inputs.rendition_task(view, work_path=self.root / 'work.json', out_dir=self.root / 'handoff')
        self.assertEqual(task['authored_parameters'], {'custom': {'scale': 0.4}})
        self.assertEqual((task['count'], task['seed']), (2, 42))
        self.assertIsNone(task['request_fields'])
        self.assertEqual(task['reference_bindings'][0]['binding']['reference_id'], 'board')
        self.assertEqual(task['reference_bindings'][0]['consumed_spans']['prompt'], [])
        self.assertEqual(task['writing_context']['native_fields'], [])
        self.assertEqual(task['prompt'], '')
        self.assertTrue(any(row['path'] == '/content/model_input' for row in task['unresolved']))
        actual['content'].pop('model_record')
        actual['content']['model_input']['images'] = []
        work_file = self.root / 'work.json'
        work_file.write_bytes(c.encoded(actual))
        result = cli(self.root, [sys.executable, Path(__file__).with_name('authoring_work.py'),
                                 'input', work_file, '--out-dir', self.root / 'no-images', '--for-rendition'])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        fallback = json.loads(Path(json.loads(result.stdout)['rendition_task']).read_bytes())
        self.assertEqual(fallback['images'], [])
        self.assertEqual(fallback['reference_bindings'], [])
        self.assertEqual(fallback['writing_context']['source_context'][0]['id'], 'board')
        self.assertEqual(fallback['writing_context']['source_context'][0]['attached_as'], [])
        self.assertEqual(fallback['writing_context']['source_context'][0]['applications_without_image_assignment'][0]['scope'],
                         'panel, shape')
        self.assertEqual(fallback['authored_parameters'], {'custom': {'scale': 0.4}})
        self.assertTrue(any(row['path'] == '/content/model' for row in fallback['unresolved']))

    def test_writing_context_keeps_unbound_required_use_of_an_attached_source(self):
        actual = candidate(content={'prompt': 'Use image 1 for the shell.'},
            sources={'board': source(image_bytes())},
            selection={'mode': 'reference-guided', 'parameters': {'width': 1024, 'height': 1536},
                       'images': [{'source': 'board', 'applications': ['shell']}]})
        actual['basis'] = work.revise_basis(actual['basis'], applications={
            'shell': {'source': 'board', 'pointer': '', 'scope': 'Upper panel, shell design.'},
            'story': {'source': 'board', 'pointer': '', 'scope': 'Lower panel, required location and action.'}},
            subjects={'observer': ['shell']}, requirements=['story'])
        before = copy.deepcopy(actual)
        view = inputs.materialize_input(actual, self.root / 'partial-use', for_rendition=True)
        context = inputs.writing_context(view)
        self.assertEqual([row['id'] for row in context['selected_images'][0]['applications']], ['shell'])
        extra = context['source_context'][0]
        self.assertEqual(extra['id'], 'board')
        self.assertEqual(extra['attached_as'], [1])
        self.assertEqual(extra['applications_without_image_assignment'], [{
            'id': 'story', 'pointer': '', 'scope': 'Lower panel, required location and action.',
            'subjects': [], 'required': True}])
        self.assertEqual((self.root / 'partial-use' / extra['path']).read_bytes(), image_bytes())
        self.assertEqual(actual, before)

    def test_repeated_source_uses_distinct_ids_and_duplicate_ids_are_rejected(self):
        text = 'Image {{reference:early:attachment_number}} then image {{reference:late:attachment_number}}.'
        rows = [{'source': 'sheet', 'id': 'early'}, {'source': 'sheet', 'id': 'late'}]
        actual = candidate(content={'prompt': text}, sources={'sheet': source(image_bytes())},
                           selection={'mode': 'reference-guided', 'images': rows})
        view = inputs.resolve_input(actual)
        self.assertEqual(view['prompt'], 'Image 1 then image 2.')
        self.assertEqual([row['source'] for row in view['images']], ['sheet', 'sheet'])
        swapped = inputs.resolve_input(work.edit_value(actual, '/model_input/images', rows[::-1]))
        self.assertEqual(swapped['prompt'], 'Image 2 then image 1.')
        for duplicates in ([{'source': 'sheet'}, {'source': 'sheet'}],
                           [{'source': 'sheet', 'id': 'same'}, {'source': 'sheet', 'id': 'same'}]):
            with self.subTest(duplicates=duplicates), self.assertRaisesRegex(ValueError, 'image use id repeats'):
                inputs.resolve_input(work.edit_value(actual, '/model_input/images', duplicates))

    def test_bad_or_unselected_reference_markers_fail_before_delivery(self):
        actual = candidate(content={'prompt': 'The observer turns.'}, sources={'sheet': source(image_bytes())},
                           selection={'mode': 'reference-guided', 'images': [{'source': 'sheet'}]})
        examples = [('{{reference:other:attachment_number}}', 'unselected use'),
                    ('{{reference:sheet:attachment_number', 'incomplete or unresolved'),
                    ('{{reference:sheet:unknown}}', 'supported field'),
                    ('{{reference:sheet:controls}}', 'unavailable delivery location')]
        for text, message in examples:
            for channel in ('prompt', 'negative'):
                with self.subTest(text=text, channel=channel), self.assertRaisesRegex(ValueError, message):
                    changed = work.edit_value(actual, '/' + channel, text,
                                              operation='add' if channel == 'negative' else 'replace')
                    inputs.resolve_input(changed)
        no_selection = work.edit_value(actual, '/model_input/images', [])
        no_selection = work.edit_value(no_selection, '/prompt', '{{reference:sheet:attachment_number}}')
        with self.assertRaisesRegex(ValueError, 'unselected use'):
            inputs.resolve_input(no_selection)

    def test_unselected_author_source_does_not_change_exact_model_facing_text(self):
        prompt = '  A hand-painted frame, built from the author\'s own study.\r\n'
        negative = ' keep this exact punctuation;  '
        actual = candidate(content={'prompt': prompt, 'negative': negative},
            sources={'private-study': source(image_bytes())})
        view = inputs.resolve_input(actual, require_prompt=True)
        self.assertEqual(view['images'], [])
        self.assertEqual(view['request_fields']['input'], {'text': prompt, 'negative': negative})
        self.assertEqual(view['reference_text']['prompt']['trace'], [])
        self.assertEqual(view['reference_text']['negative']['trace'], [])
        self.assertIn('private-study', view['sources'])

    def test_target_syntax_and_render_intent_check_resolved_text(self):
        import build_prompt_artifacts
        import prompt_vocabulary_selection
        from production_diagnostics import ProductionError
        selected = model()
        mode = selected['offerings'][0]['execution_profile']['modes']['reference-guided']
        mode['controls']['controls.parser'] = control('optional', schema={'enum': ['weighted']})
        mode['prompt_syntax'] = {'default': 'literal', 'control': {
            'field': ['controls', 'parser'], 'values': [{'value': 'weighted', 'syntax': 'sdEmbeds'}]}}
        intent = {'artifact_type': 'render-intent', 'execution_mode': 'reference-guided',
                  'preset': None, 'axes': {'linework': 'A selected contour treatment.'},
                  'presentation': 'One study.', 'selection': {'chosen_by': 'agent', 'reason': 'Chosen treatment.'},
                  'prompt_expression': '(hinge:1)', 'regional_overrides': []}
        actual = candidate(content={'model_record': selected,
                                    'prompt': '(hinge:{{reference:sheet:attachment_number}}), observer'},
            sources={'sheet': source(image_bytes())}, selection={'render_intent': intent,
                'images': [{'source': 'sheet'}], 'parameters': {'controls': {'parser': 'weighted'}}})
        with patch.object(prompt_vocabulary_selection, 'require_for_model',
                          wraps=prompt_vocabulary_selection.require_for_model) as vocabulary:
            inspection = build_prompt_artifacts.inspect_content(actual['content'], generation=False,
                                                                require_semantics=False, work=actual)
        self.assertEqual(vocabulary.call_args.kwargs['prompt'], '(hinge:1), observer')
        self.assertEqual(inspection['model_input']['prompt'], '(hinge:1), observer')
        self.assertEqual(inspection['target']['weighting'], 'sdEmbeds')
        bad = work.edit_value(actual, '/prompt', '(hinge:{{reference:sheet:attachment_number}}')
        bad = work.edit_value(bad, '/model_input/render_intent', {'artifact_type': 'render-intent',
                              'execution_mode': 'reference-guided'})
        with self.assertRaises(ProductionError) as error:
            build_prompt_artifacts.inspect_content(bad['content'], generation=False,
                                                  require_semantics=False, work=bad)
        self.assertIn('unclosed group', str(error.exception.diagnostic.details['prompt_check']))

    def test_acquired_source_integrity_and_actual_image_type_are_checked(self):
        actual = candidate(sources={'one': source(image_bytes())},
                           selection={'mode': 'reference-guided', 'images': [{'source': 'one'}]})
        actual['basis']['sources']['one']['data'] = 'AA=='
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            inputs.resolve_input(actual)
        actual['basis']['sources']['one'] = source(b'not an image')
        with self.assertRaisesRegex(ValueError, 'do not decode as an image'):
            inputs.resolve_input(actual)
        actual['basis']['sources']['one'] = source(image_bytes(), '/wrong-extension.jpeg')
        self.assertEqual(inputs.resolve_input(actual)['images'][0]['media_type'], 'image/png')

    def test_svg_source_is_materialized_without_changing_its_bytes(self):
        raw = '<svg xmlns="http://www.w3.org/2000/svg" width="7" height="5"><path d="M0 0 L7 5"/></svg>\n'
        actual = candidate(sources={'diagram': work.acquire_source(raw, origin={'path': '/diagram.svg'})},
                           selection={'mode': 'reference-guided', 'images': [{'source': 'diagram'}]})
        view = inputs.materialize_input(actual, self.root / 'input')
        self.assertEqual(view['images'][0]['media_type'], 'image/svg+xml')
        self.assertEqual((self.root / 'input' / view['images'][0]['path']).read_bytes(), raw.encode())

    def test_unknown_target_preserves_real_input_without_fabricated_native_mapping(self):
        actual = work.begin_work(operation='compose', request='Explore an articulated observer.',
            sources={'study': source(image_bytes())}, content={'prompt': 'The observer turns.',
                'model_input': {'parameters': {'unmeasured': {'data': [1, None, False]}},
                                'images': [{'source': 'study'}]}})
        with patch('catalog_retrieval.runtime.load_pack_catalog', side_effect=AssertionError('No target lookup')):
            view = inputs.resolve_input(actual, require_prompt=True)
        self.assertIsNone(view['target']['model_id'])
        self.assertIsNone(view['target']['model_identifier'])
        self.assertIsNone(view['request_fields'])
        self.assertIsNone(view['parameters'])
        self.assertEqual(view['authored_parameters'], actual['content']['model_input']['parameters'])
        self.assertEqual(view['images'][0]['source'], 'study')
        self.assertEqual(view['target']['prompt_input']['mode'], 'unresolved')
        text_only = work.begin_work(operation='compose', request='Write a prompt.', content={'prompt': 'The observer turns.'})
        self.assertIsNone(inputs.resolve_input(text_only)['request_fields'])

    def test_partial_external_record_and_missing_offering_profile_remain_unresolved(self):
        actual = candidate(content={'model_record': {'id': 'uncataloged-target'}, 'prompt': 'The observer turns.'})
        with patch('catalog_retrieval.runtime.load_pack_catalog', side_effect=AssertionError('Do not replace external evidence')):
            view = inputs.resolve_input(actual)
        self.assertEqual(view['target']['model_id'], 'uncataloged-target')
        self.assertIsNone(view['request_fields'])
        selected = model()
        selected['offerings'][0].pop('execution_profile')
        view = inputs.resolve_input(candidate(content={'model_record': selected}))
        self.assertIsNone(view['target']['execution_profile'])
        self.assertIsNotNone(view['target']['model_record']['execution_profile'])
        selected['offerings'][0]['execution_profile'] = {'id': 'malformed'}
        with self.assertRaisesRegex(ValueError, 'expected exactly'):
            inputs.resolve_input(candidate(content={'model_record': selected}))

    def test_malformed_external_mapping_does_not_invent_native_keys(self):
        for field, value in [('request_keys', {'prompt': 'input.text'}),
                             ('request_keys', {'prompt': []}), ('constraints', None), ('constraints', [])]:
            selected = model()
            selected['offerings'][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, 'offerings/0/' + field):
                inputs.resolve_input(candidate(content={'model_record': selected, 'prompt': 'The observer turns.'}))

    def test_rendering_intent_is_checked_without_prose_then_bound_to_actual_prompt(self):
        intent = {'artifact_type': 'render-intent', 'execution_mode': 'text-to-image',
            'preset': None, 'axes': {'linework': 'One explicitly chosen contour treatment.'},
            'presentation': 'One synthetic study.', 'selection': {'chosen_by': 'agent', 'reason': 'Selected fixture treatment.'},
            'prompt_expression': 'flat articulated planes', 'regional_overrides': []}
        actual = candidate(selection={'render_intent': intent, 'parameters': {'width': 1024, 'height': 1536}})
        early = inputs.resolve_input(actual)
        self.assertEqual(early['render_intent'], intent)
        self.assertEqual(early['mode_source'], 'render-intent')
        actual = work.edit_value(actual, '/prompt', 'The observer reaches.', operation='add')
        with self.assertRaisesRegex(ValueError, 'expression is absent'):
            inputs.resolve_input(actual, require_prompt=True)
        actual = work.edit_value(actual, '/prompt', 'The observer reaches in flat articulated planes.')
        final = inputs.resolve_input(actual, require_prompt=True)
        self.assertEqual(final['parameters'], early['parameters'])
        self.assertEqual(final['request_fields']['input']['text'], actual['content']['prompt'])
        actual = work.edit_value(actual, '/model_input/mode', 'reference-guided', operation='add')
        with self.assertRaisesRegex(ValueError, 'differs from.*render_intent'):
            inputs.resolve_input(actual)

    def test_policy_resolution_uses_actual_request_and_selected_rendering_intent(self):
        from production_diagnostics import ProductionError
        from test_model_authoring_policy import selection as policy_selection
        from production_case_fixtures import synthetic_model
        chosen = policy_selection()
        record = synthetic_model(dialect='synthetic-tags', vocabularies=('synthetic-tags',))
        record['authoring_policy'] = chosen['policy']['id']
        record['recommended_positive_prompt'] = 'masterpiece'
        record['recommendation_merge_mode'] = 'tag-list'
        offering = record['offerings'][0]
        offering['parameter_keys'] = {'guidance': 'CFGScale', 'steps': 'steps'}
        offering['request_keys'].update(width=['width'], height=['height'])
        target = {'requested_model': record['id'], 'requested_service': None,
            'model_id': record['id'], 'service': offering['service'], 'model_identifier': offering['model_identifier'],
            'model_record': record, 'offering': offering, 'execution_profile': offering['execution_profile'],
            'parameter_schema': None, 'prompt_input': record['prompt_input'], 'source': {'kind': 'synthetic-test-owner'}}
        owner = SimpleNamespace(using=lambda **kwargs: nullcontext())
        quote = 'Use 1024 by 1536 pixels.'
        intent = {'artifact_type': 'render-intent', 'execution_mode': 'text-to-image', 'rating': 'general',
                  'resolution_request': {'quote': quote, 'width': 1024, 'height': 1536}}
        actual = candidate(request='Show the observer. ' + quote, content={'model_record': record},
                           selection={'render_intent': intent, 'parameters': {}})
        with patch.object(inputs, '_target', return_value=(target, owner)), \
                patch('model_authoring_policy.resolve', return_value=chosen):
            early = inputs.resolve_input(actual)
            self.assertEqual(early['parameters'], {'width': 1024, 'height': 1536, 'CFGScale': 6, 'steps': 30})
            self.assertEqual(early['authoring_policy']['request'], {
                'path': '#/basis/request', 'sha256': actual['basis']['request_sha256'], 'text': actual['basis']['request']})
            actual = work.edit_value(actual, '/prompt', 'hinged observer', operation='add')
            final = inputs.resolve_input(actual, require_prompt=True)
            self.assertEqual(final['parameters'], early['parameters'])
            self.assertEqual(final['prompt'], 'masterpiece, general, hinged observer')
            self.assertEqual(final['request_fields']['prompt'], 'masterpiece, general, hinged observer')
            self.assertEqual(actual['content']['prompt'], 'hinged observer')
            changed = work.edit_value(actual, '/model_input/parameters', {'width': 768, 'height': 1024})
            with self.assertRaisesRegex(ValueError, 'exact requested dimensions'):
                inputs.resolve_input(changed)
            changed = copy.deepcopy(actual)
            changed['basis'] = work.revise_basis(actual['basis'], request='An actual request without a size instruction.')
            with self.assertRaisesRegex(ValueError, 'literal instruction'):
                inputs.resolve_input(changed)
            changed = work.edit_value(actual, '/model_input/render_intent/rating', operation='remove')
            with self.assertRaisesRegex(ProductionError, 'rating requires one value'):
                inputs.resolve_input(changed)

    def test_missing_package_choice_does_not_hide_native_parser_selection(self):
        selected = model()
        mode = selected['offerings'][0]['execution_profile']['modes']['text-to-image']
        mode['controls']['quality'] = control('required', schema={'enum': ['a', 'b']})
        mode['controls']['controls.parser'] = control('optional', schema={'enum': ['weighted']})
        mode['prompt_syntax'] = {'default': 'literal', 'control': {
            'field': ['controls', 'parser'], 'values': [{'value': 'weighted', 'syntax': 'sdEmbeds'}]}}
        actual = candidate(content={'model_record': selected}, selection={'parameters': {'controls': {'parser': 'weighted'}}})
        self.assertEqual(inputs.resolve_input(actual)['weighting'], 'sdEmbeds')
        actual = work.edit_value(actual, '/weighting', 'literal', operation='add')
        with self.assertRaisesRegex(ValueError, 'differs from.*sdEmbeds'):
            inputs.resolve_input(actual)

    def test_retargeted_cli_input_removes_superseded_request_fields(self):
        actual = candidate(content={'prompt': 'The observer opens its hinge.'})
        work_file = self.root / 'work.json'
        output = self.root / 'input'
        script = Path(__file__).with_name('authoring_work.py')

        def command(*args):
            result = cli(self.root, [sys.executable, script, *args])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        for target in ('partial', 'unknown'):
            with self.subTest(target=target):
                work_file.write_bytes(c.encoded(actual))
                first = command('input', work_file, '--out-dir', output)
                fields = output / 'request-fields.json'
                self.assertIsNotNone(first['request_fields'])
                self.assertEqual(json.loads(fields.read_text(encoding='utf-8')), first['request_fields'])
                if target == 'partial':
                    record = self.root / 'partial.json'
                    record.write_bytes(c.encoded({'id': 'uncataloged-interface'}))
                    command('edit', work_file, '--pointer', '/model_record', '--value-file', record)
                else:
                    command('edit', work_file, '--pointer', '/model_record', '--operation', 'remove')
                before = work_file.read_bytes()
                current = command('input', work_file, '--out-dir', output)
                view = json.loads((output / 'input-view.json').read_text(encoding='utf-8'))
                self.assertIsNone(current['request_fields'])
                self.assertIsNone(view['request_fields'])
                self.assertFalse(fields.exists())
                self.assertEqual(view['prompt'], actual['content']['prompt'])
                self.assertEqual(view['authored_parameters'], actual['content']['model_input']['parameters'])
                self.assertEqual(work_file.read_bytes(), before)

    def test_selected_native_weighting_checks_all_completed_delivery_boundaries(self):
        import build_prompt_artifacts
        from production_diagnostics import ProductionError

        selected = model()
        mode = selected['offerings'][0]['execution_profile']['modes']['text-to-image']
        mode['controls']['controls.parser'] = control('optional', schema={'enum': ['weighted']})
        mode['prompt_syntax'] = {'default': 'literal', 'control': {
            'field': ['controls', 'parser'], 'values': [{'value': 'weighted', 'syntax': 'sdEmbeds'}]}}
        actual = completed(candidate(content={'model_record': selected, 'prompt': '(hinge:1.2), observer'},
                                     selection={'parameters': {'controls': {'parser': 'weighted'}}}))
        self.assertNotIn('weighting', actual['content'])
        inspected = build_prompt_artifacts.inspect_content(actual['content'], generation=False,
                                                            require_semantics=False, work=actual)
        self.assertEqual(inspected['target']['weighting'], 'sdEmbeds')
        self.assertEqual(inspected['model_input']['weighting'], 'sdEmbeds')

        work_file = self.root / 'work.json'
        work_file.write_bytes(c.encoded(actual))
        script = Path(__file__).with_name('authoring_work.py')
        package_script = Path(__file__).with_name('build_prompt_artifacts.py')
        output = self.root / 'input'
        prompt = self.root / 'complete.txt'
        package = self.root / 'package'

        def command(program, *args, ok=True):
            result = cli(self.root, [sys.executable, program, *args])
            self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
            return json.loads(result.stdout)

        complete = command(script, 'input', work_file, '--out-dir', output, '--complete')
        exported = command(script, 'export', work_file, '--out', prompt)
        published = command(package_script, '--work', work_file, '--out-dir', package)
        self.assertEqual(complete['text_contract']['state'], 'model-input-checked')
        self.assertEqual(exported['target']['weighting'], 'sdEmbeds')
        self.assertEqual(published['manifest']['target']['weighting'], 'sdEmbeds')
        self.assertEqual(prompt.read_bytes(), actual['content']['prompt'].encode('utf-8'))
        self.assertEqual(json.loads((output / 'input-view.json').read_text(encoding='utf-8'))['weighting'], 'sdEmbeds')

        saved_input = {path.relative_to(output): path.read_bytes() for path in output.rglob('*') if path.is_file()}
        saved_package = {path.relative_to(package): path.read_bytes() for path in package.rglob('*') if path.is_file()}
        bad = work.edit_value(actual, '/prompt', '(hinge')
        work_file.write_bytes(c.encoded(bad))
        with self.assertRaises(ProductionError) as error:
            build_prompt_artifacts.inspect_content(bad['content'], generation=False, require_semantics=False, work=bad)
        self.assertIn('unclosed group', str(error.exception.diagnostic.details['prompt_check']))
        for program, args in [
                (script, ('input', work_file, '--out-dir', output, '--complete')),
                (script, ('input', work_file, '--out-dir', self.root / 'rejected-input', '--complete')),
                (script, ('export', work_file, '--out', prompt)),
                (package_script, ('--work', work_file, '--out-dir', package, '--overwrite'))]:
            with self.subTest(program=program.name, args=args):
                rejected = command(program, *args, ok=False)
                self.assertIn('unclosed group', json.dumps(rejected))
        self.assertFalse((self.root / 'rejected-input').exists())
        self.assertEqual({path.relative_to(output): path.read_bytes() for path in output.rglob('*') if path.is_file()}, saved_input)
        self.assertEqual({path.relative_to(package): path.read_bytes() for path in package.rglob('*') if path.is_file()}, saved_package)
        self.assertEqual(prompt.read_bytes(), actual['content']['prompt'].encode('utf-8'))

    def test_ambiguous_image_mode_requires_an_authored_choice(self):
        actual = candidate(sources={'study': source(image_bytes())},
                           selection={'images': [{'source': 'study'}]})
        view = inputs.resolve_input(actual)
        self.assertIsNone(view['mode'])
        self.assertIsNone(view['request_fields'])
        problem = next(row for row in view['unresolved'] if row['path'] == '/content/model_input/mode')
        self.assertEqual(problem['compatible'], ['image-to-image', 'instruction-edit', 'reference-guided'])
        selected = work.edit_value(actual, '/model_input/mode', 'image-to-image', operation='add')
        self.assertEqual(inputs.resolve_input(selected)['images'][0]['request_field'], ['input', 'source'])

    def test_native_values_count_seed_and_combined_mode_bounds_are_enforced(self):
        cases = [({'parameters': {'unknown': 1}}, 'undeclared'),
                 ({'parameters': {'width': 15}}, 'minimum'),
                 ({'parameters': {'width': True}}, 'integer'),
                 ({'parameters': {'numberResults': 1}}, 'dispatcher'),
                 ({'count': 0}, 'count'), ({'count': True}, 'integer'),
                 ({'count': 4}, 'max_outputs'), ({'seed': 0}, 'backend-managed')]
        for selection, message in cases:
            with self.subTest(selection=selection), self.assertRaisesRegex(ValueError, message):
                inputs.resolve_input(candidate(selection=selection))
        selected = model()
        selected['offerings'][0]['execution_profile']['modes']['text-to-image']['parameter_schema'] = {
            'type': 'object', 'properties': {'width': {'const': 1024}, 'height': {'const': 1536}},
            'required': ['width', 'height']}
        inputs.resolve_input(candidate(content={'model_record': selected}))
        with self.assertRaisesRegex(ValueError, 'combined mode parameters'):
            inputs.resolve_input(candidate(content={'model_record': selected}, selection={'parameters': {'width': 1024, 'height': 1024}}))

    def test_required_seed_can_be_unresolved_without_hiding_invalid_count(self):
        selected = model()
        selected['offerings'][0]['execution_profile']['modes']['text-to-image']['controls']['seed'] = control(
            'required', binding='dispatch-seed', schema={'type': 'integer', 'minimum': 0, 'maximum': 255})
        actual = candidate(content={'model_record': selected})
        view = inputs.resolve_input(actual)
        self.assertTrue(any(row['path'] == '/content/model_input/seed' for row in view['unresolved']))
        self.assertNotIn('seed', view['request_fields'])
        selected['max_outputs'] = 10
        with self.assertRaisesRegex(ValueError, 'numberResults'):
            inputs.resolve_input(candidate(content={'model_record': selected}, selection={'count': 5}))
        actual = candidate(content={'model_record': selected}, selection={'seed': 0, 'count': 2})
        self.assertEqual(inputs.resolve_input(actual)['request_fields']['seed'], 0)
        with self.assertRaisesRegex(ValueError, 'maximum'):
            inputs.resolve_input(candidate(content={'model_record': selected}, selection={'seed': 256}))

    def test_unavailable_count_accepts_only_one_operation(self):
        selected = model()
        selected['offerings'][0]['execution_profile']['modes']['text-to-image']['controls']['numberResults'] = control(
            'not-applicable', binding='dispatch-count')
        self.assertNotIn('numberResults', inputs.resolve_input(candidate(content={'model_record': selected}))['request_fields'])
        with self.assertRaisesRegex(ValueError, 'only one operation'):
            inputs.resolve_input(candidate(content={'model_record': selected}, selection={'count': 2}))

    def test_unselected_required_control_is_reported_without_inventing_a_value(self):
        selected = model()
        selected['offerings'][0]['execution_profile']['modes']['text-to-image']['controls']['quality'] = control(
            'required', schema={'enum': ['a', 'b']})
        view = inputs.resolve_input(candidate(content={'model_record': selected}))
        self.assertIsNone(view['parameters'])
        self.assertIsNone(view['request_fields'])
        missing = next(row for row in view['unresolved'] if row['path'].endswith('/parameters/quality'))
        self.assertEqual(missing['expected'], {'enum': ['a', 'b']})
        self.assertNotIn('quality', view['authored_parameters'])

    def test_image_count_mode_and_media_type_contracts_are_enforced(self):
        actual = candidate(sources={'study': source(image_bytes())},
            selection={'mode': 'text-to-image', 'images': [{'source': 'study'}]})
        with self.assertRaisesRegex(ValueError, 'text-only mode'):
            inputs.resolve_input(actual)
        actual['content']['model_input']['mode'] = 'reference-guided'
        actual['content']['model_record']['reference_input_media_types'] = ['image/jpeg']
        with self.assertRaisesRegex(ValueError, 'not supported: image/png'):
            inputs.resolve_input(actual)
        actual['content']['model_record'] = model()
        actual['content']['model_input']['images'] = [
            {'source': 'study', 'id': 'copy-' + str(index)} for index in range(4)]
        with self.assertRaisesRegex(ValueError, 'reference_images.max=3'):
            inputs.resolve_input(actual)
        actual['content']['model_input']['images'] = actual['content']['model_input']['images'][:2]
        actual['content']['model_input']['mode'] = 'image-to-image'
        with self.assertRaisesRegex(ValueError, 'one image'):
            inputs.resolve_input(actual)

    def test_native_owner_collisions_cannot_silently_change_object_values(self):
        for key in ('settings', 'settings.prompt'):
            with self.subTest(prompt_key=key):
                selected = model()
                selected['offerings'][0]['request_keys']['prompt'] = [key]
                actual = candidate(content={'model_record': selected, 'prompt': 'The observer turns.'},
                                   selection={'parameters': {'settings': {'quality': 'a'}}})
                with self.assertRaisesRegex(ValueError, 'input owners overlap'):
                    inputs.resolve_input(actual)

    def test_missing_negative_channel_keeps_exact_authored_text_unresolved(self):
        selected = model()
        selected['offerings'][0]['request_keys'].pop('negative prompt')
        negative = 'The acquired exclusion remains.\r\n'
        view = inputs.resolve_input(candidate(content={'model_record': selected, 'negative': negative}))
        self.assertEqual(view['negative'], negative)
        self.assertNotIn('negative', view['request_fields']['input'])
        self.assertTrue(any(row['path'] == '/content/negative' for row in view['unresolved']))

    def test_amendment_and_target_change_recheck_native_controls_without_erasing_baseline(self):
        first = candidate(content={'prompt': 'The observer waits.'}, selection={'parameters': {'steps': 30}})
        amended = work.begin_work(operation='amend', request='Show the observer reaching.', baseline=first['content'])
        amended = work.replace_text(amended, '/prompt', 'waits', 'reaches')
        selected = model()
        selected['id'] = 'synthetic-alternate'
        selected['offerings'][0]['model_identifier'] = 'synthetic:alternate'
        selected['offerings'][0]['execution_profile']['modes']['text-to-image']['controls']['steps']['schema'] = {
            'type': 'integer', 'minimum': 10, 'maximum': 24}
        amended = work.edit_value(amended, '/model_record', selected)
        before = copy.deepcopy(amended)
        with self.assertRaisesRegex(ValueError, 'maximum'):
            inputs.resolve_input(amended)
        self.assertEqual(amended, before)
        amended = work.edit_value(amended, '/model_input/parameters/steps', 20)
        view = inputs.resolve_input(amended)
        self.assertEqual(view['request_fields']['engine'], 'synthetic:alternate')
        self.assertEqual(view['request_fields']['steps'], 20)
        self.assertEqual(view['request_fields']['input']['text'], 'The observer reaches.')
        self.assertEqual(view['baseline'], first['content'])
        self.assertTrue(any(row['pointer'] == '/prompt' for row in view['changes']))
        task = inputs.rendition_task(view, work_path=self.root / 'amend.json', out_dir=self.root / 'amend-input')
        self.assertEqual(task['writing_context']['baseline_role'], 'amendment')
        self.assertEqual(task['writing_context']['baseline'], first['content'])
        self.assertEqual(task['writing_context']['current_text']['prompt'], 'The observer reaches.')
        self.assertEqual(task['authoring_action'], work.rendition_action('amend'))

        composed = work.begin_work(operation='compose', request='Develop another observer scene.',
                                   baseline=first['content'], content=amended['content'])
        task = inputs.rendition_task(inputs.resolve_input(composed), work_path=self.root / 'compose.json',
                                    out_dir=self.root / 'compose-input')
        self.assertEqual(task['writing_context']['baseline_role'], 'comparison')
        self.assertEqual(task['writing_context']['baseline'], first['content'])
        self.assertEqual(task['writing_context']['current_text']['prompt'], 'The observer reaches.')
        self.assertEqual(task['authoring_action'], work.rendition_action('compose'))
        self.assertEqual(composed['content'], amended['content'])

    def test_returned_graphs_do_not_mutate_content_sources_or_model_evidence(self):
        actual = candidate(content={'prompt': 'The observer turns.'})
        before = copy.deepcopy(actual)
        view = inputs.resolve_input(actual)
        view['target']['model_record']['offerings'].clear()
        view['content']['model_input']['parameters']['width'] = 2048
        view['parameters']['width'] = 512
        self.assertEqual(actual, before)
        self.assertEqual(view['request_fields']['width'], 1024)

    def test_materialized_paths_survive_move_and_conflicting_bytes_are_not_reused(self):
        actual = candidate(sources={'../arbitrary/source': source(image_bytes())},
            selection={'mode': 'reference-guided', 'images': [{'source': '../arbitrary/source'}]})
        old = self.root / 'staging'
        view = inputs.materialize_input(actual, old)
        new = self.root / 'published'
        old.rename(new)
        self.assertEqual((new / view['images'][0]['path']).read_bytes(), image_bytes())
        self.assertNotIn(str(old), json.dumps(view))
        path = new / view['images'][0]['path']
        path.write_bytes(b'other bytes')
        with self.assertRaisesRegex(ValueError, 'contains different bytes'):
            inputs.materialize_input(actual, new)
        self.assertEqual(path.read_bytes(), b'other bytes')

    def test_materialization_retains_ordered_pre_and_post_prose_assemblies(self):
        actual = candidate(sources={'study': source(image_bytes())},
            selection={'mode': 'reference-guided', 'images': [{'source': 'study'}]})
        output = self.root / 'input'
        early = inputs.materialize_input(actual, output)
        actual = work.edit_value(actual, '/prompt', 'The observer unfolds its hinge.', operation='add')
        late = inputs.materialize_input(actual, output, require_prompt=True)
        again = inputs.materialize_input(actual, output, require_prompt=True)
        observations = [json.loads(line) for line in (output / 'assemblies.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(len(observations), 2)
        snapshots = [json.loads((output / row['snapshot']).read_bytes()) for row in observations]
        self.assertEqual([row['prompt'] for row in snapshots], ['', 'The observer unfolds its hinge.'])
        self.assertEqual(snapshots, [early, late])
        self.assertEqual(late, again)
        self.assertEqual(len(list((output / 'sources').iterdir())), 1)
        for observation in observations:
            self.assertEqual(c.digest((output / observation['snapshot']).read_bytes()), observation['input_sha256'])


class CatalogInputTests(unittest.TestCase):
    """Exercise the real acquired target/schema resolver with a private test pack."""

    def setUp(self):
        import pack_manager as packs
        import production_case_fixtures as fixture
        from catalog_retrieval import runtime
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.model_id = fixture.MODEL_ID
        self.original_settings = runtime.selected_pack_settings()
        self.addCleanup(runtime.configure_pack_runtime, self.original_settings)

        def configure(path):
            records = c.load(path / 'records/models.json')
            selected = records['records'][0]
            offering = selected['offerings'][0]
            offering['schema_snapshot'] = 'resources/parameters.json'
            schema = {'type': 'object', 'required': ['model', 'prompt'],
                'properties': {'model': {'const': offering['model_identifier']}, 'prompt': {'type': 'string', 'minLength': 1},
                    'width': {'type': 'integer', 'minimum': 256, 'maximum': 2048, 'multipleOf': 64},
                    'height': {'type': 'integer', 'minimum': 256, 'maximum': 2048, 'multipleOf': 64},
                    'count': {'type': 'integer', 'minimum': 1, 'maximum': 3}},
                'x-constraints': [
                    {'operation': 'area', 'parameters': ['width', 'height'], 'maximum': 2097152},
                    {'operation': 'ratio', 'parameters': ['width', 'height'], 'minimum': 0.5, 'maximum': 2}]}
            fixture.write(path / 'resources/parameters.json', {'artifact_type': 'observed-parameter-schema',
                'model_id': selected['id'], 'service': offering['service'], 'model_identifier': offering['model_identifier'],
                'observed_at': offering['observed_at'], 'source': 'Synthetic test schema, not provider evidence.', 'schema': schema})
            fixture.write(path / 'records/models.json', records)

        pack = fixture.create_pack(self.root / 'pack', configure=configure)
        self.pack = pack
        settings = packs.default_settings(extra_roots=[pack], state_file=self.root / 'state.json',
                                         cache_dir=self.root / 'cache', managed_root=self.root / 'managed')
        packs.save_state(settings.state_file, {'pack_roots': [], 'enabled_packs': [fixture.PACK_ID]})
        runtime.configure_pack_runtime(settings)
        self.settings = settings

    def update(self, *, schema=None, records=None):
        import pack_manager as packs
        import production_case_fixtures as fixture
        from catalog_retrieval import runtime
        if schema is not None:
            fixture.write(self.pack / 'resources/parameters.json', schema)
        if records is not None:
            fixture.write(self.pack / 'records/models.json', records)
        packs.write_lock(self.pack)
        runtime.configure_pack_runtime(self.settings)

    def actual(self, parameters=None, **selection):
        return work.begin_work(operation='compose', request='Compose a synthetic observer input.',
            content={'model': self.model_id, 'model_input': {
                'parameters': {'width': 1024, 'height': 1536} if parameters is None else parameters, **selection}})

    def test_cli_target_first_reading_then_scoped_image_refinement(self):
        script = Path(__file__).with_name('authoring_work.py')
        runtime = ['--state-file', self.root / 'state.json', '--cache-dir', self.root / 'cache',
                   '--managed-root', self.root / 'managed', '--pack-root', self.pack]
        request, image_file = self.root / 'request.txt', self.root / 'study.png'
        request.write_text('Use the selected study for a synthetic scene.\n', encoding='utf-8')
        image_file.write_bytes(image_bytes())
        work_file = self.root / 'work.json'

        def call(program, *args):
            result = cli(self.root, [sys.executable, program, *args])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        def replay(command, *, reading=False):
            result = cli(self.root, shlex.split(command))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            if reading:
                control = json.loads(result.stdout.rsplit('=== READING CONTROL ===\n', 1)[1])
                while control['reading'] is None:
                    self.assertIsNotNone(control['next_action'])
                    result = cli(self.root, control['next_action']['argv'])
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    control = json.loads(result.stdout.rsplit('=== READING CONTROL ===\n', 1)[1])
                return control
            return json.loads(result.stdout)

        begin = call(script, 'begin', '--operation', 'compose', '--request', request,
                     '--source', f'study={image_file}', '--application', 'form=study#',
                     '--application-scope', 'form=Selected panel, observer construction.', '--out', work_file, *runtime)
        selection_file = Path(begin['selection_draft'])
        selected = json.loads(selection_file.read_bytes())
        selected['selection'] = {'model': self.model_id, 'model_input': {'service': 'synthetic'}}
        selection_file.write_bytes(c.encoded(selected))
        action = shlex.split(begin['selection_task']['apply_command'])
        action[action.index('--out-dir') + 1] = str(self.root / 'custom-assembly')
        partial = replay(shlex.join(action))
        out = Path(partial['image_root'])
        self.assertEqual(partial['target']['model_id'], self.model_id)
        self.assertEqual(partial['target']['service'], 'synthetic')
        self.assertEqual(partial['images'], [])
        self.assertFalse((out / 'rendition-task.json').exists())
        partial_view = json.loads((out / 'input-view.json').read_bytes())
        self.assertEqual((out / partial_view['sources']['study']['path']).read_bytes(), image_file.read_bytes())
        self.assertEqual(partial_view['applications']['form']['scope'], 'Selected panel, observer construction.')
        self.assertNotIn('prompt', json.loads(work_file.read_bytes())['content'])
        first = replay(partial['selection_task']['reading_commands']['rendition'], reading=True)
        self.assertIsNotNone(first['reading'])
        snapshot_path = self.root / 'reading-snapshots' / first['snapshot'] / 'snapshot.json'
        self.assertIn(self.model_id, snapshot_path.read_text(encoding='utf-8'))
        refreshed = replay(partial['selection_task']['refresh_command'])
        self.assertIn(str(out), refreshed['selection_task']['apply_command'])
        selected = json.loads(selection_file.read_bytes())
        selected['selection']['model_input'].update(mode='reference-guided',
            parameters={'width': 1024, 'height': 1536},
            images=[{'source': 'study', 'applications': ['form']}])
        selection_file.write_bytes(c.encoded(selected))
        refined = replay(refreshed['selection_task']['rendition_command'])
        self.assertEqual(refined['image_root'], str(out))
        task = json.loads(Path(refined['rendition_task']).read_bytes())
        self.assertEqual(task['prompt'], '')
        self.assertEqual(task['images'][0]['application_bindings'][0]['binding']['controls'],
                         ['Selected panel, observer construction.'])
        self.assertEqual(task['authored_parameters'], {'width': 1024, 'height': 1536})
        second = replay(refined['selection_task']['reading_commands']['rendition'], reading=True)
        self.assertIsNotNone(second['reading'])
        self.assertNotEqual(first['snapshot'], second['snapshot'])
        self.assertNotIn('prompt', json.loads(work_file.read_bytes())['content'])

    def test_cli_unknown_target_and_no_image_stay_unresolved(self):
        script = Path(__file__).with_name('authoring_work.py')
        runtime = ['--state-file', self.root / 'state.json', '--cache-dir', self.root / 'cache',
                   '--managed-root', self.root / 'managed', '--pack-root', self.pack]
        work_file = self.root / 'unknown.json'

        def call(*args):
            result = cli(self.root, [sys.executable, script, *args])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        started = call('begin', '--operation', 'compose', '--out', work_file)
        draft_path = Path(started['selection_draft'])
        no_target = call('select-input', work_file, '--file', draft_path, '--out-dir', self.root / 'no-target-input',
                         '--for-rendition', *runtime)
        no_target_task = json.loads(Path(no_target['rendition_task']).read_bytes())
        self.assertEqual(no_target_task['images'], [])
        self.assertIsNone(no_target_task['target']['requested_model'])
        self.assertTrue(any(row['path'] == '/content/model' for row in no_target_task['unresolved']))
        draft = json.loads(draft_path.read_bytes())
        draft['selection'] = {'model': 'unregistered-interface', 'model_input': {'service': 'unregistered-service'}}
        draft_path.write_bytes(c.encoded(draft))
        report = call('select-input', work_file, '--file', draft_path, '--out-dir', self.root / 'unknown-input',
                      '--for-rendition', *runtime)
        task = json.loads(Path(report['rendition_task']).read_bytes())
        self.assertEqual(task['images'], [])
        self.assertEqual(task['prompt'], '')
        self.assertIsNone(task['target']['model_id'])
        self.assertIsNone(task['request_fields'])
        self.assertTrue(any(row['path'] == '/content/model' for row in task['unresolved']))

    def test_actual_target_schema_checks_native_area_ratio_and_fields_before_prompt(self):
        view = inputs.resolve_input(self.actual())
        self.assertEqual(view['target']['model_id'], self.model_id)
        self.assertEqual(view['request_fields']['model'], 'synthetic:robot')
        self.assertEqual(view['request_fields']['prompt'], '')
        self.assertEqual(view['parameters'], {'width': 1024, 'height': 1536})
        self.assertIn('x-constraints', view['target']['parameter_schema']['schema'])
        for values, message in [({'width': 2048, 'height': 2048}, 'area'),
                                ({'width': 256, 'height': 1024}, 'ratio'),
                                ({'width': 1000, 'height': 1536}, 'multiple')]:
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, message):
                inputs.resolve_input(self.actual(values))
        with self.assertRaisesRegex(ValueError, 'maximum'):
            inputs.resolve_input(self.actual(count=4))

    def test_uncataloged_requested_name_remains_an_unresolved_request(self):
        actual = self.actual()
        actual['content']['model'] = 'unregistered-interface'
        view = inputs.resolve_input(actual)
        self.assertEqual(view['target']['requested_model'], 'unregistered-interface')
        self.assertIsNone(view['target']['model_id'])
        self.assertIsNone(view['target']['model_identifier'])
        self.assertIsNone(view['request_fields'])
        self.assertEqual(view['authored_parameters'], {'width': 1024, 'height': 1536})

    def test_uncataloged_work_reads_general_guidance_and_exports_portable_text(self):
        from knowledge_documents import DocumentReader

        actual = completed(self.actual(service='unregistered-service'))
        actual['content'].update(model='unregistered-interface', prompt='The observer opens its hinge.')
        work_file = self.root / 'work.json'
        work_file.write_bytes(c.encoded(actual))
        original = work_file.read_bytes()
        runtime = ['--state-file', self.root / 'state.json', '--cache-dir', self.root / 'cache',
                   '--managed-root', self.root / 'managed', '--pack-root', self.pack]
        reading_script = Path(__file__).with_name('execution_routes.py')
        base = [sys.executable, reading_script, 'read']
        ledger = self.root / 'reading.jsonl'

        def call(argv):
            result = cli(self.root, argv)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        first = call([*base, '--work', work_file, '--stage', 'rendition', '--reading-ledger', ledger,
                      '--all', '--page-bytes', '4096', *runtime])
        notice = first['unresolved_target']
        self.assertEqual(notice['model'], 'unregistered-interface')
        self.assertEqual(notice['service'], 'unregistered-service')
        self.assertTrue(notice['required_action'].strip())
        self.assertIsNone(first['metadata']['model'])
        self.assertIsNone(first['reading'])
        continuation = first['actions']['continue'] or first['actions']['next'] or first['actions']['all']
        second = call(continuation['argv'])
        self.assertEqual(second['unresolved_target'], notice)
        pages = [first, second]
        if second['reading'] is None:
            last = call([*base, '--snapshot', first['snapshot'], '--reading-ledger', ledger,
                         '--all', '--page-bytes', '1000000'])
            self.assertEqual(last['unresolved_target'], notice)
            pages.append(last)
        self.assertIsNotNone(pages[-1]['reading'])
        chunks = {}
        for page in pages:
            for item in page['body']:
                meta = item['metadata']
                if meta['kind'] == 'document-section':
                    key = (meta['document_id'], meta['section_id'])
                    current = chunks.setdefault(key, bytearray())
                    self.assertEqual(meta['start'], len(current))
                    current.extend(item['text'].encode('utf-8'))
        reader = DocumentReader(lambda path: (reading_script.parent.parent / path).read_bytes())
        for document, section in [('references/runtime/production-direction', 'review-the-complete-input'),
                                  ('references/runtime/prompt-only-core', 'rendition-and-delivery')]:
            self.assertEqual(bytes(chunks[(document, section)]), reader.acquire(document).section(section).raw)

        text_ledger = self.root / 'text-reading.jsonl'
        text_result = cli(self.root, [*base, '--work', work_file, '--stage', 'rendition',
            '--reading-ledger', text_ledger, '--all', '--view', 'text', *runtime])
        self.assertEqual(text_result.returncode, 0, text_result.stdout + text_result.stderr)
        control = json.loads(text_result.stdout.rsplit('=== READING CONTROL ===\n', 1)[1])
        self.assertEqual(control['unresolved_target'], notice)
        self.assertIsNotNone(control['reading'])
        self.assertIn(reader.acquire('references/runtime/prompt-only-core').section('rendition-and-delivery').raw.decode('utf-8'),
                      text_result.stdout)
        self.assertEqual(work_file.read_bytes(), original)

        script = Path(__file__).with_name('authoring_work.py')
        input_dir = self.root / 'portable-input'
        known = copy.deepcopy(actual)
        known['content']['model'] = self.model_id
        known['content']['model_input']['service'] = 'synthetic'
        work_file.write_bytes(c.encoded(known))
        previous = call([sys.executable, script, 'input', work_file, '--out-dir', input_dir, '--complete', *runtime])
        self.assertIsNotNone(previous['request_fields'])
        self.assertTrue((input_dir / 'request-fields.json').exists())
        for pointer, value in [('/model', 'unregistered-interface'),
                               ('/model_input/service', 'unregistered-service')]:
            value_file = self.root / 'target-value.json'
            value_file.write_bytes(c.encoded(value))
            call([sys.executable, script, 'edit', work_file, '--pointer', pointer, '--value-file', value_file])
        self.assertEqual(json.loads(work_file.read_text(encoding='utf-8')), actual)
        original = work_file.read_bytes()
        inspected = call([sys.executable, script, 'input', work_file, '--out-dir', input_dir, '--complete', *runtime])
        self.assertIsNone(inspected['request_fields'])
        self.assertFalse((input_dir / 'request-fields.json').exists())
        view = json.loads((input_dir / 'input-view.json').read_text(encoding='utf-8'))
        self.assertEqual(view['target']['requested_model'], 'unregistered-interface')
        self.assertEqual(view['target']['requested_service'], 'unregistered-service')
        self.assertIsNone(view['target']['model_record'])
        output = self.root / 'portable.txt'
        exported = call([sys.executable, script, 'export', work_file, '--out', output, *runtime])
        self.assertIsNone(exported['target'])
        self.assertEqual(output.read_bytes(), actual['content']['prompt'].encode('utf-8'))
        self.assertEqual(work_file.read_bytes(), original)

    def test_provider_allof_keeps_its_conjunctive_native_bound(self):
        contract = c.load(self.pack / 'resources/parameters.json')
        contract['schema']['allOf'] = [{'properties': {'width': {'maximum': 512}}}]
        self.update(schema=contract)
        inputs.resolve_input(self.actual({'width': 512, 'height': 512}))
        with self.assertRaisesRegex(ValueError, 'maximum 512'):
            inputs.resolve_input(self.actual({'width': 1024, 'height': 512}))

    def test_provider_property_references_keep_their_acquired_schema_root(self):
        contract = c.load(self.pack / 'resources/parameters.json')
        contract['schema']['$defs'] = {'width': {'type': 'integer', 'maximum': 1024}}
        contract['schema']['properties']['width'] = {'$ref': '#/$defs/width'}
        self.update(schema=contract)
        inputs.resolve_input(self.actual())
        with self.assertRaisesRegex(ValueError, 'maximum 1024'):
            inputs.resolve_input(self.actual({'width': 1536, 'height': 1024}))

    def test_unselected_package_value_does_not_hide_a_provider_count_bound(self):
        records = c.load(self.pack / 'records/models.json')
        mode = records['records'][0]['offerings'][0]['execution_profile']['modes']['text-to-image']
        mode['controls']['quality'] = control('required', schema={'enum': ['a', 'b']})
        self.update(records=records)
        with self.assertRaisesRegex(ValueError, 'maximum 3'):
            inputs.resolve_input(self.actual(count=4))
        self.assertIsNone(inputs.resolve_input(self.actual())['parameters'])

    def test_provider_media_cardinality_is_checked_without_upload_values(self):
        contract = c.load(self.pack / 'resources/parameters.json')
        contract['schema']['properties']['inputs'] = {'type': 'object', 'properties': {
            'references': {'type': 'array', 'minItems': 1, 'maxItems': 1,
                           'items': {'type': 'string', 'format': 'uuid'}}}}
        self.update(schema=contract)
        actual = self.actual(mode='reference-guided')
        actual['basis'] = work.revise_basis(actual['basis'], sources={'study': source(image_bytes())})
        actual['content']['model_input']['images'] = [{'source': 'study'}]
        self.assertEqual(inputs.resolve_input(actual)['request_fields']['inputs']['references'], ['<UPLOAD_IMAGE_1>'])
        actual['content']['model_input']['images'].append({'source': 'study', 'id': 'second'})
        with self.assertRaisesRegex(ValueError, 'maxItems'):
            inputs.resolve_input(actual)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
