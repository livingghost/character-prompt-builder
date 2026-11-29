"""Private input-authoring preconditions built once for each owning test class.

Source fixtures stop before work or editable input construction. Registered
fixtures include an initial draft. Tests still perform their own source edits,
identity acquisition, media binding, publication and recovery.
"""
from __future__ import annotations

import io
import os
from pathlib import Path
import tempfile

import execution_contract as c
import production_case_fixtures as cases
import production_fixtures as fixtures


def _inputs(base: Path, *, draft: bool) -> tuple[dict, dict]:
    import production_inputs
    import route_reading
    from catalog_retrieval import runtime

    runtime.configure_pack_runtime(None)
    settings = runtime.selected_pack_settings()
    root = base / 'studio'
    root.mkdir()
    task = {'task_id': 'synthetic-task', 'route': 'development', 'features': [],
            'sources': [], 'delivery': {'path': 'delivery.txt',
            'translation_notes': 'Retain the synthetic authored delivery.'},
            'criteria': [{'id': 'output', 'text': 'Inspect the actual local text.',
                'strength': 'hard', 'evidence': 'text', 'origin': {'kind': 'user-request'},
                'observation': {'scope': 'observable'}}], 'route_reading': 'reading.json',
            'artifact': 'text', 'execution': 'authored',
            'production_id': '01900000-0000-7000-8000-000000000010',
            'authority': 'authority.json', 'world_views': [],
            'direction': {'purpose': 'Synthetic local task.',
                'intended_effect': 'Synthetic output, not an audience claim.', 'basis': [],
                'decisions': [], 'source_allowances': [], 'action_slice': None,
                'limitations': ['Synthetic input fixture.']}}
    metadata = {'task': task}
    if draft:
        import work_ledger
        metadata['work'] = work_ledger.begin(root, 'Inspect the synthetic authored inputs.', ['Inspect inputs'])
        task['task_id'] = metadata['work']['task_id']
    (root / 'task.json').write_bytes(c.encoded(task))
    (root / 'delivery.txt').write_text('Synthetic authored delivery.\n', encoding='utf-8')
    ledger = root / 'work/reads.jsonl'
    os.environ['CPB_READS_LEDGER'] = str(ledger)
    issued = route_reading.issue('development', studio=root, ledger=ledger,
        stream=io.StringIO(), key='1' * 32, at='2000-01-01T00:00:00Z', execution=task['execution'])
    choices_path = 'inputs/choices.json'
    if draft:
        result = fixtures.authoring_inputs(root, 'task.json', 'inputs')
        choices_path = result['choices_file']
        choices = c.load(root / choices_path)
    else:
        choices = production_inputs.draft_choices(task)
    choices['reading']['reading_key'] = issued['reading_key']
    if draft:
        (root / choices_path).write_bytes(c.encoded(choices))
    metadata.update(issued=issued, choices_path=choices_path, choices=choices)
    return {'root': root, 'settings': settings}, metadata


def source_inputs(base: Path) -> tuple[dict, dict]:
    """Issue the selected source reading without opening work or creating a draft."""
    return _inputs(base, draft=False)


def registered_inputs(base: Path) -> tuple[dict, dict]:
    """Open work and register its actual editable draft after issuing the reading."""
    return _inputs(base, draft=True)


class SourceInputFixture:
    """Independent sources, issuance and mutable values for each test."""

    _input_template = None
    _input_builder = staticmethod(source_inputs)

    @classmethod
    def setUpClass(cls):
        cls._input_template = cases.CaseTemplate.for_class(cls, cls._input_builder)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        case, metadata = cases.CaseTemplate.for_test(
            self, Path(self.temp.name), self._input_builder, self._input_template)
        self.root = case['root']
        self.task = metadata['task']
        self.ledger = self.root / 'work/reads.jsonl'
        self.issued = metadata['issued']
        self.choices_path = metadata['choices_path']
        self.choices = metadata['choices']
        if 'work' in metadata:
            self.work = metadata['work']

    def save_choices(self):
        (self.root / self.choices_path).write_bytes(c.encoded(self.choices))

    def files(self):
        # SQLite coordination pages can change while committed content stays the
        # same. Compare committed rows and all other bytes at this test boundary.
        import production_store
        database = production_store.database(self.root)
        physical = {database, Path(str(database) + '-wal'), Path(str(database) + '-shm')}
        result = {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob('*')
                  if path.is_file() and path not in physical}
        with production_store.reader(self.root) as connection:
            if connection is not None:
                result['production/records.sqlite3:committed-content'] = '\n'.join(connection.iterdump()).encode('utf-8')
        return result


class RegisteredInputFixture(SourceInputFixture):
    """An editable draft whose later acquisition and publication belong to the test."""

    _input_builder = staticmethod(registered_inputs)


def dispatcher_inputs(base: Path) -> tuple[dict, dict]:
    """Build the model task before any test-owned image or request is bound."""
    return cases.create(base / 'studio', base / 'runtime', with_upscale=True), {}


class DispatcherInputFixture:
    """A private Studio and a read-only model pack shared within its test class."""

    _dispatcher_template = None

    @classmethod
    def setUpClass(cls):
        cls._dispatcher_template = cases.CaseTemplate.for_class(cls, dispatcher_inputs)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.case, _ = cases.CaseTemplate.for_test(
            self, Path(temporary.name), dispatcher_inputs, self._dispatcher_template)
        self.root = self.case['root']
