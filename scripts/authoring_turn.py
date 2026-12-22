"""Single-work conversational operations, including independent what-if inputs."""
from __future__ import annotations

import copy
from pathlib import Path
import sys

import authoring_work as aw
import execution_contract as c


def add_arguments(parser):
    parser.add_argument('work', type=Path, help='One editable candidate. Begin with --request, resume by path.')
    start = parser.add_mutually_exclusive_group()
    start.add_argument('--request', type=Path, help='Start new work only, reading the exact UTF-8 commission')
    start.add_argument('--from-work', type=Path, help='Branch to a new path, preserving the original')
    parser.add_argument('--restart', choices=('request', 'depiction', 'rendition'),
                        help='With --from-work, restart a composition from the brief, definition, or chosen picture')
    parser.add_argument('--baseline-prompt', help='Exact initial text to amend when starting with --request')
    parser.add_argument('--model', help='Catalog target at initial acquisition')
    parser.add_argument('--service', help='Service for the initial model')
    parser.add_argument('--data', help='One JSON object, - for stdin or @FILE. See Author in conversation.')
    parser.add_argument('--complete', action='store_true',
                        help='Resolve and inspect all resulting texts and native fields before writing')


def _start(args):
    if not args.request and (args.baseline_prompt is not None or args.model or args.service):
        raise ValueError('initial model, service and baseline require --request')
    if args.restart and not args.from_work:
        raise ValueError('--restart requires --from-work and a new destination')
    if args.request:
        content = {}
        if args.baseline_prompt is not None:
            content['prompt'] = args.baseline_prompt
        if args.model:
            content['model'] = args.model
        if args.service:
            content['model_input'] = {'service': args.service}
        amend = args.baseline_prompt is not None
        return aw.begin_work(operation='amend' if amend else 'compose',
            request=args.request.read_bytes().decode('utf-8'), baseline=content if amend else None,
            content=None if amend else content)
    work = c.decode((args.from_work or args.work).read_bytes())
    aw._checked(work, complete=False)
    if not args.restart:
        return work
    basis = aw.expand_basis(work['basis'])
    if basis['operation'] != 'compose':
        raise ValueError('restart applies to composition. Branch an amendment with its actual baseline.')
    if args.restart == 'request':
        supplied = {key: value for key, value in basis['sources'].items()
                    if value.get('origin', {}).get('role') != 'authored-definition'}
        return aw.begin_work(operation='compose', request=basis['request'], sources=supplied, focus=basis['focus'])
    # The acquisition owns the definition and applied sources. Only the
    # selected interface survives at the wording owner. No stale text evidence.
    result = aw.replace_content(work, aw.input_selection(work)['selection'])
    if args.restart == 'depiction':
        result['basis'] = aw.revise_basis(basis, clear_depiction=True)
    return result


def _object(value, location):
    if not isinstance(value, dict):
        raise ValueError(location + ' requires an object')
    return value


def _patch(work, patch):
    """Apply independent authored values to one private copy before validation."""
    data = dict(_object(patch, 'data'))
    result = copy.deepcopy(work)
    if 'depiction' in data:
        decision = _object(data.pop('depiction'), 'depiction')
        if set(decision) != {'proposals', 'selected'}:
            raise ValueError('depiction requires proposals and selected')
        basis = aw.revise_basis(result['basis'], proposals=_object(decision['proposals'], 'proposals'))
        result['basis'] = aw.revise_basis(basis, choose=decision['selected'])
    if 'definition' in data:
        definitions = _object(data.pop('definition'), 'definition')
        basis = result['basis']
        for key, value in definitions.items():
            if key in basis['sources'] or key in basis['applications'] or key in basis['subjects']:
                raise ValueError('definition ID already in use. Edit its source with context: ' + key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError('supply a nonempty definition for ' + key)
            basis['sources'][key] = aw.acquire_source(value, origin={'role': 'authored-definition'})
            basis['applications'][key] = {'source': key, 'pointer': ''}
            basis['subjects'][key] = [key]
    content = result['content']
    for key in ('prompt', 'negative', *aw.INPUT_SELECTION_FIELDS):
        if key in data:
            content[key] = data.pop(key)
    if 'parameters' in data:
        interface = _object(content.setdefault('model_input', {}), 'model_input')
        fields = _object(interface.setdefault('parameters', {}), 'model_input.parameters')
        fields.update(_object(data.pop('parameters'), 'parameters'))
    if 'documents' in data:
        for key, path in _object(data.pop('documents'), 'documents').items():
            if not isinstance(path, str):
                raise ValueError('documents expects paths by document key')
            content.setdefault('documents', {})[key] = c.decode(Path(path).read_bytes())
    if 'replace' in data:
        if 'prompt' in patch:
            raise ValueError('use either prompt or replace in one edit')
        edits = data.pop('replace')
        if not isinstance(edits, list) or not edits or any(
                not isinstance(row, list) or len(row) != 2 for row in edits):
            raise ValueError('replace requires an array of [old, new] pairs')
        content['prompt'] = aw.replace_spans(content.get('prompt'), edits)
    if data:
        raise ValueError('unknown turn fields: ' + ', '.join(data))
    aw._checked(result, complete=False)
    return result


def _project(work, complete):
    from authoring_input import resolve_input, writing_context
    view = resolve_input(work, require_prompt=complete)
    target = view['target']
    brief = {'target': {k: target.get(k) for k in ('model_id', 'service', 'model_identifier')},
             'parameters': view['parameters'], 'count': view['count'], 'unresolved': view['unresolved']}
    if complete:
        from build_prompt_artifacts import check_content, inspect_content
        check = inspect_content(check_content(work['content']), generation=False, require_semantics=False, work=work)
        brief.update(prompt=view['prompt'], negative=view.get('negative', ''),
                     request_fields=view['request_fields'], text_contract=check['input_validation'])
        brief.update(aw.framing_review(view))
    else:
        brief['writing_context'] = writing_context(view)
        brief['action'] = aw.rendition_action(view['operation'], tags=target['prompt_input']['mode'] == 'tag-based',
                                              selected_depiction=view.get('selected_depiction'))
    return brief


def _matrix(work, variants, settings):
    """Factor a request into named authored changes and shared native settings."""
    if not variants or not settings:
        raise ValueError('supply at least one entry per selected axis')
    rows = []
    for name, patch in _object(variants, 'variants').items():
        if set(_object(patch, 'variant')) - {'prompt', 'negative', 'replace', 'documents'}:
            raise ValueError('each variant accepts prompt or replace, negative and document paths')
        variant = _patch(work, patch)
        for key, fields in _object(settings, 'settings').items():
            try:
                case = _patch(variant, {'parameters': fields}) if fields != {} else variant
                rows.append({'variant': name, 'setting': key, **_project(case, True)})
            except ValueError as error:
                raise ValueError(f'variant {name!r}, setting {key!r}: {error}') from error
    return rows


def run(args):
    raw = args.data if args.data is not None else '{}'
    payload = c.decode(sys.stdin.buffer.read() if raw == '-' else
                       Path(raw[1:]).read_bytes() if raw.startswith('@') else raw.encode('utf-8'))
    data = dict(_object(payload, 'data'))
    matrix = 'variants' in data or 'settings' in data
    if matrix and not args.complete:
        raise ValueError('variants and settings require --complete')
    variants = data.pop('variants', {'current': {}})
    settings = data.pop('settings', {'current': {}})
    new = args.request or args.from_work
    from contextlib import nullcontext
    with nullcontext() if new else c.file_lock(args.work):
        if new and args.work.exists():
            raise ValueError('destination exists. Resume by path or select a new work file.')
        work = _patch(_start(args), data)
        report = {'ok': True, 'work': str(args.work.resolve())}
        if matrix:
            report['cases'] = _matrix(work, variants, settings)
        else:
            report.update(_project(work, args.complete))
        if new or data:
            c.atomic(args.work, c.encoded(work), replace=not new)
        return report
