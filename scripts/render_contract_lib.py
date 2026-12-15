"""Resolve explicit rendering choices and model controls before request assembly.

Profiles describe a particular interface, not every member of a model family.
This module performs no inference, catalog search, network call or prompt writing.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
AXES = ('medium', 'dimensionality', 'linework', 'shading', 'surface', 'detail')
INTENT_FIELDS = {'artifact_type', 'execution_mode'}
INTENT_OPTIONAL = {'resolution_request', 'rating'}
RENDERING_FIELDS = {'preset', 'axes', 'presentation', 'selection', 'prompt_expression', 'regional_overrides'}
STATUSES = {'required', 'optional', 'not-applicable', 'backend-managed'}
BINDINGS = {'package', 'dispatch-seed', 'dispatch-count', 'dispatch-generated'}
MODES = {'text-to-image', 'image-to-image', 'reference-guided', 'instruction-edit', 'upscale'}
MEDIA = {'none', 'seed-image', 'references', 'input-image'}
KEY = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$')
SHA256 = re.compile(r'^[0-9a-f]{64}$')
BASIS_KINDS = {'provider-documentation', 'curated-starting-point', 'measured', 'synthetic'}
# The diagnostic code each parameter problem status reports; any other status is an input defect.
PROBLEM_CODES = {
    'profile-missing': 'MODEL_PROFILE_MISSING',
    'mode-not-exposed': 'MODEL_PROFILE_MISSING',
    'undeclared': 'CONTROL_NOT_AVAILABLE',
    'not-applicable': 'CONTROL_NOT_AVAILABLE',
    'backend-managed': 'CONTROL_NOT_AVAILABLE',
}


def encoded(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def digest(value: Any) -> str:
    return hashlib.sha256(encoded(value)).hexdigest()


def text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip() or value.strip().lower() == 'unspecified':
        raise ValueError(where + ': choose a non-empty explicit value')
    return value


def exact(value: Any, keys: set[str], where: str) -> None:
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError(where + ': expected exactly ' + ', '.join(sorted(keys)))


class RenderPresets:
    """One operation's checked rendering definitions from its explicit source.

    An acquired implementation supplies its exact bytes. Standalone operations
    acquire the installed file. The owner reads only when a preset is used and
    retains immutable values for the validators participating in that operation.
    A later operation creates a new owner and observes its own source.
    """

    def __init__(self, *, source=None):
        self.source = source
        self._rows = None

    def read(self) -> Mapping[str, Mapping]:
        if self._rows is None:
            from owned_json import freeze
            raw = (self.source.read_bytes('config/render-presets.json') if self.source is not None
                   else (ROOT / 'config/render-presets.json').read_bytes())
            rows = json.loads(raw)['presets']
            found = {row['id']: row for row in rows}
            if len(found) != len(rows):
                raise ValueError('render preset identifiers must be unique')
            for row in rows:
                exact(row, {'id', 'label', 'axes', 'guidance'}, 'render preset')
                exact(row['axes'], set(AXES), 'preset axes')
                for key, value in row['axes'].items():
                    text(value, key)
            self._rows = freeze(found)
        return self._rows


def presets(*, render_presets: RenderPresets | None = None) -> Mapping[str, Mapping]:
    return (render_presets if render_presets is not None else RenderPresets()).read()


def operation_intent(mode: str) -> dict:
    """Select an image operation without adding authored rendering constraints."""
    value = {'artifact_type': 'render-intent', 'execution_mode': mode}
    validate_intent(value)
    return value


def make_intent(preset: str, *, mode: str, chosen_by: str, reason: str,
                presentation: str, prompt_expression: str,
                render_presets: RenderPresets | None = None, basis: dict | None = None) -> dict:
    owner = render_presets if render_presets is not None else RenderPresets()
    definitions = owner.read()
    if preset not in definitions:
        raise ValueError('unknown render preset: ' + preset)
    value = {'artifact_type': 'render-intent', 'preset': preset,
             'axes': copy.deepcopy(definitions[preset]['axes']),
             'presentation': presentation, 'selection': {'chosen_by': chosen_by, 'reason': reason},
             'execution_mode': mode, 'prompt_expression': prompt_expression, 'regional_overrides': []}
    if basis is not None:
        value['selection']['basis'] = copy.deepcopy(basis)
    validate_intent(value, for_generation=False, render_presets=owner)
    return value


def validate_intent(value: Any, *, for_generation: bool = True, prompt: str | None = None,
                    render_presets: RenderPresets | None = None) -> None:
    has_rendering = isinstance(value, dict) and bool(RENDERING_FIELDS & set(value))
    optional = INTENT_OPTIONAL & set(value) if isinstance(value, dict) else set()
    exact(value, INTENT_FIELDS | optional | (RENDERING_FIELDS if has_rendering else set()), 'render intent')
    if (value['artifact_type'] != 'render-intent' or not isinstance(value['execution_mode'], str)
            or value['execution_mode'] not in MODES):
        raise ValueError('render intent: invalid artifact type or execution mode')
    if 'rating' in value:
        text(value['rating'], 'render_intent.rating')
    if 'resolution_request' in value:
        from model_authoring_policy import resolution_basis
        resolution_basis(value['resolution_request'])
    if not has_rendering:
        return
    if value['preset'] is not None:
        definitions = presets(render_presets=render_presets)
        if value['preset'] not in definitions:
            raise ValueError('unknown render preset: ' + str(value['preset']))
        if value['axes'] != definitions[value['preset']]['axes']:
            raise ValueError('preset axes differ; use a custom intent with preset=null for a distinct whole-image finish')
    if not isinstance(value['axes'], dict) or set(value['axes']) - set(AXES):
        raise ValueError('render axes must be an object naming only known render axes')
    for key, item in value['axes'].items():
        text(item, 'render axis ' + key)
    text(value['presentation'], 'presentation')
    selection = value['selection']
    exact(selection, {'chosen_by', 'reason'} | ({'basis'} if isinstance(selection, dict) and 'basis' in selection
                                               else set()), 'render selection')
    if 'basis' in selection:
        from tag_rendering_policy import validate_basis
        validate_basis(selection['basis'])
    if value['selection']['chosen_by'] not in {'user', 'agent'}:
        raise ValueError('render selection must identify user or agent')
    text(value['selection']['reason'], 'render selection reason')
    if not isinstance(value['prompt_expression'], str):
        raise ValueError('render prompt expression must be text')
    if for_generation:
        expression = text(value['prompt_expression'], 'render prompt expression')
        if prompt is not None and expression not in prompt:
            raise ValueError('render prompt expression is absent from the authored prompt')
    if not isinstance(value['regional_overrides'], list):
        raise ValueError('regional overrides must be an array')
    regions = set()
    for row in value['regional_overrides']:
        exact(row, {'region', 'axes', 'reason', 'prompt_expression'}, 'regional render override')
        region = text(row['region'], 'render region')
        if region in regions:
            raise ValueError('render region repeats: ' + region)
        regions.add(region)
        text(row['reason'], 'regional rendering reason')
        if not isinstance(row['axes'], dict) or not row['axes'] or set(row['axes']) - set(AXES):
            raise ValueError('regional override must name known render axes')
        for key, item in row['axes'].items():
            text(item, key)
        expression = text(row['prompt_expression'], 'regional render prompt expression')
        if for_generation and prompt is not None and expression not in prompt:
            raise ValueError('regional render expression is absent from the authored prompt')


def _schema(value: Any, schema: dict, where: str) -> None:
    from model_schema_numeric import validate_against_schema
    from state_protocol import find_non_finite_numbers
    if find_non_finite_numbers(value):
        raise ValueError(where + ': non-finite value')
    issues = validate_against_schema(value, schema)
    if issues:
        raise ValueError(where + ': ' + '; '.join(issues))


def _has_default(schema: Any) -> bool:
    """Inspect schema nodes, not example or const values that happen to name default."""
    if not isinstance(schema, dict):
        return False
    if 'default' in schema:
        return True
    for key in ('properties', 'patternProperties', '$defs', 'dependentSchemas'):
        if isinstance(schema.get(key), dict) and any(_has_default(v) for v in schema[key].values()):
            return True
    for key in ('items', 'additionalProperties', 'propertyNames', 'not', 'if', 'then', 'else', 'contains'):
        if _has_default(schema.get(key)):
            return True
    return any(_has_default(v) for key in ('allOf', 'anyOf', 'oneOf', 'prefixItems') for v in schema.get(key, []))


def _supported_schema(schema: dict, where: str) -> None:
    from model_schema_numeric import unsupported_schema_keywords
    unsupported = unsupported_schema_keywords(schema)
    if unsupported:
        raise ValueError(where + ': unsupported schema constraints: ' + ', '.join(unsupported))
    if _has_default(schema):
        raise ValueError(where + ': schema defaults are not parameter decisions')


def validate_basis(basis: Any) -> None:
    """A measured basis names the adopted observed request profile it rests on; no other kind names one."""
    kind = basis.get('kind') if isinstance(basis, dict) else None
    if kind not in BASIS_KINDS:
        raise ValueError('unknown profile evidence kind')
    if kind == 'measured':
        exact(basis, {'kind', 'source', 'limitations', 'observed_profile'}, 'measured profile basis')
        reference = basis['observed_profile']
        exact(reference, {'path', 'sha256'}, 'observed profile reference')
        path = text(reference['path'], 'observed profile path')
        parts = path.split('/')
        if '\\' in path or path.startswith('/') or any(part in {'', '.', '..'} for part in parts):
            raise ValueError('observed profile path must be a /-separated path inside the pack')
        if not isinstance(reference['sha256'], str) or not SHA256.fullmatch(reference['sha256']):
            raise ValueError('observed profile sha256 must be a lowercase SHA-256')
    else:
        exact(basis, {'kind', 'source', 'limitations'}, 'profile basis')
    text(basis['source'], 'profile evidence source')


def observed_profile_reference(profile: Mapping) -> dict | None:
    """The adopted observed request profile a measured basis rests on, or None for any other basis."""
    validate_basis(profile['basis'])
    reference = profile['basis'].get('observed_profile')
    return copy.deepcopy(reference) if reference is not None else None


def validate_profile(profile: Any, *, record: Mapping | None = None) -> None:
    from model_prompt_input import validate_input_profile
    exact(profile, {'id', 'basis', 'prompt_recipe', 'modes'}, 'execution profile')
    validate_input_profile(record, profile)
    text(profile['id'], 'profile id')
    validate_basis(profile['basis'])
    if not isinstance(profile['basis']['limitations'], list):
        raise ValueError('profile limitations must be an array')
    for item in profile['basis']['limitations']:
        text(item, 'profile limitation')
    recipe = profile['prompt_recipe']
    exact(recipe, {'order', 'guidance'}, 'prompt recipe')
    if not isinstance(recipe['order'], list) or not recipe['order'] or len(set(recipe['order'])) != len(recipe['order']):
        raise ValueError('prompt recipe needs a non-empty unique slot order')
    for item in recipe['order']:
        text(item, 'recipe slot')
    if not isinstance(recipe['guidance'], list) or not recipe['guidance']:
        raise ValueError('prompt recipe needs authored guidance')
    for item in recipe['guidance']:
        text(item, 'prompt guidance')
    if not isinstance(profile['modes'], dict) or not profile['modes']:
        raise ValueError('execution profile needs modes')
    for name, mode in profile['modes'].items():
        if name not in MODES:
            raise ValueError('unsupported execution mode: ' + name)
        exact(mode, {'media', 'controls', 'parameter_schema', 'prompt_syntax'}, 'execution mode ' + name)
        from prompt_weighting import validate_declaration
        validate_declaration(mode['prompt_syntax'])
        if not isinstance(mode['parameter_schema'], dict):
            raise ValueError('mode parameter_schema must be an object')
        _supported_schema(mode['parameter_schema'], 'mode ' + name)
        if mode['media'] not in MEDIA:
            raise ValueError('invalid media semantics for ' + name)
        if name == 'text-to-image' and mode['media'] != 'none':
            raise ValueError('text-to-image must not consume reference media')
        if name in {'image-to-image', 'instruction-edit', 'upscale'} and mode['media'] == 'none':
            raise ValueError(name + ' needs source media')
        if name == 'image-to-image' and mode['media'] not in {'seed-image', 'input-image'}:
            raise ValueError('image-to-image requires one source-image transport, not style references')
        if name == 'upscale' and mode['media'] != 'input-image':
            raise ValueError('upscale requires an input-image transport')
        if name == 'reference-guided' and mode['media'] != 'references':
            raise ValueError('reference-guided mode needs references, not an img2img seed')
        controls = mode['controls']
        if not isinstance(controls, dict):
            raise ValueError('mode controls must be an object')
        special = set()
        for key, rule in controls.items():
            if not KEY.fullmatch(key):
                raise ValueError('invalid request control path: ' + key)
            exact(rule, {'status', 'binding', 'schema', 'recommendation', 'reason'}, 'control ' + key)
            if rule['status'] not in STATUSES or rule['binding'] not in BINDINGS:
                raise ValueError('invalid control status or binding: ' + key)
            text(rule['reason'], key + ' reason')
            if rule['status'] in {'required', 'optional'}:
                if not isinstance(rule['schema'], dict) or not rule['schema']:
                    raise ValueError(key + ': exposed controls need a value schema')
                _supported_schema(rule['schema'], key)
            elif rule['schema'] is not None or rule['recommendation'] is not None:
                raise ValueError(key + ': unavailable controls have no schema or recommendation')
            if rule['recommendation'] is not None:
                text(rule['recommendation'], key + ' recommendation name')
                if rule['binding'] != 'package':
                    raise ValueError(key + ': dispatch values are explicit, not model recommendations')
            if rule['binding'] != 'package':
                if rule['binding'] == 'dispatch-generated':
                    continue
                if rule['binding'] in special:
                    raise ValueError('dispatch binding repeats: ' + rule['binding'])
                special.add(rule['binding'])
        if special != {'dispatch-seed', 'dispatch-count'}:
            raise ValueError('each mode must declare a seed and count disposition')
        for key in controls:
            if any(other.startswith(key + '.') for other in controls):
                raise ValueError('control paths overlap: ' + key)
        grammar = mode['prompt_syntax']['control']
        if grammar is not None:
            path = grammar['field']
            if any(not isinstance(part, str) for part in path):
                raise ValueError('mode prompt syntax control must name an object parameter path')
            owners = [key for key in controls if key.split('.') == path[:len(key.split('.'))]]
            if len(owners) != 1:
                raise ValueError('mode prompt syntax control needs one declared parameter owner')
            rule = controls[owners[0]]
            if rule['binding'] != 'package' or rule['status'] not in {'optional', 'required'}:
                raise ValueError('mode prompt syntax control must be an exposed package parameter')
            if owners[0].split('.') == path:
                for row in grammar['values']:
                    _schema(row['value'], rule['schema'], 'prompt syntax native value')


def selected_profile(record: Mapping, offering: Mapping | None) -> dict:
    """The offering owns its interface; a host-only record owns its host profile."""
    owner = offering if offering is not None else record
    profile = copy.deepcopy(owner.get('execution_profile'))
    if profile is None:
        raise ParameterErrors([problem('execution_profile', 'profile-missing',
            'execution profile is missing for this exact interface; author it before generation',
            required_action='Author the execution_profile of this exact model interface from its request evidence before generation.')])
    validate_profile(profile, record=record)
    return profile


def _execution_card(record: Mapping, offering: Mapping | None = None) -> dict:
    owner = offering if offering is not None else record
    profile = copy.deepcopy(owner.get('execution_profile'))
    if profile is not None:
        validate_profile(profile, record=record)
    return _card_from_profile(record, offering, profile)


def _card_from_profile(record: Mapping, offering: Mapping | None, profile: dict | None) -> dict:
    """Transfer an independently owned, checked profile into its output card."""
    return {'model': record.get('id'), 'service': (offering or {}).get('service'),
            'model_identifier': (offering or {}).get('model_identifier', record.get('id')),
            'ready_for_parameter_resolution': profile is not None,
            'execution_profile': profile,
            'recommended_parameters': copy.deepcopy(record.get('recommended_parameters') or {}),
            'recommended_positive_prompt': record.get('recommended_positive_prompt', ''),
            'recommended_negative_prompt': record.get('recommended_negative_prompt', ''),
            'recommendation_merge_mode': record.get('recommendation_merge_mode', 'advisory-only'),
            'size_choices': copy.deepcopy(record.get('size_hints') or {}),
            'note': 'Preserve complete recommended prompt text. Recommendations suppress model-specific failure patterns and support image quality. Removing or weakening them requires an explicit user instruction. Interface validity and observed image quality are separate evidence.'}


def model_card(record: Mapping, offering: Mapping | None = None, *, readiness: dict | None = None,
               authoring_source=None) -> dict:
    """Show prompt input, interface controls, and author preferences together."""
    from model_prompt_input import prompt_input_card
    from model_suitability import guidance_card
    from model_authoring_policy import guidance as authoring_guidance, resolve as resolve_authoring_policy
    from request_validation import model_readiness
    scale = ({'native_scale_factor': record.get('native_scale_factor'),
              'supported_scale_factors': copy.deepcopy(record.get('supported_scale_factors'))}
             if record.get('operation_kind') == 'upscale' else {})
    policy = resolve_authoring_policy(record, source=authoring_source)
    return {**_execution_card(record, offering), **prompt_input_card(record), **scale,
            **({'authoring_policy': authoring_guidance(policy)} if policy is not None else {}),
            'prompt_style': record.get('prompt_style'),
            'ordering': copy.deepcopy(record.get('ordering')),
            'use_case_suitability': guidance_card(record, offering),
            'readiness': copy.deepcopy(readiness) if readiness is not None else model_readiness(record, offering)}


def _get(tree: dict, path: str) -> tuple[bool, Any]:
    node = tree
    for part in path.split('.'):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def _put(tree: dict, path: str, value: Any) -> None:
    node = tree
    parts = path.split('.')
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise ValueError('parameter envelope conflict: ' + path)
    node[parts[-1]] = copy.deepcopy(value)


def _paths(tree: dict, controls: dict, prefix: str = '') -> set[str]:
    found = set()
    for key, value in tree.items():
        if not isinstance(key, str) or '.' in key:
            raise ValueError('use nested JSON objects, not dotted parameter keys')
        path = prefix + key
        if path in controls:
            found.add(path)
        elif isinstance(value, dict) and value:
            found.update(_paths(value, controls, path + '.'))
        else:
            found.add(path)
    return found


class ParameterErrors(ValueError):
    """All independent control failures from a single parameter resolution.

    Each problem names its `parameter`, its `status`, a `message` and its
    `required_action`. A null parameter identifies the combined parameter
    object. When relevant, `expected` holds the actual value schema or the
    available selections, and `recommendation` retains an unselected range. The
    status says why the control failed: `profile-missing` and
    `mode-not-exposed` for an interface with no execution profile for the selected mode;
    `undeclared`, `not-applicable` and `backend-managed` for a control the
    interface does not take; `dispatch-option`, `value-required`,
    `range-required` and `schema-invalid` for a value the author has to change.
    """
    def __init__(self, problems: list[dict]):
        self.problems = problems
        super().__init__('; '.join(item['message'] for item in problems))


def problem(parameter: str | None, status: str, message: str, *, required_action: str, **details) -> dict:
    return {'parameter': parameter, 'status': status, 'message': message,
            'required_action': required_action, **copy.deepcopy(details)}


def problem_code(status: str) -> str:
    """The diagnostic code one problem status reports."""
    return PROBLEM_CODES.get(status, 'INPUT_CONSISTENCY_ERROR')


class _Problem(ValueError):
    def __init__(self, status: str, message: str, *, required_action: str, **details):
        self.status = status
        self.details = {'required_action': required_action, **details}
        super().__init__(message)


def _checked(value: Any, schema: dict, key: str) -> None:
    try:
        _schema(value, schema, key)
    except ValueError as exc:
        raise _Problem('schema-invalid', str(exc), expected=schema,
            required_action=f'Replace {key} with a value matching its expected schema, then run the same command again.') from None


def _dispatch_choice(binding: str) -> str:
    name = {'dispatch-seed': 'seed', 'dispatch-count': 'count'}[binding]
    return f'authoring.generation.{name} in editable choices (generation.{name} in a direct task)'


def resolve_parameters(record: Mapping, profile: dict, mode: str, parameters: dict) -> tuple[dict, list[dict]]:
    validate_profile(profile, record=record)
    return _parameters_from_profile(record, profile, mode, parameters)


def resolve_prompt_syntax(record: Mapping, profile: dict, mode: str, parameters: dict) -> str:
    """Resolve text grammar without requiring unrelated image-generation inputs.

    Supplied controls retain their declared value checks. Only the control
    owning the grammar can require an omitted value or model recommendation;
    whole-request parameter constraints remain part of generation preparation.
    """
    from prompt_weighting import selected
    validate_profile(profile, record=record)
    if mode not in profile['modes']:
        raise ParameterErrors([problem('execution_profile.modes', 'mode-not-exposed',
            'mode not exposed by this execution profile: ' + mode, expected=sorted(profile['modes']),
            required_action='Select an execution_mode from the reported available modes, or select an interface that supports the intended mode.')])
    selected_mode = profile['modes'][mode]
    declaration = selected_mode['prompt_syntax']
    control = declaration['control']
    required = {key for key in selected_mode['controls']
                if control is not None and key.split('.') == control['field'][:len(key.split('.'))]}
    effective, _ = _parameters_from_profile(record, profile, mode, parameters,
                                            required_controls=required)
    return selected(effective, declaration)


def _parameters_from_profile(record: Mapping, profile: dict, mode: str,
                             parameters: dict, *, required_controls: set[str] | None = None) -> tuple[dict, list[dict]]:
    """Resolve values against one checked profile without changing that input."""
    if mode not in profile['modes']:
        raise ParameterErrors([problem('execution_profile.modes', 'mode-not-exposed',
            'mode not exposed by this execution profile: ' + mode, expected=sorted(profile['modes']),
            required_action='Select an execution_mode from the reported available modes, or select an interface that supports the intended mode.')])
    if not isinstance(parameters, dict):
        raise ValueError('parameters must be an object')
    encoded(parameters)
    controls = profile['modes'][mode]['controls']
    unknown = _paths(parameters, controls) - set(controls)
    permitted = sorted(key for key, rule in controls.items()
                       if rule['binding'] == 'package' and rule['status'] in {'required', 'optional'})
    problems = [problem(key, 'undeclared', 'undeclared parameters for ' + mode + ': ' + key,
        expected=permitted, required_action=f'Remove {key} from authored parameters; use only the reported controls '
            f'declared for {mode}. Then run the same command again.') for key in sorted(unknown)]
    result, decisions = {}, []
    recommendations = record.get('recommended_parameters') or {}
    for key, rule in sorted(controls.items()):
        try:
            present, value = _get(parameters, key)
            status = rule['status']
            if rule['binding'] != 'package':
                if present:
                    if rule['binding'] == 'dispatch-generated':
                        raise _Problem('dispatch-option', key + ': generated per request at dispatch; do not supply it',
                            required_action=f'Remove {key} from authored parameters; the transport generates it for each request. '
                                            'Then run the same command again.')
                    raise _Problem('dispatch-option', key + ': supply this through the explicit dispatcher option',
                        required_action=f'Remove {key} from authored parameters and set {_dispatch_choice(rule["binding"])}. '
                                        'Then run the same command again.')
                source = 'dispatch-required' if status in {'required', 'optional'} else status
                decisions.append({'key': key, 'status': source, 'value': None, 'reason': rule['reason']})
                continue
            if status in {'not-applicable', 'backend-managed'}:
                if present:
                    reason = {'not-applicable': 'this mode does not take that control',
                              'backend-managed': 'the service manages that control'}[status]
                    raise _Problem(status, key + ': ' + status + ' in mode ' + mode,
                        required_action=f'Remove {key} from authored parameters; {reason}. Then run the same command again.')
                decisions.append({'key': key, 'status': status, 'value': None, 'reason': rule['reason']})
                continue
            source = 'explicit'
            if not present:
                if status == 'optional' or (required_controls is not None and key not in required_controls):
                    decisions.append({'key': key, 'status': 'not-selected', 'value': None, 'reason': rule['reason']})
                    continue
                name = rule['recommendation']
                if name is None or name not in recommendations:
                    raise _Problem('value-required', key + ': required explicit value has no recommendation',
                        expected=rule['schema'], required_action=f'Supply an explicit {key} value matching its expected schema, '
                                                                'then run the same command again.')
                value = recommendations[name]
                if isinstance(value, list):
                    raise _Problem('range-required', key + ': recommendation is a range; choose one explicit value',
                        expected=rule['schema'], recommendation=value,
                        required_action=f'Choose one explicit {key} value from the reported recommendation range that matches '
                                        'its expected schema, then run the same command again.')
                source = 'model-recommendation'
            _checked(value, rule['schema'], key)
            _put(result, key, value)
            decisions.append({'key': key, 'status': source, 'value': copy.deepcopy(value), 'reason': rule['reason']})
        except _Problem as exc:
            problems.append(problem(key, exc.status, str(exc), **exc.details))
        except ValueError as exc:
            problems.append(problem(key, 'schema-invalid', str(exc), expected=rule['schema'],
                required_action=f'Use nested JSON objects for {key} and a value matching its expected schema, '
                                'then run the same command again.'))
    if problems:
        raise ParameterErrors(problems)
    if required_controls is None:
        schema = profile['modes'][mode]['parameter_schema']
        try:
            _schema(result, schema, 'combined mode parameters')
        except ValueError as exc:
            raise ParameterErrors([problem(None, 'schema-invalid', str(exc), expected=schema,
                required_action=f'Correct the combination of authored parameters to satisfy the expected schema of {mode}, '
                                'then run the same command again.')]) from None
    return result, decisions


def media_check(profile: dict, mode: str, *, reference_count: int, offering: Mapping | None) -> None:
    if type(reference_count) is not int or reference_count < 0:
        raise ValueError('reference count must be a nonnegative integer')
    media = profile['modes'][mode]['media']
    if media == 'none' and reference_count:
        raise ValueError('text-only mode cannot carry reference media; select its actual transport mode')
    if media != 'none' and reference_count < 1:
        raise ValueError(mode + ' requires source/reference media')
    if media in {'seed-image', 'input-image'} and reference_count != 1:
        raise ValueError(mode + ' takes one image, not a reference collection')
    if offering is not None:
        role = {'seed-image': 'seed image', 'references': 'reference images', 'input-image': 'input image'}.get(media)
        if role and role not in offering.get('request_keys', {}):
            raise ValueError('offering has no transport for declared media role: ' + role)


def compile_contract(record: Mapping, offering: Mapping | None, intent: dict,
                     parameters: dict, *, prompt: str, reference_count: int = 0,
                     render_presets: RenderPresets | None = None, authoring_request: dict | None = None) -> dict:
    preserve_without_text = intent.get('execution_mode') == 'upscale' and not prompt
    validate_intent(intent, for_generation=not preserve_without_text, prompt=prompt,
                    render_presets=render_presets)
    if preserve_without_text and intent.get('prompt_expression'):
        raise ValueError('an upscaler without a text channel cannot receive a rendering prompt expression')
    profile = selected_profile(record, offering)
    mode = intent['execution_mode']
    from model_authoring_policy import binding, bound_parameters, rating_choice, resolve
    selection = resolve(record)
    rating_choice(selection, intent)
    policy = None
    if selection is not None:
        resolution = intent.get('resolution_request')
        policy = binding(selection, offering, resolution=resolution, request=authoring_request)
        parameters = bound_parameters(policy, parameters, resolution=resolution)
    effective, decisions = _parameters_from_profile(record, profile, mode, parameters)
    return _contract_from_inputs(record,offering,intent,parameters,profile,effective,decisions,
                                 reference_count=reference_count, authoring_policy=policy)


def _contract_from_inputs(record: Mapping, offering: Mapping | None, intent: dict, parameters: dict,
                          profile: dict, effective: dict, decisions: list, *, reference_count: int,
                          authoring_policy: dict | None = None) -> dict:
    """Project one acquired rendering input into its public contract."""
    mode = intent['execution_mode']
    from prompt_weighting import selected
    selected(effective, profile['modes'][mode]['prompt_syntax'])
    media_check(profile, mode, reference_count=reference_count, offering=offering)
    card = _card_from_profile(record, offering, profile)
    return {'artifact_type': 'render-contract', 'intent': copy.deepcopy(intent), 'model_card': card,
            'profile_sha256': digest(card), 'authored_parameters': copy.deepcopy(parameters),
            'parameters': effective, 'parameter_decisions': decisions, 'reference_count': reference_count,
            'prompt_expression': intent.get('prompt_expression', ''),
            **({'authoring_policy': copy.deepcopy(authoring_policy)} if authoring_policy is not None else {})}


def verify_contract(value: Any, *, intent: dict, parameters: dict, prompt: str,
                    record: Mapping | None = None, offering: Mapping | None = None,
                    reference_count: int, render_presets: RenderPresets | None = None) -> None:
    optional = {'authoring_policy'} & set(value) if isinstance(value, dict) else set()
    exact(value, {'artifact_type', 'intent', 'model_card', 'profile_sha256', 'authored_parameters',
                  'parameters', 'parameter_decisions', 'reference_count', 'prompt_expression'} | optional,
          'render contract')
    if value['artifact_type'] != 'render-contract' or encoded(value['intent']) != encoded(intent) or encoded(value['parameters']) != encoded(parameters):
        raise ValueError('render contract differs from the generation specification')
    card = value['model_card']
    if digest(card) != value['profile_sha256']:
        raise ValueError('render profile hash mismatch')
    snapshot = {'id': card['model'], 'execution_profile': card['execution_profile'],
                'recommended_parameters': card['recommended_parameters'],
                'recommended_positive_prompt': card['recommended_positive_prompt'],
                'recommended_negative_prompt': card['recommended_negative_prompt'],
                'recommendation_merge_mode': card['recommendation_merge_mode'], 'size_hints': card['size_choices']}
    # The profile snapshot covers native controls only. Check the bound policy separately.
    from model_authoring_policy import rating_choice
    rating_choice(value.get('authoring_policy'), intent)
    native_intent = {key: item for key, item in intent.items() if key != 'rating'}
    expected = compile_contract(snapshot, None, native_intent, value['authored_parameters'],
                                prompt=prompt, reference_count=reference_count,
                                render_presets=render_presets)
    for key in ('parameter_decisions', 'parameters', 'reference_count', 'prompt_expression'):
        if encoded(expected[key]) != encoded(value[key]):
            raise ValueError('render contract has inconsistent ' + key)
    if record is not None and encoded(_execution_card(record, offering)) != encoded(card):
        raise ValueError('active model/interface guidance differs from the selected render contract')
    policy = value.get('authoring_policy')
    if record is not None and ((policy or {}).get('policy') or {}).get('id') != record.get('authoring_policy'):
        raise ValueError('active model authoring policy identity differs from the selected render contract')
    if policy is not None:
        from model_authoring_policy import bound_parameters, controls
        if offering is not None and policy['controls'] != controls(offering):
            raise ValueError('render contract authoring controls differ from its selected offering')
        bound_parameters(policy, value['parameters'], resolution=intent.get('resolution_request'), require_present=True)


def dispatch_values(contract: dict, *, seed: int | None, count: int) -> tuple[int | None, int]:
    """Validate selected dispatch controls, keeping an optional seed absent."""
    profile = contract['model_card']['execution_profile']
    rules = profile['modes'][contract['intent']['execution_mode']]['controls']
    problems = []
    for key, rule in rules.items():
        binding = rule['binding']
        if binding in {'package', 'dispatch-generated'}:
            continue
        value = seed if binding == 'dispatch-seed' else count
        if rule['status'] in {'backend-managed', 'not-applicable'}:
            if binding == 'dispatch-seed' and value is not None:
                problems.append(problem(key, rule['status'], key + ': seed is ' + rule['status'],
                    required_action=f'Leave the seed unselected: set {_dispatch_choice(binding)} to null. '
                                    'Then run the same command again.'))
            if binding == 'dispatch-count' and (type(value) is not int or value != 1):
                problems.append(problem(key, rule['status'],
                    key + ': unavailable count accepts only one operation, not an invented batch',
                    required_action=f'Set {_dispatch_choice(binding)} to 1; this mode exposes no batch control. '
                                    'Then run the same command again.'))
            continue
        if value is None:
            if binding == 'dispatch-seed' and rule['status'] == 'optional':
                continue
            problems.append(problem(key, 'value-required', key + ': choose an explicit value before preparation',
                expected=rule['schema'], required_action=f'Supply an explicit value matching the expected schema through '
                    f'{_dispatch_choice(binding)}, then run the same command again.'))
            continue
        try:
            _schema(value, rule['schema'], key)
        except ValueError as exc:
            problems.append(problem(key, 'schema-invalid', str(exc), expected=rule['schema'],
                required_action=f'Set {_dispatch_choice(binding)} to a value matching the expected schema, '
                                'then run the same command again.'))
    if problems:
        raise ParameterErrors(problems)
    return seed, count


def check_wire(contract: dict, request: dict, layout: dict | None = None, *,
               seed: int | None, count: int) -> list[dict]:
    """Check exact package and dispatch decisions against the final wire values."""
    dispatch_values(contract, seed=seed, count=count)
    profile = contract['model_card']['execution_profile']
    rules = profile['modes'][contract['intent']['execution_mode']]['controls']
    decisions = []
    if layout is not None:
        for field in layout['fields']:
            if field['kind'] != 'parameter':
                continue
            path = '.'.join(str(part) for part in field['field'])
            exists, value = _get(request, path)
            leaves = {path} if path in rules else (_paths(value, rules, path + '.') if isinstance(value, dict) else {path})
            if not exists or leaves - set(rules):
                raise ParameterErrors([problem(path, 'undeclared', 'wire request added an undeclared control: ' + path,
                    required_action=f'Correct the selected transport so its request omits undeclared control {path}, '
                                    'then rebuild the request from the authored input.')])
    for key, rule in rules.items():
        present, value = _get(request, key)
        if rule['status'] in {'not-applicable', 'backend-managed'}:
            if present:
                raise ParameterErrors([problem(key, rule['status'], 'wire request supplied unavailable control: ' + key,
                    required_action=f'Correct the selected transport so its request omits unavailable control {key}, '
                                    'then rebuild the request from the authored input.')])
        elif rule['status'] == 'required' and not present:
            raise ValueError('wire request omitted required control: ' + key)
        if present:
            _schema(value, rule['schema'], key)
        if rule['binding'] in {'dispatch-seed', 'dispatch-count'} and rule['status'] in {'required', 'optional'}:
            chosen_dispatch = seed if rule['binding'] == 'dispatch-seed' else count
            if present != (chosen_dispatch is not None) or (present and encoded(value) != encoded(chosen_dispatch)):
                raise ValueError('wire dispatch value differs from the explicit choice: ' + key)
        if rule['binding'] == 'package':
            expected, chosen = _get(contract['parameters'], key)
            if present != expected or (present and encoded(value) != encoded(chosen)):
                raise ValueError('wire parameter differs from explicit render decision: ' + key)
        decisions.append({'key': key, 'status': rule['status'], 'value': value if present else None,
                          'sent': present, 'reason': rule['reason']})
    return decisions


def summary(contract: dict) -> str:
    axes = contract['intent'].get('axes', {})
    lines = ['Render contract', '  model: ' + str(contract['model_card']['model']),
             '  service: ' + str(contract['model_card']['service']),
             '  mode: ' + contract['intent']['execution_mode']]
    if 'rating' in contract['intent']:
        lines.append('  rating: ' + contract['intent']['rating'])
    lines += ['  ' + key + ': ' + axes[key] for key in AXES if key in axes]
    if 'selection' in contract['intent']:
        selection = contract['intent']['selection']
        lines.append('  choice: ' + selection['chosen_by'] + ' - ' + selection['reason'])
    else:
        lines.append('  additional rendering declaration: none')
    for row in contract['parameter_decisions']:
        lines.append('  ' + row['key'] + ': ' + (json.dumps(row['value']) if row['status'] in {'explicit', 'model-recommendation'} else row['status']) + ' [' + row['status'] + ']')
    return '\n'.join(lines)
