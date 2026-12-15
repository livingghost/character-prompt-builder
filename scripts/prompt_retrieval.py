#!/usr/bin/env python3
"""Initialize, resolve and settle a prompt retrieval record (`schemas/prompt-retrieval-record.schema.json`).

Catalog and vocabulary commands given `--record` append actual investigations.
Each element names a construction question. Model-bound tag wording separately
requires real dictionary searches and resolved vocabulary choices in this record.
Descriptive input can retain an empty construction record when no inquiry is needed."""
from __future__ import annotations
import operation_context as _operation_context

import argparse
import hashlib
import re
import json
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schemas" / "prompt-retrieval-record.schema.json"

ARTIFACT_TYPE = "prompt-retrieval-record"
OUTCOMES = ("adopted", "composed", "unused")


MARK_HINT = ("mark it with --adopted ID (repeat for each selected record), "
             "--composed TEXT and --reason TEXT, or --unused REASON; "
             "use --marks-json or --marks-file to record several authored decisions together")


def _string_list(value: Any, label: str, field: str, errors: list[str], *, required: bool) -> list[str]:
    if value is None:
        if required:
            errors.append(f"{label}: {field} is required")
        return []
    if not isinstance(value, list):
        errors.append(f"{label}: {field} must be an array")
        return []
    if required and not value:
        errors.append(f"{label}: {field} must not be empty")
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            errors.append(f"{label}: {field}[{index}] must be a non-empty string")
            continue
        items.append(item)
    return items


def validate_prompt_retrieval_record(value: Any) -> dict[str, Any]:
    """Check completed investigations and count their actual outcomes."""

    errors: list[str] = []
    adopted = 0
    composed = 0
    unused = 0
    element_names: list[str] = []

    if not isinstance(value, dict):
        return {"ok": False, "errors": ["record root must be an object"],
                "elements": 0, "adopted": 0, "composed": 0, "unused": 0}
    if value.get("artifact_type") != ARTIFACT_TYPE:
        errors.append(f"artifact_type must be {ARTIFACT_TYPE!r}, got {value.get('artifact_type')!r}")
    unknown = sorted(set(value) - {"artifact_type", "elements", "pack_state", "settled", "context", "vocabulary"})
    if unknown:
        errors.append(f"record has unknown keys: {unknown}")
    if "settled" in value and not isinstance(value["settled"], bool):
        errors.append("settled must be a boolean")
    context = value.get("context")
    if context is not None:
        if not isinstance(context, dict) or set(context) != {"prompt_sha256", "plot_content_sha256"}:
            errors.append("context must bind prompt_sha256 and plot_content_sha256")
        else:
            for key, digest in context.items():
                if key == 'plot_content_sha256' and digest is None:
                    continue
                if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    errors.append(f"context.{key} must be a SHA-256 digest")
    if value.get("settled") is True and context is None:
        errors.append("a settled retrieval record requires its context")
    pack_state = value.get("pack_state")
    if pack_state is not None and (not isinstance(pack_state, str) or not pack_state.strip()):
        errors.append("pack_state must be a non-empty string when present")
    if "vocabulary" in value:
        from state_protocol import read_schema, validate_against_schema
        vocabulary_schema = read_schema(ROOT / 'schemas/prompt-vocabulary-selection.schema.json')
        errors.extend('vocabulary: ' + error for error in validate_against_schema(value['vocabulary'], vocabulary_schema))

    entries = value.get("elements")
    if not isinstance(entries, list):
        errors.append("elements must be an array")
        entries = []

    for index, entry in enumerate(entries):
        name = entry.get("element") if isinstance(entry, dict) else None
        named = isinstance(name, str) and bool(name.strip())
        label = f"element {name!r}" if named else f"elements[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{label} must be an object")
            continue
        unknown = sorted(set(entry) - {
            "element", "queries", "inspected_records", "outcome",
            "adopted_records", "composed_wording", "reason",
        })
        if unknown:
            errors.append(f"{label} has unknown keys: {unknown}")

        if not named:
            errors.append(f"{label}: element must be a non-empty string")
        else:
            if name in element_names:
                errors.append(f"elements[{index}] repeats {name!r}")
            element_names.append(name)

        queries = _string_list(entry.get("queries"), label, "queries", errors, required=False)
        inspected = _string_list(entry.get("inspected_records"), label, "inspected_records", errors, required=False)
        for field in ("queries", "inspected_records"):
            if field in entry and entry[field] is None:
                errors.append(f"{label}: {field} must be an array")
        if not queries and not inspected:
            errors.append(f"{label}: an investigation requires a query or an inspected record")

        outcome = entry.get("outcome")
        if outcome is None:
            errors.append(f"{label} has no outcome; {MARK_HINT}")
            continue
        if outcome not in OUTCOMES:
            errors.append(f"{label}: outcome must be one of {OUTCOMES!r}, got {outcome!r}")
            continue
        if outcome == "adopted":
            adopted += 1
            records = _string_list(entry.get("adopted_records"), label, "adopted_records", errors, required=True)
            if len(set(records)) != len(records):
                errors.append(f"{label}: adopted_records repeats a record")
            missing = [record for record in records if record not in inspected]
            if missing:
                errors.append(f"{label}: adopted records were not inspected: {missing}")
            for absent in ("composed_wording", "reason"):
                if absent in entry:
                    errors.append(f"{label}: {absent} does not belong to an adopted outcome")
        elif outcome == "composed":
            composed += 1
            for required_key in ("composed_wording", "reason"):
                item = entry.get(required_key)
                if not isinstance(item, str) or not item.strip():
                    errors.append(f"{label}: {required_key} is required when outcome is 'composed'")
            if "adopted_records" in entry:
                errors.append(f"{label}: adopted_records does not belong to a composed outcome")
        else:
            unused += 1
            if not isinstance(entry.get("reason"), str) or not entry["reason"].strip():
                errors.append(f"{label}: reason is required when outcome is 'unused'")
            for absent in ("adopted_records", "composed_wording"):
                if absent in entry:
                    errors.append(f"{label}: {absent} does not belong to an unused outcome")

    return {
        "ok": not errors,
        "errors": errors,
        "elements": len(entries),
        "adopted": adopted,
        "composed": composed,
        "unused": unused,
    }


def load_prompt_retrieval_record(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    report = validate_prompt_retrieval_record(value)
    if not report["ok"]:
        raise ValueError(
            f"prompt retrieval record is invalid: {path}: " + "; ".join(report["errors"])
        )
    return report


def initialize_record(path: Path) -> dict[str, Any]:
    """Create an empty investigation record without replacing existing work."""
    from execution_contract import atomic
    value = {"artifact_type": ARTIFACT_TYPE, "elements": []}
    raw = (json.dumps(value, indent=2) + "\n").encode("utf-8")
    try:
        atomic(path, raw)
    except FileExistsError as exc:
        raise ValueError(f"retrieval record already exists and is kept: {path}") from exc
    return value


def retrieval_context(prompt: str, plot: dict[str, Any] | None) -> dict[str, str | None]:
    from prompt_plot import content_sha256
    return {
        "prompt_sha256": hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest(),
        "plot_content_sha256": content_sha256(plot) if plot is not None else None,
    }


def settle_retrieval_record(value: Any, *, prompt: str, plot: dict[str, Any] | None = None) -> dict[str, Any]:
    """Explicit authoring operation; never called implicitly by generation."""
    report = validate_prompt_retrieval_record(value)
    if not report["ok"]:
        raise ValueError("invalid retrieval record: " + "; ".join(report["errors"]))
    from prompt_plot import validate_prompt_plot
    if plot is not None:
        plot_report = validate_prompt_plot(plot)
        if not plot_report["ok"]:
            raise ValueError("invalid retrieval plot: " + "; ".join(plot_report["errors"]))
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("retrieval needs a non-empty authored prompt")
    result = json.loads(json.dumps(value))
    result["settled"] = True
    result["context"] = retrieval_context(prompt, plot)
    return result


def _draft(path: Path, pack_state: str | None) -> dict[str, Any]:
    value = (json.loads(path.read_text(encoding="utf-8")) if path.exists()
             else {"artifact_type": ARTIFACT_TYPE, "elements": []})
    if not isinstance(value, dict) or value.get("artifact_type") != ARTIFACT_TYPE or not isinstance(value.get("elements"), list):
        raise ValueError(f"not a prompt retrieval record: {path}")
    if value.get("settled"):
        raise ValueError(f"{path} is settled; record new lookups in a new file")
    if pack_state is not None and value.setdefault("pack_state", pack_state) != pack_state:
        raise ValueError(f"the pack runtime changed since {path} began; repeat retrieval into a new record")
    return value


def check_recordable(path: Path, pack_state: str | None) -> None:
    """Refuse before a lookup runs when its result could not be recorded."""
    _draft(path, pack_state)


def record_lookups(path: Path, lookups: Sequence[tuple[str, Sequence[str], Sequence[str]]], *,
                   pack_state: str | None = None) -> dict[str, Any]:
    """Append actual lookup evidence and reopen each investigated question's outcome."""
    value = _draft(path, pack_state)
    for element, queries, inspected in lookups:
        if not isinstance(element, str) or not element.strip():
            raise ValueError("a recorded lookup needs a non-empty element name")
        entry = next((item for item in value["elements"] if item.get("element") == element), None)
        if entry is None:
            entry = {"element": element, "queries": [], "inspected_records": []}
            value["elements"].append(entry)
        for field in ("outcome", "adopted_records", "composed_wording", "reason"):
            entry.pop(field, None)
        for field, items in (("queries", queries), ("inspected_records", inspected)):
            for item in items:
                if item not in entry.setdefault(field, []):
                    entry[field].append(item)
    from pack_manager import atomic_write_json
    atomic_write_json(path, value)
    return value


def begin_lookups(path: Path, elements: Sequence[str], *, pack_state: str | None = None) -> dict[str, Any]:
    """Keep requested questions incomplete if their lookup cannot finish."""
    return record_lookups(path, [(element, (), ()) for element in elements], pack_state=pack_state)


def record_lookup(path: Path, element: str, *, queries: Sequence[str] = (),
                  inspected: Sequence[str] = (), pack_state: str | None = None) -> dict[str, Any]:
    """Append the queries and inspected records one lookup actually ran."""
    return record_lookups(path, [(element, queries, inspected)], pack_state=pack_state)


def mark_outcome(value: Any, element: str, *, adopted: str | Sequence[str] = (),
                 composed: str | None = None, reason: str | None = None,
                 unused: str | None = None) -> dict[str, Any]:
    """Record selected knowledge, authored wording or an unused investigation.

    A mark states the element's whole decision, so it replaces an earlier mark."""
    if not isinstance(value, dict) or value.get("settled"):
        raise ValueError("mark outcomes on an unsettled retrieval record")
    if not isinstance(element, str) or not element.strip():
        raise ValueError("element must be a non-empty string")
    if isinstance(adopted, str):
        adopted = [adopted]
    if not isinstance(adopted, (list, tuple)) or any(
            not isinstance(record, str) or not record.strip() for record in adopted):
        raise ValueError("adopted must contain only non-empty inspected record IDs")
    entries = value.get("elements")
    if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
        raise ValueError("retrieval record elements must be an array of objects")
    entry = next((item for item in entries if item.get("element") == element), None)
    if entry is None:
        raise ValueError(f"no recorded lookup for element {element!r}")
    records = list(dict.fromkeys(adopted))
    if records and composed is None and reason is None and unused is None:
        missing = [record for record in records if record not in entry.get("inspected_records", [])]
        if missing:
            raise ValueError(f"not inspected for element {element!r}: {missing}; "
                             "search or inspect with --record first")
        entry.pop("composed_wording", None)
        entry.pop("reason", None)
        entry.update(outcome="adopted", adopted_records=records)
    elif (not records and isinstance(composed, str) and composed.strip()
          and isinstance(reason, str) and reason.strip() and unused is None):
        entry.pop("adopted_records", None)
        entry.update(outcome="composed", composed_wording=composed, reason=reason)
    elif not records and composed is None and reason is None and isinstance(unused, str) and unused.strip():
        entry.pop("adopted_records", None)
        entry.pop("composed_wording", None)
        entry.update(outcome="unused", reason=unused)
    else:
        raise ValueError(MARK_HINT)
    return value


def require_settled_retrieval_record(value: Any) -> dict[str, Any]:
    """Check required retrieval structure before final model text is available."""
    report = validate_prompt_retrieval_record(value)
    if not report["ok"]:
        raise ValueError("generation requires a valid retrieval record: " + "; ".join(report["errors"]))
    if value.get("settled") is not True:
        raise ValueError("generation requires a settled retrieval record")
    return report


def require_settled_retrieval(value: Any, *, prompt: str, plot: dict[str, Any] | None = None) -> dict[str, Any]:
    """Check an authored record's binding, including immutable past artifacts.

    This checks construction provenance, not eligibility for a new model request.
    """
    report = require_settled_retrieval_record(value)
    if value.get("context") != retrieval_context(prompt, plot):
        raise ValueError("retrieval record belongs to a different prompt or plot; repeat affected retrieval and settle explicitly")
    return report


def require_generation_retrieval(value: Any, *, prompt: str, plot: dict[str, Any] | None = None,
                                 model_record: dict, negative: str = '',
                                 syntax: str = 'literal') -> dict[str, Any]:
    if value is None:
        from model_prompt_input import resolve_prompt_input
        mode = resolve_prompt_input(model_record)['mode']
        if mode == 'none':
            raise ValueError('the selected model has no text prompt surface')
        if mode == 'tag-based':
            raise ValueError('tag-based input requires dictionary search and vocabulary selection for the current prompt')
        return {'ok': True, 'vocabulary_searched': False}
    report = require_settled_retrieval(value, prompt=prompt, plot=plot)
    from prompt_vocabulary_selection import require_for_model
    selection = require_for_model(value, prompt=prompt, negative=negative,
                                  model_record=model_record, syntax=syntax)
    report['vocabulary_searched'] = selection is not None
    return report


def resolve_selected_model(model: str | None, model_file: Path | None) -> dict | None:
    """Resolve an authoring target; a supplied record is not an execution override."""
    if model and model_file:
        raise ValueError('select --model or --model-file, not both')
    if model:
        from generation_references import resolve_model_record
        _, record = resolve_model_record(model)
    elif model_file:
        record = json.loads(model_file.read_text(encoding='utf-8'))
    else:
        return None
    from model_prompt_input import resolve_prompt_input
    resolve_prompt_input(record)
    if not isinstance(record.get('id'), str) or not record['id'].strip():
        raise ValueError('a selected model record requires its exact id')
    return record


def settlement_action(args, runtime) -> dict:
    """Offer a complete continuation for the exact wording just searched."""
    from cli_invocation import python_argv, shown
    from pack_runtime_cli import has_pack_runtime_arguments
    from uuid import uuid4

    draft = (args.out or args.record).absolute()
    output = draft.with_name(draft.stem + '.settled-' + uuid4().hex + '.json')
    argv = python_argv(__file__, str(draft), '--settle', '--out', str(output))
    if args.work:
        argv.extend(('--work', str(args.work.absolute())))
        reason = 'For generation, settle the reviewed choices against the current work, including its selected plot.'
    else:
        argv.extend(('--prompt-file', str(args.prompt_file.absolute()), '--weighting', args.weighting or 'literal'))
        if args.model:
            argv.extend(('--model', args.model))
        elif args.model_file:
            argv.extend(('--model-file', str(args.model_file.absolute())))
        if args.negative_file:
            argv.extend(('--negative-file', str(args.negative_file.absolute())))
        reason = ('Review and resolve any open wording choices first. Add --plot-file if this work selects a plot. '
                  'Use the settled output as the selected vocabulary record.')
    if has_pack_runtime_arguments(args):
        argv.extend(runtime.command_arguments())
    return {'operation': 'settle', 'argv': argv, 'shown': shown(argv), 'output': str(output), 'reason': reason}


def vocabulary_view(value: dict, path: Path, *, view: str, entry_id: str | None = None) -> dict:
    """Show selections without repeating candidate inventories or losing their owner."""
    from cli_invocation import python_argv, shown

    raw = path.read_bytes()
    saved = {'path': str(path.absolute()), 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
    selection = value.get('vocabulary')
    if not isinstance(selection, dict):
        raise ValueError('the saved record has no vocabulary selection to inspect')
    entries = selection.get('entries', [])
    if entry_id is not None:
        matches = [row for row in entries if row.get('id') == entry_id]
        if not matches:
            raise ValueError(f'no vocabulary entry has id {entry_id!r}; inspect the summary for exact IDs')
        entries = matches
    counts: dict[str, int] = {}
    channels: dict[str, int] = {}
    rows = []
    ambiguities = []
    for row in entries:
        choice = row.get('choice') or {}
        kind = choice.get('kind', 'unresolved')
        counts[kind] = counts.get(kind, 0) + 1
        channel = row.get('channel')
        channels[channel] = channels.get(channel, 0) + 1
        definitions = choice.get('definitions', [])
        categories = list(dict.fromkeys(d.get('category') for d in definitions))
        selected = choice.get('selected_category')
        item = {'id': row['id'], 'channel': channel, 'clause': row['clause'], 'term': row['term'],
                'choice_kind': kind, 'categories': categories, 'selected_category': selected}
        rows.append(item)
        if len(definitions) > 1:
            ambiguities.append({'id': row['id'], 'term': row['term'], 'channel': channel,
                                'senses': [{'vocabulary': d.get('vocabulary'), 'category': d.get('category')}
                                           for d in definitions], 'selected_category': selected})

    def action(*options: str) -> dict:
        argv = python_argv(__file__, saved['path'], *options)
        return {'argv': argv, 'shown': shown(argv)}

    result = {'ok': True, 'vocabulary_searched': True, 'saved_result': saved,
              'context': selection.get('context'), 'vocabularies': selection.get('vocabularies'),
              'coverage': {'entries': len(entries), 'channels': channels, 'choice_kinds': counts,
                           'unresolved_count': sum(row.get('choice') is None for row in entries)},
              'unresolved': [row['id'] for row in entries if row.get('choice') is None],
              'ambiguities': ambiguities,
              'scope': {'entry_id': entry_id} if entry_id is not None else 'all entries',
              'ambiguity_note': 'Multiple definitions need author review; this does not assert that their meanings conflict.',
              'entries': rows,
              'actions': {'selected': action('--view', 'selected'), 'full_record': action('--view', 'full'),
                          'entry': {'argv': [*python_argv(__file__, saved['path'], '--view', 'full', '--entry-id'), 'ENTRY_ID'],
                                    'reason': 'Replace ENTRY_ID with an exact id above to read that entry and all its candidates.'}}}
    if view == 'selected':
        from prompt_vocabulary_selection import selected_vocabulary_entries
        category_rows, selected = selected_vocabulary_entries(entries)
        result['category_definitions'] = category_rows
        result['selected_choices'] = [{'id': row['id'], 'choice': row.get('choice')} for row in selected]
    elif view == 'full' and entry_id is not None:
        result['entry'] = entries[0]
    return result


def _read_wording(path: Path | None) -> str:
    """Use the same terminal-line-ending normalization as model request compilation."""
    from prompt_weighting import normalize_model_text
    return normalize_model_text(path.read_bytes().decode("utf-8")) if path is not None else ""


def _wording(args) -> tuple[str, str, str, dict | None, dict | None]:
    """Use the same resolved text and parser as the author's current model input."""
    if args.work is not None:
        from authoring_input import resolve_input
        from execution_contract import decode
        view = resolve_input(decode(args.work.read_bytes()), require_prompt=True)
        documents = view['content'].get('documents', {})
        if not isinstance(documents, dict):
            raise ValueError('work content.documents must be an object')
        model = view['target']['model_record']
        if model is None:
            raise ValueError('select content.model or acquire content.model_record in the work before vocabulary lookup')
        return view['prompt'], view['negative'], view['weighting'], model, documents.get('plot')
    return (_read_wording(args.prompt_file), _read_wording(args.negative_file), args.weighting or 'literal',
            resolve_selected_model(args.model, args.model_file),
            json.loads(args.plot_file.read_text(encoding='utf-8')) if args.plot_file else None)


def main(argv: Sequence[str] | None = None) -> int:
    parser = _operation_context.ArgumentParser(description=__doc__, epilog=
        'Vocabulary order: first --search-vocabulary, then inspect the saved choices with --view full or '
        '--view selected; next use --retain-wording TERM --reason TEXT or --select-sense TERM CATEGORY '
        'where comparison requires it; finally --settle in a separate invocation. The first search cannot '
        'also retain wording: retention needs the already searched record. Keep the same model, prompt, '
        'negative text and weighting throughout these steps.')
    parser.add_argument("record", type=Path)
    parser.add_argument('--work', type=Path, metavar='FILE',
                        help='Search, retain wording, select senses or settle using one authoring work. '
                             'Its text channels, parser, model and plot replace separate input options. '
                             'A first successful --search-vocabulary can create the draft record.')
    parser.add_argument("--init", action="store_true", help="Create an empty record; refuse an existing path")
    parser.add_argument("--settle", action="store_true", help="After search and any retain/select decisions, settle the supplied prompt and plot in a separate invocation")
    parser.add_argument("--search-vocabulary", action="store_true", help="First resolve the selected model's wording requirements and search its vocabulary; inspect the saved result before retention or settlement")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--model", help="The selected catalog model")
    target.add_argument("--model-file", type=Path, help="An acquired target record with id and any known prompt_input; omitted input evidence remains unknown, and prompt_dialect accompanies a declared tag workflow")
    parser.add_argument("--negative-file", type=Path, help="UTF-8 negative text. A trailing file newline is omitted from the model value.")
    parser.add_argument("--weighting", choices=['literal', 'sdEmbeds', 'compel'],
                        help='Parser for separate text files. Defaults to literal.')
    parser.add_argument("--retain-wording", action='append', default=[], help="After a completed --search-vocabulary call, retain a searched phrase or entry ID with --reason; repeat when the same reason applies, then --settle separately")
    parser.add_argument("--select-sense", nargs=2, action='append', default=[], metavar=('TERM', 'CATEGORY'),
                        help="Select one searched dictionary category for a term or entry id; repeat for different senses")
    parser.add_argument("--query", action='append', default=[], help="Additional conceptual or synonym query for --retain-wording")
    parser.add_argument("--prompt-file", type=Path, help="UTF-8 prompt. A trailing file newline is omitted from the model value.")
    parser.add_argument("--plot-file", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument('--view', choices=['summary', 'selected', 'full'], default='summary',
                        help='Search output defaults to summary. Inspect saved selected definitions or the complete record with selected or full.')
    parser.add_argument('--entry-id', help='With --view selected or full, inspect one exact vocabulary entry ID; full includes its candidate searches.')
    marks = parser.add_mutually_exclusive_group()
    marks.add_argument("--element", help="Mark this investigated question's outcome in the record, in place")
    marks.add_argument("--marks-json", help="JSON array of authored decisions; each object has element and either "
        "adopted (array of inspected IDs), composed with reason, or unused (reason). "
        "All are validated before one atomic update; each element may appear once.")
    marks.add_argument("--marks-file", type=Path,
        help="UTF-8 JSON file containing the same array accepted by --marks-json.")
    parser.add_argument("--adopted", metavar="ID", action="append", default=[],
                        help="An inspected record whose knowledge or wording the prompt uses; repeat for each selected record")
    parser.add_argument("--composed", metavar="TEXT", help="Authored wording that resolves the question, including adaptations of inspected knowledge")
    parser.add_argument("--reason", help="Why the authored wording resolves this question")
    parser.add_argument("--unused", metavar="REASON", help="Record why this investigation is not used in the final prompt")
    from pack_runtime_cli import add_pack_runtime_arguments, resolve_pack_runtime
    add_pack_runtime_arguments(parser)
    args = parser.parse_args(argv)
    from catalog_api import configure_pack_runtime
    runtime = resolve_pack_runtime(parser, args)
    configure_pack_runtime(runtime.settings)
    try:
        vocabulary = args.search_vocabulary or args.retain_wording or args.select_sense
        if args.work is not None:
            if not (vocabulary or args.settle) or args.init:
                raise ValueError('--work requires vocabulary search, retention, sense selection or settlement')
            if any(item is not None for item in (args.prompt_file, args.negative_file, args.weighting,
                                                  args.model, args.model_file, args.plot_file)):
                raise ValueError('--work supplies the model, prompt, negative, weighting and plot. '
                                 'Remove separate input options or edit the work.')
            if args.work.resolve() in {args.record.resolve(), (args.out or args.record).resolve()}:
                raise ValueError('keep --work separate from the retrieval record and --out')
        if args.init:
            if (args.settle or args.element is not None or args.marks_json is not None or args.marks_file is not None or args.adopted
                    or any(item is not None for item in
                           (args.prompt_file, args.plot_file, args.out, args.composed, args.reason, args.unused,
                            args.model, args.model_file, args.negative_file)) or args.search_vocabulary or args.query or args.retain_wording or args.select_sense):
                raise ValueError("--init creates an empty record; mark and settle in separate commands")
            if args.view != 'summary' or args.entry_id:
                raise ValueError('--init creates a record; inspect it in a separate command')
            value = initialize_record(args.record)
            report = {**validate_prompt_retrieval_record(value), "created": str(args.record)}
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        new_draft = args.work is not None and args.search_vocabulary and not args.record.exists()
        if new_draft:
            from execution_contract import encoded
            source_raw = encoded({'artifact_type': ARTIFACT_TYPE, 'elements': []})
        else:
            source_raw = args.record.read_bytes()
        value = json.loads(source_raw.decode("utf-8"))
        if not isinstance(value, dict) or value.get('artifact_type') != ARTIFACT_TYPE or not isinstance(value.get('elements'), list):
            raise ValueError(f'not a prompt retrieval record: {args.record}')
        if not (args.search_vocabulary or args.retain_wording or args.select_sense or args.settle or args.element is not None or args.marks_json is not None or args.marks_file is not None) and (args.view != 'summary' or args.entry_id):
            if any((args.model, args.model_file, args.prompt_file, args.negative_file, args.plot_file,
                    args.out, args.adopted, args.composed, args.reason, args.unused, args.query)):
                raise ValueError('a saved-record view is read-only; use a separate command for search or edits')
            if args.entry_id and args.view == 'summary':
                raise ValueError('--entry-id requires --view selected or --view full')
            if args.view == 'full' and args.entry_id is None:
                print(source_raw.decode('utf-8'), end='')
            else:
                print(json.dumps(vocabulary_view(value, args.record, view=args.view, entry_id=args.entry_id), ensure_ascii=False, indent=2))
            return 0
        if args.entry_id:
            raise ValueError('--entry-id inspects a saved record; do not combine it with a search or edit')
        if args.view != 'summary' and not (args.search_vocabulary or args.retain_wording or args.select_sense):
            raise ValueError('a saved-record view is read-only; use a separate command for edits')
        if vocabulary:
            if ((not args.work and (not (args.model or args.model_file) or not args.prompt_file)) or args.settle
                    or args.element or args.marks_json is not None or args.marks_file is not None
                    or args.adopted or args.composed or args.unused or args.plot_file):
                raise ValueError('vocabulary search requires --work or a selected model and --prompt-file, separately from construction marking or settlement')
            if value.get('settled'):
                raise ValueError('search vocabulary on a draft record; settled inputs are immutable')
            from prompt_vocabulary_selection import search_selection, resolve_authored, select_definition
            from model_prompt_input import prompt_input_card
            prompt, negative, syntax, model, _ = _wording(args)
            card = prompt_input_card(model)
            if card['prompt_input']['mode'] == 'none':
                raise ValueError('the selected model has no text prompt surface')
            previous = value.get('vocabulary')
            if args.select_sense and not isinstance(previous, dict):
                raise ValueError('run --search-vocabulary before --select-sense')
            if args.select_sense and not card['requires_vocabulary_search']:
                raise ValueError('the selected model does not require vocabulary selection')
            if args.retain_wording:
                if not isinstance(previous, dict):
                    raise ValueError('run --search-vocabulary before --retain-wording')
                if not card['requires_vocabulary_search']:
                    raise ValueError('the selected model does not require vocabulary selection; keep authored wording in the prompt')
                for term in args.retain_wording:
                    previous = resolve_authored(previous, term, args.reason, queries=args.query)
            elif args.query or args.reason:
                raise ValueError('--query and --reason belong to --retain-wording')
            from execution_contract import atomic, encoded
            destination = args.out or args.record
            create = new_draft and destination.resolve() == args.record.resolve()
            if not card['requires_vocabulary_search']:
                if create:
                    atomic(destination, source_raw)
                elif args.out is not None and args.out.resolve() != args.record.resolve():
                    atomic(args.out, source_raw, replace=True)
                report = {'ok': True, 'vocabulary': None, 'vocabulary_searched': False,
                          'prompt_authoring': card['prompt_authoring'],
                          'next_action': settlement_action(args, runtime)}
                if previous is not None:
                    report['retained_vocabulary'] = {'used_for_selected_model': False,
                        'model': previous.get('context', {}).get('model') if isinstance(previous, dict) else None}
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 0
            value['vocabulary'] = search_selection(prompt=prompt, negative=negative,
                model_record=model, syntax=syntax, previous=previous)
            if args.work and (args.retain_wording or args.select_sense) and previous['context'] != value['vocabulary']['context']:
                raise ValueError('the work or vocabulary changed. Run --search-vocabulary again before choosing wording')
            for term, category in args.select_sense:
                value['vocabulary'] = select_definition(value['vocabulary'], term, category)
            from execution_contract import atomic_write_json
            if create:
                atomic(destination, encoded(value))
            else:
                atomic_write_json(destination, value)
            report = vocabulary_view(value, destination, view=args.view)
            if args.view == 'full':
                report['vocabulary'] = value['vocabulary']
            report['prompt_authoring'] = card['prompt_authoring']
            report['next_action'] = settlement_action(args, runtime)
            print(json.dumps(report, ensure_ascii=False, indent=None if args.work else 2))
            return 0
        if args.query:
            raise ValueError('--query requires --retain-wording')
        if args.element is not None or args.marks_json is not None or args.marks_file is not None:
            if args.settle or any((args.prompt_file, args.plot_file, args.out, args.model,
                                   args.model_file, args.negative_file)):
                raise ValueError("mark outcomes before settling, in a separate command")
            if args.element is not None:
                decisions = [{"element": args.element, "adopted": args.adopted,
                              "composed": args.composed, "reason": args.reason, "unused": args.unused}]
            else:
                if args.adopted or args.composed is not None or args.reason is not None or args.unused is not None:
                    raise ValueError("--adopted, --composed, --reason and --unused require --element; put each decision in the marks array")
                from execution_contract import decode
                raw = args.marks_json.encode('utf-8') if args.marks_json is not None else args.marks_file.read_bytes()
                decisions = decode(raw)
                if not isinstance(decisions, list) or not decisions:
                    raise ValueError("marks must be a non-empty array of authored decision objects")
            seen = set()
            marked = []
            for index, decision in enumerate(decisions):
                if not isinstance(decision, dict):
                    raise ValueError(f"marks[{index}] must be an object")
                unknown = set(decision) - {"element", "adopted", "composed", "reason", "unused"}
                if unknown:
                    raise ValueError(f"marks[{index}] has unknown fields: {sorted(unknown)}")
                element = decision.get("element")
                if not isinstance(element, str) or not element.strip():
                    raise ValueError(f"marks[{index}].element must be a non-empty string")
                if element in seen:
                    raise ValueError(f"marks[{index}] repeats element {element!r}; submit one whole decision per element")
                seen.add(element)
                adopted = decision.get("adopted", [])
                if not isinstance(adopted, list):
                    raise ValueError(f"marks[{index}].adopted must be an array of inspected IDs")
                try:
                    mark_outcome(value, element, adopted=adopted, composed=decision.get("composed"),
                                 reason=decision.get("reason"), unused=decision.get("unused"))
                except ValueError as exc:
                    raise ValueError(f"marks[{index}] for {element!r}: {exc}") from exc
                entry = next(item for item in value["elements"] if item.get("element") == element)
                marked.append({key: entry[key] for key in ("element", "outcome", "adopted_records", "composed_wording", "reason")
                               if key in entry})
            remaining = validate_prompt_retrieval_record(value)["errors"]
            from pack_manager import atomic_write_json
            atomic_write_json(args.record, value)
            print(json.dumps({"ok": True, "marked": marked, "remaining": remaining},
                             ensure_ascii=False, indent=2))
            return 0
        if args.adopted or args.composed is not None or args.reason is not None or args.unused is not None:
            raise ValueError("--adopted, --composed, --reason and --unused require --element")
        if args.settle:
            if not (args.work or args.prompt_file) or not args.out:
                raise ValueError('--settle requires --out and either --work or --prompt-file with any selected --plot-file')
            prompt, negative, syntax, model, plot = _wording(args)
            if value.get('vocabulary') is not None and model is None:
                raise ValueError('settling model-bound vocabulary requires --work, --model or --model-file')
            if model is not None:
                from prompt_vocabulary_selection import require_for_model
                require_for_model(value, prompt=prompt, negative=negative, model_record=model, syntax=syntax)
            value = settle_retrieval_record(value, prompt=prompt, plot=plot)
            from pack_manager import atomic_write_json
            atomic_write_json(args.out, value)
        elif any((args.prompt_file, args.plot_file, args.out)):
            raise ValueError("binding arguments require --settle")
        report = validate_prompt_retrieval_record(value)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        report = {"ok": False, "errors": [str(exc)], "elements": 0,
                  "adopted": 0, "composed": 0, "unused": 0}
        if hasattr(exc, 'vocabulary_search'):
            report['vocabulary_search'] = exc.vocabulary_search
    finally:
        configure_pack_runtime(None)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(_operation_context.run_cli(main))
