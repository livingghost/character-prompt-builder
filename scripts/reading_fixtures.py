"""Synthetic reading records for executable examples and tests only."""
from __future__ import annotations
import copy
import io
import os
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import execution_contract as c
import route_reading as r

_WORK = tempfile.TemporaryDirectory(prefix='synthetic-reading-')
_COLD_CONTENT = ContextVar('synthetic_reading_cold_content', default=False)


@contextmanager
def cold_reading_content():
    """Issue a fresh receipt in each destination when testing cold construction."""
    token = _COLD_CONTENT.set(True)
    try:
        yield
    finally:
        _COLD_CONTENT.reset(token)


def fixture_reading(*, execution: str, route: str = 'generation', features: list[str] | None = None,
                    studio: Path | None = None, ledger: Path | None = None,
                    dialect: str | None = None, operation: str | None = None,
                    model: str | None = None, service: str | None = None,
                    model_file: Path | None = None) -> dict:
    """Deliver complete source bytes for a labeled synthetic operation."""
    ledger = ledger or Path(os.environ.get('CPB_READS_LEDGER', str(Path(_WORK.name)/'reads.jsonl')))
    os.environ['CPB_READS_LEDGER'] = str(ledger.absolute())
    def key_for(manifest):
        return c.content_id({'fixture': 'synthetic reading', 'manifest': manifest})[:32]
    issued = r.issue(route, features, ledger=ledger, stream=io.StringIO(), key=key_for,
                     at='2000-01-01T00:00:00Z', cwd='synthetic-fixture', dialect=dialect,
                     operation=operation, execution=execution, model=model, service=service, model_file=model_file)
    return r.build_record(issued, ledgers=[ledger])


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
