#!/usr/bin/env python3
"""Executable, explicitly synthetic integration checks for evidence tools."""
from __future__ import annotations
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import artifact_review as ar
import evaluation_evidence as ev
import execution_contract as c
import production_evidence as media
import production_fixtures
import production_operations as w
import production_case_fixtures as fixtures


class ImagePresentationTests(unittest.TestCase):
    def test_decoded_formats_supply_their_real_extensions_and_media_types(self):
        from PIL import Image
        for image_format, suffix, media_type in (
                ('PNG', '.png', 'image/png'), ('JPEG', '.jpg', 'image/jpeg'),
                ('WEBP', '.webp', 'image/webp'), ('GIF', '.gif', 'image/gif'),
                ('TIFF', '.tiff', 'image/tiff')):
            with self.subTest(image_format=image_format):
                buffer = io.BytesIO()
                Image.new('RGB', (7, 5), (60, 90, 120)).save(buffer, format=image_format)
                raw = buffer.getvalue()
                result = media.image_presentation(raw)
                self.assertEqual((result['suffix'], result['media_type']), (suffix, media_type))
                self.assertEqual((result['media']['format'], result['media']['width'],
                                  result['media']['height']), (image_format, 7, 5))
                self.assertEqual(ar.attachment(raw), (suffix, 'image'))

    def test_image_headers_and_truncated_images_are_not_image_previews(self):
        from PIL import Image
        buffer = io.BytesIO()
        Image.new('RGB', (7, 5), (60, 90, 120)).save(buffer, format='PNG')
        for raw in (b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'RIFF\x00\x00\x00\x00WEBP',
                    buffer.getvalue()[:45]):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    media.image_presentation(raw)
                self.assertNotEqual(ar.attachment(raw)[1], 'image')

    def test_export_action_pins_an_absolute_studio_without_creating_output(self):
        from contextlib import chdir
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'studio'
            root.mkdir()
            with chdir(folder):
                action = ar.candidate_image_action(Path('studio'), 'synthetic-run', 'a' * 64)
            self.assertEqual(action['argv'][action['argv'].index('--studio') + 1], str(root.resolve()))
            self.assertEqual(list(root.iterdir()), [])
            self.assertFalse(action['requires_author_input'])


class EvidenceToolsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._text_template = fixtures.CaseTemplate.for_class(cls, fixtures.external_text_inputs)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        case, metadata = fixtures.CaseTemplate.for_test(self, Path(temporary.name),
            fixtures.external_text_inputs, self._text_template)
        self.fixture = fixtures.ExternalTextCase(case['root'], metadata['spec'])
        self.root = self.fixture.root

    def captured(self):
        return self.fixture.candidate()

    def captured_pair(self):
        """Receive two actual fixture outputs within one declared host call."""
        run = self.fixture.prepare()
        production_fixtures.handoff(self.root, run, 'synthetic evidence host', 'manual')
        authorization = production_fixtures.grant(self.root, run, w.external_intent(self.root, run, 2))
        w.claim_external(self.root, run, 2, authorization)
        paths = ['first.txt', 'second.txt']
        candidates = []
        for path, text in zip(paths, ('One lamp.\n', 'A single lamp stands in the room.\n'), strict=True):
            self.fixture.write(path, text)
            candidates.append(w.capture(self.root, run, path,
                'An actual synthetic delegated text result; no model-quality claim.'))
        self.fixture.write('host-receipt.json', {'synthetic': True, 'status': 'received', 'files': paths})
        w.receive_external(self.root, run, response_file='host-receipt.json', artifacts=paths, final=True,
                           reason='The synthetic host returned both declared text results.')
        return run, candidates

    def reviewed(self):
        run, candidate = self.fixture.candidate()
        self.fixture.record_review(run, candidate)
        return run, candidate

    def study(self, run=None, candidate=None):
        if run:
            task = w.load_run(self.root, run)[1]['task']
        else:
            task = self.fixture.spec
        criterion = task['criteria'][0]
        return {'purpose': 'Synthetic exercise of evidence handling, not image quality.',
                'cases': [{'id': 'empty-scene', 'origin': 'constructed-case',
                           'origin_note': 'An explicitly synthetic no-cast test.',
                           'inputs': [task['sources'][0]['path']],
                           'criteria': [{'id': criterion['id'], 'dimension': 'declared condition',
                                         'kind': 'technical', 'text': criterion['text']}]}],
                'conditions': [{'id': 'condition-secret-alpha', 'description': 'Synthetic condition, not an older product.'}],
                'trials': [{'id': 'trial-1', 'case': 'empty-scene', 'condition': 'condition-secret-alpha',
                            'run': run, 'candidate': candidate, 'measurements': None}]}

    def save_study(self, study):
        (self.root / 'study.json').write_bytes(c.encoded(study))
        return 'study.json'

    def test_review_uses_pinned_inputs_and_real_output(self):
        run, candidate = self.captured()
        data, files = ar.build(self.root, run)
        self.assertTrue(data['current'])
        self.assertEqual(data['candidates'][0]['id'], candidate['sha256'])
        self.assertTrue(data['sources'][0]['file']['download'] in files)
        self.assertEqual(len(data['candidates']), 1)
        self.assertFalse(data['completion_recorded'])

    def test_review_reuses_the_digest_of_unchanged_installed_files(self):
        import read_context
        import shutil

        run, _ = self.captured()
        installed = w.ROOT.resolve()
        original_read = c.read
        original_decode = c.decode
        decoded = []

        def read(path, *args, **kwargs):
            if Path(path).resolve().is_relative_to(installed):
                raise AssertionError(f'an unchanged installed file was read again: {path}')
            return original_read(path, *args, **kwargs)

        with read_context.public_call():
            loaded = w.read_run(self.root, run)
            pins = loaded.evidence.read(loaded.prepared['implementation']['sha256'])

            def decode(raw, *args, **kwargs):
                if raw == pins:
                    decoded.append(raw)
                return original_decode(raw, *args, **kwargs)

            with patch.object(c, 'read', read), patch.object(c, 'decode', decode):
                data, files = ar.build(self.root, run)
                repeated, repeated_files = ar.build(self.root, run)
            dependencies = loaded.implementation_dependencies
            self.assertTrue(dependencies)
            self.assertTrue(all(item['space'] == 'skill' for item in dependencies))
        self.assertEqual(len(decoded), 1)
        self.assertEqual((repeated, repeated_files), (data, files))
        self.assertTrue(data['current'], data['changed_dependencies'])

        # A later installation edit still changes review freshness, while the
        # exported source and candidate bytes remain the saved observations.
        copied = self.root / 'installed-fixture'
        for item in dependencies:
            target = copied / item['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(installed / item['path'], target)
        changed = 'scripts/production_operations.py'
        path = copied / changed
        path.write_bytes(path.read_bytes() + b'\n')
        with patch.object(w, 'ROOT', copied):
            current, current_files = ar.build(self.root, run)
        self.assertFalse(current['current'])
        self.assertEqual(current['changed_dependencies'],
                         [{'space': 'skill', 'path': changed, 'reason': 'content changed'}])
        self.assertEqual(current_files, files)

    def test_no_artifact_is_not_a_generated_result(self):
        run = self.fixture.prepare()
        data, _ = ar.build(self.root, run)
        self.assertEqual(data['candidates'], [])
        self.assertIn('No candidate has been captured', ar.render(data))

    def test_every_candidate_is_visible(self):
        run, candidates = self.captured_pair()
        data, _ = ar.build(self.root, run)
        self.assertEqual(len(data['candidates']), 2)
        self.assertEqual({row['id'] for row in data['candidates']},
                         {row['sha256'] for row in candidates})

    def test_stale_file_shows_original_saved_bytes(self):
        run, _ = self.captured()
        data, original = ar.build(self.root, run)
        f = data['candidates'][0]['files'][0]
        (self.root / f['path']).write_text('CHANGED AFTER CAPTURE', encoding='utf-8')
        changed, files = ar.build(self.root, run)
        self.assertFalse(changed['current'])
        self.assertEqual(files[f['download']], original[f['download']])
        self.assertIn('STALE', ar.render(changed))

    def test_source_change_is_separate_from_saved_evidence(self):
        run, _ = self.captured()
        task = w.load_run(self.root, run)[1]['task']
        (self.root / task['sources'][0]['path']).write_text('Changed source', encoding='utf-8')
        self.assertFalse(ar.build(self.root, run)[0]['current'])

    def test_html_is_escaped(self):
        run, _ = self.captured()
        data, _ = ar.build(self.root, run)
        data['direction']['purpose'] = '</pre><script>bad()</script>'
        output = ar.render(data)
        self.assertNotIn('<script>', output)
        self.assertIn('&lt;script&gt;', output)

    def test_active_file_types_are_not_published_as_html(self):
        self.assertEqual(ar.attachment(b'<html><script>bad()</script>'), ('.txt', 'text'))
        self.assertEqual(ar.attachment(b'<svg onload="bad()"/>'), ('.txt', 'text'))

    def test_export_does_not_change_production_receipts(self):
        run, _ = self.reviewed()
        before = w.load_run(self.root, run)[3]
        result = ar.export(self.root, run, 'reviews/actual')
        self.assertTrue(Path(result['html']).is_file())
        self.assertEqual(before, w.load_run(self.root, run)[3])
        inventory = json.loads((Path(result['output']) / 'files.json').read_text(encoding='utf-8'))
        for name, entry in inventory.items():
            self.assertEqual(c.digest((Path(result['output']) / name).read_bytes()), entry['sha256'])

    def test_owner_allowance_exports_saved_witness_and_original_failed_review(self):
        import production_fixtures
        run, candidate = self.captured()
        review = self.fixture.review_data(run, candidate)
        review['checks'][0].update(verdict='fail', reason='The synthetic candidate differs from the declared condition.')
        production_fixtures.cite_failed_requests(self.root, run, review)
        review['unresolved'] = ['The declared difference needs a use decision.']
        self.fixture.record_review(run, candidate, review)
        evidence_path = 'owner-selection.txt'
        raw = b'Synthetic owner instruction: select this candidate and accept its declared difference.\n'
        self.fixture.write(evidence_path, raw)
        selection = w.draft_selection(self.root, run, candidate['sha256'])
        selection.update(reason='The synthetic owner accepts this one assessed exception.',
                         owner_acceptance={'principal': w.load_run(self.root, run)[1]['authority']['issuer'],
                                           'evidence': {'path': evidence_path, 'sha256': c.digest(raw), 'locator': 'whole'},
                                           'criteria': [review['checks'][0]['criterion']], 'unresolved_indices': [0],
                                           'reason': 'Explicit synthetic instruction accepts this candidate difference.'})
        production_fixtures.selection(self.root, run, selection)
        self.fixture.write('selection.json', selection)
        w.select(self.root, run, 'selection.json')
        self.fixture.write(evidence_path, 'Changed live file after the selection.\n')
        report, files = ar.build(self.root, run)
        witness = report['selections'][0]['evidence'][0]
        self.assertEqual(files[witness['download']], raw)
        self.assertEqual(witness['locator'], 'whole')
        self.assertEqual(report['candidates'][0]['reviews'][0]['review']['checks'][0]['verdict'], 'fail')
        self.assertEqual(report['selections'][0]['owner_acceptance'], selection['owner_acceptance'])
        rendered = ar.render(report)
        self.assertIn('The recorded review remains unchanged.', rendered)
        self.assertIn(raw.decode().strip(), rendered)

    def test_export_never_overwrites_existing_output(self):
        run, _ = self.captured()
        ar.export(self.root, run, 'reviews/snapshot')
        with self.assertRaises(ValueError):
            ar.export(self.root, run, 'reviews/snapshot')

    def test_candidate_image_export_requires_a_declared_image(self):
        run, candidate = self.captured()
        with self.assertRaisesRegex(ValueError, 'captured image candidate'):
            ar.export_candidate_image(self.root, run, candidate['sha256'], 'reviews/text-as-image')
        self.assertFalse((self.root / 'reviews/text-as-image').exists())

    def test_export_path_escape_and_canon_target(self):
        run, _ = self.captured()
        for path in ['../outside', 'canon/report', 'reviews/../../outside']:
            with self.subTest(path=path), self.assertRaises(ValueError):
                ar.export(self.root, run, path)

    def test_export_symlink_refused(self):
        run, _ = self.captured()
        (self.root / 'reviews').symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            ar.export(self.root, run, 'reviews/report')

    def test_corrupt_saved_artifact_refused(self):
        run, candidate = self.captured()
        directory = w.load_run(self.root, run)[0]
        (directory / 'objects' / candidate['data']['files'][0]['sha256']).write_bytes(b'corrupt')
        with self.assertRaises(ValueError):
            ar.build(self.root, run)

    def test_pending_trial_does_not_become_a_zero_measurement(self):
        data, _, _ = ev.build(self.root, self.save_study(self.study()))
        self.assertEqual(data['trials'][0]['state'], 'not-run')
        self.assertIsNone(data['summary'][0]['assessed_pass_fraction'])
        self.assertEqual(data['summary'][0]['counts']['missing'], 1)
        self.assertIsNone(data['metrics'][0]['reported_metrics']['total_tokens']['mean'])

    def test_unreviewed_is_not_failure(self):
        run, candidate = self.captured()
        data, _, _ = ev.build(self.root, self.save_study(self.study(run, candidate['sha256'])))
        self.assertEqual(data['trials'][0]['state'], 'not-reviewed')
        self.assertEqual(data['summary'][0]['counts']['fail'], 0)
        self.assertIsNone(data['summary'][0]['assessed_pass_fraction'])

    def test_review_aggregation_uses_actual_receipt(self):
        run, candidate = self.reviewed()
        data, _, _ = ev.build(self.root, self.save_study(self.study(run, candidate['sha256'])))
        self.assertEqual(data['trials'][0]['state'], 'reviewed')
        self.assertEqual(data['summary'][0]['counts']['pass'], 1)
        self.assertEqual(data['summary'][0]['kind'], 'technical')
        self.assertIsNone(data['metrics'][0]['reported_metrics']['elapsed_seconds']['mean'])

    def test_repeated_same_output_is_not_an_independent_trial(self):
        run, candidate = self.captured()
        spec = self.study(run, candidate['sha256'])
        spec['trials'].append({**spec['trials'][0], 'id': 'trial-2'})
        with self.assertRaisesRegex(ValueError, 'independent'):
            ev.build(self.root, self.save_study(spec))

    def test_other_candidate_from_same_run_not_independent(self):
        run, (candidate, other) = self.captured_pair()
        spec = self.study(run, candidate['sha256'])
        spec['trials'].append({**spec['trials'][0], 'id': 'trial-2', 'candidate': other['sha256']})
        with self.assertRaisesRegex(ValueError, 'independent'):
            ev.build(self.root, self.save_study(spec))

    def test_evaluation_preserves_source_bytes_and_missing_counts(self):
        run, candidate = self.captured()
        data, _, files = ev.build(self.root, self.save_study(self.study(run, candidate['sha256'])))
        source = data['trials'][0]['sources'][0]['file']
        self.assertEqual(c.digest(files[source['download']]), source['sha256'])
        self.assertEqual(data['trial_states'][0]['counts']['not-reviewed'], 1)
        self.assertEqual(data['trials'][0]['candidate_count'], 1)

    def test_candidate_must_be_explicit(self):
        run, _ = self.captured()
        with self.assertRaisesRegex(ValueError, 'specify the actual candidate'):
            ev.build(self.root, self.save_study(self.study(run)))

    def test_changed_case_inputs_not_treated_as_same_task(self):
        run, candidate = self.captured()
        spec = self.study(run, candidate['sha256'])
        (self.root / spec['cases'][0]['inputs'][0]).write_text('Different case', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'case input bytes'):
            ev.build(self.root, self.save_study(spec))

    def test_matching_criterion_id_with_different_text_refused(self):
        run, candidate = self.captured()
        spec = self.study(run, candidate['sha256'])
        spec['cases'][0]['criteria'][0]['text'] = 'A different test of expression.'
        with self.assertRaisesRegex(ValueError, 'criterion'):
            ev.build(self.root, self.save_study(spec))

    def test_nonfinite_and_boolean_metrics_refused(self):
        (self.root / 'meter.log').write_text('Synthetic meter evidence.', encoding='utf-8')
        for value in [True, -1, 'unknown']:
            (self.root / 'measure.json').write_bytes(c.encoded({'values': {'elapsed_seconds': value, 'total_tokens': None, 'tool_calls': None},
                'basis': 'Synthetic input validation.', 'evidence_path': 'meter.log'}))
            with self.assertRaises(ValueError):
                ev._measurements(self.root, 'measure.json')
        self.assertIsNone(ev._stats([3])['sample_stddev'])
        self.assertIsNone(ev._stats([])['mean'])
        self.assertEqual(ev._stats([1, 3])['mean'], 2)

    def test_blind_cards_do_not_contain_condition_labels_or_operator_key(self):
        run, candidate = self.reviewed()
        spec = self.study(run, candidate['sha256'])
        result = ev.export(self.root, self.save_study(spec), 'evaluations/blind', blind=True)
        folder = Path(result['output'])
        self.assertNotIn('condition-secret-alpha', (folder / 'index.html').read_text(encoding='utf-8'))
        self.assertFalse(Path(result['operator_key']).is_relative_to(folder))
        self.assertIn('condition-secret-alpha', Path(result['operator_key']).read_text(encoding='utf-8'))
        self.assertFalse((folder / 'evidence.json').exists())

    def test_evaluation_export_does_not_invoke_or_mutate_production(self):
        run, candidate = self.reviewed()
        before = w.load_run(self.root, run)[3]
        result = ev.export(self.root, self.save_study(self.study(run, candidate['sha256'])), 'evaluations/summary')
        self.assertEqual(result['models_called'], 0)
        self.assertEqual(before, w.load_run(self.root, run)[3])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    import io
    import json
    buffer = io.StringIO()
    result = unittest.TextTestRunner(stream=buffer, verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__('sys').modules[__name__]))
    errors = [str(test) + ': ' + detail for test, detail in result.failures + result.errors]
    print(json.dumps({'ok': result.wasSuccessful(), 'checks': result.testsRun,
                      'passed': result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped),
                      'skipped': len(result.skipped), 'errors': errors,
                      'scope': 'constructed correctness tests; no model-quality claim',
                      'details': buffer.getvalue()}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result.wasSuccessful() else 1)
