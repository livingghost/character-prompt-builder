"""Select knowledge for the actual editable work, without inheriting knowledge.

The choices file owns the current stage. Saved definitions, depictions and text
remain actual source material; a previous stage's delivery receipt is never a
substitute for reading the current operation's complete source contracts.
"""
from __future__ import annotations

import base64
import copy
from pathlib import Path

from authoring_work import expand_basis
import execution_contract as c
from production_change_scope import (CHANGE_SCOPES, RETAIN_SCOPES, PROFILES,
                                     validate_change_scope)
import production_change_scope

STAGES = ('definition', 'depiction', 'rendition', 'prepare')
CONVERSATION_STAGES = STAGES[:-1]
SOURCE_FORMATS = frozenset({'text', 'json', 'image', 'binary', 'unknown'})
CONDITIONS = frozenset({'image-source', 'unknown-sources', 'references', 'accepted-variation',
    'state', 'action-slice', 'multiple-results', 'target-change', 'semantic-edit',
    'render-intent', 'production-spec', 'plot', 'comparison-baseline', 'literal-amendment'})
FIELDS = {'stage', 'composition', 'source_formats', 'documents', 'render_operation', 'conditions'}
CHANGE_FIELDS = {'change_scope', 'profiles', 'observed_changes', 'change_conflicts', 'comparison_notices'}
STAGE_MEANINGS = {
    'definition': 'Establish or revise the concrete character and source applications for this use. '
                  'Carry the active brief into each item. Separate what a reply settles from your own suggestions.',
    'depiction': 'Develop the depiction, candidate and independent criteria. For a requested degree or change, '
                 'identify the visible difference in this scene and what must still work.',
    'rendition': 'Inspect the selected source uses, native choices and retained wording. '
                 'Apply requested interface choices at their owners, then write or revise the text '
                 'needed by the commissioned change. Preserve unaffected wording in an amendment, '
                 'including an input-only change. Read the whole input against the commission.',
    'prepare': 'Bind the saved input to the exact native request while preserving its meaning.',
}


def stage(choices: dict, task: dict | None = None) -> str:
    """An unscoped existing task retains its final input operation until selected."""
    selected = choices.get('authoring_stage')
    if selected is None:
        selected = 'prepare'
    if selected not in STAGES:
        raise ValueError('authoring_stage must be one of: ' + ', '.join(STAGES))
    return selected


def operation(selected: str, execution: str) -> str:
    if selected not in STAGES:
        raise ValueError('unknown authoring stage: ' + str(selected))
    return 'prepare' if selected == 'prepare' and execution != 'authored' else 'author'


def validate(value: dict | None, *, reading_operation: str | None = None, execution: str | None = None) -> None:
    if value is None:
        return
    c.exact(value, FIELDS | (CHANGE_FIELDS if 'change_scope' in value else set())
            | ({'delivery'} if 'delivery' in value else set()), 'authoring reading scope')
    if value['stage'] not in STAGES or value['composition'] not in {'compose', 'amend'}:
        raise ValueError('authoring reading needs its actual stage and compose/amend operation')
    for key in ('source_formats', 'documents', 'conditions'):
        rows = value[key]
        if not isinstance(rows, list) or any(not isinstance(item, str) or not item for item in rows) or rows != sorted(set(rows)):
            raise ValueError('authoring reading ' + key + ' must be normalized unique strings')
    if set(value['source_formats']) - SOURCE_FORMATS:
        raise ValueError('unknown authoring source format')
    if set(value['conditions']) - CONDITIONS:
        raise ValueError('unknown authoring reading condition')
    if 'literal-amendment' in value['conditions'] and (
            value.get('delivery') != 'conversation' or value['stage'] != 'rendition'
            or value['composition'] != 'amend'):
        raise ValueError('literal-amendment requires a conversational amendment at --stage rendition')
    if value['render_operation'] is not None:
        c.text(value['render_operation'], 'selected render operation')
    if 'delivery' in value:
        if value['delivery'] != 'conversation' or value['stage'] not in CONVERSATION_STAGES:
            raise ValueError('conversation delivery requires a definition, depiction or rendition stage')
        if 'change_scope' in value:
            raise ValueError('conversation delivery derives compose/amend from its actual work; saved change_scope belongs to Studio choices')
        formats, conditions = set(value['source_formats']), set(value['conditions'])
        required = set()
        if 'image' in formats or 'references' in conditions or 'semantic-edit' in conditions:
            required.add('image-source')
        if formats.intersection({'binary', 'unknown'}):
            required.add('unknown-sources')
        if 'semantic-edit' in conditions:
            required.add('references')
        if not required.issubset(conditions):
            raise ValueError('conversation source formats and image uses need their corresponding conditions')
        if not formats and conditions.intersection({'image-source', 'unknown-sources', 'references', 'semantic-edit'}):
            raise ValueError('conversation no-sources cannot contain image or unknown source conditions')
        if value['documents']:
            raise ValueError('conversation source selections belong to its actual work; documents selects saved Studio owners')
        if reading_operation is not None and reading_operation != 'author':
            raise ValueError('conversation delivery selects --operation author')
        if execution is not None and execution != 'authored':
            raise ValueError('conversation delivery selects --execution authored')
    if 'change_scope' in value:
        validate_change_scope(value['change_scope'])
        if value['composition'] != 'amend':
            raise ValueError('a change-aware reading scope requires retained amend')
        for key in ('profiles', 'observed_changes', 'change_conflicts'):
            rows = value[key]
            if (not isinstance(rows, list) or any(not isinstance(item, str) for item in rows)
                    or rows != sorted(set(rows))):
                raise ValueError('authoring reading ' + key + ' must be normalized unique strings')
        if not value['profiles'] or set(value['profiles']) - PROFILES:
            raise ValueError('unknown or empty amendment profiles')
        if set(value['change_conflicts']) - set(RETAIN_SCOPES):
            raise ValueError('unknown retained owner conflict')
        if not isinstance(value['comparison_notices'], list):
            raise ValueError('amendment comparison notices must be a list')
        for row in value['comparison_notices']:
            c.exact(row, {'cause', 'message', 'required_action'}, 'amendment comparison notice')
            for key in row:
                c.text(row[key], 'amendment comparison ' + key)
    if reading_operation is not None and execution is not None and reading_operation != operation(value['stage'], execution):
        raise ValueError('the authoring stage and reading operation differ')


def conversation(*, stage: str, composition: str = 'compose', source_formats=None,
                 conditions=None, no_sources: bool = False, reference_delivery: bool = False,
                 render_operation: str | None = 'generation') -> dict:
    """Select an in-context candidate from explicit source facts, never from prose.

    Omitted source facts are unknown; no_sources declares there are no
    additional sources. An image may inform the depiction without being
    supplied as model media; reference_delivery selects that use.
    """
    if no_sources and source_formats:
        raise ValueError('--no-sources cannot be combined with --source-format')
    formats = [] if no_sources else list(source_formats) if source_formats else ['unknown']
    selected = set(conditions or [])
    if no_sources and (reference_delivery or selected.intersection(
            {'image-source', 'unknown-sources', 'references', 'semantic-edit'})):
        raise ValueError('--no-sources conflicts with selected image or unknown sources')
    if reference_delivery:
        selected.add('references')
    if 'image' in formats:
        selected.add('image-source')
    if {'binary', 'unknown'} & set(formats):
        selected.add('unknown-sources')
    if 'semantic-edit' in selected:
        selected.add('references')
    if 'references' in selected:
        selected.add('image-source')
    value = {'delivery': 'conversation', 'stage': stage, 'composition': composition,
             'source_formats': sorted(set(formats)), 'documents': [],
             'render_operation': render_operation, 'conditions': sorted(selected)}
    validate(value, reading_operation='author', execution='authored')
    return value


def from_work(work: dict, *, stage: str) -> dict:
    """Derive conversational reading facts from the acquired actual input."""
    from authoring_work import resolve_work
    resolved = resolve_work(work, complete=False)
    content, basis = resolved['content'], resolved['context']
    model_input = content.get('model_input', {})
    if not isinstance(model_input, dict):
        raise ValueError('content.model_input must be an object')
    images = model_input.get('images', [])
    if not isinstance(images, list) or any(not isinstance(row, dict) for row in images):
        raise ValueError('content.model_input.images must be an array of selected image uses')
    selected_images = {row.get('source') for row in images}
    if not selected_images.issubset(basis['sources']):
        raise ValueError('model input images must select acquired work sources')
    formats = set()
    for name, source in basis['sources'].items():
        kind = source['format']
        if name in selected_images:
            kind = 'image'
        else:
            from authoring_work import source_bytes
            from authoring_input import image_metadata
            if image_metadata(source_bytes(source)) is not None:
                kind = 'image'
        formats.add(kind)
    conditions = set()
    if images:
        conditions.add('references')
    if model_input:
        conditions.add('render-intent')
    if type(model_input.get('count')) is int and model_input['count'] > 1:
        conditions.add('multiple-results')
    return conversation(stage=stage, composition=basis['operation'],
                        source_formats=sorted(formats), no_sources=not formats,
                        conditions=conditions, reference_delivery=bool(images))


def matches(rule: dict, value: dict) -> bool:
    """Only explicit structure selects scope; prose is never classified."""
    if 'stages' in rule and value['stage'] not in rule['stages']:
        return False
    if 'compositions' in rule and value['composition'] not in rule['compositions']:
        return False
    if 'profiles_any' in rule and not set(value.get('profiles') or []).intersection(rule['profiles_any']):
        return False
    if 'changes_any' in rule:
        changes = set((value.get('change_scope') or {}).get('change', [])) | set(value.get('observed_changes') or [])
        if 'unknown' in changes:
            changes.update(CHANGE_SCOPES)
        if not changes.intersection(rule['changes_any']):
            return False
    conditions = set(value['conditions'])
    # Other source or control decisions still need their complete contracts.
    # Only a declared text replacement can use the narrower rendition rules.
    if conditions - {'literal-amendment', 'comparison-baseline'} or set(value['source_formats']) - {'text'}:
        conditions.discard('literal-amendment')
    # An unreadable selected original must not be used as evidence of absence.
    # Its ordinary input diagnostic still requires source repair.
    if 'unknown-sources' in conditions:
        conditions.update({'image-source', 'accepted-variation', 'state', 'action-slice'})
    if 'conditions_any' in rule and not conditions.intersection(rule['conditions_any']):
        return False
    if 'conditions_all' in rule and not set(rule['conditions_all']).issubset(conditions):
        return False
    if 'conditions_none' in rule and conditions.intersection(rule['conditions_none']):
        # Retain both conception paths while an actual source is unresolved.
        return 'unknown-sources' in conditions
    return True


def _stages(profiles: list[str]) -> list[str]:
    selected = {'prepare'}
    if 'amend-definition' in profiles:
        selected.update(STAGES)
    if 'amend-depiction' in profiles:
        selected.update({'depiction', 'rendition'})
    if 'amend-references' in profiles:
        selected.add('depiction')
    if set(profiles).intersection({'amend-rendition', 'amend-controls', 'retarget'}):
        selected.add('rendition')
    return [name for name in STAGES if name in selected]


def initial_stage(change_scope: dict | None) -> str:
    validate_change_scope(change_scope)
    if change_scope is None:
        return 'definition'
    return _stages([production_change_scope.PROFILE_BY_SCOPE[name.split('.')[0]]
                    for name in change_scope['change']])[0]


def next_stage(scope: dict) -> str | None:
    selected = scope['stage']
    stages = _stages(scope['profiles']) if scope.get('change_scope') is not None else list(STAGES)
    following = [name for name in stages if STAGES.index(name) > STAGES.index(selected)]
    return following[0] if following else None


def _selected_value(root: Path, value):
    if not isinstance(value, dict) or not isinstance(value.get('file'), str):
        return value
    path = c.local(root, value['file'])
    raw = c.read(path)
    result = c.decode(raw) if path.suffix.lower() == '.json' or value.get('field') else raw.decode('utf-8')
    for part in value.get('field', []):
        result = result[part]
    return result


def _is_image(source: dict) -> bool:
    if source.get('format') != 'binary':
        return False
    raw = base64.b64decode(source['data'], validate=True)
    return (raw.startswith((b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'GIF87a', b'GIF89a', b'BM', b'II*\x00', b'MM\x00*'))
            or raw[:4] == b'RIFF' and raw[8:12] == b'WEBP'
            or len(raw) > 12 and raw[4:8] == b'ftyp' and raw[8:12] in {b'avif', b'avis', b'heic', b'heif'})


def _image_plan(root: Path, value) -> dict:
    if isinstance(value, str):
        value = c.load(c.local(root, value))
    if not isinstance(value, dict):
        raise ValueError('selected image input must be a plan object or a readable plan file')
    return value


def _reference_conditions(root: Path, authored: dict, external: dict, task: dict) -> set[str]:
    """Follow current source owners; retained witnesses and transports select no sources."""
    from production_reference_inputs import _authored_rows
    from production_target import _reference_choices
    result = set()
    try:
        selected = any(_authored_rows(value) for value in _reference_choices(authored, external))
        # Canonical reference choices replace external transport rows, which can
        # remain after their source was deselected. A current inline plan also
        # replaces the original task's image-input path.
        if external.get('reference_delivery') is not None:
            delivery = external['reference_delivery']
            if not isinstance(delivery, dict) or not isinstance(delivery.get('choices'), dict):
                raise ValueError('selected reference delivery requires its source choices')
            plan = None
        elif 'image_input' in external:
            plan = external['image_input']
        elif authored.get('references') is not None:
            plan = None
        else:
            plan = task.get('image_input')
        if plan is not None:
            rows = _image_plan(root, plan).get('references', [])
            if not isinstance(rows, list):
                raise ValueError('selected image input requires its reference rows')
            selected = selected or bool(rows)
        if selected:
            result.update({'references', 'image-source'})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # An unreadable selected plan cannot establish that no image is used.
        # The ordinary input diagnostics still require its repair.
        result.update({'references', 'image-source', 'unknown-sources'})
    return result


def _selected_target_identity(root: Path, target: dict, task: dict, external: dict, *, read_source=None) -> dict:
    """Compare model/input selection separately from execution and operation."""
    from production_target import amendment_identity
    return amendment_identity(root, target, task, external, read_source=read_source)


def _baseline_target_identity(root: Path, basis: dict, *, read_source=None) -> dict | None:
    """Compare with an actual earlier selection, never an unanswered target.

    The saved work basis is available both while issuing an editable reading
    and while checking its compiled task. An unanswered initial candidate is
    not evidence of a previous model, while a selected but unreadable baseline
    remains conservatively unknown.
    """
    baseline = basis.get('baseline') or {}
    previous_task = (baseline.get('authoring') or {}).get('task') or baseline.get('task')
    if previous_task is None or previous_task.get('execution') not in {'dispatcher', 'external'}:
        return None
    try:
        if baseline.get('authoring') is not None:
            previous = _selected_target_identity(root, baseline.get('target') or {}, previous_task,
                                                 baseline.get('external') or {}, read_source=read_source)
        else:
            read = read_source or (lambda path: c.read(c.local(root, path)))
            prior = task_selection(root, previous_task, read)
            previous = _selected_target_identity(root, prior.get('target') or {}, previous_task,
                                                 prior.get('external') or {}, read_source=read)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    return previous if previous.get('model') is not None or previous.get('service') is not None else None


def selection(root: Path, choices: dict, task: dict, *, basis: dict | None = None,
              context: dict | None = None, selected_stage: str | None = None, read_source=None) -> dict:
    """Project the one authored selection into reproducible reading conditions."""
    authored = choices.get('authoring') or {}
    documents = authored.get('documents') or {}
    conditions, formats = set(), set()
    if basis is None:
        basis_path = ((context or {}).get('authoring_work') or {}).get('basis')
        try:
            basis = expand_basis(c.load(c.local(root, basis_path))) if basis_path else {}
        except (ValueError, OSError, TypeError):
            basis = {}
            conditions.add('unknown-sources')
    else:
        basis = expand_basis(basis)
    if basis.get('operation') == 'compose' and basis.get('baseline') is not None:
        conditions.add('comparison-baseline')
    applied = {row['source'] for row in basis.get('applications', {}).values()}
    for identifier in applied:
        source = basis.get('sources', {}).get(identifier)
        if not isinstance(source, dict):
            formats.add('unknown'); conditions.add('unknown-sources'); continue
        kind = source.get('format', 'unknown')
        try:
            if _is_image(source):
                kind = 'image'
                conditions.add('image-source')
            elif kind == 'binary':
                conditions.add('unknown-sources')
        except (ValueError, TypeError):
            conditions.add('unknown-sources')
        formats.add(kind if kind in {'text', 'json', 'image', 'binary'} else 'unknown')
    external = choices.get('external') or {}
    conditions.update(_reference_conditions(root, authored, external, task))
    direction = task.get('direction') or {}
    if direction.get('action_slice') is not None:
        conditions.add('action-slice')
    if direction.get('source_allowances'):
        conditions.add('accepted-variation')
    if any(binding.get('treatment') == 'authorized-variation'
           for row in task.get('criteria', []) if isinstance(row, dict)
           for binding in (row.get('identity_bindings') or []) if isinstance(binding, dict)):
        conditions.add('accepted-variation')
    if (set(documents).intersection({'state_graphs', 'state_lineage', 'state_snapshot', 'visual_continuity'})
            or choices.get('visual') is not None or task.get('route') == 'state-series'):
        conditions.add('state')
    if task.get('semantic_edit') or (choices.get('task_changes') or {}).get('semantic_edit'):
        conditions.update({'semantic-edit', 'image-source', 'references'})
    generation = authored.get('generation') or {}
    if generation.get('render_intent') is not None or (task.get('generation') or {}).get('render_intent') is not None:
        conditions.add('render-intent')
    if isinstance(generation.get('count'), int) and generation['count'] > 1 or task.get('route') in {'batch', 'state-series', 'character-sheet'}:
        conditions.add('multiple-results')
    if ('production_spec' in documents or any(row.get('role') == 'production-spec'
            and row.get('disposition') == 'applied' for row in task.get('sources', []))):
        conditions.add('production-spec')
    if 'plot' in documents:
        conditions.add('plot')
    target = choices.get('target') or {}
    saved_identity = (((context or {}).get('derived_from') or {}).get('source_run') or {}).get('target_identity')
    # A saved external run records its provider wire ID in target_identity,
    # while its captured editable baseline records the catalog selection.
    # Compare the like-for-like selection first; the saved run still owns
    # independently recorded execution, service and operation facts.
    baseline_identity = _baseline_target_identity(root, basis, read_source=read_source)
    previous = baseline_identity if baseline_identity is not None else saved_identity
    if previous is not None:
        try:
            from production_target import identity_changed
            now = _selected_target_identity(root, target, task, external, read_source=read_source)
            # A previously unanswered operation is not a different operation.
            # Compare explicit facts present on both sides; keep an entirely
            # unreadable prior selection conservative, and require a current
            # model and service before assuming equality.
            comparable = {key: value for key, value in now.items()
                          if value is not None and previous.get(key) is not None}
            changed = (not (previous.get('model') or previous.get('service'))
                       or not now.get('model') or not now.get('service')
                       or identity_changed(previous, comparable))
            if baseline_identity is not None and saved_identity is not None:
                saved_facts = {key: value for key, value in now.items()
                               if key != 'model' and value is not None and saved_identity.get(key) is not None}
                changed = (changed or not (saved_identity.get('model') or saved_identity.get('service'))
                           or identity_changed(saved_identity, saved_facts))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            changed = True
        if changed:
            conditions.add('target-change')
    value = {'stage': selected_stage or stage(choices, task),
             'composition': basis.get('operation') or ((context or {}).get('authoring_work') or {}).get('operation') or 'compose',
             'source_formats': sorted(formats), 'documents': sorted(documents),
             'render_operation': target.get('operation') or ('upscale' if task.get('route') == 'upscale' else 'generation'),
             'conditions': sorted(conditions)}
    value.update(production_change_scope.evaluate(root, choices, task, basis, read_source=read_source))
    validate(value)
    return value


def from_choices(root: Path, path: str, *, selected_stage: str | None = None,
                 include_choices: bool = False) -> tuple:
    root = c._root(root)
    choices = c.load(c.local(root, path))
    context = c.load(c.local(root, (Path(path).parent / 'context.json').as_posix()))
    import production_inputs
    task = production_inputs._chosen_task(context['task_content'], choices)
    from input_evidence import InputEvidence
    import production_target
    reader = InputEvidence(root, named_roots={'@skill': production_inputs.ROOT})
    out_dir = (Path(path).parent / 'view').as_posix()
    projected = production_target.project(choices, task, root, reader, out_dir)
    scope = production_inputs.projected_scope(root, projected, reader, out_dir,
        context=context, selected_stage=selected_stage)
    result = (scope, projected['task'])
    return (*result, choices) if include_choices else result


def task_selection(root: Path, task: dict, read_source, *, compare_amend: bool = False,
                   saved_references: dict | None = None) -> dict:
    """Read a completed task's actual selectors, without a reading receipt."""
    from production_authoring import DOCUMENTS, TEXT_DOCUMENTS, GENERATED_TASK_FIELDS
    from production_target import extract
    task = copy.deepcopy(task)
    generation = task.get('generation') or {}
    documents = {name: None for name in DOCUMENTS if generation.get(name) is not None}
    if generation.get('production_spec'):
        documents['production_spec'] = c.decode(read_source(generation['production_spec']))
    else:
        specifications = [row for row in task.get('sources', [])
                          if row['disposition'] == 'applied' and row['role'] == 'production-spec']
        if specifications:
            documents['production_spec'] = c.decode(read_source(specifications[0]['path']))
    plan = c.decode(read_source(task['image_input'])) if task.get('image_input') else None
    references = None
    prepared = None
    prepared_path = generation.get('references')
    if prepared_path:
        prepared = c.decode(read_source(generation['references']))
        references = {'image_input': {'references': prepared['selected_references']}}
    if compare_amend and plan is not None and plan.get('prepared_references'):
        prepared_path = plan['prepared_references']
        prepared = c.decode(read_source(prepared_path))
    if plan is not None and 'references' in plan:
        references = {**(references or {}), 'image_input': {'references': plan['references']}}
    authored = {'task': task, 'documents': documents, 'generation': copy.deepcopy(generation),
                'references': references, 'upscale': None}
    if compare_amend:
        if task.get('execution') == 'dispatcher' and prepared is not None:
            import production_reference_inputs
            references = production_reference_inputs.draft(saved_references['prepared'] if saved_references else prepared,
                package_root=saved_references['root'] if saved_references else c.local(root, prepared_path, exists=False).parent,
                source_archive=saved_references['source_archive'] if saved_references else None, root=root,
                mirrored_input=plan is not None and plan.get('prepared_references') == prepared_path)
            authored['references'] = references
        documents.update({name: (read_source(generation[name]).decode('utf-8') if name in TEXT_DOCUMENTS
                                  else c.decode(read_source(generation[name])))
                          for name in DOCUMENTS if generation.get(name) is not None})
        authored['task'] = {key: value for key, value in task.items() if key not in GENERATED_TASK_FIELDS}
        authored['delivery'] = {'content': read_source(task['delivery']['path']).decode('utf-8'),
                                'translation_notes': task['delivery'].get('translation_notes')}
        authored['source_files'] = {row['path']: c.digest(read_source(row['path']))
                                    for row in task.get('sources', [])}
        authored['generation'] = {key: value for key, value in generation.items()
                                  if key not in DOCUMENTS and key not in {'references', 'request_validation'}}
    if task.get('route') == 'upscale' and task.get('execution') == 'dispatcher':
        authored['upscale'] = c.decode(read_source(task['delivery']['path']))
    external = {'image_input': plan} if task.get('execution') == 'external' else None
    if compare_amend and task.get('execution') == 'external' and plan is not None:
        import image_input
        import production_external_inputs
        binding = plan.get('external_request') or {}
        native = binding.get('request')
        if native is None and binding.get('file'):
            native = c.decode(read_source(binding['file']))
        comparison_request = copy.deepcopy(native)
        if binding.get('reference_text') is not None:
            # Recompute the captured source/expansion relationship against the
            # actual request and references before comparing authored channels.
            # A valid placeholder expansion is a derived representation; a
            # mismatched native prompt or transformation still fails here.
            import request_contract
            recommended_positive = ''
            if plan['model'].get('catalog_status') == 'defined':
                model_record = c.decode(read_source(plan['model']['evidence']['path']))
                recommended_positive = model_record.get('recommended_positive_prompt') or ''
            intent = image_input.external_render_intent(task, read_source)
            _, reference_text = image_input.resolve_request_text(
                plan, {**binding, 'render_intent': intent}, native, prepared=prepared,
                recommended_positive=recommended_positive)
            for channel, field in (('prompt', 'prompt_field'), ('negative_prompt', 'negative_field')):
                if binding.get(field) is not None:
                    request_contract.put(comparison_request, binding[field],
                                         reference_text['channels'][channel]['source_text'])
        external = production_external_inputs.draft(plan, native, prepared=prepared, root=root,
            package_root=c.local(root, prepared_path, exists=False).parent if prepared_path else None)
        # Drafting clears fields whose values the target and delivery owners
        # will generate. This finished-input view compares the actual bound
        # values instead, excluding only the adapter's transient request ID.
        adapter = image_input.external_transport(plan)
        external['request'] = (adapter.editable_external_request(comparison_request)
                               if adapter is not None else comparison_request)
        authored['references'] = None
    # Editable extraction moves the model selector out of the image plan. The
    # final-input comparison still needs that plan's acquired contract to prove
    # equivalence with a registered dispatcher input. Preserve it only in this
    # derived read view; editable drafts retain their single target owner.
    acquired_model = copy.deepcopy(((external or {}).get('image_input') or {}).get('model')) if compare_amend else None
    target = extract(task, authored, external)
    if acquired_model is not None:
        external['image_input']['model'] = acquired_model
    return {'authoring_stage': 'prepare', 'authoring': authored, 'target': target,
            'external': external, 'task_changes': {}}


def from_task(root: Path, task: dict, *, read_source=None, retained_inputs=None) -> dict:
    """Derive final-input knowledge from actual task sources at publication.

    Editable choices, exported tasks and direct task preparation share this
    boundary. The supplied receipt cannot choose its own stage or conditions.
    The caller supplies its captured reader so source selection and compilation
    observe the same bytes.
    """
    read_source = read_source or (lambda path: c.read(c.local(root, path)))
    basis = expand_basis(c.decode(read_source(task['work_basis'])))
    compare = basis.get('change_scope') is not None
    retained = None
    if compare and retained_inputs is not None and retained_inputs.selected_field('references'):
        from production_saved_inputs import SavedReferenceReader
        retained = retained_inputs.captured.references()
        read_source = SavedReferenceReader(retained_inputs.captured, read_source)
    choices = task_selection(root, task, read_source, compare_amend=compare, saved_references=retained)
    result = selection(root, choices, task, basis=basis, selected_stage='prepare',
                       read_source=read_source)
    conflicts = production_change_scope.diagnostics(result, basis_path=task.get('work_basis'))
    if conflicts:
        from production_diagnostics import ProductionError
        row = conflicts[0]
        raise ProductionError(row['code'], row['message'], phase=row['phase'], file=row['file'],
                              pointer=row['pointer'], required_action=row['required_action'],
                              guidance=row['guidance'], retained_conflicts=row['retained_conflicts'])
    return result


def actions(root: Path, path: str, selected: str, runtime_arguments: dict | None = None) -> list[dict]:
    from cli_invocation import python_argv, shown
    result = []
    for target in STAGES:
        if target == selected:
            continue
        arguments = {'root': str(root), 'choices': path, 'stage': target, **(runtime_arguments or {})}
        argv = python_argv(Path(__file__).with_name('production_workflow.py'), 'stage-inputs')
        for name, value in arguments.items():
            for item in value if isinstance(value, list) else [value]:
                argv.extend(('--' + name, str(item)))
        result.append({'operation': 'stage-inputs', 'stage': target, 'args': arguments,
                       'argv': argv, 'shown': shown(argv), 'reason': STAGE_MEANINGS[target],
                       'external_effect': False})
    return result


def _diagnostic_stage(row: dict) -> str:
    field = row.get('field') or row.get('pointer') or ''
    if field.startswith('authoring_work/basis/depiction'):
        return 'depiction'
    if field.startswith(('reading', '/reading', 'work_basis', 'basis', '/basis')) or 'IDENTITY' in row.get('code', ''):
        return 'definition'
    if any(part in field for part in ('subjects', '.identity', '.sources', 'source_roles')):
        return 'definition'
    if any(part in field for part in ('direction', 'criteria', 'creative_intent', 'semantic_edit', 'render_intent')):
        return 'depiction'
    if field.startswith(('authoring.delivery', 'authoring.documents.negative', 'authoring.documents.parameters',
                         'authoring.documents.integrated_prompt', 'authoring.documents.native_negative',
                         'target', 'authoring.generation')):
        return 'rendition'
    if field.startswith(('validation', 'external', 'visual', 'authoring.references', 'authoring.upscale')):
        return 'prepare'
    return 'current'


def projection(choices: dict, task: dict, unresolved: list[dict], *, scope: dict | None = None) -> dict:
    """Separate current work from final-input omissions, preserving every defect."""
    selected = stage(choices, task)
    current, pending = [], []
    selected_rows = list(unresolved)
    for row in production_change_scope.diagnostics(scope or {}):
        if not any(item.get('retained_conflicts') == row['retained_conflicts'] for item in selected_rows):
            selected_rows.append(row)
    for row in selected_rows:
        owner = _diagnostic_stage(row)
        # A selected model must be usable while considering model-dependent
        # depiction. Preparation still checks every original final-input defect.
        relevant = (selected == 'prepare' or owner in {'definition', 'current', selected}
                    or selected == 'depiction' and owner == 'rendition' and str(row.get('field', '')).startswith('target')
                    and choices.get('target') is not None)
        (current if relevant else pending).append(row)
    stages = _stages(scope['profiles']) if scope is not None and scope.get('change_scope') is not None else list(STAGES)
    remaining = [name for name in stages if STAGES.index(name) > STAGES.index(selected)]
    return {'stage': selected, 'purpose': STAGE_MEANINGS[selected],
            'next_stage': remaining[0] if remaining else None, 'remaining_stages': remaining,
            'structural_ready': not current, 'final_inputs_ready': selected == 'prepare' and not selected_rows,
            'unresolved': current, 'pending': pending,
            'meaning': 'Structural readiness does not establish artistic completion, source authority or final publishability.'}


def select(root: Path, path: str, selected: str) -> None:
    if selected not in STAGES:
        raise ValueError('unknown authoring stage: ' + str(selected))
    import production_store as store
    with store.transaction(root):
        file = c.local(root, path)
        choices = c.load(file)
        if choices.get('authoring_stage') == selected:
            return
        choices['authoring_stage'] = selected
        # Keep all previous actual source files and issuance history. The new
        # current scope makes no claim of retained knowledge or current reading.
        choices['reading'] = {'reading_key': None}
        c.atomic(file, c.encoded(choices), replace=True)
