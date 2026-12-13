"""Selected model defaults, exact user evidence, and approved image requests."""
from __future__ import annotations

import copy
import unittest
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
        for width, height in ((832, 1216), (1216, 832), (1024, 1024)):
            values = {'width': width, 'height': height}
            exact = policy.bound_parameters(bound, values)
            self.assertEqual(exact, {**values, 'CFGScale': 6, 'steps': 30})
            self.assertEqual(policy.bound_parameters(bound, exact, require_present=True), exact)
        with self.assertRaisesRegex(ValueError, 'width and height together'):
            policy.bound_parameters(bound, {'height': 1216})

    def test_user_size_requires_actual_acquired_request_and_exact_dimensions(self):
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

    def test_rating_requires_an_exact_model_choice_without_a_default(self):
        chosen = selection()
        rules = chosen['policy']['content_rating']
        for default in rules['values']:
            rules['default'] = default
            for intent in (None, {}, {'rating': 'questionable'}, {'rating': ['general']}, {'rating': ' General '}):
                with self.subTest(default=default, intent=intent), self.assertRaises(ProductionError) as refused:
                    policy.rating_choice(chosen, intent)
                repair = refused.exception.diagnostic.as_dict()
                self.assertEqual(repair['pointer'], '/rating')
                self.assertEqual(repair['actual'], [intent['rating']] if intent else [])
                self.assertEqual(repair['expected'], rules['values'])
                self.assertIn('render_intent.rating', repair['required_action'])
        self.assertIsNone(policy.rating_choice(None, {}))
        with self.assertRaisesRegex(ValueError, 'no content rating control'):
            policy.rating_choice(None, {'rating': 'general'})

    def test_controls_survive_recommendation_merge_and_preserve_authored_text(self):
        from generation_payload_builder import prepare_text_transports
        chosen = selection()
        record = {'recommended_positive_prompt': 'fine detail, clear lines',
                  'recommended_negative_prompt': 'lowres', 'recommendation_merge_mode': 'tag-list',
                  'negative_transport_mode': 'separate-field', 'supports_negative_prompt': True}
        for choice in chosen['policy']['content_rating']['values']:
            for prefix in ('', 'fine detail, clear lines, '):
                intent = {'rating': choice}
                channels = {'prompt': {'text': prefix + 'solo, mechanic'},
                            'negative_prompt': {'text': 'extra arms'},
                            'integrated_prompt': {'text': 'solo, mechanic, oily apron'},
                            'native_negative': {'text': ''}}
                original = copy.deepcopy(channels)
                rendered = policy.render_channels(channels, chosen, intent, syntax='sdEmbeds',
                    recommended_positive=record['recommended_positive_prompt'])
                self.assertEqual(channels, original)
                self.assertEqual(rendered['integrated_prompt'], choice + ', solo, mechanic, oily apron')
                result = prepare_text_transports(model_id='synthetic', model_record=record,
                    weighting_syntax='sdEmbeds', **rendered)
                self.assertEqual(result['selected_prompt'], 'fine detail, clear lines, ' + choice + ', solo, mechanic')
                self.assertEqual(result['selected_negative'], 'lowres, extra arms')
                self.assertEqual(policy.verify_rating(result['selected_prompt'], result['selected_negative'],
                                                      chosen, intent, syntax='sdEmbeds'), choice)

    def test_terminal_line_endings_are_removed_throughout_the_model_request(self):
        record = {'recommended_positive_prompt': 'fine detail, clear lines',
                  'recommended_negative_prompt': 'lowres', 'recommendation_merge_mode': 'tag-list',
                  'negative_transport_mode': 'separate-field', 'supports_negative_prompt': True}
        from generation_payload_builder import prepare_text_transports
        rendered = policy.render_channels({
            'prompt': {'text': 'fine detail, clear lines, solo\r\n'},
            'negative_prompt': {'text': 'extra arms\n\n'},
            'integrated_prompt': {'text': 'solo\r'},
            'native_negative': {'text': '\r\n'}}, selection(), {'rating': 'general'}, syntax='sdEmbeds',
            recommended_positive=record['recommended_positive_prompt'])
        result = prepare_text_transports(model_id='synthetic', model_record=record,
            weighting_syntax='sdEmbeds', **rendered)
        self.assertEqual(result['selected_prompt'], 'fine detail, clear lines, general, solo')
        self.assertEqual(result['selected_negative'], 'lowres, extra arms')
        self.assertEqual(rendered['integrated_prompt'], 'general, solo')
        self.assertEqual(rendered['native_negative'], '')
        image_input.check_delivery({'prompt_field': ['positivePrompt']}, {'positivePrompt': 'solo'}, 'solo\r\n')

    def test_exact_rating_forms_in_any_source_are_conflicts(self):
        chosen = selection()
        chosen['policy']['content_rating']['recognized_terms'] = ['rating: general', 'rating: sensitive']
        for name in ('prompt', 'integrated_prompt', 'negative_prompt', 'native_negative'):
            for text in ('general', 'general, sensitive', '(explicit:0.7)', 'NSFW', 'questionable',
                         'rating: general', 'rating: sensitive'):
                with self.subTest(name=name, text=text), self.assertRaises(ProductionError) as refused:
                    policy.render_channels({name: {'text': text}}, chosen, {'rating': 'general'},
                        syntax='sdEmbeds', dialect={'rating_terms': ['questionable']},
                        sources={name: {'file': name + '.txt'}})
                repair = refused.exception.diagnostic.as_dict()
                self.assertEqual(repair['file'], name + '.txt')
                self.assertTrue(repair['actual'])
                self.assertIn(name, repair['message'])
        neutral = {'prompt': {'text': 'general store, sensitive eyes'}, 'negative_prompt': {'text': 'extra arms'}}
        self.assertEqual(policy.render_channels(neutral, chosen, {'rating': 'nsfw'}, syntax='literal'),
                         {'prompt': 'nsfw, general store, sensitive eyes', 'negative_prompt': 'extra arms'})
        self.assertEqual(policy.render_channels({'prompt': {'text': 'general'}}, None, {}, syntax='literal'),
                         {'prompt': 'general'})

    def test_final_rating_must_match_after_all_transports(self):
        for text, negative in (('solo', ''), ('nsfw, solo', ''), ('general, general', ''),
                               ('(general:1.2), solo', ''), ('general, solo', 'explicit')):
            with self.subTest(text=text, negative=negative), self.assertRaises(ProductionError):
                policy.verify_rating(text, negative, selection(), {'rating': 'general'}, syntax='sdEmbeds')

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
        self.assertIn('`general`, `sensitive`', published['rating_guidance'])
        self.assertIn('render_intent.rating', published['rating_guidance'])
        self.assertNotIn('rating: general', published['rating_guidance'])
        self.assertIn('width and height together', published['resolution_guidance'])

    def test_external_rating_repair_names_the_authored_positive_source_and_native_values(self):
        chosen = selection()
        chosen['policy']['content_rating']['recognized_terms'] = ['rating: general']
        external = {'authoring_policy': policy.binding(chosen, offering()),
                    'render_intent': {'rating': 'sensitive'}, 'file': 'request.json',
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
                with self.assertRaisesRegex(ProductionError, 'prompt contains a rating tag') as refused:
                    image_input.resolve_request_text(plan, external, request, prompt='rating: general, solo',
                                                     prompt_source=source)
                repair = refused.exception.diagnostic.as_dict()
                self.assertEqual((repair['code'], repair['file'], repair['pointer']),
                                 ('INPUT_CONSISTENCY_ERROR', source['file'], pointer))
                self.assertEqual(repair['actual'], ['rating: general'])
                self.assertEqual(repair['expected'], ['general', 'sensitive', 'nsfw', 'explicit'])
                self.assertIn('render_intent.rating', repair['required_action'])
        with self.assertRaisesRegex(ProductionError, 'negative_prompt') as refused:
            image_input.resolve_request_text(plan, external, request, prompt='solo')
        repair = refused.exception.diagnostic.as_dict()
        self.assertEqual((repair['file'], repair['pointer']), ('request.json', '/negativePrompt'))
        accepted, _ = image_input.resolve_request_text(plan, external, {**request, 'negativePrompt': 'lowres'},
                                                      prompt='solo')
        self.assertEqual(accepted, {**request, 'positivePrompt': 'sensitive, solo', 'negativePrompt': 'lowres'})
        self.assertEqual(request['positivePrompt'], 'Unused native draft slot.')

    def test_external_resolution_binds_rating_to_original_delivery(self):
        external = {'authoring_policy': policy.binding(selection(), offering()),
                    'prompt_field': ['positivePrompt'], 'negative_field': None, 'reference_fields': []}
        model = {'prompt_input': prompt_input('tag-based', vocabularies=('test-vocabulary',)),
                 'prompt_dialect': 'test-family'}
        plan = {'model': model, 'references': []}
        original = {'positivePrompt': 'solo'}
        with self.assertRaisesRegex(ProductionError, 'render_intent.rating'):
            image_input.resolve_request_text(plan, external, original, prompt_source={'file': 'prompt.txt'})
        self.assertEqual(original, {'positivePrompt': 'solo'})
        external['render_intent'] = {'rating': 'nsfw'}
        prompt = 'solo, mechanic'
        exact, rendered = image_input.resolve_request_text(plan, external, original, prompt=prompt)
        self.assertEqual(exact['positivePrompt'], 'nsfw, ' + prompt)
        self.assertEqual(rendered['channels']['prompt']['source_text'], prompt)
        external['reference_text'] = rendered
        self.assertEqual(image_input.resolve_request_text(plan, external, exact, prompt=prompt), (exact, rendered))
        with self.assertRaisesRegex(ValueError, 'consumed reference source'):
            image_input.resolve_request_text(plan, external, {'positivePrompt': 'sensitive, solo'})
        external['render_intent']['rating'] = 'general'
        with self.assertRaisesRegex(ValueError, 'consumed reference source'):
            image_input.resolve_request_text(plan, external, exact)



if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
