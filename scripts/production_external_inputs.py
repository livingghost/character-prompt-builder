"""Materialize authored external inputs through the shared image-input owner.

The authored reference owns its use and actual uploaded value. This module
derives the request's media positions and file bindings without performing an
upload, selecting a provider, or inventing evidence of an external effect.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
from typing import Any

import execution_contract as c
import image_input
from model_prompt_input import uses_tag_input
import request_contract as rc
from production_diagnostics import choice_required

FIELDS = frozenset({'image_input', 'request', 'media_slots', 'source_files', 'source_uploads', 'reference_delivery'})
REQUEST_FIELDS = ('model_field', 'prompt_field', 'negative_field', 'count_field', 'operation_field')
LOCAL_TRANSPORT_KEYS = frozenset({'local_file'})
UPLOADED_TRANSPORT_KEYS = frozenset({'value', 'evidence'})
TRANSPORT_LOCATION_KEYS = frozenset({'field'})
UPLOADED_TRANSPORT_OPTIONAL = frozenset({'field', 'uploaded_file'})
# The section that explains the editable request, its media choices and their upload evidence.
REQUEST_GUIDE = {'document_path': 'references/runtime/production-external-inputs.md#edit-the-request-and-media-choices'}


def template(*, tags: bool = False) -> dict:
    """Leave the model, native interface and real evidence explicitly unselected."""
    if tags:
        return {'image_input': None, 'request': None, 'source_files': {}}
    return {'image_input': None, 'request': None, 'media_slots': [],
            'source_files': {}, 'source_uploads': [], 'reference_delivery': None}


def transport_contract() -> dict:
    """Describe the editable transport fields owned by this request builder."""
    return {'validator_source': 'scripts/production_external_inputs.py:build',
        'representations': [
            {'required_keys': sorted(LOCAL_TRANSPORT_KEYS), 'optional_keys': sorted(TRANSPORT_LOCATION_KEYS),
             'template': {'local_file': True}},
            {'required_keys': sorted(UPLOADED_TRANSPORT_KEYS), 'optional_keys': sorted(UPLOADED_TRANSPORT_OPTIONAL),
             'template': {'value': None, 'evidence': {'path': None, 'locator': None}, 'uploaded_file': None}}],
        'field_meaning': 'field is the actual native media path, expressed as object keys and array indices.',
        'upload_record_owner': 'record-external-upload derives value, evidence and uploaded_file from the actual saved response and pinned carrier.',
        'remaining_checks': 'The request builder checks actual source bytes, reference scope, provider mappings and upload evidence together.'}


def upload_actions(root: Path, choices_path: str, reference: str, carrier: str,
                   carrier_sha256: str, *, offset: int = 0) -> dict:
    """Derive exact local actions for an authored carrier and its real response."""
    from cli_invocation import python_argv, shown
    c.text(reference, 'external reference id')
    c.sha(carrier_sha256)
    response = (Path(choices_path).parent / 'uploads' /
        (c.content_id({'reference': reference, 'carrier_sha256': carrier_sha256}) + '.json')).as_posix()
    common = ['--root', str(root), '--choices', choices_path, '--reference', reference,
              '--carrier', carrier, '--carrier-sha256', carrier_sha256]

    def action(command, arguments, reason):
        argv = python_argv(Path(__file__).resolve().parents[1] / 'scripts/production_workflow.py',
                           command, *common, *arguments)
        return {'operation': command, 'command': command, 'argv': argv, 'shown': shown(argv),
                'reason': reason, 'external_effect': False}

    return {'reference': reference, 'carrier': carrier, 'carrier_sha256': carrier_sha256,
        'response_file': response,
        'payload_action': action('external-upload-payload', ['--offset', str(offset)],
            'Read the next exact carrier bytes for the selected provider upload.'),
        'record_action': action('record-external-upload', ['--response', response],
            'After the actual provider upload, save its unaltered response at response_file and record it with this action.'),
        'host_step': 'Use the actual upload interface from the selected provider evidence. Save the complete returned response at response_file. The record action derives the returned media value and file bindings.'}


def direct_reference_source(choices: dict, reference: dict, index: int) -> dict | None:
    """Resolve a direct carrier through its existing editable source owner."""
    if (choices.get('external') or {}).get('reference_delivery') is not None:
        return None
    if reference.get('id') == 'upscale-source':
        return {'file': ((choices.get('authoring') or {}).get('upscale') or {}).get('source'),
                'choices_pointer': '/authoring/upscale/source'}
    return {'file': reference.get('file'),
            'choices_pointer': '/external/image_input/references/' + str(index) + '/file'}


def registered_host_fields(target) -> dict | None:
    """The selected offering's mapping, when the transport supplies one."""
    mapper = getattr(target.transport, 'external_host_fields', None)
    if not callable(mapper) or target.offering is None:
        return None
    return mapper(target.model, target.offering, target.parameter_schema)


def host_output_count(target, fields: dict, request: Any) -> tuple[int, str]:
    """Resolve the editable native count or the current operation's default."""
    count_field = fields['count_field']
    if target.model.get('operation_kind') == 'upscale':
        return fields['count'], 'upscale'
    from candidate_quantity import default_count, positive_count
    if count_field is not None and rc.present(request, count_field):
        location = 'external.request' + ''.join(f'[{json.dumps(part)}]' for part in count_field)
        return positive_count(rc.get(request, count_field), label=location), 'native-request'
    return default_count(requested=None, is_new_generation=True), 'new-generation-default'


def derive_host_choices(selection: dict | None, target, out_dir: str, files: dict,
                        *, upscale: dict | None = None) -> dict | None:
    """Project known host fields while preserving authored controls and sources.

    Only a registered transport that explicitly supplies a host mapping can
    make this projection. The exact offering schema is captured beside the
    generated model evidence. Upload values and reference uses remain actual
    authored choices, and incomplete profiles retain the ordinary manual path.
    """
    if not isinstance(selection, dict) or isinstance(selection.get('image_input'), str):
        return selection
    fields = registered_host_fields(target)
    if fields is None:
        return selection
    result = copy.deepcopy(selection)
    plan = result.get('image_input')
    if plan is None:
        plan = {'artifact_type': 'image-input-plan', 'external_request': None}
        if not uses_tag_input(target.model):
            plan['references'] = []
        result['image_input'] = plan
    if not isinstance(plan, dict):
        return result
    if plan.get('external_request') is not None:
        # A manual mapping may fill an unknown interface, but cannot remap a
        # field whose path is fixed by the selected provider contract.
        from candidate_quantity import validate_count_field
        validate_count_field(plan['external_request'].get('count_field'),
                             fields.get('count_field'), known=True)
        return result
    media_field = fields.pop('media_field')
    media_array = fields.pop('media_array')
    fields['count'], _ = host_output_count(target, fields, result.get('request'))
    if target.parameter_schema is not None:
        raw = c.encoded(target.parameter_schema)
        name = 'target/provider-schema.json'
        files[name] = raw
        fields['schema'] = {'path': (Path(out_dir) / name).as_posix(), 'pointer': ['schema']}
    plan['external_request'] = fields
    request = result.get('request')
    if request is None:
        request = {}
        result['request'] = request
    if not isinstance(request, dict):
        return result
    if upscale is not None and target.model.get('operation_kind') == 'upscale':
        source, scale = upscale.get('source'), upscale.get('scale_factor')
        if source is not None:
            existing = plan.get('references') or []
            if len(existing) > 1 or (existing and existing[0].get('id') != 'upscale-source'):
                raise ValueError('an upscale has exactly one selected source image')
            transport = copy.deepcopy(existing[0].get('transport')) if existing else None
            plan['references'] = [{'id': 'upscale-source', 'role': 'upscale-source', 'file': source,
                'use_for': ['source image for enlargement'], 'do_not_transfer': [], 'transport': transport}]
        if source is not None and scale is not None:
            import dispatch_runtime
            import production_compiler
            import render_contract_lib
            declaration = {**upscale, 'model': target.model_id}
            production_compiler.require_upscale_target(target.model_id, target.model, declaration)
            settings = dispatch_runtime.mapped_settings(target.model, target.offering, upscale.get('settings') or {})
            scale_key = (target.offering.get('parameter_keys') or {}).get('scale')
            if not scale_key:
                raise ValueError('the selected upscale offering does not declare its scale field')
            dispatch_runtime.require_guidance_key(target.offering, upscale.get('guidance_prompt'))
            render_contract_lib.compile_contract(target.model, target.offering, upscale['render_intent'],
                {**settings, scale_key: scale}, prompt=upscale.get('guidance_prompt') or '', reference_count=1)
            rc.put(request, rc.path_parts(scale_key), scale)
            for key, value in settings.items():
                rc.put(request, rc.path_parts(key), value)
            if upscale.get('guidance_prompt'):
                field = (target.offering.get('request_keys') or {}).get('guidance prompt', [None])[0]
                if field:
                    rc.put(request, rc.path_parts(field), upscale['guidance_prompt'])
    references = plan.get('references')
    if not isinstance(references, list) or not references or media_field is None:
        return result
    if not media_array and len(references) != 1:
        # Never squeeze several images into a scalar provider field.
        return result
    if media_array and not rc.present(request, media_field):
        rc.put(request, media_field, [])
    for index, reference in enumerate(references):
        transport = reference.get('transport') if isinstance(reference, dict) else None
        if isinstance(transport, dict) and 'field' not in transport:
            transport['field'] = [*media_field, index] if media_array else list(media_field)
    return result


def restore_host_upscale(choices: dict, saved_plan: dict, saved_request: dict, target) -> None:
    """Reopen an existing mapped upscale from its captured request and image."""
    model = saved_plan.get('model') or {}
    if (model.get('catalog_status') != 'defined' or
            c.digest(c.encoded(target.model)) != (model.get('evidence') or {}).get('sha256') or
            target.model.get('operation_kind') != 'upscale'):
        return
    fields = registered_host_fields(target)
    saved_external = saved_plan.get('external_request') or {}
    rows = saved_plan.get('references') or []
    mappings = saved_external.get('reference_fields') or []
    if (fields is None or fields.get('media_array') or fields.get('prompt_field') is not None
            or saved_external.get('prompt_field') is not None or len(rows) != 1 or len(mappings) != 1
            or mappings[0].get('field') != fields.get('media_field')):
        return
    offering = target.offering
    factor = (offering.get('parameter_keys') or {}).get('scale')
    if not factor or not rc.present(saved_request, rc.path_parts(factor)):
        return
    settings = {}
    for name, key in (offering.get('setting_keys') or {}).items():
        field = rc.path_parts(key)
        if rc.present(saved_request, field):
            settings[name] = copy.deepcopy(rc.get(saved_request, field))
    editable = choices['external']
    references = editable['image_input']['references']
    if len(references) != 1:
        return
    choices['authoring']['upscale'] = {'source': references[0]['file'], 'model': target.model_id,
        'scale_factor': rc.get(saved_request, rc.path_parts(factor)), 'settings': settings,
        'guidance_prompt': None,
        'render_intent': {'artifact_type': 'render-intent', 'execution_mode': 'upscale'}}
    request = editable['request']
    for path in (fields.get('model_field'), fields.get('media_field'), fields.get('count_field')):
        if path is not None and rc.present(request, path):
            rc.remove(request, path)
    editable['media_slots'] = []
    editable['image_input']['external_request'] = None


def upload_payload(root: Path, choices_path: str, reference: str, carrier_file: str, *,
                   offset: int = 0, carrier_sha256: str | None = None) -> dict:
    """Read a bounded part of one selected carrier for an external host upload.

    Chunk boundaries are base64-safe. Each read rechecks the entire content
    digest, so a host can assemble one exact media value without printing it
    or uploading a mixture of revisions. This operation sends nothing.
    """
    import base64
    from production_evidence import image_presentation
    from production_store import stable_read
    from private_state import assert_public_path
    from production_inputs import read_choices

    root = c._root(root)
    choices = read_choices(c.load(c.local(root, choices_path)), file=choices_path, root=root)
    external = choices.get('external') or {}
    plan = external.get('image_input')
    rows = [row for row in (plan.get('references') or []) if row.get('id') == reference] if isinstance(plan, dict) else []
    if len(rows) != 1:
        raise ValueError('select one current external reference before acquiring its carrier')
    if type(offset) is not int or offset < 0 or offset % 3:
        raise ValueError('upload chunk offset must be a nonnegative multiple of three')
    selected = Path(carrier_file)
    assert_public_path(selected)
    selected = selected if selected.is_absolute() else c.local(root, carrier_file)
    raw = stable_read(selected, carrier_file)
    digest = c.digest(raw)
    if carrier_sha256 is not None and digest != c.sha(carrier_sha256):
        raise ValueError('the selected carrier changed while its upload payload was acquired')
    if offset > len(raw):
        raise ValueError('upload chunk offset exceeds the selected carrier size')
    source_owner = direct_reference_source(choices, rows[0], plan['references'].index(rows[0]))
    original = source_owner.get('file') if source_owner is not None else None
    if original is not None and external.get('reference_delivery') is None:
        expected = stable_read(c.local(root, original), original)
        if c.digest(expected) != digest:
            raise ValueError('the carrier differs from the currently selected source image')
    presentation = image_presentation(raw)
    end = min(offset + 49152, len(raw))
    navigation = upload_actions(root, choices_path, reference, carrier_file, digest)
    next_action = (upload_actions(root, choices_path, reference, carrier_file, digest,
                                 offset=end)['payload_action'] if end < len(raw) else None)
    return {'reference': reference, 'carrier': carrier_file, 'carrier_sha256': digest,
            'size': len(raw), 'media_type': presentation['media_type'], 'offset': offset,
            'next_offset': end if end < len(raw) else None,
            'base64': base64.b64encode(raw[offset:end]).decode('ascii'), 'external_effect': False,
            'next_action': next_action, 'response_file': navigation['response_file'],
            'record_action': navigation['record_action'], 'host_step': navigation['host_step']}


def record_upload(root: Path, choices_path: str, reference: str, carrier_file: str,
                  response_file: str, value_pointer: list | None, carrier_sha256: str) -> dict:
    """Attach an already returned upload value to its selected editable source.

    The host has already made the call and saved its unaltered response. This
    operation makes no remote call. The expected digest is captured before the
    host upload and prevents a later changed file from inheriting that result.
    """
    from production_draft_mutation import update_draft
    from production_store import stable_read
    from private_state import assert_public_path
    import uuid

    c.text(reference, 'external reference id')
    c.text(carrier_file, 'uploaded carrier path')
    c.sha(carrier_sha256)
    if value_pointer is not None:
        rc._path(value_pointer)

    def returned_value(document):
        if isinstance(document, dict) and document.get('isError') is True:
            raise ValueError('the saved host response reports an upload error')
        if value_pointer is not None:
            return (rc.get(document, value_pointer), '$' + ''.join(
                '[' + json.dumps(part, ensure_ascii=False) + ']' for part in value_pointer))
        found = []

        def visit(value, locator):
            if isinstance(value, dict):
                for key, item in value.items():
                    child = locator + '[' + json.dumps(key, ensure_ascii=False) + ']'
                    if key == 'mediaUUID' and isinstance(item, str):
                        found.append((item, child))
                    else:
                        visit(item, child)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    visit(item, locator + '[' + str(index) + ']')
            elif isinstance(value, str):
                # MCP tools may wrap the provider JSON in a short textual
                # preface such as "Media stored:". Decode the actual object,
                # rather than scraping a UUID-shaped substring from prose.
                decoder = json.JSONDecoder()
                for offset, character in enumerate(value):
                    if character not in '{[':
                        continue
                    try:
                        decoded, _ = decoder.raw_decode(value[offset:])
                    except ValueError:
                        continue
                    visit(decoded, locator + ' (decoded JSON at character ' + str(offset) + ')')
                    break

        visit(document, '$')
        unique = {value for value, _ in found}
        if len(unique) != 1:
            raise ValueError('the saved upload response must contain one unambiguous mediaUUID; '
                             'supply a value pointer when its actual representation differs')
        return found[0]

    def transform(choices, basis, reader):
        external = choices.get('external') or {}
        plan = external.get('image_input')
        if not isinstance(plan, dict):
            raise ValueError('select the editable external image-input plan first')
        rows = [row for row in plan.get('references', []) if row.get('id') == reference]
        if len(rows) != 1:
            raise ValueError('the selected external reference must identify one current row')
        selected = Path(carrier_file)
        if selected.is_absolute():
            assert_public_path(selected)
            raw = stable_read(selected, carrier_file)
        else:
            raw = reader.read(reader.select(carrier_file))
        digest = c.digest(raw)
        if digest != carrier_sha256:
            raise ValueError('the uploaded carrier changed since the host acquired its bytes')
        from production_evidence import inspect
        inspect(raw, 'image')
        response = reader.select(response_file)
        value, locator = returned_value(reader.json(response))
        c.text(value, 'returned provider media value')
        if value_pointer is None:
            try:
                if str(uuid.UUID(value)) != value.lower():
                    raise ValueError
            except (ValueError, AttributeError):
                raise ValueError('the returned mediaUUID must be a canonical UUID') from None
        transport = {'value': value, 'evidence': {'path': response_file, 'locator': locator},
                     'uploaded_file': carrier_file}
        prior = rows[0].get('transport')
        if isinstance(prior, dict) and 'field' in prior:
            transport['field'] = copy.deepcopy(prior['field'])
        rows[0]['transport'] = transport
        witnesses = external.setdefault('source_uploads', [])
        witness = {'carrier_sha256': digest, 'evidence_sha256': response['sha256'],
                   'locator': locator, 'value': value}
        if witness not in witnesses:
            witnesses.append(witness)
        return choices, basis, {'reference': reference, 'carrier_sha256': digest,
                                'response_sha256': response['sha256'], 'value': value}

    return update_draft(root, choices_path, transform, operation='record-external-upload')


def plan_required() -> dict:
    """The unanswered image-input plan of an external request."""
    return choice_required('external.image_input', 'selection-required',
        'external.image_input is null, so this external request selects no image-input plan.',
        'Set external to {"image_input": PATH} naming an existing image-input plan file, or write the editable '
        'plan at external.image_input: its references (id, role, file, use_for, do_not_transfer and transport) '
        'and its external_request (prompt_field, model_field, operation_field, count_field and count); '
        'choices.target supplies its model.', REQUEST_GUIDE)


def unresolved(selection: Any) -> list[dict]:
    if selection is None:
        return []
    if not isinstance(selection, dict):
        raise ValueError('external choices must be an object')
    if isinstance(selection.get('image_input'), str):
        c.exact(selection, {'image_input'}, 'external input file selection')
        return []
    if set(selection) != {'request', 'image_input', 'source_files'}:
        c.exact(selection, set(FIELDS), 'external input choices')
    result = []

    def required(value, field, message, required_action):
        if value is None:
            result.append(choice_required('external.' + field, 'selection-required', message, required_action,
                                          REQUEST_GUIDE))

    plan = selection['image_input']
    if plan is None:
        result.append(plan_required())
    required(selection['request'], 'request', 'external.request is null, so the native request controls are '
             'not selected.', 'Set external.request to the provider\'s native request object or array with its '
             'independent controls; the builder writes its prompt, model, operation, count and media fields '
             'from the delivery, choices.target and the image-input plan.')
    if plan is not None and not isinstance(plan, dict):
        raise ValueError('external image_input must contain the selected plan')
    if isinstance(plan, dict):
        required(plan.get('external_request'), 'image_input.external_request',
                 'external.image_input.external_request is null, so the plan names no request fields.',
                 'Set external.image_input.external_request to the request field paths of the saved request: '
                 'prompt_field, model_field or model_identity, operation_field, count_field, negative_field for '
                 'tag input, the expected count and an optional acquired schema.')
        for index, row in enumerate(plan.get('references', []) if selection.get('reference_delivery') is None else []):
            transport = row.get('transport')
            field = f'image_input.references.{index}.transport'
            required(transport, field, f'external.{field} is null, so reference {index} has no delivery transport.',
                     f'Set external.{field} to {{"local_file": true}} when the host accepts a local file; otherwise '
                     "upload the selected carrier through the service's actual upload operation and use "
                     '{"value": RETURNED_MEDIA_VALUE, "evidence": {"path": SAVED_RESPONSE_FILE, "locator": SECTION}}. '
                     'Add "field" when the request has more than one media array.')
            if isinstance(transport, dict) and transport.get('local_file') is not True:
                required(transport.get('value'), field + '.value', f'external.{field}.value is null.',
                         f'Set external.{field}.value to the media value that the provider returned for the '
                         'uploaded reference file.')
                required(transport.get('evidence'), field + '.evidence', f'external.{field}.evidence is null.',
                         f'Set external.{field}.evidence to {{"path": SAVED_RESPONSE_FILE, "locator": SECTION}}: '
                         'the saved upload response that returned the transport value.')
    return result


def media_location_diagnostics(selection: Any, *, root: Path | None = None,
                               choices_path: str | None = None) -> list[dict]:
    """Locate undeclared native arrays of direct editable reference rows.

    The request builder can write an object leaf and rebuild a declared media
    array. It cannot invent the enclosing native array or operation records.
    Inspect only explicit field mappings; do not infer a provider's interface,
    assign a missing reference field, or change unrelated native controls.
    """
    if not isinstance(selection, dict):
        return []
    if selection.get('reference_delivery') is not None:
        # The canonical source choices own current references. Transport rows
        # can intentionally outlive a deleted source; their current carriers
        # and media fields are resolved and checked by the shared materializer.
        return []
    plan, request = selection.get('image_input'), selection.get('request')
    if not isinstance(plan, dict) or not isinstance(request, (dict, list)):
        return []
    references = plan.get('references')
    if not isinstance(references, list):
        return []

    def pointer(parts):
        return ''.join('/' + str(part).replace('~', '~0').replace('/', '~1') for part in parts)

    result = []
    for index, reference in enumerate(references):
        if not isinstance(reference, dict) or not isinstance(reference.get('transport'), dict):
            continue
        path = reference['transport'].get('field')
        if not isinstance(path, list) or not path:
            continue
        try:
            rc._path(path)
        except ValueError:
            # The request contract owns malformed field paths.
            continue
        for offset, part in enumerate(path):
            if type(part) is not int:
                continue
            prefix = path[:offset]
            try:
                value, present = _at(request, prefix), True
            except ValueError:
                value, present = None, False
            if isinstance(value, list):
                continue
            request_pointer = '/external/request' + pointer(prefix)
            mapping_pointer = f'/external/image_input/references/{index}/transport/field'
            owner = {'file': choices_path, 'pointer': request_pointer}
            diagnostic = {
                'field': request_pointer, 'pointer': request_pointer, 'file': choices_path,
                'code': 'INPUT_CONSISTENCY_ERROR', 'phase': 'authoring',
                'cause': 'native-media-array-not-declared',
                'message': 'The selected reference field needs an explicitly declared native media array.',
                'reference': reference.get('id'), 'native_field': copy.deepcopy(path),
                'mapping_owner': {'file': choices_path, 'pointer': mapping_pointer},
                'repair_owner': owner, 'expected': {'type': 'array'},
                'actual': {'present': present, 'type': ('missing' if not present else
                    'null' if value is None else 'object' if isinstance(value, dict) else
                    'boolean' if isinstance(value, bool) else 'string' if isinstance(value, str) else 'number')},
                'guidance': REQUEST_GUIDE,
                'required_action': 'Use the acquired native schema to declare the array at ' + request_pointer +
                    '. For a new empty media array, supply []; keep any enclosing operation records and '
                    'independent controls. Keep existing media values only with their explicit '
                    'external.media_slots declarations, or correct the selected transport.field if it '
                    'names the wrong native location. Then inspect and prepare the same choices again.',
            }
            if root is not None and choices_path is not None:
                from production_input_guide import action
                diagnostic['next_action'] = action(root, choices_path, field='external.request')
            result.append(diagnostic)
            break
        else:
            # A placeholder is still a populated native slot. Report the same
            # ownership condition enforced by _media, without deleting it or
            # claiming any unrelated value as a selected reference.
            external = plan.get('external_request')
            slots = selection.get('media_slots')
            if not isinstance(external, dict) or not isinstance(slots, list):
                continue
            try:
                location = _array_position(request, path, _protected(external))
            except (AttributeError, KeyError, TypeError, ValueError):
                # Leave malformed native control declarations to their
                # contract owner; this guide can inspect unfinished inputs.
                continue
            if location is None:
                continue
            prefix = list(location[0])
            container = _at(request, prefix)
            declared = [slot for slot in slots if isinstance(slot, list) and
                        len(slot) > len(prefix) and slot[:len(prefix)] == prefix and
                        type(slot[len(prefix)]) is int]
            if not container or declared:
                continue
            # _media updates the leaves of a fixed native record directly
            # when that array has more than one media shape. Such a record
            # need not declare removable/reorderable source slots.
            group_fields = [path]
            for other in references:
                transport = other.get('transport') if isinstance(other, dict) else None
                other_field = transport.get('field') if isinstance(transport, dict) else None
                try:
                    rc._path(other_field)
                    other_location = _array_position(request, other_field, _protected(external))
                except (AttributeError, KeyError, TypeError, ValueError):
                    continue
                if other_location is not None and other_location[0] == location[0]:
                    group_fields.append(other_field)
            if len(_media_shapes(group_fields, len(prefix))) > 1:
                continue
            request_pointer = '/external/request' + pointer(prefix)
            diagnostic = {
                'field': '/external/media_slots', 'pointer': '/external/media_slots', 'file': choices_path,
                'code': 'INPUT_CONSISTENCY_ERROR', 'phase': 'authoring',
                'cause': 'native-media-slots-not-declared',
                'message': 'The selected media array contains existing items with no declared source slots.',
                'reference': reference.get('id'), 'native_field': copy.deepcopy(path),
                'mapping_owner': {'file': choices_path,
                    'pointer': f'/external/image_input/references/{index}/transport/field'},
                'repair_owner': {'file': choices_path, 'pointer': '/external/media_slots'},
                'request_owner': {'file': choices_path, 'pointer': request_pointer},
                'actual': {'items': len(container), 'declared_slots': 0}, 'guidance': REQUEST_GUIDE,
                'required_action': 'Declare the actual existing media leaf paths in external.media_slots '
                    'before rebuilding the populated array at ' + request_pointer + '. If this is a new '
                    'array with no existing media, use [] in external.request instead of null placeholders. '
                    'Preserve unrelated native values and independent controls, then inspect the same choices again.',
            }
            if root is not None and choices_path is not None:
                from production_input_guide import action
                diagnostic['next_action'] = action(root, choices_path, field='external.media_slots')
            result.append(diagnostic)
    return result


def draft(plan: dict, request: Any, *, prepared: dict | None = None,
          package_root: Path | None = None, root: Path | None = None,
          source_archive: Path | None = None) -> dict:
    """Extract editable content and retain the request's declared media slots.

    A transport stays beside the reference it sends. The repeated reference ID,
    request filename and hashes are written only into the built contract.
    """
    if not isinstance(plan, dict) or not isinstance(plan.get('external_request'), dict):
        raise ValueError('select an image input plan with an external request')
    if not isinstance(request, (dict, list)):
        raise ValueError('external request controls must be a JSON object or array')
    selected = {key: copy.deepcopy(value) for key, value in plan.items() if key not in image_input.DERIVED}
    selected['artifact_type'] = 'image-input-plan'
    reference_delivery = None
    carriers = None
    if selected.get('prepared_references') is not None:
        prepared = prepared if prepared is not None else plan.get('prepared_reference_set')
        if prepared is None or package_root is None:
            raise ValueError('draft the prepared reference content with its package root')
        import production_reference_inputs
        from generation_references import _resolve_packaged_file
        reference_delivery = production_reference_inputs.draft_external(
            plan, prepared, package_root=package_root, root=root, source_archive=source_archive)
        carriers = []
        for row in prepared['selected_references']:
            carrier = copy.deepcopy(prepared['single_board'] if prepared['transport_mode'] == 'single-board'
                                    else row['transport'])
            _, resolved = _resolve_packaged_file(carrier['resolved_path'], 'external carrier', package_root=package_root)
            carrier['resolved_path'] = str(resolved)
            carriers.append(carrier)
        selected.pop('prepared_references')
    external = selected['external_request']
    external.pop('recommendation_exclusions', None)
    external.pop('authoring_policy', None)
    external.pop('render_intent', None)
    fields = external.pop('reference_fields', [])
    references = selected.get('references', [])
    if not isinstance(fields, list) or [row['reference'] for row in fields] != [row['id'] for row in references]:
        raise ValueError('external reference fields must cover every selected reference in order')
    slots, source_files, source_uploads = [], {}, []

    def pin(path, digest):
        if digest is not None:
            c.sha(digest)
            if path in source_files and source_files[path] != digest:
                raise ValueError('one selected external source has different recorded hashes')
            source_files[path] = digest

    def unpin(row, field='path'):
        pin(row[field], row.pop('sha256', None))

    unpin(selected['model']['evidence'])
    if external.get('model_identity') is not None:
        unpin(external['model_identity']['evidence'])
    for field in ('schema', 'vocabulary_record'):
        if external.get(field) is not None:
            unpin(external[field])
    native = copy.deepcopy(request)
    adapter = image_input.external_transport(plan)
    if adapter is not None:
        native = adapter.editable_external_request(native)
    for index, (row, binding) in enumerate(zip(references, fields, strict=True)):
        local = binding.get('local_file') is True
        keys = ('field', 'local_file') if local else ('field', 'value', 'evidence')
        row['transport'] = {key: copy.deepcopy(binding[key]) for key in keys}
        original_digest = row.get('sha256')
        evidence_digest = None if local else binding['evidence'].get('sha256')
        if root is not None:
            if original_digest is None:
                original_digest = c.sha256_file(c.local(root, row['file']))
            if not local and evidence_digest is None:
                evidence_digest = c.sha256_file(c.local(root, binding['evidence']['path']))
        if carriers is not None:
            original_digest = carriers[index]['sha256']
        if original_digest is not None and evidence_digest is not None:
            source_uploads.append({'carrier_sha256': original_digest, 'evidence_sha256': evidence_digest,
                'locator': binding['evidence']['locator'], 'value': binding['value']})
        if not local:
            unpin(row['transport']['evidence'])
            uploaded = row['file']
            if carriers is not None:
                uploaded = Path(carriers[index]['resolved_path'])
                if root is not None:
                    try:
                        uploaded = uploaded.relative_to(root.resolve()).as_posix()
                    except ValueError:
                        uploaded = str(uploaded)
                else:
                    uploaded = str(uploaded)
                pin(uploaded, carriers[index]['sha256'])
            row['transport']['uploaded_file'] = uploaded
        unpin(row, 'file')
        path = rc._path(binding['field'])
        if path not in slots:
            slots.append(copy.deepcopy(path))
        if rc.present(native, path):
            rc.put(native, path, None)
    for field in REQUEST_FIELDS:
        path = external.get(field)
        # Negative text has no separate owner in this external authoring input.
        if field != 'negative_field' and path is not None and rc.present(native, path):
            rc.put(native, path, None)
    reference_text = external.get('reference_text')
    if reference_text is not None and external.get('negative_field') is not None:
        rc.put(native, external['negative_field'], reference_text['channels']['negative_prompt']['source_text'])
    for key in ('file', 'sha256', 'request', 'request_sha256', 'schema_validation', 'prompt_check', 'reference_text'):
        external.pop(key, None)
    if reference_delivery is not None:
        selected['references'] = [{'id': row['id'], 'transport': row['transport']} for row in references]
    if uses_tag_input(selected.get('model')) and not (slots or reference_delivery or source_uploads):
        return {'image_input': selected, 'request': native, 'source_files': source_files}
    return {'image_input': selected, 'request': native, 'media_slots': slots,
            'source_files': source_files, 'source_uploads': source_uploads,
            'reference_delivery': reference_delivery}


def read_selection(selection: dict, reader, root: Path) -> tuple[dict, dict]:
    """Open a selected public plan into the same editable content as an inline choice."""
    if not isinstance(selection.get('image_input'), str):
        return selection, {'kind': 'authored', 'sha256': c.content_id(selection)}
    c.exact(selection, {'image_input'}, 'external input file selection')
    source = reader.select(selection['image_input'])
    existing = copy.deepcopy(reader.json(source))
    external = existing.get('external_request')
    if not isinstance(external, dict):
        raise ValueError('select an image input plan with an external request')
    request_file = reader.select(external['file'])
    if external.get('sha256') is not None and external['sha256'] != request_file['sha256']:
        raise ValueError('selected external request changed: ' + external['file'])
    prepared_path = existing.get('prepared_references')
    prepared = reader.json(reader.select(prepared_path)) if prepared_path else None
    choices = draft(existing, reader.json(request_file), prepared=prepared,
        package_root=c.local(root, prepared_path).parent if prepared_path else None, root=root)
    return choices, source


def request_source_location(selection: dict, reader, inline_source: dict | None = None) -> dict | None:
    """Locate the selected native request without adding another saved input owner."""
    if isinstance(selection.get('image_input'), str):
        plan = reader.json(reader.select(selection['image_input']))
        return {'file': plan['external_request']['file'], 'pointer': []}
    return inline_source


def relocate_sources(selection: dict, paths: dict[str, str]) -> dict:
    """Point editable input owners at exported saved files without rewriting content."""
    result = copy.deepcopy(selection)

    def locator(row, field='path'):
        if isinstance(row, dict) and isinstance(row.get(field), str):
            row[field] = paths.get(row[field], row[field])

    def pins(value):
        moved = {}
        for path, witness in value.items():
            target = paths.get(path, path)
            if target in moved and moved[target] != witness:
                raise ValueError('exported external source has conflicting saved witnesses')
            moved[target] = witness
        return moved

    def plan_sources(plan):
        if not isinstance(plan, dict):
            return
        model = plan.get('model')
        if isinstance(model, dict):
            locator(model.get('evidence'))
        external = plan.get('external_request')
        if isinstance(external, dict):
            for name in ('schema', 'vocabulary_record'):
                locator(external.get(name))
            identity = external.get('model_identity')
            if isinstance(identity, dict):
                locator(identity.get('evidence'))
        for reference in plan.get('references', []):
            locator(reference, 'file')
            transport = reference.get('transport')
            if isinstance(transport, dict):
                locator(transport.get('evidence'))
                locator(transport, 'uploaded_file')

    if isinstance(result.get('image_input'), str):
        locator(result, 'image_input')
        return result
    plan_sources(result.get('image_input'))
    result['source_files'] = pins(result.get('source_files', {}))
    delivery = result.get('reference_delivery')
    if isinstance(delivery, dict):
        import production_reference_inputs
        delivery['choices'] = production_reference_inputs.relocate_sources(delivery['choices'], paths)
    return result


def _at(value: Any, path: list) -> Any:
    return rc.get(value, path) if path else value


def _protected(external: dict) -> list[list]:
    result = [external[key] for key in REQUEST_FIELDS if external.get(key) is not None]
    control = (external.get('prompt_syntax') or {}).get('control')
    if control is not None:
        result.append(control['field'])
    return result


def _array_position(request: Any, path: list, protected: list[list]) -> tuple | None:
    """Find a media item, never an enclosing operation with independent fields."""
    for index in reversed(range(len(path))):
        if type(path[index]) is not int:
            continue
        prefix = path[:index]
        try:
            container = _at(request, prefix)
        except ValueError:
            continue
        if not isinstance(container, list):
            continue
        member = path[:index + 1]
        if any(rc.overlaps(member, field) for field in protected):
            continue
        return tuple(prefix), index
    return None


def _assign_transport_fields(request: Any, rows: list[dict], slots: list[list], external: dict) -> None:
    """A new reference can reuse one unambiguous already declared array shape."""
    protected = _protected(external)
    patterns = {}
    for path in slots + [row['field'] for row in rows if row.get('field') is not None]:
        rc._path(path)
        position = _array_position(request, path, protected)
        if position is not None:
            prefix, index = position
            patterns[(prefix, tuple(path[index + 1:]))] = path
    for row in rows:
        if row.get('field') is None:
            if len(patterns) != 1:
                raise ValueError('select a media field for this reference; the request has no unique declared media array')
            row['field'] = copy.deepcopy(next(iter(patterns.values())))
        rc._path(row['field'])
        if any(rc.overlaps(row['field'], path) for path in protected):
            raise ValueError('external media field overlaps an independently owned request field')


def _remove_leaf(value: Any, path: list) -> None:
    if not rc.present(value, path):
        return
    parent = _at(value, path[:-1])
    if isinstance(parent, list):
        raise ValueError('cannot remove a media array slot containing an independently bound request field')
    del parent[path[-1]]


def _move_field(path: list, prefix: list, positions: dict[int, int]) -> list:
    if path[:len(prefix)] == prefix and len(path) > len(prefix) and type(path[len(prefix)]) is int:
        old = path[len(prefix)]
        if old not in positions:
            raise ValueError('a removed media item contains another declared request field')
        return prefix + [positions[old]] + path[len(prefix) + 1:]
    return path


def _media_shapes(paths: list[list], offset: int) -> set[tuple]:
    """The media leaves owned within one native array item."""
    return {tuple(path[offset + 1:]) for path in paths}


def _media(request: Any, rows: list[dict], slots: list[list], external: dict) -> tuple[Any, list[dict]]:
    """Rebuild declared media items, retaining every unrelated native value."""
    if not isinstance(slots, list):
        raise ValueError('external media_slots must be an array of field paths')
    for path in slots:
        rc._path(path)
    if len({tuple(path) for path in slots}) != len(slots):
        raise ValueError('external media_slots must contain unique declared fields')
    protected = _protected(external)
    if any(rc.overlaps(slot, field) for slot in slots for field in protected):
        raise ValueError('a saved media slot overlaps an independently owned request field')
    # Refuse undeclared values, including when the new selection is empty.
    # Deletion must not silently remove unknown inputs that happen to share a
    # similar container shape with the source's declared media.
    patterns = {tuple(None if type(part) is int else part for part in path) for path in slots}
    known = {tuple(path) for path in slots}
    for pattern in patterns:
        if any(path not in known for path in image_input._matching_media_paths(request, pattern)):
            raise ValueError('external media array contains a value outside its declared source slots')
    _assign_transport_fields(request, rows, slots, external)
    groups = {}
    scalar_slots = []
    scalar_rows = []
    for path in slots:
        location = _array_position(request, path, protected)
        if location is None:
            scalar_slots.append(path)
        else:
            groups.setdefault(location[0], {'slots': [], 'rows': []})['slots'].append(path)
    for row in rows:
        location = _array_position(request, row['field'], protected)
        if location is None:
            scalar_rows.append(row)
        else:
            groups.setdefault(location[0], {'slots': [], 'rows': []})['rows'].append(row)
    changes = []
    for prefix_tuple, group in sorted(groups.items(), key=lambda item: (-len(item[0]), json.dumps(item[0]))):
        prefix = list(prefix_tuple)
        old = copy.deepcopy(_at(request, prefix))
        offset = len(prefix)
        group_slots, group_rows = group['slots'], group['rows']
        # Several media leaves in the same item are a fixed native record. Only
        # its declared leaves are editable; remove none of its other fields.
        shapes = _media_shapes([*group_slots, *(row['field'] for row in group_rows)], offset)
        if len(shapes) > 1:
            current = {tuple(row['field']) for row in group_rows}
            for path in group_slots:
                if tuple(path) not in current:
                    _remove_leaf(request, path)
            for row in group_rows:
                rc.put(request, row['field'], row['value'])
            continue
        owned = {path[offset] for path in group_slots}
        # A newly authored array may have no saved slots. Existing items then
        # remain unrelated; explicit new fields cannot overwrite them.
        if not owned and old and group_rows:
            raise ValueError('declare the existing media slots before rebuilding a populated media array')
        items = []
        unique = {}
        for row in group_rows:
            field = row['field']
            identity = (tuple(field), row['value'])
            if identity in unique:
                items[unique[identity]]['rows'].append(row)
                continue
            position = field[offset]
            relative = field[offset + 1:]
            if position < len(old) and (position in owned or not owned):
                item = copy.deepcopy(old[position])
            elif owned:
                selected = min(index for index in owned if index < len(old)) if any(index < len(old) for index in owned) else None
                item = copy.deepcopy(old[selected]) if selected is not None else ({} if relative else None)
            else:
                item = {} if relative else None
            if relative:
                if not isinstance(item, (dict, list)):
                    raise ValueError('selected media array item has no declared native container')
                rc.put(item, relative, row['value'])
            else:
                item = row['value']
            unique[identity] = len(items)
            items.append({'value': item, 'relative': relative, 'rows': [row]})
        rebuilt, positions = [], {}
        cursor = 0

        def append_media(item):
            index = len(rebuilt)
            rebuilt.append(item['value'])
            for row in item['rows']:
                row['field'] = prefix + [index] + item['relative']

        last_owned = max(owned) if owned else -1
        for index, item in enumerate(old):
            if index in owned:
                if cursor < len(items):
                    append_media(items[cursor])
                    cursor += 1
            else:
                positions[index] = len(rebuilt)
                rebuilt.append(copy.deepcopy(item))
            if index == last_owned:
                for extra in items[cursor:]:
                    append_media(extra)
                cursor = len(items)
        for extra in items[cursor:]:
            append_media(extra)
        for key in REQUEST_FIELDS:
            if external.get(key) is not None:
                external[key] = _move_field(external[key], prefix, positions)
        control = (external.get('prompt_syntax') or {}).get('control')
        if control is not None:
            control['field'] = _move_field(control['field'], prefix, positions)
        group_ids = {id(row) for row in group_rows}
        for row in rows:
            if id(row) not in group_ids:
                row['field'] = _move_field(row['field'], prefix, positions)
        scalar_slots = [_move_field(path, prefix, positions) for path in scalar_slots]
        if prefix:
            rc.put(request, prefix, rebuilt)
        else:
            request = rebuilt
        if old != rebuilt:
            changes.append({'field': prefix, 'owner': 'reference-order', 'before': old, 'after': rebuilt})
    selected = {tuple(row['field']) for row in scalar_rows}
    for path in scalar_slots:
        if tuple(path) not in selected:
            _remove_leaf(request, path)
    assigned = {}
    for row in scalar_rows:
        field = tuple(row['field'])
        if field in assigned and assigned[field] != row['value']:
            raise ValueError('different reference values require distinct native request fields')
        assigned[field] = row['value']
        rc.put(request, row['field'], row['value'])
    return request, changes


def build(selection: dict, task: dict, reader, root: Path, out_dir: str,
          delivery: bytes, *, derived_files: dict[str, bytes] | None = None,
          prompt_source: dict | None = None,
          request_source: dict | None = None) -> tuple[dict[str, bytes], dict]:
    """Build and validate one exact request; leave publication to its caller."""
    root = Path(root)
    selected_input = selection
    selection, source = read_selection(selection, reader, root)
    request_source = request_source_location(selected_input, reader, request_source)
    derived_files = dict(derived_files or {})
    generated = {(Path(out_dir) / name).as_posix(): raw for name, raw in derived_files.items()}
    pins = {}

    def measured(row: dict, field: str = 'path') -> bytes:
        path = c.text(row.get(field), 'external evidence path')
        if path in generated:
            raw = generated[path]
        else:
            raw = reader.read(reader.select(path))
        digest = c.digest(raw)
        if any(expected != digest for expected in (row.get('sha256'), pins.get(path)) if expected is not None):
            raise ValueError('selected external evidence changed: ' + path)
        row['sha256'] = digest
        return raw

    def uploaded_hash(path: str) -> str:
        c.text(path, 'uploaded carrier file')
        if Path(path).is_absolute():
            from private_state import assert_public_path
            from production_store import stable_read
            assert_public_path(path)
            selected = Path(path)
            raw = stable_read(selected, path)
        else:
            raw = reader.read(reader.select(path))
        digest = c.digest(raw)
        if path in pins and pins[path] != digest:
            raise ValueError('selected uploaded carrier changed: ' + path)
        return digest

    missing = unresolved(selection)
    if missing:
        raise ValueError('external input requires selected choices: ' + ', '.join(row['field'] for row in missing))
    pins = copy.deepcopy(selection['source_files'])
    if not isinstance(pins, dict):
        raise ValueError('external source_files must contain the recorded source hashes')
    for path, digest in pins.items():
        c.text(path, 'recorded external source path')
        c.sha(digest)
    previous_uploads = selection.get('source_uploads', [])
    if not isinstance(previous_uploads, list):
        raise ValueError('external source_uploads must contain the recorded carrier bindings')
    for item in previous_uploads:
        c.exact(item, {'carrier_sha256', 'evidence_sha256', 'locator', 'value'}, 'recorded external upload')
        c.sha(item['carrier_sha256'])
        c.sha(item['evidence_sha256'])
        c.text(item['locator'], 'recorded upload evidence locator')
        c.text(item['value'], 'recorded provider media value')
    plan = copy.deepcopy(selection['image_input'])
    request = copy.deepcopy(selection['request'])
    if not isinstance(request, (dict, list)):
        raise ValueError('external request controls must be a JSON object or array')
    external = plan['external_request']
    vocabulary_sources = (image_input.vocabulary_input_sources(external,
        prompt_source=prompt_source, request_source=request_source) if request_source is not None else None)
    if any(key in external for key in ('file', 'sha256', 'reference_fields', 'request', 'request_sha256', 'schema_validation', 'prompt_check', 'reference_text')):
        raise ValueError('external request files and reference_fields are derived from the authored input')
    measured(plan['model']['evidence'])
    if external.get('model_identity') is not None:
        measured(external['model_identity']['evidence'])
    for field in ('schema', 'vocabulary_record'):
        if external.get(field) is not None:
            measured(external[field])
    from generation_payload_builder import normalize_negative_provenance
    provenance_path = (task.get('generation') or {}).get('negative_provenance')
    provenance = normalize_negative_provenance(
        c.decode(measured({'path': provenance_path})) if provenance_path is not None else None)
    for item in provenance['recommended_prompt_exclusions']:
        measured(item['evidence'])
    external['recommendation_exclusions'] = provenance['recommended_prompt_exclusions']
    with tempfile.TemporaryDirectory(prefix='external-reference-inputs-') as temporary:
        validation_root = root
        files = dict(derived_files)
        carriers = []
        canonical = selection.get('reference_delivery') is not None
        transports = {}
        for reference in plan.get('references', []):
            identifier = c.text(reference['id'], 'external reference id')
            if identifier in transports:
                raise ValueError('duplicate external reference transport id: ' + identifier)
            if canonical:
                c.exact(reference, {'id'} | ({'transport'} if 'transport' in reference else set()),
                        'prepared external reference transport')
            transports[identifier] = reference.pop('transport', None)
        if canonical:
            import production_reference_inputs
            validation_root = Path(temporary)
            output = c.local(validation_root, out_dir, exists=False)
            prepared = production_reference_inputs.build_external(selection['reference_delivery'],
                root=root, output_dir=output, publication_dir=out_dir, reader=reader)
            files.update({path.relative_to(output).as_posix(): path.read_bytes()
                          for path in output.rglob('*') if path.is_file()})
            generated.update({(Path(out_dir) / name).as_posix(): raw for name, raw in files.items()})
            plan['references'] = prepared['references']
            plan['prepared_references'] = (Path(out_dir) / 'prepared-reference-set.json').as_posix()
            carriers = prepared['carriers']
        else:
            from production_evidence import inspect
            from PIL import Image
            for reference in plan.get('references', []):
                raw = measured(reference, 'file')
                image_format = inspect(raw, 'image')['format']
                media_type = 'image/svg+xml' if image_format == 'SVG' else Image.MIME.get(image_format, 'application/octet-stream')
                carriers.append({'reference': reference['id'], 'path': reference['file'],
                                 'sha256': reference['sha256'], 'media_type': media_type})
        carrier_map = {row['reference']: row for row in carriers}
        rows, pending = [], []

        def evidence_matches(transport, carrier):
            measured(transport['evidence'])
            matching = [item for item in previous_uploads
                if item['evidence_sha256'] == transport['evidence']['sha256']
                and item['locator'] == transport['evidence']['locator']]
            if not matching:
                return True
            return any(item['carrier_sha256'] == carrier['sha256'] and item['value'] == transport['value']
                       for item in matching)

        def shared_transport(carrier):
            matches = {}
            for candidate in transports.values():
                if not isinstance(candidate, dict) or any(candidate.get(key) is None
                        for key in ('value', 'evidence', 'uploaded_file')):
                    continue
                try:
                    digest = uploaded_hash(candidate['uploaded_file'])
                    selected = copy.deepcopy(candidate)
                    accepted = digest == carrier['sha256'] and evidence_matches(selected, carrier)
                except (OSError, ValueError):
                    # An unused old upload is not selected by this carrier.
                    continue
                if accepted:
                    identity = c.content_id({key: value for key, value in candidate.items() if key != 'uploaded_file'})
                    matches[identity] = selected
            return copy.deepcopy(next(iter(matches.values()))) if len(matches) == 1 else None

        for reference in plan.get('references', []):
            measured(reference, 'file')
            identifier = reference['id']
            carrier = carrier_map[identifier]
            transport = copy.deepcopy(transports.get(identifier))
            if isinstance(transport, dict) and 'local_file' in transport:
                c.exact(transport, LOCAL_TRANSPORT_KEYS | (set(transport) & TRANSPORT_LOCATION_KEYS),
                        'external local file transport')
                if transport['local_file'] is not True:
                    raise ValueError('external local file transport requires local_file: true')
                rows.append({'reference': identifier, **transport, 'value': carrier['path']})
                continue
            reason = None
            if transport is None or any(transport.get(key) is None for key in ('value', 'evidence')):
                reason = 'has no recorded upload: its provider media value or upload evidence is missing.'
            else:
                required = UPLOADED_TRANSPORT_KEYS
                optional = UPLOADED_TRANSPORT_OPTIONAL
                c.exact(transport, required | (set(transport) & optional), 'external reference transport')
                c.text(transport['value'], 'external uploaded reference value')
                selected_file = transport.get('uploaded_file')
                if selected_file is None and not canonical:
                    selected_file = reference['file']
                if selected_file is None:
                    reason = 'names no uploaded_file, so the upload of its prepared carrier is not identified.'
                else:
                    try:
                        uploaded = uploaded_hash(selected_file)
                    except (FileNotFoundError, OSError) as exc:
                        raise ValueError('selected uploaded carrier is unavailable: ' + selected_file) from exc
                    if uploaded != carrier['sha256']:
                        reason = 'has a prepared carrier that changed since its recorded upload.'
                    elif not evidence_matches(transport, carrier):
                        reason = 'has upload evidence that does not match its carrier and provider media value.'
            if reason is not None and canonical:
                shared = shared_transport(carrier)
                if shared is not None:
                    transport, reason = shared, None
            if reason is None:
                c.exact(transport, UPLOADED_TRANSPORT_KEYS | (set(transport) & UPLOADED_TRANSPORT_OPTIONAL),
                        'external reference transport')
                transport.pop('uploaded_file', None)
                measured(transport['evidence'])
                rows.append({'reference': identifier, **transport})
            if reason is not None:
                pending.append(choice_required('external.image_input.references.' + identifier + '.transport',
                    'provider-upload-required', 'Reference "' + identifier + '" ' + reason,
                    'Upload ' + carrier['path'] + " through the service's actual upload operation and keep its "
                    'saved response, then set the transport of reference "' + identifier + '" in '
                    'external.image_input.references to {"value": RETURNED_MEDIA_VALUE, "evidence": {"path": '
                    'SAVED_RESPONSE_FILE, "locator": SECTION}, "uploaded_file": UPLOADED_FILE}, naming the file '
                    'actually uploaded, and prepare the same choices again.',
                    REQUEST_GUIDE, reference=identifier,
                    carrier={key: carrier[key] for key in ('path', 'sha256', 'media_type')}))
        if pending:
            image_input._model_contract(plan['model'])
            return files, {'source': source, 'state': 'reference-upload-required',
                'unresolved': pending, 'carriers': carriers, 'request': None, 'model': plan['model'],
                'references': plan['references'], 'changes': [], 'prompt_check': None,
                'schema_validation': None, 'dialect': plan['model'].get('prompt_dialect')}
        model_record, offering = image_input._model_contract(plan['model'])
        changes = []
        if uses_tag_input(model_record):
            if rows or selection.get('media_slots') or canonical:
                raise ValueError('select the native text and controls for this generation request')
        else:
            request, changes = _media(request, rows, copy.deepcopy(selection.get('media_slots', [])), external)
            external['reference_fields'] = rows

        def bind(path, value, owner):
            if path is None:
                return
            before = rc.get(request, path) if rc.present(request, path) else None
            rc.put(request, path, value)
            if before != value:
                changes.append({'field': path, 'owner': owner, 'before': before, 'after': value})

        def read(path):
            return generated[path] if path in generated else reader.read(reader.select(path))

        intent = image_input.external_render_intent(task, read)
        from model_authoring_policy import (binding as bind_authoring, bound_parameters,
                                            request_source as model_request_source, resolve)
        policy = resolve(model_record)
        if policy is not None:
            resolution = (intent or {}).get('resolution_request')
            actual = model_request_source(task, read) if resolution is not None else None
            authoring = bind_authoring(policy, offering, resolution=resolution, request=actual)
            external['authoring_policy'] = authoring
            configured = bound_parameters(authoring, request, resolution=resolution)
            for path in authoring['controls'].values():
                bind(path, rc.get(configured, path), 'model.authoring_policy')
        bind(external['prompt_field'], delivery.decode('utf-8'), 'delivery')
        bind(external['model_field'], plan['model']['target']['model_identifier'], 'model.target')
        bind(external['operation_field'], plan['model']['target']['operation'], 'model.target')
        bind(external['count_field'], external['count'], 'external_request.count')
        prepared_set = c.decode(files['prepared-reference-set.json']) if canonical else None
        request, reference_text = image_input.resolve_request_text(plan, {**external, 'render_intent': intent}, request,
            prompt=delivery.decode('utf-8'), prepared=prepared_set, prompt_source=prompt_source,
            vocabulary_sources=vocabulary_sources, recommended_positive=model_record.get('recommended_positive_prompt'))
        if reference_text is not None:
            external['reference_text'] = reference_text
        raw = c.encoded(request)
        external.update(file=(Path(out_dir) / 'external-request.json').as_posix(), sha256=c.digest(raw))
        generated[external['file']] = raw

        binding = image_input.validate(plan, validation_root, read=read, task=task, render_intent=intent,
                                      prompt_source=prompt_source, vocabulary_sources=vocabulary_sources)
        image_input.check_delivery(binding['external_request'], request, delivery.decode('utf-8'))
        files.update({'external-request.json': raw, 'image-input.json': c.encoded(plan)})
        return files, {'source': source, 'state': 'materialized', 'unresolved': [],
            'carriers': carriers, 'request': request, 'model': binding['model'],
            'references': binding['references'], 'changes': changes,
            'prompt_check': binding['external_request']['prompt_check'],
            'schema_validation': binding['external_request']['schema_validation'],
            'reference_text': reference_text,
            'dialect': plan['model'].get('prompt_dialect')}
