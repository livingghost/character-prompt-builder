#!/usr/bin/env python3
"""Exercise real vocabulary searches and choices with fictional local resources."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from model_prompt_input_fixtures import prompt_input
import prompt_vocabulary_selection as selection


class VocabularySelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dictionary_path = self.root / 'dictionary.json'
        self.dialect_path = self.root / 'dialects.json'
        self.dictionary = {
            'format': 'character-prompt-builder-prompt-vocabulary',
            'name': 'Synthetic material vocabulary',
            'description': 'Fictional local vocabulary for search-contract tests.',
            'categories': [{
                'id': 'surface', 'name': 'Surface construction',
                'description': 'Material shape and texture, not camera direction.',
                'entries': [
                    {'term': 'ribbed glass', 'aliases': ['fluted glass'],
                     'description': 'Glass with repeated narrow raised ribs or grooves.'},
                    {'term': 'striped fabric', 'aliases': ['striped cloth', 'banded fabric'],
                     'description': 'Fabric carrying repeated bands of color.'},
                    {'term': 'text', 'description': 'Visible written text.'},
                    {'term': 'watermark', 'description': 'An identifying overlay.'},
                ],
            }],
        }
        self.dialects = {
            'format': 'character-prompt-builder-prompt-dialects',
            'name': 'Synthetic dialects',
            'description': 'Independent fictional model-control vocabularies.',
            'dialects': [
                {'id': 'fixture-alpha', 'name': 'Alpha', 'description': 'First synthetic family.',
                 'vocabularies': ['fixture-vocabulary'], 'tag_separator': 'comma and space',
                 'block_order': ['content', 'optional controls'],
                 'quality_terms': ['grade_alpha'], 'dataset_terms': ['dataset_alpha'],
                 'meta_terms': ['metadata_alpha']},
                {'id': 'fixture-beta', 'name': 'Beta', 'description': 'Second synthetic family.',
                 'vocabularies': ['fixture-vocabulary'], 'tag_separator': 'comma and space',
                 'block_order': ['content', 'optional controls'],
                 'quality_terms': ['grade_beta']},
            ],
        }
        self.write(self.dictionary_path, self.dictionary)
        self.write(self.dialect_path, self.dialects)
        self.model = {
            'id': 'synthetic-material-model',
            'prompt_input': prompt_input('tag-based', vocabularies=('fixture-vocabulary',),
                                        forms=('tags', 'natural-language')),
            'prompt_dialect': 'fixture-alpha',
        }

    def write(self, path, value):
        path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')

    def arguments(self, **changes):
        value = {'prompt': 'fluted glass', 'negative': 'text', 'model_record': self.model,
                 'syntax': 'literal', 'dictionary_path': self.dictionary_path,
                 'dialect_path': self.dialect_path}
        value.update(changes)
        return value

    def search(self, **changes):
        return selection.search_selection(**self.arguments(**changes))

    def require(self, receipt, **changes):
        return selection.require_selection(receipt, **self.arguments(**changes))

    def test_absent_receipt_still_runs_real_search_and_returns_candidates(self):
        original = selection.VocabularyIndex.search
        queries = []
        def search(index, query, **kwargs):
            queries.append(query)
            return original(index, query, **kwargs)
        with patch.object(selection.VocabularyIndex, 'search', new=search):
            with self.assertRaisesRegex(ValueError, 'searched vocabulary selection') as raised:
                self.require(None)
        self.assertEqual(queries, ['fluted glass', 'text'])
        report = raised.exception.vocabulary_search
        candidates = report['entries'][0]['searches'][0]['candidates']
        self.assertTrue(any(row['term'] == 'ribbed glass' for row in candidates))
        self.assertTrue(candidates[0]['definitions'])

    def test_alias_keeps_canonical_meaning_and_complete_category_guidance(self):
        receipt = self.search()
        self.assertEqual(receipt['unresolved'], [])
        meaning = receipt['entries'][0]['choice']['definitions'][0]
        self.assertEqual(meaning['entry']['term'], 'ribbed glass')
        self.assertEqual(meaning['entry']['aliases'], ['fluted glass'])
        self.assertIn('not camera direction', meaning['category_definition']['description'])
        self.assertEqual(self.require(receipt), receipt)

    def test_near_synonym_finds_existing_word_without_inventing_a_semantic_choice(self):
        receipt = self.search(prompt='grooved glass')
        entry = receipt['entries'][0]
        self.assertIsNone(entry['choice'])
        self.assertIn('ribbed glass', [row['term'] for row in entry['searches'][0]['candidates']])
        self.assertEqual(receipt['unresolved'], [entry['id']])
        with self.assertRaisesRegex(ValueError, 'choose an existing term'):
            self.require(receipt, prompt='grooved glass')

    def test_authored_phrase_preserves_needed_meaning_after_additional_search(self):
        prompt = 'three interleaved blue fabric bands'
        receipt = self.search(prompt=prompt)
        chosen = selection.resolve_authored(receipt, prompt,
            'The existing surface terms omit the specified count, color and interleaved arrangement.',
            queries=['striped fabric'])
        with self.assertRaisesRegex(ValueError, 'evidence is incomplete or changed'):
            self.require(chosen, prompt=prompt)
        searched = self.search(prompt=prompt, previous=chosen)
        entry = searched['entries'][0]
        self.assertEqual([row['query'] for row in entry['searches']], [prompt, 'striped fabric'])
        self.assertEqual(entry['choice']['kind'], 'authored')
        self.assertTrue(entry['searches'][1]['candidates'])
        self.assertEqual(self.require(searched, prompt=prompt), searched)

    def test_authored_choice_requires_a_reason_and_an_actual_prior_search(self):
        receipt = self.search(prompt='three interleaved blue fabric bands')
        for reason in ('', '  '):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, 'authored vocabulary needs a reason'):
                selection.resolve_authored(receipt, receipt['entries'][0]['id'], reason)
        changed = copy.deepcopy(receipt)
        changed['entries'][0]['searches'] = []
        with self.assertRaisesRegex(ValueError, 'search the vocabulary'):
            selection.resolve_authored(changed, changed['entries'][0]['id'], 'The phrase supplies the missing arrangement.')

    def test_exact_receipt_binds_text_model_contract_and_syntax(self):
        receipt = self.search()
        other_model = copy.deepcopy(self.model)
        other_model['id'] = 'another-synthetic-model'
        other_contract = copy.deepcopy(self.model)
        other_contract['prompt_input']['notes'] = ['A separately authored input choice.']
        other_dialect = copy.deepcopy(self.model)
        other_dialect['prompt_dialect'] = 'fixture-beta'
        changes = [
            ({'prompt': 'ribbed glass'}, {'prompt_sha256'}),
            ({'negative': 'watermark'}, {'negative_sha256'}),
            ({'model_record': other_model}, {'model'}),
            ({'model_record': other_contract}, {'prompt_input_sha256'}),
            ({'model_record': other_dialect}, {'dialect', 'dialect_sha256'}),
            ({'syntax': 'sdEmbeds'}, {'syntax'}),
        ]
        for change, fields in changes:
            with self.subTest(change=change), self.assertRaises(selection.VocabularyContextMismatch) as raised:
                self.require(receipt, **change)
            self.assertEqual(set(raised.exception.differences), fields)
            for key in fields:
                self.assertEqual(raised.exception.differences[key]['recorded'], receipt['context'][key])

    def test_terminal_newline_is_normalized_but_internal_changes_name_their_channel(self):
        receipt = self.search()
        before = copy.deepcopy(receipt)
        for field, text, key in (('prompt', 'fluted glass\n', 'prompt_sha256'),
                                 ('negative', 'text\n', 'negative_sha256')):
            with self.subTest(channel=field):
                self.assertEqual(self.require(receipt, **{field: text}), receipt)
                internal = text[:-1] + '\r\nnext'
                with self.assertRaises(selection.VocabularyContextMismatch) as raised:
                    self.require(receipt, **{field: internal})
                self.assertEqual(raised.exception.differences, {key: {
                    'recorded': receipt['context'][key],
                    'current': hashlib.sha256(internal.encode('utf-8')).hexdigest()}})
        self.assertEqual(receipt, before)

    def test_dictionary_and_selected_dialect_changes_invalidate_exact_receipt(self):
        receipt = self.search()
        changed = copy.deepcopy(self.dictionary)
        changed['categories'][0]['entries'][0]['description'] = 'A revised definition with a narrower material scope.'
        self.write(self.dictionary_path, changed)
        with self.assertRaises(selection.VocabularyContextMismatch) as raised:
            self.require(receipt)
        self.assertEqual(set(raised.exception.differences), {'dictionary_sha256'})
        self.write(self.dictionary_path, self.dictionary)
        changed = copy.deepcopy(self.dialects)
        changed['dialects'][0]['quality_terms'].append('grade_alpha_new')
        self.write(self.dialect_path, changed)
        with self.assertRaises(selection.VocabularyContextMismatch) as raised:
            self.require(receipt)
        self.assertEqual(set(raised.exception.differences), {'dialect_sha256'})

    def test_only_selected_family_controls_join_the_dictionary(self):
        receipt = self.search(prompt='grade_alpha, dataset_alpha, metadata_alpha, grade_beta')
        choices = {row['term']: row['choice'] for row in receipt['entries']}
        for term in ('grade alpha', 'dataset alpha', 'metadata alpha'):
            self.assertEqual(choices[term]['kind'], 'dictionary')
        self.assertIsNone(choices['grade beta'])
        self.assertEqual(len(receipt['unresolved']), 1)

    def test_unknown_recommendation_terms_are_derived_only_at_exact_occurrences(self):
        model = copy.deepcopy(self.model)
        model['recommended_positive_prompt'] = 'novel quality, grade_alpha'
        model['recommended_negative_prompt'] = 'novel defect'
        prompt = 'novel quality, grade_alpha, fluted glass'
        negative = 'text, novel defect'
        receipt = self.search(prompt=prompt, negative=negative, model_record=model, syntax='sdEmbeds')
        rows = {row['id']: row for row in receipt['entries']}
        self.assertEqual(rows['positive:0:novel quality']['choice'], {'kind': 'model-recommendation'})
        self.assertEqual(rows['negative:0:novel defect']['choice'], {'kind': 'model-recommendation'})
        self.assertEqual(receipt['unresolved'], [])
        self.assertEqual(self.require(receipt, prompt=prompt, negative=negative,
                                      model_record=model, syntax='sdEmbeds'), receipt)

        # An extra occurrence is a new authored use, even in the same clause.
        duplicate = self.search(prompt=prompt + ', novel quality', negative=negative,
                                model_record=model, syntax='sdEmbeds', previous=receipt)
        self.assertIn('positive:0:novel quality', duplicate['unresolved'])
        partial = self.search(prompt='novel quality, fluted glass', negative=negative,
                              model_record=model, syntax='sdEmbeds', previous=receipt)
        self.assertIn('positive:0:novel quality', partial['unresolved'])
        embedded = self.search(prompt='prenovel quality, grade_alpha, fluted glass', negative=negative,
                               model_record=model, syntax='sdEmbeds')
        self.assertIn('positive:0:prenovel quality', embedded['unresolved'])
        moved = self.search(prompt=prompt, negative='novel quality, ' + negative,
                            model_record=model, syntax='sdEmbeds', previous=receipt)
        self.assertIn('negative:0:novel quality', moved['unresolved'])
        different = copy.deepcopy(model)
        different['recommended_positive_prompt'] = 'different quality, grade_alpha'
        changed = self.search(prompt=prompt, negative=negative, model_record=different,
                              syntax='sdEmbeds', previous=receipt)
        self.assertIn('positive:0:novel quality', changed['unresolved'])

    def test_final_wire_search_accepts_known_recommendation_terms(self):
        receipt = self.search()
        final_text = 'grade_alpha, fluted glass'
        with self.assertRaisesRegex(ValueError, 'different text, model, syntax or dictionary'):
            self.require(receipt, prompt=final_text)
        final = selection.require_final_selection(receipt, **self.arguments(prompt=final_text))
        self.assertEqual(final['unresolved'], [])
        self.assertIn('grade alpha', [row['term'] for row in final['entries']])

    def test_unknown_injected_recommendation_cannot_reuse_an_unrelated_authored_choice(self):
        prompt = 'three interleaved blue fabric bands'
        receipt = selection.resolve_authored(self.search(prompt=prompt), prompt,
            'This specific arrangement is not carried by the available surface terms.')
        with self.assertRaisesRegex(ValueError, 'adds wording needing vocabulary selection') as raised:
            selection.require_final_selection(receipt,
                **self.arguments(prompt=prompt + ', luminous crystal haze'))
        current = raised.exception.vocabulary_search
        choices = {row['term']: row['choice'] for row in current['entries']}
        self.assertEqual(choices[prompt]['kind'], 'authored')
        self.assertIsNone(choices['luminous crystal haze'])

    def test_final_wire_selection_keeps_model_dictionary_and_grammar_binding(self):
        receipt = self.search()
        other_model = copy.deepcopy(self.model)
        other_model['id'] = 'another-synthetic-model'
        for change in ({'model_record': other_model}, {'syntax': 'compel'}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'does not match the selected model'):
                selection.require_final_selection(receipt, **self.arguments(**change))

    def test_changed_candidate_evidence_is_recomputed_instead_of_trusted(self):
        receipt = self.search()
        receipt['entries'][0]['searches'][0]['candidates'] = []
        with self.assertRaisesRegex(ValueError, 'evidence is incomplete or changed'):
            self.require(receipt)

    def test_descriptive_and_unknown_input_need_no_lookup_or_category_resolution(self):
        with patch.object(selection, 'search_selection', side_effect=AssertionError('unexpected dictionary search')):
            for mode in ('descriptive', 'unresolved'):
                target = {'id': 'synthetic-' + mode, 'prompt_input': prompt_input(mode)}
                with self.subTest(mode=mode):
                    self.assertIsNone(selection.require_for_model({}, prompt='A fluted vase on a shelf.',
                                                                 negative='', model_record=target))
                    self.assertEqual(target['prompt_input']['mode'], mode)

    def test_positive_channel_excludes_negative_prompt_categories(self):
        changed = copy.deepcopy(self.dictionary)
        changed['categories'].extend([
            {'id': 'negative-prompts', 'name': 'Negative Prompts',
             'description': 'Context-dependent exclusions.',
             'entries': [{'term': 'text', 'description': 'Unwanted lettering in the image.'}]},
            {'id': 'negative-prompt-only', 'name': 'Negative Prompt Only Defects',
             'description': 'Defect terms for negative prompts.',
             'entries': [
                 {'term': 'bad anatomy', 'description': 'Malformed body structure.'},
                 {'term': 'text', 'description': 'Unwanted text artifacts.'},
             ]},
        ])
        self.write(self.dictionary_path, changed)
        receipt = self.search(prompt='bad anatomy, text', negative='bad anatomy, text')
        positive_bad = next(row for row in receipt['entries']
                            if row['channel'] == 'positive' and row['term'] == 'bad anatomy')
        self.assertIsNone(positive_bad['choice'])
        self.assertFalse(any(row['category_id'] in selection.NEGATIVE_PROMPT_CATEGORIES
                             for search in positive_bad['searches'] for row in search['candidates']))
        positive_text = next(row for row in receipt['entries']
                             if row['channel'] == 'positive' and row['term'] == 'text')
        self.assertEqual([row['category'] for row in positive_text['choice']['definitions']], ['surface'])
        negative_bad = next(row for row in receipt['entries']
                            if row['channel'] == 'negative' and row['term'] == 'bad anatomy')
        self.assertEqual([row['category'] for row in negative_bad['choice']['definitions']],
                         ['negative-prompt-only'])
        negative_text = next(row for row in receipt['entries']
                             if row['channel'] == 'negative' and row['term'] == 'text')
        self.assertEqual({row['category'] for row in negative_text['choice']['definitions']},
                         {'surface', 'negative-prompts', 'negative-prompt-only'})
        self.assertEqual(receipt['unresolved'], [positive_bad['id']])

    def test_no_text_surface_is_rejected_with_or_without_a_retrieval_record(self):
        from prompt_retrieval import require_generation_retrieval
        target = {'id': 'synthetic-no-text', 'prompt_input': prompt_input('none')}
        with self.assertRaisesRegex(ValueError, 'no text prompt'):
            selection.require_for_model({}, prompt='A vase.', negative='', model_record=target)
        with self.assertRaisesRegex(ValueError, 'no text prompt'):
            require_generation_retrieval(None, prompt='A vase.', model_record=target)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
