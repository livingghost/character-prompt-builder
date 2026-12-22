# Exact reference delivery

Use the selection, coverage and wording sections when authoring model-facing
reference contributions, including a prompt with already supplied images.
Preparation records and verifies the selected source bytes, subjects, order
and authority. Package dispatch uses one committed prepared reference set;
external image inputs use the original-file mapping in
[Semantic instruction editing](semantic-instruction-edit.md).

## Selection and authority

Retrieve applicable production knowledge and inspect each selected source
before using it. Choose images with the identity, clothing, physique,
finish or other evidence the current request actually needs. Establish each source's selected contribution, authority and useful coverage
for this request. Resolve its limits in the source applications.
Absence from an ownership category, capability list or example is not a
reason to exclude that property from the image or its reference. A capability
query lists supported controls, not attributes that must be suppressed. An
unselected property leaves the target open; only a specific conflict or
intended target change supports a source-transfer exclusion.
A rejected result or an earlier difference image remains comparison evidence
unless its useful contribution is deliberately selected for the next input.
Recency alone supplies neither suitability nor a reason to discard a valid
source. Keep competing states out of the same assigned influence unless their
scopes resolve the difference. A model's observed attachment limit constrains
execution; the task determines which sources are useful.

A character sheet is a document containing views of its assigned subject.
Use relevant views within the source's declared scope; panel selection need not
be prescribed when several views carry complementary information. Let the
selected images carry the outfit and appearance they supply. Author the
current action and expression from the commission, retained scene, assigned
source contributions and open choices. Add individual detail images when needed for legibility.

Distinguish each source's assigned contribution and its limits for
preparation and review. Identity, expression, wardrobe, lighting, pose and
camera can have different owners. An unselected source state remains a
current-scene choice; its exclusion from that source does not decide the
target state. Resolve conflicting scopes against the actual source and current
intent, then deliver the chosen contributions under
[input composition](production-direction.md#carry-the-chosen-depiction-into-the-input).

Choose the supported contribution this request actually uses. For example,
pose, camera framing and silhouette can contribute independently. Choosing
pose alone leaves camera and crop with the depiction's owner. A source's
available capabilities describe possible uses, not additional assignments.
Choose the source and contribution before its descriptive, tag or mixed
wording. Inspection and complete-input review assess meaning and suitability;
preparation records the selected scopes.

### Resolve the attributes needed by this image

Read the source's overall form and distinguishing details at the fidelity the
commission needs. Keep that understanding and the complete adopted design as
the review basis. Decide which actual image can carry each relevant
contribution, including its readable coverage and any requested change.
Several views can complement one another; a complete sheet can carry the
character's appearance without transcription into an anatomical description.
Record unreadable or unseen details as coverage limits in the current direction.

Source priorities resolve competing evidence for the same subject and
property; they grant no additional influence and do not settle conflicts
between different people or purposes. The authored model input communicates
the resulting appearance and selected image contributions. A current-scene
change belongs to its depiction or semantic edit. Permanent design changes
follow the owning Identity, Era, Form or Appearance Contract. Identity use
leaves current expression, action and camera to their target-scene owners.

Read the full source scope and resolve applicable exceptions while selecting
its contribution. Account for required target properties through actual media,
controls or description under [input composition](production-direction.md#carry-the-chosen-depiction-into-the-input).
Choose specific text where the combined input needs a consequential distinction. For
example, a portrait and a sheet with different face shapes can need "Use
Image 1 for her short, rounded muzzle; use Image 2 for her coat and tail."
The local feature resolves the real disagreement. When the portrait supplies
the whole face coherently, "Use Image 1 for her face" carries that assignment.
Apply the same reasoning to complex construction and exact reproduction.

Synthetic example: Image 1 supplies a potter's appearance and work clothes;
Image 2 supplies the hand position at a wheel. The model can receive:

```text
Illustrate the potter shaping a bowl in an open courtyard. Use Image 1 for her appearance, work clothes and painted finish, and Image 2 for the hand position on the bowl. She watches the rim as the wheel turns in afternoon light.
```

The images supply the selected construction; the prose supplies its use in
this scene. A newly requested blue glaze or an unreadable required ring needs
its own supported description. Reference records retain the finer source
decisions and criteria used to review the result.

## Record selected reference uses

For prepared references, record the source decisions from
[Selection and authority](#selection-and-authority) and
[Resolve the attributes needed by this image](#resolve-the-attributes-needed-by-this-image)
through the existing plans and bindings.

Record each source's `controls` and `must_not_control` in the reference plan.
These fields distinguish its assignments for preparation and review.
Identical positive and excluded scopes are contradictory and rejected;
the agent resolves semantic conflicts against the actual source and intent.

A canonical influence names its available capabilities. Select the contribution
this request actually uses with `selected_controls` on the record-use decision.
New JSON declarations require that choice; an omitted list remains unresolved.
Each value must be one of the supported capability strings returned by
`reference_runtime.py capabilities --influence INFLUENCE`; the preparer intersects
that choice with the actual artifact's technical capabilities. For example,
`pose-camera` can contribute pose, camera framing or silhouette relationships
independently. Choosing pose alone leaves camera and crop with the depiction's
owner. The short `RECORD_ID=INFLUENCE` form selects the whole influence; use it
when that entire contribution is intended. The available capability list is
not a checklist to expand into every reference role. The available capability
list is not an exclusion list. A property's absence from the list is not a
reason to put that property in `must_not_control`, `do_not_transfer`, negative
text or an instruction such as "exclude its rendering". Without a selected
treatment, the combined input may leave rendering open to the supplied media
and model; that needs neither an exclusion nor a replacement style description.
Record an exclusion for an independently intended target change or actual
conflict, not from the inventory's silence.

`control_expressions` optionally maps a selected capability to the target's
actual wording. The selected capability remains the authority boundary; its
expression supplies the description, tags or mixed syntax to deliver. An
authored image-input plan instead owns these words directly at `use_for`.
Choose the supported source and contribution for this task before choosing
their expression. The validator checks the declared subset and exact delivery;
source inspection and the complete-input review assess meaning and suitability.

Keep task-bearing source decisions in `task.direction.decisions`, applied
sources and criteria. Image inputs own their scopes in `use_for` and
`do_not_transfer`; prepared references use `controls` and `must_not_control`.

Use `prepare_generation_references.py --image-input-plan-file PLAN --studio STUDIO`
for authored `use_for` and `do_not_transfer` scopes. The plan can pin an existing
prepared set through `prepared_references`. Its source, state, adoption and pack
scope must match exactly. Existing candidates remain candidates until their
actual owner adopts them.

The supplied-selection input is an ordered array with `role`, `source` and
optional `subject_uses`. A synthetic two-character example:

```json
[
  {"role": "identity-a", "source": {"kind": "supplied-file", "reference_id": "a-original",
   "resolved_path": "/absolute/studio/inputs/a.png"},
   "subject_uses": [{"subject_id": "A", "use": "identity", "priority": 0}]},
  {"role": "identity-b", "source": {"kind": "supplied-file", "reference_id": "b-original",
   "resolved_path": "/absolute/studio/inputs/b.png"},
   "subject_uses": [{"subject_id": "B", "use": "identity", "priority": 0}]}
]
```

The preparer measures media type and hashes. Each `subject_id` must resolve to
an actual Production Specification subject. `use` names a canonical intended
influence. Lower `priority` numbers win within the same subject and use;
equal priorities supply complementary evidence. Priority grants no additional
influence and never settles a conflict between different people or purposes.
Leave the array absent or empty for references without a character assignment,
such as a room plan. Multiple characters without story state require no state graph.

One image may carry several subject/use entries. A pack record declares them in
its selected-record decision, for example:

```sh
python scripts/reference_runtime.py plan \
  --record-use '{"record_id":"wardrobe-record","intended_influence":"outfit","selected_controls":["garment and wearable construction"],"subject_uses":[{"subject_id":"A","use":"outfit","priority":1}]}' \
  --transport-mode prompt-artifacts --source-lighting-mode replace --out reference-use-plan.json
```

A state binding limits assignments to its character and declared influences.
A plan narrows them to its selected influence. Studio identity use requires the
matching identity adoption. The Reference Use Plan retains canonical pack
technical authority. Identity use leaves current expression, action and camera
to their target-scene owners.

One prepared set may contain state-aware A's pack references and stateless B's
accepted Studio face and outfit. Execute the pack plan with `--reference-selection`
and append B's `--studio-selection-file` choices, using `--studio` for their owner.
Use `--supplied-selection-file` for direct source choices instead.
Without pack sources, combine `--state-selection-file` with either direct input.
State eligibility covers the managed rows; other subjects require no invented history.
The state row retains its subject assignment in the binding. The authored prompt identifies that subject through the delivered inputs.

## Reference identities and coverage

A reference use has one stable ID, separate from its position among delivered
images. In editable dispatcher choices, select it at
`authoring.references.additional_references[].id`; an explicit image-input plan
uses `references[].id`. Give each use a distinct ID such as `keeper-face`.
When a selection first needs an ID, the authoring builder preserves a unique
`source.reference_id` when available, or assigns `reference-` followed by a
UUID. Read the assigned value in the saved choices. Reordering attachments
keeps the use ID and derives the new attachment positions.

The compiled prepared reference row records that use as `reference_id`, and
the image-input row records the same value as `id`. A supplied file's
`source.reference_id` identifies its original source; several uses of one
source can have different use IDs. Standalone canonical preparation derives a
stable use ID from the canonical record, source artifact, influence and subject
assignment. Other native prepared rows retain their declared source reference
or state binding ID. Inspect the selected rows or the input guide when
continuing such work; file names and attachment numbers do not assign those
identities.

Identity coverage adds the prefix `reference:` to the use ID when it exposes
the source inventory. That prefix belongs to the coverage source, and is not
added to the reference use or the `carriers[].reference` field.

| Location | Synthetic value | Meaning |
| --- | --- | --- |
| `additional_references[].id` | `keeper-face` | Stable selected reference use |
| Prepared row `reference_id` / image-input row `id` | `keeper-face` | The same use through preparation |
| Identity inventory source `id` | `reference:keeper-face` | Original image and scope that identity coverage must account for |
| Identity binding `carriers[].reference` | `keeper-face` | The selected reference carrying that identity |
| Delivered image | `Image 1` | Current model-facing attachment position, derived from transport |

For example, a binding can cite `"source": "reference:keeper-face"` and carry
that source with `{"kind": "reference", "reference": "keeper-face", "use": "identity"}` in
`carriers`. Use the inventory's exact source ID when selecting coverage;
the [identity coverage contract](../character-identity-contract.md#source-to-input-and-review-coverage)
defines the rest of that binding. Prompt wording identifies delivered images
by their actual positions and relevant visual content.

## Author the consumed reference direction

Compose the scene with its actual media through
[input composition](production-direction.md#carry-the-chosen-depiction-into-the-input).
Add a direction when the model needs the image's selected contribution
identified. The source-use record retains the wider authority decision. For a descriptive target, name the selected contribution at its useful
scope, such as the character's appearance and work clothes. A precise feature
description is useful when the image assignment needs that distinction.

Group related contributions into one phrase when that carries the intended
meaning. Preserve required distinctions within the current frame. Use the
target's actual grammar; carry independently required target boundaries
at their authored scope.

When a text direction is needed, identify the image by its actual attachment
position and relevant visual content. A shared board can assign different
contributions to its panels or regions; name the relevant region when that
distinction needs text. Count media slots from the files the request will
actually supply: several roles or regions of one board use that board's
single input slot. A field template leaves its provider identifier unresolved
until the actual binding exists. Internal panel bounds and source IDs belong
to preparation records.

A target with verified `native-fields` reference transport receives the
selected scope through its declared native mappings. Use those fields and add
text for a needed contribution they do not carry. Reference directions are
optional in every text channel. When preparing an executable input, bind any
selected directions through
[Bind reference wording to prepared media](#bind-reference-wording-to-prepared-media)
and review the resolved text with its actual media.

## Bind reference wording to prepared media

Use the stable reference use ID to bind an authored contribution when a
reference direction is useful. The inspector returns `reference_text_slots`,
including each usable marker and its current value. Replace WORDS in the
use's `wording_marker` with the chosen contribution. The selected scopes and
subject assignments remain bound to the phrase in the preparation record.

Synthetic source and its delivered text for a portrait in the first attachment:

```text
Give the keeper {{reference:keeper-face:controls|the short muzzle and three cheek marks}} of Image {{reference:keeper-face:attachment_number}} as she peers around the door.
```

```text
Give the keeper the short muzzle and three cheek marks of Image 1 as she peers around the door.
```

Use the plain `controls` marker when the selected words are themselves the
model input, such as a `control_expressions` tag phrase inside an authored
weight. This marker copies the selected terms verbatim. For example, a scope
identifying "Mira's approved coat" can stay with the source. Write "the green
coat on the left of Image 1" when that is how the model can identify it.
A `must_not_control` marker inserts the exception text literally. A limit on
one source's influence only calls for an exclusion in the picture when that
exclusion is independently intended. An inventory or capability query that
does not name a property supplies no such intention; do not exclude the
property from the reference or picture for that reason. Check the expanded
wording in each channel, including the integrated prompt when it is the
delivered one.

| Marker field | Delivered value |
| --- | --- |
| `attachment_number` | Actual image position after ordering and deduplication |
| `controls\|WORDS` | The authored words for this reference use, inserted at this position |
| `controls` | The selected contribution expressions, joined by comma and space |
| `must_not_control` | Declared exceptions, only where the author places this optional marker |

A shared board keeps its panel bounds, selected subjects and scopes in internal
binding records. Pixel coordinates are transport metadata and cannot be used
as prompt markers. A selected direction's attachment number and contribution
markers bind the chosen meaning to prepared media without exposing
implementation geometry.

Preview the resolved text before dictionary or model grammar work:

```sh
python scripts/reference_delivery.py --prepared-set WORK/prepared.json \
  --prompt-file WORK/prompt.txt --out WORK/resolved-prompt.txt
```

Use `--image-input-plan PLAN --studio STUDIO` in place of `--prepared-set` for
an external input. The command returns the complete resolved text and its
source-to-final ranges. `verbatim_scope_uses` identifies text inserted through
bare `controls` or `must_not_control` markers. Each row gives the channel,
reference ID, field, text and target range (zero-based characters, end
exclusive). Check these words in their sentence. This report distinguishes
marker forms even when they produce identical words. It does not interpret
the wording or change the prompt. `--out` writes the same final UTF-8 bytes for vocabulary
search. Edit the original prompt and contribution owners; the resolved file is
an inspection surface. Normal preparation performs the same expansion before
checking grammar, vocabulary, limits and final input hashes.

The package retains authored literals and a derived `reference_text` record.
Its verifier recomputes the substitution from the bound references and compares
the actual transported text. For an external source request, markers belong in
the request's ordinary prompt field. The image-input builder expands that source
before schema and prompt checks; a materialized external plan retains the
derived record beside its final request. This record is produced by the compiler
from the work and carries no assessment or approval. The agent still reviews
the complete final text and actual media for meaning, source fit and intended
effect; successful substitution establishes delivery alone.

## Bind the actual transport

The following prepared-set commands apply to reference-runtime and Generation Package delivery.
An external request binds the same logical rows to its declared field paths and upload evidence.

After rendering or copying the actual transports, the reference preparation runtime derives their actual attachment mapping. For multi-image input, identical committed transport hashes and media types share one attachment. Logical reference rows retain their distinct sources, adoption, roles and subject uses. For a single-board input, every logical reference points to attachment 1 and its exact panel rectangle in pixels from the top-left, and a board with several source panels consumes one model image slot in total. Source hashes, transport hashes, roles and panel rectangles must agree with the prepared set.

The map is authoring input for the agent. Interpret its subject assignments, scopes and precedence into the selected depiction using [Prompt Composition](prompt-composition.md#prompt-assembly-and-review). Internal keys, numeric priorities, panel bounds and request field paths stay in the binding record. Identify delivered images by their actual order only when an optional reference direction needs it. A source panel identifies evidence; it does not prescribe the output layout.

```sh
python scripts/reference_delivery.py --prepared-set WORK/prepared.json
```

Pass the complete prepared-set document, not the raw array of selected source rows. Relative carrier paths resolve from the prepared-set file's parent by default. Use `--package-root WORK` only when those paths intentionally use another base. The inspector accepts the same selected pack runtime as preparation: supply `--state-file STATE --cache-dir CACHE --managed-root MANAGED` together, with any applicable `--pack-root ROOT` values.

This inspection validates the complete prepared set and returns `bindings` with attachment positions, scopes and subject assignments. It submits and mutates nothing. Normal preparation uses the same functions through `prepare_generation_references.py` and `reference_runtime.py`. Review the authored prompt against those bindings and the actual attachments before packaging.

Inspect the committed carrier at its delivered size as well as the original
source. Confirm that the needed face, marking, seam or other evidence remains
readable after panel selection, rasterization, board assembly or resizing.
Compare each reference-use instruction with the actual attachment position,
subject and visible region. Check that the intended output attributes agree
with both the source scopes and the current target. A hash and panel rectangle
establish which bytes and region are bound; the agent establishes their visual
suitability. Read the complete prompt and delivered carriers as one request:
identify the present situation, relevant source attributes and their intended
uses from what the model receives. Supply a necessary scene premise in text
when those carriers do not establish it. Source records, earlier conversations
and authoring decisions retain their own information; their existence alone
does not deliver that information with the images. Compare the receiving-input
reading with the intended depiction before accepting the assignment. Carry a
material coverage limit into the existing direction and review criteria, and
choose a clearer authorized source or transport when the requested result
requires that evidence.

For an external request, inspect the same mapping from its declared image field paths:

```sh
python scripts/reference_delivery.py --image-input-plan image-input.json --studio STUDIO
```

This reads an existing prepared origin when the plan names one. Each binding records its exact request field, such as `["images",0,"uri"]`, for transport verification. External image numbers follow the actual array positions within each native media field shape; independent named media slots retain their declared field order. A prepared origin supplies the board region for each logical reference. Different sources may share one external field when they use the same verified carrier and uploaded value; their individual roles and scopes remain recorded. When a semantic reference instruction is needed, author it using the image positions and controls the target actually receives while keeping panel bounds internal. Preparation verifies the exact request, image mapping and source bytes; the agent reviews whether the received prompt and media convey the assigned uses.

### Upload the selected media for one generation

For dispatcher work, `production_workflow.py execute` owns the upload. It reads
and verifies the sealed carrier bytes, invokes the selected service's declared
HTTP upload interface, and records the actual provider response and returned
media identifier before sending the generation request. The service definition
and transport own the upload fields and response shape.

#### Bind a hosted carrier URL

A transport declares whether its HTTP interface receives file bytes or imports
an existing media URL. For a URL-import interface, `task.upload_sources` binds
the actual prepared carrier file to its remotely readable URL. This synthetic
excerpt selects the hosted bytes of one Studio-relative carrier:

```json
{
  "upload_sources": [
    {
      "file": "work/reference-inputs/attachments/reference.png",
      "url": "https://assets.example.org/reference.png"
    }
  ]
}
```

Select this file and URL in `authoring.task.upload_sources` in the common
draft. The file is Studio-relative and must contain the exact carrier bytes
hosted at the URL. The builder measures its content and binds the URL to the
current prepared carrier by digest, so reordering references does not require
editing media indices or hashes. A shared board is one carrier even when it
supplies several logical references. Identical carrier bytes can share one URL;
conflicting URLs for the same bytes are refused.

Select the exact prepared image's URL from the owner's existing storage or an
available host interface. A local path is not a remotely readable URL, and the
adapter does not publish local files to create one. The generated authoring
source-file record preserves the selected bytes as evidence. A later change to
those saved file bytes is refused. When an edit removes or changes a carrier,
`build-inputs` drops its inherited URL selection; select the newly hosted carrier
file and actual URL when the changed input needs one. Preparation records the
source dependency and seals the URL with the carrier's hash, size and media
type. The URL-import transport verifies the provider's stored bytes against
that carrier before accepting its issued identifier. Byte-upload interfaces
receive the sealed content directly.

#### Recover uploads and cleanup

Each generation owns fresh uploads. Recovery of the same unfinished execution
can continue from its completed uploads; a new generation uploads again.
After the generation reaches a known terminal result and its returned images
are captured, execution deletes its uploaded input media through the selected
transport's declared deletion operation. A pending or failed cleanup remains
explicit and cannot cause another generation request. Each uploaded input gets
one deletion request. A deletion error, including a missing target, is recorded
without retrying that deletion; the saved images remain available for review.
An uncertain outcome can be queried by the original deletion request's
identifier without resending it. Saved source bytes,
upload responses and deletion records remain available for review after the
provider's temporary input is removed. An upload without its saved response
stays unknown.

#### Bind external media

External host interfaces follow their actual upload and deletion contracts.
Pass a local file only when the available host interface explicitly accepts
one, selecting `transport: {"local_file": true}` in the external input choices;
the builder derives its carrier path and execution uses its saved bytes.
Otherwise use a documented input it supports. Bind the identifier returned
for this generation and its upload evidence in the image-input plan's
`external_request.reference_fields`, then record the actual deletion result
after capturing the output. A provider response and an arbitrary local image
do not establish which bytes were uploaded. A host that lacks a required
operation needs an explicitly available interface; do not assume one exists.

#### Retain source and carrier evidence

Production preparation preserves the original source images and the actual
prepared carriers in the run. The review draft exposes both, with their
source assignments and transformations, so later review can inspect the same
pixels after live files move. A prepared run checks its saved bytes and current
execution authority when it sends; a new preparation resolves its selected
source eligibility. Use the recorded
submission evidence to establish which prepared media reached the target.

For prompt-artifacts, SVG-bundle, or no-reference delivery, never claim that model-visible attachments were sent. An unsupported target or missing selected transport is an explicit failure rather than silent reference omission. Targets and their observed limits are resolved from actual model records rather than fixed service names in this procedure.

Run `python scripts/reference_delivery_smoke_test.py` and the existing reference runtime tests. They test mappings and transport contracts, not whether a generator actually follows them.
