#!/usr/bin/env python3
"""Exercise a real-image review -> scoped repair -> fresh run through the CLI.

Synthetic pixels and explicit synthetic authority demonstrate processing only.
They do not measure character performance, model quality or user acceptance.
Every text file it writes is UTF-8 with LF line ends, so the synthetic host
receives the same exact prompt bytes on every platform.
"""
from __future__ import annotations
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SKILL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILL / 'scripts'))
import production_fixtures as fixture
import execution_contract as contract
import request_scope
from io_budget import environment_seconds
from PIL import Image, ImageDraw


def run(out: Path) -> dict:
    if out.exists():
        raise ValueError('choose a new output directory')
    out.mkdir(parents=True)
    log = []
    def text(name, value):
        (out / name).write_text(value, encoding='utf-8', newline='\n')
    def write(name, value):
        text(name, json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    def command(script, *args, parse=True):
        argv = [sys.executable, '-B', str(SKILL / 'scripts' / script), *map(str, args)]
        result = subprocess.run(argv, cwd=out, capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
                                timeout=environment_seconds('EXAMPLE_COMMAND_TIMEOUT_SECONDS'))
        log.append({'argv': argv, 'returncode': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr})
        write('commands.json', log)
        if result.returncode:
            raise ValueError(result.stdout + result.stderr)
        return json.loads(result.stdout) if parse else result.stdout
    def workflow(rid, operation, *args):
        return command('production_workflow.py', operation, '--root', out, '--run', rid, *args)
    def authorize(rid, intent):
        n = len(log); ip = f'intent-{n}.json'; rp = f'authorization-{n}.json'
        write(ip, intent)
        request = workflow(rid, 'draft-authorization', '--grant', 'fixture-grant', '--intent', ip, '--out', rp)
        request['reason'] = 'Explicit synthetic fixture instruction; no user consent or paid generation is claimed.'
        if request.get('request_decision') is not None:
            request['request_decision']['case'] = 'diagnostic' if rid == first else 'central-repair'
            fixture.assess_rendition(request['request_decision']['rendition_review'])
        write(rp, request)
        return workflow(rid, 'authorize', '--file', rp)['sha256']
    command('work_ledger.py', '--studio', out, 'begin', '--goal', 'Synthetic localized image repair',
            '--step', 'observe', '--step', 'repair', parse=False)
    task_id = json.loads((out / 'work/current.json').read_text(encoding='utf-8'))['task_id']
    text('brief.txt', 'Processing fixture: a central region must differ from the surrounding field. No cast, story or audience claim.\n')
    fixture.current_request(out, (out / 'brief.txt').read_text(encoding='utf-8'))
    text('delivery.txt', 'Use an unbroken field for the initial diagnostic fixture.\n')
    task = {'task_id': task_id, 'route': 'development', 'features': [], 'execution': 'external',
            'sources': [{'id': 'brief', 'path': 'brief.txt', 'role': 'world', 'disposition': 'applied',
                         'locator': 'whole', 'reason': 'Explicit synthetic processing requirement.'}],
            'delivery': {'path': 'delivery.txt',  'translation_notes': 'Only selected expression instructions.'},
            'criteria': [{'id': 'region', 'strength': 'hard', 'text': 'Actual central and peripheral pixels differ.'}],
            'world_views': []}
    fixture.task(out, task, artifact='image', execution='external', focus='supporting-setting')
    fixture.external_image_input(out, task)
    task['criteria'][0]['evidence'] = 'image'
    task['direction'].update(purpose='Demonstrate a scoped correction from an actual failed image observation.',
        intended_effect='A distinct central region, measured only as a synthetic pixel condition.', basis=['brief'])
    task['direction']['decisions'] = [{'id': 'expression', 'basis': ['brief'],
        'expression': 'An uninterrupted field.',
        'realization': {'method': 'authored raster composition', 'instructions': 'Fill the whole image uniformly.',
                        'capability_source': None, 'limitations': ['No temporal behavior or audience effect tested.']},
        'note': 'A deliberately failing initial diagnostic fixture.', 'criteria': ['region'],
        'depends_on': [], 'deviations': []}]
    write('task.json', task)
    first_input = command('production_workflow.py', 'prepare', '--root', out, '--task', 'task.json')
    first = first_input['run']
    consumers = {first: first_input['consumer']}
    consumer = contract.load(Path(consumers[first]))
    diagnostic_scope = request_scope.build_external_case(consumer['image_input'],
        recipient='synthetic raster fixture', identifier='diagnostic',
        productions=[task['production_id']], variations={}, review_criteria=[])
    repair_scope = copy.deepcopy(diagnostic_scope)
    repair_scope['id'] = 'central-repair'
    repair_scope['fixed']['prompt'] = 'Change only the central image region.\n'
    text('repair-authority-basis.txt',
        'Synthetic delegation: prepare and send the initial diagnostic and its central-region repair '
        'to the local synthetic raster fixture, then review and select the repaired result. '
        'The two exact prompts are "Use an unbroken field for the initial diagnostic fixture." '
        'and "Change only the central image region.", each followed by one LF newline. '
        'Keep the prepared production, model, request contract, recipient and one-output count; '
        'supply no reference images. This fixture is not real user consent.\n')
    authority = contract.load(out / task['authority'])
    authority['evidence'] = {'path': 'repair-authority-basis.txt', 'locator': 'whole'}
    authority['grants'][0].update(mode='delegated',
        operations=['direction', 'edit', 'submit', 'select'],
        targets=['purpose', 'delivery', 'decision:expression'],
        request_scope={'plan': authority['evidence'], 'cases': [diagnostic_scope, repair_scope]})
    write(task['authority'], authority)
    current = workflow(first, 'status')['runs'][0]['authority']
    command('production_workflow.py', 'authority-import', '--root', out,
            '--file', task['authority'], '--expected-event', current['event_sha256'])
    def capture_and_review(rid, filename, corrected):
        intent = workflow(rid, 'handoff-intent', '--recipient', 'synthetic raster fixture', '--method', 'manual')
        workflow(rid, 'handoff', '--recipient', 'synthetic raster fixture', '--method', 'manual',
                 '--authorization', authorize(rid, intent))
        intent = workflow(rid, 'external-intent', '--count', '1')
        workflow(rid, 'claim-external', '--count', '1', '--authorization', authorize(rid, intent))
        consumer = json.loads(Path(consumers[rid]).read_text(encoding='utf-8'))
        request = consumer['image_input']['external_request']['request']
        expected = ('Change only the central image region.\n' if corrected
                    else 'Use an unbroken field for the initial diagnostic fixture.\n')
        if request['prompt'] != expected or request['count'] != 1:
            raise ValueError('the fixture host received an unsupported exact request')
        write(filename + '.call.json', {'synthetic_host': True, 'request': request})
        image = Image.new('RGB', (32, 24), (64, 64, 64))
        if request['prompt'] == 'Change only the central image region.\n':
            ImageDraw.Draw(image).rectangle((12, 8, 19, 15), fill=(192, 192, 192))
        image.save(out / filename)
        candidate = workflow(rid, 'capture', '--artifact', filename,
            '--note', 'Actual local synthetic host output from the recorded request; not model artwork.')
        write(filename + '.response.json', {'synthetic_host': True, 'status': 'completed',
            'file': filename, 'sha256': contract.sha256_file(out / filename), 'cost': None})
        workflow(rid, 'receive-external', '--response', filename + '.response.json', '--artifact', filename,
                 '--call', filename + '.call.json', '--request-pointer', '["request"]',
                 '--cost-pointer', '["cost"]', '--reason',
                 'The local fixture host produced this PNG from its exact recorded input; no provider or billing claim.')
        rp = filename + '.review.json'
        workflow(rid, 'draft-review', '--candidate', candidate['sha256'], '--out', rp)
        review = json.loads((out / rp).read_text(encoding='utf-8'))
        with Image.open(out / filename) as actual:
            center, corner = actual.getpixel((16, 12)), actual.getpixel((0, 0))
        verdict = 'pass' if center != corner else 'fail'
        review.update(reviewer=fixture.ACTOR,
            observations=[{'evidence': 'candidate', 'locator': {'kind': 'image-region', 'x': 0, 'y': 0, 'width': 1, 'height': 1},
                           'observation': f'Center pixel {center}; peripheral pixel {corner}.',
                           'interpretation': 'The declared contrast condition is ' + ('present.' if corrected else 'absent.'),
                           'limitations': ['Pixel processing only; no aesthetic, character or audience claim.']}],
            conclusion='Located synthetic processing observation; not user approval.')
        review['checks'][0].update(verdict=verdict, observation_indices=[0], reason='Compare the actual captured pixels.')
        fixture.cite_failed_requests(out, rid, review)
        if not corrected:
            review['repairs'] = [{'id': 'separate-region', 'decisions': ['expression'], 'observation_indices': [0],
                                  'operation': 'Local raster composition edit.', 'targets': ['delivery', 'decision:expression'],
                                  'reason': 'The actual image lacks the explicitly required pixel distinction.'}]
        write(rp, review)
        workflow(rid, 'review', '--file', rp)
        return candidate
    initial = capture_and_review(first, 'initial.png', False)
    revised = copy.deepcopy(task)
    revised['direction']['decisions'][0].update(expression='A differentiated central area.',
        note='The actual initial artifact failed the declared contrast check.')
    revised['direction']['decisions'][0]['realization']['instructions'] = 'Change only the central region.'
    revised['delivery']['path'] = 'revised-delivery.txt'
    text('revised-delivery.txt', 'Change only the central image region.\n')
    fixture.external_image_input(out, revised)
    write('revised-task.json', revised)
    intent = workflow(first, 'revision-intent', '--task', 'revised-task.json', '--candidate', initial['sha256'], '--repair', 'separate-region')
    child_input = workflow(first, 'revise', '--task', 'revised-task.json', '--candidate', initial['sha256'], '--repair', 'separate-region',
                           '--authorization', authorize(first, intent))
    child = child_input['run']
    consumers[child] = child_input['consumer']
    final = capture_and_review(child, 'revised.png', True)
    choice = workflow(child, 'draft-selection', '--candidate', final['sha256'], '--out', 'selection.json')
    choice.update(selector=fixture.ACTOR, reason='Select only the demonstrated fixture deliverable; no canon adoption.')
    write('selection.json', choice)
    intent = workflow(child, 'selection-intent', '--file', 'selection.json')
    choice['authorization'] = authorize(child, intent)
    write('selection.json', choice)
    workflow(child, 'select', '--file', 'selection.json')
    workflow(child, 'complete')
    for index in (1, 2):
        command('work_ledger.py', '--studio', out, 'step', index, parse=False)
    command('work_ledger.py', '--studio', out, 'finish', '--run', child, parse=False)
    resumed = workflow(child, 'resume')
    result = {'ok': resumed['ok'] and resumed['runs'][0]['task_disposition'] == 'completed' and resumed['runs'][0]['next_action'] is None, 'parent': first, 'run': child,
              'commands': len(log), 'fixture_only': True, 'network_calls': 0}
    write('result.json', result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='New directory that keeps the example and its records.')
    parser.add_argument('--check', action='store_true',
                        help='Run the example in a temporary directory and exit 1 unless it completes.')
    args = parser.parse_args()
    if args.check:
        with tempfile.TemporaryDirectory(prefix='synthetic-repair-example-') as folder:
            result = run(Path(folder).resolve() / 'example')
    elif args.out:
        result = run(args.out.absolute())
    else:
        parser.error('Use --out or --check.')
    print(json.dumps(result, indent=2))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(main())
