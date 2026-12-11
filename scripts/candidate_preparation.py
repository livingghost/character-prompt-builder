"""Prepare independently reviewable requests for one selected candidate total.

The editable count is the total the author chose. Provider limits determine
the derived per-call counts. Every child retains the same creative input and
gets its own run, request, approval and result history; this module never sends.
"""
from __future__ import annotations

import copy
from pathlib import Path

import candidate_quantity as quantity
import execution_contract as c
from production_diagnostics import ProductionError
import read_context
import request_contract as rc


def projected_plan(projected: dict, reader) -> dict | None:
    """Resolve a count from the already acquired target and editable owner."""
    task, choices = projected['task'], projected['choices']
    if task.get('artifact') != 'image' or task.get('route') == 'upscale':
        return None
    target = projected.get('resolved_target')
    if target is None:
        return None
    if task['execution'] == 'external':
        external = choices.get('external') or {}
        plan = quantity.external_plan(external, target)
        if plan is not None:
            return plan
        binding = (external.get('image_input') or {}).get('external_request')
        if not isinstance(binding, dict) or type(binding.get('count')) is not int:
            return None
        schema_ref = binding.get('schema')
        if not isinstance(schema_ref, dict):
            return None
        raw = reader.read(reader.select(schema_ref['path']))
        schema = c.decode(raw)
        if schema_ref.get('pointer'):
            schema = rc.get(schema, schema_ref['pointer'])
        field = binding.get('count_field')
        children = quantity.partition(binding['count'],
            schema=quantity.schema_at_path(schema, field),
            fixed_count=1 if field is None else None)
        return {'requested_total': binding['count'], 'count_field': field, 'children': children}
    if task['execution'] != 'dispatcher':
        return None
    authored = choices.get('authoring') or {}
    generation = {**(task.get('generation') or {}), **(authored.get('generation') or {})}
    count = generation.get('count')
    if type(count) is not int:
        return None
    intent = generation.get('render_intent')
    if not isinstance(intent, dict):
        specification = (authored.get('documents') or {}).get('production_spec')
        if isinstance(specification, dict):
            intent = specification.get('render_intent')
    if not isinstance(intent, dict) or not intent.get('execution_mode'):
        return None
    modes = (target.offering.get('execution_profile') or {}).get('modes') or {}
    if intent['execution_mode'] not in modes:
        # The render-contract owner reports this field at its actual input.
        # Quantity planning must not replace that diagnostic with a general error.
        return None
    return {'requested_total': count, 'count_field': None,
        'children': quantity.dispatcher_plan(count, target.model, target.offering, intent['execution_mode'])}


def apply_child(projected: dict, plan: dict, child: dict) -> dict:
    """Apply an exact row of the current derived plan without editing its source."""
    index = child.get('child')
    rows = plan['children']
    if type(index) is not int or not 1 <= index <= len(rows):
        raise ValueError('candidate child must select one row of the current quantity plan')
    expected = rows[index - 1]
    if any(child.get(key) != value for key, value in expected.items()):
        raise ValueError('candidate child differs from the selected provider quantity contract')
    record = {**copy.deepcopy(plan), 'selected_child': copy.deepcopy(child)}
    task, choices = projected['task'], projected['choices']
    if task['execution'] == 'external':
        external = choices['external']
        external['image_input']['external_request']['count'] = expected['count']
        field = plan.get('count_field')
        if field is not None and isinstance(external.get('request'), dict):
            rc.put(external['request'], field, expected['count'])
    else:
        task.setdefault('generation', {})['count'] = expected['count']
        choices.setdefault('authoring', {}).setdefault('generation', {})['count'] = expected['count']
    return record


def _source_dependencies(prepared) -> list[dict]:
    return [{key: item[key] for key in ('space', 'path', 'sha256')}
            for item in prepared['dependencies']
            if item['space'] in {'studio', 'absolute'}]


def _child_publication(root: Path, manifest: dict, child: dict, *, recover: bool):
    """Read the selected child and finish its own published registration when requested."""
    from production_compiler import recover_publication, require_publication_authoring
    from production_operations import read_run

    run = child['run']
    expected = {'choices_ref': manifest['choices'],
                'quantity': {**manifest['quantity_plan'], 'selected_child': child}}
    try:
        loaded = read_run(root, run)
    except ProductionError as exc:
        if exc.diagnostic.code != 'RUN_NOT_REGISTERED':
            raise
        if not recover:
            raise ProductionError('RUN_NOT_REGISTERED',
                'This reserved candidate child was published and its registration remains pending.',
                phase='publication-recovery', run=run, candidate_set=manifest['set_id'],
                required_action=f'Run recover-publication --run {run}, then continue the saved plan.') from exc
        recover_publication(root, run, expected_authoring=expected)
        return read_run(root, run)
    require_publication_authoring(loaded.prepared, expected)
    return loaded


def prepare_partition(root: Path, choices: str, plan: dict, *, identity: str, source_ref: dict | None = None) -> dict:
    """Compile and publish all children, or resume their reserved publications."""
    import production_compiler as compiler
    import production_inputs as inputs
    import production_operations as operations
    from pack_manager import generate_uuid7
    from production_diagnostics import CompilationError

    root = c._root(root)
    choices_ref = source_ref or {'path': choices, 'sha256': c.sha256_file(c.local(root, choices))}
    if choices_ref['path'] != choices or choices_ref['sha256'] != c.sha256_file(c.local(root, choices)):
        raise ValueError('candidate-set choices changed after quantity planning')
    manifest_path = c.local(root, 'work/candidate-sets/' + identity + '/plan.json', exists=False)
    expected = {'choices': choices_ref, 'quantity_plan': plan}
    if manifest_path.exists():
        manifest = c.load(manifest_path)
        if any(manifest.get(key) != value for key, value in expected.items()):
            raise ValueError('candidate-set source changed; prepare a new set and retain the earlier children')
    else:
        manifest = {**expected, 'set_id': identity,
            'children': [{**row, 'run': identity if row['child'] == 1 else generate_uuid7()}
                         for row in plan['children']]}
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        c.atomic(manifest_path, c.encoded(manifest))
    compiled_children, completed = [], []
    dependency_basis = None
    for child in manifest['children']:
        directory = operations.run_dir(root, child['run'], exists=False)
        if directory.exists():
            loaded = _child_publication(root, manifest, child, recover=True)
            current = _source_dependencies(loaded.prepared)
            completed.append({'run': child['run'], 'recovered': True})
        else:
            compiled = inputs.compile_choices(root, choices, persist=True, identity=child['run'],
                                              quantity_child=child)
            if not compiled.report.get('publishable'):
                raise CompilationError(compiled.report)
            current = _source_dependencies(compiled.prepared)
            compiled_children.append(compiled)
        if dependency_basis is not None and current != dependency_basis:
            raise ValueError('candidate children acquired different source bytes; retain published children and prepare changed work separately')
        dependency_basis = current
    for compiled in compiled_children:
        completed.append(compiler.publish_compilation(root, compiled,
            parent=inputs.compilation_parent(root, compiled)))
    by_run = {item['run']: item for item in completed}
    result = {'ok': True, 'run': identity, 'runs': [by_run[child['run']] for child in manifest['children']],
        'quantity_plan': copy.deepcopy(plan), 'candidate_set': manifest_path.relative_to(root).as_posix(),
        'children': copy.deepcopy(manifest['children']), 'external_effect': False,
        'next_actions': [{'operation': 'draft-execution', 'run': child['run'],
            'required_action': 'Review and authorize this exact child request; approval and selection belong to this run.'}
            for child in manifest['children']]}
    import production_work_plan
    production_work_plan.record_candidate_set(root, choices, result)
    return result


@read_context.operation
def recover_partition(root: Path, identity: str, *, prepare_missing: bool = True) -> dict:
    """Read the saved set; complete missing preparation without resending images."""
    import production_operations as operations
    path = c.local(root, 'work/candidate-sets/' + identity + '/plan.json')
    manifest = c.load(path)
    if manifest.get('set_id') != identity:
        raise ValueError('candidate-set manifest identifies another set')
    plan = manifest['quantity_plan']
    if len(manifest['children']) != len(plan['children']):
        raise ValueError('candidate-set manifest has an incorrect child count')
    missing = False
    for child, expected in zip(manifest['children'], plan['children']):
        if any(child.get(key) != value for key, value in expected.items()):
            raise ValueError('candidate-set manifest changed a derived child quantity')
        if not operations.run_dir(root, child['run'], exists=False).exists():
            missing = True
            continue
        _child_publication(root, manifest, child, recover=prepare_missing)
    if missing:
        if not prepare_missing:
            raise ValueError('candidate-set still has unprepared children')
        return prepare_partition(root, manifest['choices']['path'], plan, identity=identity, source_ref=manifest['choices'])
    return {'ok': True, 'run': identity, 'quantity_plan': plan, 'children': manifest['children'],
        'candidate_set': path.relative_to(root).as_posix(), 'external_effect': False}
