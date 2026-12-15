"""Bind image inputs and exact external requests for ordinary generation or editing.

This is the shared input owner. Semantic editing adds change/preserve meaning;
the prepared-reference-set remains the owner of selected source provenance.
"""
from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import execution_contract as c
import request_contract as rc
import prompt_weighting
from model_prompt_input import resolve_prompt_input, uses_tag_input
from model_contract import require_prompt_recommendations

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / 'schemas/authoring/image-input-plan.schema.json'
DERIVED = {'plan_sha256', 'binding_sha256', 'status', 'prepared_reference_set',
           'prepared_references_sha256', 'external_transport'}
PROMPT_CONSTRAINTS = ('max_positive_prompt_chars', 'max_negative_prompt_chars',
                      'supports_negative_prompt', 'recommended_positive_prompt',
                      'recommended_negative_prompt', 'negative_transport_mode')


def _structure(plan: Any) -> None:
    from state_protocol import validate_against_schema
    errors = validate_against_schema(plan, c.load(SCHEMA))
    if errors:
        raise ValueError('image input plan: ' + '; '.join(errors))
    model = plan['model']
    contract = resolve_prompt_input(model)
    if (model['catalog_status'] == 'defined') != (model['catalog_model'] is not None):
        raise ValueError('defined models name their catalog record; missing models record null')
    references = plan.get('references', [])
    ids = [row['id'] for row in references]
    if len(set(ids)) != len(ids):
        raise ValueError('duplicate reference id')
    from reference_delivery import validate_authority_scope, validate_subject_uses
    for row in references:
        validate_authority_scope({'controls': row['use_for'], 'must_not_control': row['do_not_transfer']})
        validate_subject_uses(row.get('subject_uses', []))
    external = plan['external_request']
    if external is None:
        return
    fields = external.get('reference_fields', [])
    if [row['reference'] for row in fields] != ids:
        raise ValueError('external reference fields must cover every selected reference in order')
    if contract['mode'] != 'tag-based' and 'vocabulary_record' in external:
        raise ValueError('a vocabulary record belongs to a tag-based external input')
    paths = [external[key] for key in ('model_field', 'prompt_field', 'negative_field', 'count_field', 'operation_field')
             if external.get(key) is not None]
    declaration = external.get('prompt_syntax')
    if declaration is not None:
        prompt_weighting.validate_declaration(declaration)
        if declaration['control'] is not None:
            paths.append(declaration['control']['field'])
    for index, path in enumerate(paths):
        if any(rc.overlaps(path, other) for other in paths[:index]):
            raise ValueError('external request fields overlap')
    media = []
    refs = {row['id']: row for row in references}
    for row in fields:
        path = row['field']
        for other in paths:
            if rc.overlaps(path, other):
                raise ValueError('external request fields overlap: '
                    f"reference {row['reference']!r} at {json.dumps(path, ensure_ascii=False)} "
                    f'conflicts with request field {json.dumps(other, ensure_ascii=False)}')
        for other in media:
            if rc.overlaps(path, other['field']):
                left, right = refs[row['reference']], refs[other['reference']]
                same_bytes = (left.get('sha256') is not None and left.get('sha256') == right.get('sha256')) or left['file'] == right['file']
                prepared_origin = plan.get('prepared_references') is not None
                if (path != other['field'] or row['value'] != other['value']
                        or row.get('local_file') != other.get('local_file') or not (same_bytes or prepared_origin)):
                    raise ValueError('external media fields overlap without identical bytes and value: '
                        f"reference {row['reference']!r} at {json.dumps(path, ensure_ascii=False)} conflicts with "
                        f"reference {other['reference']!r} at {json.dumps(other['field'], ensure_ascii=False)}")
        media.append(row)


def _attachment_positions(fields: list[dict]) -> dict[tuple, int]:
    """Order actual array media positions, retaining declared order between native slots."""
    groups: dict[tuple, set[tuple]] = {}
    for field in fields:
        path = tuple(field['field'])
        shape = tuple(None if type(part) is int else part for part in path)
        groups.setdefault(shape, set()).add(path)
    ordered = []
    for paths in groups.values():
        ordered.extend(sorted(paths, key=lambda path: tuple(part for part in path if type(part) is int)))
    return {path: index for index, path in enumerate(ordered, 1)}


def _reference_bindings(plan: dict, external: dict, *, prepared: dict | None = None) -> list[dict]:
    if 'references' not in plan:
        return []
    positions = _attachment_positions(external['reference_fields'])
    prepared = prepared if prepared is not None else plan.get('prepared_reference_set')
    if prepared is not None:
        from reference_delivery import bindings
        rows = bindings(prepared['transport_mode'], prepared['selected_references'], prepared['single_board'])
        for row, field, reference in zip(rows, external['reference_fields'], plan['references'], strict=True):
            row['reference_id'] = reference['id']
            row['request_field'] = list(field['field'])
            row['attachment_number'] = positions[tuple(field['field'])]
            row.setdefault('subject_uses', [])
        return rows
    rows = [
        {'reference_number': index, 'reference_id': reference['id'],
         'attachment_number': positions[tuple(field['field'])], 'request_field': list(field['field']),
         'region_pixels': None, 'role': reference['role'],
         'controls': list(reference['use_for']),
         'must_not_control': list(reference['do_not_transfer']),
         'subject_uses': copy.deepcopy(reference.get('subject_uses', []))}
        for index, (reference, field) in enumerate(zip(plan['references'], external['reference_fields']), 1)
    ]
    return rows


def resolve_request_text(plan: dict, external: dict, request: Any, *, prompt: str | None = None,
                         prepared: dict | None = None, prompt_source: Mapping | None = None,
                         vocabulary_sources: Mapping | None = None,
                         recommended_positive: str = '') -> tuple[Any, dict | None]:
    """Resolve one editable request before inspecting its actual model text.

    A source request owns its literal prompt. A materialized plan retains the
    compiler's exact source/expansion record beside the final request file.
    Either form is recomputed from current reference uses, never a success flag.
    """
    if resolve_prompt_input(plan['model'])['mode'] == 'none':
        if external.get('prompt_field') is not None or external.get('negative_field') is not None:
            raise ValueError('a model without a prompt surface cannot bind text fields')
        if external.get('reference_text') is not None:
            raise ValueError('a model without a prompt surface cannot bind reference text')
        return copy.deepcopy(request), None
    from model_rendition import resolve_reference_channels, validate_reference_channels
    rows = _reference_bindings(plan, external, prepared=prepared)
    mode = 'authored-rendition' if rows else 'none'
    recorded = external.get('reference_text')
    if recorded is None:
        sources = {'prompt': rc.get(request, external['prompt_field']) if prompt is None else prompt,
                   'negative_prompt': rc.get(request, external['negative_field'])
                       if external.get('negative_field') is not None else ''}
        c.text(sources['prompt'], 'external instruction prompt')
        if not isinstance(sources['negative_prompt'], str):
            raise ValueError('external negative prompt must be text')
        record = resolve_reference_channels(sources, rows,
            reference_mode=mode, negative_transport='separate-field')
    else:
        record = validate_reference_channels(recorded, rows,
            reference_mode=mode, negative_transport='separate-field')
        if prompt is not None and record['channels']['prompt']['source_text'] != prompt:
            raise ValueError('external reference input source differs from the production delivery')
        if any(record['channels'][name]['source_text'] for name in ('integrated_prompt', 'native_negative')):
            raise ValueError('external reference text uses an undeclared text channel')
    from model_authoring_policy import render_channels
    policy = external.get('authoring_policy')
    syntax = 'literal'
    sources = {}
    if policy is not None:
        syntax = prompt_weighting.selected(request, external.get('prompt_syntax', {'default': 'literal', 'control': None}))
        locations = vocabulary_sources or vocabulary_input_sources(external, prompt_source=prompt_source,
            request_source={'file': external.get('file')})
        sources = {'prompt': locations.get('prompt_sha256'), 'negative_prompt': locations.get('negative_sha256')}
    texts = render_channels(record['channels'], policy, external.get('render_intent'), syntax=syntax,
                            recommended_positive=recommended_positive, sources=sources)
    actual = copy.deepcopy(request)
    for name, field in (('prompt', 'prompt_field'), ('negative_prompt', 'negative_field')):
        path = external.get(field)
        expected = texts[name]
        if path is None:
            if expected:
                raise ValueError('external reference text declares an absent text field')
        elif recorded is None:
            rc.put(actual, path, expected)
        elif rc.get(request, path) != expected:
            raise ValueError('external request text differs from its consumed reference source: ' + field)
    return actual, record


def reference_bindings(plan: dict, *, base: Path | None = None) -> list[dict]:
    """Project authored scopes onto exact external fields before request authoring."""
    _structure(plan)
    if plan['external_request'] is None:
        raise ValueError('external reference instructions require an external_request binding')
    prepared = None
    if plan.get('prepared_references') is not None:
        if base is None:
            raise ValueError('prepared reference instructions require the Studio base directory')
        import production_store
        from generation_references import validate_prepared_reference_set
        base = Path(base)
        prepared_path = c.local(base, plan['prepared_references'])
        prepared = validate_prepared_reference_set(
            c.decode(production_store.stable_bytes(base, plan['prepared_references'])),
            package_root=prepared_path.parent)
        _reference_rows(plan, prepared, require_hash=False)
    return _reference_bindings(plan, plan['external_request'], prepared=prepared)


def _matching_media_paths(value: Any, pattern: tuple, prefix: tuple = ()):
    """Visit declared media field shapes across every actual array position."""
    if not pattern:
        yield prefix
    elif pattern[0] is None:
        if isinstance(value, list):
            for index, item in enumerate(value):
                yield from _matching_media_paths(item, pattern[1:], prefix + (index,))
    elif isinstance(value, dict) and pattern[0] in value:
        yield from _matching_media_paths(value[pattern[0]], pattern[1:], prefix + (pattern[0],))


def _normalized_request_text(request: Any, external: dict) -> Any:
    result = copy.deepcopy(request)
    for name in ('prompt_field', 'negative_field'):
        path = external.get(name)
        if path is None:
            continue
        value = rc.get(result, path)
        if value is not None:
            rc.put(result, path, prompt_weighting.normalize_model_text(value))
    return result


def check_delivery(external: dict, request: Any, prompt: str, *, delivery_file: str | None = None) -> None:
    """Compare literal source texts independently of rendering and reference expansion."""
    if external['prompt_field'] is None:
        return
    record = external.get('reference_text')
    compared_prompt = (record['channels']['prompt']['source_text'] if record is not None
                       else rc.get(request, external['prompt_field']))
    c.text(compared_prompt, 'external instruction prompt')
    if prompt_weighting.normalize_model_text(compared_prompt) != prompt_weighting.normalize_model_text(prompt):
        from production_diagnostics import ProductionError
        def newlines(value):
            pairs = value.count('\r\n')
            return {'crlf': pairs, 'lf': value.count('\n') - pairs, 'cr': value.count('\r') - pairs}
        def lf(value):
            return value.replace('\r\n', '\n').replace('\r', '\n')
        raise ProductionError('PROMPT_DELIVERY_MISMATCH',
            'external request prompt differs from the production delivery', phase='image-input',
            file=external['file'],
            pointer='$' + ''.join('[' + json.dumps(part, ensure_ascii=False) + ']' for part in external['prompt_field']),
            delivery_file=delivery_file, comparison='exact-utf8-text',
            request_newlines=newlines(compared_prompt), delivery_newlines=newlines(prompt),
            newline_only_difference=lf(compared_prompt) == lf(prompt),
            guidance={'document_path': 'references/runtime/production-external-inputs.md#exact-target-and-provider-schema',
                      'schema': 'schemas/authoring/image-input-plan.schema.json'},
            required_action='Use build-inputs to derive the request from the single delivery source. '
                            'Correct any remaining content or internal line-ending difference.')


def _request(plan: dict, external: dict, request: Any) -> None:
    if not isinstance(request, (dict, list)):
        raise ValueError('external request must be one JSON object or array')
    target = plan['model']['target']
    if external['model_field'] is not None and rc.get(request, external['model_field']) != target['model_identifier']:
        raise ValueError('external request substitutes the selected model identifier')
    if external['operation_field'] is not None and rc.get(request, external['operation_field']) != target['operation']:
        raise ValueError('external request operation differs from the selected target')
    mode = resolve_prompt_input(plan['model'])['mode']
    if mode == 'none':
        if external['prompt_field'] is not None or external.get('negative_field') is not None:
            raise ValueError('a model without a prompt surface cannot bind text fields')
    else:
        if external['prompt_field'] is None:
            raise ValueError('this model requires an external prompt field')
        actual_prompt = rc.get(request, external['prompt_field'])
        c.text(actual_prompt, 'external instruction prompt')
        if external.get('negative_field') is not None:
            if not isinstance(rc.get(request, external['negative_field']), str):
                raise ValueError('external negative prompt must be text')
        if 'prompt_syntax' in external:
            prompt_weighting.selected(request, external['prompt_syntax'])
    if external['count_field'] is not None:
        actual_count = rc.get(request, external['count_field'])
        if type(actual_count) is not int or actual_count != external['count']:
            raise ValueError('external output count differs from its declared request')
    fields = {tuple(row['field']) for row in external['reference_fields']}
    patterns = set()
    for row in external['reference_fields']:
        if rc.get(request, row['field']) != row['value']:
            raise ValueError('external request reference is missing or changed: ' + row['reference'])
        path = row['field']
        patterns.add(tuple(None if type(part) is int else part for part in path))
    for pattern in patterns:
        if any(path not in fields for path in _matching_media_paths(request, pattern)):
            raise ValueError('external media array contains an undeclared or missing reference')


def _model_contract(model: dict) -> tuple[dict, dict | None]:
    """Derive catalog guidance; unlisted inputs retain their acquired evidence.

    A selected catalog identity supplies omitted prompt metadata. An explicit
    conflicting declaration cannot replace it. Unlisted inputs without prompt
    evidence receive an unresolved contract with no invented basis.
    """
    from catalog_retrieval.runtime import load_pack_catalog
    from model_contract import select_offering
    from generation_references import resolve_model_record

    declared = resolve_prompt_input(model) if 'prompt_input' in model else None
    target = model['target']
    if model['catalog_status'] == 'defined':
        model_id, record = resolve_model_record(model['catalog_model'])
        offering = select_offering(record, target['service'])
        if offering is None or offering['model_identifier'] != target['model_identifier']:
            raise ValueError('image input target differs from the selected catalog offering')
    else:
        matches = [(entry.record['id'], entry.record, offering)
                   for entry in load_pack_catalog().entries if entry.kind == 'model'
                   for offering in entry.record.get('offerings', [])
                   if offering['service'] == target['service']
                   and offering['model_identifier'] == target['model_identifier']]
        if not matches:
            model['prompt_input'] = declared if declared is not None else resolve_prompt_input(model)
            return {'id': target['model_identifier'],
                    'prompt_input': copy.deepcopy(model['prompt_input']),
                    **({'prompt_dialect': model['prompt_dialect']}
                       if 'prompt_dialect' in model else {})}, None
        if len(matches) != 1:
            raise ValueError('the external target matches several catalog records; select its canonical model')
        model_id, record, offering = matches[0]
    contract = resolve_prompt_input(record)
    if ((declared is not None and declared != contract)
            or ('prompt_dialect' in model and model['prompt_dialect'] != record.get('prompt_dialect'))):
        raise ValueError('image input prompt contract differs from the resolved catalog model')
    model.update(catalog_status='defined', catalog_model=model_id, prompt_input=contract)
    if record.get('prompt_dialect') is not None:
        model['prompt_dialect'] = record['prompt_dialect']
    return record, offering


def _offering_text_fields(external: dict, request: Any, offering: dict | None) -> None:
    """Use declared provider role paths, not guesses based on field wording."""
    if offering is None:
        return
    roles = offering.get('request_keys', {})
    prompts = [rc.path_parts(key) for key in roles.get('prompt', [])]
    if prompts and external['prompt_field'] not in prompts:
        raise ValueError('external prompt field differs from the selected offering')
    if 'negative_field' in external:
        negatives = [rc.path_parts(key) for key in roles.get('negative prompt', [])]
        selected = external['negative_field']
        if selected is not None and selected not in negatives:
            raise ValueError('external negative field differs from the selected offering')
        if any(rc.present(request, path) and path != selected for path in negatives):
            raise ValueError('external request contains an unbound negative prompt field')


def _require_prompt_findings(report: dict) -> None:
    findings = report.get('findings')
    if not isinstance(findings, list) or any(not isinstance(row, dict) for row in findings):
        raise ValueError('external prompt check requires its recorded findings')
    problems = [row.get('message', row.get('check', 'unspecified prompt problem'))
                for row in findings if row.get('severity') == 'problem']
    if problems:
        raise ValueError('external prompt violates its declared target: ' + '; '.join(map(str, problems)))


def _inspect_prompt(prompt: str, negative: str, syntax: str, constraints: dict,
                    dialect: dict | None) -> dict:
    """Use the same grammar and declared limits for preparation and saved inputs."""
    from check_tag_prompt import inspect
    report = inspect(prompt, negative, None, constraints, dialect, syntax=syntax)
    _require_prompt_findings(report)
    return report


def vocabulary_input_sources(external: dict, *, prompt_source: Mapping | None = None,
                             request_source: Mapping | None = None) -> dict:
    """Locate text and grammar at their caller's input before any media relocation."""
    native = request_source if request_source is not None else {'file': external['file'], 'pointer': []}

    def field(path):
        return {'file': native['file'], 'pointer': [*(native.get('pointer') or []), *path]}

    result = {}
    if external.get('prompt_field') is not None:
        result['prompt_sha256'] = (copy.deepcopy(prompt_source) if prompt_source is not None
                                   else field(external['prompt_field']))
    if external.get('negative_field') is not None:
        result['negative_sha256'] = field(external['negative_field'])
    control = (external.get('prompt_syntax') or {}).get('control')
    if control is not None:
        result['syntax'] = field(control['field'])
    return result


def _vocabulary_problem(error, external: dict, *, sources: Mapping | None = None):
    """Describe a failed exact comparison using editable or captured input owners."""
    from production_diagnostics import ProductionError
    sources = vocabulary_input_sources(external) if sources is None else sources
    owners = {}
    for key, source in sources.items():
        parts = source.get('pointer')
        owners[key] = {'file': source['file'], 'pointer': '/' + '/'.join(
            str(part).replace('~', '~0').replace('/', '~1') for part in parts) if parts else None}
    kinds = {'prompt_sha256': 'positive text', 'negative_sha256': 'negative text',
             'model': 'model identity', 'prompt_input_sha256': 'model input contract',
             'dialect': 'dialect identity', 'dictionary_sha256': 'dictionary bytes',
             'dialect_sha256': 'dialect bytes', 'syntax': 'prompt grammar'}
    differences = [{'field': key, 'kind': kinds.get(key, key), **values,
                    **({'input': owners[key]} if key in owners else {})}
                   for key, values in error.differences.items()]
    selector = external.get('vocabulary_record') or {}
    first = next((row['input'] for row in differences if 'input' in row),
                 {'file': selector.get('path', external['file']),
                  'pointer': '/vocabulary/context' if selector.get('path') else None})
    locations = [owner['file'] + (owner['pointer'] or '') for key, owner in owners.items()
                 if key in {'prompt_sha256', 'negative_sha256'}]
    return ProductionError('INPUT_CONSISTENCY_ERROR', 'external vocabulary check: ' + str(error), phase='image-input',
        file=first['file'], pointer=first['pointer'],
        required_action='Search the exact positive and negative text from ' + ', '.join(locations) +
            ' with prompt_retrieval.py --search-vocabulary using the current model and grammar. '
            'Resolve its choices, follow its settle action and select that output at the existing '
            'vocabulary record selector.',
        guidance={'document_path': 'references/runtime/production-external-inputs.md#exact-target-and-provider-schema'},
        context_differences=differences, input_sources=owners, vocabulary_record=copy.deepcopy(selector))


def _prompt_check(external: dict, request: Any, model_record: dict, file, *, task: dict | None = None,
                  prompt_source: Mapping | None = None, vocabulary_sources: Mapping | None = None) -> dict:
    """Inspect actual external text; tag input also searches its vocabulary."""
    if resolve_prompt_input(model_record)['mode'] == 'none':
        return {'state': 'no-prompt', 'model': model_record['id'],
                'model_constraints': {}, 'vocabulary': None}
    prompt = prompt_weighting.normalize_model_text(rc.get(request, external['prompt_field']))
    negative = (prompt_weighting.normalize_model_text(rc.get(request, external['negative_field']))
                if external.get('negative_field') is not None else '')
    require_prompt_recommendations(model_record, prompt=prompt, negative_prompt=negative,
                                   native_negative=negative,
                                   recommendation_exclusions=external.get('recommendation_exclusions', ()))
    declaration = external.get('prompt_syntax', {'default': 'literal', 'control': None})
    grammar = prompt_weighting.selected(request, declaration)
    selection = None
    if resolve_prompt_input(model_record)['mode'] == 'tag-based':
        from prompt_vocabulary_selection import VocabularyContextMismatch, require_final_selection, require_for_model
        from state_protocol import validate_against_schema
        selector = external['vocabulary_record']
        receipt = c.decode(file(selector['path'], selector['sha256']))
        errors = validate_against_schema(receipt, c.load(ROOT / 'schemas/prompt-retrieval-record.schema.json'))
        if errors:
            raise ValueError('external vocabulary record: ' + '; '.join(errors))
        source = (prompt_weighting.normalize_model_text(external['reference_text']['channels']['prompt']['text'])
                  if external.get('reference_text') else prompt)
        context = (receipt.get('vocabulary') or {}).get('context', {})
        try:
            if source == prompt or context.get('prompt_sha256') == c.digest(prompt.encode('utf-8')):
                selection = require_for_model(receipt, prompt=prompt, negative=negative,
                                              model_record=model_record, syntax=grammar)
            else:
                authored = require_for_model(receipt, prompt=source, negative=negative,
                                             model_record=model_record, syntax=grammar)
                selection = require_final_selection(authored, prompt=prompt, negative=negative,
                                                    model_record=model_record, syntax=grammar)
        except VocabularyContextMismatch as exc:
            sources = (vocabulary_sources if vocabulary_sources is not None else
                       vocabulary_input_sources(external, prompt_source=prompt_source))
            raise _vocabulary_problem(exc, external, sources=sources) from exc
        intent = external.get('render_intent')
        from tag_rendering_policy import acquire_sources, require_style
        sources = acquire_sources(task, file, intent=intent) if task is not None else None
        rating = _policy_rating(external, request, prompt, negative, grammar, selection)
        require_style(model_record, prompt=prompt, negative=negative, vocabulary=selection, syntax=grammar,
                      intent=intent, sources=sources, rating=rating,
                      exclusions=external.get('recommendation_exclusions', ()))
    constraints = {key: copy.deepcopy(model_record[key]) for key in PROMPT_CONSTRAINTS
                   if key in model_record}
    inspection = _inspect_prompt(prompt, negative, grammar, constraints,
                                  selection['dialect_guidance'] if selection is not None else None)
    return {'state': 'vocabulary-checked' if selection is not None else 'syntax-checked',
            'model': model_record['id'], 'model_constraints': constraints,
            'vocabulary': selection, **inspection,
            **({'rendering_sources': sources} if selection is not None and sources is not None else {})}


def _policy_rating(external: dict, request: Any, prompt: str, negative: str,
                   grammar: str, selection: dict) -> str | None:
    policy = external.get('authoring_policy')
    if policy is None:
        return None
    from model_authoring_policy import bound_parameters, verify_rating
    intent = external.get('render_intent') or {}
    bound_parameters(policy, request, resolution=intent.get('resolution_request'), require_present=True)
    return verify_rating(prompt, negative, policy, intent, syntax=grammar, dialect=selection['dialect_guidance'])


def _bound_prompt_check(plan: dict, external: dict, request: Any, report: Any) -> None:
    """Check a saved report against immutable inputs; live preparation re-searches."""
    from state_protocol import validate_against_schema
    model = plan['model']
    contract = resolve_prompt_input(model)
    if contract['mode'] == 'none':
        model_id = model['catalog_model'] if model['catalog_status'] == 'defined' else model['target']['model_identifier']
        expected = {'state': 'no-prompt', 'model': model_id, 'model_constraints': {}, 'vocabulary': None}
        if report != expected or external.get('prompt_field') is not None or external.get('negative_field') is not None:
            raise ValueError('external no-prompt check differs from its bound model or request')
        return
    tagged = contract['mode'] == 'tag-based'
    expected_state = 'vocabulary-checked' if tagged else 'syntax-checked'
    if not isinstance(report, dict) or report.get('state') != expected_state:
        raise ValueError('external binding requires its ' + ('vocabulary check' if tagged else 'prompt check'))
    _require_prompt_findings(report)
    selection = report.get('vocabulary')
    model_id = model['catalog_model'] if model['catalog_status'] == 'defined' else model['target']['model_identifier']
    if report.get('model') != model_id:
        raise ValueError('external prompt check differs from its bound model')
    constraints = report.get('model_constraints')
    if not isinstance(constraints, dict) or set(constraints) - set(PROMPT_CONSTRAINTS):
        raise ValueError('external prompt check requires its bound model constraints')
    prompt = prompt_weighting.normalize_model_text(rc.get(request, external['prompt_field']))
    negative = (prompt_weighting.normalize_model_text(rc.get(request, external['negative_field']))
                if external.get('negative_field') is not None else '')
    require_prompt_recommendations(constraints, prompt=prompt, negative_prompt=negative,
                                   native_negative=negative,
                                   recommendation_exclusions=external.get('recommendation_exclusions', ()))
    declaration = external.get('prompt_syntax', {'default': 'literal', 'control': None})
    grammar = prompt_weighting.selected(request, declaration)
    if tagged:
        errors = validate_against_schema(selection, c.load(ROOT / 'schemas/prompt-vocabulary-selection.schema.json'))
        if errors:
            raise ValueError('external vocabulary check: ' + '; '.join(errors))
        context = selection['context']
        expected = {'model': model_id,
                    'prompt_input_sha256': c.digest(c.encoded(contract).rstrip(b'\n')),
                    'dialect': model['prompt_dialect'],
                    'prompt_sha256': c.digest(prompt.encode('utf-8')),
                    'negative_sha256': c.digest(negative.encode('utf-8')),
                    'syntax': grammar}
        if any(context[key] != value for key, value in expected.items()):
            from prompt_vocabulary_selection import VocabularyContextMismatch
            raise _vocabulary_problem(VocabularyContextMismatch(
                {key: context[key] for key in expected}, expected), external)
        if (selection['vocabularies'] != contract['vocabularies']
                or selection['unresolved'] or any(row['choice'] is None for row in selection['entries'])):
            raise ValueError('external vocabulary check differs from its bound text, model or selections')
        from tag_rendering_policy import require_style
        rating = _policy_rating(external, request, prompt, negative, grammar, selection)
        require_style(constraints, prompt=prompt, negative=negative, vocabulary=selection, syntax=grammar,
                      intent=external.get('render_intent'), sources=report.get('rendering_sources'), rating=rating,
                      exclusions=external.get('recommendation_exclusions', ()))
    elif selection is not None:
        raise ValueError('external vocabulary check requires tag-based input')
    constraints = report.get('model_constraints')
    if not isinstance(constraints, dict) or set(constraints) - set(PROMPT_CONSTRAINTS):
        raise ValueError('external prompt check requires its bound model constraints')
    for key, value in constraints.items():
        valid = (isinstance(value, str) and bool(value.strip())
                 if key in {'recommended_positive_prompt', 'recommended_negative_prompt', 'negative_transport_mode'}
                 else value is None or (type(value) is bool if key == 'supports_negative_prompt'
                                       else type(value) is int and value >= 0))
        if not valid:
            raise ValueError('invalid bound prompt constraint: ' + key)
    checked = _inspect_prompt(prompt, negative, grammar, constraints,
                              selection['dialect_guidance'] if selection is not None else None)
    if any(report.get(key) != value for key, value in checked.items()):
        raise ValueError('external prompt check differs from inspection of its bound input')


def _reference_rows(binding: dict, prepared: dict, *, require_hash: bool = True) -> None:
    selected = prepared['selected_references']
    if len(selected) != len(binding['references']):
        raise ValueError('image input reference count differs from prepared delivery')
    if selected and prepared['transport_mode'] not in {'multi-image', 'single-board'}:
        raise ValueError('image inputs require model-facing references')
    for expected, actual in zip(binding['references'], selected):
        expected_hash = expected.get('sha256')
        if (require_hash or expected_hash is not None) and actual['source']['sha256'] != expected_hash:
            raise ValueError('image input reference bytes, role or order differ from prepared delivery')
        if actual['role'] != expected['role']:
            raise ValueError('image input reference bytes, role or order differ from prepared delivery')
        if actual['authority'] != {'controls': expected['use_for'], 'must_not_control': expected['do_not_transfer']}:
            raise ValueError('image input reference authority differs from prepared delivery')
        if actual.get('subject_uses', []) != expected.get('subject_uses', []):
            raise ValueError('image input subject uses differ from prepared delivery')
    external = binding.get('external_request')
    if external is not None:
        carriers = {}
        for reference, field in zip(selected, external['reference_fields'], strict=True):
            carrier = prepared['single_board'] if prepared['transport_mode'] == 'single-board' else reference['transport']
            c.sha(carrier['sha256'])
            identity = (carrier['media_type'], carrier['sha256'])
            key = tuple(field['field'])
            if key in carriers and carriers[key] != identity:
                raise ValueError('external media fields overlap without identical prepared carriers')
            carriers[key] = identity


def _request_image_metadata(binding: dict, source_metadata: dict) -> dict:
    """Measure the exact delivered carriers for external request constraints."""
    prepared = binding.get('prepared_reference_set')
    if prepared is None:
        return source_metadata
    from generation_references import host_reference_transports
    from production_evidence import inspect
    from production_store import stable_bytes
    measured = {}
    for carrier in host_reference_transports(prepared):
        path = Path(carrier['resolved_path'])
        raw = stable_bytes(path.parent, path.name)
        if c.digest(raw) != carrier['sha256']:
            raise ValueError('prepared external reference carrier checksum mismatch: ' + str(path))
        measured[(carrier['media_type'], carrier['sha256'])] = {**inspect(raw, 'image'), 'size': len(raw)}
    result = {}
    for reference, selected in zip(binding['references'], prepared['selected_references'], strict=True):
        carrier = prepared['single_board'] if prepared['transport_mode'] == 'single-board' else selected['transport']
        result[reference['id']] = measured[(carrier['media_type'], carrier['sha256'])]
    return result


def _delivery_carriers(binding: dict) -> list[dict]:
    """Select actual delivered bytes, keeping source images distinct from boards."""
    prepared = binding.get('prepared_reference_set')
    if prepared is None:
        return [{'sha256': row['sha256'], 'resolved_path': row['file']} for row in binding['references']]
    if prepared['transport_mode'] == 'single-board':
        return [prepared['single_board'] for _ in binding['references']]
    return [row['transport'] for row in prepared['selected_references']]


def _schema_media_metadata(request: Any, external: dict, image_metadata: dict) -> dict:
    metadata = {}
    for row in external['reference_fields']:
        path = row['field']
        if type(path[-1]) is int and all(isinstance(part, str) for part in path[:-1]):
            key = '.'.join(path[:-1])
            values = metadata.setdefault(key, [None] * len(rc.get(request, path[:-1])))
            values[path[-1]] = image_metadata[row['reference']]
        elif all(isinstance(part, str) for part in path):
            metadata['.'.join(path)] = [image_metadata[row['reference']]]
    return metadata


def validate(plan: dict, base: Path, *, read=None, task: dict | None = None,
             render_intent: dict | None = None, prepare_host_call: bool = False,
             delivery_file: str | None = None, prompt_source: Mapping | None = None,
             vocabulary_sources: Mapping | None = None) -> dict:
    """Read each input once and pin prepared provenance and exact request bytes.

    A supplied reader owns acquisition, including staged generated bytes. Every
    locator must still remain inside the declared base. Without a reader, each
    locator must name an existing ordinary file read by the evidence store.
    """
    _structure(plan)
    base = Path(base)
    result = copy.deepcopy(plan)
    cache = {}

    def file(path: str, expected: str | None = None) -> bytes:
        c.local(base, path, exists=read is None)
        if path not in cache:
            if read is None:
                import production_store
                cache[path] = production_store.stable_bytes(base, path)
            else:
                cache[path] = read(path)
        raw = cache[path]
        if expected is not None and c.digest(raw) != expected:
            raise ValueError('image input file checksum mismatch: ' + path)
        return raw

    def evidence(value: dict) -> None:
        file(value['path'], value['sha256'])

    evidence(result['model']['evidence'])
    model_record, offering = _model_contract(result['model'])
    from production_evidence import inspect
    image_metadata = {}
    for row in result.get('references', []):
        raw = file(row['file'], row.get('sha256'))
        image_metadata[row['id']] = {**inspect(raw, 'image'), 'size': len(raw)}
        row['sha256'] = c.digest(raw)
    # Recheck shared attachment identity using the measured bytes, including
    # plans that supply hashes before the files have been read.
    _structure(result)
    # Internal delivery and replay readers consume a uniform ordered binding.
    # The plan hash below remains the hash of the author's actual input.
    if 'references' not in result:
        result['references'] = []
        result['external_request']['reference_fields'] = []
    if result.get('prepared_references') is not None:
        from generation_references import resolve_prepared_reference_paths
        raw = file(result['prepared_references'])
        prepared_path = c.local(base, result['prepared_references'], exists=read is None)
        prepared = resolve_prepared_reference_paths(c.decode(raw), package_root=prepared_path.parent)
        _reference_rows(result, prepared)
        result['prepared_reference_set'] = prepared
        result['prepared_references_sha256'] = c.digest(raw)
    external = result['external_request']
    if external is not None:
        raw = file(external['file'], external.get('sha256'))
        request = c.decode(raw)
        if delivery_file is not None:
            check_delivery(external, request, file(delivery_file).decode('utf-8'), delivery_file=delivery_file)
        from model_authoring_policy import binding, request_source, resolve as resolve_authoring_policy
        from render_contract_lib import validate_intent
        if 'render_intent' in external:
            raise ValueError('select rendering in the applied render-intent or Production Specification, not in the external request')
        intent = render_intent if render_intent is not None else external_render_intent(task, file)
        if intent is not None:
            validate_intent(intent)
            external['render_intent'] = intent
        policy = resolve_authoring_policy(model_record)
        if policy is not None:
            resolution = (intent or {}).get('resolution_request')
            user_request = request_source(task, file) if resolution is not None and task is not None else None
            expected = binding(policy, offering, resolution=resolution, request=user_request)
            if 'authoring_policy' in external and external['authoring_policy'] != expected:
                raise ValueError('external authoring policy differs from the selected model and actual request')
            external['authoring_policy'] = expected
        elif 'authoring_policy' in external:
            raise ValueError('external authoring policy must be selected by the model record')
        request, reference_text = resolve_request_text(result, external, request, prompt_source=prompt_source,
            vocabulary_sources=vocabulary_sources, recommended_positive=model_record.get('recommended_positive_prompt'))
        adapter = None
        if prepare_host_call:
            from service_profile import active_service
            from transport_contract import load, supports_host_call

            profile = active_service(result['model']['target']['service'])
            if profile is not None:
                transport = load(profile['transport'])
                if supports_host_call(transport):
                    adapter = transport
                    request = adapter.prepare_external_task(request, result['model']['target']['operation'])
                    result['external_transport'] = profile['transport']
        if reference_text is not None:
            external['reference_text'] = reference_text
        _request(result, external, request)
        _offering_text_fields(external, request, offering)

        if external.get('model_identity') is not None:
            evidence(external['model_identity']['evidence'])
        from production_store import stable_bytes
        for row, carrier in zip(external['reference_fields'], _delivery_carriers(result), strict=True):
            if row.get('local_file') is True:
                selected = Path(row['value'])
                if selected.is_absolute():
                    try:
                        relative = selected.relative_to(base).as_posix()
                    except ValueError:
                        raw_media = stable_bytes(selected.parent, selected.name)
                    else:
                        raw_media = file(relative)
                else:
                    raw_media = file(row['value'])
                if c.digest(raw_media) != carrier['sha256']:
                    raise ValueError('external local file differs from its selected delivery carrier: ' + row['reference'])
            else:
                evidence(row['evidence'])
        selector = external.get('schema')
        if selector is None:
            validation = {'mode': 'bounded-probe', 'unmeasured': ['schema-unavailable']}
        else:
            document = c.decode(file(selector['path'], selector['sha256']))
            schema = rc.get(document, selector['pointer']) if selector['pointer'] else document
            if isinstance(schema, str):
                schema = c.decode(schema.encode('utf-8'))
            if not isinstance(schema, dict):
                raise ValueError('external schema selector must resolve to an acquired JSON Schema')
            image_metadata = _request_image_metadata(result, image_metadata)
            metadata = _schema_media_metadata(request, external, image_metadata)
            from model_schema_numeric import validate_against_schema, unsupported_schema_keywords
            parameters = request if adapter is None else adapter.external_schema_parameters(request, schema)
            errors = validate_against_schema(parameters, schema, media=metadata)
            if errors:
                raise ValueError('external request violates acquired schema: ' + '; '.join(errors))
            validation = {'mode': 'target-schema',
                          'unmeasured': unsupported_schema_keywords(schema, value=parameters, media=metadata)}
        prompt_check = _prompt_check(external, request, model_record, file, task=task,
                                     prompt_source=prompt_source, vocabulary_sources=vocabulary_sources)
        external.update(sha256=c.digest(raw), request=request, request_sha256=c.content_id(request), schema_validation=validation,
                        prompt_check=prompt_check)
    result.update(artifact_type='image-input-binding', plan_sha256=c.content_id(plan), status='prepared-not-generated')
    result['binding_sha256'] = c.content_id(result)
    validate_binding(result)
    return result


def _binding_integrity(binding: Any) -> None:
    """Verify the captured input identity without reinterpreting its authoring."""
    if not isinstance(binding, dict) or binding.get('artifact_type') != 'image-input-binding':
        raise ValueError('image input binding required')
    c.sha(binding.get('binding_sha256'))
    if c.content_id({key: value for key, value in binding.items() if key != 'binding_sha256'}) != binding['binding_sha256']:
        raise ValueError('image input binding integrity mismatch')
    c.sha(binding.get('plan_sha256'))
    if binding.get('status') != 'prepared-not-generated':
        raise ValueError('an image input binding records preparation, not generation success')


def _bound_reference_evidence(binding: dict) -> None:
    """Check captured source hashes and their exact prepared reference uses."""
    for row in binding['references']:
        c.sha(row.get('sha256'))
    if binding.get('prepared_references') is not None:
        c.sha(binding.get('prepared_references_sha256'))
        _reference_rows(binding, binding['prepared_reference_set'])
    elif 'prepared_reference_set' in binding or 'prepared_references_sha256' in binding:
        raise ValueError('prepared source evidence requires its declared input file')


def validate_binding(binding: Any) -> None:
    """Validate a captured input against the complete current request contract."""
    _binding_integrity(binding)
    plan = {key: copy.deepcopy(value) for key, value in binding.items() if key not in DERIVED}
    plan['artifact_type'] = 'image-input-plan'
    external = plan.get('external_request')
    request = external.pop('request', None) if external is not None else None
    request_sha256 = external.pop('request_sha256', None) if external is not None else None
    validation = external.pop('schema_validation', None) if external is not None else None
    prompt_check = external.pop('prompt_check', None) if external is not None else None
    if uses_tag_input(plan['model']) and external is not None:
        if plan.get('references') != [] or external.get('reference_fields') != []:
            raise ValueError('external binding differs from its text generation plan')
        del plan['references']
        plan['external_request'] = {key: value for key, value in external.items() if key != 'reference_fields'}
    _structure(plan)
    _bound_reference_evidence(binding)
    if external is not None:
        c.sha(external.get('sha256'))
        if request_sha256 != c.content_id(request):
            raise ValueError('external request hash differs from the actual resolved request')
        if resolve_prompt_input(binding['model'])['mode'] != 'none' and external.get('reference_text') is None:
            raise ValueError('external input binding requires its consumed reference text')
        constraints = prompt_check.get('model_constraints') if isinstance(prompt_check, dict) else None
        resolve_request_text(binding, external, request,
            recommended_positive=constraints.get('recommended_positive_prompt') if isinstance(constraints, dict) else '')
        _request(binding, external, request)
        external_recovery(binding)
        _bound_prompt_check(binding, external, request, prompt_check)
        c.exact(validation, {'mode', 'unmeasured'}, 'external schema validation')
        if validation['mode'] != ('target-schema' if external.get('schema') else 'bounded-probe'):
            raise ValueError('external schema validation mode differs from its evidence')
        if not isinstance(validation['unmeasured'], list) or any(not isinstance(x, str) or not x for x in validation['unmeasured']):
            raise ValueError('external schema limitations must be explicit strings')
    elif 'external_transport' in binding:
        raise ValueError('the saved host-call adapter requires an external request')


def task_binding(root: Path, task: dict, add, *, task_file: str | None = None,
                 prepare_host_call: bool = False) -> dict | None:
    path = task.get('image_input')
    if path is None:
        return None
    external_task = task['execution'] == 'external'
    result = validate(c.decode(add(root, path)), root, read=lambda name: add(root, name), task=task,
                      prepare_host_call=prepare_host_call,
                      delivery_file=task['delivery']['path'] if external_task else None)
    external = result['external_request']
    if external_task:
        if external is None:
            raise ValueError('external image input requires its exact request binding')
        from model_prompt_input import require_generation_model
        require_generation_model(task, result['model'], file=task_file)
    elif external is not None:
        raise ValueError('dispatcher image input uses its compiled request, not an external request')
    return result


def revision_scopes(before: Any, after: Any) -> dict | None:
    """Compare bound external inputs by their actual text and execution values.

    File locations and derived checks are owned representations of these values.
    Only validated, fully captured external inputs can account for those files;
    other input kinds leave dependency classification with the caller.
    """
    if not all(isinstance(value, dict) and value.get('external_request') is not None
               for value in (before, after)):
        return None
    try:
        validate_binding(before)
        validate_binding(after)
    except (KeyError, TypeError, ValueError):
        return None

    def projection(binding: dict) -> tuple[dict, dict, set[str]]:
        value = copy.deepcopy(binding)
        for key in DERIVED - {'prepared_reference_set', 'external_transport'}:
            value.pop(key, None)
        paths: set[str] = set()

        def evidence(selector: dict | None) -> None:
            if selector is not None:
                paths.add(selector.pop('path'))

        evidence(value['model']['evidence'])
        # Image bytes and their use remain exact. A different media path also
        # remains an execution difference unless its delivery owner proves it.
        paths.update(row['file'] for row in value['references'])
        if value.get('prepared_references') is not None:
            paths.add(value['prepared_references'])
        external = value['external_request']
        paths.add(external.pop('file'))
        external.pop('sha256')
        external.pop('request_sha256')
        evidence(external.get('schema'))
        identity = external.get('model_identity')
        if identity is not None:
            evidence(identity['evidence'])
        for row in external['reference_fields']:
            if 'evidence' in row:
                evidence(row['evidence'])
        vocabulary = external.pop('vocabulary_record', None)
        if vocabulary is not None:
            paths.add(vocabulary['path'])
        check = external.pop('prompt_check')
        external.pop('reference_text', None)
        adapter = external_transport(binding)
        if adapter is not None:
            external['request'] = adapter.editable_external_request(external['request'])
        external['prompt_constraints'] = check['model_constraints']
        # A validated vocabulary selection and grammar report describe these
        # exact words. Changing words necessarily changes their derived record.
        text: dict[str, str] = {}
        for role, field in (('prompt', 'prompt_field'), ('negative', 'negative_field')):
            path = external.get(field)
            if path is not None:
                text[role] = rc.get(external['request'], path)
                rc.put(external['request'], path, None)
        return value, text, paths

    old, old_text, old_paths = projection(before)
    new, new_text, new_paths = projection(after)
    scopes = []
    if old_text != new_text:
        scopes.append('delivery')
    if old != new:
        scopes.append('execution')
    return {'scopes': scopes, 'paths': sorted(old_paths | new_paths)}


def external_document_sources(task: dict) -> list[dict]:
    """Select document owners from declared roles, including independently checkable inputs."""
    if task.get('execution') != 'external' or task.get('artifact') != 'image':
        return []
    sources = task.get('sources')
    sources = sources if isinstance(sources, list) else []
    selected = {row['path']: row['role'] for row in sources
                if isinstance(row, dict) and isinstance(row.get('path'), str)
                and row.get('disposition') == 'applied' and row.get('role') in ('production-spec', 'render-intent')}
    generation = task.get('generation')
    if isinstance(generation, dict) and isinstance(generation.get('production_spec'), str):
        selected[generation['production_spec']] = 'production-spec'
    return [{'path': path, 'role': role} for path, role in selected.items()]


def _choose_external_rendering(specifications: list[dict], intents: list[dict]) -> dict | None:
    if specifications and any(value != specifications[0] for value in specifications[1:]):
        raise ValueError('external image task has conflicting applied Production Specifications')
    if intents and any(value != intents[0] for value in intents[1:]):
        raise ValueError('external image task has conflicting applied render intents')
    if specifications and any(value != specifications[0]['render_intent'] for value in intents):
        raise ValueError('external render intent differs from the applied Production Specification')
    return specifications[0]['render_intent'] if specifications else intents[0] if intents else None


def external_render_intent(task: dict | None, read) -> dict | None:
    """Select rendering from the same applied sources used for external validation."""
    sources = external_document_sources(task) if task is not None else []
    specs, intents = [], []
    for source in sources:
        value = c.decode(read(source['path']))
        (specs if source['role'] == 'production-spec' else intents).append(value)
    return _choose_external_rendering(specs, intents)


def validate_external_document(value: Any, role: str, *, render_presets=None) -> None:
    """Validate one complete source without depending on the other sources or request."""
    if role == 'production-spec':
        from production_spec import require
        require(value, render_presets=render_presets)
    elif role == 'render-intent':
        from render_contract_lib import validate_intent
        validate_intent(value, render_presets=render_presets)
    else:
        raise ValueError('external document role must be production-spec or render-intent')


def external_documents(root: Path, task: dict, add, *, inputs: dict | None = None,
                       documents: list[dict] | None = None, render_presets=None) -> dict:
    """Apply the same authored specification and render intent checks externally.

    Source roles select contracts explicitly. An external image request uses its
    exact input binding even when no image reference was selected.
    """
    if task['execution'] != 'external' or task['artifact'] != 'image':
        return {}
    from render_contract_lib import RenderPresets, validate_intent
    render_presets = render_presets if render_presets is not None else RenderPresets()
    from reference_delivery import validate_reference_subjects, validate_reference_selection_subjects
    prompt = add(root, task['delivery']['path']).decode('utf-8')
    selected = external_document_sources(task)
    if documents is None:
        documents = []
        for source in selected:
            value = c.decode(add(root, source['path']))
            validate_external_document(value, source['role'], render_presets=render_presets)
            validate_intent(value['render_intent'] if source['role'] == 'production-spec' else value,
                            prompt=prompt, render_presets=render_presets)
            documents.append({**source, 'value': value})
    elif [{'path': row['path'], 'role': row['role']} for row in documents] != selected:
        raise ValueError('validated external documents differ from the selected source owners')
    else:
        # The compiler already checked each document and its prompt projection.
        # Retain their exact captured bytes in this contract's source evidence.
        for source in selected:
            add(root, source['path'])
    graph_path = (task.get('generation') or {}).get('state_graphs')
    graphs = c.decode(add(root, graph_path)) if graph_path is not None else None
    specs, intents = [], []
    for document in documents:
        role, value = document['role'], document['value']
        if role == 'production-spec':
            if inputs is not None:
                model = inputs['model']
                if value['target_model'] not in {model['requested'], model['catalog_model'], model['target']['model_identifier']}:
                    raise ValueError('external Production Specification target differs from the selected model')
                validate_reference_subjects(inputs['references'], value)
            prepared = inputs.get('prepared_reference_set') if inputs is not None else None
            validate_reference_selection_subjects(prepared['reference_selection'] if prepared is not None else None, value)
            if graphs is not None or value['state_context']['mode'] == 'state-aware':
                from state_protocol import validate_subject_state_graphs
                validate_subject_state_graphs(graphs if graphs is not None else [], production_spec=value,
                    reference_selection=prepared['reference_selection'] if prepared is not None else None)
            specs.append(value)
        else:
            intents.append(value)
    chosen_intent = _choose_external_rendering(specs, intents)
    if inputs is not None and any(row.get('subject_uses') for row in inputs['references']) and not specs:
        raise ValueError('subject-assigned external references require an applied Production Specification')
    if graphs is not None and not specs:
        raise ValueError('external state graphs require their Production Specification')
    if inputs is not None and inputs['external_request'].get('render_intent') != chosen_intent:
        raise ValueError('external request rendering differs from its applied source')
    if (inputs is not None and chosen_intent is not None
            and inputs['model']['catalog_status'] == 'defined'):
        record, offering = _model_contract(copy.deepcopy(inputs['model']))
        if offering is not None and offering.get('execution_profile') is not None:
            from render_contract_lib import selected_profile
            profile = selected_profile(record, offering)
            mode = profile['modes'].get(chosen_intent['execution_mode'])
            if mode is None:
                raise ValueError('external render mode is not exposed by the selected offering')
            external = inputs['external_request']
            declared = external.get('prompt_syntax', {'default': 'literal', 'control': None})
            actual = prompt_weighting.selected(external['request'], declared)
            expected = prompt_weighting.selected(external['request'], mode['prompt_syntax'])
            if actual != expected:
                raise ValueError('external prompt grammar differs from the selected offering and render mode')
    return {'production_specifications': specs, 'render_intents': intents}


def require_external_authority(binding: dict, grant: dict) -> None:
    from production_diagnostics import ProductionError
    validate_binding(binding)
    external = binding['external_request']
    if external is None:
        raise ValueError('external submission requires its request binding')
    mode = external['schema_validation']['mode']
    if mode not in grant['submission_validation_modes']:
        raise ProductionError('GRANT_SCOPE_EXCEEDED',
            'The external request validation mode is outside this grant.', phase='authorization',
            grant=grant['id'], expected=grant['submission_validation_modes'], actual=mode,
            required_action='Use a grant covering this mode, based on the principal\'s actual authorization.')


def require_prepared(binding: dict, prepared: dict, *, model_id: str, target: dict) -> None:
    validate_binding(binding)
    if 'image_input_binding' in prepared and prepared['image_input_binding'] != binding:
        raise ValueError('prepared image input binding differs from the production task plan')
    if binding['model']['target'] != target or binding['model']['catalog_model'] != model_id:
        raise ValueError('image input model differs from the compiled target')
    if binding['model']['catalog_status'] != 'defined':
        raise ValueError('a missing model uses a recorded external trial until its profile is defined')
    _reference_rows(binding, prepared)
    if binding.get('prepared_reference_set') is not None:
        from reference_delivery import prepared_origin_projection
        if prepared_origin_projection(binding['prepared_reference_set']) != prepared_origin_projection(prepared):
            raise ValueError('declared prepared reference set differs from the dispatcher input')


def request_context(binding: dict) -> dict:
    """Project reference meaning from an acquired, sealed input publication.

    A run reader verifies the publication and captured source bytes before review.
    This view checks the binding seal and reference correspondence; it does not
    admit authoring or authorize execution. Preparation and request-effect callers
    own the complete validate_binding check before consuming this projection.
    """
    _binding_integrity(binding)
    _bound_reference_evidence(binding)
    refs = [{**{key: copy.deepcopy(row[key]) for key in ('id', 'role', 'sha256', 'use_for', 'do_not_transfer')},
             'subject_uses': copy.deepcopy(row.get('subject_uses', []))} for row in binding['references']]
    if binding.get('prepared_reference_set') is not None:
        for row, selected in zip(refs, binding['prepared_reference_set']['selected_references'], strict=True):
            row['source'] = copy.deepcopy(selected['source'])
            if 'subject_id' in selected:
                row['subject_id'] = selected['subject_id']
    return {'binding_sha256': binding['binding_sha256'], 'model': copy.deepcopy(binding['model']['target']),
            'references': refs}


def external_scope_projection(binding: dict, *, recipient: str) -> dict:
    """Expose the acquired external input to the ordinary request-scope owner.

    Provider-generated management values stay with their adapter. All authored
    request fields, supplied media and reference uses remain explicit scope
    fields; an external contract does not pretend to have a local dispatcher.
    """
    validate_binding(binding)
    c.text(recipient, 'external recipient')
    external = binding['external_request']
    if external is None:
        raise ValueError('external request scope requires its prepared input')
    adapter = external_transport(binding)
    request = (copy.deepcopy(external['request']) if adapter is None
               else adapter.editable_external_request(external['request']))
    fields, paths = {}, []

    def field(identifier, kind, path, value):
        fields[identifier] = {'kind': kind, 'field': path, 'value': copy.deepcopy(value)}
        if path is not None:
            paths.append(path)

    for identifier, name, kind in (
            ('model', 'model_field', 'fixed'), ('operation', 'operation_field', 'fixed'),
            ('prompt', 'prompt_field', 'content'), ('negative_prompt', 'negative_field', 'content'),
            ('count', 'count_field', 'parameter')):
        path = external.get(name)
        if path is not None:
            field(identifier, kind, path, rc.get(request, path))
    if external['count_field'] is None:
        field('count', 'fixed', None, external['count'])
    media_paths = []
    for declared, carrier in zip(external['reference_fields'], _delivery_carriers(binding), strict=True):
        path = declared['field']
        if path not in media_paths:
            field('media:' + str(len(media_paths)), 'media', path, {'sha256': carrier['sha256']})
            media_paths.append(path)

    def remaining(value, path):
        if any(path[:len(selected)] == selected for selected in paths):
            return
        if isinstance(value, dict) and value:
            for key, item in value.items():
                remaining(item, path + [key])
        elif isinstance(value, list) and value:
            for index, item in enumerate(value):
                remaining(item, path + [index])
        elif path:
            field('parameter:' + c.encoded(path).decode('utf-8').strip(), 'parameter', path, value)

    remaining(request, [])
    references = request_context(binding)['references']
    for reference in references:
        reference.pop('sha256')
    field('reference_bindings', 'fixed', None, references)
    field('recipient', 'fixed', None, recipient)
    schema = external.get('schema')
    contract = {
        'model': binding['model']['evidence']['sha256'],
        'schema': None if schema is None else {'sha256': schema['sha256'], 'pointer': schema['pointer']},
        'fields': {key: external.get(key) for key in (
            'model_field', 'operation_field', 'prompt_field', 'negative_field', 'count_field', 'prompt_syntax')},
        'media_fields': [row['field'] for row in external['reference_fields']],
        'external_transport': binding.get('external_transport'),
    }
    return {'sealed': {'target': copy.deepcopy(binding['model']['target']),
                       'execution': {'external_input_contract_sha256': c.content_id(contract)}},
            'request_sha256': external['request_sha256'], 'fields': fields}


def external_transport(binding: dict | None):
    """Load the host-call adapter selected when this request was prepared."""
    if (binding is None or binding.get('artifact_type') != 'image-input-binding'
            or 'external_transport' not in binding):
        return None
    from transport_contract import load, supports_host_call

    adapter = load(binding['external_transport'])
    if not supports_host_call(adapter):
        raise ValueError('the saved transport does not provide the host-call capability')
    return adapter


def external_recovery(binding: dict | None) -> dict | None:
    """Project the applicable host lookup from the request captured before sending."""
    from transport_contract import host_lookup

    adapter = external_transport(binding)
    return None if adapter is None else host_lookup(adapter, binding['external_request']['request'])


def external_delivery(binding: dict, *, run_directory: Path, read_object) -> dict:
    """Validate the current request contract before exposing an external call."""
    validate_binding(binding)
    return external_input_view(binding, run_directory=run_directory, read_object=read_object)


def external_input_view(binding: dict, *, run_directory: Path, read_object) -> dict:
    """Read a sealed external request and its captured media for interpretation.

    Provider values remain opaque even when they look like local paths. Only a
    field declared ``local_file: true`` receives a path to its saved carrier.
    The binding seal, exact request hash and supplied media establish this view's
    provenance. This read grants no authoring or execution admission; delivery
    validates the complete current input contract before using the same view.
    """
    from production_evidence import inspect
    from transport_contract import host_lookup

    run_directory = run_directory.resolve()
    _binding_integrity(binding)
    _bound_reference_evidence(binding)
    external = binding['external_request']
    if external is None:
        raise ValueError('external input view requires its prepared request binding')
    if external['request_sha256'] != c.content_id(external['request']):
        raise ValueError('external request hash differs from the actual resolved request')
    adapter = external_transport(binding)
    request = copy.deepcopy(external['request'])
    references, media, carriers = [], {}, _delivery_carriers(binding)
    metadata = {}

    def saved(key: str) -> tuple[str, bytes]:
        raw = read_object(key)
        if c.digest(raw) != key:
            raise ValueError('saved external media checksum mismatch')
        return str(run_directory / 'objects' / key), raw

    for reference, field, carrier in zip(binding['references'], external['reference_fields'], carriers, strict=True):
        source, _ = saved(reference['sha256'])
        references.append({**copy.deepcopy(reference), 'file': source})
        key = carrier['sha256']
        if key not in media:
            path, raw = saved(key)
            media[key] = {'path': path, 'sha256': key, 'size': len(raw),
                          'request_fields': [], 'media': inspect(raw, 'image')}
        item = media[key]
        if field['field'] not in item['request_fields']:
            item['request_fields'].append(list(field['field']))
        metadata[reference['id']] = {**item['media'], 'size': item['size']}
        if field.get('local_file') is True:
            rc.put(request, field['field'], item['path'])

    # Native constraints apply to the actual field values handed to the host.
    # Their captured evidence remains usable after authoring files change.
    selector = external.get('schema')
    if selector is not None and request != external['request']:
        _, raw_schema = saved(selector['sha256'])
        document = c.decode(raw_schema)
        schema = rc.get(document, selector['pointer']) if selector['pointer'] else document
        if isinstance(schema, str):
            schema = c.decode(schema.encode('utf-8'))
        from model_schema_numeric import validate_against_schema
        parameters = request if adapter is None else adapter.external_schema_parameters(request, schema)
        errors = validate_against_schema(parameters, schema,
            media=_schema_media_metadata(request, external, metadata))
        if errors:
            raise ValueError('saved external delivery violates acquired schema: ' + '; '.join(errors))
    identity = copy.deepcopy(external.get('model_identity'))
    if identity is not None:
        identity['evidence']['path'], _ = saved(identity['evidence']['sha256'])
    recovery = host_lookup(adapter, external['request']) if adapter is not None else None
    return {'target': copy.deepcopy(binding['model']['target']), 'request': request,
            'request_sha256': c.content_id(request), 'references': references, 'media': list(media.values()),
            'reference_bindings': _reference_bindings(binding, external), 'model_identity': identity,
            **({'recovery': recovery} if recovery is not None else {})}


def submission_evidence(binding: dict | None, selector: dict | None, read, *, expected_request: Any = None) -> dict:
    """Compare an actual recorded host call, never infer sending from saved input.

    Evidence remains an actor-attested host record; matching proves the recorded
    arguments, not visual influence, provider execution or output acceptance.
    """
    if selector is None:
        return {'status': 'not-provided'}
    if binding is None or binding.get('external_request') is None:
        raise ValueError('submission comparison requires a prepared external request')
    raw = read(selector['path'])
    if c.digest(raw) != selector['sha256']:
        raise ValueError('external submission evidence checksum mismatch')
    if selector['path'] == binding['external_request']['file'] or selector['sha256'] in {
            binding['external_request']['sha256'], binding['external_request']['request_sha256']}:
        raise ValueError('the prepared request is not evidence of an actual host call')
    document = c.decode(raw)
    if isinstance(document, dict) and document.get('artifact_type') == 'external-execution-instruction':
        raise ValueError('a prepared host instruction is not evidence of an actual host call')
    request = rc.get(document, selector['request_pointer']) if selector['request_pointer'] else document
    external = binding['external_request']
    expected = external['request'] if expected_request is None else expected_request
    if c.content_id(_normalized_request_text(request, external)) != c.content_id(
            _normalized_request_text(expected, external)):
        raise ValueError('recorded external call differs from the prepared request')
    identity = external.get('model_identity')
    pointer = selector['model_identity_pointer']
    if identity is not None:
        if pointer is None or rc.get(document, pointer) != identity['value']:
            raise ValueError('recorded external endpoint or tool differs from the selected model identity')
    elif pointer is not None:
        raise ValueError('request-field model identity does not declare an endpoint or tool selector')
    return {'status': 'matched-recorded-call', 'submission_sha256': selector['sha256'],
            'image_input_sha256': binding['binding_sha256'], 'request_sha256': external['request_sha256'],
            'submitted_request_sha256': c.content_id(expected)}
