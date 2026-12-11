"""Selected model defaults, exact user evidence, and approved image requests."""
from __future__ import annotations

import copy
import unittest
from pathlib import Path
from types import SimpleNamespace

import execution_contract as c
import image_input
import model_authoring_policy as policy
from model_prompt_input_fixtures import prompt_input
from production_diagnostics import ProductionError


def selection() -> dict:
    return {'policy': {'id': 'synthetic-owner-controls',
        'content_rating': {'values': ['general', 'sensitive', 'nsfw', 'explicit'], 'default': 'general'},
        'parameters': {'guidance': {'default': 6, 'recommended_range': [5, 7]},
                       'steps': {'default': 30, 'recommended_range': [30, 40]}},
        'primary_resolution': {'width': 1024, 'height': 1024, 'change': 'user-request'}},
        'source': {'source_pack': 'synthetic', 'path': 'resources/model-authoring-policies.json', 'sha256': 'a' * 64}}


def offering() -> dict:
    return {'parameter_keys': {'guidance': 'CFGScale', 'steps': 'steps'},
            'request_keys': {'width': ['width'], 'height': ['height']}}


def user_source(text: str) -> dict:
    return {'path': 'request.txt', 'sha256': c.digest(text.encode('utf-8')), 'text': text}


class ModelAuthoringPolicyTests(unittest.TestCase):
    def test_policy_is_read_from_selected_model_owner(self):
        expected = selection()
        record = {'id': 'synthetic', 'authoring_policy': expected['policy']['id'],
                  'prompt_input': prompt_input('tag-based', vocabularies=('test-vocabulary',)),
                  'prompt_dialect': 'test-family'}
        raw = c.encoded({'artifact_type': policy.RESOURCE, 'policies': [expected['policy']]})
        fixed = SimpleNamespace(read_resource=lambda name: (expected['source'], raw),
                               model_space=lambda model: '@pack/synthetic')
        self.assertEqual(policy.resolve(record, source=fixed), expected)
        fixed.model_space = lambda model: '@pack/other'
        with self.assertRaisesRegex(ValueError, 'own model-authoring-policies'):
            policy.resolve(record, source=fixed)
        bad = copy.deepcopy(expected['policy'])
        bad['parameters']['steps']['default'] = 60
        with self.assertRaisesRegex(ValueError, 'within its recommended range'):
            policy.validate({'artifact_type': policy.RESOURCE, 'policies': [bad]})

    def test_materialized_defaults_and_editable_sampling(self):
        bound = policy.binding(selection(), offering())
        self.assertEqual(policy.bound_parameters(bound, {}), {'CFGScale': 6, 'steps': 30, 'width': 1024, 'height': 1024})
        self.assertEqual(policy.bound_parameters(bound, {'CFGScale': 6.5, 'steps': 38})['CFGScale'], 6.5)
        with self.assertRaisesRegex(ValueError, 'must include model authoring controls'):
            policy.bound_parameters(bound, {'steps': 30}, require_present=True)
        with self.assertRaisesRegex(ValueError, 'differs from the model default'):
            policy.bound_parameters(bound, {'height': 1216})

    def test_geometry_requires_actual_acquired_request(self):
        resolution = {'quote': 'Use 832 by 1216 pixels.', 'width': 832, 'height': 1216}
        bound = policy.binding(selection(), offering(), resolution=resolution)
        with self.assertRaisesRegex(ValueError, 'acquired user request'):
            policy.bound_parameters(bound, {}, resolution=resolution)
        request = user_source('Draw a mechanic. Use 832 by 1216 pixels.')
        bound = policy.binding(selection(), offering(), resolution=resolution, request=request)
        controls = policy.bound_parameters(bound, {}, resolution=resolution)
        self.assertEqual((controls['width'], controls['height']), (832, 1216))
        with self.assertRaisesRegex(ValueError, 'exact requested dimensions'):
            policy.bound_parameters(bound, {'width': 880}, resolution=resolution)

    def test_rating_default_choices_and_conflicts(self):
        rules = selection()['policy']
        text, choice = policy.rating('solo, mechanic', rules, syntax='sdEmbeds', add_default=True)
        self.assertEqual((text, choice), ('general, solo, mechanic', 'general'))
        for choice in rules['content_rating']['values']:
            original = choice + ', solo, mechanic'
            self.assertEqual(policy.rating(original, rules, syntax='literal'), (original, choice))
        for text in ('general, sensitive, solo', '(general:1.1), solo', 'questionable, solo'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                policy.rating(text, rules, syntax='sdEmbeds',
                    dialect={'rating_terms': ['general', 'sensitive', 'questionable', 'explicit']})

    def test_owner_declared_rating_forms_are_not_kept_beside_an_inserted_default(self):
        rules = selection()['policy']
        rules['content_rating']['recognized_terms'] = ['rating: general', 'rating: sensitive']
        for text in ('rating: general, solo', 'general, rating: general, solo',
                     'rating: sensitive, solo'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                policy.rating(text, rules, syntax='sdEmbeds', add_default=True)
        self.assertEqual(policy.rating('general, solo', rules, syntax='sdEmbeds', add_default=True),
                         ('general, solo', 'general'))

    def test_model_card_distinguishes_native_ratings_from_recognized_alternates(self):
        from render_contract_lib import model_card
        chosen = selection()
        chosen['policy']['content_rating']['values'] = ['general', 'sensitive']
        chosen['policy']['content_rating']['recognized_terms'] = ['rating: general', 'questionable']
        raw = c.encoded({'artifact_type': policy.RESOURCE, 'policies': [chosen['policy']]})
        model = {'id': 'synthetic', 'authoring_policy': chosen['policy']['id'],
                 'prompt_input': prompt_input('tag-based', vocabularies=('test-vocabulary',)),
                 'prompt_dialect': 'test-family'}
        resource = SimpleNamespace(read_resource=lambda name: (chosen['source'], raw),
                                   model_space=lambda model: '@pack/synthetic')
        published = model_card(model, readiness={}, authoring_source=resource)['authoring_policy']
        self.assertEqual(published['policy'], chosen['policy'])
        self.assertIn('`general`, `sensitive` as a standalone, unweighted tag', published['rating_guidance'])
        self.assertIn('recognized_terms detect alternate forms and conflicts', published['rating_guidance'])
        self.assertNotIn('rating: general', published['rating_guidance'])

    def test_external_rating_repair_names_the_authored_positive_source_and_native_values(self):
        chosen = selection()
        chosen['policy']['content_rating']['recognized_terms'] = ['rating: general']
        external = {'authoring_policy': policy.binding(chosen, offering()),
                    'prompt_field': ['positivePrompt'], 'negative_field': ['negativePrompt'],
                    'prompt_syntax': {'default': 'sdEmbeds', 'control': None}, 'reference_fields': []}
        model = {'prompt_input': prompt_input('tag-based', vocabularies=('test-vocabulary',)),
                 'prompt_dialect': 'test-family'}
        plan = {'model': model, 'references': []}
        request = {'positivePrompt': 'Unused native draft slot.', 'negativePrompt': 'rating: general, lowres',
                   'CFGScale': 6, 'steps': 30, 'width': 1024, 'height': 1024}
        for source, pointer in (
            ({'file': 'draft/prompt.txt'}, None),
            ({'file': 'draft/story.json', 'pointer': ['source/prompt', 'positive~candidate']},
             '/source~1prompt/positive~0candidate'),
        ):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ProductionError, 'select one unweighted content rating') as refused:
                    image_input.resolve_request_text(plan, external, request, prompt='rating: general, solo',
                                                     prompt_source=source)
                repair = refused.exception.diagnostic.as_dict()
                self.assertEqual((repair['code'], repair['file'], repair['pointer']),
                                 ('INPUT_CONSISTENCY_ERROR', source['file'], pointer))
                self.assertEqual(repair['actual'], ['rating: general'])
                self.assertEqual(repair['expected'], ['general', 'sensitive', 'nsfw', 'explicit'])
                self.assertIn('Use exactly one of `general`, `sensitive`, `nsfw`, `explicit`', repair['required_action'])
                self.assertIn('standalone, unweighted tag in the positive prompt', repair['required_action'])
        accepted, _ = image_input.resolve_request_text(plan, external, request, prompt='general, solo')
        self.assertEqual(accepted, {**request, 'positivePrompt': 'general, solo'})
        self.assertEqual(request['positivePrompt'], 'Unused native draft slot.')

    def test_external_resolution_binds_rating_to_original_delivery(self):
        external = {'authoring_policy': policy.binding(selection(), offering()),
                    'prompt_field': ['positivePrompt'], 'negative_field': None, 'reference_fields': []}
        model = {'prompt_input': prompt_input('tag-based', vocabularies=('test-vocabulary',)),
                 'prompt_dialect': 'test-family'}
        plan = {'model': model, 'references': []}
        exact, rendered = image_input.resolve_request_text(plan, external, {'positivePrompt': 'solo'})
        self.assertEqual(exact['positivePrompt'], 'general, solo')
        self.assertEqual(rendered['channels']['prompt']['source_text'], 'solo')
        external['reference_text'] = rendered
        self.assertEqual(image_input.resolve_request_text(plan, external, exact, prompt='solo'), (exact, rendered))
        with self.assertRaisesRegex(ValueError, 'consumed reference source'):
            image_input.resolve_request_text(plan, external, {'positivePrompt': 'sensitive, solo'})



if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
