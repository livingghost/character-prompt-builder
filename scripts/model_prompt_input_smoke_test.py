#!/usr/bin/env python3
"""Exercise explicit model input modes, evidence, and model-facing reports."""
from __future__ import annotations

import argparse
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import model_prompt_input as inputs
import prompt_dialect
from render_contract_lib import model_card
from state_protocol import validate_against_schema


def record(mode: str = "descriptive") -> dict:
    """A synthetic declaration; it is not evidence about a provider model."""
    value = {
        "id": "synthetic-input-model",
        "label": "Synthetic input model",
        "aliases": [],
        "operation_kind": "generation",
        "prompt_style": "Synthetic input choices for contract tests.",
        "ordering": ["subject", "action"],
        "search_terms": [],
        "offerings": [],
        "supports_negative_prompt": False,
        "negative_transport_mode": "integrated-critical",
        "negative_transport_notes": "Synthetic single text input.",
        "prompt_input": {
            "mode": mode,
            "forms": ["tags"] if mode == "tag-based" else ["natural-language"] if mode == "descriptive" else [],
            "vocabularies": ["fixture-vocabulary"] if mode == "tag-based" else [],
            "basis": [{
                "kind": "synthetic-fixture",
                "source": "Synthetic model-input contract fixture.",
                "scope": "model",
                "observed_at": "2026-01-01",
                "statement": "This fixture explicitly selects its input workflow.",
            }],
        },
    }
    if mode == "tag-based":
        value["prompt_dialect"] = "fixture-family"
    return value


class PromptInputTests(unittest.TestCase):
    def test_explicit_generation_category_accepts_different_matching_models_and_exempts_upscale(self):
        from production_diagnostics import ProductionError
        requirement = {'prompt_input_modes': ['tag-based']}
        task = {'artifact': 'image', 'execution': 'dispatcher', 'route': 'generation',
                'generation_model_requirements': requirement}
        for ident in ('synthetic-tag-first', 'synthetic-tag-other'):
            model = record('tag-based')
            model['id'] = ident
            inputs.require_generation_model(task, model)
        for execution in ('dispatcher', 'external'):
            for model in (record('descriptive'), {'id': 'synthetic-unknown'}):
                with self.subTest(execution=execution, model=model['id']):
                    with self.assertRaises(ProductionError) as caught:
                        inputs.require_generation_model({**task, 'execution': execution}, model)
                    self.assertEqual(caught.exception.diagnostic.details['expected'], ['tag-based'])
                    self.assertIn('authoring.task.generation_model_requirements',
                                  caught.exception.diagnostic.required_action)
        upscaler = record('none')
        inputs.require_generation_model({**task, 'route': 'upscale'}, upscaler)
        self.assertEqual(task['generation_model_requirements'], requirement)
        unrestricted = {key: value for key, value in task.items() if key != 'generation_model_requirements'}
        inputs.require_generation_model(unrestricted, record('descriptive'))

    def test_each_declared_mode_is_preserved(self):
        for mode in ("tag-based", "descriptive", "unresolved", "none"):
            with self.subTest(mode=mode):
                target = record(mode)
                self.assertEqual(inputs.resolve_prompt_input(target), target["prompt_input"])
                card = inputs.prompt_input_card(target)
                self.assertEqual(card["prompt_input"]["mode"], mode)
                self.assertEqual(card["requires_vocabulary_search"], mode == "tag-based")

    def test_tag_workflow_retains_capability_evidence_but_authors_tags(self):
        target = record("tag-based")
        target["prompt_input"]["forms"].append("natural-language")
        target["prompt_input"]["vocabularies"].append("another-vocabulary")
        card = inputs.prompt_input_card(target)
        self.assertTrue(card["requires_vocabulary_search"])
        self.assertEqual(card["prompt_input"], target["prompt_input"])
        plan = card["prompt_authoring"]
        self.assertEqual(plan["preferred_wording"], "tags")
        self.assertEqual(plan["available_wording"], ["tags"])
        self.assertEqual(plan["vocabulary"], {
            "required": True, "action": "search-vocabulary",
            "vocabularies": ["fixture-vocabulary", "another-vocabulary"], "dialect": "fixture-family"})
        self.assertEqual(plan["prompt_style"], target["prompt_style"])
        self.assertEqual(plan["ordering"], target["ordering"])
        self.assertTrue(any("operation-only" in line for line in plan["composition"]))

    def test_structured_caption_remains_an_explicit_input_form(self):
        target = record()
        target["prompt_input"]["forms"].append("structured-caption")
        card = inputs.prompt_input_card(target)
        self.assertEqual(card["prompt_input"]["forms"], ["natural-language", "structured-caption"])

    def test_resolution_does_not_share_mutable_evidence(self):
        target = record()
        resolved = inputs.resolve_prompt_input(target)
        resolved["basis"][0]["statement"] = "A changed result does not change the record."
        self.assertNotEqual(target["prompt_input"]["basis"], resolved["basis"])

    def test_unclassified_acquired_model_gets_usable_unknown_guidance_without_evidence(self):
        target = {"id": "synthetic-unclassified", "prompt_style": "Retain the full scene.",
                  "ordering": ["relationship", "setting"]}
        card = inputs.prompt_input_card(target)
        self.assertEqual(card["prompt_input"], {
            "mode": "unresolved", "forms": [], "vocabularies": [], "basis": []})
        self.assertNotIn("prompt_input", target)
        plan = card["prompt_authoring"]
        self.assertEqual((plan["text_surface"], plan["evidence_status"], plan["preferred_wording"]),
                         ("unknown", "unresolved", "unspecified"))
        self.assertEqual(plan["available_wording"], [])
        self.assertEqual(plan["vocabulary"]["action"], "not-required")
        self.assertTrue(plan["composition"])
        self.assertEqual(plan["prompt_style"], target["prompt_style"])
        plan["ordering"].append("changed result")
        self.assertEqual(target["ordering"], ["relationship", "setting"])

    def test_malformed_supplied_input_is_not_replaced_with_unknown(self):
        for declared in (None, {}, {"mode": "descriptive", "forms": [], "vocabularies": [], "basis": []}):
            with self.subTest(declared=declared), self.assertRaises(ValueError):
                inputs.prompt_input_card({"id": "synthetic-invalid", "prompt_input": declared})

    def test_model_name_and_style_do_not_classify_available_forms(self):
        target = record("descriptive")
        target.update(id="synthetic-tags-only-name", prompt_style="Synthetic mixed and tag style words.")
        plan = inputs.prompt_input_card(target)["prompt_authoring"]
        self.assertEqual(plan["preferred_wording"], "natural-language")
        self.assertEqual(plan["available_wording"], ["natural-language"])
        self.assertFalse(plan["vocabulary"]["required"])
        target["prompt_input"] = record("none")["prompt_input"]
        plan = inputs.prompt_input_card(target)["prompt_authoring"]
        self.assertEqual(plan["text_surface"], "absent")
        self.assertIsNone(plan["preferred_wording"])

    def test_route_model_delivery_contains_the_same_actionable_plan(self):
        from route_reading import _model_material
        target = record("descriptive")
        with patch("model_suitability.guidance_card", return_value={}):
            _, raw = _model_material(target, None)
        delivered = json.loads(raw)[0]
        self.assertEqual(delivered["prompt_authoring"], inputs.prompt_input_card(target)["prompt_authoring"])
        self.assertEqual(delivered["prompt_authoring"]["prompt_style"], target["prompt_style"])
        self.assertEqual(delivered["prompt_authoring"]["ordering"], target["ordering"])

    def test_input_mode_and_owned_family_are_consistent(self):
        target = record("tag-based")
        target["prompt_dialect"] = ""
        with self.assertRaises(ValueError):
            inputs.resolve_prompt_input(target)
        target = record("descriptive")
        target["prompt_dialect"] = "fixture-family"
        with self.assertRaises(ValueError):
            inputs.resolve_prompt_input(target)

    def test_declared_input_forms_and_vocabulary_scope_are_consistent(self):
        changes = [
            ("tag-based", "forms", ["natural-language"]),
            ("tag-based", "vocabularies", []),
            ("descriptive", "forms", []),
            ("descriptive", "forms", ["tags"]),
            ("descriptive", "forms", ["natural-language", "tags"]),
            ("descriptive", "vocabularies", ["fixture-vocabulary"]),
            ("unresolved", "forms", ["natural-language"]),
            ("none", "vocabularies", ["fixture-vocabulary"]),
        ]
        for mode, field, value in changes:
            with self.subTest(mode=mode, field=field):
                target = record(mode)["prompt_input"]
                target[field] = value
                with self.assertRaises(ValueError):
                    inputs.validate_prompt_input(target)

    def test_evidence_identifies_its_source_scope_and_calendar_date(self):
        for field, value in (("source", " "), ("statement", ""),
                             ("scope", "unspecified"), ("observed_at", "2026-02-30")):
            with self.subTest(field=field):
                target = record()["prompt_input"]
                target["basis"][0][field] = value
                with self.assertRaises(ValueError):
                    inputs.validate_prompt_input(target)

    def test_pack_schema_enforces_the_same_declared_workflow(self):
        schema = json.loads((inputs.SCHEMA_PATH.parent / "pack-record-file.schema.json").read_text(encoding="utf-8"))
        for mode in ("tag-based", "descriptive", "unresolved", "none"):
            target = record(mode)
            with self.subTest(mode=mode):
                self.assertEqual(validate_against_schema({"kind": "model", "records": [target]}, schema), [])
        invalid = record("tag-based")
        invalid["prompt_input"]["vocabularies"] = []
        self.assertTrue(validate_against_schema({"kind": "model", "records": [invalid]}, schema))
        missing = record()
        missing.pop("prompt_input")
        self.assertTrue(validate_against_schema({"kind": "model", "records": [missing]}, schema))

    def test_public_model_card_exposes_input_and_basis(self):
        target = record("unresolved")
        with patch("model_suitability.guidance_card", return_value={}):
            card = model_card(target)
        self.assertEqual(card["prompt_input"], target["prompt_input"])
        self.assertEqual(card["prompt_input"]["mode"], "unresolved")
        self.assertFalse(card["requires_vocabulary_search"])

    def report(self, target: dict | None) -> dict:
        args = argparse.Namespace(model=target["id"] if target else None,
                                  dialect=None if target else "fixture-family", list=False,
                                  dialects=None, guide=None, weighting=None, service=None, mode=None)
        output = io.StringIO()
        with patch('generation_references.resolve_model_record', return_value=(args.model, target)), \
             patch.object(prompt_dialect, "resolve_resource", return_value=None), \
             patch.object(prompt_dialect, "find_dialect", return_value={"id": "fixture-family"}), \
             patch("model_suitability.guidance_card", return_value={}), redirect_stdout(output):
            self.assertEqual(prompt_dialect.render_report(args, None), 0)
        return json.loads(output.getvalue())

    def test_dialect_report_preserves_all_input_modes_and_evidence(self):
        for mode in ("tag-based", "descriptive", "unresolved", "none"):
            with self.subTest(mode=mode):
                target = record(mode)
                report = self.report(target)
                self.assertEqual(report["prompt_input"], target["prompt_input"])
                self.assertEqual(report["requires_vocabulary_search"], mode == "tag-based")
                self.assertEqual(report["execution_guidance"][0]["prompt_input"], target["prompt_input"])
                self.assertEqual(report["prompt_authoring"], report["execution_guidance"][0]["prompt_authoring"])

    def test_family_inspection_does_not_claim_a_selected_model(self):
        report = self.report(None)
        self.assertIsNone(report["model"])
        self.assertIsNone(report["prompt_input"])
        self.assertIsNone(report["requires_vocabulary_search"])
        self.assertEqual(report["dialect"]["id"], "fixture-family")


if __name__ == "__main__":
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
