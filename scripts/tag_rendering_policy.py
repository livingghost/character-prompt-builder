"""Check rendering treatment against the selected tag definitions and sources."""
from __future__ import annotations

from collections.abc import Mapping

from execution_contract import decode, digest, exact, text
from model_authoring_policy import request_source
from model_contract import _apply_recommendation_exclusions
from production_diagnostics import ProductionError
from prompt_vocabulary_selection import word_key
from prompt_weighting import parse

RESTRICTED_ROLES = {'rendering-treatment', 'motion-notation'}


def validate_basis(value: dict) -> None:
    kind = value.get('kind') if isinstance(value, dict) else None
    if kind not in {'user-request', 'adopted-source'}:
        raise ValueError('rendering basis must name the user request or an applied adopted source')
    exact(value, {'kind', 'quote'} | ({'source'} if kind == 'adopted-source' else set()), 'rendering basis')
    text(value['quote'], 'literal rendering instruction')
    if kind == 'adopted-source':
        text(value['source'], 'applied source identity')


def user_instruction(task: Mapping, read, quote: str) -> dict | None:
    """Resolve a literal instruction from the current or an acquired earlier commission."""
    text(quote, 'literal user instruction')
    current = request_source(task, read)
    if current is not None and quote in current['text']:
        return current
    path = task.get('work_basis')
    if path is None:
        return None
    raw = read(path)
    context = decode(raw)
    from authoring_work import source_bytes
    matching = []
    for ident, record in context.get('sources', {}).items():
        if (record.get('origin') or {}).get('kind') != 'current-request':
            continue
        if record.get('format') != 'text' or quote not in record.get('data', ''):
            continue
        source = source_bytes(record)
        if ident != 'request:' + digest(source):
            raise ValueError('a retained request differs from its acquired identity')
        matching.append({'id': ident, 'path': path, 'sha256': digest(raw), 'text': source.decode('utf-8')})
    if len(matching) > 1:
        raise ValueError('the instruction occurs in several retained commissions; quote its distinct applicable passage')
    return matching[0] if matching else None


def acquire_sources(task: Mapping, read, *, intent: Mapping | None = None) -> dict:
    """Use only the actual request and the adopted source explicitly applied to this task."""
    result = {'request': None, 'source': None}
    basis = ((intent or {}).get('selection') or {}).get('basis')
    if basis is None:
        return result
    validate_basis(basis)
    if basis['kind'] == 'user-request':
        result['request'] = user_instruction(task, read, basis['quote'])
        return result
    if task.get('work_basis') is None:
        raise ValueError('a tag rendering choice needs the adopted source acquired by this task')
    context = decode(read(task['work_basis']))
    selected = next((row for row in task.get('sources', ()) if row.get('id') == basis['source']
                     and row.get('disposition') == 'applied' and row.get('applications')), None)
    if selected is None or not any(row['source'] == basis['source'] for row in context['applications'].values()):
        raise ValueError('rendering basis does not identify an applied adopted source')
    raw = read(selected['path'])
    result['source'] = {'id': basis['source'], 'path': selected['path'], 'sha256': digest(raw),
                        'text': raw.decode('utf-8')}
    return result


def _basis_text(basis: dict, sources: dict) -> str:
    validate_basis(basis)
    selected = sources['source' if basis['kind'] == 'adopted-source' else 'request']
    if (selected is None or ('source' in basis and selected.get('id') != basis['source'])
            or basis['quote'] not in selected['text']):
        raise ValueError('rendering basis quote must occur in its acquired user or adopted source text')
    return basis['quote']


def _restricted(choice: dict, tag: str) -> bool:
    definitions = choice.get('definitions') or []
    selected = choice.get('selected_category')
    if selected is not None:
        definitions = [row for row in definitions if row['category'] == selected]
        if not definitions:
            raise ValueError(f'the selected dictionary sense of {tag!r} was never searched')
    restricted = {row['entry'].get('prompt_role', row['category_definition'].get('prompt_role'))
                  in RESTRICTED_ROLES for row in definitions}
    if len(restricted) > 1:
        raise ValueError(f'choose the actual dictionary sense of {tag!r} before using it')
    return True in restricted


def _bounds(value: str, location: Mapping) -> tuple[int, int]:
    start, end = location['start'], location['end']
    while start < end and value[start].isspace():
        start += 1
    while end > start and value[end - 1].isspace():
        end -= 1
    return start, end


def _complete_spans(value: str, expression: str, clauses: list) -> list[tuple[int, int]]:
    """Locate literal matches that do not start or end inside another tag."""
    if not expression:
        return []
    tags = [_bounds(value, tag['range']) for clause in clauses for tag in clause['tags']]
    spans = []
    start = value.find(expression)
    while start >= 0:
        end = start + len(expression)
        if not any(left < start < right or left < end < right for left, right in tags):
            spans.append((start, end))
        start = value.find(expression, start + 1)
    return spans


def recommendation_spans(record: Mapping, prompt: str, negative: str, clauses: dict, exclusions=()) -> dict:
    """Exempt one complete copy of each model recommendation in its actual channel."""
    spans = {'positive': [], 'negative': []}
    for role, field in [('positive', 'recommended_positive_prompt'), ('negative', 'recommended_negative_prompt')]:
        text = _apply_recommendation_exclusions((record.get(field) or '').strip(), exclusions, field)
        channel = ('positive' if role == 'negative' and record.get('negative_transport_mode')
                   in {'integrated-critical', 'retained-only'} else role)
        matches = _complete_spans(prompt if channel == 'positive' else negative, text, clauses[channel])
        if matches:
            spans[channel].append(matches[0])
    return spans


def contains_span(value: str, span: tuple[int, int], location: Mapping) -> bool:
    start, end = _bounds(value, location)
    return span[0] <= start and end <= span[1]


def require_style(record: Mapping, *, prompt: str, negative: str, vocabulary: dict, syntax: str,
                  intent: Mapping | None = None, sources: dict | None = None, exclusions=(),
                  rating: str | None = None) -> None:
    """Allow model-recommended treatment and grounded authored rendering treatment."""
    sources = sources if sources is not None else {'request': None, 'source': None}
    by_id = {row['id']: row.get('choice') or {} for row in vocabulary['entries']}
    intent = intent or {}
    selection = intent.get('selection') or {}
    basis = selection.get('basis')
    clauses = {'positive': parse(prompt, syntax)['clauses'], 'negative': parse(negative, syntax)['clauses']}
    protected = recommendation_spans(record, prompt, negative, clauses, exclusions)['positive']
    grounded_spans = []
    if basis is not None:
        _basis_text(basis, sources)
        if basis['kind'] == 'user-request' and selection.get('chosen_by') == 'agent':
            raise ProductionError('TAG_PROMPT_PROBLEM',
                'A user-request rendering basis requires a tag treatment selected by the user.',
                phase='render-intent', pointer='$.render_intent.selection',
                required_action='Bind a treatment actually selected by the user or apply an adopted treatment in scope. '
                                'When none was selected, keep only the operation and remove the extra rendering '
                                'or motion-notation terms from the positive prompt.',
                guidance={'document_path': 'references/runtime/render-contract.md#choose-the-visual-treatment'})
        expressions = [intent.get('prompt_expression', '')]
        expressions.extend(row['prompt_expression'] for row in intent.get('regional_overrides', ()))
        for expression in expressions:
            spans = _complete_spans(prompt, expression, clauses['positive'])
            if len(spans) != 1:
                raise ValueError('bind the grounded rendering to one exact positive prompt expression')
            grounded_spans.append(spans[0])
    elif any(field in intent for field in ('axes', 'preset', 'prompt_expression', 'regional_overrides')):
        raise ValueError('tag-based authored rendering requires a literal user or adopted-source basis')
    for clause in clauses['positive']:
        for tag in clause['tags']:
            term = word_key(tag['text'])
            if rating is not None and term == word_key(rating):
                continue
            if any(contains_span(prompt, span, tag['range']) for span in protected):
                continue
            choice = by_id.get(f'positive:{clause["index"]}:{term}', {})
            if _restricted(choice, term) and not any(
                    contains_span(prompt, span, tag['range']) for span in grounded_spans):
                raise ValueError(f'rendering tag {term!r} needs an actual user or applied adopted-source rendering basis '
                                 'bound to its positive prompt expression')
