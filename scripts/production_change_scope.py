"""Compare retained authoring owners to select current amendment knowledge.

The author declares the intended change. Exact structured values can enlarge
that scope and detect a conflicting retention; prompt prose is never classified.
The declaration supplies neither source authority nor permission to publish.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import execution_contract as c
from production_diagnostics import same_json

RETAIN_SCOPES = ('identity', 'source-authority', 'depiction', 'rendition', 'finish',
                 'target', 'execution', 'controls', 'references', 'recording')
CHANGE_SCOPES = ('definition', 'source-authority', 'depiction', 'depiction.view',
                 'references', 'rendition', 'rendition.prompt', 'controls', 'controls.parameters',
                 'controls.render-intent', 'target', 'execution', 'recording', 'recording.slot')
PROFILE_BY_SCOPE = {
    'definition': 'amend-definition', 'source-authority': 'amend-definition',
    'depiction': 'amend-depiction', 'references': 'amend-references',
    'rendition': 'amend-rendition', 'controls': 'amend-controls',
    'target': 'retarget', 'execution': 'amend-execution', 'recording': 'amend-recording',
}
PROFILES = frozenset(PROFILE_BY_SCOPE.values())
RETAIN_OWNER = {'identity': 'definition', 'finish': 'controls.render-intent'}
TEXT_DOCUMENTS = {'negative', 'integrated_prompt', 'native_negative'}
DEFINITION_FIELDS = {'id', 'domain', 'identity', 'identity_contract_ref',
    'species_morphology_profile_ref', 'individual_morphology_contract_ref',
    'resolved_morphology', 'frame_character', 'load_bearing_part_measurements'}
TASK_META = {'task_id', 'production_id', 'authority', 'route_reading', 'work_basis',
             'authored_basis', 'execution_decisions', 'delivery', 'generation', 'image_input', 'authored', 'upscale'}
TASK_DEPICTION = {'direction', 'criteria', 'world_views', 'moment_views', 'scene_materials'}
TASK_KNOWN = TASK_META | TASK_DEPICTION | {'sources', 'recording', 'route', 'features',
    'artifact', 'execution', 'semantic_edit', 'upload_sources', 'generation_model_requirements'}


def validate_change_scope(value: dict | None) -> None:
    if value is None:
        return
    c.exact(value, {'retain', 'change'}, 'amendment change scope')
    for key, allowed in (('retain', RETAIN_SCOPES), ('change', CHANGE_SCOPES)):
        rows = value[key]
        if (not isinstance(rows, list) or any(not isinstance(item, str) for item in rows)
                or len(set(rows)) != len(rows) or set(rows) - set(allowed)):
            raise ValueError('change_scope.' + key + ' must contain distinct names from: ' + ', '.join(allowed))
    if not value['change']:
        raise ValueError('change_scope.change must name the intended amendment')
    changed = {item.split('.')[0] for item in value['change']}
    for retained in value['retain']:
        owner = RETAIN_OWNER.get(retained, retained)
        # Finishing is independent of seed, count and numeric parameters.
        conflict = (owner in value['change'] or 'controls' in value['change']) if retained == 'finish' else owner in changed
        if conflict:
            raise ValueError('change_scope cannot both retain and change ' + retained)


def _read(root: Path, path: str, read_source=None) -> bytes:
    selected = Path(path)
    if selected.is_absolute():
        try:
            path = selected.relative_to(root.resolve()).as_posix()
        except ValueError:
            # Reference and pack owners declare absolute original sources.
            # They retain their own provenance and byte validation; the task
            # reader's Studio-relative namespace cannot identify these files.
            return getattr(read_source, 'read_external', c.read)(selected)
    return read_source(path) if read_source is not None else c.read(c.local(root, path))


def _selected(root: Path, value, *, text=False, read_source=None):
    if not isinstance(value, dict) or 'file' not in value:
        return copy.deepcopy(value)
    raw = _read(root, value['file'], read_source)
    result = raw.decode('utf-8') if text and 'field' not in value else c.decode(raw)
    for part in value.get('field', []):
        result = result[part]
    return result


def _document_witnesses(documents: dict) -> None:
    """Drop only generated fields at their documented owning locations."""
    plot = documents.get('plot')
    if isinstance(plot, dict) and isinstance(plot.get('approved'), dict):
        plot['approved'].pop('content_sha256', None)
    retrieval = documents.get('retrieval_record')
    if isinstance(retrieval, dict):
        retrieval.pop('context', None)
        retrieval.pop('settled', None)
    visual = documents.get('visual_continuity')
    if isinstance(visual, dict):
        if isinstance(visual.get('basis'), dict):
            visual['basis'].pop('sha256', None)
        for subject in (visual.get('subjects') or {}).values():
            for selected in subject.get('identity_refs', []):
                selected.pop('source_sha256', None)
                selected.pop('reference_number', None)


def _measured(root: Path, path: str, witnesses: dict, *, read_source=None, retained=False) -> str:
    witness = witnesses.get(path)
    digest = witness.get('sha256') if isinstance(witness, dict) else witness
    if retained and digest is not None:
        return digest
    raw = c.read(Path(path)) if read_source is None and Path(path).is_absolute() else _read(root, path, read_source)
    return c.digest(raw)


def _evidence(root: Path, evidence, witnesses: dict, *, read_source=None, retained=False):
    result = copy.deepcopy(evidence)
    if isinstance(result, dict) and isinstance(result.get('path'), str):
        path = result.pop('path')
        result['sha256'] = _measured(root, path, witnesses, read_source=read_source, retained=retained)
    return result


def _render_owners(value):
    """Separate selected treatment from operation, rating and resolution controls."""
    render = copy.deepcopy(value)
    mode, resolution, rating = None, None, None
    if isinstance(render, dict):
        render.pop('artifact_type', None)
        mode = render.pop('execution_mode', None)
        # The expression binds authored text; rendition owns that text.
        render.pop('prompt_expression', None)
        resolution = render.pop('resolution_request', None)
        rating = render.pop('rating', None)
    return render or None, mode, resolution, rating


def _external_owners(root: Path, external: dict, *, read_source=None, retained=False) -> dict:
    """Use declared request paths, without interpreting provider field names."""
    import request_contract as rc
    plan = external.get('image_input')
    if isinstance(plan, str):
        plan = c.decode(_read(root, plan, read_source))
    if not isinstance(plan, dict):
        if external.get('request') is not None:
            raise ValueError('external request has no selected native field binding')
        return {'controls': None, 'negative': None, 'wording_fields': None, 'target': None,
                'transport': None, 'vocabulary_record': None, 'prompt': None,
                'count': None, 'seed': None}
    binding = plan.get('external_request') or {}
    model = plan.get('model') or {}
    request = copy.deepcopy(external.get('request'))
    if request is None:
        request = copy.deepcopy(binding.get('request'))
    if request is None and binding.get('file') is not None:
        request = c.decode(_read(root, binding['file'], read_source))
    negative, prompt, count, seed = None, None, None, None
    values = {}
    if request is not None:
        for field in ('prompt_field', 'model_field', 'operation_field', 'count_field', 'negative_field'):
            path = binding.get(field)
            if path is not None and rc.present(request, path):
                values[field] = copy.deepcopy(rc.get(request, path))
                if field == 'negative_field':
                    negative = rc.get(request, path)
                elif field == 'prompt_field':
                    prompt = rc.get(request, path)
                elif field == 'count_field':
                    count = rc.get(request, path)
                rc.remove(request, path)
        slots = external.get('media_slots') or [row['field'] for row in binding.get('reference_fields', [])]
        for path in slots:
            if rc.present(request, path):
                rc.put(request, path, None)
        evidence = model.get('evidence')
        if (model.get('catalog_status') == 'defined' and model.get('catalog_model')
                and isinstance(evidence, dict) and evidence.get('path')):
            raw = _read(root, evidence['path'], read_source)
            if evidence.get('sha256') is not None and c.digest(raw) != evidence['sha256']:
                raise ValueError('external model evidence differs from its selected bytes')
            record = c.decode(raw)
            target_value = model.get('target') or {}
            offerings = [row for row in record.get('offerings', [])
                if row.get('service') == target_value.get('service')
                and row.get('model_identifier') == target_value.get('model_identifier')]
            seed_fields = {name for offering in offerings
                for mode in (offering.get('execution_profile') or {}).get('modes', {}).values()
                for name, control in mode.get('controls', {}).items()
                if control.get('binding') == 'dispatch-seed'}
            if len(seed_fields) == 1:
                field = rc.path_parts(next(iter(seed_fields)))
                if rc.present(request, field):
                    seed = rc.get(request, field)
                    rc.remove(request, field)
    reference_text = binding.get('reference_text')
    if reference_text is not None and binding.get('negative_field') is not None:
        negative = reference_text['channels']['negative_prompt']['source_text']
    target = {key: copy.deepcopy(binding[key]) for key in
        ('model_field', 'model_identity', 'operation_field', 'prompt_field', 'negative_field',
         'schema', 'syntax', 'prompt_syntax') if key in binding}
    # The selected target owns generated model and operation values. An empty
    # editable slot and its matching compiled value name the same selection;
    # retain every explicit native value that disagrees with that owner.
    native = model.get('target') or {}
    target['native_identity'] = {key: values[key] for key, field in
        (('model_field', 'model_identifier'), ('operation_field', 'operation'))
        if values.get(key) is not None and not same_json(values[key], native.get(field))}
    for key in ('schema',):
        if key in target:
            target[key] = _evidence(root, target[key], external.get('source_files') or {},
                                    read_source=read_source, retained=retained)
    vocabulary = binding.get('vocabulary_record')
    if vocabulary is not None:
        proof = _evidence(root, vocabulary, external.get('source_files') or {},
                          read_source=read_source, retained=retained)
        raw = _read(root, vocabulary['path'], read_source)
        if c.digest(raw) != proof['sha256']:
            raise ValueError('external vocabulary differs from its selected bytes')
        vocabulary = c.decode(raw)
        _document_witnesses({'retrieval_record': vocabulary})
    if isinstance(target.get('model_identity'), dict) and 'evidence' in target['model_identity']:
        target['model_identity']['evidence'] = _evidence(root, target['model_identity']['evidence'],
            external.get('source_files') or {}, read_source=read_source, retained=retained)
    if count is None:
        count = binding.get('count')
    elif binding.get('count') is not None and not same_json(count, binding['count']):
        raise ValueError('external requested count differs from its declared count')
    controls = request
    slots = external.get('media_slots') or [row['field'] for row in binding.get('reference_fields', [])]
    transport = {'slots': slots} if slots else None
    wording_fields = {key: copy.deepcopy(binding[key]) for key in ('prompt_field', 'negative_field') if key in binding}
    return {'controls': controls, 'negative': negative, 'wording_fields': wording_fields,
            'target': target, 'transport': transport, 'vocabulary_record': vocabulary,
            'prompt': prompt, 'count': count, 'seed': seed}


def _one_value(values, label):
    """Compare values owned by alternative representations without preferring one."""
    selected = [value for value in values if value is not None]
    if selected and any(not same_json(value, selected[0]) for value in selected[1:]):
        raise ValueError('conflicting ' + label + ' in selected input owners')
    return copy.deepcopy(selected[0]) if selected else None


def _native_controls(parameters, external):
    """Both input forms own native parameter names; retain every non-channel field."""
    if parameters is None:
        return copy.deepcopy(external)
    if external is None:
        return copy.deepcopy(parameters)
    if not isinstance(parameters, dict) or not isinstance(external, dict):
        return _one_value([parameters, external], 'native controls')
    result = copy.deepcopy(parameters)
    for key, value in external.items():
        if key in result and not same_json(result[key], value):
            raise ValueError('conflicting native control: ' + key)
        result[key] = copy.deepcopy(value)
    return result


def _transport(root: Path, value: dict | None, external: dict, *, read_source=None, retained=False):
    if value is None or not set(value).intersection({'field', 'local_file', 'value', 'evidence'}):
        return None
    evidence = copy.deepcopy(value.get('evidence'))
    if isinstance(evidence, dict) and isinstance(evidence.get('path'), str):
        path = evidence.pop('path')
        witness = (external.get('source_files') or {}).get(path)
        digest = evidence.get('sha256') or (witness.get('sha256') if isinstance(witness, dict) else witness)
        if not retained or digest is None:
            digest = c.digest(_read(root, path, read_source))
        evidence['sha256'] = digest
    return {'field': value.get('field'), 'local_file': value.get('local_file') is True,
            'value': copy.deepcopy(value.get('value')), 'evidence': evidence}


def _external_documents(root: Path, authored: dict, task: dict, *, basis: dict | None,
                        read_source=None, retained=False) -> list[dict]:
    """Compare the exact source projections selected by external execution."""
    from image_input import external_document_sources
    selected = external_document_sources(task)
    if not selected:
        return []
    import authoring_work
    import production_authoring_work
    sources = (basis or {}).get('sources', {})
    rows = {row['path']: row for row in task.get('sources', [])}
    witnesses = authored.get('source_files') or {}
    captured = {source['sha256']: authoring_work.source_bytes(source) for source in sources.values()}
    projected = {}
    projection_basis = basis
    if retained:
        # The current acquisition with the same ID may already have changed.
        # Recover the baseline's own original and application, then let its
        # existing projector derive the selected bytes.
        historical = {}
        for document in selected:
            row = rows.get(document['path'])
            if row is None:
                continue
            witness = witnesses.get(row['path'])
            digest = witness.get('sha256') if isinstance(witness, dict) else witness
            original = (row.get('origin') or {}).get('sha256', digest)
            source = next((item for item in sources.values() if item['sha256'] == original), None)
            if source is not None:
                historical[row['id']] = {**source, 'origin': {**source['origin'], 'source': row}}
        applications, subjects, requirements = production_authoring_work._applications(historical, set(historical))
        projection_basis = authoring_work.begin_work(operation='compose', sources=historical,
            applications=applications, subjects=subjects, requirements=requirements)['basis']
    if projection_basis is not None and projection_basis.get('sources'):
        content, files, _ = production_authoring_work.project(projection_basis,
            {'authoring': {'task': copy.deepcopy(task), 'source_files': {}}}, '.')
        projected = {row['id']: files[row['path']] for row in content['authoring']['task']['sources']
                     if row['path'] in files}
    documents = []
    for document in selected:
        path = document['path']
        row = rows.get(path, {})
        witness = witnesses.get(path)
        digest = witness.get('sha256') if isinstance(witness, dict) else witness
        if retained:
            raw = captured.get(digest)
            if raw is None:
                candidate = projected.get(row.get('id'))
                raw = candidate if candidate is not None and c.digest(candidate) == digest else None
            if raw is None:
                raw = _read(root, path, read_source)
            if digest is not None and c.digest(raw) != digest:
                raise ValueError('retained ' + document['role'] + ' source differs from its acquired bytes: ' + path)
        elif read_source is not None or row.get('id') not in projected:
            raw = _read(root, path, read_source)
        else:
            raw = projected[row['id']]
        documents.append({**document, 'value': c.decode(raw)})
    return documents


def _source_rows(root: Path, authored: dict, task: dict, *, basis: dict | None,
                 read_source=None, document_paths=()) -> tuple[list, list]:
    identity, references = [], []
    for row in task.get('sources', []):
        if row.get('role') == 'brief' or row.get('disposition') != 'applied':
            continue
        # Local subject identity is compared at its editable specification.
        if row.get('definition_owner') is not None or row.get('path') in document_paths:
            continue
        source = (basis or {}).get('sources', {}).get(row.get('id'))
        digest = (authored.get('source_files') or {}).get(row.get('path'))
        if source is not None:
            from authoring_work import source_bytes
            digest = c.digest(source_bytes(source))
        if digest is None:
            digest = c.digest(_read(root, (row.get('origin') or {}).get('path') or row['path'], read_source))
        selected = {key: copy.deepcopy(row[key]) for key in
                    ('id', 'role', 'disposition', 'locator', 'reason', 'identity', 'applications') if key in row}
        selected['content'] = digest
        (identity if row.get('identity') or row.get('role') == 'definition' else references).append(selected)
    return identity, references


def _application_scopes(task: dict) -> tuple[dict, dict]:
    """Compare authored uses at their source authority or reference owner."""
    authority, references = {}, {}
    for source in task.get('sources', []):
        if source.get('disposition') != 'applied':
            continue
        selected = [{key: copy.deepcopy(row[key]) for key in
                     ('id', 'pointer', 'subjects', 'requirement', 'scope') if key in row}
                    for row in source.get('applications', []) if 'scope' in row]
        if not selected:
            continue
        owner = authority if (source.get('identity') or source.get('role') == 'definition'
                              or source.get('definition_owner') is not None) else references
        owner[source['id']] = sorted(selected, key=lambda row: row['id'])
    return authority, references


def _identity_sources(root: Path, choices: dict, task: dict, *, basis: dict | None,
                      read_source=None, retained=False) -> list[dict]:
    """Use the identity owner's common form for direct and derived sources."""
    import authoring_work
    import production_identity
    import production_identity_boundary as boundary
    authored = choices.get('authoring') or {}
    witnesses = dict(authored.get('source_files') or {})
    references = authored.get('references') or {}
    witnesses.update(references.get('source_files') or {})
    external = choices.get('external') or {}
    witnesses.update(external.get('source_files') or {})
    delivery = (external.get('reference_delivery') or {}).get('choices') or {}
    witnesses.update(delivery.get('source_files') or {})
    captured = {}
    if retained:
        raw_by_hash = {source['sha256']: authoring_work.source_bytes(source)
                       for source in (basis or {}).get('sources', {}).values()}
        for path, witness in witnesses.items():
            digest = witness.get('sha256') if isinstance(witness, dict) else witness
            if digest in raw_by_hash:
                captured[path] = raw_by_hash[digest]
    def acquire(path):
        return captured[path] if path in captured else _read(root, path, read_source)
    selected = production_identity.source_snapshot(task, acquire, choices=choices,
                                                   basis=None if retained else basis)
    if selected['unresolved']:
        raise ValueError('; '.join(row['message'] for row in selected['unresolved']))
    result = {}
    for source in selected['sources']:
        source = copy.deepcopy(source)
        if retained:
            witness = witnesses.get(source.get('path'))
            digest = witness.get('sha256') if isinstance(witness, dict) else witness
            if digest is not None:
                source['sha256'] = digest
                proof = (source.get('authority') or {}).get('source')
                if isinstance(proof, dict) and proof.get('kind') == 'supplied-file':
                    proof['sha256'] = digest
                    if isinstance(witness, dict) and witness.get('media_type'):
                        proof['media_type'] = witness['media_type']
        value = boundary.normalize_source(source)
        if value.get('unresolved'):
            raise ValueError(value['unresolved'])
        # State identity nodes own their selected values independently of the
        # scene fields that share a graph container.
        value = boundary._comparison_key(value)
        result[c.content_id(value)] = value
    return sorted(result.values(), key=lambda row: (row['id'], c.content_id(row)))


def _references(root: Path, references, external: dict, *, read_source=None, retained=False):
    """Compare selected source uses, preserving attachment order and carrier bytes."""
    from production_reference_inputs import _authored_rows
    choices = references
    if external.get('reference_delivery') is not None:
        choices = external['reference_delivery']['choices']
    rows = list(_authored_rows(choices)) if isinstance(choices, dict) else []
    if not rows and external.get('image_input') is not None:
        plan = external['image_input']
        if isinstance(plan, str):
            plan = c.decode(_read(root, plan, read_source))
        rows = plan.get('references', [])
    external_plan = external.get('image_input')
    if isinstance(external_plan, str):
        external_plan = c.decode(_read(root, external_plan, read_source))
    bound_transports = {row['reference']: row for row in
        ((external_plan or {}).get('external_request') or {}).get('reference_fields', [])}
    result = []
    for row in rows:
        source = copy.deepcopy(row.get('source') or row.get('file') or {})
        if isinstance(source, str):
            source = {'path': source}
        path = source.get('resolved_path') or source.get('path')
        if path:
            witnesses = (choices or {}).get('source_files') or external.get('source_files') or {}
            witness = witnesses.get(path)
            digest = source.get('sha256') or row.get('sha256') or (witness.get('sha256') if isinstance(witness, dict) else witness)
            if not retained or digest is None:
                raw = (c.read(Path(path)) if read_source is None and Path(path).is_absolute()
                       else _read(root, path, read_source))
                digest = c.digest(raw)
            source = {key: value for key, value in source.items()
                      if key not in {'path', 'resolved_path', 'media_type'}}
            source['sha256'] = digest
        identifier = row.get('id') or row.get('reference_id') or source.get('reference_id')
        result.append({'id': identifier,
            'role': row.get('role'), 'source': source,
            'transport': _transport(root, row.get('transport') or bound_transports.get(identifier), external,
                                    read_source=read_source, retained=retained),
            **{key: copy.deepcopy(row[key]) for key in ('subject_uses', 'use_for', 'do_not_transfer',
                'intended_influence', 'selected_controls', 'control_expressions') if key in row}})
    selected_controls = ('transport_mode', 'max_side') if result else ()
    plan_choices = copy.deepcopy((choices or {}).get('reference_use_plan'))
    if isinstance(plan_choices, dict):
        plan_choices.pop('items', None)
    state_choices = copy.deepcopy((choices or {}).get('reference_selection'))
    if isinstance(state_choices, dict):
        state_choices.pop('selected_references', None)
        state_choices.pop('selection_sha256', None)
    return {'rows': result, 'zero_reference_reason': (choices or {}).get('zero_reference_reason'),
        'plan': plan_choices, 'state': state_choices,
        **{key: copy.deepcopy(choices[key]) for key in selected_controls if isinstance(choices, dict) and key in choices}}


def _uploads(root: Path, rows: list, authored: dict, *, read_source=None, retained=False) -> list:
    result = []
    for row in rows:
        digest = (authored.get('source_files') or {}).get(row['file']) if retained else None
        if digest is None:
            digest = c.digest(_read(root, row['file'], read_source))
        result.append({'sha256': digest, 'url': row['url']})
    return result


def _snapshot(root: Path, choices: dict, task: dict, *, basis: dict | None = None,
              read_source=None, retained=False) -> dict:
    authored = choices.get('authoring') or {}
    docs = {key: _selected(root, value, text=key in TEXT_DOCUMENTS, read_source=read_source)
            for key, value in (authored.get('documents') or {}).items()}
    _document_witnesses(docs)
    delivery = authored.get('delivery') or {}
    text = (_selected(root, {key: delivery[key] for key in ('file', 'field') if key in delivery},
                      text=True, read_source=read_source) if 'file' in delivery else delivery.get('content'))
    generation = authored.get('generation') or {}
    specification = copy.deepcopy(docs.pop('production_spec', None))
    document_task = task
    if specification is not None and isinstance(task.get('generation'), dict):
        # A reopened template still names its earlier generated document.
        # The editable document owns its replacement; independently applied
        # sources remain selected and must still agree with that current value.
        document_task = copy.deepcopy(task)
        document_task['generation'].pop('production_spec', None)
    external_documents = _external_documents(root, authored, document_task, basis=basis,
        read_source=read_source, retained=retained)
    source_specifications = [row['value'] for row in external_documents if row['role'] == 'production-spec']
    source_render = None
    identity_choices = choices
    if external_documents:
        from image_input import _choose_external_rendering
        source_render = _choose_external_rendering(source_specifications,
            [row['value'] for row in external_documents if row['role'] == 'render-intent'])
        if source_specifications:
            selected = copy.deepcopy(source_specifications[0])
            if specification is not None:
                # The editable target owns the generated target_model field.
                _choose_external_rendering([
                    {key: value for key, value in item.items() if key != 'target_model'}
                    for item in (specification, selected)], [])
            else:
                specification = selected
                identity_choices = {**choices, 'authoring': {**authored, 'documents': {
                    **(authored.get('documents') or {}), 'production_spec': copy.deepcopy(selected)}}}
    definitions = []
    if isinstance(specification, dict):
        specification.pop('target_model', None)
        render = specification.pop('render_intent', None)
        for subject in specification.get('subjects', []):
            if not isinstance(subject, dict):
                raise ValueError('production specification subject is not an object')
            definitions.append({key: subject.pop(key) for key in tuple(subject) if key in DEFINITION_FIELDS})
            subject['id'] = definitions[-1].get('id')
    else:
        render = None
    if generation.get('render_intent') is not None:
        render = copy.deepcopy(generation['render_intent'])
    if isinstance(render, dict) and render.get('prompt_expression') == {'document': 'delivery'}:
        render['prompt_expression'] = text or ''
    task_value = {key: copy.deepcopy(task[key]) for key in TASK_DEPICTION if key in task}
    if isinstance(task_value.get('direction'), dict):
        task_value['direction'].pop('basis', None)
    source_rows, source_references = _source_rows(root, authored, task,
        basis=None if retained else basis, read_source=read_source,
        document_paths={row['path'] for row in external_documents})
    if source_render is not None:
        render = _choose_external_rendering([], ([render] if render is not None else []) + [source_render])
    render, render_mode, resolution, rating = _render_owners(render)
    identity = _identity_sources(root, identity_choices, task, basis=basis,
        read_source=read_source, retained=retained)
    definitions_from_sources = [copy.deepcopy(row) for row in source_rows if not row.get('identity')]
    for row in definitions_from_sources:
        for application in row.get('applications', []):
            application.pop('scope', None)
    application_authority, application_references = _application_scopes(task)
    source_authority = {row['id']: {key: row[key] for key in ('subject_ids', 'selectors', 'authority') if key in row}
                        for row in identity}
    for ident, applications in application_authority.items():
        source_authority.setdefault(ident, {})['application_scopes'] = applications
    external = choices.get('external') or {}
    external_owners = _external_owners(root, external, read_source=read_source, retained=retained)
    references = _references(root, authored.get('references'), external, read_source=read_source, retained=retained)
    references['sources'] = source_references
    if application_references:
        references['application_scopes'] = application_references
    references['external_transport'] = external_owners['transport']
    references['uploads'] = _uploads(root, task.get('upload_sources') or [], authored,
                                     read_source=read_source, retained=retained)
    semantic = task.get('semantic_edit')
    if isinstance(semantic, str):
        semantic = c.decode(_read(root, semantic, read_source))
    target = copy.deepcopy(choices.get('target'))
    execution_target = {}
    if isinstance(target, dict):
        # Assessment is an inspection request, not a model input or target
        # selection. Native controls and vocabulary retain their own owners.
        for key in ('assessment', 'parameters', 'vocabulary_record'):
            target.pop(key, None)
        for key in ('execution_mode', 'operation'):
            if key in target:
                execution_target[key] = target.pop(key)
        if target.get('kind') == 'external' and isinstance(target.get('model'), dict):
            native = target['model'].get('target')
            if isinstance(native, dict) and 'operation' in native:
                execution_target['operation'] = native.pop('operation')
        if target.get('kind') == 'acquired' and target.get('model_file'):
            target['model_content'] = _measured(root, target.pop('model_file'), authored.get('source_files') or {},
                                                 read_source=read_source, retained=retained)
        if target.get('kind') == 'external' and isinstance(target.get('model'), dict) and 'evidence' in target['model']:
            target['model']['evidence'] = _evidence(root, target['model']['evidence'], external.get('source_files') or {},
                                                   read_source=read_source, retained=retained)
    model = (target or {}).get('model')
    model_names = ({model} if isinstance(model, str) else
        {model.get('requested'), model.get('catalog_model'), (model.get('target') or {}).get('model_identifier')}
        if isinstance(model, dict) else set())
    specification_targets = sorted({value['target_model'] for value in source_specifications
                                    if value.get('target_model') is not None and value['target_model'] not in model_names})
    parameters = docs.pop('parameters', None)
    rendition = {key: docs.pop(key) for key in tuple(docs) if key in
                 {'negative', 'integrated_prompt', 'native_negative', 'negative_provenance', 'retrieval_record'}}
    rendition['negative'] = _one_value([rendition.get('negative'), external_owners['negative']], 'negative text')
    vocabulary = (choices.get('target') or {}).get('vocabulary_record')
    selected_vocabulary = None
    if vocabulary is not None:
        selected_vocabulary = c.decode(_read(root, vocabulary, read_source))
        _document_witnesses({'retrieval_record': selected_vocabulary})
    rendition['retrieval_record'] = _one_value([rendition.get('retrieval_record'),
        external_owners['vocabulary_record'], selected_vocabulary], 'vocabulary selection')
    rendition['delivery'] = text
    rendition['translation_notes'] = delivery.get('translation_notes')
    rendition['native_prompt_difference'] = (external_owners['prompt']
        if external_owners['prompt'] is not None and not same_json(external_owners['prompt'], text) else None)
    authored_contract = task.get('authored') or {}
    rendition['authored_prompt_field'] = authored_contract.get('prompt_field')
    negative = authored_contract.get('negative')
    rendition['authored_negative'] = ({'field': negative.get('field'), 'content': _measured(root, negative['path'],
        authored.get('source_files') or {}, read_source=read_source, retained=retained)} if negative is not None else None)
    native_mode = ('separate-field' if (external_owners['wording_fields'] or {}).get('negative_field') is not None
                   else None)
    rendition['negative_transport'] = _one_value([generation.get('negative_transport'), native_mode],
                                                'negative transport')
    if 'critical_avoidance_integrated' in generation:
        rendition['critical_avoidance_integrated'] = generation['critical_avoidance_integrated']
    generation_fields = {'model', 'service', 'count', 'seed', 'continuity', 'render_intent',
                         'negative_transport', 'critical_avoidance_integrated', 'brief'}
    external_target = copy.deepcopy(external_owners['target'])
    if external_target is not None:
        native = external_target.get('native_identity') or {}
        execution_target['native_operation'] = native.pop('operation_field', None)
    return {
        'definition': {'subjects': definitions, 'sources': identity, 'definitions': definitions_from_sources,
                       'continuity': generation.get('continuity'), 'visual': choices.get('visual')},
        'source-authority': source_authority,
        'depiction': {'task': task_value, 'specification': specification, 'documents': docs,
                     'semantic_edit': semantic, 'brief': generation.get('brief')},
        'rendition': rendition,
        'controls.parameters': {'parameters': _native_controls(parameters, external_owners['controls']),
            'target_parameters': (choices.get('target') or {}).get('parameters'),
            'seed': _one_value([generation.get('seed'), external_owners['seed']], 'seed'),
            'count': _one_value([generation.get('count'), external_owners['count']], 'candidate count'),
            'render_operation': render_mode,
            'resolution_request': resolution,
            'rating': rating,
            'upscale': authored.get('upscale')},
        'controls.render-intent': render,
        'target': {'selection': target, 'external': external_target,
                   'specification_targets': specification_targets,
                   'generation_model_requirements': task.get('generation_model_requirements')},
        'execution': {'kind': task.get('execution'), 'artifact': task.get('artifact'),
                      'target': execution_target},
        'references': references, 'recording': {'destination': task.get('recording'),
            'authored_result': {key: authored_contract[key] for key in ('completion_state', 'requirements') if key in authored_contract}},
        'unknown': {'task': {key: task[key] for key in task if key not in TASK_KNOWN},
            'generation': {key: generation[key] for key in generation if key not in generation_fields},
            'external': {key: external[key] for key in external if key not in
                {'image_input', 'request', 'media_slots', 'source_files', 'source_uploads', 'reference_delivery'}}},
        'route': {key: task.get(key) for key in ('route', 'features')},
    }


def replace_prompt_passage(prompt: str, old: str, new: str) -> str:
    start = prompt.find(old)
    if not old or start < 0 or prompt.find(old, start + 1) >= 0:
        raise ValueError('The selected passage must occur exactly once in the saved prompt.')
    return prompt[:start] + new + prompt[start + len(old):]


def _matches_requested_passage(request: str | None, before: dict, after: dict) -> bool:
    """Compare the declared literal replacement and every other rendition field."""
    try:
        declaration = json.loads(request or '')
        if not isinstance(declaration, dict) or set(declaration) != {'replace_text', 'reason'}:
            return False
        passage = declaration['replace_text']
        if not isinstance(passage, dict) or set(passage) != {'old', 'new'}:
            return False
        text = replace_prompt_passage(before['delivery'], passage['old'], passage['new'])
        return same_json({**before, 'delivery': text}, after)
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def evaluate(root: Path, choices: dict, task: dict, basis: dict, *, read_source=None) -> dict:
    declaration = basis.get('change_scope')
    if declaration is None:
        return {}
    validate_change_scope(declaration)
    if basis.get('operation') != 'amend' or not isinstance(basis.get('baseline'), dict):
        raise ValueError('change_scope requires amend with an actual acquired baseline')
    baseline = basis['baseline']
    observed, notices = set(), []
    try:
        if not isinstance(baseline.get('authoring'), dict):
            # A direct task amendment has a different delivery adapter. It
            # retains complete knowledge until its actual owners are comparable.
            observed.add('unknown')
            notices.append({'cause': 'baseline-owner-unavailable',
                'message': 'This baseline has no comparable editable owner projection; complete amendment knowledge is selected.',
                'required_action': 'Use draft-inputs from the retained run for a directly comparable editable amendment.'})
        else:
            previous_task = {**baseline['authoring']['task'], **(baseline.get('task_changes') or {})}
            previous = _snapshot(root, baseline, previous_task, basis=basis, read_source=read_source, retained=True)
            current = _snapshot(root, choices, task, basis=basis, read_source=read_source)
            if ({previous_task.get('execution'), task.get('execution')} == {'dispatcher', 'external'}
                    and same_json(previous['target']['selection'], current['target']['selection'])):
                from production_target import equivalent_host_input
                host_choices = choices if task['execution'] == 'external' else baseline
                if equivalent_host_input(root, host_choices.get('target') or {},
                                         host_choices.get('external') or {}, read_source=read_source):
                    # Both forms resolve the same registered model, channels,
                    # field mapping and provider schema. Their executor is the
                    # changed owner; target knowledge still reads the current model.
                    previous['target']['external'] = current['target']['external'] = None
                elif same_json(previous['target']['external'], current['target']['external']):
                    # Absent bindings cannot prove that the new execution
                    # branch preserves the selected input contract.
                    observed.add('unknown')
                    notices.append({'cause': 'execution-input-contract-unavailable',
                        'message': 'The changed executor has no comparable native input binding.',
                        'required_action': 'Complete the actual external request and its selected model and '
                            'provider evidence, then inspect-inputs on the same draft. Complete amendment '
                            'knowledge remains selected while the contract is unavailable.'})
            observed.update(key for key in current if not same_json(current[key], previous[key]))
            if ('rendition' in observed and 'rendition' in declaration['change']
                    and _matches_requested_passage(basis['request'], previous['rendition'], current['rendition'])):
                observed.remove('rendition')
                observed.add('rendition.passage')
            if ('rendition' in observed and 'rendition.prompt' in declaration['change']
                    and same_json({**previous['rendition'], 'delivery': current['rendition']['delivery']},
                                  current['rendition'])):
                # Classify the rendition owner independently of controls,
                # recording or any other changed owner. Those owners retain
                # their own profiles and cannot turn a prompt-only edit into
                # a changed negative, vocabulary or translation selection.
                observed.remove('rendition')
                observed.add('rendition.prompt')
    except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError) as exc:
        # Unknown sources cannot be treated as proof of unchanged content.
        observed.add('unknown')
        notices.append({'cause': 'selected-owner-unreadable', 'message': str(exc),
            'required_action': 'Repair the selected source or editable file named by the input diagnostics, then inspect the same draft again. '
                'Complete amendment knowledge remains selected while comparison is unavailable.'})
    if 'unknown' in observed and not notices:
        notices.append({'cause': 'unclassified-structured-owner',
            'message': 'An additional structured owner changed; complete amendment knowledge is selected.',
            'required_action': 'Read the complete returned scope and retain the ordinary input validation for the changed owner.'})
    profiles = {PROFILE_BY_SCOPE[item.split('.')[0]] for item in declaration['change']}
    for item in observed:
        if item == 'unknown':
            profiles.update(PROFILES)
        elif item != 'route':
            profiles.add(PROFILE_BY_SCOPE[item.split('.')[0]])
        # The current route and features select their own contracts. They do
        # not establish a change to every content owner or to the image target.
    conflicts = sorted(name for name in declaration['retain']
        if any(item == RETAIN_OWNER.get(name, name) or item.startswith(RETAIN_OWNER.get(name, name) + '.')
               for item in observed))
    return {'change_scope': copy.deepcopy(declaration), 'profiles': sorted(profiles),
            'observed_changes': sorted(observed), 'change_conflicts': conflicts, 'comparison_notices': notices}


def diagnostics(scope: dict, *, basis_path: str | None = None) -> list[dict]:
    conflicts = scope.get('change_conflicts') or []
    if not conflicts:
        return []
    return [{'field': 'authoring_work/basis/change_scope/retain', 'code': 'AUTHORING_WORK_INCOMPLETE',
        'phase': 'authoring', 'file': basis_path, 'pointer': '/change_scope/retain',
        'message': 'The declared retained owners have changed: ' + ', '.join(conflicts) + '.',
        'required_action': 'Restore the retained authored values, or revise change_scope.retain and '
            'change_scope.change in work-basis.json to state the intended amendment, then inspect the draft again.',
        'guidance': {'document_path': 'references/runtime/production-authoring.md#declare-a-retained-amendment'},
        'retained_conflicts': conflicts}]
