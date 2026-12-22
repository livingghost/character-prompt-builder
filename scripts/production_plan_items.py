"""Add a new editable item to an open plan without changing earlier work."""
from __future__ import annotations

import copy
from pathlib import Path, PureWindowsPath

import execution_contract as c
import read_context
import work_ledger


def require_name(name: str, names) -> None:
    """Item names also own distinct directories on case-insensitive hosts."""
    if (not isinstance(name, str) or not name or not all(ch.isalnum() or ch in '-_' for ch in name)
            or PureWindowsPath(name).is_reserved()
            or any(name.casefold() == other.casefold() for other in names)):
        raise ValueError('Choose a distinct item name using letters, numbers, hyphens or underscores. '
                         'Avoid reserved device names and names differing only by case.')


def definition(state: dict, original: dict) -> dict:
    """Resolve additions from the same publication as their editable state."""
    names = {item['name'] for item in original['items']}
    extra = state.get('added_items', [])
    if 'added_items' in state or 'added_items_sha256' in state:
        if not isinstance(extra, list) or not extra or c.content_id(extra) != state.get('added_items_sha256'):
            raise ValueError('The added item declarations changed. Inspect the saved plan and its exact requests.')
    for spec in extra:
        name = spec['name']
        require_name(name, names)
        names.add(name)
    if names != set(state['items']):
        raise ValueError('The saved item declarations and work entries differ. Inspect this plan before continuing.')
    return {**original, 'items': original['items'] + extra} if extra else original


def require_owner(root: Path, file: Path, state: dict) -> None:
    """Check the current binding again inside the publication transaction."""
    task = work_ledger.read_current(root)
    if (not task or task['task_id'] != state['task_id']
            or task.get('production_plan') != file.relative_to(root).as_posix()
            or task.get('plan_completion') or state['status'] == 'complete'
            or any(row['event'] == 'finished' and row['task_id'] == task['task_id']
                   for row in work_ledger.read_ledger(root))):
        raise ValueError('Add items only to the active task and its unfinished plan. '
                         'Resume the owning task for suspended work. Open a new plan for a finished result.')


@read_context.operation
def add(root: Path, path: str | None, name: str, request: dict) -> dict:
    """Append one independent request. Existing sources and authority stay with their owners."""
    import production_work_plan as plans
    root = c._root(root)
    path = path or plans._current_path(root)
    if not path:
        raise ValueError('Open a work plan before using --add-item.')
    if (not isinstance(request, dict) or set(request) != {'source', 'result'}
            or not isinstance(request['source'], dict) or 'request' not in request['source']):
        raise ValueError('Use --add-item NAME with --request-file and --scope for this plan. '
                         'Use --from-run to branch from retained work. The current task keeps its goal.')
    spec, = plans._request_shape({'items': [{'name': name, **request}]})
    update = plans._PlanUpdate(root, path)
    state, current = update.state, update.definition
    require_owner(root, update.file, state)
    if (state['status'] in {'active', 'blocked'}
            and all(entry['status'] == 'complete' for entry in state['items'].values())):
        raise ValueError('All items are complete. Run advance --file ' + path
                         + ' to reconcile this task before opening a new plan.')
    original = next((item for item in current['items'] if item['name'] == name), None)
    if original is not None:
        if original != spec:
            raise ValueError('This name already selects a different request. Choose a new item name '
                             'or continue the existing item with advance --item.')
        return plans._project(root, path, state, current, items=(name,))
    require_name(name, state['items'])
    if (update.file.parent / name).exists():
        raise ValueError('The item directory already exists. Choose another name to preserve its files.')
    destination = spec['result'].get('path')
    if destination and any(PureWindowsPath(destination) == PureWindowsPath(item['result'].get('path', ''))
                           for item in current['items']):
        raise ValueError('Choose a distinct delivery path for each item.')
    plans._result_applicability(root, [spec])
    if state['status'] in {'work-required', 'verification-required'}:
        # The earlier finding describes the prior set. The ledger retains
        # completed steps and open questions. Verify the expanded set anew.
        state.setdefault('prior_checks', []).append({
            'items': list(state['items']), 'status': state['status'],
            'verification': state.get('verification'),
            'remaining_work': state.pop('remaining_work', None),
            'work_input': state.pop('work_input', None)})
        state.update(status='active', verification=None)
    state.setdefault('added_items', []).append(spec)
    state['added_items_sha256'] = c.content_id(state['added_items'])
    state['items'][name] = {'source': copy.deepcopy(spec['source']), 'run': None, 'candidate': None,
                            'phase': 'source', 'status': 'pending', 'answers': {}, 'evidence': {}}
    state.pop('continuation_observation', None)
    update.save(extend=True)
    return plans._project(root, path, state, {**current, 'items': current['items'] + [spec]}, items=(name,))
