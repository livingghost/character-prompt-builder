"""Validate exact schema sources, authorized probes and observed request tuples."""
from __future__ import annotations
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import execution_contract as c
import request_contract as rc
from input_evidence import InputEvidence
from model_schema_numeric import validate_against_schema, unsupported_schema_keywords
from owned_json import freeze, mutable

MODES=frozenset({'target-schema','bounded-probe','observed-profile'})
FIELDS={'mode','target','service_execution_sha256','offering_contract_sha256','transport_sha256',
        'execution_policy','contract','evidence','unmeasured'}
CHOICE_FIELDS=frozenset({'mode','contract','evidence','execution_policy'})


def model_readiness(model, offering=None, *, service=None, transport=None,
                    choices=None, validation=None)->dict:
    """Describe available execution inputs without claiming a request was checked.

    This is a pure view of acquired values. A catalog declaration, an authored
    evidence selector and a validated evidence record describe different stages;
    none establishes authorization, provider acceptance or output quality.
    """
    owner=offering if offering is not None else model
    profile=owner.get('execution_profile')
    operation_kind=model.get('operation_kind') or 'generation'
    operations=getattr(transport,'OPERATIONS',{}) if transport is not None else {}
    operation=operations.get(operation_kind) if isinstance(operations,dict) else None
    if offering is None:
        service_status='unselected'
    elif service is None or transport is None:
        service_status='not-acquired'
    elif operation is not None and operation in service.get('operations',{}):
        service_status='available'
    else:
        service_status='unsupported'
    selected=choices or {}
    record=getattr(validation,'record',validation)
    contract=selected.get('contract')
    evidence=selected.get('evidence')
    mode=selected.get('mode','target-schema')
    snapshot=(offering or {}).get('schema_snapshot')
    if record is not None:
        evidence_status='acquired'
        mode=record['mode'];contract=record['contract'];evidence=record['evidence']
    elif contract and evidence and mode in MODES:
        evidence_status='selected'
    elif mode=='target-schema' and contract is None and evidence is None and snapshot:
        evidence_status='catalog-schema'
    else:
        evidence_status='required'
    unresolved=[]
    if profile is None:
        unresolved.append({'field':'target','code':'EXECUTION_PROFILE_REQUIRED',
            'message':'The selected interface has no parameter execution profile.',
            'required_action':'Acquire the exact interface controls and author its execution profile before dispatcher preparation.'})
    if service_status=='unsupported':
        unresolved.append({'field':'target.service','code':'SERVICE_OPERATION_REQUIRED',
            'message':'The selected service and transport do not expose this model operation.',
            'required_action':'Select a service with an acquired transport for the requested operation.'})
    if evidence_status=='required':
        unresolved.append({'field':'validation','code':'VALIDATION_EVIDENCE_REQUIRED',
            'message':'Select request evidence for this exact model and service.',
            'required_action':'Select a current target schema, a bounded probe, or an adopted observed profile in validation.'})
    return {'parameter_profile':{'status':'available' if profile is not None else 'required',
                'modes':sorted((profile or {}).get('modes',{}))},
            'service_operation':{'status':service_status,'operation_kind':operation_kind,
                'service':(offering or {}).get('service'),'operation':operation},
            'validation_evidence':{'status':evidence_status,'mode':mode,'contract':mutable(contract),
                'evidence':mutable(evidence),'schema_snapshot':snapshot},
            'request_check':{'status':'not-performed',
                'reason':'Prepare the exact authored request to check its controls and selected evidence.'},
            'unresolved':unresolved}


def target_readiness(target, choices=None, validation=None)->dict:
    """Use the compilation's acquired target for the same readiness view."""
    return model_readiness(target.model,target.offering,service=target.service,
        transport=target.transport,choices=choices,validation=validation)


def _ref(ref:Any)->None:
    c.exact(ref,{'path','sha256'},'validation evidence reference');c.text(ref['path'],'evidence path');c.sha(ref['sha256'])


def _unknowns(value:Any)->list[dict]:
    if not isinstance(value,list):raise ValueError('unmeasured statements must be a list')
    seen=set()
    for item in value:
        c.exact(item,{'id','scope','statement'},'unmeasured statement')
        for k,v in item.items():c.text(v,'unmeasured '+k)
        if item['id'] in seen:raise ValueError('duplicate unmeasured statement ID')
        seen.add(item['id'])
    return value


def validate_content(record:Any)->dict:
    c.exact(record,FIELDS,'request validation')
    if record['mode'] not in MODES:raise ValueError('unknown request validation mode')
    rc.target(record['target'])
    for key in ('service_execution_sha256','offering_contract_sha256','transport_sha256'):c.sha(record[key])
    for key in ('contract','evidence'):_ref(record[key])
    if record['execution_policy'] is not None:_ref(record['execution_policy'])
    _unknowns(record['unmeasured']);return record


def draft_choices(record:dict,reader:InputEvidence,*,target=None)->dict:
    """Recover source selections from verified evidence, without its derived result.

    A catalog offering owns its parameter schema. Its selector is resolved
    again for the current target instead of retaining an earlier offering's
    path. An acquired schema, probe, observed profile or execution policy is
    an authored selection: keep that source and require it to cover the
    selected target when the new request is compiled.
    """
    require(record,reader)
    from execution_policy import load_policy
    policy,local=load_policy(record,reader,record['target'])
    reference=policy.get('reference_instruction_transport')
    if reference is not None:
        contract=local.json(reference['contract'])
        local.at(reference['contract']).basis(contract['basis'])
    selected={key:reader.qualify(record[key]['path']) if record[key] is not None else None
              for key in ('contract','evidence','execution_policy')}
    from model_contract import PARAMETER_SCHEMA_KINDS
    contract=reader.json(record['contract'])
    offering=target.offering if target is not None else None
    owned_path=(target.model_space+'/'+offering['schema_snapshot']
                if offering is not None and target.model_space and offering.get('schema_snapshot') else None)
    operation=(getattr(target.transport,'OPERATIONS',{}).get(target.model.get('operation_kind') or 'generation')
               if target is not None and target.transport is not None else None)
    owns_target=(offering is not None and record['target']['service']==offering['service']
                 and record['target']['model_identifier']==offering['model_identifier']
                 and record['target']['operation']==operation)
    if (owns_target and record['mode']=='target-schema' and record['contract']==record['evidence']
            and record['contract']['path'].startswith('@pack/')
            and reader.qualify(record['contract']['path'])==owned_path
            and isinstance(contract,dict) and contract.get('artifact_type') in PARAMETER_SCHEMA_KINDS):
        selected.update(contract=None,evidence=None)
    return {'mode':record['mode'],**selected}


def pointer(value:Any,path:str)->Any:
    """Resolve RFC 6901 components, without treating arbitrary text as a path."""
    if path=='':return value
    if not isinstance(path,str) or not path.startswith('/'):raise ValueError('JSON pointer must begin at the document root')
    for encoded in path[1:].split('/'):
        part=encoded.replace('~1','/').replace('~0','~')
        if isinstance(value,list):
            if not part.isdecimal() or str(int(part))!=part:raise ValueError('JSON pointer has a noncanonical list index')
            index=int(part)
            if index>=len(value):raise ValueError('JSON pointer selects an absent element')
            value=value[index]
        elif isinstance(value,dict) and part in value:value=value[part]
        else:raise ValueError('JSON pointer selects an absent member')
    return value


def acquisition(data:Any,reader:InputEvidence,*,expected:dict|None=None,successful:bool=False)->dict:
    c.exact(data,{'artifact_type','target','source','acquired_at','response','status'},'schema acquisition')
    if data['artifact_type']!='schema-acquisition':raise ValueError('expected schema acquisition evidence')
    rc.target(data['target'])
    if expected is not None and data['target']!=expected:raise ValueError('schema source target differs from the declared target')
    c.exact(data['source'],{'kind','identifier','locator'},'acquisition source')
    for k,v in data['source'].items():c.text(v,'acquisition source '+k)
    c.text(data['acquired_at'],'acquisition time')
    try:stamp=datetime.fromisoformat(data['acquired_at'].replace('Z','+00:00'))
    except ValueError as exc:raise ValueError('acquisition needs an ISO timestamp') from exc
    if stamp.tzinfo is None:raise ValueError('acquisition time must include its timezone')
    status=data['status'];body=reader.read(data['response'])
    if data['source']['kind']=='http':
        c.exact(status,{'http_status','transport_outcome'},'HTTP acquisition status')
        code=status['http_status']
        if code is not None and (type(code) is not int or not 100<=code<=599):raise ValueError('invalid HTTP status')
        if status['transport_outcome'] not in {'completed','connection-failed','indeterminate'}:raise ValueError('unknown transport acquisition outcome')
        if successful and not (status['transport_outcome']=='completed' and code is not None and 200<=code<300):
            raise ValueError('this acquisition does not contain a successful schema response')
    elif data['source']['kind']=='document':
        c.exact(status,{'document_status'},'document acquisition status')
        if status['document_status'] not in {'schema-provided','schema-not-provided'}:raise ValueError('unknown documented schema status')
        if successful and status['document_status']!='schema-provided':raise ValueError('this document declares no target schema')
    else:raise ValueError('unknown acquisition source kind')
    return {'metadata':data,'body':body}


def _schema_shape(schema:Any)->None:
    if not isinstance(schema,dict):raise ValueError('schema must be an object')
    # External references require their own explicitly packaged source resolution.
    # The local contract accepts self-contained schemas; it never fetches references.
    def walk(node):
        if not isinstance(node,dict):return
        if '$ref' in node and (not isinstance(node['$ref'],str) or not node['$ref'].startswith('#')):
            raise ValueError('schema references must resolve within the supplied schema document')
        for key in ('items','additionalProperties','propertyNames','not','if','then','else','contains'):
            walk(node.get(key))
        for key in ('properties','$defs','definitions','dependentSchemas'):
            for child in (node.get(key) or {}).values():walk(child)
        for key in ('allOf','anyOf','oneOf'):
            for child in node.get(key) or []:walk(child)
    walk(schema)


def schema_contract(contract:Any,evidence:Any,reader:InputEvidence,expected:dict,*,evidence_reader:InputEvidence|None=None)->dict:
    c.exact(contract,{'artifact_type','target','schema','schema_sha256','response_pointer','local_overlay'},'target schema contract')
    if contract['artifact_type']!='model-schema-contract' or contract['target']!=expected:raise ValueError('schema contract target mismatch')
    found=acquisition(evidence,evidence_reader or reader,expected=expected,successful=True)
    actual=pointer(c.decode(found['body']),contract['response_pointer'])
    _schema_shape(actual)
    if actual!=contract['schema'] or c.content_id(actual)!=contract['schema_sha256']:raise ValueError('schema differs from the acquired original bytes')
    overlay=reader.json(contract['local_overlay']) if contract['local_overlay'] is not None else None
    if overlay is not None:
        c.exact(overlay,{'artifact_type','target','fields','basis'},'local envelope overlay')
        if overlay['artifact_type']!='request-envelope-overlay' or overlay['target']!=expected:raise ValueError('envelope overlay target mismatch')
        reader.basis(overlay['basis'])
        if not isinstance(overlay['fields'],dict):raise ValueError('envelope overlay fields must be an object')
        for field,node in overlay['fields'].items():rc.path_parts(field);_schema_shape(node)
    return {'schema':actual,'overlay':overlay,'source':found['metadata']}


def offering_parameter_schema(record:dict,snapshot:Any,expected:dict)->dict:
    """Read an active pack's acquired or authored supported parameter contract.

    The pack file is both contract and evidence. The record pins its bytes, and
    `from_offering` checked them against the model record and offering when it
    built the record; here they are checked against the target the record names.
    The schema describes the model's parameters, so the fields a transport's
    layout declares as its envelope are checked by that layout, not by this schema.
    """
    if record['contract']!=record['evidence']:raise ValueError('an attributed parameter schema is its own evidence')
    if not record['contract']['path'].startswith('@pack/'):raise ValueError('an attributed parameter schema is read from an active pack')
    from model_contract import parameter_schema_issues
    issues=parameter_schema_issues(snapshot,{k:expected[k] for k in ('service','model_identifier')})
    if issues:raise ValueError('parameter schema '+record['contract']['path']+': '+'; '.join(issues))
    _schema_shape(snapshot['schema'])
    return {'schema':snapshot['schema'],'overlay':None,'source':snapshot,'transport_envelope':True}


def from_offering(model_id:str,model:dict,offering:dict,service:dict,transport,reader:InputEvidence)->dict:
    """Build a target-schema record from an active pack's attributed offering schema.

    The record names that pack file and its hash as contract and evidence. It
    carries no execution policy; reference delivery requires an explicitly
    authored policy from the operator.
    """
    for key in ('reference_instruction_transport',):
        if key in offering:
            raise ValueError(f"the offering on {offering['service']!r} registers {key}; supply a request validation record with its execution policy")
    relative=offering.get('schema_snapshot')
    if not relative:raise ValueError(f"the offering on {offering['service']!r} names no parameter schema; supply a request validation record")
    import runtime_evidence
    path=runtime_evidence.model_space(model_id)+'/'+relative
    snapshot=reader.json(reader.select(path))
    from model_contract import parameter_schema_issues, offering_expectation
    expected,model_key=offering_expectation(model_id,offering)
    issues=parameter_schema_issues(snapshot,expected,model_key=model_key)
    if issues:raise ValueError('parameter schema '+path+' does not record this offering: '+'; '.join(issues))
    operations=getattr(transport,'OPERATIONS',None)
    if not isinstance(operations,dict):raise ValueError('the transport declares no OPERATIONS')
    target={'service':offering['service'],'model_identifier':offering['model_identifier'],
            'operation':c.text(operations.get(model.get('operation_kind') or 'generation'),'transport operation')}
    execution=rc.execution_hashes(service,offering,Path(transport.__file__),model=model,policy=None)
    return build_record({'mode':'target-schema','contract':path,'evidence':path,'execution_policy':None},
                        reader,expected_target=target,execution=execution)


def acquire_target_choices(choices:dict,target,reader:InputEvidence):
    """Compile authored validation selections for one acquired execution target.

    The target owns its model, service, transport and default parameter schema.
    Explicit evidence and execution policies keep their authored scope; a
    target change never relabels those sources or invents replacement policy.
    """
    from generation_payload_builder import ResolvedTarget
    if not isinstance(target,ResolvedTarget):raise TypeError('validation requires an acquired target')
    c.exact(choices,CHOICE_FIELDS,'validation input choices')
    if choices['mode'] not in MODES:raise ValueError('select a request validation mode')
    offering=target.offering
    if offering is None or target.service is None or target.transport is None:
        raise ValueError('the target has no selected execution offering')
    operations=getattr(target.transport,'OPERATIONS',None)
    if not isinstance(operations,dict):raise ValueError('the transport declares no OPERATIONS')
    expected={'service':offering['service'],'model_identifier':offering['model_identifier'],
              'operation':c.text(operations.get(target.model.get('operation_kind') or 'generation'),'transport operation')}
    if expected['operation'] not in target.service.get('operations',{}):
        raise ValueError('the selected service does not declare this operation')
    selected=copy.deepcopy(choices)
    contract,evidence=selected['contract'],selected['evidence']
    if contract is None and evidence is None and choices['mode']=='target-schema':
        relative=offering.get('schema_snapshot')
        if not relative:
            from production_diagnostics import ProductionError
            raise ProductionError('VALIDATION_EVIDENCE_REQUIRED',
                'The selected offering has no parameter schema. Select evidence for this target.',
                phase='request-validation-evidence',pointer='$.validation',
                target=expected,required_action='Select a current target schema, a bounded probe, or an adopted observed profile in validation.')
        path=target.model_space+'/'+relative
        snapshot=reader.json(reader.select(path))
        from model_contract import parameter_schema_issues,offering_expectation
        expectation,model_key=offering_expectation(target.model_id,offering)
        issues=parameter_schema_issues(snapshot,expectation,model_key=model_key)
        if issues:raise ValueError('parameter schema '+path+' does not record this offering: '+'; '.join(issues))
        selected.update(contract=path,evidence=path)
    else:
        for field in ('contract','evidence'):
            c.text(selected[field],'validation '+field+' source selector')
    policy_ref=reader.select(selected['execution_policy']) if selected['execution_policy'] is not None else None
    if policy_ref is not None:
        policy_source=reader.json(policy_ref)
        if not isinstance(policy_source,dict):raise ValueError('execution policy must be an object')
        dialect=target.model.get('prompt_dialect')
        if (policy_source.get('target')!=expected
                or dialect is not None and policy_source.get('text_dialect')!=dialect):
            from production_diagnostics import ProductionError
            raise ProductionError('VALIDATION_POLICY_REQUIRED',
                'The selected execution policy does not cover the current target and dialect.',
                phase='request-validation-evidence',file=policy_ref['path'],pointer='$.validation.execution_policy',
                expected=expected,actual=policy_source.get('target'),
                required_action='Read the current model and reference guidance, then select an authored execution policy for this target. Retain the earlier policy at its original source.')
    from execution_policy import load_policy
    policy,local=load_policy({'execution_policy':policy_ref},reader,expected,
                            dialect=target.model.get('prompt_dialect'))
    reference=policy.get('reference_instruction_transport')
    registered=offering.get('reference_instruction_transport')
    if registered is not None and reference is not None and registered!=reference:
        from production_diagnostics import ProductionError
        raise ProductionError('VALIDATION_POLICY_REQUIRED',
            'The selected offering requires its registered reference instruction policy.',
            phase='request-validation-evidence',pointer='$.validation.execution_policy',
            required_action='Select an authored execution policy that implements the selected offering reference contract.')
    if reference is not None:
        reference_contract=local.json(reference['contract'])
        local.at(reference['contract']).basis(reference_contract['basis'])
    execution=rc.execution_hash_values(target.service,offering,target.transport_sha256,model=target.model,policy=policy)
    validation=ResolvedValidation.acquire_choices(selected,reader,expected_target=expected,execution=execution)
    return validation,freeze(policy)


def acquire_offering(target,reader:InputEvidence):
    """Resolve the default validation from the compilation's acquired target."""
    return acquire_target_choices({'mode':'target-schema','contract':None,'evidence':None,'execution_policy':None},
                                  target,reader)


def reference_schema(ref:dict,reader:InputEvidence)->dict:
    value=reader.json(ref);reader=reader.at(ref)
    c.exact(value,{'artifact_type','target','source_target','acquisition','schema','response_pointer','relationship'},'reference schema')
    if value['artifact_type']!='model-schema-reference':raise ValueError('expected an explicitly attributed reference schema')
    rc.target(value['target']);rc.target(value['source_target']);reader.basis(value['relationship'])
    source=acquisition(reader.json(value['acquisition']),reader,expected=value['source_target'],successful=True)
    actual=pointer(c.decode(source['body']),value['response_pointer']);_schema_shape(actual)
    if actual!=value['schema']:raise ValueError('reference schema changed from its original source')
    return value


def _mentions_property(schema:dict,path:list[str])->bool:
    """Keep every declared constraint, including properties declared in branches."""
    nodes=[schema];seen=set()
    while nodes:
        node=nodes.pop()
        if not isinstance(node,dict) or id(node) in seen:continue
        seen.add(id(node));properties=node.get('properties',{})
        if path[0] in properties:
            if len(path)==1 or _mentions_property(properties[path[0]],path[1:]):return True
        nodes.extend((node.get('$defs') or {}).values());nodes.extend((node.get('definitions') or {}).values())
        for key in ('allOf','anyOf','oneOf'):nodes.extend(node.get(key) or [])
        for key in ('if','then','else','not'):nodes.append(node.get(key))
    return False


def check_schema(instance:dict,found:dict,*,envelope_fields:list[list]|None=None)->list[dict]:
    schema=found['schema'];projected=copy.deepcopy(instance);overlay=found['overlay']
    if overlay is not None:
        allowed=envelope_fields or []
        for key,rule in overlay['fields'].items():
            path=rc.path_parts(key)
            if path not in allowed:raise ValueError('overlay attempts to alter a non-envelope request field: '+key)
            if rc.present(projected,path):
                errors=validate_against_schema(rc.get(projected,path),rule)
                if errors:raise ValueError('request envelope '+key+': '+'; '.join(errors))
                if not _mentions_property(schema,path):rc.remove(projected,path)
    elif found.get('transport_envelope'):
        for path in envelope_fields or []:
            if rc.present(projected,path) and not _mentions_property(schema,path):rc.remove(projected,path)
    errors=validate_against_schema(projected,schema)
    if errors:raise ValueError('target schema refuses the built request: '+'; '.join(dict.fromkeys(errors)))
    return [{'id':'schema-keyword:'+x,'scope':x,'statement':'This schema keyword is not enforced by the local checker.'}
            for x in unsupported_schema_keywords(schema, value=projected)]


def _merge_unknowns(*groups:list[dict])->list[dict]:
    found={}
    for group in groups:
        for item in _unknowns(group):
            if item['id'] in found and found[item['id']]!=item:raise ValueError('unmeasured statement ID has conflicting meanings')
            found[item['id']]=item
    return [found[k] for k in sorted(found)]



def authored_schema(value:Any,name:str,label:str)->Any:
    """Refuse an authored model evidence file that schemas/authoring/<name>.schema.json refuses."""
    schema=c.load(Path(__file__).resolve().parents[1]/'schemas'/'authoring'/(name+'.schema.json'))
    errors=list(dict.fromkeys(validate_against_schema(value,schema)))
    if errors:raise ValueError(label+': '+'; '.join(errors))
    return value


def validate_trial_plan(contract:Any,expected:dict)->dict:
    """A bounded trial plan for this target; its schema holds every field and the one-request, one-output quantity."""
    authored_schema(contract,'model-trial-plan','trial plan')
    if contract['target']!=expected:raise ValueError('trial plan target mismatch')
    _unknowns(contract['unknowns'])
    return contract

def _resolve(record:dict,reader:InputEvidence)->tuple[dict,dict]:
    validate_content(record);expected=record['target'];contract=reader.json(record['contract']);evidence=reader.json(record['evidence'])
    contract_reader=reader.at(record['contract']);evidence_reader=reader.at(record['evidence'])
    if record['execution_policy'] is not None:
        policy=reader.json(record['execution_policy'])
        if policy.get('target')!=expected:raise ValueError('execution policy belongs to a different target')
    unknown=[];checked=[]
    if record['mode']=='target-schema':
        from model_contract import PARAMETER_SCHEMA_KINDS
        if isinstance(contract,dict) and contract.get('artifact_type') in PARAMETER_SCHEMA_KINDS:
            found=offering_parameter_schema(record,contract,expected)
            selected = contract['artifact_type']=='supported-parameter-schema'
            statement = ('The schema is the pack author\'s supported parameter contract ' if selected else
                         'The schema is an attributed acquired parameter schema ')
            unknown=[{'id':'parameter-schema-source','scope':'schema-source','statement':statement
                      +record['contract']['path']+'; no original service response is kept beside it.'}]
            if selected:
                unknown[0]['statement'] += ' Authored scope: ' + contract['selection']['statement']
        else:
            found=schema_contract(contract,evidence,contract_reader,expected,evidence_reader=evidence_reader)
        unknown+=[{'id':'schema-keyword:'+x,'scope':x,'statement':'This schema keyword is not enforced by the local checker.'}
                  for x in unsupported_schema_keywords(found['schema'])]
        request_rule={'kind':'schema','contract':found}
    elif record['mode']=='bounded-probe':
        validate_trial_plan(contract,expected)
        if {**contract['basis'],'path':contract_reader.qualify(contract['basis']['path'])}!=record['evidence']:raise ValueError('probe evidence differs from its declared basis')
        acquisition(evidence,evidence_reader,expected=expected)
        for ref in contract['reference_schemas']:
            reference=reference_schema(ref,contract_reader)
            if reference['target']!=expected:raise ValueError('reference schema was selected for another target')
        profile=contract['fixed_request_profile'];planned=contract['quantity']['outputs']
        if profile.get('target')!=expected or type(profile.get('output_count')) is not int or profile['output_count']!=planned:
            raise ValueError('the fixed trial request must target the declared model with the planned output count')
        if profile.get('execution')!={k:record[k] for k in ('service_execution_sha256','offering_contract_sha256','transport_sha256')}:raise ValueError('probe execution contract differs from its fixed request')
        request_rule={'kind':'probe','sealed':profile,'outputs':planned}
        unknown=_merge_unknowns(contract['unknowns'],[{'id':'target-parameters-unobserved','scope':'request',
            'statement':'The model-specific acceptance of this exact trial request is not established.'}])
        checked.append('bounded-probe-one-output')
    else:
        c.exact(contract,{'artifact_type','target','execution','observation','adoption','question','unmeasured','profile','profile_sha256'},'observed request profile')
        if contract['artifact_type']!='observed-request-profile' or contract['target']!=expected:raise ValueError('observed profile target mismatch')
        if {**contract['observation'],'path':contract_reader.qualify(contract['observation']['path'])}!=record['evidence']:raise ValueError('profile and success observation differ')
        from model_observation import validate_observation
        observed=validate_observation(evidence,evidence_reader)
        if observed['target']!=expected or observed['outcome']!='completed':raise ValueError('a completed observation of this target is required')
        adoption=contract_reader.json(contract['adoption'])
        from model_observation import validate_adoption, trial_plan
        recorded_source = evidence_reader.json(observed['source'])
        plan = trial_plan(recorded_source, observed)
        if contract['question'] != plan['question']:
            raise ValueError('observed profile question differs from the recorded trial')
        validate_adoption(adoption, target=expected, results=observed['results'],
                          question=plan['question'], purpose=plan['purpose'], run=recorded_source['run'])
        if adoption['unmeasured']!=contract['unmeasured']:raise ValueError('observed profile limits differ from the explicit adoption decision')
        if contract['profile']!=observed['request']['profile'] or contract['profile_sha256']!=c.content_id(contract['profile']):
            raise ValueError('profile differs from the exact successful request tuple')
        if contract['execution']!=observed['request']['sealed']['execution']:raise ValueError('profile execution contract changed')
        execution={k:record[k] for k in ('service_execution_sha256','offering_contract_sha256','transport_sha256')}
        if contract['execution']!=execution:raise ValueError('observation does not cover the selected execution contract')
        request_rule={'kind':'observed','profile':contract['profile']}
        unknown=_merge_unknowns(contract['unmeasured'],[{'id':'new-content-unobserved','scope':'authored-content',
            'statement':'The fixed parameter tuple and input form succeeded before; changed content has not been tested by that observation.'}])
        checked.append('observed-fixed-tuple')
    return {'mode':record['mode'],'target':expected,'checked':checked,'unmeasured':_merge_unknowns(unknown)},request_rule


def _check_rendered(record:dict,result:dict,rule:dict,rendered:dict|None,envelope_fields)->dict:
    report=mutable(result)
    if rendered is None:return report
    if rule['kind']=='schema':
        check_schema(rendered['request'],rule['contract'],envelope_fields=envelope_fields)
        report['checked'].append('target-schema')
    elif rule['kind']=='probe':
        if rendered['sealed']!=rule['sealed'] or rendered['output_count']!=rule['outputs']:
            raise ValueError('probe request differs from the fixed trial request and its planned output count')
    elif rendered['profile']!=rule['profile']:
        raise ValueError('fixed request values changed; explicitly prepare another probe or use a target schema')
    rc.validate_seal(rendered)
    if rendered['sealed']['target']!=record['target']:raise ValueError('built request target differs from validation')
    execution={k:record[k] for k in ('service_execution_sha256','offering_contract_sha256','transport_sha256')}
    if rendered['sealed']['execution']!=execution:raise ValueError('built request execution contract differs from validation')
    return report


def analyze(record:dict,reader:InputEvidence,*,rendered:dict|None=None,envelope_fields:list[list]|None=None)->dict:
    result,rule=_resolve(record,reader)
    return _check_rendered(record,result,rule,rendered,envelope_fields)


@dataclass(frozen=True,init=False)
class ResolvedValidation:
    """An acquired validation contract whose request check performs no I/O."""

    record: dict
    result: dict
    request_rule: dict

    def __init__(self,record:dict,reader:InputEvidence):
        result,rule=_resolve(record,reader)
        if result['unmeasured']!=record['unmeasured']:
            raise ValueError('unmeasured statements were changed instead of derived from their evidence')
        object.__setattr__(self,'record',freeze(record))
        object.__setattr__(self,'result',freeze(result))
        object.__setattr__(self,'request_rule',freeze(rule))

    @classmethod
    def acquire_choices(cls,choices:dict,reader:InputEvidence,*,expected_target:dict,execution:dict,
                        rendered:dict|None=None,envelope_fields:list[list]|None=None):
        """Derive a record and its request rule from one evidence acquisition."""
        c.exact(choices,{'mode','contract','evidence','execution_policy'},'validation choices')
        value={'mode':choices['mode'],'target':rc.target(expected_target),**execution,
            'contract':reader.select(choices['contract']),'evidence':reader.select(choices['evidence']),
            'execution_policy':reader.select(choices['execution_policy']) if choices['execution_policy'] is not None else None,'unmeasured':[]}
        result,rule=_resolve(value,reader)
        _check_rendered(value,result,rule,rendered,envelope_fields)
        value['unmeasured']=result['unmeasured']
        owner=object.__new__(cls)
        for name,item in (('record',value),('result',result),('request_rule',rule)):
            object.__setattr__(owner,name,freeze(item))
        return owner

    def check(self,*,expected_target:dict|None=None,execution:dict|None=None,rendered:dict|None=None,
              envelope_fields:list[list]|None=None,known_schema:dict|None=None)->dict:
        if expected_target is not None and self.record['target']!=expected_target:
            raise ValueError('validation target differs from selected execution')
        if execution is not None and any(self.record[k]!=v for k,v in execution.items()):
            raise ValueError('validation was prepared for a different execution contract')
        result=_check_rendered(self.record,self.result,self.request_rule,rendered,envelope_fields)
        if known_schema is not None and rendered is not None:
            check_schema(rendered['request'],known_schema,envelope_fields=envelope_fields)
            result['checked'].append('current-known-target-constraints')
        return result


def build_record(choices:dict,reader:InputEvidence,*,expected_target:dict,execution:dict,rendered:dict|None=None,envelope_fields:list[list]|None=None)->dict:
    result=ResolvedValidation.acquire_choices(choices,reader,expected_target=expected_target,execution=execution,
        rendered=rendered,envelope_fields=envelope_fields)
    return mutable(result.record)


def require(record:dict,reader:InputEvidence,*,expected_target:dict|None=None,execution:dict|None=None,
            rendered:dict|None=None,envelope_fields:list[list]|None=None,known_schema:dict|None=None)->dict:
    validate_content(record)
    if expected_target is not None and record['target']!=expected_target:raise ValueError('validation target differs from selected execution')
    if execution is not None and any(record[k]!=v for k,v in execution.items()):raise ValueError('validation was prepared for a different execution contract')
    result=analyze(record,reader,rendered=rendered,envelope_fields=envelope_fields)
    if result['unmeasured']!=record['unmeasured']:
        raise ValueError('unmeasured statements were changed instead of derived from their evidence')
    if known_schema is not None and rendered is not None:
        check_schema(rendered['request'],known_schema,envelope_fields=envelope_fields)
        result['checked'].append('current-known-target-constraints')
    return result
