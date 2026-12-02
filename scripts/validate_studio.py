#!/usr/bin/env python3
"""Check a studio: its layout, its manifest, every iteration's files, and the work trail.

    python scripts/validate_studio.py <studio-dir> [--json]

What it refuses:

- a manifest that is not what init writes;
- malformed optional Studio authentication bindings (private values are local execution configuration);
- a character the manifest lists without a directory, or a directory it does not list;
- a character id that ends in a dot or differs from another only by case;
- an iteration whose files are missing or whose hashes moved;
- a slot with two accepted iterations, or an accepted iteration without its accepted copy;
- an acceptance history without the named replacement's acceptance in that historical slot;
- an imported iteration without external-import provenance, or a rejection that names no actor;
- a Production candidate row that stores a judgment field, or whose run cannot be read;
- a Production candidate a dispatcher run recorded for this studio with no row here;
- a stale sheet binding or an incomplete adoption step;
- a gallery that differs from what the records produce;
- a work trail the ledger cannot account for.
"""
from __future__ import annotations
import operation_context as _operation_context

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import studio_workspace as studio  # noqa: E402
import work_ledger  # noqa: E402

MANIFEST_FIELDS = {
    "studio_id", "title", "default_render_profile", "default_creative_latitude", "default_interaction_mode",
    "default_style_family", "created_at", "characters",
}
ITERATION_FIELDS = {
    "iteration_id", "at", "character", "slot", "status", "acceptances", "result", "package", "request",
    "request_layout", "response", "answer", "service", "seed", "note", "accepted_path", "superseded_by", "rejected_at",
    "reason", "actor", "provenance", "production", "adoption_status", "package_attachment", "superseded_in",
}


def check_file_reference(root: Path, reference: Any, label: str, errors: list[str]) -> None:
    if reference is None:
        return
    if not isinstance(reference, dict) or not reference.get("path") or not reference.get("sha256"):
        errors.append(f"{label}: must carry path and sha256")
        return
    path = root / str(reference["path"])
    if not path.is_file():
        errors.append(f"{label}: {reference['path']} is missing")
        return
    if studio.sha256_file(path) != reference["sha256"]:
        errors.append(f"{label}: {reference['path']} no longer matches its recorded sha256")


def check_answer(root: Path, row: dict[str, Any], label: str, errors: list[str]) -> None:
    """The response of an iteration that keeps the service's answer names that answer by its sha256."""
    answer, response = row.get("answer"), row.get("response")
    if not isinstance(answer, dict):
        return
    try:
        named = studio.read_json(root / str((response or {}).get("path")))
    except (OSError, ValueError):
        named = None
    if not isinstance(named, dict) or named.get("answer_sha256") != answer.get("sha256"):
        errors.append(f"{label}: the response does not name the kept answer by its sha256")


def check_character_ids(listed: list[Any], on_disk: list[str], errors: list[str]) -> None:
    """A character id must name the same directory on every system."""
    for character in sorted({str(value) for value in (*listed, *on_disk)}):
        if not studio.valid_character_id(character):
            errors.append(f"character id {character!r} is not a valid character id; Windows cannot hold it as written")
    seen: dict[str, str] = {}
    for character in sorted({str(value) for value in listed}):
        other = seen.setdefault(character.casefold(), character)
        if other != character:
            errors.append(f"characters {other!r} and {character!r} differ only by case; Windows and macOS keep both in one directory")


def check_history(root: Path, rows: list[dict[str, Any]], character: str, errors: list[str]) -> None:
    """Each acceptance names what it replaced in the same slot; only a superseded row says what replaced it.

    Accepting an earlier image again supersedes a later one, so an acceptance
    may name any other iteration of the slot, not only an earlier one.
    An exact Production receipt also names its saved selection. Its result
    event may still be pending, and a later selection does not erase history.
    """
    import execution_contract as contract
    import production_operations as workflow
    by_id = {str(row.get("iteration_id")): row for row in rows}
    def accepted_in(iteration, slot):
        other = by_id.get(str(iteration))
        return other is not None and any(studio.acceptance_receipt_slot(other, item) == slot
                                        for item in other.get('acceptances', []) if isinstance(item, dict))
    read = studio.StudioRead(root)
    import studio_placement
    placements = {studio_placement.transferred_receipt(item['data']['decision'])['placement']: item['data']['decision']
                  for item in read.placement_records(character)
                  if studio_placement.transferred_receipt(item['data']['decision']) is not None}
    runs: dict[str, tuple | BaseException] = {}
    for number, row in enumerate(rows, 1):
        label = f"characters/{character}/iterations.jsonl:{number}"
        acceptances = row.get("acceptances")
        if not isinstance(acceptances, list):
            errors.append(f"{label}: acceptances must be a list")
            continue
        selections: set[str] = set()
        for acceptance in acceptances:
            if not isinstance(acceptance, dict) or not {"at", "supersedes"} <= set(acceptance) \
                    or set(acceptance) - {'at', 'supersedes', 'production_selection', 'curation_authorization', 'slot', 'placement'} \
                    or not isinstance(acceptance.get("at"), str):
                errors.append(f"{label}: an acceptance needs at and supersedes, with its slot and exact decision evidence")
                continue
            target_slot = studio.acceptance_receipt_slot(row, acceptance)
            if not isinstance(target_slot, str) or not studio.SLOT.fullmatch(target_slot):
                errors.append(f'{label}: an acceptance has an invalid target slot')
            if 'placement' in acceptance:
                decision = placements.get(acceptance['placement'])
                if decision is None or decision['origin']['iteration_id'] != row['iteration_id'] \
                        or studio_placement.transferred_receipt(decision) != acceptance:
                    errors.append(f'{label}: acceptance transfer has no exact recorded placement decision')
            if 'production_selection' in acceptance:
                try:
                    selection_id = contract.sha(acceptance['production_selection'])
                    origin = row.get('production')
                    if not isinstance(origin, dict) or set(origin) != {'run', 'candidate'}:
                        raise ValueError('production_selection requires the iteration\'s actual Production origin')
                    if selection_id in selections:
                        raise ValueError('the same Production selection has more than one acceptance receipt')
                    selections.add(selection_id)
                    if origin['run'] not in runs:
                        try:
                            runs[origin['run']] = workflow.read_run(root, origin['run'])
                        except (ValueError, OSError, KeyError, TypeError) as exc:
                            runs[origin['run']] = exc
                    loaded = runs[origin['run']]
                    if isinstance(loaded, BaseException):
                        raise loaded
                    events = loaded[3]
                    selected = workflow.find(events, 'selection', selection_id)['data']['selection']
                    candidate = workflow.find(events, 'candidate', origin['candidate'])
                    if selected['candidate'] != origin['candidate'] \
                            or candidate['data']['files'][0]['sha256'] != row['result']['sha256']:
                        raise ValueError('production_selection does not belong to this iteration\'s candidate and image')
                    target = {'character': character, 'iteration_id': row['iteration_id'], 'slot': target_slot}
                    if selected['slot'] is not None and selected['slot'] != target:
                        raise ValueError('production_selection names another Studio destination')
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    errors.append(f'{label}: invalid Production acceptance receipt: {exc}')
            if 'curation_authorization' in acceptance:
                try:
                    from production_curation import verify_slot_receipt
                    verify_slot_receipt(root, character, row, acceptance)
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    errors.append(f'{label}: invalid curation acceptance receipt: {exc}')
            replaced = acceptance["supersedes"]
            if replaced is not None and (replaced == row.get("iteration_id") or not accepted_in(replaced, target_slot)):
                errors.append(f"{label}: supersedes {replaced!r}, which has no acceptance in slot {target_slot!r}")
        status = row.get("status")
        if status == "candidate" and acceptances:
            errors.append(f"{label}: a candidate has never been accepted, and lists acceptances")
        if status in ("accepted", "superseded") and not acceptances:
            errors.append(f"{label}: {status} and no acceptance is recorded")
        by = row.get("superseded_by")
        if status == "superseded":
            target_slot = row.get('superseded_in', row['slot'])
            if by == row.get("iteration_id") or not accepted_in(by, target_slot):
                errors.append(f"{label}: superseded by {by!r}, which has no acceptance in slot {target_slot!r}")
        elif "superseded_by" in row:
            errors.append(f"{label}: superseded_by is recorded on an iteration that is {status}")


def check_layout(root: Path, row: dict[str, Any], label: str, errors: list[str]) -> None:
    layout = row.get("request_layout")
    if layout is None:
        return
    request = row.get("request")
    if not isinstance(request, dict) or not (root / str(request.get("path"))).is_file():
        errors.append(f"{label}: a request layout is recorded without its request")
        return
    try:
        studio.check_request_layout(layout, studio.read_json(root / str(request["path"])))
    except (ValueError, OSError) as exc:
        errors.append(f"{label}: {exc}")


def unshown_candidates(root: Path, characters: set[str], shown: set[tuple[str, str]]) -> list[str]:
    """Production candidates a dispatcher run recorded for a character here that no iteration row shows."""
    import sqlite3
    import production_store
    import production_operations as production_workflow
    try:
        runs = [item["run_id"] for item in production_store.runs(root)]
    except (ValueError, OSError, sqlite3.Error) as exc:
        return [f"production records: {exc}"]
    errors = []
    for run in runs:
        try:
            _, prepared, _, events = production_workflow.read_run(root, run)
        except (ValueError, OSError, KeyError) as exc:
            errors.append(f"production run {run}: {exc}")
            continue
        recording = prepared["task"].get("recording") or {}
        if prepared["task"]["execution"] != "dispatcher" or recording.get("character") not in characters:
            continue
        # An upscale output that broke its contract is kept as evidence and never shown.
        invalid = {index for event in events if event["event"] == "dispatch-results"
                   for index in event["data"].get("invalid_output_indices", [])}
        for event in events:
            if event["event"] == "candidate" and event["data"].get("output_index") not in invalid \
                    and (run, event["sha256"]) not in shown:
                errors.append(f"production run {run}: candidate {event['sha256']} has no iteration row in "
                              f"characters/{recording['character']}; "
                              f"python scripts/production_workflow.py resume --root {root} --run {run} records it")
    return errors


def validate(root: Path, *, prepared_input: bool = False) -> list[str]:
    """Validate the Studio structure and work trail, including artwork for a full audit."""
    errors: list[str] = []
    if not root.exists():
        return [f"the directory {root} does not exist"]
    if not root.is_dir():
        return [f"{root} is not a directory"]
    if not (root / studio.MANIFEST).is_file():
        return [f"{root}: no {studio.MANIFEST}; this directory is not a studio"]
    try:
        document = studio.manifest(root)
    except (ValueError, OSError) as exc:
        return [f"{studio.MANIFEST}: {exc}"]
    missing = sorted(MANIFEST_FIELDS - set(document))
    extra = sorted(set(document) - MANIFEST_FIELDS)
    if missing:
        errors.append(f"{studio.MANIFEST}: missing {missing}")
    if extra:
        errors.append(f"{studio.MANIFEST}: unexpected {extra}")
    import service_auth
    try:
        service_auth.selections(root)
    except (ValueError, OSError):
        errors.append("credentials.json: each service requires one api_key entry or one named api_key_env source")
    if not isinstance(document.get("studio_id"), str) or not studio.STUDIO_ID.match(document.get("studio_id") or ""):
        errors.append(f"{studio.MANIFEST}: studio_id is not a studio id")
    profile = document.get("default_render_profile")
    if profile is not None and (not isinstance(profile, str) or not profile.strip()):
        errors.append(f"{studio.MANIFEST}: default_render_profile must be a nonempty profile id or null")
    for name in ("default_creative_latitude", "default_interaction_mode"):
        if not isinstance(document.get(name), str) or not document[name]:
            errors.append(f"{studio.MANIFEST}: {name} must name a value")
    if document.get("default_style_family") is not None and not isinstance(document["default_style_family"], str):
        errors.append(f"{studio.MANIFEST}: default_style_family must be a style family id or null")
    for name in studio.DIRECTORIES:
        if not (root / name).is_dir():
            errors.append(f"missing directory: {name}")
    listed = [entry.get("id") for entry in document.get("characters") or [] if isinstance(entry, dict)]
    if len(listed) != len(set(listed)):
        errors.append(f"{studio.MANIFEST}: a character is listed twice")
    on_disk = sorted(path.name for path in (root / "characters").iterdir() if path.is_dir()) if (root / "characters").is_dir() else []
    check_character_ids(listed, on_disk, errors)
    for character in listed:
        if character not in on_disk:
            errors.append(f"character {character!r} is listed and has no directory")
    for character in on_disk:
        if character not in listed:
            errors.append(f"characters/{character} is on disk and not listed in {studio.MANIFEST}")
    if not prepared_input:
        errors.extend(_artwork_errors(root, listed, on_disk))
    try:
        errors.extend(work_ledger.check(root))
    except (ValueError, OSError) as exc:
        errors.append(f"work trail: {exc}")
    return errors


def _artwork_errors(root: Path, listed: list[str], on_disk: list[str]) -> list[str]:
    errors: list[str] = []
    shown: set[tuple[str, str]] = set()
    for character in on_disk:
        home = root / "characters" / character
        for name in studio.CHARACTER_DIRECTORIES:
            if not (home / name).is_dir():
                errors.append(f"characters/{character}: missing directory {name}")
        if not (home / "sheet" / "sheet-data.json").is_file():
            errors.append(f"characters/{character}: sheet/sheet-data.json is missing")
        try:
            raw_rows = studio.read_iterations(home, project=False)
            rows = studio.read_iterations(home)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
            continue
        accepted_slots: dict[str, str] = {}
        ids: list[str] = []
        for number, row in enumerate(rows, 1):
            label = f"characters/{character}/iterations.jsonl:{number}"
            stored = raw_rows[number - 1]
            unknown = sorted(set(stored) - ITERATION_FIELDS)
            if unknown:
                errors.append(f"{label}: unknown fields {unknown}")
            origin = stored.get("production")
            if origin is not None:
                if not isinstance(origin, dict) or set(origin) != {"run", "candidate"} or not all(isinstance(origin.get(k), str) and origin[k].strip() for k in ("run", "candidate")):
                    errors.append(f"{label}: production must name exactly a run and candidate")
                else:
                    shown.add((origin["run"], origin["candidate"]))
                if "provenance" in stored:
                    errors.append(f"{label}: a Production candidate cannot also be an external import")
                if stored.get("adoption_status") not in {"none", "accepted", "superseded"}:
                    errors.append(f"{label}: invalid adoption_status")
                forbidden = sorted(set(stored) & {"status", "actor", "rejected_at", *studio.PRODUCTION_PROJECTION})
                if forbidden:
                    errors.append(f"{label}: Production-derived judgment fields must not be stored: {forbidden}")
                if row.get("production_diagnostic"):
                    diagnostic = row["production_diagnostic"]
                    errors.append(f"{label}: Production projection unavailable: {diagnostic.get('code')}: {diagnostic.get('message')}")
                elif row.get("status") not in studio.PRODUCTION_STATUSES:
                    errors.append(f"{label}: status {row.get('status')!r} is not one of {studio.PRODUCTION_STATUSES}")
            else:
                if stored.get("provenance") != "external-import":
                    errors.append(f"{label}: an imported result must declare external-import provenance")
                if stored.get("status") == "rejected" and (not isinstance(stored.get("actor"), str) or not stored["actor"].strip()):
                    errors.append(f"{label}: rejection requires its actual actor")
                if row.get("status") not in studio.STATUSES:
                    errors.append(f"{label}: status {row.get('status')!r} is not one of {studio.STATUSES}")
            if not isinstance(row.get("slot"), str) or not studio.SLOT.match(row.get("slot") or ""):
                errors.append(f"{label}: slot is not a slot name")
            ids.append(str(row.get("iteration_id")))
            for name in ("result", "package", "request", "response", "answer"):
                check_file_reference(root, row.get(name), f"{label} {name}", errors)
            try:
                studio.validate_package_attachment(root, stored)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                errors.append(f"{label}: invalid package attachment: {exc}")
            check_answer(root, row, label, errors)
            check_layout(root, row, label, errors)
            if row.get("status") == "accepted":
                target_slot = studio.placement_slot(row)
                if target_slot in accepted_slots:
                    errors.append(f"{label}: slot {target_slot!r} is accepted twice ({accepted_slots[target_slot]} and {row.get('iteration_id')})")
                accepted_slots[target_slot] = str(row.get("iteration_id"))
                if not row.get('acceptances') or studio.acceptance_receipt_slot(row, row['acceptances'][-1]) != target_slot:
                    errors.append(f'{label}: current acceptance receipt belongs to another placement')
                copy = row.get("accepted_path")
                if not copy or not (root / str(copy)).is_file():
                    errors.append(f"{label}: accepted and its copy under accepted/ is missing")
                elif row.get("result") and studio.sha256_file(root / str(copy)) != row["result"]["sha256"]:
                    errors.append(f"{label}: the copy under accepted/ differs from the result")
        if len(ids) != len(set(ids)):
            errors.append(f"characters/{character}/iterations.jsonl: an iteration id repeats")
        check_history(root, rows, character, errors)
    errors.extend(unshown_candidates(root, set(listed), shown))
    from adoption_workflow import reference_index
    for character in on_disk:
        if not studio.valid_character_id(character):
            continue
        try:
            errors.extend(f"character {character}: {error}" for error in reference_index(root, character)["errors"])
        except (ValueError, OSError, RuntimeError) as exc:
            errors.append(f"character {character}: reference workflow: {exc}")
    # The gallery is written by every command that records, so one that does not
    # match the records means a record was written some other way.
    stale = studio.gallery_stale(root)
    if stale:
        errors.append(f"gallery: {stale}; python scripts/studio.py gallery rewrites it")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = _operation_context.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("studio", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    errors = validate(args.studio.resolve())
    if args.json:
        print(json.dumps({"ok": not errors, "studio": str(args.studio.resolve()), "errors": errors}, ensure_ascii=False, indent=2))
    else:
        for error in errors:
            print(f"error: {error}")
        print("ok" if not errors else f"{len(errors)} error(s)")
    return 0 if not errors else 1


if __name__ == "__main__":
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(_operation_context.run_cli(main))
