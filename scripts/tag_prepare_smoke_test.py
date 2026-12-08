#!/usr/bin/env python3
"""Final wire-text checks with an isolated, explicitly authored synthetic tag pack."""
from __future__ import annotations
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import execution_contract as c
import pack_manager as packs
import production_case_fixtures as fixture
import production_operations as workflow
import prompt_retrieval
from catalog_retrieval import runtime
from model_prompt_input_fixtures import prompt_input


class TagPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.case = fixture.create(base / 'studio', base / 'runtime', prompt='plain backdrop, collar',
                                   configure_pack=self.configure_pack, with_authored_rendering=False)
        self.root, self.pack = self.case['root'], self.case['pack']
        self.bind_prompt_evidence()

    @staticmethod
    def configure_pack(pack):
        manifest = c.load(pack / 'pack.json')
        manifest['content']['resource_bindings'].update({
            'prompt-vocabulary': 'resources/dictionary.json', 'prompt-dialects': 'resources/dialects.json'})
        fixture.write(pack / 'pack.json', manifest)
        fixture.write(pack / 'resources/dictionary.json', {
            'format': 'character-prompt-builder-prompt-vocabulary', 'name': 'Synthetic terms',
            'description': 'Fixture meanings, not provider vocabulary.',
            'categories': [{'id': 'synthetic', 'name': 'Fixture terms', 'description': 'Authored test meanings.',
                           'entries': [{'term': 'plain backdrop'}, {'term': 'collar',
                                'description': 'A garment around a neck, not a biological surface.',
                                'usage_notes': ['Inspect the intended garment meaning.']}]}]})
        fixture.write(pack / 'resources/dialects.json', {
            'format': 'character-prompt-builder-prompt-dialects', 'name': 'Synthetic dialects',
            'description': 'A test-only tag grammar.', 'dialects': [{'id': 'synthetic-tags',
                'name': 'Synthetic tags', 'description': 'No external checkpoint claims.',
                'vocabularies': ['synthetic'],
                'tag_separator': 'comma', 'block_order': ['subject', 'environment']}]})
        models = c.load(pack / 'records/models.json')
        models['records'][0]['prompt_dialect'] = 'synthetic-tags'
        models['records'][0]['prompt_input'] = prompt_input('tag-based', vocabularies=('synthetic',))
        fixture.write(pack / 'records/models.json', models)

    def refresh(self, *, authored: dict[str, str] | None = None):
        packs.write_lock(self.pack)
        runtime.configure_pack_runtime(self.case['settings'])
        self.bind_prompt_evidence(authored=authored)

    def bind_prompt_evidence(self, *, authored: dict[str, str] | None = None):
        from generation_references import resolve_model_record
        from prompt_vocabulary_selection import search_selection, resolve_authored
        from generation_payload_builder import prepare_text_transports
        import prompt_weighting
        record = c.load(self.root / 'retrieval.json')
        record['pack_state'] = runtime.load_pack_catalog().fingerprint
        prompt = (self.root / 'prompt.txt').read_text(encoding='utf-8')
        model = resolve_model_record(fixture.MODEL_ID)[1]
        task = c.load(self.root / 'task.json')
        negative_file = task['generation'].get('negative')
        negative = (self.root / negative_file).read_text(encoding='utf-8') if negative_file else ''
        specification = c.load(self.root / 'spec.json')
        profile = model['offerings'][0]['execution_profile']
        syntax = prompt_weighting.selected(c.load(self.root / 'parameters.json'),
            profile['modes'][specification['render_intent']['execution_mode']]['prompt_syntax'])
        negative = prepare_text_transports(model_id=fixture.MODEL_ID, model_record=model,
            prompt=prompt, negative_prompt=negative,
            negative_transport=task['generation'].get('negative_transport', 'auto'),
            critical_avoidance_integrated=task['generation'].get('critical_avoidance_integrated', False),
            weighting_syntax=syntax)['selected_negative']
        selection = search_selection(prompt=prompt, negative=negative, model_record=model, syntax=syntax,
                                     previous=record.get('vocabulary'))
        for term, reason in (authored or {}).items():
            selection = resolve_authored(selection, term, reason)
        record['vocabulary'] = search_selection(prompt=prompt, negative=negative, model_record=model,
                                               syntax=syntax, previous=selection)
        record = prompt_retrieval.settle_retrieval_record(record, prompt=prompt, plot=c.load(self.root / 'plot.json'))
        fixture.write(self.root / 'retrieval.json', record)
        from request_validation_fixtures import fixture_validation
        fixture.write(self.root / 'validation.json', fixture_validation(self.root, fixture.MODEL_ID, reference_mode='authored-rendition', service='synthetic'))
        from reading_fixtures import fixture_reading
        fixture.write(self.root / 'reading.json', fixture_reading(route='generation', studio=self.root,
                      ledger=self.root / 'work/reads.jsonl', model=fixture.MODEL_ID, service='synthetic', execution='dispatcher'))

    def test_final_request_has_dictionary_meaning_and_resource_hashes(self):
        result = workflow.prepare(self.root, 'task.json')
        report = result['execution_plan']['prompt_check']
        self.assertEqual(report['state'], 'vocabulary-checked')
        self.assertEqual(report['request_sha256'], result['execution_plan']['request_sha256'])
        meanings = {row['authored_term']: row for row in report['meanings']}
        self.assertIn('garment', meanings['collar']['description'])
        self.assertEqual(len(report['dictionary']['sha256']), 64)
        self.assertEqual(meanings['collar']['usage_notes'], ['Inspect the intended garment meaning.'])

        import runtime_snapshot
        from generation_references import resolve_model_record
        from prompt_vocabulary_selection import search_selection
        directory, prepared, _, _ = workflow.load_run(self.root, result['run'])
        descriptor = prepared['runtime_snapshot']
        snapshot = runtime_snapshot.path(self.root, descriptor)
        resources = {row['name']: row for row in descriptor['binding']['resources']}
        for name, relative in (('prompt-vocabulary', 'resources/dictionary.json'),
                               ('prompt-dialects', 'resources/dialects.json')):
            with self.subTest(resource=name):
                bound = resources[name]
                self.assertEqual(bound['path'], relative)
                pinned = snapshot / 'packs' / bound['pack'] / relative
                self.assertEqual(pinned.read_bytes(), (self.pack / relative).read_bytes())
                self.assertEqual(c.sha256_file(pinned), bound['sha256'])

        package = c.load(directory / 'package.json')
        selection = package['retrieval_record']['vocabulary']
        dictionary = c.load(self.pack / 'resources/dictionary.json')
        dictionary['categories'][0]['entries'][1]['description'] = 'A later active vocabulary definition.'
        fixture.write(self.pack / 'resources/dictionary.json', dictionary)
        dialects = c.load(self.pack / 'resources/dialects.json')
        dialects['dialects'][0]['tag_separator'] = 'A later active grammar description.'
        fixture.write(self.pack / 'resources/dialects.json', dialects)
        with runtime_snapshot.using(snapshot, descriptor):
            catalog = runtime.load_pack_catalog()
            for name in ('prompt-vocabulary', 'prompt-dialects'):
                self.assertTrue(Path(catalog.resources[name].path).is_relative_to(snapshot))
            replayed = search_selection(prompt=package['composition_prompt'], negative='',
                model_record=resolve_model_record(fixture.MODEL_ID)[1], previous=selection)
        self.assertEqual(replayed, selection)

    def test_unlisted_term_is_visible_but_does_not_block_preparation(self):
        data = c.load(self.pack / 'resources/dictionary.json')
        data['categories'][0]['entries'].pop()
        fixture.write(self.pack / 'resources/dictionary.json', data)
        self.refresh(authored={'collar': 'The remaining synthetic vocabulary describes a backdrop and supplies no equivalent for a garment around the neck. Retain collar for that distinct fixture meaning.'})
        selection = c.load(self.root / 'retrieval.json')['vocabulary']
        collar = next(row for row in selection['entries'] if row['term'] == 'collar')
        self.assertTrue(collar['searches'])
        self.assertEqual(collar['choice']['kind'], 'authored')
        result = workflow.prepare(self.root, 'task.json')
        report = result['execution_plan']['prompt_check']
        self.assertIn({'channel': 'positive', 'clause': 0, 'term': 'collar'}, report['unmatched_terms'])
        self.assertEqual(report['findings'], [])

    def test_model_recommended_negative_reaches_the_exact_channel_check(self):
        models = c.load(self.pack / 'records/models.json')
        models['records'][0].update(recommended_negative_prompt='plain backdrop', recommendation_merge_mode='tag-list')
        fixture.write(self.pack / 'records/models.json', models); self.refresh()
        task = c.load(self.root / 'task.json')
        task['generation']['critical_avoidance_integrated'] = True
        fixture.write(self.root / 'task.json', task)
        result = workflow.prepare(self.root, 'task.json')
        report = result['execution_plan']['prompt_check']
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['channels']['negative']['clauses'][0]['tags'][0]['text'], 'plain backdrop')
        self.assertTrue(any(row['channel'] == 'negative' and row['authored_term'] == 'plain backdrop'
                            for row in report['meanings']))

    def test_changed_dictionary_keeps_saved_request_and_meaning(self):
        import runtime_snapshot
        import transport_synthetic as transport
        result = workflow.prepare(self.root, 'task.json')
        run = result['run']
        fixture.fill_decisions(self.root, run, 'decisions.json')
        loaded = workflow.read_run(self.root, run)
        immutable = {row['path']: c.read(loaded.directory / row['path']) for row in loaded.manifest['files']}
        immutable['manifest.json'] = c.read(loaded.directory / 'manifest.json')
        contract = c.load(loaded.directory / 'request-contract.json')
        descriptor = loaded.prepared['runtime_snapshot']
        bound = next(row for row in descriptor['binding']['resources'] if row['name'] == 'prompt-vocabulary')
        saved_dictionary = runtime_snapshot.path(self.root, descriptor) / 'packs' / bound['pack'] / bound['path']
        original = c.read(saved_dictionary)
        self.assertEqual(original, c.read(self.pack / 'resources/dictionary.json'))
        old_meaning = next(row for row in result['execution_plan']['prompt_check']['meanings'] if row['authored_term'] == 'collar')
        self.assertIn('garment', old_meaning['description'])
        data = c.load(self.pack / 'resources/dictionary.json')
        data['categories'][0]['entries'][1]['description'] = 'A changed fixture meaning.'
        fixture.write(self.pack / 'resources/dictionary.json', data); self.refresh()
        changed = c.read(self.pack / 'resources/dictionary.json')
        self.assertNotEqual(changed, original)
        workflow.assert_current(self.root, run)
        with patch.object(transport, 'send', wraps=transport.send) as sender:
            executed = workflow.execute(self.root, run, decisions_file='decisions.json')
        self.assertTrue(executed['execution_completed'])
        self.assertEqual(sender.call_count, 1)
        expected = copy.deepcopy(contract['request'])
        expected['request_id'] = sender.call_args.args[0]['request_id']
        self.assertEqual(sender.call_args.args[0], expected)
        report = executed['runs'][0]
        self.assertEqual(report['freshness_diagnostics'], [])
        [notice] = [row for row in report['freshness_notices']
                    if row['code'] == 'PACK_CONTENT_MISMATCH' and row.get('resource') == 'resources/dictionary.json']
        self.assertEqual((notice['severity'], notice['expected'], notice['actual']),
                         ('warning', c.digest(original), c.digest(changed)))
        current = workflow.prepare(self.root, 'task.json')
        new_meaning = next(row for row in current['execution_plan']['prompt_check']['meanings'] if row['authored_term'] == 'collar')
        self.assertEqual(new_meaning['description'], 'A changed fixture meaning.')
        self.assertEqual(c.read(saved_dictionary), original)
        self.assertEqual(c.read(self.pack / 'resources/dictionary.json'), changed)
        for name, raw in immutable.items():
            self.assertEqual(c.read(loaded.directory / name), raw, name)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
