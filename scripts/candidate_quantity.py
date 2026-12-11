"""Plan output quantities from a selected model's actual count contract.

The requested total is distinct from the count allowed in one provider call.
This module keeps those values separate so a caller can prepare independent
children when one request cannot produce the whole candidate set.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


DEFAULT_NEW_GENERATION_COUNT = 3


def positive_count(value: Any, *, label: str = 'output count') -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f'{label} must be a positive integer')
    return value


def default_count(*, requested: int | None, is_new_generation: bool,
                  retained: bool = False) -> int | None:
    """Use three only for an unspecified, newly authored generation.

    Explicit and retained quantities pass through unchanged. Other operations
    stay unresolved here so their owning contracts can select their own count.
    """
    if requested is not None:
        return positive_count(requested)
    if is_new_generation and not retained:
        return DEFAULT_NEW_GENERATION_COUNT
    return None


def _integer(value: Any) -> bool:
    return type(value) is int


def _schema_allowed(schema: Any, limit: int) -> tuple[set[int] | None, int | None, int]:
    """Read a simple integer output-count schema.

    Returns (finite values, upper bound, lower bound). Complex schemas return
    no usable constraint; callers must still validate the complete provider
    schema at the request boundary.
    """
    if not isinstance(schema, Mapping):
        return None, None, 1
    if schema.get('type') not in (None, 'integer'):
        return None, None, 1
    finite = None
    if 'const' in schema:
        value = schema['const']
        finite = {value} if _integer(value) and value > 0 else set()
    if 'enum' in schema:
        values = schema['enum']
        if not isinstance(values, list):
            return None, None, 1
        selected = {value for value in values if _integer(value) and value > 0}
        finite = selected if finite is None else finite & selected
    minimum = schema.get('minimum', 1)
    if not _integer(minimum):
        return None, None, 1
    if 'exclusiveMinimum' in schema:
        exclusive = schema['exclusiveMinimum']
        if not _integer(exclusive):
            return None, None, 1
        minimum = max(minimum, exclusive + 1)
    maximum = schema.get('maximum')
    if _integer(maximum) and maximum < 1:
        return set(), maximum, max(1, minimum)
    if maximum is not None and not _integer(maximum):
        return None, None, max(1, minimum)
    if 'exclusiveMaximum' in schema:
        exclusive = schema['exclusiveMaximum']
        if not _integer(exclusive):
            return None, None, max(1, minimum)
        maximum = exclusive - 1 if maximum is None else min(maximum, exclusive - 1)
    multiple = schema.get('multipleOf', 1)
    if not _integer(multiple) or multiple < 1:
        return None, None, max(1, minimum)
    lower = ((max(1, minimum) + multiple - 1) // multiple) * multiple
    if maximum is not None:
        maximum = (maximum // multiple) * multiple
    if maximum is not None and maximum < lower:
        return set(), maximum, lower
    if finite is not None:
        finite = {value for value in finite if value >= lower
                  and (maximum is None or value <= maximum) and value % multiple == 0}
        return finite, maximum, lower
    if multiple > 1:
        ceiling = min(maximum if maximum is not None else limit, limit)
        return set(range(lower, ceiling + 1, multiple)), maximum, lower
    return None, maximum, lower


def schema_at_path(document: Any, path: Sequence[str | int] | None) -> dict | None:
    """Find the subschema for a native request field path.

    Only directly declared object properties are followed. A schema using
    references or conditional structure is deliberately left to the full
    schema validator at its effect boundary.
    """
    if path is None or not isinstance(document, Mapping):
        return None
    schema: Any = document
    for part in path:
        if not isinstance(schema, Mapping):
            return None
        if isinstance(part, str):
            schema = (schema.get('properties') or {}).get(part)
        else:
            schema = schema.get('items')
        if not isinstance(schema, Mapping):
            return None
    return dict(schema)


def _constraints(*, schema: dict | None = None, maximum: int | None = None,
                 allowed_counts: Sequence[int] | None = None,
                 fixed_count: int | None = None,
                 total_limit: int) -> tuple[set[int] | None, int | None, int]:
    if maximum is not None:
        positive_count(maximum, label='maximum output count')
    finite = None
    upper = maximum
    lower = 1
    if schema is not None:
        schema_values, schema_maximum, schema_minimum = _schema_allowed(schema, total_limit)
        if schema_values is not None:
            finite = schema_values
        upper = min(upper, schema_maximum) if upper is not None and schema_maximum is not None else upper or schema_maximum
        lower = max(lower, schema_minimum)
    if allowed_counts is not None:
        selected = {positive_count(value, label='per-call output count') for value in allowed_counts}
        finite = selected if finite is None else finite & selected
    if fixed_count is not None:
        selected = {positive_count(fixed_count, label='fixed output count')}
        finite = selected if finite is None else finite & selected
    if finite is not None:
        finite = {value for value in finite if value >= lower and (upper is None or value <= upper)}
    return finite, upper, lower


def partition(requested_total: int, *, schema: dict | None = None,
              maximum: int | None = None, allowed_counts: Sequence[int] | None = None,
              fixed_count: int | None = None) -> list[dict[str, int]]:
    """Split a requested total into the fewest valid per-call quantities.

    Each returned row is an independent child request. For example, a count
    schema capped at 20 turns 25 into 20 + 5; a fixed-one contract turns 3
    into 1 + 1 + 1. An impossible remainder is an error, never silently lost.
    """
    total = positive_count(requested_total)
    finite, upper, lower = _constraints(schema=schema, maximum=maximum,
                                        allowed_counts=allowed_counts,
                                        fixed_count=fixed_count, total_limit=total)
    if finite is None and upper is None:
        if total < lower:
            raise ValueError(f'the selected provider count contract requires at least {lower} outputs per call')
        finite = {total}
    if finite is not None:
        finite = {value for value in finite if value <= total}
    if finite == set():
        raise ValueError('the selected provider contract permits no positive output count')
    if finite is None:
        # Every integer in [lower, upper] is valid. Find the smallest feasible
        # child count, then distribute the total without creating an invalid tail.
        upper = min(upper, total)
        chunks = max(1, (total + upper - 1) // upper)
        if chunks * lower > total:
            raise ValueError(f'the selected provider count contract cannot partition {total} outputs exactly')
        counts = [lower] * chunks
        remaining = total - chunks * lower
        for index in range(chunks):
            addition = min(upper - lower, remaining)
            counts[index] += addition
            remaining -= addition
    else:
        # Finite enum/const/allowed-count contracts are an unbounded coin
        # problem. Dynamic programming avoids a greedy remainder loss (for
        # example, choices 3 or 4 and total 6 must become 3 + 3).
        choices = sorted(finite, reverse=True)
        steps: list[int | None] = [None] * (total + 1)
        previous: list[int | None] = [None] * (total + 1)
        steps[0] = 0
        for amount in range(1, total + 1):
            for value in choices:
                if value > amount or steps[amount - value] is None:
                    continue
                candidate_steps = steps[amount - value] + 1
                if steps[amount] is None or candidate_steps < steps[amount]:
                    steps[amount] = candidate_steps
                    previous[amount] = value
        if steps[total] is None:
            raise ValueError(f'the selected provider count contract cannot partition {total} outputs exactly')
        counts = []
        remaining = total
        while remaining:
            selected = previous[remaining]
            if selected is None:  # Defensive consistency check for reconstruction.
                raise ValueError('selected provider count plan is incomplete')
            counts.append(selected)
            remaining -= selected
    rows = []
    first = 1
    for index, count in enumerate(counts, 1):
        rows.append({'child': index, 'count': count,
                     'first_output': first, 'last_output': first + count - 1})
        first += count
    return rows


def validate_count_field(declared: Sequence[str | int] | None,
                          expected: Sequence[str | int] | None, *, known: bool) -> None:
    """Prevent manual mappings from bypassing a known provider count field."""
    if not known:
        return
    actual = None if declared is None else list(declared)
    required = None if expected is None else list(expected)
    if actual != required:
        raise ValueError('external count_field differs from the selected provider contract')


def dispatcher_plan(requested_total: int, model: dict, offering: dict, mode: str) -> list[dict[str, int]]:
    """Partition a dispatcher total using its selected mode and model limit."""
    profile = offering.get('execution_profile') or {}
    modes = profile.get('modes') or {}
    selected = modes.get(mode)
    if not isinstance(selected, Mapping):
        raise ValueError('selected render mode has no execution quantity contract')
    controls = selected.get('controls') or {}
    count_rule = next((rule for rule in controls.values()
                       if isinstance(rule, Mapping) and rule.get('binding') == 'dispatch-count'), None)
    fixed = None
    schema = None
    if count_rule is None:
        fixed = 1
    elif count_rule.get('status') in {'backend-managed', 'not-applicable'}:
        fixed = 1
    else:
        schema = count_rule.get('schema')
    return partition(requested_total, schema=schema, maximum=model.get('max_outputs'), fixed_count=fixed)


def external_plan(selection: dict, target: Any) -> dict[str, Any] | None:
    """Validate a known external mapping and report its selected quantity plan."""
    mapper = getattr(getattr(target, 'transport', None), 'external_host_fields', None)
    offering = getattr(target, 'offering', None)
    if not callable(mapper) or offering is None:
        return None
    fields = mapper(target.model, offering, getattr(target, 'parameter_schema', None))
    if fields is None:
        return None
    plan = (selection.get('image_input') or {}).get('external_request')
    if not isinstance(plan, dict):
        return None
    validate_count_field(plan.get('count_field'), fields.get('count_field'), known=True)
    count = plan.get('count')
    if type(count) is not int or count < 1:
        raise ValueError('external count must be a positive integer')
    provider_schema = getattr(target, 'parameter_schema', None)
    if isinstance(provider_schema, Mapping):
        provider_schema = provider_schema.get('schema', provider_schema)
    count_schema = schema_at_path(provider_schema, fields.get('count_field'))
    fixed = 1 if fields.get('count_field') is None else None
    children = partition(count, schema=count_schema, maximum=target.model.get('max_outputs'),
                         fixed_count=fixed)
    return {'requested_total': count, 'count_field': fields.get('count_field'), 'children': children}
