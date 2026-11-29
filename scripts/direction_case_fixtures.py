"""Open external-work preconditions, independently owned by each test class."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile

import execution_contract as c
import production_case_fixtures as cases
import production_fixtures as fixtures


def decision(ident='expression', basis=None):
    return {'id': ident, 'basis': basis or [],
        'expression': 'Hold attention through stillness.',
        'realization': {'method': 'authored image', 'instructions': 'Keep the sparse field and quiet interval.',
            'capability_source': None, 'limitations': ['Appearance must be observed in the result.']},
        'note': 'The declared purpose favors persistence.',
        'criteria': ['read'], 'depends_on': [], 'deviations': []}


def external_task(base: Path) -> tuple[dict, dict]:
    from catalog_retrieval import runtime
    import work_ledger

    runtime.configure_pack_runtime(None)
    settings = runtime.selected_pack_settings()
    root = base / 'studio'
    root.mkdir()
    os.environ['CPB_READS_LEDGER'] = str(root / 'work/reads.jsonl')
    entry = work_ledger.begin(root, 'Synthetic complete production loop', ['prepare', 'deliver'])
    (root / 'brief.md').write_bytes(b'A deliberately held abstract field. PRIVATE DOSSIER.\n')
    (root / 'delivery.txt').write_bytes(b'Keep the sparse field.\n')
    task = {'task_id': entry['task_id'], 'route': 'development', 'features': [], 'execution': 'external',
        'sources': [{'id': 'brief', 'path': 'brief.md', 'role': 'design', 'disposition': 'applied',
            'locator': 'whole', 'reason': 'Declared fixture purpose.'}],
        'delivery': {'path': 'delivery.txt', 'translation_notes': 'Use the selected expression.'},
        'criteria': [{'id': 'read', 'strength': 'hard', 'text': 'The intended field is observable.'}],
        'world_views': []}
    fixtures.task(root, task, artifact='image', execution='external', focus='supporting-setting')
    fixtures.external_image_input(root, task)
    task['criteria'][0]['evidence'] = 'image'
    task['direction']['decisions'] = [decision(basis=['brief'])]
    (root / 'task.json').write_bytes(c.encoded(task))
    return {'root': root, 'settings': settings, 'task': task}, {}


class ExternalLifecycleFixture:
    """An independent open task; every publication and external effect is tested."""

    @classmethod
    def setUpClass(cls):
        cls._case_template = cases.CaseTemplate.for_class(cls, external_task)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        case, _ = cases.CaseTemplate.for_test(
            self, Path(self.temporary.name), external_task, self._case_template)
        self.root, self.task = case['root'], case['task']

    def write(self, name, data):
        raw = data if isinstance(data, bytes) else c.encoded(data)
        (self.root / name).write_bytes(raw)
