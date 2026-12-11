"""Synthetic schema provenance, exact probes and declared delegation cases."""
import copy
import unittest
from pathlib import Path
import execution_contract as c
import request_contract as rc
import request_validation as rv
import request_scope as scope
from input_evidence import InputEvidence
import request_contract_smoke_test as fixture
from model_prompt_input_fixtures import prompt_input


class ValidationTests(unittest.TestCase):
    def setUp(self):
        fixture.RequestContractTests.setUp(self);self.rendered=fixture.RequestContractTests.seal(self)
        self.reader=InputEvidence(self.root)
        self.schema={'type':'object','properties':{'count':{'type':'integer','minimum':1,'maximum':2},'seed':{'type':'integer'}},'required':['count']}
        self.response=self.save('response.json',{'schema':self.schema})
        self.acquisition={'artifact_type':'schema-acquisition','target':self.target,'source':{'kind':'document','identifier':'Synthetic interface declaration','locator':'schema member'},
            'acquired_at':'2026-01-01T00:00:00Z','response':self.response,'status':{'document_status':'schema-provided'}}
        self.evidence=self.save('acquisition.json',self.acquisition)
        self.contract={'artifact_type':'model-schema-contract','target':self.target,'schema':self.schema,'schema_sha256':c.content_id(self.schema),'response_pointer':'/schema','local_overlay':None}
        self.contract_ref=self.save('contract.json',self.contract)
        self.choices={'mode':'target-schema','contract':'contract.json','evidence':'acquisition.json','execution_policy':None}
    def tearDown(self):self.temp.cleanup()
    def save(self,name,value):return fixture.RequestContractTests.save(self,name,value)
    def build(self):return rv.build_record(self.choices,self.reader,expected_target=self.target,execution=self.execution,rendered=self.rendered)
    def probe(self):
        self.acquisition['status']={'document_status':'schema-not-provided'};self.evidence=self.save('acquisition.json',self.acquisition)
        plan={'artifact_type':'model-trial-plan','target':self.target,'purpose':'request_acceptance','question':'Does this exact synthetic request complete and return one judgeable output?',
            'basis':self.evidence,'reference_schemas':[],'fixed_request_profile':self.rendered['sealed'],
            'change_factor':{'id':'exact-request','statement':'The exact request tuple is the single bounded factor under test.'},
            'fixed_conditions':['Target, request fields, output count, and synthetic input form are fixed by the sealed profile.'],
            'comparison':'Compare the saved provider outcome with the declared exact request and its one expected output.',
            'observation_targets':['Request acceptance and presence of the single returned output.'],
            'decision_method':'Adopt no behavioral claim beyond the exact recorded request and output evidence.',
            'indeterminate_handling':'Retain the trial as inconclusive and do not publish an observed profile.',
            'recommendation_deviation':{'deviates':False,'reason':'The synthetic fixture has no provider sampling recommendation to depart from.'},
            'quantity':{'uses':1,'outputs':1},
            'stop_conditions':['Stop after one request or any malformed, unauthorized, or indeterminate outcome.'],'unknowns':[]}
        self.save('probe.json',plan);self.choices.update(mode='bounded-probe',contract='probe.json');return plan
    def test_01_target_document_matches_its_exact_bytes(self):self.assertEqual(self.build()['unmeasured'],[])
    def test_02_other_target_source_refused(self):
        self.acquisition['target']=dict(self.target,model_identifier='other');self.save('acquisition.json',self.acquisition)
        with self.assertRaises(ValueError):self.build()
    def test_03_schema_modified_from_original_refused(self):
        self.contract['schema']={'type':'string'};self.contract['schema_sha256']=c.content_id(self.contract['schema']);self.save('contract.json',self.contract)
        with self.assertRaises(ValueError):self.build()
    def test_04_response_modified_without_new_hash_refused(self):
        self.save('response.json',{'schema':{'type':'string'}})
        with self.assertRaises(ValueError):self.build()
    def test_05_known_count_constraint_enforced(self):
        self.request['count']=3;self.rendered=fixture.RequestContractTests.seal(self)
        with self.assertRaises(ValueError):self.build()
    def test_06_unimplemented_keyword_is_visible(self):
        self.schema['unevaluatedProperties']=False;self.response=self.save('response.json',{'schema':self.schema});self.acquisition['response']=self.response
        self.save('acquisition.json',self.acquisition);self.contract['schema_sha256']=c.content_id(self.schema);self.save('contract.json',self.contract)
        self.assertTrue(any('unevaluatedProperties' in x['scope'] for x in self.build()['unmeasured']))
    def test_07_unmeasured_cannot_be_deleted(self):
        self.probe();record=self.build();record['unmeasured']=[]
        with self.assertRaises(ValueError):rv.require(record,self.reader,rendered=self.rendered)
    def test_08_probe_is_one_exact_output(self):
        self.probe();record=self.build();self.assertEqual(record['mode'],'bounded-probe')
    def test_09_probe_different_seed_refused(self):
        self.probe();self.request['seed']=9;self.rendered=fixture.RequestContractTests.seal(self)
        with self.assertRaises(ValueError):self.build()
    def test_10_probe_multiple_outputs_refused(self):
        self.request['count']=2;self.rendered=fixture.RequestContractTests.seal(self);self.probe()
        with self.assertRaises(ValueError):self.build()
    def test_11_probe_does_not_require_a_sibling_schema(self):
        plan=self.probe();self.assertEqual(plan['reference_schemas'],[]);self.build()
    def test_12_probe_keeps_current_known_schema_constraints(self):
        self.probe();record=self.build()
        with self.assertRaises(ValueError):rv.require(record,self.reader,rendered=self.rendered,known_schema={'schema':{'type':'object','properties':{'count':{'const':2}}},'overlay':None})
    def test_13_error_word_is_not_http_status(self):
        self.acquisition['source']['kind']='http';self.acquisition['status']={'http_status':None,'transport_outcome':'connection-failed'}
        self.acquisition['source']['identifier']='Synthetic response containing 404';self.save('acquisition.json',self.acquisition)
        with self.assertRaises(ValueError):self.build()
    def test_14_only_successful_http_schema_is_own_schema(self):
        self.acquisition['source']['kind']='http';self.acquisition['status']={'http_status':404,'transport_outcome':'completed'};self.save('acquisition.json',self.acquisition)
        with self.assertRaises(ValueError):self.build()
    def test_15_external_schema_reference_is_not_fetched(self):
        with self.assertRaises(ValueError):rv._schema_shape({'$ref':'https://invalid.example/schema'})
    def test_16_reference_keeps_its_own_target(self):
        other=dict(self.target,model_identifier='source-model');self.acquisition['target']=other;self.evidence=self.save('acquisition.json',self.acquisition)
        basis=self.save('relationship.json',{'declaration':'Synthetic related source, not target support.'})
        value={'artifact_type':'model-schema-reference','target':self.target,'source_target':other,'acquisition':self.evidence,'schema':self.schema,
            'response_pointer':'/schema','relationship':{**basis,'locator':'declaration'}}
        ref=self.save('reference.json',value);self.assertEqual(rv.reference_schema(ref,self.reader)['source_target'],other)
    def test_17_reference_does_not_become_target_schema(self):
        self.contract['artifact_type']='model-schema-reference';self.save('contract.json',self.contract)
        with self.assertRaises(ValueError):self.build()
    def test_18_overlay_cannot_remove_model_constraints(self):
        overlay={'fields':{'model':{'type':'string'}}}
        with self.assertRaises(ValueError):rv.check_schema(self.request,{'schema':self.schema,'overlay':overlay},envelope_fields=[['task_id']])
    def test_19_overlay_preserves_original_declared_envelope_constraint(self):
        found={'schema':{'type':'object','properties':{'task_id':{'const':'required'}}},'overlay':{'fields':{'task_id':{'type':'string'}}}}
        with self.assertRaises(ValueError):rv.check_schema(self.request,found,envelope_fields=[['task_id']])
    def test_20_historical_contract_uses_saved_sources(self):
        record=self.build();saved=copy.deepcopy(self.reader.snapshots)
        for path in self.root.iterdir():path.unlink()
        rv.require(record,InputEvidence(None,snapshots=saved,live=False),rendered=self.rendered)
    def test_21_record_for_other_execution_refused(self):
        record=self.build()
        with self.assertRaises(ValueError):rv.require(record,self.reader,execution=dict(self.execution,transport_sha256='c'*64))
    def test_22_boolean_probe_count_is_not_one_output(self):
        plan=self.probe();plan['fixed_request_profile']['output_count']=True;self.save('probe.json',plan)
        with self.assertRaises(ValueError):self.build()
    def test_restored_acquired_evidence_keeps_its_source_selection_without_result_hashes(self):
        record=self.build()
        self.assertEqual(rv.draft_choices(record,self.reader),self.choices)
    def test_restored_choices_read_the_saved_evidence_when_live_sources_are_gone(self):
        record=self.build();snapshots=copy.deepcopy(self.reader.snapshots)
        for path in self.root.iterdir():path.unlink()
        restored=rv.draft_choices(record,InputEvidence(None,snapshots=snapshots,live=False))
        self.assertEqual(restored,self.choices)
    def test_restored_probe_retains_its_explicit_bounded_scope(self):
        self.probe();record=self.build()
        self.assertEqual(rv.draft_choices(record,self.reader),self.choices)

class OfferingSchemaTests(unittest.TestCase):
    """An active pack's attributed offering schema carries its own scope."""
    def setUp(self):
        fixture.RequestContractTests.setUp(self);self.pack=self.root/'pack';self.pack.mkdir()
        self.reader=InputEvidence(self.root,named_roots={'@pack/p':self.pack})
        self.schema={'type':'object','additionalProperties':False,'required':['model','prompt'],
            'properties':{'model':{'type':'string'},'prompt':{'type':'string'},'negative':{'type':'string'},
                          'count':{'type':'integer','maximum':1},'seed':{'type':'integer'},'images':{'type':'array'}}}
        self.snapshot={'artifact_type':'observed-parameter-schema','model_id':'synthetic-model','service':'synthetic',
            'model_identifier':'synthetic:model','observed_at':'2026-01-01','source':'Synthetic observation','schema':self.schema}
        self.offering={'service':'synthetic','model_identifier':'synthetic:model','observed_at':'2026-01-01','schema_snapshot':'schema.json'}
        self.model={'id':'synthetic-model','operation_kind':'generation',
                    'prompt_input':prompt_input('descriptive')}
        self.snapshot_original=dict(self.snapshot)
        self.write()
        (self.root/'transport.py').write_text('# synthetic transport\n',encoding='utf-8');self.envelope=[*self.layout['management'],self.layout['operation']]
    def tearDown(self):self.temp.cleanup()
    def write(self):(self.pack/'schema.json').write_bytes(c.encoded(self.snapshot))
    def build(self,contract='@pack/p/schema.json',evidence=None):
        return rv.build_record({'mode':'target-schema','contract':contract,'evidence':evidence or contract,'execution_policy':None},
                               self.reader,expected_target=self.target,execution=self.execution)
    def check(self,record=None):
        return rv.require(record or self.build(),self.reader,rendered=fixture.RequestContractTests.seal(self),envelope_fields=self.envelope)
    def derive(self,operations={'generation':'generate'},**changes):
        from types import SimpleNamespace
        from unittest import mock
        self.offering.update(changes)
        transport=SimpleNamespace(OPERATIONS=operations,__file__=str(self.root/'transport.py'))
        with mock.patch('runtime_evidence.model_space',return_value='@pack/p'):
            return rv.from_offering('synthetic-model',self.model,self.offering,{'id':'synthetic'},transport,self.reader)
    def test_01_transport_envelope_is_checked_by_its_layout(self):
        record=self.build();self.assertEqual(self.check(record)['checked'],['target-schema'])
        self.assertTrue(any(x['id']=='parameter-schema-source' and '@pack/p/schema.json' in x['statement'] for x in record['unmeasured']))
    def test_supported_scope_is_retained_in_request_evidence(self):
        self.snapshot['artifact_type'] = 'supported-parameter-schema'
        self.snapshot['selection'] = {'source_schema_sha256': c.content_id(self.schema),
            'statement': 'Synthetic supported scope: a single output with explicitly selected references.'}
        self.write()
        self.execution=rc.execution_hashes({'id':'synthetic'},self.offering,self.root/'transport.py',model=self.model,policy=None)
        record = self.derive()
        checked = self.check(record)
        self.assertEqual(checked['checked'], ['target-schema'])
        self.assertTrue(any(self.snapshot['selection']['statement'] in row['statement']
                            for row in record['unmeasured']))
    def test_02_undeclared_envelope_is_refused(self):
        self.envelope=[]
        with self.assertRaisesRegex(ValueError,'refuses the built request'):self.check()
    def test_03_other_request_field_is_refused(self):
        self.request['extra']='synthetic'
        with self.assertRaisesRegex(ValueError,'refuses the built request'):self.check()
    def test_04_model_constraint_is_kept(self):
        self.request['count']=2
        with self.assertRaisesRegex(ValueError,'refuses the built request'):self.check()
    def test_05_contract_is_its_own_evidence(self):
        (self.pack/'other.json').write_bytes(c.encoded(self.snapshot))
        with self.assertRaisesRegex(ValueError,'own evidence'):self.build(evidence='@pack/p/other.json')
    def test_06_studio_file_is_not_a_pack_observation(self):
        (self.root/'schema.json').write_bytes(c.encoded(self.snapshot))
        with self.assertRaisesRegex(ValueError,'active pack'):self.build('schema.json')
    def test_07_other_service_is_refused(self):
        self.snapshot['service']='other';self.write()
        with self.assertRaisesRegex(ValueError,"records service 'other'"):self.build()
    def test_08_changed_pack_bytes_are_refused(self):
        record=self.build();self.schema['properties']['extra']={};self.write()
        with self.assertRaisesRegex(ValueError,'differ'):rv.require(record,self.reader)
    def test_09_derived_record_equals_the_hand_supplied_one(self):
        self.execution=rc.execution_hashes({'id':'synthetic'},self.offering,self.root/'transport.py',model=self.model,policy=None)
        self.assertEqual(self.derive(),self.build())
    def test_10_stale_snapshot_is_refused(self):
        with self.assertRaisesRegex(ValueError,'does not record this offering'):self.derive(observed_at='2026-02-02')
    def test_standalone_schema_omits_unused_registered_reference_transport(self):
        record = self.derive(reference_instruction_transport={'mode': 'authored-rendition',
            'contract': {'path': 'reference.json', 'sha256': 'a' * 64}})
        self.assertEqual(record['target'], self.target)
        self.assertEqual(record['contract'], record['evidence'])
        self.assertIsNone(record['execution_policy'])
    def test_12_transport_names_its_operation(self):
        with self.assertRaisesRegex(ValueError,'OPERATIONS'):self.derive(operations=None)
    def readers(self):
        """What each reader of the stored file says: pack validation, request building and request validation."""
        import model_contract,pack_manager
        self.reader=InputEvidence(self.root,named_roots={'@pack/p':self.pack})
        found=[pack_manager._snapshot_issues(pack_manager.PackInput.read(self.pack),self.offering,'synthetic-model')]
        for read in (lambda:model_contract.offering_schema(self.offering,self.pack,'synthetic-model'),self.derive):
            try:read();found.append([])
            except ValueError as exc:found.append([str(exc)])
        return found
    def test_13_every_reader_applies_one_contract(self):
        self.assertEqual(self.readers(),[[],[],[]])
        for change,words in (({'model_id':'other-model'},"model_id 'other-model'"),({'notes':'synthetic'},"unexpected properties ['notes']"),
                             ({'artifact_type':'model-schema-contract'},'artifact_type'),({'observed_at':'2026-02-02'},"observed_at '2026-02-02'")):
            with self.subTest(change=change):
                self.snapshot=dict(self.snapshot_original,**change);self.write()
                found=self.readers()
                self.assertTrue(all(len(issues)==1 and words in issues[0] for issues in found),found)
    def test_14_schema_names_the_model_it_describes(self):
        self.offering['request_keys']={'model':['model'],'prompt':['prompt']}
        self.schema['properties']['model']={'const':'synthetic:other'};self.write()
        self.assertTrue(all(len(issues)==1 and "fixes 'model'" in issues[0] for issues in self.readers()))

    def acquired_target(self, *, model=None, offering=None):
        """An independent immutable target fixture with an actual local schema."""
        from types import SimpleNamespace
        from generation_payload_builder import ResolvedTarget
        from owned_json import freeze
        value=object.__new__(ResolvedTarget)
        selected_model=model or self.model
        selected_offering=offering or self.offering
        fields={'model_id':selected_model['id'],'model':freeze(selected_model),'offering':freeze(selected_offering),
            'service':freeze({'id':'synthetic','operations':{'generate':{}}}),
            'transport':SimpleNamespace(OPERATIONS={'generation':'generate'},__file__=str(self.root/'transport.py')),
            'parameter_schema':freeze(self.snapshot),'model_space':'@pack/p',
            'transport_sha256':c.digest((self.root/'transport.py').read_bytes())}
        for name,item in fields.items():object.__setattr__(value,name,item)
        return value

    def current_choices(self, *, policy=None):
        return {'mode':'target-schema','contract':None,'evidence':None,'execution_policy':policy}

    def test_text_only_target_does_not_require_an_unused_reference_policy(self):
        target = self.acquired_target(offering={**self.offering,
            'reference_instruction_transport': {'mode': 'authored-rendition',
                'contract': {'path': 'reference.json', 'sha256': 'a' * 64}}})
        acquired, policy = rv.acquire_target_choices(self.current_choices(), target, self.reader)
        self.assertIsNone(policy.get('reference_instruction_transport'))
        self.assertEqual(acquired.record['target'], self.target)

    def alternate_target(self):
        model={**self.model,'id':'synthetic-alternate'}
        offering={**self.offering,'model_identifier':'synthetic:alternate','schema_snapshot':'alternate.json'}
        snapshot={**self.snapshot,'model_id':model['id'],'model_identifier':offering['model_identifier']}
        (self.pack/'alternate.json').write_bytes(c.encoded(snapshot))
        return self.acquired_target(model=model,offering=offering)

    def policy(self):
        save=lambda name,value:fixture.RequestContractTests.save(self,name,value)
        basis={**save('policy-basis.json',{'reason':'Synthetic authored reference use; no provider observation.'}),
               'locator':'reason'}
        reference=save('reference-policy.json',{'artifact_type':'reference-render-contract','target':self.target,
            'dialects':['synthetic-prose'],'mode':'authored-rendition','fields':[],'basis':basis})
        value={'artifact_type':'execution-policy','target':self.target,'text_dialect':'synthetic-prose',
               'reference_instruction_transport':{'mode':'authored-rendition','contract':reference},'basis':basis}
        return save('execution-policy.json',value)['path']

    def test_current_target_derives_its_own_schema_after_restoring_catalog_choices(self):
        original_target=self.acquired_target()
        previous,_=rv.acquire_target_choices(self.current_choices(),original_target,self.reader)
        restored=rv.draft_choices(previous.record,self.reader,target=original_target)
        self.assertEqual(restored,self.current_choices())
        current,_=rv.acquire_target_choices(restored,self.alternate_target(),self.reader)
        self.assertEqual(current.record['target'],dict(self.target,model_identifier='synthetic:alternate'))
        self.assertEqual(current.record['contract']['path'],'@pack/p/alternate.json')
        self.assertEqual(current.record['contract'],current.record['evidence'])
        self.assertEqual(current.record['contract']['sha256'],c.digest((self.pack/'alternate.json').read_bytes()))
        self.assertEqual(previous.record['target'],self.target)
        self.assertEqual(previous.record['contract']['path'],'@pack/p/schema.json')

    def test_restoring_reference_policy_keeps_its_source_and_basis(self):
        path=self.policy()
        record,policy=rv.acquire_target_choices(self.current_choices(policy=path),self.acquired_target(),self.reader)
        before=(self.root/path).read_bytes()
        restored=rv.draft_choices(record.record,self.reader,target=self.acquired_target())
        self.assertEqual(restored,self.current_choices(policy=path))
        self.assertEqual(policy['reference_instruction_transport']['mode'],'authored-rendition')
        self.assertIn('policy-basis.json',self.reader.snapshots)
        from production_diagnostics import ProductionError
        with self.assertRaises(ProductionError) as caught:
            rv.acquire_target_choices(restored,self.alternate_target(),self.reader)
        self.assertEqual(caught.exception.diagnostic.code,'VALIDATION_POLICY_REQUIRED')
        self.assertEqual(caught.exception.diagnostic.pointer,'$.validation.execution_policy')
        self.assertEqual((self.root/path).read_bytes(),before)

    def test_explicit_reference_transport_must_match_the_registered_offering(self):
        path = self.policy()
        declared = {'mode': 'native-fields', 'contract': {'path': 'registered.json', 'sha256': 'a' * 64}}
        target = self.acquired_target(offering={**self.offering, 'reference_instruction_transport': declared})
        from production_diagnostics import ProductionError
        with self.assertRaises(ProductionError) as caught:
            rv.acquire_target_choices(self.current_choices(policy=path), target, self.reader)
        self.assertEqual(caught.exception.diagnostic.code, 'VALIDATION_POLICY_REQUIRED')
        self.assertEqual(caught.exception.diagnostic.details['expected'], declared)

    def test_target_without_observed_schema_names_the_needed_evidence(self):
        offering={key:value for key,value in self.offering.items() if key!='schema_snapshot'}
        from production_diagnostics import ProductionError
        with self.assertRaises(ProductionError) as caught:
            rv.acquire_target_choices(self.current_choices(),self.acquired_target(offering=offering),self.reader)
        self.assertEqual(caught.exception.diagnostic.code,'VALIDATION_EVIDENCE_REQUIRED')
        self.assertEqual(caught.exception.diagnostic.pointer,'$.validation')

    def test_readiness_keeps_profile_service_evidence_and_exact_check_separate(self):
        target = self.acquired_target()
        ready = rv.target_readiness(target, self.current_choices())
        self.assertEqual(ready['parameter_profile']['status'], 'required')
        self.assertEqual(ready['service_operation']['status'], 'available')
        self.assertEqual(ready['validation_evidence']['status'], 'catalog-schema')
        self.assertEqual(ready['request_check']['status'], 'not-performed')
        catalog_only = rv.model_readiness(target.model, target.offering)
        self.assertEqual(catalog_only['service_operation']['status'], 'not-acquired')
        self.assertEqual(catalog_only['request_check']['status'], 'not-performed')

    def test_explicit_evidence_supplies_validation_without_a_default_schema(self):
        offering = {key: value for key, value in self.offering.items() if key != 'schema_snapshot'}
        target = self.acquired_target(offering=offering)
        ready = rv.target_readiness(target, self.current_choices())
        self.assertIn('VALIDATION_EVIDENCE_REQUIRED', [row['code'] for row in ready['unresolved']])
        selected = {**self.current_choices(), 'contract': '@pack/p/schema.json', 'evidence': '@pack/p/schema.json'}
        ready = rv.target_readiness(target, selected)
        self.assertEqual(ready['validation_evidence']['status'], 'selected')
        self.assertNotIn('VALIDATION_EVIDENCE_REQUIRED', [row['code'] for row in ready['unresolved']])
        acquired, _ = rv.acquire_target_choices(selected, target, self.reader)
        ready = rv.target_readiness(target, selected, acquired)
        self.assertEqual(ready['validation_evidence']['status'], 'acquired')
        self.assertEqual(ready['request_check']['status'], 'not-performed')
        self.assertEqual(acquired.record['target'], self.target)

    def test_explicit_evidence_is_checked_against_the_current_target(self):
        choices={**self.current_choices(),'contract':'@pack/p/schema.json','evidence':'@pack/p/schema.json'}
        with self.assertRaisesRegex(ValueError,'model_identifier'):
            rv.acquire_target_choices(choices,self.alternate_target(),self.reader)

    def test_distinct_authored_pack_schema_selection_survives_restoration(self):
        path='@pack/p/selected-scope.json'
        (self.pack/'selected-scope.json').write_bytes(c.encoded(self.snapshot))
        selected={**self.current_choices(),'contract':path,'evidence':path}
        target=self.acquired_target()
        record,_=rv.acquire_target_choices(selected,target,self.reader)
        self.assertEqual(rv.draft_choices(record.record,self.reader,target=target),selected)
        self.assertEqual(rv.draft_choices(record.record,self.reader),selected)

    def test_unchanged_evidence_rebuilds_the_same_result(self):
        target=self.acquired_target()
        first,_=rv.acquire_target_choices(self.current_choices(),target,self.reader)
        restored=rv.draft_choices(first.record,self.reader,target=target)
        second,_=rv.acquire_target_choices(restored,target,self.reader)
        self.assertEqual(first.record,second.record)

class DelegationTests(unittest.TestCase):
    def setUp(self):
        fixture.RequestContractTests.setUp(self);self.rendered=fixture.RequestContractTests.seal(self)
        self.basis={'path':'plan.txt','sha256':'a'*64,'locator':'selected case'}
        self.case=scope.build_case(self.rendered,identifier='comparison',productions=['series'],variations={'seed':{'kind':'values','values':[3,4]}},review_criteria=[])
        self.plan={'plan':self.basis,'cases':[self.case]}
    def tearDown(self):self.temp.cleanup()
    def assess(self,**kwargs):
        args={'case_id':'comparison','rendered':self.rendered,'production':'series','mode':'bounded-probe','modes':['bounded-probe']};args.update(kwargs)
        return scope.assess(self.plan,**args)
    def test_01_scope_is_ready_with_explicit_values(self):self.assertEqual(self.assess()['state'],'delegated-ready')
    def test_02_new_allowed_seed_has_new_request_hash(self):
        initial=self.rendered['request_sha256'];self.request['seed']=4;self.rendered=fixture.RequestContractTests.seal(self)
        self.assertNotEqual(initial,self.rendered['request_sha256']);self.assertEqual(self.assess()['state'],'delegated-ready')
    def test_03_outside_seed_needs_principal(self):
        self.request['seed']=5;self.rendered=fixture.RequestContractTests.seal(self);self.assertEqual(self.assess()['state'],'principal-decision-required')
    def test_04_quantity_does_not_authorize_probe_mode(self):self.assertEqual(self.assess(modes=['target-schema'])['state'],'principal-decision-required')
    def test_05_subject_change_is_not_a_seed_variation(self):
        self.rendered=rc.seal(self.request,self.layout,self.media,self.target,self.execution,[],[],{'subjects':{'new':'person'},'output_kind':'image'})
        self.assertEqual(self.assess()['state'],'principal-decision-required')
    def test_06_other_series_needs_principal(self):self.assertEqual(self.assess(production='other')['state'],'principal-decision-required')
    def test_07_other_target_needs_principal(self):
        self.request['model']='different';self.target['model_identifier']='different';self.rendered=fixture.RequestContractTests.seal(self)
        self.assertEqual(self.assess()['state'],'principal-decision-required')
    def test_08_unassessed_criterion_is_not_cleared(self):
        self.case['review_criteria']=['intent'];self.assertEqual(self.assess()['state'],'actor-assessment-required')
    def test_09_supplied_criterion_coverage(self):
        self.case['review_criteria']=['intent'];row={'criterion':'intent','request_sha256':self.rendered['request_sha256'],'conclusion':'satisfied','reason':'Synthetic assessor declaration.'}
        self.assertEqual(self.assess(assessments=[row])['state'],'delegated-ready')
    def test_10_other_request_assessment_refused(self):
        self.case['review_criteria']=['intent'];row={'criterion':'intent','request_sha256':'0'*64,'conclusion':'satisfied','reason':'Synthetic assessor declaration.'}
        with self.assertRaises(ValueError):self.assess(assessments=[row])
    def test_11_model_cannot_be_authored_content(self):
        self.case['variations']['fixed:["model"]']={'kind':'authored-content','source':self.basis,'criterion':'intent'}
        self.case['fixed'].pop('fixed:["model"]');self.case['review_criteria']=['intent']
        self.assertEqual(self.assess()['state'],'principal-decision-required')
    def test_12_unselected_cases_are_not_merged(self):
        with self.assertRaises(ValueError):self.assess(case_id=None)
    def test_13_integer_range_excludes_boolean(self):
        self.case['variations']['seed']={'kind':'range','type':'integer','minimum':0,'maximum':8}
        self.request['seed']=True;self.rendered=fixture.RequestContractTests.seal(self)
        self.assertEqual(self.assess()['state'],'principal-decision-required')
    def test_14_single_exact_consent_is_distinct_from_delegation(self):
        result=scope.assess(None,case_id=None,rendered=self.rendered,production='series',mode='bounded-probe',modes=['bounded-probe'])
        self.assertEqual(result['state'],'principal-decision-required')
    def test_15_explicit_exact_approval_covers_only_its_request(self):
        approval={'request_sha256':self.rendered['request_sha256'],'principal':'Synthetic principal','evidence':self.basis}
        result=scope.assess(None,case_id=None,rendered=self.rendered,production='series',mode='bounded-probe',modes=['bounded-probe'],principal_approval=approval)
        self.assertEqual(result['state'],'delegated-ready')
    def test_16_non_submit_has_no_submission_mode(self):
        with self.assertRaises(ValueError):scope.validate(None,submit=False,modes=['target-schema'])
    def test_17_default_fields_are_fixed_by_drafting(self):self.assertIn('fixed:["operation"]',self.case['fixed'])
    def test_18_unknown_new_request_field_requires_new_scope(self):
        self.request['new_control']='on';self.rendered=fixture.RequestContractTests.seal(self)
        self.assertEqual(self.assess()['state'],'principal-decision-required')
    def test_19_authored_content_needs_its_declared_criterion(self):
        self.case['fixed'].pop('prompt');self.case['variations']['prompt']={'kind':'authored-content','source':self.basis,'criterion':'intent'}
        with self.assertRaises(ValueError):self.assess()
    def test_20_scope_draft_keeps_every_other_field_fixed(self):
        self.assertEqual(set(self.case['fixed'])|set(self.case['variations']),set(self.rendered['fields']))
    def test_21_original_source_pointer_does_not_infer_scope(self):
        self.plan['plan']['locator']='Permission to do anything';self.request['count']=2;self.rendered=fixture.RequestContractTests.seal(self)
        self.assertEqual(self.assess()['state'],'principal-decision-required')
    def test_22_same_request_receipt_ignores_ephemeral_task_id(self):
        first=rc.receipt_projection(self.rendered);self.request['task_id']='new-task';self.rendered=fixture.RequestContractTests.seal(self)
        self.assertEqual(first,rc.receipt_projection(self.rendered))

    def test_fixed_controls_keep_scalar_types_through_nested_values(self):
        self.layout['fields'].append({'id': 'selected_control', 'field': ['selected_control'], 'kind': 'parameter'})
        for selected, changed in (
                (False, 0), (True, 1), (1, 1.0),
                ({'enabled': False}, {'enabled': 0}),
                ([{'levels': [True, 1]}], [{'levels': [1, 1]}]),
                ([1, 2], [2, 1])):
            with self.subTest(selected=selected, changed=changed):
                self.request['selected_control'] = selected
                self.rendered = fixture.RequestContractTests.seal(self)
                self.case = scope.build_case(self.rendered, identifier='comparison',
                    productions=['series'], variations={}, review_criteria=[])
                self.plan['cases'] = [self.case]
                self.assertEqual(self.assess()['state'], 'delegated-ready')
                self.request['selected_control'] = changed
                self.rendered = fixture.RequestContractTests.seal(self)
                result = self.assess()
                self.assertEqual(result['state'], 'principal-decision-required')
                self.assertIn({'code': 'fixed-field-changed', 'field': 'selected_control',
                               'actual': changed, 'expected': selected}, result['scope_blockers'])

    def test_finite_controls_compare_nested_types_and_exact_alternatives(self):
        self.layout['fields'].append({'id': 'selected_control', 'field': ['selected_control'], 'kind': 'parameter'})
        self.request['selected_control'] = {'enabled': [False], 'level': 1}
        self.rendered = fixture.RequestContractTests.seal(self)
        self.case = scope.build_case(self.rendered, identifier='comparison', productions=['series'],
            variations={'selected_control': {'kind': 'values', 'values': [
                {'enabled': [False], 'level': 1}, {'enabled': [True], 'level': 2}]}},
            review_criteria=[])
        self.plan['cases'] = [self.case]
        for value, accepted in (
                ({'level': 1, 'enabled': [False]}, True),
                ({'enabled': [True], 'level': 2}, True),
                ({'enabled': [0], 'level': 1}, False),
                ({'enabled': [1], 'level': 2}, False),
                ({'enabled': [False], 'level': 1.0}, False)):
            with self.subTest(value=value):
                self.request['selected_control'] = value
                self.rendered = fixture.RequestContractTests.seal(self)
                result = self.assess()
                self.assertEqual(result['state'],
                    'delegated-ready' if accepted else 'principal-decision-required')
                if not accepted:
                    self.assertIn({'code': 'variation-outside-scope', 'field': 'selected_control',
                                   'actual': value}, result['scope_blockers'])

    def test_described_production_selectors_keep_nested_scalar_types(self):
        self.case['productions'] = [{'edition': [False]}]
        self.assertEqual(self.assess(production={'edition': [False]})['state'], 'delegated-ready')
        result = self.assess(production={'edition': [0]})
        self.assertEqual(result['state'], 'principal-decision-required')
        self.assertIn({'code': 'production-outside-scope', 'field': 'production',
                       'actual': {'edition': [0]}}, result['scope_blockers'])

    def test_exact_scope_accepts_frozen_values_without_mutation(self):
        from owned_json import freeze
        self.layout['fields'].append({'id': 'selected_control', 'field': ['selected_control'], 'kind': 'parameter'})
        self.request['selected_control'] = {'enabled': [False], 'level': 1}
        self.rendered = fixture.RequestContractTests.seal(self)
        self.case = scope.build_case(self.rendered, identifier='comparison', productions=['series'],
            variations={}, review_criteria=[])
        self.plan['cases'] = [self.case]
        self.plan, self.rendered = freeze(self.plan), freeze(self.rendered)
        before = c.encoded([self.plan, self.rendered])
        self.assertEqual(self.assess()['state'], 'delegated-ready')
        self.assertEqual(c.encoded([self.plan, self.rendered]), before)

if __name__=='__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
