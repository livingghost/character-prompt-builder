"""Derive a fresh input from a prepared run, independently of captured images.

Changes address compiler-declared fields. Unchanged sources come from the
selected run; current model knowledge compiles the child. A changed request never inherits authorization,
claims, reviews or selections from its parent. A change made after looking at
an image names that candidate and its review as the basis.
"""
from __future__ import annotations

import copy
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

from authoring_work import expand_basis
import execution_contract as c
import production_store as store
from pack_manager import generate_uuid7
from production_diagnostics import ProductionError, CompilationError, same_json

# Every mapping is an authored input, never an arbitrary internal JSON pointer.
DOCUMENT_FIELDS = {
    'production-spec': 'production_spec', 'plot': 'plot', 'retrieval-record': 'retrieval_record',
    'creative-intent': 'creative_intent', 'request-validation': 'request_validation',
    'visual-continuity': 'visual_continuity', 'references': 'references',
    'state-lineage': 'state_lineage', 'state-snapshot': 'state_snapshot', 'state-graphs': 'state_graphs',
    'negative-provenance': 'negative_provenance'}
TASK_FIELDS = {
    'direction': 'direction', 'criteria': 'criteria', 'source-materials': 'sources',
    'route-reading': 'route_reading', 'scene-materials': 'scene_materials',
    'world-views': 'world_views', 'moment-views': 'moment_views', 'features': 'features',
    'upload-sources': 'upload_sources'}
# A target is chosen by retargeting with a reassessed task, never by a field map.
TARGET_KEYS = {'model', 'service', 'offering', 'target', 'target-model'}
RETARGET = 'python scripts/production_workflow.py retarget --root {root} --from {run} --choices CHOICES_FILE --reason REASON --prepare'


def _redirect_source(task: dict, old: str | None, new: str, *, acquired: dict | None = None) -> None:
    """A declared replacement also replaces that input's named source role."""
    if old is not None:
        for source in task['sources']:
            record = (acquired or {}).get(source['id'], {})
            original = (record.get('origin') or {}).get('source') or {}
            if old in {source['path'], (source.get('origin') or {}).get('path'), original.get('path')}:
                source['path'] = new
                if source.get('origin') is not None:
                    source['origin']['path'] = new


def _captured(loaded, path: str) -> bytes:
    """The saved bytes of an input the source run's task declares, by the snapshot its prepared input pins."""
    matches = [d for d in loaded.prepared['dependencies'] if d['space'] in {'studio', 'task-source'} and d['path'] == path]
    if len(matches) != 1:
        raise ProductionError('EVIDENCE_SNAPSHOT_MISSING',
            'The prepared input of the source run pins no single snapshot of this input, which its task declares.',
            phase='variation', file=path, run=loaded.prepared['run'], pinned=len(matches),
            required_action='A sealed run is not corrected in place, so this run cannot be the source of a variant or a repeat. '
                            'The run still loads; only deriving from it stops here. Prepare a new run from the current task '
                            'or choices with prepare.')
    return loaded.evidence.read(matches[0]['sha256'])


def _document(root: Path, field: str, value: dict) -> tuple[bytes, Any]:
    """Read one studio document named by a field's {"path": ...} value."""
    try:
        raw = store.stable_bytes(root, value['path'])
        return raw, c.decode(raw)
    except (OSError, ValueError) as exc:
        raise ProductionError('CHANGES_PATH_INVALID', 'The named document is missing or is not readable JSON.',
            phase='variation', file=value['path'], pointer='$.changes.' + field + '.path',
            required_action='Name an existing studio-relative file prepared for this field.') from exc


def _target_change(root: Path, run: str, pointer: str, message: str) -> ProductionError:
    studio = f'"{root}"' if ' ' in str(root) else str(root)
    return ProductionError('TARGET_CHANGE_REQUIRED', message, phase='variation', pointer=pointer,
        required_action='Retarget with a reassessed task: ' + RETARGET.format(root=studio, run=run))


def _implementation_notices(run: str, previous, current) -> list[dict]:
    """Explain a current installation change independently of retained source selection."""
    import production_operations as workflow
    from production_diagnostics import from_exception
    retained = {row['path']: row for row in current}
    installation = []
    for source in previous:
        if source['path'] not in retained:
            continue
        actual = retained[source['path']]['sha256']
        if actual != source.get('selection_sha256', source['sha256']):
            installation.append((source, actual, None))
    if not installation:
        return []
    return [{**from_exception(workflow.implementation_error(installation, run=run), phase='implementation'),
             'severity': 'warning',
             'required_action': 'The new run is compiled with the current installation, which differs from the one that '
                                'prepared its parent. Compare its request with the parent before approving it.'}]


def _basis(rows: list[dict], run: str, candidates: Sequence[str]) -> list[dict]:
    """The captured candidates, and their latest reviews, that a change answers."""
    import production_operations as workflow
    basis = []
    for candidate in dict.fromkeys(candidates):
        try:
            workflow.find(rows, 'candidate', candidate)
        except ValueError as exc:
            raise ProductionError('CANDIDATE_NOT_FOUND', 'The source run captured no candidate with this ID.',
                phase='variation', run=run, actual=candidate,
                required_action='Name a candidate of the source run; status lists its candidates.') from exc
        try:
            review = workflow.latest_review(rows, candidate)['sha256']
        except ValueError:
            review = None
        basis.append({'candidate': candidate, 'review': review})
    return basis


def _repeat_identity(prepared: dict, consumer: dict, plan: dict) -> dict:
    """Compare authored input while its host adapter renews only call identity.

    An external adapter owns its declared management fields. Their resulting
    request, image-binding and edit-binding hashes name the new call; every
    other authored field, captured dependency and reference remains compared.
    The real sealed bindings are validated before this comparison projection.
    """
    import production_compiler as compiler
    import image_input
    binding = consumer.get('image_input') if prepared['task']['execution'] == 'external' else None
    adapter = image_input.external_transport(binding)
    if adapter is None:
        return {'authored_input_sha256': compiler.authored_input_digest(prepared, consumer),
                'request_sha256': plan['request_sha256']}
    image_input.validate_binding(binding)
    projected = copy.deepcopy(consumer)
    selected = projected['image_input']
    selected.pop('binding_sha256')
    request = selected['external_request']
    request['request'] = adapter.editable_external_request(request['request'])
    request.pop('request_sha256')
    edit = projected.get('semantic_edit')
    if edit is not None:
        import semantic_edit_plan
        semantic_edit_plan.validate_binding(consumer['semantic_edit'])
        if consumer['semantic_edit']['image_input_sha256'] != binding['binding_sha256']:
            raise ValueError('The saved edit binding differs from its external image input.')
        edit.pop('binding_sha256')
        edit.pop('image_input_sha256')
    return {'authored_input_sha256': compiler.authored_input_digest(prepared, projected),
            'request_sha256': c.content_id(request['request'])}


def _reading_action(root, task, plan, scope, settings, options, *, draft=None, reason=None, task_id=None):
    import io
    import secrets
    import route_reading
    from cli_invocation import python_argv, shown
    runtime = {'state_file': str(settings.state_file), 'cache_dir': str(settings.cache_dir),
               'managed_root': str(settings.managed_root), 'discovery_roots': [str(path) for path in settings.roots]}
    index = route_reading.read_page(route=task['route'], features=task['features'], studio=root,
        operation='prepare', execution=task['execution'], model=plan['model'], service=plan['service'],
        authoring_scope=scope, runtime=runtime, navigation=True,
        reading_context=options.get('reading_context') or secrets.token_hex(16),
        page_bytes=options.get('page_bytes'),
        host_page_bytes=options.get('host_page_bytes'), stream=io.StringIO())
    action = index['actions']['all']
    action['argv'].extend(['--view', 'text'])
    action['shown'] = shown(action['argv'])
    if draft is None:
        return action
    from pack_manager import pack_runtime_arguments
    argv = python_argv(Path(__file__).with_name('production_workflow.py'), 'variant', '--root', str(root),
                       '--from', draft['source_run_id'], '--prompt-file', draft['draft_file'],
                       '--reading-snapshot', index['snapshot'], *pack_runtime_arguments(settings))
    if task_id:
        argv.extend(['--task-id', task_id])
    preview = {'reason': 'After editing the file, preview the complete model request.'}
    if reason:
        argv.extend(['--reason', reason])
    else:
        preview.update(append=['--reason', 'TEXT'],
                       reason='After editing the file, append --reason and your reason to preview the complete model request.')
    draft['preview_action'] = {**preview, 'argv': argv, 'shown': shown(argv)}
    if options.get('page_bytes') is None and options.get('host_page_bytes') is None:
        remaining = index['progress']['remaining_bytes']
        documents = sum(row['remaining_bytes'] for row in index['index'] if row['kind'] == 'document')
        # The first display also carries the saved prompt, references and criteria.
        half = (remaining - len(c.encoded(draft))) // 2
        opening = remaining if remaining <= route_reading.DEFAULT_PAGE_BYTES else max(documents, half)
        if opening > 0:
            draft['opening_read'] = {'snapshot_id': index['snapshot'], 'reading_context': index['reading_context'],
                                     'page_bytes': min(opening, route_reading.DEFAULT_PAGE_BYTES)}
    return action


def draft_prompt(root: Path, run: str, destination: str, *, reading_options: dict, settings=None,
                 reason: str | None = None, task_id: str | None = None) -> dict:
    """Open the sealed prompt and its current writing guidance before the author edits it."""
    from catalog_retrieval import runtime
    from generation_references import host_reference_transports
    from model_rendition import reference_text_slots
    from production_operations import read_run
    from production_reading_scope import selection, task_selection
    from reference_delivery import bindings

    root = c._root(root)
    source = read_run(root, run)
    task = source.prepared['task']
    if task['execution'] == 'external' and task.get('route') != 'upscale':
        return _external_prompt_draft(root, source, destination, reading_options=reading_options,
                                      settings=settings, reason=reason, task_id=task_id)
    plan = source.artifacts.get('execution-plan.json') or {}
    if task['execution'] != 'dispatcher' or 'prompt' not in plan.get('mutable_fields', {}):
        raise ProductionError('VARIANT_NOT_APPLICABLE', 'The selected run has no editable dispatcher prompt.',
            phase='variation', run=run, required_action='Use draft-inputs --from-run for this source.')
    target = c.local(root, destination, exists=False)
    if root / 'work' not in target.parents:
        raise ValueError('Choose a new editable prompt file under the Studio work directory.')
    if target.exists():
        raise FileExistsError(f'{destination} already exists. Resume the edited file with --prompt-file or choose a new draft path.')
    from production_saved_inputs import CapturedInputs, SavedReferenceReader
    captured = CapturedInputs(root, source)
    references = captured.references()
    read = SavedReferenceReader(captured, captured.bytes)
    prompt = read(task['delivery']['path'])
    choices = task_selection(root, task, read, compare_amend=True, saved_references=references)
    basis = {**expand_basis(c.decode(read(task['work_basis']))), 'operation': 'amend', 'baseline': choices,
             'change_scope': {'change': ['rendition.prompt'], 'retain': []}}
    scope = selection(root, choices, task, basis=basis, selected_stage='prepare', read_source=read)
    package = source.artifacts['package.json']
    refs = package['prepared_reference_set']
    slots = reference_text_slots(bindings(refs['transport_mode'], refs['selected_references'], refs['single_board']))
    images = host_reference_transports(refs, package_root=source.directory) if slots else []
    materials = []
    for row in task['sources']:
        source_data = basis['sources'].get(row['id'], {})
        if row['role'] == 'brief' and row['disposition'] == 'applied' and source_data.get('format') == 'text':
            row = {**row, 'text': read(row['path']).decode('utf-8')}
        materials.append(row)
    result = {'ok': True, 'state': 'prompt-draft', 'draft_file': destination, 'source_run_id': run,
              'model': plan['model'], 'service': plan['service'], 'prompt_source': prompt.decode('utf-8'),
              'render_expression': package['render_contract']['prompt_expression'],
              'reference_text_slots': slots, 'reference_images': [
                  {'attachment_number': number, 'file': image['resolved_path']} for number, image in enumerate(images, 1)],
              'criteria': task['criteria'], 'source_materials': materials,
              'formal_run_created': False, 'external_effect': False}
    result['next_action'] = _reading_action(root, task, plan, scope, settings or runtime.selected_pack_settings(),
                                            reading_options, draft=result, reason=reason, task_id=task_id)
    c.atomic(target, prompt)
    return result


def _external_prompt_draft(root: Path, source, destination: str, *, reading_options: dict,
                           settings, reason: str | None, task_id: str | None) -> dict:
    """Open external wording through its ordinary saved-input amendment owner."""
    import production_inputs
    import production_choice_edits
    import production_input_adapters as adapters
    import route_reading
    from cli_invocation import python_argv, shown
    from production_saved_inputs import CapturedInputs, SavedReferenceReader

    target = c.local(root, destination, exists=False)
    if root / 'work' not in target.parents:
        raise ValueError('Choose a new editable prompt file under the Studio work directory.')
    if target.exists():
        raise FileExistsError(f'{destination} already exists; inspect its registered draft or select a new prompt path.')
    out_dir = target.with_name(target.stem + '-inputs').relative_to(root).as_posix()
    # Read the retained prompt before opening a new draft. Missing or invalid
    # retained bytes must not leave a misleading new authoring branch.
    captured = CapturedInputs(root, source)
    read = SavedReferenceReader(captured, captured.bytes)
    task = source.prepared['task']
    prompt = read(task['delivery']['path'])
    prompt_text = prompt.decode('utf-8')
    draft = production_inputs.draft_inputs(root, None, out_dir,
        from_run=source.prepared['run'], task_id=task_id, operation='amend', stage='rendition',
        change_scope={'change': ['rendition.prompt'], 'retain': []},
        runtime_arguments=adapters.runtime_arguments(settings) if settings is not None else None)
    choices_path = (Path(out_dir) / 'choices.json').as_posix()
    choices = c.load(c.local(root, choices_path))
    selector = copy.deepcopy(choices['authoring']['delivery'])
    selector.pop('content', None)
    selector.pop('field', None)
    selector['file'] = destination
    c.atomic(target, prompt)
    production_choice_edits.edit_choices(root, choices_path, '/authoring/delivery', value=selector)
    inspection = production_inputs.inspect_inputs(root, choices_path=choices_path)
    preview_argv = python_argv(Path(__file__).with_name('production_workflow.py'),
                              'check', '--root', str(root), '--choices', choices_path)
    inspect_argv = python_argv(Path(__file__).with_name('production_workflow.py'),
                              'inspect-inputs', '--root', str(root), '--choices', choices_path)
    result = {'ok': True, 'state': 'prompt-draft', 'draft_file': destination,
        'choices_file': choices_path, 'source_run_id': source.prepared['run'], 'prompt_source': prompt_text,
        'authoring_work': draft['authoring_work'], 'criteria': task['criteria'],
        'formal_run_created': False, 'external_effect': False,
        'next_actions': inspection.get('next_actions', []),
        'next_action': {'argv': inspect_argv, 'shown': shown(inspect_argv),
            'reason': 'Continue the registered external amendment, including its current reading and authored files.'},
        'preview_action': {'argv': preview_argv, 'shown': shown(preview_argv),
            'reason': 'After editing the selected prompt, follow the current reading and stage actions through prepare, '
                      'then check the ordinary external request.'}}
    if reason:
        result['reason'] = reason
    return route_reading.decorate_context(result, **reading_options)


def derive(root: Path, run: str, *, changes_file: str | None = None, prepare: bool = False,
           candidates: Sequence[str] = (), replace_text: Sequence[str] | None = None,
           prompt_file: str | None = None, reason: str | None = None, task_id: str | None = None,
           reading_key: str | None = None, reading_snapshot: str | None = None,
           reading_options: dict | None = None, settings=None, identity: str | None = None) -> dict:
    import production_operations as workflow
    import production_compiler as compiler
    import runtime_snapshot
    from state_protocol import validate_against_schema

    inputs = sum(item is not None for item in (changes_file, replace_text, prompt_file))
    if inputs > 1:
        raise ValueError('Select one of --changes-file, --replace-text or --prompt-file.')
    if replace_text is not None or prompt_file is not None:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError('Supply the reason for this prompt revision with --reason.')
    elif reason is not None:
        raise ValueError('--reason accompanies --replace-text or --prompt-file. A changes file supplies its own reason.')
    root = c._root(root)
    loaded = workflow.read_run(root, run)
    directory, prepared, _, rows = loaded
    variant = inputs == 1
    execution = prepared['task']['execution']
    exact_request = (loaded.artifacts.get('execution-plan.json') or {}).get('request_sha256')
    if execution != 'dispatcher' and (execution != 'external' or variant or not exact_request):
        raise ProductionError('VARIANT_NOT_APPLICABLE', 'Input derivation needs an exact prepared model request.', phase='variation',
            required_action='Repeat an exact dispatcher or external image run. For an external prompt change, '
                            'use iterate --from RUN --out-dir work/TRIAL --replace-text OLD NEW --reason TEXT, '
                            'or reopen draft-inputs --from-run and continue its editable choices.')
    basis = _basis(rows, run, candidates)
    plan = loaded.artifacts['execution-plan.json']
    task = copy.deepcopy(prepared['task'])
    task.pop('execution_decisions', None)
    import work_ledger
    current_task = work_ledger.require_open(root) if prepare or task_id is not None else None
    if task_id is not None and task_id != current_task['task_id']:
        raise ProductionError('TASK_CHANGED', 'The selected destination task is not the open work task.',
            phase='variation', run=run, expected=current_task['task_id'], actual=task_id,
            required_action='Inspect work_ledger.py show and select the intended open task with --task-id.')
    if task_id is not None and task_id != task['task_id']:
        task['task_id'] = task_id
        task['authority'] = None
    prior_work = expand_basis(c.decode(_captured(loaded, task['work_basis'])))
    fields = plan.get('mutable_fields', {})
    changes = {}
    request = None
    if replace_text is not None:
        if len(replace_text) != 2:
            raise ValueError('Supply one OLD and NEW passage with --replace-text and its --reason.')
        old, new = replace_text
        if 'prompt' not in fields:
            raise ProductionError('CHANGES_UNKNOWN_FIELD', 'This input has no mutable prompt.', phase='variation',
                run=run, expected=sorted(fields), required_action='Select a run with a mutable prompt or change one of its declared fields.')
        prompt = _captured(loaded, task['delivery']['path']).decode('utf-8')
        from production_change_scope import replace_prompt_passage
        try:
            changes = {'prompt': replace_prompt_passage(prompt, old, new)}
        except ValueError as exc:
            raise ProductionError('CHANGES_CONFLICT', str(exc),
                phase='variation', run=run, file=task['delivery']['path'],
                required_action='Read the source run\'s delivery.txt and supply one unique, nonempty OLD passage, including enough surrounding text to locate it.') from exc
        request = c.encoded({'replace_text': {'old': old, 'new': new}, 'reason': reason}).decode('utf-8')
    elif prompt_file is not None:
        try:
            prompt = c.read_input_bytes(prompt_file, root=root).decode('utf-8-sig')
        except (OSError, ValueError) as exc:
            raise ProductionError('INPUT_SCHEMA_INVALID', str(exc), phase='variation', file=str(prompt_file),
                required_action='Supply the complete revised prompt as a UTF-8 text file, or pass it on stdin with --prompt-file -.') from exc
        changes = {'prompt': prompt}
        request = c.encoded({'changes': changes, 'reason': reason}).decode('utf-8')
    elif changes_file is not None:
        try:
            request_raw = c.read_input_bytes(changes_file, root=root)
            selected = c.decode(request_raw)
            request = request_raw.decode('utf-8')
            workflow.schema_check(selected, 'changes')
        except (OSError, ValueError) as exc:
            raise ProductionError('INPUT_SCHEMA_INVALID', str(exc), phase='variation', file=str(changes_file),
                required_action='Supply {"changes": {FIELD_ID: value}, "reason": text} as UTF-8 JSON.') from exc
        changes, reason = selected['changes'], selected['reason']
    else:
        reason = 'Intentional additional run of the same fixed input.'
    generation = task.get('generation')
    parameters = c.decode(_captured(loaded, generation['parameters'])) if (generation or {}).get('parameters') else {}
    spec = c.decode(_captured(loaded, generation['production_spec'])) if (generation or {}).get('production_spec') else {}
    original_model = copy.deepcopy(spec.get('target_model') or (generation or {}).get('model'))
    replacements: dict[str, bytes] = {}
    replaced: set[str] = set()
    difference = []
    checks: set[str] = set()
    problems: list[dict] = []

    def no_op(field: str, message: str) -> ProductionError:
        return ProductionError('CHANGES_NO_OP', message, phase='variation', pointer='$.changes.' + field,
                               required_action='Remove the unchanged field, or use repeat for another run of the same input.')

    def change_file(field: str, name: str, raw: bytes, before: Any, after: Any) -> None:
        if same_json(before, after):
            raise no_op(field, 'The declared field has not changed.')
        old = task['delivery']['path'] if field == 'prompt' else generation.get(name)
        if old is not None:
            replaced.add(old)
        replacements[name] = raw

    def apply(field: str, value: Any) -> Any:
        if field not in fields:
            if field in TARGET_KEYS:
                raise _target_change(root, run, '$.changes.' + field, 'A model or service is selected by retargeting, not by a field change.')
            raise ProductionError('CHANGES_UNKNOWN_FIELD', 'This field is not declared mutable by the compiler.',
                phase='variation', pointer='$.changes.' + field, actual=field, expected=sorted(fields),
                required_action='Name a field that expected lists; they are the mutable_fields of the source run\'s execution plan. '
                                'Make any other change through draft-inputs --from-run.')
        # New task values follow their current owning contract. The source
        # plan remains historical evidence, including its exported schemas.
        task_field = TASK_FIELDS.get(field, 'recording' if field == 'recording' else None)
        schema = compiler.task_field_schema(task_field) if task_field else fields[field]['schema']
        errors = validate_against_schema(value, schema)
        if errors:
            raise ProductionError('CHANGES_TYPE_INVALID', '; '.join(errors), phase='variation', pointer='$.changes.' + field,
                expected=schema,
                required_action=('Supply a complete prompt accepted by the source run in --prompt-file and run variant again.'
                                 if prompt_file is not None else 'Give this field a value accepted by expected; schema references '
                                 'resolve under schemas/. Correct --changes-file and run variant again.'))
        checks.update(fields[field]['checks'])
        if field in TASK_FIELDS:
            name = TASK_FIELDS[field]
            before = copy.deepcopy(task.get(name))
            if same_json(before, value):
                raise no_op(field, 'The authored task field is unchanged.')
            if field == 'route-reading':
                replaced.add(task['route_reading'])
                replaced.add(value)
            elif field == 'source-materials':
                replaced.update(source['path'] for source in task['sources'])
                replaced.update(source['path'] for source in value)
            elif field == 'upload-sources':
                replaced.update(source['file'] for source in task.get('upload_sources', []))
                replaced.update(source['file'] for source in value)
            task[name] = copy.deepcopy(value)
            return before
        if field == 'prompt':
            before = _captured(loaded, task['delivery']['path']).decode('utf-8')
            change_file(field, 'prompt', value.encode('utf-8'), before, value)
            return before
        if field == 'upscale-input':
            before = c.decode(_captured(loaded, task['delivery']['path']))
            raw, after = _document(root, field, value)
            if same_json(before, after):
                raise no_op(field, 'The upscale declaration is unchanged.')
            if after.get('model') != before['model']:
                raise _target_change(root, run, '$.changes.upscale-input.path', 'Another upscale target needs retargeting with a reassessed task.')
            replaced.add(task['delivery']['path']);replacements['upscale-input']=raw
            replaced.add(after['source']['path'])
            if after.get('source',{}).get('path') != before['source']['path']:
                replaced.add(before['source']['path'])
                for source in task['sources']:
                    if source['path'] == before['source']['path']:source['path'] = after['source']['path']
            return c.content_id(before)
        if field == 'negative':
            before = _captured(loaded, generation['negative']).decode('utf-8') if generation.get('negative') else ''
            change_file(field, 'negative', value.encode('utf-8'), before, value)
            return before
        if field.startswith('parameter:'):
            key = field.split(':', 1)[1]
            from render_contract_lib import _get, _put
            present, before = _get(parameters, key)
            if present and same_json(before, value):
                raise no_op(field, 'The parameter is unchanged.')
            _put(parameters, key, value)
            if generation.get('parameters'):
                replaced.add(generation['parameters'])
            replacements['parameters'] = c.encoded(parameters)
            return before
        if field in {'seed', 'count'}:
            before = generation[field]
            if same_json(before, value):
                raise no_op(field, 'The execution quantity is unchanged.')
            generation[field] = copy.deepcopy(value)
            return before
        if field == 'execution-mode':
            intent = spec['render_intent'] if spec else generation['render_intent']
            before = intent['execution_mode']
            if same_json(before, value):
                raise no_op(field, 'The execution mode is unchanged.')
            intent['execution_mode'] = value
            if spec:
                replaced.add(generation['production_spec'])
                replacements['production_spec'] = c.encoded(spec)
            return before
        if field == 'recording':
            before = copy.deepcopy(task.get('recording'))
            if same_json(before, value):
                raise no_op(field, 'The recording contract is unchanged.')
            task['recording'] = copy.deepcopy(value)
            return before
        if field in DOCUMENT_FIELDS:
            name = DOCUMENT_FIELDS[field]
            old = generation.get(name)
            previous = c.decode(_captured(loaded, old)) if old else None
            if value is None:
                if old is None:
                    raise no_op(field, 'No input is selected for this field.')
                generation.pop(name)
                replaced.add(old)
                if field == 'production-spec':
                    generation['model'] = previous['target_model']
                    generation['render_intent'] = copy.deepcopy(previous['render_intent'])
                return c.content_id(previous)
            raw, document = _document(root, field, value)
            # Relative locators inside a document resolve from its directory, so
            # equal JSON elsewhere may still name other media.
            if old is not None and same_json(previous, document) and PurePosixPath(value['path']).parent == PurePosixPath(old).parent:
                raise no_op(field, 'The named document has the same JSON content in the same directory.')
            # Referencing the actual supplied document preserves relative
            # media locators. The compiler snapshots the full dependency set.
            generation[name] = value['path']
            replaced.add(value['path'])
            if field == 'production-spec':
                generation.pop('model', None)
                generation.pop('render_intent', None)
            _redirect_source(task, old, value['path'], acquired=prior_work['sources'])
            if old:
                replaced.add(old)
            if field == 'production-spec' and document.get('target_model') != original_model:
                raise _target_change(root, run, '$.changes.production-spec.path', 'A model change needs explicit retargeting and new guidance.')
            return c.content_id(previous) if old else None
        raise ProductionError('CONTROL_NOT_AVAILABLE', 'No input binding implements the declared field.', phase='variation',
                              pointer='$.changes.' + field, actual=field)

    for field, value in changes.items():
        try:
            before = apply(field, value)
        except ProductionError as exc:
            problems.append(exc.diagnostic.as_dict())
            continue
        difference.append({'field': field, 'before': before, 'after': copy.deepcopy(value)})
    if 'production-spec' in changes and 'execution-mode' in changes:
        problems.append(ProductionError('CHANGES_CONFLICT', 'Choose a complete specification or its execution-mode field, not both.',
            phase='variation', pointer='$.changes',
            required_action='Keep production-spec or execution-mode in the changes, not both. A new specification carries '
                            'its mode in render_intent.execution_mode.').diagnostic.as_dict())
    if problems:
        first = problems[0]
        details = {key: value for key, value in first.items()
                   if key not in {'code', 'severity', 'phase', 'file', 'pointer', 'message', 'required_action', 'blocked_checks'}}
        raise ProductionError(first['code'], first['message'], phase='variation', file=first['file'], pointer=first['pointer'],
                              required_action=first['required_action'], **{**details, 'diagnostics': problems})
    # Generation validation remains the authority for retrieval context. A
    # prompt edit requires an explicitly re-assessed retrieval record. Derivation
    # does not fabricate new lookups or silently mark an old lookup applicable.
    # The derived task and every replaced input belong to the new run. They are
    # written into its staging directory and published inside the run.
    identity = identity or generate_uuid7()
    prefix = compiler.run_inputs(identity)
    derived: dict[str, bytes] = {}
    from production_authoring import materialize_file
    for name, raw in replacements.items():
        file = f'{name}.txt' if name in {'prompt', 'negative'} else f'{name}.json'
        field = 'delivery' if name in {'prompt', 'upscale-input'} else name
        before = task['delivery']['path'] if field == 'delivery' else task.get('generation', {}).get(field)
        path = materialize_file(task, derived, prefix, field=field, filename=file, raw=raw)
        _redirect_source(task, before, path, acquired=prior_work['sources'])
    task_path = prefix + '/task.json'
    if reading_key is not None or reading_snapshot is not None:
        if not variant or 'route-reading' in changes or (reading_key is not None and reading_snapshot is not None):
            raise ValueError('Select one reading for the variant with --reading-key, --reading-snapshot or the route-reading field.')
        import route_reading
        issued = (route_reading.issued_for_snapshot(root, reading_snapshot) if reading_snapshot is not None
                  else route_reading.resolve_issuance(reading_key, studio=root))
        replaced.add(task['route_reading'])
        derived['route-reading.json'] = c.encoded(route_reading.draft_record(issued))
        task['route_reading'] = prefix + '/route-reading.json'
    derived['task.json'] = c.encoded(task)
    if variant:
        derived['requested-changes.json'] = c.encoded({'changes': changes, 'reason': reason})
    parent = {'run': run, 'input_sha256': prepared['input_sha256'], 'request_sha256': plan['request_sha256'],
              'kind': 'variant' if variant else 'repeat', 'reason': reason, 'changes': difference,
              'basis': basis}
    # Select each unchanged input owner from the captured parent revision.
    # Explicit replacements acquire their own current source graphs.
    import shutil
    from production_saved_inputs import CapturedInputs, SavedReferenceReader
    current_fields = {TASK_FIELDS.get(field, DOCUMENT_FIELDS.get(field, field)) for field in changes}
    if {'prompt', 'upscale-input'} & changes.keys():
        current_fields.add('delivery')
    retained = CapturedInputs(root, loaded).selected(task, current_paths=replaced,
                                                   current_fields=current_fields, inherit_task_inputs=True)
    if variant:
        import production_authoring_work

        def read_current(path):
            name = path[len(prefix) + 1:] if path.startswith(prefix + '/') else None
            if name in derived:
                return derived[name]
            return retained.read(path) if retained.selected_path(path) else store.stable_bytes(root, path)

        def content(selected_task, read):
            documents = {name: c.decode(read(path)) for name, path in (selected_task.get('generation') or {}).items()
                         if name in DOCUMENT_FIELDS.values() or name == 'parameters'}
            return {'task': copy.deepcopy(selected_task),
                    'delivery': read(selected_task['delivery']['path']).decode('utf-8'), 'documents': documents}

        def read_parent(path):
            return _captured(loaded, path)

        change_scope = None
        if set(changes) == {'prompt'}:
            from production_reading_scope import task_selection
            references = retained.captured.references()
            before = task_selection(root, prepared['task'], SavedReferenceReader(retained.captured, read_parent),
                                    compare_amend=True, saved_references=references)
            change_scope = {'change': ['rendition' if replace_text is not None else 'rendition.prompt'], 'retain': []}
        else:
            before = content(prepared['task'], read_parent)
        current = content(task, read_current)
        task, work_files = production_authoring_work.amend_task(prior_work, task=task,
            baseline=before, request=request, delivery=current['delivery'], documents=current['documents'],
            read_source=read_current, out_dir=prefix, change_scope=change_scope)
        derived.update(work_files)
        derived['task.json'] = c.encoded(task)
        retained.task = task
        retained.current_fields.add('work_basis')
    runtime_inputs = (runtime_snapshot.compilation_inputs(root, mode='variant' if variant else 'repeat',
        parent=prepared['runtime_snapshot'], run=run, settings=settings) if execution == 'dispatcher' else None)
    compiled = compiler.compile_task(root, task_path, persist=prepare, identity=identity,
                                     runtime_inputs=runtime_inputs, derived=derived, retained_inputs=retained,
                                     repeat=not variant)
    if not compiled.report['publishable']:
        if variant and any(row['code'] == 'READING_SOURCES_CHANGED' for row in compiled.report['diagnostics']):
            from production_reading_scope import from_task
            with runtime_inputs.runtime.using():
                selection = from_task(root, task, read_source=read_current, retained_inputs=retained)
                action = _reading_action(root, task, plan, selection, runtime_inputs.runtime.settings, reading_options or {})
            compiled.report['next_action'] = action
            for row in compiled.report['diagnostics']:
                if row['code'] == 'READING_SOURCES_CHANGED':
                    row['required_action'] = ('Run the reading action and read the displayed originals, then repeat this variant '
                                              'with --reading-key and the returned reading.key.')
        raise CompilationError(compiled.report)
    try:
        notices = _implementation_notices(run, loaded.implementation_dependencies, compiled.implementation_dependencies)
        if not variant:
            original = prepared if task_id is None else {**prepared, 'task': {**prepared['task'], 'task_id': task_id}}
            expected = _repeat_identity(original, loaded.consumer, plan)
            actual = _repeat_identity(compiled.prepared, compiled.consumer, compiled.execution_plan)
            if actual != expected:
                raise ProductionError('REPEAT_INPUT_MISMATCH',
                    'Repeated preparation differs from the saved input or semantic request.', phase='variation',
                    run=run, expected=expected, actual=actual, required_action='Compare the reported input and request '
                    'digests. Declare an intended change with variant or draft-inputs --from-run.')
        if prepare:
            result = compiler.publish_compilation(root, compiled, parent=parent, current_task=current_task)
        else:
            # A check creates no run, so its plan names none.
            compiled.report['execution_plan']['run'] = None
            result = {**compiled.report, 'formal_run_created': False}
    finally:
        if compiled.directory is not None and compiled.directory.exists():
            shutil.rmtree(compiled.directory)
    result['derivation'] = parent
    result['runtime_warnings'] = [*compiled.report.get('runtime_warnings', ()), *notices]
    result['revalidated_checks' if prepare else 'required_checks']=sorted(checks)
    result.update(external_effect=False, authorization_inherited=False, candidate_required=False)
    return result


def retarget(root: Path, run: str, task_file: str | None = None, *, choices: str | None = None,
             reason: str, prepare: bool = False) -> dict:
    """Compile a reassessed image target from its task or editable choices.

    One compiler resolves the current model, offering and dependent evidence.
    Meaningful authored inputs and applicable grants keep their existing scope;
    lineage names the previous exact request without pretending a new request
    has already been executed or reviewed.
    """
    import production_operations as workflow
    import production_compiler as compiler
    import work_ledger
    import shutil

    root = c._root(root)
    c.text(reason, 'retarget reason')
    if (task_file is None) == (choices is None):
        raise ValueError('retarget selects exactly one task or editable choices file')
    loaded = workflow.read_run(root, run)
    previous = loaded.prepared
    before = loaded.artifacts['execution-plan.json']
    if previous['task']['execution'] not in {'dispatcher', 'external'} or not before.get('request_sha256'):
        raise ProductionError('RETARGET_NOT_APPLICABLE', 'Retargeting starts from an exact prepared image request.', phase='retarget',
            required_action='Name a dispatcher or external image run with --from. Change the target of another run through '
                            'draft-inputs --from-run with --model and --service, then follow inspect-inputs for that draft.')
    if choices is None:
        task = c.decode(store.stable_bytes(root, task_file))
        workflow.validate_task(task)
        source = None
    else:
        from production_inputs import authoring_view
        authored = authoring_view(root, choices)
        task, source = authored['task'], authored['source_run']
    if task['execution'] not in {'dispatcher', 'external'}:
        raise ProductionError('RETARGET_NOT_APPLICABLE', 'The reassessed task must declare an image request.', phase='retarget',
            required_action='Supply a task or choices whose execution is dispatcher or external. An authored revision is '
                            'saved with save --choices, not retargeted.')
    for field in ('task_id', 'production_id'):
        if task[field] != previous['task'][field]:
            if (field == 'task_id' and source is not None and source['run'] == run
                    and work_ledger.require_open(root)['task_id'] == task['task_id']):
                continue
            raise ProductionError('RETARGET_SCOPE_MISMATCH', 'Retargeting retains the work task and production series.',
                phase='retarget', pointer='$.' + field, expected=previous['task'][field], actual=task[field],
                required_action='Retain the production series; use draft-inputs --from-run with --new-task or --task-id to select another work task explicitly.')
    current_task = work_ledger.require_open(root) if prepare else None
    if choices is None:
        compiled = compiler.compile_task(root, task_file, persist=prepare)
    else:
        from production_inputs import compile_choices
        compiled = compile_choices(root, choices, persist=prepare)
    if not compiled.report['publishable']:
        if prepare:
            raise CompilationError(compiled.report)
        return compiled.report
    task = compiled.prepared['task']
    new_plan = compiled.execution_plan
    if not new_plan.get('request_sha256'):
        if compiled.directory is not None:
            shutil.rmtree(compiled.directory, ignore_errors=True)
        raise ProductionError('RETARGET_NOT_APPLICABLE', 'The selected target needs its exact prepared image request.', phase='retarget',
            required_action='Reassess the task as a dispatcher request, or as an external image task whose image input holds '
                            'its exact external request.')
    from production_target import identity_changed, prepared_identity
    old_target = prepared_identity(previous['task'], before, loaded.consumer, loaded.artifacts.get('package.json'))
    new_target = prepared_identity(task, new_plan, compiled.consumer, compiled.package)
    changes = []
    if task['task_id'] != previous['task']['task_id']:
        changes.append({'field': 'task', 'before': previous['task']['task_id'], 'after': task['task_id']})
    if identity_changed(old_target, new_target):
        changes.append({'field': 'target', 'before': old_target, 'after': new_target})
    old_runtime = (previous.get('runtime_snapshot') or {}).get('sha256')
    new_runtime = (compiled.prepared.get('runtime_snapshot') or {}).get('sha256')
    if old_runtime != new_runtime:
        changes.append({'field': 'runtime', 'before': old_runtime, 'after': new_runtime})
    if not any(item['field'] in {'target', 'runtime'} for item in changes):
        if compiled.directory is not None:
            shutil.rmtree(compiled.directory, ignore_errors=True)
        raise ProductionError('RETARGET_NO_OP', 'Neither the target nor the pack runtime has changed.', phase='retarget',
            required_action='Use variant for same-target input changes, repeat for another run, or resume for recovery.')
    parent = {'run': run, 'input_sha256': previous['input_sha256'], 'request_sha256': before['request_sha256'],
              'kind': 'retarget', 'reason': reason, 'changes': changes, 'basis': []}
    if prepare:
        result = compiler.publish_compilation(root, compiled, parent=parent, current_task=current_task)
    else:
        result = compiled.report
        if compiled.directory is not None:
            shutil.rmtree(compiled.directory, ignore_errors=True)
    checks = ['request-validation', 'recording', 'request', 'source-applicability']
    if task['execution'] == 'dispatcher':
        checks += ['execution-profile']
    if task['route'] == 'generation':
        checks += ['target-guidance', 'retrieval', 'render-intent', 'reference-transport']
    elif task['route'] == 'upscale':
        checks += ['upscale-source', 'scale-factor', 'render-intent', 'transport']
    result.update(derivation=parent, external_effect=False, authorization_inherited=False,
                  candidate_required=False, required_checks=sorted(set(checks)))
    return result






def command(args, parser):
    if args.command == 'retarget':
        return retarget(args.root, args.source_run, args.task, choices=args.choices, reason=args.reason, prepare=args.prepare)
    from pack_runtime_cli import has_pack_runtime_arguments, resolve_pack_runtime
    settings = resolve_pack_runtime(parser, args).settings if has_pack_runtime_arguments(args) else None
    from route_reading import resolve_context_options
    if getattr(args, 'draft_prompt', None) is not None:
        if args.prepare or args.reading_key or args.reading_snapshot or args.candidate:
            parser.error('Use --prepare, --reading-key, --reading-snapshot and --candidate with the edited input. '
                         '--draft-prompt opens the source and gives the command to preview your edit.')
        return draft_prompt(args.root, args.source_run, args.draft_prompt, settings=settings, reason=args.reason, task_id=args.task_id,
                            reading_options=resolve_context_options(args))
    return derive(args.root, args.source_run, changes_file=getattr(args, 'changes_file', None), prepare=args.prepare,
                  prompt_file=getattr(args, 'prompt_file', None),
                  candidates=getattr(args, 'candidate', []), replace_text=getattr(args, 'replace_text', None),
                  reason=getattr(args, 'reason', None), task_id=args.task_id,
                  reading_key=getattr(args, 'reading_key', None), reading_snapshot=getattr(args, 'reading_snapshot', None),
                  reading_options=resolve_context_options(args),
                  settings=settings)
