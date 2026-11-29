"""Synthetic reading records for executable examples and tests only."""
from __future__ import annotations
import copy
import io
import os
import tempfile
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import execution_contract as c
import route_reading as r

_WORK = tempfile.TemporaryDirectory(prefix='synthetic-reading-')
_COLD_CONTENT = ContextVar('synthetic_reading_cold_content', default=False)
_CONTENT_LIMIT = 8 * 1024 * 1024
_ISSUED_CONTENT: OrderedDict[str, bytes] = OrderedDict()


@contextmanager
def cold_reading_content():
    """Keep actual empty-store publication in tests of cold construction."""
    token = _COLD_CONTENT.set(True)
    try:
        yield
    finally:
        _COLD_CONTENT.reset(token)


def _copy_issued_content(ledger: Path, bodies: list[tuple[dict, bytes]]) -> None:
    """Give this fixture private copies of already issued section bytes.

    The real reader still acquires current sources, outputs them, rechecks them
    and verifies every stored body. Existing targets remain its responsibility.
    """
    if _COLD_CONTENT.get():
        return
    folder = ledger.parent / 'reading-content'
    known = _ISSUED_CONTENT
    for metadata, acquired in bodies:
        if metadata.get('kind') != 'document-section':
            continue
        key = metadata['sha256']
        raw = known.get(key)
        if raw is None or raw != acquired:
            continue
        try:
            target = c.local(folder, 'objects/' + key, exists=False)
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as stream:
                stream.write(raw)
        except (OSError, ValueError):
            # Optional fixture preparation never replaces the reader's actual
            # path, content or publication checks. It also never overwrites a
            # target created by another caller after the existence check.
            continue


def _remember_issued_content(issued: dict, bodies: list[tuple[dict, bytes]]) -> None:
    """Retain bounded immutable bytes only after a real issuance succeeds."""
    global _ISSUED_CONTENT
    if _COLD_CONTENT.get():
        return
    delivered = {item['body']['sha256']: item['body']['size']
                 for item in issued['row']['delivery']['bodies']
                 if item['body'].get('kind') == 'document-section'}
    previous = _ISSUED_CONTENT
    additions = []
    for metadata, raw in bodies:
        key = metadata['sha256']
        if (metadata.get('kind') != 'document-section' or key in previous
                or len(raw) > _CONTENT_LIMIT or delivered.get(key) != len(raw)
                or c.digest(raw) != key):
            continue
        additions.append((key, raw))
    if not additions:
        return
    current = previous.copy()
    size = sum(map(len, current.values()))
    for key, raw in additions:
        if key in current:
            continue
        while current and size + len(raw) > _CONTENT_LIMIT:
            _, evicted = current.popitem(last=False)
            size -= len(evicted)
        current[key] = raw
        size += len(raw)
    # Publish the complete bounded state at once. Existing readers retain their
    # immutable bytes; concurrent producers can only discard a reuse chance.
    _ISSUED_CONTENT = current


def fixture_reading(*, execution: str, route: str = 'generation', features: list[str] | None = None,
                    studio: Path | None = None, ledger: Path | None = None,
                    dialect: str | None = None, operation: str | None = None,
                    model: str | None = None, service: str | None = None,
                    model_file: Path | None = None) -> dict:
    """Deliver complete source bytes for a labeled synthetic operation."""
    ledger = ledger or Path(os.environ.get('CPB_READS_LEDGER', str(Path(_WORK.name)/'reads.jsonl')))
    os.environ['CPB_READS_LEDGER'] = str(ledger.absolute())
    manifest, bodies = r.capture(route, features, dialect=dialect, operation=operation, execution=execution, model=model,
                                 service=service, model_file=model_file)
    key = c.content_id({'fixture': 'synthetic reading', 'manifest': manifest})[:32]
    _copy_issued_content(ledger, bodies)
    issued = r.issue(route, features, ledger=ledger, stream=io.StringIO(), key=key,
                     at='2000-01-01T00:00:00Z', cwd='synthetic-fixture', dialect=dialect,
                     operation=operation, execution=execution, model=model, service=service, model_file=model_file)
    record = r.build_record(issued, ledgers=[ledger])
    _remember_issued_content(issued, bodies)
    return record


class PreparedReadings:
    """Own delivered prerequisites for tests whose subject is a later operation.

    Every use captures current source bytes. Only an exactly matching manifest
    can reuse a real issuance held in this owner's private temporary directory.
    The ordinary fixture above continues to deliver and issue on every call.
    """

    def __init__(self, *, root: Path = r.ROOT):
        self.root = root
        self._work = tempfile.TemporaryDirectory(prefix='prepared-readings-')
        self._seeds: dict[str, tuple[dict, dict, Path]] = {}
        self._closed = False

    def __enter__(self):
        if self._closed:
            raise RuntimeError('prepared readings owner is closed')
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        self._closed = True
        self._seeds.clear()
        self._work.cleanup()

    def reading(self, *, execution: str, route: str = 'generation',
                features: list[str] | None = None, ledger: Path | None = None,
                dialect: str | None = None, operation: str | None = None,
                model: str | None = None, service: str | None = None,
                model_file: Path | None = None) -> dict:
        if self._closed:
            raise RuntimeError('prepared readings owner is closed')
        destination = (ledger or Path(os.environ.get(
            'CPB_READS_LEDGER', str(Path(_WORK.name) / 'reads.jsonl')))).absolute()
        os.environ['CPB_READS_LEDGER'] = str(destination)
        arguments = {'route': route, 'features': features, 'root': self.root,
                     'execution': execution, 'dialect': dialect, 'operation': operation,
                     'model': model, 'service': service, 'model_file': model_file}
        captured, _ = r.capture(**arguments)
        manifest = copy.deepcopy(captured)
        identity = c.content_id(manifest)
        cold = _COLD_CONTENT.get()
        seed = None if cold else self._seeds.get(identity)
        if seed is None:
            seed_ledger = (destination if cold else
                Path(tempfile.mkdtemp(prefix='seed-', dir=self._work.name)) / 'reads.jsonl')
            key = c.content_id({'fixture': 'synthetic reading', 'manifest': manifest})[:32]
            issued = r.issue(**arguments, ledger=seed_ledger, stream=io.StringIO(), key=key,
                             at='2000-01-01T00:00:00Z', cwd='synthetic-fixture')
            issued_manifest = {field: issued['row'][field]
                               for field in r.manifest_fields(issued['row'])}
            if issued_manifest != manifest:
                raise r.ReadingSourcesChanged(r.source_changes(manifest, issued_manifest))
            record = r.build_record(issued, root=self.root, ledgers=[seed_ledger])
            seed = (manifest, copy.deepcopy(record), seed_ledger)
            if not cold:
                self._seeds[identity] = seed
        saved_manifest, record, seed_ledger = seed
        if saved_manifest != manifest:
            raise ValueError('prepared reading manifest identity collision')

        # Keep the immutable seed and every destination as separate byte owners.
        # object_read/store reject corruption instead of repairing an existing
        # object. copy_issuance also rechecks both ledgers on every use.
        bodies = {}
        for document in record['documents']:
            for section in document['sections']:
                raw = c.object_read(seed_ledger.parent / 'reading-content', section['sha256'])
                if len(raw) != section['size']:
                    raise ValueError('prepared reading section differs from its issued size')
                bodies[section['sha256']] = raw
        for raw in bodies.values():
            c.object_store(destination.parent / 'reading-content', raw)
        r.copy_issuance(record, destination, root=self.root, ledgers=[seed_ledger])
        return copy.deepcopy(record)


def task_reading(root: Path, task: dict) -> dict:
    target = task.get('generation') or task.get('upscale') or (task.get('authored') or {}).get('target') or {}
    model = target.get('model')
    if model is None and target.get('production_spec'):
        model = c.load(root / target['production_spec']).get('target_model')
    if model is None and task.get('route') == 'upscale' and task.get('delivery'):
        source = root / task['delivery']['path']
        if source.is_file():
            model = c.load(source).get('model')
    record = fixture_reading(route=task['route'], features=task['features'], studio=root,
                             execution=task['execution'],
                             operation='author' if task['execution'] == 'authored' else 'prepare',
                             model=model, service=target.get('service') if model else None,
                             model_file=root / target['model_file'] if target.get('model_file') else None)
    path = 'work/fixture-reading-' + c.content_id(record) + '.json'
    target = root/path; target.parent.mkdir(parents=True,exist_ok=True)
    target.write_bytes(c.encoded(record))
    task['route_reading'] = path
    return task
