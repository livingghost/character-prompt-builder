# External request inputs

Author the exact request for the selected host or provider. Keep its complete target evidence, native controls and actual media mappings together. Shared source authority and reference-use meaning follow [Image input](production-image-inputs.md).

## Contents

- [Edit the request and media choices](#edit-the-request-and-media-choices)
- [Exact target and provider schema](#exact-target-and-provider-schema)

## Select the external request and quantity

After selecting a catalog model and service, run `explain-inputs --field external`
with the current `--root` and `--choices`. When the selected offering has a
registered host mapping, this guide shows the derived request field paths,
provider operation, available schema and candidate quantity. Leave
`external.image_input.external_request` unfilled and author independent controls
at `external.request`. Its field guide shows the offering's acquired schema.
Select any actual references and their delivery evidence in the image input.
A request with no reference can leave `external.image_input` null.

An ordinary new generation with an unspecified quantity prepares three
candidates of the same depiction. The brief may commission one illustration or
scene. The candidate quantity determines how many versions of it are returned.
Leave the native count field absent when the commissioned quantity is open.
Use the guide's native count field to select an explicit total when available.
A saved manual mapping owns its expected count. Keep the retained count on
reopened work unless the actual assignment changes it. Enlargement uses its
own operation and selected source. The provider contract determines the
number of calls required for the chosen total. Review both before approval.

## Edit the request and media choices

Use `explain-inputs --field external` to recover the complete editable envelope
from its runtime owner. Follow its child actions for `external.image_input`,
`external.image_input.external_request`, references and native controls. The
request-mapping view links directly to the `model_identity` and acquired `schema`
contracts and shows which published fields the builder supplies.
`explain-inputs --field target.model` separately locates the selected model
kind's identity and evidence contract. These views read the current choices
without selecting an interface, interpreting source meaning or issuing authority.

Follow [Select the external request and quantity](#select-the-external-request-and-quantity)
for a registered mapping. For an unregistered interface, author the native
mapping using the procedure below.

For external image work, a draft selects its actual target at `choices.target`
and restores `external.image_input`, the native
`external.request` object or array, and the recorded `external.media_slots`.
The request holds independent provider controls. Each reference owns its
intended uses and delivery transport; add, remove or
reorder those rows in the image-input choice. The builder derives media fields
and attachment positions from the declared mapping, preserving unrelated text
and controls. With one homogeneous media-array mapping, a new reference can
omit its field position. Ambiguous mappings remain an explicit choice.

When the interface has no registered host mapping, for the first direct reference
in a newly authored request declare its native media
array explicitly in `external.request` and name the item path in
`transport.field`. Start a new empty array with `[]` and leave `media_slots`
empty; a `null` placeholder is a populated slot, not an empty array. Preserve
any enclosing operation records and independent controls required by the
acquired native schema. `explain-inputs --field external.request` and early
inspection locate a missing array and its reference mapping. The
`external.media_slots` child action explains how existing declared media leaves
may be rebuilt without claiming unrelated values.

An existing plan can also be selected as
`external: {"image_input": "inputs/selected-plan.json"}`. The builder
materializes the prompt from the single delivery source and the target, count
and media values from the plan's acquired field mappings. Its saved target is
retained unless `choices.target` selects another one. It writes the exact
request and image-input plan, measures evidence hashes, validates the input
and shows its substantive changes. A supplied hash remains a commitment to
the selected evidence. Input assembly invents no uploaded value, grant or
satisfied judgment. The media-slot record and repeated request values are
derived context rather than additional editing locations.
When the source plan binds a canonical prepared set, edit its ordered source
choices in `external.reference_delivery.choices`. Catalog selections derive the
canonical preparation target from `choices.target`. An unregistered external
interface can retain its independent preparation model at `target.reference_model`. The image-input rows then retain only each
reference ID and its actual transport evidence. The builder derives the full
reference scope and source bindings from the canonical choices.

When the selected host accepts local files, set a reference's editable
`transport` to `{"local_file": true}`. Add `field` when its native media
mapping is ambiguous or no prior mapping is declared. The builder derives the path from the selected source or
prepared carrier, including a shared board; it requires no invented upload
response. A provider upload instead uses `transport.value` and `evidence`.
These are distinct representations: provider values remain opaque even when
their spelling happens to be a local filename. Changing the transport form
does not change the reference's role, source authority or intended uses.

A changed carrier needs an upload of its current bytes. The reference view's
`transport_contract` comes from the editable transport owner, alongside the
published source schema. For each selected direct source,
`transport_action_groups` provides its pinned `payload_action`, exact
`response_file` and `record_action`. A canonical reference first uses the
returned `build-inputs` action to materialize its selected carrier; the resulting
input report supplies the same upload actions.

For a host that requires an uploaded media value, follow `payload_action` and
each returned `next_action` through the complete carrier. The
[external host bridge](production-external-execution.md#external-and-manually-executed-work)
uses the provider's actual upload interface. Save its unaltered response at
`response_file`, then run `record_action`. That script derives the returned
value, evidence locator, uploaded-file binding and source witness in the same
draft. It accepts an explicit response value pointer; otherwise it locates the
unique `mediaUUID` in the actual response. Every payload chunk and the final
record check the complete carrier digest. Keep source uses and native media
mapping at their authored owners; the upload record does not change them.
Prepare the same editable choices after recording the upload. The owner chooses
a new immutable output location and compares uploaded bytes with the current
carrier. These local actions perform no upload or generation themselves.
A saved result does not prove the provider retained the media indefinitely.

The [synthetic input assembly example](../../examples/input-assembly/README.md) contains complete commands, choice fields, and actual output.

## Exact target and provider schema

The derived public image-input `model` records the requested name, catalog status, canonical record when
present, selected target and saved lookup evidence. In editable choices,
`target.kind` selects catalog, acquired authored definition or external interface;
external model evidence retains its requested name, exact target and input contract.
Catalog status and repeated model identities are derived. A missing catalog record
is recorded explicitly and can proceed as an external trial. It is not a
catalog capability or a proven rendering result. `target.operation` comes
from the selected interface's wire contract, not the render execution mode.
A registered transport supplies it from the selected model operation; when
none is available, select the wire operation from actual external evidence.
The builder resolves `model.prompt_input` and returns `prompt_authoring` from
the selected model and acquired evidence. An unlisted interface can omit form
metadata; the builder records it as unresolved without inventing evidence or
requiring the author to classify the model. An evidenced tag workflow also
names its `prompt_dialect`. A known service/model offering supplies its catalog
contract even when an external selection omits that metadata or labels the
model missing. An external declaration cannot override its vocabulary or
text-surface constraints. The exact request fields, parser, channels, media and
parameters remain checked independently of prose/tag classification.

The builder saves one exact request JSON. `external_request` names its relative file and
field paths as arrays of keys and array indices. It declares `prompt_field`,
`model_field`, optional `operation_field`, optional `count_field`, expected
`count` and ordered `reference_fields`. A model with no prompt surface binds
`prompt_field: null`; task direction is retained for review and is not sent as
a prompt. Each reference field includes the
reference ID and native `field` path, plus one of two representations:

- `value` and `evidence` bind an opaque provider value and its actual upload evidence.
- `value` and `local_file: true` declare a local carrier path. Preparation verifies its bytes against the selected delivery carrier; this form has no upload evidence.

Every selected
reference is covered. Each declared media field shape is checked across all
array positions. For example, `images[*].uri` covers every such URI, including
inside nested arrays. A mixed content array may retain text-only entries.
References with identical prepared carrier hashes and media types can bind
the same media field when its value also matches. This includes different
sources assigned to regions of one prepared board. Their distinct logical
scopes, attachment number and board regions remain recorded. For direct
inputs without a prepared set, shared fields require identical source bytes.
Shared fields also require the same delivery representation.

For a prepared run, `workspace`, `draft-execution` and `execute` expose the same
host request. Explicit local-file fields receive absolute paths to the run's
saved carrier bytes. Original source edits, moves or deletion therefore do not
change what the host reads. The projection changes only those declared local
media fields. Prompt text, negative text, provider identifiers, URLs and
independent native controls retain their saved values. The original authored
request remains in the saved consumer as provenance. Any acquired native schema
also applies to the actual projected request, using its saved schema evidence.
An external URL or provider identifier retains the service's own availability
and content contract; a local filename-shaped value does not make it a local file.

For tag-based generation use the text-to-image request. The editable external
selection holds `image_input` for its request mapping, `request` for its native
controls and `source_files` for provenance. In the plan select `external_request`
with the text and control paths, including `negative_field` (null when absent)
and the interface's `prompt_syntax`. Select the settled ordinary prompt retrieval record
once at `target.vocabulary_record` using its Studio-relative path. The builder
derives the external `vocabulary_record` path, locator and content hash; it
reports conflicting explicit selections rather than replacing them. Search that exact
prompt and negative text with `prompt_retrieval.py --search-vocabulary` using
the catalog `--model`, or an acquired `--model-file` for an external target.
`prompt_syntax` declares a default grammar and either `control: null` for a
fixed grammar or a control's exact field path and native-value mapping. For
example, a synthetic interface can map `controls.text_mode: "weighted"` to
`compel`; the request field name itself has no grammar meaning. Use the grammar
selected by the actual request when searching its vocabulary.
When the catalog offering has an execution profile, the applied render intent's
mode determines its grammar. Preparation checks the external request's grammar
against that mode; a native operation name does not select a rendering mode.
Preparation repeats the dictionary search and checks the selected terms against
the actual request fields. Existing wording is preferred when it preserves the
intended meaning; a needed authored expression retains its comparison reason.
A vocabulary context mismatch names the changed comparison keys and their recorded
and current values in `context_differences`. Its `input_sources` locate the
current text: the selected delivery owns the positive prompt, and the declared
native negative field owns the negative prompt. A saved input check names its
captured request fields. Search the normalized model-facing texts and settle the current selection.
[Shared normalization](prompt-writing-guide.md#read-the-rendition-back-before-it-is-sent)
removes only terminal CR/LF characters; internal whitespace and line endings
remain exact.

No plot is required solely to use the external vocabulary record. A descriptive
target does not acquire a tag-search obligation from this binding.
The saved binding retains the inspection and the model constraints it used.
Reading that binding inspects its exact text again with the pinned grammar and
limits, rejects recorded problems, and requires the saved inspection to match.
It does not read a mutable model catalog to reinterpret a saved request.

Inspect the reference mapping before saving the final request:

```sh
python scripts/reference_delivery.py --image-input-plan STUDIO/inputs/image-input.json --studio STUDIO
```

This reads the authored plan and returns `bindings`. `--studio` resolves a
declared canonical prepared set and its source subject assignment. Original
supplied inputs need only the plan's structure at this step. Interpret the
source scopes, subject assignments and precedence into the final prompt using
the images the target receives. Keep request field paths and internal keys in
the binding record.

`check` and `prepare` verify the saved request's exact prompt, ordered media
mapping and source bytes. The agent completes the existing `rendition_review`
against that entire input, bound to `image_input.binding_sha256`. Apply the
[prepared-request readback](production-request-execution.md#execute-the-prepared-request) to its scoped
depiction, supplied context, actual reference use and production ownership,
including a text-only request's empty image set. A changed prompt, scope,
subject assignment, priority or image position requires that meaning review
again. Dispatcher review uses its compiled request and actual image order or
board regions, bound to the request hash.

For model identity carried in a parameter, `model_field` selects that exact
parameter. If the interface selects a model through an endpoint or tool, use
`model_field: null` with `model_identity` containing `kind` (`endpoint` or
`tool`), exact `value` and saved `evidence` (`path`, `sha256`, `locator`). Do not
add a model parameter the provider does not support. Evidence ties the selected
endpoint/tool to `model.target`; the later host-call record separately shows
which endpoint/tool was used. `operation_field` and `count_field` are null when
those parameters are absent. Record the expected output count explicitly.

For a host that exposes no backend model ID, the target identifies the actual
exposed interface. Keep the backend unknown in its evidence; a placeholder
such as "unspecified" is not a catalog model. Start new host work with
`--execution external`, omit the catalog `--model` selector, and author
`target.kind: "external"` at the returned choices owner. Use
`explain-inputs --field target.model` for its exact evidence fields and follow
that draft's reading action. A separately acquired authored model definition
uses `target.kind: "acquired"` and `model_file` for text work. These selections
preserve the distinction between known interface behavior and unknown model
properties; neither grants permission or proves image quality.

An optional `schema: {"path": "inputs/schema.json", "sha256": "...", "pointer": []}`
selects an acquired request schema. An empty pointer selects the whole document;
a nested pointer may select an encoded schema string inside a tool response.
Validation checks supported structural and numeric constraints, including
per-image byte size and dimensions from the actual prepared carrier bytes,
or from the original image bytes for direct inputs. A shared board is measured
as the one image bound to its request field. Unsupported
keywords remain in `schema_validation.unmeasured`. An unavailable schema yields
`bounded-probe` with `schema-unavailable`; an acquired schema yields
`target-schema`. Neither state establishes effective reference use or image
quality. Authority must cover the actual mode and exact-operation request.

When the model accepts a prompt, shared terminal-line-ending normalization applies to the delivery's model value; internal whitespace and line endings remain exact. A task
with applied `production-spec` or `render-intent` sources runs the common
Production Specification and render validators. The render expression must
appear in delivery, the declared model must agree, and subject assignments
must resolve against the specification's cast. Subject-assigned references
require that specification. State-aware specifications also require their
canonical prepared selection and existing state artifact graphs. External tasks
may name shared files as `generation: {"production_spec": "inputs/spec.json",
"state_graphs": "inputs/graphs.json"}` without dispatcher parameters, plot or
recording fields. `state_graphs` is a JSON array of the existing subject artifact
graphs; each is validated by the existing graph owner. Stateless scenes do not
require it. Subject continuity remains an authored generation declaration across
execution methods. Retain a selected `generation.continuity` mapping when
reopening dispatcher work for a host tool; it describes identity reuse and is
not a native request parameter. Missing continuity does not establish a
one-off subject. Native count, seed and other controls remain in the external
request, with their actual field mappings. External preparation does not require a catalog
rendering capability that has not been acquired; such limits remain explicit.

For a commissioned rendering or required rating, select the applied
`render-intent` or Production Specification. Preparation binds that source's
exact prompt expression, rating and any primary resolution instruction to the
request. For a model with a rating policy, keep ratings out of both text
fields and select `render_intent.rating`. The displayed request includes the
selected positive tag once. Continue or retarget from the
same editable source while its choices still apply.

A registered host-call adapter builds the complete provider task during
preparation from the selected wire operation and authored controls. It supplies
a fresh task identity and fixed transport envelope values, while keeping those
transport-owned fields separate from the acquired model-parameter schema.
Reopened authored controls discard the earlier task identity and fixed envelope
before preparation derives them again. Use the prepared arguments as shown and
retain the run identity to recover the same call.
