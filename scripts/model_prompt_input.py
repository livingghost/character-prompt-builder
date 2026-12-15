"""Resolve prompt authoring from a selected record without model classification.

The record owns the documented wording and vocabulary requirements. Missing
input evidence stays unknown without preventing drafting or claiming that a
form is unsupported. Actual no-text, grammar and interface limits still apply.
"""
from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any, Mapping

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "model-prompt-input.schema.json"


def _check(value: Any, schema: dict[str, Any], where: str) -> None:
    from state_protocol import validate_against_schema

    errors = validate_against_schema(value, schema)
    if errors:
        raise ValueError(where + ": " + "; ".join(errors))


def _check_dates(value: Mapping[str, Any]) -> None:
    for index, basis in enumerate(value["basis"]):
        try:
            date.fromisoformat(basis["observed_at"])
        except ValueError:
            raise ValueError(f"prompt_input.basis[{index}].observed_at: expected a calendar date") from None


def validate_prompt_input(value: Any) -> None:
    """Validate a declared input workflow and its evidence; infer no defaults."""
    from state_protocol import read_schema
    schema = read_schema(SCHEMA_PATH)
    _check(value, schema, "prompt_input")
    _check_dates(value)


def resolve_prompt_input(record: Mapping[str, Any]) -> dict[str, Any]:
    """Validate declared input, or retain absent evidence as an unresolved input.

    Pack validation still requires its authored declaration. An acquired target
    can omit classification; no provider claim or evidence is fabricated for it.
    An explicitly supplied malformed declaration is never replaced by the default.
    """
    if not isinstance(record, Mapping):
        raise ValueError("model prompt input: expected a model record")
    selected = dict(record)
    if "prompt_input" not in selected:
        selected["prompt_input"] = {"mode": "unresolved", "forms": [], "vocabularies": [], "basis": []}
    _check(selected, {"$ref": "model-prompt-input.schema.json#/$defs/model-record"},
           "model prompt input")
    value = selected["prompt_input"]
    _check_dates(value)
    return copy.deepcopy(value)


def uses_tag_input(record: Mapping[str, Any] | None) -> bool:
    """Read the selected input mode without resolving a new target or inferring a family."""
    declaration = (record or {}).get("prompt_input")
    return isinstance(declaration, Mapping) and declaration.get("mode") == "tag-based"


def validate_input_profile(record: Mapping[str, Any] | None, profile: Mapping[str, Any]) -> None:
    """Apply the record's input contract to a separately selected execution profile."""
    if uses_tag_input(record):
        _check(profile, {"$ref": "model-prompt-input.schema.json#/$defs/text-generation-profile"},
               "text generation profile")


def generation_requirement_mismatch(task: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, Any] | None:
    """Compare a commissioned category against the actual generation model.

    The task owns the requirement. Never derive it from the selected model,
    the wording of a request, or an upscale target. Unknown model evidence is
    not proof that it satisfies an explicit category requirement.
    """
    requirement = task.get('generation_model_requirements')
    if (requirement is None or task.get('artifact') != 'image'
            or task.get('execution') not in {'dispatcher', 'external'} or task.get('route') == 'upscale'):
        return None
    allowed = requirement['prompt_input_modes']
    actual = resolve_prompt_input(record)['mode']
    return None if actual in allowed else {'expected': list(allowed), 'actual': actual}


def require_generation_model(task: Mapping[str, Any], record: Mapping[str, Any], *, file: str | None = None) -> None:
    mismatch = generation_requirement_mismatch(task, record)
    if mismatch is not None:
        from production_diagnostics import ProductionError
        raise ProductionError('INPUT_CONSISTENCY_ERROR',
            'The selected image generation model does not establish the commissioned prompt-input category.',
            phase='target-contract', file=file, pointer='$.generation_model_requirements.prompt_input_modes',
            required_action='Select a generation target whose documented prompt_input.mode is one of the '
                'allowed categories in authoring.task.generation_model_requirements.prompt_input_modes. '
                'If the commission has changed, edit that requirement at its authored owner using the new instructions.',
            **mismatch)


def _authoring_plan(record: Mapping[str, Any], value: Mapping[str, Any]) -> dict[str, Any]:
    """Turn documented choices into writing instructions, not an exclusivity claim."""
    mode = value["mode"]
    forms = list(value["forms"])
    available = list(forms)
    if mode == "none":
        surface, preferred = "absent", None
        composition = ["Use the selected operation's media and controls; it has no text prompt surface."]
    elif mode == "unresolved":
        surface, preferred = "unknown", "unspecified"
        composition = [
            "Use the user's requested form; otherwise use clear interface-neutral wording for the needed text.",
            "Input-form evidence remains unknown. Continue drafting from confirmed interface constraints and make provisional image or field choices explicit until their support is established.",
        ]
    elif mode == "tag-based":
        surface, preferred = "present", "tags"
        available = ["tags"]
        composition = [
            "Build both prompt channels from searched tag concepts using the selected family's grammar and ordering.",
            "Describe each subject through visible traits. Use tags for the action, relationships, layout and "
            "scene. Keep sampling and output settings in their native fields.",
            "For image preparation, use operation-only when no treatment is selected in the request or an applied adopted source. "
            "A mood or a generic artifact name alone leaves medium and technique open. Convey the mood through "
            "the subject, action, framing, lighting and scene details.",
            "Keep complete model recommendations. Treat a model's style block as ordering for an explicitly "
            "requested or adopted treatment.",
        ]
    else:
        surface = "present"
        preferred = "natural-language" if "natural-language" in forms else "structured-caption"
        composition = [
            "Write the information the combined input needs in direct natural language, following the selected model's prompt style and ordering."
            if preferred == "natural-language" else
            "Write the information the combined input needs in the documented structured-caption form, following the selected model's prompt style and ordering.",
        ]
        if preferred == "natural-language":
            composition.extend([
                "Identify subjects by visible features or their place in the supplied images. Use Studio names "
                "to find the design. Keep a name in the prompt only for a purpose such as requested lettering, "
                "required wording or an evidenced model trigger.",
                "For a new scene, connect each supplied image or region to the features it contributes and "
                "describe the new action. For a local edit, identify the base, change and continuing constraints. "
                "Read the resolved prose with only the actual attachments and fields.",
            ])
        composition.append("Use this form for first generation when the selected model and the commission support it.")
    if mode in {"descriptive", "unresolved"}:
        composition = [
            "Compose from the text, images and supported native controls the model will actually receive. "
            "Determine what the assigned images and native fields establish before deciding what the text adds.",
            *composition,
            "A readable supplied image can carry its assigned design, pose or other connected construction. "
            "Write usable image or region assignments and the situation, changes and distinctions the combination needs. "
            "Convey relevant author-only source content through the actual delivered carriers.",
            "Use precise verbal restatement for explicitly requested wording or emphasis, an unclear or conflicting source, or a documented target need. "
            "Keep settings in supported native fields; use text when it is their usable carrier. "
            "Retain explicitly required wording and meaningful visual composition.",
            "Preserve the requested depiction and any explicitly requested form; apply the exact parser and channel constraints separately.",
            "The model's input evidence records documented capabilities. Follow the selected authoring mode for this delivery.",
        ]
    required = mode == "tag-based"
    return {
        "text_surface": surface,
        "evidence_status": "unresolved" if mode == "unresolved" else "declared",
        "preferred_wording": preferred,
        "available_wording": available,
        "composition": composition,
        "vocabulary": {
            "required": required,
            "action": "search-vocabulary" if required else "no-text" if mode == "none" else "not-required",
            "vocabularies": list(value["vocabularies"]),
            "dialect": record.get("prompt_dialect"),
        },
        "prompt_style": copy.deepcopy(record.get("prompt_style")),
        "ordering": copy.deepcopy(record.get("ordering")),
    }


def prompt_input_card(record: Mapping[str, Any]) -> dict[str, Any]:
    """Deliver the writing plan, exact evidence and automatic vocabulary requirement."""
    value = resolve_prompt_input(record)
    return {
        "prompt_input": value,
        "prompt_dialect": record.get("prompt_dialect"),
        "requires_vocabulary_search": value["mode"] == "tag-based",
        "prompt_authoring": _authoring_plan(record, value),
    }
