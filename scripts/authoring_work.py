#!/usr/bin/env python3
"""Own acquired authoring material and one editable actual candidate.

Compose starts new content while retaining comparison material. Amend starts
from the acquired baseline. Exact edits update that content; changes are derived
from the values, and delivery reads the same candidate. These structural checks
establish content relationships, not creative quality or semantic authority.
"""
from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Sequence

import execution_contract as c
import protocol_contract


SCHEMA = Path(__file__).resolve().parents[1] / 'schemas/authoring/authoring-work.schema.json'
_UNSET = object()
INPUT_SELECTION_FIELDS = ('model', 'model_record', 'weighting', 'model_input')
_PROPOSAL_ACTION = ('Repeat --proposal ID=TEXT for at least two different pictures, each with its own ID. '
                    'Supply the whole comparison together.')
_CHOOSE_ACTION = ('Read the proposals against the current request and applied sources. '
                  'Use --choose ID to select an existing proposal or --clear-depiction to withdraw the comparison.')
_RENDITION_GUIDANCE = ('Express the selected depiction in the actual input. Preserve its defining relationships '
                       'when choosing vocabulary. The proposal remains revisable within the commission.')


_CHARACTER_SCALE = (
    'For a character portrayal with distance open, compose close. The character or interacting group fills '
    'most of the frame. Choose visible extent from the action, keep whole figures large and fit setting cues '
    'around the character. Honor requested or adopted views and any other commissioned subject. ')


def framing_decisions(view: dict) -> dict:
    """Use the same three decisions before wording and at per-input review."""
    from model_prompt_input import uses_tag_input
    if view['operation'] != 'compose' or view['focus'] != 'character':
        return {}
    scale = ('Honor the intended size. At open distance, make the character or interacting group fill '
             'most of the frame in each positive prompt. ')
    if uses_tag_input(view['target']):
        scale += ('Search a size cue such as "fill the frame" or "tight framing" alongside the crop. '
                  'Choose compatible wording from its meaning. A shot type naming body parts alone leaves size open.')
    else:
        scale += 'Show where the main forms reach the edges or how much room surrounds them.'
    return {'scale': scale,
            'coverage': 'What must be visible for this action? Keep whole figures large when distance is open.',
            'setting': 'Fit the setting into the remaining room unless its prominence is assigned.'}


def framing_review(view: dict) -> dict:
    """Return author decisions beside this particular checked rendition."""
    decisions = framing_decisions(view)
    if not decisions:
        return {}
    review = {'instruction': 'Read this prompt and its attachments as one picture. Does the intended subject '
                             'or action come through? Check how the positive wording carries the chosen view. '
                             'Repair a missing size cue when the intended scale depends on it.',
              **decisions}
    if 'selected_depiction' in view:
        review['selected_depiction'] = view['selected_depiction']
    return {'framing_review': review}


def rendition_action(operation: str, *, prepare: bool = False, tags: bool = False,
                     selected_depiction: str | None = None) -> str:
    """Describe the author's current decision from its actual operation.

    The current candidate and comparison material confer no new preservation
    authority. The commission and applied choices retain that authority.
    """
    if operation not in {'compose', 'amend'}:
        raise ValueError('rendition action requires compose or amend')
    if tags and prepare:
        return ('Bind the selected prompt, negative text and native generation controls exactly as authored. '
                'Return to rendition for commissioned wording changes.')
    if prepare:
        return ('Inspect the current text, source applications, selected images and native fields, then bind '
                'this candidate for the requested operation. Preserve its exact authored text and choices. '
                'Continue the rendition stage when the commission requires further content changes.')
    if tags:
        instruction = (
            'Read the request and applied sources. Express each subject through visible attributes, action, '
            'contact, placement and treatment. Resolve Studio names before writing. Search the selected '
            'vocabularies, choose supported wording and preserve exact model triggers and required literals. '
            'Review the complete positive and negative text with the native generation controls. ')
    else:
        instruction = (
            'Read the request with the selected images at their assigned scopes and the supported native fields. '
            'Decide what this combination already conveys and what the text needs to add. '
            'Resolve Studio names and shorthand through the sources. Identify each subject by visible traits, '
            'action or its location in an actual attachment. Keep intended lettering and evidenced triggers exact. '
            'For a new scene, carry the assigned features into the new action. For an image edit, specify the '
            'base, visible change and what stays fixed. Check any verbatim reference wording in context. '
            'Write the needed image or region assignments, situation, changes and distinguishing details '
            'in the existing prompt owner, using the selected target form. '
            'Let readable assigned images carry their connected design, pose, view or finish. '
            'Add precise restatements when requested wording, emphasis, an unreadable distinction, a source conflict '
            'or target evidence calls for them. Convey necessary source meaning in text when the model will receive '
            'only text. Use supported native fields for their settings; express necessary settings in text when '
            'that is the available input. ')
    if operation == 'compose':
        instruction += _CHARACTER_SCALE
        instruction += ('For each character variant, search and express subject size separately from the chosen crop. '
                        'Verify both meanings in the positive text before settling the vocabulary. ' if tags else
                        'Convey that view through the scale of visible forms, their contact and the frame edges. ')
        instruction += ('Read the first draft and attachments as one picture. What stands out, and how do the '
                        'visible parts support the intended moment? Revise provisional choices where the picture '
                        'misses the request. Use an acquired baseline as comparison material. ')
    else:
        instruction += ('Make the commissioned changes to the actual baseline and retain its other choices '
                        'outside the authorized change, adapting wording when that change requires it. ')
    if selected_depiction is not None:
        instruction += _RENDITION_GUIDANCE + ' '
    return instruction + 'Preserve the request, applied source choices and explicitly required literal wording.'


class AuthoringWorkError(ValueError):
    """A current work cannot resolve under its structural contract."""

    def __init__(self, report: dict):
        self.report = report
        super().__init__('; '.join(f"{row['path']}: {row['message']}" for row in report['errors']))


def _json(value: Any, path: str = '$') -> None:
    if isinstance(value, str):
        value.encode('utf-8')
        return
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, float) and math.isfinite(value):
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _json(item, f'{path}/{index}')
        return
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        for key, item in value.items():
            key.encode('utf-8')
            _json(item, path + '/' + _escape(key))
        return
    raise ValueError(f'{path}: expected a finite JSON value with string object keys')


def digest(value: Any) -> str:
    """Hash an actual JSON value using its canonical UTF-8 representation."""
    _json(value)
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False,
                     separators=(',', ':'), allow_nan=False).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _text_digest(value: str | None) -> str | None:
    return hashlib.sha256(value.encode('utf-8')).hexdigest() if value is not None else None


def acquire_source(data: bytes | str, *, format: str = 'text', origin: dict | None = None) -> dict:
    """Acquire exact bytes and their provenance without applying the source."""
    if not isinstance(data, (bytes, str)):
        raise ValueError('source data must be bytes or UTF-8 text')
    if format not in ('text', 'json', 'binary'):
        raise ValueError('source format must be text, json or binary')
    if origin is not None and not isinstance(origin, dict):
        raise ValueError('source origin must be a JSON object')
    _json(origin)
    raw = data.encode('utf-8') if isinstance(data, str) else data
    text = base64.b64encode(raw).decode('ascii') if format == 'binary' else raw.decode('utf-8')
    if format == 'json':
        _json(c.decode(raw))
    return {'format': format, 'encoding': 'base64' if format == 'binary' else 'utf-8',
            'data': text, 'sha256': hashlib.sha256(raw).hexdigest(),
            'origin': copy.deepcopy(origin or {})}


def stored_basis(basis: dict) -> dict:
    """Keep repeated binary payloads once in the saved basis, independent of source IDs."""
    basis = expand_basis(basis)
    sources = basis['sources']
    seen, shared = {}, {}
    for source in sources.values():
        if source['format'] != 'binary':
            continue
        key, data = source['sha256'], source['data']
        if key in seen:
            if seen[key] != data:
                raise ValueError('binary sources with the same SHA-256 contain different data')
            shared[key] = data
        else:
            seen[key] = data
    if not shared:
        return basis
    rows = dict(sources)
    for name, source in sources.items():
        if source['format'] == 'binary' and source['sha256'] in shared:
            rows[name] = {**source, 'data': {'shared': source['sha256']}}
    return {**basis, 'sources': rows, 'shared_binary': shared}


def expand_basis(basis: dict) -> dict:
    """Restore independent source rows before editing or selecting any subset of them."""
    if 'shared_binary' not in basis:
        return basis
    shared = basis['shared_binary']
    if not isinstance(shared, dict) or not shared or not isinstance(basis.get('sources'), dict):
        raise ValueError('shared_binary requires a map of acquired binary data and its sources')
    rows = dict(basis['sources'])
    verified = set()
    for name, source in rows.items():
        if not isinstance(source, dict) or not isinstance(source.get('data'), dict):
            continue
        key = source.get('sha256')
        if (source.get('format') != 'binary' or source.get('encoding') != 'base64'
                or not isinstance(key, str) or source['data'] != {'shared': key} or key not in shared):
            raise ValueError('source requires shared binary data matching its SHA-256: ' + name)
        rows[name] = {**source, 'data': shared[key]}
        if key not in verified:
            source_bytes(rows[name])
            verified.add(key)
    if verified != shared.keys():
        raise ValueError('shared_binary contains data with no acquired source')
    result = {**basis, 'sources': rows}
    del result['shared_binary']
    return result


def source_bytes(source: dict) -> bytes:
    """Return the acquired bytes after checking their format and digest."""
    if not isinstance(source, dict) or set(source) != {'format', 'encoding', 'data', 'sha256', 'origin'}:
        raise ValueError('source requires format, encoding, data, sha256 and origin')
    kind = source['format']
    if kind not in ('text', 'json', 'binary') or not isinstance(source['data'], str):
        raise ValueError('source requires a supported format and string data')
    expected = 'base64' if kind == 'binary' else 'utf-8'
    if source['encoding'] != expected:
        raise ValueError(f'{kind} source requires {expected} encoding')
    if not isinstance(source['origin'], dict):
        raise ValueError('source origin must be a JSON object')
    _json(source['origin'])
    try:
        raw = (base64.b64decode(source['data'], validate=True) if kind == 'binary'
               else source['data'].encode('utf-8'))
    except (ValueError, binascii.Error) as error:
        raise ValueError('source data does not match its encoding') from error
    if hashlib.sha256(raw).hexdigest() != source['sha256']:
        raise ValueError('source bytes differ from the acquired SHA-256')
    if kind == 'json':
        _json(c.decode(raw))
    return raw


def _escape(value: str) -> str:
    return value.replace('~', '~0').replace('/', '~1')


def _tokens(pointer: str) -> list[str]:
    if not isinstance(pointer, str) or (pointer and not pointer.startswith('/')):
        raise ValueError('JSON Pointer must be empty or start with /')
    if not pointer:
        return []
    result = []
    for token in pointer[1:].split('/'):
        index = 0
        while index < len(token):
            if token[index] == '~':
                if index + 1 == len(token) or token[index + 1] not in '01':
                    raise ValueError('JSON Pointer uses only ~0 and ~1 escapes')
                index += 1
            index += 1
        result.append(token.replace('~1', '/').replace('~0', '~'))
    return result


def _index(token: str, length: int, *, append: bool = False) -> int:
    if append and token == '-':
        return length
    if not token or any(char not in '0123456789' for char in token) or (len(token) > 1 and token[0] == '0'):
        raise ValueError('array pointer requires a nonnegative decimal index')
    value = int(token)
    if value >= length + int(append):
        raise ValueError('array pointer index is outside the selected array')
    return value


def _select(value: Any, pointer: str) -> Any:
    current = value
    for token in _tokens(pointer):
        if isinstance(current, dict):
            if token not in current:
                raise ValueError(f'JSON Pointer member is absent: {token!r}')
            current = current[token]
        elif isinstance(current, list):
            current = current[_index(token, len(current))]
        else:
            raise ValueError('JSON Pointer traverses a scalar value')
    return current


def source_value(source: dict, pointer: str = '') -> Any:
    """Resolve a selection from acquired JSON, root text or root binary."""
    raw = source_bytes(source)
    if source['format'] == 'json':
        return copy.deepcopy(_select(c.decode(raw), pointer))
    if pointer != '':
        raise ValueError('text and binary sources use the empty root pointer')
    return copy.deepcopy(source) if source['format'] == 'binary' else raw.decode('utf-8')


def begin_work(*, operation: str, request: str | None = None,
               sources: dict | None = None, applications: dict | None = None,
               subjects: dict | None = None, requirements: list | None = None,
               baseline: dict | None = None, content: dict | None = None,
               focus: str = 'character') -> dict:
    """Acquire a basis and initialize the actual candidate for the operation."""
    if operation == 'amend':
        if baseline is None:
            raise ValueError('amend requires the actual baseline content')
        if content is not None:
            raise ValueError('amend starts from baseline; edit that candidate after beginning work')
        content = baseline
    if request is not None and not isinstance(request, str):
        raise ValueError('request must be exact UTF-8 text or null while drafting')
    basis = {'operation': operation, 'focus': focus,
             'request': request, 'request_sha256': _text_digest(request),
             'sources': sources if sources is not None else {},
             'applications': applications if applications is not None else {},
             'subjects': subjects if subjects is not None else {},
             'requirements': requirements if requirements is not None else [],
             'baseline': baseline, 'baseline_sha256': digest(baseline) if baseline is not None else None}
    result = {'basis': copy.deepcopy(basis),
              'content': copy.deepcopy(content if content is not None else {})}
    _checked(result, complete=False)
    return result


def depiction_in_scope(basis: dict) -> bool:
    """Only a composition or an amendment explicitly changing the depiction can open a comparison."""
    operation = basis.get('operation')
    return operation == 'compose' or (operation == 'amend' and
                                      'depiction' in basis.get('change_scope', {}).get('change', ()))


def selected_depiction(basis: dict) -> str | None:
    """Project only the author's current choice for rendition."""
    decision = basis.get('depiction')
    if decision is None or not depiction_in_scope(basis):
        return None
    return decision['proposals'].get(decision['selected'])


def depiction_task(basis: dict, *, path: Path | None = None, basis_only: bool = False) -> dict | None:
    """Show the author's comparison at its editable owner, without ranking proposals."""
    if not depiction_in_scope(basis):
        return None
    task = copy.deepcopy(basis.get('depiction', {'proposals': {}, 'selected': None}))
    if not task['proposals']:
        task['action'] = ('When the brief leaves the picture open, develop different portrayals from the '
                          'request and retained choices before settling on one. Describe each picture briefly '
                          'in its own terms. A directed picture can proceed directly.')
    elif task['selected'] is None:
        task['action'] = ('Compare what each picture makes the viewer notice and feel. Reconsider any shared '
                          'assumption narrowing the proposals beyond the brief. ' + _CHOOSE_ACTION)
    else:
        task['action'] = _RENDITION_GUIDANCE
        task['selected_depiction'] = selected_depiction(basis)
    if basis['operation'] == 'compose' and basis.get('focus') == 'character' and task['selected'] is None:
        task['action'] += ' ' + _CHARACTER_SCALE + 'Carry scale and action together in the sketch.'
    if path is not None:
        import shlex
        import sys
        base = [sys.executable, str(Path(__file__).resolve()), 'context', str(Path(path).resolve())]
        if basis_only:
            base.append('--basis-only')
        commands = {'proposal': shlex.join([*base, '--proposal', 'ID=TEXT', '--proposal', 'OTHER_ID=TEXT'])}
        if task['proposals']:
            commands['choose'] = {key: shlex.join([*base, '--choose=' + key]) for key in task['proposals']}
            commands['clear'] = shlex.join([*base, '--clear-depiction'])
        task['commands'] = commands
    return task


def revise_basis(basis: dict, *, request: Any = _UNSET, sources: Any = _UNSET,
                 applications: Any = _UNSET, subjects: Any = _UNSET,
                 requirements: Any = _UNSET, focus: Any = _UNSET,
                 proposals: dict[str, str] | None = None, choose: str | None = None,
                 clear_depiction: bool = False) -> dict:
    """Replace supplied current selections, retaining the acquired baseline."""
    result = copy.deepcopy(basis)
    for key, value in [('sources', sources), ('applications', applications),
                       ('subjects', subjects), ('requirements', requirements), ('focus', focus)]:
        if value is not _UNSET:
            result[key] = copy.deepcopy(value)
    if request is not _UNSET:
        if request is not None and not isinstance(request, str):
            raise ValueError('request must be exact UTF-8 text or null while drafting')
        if request != basis['request'] and isinstance(result.get('depiction'), dict):
            if choose is not None:
                _selection_error('/basis/depiction/selected', 'the request is changing with the selection',
                                 'Update the request first, then compare the proposals against that request.')
            result['depiction']['selected'] = None
        result.update(request=request, request_sha256=_text_digest(request))
    if sum((proposals is not None, choose is not None, clear_depiction)) > 1:
        _selection_error('/basis/depiction', 'conflicting depiction actions',
                         'Supply proposals, choose one or clear the comparison in separate operations.')
    if clear_depiction:
        result.pop('depiction', None)
    elif proposals is not None:
        result['depiction'] = {'proposals': copy.deepcopy(proposals), 'selected': None}
    elif choose is not None:
        if not isinstance(result.get('depiction'), dict):
            _selection_error('/basis/depiction/selected', 'there is no comparison to choose from', _PROPOSAL_ACTION)
        result['depiction']['selected'] = choose
    _checked({'basis': result, 'content': {}}, complete=False)
    return result


def validate_work(work: Any, complete: bool = False, require_subject: bool = False) -> dict:
    """Check acquisition, actual selections and the requested completion scope."""
    errors = []

    def error(path: str, message: str, action: str | None = None) -> None:
        errors.append({'path': path, 'message': message, **({'required_action': action} if action else {})})

    try:
        _json(work)
        from state_protocol import read_schema
        schema = read_schema(SCHEMA)
        for message in protocol_contract.validate_against_schema(work, schema):
            error('$', message)
    except (ValueError, TypeError, UnicodeError) as problem:
        error('$', str(problem))
    if errors:
        return {'ok': False, 'complete': complete, 'require_subject': require_subject, 'errors': errors}
    try:
        basis = expand_basis(work['basis'])
    except (TypeError, ValueError) as problem:
        error('/basis/shared_binary', str(problem))
        return {'ok': False, 'complete': complete, 'require_subject': require_subject, 'errors': errors}
    request = basis['request']
    if _text_digest(request) != basis['request_sha256']:
        error('/basis/request_sha256', 'current request differs from its acquired SHA-256')
    if complete and (request is None or not request.strip()):
        error('/basis/request', 'complete work requires the exact current request')
    if complete and not work['content']:
        error('/content', 'complete work requires actual candidate content')
    baseline = basis['baseline']
    if (digest(baseline) if baseline is not None else None) != basis['baseline_sha256']:
        error('/basis/baseline_sha256', 'baseline differs from its acquired JSON SHA-256')
    if basis['operation'] == 'amend' and baseline is None:
        error('/basis/baseline', 'amend requires actual baseline content')
    if basis.get('change_scope') is not None:
        from production_change_scope import validate_change_scope
        try:
            validate_change_scope(basis['change_scope'])
            if basis['operation'] != 'amend':
                raise ValueError('change_scope belongs to an amendment of an acquired baseline')
        except (TypeError, ValueError) as problem:
            error('/basis/change_scope', str(problem))
    if 'depiction' in basis:
        if not depiction_in_scope(basis):
            error('/basis/depiction', 'a comparison requires composition or an explicit depiction amendment',
                  'Keep the directed picture. Use context --clear-depiction to remove an out-of-scope comparison.')
        proposals = basis['depiction']['proposals']
        selected = basis['depiction']['selected']
        if len({' '.join(text.split()) for text in proposals.values()}) != len(proposals):
            error('/basis/depiction/proposals', 'proposal descriptions must be distinct', _PROPOSAL_ACTION)
        if selected is not None and selected not in proposals:
            error('/basis/depiction/selected', 'the chosen ID is absent from this comparison', _CHOOSE_ACTION)
        elif complete and selected is None:
            error('/basis/depiction/selected', 'the depiction comparison is still open', _CHOOSE_ACTION)
    invalid_sources = set()
    for ident, source in basis['sources'].items():
        try:
            source_bytes(source)
        except (ValueError, TypeError, UnicodeError) as problem:
            invalid_sources.add(ident)
            error('/basis/sources/' + _escape(ident), str(problem))
    values = {}
    for ident, application in basis['applications'].items():
        path = '/basis/applications/' + _escape(ident)
        source_id = application['source']
        if source_id not in basis['sources']:
            error(path + '/source', 'selected source is absent from the acquired catalog')
        elif source_id not in invalid_sources:
            try:
                values[ident] = source_value(basis['sources'][source_id], application['pointer'])
            except (ValueError, TypeError, UnicodeError) as problem:
                error(path + '/pointer', str(problem))
    for ident, definitions in basis['subjects'].items():
        path = '/basis/subjects/' + _escape(ident)
        for definition in definitions:
            if definition not in basis['applications']:
                error(path, f'definition application is absent: {definition}')
            elif definition in values:
                value = values[definition]
                source = basis['sources'][basis['applications'][definition]['source']]
                empty_binary = source['format'] == 'binary' and not source_bytes(source)
                if empty_binary or value is None or value == {} or value == [] or (isinstance(value, str) and not value.strip()):
                    error(path, f'definition application selects empty material: {definition}')
    for ident in basis['requirements']:
        if ident not in basis['applications']:
            error('/basis/requirements', f'requirement application is absent: {ident}')
    if complete and require_subject and basis['focus'] == 'character' and not basis['subjects']:
        error('/basis/subjects', 'character work requires at least one selected subject definition')
    return {'ok': not errors, 'complete': complete, 'require_subject': require_subject, 'errors': errors}


def _checked(work: dict, *, complete: bool, require_subject: bool = False) -> None:
    report = validate_work(work, complete=complete, require_subject=require_subject)
    if not report['ok']:
        raise AuthoringWorkError(report)


def changes(before: Any, after: Any, pointer: str = '') -> list[dict]:
    """Derive actual JSON differences; these operations are a read-only report."""
    if digest(before) == digest(after):
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        result = []
        for key in sorted(before.keys() | after.keys()):
            path = pointer + '/' + _escape(key)
            if key not in before:
                result.append({'operation': 'add', 'pointer': path, 'after': copy.deepcopy(after[key])})
            elif key not in after:
                result.append({'operation': 'remove', 'pointer': path, 'before': copy.deepcopy(before[key])})
            else:
                result.extend(changes(before[key], after[key], path))
        return result
    return [{'operation': 'replace', 'pointer': pointer,
             'before': copy.deepcopy(before), 'after': copy.deepcopy(after)}]


def resolve_work(work: dict, complete: bool = True, require_subject: bool = False) -> dict:
    """Resolve context and delivery from one acquired basis and actual content."""
    _checked(work, complete=complete, require_subject=require_subject)
    basis = expand_basis(work['basis'])
    context = copy.deepcopy(basis)
    for ident, application in context['applications'].items():
        application['value'] = source_value(basis['sources'][application['source']], application['pointer'])
    result = {'content': copy.deepcopy(work['content']), 'context': context,
              'changes': changes(basis['baseline'] if basis['operation'] == 'amend' else {}, work['content'])}
    if basis['operation'] == 'compose' and basis['baseline'] is not None:
        result['comparison_changes'] = changes(basis['baseline'], work['content'])
    return result


def _compare_values(values: list[Any], candidates: list[str], pointer: str = '') -> dict:
    """Compare actual JSON values without assigning meaning to their paths."""
    present = [value is not _UNSET for value in values]
    if all(present) and len({digest(value) for value in values}) == 1:
        return {'common': [{'pointer': pointer, 'value': copy.deepcopy(values[0])}],
                'differences': []}
    children = []
    if all(present) and all(isinstance(value, dict) for value in values):
        for key in sorted(set().union(*(value.keys() for value in values))):
            children.append((pointer + '/' + _escape(key),
                             [value.get(key, _UNSET) for value in values]))
    elif all(present) and all(isinstance(value, list) for value in values):
        for index in range(max(map(len, values))):
            children.append((pointer + '/' + str(index),
                             [value[index] if index < len(value) else _UNSET for value in values]))
    if children:
        result = {'common': [], 'differences': []}
        for path, selected in children:
            comparison = _compare_values(selected, candidates, path)
            for kind in result:
                result[kind].extend(comparison[kind])
        return result
    selections = []
    for candidate, value, exists in zip(candidates, values, present):
        selection = {'candidate': candidate, 'present': exists}
        if exists:
            selection['value'] = copy.deepcopy(value)
        selections.append(selection)
    return {'common': [], 'differences': [{'pointer': pointer, 'values': selections}]}


def compare_works(works: Sequence[dict], *, labels: Sequence[str] | None = None) -> dict:
    """Read actual candidates and derive shared selections and differences.

    This is an intermediate working view. It neither completes a candidate nor
    judges the significance of equal or different content. Source applications
    outside subject definitions and requirements retain their actual values;
    their meaning and authority are not inferred from a name or field path.
    """
    if not works:
        raise ValueError('comparison requires at least one actual work')
    if labels is not None and (len(labels) != len(works) or
                              any(not isinstance(label, str) for label in labels)):
        raise ValueError('comparison labels must supply one text label per work')
    candidates = []
    for index, actual in enumerate(works):
        resolved = resolve_work(actual, complete=False)
        context = resolved['context']
        applications = {}
        for ident, application in context['applications'].items():
            source = context['sources'][application['source']]
            applications[ident] = {
                'source': application['source'], 'pointer': application['pointer'],
                'source_sha256': source['sha256'], 'source_format': source['format'],
                'origin': source['origin'], 'value': application['value'],
                **({'scope': application['scope']} if 'scope' in application else {})}
        retained = set(context['requirements'])
        for assigned in context['subjects'].values():
            retained.update(assigned)
        view = {
            'request': context['request'], 'focus': context['focus'],
            'subjects': {subject: [{'application': ident, **copy.deepcopy(applications[ident])}
                                  for ident in assigned]
                         for subject, assigned in context['subjects'].items()},
            'requirements': [{'application': ident, **copy.deepcopy(applications[ident])}
                             for ident in context['requirements']],
            'content': resolved['content'],
            'other_applications': {ident: application for ident, application in applications.items()
                                   if ident not in retained},
            'baseline': context['baseline'],
        }
        ident = f'candidate-{index + 1}'
        candidates.append({'id': ident, 'label': labels[index] if labels is not None else ident,
                           'work_digest': digest(actual), 'operation': context['operation'],
                           'view': view,
                           'baseline_changes': changes(context['baseline'], resolved['content'])
                           if context['baseline'] is not None else None})
    comparison = _compare_values([candidate['view'] for candidate in candidates],
                                 [candidate['id'] for candidate in candidates])
    return {'artifact_type': 'authoring-work-comparison', 'state': 'intermediate',
            'candidates': candidates, **comparison}


def candidate_value(work: dict, pointer: str = '', *, complete: bool = True,
                    require_subject: bool = False) -> Any:
    """Select an actual resolved candidate value for its delivery owner."""
    resolved = resolve_work(work, complete=complete, require_subject=require_subject)
    return copy.deepcopy(_select(resolved['content'], pointer))


def replace_content(work: dict, content: dict) -> dict:
    """Replace the actual editable candidate without changing acquired context."""
    _checked(work, complete=False)
    result = copy.deepcopy(work)
    result['content'] = copy.deepcopy(content)
    _checked(result, complete=False)
    return result


def input_selection(work: dict) -> dict:
    """Project only editable interface choices, with their current work digest."""
    _checked(work, complete=False)
    selection = {key: copy.deepcopy(work['content'][key])
                 for key in INPUT_SELECTION_FIELDS if key in work['content']}
    return {'artifact_type': 'authoring-input-selection', 'state': 'intermediate',
            'base_sha256': digest(selection), 'selection': selection}


def _selection_error(path: str, message: str, action: str) -> None:
    raise AuthoringWorkError({'ok': False, 'errors': [
        {'path': path, 'message': message, 'required_action': action}]})


def apply_input_selection(work: dict, payload: Any) -> dict:
    """Apply interface choices to current work after checking their base and bindings.

    The projection is an editable intermediate, not another owner. The digest
    covers only these four fields, including absence, so independent edits to
    content and acquired context remain in the returned actual work.
    """
    current = input_selection(work)
    fields = {'artifact_type', 'state', 'base_sha256', 'selection'}
    if not isinstance(payload, dict) or set(payload) != fields:
        _selection_error('$', 'input selection requires artifact_type, state, base_sha256 and selection',
                         'Refresh the selection draft from the current work and edit its selection object.')
    if payload['artifact_type'] != 'authoring-input-selection' or payload['state'] != 'intermediate':
        _selection_error('$', 'input selection must be an intermediate authoring-input-selection',
                         'Refresh the selection draft from the current work.')
    base = payload['base_sha256']
    if not isinstance(base, str) or len(base) != 64 or any(char not in '0123456789abcdef' for char in base):
        _selection_error('/base_sha256', 'input selection base must be a lowercase SHA-256',
                         'Refresh the selection draft from the current work.')
    selected = payload['selection']
    if not isinstance(selected, dict) or set(selected) - set(INPUT_SELECTION_FIELDS):
        _selection_error('/selection', 'selection permits only ' + ', '.join(INPUT_SELECTION_FIELDS),
                         'Refresh the draft and keep only the named interface choices in selection.')
    try:
        _json(selected)
    except (TypeError, ValueError, UnicodeError) as error:
        _selection_error('/selection', str(error), 'Supply finite UTF-8 JSON interface choices.')
    # An exact retry cannot overwrite anything, including after a successful
    # write whose response was lost. Absence is distinct from an explicit null.
    if base != current['base_sha256'] and digest(selected) != current['base_sha256']:
        _selection_error('/base_sha256', 'the interface choices changed since this draft was created',
                         'Refresh the selection draft from current work and reapply the intended interface choices.')
    result = copy.deepcopy(work)
    for key in INPUT_SELECTION_FIELDS:
        result['content'].pop(key, None)
    result['content'].update(copy.deepcopy(selected))
    report = validate_work(result, complete=False)
    if not report['ok']:
        for row in report['errors']:
            row.setdefault('required_action', 'Correct the reported interface choice in selection using the model_input schema.')
        raise AuthoringWorkError(report)
    # Use the same target, source and binding validations as actual assembly.
    from authoring_input import resolve_input
    resolve_input(result)
    return result


def edit_value(work: dict, pointer: str, value: Any = _UNSET, *, operation: str = 'replace') -> dict:
    """Apply one exact JSON Pointer edit to the actual candidate."""
    _checked(work, complete=False)
    if operation not in ('add', 'replace', 'remove'):
        raise ValueError('edit operation must be add, replace or remove')
    if (operation == 'remove') != (value is _UNSET):
        raise ValueError('add and replace require a value; remove has no value')
    tokens = _tokens(pointer)
    result = copy.deepcopy(work)
    if not tokens:
        if operation == 'remove':
            raise ValueError('the candidate root must remain a JSON object')
        result['content'] = copy.deepcopy(value)
    else:
        parent_pointer = ''.join('/' + _escape(token) for token in tokens[:-1])
        parent, key = _select(result['content'], parent_pointer), tokens[-1]
        if isinstance(parent, dict):
            if operation != 'add' and key not in parent:
                raise ValueError('edit pointer does not select an existing value')
            if operation == 'remove':
                del parent[key]
            else:
                parent[key] = copy.deepcopy(value)
        elif isinstance(parent, list):
            index = _index(key, len(parent), append=operation == 'add')
            if operation == 'add':
                parent.insert(index, copy.deepcopy(value))
            elif operation == 'remove':
                parent.pop(index)
            else:
                parent[index] = copy.deepcopy(value)
        else:
            raise ValueError('edit pointer parent is a scalar')
    _checked(result, complete=False)
    return result


def replace_text(work: dict, pointer: str, old: str, new: str) -> dict:
    """Replace one unambiguous literal span and preserve every other character."""
    _checked(work, complete=False)
    current = _select(work['content'], pointer)
    return edit_value(work, pointer, replace_spans(current, [(old, new)]))


def replace_spans(current: str, edits: Sequence[Sequence[str]]) -> str:
    """Match each exact span once in the same original, independent of edit order."""
    regions = []
    for old, new in edits:
        if not isinstance(current, str) or not isinstance(old, str) or not isinstance(new, str):
            raise ValueError('literal replacement requires a selected string and text values')
        if not old:
            raise ValueError('literal replacement requires a nonempty existing span')
        start = current.find(old)
        if start < 0 or current.find(old, start + 1) >= 0:
            raise ValueError('literal replacement requires exactly one occurrence of the existing span')
        regions.append((start, start + len(old), new))
    parts, cursor = [], 0
    for start, end, value in sorted(regions):
        if start < cursor:
            raise ValueError('overlapping edits require one replacement covering the affected passage')
        parts.extend((current[cursor:start], value))
        cursor = end
    return ''.join(parts) + current[cursor:]


def _assignment(value: str) -> tuple[str, str]:
    name, separator, body = value.partition('=')
    if not separator or not name.strip():
        raise ValueError('named input must use ID=VALUE')
    return name, body


def _proposals(values: list[str] | None) -> dict | None:
    if values is None:
        return None
    proposals = {}
    for value in values:
        key, separator, text = value.partition('=')
        if not separator or not key.strip() or not text.strip():
            _selection_error('/basis/depiction/proposals', 'each proposal needs an ID and a picture description',
                             _PROPOSAL_ACTION)
        if key in proposals:
            _selection_error('/basis/depiction/proposals', 'duplicate proposal ID', _PROPOSAL_ACTION)
        proposals[key] = text
    if len(proposals) < 2:
        _selection_error('/basis/depiction/proposals', 'a comparison needs at least two proposals', _PROPOSAL_ACTION)
    return proposals


def _comparison_context(basis: dict, path: Path, *, basis_only: bool) -> dict:
    """Read the proposals with their original constraints at the current comparison owner."""
    task = depiction_task(basis, path=path, basis_only=basis_only)
    if task is None:
        return {}
    if not task['proposals']:
        return {'depiction': task}
    task.update({key: copy.deepcopy(basis[key]) for key in
                 ('request', 'focus', 'subjects', 'requirements', 'applications', 'change_scope') if key in basis})
    for application in task['applications'].values():
        source = basis['sources'][application['source']]
        if source['format'] == 'binary':
            application['source_sha256'] = source['sha256']
            application['origin'] = copy.deepcopy(source['origin'])
        else:
            application['value'] = source_value(source, application['pointer'])
    return {'depiction': task}


def _read_source(path: Path) -> dict:
    raw = path.read_bytes()
    if path.suffix.lower() == '.json':
        kind = 'json'
    else:
        try:
            raw.decode('utf-8')
            kind = 'text'
        except UnicodeDecodeError:
            kind = 'binary'
    return acquire_source(raw, format=kind, origin={'path': str(path.absolute())})


def _selection_arguments(parser) -> None:
    parser.add_argument('--request', type=Path, help='Acquire the exact current request from UTF-8 text')
    parser.add_argument('--source', action='append', default=[], metavar='ID=FILE', help='Acquire a source without applying it')
    parser.add_argument('--application', action='append', default=[], metavar='APP=SOURCE#POINTER', help='Select actual acquired material')
    parser.add_argument('--application-scope', action='append', default=[], metavar='APP=TEXT',
                        help='Set the authored region, subject and contribution for one selected source use')
    parser.add_argument('--subject', action='append', default=[], metavar='SUBJECT=APP[,APP...]', help='Assign selected definitions to a subject')
    parser.add_argument('--requirement', action='append', metavar='APP', help='Select current requirement applications')
    parser.add_argument('--focus', choices=['character', 'supporting-setting'])


def _selections(args, basis: dict | None = None) -> dict:
    result = {key: copy.deepcopy((basis or {}).get(key, {})) for key in ('sources', 'applications', 'subjects')}
    for field, identifiers in [('applications', getattr(args, 'remove_application', [])),
                                ('subjects', getattr(args, 'remove_subject', []))]:
        for ident in identifiers:
            if ident not in result[field]:
                raise ValueError(f'{field} has no current selection named {ident!r}')
            del result[field][ident]
    for value in args.source:
        ident, path = _assignment(value)
        result['sources'][ident] = _read_source(Path(path))
    for value in args.application:
        ident, selection = _assignment(value)
        source, separator, pointer = selection.partition('#')
        if not separator:
            raise ValueError('application must use APP=SOURCE#POINTER; root selection ends with #')
        application = result['applications'].setdefault(ident, {})
        application.update(source=source, pointer=pointer)
    for value in args.application_scope:
        ident, scope = _assignment(value)
        if ident not in result['applications']:
            raise ValueError('application scope names an absent application: ' + ident)
        if not scope.strip():
            raise ValueError('application scope must be nonempty text: ' + ident)
        result['applications'][ident]['scope'] = scope
    for value in args.subject:
        ident, definitions = _assignment(value)
        result['subjects'][ident] = definitions.split(',')
    if args.request is not None:
        result['request'] = args.request.read_bytes().decode('utf-8')
    if args.requirement is not None:
        result['requirements'] = args.requirement
    if args.focus is not None:
        result['focus'] = args.focus
    return result


def _selection_task(work: dict, work_path: Path, draft_path: Path, out_dir: Path,
                    *, needs_refresh: bool = False, runtime_args: Sequence[str] = (),
                    target: dict | None = None) -> dict:
    """Show the acquired context and the actual owners of interface choices."""
    import shlex
    import sys
    from authoring_input import CONTROL_FIELDS
    from model_prompt_input import uses_tag_input
    content = work['content']
    if target is None and content.get('model'):
        from authoring_input import matching_catalog_models
        from catalog_retrieval.runtime import load_pack_catalog
        from pack_manager import PackError
        try:
            matches = matching_catalog_models(content['model'], load_pack_catalog())
            target = matches[0] if len(matches) == 1 else None
        except (PackError, OSError, ValueError):
            # The draft stays editable until the current catalog can be applied.
            target = None
    tags = uses_tag_input(target or content.get('model_record'))
    path = str(work_path.resolve())
    draft = str(draft_path.resolve())
    out = str(out_dir.resolve())
    base = [sys.executable, str(Path(__file__).resolve()), 'select-input', path]
    refresh = [*base, '--draft', draft, '--out-dir', out, *runtime_args]
    apply = [*base, '--file', draft, '--out-dir', out, *runtime_args]
    reading = [sys.executable, str(Path(__file__).with_name('execution_routes.py').resolve()),
               'read', '--work', path, '--reading-ledger',
               str(work_path.with_name(work_path.stem + '.reads.jsonl').resolve()),
               '--fresh-context', '--all', '--view', 'text', '--page-bytes', 'auto']
    reading_commands = {stage: shlex.join([*reading, '--stage', stage, *runtime_args])
                        for stage in ('definition', 'depiction', 'rendition')}
    basis = work['basis']
    chosen = selected_depiction(basis)
    comparison = depiction_task(basis, path=work_path) if chosen is None else None
    source_rows = {}
    for ident, source in basis['sources'].items():
        source_rows[ident] = {'format': source['format'], 'sha256': source['sha256'],
                              'origin': copy.deepcopy(source['origin']),
                              'owner': {'path': path, 'pointer': '/basis/sources/' + _escape(ident)}}
    return {'artifact_type': 'authoring-input-selection-task', 'state': 'intermediate',
            'operation': basis['operation'], 'focus': basis['focus'],
            'request': basis['request'], 'request_sha256': basis['request_sha256'],
            **({'depiction': comparison} if comparison is not None else {}),
            **({'selected_depiction': chosen} if chosen is not None else {}),
            'current_stage': None,
            'stage_action': ('Choose the applicable definition, depiction or rendition stage for the current work '
                             'and read its routed originals.' + (' ' + _RENDITION_GUIDANCE if chosen is not None else '')),
            'sources': source_rows, 'applications': copy.deepcopy(basis['applications']),
            'subjects': copy.deepcopy(basis['subjects']), 'requirements': copy.deepcopy(basis['requirements']),
            'interface_choices': {'target': 'Select model or model_record; select service in model_input when needed.',
                                  'model_input_fields': list(CONTROL_FIELDS) + ([] if tags else ['images']),
                                  **({'mode': 'text-to-image'} if tags else {
                                      'image_fields': ['source', 'id', 'applications'],
                                      'model_input_schema': {'path': str(SCHEMA.resolve()), 'pointer': '/$defs/model_input'}})},
            'editable': {'selection': {'path': draft, 'pointer': '/selection',
                                       'fields': list(INPUT_SELECTION_FIELDS)},
                         **({} if tags else {'images': {'path': draft, 'pointer': '/selection/model_input/images'}}),
                         'native_choices': {'path': draft, 'pointer': '/selection/model_input'},
                         'applications': {'path': path, 'pointer': '/basis/applications'},
                         'subjects': {'path': path, 'pointer': '/basis/subjects'}},
            'action': ('Refresh this draft from the current work before further interface edits. '
                       if needs_refresh else 'Edit the selection draft with current interface choices. ') +
                      'Apply target and service choices to read their guidance, then refine the selected inputs.',
            'refresh_command': shlex.join(refresh), 'apply_command': shlex.join(apply),
            'rendition_command': shlex.join([*apply, '--for-rendition']), 'reading_commands': reading_commands}


def _new_selection_draft(work: dict, work_path: Path) -> Path:
    """Create a nearby selection draft without replacing an existing file."""
    stem = work_path.stem + '.input-selection'
    number = 1
    while True:
        suffix = '' if number == 1 else '-' + str(number)
        path = work_path.with_name(stem + suffix + '.json')
        try:
            c.atomic(path, c.encoded(input_selection(work)), replace=False)
            return path
        except FileExistsError:
            number += 1


def _check_input_paths(work_path: Path, selection_path: Path | None = None, out_dir: Path | None = None) -> None:
    """Keep the actual work and selection from colliding with generated views."""
    paths = [work_path.resolve()]
    if selection_path is not None:
        selection_path = selection_path.resolve()
        if paths[0] == selection_path:
            raise ValueError('selection draft must differ from the actual work file')
        paths.append(selection_path)
    if out_dir is None:
        return
    root = out_dir.resolve()
    outputs = {root / name for name in ('input-view.json', 'resolved-prompt.txt', 'resolved-negative.txt',
                                       'request-fields.json', 'rendition-task.json', 'assemblies.jsonl')}
    for path in paths:
        if path in outputs or root / 'sources' in path.parents or root / 'assemblies' in path.parents:
            raise ValueError('work and selection files must differ from generated input output paths')


def _write_input_files(assembled: dict, out_dir: Path) -> tuple[Path, dict]:
    """Publish the current assembled view and exact text using the shared paths."""
    view_path = out_dir / 'input-view.json'
    c.atomic_write_json(view_path, assembled)
    text_paths = {}
    for channel in ('prompt', 'negative'):
        path = out_dir / ('resolved-' + channel + '.txt')
        c.atomic(path, assembled[channel].encode('utf-8'), replace=True)
        text_paths[channel + '_file'] = str(path.resolve())
    if assembled.get('request_fields') is not None:
        c.atomic_write_json(out_dir / 'request-fields.json', assembled['request_fields'])
    else:
        (out_dir / 'request-fields.json').unlink(missing_ok=True)
    return view_path, text_paths


def _existing_input_file(root: Path, relative: str) -> tuple[Path, bytes | None]:
    """Read an output location without accepting a directory or redirected path."""
    path = c.local(root, relative, exists=False)
    if path.exists():
        if not path.is_file():
            _selection_error('/input/' + relative, 'the output location is not a regular file',
                             'Choose another output directory or move the conflicting entry.')
        return path, c.read(path)
    return path, None


def _publish_selection_input(stage: Path, out_dir: Path, work_path: Path, updated: dict,
                             journal_before: bytes | None, work_before: bytes) -> None:
    """Publish a staged selection input and roll back ordinary write failures."""
    root = out_dir.absolute()
    if root.exists() and not root.is_dir():
        _selection_error('/input', 'the output location is not a directory',
                         'Choose another output directory or move the conflicting entry.')
    immutable = sorted(path for name in ('sources', 'assemblies')
                       for path in (stage / name).rglob('*') if path.is_file())
    copies = []
    for staged in immutable:
        relative = staged.relative_to(stage).as_posix()
        target, existing = _existing_input_file(root, relative)
        raw = staged.read_bytes()
        if existing is not None and existing != raw:
            _selection_error('/input/' + relative, 'the derived input location contains different bytes',
                             'Choose another output directory or restore the acquired bytes at that location.')
        if existing is None:
            copies.append((target, raw))
    mutable = []
    for relative in ('assemblies.jsonl', 'input-view.json', 'resolved-prompt.txt', 'resolved-negative.txt',
                     'request-fields.json', 'rendition-task.json'):
        target, existing = _existing_input_file(root, relative)
        if relative == 'assemblies.jsonl' and existing != journal_before:
            _selection_error('/input/assemblies.jsonl', 'the assembly journal changed during input preparation',
                             'Retry the selection apply against the current assembly journal.')
        source = stage / relative
        replacement = source.read_bytes() if source.is_file() else None
        mutable.append((target, existing, replacement))
    if c.read(work_path) != work_before:
        _selection_error('/work', 'the work changed during input preparation',
                         'Retry against the current work; refresh the selection if its interface choices changed.')
    created, applied = [], []
    try:
        for target, raw in copies:
            try:
                c.atomic(target, raw, replace=False)
            except FileExistsError:
                if c.read(target) != raw:
                    raise
            except BaseException:
                if target.is_file() and c.read(target) == raw:
                    created.append((target, raw))
                raise
            else:
                created.append((target, raw))
        for target, previous, replacement in mutable:
            relative = target.relative_to(root).as_posix()
            _, current = _existing_input_file(root, relative)
            if current != previous:
                _selection_error('/input/' + relative, 'the input output changed during publication',
                                 'Retry the selection apply against the current output directory.')
            if replacement == previous:
                continue
            applied.append((target, previous, replacement))
            if replacement is None:
                target.unlink(missing_ok=True)
                c.fsync_dir(target.parent)
            else:
                c.atomic(target, replacement, replace=True)
        if c.read(work_path) != work_before:
            _selection_error('/work', 'the work changed during input publication',
                             'Retry against the current work; refresh the selection if its interface choices changed.')
        work_after = (json.dumps(updated, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
        applied.append((work_path, work_before, work_after))
        c.atomic_write_json(work_path, updated)
    except BaseException as failure:
        rollback_errors = []
        for target, previous, replacement in reversed(applied):
            try:
                current = c.read(target) if target.exists() else None
                if current == replacement:
                    if previous is None:
                        target.unlink(missing_ok=True)
                        c.fsync_dir(target.parent)
                    else:
                        c.atomic(target, previous, replace=True)
                elif current != previous:
                    raise ValueError('the file changed outside the selection owner')
            except (OSError, ValueError) as error:
                rollback_errors.append({'path': str(target), 'message': str(error)})
        for target, raw in reversed(created):
            try:
                if target.is_file() and c.read(target) == raw:
                    target.unlink()
                    c.fsync_dir(target.parent)
            except (OSError, ValueError) as error:
                rollback_errors.append({'path': str(target), 'message': str(error)})
        if rollback_errors:
            raise AuthoringWorkError({'ok': False, 'errors': [{
                'path': '/input', 'message': 'the selection apply failed and some output files could not be restored',
                'required_action': 'Inspect the listed files and restore the intended work and input before retrying.',
                'rollback_errors': rollback_errors}]}) from failure
        raise


def main(argv: Sequence[str] | None = None) -> int:
    import operation_context
    from pack_runtime_cli import add_pack_runtime_arguments, has_pack_runtime_arguments, resolve_pack_runtime
    parser = operation_context.ArgumentParser(description=__doc__.split('\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    import authoring_turn
    turn = commands.add_parser('turn', help='Acquire, revise or branch one conversational work and inspect its inputs')
    authoring_turn.add_arguments(turn)
    add_pack_runtime_arguments(turn)
    begin = commands.add_parser('begin', help='Acquire context, initialize one actual candidate and issue its input-selection task')
    begin.add_argument('--operation', choices=['compose', 'amend'], required=True)
    _selection_arguments(begin)
    begin.add_argument('--baseline', type=Path, help='Acquire actual previous content for amendment or comparison. '
                       'Use the revision guidance when writing from this baseline.')
    initial = begin.add_mutually_exclusive_group()
    initial.add_argument('--content', type=Path, help='Import an existing supplied candidate JSON for compose')
    initial.add_argument('--prompt', type=Path, help='Import UTF-8 prompt text into new candidate content')
    begin.add_argument('--negative', type=Path, help='Import UTF-8 negative text into new candidate content')
    begin.add_argument('--out', type=Path, required=True,
                       help='Actual work file; a separate nearby interface selection draft is created without replacing an existing draft')
    add_pack_runtime_arguments(begin)
    context = commands.add_parser('context', help='Update acquired sources and current selections')
    context.add_argument('work', type=Path)
    context.add_argument('--basis-only', action='store_true', help='Edit an explicit basis document whose candidate is owned by a saved adapter')
    _selection_arguments(context)
    context.add_argument('--remove-application', action='append', default=[], metavar='APP', help='Remove a current application, retaining its acquired source')
    context.add_argument('--remove-subject', action='append', default=[], metavar='SUBJECT', help='Remove a current subject assignment')
    depiction = context.add_mutually_exclusive_group()
    depiction.add_argument('--proposal', action='append', metavar='ID=TEXT',
                           help='Open or replace a comparison for composition or an explicit depiction amendment. '
                                'Supply at least two distinct picture descriptions. Choose later in a separate call.')
    depiction.add_argument('--choose', metavar='ID',
                           help='Select or revise the author proposal used for rendition. This grants no source authority.')
    depiction.add_argument('--clear-depiction', action='store_true',
                           help='Withdraw this comparison and its choice while retaining the actual candidate and sources.')
    edit = commands.add_parser('edit', help='Apply an exact JSON Pointer operation to actual content')
    edit.add_argument('work', type=Path)
    edit.add_argument('--pointer', required=True)
    edit.add_argument('--operation', choices=['add', 'replace', 'remove'], default='replace',
                      help='Use add for a missing field such as the first /prompt. The default replace and remove require an existing value.')
    edit_input = edit.add_mutually_exclusive_group()
    edit_input.add_argument('--value-file', type=Path, help='Read the actual value as JSON')
    edit_input.add_argument('--text-file', type=Path, help='Read the actual value as UTF-8 text')
    replace = commands.add_parser('replace-text', help='Replace one exact literal span in actual content')
    replace.add_argument('work', type=Path)
    replace.add_argument('--pointer', required=True)
    replace.add_argument('--old-file', type=Path, required=True)
    replace.add_argument('--new-file', type=Path, required=True)
    for name, help_text in [('inspect', 'Resolve the current draft, including unfinished work'),
                            ('check', 'Check completed work and its selected character definitions')]:
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument('work', type=Path)
    compare = commands.add_parser('compare', help='Read actual candidates together and derive shared values and differences')
    compare.add_argument('works', type=Path, nargs='+', metavar='WORK')
    compare.add_argument('--out', type=Path, help='Save the derived intermediate comparison report')
    select = commands.add_parser('select-input', help='Refresh or apply a restricted interface selection to the current work')
    select.add_argument('work', type=Path)
    select_mode = select.add_mutually_exclusive_group(required=True)
    select_mode.add_argument('--draft', type=Path, help='Create or refresh only model, model_record, weighting and model_input from current work')
    select_mode.add_argument('--file', type=Path, help='Apply these interface fields to current content; omitted fields are removed and stale choices are refused')
    select.add_argument('--out-dir', type=Path, help='Materialize input here with --file; with --draft, retain this location in returned actions')
    select.add_argument('--for-rendition', action='store_true',
                        help='With --file, issue the rendition task and show any verbatim scope insertions. Each selected image needs scoped applications')
    add_pack_runtime_arguments(select)
    assembled = commands.add_parser('input', help='Assemble the input and show verbatim_scope_uses (exact scope insertions in resolved text) before and after edits')
    assembled.add_argument('work', type=Path)
    assembled.add_argument('--out-dir', required=True, type=Path,
                           help='Task-local actual images, resolved prompt/negative files, input view and field template')
    input_mode = assembled.add_mutually_exclusive_group()
    input_mode.add_argument('--complete', action='store_true',
                            help='Require the actual prompt and inspect its target contract for text delivery')
    input_mode.add_argument('--for-rendition', action='store_true',
                            help='Derive a pre-writing task from actual input; each selected image needs scoped applications')
    add_pack_runtime_arguments(assembled)
    for name, help_text in [('extract', 'Extract actual intermediate content for authoring or investigation'),
                            ('export', 'Validate and export an actual completed candidate value')]:
        output = commands.add_parser(name, help=help_text)
        output.add_argument('work', type=Path)
        output.add_argument('--pointer', help='JSON Pointer within the selected value; defaults to /prompt for content or the root for --basis')
        output.add_argument('--out', type=Path, required=True)
        if name == 'export':
            add_pack_runtime_arguments(output)
        else:
            output.add_argument('--basis', action='store_true', help='Extract the actual acquired basis for a production task; this remains an intermediate artifact')
    args = parser.parse_args(argv)

    def draft_runtime():
        if not has_pack_runtime_arguments(args):
            return []
        from catalog_api import configure_pack_runtime
        runtime = resolve_pack_runtime(parser, args)
        configure_pack_runtime(runtime.settings)
        return runtime.command_arguments()

    try:
        if args.command == 'turn':
            from catalog_api import configure_pack_runtime
            configure_pack_runtime(resolve_pack_runtime(parser, args).settings)
            report = authoring_turn.run(args)
        elif args.command == 'begin':
            runtime_args = draft_runtime()
            content = c.decode(args.content.read_bytes()) if args.content else None
            if args.prompt or args.negative:
                content = {} if content is None else content
                for key in ('prompt', 'negative'):
                    path = getattr(args, key)
                    if path:
                        content[key] = path.read_bytes().decode('utf-8')
            work = begin_work(operation=args.operation, **_selections(args),
                              baseline=c.decode(args.baseline.read_bytes()) if args.baseline else None,
                              content=content)
            draft_path = _new_selection_draft(work, args.out)
            try:
                c.atomic_write_json(args.out, work)
            except BaseException:
                draft_path.unlink(missing_ok=True)
                raise
            out_dir = args.out.with_name(args.out.stem + '.input')
            report = {'ok': True, 'work': str(args.out), 'validation': validate_work(work),
                      'selection_draft': str(draft_path.resolve()),
                      'selection_task': _selection_task(work, args.out, draft_path, out_dir,
                                                        runtime_args=runtime_args)}
            if work['basis']['baseline'] is not None:
                report['authoring_guidance'] = {
                    'document_path': 'references/runtime/authoring-work.md#write-the-revised-image',
                    'action': 'Inspect the retained frame and requested scope. Read the revision guidance and use '
                              'the selected actual input when editing the existing wording.'}
        elif args.command == 'compare':
            if args.out is not None and args.out.resolve() in {path.resolve() for path in args.works}:
                raise ValueError('comparison output must differ from the candidate files')
            report = compare_works([c.decode(path.read_bytes()) for path in args.works],
                                   labels=[str(path) for path in args.works])
            if args.out is not None:
                c.atomic_write_json(args.out, report)
        else:
            from contextlib import nullcontext
            changes_work = args.command in ('context', 'edit', 'replace-text', 'select-input')
            # Share the actual document lock with Production source acquisition.
            # Read the current revision only after obtaining ownership.
            with c.file_lock(args.work) if changes_work else nullcontext():
                work_before = args.work.read_bytes()
                work = c.decode(work_before)
                if args.command == 'context':
                    basis = expand_basis(work if args.basis_only else work['basis'])
                    updated = revise_basis(basis, **_selections(args, basis), proposals=_proposals(args.proposal),
                                           choose=args.choose, clear_depiction=args.clear_depiction)
                    if args.basis_only:
                        work = updated
                    else:
                        work['basis'] = updated
                elif args.command == 'edit':
                    value = (c.decode(args.value_file.read_bytes()) if args.value_file else
                             args.text_file.read_bytes().decode('utf-8') if args.text_file else _UNSET)
                    work = edit_value(work, args.pointer, value, operation=args.operation)
                elif args.command == 'replace-text':
                    work = replace_text(work, args.pointer, args.old_file.read_bytes().decode('utf-8'),
                                        args.new_file.read_bytes().decode('utf-8'))
                if args.command in ('context', 'edit', 'replace-text'):
                    basis_only = args.command == 'context' and args.basis_only
                    c.atomic_write_json(args.work, stored_basis(work) if basis_only else work)
                    report = {'ok': True, 'basis' if basis_only else 'work': str(args.work),
                              'validation': validate_work({'basis': work, 'content': {}} if basis_only else work)}
                    if args.command == 'context':
                        report.update(_comparison_context(updated, args.work, basis_only=basis_only))
                elif args.command == 'inspect':
                    report = resolve_work(work, complete=False)
                elif args.command == 'check':
                    report = validate_work(work, complete=True, require_subject=True)
                elif args.command == 'select-input':
                    if args.draft is not None:
                        if args.for_rendition:
                            raise ValueError('--for-rendition requires --file to apply a selection')
                        _check_input_paths(args.work, args.draft)
                        runtime_args = draft_runtime()
                        draft = input_selection(work)
                        c.atomic_write_json(args.draft, draft)
                        out_dir = args.out_dir or args.work.with_name(args.work.stem + '.input')
                        report = {'ok': True, 'work': str(args.work.resolve()),
                                  'selection_draft': str(args.draft.resolve()),
                                  'selection_task': _selection_task(work, args.work, args.draft, out_dir,
                                                                    runtime_args=runtime_args)}
                    else:
                        if args.out_dir is None:
                            raise ValueError('--file requires --out-dir to materialize the actual input')
                        _check_input_paths(args.work, args.file, args.out_dir)
                        from catalog_api import configure_pack_runtime
                        from authoring_input import materialize_input, rendition_task
                        from tempfile import TemporaryDirectory
                        runtime = resolve_pack_runtime(parser, args)
                        configure_pack_runtime(runtime.settings)
                        updated = apply_input_selection(work, c.decode(args.file.read_bytes()))
                        _, journal_before = _existing_input_file(args.out_dir.absolute(), 'assemblies.jsonl')
                        with TemporaryDirectory(prefix='authoring-input-selection-') as directory:
                            stage = Path(directory)
                            if journal_before is not None:
                                c.atomic(stage / 'assemblies.jsonl', journal_before, replace=False, durable=False)
                            assembled = materialize_input(updated, stage, for_rendition=args.for_rendition)
                            _write_input_files(assembled, stage)
                            if args.for_rendition:
                                task = rendition_task(assembled, work_path=args.work, out_dir=args.out_dir)
                                c.atomic_write_json(stage / 'rendition-task.json', task)
                            _publish_selection_input(stage, args.out_dir, args.work, updated, journal_before, work_before)
                        view_path = args.out_dir / 'input-view.json'
                        text_paths = {channel + '_file': str((args.out_dir / ('resolved-' + channel + '.txt')).resolve())
                                      for channel in ('prompt', 'negative')}
                        target = assembled.get('target') or {}
                        report = {'ok': True, 'work': str(args.work.resolve()),
                                  'selection_draft': str(args.file.resolve()),
                                  'input_view': str(view_path.resolve()),
                                  **text_paths,
                                  'target': {key: target.get(key) for key in
                                             ('requested_model', 'requested_service', 'model_id', 'service',
                                              'model_identifier', 'prompt_input')},
                                  'parameters': assembled['parameters'],
                                  'count': assembled['count'], 'request_fields': assembled['request_fields'],
                                  'unresolved': [row for row in assembled['unresolved'] if row['path'] != '/content/prompt'],
                                  'selection_task': _selection_task(updated, args.work, args.file, args.out_dir,
                                      needs_refresh=True, target=target, runtime_args=(runtime.command_arguments()
                                          if has_pack_runtime_arguments(args) else [])),
                                  'authoring_action': ('Read the applicable stage and selected model and service guidance. '
                                      'Refresh the selection and refine the current inputs as needed, then '
                                      'refresh the reading when its scope changes.')}
                        if 'images' in assembled:
                            report.update(image_root=str(args.out_dir.resolve()), images=assembled['images'])
                        if args.for_rendition:
                            task_path = args.out_dir / 'rendition-task.json'
                            report['rendition_task'] = str(task_path.resolve())
                            report['writing_context'] = task['writing_context']
                            report['authoring_action'] = task['authoring_action']
                elif args.command == 'input':
                    _check_input_paths(args.work, out_dir=args.out_dir)
                    from catalog_api import configure_pack_runtime
                    from authoring_input import materialize_input, rendition_task, writing_context
                    configure_pack_runtime(resolve_pack_runtime(parser, args).settings)
                    inspected = None
                    if args.complete:
                        from build_prompt_artifacts import check_content, inspect_content
                        inspected = inspect_content(check_content(work['content']), generation=False,
                                                    require_semantics=False, work=work)
                    assembled = materialize_input(work, args.out_dir, require_prompt=args.complete,
                                                  for_rendition=args.for_rendition)
                    view_path, text_paths = _write_input_files(assembled, args.out_dir)
                    target = assembled['target']
                    tags = target['prompt_input']['mode'] == 'tag-based'
                    report = {'ok': True, 'work': str(args.work.resolve()),
                        **text_paths,
                        'input_view': str(view_path.resolve()),
                        'request': assembled['request'], 'prompt': assembled['prompt'],
                        'negative': assembled.get('negative', ''),
                        'target': {key: target.get(key) for key in ('model_id', 'service', 'model_identifier', 'prompt_input')},
                        'parameters': assembled['parameters'],
                        'count': assembled['count'], 'request_fields': assembled['request_fields'],
                        'unresolved': assembled['unresolved'],
                        'writing_context': writing_context(assembled),
                        'authoring_action': ('Review the final positive and negative text, vocabulary choices and '
                            'native controls against the commission and applied sources. Revise the work as needed.'
                            if tags and args.complete else
                            'Assess the complete text, selected images and native fields against the request '
                            'and applied source choices. Check the contributions together, including whether added wording '
                            'preserves the assigned visual construction and serves the commissioned result. '
                            'Identify each subject from the delivered input alone. Review verbatim_scope_uses for '
                            'source notes that still need visual wording. '
                            'Deliver the derived text and fields after that judgment; revise the existing work when needed. '
                            'The reported checks establish text syntax and declared input constraints. The author owns '
                            'meaning and fidelity; provider bindings and rendered results require their actual operations.'
                            if args.complete else
                            rendition_action(assembled['operation'], tags=tags,
                                             selected_depiction=assembled.get('selected_depiction')))}
                    if 'images' in assembled:
                        report.update(image_root=str(args.out_dir.resolve()), images=assembled['images'],
                                      reference_text=assembled['reference_text'])
                    if args.for_rendition:
                        task = rendition_task(assembled, work_path=args.work, out_dir=args.out_dir)
                        task_path = args.out_dir / 'rendition-task.json'
                        c.atomic_write_json(task_path, task)
                        report['rendition_task'] = str(task_path.resolve())
                        report['authoring_action'] = task['authoring_action']
                    else:
                        # Current views advance together. Earlier inputs remain
                        # in the immutable assembly journal, not at a task path
                        # that points to a changed editable candidate.
                        (args.out_dir / 'rendition-task.json').unlink(missing_ok=True)
                    if inspected is not None:
                        report['text_contract'] = inspected['input_validation']
                        report.update(framing_review(assembled))
                elif args.command in ('extract', 'export'):
                    complete = args.command == 'export'
                    resolved = resolve_work(work, complete=complete, require_subject=complete)
                    content = resolved['content']
                    basis_selected = not complete and args.basis
                    pointer = args.pointer if args.pointer is not None else '' if basis_selected else '/prompt'
                    value = _select(work['basis'] if basis_selected else content, pointer)
                    inspection = None
                    if complete:
                        from catalog_api import configure_pack_runtime
                        configure_pack_runtime(resolve_pack_runtime(parser, args).settings)
                        if 'model_input' in content or ('prompt' in content and pointer in ('/prompt', '/negative')):
                            from build_prompt_artifacts import check_content, inspect_content
                            inspection = inspect_content(check_content(content), generation=False,
                                                         require_semantics=False, work=work)
                            if pointer in ('/prompt', '/negative') and 'model_input' in inspection:
                                value = inspection['model_input'][pointer[1:]]
                    raw = value.encode('utf-8') if isinstance(value, str) else (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
                    c.atomic(args.out, raw, replace=True)
                    report = {'ok': True, 'output': str(args.out), 'pointer': pointer,
                              'selection': 'basis' if basis_selected else 'content',
                              'state': 'complete' if complete else 'intermediate',
                              'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
                    if inspection is not None:
                        report.update(input_validation=inspection['input_validation'], target=inspection['target'])
    except AuthoringWorkError as error:
        report = error.report
    except ValueError as error:
        structured = getattr(error, 'report', None)
        if not isinstance(structured, dict):
            raise
        report = structured
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get('ok', True) else 1


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    import operation_context
    raise SystemExit(operation_context.run_cli(main))
