"""Resolve the actual conversational model input before and after text authoring.

The work owns the commission, sources, selected attachments and native choices.
This view derives their interface fields without writing prose, uploading media
or issuing a request. Unknown bindings remain explicit; the view establishes
neither semantic correctness nor complete provider-request acceptance.
"""
from __future__ import annotations

import copy
import io
import json
import mimetypes
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

import authoring_work
import execution_contract as c
import model_contract
from model_prompt_input import uses_tag_input
import render_contract_lib as render
import request_contract as request


CONTROL_FIELDS = ('service', 'mode', 'parameters', 'count', 'seed', 'render_intent')
INPUT_FIELDS = frozenset((*CONTROL_FIELDS, 'images'))
MEDIA_ROLES = {'none': None, 'references': 'reference images',
               'seed-image': 'seed image', 'input-image': 'input image'}
SCOPE = ('Actual acquired sources, authored text and native choices; request_fields is an '
         'unbound field template. Upload values, transport-generated fields and complete '
         'provider acceptance are outside this view. Meaning and use of sources '
         'remain the author\'s judgment.')


class AuthoringInputError(ValueError):
    """A supplied selection conflicts with its actual input contract."""

    def __init__(self, errors: list[dict]):
        self.report = {'ok': False, 'errors': copy.deepcopy(errors)}
        super().__init__('; '.join(f"{row['path']}: {row['message']}" for row in errors))


def _pointer(parts) -> str:
    return ''.join('/' + str(part).replace('~', '~0').replace('/', '~1') for part in parts)


def _problem(path: str, message: str, action: str, **details) -> dict:
    return {'path': path, 'message': message, 'required_action': action, **copy.deepcopy(details)}


def _fail(path: str, message: str, action: str, **details) -> None:
    raise AuthoringInputError([_problem(path, message, action, **details)])


def _nonempty(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(path, 'expected nonempty text', 'Supply the selected value at ' + path + '.')
    return value


def _selection(content: dict, *, require_prompt: bool) -> dict:
    for name in ('prompt', 'negative'):
        if name in content and not isinstance(content[name], str):
            _fail('/content/' + name, 'expected exact UTF-8 text',
                  'Replace content.' + name + ' with its actual text.')
    if require_prompt and not content.get('prompt', '').strip():
        _fail('/content/prompt', 'the requested delivery requires the actual prompt',
              'Write the prompt in content.prompt from the selected input, then derive it again.')
    if content.get('model') is not None and content.get('model_record') is not None:
        _fail('/content', 'select content.model or content.model_record, not both',
              'Keep the intended target at one of these two selection fields.')
    if content.get('model') is not None:
        _nonempty(content['model'], '/content/model')
    if content.get('model_record') is not None:
        if not isinstance(content['model_record'], dict):
            _fail('/content/model_record', 'expected an acquired model object',
                  'Supply the actual acquired model record at content.model_record.')
        _nonempty(content['model_record'].get('id'), '/content/model_record/id')
    weighting = content.get('weighting', 'literal')
    if not isinstance(weighting, str) or weighting not in {'literal', 'sdEmbeds', 'compel'}:
        _fail('/content/weighting', 'expected literal, sdEmbeds or compel',
              'Select the intended supported prompt grammar in content.weighting.')
    selected = content.get('model_input', {})
    if not isinstance(selected, dict) or set(selected) - INPUT_FIELDS:
        _fail('/content/model_input', 'expected only ' + ', '.join(sorted(INPUT_FIELDS)),
              'Correct content.model_input using the reported fields.')
    for name in ('service', 'mode'):
        if name in selected:
            _nonempty(selected[name], '/content/model_input/' + name)
    if 'render_intent' in selected:
        render.validate_intent(selected['render_intent'], for_generation=False)
        if ('mode' in selected
                and selected['mode'] != selected['render_intent']['execution_mode']):
            _fail('/content/model_input/mode', 'mode differs from the selected render_intent.execution_mode',
                  'Choose one operation; omit mode when render_intent already selects it.')
    if not isinstance(selected.get('parameters', {}), dict):
        _fail('/content/model_input/parameters', 'native parameters must be an object',
              'Supply the selected native parameters as nested JSON objects.')
    count = selected.get('count', 1)
    if type(count) is not int or count < 1:
        _fail('/content/model_input/count', 'count must be a positive integer',
              'Choose a positive integer count allowed by the selected interface.')
    seed = selected.get('seed')
    if seed is not None and type(seed) is not int:
        _fail('/content/model_input/seed', 'seed must be an integer or null when unselected',
              'Choose a native integer seed or leave it unselected.')
    images = selected.get('images', [])
    if not isinstance(images, list):
        _fail('/content/model_input/images', 'images must be an ordered array',
              'List each physical attachment with its acquired source and optional stable use id.')
    use_ids = set()
    for index, image in enumerate(images):
        path = '/content/model_input/images/' + str(index)
        if not isinstance(image, dict) or 'source' not in image or set(image) - {'source', 'id', 'applications'}:
            _fail(path, 'an image selection requires source and permits id and applications',
                  'Select an acquired source, its stable physical-use id and any scoped applications.')
        source_id = _nonempty(image['source'], path + '/source')
        ident = _nonempty(image.get('id', source_id), path + '/id')
        if ident in use_ids:
            _fail(path + '/id', 'image use id repeats: ' + ident,
                  'Give each physical attachment a distinct id; repeated sources need distinct use ids.')
        use_ids.add(ident)
        applications = image.get('applications', [])
        if not isinstance(applications, list):
            _fail(path + '/applications', 'applications must be an ordered array',
                  'List the selected source-application ids in their intended order.')
        seen = set()
        for offset, application in enumerate(applications):
            _nonempty(application, path + '/applications/' + str(offset))
            if application in seen:
                _fail(path + '/applications/' + str(offset), 'application id repeats: ' + application,
                      'Select each scoped use once on one physical attachment.')
            seen.add(application)
    return copy.deepcopy(selected)


def reference_bindings(basis: dict, selected_images: list[dict]) -> list[dict]:
    """Bind physical attachment IDs and scoped uses from the acquired basis alone.

    This is independent of model discovery and prompt grammar. Each application
    has exactly one physical owner; several applications may use one attachment.
    The complete application binding is also the input to the marker hash.
    """
    images = _selection({'model_input': {'images': selected_images}}, require_prompt=False).get('images', [])
    sources = basis['sources']
    applications = basis['applications']
    physical_ids = {row.get('id', row['source']) for row in images}
    seen_uses = set()
    bindings = []
    for index, image in enumerate(images):
        path = '/content/model_input/images/' + str(index)
        source_id = image['source']
        if source_id not in sources:
            _fail(path + '/source', 'selected source is absent from basis.sources: ' + source_id,
                  'Acquire the intended image in basis.sources or select an existing source.')
        # The binding pins the bytes that were acquired, not a mutable origin path.
        authoring_work.source_bytes(sources[source_id])
        attachment = index + 1
        physical_id = image.get('id', source_id)
        physical_position = len(bindings)
        bindings.append({'reference_id': physical_id, 'attachment_number': attachment})
        for offset, ident in enumerate(image.get('applications', [])):
            application_path = path + '/applications/' + str(offset)
            if ident in seen_uses:
                _fail(application_path, 'application is assigned to more than one physical attachment: ' + ident,
                      'Assign this scoped use to exactly one selected physical attachment.')
            if ident not in applications:
                _fail(application_path, 'selected application is absent from basis.applications: ' + ident,
                      'Acquire and select the application in the basis or correct this image assignment.')
            application = applications[ident]
            if application['source'] != source_id:
                _fail(application_path, 'application selects a different acquired source: ' + ident,
                      'Assign the application to the attachment carrying its selected source.')
            scope = application.get('scope')
            if not isinstance(scope, str) or not scope.strip():
                _fail('/basis/applications/' + _pointer([ident])[1:] + '/scope',
                      'a bound application requires its authored nonempty scope',
                      'Set this application scope to the selected region, subject and contribution.')
            if ident in physical_ids and ident != physical_id:
                _fail(application_path, 'application id collides with another physical image id: ' + ident,
                      'Give different physical attachments and scoped uses distinct stable ids.')
            seen_uses.add(ident)
            subjects = sorted(subject for subject, uses in basis['subjects'].items() if ident in uses)
            binding = {'reference_id': ident, 'attachment_number': attachment, 'controls': [scope],
                       'source': {'id': source_id, 'sha256': sources[source_id]['sha256']},
                       'application': {'source': source_id, 'pointer': application['pointer'],
                                       'subjects': subjects, 'requirement': ident in basis['requirements']}}
            if ident == physical_id:
                bindings[physical_position] = binding
            else:
                bindings.append(binding)
    identifiers = [binding['reference_id'] for binding in bindings]
    for ident in identifiers:
        if any(other != ident and other.startswith(ident + ':controls|') for other in identifiers):
            _fail('/content/model_input/images', 'reference ids make wording markers ambiguous: ' + ident,
                  'Choose image and application ids that cannot be confused with another wording marker.')
    return bindings


def _binding_views(bindings: list[dict], reference_text: dict) -> list[dict]:
    """Expose exact binding hashes and the spans each marker actually consumed."""
    rows = []
    for binding in bindings:
        ident = binding['reference_id']
        spans = {channel: [copy.deepcopy(trace) for trace in result['trace']
                           if trace['reference_id'] == ident]
                 for channel, result in reference_text.items()}
        rows.append({'binding': copy.deepcopy(binding), 'binding_sha256': c.content_id(binding),
                     'consumed_spans': spans})
    return rows


def image_metadata(raw: bytes) -> dict | None:
    """Measure acquired bytes, never a path that may now hold another image."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            media_type = Image.MIME.get(image.format)
            if media_type is not None:
                return {'media_type': media_type,
                        'dimensions': {'width': image.width, 'height': image.height}}
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        pass
    if raw.lstrip().startswith(b'<'):
        try:
            root = ET.fromstring(raw)
        except (ET.ParseError, ValueError):
            pass
        else:
            if root.tag in {'svg', '{http://www.w3.org/2000/svg}svg'}:
                return {'media_type': 'image/svg+xml', 'dimensions': None}
    return None


def _sources(basis: dict, selected: list[dict]) -> tuple[dict, list[dict], dict[str, bytes]]:
    for index, image in enumerate(selected):
        if image['source'] not in basis['sources']:
            _fail('/content/model_input/images/' + str(index) + '/source',
                  'selected source is absent from basis.sources: ' + image['source'],
                  'Acquire the intended image in basis.sources or select an existing source.')
    selected_ids = {row['source'] for row in selected}
    sources, raw_sources = {}, {}
    for ident, source in basis['sources'].items():
        raw = authoring_work.source_bytes(source)
        raw_sources[ident] = raw
        metadata = image_metadata(raw) if (source['format'] == 'binary' or ident in selected_ids
                                             or raw.lstrip().startswith(b'<')) else None
        origin = copy.deepcopy(source['origin'])
        sources[ident] = {'format': source['format'], 'sha256': source['sha256'],
                          'size': len(raw), 'origin': origin,
                          'origin_path': origin.get('path'), 'path': None,
                          'media_type': None, 'dimensions': None}
        if source['format'] != 'binary':
            sources[ident]['text'] = raw.decode('utf-8')
        if metadata is not None:
            sources[ident].update(metadata)
        elif ident in selected_ids:
            _fail('/basis/sources/' + _pointer([ident])[1:],
                  'selected image bytes do not decode as an image',
                  'Acquire the actual image bytes and select that source in content.model_input.images.')
    images = []
    for index, selected_image in enumerate(selected):
        source = sources[selected_image['source']]
        images.append({**copy.deepcopy(selected_image), 'id': selected_image.get('id', selected_image['source']),
                       'attachment': index + 1,
                       **{name: copy.deepcopy(source[name]) for name in
                          ('sha256', 'size', 'origin', 'origin_path', 'path', 'media_type', 'dimensions')},
                       'request_field': None})
    return sources, images, raw_sources


def matching_catalog_models(name: str, catalog) -> list[dict]:
    """Find actual target evidence while preserving an unresolved requested name."""
    from generation_references import normalize_model_name
    name = _nonempty(name, '/content/model').strip()
    models = [entry.record for entry in catalog.entries if entry.kind == 'model']
    exact = [record for record in models if record.get('id') == name]
    wanted = normalize_model_name(name)
    return exact or [record for record in models if wanted and wanted in {
        normalize_model_name(value) for value in
        [record.get('id'), record.get('label'), *(record.get('aliases') or [])] if value}]


def _target(content: dict, selection: dict, unresolved: list[dict]) -> tuple[dict, Any]:
    from model_prompt_input import resolve_prompt_input
    requested_model, service = content.get('model'), selection.get('service')
    target = {'requested_model': requested_model, 'requested_service': service,
              'model_id': None, 'service': None, 'model_identifier': None,
              'model_record': None, 'offering': None, 'execution_profile': None,
              'parameter_schema': None, 'prompt_input': resolve_prompt_input({}),
              'source': None}
    source = None
    record = content.get('model_record')
    if record is not None:
        record = copy.deepcopy(record)
        _offering_shapes(record)
        offering = model_contract.select_offering(record, service) if 'offerings' in record else None
        target['source'] = {'kind': 'acquired-model-record',
                            'sha256': authoring_work.digest(record)}
        if service and 'offerings' not in record:
            unresolved.append(_problem('/content/model_input/service',
                'the acquired record supplies no offering evidence for the requested service',
                'Acquire the intended service offering and its native input contract.'))
        if offering is not None and offering.get('schema_snapshot'):
            unresolved.append(_problem('/content/model_record/offerings',
                'the acquired record names a provider schema but supplies no acquired schema owner',
                'Select the owning enabled pack to acquire the attributed schema, or retain this external mapping as unresolved.',
                schema_snapshot=offering['schema_snapshot']))
    elif requested_model is not None:
        from catalog_retrieval.runtime import load_pack_catalog, selected_pack_settings
        from generation_payload_builder import resolve_package_target
        from runtime_snapshot import CompileRuntime
        catalog = load_pack_catalog()
        source = CompileRuntime.from_catalog(catalog, selected_pack_settings())
        matches = matching_catalog_models(requested_model, catalog)
        if not matches:
            unresolved.append(_problem('/content/model',
                'the requested target has no acquired model record in the selected runtime',
                'Acquire its actual model record or select a model from an enabled pack.',
                requested=requested_model))
            return target, None
        resolved = resolve_package_target(requested_model, service, source=source)
        record, offering = copy.deepcopy(resolved.model), copy.deepcopy(resolved.offering)
        target['parameter_schema'] = copy.deepcopy(resolved.parameter_schema)
        target['source'] = {'kind': 'catalog-record', 'model_space': resolved.model_space,
                            'sha256': authoring_work.digest(record)}
    else:
        unresolved.append(_problem('/content/model', 'no target interface has been selected',
            'Select content.model or acquire content.model_record when a native mapping is needed.'))
        return target, None
    target.update(model_id=record['id'], model_record=record, offering=offering,
                  service=(offering or {}).get('service'),
                  model_identifier=(offering or {}).get('model_identifier'),
                  prompt_input=resolve_prompt_input(record))
    owner = offering if offering is not None else record
    if service and offering is None:
        owner = {}
    if owner.get('execution_profile') is None:
        unresolved.append(_problem('/content/model_input',
            'the selected interface has no acquired execution profile for native controls',
            'Acquire the execution_profile of this exact interface before binding native controls.'))
    else:
        target['execution_profile'] = render.selected_profile(record, offering)
    return target, source


def _offering_shapes(record: dict) -> None:
    """Check declared external containers without requiring a complete model card."""
    offerings = record.get('offerings', [])
    if not isinstance(offerings, list) or any(not isinstance(row, dict) for row in offerings):
        _fail('/content/model_record/offerings', 'offerings must be an array of acquired interface objects',
              'Correct the supplied offering evidence before selecting its native fields.')
    services = set()
    for index, offering in enumerate(offerings):
        path = '/content/model_record/offerings/' + str(index)
        service = _nonempty(offering.get('service'), path + '/service')
        _nonempty(offering.get('model_identifier'), path + '/model_identifier')
        if service in services:
            _fail(path + '/service', 'the acquired record repeats a service offering: ' + service,
                  'Retain one exact offering for each service.')
        services.add(service)
        keys = offering.get('request_keys', {})
        if not isinstance(keys, dict):
            _fail(path + '/request_keys', 'request_keys must map roles to arrays of native field names',
                  'Correct the acquired native request-key evidence.')
        for role, fields in keys.items():
            if (not role.strip() or not isinstance(fields, list) or not fields
                    or any(not isinstance(field, str) or not field.strip() for field in fields)):
                _fail(path + '/request_keys' + _pointer([role]),
                      'a request role requires a nonempty array of native field names',
                      'Correct this role to use its actual array of native field names.')
            for field in fields:
                request.path_parts(field)
        if not isinstance(offering.get('constraints', {}), dict):
            _fail(path + '/constraints', 'offering constraints must be an object',
                  'Correct the acquired offering constraint evidence.')


def _media_limits(target: dict, images: list[dict], unresolved: list[dict]) -> None:
    record, offering = target['model_record'], target['offering']
    if record is None:
        return
    limit = model_contract.model_reference_limit(record)
    if 'max_reference_images' in record and limit is None:
        _fail('/content/model_record/max_reference_images', 'invalid declared reference-image bound',
              'Correct the acquired model evidence to declare a nonnegative integer bound.')
    if limit is not None and len(images) > limit:
        _fail('/content/model_input/images', f'{len(images)} images exceed model max_reference_images={limit}',
              'Select fewer physical attachments or an interface supporting the requested image input.')
    media_types = record.get('reference_input_media_types')
    if media_types is not None:
        if not isinstance(media_types, list) or any(not isinstance(item, str) for item in media_types):
            _fail('/content/model_record/reference_input_media_types', 'invalid declared image media types',
                  'Correct the acquired model media-type evidence.')
        for index, image in enumerate(images):
            if image['media_type'] not in media_types:
                _fail('/content/model_input/images/' + str(index),
                      'acquired image media type is not supported: ' + image['media_type'],
                      'Select an image with a declared supported media type, or acquire a suitable conversion as another source.',
                      expected=media_types)
    elif images:
        unresolved.append(_problem('/content/model_input/images',
            'the acquired model record does not declare accepted image media types',
            'Acquire the exact interface media-type evidence before provider delivery.'))
    constraints = (offering or {}).get('constraints', {}).get('reference_images', {})
    if constraints and not isinstance(constraints, dict):
        _fail('/content/model_record/offerings', 'invalid declared reference-image constraints',
              'Correct the selected offering evidence.')
    maximum = constraints.get('max')
    if maximum is not None:
        if type(maximum) is not int or maximum < 0:
            _fail('/content/model_record/offerings', 'reference_images.max must be a nonnegative integer',
                  'Correct the selected offering reference-image bound.')
        if len(images) > maximum:
            _fail('/content/model_input/images', f'{len(images)} images exceed offering reference_images.max={maximum}',
                  'Select fewer physical attachments or an interface supporting the requested image input.')


def _mode(profile: dict | None, selection: dict, image_count: int, unresolved: list[dict]) -> tuple[str | None, str]:
    selected_intent = selection.get('render_intent')
    selected = selected_intent['execution_mode'] if selected_intent is not None else selection.get('mode')
    if selected is not None:
        if profile is not None and selected not in profile['modes']:
            _fail('/content/model_input/mode', 'mode is not exposed by this interface: ' + selected,
                  'Select an available mode or acquire the intended interface.', expected=sorted(profile['modes']))
        return selected, 'render-intent' if selected_intent is not None else 'explicit'
    if profile is not None:
        possible = [name for name, mode in profile['modes'].items()
                    if (image_count == 0 and mode['media'] == 'none')
                    or (image_count == 1 and mode['media'] != 'none')
                    or (image_count > 1 and mode['media'] == 'references')]
        if len(possible) == 1:
            return possible[0], 'unique-media-mode'
        unresolved.append(_problem('/content/model_input/mode',
            'attachment cardinality does not select one execution mode',
            'Choose content.model_input.mode for the intended operation.',
            available=sorted(profile['modes']), compatible=sorted(possible)))
    return None, 'unresolved'


def _control_problem(row: dict, rules: dict) -> dict:
    key = row.get('parameter')
    rule = rules.get(key, {})
    binding = rule.get('binding')
    field = ('seed' if binding == 'dispatch-seed' else
             'count' if binding == 'dispatch-count' else 'parameters')
    path = '/content/model_input/' + field
    if field == 'parameters' and key:
        path += _pointer(key.split('.'))
    action = ('Supply a value matching the reported schema at ' + path + '.'
              if row['status'] in {'value-required', 'range-required', 'schema-invalid'} else
              'Remove or correct the supplied value at ' + path + ' using the selected interface controls.')
    return _problem(path, row['message'], action,
                    **{name: value for name, value in row.items()
                       if name not in {'message', 'required_action'}})


def _native_values(target: dict, source, selection: dict, mode: str | None,
                   intent: dict | None, authoring_request: dict | None,
                   unresolved: list[dict], *, acquiring: bool) -> tuple[dict | None, list[dict], dict | None, dict]:
    profile, record = target['execution_profile'], target['model_record']
    authored = copy.deepcopy(selection.get('parameters', {}))
    bound, chosen = None, None
    if record is not None:
        model_contract.validate_output_count(record, selection.get('count', 1))
    if profile is None or mode is None:
        return None, [], None, authored, chosen
    import model_authoring_policy as policy
    if record.get('authoring_policy') is not None:
        if source is None:
            unresolved.append(_problem('/content/model_record/authoring_policy',
                'this external record names a policy without its acquired owning pack',
                'Select its owning enabled model pack to resolve policy-backed native choices.'))
        else:
            chosen = policy.resolve(record, source=source)
            if acquiring and 'rating' not in (intent or {}):
                unresolved.append(_problem('/content/model_input/render_intent/rating',
                    'Choose a declared rating before writing this model input.',
                    'Set model_input.render_intent with artifact_type render-intent, execution_mode '
                    + mode + ' and rating from ' + ', '.join(chosen['policy']['content_rating']['values'])))
            else:
                policy.rating_choice(chosen, intent,
                    source={'pointer': ['content', 'model_input', 'render_intent', 'rating']})
            resolution = (intent or {}).get('resolution_request')
            bound = policy.binding(chosen, target['offering'], resolution=resolution, request=authoring_request)
            authored = policy.bound_parameters(bound, authored, resolution=resolution)
    else:
        policy.rating_choice(None, intent)
    rules = profile['modes'][mode]['controls']
    effective, decisions, errors = None, [], []
    try:
        effective, decisions = render.resolve_parameters(record, profile, mode, authored)
    except render.ParameterErrors as error:
        for row in error.problems:
            (unresolved if row['status'] in {'value-required', 'range-required'} else errors).append(
                _control_problem(row, rules))
    contract = {'model_card': {'execution_profile': profile}, 'intent': {'execution_mode': mode}}
    try:
        render.dispatch_values(contract, seed=selection.get('seed'), count=selection.get('count', 1))
    except render.ParameterErrors as error:
        for row in error.problems:
            missing_seed = (row['status'] == 'value-required'
                            and rules.get(row.get('parameter'), {}).get('binding') == 'dispatch-seed'
                            and selection.get('seed') is None)
            (unresolved if missing_seed else errors).append(_control_problem(row, rules))
    if errors:
        raise AuthoringInputError(errors)
    return effective, decisions, bound, authored, chosen


def _field_template(target: dict, mode: str, parameters: dict, selection: dict,
                    content: dict, images: list[dict], unresolved: list[dict]) -> tuple[dict | None, list[list]]:
    offering = target['offering']
    if offering is None:
        unresolved.append(_problem('/content/model_input/service',
            'the acquired target has no service request_keys mapping',
            'Acquire the intended native field mapping before provider delivery.'))
        return None, []
    profile = target['execution_profile']
    rules = profile['modes'][mode]['controls']
    writer, owned = request.RequestWriter(), []

    def write(path: list, value: Any, owner: str) -> None:
        if any(request.overlaps(path, other) for other in owned):
            _fail('/content/model_input', 'two input owners overlap at native field ' + '.'.join(map(str, path)),
                  'Correct the exact interface mapping so text, media and native controls own distinct fields.')
        writer.write(path, value, source_kind=owner, source_refs=[], transform_id='identity')
        owned.append(path)

    native_fields = []
    for key, rule in sorted(rules.items()):
        path = request.path_parts(key)
        if rule['binding'] == 'package' and request.present(parameters, path):
            write(path, request.get(parameters, path), 'native-parameter')
            native_fields.append(path)
        elif rule['status'] in {'required', 'optional'}:
            if rule['binding'] == 'dispatch-count':
                write(path, selection.get('count', 1), 'count')
                native_fields.append(path)
            elif rule['binding'] == 'dispatch-seed' and selection.get('seed') is not None:
                write(path, selection['seed'], 'seed')
                native_fields.append(path)
            elif rule['binding'] == 'dispatch-generated':
                unresolved.append(_problem('/request_fields' + _pointer(path),
                    'this native field is generated by the actual transport',
                    'Bind this field through the selected transport when preparing a real request.', request_field=path))
    model_key = model_contract.request_key(offering, model_contract.MODEL_ROLE)
    if model_key is not None:
        _nonempty(target['model_identifier'], '/content/model_record/offerings/model_identifier')
        write(request.path_parts(model_key), target['model_identifier'], 'model')
    for name, role in [('prompt', model_contract.PROMPT_ROLE), ('negative', model_contract.NEGATIVE_ROLE)]:
        key = model_contract.request_key(offering, role)
        value = content.get(name, '')
        if key is not None and (name == 'prompt' or name in content):
            write(request.path_parts(key), value, name)
        elif value:
            unresolved.append(_problem('/content/' + name,
                'the selected interface has no native request key for this text channel',
                'Apply the selected interface text-channel contract in the actual authored content; no text is moved or discarded.'))
    media = profile['modes'][mode]['media']
    if images:
        key = model_contract.required_request_key(offering, MEDIA_ROLES[media])
        field = request.path_parts(key)
        values = []
        for index, image in enumerate(images):
            image['request_field'] = field + [index] if media == 'references' else list(field)
            placeholder = '<UPLOAD_IMAGE_' + str(image['attachment']) + '>'
            image['placeholder'] = placeholder
            values.append(placeholder)
            unresolved.append(_problem('/request_fields' + _pointer(image['request_field']),
                'the acquired image has no provider upload value',
                'Bind the captured image through the actual provider media transport before dispatch.',
                request_field=image['request_field'], placeholder=placeholder,
                source=image['source'], sha256=image['sha256']))
        write(field, values if media == 'references' else values[0], 'image')
    return writer.request, native_fields


def _native_subschema(schema: dict, path: list[str], root: dict, seen=frozenset()) -> dict:
    """Project necessary field constraints, preserving conjunction and root refs."""
    if schema is False:
        return {'not': {}}
    if schema is True or not isinstance(schema, dict):
        return {}
    if not path:
        return schema
    identity = (id(schema), tuple(path))
    if identity in seen:
        return {}
    seen = seen | {identity}
    parts = []
    reference = schema.get('$ref')
    if isinstance(reference, str) and reference.startswith('#'):
        from state_protocol import schema_documents
        resolved, owner = schema_documents().resolve_ref(reference, root)
        parts.append(_native_subschema(resolved, path, owner, seen))
    child = schema.get('properties', {}).get(path[0])
    if child is not None:
        parts.append(_native_subschema(child, path[1:], root, seen))
    for branch in schema.get('allOf', []):
        parts.append(_native_subschema(branch, path, root, seen))
    for word in ('anyOf', 'oneOf'):
        if word in schema:
            # Other request fields may select a branch. A value must satisfy
            # at least one branch's field constraints; absent field evidence
            # in a branch imposes no invented restriction on the value.
            parts.append({'anyOf': [_native_subschema(branch, path, root, seen)
                                    for branch in schema[word]]})
    parts = [part for part in parts if part]
    return parts[0] if len(parts) == 1 else {'allOf': parts} if parts else {}


def _media_shape_schema(schema: dict, root: dict, seen=frozenset()) -> dict:
    """Retain known carrier cardinality without testing invented upload values."""
    if not isinstance(schema, dict) or id(schema) in seen:
        return {}
    seen = seen | {id(schema)}
    result = {name: schema[name] for name in ('type', 'minItems', 'maxItems') if name in schema}
    reference = schema.get('$ref')
    if isinstance(reference, str) and reference.startswith('#'):
        from state_protocol import schema_documents
        resolved, owner = schema_documents().resolve_ref(reference, root)
        result.setdefault('allOf', []).append(_media_shape_schema(resolved, owner, seen))
    for word in ('allOf', 'anyOf', 'oneOf'):
        if word in schema:
            result.setdefault('anyOf' if word == 'oneOf' else word, []).extend(
                _media_shape_schema(branch, root, seen) for branch in schema[word])
    return result


def _provider_native_checks(target: dict, fields: dict, native_fields: list[list], images: list[dict]) -> None:
    """Check definite native-value constraints; do not test an invented wire request.

    A selected control subtree is a complete value, even before prompt text.
    Provider schema alternatives at its request path are necessary admissible
    forms, not proof of a selected whole-request branch. Supported numeric and
    measured-media rules consume the actual assembled native fields separately.
    """
    found = target['parameter_schema']
    if found is None:
        return
    from model_schema_numeric import validate_against_schema as numeric_check
    from state_protocol import validate_against_schema
    schema, errors = found['schema'], []
    for path in native_fields:
        local = _native_subschema(schema, path, schema)
        errors.extend(validate_against_schema(request.get(fields, path), local, '$' + _pointer(path), schema))
    metadata = {}
    media_fields = set()
    for image in images:
        field = image['request_field']
        if field:
            media_fields.add(tuple(field[:-1] if type(field[-1]) is int else field))
        if field and type(field[-1]) is int:
            dimensions = image['dimensions'] or {}
            metadata.setdefault('.'.join(field[:-1]), []).append({'size': image['size'], **dimensions})
    for field in sorted(media_fields):
        local = _media_shape_schema(_native_subschema(schema, list(field), schema), schema)
        errors.extend(validate_against_schema(request.get(fields, list(field)), local,
                                             '$' + _pointer(field), schema))
    errors.extend(numeric_check(fields, {'x-constraints': schema.get('x-constraints', [])}, media=metadata))
    if errors:
        _fail('/content/model_input/parameters',
              'the acquired provider schema refuses selected native values: ' + '; '.join(dict.fromkeys(errors)),
              'Correct the selected input fields against the acquired provider schema.',
              observed_at=found.get('observed_at'))


def _resolve(work: dict, *, require_prompt: bool, for_rendition: bool = False) -> tuple[dict, dict[str, bytes]]:
    resolved = authoring_work.resolve_work(copy.deepcopy(work), complete=False)
    content, basis = resolved['content'], resolved['context']
    unresolved = []
    selected = authoring_work.selected_depiction(basis)
    if 'depiction' in basis and selected is None:
        problem = ('/basis/depiction/selected', 'the open proposals have no selection',
                   'Use authoring_work.py context WORK --choose ID to select the depiction, '
                   'or --clear-depiction when the work is already directed.')
        if require_prompt or for_rendition:
            _fail(*problem)
        unresolved.append(_problem(*problem))
    selection = _selection(content, require_prompt=require_prompt)
    target, source = _target(content, selection, unresolved)
    tags = uses_tag_input(target)
    if tags:
        if not set(selection).issubset(CONTROL_FIELDS):
            _fail('/content/model_input', 'expected only ' + ', '.join(CONTROL_FIELDS),
                  'Supply the selected generation controls.')
        selected_mode = (selection.get('render_intent') or {}).get('execution_mode', selection.get('mode'))
        if selected_mode is not None and selected_mode != 'text-to-image':
            _fail('/content/model_input/mode', 'expected text-to-image', 'Use the selected generation mode.')
    sources, images, raw_sources = _sources(basis, selection.get('images', []))
    from model_rendition import resolve_reference_text
    bindings = reference_bindings(basis, selection['images']) if images else []
    reference_text = {}
    for name in ('prompt', 'negative'):
        try:
            reference_text[name] = resolve_reference_text(content.get(name, ''), bindings)
            by_id = {row['reference_id']: row for row in bindings}
            for trace in reference_text[name]['trace']:
                if trace['field'] == 'controls' and 'controls' in by_id[trace['reference_id']]:
                    trace['binding_sha256'] = c.content_id(by_id[trace['reference_id']])
        except ValueError as error:
            from production_diagnostics import ProductionError
            if isinstance(error, ProductionError):
                raise
            _fail('/content/' + name, str(error),
                  'Correct the reference marker or select the image use named by its stable id.')
    delivered_content = copy.deepcopy(content)
    for name in ('prompt', 'negative'):
        if name in delivered_content:
            delivered_content[name] = reference_text[name]['text']
    if basis['request'] is None or not basis['request'].strip():
        unresolved.append(_problem('/basis/request', 'the actual commission has not been acquired',
            'Acquire the exact request in the work basis.'))
    if not content.get('prompt', '').strip():
        unresolved.append(_problem('/content/prompt', 'prompt text has not been authored',
            'Write the prompt from the current request, selected sources and native choices.'))
    if target['prompt_input']['mode'] == 'none' and (content.get('prompt') or content.get('negative')):
        _fail('/content/prompt', 'the acquired target declares no prompt text surface',
              'Keep text outside this target input or select an interface that accepts the requested text.')
    if not tags:
        _media_limits(target, images, unresolved)
    if tags and target['execution_profile'] is not None and not {'render_intent', 'mode'}.intersection(selection):
        mode, mode_source = 'text-to-image', 'generation-profile'
    else:
        mode, mode_source = _mode(target['execution_profile'], selection, len(images), unresolved)
    intent = copy.deepcopy(selection.get('render_intent'))
    if intent is None and mode in render.MODES:
        intent = {'artifact_type': 'render-intent', 'execution_mode': mode}
    if intent is not None:
        render.validate_intent(intent, for_generation=False)
    authoring_request = ({'path': '#/basis/request', 'sha256': basis['request_sha256'], 'text': basis['request']}
                         if isinstance(basis['request'], str) and basis['request'].strip() else None)
    parameters, decisions, policy, supplied_parameters, policy_selection = _native_values(
        target, source, selection, mode, intent, authoring_request, unresolved,
        acquiring=not (require_prompt or for_rendition or content.get('prompt') or 'render_intent' in selection))
    weighting, fields = content.get('weighting', 'literal'), None
    model_prompt, model_negative = reference_text['prompt']['text'], reference_text['negative']['text']
    native_controls = []
    if target['execution_profile'] is not None and mode is not None:
        render.media_check(target['execution_profile'], mode, reference_count=len(images), offering=target['offering'])
        current_parameters = parameters if parameters is not None else supplied_parameters
        try:
            syntax = render.resolve_prompt_syntax(target['model_record'], target['execution_profile'], mode, current_parameters)
        except render.ParameterErrors as error:
            if any(row['status'] not in {'value-required', 'range-required'} for row in error.problems):
                raise
            syntax = None
        if syntax is not None:
            if 'weighting' in content and content['weighting'] != syntax:
                _fail('/content/weighting', 'authored grammar differs from the selected native prompt syntax: ' + syntax,
                      'Choose matching content.weighting and native parser controls for this interface.')
            weighting = syntax
        if (syntax is not None and target['model_record'] is not None and reference_text['prompt']['text'].strip()
                and target['model_record'].get('negative_transport_mode')):
            from generation_payload_builder import prepare_text_transports
            from model_authoring_policy import render_channels, verify_rating
            receipt = content.get('documents', {}).get('retrieval_record')
            vocabulary = receipt.get('vocabulary') if isinstance(receipt, dict) else None
            rendered = render_channels({
                'prompt': reference_text['prompt'],
                'negative_prompt': reference_text['negative'],
                'integrated_prompt': {'text': reference_text['prompt']['text']},
                'native_negative': {'text': reference_text['negative']['text']}},
                policy_selection, intent, syntax=syntax,
                recommended_positive=target['model_record'].get('recommended_positive_prompt', ''),
                dialect=vocabulary.get('dialect_guidance') if isinstance(vocabulary, dict) else None)
            model_text = prepare_text_transports(
                model_id=target['model_id'], model_record=target['model_record'],
                prompt=rendered['prompt'], negative_prompt=rendered['negative_prompt'],
                integrated_prompt=rendered['integrated_prompt'], native_negative=rendered['native_negative'],
                negative_transport='auto', critical_avoidance_integrated=False,
                recommendation_exclusions=(), weighting_syntax=syntax)
            if policy_selection is not None:
                verify_rating(model_text['selected_prompt'], model_text['selected_negative'],
                              policy_selection, intent, syntax=syntax,
                              dialect=vocabulary.get('dialect_guidance') if isinstance(vocabulary, dict) else None)
            model_prompt, model_negative = model_text['selected_prompt'], model_text['selected_negative']
            delivered_content['prompt'], delivered_content['negative'] = model_prompt, model_negative
        elif target['model_record'] is not None and not target['model_record'].get('negative_transport_mode'):
            unresolved.append(_problem('/content/model_record/negative_transport_mode',
                'the acquired model record does not declare its negative transport',
                'Acquire the model record negative_transport_mode before finalizing its text channels.'))
        projected, native_fields = _field_template(target, mode, current_parameters, selection, delivered_content, images, unresolved)
        if projected is not None:
            _provider_native_checks(target, projected, native_fields, images)
            native_controls = [{'request_field': list(path), 'value': copy.deepcopy(request.get(projected, path))}
                               for path in native_fields]
        if parameters is not None:
            fields = projected
        if require_prompt and intent is not None:
            render.validate_intent(intent, prompt=reference_text['prompt']['text'])
            if parameters is not None and (not target['model_record'].get('authoring_policy') or policy is not None):
                def compile_actual():
                    return render.compile_contract(target['model_record'], target['offering'], intent,
                        selection.get('parameters', {}), prompt=reference_text['prompt']['text'], reference_count=len(images),
                        authoring_request=authoring_request)
                if source is None:
                    compiled = compile_actual()
                else:
                    with source.using(authoring=True):
                        compiled = compile_actual()
                if compiled['parameters'] != parameters:
                    _fail('/content/model_input/parameters', 'final rendering resolves different native parameters',
                          'Reacquire the selected target inputs and derive the complete input again.')
    applications = copy.deepcopy(basis['applications'])
    for application in applications.values():
        ident = application['source']
        if basis['sources'][ident]['format'] == 'binary':
            application['value'] = {'source': ident, 'sha256': sources[ident]['sha256'],
                                    'media_type': sources[ident]['media_type']}
    binding_views = _binding_views(bindings, reference_text)
    binding_by_id = {row['binding']['reference_id']: row for row in binding_views}
    for image in images:
        image['application_bindings'] = [copy.deepcopy(binding_by_id[ident])
                                         for ident in image.get('applications', [])]
    view = {'artifact_type': 'authoring-model-input',
            'scope': ('Review the text and generation controls against the applied sources. '
                      'Request fields are a template pending native preparation.' if tags else SCOPE),
            **{name: copy.deepcopy(basis[name]) for name in
               ('operation', 'focus', 'request', 'request_sha256', 'subjects', 'requirements', 'baseline')},
            'applications': applications, 'sources': sources,
            'content': content, 'changes': resolved['changes'], 'target': target,
            'mode': mode, 'mode_source': mode_source,
            'render_intent': intent,
            'authored_parameters': copy.deepcopy(selection.get('parameters', {})),
            'parameters': parameters, 'native_controls': native_controls, 'parameter_decisions': decisions,
            'authoring_policy': policy, 'count': selection.get('count', 1),
            'count_source': 'explicit' if 'count' in selection else 'default-single-operation',
            'seed': selection.get('seed'), 'prompt': model_prompt,
            'negative': model_negative, 'weighting': weighting,
            **({} if tags else {'images': images, 'reference_text': reference_text,
                                'reference_bindings': binding_views}),
            'request_fields': fields, 'unresolved': unresolved}
    if selected is not None:
        view['selected_depiction'] = selected
    if 'comparison_changes' in resolved:
        view['comparison_changes'] = resolved['comparison_changes']
    return view, raw_sources


def resolve_input(work: dict, *, require_prompt: bool = False) -> dict:
    """Derive one current input, including unresolved pre-prose selections.

    Missing evidence or unanswered native choices remain in ``unresolved``.
    Invalid supplied values raise ``ValueError`` with their owning locations.
    ``require_prompt`` requires text and a choice for any open comparison. It is neither
    an acceptance decision nor a requirement that provider bindings be ready.
    The returned graph is independent of the editable work.
    """
    return _resolve(work, require_prompt=require_prompt)[0]


def materialize_input(work: dict, out_dir: Path, *, require_prompt: bool = False,
                      for_rendition: bool = False) -> dict:
    """Copy acquired source bytes for inspection, preserving the same projection.

    All ``path`` values are relative to ``out_dir`` so a surrounding package can
    be moved or published after staging. Original paths are provenance only.
    Equal acquired bytes can share a file; the authored attachment rows retain
    their own order, stable use id and source identity. Existing different bytes
    at a derived filename are a conflict, never silently reused or overwritten.
    """
    view, raw_sources = _resolve(work, require_prompt=require_prompt, for_rendition=for_rendition)
    if for_rendition:
        for index, image in enumerate(view.get('images', [])):
            if not image.get('applications'):
                _fail('/content/model_input/images/' + str(index) + '/applications',
                      'the rendition handoff requires scoped applications for each selected image',
                      'Assign at least one scoped application for this actual attachment.')
    root = Path(out_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for ident, row in view['sources'].items():
        suffix = ('.jpg' if row['media_type'] == 'image/jpeg' else
                  mimetypes.guess_extension(row['media_type']) if row['media_type'] else None)
        suffix = suffix or {'text': '.txt', 'json': '.json', 'binary': '.bin'}[row['format']]
        relative = 'sources/' + row['sha256'] + suffix
        path = c.local(root, relative, exists=False)
        raw = raw_sources[ident]
        if path.exists():
            if not path.is_file() or path.read_bytes() != raw:
                _fail('/sources/' + _pointer([ident])[1:] + '/path',
                      'the materialized source location contains different bytes: ' + relative,
                      'Choose another output directory or restore the acquired bytes at that derived path.')
        else:
            c.atomic(path, raw, replace=False, durable=False)
        row['path'] = relative
    for image in view.get('images', []):
        image['path'] = view['sources'][image['source']]['path']
    for application in view['applications'].values():
        application['source_path'] = view['sources'][application['source']]['path']
    _record_assembly(root, view)
    return view


def writing_context(view: dict) -> dict:
    """Put selected input contributions beside the request at the writing handoff.

    Image uses come from authored applications. Native fields come from the
    selected interface's actual projection. This view decides no visual meaning
    and creates no second editable prompt or source-use document.
    """
    from model_rendition import verbatim_scope_uses

    def application(ident: str) -> dict:
        selected = view['applications'][ident]
        return {'id': ident, 'pointer': selected['pointer'], 'scope': selected.get('scope'),
                'subjects': sorted(subject for subject, uses in view['subjects'].items() if ident in uses),
                'required': ident in view['requirements']}

    context = {'request': view['request'], 'operation': view['operation'],
               'native_fields': copy.deepcopy(view['native_controls']),
               'current_text': {'prompt': view['prompt'], 'negative': view['negative']},
               'baseline_role': ('none' if view['baseline'] is None else
                                 'amendment' if view['operation'] == 'amend' else 'comparison'),
               'baseline': copy.deepcopy(view['baseline'])}
    if 'selected_depiction' in view:
        context['selected_depiction'] = view['selected_depiction']
    decisions = authoring_work.framing_decisions(view)
    if decisions:
        context['framing'] = decisions
    if uses_tag_input(view['target']):
        context['source_context'] = [
            {'id': ident, 'path': row.get('path'), 'media_type': row['media_type'],
             'applications': [application(key) for key, use in view['applications'].items()
                              if use['source'] == ident]}
            for ident, row in view['sources'].items()]
        return context
    selected_uses = {ident for row in view.get('images', []) for ident in row.get('applications', [])}
    images = [{**{key: copy.deepcopy(row.get(key)) for key in
                  ('id', 'source', 'attachment', 'path', 'request_field')},
               'applications': [application(ident) for ident in row.get('applications', [])]}
              for row in view.get('images', [])]
    source_context = []
    for ident, row in view['sources'].items():
        attachments = [image['attachment'] for image in view.get('images', []) if image['source'] == ident]
        uses = [application(key) for key, use in view['applications'].items()
                if use['source'] == ident and key not in selected_uses]
        if not attachments or uses:
            source_context.append({'id': ident, 'path': row.get('path'), 'media_type': row['media_type'],
                                   'attached_as': attachments, 'applications_without_image_assignment': uses})
    return {**context, 'selected_images': images, 'source_context': source_context,
            'verbatim_scope_uses': verbatim_scope_uses(view['reference_text'])}


def rendition_task(view: dict, *, work_path: Path, out_dir: Path) -> dict:
    """Describe the actual received input for continued writing in the same work.

    Marker consumption is evidence about exact spans, not a test of whether
    the author has conveyed a source use elsewhere or selected a native field.
    """
    path = str(Path(work_path).resolve())
    tags = uses_tag_input(view['target'])
    return {
        'artifact_type': 'authoring-rendition-task', 'state': 'intermediate',
        'writing_context': writing_context(view),
        'request': view['request'], 'request_sha256': view['request_sha256'],
        'operation': view['operation'], 'focus': view['focus'],
        'subjects': copy.deepcopy(view['subjects']), 'requirements': copy.deepcopy(view['requirements']),
        'sources': copy.deepcopy(view['sources']), 'applications': copy.deepcopy(view['applications']),
        'prompt': view['prompt'], 'negative': view['negative'],
        **({} if tags else {
            'image_root': str(Path(out_dir).resolve()), 'images': copy.deepcopy(view['images']),
            'reference_text': copy.deepcopy(view['reference_text']),
            'reference_bindings': copy.deepcopy(view['reference_bindings']),
            'binding_consumption': ('Optional marker traces record exact spans. Authors can use direct prose or native fields '
                'to express source uses. The author assesses their meaning with the actual images and request.')}),
        'target': copy.deepcopy(view['target']), 'mode': view['mode'],
        'render_intent': copy.deepcopy(view['render_intent']),
        'authored_parameters': copy.deepcopy(view['authored_parameters']),
        'parameters': copy.deepcopy(view['parameters']),
        'native_controls': copy.deepcopy(view['native_controls']),
        'parameter_decisions': copy.deepcopy(view['parameter_decisions']),
        'count': view['count'], 'count_source': view['count_source'], 'seed': view['seed'],
        'weighting': view['weighting'], 'request_fields': copy.deepcopy(view['request_fields']),
        'unresolved': copy.deepcopy(view['unresolved']),
        'authoring_action': authoring_work.rendition_action(view['operation'], tags=tags,
            selected_depiction=view.get('selected_depiction')),
        'editable': {'work': path, 'basis': {'path': path, 'pointer': '/basis'},
                     'applications': {'path': path, 'pointer': '/basis/applications'},
                     'content': {'path': path, 'pointer': '/content'},
                     **({} if tags else {'images': {'path': path, 'pointer': '/content/model_input/images'}}),
                     'native_choices': {'path': path, 'pointer': '/content/model_input'},
                     'prompt': {'path': path, 'pointer': '/content/prompt'},
                     'negative': {'path': path, 'pointer': '/content/negative'}},
    }


def _record_assembly(root: Path, view: dict) -> None:
    """Retain observed derived inputs and their order, without review assertions."""
    raw = c.encoded(view)
    digest = c.digest(raw)
    relative = 'assemblies/' + digest + '.json'
    snapshot = c.local(root, relative, exists=False)
    if snapshot.exists():
        if not snapshot.is_file() or snapshot.read_bytes() != raw:
            _fail('/assemblies', 'the derived input snapshot contains different bytes: ' + relative,
                  'Choose another output directory or restore the retained input snapshot.')
    else:
        c.atomic(snapshot, raw, replace=False, durable=False)
    journal = c.local(root, 'assemblies.jsonl', exists=False)
    if not journal.exists():
        try:
            c.atomic(journal, b'', replace=False, durable=False)
        except FileExistsError:
            pass
    with c.file_lock(journal):
        previous = journal.read_bytes()
        try:
            observations = [c.decode(line) for line in previous.splitlines()]
            if previous and not previous.endswith(b'\n'):
                raise ValueError('last observation is incomplete')
            for row in observations:
                c.exact(row, {'input_sha256', 'snapshot', 'observed_at'}, 'input assembly observation')
                c.sha(row['input_sha256'])
                if row['snapshot'] != 'assemblies/' + row['input_sha256'] + '.json':
                    raise ValueError('observation names a different content snapshot')
        except (ValueError, TypeError) as error:
            _fail('/assemblies.jsonl', 'the retained assembly observations are invalid: ' + str(error),
                  'Preserve and repair the observation file, or choose another output directory.')
        if observations and observations[-1]['input_sha256'] == digest:
            return
        observation = {'input_sha256': digest, 'snapshot': relative, 'observed_at': c.now()}
        line = json.dumps(observation, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8') + b'\n'
        c.atomic(journal, previous + line, replace=True, durable=False)
