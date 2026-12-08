"""Check rendering treatment against the selected tag definitions and sources."""
from __future__ import annotations

from collections.abc import Mapping

from execution_contract import decode, digest, exact, text
from model_authoring_policy import request_source
from model_contract import _apply_recommendation_exclusions
from prompt_vocabulary_selection import word_key
from prompt_weighting import parse

ROLE = 'rendering-treatment'


def validate_basis(value: dict) -> None:
    kind = value.get('kind') if isinstance(value, dict) else None
    if kind not in {'user-request', 'adopted-source'}:
        raise ValueError('rendering basis must name the user request or an applied adopted source')
    exact(value, {'kind', 'quote'} | ({'source'} if kind == 'adopted-source' else set()), 'rendering basis')
    text(value['quote'], 'literal rendering instruction')
    if kind == 'adopted-source':
        text(value['source'], 'applied source identity')


def acquire_sources(task: Mapping, read, *, intent: Mapping | None = None) -> dict:
    """Use only the actual request and the adopted source explicitly applied to this task."""
    result = {'request': request_source(task, read), 'source': None}
    basis = ((intent or {}).get('selection') or {}).get('basis')
    if not basis or basis.get('kind') != 'adopted-source':
        return result
    validate_basis(basis)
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


def _role(choice: dict, tag: str) -> str | None:
    definitions = choice.get('definitions') or []
    selected = choice.get('selected_category')
    if selected is not None:
        definitions = [row for row in definitions if row['category'] == selected]
        if not definitions:
            raise ValueError(f'the selected dictionary sense of {tag!r} was never searched')
    roles = {row['entry'].get('prompt_role', row['category_definition'].get('prompt_role'))
             for row in definitions}
    if ROLE in roles and len(roles) > 1:
        raise ValueError(f'choose the actual dictionary sense of {tag!r} before using it')
    return ROLE if ROLE in roles else choice.get('role')


def _interval(value: str, expression: str) -> tuple[int, int] | None:
    if not expression:
        return None
    start = value.find(expression)
    return (start, start + len(expression)) if start >= 0 else None


def recommendation_spans(record: Mapping, prompt: str, negative: str, exclusions=()) -> dict:
    """Exempt one complete copy of each model recommendation in its actual channel."""
    spans = {'positive': [], 'negative': []}
    for role, field in [('positive', 'recommended_positive_prompt'), ('negative', 'recommended_negative_prompt')]:
        text = _apply_recommendation_exclusions((record.get(field) or '').strip(), exclusions, field)
        channel = ('positive' if role == 'negative' and record.get('negative_transport_mode')
                   in {'integrated-critical', 'retained-only'} else role)
        span = _interval(prompt if channel == 'positive' else negative, text)
        if span is not None:
            spans[channel].append(span)
    return spans


def contains_span(value: str, span: tuple[int, int], location: Mapping) -> bool:
    start, end = location['start'], location['end']
    while start < end and value[start].isspace():
        start += 1
    while end > start and value[end - 1].isspace():
        end -= 1
    return span[0] <= start and end <= span[1]


def require_style(record: Mapping, *, prompt: str, negative: str, vocabulary: dict, syntax: str,
                  intent: Mapping | None = None, sources: dict | None = None, exclusions=(),
                  rating: str | None = None) -> None:
    """Allow model-recommended treatment and grounded authored rendering treatment."""
    sources = sources if sources is not None else {'request': None, 'source': None}
    by_id = {row['id']: row.get('choice') or {} for row in vocabulary['entries']}
    intent = intent or {}
    basis = (intent.get('selection') or {}).get('basis')
    grounded_spans = []
    if basis is not None:
        _basis_text(basis, sources)
        expressions = [intent.get('prompt_expression', '')]
        expressions.extend(row['prompt_expression'] for row in intent.get('regional_overrides', ()))
        grounded_spans = [span for expression in expressions if (span := _interval(prompt, expression)) is not None]
    elif intent.get('axes') or intent.get('preset') or intent.get('regional_overrides'):
        raise ValueError('tag-based authored rendering requires a literal user or adopted-source basis')
    protected = recommendation_spans(record, prompt, negative, exclusions)
    for channel, value in [('positive', prompt), ('negative', negative)]:
        for clause in parse(value, syntax)['clauses']:
            for tag in clause['tags']:
                term = word_key(tag['text'])
                if channel == 'positive' and rating is not None and term == word_key(rating):
                    continue
                if any(contains_span(value, span, tag['range']) for span in protected[channel]):
                    continue
                choice = by_id.get(f'{channel}:{clause["index"]}:{term}', {})
                if _role(choice, term) != ROLE:
                    continue
                if channel == 'positive' and any(contains_span(value, span, tag['range']) for span in grounded_spans):
                    continue
                # A literal tag term in the acquired request can be carried directly.
                request = sources['request']
                quoted = word_key(request['text']) if request is not None else ''
                if term and (' ' + term + ' ') in (' ' + quoted + ' '):
                    continue
                raise ValueError(f'rendering tag {term!r} needs an actual user or applied adopted-source rendering basis')
