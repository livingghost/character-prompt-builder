# character-prompt-builder

Turn a short character idea, a detailed production brief, or an approved recurring-character state into a coherent image-generation package: prompts, scoped negative prompts, and canonical reference material; send it to the service the model record names, and keep every generated image in a studio beside the request that produced it.

Generated file. Edit `hosts/shared/repository-guide.md.template`.

```
<repo>/
  README.md CHANGELOG.md CONTRIBUTING.md DEPENDENCIES.md LICENSE
  package-manifest.toml pyproject.toml uv.lock .python-version requirements.txt
  SKILL.md  skill and plugin root
  .claude-plugin/ .codex-plugin/ .agents/ hooks/ MANIFEST.json  generated
  hosts/shared/  templates for generated host files
  knowledge/  section records; sources for linked Markdown
  references/ scripts/ schemas/ templates/ protocols/ config/ packs/ agents/
  examples/ .github/ .gitattributes .gitignore
```

`SKILL.md` is at the plugin root, not under `skills/`. Codex declares
`skills: "./"`; Claude omits optional `skills`. Preserve this distinction and
verify discovery under the selected host's contract.

Runtime and validation share one uv environment; synchronize per
[Dependencies](DEPENDENCIES.md#uv-project-environment). Run `python` via
`uv run --locked` or its interpreter. Paths are relative to its installed
`SKILL.md` directory.

The automatic session hook uses a prepared environment and reports missing
setup; it neither synchronizes dependencies nor writes operation logs or
refreshes Studio projections. Explicit runtime commands own setup and updates.

Preserve a Studio working directory; select the installed skill explicitly:

```sh
uv run --locked --project /absolute/path/to/character-prompt-builder python /absolute/path/to/character-prompt-builder/scripts/session_entry_points.py
```

Keep that project and absolute script paths for later commands. Children inherit
its Python through `sys.executable`.

## Before anything reads a pack

```
python scripts/pack_cli.py ready
```

For an explicit pack runtime, place all global options before the subcommand:

```sh
python scripts/pack_cli.py --state-file RUNTIME/state.json --cache-dir RUNTIME/cache --managed-root RUNTIME/packs ready
```

Supply all three paths together; put any `--pack-root ROOT` discovery options
before `ready`. For every `pack_cli.py` subcommand, global options precede it
and its own options follow.

Resolve the pack runtime at session entry, not as maintenance. `ready` exits 1
until the author settles each printed `decide:` line. On `SessionStart`, hosts
run `scripts/session_entry_points.py` to report settled decisions and unanswered
questions from state. The runtime discovers every record in every root.

[Authoring work](references/runtime/authoring-work.md) owns compose and amend for
conversational delivery, saving and execution. Read complete applicable knowledge.
Saved work starts with the structural draft and reading action under
[Continue the requested operation](#continue-the-requested-operation-in-its-studio),
before other runtime links. Its reader supplies runtime and selected-model
guidance, selected originals and delivery evidence. Conversational work reads
the same documents directly. Reuse complete current material delivered in this
context; fresh contexts reread it.

## Develop the current candidate

Start from the actual request and source applications. Use `compose` for a
candidate or `amend` for scoped changes to an actual baseline. Develop character
definition, researched wording and open details as deeply as needed. Authoring
work owns content and derives baseline differences. Inspect and export there
for conversational results; use Studio for requested saving or execution.

Read the `definition` selection before forming a new character's first proposal.
Show the character's appeal and action in a brief provisional direction. Apply
Production direction's framing procedure: let the character occupy most of the
image and choose its crop from the pose and action. Read before later decisions.
Proceed within existing delegation.

## Choose rendering and inspect model controls

For images, include `render-contract` for `references/runtime/render-contract.md`.
For tag targets, keep only the operation unless treatment was requested or
adopted. Inspect selected rendering with `python scripts/render_contract.py presets`;
record its chooser and basis. Model route reads supply complete input contracts,
use-case advice and author preferences.
Use `python scripts/render_contract.py model --model MODEL_ID` for independent
inspection; production uses its routed card. Uncataloged external targets use
acquired provider evidence and ordinary external execution.
Existing-image edits require exact semantic edit bindings. Shared inputs bind
each subject's reference uses and the exact external request. Interpret source
records into a depiction the model can resolve from its actual prompt and media.
Develop what is present, what happens and how parts relate; constraints refine
that construction. Keep internal identifiers, source paths and production
commentary in their owning records.
For revisions, [picture the new frame](references/runtime/authoring-work.md#write-the-revised-image)
before editing. Read the complete result with its attachments against the request and retained sources.
Apply scoped model use-case guidance and current author selection preferences.
Editable `render_intent` records the operation and binds authored rendering to
its prompt span. A selected Production Specification or ordinary delivery can
own it directly; external tasks retain selected declarations as applied sources.
Keep recommended text. Require user-authorized removals.
Preparation shows the complete request. Dispatcher packages seal resolved
controls; external bindings pin the authored request and evidence.

## Continue the requested operation in its Studio

For saved wording, open `production_workflow.py variant --root STUDIO --from RUN --draft-prompt FILE --reason TEXT`,
read the originals, edit FILE and run `preview_action` to see the model request.

For saved work, use [a production plan](references/runtime/production-work-plan.md).
Select the actual source and intended result, then continue through preparation,
execution, observation, review, selection and adoption:

```sh
python scripts/production_workflow.py plan --root STUDIO --request-file request.txt --route prompt-only --scope save
python scripts/production_workflow.py advance --root STUDIO
```

For retained results, use `plan --root STUDIO --run RUN --scope sheet --influence identity`
for sheet use, or select the intended result scope. Multi-item declarations use
`--file work-request.json`. Begin here before reading linked runtime documents;
the route supplies complete current sections without another broad preload.

The plan opens work as needed and retains each current answer file. Fill current
authored choices; bindings and formal records are derived. After interruption,
use the saved plan action. Given its plan file, `plan` inspects historical results
or refreshes changed pending judgments. Phase commands below inspect and repair
their specific owners.

For broader retained edits, use `--from-run RUN --operation amend`, the actual
request and repeatable `--retain OWNER --change SCOPE`. The plan initializes
`work-basis.json.change_scope` as the declaration owner. The runtime unions it
with actual editable differences, selects complete amendment sections and
advances through stages needing work. Retained view edits need their identity,
geometry and review contracts; definition changes reopen complete design
knowledge. [The amendment scope](references/runtime/production-authoring.md#declare-a-retained-amendment)
defines supported owners, exact source comparison and final validation boundaries.

```sh
python scripts/studio.py init --out STUDIO --studio-id <id> --title "<title>"
python scripts/production_workflow.py status --root STUDIO
python scripts/production_workflow.py draft-inputs --root STUDIO --operation compose --request-file request.txt --route <route> --artifact <artifact> --execution <execution> --out-dir work/draft
python scripts/execution_routes.py read --root STUDIO --choices work/draft/choices.json
```

New character drafts start at `definition`, enlargement at `prepare`; reopened
unfinished work retains its stage. `draft-inputs --stage STAGE` selects another
scope. Continue the actual files with
`production_workflow.py stage-inputs --root STUDIO --choices work/draft/choices.json --stage STAGE`.
Use `definition` for character and source applications, `depiction` for the
constructed candidate and independent criteria, `rendition` for actual text and
controls, and `prepare` for finished input binding. Read the stage's complete
original sections before its decisions. Stages preserve all editable files and
earlier results; structural readiness supplies no artistic completion or authority.
Follow
[Read the current stage](references/runtime/production-workflow.md#read-the-current-stage).

For direct phase commands, open the work task before drafting. Establish a
concrete character definition under [Production direction](references/runtime/production-direction.md#establish-the-character-for-this-use);
a task-local definition may suffice. Studio registration is separate; one image
needs no placeholder character record. Preserve explicitly scoped setting-only
work. Definition authoring selects `vocabulary` and follows
[definition wording](references/runtime/prompt-vocabulary.md#define-a-character-with-usable-wording).
The choices-based reader derives scope from stage, composition, sources,
references, execution and target. Reinspect changed choices; new requirements
can need delivery within the same stage.
Without editable choices, select the current operation (`author`, `save`,
`prepare`, `execute`, `review`, `adopt` or `withdraw`) and the task's execution
kind (`authored`, `external` or `dispatcher`). Add applicable specialist features,
`--model MODEL` and selected `--service SERVICE`, `--model-file FILE` for an
acquired model, or `--dialect ID` for family-only work. For adoption, use the
draft's reading action with destination
`--scope delivery-only|studio-slot|sheet|catalog` and independent
`--source-kind production-candidate|imported-iteration`. Sheet withdrawal uses
`--operation withdraw --scope sheet` with the actual source owner. The reader
indexes every required section and reason for the complete operation, execution
and destination contract. Expand whole-source sections with
`--snapshot ID --index-source SELECTOR`; navigation delivers no body.
`selection_reason_ids` resolve in shared `selection_reasons`.
Run the stage's reading action once and read the original sections in its output.
It uses `--all --view text`. Set a page or host byte limit for paged text.
The low-level reader defaults to JSON pages. Its index lists the source scope.
Studio keeps the selection and delivery positions for resuming the work.
Use `--response-dir DIRECTORY` with text view to export a JSON response explicitly.
The index provides source selection reasons and alternate actions.
Read each `body` segment; follow `actions.continue` within a section and
`actions.next` for remaining material. Retain `reading.record`; a null
continuation alone does not establish completion.
Begin with `plan --fresh-context`, `advance --fresh-context` or
`--fresh-context` on the current phase. Follow returned stage, repair and
reading actions. Supply the live `--reading-context` ID for independent phase
commands. The reader
selects complete current-context readings, delivers missing or changed sections
and issues the current scope's record. Generated draft actions use
`--bind-choices` to attach it to the exact unchanged draft. Concurrent edits
return that owner's inspection action and keep the completed delivery and edits.
Low-level reads may use explicit `context_reuse.arguments`; prior records retain
their original scopes. After compaction or a handoff, use
`inspect-inputs --root STUDIO --choices FILE --fresh-context` and follow its
reading action. Use the new ID and read the complete applicable bodies. Completed
decisions remain source content; revisit them when their applicability changes.

Find editable files, schemas, logical contracts and complete examples through the
draft's `authoring_guide` and `explain-inputs --root STUDIO --choices FILE`.
Edit its files and choices. Authors own task direction, independent criteria,
source use, expression and controls; the compiler derives bindings, reference
positions and file hashes:

```sh
python scripts/production_workflow.py save --root STUDIO --choices work/draft/choices.json
python scripts/production_workflow.py prepare --root STUDIO --choices work/draft/choices.json
```

For finished input, select stage `prepare` and complete its current reading.
Use the requested operation: `save` records authored text; `prepare` makes an
inspectable model request; `save --draft` preserves unfinished choices.
Completed target-specific text uses the model's grammar and actual dictionary
search for tag targets, even without image generation. `check --choices` is an
optional diagnostic; `build-inputs` exports derived inputs when needed separately.
Ordinary descriptive preparation needs no unused plot, specification,
creative-intent or retrieval placeholders. Selected specialist documents retain
their full contracts.

[Studio Runtime](references/runtime/studio.md) owns workspace and candidates;
[Production workflow](references/runtime/production-workflow.md) locates complete
operation contracts. Status and session-entry reports expose current sources,
partial reading and next actions. Recompile edited sources; previous saved
revisions and prepared inputs remain intact.
`draft-inputs --from-run --operation compose|amend` uses saved work as its source.
Supply changed commissions with `--request-file FILE`; unchanged commissions can
reuse saved requests. Use `--task-id` to reopen under another active task. The
registered goal names work; the actual request governs production and review.

Dispatcher preparation publishes the verified Generation Package, exact request
and execution plan together. Actual author authorization supplies decisions for
`draft-execution` and `execute`. Execution verifies authority, claims the
operation, performs the handoff and records media. `resume` recovers the same
interrupted operation; `status` exposes submission, media and next command.
`variant` changes fields or `--replace-text OLD NEW`; `repeat` keeps dispatcher or external input. `iterate --from RUN --out-dir work/TRIAL` resumes a trial.
Offering-attributed parameter contracts constrain requests before sending.
To change model or service, reopen with `draft-inputs --from-run --operation amend --model --service`
under [Change the target](references/runtime/production-variation.md#change-the-target-explicitly).
Current target and evidence selectors own request-validation regeneration;
carry meaningful content and references through the same editable workflow.

The offering's service ID selects [Studio authentication](references/runtime/studio-authentication.md):
one entry per service in private `credentials.json`. `api_key` holds a saved
value; `api_key_env` names a variable in the executing process. Follow the
existing source and owner's choice. Prepare the service entry, then give the
owner its actual path and JSON Pointer. Pause edits while they fill and save the
string. Once available, check the service and target run's authentication
selection and readiness; continue its next action. The claim records service
and nonsecret source, including an environment variable's name. Authenticated
recovery requires that recorded source; replace its value for rotation. Saved
values remain independent of environment variables. Exclude private JSON from
ordinary production inputs, artifact registration and Skill packaging; a whole
Studio copy includes it. Supply the value separately to transport, sending it
only to its accepted host. Check local key availability and submission authority
separately.

External host tools share preparation, review and capture owners. Follow
`draft-execution` and `execute` decisions, then invoke the returned host request
once. `receive-external` derives records from the actual response and images and
settles that call. `task.image_input` binds original images, their uses and exact
provider request; `task.semantic_edit` owns changes, preservation and review of
an existing image. For wider edits, use
`draft-inputs --from-run --operation compose|amend`, edit chosen changes and run
`prepare --choices`. After interruption, use `status` or `resume` to recover the
existing host result. During authoring, `inspect-inputs --root STUDIO` locates
the open task's saved choices, published inputs and partial route reading,
including new edits beside an existing run. Continue those files and actions;
discovery supplies no judgment or permission.

## What the Skill conforms to

The [Agent Skills specification](https://agentskills.io/specification) requires
`name` (up to 64 characters) and `description` (up to 1024 characters). It recommends main
instructions below 5000 tokens, `SKILL.md` below 500 lines and reachable references
without deep link chains. Load details as needed. Recommendations do not ensure
identical refusal or delivery across hosts.

Local `scripts/validate.py` rejects `SKILL.md` above 500 lines or 5000 estimated
tokens, counting the whole file as characters divided by four, rounded up.
This is a validation estimate, not a tokenizer result. Preserve complete details
in routed resources when organizing the entry document.

The validator requires every reference to be reachable from a `SKILL.md` link or
a route or feature it names. Routed documentation names every non-test script
entrypoint; `scripts/run_checks.py` names every test module. Run scripts for
supported operations; inspect implementation for maintenance or investigation.
Verify host support and actual delivery separately from local checks.

## Source ownership and change discipline

Apply [Agent workflow design](references/maintenance/agent-workflow-design.md)
to authoring, execution or recovery changes. It owns criteria for agent judgment,
derived inputs, phase context and task continuity.

This repository owns runtime, docs, schemas, examples and tests;
exchange uses explicit public artifact contracts.

Apply clean-state design: treat the new specification as present from the start.
Rethink affected responsibilities, structure and implementation from first
principles. Replace superseded paths at their owners, without corrective layers.

Do not preserve or guarantee compatibility with previous APIs, data formats,
configuration or behavior. Keep no compatibility layers, aliases, old-version branches or fallback
paths for superseded contracts, or tests solely verifying incompatibility.

Compatibility is not required; deliberate incompatibility is not a goal.
Do not reject, delete, reset or obstruct work merely to prevent its
continuation. Preserve meaningful content, choices and evidence; reassess their
applicability when inputs or targets change. Age alone never invalidates
otherwise applicable work.

Separate generation provenance from later curation. Placement or canonical
withdrawal retains the exact result and historical completion, recording its own
authored target and evidence. Retrying an earlier decision must not restore state
replaced by a later one. Follow read and mutation ownership in
[Agent workflow design](references/maintenance/agent-workflow-design.md).

Scope ordinary navigation and display updates to current or affected work;
retain explicit historical inspection and repair. Reuse derived displays only under
their complete content-dependency contract; they confer no permission or
validation at effect boundaries. Author meaningful adoption choices once and derive
operation bindings without manual hashes or intermediate authorization documents.

Enable first input authoring without Studio history or implementation inspection.
Keep each selected document in one editable file; derive captured hashes at
compilation. The draft and public help expose actual schemas or logical
validators, permitted fields, complete examples and source-aware repairs.
Explicitly index the scope of required route knowledge; indexes and partial sections never
certify complete delivery.

Describe checks by their actual bytes and operation. Local hashes and events
compare recorded baselines; they do not authenticate issuance or user signatures.
Distinguish editable choices, retained revisions and actual authority. Fix
inconsistent reads at their owner. Added gates or duplicated author input need
a demonstrated purpose and cost proportionate to the addressed failure.

An explicitly selected prepared run executes its saved revision. Changed editable
choices, reading records, originals or Studio placement inform navigation and
impact; they do not require restoring originals. New preparation acquires the
selected revision. Variants, repeats and ordinary reopened drafts retain the
source run's meaningful saved input until replaced by its author. A source-based
restart retains original source scope and current protected requirements while
reopening realization. Current authority, saved-content validity and execution
ownership retain separate effect-boundary responsibilities.

Preserve necessary requirements, authored knowledge and the material needed for
judgment under [Writing for a reader](#writing-for-a-reader). Update producers,
validators, templates and fixtures together when their contract changes.

Creative defaults follow
[Production direction](references/runtime/production-direction.md#form-a-prompt-from-an-idea).
Ground the whole first picture in intended effect and actual source authority:
emotional register, visual language, palette and light, mark and surface treatment,
framing and visible detail. Derive exclusions and review criteria from those
choices. Convenience or easy completeness checks cannot require whole figures,
intact margins or other fixed compositions. Distinguish deliberate crop from
damaged anatomy; preserve meaningful full figures and selective views. Correct
unchosen defaults while respecting declared style, adopted scenes and local edits.
Correct habitual choices at their decision owners and contributing defaults;
do not replace them with another favorite mood, medium or shot, novelty quotas,
random rotation, or prohibitions on media or prompt words.
Generic authoring templates leave unchosen art direction unresolved; scripts validate
authored constraints without choosing pictures. Assess changed guidance through
independent first proposals for different realistic briefs under
[creative-direction evaluation](references/maintenance/testing.md#creative-direction-evaluation).
Evaluate open creation from topics or actual sparse requests. Added focal
content or stylistic cues eliciting a target picture invalidate that claim.
Retain exact requests, first answers and failures. Compare art direction across the sample,
not only cameras: changed subject names or scenes do not establish changed mood,
visual language, palette or surface. First check each proposal develops the
commissioned content, subject roles and stated use. Making a character incidental
to another subject is not improved variety. Open detail authorizes no invented
commission. Exact selected-model evidence constrains proposed means; portable
wording and dictionary membership do not demonstrate visual effects.
Rendering may remain with the image model; complete prompts need not name a
medium or finish. Authoring and preparation must not fabricate either for
metadata. Preserve applicable explicit choices through retries. Report repeated
choices and suitable variation within observed conditions, models and available
causal evidence.

- Keep implementation details local to their owning product and generate derived files from their declared sources.
- Use explicit identifiers, evidence and declared constraints for mechanical checks; the responsible author evaluates meaning and acceptance.
  Do not implement semantic validation with regular expressions, keyword matching, or interpretation dictionaries that require entries for each new feature.
- Place neutral synthetic examples under `examples/` and preserve the user's material in their own studio.
- Give each text-encoding test one necessary non-ASCII fixture, distributing script coverage across tests.
- Report executed checks separately from unverified behavior, including incomplete runs and environmental failures.
- Agents act on command output, `--help` and searches of documents and code.
  Changes to reported states or values, options, refusals or diagnostics update
  those surfaces together: reports give meaning or next actions, diagnostics name
  repairs in `required_action` instead of default text, and `--help` describes
  options and values. Routed documents and diagnostic code tables agree with them.
  Follow [Context for judgment](references/maintenance/agent-workflow-design.md#context-for-judgment).

Commit a release only after local validation and packaging agree. Put its
user-facing CHANGELOG above earlier sections; squash intermediate maintenance
edits into that commit. Push a UTC CalVer version and inspect matching CI.
Tags and hosted releases need a separate instruction.

## Working on this repository

```
python scripts/knowledge_document_build.py
python scripts/seal_contract.py
python scripts/rebuild_metadata.py # derive files
python scripts/run_checks.py # every suite once, in parallel
python scripts/validate.py . # repository-wide diagnostic
python scripts/package.py # build release and check the extracted copy
```

Tests run in a temporary copy of declared product files, including source-owned
CI and source-control settings when present. Checks enable only shipped packs;
release catalog validation uses their roots directly. Independent packs retain
their own release gates.

`.claude-plugin/`, `.codex-plugin/`, `.agents/`, `hooks/`, `MANIFEST.json` and
`config/integration-capabilities.json` derive from `[package]` in
`package-manifest.toml`; `config/implementation-files.json` records the production
modules' import closure and each module's digest. Preparation rejects an index
whose modules changed since writing. Edit metadata, templates and knowledge
records; rebuild generated files.

### Resume and evaluate a Skill change

1. Resume retained source, intermediate work, raw logs and pending findings;
   identify revisions and hashes. Prior passing reports cover their recorded
   snapshots. Preserve original user material and failed attempts.
2. Give independent operators a fixed Skill, realistic requests and separate
   Studios and runtimes. Use the user's model and reasoning effort; record
   actual selections. Exclude expected answers and diagnoses from unaided
   trials; record later assistance separately.
3. Operators review each other's raw actions and artifacts. Measure commands,
   reading, search, edits, retries and recovery through the declared outcome.
   Compare actual results, cited source bytes and ledger beyond exit codes.
4. Trace mistakes to preceding instructions, choices and recovery. Assess
   recurrence, recovery cost and result impact before fixing, leaving unchanged
   or investigating further. A recovered typo alone warrants no new gate; a
   demonstrably wrong committed result can warrant repair on its first occurrence.
5. Repair the source owner, exercise affected tasks and verify the package.
   Reduce effort while preserving required knowledge and judgment. Distinguish
   fresh trials, assisted recovery, automated checks, synthetic cases,
   environment skips and incomplete work in reports.

[Evaluation](references/maintenance/agent-workflow-design.md#workflow-trial-records)
defines evidence and comparison boundaries. Maintenance procedures are separate
from ordinary creative work's runtime path.

Regenerate `AGENTS.md` and `CLAUDE.md` together from this template. After
implementation edits, refresh metadata before commands enforcing the module index. Rebuild
affected canonical examples with their owning builders; refresh metadata again
after outputs change. Freeze tested source and package hashes. Later edits need
affected checks and required gates for the new revision. Keep source versions,
lock metadata and canonical ZIP names consistent under
[Release Validation](references/release/validation.md).

Follow [Maintenance testing](references/maintenance/testing.md) for check execution
and subsystem coverage. [Release Validation](references/release/validation.md)
owns the publication sequence and acceptance conditions.

## Writing for a reader

Apply these rules to every human-readable file: README, CONTRIBUTING, CHANGELOG,
references, templates, docstrings and commit messages.

- State behavior and decision ownership: "the tool records every returned
  candidate"; "the author decides when a candidate becomes canon". Preserve
  conditions, limits and evidence needed to apply each statement.
- Give sentences and paragraphs a purpose. List parallel items or ordered steps,
  preserving useful relationships and explanations. Length alone does not
  establish completeness.
- Prefer familiar words; explain required product terms at their point of use,
  retaining necessary distinctions and definitions.
- Place real examples beside output claims, with input, output and context
  sufficient to assess them. Label synthetic fixtures. Excerpts identify their
  scope and retain evidence relevant to the claim.
- Preserve supported behavior, authored knowledge and judgment material when
  revising instructions. Before considering removal, examine the mechanism,
  theory or function from multiple relevant perspectives and establish
  completeness within its intended scope. Inspect requirements, implementation, dependent
  uses, examples and failures. Completeness is prerequisite, not justification
  for deletion.
- Passing tests, current nonuse or similar wording alone prove neither
  completeness nor lack of need. Preserve material for unresolved dependencies
  and future extensions of the intended design. Once completeness is established,
  assess each deletion's effects and verify every affected use retains behavior,
  explanatory basis and necessary information.
- Repeated wording or shorter replacements alone do not justify deletion. Keep
  explanations offering another perspective, exposing dependencies, supporting
  different checks or clarifying local procedures. Consolidate only if these
  functions survive, the complete owning source remains reachable, and affected
  procedures and references stay usable. Explain the reason in change review;
  verify resulting behavior and meaning.
- Teach desired results and the actions producing them. Scope constraints to
  their governed properties or operations; carry selected content into the
  deliverable. Ground requirements in the commission, applicable adopted
  definitions and intended use. Judge the author's chosen method against those
  requirements.
- Records and artifacts state durable product facts, rules and evidence.
  Exclude task-specific work instructions, reports, process notes, decision
  histories, session narratives and conversation quotations from product
  artifacts. Generalize lessons into reusable guidance. Measurement evidence
  (when, what, result) is a fact; its production story is not.
- ASCII punctuation, no em or en dashes, English throughout.
- For README changes, follow [Documentation checks](references/maintenance/testing.md#documentation-checks),
  including preservation of executable example blocks when their commands stay the same.

## Entry point

`SKILL.md`
