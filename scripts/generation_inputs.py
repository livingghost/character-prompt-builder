"""Acquire the semantic inputs shared by package building and task compilation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from owned_json import freeze


@dataclass(frozen=True,init=False)
class GenerationInputs:
    """Values produced by successful domain checks, with no partial constructor."""

    values: dict
    target: Any
    profile: dict
    effective_parameters: dict
    parameter_decisions: list
    text: dict
    references: dict
    validation: Any
    policy: dict|None
    authoring_policy: dict|None

    def __init__(self):
        raise TypeError('acquire generation inputs through their domain checks')

    @classmethod
    def acquire(cls,values:dict,*,resolve_target,prepare_references,preflight_references=None,
                evidence,check=None,validation_factory=None,render_presets=None,
                authoring_task=None,read_authoring=None,authoring_source=None):
        """Run the same checks under an aggregate reporter or a standalone call.

        The reporter invokes each action and records its diagnostics. Only
        actions that actually return supply values to the result. A blocked or
        failed action leaves no completed GenerationInputs to consume.
        """
        import generation_payload_builder as builder
        import render_contract_lib as render
        from production_spec import require as require_spec
        from prompt_plot import validate_prompt_plot
        from prompt_weighting import selected as selected_weighting
        from prompt_retrieval import require_generation_retrieval
        from model_prompt_input import resolve_prompt_input
        import model_authoring_policy as owner_policy
        import tag_rendering_policy

        render_presets = render_presets if render_presets is not None else render.RenderPresets()
        values=dict(values)
        specification=values.get('production_spec')
        selected_intent=values.get('render_intent')
        if isinstance(specification,dict) and selected_intent is None:
            values['render_intent']=specification.get('render_intent')
        authored=freeze(values)
        facts={}

        def perform(name,action):
            def acquire():
                result=action()
                facts[name]=result
                return result
            return check(name,acquire) if check is not None else acquire()

        def specification():
            value=authored.get('production_spec')
            if value is not None:
                require_spec(value, render_presets=render_presets)
                if selected_intent is not None and selected_intent!=value['render_intent']:
                    raise ValueError('selected render intent differs from its production specification')
            elif any(authored.get(key) is not None for key in ('state_snapshot','state_graphs','state_lineage')):
                raise ValueError('selected state artifacts require their production specification')
            return value
        perform('specification',specification)

        def plot():
            value=authored.get('plot')
            if value is None:return None
            report=validate_prompt_plot(value)
            errors=report.get('errors',[])+report.get('approval_errors',[])
            if errors or not report['approved']:
                raise ValueError('; '.join(errors) or 'plot approval is required')
            return value
        perform('plot',plot)

        def creative():
            value=authored.get('creative_intent')
            if value is None:return None
            if not isinstance(value,dict):raise ValueError('creative intent must be an object')
            return value
        perform('creative-intent',creative)
        perform('target-contract',resolve_target)
        if authored.get('prepared_reference_set') is not None:
            if preflight_references is not None:
                perform('dependency-preflight',preflight_references)
            perform('reference-preparation',prepare_references)
        else:
            facts['reference-preparation']=builder.empty_stateless_reference_set()

        if authored.get('request_validation') is not None or validation_factory is not None:
            def validation():
                from input_contracts import acquire_validation
                record=authored.get('request_validation')
                if record is None:return validation_factory(facts['target-contract'])
                return acquire_validation(record,evidence)
            perform('request-validation-evidence',validation)

        def reference_text():
            from reference_delivery import bindings
            from model_rendition import reference_contract, resolve_reference_channels
            target = facts['target-contract']
            prepared = facts['reference-preparation']
            rows = bindings(prepared['transport_mode'], prepared['selected_references'], prepared['single_board'])
            mode = 'none'
            if rows:
                validation, policy = facts['request-validation-evidence']
                record = validation.record
                local = evidence.at(record['execution_policy']) if record.get('execution_policy') else evidence
                contract = reference_contract(policy.get('reference_instruction_transport'), local,
                    record['target'], policy.get('text_dialect') or target.model.get('prompt_dialect'), rows)
                mode = contract['mode']
            negative = authored['negative_transport']
            if negative == 'auto':
                negative = target.model.get('negative_transport_mode')
            return freeze(resolve_reference_channels(authored, rows, reference_mode=mode, negative_transport=negative))
        perform('reference-input', reference_text)

        def intent():
            value=authored.get('render_intent')
            texts = facts['reference-input']
            render.validate_intent(value,prompt=texts['channels'][texts['selected_channel']]['text'],
                                   render_presets=render_presets)
            return value
        perform('render-intent',intent)
        perform('execution-profile',lambda:freeze(render.selected_profile(
            facts['target-contract'].model,facts['target-contract'].offering)))

        def controls():
            target=facts['target-contract'];profile=facts['execution-profile']
            intent=authored['render_intent']
            selection=owner_policy.resolve(target.model,source=authoring_source)
            spec = (authoring_task or {}).get('generation', {}).get('production_spec')
            owner_policy.rating_choice(selection,intent,source=(
                {'file':spec,'pointer':['render_intent','rating']} if spec else
                {'pointer':['generation','render_intent','rating']}))
            parameters=authored['parameters']
            binding=None
            if selection is not None:
                resolution=intent.get('resolution_request')
                requested=owner_policy.request_source(authoring_task,read_authoring) if resolution and authoring_task else None
                binding=owner_policy.binding(selection,target.offering,resolution=resolution,request=requested)
                parameters=owner_policy.bound_parameters(binding,parameters,resolution=resolution)
            facts['authoring-policy']=binding
            facts['resolved-authored-parameters']=freeze(parameters)
            return freeze(render._parameters_from_profile(target.model,profile,
                intent['execution_mode'],parameters))
        perform('execution-controls',controls)
        if 'count' in authored:
            def quantity():
                contract={'model_card':{'execution_profile':facts['execution-profile']},
                          'intent':facts['render-intent']}
                return render.dispatch_values(contract,seed=authored['seed'],count=authored['count'])
            perform('execution-quantity',quantity)
        def negative_provenance_document():
            normalized = builder.normalize_negative_provenance(authored.get('negative_provenance'))
            for item in normalized['recommended_prompt_exclusions']:
                evidence.basis(item['evidence'])
            return freeze(normalized)
        if authored.get('negative_provenance') is not None:
            perform('negative-provenance', negative_provenance_document)
        else:
            facts['negative-provenance']=freeze(builder.normalize_negative_provenance(None))

        task = authoring_task or {}
        prompt_sources = {
            'prompt': {'file': task.get('delivery', {}).get('path')},
            'integrated_prompt': {'file': task.get('generation', {}).get('integrated_prompt')},
            'negative_prompt': {'file': task.get('generation', {}).get('negative')},
            'native_negative': {'file': task.get('generation', {}).get('native_negative')},
        }

        def channels():
            target=facts['target-contract'];profile=facts['execution-profile']
            mode=facts['render-intent']['execution_mode']
            sources = facts['reference-input']['channels']
            syntax=selected_weighting(facts['execution-controls'][0],profile['modes'][mode]['prompt_syntax'])
            receipt=authored.get('retrieval_record')
            vocabulary=receipt.get('vocabulary') if isinstance(receipt,dict) else None
            texts=owner_policy.render_channels(sources,facts['authoring-policy'],facts['render-intent'],
                syntax=syntax,recommended_positive=target.model.get('recommended_positive_prompt'),
                dialect=vocabulary.get('dialect_guidance') if isinstance(vocabulary,dict) else None,
                sources=prompt_sources)
            result = builder.prepare_text_transports(model_id=target.model_id,model_record=target.model,
                prompt=texts['prompt'],negative_prompt=texts['negative_prompt'],
                integrated_prompt=texts['integrated_prompt'],native_negative=texts['native_negative'],
                negative_transport=authored['negative_transport'],
                critical_avoidance_integrated=authored['critical_avoidance_integrated'],
                recommendation_exclusions=facts['negative-provenance']['recommended_prompt_exclusions'],
                weighting_syntax=syntax)
            result['reference_text'] = facts['reference-input']
            return freeze(result)
        perform('negative-transport',channels)

        def retrieval():
            target=facts['target-contract']
            tag_input=resolve_prompt_input(target.model)['mode']=='tag-based'
            syntax=selected_weighting(facts['execution-controls'][0],
                facts['execution-profile']['modes'][facts['render-intent']['execution_mode']]['prompt_syntax']) if tag_input else 'literal'
            texts = facts['reference-input']
            report=require_generation_retrieval(authored.get('retrieval_record'),
                prompt=texts['channels'][texts['selected_channel']]['text'],plot=authored.get('plot'),
                model_record=target.model,negative=facts['negative-transport']['selected_negative'] if tag_input else '',syntax=syntax)
            if tag_input:
                from prompt_vocabulary_selection import require_final_selection
                final=facts['negative-transport']
                selection=require_final_selection(authored['retrieval_record']['vocabulary'],
                    prompt=final['selected_prompt'],negative=final['selected_negative'],model_record=target.model,syntax=syntax)
                intent=facts['render-intent']
                rating=None
                if facts['authoring-policy'] is not None:
                    rating=owner_policy.verify_rating(final['selected_prompt'],final['selected_negative'],
                        facts['authoring-policy'],intent,syntax=syntax,dialect=selection['dialect_guidance'])
                sources=(tag_rendering_policy.acquire_sources(authoring_task,read_authoring,intent=intent)
                         if authoring_task is not None else None)
                tag_rendering_policy.require_style(target.model,prompt=final['selected_prompt'],
                    negative=final['selected_negative'],vocabulary=selection,syntax=syntax,intent=intent,sources=sources,
                    exclusions=facts['negative-provenance']['recommended_prompt_exclusions'],rating=rating)
            return report
        perform('retrieval',retrieval)
        required={'specification','plot','creative-intent','target-contract','reference-preparation','render-intent',
                  'execution-profile','execution-controls','negative-provenance','negative-transport','retrieval','reference-input'}
        if authored.get('prepared_reference_set') is not None and preflight_references is not None:
            required.add('dependency-preflight')
        if authored.get('request_validation') is not None or validation_factory is not None:required.add('request-validation-evidence')
        if 'count' in authored:required.add('execution-quantity')
        if not required<=facts.keys():return None
        result=object.__new__(cls)
        actual={**authored,'negative_provenance':facts['negative-provenance'],
                'parameters':facts['resolved-authored-parameters']}
        if 'request-validation-evidence' in facts:
            actual['request_validation']=facts['request-validation-evidence'][0].record
        fields={'values':freeze(actual),'target':facts['target-contract'],'profile':facts['execution-profile'],
                'effective_parameters':facts['execution-controls'][0],'parameter_decisions':facts['execution-controls'][1],
                'text':facts['negative-transport'],'references':freeze(facts['reference-preparation']),
                'validation':facts.get('request-validation-evidence',(None,None))[0],
                'policy':facts.get('request-validation-evidence',(None,None))[1],
                'authoring_policy':facts['authoring-policy']}
        for name,value in fields.items():object.__setattr__(result,name,value)
        return result
