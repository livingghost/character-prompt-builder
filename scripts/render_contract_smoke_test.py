#!/usr/bin/env python3
"""Exercise explicit render choices and interface controls without image generation."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import render_contract_lib as r
from render_contract_fixtures import control, intent, profile


class RenderContractTests(unittest.TestCase):
    def setUp(self):
        self.p=profile(seed=True,required={
            'steps':control('required',schema={'type':'integer','minimum':1,'maximum':60},recommendation='steps'),
            'CFGScale':control('required',schema={'type':'number','minimum':0,'maximum':20},recommendation='guidance')})
        self.model={'id':'synthetic-image-model','execution_profile':self.p,
                    'recommended_parameters':{'steps':24,'guidance':5.5},
                    'prompt_input': {
                        'mode': 'descriptive', 'forms': ['natural-language'], 'vocabularies': [],
                        'basis': [{'kind': 'synthetic-fixture', 'source': 'Synthetic render contract fixture.',
                                   'scope': 'model', 'observed_at': '2026-01-01',
                                   'statement': 'The synthetic interface uses descriptive text.'}],
                    }}
        self.prompt='Flat graphic illustration of an observatory.'
        self.intent=intent(self.prompt)

    def compile(self,params=None,**kwargs):
        return r.compile_contract(self.model,None,self.intent,params or {},prompt=self.prompt,reference_count=kwargs.get('reference_count',0))

    def test_public_contract_schema_matches_compiled_plan(self):
        from state_protocol import validate_against_schema
        schema=json.loads((r.ROOT/'schemas/render-contract.schema.json').read_text(encoding='utf-8'))
        intent_schema=json.loads((r.ROOT/'schemas/render-intent.schema.json').read_text(encoding='utf-8'))
        for preset,axes in [('flat-graphic',self.intent['axes']),
                            (None,{'dimensionality':'flat-shapes'}),(None,{})]:
            with self.subTest(preset=preset,axes=axes):
                self.intent.update(preset=preset,axes=copy.deepcopy(axes))
                self.assertEqual(validate_against_schema(self.intent,intent_schema),[])
                self.assertEqual(validate_against_schema(self.compile(),schema),[])
        broken=self.compile();broken['unexpected']=True
        self.assertTrue(validate_against_schema(broken,schema))
        self.intent=r.operation_intent('text-to-image')
        self.assertEqual(validate_against_schema(self.intent,intent_schema),[])
        self.assertEqual(validate_against_schema(self.compile(),schema),[])

    def test_operation_only_keeps_prompt_and_controls_without_rendering_metadata(self):
        self.prompt='An anthropomorphic fox postal worker.'
        self.intent=r.operation_intent('text-to-image')
        original=copy.deepcopy(self.intent)
        plan=self.compile({'CFGScale':4})
        self.assertEqual(plan['intent'],original)
        self.assertEqual(self.intent,original)
        self.assertEqual(plan['prompt_expression'],'')
        self.assertEqual(plan['parameters'],{'steps':24,'CFGScale':4})
        r.verify_contract(plan,intent=original,parameters=plan['parameters'],prompt=self.prompt,
                          record=self.model,reference_count=0)
        self.assertNotIn('  choice:',r.summary(plan))
        self.assertIn('additional rendering declaration: none',r.summary(plan))

    def test_selected_rendering_declaration_remains_complete(self):
        from state_protocol import validate_against_schema
        schema=json.loads((r.ROOT/'schemas/render-intent.schema.json').read_text(encoding='utf-8'))
        for field in r.RENDERING_FIELDS:
            with self.subTest(field=field):
                partial={**r.operation_intent('text-to-image'),field:self.intent[field]}
                with self.assertRaisesRegex(ValueError,'expected exactly'):
                    r.validate_intent(partial)
                self.assertTrue(validate_against_schema(partial,schema))

    def test_cli_creates_a_complete_operation_without_a_style_selection(self):
        import subprocess
        import sys
        result=subprocess.run([sys.executable,str(r.ROOT/'scripts/render_contract.py'),
                               'intent','--mode','text-to-image'],capture_output=True,text=True,encoding='utf-8')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),r.operation_intent('text-to-image'))

    def test_cli_rating_stays_on_the_intent_and_requires_model_support(self):
        import subprocess
        import sys
        run = subprocess.run([sys.executable, str(r.ROOT/'scripts/render_contract.py'), 'intent',
                              '--mode', 'text-to-image', '--rating', 'sensitive'],
                             capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.intent = json.loads(run.stdout)
        self.assertEqual(self.intent, {**r.operation_intent('text-to-image'), 'rating': 'sensitive'})
        with self.assertRaisesRegex(ValueError, 'no content rating control'):
            self.compile()

    def test_compile_owns_one_checked_profile_and_imports_are_still_validated(self):
        from unittest.mock import patch
        with patch.object(r, 'validate_profile', wraps=r.validate_profile) as validate:
            plan = self.compile()
        validate.assert_called_once()
        self.assertEqual(plan['parameters'], {'steps': 24, 'CFGScale': 5.5})
        self.p['modes']['text-to-image']['controls']['steps']['schema']['minimum'] = 30
        self.assertEqual(plan['model_card']['execution_profile']['modes']['text-to-image']
                         ['controls']['steps']['schema']['minimum'], 1)
        imported = copy.deepcopy(plan)
        imported['model_card']['execution_profile']['modes']['text-to-image']['parameter_schema']['unsupported'] = True
        imported['profile_sha256'] = r.digest(imported['model_card'])
        with self.assertRaisesRegex(ValueError, 'unsupported schema constraints'):
            r.verify_contract(imported, intent=self.intent, parameters=plan['parameters'],
                              prompt=self.prompt, reference_count=0)
        with self.assertRaisesRegex(ValueError, 'unsupported schema constraints'):
            r.resolve_parameters(self.model, imported['model_card']['execution_profile'], 'text-to-image', {})

    def test_wire_preserves_explicit_number_representation(self):
        plan=self.compile({'CFGScale':4.0})
        wire={**plan['parameters'],'seed':3,'numberResults':1}
        r.check_wire(plan,wire,seed=3,count=1)
        with self.assertRaisesRegex(ValueError,'differs'):
            r.check_wire(plan,{**wire,'CFGScale':4},seed=3,count=1)

    def test_img2img_cannot_mislabel_style_references_as_source(self):
        self.p['modes']['image-to-image']['media']='references'
        with self.assertRaisesRegex(ValueError,'source-image'):r.validate_profile(self.p)

    def test_upscale_cannot_mislabel_style_references_as_source(self):
        self.p['modes']['upscale']=copy.deepcopy(self.p['modes']['reference-guided'])
        with self.assertRaisesRegex(ValueError,'input-image'):r.validate_profile(self.p)

    def test_card_comparison_does_not_accept_boolean_number_substitution(self):
        self.model['recommended_parameters']['unused']=1
        plan=self.compile();self.model['recommended_parameters']['unused']=True
        with self.assertRaisesRegex(ValueError,'guidance differs'):
            r.verify_contract(plan,intent=self.intent,parameters=plan['parameters'],prompt=self.prompt,record=self.model,reference_count=0)

    def test_wire_seed_must_match_requested_seed(self):
        plan=self.compile();wire={**plan['parameters'],'seed':19,'numberResults':1}
        with self.assertRaisesRegex(ValueError,'dispatch value differs'):
            r.check_wire(plan,wire,seed=3,count=1)

    def test_wire_count_must_match_requested_count(self):
        plan=self.compile();wire={**plan['parameters'],'seed':3,'numberResults':2}
        with self.assertRaisesRegex(ValueError,'dispatch value differs'):
            r.check_wire(plan,wire,seed=3,count=1)

    def test_recommendations_materialize_with_provenance(self):
        plan=self.compile();self.assertEqual(plan['parameters'],{'steps':24,'CFGScale':5.5})
        self.assertEqual(next(x for x in plan['parameter_decisions'] if x['key']=='steps')['status'],'model-recommendation')

    def test_explicit_overrides_win(self):
        self.assertEqual(self.compile({'CFGScale':4})['parameters']['CFGScale'],4)

    def test_missing_profile_blocks(self):
        with self.assertRaisesRegex(ValueError,'profile is missing'):
            r.selected_profile({'id':'unconfigured'},None)

    def test_model_card_preserves_authored_style_and_owns_its_ordering(self):
        self.model.update(prompt_style='Synthetic subject-first wording.',
                          ordering=['subject', 'composition', 'rendering'])
        card = r.model_card(self.model)
        self.assertEqual(card['prompt_style'], self.model['prompt_style'])
        self.assertEqual(card['ordering'], ['subject', 'composition', 'rendering'])
        self.assertNotEqual(card['ordering'], card['execution_profile']['prompt_recipe']['order'])
        card['ordering'].append('environment')
        self.assertEqual(self.model['ordering'], ['subject', 'composition', 'rendering'])
        self.model['ordering'].reverse()
        self.assertEqual(card['ordering'], ['subject', 'composition', 'rendering', 'environment'])

    def test_promptless_upscale_recipe_describes_source_and_scale_without_rendering(self):
        from model_prompt_input_fixtures import prompt_input
        selected = profile()
        selected['prompt_recipe'] = {'order': ['source', 'scale'],
            'guidance': ['Use the source image and the requested scale; this interface has no text input.']}
        mode = copy.deepcopy(selected['modes']['image-to-image'])
        mode['media'] = 'input-image'
        selected['modes'] = {'upscale': mode}
        record = {'id': 'synthetic-no-text-upscaler', 'operation_kind': 'upscale',
            'prompt_input': prompt_input('none'), 'execution_profile': selected,
            'native_scale_factor': 4, 'supported_scale_factors': None}
        card = r.model_card(record)
        self.assertEqual(card['execution_profile']['prompt_recipe']['order'], ['source', 'scale'])
        self.assertEqual(card['native_scale_factor'], 4)
        self.assertIsNone(card['supported_scale_factors'])
        self.assertEqual(card['readiness']['request_check']['status'], 'not-performed')

    def test_mode_is_deliberate(self):
        self.intent['execution_mode']='unknown'
        with self.assertRaises(ValueError):self.compile()

    def test_named_preset_requires_its_complete_axis_envelope(self):
        from state_protocol import validate_against_schema
        del self.intent['axes']['shading']
        with self.assertRaisesRegex(ValueError,'preset axes differ'):self.compile()
        schema=json.loads((r.ROOT/'schemas/render-intent.schema.json').read_text(encoding='utf-8'))
        self.assertTrue(validate_against_schema(self.intent,schema))

    def test_custom_constraints_survive_compile_and_verification_without_defaults(self):
        original_parameters=self.compile()['parameters']
        self.intent['preset']=None
        self.intent['selection']={'chosen_by':'user','reason':'The fixture author chose these constraints.'}
        for axes in ({},{'dimensionality':'flat-shapes','linework':'continuous dark contours'}):
            with self.subTest(axes=axes):
                self.intent['axes']=copy.deepcopy(axes)
                original=copy.deepcopy(self.intent)
                plan=json.loads(r.encoded(self.compile()))
                self.assertEqual(self.intent,original)
                self.assertEqual(plan['intent'],original)
                self.assertEqual(plan['parameters'],original_parameters)
                self.assertEqual(plan['prompt_expression'],self.prompt)
                r.verify_contract(plan,intent=original,parameters=plan['parameters'],
                                  prompt=self.prompt,record=self.model,reference_count=0)
                for key in set(r.AXES)-set(axes):
                    self.assertNotIn('  '+key+':',r.summary(plan))

    def test_custom_constraints_validate_present_keys_and_values(self):
        self.intent['preset']=None
        for axes in (None,[],{'unknown':'value'},{'surface':''},
                     {'surface':'unspecified'},{'surface':None}):
            with self.subTest(axes=axes):
                self.intent['axes']=axes
                for generation in (False,True):
                    with self.assertRaises(ValueError):
                        r.validate_intent(self.intent,for_generation=generation,prompt=self.prompt)

    def test_missing_selection_reason_blocks(self):
        self.intent['selection']['reason']=''
        with self.assertRaises(ValueError):self.compile()

    def test_finish_phrase_must_reach_prompt(self):
        self.intent.update(preset=None,axes={})
        self.intent['prompt_expression']=''
        with self.assertRaisesRegex(ValueError,'render prompt expression'):self.compile()
        self.intent['prompt_expression']='unwritten finish'
        with self.assertRaisesRegex(ValueError,'absent'):self.compile()

    def test_preset_cannot_silently_change_axes(self):
        self.intent['axes']['medium']='photographic'
        with self.assertRaisesRegex(ValueError,'custom intent'):self.compile()

    def test_custom_and_region_specific_finishes(self):
        example=r.ROOT/'examples'/'composed-artifact'
        self.intent=json.loads((example/'study-page-render-intent.json').read_text(encoding='utf-8'))
        self.prompt=(example/'study-page-prompt.txt').read_text(encoding='utf-8')
        plan=self.compile()
        self.assertEqual(plan['intent'],self.intent)
        self.assertEqual(plan['intent']['selection']['chosen_by'],'agent')
        for region in self.intent['regional_overrides']:
            with self.subTest(region=region['region']):
                incomplete=self.prompt.replace(region['prompt_expression'],'',1)
                with self.assertRaises(ValueError):
                    r.compile_contract(self.model,None,self.intent,{},prompt=incomplete,reference_count=0)

    def test_custom_base_preserves_a_local_constraint_and_its_exact_expression(self):
        expression='Give the telescope crisp doubled outlines.'
        self.intent.update(preset=None,axes={})
        region={'region':'telescope','axes':{'linework':'crisp doubled outlines'},
                'reason':'The fixture author selected the telescope contour.',
                'prompt_expression':expression}
        self.intent['regional_overrides']=[region]
        self.prompt+=' '+expression
        plan=self.compile()
        self.assertEqual(plan['intent']['axes'],{})
        self.assertEqual(plan['intent']['regional_overrides'],[region])
        with self.assertRaisesRegex(ValueError,'regional render expression is absent'):
            r.compile_contract(self.model,None,self.intent,{},
                               prompt=self.intent['prompt_expression'],reference_count=0)
        region['axes']={}
        with self.assertRaisesRegex(ValueError,'regional override must name known render axes'):
            self.compile()

    def test_upscale_retains_source_requirement_without_a_rendering_declaration(self):
        self.p['modes']['upscale']=copy.deepcopy(self.p['modes']['image-to-image'])
        self.p['modes']['upscale']['media']='input-image'
        self.intent=r.operation_intent('upscale')
        self.prompt=''
        plan=self.compile(reference_count=1)
        self.assertEqual(plan['intent'],self.intent)
        self.assertEqual(plan['prompt_expression'],'')
        self.prompt='Reduce compression artifacts.'
        self.assertEqual(self.compile(reference_count=1)['intent'],self.intent)
        with self.assertRaisesRegex(ValueError,'requires source/reference media'):
            self.compile()

    def test_range_is_not_a_value(self):
        self.model['recommended_parameters']['guidance']=[4,6]
        with self.assertRaisesRegex(ValueError,'range'):self.compile()
        self.assertEqual(self.compile({'CFGScale':4})['parameters']['CFGScale'],4)

    def test_no_recommendation_does_not_mean_default(self):
        del self.model['recommended_parameters']['steps']
        with self.assertRaisesRegex(ValueError,'required explicit'):self.compile()

    def test_inapplicable_controls_are_not_sent(self):
        plan=self.compile();self.assertNotIn('strength',plan['parameters'])
        with self.assertRaisesRegex(ValueError,'not-applicable'):self.compile({'strength':0.7})

    def test_wrong_parameter_case_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'undeclared'):self.compile({'cfgScale':4})

    def test_backend_managed_controls_refuse_fabricated_values(self):
        self.p['modes']['text-to-image']['controls']['seed']=control('backend-managed',binding='dispatch-seed')
        plan=self.compile()
        with self.assertRaises(r.ParameterErrors) as caught:r.dispatch_values(plan,seed=3,count=1)
        [problem] = caught.exception.problems
        self.assertEqual(problem['status'], 'backend-managed')
        self.assertIn('authoring.generation.seed', problem['required_action'])
        self.assertIn('(generation.seed in a direct task) to null', problem['required_action'])

    def test_required_seed_is_explicit(self):
        plan=self.compile()
        with self.assertRaises(r.ParameterErrors) as caught:r.dispatch_values(plan,seed=None,count=1)
        [problem] = caught.exception.problems
        self.assertEqual(problem['status'], 'value-required')
        self.assertIn('authoring.generation.seed', problem['required_action'])
        self.assertIn('(generation.seed in a direct task)', problem['required_action'])
        self.assertEqual(problem['expected'], self.p['modes']['text-to-image']['controls']['seed']['schema'])
        self.assertEqual(r.dispatch_values(plan,seed=12,count=1),(12,1))

    def test_optional_seed_stays_absent_unless_selected(self):
        self.p['modes']['text-to-image']['controls']['seed']['status']='optional'
        plan=self.compile();wire={**plan['parameters'],'numberResults':1}
        self.assertEqual(r.dispatch_values(plan,seed=None,count=1),(None,1))
        decisions=r.check_wire(plan,wire,seed=None,count=1)
        self.assertFalse(next(row for row in decisions if row['key']=='seed')['sent'])
        with self.assertRaisesRegex(ValueError,'differs'):
            r.check_wire(plan,{**wire,'seed':12},seed=None,count=1)
        self.assertEqual(r.dispatch_values(plan,seed=12,count=1),(12,1))
        r.check_wire(plan,{**wire,'seed':12},seed=12,count=1)
        with self.assertRaisesRegex(ValueError,'differs'):
            r.check_wire(plan,wire,seed=12,count=1)

    def test_boolean_not_accepted_as_integer(self):
        with self.assertRaises(ValueError):self.compile({'steps':True})

    def test_non_finite_values(self):
        with self.assertRaises(ValueError):self.compile({'CFGScale':float('nan')})

    def test_references_need_explicit_mode(self):
        with self.assertRaisesRegex(ValueError,'text-only'):self.compile(reference_count=1)
        self.intent['execution_mode']='reference-guided';self.compile(reference_count=1)

    def test_reference_mode_is_not_img2img(self):
        self.intent['execution_mode']='reference-guided'
        with self.assertRaisesRegex(ValueError,'not-applicable'):self.compile({'strength':0.4},reference_count=1)

    def test_img2img_requires_source_and_valid_strength(self):
        self.intent['execution_mode']='image-to-image'
        with self.assertRaises(ValueError):self.compile({'strength':0.4})
        self.compile({'strength':0.4},reference_count=1)
        with self.assertRaises(ValueError):self.compile({'strength':2},reference_count=1)

    def test_target_switch_invalidates_contract(self):
        plan=self.compile();self.model['recommended_parameters']['steps']=25
        with self.assertRaisesRegex(ValueError,'guidance differs'):
            r.verify_contract(plan,intent=self.intent,parameters=plan['parameters'],prompt=self.prompt,record=self.model,reference_count=0)

    def test_compiled_contract_is_recomputed(self):
        plan=self.compile();r.verify_contract(plan,intent=self.intent,parameters=plan['parameters'],prompt=self.prompt,reference_count=0)
        plan['parameter_decisions'][0]['reason']='tampered'
        with self.assertRaisesRegex(ValueError,'inconsistent'):
            r.verify_contract(plan,intent=self.intent,parameters=plan['parameters'],prompt=self.prompt,reference_count=0)

    def test_wire_cannot_add_or_change_a_control(self):
        plan=self.compile();wire={**plan['parameters'],'seed':3,'numberResults':1}
        r.check_wire(plan,wire,seed=3,count=1)
        with self.assertRaisesRegex(ValueError,'unavailable'):r.check_wire(plan,{**wire,'strength':0.7},seed=3,count=1)
        with self.assertRaisesRegex(ValueError,'differs'):r.check_wire(plan,{**wire,'CFGScale':7},seed=3,count=1)

    def test_nested_required_control(self):
        self.p['modes']['text-to-image']['controls'].pop('settings')
        self.p['modes']['text-to-image']['controls']['settings.quality']=control('required',schema={'enum':['draft','final']})
        with self.assertRaises(ValueError):self.compile()
        plan=self.compile({'settings':{'quality':'draft'}});self.assertEqual(plan['parameters']['settings'],{'quality':'draft'})

    def test_alternative_geometry_is_explicit(self):
        mode=self.p['modes']['text-to-image']
        mode['parameter_schema']={'oneOf':[{'required':['width','height'],'not':{'required':['size']}},{'required':['size'],'not':{'anyOf':[{'required':['width']},{'required':['height']}]}}]}
        with self.assertRaises(ValueError):self.compile()
        self.compile({'width':896,'height':1152});self.compile({'size':'896x1152'})
        with self.assertRaises(r.ParameterErrors) as caught:self.compile({'width':896})
        [problem] = caught.exception.problems
        self.assertIsNone(problem['parameter'])
        self.assertEqual(problem['expected'], mode['parameter_schema'])
        self.assertIn('Correct the combination of authored parameters', problem['required_action'])

    def test_package_cli_failure_keeps_parameter_repairs_and_combined_root(self):
        import contextlib
        import io
        from production_binding import report_failure
        self.p['modes']['text-to-image']['parameter_schema'] = {'dependentRequired': {'height': ['width']}}
        for parameters, pointer in (({'width': 'wide'}, '$.width'), ({'height': 1024}, '$')):
            with self.subTest(parameters=parameters):
                with self.assertRaises(r.ParameterErrors) as caught:
                    self.compile(parameters)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    status = report_failure(caught.exception, phase='package-construction')
                self.assertEqual(status, 2)
                result = json.loads(output.getvalue())
                self.assertFalse(result['ok'])
                [diagnostic] = result['diagnostics']
                [problem] = caught.exception.problems
                self.assertEqual(diagnostic['pointer'], pointer)
                self.assertEqual(diagnostic['status'], 'schema-invalid')
                self.assertEqual(diagnostic['required_action'], problem['required_action'])
                self.assertEqual(diagnostic['expected'], problem['expected'])

    def test_profile_schema_defaults_are_refused(self):
        self.p['modes']['text-to-image']['controls']['steps']['schema']['default']=30
        with self.assertRaisesRegex(ValueError,'defaults'):self.compile()

    def test_preset_axes_are_generic(self):
        choices=r.presets();self.assertGreaterEqual(len(choices),10)
        for preset in choices.values():self.assertEqual(set(preset['axes']),set(r.AXES))

    def test_display_includes_prompt_guidance(self):
        self.model['recommended_positive_prompt']='Explicit synthetic quality cue.'
        card=r.model_card(self.model);self.assertIn('prompt_recipe',card['execution_profile'])
        self.assertEqual(card['recommended_positive_prompt'],'Explicit synthetic quality cue.')
        self.assertIn('strength: not-applicable',r.summary(self.compile()))

    def test_saved_sorted_json_reverifies(self):
        plan=json.loads(r.encoded(self.compile()))
        r.verify_contract(plan,intent=self.intent,parameters=plan['parameters'],prompt=self.prompt,record=self.model,reference_count=0)

    def test_seed_and_count_dispositions_are_required(self):
        del self.p['modes']['text-to-image']['controls']['seed']
        with self.assertRaisesRegex(ValueError,'disposition'):self.compile()

    def test_nested_schema_defaults_do_not_run(self):
        self.p['modes']['text-to-image']['controls']['settings']['schema']={'type':'object','properties':{'quality':{'type':'string','default':'high'}}}
        with self.assertRaisesRegex(ValueError,'defaults'):self.compile()

    def test_literal_default_property_is_not_schema_default(self):
        self.p['modes']['text-to-image']['controls']['settings']['schema']={'const':{'default':'authored'}}
        self.compile({'settings':{'default':'authored'}})

    def test_unknown_schema_keyword_is_not_silently_ignored(self):
        self.p['modes']['text-to-image']['controls']['steps']['schema']['unimplementedMaximum']=6
        with self.assertRaisesRegex(ValueError,'unsupported'):self.compile()

    def test_combined_mode_schema_defaults_are_refused(self):
        self.p['modes']['text-to-image']['parameter_schema']={'properties':{'width':{'default':100}}}
        with self.assertRaisesRegex(ValueError,'defaults'):self.compile()

    def test_reference_count_is_not_a_boolean(self):
        self.intent['execution_mode']='reference-guided'
        with self.assertRaisesRegex(ValueError,'nonnegative integer'):self.compile(reference_count=True)

    def test_required_img2img_control_has_no_implicit_denoise(self):
        self.p['modes']['image-to-image']['controls']['strength']['status']='required'
        self.intent['execution_mode']='image-to-image'
        with self.assertRaisesRegex(ValueError,'required explicit'):self.compile(reference_count=1)
        self.compile({'strength':0.35},reference_count=1)

    def test_wire_layout_cannot_introduce_undeclared_settings(self):
        plan=self.compile();wire={**plan['parameters'],'seed':3,'numberResults':1,'unselectedTuning':6}
        layout={'fields':[{'field':['unselectedTuning'],'kind':'parameter'}]}
        with self.assertRaisesRegex(ValueError,'undeclared'):r.check_wire(plan,wire,layout,seed=3,count=1)

    def test_wire_rejects_boolean_integer_substitution(self):
        self.p['modes']['text-to-image']['controls']['toggle']=control(schema={'type':['boolean','integer']})
        plan=self.compile({'toggle':True});wire={**plan['parameters'],'seed':3,'numberResults':1,'toggle':1}
        with self.assertRaisesRegex(ValueError,'differs'):r.check_wire(plan,wire,seed=3,count=1)

    def test_dual_media_interface_follows_selected_mode(self):
        from model_contract import generation_media_counts
        offered={'request_keys':{'reference images':['refs'],'seed image':['seedImage']}}
        self.assertEqual(generation_media_counts(offered,1,media_role='seed-image'),{'seed image':1})
        self.assertEqual(generation_media_counts(offered,1,media_role='references'),{'reference images':1})
        with self.assertRaises(ValueError):generation_media_counts(offered,2,media_role='seed-image')

    def test_unavailable_count_does_not_invent_a_batch(self):
        self.p['modes']['text-to-image']['controls']['numberResults']=control('backend-managed',binding='dispatch-count')
        plan=self.compile()
        with self.assertRaisesRegex(ValueError,'invented batch'):r.dispatch_values(plan,seed=3,count=2)

    def problems(self, action):
        with self.assertRaises(r.ParameterErrors) as caught:action()
        return {(item['parameter'],item['status']) for item in caught.exception.problems}

    def test_each_parameter_problem_names_its_status_and_code(self):
        self.model['recommended_parameters']['guidance']=[4,6]
        found=self.problems(lambda:self.compile({'cfgScale':4,'strength':0.7,'seed':3}))
        self.assertEqual(found,{('cfgScale','undeclared'),('strength','not-applicable'),('seed','dispatch-option'),
                                ('CFGScale','range-required')})
        self.assertEqual(self.problems(lambda:r.selected_profile({'id':'unconfigured'},None)),{('execution_profile','profile-missing')})
        self.intent['execution_mode']='upscale'
        self.assertEqual(self.problems(lambda:r.resolve_parameters(self.model,self.p,'upscale',{})),
                         {('execution_profile.modes','mode-not-exposed')})
        self.assertEqual([r.problem_code(status) for status in ('undeclared','not-applicable','backend-managed',
                          'profile-missing','mode-not-exposed','range-required','schema-invalid')],
                         ['CONTROL_NOT_AVAILABLE']*3+['MODEL_PROFILE_MISSING']*2+['INPUT_CONSISTENCY_ERROR']*2)

    def test_authored_parameter_repairs_name_the_action_and_actual_value_contract(self):
        controls = self.p['modes']['text-to-image']['controls']
        controls['height'] = control('required', schema={'type': 'integer', 'minimum': 1})
        controls['managed'] = control('backend-managed')
        controls['taskUUID'] = control('required', schema={'type': 'string'}, binding='dispatch-generated')
        self.model['recommended_parameters']['guidance'] = [4, 6]
        with self.assertRaises(r.ParameterErrors) as caught:
            self.compile({'width': 'wide', 'cfgScale': 7, 'strength': 0.5,
                          'seed': 3, 'managed': 2, 'taskUUID': 'authored-id'})
        problems = {item['parameter']: item for item in caught.exception.problems}
        self.assertEqual(set(problems), {'width', 'height', 'cfgScale', 'strength', 'seed',
                                        'managed', 'taskUUID', 'CFGScale'})
        for key in ('width', 'height'):
            self.assertEqual(problems[key]['expected'], {'type': 'integer', 'minimum': 1})
        self.assertIn('Replace width', problems['width']['required_action'])
        self.assertIn('Supply an explicit height value', problems['height']['required_action'])
        for key in ('cfgScale', 'strength', 'managed', 'taskUUID'):
            self.assertIn('Remove ' + key + ' from authored parameters', problems[key]['required_action'])
        self.assertIn('width', problems['cfgScale']['expected'])
        self.assertNotIn('cfgScale', problems['cfgScale']['expected'])
        self.assertIn('authoring.generation.seed', problems['seed']['required_action'])
        self.assertIn('(generation.seed in a direct task)', problems['seed']['required_action'])
        self.assertIn('the transport generates it', problems['taskUUID']['required_action'])
        self.assertEqual(problems['CFGScale']['recommendation'], [4, 6])
        self.assertEqual(problems['CFGScale']['expected'], {'type': 'number', 'minimum': 0, 'maximum': 20})
        self.assertIn('Choose one explicit CFGScale value', problems['CFGScale']['required_action'])

    def test_measured_basis_names_the_adopted_observed_profile(self):
        from state_protocol import validate_against_schema
        schema=json.loads((r.ROOT/'schemas/model-execution-profile.schema.json').read_text(encoding='utf-8'))
        reference={'path':'resources/observed-profiles/trial/profile.json','sha256':'a'*64}
        self.p['basis']={'kind':'measured','source':'Synthetic adopted trial.','limitations':['One request tuple.']}
        with self.assertRaisesRegex(ValueError,'measured profile basis'):r.validate_profile(self.p)
        self.assertTrue(validate_against_schema(self.p,schema))
        self.p['basis']['observed_profile']=reference
        r.validate_profile(self.p);self.assertEqual(validate_against_schema(self.p,schema),[])
        self.assertEqual(r.observed_profile_reference(self.p),reference)
        for path in ('../profile.json','resources\\profile.json','/resources/profile.json'):
            self.p['basis']['observed_profile']={**reference,'path':path}
            with self.subTest(path=path),self.assertRaisesRegex(ValueError,'inside the pack'):r.validate_profile(self.p)
        self.p['basis']={'kind':'provider-documentation','source':'Synthetic provider page.','limitations':[],
                         'observed_profile':reference}
        with self.assertRaisesRegex(ValueError,'profile basis'):r.validate_profile(self.p)
        self.assertTrue(validate_against_schema(self.p,schema))



class ExternalPackGuidanceTests(unittest.TestCase):
    """Use an isolated, synthetic pack to exercise public model-reading paths."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        from pathlib import Path
        from pack_manager import write_lock
        cls.temp = tempfile.TemporaryDirectory(prefix='cpb-external-guidance-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.pack = cls.root / 'external-content'
        cls.pack_id = '0190c000-0000-7000-8000-000000000088'
        cls.alias = 'external sample engine'
        cls.model_id = 'fixture-external-renderer'
        cls.model = {
            'id': cls.model_id, 'label': 'External renderer fixture',
            'aliases': [cls.alias], 'operation_kind': 'generation',
            'prompt_style': 'Explicitly synthetic instruction text.',
            'prompt_dialect': 'external-family',
            'prompt_input': {
                'mode': 'tag-based', 'forms': ['tags'], 'vocabularies': ['external-vocabulary'],
                'basis': [{'kind': 'synthetic-fixture', 'source': 'Synthetic external model fixture.',
                           'scope': 'model', 'observed_at': '2026-01-01',
                           'statement': 'The synthetic model selects the external-family vocabulary workflow.'}],
            },
            'ordering': ['rendering', 'subject', 'composition'],
            'supports_negative_prompt': True, 'negative_transport_mode': 'separate-field',
            'negative_transport_notes': 'Synthetic independent negative channel.',
            'recommended_parameters': {'steps': 17, 'guidance': 3.5},
            'recommended_positive_prompt': 'Synthetic external positive cue.',
            'recommended_negative_prompt': 'Synthetic external exclusion.',
            'recommendation_merge_mode': 'advisory-only',
            'search_terms': [{'phrase': cls.alias, 'facet': 'model', 'weight': 1.0, 'source': 'author'}],
            'offerings': [],
            'execution_profile': profile(text_only=True, seed=True, required={
                'steps': control('required', schema={'type':'integer', 'minimum':1}, recommendation='steps'),
                'CFGScale': control('required', schema={'type':'number', 'minimum':0}, recommendation='guidance'),
            }),
        }
        offered = copy.deepcopy(cls.model)
        offered['id'] = 'fixture-external-offered'
        offered['aliases'] = []
        del offered['execution_profile']
        offered['offerings'] = [{
            'service': 'synthetic-service', 'model_identifier': 'synthetic:renderer',
            'request_keys': {'prompt': ['positivePrompt']}, 'constraints': {},
            'observed_at': '2026-01-01', 'execution_profile': copy.deepcopy(cls.model['execution_profile']),
        }]
        unconfigured = copy.deepcopy(cls.model)
        unconfigured['id'] = 'fixture-external-unconfigured'
        unconfigured['aliases'] = []
        del unconfigured['execution_profile']
        documented = copy.deepcopy(offered)
        documented['id'] = 'fixture-external-documented'
        documented['offerings'][0]['execution_profile']['basis'] = {
            'kind': 'provider-documentation', 'source': 'Synthetic provider parameter page.',
            'limitations': ['A provider statement, not a measured request.']}
        cls.write(cls.pack / 'pack.json', {
            'pack_id': cls.pack_id, 'name': 'External guidance fixture', 'release': '2026.01.01.1',
            'description': 'Synthetic model guidance, with no provider claims.',
            'content': {'record_globs': ['records/**/*.json'], 'resource_globs': ['resources/**/*'],
                        'resource_bindings': {'prompt-dialects': 'resources/dialects.json',
                                              'prompt-writing-guide': 'resources/guide.json'}},
            'capabilities': ['model-adapters'], 'dependencies': [], 'optional_dependencies': [],
            'replaces': [], 'license': 'GPL-3.0-only',
        })
        cls.write(cls.pack / 'resources/dialects.json', {
            'format': 'character-prompt-builder-prompt-dialects', 'name':'External fixture family',
            'description':'Synthetic wording family.',
            'dialects':[{'id':'external-family', 'name':'External family', 'description':'Synthetic grammar.',
                         'vocabularies': ['external-vocabulary'],
                         'tag_separator': ', ', 'block_order':['rendering','subject']}],
        })
        cls.write(cls.pack / 'resources/guide.json', {
            'format':'character-prompt-builder-prompt-writing-guide', 'name':'External fixture guide',
            'description':'Synthetic guide.', 'sections':[
                {'id':'external-rule', 'title':'External rule', 'dialects':['external-family'],
                 'rules':['Synthetic rule selected from the same pack as the model.']},
            ],
        })
        # Two measured claims the card must not show: one names no file, one names a file that is no adopted profile.
        import hashlib
        measured = []
        for name, path in (('missing', 'resources/observed-profiles/absent/profile.json'),
                           ('mislabelled', 'resources/dialects.json')):
            record = copy.deepcopy(offered)
            record['id'] = 'fixture-external-' + name
            target = cls.pack / path
            digest = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else 'b' * 64
            record['offerings'][0]['execution_profile']['basis'] = {
                'kind': 'measured', 'source': 'Synthetic claim of a measured request.', 'limitations': [],
                'observed_profile': {'path': path, 'sha256': digest}}
            measured.append(record)
        from model_contract_smoke_test import fixture_models
        upscale = fixture_models()['fixture-restorative-upscaler']
        upscale.update(label='Synthetic native-scale upscaler', native_scale_factor=4,
            supported_scale_factors=None, aliases=[], prompt_style='Source image and explicit scale.',
            ordering=['source', 'scale'], search_terms=[{'phrase': 'synthetic native-scale upscaler',
                'facet': 'model', 'weight': 1.0, 'source': 'author'}],
            offerings=[{'service': name, 'model_identifier': 'synthetic:upscale',
                'request_keys': {'input image': ['inputImage']}, 'constraints': {},
                'observed_at': '2026-01-01'} for name in ('synthetic-service', 'other-service')])
        cls.write(cls.pack / 'records/models.json', {'kind':'model', 'records':[cls.model, offered, unconfigured, documented, upscale, *measured]})
        write_lock(cls.pack)
        for variant, roots, enabled in [('registered',[str(cls.pack)],[cls.pack_id]),
                                         ('extra',[],[cls.pack_id]), ('disabled',[str(cls.pack)],[])]:
            cls.write(cls.root / variant / 'state.json', {
                'pack_roots': roots, 'enabled_packs': enabled,
            })

    @staticmethod
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2)+'\n', encoding='utf-8')

    def selectors(self, variant='registered'):
        base = (self.root / variant).resolve()
        args = ['--state-file',str(base/'state.json'), '--cache-dir',str(base/'cache'),
                '--managed-root',str(base/'managed')]
        if variant == 'extra':
            args += ['--pack-root',str(self.pack.resolve())]
        return args

    def command(self, script, *args, variant='registered', succeeds=True):
        import os
        import subprocess
        import sys
        tail = [*self.selectors(variant),*args] if script == 'catalog_cli.py' else [*args,*self.selectors(variant)]
        process = subprocess.run([sys.executable,'-B',str(r.ROOT/'scripts'/script),*tail],
            cwd=self.root, capture_output=True, text=True, encoding='utf-8', timeout=60,
            env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','NO_COLOR':'1'})
        if succeeds:
            self.assertEqual(process.returncode,0,process.stdout+process.stderr)
        else:
            self.assertNotEqual(process.returncode,0,process.stdout+process.stderr)
        return process

    def check_card(self, card):
        self.assertEqual(card['prompt_style'], self.model['prompt_style'])
        self.assertEqual(card['ordering'], self.model['ordering'])
        self.assertEqual(card['recommended_parameters'], self.model['recommended_parameters'])
        self.assertEqual(card['recommended_positive_prompt'], self.model['recommended_positive_prompt'])
        self.assertEqual(card['recommended_negative_prompt'], self.model['recommended_negative_prompt'])

    def test_catalog_inspection_exposes_external_model_advice(self):
        result = json.loads(self.command('catalog_cli.py','inspect',self.model_id).stdout)
        self.assertEqual(result['source_pack'],self.pack_id)
        self.check_card(result['execution_guidance'][0])

    def test_model_card_resolves_external_alias_and_exact_service(self):
        self.check_card(json.loads(self.command('render_contract.py','model','--model',self.alias).stdout))
        offered = json.loads(self.command('render_contract.py','model','--model','fixture-external-offered',
                                           '--service','synthetic-service').stdout)
        self.check_card(offered)
        self.assertEqual(offered['model_identifier'],'synthetic:renderer')
        self.assertTrue(offered['ready_for_parameter_resolution'])

    def test_compile_cli_keeps_parameter_repairs_and_expected_schema(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory(dir=self.root) as temporary:
            base = Path(temporary)
            self.write(base / 'intent.json', r.operation_intent('text-to-image'))
            self.write(base / 'parameters.json', {'width': 'wide'})
            (base / 'prompt.txt').write_text('synthetic observatory', encoding='utf-8')
            process = self.command('render_contract.py', 'compile', '--model', self.model_id,
                '--intent', str(base / 'intent.json'), '--parameters', str(base / 'parameters.json'),
                '--prompt-file', str(base / 'prompt.txt'), '--reference-count', '0', succeeds=False)
        result = json.loads(process.stdout)
        self.assertEqual(process.returncode, 1)
        self.assertFalse(result['ok'])
        [problem] = result['problems']
        self.assertEqual((problem['parameter'], problem['status']), ('width', 'schema-invalid'))
        self.assertEqual(problem['expected'], {'type': 'integer', 'minimum': 1})
        self.assertIn('Replace width', problem['required_action'])
        self.assertEqual(result['errors'], [problem['message']])

    def test_upscaler_listing_returns_usable_inspection_in_the_same_runtime(self):
        import subprocess
        result = json.loads(self.command('render_contract.py', 'models', '--operation', 'upscale',
            '--service', 'synthetic-service', variant='extra').stdout)
        self.assertEqual(result['resolution_errors'], [])
        self.assertEqual(len(result['models']), 1)
        row = result['models'][0]
        self.assertEqual(row['model'], 'fixture-restorative-upscaler')
        self.assertEqual(row['service'], 'synthetic-service')
        card = row['card']
        self.assertIsNone(card['supported_scale_factors'])
        self.assertEqual(card['native_scale_factor'], 4)
        self.assertFalse(card['ready_for_parameter_resolution'])
        self.assertEqual(card['readiness']['validation_evidence']['status'], 'required')
        self.assertEqual(card['readiness']['request_check']['status'], 'not-performed')
        argv = row['next_action']['argv']
        resolved = [*self.selectors('extra')[:6],
            '--discovery-root', str((r.ROOT / 'packs').resolve()),
            '--discovery-root', str((self.root / 'extra/managed').resolve()),
            '--discovery-root', str(self.pack.resolve())]
        self.assertEqual(argv[-len(resolved):], resolved)
        inspected = subprocess.run(argv, cwd=self.root, capture_output=True, text=True,
            encoding='utf-8', timeout=60)
        self.assertEqual(inspected.returncode, 0, inspected.stdout + inspected.stderr)
        self.assertEqual(json.loads(inspected.stdout), card)

    def test_dialect_and_model_share_registered_or_extra_runtime(self):
        for variant in ('registered','extra'):
            with self.subTest(variant=variant):
                result = json.loads(self.command('prompt_dialect.py','--model',self.alias,variant=variant).stdout)
                self.assertEqual(result['model'],self.model_id)
                self.assertEqual(result['dialect']['id'],'external-family')
                self.assertEqual(result['guide']['dialect'][0]['id'],'external-rule')
                self.check_card(result['execution_guidance'][0])
                for field in ('prompt_style', 'ordering'):
                    self.assertEqual(result['record'][field], result['execution_guidance'][0][field])

    def test_route_reading_shows_external_model_card(self):
        import hashlib
        import subprocess
        cases = [(self.alias, self.model_id, []),
                 ('fixture-external-offered', 'fixture-external-offered', ['--service', 'synthetic-service'])]
        for model, model_id, service in cases:
            with self.subTest(model=model_id, service=service):
                studio = self.root / ('studio-' + model_id)
                studio.mkdir(exist_ok=True)
                output = self.command('execution_routes.py','read','generation','--execution','external','--feature','prompt-dialect',
                    '--model',model,*service,'--root',str(studio)).stdout
                indexed = json.loads(output)
                self.assertEqual(indexed['mode'], 'index')
                self.assertEqual(indexed['body'], [])
                self.assertIsNone(indexed['reading'])
                model_source = next(item for item in indexed['index'] if item['kind'] == 'model')
                self.assertEqual(model_source['path'], 'model-guidance/' + model_id)
                # Split the final model card across two real CLI invocations.
                budget = indexed['remaining_bytes'] - model_source['size'] // 2
                argv = [*indexed['actions']['all']['argv'], '--page-bytes', str(budget)]
                model_bytes = b''
                model_segments = 0
                for page_number in range(64):
                    completed = subprocess.run(argv, cwd=self.root, capture_output=True, text=True,
                        encoding='utf-8', timeout=60)
                    self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
                    result = json.loads(completed.stdout)
                    for body in result['body']:
                        if body['metadata']['kind'] == 'model':
                            model_segments += 1
                            self.assertEqual(body['metadata']['start'], len(model_bytes))
                            model_bytes += body['text'].encode('utf-8')
                            self.assertEqual(body['metadata']['end'], len(model_bytes))
                    if result['reading'] is not None:
                        break
                    argv = result['actions']['continue']['argv']
                else:
                    self.fail('Returned continuation commands did not finish the model-scoped route reading')
                self.assertGreater(page_number, 0)
                self.assertEqual(model_segments, 2)
                self.assertEqual(result['metadata']['route'], 'generation')
                self.assertTrue(result['reading']['key'])
                self.assertIsNone(result['actions']['continue'])
                self.assertEqual(len(model_bytes), model_source['size'])
                self.assertEqual(model_source['sha256'], hashlib.sha256(model_bytes).hexdigest())
                self.assertEqual(result['metadata']['model']['guidance_sha256'], hashlib.sha256(model_bytes).hexdigest())
                cards = json.loads(model_bytes)
                expected = json.loads(self.command('render_contract.py', 'model', '--model', model, *service).stdout)
                self.assertEqual(cards, [expected])
                self.check_card(cards[0])

    def test_missing_profile_keeps_advice_visible_but_blocks_compile(self):
        model = 'fixture-external-unconfigured'
        card = json.loads(self.command('render_contract.py','model','--model',model).stdout)
        self.check_card(card)
        self.assertFalse(card['ready_for_parameter_resolution'])
        prompt = 'Flat graphic observatory.'
        self.write(self.root/'intent.json',intent(prompt))
        self.write(self.root/'parameters.json',{})
        (self.root/'prompt.txt').write_text(prompt,encoding='utf-8')
        result = self.command('render_contract.py','compile','--model',model,'--intent',str(self.root/'intent.json'),
            '--parameters',str(self.root/'parameters.json'),'--prompt-file',str(self.root/'prompt.txt'),
            '--reference-count','0',succeeds=False)
        self.assertIn('execution profile is missing',result.stdout)

    def test_card_shows_provider_documentation_and_never_an_unproven_measurement(self):
        card = json.loads(self.command('render_contract.py','model','--model','fixture-external-documented',
                                        '--service','synthetic-service').stdout)
        self.assertEqual(card['execution_profile']['basis']['kind'],'provider-documentation')
        for model, message in (('fixture-external-missing','missing file'),
                               ('fixture-external-mislabelled','adopted observed request profile')):
            with self.subTest(model=model):
                result = self.command('render_contract.py','model','--model',model,'--service','synthetic-service',succeeds=False)
                self.assertIn(message,result.stdout)
                self.assertNotIn('"kind": "measured"',result.stdout)

    def test_disabled_pack_model_is_not_resolved_from_another_runtime(self):
        for script, args in [('render_contract.py',('model','--model',self.alias)),
                              ('prompt_dialect.py',('--model',self.alias))]:
            with self.subTest(script=script):
                result = self.command(script,*args,variant='disabled',succeeds=False)
                self.assertIn('model',result.stdout+result.stderr)

class RenderPresetOwnershipTests(unittest.TestCase):
    """Rendering definitions belong to one explicitly supplied operation."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='render-preset-inputs-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'config/render-presets.json'
        self.path.parent.mkdir()
        self.document = {'presets': [{'id': 'synthetic', 'label': 'Synthetic definition',
            'axes': {'medium': 'digital-illustration', 'dimensionality': 'flat-shapes',
                     'linework': 'clean', 'shading': 'solid-flat-colors', 'surface': 'matte', 'detail': 'simple'},
            'guidance': 'Synthetic ownership check only.'}]}
        self.path.write_text(json.dumps(self.document), encoding='utf-8')
        patch = mock.patch.object(r, 'ROOT', self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def make(self, owner=None):
        return r.make_intent('synthetic', mode='text-to-image', chosen_by='agent', reason='Synthetic fixture.',
            presentation='A synthetic flat image.', prompt_expression='Flat synthetic image.',render_presets=owner)

    def test_construction_and_its_validation_acquire_the_preset_once(self):
        original = Path.read_bytes
        reads = []
        def read(path):
            reads.append(path)
            return original(path)
        with mock.patch.object(Path, 'read_bytes', read):
            value = self.make()
        self.assertEqual(reads, [self.path])
        self.assertEqual(value['axes'], self.document['presets'][0]['axes'])

    def test_one_owner_supplies_specification_and_render_projection_checks(self):
        import production_spec
        original = Path.read_bytes
        reads = []
        def read(path):
            if path == self.path:
                reads.append(path)
            return original(path)
        owner = r.RenderPresets()
        with mock.patch.object(Path, 'read_bytes', read):
            value = self.make(owner)
            specification = production_spec.draft(model='synthetic', brief='A synthetic robot.',
                subject='robot', kind='robot', render_intent=value, render_presets=owner)
            production_spec.require(specification,render_presets=owner)
            r.validate_intent(value,prompt='Flat synthetic image.',render_presets=owner)
        self.assertEqual(reads, [self.path])
        value['axes']['linework'] = 'altered-private-intent'
        self.assertEqual(owner.read()['synthetic']['axes']['linework'], 'clean')
        with self.assertRaises(TypeError):
            owner.read()['synthetic']['axes']['linework'] = 'altered-definition'

    def test_new_operation_observes_changed_bytes_with_the_same_file_metadata(self):
        owner = r.RenderPresets()
        original = self.make(owner)
        metadata = self.path.stat()
        self.document['presets'][0]['axes']['linework'] = 'rough'
        self.path.write_text(json.dumps(self.document), encoding='utf-8')
        os.utime(self.path, ns=(metadata.st_atime_ns,metadata.st_mtime_ns))
        self.assertEqual(self.path.stat().st_size,metadata.st_size)
        r.validate_intent(original,prompt='Flat synthetic image.',render_presets=owner)
        with self.assertRaisesRegex(ValueError,'preset axes differ'):
            r.validate_intent(original,prompt='Flat synthetic image.',render_presets=r.RenderPresets())
        self.assertEqual(self.make()['axes']['linework'], 'rough')

    def test_acquired_implementation_bytes_have_no_live_fallback(self):
        from builder_inputs import BuilderInputs,FileInput
        acquired = BuilderInputs(self.root, (FileInput('config/render-presets.json', self.path.read_bytes()),))
        self.path.unlink()
        owner = r.RenderPresets(source=acquired)
        with mock.patch.object(Path,'read_bytes',side_effect=AssertionError('Use acquired implementation bytes')):
            value = self.make(owner)
            r.validate_intent(value,prompt='Flat synthetic image.',render_presets=owner)
        missing = r.RenderPresets(source=BuilderInputs(self.root, ()))
        with self.assertRaises(FileNotFoundError):
            missing.read()

    def test_operation_only_and_custom_rendering_need_no_preset_acquisition(self):
        custom = self.make()
        custom['preset'] = None
        with mock.patch.object(r.RenderPresets,'read',side_effect=AssertionError('No selected preset')):
            r.operation_intent('upscale')
            r.validate_intent(custom,prompt='Flat synthetic image.',render_presets=r.RenderPresets())


if __name__=='__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main(verbosity=2)
