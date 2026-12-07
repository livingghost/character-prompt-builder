# State-Aware Series Runtime

Use this document for temporal or causal continuity, approved scene-state carry-over, visible consequences of prior or off-screen events, or an arriving shot-request.

Independent scenes that share identity without carrying scene state use the ordinary image route or `batch`, with `recurring-identity`. Repeated appearance requirements can apply to each scene without asserting that one scene inherits another's condition or history. Apply the complete shared definition and per-image review under [Character Identity Contract](../character-identity-contract.md#source-to-input-and-review-coverage); classify an identity reference's retained and discarded content under [rendered-reference transfer](../character-identity-contract.md#rendered-reference-transfer-boundary). Identity reuse alone requires no event ledger, state snapshots or continuity graph. Keep selected Identity, morphology, Era, Form, Appearance and state authorities at their applicable scopes.

## Contents

- [Authority graph](#authority-graph)
- [State domains and visibility](#state-domains-and-visibility)
- [Morphology and grooming continuity](#morphology-and-grooming-continuity)
- [Scene Production Specification](#scene-production-specification)
- [Rendered-reference identity transfer](#rendered-reference-identity-transfer)
- [Reference Selection and materialization](#reference-selection-and-materialization)
- [Conditional state authorities](#conditional-state-authorities)
- [Optional consumer boundary](#optional-consumer-boundary)

## Authority graph

When world rules, themes, portrayal or narrative intent are being designed, use
[World-Coherent Creative Development](narrative-development.md). Relevant world records and
phase-specific personas supply their scoped baselines; this runtime governs approved scene state.
A proposed world change, relationship turn or future persona is not an executed state event.
A theme, genre convention or author-only plan cannot override current state.

Do not reconstruct current state from chat memory. Stateless participants retain their independently selected Identity and morphology contracts. Apply the graph and state-resolution steps below to each state-aware subject, using approved artifacts:

```text
Identity, Era, Form, and Appearance contracts
+ approved State Event Ledger and State Processes
-> World State Snapshot
-> Character State Snapshot
+ Scene Context Snapshot
-> Visual State Projection
-> Asset Render Specification
-> scene-specific Production Specification
```

The Identity Contract owns stable anatomy, proportions, markings, distinctive details, asymmetry, identity-level accessories, stable performance vocabulary, and stable grooming construction. The State Event Ledger owns approved change over story time. Scene Context owns current relationships, environment, wardrobe, inventory, props, disclosure, and planned transitions. Visual State Projection decides what the current camera may show, what remains hidden, what performance consequences are visible, and which text or references carry each critical fact.

The authority order remains user intent and approved canon, approved identity and event history, resolved snapshots and context, Visual State Projection and Production Specification, then selected catalog knowledge and the studio defaults. A scene record cannot overwrite identity or history. Do not paste the whole history into the prompt; project only current visible or performance-relevant truth while preserving hashes and source references.

Inspect recorded events and exact resolver viewpoints with [Story Timeline](story-timeline.md).
Its read-only page is an aid to choosing inputs, not a new source of canon.

## State domains and visibility

Track state as open domains:

- physical condition, injury, healing, wetness, dirt, fatigue, aging, and form;
- felt, expressed, masked, and physiological emotion;
- directional relationship state, authority, trust, conflict, contact boundaries, public mask, and private behavior;
- season, temperature, humidity, weather, physical light, approved locale or culture, and environmental body response;
- wardrobe layers and condition;
- owned, possessed, carried, equipped, stored, transferred, consumed, lost, damaged, or repaired objects;
- character-specific processes such as transformation, curse progression, overheat, seasonal coat, or recovery.

Off-screen events remain real when approved. If the underlying feature is hidden, show only approved visible consequences through posture, behavior, condition, or performance. Do not expose an undisclosed fact because the state model knows it. Resolve time jumps from events and approved Era Contracts; do not invent aging merely because years passed. Multi-entity transfers are atomic.

Regenerate a prompt package when a scene-visible semantic input changes: identity, era, form, appearance variant, visible state, wardrobe, prop or inventory binding, expressed emotion, relationship blocking, environmental response, camera, lighting, target, or reference selection. A knowledge-only update with no visible or performance consequence updates state without forcing a new image prompt.

## Morphology and grooming continuity

Resolve frame character before body-build prose can fill it by implication. Carry one face-body frame declaration, load-bearing landmark-relative measurements, and exact accessory geometry into resolved morphology and the Production Specification.

For recurring or structurally unfamiliar subjects:

1. Author or load one `species-morphology-profile`.
2. Inventory meaningful present and absent features, counts, laterality, attachment topology, dimensions, surfaces, articulation, function, expression role, development, and near-species differences.
3. Author or load one `individual-morphology-contract` containing the face-body frame, exact measurements, feature instances, markings, asymmetry, damage, grooming, nails or claws, accessory geometry, personal performance behavior, tools, state boundaries, and unresolved fields.
4. Resolve the active form and current state into `resolved-morphology` for the shot.
5. Carry visible and hidden feature references, count and attachment proof, expression-channel state, crop rules, and uncertainty into review.
6. Never infer an undeclared part or capability from a broad creature label. Never erase a declared part because it lies outside the crop.
7. For a fictional species, direct topology and feature records are authoritative; a real-species noun is optional.
8. When a shot-request supplies the shot, validate species, individual, identity, state, and visible-feature hashes before composing.

For anthropomorphic or creature subjects, distinguish human-like head hair from base covering, mane, ruff, facial hair, and localized fur or hair systems. Record presence or absence, boundaries, section map, landmark-relative length, density, direction, texture, color relationship, silhouette role, clearance, and continuity. Stable construction belongs to identity; wetness, wind, disorder, compression, raised fur, and temporary styling belong to current state.

For every localized identity detail, use the subject's own left and right, anchor it to stable landmarks, separate physical depth from color, state count and distribution, and preserve visibility or occlusion rules. Leave hidden continuation unspecified. Ask one focused question when a signature detail is materially ambiguous.

## Scene Production Specification

Use `templates/production-spec-template.json`, `templates/performance-language-template.json`, [Production Specification](../production-specification.md), and [Performance Language Specification](../performance-language-specification.md). `state_protocol.py make-lineage` acquires selected artifact paths and derives their hashes, or finalizes a stateless lineage with `--mode stateless`. Select actual reviewed nodes for a continuity graph; do not calculate and copy their hashes. A state-aware subject references its Identity Contract, State Snapshot, and Visual State Projection; the specification references the sealed State Lineage and Scene Context.

Use only consequential modules. Fine controls may cover identity projection, proportions, head and facial construction, hair and regional covering maps, current physical state, wardrobe layers and condition, inventory, torso and support geometry, separate left/right hand and leg chains, coordinated performance channels, gaze target and head rotation, relationship distance and contact, environmental response, depth, camera, crop, lighting, and selected rendering knowledge.

Validate saved artifacts:

```bash
python scripts/state_protocol.py validate <artifact.json> [...]
python scripts/production_spec.py validate production-specification.json --require-content
python scripts/validate_state_protocol.py .
```

The first two commands validate authored artifacts; `validate_state_protocol.py` validates the repository-wide protocol set.

Author only the complete field structure defined by the current Production Specification template. Artifact identity comes from structure, semantic IDs, hashes, and lineage rather than independent internal version fields.

## Rendered-reference identity transfer

A rendered character reference mixes four evidence classes: permanent identity, scene-specific character state, source-render context, and contamination. A request such as `use the same character` does not tell the target model which visible properties are identity. Scene-specific character state is every visible or performance-relevant property that can change while the subject remains the same character unless an approved Identity, Era, Form, or Appearance Contract owns it.

Audit the source into five groups before prompt writing:

1. permanent identity to transfer;
2. approved scene-specific state to continue because the user or resolved state requires it;
3. source-only scene-specific state to discard;
4. source-render context or contamination to discard or rescope, including camera, crop, lighting, environment, finish, readable text, logos, insignia, and watermarks;
5. target scene state and rendering needed to communicate this image. Select
   those requirements under [Prompt Composition](prompt-composition.md#select-the-depiction),
   rather than filling every possible state channel.

Source scene state is unlocked by default. A rendered pixel does not promote a feature into the Identity Contract. Stable hair, mane, ruff, facial hair, and regional covering construction already owned by identity remain stable and must not be discarded as temporary grooming.

Audit scene state through attention and awareness; facial, vocal, gestural, postural, action, contact, and support articulation; physical, physiological, emotional, and surface condition; current appearance and presentation; possession, inventory, equipment, and prop bindings; relationship state, social stance, and viewer awareness; environmental response; and current era, form, transformation, or appearance state.

The audit establishes source scope. The agent expresses the selected target
and each reference's use through the actual delivered images. Subject IDs,
lineage and source-state audits remain in their owning records.
For example, with a synthetic identity source:

```text
Use Image 1 for the courier's permanent appearance. Depict the courier handing a sealed parcel to the shopkeeper across the counter. The courier holds the parcel out as the shopkeeper reaches to receive it. Both look at the parcel. Follow the selected wardrobe references for their clothing.
```

Specify additional state or construction when it carries the requested meaning
or resolves a real source conflict. Unneeded source details and unselected
alternatives are omitted rather than converted into visibility permissions.

Scope pack sources through the canonical Reference Use Plan and direct sources through their reviewed state bindings. Identity evidence supplies only named permanent identity. Scene and structural evidence supplies only its declared composition, support, contact, prop, camera, environment, light, or other influence. Reject source character identity and source-specific text or insignia from nonidentity references. Review identity drift and source-state leakage as separate failure classes.

Keep complete authority in the reference binding. Prompt brevity does not weaken that binding. Communicate an assigned use in text only when it helps the model resolve the requested depiction; otherwise let the scene wording and supplied pixels carry the depiction. Internal identifiers, panel bounds and source-state audits remain in their owning records.

## Reference Selection and materialization

A finalized Reference Selection governs the scene's state-aware subjects. A Reference Use Plan owns each pack source's semantic and technical authority. A plan item assigned to a state-aware subject must match its selected source, subject and intended influence. Other subjects and scene references retain their ordinary scopes. The plan preserves story range, graph hashes, visible-feature requirements and excluded state.

Use the existing source owner to prepare one set:

- For pack sources, execute the reviewed Reference Use Plan with `reference_runtime.py execute --reference-selection`. The executor retains direct state references beside its pack rows.
- For a selection containing only supplied files or adopted Studio sources, use `prepare_generation_references.py --state-selection-file`.
- Append ordinary references for stateless subjects or the scene with `--studio-selection-file` and `--studio`, or `--supplied-selection-file`, on either executor.

For current Studio canon, use [Studio Canon References](studio-canon-references.md) to populate the exact source and proof from an adopted slot. No image pack registration is required.

Pack rows keep plan order. Direct state rows follow in selection order, then additional ordinary rows in their authored order. State-scoped rows match that selected subsequence exactly. A generic row cannot name a state-managed subject or discard the state scope of its selected source. Each state row preserves `subject_id`, optional `subject_uses`, `binding_id`, `covers`, `intended_influence`, `review_dimensions`, `unsupported_or_occluded_state`, and `unsupported_assumptions`.

For state-aware A and stateless B, add B's accepted face and outfit choices without a B state context:

```sh
python scripts/reference_runtime.py execute --plan reference-use-plan.json \
  --reference-selection selection-a.json --studio STUDIO \
  --studio-selection-file choices-b.json --output-dir reference-package
```

[Studio canon references](studio-canon-references.md) defines the ordered choices. Both source owners retain their original IDs, hashes and adoption evidence.

Build a finalized selection after confirming the exact sources and influences used by its state-aware subjects:

```bash
python scripts/select_state_references.py \
  --bindings state-aware-reference-bindings.json \
  --selection-id <selection-id> \
  --identity-contract identity-contract.json \
  --state-snapshot state-snapshot.json \
  --story-order <story-order> \
  --required-feature <required-visible-feature> \
  --out reference-selection.json \
  --state-file PACK_STATE_JSON \
  --cache-dir CATALOG_CACHE \
  --managed-root MANAGED_PACKS \
  --pack-root ADDITIONAL_PACK_ROOT
```

For several state-aware characters, retain their independently finalized selections:

```bash
python scripts/select_state_references.py \
  --selection selection-a.json --selection selection-b.json \
  --selection-id SEL-SHARED-SCENE --out reference-selection.json
```

`subjects[]` contains each `subject_id`, identity, era, appearance and snapshot
hashes, story order and required state features. Every selected row names its
subject. Coverage and unresolved requirements are evaluated per subject.
`--reference-order-file` optionally supplies the complete ordered list of
`{"subject_id":"A","binding_id":"BIND-A"}` pairs. Input order remains stable
when no order is authored. `--limit` is an explicit logical selection limit;
there is no fixed aesthetic quota.

The Production Specification's subjects with `state_snapshot_ref` are its
state-aware cast. Other subjects can remain stateless. In production authoring,
`authoring.documents.state_graphs` accepts selected lineage roots and an explicit
inventory of artifact paths:

```json
{"lineages": ["state/selected-lineage.json"],
 "artifacts": ["state/species.json", "state/individual.json", "state/identity.json",
               "state/snapshot.json", "state/context.json", "state/projection.json", "state/render.json"]}
```

The selected lineages already own their node commitments. The state owner
resolves their exact dependency closure from the supplied files, including
optional era, form, appearance and visual authority nodes when declared. A
missing or changed node fails with its required type and hash; no nearby file is
substituted and no state is inferred. Unused inventory nodes do not enter the
graph. Paths follow the authoring input's source resolution.

For an explicit compiled file outside authoring, use `state_protocol.py
acquire-graphs` with repeated `--lineage` and `--artifact`, `--production-spec`,
optional `--reference-selection`, and `--out state-graphs.json`. The output is the
complete validated graph array accepted by `generation.state_graphs` or
`--state-graphs-file`. A complete authored array is also accepted. The executable
state-aware pilot writes `generated/state-graphs.json`.

The builder checks every graph's schema, hash, ownership, chronology, morphology
and projection edges. Graphs cover the state-aware subjects exactly once and
agree with the common scene context and render decisions. The existing primary
lineage must occur exactly once. Both builders derive its lineage and snapshot
from that graph; supplied scalar values must match. The package commits the complete array and
`state_graphs_sha256`; verification repeats the graph checks. A second character's
invalid graph cannot borrow the first character's valid hash or feature coverage.

Pass the same state selection and pack runtime into reference materialization and the state-aware Generation Package builder. A change to authority, source, influence, state graph, or visible requirement requires a newly reviewed plan and selection.

## Conditional state authorities

Read only the authority activated by the work:

- stable identity coverage: [Character Identity Contract](../character-identity-contract.md); detailed species/individual layering: [Morphology and Species Contracts](../morphology-and-species-contracts.md);
- temporal events and snapshot semantics: [State Event Ledger](../state-event-ledger.md); snapshot-to-prompt execution: [State-Aware Prompt Workflow](../state-aware-prompt-workflow.md); artifact discovery: [State Protocol Schema Index](../state-protocol-schema-index.md);
- state and adoption records: [Shared State Protocol](../state-protocol.md). Before compilation, validate every incoming `shot-request` with `python scripts/shot_request.py <request.json>` and its required binding arguments;
- view coverage, candidate generation, or adoption: [Reference Bundle Workflow](../reference-bundle-workflow.md);
- observed-render drift ownership and repair: [State Write-back Routing](../state-writeback-routing.md);
- identity testing on a documented video target: [Video-model Identity Evaluation Battery](../video-model-identity-evaluation-battery.md).

## Optional consumer boundary

Local state-aware authoring is complete without exchange. A supplied artifact is an optional input validated under the public contract; no external authoring process or application is presumed.

At the optional boundary, exchange explicit public records. The same studio
may hold every record; no external authoring role is required. Receiving
a record never adopts a design, updates state, obtains media or sends a model job.

For a declared interchange profile, publish the exact payload with its public declaration:

```bash
python scripts/build_interchange_envelope.py \
  --profile shot-request --payload-type shot-request --payload STUDIO/request.json \
  --payload-id REQUEST_ID --out STUDIO/exchange/request
python scripts/validate_integration.py \
  --envelope STUDIO/received/request/envelope.json \
  --declaration STUDIO/received/request/declaration.json \
  --payload-root STUDIO/received/request --direction consumes
```

`REQUEST_ID` must equal the actual request's `request_id`. The output directory
is new and contains `artifact.json`, `declaration.json` and `envelope.json`.
Required feature support, declared identity, exact bytes and the public payload
schema are checked before use. The author separately selects the received record
and resolves local state, reference media and production requirements.

For the full set of public types, use [Protocol Exchange](../protocol-exchange.md).

## Grounded multi-unit coordination

Use [World Realization](world-realization.md) to coordinate source-pinned units across presentation
order, independent story targets and explicit state-dependent reference queries. It calls the
existing `state_protocol.resolve_world`; snapshots remain rebuildable and events remain the owner
of mutations. Its author-facing bundle is not a new Generation Package. Select and review the
recipient view, then execute the normal projection, reference, prompt and generation contracts.

Keep entity identity, a resolved state, an asset's exact bytes, a role-specific lookup key and a
portrayal identity distinct. Query equality neither adopts a reference nor proves model-level
identity. A generated first appearance remains a candidate. Review expected versus observed
output with the [write-back route](../state-writeback-routing.md), preserving intentional omissions,
contrasts and departures under actual creator decisions.


## Artifact evidence and completion

Complete the operation actually commissioned under [Production workflow](production-workflow.md), preserving this document's interpretation, retrieval, authority and adoption boundaries. An authored plan, prompt or design uses [Authored storage](production-authored-storage.md): save its exact revision and perform delivery or review when requested. Model execution instead prepares its exact input, captures the actual result and binds review and selection to that result. Canonical adoption records its own decision and destination.

`production_workflow.py status`, `impact` and `resume` expose current dependencies, artifact integrity and the next action. Close the owning work task when its requested result is complete. A search hit, saved revision, generated image and adoption each establish their own scope.
