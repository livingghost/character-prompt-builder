# Production input variants

Change an existing prepared input through its declared owner. Preserve independent criteria, unchanged evidence and the earlier execution records. Read this contract when selecting a variant, intentional repeat or another target.

## Input variants and intentional repeats

Start a wording revision by opening the selected run's prompt in a new editable file. The draft shows the source text, its exact bound rendering phrase, the reference image files in attachment order, their markers and wording options, the retained text of applied briefs, the source applications and independent criteria. Read the writing instructions displayed beside the prompt. The reading action shows the remaining originals, including the active writing guide and selected model card, in one invocation. Its reason gives the remaining source size. When all material fits in the opening delivery, use its issued reading directly. Set a page or host byte limit for bounded display. Supply the reason when you open the prompt. After reading, edit the file and run the returned `preview_action`. It carries the draft file, the completed reading and the same pack selections. The result shows the complete request in `request_preview`. Add `--prepare` when you want to register a new run. The compiler checks the actual changed input. A different source, target or control can require additional knowledge through its own workflow.

```bash
python scripts/production_workflow.py variant --root STUDIO --from RUN --draft-prompt work/revisions/portrait.txt --reason "Use the approved corridor composition." --fresh-context
```

For an external generation run, `--draft-prompt` opens a registered amendment under the Studio work directory. It returns the editable prompt, `choices_file`, and the ordinary input inspection and `check --choices` actions. Complete the current reading and edit the selected prompt in place. Use `prepare --choices` when the checked request is ready. The source run retains its original bytes; this new draft remains separately recoverable.

First [work out the resulting picture](authoring-work.md#write-the-revised-image).
When one passage covers the change and its visible consequences, select the
exact old passage in the saved prompt and supply its replacement and reason.

```bash
python scripts/production_workflow.py variant --root STUDIO --from RUN --replace-text "a yellow scarf" "a blue scarf" --reason "Use the approved costume color."
```

When the complete revised prompt is in a text editor, save it as UTF-8 and pass that file directly.

```bash
python scripts/production_workflow.py variant --root STUDIO --from RUN --prompt-file revised-prompt.txt --reason "Use the approved corridor composition." --reading-key KEY
```

`--prompt-file -` reads the prompt from standard input. The text keeps its line endings and quotes. An optional UTF-8 byte order mark identifies the encoding. The complete text follows the same amendment and reference checks as the `prompt` field of a changes file.

The literal edit example changes one unique passage. The command reads the original
delivery from the selected run and checks the resulting complete prompt,
including its source uses, criteria, rendering constraints and any selected
retrieval record. For a single verified passage change, the reader selects the complete model
card, wording guidance, applicable source contracts and request inspection
sections. It verifies the baseline, the exact substitution and the other
structured owners before narrowing procedural reading. Additional changes
use the ordinary amendment scope. If those owners also need revision, use a changes file or
reopen the editable draft. For another generation of the same prompt, use
`repeat`. Both summaries display the complete request preview and the selected model, service and controls.
The full report retains field-by-field changes and validation details. To register a run from a changes file or repeat, include `--prepare`.

```text
python scripts/production_workflow.py variant --root STUDIO --from RUN --changes-file changes.json --prepare
python scripts/production_workflow.py variant --root STUDIO --from RUN --changes-file - --candidate CANDIDATE --prepare
python scripts/production_workflow.py repeat --root STUDIO --from RUN --prepare
```

A reading gap returns a reading action for this amendment. Display the remaining originals. When using an explicit output limit, finish its pages. Rerun the same variant with
`--reading-key KEY`. The compiler checks that reading against the resulting
task, target and current sources. In the same live model context, pass its
`--reading-context ID` to reuse sections already delivered there. Choose
`--page-bytes auto --host-page-bytes N` when the host has a known output
capacity. Start a new context after a handoff or compaction. Subsequent variants can use an
applicable reading from their prepared parent.

Both commands use the source run's work task by default. To prepare the
result for a different open task, select it explicitly with `--task-id ID`.
The new task supplies its own authority. Task-specific source allowances
still have to cover the destination. To select another prepared pack runtime,
supply `--state-file`, `--cache-dir` and `--managed-root` together, with any
needed `--pack-root` options. The same target and request checks apply.

`variant` starts from a prepared input; it needs no captured candidate or completed trial.
`--changes-file -` reads the changes from standard input.
A change made after looking at an image names each candidate it answers with `--candidate`.
The new run records those candidates and their latest reviews as `parent.basis`.
Without `--prepare`, the result is a check with `run: null`. Its summary
links to a complete report under `work/reports/`. Use `--view full` to
print that report directly. A reading repair also retains the selected scope.

The changes file follows `schemas/authoring/production-changes.schema.json`:

```json
{"changes": {"parameter:steps": 22}, "reason": "Compare one declared parameter under the same fixed inputs."}
```

`variant` applies these declared changes through the common
[Authoring work](authoring-work.md) `amend` operation. The exact UTF-8 contents of
the changes file or standard input become the current request. The parent's
captured task, delivered text and documents form the actual baseline. The source
catalog retains the earlier request and acquired source records for comparison.
`task.work_basis` selects the resulting
basis for completion and publication.

Each key of `changes` is a field the execution plan's `mutable_fields` declares; none is an internal JSON pointer.
Editable model controls are package parameters and explicit dispatch seed or count choices.
The transport owns `dispatch-generated` values, so these are absent from `mutable_fields` even when the request requires them.
A nested parameter such as `parameter:settings.guidance` takes nested JSON, not a literal dotted key.
Each declaration has these keys:

| Key | Value |
|---|---|
| `description` | What the field changes. |
| `schema` | The JSON Schema of an accepted value, inline or a reference to its owning schema. Model controls carry the execution profile's allowed values. |
| `required` | Whether the compiled request needs a value. |
| `nullable` | Whether `null` is accepted, which removes that input. |
| `value_form` | `inline` for a JSON value, or `studio-file` for `{"path": "studio-relative-file.json"}`. |
| `document_type` | For a studio file, the document it must hold, such as `prepared-reference-set` or `production-spec`; null for an inline value. |
| `checks` | The compiler checks that run again; they match `phase` in the report's `checks`. |
| `rebuild` | The artifacts built again: `package`, `request` or both. |
| `protected_criteria` | `unchanged` for seed and count, `redefine` for direction and criteria, `recheck` otherwise. |

Task-owned fields reference their property in
`schemas/authoring/production-task.schema.json`. Validation resolves that
property within the complete owning schema, including nested references such
as identity bindings in `criteria` and `source-materials`. The variant uses
the current installation's task contract, as its subsequent compilation does.
An earlier run's execution plan remains a record of its preparation; its
exported task-field schemas do not replace that current authoring contract.
Model controls retain the source plan's selected profile constraints.

Every field problem is collected before the variant stops, and no formal run is created.
`CHANGES_TYPE_INVALID` reports the applicable schema in `expected`, with
references relative to `schemas/`, and the nested location of the invalid value.
[Diagnostic codes](production-diagnostics.md#diagnostic-codes) lists the variation codes.
`references: null` removes the selected reference set and reruns the required contracts.
Replacing a named document also updates the task source role that points at it.
The current source selections are acquired and projected through the same
application owner as editable choices. JSON pointers, subject bindings and
requirement selections retain their exact relationships. Replacing a source
updates its current application and keeps the previous acquisition as catalog
evidence. A Production Specification identity edit updates its task-owned
definition application; independently selected definitions keep their source
scope. Applicable criteria and source allowances are checked against the
resulting task.

The child compiles its current selected dependency graph. Unchanged inputs come
from the parent's captured revision, including nested source material and
prepared reference bytes. A changed file, deleted original or moved original
does not require restoration before a variant or repeat. An explicit
replacement selects current inputs through that field's owner; it does not
silently draw other retained inputs from edited originals.
For URL-import transports, `upload-sources` selects the same `[{"file": "studio-relative-carrier.png", "url": "https://assets.example.org/carrier.png"}]` contract as `task.upload_sources`. Select the actual hosted carrier file; the compiler derives its hash and current media position.

A prompt edit is checked again against retrieval and render intent.
Supply an explicitly reassessed `retrieval-record` when the original record does not apply to the new wording.
The runtime invents no lookup or approval evidence.
Unchanged evidence stays reusable. New reference selection still checks current
source eligibility, and current pack choices apply to the new compilation.
A variant or repeat compiles against the current installation and packs and fixes its own runtime from what it used.
It keeps the model and service of its parent; `retarget` selects another.
Where the installation or the packs differ from what the parent pinned, the result lists each difference in `runtime_warnings` as a warning.
Compare the new request with the parent's before approving it.
A pack that no longer holds the model or the service stops the compilation, as it stops any preparation.

The derived task, `work-basis.json`, current selected source bytes and replaced inputs are published with the new run under `production/runs/RUN/inputs/`.
They are recorded as `task-source` dependencies, and nothing is written under `production/inputs/`.
A failed `--prepare` keeps its staging, with `failure.json` and `inputs/`, for `staging-cleanup`.
A synthetic parameter variant from standard input reports this derivation (trimmed):

```json
{"derivation": {"run": "01a10323-be7f-...", "kind": "variant", "reason": "Compare one declared parameter.",
  "changes": [{"field": "parameter:steps", "before": 20, "after": 22}], "basis": []}}
```

Its new run holds `inputs/parameters.json`, `inputs/requested-changes.json`,
`inputs/task.json` and `inputs/work-basis.json`, together with the selected source
files named by that task. The basis retains the exact current request, original
acquisitions and current applications.

`repeat` creates another run for the same input and semantic request, with its own future execution claim.
It supports exact prepared dispatcher requests and external image requests,
including acquired native interfaces without a catalog model. External repeats
compare every native input except management fields explicitly owned by a
registered host adapter. That adapter supplies a fresh submission identity,
such as an adapter-owned `taskUUID`; recovery then names this new call. All prompt,
model, media, quantity and provider controls retain their saved meaning.
It retains the same authoring basis and current request.
The repeat retains the saved editable source bytes, including the choices and
assembly files used in the original preparation. The compiler verifies the original authoring reading against the issuance
stored with that run. An identical-input retry reuses that decision across
editorial guide changes. The current model, offering, controls, reference
inputs and semantic request still pass their preparation checks. An amendment
reads the current guidance for the change.
An explicit destination changes work ownership; the repeat still compares
the complete authored input under that ownership and the semantic request.
It compares the authored input, the task with its sources and references, before registration and publishes nothing on a mismatch.
The installation and the packs are not part of that comparison; each run pins its own.
It never borrows its parent's exact execution decisions; `resume` instead recovers the parent's execution.
Neither variants nor repeats change a candidate's disposition, select a result or adopt identity.
The [complete synthetic example](../../examples/generation/README.md) shows preparation, variants and repeats.

### Continue one saved trial

Use `iterate` to carry one saved-input trial through preparation, current
authority, execution and actual result capture. Choose a new directory under
`work/` for each intended generation. Reusing that directory resumes its same
reserved run, answer files and execution claim, including after interruption.

```bash
python scripts/production_workflow.py iterate --root STUDIO --from RUN --out-dir work/retry-2
python scripts/production_workflow.py iterate --root STUDIO --from RUN --out-dir work/color-2 --replace-text "a yellow scarf" "a blue scarf" --reason "Use the approved costume color."
python scripts/production_workflow.py iterate --root STUDIO --from RUN --out-dir work/composition-2 --choices work/revised/choices.json
```

The first command repeats the saved input. A literal change selects one unique
passage from the saved delivery and opens its ordinary registered amendment;
all original source bytes and independent criteria remain available. `--choices`
selects a draft reopened from the same source run for richer input changes.
After the first call, follow `next_action` without repeating the selectors.
The directory retains them, including any explicit pack runtime. Changing the
selected runtime explicitly uses that selection for subsequent preparation;
a prepared run retains its fixed execution runtime. Partitioned candidate
quantities use the production plan; one iteration publishes one request.

| Returned state | Continue at this owner |
|---|---|
| `inputs-required` | Follow the reading action and resolve the current editable fields. The input report points to the existing inspection and repair owners. |
| `authority-required` | Fill `answer_file` from the actual instruction already supplied for this task. Its initial authority declaration remains unanswered until then. |
| `execution-decision-required` | Read the exact request through `input_action`, assess its rendition and stop conditions, and fill `answer_file`. `form_guidance` lists accepted conclusions and evidence formats. |
| `host-call-required` | Invoke the returned exact `host_request` once through the selected external host tool, saving its real response and media. |
| `host-result-required` | Recover the same host call and fill the returned result answer. No new host invocation is requested. |
| `execution-status` | Inspect the dispatcher result, including actual failure, unknown outcome or completion, and continue recovery of that same claim. |
| `result-received` | Check `execution_completed`, `output_counts` and `acquisition_failures`. Recover missing files from this same provider call and continue the same iteration; partial reception does not request another generation. Review complete retained candidates through the ordinary review, selection and adoption owners. |

Current authority can cover the new trial. Where grants are missing, the
execution answer records the actual evidence and actor/mode once; the existing
authority owner derives only the missing grants before the separate exact
request judgments are recorded. No earlier execution judgment or stop
assessment is filled automatically. One answered form can therefore complete
these mechanical steps without manually editing authorization bindings or
hashes. A changed authority boundary preserves the old answer and opens a new
unanswered file for the current terms.

Applicable current reading remains reusable. After a handoff or compaction,
use `--fresh-context`; changed inputs return their existing fresh reading
action before preparation, and subsequent actions carry its `--reading-context`
ID. Exact repeats retain their original authoring reading decision. Current
input, media, request, rendition and authority checks still apply to both.

The Python command hands external work to the host and receives its evidence;
the host performs the actual provider call. The first claim returns the exact
request once. Subsequent calls with the same directory recover the existing
claim. Save the real response in the Studio and fill the returned result file,
for example:

```json
{
  "response_file": "work/color-2/provider-response.json",
  "artifacts": ["work/color-2/result.png"],
  "image_pointers": [],
  "final": true,
  "reason": "The provider response identifies this call as complete."
}
```

Use actual response fields and output files, not this illustrative content.
`image_pointers` may select base64 strings or image data URLs in the actual
response through the existing `receive-external` contract. Download remote
image URLs and select their saved Studio files in `artifacts`. A separately saved result description of
this same shape can be selected with `--receipt-file FILE` after the host
handoff. The received file is validated and captured by that owner; result
capture does not imply review or acceptance. Repeating a completed continuation
returns its saved result without creating another generation. An uncertain
provider outcome remains a recovery task for the same call.
## Change the target explicitly

After reopening choices, `next_actions` selects `retarget` when the target differs
from the source run's exact request in the same production series, including an
explicitly reopened work task.
Fill its reason with the actual reason for the change. The status view reads the
current editable target again, so reverting that selection restores the ordinary
prepare action. It never invents a change reason or discards unchanged criteria.
Target identity compares execution kind, model, service and the actual wire
operation. A workflow route selects its own applicable contracts; changing
that route alone preserves an otherwise identical target and the ordinary
prepare action.

`variant` keeps its model and service. `retarget` applies another target to an
exact prepared dispatcher or external image request. Reopen the source run and
select the target in the common editable input. Keep its production series ID,
use its work task or an explicitly reopened task, and record why the target changes.

```text
python scripts/production_workflow.py draft-inputs --root STUDIO --from-run RUN --operation amend --request-file request.txt --model MODEL_ID --service SERVICE_ID --out-dir work/retarget
python scripts/production_workflow.py retarget --root STUDIO --from RUN --choices work/retarget/choices.json --reason "Use the selected target for this expression." --prepare
```

Between the calls, read the applicable complete guidance and settle the reported
conditions in their authored owners. `choices.target` owns the actual selection;
the compiler derives target declarations in specifications, references and
requests. The same `retarget` command can select `--task TASK_FILE` for an explicit
complete task instead of `--choices`. It uses the same compiler and contracts.

`choices.validation` selects the validation mode, contract, evidence and
execution policy. For `target-schema`, leave `contract` and `evidence` as `null`
to use the selected offering's attributed schema. The compiler derives the
target, content hashes and `unmeasured` limits from those current inputs.
Select a different explicit policy or acquired evidence only when its actual
scope applies to the new target. An inherited selector keeps its original scope;
there is no need to hand-author or patch a generated request-validation record.

For a reference request, preserve the reference's original source and intended
influence while choosing an operation that the selected target actually
supports. Edit `execution_mode` at its existing `render_intent` owner if that
operation changes, and reassess the selected policy and controls. The compiler
does not rename a mode or invent reference semantics from similar model names.
Rendering can remain with the model through an operation-only render intent;
an explicit authored rendering declaration remains selected when applicable.

Without `--prepare`, compilation returns a preview without a formal run. With
it, the new run records its parent input and request. External target identity
includes the evidenced wire operation as well as model and service.
Unchanged authored source files remain usable without another copy. The prompt,
source scopes, criteria, decisions and applicable reading or evidence stay
selected. Target guidance, execution controls, retrieval applicability, grammar
and reference transport are checked against the current input; the builder does
not rewrite an artistic choice or a source's declared applicability to make it
pass. An execution policy remains tied to the target and dialect it actually
covers. Current schema and request-validation results are derived again and may
match the earlier result when their inputs still match.

The new run receives no prior submission claim or exact-request authorization.
Existing grants retain their scope and can authorize the normal new execution
boundary when applicable. Prior image reviews remain observations of the images
they assessed, and remain available as source evidence for later judgment.

For a retained executor or native-operation change, declare `execution` in
`work-basis.json.change_scope`; retain `target` and `rendition` when the actual
model/input contract and wording stay the same. The reader verifies registered
native bindings before selecting that scope and keeps current model, execution,
authority and media contracts. An unresolved or different input contract
reopens target guidance. `retarget` still records the changed execution identity
and parent run; the reading profile does not waive preparation, rendition review
or current authority.
## Revise the editable source across production steps

The common choices file supports broader revisions than the bounded field map.
Use `draft-inputs --from-run RUN --operation compose|amend`, supplying a changed
request with `--request-file FILE`. Through [Authoring work](authoring-work.md),
`amend` applies the scoped change to an actual baseline and `compose` builds the
current candidate from its requirements and source applications. Retain useful
earlier inputs for comparison. For `compose` with a baseline in
`work-basis.json`, the reader derives the `comparison-baseline` condition.
At `depiction`, `rendition` and `prepare` it delivers
[Write the revised image](authoring-work.md#write-the-revised-image).
Choose the operation through
[Production direction](production-direction.md#review-the-complete-input), author the
candidate, and follow `inspect-inputs` for that draft. Same-target `prepare`
records the source run as its parent. A target change supplies the explicit
`retarget` action and authored reason. A saved image is not required to compare
several prompts or models. Keep each intended branch in a separate directory;
`inspect-inputs --choices PATH` selects one when several are pending. Preparing
these branches creates independent immutable inputs without a paid fan-out.

Reopening constructs a current editable direction from the retained source.
Existing decision identifiers, expressions, reasons, criteria and realization
fields keep their authored values. A decision without an identifier receives a
stable unique identifier in the new draft. Missing realization fields become
explicit unanswered choices; an earlier expression is not assumed to describe
an executable method. `inspect-inputs` and `explain-inputs` identify the exact
`authoring.task.direction.decisions.N.realization.method` and `.instructions`
owners to complete. Construction changes only the new draft; the original run
and its retained source bytes remain unchanged. Other malformed source content
still needs its ordinary repair.

Add or remove reference images at `authoring.references`, keeping each retained
image's intended use, exclusions and subject scope. The owner derives the
current attachment order, boards, transport files and hashes. Removing all
reference selection with `authoring.references: null` also removes its derived
image-input binding. Choose a supported operation at the rendering-intent owner
when moving between requests with and without images. Existing source-based
identity obligations and continuity choices still need their actual carriers;
removing an image does not erase a criterion or approve another identity source.
The compiler reports these unresolved meanings at their owning choices. An
unused carrier or URL ceases to be a live requirement when its reference is
removed. Original prepared requests and their media remain available for review.

An accepted or completed result can be the source of later authorized work.
Use `draft-inputs --from-run RUN --operation compose|amend --request-file FILE --new-task GOAL --out-dir DIRECTORY` after the
earlier work task has closed, or `--task-id ACTIVE_TASK_ID` to bind it explicitly
to current work. The new task reuses content and records its source without
altering the earlier completion. An existing open task must be continued,
suspended or finished before opening another; the command does not replace it.
Current task authority and request-specific judgments are evaluated for the
new work. A registered reopened draft can retarget across that explicit task
binding while retaining its production series.

For a selected generated image, the ordinary upscale entry takes
`--route upscale --source-run RUN --source-candidate CANDIDATE --scale N
--purpose TEXT`, with its selected upscale model and service. It verifies the
retained result and records that candidate as its source. The new upscale
request has its own criteria and review; generation wording is not copied into
a promptless upscaler. After capture, review and accept the enlarged candidate
through the same result operations as other images. Reworking that enlarged
result follows these same reopening rules. See [Production authoring](production-authoring.md#keep-branches-and-reopen-completed-work)
for the complete input and continuation contract.

Retargeting resolves the currently selected runtime, including explicit `--state-file`, `--cache-dir`, `--managed-root` and `--pack-root` options.
The same target is accepted when the current pack runtime differs from the parent's fixed runtime.
The new run then records `{"field": "runtime", "before": ..., "after": ...}` in `parent.changes`.
Retargeting does not reactivate a disabled pack or restore the parent's provider.
The [generation example](../../examples/generation/README.md#retry-a-reference-request-with-another-target)
includes a reference request retried with another synthetic target, a different
supported operation and current schema evidence, retaining its prompt and identity source.
