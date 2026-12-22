# Prompt-only core

Create, assess or revise prompt text without calling a generation service.
The requested result may be an assessment, plain text, text with negatives,
a reusable prompt package or a generation-ready package. Use
[Authoring work](authoring-work.md) to compose or amend the actual candidate
for all of these outputs. Studio handles requested saving and subsequent
execution; a conversational delivery uses the same candidate directly.

## Read for conversational authoring

Acquire the exact request, sources and baseline through
[Authoring work](authoring-work.md#author-in-conversation). Use `turn` for
conversational text, including any known target and service at acquisition.
For direct changes to specified spans of an existing prompt, add
`--condition literal-amendment` to the amendment's rendition read.
Select the stage whose decisions the current request needs.

| Stage | Current decision |
| --- | --- |
| `definition` | Create or materially revise the character definition, retaining what the supplied sources already establish. |
| `depiction` | Develop consequential open choices of event, relationship, view, treatment or source integration. |
| `rendition` | Express, translate, revise wording or assess a sufficiently directed picture in its actual input and target. |

Read the selected stage's complete originals from the current work:

```bash
python scripts/execution_routes.py read prompt-only --work RUNTIME/work.json   --stage rendition --reading-ledger RUNTIME/reads.jsonl   --fresh-context --all --view text --page-bytes auto
```

`--work` derives the operation, source formats, selected images, target and
result count from the candidate. Set the actual `--stage`; add relevant
specialist `--feature` selections and `--condition` facts such as state,
action-slice, target-change, semantic-edit or comparison-baseline when they
apply. The same active-pack selectors used at activation apply here. A selected
model activates its complete input contract and applicable writing guidance.

A new composition can begin at rendition when the request and sources already
direct the picture. A scoped amendment starts from its actual baseline and
reads the stage needed by that change. A consequential view change can need
depiction; a changed character identity can need definition. Continue the same
candidate when another stage's decisions arise, retaining settled work.

Follow each returned body and continuation through the completed reading.
When `--work` offers `after_reading`, finish the current decisions and edits
first. If the suggested stage applies, run its `argv` in this context.
It reads the updated work with the same reading ID and page budget.
Reuse complete unchanged sections within the same live context. A branch,
text revision or numeric variation alone needs no repeat read. For changed
scope use `--reading-context ID` with the current work so the reader supplies
only missing originals. If the display has a known capacity, set
`--page-bytes auto --host-page-bytes N` and use the returned continuation
to avoid copying pages into files and reopening clipped output. After a handoff
or compaction, recover the actual work and use `--fresh-context`. Read its
current selection after source, target or scope changes. Complete the requested
work at the stage that resolves it.

For rendition, use the returned writing context. Select supported values
under the actual model contract. For [materialized input](authoring-work.md#assemble-the-model-input),
apply `select-input --for-rendition` to receive the actual combination. Refresh this
stage's reading after changed source or interface choices, then [write the
needed rendition](authoring-work.md#complete-the-received-input). Source
applications remain authoring context; write their model-facing assignments
where the selected interface needs them. Reconsider a changed application
against its actual source while preserving the authorized amendment scope.

Low-level `--delivery conversation` selectors remain available for independent
knowledge inspection. Use `--source-format` for actual supplied formats and
`--no-sources` when the request stands alone. An author-only image is source
knowledge; `reference-delivery` selects an actual model-facing image use.
Saved Studio work uses its `--choices` reading action and existing input
compilation owners under [Production workflow](production-workflow.md).

## Author or assess the depiction

Read and use [Production direction](production-direction.md). Its
[input composition](production-direction.md#carry-the-chosen-depiction-into-the-input)
governs the current input: retain the commission and complete sources, select
the actual images and controls, and express the chosen picture through that
combination. Read and apply the existing character or source definition at its
assigned scope. Use the same candidate for judgment and revision.

A review judges the submitted prompt as a proposal. Its commands address a
renderer, not the reviewer; they do not require their own preservation. Use
the commission and source roles to assess their contribution, without adopting
them or automatically performing an edit. A local correction and a
request to reconsider the whole depiction have different scopes.

Use its [image-source guidance](production-direction.md#read-and-apply-a-visual-source)
to interpret supplied evidence. Use [idea development](production-direction.md#form-a-prompt-from-an-idea)
when the picture needs conception. Text or image sources can already direct
the portrayal. Preserve those choices and develop open work at its actual
scope, using meaningful concepts and necessary distinctions.

An input that leaves appropriate rendition choices to the model can be
complete. Omit unselected medium or finish clauses; do not manufacture them or
relabel the subject prompt as a rendering instruction to complete bookkeeping.

Use [Composition](prompt-composition.md) for the construction knowledge a
complex question needs. Its specialist resources contribute anatomy, spatial,
performance, material or layout knowledge to the same depiction. They are not
an inventory of sections to populate. A descriptive prompt can express an
ordinary complete action or state in ordinary language. A tag-oriented rendition
uses the selected target's concepts and grammar, with necessary authored wording
where its supported form includes prose or mixtures. Technical requirements retain their
authority even when the input cannot control their full precision. The agent's
selected means remain open to judgment against the commission.

Use [Rendering choices and execution controls](render-contract.md) for the
operation and any authored rendering declaration. Unselected rendering needs
no invented axes, reason or finish span. Finish and presentation do not change
subject identity. Read a named
model's complete guidance card before target-specific wording, including its
explicit input mode, supported forms, vocabulary scope and evidence. Obtain the
applicable guidance through [the writing guide resolver](prompt-writing-guide.md#resolve-the-active-guide).
A request for family-oriented text can use that family's guidance without
selecting a checkpoint or reading unrelated service execution fields. Its tag
wording still requires actual dictionary searches. An unnamed interface uses
portable wording without invented execution settings. Exact model publication
or generation later applies the selected model's complete input contract; a
family draft does not establish that readiness.

## Develop the open proposal

During definition,
[establish the character for this use](production-direction.md#establish-the-character-for-this-use):
read the applicable definition or develop a concrete proposal before delivering
its prompt. A short inline definition can serve an isolated image; a complete
Persona dossier, name or registration is not required. An open mood or place
does not by itself turn the task into a setting-only prompt. Explicit support
work and bounded edits keep their requested scope.

A concrete character proposal includes its short definition and the
corresponding wording for the details being developed. Follow
[definition wording](prompt-vocabulary.md#define-a-character-with-usable-wording)
to make that association readable without requiring tag knowledge. The prompt
alone is not its definition-to-wording record. For an explicitly prompt-only
output format, keep the association in the existing authoring source instead
of adding extra delivery text.

[Choose an open depiction](production-direction.md#choose-an-open-depiction)
when the picture is first developed. Carry the chosen relationship into
[construction](production-direction.md#form-a-prompt-from-an-idea). Use [discovery](sparse-discovery.md#conceive-the-open-picture)
while relevant design choices remain open. Retain what the request asks to
develop, its subject roles and any stated use. Understanding a topic does not
settle those choices; adding a scene or theme is not required. Read
[Creative core](../creative-core.md) and
[Visual construction](../finishing-layers-specification.md) for open picture
design, before selecting a technique or querying an already preferred look.
Use the relationships relevant to the request; the user need not supply craft
terminology. Consult an exact
selected model's evidence while choosing model-dependent means. The author
constructs, compares with the original request and revises the actual input.
Retain the request, source roles, candidate and useful comparisons through
Authoring work. Present only the requested deliverable. Already directed
pictures and bounded edits proceed at their requested scope.

## Knowledge and sources

Investigate a construction or wording question when it is unresolved. Use
[Discovery](sparse-discovery.md) for expressive possibilities and focused
catalog, source or vocabulary inspection for a known need. Use the source
that can answer the question; neither both lookup systems nor a query for each
visual attribute is mandatory. Inspect complete selected records and use their
meaning at its assigned scope. A supplied design or understood situation can
already resolve the work. Role similarity never replaces explicit species;
a broad species request does not authorize an arbitrary subspecies.

This construction judgment is separate from a tag-based model's mandatory
wording search. When authoring or materially changing a character definition,
use [Define a character with usable wording](prompt-vocabulary.md#define-a-character-with-usable-wording)
to investigate relevant dictionary meanings and retain selected keywords and
necessary authored phrases with the definition. This is part of defining the
character, including for a descriptive prompt or before selecting a model.
It does not require the user to name terms or complete a vocabulary form.

For a tag-based model's rendition, use
[Vocabulary](prompt-vocabulary.md#select-wording-for-a-tag-based-model) even
when the depicted activity and intended terms are already understood.
Use the definition's researched wording and its actual meaning as source
material; a descriptive rendition needs no invented model-specific tag lookup.

Interpret source images through [source construction](prompt-composition.md#construction-order).
Distinguish authoring-only material from media delivered to the model and from
material serving both roles. A whole-design assignment preserves correlated
form, proportion, construction and treatment through the selected view; it
does not require copying the source's pose or exposing every surface. Express
a necessary authoring-only contribution in text. Assign delivered references
by their actual order and selected properties. Do not infer unobserved design
as if it were visible evidence.

When visual evidence can materially answer the current question, inspect its
complete assets and source images before adopting a contribution. Use already supplied media according to its selected contribution. When
the requested result includes reusable reference files, deliver them through
[Prompt Artifact Reference Runtime](reference-prompt-artifacts.md). A path or
hash is not delivery. Executable transport follows generation preparation.

## Rendition and delivery

Complete the selected depiction through its actual text, images and native
controls. Execute [input construction](authoring-work.md#assemble-the-model-input)
and [continue the received input](authoring-work.md#complete-the-received-input).
The received input exposes the selected images and scoped applications, native
fields, author-only sources and current wording. Decide which information those
images and fields already carry and what assignments or scene information need
text. Compose or amend at the scope of the current operation, revising provisional
wording in composition and preserving baseline choices outside the authorized
change in an amendment. Keep explicitly required wording. An input-only amendment retains the complete
prompt. Consequential new design choices use their definition or depiction
stage, then return to this same input.

Scoped source applications bind their selected contribution to the actual image.
Authored reference wording remains in the one editable prompt; its stable markers
resolve against those bindings and attachment order. Grammar checks, exports
and request fields consume the same resolved text. With portable text as the
only usable carrier, express the needed source meaning there in full.

Apply the [Prompt Writing Guide](prompt-writing-guide.md) to the selected
target's input. A tag rendition uses supported terms and any authored phrases
needed to retain the meaning; the target evidence decides available syntax.
The actual commission and selected picture supply the content of that rendition.

Preserve the situation, action, relationships, qualities, degree and exact
target requirements, including required absences at their actual scope. Resolve
source authority in source applications and communicate selected contributions
through their chosen carriers. Choose the
closest supported realization when the requested input form cannot express
every distinction, and name the consequential remaining limits. Supply context
only through a form the actual renderer can use. The agent's broader context
explains its decisions without automatically belonging in the prompt. The
`negative-policy` resource owns negative sources and target syntax.

Carry the relevant character definition and its selected expression into that
input. Reuse suitable researched terms while retaining the authored wording
needed for the individual design. A keyword list beside the definition is
available material, not a requirement to paste every term into every prompt.
A character ID or an unexplained emotion label supplies no missing visible
definition to the renderer.

Judge the completed input through
[Review the complete input](production-direction.md#review-the-complete-input). Agreement
with agent-authored instructions alone does not establish that those
instructions serve the request. Complete the assessment or rendition when the
requested question or depiction is sufficiently resolved. Deliver the requested
prompt, supported negative channel and separate execution settings; omit empty
placeholders. Include reusable reference artifacts when that file or package
delivery is requested. A conversational request-field template is derived by `authoring_work.py input`
from the actual candidate, selected target schema, controls and image sources.
It can identify reference slots before provider media identifiers exist. Report the actual unresolved bindings. A
verified executable request uses generation preparation. Completion of the
requested text, verified transport and observed image performance are separate
results.
An unbound provider or untested model response can leave a researched rendition
provisional without preventing delivery of the authorized text. For an external
handoff, select a documented text interface and encoding path when the request
needs concrete weighting, negative channels or long-prompt behavior. Keep that
choice and its source with the authoring context; it establishes the proposed
input contract, not installation, provider availability or observed performance.
Explain the specific unresolved dependency, rather than promising control or
requiring an unrequested generation. Textual review supplies no observation of
an ungenerated image, and another engine's illustration supplies no
target-checkpoint result.

A structured plan is useful when declared counts, connections, assignments or
numeric camera bounds need a record. Its validator checks those declarations,
not whether they are the right depiction. The author owns that judgment.

## Saved prompt artifacts

For saved editable text, use `production_workflow.py draft-inputs` with the
current authoring operation and request. Continue the candidate in its directly
editable files. For a task with authored execution, save it with `save --choices FILE`; `--draft` retains unfinished
text and unresolved choices. A finished
model-targeted prompt still requires its real vocabulary search and grammar
contract. [Authored storage](production-authored-storage.md) owns exact revision,
delivery and requested-review completion.
For a plain prompt file without a Production run, use the completed
[Authoring work export](authoring-work.md#inspect-and-export-recorded-content). It keeps the
candidate's selected target and documents under their existing content owners.

Create `reference-use-plan.json` only for selected references,
`surface-lighting-plan.json` when transfer needs an explicit contract, and
`prepared-reference-set.json` only for a target-specific or generation-ready
package. Do not create empty reference artifacts.

### Specialized prompt artifact export

The prompt package exporter reads the actual candidate from
[Authoring work](authoring-work.md):

```bash
python scripts/build_prompt_artifacts.py --work work.json --out-dir prompt-artifacts
```

The candidate's `content` owns `prompt` and, when used, `negative`, `model` or
`model_record`, `weighting`, `documents` and `retrieval_unavailable`. Select a
catalog model in `model`, or an acquired external input declaration in
`model_record`. These are mutually exclusive. The acquired declaration supplies
its actual identity and known input contract. An evidenced tag workflow also
names its `prompt_dialect`. That declaration supplies target knowledge; execution
requires the target's actual offering and transport contract.

Keep the applicable text parser in `weighting`: `literal`, `sdEmbeds` or `compel`.
A portable candidate can leave its target unselected. Its package reports
`target: null` and `input_validation.state: unverified-draft`; an actual selected
target applies its own input requirements. Unknown form classification remains
reported while evidenced interface constraints are checked.

Place selected actual JSON documents under `content.documents`:

- `retrieval_record` for settled construction or vocabulary investigation;
- `plot` for a selected prompt plot;
- `semantic_plan` for explicit counts, connections, action assignments or numeric camera bounds;
- `reference_use_plan` for selected reference uses;
- `surface_lighting_plan` when transfer needs its explicit contract;
- `prepared_reference_set` for prepared model-facing references.

The exporter retains `authoring-work.json`, derives `authoring-report.json`
from that work and publishes its exact prompt and selected negative. It derives
the selected document files and checks them against the same candidate.
A selected semantic plan is checked before publication. Use
`python scripts/validate_prompt_semantics.py plan.json` to inspect that plan on
its own; `--template` and `--help` describe its structure. Add
`--require-semantic-plan` to the exporter when this particular output requires
that artifact. Ordinary complete actions can be expressed directly in the
prompt, with structural detail added when the work needs it.

Use the actual pack runtime through `--state-file`, `--cache-dir` and
`--managed-root` together, with repeatable `--pack-root` for additional roots.
The exporter and its referenced preparation use the same locked environment
as the authoring work. A requested replacement output uses `--overwrite`.

### Target readiness and a selected plot

Both model-bound prompt-only publication and generation-ready packaging apply
the selected input contract. A tag-based target requires the
[actual dictionary search and resolved wording choices](prompt-vocabulary.md#select-wording-for-a-tag-based-model),
bound to the exact positive and negative text, parser and current resources.
The exporter derives those requirements from the selected target. A required
investigation must be resolved before preparation.

A prompt-only draft can leave `content.documents.plot` unselected, or contain
a valid unapproved plot for review. Generation-ready packaging requires an
explicit target and approval of any selected plot. A plot separates story beats
(`visible` or `context`) from frame statements (`shows`, `placement`,
`composition`, `must_preserve`, `free`). Use the statement kinds needed to express
the chosen frame; each visible beat retains its realization link. A context beat
can support a frame statement while remaining context. Its link records the
basis for a choice rather than turning background knowledge into a depicted
claim. `free` records open choices in the authoring context.

Validate a selected plot with `python scripts/prompt_plot.py plot.json`. Actual
approval records `by`, an RFC3339 UTC `at`, and `content_sha256` of the plot
without its approval; `--content-sha256` prints that hash. Changed approved
meaning requires its owner's renewed decision. Optional upstream `source`
remains part of the approved content. Apply target limitations within that
same authority.

Saved text uses route `prompt-only`; a prompt with selected references uses
`reference-artifacts`. Conversational delivery can use the actual candidate
directly. Generation and canonical adoption retain their own authority.

### Record actual investigations

Keep the actual selected investigation in
`content.documents.retrieval_record`. Source-sufficient construction can leave
it unselected when no vocabulary work is required. Initialize a needed record
with `python scripts/prompt_retrieval.py lookups.json --init`. Catalog or
vocabulary operations with `--record lookups.json --element NAME` record their
actual evidence; vocabulary `--queries` names each question separately.
Inspecting a known record directly uses that real inspection.

Resolve each investigated question with
`python scripts/prompt_retrieval.py lookups.json --element NAME --adopted ID`
(repeat `--adopted` for each inspected record used),
`--composed TEXT --reason TEXT` for an authored resolution, or
`--unused REASON` when the investigation contributes no selected instruction.
When several questions have already been considered, record their separate
authored decisions in one operation. The array below assumes each named question
was actually investigated and `low angle` was inspected for `camera`:

```bash
python scripts/prompt_retrieval.py lookups.json --marks-json '[
  {"element":"camera", "adopted":["low angle"]},
  {"element":"lighting", "composed":"soft light", "reason":"Use this light for the chosen scene."},
  {"element":"palette", "unused":"The chosen scene does not use this investigation."}
]'
```

Alternatively use `--marks-file FILE` with a UTF-8 JSON array of the same
objects. Each element appears once; use either `adopted` (an array of inspected
IDs), `composed` with `reason`, or `unused` with its reason. No decision is
inferred. The command validates every decision before one atomic update. Invalid
input leaves the record unchanged; its diagnostic identifies the array index and
question when available. Single and grouped calls return the marked outcomes as an array,
plus any remaining unresolved work. The choices can still be entered singly.

Composed wording can use inspected knowledge. A tag rendition still requires
its searched vocabulary selection. Another lookup reopens that question, so
conclude its outcome after its investigations. A failed necessary investigation
stays unresolved. When needed retrieval cannot run, record the specific reason
in `content.retrieval_unavailable`; required unresolved work blocks preparation.

Use the same model-bound vocabulary command for every target. It performs the
required search and returns candidates, or reports that no vocabulary work is
required. Complete returned wording selections in that record. Derive the
current input and use its resolved prompt and negative files for settlement;
those files carry the exact text after source bindings resolve. Bind the
completed record to that text, selected model and approved plot:

```bash
python scripts/authoring_work.py input work.json --out-dir RUNTIME/input
python scripts/prompt_retrieval.py lookups.json --settle --model MODEL_ID \
  --prompt-file RUNTIME/input/resolved-prompt.txt --weighting literal --out retrieval-settled.json
```

Use the actual parser. Supply the derived negative with `--negative-file FILE`
and a selected extracted plot with `--plot-file FILE`. An acquired external
target uses `--model-file MODEL_JSON` containing the work's actual `model_record`.
Use `authoring_work.py extract` with `/documents/plot` or `/model_record`
for those selected structured intermediate inputs.
Store the settled result under `content.documents.retrieval_record` at its
existing owner. Settlement binds the concluded investigation to its exact text
and target; the author assesses the meaning and contribution.

Portable work can settle its actual construction record without a model
selector. Selecting a target later applies its own vocabulary and grammar
requirements before target-specific publication or generation. A change to the
candidate's text needs a current selection bound to those changed bytes.

Publish the generation-ready package from that same work:

```bash
python scripts/build_prompt_artifacts.py --work work.json \
  --prepare-for-generation --out-dir prompt-artifacts
```

For model-bound prompt-only delivery, leave `--prepare-for-generation` unselected;
tag lookup remains required. The manifest records the input contract, grammar,
source and vocabulary-check status. An acquired model declaration is published
as `model-input.json`. Submission and canonical adoption follow their own
operations.

Regression checks: `python scripts/prompt_artifact_smoke_test.py` and
`python scripts/prompt_plot_smoke_test.py`.

## Retrieved wording checks

Check the intended sense of compact terms before adapting them to a tag interface.
For example, `muzzle` may name restraint gear or a snout, and `back` may name a
body region or a camera view. Read them with their subjects and modifiers.
Vocabulary membership supplies wording evidence; it does not choose the meaning.

## Optional structural detail

The plan `validate_prompt_semantics.py --template` prints uses an empty `structure_plan`, not a human limb inventory. Fill it from the actual proposal when topology matters. Read [Declared Structures Runtime](declared-structures.md) for counts, local scope and detailed geometry. A short draft need not acquire irrelevant structural artifacts.


## Artifact evidence and completion

Saving, delivery and requested review use [Authored storage](production-authored-storage.md). Preparing or executing a later image request is a separate operation. A search hit, completed prompt or received image establishes its own result; it does not establish canonical adoption.
