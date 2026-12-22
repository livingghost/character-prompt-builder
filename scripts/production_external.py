"""Receive actual external results and derive their durable production records.

The executor supplies the returned files and its conclusion about completion.
The runtime owns decoding, hashes, candidate counts and settlement records.
Nothing in this module invokes a provider or judges the depicted result.
"""
from __future__ import annotations

import base64
import binascii
from pathlib import Path
from typing import Any

import execution_contract as c
import execution_lifecycle as lifecycle
import production_store as store
from production_diagnostics import ProductionError
import request_contract as request


def _pointer(value: Any, label: str) -> list[str | int]:
    if not isinstance(value, list) or any(
            not ((isinstance(part, str) and part) or (type(part) is int and part >= 0))
            for part in value):
        raise ValueError(label + ' must be an array of nonempty keys and nonnegative indices')
    return value


def _selected(document: Any, pointer: list[str | int], label: str) -> Any:
    _pointer(pointer, label)
    return request.get(document, pointer) if pointer else document


def _saved(root: Path, directory: Path, raw: bytes) -> dict:
    key = c.object_store(directory, raw)
    return {'path': (directory / 'objects' / key).relative_to(root).as_posix(),
            'sha256': key, 'size': len(raw)}


def _image_bytes(value: Any) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError('selected response image must be a base64 string or an image data URL')
    encoded = value
    if value.startswith('data:'):
        header, separator, encoded = value.partition(',')
        if not separator or not header.startswith('data:image/') or not header.endswith(';base64'):
            raise ValueError('selected response image must use an image base64 data URL')
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('selected response image is not valid base64; supply downloaded files for remote URLs') from exc


def result_summary(loaded, *, receipt: dict | None = None) -> dict | None:
    """Combine observations of one claimed call without counting repeated IDs twice.

    Each receipt retains exactly what its response reported. This view folds
    those saved observations into the call's returned-output inventory; it
    does not assume that the last response contains earlier partial results.
    Without stable IDs, different response bodies cannot prove a unique total.
    """
    claims = [row for row in loaded.rows if row['event'] == 'external-claim']
    if not claims:
        return None
    claim = claims[-1]
    receipts = []
    for row in loaded.rows:
        if row['event'] != 'execution-result':
            continue
        saved = loaded.evidence.document(row['data']['evidence'][0]['sha256'])
        if saved['claim'] == claim['sha256']:
            receipts.append(saved)
    if receipt is not None:
        receipts.append(receipt)
    if not receipts:
        return None
    identified = {}
    anonymous = {}
    response_ids = {}
    responses = set()
    anonymous_seeds = {}
    final = False
    for observed in receipts:
        digest = observed['response']['sha256']
        ids = observed['provider_output_ids']
        seeds = observed['output_seeds']
        final = final or observed['final']
        if observed['returned_outputs']:
            responses.add(digest)
        if ids:
            seen = response_ids.setdefault(digest, set())
            if seeds and len(seeds) != len(ids):
                raise ValueError('saved provider output seeds do not align with their returned IDs')
            for index, value in enumerate(ids):
                key = (type(value), value)
                seen.add(key)
                item = identified.setdefault(key, {'provider_output_id': value})
                if seeds:
                    if 'seed' in item and item['seed'] != seeds[index]:
                        raise ValueError('the same provider output ID was reported with different seeds')
                    item['seed'] = seeds[index]
        elif observed['returned_outputs']:
            anonymous[digest] = max(anonymous.get(digest, 0), observed['returned_outputs'])
            if seeds:
                anonymous_seeds[digest] = seeds
    unidentified = {digest: count for digest, count in anonymous.items()
                    if len(response_ids.get(digest, ())) < count}
    if unidentified and len(responses) > 1:
        returned = None
    elif unidentified:
        returned = max(len(identified), *unidentified.values())
    else:
        returned = len(identified)
    acquired = [row for row in loaded.rows if row['event'] == 'candidate']
    acquired_ids = {(type(identity['value']), identity['value']) for row in acquired
                    if (identity := row['data'].get('output_identity', {})).get('kind') == 'provider-id'}
    complete = (final and returned is not None and returned == len(acquired)
                and set(identified) <= acquired_ids)
    seed_records = [dict(item) for item in identified.values() if 'seed' in item]
    seeds = [item['seed'] for item in seed_records]
    for digest, values in anonymous_seeds.items():
        if digest in unidentified:
            seeds.extend(values)
    return {'requested_outputs': claim['data']['count'], 'returned_outputs': returned,
            'acquired_outputs': len(acquired), 'final': final,
            'provider_output_ids': [item['provider_output_id'] for item in identified.values()],
            'output_seeds': seeds, 'output_seed_records': seed_records,
            'acquisition_complete': complete,
            'unresolved_response_identities': sorted(unidentified) if returned is None else []}


def _settle(root: Path, run: str, receipt: dict) -> dict:
    """Commit a generated receipt after receiving candidates, without live-input gates."""
    import image_input
    import production_operations as workflow
    from state_protocol import validate_against_schema

    schema = c.load(Path(__file__).resolve().parents[1] / 'schemas/production-external-receipt.schema.json')
    errors = validate_against_schema(receipt, schema)
    if errors:
        raise ValueError('external result receipt: ' + '; '.join(errors))
    with store.transaction(root):
        loaded = workflow.read_run(root, run)
        directory, prepared, consumer, rows = loaded
        claim = workflow.find(rows, 'external-claim', receipt['claim'])
        authorization = claim['data']['authorizations'][0]
        approved = workflow.find(rows, 'authorization', authorization)['data']['request']
        if receipt['actor'] != approved['actor']:
            raise ProductionError('AUTHORIZATION_MISMATCH', 'External receipt actor differs from the delegated executor.',
                                  phase='settlement', run=run)
        if receipt['requested_outputs'] != claim['data']['count']:
            raise ProductionError('INPUT_CONSISTENCY_ERROR', 'External receipt requested count differs from its claim.',
                                  phase='settlement', run=run, expected=claim['data']['count'],
                                  actual=receipt['requested_outputs'])
        acquired = [row for row in rows if row['event'] == 'candidate']
        if receipt['acquired_outputs'] != len(acquired):
            raise ProductionError('INPUT_CONSISTENCY_ERROR', 'External receipt output count differs from saved candidates.',
                                  phase='settlement', run=run, expected=len(acquired), actual=receipt['acquired_outputs'],
                                  required_action='Repeat receive-external with the same response and files; it counts '
                                                  'the saved candidates again.')
        candidate_ids = [row['data']['output_identity']['value'] for row in acquired
                         if (row['data'].get('output_identity') or {}).get('kind') == 'provider-id']
        if receipt['acquired_provider_output_ids'] != candidate_ids:
            raise ProductionError('INPUT_CONSISTENCY_ERROR', 'External receipt provider IDs differ from acquired candidates.',
                                  phase='settlement', run=run)
        response = workflow.file_record(root, directory, receipt['response']['path'])
        if response['sha256'] != receipt['response']['sha256']:
            raise ProductionError('EVIDENCE_SNAPSHOT_CORRUPT', 'External response differs from the saved receipt.',
                                  phase='settlement', run=run)
        receipt_record = _saved(root, directory, c.encoded(receipt))
        evidence = [receipt_record, response]
        submission = receipt.get('submission')
        submission_record = None
        if submission is not None:
            submission_record = workflow.file_record(root, directory, submission['path'])
            evidence.append(submission_record)
        binding = consumer.get('image_input')
        delivery = image_input.external_delivery(binding, run_directory=directory,
            read_object=loaded.evidence.read) if submission is not None and binding is not None else None
        request_evidence = image_input.submission_evidence(binding, submission,
            lambda path: c.object_read(directory, submission_record['sha256']),
            expected_request=delivery['request'] if delivery is not None else None)
        summary = result_summary(loaded, receipt=receipt)
        state = lifecycle.require_active(rows, prepared, run, authorization)
        if receipt['final'] and 'external-send' not in state['effect_results']:
            lifecycle.record_effect(root, run, authorization, claim=claim['sha256'], step='external-send',
                usage={**receipt['cost'], 'final': True} if receipt['cost'] is not None else None, evidence=evidence)
        cost = receipt['cost'] if receipt['cost'] is not None else state['actual_cost']
        if state['status'] == 'complete':
            if (not summary['acquisition_complete']
                    or (cost is not None and cost != state['actual_cost'])):
                raise ProductionError('SETTLEMENT_CONFLICT', 'This observation conflicts with the finalized external result.',
                    phase='result-capture', run=run,
                    required_action='Inspect the saved response and output IDs with status --run; '
                                    'reception can recover the same result, not replace its completed inventory or charge.')
            row = workflow.find(rows, 'execution-result', state['result'])
        else:
            row = lifecycle.record_result(root, run, authorization, outputs=receipt['acquired_outputs'], cost=cost,
                                          final=summary['acquisition_complete'], evidence=evidence)
        return {'recorded': receipt['final'],
                'execution_completed': summary['acquisition_complete']
                    and summary['requested_outputs'] == summary['returned_outputs'],
                'output_summary': summary,
                'request_evidence': request_evidence, 'receipt_file': receipt_record['path'],
                'response_file': response['path'], 'receipt': row, 'external_effect': False,
                'execution_records': lifecycle.summary(root, run=run)}


def receive_external(root: Path, run: str, *, response_file: str,
                     artifacts: list[str] | None = None,
                     image_pointers: list[list[str | int]] | None = None,
                     final: bool, reason: str, submission_file: str | None = None,
                     request_pointer: list[str | int] | None = None,
                     model_identity_pointer: list[str | int] | None = None,
                     cost_pointer: list[str | int] | None = None,
                     provider_output_ids: list[str | int] | None = None,
                     returned_provider_output_ids: list[str | int] | None = None,
                     output_id_pointers: list[list[str | int]] | None = None,
                     acquired_output_id_pointers: list[list[str | int]] | None = None,
                     returned_outputs_pointer: list[str | int] | None = None,
                     output_seed_pointers: list[list[str | int]] | None = None) -> dict:
    """Capture returned files and selected inline images, then record the actual response.

    Pointers use arrays of keys and indices into the actual saved response or call.
    A cost pointer selects the provider's exact ``{currency, amount}`` object;
    without that evidence billing remains unknown. Finality and its reason are
    the executor's explicit conclusion. Each capture commits before settlement,
    so a later read or comparison failure cannot discard an acquired image.
    Repeating this operation recovers the same result without another host call.
    """
    import production_operations as workflow

    c.text(reason, 'external result reason')
    if type(final) is not bool:
        raise ValueError('external result final must be a boolean')
    artifacts = [] if artifacts is None else artifacts
    image_pointers = [] if image_pointers is None else image_pointers
    if output_id_pointers == []:
        output_id_pointers = None
    if acquired_output_id_pointers == []:
        acquired_output_id_pointers = None
    if output_seed_pointers == []:
        output_seed_pointers = None
    if not isinstance(artifacts, list) or any(not isinstance(path, str) or not path for path in artifacts):
        raise ValueError('external artifacts must be an array of received file paths')
    if not isinstance(image_pointers, list):
        raise ValueError('image pointers must be an array of response field paths')
    for pointer in image_pointers:
        _pointer(pointer, 'response image pointer')
    if submission_file is None and (request_pointer is not None or model_identity_pointer is not None):
        raise ValueError('recorded call pointers require an actual submission file')
    if submission_file is not None:
        _pointer(request_pointer, 'recorded call request pointer')
        if model_identity_pointer is not None:
            _pointer(model_identity_pointer, 'recorded model identity pointer')
    if cost_pointer is not None:
        _pointer(cost_pointer, 'response cost pointer')

    loaded = workflow.read_run(root, run)
    directory, prepared, consumer, rows = loaded
    if prepared['task']['execution'] != 'external':
        raise ProductionError('INPUT_CONSISTENCY_ERROR', 'This run does not delegate execution to an external host.',
                              phase='result-capture', run=run,
                              required_action='Follow the next action of status --run; receive-external settles the host '
                                              'call of an external run, and resume recovers a dispatcher execution.')
    claim = workflow.find(rows, 'external-claim')
    authorization = claim['data']['authorizations'][0]
    lifecycle.require_result_reception(lifecycle.require_active(rows, prepared, run, authorization), run)
    actor = workflow.find(rows, 'authorization', authorization)['data']['request']['actor']
    response_raw = store.stable_bytes(root, response_file)
    if not response_raw:
        raise ValueError('external response must contain the actual returned evidence')
    response = _saved(root, directory, response_raw)
    from image_input import external_transport
    binding = consumer.get('image_input')
    adapter = external_transport(binding)
    document = c.decode(response_raw) if (adapter is not None or image_pointers or cost_pointer is not None or output_id_pointers
        or acquired_output_id_pointers or returned_outputs_pointer is not None or output_seed_pointers) else None
    if adapter is not None:
        try:
            document = adapter.external_response(document, request=binding['external_request']['request'])
        except ValueError as exc:
            raise ProductionError('SETTLEMENT_EVIDENCE_REQUIRED', str(exc), phase='result-capture',
                run=run, file=response_file,
                required_action='Run resume --run for this run and use its saved host_lookup. Save that task\'s '
                                'actual response and pass it to receive-external with the same run. If the recorded '
                                'executor can establish that this call did not execute, retain the evidence in '
                                'draft-outcome and apply it with resume --outcome-file; an error alone does not '
                                'establish non-execution.') from exc
    submission = None
    if submission_file is not None:
        call = _saved(root, directory, store.stable_bytes(root, submission_file))
        submission = {'path': call['path'], 'sha256': call['sha256'], 'locator': 'recorded host call',
                      'request_pointer': request_pointer, 'model_identity_pointer': model_identity_pointer}

    note = 'External host result received by ' + actor + '. ' + reason
    attempts = len(artifacts) + len(image_pointers)
    for name, value in (('provider_output_ids', provider_output_ids),
                        ('returned_provider_output_ids', returned_provider_output_ids)):
        if value is not None and (not isinstance(value, list) or any(
                not ((isinstance(item, str) and item.strip()) or type(item) is int) for item in value)):
            raise ValueError(name + ' must contain nonempty string or integer IDs')
    for name, pointers in (('output_id_pointers', output_id_pointers),
                           ('acquired_output_id_pointers', acquired_output_id_pointers),
                           ('output_seed_pointers', output_seed_pointers)):
        if pointers is not None:
            if not isinstance(pointers, list):
                raise ValueError(name + ' must be an array of response selectors')
            for pointer in pointers:
                _pointer(pointer, name + ' item')
    if output_id_pointers is not None and returned_provider_output_ids is not None:
        raise ValueError('select returned provider IDs by response pointers or direct values, not both')
    if acquired_output_id_pointers is not None and provider_output_ids is not None:
        raise ValueError('select acquired provider IDs by response pointers or direct values, not both')
    if acquired_output_id_pointers is not None and len(acquired_output_id_pointers) != attempts:
        raise ValueError('acquired output ID pointers must align with artifacts followed by image pointers')
    if provider_output_ids is not None and len(provider_output_ids) != attempts:
        raise ValueError('provider output IDs must align with artifacts followed by image pointers')
    returned_ids = ([_selected(document, pointer, 'provider output ID pointer') for pointer in output_id_pointers]
                    if output_id_pointers is not None else returned_provider_output_ids)
    acquired_ids = ([_selected(document, pointer, 'acquired provider output ID pointer')
                     for pointer in acquired_output_id_pointers]
                    if acquired_output_id_pointers is not None else provider_output_ids)
    for label, values in (('provider output ID', returned_ids), ('acquired provider output ID', acquired_ids)):
        if values is not None and any(not ((isinstance(value, str) and value.strip()) or type(value) is int)
                                      for value in values):
            raise ValueError(label + ' must be a nonempty string or integer')
    if returned_ids is None and acquired_ids is not None:
        returned_ids = list(acquired_ids)
    if acquired_ids is None and returned_ids is not None and len(returned_ids) == attempts:
        acquired_ids = list(returned_ids)
    if acquired_ids is not None and len(acquired_ids) != attempts:
        raise ValueError('acquired provider output IDs must align with artifacts followed by image pointers')
    returned_collection = None
    if returned_outputs_pointer is not None:
        _pointer(returned_outputs_pointer, 'returned outputs pointer')
        returned_collection = _selected(document, returned_outputs_pointer, 'returned outputs pointer')
        if not isinstance(returned_collection, list):
            raise ValueError('returned outputs pointer must select an array')
    if output_id_pointers is not None and returned_collection is not None and len(output_id_pointers) != len(returned_collection):
        raise ValueError('provider output ID selectors must align with the selected returned outputs')
    output_seeds = ([_selected(document, pointer, 'provider output seed pointer')
                     for pointer in output_seed_pointers]
                    if output_seed_pointers is not None else [])
    if returned_collection is not None and output_seeds and len(output_seeds) != len(returned_collection):
        raise ValueError('provider output seed selectors must align with the selected returned outputs')
    for seed in output_seeds:
        c.encoded(seed)
    returned_count = (len(returned_collection) if returned_collection is not None else
                      len(returned_ids) if returned_ids is not None else attempts)
    if returned_ids is not None and returned_collection is not None and len(returned_ids) != len(returned_collection):
        raise ValueError('provider output IDs must align with the selected returned outputs')
    if output_seeds and len(output_seeds) != returned_count:
        raise ValueError('provider output seed selectors must align with the returned outputs')
    previous = result_summary(loaded)
    if acquired_ids is not None and returned_ids is not None:
        observed_ids = set(returned_ids) | set(previous['provider_output_ids'] if previous is not None else [])
        if any(value not in observed_ids for value in acquired_ids):
            raise ValueError('acquired provider output IDs must occur in a saved response for this call')

    captured = []
    acquisition_failures = []
    def output_identity(index: int, *, artifact: str | None = None,
                        pointer: list[str | int] | None = None) -> dict:
        if acquired_ids is not None:
            return {'kind': 'provider-id', 'value': acquired_ids[index]}
        if artifact is not None:
            return {'kind': 'artifact-path', 'value': artifact}
        return {'kind': 'response-pointer', 'value': pointer}

    for index, artifact in enumerate(artifacts):
        try:
            captured.append(workflow.capture(root, run, artifact, note,
                                             output_identity=output_identity(index, artifact=artifact)))
        except ProductionError as exc:
            cause = str(exc.diagnostic.details.get('cause', ''))
            if exc.diagnostic.code != 'EVIDENCE_CAPTURE_FAILED' or not cause.startswith('missing file:'):
                raise
            acquisition_failures.append({'artifact': artifact,
                'provider_output_id': None if acquired_ids is None else acquired_ids[index],
                'reason': 'returned file is not present in the Studio'})
    offset = len(artifacts)
    for index, pointer in enumerate(image_pointers, offset):
        if prepared['task']['artifact'] != 'image':
            raise ValueError('inline image selectors require an image task')
        raw = _image_bytes(_selected(document, pointer, 'response image pointer'))
        item = _saved(root, directory, raw)
        captured.append(workflow.capture(root, run, item['path'], note,
                                         output_identity=output_identity(index, pointer=pointer)))

    cost = None if cost_pointer is None else _selected(document, cost_pointer, 'response cost pointer')
    if cost is not None:
        lifecycle.validate_cost(cost)
    loaded = workflow.read_run(root, run)
    acquired = [row for row in loaded.rows if row['event'] == 'candidate']
    acquired_ids_saved = [row['data']['output_identity']['value'] for row in acquired
                          if (row['data'].get('output_identity') or {}).get('kind') == 'provider-id']
    acquired_count = len(acquired)
    receipt = {'claim': claim['sha256'], 'actor': actor,
               'requested_outputs': claim['data']['count'], 'returned_outputs': returned_count,
               'acquired_outputs': acquired_count,
               'provider_output_ids': [] if returned_ids is None else returned_ids,
               'acquired_provider_output_ids': acquired_ids_saved,
               'output_seeds': output_seeds,
               'returned_outputs_pointer': returned_outputs_pointer,
               'output_id_pointers': [] if output_id_pointers is None else output_id_pointers,
               'acquired_output_id_pointers': [] if acquired_output_id_pointers is None else acquired_output_id_pointers,
               'output_seed_pointers': [] if output_seed_pointers is None else output_seed_pointers,
               'acquisition_failures': acquisition_failures,
               'cost': cost, 'final': final, 'reason': reason,
               'response': {'path': response['path'], 'sha256': response['sha256'], 'locator': 'whole'}}
    if submission is not None:
        receipt['submission'] = submission
    result = _settle(root, run, receipt)
    result['candidates'] = [row['sha256'] for row in acquired]
    result['received'] = [row['sha256'] for row in captured]
    from production_execution import candidate_images
    result['candidate_images'], result['candidate_image_diagnostics'] = candidate_images(root, loaded)
    summary = result.pop('output_summary')
    result['output_counts'] = {key: summary[key] for key in
        ('requested_outputs', 'returned_outputs', 'acquired_outputs', 'final')}
    result['response_output_counts'] = {key: receipt[key] for key in
        ('returned_outputs', 'final')}
    result['provider_output_ids'] = summary['provider_output_ids']
    result['output_seeds'] = summary['output_seeds']
    result['output_seed_records'] = summary['output_seed_records']
    result['unresolved_response_identities'] = summary['unresolved_response_identities']
    result['acquisition_failures'] = receipt['acquisition_failures']
    return result
