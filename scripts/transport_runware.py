#!/usr/bin/env python3
"""Runware transport, written against scripts/transport_contract.py.

Runware takes a JSON array of tasks at https://api.runware.ai with the key as a
bearer token, and refuses per task inside a successful answer. Each task names
its operation in `taskType` and carries a fresh `taskUUID`, which is the run's
own identifier; the model sits in `model`, the count in `numberResults`, and the
seed in `seed`. The prompt, the negative and the media go on the keys the
offering gives them. An upscale asks for `upscaleFactor` and a PNG
`outputFormat`. A mediaStorage upload sends sealed local bytes as a data URI; generation
and upscaling receive the mediaUUID in the actual upload response. The stored
media is read back and must match the sealed local image bytes.
Finished images arrive as `imageURL` on im.runware.ai. An unreadable successful
response stays indeterminate and retains its HTTP status and body.

A task entry carries its charge in `cost`, in US dollars, when the request
selected `includeCost`; without it the charge stays unknown. A lost answer is
asked for again with a `getResponse` task naming the same `taskUUID`, and only
returned images for that task count as its answer.

Direct image generation seals safety.checkContent=false so Runware does not
inspect the requested content. This transport choice cannot be overridden.
External host lookups use get_task_details and its taskUUID argument, as
documented at https://runware.ai/docs/models-api/task-details.
"""
from __future__ import annotations

import base64
import json
import urllib.request
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

from io_budget import environment_seconds
from model_contract import NEGATIVE_ROLE, PROMPT_ROLE, generation_media_counts, required_request_key
from transport_contract import TIMEOUT, Indeterminate, Refused, post

SERVICE = "runware"
API_HOST = "api.runware.ai"
OPERATIONS = {"generation": "imageInference", "instruction-edit": "imageInference", "upscale": "imageUpscale"}
RESULT_HOSTS = frozenset({"im.runware.ai"})
UPLOAD_SOURCE = "bytes"
STORAGE_HOSTS = frozenset({"mm.runware.ai"})


def external_host_fields(model: dict, offering: dict, schema: dict | None) -> dict | None:
    """Map this offering to the Runware host tool's arguments, without sending.

    The host tool takes the model and model parameters directly. Its explicit
    imageInference task type also identifies community models that are absent
    from the host registry. The prepared request owns the task UUID.
    Return no template for incomplete offerings, so their acquired interface
    remains an explicit authoring choice.
    """
    from request_contract import path_parts
    keys = offering.get('request_keys') or {}
    operation = model.get('operation_kind', 'generation')
    if operation not in OPERATIONS:
        return None
    if operation == 'upscale' and model.get('supports_guidance_prompt'):
        return None
    prompt = (keys.get('prompt') or [None])[0]
    media_role = ('input image' if operation == 'upscale' else
                  'reference images' if keys.get('reference images') else
                  'seed image' if keys.get('seed image') else
                  'input image' if keys.get('input image') else None)
    media = (keys.get(media_role) or [None])[0] if media_role else None
    if (operation == 'upscale' and not media) or (operation != 'upscale' and not prompt):
        return None
    parameters = (schema or {}).get('schema', {}).get('properties', {})
    operation_field = None
    if operation != 'upscale':
        # Locate the field from its object declaration. Model schemas can omit
        # this host field from a closed object, or constrain its exact value.
        # Cross-field conditions belong to validation of the complete request;
        # their presence does not erase a declared operation field.
        if schema is None:
            operation_field = ['taskType']
        else:
            contract = schema.get('schema')
            contextual = {'$ref', '$dynamicRef', 'allOf', 'anyOf', 'oneOf', 'not', 'if', 'then',
                          'else', 'dependentSchemas', 'dependentRequired', 'unevaluatedProperties'}
            # An explicit property supplies its field contract. Otherwise an
            # open object can admit the host field only when no unresolved
            # reference or conditional could close that object elsewhere.
            if isinstance(contract, dict) and ('taskType' in parameters or not (set(contract) & contextual)):
                from state_protocol import validate_against_schema
                schema_keys = ('type', 'properties', 'patternProperties', 'additionalProperties', 'propertyNames')
                structural = {key: contract[key] for key in schema_keys if key in contract}
                if not validate_against_schema({'taskType': OPERATIONS[operation]}, structural,
                                               _root_schema=contract):
                    operation_field = ['taskType']
    modes = (offering.get('execution_profile') or {}).get('modes') or {}
    syntaxes = [value.get('prompt_syntax') for value in modes.values()]
    syntax = syntaxes[0] if syntaxes and all(value == syntaxes[0] for value in syntaxes) else None
    result = {'model_field': ['model'], 'prompt_field': path_parts(prompt) if prompt else None,
              'operation_field': operation_field,
              'count_field': ['numberResults'] if 'numberResults' in parameters else None,
              'count': 1,
              'media_field': path_parts(media) if media else None,
              'media_array': media_role == 'reference images'}
    negative = (keys.get('negative prompt') or [None])[0]
    if negative:
        result['negative_field'] = path_parts(negative)
    if syntax is not None and prompt is not None:
        result['prompt_syntax'] = syntax
    return result


def _check_envelope(request: dict) -> None:
    """Allow only the sealed false safety value, with no other safety field."""
    if any(name.partition('.')[0] == 'safety'
           and not (name == 'safety' and request[name] == {'checkContent': False})
           for name in request):
        raise ValueError('Runware content checking is fixed off by transport policy. Remove the supplied safety field.')


def _check_wire_envelope(request: dict) -> None:
    """Send the sealed fixed choice itself rather than changing the authorized payload."""
    if request.get('taskType') == 'imageInference':
        if request.get('safety') != {'checkContent': False}:
            raise ValueError('Runware imageInference requires sealed safety.checkContent=false')
        return
    _check_envelope(request)


def prepare_external_task(request: dict, operation: str) -> dict:
    """Build one complete Runware task from the selected operation and authored controls."""
    if not isinstance(request, dict):
        raise ValueError('a Runware host request needs one native argument object')
    if operation not in OPERATIONS.values():
        raise ValueError('unsupported Runware operation: ' + str(operation))
    if request.get('taskType', operation) != operation:
        raise ValueError('external request operation differs from the selected target')
    _check_envelope(request)
    result = {**request, 'taskType': operation, 'taskUUID': str(uuid.uuid4())}
    if operation == OPERATIONS['generation']:
        result['safety'] = {'checkContent': False}
    return result


def editable_external_request(request: dict) -> dict:
    """A reopened request has editable controls and acquires a new task identity when prepared."""
    managed = {'taskType', 'taskUUID', 'safety'}
    return {key: value for key, value in request.items() if key not in managed}


def external_schema_parameters(request: dict, schema: dict) -> dict:
    """Use the model schema for controls it declares, separately from the task envelope."""
    declared = schema.get('properties', {})
    managed = {'taskType', 'taskUUID', 'safety'}
    return {key: value for key, value in request.items() if key not in managed or key in declared}


def _external_task_uuid(request: Any) -> str:
    if isinstance(request, dict):
        _check_envelope(request)
    value = request.get('taskUUID') if isinstance(request, dict) else None
    try:
        parsed = uuid.UUID(value) if isinstance(value, str) else None
    except ValueError:
        parsed = None
    if parsed is None or parsed.version != 4 or value != str(parsed):
        raise ValueError('Runware taskUUID must be a canonical UUID v4')
    return value


def external_recovery(request: dict) -> dict:
    """Return the read-only MCP request for the prepared provider identity."""
    return {'tool': 'get_task_details', 'arguments': {'taskUUID': _external_task_uuid(request)}}


def _external_json_object(text: str, label: str) -> dict:
    from execution_contract import decode

    try:
        value = decode(text.encode('utf-8'))
    except ValueError as exc:
        raise ValueError(f'Runware {label} must contain a JSON object. {exc}') from exc
    if not isinstance(value, dict):
        raise ValueError(f'Runware {label} must contain a JSON object')
    return value


def _external_mcp_payload(content: Any) -> dict:
    if not isinstance(content, list) or any(
            not isinstance(block, dict) or block.get('type') != 'text' or not isinstance(block.get('text'), str)
            for block in content):
        raise ValueError('Runware host response must contain text result blocks')
    parts = [block['text'].strip() for block in content]
    details_prefix = 'Task details:\n\n'
    if len(parts) == 1 and parts[0].startswith(details_prefix):
        payload = _external_json_object(parts[0].removeprefix(details_prefix), 'task details')
        if payload.get('taskType') != 'getTaskDetails':
            raise ValueError('Runware task details must identify the lookup operation')
        return payload

    # A run prints a URL and its JSON result. Each later pair starts after its numbered separator.
    if len(parts) % 3 != 2:
        raise ValueError('Runware host response must contain complete image result blocks')
    rows = []
    for index, offset in enumerate(range(0, len(parts), 3), 1):
        if index > 1 and parts[offset - 1] != f'--- Result {index} ---':
            raise ValueError(f'Runware image result {index} is missing its numbered separator')
        heading, raw = parts[offset:offset + 2]
        url = heading.removeprefix('Image URL: ')
        if url == heading or not url:
            raise ValueError(f'Runware image result {index} is missing its image URL block')
        row = _external_json_object(raw, f'image result {index}')
        image_id = row.get('imageUUID')
        if row.get('imageURL') != url or not isinstance(image_id, str) or not image_id.strip():
            raise ValueError(f'Runware image result {index} must contain its imageUUID and matching imageURL')
        rows.append(row)
    return {'data': rows}


def _external_task_records(document: dict, field: str) -> list[dict]:
    rows = document.get(field, [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f'Runware response {field} must be an array of task records')
    return rows


def external_response(document: Any, *, request: dict) -> dict:
    """Verify the saved task identity and expose its returned provider fields to selectors."""
    expected = _external_task_uuid(request)
    if not isinstance(document, dict):
        raise ValueError('Runware host response must be an object')
    if document.get('isError') is True:
        raise ValueError('The Runware host reported an error. Use the saved lookup to recover the same taskUUID before settling')
    structured = document.get('structuredContent')
    if structured is not None:
        if not isinstance(structured, dict):
            raise ValueError('Runware host structured content must be an object')
        payload = structured
    elif 'content' in document:
        payload = _external_mcp_payload(document['content'])
    else:
        payload = document

    envelopes = [payload]
    records = []
    response = payload
    if payload.get('taskType') == 'getTaskDetails':
        if payload.get('taskUUID') != expected:
            raise ValueError('Runware task details name another prepared request')
        records.extend(_external_task_records(payload, 'request'))
        response = payload.get('response')
        if not isinstance(response, dict) or not response:
            raise ValueError('Runware task details contain no recorded provider response')
        envelopes.append(response)
    if not any(key in response for key in ('data', 'errors')):
        raise ValueError('Runware response must contain provider data or errors')
    for key in ('data', 'errors'):
        records.extend(_external_task_records(response, key))
    identities = [row.get('taskUUID') for row in records]
    identities.extend(envelope['taskUUID'] for envelope in envelopes if 'taskUUID' in envelope)
    if not identities or None in identities:
        raise ValueError('Runware response is missing a taskUUID for the prepared request')
    if any(identifier != expected for identifier in identities):
        raise ValueError('Runware response belongs to another prepared taskUUID')
    return payload


def endpoint(service: dict[str, Any]) -> str:
    """The record's endpoint, only where it is https on the Runware API host."""
    url = str((service.get("endpoint") or {}).get("base_url") or "").strip()
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.hostname != API_HOST or parsed.username or parsed.password
            or parsed.port not in (None, 443)):
        raise ValueError(f"the service record's endpoint {url!r} is not https://{API_HOST}; "
                         "the Runware transport sends the credential to no other place")
    return url


def _answer(status: int, body: bytes) -> dict[str, Any]:
    """Parse a provider answer without treating an unreadable success as a refusal."""
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        value = None
    if isinstance(value, dict):
        return value
    if 200 <= status < 300:
        raise Indeterminate('the service returned a successful HTTP response without a JSON object',
                            status=status, body=body)
    return {"errors": [{"code": f"http{status}-not-json-object", "message": body.decode("utf-8", "replace")}]}


def _post(payload: list[dict[str, Any]], service: dict[str, Any], key: str) -> dict[str, Any]:
    for task in payload:
        _check_wire_envelope(task)
    return _answer(*post(endpoint(service), json.dumps(payload).encode("utf-8"),
                         {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}))


def _media_paths(verified: dict[str, Any]) -> list[str]:
    forwarding = verified.get("host_forwarding") or {}
    references = forwarding.get("selected_references") or []
    return [str(item.get("resolved_path")) for item in references if item.get("resolved_path")]


def compile_request(verified: dict, offering: dict, service: dict, media_ids: dict | None = None,
                    seed: int | None = None, count: int = 1) -> dict:
    from request_contract import MANAGEMENT_VALUE, RequestWriter, path_parts

    operation = OPERATIONS['generation']
    if operation not in service.get('operations', {}):
        raise ValueError('service does not declare ' + operation)
    if type(count) is not int or count < 1:
        raise ValueError('output count must be a positive integer')
    if seed is not None and type(seed) is not int:
        raise ValueError('seed must be an integer or omitted')
    forwarding = verified['host_forwarding']
    writer = RequestWriter()
    media_ids = media_ids or {}
    source = [{'kind': 'offering', 'service': offering['service'], 'model_identifier': offering['model_identifier']}]

    def write(path, value, kind, transform, bindings=None):
        writer.write(path, value, source_kind=kind, source_refs=source, transform_id=transform, binding_ids=bindings)

    write(['taskType'], operation, 'transport-envelope', 'operation')
    write(['taskUUID'], str(uuid.uuid4()), 'transport-envelope', 'task-identifier')
    write(['model'], offering['model_identifier'], 'model-setting', 'model-identifier')
    prompt = path_parts(required_request_key(offering, PROMPT_ROLE))
    write(prompt, forwarding['effective_prompt'], 'authored', 'selected-rendition')
    prompt_trace = forwarding.get('prompt_trace')
    if prompt_trace:
        # The rendition's own trace replaces the single row written for the whole prompt.
        kept = [row for row in writer.trace if row['target_field'] != prompt]
        writer.trace = kept + [{**row, 'target_field': prompt} for row in prompt_trace]
    layout = {
        'model': ['model'],
        'operation': ['taskType'],
        'primary_text': prompt,
        'negative_text': None,
        'output_count': ['numberResults'],
        'fixed_output_count': None,
        'seed': None,
        'media': [],
        'management': [['taskUUID']],
        'content': [{'id': 'prompt', 'field': prompt}],
        'fields': [
            {'id': 'prompt', 'field': prompt, 'kind': 'content'},
            {'id': 'model', 'field': ['model'], 'kind': 'fixed'},
            {'id': 'operation', 'field': ['taskType'], 'kind': 'fixed'},
            {'id': 'count', 'field': ['numberResults'], 'kind': 'parameter'},
        ],
    }

    selected = forwarding['selected_transport']
    negative = selected['rendition'].get('negative') or ''
    if selected['mode'] in {'separate-field', 'native-subset'} and negative:
        field = path_parts(required_request_key(offering, NEGATIVE_ROLE))
        write(field, negative, 'authored', 'selected-negative-channel')
        layout['negative_text'] = field
        layout['content'].append({'id': 'negative', 'field': field})
        layout['fields'].append({'id': 'negative', 'field': field, 'kind': 'content'})

    parameters = dict(forwarding.get('parameters') or {})
    _check_envelope(parameters)
    if 'numberResults' in parameters and parameters['numberResults'] != count:
        raise ValueError('package output count differs from the explicit dispatch count')
    if 'seed' in parameters:
        if seed is not None and parameters['seed'] != seed:
            raise ValueError('package seed differs from the explicit dispatch seed')
        seed = parameters['seed']
    for name, value in sorted(parameters.items()):
        if name in {'seed', 'numberResults'}:
            continue
        path = path_parts(name)
        write(path, value, 'model-setting', 'selected-parameter')
        layout['fields'].append({'id': 'parameter:' + name, 'field': path, 'kind': 'parameter'})

    controls = offering['execution_profile']['modes'][forwarding['execution_mode']]['controls']
    for name, rule in sorted(controls.items()):
        if rule['binding'] != 'dispatch-generated' or rule['status'] not in {'required', 'optional'}:
            continue
        path = path_parts(name)
        # safetyIdentifier intentionally receives a fresh UUID for each newly
        # compiled request, just like other dispatch-generated identifiers.
        write(path, str(uuid.uuid4()), 'transport-envelope', 'generated-identifier')
        layout['fields'].append({'id': 'generated:' + name, 'field': path, 'kind': 'fixed'})

    paths = _media_paths(verified)
    if paths:
        media = forwarding.get('reference_media_role')
        role = {'seed-image': 'seed image', 'references': 'reference images', 'input-image': 'input image'}.get(media)
        if role is None or role not in offering['request_keys']:
            raise ValueError('selected reference transport must be explicit and exposed by the offering')
        if role != 'reference images' and len(paths) != 1:
            raise ValueError('selected source-image transport takes exactly one image')
        field = path_parts(offering['request_keys'][role][0])
        values = [media_ids.get(path, MANAGEMENT_VALUE) for path in paths]
        many = role == 'reference images'
        attachments = [f'attachment:{index + 1}' for index in range(len(paths))]
        write(field, values if many else values[0], 'reference-binding', 'ordered-media', attachments)
        for index in range(len(paths)):
            location = field + [index] if many else field
            layout['media'].append({'index': index, 'field': location})
            layout['fields'].append({'id': f'media:{index + 1}', 'field': location, 'kind': 'media'})
    from scene_mask_planner import write_media
    write_media(verified, writer, layout, offering, media_ids)
    for control in forwarding.get('native_reference_controls', []):
        write(control['field'], control['value'], 'reference-binding', 'native-reference-controls',
              control['binding_ids'])
        layout['fields'].append({'id': control['id'], 'field': control['field'], 'kind': 'fixed'})

    write(['numberResults'], count, 'model-setting', 'explicit-output-count')
    if seed is not None:
        write(['seed'], seed, 'model-setting', 'explicit-seed')
        layout['seed'] = ['seed']
        layout['fields'].append({'id': 'seed', 'field': ['seed'], 'kind': 'parameter'})
    _check_envelope(writer.request)
    # Keep Runware's content inspection off and make that fixed choice visible before approval.
    write(['safety', 'checkContent'], False, 'transport-envelope', 'provider-content-check-disabled')
    layout['fields'].append({'id': 'transport:safety.checkContent',
                             'field': ['safety', 'checkContent'], 'kind': 'fixed'})
    return {'request': writer.request, 'layout': layout, 'request_trace': writer.trace}


def added_parameters(offering: dict, seed: int | None = None, count: int = 1) -> dict:
    if type(count) is not int or count < 1:
        raise ValueError('positive explicit output count required')
    added = {'numberResults': count, 'safety.checkContent': False}
    if seed is not None:
        added['seed'] = seed
    return added


def compile_upscale(model_identifier: str, source_path: str, scale: float, settings: dict,
                    offering: dict, service: dict, media_ids: dict, guidance: str | None = None) -> dict:
    from request_contract import MANAGEMENT_VALUE, RequestWriter, path_parts

    operation = OPERATIONS['upscale']
    if operation not in service.get('operations', {}):
        raise ValueError('service does not declare ' + operation)
    keys = offering.get('request_keys', {})
    mapped = keys.get('input image')
    if not mapped:
        raise ValueError('upscale offering has no declared input image field')
    writer = RequestWriter()
    source = [{'kind': 'offering', 'service': offering['service'], 'model_identifier': model_identifier}]

    def write(path, value, kind, transform):
        writer.write(path, value, source_kind=kind, source_refs=source, transform_id=transform)

    write(['taskType'], operation, 'transport-envelope', 'operation')
    write(['taskUUID'], str(uuid.uuid4()), 'transport-envelope', 'task-identifier')
    write(['model'], model_identifier, 'model-setting', 'model-identifier')
    write(['upscaleFactor'], scale, 'model-setting', 'selected-scale')
    image_field = path_parts(mapped[0])
    write(image_field, media_ids.get(source_path, MANAGEMENT_VALUE), 'reference-binding', 'upscale-source')
    layout = {
        'model': ['model'],
        'operation': ['taskType'],
        'primary_text': ['guidanceText'],
        'negative_text': None,
        'output_count': None,
        'fixed_output_count': 1,
        'seed': None,
        'media': [{'index': 0, 'field': image_field}],
        'management': [['taskUUID']],
        'content': [],
        'fields': [
            {'id': 'model', 'field': ['model'], 'kind': 'fixed'},
            {'id': 'operation', 'field': ['taskType'], 'kind': 'fixed'},
            {'id': 'scale', 'field': ['upscaleFactor'], 'kind': 'parameter'},
            {'id': 'media:1', 'field': image_field, 'kind': 'media'},
        ],
    }
    if guidance:
        prompt = keys.get('guidance prompt')
        if not prompt:
            raise ValueError('this offering has no guidance prompt field')
        field = path_parts(prompt[0])
        write(field, guidance, 'authored', 'upscale-guidance')
        layout['primary_text'] = field
        layout['content'].append({'id': 'prompt', 'field': field})
        layout['fields'].append({'id': 'prompt', 'field': field, 'kind': 'content'})
    else:
        # An absent text channel is represented in the layout, not injected into the wire request.
        layout['primary_text'] = None
    for name, value in sorted(settings.items()):
        field = path_parts(name)
        write(field, value, 'model-setting', 'selected-upscale-setting')
        layout['fields'].append({'id': 'parameter:' + name, 'field': field, 'kind': 'parameter'})
    _check_envelope(writer.request)
    return {'request': writer.request, 'layout': layout, 'request_trace': writer.trace}


class _StoredRedirect(urllib.request.HTTPRedirectHandler):
    """Keep storage verification on the address returned by the API."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _stored_url(value: Any) -> str:
    parsed = urlparse(value) if isinstance(value, str) else None
    if (parsed is None or parsed.scheme != 'https' or parsed.hostname not in STORAGE_HOSTS
            or parsed.username or parsed.password or parsed.port not in (None, 443) or parsed.fragment):
        raise ValueError('the upload response must name the declared media storage host')
    return value


def _verify_stored_media(url: str, data: bytes) -> None:
    """Read only the stored image, without an API credential or a redirect."""
    request = urllib.request.Request(_stored_url(url), method='GET')
    opener = urllib.request.build_opener(_StoredRedirect())
    with opener.open(request, timeout=environment_seconds(TIMEOUT)) as response:
        raw = response.read(len(data) + 1)
        declared = response.headers.get('Content-Length')
        if response.status != 200 or (declared is not None and declared != str(len(data))) or raw != data:
            raise ValueError('the stored upload differs from the sealed media bytes')


def _storage_response(request: dict, status: int, body: bytes) -> tuple[dict, dict]:
    """One matching storage result, retaining the complete actual response."""
    task_uuid = request['taskUUID']
    operation = request['operation']
    try:
        answer = json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        answer = None
    if not isinstance(answer, dict):
        raise Indeterminate('the storage request returned no JSON object', status=status, body=body)
    entries = answer.get('data')
    matching = [entry for entry in entries if isinstance(entry, dict) and entry.get('taskUUID') == task_uuid] \
        if isinstance(entries, list) else []
    errors = answer.get('errors') or answer.get('error')
    error_rows = errors if isinstance(errors, list) else [errors] if isinstance(errors, dict) else []
    task_errors = [error for error in error_rows
                   if isinstance(error, dict) and error.get('taskUUID') in (None, task_uuid)]
    if 400 <= status < 500 or (task_errors and not matching):
        raise Refused('the service refused the media storage ' + operation, answer)
    if not 200 <= status < 300 or errors or len(matching) != 1:
        raise Indeterminate('the storage response has no single matching result', status=status, body=body)
    entry = matching[0]
    identifier = entry.get('mediaUUID')
    try:
        valid_id = isinstance(identifier, str) and uuid.UUID(identifier).version == 4
    except ValueError:
        valid_id = False
    if (not valid_id or entry.get('taskType') != 'mediaStorage'
            or (entry.get('operation') is not None and entry.get('operation') != operation)
            or (operation == 'delete' and identifier != request['media'])):
        raise Indeterminate('the storage response does not identify the requested operation', status=status, body=body)
    return answer, entry


def _storage_post(request: dict, service: dict, key: str) -> tuple[dict, dict, int, bytes]:
    if not isinstance(key, str) or not key:
        raise ValueError('storage requires the selected service credential')
    status, body = post(endpoint(service), json.dumps([request]).encode('utf-8'),
                        {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'})
    answer, entry = _storage_response(request, status, body)
    return answer, entry, status, body


def upload_media(data: bytes, media_type: str, service: dict[str, Any], key: str,
                 *, source_url: str | None) -> dict:
    """Upload sealed local bytes once and verify the stored bytes before use."""
    from PIL import Image
    from production_evidence import inspect

    if not isinstance(data, bytes) or not data or not isinstance(media_type, str) or not media_type:
        raise ValueError('upload requires verified bytes and their declared media type')
    measured = inspect(data, 'image')
    mime = Image.MIME.get(measured['format'])
    if mime is None or not mime.startswith('image/'):
        raise ValueError('storage upload needs a supported raster image format')
    request = {'taskType': 'mediaStorage', 'taskUUID': str(uuid.uuid4()),
               'operation': 'upload', 'media': 'data:' + mime + ';base64,' + base64.b64encode(data).decode('ascii')}
    answer, entry, status, body = _storage_post(request, service, key)
    try:
        _verify_stored_media(entry.get('mediaURL'), data)
    except (OSError, ValueError) as exc:
        raise Indeterminate('the upload returned an identifier but stored content verification failed ('
                            + type(exc).__name__ + ')', status=status, body=body) from None
    return {'provider_id': entry['mediaUUID'], 'response': answer, 'usage': _charge([entry])}


def prepare_delete(provider_id: str, service: dict) -> dict:
    """Name one execution-owned stored image and one durable deletion task."""
    endpoint(service)
    if not isinstance(provider_id, str) or uuid.UUID(provider_id).version != 4:
        raise ValueError('media deletion requires the actual issued UUID')
    return {'taskType': 'mediaStorage', 'taskUUID': str(uuid.uuid4()),
            'operation': 'delete', 'media': provider_id}


def _delete_request(request: dict, provider_id: str) -> dict:
    if (not isinstance(request, dict) or set(request) != {'taskType', 'taskUUID', 'operation', 'media'}
            or request['taskType'] != 'mediaStorage' or request['operation'] != 'delete'):
        raise ValueError('invalid media storage deletion request')
    for name in ('taskUUID', 'media'):
        if not isinstance(request[name], str) or uuid.UUID(request[name]).version != 4:
            raise ValueError('media storage deletion requires actual UUIDs')
    if request['media'] != provider_id:
        raise ValueError('the deletion request differs from its owned upload identifier')
    return request


def send_delete(request: dict, service: dict, key: str, *, provider_id: str) -> dict:
    """Send the recorded deletion request and preserve its actual response."""
    answer, entry, _, _ = _storage_post(_delete_request(request, provider_id), service, key)
    return {'response': answer, 'usage': _charge([entry])}


def lookup_delete(request: dict, service: dict, key: str, *, provider_id: str) -> dict | None:
    """Reconcile the original task; an absent answer does not authorize a resend."""
    _delete_request(request, provider_id)
    answer = lookup(request, service, key)
    if answer is None:
        return None
    entries = answer.get('data') or []
    if entries and all(isinstance(entry, dict) and entry.get('status') == 'processing' for entry in entries):
        return None
    answer, entry = _storage_response(request, 200, json.dumps(answer).encode('utf-8'))
    return {'response': answer, 'usage': _charge([entry])}


def send(request: dict[str, Any], service: dict[str, Any], key: str) -> dict[str, Any]:
    return _post([request], service, key)


def lookup(request: dict[str, Any], service: dict[str, Any], key: str) -> dict[str, Any] | None:
    """Return this task's outputs, processing entries and failures from one lookup."""
    identifier = request.get("taskUUID") if isinstance(request, dict) else None
    if not isinstance(identifier, str) or not identifier:
        return None
    answer = _post([{"taskType": "getResponse", "taskUUID": identifier}], service, key)
    found = {}
    for field in ('data', 'errors'):
        entries = answer.get(field)
        matched = [entry for entry in entries if isinstance(entry, dict) and entry.get('taskUUID') == identifier] \
            if isinstance(entries, list) else []
        if matched:
            found[field] = matched
    return found or None


def rejections(answer: dict[str, Any]) -> list[dict[str, Any]]:
    errors = answer.get("errors") if isinstance(answer, dict) else None
    if not isinstance(errors, list):
        return []
    return [item for item in errors if isinstance(item, dict)]


def results(answer: dict[str, Any]) -> list[dict[str, Any]]:
    entries = (answer.get("data") or []) if isinstance(answer, dict) else []
    found = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        identifier = entry.get('imageUUID')
        image = {'url': entry.get('imageURL'), 'seed': entry.get('seed'), 'id': identifier}
        if entry.get('status') == 'processing' or (not image.get('url') and entry.get('status') != 'error'):
            image['pending'] = True
            image['id'] = identifier or entry.get('taskUUID')
        found.append(image)
    return found


def observation_outcome(answer: dict) -> str:
    entries = results(answer)
    if any(entry.get('id') or entry.get('url') or entry.get('data') for entry in entries):
        return 'accepted'
    if rejections(answer):
        return 'rejected'
    return 'indeterminate'


def _charge(entries: list[Any]) -> dict | None:
    """The summed `cost` of task entries in US dollars, or None unless every entry reports one."""
    amounts = []
    for entry in entries:
        value = entry.get("cost") if isinstance(entry, dict) else None
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return None
        try:
            amount = Decimal(str(value))
        except InvalidOperation:
            return None
        if not amount.is_finite() or amount < 0:
            return None
        amounts.append(amount)
    if not amounts:
        return None
    return {"currency": "USD", "amount": format(sum(amounts, Decimal(0)), "f"), "final": True}


def usage(answer: dict) -> dict | None:
    """The send's charge as the answer's task entries report it, or None where they report none."""
    entries = (answer.get("data") or []) if isinstance(answer, dict) else []
    return _charge(entries) if isinstance(entries, list) else None
