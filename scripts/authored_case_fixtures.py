"""Independent authored-work preconditions for continuation and revision tests.

These factories execute the real construction once per owning test class. Each
test receives its own Studio files and editable values; publication, edits and
continuation remain the operations exercised by the test itself.
"""
from __future__ import annotations

import os
from pathlib import Path
import tempfile

import execution_contract as c
import production_case_fixtures as cases
import production_fixtures as fixtures


def write(root: Path, path: str, value) -> None:
    destination = root / path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(value.encode('utf-8') if isinstance(value, str) else c.encoded(value))


def _settings():
    from catalog_retrieval import runtime
    runtime.configure_pack_runtime(None)
    return runtime.selected_pack_settings()


def continuation(base: Path) -> tuple[dict, dict]:
    import studio_workspace as studio
    import work_ledger

    settings = _settings()
    root = base / 'studio'
    studio.init(root, 'continuation-fixture', 'Synthetic authored continuation')
    os.environ['CPB_READS_LEDGER'] = str(root / 'work/reads.jsonl')
    task_id = work_ledger.begin(root, 'Write and deliver a synthetic description.',
                               ['Compose the description.'])['task_id']
    task = {'task_id': task_id, 'route': 'development', 'features': [], 'sources': [],
        'delivery': {'path': 'description.txt', 'translation_notes': 'Retain the authored description.'},
        'criteria': [{'id': 'subject', 'strength': 'hard',
                      'text': 'The description identifies a brass key on a table.'}],
        'world_views': [], 'authored': {'requirements': ['save', 'delivery']}}
    fixtures.task(root, task)
    write(root, 'task.json', task)
    write(root, 'description.txt', 'A brass key rests on a wooden table.\n')
    drafted = fixtures.authoring_inputs(root, 'task.json', 'edit')
    choices_path = drafted['choices_file']
    choices = c.load(root / choices_path)
    choices['reading']['reading_key'] = c.load(root / task['route_reading'])['reading_key']
    write(root, choices_path, choices)
    return {'root': root, 'settings': settings}, {'choices_path': choices_path, 'choices': choices}


def revision(base: Path) -> tuple[dict, dict]:
    import work_ledger

    settings = _settings()
    root = base / 'studio'
    root.mkdir()
    os.environ['CPB_READS_LEDGER'] = str(root / 'work/reads.jsonl')
    task_id = work_ledger.begin(root, 'Write a synthetic artifact.',
                               ['Compose the requested text.'])['task_id']
    task = {'task_id': task_id, 'route': 'development', 'features': [], 'sources': [],
        'delivery': {'path': 'delivery.txt', 'translation_notes': 'Keep the authored text.'},
        'criteria': [{'id': 'meaning', 'strength': 'hard', 'text': 'The text describes an empty market.'}],
        'world_views': []}
    fixtures.task(root, task, focus='supporting-setting')
    write(root, 'task.json', task)
    write(root, 'delivery.txt', 'An empty market after the rain.\n')
    return {'root': root, 'settings': settings, 'task': task}, {}


class AuthoredContinuationFixture:
    """Completed, unpublished authored choices, privately copied per test."""

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, continuation)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        case, metadata = cases.CaseTemplate.for_test(
            self, Path(self.temp.name), continuation, self._case_template)
        self.root = case['root']
        self.choices_path = metadata['choices_path']
        self.choices = metadata['choices']

    def write(self, path, value):
        write(self.root, path, value)


class AuthoredRevisionFixture:
    """An open text task whose revision and delivery are still test operations."""

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, revision)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        case, _ = cases.CaseTemplate.for_test(
            self, Path(self.temp.name), revision, self._case_template)
        self.root = case['root']
        self.task = case['task']
        self.counter = 0

    def write(self, path, value):
        write(self.root, path, value)
