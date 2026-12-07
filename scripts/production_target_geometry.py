"""Project size and scale choices from the selected interface and input bytes."""
from __future__ import annotations

import copy

from generation_geometry import declared_sizes
from state_protocol import validate_against_schema


def _get(value, path):
    for part in path.split('.'):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _mode_controls(resolved):
    owner = resolved.offering if resolved.offering is not None else resolved.model
    profile = owner.get('execution_profile') or {}
    return (profile.get('modes') or {}) if isinstance(profile, dict) else {}


def _dimension_fields(offering):
    keys = (offering or {}).get('request_keys') or {}
    result = {}
    for name in ('width', 'height'):
        value = keys.get(name)
        if isinstance(value, list) and len(value) == 1 and isinstance(value[0], str):
            result[name] = value[0]
    return result


def geometry(resolved, selection, choices):
    """Show only explicit size controls; never infer a mode's grid."""
    authored = choices.get('authoring') or {}
    generation = authored.get('generation') or {}
    generation_mode = (generation.get('render_intent') or {}).get('execution_mode')
    mode = generation_mode or selection.get('execution_mode')
    parameters = selection.get('parameters')
    owner = 'target.parameters'
    if not isinstance(parameters, dict):
        parameters = (authored.get('documents') or {}).get('parameters')
        owner = 'authoring.documents.parameters'
    parameters = parameters if isinstance(parameters, dict) else {}
    fields = _dimension_fields(resolved.offering)
    modes = {}
    for name, mode_data in _mode_controls(resolved).items():
        controls = mode_data.get('controls') or {}
        dimensions = {}
        for axis, path in fields.items():
            rule = controls.get(path)
            if isinstance(rule, dict):
                dimensions[axis] = {key: copy.deepcopy(rule.get(key)) for key in ('status', 'binding', 'schema')}
        if dimensions:
            modes[name] = dimensions
    selected = {axis: _get(parameters, path) for axis, path in fields.items()
                if _get(parameters, path) is not None}
    current = {'mode': mode, 'parameters': selected,
               'mode_owner': 'authoring.generation.render_intent.execution_mode' if generation_mode else 'target.execution_mode',
               'parameter_owner': owner, 'problems': []}
    if mode is None:
        current.update(status='not-selected', reason='No execution mode was selected.')
    elif mode not in modes:
        current.update(status='unknown', reason='The selected interface declares no individual size controls for this mode.')
    else:
        for axis, value in selected.items():
            rule = modes[mode].get(axis)
            schema = rule.get('schema') if rule else None
            if isinstance(schema, dict):
                for message in validate_against_schema(value, schema):
                    current['problems'].append({'parameter': axis, 'status': 'schema-invalid',
                        'message': axis + ': ' + message, 'expected': copy.deepcopy(schema),
                        'required_action': f'Replace {axis} with a value matching its expected schema, then run the same command again.'})
        current.update(status='refused' if current['problems'] else 'checked',
                       reason='The selected mode refuses the supplied geometry controls.' if current['problems'] else
                              'The selected mode accepts the individual supplied geometry controls.')
    return {'request_fields': fields,
            'size_choices': [{key: row[key] for key in ('declared_under', 'width', 'height')}
                             for row in declared_sizes(resolved.model)],
            'modes': modes, 'current': current,
            'scope': 'Recorded choices and individual size controls. Complete preparation checks the full request; size alone does not establish quality.'}


def upscale(resolved, choices, reader):
    """Report factors supported by both the model and its selected interface."""
    record, offering = resolved.model, resolved.offering or {}
    authored = (choices.get('authoring') or {}).get('upscale') or {}
    source_path = authored.get('source')
    source = {'path': source_path, 'width': None, 'height': None}
    if isinstance(source_path, str):
        try:
            from production_evidence import inspect
            raw = reader.read(reader.select(source_path))
            measured = inspect(raw, 'image')
            source.update(width=measured['width'], height=measured['height'])
        except (OSError, ValueError, TypeError, KeyError):
            source['status'] = 'unavailable'
    declared = record.get('supported_scale_factors')
    factors = list(declared) if isinstance(declared, list) else None
    constraints = (offering.get('constraints') or {}).get('upscale_factor') or {}
    allowed = constraints.get('one_of')
    scale_key = (offering.get('parameter_keys') or {}).get('scale', 'upscaleFactor')
    control = ((_mode_controls(resolved).get('upscale') or {}).get('controls') or {}).get(scale_key) or {}
    schema = control.get('schema')
    enum = schema.get('enum') if isinstance(schema, dict) else None
    if factors is None:
        factors = list(enum) if isinstance(enum, list) else list(allowed) if isinstance(allowed, list) else []
    if isinstance(allowed, list):
        factors = [factor for factor in factors if factor in allowed]
    if isinstance(schema, dict):
        factors = [factor for factor in factors if not validate_against_schema(factor, schema)]
    rows = []
    for factor in factors:
        if isinstance(factor, bool) or not isinstance(factor, (int, float)) or factor <= 0:
            continue
        output = ({'width': round(source['width'] * factor), 'height': round(source['height'] * factor)}
                  if source['width'] and source['height'] else None)
        rows.append({'factor': factor, 'output_dimensions': output})
    selected = authored.get('scale_factor')
    chosen = next((row for row in rows if row['factor'] == selected), None)
    known = isinstance(schema, dict) or isinstance(allowed, list)
    return {'source': source, 'scale_options': rows if known else [], 'selected_scale': selected,
            'selected_scale_available': None if selected is None or not known else bool(chosen),
            'output_dimensions': chosen['output_dimensions'] if known and chosen else None,
            'scale_owner': 'authoring.upscale.scale_factor'}
