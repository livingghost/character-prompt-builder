#!/usr/bin/env python3
"""Self-contained regression checks for prompt-vocabulary validation and search."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import tempfile
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from prompt_retrieval import main as retrieval_main, mark_outcome, validate_prompt_retrieval_record
from search_prompt_vocabulary import (
    VocabularyError,
    list_categories,
    load_vocabulary,
    main as search_main,
    read_prompt,
    search_vocabularies,
    tokens,
    validate_vocabulary,
)


COMMONS_DICTIONARY = Path(__file__).resolve().parents[1] / "packs/commons/resources/prompt-vocabulary/dictionary.json"


def ranking_fixture() -> dict[str, Any]:
    """Synthetic entries where a word match competes with a longer, weaker one."""
    return {
        "format": "character-prompt-builder-prompt-vocabulary",
        "name": "Synthetic Ranking Vocabulary",
        "description": "Fictional data used only by the regression test.",
        "categories": [
            {"id": "knitwear", "name": "Knitwear", "description": "Knitted garments.", "entries": [
                {"term": "aran sweater", "description": "A wool sweater covered in raised cable and braid knit panels."},
            ]},
            {"id": "devices", "name": "Devices", "description": "Electronics.", "entries": [
                {"term": "charger cable", "aliases": ["charger_cable"], "description": "A cable for charging a device."},
                {"term": "oil can", "description": "A can with a long spout."},
            ]},
            {"id": "faces", "name": "Faces", "description": "Expressions.", "entries": [
                {"term": "pouting lips"},
                {"term": "pout"},
            ]},
        ],
    }


def words_of(row: Any, *, description: bool = True) -> set[str]:
    return set(tokens(" ".join([row.term, *row.aliases, row.description if description and row.description else ""])))


def fixture() -> dict[str, Any]:
    return {
        "format": "character-prompt-builder-prompt-vocabulary",
        "name": "Synthetic Prompt Vocabulary",
        "description": "Fictional data used only by the regression test.",
        "categories": [
            {
                "id": "camera",
                "name": "Camera",
                "description": "Camera and viewpoint vocabulary.",
                "entries": [
                    {"term": "low angle", "aliases": ["worm's-eye view"], "description": "A camera view from below the subject."},
                    {"term": "close-up"},
                    {"term": ";D", "description": "A distinct punctuation-bearing expression cue used by the fixture."},
                    {"term": ":D"},
                ],
            },
            {
                "id": "lighting",
                "name": "Lighting",
                "description": "Lighting vocabulary.",
                "entries": [
                    {"term": "soft light", "description": "Diffuse illumination with gentle shadow transitions."}
                ],
            },
            {
                "id": "eye-colors",
                "name": "Eye Colors",
                "description": "Iris colour vocabulary; one figure carries one of these.",
                "single_valued": True,
                "entries": [
                    {"term": "blue eyes", "description": "A blue iris."},
                    {"term": "green eyes", "description": "A green iris."},
                ],
            },
            {
                "id": "eye-states",
                "name": "Eye States",
                "description": "Whether the eyes are open, and how.",
                "entries": [
                    {
                        "term": "closed eyes",
                        "description": "The eyelids are shut, so no iris colour is drawn.",
                        "opposes": ["blue eyes", "green eyes"],
                    },
                ],
            },
            {
                "id": "subject-count",
                "name": "Subject Count",
                "description": "How many figures stand in the picture.",
                "multiple_figures_terms": ["2girls"],
                "entries": [
                    {"term": "solo", "description": "One figure alone."},
                    {"term": "2girls", "description": "Two figures."},
                ],
            },
        ],
    }


def expect_error(fn: Callable[[], Any]) -> bool:
    try:
        fn()
    except VocabularyError:
        return True
    return False


def check_model_wording_command(root: Path, add: Callable) -> None:
    """One public invocation obtains model guidance and searches only when required."""
    from model_prompt_input_fixtures import prompt_input
    import prompt_vocabulary_selection as selection

    root.mkdir()
    prompt = root / 'prompt.txt'
    prompt.write_text('low angle', encoding='utf-8')
    original = {'artifact_type': 'prompt-retrieval-record', 'elements': [{
        'element': 'staging', 'queries': ['shared support'], 'inspected_records': [],
        'outcome': 'unused', 'reason': 'The request supplies complete staging.'}]}
    raw = (json.dumps(original, separators=(', ', ': ')) + '\n\n').encode('utf-8')
    record = root / 'lookups.json'
    record.write_bytes(raw)
    model_file = root / 'model.json'
    runtime = ['--state-file', str(root / 'state.json'), '--cache-dir', str(root / 'cache'),
               '--managed-root', str(root / 'managed')]

    def choose(mode, *, forms=None):
        model = {'id': 'synthetic-' + mode, 'prompt_input': prompt_input(mode,
            vocabularies=('synthetic-vocabulary',) if mode == 'tag-based' else (), forms=forms)}
        if mode == 'tag-based':
            model['prompt_dialect'] = 'synthetic-family'
        model_file.write_text(json.dumps(model), encoding='utf-8')

    def invoke(*options):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = retrieval_main([str(record), '--model-file', str(model_file),
                                   '--prompt-file', str(prompt), *options, *runtime])
        return code, json.loads(output.getvalue())

    dictionary = root / 'dictionary.json'
    ambiguous_fixture = fixture()
    ambiguous_fixture['categories'][1]['entries'].append(
        {'term': 'low angle', 'description': 'A separate synthetic lighting sense.'})
    dictionary.write_text(json.dumps(ambiguous_fixture), encoding='utf-8')
    dialects = root / 'dialects.json'
    dialects.write_text(json.dumps({'format': 'character-prompt-builder-prompt-dialects',
        'name': 'Synthetic command family', 'description': 'Local command test evidence.',
        'dialects': [{'id': 'synthetic-family', 'name': 'Synthetic family',
            'description': 'The fixture uses comma-separated vocabulary.',
            'vocabularies': ['synthetic-vocabulary'], 'tag_separator': 'comma and space',
            'block_order': ['content', 'optional controls']}]}), encoding='utf-8')
    choose('tag-based')
    acquire = selection._resources
    with patch.object(selection, '_resources', side_effect=lambda model, **kwargs:
            acquire(model, dictionary_path=dictionary, dialect_path=dialects)):
        code, report = invoke('--search-vocabulary')
    searched_raw = record.read_bytes()
    searched = json.loads(searched_raw)
    receipt = searched.get('vocabulary') or {}
    add('one model-bound wording command performs the required actual tag search',
        code == 0 and report.get('vocabulary_searched') is True
        and report.get('prompt_authoring', {}).get('vocabulary', {}).get('required') is True
        and receipt.get('entries', [{}])[0].get('searches', [{}])[0].get('query') == 'low angle'
        and receipt.get('entries', [{}])[0].get('choice', {}).get('kind') == 'dictionary'
        and searched['elements'] == original['elements'] and searched.get('vocabulary') == receipt,
        report)
    add('default search reports exact coverage, saved evidence and ambiguous senses without candidates',
        report.get('coverage') == {'entries': 1, 'channels': {'positive': 1},
            'choice_kinds': {'dictionary': 1}, 'unresolved_count': 0}
        and report.get('saved_result') == {'path': str(record.absolute()),
            'sha256': hashlib.sha256(searched_raw).hexdigest(), 'bytes': len(searched_raw)}
        and report['ambiguities'][0]['id'] == receipt['entries'][0]['id']
        and len(report['ambiguities'][0]['senses']) == 2
        and 'searches' not in json.dumps(report) and 'vocabulary' not in report, report)

    def read_view(*options):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = retrieval_main([str(record), *options, *runtime])
        return code, output.getvalue()

    full_code, full_text = read_view('--view', 'full')
    entry_id = receipt['entries'][0]['id']
    entry_code, entry_text = read_view('--view', 'full', '--entry-id', entry_id)
    selected_code, selected_text = read_view('--view', 'selected')
    full_entry = json.loads(entry_text)['entry']
    selected = json.loads(selected_text)
    compact_choice = selected['selected_choices'][0]['choice']
    expanded = [{**selected['category_definitions'][item['category_index']], **item['definition']}
                for item in compact_choice['definitions']]
    bad_view_code, bad_view_text = read_view('--view', 'full', '--entry-id', 'missing')
    add('saved views restore the exact record, complete entry and reconstructible selected definitions',
        full_code == entry_code == selected_code == 0 and full_text.encode('utf-8') == searched_raw
        and full_entry == receipt['entries'][0] and expanded == receipt['entries'][0]['choice']['definitions']
        and bad_view_code != 0 and 'no vocabulary entry' in bad_view_text and record.read_bytes() == searched_raw,
        {'full_bytes': len(full_text.encode('utf-8')), 'entry_id': entry_id})
    prompt.write_text('low angle, a fictional unlisted phrase', encoding='utf-8')
    with patch.object(selection, '_resources', side_effect=lambda model, **kwargs:
            acquire(model, dictionary_path=dictionary, dialect_path=dialects)):
        unresolved_code, unresolved_report = invoke('--search-vocabulary')
    actual_unresolved = json.loads(record.read_bytes())['vocabulary']['unresolved']
    add('summary reports every unresolved entry without inventing a selection',
        unresolved_code == 0 and unresolved_report['coverage']['entries'] == 2
        and unresolved_report['coverage']['unresolved_count'] == 1
        and unresolved_report['unresolved'] == actual_unresolved and len(actual_unresolved) == 1,
        unresolved_report.get('coverage'))
    prompt.write_text('low angle', encoding='utf-8')
    record.write_bytes(searched_raw)

    action = report['next_action']
    argv = action['argv']
    capture = io.StringIO()
    with patch.object(selection, '_resources', side_effect=lambda model, **kwargs:
            acquire(model, dictionary_path=dictionary, dialect_path=dialects)), contextlib.redirect_stdout(capture):
        settle_code = retrieval_main(argv[2:])
    settled = json.loads(capture.getvalue())
    add('wording search returns an executable settlement for its model, text and exact runtime',
        settle_code == 0 and settled['ok'] and '--model-file' in argv and '--prompt-file' in argv
        and '--weighting' in argv and '--out' in argv and '--state-file' in argv
        and json.loads(Path(action['output']).read_text(encoding='utf-8'))['settled'], settled)
    with patch.object(selection, '_resources', side_effect=lambda model, **kwargs:
            acquire(model, dictionary_path=dictionary, dialect_path=dialects)):
        sense_code, sense_report = invoke('--select-sense', 'low angle', 'camera')
        selected_raw = record.read_bytes()
        bad_code, bad_report = invoke('--select-sense', 'low angle', 'nonexistent-category')
    add('the public command selects only a searched definition and refuses an unavailable sense',
        sense_code == 0 and json.loads(selected_raw)['vocabulary']['entries'][0]['choice']['selected_category'] == 'camera'
        and bad_code != 0 and record.read_bytes() == selected_raw
        and any('no searched definition' in error for error in bad_report['errors']), bad_report)
    negative = root / 'negative.txt'
    negative.write_text('soft light', encoding='utf-8')
    record.write_bytes(raw)
    with patch.object(selection, '_resources', side_effect=lambda model, **kwargs:
            acquire(model, dictionary_path=dictionary, dialect_path=dialects)):
        both_code, both = invoke('--search-vocabulary', '--negative-file', str(negative), '--weighting', 'sdEmbeds')
        follow = both['next_action']['argv']
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            follow_code = retrieval_main(follow[2:])
    add('settlement continuation retains the negative channel and selected parser',
        both_code == 0 and follow_code == 0 and follow[follow.index('--negative-file') + 1] == str(negative)
        and follow[follow.index('--weighting') + 1] == 'sdEmbeds', json.loads(output.getvalue()))

    from authoring_work import begin_work
    from prompt_artifact_smoke_test import PLOT
    from prompt_plot import content_sha256
    work_path, work_record = root / 'work.json', root / 'work-lookups.json'
    work = begin_work(operation='compose', request='Describe the instrument.', content={
        'model_record': json.loads(model_file.read_bytes()), 'prompt': 'low angle, engraved dial',
        'negative': 'soft light', 'weighting': 'sdEmbeds', 'documents': {'plot': PLOT}})
    work_raw = json.dumps(work).encode('utf-8')
    work_path.write_bytes(work_raw)

    def from_work(*options):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = retrieval_main([str(work_record), '--work', str(work_path), *options, *runtime])
        return code, json.loads(output.getvalue())

    with patch.object(selection, '_resources', side_effect=lambda model, **kwargs:
            acquire(model, dictionary_path=dictionary, dialect_path=dialects)):
        code, first = from_work('--search-vocabulary', '--view', 'selected')
        add('work search creates a draft from the actual target, parser and both channels',
            code == 0 and first['context']['syntax'] == 'sdEmbeds'
            and first['context']['model'] == work['content']['model_record']['id']
            and first['coverage']['channels'] == {'positive': 2, 'negative': 1}
            and first['coverage']['unresolved_count'] == 1 and 'selected_choices' in first, first.get('errors'))
        code, selected = from_work('--select-sense', 'low angle', 'camera', '--retain-wording', 'engraved dial',
                                  '--reason', 'The available terms omit the engraving.', '--query', 'dial')
        action = selected['next_action']
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            settled_code = retrieval_main(action['argv'][2:])
        evidence = json.loads(Path(action['output']).read_bytes())
        add('work settlement rereads the same work and binds its actual plot and reviewed wording choices',
            code == settled_code == 0 and '--work' in action['argv'] and '--prompt-file' not in action['argv']
            and evidence['context']['plot_content_sha256'] == content_sha256(PLOT)
            and evidence['vocabulary']['entries'][0]['choice']['selected_category'] == 'camera'
            and evidence['vocabulary']['entries'][1]['choice']['kind'] == 'authored'
            and work_path.read_bytes() == work_raw, output.getvalue())
        prior = work_record.read_bytes()
        work['content']['negative'] = 'close-up'
        work_path.write_text(json.dumps(work), encoding='utf-8')
        stale = root / 'stale.json'
        refused = [from_work('--settle', '--out', str(stale)), from_work('--select-sense', 'low angle', 'camera'),
                   from_work('--search-vocabulary', '--weighting', 'literal'),
                   from_work('--search-vocabulary', '--out', str(work_path))]
        add('work operations refuse stale decisions, mixed owners and overwriting the work',
            all(code != 0 for code, _ in refused) and not stale.exists() and work_record.read_bytes() == prior
            and json.loads(work_path.read_bytes()) == work, [report.get('errors') for _, report in refused])

    choose('tag-based', forms=('tags', 'natural-language'))
    record.write_bytes(raw)
    with patch.object(selection, '_resources', side_effect=lambda model, **kwargs:
            acquire(model, dictionary_path=dictionary, dialect_path=dialects)):
        mixed_code, mixed_report = invoke('--search-vocabulary')
    mixed_plan = mixed_report.get('prompt_authoring', {})
    mixed_receipt = json.loads(record.read_bytes()).get('vocabulary') or {}
    add('the same command retains tag authoring for a model that also accepts natural language',
        mixed_code == 0 and mixed_report.get('vocabulary_searched') is True
        and mixed_plan.get('preferred_wording') == 'tags'
        and mixed_plan.get('available_wording') == ['tags']
        and mixed_plan.get('vocabulary', {}).get('required') is True
        and mixed_receipt.get('entries', [{}])[0].get('searches', [{}])[0].get('query') == 'low angle'
        and mixed_receipt.get('entries', [{}])[0].get('choice', {}).get('kind') == 'dictionary'
        and json.loads(record.read_bytes())['elements'] == original['elements'], mixed_report)

    for mode in ('descriptive', 'unresolved'):
        choose(mode)
        record.write_bytes(raw)
        with patch.object(selection, '_resources', side_effect=AssertionError('unexpected vocabulary acquisition')):
            code, report = invoke('--search-vocabulary')
            copied = root / (mode + '-copy.json')
            copy_code, copied_report = invoke('--search-vocabulary', '--out', str(copied))
            settled = root / (mode + '-settled.json')
            settle_code, settled_report = invoke('--settle', '--out', str(settled))
        add(mode + ' uses the same wording command without lookup or record changes',
            code == 0 and report.get('vocabulary') is None and report.get('vocabulary_searched') is False
            and report.get('prompt_authoring', {}).get('vocabulary', {}).get('required') is False
            and record.read_bytes() == raw and copy_code == 0 and copied.read_bytes() == raw
            and copied_report.get('vocabulary_searched') is False,
            report)
        add(mode + ' wording can settle without a model-format classification step',
            settle_code == 0 and settled_report.get('ok') is True
            and json.loads(settled.read_text(encoding='utf-8'))['elements'] == original['elements']
            and 'vocabulary' not in json.loads(settled.read_text(encoding='utf-8')), settled_report)

    choose('descriptive')
    record.write_bytes(searched_raw)
    with patch.object(selection, '_resources', side_effect=AssertionError('unexpected vocabulary acquisition')):
        code, report = invoke('--search-vocabulary')
    add('a prior vocabulary receipt survives an unrelated model selection as unused evidence',
        code == 0 and record.read_bytes() == searched_raw and report.get('vocabulary') is None
        and report.get('retained_vocabulary') == {
            'used_for_selected_model': False, 'model': 'synthetic-tag-based'}, report)
    record.write_bytes(raw)
    code, report = invoke('--retain-wording', 'low angle', '--reason', 'Keep the commissioned viewpoint.')
    add('retaining wording still requires a real previous search',
        code != 0 and record.read_bytes() == raw
        and any('run --search-vocabulary before --retain-wording' in error for error in report['errors']), report)

    choose('none')
    with patch.object(selection, '_resources', side_effect=AssertionError('unexpected vocabulary acquisition')):
        code, report = invoke('--search-vocabulary')
    add('the shared wording command preserves the declared absence of a text surface',
        code != 0 and record.read_bytes() == raw
        and any('no text prompt surface' in error for error in report['errors']), report)


def main() -> int:
    value = fixture()
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: Any = None) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    add("valid synthetic vocabulary passes validation", validate_vocabulary(value) is value)
    exact = search_vocabularies([value], "low angle", limit=1)
    add("exact term search ranks the exact term first", bool(exact and exact[0].term == "low angle"), [r.as_json() for r in exact])
    alias = search_vocabularies([value], "worm's-eye view", limit=1)
    add("alias search resolves the canonical term", bool(alias and alias[0].term == "low angle"), [r.as_json() for r in alias])
    close = search_vocabularies([value], "close-up", limit=1)
    add("entry descriptions are optional and omitted when absent", bool(close and close[0].description is None), [r.as_json() for r in close])
    desc = search_vocabularies([value], "diffuse illumination", limit=1)
    add("description text participates in retrieval", bool(desc and desc[0].term == "soft light"), [r.as_json() for r in desc])
    filtered = search_vocabularies([value], "angle", category_filters=["Camera"])
    add("category filters return matching rows and exclude unrelated categories", bool(filtered and all(r.category == "Camera" for r in filtered)), [r.as_json() for r in filtered])
    punctuation = search_vocabularies([value], ";D", limit=5)
    add("punctuation-bearing terms remain distinct and searchable", bool(punctuation and punctuation[0].term == ";D" and all(r.term != ":D" for r in punctuation)), [r.as_json() for r in punctuation])
    categories = list_categories([value])
    add("category listing is deterministic", [r["name"] for r in categories] == ["Camera", "Eye Colors", "Eye States", "Lighting", "Subject Count"], categories)
    add("distinct punctuation-bearing terms pass uniqueness validation", validate_vocabulary(copy.deepcopy(value)) is not None)
    dup = copy.deepcopy(value); dup["categories"][0]["entries"].append({"term": "LOW ANGLE"})
    add("duplicate terms in one category are rejected", expect_error(lambda: validate_vocabulary(dup)))
    bad_alias = copy.deepcopy(value); bad_alias["categories"][0]["entries"][0]["aliases"] = ["Low Angle"]
    add("an alias cannot repeat its canonical term", expect_error(lambda: validate_vocabulary(bad_alias)))
    with tempfile.TemporaryDirectory(prefix="cpb-prompt-vocabulary-") as temp:
        path = Path(temp) / "dictionary.json"
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        add("a UTF-8 dictionary round-trips through the file loader", load_vocabulary(path) == value)
        record = Path(temp) / "lookups.json"
        with contextlib.redirect_stdout(io.StringIO()):
            code = search_main(["low angle", "--dictionary", str(path), "--limit", "1",
                                "--record", str(record), "--element", "camera"])
        recorded = json.loads(record.read_text(encoding="utf-8")) if record.is_file() else None
        add("a recorded search appends its query and returned terms in the catalog lookup shape",
            code == 0 and recorded == {"artifact_type": "prompt-retrieval-record", "elements": [
                {"element": "camera", "queries": ["low angle"], "inspected_records": ["low angle"]}]}, recorded)
        marked = recorded and mark_outcome(recorded, "camera", adopted="low angle")
        add("a returned term can be marked adopted",
            bool(marked) and validate_prompt_retrieval_record(marked)["ok"], marked)

        single, many = Path(temp) / "single.json", Path(temp) / "many.json"
        queries = {"camera": ["low angle", "close-up"], "lighting": "soft light"}
        with contextlib.redirect_stdout(io.StringIO()):
            for element, query in (("camera", "low angle"), ("camera", "close-up"), ("lighting", "soft light")):
                search_main([query, "--dictionary", str(path), "--record", str(single), "--element", element])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = search_main(["--dictionary", str(path), "--queries", json.dumps(queries), "--record", str(many)])
        report = json.loads(output.getvalue())
        add("one run answers several queries and records each under its element exactly as single searches do",
            code == 0 and many.read_text(encoding="utf-8") == single.read_text(encoding="utf-8")
            and [(row["element"], row["query"]) for row in report["searches"]]
            == [("camera", "low angle"), ("camera", "close-up"), ("lighting", "soft light")],
            report)
        repeated = Path(temp) / "repeated.json"
        with contextlib.redirect_stdout(io.StringIO()):
            code = search_main(["--dictionary", str(path), "--record", str(repeated),
                                "--queries", '{"camera": ["low angle"], "camera": ["close-up"]}'])
        add("a queries object that names one element twice is refused before anything is recorded",
            code == 2 and not repeated.exists())

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = retrieval_main([str(many), "--element", "camera", "--adopted", "low angle", "--adopted", "close-up"])
        report = json.loads(output.getvalue())
        kept = json.loads(many.read_text(encoding="utf-8"))["elements"][0].get("adopted_records")
        add("several --adopted records for one element are all kept",
            code == 0 and kept == ["low angle", "close-up"]
            and report["marked"][0]["adopted_records"] == ["low angle", "close-up"], report)
        add("remaining work names the element rather than its position",
            len(report["remaining"]) == 1
            and "element 'lighting' has no outcome" in report["remaining"][0]
            and "--unused REASON" in report["remaining"][0],
            report["remaining"])

        # The same authored decisions must have identical effects whether they
        # are submitted individually, inline as a group, or from a JSON file.
        original = {"artifact_type": "prompt-retrieval-record", "elements": [
            {"element": "camera", "queries": ["low angle"], "inspected_records": ["low angle", "close-up"]},
            {"element": "lighting", "queries": ["soft light"], "inspected_records": []},
            {"element": "mood", "queries": ["stillness"], "inspected_records": []},
            {"element": "setting", "queries": ["room"], "inspected_records": []},
        ]}
        decisions = [
            {"element": "camera", "adopted": ["low angle", "close-up"]},
            {"element": "lighting", "composed": "soft light", "reason": "Use the inspected visual relationship."},
            {"element": "mood", "unused": "This investigation does not contribute to this frame."},
        ]
        individually = Path(temp) / "individual-marks.json"
        grouped = Path(temp) / "grouped-marks.json"
        from_file = Path(temp) / "file-marks.json"
        decisions_file = Path(temp) / "marks.json"
        raw = json.dumps(original).encode('utf-8')
        for target in (individually, grouped, from_file):
            target.write_bytes(raw)
        decisions_file.write_text(json.dumps(decisions), encoding='utf-8')
        single_reports = []
        for arguments in (
            ['--element', 'camera', '--adopted', 'low angle', '--adopted', 'close-up'],
            ['--element', 'lighting', '--composed', 'soft light', '--reason', 'Use the inspected visual relationship.'],
            ['--element', 'mood', '--unused', 'This investigation does not contribute to this frame.'],
        ):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = retrieval_main([str(individually), *arguments])
            single_reports.append((code, json.loads(output.getvalue())))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = retrieval_main([str(grouped), '--marks-json', json.dumps(decisions)])
        grouped_report = json.loads(output.getvalue())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            file_code = retrieval_main([str(from_file), '--marks-file', str(decisions_file)])
        file_report = json.loads(output.getvalue())
        add('single and grouped decisions retain identical adopted, composed and unused outcomes and remaining work',
            code == file_code == 0 and all(result == 0 for result, _ in single_reports)
            and individually.read_bytes() == grouped.read_bytes() == from_file.read_bytes()
            and grouped_report == file_report
            and grouped_report['marked'] == [report['marked'][0] for _, report in single_reports]
            and len(grouped_report['remaining']) == 1 and "element 'setting' has no outcome" in grouped_report['remaining'][0],
            grouped_report)

        invalid_groups = [
            ([decisions[0], {'element': 'missing', 'unused': 'Not used.'}], 'no recorded lookup'),
            ([decisions[0], {'element': 'lighting', 'adopted': ['not inspected']}], 'not inspected'),
            ([decisions[0], {'element': 'lighting', 'composed': '  ', 'reason': 'A reason.'}], 'mark it with'),
            ([decisions[0], {'element': 'lighting', 'composed': ['not a string'], 'reason': 'A reason.'}], 'mark it with'),
            ([decisions[0], {'element': 'lighting', 'composed': 'soft light', 'reason': '  '}], 'mark it with'),
            ([decisions[0], {'element': 'lighting', 'unused': '  '}], 'mark it with'),
            ([decisions[0], {'element': 'lighting', 'adopted': 'not an array'}], 'must be an array'),
            ([decisions[0], {'element': 'camera', 'unused': 'Contradictory later decision.'}], 'repeats element'),
            ([decisions[0], {'element': 'lighting', 'unused': 'Not used.', 'extra': True}], 'unknown fields'),
            ([], 'non-empty array'),
        ]
        for invalid, expected in invalid_groups:
            grouped.write_bytes(raw)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = retrieval_main([str(grouped), '--marks-json', json.dumps(invalid)])
            bad_report = json.loads(output.getvalue())
            add('invalid grouped decisions preserve the whole original record: ' + expected,
                code != 0 and grouped.read_bytes() == raw and expected in ' '.join(bad_report['errors']), bad_report)

        grouped.write_bytes(raw)
        decisions_file.write_text('[{"element":"camera","element":"mood","unused":"x"}]', encoding='utf-8')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = retrieval_main([str(grouped), '--marks-file', str(decisions_file)])
        bad_report = json.loads(output.getvalue())
        add('duplicate JSON keys in the decisions file cannot silently replace an authored choice',
            code != 0 and grouped.read_bytes() == raw and 'duplicate JSON key' in ' '.join(bad_report['errors']), bad_report)

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = retrieval_main([str(grouped), '--marks-json', json.dumps(decisions), '--reason', 'Unscoped reason'])
        bad_report = json.loads(output.getvalue())
        add('a grouped call rejects single-element flags instead of applying an unscoped reason',
            code != 0 and grouped.read_bytes() == raw and 'put each decision in the marks array' in ' '.join(bad_report['errors']), bad_report)

        settled = copy.deepcopy(original)
        settled['settled'] = True
        settled_raw = json.dumps(settled).encode('utf-8')
        grouped.write_bytes(settled_raw)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = retrieval_main([str(grouped), '--marks-json', json.dumps(decisions)])
        bad_report = json.loads(output.getvalue())
        add('grouped decisions cannot change a settled record',
            code != 0 and grouped.read_bytes() == settled_raw and 'unsettled retrieval record' in ' '.join(bad_report['errors']), bad_report)

        failed_record = Path(temp) / "failed-lookup.json"
        with contextlib.redirect_stdout(io.StringIO()):
            code = search_main(["local construction", "--dictionary", str(Path(temp) / "missing-dictionary.json"),
                                "--record", str(failed_record), "--element", "construction"])
        failed_value = json.loads(failed_record.read_text(encoding="utf-8"))
        failed_report = validate_prompt_retrieval_record(failed_value)
        add("a failed needed vocabulary lookup remains an unfinished investigation",
            code == 2 and failed_value["elements"] == [
                {"element": "construction", "queries": [], "inspected_records": []}]
            and not failed_report["ok"]
            and any("has no outcome" in error for error in failed_report["errors"]), failed_report)

        check_model_wording_command(Path(temp) / 'model-wording', add)

    ranking = ranking_fixture()
    knit = search_vocabularies([ranking], "cable knit")
    add("an entry holding every query word ranks above entries holding one of them",
        [row.term for row in knit] == ["aran sweater", "charger cable"], [r.as_json() for r in knit])
    pout = search_vocabularies([ranking], "pout")
    add("a query matches whole words, so 'pout' finds 'pouting' and not the 'spout' of a description",
        [row.term for row in pout] == ["pout", "pouting lips"], [r.as_json() for r in pout])

    commons = [load_vocabulary(COMMONS_DICTIONARY)]
    solo = search_vocabularies(commons, "solo", limit=40)
    named = ["solo" in words_of(row, description=False) for row in solo]
    add("commons 'solo': the exact term first, and every term naming solo above entries that only mention it",
        bool(solo) and solo[0].term == "solo" and named == sorted(named, reverse=True),
        [r.as_json() for r in solo[:8]])
    cable = search_vocabularies(commons, "cable knit", limit=40)
    both = [{"cable", "knit"} <= words_of(row) for row in cable]
    add("commons 'cable knit': entries holding both words rank above entries holding one",
        bool(cable) and both[0] and both == sorted(both, reverse=True), [r.as_json() for r in cable[:8]])
    literal = copy.deepcopy(value)
    literal['categories'][3]['entries'].append({
        'term': '[edition:2025]', 'description': 'A printed edition label including brackets and its year.'})
    reading = read_prompt([literal], '[edition:2025], closed eyes')
    add('literal punctuation and numeric content remain part of the lookup phrase',
        reading['text'][0]['written'] == '[edition:2025]'
        and reading['text'][0]['term'] == '[edition:2025]'
        and reading['text'][0]['definitions'][0]['entry'] == literal['categories'][3]['entries'][-1], reading)
    add('dictionary opposition remains complete source evidence',
        reading['text'][1]['definitions'][0]['entry'] == value['categories'][3]['entries'][0], reading)
    repeated = read_prompt([value], "blue eyes, green eyes")
    add(
        "each authored property receives its own dictionary evidence",
        [row["definitions"][0]["entry"]["description"] for row in repeated["text"]]
        == ["A blue iris.", "A green iris."],
        repeated,
    )
    crowded = read_prompt([value], "2girls, blue eyes, green eyes")
    add(
        "multiple-figure guidance remains attached to the dictionary definition",
        crowded["text"][0]["definitions"][0]["category_definition"]["multiple_figures_terms"] == ["2girls"],
        crowded["text"][0],
    )
    alone = read_prompt([value], "solo, blue eyes, green eyes")
    add(
        "scene scope does not change retrieved property definitions",
        alone["text"][1:] == crowded["text"][1:],
        alone,
    )
    alternate = copy.deepcopy(value)
    alternate["name"] = "Second authored dictionary"
    alternate["categories"][2]["entries"][0].update({
        "description": "A second source's description of blue eyes.",
        "usage_notes": ["Review subject-specific markings."],
        "part": "eyes", "hides": ["upper iris"], "fragile_at_close_scale": True,
    })
    evidence = read_prompt([value, alternate], "blue eyes, an unlisted term", "blue eyes")
    definitions = evidence["text"][0]["definitions"]
    add("multiple dictionary definitions and all authored entry fields survive lookup",
        len(definitions) == 2 and definitions[1]["entry"] == alternate["categories"][2]["entries"][0]
        and definitions[0]["entry"] == value["categories"][2]["entries"][0], definitions)
    add("overlapping channels retain equal dictionary evidence without a semantic verdict",
        evidence["negative"][0]["definitions"] == definitions and set(evidence) == {"text", "negative"}, evidence)
    add("unlisted text remains visible without inferred meaning",
        evidence["text"][1]["known"] is False and evidence["text"][1]["definitions"] == []
        and evidence["text"][1]["written"] == "an unlisted term", evidence["text"][1])

    forbidden = {"source", "source_id", "source_section", "disposition", "blocked_from_search", "requires_review"}
    fields = {key for category in value["categories"] for entry in category["entries"] for key in entry}
    add("the fixture contains no per-entry provenance or policy-control fields", not bool(fields & forbidden), sorted(fields & forbidden))

    output = {"ok": all(row["passed"] for row in checks), "checks": len(checks), "results": checks}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if output["ok"] else 1


if __name__ == "__main__":
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(main())
