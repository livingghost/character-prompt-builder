"""Rendering terms retain their selected meanings and source authority."""
from __future__ import annotations

import unittest

import tag_rendering_policy as policy
from production_diagnostics import ProductionError
from prompt_vocabulary_selection import select_definition, word_key


def definition(term, category, role=None):
    entry = {'term': term}
    if role is not None:
        entry['prompt_role'] = role
    return {'category': category, 'entry': entry, 'category_definition': {}}


def searched(term, *definitions, channel='positive'):
    tag = word_key(term)
    return {'entries': [{'id': f'{channel}:0:{tag}', 'term': tag,
                         'choice': {'kind': 'dictionary', 'definitions': list(definitions)}}]}


OIL = definition('Oil paint', 'art-and-creative-tools', 'rendering-treatment')
MARKER_STYLE = definition('marker', 'art-mediums-and-rendering-styles', 'rendering-treatment')
MARKER_OBJECT = definition('Marker', 'stationery-and-office-supplies', 'depiction')


class TagRenderingPolicyTests(unittest.TestCase):
    def check(self, prompt, vocabulary, *, model=None, negative='', syntax='literal', **kwargs):
        policy.require_style(model or {}, prompt=prompt, negative=negative, vocabulary=vocabulary,
                             syntax=syntax, **kwargs)

    def test_medium_needs_basis_independently_of_underscore_spelling(self):
        for tag in ('oil paint', 'oil_paint'):
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'actual user or applied adopted-source'):
                self.check('solo, ' + tag, searched(tag, OIL))

    def test_full_recommendation_keeps_style_and_exempts_only_one_occurrence(self):
        model = {'recommended_positive_prompt': 'best quality, oil paint'}
        self.check('best quality, oil paint, solo', searched('oil paint', OIL), model=model)
        with self.assertRaisesRegex(ValueError, 'oil paint'):
            self.check('best quality, oil paint, solo, oil paint', searched('oil paint', OIL), model=model)
        with self.assertRaisesRegex(ValueError, 'oil paint'):
            self.check('very best quality, oil paint, solo', searched('oil paint', OIL), model=model)

    def test_recommendation_does_not_exempt_a_second_clause(self):
        vocabulary = searched('oil paint', OIL)
        vocabulary['entries'].append({**vocabulary['entries'][0], 'id': 'positive:1:oil paint'})
        with self.assertRaisesRegex(ValueError, 'oil paint'):
            self.check('("best quality, oil paint", "solo, oil paint").and()', vocabulary,
                       model={'recommended_positive_prompt': 'best quality, oil paint'}, syntax='compel')

    def test_negative_style_and_positive_depiction_and_lighting_need_no_rendering_basis(self):
        vocabulary = searched('oil paint', OIL, channel='negative')
        vocabulary['entries'].extend(searched('background blur',
            definition('background blur', 'focus', 'depiction'))['entries'])
        vocabulary['entries'].extend(searched('rim lighting',
            definition('rim lighting', 'lighting', 'lighting'))['entries'])
        self.check('solo, background blur, rim lighting', vocabulary,
                   negative='low quality, oil paint, oil paint')

    def test_operation_only_preserves_empty_rendering_and_motion_notation_needs_basis(self):
        intent = {'artifact_type': 'render-intent', 'execution_mode': 'text-to-image'}
        self.check('solo', {'entries': []}, intent=intent)
        with self.assertRaisesRegex(ValueError, 'motion lines'):
            self.check('solo, motion lines', searched('motion lines',
                definition('motion lines', 'technique', 'motion-notation')), intent=intent)

    def test_homonym_uses_the_selected_dictionary_sense(self):
        vocabulary = searched('marker', MARKER_STYLE, MARKER_OBJECT)
        with self.assertRaisesRegex(ValueError, 'choose the actual dictionary sense'):
            self.check('solo, marker', vocabulary)
        self.check('solo, marker', select_definition(vocabulary, 'marker', MARKER_OBJECT['category']))
        with self.assertRaisesRegex(ValueError, 'needs an actual user'):
            self.check('solo, marker', select_definition(vocabulary, 'marker', MARKER_STYLE['category']))

    def test_user_or_adopted_source_must_hold_the_exact_quote(self):
        quote = 'Render the character as an oil painting.'
        intent = {'selection': {'chosen_by': 'user', 'basis': {'kind': 'user-request', 'quote': quote}},
                  'prompt_expression': 'oil_paint'}
        sources = {'request': {'text': 'Use the same coat. ' + quote}, 'source': None}
        self.check('solo, oil_paint', searched('oil_paint', OIL), intent=intent, sources=sources)
        with self.assertRaisesRegex(ValueError, 'needs an actual user'):
            self.check('solo, oil_paint', searched('oil_paint', OIL),
                       sources={'request': {'text': 'Do not use oil paint in this image.'}, 'source': None})
        with self.assertRaisesRegex(ValueError, 'basis quote must occur'):
            self.check('solo, oil_paint', searched('oil_paint', OIL), intent=intent)
        intent['selection']['chosen_by'] = 'agent'
        intent['selection']['basis'].update(kind='adopted-source', source='adopted-finish')
        sources = {'request': None, 'source': {'id': 'adopted-finish', 'text': quote}}
        self.check('solo, oil_paint', searched('oil_paint', OIL), intent=intent, sources=sources)
        sources['source']['id'] = 'unrelated-source'
        with self.assertRaisesRegex(ValueError, 'basis quote must occur'):
            self.check('solo, oil_paint', searched('oil_paint', OIL), intent=intent, sources=sources)

    def test_agent_selected_rendering_cannot_claim_a_direct_user_selection(self):
        quote = 'Give the guard a solemn presence.'
        intent = {'selection': {'chosen_by': 'agent', 'basis': {'kind': 'user-request', 'quote': quote}},
                  'prompt_expression': 'oil paint'}
        sources = {'request': {'text': quote}, 'source': None}
        with self.assertRaisesRegex(ProductionError, 'user-request rendering basis.*selected by the user') as refused:
            self.check('solo, oil paint', searched('oil paint', OIL), intent=intent, sources=sources)
        self.assertEqual(refused.exception.diagnostic.code, 'TAG_PROMPT_PROBLEM')
        self.assertIn('keep only the operation', refused.exception.diagnostic.required_action)

    def test_selected_mixed_treatment_covers_base_and_regional_expressions(self):
        quote = 'Paint the scene in oils and draw the inset map with marker.'
        intent = {'selection': {'chosen_by': 'agent', 'basis': {
            'kind': 'adopted-source', 'source': 'selected-treatment', 'quote': quote}},
            'prompt_expression': 'oil paint',
            'regional_overrides': [{'prompt_expression': 'marker'}]}
        sources = {'request': None, 'source': {'id': 'selected-treatment', 'text': quote}}
        vocabulary = searched('oil paint', OIL)
        vocabulary['entries'].extend(searched('marker', MARKER_STYLE)['entries'])
        self.check('oil paint, inset map, marker', vocabulary, intent=intent, sources=sources)
        intent['regional_overrides'].clear()
        with self.assertRaisesRegex(ValueError, "rendering tag 'marker'"):
            self.check('oil paint, inset map, marker', vocabulary, intent=intent, sources=sources)

    def test_exact_model_rating_is_not_a_style_homonym(self):
        general = searched('general', definition('General', 'rendering', 'rendering-treatment'),
                           definition('general', 'rating-terms'))
        self.check('general, solo', general, rating='general')
        with self.assertRaisesRegex(ValueError, 'choose the actual dictionary sense'):
            self.check('general, solo', general)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
