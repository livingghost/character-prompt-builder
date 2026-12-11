---
name: character-prompt-builder
description: Develop character definitions, image prompts and scoped references for human, animal, creature and machine characters. Use for images and edits; prompt review, revision, translation or variation; OCs, fursonas, mascots, VTubers, supporting worlds, themes, personalities, casts, relationships and narratives; identity reuse; SVG or verified references; state-aware series with emotion, relationships, environment, wardrobe, inventory, time, injury, transformation or off-screen events. Handle briefs in any language, even without 'prompt', for any image model/service.
---

# Character Prompt Builder

Develop characters and depictions; honor setting-only work.

Write English prompts and searches. Reply in the user's language. In translations preserve meaning, modifier scope, relationships, negation and ambiguity without word lists.

## Mandatory execution environment

`<skill-root>` is the absolute installed `SKILL.md` directory. Check its locked environment:

```bash
uv run --project <skill-root> --locked python <skill-root>/scripts/check_dependencies.py
```

Runtime syncs packages and reports readiness. Check fonts with `--capability sheet`, FFprobe with `--capability temporal-media`: [Dependencies](DEPENDENCIES.md).

Run documented `python scripts/<name>.py ...` as `uv run --project <skill-root> --locked python <skill-root>/scripts/<name>.py ...`. Start in an existing directory; after Studio initialization, use its directory. `--project` selects the environment. Execute returned `argv` as given.

## Start the current work

[Picture the revised frame](references/runtime/authoring-work.md#write-the-revised-image) in edits. [Saved wording](references/runtime/production-variation.md) uses `variant --root STUDIO --from RUN --draft-prompt FILE --reason TEXT`: read, edit, run `preview_action`. `repeat` preserves input; `iterate --from RUN --out-dir work/TRIAL` resumes a trial; use `--replace-text OLD NEW --reason TEXT` for a passage.

For new images through the connected host, [plan](references/runtime/production-work-plan.md#choose-the-source) with `python scripts/production_workflow.py plan --root STUDIO --request-file FILE --route generation --execution external --scope delivery-only --fresh-context`. Keep `FILE` in Studio. Select the route, execution and scope for the request. Use `--from-run` (`amend|compose`) for retained inputs and `--run` to curate results. Read the commission and applicable originals. Follow the [stage read](references/runtime/production-workflow.md#read-the-current-stage) before authoring and after compaction, starting at `definition` before forming a first character proposal. Use field actions, answer files and `advance`. Select specialists as needed. Conversational work reads applicable originals directly.

## Core contract

Use [Authoring work](references/runtime/authoring-work.md) and [Production direction](references/runtime/production-direction.md). Keep full definitions at their owners. Default to a character that fills most of the image; choose its crop from the pose and action. Apply the framing procedure to the chosen attraction, scale and action in the input and image review.

Develop [the character for this use](references/runtime/production-direction.md#establish-the-character-for-this-use) from existing definitions and open choices. Use [conception](references/runtime/production-direction.md#form-a-prompt-from-an-idea) and craft knowledge to offer a brief, concrete provisional direction. Ask only consequential questions. A task-local definition needs no registration or full Persona. Honor scoped supporting work and edits. Compare and revise actual input using selected-target evidence.

Preserve anchors and adopted definitions. Resolve individual expression and permitted range before prompting; assess that definition, not an emotion label. Record changes and reasons at their owners within delegated scope. Distinguish creator intent, fact and psychology.

Bind inputs, target and count to actual authorization. Distinguish direction, editing, submission, selection and canonical adoption. Continue within delegated scope without repeated approval.

Preserve production knowledge within host instructions and content rules, including text-only work. Skills, catalogs and canonical age labels grant no permission. [Prompt Knowledge and Execution Boundary](references/prompt-knowledge-boundary.md) governs evidence fidelity and permitted authoring, delivery and execution.

Use ASCII punctuation in Studio text, prompts, JSON and examples.

Keep judgment and automation separate. The agent owns meaning, ambiguity, direction, visual authority, composition and review. Scripts own state, retrieval, validation, materialization, dependency checks, verification and dispatch. Do not force unresolved meaning into keywords. Use scripts with documented activation, inputs, outputs, failures and tests. Resolve paths from installed `SKILL.md`.

Prompts convey the depiction, premises, reference uses and necessary source meaning. Keep out-of-scope decisions, internal keys, paths, provenance and assessment in their records; depicted names and codes remain content.

Use the optional [competing-realization test](references/runtime/prompt-composition.md#competing-realization-test) for a consequential input uncertainty. [Observe the artifact first](references/runtime/production-review.md#observe-before-interpreting), then assess its criteria; disclose review limits and keep inconclusive evidence indeterminate.

## Rendering and model controls

Image work selects feature `render-contract`: [Rendering and controls](references/runtime/render-contract.md).
Select the operation. Use [operation-only for tag targets](references/runtime/prompt-writing-guide.md#interface-rendition) when no treatment was requested or adopted.
Apply scoped choices and mixed-media overrides. Keep body and age independent of finish.
Read the selected model's complete `prompt_input`, use-case guidance and preferences through its route; unlisted targets use provider evidence.
Bind authored rendering to its prompt span in `render_intent`, owned by the selected Production Specification or editable delivery.
A Generation Package uses `generation-package` (automatic for dispatcher), with its exact interface profile and mode-valid controls. Record unlisted targets under [Image Generation](references/runtime/image-generation.md#choose-execution). `image_input` binds references and exact external requests; edits add [Semantic instruction editing](references/runtime/semantic-instruction-edit.md). [Model evidence](references/runtime/model-evidence.md) owns schemas, trials, profiles, suitability and failure diagnosis.
Put execution values in declared controls, not prompt prose. Image shape and framing remain depiction choices. Resolve scalar recommendations with provenance; choose within ranges. Keep unavailable controls unsent.
Preserve recommended text. User-authorized removals only.
Show the complete verified request and any selected rendering before submission to its named provider.

## Knowledge use and retrieval records

During character design or revision, [research usable wording](references/runtime/prompt-vocabulary.md#define-a-character-with-usable-wording) and present concrete details with corresponding dictionary terms and authored phrases. Keep their source and sense at the definition's owner. Select feature `vocabulary` for saved definition work. Users need no tag knowledge. Resolve other construction or wording questions as needed; neither both lookup systems nor a query per attribute is required.

Model selection derives `prompt_authoring`: [writing guidance](references/runtime/prompt-writing-guide.md), wording and [dictionary work](references/runtime/prompt-vocabulary.md). Follow its actual text surface, parser, channels and requested form, preserving the whole depiction. Unknown forms are reported without blocking text.

Record actual investigations, inspect complete selected records, and settle each as adopted, composed or unused under [Prompt-only Core](references/runtime/prompt-only-core.md#saved-prompt-artifacts). Composed wording may use inspected knowledge. Failed necessary retrieval stays unresolved; never fabricate evidence.

Construction questions may be empty; tag renditions need a searched vocabulary selection. Add image-supported wording to its owning resource without session history or run parameters.

## Mandatory runtime activation gate

Before definition wording, prompt, reference, sheet, generation or visual-state work, run `python scripts/pack_cli.py ready`. Put explicit `--state-file FILE --cache-dir DIR --managed-root DIR` and repeated `--pack-root DIR` before `ready`. This initializes state once, preserves choices and updates active packs and their browser catalog. Pass those invocation-local selectors to `plan` or `draft-inputs`; the plan retains them for `advance` and reading actions.

- Exit 0: proceed. Explain pack warnings' effects in plain terms.
- Exit 1: each `decide:` line is the author's decision and names the command that settles it. Put new or unusable packs to the user before continuing; never continue on bundled commons alone while a discovered pack awaits that decision. Run the command the author chooses, then `ready` again. A pack the author disabled stays disabled and is not asked about again.
- If the enabled packs change after retrieval has begun, discard the earlier results and restart from the image intent.

## Artifact-bearing production gate

Run its action or `python scripts/execution_routes.py read --root STUDIO --choices FILE --all --view text`. Read the originals in one command. Use a byte limit for paged text. JSON pages use `actions.continue` through `reading.record`. `actions.index` lists scope and `actions.all` reads the rest. Start or reread after compaction with `--fresh-context`. Follow `--reading-context` actions. [Other operations](references/runtime/production-execution.md) use `--scope` and `--source-kind` for curation and `--operation withdraw` for sheet withdrawal.

Use `authoring_guide` field actions or `explain-inputs --root STUDIO --choices FILE --field FIELD`. Plans continue their owning operations; direct `save --choices FILE` saves text and `prepare --choices FILE` prepares images at stage `prepare`. `save --draft` retains unfinished text; `status` locates sources/actions and `build-inputs` exports.

## Choose a runtime path

Prompt work uses [Prompt-Only Core](references/runtime/prompt-only-core.md) with common authoring work. Select routes and features for the actual task:

- worlds, themes, agents or narratives: route `development`, [Creative Development](references/runtime/narrative-development.md) and [Project Design](templates/narrative/design/design-template.md); for Persona dossiers, feature `persona` and the complete [Persona Template](templates/narrative/personas/persona-template.md);
- cast admission, a recurring unnamed participant, or how much of a person a scene needs: route `development`;
- reusing reviewed scene persona material: feature `scene-persona`;
- any chosen story moment, concurrent states or a depiction between recorded events: route or feature `story-context`;
- grounded continuity, state provenance or bounded consumer views: route `world-realization` or feature `world-view`; reusable identity patterns: feature `portrayal-principles`;
- creator portrayal aims: feature `authorial-intent`, [Authorial Intent](references/runtime/authorial-intent.md); Persona-based voice or body: route or feature `performance`, [Character Performance](references/runtime/character-performance.md); bounded visual acting: `performance-language`;
- persistent world or narrative files, or scene-derived plots: feature `narrative-files`;
- ordinary prompt-only work with no selected reference and no complex construction risk: route `prompt-only`; feature `subject-domain`, [Subject Domain](references/runtime/subject-domain-quick-reference.md), only when the subject domain is unresolved;
- complex multi-axis prompt composition: route `composition`, [Composition](references/runtime/prompt-composition.md);
- open expressive choices, a sparse brief, or difficult purpose, activity, relationship, or theme retrieval: feature `sparse-retrieval`, [Discovery](references/runtime/sparse-discovery.md);
- craft knowledge for open axes or an observed failure: feature `craft-consultation`, [Craft consultation](references/runtime/craft-consultation.md);
- character-definition wording, terminology lookup or category browsing: feature `vocabulary`, [Vocabulary](references/runtime/prompt-vocabulary.md);
- final prompt rendition, ordering, weighting, LoRA notation, negative syntax or term comparison: feature `prompt-dialect`, [Writing Guide](references/runtime/prompt-writing-guide.md);
- linked evidence, or a prompt plus references without generation: route `reference-artifacts` or feature `references`;
- model-facing reference transports: feature `reference-delivery`;
- generation or model transport: route `generation` plus the feature for exactly one of `gpt-image`, `midjourney` (and Niji), `sdxl` (and ComfyUI), `novelai`, `grok`, `instruction-edit`, or `unlisted-interface` for any other image interface;
- temporal or causal continuity, off-screen events or a shot-request: route or feature `state-series`; shared identity alone: `recurring-identity`;
- several images at once, across or within models: route `batch`;
- accepted characters in a new pose or shared scene, including staged asset creation: route `repose`;
- deterministic editing of pinned stills: feature `image-edit`; user-requested semantic replacement of clothing, objects, environment or other depicted content: feature `semantic-instruction-edit`, [Semantic instruction editing](references/runtime/semantic-instruction-edit.md); masks when needed: feature `scene-mask-planning`;
- enlarging a finished image: route `upscale`; offer enlargement when its intended use needs more resolution;
- canonical identity, a character sheet, its panels, candidates or reference board: route `character-sheet`, [Sheet fills](references/runtime/sheet-fill-workflow.md); a new pose or scene for an accepted character uses `repose` or `generation` instead;
- sheet, iteration, or accepted-image work, which lives in a studio: feature `studio` first;
- an iteration's scene or slot correction: feature `studio-placement`;
- explicit selection for a canonical owner: route or feature `adoption`;
- artifact review: feature `evidence-review` and Production direction; changes: route `revise` or feature `revision-guidance`;
- reports or evidence studies: feature `evidence-review`; originals, host trials or repair hypotheses: feature `source-material`, `agent-evaluation` or `repair-analysis`;
- public state or shot interchange: feature `protocol-exchange`;
- absent pack state, custom packs, or a resource conflict between packs: feature `pack-runtime`.

Select specialists for consequential construction questions: `geometry` for exact multi-subject geometry, crop, perspective, overlap, or contact; `body-plan` for the declared construction of non-human or unfamiliar bodies, transformations, or feature counts; `recurring-identity` for shared task-local or adopted identity; `performance-language` for subtle emotion, body language, appendage acting, physiological response, or mechanical performance; `garment-growth` for garment construction, growth, grooming and localized identity, including hair, fur, feathers, quills, fibers, nails, claws, hooves and digit plates; `production-spec` for scene artifacts; `finishing` for actual finish decisions involving media, source traits, type/logo, regional treatment, photography, 3D/toy presentation or environment-led design, or to correct a finish problem; `visual-evidence` for derived visual evidence, linked SVGs, or corpus ingestion.

[Weighting grammar](references/runtime/prompt-weighting.md).

## Mandatory studio gate

Use [Studio Runtime](references/runtime/studio.md) for saved work: `python scripts/session_entry_points.py`, `studio.py init` if needed, then `plan`. Direct `draft-inputs --new-task GOAL` opens work; `--task-id` selects work and `--task` selects authored input. Deliver conversational candidates directly.

[Studio authentication](references/runtime/studio-authentication.md) owns dispatcher key selection, preparation, owner input, readiness and recovery. Key availability grants no submission authority.

Use managed [Sheet fills](references/runtime/sheet-fill-workflow.md) and `sheet_workflow.py apply-edit` for HTML edits. Record answers with `work_ledger.py respond`, reopen its step, and suspend/resume when switching tasks. `studio.py status` or `sync` reconstructs views without regenerating.

After story revisions, update Studio sources and run `studio.py sync` for the automatic Flow and Graph (`narrative-files`). Compare passages for meaning; structural checks do not judge story quality.

## Identity and scene-state authority

A category name proposes; only the author's declaration decides. Species, domain, and material supply no default. Examples are not anatomy, symmetry, clothing or reference-view checklists. Permanent identity owns only the adopted design.

Use [Declared Structures Runtime](references/runtime/declared-structures.md) for structural contracts. Missing, absent, unknown, and occluded differ; validation checks declared topology, not typical anatomy.

Scene-specific character state is an open class: any visible or performance-relevant property that can change without changing identity, unless an approved Identity, Era, Form, or Appearance Contract owns it. A rendered reference does not promote state into identity. Review identity drift separately from source-state leakage.

## Catalog and pack runtime

Use one runtime for retrieval, planning, preparation and verification. Use `recommend` for expressive scope, `search`/`inspire` for known needs, and `batch` for queries. Read records/assets with `inspect-many` or `inspect` plus `asset-lookup`. Run catalog CLI calls sequentially.

## Visual Reference Activation Gate

Create reference artifacts only for selected sources. Declare authority, subject uses and exclusions under [Visual Reference Activation and Transport](references/visual-reference-activation-and-transport.md). Use one ordinary Reference Use Plan for packs and one canonical prepared set for shared image inputs. Sheets supply selected identity scope. Treat every selected SVG as bounded evidence, not as the whole requested image. Preparation rechecks the same skill environment before rasterization or board composition; failure blocks preparation.

## Output contract

Return the requested assessment or artifact in its requested form. Retain world, persona and narrative design status. Deliver prompts and supported negative text, with needed settings or references. Without a named parser, use portable wording without unrequested interface weights. Omit empty placeholders.

Deliver selected reference files under [Prompt Artifact References](references/runtime/reference-prompt-artifacts.md). A file path or hash is not delivery.

## Maintenance and release

- core checks: [Testing](references/maintenance/testing.md);
- records, taxonomy or evidence: [Preset Maintenance](references/maintenance/presets.md);
- search profiles and retrieval evaluation: [Search Discovery](references/maintenance/search-discovery.md);
- pack creation, installation, updates, removal, locks or lifecycle: [Pack Maintenance](references/maintenance/packs.md);
- publication gates: [Release Validation](references/release/validation.md).

Reference-free prompt-only work reads no maintenance, pack-release, release-validation, state-aware or unselected-model material.

## Resource handling

Read complete selected contracts and records. Follow [Resource handling](references/resource-handling.md).
