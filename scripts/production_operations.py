#!/usr/bin/env python3
"""Prepare, authorize, execute, observe, revise and complete a production task.

Every operation uses the current authored contract. Planning and observation do
not establish consent. Only explicit, scoped grants authorize actions; hashes
prove consistency of recorded bytes, never artistic success or user identity.
"""
from __future__ import annotations
import read_context
import operation_context as _operation_context

from dataclasses import dataclass
from functools import lru_cache, partial
import json
from pathlib import Path
import shutil
import tempfile
from typing import Any, Mapping, TYPE_CHECKING
import uuid

import execution_contract as c
import production_store as store
from production_diagnostics import ProductionError, compare_exact
import execution_lifecycle as lifecycle
import execution_routes
from pack_manager import generate_uuid7
import production_evidence as media
import production_permissions as permissions
import production_plan as plan
import runtime_snapshot
from production_read_model import DecisionRead, DecisionReader, RunReader, RunSnapshot, RunView
from owned_json import freeze, json_value, mutable

if TYPE_CHECKING:
    import ast

ROOT = Path(__file__).resolve().parents[1]
REVIEW_CANDIDATE_EVIDENCE = 'candidate'
EVENTS = {'authorization', 'handoff', 'external-claim', 'dispatch-claim',
          'dispatch-results', 'candidate', 'review', 'selection', 'edit',
          'adoption-claim', 'adoption-authority', 'adoption-result', 'image-edit-claim', 'image-edit-output', 'completion',
          'disposition', 'handoff-ready', 'capture-status', 'execution-outcome', 'abandoned',
          'slot-acceptance', 'cleanup-observation', 'authored-save', 'authored-delivery', 'authored-review'} | lifecycle.EVENTS


def run_identifier(run: Any) -> str:
    try:
        identifier = uuid.UUID(run)
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError('run must be a UUIDv7') from exc
    if identifier.version != 7 or str(identifier) != run:
        raise ValueError('run must be a canonical UUIDv7')
    return run


def run_dir(root: Path, run: str, *, exists: bool = True) -> Path:
    return c.local(root, 'production/runs/' + run_identifier(run), exists=exists)


def schema_check(value: Any, name: str) -> None:
    from state_protocol import read_schema, validate_against_schema
    schema = read_schema(ROOT / f'schemas/authoring/production-{name}.schema.json')
    errors = validate_against_schema(value, schema)
    if errors:
        raise ValueError('production ' + name + ': ' + '; '.join(errors))


def validate_task(task: Any) -> dict:
    if isinstance(task, dict):
        production_identifier(task.get('production_id'))
    schema_check(task, 'task')
    if task.get('authored') is not None and task['execution'] != 'authored':
        raise ValueError('authored completion and target choices belong to an authored task')
    if task.get('authored_basis') is not None and task['execution'] != 'authored':
        raise ValueError('an authored assessment basis belongs to an authored task')
    route = execution_routes.resolve(task['route'], task['features'], execution=task['execution'],
        operation='author' if task['execution']=='authored' else 'prepare')
    plan.strings(task['features'], 'features')
    if bool(task.get('semantic_edit')) != ('semantic-instruction-edit' in route['features']):
        raise ValueError('semantic-instruction-edit requires an explicit semantic_edit plan and vice versa')
    if task.get('semantic_edit') and (task['artifact'] != 'image' or task['execution'] not in {'external', 'dispatcher'}):
        raise ValueError('semantic editing uses an image task with a declared model execution')
    if task.get('semantic_edit') and not task.get('image_input'):
        raise ValueError('semantic editing requires a shared image_input plan')
    if task.get('image_input') and (task['artifact'] != 'image' or task['execution'] not in {'external', 'dispatcher'}):
        raise ValueError('image inputs use an image task with a declared model execution')
    if task['artifact'] == 'image' and task['execution'] == 'external' and not task.get('image_input'):
        raise ValueError('external image tasks require an exact image_input request, including reference-free generation')
    if bool(task.get('scene_materials', [])) != ('scene-persona' in route['features']):
        raise ValueError('scene-persona requires explicit scene_materials selectors and vice versa')
    ids: set[str] = set()
    application_ids: set[str] = set()
    roles: set[str] = set()
    for source in task['sources']:
        if source['id'] in ids:
            raise ValueError('duplicate source id')
        ids.add(source['id'])
        applications = source.get('applications', [])
        if source.get('origin') is not None and not applications:
            raise ValueError('a projected source requires its actual source applications')
        for application in applications:
            if application['id'] in application_ids:
                raise ValueError('duplicate source application id: ' + application['id'])
            application_ids.add(application['id'])
        if source['disposition'] == 'applied':
            roles.add(source['role'])
    if set(route['source_roles']) - roles:
        raise ValueError('missing applied source roles: ' + ', '.join(sorted(set(route['source_roles']) - roles)))
    ids = set()
    for criterion in task['criteria']:
        if criterion['id'] in ids:
            raise ValueError('duplicate criterion id')
        ids.add(criterion['id'])
    if 'world-view' in route['features'] and not task['world_views']:
        raise ValueError('selected route requires a compiled world view')
    moments = task.get('moment_views', [])
    if bool(moments) != ('story-context' in route['features']):
        raise ProductionError('INPUT_CONSISTENCY_ERROR',
            'story-context requires selected moment views and vice versa',
            phase='task-contract', pointer='$.moment_views',
            guidance={'document_path': 'references/runtime/story-context.md#use-the-moment-in-production'},
            required_action='Select the verified moment views needed by this task and its matching features. '
                            'When features change, issue the route reading for that selection and apply it to the task.')
    for entries in (task['world_views'], moments):
        keys = [c.content_id(x) for x in entries]
        if len(keys) != len(set(keys)):
            raise ValueError('duplicate bounded view selector')
    plan.validate(task['direction'], task['sources'], task['criteria'], task_id=task['task_id'])
    import production_expression
    production_expression.validate(task)
    import identity_coverage
    identity_coverage.validate_task(task)
    return route


def world_views(root: Path, task: dict, add) -> list[dict]:
    """The selected compiled world views, each verified against its current bundle."""
    views = []
    for spec in task['world_views']:
        import world_realization as world
        directory = c.local(root, spec['bundle'])
        checked = world.verify_bundle(root, spec['plan'], directory)
        if not checked['ok']:
            raise ValueError('world bundle is stale or invalid')
        compiled = world.compile_plan(root, spec['plan'])
        matches = [v for u in compiled['units'] if u['unit_id'] == spec['unit_id']
                   for v in u['views'] if v['view_id'] == spec['view_id']]
        if len(matches) != 1:
            raise ValueError('world selector must identify one view')
        views.append(matches[0])
        world_plan = c.decode(add(root, spec['plan']))
        for source in world_plan['sources']:
            add(root, source['path'])
        for file in sorted(directory.rglob('*')):
            if file.is_file() or file.is_symlink():
                add(root, file.relative_to(root).as_posix())
    return views


def moment_views(root: Path, task: dict, add) -> list[dict]:
    """The selected story moment views, each with its query and sources unchanged."""
    moments = []
    for spec in task.get('moment_views', []):
        import story_context as moment
        directory = c.local(root, spec['bundle'])
        compiled = moment.materialize(root, spec['query'])
        if not moment.verify_output(compiled, directory)['content_ok']:
            raise ValueError('moment bundle is stale or invalid')
        matches = [v for v in compiled['views'] if v['view_id'] == spec['view_id']]
        if len(matches) != 1 or not matches[0]['requirements_ok']:
            raise ValueError('moment selector must identify a view with satisfied field requirements')
        moments.append(matches[0])
        if c.digest(add(root, spec['query'])) != compiled['author']['query_sha256']:
            raise ValueError('moment query changed during preparation')
        for source in compiled['author']['sources']:
            if c.digest(add(root, source['path'])) != source['sha256']:
                raise ValueError('moment source changed during preparation')
        for name, expected in moment.output_files(compiled).items():
            if add(root, (directory / name).relative_to(root).as_posix()) != expected:
                raise ValueError('moment bundle changed during preparation')
    return moments


def authoring_materials(root: Path, task: dict, add) -> list[dict]:
    """The accepted scene and persona material in its declared scope."""
    import scene_persona
    return scene_persona.consume(root, task.get('scene_materials', []), add, task['artifact'])


# Entry modules of compile and execute; the implementation pinned by a run is what they import.
ENTRY_MODULES = ('production_workflow', 'production_compiler', 'production_execution')


def _module_files(scripts: Path, name: str) -> list[Path]:
    """The files that importing `name` from the scripts directory loads."""
    parts = name.split('.')
    found = []
    for index in range(1, len(parts) + 1):
        base = scripts.joinpath(*parts[:index])
        if (base / '__init__.py').is_file():
            found.append(base / '__init__.py')
        elif index == len(parts) and base.with_suffix('.py').is_file():
            found.append(base.with_suffix('.py'))
        elif not base.is_dir():
            break
    return found


def _imports(path: Path, package: str, tree: ast.Module | None = None) -> tuple[set[str], set[str]]:
    """Module names a source file imports, and the string literals it contains."""
    import ast
    if tree is None:
        tree = ast.parse(c.read(path).decode('utf-8'))
    names, literals = set(), set()
    pending = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
            continue
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ''
            if node.level:
                parent = package.split('.')[:len(package.split('.')) - node.level + 1] if package else []
                base = '.'.join([*parent, *([base] if base else [])])
            if base:
                names.add(base)
            names.update(f'{base}.{alias.name}' if base else alias.name for alias in node.names)
            continue
        elif isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', None)) == 'import_module':
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                names.add(node.args[0].value)
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                literals.add(node.value)
            continue
        elif isinstance(node, ast.Name):
            continue
        # Identifiers, operators and expression contexts have no import or
        # literal children. Inspect the remaining fields directly instead of
        # yielding every node through ast.walk's nested generators.
        for field in node._fields:
            value = getattr(node, field, None)
            if isinstance(value, ast.AST):
                if value._fields:
                    pending.append(value)
            elif isinstance(value, list):
                pending.extend(child for child in value
                               if isinstance(child, ast.AST) and child._fields)
    return names, literals


IMPLEMENTATION_INDEX = 'config/implementation-files.json'
_IMPLEMENTATION_INDEX_CACHE_BYTES = 64 * 1024


@dataclass(frozen=True)
class _ImplementationIndex:
    files: tuple[str, ...]
    sources: tuple[tuple[str, str], ...]
    inventories: tuple[tuple[str, tuple[str, ...]], ...]


def _parse_implementation_index(raw: bytes) -> _ImplementationIndex:
    """Project exact acquired index bytes into immutable validation inputs."""
    try:
        value = c.decode(raw)
        files = value['files']
        sources = value['sources']
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f'{IMPLEMENTATION_INDEX} is missing or invalid; run scripts/rebuild_metadata.py') from exc
    if (not isinstance(files, list) or any(not isinstance(item, str) or not item for item in files)
            or not isinstance(sources, dict)
            or any(not isinstance(key, str) or not isinstance(digest, str) for key, digest in sources.items())):
        raise ValueError(f'{IMPLEMENTATION_INDEX} must list file paths and module digests; run scripts/rebuild_metadata.py')
    if sorted(sources) != sorted(path for path in files if path.endswith('.py')):
        raise ValueError(f'{IMPLEMENTATION_INDEX} does not record a digest for each listed module; run scripts/rebuild_metadata.py')
    return _ImplementationIndex(
        tuple(sorted(set(files) | {IMPLEMENTATION_INDEX})),
        tuple(sorted(sources.items())),
        tuple((parent, tuple(path for path in files if path.startswith(parent + '/')))
              for parent in ('schemas', 'protocols')),
    )


# Only bounded index bytes and their pure projections are retained. Current
# module contents, path checks and directory inventories are never cached here.
_cached_implementation_index = lru_cache(maxsize=8)(_parse_implementation_index)


def implementation_files() -> list[str]:
    """The installed files a prepared run depends on, relative to the Skill directory.

    `scripts/rebuild_metadata.py` writes the list from `implementation_closure`
    into `config/implementation-files.json` with the digest of each module it
    read, so a preparation reads one file instead of parsing every module
    again. The index is part of the list. An index is stale, and refused, when
    a listed module changed since it was written, because a changed module may
    import other files, or when the schema directory holds other files.
    """
    files, _ = _read_implementation_index()
    return files


def _read_implementation_index() -> tuple[list[str], dict[str, tuple[str, int]]]:
    """Verify the current index and retain the fingerprints it already checked.

    A snapshot pins the same index and module editions this acquisition
    verified. Publication independently checks their current files again.
    """
    try:
        raw = c.read(c.local(ROOT, IMPLEMENTATION_INDEX))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f'{IMPLEMENTATION_INDEX} is missing or invalid; run scripts/rebuild_metadata.py') from exc
    index = (_cached_implementation_index(raw) if len(raw) <= _IMPLEMENTATION_INDEX_CACHE_BYTES
             else _parse_implementation_index(raw))
    acquired = {IMPLEMENTATION_INDEX: (c.digest(raw), len(raw))}
    rebuild = 'Run scripts/rebuild_metadata.py so the index matches the installation, then run the same command again.'
    for path, expected in index.sources:
        try:
            actual, size = c.file_digest(ROOT, path)
        except (OSError, ValueError):
            actual = None
        if actual != expected:
            raise ProductionError('IMPLEMENTATION_CHANGED',
                                  f'A module of the installed implementation differs from {IMPLEMENTATION_INDEX}.',
                                  phase='implementation', file=path, expected=expected, actual=actual, required_action=rebuild)
        acquired[path] = (actual, size)
    for parent, expected in index.inventories:
        listed = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / parent).rglob('*.json'))
        if tuple(listed) != expected:
            raise ProductionError('IMPLEMENTATION_CHANGED',
                                  f'The {parent} directory differs from the files {IMPLEMENTATION_INDEX} lists for it.',
                                  phase='implementation', file=parent, required_action=rebuild)
    return list(index.files), acquired


def implementation_closure(*, parsed: Mapping[Path, ast.Module] | None = None) -> list[str]:
    """Compute the implementation list from the source: the modules that compile
    and execute import, the schemas, the data files those modules name, and the
    route manifest. Tests, smoke tests and release metadata are left out. A
    caller analyzing the same acquired sources can supply their parsed trees;
    otherwise each source is read once during this computation.
    """
    scripts = ROOT / 'scripts'
    pending = list(ENTRY_MODULES)
    modules, literals = set(), set()
    while pending:
        name = pending.pop()
        for path in _module_files(scripts, name):
            relative = path.relative_to(ROOT).as_posix()
            if relative in modules or path.name.startswith('test_') or path.name.endswith('_smoke_test.py'):
                continue
            modules.add(relative)
            # The package a relative import starts from: the directory holding the file.
            package = '.'.join(path.relative_to(scripts).with_suffix('').parts[:-1])
            found, strings = _imports(path, package, parsed.get(path) if parsed is not None else None)
            literals.update(strings)
            pending.extend(found)
    files = set(modules) | {execution_routes.MANIFEST, IMPLEMENTATION_INDEX}
    # Validators choose schema files by computed names, so every schema and every
    # protocol record is part of the implementation.
    for parent in ('schemas', 'protocols'):
        files.update(f.relative_to(ROOT).as_posix() for f in (ROOT / parent).rglob('*.json'))
    files.update(f.relative_to(ROOT).as_posix() for f in scripts.glob('*.json') if f.name in literals)
    return sorted(files)


def freshness_error(dependency: dict, actual: str | None, *, run: str | None, phase: str = 'freshness') -> ProductionError:
    """A pinned file that changed or disappeared: the installed implementation, or a creative source."""
    if dependency['space'] == 'skill':
        return ProductionError('IMPLEMENTATION_CHANGED',
            'The installed implementation changed after preparation.' if actual is not None
            else 'A file of the installed implementation is unavailable.',
            phase='implementation', file=dependency['path'], run=run, expected=dependency.get('selection_sha256', dependency['sha256']), actual=actual,
            required_action='Prepare the task again with the current installation; the creative input is unchanged.')
    if actual is None:
        return ProductionError('SOURCE_CHANGED', 'A live creative source is unavailable.', phase=phase,
                               file=dependency['path'], run=run, expected=dependency.get('selection_sha256', dependency['sha256']), actual=None,
                               required_action='Restore or reselect the source, then prepare the current inputs as a new run.')
    return ProductionError('SOURCE_CHANGED', 'A live creative source differs from the captured input.', phase=phase,
                           file=dependency['path'], run=run, expected=dependency.get('selection_sha256', dependency['sha256']), actual=actual,
                           required_action='Prepare the current source files again to capture the intended content.')


def implementation_error(changed: list[tuple], *, run: str | None) -> ProductionError:
    """One finding for a run's changed installation, naming every changed file.

    One update of the installation changes many pinned files together and has
    one remedy. `file`, `expected` and `actual` name the first changed file;
    `changed_files` lists all of them in dependency order.
    """
    first, actual, cause = changed[0]
    error = freshness_error(first, actual, run=run)
    error.__cause__ = cause
    if len(changed) == 1:
        return error
    files = [{'path': dependency['path'],
              'expected': dependency.get('selection_sha256', dependency['sha256']), 'actual': current}
             for dependency, current, _ in changed]
    return ProductionError('IMPLEMENTATION_CHANGED',
        f'{len(files)} files of the installed implementation changed or are unavailable after preparation.',
        phase='implementation', file=first['path'], run=run,
        expected=files[0]['expected'], actual=actual, changed_files=files,
        required_action='Prepare the task again with the current installation; the creative input is unchanged.')


def check_authoring_work(task: dict, *, read) -> dict:
    """Validate one task's actual content against its acquired common work basis."""
    from authoring_work import expand_basis
    import production_authoring_work
    from production_compiler import GENERATION_FILES, JSON_FILES
    path = task.get('work_basis')
    if path is None:
        raise ProductionError('AUTHORING_WORK_INCOMPLETE',
            'The task has no acquired authoring work basis.', phase='authoring-work', pointer='$.work_basis',
            required_action='Use authoring_work.py begin and context to acquire the current request and subject definitions. '
                'Extract that work with extract WORK --basis --out BASIS.json, select it as task.work_basis, '
                'and export the corresponding applied sources before check or prepare.',
            guidance={'document_path': 'references/runtime/authoring-work.md'})
    basis = expand_basis(c.decode(read(path)))
    documents = {}
    for field in GENERATION_FILES:
        selected = (task.get('generation') or {}).get(field)
        if selected is not None:
            raw = read(selected)
            documents[field] = c.decode(raw) if field in JSON_FILES else raw.decode('utf-8')
    if task.get('image_input') is not None:
        image_input = documents['image_input'] = c.decode(read(task['image_input']))
        external = image_input.get('external_request') or {}
        if external.get('file'):
            documents['external_request'] = c.decode(read(external['file']))
    return production_authoring_work.resolve_task_work(task, basis=basis,
        delivery=read(task['delivery']['path']).decode('utf-8'), documents=documents, read_source=read)


def snapshot(root: Path, task_path: str, *, captured: dict[str, bytes] | None = None,
             checked: dict | None = None) -> tuple[dict, dict, list[dict], dict[str, bytes]]:
    """Capture the task and everything it depends on as one immutable input.

    `captured` holds bytes already read in this compilation, by studio path,
    so each file is read once. `checked` holds results of the compiler's input
    checks (task contract, route reading, bounded views and scene material),
    which are reused instead of being computed again.
    """
    from production_compiler import GENERATION_FILES, dependency_space
    captured = {} if captured is None else captured
    checked = checked or {}
    def read(base: Path, path: str) -> bytes:
        if Path(base) == root and path in captured:
            return captured[path]
        raw = store.stable_bytes(base, path)
        if Path(base) == root:
            captured[path] = raw
        return raw
    task_bytes = read(root, task_path)
    task = c.decode(task_bytes)
    route = checked['task-contract'] if 'task-contract' in checked else validate_task(task)
    dependencies: dict[tuple[str, str], dict] = {}
    blobs: dict[str, bytes] = {}
    def record(space: str, path: str, raw: bytes) -> None:
        if space == 'studio':
            space = dependency_space(path)
        key = c.digest(raw)
        from sheet_artifacts import dependency
        dependencies[(space, path)] = dependency(space, path, raw)
        blobs[key] = raw
    def add(base: Path, path: str, space: str = 'studio') -> bytes:
        raw = read(base, path)
        record(space, path, raw)
        return raw
    add(root, task_path, 'task-source')
    import route_reading
    reading = c.decode(add(root, task['route_reading']))
    if 'route-reading' not in checked:
        route_reading.require_task_reading(reading, studio=root, task=task,
                                          read_input=lambda path: add(root, path))
    source_hashes = {}
    for source in task['sources']:
        selected = add(root, source['path'])
        original = source.get('origin')
        if original is not None:
            raw = add(root, original['path'])
            if c.digest(raw) != original['sha256']:
                raise ValueError('task source original differs from its acquired bytes: ' + original['path'])
            import authoring_work
            acquired = authoring_work.acquire_source(raw, format='json')
            values = [authoring_work.source_value(acquired, item['pointer'])
                      for item in source['applications']]
            projected = values[0] if len(values) == 1 else values
            if c.encoded(c.decode(selected)) != c.encoded(projected):
                raise ValueError('task source content differs from its selected original values: ' + source['path'])
            source_hashes[source['id']] = c.digest(raw)
        else:
            source_hashes[source['id']] = c.digest(selected)
    for source in (task.get('authored_basis') or {}).get('sources', []):
        item = source['file']
        raw = add(root, item['path'])
        if c.digest(raw) != item['sha256'] or len(raw) != item['size']:
            raise ValueError('authored original source differs from its exported bytes: ' + item['path'])
    for source in task.get('upload_sources', []):
        add(root, source['file'])
    plan.validate_variation_bindings(task, source_hashes)
    delivery = add(root, task['delivery']['path']).decode('utf-8')
    c.text(delivery, 'delivery')
    if task.get('work_basis') is not None:
        add(root, task['work_basis'])
    if 'authoring-work' not in checked:
        check_authoring_work(task, read=lambda path: add(root, path))
    held_authority = store.read_authority(root, task['task_id'], required=False)
    authority = mutable(held_authority.document) if held_authority is not None else None
    if held_authority is not None:
        for item in store.captured_authority_inputs(held_authority):
            raw, key = item['raw'], item['sha256']
            dependencies[('evidence',item['path'])] = {'space':'evidence','path':item['path'],'sha256':key,'size':len(raw)}
            blobs[key] = raw
    elif task.get('authority') is not None:
        authority = c.decode(add(root, task['authority'], 'evidence'))
        schema_check(authority, 'authority')
        from input_evidence import EvidenceAcquisition
        scope_reader = EvidenceAcquisition(root)
        authority = permissions.acquire(authority, task['task_id'], scope_reader)
        add(root, authority['evidence']['path'], 'evidence')
        # Pin the scope bytes the verifier read, not a second reading of the files.
        for path in sorted(scope_reader.read_paths):
            raw = scope_reader.bytes[path]
            key = c.digest(raw)
            dependencies[('evidence', path)] = {'space': 'evidence', 'path': path, 'sha256': key, 'size': len(raw)}
            blobs[key] = raw
    if authority is not None:
        known_criteria = {x['id'] for x in task['criteria']}
        from datetime import datetime, timezone
        instant = datetime.now(timezone.utc)
        for grant in authority['grants']:
            if not permissions.grant_current(grant, instant):
                continue
            if (grant.get('criteria_basis') or {}).get('production_id', task['production_id']) != task['production_id']:
                continue
            if set(grant['protected_criteria']) - known_criteria:
                baseline = store.latest_run(root, task['task_id'], production_id=task['production_id'])
                from production_criteria_authority import update_action
                action = update_action(root, baseline) if baseline is not None and held_authority is not None else None
                raise ProductionError('INPUT_CONSISTENCY_ERROR',
                    'A current grant protects a criterion removed from this task.', phase='criteria',
                    file=task_path, pointer='$.criteria', grant=grant['id'],
                    undeclared_criteria=sorted(set(grant['protected_criteria']) - known_criteria),
                    **({'repair_action': action} if action is not None else {}),
                    required_action='If the actual commission changes this protected requirement, use '
                        'draft-authority-update --phase criteria with the saved baseline --run and '
                        '--criteria-file naming these current choices or task. Select the actual instruction '
                        'evidence, import the reselection, then check this same task again. Otherwise restore '
                        'the required criterion. An initial task needs a matching explicit authority declaration.')
    generation = task.get('generation')
    if generation is not None:
        for field in GENERATION_FILES:
            if generation.get(field) is not None:
                add(root,generation[field])
    if generation is not None and generation.get('mask_binding') is not None:
        if 'scene-mask-binding' in checked:
            mask_inputs = checked['scene-mask-binding']['inputs']
        else:
            import scene_mask_planner
            binding = c.decode(add(root, generation['mask_binding']))
            mask_inputs = scene_mask_planner.check_task(root, task, binding, read=lambda path: add(root, path))['inputs']
        for path, raw in mask_inputs.items():
            record('studio', path, raw)
    def bounded(name: str, function):
        # The compiler's check already read these files; record exactly what it read.
        if name in checked:
            value, reads = checked[name]
            for (space, path), raw in reads.items():
                record(space, path, raw)
            return value
        return function(root, task, add)
    views = bounded('world-views', world_views)
    moments = bounded('moment-views', moment_views)
    materials = bounded('scene-materials', authoring_materials)
    import image_input
    import semantic_edit_plan
    inputs = bounded('image-input', image_input.task_binding)
    semantic_edit = bounded('semantic-edit', lambda base, value, add:
        semantic_edit_plan.task_binding(base, value, add, inputs=inputs))
    if task['execution'] == 'external':
        bounded('external-image-contract', lambda base, value, add:
            image_input.external_documents(base, value, add, inputs=inputs))
    # Keep installation pins as one immutable evidence object. Ordinary saved
    # operations verify its bytes without repeatedly decoding the whole list;
    # navigation decodes it through the RunView's evidence owner when needed.
    # Source bytes themselves stay in the installation.
    # Each selected knowledge record owns its section bodies. Pin the route
    # owner's acquired record once, without reading generated Markdown or
    # acquiring that source again.
    knowledge = {record['path']: {'space': 'skill', **record}
                 for record in route['document_records'].values()}
    skill_files, acquired = _read_implementation_index()
    implementation = []
    for path in sorted(set(skill_files) | set(knowledge)):
        if path in knowledge:
            implementation.append(knowledge[path])
            continue
        key, size = acquired[path] if path in acquired else c.file_digest(ROOT, path)
        implementation.append({'space': 'skill', 'path': path, 'sha256': key, 'size': size})
    implementation_bytes = c.encoded(implementation)
    implementation_key = c.digest(implementation_bytes)
    blobs[implementation_key] = implementation_bytes
    consumer = {'route': task['route'],
                'instructions': delivery, 'criteria': task['criteria'],
                'direction': plan.consumer(task['direction']),
                'world_views': views, 'moment_views': moments, 'authoring_materials': materials}
    if inputs is not None:
        consumer['image_input'] = inputs
    if semantic_edit is not None:
        consumer['semantic_edit'] = semantic_edit
    prepared = {'task_path': task_path, 'task': task, 'authority': authority,
                'route_reading': reading, 'route_reading_sha256': c.content_id(reading),
                'implementation': {'sha256': implementation_key, 'size': len(implementation_bytes)},
                'dependencies': sorted(dependencies.values(), key=lambda x: (x['space'], x['path'])),
                'consumer_sha256': c.content_id(consumer)}
    return prepared, consumer, prepared['dependencies'] + implementation, blobs


def production_identifier(value: Any) -> str:
    """The series a preparation belongs to, which decides the run its protected criteria are compared with."""
    try:
        identifier = uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        identifier = None
    if identifier is None or identifier.version != 7 or str(identifier) != value:
        raise ValueError('production_id must be a UUIDv7: copy the one '
                         '`python scripts/production_workflow.py new-production-id` prints, '
                         'or keep the id of the series this task continues')
    return value


def criteria_predecessor(root: Path, predecessor: str | None, task: dict) -> str | None:
    """Find this series at its immutable registration boundary, not by scanning other runs."""
    if predecessor is None:
        return None
    selected = store.latest_run(root, task['task_id'], production_id=task['production_id'], through=predecessor)
    if selected is not None:
        try:
            _, older, _, _ = read_run(root, selected)
        except (ValueError, OSError) as exc:
            raise ProductionError('PREDECESSOR_UNAVAILABLE',
                'The required prior run in this production series is unavailable.', phase='criteria',
                run=selected, cause=str(exc), required_action='Repair this required run; do not skip its protected criteria.') from exc
        if (older['task']['task_id'], older['task']['production_id']) != (task['task_id'], task['production_id']):
            raise ValueError('criteria predecessor differs from its registered ownership')
    return selected


def protected_criteria_comparison(root: Path, prepared: dict, *, revised: dict | None = None) -> dict:
    """Describe the exact comparison used by the protected-criteria guard."""
    if revised is not None:
        older, newer = prepared['task'], revised
        if older['production_id'] != newer['production_id']:
            raise ValueError('a revision preserves its production_id')
        comparison_run = prepared['run']
    else:
        expected = criteria_predecessor(root, prepared['predecessor'], prepared['task'])
        if expected != prepared['criteria_predecessor']:
            raise ValueError('criteria predecessor differs from the production series')
        comparison_run = expected
        older = read_run(root, expected)[1]['task'] if expected is not None else None
        newer = prepared['task']
    before = {item['id']: item for item in older['criteria']} if older is not None else {}
    after = {item['id']: item for item in newer['criteria']}
    return {'run': prepared['run'], 'production_id': newer['production_id'],
            'comparison_run': comparison_run, 'comparison': 'revision' if revised is not None else 'production-predecessor',
            'changes': [{'id': key, 'before': mutable(before.get(key)), 'after': mutable(after.get(key))}
                        for key in sorted(before.keys() | after.keys())
                        if older is not None and before.get(key) != after.get(key)]}


def protected_criteria_guidance(root: Path, prepared: dict, authority: store.CurrentAuthority | None, *,
                                comparison: dict | None = None) -> dict:
    """Expose authored invariants and their public authority owner without choosing any."""
    compared = comparison if comparison is not None else protected_criteria_comparison(root, prepared)
    snapshot = store.authority_snapshot(root, prepared['task']['task_id'], authority,
        source_path=prepared['task'].get('authority'), run=prepared['run'])
    return {**compared,
        'meaning': 'A direction grant requires each protected_criteria id to keep the same complete criterion '
                   'as comparison_run in this production_id. A revision compares against its parent run. '
                   'An added or removed protected id also differs; the first run has no earlier comparison. '
                   'A grant with criteria_basis instead requires its exact reselected criterion objects for '
                   'the named production; that current authority basis remains protected from its first use.',
        'authoring': 'Choose only the invariants required by the actual instruction in the authority grant. '
                     'When an actual instruction authorizes changing a criterion, record the corresponding '
                     'authority through the update action and select that grant. The script does not infer '
                     'permission from the instruction or change any protected ids. Keep the intended hard '
                     'criteria in task.criteria: they remain required review checks independently of this list.',
        'repair_owner': {'kind': 'current-authority', 'task_id': prepared['task']['task_id'],
                         'event_sha256': snapshot['event_sha256'], 'file': snapshot['source_path'],
                         'field': 'grants[].protected_criteria'},
        'repair_action': snapshot['update_action']}


def _protected_criteria_owners(authority: store.CurrentAuthority | None) -> dict:
    """Locate grant fields only in source bytes actually retained by current authority."""
    owners = {}
    for source in authority.evidence if authority is not None else []:
        if source['purpose'] != 'authority-source':
            continue
        document = c.decode(source['raw'])
        for index, item in enumerate(document.get('grants', [])):
            owners[item['id']] = {'file': source['path'], 'pointer': f'/grants/{index}/protected_criteria'}
        for index, item in enumerate(document.get('criteria_reselection', {}).get('replacements', [])):
            owners[item['grant']] = {'file': source['path'],
                'pointer': f'/criteria_reselection/replacements/{index}/protected_criteria'}
    return owners


def _protected_criteria_error(comparison: dict, grant: dict, owners: dict,
                              guidance: dict, *, task: dict | None = None,
                              operation: str | None = None) -> ProductionError | None:
    operation = operation or ('edit' if comparison['comparison'] == 'revision' else 'direction')
    if task is not None:
        from production_criteria_authority import comparison_for
        comparison = comparison_for(grant, comparison, task)
    if comparison.get('basis_production_mismatch'):
        return ProductionError('GRANT_SCOPE_EXCEEDED',
            'This grant\'s reselected criteria belong to another production.', phase='criteria',
            grant=grant['id'], expected=comparison['expected_production_id'], actual=comparison['production_id'],
            required_action='Select an applicable grant for this production, or obtain its explicit authority. '
                            'A protected-criteria reselection is scoped to its named production.')
    changed = [item for item in comparison['changes'] if item['id'] in grant['protected_criteria']]
    if not changed:
        return None
    owner = {**guidance['repair_owner'], 'grant': grant['id'], 'file': None, 'pointer': None}
    # The latest addition need not own an older grant. Never give a pointer to
    # an unrelated grant in that file; the current event still owns its terms.
    owner.update(owners.get(grant['id'], {}))
    return ProductionError('INPUT_CONSISTENCY_ERROR',
        ('The selected grant requires protected criteria that differ from its explicitly reselected baseline.'
         if comparison['comparison'] == 'authority-criteria-basis' else
         'The selected grant requires protected criteria that differ from the comparison run.'),
        phase='criteria', file=owner['file'], pointer=owner['pointer'],
        cause='protected-criteria-changed', run=comparison['run'],
        production_id=comparison['production_id'], comparison_run=comparison['comparison_run'],
        comparison=comparison['comparison'], operation=operation,
        grant=grant['id'], protected_criteria=list(grant['protected_criteria']), changes=changed,
        repair_owner=owner, repair_action=guidance['repair_action'],
        required_action=guidance['authoring'])


def authorization_requirements(root: Path, prepared: dict, authority: store.CurrentAuthority | None,
                               intents: list[dict], *, selections: list[dict] | None = None,
                               grant: str | None = None) -> dict:
    """Use the execution guard's series comparison when presenting grant coverage."""
    document = authority.document if authority is not None else None
    constraints = {}
    guidance = None
    if (any(intent['operation'] == 'direction' for intent in intents)
            or any(item.get('criteria_basis') is not None for item in (document or {}).get('grants', []))):
        comparison = protected_criteria_comparison(root, prepared)
        guidance = protected_criteria_guidance(root, prepared, authority, comparison=comparison)
        owners = _protected_criteria_owners(authority)
        for item in (document or {}).get('grants', []):
            if 'direction' not in item['operations'] and item.get('criteria_basis') is None:
                continue
            problem = _protected_criteria_error(comparison, item, owners, guidance, task=prepared['task'])
            if problem is not None:
                checked_operations = (set(item['operations']) if item.get('criteria_basis') is not None
                                      else {'direction'})
                for operation in checked_operations:
                    diagnostic = problem.diagnostic.as_dict()
                    diagnostic['operation'] = operation
                    constraints.setdefault(operation, {})[item['id']] = [diagnostic]
    result = permissions.grant_requirements(document, intents, selections=selections, grant=grant,
                                            constraints=constraints)
    if guidance is not None:
        result['protected_criteria'] = guidance
    return result


def validate_protected_criteria(root: Path, prepared: dict, grant: dict, *, revised: dict | None = None,
                                authority: store.CurrentAuthority | None = None,
                                operation: str | None = None) -> None:
    """Keep the same exact refusal, with the comparison and actual authority owner."""
    compared = protected_criteria_comparison(root, prepared, revised=revised)
    if grant.get('criteria_basis') is None and not any(
            item['id'] in grant['protected_criteria'] for item in compared['changes']):
        return
    held = authority if authority is not None else store.read_authority(root, prepared['task']['task_id'], required=False)
    guidance = protected_criteria_guidance(root, prepared, held, comparison=compared)
    error = _protected_criteria_error(compared, grant, _protected_criteria_owners(held), guidance,
                                      task=revised if revised is not None else prepared['task'], operation=operation)
    if error is not None:
        raise error


def _prepare(root: Path, task_path: str, *, parent: dict | None = None, identity: str | None = None) -> dict:
    """Compile one task and publish only its complete, verified result."""
    from production_compiler import prepare_task
    return _with_authored_save(root, prepare_task(c._root(root), task_path, parent=parent, identity=identity))


def _with_authored_save(root: Path, result: dict) -> dict:
    """Record the save of an authored revision and add it to its preparation result."""
    if read_run(root, result['run']).prepared['task']['execution'] == 'authored':
        from production_authored import record_save
        result.update(record_save(root, result['run']))
    return result


@read_context.operation
def prepare(root: Path, task: str | None = None, *, choices: str | None = None,
            identity: str | None = None) -> dict:
    """Compile the selected editing source and publish its exact verified input."""
    root = c._root(root)
    if (task is None) == (choices is None):
        raise ValueError('prepare selects exactly one task or editable choices file')
    if choices is None:
        return _prepare(root, task, identity=identity)
    from production_inputs import compile_choices, compilation_parent
    from production_compiler import publish_compilation
    compiled = compile_choices(root, choices, persist=True, identity=identity)
    if compiled.report.get('quantity_plan'):
        from candidate_preparation import prepare_partition
        return prepare_partition(root, choices, compiled.report['quantity_plan'], identity=compiled.identity,
            source_ref=compiled.report['authoring']['derived_from']['choices'])
    result = publish_compilation(root, compiled, parent=compilation_parent(root, compiled))
    if compiled.prepared['task']['execution'] == 'authored':
        from production_authored import record_save
        result.update(record_save(root, result['run']))
    return result


@read_context.operation
def save(root: Path, choices: str, *, draft: bool = False) -> dict:
    """Save one authored revision, retaining unfinished choices when requested."""
    from production_authored import save as save_revision
    return save_revision(c._root(root), choices, draft=draft)


@read_context.operation
def deliver(root: Path, run: str, receipt: str | None = None, *, destination: str | None = None) -> dict:
    """Deliver exact saved bytes locally, or record an actual external handoff."""
    from production_authored import deliver as record_delivery
    return record_delivery(c._root(root), run, receipt, destination=destination)


@read_context.operation
def review_authored(root: Path, run: str, review_file: str) -> dict:
    """Record the observed authored artifact against its independent criteria."""
    from production_authored import review as record_review
    return record_review(c._root(root), run, review_file)


def _validate_input_records(run: str, prepared: dict, consumer: dict) -> None:
    """Check the sealed input records used to interpret a run's formal events."""
    run_identifier(run)
    check = dict(prepared)
    expected = check.pop('envelope_sha256', None)
    if prepared.get('run') != run or c.content_id(check) != expected:
        raise ProductionError('INPUT_SNAPSHOT_CORRUPT', 'The run envelope differs from its digest or run.',
                              phase='integrity', run=run, file='prepared.json', expected=expected,
                              impact=store.RUN_EVIDENCE_IMPACT, required_action=store.RESTORE_EVIDENCE)
    if c.content_id(consumer) != prepared['consumer_sha256']:
        raise ProductionError('INPUT_SNAPSHOT_CORRUPT', 'The consumer snapshot differs from its digest.',
                              phase='integrity', run=run, file='consumer.json', expected=prepared['consumer_sha256'],
                              actual=c.content_id(consumer), impact=store.RUN_EVIDENCE_IMPACT, required_action=store.RESTORE_EVIDENCE)
    from production_compiler import input_digest
    if input_digest(prepared, consumer) != prepared['input_sha256']:
        raise ProductionError('INPUT_SNAPSHOT_CORRUPT', 'The creative input digest differs.', phase='integrity', run=run,
                              expected=prepared['input_sha256'], impact=store.RUN_EVIDENCE_IMPACT, required_action=store.RESTORE_EVIDENCE)


def _validate_publication_content(run: str, prepared: dict, consumer: dict, read_object,
                                  known: dict[str, int], *, root: Path | None = None) -> None:
    """Check decoded immutable inputs and every saved source dependency."""
    _validate_input_records(run, prepared, consumer)
    dependencies = list(prepared['dependencies'])
    if prepared.get('implementation') is not None:
        dependencies.append({'space': 'evidence', 'path': 'implementation pins', **prepared['implementation']})
    for dependency in dependencies:
        key = dependency['sha256']
        if known.get(key) == dependency['size']:
            continue
        try:
            raw = read_object(key)
        except (ValueError, OSError, KeyError) as exc:
            raise store.evidence_error('EVIDENCE_SNAPSHOT_MISSING', 'A stored source snapshot is unavailable or corrupt.',
                                       file=dependency['path'], run=run, expected=key, space=dependency['space'],
                                       artifact='objects/' + key) from exc
        if c.digest(raw) != key or len(raw) != dependency['size']:
            raise store.evidence_error('EVIDENCE_SNAPSHOT_CORRUPT', 'Source snapshot size or digest differs.',
                                       file=dependency['path'], run=run, expected=key, actual=c.digest(raw),
                                       space=dependency['space'], artifact='objects/' + key)
        known[key] = len(raw)
    from production_authored import validate_publication
    try:
        validate_publication(prepared, consumer, read_object)
    except (KeyError, TypeError):
        # A sealed historical task can lack a structure that the current
        # authored-content interpreter reads. Its manifest, registration,
        # envelope, input and source bytes have already been verified above.
        # Diagnose that source for new authoring; never migrate the saved run
        # or impose the current task schema on publications we can still read.
        if root is not None:
            from production_input_preflight import TASK_SCHEMA, require_shape
            require_shape(mutable(prepared['task']), schema_path=TASK_SCHEMA,
                file=prepared.get('task_path'), root=root, operation='read-saved-run', source_run=run)
        raise


def _validate_event_evidence(run: str, prepared: dict, rows, read_object,
                             known: dict[str, int]) -> None:
    """Check the event's input and referenced bytes at the owning read phase."""
    for row in rows:
        if row['input_sha256'] != prepared['input_sha256'] or row['event'] not in EVENTS:
            raise ProductionError('EVENT_CHAIN_CORRUPT', 'An event belongs to another input or has an undeclared kind.',
                                  phase='integrity', run=run, event=row['sha256'], kind=row['event'],
                                  sequence=row['sequence'], impact=store.RUN_EVIDENCE_IMPACT,
                                  required_action=lifecycle.RESTORE_COMMITTED_EVENT)
        if row['event'] == 'dispatch-claim':
            import service_auth
            try:
                authentication = row['data']['authentication']
                if authentication is not None:
                    service_auth.validate_selection(authentication)
            except (KeyError, ValueError, TypeError) as exc:
                raise ProductionError('EVENT_CHAIN_CORRUPT', 'The dispatch claim has an invalid authentication declaration.',
                                      phase='integrity', run=run, event=row['sha256'], kind=row['event'],
                                      sequence=row['sequence'], field='authentication', cause=str(exc),
                                      impact=store.RUN_EVIDENCE_IMPACT,
                                      required_action='Restore the complete committed dispatch claim.') from exc
        try:
            saved = [(item['path'], item['sha256'], item['size'])
                     for item in row['data'].get('files', []) + row['data'].get('evidence', [])]
        except (KeyError, TypeError) as exc:
            raise lifecycle.refused_event(run, row, exc) from exc
        for path, key, size in saved:
            if known.get(key) == size:
                continue
            try:
                raw = read_object(key)
            except (ValueError, OSError, KeyError) as exc:
                raise store.evidence_error('EVIDENCE_SNAPSHOT_MISSING', 'Event evidence cannot be read.',
                                           file=path, run=run, event=row['sha256'], expected=key,
                                           kind=row['event'], artifact='objects/' + key) from exc
            if c.digest(raw) != key or len(raw) != size:
                raise store.evidence_error('EVIDENCE_SNAPSHOT_CORRUPT', 'Event evidence size or digest differs.',
                                           file=path, run=run, event=row['sha256'], expected=key,
                                           actual=c.digest(raw), kind=row['event'], artifact='objects/' + key)
            known[key] = len(raw)


def _validate_selection_evidence(run: str, prepared: dict, rows, state, evidence, *, recorded: bool) -> None:
    for row in rows:
        if row['event'] == 'selection':
            # The same evidence rules govern proposed and recorded selections.
            # Only a committed row can require repair of saved history.
            try:
                chosen = row['data']['selection']
                reviewed = state.find('review', chosen['review'])
                _selection_basis_from(state, row, reviewed, recorded=recorded)
                if chosen['scope'] == 'studio-adoption':
                    result = _selection_adoption_evidence(run, row, state.rows, evidence, recorded=recorded)
                    state._selection_adoptions[row['sha256']] = freeze((row, result))
            except (ValueError, KeyError, TypeError) as exc:
                if isinstance(exc, ProductionError) or not recorded:
                    raise
                raise lifecycle.refused_event(run, row, exc) from exc


def _validate_run_history(run: str, prepared: dict, history, evidence,
                          known: dict[str, int]):
    """Check event meaning once after the storage boundary verifies its chain."""
    if isinstance(history, store.VerifiedHistory):
        if history.scope != run:
            raise ValueError('verified history belongs to another run')
        rows = history.rows
    else:
        rows = history
        store.validate_event_chain(rows, run)
    _validate_event_evidence(run, prepared, rows, evidence.read, known)
    state = lifecycle.completion_tail(rows, prepared, run, read_object=evidence.read)
    _validate_selection_evidence(run, prepared, rows, state, evidence, recorded=True)
    return state


def _validate_run_append(run: str, prepared: dict, state, row: dict, evidence,
                         known: dict[str, int]):
    """Validate one canonical event and derive its immutable successor before insertion."""
    _validate_event_evidence(run, prepared, [row], evidence.read, known)
    lifecycle.validate_transition(state, prepared, run, row['event'], row['data'], read_object=evidence.read)
    successor = state.successor(row)
    _validate_selection_evidence(run, prepared, [row], successor, evidence, recorded=False)
    return successor.seal()


def validate_run_content(run: str, prepared: dict, consumer: dict, rows: list[dict], read_object, *,
                         verified: dict[str, int] | None = None) -> None:
    """Verify a complete read-only export without trusting its event provenance.

    The registered store has a separate VerifiedHistory boundary. An ordinary
    list, including an imported export, always receives the full chain check.
    """
    known = {} if verified is None else verified
    from production_read_model import EvidenceReader
    evidence = EvidenceReader(read_object)
    store.validate_event_chain(rows, run)
    _validate_publication_content(run, prepared, consumer, evidence.read, known)
    _validate_run_history(run, prepared, store.VerifiedHistory(run, rows), evidence, known)


def read_run(root: Path, run: str, *, force: bool = False) -> RunView:
    """Share the immutable publication and indexed event history for this read.

    A public operation owns its publication and advances its event state across
    committed writes. New operations and forced audits acquire storage again.
    """
    return RunReader(root, partial(_validate_publication_content, root=root),
                     _validate_run_history, _validate_run_append).read(
        run_identifier(run), force=force)


def read_decisions(root: Path, run: str) -> DecisionRead:
    """Acquire formal candidate decisions without claiming a full run audit.

    Studio and sheet navigation consume this display-only value. Registered
    inputs, the event chain and all event evidence are checked in this read
    boundary. Execution, adoption, writing and explicit run status acquire a
    complete RunView independently; this value cannot be supplied in its place.
    """
    return DecisionReader(root, _validate_input_records, _validate_run_history, _candidate_decision).read(
        run_identifier(run))


def load_run(root: Path, run: str, *, force: bool = False) -> RunSnapshot:
    """Export independent editable documents from a verified read state.

    Internal projections use read_run and share immutable values. This boundary
    is for callers that need to author changes or deliver an editable export.
    A new operation or forced read checks the stored state again.
    """
    return read_run(root, run, force=force).snapshot()


def current_sha256(root: Path, dependency: dict, *, read=None, fresh: bool = False) -> str:
    """Hash one pinned dependency, with fresh acquisition at an effect boundary."""
    if read is not None:
        if fresh:
            raise ValueError('a fresh effect-boundary check cannot reuse an acquired read owner')
        source=read.dependency(dependency)
        raw=source.content
        if not dependency.get('selection_kind'):
            return source.sha256
    else:
        if dependency['space'] == 'skill':
            return c.file_digest(ROOT, dependency['path'], fresh=fresh)[0]
        raw=c.read(c.local(root,dependency['path']))
    if dependency.get('selection_kind'):
        from sheet_artifacts import selection_bytes
        projection = selection_bytes(dependency['path'], raw)
        if projection is None or projection[0] != dependency['selection_kind']:
            raise ValueError('invalid selection dependency')
        return c.digest(projection[1])
    return c.digest(raw)


@dataclass(frozen=True)
class CurrentRunRead:
    """The saved run and fixed runtime acquired at one execution boundary."""

    view: RunView
    runtime: runtime_snapshot.FixedRuntimeRead | None


# A prepared run sends its sealed request and reads its fixed runtime, so a
# later change of the installation or of the packs is reported and does not stop it.
INSTALLATION_NOTICE = ('No action is needed to send or continue this run: it keeps its sealed request. '
                       'Prepare the task again to compile it with the current installation.')
DRAFT_NOTICE = ('No action is needed to send or continue this run: it keeps its saved request and inputs. '
                'Prepare the current draft as a new run when you want to use those changes.')


def _notice(error: BaseException, *, phase: str, required_action: str) -> dict:
    from production_diagnostics import from_exception
    return {**from_exception(error, phase=phase), 'severity': 'warning', 'required_action': required_action}


def _fixed_runtime(root: Path, prepared: dict, *, force: bool = False,
                   previous_runtime: runtime_snapshot.FixedRuntimeRead | None = None):
    """Verify the saved runtime that the prepared request actually uses."""
    descriptor = prepared.get('runtime_snapshot')
    if descriptor is None:
        return None
    return runtime_snapshot.acquire_runtime(runtime_snapshot.path(root, descriptor), descriptor,
                                            force_verify=force, previous=previous_runtime)


def _current_draft_notices(root: Path, run: str, loaded: RunView,
                           fixed: runtime_snapshot.FixedRuntimeRead | None) -> list[dict]:
    """Observe current authoring locators for navigation, without changing a run.

    A prepared request owns its sources, reference media and runtime. Later
    draft edits, installation changes and Studio placements help the author
    choose what to prepare next; executing this saved request does not read
    them. Current imported submission authority has its own effect boundary.
    """
    import route_reading
    from live_source_read import LiveSourceRead
    prepared = loaded.prepared
    dependencies = [*prepared['dependencies'], *loaded.implementation_dependencies]
    sources=LiveSourceRead(root,ROOT,dependencies)
    notices=[]
    descriptor=prepared.get('runtime_snapshot')
    if fixed is not None:
        try:
            notices.extend(runtime_snapshot.current_notices(root,descriptor,fixed,run=run))
        except (ValueError,OSError) as exc:
            notices.append(_notice(exc,phase='runtime-freshness',
                required_action='No action is needed to send or continue this run. Repair the current pack state before the next preparation.'))
    if descriptor is None or fixed is not None:
        try:
            route_reading.require_route_reading(prepared['route_reading'],studio=root,
                routes={prepared['task']['route']},features=prepared['task']['features'],
                execution=prepared['task']['execution'],
                operation='author' if prepared['task']['execution'] == 'authored' else 'prepare',
                resource_reader=route_reading._live_resource_reader(settings=runtime_snapshot.settings_from(descriptor['settings']))
                    if descriptor is not None and prepared['route_reading']['resources'] else None,
                read_source=sources.skill_bytes)
        except (ValueError,OSError) as exc:
            # The reading was issued for this run's preparation. Changed
            # sources, or a record the current installation cannot verify,
            # leave the prepared request as it is.
            notices.append(_notice(exc,phase='freshness',
                required_action='No action is needed to send or continue this run. The reading issued for its preparation '
                                'no longer verifies against the current installation; read the current material before '
                                'the next preparation.'))
    implementation=[]
    for dependency in dependencies:
        if dependency['space'] == 'evidence': continue
        try: actual=current_sha256(root,dependency,read=sources)
        except (ValueError,OSError) as exc:
            actual,cause=None,exc
        else:
            if actual==dependency.get('selection_sha256', dependency['sha256']):
                continue
            cause=None
        if dependency['space'] == 'skill':
            # Changed installation files share one notice.
            implementation.append((dependency,actual,cause))
            continue
        error=freshness_error(dependency,actual,run=run)
        error.__cause__=cause
        notices.append(_notice(error,phase='source-freshness',required_action=DRAFT_NOTICE))
    if implementation:
        notices.append(_notice(implementation_error(implementation,run=run),phase='implementation',
                               required_action=INSTALLATION_NOTICE))
    from studio_reference import ReferenceReads, validate_source
    reference_reads = ReferenceReads()
    for source in prepared.get('studio_reference_sources', []):
        try:
            validate_source(source, read=reference_reads.studio(Path(source['studio_root'])))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            error=ProductionError('STUDIO_REFERENCE_CHANGED',
                'The current Studio reference placement differs from the saved reference or is unavailable.',
                phase='source-freshness', run=run,
                file=source.get('sheet') or 'characters/' + source['character'] + '/iterations.jsonl',
                expected=source['proof_sha256'], character=source['character'], slot=source['slot'],
                **({'artifact_id': source['artifact_id']} if source['kind'] == 'studio-artifact' else
                   {'iteration_id': source['iteration_id']}),
                cause=str(exc))
            notices.append(_notice(error,phase='source-freshness',
                required_action='No action is needed to send or continue this run: it keeps its saved reference media. '
                                'Select an eligible current reference when preparing a new request.'))
    return notices


def read_current(root: Path, run: str, *, force: bool = False,
                 previous_runtime: runtime_snapshot.FixedRuntimeRead | None = None) -> CurrentRunRead:
    """Acquire the saved request, its evidence and runtime for an effect boundary.

    Internal steps receive these values explicitly. A forced call verifies
    actual stored bytes again, including after a failed earlier acquisition.
    Later stages consume the operation's immutable fixed-runtime bytes directly.
    Current drafts and installation comparisons belong to navigation; current
    imported authority is checked separately before each external effect.
    """
    loaded=read_run(root,run,force=force)
    fixed=_fixed_runtime(root,loaded.prepared,force=force,previous_runtime=previous_runtime)
    return CurrentRunRead(loaded,fixed)


def assert_current(root: Path, run: str, *, force: bool = False,
                   previous_runtime: runtime_snapshot.FixedRuntimeRead | None = None) -> RunView:
    """The saved run after checking its publication, evidence and fixed runtime.

    `force` explicitly audits those stored bytes again, even inside a caller's
    operation. Ordinary effects retain the owner's bytes and check current
    authority and their unique execution claim separately.
    """
    # Event evidence is checked against owned snapshots by read_run, not its
    # deletable provenance locator. Current grants are checked separately.
    return read_current(root,run,force=force,previous_runtime=previous_runtime).view


def freshness(root: Path, run: str, *, loaded: RunView | None = None,
              previous_runtime: runtime_snapshot.FixedRuntimeRead | None = None) -> tuple[list[dict], list[dict]]:
    """Report saved-runtime failures and current-draft notices for navigation.

    The saved request remains executable when current authoring files,
    reference placements or the installation differ. Actual corruption of
    its fixed runtime is a failure; current authority is checked separately.
    """
    from production_diagnostics import from_exception
    loaded=loaded or read_run(root,run)
    failures=[]
    fixed=None
    try:
        fixed=_fixed_runtime(root,loaded[1],previous_runtime=previous_runtime)
    except (ValueError,OSError) as exc:
        failures.append(from_exception(exc,phase='freshness'))
    notices=_current_draft_notices(root,run,loaded,fixed)
    return failures,notices


def require_mutable(records: list[dict]) -> None:
    if any(row['event'] == 'completion' for row in records):
        raise ValueError('run is complete; prepare a new run for further work')


def append_record(loaded: RunView, event: str, data: dict) -> dict:
    """Stage an event through the explicit current writer observation."""
    if event not in EVENTS:
        raise ValueError('unknown production event')
    return loaded.append(event, data)


def find(records: list[dict], event: str, identifier: str | None = None) -> dict:
    if isinstance(records, lifecycle.EventHistory):
        return records.lifecycle.find(event, identifier)
    found = [row for row in records if row['event'] == event and (identifier is None or row['sha256'] == identifier)]
    if not found:
        if event == 'handoff':
            raise ProductionError('HANDOFF_REQUIRED', 'No recorded handoff gives this run its recipient.', phase='handoff',
                                  required_action='Record the handoff of the consumer to its recipient under an exact '
                                                  'direction authorization; execute records a dispatcher handoff itself.')
        raise ValueError('missing ' + event + ' evidence')
    return found[-1]


def file_record(root: Path, directory: Path, path: str, *, raw: bytes | None = None) -> dict:
    """Capture owned source bytes, acquiring storage only for an unowned input."""
    if raw is None:
        raw = store.stable_bytes(root, path)
    digest = c.object_store(directory, raw)
    scope = read_context.check_scope(root)
    if scope is not None:
        identity = str(Path(root).resolve())
        for key, held in scope.items():
            if (isinstance(key, tuple) and len(key) == 3 and key[1] == identity
                    and key[0] in {'verified-run', 'verified-publication'}
                    and held.directory == directory):
                held.evidence.retain_verified(digest, raw)
    return {'path': path, 'sha256': digest, 'size': len(raw)}


def run_task(root: Path, run: str) -> str | None:
    try:return store.registered_run(root,run)['task_id']
    except (ValueError,OSError):return None


def run_ids(root: Path) -> list[str]:
    return [row['run_id'] for row in store.runs(root)]



def current_authority(root: Path, prepared: dict) -> store.CurrentAuthority:
    """Acquire the current grant state independently of frozen run input."""
    return store.read_authority(root, prepared['task']['task_id'])


@read_context.operation
def authorization_context(root: Path, run: str, operation: str) -> tuple[RunView, store.CurrentAuthority]:
    loaded = read_run(root, run) if operation in {'edit', 'select', 'adopt'} else assert_current(root, run)
    return loaded, current_authority(root, loaded.prepared)


@read_context.operation
def authorize(root: Path, run: str, request_file: str) -> dict:
    raw = store.stable_bytes(root, request_file)
    return authorize_value(root, run, c.decode(raw), evidence_files=[request_file],
                           expected_source=(request_file, c.digest(raw)))


def require_open_task(rows: list[dict], run: str) -> None:
    """An abandoned work task starts no new production operation."""
    if any(row['event'] == 'abandoned' for row in rows):
        raise ProductionError('TASK_ABANDONED', 'The work task of this run was abandoned; its production decisions are closed.',
                              phase='authorization', run=run,
                              required_action='Open a new work task for new production. Recorded effects remain recoverable; '
                                              'the selected candidate may be adopted under a separate current adopt grant.')


def protected_criteria_record(prepared: dict, authority: dict, grant_id: str) -> dict:
    """The criteria a grant protects, by ID and by the digest of their current definitions."""
    grants = [g for g in authority['grants'] if g['id'] == grant_id]
    ids = sorted(grants[0]['protected_criteria']) if len(grants) == 1 else []
    criteria = {x['id']: x for x in prepared['task']['criteria']}
    return {'ids': ids, 'sha256': c.content_id([criteria.get(key) for key in ids])}


@read_context.operation
def authorize_value(root: Path, run: str, request: dict, *, evidence_files: list[str],
                    expected_source: tuple[str, str] | None = None) -> dict:
    """Store actual supplied decisions through the same API used by every CLI.

    Each evidence file is read once and stored with its locator, capture time
    and purpose. Approval evidence is kept by path and SHA-256, so a cited
    reading of a growing ledger stays valid after later appends.
    """
    with store.transaction(root):
        loaded, authority = authorization_context(root, run, request.get('operation'))
        return _authorize_value_from(root, loaded, authority, request,
                                     evidence_files=evidence_files, expected_source=expected_source)


def _authorize_value_from(root: Path, loaded: RunView, authority: store.CurrentAuthority,
                          request: dict, *, evidence_files: list[str],
                          expected_source: tuple[str, str] | None = None) -> dict:
    """Record supplied decisions from this transaction's acquired input values."""
    run = loaded.prepared['run']
    directory, prepared, consumer, rows = loaded
    grants = authority.document
    schema_check(request, 'authorization')
    files = [store.capture_evidence(root, directory, path, locator='whole', purpose='authorization-request', rows=rows)
             for path in evidence_files]
    if expected_source is not None and not any(item['path'] == expected_source[0] and item['sha256'] == expected_source[1] for item in files):
        raise ProductionError('SOURCE_CHANGED', 'Authorization source changed during capture.', phase='authorization',
                              file=expected_source[0], expected=expected_source[1],
                              actual=next((item['sha256'] for item in files if item['path'] == expected_source[0]), None),
                              required_action='Finish editing the decision file, then authorize the complete file again.')
    if prepared['task']['execution'] == 'dispatcher' and request['operation'] == 'submit':
        from production_request import check_authorization
        matches = [g for g in grants['grants'] if g['id'] == request['grant']]
        if len(matches) != 1:
            raise ProductionError('GRANT_REVOKED', 'Select one current grant.', phase='authorization', grant=request['grant'],
                                  required_action='Select a grant that the current authority declares.')
        _, witnesses = check_authorization(root, prepared, request, matches[0], authority=authority)
        held = {(item['path'], item['sha256']) for item in files}
        for item in witnesses:
            if (item['path'], item['sha256']) in held:
                continue
            held.add((item['path'], item['sha256']))
            files.append(store.capture_evidence(root, directory, item['path'], locator=item['locator'],
                                                purpose=item['purpose'], raw=item['raw'], rows=rows))
    elif (prepared['task']['execution'] == 'external' and prepared['task']['artifact'] == 'image'
            and request['operation'] == 'submit'):
        from production_request import check_external_authorization
        grant = permissions.check(grants, request)
        witnesses = check_external_authorization(consumer, request, grant, root=root, prepared=prepared,
                                                 authority=authority)
        for item in witnesses:
            files.append(store.capture_evidence(root, directory, item['path'], locator=item['locator'],
                                                purpose=item['purpose'], raw=item['raw'], rows=rows))
    elif request.get('request_decision') is not None:
        raise ValueError('only a model image submission carries a model request decision')
    if request['operation'] == 'select':
        selection = {**request['payload'], 'authorization': '0' * 64}
        schema_check(selection, 'selection')
        if selection['selector'] != request['actor']:
            raise ValueError('selector differs from the authorized actor')
        acceptance = selection['owner_acceptance']
        if acceptance is not None:
            for witness in _owner_acceptance_witnesses(root, prepared, authority, acceptance):
                files.append(store.capture_evidence(root, directory, witness['path'], locator=witness['locator'],
                    purpose='owner-acceptance', raw=witness['raw'], rows=rows))
    data = {'files': files, 'request': request,
            'authority': {'event': authority.event['sha256'], 'issuer': grants['issuer']},
            'protected_criteria': protected_criteria_record(prepared, grants, request['grant'])}
    for row in rows:
        if row['event'] == 'authorization' and row['data'] == data:
            return row
    lifecycle.require_operation(rows, prepared, run, request['operation'], request['targets'], request['payload'])
    grant = permissions.check(grants, request)
    if request['operation'] == 'direction' or grant.get('criteria_basis') is not None:
        validate_protected_criteria(root, prepared, grant, authority=authority, operation=request['operation'])
    return append_record(loaded, 'authorization', data)


def _permission(root: Path, prepared: dict, rows: list[dict], identifier: str,
                operation: str, targets: list[str], payload: dict, *,
                authority: store.CurrentAuthority | None = None, loaded: RunView | None = None) -> dict:
    authority = authority or current_authority(root, prepared)
    if authority.task_id != prepared['task']['task_id']:
        raise ValueError('current authority belongs to another work task')
    grants = authority.document
    row = find(rows, 'authorization', identifier)
    request = row['data']['request']
    compare_exact({'operation':operation,'targets':sorted(targets),'payload':payload},
                  {'operation':request['operation'],'targets':sorted(request['targets']),'payload':request['payload']},
                  intent={'operation': operation, 'targets': sorted(targets), 'run': prepared['run'], 'authorization': identifier})
    lifecycle.require_operation(rows, prepared, prepared['run'], operation, targets, payload)
    grant = permissions.check(grants, request)
    assessed_event = row['data']['authority']['event']
    if assessed_event != authority.event['sha256']:
        history = store.read_history(root, 'authority:' + authority.task_id)
        assessed = find(history.rows, 'authority-updated', assessed_event)['data']['authority']
        previous_conditions = {item['id']: item['text'] for item in assessed['stop_conditions']}
        current_conditions = {item['id']: item['text'] for item in grants['stop_conditions']}
        if c.encoded(previous_conditions) != c.encoded(current_conditions):
            if operation == 'adopt':
                # A retained adoption has its own authority reassessment,
                # preserving the original approval and one effect claim.
                # Let that owner name its repair before the generic refusal;
                # an approval without that basis still fails below.
                from production_adoption import require_approval_authority
                for claim in (item for item in rows if item['event'] == 'adoption-claim'):
                    token, reassessed = lifecycle.current_adoption_authorization(rows, claim)
                    if token != identifier:
                        continue
                    evidence = (loaded or read_run(root, prepared['run'])).evidence
                    approval = evidence.document(claim['data']['files'][0]['sha256'])
                    require_approval_authority(root, prepared, approval, request,
                        reassessed=reassessed, claim=claim['sha256'])
                    break
            raise ProductionError('AUTHORIZATION_MISMATCH',
                'The recorded authorization assessed different stop conditions from the current authority.',
                phase='authorization', run=prepared['run'], operation=operation, authorization=identifier,
                pointer='$.stop_assessments', expected=current_conditions, actual=previous_conditions,
                assessed_authority_event=assessed_event, current_authority_event=authority.event['sha256'],
                required_action='Reassess the current stop definitions from actual evidence. For an unclaimed '
                                'operation, use draft-execution and record new decisions for this run. An existing '
                                'claim retains its original authorizations: inspect status and settle that attempt '
                                'without another send before preparing a newly authorized run.')
    if operation == 'direction' or grant.get('criteria_basis') is not None:
        validate_protected_criteria(root, prepared, grant, authority=authority, operation=operation)
    if operation == 'submit' and prepared['task']['execution'] == 'dispatcher':
        from production_request import check_authorization
        read_object = (loaded or read_run(root, prepared['run'])).evidence.read
        recorded = [(item['path'], read_object(item['sha256'])) for item in row['data']['files']]
        check_authorization(root, prepared, request, grant, authority=authority, recorded=recorded,
                            authorization=identifier)
    elif (operation == 'submit' and prepared['task']['execution'] == 'external'
            and prepared['task']['artifact'] == 'image'):
        from production_request import check_external_authorization
        selected = loaded or read_run(root, prepared['run'])
        recorded = [(item['path'], selected.evidence.read(item['sha256'])) for item in row['data']['files']]
        check_external_authorization(selected.consumer, request, grant, root=root, prepared=prepared,
                                     authority=authority, recorded=recorded, authorization=identifier)
    elif operation == 'select' and request['payload']['owner_acceptance'] is not None:
        acceptance = request['payload']['owner_acceptance']
        if acceptance['principal'] != grants['issuer']:
            raise ValueError('owner acceptance does not name the current authority issuer')
        _require_owner_witness(acceptance, row, run=prepared['run'],
                               required_action=UNSAVED_SELECTION_WITNESS.format(run=prepared['run']))
    return request


@read_context.operation
def abandon_task(root: Path, task_id: str, *, actor: str, reason: str) -> list[dict]:
    """Record that a work task stops, as an `abandoned` event on each of its open runs.

    The event data is `{"actor": ..., "reason": ...}`. Claims and unknown
    outcomes remain recorded; recovery preserves every received result.
    A completed run keeps its completion. Returns the abandoned event of each run.
    """
    c.text(actor, 'abandoning actor')
    c.text(reason, 'abandon reason')
    data = {'actor': actor, 'reason': reason}
    recorded = []
    with store.transaction(root):
        for item in store.runs(root, task_id=task_id):
            loaded = read_run(root, item['run_id'])
            directory, prepared, _, rows = loaded
            if any(row['event'] == 'completion' for row in rows):
                continue
            prior = [row for row in rows if row['event'] == 'abandoned']
            recorded.append(prior[-1] if prior else append_record(loaded, 'abandoned', data))
    return recorded


@read_context.operation
def handoff_intent(root: Path, run: str, recipient: str, method: str) -> dict:
    return _handoff_intent_from(assert_current(root, run), recipient, method)


def _handoff_intent_from(loaded: RunView, recipient: str, method: str) -> dict:
    _, prepared, consumer, _ = loaded
    c.text(recipient, 'recipient')
    if method not in {'conversation', 'manual', 'dispatcher'}:
        raise ValueError('invalid handoff method')
    if (method == 'dispatcher') != (prepared['task']['execution'] == 'dispatcher'):
        raise ValueError('handoff method differs from the declared execution mode')
    if prepared['task']['execution'] == 'dispatcher':
        execution_plan = loaded.artifacts['execution-plan.json']
        compare_exact({key: execution_plan['handoff'][key] for key in ('recipient', 'method')},
                      {'recipient': recipient, 'method': method}, pointer='$.handoff')
    return {'operation': 'direction', 'targets': plan.direction_targets(prepared['task']),
            'payload': {'consumer_sha256': c.content_id(consumer), 'recipient': recipient, 'method': method}}


@read_context.operation
def handoff(root: Path, run: str, recipient: str, method: str, authorization: str, *,
            journal: Path | None = None) -> dict:
    """Record a handoff that has happened.

    A dispatcher receives the consumer when execute copies it into the dispatch
    journal, so a dispatcher handoff names that journal and is recorded by execute.
    """
    with store.transaction(root):
        loaded = assert_current(root, run)
        authority = current_authority(root, loaded.prepared)
        return _handoff_from(root, loaded, authority, recipient, method, authorization, journal=journal)


def _handoff_from(root: Path, loaded: RunView, authority: store.CurrentAuthority,
                  recipient: str, method: str, authorization: str, *, journal: Path | None = None) -> dict:
    """Record the performed handoff of the saved consumer under current authority."""
    directory, prepared, _, rows = loaded
    run = prepared['run']
    intent = _handoff_intent_from(loaded, recipient, method)
    if method == 'dispatcher':
        copied = None if journal is None else Path(journal) / 'consumer.json'
        expected = next(item for item in loaded.manifest['files'] if item['path'] == 'consumer.json')
        if copied is None or not copied.is_file() or c.digest(c.read(copied)) != expected['sha256']:
            raise ProductionError('HANDOFF_NOT_PERFORMED', 'The dispatcher has not received the consumer.',
                                  phase='handoff', run=run,
                                  required_action=f'Run python scripts/production_workflow.py execute --root ROOT --run {run}; '
                                                  'it records the dispatcher handoff when it hands the consumer over.')
    _permission(root, prepared, rows, authorization, **intent, authority=authority, loaded=loaded)
    data = {**intent['payload'], 'authorizations': [authorization]}
    prior = [r for r in rows if r['event'] == 'handoff']
    if prior and prior[0]['data'] != data:
        raise ValueError('run already has a different handoff')
    return lifecycle.commit_effect(root,run,'handoff',data,[authorization],effect='external-handoff')


@read_context.operation
def external_intent(root: Path, run: str, count: int) -> dict:
    return _external_intent_from(root, assert_current(root, run), count)


def _external_intent_from(root: Path, loaded: RunView, count: int) -> dict:
    _, prepared, consumer, rows = loaded
    if prepared['task']['execution'] != 'external':
        raise ValueError('task is not an external execution')
    hand = find(rows, 'handoff')
    if type(count) is not int or count < 1:
        raise ValueError('positive output count required')
    payload = {'consumer_sha256': c.content_id(consumer), 'recipient': hand['data']['recipient'], 'count': count}
    if consumer.get('image_input'):
        from image_input import validate_binding
        binding = consumer['image_input']
        validate_binding(binding)
        external = binding['external_request']
        if count != external['count']:
            raise ValueError('external claim count differs from the image input request')
        payload.update(image_input_sha256=binding['binding_sha256'], external_request_sha256=external['request_sha256'],
                       target=binding['model']['target'])
    return {'operation': 'submit', 'targets': ['delivery'], 'payload': payload}


@read_context.operation
def claim_external(root: Path, run: str, count: int, authorization: str) -> dict:
    """Commit the handoff-to-host boundary before the host invokes its tool.

    Returning a claim never proves the host obtained a result. Re-reading the
    same receipt is idempotent; it is not permission to invoke the tool twice.
    """
    with store.transaction(root):
        loaded = assert_current(root, run)
        if loaded.consumer.get('image_input'):
            from image_input import external_delivery
            external_delivery(loaded.consumer['image_input'], run_directory=loaded.directory,
                              read_object=loaded.evidence.read)
        authority = current_authority(root, loaded.prepared)
        return _claim_external_from(root, loaded, authority, count, authorization)


def _claim_external_from(root: Path, loaded: RunView, authority: store.CurrentAuthority,
                         count: int, authorization: str) -> dict:
    """Claim a host invocation of the saved request under current authority."""
    directory, prepared, _, rows = loaded
    run = prepared['run']
    intent = _external_intent_from(root, loaded, count)
    request = _permission(root, prepared, rows, authorization, **intent, authority=authority, loaded=loaded)
    data = {**intent['payload'], 'authorizations': [authorization]}
    previous = [r for r in rows if r['event'] == 'external-claim']
    if previous:
        if previous[0]['data'] != data:
            raise ProductionError('DISPATCH_ALREADY_CLAIMED',
                'An external tool call is already claimed; recover it, or prepare a new run for a new call.',
                phase='before-send', run=run,
                required_action='Recover that host call and receive its actual result; status --run names the command. '
                                'A new call needs a newly prepared run.')
        return previous[0]
    lifecycle._claim_execution_from(root, loaded, authority, authorization)
    claim = lifecycle.commit_effect(root, run, 'external-claim', data, [authorization], effect='external-handoff')
    lifecycle.begin_step(root, run, authorization, claim=claim['sha256'],
                         step='external-send', operation='send')
    return claim


@read_context.operation
def capture(root: Path, run: str, artifact: str, note: str, *, output_identity: dict | None = None) -> dict:
    c.text(note, 'candidate provenance')
    if output_identity is not None:
        c.encoded(output_identity)
        if not isinstance(output_identity, dict) or set(output_identity) != {'kind', 'value'}:
            raise ValueError('output identity must contain exactly kind and value')
        if output_identity['kind'] not in {'artifact-path', 'response-pointer', 'provider-id'}:
            raise ValueError('output identity kind must name an artifact path, response pointer or provider ID')
        if output_identity['kind'] == 'provider-id':
            value = output_identity['value']
            if not ((isinstance(value, str) and value.strip()) or type(value) is int):
                raise ValueError('provider output ID must be a nonempty string or integer')
        elif output_identity['kind'] == 'artifact-path':
            c.text(output_identity['value'], 'artifact output path')
        elif not isinstance(output_identity['value'], list):
            raise ValueError('response-pointer output identity must contain an array')
    loaded = read_run(root, run)
    raw = store.stable_bytes(root, artifact)
    item = {'path': artifact, 'sha256': c.object_store(loaded.directory, raw), 'size': len(raw)}
    measured = media.inspect(raw, loaded.prepared['task']['artifact'])
    with store.transaction(root):
        loaded = read_run(root, run)
        directory, prepared, _, rows = loaded
        execution = prepared['task']['execution']
        if execution != 'external':
            loaded = assert_current(root, run)
            directory, prepared, _, rows = loaded
        # Receiving an already delegated result must not re-authorize sending
        # or require mutable source files which were preserved at preparation.
        hand = find(rows, 'handoff')
        if execution == 'dispatcher':
            results = find(rows, 'dispatch-results')
            if artifact not in {f['path'] for f in results['data']['files']}:
                raise ValueError('artifact is not a fully acquired dispatch result')
        if execution == 'external':
            claim = find(rows, 'external-claim')
            previous = [row for row in rows if row['event'] == 'candidate']
            identity = output_identity or {'kind': 'artifact-path', 'value': artifact}
            same = [row for row in previous if row['data'].get('output_identity') == identity]
            if same:
                if not any(f['sha256'] == item['sha256'] for f in same[0]['data']['files']):
                    raise ValueError('the same external output identity was received with different image bytes')
                return same[0]
            states = lifecycle.derive(rows, prepared, run)
            if any(state['status'] == 'complete' for state in states.values()):
                raise ProductionError('SETTLEMENT_CONFLICT', 'The external result was finalized; a new output cannot alter that receipt.', phase='capture', run=run,
                    required_action='Inspect the recorded outputs with status --run; the finalized receipt keeps them. '
                                    'Another output belongs to a newly prepared run.')
        return append_record(loaded, 'candidate',
                             {'handoff': hand['sha256'], 'files': [item], 'media': measured, 'note': note,
                              **({'output_identity': output_identity or {'kind': 'artifact-path', 'value': artifact}}
                                 if execution == 'external' else {})})


@read_context.operation
def receive_external(root: Path, run: str, *, response_file: str, artifacts: list[str] | None = None,
                     image_pointers: list[list[str | int]] | None = None, final: bool, reason: str,
                     submission_file: str | None = None, request_pointer: list[str | int] | None = None,
                     model_identity_pointer: list[str | int] | None = None,
                     cost_pointer: list[str | int] | None = None,
                     provider_output_ids: list[str | int] | None = None,
                     returned_provider_output_ids: list[str | int] | None = None,
                     output_id_pointers: list[list[str | int]] | None = None,
                     acquired_output_id_pointers: list[list[str | int]] | None = None,
                     returned_outputs_pointer: list[str | int] | None = None,
                     output_seed_pointers: list[list[str | int]] | None = None) -> dict:
    """Receive actual host results; derive hashes, counts and the result receipt."""
    from production_external import receive_external as receive
    return receive(root, run, response_file=response_file, artifacts=artifacts, image_pointers=image_pointers,
                   final=final, reason=reason, submission_file=submission_file, request_pointer=request_pointer,
                   model_identity_pointer=model_identity_pointer, cost_pointer=cost_pointer,
                   provider_output_ids=provider_output_ids,
                   returned_provider_output_ids=returned_provider_output_ids,
                   output_id_pointers=output_id_pointers,
                   acquired_output_id_pointers=acquired_output_id_pointers,
                   returned_outputs_pointer=returned_outputs_pointer,
                   output_seed_pointers=output_seed_pointers)


def _review_delivered_reference_evidence(directory: Path, run: str, package: dict | None,
                                        read_object, binding: dict | None = None) -> list[dict]:
    """Expose saved delivery carriers without reopening their original sources."""
    external = binding.get('external_request') if binding is not None else None
    prefix = 'production/runs/' + run + '/'
    if external is not None:
        prepared = binding.get('prepared_reference_set')
        origin = prefix + 'consumer.json#/image_input/prepared_reference_set'
    else:
        if package is None:
            return []
        prepared = package.get('prepared_reference_set')
        origin = prefix + 'package.json#/prepared_reference_set'
    if prepared is None:
        return []
    from reference_delivery import bindings
    scopes = bindings(prepared['transport_mode'], prepared['selected_references'], prepared['single_board'])
    if not scopes:
        return []
    paths = {}
    if external is not None:
        for reference, scope, field in zip(prepared['selected_references'], scopes,
                                            external['reference_fields'], strict=True):
            carrier = prepared['single_board'] if prepared['transport_mode'] == 'single-board' else reference['transport']
            number = scope['attachment_number']
            if number not in paths:
                read_object(carrier['sha256'])
                paths[number] = prefix + 'objects/' + carrier['sha256']
            scope['request_field'] = list(field['field'])
    else:
        from generation_references import host_reference_transports
        for number, carrier in enumerate(host_reference_transports(prepared, package_root=directory), 1):
            relative = Path(carrier['resolved_path']).resolve().relative_to(directory.resolve()).as_posix()
            if c.digest(c.read(c.local(directory, relative))) != carrier['sha256']:
                raise ValueError('prepared review carrier checksum mismatch')
            paths[number] = prefix + relative
    evidence = []
    for index, (reference, scope) in enumerate(zip(prepared['selected_references'], scopes, strict=True)):
        provenance = origin + '/selected_references/' + str(index)
        evidence.append({'id': 'delivered-reference:' + str(index + 1),
            'path': paths[scope['attachment_number']], 'kind': 'image',
            'relation': 'Compare this prepared delivery carrier using its source assignment: '
                        + json.dumps({'delivery': scope, 'source': reference['source'],
                                      'derivation': reference['transport']['derivation']},
                                     ensure_ascii=False, sort_keys=True),
            'limitations': ['This item preserves prepared delivery pixels, which may be a crop, rasterization or board. '
                            'Original source and transform: ' + provenance + '. '
                            'Use recorded submission evidence to establish the actual host call.']})
    return evidence


def _review_identity_evidence(run: str, prepared: dict, read_object) -> list[dict]:
    """Keep original identity owners available independently of their rendition."""
    evidence = []
    prefix = 'production/runs/' + run + '/objects/'
    for source in prepared.get('identity_coverage', {}).get('sources', []):
        raw = read_object(source['sha256'])
        kind = source['format'] if source['format'] in media.KINDS else 'binary'
        if kind in {'text', 'binary'}:
            try:
                media.inspect(raw, 'image')
            except ValueError:
                pass
            else:
                kind = 'image'
        scope = {key: source[key] for key in
                 ('id', 'path', 'source_pointer', 'subject_ids', 'selectors')}
        if 'authority' in source:
            scope['authority'] = source['authority']
        evidence.append({'id': 'identity-source:' + source['id'],
            'path': prefix + source['sha256'],
            'kind': kind,
            'relation': 'Compare the original identity source in its authored scope: '
                        + json.dumps(scope, ensure_ascii=False, sort_keys=True),
            'limitations': ['The saved original defines the comparison basis. Its selected scene treatments '
                            'and actual-input carriers are recorded in identity_coverage; neither establishes '
                            'what the candidate visibly preserves.']})
    return evidence


def _review_authoring_basis(prepared: dict, read_object) -> tuple[dict, bytes] | None:
    """Expose the acquired catalog separately from its selected applications."""
    path = prepared['task'].get('work_basis')
    if path is None:
        return None
    dependency = next(item for item in prepared['dependencies']
                      if item['space'] != 'skill' and item['path'] == path)
    raw = read_object(dependency['sha256'])
    evidence = {'id': 'authoring-work',
        'path': 'production/runs/' + prepared['run'] + '/objects/' + dependency['sha256'],
        'kind': 'json',
        'relation': 'Current request, selected applications and complete acquired source catalog. '
                    'The applications select the current scope. Other catalog material is retained context.',
        'limitations': []}
    return evidence, raw


def _review_task_sources(run: str, prepared: dict, read_object) -> list[dict]:
    """Expose the retained commission and task sources independently of chosen means."""
    by_path = {row['path']: row for row in prepared['dependencies'] if row['space'] != 'skill'}
    originals = {row['source']['id']: row for row in
                 (prepared['task'].get('authored_basis') or {}).get('sources', [])}
    context = _review_authoring_basis(prepared, read_object)
    evidence = [context[0]] if context is not None else []

    def add(ident, source, item, relation):
        raw = read_object(item['sha256'])
        try:
            raw.decode('utf-8')
            kind = 'text'
        except UnicodeError:
            try:
                media.inspect(raw, 'image')
                kind = 'image'
            except ValueError:
                kind = 'binary'
        evidence.append({'id': ident,
            'path': 'production/runs/' + run + '/objects/' + item['sha256'], 'kind': kind,
            'relation': relation + json.dumps(
                {key: source[key] for key in ('id', 'role', 'locator', 'reason')},
                ensure_ascii=False, sort_keys=True), 'limitations': []})

    for source in prepared['task'].get('sources', []):
        if source.get('identity') or source['disposition'] != 'applied':
            continue
        item = by_path[source['path']]
        if source.get('origin') is not None:
            add('task-source:' + source['id'], source, item,
                'Applied source selection in the current work: ')
            add('source-origin:' + source['id'], source, by_path[source['origin']['path']],
                'Complete retained original for task-source:' + source['id'] +
                '. The selected content is the applied scope; other original material supplies context. Selection: ')
            continue
        original = originals.get(source['id'])
        if original is not None:
            add('task-source:' + source['id'], original['source'], original['file'],
                'Original selected task source in its recorded scope: ')
            if item['sha256'] != original['file']['sha256']:
                add('task-adaptation:' + source['id'], source, item,
                    'Authored adaptation; compare with task-source:' + source['id'] + '. Current scope: ')
        else:
            add('task-source:' + source['id'], source, item,
                'Applied task source in its recorded scope: ')
    return evidence


def _review_reference_evidence(directory: Path, run: str, consumer: dict, prepared: dict, *,
                               artifacts: dict, read_object) -> list[dict]:
    """Make original identity and prepared image references available at saved bytes."""
    evidence = _review_task_sources(run, prepared, read_object) + _review_identity_evidence(run, prepared, read_object)
    package = artifacts.get('package.json')
    binding = consumer.get('image_input')
    if binding is None:
        return evidence + _review_delivered_reference_evidence(directory, run, package, read_object)
    from image_input import request_context
    prefix = 'production/runs/' + run + '/'
    for index, reference in enumerate(request_context(binding)['references']):
        read_object(reference['sha256'])
        scope = {'role': reference['role'], 'use_for': reference['use_for'],
                 'do_not_transfer': reference['do_not_transfer'],
                 'subject_uses': reference.get('subject_uses', [])}
        if 'subject_id' in reference:
            scope['subject_id'] = reference['subject_id']
        if binding['external_request'] is not None:
            carrier = prefix + 'consumer.json#/image_input/external_request/reference_fields/' + str(index)
            if binding.get('prepared_reference_set') is not None:
                carrier += '; prepared media: ' + prefix + 'consumer.json#/image_input/prepared_reference_set'
        else:
            carrier = prefix + 'package.json#/prepared_reference_set'
        evidence.append({'id': 'input-reference:' + reference['id'],
            'path': prefix + 'objects/' + reference['sha256'],
            'kind': 'image',
            'relation': 'Compare this prepared source within its assigned scope: '
                        + json.dumps(scope, ensure_ascii=False, sort_keys=True),
            'limitations': ['This item preserves source pixels. Compare delivered media and its assignment at ' + carrier + '.']})
    evidence.extend(_review_delivered_reference_evidence(directory, run, package, read_object, binding))
    return evidence


def _review_criterion(task: dict, criterion: dict, craft_questions: list[str]) -> dict:
    """Expose the prepared criterion and its chosen means without authoring a verdict."""
    realizations = []
    for decision in task['direction']['decisions']:
        if criterion['id'] not in decision['criteria']:
            continue
        realizations.append({'decision': decision['id'], 'expression': decision['expression'],
            'instructions': decision['realization']['instructions'], 'basis': decision['basis'],
            'representation': decision.get('representation', {'role': 'visible'})})
    return {**criterion, 'realizations': realizations, 'craft_questions': craft_questions,
            'source_allowances': [allowance for allowance in task['direction']['source_allowances']
                                  if criterion['id'] in allowance['criteria']]}


def _request_checks(task: dict, work: bytes) -> dict:
    """Group hard image claims by applicable request evidence. Quote matches locate text only."""
    from production_authoring_work import applied_requests, request_source
    requests = applied_requests(c.decode(work))
    groups, unquoted = {}, []
    for criterion in task['criteria']:
        origin = criterion.get('origin') or {}
        if criterion['strength'] != 'hard' or origin.get('kind') != 'user-request':
            continue
        if 'quote' in origin:
            source = request_source(requests, origin)
            sources = [source] if source is not None else []
        else:
            sources = list(requests)
            unquoted.append(criterion['id'])
        for source in sources:
            groups.setdefault(source, []).append(criterion['id'])
    return {'requests': [
        {'evidence': 'task-source:' + ident, 'criteria': ids, 'preview': requests[ident][:512],
         'truncated': len(requests[ident]) > 512} for ident, ids in groups.items()],
        'unquoted': unquoted,
        'instruction': 'Compare hard claims with the whole instruction before submission and assessment. '
            'For an unquoted claim with several requests, choose the applicable original rather than the newest. '
            'A literal quote still needs its context. '
            'Correct an inferred detail at the criterion before retrying the picture. '
            'A failed request check must cite the candidate image and the chosen applicable request text.'}


@read_context.operation
def review_basis(root: Path, run: str, candidate: str | None = None) -> dict:
    """Read frozen assessment context separately from the reviewer's editable answers."""
    loaded = read_run(root, run)
    directory, prepared, consumer, rows = loaded
    if prepared['task']['execution'] == 'authored':
        if candidate is not None:
            raise ValueError('an authored review assesses its saved revision')
        from production_authored import review_basis as authored_basis
        return authored_basis(loaded)
    if candidate is not None:
        find(rows, 'candidate', candidate)
    from craft_consultation import review_questions
    questions = review_questions(root, prepared['task'], directory=directory, dependencies=prepared['dependencies'])
    task = prepared['task']
    result = {'purpose': task['direction']['purpose'], 'intended_effect': task['direction']['intended_effect'],
              'artifact': task['artifact'],
              **({'image_format': task['direction'].get('image_format', 'single-still')}
                 if task['artifact'] == 'image' else {}),
              'criteria': [_review_criterion(task, item, questions.get(item['id'], [])) for item in task['criteria']],
              'evidence': _review_reference_evidence(directory, run, consumer, prepared,
                  artifacts=loaded.artifacts, read_object=loaded.evidence.read)}
    if task['artifact'] == 'image':
        context = _review_authoring_basis(prepared, loaded.evidence.read)
        if context is not None:
            checks = _request_checks(task, context[1])
            if checks['requests']:
                result['request_check'] = checks
    if 'identity_coverage' in prepared:
        result['identity_coverage'] = prepared['identity_coverage']
        result['identity_instruction'] = (
            'Use applicable adopted identity definitions, conditions and relations from the frozen '
            'originals for every subject and scope they govern, including definitions carried into later '
            'requests. Assess their authored meaning, scope and importance, keeping necessary identity '
            'obligations strict. Compare each whole depicted subject with the frozen originals '
            'independently of the prompt and extracted criteria. Use the coverage map to trace each '
            'treatment into its actual text or reference carrier. Judge selected treatments by how they '
            'realize the source requirements; coherent alternatives can satisfy the same criterion. '
            'Record a pass when the candidate meets the criterion, and record shortfalls and uncertainty '
            'at their affected scope, including findings beyond the extracted criteria. Retain original '
            'definitions for not-exposed and not-applicable scopes, and describe the scene treatment and '
            'visibility limits. Place nonblocking uncertainty in observations, limitations or advisory '
            'checks, and offer useful optional repairs as proposals. Reserve review.unresolved for '
            'questions that need resolution or explicit acceptance to select the candidate against the '
            'required outcome. Resolve an authored unresolved binding at its owning source or scene '
            'choice, then prepare the revised input.')
    return result


@read_context.operation
def draft_review(root: Path, run: str, candidate: str | None = None) -> dict:
    _, prepared, _, rows = read_run(root, run)
    if prepared['task']['execution'] == 'authored':
        if candidate is not None:
            raise ValueError('an authored review assesses its saved revision')
        from production_authored import draft_review as authored_draft
        return authored_draft(prepared)
    if candidate is None:
        raise ValueError('a generated result review requires its candidate')
    find(rows, 'candidate', candidate)
    return {'input_sha256': prepared['input_sha256'], 'candidate': candidate, 'reviewer': '',
            'evidence': [], 'observations': [],
            'checks': [{'criterion': x['id'], 'verdict': 'not-assessed', 'observation_indices': [],
                        'reason': ''}
                       for x in prepared['task']['criteria']],
            'repairs': [], 'unresolved': [], 'conclusion': ''}


@read_context.operation
def review_authoring_guide(root: Path, run: str, candidate: str | None = None, *,
                           review_file: str | None = None, loaded: RunView | None = None,
                           basis: dict | None = None) -> dict:
    """Describe citations from the same retained evidence the review owner resolves.

    This is display metadata beside the unanswered form. It supplies identities
    and field shapes, never observations, interpretations or criterion verdicts.
    """
    from cli_invocation import python_argv
    from production_execution import _draft_action
    loaded = loaded or read_run(root, run)
    prepared, rows = loaded.prepared, loaded.rows
    authored = prepared['task']['execution'] == 'authored'
    if authored:
        if candidate is not None:
            raise ValueError('an authored review assesses its saved revision')
        from production_authored import _review_context
        subject, _, _, evidence = _review_context(prepared, loaded.evidence.read)
        artifact = prepared['authored_revision']['artifact']
        files = [{**mutable(artifact), 'path': str(loaded.directory / 'objects' / artifact['sha256'])}]
    else:
        if candidate is None:
            raise ValueError('a generated result review requires its candidate')
        subject = find(rows, 'candidate', candidate)
        files = [{**mutable(item), 'path': str(loaded.directory / 'objects' / item['sha256'])}
                 for item in subject['data']['files']]
        evidence = (basis['evidence'] if basis is not None else
            _review_reference_evidence(loaded.directory, run, loaded.consumer, prepared,
                artifacts=loaded.artifacts, read_object=loaded.evidence.read))
    measured = mutable(subject['data']['media'])
    automatic = [{'id': REVIEW_CANDIDATE_EVIDENCE, 'role': 'candidate',
        'candidate': subject['sha256'], 'kind': measured['kind'], 'media': measured,
        'files': files, 'relation': 'The exact saved artifact being reviewed.'}]
    if not authored and measured['kind'] == 'image':
        from artifact_review import candidate_image_action
        automatic[0]['image_export'] = candidate_image_action(root, run, candidate)
    automatic.extend({**mutable(item), 'role': 'comparison',
                      'path': str(c.local(root, item['path']))} for item in evidence)
    locator = ({'kind': 'time', 'stream': None, 'start_seconds': None, 'end_seconds': None}
               if measured['kind'] in {'video', 'audio'} else {'kind': 'whole'})
    reviews = [row for row in rows if row['event'] == 'authored-review'] if authored else [
        row for row in rows if row['event'] == 'review' and row['data']['candidate'] == candidate]
    if review_file is None:
        next_action = _draft_action(root, run, 'review', candidate=candidate,
            basis=reviews[-1]['sha256'] if reviews else None, prepared=prepared)
    else:
        command = 'review-authored' if authored else 'review'
        next_action = {'command': command,
            'argv': python_argv(ROOT / 'scripts/production_workflow.py', command, '--root', str(root),
                '--run', run, '--file', review_file), 'requires_author_input': True,
            'reason': 'Complete the saved review with your actual observations, judgments and limits, then record it.'}
    return {'document_path': 'references/runtime/production-review.md',
        'schema': 'schemas/authoring/production-review.schema.json',
        'observation_schema_pointer': '/properties/observations/items',
        'automatic_evidence': automatic,
        'observation_template': {'evidence': REVIEW_CANDIDATE_EVIDENCE, 'locator': locator,
            'observation': '', 'interpretation': '', 'limitations': []},
        'author_fills': ['reviewer', 'observations[].observation', 'observations[].interpretation',
            'observations[].limitations', 'checks[].verdict', 'checks[].observation_indices',
            'checks[].reason', 'conclusion'],
        'criterion_citations': [{'criterion': item['id'], 'required_medium': item['evidence'],
            'candidate_required_for_pass': bool(item.get('identity_review') or item.get('identity_bindings'))}
            for item in prepared['task']['criteria']],
        'instructions': [
            'Use an automatic_evidence id directly in observations[].evidence. The reserved id '
            'candidate identifies the selected output; candidate event hashes are a different field.',
            'The saved review.evidence array is for additional evidence only. Do not copy automatic '
            'entries into it. Another id for identical image bytes remains supplemental evidence and '
            'cannot replace a candidate observation.',
            'The observation_template is unanswered. Write what you actually observed, its interpretation '
            'and limits. To compare an original source, add an observation naming that comparison entry\'s id.',
            'checks[].observation_indices are zero-based positions in the complete observations array. '
            'A passing identity criterion must cite an actual candidate observation in its required medium.',
            'For a failed hard user-request image criterion, cite both the candidate image and the original '
            'request text. Find its comparison id in workspace --phase review under basis.request_check. '
            'Explain which required result is missing, separating your interpretation from the source.',
            'whole and description locators support text for text/JSON evidence and image for decoded '
            'images. An image-region uses normalized x, y, width and height. Motion or audio needs a time '
            'locator with an actual measured stream index and decimal-string start_seconds/end_seconds '
            'for the interval you inspected; whole-file labels do not establish motion or audio.'
        ], 'next_action': next_action}


def _unresolved_identity_criteria(prepared: dict) -> set[str]:
    """Use effective source coverage, including narrower authored treatments."""
    report = prepared.get('identity_coverage', {})
    criteria, subjects = set(), set()
    bindings = report.get('bindings', [])
    for source in report.get('sources', []):
        for terminal in source['terminals']:
            for coverage in terminal['coverage']:
                if coverage['treatment'] != 'unresolved':
                    continue
                subjects.add(coverage['subject_id'])
                criteria.update(bindings[index]['criterion'] for index in coverage['bindings'])
    criteria.update(row['criterion'] for row in report.get('whole_reviews', [])
                    if subjects.intersection(row['subject_ids']))
    return criteria


def validate_review(data: Any, prepared: dict, candidate: dict, raw: bytes,
                    evidence: dict[str, tuple[bytes, dict]] | None = None, *,
                    review_file: str | None = None) -> None:
    schema_check(data, 'review')
    if data['input_sha256'] != prepared['input_sha256'] or data['candidate'] != candidate['sha256']:
        raise ValueError('review belongs to another input or candidate')
    material = {REVIEW_CANDIDATE_EVIDENCE: (raw, candidate['data']['media']), **(evidence or {})}
    supported = []
    for observation in data['observations']:
        key = observation['evidence']
        if key not in material:
            raise ValueError('observation names missing evidence')
        contents, measured = material[key]
        supported.append(media.locator(observation['locator'], measured, contents))
    expected = {x['id']: x for x in prepared['task']['criteria']}
    unresolved_identity = _unresolved_identity_criteria(prepared)
    request_sources = None
    seen = set()
    for check_index, check in enumerate(data['checks']):
        if check['criterion'] in seen or check['criterion'] not in expected:
            raise ValueError('unknown or repeated review criterion')
        seen.add(check['criterion'])
        indices = check['observation_indices']
        if len(indices) != len(set(indices)) or any(type(i) is not int or not 0 <= i < len(supported) for i in indices):
            raise ValueError('review check must cite actual observation indices')
        if check['verdict'] in {'pass', 'fail', 'indeterminate'} and not indices:
            raise ValueError('a judged criterion must cite actual observations')
        requirement = expected[check['criterion']]['evidence']
        criterion = expected[check['criterion']]
        if (check['verdict'] == 'fail' and prepared['task']['artifact'] == 'image'
                and prepared['task']['execution'] != 'authored' and criterion['strength'] == 'hard'
                and (criterion.get('origin') or {}).get('kind') == 'user-request'):
            if request_sources is None:
                work = material.get('authoring-work')
                rows = _request_checks(prepared['task'], work[0])['requests'] if work else []
                request_sources = {}
                for row in rows:
                    for key in row['criteria']:
                        request_sources.setdefault(key, set()).add(row['evidence'])
            sources = request_sources.get(check['criterion'], set())
            citations = {(data['observations'][i]['evidence'], medium)
                         for i in indices for medium in supported[i]}
            if ((REVIEW_CANDIDATE_EVIDENCE, 'image') not in citations
                    or not any((source, 'text') in citations for source in sources)):
                raise ProductionError('INPUT_CONSISTENCY_ERROR',
                    'A failed hard image requirement needs the candidate and its actual request.',
                    phase='review', file=review_file, pointer=f'$.checks[{check_index}].observation_indices',
                    run=prepared['run'], criterion=check['criterion'], cause='missing-request-comparison',
                    expected={'image': REVIEW_CANDIDATE_EVIDENCE,
                              'text': next(iter(sources)) if len(sources) == 1 else sorted(sources)},
                    actual=[data['observations'][i]['evidence'] for i in indices],
                    guidance={'document_path': 'references/runtime/production-review.md#apply-the-prepared-review-basis'},
                    required_action='Read the applicable request in workspace --phase review and inspect the image. '
                        'When several requests are listed, choose the original that owns this criterion, not the newest. '
                        'If the requested outcome is missing, cite the candidate and that request in this check '
                        'using supports or their zero-based indices. Explain the discrepancy. '
                        'If a detail was inferred, correct its authority in the editable task before retrying. '
                        'Keep protected requirements until an authorized revision changes them.')
        if check['verdict'] == 'pass' and not any(requirement in supported[i] for i in indices):
            raise ValueError('evidence medium or range cannot support the claimed pass')
        if check['verdict'] == 'pass':
            if check['criterion'] in unresolved_identity:
                raise ValueError('an unresolved identity obligation cannot support a passing review criterion')
            if (criterion.get('identity_review') or criterion.get('identity_bindings')) and not any(
                    data['observations'][i]['evidence'] == REVIEW_CANDIDATE_EVIDENCE and requirement in supported[i]
                    for i in indices):
                raise ProductionError('INPUT_CONSISTENCY_ERROR',
                    'a passing identity review must cite the actual candidate in the required medium',
                    phase='review', file=review_file, pointer=f'$.checks[{check_index}].observation_indices',
                    run=prepared['run'], criterion=check['criterion'],
                    expected={'evidence': REVIEW_CANDIDATE_EVIDENCE, 'medium': requirement},
                    actual=[{'index': i, 'evidence': data['observations'][i]['evidence'],
                             'supported_media': sorted(supported[i])} for i in indices],
                    guidance={'document_path': 'references/runtime/production-review.md',
                              'schema': 'schemas/authoring/production-review.schema.json'},
                    required_action='Inspect workspace --phase review for this run and candidate. If an observation '
                        'was made on the exact saved candidate, cite it with observations[].evidence="candidate" '
                        'and include its zero-based index in this check. Keep comparisons under their own '
                        'evidence IDs. Reassess the verdict if the required candidate evidence was not observed.')
    # Omitted criteria remain unassessed. Selection separately requires a
    # supported pass or an explicit owner allowance for each assessed nonpass.
    decisions = {d['id'] for d in prepared['task']['direction']['decisions']}
    repairs = set()
    for repair in data['repairs']:
        if repair['id'] in repairs:
            raise ValueError('duplicate repair id')
        repairs.add(repair['id'])
        if set(repair['decisions']) - decisions:
            raise ValueError('repair names an unknown decision')
        if any(type(i) is not int or not 0 <= i < len(supported) for i in repair['observation_indices']):
            raise ValueError('repair must identify actual observations')
        plan.strings(repair['targets'], 'repair targets', nonempty=True)
    plan.strings(data['unresolved'], 'unresolved issues')
    if any(check['verdict'] == 'fail' for check in data['checks']) and not data['repairs'] and not data['unresolved']:
        raise ValueError('a failed review needs a concrete repair or unresolved issue')


@read_context.operation
def review(root: Path, run: str, review_file: str) -> dict:
    with store.transaction(root):
        loaded = read_run(root, run)
        directory, prepared, consumer, rows = loaded
        item = file_record(root, directory, review_file)
        data = loaded.evidence.document(item['sha256'])
        schema_check(data, 'review')
        candidate = find(rows, 'candidate', data['candidate'])
        data = {**data, 'evidence': _review_reference_evidence(directory, run, consumer, prepared,
            artifacts=loaded.artifacts, read_object=loaded.evidence.read) + data['evidence']}
        supplemental: dict[str, tuple[bytes, dict]] = {}
        records = []
        for spec in data['evidence']:
            if spec['id'] == REVIEW_CANDIDATE_EVIDENCE or spec['id'] in supplemental:
                raise ValueError('duplicate or reserved evidence id')
            evidence_file = file_record(root, directory, spec['path'])
            contents = loaded.evidence.read(evidence_file['sha256'])
            supplemental[spec['id']] = (contents, media.inspect(contents, spec['kind']))
            records.append(evidence_file)
        raw = loaded.evidence.read(candidate['data']['files'][0]['sha256'])
        recorded = {'candidate': candidate['sha256'], 'files': [item], 'evidence': records,
                    'media': {k: v[1] for k, v in supplemental.items()}, 'review': data}
        reviews = [r for r in rows if r['event'] == 'review' and r['data']['candidate'] == candidate['sha256']]
        latest = reviews[-1] if reviews else None
        # Submitting the latest review again records nothing new. Any other
        # submission, even one equal to an earlier review, becomes the latest; the
        # link to the review it follows keeps the two events distinct.
        if latest is not None and {k: v for k, v in latest['data'].items() if k != 'previous_review'} == recorded:
            row = latest
        else:
            validate_review(data, prepared, candidate, raw, supplemental, review_file=review_file)
            row = append_record(loaded, 'review',
                                {**recorded, 'previous_review': latest['sha256'] if latest else None})
    return _refresh_studio_projection(root, row, prepared=loaded.prepared)


def selection_requirements(prepared: dict, reviewed: dict) -> dict:
    """Derive remaining decisions without changing the recorded assessment."""
    data = reviewed['data']['review']
    hard = {item['id'] for item in prepared['task']['criteria'] if item['strength'] == 'hard'}
    checks = {item['criterion']: item['verdict'] for item in data['checks']}
    return {
        'unassessed_hard_criteria': sorted(key for key in hard if checks.get(key, 'not-assessed') == 'not-assessed'),
        'nonpassing_hard_criteria': sorted(key for key in hard if checks.get(key) in {'fail', 'indeterminate', 'not-applicable'}),
        'unresolved_indices': list(range(len(data['unresolved']))),
    }


def eligible(prepared: dict, reviewed: dict, owner_acceptance: dict | None = None) -> str:
    """Check the exact selection basis; an allowance never changes a verdict."""
    needed = selection_requirements(prepared, reviewed)
    if needed['unassessed_hard_criteria']:
        raise ProductionError('REVIEW_INCOMPLETE', 'Required criteria have not been assessed: ' +
                              ', '.join(needed['unassessed_hard_criteria']), phase='selection',
                              required_action='Observe and review each unassessed required criterion before selection.')
    accepted_criteria, accepted_issues = set(), set()
    if owner_acceptance is not None:
        # The formal selection schema owns the complete shape. This check also
        # serves callers deriving eligibility directly from an authored basis.
        acceptance_schema = c.load(ROOT / 'schemas/authoring/production-selection.schema.json')['$defs']['owner_acceptance']
        from state_protocol import validate_against_schema
        errors = validate_against_schema(owner_acceptance, acceptance_schema)
        if errors:
            raise ValueError('owner acceptance: ' + '; '.join(errors))
        accepted_criteria = set(owner_acceptance['criteria'])
        accepted_issues = set(owner_acceptance['unresolved_indices'])
        checks = {item['criterion']: item['verdict'] for item in reviewed['data']['review']['checks']}
        if any(checks.get(key) not in {'fail', 'indeterminate', 'not-applicable'} for key in accepted_criteria):
            raise ValueError('owner acceptance must name explicitly assessed nonpassing criteria')
        if accepted_issues - set(needed['unresolved_indices']):
            raise ValueError('owner acceptance names an unknown unresolved issue')
        if not accepted_criteria and not accepted_issues:
            raise ValueError('owner acceptance must identify an assessed exception or unresolved issue')
    missing = sorted(set(needed['nonpassing_hard_criteria']) - accepted_criteria)
    unresolved = sorted(set(needed['unresolved_indices']) - accepted_issues)
    if missing or unresolved:
        raise ProductionError('OWNER_ACCEPTANCE_REQUIRED',
                              'Selection needs explicit owner acceptance of the recorded exceptions.',
                              phase='selection', criteria=missing, unresolved_indices=unresolved,
                              required_action='Record the owner\'s explicit allowance for these reviewed exceptions, '
                                              'or continue the authorized work; do not rewrite their verdicts as passes.')
    return 'owner-allowance' if owner_acceptance is not None else 'review-pass'


def _owner_acceptance_witnesses(root: Path, prepared: dict, authority: store.CurrentAuthority,
                                acceptance: dict) -> list[dict]:
    """Capture an explicitly cited owner instruction; do not infer its meaning."""
    if authority.task_id != prepared['task']['task_id']:
        raise ValueError('current authority belongs to another work task')
    if acceptance['principal'] != authority.document['issuer']:
        raise ValueError('owner acceptance does not name the current authority issuer')
    from production_request import EvidenceWitnesses
    items = [(item['path'], item['raw']) for item in store.captured_authority_inputs(authority)]
    reader = EvidenceWitnesses(root, items, live=True, run=prepared['run'])
    ref = acceptance['evidence']
    raw = reader.basis(ref)
    return [{**ref, 'raw': raw}]


# A selection authorization that saved no reading of the owner instruction it cites, before it is used.
UNSAVED_SELECTION_WITNESS = (
    'A recorded authorization is not corrected in place. Authorize this selection again, which saves the cited owner '
    'instruction: draft an authorization with draft-authorization --run {run} --grant GRANT --intent INTENT --out '
    'AUTHORIZATION from the intent that selection-intent --run {run} --file FILE prints, record it with authorize '
    '--run {run} --file AUTHORIZATION, put the digest it prints in the authorization field of the selection file '
    'FILE, and run select --run {run} --file FILE.')
# A recorded selection whose saved evidence lacks a file that its verification reads.
UNSAVED_SELECTION_RECORD = (
    'A recorded selection is not corrected in place, and the selections of a run are checked whenever the run is '
    'read, so this run cannot be read. Its files stay in production/runs/{run}. Prepare a new run of the task with '
    'prepare to continue the work.')


def _require_owner_witness(acceptance: dict, authorization: dict, *, run: str, required_action: str) -> dict:
    """The authorizing event must retain the exact cited reading as evidence.

    `required_action` is the repair that fits the caller: a selection that
    is still to be recorded is authorized again, a recorded one is not.
    """
    ref = acceptance['evidence']
    matches = [item for item in authorization['data']['files']
               if item.get('purpose') == 'owner-acceptance'
               and all(item.get(key) == ref[key] for key in ('path', 'sha256', 'locator'))]
    if not matches:
        raise ProductionError('EVIDENCE_SNAPSHOT_MISSING',
            'The selection authorization holds no saved reading of the owner instruction that its owner_acceptance cites.',
            phase='selection', file=ref['path'], run=run, event=authorization['sha256'], expected=ref['sha256'],
            required_action=required_action)
    return matches[0]


def _selection_basis(prepared: dict, rows: list[dict], selection: dict, reviewed: dict, *, recorded: bool) -> str:
    """Validate an effect against its exact saved authorization and witness.

    The caller has checked the evidence bytes. Proposed selections can obtain
    a complete authorization; recorded selections retain their saved proof.
    """
    chosen = selection['data']['selection']
    schema_check(chosen, 'selection')
    if chosen['input_sha256'] != prepared['input_sha256'] or reviewed['sha256'] != chosen['review'] \
            or reviewed['data']['candidate'] != chosen['candidate']:
        raise ValueError('selection belongs to another input, candidate or review')
    authorization = find(rows, 'authorization', chosen['authorization'])
    request = authorization['data']['request']
    compare_exact(selection_intent(chosen), {key: request[key] for key in ('operation', 'targets', 'payload')},
                  phase='selection')
    if request['actor'] != chosen['selector']:
        raise ValueError('selector differs from the recorded authorized actor')
    if authorization['sequence'] >= selection['sequence'] or reviewed['sequence'] >= selection['sequence']:
        raise ValueError('selection must follow its recorded review and authorization')
    acceptance = chosen['owner_acceptance']
    if acceptance is not None:
        if acceptance['principal'] != authorization['data']['authority']['issuer']:
            raise ValueError('owner acceptance does not name the recorded authority issuer')
        _require_owner_witness(acceptance, authorization, run=prepared['run'],
                               required_action=(UNSAVED_SELECTION_RECORD if recorded else
                                                UNSAVED_SELECTION_WITNESS).format(run=prepared['run']))
    return eligible(prepared, reviewed, acceptance)


def _selection_basis_from(state, selection: dict, reviewed: dict, *, recorded: bool) -> str:
    """Share a checked selection's meaning with readers of its owned history.

    The exact immutable event and review, not a supplied digest alone, identify
    the assessment. New observations build their own assessments while replaying
    current history. Caller-owned exports receive the ordinary full check.
    """
    from owned_json import FrozenDict
    known = state._selection_bases.get(selection['sha256'])
    if known is not None and known[0] is selection and known[1] is reviewed:
        return known[2]
    authorization = state.find('authorization', selection['data']['selection']['authorization'])
    basis = _selection_basis(state.prepared, [authorization], selection, reviewed, recorded=recorded)
    if not state._sealed and isinstance(selection, FrozenDict) and isinstance(reviewed, FrozenDict):
        state._selection_bases[selection['sha256']] = (selection, reviewed, basis)
    return basis


def latest_review(rows: list[dict], candidate: str) -> dict:
    if isinstance(rows, lifecycle.EventHistory):
        row = rows.lifecycle.review(candidate)
        if row is None:
            raise ValueError('candidate has no recorded review')
        return row
    found = [r for r in rows if r['event'] == 'review' and r['data']['candidate'] == candidate]
    if not found:
        raise ValueError('candidate has no recorded review')
    return found[-1]


def review_evaluation(criteria: list[dict], review: dict | None) -> tuple[str, list[str]]:
    """Summarize actual criterion coverage without treating a review event as a verdict."""
    expected = {item['id'] for item in criteria}
    checks = review['checks'] if review is not None else []
    verdicts = {item['verdict'] for item in checks}
    assessed = {item['criterion'] for item in checks if item['verdict'] != 'not-assessed'}
    unassessed = sorted(expected - assessed)
    if not assessed:
        evaluation = 'unreviewed'
    elif 'fail' in verdicts:
        evaluation = 'nonconforming'
    elif 'indeterminate' in verdicts or review['unresolved']:
        evaluation = 'indeterminate'
    elif unassessed:
        evaluation = 'partially_reviewed'
    else:
        evaluation = 'conforming'
    return evaluation, unassessed


@read_context.operation
def candidate_state(root: Path, run: str, candidate: str, *, loaded: RunView | None = None) -> dict:
    """Project evaluation and disposition from the one official event stream.

    Capturing bytes is not an observation. Not selecting an image is not a
    statement about its quality. A Studio ledger cannot override this result.

    The latest review sets the evaluation. A review that assesses no criterion
    leaves the candidate `unreviewed`. Any `fail` makes it `nonconforming`. An
    authored `indeterminate` verdict or an unresolved issue makes it
    `indeterminate`. Criteria left unassessed make it `partially_reviewed`.
    Otherwise every criterion passed or does not apply, and it is `conforming`.
    A selection stops being current when a newer review of the candidate or a
    later selection of another candidate exists.
    """
    if loaded is None:
        return mutable(read_decisions(root, run).candidate(candidate))
    return _candidate_decision(run, loaded.prepared, loaded.lifecycle, candidate)


def _candidate_decision(run: str, prepared: dict, state, candidate: str) -> dict:
    """Project one decision from its acquired and checked immutable lifecycle."""
    state = lifecycle._indexed(state, prepared, run)
    chosen = state.find('candidate', candidate)
    latest = state.review(candidate)
    evaluation, unassessed = review_evaluation(
        prepared['task']['criteria'], latest['data']['review'] if latest else None)
    decision = state.decision(candidate)
    disposition_value = ('pending' if decision is None else 'selected' if decision['event'] == 'selection'
                         else decision['data']['disposition']['disposition'])
    decision_data = decision['data'].get('disposition', decision['data'].get('selection')) if decision else None
    diagnostics = []
    selection_basis = None
    owner_acceptance = None
    if disposition_value == 'selected':
        from production_diagnostics import from_exception
        owner_acceptance = decision_data['owner_acceptance']
        selection_basis = 'owner-allowance' if owner_acceptance is not None else 'review-pass'
        if latest is None or decision_data['review'] != latest['sha256']:
            diagnostics.append(from_exception(_selection_review_changed(run), phase='selection'))
        else:
            try:
                _selection_basis_from(state, decision, latest, recorded=True)
            except (ValueError, KeyError, TypeError) as exc:
                diagnostics.append(from_exception(exc, phase='selection'))
        if state.latest('selection')['sequence'] > decision['sequence']:
            diagnostics.append(from_exception(ProductionError(
                'SELECTION_REPLACED', 'A later selection of another candidate replaced this selection.',
                phase='selection', run=run,
                required_action='Read the current selection with production_workflow.py status --run ' + run + '.'),
                phase='selection'))
    return {'run': run, 'candidate': candidate, 'candidate_sha256': chosen['data']['files'][0]['sha256'],
            'evaluation': evaluation, 'disposition': disposition_value,
            'unassessed_criteria': unassessed, 'review': latest['sha256'] if latest else None,
            'decision': decision['sha256'] if decision else None, 'decision_detail': decision_data,
            'reviewed_at': latest['created_at'] if latest else None,
            'decided_at': decision['created_at'] if decision else None,
            'selection_basis': selection_basis, 'owner_acceptance': owner_acceptance,
            'selection_requirements': selection_requirements(prepared, latest) if latest else {
                'unassessed_hard_criteria': sorted(item['id'] for item in prepared['task']['criteria'] if item['strength'] == 'hard'),
                'nonpassing_hard_criteria': [], 'unresolved_indices': []},
            'selection_current': not diagnostics if disposition_value == 'selected' else None,
            'selection_diagnostics': diagnostics}


@read_context.operation
def draft_disposition(root: Path, run: str, candidate: str) -> dict:
    _, prepared, _, rows = read_run(root, run)
    find(rows, 'candidate', candidate)
    return {'input_sha256': prepared['input_sha256'], 'candidate': candidate,
            'disposition': 'not_selected', 'actor': '', 'reason': '', 'review': None}


@read_context.operation
def disposition_value(root: Path, run: str, data: dict, *, files: list[dict] | None = None) -> dict:
    """Record an explicit disposition; selection has its own gate.

    A disposition recorded after a selection withdraws its current use. A
    completed run can record nonselection of retained candidates without
    changing its historical completion or reopening pending work. The image a
    Studio accepted for its slot keeps its selection until the author accepts
    another image for the slot.
    """
    with store.transaction(root):
        loaded = read_run(root, run)
        row = _disposition_from(root, loaded, data, files=files)
    return _refresh_studio_projection(root, row, prepared=loaded.prepared)


def _disposition_from(root: Path, loaded: RunView, data: dict, *, files: list[dict] | None) -> dict:
    """Apply a disposition through the mutation's acquired run observation."""
    directory, prepared, _, rows = loaded
    run = prepared['run']
    schema_check(data, 'disposition')
    for name in ('actor', 'reason'):
        c.text(data[name], name)
    compare_exact({'input_sha256': prepared['input_sha256']},
                  {'input_sha256': data['input_sha256']}, phase='disposition')
    current_state = candidate_state(root, run, data['candidate'], loaded=loaded)
    accepted = _studio_accepted(root, prepared, run, data['candidate'])
    if accepted:
        raise ProductionError('SELECTED_CANDIDATE', 'The Studio holds this selected candidate as its accepted image.',
                              phase='disposition', run=run, iterations=accepted,
                              required_action='Accept another image for the slot before withdrawing this selection.')
    if data['review'] is not None:
        actual = latest_review(rows, data['candidate'])
        if data['review'] != actual['sha256']:
            raise ProductionError('REVIEW_MISMATCH', 'Disposition must cite the actual latest review.', phase='disposition', run=run,
                required_action='Cite the latest review of this candidate, which candidate-status reports, or leave review null.')
    if current_state['decision_detail'] == data:
        row = next(row for row in rows if row['sha256'] == current_state['decision'])
    else:
        if files is None:
            raw = c.encoded(data)
            key = c.object_store(directory, raw)
            files = [{'path': f'production/runs/{run}/objects/{key}', 'sha256': key, 'size': len(raw)}]
        row = append_record(loaded, 'disposition', {'disposition': data, 'files': files, 'previous_decision': current_state['decision']})
    return row


@read_context.operation
def disposition(root: Path, run: str, decision_file: str) -> dict:
    with store.transaction(root):
        loaded = read_run(root, run)
        item = file_record(root, loaded.directory, decision_file)
        data = loaded.evidence.document(item['sha256'])
        row = _disposition_from(root, loaded, data, files=[item])
    return _refresh_studio_projection(root, row, prepared=loaded.prepared)


def _studio_accepted(root: Path, prepared: dict, run: str, candidate: str) -> list[str]:
    """The iterations a Studio at this root holds as accepted images of this candidate."""
    import studio_workspace as studio
    if not (root / studio.MANIFEST).is_file():
        return []
    read = studio.StudioRead(root)
    recording = prepared['task'].get('recording')
    if recording is not None and not studio.valid_character_id(recording.get('character')):
        return []
    characters = [recording['character']] if recording is not None else read.characters
    return [row['iteration_id'] for character in characters for row in read.placed_iterations(character)
            if row.get('production') == {'run': run, 'candidate': candidate} and row.get('adoption_status') == 'accepted']


def _refresh_studio_projection(root: Path, receipt: dict, *, prepared: dict) -> dict:
    """A committed decision stays committed if a rebuildable display is unavailable."""
    import studio_workspace as studio
    import studio_activity as activity
    from execution_contract import content_id
    if not (root / studio.MANIFEST).is_file():
        return receipt
    run = prepared['run']
    recording = prepared['task'].get('recording')
    character = (recording or {}).get('character')
    projection = activity.changed(root, 'production-decision',
                                  subject=run,
                                  revision=content_id(receipt), details=receipt,
                                  characters=({character} if studio.valid_character_id(character) else
                                              set() if run and recording is None else None))
    return receipt if projection.get('ok') else {**receipt, 'projection_warning': projection}


@read_context.operation
def draft_selection(root: Path, run: str, candidate: str) -> dict:
    _, prepared, _, rows = read_run(root, run)
    find(rows, 'candidate', candidate)
    reviewed = latest_review(rows, candidate)
    return {'input_sha256': prepared['input_sha256'], 'candidate': candidate, 'review': reviewed['sha256'],
            'selector': '', 'reason': '', 'scope': 'delivery-only', 'adoption': None, 'slot': None,
            'owner_acceptance': None, 'authorization': '', 'replaces': replaced_selection(rows)}


def replaced_selection(rows: list[dict]) -> str | None:
    """The selection that a selection recorded now replaces: the run's latest one, or None.

    A later disposition or review that ended the latest selection leaves it the
    one a new selection follows.
    """
    if isinstance(rows, lifecycle.EventHistory):
        latest = rows.lifecycle.latest('selection')
    else:
        latest = next((row for row in reversed(rows) if row['event'] == 'selection'), None)
    return latest['sha256'] if latest is not None else None


def selection_intent(selection: dict) -> dict:
    # The reason, selecting actor and replaced selection are part of the exact
    # decision, not merely the image id. The authorization reference itself is
    # excluded to avoid a cycle.
    return {'operation': 'select', 'targets': ['delivery'],
            'payload': {k: v for k, v in selection.items() if k != 'authorization'}}


@read_context.operation
def select(root: Path, run: str, selection_file: str) -> dict:
    with store.transaction(root):
        loaded = read_run(root, run)
        item = file_record(root, loaded.directory, selection_file)
        data = loaded.evidence.document(item['sha256'])
        row = _select_from(root, loaded, data, files=[item])
    return _refresh_studio_projection(root, row, prepared=loaded.prepared)


@read_context.operation
def select_value(root: Path, run: str, data: dict, *, files: list[dict] | None = None) -> dict:
    """Select an exact reviewed result through either a file or a compact owner decision.

    Existing captured results use their saved input and review. Later draft
    edits leave that request and its captured pixels available for selection.

    Submitting the run's latest selection again records nothing new and returns
    it while it is current. Any other selection names that latest selection in
    `replaces` and becomes the latest; the link keeps it distinct from an
    earlier selection with the same choices. A selection that names another
    one was decided before a later selection and is refused.
    """
    with store.transaction(root):
        loaded = read_run(root, run)
        row = _select_from(root, loaded, data, files=files)
    return _refresh_studio_projection(root, row, prepared=loaded.prepared)


def _select_from(root: Path, loaded: RunView, data: dict, *, files: list[dict] | None) -> dict:
    """Check and append a selection from the mutation's owned publication and history."""
    directory, prepared, _, rows = loaded
    run = prepared['run']
    data = json_value(data)
    schema_check(data, 'selection')
    if data['input_sha256'] != prepared['input_sha256']:
        raise ValueError('selection belongs to another input')
    candidate = find(rows, 'candidate', data['candidate'])
    reviewed = latest_review(rows, data['candidate'])
    if reviewed['sha256'] != data['review']:
        raise _selection_review_changed(run)
    eligible(prepared, reviewed, data['owner_acceptance'])
    replaced = replaced_selection(rows)
    if replaced is not None and find(rows, 'selection', replaced)['data']['selection'] == data:
        row, _, _ = current_selection(prepared, rows)
    elif data['replaces'] != replaced:
        raise ProductionError('SELECTION_REPLACED',
            'This selection replaces a selection that is no longer the latest of the run: another selection '
            'was recorded after it was drafted.',
            phase='selection', run=run, pointer='$.replaces', expected=replaced, actual=data['replaces'],
            required_action=f"Read the current selection with production_workflow.py status --run {run}. To select "
                f"candidate {data['candidate']} in its place, write a new selection with draft-selection --run {run} "
                f"--candidate {data['candidate']} --out FILE, authorize the intent that selection-intent --run {run} "
                f'--file FILE prints, put the digest of that authorization in the authorization field of FILE '
                f'and run select --run {run} --file FILE.')
    else:
        _require_no_other_selection(rows, data['candidate'], run)
        request = _permission(root, prepared, rows, data['authorization'], **selection_intent(data))
        if request['actor'] != data['selector']:
            raise ValueError('selector differs from the authorized actor')
        if files is None:
            raw = c.encoded(data)
            key = c.object_store(directory, raw)
            files = [{'path': f'production/runs/{run}/objects/{key}', 'sha256': key, 'size': len(raw)}]
        else:
            files = list(files)
        effect = {'files': files, 'selection': data, 'authorizations': [data['authorization']]}
        if data['scope'] == 'delivery-only':
            if data['adoption'] is not None:
                raise ValueError('delivery-only selection cannot claim canonical adoption')
        elif data['scope'] == 'studio-slot':
            import production_acceptance
            iteration = production_acceptance.validate_slot(root, run, data['candidate'], data['slot'],
                                                            loaded=(directory, prepared, None, rows))
            effect['placement_state'] = iteration['placement']['sha256']
            effect['slot_state'] = production_acceptance.slot_state(root, data['slot']['character'], data['slot']['slot'])
        else:
            if data['adoption'] is None:
                raise ValueError('Studio adoption requires its owned receipt')
            import studio_workspace as studio
            studio_read = studio.StudioRead(root)
            paths = confirm_studio_adoption(root, data['adoption'], candidate['data']['files'][0]['sha256'],
                                           rows, read=studio_read)
            effect['studio_placement'] = mutable(studio_read.placement_records(data['adoption']['character']))
            for path in paths:
                files.append(file_record(root, directory, path.relative_to(root).as_posix()))
        row = lifecycle.commit_effect(root, run, 'selection', effect,
                                      [data['authorization']], effect='local-action')
    return row


def _require_no_other_selection(rows: list[dict], candidate: str, run: str) -> None:
    """Refuse selecting a candidate while another one holds the run's current selection.

    A candidate holds it while its latest decision is a selection made against
    its latest review. A disposition of that candidate, or a newer review of it,
    releases it first.
    """
    latest: dict[str, dict] = {}
    for row in rows:
        if row['event'] == 'disposition':
            latest[row['data']['disposition']['candidate']] = row
        elif row['event'] == 'selection':
            latest[row['data']['selection']['candidate']] = row
    for other, row in latest.items():
        if other != candidate and row['event'] == 'selection' \
                and row['data']['selection']['review'] == latest_review(rows, other)['sha256']:
            raise ProductionError('SELECTION_CONFLICT', 'Another candidate holds the current selection of this run.',
                                  phase='selection', run=run, candidate=other,
                                  required_action='Record a disposition of the selected candidate, or a newer review of it, before selecting another one.')


def _selection_review_changed(run: str | None = None) -> ProductionError:
    return ProductionError('SELECTION_REVIEW_CHANGED', 'The selected review is no longer current.', phase='selection', run=run,
                           required_action='Review and explicitly select against the latest evidence.')


def selection_withdrawn(rows: list[dict], selection: dict) -> bool:
    """Whether a disposition of the selected candidate recorded after this selection withdrew it."""
    candidate = selection['data']['selection']['candidate']
    return any(row['event'] == 'disposition' and row['sequence'] > selection['sequence']
               and row['data']['disposition']['candidate'] == candidate for row in rows)


def current_selection(prepared: dict, rows: list[dict] | lifecycle.ReplayState) -> tuple[dict, dict, dict]:
    run = (rows.run if isinstance(rows, lifecycle.ReplayState) else
           rows.lifecycle.run if isinstance(rows, lifecycle.EventHistory) else prepared['run'])
    state = lifecycle._indexed(rows, prepared, run)
    rows = state.selection_context()
    selection = find(rows, 'selection')
    chosen = selection['data']['selection']
    reviewed = latest_review(rows, chosen['candidate'])
    if reviewed['sha256'] != chosen['review']:
        raise _selection_review_changed()
    if selection_withdrawn(rows, selection):
        closed = any(row['event'] in {'completion', 'abandoned'} for row in rows)
        raise ProductionError('SELECTION_WITHDRAWN', 'A later disposition withdrew this selection.', phase='selection',
                              required_action=('This run is closed. Its recorded completion or abandonment remains unchanged; '
                                               'prepare a new run for a new selection.' if closed else
                                               'Record a new exact selection decision before accepting or completing this result.'))
    _selection_basis_from(state, selection, reviewed, recorded=True)
    return selection, chosen, reviewed


def require_selected(prepared: dict, rows: list[dict] | lifecycle.ReplayState, candidate: str, *, run: str) -> dict:
    """Return the run's current selection when it names this candidate.

    Accepting a Production candidate in the Studio, and adopting it, start from
    this selection.
    """
    state = lifecycle._indexed(rows, prepared, run)
    if state.latest('selection') is not None:
        selection, chosen, _ = current_selection(prepared, state)
        if chosen['candidate'] == candidate:
            return selection
    raise ProductionError('SELECTION_REQUIRED', 'The candidate is not the current selection of its run.',
                          phase='selection', run=run, candidate=candidate,
                          required_action='Select the candidate with production_workflow.py select first.')


@read_context.operation
def complete(root: Path, run: str) -> dict:
    loaded = read_run(root, run)
    if any(row['event'] == 'completion' for row in loaded.rows):
        row = verify_completion(root, run, loaded.prepared['task']['task_id'])
    else:
        with store.transaction(root):
            loaded = read_run(root, run)
            directory, prepared, _, rows = loaded
            if any(item['event'] == 'completion' for item in rows):
                row = verify_completion(root, run, prepared['task']['task_id'])
            elif prepared['task']['execution'] == 'authored':
                from production_authored import completion_data
                row = append_record(loaded, 'completion', completion_data(prepared, rows))
            else:
                selection, chosen, reviewed = current_selection(prepared, rows)
                if chosen['scope'] == 'studio-adoption':
                    candidate = find(rows, 'candidate', chosen['candidate'])
                    confirm_studio_adoption(root, chosen['adoption'], candidate['data']['files'][0]['sha256'], rows)
                elif chosen['scope'] == 'studio-slot':
                    from production_acceptance import verify_slot
                    verify_slot(root, run, selection, rows=rows, require_current=True)
                row = append_record(loaded, 'completion',
                    {'selection': selection['sha256'], 'candidate': chosen['candidate'],
                     'scope': chosen['scope'], 'task_id': prepared['task']['task_id'], 'run': run,
                     'limitations': [x for ob in reviewed['data']['review']['observations'] for x in ob['limitations']]})
    return _refresh_studio_projection(root, row, prepared=loaded.prepared)


@read_context.operation
def verify_completion(root: Path, run: str, task_id: str) -> dict:
    _, prepared, _, rows = read_run(root, run)
    done = find(rows, 'completion')
    if prepared['task']['task_id'] != task_id or done['data']['task_id'] != task_id or done['data']['run'] != run:
        raise ValueError('completion belongs to another task')
    completed = [row for row in rows if row['sequence'] < done['sequence']]
    if prepared['task']['execution'] == 'authored':
        from production_authored import completion_data
        if done['data'] != completion_data(prepared, completed):
            raise ValueError('authored completion differs from its recorded results')
        return done
    selection, selected, reviewed = current_selection(prepared, completed)
    expected = {'selection': selection['sha256'], 'candidate': selected['candidate'],
                'scope': selected['scope'], 'task_id': task_id, 'run': run,
                'limitations': [x for ob in reviewed['data']['review']['observations'] for x in ob['limitations']]}
    if done['data'] != expected:
        raise ValueError('completion differs from its recorded selected state')
    if selected['scope'] == 'studio-adoption':
        verify_studio_adoption_receipt(root, run, selection, rows=completed)
    elif selected['scope'] == 'studio-slot':
        from production_acceptance import verify_slot
        verify_slot(root, run, selection, rows=rows)
    return done


@read_context.operation
def impact(root: Path, run: str) -> dict:
    """Read-only comparison against frozen inputs, including transitive decisions.

    A changed creative source is a change and reaches decisions and criteria.
    Evidence sources and files recorded by events are provenance: the run keeps
    their verified snapshots, so a grown ledger or a replaced file is listed
    under `provenance` as `provenance_changed` with the snapshot intact. A
    changed file of the installed implementation is listed under
    `implementation`; it reaches no creative decision, and the task is prepared again.
    """
    try:
        loaded = read_run(root, run)
        _, prepared, _, rows = loaded
    except (ValueError, OSError, KeyError, UnicodeError) as exc:
        return {'ok': False, 'run': run, 'integrity_error': str(exc)}
    changes = []
    provenance = []
    implementation = []
    records = [*prepared['dependencies'], *loaded.implementation_dependencies]
    records += [{**f, 'space': 'artifact', 'receipt': row['sha256']}
                for row in rows for f in row['data'].get('files', []) + row['data'].get('evidence', [])]
    for item in records:
        try:
            actual = current_sha256(root, item)
            if actual == item.get('selection_sha256', item['sha256']):
                continue
            entry = {**item, 'actual_sha256': actual, 'status': 'changed'}
        except (ValueError, OSError) as exc:
            entry = {**item, 'actual_sha256': None, 'status': 'unavailable', 'reason': str(exc)}
        if item['space'] in {'evidence', 'artifact'}:
            # read_run verified every saved snapshot before this comparison.
            provenance.append({**entry, 'status': 'provenance_changed', 'snapshot': 'intact'})
        elif item['space'] == 'skill':
            implementation.append(entry)
        else:
            changes.append(entry)
    paths = {x['path'] for x in changes if x['space'] == 'studio'}
    sources = {s['id'] for s in prepared['task']['sources'] if s['path'] in paths}
    structural = bool(paths - {s['path'] for s in prepared['task']['sources']})
    affected = plan.affected(prepared['task'], sources, all_inputs=structural)
    affected['receipts'] = sorted({x['receipt'] for x in provenance if 'receipt' in x})
    return {'ok': not changes and not implementation, 'run': run, 'changes': changes, 'provenance': provenance,
            'implementation': implementation, 'affected': affected,
            'limits': 'Declared dependencies only; no artistic inference and no automatic edits.'}


@read_context.operation
def execute(root: Path, run: str, *, decisions_file: str | None = None) -> dict:
    from production_execution import execute as run_execution
    return run_execution(root, run, decisions_file=decisions_file)


@read_context.operation
def resume(root: Path, run: str, *, outcome_file: str | None = None) -> dict:
    from production_execution import resume as recover_execution
    return recover_execution(root, run, outcome_file=outcome_file)


@read_context.operation
def status(root: Path, run: str | None = None) -> dict:
    from production_execution import status as report
    return report(root, run)


def changed_scopes(before: dict, after: dict, *, before_inputs: dict | None = None,
                   after_inputs: dict | None = None) -> list[str]:
    """Conservative explicit edit scopes, never inferred aesthetic causality."""
    old, new = before['task'], after['task']
    scopes: set[str] = set()
    old_dependencies = {(x['space'], x['path']): x['sha256'] for x in before['dependencies']}
    new_dependencies = {(x['space'], x['path']): x['sha256'] for x in after['dependencies']}
    def same_file(a: str, b: str) -> bool:
        return a == b and old_dependencies.get(('studio', a)) == new_dependencies.get(('studio', b))
    if old['delivery'] != new['delivery'] or not same_file(old['delivery']['path'], new['delivery']['path']):
        scopes.add('delivery')
    for field in ('purpose', 'intended_effect', 'basis', 'action_slice', 'limitations'):
        if old['direction'][field] != new['direction'][field]:
            scopes.add('purpose')
    if old['direction'].get('image_format', 'single-still') != new['direction'].get('image_format', 'single-still'):
        scopes.add('purpose')
    for field, prefix in (('sources', 'source:'), ('criteria', 'criterion:')):
        a = {x['id']: x for x in old[field]}
        b = {x['id']: x for x in new[field]}
        for key in a.keys() | b.keys():
            if a.get(key) != b.get(key) or (field == 'sources' and key in a and key in b and not same_file(a[key]['path'], b[key]['path'])):
                scopes.add(prefix + key)
    a = {x['id']: x for x in old['direction']['decisions']}
    b = {x['id']: x for x in new['direction']['decisions']}
    scopes.update('decision:' + key for key in a.keys() | b.keys() if a.get(key) != b.get(key))
    # Grant updates are authorization state, not a creative edit scope.
    # Their validity is checked against the committed authority at consumption.
    if any(old.get(key) != new.get(key) for key in ('route', 'features', 'artifact', 'execution', 'world_views', 'moment_views', 'scene_materials')):
        scopes.add('execution')
    # Bundled worlds and story contexts may change without a selector changing.
    declared = {x['path'] for x in old['sources'] + new['sources']}
    declared.update((old['delivery']['path'], new['delivery']['path'],
                     before['task_path'], after['task_path']))
    from image_input import revision_scopes
    image_changes = revision_scopes(before_inputs, after_inputs)
    if image_changes is not None:
        scopes.update(image_changes['scopes'])
        declared.update(image_changes['paths'])
        declared.update(path for path in (old.get('image_input'), new.get('image_input'))
                        if path is not None)
    if any(space == 'studio' and path not in declared and old_dependencies.get((space, path)) != new_dependencies.get((space, path))
           for space, path in old_dependencies.keys() | new_dependencies.keys()):
        scopes.add('execution')
    return sorted(scopes)


@read_context.operation
def revision_intent(root: Path, run: str, task: str, candidate: str, repair: str) -> dict:
    _, prepared, consumer, rows = read_run(root, run)
    find(rows, 'candidate', candidate)
    reviewed = latest_review(rows, candidate)
    matches = [r for r in reviewed['data']['review']['repairs'] if r['id'] == repair]
    if len(matches) != 1:
        raise ValueError('revision must identify a repair in the latest candidate review')
    revised, revised_consumer, _, _ = snapshot(root, task)
    if revised['task']['task_id'] != prepared['task']['task_id']:
        raise ValueError('revision must remain within the current work task')
    if revised['task']['production_id'] != prepared['task']['production_id']:
        raise ValueError('a revision preserves its production_id')
    scopes = changed_scopes(prepared, revised, before_inputs=consumer.get('image_input'),
                            after_inputs=revised_consumer.get('image_input'))
    if not scopes:
        raise ValueError('repair contains no changed production inputs')
    if set(scopes) - set(matches[0]['targets']):
        raise ValueError('repair changes targets outside its reviewed scope: ' + ', '.join(scopes))
    from production_compiler import input_digest
    return {'operation': 'edit', 'targets': scopes,
            'payload': {'parent_run': run, 'candidate': candidate, 'review': reviewed['sha256'],
                        'repair': repair, 'revised_input_sha256': input_digest(revised, revised_consumer)}}


def _reserved_run_taken(run: str, task: str, candidate: str, repair: str, *, child: str, edit: str,
                        expected: dict, actual: Any) -> ProductionError:
    """The run ID an edit record reserves is registered with another parent than the edit gives it.

    Both records are kept. Another authorization of the same revision records
    another edit, which reserves a new run ID.
    """
    revision = f'--task {task} --candidate {candidate} --repair {repair}'
    return ProductionError('INPUT_CONSISTENCY_ERROR',
        'The run that this edit record reserves for the revision is registered with another parent run, edit or repair.',
        phase='revision', run=run, child=child, event=edit, expected=expected, actual=actual,
        required_action=(f'The edit record and the run {child} that holds its reserved ID stay as they are. Authorize '
                         'this revision again, which records a new edit that reserves a new run: save the intent that '
                         f'revision-intent --run {run} {revision} prints as INTENT, draft its authorization with '
                         f'draft-authorization --run {run} --grant GRANT --intent INTENT --out AUTHORIZATION, record it '
                         f'with authorize --run {run} --file AUTHORIZATION, then run revise --run {run} {revision} '
                         '--authorization DIGEST with the digest that authorize prints.'))


@read_context.operation
def revise(root: Path, run: str, task: str, candidate: str, repair: str, authorization: str) -> dict:
    """Prepare the revised task as the child run that its edit record reserves.

    The edit record holds the child's run ID before preparation starts.
    Repeating the command under the same authorization publishes that reserved
    run when it is not registered yet, and otherwise returns the registered
    run without compiling the task again.
    """
    with store.transaction(root):
        # Revised sources may intentionally differ. Read the parent's immutable
        # snapshots, but still verify the candidate and observation evidence used.
        directory, prepared, _, rows = read_run(root, run)
        require_mutable(rows)
        reviewed = latest_review(rows, candidate)
        chosen = find(rows, 'candidate', candidate)
        for row in (reviewed, chosen):
            for item in row['data'].get('files', []) + row['data'].get('evidence', []):
                if c.digest(c.read(c.local(root, item['path']))) != item['sha256']:
                    raise ValueError('revision evidence changed; review the actual artifact again')
        intent = revision_intent(root, run, task, candidate, repair)
        authority = current_authority(root, prepared)
        request = _permission(root, prepared, rows, authorization, **intent, authority=authority)
        grant = next(g for g in authority.document['grants'] if g['id'] == request['grant'])
        new_task = c.load(c.local(root, task))
        validate_protected_criteria(root, prepared, grant, revised=new_task, authority=authority)
        existing = [r for r in rows if r['event'] == 'edit' and authorization in r['data']['authorizations']]
        if existing:
            edit = existing[-1]
            if edit['data']['intent'] != intent:
                raise ValueError('edit authorization was already used for different work')
        else:
            edit = lifecycle.commit_effect(root,run,'edit',
                {'intent':intent,'child':generate_uuid7(),'authorizations':[authorization]},[authorization],effect='local-action')
        parent = {**intent['payload'], 'edit': edit['sha256']}
        child = edit['data']['child']
        recorded = None
        if any(row['run_id'] == child for row in store.runs(root, task_id=prepared['task']['task_id'])):
            held = read_run(root, child).prepared['parent']
            if held != parent:
                raise _reserved_run_taken(run, task, candidate, repair, child=child, edit=edit['sha256'],
                                          expected=parent, actual=mutable(held))
            from production_compiler import published_preparation
            recorded = published_preparation(root, child)
    if recorded is not None:
        return _with_authored_save(root, recorded)
    return _prepare(root, task, parent=parent, identity=child)


def submission_intent(package: dict, *, rendered: dict, seed: int | None,
                      count: int, offering: dict, service: dict) -> dict:
    from production_request import intent
    return intent(package, rendered, seed=seed, count=count, offering=offering, service=service)


def validate_dispatch_authentication(value: dict | None, transport: Any, service_id: str) -> dict | None:
    """Validate the claim's source identity against its sealed service and transport."""
    import service_auth
    import transport_contract
    if transport_contract.credential_free(transport):
        if value is not None:
            raise ValueError('A credential-free dispatch claim uses a null authentication selection.')
        return None
    return service_auth.validate_selection(value, service=service_id)


@read_context.operation
def claim_dispatch(root: Path, run: str, package: dict, journal: Path,
                   intent: dict, authorization: str, *, rendered: dict, authentication: dict | None) -> dict:
    with store.transaction(root):
        current = read_current(root, run)
        authority = current_authority(root, current.view.prepared)
        return _claim_dispatch_from(root, current.view, authority, package, journal,
                                    intent, authorization, rendered=rendered, authentication=authentication)


def _claim_dispatch_from(root: Path, loaded: RunView, authority: store.CurrentAuthority,
                         package: dict, journal: Path, intent: dict,
                         authorization: str, *, rendered: dict, authentication: dict | None) -> dict:
    """Claim the exact sealed request under acquired current inputs and grants.

    The package and rendered request are the run's own sealed artifacts,
    compared by content. The claim names them by the package hash and the
    request contract of its submission intent.
    """
    directory, prepared, _, rows = loaded
    run = prepared['run']
    hand = find(rows, 'handoff')
    if hand['data']['method'] != 'dispatcher' or prepared['task']['execution'] != 'dispatcher':
        raise ValueError('dispatcher handoff required')
    if any(r['event'] == 'dispatch-claim' for r in rows):
        raise ProductionError('DISPATCH_ALREADY_CLAIMED', 'This run already owns a request.', phase='execution', run=run, required_action='Use resume, variant or repeat according to the intended operation.')
    # A low-level caller cannot introduce a second request contract for
    # this run. Compare the same sealed input used by execute before any
    # authorization accounting or claim is committed.
    from production_execution import compiled
    import execution_target
    fixed = compiled(root, run, loaded=loaded)
    fixed_package, fixed_rendered, fixed_plan = fixed[4:7]
    authentication = validate_dispatch_authentication(authentication, fixed[8], execution_target.offering(fixed[7])['service'])
    import request_contract as rc
    compare_exact(c.content_id(fixed_package), c.content_id(package),
                  pointer='$.package_sha256', phase='execution')
    compare_exact(rc.receipt_projection(fixed_rendered), rc.receipt_projection(rendered),
                  pointer='$.request_contract', phase='execution')
    submission = next(item for item in fixed_plan['operations'] if item['operation'] == 'submit')
    compare_exact(submission, intent, pointer='$.submission', phase='execution')
    compare_exact({key: fixed_plan['handoff'][key] for key in ('consumer_sha256', 'recipient', 'method')},
                  {key: hand['data'][key] for key in ('consumer_sha256', 'recipient', 'method')},
                  pointer='$.handoff', phase='execution')
    from production_binding import _validate_live_from, _validate_upscale_binding_from
    if package.get('artifact_type') == 'upscale-request':
        _validate_upscale_binding_from(loaded, package)
    else:
        _validate_live_from(loaded, package)
    if intent.get('operation') != 'submit' or intent.get('targets') != ['delivery']:
        raise ValueError('dispatch requires a submission intent')
    payload = intent['payload']
    import request_contract as rc
    from production_request import validate_payload
    validate_payload(payload, snapshots=package['input_snapshots'])
    if payload['request_contract'] != rc.receipt_projection(rendered):
        raise ValueError('claim differs from the rendered and reviewed request')
    if payload['package_sha256'] != c.content_id(package):
        raise ValueError('submission intent belongs to a different package')
    request = _permission(root, prepared, rows, authorization, **intent, authority=authority, loaded=loaded)
    execution = lifecycle._claim_execution_from(root, loaded, authority, authorization)
    loaded = read_run(root, run)
    directory, prepared, _, rows = loaded
    relative = journal.absolute().relative_to(root.absolute()).as_posix()
    c.local(root, relative)
    return append_record(loaded, 'dispatch-claim',
                         {'package_sha256': c.content_id(package),
                          'journal': relative, 'intent': intent, 'count': request['outputs'],
                          'authentication': authentication,
                          'authorizations': [authorization], 'execution_id': execution['execution_id']})


@read_context.operation
def record_dispatch_results(root: Path, run: str, package: dict, journal: Path,
                            result_paths: list[Path], expected_count: int, *,
                            indices: list[int] | None = None, returned_count: int | None = None,
                            upscale_packages: dict[int, Path] | None = None,
                            invalid_output_indices: set[int] | None = None,
                            answer_name: str = 'answer.json', provider_complete: bool = True) -> dict:
    with store.transaction(root):
        loaded=read_run(root,run)
        directory, prepared, _, rows = loaded
        claim = find(rows, 'dispatch-claim')
        if c.content_id(package) != claim['data']['package_sha256']:
            raise ValueError('dispatch package changed')
        if type(expected_count) is not int or expected_count != claim['data']['count']:
            raise ValueError('expected outputs differ from the authorized count')
        indices = indices if indices is not None else list(range(1, len(result_paths) + 1))
        returned_count = returned_count if returned_count is not None else len(result_paths)
        if len(indices) != len(result_paths) or len(set(indices)) != len(indices) or any(type(i) is not int or i < 1 or i > returned_count for i in indices):
            raise ValueError('every captured result needs a distinct valid provider output index')
        base = journal.absolute().relative_to(root.absolute()).as_posix()
        if base != claim['data']['journal']:
            raise ValueError('wrong dispatch journal')
        files = [file_record(root, directory, path.absolute().relative_to(root.absolute()).as_posix()) for path in result_paths]
        if len({f['path'] for f in files}) != len(files):
            raise ValueError('repeated dispatch output path')
        prior = [row['data'] for row in rows if row['event'] == 'dispatch-results' and row['data']['claim'] == claim['sha256']]
        known = {index: item['sha256'] for receipt in prior for index, item in zip(receipt['output_indices'], receipt['files'])}
        if not set(known).issubset(indices) or any(index in known and known[index] != item['sha256']
                                                 for index, item in zip(indices, files)):
            raise ProductionError('PROVIDER_OUTPUT_CHANGED', 'A provider output cannot lose or change its first captured bytes.',
                                  phase='result-capture', run=run,
                                  required_action='Restore each changed result file from ' + str(directory / 'objects')
                                                  + ', where the run keeps the first captured bytes under the SHA-256 that its '
                                                  'dispatch-results record lists; do not resend the request.')
        for item in files:
            media.inspect(c.object_read(directory, item['sha256']), prepared['task']['artifact'])
        import request_contract as rc
        rendered = c.load(journal / 'request-contract.json')
        if rc.receipt_projection(rendered) != claim['data']['intent']['payload']['request_contract']:
            raise ValueError('recorded request differs from the dispatch claim')
        media_ids = {}
        for index, item in enumerate(rendered['media']):
            upload = c.load(journal / f'upload-{index + 1:03d}.json')
            if upload.get('index') != index or upload.get('source_sha256') != item['sha256']:
                raise ValueError('upload receipt differs from the sealed input bytes')
            media_ids[index] = upload['provider_id']
        rc.validate_wire(rendered, c.load(journal / 'request.json'), media_ids)
        c.local(journal, answer_name)
        evidence = [file_record(root, directory, base + '/' + name)
                    for name in ('package.json', 'request-contract.json', 'request.json', answer_name)]
        evidence.extend(file_record(root, directory, base + f'/upload-{index + 1:03d}.json')
                        for index in range(len(rendered['media'])))
        if (journal/'transport-outcome.json').is_file():
            evidence.append(file_record(root,directory,base+'/transport-outcome.json'))
        invalid_output_indices = set(invalid_output_indices or ())
        if not invalid_output_indices.issubset(set(indices)):
            raise ValueError('invalid output indices must name captured provider outputs')
        if package.get('artifact_type') == 'upscale-request':
            if expected_count != 1:
                raise ValueError('one declared upscale permits exactly one result')
            from upscale_package import verify_upscale_package
            upscale_packages = dict(upscale_packages or {})
            if set(upscale_packages).intersection(invalid_output_indices):
                raise ValueError('an upscale output cannot be both valid and contract-invalid')
            if set(upscale_packages).union(invalid_output_indices) != set(indices):
                raise ValueError('every captured upscale output needs either a verified package or an explicit contract-invalid status')
            for index,item in zip(indices,files):
                if index in invalid_output_indices:
                    continue
                generated_path = upscale_packages[index]
                try:
                    name = generated_path.absolute().relative_to(journal.absolute()).as_posix()
                except ValueError as exc:
                    raise ValueError('upscale result package must be owned by the dispatch journal') from exc
                generated=c.load(generated_path)
                verify_upscale_package(generated,package_root=journal,
                                       model_record=loaded.artifacts['execution-target.json']['model'])
                if (generated['source_image']['sha256']!=package['source']['sha256']
                        or generated['output_image']['sha256']!=item['sha256']
                        or generated['upscaler_model']!=package['model']
                        or generated['scale_factor']!=package['scale_factor']
                        or generated['settings']!=package['settings']
                        or generated['guidance_prompt']!=package['guidance_prompt']):
                    raise ValueError('upscale result package differs from the authorized operation or acquired output')
                evidence.append(file_record(root,directory,base+'/'+name))
        elif upscale_packages or invalid_output_indices:
            raise ValueError('upscale result metadata is only valid for an upscale request')
        for index in indices:
            response = c.load(journal / f'response-{index}.json')
            source = c.local(journal, response['answer'])
            observed, current = response['answer_sha256'], c.sha256_file(source)
            if current != observed:
                answer = base + '/' + response['answer']
                # An event that lists the answer at the observed digest stored those bytes in the run.
                kept = any(item['path'] == answer and item['sha256'] == observed
                           for row in rows for item in row['data'].get('evidence', []))
                raise ProductionError('RESPONSE_CORRUPT', 'The output response differs from its original observation.',
                    phase='result-capture', run=run, file=answer, expected=observed, actual=current,
                    output_response=base + f'/response-{index}.json',
                    required_action=('Copy ' + str(directory / 'objects' / observed) + ' to this journal file, then run '
                                     'resume for this run; do not resend the request.') if kept else
                                    ('Restore this journal file to the bytes whose SHA-256 is expected, which the output '
                                     'response file records as answer_sha256; no event of this run holds a copy of them. '
                                     'Then run resume for this run; do not resend the request.'))
            for name in (f'response-{index}.json', f'acquisition-{index}.json', response['answer']):
                item = file_record(root, directory, base + '/' + name)
                if item not in evidence:
                    evidence.append(item)
        known_evidence = {item['path']: item['sha256'] for receipt in prior for item in receipt['evidence']}
        changed = next((item for item in evidence
                        if item['path'] in known_evidence and item['sha256'] != known_evidence[item['path']]), None)
        if changed is not None:
            recorded = known_evidence[changed['path']]
            raise ProductionError('RESPONSE_CORRUPT', 'Previously recorded provider evidence changed.',
                                  phase='result-capture', run=run, file=changed['path'], expected=recorded, actual=changed['sha256'],
                                  required_action='Copy ' + str(directory / 'objects' / recorded) + ' to this journal file; '
                                                  'do not resend the request.')
        return append_record(loaded, 'dispatch-results',
                             {'claim': claim['sha256'], 'files': files, 'evidence': evidence, 'expected_count': expected_count,
                              'output_indices': indices, 'returned_count': returned_count,
                              'answer': answer_name, 'provider_complete': provider_complete,
                              'complete': provider_complete and len(files) == returned_count == expected_count,
                              'contract_valid': not invalid_output_indices,
                              'invalid_output_indices': sorted(invalid_output_indices)})


def _studio_adoption_result(selector: dict, target: str, rows: list[dict], owner: dict, iteration: dict, *,
                            saved: str | None = None) -> dict:
    """Match an owner's receipt to its exact completed Production operation.

    `owner` and `iteration` are the adoption record and iteration line the
    Studio holds. With `saved` they are the copies a recorded selection saved,
    which no command changes, so `saved` is then the repair of every diagnostic.
    """
    import adoption_workflow
    character, iteration_id = selector['character'], selector['iteration_id']
    origin = iteration.get('production')
    problem = adoption_workflow.journal_problem(owner)
    if problem is None:
        problem = adoption_workflow.journal_disagreement(owner, rows, character, iteration_id)
    if problem is not None:
        raise adoption_workflow.record_corrupt(character, iteration_id, problem, origin, rows, required_action=saved,
                                               expected=target)
    claims, recorded = adoption_workflow.recorded_adoptions(rows, character, iteration_id)
    results = [row for row in recorded if row['data']['claim'] == owner['production_claim']]
    if not results:
        raise ProductionError('ADOPTION_RESULT_MISSING',
            'The run records no result of the adoption claim that the Studio adoption record of this iteration names.',
            phase='adoption-integrity', expected=target, claim=owner['production_claim'],
            required_action=saved or adoption_workflow.result_action(character, iteration_id, origin,
                                                                     claims[owner['production_claim']]))
    try:
        approval = adoption_workflow.validate_approval(owner['approval'], character, iteration)
    except (ValueError, KeyError, TypeError) as exc:
        approved = {key: owner['approval'][key] for key in ('slot', 'image_sha256')}
        from studio_workspace import placement_slot
        actual = {'slot': placement_slot(iteration), 'image_sha256': (iteration.get('result') or {}).get('sha256')}
        raise ProductionError('ADOPTION_RECORD_CORRUPT',
            'The Studio iteration names another slot or image than its recorded adoption approved.',
            phase='adoption-integrity', file=f'characters/{character}/iterations.jsonl', expected=approved, actual=actual,
            required_action=saved or (f'Inspect the current placement of {iteration_id} with studio.py status and its '
                             'retained adoption decision. Restore corrupted original evidence in '
                             f'characters/{character}/iterations.jsonl from a verified Studio copy. '
                             'For a legitimate new destination, withdraw the earlier current adoption, use '
                             'studio.py draft-reassignment and reassign, then obtain a fresh destination adoption approval. '
                             'Do not rewrite the original iteration slot or image.'),
            cause=str(exc)) from exc
    accepted = iteration.get('adoption_status') if iteration.get('production') else iteration.get('status')
    if (approval['image_sha256'] != target or approval['scope'] != selector['scope']
            or owner.get('next_action') or accepted != 'accepted'):
        raise ValueError('Studio adoption is incomplete or targets a different image')
    return results[0]


def _selection_adoption_evidence(run: str, selection: dict, rows: list[dict], evidence, *, recorded: bool) -> dict:
    """Verify captured adoption evidence, with repair appropriate to its commit state."""
    import sheet_artifacts
    import studio_placement
    chosen = selection['data']['selection']
    if chosen['scope'] != 'studio-adoption':
        raise ValueError('adoption receipt verification needs a studio-adoption selection')
    selector = chosen['adoption']
    c.exact(selector, {'character', 'iteration_id', 'scope'}, 'Studio adoption selector')
    prior = [row for row in rows if row['sequence'] < selection['sequence']]
    target = find(prior, 'candidate', chosen['candidate'])['data']['files'][0]['sha256']
    files = {}
    for item in selection['data']['files']:
        if item['path'] in files and files[item['path']] != item:
            raise ValueError('adoption selection records conflicting snapshots of one file')
        files[item['path']] = item

    def saved(path: str, expected: str | None = None) -> bytes:
        item = files.get(path)
        if item is None:
            repair = (UNSAVED_SELECTION_RECORD.format(run=run) if recorded else
                      f"Write a selection from the current Studio adoption evidence with "
                      f"production_workflow.py draft-selection --run {run} --candidate {chosen['candidate']} --out FILE, "
                      f"authorize the intent that selection-intent --run {run} --file FILE prints, put the digest "
                      f"of that authorization in the authorization field of FILE and run select --run {run} --file FILE.")
            raise ProductionError('EVIDENCE_SNAPSHOT_MISSING',
                'The studio-adoption selection holds no saved snapshot of this file, which its saved Studio records name.',
                phase='integrity', file=path, run=run, event=selection['sha256'], kind='selection',
                **({'expected': expected} if expected is not None else {}),
                required_action=repair)
        raw = evidence.read(item['sha256'])
        if c.digest(raw) != item['sha256'] or len(raw) != item['size'] or (expected is not None and item['sha256'] != expected):
            raise store.evidence_error('EVIDENCE_SNAPSHOT_CORRUPT', 'The saved adoption evidence differs from its receipt.',
                                       file=path, run=run, event=selection['sha256'], expected=expected or item['sha256'])
        return raw

    def document(path: str):
        saved(path)
        return evidence.document(files[path]['sha256'])

    home = Path('characters') / selector['character']
    owner = document((home / 'adoptions' / (selector['iteration_id'] + '.json')).as_posix())
    iterations_path = (home / 'iterations.jsonl').as_posix()
    saved(iterations_path)
    iterations = evidence.lines(files[iterations_path]['sha256'])
    # The initial destination is part of each immutable origin. Retain the
    # character's exact placement chain alongside the selection so historical
    # verification never substitutes the current store's later decisions.
    placements = selection['data'].get('studio_placement', [])
    store.validate_event_chain(placements, studio_placement.scope(selector['character']))
    iterations = studio_placement.project(selector['character'], iterations, placements)
    matches = [row for row in iterations if row['iteration_id'] == selector['iteration_id']]
    if len(matches) != 1 or matches[0].get('production') != {'run': run, 'candidate': chosen['candidate']}:
        raise ValueError('saved Studio iteration differs from its selected Production candidate')
    iteration = matches[0]
    saved_repair = (f"Selection {selection['sha256']} of run {run} saved Studio adoption evidence that does not show "
                    f"the completed adoption of {selector['iteration_id']} it cites, and a selection keeps the evidence "
                    f"it saved. Select candidate {chosen['candidate']} again with scope studio-adoption and this "
                    f"adoption: write the selection with production_workflow.py draft-selection --run {run} "
                    f"--candidate {chosen['candidate']} --out FILE, authorize the intent that selection-intent --run "
                    f"{run} --file FILE prints, put the digest of that authorization in the authorization field of "
                    f"FILE and run select --run {run} --file FILE.")
    result = _studio_adoption_result(selector, target, prior, owner, iteration,
                                    saved=saved_repair if recorded else None)
    for field in ('result', 'package', 'request', 'response', 'answer'):
        if iteration.get(field):
            saved(iteration[field]['path'], iteration[field]['sha256'])
    saved(iteration['accepted_path'], target)
    sheet = home / 'sheet'
    sidecar_path = (sheet / 'sheet-data.json').as_posix()
    saved(sidecar_path)
    sidecar = evidence.sidecar(files[sidecar_path]['sha256'])
    destination = studio_placement.slot(iteration)
    accepted = sidecar['slots'][destination]['current']
    if (accepted is None or accepted['artifact']['image']['sha256'] != target
            or owner['sheet_binding']['current'] != accepted):
        raise ValueError('saved sheet adoption differs from its selected image')
    decision = sheet_artifacts.verify_acceptance(accepted, sheet, destination,
        read_source=lambda base, relative, load: saved((base / relative).as_posix()))
    if decision != owner['sheet_decision']:
        raise ValueError('saved sheet approval differs from the completed adoption')
    basis = decision['basis']
    claim = find(prior, 'adoption-claim', basis['claim'])
    payload = claim['data']['intent']['payload']
    if (basis['kind'] != 'production' or payload['candidate'] != chosen['candidate']
            or payload['character'] != selector['character'] or payload['iteration'] != selector['iteration_id']
            or payload['approval_sha256'] != c.content_id(basis['approval'])):
        raise ValueError('saved sheet approval differs from its Production adoption claim')
    return result


@read_context.operation
def verify_studio_adoption_receipt(root: Path, run: str, selection: dict, *, rows: list[dict] | None = None) -> dict:
    """Historical verification never substitutes today's canonical destination."""
    held = read_run(root, run)
    if rows is None:
        rows = held.rows
    if rows is held.rows:
        known = held.lifecycle._selection_adoptions.get(selection['sha256'])
        if known is not None and known[0] is selection:
            return known[1]
    return _selection_adoption_evidence(run, selection, rows, held.evidence, recorded=True)


def confirm_studio_adoption(root: Path, selector: dict[str,Any], target: str, rows: list[dict], *,
                           read=None) -> list[Path]:
    """Confirm the Studio adoption a selection cites and return the files that bind it.

    The run must record the completed Production adoption of that iteration
    under the approval the Studio's adoption record holds.
    """
    import studio_workspace as studio
    c.exact(selector,{'character','iteration_id','scope'},'Studio adoption selector')
    for value in selector.values(): c.text(value,'adoption field')
    home=studio.character_dir(root,selector['character'])
    read = read or studio.StudioRead(root)
    read.require_root(root)
    owner_path=home/'adoptions'/f"{selector['iteration_id']}.json"
    owner=read.journal(selector['character'], selector['iteration_id'])
    row=studio._find(read.iterations(selector['character']),selector['iteration_id'])
    _studio_adoption_result(selector, target, rows, owner, row)
    reference=read.reference_index(selector['character'])
    if not reference['ok'] or not any(x['iteration_id']==selector['iteration_id'] and x['image_sha256']==target for x in reference['bindings']):
        raise ValueError('Studio reference index does not confirm the chosen image')
    paths=[owner_path,home/'iterations.jsonl',home/'sheet/sheet-data.json',c.local(root,row['result']['path'])]
    # Bind owned copies and the chosen binding sidecars as well as the journal.
    for field in ('result','package','request','response','answer'):
        item=row.get(field)
        if item:
            path=c.local(root,item['path'])
            if c.digest(c.read(path))!=item['sha256']: raise ValueError('Studio evidence changed')
            paths.append(path)
    if row.get('accepted_path'): paths.append(c.local(root,row['accepted_path']))
    import sheet_artifacts
    sidecar = read.sheet(selector['character'])
    destination = studio.placement_slot(row)
    accepted = sidecar['slots'][destination]['current']
    if accepted is None:
        raise ValueError('the selected canonical adoption is no longer current; adopt the intended image before selecting that scope')
    def retained(base: Path, relative: str, load) -> bytes:
        paths.append(base / relative)
        return load()
    sheet_artifacts.verify_acceptance(accepted, home / 'sheet', destination, read_source=retained)
    return sorted(set(paths))



@read_context.operation
def adoption_intent(root: Path, run: str, candidate: str, character: str, iteration: str,
                    approval: dict, *, registration_record: dict | None = None,
                    pack_dir: Path | None = None, production_claim: str | None = None) -> dict:
    _, _, _, rows = read_run(root, run)
    chosen = find(rows, 'candidate', candidate)
    reviewed = latest_review(rows, candidate)
    from adoption_workflow import preflight
    preflight(root, character, iteration, approval, expected_production={'run': run, 'candidate': candidate},
              expected_image=chosen['data']['files'][0]['sha256'],
              registration_record=registration_record, pack_dir=pack_dir, production_claim=production_claim)
    return _adoption_operation(reviewed['sha256'], candidate, character, iteration, approval,
                               registration_record=registration_record, pack_dir=pack_dir)


def _adoption_operation(review: str, candidate: str, character: str, iteration: str, approval: dict, *,
                        registration_record: dict | None, pack_dir: Path | None) -> dict:
    """The exact adopt operation of a candidate's review, its approval and destination."""
    return {'operation': 'adopt', 'targets': ['canon:' + approval['scope']],
            'payload': {'candidate': candidate, 'review': review,
                        'character': character, 'iteration': iteration,
                        'approval_sha256': c.content_id(approval),
                        'registration_sha256': c.content_id(registration_record) if registration_record else None,
                        'pack_dir': str(pack_dir.absolute()) if pack_dir is not None else None}}


@read_context.operation
def adopt(root: Path, run: str, candidate: str, character: str, iteration: str,
          approval_file: str, authorization: str, *, registration_record: dict | None = None,
          pack_dir: Path | None = None, settings: Any = None) -> dict:
    """Commit one recoverable adoption and publish its derived views once."""
    import studio_activity as activity
    with activity.operation(root) as projection:
        result = _adopt(root, run, candidate, character, iteration, approval_file, authorization,
                        registration_record=registration_record, pack_dir=pack_dir, settings=settings)
    return activity.project_result(result, projection)


def _adopt(root: Path, run: str, candidate: str, character: str, iteration: str,
          approval_file: str, authorization: str, *, registration_record: dict | None = None,
          pack_dir: Path | None = None, settings: Any = None) -> dict:
    """Invoke the owning adoption operation under a separate exact grant.

    A failed mutation is never interpreted as permission for a new one. The
    owner's durable adoption journal resumes the same already-claimed operation.
    The candidate must hold the run's current selection, and the owner checks
    the claim this operation records before it changes the Studio.

    Repeating a claim whose result the run records adopts nothing, so the
    owner's eligibility checks before an adoption do not apply to it. The owner
    writes its journal again from that result when the journal is missing or
    differs from it.
    """
    import adoption_workflow
    with store.transaction(root):
        loaded = read_run(root, run)
        directory, prepared, _, rows = loaded
        item = file_record(root, directory, approval_file)
        approval = loaded.evidence.document(item['sha256'])
        reassessed_claims = {r['data']['claim'] for r in rows if r['event'] == 'adoption-authority'
                            and r['data']['authorization'] == authorization}
        prior = [r for r in rows if r['event'] == 'adoption-claim' and
                 (authorization in r['data']['authorizations'] or r['sha256'] in reassessed_claims)]
        reassessed = None
        if prior:
            authorization, reassessed = lifecycle.current_adoption_authorization(rows, prior[0])
        repeated = bool(prior) and prior[0]['data']['files'] == [item] and any(
            r['event'] == 'adoption-result' and r['data']['claim'] == prior[0]['sha256'] for r in rows)
        if repeated:
            intent = _adoption_operation(latest_review(rows, candidate)['sha256'], candidate, character, iteration,
                                         approval, registration_record=registration_record, pack_dir=pack_dir)
        else:
            intent = adoption_intent(root, run, candidate, character, iteration, approval,
                                     registration_record=registration_record, pack_dir=pack_dir,
                                     production_claim=prior[0]['sha256'] if prior else None)
        require_selected(prepared, rows, candidate, run=run)
        request = _permission(root, prepared, rows, authorization, **intent)
        if reassessed is None and request['actor'] != approval['by']:
            raise ValueError('adoption approver differs from the authorized actor')
        from production_adoption import require_approval_authority
        require_approval_authority(root, prepared, approval, request, reassessed=reassessed,
                                   claim=prior[0]['sha256'] if prior else None)
        data = {'intent': intent, 'files': [item],
                'authorizations': prior[0]['data']['authorizations'] if prior else [authorization]}
        if prior and prior[0]['data'] != data:
            raise ValueError('adoption authorization is already used for different work')
        claim = append_record(loaded, 'adoption-claim', data)
        if not prior:
            rows = read_run(root, run).rows
        completed = [r for r in rows if r['event'] == 'adoption-result' and r['data']['claim'] == claim['sha256']]
        if completed:
            row = completed[-1]
    if completed:
        adoption_workflow.restore_journal(root, character, iteration, production_claim=claim['sha256'])
    else:
        result = adoption_workflow.adopt(root, character, iteration, approval,
                                        registration_record=registration_record, pack_dir=pack_dir, settings=settings,
                                        production_claim=claim['sha256'])
        with store.transaction(root):
            loaded = read_run(root, run)
            directory, prepared, _, rows = loaded
            row = append_record(loaded, 'adoption-result',
                                {'claim': claim['sha256'], 'result': result})
    return _refresh_studio_projection(root, row, prepared=loaded.prepared)


@read_context.operation
def draft_authorization(root: Path, run: str, grant_id: str, intent: dict) -> dict:
    loaded, authority = authorization_context(root, run, intent.get('operation'))
    return draft_authorization_from(loaded, authority, grant_id, intent)


def draft_authorization_from(loaded: RunView, authority: store.CurrentAuthority,
                             grant_id: str, intent: dict) -> dict:
    """Build editable choices from an owned run and checked current grants."""
    _, prepared, consumer, _ = loaded
    if authority.task_id != prepared['task']['task_id']:
        raise ValueError('current authority belongs to another work task')
    grants = authority.document
    matches = [g for g in grants['grants'] if g['id'] == grant_id]
    if len(matches) != 1:
        raise ValueError('unknown grant id')
    c.exact(intent, {'operation', 'targets', 'payload'}, 'operation intent')
    result = {'grant': grant_id, 'actor': matches[0]['actor'], **mutable(intent),
            'outputs': intent['payload'].get('count', 0) if intent['operation'] == 'submit' else 0,
            'reason': '',
            'stop_assessments': [{'id': s['id'], 'clear': False, 'evidence': ''}
                                 for s in grants['stop_conditions']]}
    if intent['operation'] == 'submit' and prepared['task']['execution'] == 'dispatcher':
        from production_request import draft_decision, validate_payload
        validate_payload(intent['payload'])
        result['request_decision'] = draft_decision(intent['payload']['request_contract'], actor=result['actor'])
    elif (intent['operation'] == 'submit' and prepared['task']['execution'] == 'external'
            and prepared['task']['artifact'] == 'image'):
        from production_request import draft_external_decision
        result['request_decision'] = draft_external_decision(consumer['image_input'], actor=result['actor'])
    return result
