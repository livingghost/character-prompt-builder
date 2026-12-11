"""Continue one saved-input trial through preparation, authority and capture.

The iteration directory names one future run. Repeating the command resumes
that run; choosing a new directory requests another trial. Authoring, permission,
execution and reception remain with their existing validators and owners.
"""
from __future__ import annotations

import copy
from pathlib import Path

import execution_contract as c
from production_diagnostics import CompilationError, ProductionError


def _save(path: Path, value: dict) -> None:
    c.atomic(path, c.encoded(value), replace=True)


def _action(root: Path, source_run: str, directory: str, runtime_arguments: dict | None) -> dict:
    from cli_invocation import python_argv, shown
    argv = python_argv(Path(__file__).with_name('production_workflow.py'), 'iterate',
                      '--root', str(root), '--from', source_run, '--out-dir', directory)
    if runtime_arguments:
        from production_input_adapters import runtime_settings
        from pack_manager import pack_runtime_arguments
        argv.extend(pack_runtime_arguments(runtime_settings(runtime_arguments)))
    return {'command': 'iterate', 'argv': argv, 'shown': shown(argv),
            'reason': 'Continue this saved trial. The same directory never requests another generation.'}


def _report(root: Path, directory: Path, iteration: dict, phase: str, **details) -> dict:
    # A draft owner's state and navigation describe that form, not the trial's
    # lifecycle. Keep both without allowing its context to replace our identity.
    for key in ('state', 'run', 'source_run', 'iteration_file', 'choices_file', 'next_action'):
        if key in details:
            details['draft_' + key] = details.pop(key)
    return {'ok': True, 'external_effect': False, **details,
            'state': phase, 'source_run': iteration['source_run'],
            'run': iteration['run'] if iteration['prepared'] else None,
            'iteration_file': (directory / 'iteration.json').relative_to(root).as_posix(),
            'choices_file': iteration.get('choices'),
            'next_action': _action(root, iteration['source_run'], directory.relative_to(root).as_posix(),
                                   iteration.get('runtime_arguments'))}


def _execution_report(root: Path, directory: Path, state: dict, result: dict) -> dict:
    """Expose the actual execute or resume outcome without changing its meaning."""
    return _report(root, directory, state, 'execution-status', execution=result,
        ok=result.get('ok', True), external_effect=result.get('external_effect', False),
        **{key: copy.deepcopy(result[key]) for key in ('diagnostics', 'warnings', 'execution_completed')
           if key in result})


def _answer(root: Path, directory: Path, state: dict, key: str, draft: dict) -> tuple[dict | None, dict]:
    """Keep one authored answer and its exact current owner binding."""
    record = state['answers'].get(key)
    if record is not None and record['binding'] != draft.get('binding'):
        before, after = copy.deepcopy(record['binding']), copy.deepcopy(draft.get('binding'))
        if key == 'execution':
            # An unrelated authority event preserves exactly unchanged terms.
            before.pop('authority', None)
            after.pop('authority', None)
        if before != after:
            state.setdefault('answer_history', {}).setdefault(key, []).append(record)
            record = None
        else:
            # Only the authority event changed. Every actual issuer, grant
            # term, missing operation, request and stop assessment binding is
            # identical, so retain the answer bytes against that current event.
            # Owned pending imports pass their prior draft above this owner.
            record['binding'] = copy.deepcopy(draft.get('binding'))
            record['context'] = {key: copy.deepcopy(value) for key, value in draft.items()
                                 if key not in {'choices', 'binding'}}
            _save(directory / 'iteration.json', state)
    if record is None:
        number = len(state.get('answer_history', {}).get(key, [])) + 1
        path = directory / (key + ('' if number == 1 else '-' + str(number)) + '.json')
        raw = c.encoded(draft['choices'])
        if path.exists():
            # Only an interrupted creation of these exact unanswered bytes
            # belongs to the pending record. Never replace another answer.
            if c.read(path) != raw:
                raise ProductionError('OUTPUT_ALREADY_EXISTS', 'An unregistered answer already occupies this iteration path.',
                    phase='output', file=path.relative_to(root).as_posix(),
                    required_action='Keep the existing answer and choose a new iteration directory, or restore this iteration state.')
        else:
            c.atomic(path, raw)
        record = {'file': path.relative_to(root).as_posix(), 'initial_sha256': c.content_id(draft['choices']),
                  'binding': copy.deepcopy(draft.get('binding')),
                  'context': {key: copy.deepcopy(value) for key, value in draft.items() if key not in {'choices', 'binding'}}}
        state['answers'][key] = record
        _save(directory / 'iteration.json', state)
    value = c.load(c.local(root, record['file']))
    return (None if c.content_id(value) == record['initial_sha256'] else value), record


def _prompt_changes(root: Path, directory: Path, state: dict, *, runtime_arguments: dict | None) -> None:
    """Apply the declared literal edit once at the ordinary saved draft owner."""
    import production_inputs
    from production_change_scope import replace_prompt_passage
    from production_operations import read_run
    from production_saved_inputs import CapturedInputs
    change = state['replace_text']
    if change is None or state.get('prompt_edited'):
        return
    source = read_run(root, state['source_run'])
    with CapturedInputs(root, source) as captured:
        old = captured.bytes(source.prepared['task']['delivery']['path']).decode('utf-8')
    new = replace_prompt_passage(old, *change)
    request_path = directory / 'change-request.json'
    request = c.encoded({'replace_text': {'old': change[0], 'new': change[1]}, 'reason': state['reason']})
    if not request_path.exists():
        c.atomic(request_path, request)
    elif c.read(request_path) != request:
        raise ValueError('The iteration request changed. Keep its source selection or choose another iteration directory.')
    inputs = directory / 'inputs'
    choices_path = inputs / 'choices.json'
    if not choices_path.exists():
        production_inputs.draft_inputs(root, None, inputs.relative_to(root).as_posix(),
            from_run=state['source_run'], operation='amend', stage='prepare',
            request_file=request_path.relative_to(root).as_posix(),
            change_scope={'change': ['rendition.prompt'], 'retain': []}, runtime_arguments=runtime_arguments)
    choices = production_inputs.read_choices(c.load(choices_path), file=choices_path.relative_to(root).as_posix(), root=root)
    selector = choices['authoring']['delivery']
    if 'field' in selector or not isinstance(selector.get('file'), str):
        raise ValueError('A literal iteration needs the reopened standalone prompt file. Use --choices for structured edits.')
    prompt = c.local(root, selector['file'])
    current = c.read(prompt)
    if current == old.encode('utf-8'):
        c.atomic(prompt, new.encode('utf-8'), replace=True)
    elif current != new.encode('utf-8'):
        raise ValueError('The reopened prompt changed before the declared substitution completed. Inspect that file before continuing.')
    state.update(choices=choices_path.relative_to(root).as_posix(), prompt_edited=True)
    _save(directory / 'iteration.json', state)


def _prepare(root: Path, directory: Path, state: dict, *, settings=None, reading_options=None) -> dict | None:
    import production_compiler as compiler
    import production_inputs
    import production_operations as operations
    import production_store as store
    import production_variation as variation
    try:
        store.registered_run(root, state['run'])
    except ProductionError as error:
        if error.diagnostic.code != 'RUN_NOT_REGISTERED':
            raise
    else:
        loaded = operations.read_run(root, state['run'])
        if (loaded.prepared.get('parent') or {}).get('run') != state['source_run']:
            raise ValueError('The saved iteration run belongs to another parent input.')
        state['prepared'] = True
        _save(directory / 'iteration.json', state)
        return None
    if state['prepared']:
        raise ValueError('The iteration prepared a run whose registration is now missing. Recover that run before continuing.')
    # An interrupted publication keeps this exact reserved identity. Its normal
    # recovery validates the complete manifest before it can be registered.
    if (root / 'production/runs' / state['run']).exists():
        compiler.recover_publication(root, state['run'])
        return _prepare(root, directory, state, settings=settings, reading_options=reading_options)
    if state['choices'] is None:
        result = variation.derive(root, state['source_run'], prepare=True, identity=state['run'], settings=settings,
                                  reading_options=reading_options)
    else:
        runtime_arguments = state.get('runtime_arguments')
        viewed = production_inputs.authoring_view(root, state['choices'], runtime_arguments=runtime_arguments)
        if (viewed.get('source_run') or {}).get('run') != state['source_run']:
            raise ValueError('The selected choices are not reopened from this iteration source run.')
        if (reading_options or {}).get('fresh_context'):
            inspection = production_inputs.inspect_inputs(root, choices_path=state['choices'],
                                                           runtime_arguments=runtime_arguments)
            return _report(root, directory, state, 'inputs-required', input=inspection,
                reading_action=inspection.get('fresh_context_action'),
                required_action='Read the current input contract through reading_action, then continue next_action in that context.')
        try:
            compiled = production_inputs.compile_choices(root, state['choices'], persist=True,
                identity=state['run'], runtime_arguments=runtime_arguments)
            if compiled.report.get('quantity_plan'):
                return _report(root, directory, state, 'inputs-required', ok=False,
                    input=production_inputs.inspect_inputs(root, choices_path=state['choices'],
                                                            runtime_arguments=runtime_arguments),
                    quantity_plan=compiled.report['quantity_plan'],
                    required_action='Use the production plan for this partitioned candidate quantity, or select one request in the editable choices.')
            result = compiler.publish_compilation(root, compiled,
                                                   parent=production_inputs.compilation_parent(root, compiled))
        except CompilationError as error:
            inspection = production_inputs.inspect_inputs(root, choices_path=state['choices'],
                                                           runtime_arguments=runtime_arguments)
            return _report(root, directory, state, 'inputs-required', ok=False,
                diagnostics=error.report.get('diagnostics', []), input=inspection,
                required_action='Complete the current reading and authored choices shown by input, then rerun next_action.')
    if result['run'] != state['run']:
        raise ValueError('One iteration requires one prepared run. Use the production plan for partitioned candidate quantities.')
    state['prepared'] = True
    _save(directory / 'iteration.json', state)
    return None


def iterate(root: Path, source_run: str, out_dir: str, *, choices: str | None = None,
            replace_text: list[str] | None = None, reason: str | None = None,
            receipt_file: str | None = None, settings=None, reading_options: dict | None = None) -> dict:
    """Advance one independently named trial until actual reading or judgment is needed."""
    import production_input_adapters as adapters
    import production_operations as operations
    from pack_manager import generate_uuid7

    root = c._root(root)
    directory = c.local(root, out_dir, exists=False)
    if root / 'work' not in directory.parents:
        raise ValueError('Choose an iteration directory below the Studio work directory.')
    if choices is not None and replace_text is not None:
        raise ValueError('Select --choices or --replace-text, not both.')
    if replace_text is not None:
        if len(replace_text) != 2:
            raise ValueError('--replace-text requires one OLD and NEW passage.')
        c.text(reason, 'literal iteration reason')
    elif reason is not None:
        raise ValueError('--reason accompanies --replace-text; editable choices own their actual request.')
    source = operations.read_run(root, source_run)
    if source.prepared['task']['execution'] not in {'external', 'dispatcher'} or not (
            source.artifacts.get('execution-plan.json') or {}).get('request_sha256'):
        raise ProductionError('VARIANT_NOT_APPLICABLE', 'Iteration needs an exact prepared image request.',
            phase='variation', run=source_run,
            required_action='Select a dispatcher or external image run with --from, or author inputs with draft-inputs.')
    path = directory / 'iteration.json'
    if not path.exists():
        if directory.exists() and any(directory.iterdir()):
            raise ProductionError('OUTPUT_ALREADY_EXISTS', 'The iteration directory already contains other work.',
                phase='output', file=out_dir, required_action='Choose a new --out-dir for this trial.')
        initial = {'source_run': source_run, 'source_input_sha256': source.prepared['input_sha256'],
                   'run': generate_uuid7(), 'prepared': False, 'choices': choices,
                   'replace_text': replace_text, 'reason': reason, 'answers': {},
                   'runtime_arguments': adapters.runtime_arguments(settings) if settings is not None else None}
        try:
            c.atomic(path, c.encoded(initial))
        except FileExistsError:
            pass
    with c.file_lock(path):
        state = c.load(path)
        if (state['source_run'] != source_run or state['source_input_sha256'] != source.prepared['input_sha256']
                or choices is not None and state['choices'] != choices
                or replace_text is not None and (state['replace_text'] != replace_text or state['reason'] != reason)):
            raise ValueError('The directory already names another trial. Resume its stored input or choose a new --out-dir.')
        if settings is not None:
            state['runtime_arguments'] = adapters.runtime_arguments(settings)
            _save(path, state)
        elif state.get('runtime_arguments') is None and state['choices'] is not None:
            from production_authoring_state import registered_runtime_arguments
            state['runtime_arguments'] = registered_runtime_arguments(root, state['choices'])
            _save(path, state)
        if settings is None and state.get('runtime_arguments'):
            settings = adapters.runtime_settings(state['runtime_arguments'])
        with adapters.using_runtime(state.get('runtime_arguments')):
            return _advance(root, directory, state, receipt_file=receipt_file, settings=settings,
                            reading_options=reading_options)


def _advance(root: Path, directory: Path, state: dict, *, receipt_file: str | None,
             settings, reading_options: dict | None) -> dict:
    import production_authority_drafts as authority
    import production_execution as execution
    import production_operations as operations
    import production_store as store
    import production_work_execution as execution_work
    from route_reading import decorate_context
    path = directory / 'iteration.json'
    _prompt_changes(root, directory, state, runtime_arguments=state.get('runtime_arguments'))
    pending = _prepare(root, directory, state, settings=settings, reading_options=reading_options)
    if pending is not None:
        return decorate_context(pending, **(reading_options or {}))
    run = state['run']
    loaded = operations.read_run(root, run)
    held = store.read_authority(root, loaded.prepared['task']['task_id'], required=False)
    if held is None:
        draft = authority.draft_initial_authority(root, run)
        answer, record = _answer(root, directory, state, 'initial-authority', draft)
        if answer is None:
            return decorate_context(_report(root, directory, state, 'authority-required',
                answer_file=record['file'], **record['context']), **(reading_options or {}))
        store.import_authority(root, record['file'])
    claimed = any(row['event'] in {'external-claim', 'dispatch-claim'} for row in loaded.rows)
    if not claimed:
        prior = state['answers'].get('execution')
        records = directory / 'execution-records' / c.content_id(prior['binding']) if prior else None
        if records is not None and (records / 'authority-pending.json').exists():
            # The execution owner recovers its own committed authority
            # import, checking the actual evidence before any submission.
            draft = {'choices': {}, 'binding': prior['binding'], **prior['context']}
        else:
            draft = execution_work.draft(root, run)
        answer, record = _answer(root, directory, state, 'execution', draft)
        if answer is None:
            return decorate_context(_report(root, directory, state, 'execution-decision-required',
                answer_file=record['file'], **record['context']), **(reading_options or {}))
        records = directory / 'execution-records' / c.content_id(record['binding'])
        result = execution_work.apply(root, records, answer, binding=record['binding'])
        if result.get('host_request') is not None:
            return decorate_context(_report(root, directory, state, 'host-call-required',
                host_request=result['host_request'], instruction=result['instruction'],
                ok=result.get('ok', True), external_effect=result.get('external_effect', False)), **(reading_options or {}))
        if result.get('ok') is False or loaded.prepared['task']['execution'] != 'external':
            return decorate_context(_execution_report(root, directory, state, result), **(reading_options or {}))
        loaded = operations.read_run(root, run)
    if loaded.prepared['task']['execution'] != 'external':
        return decorate_context(_execution_report(root, directory, state, execution.resume(root, run)),
                                **(reading_options or {}))
    if (receipt_file is None and state.get('receipt') is not None
            and not state['receipt'].get('acquisition_failures')
            and not execution.external_settlement_open(loaded)):
        return decorate_context(_report(root, directory, state, 'result-received', receipt=state['receipt'],
            execution=execution.resume(root, run)), **(reading_options or {}))
    if receipt_file is not None:
        selected = c.decode(store.stable_bytes(root, receipt_file))
    else:
        template = {'response_file': None, 'artifacts': [], 'image_pointers': [], 'final': None, 'reason': ''}
        selected, record = _answer(root, directory, state, 'external-result', {
            'choices': template, 'binding': {'run': run},
            'instructions': 'Save this call\'s actual response and returned media. Set response_file and artifacts '
                'or image_pointers, then state final and its reason. An unknown outcome needs recovery of this '
                'same call; do not invoke the provider again.'})
        if selected is None:
            return decorate_context(_report(root, directory, state, 'host-result-required',
                answer_file=record['file'], execution=execution.resume(root, run), **record['context']),
                **(reading_options or {}))
    receipt = operations.receive_external(root, run, **selected)
    state['receipt'] = copy.deepcopy(receipt)
    _save(path, state)
    return decorate_context(_report(root, directory, state, 'result-received', receipt=receipt,
        execution=execution.resume(root, run)), **(reading_options or {}))


def command(args, parser, *, reading_options: dict | None = None) -> dict:
    from pack_runtime_cli import has_pack_runtime_arguments, resolve_pack_runtime
    from route_reading import resolve_context_options
    settings = resolve_pack_runtime(parser, args).settings if has_pack_runtime_arguments(args) else None
    return iterate(args.root, args.source_run, args.out_dir, choices=args.choices,
        replace_text=args.replace_text, reason=args.reason, receipt_file=args.receipt_file,
        settings=settings, reading_options=reading_options if reading_options is not None else resolve_context_options(args))
