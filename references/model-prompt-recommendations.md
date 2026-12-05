# Model Prompt Recommendation Contract

Verified: 2026-11-22

## Admission rule

A reusable model recommendation is committed only when a model publisher or identifiable model creator provides reusable prompt text or a named provider preset for that exact model or revision. Examples, generic prompting advice, and community folklore stay out of the defaults. User-authored semantic text remains authoritative and keeps its full length whatever room a recommendation needs.

Preserve every recommended term in the selected channel. Recommendations suppress model-specific failure patterns and support image quality. Removing or weakening them can reduce quality and strengthen unwanted behavior. Require an explicit user instruction for every removal, replacement or reduction. `negative_provenance.recommended_prompt_exclusions` records the exact removed text and its request evidence.

## Core-owned model decision

The core release evaluates only the model records owned by `packs/commons`.

| Pack | Model record | Decision | Rationale |
|---|---|---|---|
| `commons` | `gpt-image-2.5-flare` (OpenAI GPT Image 2.5 Flare) | No fixed reusable default adopted | Model guidance is task-specific; the core does not commit one universal positive or negative string. |
| `commons` | `gpt-image-2.5-sunburst` (OpenAI GPT Image 2.5 Sunburst) | No fixed reusable default adopted | Model guidance is task-specific; the core does not commit one universal positive or negative string. |
| `commons` | `grok-imagine-image-2.0` (xAI Grok Imagine Image 2.0) | No fixed reusable default adopted | Model guidance is task-specific; the core does not commit one universal positive or negative string. |
| `commons` | `seedream-5.5` (ByteDance Seedream 5.5) | No fixed reusable default adopted | The exact Runware interface is observed; natural-language directions remain task-specific. Critical exclusions belong in the positive prompt because no negativePrompt field is exposed. |
| `commons` | `minimax-h3-image` (MiniMax H3 Image) | No fixed reusable default adopted | The exact Runware interface is observed; natural-language directions remain task-specific. Critical exclusions belong in the positive prompt because no negativePrompt field is exposed. |
| `commons` | `qwen-image-2.1-pro` (Alibaba Qwen-Image-2.1-Pro) | No fixed reusable default adopted | The observed Runware interface accepts task-specific natural-language instructions; no universal prompt string is committed. |
| `commons` | `real-esrgan` (Real-ESRGAN x4plus) | No prompt recommendation applies | The restoration interface takes an image and scale, not a text prompt or negative prompt. |
| `commons` | `real-esrgan-anime-6b` (Real-ESRGAN x4plus anime 6B) | No prompt recommendation applies | The anime restoration interface takes an image and scale, not a text prompt or negative prompt. |
| `commons` | `animesharp` (4x-AnimeSharp) | No prompt recommendation adopted | The model is an image-restoration network. Its standalone provider contract remains unresolved, and no prompt text is invented. |
| `commons` | `ultrasharp` (4x-UltraSharp) | No prompt recommendation adopted | The model is an image-restoration network. Its standalone provider contract remains unresolved, and no prompt text is invented. |

## Nondefault-pack boundary

Model records in user-owned or third-party packs belong to those packs. Their IDs, aliases, provider limits, prompt recommendations, negative presets, provenance, and inventory stay out of this core reference and out of core regression fixtures.

When a non-bundled pack is explicitly enabled, runtime behavior comes from that pack's validated model record. The record itself must carry any admitted recommendation and its provenance. The core stays as it is when an owner changes, adds, or removes a model in a separate pack.

Core model-contract tests therefore use:

- the bundled executable offerings through the shared model capability case matrix; and
- synthetic in-memory records for transport modes, limits, upscaler classes, recommendation merging, and rejection cases.

A user-owned pack stays unread by them, contributes nothing to an expected model count, and lends none of its model IDs as test fixtures.

## Maintenance rule

Before publishing a core release, verify that:

1. core documentation leaves the current contents of a non-bundled pack unenumerated;
2. core tests pass with only `packs/commons` present;
3. tests that need additional models create synthetic fixtures in a temporary directory or in memory;
4. full-package construction may preserve and validate explicitly included packs while keeping their contents out of core defaults and expected test data.
