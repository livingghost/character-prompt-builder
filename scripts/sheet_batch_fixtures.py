"""Owned, unpublished sheet-batch preconditions for synthetic workflow tests."""
from __future__ import annotations

from pathlib import Path
import tempfile

import execution_contract as c
import production_case_fixtures as fixtures
import sheet_batch as batch


def single_panel(base: Path) -> tuple[dict, dict]:
    case = fixtures.create(base / 'studio', base / 'runtime')
    root = case['root']
    task = c.load(root / 'task.json')
    task['recording'].update(slot='canon.primary', sheet_panel=True, subject_map={'robot': 'robot'})
    fixtures.write(root / 'task.json', task)
    sheet = 'characters/robot/sheet/sheet-data.json'
    manifest = {'requests': [{'request_id': 'canon.primary', 'resolved_slot_id': 'canon.primary',
        'result_file': 'anchor.png', 'target': {'generation_w': 32, 'generation_h': 32},
        'generation_stage': 1, 'required_accepted_reference_results': []}]}
    fixtures.write(root / 'panel-fill-requests.json', manifest)
    plan = {'artifact_type': 'sheet-fill-plan', 'manifest': 'panel-fill-requests.json',
        'sheet': sheet, 'results': 'model-fill/results',
        'panels': [{'request_id': 'canon.primary', 'task': 'task.json', 'references': []}]}
    fixtures.write(root / 'batch-plan.json', plan)
    batch.initialize(root, 'batch-plan.json', 'batch.json')
    return case, {'sheet': sheet, 'manifest': manifest, 'plan': plan}


class SinglePanelFixture:
    """Copy the open batch; prepare, dispatch, redo and adoption stay per test."""

    @classmethod
    def setUpClass(cls):
        cls._case_template = fixtures.CaseTemplate.for_class(cls, single_panel)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case, metadata = fixtures.CaseTemplate.for_test(
            self, Path(self.temp.name), single_panel, self._case_template)
        self.root = self.case['root']
        self.sheet = self.root / metadata['sheet']
        self.manifest = metadata['manifest']
        self.plan = metadata['plan']
