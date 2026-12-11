"""Check retained-edit knowledge against its actual production responsibilities."""
from __future__ import annotations

import unittest

import execution_routes as routes
from production_change_scope import PROFILE_BY_SCOPE


class AmendmentProfileTests(unittest.TestCase):
    features = ['recurring-identity', 'body-plan', 'adoption', 'geometry']

    def scope(self, changes, *, stage='depiction'):
        return {'stage': stage, 'composition': 'amend', 'source_formats': ['image', 'json'],
            'documents': [], 'render_operation': 'generation',
            'conditions': ['image-source', 'multiple-results', 'references', 'render-intent'],
            'change_scope': {'retain': [], 'change': changes},
            'profiles': sorted({PROFILE_BY_SCOPE[name.split('.')[0]] for name in changes}),
            'observed_changes': [], 'change_conflicts': [], 'comparison_notices': []}

    def resolve(self, changes, *, stage='depiction', features=None):
        return routes.resolve('character-sheet', features or self.features,
            execution='dispatcher', authoring_scope=self.scope(changes, stage=stage))

    def sections(self, result, path):
        return {row['section_id'] for row in result['section_owners'].get(path, [])}

    def size(self, result):
        return sum(section['size'] for doc in result['reads'] for section in doc['sections'])

    def test_view_retains_identity_and_review_without_new_definition_sources(self):
        result = self.resolve(['depiction.view'])
        paths = {row['document_id'] for row in result['reads']}
        self.assertNotIn('templates/narrative/design/design-template', paths)
        self.assertNotIn('references/species-architecture', paths)
        self.assertNotIn('establish-the-character-for-this-use',
                         self.sections(result, 'references/runtime/production-direction'))
        self.assertIn('identity-obligations-for-the-current-view',
                      self.sections(result, 'references/character-identity-contract'))
        self.assertIn('inspect-identity-coverage-and-retain-its-authority',
                      self.sections(result, 'references/character-identity-contract'))
        self.assertIn('performance-coverage-and-topology',
                      self.sections(result, 'references/runtime/character-sheet-discipline'))
        self.assertIn('references/camera-framing-contract', paths)

    def test_definition_changes_select_the_complete_definition_contracts(self):
        result = self.resolve(['definition'])
        for path in ('templates/narrative/design/design-template',
                     'references/species-architecture', 'references/character-identity-contract',
                     'references/morphology-and-species-contracts'):
            with self.subTest(path=path):
                source = next(row for row in result['reads'] if row['document_id'] == path)
                self.assertEqual(source['sections'], [section.metadata() for section in routes.DocumentReader(lambda name: (routes.ROOT / name).read_bytes()).acquire(path).sections])

    def test_reference_changes_read_acquisition_coverage_and_transport(self):
        path = 'references/runtime/reference-delivery'
        original = routes.DocumentReader(lambda name: (routes.ROOT / name).read_bytes()).acquire(path)
        transport = {'bind-the-actual-transport', 'retain-source-and-carrier-evidence'}
        for stage in ('depiction', 'rendition', 'prepare'):
            with self.subTest(stage=stage):
                result = self.resolve(['references'], stage=stage)
                self.assertIn('acquire-a-production-source',
                              self.sections(result, 'references/runtime/production-authoring'))
                selected = self.sections(result, path)
                self.assertTrue({'selection-and-authority', 'reference-identities-and-coverage'} <= selected)
                self.assertEqual(selected & transport, transport if stage == 'prepare' else set())
                self.assertEqual('author-the-consumed-reference-direction' in selected, stage != 'depiction')
                source = next(row for row in result['reads'] if row['document_id'] == path)
                for section in source['sections']:
                    self.assertEqual(section, original.section(section['section_id']).metadata())
                self.assertNotIn('templates/narrative/design/design-template', result['section_owners'])

    def test_numeric_controls_do_not_reopen_writing_or_finishing(self):
        features = [*self.features, 'finishing']
        numeric = self.resolve(['controls.parameters'], features=features)
        paths = set(numeric['section_owners'])
        self.assertFalse(paths & {'references/creative-core', 'references/finishing-layers-specification',
                                 'references/runtime/prompt-writing-guide', 'references/runtime/prompt-weighting'})
        selected = self.sections(numeric, 'references/runtime/render-contract')
        self.assertIn('declare-controls-by-operation', selected)
        self.assertNotIn('choose-the-visual-treatment', selected)
        finishing = self.resolve(['controls.render-intent'], features=features)
        self.assertIn('choose-the-visual-treatment', self.sections(finishing, 'references/runtime/render-contract'))
        self.assertIn('references/finishing-layers-specification', finishing['section_owners'])

    def test_execution_change_keeps_native_input_authority_and_reference_contracts(self):
        scope = self.scope(['execution'], stage='prepare')
        result = routes.resolve('generation', ['generation-package', 'prompt-dialect',
            'reference-delivery', 'render-contract', 'studio'], execution='external', authoring_scope=scope)
        paths = set(result['section_owners'])
        self.assertTrue({'references/runtime/production-external-inputs',
            'references/runtime/production-permissions', 'references/runtime/production-preparation',
            'references/runtime/production-image-inputs', 'references/runtime/reference-delivery'} <= paths)
        self.assertFalse({'references/runtime/prompt-writing-guide',
                          'references/runtime/prompt-weighting'} & paths)
        self.assertIn('declare-controls-by-operation',
                      self.sections(result, 'references/runtime/render-contract'))
        self.assertTrue({'bind-the-actual-transport', 'retain-source-and-carrier-evidence',
            'bind-external-media', 'bind-a-hosted-carrier-url'} <=
            self.sections(result, 'references/runtime/reference-delivery'))

    def test_execution_procedures_follow_current_executor_and_selected_media(self):
        features = ['generation-package', 'prompt-dialect', 'reference-delivery', 'render-contract', 'studio']
        scope = self.scope(['execution'], stage='prepare')
        scope['conditions'] = []
        external = routes.resolve('generation', features, execution='external', authoring_scope=scope)
        self.assertNotIn('references/runtime/generation-package', external['section_owners'])
        self.assertNotIn('references/runtime/reference-delivery', external['section_owners'])
        self.assertNotIn('model-facing-reference-transport',
                         self.sections(external, 'references/runtime/image-generation'))
        self.assertNotIn('compose-or-amend-actual-content',
                         self.sections(external, 'references/runtime/authoring-work'))
        authoring = self.sections(external, 'references/runtime/production-authoring')
        self.assertIn('declare-a-retained-amendment', authoring)
        self.assertNotIn('read-the-required-source-bodies', authoring)
        self.assertNotIn('use-the-delivered-knowledge', authoring)
        self.assertIn('read-the-current-stage',
                      self.sections(external, 'references/runtime/production-workflow'))
        dispatcher = routes.resolve('generation', features, execution='dispatcher', authoring_scope=scope)
        self.assertIn('references/runtime/generation-package', dispatcher['section_owners'])
        scope['conditions'] = ['unknown-sources']
        unresolved = routes.resolve('generation', features, execution='external', authoring_scope=scope)
        self.assertTrue({'bind-the-actual-transport', 'retain-source-and-carrier-evidence',
            'bind-external-media', 'bind-a-hosted-carrier-url'} <=
            self.sections(unresolved, 'references/runtime/reference-delivery'))

    def test_changed_rendition_alongside_execution_restores_its_complete_procedures(self):
        scope = self.scope(['execution', 'rendition'], stage='prepare')
        result = routes.resolve('generation', ['generation-package', 'prompt-dialect'],
            execution='external', authoring_scope=scope)
        self.assertIn('compose-or-amend-actual-content',
                      self.sections(result, 'references/runtime/authoring-work'))
        for path, name in (
            ('references/runtime/production-workflow', 'read-the-current-stage'),
            ('references/runtime/production-authoring', 'use-the-delivered-knowledge'),
            ('references/runtime/production-authoring', 'keep-the-reading-at-its-current-scope'),
        ):
            source = routes.DocumentReader(lambda name: (routes.ROOT / name).read_bytes()).acquire(path)
            selected = next(row for row in result['reads'] if row['document_id'] == path)
            self.assertIn(source.section(name).metadata(), selected['sections'])
        self.assertIn('references/runtime/prompt-writing-guide', result['section_owners'])

    def test_sparse_construction_and_explicit_finishing_keep_their_complete_scopes(self):
        path = 'references/finishing-layers-specification'
        amended = self.resolve(['depiction'], features=['sparse-retrieval'])
        scope = self.scope(['depiction'])
        for key in ('change_scope', 'profiles', 'observed_changes', 'change_conflicts', 'comparison_notices'):
            scope.pop(key)
        ordinary = routes.resolve('character-sheet', ['sparse-retrieval'], execution='dispatcher',
                                  authoring_scope=scope)
        self.assertEqual(self.sections(amended, path), self.sections(ordinary, path))
        self.assertEqual(len(self.sections(amended, path)), 11)
        for changes in (['definition'], ['depiction'], ['controls.render-intent']):
            with self.subTest(changes=changes):
                explicit = self.resolve(changes, features=['sparse-retrieval', 'finishing'])
                source = next(row for row in explicit['reads'] if row['document_id'] == path)
                self.assertEqual(source['sections'], [section.metadata() for section in routes.DocumentReader(lambda name: (routes.ROOT / name).read_bytes()).acquire(path).sections])
                self.assertIn('feature:finishing', explicit['read_owners'][path])

    def test_retarget_selects_new_target_and_wording_dependencies(self):
        path = 'references/runtime/prompt-writing-guide'
        original = routes.DocumentReader(lambda name: (routes.ROOT / name).read_bytes()).acquire(path)
        for stage in ('depiction', 'rendition', 'prepare'):
            with self.subTest(stage=stage):
                result = self.resolve(['target'], stage=stage, features=[*self.features, 'gpt-image'])
                self.assertIn('select-and-change-the-target',
                              self.sections(result, 'references/runtime/production-authoring'))
                self.assertIn('compare-inputs-and-change-the-target',
                              self.sections(result, 'references/runtime/model-evidence'))
                self.assertIn('read-the-models-guidance',
                              self.sections(result, 'references/runtime/render-contract'))
                if stage == 'depiction':
                    self.assertNotIn(path, result['section_owners'])
                else:
                    source = next(row for row in result['reads'] if row['document_id'] == path)
                    self.assertEqual(source['sections'], [section.metadata() for section in original.sections])
                self.assertEqual('bind-the-actual-transport' in
                    self.sections(result, 'references/runtime/reference-delivery'), stage == 'prepare')

    def test_recording_keeps_provenance_without_prompt_development(self):
        result = self.resolve(['recording.slot'], stage='prepare')
        self.assertIn('identify-the-recorded-subjects',
                      self.sections(result, 'references/runtime/production-authoring'))
        self.assertIn('references/runtime/production-preparation', result['section_owners'])
        self.assertIn('protected-criteria-across-runs',
                      self.sections(result, 'references/runtime/production-permissions'))
        self.assertNotIn('references/runtime/prompt-writing-guide', result['section_owners'])
        self.assertNotIn('references/species-architecture', result['section_owners'])

    def test_combined_edits_deliver_the_union_without_duplicate_sections(self):
        changes = ['depiction.view', 'references', 'recording.slot']
        combined = self.resolve(changes)
        expected = set()
        for change in changes:
            for path, rows in self.resolve([change])['section_owners'].items():
                expected.update((path, row['section_id']) for row in rows)
        actual = [(path, row['section_id'])
                  for path, rows in combined['section_owners'].items() for row in rows]
        self.assertEqual(set(actual), expected)
        self.assertEqual(len(actual), len(set(actual)))

    def test_prompt_only_combination_keeps_the_union_of_other_owner_contracts(self):
        def selected(changes, *, broad=False):
            scope = self.scope(changes, stage='prepare')
            if broad:
                scope['observed_changes'] = ['rendition']
            result = routes.resolve('generation', self.features, execution='external', authoring_scope=scope)
            return {(path, row['section_id']) for path, rows in result['section_owners'].items() for row in rows}, result

        prompt, _ = selected(['rendition.prompt'])
        for change in ('controls.parameters', 'recording.slot', 'references', 'depiction.view', 'execution'):
            with self.subTest(change=change):
                other, _ = selected([change])
                combined, result = selected(['rendition.prompt', change])
                self.assertEqual(combined, prompt | other)
                if change in {'controls.parameters', 'recording.slot'}:
                    broad, broad_result = selected(['rendition.prompt', change], broad=True)
                    self.assertLess(self.size(result), self.size(broad_result))
                    self.assertLess(combined, broad)

    def test_stage_selection_alone_does_not_add_unchanged_design_work(self):
        path = 'references/runtime/production-direction'
        original = routes.DocumentReader(lambda name: (routes.ROOT / name).read_bytes()).acquire(path)
        construction = {'translate-established-facts-into-the-current-appearance', 'choose-the-expression',
                        'choose-framing-from-the-intended-effect', 'record-the-production-direction'}
        transfer = {'carry-the-chosen-depiction-into-the-input', 'keep-authoring-context-out-of-consumer-instructions'}
        for stage in ('definition', 'depiction', 'rendition', 'prepare'):
            with self.subTest(stage=stage):
                result = self.resolve(['depiction.view'], stage=stage)
                self.assertNotIn('templates/narrative/design/design-template', result['section_owners'])
                self.assertNotIn('references/species-architecture', result['section_owners'])
                selected = self.sections(result, path)
                self.assertNotIn('establish-the-character-for-this-use', selected)
                self.assertEqual(selected & construction,
                                 construction if stage in ('definition', 'depiction') else set())
                self.assertEqual(selected & transfer, transfer if stage in ('rendition', 'prepare') else set())
                self.assertIn('identity-obligations-for-the-current-view',
                              self.sections(result, 'references/character-identity-contract'))
                source = next(row for row in result['reads'] if row['document_id'] == path)
                for section in source['sections']:
                    self.assertEqual(section, original.section(section['section_id']).metadata())

    def test_compose_still_selects_the_full_definition_and_costs_are_separate(self):
        scope = self.scope(['definition'], stage='definition')
        for key in ('change_scope', 'profiles', 'observed_changes', 'change_conflicts', 'comparison_notices'):
            scope.pop(key)
        scope['composition'] = 'compose'
        original = routes.resolve('character-sheet', self.features, execution='dispatcher', authoring_scope=scope)
        self.assertIn('references/species-architecture', original['section_owners'])
        self.assertIn('templates/narrative/design/design-template', original['section_owners'])
        self.assertLess(self.size(self.resolve(['depiction.view'])), self.size(original))
        self.assertLess(self.size(self.resolve(['controls.parameters'])), self.size(original) // 2)


class CompositionStageTests(unittest.TestCase):
    """Initial proposals receive definition, framing and requirement ownership together."""

    features = ['unlisted-interface', 'vocabulary', 'sparse-retrieval',
                'craft-consultation', 'body-plan', 'finishing', 'render-contract']

    def resolve(self, stage, *, features=None):
        scope = {'stage': stage, 'composition': 'compose', 'source_formats': ['text'],
                 'documents': [], 'render_operation': 'generation', 'conditions': []}
        return routes.resolve('generation', self.features if features is None else features,
                              execution='external', authoring_scope=scope)

    def assert_complete(self, result, path):
        source = next(row for row in result['reads'] if row['document_id'] == path)
        self.assertEqual(source['sections'], [section.metadata() for section in routes.DocumentReader(lambda name: (routes.ROOT / name).read_bytes()).acquire(path).sections])

    def test_definition_keeps_source_and_body_knowledge_before_finishing_decisions(self):
        result = self.resolve('definition')
        paths = set(result['read_owners'])
        self.assertNotIn('references/finishing-layers-specification', paths)
        self.assertNotIn('references/creative-core', paths)
        self.assertNotIn('references/adapters/unlisted-interface', paths)
        for path in ('references/species-architecture', 'references/morphology-and-species-contracts',
                     'references/prompt-knowledge-boundary'):
            self.assert_complete(result, path)
        selected = {row['section_id'] for row in result['section_owners']['references/runtime/prompt-vocabulary']}
        self.assertIn('define-a-character-with-usable-wording', selected)
        selected = {row['section_id'] for row in result['section_owners']['references/runtime/authoring-work']}
        self.assertIn('apply-sources-to-this-candidate', selected)
        direction = {row['section_id'] for row in result['section_owners']['references/runtime/production-direction']}
        self.assertTrue({'form-a-prompt-from-an-idea', 'choose-framing-from-the-intended-effect',
                         'record-the-production-direction'} <= direction)
        self.assertNotIn('worked-depictions', direction)

    def test_depiction_delivers_every_original_finishing_byte(self):
        result = self.resolve('depiction')
        for path in ('references/creative-core', 'references/finishing-layers-specification'):
            self.assert_complete(result, path)
            self.assertIn('feature:finishing', result['read_owners'][path])

    def test_rendition_and_preparation_keep_transfer_contracts_without_reconceiving(self):
        for stage in ('rendition', 'prepare'):
            with self.subTest(stage=stage):
                result = self.resolve(stage)
                paths = set(result['read_owners'])
                self.assertNotIn('references/species-architecture', paths)
                self.assertNotIn('references/runtime/craft-consultation', paths)
                selected = {row['section_id'] for row in result['section_owners']['references/finishing-layers-specification']}
                self.assertTrue({'1-purpose', '2-the-five-finishing-layers',
                    'carry-the-construction-through-the-selected-interface', '10-layer-specific-cautions'} <= selected)
                self.assertNotIn('a-personal-world-and-what-a-hero-faces', selected)
                self.assertNotIn('letters-that-organize-or-become-a-place', selected)
                morphology = {row['section_id'] for row in result['section_owners']['references/morphology-and-species-contracts']}
                self.assertTrue({'2-ownership-and-precedence', '14-identity-versus-state',
                    '17-resolved-morphology-for-a-shot', '19-which-authority-settles-what'} <= morphology)
                self.assertNotIn('20-review-checklist', morphology)
                if stage == 'prepare':
                    self.assertNotIn('references/creative-core', paths)
                    self.assertIn('9-observation-contract', selected)
                    weighting = {row['section_id'] for row in result['section_owners']['references/runtime/prompt-weighting']}
                    self.assertIn('inspect-the-complete-request-not-a-flattened-tag-list', weighting)
                    self.assertIn('approval-recording-and-recovery', weighting)
                    self.assertNotIn('author-the-matching-rendition', weighting)
                else:
                    creative = {row['section_id'] for row in result['section_owners']['references/creative-core']}
                    self.assertIn('meaning-before-vocabulary', creative)
                    self.assertNotIn('compare-complete-constructions', creative)

    def test_stage_rules_do_not_activate_unselected_finishing(self):
        for stage in ('definition', 'depiction', 'rendition', 'prepare'):
            with self.subTest(stage=stage):
                result = self.resolve(stage, features=['unlisted-interface', 'vocabulary', 'body-plan'])
                self.assertNotIn('references/finishing-layers-specification', result['read_owners'])
                self.assertNotIn('references/creative-core', result['read_owners'])

    def test_interface_recipes_follow_the_depiction_in_each_selected_adapter(self):
        adapters = {'gpt-image': 'gpt-image', 'midjourney': 'midjourney-niji',
            'sdxl': 'sdxl-comfyui', 'novelai': 'novelai', 'grok': 'grok-imagine',
            'instruction-edit': 'instruction-edit', 'unlisted-interface': 'unlisted-interface'}
        for feature, name in adapters.items():
            path = 'references/adapters/' + name
            with self.subTest(feature=feature):
                self.assertNotIn(path, self.resolve('definition', features=[feature])['read_owners'])
                for stage in ('depiction', 'rendition'):
                    self.assert_complete(self.resolve(stage, features=[feature]), path)
                prepared = self.resolve('prepare', features=[feature])
                if feature == 'sdxl':
                    selected = {row['section_id'] for row in prepared['section_owners'][path]}
                    self.assertTrue({'prompt-and-negative-rendition',
                        'text-weights-and-conditioning-channels', 'reference-forwarding',
                        'provider-backed-recommendations', 'implementation-evidence'} <= selected)
                    self.assertNotIn('sampling-behavior', selected)
                    self.assertNotIn('face-detailing-in-a-fixed-composition', selected)
                else:
                    self.assert_complete(prepared, path)


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
