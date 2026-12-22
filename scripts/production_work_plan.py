"""Continue a commissioned result through its existing production owners.

A plan retains the selected source and destination. Answers contain only the
judgment currently needed. The runtime binds, records and recovers its effects.
"""
from __future__ import annotations

import copy
from pathlib import Path

import execution_contract as c
import read_context
from operation_context import stage as timed_stage
from work_ledger import task_update
from production_diagnostics import ProductionError, from_exception

TYPE = 'production-work-plan'
SCOPES = ('save', 'prepared-input', 'delivery-only', 'studio-slot', 'sheet', 'catalog', 'withdraw')
SCRIPT = Path(__file__).with_name('production_workflow.py')
_NO_ANSWER = object()


def add_request_arguments(parser) -> None:
    """Select an ordinary single result without a handwritten JSON envelope."""
    from reference_contract import INTENDED_INFLUENCES
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--run', help='Retained Production run to use; this selects no candidate or approval.')
    source.add_argument('--choices', help='Studio-relative editable input choices for the requested result.')
    source.add_argument('--request-file', help='Studio-relative UTF-8 commission for new or revised work.')
    source.add_argument('--batch', help='Studio-relative saved sheet batch to continue through its intended result.')
    parser.add_argument('--scope', choices=SCOPES,
                        help='Commissioned result; required with a source option. save retains authored text; '
                             'prepared-input stops before image execution; delivery-only completes a reviewed '
                             'image result; studio-slot accepts it into a slot; sheet/catalog adds canonical use; '
                             'withdraw records canonical withdrawal.')
    parser.add_argument('--candidate', help='Explicit candidate of --run. Omit to compare all returned candidates. '
                        'Each needs a review assessing every hard criterion. Advisory checks may remain unassessed.')
    parser.add_argument('--influence', choices=INTENDED_INFLUENCES,
                        help='Intended canonical influence; required for sheet or catalog scope.')
    parser.add_argument('--goal', help='Actual goal when opening a new task for retained work.')
    parser.add_argument('--route', help='Route for --request-file; required unless --from-run supplies it.')
    parser.add_argument('--execution', choices=('authored', 'dispatcher', 'external'),
                        help='Execution kind for --request-file; use external for an available host image tool. '
                             'Defaults to authored or the retained source.')
    parser.add_argument('--from-run', help='Retained input to revise under --request-file.')
    image = parser.add_mutually_exclusive_group()
    image.add_argument('--source-image', help='Local image for a requested upscale operation.')
    image.add_argument('--source-run', help='Run whose explicitly selected image supplies a requested upscale operation.')
    parser.add_argument('--source-candidate', help='Explicit captured candidate of --source-run; omission uses its current selection.')
    parser.add_argument('--scale', type=float, help='Requested upscale factor; selected-model contracts validate it.')
    parser.add_argument('--purpose', help='Authored purpose of the requested upscale operation.')
    parser.add_argument('--operation', choices=('compose', 'amend'),
                        help='Authoring operation for --request-file; otherwise derived from the selected source.')
    from production_cli_arguments import add_change_scope_arguments
    add_change_scope_arguments(parser)
    parser.add_argument('--model', help='Catalog model ID for --request-file; omission preserves a retained target. '
                        'For an unlisted host, omit this selector and complete target.kind external in its choices.')
    parser.add_argument('--service', help='Selected service for --request-file; omission preserves a retained target.')
    parser.add_argument('--feature', action='append', default=[],
                        help='Applicable knowledge feature for --request-file; repeat for independent features. '
                             'Route names belong in --route; names are checked before new work is opened.')
    parser.add_argument('--registration-file', help='Studio-relative registration record for catalog scope.')
    parser.add_argument('--pack-dir', help='Actual destination pack directory for catalog scope.')
    parser.add_argument('--delivery-path', help='Studio-relative local delivery destination for save scope, when requested.')


def request_from_arguments(root: Path, args) -> dict | None:
    """Derive syntax only; source meaning, use and authority remain authored."""
    source_names = {'run': 'run', 'choices': 'choices', 'request_file': 'request', 'batch': 'batch'}
    source_values = {name: getattr(args, name, None) for name in source_names}
    source_options = {name: value for name, value in source_values.items() if value is not None}
    request_names = ('route', 'execution', 'from_run', 'operation', 'model', 'service',
                     'source_image', 'source_run', 'source_candidate', 'scale', 'purpose')
    from production_cli_arguments import change_scope_from_arguments
    change_scope = change_scope_from_arguments(args)
    result_names = {'influence': 'influence', 'registration_file': 'registration_file',
                    'pack_dir': 'pack_dir', 'delivery_path': 'path'}
    selected_options = source_options or any(getattr(args, name, None) is not None
        for name in (*request_names, *result_names, 'scope', 'candidate', 'goal')) or args.feature or change_scope is not None
    if not selected_options:
        return None
    if args.file is not None and getattr(args, 'add_item', None) is None:
        raise ValueError('Use --file for a saved plan or multi-item request, or select one source and --scope directly.')
    if len(source_options) != 1 or args.scope is None:
        raise ValueError('Select one of --run, --choices, --request-file or --batch together with --scope.')
    source = {source_names[name]: value for name, value in source_options.items()}
    if 'request' not in source and (any(getattr(args, name, None) is not None for name in request_names)
                                    or args.feature or change_scope is not None):
        raise ValueError('Route, execution, authoring operation, target, features and change scope apply to --request-file.')
    if args.candidate is not None:
        if 'run' not in source:
            raise ValueError('--candidate selects a result of --run.')
        source['candidate'] = args.candidate
    if 'request' in source:
        source.update({name: getattr(args, name) for name in request_names if getattr(args, name, None) is not None})
        if args.feature:
            source['features'] = list(dict.fromkeys(args.feature))
        if change_scope is not None:
            source['change_scope'] = change_scope
    result = {'scope': args.scope,
              **{field: getattr(args, name) for name, field in result_names.items() if getattr(args, name) is not None}}
    from production_binding import studio_file
    for owner, names in ((source, ('choices', 'request', 'batch')), (result, ('registration_file', 'path'))):
        for name in names:
            if name in owner:
                path = studio_file(root, owner[name], option='--' + name.replace('_', '-'), exists=name != 'path')
                owner[name] = path.resolve().relative_to(root.resolve()).as_posix()
    request = {'source': source, 'result': result}
    if args.goal is not None:
        request['goal'] = args.goal
    _request_shape(request)
    return request


def action(root: Path, path: str, *, command: str = 'advance', reason: str = '',
           items=(), jobs: int = 1) -> dict:
    from cli_invocation import python_argv
    options = [part for name in items or () for part in ('--item', name)]
    if jobs > 1 and command == 'advance':
        options.extend(('--jobs', str(jobs)))
    return {'command': command, 'argv': python_argv(SCRIPT, command, '--root', str(root), '--file', path, *options),
            'reason': reason or 'Continue this saved plan from its current evidence and completed answers.'}


def publication_recovery(root: Path, path: str, state: dict, *, authoring: dict | None = None,
                         choices: str | None = None) -> dict:
    """Expose owned failed compilations without rechecking or publishing inputs.

    Status already acquires the editable sources. Only an exact retained
    choices reference may contribute its old findings to that current view;
    changed inputs keep a check action, not obsolete failure assertions.
    """
    from cli_invocation import python_argv
    references = {}
    if authoring is not None:
        for row in authoring.get('inputs', []):
            current = row.get('working_copy') or row
            reference = (current.get('assembly_basis') or {}).get('choices')
            if isinstance(reference, dict):
                references[reference['path']] = reference
    result = {'diagnostics': [], 'next_actions': []}
    for name, entry in state.get('items', {}).items():
        selected = (entry.get('source') or {}).get('choices')
        current = entry.get('current') or {}
        compilation = current.get('compilation') or {}
        if (entry.get('status') != 'blocked' or entry.get('run') is not None
                or not selected or (choices is not None and choices != selected)
                or compilation.get('publishable') is not False
                or (current.get('choices') is not None and current['choices'] != selected)):
            continue
        check = {'command': 'check',
            'argv': python_argv(SCRIPT, 'check', '--root', str(root), '--choices', selected),
            'external_effect': False, 'requires_author_input': False,
            'reason': 'Check the current input for ' + name + ' without publishing. '
                      'Resolve its reported source fields, then advance the same saved plan.'}
        result['next_actions'].append(check)
        acquired = compilation.get('authoring') or {}
        previous = acquired.get('choices_ref') or (acquired.get('derived_from') or {}).get('choices')
        if authoring is not None and (previous is None or references.get(selected) != previous):
            continue
        pointer = '/items/' + name.replace('~', '~0').replace('/', '~1') + '/current/compilation/diagnostics/'
        for number, value in enumerate(compilation.get('diagnostics', [])):
            if value.get('severity', 'error') != 'error':
                continue
            result['diagnostics'].append({**copy.deepcopy(value), 'item': name, 'choices': selected,
                'plan': path, 'full_report': path + '#' + pointer + str(number),
                'observation': 'Last failed preparation for this selected input. This display does not '
                    'revalidate packs, external state or authority; check reevaluates current sources.',
                'check_action': copy.deepcopy(check)})
    return result


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _save(path: Path, value: dict) -> None:
    c.atomic(path, c.encoded(value), replace=path.exists())


class _PlanChanged(ProductionError):
    def __init__(self, root: Path, file: Path, *, items=()):
        path = _relative(root, file)
        super().__init__('INPUT_CONSISTENCY_ERROR',
            'Another update changed this plan. Its saved decisions are retained.',
            phase='work-plan', file=path, next_action=action(root, path, command='plan', items=items),
            required_action='Inspect the current plan and its pending decision before continuing. '
                'Keep any published results and do not repeat a submission.')


def _selection(state: dict, items) -> tuple[str, ...]:
    if not items:
        return ()
    names = tuple(dict.fromkeys(items))
    missing = [name for name in names if name not in state['items']]
    if missing:
        raise ValueError('Unknown plan item: ' + ', '.join(missing) + '. Select from: '
                         + ', '.join(state['items']) + '.')
    return names


class _PlanUpdate:
    """Compare the acquired revision inside each short Studio write transaction."""

    def __init__(self, root: Path, path: str, *, items=None):
        self.root = root
        self.file, self.state, self.definition = _load(root, path)
        self.expected = c.content_id(self.state)
        self.focus(items)

    def focus(self, items) -> None:
        """Bind the item owners before editing a revision, including direct preparation."""
        self.items = _selection(self.state, items)
        self.protected = set(self.items)
        for spec in self.definition['items']:
            if spec['name'] in self.items:
                self.protected.update(spec['after'])
        self.base = self._owned(self.state) if self.items else None

    def _owned(self, plan: dict) -> str:
        # A change to a dependency, a shared answer or the plan itself is a conflict.
        shared = {k: v for k, v in plan.items() if k not in {'items', 'continuation_observation', 'status'}}
        shared['items'] = {k: v if k in self.protected else None for k, v in plan['items'].items()}
        return c.content_id(shared)

    def _include_siblings(self, saved: dict) -> None:
        if (not self.items or saved['status'] not in {'active', 'blocked'}
                or self.state['status'] not in {'active', 'blocked'} or self._owned(saved) != self.base):
            raise _PlanChanged(self.root, self.file, items=self.items)
        for name, entry in saved['items'].items():
            if name not in self.protected:
                self.state['items'][name] = entry
        blocked = any(item['status'] == 'blocked' for item in self.state['items'].values())
        self.state['status'] = 'blocked' if blocked else 'active'

    def check(self) -> None:
        saved = c.load(self.file)
        if c.content_id(saved) != self.expected:
            self._include_siblings(saved)

    def save(self, *, extend=False) -> None:
        raw = c.encoded(self.state)
        version = c.digest(raw)
        with task_update(self.root) as db:
            if extend:
                import production_plan_items
                production_plan_items.require_owner(self.root, self.file, self.state)
            saved = c.read(self.file)
            current = c.digest(saved)
            if current not in (version, self.expected):
                current = c.content_id(c.decode(saved))
            if current != version:
                if current != self.expected:
                    self._include_siblings(c.decode(saved))
                    raw = c.encoded(self.state)
                    version = c.digest(raw)
                closed = db.execute('SELECT task_id, results_sha256 FROM completed_plans WHERE plan_id=?',
                                    (self.state['plan_id'],)).fetchone()
                if closed:
                    from work_ledger import plan_proof
                    if (self.state['status'] != 'complete'
                            or closed != (self.state['task_id'], plan_proof(self.state)['results_sha256'])):
                        raise _PlanChanged(self.root, self.file, items=self.items)
                c.atomic(self.file, raw, replace=True)
        self.expected = version
        if self.items:
            self.base = self._owned(self.state)


def _runtime_selection() -> dict:
    from dataclasses import asdict
    from catalog_retrieval.runtime import selected_pack_settings
    value = asdict(selected_pack_settings())
    for key in ('state_file', 'cache_dir', 'managed_root', 'quarantine_root'):
        value[key] = str(value[key])
    value['roots'] = [str(path) for path in value['roots']]
    return value


def _runtime(value: dict):
    from runtime_paths import PackSettings
    value = copy.deepcopy(value)
    for key in ('state_file', 'cache_dir', 'managed_root', 'quarantine_root'):
        value[key] = Path(value[key])
    value['roots'] = tuple(Path(path) for path in value['roots'])
    for key in ('default_enabled_packs', 'protected_pack_ids'):
        value[key] = tuple(value[key])
    return PackSettings(**value)


def input_runtime_arguments(root: Path, task_id: str, choices: str) -> dict | None:
    """Read the runtime owned by the plan that created this exact draft."""
    task = _task(root, task_id)
    path = task.get('production_plan')
    if path is None:
        return None
    _, plan, definition = _load(root, path)
    if plan['task_id'] != task_id:
        raise ValueError('The input owner and production plan belong to different tasks.')
    selected_path = c.local(root, choices, exists=False).relative_to(c._root(root)).as_posix()
    for item in definition['items']:
        source = plan['items'][item['name']].get('source') or {}
        if 'request' in item['source'] and source.get('choices') == selected_path:
            from production_input_adapters import runtime_arguments
            return runtime_arguments(_runtime(plan['runtime']))
    return None


def _task(root: Path, task_id: str) -> dict:
    import work_ledger
    return c.load(work_ledger.task_path(root, task_id))


def _load(root: Path, path: str) -> tuple[Path, dict, dict]:
    file = c.local(root, path)
    state = c.load(file)
    if state.get('artifact_type') != TYPE:
        raise ValueError('Select the plan.json returned by plan, or use plan to create the requested work.')
    definition = c.load(file.parent / 'definition.json')
    if c.content_id(definition) != state['definition_sha256']:
        raise ValueError('The saved plan definition changed. Create a new plan for a changed result or source.')
    import production_plan_items
    return file, state, production_plan_items.definition(state, definition)


def _current_path(root: Path) -> str | None:
    import work_ledger
    task = work_ledger.read_current(root)
    return task.get('production_plan') if task else None


def draft_continuation(root: Path, task_id: str, source_choices: str) -> dict | None:
    """Bind an explicit compose successor to its unfinished selected input.

    The source path comes from the candidate acquisition, including the original
    editor of an immutable proposal. A sibling or a prepared result is never
    replaced merely because another draft was created most recently.
    """
    task = _task(root, task_id)
    path = task.get('production_plan')
    if path is None:
        return None
    _, state, _ = _load(root, path)
    if state['task_id'] != task_id or state['status'] == 'complete':
        return None
    source_choices = c.local(root, source_choices, exists=False).relative_to(root).as_posix()
    names = [name for name, entry in state['items'].items()
             if entry['source'].get('choices') == source_choices and entry.get('run') is None
             and entry['status'] != 'complete']
    if not names:
        return None
    return {'plan': path, 'plan_id': state['plan_id'], 'task_id': task_id,
            'items': names, 'source_choices': source_choices}


def _continue_draft(root: Path, state: dict, registration: dict) -> bool:
    """Apply a published, explicitly registered successor without guessing order."""
    details = registration['details']
    binding = details.get('plan_continuation')
    if not binding or (binding['plan_id'], binding['task_id']) != (state['plan_id'], state['task_id']):
        return False
    if not details.get('directory_published'):
        return False
    selected = (Path(details['directory']) / 'choices.json').as_posix()
    changed = False
    for name in binding['items']:
        entry = state['items'][name]
        if entry['source'].get('choices') == selected:
            continue
        if (entry['source'].get('choices') != binding['source_choices']
                or entry.get('run') is not None or entry['status'] == 'complete'):
            continue
        reserved = entry.get('reserved_run')
        if reserved is not None:
            import production_operations as operations
            if operations.run_dir(root, reserved, exists=False).exists():
                # Publication already selected an immutable revision. Resume it;
                # the new editor remains an independent available branch.
                continue
        context = c.read(c.local(root, (Path(details['directory']) / 'context.json').as_posix()))
        if c.digest(context) != details['context_sha256']:
            raise ValueError('The compose continuation context differs from its registered publication.')
        choices = c.load(c.local(root, selected))
        if choices['authoring']['task']['task_id'] != state['task_id']:
            raise ValueError('The compose continuation belongs to another work task.')
        history = entry.setdefault('source_history', [])
        history.append({key: copy.deepcopy(value) for key, value in entry.items() if key != 'source_history'})
        entry.clear()
        entry.update(source={'choices': selected}, run=None, candidate=None, phase='authoring',
            status='pending', answers={}, evidence={}, source_history=history,
            current={'choices': selected, 'run': None,
                'reason': 'Continue this explicitly composed input; the prior editor remains comparison material.'})
        state.update(status='active', verification=None)
        changed = True
    return changed


def continue_draft(root: Path, registration: dict) -> dict | None:
    """Finish the plan binding after the draft publication, with repeatable recovery."""
    binding = registration['details'].get('plan_continuation')
    if binding is None:
        return None
    path = binding['plan']
    update = _PlanUpdate(root, path)
    state = update.state
    if _task(root, binding['task_id']).get('production_plan') != path:
        return None
    update.focus(binding['items'])
    if _continue_draft(root, state, registration):
        update.save()
    selected = (Path(registration['details']['directory']) / 'choices.json').as_posix()
    if any(state['items'][name]['source'].get('choices') == selected for name in binding['items']):
        return {'plan': path, 'choices': selected, 'next_action': action(root, path, items=binding['items'])}
    return None


def _recover_draft_continuations(root: Path, path: str, state: dict, *, items=()) -> None:
    """Recover the explicit binding if interruption followed draft publication."""
    import production_authoring_state
    folder = production_authoring_state._directory(root, state['task_id'])
    if not folder.is_dir():
        return
    records = []
    for file in sorted(folder.glob('draft-inputs-*.json')):
        try:
            record = c.load(file)
        except (ValueError, OSError, TypeError):
            # Other branches remain explicitly inspectable. Their damaged
            # discovery pointers cannot retarget or block this selected plan.
            continue
        if not isinstance(record, dict):
            continue
        details = record.get('details') or {}
        binding = details.get('plan_continuation') or {}
        if (binding.get('plan') == path and binding.get('plan_id') == state['plan_id']
                and details.get('directory_published')
                and (not items or set(binding['items']).issubset(items))):
            records.append(record)
    while records:
        ready = [record for record in records if any(
            state['items'][name]['source'].get('choices') == record['details']['plan_continuation']['source_choices']
            and state['items'][name].get('run') is None and state['items'][name]['status'] != 'complete'
            for name in record['details']['plan_continuation']['items'])]
        if not ready:
            return
        owners = {}
        for record in ready:
            for name in record['details']['plan_continuation']['items']:
                if name in owners:
                    raise ValueError('Concurrent compose continuations name the same plan input. '
                        'Inspect the registered draft publications and retain the intended plan binding before advancing.')
                owners[name] = record
        for record in ready:
            _continue_draft(root, state, record)
            records.remove(record)


def _source_task(root: Path, source: dict) -> str | None:
    if 'run' in source:
        import production_operations as operations
        return operations.read_run(root, source['run']).prepared['task']['task_id']
    if 'choices' in source:
        import production_reading_scope
        return production_reading_scope.from_choices(root, source['choices'])[1]['task_id']
    if 'batch' in source:
        import sheet_batch
        state = sheet_batch.load(root, source['batch'])
        for entry in state['panels'].values():
            if entry.get('run'):
                return _source_task(root, {'run': entry['run']})
    return None


def _request_shape(request: dict) -> list[dict]:
    from state_protocol import read_schema, validate_against_schema
    schema_path = Path(__file__).resolve().parents[1] / 'schemas/authoring/production-work-request.schema.json'
    errors = validate_against_schema(request, read_schema(schema_path))
    if errors:
        raise ValueError('Work request: ' + '; '.join(errors))
    if not isinstance(request, dict):
        raise ValueError('A work request is an object containing source and result, or items.')
    allowed = {'source', 'result', 'items', 'goal', 'work_steps'}
    if set(request) - allowed:
        raise ValueError('Unknown work request fields: ' + ', '.join(sorted(set(request) - allowed)))
    if 'items' in request:
        if 'source' in request or 'result' in request:
            raise ValueError('Use source/result for one item or items for several independently selected results.')
        items = copy.deepcopy(request['items'])
    else:
        items = [{'source': copy.deepcopy(request.get('source')), 'result': copy.deepcopy(request.get('result'))}]
    if not isinstance(items, list) or not items:
        raise ValueError('A work request needs at least one result.')
    names = set()
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict) or set(item) - {'name', 'source', 'result', 'after'}:
            raise ValueError('Each item contains source, result and optional name/after dependencies.')
        item.setdefault('name', 'item-' + str(number))
        item.setdefault('after', [])
        name = c.text(item['name'], 'item name')
        from production_plan_items import require_name
        require_name(name, names)
        names.add(name)
        source, result = item.get('source'), item.get('result')
        if not isinstance(source, dict) or not isinstance(result, dict):
            raise ValueError('Choose the source and result for ' + name + '.')
        if result.get('scope') not in SCOPES:
            raise ValueError('Choose a result scope: ' + ', '.join(SCOPES) + '.')
        modes = [key for key in ('choices', 'run', 'batch', 'request') if key in source]
        if source.get('kind') in {'imported', 'sheet'}:
            if modes:
                raise ValueError('An imported source names its existing owner, not a production input.')
        elif len(modes) != 1:
            raise ValueError('Choose one source: choices, run, batch, request or an imported/sheet owner.')
        if 'request' in source:
            from execution_routes import require_selection_names
            try:
                require_selection_names(source.get('route'), source.get('features'))
            except ValueError as exc:
                pointer = f'/items/{number - 1}/source' if 'items' in request else '/source'
                raise ProductionError('INPUT_CONSISTENCY_ERROR', str(exc), phase='work-plan',
                    pointer=pointer, item=name,
                    guidance={'document_path': 'references/runtime/production-work-plan.md'},
                    required_action=f'Correct route/features at {pointer} in this work request, or the '
                        '--route/--feature arguments that construct it. Route names and feature names '
                        'are separate selections; retain the route appropriate to the commissioned work. '
                        'Retry plan with the corrected request. This refusal opens no work task, plan or draft.') from exc
        if 'change_scope' in source:
            from production_reading_scope import validate_change_scope
            validate_change_scope(source['change_scope'])
            if ('request' not in source or not source.get('from_run')
                    or source.get('operation', 'amend') != 'amend'):
                raise ValueError('A change scope belongs to a request amending from_run. '
                                 'Edit work-basis.json for an existing choices source.')
        if not isinstance(item['after'], list) or any(not isinstance(value, str) for value in item['after']):
            raise ValueError('Dependencies are item names in after.')
        image_owners = [key for key in ('source_image', 'source_run', 'source_item') if key in source]
        if len(image_owners) > 1:
            raise ValueError('Choose one upscale image source: source_image, source_run or source_item.')
        if image_owners or 'source_candidate' in source:
            if 'request' not in source or source.get('route') != 'upscale':
                raise ValueError('Upscale image selections belong to a new request with route upscale.')
            if 'source_candidate' in source and 'source_run' not in source:
                raise ValueError('source_candidate requires its owning source_run.')
        if source.get('source_item') and source['source_item'] not in item['after']:
            item['after'].append(source['source_item'])
    done = set()
    while len(done) < len(items):
        ready = [item['name'] for item in items if item['name'] not in done and set(item['after']).issubset(done)]
        if not ready:
            raise ValueError('Plan dependencies contain a cycle or an unknown item name.')
        done.update(ready)
    return items


def _request_template(root: Path) -> dict:
    import work_ledger
    task = work_ledger.read_current(root)
    source = {'request': 'request.txt', 'route': 'prompt-only', 'execution': 'authored'}
    if task and task.get('production_run'):
        source = {'run': task['production_run']}
    request = {'source': source, 'result': {'scope': None}}
    path = c.local(root, 'work/plan-request.json', exists=False)
    if not path.exists():
        _save(path, request)
    return {'ok': True, 'state': 'choose-result', 'request_file': _relative(root, path),
            'scopes': list(SCOPES),
            'schema': 'schemas/authoring/production-work-request.schema.json',
            'required_action': 'Select the actual source and commissioned result in this small request. '
                'Use choices for editable work, run for retained output, request for new work, batch for a sheet batch, '
                'or an imported/sheet owner for existing artwork.',
            'next_action': action(root, _relative(root, path), command='plan', reason='Create this selected work plan.')}


def _result_applicability(root: Path, items: list[dict]) -> None:
    """Check selected owner/result combinations before opening any work."""
    for item in items:
        source, result = item['source'], item['result']
        scope = result['scope']
        if source.get('kind') in {'imported', 'sheet'}:
            if scope in {'save', 'prepared-input'}:
                raise ValueError('Retained artwork uses delivery-only, studio-slot, sheet, catalog or withdraw.')
            if source['kind'] == 'sheet' and scope not in {'sheet', 'withdraw'}:
                raise ValueError('A local sheet artifact uses sheet adoption or withdrawal.')
            continue
        if 'batch' in source:
            if scope == 'save':
                raise ValueError('Choose the intended image result for this batch.')
            continue
        if 'run' in source or 'from_run' in source:
            import production_operations as operations
            task = operations.read_run(root, source.get('run', source.get('from_run'))).prepared['task']
        elif 'choices' in source:
            import production_reading_scope
            task = production_reading_scope.from_choices(root, source['choices'])[1]
        else:
            task = {'execution': source.get('execution', 'authored')}
        execution = source.get('execution', task['execution'])
        if execution == 'authored' and scope not in {'save', 'prepared-input'}:
            raise ValueError('Authored work uses save, including its declared delivery/review obligations, or prepared-input.')
        if execution != 'authored' and scope == 'save':
            raise ValueError('Image execution uses delivery-only, studio-slot, sheet, catalog or prepared-input.')
        if result.get('path') and scope != 'save':
            raise ValueError('A local authored delivery path belongs to result scope save.')


@read_context.operation
def create(root: Path, request_file: str | None = None, *, request: dict | None = None, items=None) -> dict:
    import work_ledger
    from pack_manager import generate_uuid7
    root = c._root(root)
    if request_file is not None and request is not None:
        raise ValueError('Select a request file or a directly constructed request.')
    if request_file is None and request is None:
        current = _current_path(root)
        if not current and items:
            raise ValueError('Select the saved plan with --file before selecting its items.')
        return refresh(root, current, items=items) if current else _request_template(root)
    request = c.load(c.local(root, request_file)) if request is None else copy.deepcopy(request)
    if request.get('artifact_type') == TYPE:
        return refresh(root, request_file, items=items)
    if items:
        raise ValueError('Use --item to inspect an existing plan. Declare new named items in a work request.')
    items = _request_shape(request)
    import production_curation
    for item in items:
        if item['source'].get('kind') == 'sheet':
            source = production_curation.resolve_source(root, item['source'])
            item['source'] = ({key: value for key, value in source.items() if key != 'kind'}
                              if source.get('kind') == 'production' else source)
    _result_applicability(root, items)
    task_ids = {value for item in items if (value := _source_task(root, item['source'])) is not None}
    active = work_ledger.read_current(root)
    if len(task_ids) > 1:
        raise ValueError('One plan belongs to one work task. Use separate plans for independently owned tasks.')
    task_id = next(iter(task_ids), active['task_id'] if active else None)
    owns_steps = False
    if task_id is None:
        goal = request.get('goal')
        if not goal:
            sources = [item['source'] for item in items if 'request' in item['source']]
            goal = c.read(c.local(root, sources[0]['request'])).decode('utf-8').strip() if sources else None
        if not goal:
            raise ValueError('New work needs its actual request or a goal describing the intended result.')
        work = work_ledger.begin(root, goal, ['Prepare the selected work.', 'Complete its commissioned results.',
                                             'Verify the saved results and Studio views.'])
        task_id, owns_steps = work['task_id'], True
    else:
        work = _task(root, task_id)
        if work.get('work_state') not in {'active', 'suspended'}:
            # Later curation belongs to its own work, while the originating run
            # retains the task and completion it actually established.
            goal = request.get('goal')
            if not goal:
                raise ValueError('Later use of completed work needs the new goal in this request.')
            if active is not None and active['task_id'] != task_id:
                work = active
                task_id = work['task_id']
            else:
                work = work_ledger.begin(root, goal, ['Prepare the selected work.', 'Complete its commissioned results.',
                                                     'Verify the saved results and Studio views.'])
                task_id, owns_steps = work['task_id'], True
    if work.get('production_plan'):
        previous = c.load(c.local(root, work['production_plan']))
        if previous.get('status') != 'complete':
            if previous.get('request_sha256') == c.content_id(request):
                return inspect(root, work['production_plan'])
            continuation = action(root, work['production_plan'])
            raise ProductionError('INPUT_CONSISTENCY_ERROR',
                'This work already has a plan. Continue it, or revise the work before changing its result or items.',
                phase='work-plan', file=work['production_plan'], plan=work['production_plan'],
                next_action=continuation, plan_continuation=continuation,
                guidance={'document_path': 'references/runtime/production-work-plan.md#revise-the-result-or-items'},
                required_action='Run the returned plan_continuation for the current saved work. '
                    'To revise its current input, compose from that exact choices file; '
                    'to change the same commission\'s result scope or items, inspect its exact owning task, '
                    'use work_ledger.py reopen on its first affected step with the actual reason and actor, '
                    'then create the revised request with plan --file. Follow '
                    'references/runtime/production-work-plan.md#revise-the-result-or-items. '
                    'Open a separate work task for an independent commissioned result.')
    identifier = generate_uuid7()
    directory = c.local(root, 'work/plans/' + identifier, exists=False)
    directory.mkdir(parents=True)
    _save(directory / 'request.json', request)
    definition = {'task_id': task_id, 'items': items,
                  'work_steps': ({'1': 'prepared', '2': 'results', '3': 'verified'} if owns_steps
                                 else copy.deepcopy(request.get('work_steps', {})))}
    _save(directory / 'definition.json', definition)
    state = {'artifact_type': TYPE, 'plan_id': identifier, 'task_id': task_id,
             'definition_sha256': c.content_id(definition), 'request_sha256': c.content_id(request),
             'status': 'active', 'items': {}, 'created_at': c.now(), 'verification': None,
             'runtime': _runtime_selection()}
    for item in items:
        source = item['source']
        state['items'][item['name']] = {'source': copy.deepcopy(source), 'run': source.get('run'),
            'candidate': source.get('candidate'), 'phase': 'source', 'status': 'pending',
            'answers': {}, 'evidence': {}}
    path = directory / 'plan.json'
    _save(path, state)
    work_ledger.bind_plan(root, task_id, _relative(root, path), definition['work_steps'])
    return inspect(root, _relative(root, path))


def _open_answer(path: Path, choices: dict) -> Path:
    """Reuse only an identical blank draft after an interrupted publication."""
    raw = c.encoded(choices)
    try:
        c.atomic(path, raw)
    except FileExistsError:
        if c.read(path) != raw:
            from pack_manager import generate_uuid7
            path = path.with_name(path.stem + '-' + generate_uuid7() + '.json')
            c.atomic(path, raw)
    return path


def _answer(root: Path, directory: Path, entry: dict, key: str, draft: dict) -> tuple[dict | None, dict]:
    from operation_context import current
    operation = current()
    record = entry['answers'].get(key)
    if record is None:
        path = _open_answer(directory / (key + '.json'), draft['choices'])
        record = {'file': _relative(root, path), 'initial_sha256': c.content_id(draft['choices']),
                  'binding': copy.deepcopy(draft.get('binding')), 'context': {
                      name: copy.deepcopy(value) for name, value in draft.items() if name not in {'choices', 'binding'}}}
        entry['answers'][key] = record
        if operation is not None:
            operation.event('judgment_pending', answer_file=record['file'], phase=key)
        return None, record
    value = c.load(c.local(root, record['file']))
    if c.content_id(value) == record['initial_sha256']:
        return None, record
    identity = c.content_id(value)
    if record.get('observed_sha256') != identity:
        if operation is not None:
            operation.event('judgment_answered', answer_file=record['file'], phase=key)
        record['observed_sha256'] = identity
    return value, record


def _waiting(entry: dict, phase: str, record: dict, *, reason: str) -> None:
    entry.update(phase=phase, status='needs-input', current={'answer_file': record['file'],
                 'reason': reason, **copy.deepcopy(record['context'])})


def _input_stage(inspection: dict, *, task_id: str) -> dict:
    """Use one selected input observation for the plan's stage and its report."""
    if inspection.get('task_id') != task_id:
        raise ValueError('The plan input belongs to another work task. '
            'Continue this plan\'s current choices under their exact owning task.')
    stage = inspection.get('authoring_stage')
    if stage is not None:
        return stage
    selected = next((row for row in inspection['inputs'] if row['current']), {})
    current = selected.get('working_copy', selected)
    diagnostics = current.get('diagnostics') or inspection['diagnostics']
    if diagnostics:
        # Inspection keeps unreadable editors visible. A plan cannot continue
        # that owner until its original diagnostic has been repaired.
        raise ProductionError(**{key: value for key, value in diagnostics[0].items()
                                 if key not in {'severity', 'blocked_checks'}})
    raise ValueError('The selected plan input has no current authoring stage. '
        'Restore its registered editable choices before continuing this plan.')


def _input(root: Path, directory: Path, entry: dict, spec: dict, *, advance: bool,
           task_id: str) -> bool:
    import production_inputs
    from production_input_adapters import using_runtime
    from production_authoring_state import registered_runtime_arguments
    source = entry['source']
    if 'choices' not in source:
        return True
    runtime = registered_runtime_arguments(root, source['choices'])
    with using_runtime(runtime):
        inspection = production_inputs.inspect_inputs(root, choices_path=source['choices'],
                                                      runtime_arguments=runtime)
        stage = _input_stage(inspection, task_id=task_id)
        if stage['stage'] != 'prepare':
            if advance and entry.get('phase') == 'authoring' and stage['structural_ready']:
                following = stage['next_stage']
                # Stage selection validates the editor again before writing,
                # then returns its new observation. Never reuse the prior
                # stage's projection across that mutation.
                inspection = production_inputs.stage_inputs(root, source['choices'], following,
                                                            runtime_arguments=runtime)
                stage = _input_stage(inspection, task_id=task_id)
            entry.update(phase='authoring', status='needs-input', current={
                'choices': source['choices'], 'stage': stage['stage'], 'purpose': stage['purpose'],
                'change_scope': inspection['authoring_scope'].get('change_scope'),
                'remaining_stages': stage['remaining_stages'],
                'unresolved': stage['unresolved'],
                'inspection': inspection,
                'reason': 'Read the current stage and complete its authored files, then advance to the next stage.'})
            return False
        if not advance or not stage['structural_ready']:
            entry.update(phase='authoring', status='needs-input', current={
                'choices': source['choices'], 'stage': stage['stage'], 'unresolved': stage['unresolved'],
                'change_scope': inspection['authoring_scope'].get('change_scope'),
                'remaining_stages': stage['remaining_stages'],
                'inspection': inspection,
                'reason': ('Advance this plan to publish the current complete input.' if stage['structural_ready'] else
                    'Complete the current preparation reading and inputs, then advance to publish this revision.')})
            return False
        from pack_manager import generate_uuid7
        entry.setdefault('reserved_run', generate_uuid7())
        # The caller saves the reserved identity before publication.
        entry['publication_ready'] = True
    return True


def _new_source(root: Path, directory: Path, entry: dict, spec: dict, task_id: str,
                *, plan_items: dict | None = None) -> None:
    import production_inputs
    source = entry['source']
    if 'request' not in source:
        return
    allowed = {'request', 'route', 'execution', 'model', 'service', 'features', 'operation',
               'from_run', 'artifact', 'source_image', 'source_run', 'source_candidate', 'source_item',
               'scale', 'purpose', 'focus', 'change_scope'}
    if set(source) - allowed:
        raise ValueError('Unknown new-work source fields: ' + ', '.join(sorted(set(source) - allowed)))
    out = directory / 'inputs'
    if (out / 'choices.json').exists():
        entry['source'] = {'choices': _relative(root, out / 'choices.json')}
        return
    source_run, source_candidate = source.get('source_run'), source.get('source_candidate')
    if source.get('source_item'):
        predecessor = (plan_items or {}).get(source['source_item'])
        if predecessor is None or predecessor.get('status') != 'complete' or not predecessor.get('run'):
            raise ValueError('The selected source_item must complete with an actual image run before finishing.')
        source_run = predecessor['run']
        source_candidate = predecessor.get('candidate')
    previous = None
    if source.get('from_run'):
        import production_operations as operations
        previous = operations.read_run(root, source['from_run']).prepared['task']
    execution = source.get('execution', previous['execution'] if previous else 'authored')
    from production_input_adapters import runtime_arguments
    from catalog_retrieval.runtime import selected_pack_settings
    result = production_inputs.draft_inputs(root, None, _relative(root, out),
        from_run=source.get('from_run'), task_id=task_id,
        operation=source.get('operation', 'amend' if source.get('from_run') else 'compose'),
        request_file=source['request'], route=source.get('route'), execution=execution,
        artifact=source.get('artifact', previous['artifact'] if previous else
                            'text' if execution == 'authored' else 'image'),
        model=source.get('model'), service=source.get('service'), features=source.get('features'),
        source_image=Path(source['source_image']) if source.get('source_image') else None,
        source_run=source_run, source_candidate=source_candidate,
        scale=source.get('scale'), purpose=source.get('purpose'), focus=source.get('focus'),
        change_scope=source.get('change_scope'),
        runtime_arguments=runtime_arguments(selected_pack_settings()))
    entry['source'] = {'choices': _relative(root, out / 'choices.json')}


def _require_run_source(root: Path, entry: dict, task_id: str, *, loaded=None):
    """Keep the selected source, immutable result and actual work owner aligned."""
    import production_operations as operations
    loaded = operations.read_run(root, entry['run']) if loaded is None else loaded
    if loaded.prepared['run'] != entry['run']:
        raise ValueError('The selected plan run differs from its acquired result.')
    source = entry['source']
    if source.get('choices'):
        reference = (loaded.prepared.get('authoring') or {}).get('choices_ref') or {}
        if (loaded.prepared['task']['task_id'] != task_id
                or reference.get('path') != source['choices']):
            raise ValueError('The plan run belongs to another input or work task. '
                'Continue the run of this plan\'s exact current choices; preserve other branches independently.')
    elif source.get('run') and source['run'] != entry['run']:
        raise ValueError('The plan run differs from its explicitly selected retained result.')
    return loaded


def reserve_preparation(root: Path, choices: str, identity: str | None = None) -> str | None:
    """Reserve direct preparation at the exact active plan input before publication."""
    path = _current_path(root)
    if path is None:
        return identity
    update = _PlanUpdate(root, path)
    state = update.state
    if state['status'] == 'complete':
        return identity
    selected = c.local(root, choices, exists=False).relative_to(root).as_posix()
    matches = [entry for entry in state['items'].values()
        if entry['source'].get('choices') == selected and entry.get('run') is None
        and entry['status'] != 'complete']
    if len(matches) > 1 and identity is not None:
        matches = [entry for entry in matches if entry.get('reserved_run') == identity]
    if len(matches) != 1:
        return identity
    entry = matches[0]
    update.focus([name for name, other in state['items'].items() if other is entry])
    reserved = entry.get('reserved_run')
    if reserved:
        if reserved == identity:
            return identity
        import production_operations as operations
        if operations.run_dir(root, reserved, exists=False).exists():
            # The plan already owns that publication. A new explicit
            # preparation remains independent of its completed revision.
            return identity
        if identity is not None:
            raise _PlanChanged(root, update.file, items=update.items)
    from pack_manager import generate_uuid7
    identity = identity or reserved or generate_uuid7()
    entry['reserved_run'] = identity
    update.save()
    return identity


def record_preparation(root: Path, run: str) -> None:
    """Bind a published reservation, leaving unrelated plans and runs unchanged."""
    path = _current_path(root)
    if path is None:
        return
    update = _PlanUpdate(root, path)
    state = update.state
    changed = False
    update.focus([name for name, entry in state['items'].items() if entry.get('reserved_run') == run])
    for entry in state['items'].values():
        if entry.get('reserved_run') != run or entry.get('run') is not None:
            continue
        if entry.get('publication_ready'):
            # The advancing plan publishes its own reservation after prepare returns.
            continue
        proposal = {**entry, 'run': run}
        _require_run_source(root, proposal, state['task_id'])
        entry['run'] = run
        entry.pop('publication_ready', None)
        entry['evidence']['prepared'] = {'run': run}
        changed = True
    if changed:
        update.save()


def _bind_candidate_set(entry: dict, result: dict) -> None:
    entry['candidate_set'] = result['candidate_set']
    entry['quantity_plan'] = copy.deepcopy(result['quantity_plan'])
    children = entry.setdefault('quantity_children', {})
    for item in result['children']:
        name = str(item['child'])
        current = children.get(name)
        if current is not None and current['run'] != item['run']:
            raise ValueError('candidate-set child identity changed')
        children.setdefault(name, {'source': {'run': item['run']}, 'run': item['run'],
            'candidate': None, 'phase': 'source', 'status': 'pending', 'answers': {}, 'evidence': {}})
    entry['evidence']['prepared'] = {'runs': [item['run'] for item in result['children']],
        'candidate_set': result['candidate_set']}


def record_candidate_set(root: Path, choices: str, result: dict) -> None:
    """Attach derived children to their exact owning plan, without sharing decisions."""
    path = _current_path(root)
    if path is None:
        return
    update = _PlanUpdate(root, path)
    state = update.state
    changed = False
    update.focus([name for name, entry in state['items'].items() if entry.get('reserved_run') == result['run']])
    for entry in state['items'].values():
        if entry['source'].get('choices') != choices or entry.get('reserved_run') != result['run']:
            continue
        if entry.get('publication_ready'):
            continue
        _bind_candidate_set(entry, result)
        changed = True
    if changed:
        update.save()


def _recover_prepared(root: Path, entry: dict, task_id: str) -> None:
    """Continue a reserved or explicitly prepared current input before rereading edits."""
    import production_operations as operations
    if entry.get('run') is not None and entry.get('quantity_children'):
        from candidate_preparation import recover_partition
        _bind_candidate_set(entry, recover_partition(root, entry['run']))
        return
    if entry.get('run') is not None or not entry['source'].get('choices'):
        return
    reserved = entry.get('reserved_run')
    if reserved and operations.run_dir(root, reserved, exists=False).exists():
        _publish(root, entry)
        _require_run_source(root, entry, task_id)


def _publish(root: Path, entry: dict) -> None:
    import production_operations as operations
    from production_authoring_state import registered_runtime_arguments
    from production_input_adapters import using_runtime
    run = entry['reserved_run']
    directory = operations.run_dir(root, run, exists=False)
    if directory.exists():
        try:
            loaded = operations.read_run(root, run)
        except ValueError:
            from production_compiler import recover_publication
            recover_publication(root, run)
            loaded = operations.read_run(root, run)
        entry['run'] = loaded.prepared['run']
        quantity = (loaded.prepared.get('authoring') or {}).get('quantity')
        if quantity is not None:
            from candidate_preparation import recover_partition
            _bind_candidate_set(entry, recover_partition(root, run))
    else:
        runtime = registered_runtime_arguments(root, entry['source']['choices'])
        with using_runtime(runtime):
            result = operations.prepare(root, choices=entry['source']['choices'], identity=run)
            if result.get('children'):
                _bind_candidate_set(entry, result)
        entry['run'] = run
    entry.pop('publication_ready', None)
    if not entry.get('quantity_children'):
        entry['evidence']['prepared'] = {'run': run}


def _reviewed_for_comparison(state: dict) -> bool:
    """Keep acceptance of assessed findings with the selected candidate's owner."""
    return state['review'] is not None and not state['selection_requirements']['unassessed_hard_criteria']


def _review(root: Path, directory: Path, entry: dict, run: str, candidate: str | None) -> bool:
    import production_operations as operations
    import production_work_review

    def ready(current):
        if candidate is None:
            import production_authored
            return 'review' not in production_authored.pending(current.prepared, current.rows)
        return _reviewed_for_comparison(operations.candidate_state(root, run, candidate, loaded=current))

    if ready(operations.read_run(root, run)):
        return True
    key = 'review-' + (candidate[:16] if candidate else 'text')
    observation_key = 'observe-' + (candidate[:16] if candidate else 'text')
    first = entry['evidence'].get(observation_key)
    if first is None:
        observation = production_work_review.observe(root, run, candidate)
        answers, record = _answer(root, directory, entry, observation_key, observation)
        if answers is None:
            _waiting(entry, 'observe', record, reason='Inspect the artifact before receiving its assessment basis.')
            return False
        first = production_work_review.observed(answers)
        first_file = directory / ('observed-' + c.content_id(first) + '.json')
        if not first_file.exists():
            c.atomic(first_file, c.encoded(first))
        entry['evidence'][observation_key] = {'file': _relative(root, first_file), 'sha256': c.sha256_file(first_file)}
    else:
        first_file = c.local(root, first['file'])
        if c.sha256_file(first_file) != first['sha256']:
            raise ValueError('The retained first observation changed; preserve its original evidence.')
        first = c.load(first_file)
    draft = production_work_review.draft(root, run, candidate)
    draft['choices'].update(copy.deepcopy(first))
    for check in draft['choices']['checks'].values():
        check['supports'] = [first['observations'][0]['id']]
    draft['first_observation'] = copy.deepcopy(entry['evidence'][observation_key])
    answers, record = _answer(root, directory, entry, key, draft)
    if answers is None:
        _waiting(entry, 'review', record, reason='Complete the required checks against this exact artifact.')
        return False
    if record.get('applied_sha256') != c.content_id(answers):
        entry['evidence'][key] = production_work_review.apply(root, directory, answers, binding=record['binding'])
        record['applied_sha256'] = c.content_id(answers)
        if ready(operations.read_run(root, run)):
            return True
    remaining = 'criteria' if candidate is None else 'hard criteria'
    _waiting(entry, 'review', record, reason=f'Assess the remaining {remaining} in the same review answer.')
    return False


def _initial_authority(root: Path, directory: Path, entry: dict, loaded, *,
                       plan_answers: tuple[Path, dict] | None = None) -> bool:
    """Record one actual first declaration for the task, before exact decisions."""
    import production_authority_drafts
    import production_store as store
    task_id = loaded.prepared['task']['task_id']
    if store.read_authority(root, task_id, required=False) is not None:
        return True
    answer_directory, owner = plan_answers if plan_answers is not None else (directory, entry)
    owner.setdefault('answers', {})
    record = owner['answers'].get('initial-authority')
    draft = (production_authority_drafts.draft_initial_authority(root, loaded.prepared['run'])
             if record is None else {'choices': {}, 'binding': record['binding'], **record['context']})
    answers, record = _answer(root, answer_directory, owner, 'initial-authority', draft)
    _waiting(entry, 'initial-authority', record,
             reason='Record the existing actual instruction once for this task; this draft grants no authority or execution.')
    if answers is None:
        return False
    if not isinstance(answers, dict):
        raise ProductionError('INPUT_SCHEMA_INVALID', 'The first authority declaration must be a JSON object.',
            phase='authority-evidence', file=record['file'],
            required_action='Complete the existing object using schemas/authoring/production-authority.schema.json '
                            'and the actual instruction. An array or text value is not an authority declaration.')
    if record['binding']['task_id'] != task_id or answers.get('task_id') != task_id:
        raise ValueError('The first authority declaration belongs to another work task.')
    # A concurrent registration must conflict, never be replaced or silently
    # accepted as this declaration. A later advance reads the actual current
    # authority and opens fresh exact decisions rather than replaying this form.
    receipt = store.import_authority(root, record['file'], expected=None)
    record['imported_event'] = receipt['sha256']
    return True


def _result_pending(loaded) -> bool:
    """Use each execution owner's terminal and acquisition evidence before comparing outputs."""
    import production_execution as execution
    if loaded.prepared['task']['execution'] == 'external':
        return execution.external_settlement_open(loaded)
    claims = [row for row in loaded.rows if row['event'] == 'dispatch-claim']
    if not claims:
        return False
    import execution_lifecycle as lifecycle
    claim = claims[-1]
    authorizations = claim['data']['authorizations']
    state = (lifecycle.by_authorization(loaded.lifecycle, loaded.prepared, loaded.prepared['run'], authorizations[0])
             if authorizations else None)
    receipts = [row['data'] for row in loaded.rows
                if row['event'] == 'dispatch-results' and row['data']['claim'] == claim['sha256']]
    captures = [row for row in loaded.rows
                if row['event'] == 'capture-status' and row['data']['claim'] == claim['sha256']]
    return (state is None or state['status'] != 'complete' or not receipts or not captures
            or not receipts[-1]['provider_complete']
            or len(receipts[-1]['files']) != receipts[-1]['returned_count'])


def _result_counts(root: Path, run: str, loaded) -> dict | None:
    """Read counts from the execution status and bind them to its formal result."""
    import production_execution as execution
    mode = loaded.prepared['task']['execution']
    if mode not in {'dispatcher', 'external'}:
        return None
    status = next(item for item in execution.status(root, run)['runs'] if item['run'] == run)
    if status.get('integrity') != 'intact':
        raise ValueError('The result status is unavailable; repair its execution records before comparison.')
    counts = status.get('output_counts')
    event_type = 'dispatch-results' if mode == 'dispatcher' else 'execution-result'
    reports = [item for item in loaded.rows if item['event'] == event_type]
    if counts is None or not reports:
        raise ValueError('The terminal result has no output-count evidence in execution status.')
    result = {'run': run, 'event': reports[-1]['sha256'], 'event_type': event_type,
              **copy.deepcopy(counts)}
    if mode == 'dispatcher':
        captures = [item for item in loaded.rows if item['event'] == 'capture-status'
                    and item['data']['claim'] == reports[-1]['data']['claim']]
        if not captures:
            raise ValueError('The terminal result has no capture status.')
        result['capture_event'] = captures[-1]['sha256']
        result['diagnostics'] = copy.deepcopy(status.get('capture_diagnostics') or [])
    return result


def _run(root: Path, directory: Path, entry: dict, spec: dict, *, loaded,
         plan_answers: tuple[Path, dict] | None = None, collect_candidates: bool = False,
         queue: dict | None = None, outcomes: dict | None = None) -> bool:
    import production_operations as operations
    import production_execution as execution
    run, prepared, rows = entry['run'], loaded.prepared, loaded.rows
    events = {row['event'] for row in rows}
    scope = spec['result']['scope']
    entry['evidence'].setdefault('prepared', {'run': run})
    if scope == 'prepared-input':
        entry.update(phase='complete', status='complete', current=None)
        return True
    if prepared['task']['execution'] == 'authored':
        import production_authored
        if 'authored-save' not in events:
            production_authored.record_save(root, run)
            loaded = operations.read_run(root, run)
            rows = loaded.rows
        pending = production_authored.pending(prepared, rows)
        if 'delivery' in pending:
            destination = spec['result'].get('path')
            if destination:
                operations.deliver(root, run, destination=destination)
            else:
                draft = {'choices': {'receipt_file': None},
                    'instructions': 'Provide the saved receipt of the actual external presentation or attachment.'}
                answers, record = _answer(root, directory, entry, 'delivery', draft)
                if answers is None:
                    _waiting(entry, 'delivery', record, reason='Record the actual delivery required by this saved artifact.')
                    return False
                operations.deliver(root, run, answers['receipt_file'])
        if 'review' in pending and not _review(root, directory, entry, run, None):
            return False
        receipt = operations.complete(root, run)
        entry['evidence']['result'] = {'run': run, 'completion': receipt}
        entry.update(phase='complete', status='complete', current=None)
        return True

    candidates = [row for row in rows if row['event'] == 'candidate']
    started = bool(events.intersection({'dispatch-claim', 'external-claim'}))
    if outcomes is not None:
        # This pass only observes the attempted call. Even a missing claim cannot
        # send it a second time, and a pending result belongs to explicit recovery.
        failure = outcomes[run]
        if started:
            entry['evidence']['execution'] = {'run': run}
        if not started or _result_pending(loaded):
            entry.update(phase='recovery', status='pending', current={
                'reason': 'Inspect this execution and continue its existing claim before any further submission.',
                'run': run, 'status': execution.status(root, run)})
            if not started:
                if failure is not None:
                    raise failure
                raise ValueError('No recorded claim for this execution. Inspect its run and operation log.')
            return False
        if failure is not None and not candidates and not collect_candidates:
            raise failure
    external_terminal = (prepared['task']['execution'] == 'external' and started
                         and not execution.external_settlement_open(loaded))
    if external_terminal and not candidates and not collect_candidates:
        run_status = next(item for item in execution.status(root, run)['runs'] if item['run'] == run)
        external_record = entry['answers'].get('external-result')
        entry.update(phase='recovery', status='blocked', current={
            'reason': 'The provider result is terminal but no output image was acquired. The saved response and receipt '
                      'keep this outcome; inspect the acquisition failure and prepare a new run if another call is needed.',
            'run': run, 'status': {'ok': True, 'runs': [run_status]},
            **({'answer_file': external_record['file'], **copy.deepcopy(external_record['context'])}
               if external_record else {})})
        return False
    if collect_candidates and started and not candidates and not _result_pending(loaded):
        entry['evidence']['output_counts'] = [_result_counts(root, run, loaded)]
        entry.update(phase='candidates-reviewed', status='pending', current=None)
        return True
    if not candidates or _result_pending(loaded):
        if started:
            if prepared['task']['execution'] == 'external':
                draft = {'choices': {'response': None, 'artifacts': [], 'image_pointers': [],
                                     'output_id_pointers': [], 'acquired_output_id_pointers': [],
                                     'returned_outputs_pointer': None, 'output_seed_pointers': [],
                                     'reason': '', 'final': True},
                    'instructions': 'Recover the already claimed host call and select its actual saved response and media. '
                        'The request was handed off once; this form records its result. Select each provider output ID '
                        'and seed from the saved response. Select the complete returned output array when it includes '
                        'results whose local file could not be acquired. Acquired ID selectors align with artifacts '
                        'followed by inline image selectors.'}
                answers, record = _answer(root, directory, entry, 'external-result', draft)
                if answers is None:
                    _waiting(entry, 'external-result', record, reason='Receive the result of the existing host call.')
                    if entry.get('host_request'):
                        entry['current']['host_request'] = entry['host_request']
                    return False
                receipt_identity = c.content_id({'answer': answers,
                    'response': c.sha256_file(c.local(root, answers['response']))})
                # The same saved answer can become receivable after a previously
                # missing returned file is downloaded. Re-enter the existing
                # receipt owner only when that named file actually appears.
                same_final = (record.get('received_sha256') == receipt_identity and
                              record.get('settlement', {}).get('final') is True)
                recovered_file = same_final and any(
                    c.local(root, item['artifact'], exists=False).is_file()
                    for item in record.get('context', {}).get('acquisition_failures', []))
                if not same_final or recovered_file:
                    received = operations.receive_external(root, run, response_file=answers['response'],
                        artifacts=answers.get('artifacts', []), image_pointers=answers.get('image_pointers', []),
                        output_id_pointers=answers.get('output_id_pointers', []),
                        acquired_output_id_pointers=answers.get('acquired_output_id_pointers', []),
                        returned_outputs_pointer=answers.get('returned_outputs_pointer'),
                        output_seed_pointers=answers.get('output_seed_pointers', []),
                        final=answers['final'], reason=answers['reason'])
                    record['received_sha256'] = receipt_identity
                    record['settlement'] = copy.deepcopy(received['output_counts'])
                    record['context'].update(
                        output_counts=copy.deepcopy(received['output_counts']),
                        provider_output_ids=copy.deepcopy(received['provider_output_ids']),
                        output_seeds=copy.deepcopy(received['output_seeds']),
                        acquisition_failures=copy.deepcopy(received['acquisition_failures']))
                    entry['evidence']['external_result'] = {
                        'run': run, 'receipt_file': received['receipt_file'],
                        'output_counts': copy.deepcopy(received['output_counts']),
                        'provider_output_ids': copy.deepcopy(received['provider_output_ids']),
                        'output_seeds': copy.deepcopy(received['output_seeds']),
                        'acquisition_failures': copy.deepcopy(received['acquisition_failures'])}
            else:
                result = execution.resume(root, run)
                refreshed = operations.read_run(root, run)
                if not any(row['event'] == 'candidate' for row in refreshed.rows):
                    entry.update(phase='recovery', status='pending', current={
                        'reason': 'Continue recovery of the existing provider task.',
                        'run': run, 'status': result})
                    return False
        else:
            import production_work_execution
            if not _initial_authority(root, directory, entry, loaded, plan_answers=plan_answers):
                return False
            draft = production_work_execution.draft(root, run)
            answers, record = _answer(root, directory, entry, 'execution', draft)
            if answers is None:
                _waiting(entry, 'execution', record, reason='Judge the exact saved request and its actual authorization once.')
                from production_workspace import workspace
                entry['current']['workspace'] = workspace(root, run, phase='decision')
                return False
            records = (c.local(root, record['records_directory'], exists=False)
                       if record.get('records_directory') else directory / 'execution-records')
            if queue is not None and prepared['task']['execution'] == 'dispatcher':
                if run not in queue:
                    path = production_work_execution.prepare_dispatch(root, records, answers, binding=record['binding'])
                    if path is None:
                        entry.update(phase='recovery', status='pending', current={
                            'run': run, 'reason': 'This run already has a claim. Continue the recorded operation.'})
                        return False
                    queue[run] = path
                return False
            result = production_work_execution.apply(root, records, answers, binding=record['binding'])
            if result.get('host_request'):
                entry['host_request'] = result['host_request']
            entry['evidence']['execution'] = {'run': run}
        loaded = operations.read_run(root, run)
        candidates = [row for row in loaded.rows if row['event'] == 'candidate']
        if (prepared['task']['execution'] == 'external' and not candidates and not collect_candidates
                and not execution.external_settlement_open(loaded)):
            refreshed_status = next(item for item in execution.status(root, run)['runs'] if item['run'] == run)
            external_record = entry['answers'].get('external-result')
            entry.update(phase='recovery', status='blocked', current={
                'reason': 'The provider result is terminal but no output image was acquired. The saved response and receipt '
                          'keep this outcome; inspect the acquisition failure and prepare a new run if another call is needed.',
                'run': run, 'status': {'ok': True, 'runs': [refreshed_status]},
                **({'answer_file': external_record['file'], **copy.deepcopy(external_record['context'])}
                   if external_record else {})})
            return False
        if collect_candidates and not candidates and not _result_pending(loaded):
            entry['evidence']['output_counts'] = [_result_counts(root, run, loaded)]
            entry.update(phase='candidates-reviewed', status='pending', current=None)
            return True
        if not candidates or _result_pending(loaded):
            refreshed_status = next(item for item in execution.status(root, run)['runs'] if item['run'] == run)
            external_record = entry['answers'].get('external-result')
            entry.update(phase='recovery', status='pending', current={
                'reason': 'The existing execution is awaiting its actual result.',
                'status': {'ok': True, 'runs': [refreshed_status]},
                **({'answer_file': external_record['file'], **copy.deepcopy(external_record['context'])}
                   if external_record else {}),
                **({'host_request': entry['host_request']} if entry.get('host_request') else {})})
            return False

    if any(row['event'] in {'dispatch-claim', 'external-claim'} for row in loaded.rows):
        counts = _result_counts(root, run, loaded)
        if counts is not None:
            entry['evidence']['output_counts'] = [counts]
    # The author chooses among actual alternatives; ordering is never selection.
    reviewed_candidates = candidates
    if entry.get('candidate') is not None and not collect_candidates:
        reviewed_candidates = [row for row in candidates if row['sha256'] == entry['candidate']]
        if not reviewed_candidates:
            raise ValueError('The selected candidate must belong to this exact retained run.')
    for candidate in reviewed_candidates:
        if not _review(root, directory, entry, run, candidate['sha256']):
            return False
    if collect_candidates:
        entry.update(phase='candidates-reviewed', status='pending', current=None)
        return True
    if entry.get('candidate') is None:
        if len(candidates) == 1:
            entry['candidate'] = candidates[0]['sha256']
        else:
            chosen = _compare_candidates(root, directory, entry,
                [(run, candidate) for candidate in candidates], spec['result'])
            if chosen is None:
                return False
            entry['candidate'] = chosen['candidate']
    source = {'kind': 'production', 'run': run, 'candidate': entry['candidate']}
    return _curate(root, directory, entry, source, spec['result'],
                   allow_nonselection=len(candidates) == 1 and not entry['evidence'].get('comparison'))


def _candidate_disposition(root: Path, item: dict, disposition: str, actor: str, reason: str) -> dict:
    import production_operations as operations
    c.text(actor, 'candidate comparison actor')
    c.text(reason, 'candidate comparison reason')
    loaded = operations.read_run(root, item['run'])
    value = {'input_sha256': loaded.prepared['input_sha256'], 'candidate': item['candidate'],
        'disposition': disposition, 'actor': actor, 'reason': reason, 'review': item['review']}
    receipt = operations.disposition_value(root, item['run'], value)
    return {'run': item['run'], 'candidate': item['candidate'],
            'disposition': disposition, 'event': receipt['sha256']}


def _compare_candidates(root: Path, directory: Path, entry: dict,
                        candidates: list[tuple[str, dict]], destination: dict, *,
                        result_runs: list[str] | None = None) -> dict | None:
    """Record one author's comparison across the actual reviewed outputs of one input."""
    import production_operations as operations
    displayed, binding, results = [], [], []
    for run in dict.fromkeys(result_runs if result_runs is not None else [run for run, _ in candidates]):
        loaded = operations.read_run(root, run)
        counts = _result_counts(root, run, loaded)
        if counts is not None:
            results.append(counts)
    entry['evidence']['output_counts'] = copy.deepcopy(results)
    for number, (run, row) in enumerate(candidates, 1):
        loaded = operations.read_run(root, run)
        candidate = row['sha256']
        state = operations.candidate_state(root, run, candidate, loaded=loaded)
        if not _reviewed_for_comparison(state):
            raise ProductionError('REVIEW_INCOMPLETE', 'Comparison needs a review assessing every hard criterion.',
                phase='selection', run=run, candidate=candidate,
                required_action='Advance the plan to review this candidate and assess any remaining hard criteria.',
                selection_requirements=state['selection_requirements'])
        binding.append({'run': run, 'candidate': candidate, 'review': state['review']})
        displayed.append({'number': number, 'run': run, 'candidate': candidate,
            'files': [{'path': str(loaded.directory / 'objects' / item['sha256']),
                       'sha256': item['sha256']} for item in row['data']['files']],
            'evaluation': state, 'revision': {'run': run, 'candidate': candidate,
                'document_path': 'references/runtime/production-variation.md#input-variants-and-intentional-repeats'}})
    draft = {'choices': {'keep': None, 'use': None, 'actor': '', 'reason': ''},
        'binding': {'candidates': binding, 'results': results, 'destination': copy.deepcopy(destination)},
        'candidates': displayed, 'result_counts': results,
        'instructions': 'Compare the displayed candidates. Each evaluation summarizes all criteria. A failed '
            'or unassessed advisory check alone needs no owner acceptance. Check selection_requirements for '
            'nonpassing hard criteria and unresolved findings that need owner acceptance for the chosen use. '
            'Set keep to the retained numbers, including [] when '
            'none is kept. Any number may remain on the shortlist. Set use to one kept number only when this '
            'destination needs a specific result; leave it null to defer that choice. Reason explains the '
            'comparison and any chosen use; actor and reason record explicit nonselection. Selection is '
            'separate from formal adoption. Requested, returned and acquired counts remain distinct; '
            'a shortfall does not fulfill the requested candidate count.'}
    previous = entry['answers'].get('candidate-comparison')
    if previous is not None and previous.get('binding') != draft['binding']:
        _renew_answer(root, directory, entry, 'candidate-comparison', draft)
        return None
    answers, record = _answer(root, directory, entry, 'candidate-comparison', draft)
    if answers is None:
        _waiting(entry, 'selection', record, reason='Compare the actual reviewed candidates from this one input.')
        return None
    c.exact(answers, {'keep', 'use', 'actor', 'reason'}, 'candidate comparison')
    keep, use = answers['keep'], answers['use']
    if not isinstance(keep, list) or any(type(number) is not int or not 1 <= number <= len(binding) for number in keep):
        raise ValueError('keep must be an array of displayed candidate numbers; use [] for none.')
    if len(set(keep)) != len(keep):
        raise ValueError('keep must not repeat a candidate number.')
    if use is not None and (type(use) is not int or use not in keep):
        raise ValueError('use must be null or one of the kept candidate numbers.')
    if use is not None:
        c.text(answers['reason'], 'candidate comparison and selected-use reason')
    decisions = []
    for number, item in enumerate(binding, 1):
        state = operations.candidate_state(root, item['run'], item['candidate'])
        disposition = ('not_selected' if number not in keep else
                       'pending' if state['disposition'] == 'not_selected' else None)
        if disposition is not None:
            decisions.append(_candidate_disposition(root, item, disposition, answers['actor'], answers['reason']))
            displayed[number - 1]['evaluation'] = operations.candidate_state(root, item['run'], item['candidate'])
    snapshot = {'binding': draft['binding'], 'answer': answers}
    file = directory / ('candidate-comparison-' + c.content_id(snapshot) + '.json')
    if not file.exists():
        c.atomic(file, c.encoded(snapshot))
    entry['evidence']['comparison'] = {'file': _relative(root, file), 'sha256': c.sha256_file(file),
        'dispositions': decisions}
    if use is None:
        record['context']['candidates'] = displayed
        reason = ('No candidate was kept. The reviewed inputs and nonselection are retained; revise the exact '
                  'source or change this decision without sending another request.' if not keep else
                  'The shortlist is retained. Choose one kept candidate for this destination or revise the work.')
        _waiting(entry, 'selection', record, reason=reason)
        return None
    return binding[use - 1]


def _single_candidate_choice(draft: dict) -> None:
    draft['choices']['candidate_decision'] = {'use': True, 'actor': None}
    draft['answer_contract']['fields']['candidate_decision'] = (
        'The existing use is selected when use is true. To keep no candidate, set use false and give '
        'the actual deciding actor; the existing reason explains the nonselection. '
        'No approval or adoption is implied by nonselection.')


def _curate(root: Path, directory: Path, entry: dict, source: dict, destination: dict, *,
            allow_nonselection: bool = False) -> bool:
    import production_curation
    record = entry['answers'].get('curation')
    draft = (production_curation.draft(root, source, destination) if record is None else
             {'choices': {}, 'binding': record['binding'], **record['context']})
    if record is None and allow_nonselection:
        _single_candidate_choice(draft)
        if entry['evidence'].get('output_counts'):
            draft['result_counts'] = copy.deepcopy(entry['evidence']['output_counts'])
    if record is None and entry['evidence'].get('comparison'):
        comparison = entry['evidence']['comparison']
        path = c.local(root, comparison['file'])
        if c.sha256_file(path) != comparison['sha256']:
            raise ValueError('The retained candidate comparison changed.')
        reason = c.load(path)['answer'].get('reason')
        if isinstance(reason, str) and reason.strip():
            draft['choices']['reason'] = reason
    answers, record = _answer(root, directory, entry, 'curation', draft)
    if answers is None:
        _waiting(entry, 'curation', record, reason='Record the actual choice and approval for this destination once.')
        return False
    if allow_nonselection:
        answers = copy.deepcopy(answers)
        decision = answers.pop('candidate_decision', None)
        c.exact(decision, {'use', 'actor'}, 'candidate decision')
        if type(decision['use']) is not bool:
            raise ValueError('candidate_decision.use must be true or false.')
        if not decision['use']:
            import production_operations as operations
            state = operations.candidate_state(root, source['run'], source['candidate'])
            item = {'run': source['run'], 'candidate': source['candidate'], 'review': state['review']}
            entry['evidence']['nonselection'] = _candidate_disposition(
                root, item, 'not_selected', decision['actor'], answers.get('reason'))
            record['context']['candidate'] = {'run': source['run'], 'candidate': source['candidate'],
                'evaluation': operations.candidate_state(root, source['run'], source['candidate']),
                'revision': {'run': source['run'], 'candidate': source['candidate'],
                    'document_path': 'references/runtime/production-variation.md#input-variants-and-intentional-repeats'}}
            _waiting(entry, 'selection', record, reason='The candidate was not selected. Its review and source remain '
                     'available for revision; change this decision or revise the work without resending.')
            return False
    from catalog_retrieval.runtime import selected_pack_settings
    receipt = production_curation.apply(root, directory / 'curation-records', answers,
        binding=record['binding'], settings=selected_pack_settings() if destination['scope'] == 'catalog' else None)
    entry['evidence']['result'] = receipt
    entry.update(phase='complete', status='complete', current=None)
    return True


def _batch(root: Path, directory: Path, entry: dict, spec: dict, *,
           plan_answers: tuple[Path, dict] | None = None) -> bool:
    import sheet_batch
    state_path = entry['source']['batch']
    report = sheet_batch.advance(root, state_path, unreceived_only=True)
    batch = sheet_batch.load(root, state_path)
    entry.setdefault('panels', {})
    entry['expected_panels'] = list(batch['panels'])
    progressed = False
    waiting = []
    for name, panel in batch['panels'].items():
        if not panel.get('run'):
            continue
        import production_operations as operations
        if not operations.run_dir(root, panel['run'], exists=False).exists():
            # The batch has reserved this identity but its own preparation is
            # unfinished. Preserve that owner's diagnostic and other panels.
            continue
        child = entry['panels'].setdefault(name, {'source': {'run': panel['run']}, 'run': panel['run'],
            'candidate': None, 'phase': 'source', 'status': 'pending', 'answers': {}, 'evidence': {}})
        if child['status'] == 'complete':
            continue
        target = directory / name
        target.mkdir(parents=True, exist_ok=True)
        try:
            if _run(root, target, child, spec, loaded=operations.read_run(root, child['run']),
                    plan_answers=plan_answers):
                progressed = True
                child.pop('diagnostic', None)
                continue
        except (ValueError, OSError, KeyError, TypeError) as exc:
            child['status'] = 'blocked'
            child['diagnostic'] = from_exception(exc, phase='work-plan-panel',
                required_action='Correct this panel through its saved answer or source; other panels remain independent.')
            child.setdefault('current', {})
            if child['current'] is None:
                child['current'] = {}
            child['current']['diagnostic'] = child['diagnostic']
        if child['status'] != 'complete':
            waiting.append((name, child))
    if progressed:
        report = sheet_batch.advance(root, state_path, unreceived_only=True)
        batch = sheet_batch.load(root, state_path)
    if len(entry['panels']) == len(batch['panels']) and all(
            value['status'] == 'complete' for value in entry['panels'].values()):
        entry['evidence']['result'] = {'batch': state_path,
            'panels': {name: value['evidence'] for name, value in entry['panels'].items()}}
        entry.update(phase='complete', status='complete', current=None)
        return True
    if waiting:
        name, child = waiting[0]
        entry.update(phase='batch', status=child['status'], current={'panel': name, **(child.get('current') or {}),
            'other_panels': [{'panel': other, 'phase': value['phase'], 'state': value['status'],
                **{key: value['current'][key] for key in ('answer_file', 'reason') if key in (value.get('current') or {})}}
                for other, value in waiting[1:]]})
        return False
    entry.update(phase='batch', status='pending', current={'batch': state_path, 'report': report,
        'reason': 'The batch continues with reviewed adoption and the resulting reference dependencies.'})
    return False


def _candidate_set(root: Path, directory: Path, entry: dict, spec: dict, *,
                   plan_answers: tuple[Path, dict] | None = None,
                   queue: dict | None = None, outcomes: dict | None = None) -> bool:
    """Review child results independently, then compare the shared candidate set."""
    import production_operations as operations
    prepared_only = spec['result']['scope'] == 'prepared-input'
    waiting = []
    for name, child in entry['quantity_children'].items():
        if child['status'] == 'complete':
            continue
        if outcomes is not None and child['run'] not in outcomes:
            if child['phase'] != 'candidates-reviewed':
                waiting.append((name, child))
            continue
        target = directory / ('candidate-call-' + name)
        target.mkdir(parents=True, exist_ok=True)
        try:
            ready = _run(root, target, child, spec, loaded=operations.read_run(root, child['run']),
                         plan_answers=plan_answers, collect_candidates=not prepared_only,
                         queue=queue, outcomes=outcomes)
            child.pop('diagnostic', None)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            child['status'] = 'blocked'
            child['diagnostic'] = from_exception(exc, phase='work-plan-candidate',
                required_action='Repair this child at its saved answer or exact run; other requests remain independent.')
            child['current'] = {**(child.get('current') or {}), 'diagnostic': child['diagnostic']}
            ready = False
        if not ready:
            waiting.append((name, child))
    if not waiting:
        if prepared_only:
            entry['evidence']['result'] = {'candidate_set': entry['candidate_set'],
                'children': {name: child['evidence'] for name, child in entry['quantity_children'].items()}}
            entry.update(phase='complete', status='complete', current=None)
            return True
        candidates = []
        for child in entry['quantity_children'].values():
            loaded = operations.read_run(root, child['run'])
            candidates.extend((child['run'], row) for row in loaded.rows if row['event'] == 'candidate')
        if not candidates:
            entry.update(phase='recovery', status='blocked', current={
                'reason': 'The completed child requests produced no acquired candidates. Inspect each saved result; '
                          'a new request requires its own authorization.',
                'result_counts': [item for child in entry['quantity_children'].values()
                                  for item in child['evidence'].get('output_counts', [])]})
            return False
        chosen = _compare_candidates(root, directory, entry, candidates, spec['result'],
            result_runs=[child['run'] for child in entry['quantity_children'].values()])
        if chosen is None:
            return False
        entry['candidate'] = chosen['candidate']
        entry['selected_child_run'] = chosen['run']
        source = {'kind': 'production', 'run': chosen['run'], 'candidate': chosen['candidate']}
        return _curate(root, directory, entry, source, spec['result'])
    name, child = waiting[0]
    entry.update(phase='candidate-set', status=child['status'], current={
        **(child.get('current') or {}), 'child': name, 'child_run': child['run'],
        'other_children': [{'child': key, 'run': value['run'], 'phase': value['phase'], 'status': value['status'],
            **{key: value['current'][key] for key in ('answer_file', 'reason', 'host_request')
               if key in (value.get('current') or {})}} for key, value in waiting[1:]]})
    return False


def _restore_finish(root: Path, path: str, state: dict, definition: dict, *,
                    revision: str | None = None) -> bool:
    """Recover a completed task without reopening production or repeating an effect."""
    import work_ledger
    if state['status'] == 'complete' or not all(e['status'] == 'complete' for e in state['items'].values()):
        return False
    task = _task(root, state['task_id'])
    if task.get('production_plan') != path:
        return False
    finished = work_ledger.finished_plan(root, task, state)
    if finished is None:
        return False
    for spec in definition['items']:
        _verify_entry(root, state['items'][spec['name']], spec, state['task_id'])
    if revision is not None:
        work_ledger.restore_finished_task(root, path, state['task_id'], revision, finished)
    scope = 'prepared-input' if all(spec['result']['scope'] == 'prepared-input'
                                    for spec in definition['items']) else 'studio'
    state.update(status='complete', verification={'ok': True, 'scope': scope})
    state.pop('remaining_work', None)
    state.pop('work_input', None)
    state.pop('continuation_observation', None)
    return True


def _finish(root: Path, state: dict, definition: dict, expected: str) -> None:
    import work_ledger
    import validate_studio
    all_prepared = all(entry['status'] != 'blocked' and (entry.get('run') or entry['source'].get('kind') in {'imported', 'sheet'}
        or (entry.get('expected_panels') and set(entry.get('panels', {})) == set(entry['expected_panels'])
            and all(child.get('run') for child in entry['panels'].values()))) for entry in state['items'].values())
    if all_prepared:
        work_ledger.record_plan_stage(root, state['task_id'], 'prepared', state['plan_id'],
            {name: value['evidence'].get('prepared', {'source': value['source']})
             for name, value in state['items'].items()})
    if not all(entry['status'] == 'complete' for entry in state['items'].values()):
        return
    run_finishes = [_verify_entry(root, state['items'][spec['name']], spec, state['task_id'])
                    for spec in definition['items']]
    shortfalls = []
    def find_shortfalls(name, entry):
        # A new input owns its requested count. A later plan explicitly using a
        # retained run may ask only for that existing result, not the earlier count.
        results = entry.get('evidence', {}).get('output_counts', []) if entry['source'].get('choices') else []
        for result in results:
            requested, acquired = result['requested_outputs'], result['acquired_outputs']
            if type(requested) is int and type(acquired) is int and acquired < requested:
                shortfalls.append({'item': name, **copy.deepcopy(result)})
        for panel, child in entry.get('panels', {}).items():
            find_shortfalls(name + '/' + panel, child)
    for name, entry in state['items'].items():
        find_shortfalls(name, entry)
    if shortfalls:
        state['status'] = 'work-required'
        state['remaining_work'] = {'steps': [], 'questions': [], 'blocked_on': [], 'output_shortfalls': shortfalls}
        state.pop('work_input', None)
        return
    work_ledger.record_plan_stage(root, state['task_id'], 'results', state['plan_id'],
        {name: value['evidence'] for name, value in state['items'].items()})
    import studio_activity
    prepared_only = all(spec['result']['scope'] == 'prepared-input' for spec in definition['items'])
    scope = 'prepared-input' if prepared_only else 'studio'
    projection = studio_activity.refresh(root, views={'activity-timeline'} if prepared_only else None)
    errors = validate_studio.validate(root, prepared_input=prepared_only)
    for item in (projection.get('timeline') or {}).get('diagnostics', []):
        errors.append(f"activity timeline: {item['path']}: {item['message']}")
    if errors or not projection.get('ok', True):
        state['verification'] = {'ok': False, 'scope': scope, 'errors': errors, 'projection': projection,
            'required_action': 'Repair the named Studio validation or projection diagnostics, '
                'then follow next_action to retry verification of this same plan. Its formal results are retained.',
            'next_action': action(root, _task(root, state['task_id'])['production_plan'],
                reason='Retry derived views and Studio validation after repairing their reported inputs.')}
        state['status'] = 'verification-required'
        return
    state['verification'] = {'ok': True, 'scope': scope}
    work_ledger.record_plan_stage(root, state['task_id'], 'verified', state['plan_id'], state['verification'])
    work = _task(root, state['task_id'])
    remaining = [step for step in work['steps'] if not step.get('done_at')]
    if remaining:
        directory = c.local(root, work['production_plan']).parent
        state.setdefault('answers', {})
        draft = {'choices': {'steps': {str(row['n']): None for row in remaining}},
            'steps': [{'number': row['n'], 'text': row['text']} for row in remaining],
            'milestones': {'prepared': 'The selected complete inputs are retained.',
                'results': 'Every commissioned result has its independently verified formal record.',
                'verified': 'Those results and the Studio views passed validation.'},
            'instructions': 'Match a step to a milestone only when that result fulfills the step. '
                'Leave independent work null and complete that work through its own owner.'}
        answers, record = _answer(root, directory, state, 'work-steps', draft)
        if answers is not None:
            c.exact(answers, {'steps'}, 'work step answers')
            chosen = {number: stage for number, stage in answers['steps'].items() if stage is not None}
            existing = {**work.get('plan_steps', {}), **chosen}
            work_ledger.bind_plan(root, state['task_id'], work['production_plan'], existing)
            proofs = {'prepared': {name: value['evidence'].get('prepared', {'source': value['source']})
                                  for name, value in state['items'].items()},
                      'results': {name: value['evidence'] for name, value in state['items'].items()},
                      'verified': state['verification']}
            for stage in set(chosen.values()):
                work_ledger.record_plan_stage(root, state['task_id'], stage, state['plan_id'], proofs[stage])
            work = _task(root, state['task_id'])
            remaining = [step for step in work['steps'] if not step.get('done_at')]
        state['work_input'] = {'answer_file': record['file'], **record['context']}
    if remaining or work.get('blocked_on') or any(q['state'] == 'open' for q in work.get('questions', [])):
        state['status'] = 'work-required'
        state['remaining_work'] = {'steps': remaining, 'questions': [q for q in work.get('questions', []) if q['state'] == 'open'],
                                   'blocked_on': work.get('blocked_on')}
        return
    work_ledger.finish_plan(root, state, expected,
        run_finish=run_finishes[0] if len(run_finishes) == 1 else None)
    state['status'] = 'complete'
    state.pop('remaining_work', None)
    state.pop('work_input', None)


def _verify_comparison(root: Path, entry: dict, spec: dict, children: dict, task_id: str) -> None:
    """Verify one retained comparison against the exact runs and formal decisions."""
    import production_operations as operations
    comparison = entry['evidence'].get('comparison') or {}
    file = c.local(root, comparison.get('file'))
    if c.sha256_file(file) != comparison.get('sha256'):
        raise ValueError('The retained candidate comparison changed.')
    snapshot = c.load(file)
    bound, answer = snapshot['binding']['candidates'], snapshot['answer']
    kept = answer['keep']
    use = answer['use']
    selected_run = entry.get('selected_child_run', entry['run'])
    if (type(use) is not int or use not in kept or not 1 <= use <= len(bound) or
            bound[use - 1]['run'] != selected_run or bound[use - 1]['candidate'] != entry.get('candidate')):
        raise ValueError('The selected use differs from the retained candidate comparison.')
    if snapshot['binding']['destination'] != spec['result']:
        raise ValueError('The candidate comparison belongs to another destination.')
    if snapshot['binding']['results'] != entry['evidence'].get('output_counts', []):
        raise ValueError('The retained candidate counts differ from the comparison.')
    actual = set()
    for run, child in children.items():
        loaded = _require_run_source(root, child, task_id)
        if loaded.prepared['task']['task_id'] != task_id:
            raise ValueError('A compared candidate belongs to another work task.')
        actual.update((run, row['sha256']) for row in loaded.rows if row['event'] == 'candidate')
    named = [(item['run'], item['candidate']) for item in bound]
    if len(set(named)) != len(named) or set(named) != actual:
        raise ValueError('The comparison does not contain the complete actual candidate set.')
    for result in snapshot['binding']['results']:
        if result['run'] not in children or result['event_type'] not in {'dispatch-results', 'execution-result'}:
            raise ValueError('A candidate-count result belongs to another input.')
        loaded = operations.read_run(root, result['run'])
        if result != _result_counts(root, result['run'], loaded):
            raise ValueError('The candidate counts differ from the execution status and result evidence.')
    for item in bound:
        if item['run'] not in children:
            raise ValueError('The comparison names a candidate from another input.')
        loaded = _require_run_source(root, children[item['run']], task_id)
        if loaded.prepared['task']['task_id'] != task_id:
            raise ValueError('A compared candidate belongs to another work task.')
        operations.find(loaded.rows, 'candidate', item['candidate'])
        review = operations.find(loaded.rows, 'review', item['review'])
        if review['data']['candidate'] != item['candidate']:
            raise ValueError('A comparison review belongs to another candidate.')
    rejected = {(item['run'], item['candidate']) for number, item in enumerate(bound, 1) if number not in kept}
    recorded = set()
    for item in comparison.get('dispositions', []):
        if item['run'] not in children:
            raise ValueError('A comparison disposition belongs to another input.')
        loaded = operations.read_run(root, item['run'])
        event = operations.find(loaded.rows, 'disposition', item['event'])
        if (event['data']['disposition']['candidate'] != item['candidate'] or
                event['data']['disposition']['disposition'] != item['disposition']):
            raise ValueError('A retained comparison disposition changed.')
        if item['disposition'] == 'not_selected':
            recorded.add((item['run'], item['candidate']))
    if rejected != recorded:
        raise ValueError('The retained nonselection records do not match the comparison.')
    record = entry.get('answers', {}).get('curation')
    if record is None or record['binding']['source'] != {
            'kind': 'production', 'run': selected_run, 'candidate': entry.get('candidate')}:
        raise ValueError('The candidate set lacks its exact selected use.')


def _verify_entry(root: Path, entry: dict, spec: dict, task_id: str | None = None) -> dict | None:
    """Verify the item and return its exact direct finish identity when equivalent."""
    scope = spec['result']['scope']
    if entry.get('quantity_children'):
        from candidate_preparation import recover_partition
        report = recover_partition(root, entry['run'], prepare_missing=False)
        if {str(row['child']): row['run'] for row in report['children']} != {
                name: child['run'] for name, child in entry['quantity_children'].items()}:
            raise ValueError('candidate-set plan does not name its exact prepared children')
        if scope == 'prepared-input':
            for child in entry['quantity_children'].values():
                _verify_entry(root, child, spec, task_id)
            return
        children = {child['run']: child for child in entry['quantity_children'].values()}
        _verify_comparison(root, entry, spec, children, task_id)
        record = entry['answers']['curation']
        import production_curation
        directory = c.local(root, record['file']).parent / 'curation-records'
        result = production_curation.verify(root, directory, binding=record['binding'])
        entry['current_use'] = result['current_use']
        return
    if 'panels' in entry:
        import sheet_batch
        panels = sheet_batch.load(root, entry['source']['batch'])['panels']
        if set(panels) != set(entry['panels']) or any(
                panel.get('run') != entry['panels'][name].get('run') for name, panel in panels.items()):
            raise ValueError('Verify every actual batch panel and its retained run before completing the work.')
        for child in entry['panels'].values():
            _verify_entry(root, child, spec, task_id)
        return
    loaded = None
    if entry.get('run') is not None and task_id is not None:
        loaded = _require_run_source(root, entry, task_id)
    if entry.get('evidence', {}).get('output_counts'):
        if loaded is None:
            import production_operations as operations
            loaded = operations.read_run(root, entry['run'])
        if entry['evidence']['output_counts'] != [_result_counts(root, entry['run'], loaded)]:
            raise ValueError('The retained output counts differ from execution status.')
    record = entry.get('answers', {}).get('curation')
    if record is not None:
        if entry['evidence'].get('comparison'):
            _verify_comparison(root, entry, spec, {entry['run']: entry}, task_id)
        import production_curation
        directory = c.local(root, record['file']).parent / 'curation-records'
        result = production_curation.verify(root, directory, binding=record['binding'])
        entry['current_use'] = result['current_use']
        if (scope in {'delivery-only', 'studio-slot'} and result['scope'] == scope
                and loaded is not None and loaded.prepared['task']['task_id'] == task_id
                and result['source'] == {'kind': 'production', 'run': entry['run'], 'candidate': entry['candidate']}
                and 'slot_use' not in result['result']):
            completion = next((row for row in loaded.rows if row['event'] == 'completion'), None)
            selected = result['result']['selection']['selection']
            if (completion is not None and completion['data']['scope'] == scope
                    and completion['data'].get('selection') == selected):
                import production_operations as operations
                import work_ledger
                completion = operations.verify_completion(root, entry['run'], task_id)
                return work_ledger._finish_identity(entry['run'], 'production-result', completion)
        return
    if entry.get('run'):
        import production_operations as operations
        if loaded is None:
            loaded = operations.read_run(root, entry['run'])
        owner = loaded.prepared['task']['task_id']
        if scope == 'prepared-input':
            import work_ledger
            evidence = work_ledger._prepared_input_evidence(loaded)
            if owner == task_id:
                return work_ledger._finish_identity(entry['run'], scope, evidence)
        else:
            completion = operations.verify_completion(root, entry['run'], owner)
            recorded = entry['evidence'].get('result', {}).get('completion') or {}
            if (scope == 'save' and owner == task_id and completion['data']['scope'] == 'authored'
                    and recorded.get('sha256') == completion['sha256']):
                destination = spec['result'].get('path')
                if destination is not None:
                    receipt = completion['data']['delivery']
                    if receipt is None or operations.find(loaded.rows, 'authored-delivery', receipt)[
                            'data']['delivery'].get('path') != destination:
                        return
                import work_ledger
                return work_ledger._finish_identity(entry['run'], 'production-result', completion)
        return
    raise ValueError('Completed work lacks a formal result to verify.')


def _observe_continuation(root: Path, state: dict, *, items=()) -> None:
    """Compare current navigation and named editable owners without authorizing work.

    This bounded diagnostic does not reacquire media or the complete prepared
    publication. Their independent effect-boundary checks remain authoritative.
    """
    files, entries, unavailable = {}, [], []

    def acquire(path):
        if not isinstance(path, str) or path in files:
            return None
        try:
            raw = c.read(c.local(root, path))
            files[path] = c.digest(raw)
            return raw
        except (OSError, ValueError) as exc:
            unavailable.append({'file': path, 'message': str(exc)})
            return None

    def observe(entry: dict, path: list[str]) -> None:
        source = entry.get('source') or {}
        current = entry.get('current') or {}
        entries.append({'path': path, **{key: entry.get(key) for key in
            ('source', 'run', 'candidate', 'phase', 'status', 'evidence')},
            'diagnostic': entry.get('diagnostic'), 'answer_file': current.get('answer_file')})
        acquire(source.get('batch'))
        choices = source.get('choices')
        if choices:
            acquire(choices)
            context_path = (Path(choices).parent / 'context.json').as_posix()
            raw = acquire(context_path)
            if raw is not None:
                try:
                    context = c.decode(raw)
                    acquire((context.get('authoring_work') or {}).get('basis'))
                except (ValueError, AttributeError, TypeError) as exc:
                    unavailable.append({'file': context_path, 'message': str(exc)})
        acquire(current.get('answer_file'))
        for name, child in (entry.get('panels') or {}).items():
            observe(child, [*path, 'panels', name])
        for name, child in (entry.get('quantity_children') or {}).items():
            observe(child, [*path, 'quantity_children', name])

    for name, entry in state['items'].items():
        if not items or name in items:
            observe(entry, ['items', name])
    work_answer = (state.get('work_input') or {}).get('answer_file')
    acquire(work_answer)
    previous = state.get('continuation_observation') or {}
    signature = c.content_id({'state': state['status'], 'items': entries, 'files': files,
        'work_answer': work_answer, 'remaining_work': state.get('remaining_work'),
        'verification': state.get('verification')})
    comparable = not unavailable and not previous.get('unavailable')
    same = (signature == previous['signature']) if comparable and previous.get('signature') else None
    state['continuation_observation'] = {'signature': signature,
        **({'observed_items': list(items)} if items else {}),
        'unchanged_since_previous': same, 'tracked_files': sorted(files), 'unavailable': unavailable,
        'meaning': ('The compared plan state and named editable owners have not changed since the previous advance. '
                    'Follow the current repair or answer before repeating the same attempt.' if same else
                    'The comparison covers the reported plan state and named editable owners only.'),
        'scope': 'Current choices, context, work basis, batch state and every panel answer, plus each selected '
                 'source/run/candidate/phase/state and recorded evidence, the current work answer, '
                 'remaining work and verification findings. '
                 'Media, external files and provider state are checked independently by their operation owners.'}


def _project(root: Path, path: str, state: dict, definition: dict, *, observation_current: bool = False,
             items=(), jobs: int = 1) -> dict:
    from production_report_view import present, diagnostic
    from operation_context import current
    operation = current()
    if operation is not None:
        operation.link(plan_id=state.get('plan_id'), plan_file=path, task=state['task_id'])
        operation.event('plan_continuation', plan_id=state.get('plan_id'), plan_file=path,
            task_id=state['task_id'], state=state['status'],
            unchanged_since_previous=((state.get('continuation_observation') or {}).get('unchanged_since_previous')
                                      if observation_current else None),
            items=[{
                'name': name, 'phase': entry['phase'], 'state': entry['status'],
                'choices': entry.get('source', {}).get('choices'), 'run': entry.get('run'),
                'answer_file': (entry.get('current') or {}).get('answer_file')}
                for name, entry in state['items'].items()])

    def diagnostic_view(value: dict, pointer: str) -> dict:
        import sys
        shown = diagnostic(value)
        if items and shown.get('plan') == path and shown.get('plan_continuation'):
            shown = {**shown, 'plan_continuation': action(root, path, items=items, jobs=jobs)}
        owner = path + '#' + pointer

        def locate(item):
            if isinstance(item, dict):
                for key, child in item.items():
                    if key == 'full_report' and isinstance(child, str) and (
                            child == 'full_report' or child.startswith('full_report#')):
                        item[key] = owner + child[len('full_report'):].removeprefix('#')
                    else:
                        locate(child)
            elif isinstance(item, list):
                for child in item:
                    locate(child)

        locate(shown)
        shown['full_report'] = owner
        shown['full_report_action'] = {'command': 'read-report',
            'argv': [sys.executable, '-m', 'json.tool', str(root / path)],
            'reason': 'Read the retained plan and the exact diagnostic at its displayed JSON pointer.'}
        return shown

    def current_view(entry: dict, number: int, name: str) -> dict:
        current = copy.deepcopy(entry['current'])
        if items:
            for key in ('next_action', 'refresh_action'):
                old = current.get(key) or {}
                if old.get('command') in {'advance', 'plan'} and path in old.get('argv', []):
                    current[key] = action(root, path, command=old['command'], reason=old.get('reason'),
                                          items=(name,), jobs=jobs)
        current['run'] = entry.get('run')
        if entry.get('source', {}).get('choices'):
            current['choices'] = entry['source']['choices']
        # Owners retain the complete reports, while a resumed plan exposes the
        # current judgment through the same projection as their public command.
        # Rebase local action pointers because each report is embedded here.
        for key, command in (('inspection', 'inspect-inputs'), ('workspace', 'workspace'),
                             ('status', 'status'), ('compilation', 'check'), ('report', 'sheet-batch')):
            report = current.get(key)
            if not isinstance(report, dict):
                continue
            if key == 'report' and not isinstance(report.get('panels'), dict):
                continue
            compact = present(root, report, command=command,
                run=report.get('run') or entry.get('run'),
                choices=(current.get('choices') or entry.get('source', {}).get('choices'))
                        if command in {'inspect-inputs', 'check'} else None)
            prefix = '#/items/' + str(number) + '/current/' + key

            def rebase(value):
                if isinstance(value, dict):
                    for name, child in value.items():
                        if name == 'action_ref' and isinstance(child, str) and child.startswith('#/'):
                            value[name] = prefix + child[1:]
                        else:
                            rebase(child)
                elif isinstance(value, list):
                    for child in value:
                        rebase(child)

            rebase(compact)
            current[key] = compact
            if (key == 'workspace' and 'requirements' in current
                    and current['requirements'] == report.get('authorization_requirements')):
                current['requirements'] = {
                    'owner': prefix + '/authorization_requirements',
                    'full_report': (compact['full_report'] + '#/authorization_requirements'
                                    if compact.get('full_report') else prefix + '/complete_report/authorization_requirements'),
                    'meaning': 'The current authorization requirements appear once in the workspace.'}
            if key == 'workspace' and 'criteria' in current:
                criteria_pointer = '/basis/criteria' if 'basis' in compact else '/criteria'
                if current['criteria'] == (compact.get('basis') or compact).get('criteria'):
                    current['criteria'] = {'owner': prefix + criteria_pointer,
                        'meaning': 'Every current criterion appears once in this review workspace.'}
            if (key == 'inspection' and 'unresolved' in current
                    and current['unresolved'] == (report.get('authoring_stage') or {}).get('unresolved')):
                current['unresolved_summary'] = {'total': len(current.pop('unresolved')),
                    'owner': prefix + '/authoring_stage',
                    'meaning': 'Current unresolved findings appear in the inspection diagnostic index.'}
        if isinstance(current.get('diagnostic'), dict):
            current['diagnostic'] = diagnostic_view(current['diagnostic'],
                '/items/' + name.replace('~', '~0').replace('/', '~1') + '/current/diagnostic')
        compilation = current.get('compilation') or {}
        if entry.get('status') == 'blocked' and compilation.get('publishable') is False:
            current.pop('unresolved', None)
            current['unresolved_summary'] = {
                'total': len([row for row in compilation.get('diagnostics', [])
                              if row.get('severity', 'error') == 'error']),
                'owner': '#/items/' + str(number) + '/current/compilation/diagnostics',
                'meaning': 'Publication findings belong to the failed compilation, independently of structural stage readiness.'}
            current['reason'] = 'Resolve the failed compilation at its named input fields, check the current choices, then advance this plan.'
        return current

    selected = {name: value for name, value in state['items'].items() if not items or name in items}
    recovery = publication_recovery(root, path, {**state, 'items': selected})
    next_actions = recovery['next_actions']
    continuation = action(root, path, items=items, jobs=jobs)
    result = {'ok': state['status'] not in {'blocked', 'verification-required'}, 'plan': path,
        'task_id': state['task_id'], 'state': state['status'],
        'next_action': ({**next_actions[0], **({'alternatives': next_actions[1:]} if len(next_actions) > 1 else {})}
                        if next_actions else None if state['status'] == 'complete' else continuation)}
    if items:
        result['selected_items'] = list(items)
        result['other_items'] = [{'name': name, 'state': value['status'], 'phase': value['phase']}
            for name, value in state['items'].items() if name not in selected]
        if state['status'] == 'blocked':
            result['ok'] = all(value['status'] != 'blocked' for value in selected.values())
        if (result['other_items'] and all(value['status'] == 'complete' for value in selected.values())
                and any(value['state'] != 'complete' for value in result['other_items'])):
            result['next_action'] = None
            result['required_action'] = ('Selected items are complete. Continue the unfinished items of this plan '
                                         'with advance --item NAME.')
    if next_actions:
        result['required_action'] = 'Resolve the listed publication findings in their named inputs; check each changed input before continuing this plan.'
        result['blockers'] = [{key: value[key] for key in
            ('item', 'choices', 'code', 'phase', 'file', 'pointer', 'message', 'required_action', 'full_report') if key in value}
            for value in recovery['diagnostics']]
        result['plan_continuation'] = continuation
    result.update(items=[], verification=copy.deepcopy(state.get('verification')))
    if state.get('continuation_observation'):
        result['continuation_observation'] = {**copy.deepcopy(state['continuation_observation']),
            'observed_now': observation_current}
    for spec in definition['items']:
        if spec['name'] not in selected:
            continue
        number = len(result['items'])
        entry = selected[spec['name']]
        shown = {'name': spec['name'], 'result': spec['result'], 'phase': entry['phase'],
                 'state': entry['status'], 'run': entry.get('run')}
        if entry.get('source'):
            shown['source'] = copy.deepcopy(entry['source'])
        if entry.get('source_history'):
            shown['previous_sources'] = [copy.deepcopy(value['source']) for value in entry['source_history']]
        if entry.get('current_use'):
            shown['current_use'] = entry['current_use']
        if entry.get('evidence', {}).get('output_counts'):
            shown['result_counts'] = copy.deepcopy(entry['evidence']['output_counts'])
        if entry.get('current'):
            shown['current'] = current_view(entry, number, spec['name'])
        if entry.get('diagnostic'):
            shown['diagnostic'] = diagnostic_view(entry['diagnostic'],
                '/items/' + spec['name'].replace('~', '~0').replace('/', '~1') + '/diagnostic')
        result['items'].append(shown)
    if state.get('remaining_work'):
        # The remaining judgments belong to the whole task. Return to that
        # owner only after every selected and unselected item is complete.
        if items and all(item['status'] == 'complete' for item in state['items'].values()):
            result['next_action'] = action(root, path)
        result['remaining_work'] = copy.deepcopy(state['remaining_work'])
        result['required_action'] = (
            'The requested number of candidates was not acquired. The selected result and actual counts are retained; '
            'revise the work or arrange any further generation under its own authorization.'
            if state['remaining_work'].get('output_shortfalls') else
            'Finish the listed independent work. Bind a step to prepared, results or verified '
            'only when that recorded result actually fulfills its meaning.')
        if state.get('work_input'):
            result['current'] = copy.deepcopy(state['work_input'])
    return result


@read_context.operation
def inspect(root: Path, path: str | None = None, *, items=None) -> dict:
    path = path or _current_path(root)
    if path is None:
        return _request_template(root)
    _, state, definition = _load(root, path)
    items = _selection(state, items)
    if _restore_finish(root, path, state, definition):
        return _project(root, path, state, definition, items=items)
    for spec in definition['items']:
        if items and spec['name'] not in items:
            continue
        entry = state['items'][spec['name']]
        if entry['status'] == 'complete':
            _verify_entry(root, entry, spec, state['task_id'])
    return _project(root, path, state, definition, items=items)


def _renew_answer(root: Path, directory: Path, entry: dict, key: str, draft: dict) -> None:
    previous = entry['answers'][key]
    history = entry.setdefault('answer_history', {}).setdefault(key, [])
    history.append(copy.deepcopy(previous))
    filename = directory / (key + '-revision-' + str(len(history) + 1) + '.json')
    choices = copy.deepcopy(draft['choices'])
    if 'reason' in choices:
        choices['reason'] = ''
    filename = _open_answer(filename, choices)
    record = {'file': _relative(root, filename), 'initial_sha256': c.content_id(choices),
        'binding': copy.deepcopy(draft.get('binding')), 'context': {
            name: copy.deepcopy(value) for name, value in draft.items() if name not in {'choices', 'binding'}}}
    record['context']['previous_answer'] = previous['file']
    if key == 'execution':
        record['records_directory'] = _relative(root,
            directory / 'execution-records' / 'revisions' / c.content_id(record['binding']))
    entry['answers'][key] = record
    _waiting(entry, key, record,
             reason='Assess the current displayed conditions. The previous answer and committed records are retained.')
    entry.pop('diagnostic', None)
    from operation_context import current
    operation = current()
    if operation is not None:
        operation.event('judgment_superseded', answer_file=previous['file'],
                        successor_answer_file=record['file'], phase=key)
        operation.event('judgment_pending', answer_file=record['file'], phase=key)


def _refresh_entry(root: Path, directory: Path, entry: dict, spec: dict, *, task_id: str, path: str) -> None:
    if entry['status'] == 'complete':
        return
    if entry.get('quantity_children'):
        for name, child in entry['quantity_children'].items():
            _refresh_entry(root, directory / ('candidate-call-' + name), child, spec,
                           task_id=task_id, path=path)
        waiting = [(name, child) for name, child in entry['quantity_children'].items()
                   if child.get('status') != 'complete' and child.get('current')]
        if waiting:
            name, child = waiting[0]
            entry.update(phase='candidate-set', status=child['status'], current={
                **child['current'], 'child': name, 'child_run': child['run'],
                'other_children': [{'child': other, 'run': value['run'], 'phase': value['phase'],
                    'status': value['status'], **{key: value['current'][key]
                        for key in ('answer_file', 'reason', 'host_request')
                        if key in (value.get('current') or {})}}
                    for other, value in waiting[1:]]})
            return
        if 'curation' not in entry.get('answers', {}):
            return
    if 'panels' in entry:
        for name, child in entry['panels'].items():
            _refresh_entry(root, directory / name, child, spec, task_id=task_id, path=path)
        waiting = [(name, child) for name, child in entry['panels'].items() if child.get('current')]
        if waiting:
            name, child = waiting[0]
            entry.update(phase='batch', status=child['status'], current={'panel': name, **child['current']})
        return
    source = entry['source']
    if source.get('choices') or entry.get('run'):
        import production_operations as operations
        authoring = entry['phase'] in {'source', 'authoring'}
        if authoring:
            # The old report belongs to an earlier read. Even a failed refresh
            # must not present its old stage, diagnostics or installed actions.
            entry['current'] = {key: source[key] for key in ('choices', 'run') if key in source}
        run = entry.get('run')
        reserved = entry.get('reserved_run')
        if run is None and reserved and operations.run_dir(root, reserved, exists=False).exists():
            # Refresh selects only a fully registered, readable publication.
            # Recovery may compile or register a run and belongs to advance.
            loaded = _require_run_source(root, {**entry, 'run': reserved}, task_id)
            run = entry['run'] = loaded.prepared['run']
            entry.pop('publication_ready', None)
            entry['evidence']['prepared'] = {'run': run}
        elif run is not None:
            loaded = _require_run_source(root, entry, task_id)
        if run is None:
            if authoring:
                _input(root, directory, entry, spec, advance=False, task_id=task_id)
                entry.pop('diagnostic', None)
            return
        if authoring:
            entry.update(phase='source', status='pending', current={
                'run': run, 'input_sha256': loaded.prepared['input_sha256'],
                'execution': loaded.prepared['task']['execution'],
                'reason': 'The verified saved input is selected. Advance this plan to continue its commissioned result.',
                'next_action': action(root, path, items=(spec['name'],))})
            entry.pop('diagnostic', None)
            return
    record = entry['answers'].get('curation')
    if record is not None:
        import production_curation as curation
        records = directory / 'curation-records'
        progress = curation._directory(records, record['binding']) / 'progress.json'
        if progress.exists():
            if entry['status'] != 'blocked':
                return
            draft = curation.reassess(root, records, binding=record['binding'])
        else:
            draft = curation.draft(root, record['binding']['source'], spec['result'])
            if draft['binding'] == record['binding']:
                return
        if 'candidate_decision' in (record.get('context', {}).get('answer_contract', {}).get('fields') or {}):
            _single_candidate_choice(draft)
        _renew_answer(root, directory, entry, 'curation', draft)
        return
    record = entry['answers'].get('execution')
    if record is not None:
        import production_operations as operations
        import production_work_execution
        loaded = operations.read_run(root, entry['run'])
        if any(row['event'] in {'dispatch-claim', 'external-claim'} for row in loaded.rows):
            return
        draft = production_work_execution.draft(root, entry['run'])
        before, after = copy.deepcopy(record['binding']), copy.deepcopy(draft['binding'])
        # An existing grant needs its exact terms. Adding a missing grant
        # also needs the current predecessor for its conditional write.
        if not before['missing_operations'] and not after['missing_operations']:
            before.pop('authority', None)
            after.pop('authority', None)
        if before != after:
            _renew_answer(root, directory, entry, 'execution', draft)


@read_context.operation
def refresh(root: Path, path: str, *, items=None) -> dict:
    """Read current inputs and answer bindings without preparing or applying effects."""
    update = _PlanUpdate(root, path, items=items)
    items = update.items
    file, state, definition = update.file, update.state, update.definition
    if _task(root, state['task_id']).get('production_plan') != path:
        return inspect(root, path, items=items)
    from catalog_retrieval.runtime import using_pack_runtime
    if _restore_finish(root, path, state, definition, revision=update.expected):
        update.save()
        return _project(root, path, state, definition, items=items)
    with using_pack_runtime(_runtime(state['runtime'])):
        _recover_draft_continuations(root, path, state, items=items)
        for spec in definition['items']:
            if items and spec['name'] not in items:
                continue
            entry = state['items'][spec['name']]
            if entry['status'] == 'complete':
                _verify_entry(root, entry, spec, state['task_id'])
            else:
                try:
                    _refresh_entry(root, file.parent / spec['name'], entry, spec,
                                   task_id=state['task_id'], path=path)
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    from cli_invocation import shown
                    continuation = action(root, path, items=items)
                    entry['status'] = 'blocked'
                    entry['diagnostic'] = from_exception(exc, phase='work-plan',
                        file=entry['source'].get('choices') or path,
                        required_action='Correct the reported current input, then run ' + shown(continuation['argv']) + '.')
                    entry['diagnostic'].update(plan=path, plan_continuation=continuation,
                        current_owner={'choices': entry['source'].get('choices'),
                            'task_id': state['task_id'], 'run': entry.get('run'),
                            'reserved_run': entry.get('reserved_run'), 'phase': entry['phase']})
                    if (entry.get('reserved_run') and entry.get('run') is None
                            and entry['diagnostic']['code'] == 'RUN_NOT_REGISTERED'):
                        entry['diagnostic']['required_action'] = ('Run ' + shown(continuation['argv'])
                            + ' to recover this plan\'s reserved publication; correct any publication diagnostic '
                            'that operation reports. Refresh retains the reservation without publishing it.')
        if any(entry['status'] == 'blocked' for entry in state['items'].values()):
            state['status'] = 'blocked'
        elif state['status'] == 'blocked':
            state['status'] = 'active'
        update.save()
        return _project(root, path, state, definition, items=items)


@read_context.operation
def advance(root: Path, path: str | None = None, *, answer_file: str | None = None,
            answer=_NO_ANSWER, items=None, jobs: int = 1) -> dict:
    root = c._root(root)
    if type(jobs) is not int or jobs < 1:
        raise ValueError('Use a positive integer for --jobs.')
    if (answer_file is None) != (answer is _NO_ANSWER):
        raise ValueError('Use --answer-file and --answer-json together for one current pending answer.')
    if answer is not _NO_ANSWER and not isinstance(answer, dict):
        raise ValueError('The inline answer must be a complete JSON object; use the current answer_file as its contract.')
    path = path or _current_path(root)
    if path is None:
        if answer_file is not None or items:
            raise ValueError('There is no selected plan. Inspect or create its plan before selecting items or answers.')
        return _request_template(root)
    update = _PlanUpdate(root, path, items=items)
    items = update.items
    file, state, definition = update.file, update.state, update.definition
    from catalog_retrieval.runtime import using_pack_runtime
    if _restore_finish(root, path, state, definition, revision=update.expected):
        update.save()
        return _project(root, path, state, definition, items=items)
    with using_pack_runtime(_runtime(state['runtime'])):
        if answer_file is not None:
            pending = set()
            records = {}

            def remember(owner):
                for record in owner.get('answers', {}).values():
                    records[record['file']] = record

            def current_answers(item):
                if item.get('status') == 'complete':
                    return
                remember(item)
                current = item.get('current') or {}
                if current.get('answer_file'):
                    pending.add(current['answer_file'])
                for panel in (item.get('panels') or {}).values():
                    current_answers(panel)
                for child in (item.get('quantity_children') or {}).values():
                    current_answers(child)
            remember(state)
            for name, item in state['items'].items():
                if not items or name in items:
                    current_answers(item)
            if not items and state.get('status') == 'work-required' and (state.get('work_input') or {}).get('answer_file'):
                pending.add(state['work_input']['answer_file'])
            if state.get('status') == 'complete' or answer_file not in pending:
                raise ValueError('The selected file is not a current pending answer of this plan. '
                                 'Inspect the plan and use its exact current answer_file.')
            if _task(root, state['task_id']).get('production_plan') != path:
                raise ValueError('This historical plan belongs to earlier work. Continue the current task\'s bound plan.')
            target = c.local(root, answer_file)
            record = records.get(answer_file)
            before = (record.get('observed_sha256', record['initial_sha256']) if record is not None
                      else c.content_id(c.load(target)))
            with task_update(root):
                update.check()
                current = c.content_id(c.load(target))
                if current != c.content_id(answer):
                    if current != before:
                        raise ProductionError('INPUT_CONSISTENCY_ERROR',
                            'The pending answer changed since the plan last read it. The saved answer is retained.',
                            phase='work-plan', file=answer_file, next_action=action(root, path, command='plan', items=items),
                            required_action='Inspect the saved answer and edit it in place if needed. '
                                'Continue with advance without inline answer arguments.')
                    _save(target, answer)
        if state['status'] == 'complete':
            for spec in definition['items']:
                if items and spec['name'] not in items:
                    continue
                _verify_entry(root, state['items'][spec['name']], spec, state['task_id'])
            return _project(root, path, state, definition, items=items)
        if _task(root, state['task_id']).get('production_plan') != path:
            raise ValueError('This historical plan belongs to earlier work. Continue the current task\'s bound plan.')
        _recover_draft_continuations(root, path, state, items=items)
        queue = {} if jobs > 1 else None

        def progress(spec, *, outcomes=None):
            if items and spec['name'] not in items:
                return
            entry = state['items'][spec['name']]
            if entry['status'] == 'complete':
                return
            if any(state['items'][name]['status'] != 'complete' for name in spec['after']):
                entry.update(phase='dependency', status='pending', current={'waiting_for': spec['after']})
                return
            directory = file.parent / spec['name']
            directory.mkdir(parents=True, exist_ok=True)
            try:
                if outcomes is None:
                    with timed_stage('plan-source', sync_at_exit=False):
                        _new_source(root, directory, entry, spec, state['task_id'], plan_items=state['items'])
                if 'batch' in entry['source']:
                    _batch(root, directory, entry, spec, plan_answers=(file.parent, state))
                elif entry['source'].get('kind') in {'imported', 'sheet'}:
                    _curate(root, directory, entry, entry['source'], spec['result'])
                else:
                    if outcomes is None:
                        _recover_prepared(root, entry, state['task_id'])
                    if entry.get('run') is None:
                        with timed_stage('plan-input', sync_at_exit=False):
                            ready = _input(root, directory, entry, spec, advance=True, task_id=state['task_id'])
                        update.save()
                        if not ready:
                            return
                        _publish(root, entry)
                        update.save()
                    if entry.get('quantity_children'):
                        _candidate_set(root, directory, entry, spec, plan_answers=(file.parent, state),
                                       queue=queue, outcomes=outcomes)
                    else:
                        loaded = _require_run_source(root, entry, state['task_id'])
                        _run(root, directory, entry, spec, loaded=loaded, plan_answers=(file.parent, state),
                             queue=queue, outcomes=outcomes)
                entry.pop('diagnostic', None)
            except _PlanChanged:
                raise
            except (ValueError, OSError, KeyError, TypeError) as exc:
                from production_diagnostics import CompilationError
                from cli_invocation import shown
                entry['status'] = 'blocked'
                continuation = action(root, path, items=items, jobs=jobs)
                owner_file = ((entry.get('current') or {}).get('answer_file')
                              or entry.get('source', {}).get('choices') or path)
                entry['diagnostic'] = from_exception(exc, phase='work-plan',
                    file=owner_file,
                    required_action='Correct the current owner at ' + owner_file + ', then run '
                                    + shown(continuation['argv']) + '. '
                                    'For changed approval, review or placement, use refresh_action to assess '
                                    'the current basis while preserving committed effects.')
                entry['diagnostic'].update(plan=path, plan_continuation=continuation,
                    current_owner={'choices': entry.get('source', {}).get('choices'),
                        'answer_file': (entry.get('current') or {}).get('answer_file'),
                        'task_id': state['task_id'], 'run': entry.get('run'), 'phase': entry['phase']})
                entry.setdefault('current', {})
                if entry['current'] is None:
                    entry['current'] = {}
                if isinstance(exc, CompilationError):
                    entry['current']['compilation'] = copy.deepcopy(exc.report)
                    entry.pop('publication_ready', None)
                    entry['current']['reason'] = ('Resolve the failed compilation at its named input fields, '
                        'check the current choices, then advance this plan.')
                    if entry['diagnostic'].get('file') is None:
                        entry['diagnostic']['file'] = owner_file
                entry['current']['refresh_action'] = action(root, path, command='plan', items=items,
                    reason='Refresh changed current judgments while retaining the previous answer and effects.')
            update.save()

        for spec in definition['items']:
            progress(spec)

        if queue:
            import production_work_execution
            # Only the execution boundary runs in parallel. The plan owner
            # serializes authored decisions, publications, reviews and placement.
            update.check()
            with timed_stage('plan-dispatch', sync_at_exit=False):
                outcomes = production_work_execution.dispatch_many(root, queue, jobs)
            with read_context.public_call(fresh=True):
                for spec in definition['items']:
                    entry = state['items'][spec['name']]
                    runs = ([child['run'] for child in entry['quantity_children'].values()]
                            if entry.get('quantity_children') else [entry.get('run')])
                    if any(run in outcomes for run in runs):
                        progress(spec, outcomes=outcomes)
        with timed_stage('plan-verification', sync_at_exit=False):
            _finish(root, state, definition, update.expected)
        if state['status'] != 'complete' and any(entry['status'] == 'blocked' for entry in state['items'].values()):
            state['status'] = 'blocked'
        elif state['status'] == 'blocked':
            state['status'] = 'active'
        with timed_stage('plan-observation', sync_at_exit=False):
            _observe_continuation(root, state, items=items)
        with timed_stage('plan-publication', sync_at_exit=False):
            update.save()
        return _project(root, path, state, definition, observation_current=True, items=items, jobs=jobs)
