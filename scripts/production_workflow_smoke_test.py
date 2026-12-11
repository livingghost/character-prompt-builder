#!/usr/bin/env python3
"""Current-form tests for actual production evidence and execution edges."""
from __future__ import annotations
import production_workflow as production_workflow_cli
import argparse
import copy
import contextlib
import errno
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from functools import cached_property
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import execution_contract as c
import execution_routes as routes
import production_operations as w
import production_binding as binding
import work_ledger as ledger
import production_fixtures as fixture
import production_case_fixtures as case_fixtures


ROOT=Path(__file__).resolve().parents[1]


class ProductionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._text_template = case_fixtures.CaseTemplate.for_class(cls, case_fixtures.external_text_inputs)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.scratch = Path(self.temp.name)

    @cached_property
    def _inputs(self):
        return case_fixtures.CaseTemplate.for_test(self, self.scratch,
            case_fixtures.external_text_inputs, self._text_template)

    @property
    def root(self):
        return self._inputs[0]['root']

    @property
    def spec(self):
        return self._inputs[1]['spec']

    write = case_fixtures.ExternalTextCase.write
    save_spec = case_fixtures.ExternalTextCase.save_spec
    prepare = case_fixtures.ExternalTextCase.prepare
    candidate = case_fixtures.ExternalTextCase.candidate
    review_data = case_fixtures.ExternalTextCase.review_data
    record_review = case_fixtures.ExternalTextCase.record_review
    select = case_fixtures.ExternalTextCase.select
    finish = case_fixtures.ExternalTextCase.finish

    def test_impact_names_the_runs_that_used_a_material(self):
        import scene_persona
        import scene_material_smoke_test as material
        material.fixture(self.root); scene_persona.build(self.root,'plan.json','scene-material')
        self.spec.update(route='performance',features=['scene-persona'],
                         scene_materials=[{'plan':'plan.json','bundle':'scene-material'}])
        self.save_spec()
        run,candidate=self.candidate(); self.record_review(run,candidate); self.select(run,candidate)
        rows=scene_persona.impact(self.root)['scenes']
        self.assertEqual([(row['material'],row['runs']) for row in rows],
                         [('scene-material/material.json',[{'run':run,'selection_recorded':True}])])
    def test_routes_all_owners_and_dependencies(self): self.assertTrue(routes.validate()['ok'])
    def test_uuid_identity(self): self.assertEqual(uuid.UUID(self.prepare()).version,7)
    def test_dispatcher_without_references_uses_the_offering_parameter_schema(self):
        from catalog_api import configure_pack_runtime
        self.enterContext(fixture.scratch_home(self.scratch / 'pack-home'))
        self.addCleanup(configure_pack_runtime, None)

        def declares_reference_delivery(pack):
            models = c.load(pack / 'records/models.json')
            model = models['records'][0]
            offering = model['offerings'][0]
            offering['schema_snapshot'] = 'resources/schema.json'
            case_fixtures.write(pack / offering['schema_snapshot'], {
                'artifact_type': 'observed-parameter-schema', 'model_id': model['id'],
                'service': 'synthetic', 'model_identifier': offering['model_identifier'],
                'observed_at': offering['observed_at'], 'source': 'Synthetic interface fixture.',
                'schema': {'type': 'object'}})
            basis = 'Synthetic attached-reference delivery evidence.'
            case_fixtures.write(pack / 'resources/reference-basis.txt', basis)
            prefix = '@pack/' + case_fixtures.PACK_ID + '/resources/'
            contract = {'artifact_type': 'reference-render-contract', 'mode': 'authored-rendition', 'fields': [],
                'dialects': ['synthetic-prose'], 'target': {'service': 'synthetic',
                    'model_identifier': offering['model_identifier'], 'operation': 'generate'},
                'basis': {'path': prefix + 'reference-basis.txt', 'locator': 'whole',
                          'sha256': c.digest(c.read(pack / 'resources/reference-basis.txt'))}}
            case_fixtures.write(pack / 'resources/reference-contract.json', contract)
            offering['reference_instruction_transport'] = {'mode': contract['mode'],
                'contract': {'path': prefix + 'reference-contract.json', 'sha256': c.content_id(contract)}}
            case_fixtures.write(pack / 'records/models.json', models)

        selected = case_fixtures.create(self.scratch / 'image-studio', self.scratch / 'runtime',
                                       configure_pack=declares_reference_delivery)
        root, task = selected['root'], selected['task']
        task['generation'].pop('request_validation')
        case_fixtures.write(root / 'task.json', task)
        run = w.prepare(root, 'task.json')['run']
        loaded = w.read_run(root, run)
        package = loaded.artifacts['package.json']
        self.assertIsNone(package['request_validation']['execution_policy'])
        self.assertEqual(package['generation_payload']['reference_text']['mode'], 'none')
        request = c.load(loaded.directory / 'request-preview.json')
        self.assertEqual(request['count'], task['generation']['count'])

    def test_task_template_validates_with_the_printed_series_id(self):
        import subprocess,sys
        task=c.load(ROOT/'templates/realization/production-task.json')
        with self.assertRaisesRegex(ValueError,r'python scripts/production_workflow\.py new-production-id'): w.validate_task(task)
        printed=subprocess.run([sys.executable,str(ROOT/'scripts/production_workflow.py'),'new-production-id'],
                               capture_output=True,text=True,encoding='utf-8',check=True).stdout
        task['production_id']=json.loads(printed)['production_id']
        self.assertEqual(w.validate_task(task)['route'],'development')
    def test_authority_template_shows_a_checked_stop_condition(self):
        import production_permissions as permissions
        authority=c.load(ROOT/'templates/realization/production-authority.json')
        w.schema_check(authority,'authority'); permissions.validate(authority,authority['task_id'])
        self.assertEqual([set(x) for x in authority['stop_conditions']],[{'id','text'}])
    def test_consumer_excludes_raw_dossier(self):
        run=self.prepare(); self.assertNotIn('PRIVATE_SOURCE_NOT_FOR_CONSUMER',c.read(w.run_dir(self.root,run)/'consumer.json').decode())
    def test_exact_binding(self):
        run=self.prepare(); b=binding.create(self.root,run,'Describe one lamp.\n'); binding.validate(b,'Describe one lamp.\n')
    def test_wrong_delivery_binding(self):
        run=self.prepare()
        with self.assertRaises(ValueError): binding.create(self.root,run,'Another picture.')
    def test_binding_changed_without_digest(self):
        run=self.prepare(); b=binding.create(self.root,run,'Describe one lamp.\n'); b['consumer']['instructions']='changed'
        with self.assertRaises(ValueError): binding.validate(b,'Describe one lamp.\n')
    def test_authored_instructions_have_their_own_consumer_field(self):
        run=self.prepare(); b=binding.create(self.root,run,'Describe one lamp.\n')
        self.assertEqual(b['consumer']['instructions'], 'Describe one lamp.\n')
    def test_production_criteria_keep_their_separate_owner(self):
        run=self.prepare(); b=binding.create(self.root,run,'Describe one lamp.\n')
        self.assertEqual(b['consumer']['instructions'], 'Describe one lamp.\n')
        self.assertEqual(b['consumer']['criteria'], self.spec['criteria'])
    def test_no_handoff_no_capture(self):
        run=self.prepare(); self.write('out.txt','lamp')
        with self.assertRaises(ValueError): w.capture(self.root,run,'out.txt','test')
    def test_no_output_no_completion(self):
        run=self.prepare()
        with self.assertRaises(ValueError): w.complete(self.root,run)
    def test_missing_artifact(self):
        run=self.prepare(); fixture.handoff(self.root,run,'test','manual')
        with self.assertRaises(ValueError): w.capture(self.root,run,'absent.txt','test')
    def test_empty_artifact(self):
        run=self.prepare(); fixture.handoff(self.root,run,'test','manual'); self.write('empty','')
        with self.assertRaises(ValueError): w.capture(self.root,run,'empty','test')
    def test_changed_source(self):
        run=self.prepare(); saved=w.load_run(self.root,run)
        source = next(item['path'] for item in self.spec['sources'] if item['id'] == 'brief')
        self.write(source,'changed')
        report=w.status(self.root,run)['runs'][0]
        self.assertEqual((report['readiness'],report['freshness_diagnostics']),('ready',[]))
        self.assertIn(('SOURCE_CHANGED','warning',source),
                      [(item['code'],item['severity'],item['file']) for item in report['freshness_notices']])
        self.assertEqual(w.load_run(self.root,run),saved)
    def test_changed_delivery(self):
        run=self.prepare(); saved=w.load_run(self.root,run)
        self.write('delivery.txt','changed')
        report=w.status(self.root,run)['runs'][0]
        self.assertEqual((report['readiness'],report['freshness_diagnostics']),('ready',[]))
        self.assertIn(('SOURCE_CHANGED','warning','delivery.txt'),
                      [(item['code'],item['severity'],item['file']) for item in report['freshness_notices']])
        self.assertEqual(w.load_run(self.root,run),saved)
    def test_changed_criteria(self):
        run=self.prepare(); saved=w.load_run(self.root,run)
        self.spec['criteria'][0]['text']='changed'; self.save_spec()
        report=w.status(self.root,run)['runs'][0]
        self.assertEqual((report['readiness'],report['freshness_diagnostics']),('ready',[]))
        self.assertIn(('SOURCE_CHANGED','warning','task.json'),
                      [(item['code'],item['severity'],item['file']) for item in report['freshness_notices']])
        self.assertEqual(w.load_run(self.root,run),saved)
    def test_changed_task_only_note(self):
        run=self.prepare(); saved=w.load_run(self.root,run)
        self.spec['delivery']['translation_notes']='Different meaning'; self.save_spec()
        report=w.status(self.root,run)['runs'][0]
        self.assertEqual((report['readiness'],report['freshness_diagnostics']),('ready',[]))
        self.assertIn(('SOURCE_CHANGED','warning','task.json'),
                      [(item['code'],item['severity'],item['file']) for item in report['freshness_notices']])
        self.assertEqual(w.load_run(self.root,run),saved)
    def test_unknown_feature(self):
        self.spec['features']=['missing']; self.write('task.json',self.spec)
        with self.assertRaises(ValueError): self.prepare()
    def test_persona_source_required(self):
        self.spec['features']=['persona']; self.save_spec()
        with self.assertRaises(ValueError): self.prepare()
    def test_explicit_persona_source(self):
        self.spec['features']=['persona']; self.spec['sources'][0]['role']='persona'
        fixture.bind_work_basis(self.root, self.spec, focus='supporting-setting')
        self.save_spec(); self.assertTrue(w.status(self.root,self.prepare())['ok'])
    def test_nonadopted_sources_not_forced(self):
        self.spec['sources'][0]['disposition']='considered-not-used'
        fixture.bind_work_basis(self.root, self.spec, focus='supporting-setting')
        self.save_spec(); self.assertTrue(w.status(self.root,self.prepare())['ok'])
    def test_no_world_view_for_required_route(self):
        self.spec['route']='world-realization'; self.save_spec()
        with self.assertRaises(ValueError): self.prepare()
    def test_unknown_route(self):
        self.spec['route']='unknown'; self.write('task.json',self.spec)
        with self.assertRaises(ValueError): self.prepare()
    def test_duplicate_json(self):
        with self.assertRaises(ValueError): c.decode(b'{"a":1,"a":2}')
    def test_nonfinite_json(self):
        with self.assertRaises(ValueError): c.decode(b'{"a":NaN}')
    def test_path_escape(self):
        self.spec['delivery']['path']='../outside'; self.save_spec()
        with self.assertRaises(ValueError): self.prepare()
    def test_source_symlink(self):
        (self.root/'link').symlink_to(self.root/'brief.md'); self.spec['sources'][0]['path']='link'; self.save_spec()
        with self.assertRaises(ValueError): self.prepare()
    def test_consumer_integrity(self):
        run=self.prepare(); (w.run_dir(self.root,run)/'consumer.json').write_text('{}',encoding='utf-8'); self.assertFalse(w.status(self.root,run)['ok'])
    def test_object_integrity(self):
        run=self.prepare(); p=next((w.run_dir(self.root,run)/'objects').iterdir()); p.write_bytes(b'bad'); self.assertFalse(w.status(self.root,run)['ok'])
    def test_receipt_integrity(self):
        import production_store as store
        run,ca=self.candidate()
        with store.transaction(self.root) as connection:
            connection.execute("UPDATE events SET body=? WHERE scope=? AND sequence=1",(b'{}',run))
        report=w.status(self.root,run)
        self.assertFalse(report['ok'])
        diagnostic=report['runs'][0]['diagnostics'][0]
        self.assertEqual(diagnostic['code'],'EVENT_CHAIN_CORRUPT')
        self.assertEqual(diagnostic['run'],run)
        self.assertEqual(diagnostic['event'],1)
    def test_unfinished_review_not_accepted(self):
        run,ca=self.candidate(); self.write('review.json',w.draft_review(self.root,run,ca['sha256']))
        with self.assertRaises(ValueError): w.review(self.root,run,'review.json')
    def test_review_missing_observation(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['observations']=[]
        with self.assertRaises(ValueError): self.record_review(run,ca,d)
    def test_line_range_bounds(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['observations'][0]['locator']={'kind':'lines','start':1,'end':99}
        with self.assertRaises(ValueError): self.record_review(run,ca,d)
    def test_valid_utf8_line_range(self):
        run,ca=self.candidate(content='One lamp.\nSecond line.\n'); d=self.review_data(run,ca); d['observations'][0]['locator']={'kind':'lines','start':2,'end':2}
        self.record_review(run,ca,d)
    def test_byte_range_bounds(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['observations'][0]['locator']={'kind':'bytes','start':0,'end':1}
        with self.assertRaises(ValueError): self.record_review(run,ca,d)
    def test_binary_artifact(self):
        self.spec['artifact']='binary'; self.save_spec()
        run,ca=self.candidate(name='binary.bin',content=b'\x00\xff\x12'); self.record_review(run,ca); self.select(run,ca); self.assertEqual(w.complete(self.root,run)['event'],'completion')
    def test_foreign_input_review(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['input_sha256']='a'*64
        with self.assertRaises(ValueError): self.record_review(run,ca,d)
    def test_foreign_candidate_review(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['candidate']='a'*64
        with self.assertRaises(ValueError): self.record_review(run,ca,d)
    def test_unknown_review_criterion(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['checks'][0]['criterion']='other'
        with self.assertRaises(ValueError): self.record_review(run,ca,d)
    def test_bad_observation_index(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['checks'][0]['observation_indices']=[22]
        with self.assertRaises(ValueError): self.record_review(run,ca,d)
    def test_hard_failure_blocks_selection(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['checks'][0]['verdict']='fail'; d['unresolved']=['The failed criterion needs a reviewed correction.']; self.record_review(run,ca,d)
        with self.assertRaises(ValueError): self.select(run,ca)
    def test_advisory_unused_is_allowed(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['checks'][1]['verdict']='not-applicable'; self.record_review(run,ca,d); self.select(run,ca)
    def test_unresolved_blocks_selection(self):
        run,ca=self.candidate(); d=self.review_data(run,ca); d['unresolved']=['Need an actual decision']; self.record_review(run,ca,d)
        with self.assertRaises(ValueError): self.select(run,ca)
    def test_captured_candidate_survives_source_edit(self):
        run,ca=self.candidate(); self.record_review(run,ca)
        self.write('output.txt','Changed output')
        self.select(run,ca)
        saved=ca['data']['files'][0]
        self.assertEqual(c.object_read(w.run_dir(self.root,run),saved['sha256']),b'One lamp.\n')
    def test_recorded_review_survives_source_edit(self):
        run,ca=self.candidate(); recorded=self.record_review(run,ca); self.write('review.json',{})
        self.select(run,ca)
        self.assertEqual(w.latest_review(w.load_run(self.root,run)[3],ca['sha256']),recorded)
    def test_recorded_selection_survives_source_edit(self):
        run,ca=self.candidate(); self.record_review(run,ca); selection=self.select(run,ca)
        self.write('selection.json',{})
        done=w.complete(self.root,run)
        self.assertEqual(done['data']['selection'],selection['sha256'])
    def test_new_review_supersedes_selection(self):
        run,ca=self.candidate(); self.record_review(run,ca); self.select(run,ca)
        d=self.review_data(run,ca); d['checks'][0]['verdict']='fail'; d['unresolved']=['The latest observation leaves the criterion unresolved.']; self.record_review(run,ca,d,name='review2.json')
        with self.assertRaises(ValueError): w.complete(self.root,run)
    def test_idempotent_handoff(self):
        run=self.prepare(); a=fixture.handoff(self.root,run,'test','manual'); b=fixture.handoff(self.root,run,'test','manual'); self.assertEqual(a,b)
    def test_changed_handoff_rejected(self):
        run=self.prepare(); fixture.handoff(self.root,run,'test','manual')
        with self.assertRaises(ValueError): fixture.handoff(self.root,run,'someone else','manual')
    def test_idempotent_capture(self):
        run,ca=self.candidate(); self.assertEqual(ca,w.capture(self.root,run,'output.txt','Synthetic fixture'))
    def test_publish_directory_retries_a_transient_refusal(self):
        staging=self.scratch/'.pending-x'; staging.mkdir(); target=self.scratch/'published'
        original=c._rename_exclusive; calls=[]
        def flaky(path,destination):
            calls.append(1)
            if len(calls)==1: raise PermissionError(13,'Permission denied')
            return original(path,destination)
        with patch.object(c,'_rename_exclusive',flaky): c.publish_directory(staging,target)
        self.assertTrue(target.is_dir()); self.assertFalse(staging.exists()); self.assertEqual(len(calls),2)
    def test_publish_directory_raises_a_persistent_refusal(self):
        staging=self.scratch/'.pending-y'; staging.mkdir(); target=self.scratch/'never'
        def refused(path,destination): raise PermissionError(13,'Permission denied')
        with patch.object(c,'_rename_exclusive',refused):
            with self.assertRaisesRegex(ValueError, 'ARTIFACT_PUBLISH_FAILED'): c.publish_directory(staging,target,patience=0.3)
        self.assertTrue(staging.is_dir()); self.assertFalse(target.exists())
    def test_data_file_lock_waits_for_its_owner(self):
        import threading
        held=threading.Event(); release=threading.Event(); waiting=threading.Event(); acquired=threading.Event()
        owner=ledger.work_dir(self.root)/ledger.LEDGER
        def holder():
            with c.file_lock(owner): held.set(); release.wait(10)
        def waiter():
            waiting.set()
            with c.file_lock(owner): acquired.set()
        t=threading.Thread(target=holder,daemon=True); t.start()
        contender=threading.Thread(target=waiter,daemon=True)
        try:
            self.assertTrue(held.wait(5)); contender.start(); self.assertTrue(waiting.wait(5))
            self.assertFalse(acquired.wait(0.05))
            release.set(); self.assertTrue(acquired.wait(5))
        finally:
            release.set(); t.join(5)
            if contender.ident is not None: contender.join(5)
    def concurrent_captures(self, artifacts, authorized):
        run = self.prepare()
        fixture.handoff(self.root, run, 'test', 'manual')
        token = fixture.grant(self.root, run, w.external_intent(self.root, run, authorized))
        w.claim_external(self.root, run, authorized, token)
        acquired = threading.Barrier(2)
        committed = threading.Event()
        caller = threading.local()
        tails = [None, None]
        verify = w.store._verified_history

        def held_history(scope, entries, *, connection=None):
            history = verify(scope, entries, connection=connection)
            if scope == run and connection is None and not getattr(caller, 'held', False):
                caller.held = True
                tails[caller.index] = history.tail
                acquired.wait(timeout=10)
                # Both callers acquired the same history. The second finishes
                # that read only after the first has committed its candidate.
                if caller.index == 1 and not committed.wait(timeout=10):
                    raise AssertionError('the first capture did not finish')
            return history

        def capture(index):
            caller.index = index
            try:
                return w.capture(self.root, run, artifacts[index], 'test')
            finally:
                if index == 0:
                    committed.set()

        with patch.object(w.store, '_verified_history', held_history), ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(capture, index) for index in range(2)]
        self.assertIsNotNone(tails[0])
        self.assertEqual(tails[0], tails[1])
        return run, results

    def test_concurrent_capture(self):
        self.write('output.txt', 'One lamp.')
        run, pending = self.concurrent_captures(('output.txt', 'output.txt'), authorized=1)
        results = [item.result() for item in pending]
        self.assertEqual(results[0], results[1])
        candidates = [row for row in w.read_run(self.root, run).rows if row['event'] == 'candidate']
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]['sha256'], results[0]['sha256'])

    def test_concurrent_distinct_captures_preserve_both_authorized_outputs(self):
        self.write('first.txt', 'One brass lamp.')
        self.write('second.txt', 'One glass lamp.')
        run, pending = self.concurrent_captures(('first.txt', 'second.txt'), authorized=2)
        results = [item.result() for item in pending]
        loaded = w.read_run(self.root, run)
        candidates = [row for row in loaded.rows if row['event'] == 'candidate']
        self.assertEqual([row['sha256'] for row in candidates], [row['sha256'] for row in results])
        self.assertEqual(candidates[1]['previous'], candidates[0]['sha256'])
        self.assertEqual([row['data']['files'][0]['path'] for row in candidates], ['first.txt', 'second.txt'])
        for candidate in candidates:
            item = candidate['data']['files'][0]
            self.assertEqual((loaded.directory / 'objects' / item['sha256']).read_bytes(),
                             (self.root / item['path']).read_bytes())

    def test_concurrent_distinct_capture_records_overreturn_without_changing_claim_limit(self):
        self.write('first.txt', 'One brass lamp.')
        self.write('second.txt', 'One glass lamp.')
        run, pending = self.concurrent_captures(('first.txt', 'second.txt'), authorized=1)
        received = [item.result() for item in pending]
        loaded = w.read_run(self.root, run)
        candidates = [row for row in loaded.rows if row['event'] == 'candidate']
        [claim] = [row for row in loaded.rows if row['event'] == 'external-claim']
        self.assertEqual([row['sha256'] for row in candidates], [row['sha256'] for row in received])
        self.assertEqual(claim['data']['count'], 1)
        self.assertEqual(len(candidates), 2)
    def test_idempotent_completion(self):
        run,done=self.finish(); self.assertEqual(done,w.complete(self.root,run))
    def test_no_new_artifact_after_completion(self):
        run,_=self.finish(); self.write('other.txt','Different')
        with self.assertRaises(ValueError): w.capture(self.root,run,'other.txt','new')
    def test_work_flags_alone_not_completion(self):
        run=self.prepare()
        ledger.step_done(self.root,1); ledger.step_done(self.root,2)
        with self.assertRaises(ValueError): ledger.finish(self.root,run)
    @case_fixtures.cold_case
    def test_complete_then_ledger_close_and_resume(self):
        run,done=self.finish(); ledger.step_done(self.root,1); ledger.step_done(self.root,2); ledger.finish(self.root,run)
        self.assertIsNone(ledger.read_current(self.root)); self.assertIsNone(w.status(self.root,run)['runs'][0]['next_action'])
    def test_wrong_task_completion(self):
        run,done=self.finish()
        with self.assertRaises(ValueError): w.verify_completion(self.root,run,'not-the-task')
    def test_unfinished_steps_still_block_finish(self):
        run,_=self.finish()
        with self.assertRaises(ValueError): ledger.finish(self.root,run)
    def test_prepared_input_finish_requires_actual_finished_steps_and_answers(self):
        run=self.prepare()
        ledger.step_done(self.root,1)
        state=ledger.finish_state(self.root,run,scope='prepared-input')
        self.assertFalse(state['ready_to_finish'])
        self.assertEqual([step['n'] for step in state['incomplete_steps']],[2])
        with self.assertRaisesRegex(ValueError,'not done'):
            ledger.finish(self.root,run,scope='prepared-input')
        ledger.step_done(self.root,2)
        question=ledger.block(self.root,'Which prepared input fulfills the synthetic request?')['questions'][-1]
        with self.assertRaisesRegex(ValueError,'open author questions'):
            ledger.finish(self.root,run,scope='prepared-input')
        self.assertEqual(len(ledger.finish_state(self.root,run,scope='prepared-input')['open_questions']),1)
        ledger.respond(self.root,question['question_id'],'The inspected synthetic input.',actor=fixture.ACTOR)
        self.assertTrue(ledger.finish_state(self.root,run,scope='prepared-input')['ready_to_finish'])
        with self.assertRaises(ValueError):ledger.finish(self.root,run)
        self.assertIsNotNone(ledger.read_current(self.root))
        self.assertFalse(any(row['event']=='finished' for row in ledger.read_ledger(self.root)))

    def test_prepared_input_finish_uses_exact_saved_owner_and_preserves_other_work(self):
        run=self.prepare()
        for n in (1,2):ledger.step_done(self.root,n)
        owning=ledger.read_current(self.root)
        ledger.suspend(self.root,reason='Continue separate synthetic work.')
        other=ledger.begin(self.root,'Unrelated synthetic task',['Still unfinished.'])
        saved_path=ledger.task_path(self.root,owning['task_id'])
        raw=saved_path.read_bytes()
        altered=c.load(saved_path);altered['task_id']=other['task_id']
        saved_path.write_bytes(c.encoded(altered))
        with self.assertRaisesRegex(ValueError,'saved task differs from the run owner'):
            ledger.finish(self.root,run,scope='prepared-input')
        saved_path.write_bytes(raw)
        closed=ledger.finish(self.root,run,scope='prepared-input')
        self.assertEqual(closed['task_id'],owning['task_id'])
        self.assertEqual(ledger.read_current(self.root),other)
        self.assertEqual(ledger.finish(self.root,run,scope='prepared-input'),closed)
        self.assertEqual(ledger.read_current(self.root),other)

    def test_prepared_input_finish_recovers_after_durable_journal(self):
        run=self.prepare()
        for n in (1,2):ledger.step_done(self.root,n)
        original=ledger.save_task
        def crash(root,task):
            if task.get('work_state')=='completed':raise OSError('Synthetic crash before task save')
            return original(root,task)
        with patch.object(ledger,'save_task',side_effect=crash),self.assertRaises(OSError):
            ledger.finish(self.root,run,scope='prepared-input')
        self.assertEqual(ledger.read_current(self.root)['work_state'],'active')
        [entry]=[row for row in ledger.read_ledger(self.root) if row['event']=='finished']
        closed=ledger.finish(self.root,run,scope='prepared-input')
        self.assertEqual(closed['closed_at'],entry['at'])
        self.assertEqual(closed['prepared_input'],entry['prepared_input'])
        self.assertEqual(ledger.finish(self.root,run,scope='prepared-input'),closed)
        self.assertEqual(len([row for row in ledger.read_ledger(self.root) if row['event']=='finished']),1)

    def test_prepared_input_finish_recovers_after_durable_task(self):
        run=self.prepare()
        for n in (1,2):ledger.step_done(self.root,n)
        original=ledger.write_current
        def crash(root,value):
            if value is None:raise OSError('Synthetic crash before current removal')
            return original(root,value)
        with patch.object(ledger,'write_current',side_effect=crash),self.assertRaises(OSError):
            ledger.finish(self.root,run,scope='prepared-input')
        self.assertTrue((self.root/'work/current.json').exists())
        closed=ledger.finish(self.root,run,scope='prepared-input')
        self.assertFalse((self.root/'work/current.json').exists())
        self.assertEqual(ledger.finish(self.root,run,scope='prepared-input'),closed)
        self.assertEqual(len([row for row in ledger.read_ledger(self.root) if row['event']=='finished']),1)

    def test_prepared_input_finish_refuses_conflicting_journal_or_saved_evidence(self):
        run=self.prepare()
        for n in (1,2):ledger.step_done(self.root,n)
        closed=ledger.finish(self.root,run,scope='prepared-input')
        task_path=ledger.task_path(self.root,closed['task_id']);task_bytes=task_path.read_bytes()
        journal=self.root/'work/ledger.jsonl';journal_bytes=journal.read_bytes()
        for damage in ('request','manifest','duplicate','saved-input','saved-scope'):
            with self.subTest(damage=damage):
                task_path.write_bytes(task_bytes);journal.write_bytes(journal_bytes)
                if damage.startswith('saved-'):
                    task=c.load(task_path)
                    if damage=='saved-input':task['prepared_input']['input_sha256']='a'*64
                    else:task['completion_scope']='production-result'
                    task_path.write_bytes(c.encoded(task))
                else:
                    rows=ledger.read_ledger(self.root)
                    finished=next(row for row in rows if row['event']=='finished')
                    if damage=='duplicate':rows.append(copy.deepcopy(finished))
                    else:finished['prepared_input'][damage+'_sha256']='a'*64
                    journal.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
                with self.assertRaisesRegex(ValueError,'completion journal conflicts'):
                    ledger.finish(self.root,run,scope='prepared-input')
                state=ledger.finish_state(self.root,run,scope='prepared-input')
                self.assertFalse(state['finished']);self.assertFalse(state['ready_to_finish'])
        task_path.write_bytes(task_bytes);journal.write_bytes(journal_bytes)
        self.assertEqual(ledger.finish(self.root,run,scope='prepared-input'),closed)

    def test_prepared_input_finish_does_not_promote_saved_unfinished_draft(self):
        draft=fixture.authoring_inputs(self.root,None,'unfinished',route='development',execution='authored',artifact='text')
        choices=c.load(self.root/draft['choices_file'])
        self.write(choices['authoring']['delivery']['file'],'An unfinished synthetic opening.\n')
        run=w.save(self.root,draft['choices_file'],draft=True)['run']
        for n in (1,2):ledger.step_done(self.root,n)
        before=w.read_run(self.root,run).rows
        with self.assertRaisesRegex(ValueError,'finished, verified input'):
            ledger.finish(self.root,run,scope='prepared-input')
        self.assertFalse(ledger.finish_state(self.root,run,scope='prepared-input')['ready_to_finish'])
        self.assertEqual(w.read_run(self.root,run).rows,before)
        self.assertIsNotNone(ledger.read_current(self.root))
    def test_unpublished_staging_has_no_phase_authority(self):
        run=self.prepare()
        pending=self.root/'production/staging/incomplete-operation'
        pending.mkdir(parents=True)
        (pending/'authorization.json').write_bytes(b'{"partial":')
        report=w.status(self.root,run)
        self.assertEqual(report['runs'][0]['next_action']['command'],'handoff')
        self.assertIn('incomplete-operation',report['staging'])
        self.assertEqual(w.load_run(self.root,run)[3],[])
    def test_staging_cleanup_is_owner_scoped_and_dry_run_by_default(self):
        from production_compiler import staging_cleanup
        staging=self.root/'production/staging/abandoned'
        staging.mkdir(parents=True)
        self.write('production/staging/abandoned/owner.json', {
            'operation_id':'op-abandoned','pid':99999999,'created_at':'2026-10-02T00:00:00+00:00','phase':'compiling'
        })
        report=staging_cleanup(self.root)
        self.assertTrue(report['items'][0]['eligible']);self.assertTrue(staging.exists())
        with self.assertRaises(ValueError):staging_cleanup(self.root,apply=True)
        other=staging_cleanup(self.root,operation_id='op-other',apply=True)
        self.assertEqual(other['deleted'],0);self.assertTrue(staging.exists())
        own=staging_cleanup(self.root,operation_id='op-abandoned',apply=True)
        self.assertEqual(own['deleted'],1);self.assertFalse(staging.exists())

    def test_staging_cleanup_protects_a_live_owner(self):
        from production_compiler import staging_cleanup
        staging=self.root/'production/staging/live'
        staging.mkdir(parents=True)
        self.write('production/staging/live/owner.json', {
            'operation_id':'op-live','pid':os.getpid(),'created_at':'2026-10-02T00:00:00+00:00','phase':'compiling'
        })
        report=staging_cleanup(self.root,operation_id='op-live',apply=True)
        self.assertEqual(report['deleted'],0);self.assertTrue(staging.exists())
        self.assertIn('active',report['items'][0]['reasons'][0])

    def test_idempotent_object(self):
        run=self.prepare(); path=w.run_dir(self.root,run); self.assertEqual(c.object_store(path,b'abc'),c.object_store(path,b'abc'))
    def no_hard_links(self):
        """The refusal of os.link on FAT and exFAT: ERROR_INVALID_FUNCTION on Windows, EPERM on Linux."""
        if os.name=='nt': return patch.object(c.os,'link',side_effect=OSError(None,'Incorrect function',None,1))
        return patch.object(c.os,'link',side_effect=PermissionError(errno.EPERM,'Operation not permitted'))
    def published(self):
        folder=self.scratch/'published'; folder.mkdir(exist_ok=True); return folder
    def test_exclusive_write_publishes_a_new_name_whole_without_hard_links(self):
        folder=self.published()
        with self.no_hard_links(): c.atomic(folder/'record.json',b'{"a":1}\n')
        self.assertEqual((folder/'record.json').read_bytes(),b'{"a":1}\n')
        self.assertEqual([p.name for p in folder.iterdir()],['record.json'])
    def test_exclusive_write_refuses_an_existing_name_with_and_without_hard_links(self):
        folder=self.published(); (folder/'record.json').write_bytes(b'first\n')
        with self.no_hard_links(), self.assertRaises(FileExistsError): c.atomic(folder/'record.json',b'second\n')
        with self.assertRaises(FileExistsError): c.atomic(folder/'record.json',b'second\n')
        self.assertEqual((folder/'record.json').read_bytes(),b'first\n')
        self.assertEqual([p.name for p in folder.iterdir()],['record.json'])
    def test_exclusive_write_preserves_publication_errors(self):
        folder=self.published()
        owner, name = (c, '_rename_exclusive') if os.name == 'nt' else (c.os, 'link')
        failure = OSError(errno.EIO, 'Synthetic publication failure')
        with patch.object(owner, name, side_effect=failure):
            with self.assertRaises(OSError) as raised: c.atomic(folder/'record.json',b'{}\n')
        self.assertIs(raised.exception,failure); self.assertEqual(list(folder.iterdir()),[])
    def test_failed_publication_without_hard_links_leaves_no_file(self):
        folder=self.published()
        failing=patch.object(c,'_rename_exclusive',side_effect=OSError(errno.EIO,'Input/output error'))
        with self.no_hard_links(), failing, self.assertRaises(OSError): c.atomic(folder/'record.json',b'x\n')
        self.assertEqual(list(folder.iterdir()),[])
    def test_object_store_works_without_hard_links(self):
        folder=self.published()
        with self.no_hard_links(): key=c.object_store(folder,b'payload'); again=c.object_store(folder,b'payload')
        self.assertEqual((key,c.object_read(folder,key)),(again,b'payload'))
    def test_skill_files_are_pinned_without_copies(self):
        from knowledge_documents import DocumentReader, markdown_path
        reading=c.load(self.root/self.spec['route_reading'])
        reader=DocumentReader(lambda path:(ROOT/path).read_bytes())
        knowledge={item['path']:{'space':'skill',**item}
                   for document in reading['documents']
                   for item in (reader.acquire(document['document_id']).record,)}
        selected_records=set(knowledge)
        self.assertTrue(all(set(document)=={'document_id','sections'}
                            for document in reading['documents']))
        snapshot=w.snapshot; file_digest=c.file_digest
        acquired_paths=set()
        def capture_acquired_knowledge(*args,**kwargs):
            def digest_other_inputs(base,path):
                if Path(base)==ROOT:
                    self.assertNotIn(path,knowledge,'Capture must pin the already acquired document edition.')
                    self.assertNotIn(path,acquired_paths,'Index verification and capture must share the acquired fingerprint.')
                    acquired_paths.add(path)
                return file_digest(base,path)
            with patch.object(c,'file_digest',side_effect=digest_other_inputs):
                return snapshot(*args,**kwargs)
        with patch.object(w,'snapshot',side_effect=capture_acquired_knowledge) as capture:
            run=self.prepare()
        self.assertEqual(capture.call_count,1)
        directory=w.run_dir(self.root,run); prepared=c.load(directory/'prepared.json')
        skill=w.read_run(self.root,run).implementation_dependencies
        pins={item['path']:item for item in skill}
        self.assertIn('scripts/production_workflow.py',pins)
        self.assertEqual({path for path in acquired_paths if path.endswith('.py')},
                         {path for path in pins if path.endswith('.py')})
        self.assertEqual({path for path in pins if path.startswith('knowledge/')},selected_records)
        self.assertFalse({markdown_path(document['document_id']) for document in reading['documents']} & pins.keys())
        self.assertEqual({path:pins[path] for path in knowledge},knowledge)
        self.assertFalse(any(path.startswith('knowledge/') for path in w.implementation_files()))
        self.assertEqual({p.name for p in (directory/'objects').iterdir()},
                         {d['sha256'] for d in prepared['dependencies']} | {prepared['implementation']['sha256']})
        with tempfile.TemporaryDirectory() as temporary:
            copied=Path(temporary)
            for d in skill:
                target=copied/d['path']; target.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(ROOT/d['path'],target)
            unrelated=next(path for path in sorted((ROOT/'knowledge').rglob('*.json'))
                           if path.relative_to(ROOT).as_posix() not in selected_records)
            other=copied/unrelated.relative_to(ROOT); other.parent.mkdir(parents=True,exist_ok=True)
            other.write_bytes(unrelated.read_bytes()+b'\n')
            changed=copied/'scripts/production_workflow.py'
            with patch.object(w,'ROOT',copied):
                w.assert_current(self.root,run)
                self.assertEqual(w.freshness(self.root,run),([],[]))
                selected=sorted(selected_records)[0]
                record=copied/selected; original=record.read_bytes(); record.write_bytes(original+b'\n')
                w.read_current(self.root,run)
                failures,notices=w.freshness(self.root,run)
                self.assertEqual(failures,[])
                [notice]=notices
                self.assertEqual((notice['code'],notice['severity'],notice['file']),
                                 ('IMPLEMENTATION_CHANGED','warning',selected))
                self.assertEqual((notice['expected'],notice['actual']),
                                 (pins[selected]['sha256'],c.digest(original+b'\n')))
                self.assertNotEqual(w.status(self.root,run)['runs'][0]['readiness'],'blocked')
                record.write_bytes(original)
                changed.write_bytes(changed.read_bytes()+b'\n')
                # A changed installation is reported and leaves the prepared run usable.
                w.read_current(self.root,run)
                failures,notices=w.freshness(self.root,run)
                self.assertEqual(failures,[])
                [notice]=notices
                self.assertEqual((notice['code'],notice['severity'],notice['file']),
                                 ('IMPLEMENTATION_CHANGED','warning','scripts/production_workflow.py'))
                state=w.status(self.root,run)['runs'][0]
                self.assertNotEqual(state['readiness'],'blocked')
                self.assertEqual(state['freshness_diagnostics'],[])
                self.assertEqual([item['code'] for item in state['freshness_notices']],['IMPLEMENTATION_CHANGED'])

    def test_publication_rechecks_the_module_edition_verified_by_the_index(self):
        from knowledge_documents import record_path
        from production_diagnostics import ProductionError
        reading=c.load(self.root/self.spec['route_reading'])
        files=set(w.implementation_files()) | {record_path(item['document_id']) for item in reading['documents']}
        with tempfile.TemporaryDirectory() as temporary:
            copied=Path(temporary)
            for path in files:
                target=copied/path;target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(ROOT/path,target)
            relative='scripts/production_workflow.py'
            module=copied/relative;before=module.stat();original=module.read_bytes()
            changed=original.replace(b'production',b'Production',1)
            self.assertNotEqual(changed,original)
            acquire=w._read_implementation_index
            def edit_after_index_verification():
                observed=acquire()
                module.write_bytes(changed)
                os.utime(module,ns=(before.st_atime_ns,before.st_mtime_ns))
                return observed
            with patch.object(w,'ROOT',copied), \
                 patch.object(w,'_read_implementation_index',side_effect=edit_after_index_verification) as read:
                with self.assertRaises(ProductionError) as caught:
                    self.prepare()
            self.assertEqual(read.call_count,1)
            self.assertEqual((module.stat().st_size,module.stat().st_mtime_ns),
                             (before.st_size,before.st_mtime_ns))
            diagnostic=caught.exception.diagnostic.as_dict()
            self.assertEqual((diagnostic['code'],diagnostic['file']),('IMPLEMENTATION_CHANGED',relative))
            self.assertEqual((diagnostic['expected'],diagnostic['actual']),
                             (c.digest(original),c.digest(changed)))
            self.assertEqual(w.store.runs(self.root),[])

    def clone_run(self,run,task_id=None):
        from pack_manager import generate_uuid7
        target=self.root/'production'/generate_uuid7(); shutil.copytree(w.run_dir(self.root,run),target)
        if task_id is not None:
            prepared=c.load(target/'prepared.json'); prepared['task']['task_id']=task_id
            prepared.pop('input_sha256'); prepared['input_sha256']=c.content_id(prepared)
            (target/'prepared.json').write_bytes(c.encoded(prepared))
        return target
    def test_damaged_run_is_reported_without_hiding_other_runs(self):
        run=self.prepare(); damaged=self.prepare()
        (w.run_dir(self.root,damaged)/'prepared.json').write_bytes(b'{}')
        report=w.status(self.root)
        self.assertFalse(report['ok'])
        states={row['run']:row for row in report['runs']}
        self.assertEqual(states[run]['integrity'],'intact')
        self.assertEqual(states[damaged]['integrity'],'blocked')
        self.assertFalse(report['execution_records']['complete'])
        with self.assertRaises(ValueError): w.assert_current(self.root,damaged)
    @unittest.skipUnless(os.name=='nt','Windows byte-range lock')
    def test_lock_raises_an_error_other_than_contention(self):
        import errno,msvcrt
        calls=[]
        def failing(*args):
            calls.append(args)
            if len(calls)>1: raise AssertionError('a device error was retried as contention')
            raise OSError(errno.EIO,'synthetic device error')
        with patch.object(msvcrt,'locking',side_effect=failing):
            with self.assertRaises(OSError):
                with c.file_lock(self.root/'task.json'): pass
        real=msvcrt.locking; modes=[]
        def contended(descriptor,mode,size):
            modes.append(mode)
            if len(modes)==1: raise OSError(errno.EACCES,'synthetic contention')
            return real(descriptor,mode,size)
        with patch.object(msvcrt,'locking',side_effect=contended):
            with c.file_lock(self.root/'task.json'): pass
        self.assertEqual(modes,[msvcrt.LK_NBLCK,msvcrt.LK_NBLCK,msvcrt.LK_UNLCK])
    def test_cli_resolves_a_linked_root(self):
        run=self.prepare()
        with tempfile.TemporaryDirectory() as temporary:
            link=Path(temporary)/'linked-studio'
            try: link.symlink_to(self.root,target_is_directory=True)
            except OSError: self.skipTest('symbolic links are unavailable')
            out=io.StringIO()
            with patch('sys.argv',['production_workflow.py','status','--root',str(link),'--run',run]),contextlib.redirect_stdout(out):
                code=production_workflow_cli.main()
        report=json.loads(out.getvalue())
        self.assertEqual(report['runs'][0]['integrity'],'intact',report); self.assertEqual(code,0)
    def test_finish_resumes_after_journal_publish(self):
        run,_=self.finish(); ledger.step_done(self.root,1); ledger.step_done(self.root,2)
        original=ledger.write_current
        def crash(root,value):
            if value is None: raise OSError('Synthetic crash before current removal')
            return original(root,value)
        with patch.object(ledger,'write_current',side_effect=crash):
            with self.assertRaises(OSError): ledger.finish(self.root,run)
        ledger.finish(self.root,run)
        self.assertEqual(len([e for e in ledger.read_ledger(self.root) if e['event']=='finished']),1)
    def test_concurrent_begin_has_one_owner(self):
        ledger.abandon(self.root,'Replace the fixture task.')
        def begin(_):
            try: return ledger.begin(self.root,'Concurrent task',['one'])['task_id']
            except ValueError:return None
        with ThreadPoolExecutor(max_workers=2) as pool: values=list(pool.map(begin,range(2)))
        self.assertEqual(sum(x is not None for x in values),1)
    def test_real_world_view_and_plan_only_change(self):
        source=ROOT/'examples/world-realization'
        for p in source.iterdir():
            if p.is_file(): shutil.copy2(p,self.root/p.name)
        import world_realization as world
        compiled=world.compile_plan(self.root,'plan.json'); world.publish(compiled,self.root/'bundle')
        u=compiled['units'][0]; v=u['views'][0]
        self.spec['route']='world-realization'; self.spec['world_views']=[{'plan':'plan.json','bundle':'bundle','unit_id':u['unit_id'],'view_id':v['view_id']}]; self.save_spec()
        run=self.prepare(); self.assertTrue(w.status(self.root,run)['ok']); saved=w.load_run(self.root,run)
        plan=c.load(self.root/'plan.json'); plan['units'][0]['review_note']='Only this instruction changed.'; self.write('plan.json',plan)
        report=w.status(self.root,run)['runs'][0]
        self.assertEqual((report['readiness'],report['freshness_diagnostics']),('ready',[]))
        self.assertIn(('SOURCE_CHANGED','warning','plan.json'),
                      [(item['code'],item['severity'],item['file']) for item in report['freshness_notices']])
        self.assertEqual(w.load_run(self.root,run),saved)


class CopyProjectTests(unittest.TestCase):
    """The shared helper that gives each test its own copy of a prepared studio."""
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.origin=self.base/'origin';(self.origin/'nested').mkdir(parents=True)
        self.outside=self.base/'outside';self.outside.mkdir();(self.outside/'data.json').write_bytes(b'{}')

    def test_a_symbolic_link_is_copied_as_a_link(self):
        import production_case_fixtures as cases
        try:(self.origin/'nested/linked').symlink_to(self.outside,target_is_directory=True)
        except OSError:self.skipTest('symbolic links are unavailable')
        copied=cases.copy_studio(self.origin,self.base/'copy')
        self.assertTrue((copied/'nested/linked').is_symlink())
        self.assertEqual(os.readlink(copied/'nested/linked'),os.readlink(self.origin/'nested/linked'))

    @unittest.skipUnless(os.name=='nt','directory junctions are a Windows feature')
    def test_a_studio_holding_a_junction_is_refused_before_anything_is_copied(self):
        import subprocess
        import production_case_fixtures as cases
        made=subprocess.run(['cmd','/c','mklink','/J',str(self.origin/'nested/joined'),str(self.outside)],capture_output=True)
        if made.returncode!=0:self.skipTest('this file system makes no directory junction')
        with self.assertRaisesRegex(ValueError,'joined is a directory junction'):
            cases.copy_studio(self.origin,self.base/'copy')
        self.assertFalse((self.base/'copy').exists())


def cold(test):
    """Mark a test that builds its synthetic case from an empty folder instead of copying the class's prepared studio."""
    test.cold_setup=True
    return test


class PackageIntegrationTests(unittest.TestCase):
    """Full synthetic requests exercise the same compiler and execution as the CLI.

    The class builds the pack, runtime state, catalog cache, studio, prepared
    run and decision file once, and each test works on its own copy and home.
    No test here edits the pack or the runtime state. A test marked `cold`
    builds everything itself, so the uncopied setup stays covered end to end.
    Another suite's test that calls this setUp without the class setup also
    builds everything itself.
    """
    @classmethod
    def setUpClass(cls):
        from catalog_api import configure_pack_runtime
        from test_production_execution import decisions
        temp=tempfile.TemporaryDirectory();cls.addClassCleanup(temp.cleanup)
        base=Path(temp.name);cls.enterClassContext(fixture.scratch_home(base/'home'))
        cls.addClassCleanup(configure_pack_runtime,None)
        cls.case, metadata = case_fixtures.prepared_package_case(base)
        cls.prepared_spec=metadata['spec'];cls.prepared_run=metadata['run']
        cls.prepared_decisions=decisions(cls.case['root'],cls.prepared_run)

    def setUp(self):
        import production_case_fixtures as cases
        import production_execution as execution
        import transport_synthetic
        from catalog_api import configure_pack_runtime
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.enterContext(fixture.scratch_home(self.base/'home'))
        self.addCleanup(configure_pack_runtime,None)
        if getattr(getattr(self,self._testMethodName),'cold_setup',False) or not hasattr(self,'prepared_run'):
            case, metadata = case_fixtures.prepared_package_case(self.base)
            self.spec=metadata['spec'];self.run=metadata['run']
            self.root=case['root'];self.decision_file=None
        else:
            configure_pack_runtime(self.case['settings'])
            self.root=cases.copy_studio(self.case['root'],self.base/'studio')
            self.spec=copy.deepcopy(self.prepared_spec);self.run=self.prepared_run;self.decision_file=self.prepared_decisions
        # Every copy carries the same request_id, so each test meets a synthetic service that has answered nothing.
        self.enterContext(patch.dict(transport_synthetic._ANSWERED,clear=True))
        self.data=execution.compiled(self.root,self.run)
        self.package=self.data[4];self.package_path=self.data[0]/'package.json'
        self.composition=self.package['composition_prompt']

    def execute(self):
        import production_execution as execution
        from test_production_execution import decisions
        return execution.execute(self.root,self.run,decisions_file=self.decision_file or decisions(self.root,self.run))

    def prepare_adopted_selection(self):
        import production_case_fixtures as cases
        import studio_workspace as studio
        from visual_continuity import file_ref
        output=self.execute();candidate=output['runs'][0]['candidates'][0]
        row=studio.read_iterations(studio.character_dir(self.root,'robot'))[0]
        review=w.draft_review(self.root,self.run,candidate)
        review.update(reviewer=fixture.ACTOR,observations=[{'locator':{'kind':'whole'},
            'observation':'The actual local synthetic PNG was inspected.'}],conclusion='Synthetic fixture, not user approval.')
        fixture.observation(review)
        for check in review['checks']:check.update(verdict='pass',observation_indices=[0],reason='Actual fixture bytes exist.')
        cases.write(self.root/'review.json',review);w.review(self.root,self.run,'review.json')
        cases.write(self.root/'adoption-basis.txt','Explicit synthetic identity adoption. Not user consent.')
        approval={'scope':'sheet','influence':'identity','character':'robot','iteration_id':row['iteration_id'],
            'slot':row['slot'],'image_sha256':row['result']['sha256'],'by':fixture.ACTOR,'at':'2000-01-01T00:00:00Z',
            'continuity_decision':{'character_id':'robot','continuity':'recurring',
                'basis':file_ref(self.root,'adoption-basis.txt',locator='whole'),'by':fixture.ACTOR,'at':'2000-01-01T00:00:00Z'}}
        cases.write(self.root/'approval.json',approval)
        # Adoption starts from the run's current selection of the candidate.
        delivery=w.draft_selection(self.root,self.run,candidate)
        delivery.update(reason='Synthetic delivery selection before adoption.')
        fixture.selection(self.root,self.run,delivery)
        cases.write(self.root/'delivery-selection.json',delivery);w.select(self.root,self.run,'delivery-selection.json')
        intent=w.adoption_intent(self.root,self.run,candidate,'robot',row['iteration_id'],approval)
        auth=fixture.grant(self.root,self.run,intent)
        first=w.adopt(self.root,self.run,candidate,'robot',row['iteration_id'],'approval.json',auth)
        self.assertEqual(first,w.adopt(self.root,self.run,candidate,'robot',row['iteration_id'],'approval.json',auth))
        selection=w.draft_selection(self.root,self.run,candidate)
        selection.update(selector=fixture.ACTOR,reason='Actual synthetic owner connection.',scope='studio-adoption',
            adoption={'character':'robot','iteration_id':row['iteration_id'],'scope':'sheet'})
        fixture.selection(self.root,self.run,selection)
        cases.write(self.root/'selection.json',selection)
        return row,selection

    @cold
    def test_production_adoption_claims_separate_authority_and_completes(self):
        self.prepare_adopted_selection()
        self.assertTrue(any(r['event']=='adoption-claim' for r in w.load_run(self.root,self.run)[3]))
        w.select(self.root,self.run,'selection.json');w.complete(self.root,self.run)
        self.assertEqual(w.verify_completion(self.root,self.run,self.spec['task_id'])['event'],'completion')

    def test_owner_change_preserves_historical_completion_but_invalidates_live_adoption(self):
        import studio_reference
        row,_=self.prepare_adopted_selection();w.select(self.root,self.run,'selection.json');done=w.complete(self.root,self.run)
        (self.root/'characters/robot/adoptions'/f"{row['iteration_id']}.json").write_text('{}',encoding='utf-8')
        self.assertEqual(w.verify_completion(self.root,self.run,self.spec['task_id']),done)
        self.assertEqual(w.complete(self.root,self.run),done)
        with self.assertRaises(ValueError):studio_reference.current_source(self.root,'robot','base.front')

    def test_real_studio_adoption_matches_selected_bytes(self):
        self.prepare_adopted_selection();w.select(self.root,self.run,'selection.json')
        self.assertEqual(w.complete(self.root,self.run)['data']['scope'],'studio-adoption')

    def test_adoption_edit_invalidates_completion(self):
        row,_=self.prepare_adopted_selection();w.select(self.root,self.run,'selection.json')
        (self.root/'characters/robot/adoptions'/f"{row['iteration_id']}.json").write_text('{}',encoding='utf-8')
        with self.assertRaises(ValueError):w.complete(self.root,self.run)

    def test_adoption_wrong_scope_not_selected(self):
        _,selection=self.prepare_adopted_selection();selection['adoption']['scope']='another scope'
        (self.root/'selection.json').write_bytes(c.encoded(selection))
        with self.assertRaises(ValueError):w.select(self.root,self.run,'selection.json')

    def test_real_verifier_bound_input(self):
        from generation_payload_validation import verify
        directory = self.data[0]
        self.assertTrue(verify(self.package, package_root=directory, studio=self.root,
                               reading_ledgers=[directory/'reads.jsonl'])['verified'])

    def test_cross_run_binding(self):
        with self.assertRaises(ValueError):binding.validate_live(self.root,w.prepare(self.root,'task.json')['run'],self.package)

    def test_public_prepared_input_finish_preserves_sealed_run_and_authority(self):
        import subprocess,sys
        import production_store as store
        import production_status_view
        for step in ledger.read_current(self.root)['steps']:ledger.step_done(self.root,step['n'])
        before=w.status(self.root,self.run)
        option=before['current_task']['preparation_completion']
        self.assertEqual(option['completion_scope'],'prepared-input')
        self.assertTrue(option['ready_to_finish'])
        self.assertNotEqual(before['current_task']['next_actions'][0]['command'],'finish')
        summary=production_status_view.summary(self.root,before,run=self.run)
        self.assertEqual(summary['current_task']['preparation_completion']['argv'],option['argv'])
        directory=w.run_dir(self.root,self.run)
        files={path.relative_to(directory).as_posix():path.read_bytes() for path in directory.rglob('*') if path.is_file()}
        events=store.event_rows(self.root,self.run)
        authority=c.encoded(store.authority(self.root,self.spec['task_id']))
        command=[sys.executable,str(ROOT/'scripts/work_ledger.py'),'finish','--studio',str(self.root),
                 '--run',self.run,'--scope','prepared-input']
        for _ in range(2):
            result=subprocess.run(command,capture_output=True,text=True,encoding='utf-8',timeout=45)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('completed scope: prepared-input',result.stdout)
        self.assertIsNone(ledger.read_current(self.root))
        self.assertEqual(store.event_rows(self.root,self.run),events)
        self.assertEqual(c.encoded(store.authority(self.root,self.spec['task_id'])),authority)
        self.assertEqual({path.relative_to(directory).as_posix():path.read_bytes()
                          for path in directory.rglob('*') if path.is_file()},files)
        after=w.status(self.root,self.run)['runs'][0]
        self.assertEqual(before['runs'][0]['readiness'],'authorization_required')
        self.assertEqual(after['readiness'],'authorization_required')
        self.assertEqual(after['task_disposition'],'open')
        self.assertFalse(any(row['event'] in {'completion','abandoned','authorization','dispatch-claim'} for row in events))
        closed=c.load(ledger.task_path(self.root,self.spec['task_id']))
        self.assertEqual(closed['completion_scope'],'prepared-input')
        self.assertEqual(closed['prepared_input']['request_sha256'],self.data[6]['request_sha256'])
        contract=c.decode(files['request-contract.json'])
        self.assertEqual(closed['prepared_input']['request_sha256'],c.content_id(contract['sealed']))
        self.assertEqual(c.decode(files['request-preview.json']),contract['request'])
        state=ledger.finish_state(self.root,self.run,scope='prepared-input')
        self.assertTrue(state['finished']);self.assertIsNone(state['completion'])
        self.assertEqual(len([row for row in ledger.read_ledger(self.root) if row['event']=='finished']),1)
        with self.assertRaises(ValueError):ledger.finish(self.root,self.run)

    def test_prepared_input_finish_leaves_same_run_executable_under_actual_fixture_authority(self):
        for step in ledger.read_current(self.root)['steps']:ledger.step_done(self.root,step['n'])
        closed=ledger.finish(self.root,self.run,scope='prepared-input')
        output=self.execute()
        self.assertEqual(len(output['runs'][0]['candidates']),2)
        rows=w.read_run(self.root,self.run).rows
        self.assertEqual(sum(row['event']=='dispatch-claim' for row in rows),1)
        self.assertFalse(any(row['event']=='completion' for row in rows))
        self.assertEqual(ledger.finish(self.root,self.run,scope='prepared-input'),closed)
        self.assertEqual(c.load(ledger.task_path(self.root,self.spec['task_id'])),closed)

    def test_prepared_input_finish_remains_an_option_beside_pending_authoring(self):
        fixture.authoring_inputs(self.root,None,'reopened',from_run=self.run)
        for step in ledger.read_current(self.root)['steps']:ledger.step_done(self.root,step['n'])
        report=w.status(self.root,self.run)
        current=report['current_task']
        self.assertEqual(current['focus'],'authoring')
        self.assertTrue(current['authoring']['pending'])
        self.assertTrue(current['next_actions'])
        self.assertFalse(any(item.get('command')=='finish' for item in current['next_actions']))
        choice=current['preparation_completion']
        self.assertEqual(choice['run'],self.run)
        self.assertEqual(choice['completion_scope'],'prepared-input')
        self.assertTrue(choice['ready_to_finish'])
        self.assertEqual(report['runs'][0]['task_disposition'],'open')

    def test_prepared_input_finish_rechecks_saved_request_bytes(self):
        for step in ledger.read_current(self.root)['steps']:ledger.step_done(self.root,step['n'])
        path=w.run_dir(self.root,self.run)/'request-preview.json'
        path.write_bytes(path.read_bytes()+b'\n')
        with self.assertRaises(ValueError):ledger.finish(self.root,self.run,scope='prepared-input')
        self.assertFalse(any(row['event']=='finished' for row in ledger.read_ledger(self.root)))
        self.assertIsNotNone(ledger.read_current(self.root))

    def test_bound_dispatch_cannot_omit_context(self):
        with self.assertRaises(ValueError):binding.validate_live(None,None,self.package)

    def test_live_input_drift(self):
        saved=w.load_run(self.root,self.run)
        expected=copy.deepcopy(self.package['production_binding'])
        (self.root/'prompt.txt').write_text('changed',encoding='utf-8')
        binding.validate_live(self.root,self.run,self.package)
        self.assertEqual(self.package['production_binding'],expected)
        self.assertEqual(w.load_run(self.root,self.run),saved)
        failures,notices=w.freshness(self.root,self.run)
        self.assertEqual(failures,[])
        self.assertIn(('SOURCE_CHANGED','warning','prompt.txt'),
                      [(item['code'],item['severity'],item['file']) for item in notices])

    def test_claim_prevents_duplicate_send(self):
        import production_execution as execution
        import transport_synthetic
        self.execute()
        with patch.object(transport_synthetic,'send',side_effect=AssertionError('No second send')):
            with self.assertRaises(ValueError):execution.execute(self.root,self.run)
        self.assertEqual(sum(r['event']=='dispatch-claim' for r in w.load_run(self.root,self.run)[3]),1)

    def test_intent_names_inputs_by_hash_and_the_claim_checks_their_bytes(self):
        import production_execution as execution
        import execution_lifecycle as accounting
        from test_production_execution import decisions
        from production_diagnostics import ProductionError
        plan=self.data[6];intent=plan['operations'][-1];snapshots=self.package['input_snapshots']
        self.assertEqual(intent['payload']['validation_inputs'],{path:item['sha256'] for path,item in snapshots.items()})
        self.assertNotIn('base64',c.encoded(intent).decode('utf-8'))
        unnamed=copy.deepcopy(intent);del unnamed['payload']['validation_inputs'][self.package['request_validation']['contract']['path']]
        with self.assertRaisesRegex(ValueError,'does not name the validation contract'):
            w.draft_authorization(self.root,self.run,'fixture-grant',unnamed)
        execution.authorize_decisions(self.root,self.run,decisions(self.root,self.run),self.data[1],plan)
        tokens=execution.receipts(self.root,self.data[1],w.load_run(self.root,self.run)[3],plan)
        journal,rendered=execution._journal(self.root,self.run,self.data)
        w.handoff(self.root,self.run,plan['handoff']['recipient'],'dispatcher',tokens['direction'],journal=journal.path)
        changed=copy.deepcopy(self.package);changed['input_snapshots'][sorted(snapshots)[0]]['sha256']='a'*64
        with self.assertRaises(ProductionError) as caught:
            w.claim_dispatch(self.root,self.run,changed,journal.path,intent,tokens['submit'],rendered=rendered,authentication=None)
        self.assertEqual(caught.exception.diagnostic.pointer,'$.package_sha256')
        self.assertEqual(accounting.all_states(self.root),[])

    def test_partial_acquisition_preserves_candidates_and_resumes(self):
        import dispatch_runtime as dispatch
        import production_execution as execution
        import transport_synthetic
        original=dispatch.inline_image;seen=[]
        def once(raw):
            seen.append(raw)
            if len(seen)==2:raise OSError('Synthetic interruption of the second download')
            return original(raw)
        with patch.object(dispatch,'inline_image',side_effect=once):result=self.execute()
        self.assertEqual(result['runs'][0]['capture'],'partial')
        self.assertEqual(len(result['runs'][0]['candidates']),1)
        with patch.object(transport_synthetic,'send',side_effect=AssertionError('Resume must not send')):
            result=execution.resume(self.root,self.run)
        self.assertEqual(result['runs'][0]['capture'],'complete')
        self.assertEqual(len(result['runs'][0]['candidates']),2)

    def test_dispatch_then_recording_recovery_is_idempotent_without_resubmission(self):
        import dispatch_runtime as dispatch
        import studio_workspace as studio
        import production_execution as execution
        import transport_synthetic
        import service_auth
        real=studio.iterate;calls=[]
        def fail_second(*a,**kw):
            calls.append(1)
            if len(calls)==2:raise OSError('Synthetic interruption after acquisition')
            return real(*a,**kw)
        with patch.object(studio,'iterate',side_effect=fail_second):result=self.execute()
        self.assertFalse(result['execution_completed'])
        self.assertEqual(len(result['runs'][0]['candidates']),2)
        (self.root/'prompt.txt').unlink()
        with patch.object(transport_synthetic,'send',side_effect=AssertionError('No resubmission')), \
             patch.object(service_auth,'resolve',side_effect=AssertionError('Recovery needs no API credential')):
            first=execution.resume(self.root,self.run);second=execution.resume(self.root,self.run)
        self.assertTrue(first['execution_completed']);self.assertTrue(second['execution_completed'])
        self.assertEqual(first['runs'][0]['candidates'],second['runs'][0]['candidates'])
        self.assertEqual(len(studio.read_iterations(studio.character_dir(self.root,'robot'))),2)
        self.assertEqual(sum(r['event']=='dispatch-claim' for r in w.load_run(self.root,self.run)[3]),1)

if __name__=='__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main(verbosity=2)
