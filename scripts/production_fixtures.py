#!/usr/bin/env python3
"""Explicit synthetic fixtures for tests and executable examples, not approvals.

Only test/example programs import this module. Runtime commands never fill in
missing direction, authority, evidence or decisions on an author's behalf.
"""
from __future__ import annotations
from pathlib import Path
import execution_contract as c
from pack_manager import generate_uuid7
from model_prompt_input_fixtures import prompt_input

ACTOR = 'SYNTHETIC FIXTURE OPERATOR - NOT USER CONSENT'


def prepare_fixture_bytecode(source: Path, copied: Path) -> dict[str, int]:
    """Carry prepared import caches into an independent synthetic installation.

    Reuse only this interpreter's checked-hash bytecode matching the receiving
    source bytes. The receiver owns separate files; later source edits still
    trigger Python's hash check even when size and timestamps do not change.
    Missing, malformed or stale caches are compiled from the receiving source,
    so focused tests can also start without prepared bytecode.
    """
    import importlib.util
    import marshal
    import py_compile
    from types import CodeType

    counts = {'reused': 0, 'compiled': 0}
    for module in sorted(copied.rglob('*.py')):
        name = Path(importlib.util.cache_from_source(str(module))).name
        cache = module.parent / '__pycache__' / name
        origin = source / module.relative_to(copied)
        inherited = origin.parent / '__pycache__' / name
        try:
            raw = inherited.read_bytes() if not inherited.is_symlink() else b''
        except OSError:
            raw = b''
        matches = (len(raw) > 16 and raw[:4] == importlib.util.MAGIC_NUMBER
                   and raw[4:8] == b'\x03\x00\x00\x00'
                   and raw[8:16] == importlib.util.source_hash(module.read_bytes()))
        if matches:
            try:
                matches = isinstance(marshal.loads(raw[16:]), CodeType)
            except (EOFError, TypeError, ValueError):
                matches = False
        if matches:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(raw)
            counts['reused'] += 1
        else:
            py_compile.compile(str(module), cfile=str(cache), doraise=True,
                               invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
            counts['compiled'] += 1
    return counts


def run_entrypoint(argv, *, cwd: Path, env=None, encoding='utf-8', errors='strict'):
    """Exercise a real script entrypoint for argument, output and domain checks.

    This is deliberately not an OS-process emulator. Tests of process startup,
    executable selection, native stdio, environment inheritance, interruption or
    recovery keep subprocess.run. Imported modules are reused; each invocation
    gets an empty execution context and independent catalog state. Calls must
    run on the process's main thread (parallel callers use separate workers).
    Input is an independent empty stream; stdin contracts use a subprocess.

    Only SystemExit becomes a CompletedProcess result, as at the Python command
    boundary. An exception the script itself did not handle remains an exception
    in the test, including KeyboardInterrupt. No operation or validator is mocked.
    """
    from collections import OrderedDict
    from contextlib import ExitStack, chdir
    import contextvars
    import io
    import os
    import runpy
    import subprocess
    import sys
    import tempfile
    import threading
    from unittest.mock import patch
    from catalog_retrieval import runtime

    arguments = list(map(os.fspath, argv))
    if len(arguments) < 2 or arguments[1].startswith('-'):
        raise ValueError('entrypoint tests require Python followed by a script path')
    if Path(arguments[0]).resolve() != Path(sys.executable).resolve():
        raise ValueError('executable selection requires a subprocess test')
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError('entrypoint tests require the process main thread')
    directory = Path(cwd).resolve()
    script = Path(arguments[1])
    script = script if script.is_absolute() else directory / script
    environment = dict(os.environ if env is None else env)
    stdin = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors=errors)
    output, diagnostic = io.BytesIO(), io.BytesIO()
    stdout = io.TextIOWrapper(output, encoding=encoding, errors=errors, write_through=True)
    stderr = io.TextIOWrapper(diagnostic, encoding=encoding, errors=errors, write_through=True)

    def invoke():
        try:
            runpy.run_path(arguments[1], run_name='__main__')
        except SystemExit as exc:
            if exc.code is None:
                return 0
            if isinstance(exc.code, int):
                return exc.code
            print(exc.code, file=sys.stderr)
            return 1
        return 0

    # Keep the caller's actual objects, not just their settings. Runtime setup
    # clears its selected catalog and indexes; it must clear these private call
    # values rather than the test fixture's existing catalog or read context.
    isolated_runtime = {
        '_PACK_SETTINGS': None, '_PACK_CATALOG_CACHE': None, '_SEARCH_INDEX_CACHE': None,
        '_CORPUS_CACHE': OrderedDict(), '_RUNTIME_PROFILE_CACHE': OrderedDict(),
        '_INDEXED_ENTRY_CACHE': OrderedDict(), '_ASSET_DETAIL_CACHE': OrderedDict(),
    }
    try:
        with ExitStack() as scope:
            scope.enter_context(chdir(directory))
            scope.enter_context(patch.dict(os.environ, environment, clear=True))
            scope.enter_context(patch.object(sys, 'argv', arguments[1:]))
            scope.enter_context(patch.object(sys, 'path', [str(script.parent), *sys.path]))
            for name, value in (('stdin', stdin), ('stdout', stdout), ('stderr', stderr),
                                ('__stdin__', stdin), ('__stdout__', stdout), ('__stderr__', stderr)):
                scope.enter_context(patch.object(sys, name, value))
            scope.enter_context(patch.object(tempfile, 'tempdir', None))
            scope.enter_context(patch.object(c, '_ROOTS', {}))
            for name, value in isolated_runtime.items():
                scope.enter_context(patch.object(runtime, name, value))
            code = contextvars.Context().run(invoke)
            stdout.flush()
            stderr.flush()
        # subprocess text mode normalizes physical CR/CRLF line endings too.
        def text(raw):
            return raw.decode(encoding, errors).replace('\r\n', '\n').replace('\r', '\n')
        return subprocess.CompletedProcess(arguments, code, text(output.getvalue()), text(diagnostic.getvalue()))
    finally:
        stdin.close()
        stdout.close()
        stderr.close()


def current_request(root: Path, text: str | None = None) -> str:
    """Write an explicit synthetic instruction for input-boundary tests."""
    path = root / 'fixture-current-request.txt'
    if text is not None or not path.exists():
        path.write_text(text or 'Exercise the explicitly specified synthetic production artifact.', encoding='utf-8')
    return path.relative_to(root).as_posix()


def authoring_inputs(root: Path, task_path: str | None, out_dir: str, **choices) -> dict:
    """Select concrete protocol-fixture input, keeping runtime defaults out of tests."""
    import production_inputs
    choices.setdefault('operation', 'amend' if task_path is not None or choices.get('from_run') else 'compose')
    choices.setdefault('stage', 'prepare')
    choices.setdefault('request_file', current_request(root))
    route = choices.get('route')
    if route is None and task_path is not None:
        route = c.load(root / task_path)['route']
    if route is None and choices.get('from_run'):
        import production_operations as production_workflow
        route = production_workflow.read_run(root, choices['from_run']).prepared['task']['route']
    if route in {'development', 'world-realization', 'story-context'}:
        choices.setdefault('focus', 'supporting-setting')
    return production_inputs.draft_inputs(root, task_path, out_dir, **choices)


def authoring_arguments(arguments: list[str]) -> list[str]:
    """Give CLI protocol fixtures the same explicit request and operation."""
    result = list(arguments)
    if 'draft-inputs' not in result:
        return result
    root = Path(result[result.index('--root') + 1])
    if '--operation' not in result:
        result += ['--operation', 'amend' if '--task' in result or '--from-run' in result else 'compose']
    if '--stage' not in result:
        result += ['--stage', 'prepare']
    if '--request-file' not in result:
        result += ['--request-file', current_request(root)]
    if '--focus' not in result:
        route = result[result.index('--route') + 1] if '--route' in result else None
        if route is None and '--task' in result:
            route = c.load(root / result[result.index('--task') + 1])['route']
        if route in {'development', 'world-realization', 'story-context'}:
            result += ['--focus', 'supporting-setting']
    return result


def acquire_application(root: Path, choices_path: str, source_id: str, content, *,
                        application: str | None = None, role: str = 'design') -> dict:
    """Acquire a separately authored fixture source and select its actual value."""
    import authoring_work
    basis_path = root / Path(choices_path).parent / 'work-basis.json'
    basis = authoring_work.expand_basis(c.load(basis_path))
    raw = content.encode('utf-8') if isinstance(content, str) else c.encoded(content)
    path = root / ('fixture-source-' + source_id + ('.txt' if isinstance(content, str) else '.json'))
    path.write_bytes(raw)
    source = {'id': source_id, 'path': path.relative_to(root).as_posix(), 'role': role,
              'disposition': 'applied', 'locator': 'whole source', 'reason': 'Explicit current fixture source.'}
    sources = {**basis['sources'], source_id: authoring_work.acquire_source(raw,
        format='text' if isinstance(content, str) else 'json', origin={'kind': 'studio-source', 'source': source})}
    applications = {**basis['applications'], application or source_id: {'source': source_id, 'pointer': ''}}
    revised = authoring_work.revise_basis(basis, sources=sources, applications=applications)
    basis_path.write_bytes(c.encoded(authoring_work.stored_basis(revised)))
    return revised


def bind_work_basis(root: Path, spec: dict, *, request: str | None = None,
                    focus: str = 'character') -> dict:
    """Acquire the fixture's actual source values and publish their task projection."""
    import authoring_work
    import production_authoring
    import production_authoring_work
    request = (root / current_request(root)).read_text(encoding='utf-8') if request is None else request
    authored = production_authoring.blank(spec)
    specification = (spec.get('generation') or {}).get('production_spec')
    if specification is None:
        specification = next((row['path'] for row in spec['sources']
            if row['role'] == 'production-spec' and row['disposition'] == 'applied'), None)
    if specification is not None:
        authored['documents']['production_spec'] = c.load(root / specification)
    choices = {'authoring': authored}
    previous = authoring_work.expand_basis(c.load(root / spec['work_basis'])) if spec.get('work_basis') else None
    choices, basis, _ = production_authoring_work.begin(choices, task=spec, operation='compose',
        request=request, read_source=lambda path: c.read(root / path), prior_basis=previous,
        initial=True, focus=focus)
    directory = 'fixture-authoring/' + c.content_id(basis)
    projected, files, _ = production_authoring_work.project(basis, choices, directory)
    files['work-basis.json'] = c.encoded(authoring_work.stored_basis(basis))
    production_authoring_work.publish_sources(root, directory, files, durable=False)
    spec.update(projected['authoring']['task'])
    return basis


def task_definition(root: Path, spec: dict, *, artifact: str = 'text',
                    execution: str = 'authored') -> dict:
    """Declare synthetic task content and authority before binding its completed inputs."""
    spec.setdefault('production_id', generate_uuid7())
    spec['artifact'] = artifact
    spec['execution'] = execution
    spec['direction'] = {'purpose': 'Exercise an explicitly declared synthetic deliverable.',
                         'intended_effect': 'Make no claim of generated artwork or user approval.',
                         'basis': [], 'decisions': [], 'source_allowances': [], 'action_slice': None,
                         'limitations': ['Synthetic fixture only.']}
    for criterion in spec['criteria']:
        criterion['evidence'] = 'artifact'
        criterion.setdefault('origin', {'kind': 'user-request'})
        criterion.setdefault('observation', {'scope': 'observable'})
    spec['authority'] = 'fixture-authority.json'
    current_request(root)
    authority = {'task_id': spec['task_id'], 'issuer': 'SYNTHETIC TEST FIXTURE',
                 'evidence': {'path': 'fixture-authority-basis.txt', 'locator': 'whole'},
                 'grants': [{'id': 'fixture-grant', 'actor': ACTOR, 'mode': 'direct',
                             'operations': ['direction', 'edit', 'submit', 'select', 'adopt'],
                             'targets': ['purpose', 'delivery', 'decision:expression', 'canon:sheet'],
                             'protected_criteria': [], 'expires_at': None, 'request_scope': None,
                             'submission_validation_modes': ['target-schema', 'bounded-probe', 'observed-profile']}], 'stop_conditions': []}
    (root / spec['authority']).write_bytes(c.encoded(authority))
    (root / 'fixture-authority-basis.txt').write_text('Synthetic test declaration, not a real user instruction.\n', encoding='utf-8')
    return spec


def task(root: Path, spec: dict, *, artifact: str = 'text', execution: str = 'authored',
         focus: str = 'character') -> dict:
    """Declare a synthetic task, then read and bind its completed inputs once."""
    from reading_fixtures import task_reading
    task_definition(root, spec, artifact=artifact, execution=execution)
    task_reading(root, spec)
    bind_work_basis(root, spec, focus=focus)
    return spec


def grant(root: Path, run: str, intent: dict, *, reason: str = 'Synthetic test operation only.') -> str:
    import production_operations as w
    request = w.draft_authorization(root, run, 'fixture-grant', intent)
    request['reason'] = reason
    if intent['operation'] == 'submit' and 'request_decision' in request:
        prepared = w.load_run(root, run)[1]
        if prepared['task']['execution'] in {'dispatcher', 'external'}:
            from production_request import assessment_source
            from production_store import read_authority
            authority = read_authority(root, prepared['task']['task_id'])
            evidence = authority.document['evidence']
            request['request_decision']['principal_approval'] = assessment_source(root, intent['payload'],
                authority=authority, path=evidence['path'], locator=evidence['locator'])
        assess_rendition(request['request_decision']['rendition_review'])

    path = 'fixture-authorization-' + generate_uuid7() + '.json'
    (root / path).write_bytes(c.encoded(request))
    return w.authorize(root, run, path)['sha256']


def assess_rendition(review: dict) -> None:
    """Author the three explicit judgments of the labeled synthetic fixture actor."""
    reasons = {
        'finished-image': 'Synthetic depiction fixture assessed across every actual text field; not image quality or user approval.',
        'supplied-inputs': 'Synthetic supplied-media assignments and input-use directions were assessed against this exact input.',
        'ownership': 'Synthetic fixture keeps production bookkeeping separate from model image text and native controls.',
    }
    for item in review['assessments']:
        item.update(conclusion='satisfied', reason=reasons[item['criterion']])


def external_image_input(root: Path, spec: dict, *, count: int = 1) -> str:
    """Author a reference-free exact external request for a synthetic image task."""
    model = 'synthetic-external-image'
    specification = (spec.get('generation') or {}).get('production_spec')
    if specification is None:
        specification = next((row['path'] for row in spec['sources']
                              if row['role'] == 'production-spec' and row['disposition'] == 'applied'), None)
    if specification is not None:
        model = c.load(root / specification)['target_model']
    stem = 'fixture-external-' + generate_uuid7()
    request_file, evidence_file, input_file = (stem + suffix for suffix in ('-request.json', '-evidence.txt', '-input.json'))
    prompt = (root / spec['delivery']['path']).read_bytes().decode('utf-8')
    (root / request_file).write_bytes(c.encoded({'model': model, 'prompt': prompt, 'count': count}))
    (root / evidence_file).write_text('Synthetic external request contract; no real provider claim.\n', encoding='utf-8')
    value = {'artifact_type': 'image-input-plan',
             'model': {'requested': model, 'catalog_status': 'missing', 'catalog_model': None,
                       'prompt_input': prompt_input('descriptive'),
                       'target': {'service': 'synthetic', 'model_identifier': model, 'operation': 'generation'},
                       'evidence': {'path': evidence_file, 'sha256': c.sha256_file(root / evidence_file), 'locator': 'whole'}},
             'references': [],
             'external_request': {'file': request_file, 'model_field': ['model'], 'prompt_field': ['prompt'],
                                  'prompt_syntax': {'default': 'literal', 'control': None},
                                  'count_field': ['count'], 'operation_field': None, 'count': count, 'reference_fields': []}}
    (root / input_file).write_bytes(c.encoded(value))
    spec['image_input'] = input_file
    return input_file


def handoff(root: Path, run: str, recipient: str, method: str) -> dict:
    import production_operations as w
    intent = w.handoff_intent(root, run, recipient, method)
    rows = w.load_run(root, run)[3]
    matching = [r for r in rows if r['event'] == 'handoff' and
                r['data']['recipient'] == recipient and r['data']['method'] == method]
    authorization = matching[-1]['data']['authorizations'][0] if matching else grant(root, run, intent)
    return w.handoff(root, run, recipient, method, authorization)


def scratch_home_dir(folder: Path) -> Path:
    """`folder` as a configuration directory whose pack state enables the shipped default packs alone.

    A command started with CPB_HOME at this folder reads that state, never the
    pack state of the person running the suite or the packs beside the shipped ones.
    """
    import shutil
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).resolve().parents[1] / 'config' / 'default-pack-state.json', folder / 'pack-state.json')
    return folder


def scratch_home(folder: Path):
    """A patch that points CPB_HOME at `folder`, prepared by `scratch_home_dir`.

    Operation logs and the home reading ledger of one test then stay in that folder.
    """
    import os
    from unittest.mock import patch
    scratch_home_dir(folder)
    return patch.dict(os.environ, {'CPB_HOME': str(folder)})


def observation(value: dict) -> dict:
    for item in value['observations']:
        item['evidence'] = 'candidate'
        item['interpretation'] = 'Synthetic fixture interpretation, not artistic evaluation.'
        item['limitations'] = ['Not a user acceptance or model-quality test.']
    return value


def cite_failed_requests(root: Path, run: str, review: dict) -> None:
    """Add one synthetic comparison per instruction behind a failed image check."""
    import production_operations
    failed = {row['criterion']: row for row in review['checks'] if row['verdict'] == 'fail'}
    if not failed:
        return
    basis = production_operations.review_basis(root, run)
    for source in basis.get('request_check', {}).get('requests', []):
        checks = [failed[key] for key in source['criteria'] if key in failed]
        if checks:
            for check in checks:
                check['observation_indices'].append(len(review['observations']))
            review['observations'].append({'evidence': source['evidence'], 'locator': {'kind': 'whole'},
                'observation': source['preview'], 'interpretation': 'Synthetic fixture instruction.',
                'limitations': ['This comparison exercises the protocol only.']})


def selection(root: Path, run: str, value: dict) -> dict:
    import production_operations as w
    value['selector'] = ACTOR
    value['authorization'] = grant(root, run, w.selection_intent(value))
    return value


def rendered_request(package: dict, *, seed: int | None, count: int) -> dict:
    """Create a declared synthetic request for isolated recording/authority tests."""
    import request_contract as rc
    record = package['request_validation']
    target = record['target']
    request = {'model': target['model_identifier'], 'operation': target['operation'],
               'text': package['composition_prompt'], 'count': count, 'taskUUID': 'synthetic-request'}
    fields = [{'id': 'model', 'field': ['model'], 'kind': 'fixed'},
              {'id': 'operation', 'field': ['operation'], 'kind': 'fixed'},
              {'id': 'text', 'field': ['text'], 'kind': 'content'},
              {'id': 'count', 'field': ['count'], 'kind': 'parameter'}]
    if seed is not None:
        request['seed'] = seed
        fields.append({'id': 'seed', 'field': ['seed'], 'kind': 'parameter'})
    layout = {'model': ['model'], 'operation': ['operation'], 'primary_text': ['text'],
              'negative_text': None, 'output_count': ['count'], 'fixed_output_count': None,
              'seed': ['seed'] if seed is not None else None, 'media': [],
              'management': [['taskUUID']], 'content': [{'id': 'text', 'field': ['text']}], 'fields': fields}
    execution = {key: record[key] for key in ('service_execution_sha256', 'offering_contract_sha256', 'transport_sha256')}
    visual = package['visual_continuity']
    return rc.seal(request, layout, [], target, execution, [], [],
                   {'subjects': visual['subjects'], 'purpose': visual['purpose'], 'output_kind': 'image'})


def claim(root: Path, run: str, package: dict, journal: Path, count: int = 2) -> dict:
    import production_operations as w
    rendered = rendered_request(package, seed=None, count=count)
    target = rendered['sealed']['target']
    intent = w.submission_intent(package, rendered=rendered, seed=None, count=count,
                                 offering={'service': target['service'], 'model_identifier': target['model_identifier']}, service={})
    authorization = grant(root, run, intent)
    (journal / 'request-contract.json').write_bytes(c.encoded(rendered))
    return w.claim_dispatch(root, run, package, journal, intent, authorization, rendered=rendered, authentication=None)


def prepare_external_delivery(root: Path, prompt: str, *, route: str = 'generation',
                     artifact: str = 'image', sources: list | None = None, model: str | None = None) -> str:
    """Explicit local test setup; never imported by an operational entrypoint."""
    import work_ledger
    import production_operations as w
    started = work_ledger.begin(root, 'Synthetic external package construction', ['prepare', 'inspect'])
    (root / 'fixture-delivery.txt').write_text(prompt, encoding='utf-8')
    spec = {'task_id': started['task_id'], 'route': route, 'features': ['generation-package'],
            'sources': sources or [], 'delivery': {'path': 'fixture-delivery.txt',
             'translation_notes': 'Exact synthetic test input.'},
            'criteria': [{'id': 'output', 'strength': 'hard', 'text': 'Inspect actual received fixture bytes.'}],
            'world_views': []}
    if artifact == 'image':
        external_image_input(root, spec)
    task(root, spec, artifact=artifact, execution='external')
    if model is not None:
        from reading_fixtures import fixture_reading
        reading = fixture_reading(route=route, features=spec['features'], operation='prepare',
                                  model=model, studio=root, execution='external')
        spec['route_reading'] = 'fixture-model-reading.json'
        (root / spec['route_reading']).write_bytes(c.encoded(reading))
    (root / 'fixture-task.json').write_bytes(c.encoded(spec))
    run = w.prepare(root, 'fixture-task.json')['run']
    return run


def bind_package(root: Path, run: str, package: dict) -> dict:
    import copy
    import production_binding
    from generation_payload_builder import generation_input_sha256
    value = copy.deepcopy(package)
    from visual_fixtures import fixture_visual
    from generation_payload_builder import sha256_json
    value['visual_continuity'] = fixture_visual(value['production_spec'], root=root)
    value['visual_continuity_sha256'] = sha256_json(value['visual_continuity'])
    value['generation_contract']['visual_continuity_sha256'] = value['visual_continuity_sha256']
    from reading_fixtures import fixture_reading
    from generation_payload_builder import sha256_json
    from production_operations import assert_current
    owner = assert_current(root, run)
    reading = fixture_reading(route=value['route_reading']['route'], features=value['route_reading']['features'],
                              model=value['model'], service=value['service'], execution=owner.prepared['task']['execution'])
    value['route_reading'] = reading
    value['route_reading_sha256'] = sha256_json(reading)
    value['generation_contract']['route_reading_sha256'] = sha256_json(reading)
    value['production_binding'] = production_binding.create(root, run, value['composition_prompt'])
    from request_validation_fixtures import fixture_validation
    import input_contracts
    validation = fixture_validation(root, value['model'], reference_mode='authored-rendition')
    reader, _ = input_contracts.capture_validation(validation, root=root)
    reader.basis(value['visual_continuity']['basis'])
    input_contracts.attach(value, validation, reader)
    commitment = generation_input_sha256(value)
    value['generation_input_sha256'] = commitment
    value['generation_contract']['generation_input_sha256'] = commitment
    return value
