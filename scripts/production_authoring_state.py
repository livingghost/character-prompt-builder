"""Discover an open task's saved input choices and reading progress without rebuilding them."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import execution_contract as c
from cli_invocation import python_argv, shown

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/production_workflow.py'
READ_ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError)
DECISION_KINDS = frozenset({'execution', 'review', 'selection', 'acceptance', 'adoption', 'outcome'})
_ANY_CONTEXT = object()


def active_task_id(root: Path | None) -> str | None:
    if root is None:
        return None
    import work_ledger
    task = work_ledger.read_current(root)
    return task['task_id'] if task is not None else None


def _plan_publication_action(root: Path, task: dict | None, choices: str | None,
                             actions: list[dict]) -> dict | None:
    """Continue the owning plan when its exact ready choices would publish directly.

    Read the bound plan state without inspecting it: plan inspection itself can
    contain this authoring inspection, so calling its public inspection path
    here would recurse. The source path, task ID and unfinished item all have
    to agree before a direct save/prepare action is replaced.
    """
    if task is None or not task.get('production_plan') or choices is None or len(actions) != 1:
        return None
    action = actions[0]
    if (action.get('command') not in {'save', 'prepare'}
            or action.get('requires_author_input') is not False
            or action.get('external_effect') is not False
            or '--draft' in action.get('argv', [])):
        return None
    arguments = action.get('args')
    if not isinstance(arguments, dict) or not isinstance(arguments.get('choices'), str):
        return None
    try:
        root = c._root(root)
        selected_path = c.local(root, choices).relative_to(root).as_posix()
        action_path = c.local(root, arguments['choices']).relative_to(root).as_posix()
        if selected_path != action_path:
            return None
        import production_work_plan
        _, state, _ = production_work_plan._load(root, task['production_plan'])
    except READ_ERRORS:
        return None
    if (state.get('task_id') != task.get('task_id')
            or state.get('status') not in {'active', 'blocked'}
            or not isinstance(state.get('items'), dict)):
        return None
    owned = []
    for name, entry in state.get('items', {}).items():
        if not isinstance(entry, dict):
            continue
        source = entry.get('source') or {}
        if not isinstance(source, dict):
            continue
        source_choices = source.get('choices')
        if not isinstance(source_choices, str):
            continue
        try:
            source_path = c.local(root, source_choices).relative_to(root).as_posix()
        except READ_ERRORS:
            continue
        if (source_path == selected_path and entry.get('run') is None
                and entry.get('phase') in {'source', 'authoring'}
                and entry.get('status') in {'pending', 'needs-input', 'blocked'}):
            owned.append(name)
    if len(owned) != 1:
        return None
    recovery = production_work_plan.publication_recovery(root, task['production_plan'], state,
                                                         choices=selected_path)
    if recovery['next_actions']:
        return recovery['next_actions'][0]
    return production_work_plan.action(root, task['production_plan'], items=owned)


def current_task(root: Path, *, task: dict | None = None, report: dict | None = None,
                 read_run=None, run: str | None = None) -> dict | None:
    """Expose one continuation from the current work and its actual saved state.

    With `run`, the authoring state covers the drafts of that run alone, as
    inspect describes, and `authoring_action` names the view of the whole work task.
    """
    import work_ledger
    from production_diagnostics import from_exception
    try:
        task = work_ledger.read_current(root) if task is None else task
    except READ_ERRORS as exc:
        return {'task_id': None, 'goal': None, 'next': None, 'production_run': None,
                'diagnostics': [from_exception(exc, phase='status', file='work/current.json')]}
    if task is None:
        return None
    authoring = inspect(root, task, read_run=read_run, run=run) if report is None else report
    focus = ('authoring' if authoring['pending'] or not task.get('production_run') else
             'authored' if authoring['saved'] is not None else 'execution')
    result = {'task_id': task.get('task_id'), 'goal': task.get('goal'), 'next': task.get('next'),
              'production_run': task.get('production_run'), 'focus': focus,
              'next_actions': authoring['next_actions'], 'authoring': authoring}
    continuation = work_ledger.plan_action(root, task)
    if continuation is not None:
        result.update(production_plan=task['production_plan'], focus='plan', next_actions=[continuation])
        if run is None:
            try:
                import production_work_plan
                _, state, _ = production_work_plan._load(root, task['production_plan'])
                if state['task_id'] != task['task_id']:
                    raise ValueError('The current work plan belongs to another task.')
                recovery = production_work_plan.publication_recovery(root, task['production_plan'], state,
                                                                    authoring=authoring)
                if recovery['next_actions']:
                    result['next_actions'] = recovery['next_actions']
                if recovery['diagnostics']:
                    result['diagnostics'] = recovery['diagnostics']
            except READ_ERRORS as exc:
                result.setdefault('diagnostics', []).append(from_exception(exc,
                    phase='status', file=task['production_plan']))
    if run is not None:
        result['authoring_action'] = {'command': 'status',
            'argv': python_argv(ROOT / 'scripts/production_workflow.py', 'status', '--root', str(c._root(root))),
            'reason': f'This view inspected the drafts of run {run} alone. status without --run inspects every draft '
                      'of this work task, its readings and its last check.'}
    return result


def _directory(root: Path, task_id: str) -> Path:
    import work_ledger
    return work_ledger.task_path(root, task_id).parent / 'authoring'


def _remember(root: Path, task_id: str | None, kind: str, identity: str, details: dict) -> None:
    """Save the discovery pointer before its producer publishes the artifact."""
    if task_id is None:
        return
    import operation_context
    folder = _directory(root, task_id)
    owner = c.load(folder.parent / 'task.json')
    if owner['task_id'] != task_id:
        raise ValueError('authoring pointer belongs to another work task')
    path = folder / (kind + '-' + c.content_id(identity) + '.json')
    value = {'artifact_type': 'production-authoring-pointer', 'task_id': task_id,
             'kind': kind, 'created_at': operation_context.timestamp(),
             'operation_id': operation_context.current_operation_id(), 'details': details}
    try:
        c.atomic(path, c.encoded(value))
    except FileExistsError:
        old = c.load(path)
        if any(old.get(key) != value[key] for key in ('artifact_type', 'task_id', 'kind', 'details')):
            if kind in {'draft-inputs', 'build-inputs'} and not c.local(root, details['directory'], exists=False).exists():
                c.atomic(path, c.encoded(value), replace=True)
            else:
                raise ValueError('saved authoring pointer differs from its producer: ' + str(path))


def remember_inputs(root: Path, task: dict, kind: str, out_dir: str, *,
                    task_path: str | None, from_run: str | None, choices_path: str | None = None,
                    runtime_arguments: dict | None = None, context_sha256: str | None = None,
                    input_arguments: dict | None = None, publication: dict | None = None,
                    request: str | None = None, source_choices_path: str | None = None,
                    plan_continuation: dict | None = None) -> None:
    if active_task_id(root) != task['task_id']:
        return
    if kind not in {'draft-inputs', 'build-inputs'}:
        raise ValueError('unknown input publication kind')
    c.local(root, out_dir, exists=False)
    details = {'directory': out_dir, 'source_task': task_path, 'source_run': from_run,
               'choices': choices_path, 'runtime_arguments': runtime_arguments}
    if source_choices_path is not None:
        details['source_choices'] = source_choices_path
    if plan_continuation is not None:
        details['plan_continuation'] = plan_continuation
    if context_sha256 is not None:
        details['context_sha256'] = c.sha(context_sha256)
    if publication is not None:
        details['publication'] = publication
    if input_arguments:
        details['input_arguments'] = dict(input_arguments)
    if kind == 'draft-inputs' and request is not None:
        raw = request.encode('utf-8')
        retained = _directory(root, task['task_id']) / ('request-' + c.digest(raw) + '.txt')
        if retained.exists():
            if c.read(retained) != raw:
                raise ValueError('registered current request differs from its captured bytes')
        else:
            c.atomic(retained, raw)
        details.setdefault('input_arguments', {})['request-file'] = retained.relative_to(root).as_posix()
    if kind == 'draft-inputs' and task_path is None and from_run is None:
        details['initial_task'] = task
    _remember(root, task['task_id'], kind, out_dir, details)


def published_draft(root: Path, task: dict, out_dir: str) -> dict | None:
    """Record that a registered draft published its directory.

    A registration without this mark was interrupted before publication and
    is resumed. Once the mark exists, removing the directory withdraws the
    draft from the work task.
    """
    if active_task_id(root) != task['task_id']:
        return
    path = _directory(root, task['task_id']) / ('draft-inputs-' + c.content_id(out_dir) + '.json')
    value = c.load(path)
    value['details'] = {**value['details'], 'directory_published': True}
    c.atomic(path, c.encoded(value), replace=True)
    if value['details'].get('plan_continuation') is not None:
        import production_work_plan
        return production_work_plan.continue_draft(root, value)
    return None


def _withdrawn(root: Path, row: dict) -> bool:
    """Whether the author removed the directory of a published draft."""
    details = row['details']
    return (row['kind'] == 'draft-inputs' and details.get('directory_published') is True
            and not c.local(root, details['directory'], exists=False).exists())


def input_publication(root: Path, task_id: str, task_path: str) -> dict | None:
    """Read the exact registered export boundary without trusting a neighboring report."""
    folder = Path(task_path).parent.as_posix()
    pointer = _directory(root, task_id) / ('build-inputs-' + c.content_id(folder) + '.json')
    pointer = c.local(root, pointer.relative_to(root).as_posix(), exists=False)
    if not pointer.is_file():
        return None
    value = c.load(pointer)
    c.exact(value, {'artifact_type', 'task_id', 'kind', 'created_at', 'operation_id', 'details'},
            'input publication pointer')
    if (value['artifact_type'] != 'production-authoring-pointer' or value['task_id'] != task_id
            or value['kind'] != 'build-inputs' or value['details']['directory'] != folder):
        raise ValueError('input publication differs from its registered owner')
    publication = value['details'].get('publication')
    if publication is None or publication.get('task') != task_path:
        raise ValueError('the input export has no registered complete publication; rebuild from its editable choices')
    return publication


def remember_decision_draft(root: Path, task_id: str, run: str, kind: str, path: str,
                            *, context: dict | None = None) -> None:
    """Remember the producer's target and basis without copying editable answers."""
    from production_binding import studio_file
    if kind not in DECISION_KINDS:
        raise ValueError('unknown decision draft kind')
    path = studio_file(root, path, option='--out', exists=False).relative_to(root).as_posix()
    details = {'run': run, 'path': path}
    if context is not None:
        details['context'] = context
    identity = run + ':' + path + (':' + c.content_id(context) if context is not None else '')
    _remember(root, task_id, kind + '-draft', identity, details)


def decision_drafts(root: Path, task_id: str, *, kind: str | None = None, run: str | None = None,
                    context: object = _ANY_CONTEXT, records: list[dict] | None = None) -> list[dict]:
    """Resolve producer-owned draft locations without reading their unfinished answers."""
    if kind is not None and kind not in DECISION_KINDS:
        raise ValueError('unknown decision draft kind')
    rows = _records(root, task_id, []) if records is None else records
    result = []
    for row in rows:
        decision_kind = row['kind'].removesuffix('-draft')
        if decision_kind not in DECISION_KINDS or (kind is not None and decision_kind != kind):
            continue
        details = row['details']
        c.exact(details, {'run', 'path'} | ({'context'} if 'context' in details else set()),
                'decision draft pointer')
        if run is not None and details['run'] != run:
            continue
        if context is not _ANY_CONTEXT and details.get('context') != context:
            continue
        path = c.local(root, details['path'], exists=False)
        result.append({**details, 'kind': decision_kind, 'available': path.is_file(),
                       'created_at': row['created_at']})
    return result


def decision_file_state(root: Path, path: str, expected: dict, *, required: set[str] = frozenset()) -> str:
    """Inspect ownership fields only; unfinished answers never choose their own target."""
    try:
        value = c.load(c.local(root, path))
    except READ_ERRORS:
        return 'unfinished'
    if not isinstance(value, dict) or not (expected.keys() | required) <= value.keys():
        return 'unfinished'
    return 'current' if all(value[key] == expected[key] for key in expected) else 'other-target'


def _input_registration(root: Path, task_id: str, out_dir: str) -> dict | None:
    path = _directory(root, task_id) / ('draft-inputs-' + c.content_id(out_dir) + '.json')
    if not path.is_file():
        return None
    value = c.load(path)
    c.exact(value, {'artifact_type', 'task_id', 'kind', 'created_at', 'operation_id', 'details'},
            'authoring pointer')
    if (value['artifact_type'] != 'production-authoring-pointer' or value['task_id'] != task_id
            or value['kind'] != 'draft-inputs' or value['details']['directory'] != out_dir):
        raise ValueError('draft registration does not identify this task and input directory')
    c.sha(value['details']['context_sha256'])
    return value


def _input_recovery(root: Path, task_id: str, out_dir: str, code: str,
                    registration: dict | None, *, publication: bool = False) -> dict:
    """Derive a recovery command only from the owning registration, never the failed context."""
    inspect = _action(root, 'inspect-inputs',
        reason='Locate the registered authoring source and continue its owning work task.')
    if registration is None or active_task_id(root) != task_id:
        return inspect
    if publication and c.local(root, out_dir, exists=False).exists():
        # A failure can be reported after the directory was already renamed,
        # or another writer can occupy it. Inspection verifies the saved owner
        # before choosing a continuation; publication recovery creates no branch.
        return inspect
    details = registration['details']
    source = _source_arguments(details, initial_task=details.get('initial_task'))
    if not source:
        return inspect
    if code == 'IDENTITY_SOURCE_UNAVAILABLE' or (
            code == 'IDENTITY_SOURCE_CHANGED' and details.get('source_run')):
        selected = ['--task', details['source_task']] if details.get('source_task') else (
            ['--from-run', details['source_run']] if details.get('source_run') else [])
        return _action(root, 'inspect-inputs', *selected,
            reason='Inspect the owning evidence and resolve its current source before drafting its application again.')
    folder = Path(out_dir)
    stem = (folder.name or 'draft') + '-current'
    destination = folder if not c.local(root, out_dir, exists=False).exists() else folder.parent / stem
    number = 2
    while c.local(root, destination.as_posix(), exists=False).exists():
        destination = folder.parent / (stem + '-' + str(number))
        number += 1
    if details.get('source_task') or details.get('source_run'):
        source += ['--task-id', task_id]
    return _action(root, 'draft-inputs', *source, '--out-dir', destination.as_posix(),
        *_arguments(details.get('runtime_arguments') or {}),
        reason='Create a registered draft from its owning source, then reassess the application and criteria; existing choices remain available.')


def input_context_error(root: Path, task_id: str, out_dir: str, *, code: str,
                        message: str, file: str | None = None,
                        pointer: str | None = 'authoring.task.sources',
                        phase: str = 'authoring-context', registration: dict | None = None,
                        publication: bool = False,
                        **details: Any):
    """Report the failed evidence boundary with an executable source-owned recovery."""
    from production_diagnostics import ProductionError
    try:
        registration = registration or _input_registration(root, task_id, out_dir)
        action = _input_recovery(root, task_id, out_dir, code, registration, publication=publication)
    except READ_ERRORS:
        action = _action(root, 'inspect-inputs',
            reason='Inspect the work task and repair its registered authoring source before continuing.')
    return ProductionError(code, message, phase=phase,
        file=file or (Path(out_dir) / 'context.json').as_posix(), pointer=pointer,
        required_action=action['reason'], task_id=task_id, draft_directory=out_dir,
        next_action=action, next_actions=[action], **details)


def input_publication_error(root: Path, task_id: str, out_dir: str, error: BaseException):
    """Keep the publication failure and continue through its registered input owner."""
    from production_diagnostics import DIAGNOSTIC_FIELDS, ProductionError, from_exception
    original = from_exception(error, phase='publication', file=out_dir)
    recovery = input_context_error(root, task_id, out_dir,
        code=original['code'], message=original['message'], publication=True)
    details = {key: value for key, value in original.items() if key not in DIAGNOSTIC_FIELDS}
    details.update(recovery.diagnostic.details)
    details.update(original_diagnostic=original, repair_action=details['next_action'])
    failure = ProductionError(original['code'], original['message'], phase=original['phase'],
        file=original['file'], pointer=original['pointer'], guidance=original.get('guidance'),
        required_action=original['required_action'] + ' Continue through next_action, which resumes '
            'the registered work or inspects an existing publication.', **details)
    failure.diagnostic.severity = original['severity']
    failure.diagnostic.blocked_checks = original['blocked_checks']
    return failure


def identity_repairable(error) -> bool:
    """A compose can continue acquired content, but cannot restore missing evidence."""
    details = error.diagnostic.details
    if details.get('cause') == 'retained-identity-source-changed':
        return True
    if details.get('cause') != 'retained-identity-source-unresolved':
        return False
    rows = details.get('unresolved') or []
    return bool(rows) and all(row.get('comparison_side') == 'retained_identity_sources'
        and row.get('reason') not in {'retained-source-run-unavailable', 'retained-source-run-revision-mismatch'}
        for row in rows)


def attach_identity_repair(root: Path, choices_path: str, error, *,
                           proposal_choices_path: str | None = None) -> None:
    """Give a retained-source mismatch one executable candidate-owned repair.

    A mutation supplies the immutable proposed candidate. Compilation supplies
    the currently edited choices. In both cases the source is explicit and the
    destination never selects a hidden pending edit.
    """
    if not identity_repairable(error):
        return
    folder = Path(choices_path).parent
    task_id = c.load(c.local(root, choices_path))['authoring']['task']['task_id']
    registration = _input_registration(root, task_id, folder.as_posix()) if task_id else None
    runtime = (_producer_runtime(root, registration) or {}) if registration is not None else {}
    stem = (folder.name or 'draft') + '-compose'
    destination = folder.parent / stem
    number = 2
    while c.local(root, destination.as_posix(), exists=False).exists():
        destination = folder.parent / (stem + '-' + str(number))
        number += 1
    selected = proposal_choices_path or choices_path
    repair = _action(root, 'draft-inputs', '--choices', selected, '--out-dir', destination.as_posix(),
        *_arguments(runtime),
        reason='Create a compose draft from this candidate and its current source selection; '
               'continue the preserved authored content in that new draft.')
    inspect = _action(root, 'inspect-inputs', '--choices', choices_path,
        reason='Inspect the retained source evidence and its owning amend draft.')
    error.diagnostic.required_action = repair['reason']
    context_path = (folder / 'context.json').as_posix()
    context = c.load(c.local(root, context_path))
    evidence_pointer = ('/retained_identity_sources' if 'retained_identity_sources' in context
                        else '/identity_coverage')
    error.diagnostic.details.update(
        draft_operation='amend',
        evidence_owner={'file': context_path, 'pointer': evidence_pointer},
        repair_owner={'file': (destination / 'choices.json').as_posix(), 'operation': 'compose'},
        repair_action=repair, inspect_action=inspect, next_action=repair, next_actions=[repair, inspect])
    import production_work_plan
    continuation = production_work_plan.draft_continuation(root, task_id, choices_path)
    if continuation is not None:
        error.diagnostic.details.update(plan=continuation['plan'],
            plan_continuation=production_work_plan.action(root, continuation['plan'], items=continuation['items']),
            current_owner={'choices': choices_path, 'task_id': task_id})
    if proposal_choices_path is not None:
        error.diagnostic.details['proposed_candidate'] = {'choices': proposal_choices_path}


def require_input_context(root: Path, task_id: str, out_dir: str, raw: bytes, *,
                          required: bool = True) -> dict | None:
    """Check the registered location and exact context independently of identity judgment."""
    try:
        _directory(root, task_id)
    except (ValueError, TypeError) as exc:
        if not required:
            return None
        raise input_context_error(root, task_id, out_dir, code='AUTHORING_DRAFT_UNREGISTERED',
            message='The draft has no registered work-task owner.', pointer='$', cause=str(exc)) from exc
    try:
        registration = _input_registration(root, task_id, out_dir)
    except READ_ERRORS as exc:
        path = _directory(root, task_id) / ('draft-inputs-' + c.content_id(out_dir) + '.json')
        raise input_context_error(root, task_id, out_dir, code='AUTHORING_DRAFT_REGISTRATION_INVALID',
            message='The saved draft registration cannot establish its source context.',
            file=path.relative_to(root).as_posix(), pointer='$', cause=str(exc)) from exc
    if registration is None:
        if not required:
            return None
        raise input_context_error(root, task_id, out_dir, code='AUTHORING_DRAFT_UNREGISTERED',
            message='This input directory is not a registered draft of the work task.', pointer='$')
    if not raw:
        raise input_context_error(root, task_id, out_dir, code='AUTHORING_CONTEXT_MISSING',
            message='The registered draft source context is missing or empty.',
            pointer='$', registration=registration)
    expected = registration['details']['context_sha256']
    actual = c.digest(raw)
    if expected != actual:
        raise input_context_error(root, task_id, out_dir, code='AUTHORING_CONTEXT_MISMATCH',
            message='The draft source context differs from its registered publication.',
            pointer='$', registration=registration, expected_sha256=expected, actual_sha256=actual)
    return registration


def _producer_runtime(root: Path, registration: dict) -> dict | None:
    details = registration['details']
    choices = ((Path(details['directory']) / 'choices.json').as_posix()
               if registration['kind'] == 'draft-inputs' else details.get('choices'))
    registered = details['runtime_arguments']
    if choices is not None:
        from production_work_plan import input_runtime_arguments
        selected = input_runtime_arguments(root, registration['task_id'], choices)
        if selected is not None:
            return selected
    return registered


def registered_runtime_arguments(root: Path, choices_path: str, *, required: bool = True) -> dict | None:
    """Resolve a named draft's producer runtime without loading its catalog."""
    choices = c.load(c.local(root, choices_path))
    task_id = ((choices.get('authoring') or {}).get('task') or {}).get('task_id') or active_task_id(root)
    folder = Path(choices_path).parent
    context = c.local(root, (folder / 'context.json').as_posix(), exists=False)
    registration = require_input_context(root, task_id, folder.as_posix(),
        c.read(context) if context.is_file() else b'', required=required)
    return _producer_runtime(root, registration) if registration is not None else None


def remember_reading(root: Path | None, ledger: Path, snapshot_id: str, snapshot: dict,
                     page_bytes: int) -> None:
    if root is not None:
        import route_reading
        _remember(root, snapshot['task_id'], 'route-reading', snapshot_id,
                  {'ledger': str(ledger.absolute()), 'snapshot': snapshot_id, 'page_bytes': page_bytes,
                   'route': snapshot['manifest']['route'], 'features': snapshot['manifest']['features'],
                   'operation': snapshot['manifest']['operation'],
                   'scope': snapshot['manifest']['scope'], 'source_kind': snapshot['manifest']['source_kind'],
                   'authoring_scope': snapshot['manifest'].get('authoring_scope'),
                   'choices': snapshot.get('choices'),
                   'execution': snapshot['manifest']['execution'], 'model': snapshot['manifest']['model'],
                   'model_file': snapshot['model_file'],
                   'dialect': route_reading.bound_dialect(snapshot['manifest']),
                   'skill_root': snapshot['root'], 'runtime': snapshot['runtime']})


def remember_reading_record(root: Path | None, ledger: Path, path: Path, *,
                            snapshot: str | None = None, task_id: str | None = None) -> None:
    if root is not None:
        _remember(root, task_id or active_task_id(root), 'reading-record', str(path.absolute()),
                  {'ledger': str(ledger.absolute()), 'path': str(path.absolute()), 'snapshot': snapshot})


def _action(root: Path, command: str, *arguments: str, reason: str) -> dict:
    argv = python_argv(SCRIPT, command, '--root', str(c._root(root)), *arguments)
    return {'command': command, 'argv': argv, 'shown': shown(argv), 'reason': reason}


def _arguments(values: dict) -> list[str]:
    result = []
    for name, value in values.items():
        if value is True:
            result.append('--' + name)
        elif value is not None and value is not False:
            for item in value if isinstance(value, list) else [value]:
                result.extend(('--' + name, str(item)))
    return result


def _runtime_basis(values: dict | None) -> dict | None:
    if values is None:
        return None
    result = {}
    for name, value in values.items():
        if name in {'state-file', 'cache-dir', 'managed-root'}:
            value = str(Path(value).resolve())
        elif name in {'pack-root', 'discovery-root'}:
            value = [str(Path(item).resolve()) for item in value]
        result[name] = value
    return result


def _scope(task: dict, *, root: Path, choices: dict | None = None,
           authoring_scope: dict | None = None) -> dict:
    import execution_routes
    import production_reading_scope
    operation = (production_reading_scope.operation(authoring_scope['stage'], task['execution'])
                 if authoring_scope is not None else
                 'author' if task.get('execution') == 'authored' else 'prepare')
    resolved = execution_routes.resolve(task['route'], task['features'], operation=operation,
                                        execution=task['execution'], authoring_scope=authoring_scope)
    if choices is not None:
        target = choices.get('target') or {}
        kind = target.get('kind')
        model, service = None, target.get('service')
        if kind == 'catalog':
            model = target.get('model')
        elif kind == 'acquired' and target.get('model_file'):
            model = c.load(c.local(root, target['model_file'])).get('id')
        elif kind == 'external':
            external = (target.get('model') or {}).get('target') or {}
            model, service = external.get('model_identifier'), external.get('service')
    else:
        target = (task.get('generation') or task.get('upscale')
                  or (task.get('authored') or {}).get('target') or {})
        model, service = target.get('model'), target.get('service')
        if model is None and target.get('model_file'):
            model = c.load(c.local(root, target['model_file'])).get('id')
        if model is None and target.get('production_spec'):
            path = c.local(root, target['production_spec'], exists=False)
            if path.is_file():
                model = c.load(path).get('target_model')
    return {'route': resolved['route'], 'operation': operation, 'execution': task['execution'],
            'features': resolved['features'],
            'documents': resolved['reads'], 'model': model, 'service': service,
            'authoring_scope': authoring_scope}


def _source_arguments(details: dict, *, initial_task: dict | None = None) -> list[str]:
    if details.get('source_choices'):
        return ['--choices', details['source_choices'], *_arguments(details.get('input_arguments') or {})]
    if details['source_task']:
        return ['--task', details['source_task'], *_arguments(details.get('input_arguments') or {})]
    if details['source_run']:
        return ['--from-run', details['source_run'], *_arguments(details.get('input_arguments') or {})]
    if initial_task is None:
        return []
    return ['--route', initial_task['route'], '--artifact', initial_task['artifact'],
            '--execution', initial_task['execution'], '--task-id', initial_task['task_id'],
            *[part for feature in initial_task['features'] for part in ('--feature', feature)],
            *_arguments(details.get('input_arguments') or {})]


def _problem(path: str, exc: BaseException) -> dict:
    return {'code': 'AUTHORING_STATE_UNREADABLE', 'file': path, 'message': str(exc)}


def _run(root: Path, identifier: str, cache: dict | None) -> tuple:
    import production_operations as production_workflow
    if cache is None:
        return production_workflow.read_run(root, identifier)
    if identifier not in cache:
        cache[identifier] = production_workflow.read_run(root, identifier)
    return cache[identifier]


def _records(root: Path, task_id: str, diagnostics: list) -> list[dict]:
    folder = _directory(root, task_id)
    result = []
    for path in sorted(folder.glob('*.json')):
        try:
            value = c.load(c.local(root, path.relative_to(root).as_posix()))
            c.exact(value, {'artifact_type', 'task_id', 'kind', 'created_at', 'operation_id', 'details'},
                    'authoring pointer')
            if value['artifact_type'] != 'production-authoring-pointer' or value['task_id'] != task_id:
                raise ValueError('authoring pointer belongs to another work task')
            if value['kind'] not in ({'draft-inputs', 'build-inputs', 'route-reading', 'reading-record', 'candidate-snapshot'}
                                     | {kind + '-draft' for kind in DECISION_KINDS}):
                raise ValueError('unknown authoring pointer kind')
            c.text(value['created_at'], 'authoring pointer time')
            if not isinstance(value['details'], dict):
                raise ValueError('authoring pointer details must be an object')
            result.append(value)
        except READ_ERRORS as exc:
            diagnostics.append(_problem(path.relative_to(root).as_posix(), exc))
    return sorted(result, key=lambda row: (row['created_at'], row['kind']))


def _input_location(root: Path, row: dict) -> tuple[Path, dict]:
    details = row['details']
    directory = c.local(root, details['directory'], exists=False)
    result = {**details, 'kind': row['kind'], 'operation_id': row['operation_id'],
              'created_at': row['created_at'], 'published': directory.is_dir(),
              'unresolved': [], 'next_actions': []}
    return directory, result


def _input(root: Path, row: dict, *, include_working: bool = True, read_run=None,
           runtime_arguments: dict | None = None, runtime_sources: dict | None = None) -> dict:
    details = row['details']
    directory, result = _input_location(root, row)
    task_path = directory / 'production-task.json'
    report_path = directory / 'input-report.json'
    if row['kind'] == 'build-inputs' and task_path.is_file() and report_path.is_file():
        task = c.load(task_path)
        report = c.load(report_path)
        if task.get('task_id') != row['task_id']:
            raise ValueError('saved production task belongs to another work task')
        result.update(state='built', task=task_path.relative_to(root).as_posix(),
                      report=report_path.relative_to(root).as_posix(),
                      route_scope=_scope(task, root=root), task_sha256=c.content_id(task),
                      assembly_basis={'task': report['derived_from']['task'],
                                      'choices': report['derived_from']['choices'],
                                      'runtime_arguments': _runtime_basis(details['runtime_arguments'])},
                      assessment_required=report.get('assessment_required', []))
        selected = next((action for action in report['next_actions']
                         if action['operation'] in {'prepare', 'retarget', 'save'}), None)
        if selected is None:
            raise ValueError('saved input report has no preparation action')
        arguments = {key: value for key, value in selected['args'].items() if key != 'root'}
        result['next_actions'] = [_action(root, selected['operation'], *_arguments(arguments),
                                          reason=selected.get('reason', 'Prepare the saved built task and its current inputs.'))]
        if selected.get('requires_author_input'):
            result['next_actions'][0]['requires_author_input'] = True
        # The published directory is immutable. Its editable source may have
        # changed since publication, including after this task was prepared.
        # Keep both states visible and resume those choices before offering the
        # older materialized task as the continuation of current authoring.
        choices = c.local(root, details['choices'], exists=False) if details['choices'] else None
        if include_working and choices is not None and choices.is_file():
            working = _authored_input(root, row, read_run=read_run, runtime_arguments=runtime_arguments,
                                      runtime_sources=runtime_sources)
            for name in ('route_scope', 'authoring_scope', 'authoring_stage', 'stage_actions', 'target_knowledge', 'current_input',
                         'fresh_context_action'):
                if name in working:
                    result[name] = working[name]
            source_basis = working.get('assembly_basis')
            choices_changed = (source_basis is None or
                source_basis['choices'] != result['assembly_basis']['choices'])
            task_changed = (working.get('source_available') and source_basis is not None and
                source_basis['task'] != result['assembly_basis']['task'])
            runtime_changed = (source_basis is not None and
                source_basis['runtime_arguments'] != result['assembly_basis']['runtime_arguments'])
            if choices_changed or task_changed or runtime_changed:
                result.update(working_copy=working, unresolved=working['unresolved'],
                              next_actions=working['next_actions'])
                if working.get('route_scope') is not None:
                    result['route_scope'] = working['route_scope']
        return result
    return _authored_input(root, row, read_run=read_run, runtime_arguments=runtime_arguments,
                           runtime_sources=runtime_sources)


def _authored_input(root: Path, row: dict, *, read_run=None, runtime_arguments: dict | None = None,
                    runtime_sources: dict | None = None) -> dict:
    details = row['details']
    directory, result = _input_location(root, row)
    result['runtime_arguments'] = runtime_arguments
    choices = directory / 'choices.json' if row['kind'] == 'draft-inputs' else (
        c.local(root, details['choices'], exists=False) if details['choices'] else None)
    context_path = (choices.parent if choices is not None else directory) / 'context.json'
    try:
        raw = c.read(context_path) if context_path.is_file() else b''
        require_input_context(root, row['task_id'], context_path.parent.relative_to(root).as_posix(),
                              raw, required=row['kind'] == 'draft-inputs')
        context = c.decode(raw) if raw else None
    except READ_ERRORS as exc:
        from production_diagnostics import from_exception
        diagnostic = from_exception(exc, phase='authoring-context',
                                    file=context_path.relative_to(root).as_posix())
        result.update(state='choices' if choices is not None and choices.is_file() else 'unpublished',
            source_available=False, source_diagnostic=diagnostic['message'],
            unresolved=[{**diagnostic, 'field': 'context'}], diagnostics=[diagnostic],
            next_actions=diagnostic.get('next_actions', [_action(root, 'inspect-inputs',
                reason='Resolve the current draft source context before continuing authoring.')]))
        if choices is not None:
            result['choices'] = choices.relative_to(root).as_posix()
        return result
    if context is not None:
        result['context'] = context_path.relative_to(root).as_posix()
    result['source_available'] = True
    try:
        if details['source_task']:
            path = c.local(root, details['source_task'])
            raw = c.read(path)
            task = c.decode(raw)
            task_basis = {'path': details['source_task'], 'sha256': c.digest(raw)}
        elif details['source_run']:
            _, prepared, _, _ = read_run(details['source_run'])
            task = prepared['task']
            task_basis = {'run': details['source_run'], 'input_sha256': prepared['input_sha256']}
        elif context is not None and choices is not None:
            from production_inputs import _choice_source, InputEvidence
            task, task_basis, _, _, _ = _choice_source(
                root, choices.relative_to(root).as_posix(), InputEvidence(root), read_run=read_run)
        elif row['kind'] == 'draft-inputs' and not directory.exists() and details.get('initial_task'):
            task = details['initial_task']
            task_basis = {'initial': True, 'task_id': task['task_id']}
        else:
            raise ValueError('initial authoring needs its saved source context')
    except READ_ERRORS as exc:
        task = context['task_content'] if context is not None else None
        task_basis = context['derived_from']['task'] if context is not None else None
        result.update(source_available=False, source_diagnostic=str(exc))
    if task is not None and task.get('task_id') != row['task_id']:
        if context is None or context.get('task_binding') != {'task_id': row['task_id']}:
            raise ValueError('saved input source belongs to another work task')
        from production_inputs import _bind_task
        task = _bind_task(task, row['task_id'])
    if choices is not None and choices.is_file():
        import production_inputs
        result.update(state='choices', choices=choices.relative_to(root).as_posix())
        result['next_actions'] = [{'command': 'edit-choices', 'path': str(choices),
                                  'reason': 'Continue the editable source files and unresolved choices.'}]
        try:
            view = production_inputs.authoring_view(root, result['choices'],
                task_path=details['source_task'], from_run=details['source_run'], read_run=read_run,
                runtime_arguments=runtime_arguments, runtime_sources=runtime_sources)
            runtime_arguments = view['runtime_arguments']
            result['runtime_arguments'] = runtime_arguments
            selected = view['resolved_choices']
            chosen = view['task']
            result['unresolved'] = view['unresolved']
            result['editable_locations'] = view['source_map']
            result['target_knowledge'] = view.get('target_knowledge')
            if view.get('current_input') is not None:
                result['current_input'] = view['current_input']
            if chosen is not None:
                result['authoring_scope'] = view['authoring_scope']
                result['authoring_stage'] = view['authoring_stage']
                result['stage_actions'] = view['stage_actions']
                result['route_scope'] = _scope(chosen, root=root, choices=selected,
                    authoring_scope=view['authoring_scope'])
                result['fresh_context_action'] = production_inputs._reading_action(
                    root, chosen, selected, runtime_arguments, choices_path=result['choices'],
                    authoring_scope=view['authoring_scope'], fresh_context=True)
                result['fresh_context_action']['reason'] = (
                    'Before continuing this editable stage in a new context, read its complete current contract. Earlier delivery records '
                    'retain provenance and do not establish current knowledge.')
        except READ_ERRORS as exc:
            from production_diagnostics import from_exception
            diagnostic = from_exception(exc, phase='authoring', file=result['choices'],
                                        code='authored-input-unreadable')
            result['unresolved'] = [{**diagnostic, 'field': 'choices', 'path': result['choices']}]
            result['diagnostics'] = [diagnostic]
            if diagnostic.get('next_actions'):
                result['next_actions'] = diagnostic['next_actions']
            return result
        result['assembly_basis'] = {'task': task_basis,
            'choices': view['choices_ref'],
            'runtime_arguments': _runtime_basis(runtime_arguments)}
        stage = result.get('authoring_stage')
        final_input_stage = stage is None or stage['stage'] == 'prepare'
        if final_input_stage and not result['unresolved'] and result['source_available']:
            result['next_actions'] = [production_inputs.continuation_action(root, chosen, result['choices'],
                runtime_arguments, view['source_run'], view['target_identity'])]
        elif final_input_stage and chosen is not None and chosen.get('execution') == 'authored':
            result['next_actions'].append(_action(root, 'save', '--choices', result['choices'], '--draft',
                *_arguments(runtime_arguments or {}),
                reason='Save the unfinished authored revision with these unresolved choices.'))
        current_gaps = stage['unresolved'] if stage is not None else result['unresolved']
        repairs = []
        for item in current_gaps:
            for action in item.get('next_actions', []):
                if action not in repairs and action not in result['next_actions']:
                    repairs.append(action)
        result['next_actions'] = repairs + result['next_actions']
    else:
        result['state'] = 'unpublished'
        if row['kind'] == 'draft-inputs' and not directory.exists() and result['source_available']:
            source = _source_arguments(details, initial_task=task)
            result['next_actions'] = [_action(root, 'draft-inputs', *source,
                '--out-dir', details['directory'], *_arguments(runtime_arguments or {}),
                reason='Resume the unpublished draft using its saved source and unused directory; authored choices remain unanswered.')]
        elif choices is not None:
            result['unresolved'] = [{'field': 'choices', 'code': 'authored-input-missing',
                                     'path': choices.relative_to(root).as_posix()}]
        else:
            result['assessment_required'] = ['Restore the declared authored choices before building inputs.']
    return result


def _reading(root: Path, row: dict, records: list[dict], *,
             runtime_arguments: dict | None = None) -> dict:
    import route_reading
    details = row['details']
    ledger = Path(details['ledger'])
    folder = c.local(ledger.parent, 'reading-snapshots/' +
                     route_reading._hex(details['snapshot'], 64, 'reading snapshot'), exists=False)
    base = {'snapshot': details['snapshot'], 'ledger': details['ledger'], 'created_at': row['created_at'],
            'route': details['route'], 'operation': details['operation'],
            'scope': details.get('scope'), 'source_kind': details.get('source_kind'),
            'authoring_scope': details.get('authoring_scope'), 'choices': details.get('choices'),
            'execution': details['execution'], 'model': details['model'],
            'features': details['features'], 'next_actions': []}
    def restart(reason, *, cursor=None, current_runtime_required=False):
        current_runtime = runtime_arguments
        reading_ledger = details['ledger']
        if details.get('choices'):
            selected = ['--choices', details['choices']]
            reading_ledger = str(route_reading.ledger_candidates(studio=root)[0])
            try:
                owned = registered_runtime_arguments(root, details['choices'], required=False)
                if current_runtime is None and owned is not None:
                    current_runtime = owned
            except READ_ERRORS:
                action = _action(root, 'inspect-inputs', '--choices', details['choices'],
                    reason='Inspect the current editable input and resolve its owning source before reading its selected stage.')
                return {**base, 'state': 'unpublished', 'publication_diagnostic': reason,
                        'next_actions': [action], 'actions': {'restart': action}}
        elif current_runtime_required and current_runtime is None:
            action = _action(root, 'inspect-inputs', reason=(
                'Select the current editable input or an explicit pack runtime before starting a new reading. '
                'The saved pages remain available as reading history.'))
            return {**base, 'state': 'unpublished', 'publication_diagnostic': reason,
                    'next_actions': [action], 'actions': {'restart': action}}
        elif cursor is not None:
            selected = ['--restart', cursor]
        elif details.get('authoring_scope') is not None:
            action = _action(root, 'inspect-inputs', reason=(
                'Locate the current editable choices and read their selected stage. '
                'This unpublished stage reading has no choices location or page to restart.'))
            return {**base, 'state': 'unpublished', 'publication_diagnostic': reason,
                    'next_actions': [action], 'actions': {'restart': action}}
        else:
            selected = [details['route'], '--operation', details['operation'],
                        '--execution', details['execution']]
            for key in ('scope', 'source_kind'):
                if details.get(key) is not None:
                    selected.extend(('--' + key.replace('_', '-'), details[key]))
            for feature in details['features']:
                selected.extend(('--feature', feature))
            if details['model'] is not None:
                selected.extend(('--model-file', details['model_file']) if details['model_file'] is not None
                                else ('--model', details['model']['id']))
                if details['model']['service'] is not None:
                    selected.extend(('--service', details['model']['service']))
            elif details['dialect'] is not None:
                selected.extend(('--dialect', details['dialect']))
        argv = python_argv(ROOT / 'scripts/execution_routes.py', 'read', *selected,
                           '--reading-ledger', reading_ledger,
                           '--root', str(c._root(root)),
                           '--page-bytes', str(details['page_bytes']), '--all', '--fresh-context')
        argv.extend(_arguments(current_runtime or {}))
        action = {'argv': argv, 'command': shown(argv), 'reason': reason}
        return {**base, 'state': 'unpublished', 'publication_diagnostic': reason,
                'next_actions': [action], 'actions': {'restart': action}}
    if not (folder / 'snapshot.json').is_file():
        return restart('The reading attempt has no published snapshot. Start its declared route reading; no receipt or key is reconstructed.')
    snapshot = c.load(folder / 'snapshot.json')
    if c.content_id(snapshot) != details['snapshot'] or snapshot.get('task_id') != row['task_id']:
        raise ValueError('reading snapshot differs from its saved task pointer')
    base['documents'] = snapshot['manifest']['documents']
    coverage = route_reading.snapshot_coverage(folder, snapshot)
    pages = coverage['pages']
    restart_cursor = details['snapshot'] + ':' + pages[-1][0] if pages else None
    total, delivered = coverage['total_bytes'], coverage['delivered_bytes']
    result = {**base,
              'delivered_bytes': delivered, 'remaining_bytes': total - delivered,
              'required_bytes': sum(item['size'] for item in snapshot['required_bodies']),
              'reused_bytes': sum(item['body']['size'] for item in snapshot['reused_bodies']),
              'same_context_required': bool(snapshot['context_keys'] or delivered),
              'source_freshness': 'not-rechecked',
              'next_actions': []}
    saved = [item['details']['path'] for item in records if item['kind'] == 'reading-record'
             and item['details']['snapshot'] == details['snapshot']]
    present = [path for path in saved if Path(path).is_file()]
    if present:
        for path in present:
            record = c.load(Path(path))
            route_reading.validate_record_content(record)
            if not route_reading.same_manifest(record, snapshot['manifest']):
                raise ValueError('saved reading record differs from its snapshot')
            route_reading._find_row(record, [ledger])
        fresh = restart('Deliver the complete current stage when this agent or context has not read it.',
                        cursor=restart_cursor)
        result.update(state='recorded', records=present, fresh_context_action=fresh['next_actions'][0])
        return result
    # A receipt describes delivered material without needing a live catalog.
    # Only continuing an unfinished snapshot interprets its captured runtime.
    def unavailable(reason, *, current_runtime_required=False):
        fresh = restart(reason, cursor=restart_cursor, current_runtime_required=current_runtime_required)
        result.update(state='partial' if delivered < total else 'delivered',
                      continuation_available=False, continuation_diagnostic=reason,
                      actions=fresh['actions'], next_actions=fresh['next_actions'],
                      fresh_context_action=fresh['next_actions'][0])
        return result

    try:
        runtime = route_reading._runtime_context(snapshot['runtime'])
        if runtime is not None:
            result['runtime_arguments'] = _runtime_basis(runtime.options())
    except READ_ERRORS as exc:
        return unavailable(str(exc), current_runtime_required=True)
    if snapshot['root'] != str(ROOT.absolute()):
        return unavailable('The saved pages belong to another Skill installation; read the current selected sources.')
    continuation = folder / 'continuation.json'
    if not continuation.is_file():
        argv = python_argv(ROOT / 'scripts/execution_routes.py', 'read',
            '--snapshot', details['snapshot'], '--reading-ledger', details['ledger'],
            '--root', str(c._root(root)), '--page-bytes', str(details['page_bytes']))
        if snapshot.get('reading_context') is not None:
            argv.extend(('--reading-context', snapshot['reading_context']))
        name = 'index' if pages else 'continue'
        if not pages:
            argv.append('--all')
        action = {'argv': argv, 'command': shown(argv), 'reason': (
            'Inspect the delivered ranges and choose a section.' if pages else
            'Read the selection from its first page in this context.')}
        result.update(state='partial' if delivered < total else 'delivered', mode='index' if pages else 'all',
                      actions={name: action}, next_actions=[action],
                      fresh_context_action=restart(
                          'Read the complete current selection in this context.',
                          cursor=details['snapshot'])['next_actions'][0])
        return result
    selected = c.load(continuation)
    c.exact(selected, {'snapshot', 'page'}, 'selected reading continuation')
    page_id = route_reading._hex(selected['page'], 64, 'reading page')
    page = dict(pages).get(page_id)
    if selected['snapshot'] != details['snapshot'] or page is None:
        raise ValueError('selected reading continuation has no matching delivery page')
    result['cursor'] = details['snapshot'] + ':' + page_id
    try:
        actions = route_reading._reading_actions(result, ledger=ledger, studio=root,
            page_bytes=page.get('page_bytes', details['page_bytes']),
            acquired=(folder, snapshot, page), coverage=coverage)
    except READ_ERRORS as exc:
        return unavailable(str(exc))
    result.update(state='partial' if delivered < total else 'delivered', actions=actions,
                  mode='index' if page.get('index') else 'section' if 'section' in page else 'all')
    result['next_actions'] = [actions['continue'] or actions['all']]
    result['fresh_context_action'] = restart(
        'Read the complete current stage after a context change; saved receipts and pages do not establish retained knowledge.',
        cursor=restart_cursor)['next_actions'][0]
    if delivered == total:
        result['assessment_required'] = ['No saved reading record is available. Replaying the final page is an explicit reading action.']
    return result


def _last_check(root: Path, task_id: str) -> dict | None:
    from operation_context import list_operations
    matching = []
    for row in list_operations(root):
        metadata = row.get('metadata') or {}
        args = metadata.get('arguments') or {}
        if args.get('command') != 'check' or not isinstance(args.get('task'), str):
            continue
        try:
            task = c.load(c.local(root, args['task']))
        except READ_ERRORS:
            continue
        if task.get('task_id') == task_id:
            matching.append(row)
    if not matching:
        return None
    row = max(matching, key=lambda item: item['metadata'].get('created_at', ''))
    return {'task': row['metadata']['arguments']['task'], 'operation_id': row['operation_id'],
            'created_at': row['metadata']['created_at'], 'complete': row['complete'],
            'exit_code': row['exit_code'], 'log_directory': row['path'],
            'freshness': 'not-rechecked',
            'meaning': 'Saved diagnostic result only; current inputs and execution authority are checked by their owning commands.'}


def _source_links(root: Path, task: dict, *, source_run: str | None, read_run) -> list[dict]:
    """Keep each source's authored role and both current and saved locations."""
    directory, dependencies = None, {}
    if source_run is not None:
        directory, prepared, _, _ = read_run(source_run)
        dependencies = {item['path']: item for item in prepared['dependencies'] if item['space'] != 'skill'}
    result = []
    for source in task.get('sources', []):
        entry = dict(source)
        name = source['path']
        if name.startswith('@skill/'):
            path = c.local(ROOT, name[len('@skill/'):], exists=False)
        elif name.startswith('@'):
            path = None
        else:
            path = c.local(root, name, exists=False)
        entry['current_file'] = str(path) if path is not None else None
        entry['current_available'] = path.is_file() if path is not None else None
        saved = dependencies.get(name)
        if saved is not None:
            entry['source_run_file'] = {'path': str(directory / 'objects' / saved['sha256']),
                                        'sha256': saved['sha256'], 'run': source_run}
        result.append(entry)
    return result


def _context(root: Path, task: dict, selected: dict | None, *, read_run) -> dict:
    """Gather the active judgment and its evidence without changing any artifact."""
    import work_ledger
    result = {'work': {key: task.get(key) for key in
                       ('task_id', 'goal', 'steps', 'next', 'notes', 'questions', 'blocked_on', 'production_run')},
              'work_file': str(work_ledger.task_path(root, task['task_id'])),
              'input': None}
    if selected is None:
        return result
    row = selected.get('working_copy', selected)
    current = {'state': row['state'], 'directory': str(root / row['directory']),
               'source_task': str(c.local(root, row['source_task'], exists=False)) if row.get('source_task') else None,
               'source_run': row.get('source_run'),
               'unresolved': row['unresolved'], 'assessment_required': row.get('assessment_required', []),
               'choices_file': str(root / row['choices']) if row.get('choices') else None,
               'published_task': str(root / selected['task']) if selected.get('task') else None,
               'prepared_run': selected.get('prepared_run'),
               'changed_since_build': bool(selected.get('working_copy') or selected.get('changed_since_save')),
               'editable_locations': row.get('editable_locations', {})}
    for name in ('authoring_scope', 'authoring_stage', 'stage_actions', 'fresh_context_action', 'current_input'):
        if name in row:
            current[name] = row[name]
    result['input'] = current
    choices = None
    if row.get('choices'):
        import production_inputs
        try:
            choices = production_inputs.read_choices(c.load(c.local(root, row['choices'])))
            current['choices'] = choices
            import production_input_guide
            current['authoring_guide_action'] = production_input_guide.action(
                root, row['choices'], field='authoring')
        except READ_ERRORS as exc:
            current['choices_diagnostic'] = str(exc)
    source = None
    try:
        if row.get('source_task'):
            source = c.load(c.local(root, row['source_task']))
        elif row.get('source_run'):
            _, prepared, _, _ = read_run(row['source_run'])
            source = prepared['task']
    except READ_ERRORS as exc:
        current['source_diagnostic'] = str(exc)
    if source is None and row.get('context'):
        source = c.load(c.local(root, row['context'])).get('task_content')
    if source is not None:
        if choices is not None:
            import production_inputs
            try:
                if row.get('context'):
                    context = c.load(c.local(root, row['context']))
                    if context.get('task_binding') == {'task_id': task['task_id']}:
                        source = production_inputs._bind_task(source, task['task_id'])
                source = production_inputs._chosen_task(source, choices)
            except READ_ERRORS as exc:
                current['task_diagnostic'] = str(exc)
                source = None
    if source is not None:
        current['task_content'] = source
        try:
            current['sources'] = _source_links(root, source, source_run=row.get('source_run'), read_run=read_run)
        except READ_ERRORS as exc:
            current['sources_diagnostic'] = str(exc)
    current['instruction'] = (
        'The editable source still matches the prepared input. Its future_authoring requirements remain '
        'with the selected input. Explicitly inspect its choices and read the current contract before '
        'continuing authoring; the saved reading establishes no current knowledge.'
        if selected.get('future_authoring') else
        'Continue the selected choices and resolve the named judgments. '
        'Use the source locations to inspect their actual contents. The published task and existing run '
        'retain their exact input; saving or preparation compiles the current editable sources.')
    return result


def _run_draft_directories(read_run, run: str) -> set[str]:
    """The folders of the draft or export whose choices or task prepared `run`."""
    prepared = read_run(run).prepared
    folders = {Path(prepared['task_path']).parent.as_posix()}
    choices = (prepared.get('authoring') or {}).get('choices_ref')
    if choices is not None:
        folders.add(Path(choices['path']).parent.as_posix())
    return folders


def _prepared_input_sources(root: Path, task: dict, records: list[dict], read_run, diagnostics: list,
                            *, of_run, selected_run: str | None) -> tuple[list, dict]:
    """Bind each exact editable source to the runtime its verified producer captured."""
    import production_input_adapters
    import production_store
    from runtime_snapshot import settings_from
    paths = set()
    for row in records:
        if row['kind'] not in {'draft-inputs', 'build-inputs'}:
            continue
        try:
            if _withdrawn(root, row) or not of_run(row):
                continue
            details = row['details']
            path = ((Path(details['directory']) / 'choices.json').as_posix()
                    if row['kind'] == 'draft-inputs' else details['choices'])
            if path is not None:
                paths.add(path)
        except READ_ERRORS:
            # The ordinary input observation reports its own malformed pointer.
            continue
    publications, runtimes = [], {}
    if paths:
        for saved in production_store.runs(root, task_id=task['task_id']):
            identifier = saved['run_id']
            try:
                # Discover the owner before auditing a publication. These
                # unverified fields select a candidate only; every retained
                # reference and runtime still comes from the complete read_run.
                location = (Path(saved['directory']) / 'prepared.json').as_posix()
                candidate = c.load(c.local(root, location))
                if not isinstance(candidate, dict):
                    raise ValueError('saved prepared input must be an object')
                authoring = candidate.get('authoring')
                if authoring is None:
                    continue
                if not isinstance(authoring, dict):
                    raise ValueError('saved authoring input must be an object')
                reference = authoring.get('choices_ref')
                if reference is None:
                    continue
                if not isinstance(reference, dict):
                    raise ValueError('saved choices reference must be an object')
                if reference.get('path') not in paths:
                    continue
                prepared = read_run(identifier).prepared
                reference = (prepared.get('authoring') or {}).get('choices_ref')
                if reference is None or reference['path'] not in paths:
                    continue
                publications.append((identifier, reference))
                snapshot = prepared.get('runtime_snapshot')
                if snapshot is not None:
                    arguments = production_input_adapters.runtime_arguments(settings_from(snapshot['settings']))
                    runtimes.setdefault(c.content_id(reference), []).append((identifier, arguments))
            except READ_ERRORS as exc:
                diagnostics.append(_problem('production/' + identifier, exc))
    selected = {}
    for reference, values in runtimes.items():
        exact = next((arguments for identifier, arguments in values if identifier == selected_run), None)
        unique = {c.content_id(arguments): arguments for _, arguments in values}
        if exact is not None or len(unique) == 1:
            selected[reference] = exact if exact is not None else next(iter(unique.values()))
    return publications, selected


def inspect(root: Path, task: dict | None = None, *, read_run=None, choices: str | None = None,
            run: str | None = None, runtime_arguments: dict | None = None) -> dict:
    """Describe saved work for this ledger task, without producing inputs, keys or permissions.

    With `run`, only its input drafts are inspected: those reopened from it and
    the draft or export whose choices or task prepared it. Decision pointers
    retain complete discovery with an explicit selected-run or task-history
    relation; the summary displays the selected run's pointers first. The other
    input drafts and the work task's last check are left out, so `status --run`
    does not compile every input draft of the work task again.

    With `choices`, acquire that exact editable source. Keep other registered
    input paths available as comparison actions without inspecting their
    content or mixing their diagnostics into the selected branch.

    Without a source selector, the current plan owns its selected inputs. An
    unbound reopened task retains every input registered in its current work
    revision, using the ledger's explicit reopen boundary. Earlier inputs stay
    available for explicit inspection or selection by a new plan.

    An explicit runtime selects the current interpretation of named editable
    choices. Without that source selector, each registered producer keeps its
    own runtime and the invocation supplies only unbound drafts. Observation
    never updates a pointer, input file or saved publication.
    """
    import work_ledger
    root = c._root(root)
    task = work_ledger.read_current(root) if task is None else task
    result = {'state': 'authoring-state', 'task_id': task['task_id'] if task else None,
              'inputs': [], 'readings': [], 'decision_drafts': [], 'last_check': None, 'diagnostics': [],
              'next_actions': [], 'pending': False, 'context': None, 'saved': None,
              'selection_required': False, 'input_options': [],
              'external_effect': False}
    if task is None:
        return result
    try:
        records = _records(root, task['task_id'], result['diagnostics'])
    except READ_ERRORS as exc:
        records = []
        result['diagnostics'].append(_problem('work/tasks/' + task['task_id'] + '/authoring', exc))
    plan_choices = None
    if choices is None and run is None and task.get('production_plan'):
        try:
            import production_work_plan
            _, plan, _ = production_work_plan._load(root, task['production_plan'])
            if plan['task_id'] == task['task_id']:
                plan_choices = {entry['source']['choices'] for entry in plan['items'].values()
                                if entry['source'].get('choices') and entry['status'] != 'complete'}
        except READ_ERRORS as exc:
            result['diagnostics'].append(_problem(task['production_plan'], exc))
    inspected_choices = {choices} if choices is not None else plan_choices

    def input_identity(record):
        details = record['details']
        selected = ((Path(details['directory']) / 'choices.json').as_posix()
            if record['kind'] == 'draft-inputs' else details.get('choices'))
        return ('choices', selected) if selected is not None else ('directory', details['directory'])

    inspected_inputs = (None if inspected_choices is None else
                        {('choices', path) for path in inspected_choices})
    revision_scope = False
    if run is None and inspected_inputs is None and task.get('revisions'):
        from studio_activity import chronological
        boundary = chronological(task['revisions'][-1]['at'])
        if boundary != float('-inf'):
            # Recorded authoring registration and the explicit ledger boundary
            # define this revision. Include every current branch and an earlier
            # editor reused by a new export; filesystem age selects nothing.
            inspected_inputs = {input_identity(record) for record in records
                if record['kind'] in {'draft-inputs', 'build-inputs'}
                and (chronological(record['created_at']) >= boundary
                     or chronological(record['created_at']) == float('-inf'))}
            revision_scope = True
    if inspected_inputs is not None:
        current_records, comparisons = [], []
        for record in records:
            details = record['details']
            identity = input_identity(record) if record['kind'] in {'draft-inputs', 'build-inputs'} else None
            if identity is not None and identity not in inspected_inputs:
                selected = identity[1] if identity[0] == 'choices' else None
                arguments = (['--choices', selected] if selected else
                             ['--task', (Path(details['directory']) / 'production-task.json').as_posix()])
                comparisons.append({'choices': selected, 'directory': details['directory'],
                    'source_run': details.get('source_run'),
                    'reason': ('This retained branch is outside the explicitly selected input.'
                               if choices is not None else
                               'This retained input predates the current work revision.' if revision_scope else
                               'This retained branch is outside the current plan input.'),
                    'action': _action(root, 'inspect-inputs', *arguments,
                        reason='Inspect this retained input explicitly without changing the work or plan selection.')})
            else:
                current_records.append(record)
        records = current_records
        result['comparison_inputs'] = comparisons
    try:
        result['decision_drafts'] = decision_drafts(root, task['task_id'], records=records)
        if run is not None:
            for draft in result['decision_drafts']:
                draft['relation'] = 'selected-run' if draft['run'] == run else 'task-history'
    except READ_ERRORS as exc:
        result['diagnostics'].append(_problem('decision draft locations', exc))
    if read_run is None:
        run_cache = {}
        read_run = lambda identifier: _run(root, identifier, run_cache)
    # Several drafts reopened from one run share that run's observation here.
    from production_inputs import SourceRuns
    if not isinstance(read_run, SourceRuns):
        read_run = SourceRuns(read_run)
    run_folders = None
    if run is not None:
        try:
            run_folders = _run_draft_directories(read_run, run)
        except READ_ERRORS as exc:
            run_folders = set()
            result['diagnostics'].append(_problem('production/' + run, exc))

    def of_run(row: dict) -> bool:
        details = row['details']
        return run_folders is None or details.get('source_run') == run or details['directory'] in run_folders

    publications, runtime_sources = _prepared_input_sources(root, task, records, read_run, result['diagnostics'],
        of_run=of_run, selected_run=run or task.get('production_run'))
    for row in records:
        try:
            if row['kind'] in {'draft-inputs', 'build-inputs'}:
                # A published draft whose directory the author removed is no longer a branch of this work.
                if not _withdrawn(root, row) and of_run(row):
                    selected_runtime = runtime_arguments
                    if choices is None or selected_runtime is None:
                        selected_runtime = _producer_runtime(root, row) or selected_runtime
                    result['inputs'].append(_input(root, row, include_working=True, read_run=read_run,
                        runtime_arguments=selected_runtime, runtime_sources=runtime_sources))
            elif row['kind'] == 'route-reading':
                selected_runtime = runtime_arguments
                reading_choices = row['details'].get('choices')
                if reading_choices is not None and reading_choices != choices:
                    selected_runtime = registered_runtime_arguments(root, reading_choices,
                        required=False) or selected_runtime
                result['readings'].append(_reading(root, row, records, runtime_arguments=selected_runtime))
            elif row['kind'] == 'reading-record' and row['details']['snapshot'] is None:
                import route_reading
                path = Path(row['details']['path'])
                value = c.load(path)
                route_reading.validate_record_content(value)
                route_reading._find_row(value, [Path(row['details']['ledger'])])
                result['readings'].append({'state': 'recorded', 'route': value['route'],
                                           'operation': value['operation'], 'model': value['model'],
                                           'scope': value['scope'], 'source_kind': value['source_kind'],
                                           'authoring_scope': value.get('authoring_scope'),
                                           'execution': value['execution'],
                                           'documents': value['documents'],
                                           'features': value['features'], 'created_at': row['created_at'],
                                           'records': [str(path)], 'remaining_bytes': 0, 'next_actions': []})
        except READ_ERRORS as exc:
            result['diagnostics'].append(_problem(str(row['details']), exc))
    if run is None:
        try:
            result['last_check'] = _last_check(root, task['task_id'])
        except READ_ERRORS as exc:
            result['diagnostics'].append(_problem('logs/operations', exc))
    built = {c.content_id(row['assembly_basis']): row for row in result['inputs'] if row['state'] == 'built'}
    for row in result['inputs']:
        prior = built.get(c.content_id(row.get('assembly_basis')))
        if row['state'] == 'choices' and prior is not None:
            row.update(assembled_task=prior['task'], next_actions=[])
    associated_run = run or task.get('production_run')
    if (run is None and inspected_choices is not None
            and associated_run not in {identifier for identifier, _ in publications}):
        associated_run = None
    if associated_run:
        try:
            loaded = read_run(associated_run)
            _, prepared, _, _ = loaded
            for row in result['inputs']:
                if (row['state'] == 'built' and row['task'] == prepared['task_path']
                        and row['task_sha256'] == c.content_id(prepared['task'])):
                    row['prepared_run'] = associated_run
                    if not row.get('working_copy'):
                        row['next_actions'] = []
        except READ_ERRORS as exc:
            result['diagnostics'].append(_problem('production/' + associated_run, exc))
    branches = {}
    for row in result['inputs']:
        if row.get('assembled_task'):
            continue
        current = row.get('working_copy', row)
        identity = ('choices', current['choices']) if current.get('choices') else ('directory', row['directory'])
        previous = branches.get(identity)
        # Several immutable exports of the same editor are one editable
        # branch. Prefer that editor's own pointer, then its latest export.
        priority = (row['kind'] == 'draft-inputs', row['created_at'])
        if previous is None or priority > (previous['kind'] == 'draft-inputs', previous['created_at']):
            branches[identity] = row
    candidates = list(branches.values())
    # The same acquired publications supply runtime scope and saved-source
    # associations, including preparations of another editable branch.
    for row in candidates:
        current = row.get('working_copy', row)
        source = (current.get('assembly_basis') or {}).get('choices')
        related = [(identifier, ref) for identifier, ref in publications
                   if source is not None and source['path'] == ref['path']
                   and (run is None or identifier == run)]
        if related:
            prior, reference = next((item for item in related if item[0] == associated_run), related[-1])
            row['prepared_run'] = prior
            row['changed_since_save'] = source != reference
        matches = [identifier for identifier, ref in related if source == ref]
        guidance_only = bool(current['unresolved']) and all(
            item.get('code') == 'TARGET_GUIDANCE_REQUIRED' for item in current['unresolved'])
        if matches and (not current['unresolved'] or (choices is None and guidance_only)):
            row['prepared_runs'] = matches
            if row.get('prepared_run') not in matches:
                row['prepared_run'] = matches[-1]
            row['changed_since_save'] = False
            if not row.get('working_copy') and not current['unresolved']:
                row['next_actions'] = []
        if (choices is None and row.get('prepared_run') and row.get('changed_since_save') is False
                and row.get('source_available') is True and not row.get('working_copy')
                and not row.get('diagnostics') and guidance_only):
            # The exact choices reference includes every authored file. Later
            # guidance requirements apply to editing this source, not to the
            # sealed input it already produced. Keep that evidence intact and
            # do not substitute a fresh reading or weaken an effect boundary.
            row['future_authoring'] = {
                'reason': 'The editable source exactly matches the prepared input. These current reading '
                    'requirements apply before further authoring, not to the saved result. Explicitly '
                    'inspect the choices to resume them; saved delivery records establish no current knowledge.',
                **{name: row.pop(name) for name in ('unresolved', 'authoring_scope', 'authoring_stage',
                    'stage_actions', 'fresh_context_action', 'next_actions') if name in row}}
            row.update(unresolved=[], next_actions=[])
    def pending(row):
        return bool(not row.get('prepared_run') or row.get('working_copy')
                    or row.get('changed_since_save') or row['unresolved'])
    pending_inputs = [row for row in candidates if pending(row) and (plan_choices is None
        or row.get('working_copy', row).get('choices') in plan_choices)]
    if choices is not None:
        selected = [row for row in candidates if row.get('working_copy', row).get('choices') == choices]
        if len(selected) != 1:
            raise ValueError('select one registered editable choices path shown by inspect-inputs')
        selected_input = selected[0]
    elif len(pending_inputs) == 1:
        selected_input = pending_inputs[0]
    elif len(pending_inputs) > 1:
        selected_input = None
        result['selection_required'] = True
        for row in pending_inputs:
            current = row.get('working_copy', row)
            path = current.get('choices')
            if path is not None:
                selected_runtime = (current.get('assembly_basis') or {}).get('runtime_arguments')
                if selected_runtime is None:
                    selected_runtime = row['runtime_arguments'] or runtime_arguments
                action = _action(root, 'inspect-inputs', '--choices', path,
                    *_arguments(selected_runtime or {}),
                    reason='Continue this explicitly selected editable branch.')
            else:
                action = next(iter(current['next_actions']), _action(root, 'inspect-inputs',
                    reason='Inspect this unfinished input publication.'))
            result['input_options'].append({'choices': path, 'directory': row['directory'],
                'source_run': row.get('source_run'), 'unresolved': current['unresolved'], 'action': action,
                **{name: current[name] for name in ('authoring_stage', 'fresh_context_action') if name in current}})
            result['next_actions'].append(action)
    else:
        available = [row for row in candidates if plan_choices is None
                     or row.get('working_copy', row).get('choices') in plan_choices]
        selected_input = next((row for row in available if row.get('prepared_run') == task.get('production_run')), None)
        if selected_input is None and len(available) == 1:
            selected_input = available[0]
    selected_source = (selected_input or {}).get('working_copy', selected_input or {})
    saved_run = run or (selected_input or {}).get('prepared_run')
    if (saved_run is None and selected_input is None and inspected_inputs is None
            and not result['selection_required']):
        saved_run = task.get('production_run')
    if saved_run is not None:
        try:
            loaded = read_run(saved_run)
            if loaded.prepared['task']['execution'] == 'authored':
                import production_authored
                saved = production_authored.status(root, loaded)
                result['saved'] = {'run': saved['run'], 'task_id': saved['task_id'],
                    'task_disposition': saved['task_disposition'],
                    'authored': saved['authored'], 'next_action': saved['next_action']}
                if (saved['task_disposition'] == 'completed'
                        and task.get('work_state') in {'active', 'suspended'}):
                    result['saved']['next_action'] = {'command': 'finish',
                        'argv': python_argv(ROOT / 'scripts/work_ledger.py', 'finish',
                            '--studio', str(root), '--run', saved['run']),
                        'reason': 'The authored revision is complete; close its owning work task after resolving its open author questions.'}
        except READ_ERRORS as exc:
            result['diagnostics'].append(_problem('production/' + saved_run, exc))
    scope = selected_source.get('route_scope')
    selected_runtime = (selected_source.get('assembly_basis') or {}).get('runtime_arguments')
    from production_input_adapters import runtime_settings
    resolved_runtime = runtime_settings(selected_runtime) if selected_runtime is not None else None

    def same_runtime(row):
        recorded = row.get('runtime_arguments')
        return resolved_runtime is None or recorded is None or runtime_settings(recorded) == resolved_runtime

    applicable = [row for row in result['readings']
                  if scope is None or (row['route'] == scope['route'] and set(scope['features']) <= set(row['features'])
                     and row['operation'] == scope['operation']
                     and row.get('authoring_scope') == scope.get('authoring_scope')
                     and row['execution'] == scope['execution']
                     and (not row.get('choices') or row['choices'] == selected_source.get('choices'))
                     and same_runtime(row)
                     and all(item in row.get('documents', []) for item in scope['documents'])
                     and (not row['model'] or (row['model']['id'] == scope['model']
                          and (row['model']['service'] is None or row['model']['service'] == scope['service']))))]
    # Repair a selected editor whose route cannot be determined before choosing
    # its reading. The latest task reading is only a continuation for unbound work.
    selected_reading = (None if result['selection_required']
                        or (scope is None and (selected_source or inspected_inputs is not None))
                        else max(applicable, key=lambda row: row['created_at'], default=None))
    future_reading = bool(selected_source.get('future_authoring'))
    for name in ('authoring_scope', 'authoring_stage', 'stage_actions', 'fresh_context_action', 'current_input'):
        if name in selected_source:
            result[name] = selected_source[name]
    result['pending'] = result['selection_required'] or bool(selected_input and pending(selected_input))
    for row in result['inputs']:
        row['current'] = row is selected_input
        if row['current']:
            result['next_actions'].extend(row['next_actions'])
    for row in result['readings']:
        row['current'] = row is selected_reading
        row['applicability'] = ('future-authoring' if row['current'] and future_reading else
                                'current-task-route' if row['current'] and scope else
                                'latest-reading' if row['current'] else 'historical')
        if row['current']:
            if not future_reading:
                result['next_actions'] = row['next_actions'] + result['next_actions']
            if result.get('fresh_context_action') is not None:
                # The selected editor owns the present stage. Its action
                # reacquires that stage without inheriting a receipt as knowledge.
                row['fresh_context_action'] = result['fresh_context_action']
    if selected_reading and selected_reading['next_actions'] and not future_reading:
        result['pending'] = True
    if result['saved'] is not None:
        result['saved']['working_changes'] = bool(selected_input and
            (selected_input.get('working_copy') or selected_input.get('changed_since_save')))
        if not result['pending'] and not result['next_actions'] and result['saved']['next_action']:
            action = dict(result['saved']['next_action'])
            if action.get('argv'):
                action['shown'] = shown(action['argv'])
            result['next_actions'] = [action]
    continuation = _plan_publication_action(root, task,
        selected_source.get('choices'), result['next_actions'])
    if continuation is not None:
        result['next_actions'] = [continuation]
    try:
        result['context'] = _context(root, task, selected_input, read_run=read_run)
    except READ_ERRORS as exc:
        result['diagnostics'].append(_problem('current authoring context', exc))
    return result


def session_lines(root: Path, task: dict, *, report: dict | None = None, read_run=None) -> list[str]:
    report = inspect(root, task, read_run=read_run) if report is None else report
    if report.get('view') == 'summary':
        # This text formatter needs saved delivery obligations and log owners
        # that the JSON projection deliberately keeps at its exact full owner.
        # Read that acquired snapshot without repeating inspection or checks.
        if 'complete_report' in report:
            report = report['complete_report']
        else:
            raw = c.read(c.local(root, report['full_report']))
            if c.digest(raw) != report['full_report_sha256']:
                raise ValueError('The saved authoring report changed; inspect the current authoring state again.')
            report = c.decode(raw)
    lines = []
    stage = report.get('authoring_stage')
    if stage is not None and report['pending']:
        lines.append('Current authoring stage: ' + stage['stage'] + '. ' + stage['purpose'])
        if stage['pending']:
            lines.append('Final-input fields retained for later stages: ' + str(len(stage['pending'])) + '.')
        fresh = report.get('fresh_context_action')
        if fresh is not None:
            lines.append('Read the current stage in a new context: ' + shown(fresh['argv']))
    if report.get('selection_required'):
        lines.append('Several editable branches are pending. Select the intended branch before continuing:')
        for option in report['input_options']:
            lines.append((option['choices'] or option['directory']) + ': ' + option['action']['shown'])
    for saved in (item for item in report['inputs'] if item['current']):
        row = saved.get('working_copy', saved)
        if saved.get('working_copy'):
            lines.append('The editable input source has changed since ' + str(root / saved['task']) +
                         '. Continue these choices before preparing their next version.')
        if row['state'] == 'built':
            lines.append('Saved production task: ' + str(root / row['task']) +
                         '; input report: ' + str(root / row['report']))
        elif row.get('choices'):
            current_gaps = (row.get('authoring_stage') or {}).get('unresolved', row['unresolved'])
            unanswered = ', '.join(item['field'] for item in current_gaps) or 'current application judgments'
            lines.append('Saved input choices: ' + str(root / row['choices']) + '; review: ' + unanswered)
        else:
            lines.append('Input publication is unfinished: ' + str(root / row['directory']))
        for action in row['next_actions']:
            if action.get('shown'):
                lines.append('Continue authoring: ' + action['shown'])
    for row in (item for item in report['readings'] if item['current']):
        if row.get('applicability') == 'future-authoring':
            lines.append('Current reading requirements apply before further authoring; the existing prepared input is unchanged.')
            continue
        if row['state'] == 'recorded':
            lines.extend('Saved source delivery: ' + path for path in row['records'])
            if row.get('fresh_context_action') and report.get('fresh_context_action') is None:
                lines.append('Read the complete contract for a new context: ' + shown(row['fresh_context_action']['argv']))
        elif row['next_actions']:
            if row['state'] == 'unpublished':
                lines.append('Saved reading attempt: ' + row['snapshot'] + '; ' + row['publication_diagnostic'])
            fresh = row.get('fresh_context_action') or row['next_actions'][0]
            if fresh != report.get('fresh_context_action') or not report['pending']:
                lines.append('Read the current route in a new context: ' + shown(fresh['argv']))
    if stage is not None and report['pending'] and stage['stage'] != 'prepare':
        from production_reading_scope import STAGES
        next_stage = STAGES[STAGES.index(stage['stage']) + 1]
        action = next((item for item in report.get('stage_actions', []) if item['stage'] == next_stage), None)
        if action is not None:
            lines.append('After completing this stage: ' + shown(action['argv']))
    if report['saved'] is not None:
        saved = report['saved']
        revision = saved['authored']
        lines.append('Saved authored revision: ' + saved['run'] + '; state: ' + revision['state'] +
                     '; artifact: ' + revision['artifact'])
        if revision['missing']:
            lines.append('Requested results still pending: ' + ', '.join(revision['missing']))
        if not report['pending']:
            for action in report['next_actions']:
                if action.get('argv'):
                    lines.append('Continue saved work: ' + shown(action['argv']))
    if report['last_check']:
        check = report['last_check']
        lines.append('Last check of ' + str(root / check['task']) + ': exit code ' +
                     str(check['exit_code']) + '; logs: ' + check['log_directory'] + '; current inputs not rechecked.')
    for diagnostic in report['diagnostics']:
        lines.append('Saved authoring state needs inspection: ' + diagnostic['file'] + ': ' + diagnostic['message'])
    if lines:
        lines.append('Inspect saved inputs: ' + _action(root, 'inspect-inputs', reason='Read saved authoring state.')['shown'])
    return lines
