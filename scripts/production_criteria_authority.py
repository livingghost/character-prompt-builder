"""Reselect protected criteria from an explicit changed commission.

The saved run supplies the old production and task identity. A selected current
criteria file supplies the intended new requirements. Authority retains their
exact bytes; an affected grant keeps its actor and operation terms and binds
the new protected criteria for this production. No text analysis infers consent.
"""
from __future__ import annotations

import copy
from pathlib import Path

import execution_contract as c
from production_diagnostics import ProductionError
from production_plan import strings


def validate_criteria(criteria) -> None:
    from state_protocol import read_schema, validate_against_schema
    path = Path(__file__).resolve().parents[1] / 'schemas/authoring/production-task.schema.json'
    task_schema = read_schema(path)
    schema = {**task_schema['properties']['criteria'], '$defs': task_schema.get('$defs', {})}
    errors = validate_against_schema(criteria, schema)
    if errors:
        raise ValueError('selected criteria: ' + '; '.join(errors))
    strings([item['id'] for item in criteria], 'selected criterion ids', nonempty=True)


def source_criteria(root: Path, file: str, loaded, inputs) -> tuple[dict, list[dict]]:
    """Acquire an explicit criteria array or the criteria owner in a task/choices."""
    selected = inputs.select(file)
    value = c.decode(inputs.bytes[selected['path']])
    task = None
    if isinstance(value, list):
        criteria, locator = value, 'whole'
    elif isinstance(value, dict) and isinstance(value.get('authoring'), dict):
        from production_inputs import normalize_task_choices
        try:
            if not isinstance(value['authoring'].get('task'), dict):
                raise ValueError('editable choices need their authored task object')
            normalized = normalize_task_choices(value)
        except (ValueError, TypeError, KeyError) as exc:
            raise ProductionError('INPUT_SCHEMA_INVALID', str(exc), phase='authority-evidence', file=file,
                required_action='Keep the current choices task and its supported task_changes fields, '
                                'or select a complete standalone criteria array with --criteria-file.') from exc
        task = normalized['authoring']['task']
        criteria = task.get('criteria') if isinstance(task, dict) else None
        locator = ('/task_changes/criteria' if 'criteria' in (value.get('task_changes') or {})
                   else '/authoring/task/criteria')
    elif isinstance(value, dict) and 'criteria' in value:
        task, criteria, locator = value, value['criteria'], '/criteria'
    else:
        raise ProductionError('INPUT_SCHEMA_INVALID',
            'The criteria source must be a criteria array, a production task or editable input choices.',
            phase='authority-evidence', file=file,
            required_action='Select the current choices.json, task file or a JSON array of the intended complete criteria.')
    if task is not None:
        for field in ('task_id', 'production_id'):
            if field in task and task[field] != loaded.prepared['task'][field]:
                raise ProductionError('AUTHORIZATION_MISMATCH',
                    'The new criteria belong to another task or production.', phase='authority-evidence',
                    file=file, pointer=locator, expected=loaded.prepared['task'][field], actual=task[field],
                    required_action='Select criteria for the same work task and production as --run.')
    try:
        validate_criteria(criteria)
    except (ValueError, TypeError, KeyError) as exc:
        raise ProductionError('INPUT_SCHEMA_INVALID', str(exc), phase='authority-evidence', file=file,
            pointer=locator,
            required_action='Correct this selected criteria array using schemas/authoring/production-task.schema.json: '
                            'keep unique ids and complete criterion definitions. Then draft the same update again.') from exc
    ref = {**selected, 'locator': locator}
    inputs.basis(ref)
    return ref, copy.deepcopy(criteria)


def changes(before: list[dict], after: list[dict]) -> list[dict]:
    old, new = ({row['id']: row for row in values} for values in (before, after))
    return [{'id': key, 'before': copy.deepcopy(old.get(key)), 'after': copy.deepcopy(new.get(key))}
            for key in sorted(old.keys() | new.keys()) if old.get(key) != new.get(key)]


def update_action(root: Path, run: str, criteria_file: str = '<current-choices-or-criteria.json>') -> dict:
    from cli_invocation import python_argv
    return {'command': 'draft-authority-update',
        'argv': python_argv(Path(__file__).with_name('production_workflow.py'), 'draft-authority-update',
            '--root', str(root), '--run', run, '--phase', 'criteria', '--criteria-file', criteria_file,
            '--out', '<criteria-authority-update.json>'),
        'requires_author_input': True,
        'reason': 'Select the actual changed criteria and instruction evidence, reselect only affected '
                  'grant requirements, import the update and continue this same work task.'}


def affected_grants(current, loaded, criteria: list[dict]) -> list[dict]:
    from datetime import datetime, timezone
    from production_permissions import grant_current
    instant = datetime.now(timezone.utc)
    production = loaded.prepared['task']['production_id']
    return [grant for grant in current.document['grants']
            if grant_current(grant, instant)
            and (grant.get('criteria_basis') or {}).get('production_id', production) == production
            and set(grant['protected_criteria']) & {item['id'] for item in changes(
                (grant.get('criteria_basis') or {}).get('criteria', loaded.prepared['task']['criteria']), criteria)}]


def draft(root: Path, run: str, criteria_file: str, approval_evidence: str | None) -> dict:
    import production_authority_drafts as drafts
    import production_operations as workflow
    import production_store as store
    from input_evidence import EvidenceAcquisition
    loaded = workflow.read_run(root, run)
    current = store.read_authority(root, loaded.prepared['task']['task_id'])
    inputs = EvidenceAcquisition(root)
    source, criteria = source_criteria(root, criteria_file, loaded, inputs)
    affected = affected_grants(current, loaded, criteria)
    if not affected:
        raise ProductionError('INPUT_ARGUMENT_INVALID',
            'The selected criteria change no currently protected requirement of this production.',
            phase='authority-evidence', run=run, file=criteria_file,
            required_action='Continue the unchanged authority, or select the saved baseline and actual changed criteria '
                            'whose protected requirements need reselection. No authority update was recorded.')
    evidence = {'path': None, 'locator': None, 'sha256': None}
    if approval_evidence is not None:
        selected = inputs.select(approval_evidence)
        if not inputs.bytes[selected['path']].strip():
            raise ProductionError('AUTHORIZATION_REQUIRED', 'The changed commission evidence is empty.',
                phase='authority-evidence', file=approval_evidence,
                required_action='Select the actual nonempty instruction that changes these requirements.')
        evidence = {**selected, 'locator': 'whole'}
    replacements = [{'grant': item['id'], 'protected_criteria': None, 'reason': ''} for item in affected]
    choices = {'artifact_type': drafts.UPDATE_TYPE, **drafts._update_binding(loaded, current),
        'evidence': evidence, 'grants': [], 'additional_stop_conditions': [],
        'criteria_reselection': {'source': source, 'production_id': loaded.prepared['task']['production_id'],
                                'criteria': criteria, 'replacements': replacements}}
    drafts._shape(choices, drafts.UPDATE_TYPE)
    return {'choices': choices, 'state': 'unapproved', 'schema': drafts.UPDATE_SCHEMA, 'phase': 'criteria',
        'expected_event': current.event['sha256'],
        'criteria_source': copy.deepcopy(source),
        'criteria_changes': changes(loaded.prepared['task']['criteria'], criteria),
        'affected_grants': copy.deepcopy(affected),
        'unanswered': ([] if approval_evidence is not None else ['$.evidence.path', '$.evidence.locator']) +
            [f'$.criteria_reselection.replacements[{index}].{field}' for index in range(len(replacements))
             for field in ('protected_criteria', 'reason')],
        'required_action': 'Select each affected grant\'s protected criterion ids from the new criteria and '
            'explain the actual instruction authorizing that replacement. Keep its unchanged protected ids. '
            'Import with the observed --expected-event, then check and prepare the same edited task. '
            'The new exact criterion baseline remains enforced for this production.',
        'limit': 'Drafting grants no permission. Only the named affected grants\' criteria change; actor, operations, '
            'targets, request scope, stop conditions, unrelated grants and saved runs remain unchanged.'}


def materialize(root: Path, choices: dict, current, inputs, *, file: str) -> dict:
    import production_authority_drafts as drafts
    import production_operations as workflow
    import production_permissions as permissions
    loaded = workflow.read_run(root, choices['run'])
    expected = drafts._update_binding(loaded, current)
    drafts._match(expected, {key: choices[key] for key in expected}, pointer='$', file=file)
    selected = choices['criteria_reselection']
    drafts._match(loaded.prepared['task']['production_id'], selected['production_id'],
                  pointer='$.criteria_reselection.production_id', file=file)
    source, criteria = source_criteria(root, selected['source']['path'], loaded, inputs)
    drafts._match(selected['source'], source, pointer='$.criteria_reselection.source', file=file,
        message='The selected new criteria source changed after the reselection draft.')
    drafts._match(selected['criteria'], criteria, pointer='$.criteria_reselection.criteria', file=file)
    affected = affected_grants(current, loaded, criteria)
    replacements = selected['replacements']
    ids = [entry['grant'] for entry in replacements]
    if not affected or len(ids) != len(set(ids)) or set(ids) != {entry['id'] for entry in affected}:
        raise ProductionError('AUTHORIZATION_MISMATCH',
            'Criteria reselection must address each currently affected grant exactly once.',
            phase='authority-evidence', file=file, pointer='$.criteria_reselection.replacements',
            required_action='Draft the criteria update again against the current authority and unchanged selected source.')
    evidence = choices['evidence']
    if not evidence['path'] or not evidence['locator']:
        raise ProductionError('AUTHORIZATION_REQUIRED', 'Criteria reselection needs the actual changed commission.',
            phase='authority-evidence', file=file, pointer='$.evidence',
            required_action='Select the actual instruction path and locator that authorize the changed protected requirements.')
    instruction = inputs.select(evidence['path'])
    raw = inputs.bytes[instruction['path']]
    if not raw.strip():
        raise ProductionError('AUTHORIZATION_REQUIRED', 'The changed commission evidence is empty.',
            phase='authority-evidence', file=evidence['path'],
            required_action='Select nonempty actual evidence of the changed commission.')
    if evidence['sha256'] is not None:
        drafts._match(evidence['sha256'], instruction['sha256'], pointer='$.evidence.sha256', file=file)
    # A structured approval still has its ordinary own-run/principal checks.
    # It never provides an implicit judgment about these changed criteria.
    drafts.check_approval_evidence(root, raw, task_id=current.task_id, issuer=current.document['issuer'],
                                  file=evidence['path'])
    inputs.basis({**instruction, 'locator': evidence['locator']})
    by_id = {item['id']: item for item in criteria}
    by_grant = {item['grant']: item for item in replacements}
    result = copy.deepcopy(current.document)
    result['evidence'] = {'path': instruction['path'], 'locator': evidence['locator']}
    for grant in result['grants']:
        if grant['id'] not in by_grant:
            continue
        replacement = by_grant[grant['id']]
        if not replacement['reason'].strip() or replacement['protected_criteria'] is None:
            raise ProductionError('AUTHORIZATION_REQUIRED', 'An affected grant still needs an actual reselection judgment.',
                phase='authority-evidence', file=file, grant=grant['id'],
                required_action='Complete its protected_criteria and reason from the actual changed commission.')
        protected = strings(replacement['protected_criteria'], 'reselected protected criteria')
        changed = {item['id'] for item in changes(
            (grant.get('criteria_basis') or {}).get('criteria', loaded.prepared['task']['criteria']), criteria)}
        retained = set(grant['protected_criteria']) - changed
        if set(protected) - by_id.keys() or retained - set(protected):
            raise ProductionError('AUTHORIZATION_MISMATCH',
                'Reselection must use declared new criteria and preserve every unchanged protected requirement.',
                phase='authority-evidence', file=file, grant=grant['id'],
                expected={'retained': sorted(retained), 'available': sorted(by_id)}, actual=protected,
                required_action='Keep unchanged protected ids and select replacements only from the new criteria. '
                                'A separate explicit authority declaration owns broader grant changes.')
        grant['protected_criteria'] = copy.deepcopy(protected)
        grant['criteria_basis'] = {'production_id': selected['production_id'], 'baseline_run': choices['run'],
                                  'criteria': [copy.deepcopy(by_id[key]) for key in protected]}
    permissions.validate(result, current.task_id)
    return result


def validate_basis(grant: dict) -> None:
    basis = grant['criteria_basis']
    c.exact(basis, {'production_id', 'baseline_run', 'criteria'}, 'protected criteria basis')
    c.text(basis['production_id'], 'criteria production')
    c.text(basis['baseline_run'], 'criteria baseline run')
    if basis['criteria']:
        validate_criteria(basis['criteria'])
    elif not isinstance(basis['criteria'], list):
        raise ValueError('protected criteria basis must contain a criteria array')
    if [item['id'] for item in basis['criteria']] != grant['protected_criteria']:
        raise ValueError('protected criteria basis must contain each protected id in its declared order')


def comparison_for(grant: dict, comparison: dict, task: dict) -> dict:
    """Use the currently authorized criterion baseline at an effect boundary."""
    basis = grant.get('criteria_basis')
    if basis is None:
        return comparison
    if basis['production_id'] != task['production_id']:
        return {**comparison, 'comparison': 'authority-criteria-basis',
                'comparison_run': basis['baseline_run'], 'basis_production_mismatch': True,
                'expected_production_id': basis['production_id']}
    current = {item['id']: item for item in task['criteria']}
    return {**comparison, 'comparison': 'authority-criteria-basis',
            'comparison_run': basis['baseline_run'],
            'changes': [{'id': item['id'], 'before': copy.deepcopy(item),
                         'after': copy.deepcopy(current.get(item['id']))}
                        for item in basis['criteria'] if item != current.get(item['id'])]}
