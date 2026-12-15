#!/usr/bin/env python3
"""Choose a render intent, inspect model guidance, or compile an explicit plan."""
from __future__ import annotations
import operation_context as _operation_context
import argparse
import json
import sys
from pathlib import Path
import model_suitability as suitability
import render_contract_lib as r


def load(path: str):
    from state_protocol import parse_json
    return parse_json(Path(path).read_text(encoding='utf-8'))


def measured_basis(model_id: str, record: dict, offering: dict | None) -> dict | None:
    """Verify the adopted observed request profile a measured basis names; None for any other basis.

    Request validation checks the observed profile, its observation and the adoption
    decision. The offering's own contract hash includes the execution profile that names
    the basis, so the observation is held to the current service record and
    transport, and to its own recorded offering contract.
    """
    owner = offering if offering is not None else record
    profile = owner.get('execution_profile')
    reference = r.observed_profile_reference(profile) if profile is not None else None
    if reference is None:
        return None
    if offering is None:
        raise ValueError('a measured basis rests on a request observed on one service; declare the execution profile on that offering')
    import request_contract as rc
    import request_validation
    import runtime_evidence
    import service_profile
    import transport_contract
    from catalog_retrieval.runtime import load_pack_catalog
    reader = runtime_evidence.reader(None)
    contract = runtime_evidence.model_space(model_id) + '/' + reference['path']
    selected = reader.select(contract)
    if selected['sha256'] != reference['sha256']:
        raise ValueError('the observed profile a measured basis names has other content: ' + reference['path'])
    observed = reader.json(selected)
    if not isinstance(observed, dict) or observed.get('artifact_type') != 'observed-request-profile' \
            or not isinstance(observed.get('observation'), dict) or not isinstance(observed.get('execution'), dict):
        raise ValueError('a measured basis names an adopted observed request profile: ' + reference['path'])
    resource = load_pack_catalog().resources.get('service-profiles')
    if resource is None:
        raise ValueError('the active packs provide no service-profiles resource')
    service = service_profile.load_service(offering['service'], Path(resource.path))
    transport = transport_contract.load(service['transport'])
    current = rc.execution_hashes(service, offering, Path(transport.__file__), model=record, policy=None)
    recorded = observed['execution']
    for key in ('service_execution_sha256', 'transport_sha256'):
        if recorded.get(key) != current[key]:
            raise ValueError('the observed profile a measured basis names was observed with another ' + key.split('_')[0])
    target = {'service': offering['service'], 'model_identifier': offering['model_identifier'],
              'operation': transport.OPERATIONS[record.get('operation_kind') or 'generation']}
    return request_validation.build_record(
        {'mode': 'observed-profile', 'contract': contract,
         'evidence': reader.at(selected).qualify(observed['observation']['path']), 'execution_policy': None},
        reader, expected_target=target, execution=recorded)


def available_models(operation: str, service: str | None, runtime) -> dict:
    """List complete catalog advice and executable inspection in this runtime."""
    from catalog_retrieval.runtime import load_pack_catalog
    rows, errors = [], []
    for entry in sorted(load_pack_catalog().entries, key=lambda item: item.record['id']):
        if entry.kind != 'model' or entry.record.get('operation_kind', 'generation') != operation:
            continue
        record = entry.record
        offerings = record.get('offerings') or [None]
        for offering in offerings:
            selected_service = (offering or {}).get('service')
            if service is not None and selected_service != service:
                continue
            argv = [sys.executable, str(Path(__file__).resolve()), 'model', '--model', record['id']]
            if selected_service is not None:
                argv += ['--service', selected_service]
            argv += runtime.command_arguments()
            try:
                measured_basis(record['id'], record, offering)
                card = r.model_card(record, offering)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                errors.append({'model': record['id'], 'service': selected_service, 'reason': str(exc)})
                continue
            rows.append({'model': record['id'], 'service': selected_service,
                'model_identifier': (offering or {}).get('model_identifier', record['id']),
                'card': card, 'next_action': {'action': 'inspect-model', 'argv': argv,
                    'reason': 'Inspect this exact model and service in the selected pack runtime.'}})
    return {'operation': operation, 'service': service, 'models': rows,
            'resolution_errors': errors,
            'note': 'Catalog advice describes declared inputs. No request was sent or checked by this listing.'}


def main(argv=None) -> int:
    parser = _operation_context.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('presets', help='List orthogonal finish choices; no model or subject is selected')
    make = sub.add_parser('intent', help='Select an image operation and optional complete rendering preset')
    make.add_argument('--preset', help='Adopt this preset\'s complete rendering envelope')
    make.add_argument('--mode', required=True, choices=sorted(r.MODES))
    make.add_argument('--chosen-by', choices=['user','agent'],
                      help='Who selected the rendering treatment. Use user when a tag treatment is directly requested.')
    make.add_argument('--reason')
    make.add_argument('--request-quote', help='Literal user or applied-source text that specifies the rendering')
    make.add_argument('--adopted-source', help='Applied source ID for --request-quote; otherwise the actual user request')
    make.add_argument('--presentation')
    make.add_argument('--prompt-expression', help='Exact span for a selected rendering declaration; complete before generation')
    make.add_argument('--rating', metavar='VALUE',
                      help='Set render_intent.rating to one content_rating.values entry from the model card. '
                           'Preparation checks the selected model and adds its tag to the positive request.')
    make.add_argument('--out')
    check = sub.add_parser('validate-intent');check.add_argument('file')
    check.add_argument('--draft', action='store_true')
    check = sub.add_parser('validate-profile');check.add_argument('file')
    preferences = sub.add_parser('preferences', help='Inspect or install the author\'s complete model selection preferences')
    preferences.add_argument('--file', help='Validated preferences to install in the configuration home')
    diagnose = sub.add_parser('diagnose', help='Check saved failure evidence without retrying generation')
    diagnose.add_argument('--root', required=True)
    diagnose.add_argument('--failure', required=True, help='Failure assessment path relative to the Studio root')
    diagnose.add_argument('--model', help='Known catalog model; its offering must match the saved failure target')
    from pack_runtime_cli import add_pack_runtime_arguments
    add_pack_runtime_arguments(diagnose)
    add_pack_runtime_arguments(preferences)
    models = sub.add_parser('models', help='List model guidance for an operation and optional service')
    models.add_argument('--operation', required=True, choices=sorted(suitability.OPERATIONS))
    models.add_argument('--service')
    add_pack_runtime_arguments(models)
    for command in ('model', 'compile', 'assess'):
        p = sub.add_parser(command)
        if command == 'assess':
            target = p.add_mutually_exclusive_group(required=True)
            target.add_argument('--model')
            target.add_argument('--model-identifier', help='Exact external interface identifier when no catalog record is used')
            p.add_argument('--operation', choices=sorted(suitability.OPERATIONS))
            p.add_argument('--use-case', action='append', required=True)
            p.add_argument('--mode', required=True, choices=sorted(r.MODES))
            p.add_argument('--alternative-model', action='append', default=[], metavar='MODEL[=SERVICE]',
                           help='Compare a catalog model on its sole offering, or on an explicitly named service')
        else:
            p.add_argument('--model', required=True)
        p.add_argument('--service')
        if command in {'assess', 'compile'}:
            p.add_argument('--reference-count', type=int, default=0, help='Number of supplied images for a media operation')
        add_pack_runtime_arguments(p)
        if command == 'compile':
            p.description = 'Resolve the selected interface controls and rendering intent without sending a request.'
            p.epilog = ('Parameter failures report problems with a control name (null for a combined constraint), '
                        'status, required_action and, when applicable, the expected schema or available selections.')
            p.add_argument('--intent', required=True);p.add_argument('--parameters', required=True)
            p.add_argument('--prompt-file', required=True)
            p.add_argument('--request-file', help='Actual user request containing a declared primary resolution change')
            p.add_argument('--out');p.add_argument('--text', action='store_true')
    args = parser.parse_args(argv)
    from pack_manager import PackError
    render_presets = r.RenderPresets()
    configured = False
    try:
        if args.command == 'presets':
            result = {'presets':list(r.presets(render_presets=render_presets).values()),
                      'custom':'Set preset=null and record only selected axes; an empty axes object adds no constraints.'}
        elif args.command == 'intent':
            basis = None
            if args.adopted_source and not args.request_quote:
                raise ValueError('--adopted-source requires --request-quote')
            if args.request_quote:
                basis = {'kind': 'adopted-source' if args.adopted_source else 'user-request',
                         'quote': args.request_quote}
                if args.adopted_source:
                    basis['source'] = args.adopted_source
            if args.preset is None:
                if any(value is not None for value in (args.chosen_by, args.reason, args.presentation, args.prompt_expression, basis)):
                    raise ValueError('rendering selection options require --preset; author custom rendering in an intent document')
                result = r.operation_intent(args.mode)
            else:
                result = r.make_intent(args.preset, mode=args.mode, chosen_by=args.chosen_by,
                                      reason=args.reason, presentation=args.presentation,
                                      prompt_expression=args.prompt_expression or '',render_presets=render_presets,
                                      basis=basis)
            if args.rating is not None:
                result['rating'] = args.rating
                r.validate_intent(result, for_generation=False, render_presets=render_presets)
        elif args.command == 'validate-intent':
            r.validate_intent(load(args.file), for_generation=not args.draft,render_presets=render_presets);result={'ok':True}
        elif args.command == 'validate-profile':
            r.validate_profile(load(args.file));result={'ok':True}
        elif args.command == 'preferences':
            from pack_runtime_cli import resolve_pack_runtime
            from catalog_api import configure_pack_runtime
            runtime = resolve_pack_runtime(parser, args)
            configure_pack_runtime(runtime.settings);configured=True
            if args.file:
                result = {'ok': True, **suitability.install_preferences(load(args.file))}
            else:
                value, witness = suitability.load_preferences()
                result = {'preferences': value, 'source': witness, 'path': str(suitability.preferences_path())}
        elif args.command == 'models':
            from pack_runtime_cli import resolve_pack_runtime
            from catalog_api import configure_pack_runtime
            runtime = resolve_pack_runtime(parser, args)
            configure_pack_runtime(runtime.settings);configured=True
            result = available_models(args.operation, args.service, runtime)
        elif args.command == 'diagnose':
            from input_evidence import InputEvidence
            from pack_runtime_cli import resolve_pack_runtime
            from catalog_api import configure_pack_runtime
            runtime = resolve_pack_runtime(parser, args)
            configure_pack_runtime(runtime.settings);configured=True
            root = Path(args.root).resolve()
            reader = InputEvidence(root)
            record = None
            if args.model:
                from generation_references import resolve_model_record
                _, record = resolve_model_record(args.model)
            result = suitability.diagnose(reader.json(reader.select(args.failure)), root, record=record)
        else:
            from pack_runtime_cli import resolve_pack_runtime
            from catalog_api import configure_pack_runtime
            from generation_references import resolve_model_record
            from model_contract import select_offering
            external = args.command == 'assess' and args.model_identifier is not None
            runtime = resolve_pack_runtime(parser, args)
            configure_pack_runtime(runtime.settings);configured=True
            if external:
                if not args.service or not args.operation:
                    raise ValueError('external assessment requires --service and --operation')
                model_id, record = None, {'operation_kind': args.operation}
                offering = {'service': args.service, 'model_identifier': args.model_identifier}
            else:
                model_id, record = resolve_model_record(args.model)
                offering = select_offering(record, args.service)
            if args.command == 'model':
                result = r.model_card(record, offering)
                measured_basis(model_id, record, offering)
            elif args.command == 'assess':
                preferences, witness = suitability.load_preferences()
                options = {'use_cases': args.use_case, 'mode': args.mode, 'reference_count': args.reference_count,
                           'operation': args.operation, 'preferences': preferences, 'witness': witness}
                result = {'selected': suitability.assess(record, offering, **options),
                          'alternatives': [], 'alternative_resolution_errors': []}
                for name in dict.fromkeys(args.alternative_model):
                    alternative_name, separator, alternative_service = name.partition('=')
                    try:
                        if not alternative_name or (separator and not alternative_service):
                            raise ValueError('an alternative names MODEL or MODEL=SERVICE')
                        alternative_id, alternative = resolve_model_record(alternative_name)
                        alternative_offering = select_offering(alternative, alternative_service if separator else None)
                        result['alternatives'].append(suitability.assess(alternative, alternative_offering, **options))
                    except (ValueError, KeyError) as exc:
                        result['alternative_resolution_errors'].append({
                            'model': alternative_name, 'service': alternative_service if separator else None,
                            'reason': str(exc)})
                result['suggested_models'] = [
                    {key: row[key] for key in ('model', 'service', 'model_identifier')}
                    for row in result['alternatives']
                                              if row['selection_status'] == 'candidate']
            else:
                if args.reference_count < 0:
                    raise ValueError('reference count must be nonnegative')
                from catalog_retrieval.runtime import load_pack_catalog
                render_presets = r.RenderPresets(source=load_pack_catalog().builder_inputs)
                request = None
                if args.request_file:
                    from execution_contract import digest
                    raw = Path(args.request_file).read_bytes()
                    request = {'path': args.request_file, 'sha256': digest(raw), 'text': raw.decode('utf-8')}
                result = r.compile_contract(record, offering, load(args.intent), load(args.parameters),
                    prompt=Path(args.prompt_file).read_text(encoding='utf-8'),reference_count=args.reference_count,
                    render_presets=render_presets,authoring_request=request)
        raw = json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+'\n'
        if getattr(args,'out',None):
            path=Path(args.out)
            with path.open('x',encoding='utf-8',newline='\n') as f:f.write(raw)
        print(r.summary(result) if getattr(args,'text',False) else raw, end='\n' if getattr(args,'text',False) else '')
        return 0
    except (ValueError,OSError,KeyError,TypeError,PackError) as exc:
        result = {'ok': False, 'errors': [str(exc)]}
        if isinstance(exc, r.ParameterErrors):
            result['problems'] = exc.problems
        print(json.dumps(result,ensure_ascii=False));return 1
    finally:
        if configured:
            from catalog_api import configure_pack_runtime
            configure_pack_runtime(None)

if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(_operation_context.run_cli(main))
