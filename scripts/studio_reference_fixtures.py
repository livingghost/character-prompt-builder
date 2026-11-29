"""Neutral, explicitly synthetic Studio identity fixtures for reference tests.

Only tests and executable examples import this module. Every approval names a
synthetic decision, and the synthetic transport performs no network request.
"""
from __future__ import annotations
import copy
import base64
from dataclasses import dataclass
import os
import tempfile
from unittest.mock import patch
from pathlib import Path

import execution_contract as c
import production_case_fixtures as fixture
import production_operations as workflow
import production_execution as execution
import production_fixtures
import studio_workspace as studio
import studio_reference
from test_production_execution import decisions


@dataclass
class AdoptionCase:
    """Synthetic data and operations, with no TestCase or test-method lifetime."""
    root: Path
    settings: object
    task: dict
    prepared_run: str
    candidate: str
    row: dict
    approval: dict

    @classmethod
    def from_case(cls, case):
        return cls(case['root'], case['settings'], case['task'], case['run'],
                   case['candidate'], case['row'], case['approval'])

    @property
    def run(self):
        return self.prepared_run

    def select(self, **changes):
        value = workflow.draft_selection(self.root, self.run, self.candidate)
        value.update({'reason': 'Synthetic delivery-only selection.', **changes})
        production_fixtures.selection(self.root, self.run, value)
        fixture.write(self.root / 'selection.json', value)
        return workflow.select(self.root, self.run, 'selection.json')

    def authorize_adoption(self):
        intent = workflow.adoption_intent(self.root, self.run, self.candidate,
            'robot', self.row['iteration_id'], self.approval)
        return production_fixtures.grant(self.root, self.run, intent)

    def adopt(self, token):
        return workflow.adopt(self.root, self.run, self.candidate, 'robot',
                              self.row['iteration_id'], 'approval.json', token)


class AdoptionTemplate:
    """Own reviewed candidates; each private Studio performs its own adoptions."""

    def __init__(self, owner, *, class_scope=False, companions=()):
        self.companions = tuple(companions)

        def build(base):
            reviewed = fixture.reviewed_adoption_case(base / 'studio', base / 'runtime')
            self.case = AdoptionCase.from_case(reviewed)
            companions = [{**reviewed_second(self.case, character), 'work_id': identity}
                          for character, identity in self.companions]
            return reviewed, {'companions': companions}

        if class_scope:
            self.template = fixture.CaseTemplate.for_class(owner, build)
        else:
            temporary = tempfile.TemporaryDirectory()
            owner.addCleanup(temporary.cleanup)
            base = Path(temporary.name)
            fixture._case_scope(owner, base)
            case, metadata = build(base)
            self.template = fixture.CaseTemplate(base, case, metadata)

    @classmethod
    def for_class(cls, owner, *, companions=()):
        return cls(owner, class_scope=True, companions=companions)

    def copy(self, owner):
        from catalog_retrieval import runtime
        temporary = tempfile.TemporaryDirectory()
        owner.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        fixture._case_scope(owner, base)
        case = copy.deepcopy(self.template.case)
        runtime.configure_pack_runtime(case['settings'])
        case['root'] = fixture.copy_studio(self.template.case['root'], base / 'studio')
        os.environ['CPB_READS_LEDGER'] = str(case['root'] / 'work/reads.jsonl')
        return AdoptionCase.from_case(case), copy.deepcopy(self.template.metadata['companions'])


def adopted_case(test, *, work_id: str = 'C01', template: AdoptionTemplate | None = None):
    """Adopt the reviewed candidate at its actual private Studio and sheet paths.

    A recorded adoption pins the sheet's absolute path. Copy only the reviewed
    precondition; selection, authorization and adoption run after the copy.
    Companion adoptions also belong to this private Studio.
    """
    method = getattr(type(test), getattr(test, '_testMethodName', ''), None)
    if template is None or getattr(method, 'cold_case', False):
        from reading_fixtures import cold_reading_content
        test.enterContext(cold_reading_content())
        companions = template.companions if template is not None else ()
        template = AdoptionTemplate(test, companions=companions)
    case, companions = template.copy(test)
    case.approval['continuity_decision']['character_id'] = work_id
    fixture.write(case.root / 'approval.json', case.approval)
    case.select(); case.adopt(case.authorize_adoption())
    for reviewed in companions:
        adopt_reviewed_second(case, reviewed, work_id=reviewed['work_id'])
    return case


def reviewed_second(case, character: str, *, pixels: bytes | None = None) -> dict:
    """Capture and review an independent synthetic image before selecting a sheet.

    This task has no reference-media bindings. Its original files, captured PNG
    and unselected review move together with the Studio; the sealed model pack
    retains its original runtime location.
    """
    root = case.root
    studio.add_character(root, character, 'general')
    task = copy.deepcopy(case.task)
    task['recording'].update(character=character, subject_map={'robot':character}, slot='base.front', sheet_panel=True)
    fixture.write(root / (character + '-task.json'), task)
    run = workflow.prepare(root, character + '-task.json')['run']
    import transport_synthetic
    original_send = transport_synthetic.send
    selected_pixels = c.read(root / case.row['result']['path']) if pixels is None else pixels
    def selected_response(*args, **kwargs):
        answer = original_send(*args, **kwargs)
        # The selected fixture bytes are captured before review and adoption.
        answer['data'][0]['data'] = base64.b64encode(selected_pixels).decode('ascii')
        return answer
    with patch.object(transport_synthetic, 'send', side_effect=selected_response):
        out = execution.execute(root, run, decisions_file=decisions(root, run))
    candidate = out['runs'][0]['candidates'][0]
    row = studio.read_iterations(studio.character_home(root, character))[0]
    review = workflow.draft_review(root, run, candidate)
    review.update(reviewer='Synthetic reviewer', observations=[{'evidence':'candidate','locator':{'kind':'whole'},
        'observation':'The local synthetic PNG exists.', 'interpretation':'Protocol fixture only.', 'limitations':['No visual quality or real user approval.']}], conclusion='Synthetic choice.')
    for check in review['checks']:
        check.update(verdict='pass', observation_indices=[0], reason='Synthetic authored assessment.')
    fixture.write(root / (character + '-review.json'), review)
    workflow.review(root, run, character + '-review.json')
    return {'character': character, 'run': run, 'candidate': candidate, 'row': row}


def adopt_reviewed_second(case, reviewed: dict, *, work_id: str) -> dict:
    """Select and adopt the copied review against the actual private sheet path."""
    root = case.root
    character, run = reviewed['character'], reviewed['run']
    candidate, row = reviewed['candidate'], reviewed['row']
    selection = workflow.draft_selection(root, run, candidate)
    selection['reason'] = 'Explicit synthetic selection.'
    production_fixtures.selection(root, run, selection)
    fixture.write(root / (character + '-selection.json'), selection)
    workflow.select(root, run, character + '-selection.json')
    approval = copy.deepcopy(case.approval)
    approval.update(character=character, iteration_id=row['iteration_id'], slot=row['slot'], image_sha256=row['result']['sha256'])
    approval['continuity_decision']['character_id'] = work_id
    filename = character + '-approval.json'; fixture.write(root / filename, approval)
    intent = workflow.adoption_intent(root, run, candidate, character, row['iteration_id'], approval)
    token = production_fixtures.grant(root, run, intent)
    workflow.adopt(root, run, candidate, character, row['iteration_id'], filename, token)
    return studio_reference.current_source(root, character, row['slot'])


def adopt_second(case, character: str, *, work_id: str, pixels: bytes | None = None) -> dict:
    """Generate, review and adopt another synthetic image in the current Studio."""
    reviewed = reviewed_second(case, character, pixels=pixels)
    return adopt_reviewed_second(case, reviewed, work_id=work_id)


def scope(binding_id: str = 'BIND-STUDIO') -> dict:
    return {'binding_id':binding_id, 'role':'identity', 'effective_story_range':{'from_order':0,'to_order':None},
            'visibly_supported_state':['identity-anchor'], 'unsupported_or_occluded_state':['current-clothing'],
            'intended_influence':['identity'], 'unsupported_assumptions':['Do not infer the current clothing from an identity reference.'],
            'review_dimensions':['identity']}


def reference_retrieval(root: Path, task: dict, prompt: str, references: dict) -> dict:
    """Record this synthetic author's reassessment of the exact scoped input text."""
    from model_rendition import resolve_reference_text
    from prompt_retrieval import settle_retrieval_record
    from reference_delivery import bindings
    scopes = bindings(references['transport_mode'], references['selected_references'], references.get('single_board'))
    actual = resolve_reference_text(prompt, scopes)['text']
    record = c.load(root / task['generation']['retrieval_record'])
    return settle_retrieval_record(record, prompt=actual, plot=c.load(root / task['generation']['plot']))


def reference_task(case) -> tuple[str, dict]:
    """Author one ordinary Production task using the exact newly supported source."""
    from generation_references import prepare_references
    from production_identity import reference_id
    from request_validation_fixtures import fixture_validation
    root = case.root
    source = studio_reference.current_source(root, 'robot', case.row['slot'])
    work_id = case.approval['continuity_decision']['character_id']
    refs = prepare_references([{'role':'identity','source':source,
        'subject_uses':[{'subject_id':work_id,'use':'identity','priority':0}]}],
        model=fixture.MODEL_ID, output_dir=root/'prepared-studio-refs')
    fixture.write(root/'studio-references.json', refs)
    task = copy.deepcopy(case.task)
    reference = reference_id(refs['selected_references'][0])
    address = 'Image {{reference:' + reference + ':attachment_number}}'
    if refs['transport_mode'] == 'single-board':
        address += ' at rectangle (left, top, width, height) {{reference:' + reference + ':region}}'
    prompt = (root / task['delivery']['path']).read_text(encoding='utf-8')
    prompt += ' Use ' + address + ' for {{reference:' + reference + ':controls}}.'
    task['delivery']['path'] = 'reference-prompt.txt'
    fixture.write(root / task['delivery']['path'], prompt)
    fixture.write(root / 'reference-retrieval.json', reference_retrieval(root, task, prompt, refs))
    task['generation']['retrieval_record'] = 'reference-retrieval.json'
    task['criteria'].append({'id':'adopted-identity','strength':'hard','evidence':'image',
        'text':'Compare the whole recurring subject with the complete adopted identity image, '
               'including its visible definitions and relations within the scene evidence limits.',
        'identity_review':[work_id],
        'identity_bindings':[{'source':'reference:'+reference,'subject_ids':[work_id],'selectors':[''],
            'treatment':'preserve',
            'reason':'This synthetic trial uses the adopted image as its original identity source; '
                     'the assigned reference scope still excludes current clothing.',
            'carriers':[{'kind':'reference','reference':reference,'use':'identity'}],'variation':None}],
                                'origin': {'kind': 'user-request'}, 'observation': {'scope': 'observable'}})
    task['recording'].update(slot='scene.result', sheet_panel=False, subject_map={work_id:'robot'})
    task['generation'].update(references='studio-references.json', production_spec='reference-spec.json',
        request_validation='reference-validation.json', continuity={work_id:'recurring'})
    spec = c.load(root/'spec.json'); spec['render_intent']['execution_mode'] = 'reference-guided'
    spec['subjects'][0]['id'] = work_id
    spec['subjects'][0]['identity'] = [
        'The synthetic recurring subject retains the complete adopted identity from its assigned source image.']
    fixture.write(root/'reference-spec.json', spec)
    fixture.write(root/'reference-validation.json', fixture_validation(root,fixture.MODEL_ID,reference_mode='authored-rendition',service='synthetic'))
    production_fixtures.bind_work_basis(root, task, focus='character')
    fixture.write(root/'reference-task.json', task)
    return 'reference-task.json', source
