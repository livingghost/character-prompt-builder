# Visual reference activation and transport

Load this document only after a canonical record with linked visual evidence has been adopted, when the user supplies a reference, or when a reusable or generation-ready reference package is requested.

Choose the preparation owner from the source and execution path. Pack-backed evidence uses the Reference Use Plan below.
Supplied-image external edits use [Semantic instruction editing](runtime/semantic-instruction-edit.md) and its original-file bindings.
The authority and review principles apply to both; external editing does not require converting a raster into vector evidence.

## Activation gate

1. Inspect every adopted record.
2. Run asset lookup for that record.
3. Select only evidence whose authority matches the intended influence.
4. Assign each selected source an explicit role, scope and precedence under its preparation owner's contract.
5. Reject unnamed averaging between identity, pose, camera, color, material, lighting, and environment sources.

A prompt-only request does not call an image-generation API. It may still include selected SVGs when they materially support reuse. No-reference prompt-only output does not create empty reference manifests.

## Semantic reading

Use [Production direction](runtime/production-direction.md#read-and-apply-a-visual-source)
to determine the source contribution from the whole image and actual request
before dividing it into reference uses. Supplied raster images use that same
interpretation through their existing image-input owner. An assigned source can
supply connected construction across several roles. Interpret that contribution
at its chosen scope, then select actual images, supported native controls and
text to carry it into the received input.

Treat an SVG as visual evidence within its selected authority. The commission
can select a whole construction or a limited influence. Read three authorities
together:

1. The user brief and resolved image intent define the target.
2. The complete linked canonical record explains what the selected evidence means through its title, description, prompt fragments, `image_promise`, `staging`, `defaults`, `performance_language`, `style_reference_guidance`, and failure modes when those fields exist.
3. The SVG supplies visible construction, appearance, layout, and technique only within the selected role.

User anchors and the resolved target override source presentation. Record knowledge names the reusable meaning; visible evidence shows how that meaning is depicted. Do not infer a semantic claim from a filename, gallery title, color patch, mask, or unexplained shape alone. When the record and image appear inconsistent, stop and review the evidence relation instead of choosing whichever is convenient.

For each applied source, resolve the contribution it makes to the
commissioned picture: the subject and visible construction it supplies,
the changes this scene requires, and how it combines with the other
selected material. Preserve its full selected contribution and connected
relationships while resolving those changes. Keep the chosen interpretation,
actual scope conflicts and their resolution in the existing reference owner.
Source priority and excluded influence remain part of that authority record.

One SVG may serve several intended influences through separate declared
uses. The same pixels can carry several properties while each use retains
its own scope. Form the model input from these selected contributions under
[input composition](runtime/production-direction.md#carry-the-chosen-depiction-into-the-input).
The source assessment supplies the interpretation for that decision; the
actual scene, received media and supported fields determine the prose.

Connect the assessment to the task's existing applied sources, direction and
criteria. When a scope, coverage limit or conflict needs a decision, resolve it
from the affected subject, source evidence and intended result. Record the
selected interpretation in `direction.decisions` when it needs an authored
decision. Preserve the distinction between an observed source feature, a chosen
depiction and an unresolved detail. A reference's useful coverage and authority
determine its role, including a complete character sheet as primary evidence
where it supplies the required design.

Resolve actual scope overlaps using
[Exact reference delivery](runtime/reference-delivery.md#resolve-the-attributes-needed-by-this-image).
Choose the authority for a conflicting property or requested change, and carry
the selected result through the received images, supported controls or needed
target description. Complementary views and a scoped exception can coexist.
Resolve their relationship in the plan, then compose the selected contributions
as one model input under [input composition](runtime/production-direction.md#carry-the-chosen-depiction-into-the-input).

## Role map

Use these semantic boundaries to resolve actual questions about a canonical
reference's contribution and scope. External semantic plans may name other
explicit roles, such as `scene` or `geometry`. Each role locates possible source
authority; the commission and selected evidence determine the assignment. A
connected contribution can span roles and be carried by one readable image.
Other properties retain their own owners and can be separately assigned when
the request warrants that use. Deliver the selected contributions through
[input composition](runtime/production-direction.md#carry-the-chosen-depiction-into-the-input).
Technical artifacts narrow authority; they never widen it.

| Intended influence | Assigned contribution | Properties owned by other uses or the current depiction |
| --- | --- | --- |
| `identity` | species, anatomy, proportions, permanent markings, stable palette regions, mane, ruff, hair, grooming topology, identity equipment | pose, camera, expression, temporary state, clothing, room, source lighting |
| `pose-camera` | body arrangement, support, weight, contact, overlap, depth, viewpoint, perspective, crop, focal order | source identity, clothing, palette, environment identity, finish |
| `outfit` | garment silhouette, layers, closures, seams, fit, material construction | body identity, source pose, source wearer, room |
| `environment` | room or landscape layout, support surfaces, depth cues, spatial relationships, background objects | source subject identity, subject pose, clothing, source performance |
| `prop-accessory` | object construction, placement, grip, attachment, scale, contact path | source owner, unrelated pose, unrelated scene, incidental objects |
| `local-color` | named local color regions and their relationships | lighting direction, gloss, shadow topology, identity not defined by those colors |
| `lighting` | source direction, apparent size, contrast, softness, color, shadow placement when preservation is authorized | object identity, base material, pose, local color not caused by light |
| `surface-finish` | line economy, value grouping, edge handling, texture abstraction, highlight budget, rendering finish | subject identity, scene content, pose, wardrobe, source-specific text |

Apply retained design and local-color facts through the selected
[representation](runtime/render-contract.md#represent-the-selected-design).
The table separates source authority; it does not require unchanged rendered
pixels when the commission selects another treatment of those facts.

For a request such as "use this character with that pose and this background,"
record three uses even if two originate from one SVG. The character definition
supplies the adopted design, the pose use supplies the chosen body arrangement,
and the environment use supplies the setting. Resolve current expression,
outfit and other scene choices from their assigned sources and commission.
These assignments constrain source use. Carry their resolved visual outcome
through the actual received images, text and supported native controls. A
needed image or region direction belongs in the authored model-facing text;
its source-assessment record remains the basis for judging that input.

### Registered Character Sheet identity with other evidence

A registered Character Sheet does not create a second reference system. Once its accepted identity artifacts are linked to the character's canonical record, they enter the same Reference Use Plan as every other active pack artifact. Use the character record with `intended_influence=identity`; add separate record uses for `pose-camera`, `outfit`, `environment`, `prop-accessory`, `local-color`, `lighting`, or `surface-finish` only when those influences are explicitly selected for the current image. The resulting Prepared Reference Set is the single model-facing package.

The identity role is not a blanket veto on every visible difference, and non-identity roles are not permission to borrow the source individual. Scope decides the conflict. Stable anatomy, proportions, permanent markings, and other identity-fixed facts stay under identity authority. Body arrangement and viewpoint may come from `pose-camera`; garment construction may come from `outfit`; light behavior may come from `lighting`. Do not classify anatomical construction as a generic non-identity attribute merely because it is visible in another source. If anatomy itself is intentionally changed, that is an identity/form decision and must be represented by the owning identity or form contract.

Generation Package preparation has two provenance paths: pack-backed Reference Use Plans and supplied-file-only preparation. Do not claim a fully audited mixed package when a Character Sheet board is only a local file and other sources are pack artifacts. Register the sheet identity into the pack/catalog path first, or keep all references in supplied-file preparation. External edits retain selected local originals and their acquisition evidence in the semantic binding. Never splice prepared outputs by hand.

## Reference-to-prompt synthesis

Compose from the commissioned picture, source assignments, actual delivered
images and supported fields through
[input composition](runtime/production-direction.md#carry-the-chosen-depiction-into-the-input).
The source reading establishes the selected contribution and what must survive.
Settle open picture choices at their owning stage. Before writing, assess what
the selected images and supported fields carry, what assignments the model
needs, and what the text must add to complete the commissioned picture. Use the
actual received input and existing source applications for this decision.

Identify an image or board region's contribution when the model needs that
direction. A readable image can carry its full assigned construction, including
appearance, clothing, color, finish or a whole scene. Convey a new action,
place, state, change or necessary premise in text or supported fields when the
combined input needs it. Use precise description for a consequential distinction
the combined input still needs, such as a changed fastening, a source
disagreement or a required contact. An important design property can be fully
supplied by an assigned image.

When a source is available only to the author, transfer its necessary visual
contribution through received text or supported controls, including the details
and connected relationships a faithful recreation requires. The source's selected
scope remains the fidelity basis regardless of carrier.

Settle source precedence in the reference plan and communicate its visual
outcome through the carriers the input needs. For example, assign a face to one
source and the outfit to another, or state the required garment change directly. Keep an
exclusion when it resolves an independent target boundary. The full set of
unselected properties remains reference-management information. A state that
is unselected from a pose source may still be chosen from the current brief
or retained scene. Revisions preserve that scene within their actual edit scope.

Use record knowledge for the selected depiction. Fuller histories, defaults,
possible failures and example objects retain their own roles. Resolve geometry
where ownership, support, contact, depth, framing or large-form relationships
carry the construction, preserving its intended degree. A selected source can
carry complex geometry and detail; text or supported controls resolve a chosen
change and any remaining ambiguity.

Read the final prompt, supported controls and committed ordered media together
as the model's input. A role recorded only in a working plan supplies no instruction
to the receiving model. Check the actual attachment and board regions for
readable evidence of their assigned contribution. Compare the whole received
input with the commission and retained source reading, including requirements
carried by the images. Exact file bindings establish delivery; the author
judges whether those pixels and words communicate the intended result.

Trace a consequential mismatch to its owner. Missing contribution calls for
source interpretation or input repair. Softened degree calls for the intended
relationship. Competing appearances need a resolved source assignment or
representation. Attachment limitations need a supported transport. A clear
input followed by a different returned image is a realization issue, assessed
from that output. Retain unresolved coverage in the existing task records for
review. Supplied pixels cannot establish the effect of text in isolation.

For a consequential unresolved reading of the combined input, use the existing
[competing-realization test](runtime/prompt-composition.md#competing-realization-test).
Compare it with the original commission and sources under its independence
limits; ordinary authoring needs no additional form or second approval.

Synthetic example with a character sheet and an environment source:

```text
Illustrate a potter shaping the rim of a clay bowl at a wheel. Use the character sheet for her appearance, work clothes and illustrated finish, and Image 2 for the studio interior. She looks at the rim while guiding it with both hands. Make the shaping action readable.
```

The scene specifies what happens; the images supply the assigned construction
and appearance. A sheet's alternative views remain evidence for one character.
The requested picture determines the output layout.

## Layer roles

- Layer A may control stable identity, shape, markings, local color, clothing construction, and accessory construction when authorized.
- Layer B controls only the named evidence channel, such as structure, value, color, saturation, highlight candidates, or subject mask.
- Layer C is a transport recipe. It does not create new visual authority.

Choose the artifact that matches the declared job:

- use `faithful-archival.svg` when authorized identity, outfit, prop-accessory, local-color, lighting, or surface-finish evidence must remain visible;
- use `structural-line-tone.svg` for pose-camera, support, contact, perspective, crop, or environment layout without importing source color as authority;
- use color, saturation, specular, and subject-mask audit artifacts only for their named measurement channels;
- never treat a mask, placeholder color, audit overlay, or simplified structural projection as faithful subject appearance.

When a faithful SVG supplies identity for a new state, record its identity
scope in the plan and give the model the selected appearance source together
with the current scene. The carrier's technical form preserves pixels; the
authored assignment and depiction determine their intended use.

## Conditional artifacts

These artifacts belong to canonical reference preparation. External instruction edits retain their semantic plan and exact original files instead.

- Deliver `reference-use-plan.json` only when one or more references are selected or a reusable reference package is requested.
- Deliver `surface-lighting-plan.json` only when source lighting or material response must be explicitly preserved, rescoped, or replaced.
- Deliver `prepared-reference-set.json` only for a target-specific or generation-ready transport.
- Deliver the selected SVG files themselves. A path or hash alone is not delivery.

## Target transport

For a target that accepts several images, retain selected sources as separate
ordered inputs where their assignments need independent carriers. One readable
image can carry several related contributions. For a target that accepts one
image, select a coherent carrier; when separate sources must share that input
and the adapter supports boards, build one labeled disposable board and retain
the panel manifest. Rasterized carriers are build artifacts and do not replace
the source SVG.

Match transport claims to the exact interface:

- When the interface supports several ordered images but no per-image role controls, preserve each selected carrier and bind its order position internally. Add a prompt clause when the model needs that order to resolve a subject or role.
- When it supports role-specific adapters, weights, or controls, map each setting to the same semantic reading; a high weight never grants broader authority.
- When it accepts only one seed image for image-to-image, treat that input as holistic coupling. Do not claim independent character, pose, and environment control. Use a reviewed single board or one coherent carrier only when the adapter supports it, disclose the reduced control, or stop and revise the plan.
- When it accepts raster only, rasterize the selected SVG deterministically. Do not send raw SVG, replace it with a nearby artifact, or redraw it from memory.

If the selected model cannot express the required role separation, change the technical path without changing the image intent. A different intermediate model may prepare a role-integrated carrier only when the user permits that model path and the final generation still preserves the declared authority and provenance.

**Reference hygiene.** Prepare reusable character evidence with a sharp face,
even light and a readable outline. A plain ground, one clearly assigned subject
and a front or three-quarter view provide a useful starting arrangement; front,
profile and three-quarter views can supply complementary coverage. Around a
thousand pixels or more on the short side is a preparation guideline. Judge the
actual face and required detail regions at the delivered size, including their
size within a sheet or board. Select additional views or details when angle,
occlusion, several subjects, filtering or exposure obscures a needed attribute.
Choose their number from the task's coverage and the interface limits. A clear
full sheet can remain the principal reference. Carry the chosen place, action,
light and camera through the readable images, supported fields and text the
combined input needs, including any necessary reference assignments.

**Service records.** How a service is called is recorded once, in the `service-profiles` resource of the active pack: endpoint, authentication shape, request envelope, operations, asynchronous delivery and polling, error shape, and limits, with one observation date and one source for the whole record, because a record is refreshed as a whole from the service's documentation. A model's behaviour is not in that record; a model record carries it, and an offering inside the model record says how the model is exposed on one service (its identifier there, the request keys per input mode, and the limits that service enforces, such as a duration band). The same model on a second service is a second offering, not a second record. Scripts read the record rather than carrying endpoints of their own, and print its observation date beside what they send, so an ageing record is seen before it fails.

**Composition and rendering across interfaces.** Choose this path when the
selected rendering interface cannot directly carry the required reference
roles, but supports image-to-image input and the user permits an intermediate
composition. Prepare one coherent picture from the assigned character panels
and scene sources, expressing each figure's appearance and state with that
figure. The rendering step receives that picture and the requested treatment.
Preserve the composition and change the intended finish through the controls
the exact interface actually provides. Choose strength from that control's
documented meaning and inspected results: the amount that retains a required
pose, face or garment while changing its treatment depends on the model,
input and operation.

A sampling seed supplies no character-sheet content. Carry a recurring design
through the supported image, reference or trained-identity inputs and the
description needed by the target. Record those inputs and evaluate identity
across the resulting images; reusing a seed alone establishes no continuity.
An interface that accepts only a holistic image-to-image input cannot thereby
claim independently controlled character, pose and environment roles.

For the rendering input, select the finish and any visible content the received
picture and supported fields still need. Bind consequential distinctions to
their subjects through the target's supported image assignments, syntax and
controls. Attribute transfer between
figures is a possible failure to inspect, not an inevitable effect of every
tag. If it occurs, repair the affected relation through supported wording,
regional controls, masks or another authorized operation. A proposed content
change still needs the source authority and direction that justify it; an
extra rendering step creates no new authority. Register the composition and
rendering as separate assets, retaining their exact inputs and relationship.
The composition can be accepted as a source even when the rendered image is
the selected final frame.

## Surface and lighting

Color evidence does not determine gloss or shadow. Resolve source-lighting authority as `preserve`, `rescope`, or `replace`. Separate form, cast, contact, and ambient-occlusion shadows from broad sheen, hard specular, rim light, reflection tint, roughness, wetness, and material response. A specular audit marks highlight candidates only.

## Review

Use the preserved attributes and requested changes from production direction
and the reference assessment as the existing review criteria. Compare the
actual candidate with its assigned source regions, taking the target view and
accepted variation into account. Record the visible result, its interpretation
against the criterion and the limits of the observation. Use `indeterminate`
when inspected evidence cannot resolve a criterion, and `not-assessed` for a
criterion that has yet to be inspected. Input integrity and visual realization
remain separate findings.

First compare the combined construction at its requested scope. Correct
identity, readable words and plausible contact can coexist with a different
balance, viewer relationship or visual force. Then inspect each declared role
after generation:

- identity drift: the target character changed or inherited the pose source's subject;
- geometry drift: pose, support, contact, crop, or depth no longer matches the pose-camera authority;
- environment drift: the setting lost its layout or imported a subject from the environment source;
- source-state leakage: source expression, clothing, wetness, injury, props, text, or lighting appeared without authority;
- technical leakage: masks, placeholder colors, audit shapes, board labels, or rasterization artifacts entered the image;
- prompt omission: requested additions or replacements never became visible.

Repair the failed role first. Change its prompt clause, carrier, weight, or precedence without globally strengthening every reference. If the interface cannot isolate the repair, treat that as a capability limit rather than repeatedly rewriting unrelated prompt content.

Link the repair to the existing review observation and affected direction
decision. State the desired resulting attribute and retain the working features
of the candidate. Choose the prompt, reference, transport or supported editing
operation that addresses the observed cause, then evaluate the next actual
image against the same retained and changed requirements.
