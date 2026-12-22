#!/usr/bin/env python3
"""Record or check an independent picture exercise outside production."""
from __future__ import annotations

import json
from pathlib import Path

import execution_contract as c
import operation_context
from production_diagnostics import ProductionError


FIELDS = ('unrelated_request', 'prompt', 'reading')


def _record(texts: dict) -> dict:
    for key in FIELDS:
        c.text(texts[key], key)
    return {'artifact_type': 'picture-conception', **texts, 'sha256': c.content_id(texts)}


def check(path: Path) -> dict:
    """Check the exact three texts against the recorded digest."""
    try:
        value = c.load(path)
        c.exact(value, {'artifact_type', *FIELDS, 'sha256'}, 'picture exercise')
        expected = _record({key: value[key] for key in FIELDS})
        if value != expected:
            raise ValueError('The record type or SHA-256 differs from the expected value.')
        return value
    except (ValueError, OSError) as error:
        raise ProductionError('INPUT_CONSISTENCY_ERROR', str(error), phase='authoring', file=str(path),
                              required_action='Check the original exercise file. To keep revised text, '
                                              'run record with a new --out path.') from error


def _text(path: Path, option: str) -> str:
    try:
        raw = c.read_input_bytes(path) if option == '--reading' else c.read(path)
        return c.text(raw.decode('utf-8'), option)
    except (ValueError, OSError) as error:
        raise ProductionError('INPUT_SCHEMA_INVALID', str(error), phase='authoring', option=option,
                              file=str(path), required_action=f'Supply nonempty UTF-8 text for {option}.') from error


def record(request: Path, prompt: Path, reading: Path, out: Path) -> tuple[dict, str]:
    """Publish once. An identical retry can recover the original receipt."""
    value = _record({'unrelated_request': _text(request, '--request'),
                     'prompt': _text(prompt, '--prompt'), 'reading': _text(reading, '--reading')})
    try:
        c.atomic(out, c.encoded(value))
    except FileExistsError:
        if check(out) != value:
            raise ProductionError('OUTPUT_ALREADY_EXISTS', 'The output holds a different exercise.',
                                  phase='output', file=str(out), option='--out',
                                  required_action='Choose a new --out to keep both exercises.')
        return value, 'unchanged'
    return value, 'created'


def main() -> int:
    parser = operation_context.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    save = commands.add_parser('record', help='Keep the request, first prompt and readback in one local file.',
        description='Save an independent exercise. Identical retries leave the original file unchanged.')
    save.add_argument('--request', type=Path, required=True, help='UTF-8 practice brief unrelated to production.')
    save.add_argument('--prompt', type=Path, required=True, help='First UTF-8 prompt before feedback.')
    save.add_argument('--reading', type=Path, required=True,
                      help='UTF-8 description of the picture the prompt conveys. Use - to read standard input.')
    save.add_argument('--out', type=Path, required=True, help='New JSON record. A different record is kept.')
    verify = commands.add_parser('check', help='Compare the texts with their saved SHA-256.',
        description='Check the record fields and digest. The author judges the picture.')
    verify.add_argument('file', type=Path, help='Saved picture exercise JSON.')
    args = parser.parse_args()
    if args.command == 'record':
        path = args.out
        value, state = record(args.request, args.prompt, args.reading, path)
    else:
        path = args.file
        value, state = check(path), 'verified'
    print(json.dumps({'ok': True, 'file': str(path), 'state': state, 'sha256': value['sha256']}))
    return 0


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(operation_context.run_cli(main))
