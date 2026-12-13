"""Resolve a model owner's authoring choices and their exact request values."""
from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import execution_contract as c
import request_contract as rc
from production_diagnostics import ProductionError

RESOURCE = 'model-authoring-policies'
SCHEMA = Path(__file__).resolve().parents[1] / 'schemas/model-authoring-policies.schema.json'


def validate(value: Any) -> dict:
    """Validate the named pack resource and its cross-field choices."""
    from state_protocol import read_schema, validate_against_schema
    errors = validate_against_schema(value, read_schema(SCHEMA))
    if errors:
        raise ValueError('model authoring policies: ' + '; '.join(errors))
    rows = {}
    for row in value['policies']:
        if row['id'] in rows:
            raise ValueError('duplicate model authoring policy: ' + row['id'])
        rating = row['content_rating']
        if rating['default'] not in rating['values']:
            raise ValueError('model authoring policy rating default must be a declared value')
        for name, control in row['parameters'].items():
            low, high = control['recommended_range']
            if not all(math.isfinite(value) for value in (low, high, control['default'])):
                raise ValueError(f'model authoring policy {name} values must be finite')
            if not low <= control['default'] <= high:
                raise ValueError(f'model authoring policy {name} default must be within its recommended range')
        if any(type(value) is not int for value in [row['parameters']['steps']['default'],
                                                   *row['parameters']['steps']['recommended_range']]):
            raise ValueError('model authoring policy steps must be integers')
        rows[row['id']] = row
    return rows


def resolve(record: Mapping, *, source=None) -> dict | None:
    """Read the selected model's own policy resource at the current acquisition."""
    name = record.get('authoring_policy')
    if name is None:
        return None
    from model_prompt_input import resolve_prompt_input
    if resolve_prompt_input(record)['mode'] != 'tag-based':
        raise ValueError('the selected model authoring policy requires a tag-based prompt input')
    if source is not None:
        resource = source.read_resource(RESOURCE)
        owner = source.model_space(record['id'])
    else:
        from catalog_retrieval.runtime import load_pack_catalog
        from runtime_evidence import model_space
        catalog = load_pack_catalog()
        entry = catalog.resources.get(RESOURCE)
        owner = model_space(record['id'])
        resource = None
        if entry is not None:
            if catalog.resource_reader is not None:
                resource = catalog.resource_reader(RESOURCE)
            else:
                raw = Path(entry.path).read_bytes()
                resource = ({'source_pack': entry.source_pack, 'path': entry.relative_path,
                             'sha256': c.digest(raw)}, raw)
    if resource is None or '@pack/' + resource[0]['source_pack'] != owner:
        raise ValueError('enable the selected model pack and its own model-authoring-policies resource')
    witness, raw = resource
    policies = validate(c.decode(raw))
    if name not in policies:
        raise ValueError('selected model authoring policy is absent from its pack: ' + str(name))
    return {'policy': copy.deepcopy(policies[name]), 'source': copy.deepcopy(witness)}


def controls(offering: Mapping | None) -> dict[str, list]:
    """Resolve owner controls by declared service roles and parameter names."""
    if offering is None:
        raise ValueError('select a model offering before resolving its authoring controls')
    keys = offering.get('parameter_keys', {})
    roles = offering.get('request_keys', {})
    size = {name: roles.get(name, []) for name in ('width', 'height')}
    if any(len(paths) != 1 for paths in size.values()) or any(not keys.get(name) for name in ('guidance', 'steps')):
        raise ValueError('the selected offering must declare guidance, steps, width and height for this model policy')
    paths = {**{name: rc.path_parts(keys[name]) for name in ('guidance', 'steps')},
             **{name: rc.path_parts(paths[0]) for name, paths in size.items()}}
    if len({tuple(path) for path in paths.values()}) != len(paths):
        raise ValueError('model authoring controls must have distinct request fields')
    return paths


def request_source(task: Mapping, read) -> dict | None:
    """Identify the actual request text already acquired by the task."""
    path = task.get('work_basis')
    if path is None:
        return None
    basis = c.decode(read(path))
    request = basis.get('request')
    if not isinstance(request, str) or not request.strip():
        return None
    identity = 'request:' + c.digest(request.encode('utf-8'))
    selected = next((row for row in task.get('sources', []) if row.get('id') == identity
                     and row.get('disposition') == 'applied' and row.get('role') == 'brief'), None)
    if selected is None or read(selected['path']) != request.encode('utf-8'):
        raise ValueError('actual request text differs from its acquired task source')
    return {'path': selected['path'], 'sha256': c.digest(request.encode('utf-8')), 'text': request}


def resolution_basis(value: Any) -> None:
    c.exact(value, {'quote', 'width', 'height'}, 'requested primary resolution')
    c.text(value['quote'], 'literal resolution instruction')
    if any(type(value[name]) is not int or value[name] < 1 for name in ('width', 'height')):
        raise ValueError('requested primary resolution needs positive integer width and height')


def binding(selection: dict, offering: Mapping | None, *, resolution=None, request=None) -> dict:
    """Retain the chosen policy, provider paths and any actual dimension instruction."""
    return {**copy.deepcopy(selection), 'controls': controls(offering),
            'request': copy.deepcopy(request) if resolution is not None else None}


def bound_parameters(bound: dict, values: Any, *, resolution=None, require_present: bool = False) -> Any:
    """Resolve or revalidate the effective settings from the recorded policy."""
    c.exact(bound, {'policy', 'source', 'controls', 'request'}, 'bound model authoring policy')
    validate({'artifact_type': RESOURCE, 'policies': [bound['policy']]})
    c.exact(bound['source'], {'source_pack', 'path', 'sha256'}, 'model authoring policy source')
    c.sha(bound['source']['sha256'])
    paths = bound['controls']
    c.exact(paths, {'guidance', 'steps', 'width', 'height'}, 'model authoring control fields')
    for path in paths.values():
        rc._path(path)
    request = bound['request']
    if request is not None:
        c.exact(request, {'path', 'sha256', 'text'}, 'acquired resolution request')
        c.text(request['path'], 'actual request path')
        c.text(request['text'], 'actual request text')
        if request['sha256'] != c.digest(request['text'].encode('utf-8')) or resolution is None:
            raise ValueError('resolution request evidence differs from its acquired source')
    result = parameter_values(bound, paths, values, resolution=resolution,
                              user_request=request['text'] if request is not None else None)
    if require_present and c.encoded(values) != c.encoded(result):
        missing = [name for name, path in paths.items() if not rc.present(values, path)]
        raise ValueError('the exact request must include model authoring controls: ' + ', '.join(missing))
    return result


def parameter_values(selection: dict, paths: dict[str, list], values: Any, *, resolution=None,
                     user_request: str | None = None) -> Any:
    """Preserve the chosen frame, using policy dimensions only for an unspecified pair."""
    policy = selection['policy']
    default_size = {name: policy['primary_resolution'][name] for name in ('width', 'height')}
    defaults = {**{name: rule['default'] for name, rule in policy['parameters'].items()}, **default_size}
    result = copy.deepcopy(values)
    if resolution is not None:
        resolution_basis(resolution)
        if user_request is None or resolution['quote'] not in user_request:
            raise ValueError('primary resolution change requires a literal instruction from the acquired user request')
        defaults.update({name: resolution[name] for name in default_size})
    elif rc.present(result, paths['width']) != rc.present(result, paths['height']):
        raise ValueError('choose width and height together or omit both to use the model size')
    for name, field in paths.items():
        if not rc.present(result, field):
            rc.put(result, field, defaults[name])
        value = rc.get(result, field)
        if name in {'width', 'height', 'steps'}:
            if type(value) is not int or value < 1:
                raise ValueError(f'{name} must be a positive integer in the exact model request')
        elif type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f'{name} must be a finite number in the exact model request')
        if resolution is not None and name in default_size and value != defaults[name]:
            raise ValueError('primary resolution differs from the exact requested dimensions')
    return result


def rating_terms(policy: dict, dialect: Mapping | None = None) -> dict[str, str]:
    """Recognize exact model-family tokens and the selected policy's choices."""
    from prompt_vocabulary_selection import word_key
    selected = policy['content_rating']['values']
    terms = [*selected, *policy['content_rating'].get('recognized_terms', []),
             *(dialect or {}).get('rating_terms', [])]
    return {word_key(term): term for term in terms}


def _rating_instruction(values: list[str]) -> str:
    tokens = ', '.join(f'`{value}`' for value in values)
    return (f'Set `render_intent.rating` to one of {tokens} for this depiction. '
            'Keep rating tags out of all authored positive and negative text. '
            'Preparation inserts the selected tag once in the positive request.')


def guidance(selection: dict) -> dict:
    """Show the controls beside their model-specific values and evidence."""
    return {**selection,
            'rating_guidance': _rating_instruction(selection['policy']['content_rating']['values']) +
            ' Choose the visible action and degree from the current brief first. '
            'The default is a suggestion. recognized_terms identify alternate forms and conflicts.',
            'resolution_guidance': 'Choose supported width and height together for the intended composition. '
            'Omitting both uses the primary resolution. Bind a user size or aspect instruction with '
            'render_intent.resolution_request and its literal quote.'}


def _rating_problem(message: str, values: list[str], actual: list, source: Mapping | None = None) -> ProductionError:
    source = source or {}
    field = source.get('pointer')
    pointer = '/' + '/'.join(str(part).replace('~', '~0').replace('/', '~1') for part in field) if field else None
    return ProductionError('INPUT_CONSISTENCY_ERROR', message, phase='authoring',
        file=source.get('file'), pointer=pointer,
        required_action=_rating_instruction(values) + ' Recheck vocabulary for changed wording and prepare again.',
        guidance={'document_path': 'references/runtime/render-contract.md#declare-controls-by-operation'},
        expected=list(values), actual=actual)


def rating_choice(selection: Mapping | None, intent: Mapping | None, *,
                  source: Mapping | None = None) -> str | None:
    """Only the selected model declares the available rating values."""
    intent = intent or {}
    if selection is None:
        if 'rating' in intent:
            raise ValueError('the selected model has no content rating control. Omit render_intent.rating')
        return None
    values = selection['policy']['content_rating']['values']
    if intent.get('rating') not in values:
        actual = [intent['rating']] if 'rating' in intent else []
        raise _rating_problem('render_intent.rating requires one value declared by the selected model',
                              values, actual, source or {'pointer': ['rating']})
    return intent['rating']


def _rating_tags(text: str, syntax: str, terms: dict) -> list[dict]:
    from prompt_vocabulary_selection import word_key
    from prompt_weighting import parse
    return [tag for clause in parse(text, syntax)['clauses'] for tag in clause['tags']
            if word_key(tag['text']) in terms]


def render_channels(channels: Mapping, selection: Mapping | None, intent: Mapping | None, *,
                    syntax: str, recommended_positive: str = '', dialect: Mapping | None = None,
                    sources: Mapping | None = None) -> dict[str, str]:
    """Normalize model text, then compile rating and recommendation inputs."""
    from prompt_weighting import normalize_model_text
    result = {name: normalize_model_text(channel['text']) for name, channel in channels.items()}
    choice = rating_choice(selection, intent)
    if choice is None:
        return result
    policy = selection['policy']
    terms = rating_terms(policy, dialect)
    prefix = (recommended_positive or '').strip()
    for name, text in result.items():
        if not text:
            continue
        found = _rating_tags(text, syntax, terms)
        if found:
            raise _rating_problem(f'{name} contains a rating tag. Remove it from the authored text',
                                  policy['content_rating']['values'], [tag['text'] for tag in found],
                                  (sources or {}).get(name))
        if name in {'prompt', 'integrated_prompt'}:
            if prefix and (text == prefix or text.startswith(prefix + ',')):
                result[name] = prefix + ', ' + choice + text[len(prefix):]
            else:
                result[name] = choice + ', ' + text
    return result


def verify_rating(prompt: str, negative: str, selection: Mapping, intent: Mapping, *,
                  syntax: str, dialect: Mapping | None = None) -> str:
    """Check the exact model text after all recommendation and transport choices."""
    choice = rating_choice(selection, intent)
    policy = selection['policy']
    terms = rating_terms(policy, dialect)
    positive = _rating_tags(prompt, syntax, terms)
    excluded = _rating_tags(negative, syntax, terms)
    if excluded or len(positive) != 1 or positive[0]['text'] != choice or positive[0]['weights'] != [1.0]:
        raise _rating_problem('final request must contain only the selected unweighted rating in positive text',
                              policy['content_rating']['values'], [t['text'] for t in positive + excluded])
    return choice
