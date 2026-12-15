"""Own one editable target and derive its production representations.

The author selects a model, offering or evidenced external interface. This
module acquires that selection once and projects identifiers and knowledge to
the existing builders. It supplies no reading receipt, artistic assessment,
upload evidence or authorization.
"""
from __future__ import annotations

import copy
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import execution_contract as c
from production_diagnostics import choice_required, same_json


AUTHORED_FIELDS = frozenset({'execution_mode', 'parameters', 'syntax', 'vocabulary_record'})
# The sections that explain a target selection, its external interface and its reference model.
TARGET_GUIDE = {'document_path': 'references/runtime/production-authoring.md#select-and-change-the-target'}
INTERFACE_GUIDE = {'document_path': 'references/runtime/production-external-inputs.md#exact-target-and-provider-schema'}
REFERENCE_GUIDE = {'document_path': 'references/runtime/production-external-inputs.md#edit-the-request-and-media-choices'}
CATALOG_TARGET = '{"kind": "catalog", "model": MODEL_ID, "service": SERVICE}'
OFFERINGS = ("the service of one of the model's offerings, which scripts/catalog_cli.py inspect MODEL_ID "
             "lists under record.offerings")
COMMON_FIELDS = frozenset({'assessment'})
CATALOG_FIELDS = frozenset({'kind', 'model', 'service', 'operation'}) | AUTHORED_FIELDS | COMMON_FIELDS
ACQUIRED_FIELDS = frozenset({'kind', 'model_file', 'service'}) | AUTHORED_FIELDS | COMMON_FIELDS
EXTERNAL_FIELDS = frozenset({'kind', 'model', 'reference_model', 'vocabulary_record'}) | COMMON_FIELDS


@dataclass(frozen=True)
class AcquiredTarget:
    """A supplied model definition or external interface, without a dispatcher."""

    model_id: str
    model: dict
    offering: dict | None = None
    service: dict | None = None
    transport: Any = None
    parameter_schema: dict | None = None
    model_space: str | None = None
    transport_sha256: str | None = None
    external_model: dict | None = None


def _specifications(authored: dict) -> list[dict]:
    """Select specification owners by their declared role, never a source ID."""
    result = []
    value = authored.get('documents', {}).get('production_spec')
    if isinstance(value, dict) and not set(value) <= {'file', 'field'}:
        result.append(value)
    return result


def prepared_identity(task: dict, plan: dict, consumer: dict, package: dict | None) -> dict | None:
    """Identify a prepared image target from values owned by its run reader."""
    if task.get('execution') not in {'dispatcher', 'external'} or not plan.get('request_sha256'):
        return None
    actual = ((consumer.get('image_input') or {}).get('model') or {}).get('target')
    if task['execution'] == 'dispatcher':
        actual = (package or {}).get('request_validation', {}).get('target')
    return {'model': plan['model'], 'service': plan['service'], 'route': task['route'],
            'execution': task['execution'], 'operation': (actual or {}).get('operation')}


def projected_identity(projected: dict) -> dict | None:
    """Identify the current selection without reading another copy of its inputs."""
    task, resolved = projected['task'], projected.get('resolved_target')
    if resolved is None or task.get('execution') not in {'dispatcher', 'external'}:
        return None
    if task['execution'] == 'dispatcher':
        offering = resolved.offering or {}
        operations = getattr(resolved.transport, 'OPERATIONS', {})
        operation = operations.get(resolved.model.get('operation_kind') or 'generation')
        model, service = resolved.model_id, offering.get('service')
    else:
        external = projected['choices'].get('external') or {}
        actual = (((external.get('image_input') or {}).get('model') or {}).get('target') or {})
        model, service, operation = (actual.get(key) for key in ('model_identifier', 'service', 'operation'))
    return {'model': model, 'service': service, 'route': task['route'],
            'execution': task['execution'], 'operation': operation}


def identity_changed(previous: dict, current: dict) -> bool:
    """Compare selected execution and target fields, independently of workflow route.

    Prepared identities supply every field. An editable catalog selection may
    leave its native operation to the model resolver; compare that operation
    when the current selection or prepared request actually supplies it.
    """
    return any(previous.get(key) != current[key]
               for key in ('execution', 'model', 'service', 'operation') if key in current)


def amendment_identity(root: Path, selection: dict, task: dict, external: dict, *, read_source=None) -> dict:
    """Identify the selected model and offering independently of its executor.

    Native operations and execution branches keep their lifecycle identity.
    They do not alone change the model's writing contract.
    """
    kind = selection.get('kind')
    if kind == 'catalog':
        return {'model': selection.get('model'), 'service': selection.get('service')}
    if kind == 'acquired':
        path = selection.get('model_file')
        raw = read_source(path) if read_source is not None else c.read(c.local(root, path))
        return {'model': c.decode(raw).get('id'), 'service': selection.get('service')}
    model = selection.get('model') if kind == 'external' else None
    if model is None and not selection and external.get('image_input') is not None:
        plan = external['image_input']
        if isinstance(plan, str):
            plan = c.decode(read_source(plan) if read_source is not None else c.read(c.local(root, plan)))
        model = plan.get('model')
    target = (model or {}).get('target') or {}
    return {'model': target.get('model_identifier'), 'service': target.get('service')}


def equivalent_host_input(root: Path, selection: dict, external: dict, *, read_source=None) -> bool:
    """Prove a catalog host binding uses its selected dispatcher's input contract.

    Compare acquired model evidence, the registered native field map and exact
    provider schema. A manual, incomplete or changed contract remains a target
    amendment. This comparison supplies neither reading delivery nor authority.
    """
    if selection.get('kind') != 'catalog':
        return False
    read = read_source or (lambda path: c.read(c.local(root, path)))
    try:
        import request_contract as rc
        from production_external_inputs import registered_host_fields, REQUEST_FIELDS
        plan = external.get('image_input')
        if isinstance(plan, str):
            plan = c.decode(read(plan))
        if not isinstance(plan, dict):
            return False
        model = plan.get('model') or {}
        evidence = model.get('evidence') or {}
        raw = read(evidence['path'])
        if evidence.get('sha256') is not None and c.digest(raw) != evidence['sha256']:
            return False
        resolved, _ = _resolve(selection, {'execution': 'dispatcher'}, root, None, None)
        if (model.get('catalog_status') != 'defined' or model.get('catalog_model') != resolved.model_id
                or not same_json(c.decode(raw), resolved.model)):
            return False
        fields = registered_host_fields(resolved)
        binding = plan.get('external_request') or {}
        if fields is None or any(not same_json(binding.get(key), fields.get(key)) for key in REQUEST_FIELDS):
            return False
        # Syntax controls belong to the registered contract as well. A
        # separately authored grammar or model-identity claim must match it.
        if any(not same_json(binding.get(key), fields.get(key)) for key in ('model_identity', 'syntax', 'prompt_syntax')):
            return False
        schema = binding.get('schema')
        if resolved.parameter_schema is None:
            if schema is not None:
                return False
        elif (not isinstance(schema, dict) or schema.get('pointer') != ['schema']
              or not same_json(c.decode(read(schema['path'])), resolved.parameter_schema)):
            return False
        request = external.get('request', binding.get('request'))
        if request is None and binding.get('file'):
            request = c.decode(read(binding['file']))
        native = model.get('target') or {}
        if (native.get('service') != resolved.offering['service']
                or native.get('model_identifier') != resolved.offering['model_identifier']):
            return False
        if fields.get('model_field') is not None and rc.get(request, fields['model_field']) != native['model_identifier']:
            return False
        operation = resolved.transport.OPERATIONS.get(resolved.model.get('operation_kind', 'generation'))
        if native.get('operation') != operation:
            return False
        if fields.get('operation_field') is not None and rc.get(request, fields['operation_field']) != operation:
            return False
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ImportError):
        return False


def _reference_choices(authored: dict, external: dict | None):
    value = authored.get('references')
    if isinstance(value, dict):
        yield value
    value = (external or {}).get('reference_delivery')
    if isinstance(value, dict) and isinstance(value.get('choices'), dict):
        yield value['choices']


def extract(task: dict, authored: dict, external: dict | None) -> dict | None:
    """Export the selection from a compiled task and remove editable duplicates.

    The caller passes independent editing copies. Original run sources and
    public artifacts keep their complete target declarations.
    """
    owned_task = authored.get('task', {})
    execution = owned_task.get('execution', task.get('execution'))
    route = owned_task.get('route', task.get('route'))
    specifications = _specifications(authored)
    generation = authored.get('generation', {})
    selected = None
    if execution == 'authored':
        old = (owned_task.get('authored') or {}).pop('target', None)
        if old is None:
            old = (task.get('authored') or {}).get('target')
        if old is not None:
            selected = {'kind': 'acquired' if old.get('model_file') is not None else 'catalog',
                        'service': old.get('service')}
            field = 'model_file' if selected['kind'] == 'acquired' else 'model'
            selected[field] = old.get(field)
            selected.update({key: copy.deepcopy(old[key]) for key in AUTHORED_FIELDS if key in old})
    elif execution == 'external':
        plan = (external or {}).get('image_input')
        model = plan.pop('model', None) if isinstance(plan, dict) else None
        if model is not None:
            if model.get('catalog_status') == 'defined':
                selected = {'kind': 'catalog', 'model': model.get('catalog_model'),
                            'service': model['target']['service'], 'operation': model['target']['operation']}
            else:
                selected = {'kind': 'external', 'model': {key: copy.deepcopy(value)
                    for key, value in model.items() if key not in {'catalog_status', 'catalog_model'}}}
            binding = plan.get('external_request') or {}
            vocabulary = binding.get('vocabulary_record')
            if isinstance(vocabulary, dict) and vocabulary.get('locator') == 'whole':
                binding.pop('vocabulary_record')
                selected['vocabulary_record'] = vocabulary['path']
        reference = (external or {}).get('reference_delivery')
        if isinstance(reference, dict):
            preparation = reference.pop('target_model', None)
            if selected is not None and selected['kind'] == 'external' and preparation is not None:
                selected['reference_model'] = preparation
    elif execution == 'dispatcher':
        if route == 'upscale':
            upscale = authored.get('upscale') or {}
            model = upscale.pop('model', None)
            service = (owned_task.get('upscale') or task.get('upscale') or {}).get('service')
        else:
            model = generation.get('model')
            specified = [value.get('target_model') for value in specifications if value.get('target_model') is not None]
            if model is None and specified:
                model = specified[0]
            if model is not None and any(value != model for value in specified):
                raise ValueError('compiled specification targets disagree with the selected model')
            service = generation.get('service') or (task.get('generation') or {}).get('service')
        selected = {'kind': 'catalog', 'model': model, 'service': service}
    for value in (generation, task.get('generation'), owned_task.get('generation')):
        if isinstance(value, dict):
            value.pop('model', None)
            value.pop('service', None)
    for value in (task.get('upscale'), owned_task.get('upscale')):
        if isinstance(value, dict):
            value.pop('service', None)
    for value in (task.get('authored'), owned_task.get('authored')):
        if isinstance(value, dict):
            value.pop('target', None)
    for specification in specifications:
        specification.pop('target_model', None)
    for references in _reference_choices(authored, external):
        plan = references.get('image_input')
        if isinstance(plan, dict):
            plan.pop('model', None)
    return selected


def _listing(task: dict) -> str:
    """The command that lists the catalog models able to perform this task's operation."""
    if task.get('route') == 'upscale':
        return 'scripts/render_contract.py models --operation upscale'
    return 'scripts/render_contract.py models --operation generation (instruction-edit for an editing model)'


# The external interface fields an evidenced selection names, with what each one holds.
EXTERNAL_MODEL_FIELDS = {
    'requested': 'the model name as the request asks for it',
    'evidence': '{"path": FILE, "locator": SECTION}: the saved provider documentation or lookup that identifies '
                'this interface',
}
EXTERNAL_TARGET_FIELDS = {'service': 'service', 'model_identifier': 'model identifier', 'operation': 'wire operation'}


def unresolved(selection: Any, task: dict) -> list[dict]:
    """Report missing target choices without selecting an offering or control."""
    result = []
    def missing(field, message, required_action, owner=TARGET_GUIDE):
        result.append(choice_required(field, 'target-selection-required', message, required_action, owner))
    execution = task.get('execution')
    if selection is None:
        if execution != 'authored':
            missing('target', 'target is null, so this image request selects no model or service.',
                    'List the candidate models and their offering services with ' + _listing(task) +
                    ', then set target to ' + CATALOG_TARGET + ' with the model and service of one listed row. '
                    'An unlisted interface of an external task uses {"kind": "external", "model": ...} with its '
                    'acquired evidence instead.')
        return result
    if not isinstance(selection, dict):
        raise ValueError('target must be an authored selection or null')
    kind = selection.get('kind')
    allowed = {'catalog': CATALOG_FIELDS, 'acquired': ACQUIRED_FIELDS, 'external': EXTERNAL_FIELDS}.get(kind)
    if allowed is None or set(selection) - allowed:
        raise ValueError('target requires one declared catalog, acquired or external selection')
    if kind == 'catalog':
        if not selection.get('model'):
            missing('target.model', 'target.model is empty, so no catalog model is selected.',
                    'List the candidate models with ' + _listing(task) + ', then set target.model to the model ID '
                    'of one listed row.')
        if execution != 'authored' and not selection.get('service'):
            missing('target.service', 'target.service is empty, so no offering of the model receives this request.',
                    'Set target.service to ' + OFFERINGS + '.')
    elif kind == 'acquired':
        if execution != 'authored':
            missing('target.kind', 'target.kind is "acquired", and a supplied model definition targets authored '
                    'text only.', 'Select the image interface at target.kind instead: ' + CATALOG_TARGET +
                    ' for a catalog offering, or {"kind": "external", "model": ...} with acquired evidence in an '
                    'external task.')
        if not selection.get('model_file'):
            missing('target.model_file', 'target.model_file is empty, so no acquired model definition is selected.',
                    'Set target.model_file to the Studio path of the acquired model definition JSON, the file that '
                    'scripts/execution_routes.py read --model-file reads.')
    else:
        if execution != 'external':
            missing('target.kind', 'target.kind is "external", and an evidenced external interface needs an '
                    'external task.', 'Select a catalog target at target.kind for this ' + str(execution) +
                    ' task: ' + CATALOG_TARGET + ' with ' + OFFERINGS + '.')
        model = selection.get('model')
        if not isinstance(model, dict):
            missing('target.model', 'target.model is null, so the external interface is not identified.',
                    'Set target.model to {"requested": NAME, "target": {"service": SERVICE, "model_identifier": '
                    'IDENTIFIER, "operation": OPERATION}, "evidence": {"path": FILE, "locator": SECTION}} '
                    'from the acquired provider evidence. The selected catalog record supplies its prompt '
                    'guidance. For an unlisted interface, include prompt_input only when acquired evidence '
                    'supports it; absent guidance stays unresolved without blocking text preparation. '
                    'An evidenced tag-based input also names prompt_dialect.', INTERFACE_GUIDE)
        else:
            if set(model) - {'requested', 'target', 'evidence', 'prompt_input', 'prompt_dialect'}:
                raise ValueError('external target model contains derived or unknown fields')
            for field, value in EXTERNAL_MODEL_FIELDS.items():
                if model.get(field) is None:
                    missing('target.model.' + field, 'target.model.' + field + ' is null.',
                            'Set target.model.' + field + ' to ' + value + '.', INTERFACE_GUIDE)
            target = model.get('target')
            if not isinstance(target, dict):
                missing('target.model.target', 'target.model.target is null, so the external call has no '
                        'service, model identifier or operation.',
                        'Set target.model.target to {"service": SERVICE, "model_identifier": IDENTIFIER, '
                        '"operation": OPERATION} as the provider evidence names them.', INTERFACE_GUIDE)
            else:
                for field, label in EXTERNAL_TARGET_FIELDS.items():
                    if not target.get(field):
                        missing('target.model.target.' + field, 'target.model.target.' + field + ' is empty.',
                                'Set target.model.target.' + field + ' to the ' + label +
                                ' that the provider evidence names.', INTERFACE_GUIDE)
    return result


class SharedRuntime:
    """One inspection's current pack runtime, acquired when a target first needs it.

    The inspection owns this value. Its drafts resolve their targets against
    one acquisition of the selected packs; another inspection acquires again.
    """

    def __init__(self):
        self._runtime = None

    def get(self):
        if self._runtime is None:
            self._runtime = _runtime(None)
        return self._runtime


def _runtime(source):
    if isinstance(source, SharedRuntime):
        return source.get()
    if source is not None:
        return source
    from catalog_retrieval.runtime import load_pack_catalog, selected_pack_settings
    from runtime_snapshot import CompileRuntime
    return CompileRuntime.from_catalog(load_pack_catalog(), selected_pack_settings())


def _resolve(selection: dict, task: dict, root: Path, reader, source):
    from model_contract import select_offering
    from model_prompt_input import resolve_prompt_input
    kind = selection['kind']
    if kind == 'catalog':
        import generation_payload_builder as builder
        source = _runtime(source)
        if task['execution'] == 'dispatcher':
            resolved = builder.resolve_target(selection['model'], selection['service'], source=source)
        elif task['execution'] == 'external' or selection.get('service') is not None:
            resolved = builder.resolve_package_target(selection['model'], selection.get('service'), source=source)
            # A catalog offering with a registered transport already owns the
            # operation names. External hosts use the same service contract;
            # they do not have to transcribe its wire operation by hand.
            if task['execution'] == 'external':
                try:
                    resolved = builder.resolve_target(selection['model'], selection.get('service'), source=source)
                except (ValueError, OSError, KeyError, ImportError):
                    # A catalog entry need not have a local transport. Its
                    # external interface remains available with explicit
                    # acquired operation evidence.
                    pass
        else:
            model_id, record = builder._selected_model(selection['model'], source)
            resolved = AcquiredTarget(model_id, copy.deepcopy(record), model_space=source.model_space(model_id))
        return resolved, source
    if kind == 'acquired':
        record = reader.json(reader.select(selection['model_file']))
        c.text(record.get('id'), 'acquired model identity')
        resolve_prompt_input(record)
        offering = select_offering(record, selection['service']) if selection.get('service') is not None else None
        return AcquiredTarget(record['id'], record, offering), None if isinstance(source, SharedRuntime) else source
    model = copy.deepcopy(selection['model'])
    evidence = model['evidence']
    selected = reader.select(evidence['path'])
    if evidence.get('sha256') is not None and evidence['sha256'] != selected['sha256']:
        raise ValueError('selected external model evidence changed')
    model['evidence'] = {**selected, 'locator': c.text(evidence['locator'], 'external model evidence locator')}
    source = _runtime(source)
    from image_input import _model_contract
    with source.using():
        model.update(catalog_status='missing', catalog_model=None)
        record, offering = _model_contract(model)
    return AcquiredTarget(record['id'], record, offering, external_model=model), source


def _knowledge(resolved, selection: dict, *, validation_choices=None, choices=None, reader=None) -> dict:
    """Expose the current target choices. The stage reading displays the original model card and guides."""
    from model_prompt_input import resolve_prompt_input
    from request_validation import target_readiness
    record = resolved.model
    prompt_input = resolve_prompt_input(record)
    knowledge = {'model': resolved.model_id, 'service': selection.get('service'),
                 'parameter_schema': copy.deepcopy(resolved.parameter_schema),
                 'readiness': target_readiness(resolved, choices=validation_choices),
                 'prompt_input': prompt_input, 'prompt_dialect': record.get('prompt_dialect'),
                 'requires_vocabulary_search': prompt_input['mode'] == 'tag-based', 'assessment': None}
    if record.get('authoring_policy'):
        from model_authoring_policy import guidance, resolve
        knowledge['authoring_policy'] = guidance(resolve(record))
    if choices is not None:
        import production_target_geometry
        if record.get('operation_kind') == 'upscale':
            knowledge['upscale'] = production_target_geometry.upscale(resolved, choices, reader)
        else:
            knowledge['geometry'] = production_target_geometry.geometry(resolved, selection, choices)
    assessment = selection.get('assessment')
    if assessment is not None:
        import model_suitability
        required = {'use_cases', 'mode'}
        if assessment.get('mode') != 'text-to-image':
            required.add('reference_count')
        c.exact(assessment, required | ({'operation', 'reference_count'} & set(assessment)),
                'target assessment conditions')
        offerings = [resolved.offering] if resolved.offering else record.get('offerings') or [None]
        knowledge['assessment'] = [model_suitability.assess(record, offering, **assessment)
                                   for offering in offerings]
    return knowledge


def _external_model(selection: dict, resolved, out_dir: str, files: dict) -> dict:
    if selection['kind'] == 'external':
        value = copy.deepcopy(resolved.external_model)
        value.update(catalog_status='defined' if resolved.offering is not None else 'missing',
                     catalog_model=resolved.model_id if resolved.offering is not None else None)
        return value
    offering = resolved.offering
    if offering is None:
        raise ValueError('an image target needs one selected offering')
    from model_prompt_input import resolve_prompt_input
    raw = c.encoded(resolved.model)
    files['target/model.json'] = raw
    operation = selection.get('operation')
    if resolved.transport is not None:
        known = resolved.transport.OPERATIONS.get(resolved.model.get('operation_kind', 'generation'))
        if operation and known and operation != known:
            raise ValueError('the selected operation differs from the catalog service transport')
        operation = operation or known
    if not operation:
        raise ValueError('the external wire operation remains unselected')
    value = {'requested': resolved.model_id, 'catalog_status': 'defined', 'catalog_model': resolved.model_id,
        'target': {'service': offering['service'], 'model_identifier': offering['model_identifier'], 'operation': operation},
        'evidence': {'path': (Path(out_dir) / 'target/model.json').as_posix(),
                     'sha256': c.digest(raw), 'locator': 'The selected canonical model record.'},
        'prompt_input': copy.deepcopy(resolve_prompt_input(resolved.model))}
    if resolved.model.get('prompt_dialect') is not None:
        value['prompt_dialect'] = resolved.model['prompt_dialect']
    return value


def project(choices: dict, task: dict, root: Path, reader, out_dir: str, source=None) -> dict:
    """Project one current target into copied builder inputs and exact local files.

    Returned files use paths relative to ``out_dir``. The caller makes these
    bytes available to downstream reference builders through its staging owner.
    Generic source content, decisions, prompt bytes and permissions are kept.
    """
    choices, task = copy.deepcopy(choices), copy.deepcopy(task)
    result = {'task': task, 'choices': choices, 'files': {}, 'unresolved': [],
              'resolved_target': None, 'knowledge': None}
    external = choices.get('external')
    if task.get('execution') == 'external' and isinstance((external or {}).get('image_input'), str):
        from production_external_inputs import read_selection
        try:
            external, _ = read_selection(external, reader, root)
            choices['external'] = external
            prior = extract(copy.deepcopy(task), {'task': copy.deepcopy(task)}, external)
            if choices.get('target') is None:
                choices['target'] = prior
            elif choices['target'].get('kind') == 'external' and prior and prior.get('reference_model') is not None:
                choices['target'].setdefault('reference_model', prior['reference_model'])
        except (ValueError, OSError, KeyError, TypeError) as exc:
            result['unresolved'].append(choice_required('external.image_input', 'selection-evidence-required',
                'The image-input plan selected at external.image_input cannot be opened: ' + str(exc),
                'Set external.image_input to the Studio path of an image-input plan whose external_request.file '
                'names its saved request and whose recorded hashes match the current files, or replace the '
                'selector with the editable plan object.', REFERENCE_GUIDE))
            return result
    selected = choices.get('target')
    result['unresolved'] = unresolved(selected, task)
    if selected is None and task.get('execution') == 'authored':
        owned_task = (choices.get('authoring') or {}).get('task') or {}
        for declaration in (task.get('authored'), owned_task.get('authored')):
            if isinstance(declaration, dict):
                declaration.pop('target', None)
    if result['unresolved'] or selected is None:
        return result
    try:
        acquisition = selected
        if selected['kind'] == 'external':
            evidence = selected['model'].get('evidence')
            pins = (external or {}).get('source_files') or {}
            if isinstance(evidence, dict) and evidence.get('sha256') is None and evidence.get('path') in pins:
                acquisition = copy.deepcopy(selected)
                acquisition['model']['evidence']['sha256'] = pins[evidence['path']]
        resolved, source = _resolve(acquisition, task, root, reader, source)
        with source.using() if source is not None else nullcontext():
            result['knowledge'] = _knowledge(resolved, selected, validation_choices=choices.get('validation'),
                                             choices=choices, reader=reader)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result['unresolved'].append(choice_required('target', 'target-evidence-required',
            'target does not resolve to a usable model and offering: ' + str(exc),
            'Correct target so that it resolves: a catalog model ID and one of its offering services, which '
            'scripts/render_contract.py model --model MODEL_ID --service SERVICE prints when they resolve; an '
            'acquired model_file that exists; or external evidence whose recorded sha256 matches its current '
            'file, or a newly selected evidence file.', TARGET_GUIDE))
        return result
    result['resolved_target'] = resolved
    authored = choices.get('authoring')
    if authored is not None and not isinstance(authored, dict):
        raise ValueError('editable authoring content must be an object')
    has_authoring = authored is not None
    authored = authored if has_authoring else {}
    execution, route = task['execution'], task['route']
    owned_task = authored.setdefault('task', {})
    if resolved.model.get('prompt_dialect') and 'prompt-dialect' not in task.get('features', []):
        task['features'] = [*task.get('features', []), 'prompt-dialect']
        if has_authoring:
            owned_task['features'] = task['features'].copy()
    if execution == 'authored':
        field = 'model_file' if selected['kind'] == 'acquired' else 'model'
        target = {field: selected[field] if field == 'model_file' else resolved.model_id,
                  **{key: copy.deepcopy(selected[key]) for key in AUTHORED_FIELDS if key in selected}}
        if selected.get('service') is not None:
            target['service'] = selected['service']
        task.setdefault('authored', {})['target'] = copy.deepcopy(target)
        owned_task.setdefault('authored', {})['target'] = target
    elif execution == 'dispatcher':
        if resolved.offering is None:
            result['unresolved'].append(choice_required('target.service', 'target-selection-required',
                'No offering of the selected model is selected for this dispatcher request.',
                'Set target.service to ' + OFFERINGS + '.', TARGET_GUIDE))
            return result
        if route == 'upscale':
            if has_authoring and not isinstance(authored.get('upscale'), dict):
                result['unresolved'].append(choice_required('authoring.upscale', 'authored-choice-required',
                    'authoring.upscale is null, so this dispatcher upscale selects no source image, scale or controls.',
                    'Draft the enlargement with scripts/production_workflow.py draft-inputs --route upscale '
                    '--source-image IMAGE --scale FACTOR (or --source-run RUN --source-candidate CANDIDATE) into a '
                    'new --out-dir, or set authoring.upscale to {"source": IMAGE_PATH, "scale_factor": FACTOR, '
                    '"settings": {}, "guidance_prompt": null, "render_intent": {"artifact_type": "render-intent", '
                    '"execution_mode": "upscale"}}.',
                    {'document_path': 'references/adapters/upscale.md#prepare-the-exact-input'}))
                return result
            if has_authoring:
                authored['upscale']['model'] = resolved.model_id
            task.setdefault('upscale', {})['service'] = resolved.offering['service']
            owned_task.setdefault('upscale', {})['service'] = resolved.offering['service']
        else:
            for generation in (authored.setdefault('generation', {}), task.setdefault('generation', {})):
                generation.update(model=resolved.model_id, service=resolved.offering['service'])
    for specification in _specifications(authored):
        specification['target_model'] = resolved.model_id
    external = choices.get('external')
    needs_binding = execution == 'external' or any(isinstance(value.get('image_input'), dict)
        for value in _reference_choices(authored, external))
    if needs_binding:
        try:
            model = _external_model(selected, resolved, out_dir, result['files'])
        except (ValueError, KeyError) as exc:
            result['unresolved'].append(choice_required('target', 'target-evidence-required',
                'target cannot bind the external request: ' + str(exc),
                'Select target.service for one offering of a catalog model. When no registered transport '
                'declares its operation, supply target.operation from the external wire contract.', INTERFACE_GUIDE))
            return result
        for references in _reference_choices(authored, external):
            if isinstance(references.get('image_input'), dict):
                references['image_input']['model'] = copy.deepcopy(model)
        if execution == 'external':
            from production_external_inputs import derive_host_choices
            external = derive_host_choices(external, resolved, out_dir, result['files'],
                                           upscale=authored.get('upscale') if route == 'upscale' else None)
            choices['external'] = external
            plan = (external or {}).get('image_input')
            if isinstance(plan, dict):
                plan['model'] = model
                binding = plan.get('external_request')
                vocabulary = selected.get('vocabulary_record')
                from model_prompt_input import resolve_prompt_input
                tagged = resolve_prompt_input(model)['mode'] == 'tag-based'
                if tagged and isinstance(binding, dict):
                    current = binding.get('vocabulary_record')
                    if vocabulary is None and current is None:
                        result['unresolved'].append(choice_required(
                            'target.vocabulary_record', 'selection-required',
                            'The selected tag input has no settled vocabulary record.',
                            'Search the exact prompt and negative with prompt_retrieval.py --search-vocabulary, '
                            'resolve any open choices, then follow its settle action and set '
                            'target.vocabulary_record to the output path in this Studio.', REFERENCE_GUIDE))
                    elif vocabulary is not None and current is not None and (
                            not isinstance(current, dict) or current.get('path') != vocabulary):
                        result['unresolved'].append(choice_required(
                            'target.vocabulary_record', 'current-judgment-required',
                            'The target and external request select different vocabulary records.',
                            'Select the intended record once at target.vocabulary_record and remove '
                            'the conflicting external_request.vocabulary_record.', REFERENCE_GUIDE,
                            cause='conflicting-vocabulary-selection'))
                    elif vocabulary is not None and current is None:
                        binding['vocabulary_record'] = {'path': vocabulary, 'locator': 'whole'}
            else:
                from production_external_inputs import plan_required
                result['unresolved'].append(plan_required())
            delivery = (external or {}).get('reference_delivery')
            if isinstance(delivery, dict):
                delivery['target_model'] = (resolved.model_id if selected['kind'] == 'catalog'
                                            else selected.get('reference_model'))
                if delivery['target_model'] is None:
                    from production_reference_inputs import _authored_rows
                    if _authored_rows(delivery['choices']):
                        result['unresolved'].append(choice_required('target.reference_model',
                            'target-selection-required',
                            'target.reference_model is empty, so no catalog model prepares the canonical '
                            'references of this external interface.',
                            'Set target.reference_model to the catalog model ID that prepares the canonical '
                            'reference set for this external interface.', REFERENCE_GUIDE))
    return result
