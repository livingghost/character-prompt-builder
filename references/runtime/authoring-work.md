# Authoring work

Compose and amend one actual candidate from the acquired request, source
applications and selected model input. The author develops the character and
picture; [`authoring_work.py`](../../scripts/authoring_work.py) retains their
actual content. Its input builder combines acquired images, supported controls
and text for conversation or export. Studio owns requested saving and execution.

## Contents

- [Author in conversation](#author-in-conversation)
- [Begin from the current request](#begin-from-the-current-request)
- [Assemble the model input](#assemble-the-model-input)
- [Complete the received input](#complete-the-received-input)
- [Write visual instructions](#write-visual-instructions)
- [Apply sources to this candidate](#apply-sources-to-this-candidate)
- [Compose or amend actual content](#compose-or-amend-actual-content)
- [Write the revised image](#write-the-revised-image)
- [Compare actual candidates](#compare-actual-candidates)
- [Inspect and deliver](#inspect-and-deliver)
- [Begin a recorded candidate](#begin-a-recorded-candidate)
- [Record source applications](#record-source-applications)
- [Edit recorded content](#edit-recorded-content)
- [Compare recorded candidates](#compare-recorded-candidates)
- [Inspect and export recorded content](#inspect-and-export-recorded-content)
- [Save or execute the same work](#save-or-execute-the-same-work)

## Author in conversation

Use one work for text. `turn` takes new choices together, returns the actual
writing context or checked texts and updates that work in place. A request
file can be the brief already supplied. Use the same active pack arguments
throughout. Read the [applicable stage](prompt-only-core.md#read-for-conversational-authoring)
from this work. Follow its complete originals once in the current context.

```bash
python scripts/authoring_work.py turn RUNTIME/work.json --request request.txt
```

Add `--model MODEL --service SERVICE` when known. For a supplied text amendment
add `--baseline-prompt 'EXACT ORIGINAL'` to the opening command. For strictly
specified substitutions use `--stage rendition --condition literal-amendment`
in the reader. With a structured baseline, separate files or attached sources,
use [input assembly](#assemble-the-model-input) for acquisition and actual media.
The work has the same shape throughout. Do not repeat acquisition.

For an open character portrayal, work close. Let the character occupy most
of the frame and fit surroundings around the essential action. Include this
relationship in the chosen sketch and the actual wording. Keep a requested
or adopted frame, including in a scoped edit.

For an [open picture](production-direction.md#choose-an-open-depiction), compare
before wording research. Record the short alternatives and choice along with
any definition and interface decisions. `--data` takes JSON directly, `-` for
stdin, or `@FILE` for an existing set of changes. Include only needed keys.

```bash
python scripts/authoring_work.py turn RUNTIME/work.json --data '{"depiction":{"proposals":{"a":"FIRST PICTURE","b":"INDEPENDENT PICTURE"},"selected":"b"},"definition":{"subject":"AUTHORED DESIGN"}}'
```

`definition` supplies new text sources by distinct subject ID. Each becomes
its own applied definition. Existing definitions stay at their sources.
Use `model`, `model_record`, `weighting` and `model_input` for their complete
values. A separate `parameters` object updates named native values on the
current interface. Follow the selected model's actual guidance, including
any declared rating in `model_input.render_intent`. Inspect the returned
`writing_context` and resolve applicable open fields before writing.

For directed work write the text directly. For several local changes,
supply all pairs in one operation. Each original must occur exactly once
in the same initial prompt. Overlap or a failed check leaves the work intact.

```bash
python scripts/authoring_work.py turn RUNTIME/work.json --data '{"replace":[["OLD ONE","NEW ONE"],["OLD TWO","NEW TWO"]]}' --complete
```

For new wording set `prompt` and any `negative` together. Use `--complete`
immediately for portable text. When wording evidence is required, write the
text first, use [vocabulary](prompt-vocabulary.md#select-wording-for-a-tag-based-model)
with `--work RUNTIME/work.json`, then attach the reviewed record with
`--data '{"documents":{"retrieval_record":"lookups.json"}}' --complete`.
`documents` maps each changed key to its JSON path. For character composition,
`writing_context.framing` separates subject size, coverage and setting. Resolve
each in the first positive text. The same decisions return in `framing_review`
beside the selected picture. Read every variant on its own and repair missing
size or coverage before delivery. The author judges the meaning. The text
checker verifies the input contract.
Review returned texts,
controls and unresolved fields against the commission. Deliver those exact
values in chat. This completes conversational text checking. File exports,
separate interface drafts and input directories serve their own requested uses.

Resume by path. To preserve an earlier draft, use a new destination with
`--from-work RUNTIME/work.json`. Without `--restart` the branch keeps all
owners. For composition, restart from the requested point in the same call.

| Option | Retained |
| --- | --- |
| `--restart rendition` | Acquired basis including the chosen picture and current interface |
| `--restart depiction` | Same basis and interface with the picture choice reopened |
| `--restart request` | Exact original request, focus and supplied sources. Definitions authored through `definition` stay in the previous branch. Reapply the relevant sources and select the target anew. |

A restart drops dependent wording and documents in the new branch. Reuse
a definition only when assigned. For scoped edits keep the actual baseline.
Use `context WORK --proposal ID=TEXT --proposal OTHER=TEXT` when pausing
during comparison, `context WORK --choose ID` to resume, or `--clear-depiction`
to withdraw the proposals. An unanswered comparison remains a draft.

For several text and control combinations, supply labeled `variants` and
`settings` with `--complete`. Each variant changes only `prompt` or `replace`,
`negative` and document paths as needed. Each setting overlays named native
parameters. Either axis can be omitted. Use the model's actual parameter names.

```bash
python scripts/authoring_work.py turn RUNTIME/work.json --complete --data '{"variants":{"original":{},"revision":{"replace":[["OLD","NEW"]]}},"settings":{"one":{"steps":20},"two":{"steps":25}}}'
```

The product of these axes is checked in memory. One row's changes cannot
affect another. Only common updates are written to the work. Keep the plan
when resuming it later. For separately researched prompts, apply the same
settings to each completed work. Inspect each resulting text and setting.
For actual generation use the authorized batch route and its request checks.
Studio owns requested saving and provider execution.

## Begin from the current request

Read the actual request and supplied material at their assigned roles. Use
[Production direction](production-direction.md) to recover the established
character, intended effect, retained choices and meaningful creative scope.
An existing complete definition or assigned image can supply the character
this use needs. Develop or materially revise a definition when the task calls
for that work or a necessary distinction remains unresolved. While developing
those details, use [definition wording](prompt-vocabulary.md#define-a-character-with-usable-wording)
and retain the inspected meanings and authored phrases with the definition.

Develop the [open depiction](production-direction.md#choose-an-open-depiction)
within delegation. Show the requested proposal and continue. Ask when a consequential choice needs
the user's decision. Complete the definition needed for the commissioned
artifact to its actual depth; a concise one can suffice. A character may be
human, animal, creature, machine, personified matter or another designed
entity. Use its actual body or functional assembly and expressive channels.
Already directed portrayals and bounded work retain their established choices.

## Assemble the model input

Select the input the receiving model will have before authoring its rendition.
Read the commission and complete supplied sources, and record each applied
source's contribution at the scope this picture needs. A `basis.applications`
entry selects its acquired source and pointer. Its optional `scope` records the
selected region, subject and contribution in ordinary language. Several
applications can select different uses of one source; the complete source stays
available to the author.

Acquire the work and open its returned input-selection task:

```bash
python scripts/authoring_work.py begin --operation compose --request request.txt --source design=design.png --application appearance=design# --application-scope "appearance=The adopted appearance shown in the supplied design." --out RUNTIME/work.json
```

`begin` returns the actual editable selection file and its apply action. Edit
its `selection` object: `model` or an acquired `model_record`, any selected
`weighting`, and `model_input`. The payload's `base_sha256` binds the interface
values from which that edit was made. The work remains the content owner.

When the request identifies a target, first apply that target and its service.
The target can be selected before its remaining settings are known:

```bash
python scripts/authoring_work.py select-input RUNTIME/work.json --file RUNTIME/work.input-selection.json --out-dir RUNTIME/input
```

Read the current stage and complete selected model guidance from this work.
The reader derives the model and service from the applied selection. Its input
contract supplies the supported fields, image uses and grammar. Then refresh
the editable selection from the current work:

```bash
python scripts/authoring_work.py select-input RUNTIME/work.json --draft RUNTIME/work.input-selection.json --out-dir RUNTIME/input
```

`content.model_input` owns the choices for the selected interface.

**Tag-based generation.** Use text-to-image. Read the applied sources as the
author. Identify the visible silhouette, markings, clothing, action, contact
and framing needed in this view. Search the target vocabularies and write
those distinctions into its supported positive and negative text. Use its
native fields for generation settings. A Studio name can locate a character
but cannot supply these details. Keep exact required model triggers.

**When the model receives images.** Each selected image names an acquired `basis.sources` key; its optional `id` names that
physical use and defaults to the source key. Its `applications` list binds the
selected scoped uses to that attachment. Array order determines attachment
order. One board can carry several applications; distinct physical uses can
send the same source under distinct IDs.

Enter the commission's requested supported native values in `parameters`, its
selected result count in `count`, and an applicable seed in `seed`. An adopted
rendering intent, rating or resolution request uses `render_intent` under the
existing [rendering contract](render-contract.md). Its `execution_mode` can
supply `mode`. A selected image entry can be
`{"source": "design", "applications": ["appearance"]}`. Use the actual model's
input schema for its native field names and values.

Apply these selections and receive the actual input for writing:

```bash
python scripts/authoring_work.py select-input RUNTIME/work.json --file RUNTIME/work.input-selection.json --out-dir RUNTIME/input --for-rendition
```

Inspect its actual sources, scoped image applications and native fields against
the commission. Refresh the stage reading after source, target or image choices
change. Rendition starts from those selected inputs. Imported or resumed work
keeps its actual wording available; the current operation and source authority
determine what to retain or revise. Decide what the images and fields supply,
then write the needed assignments and scene information through
[Complete the received input](#complete-the-received-input).

Keep material used only by the author in the acquired basis. Write its relevant
visible meaning into the rendition. With an unnamed text interface, leave the
model unselected and carry needed settings in text. An unknown target retains
explicit unresolved mapping. Acquiring actual target evidence enables its
guidance and field mapping. Open creation can develop its definition and picture
before this selection; the input then carries those authored choices.

Applying a selection changes only its interface owners and preserves prompt,
negative, documents and the acquired basis. An independently changed interface
requires a fresh draft before applying another edit. A source-context or text
edit can proceed at its own owner. Use the same active-pack selectors for
selection, reading and input construction.

Ordinary `input` inspects the current combination; `input --for-rendition` can
derive the task for imported or already-authored work. The builder checks source
identities, selections, fields, numeric constraints and exact text bindings.
The author judges source meaning and whether the selections fulfill the
commission. Input construction records what is present and unresolved.

Saved Studio work keeps its existing choices, basis and delivery owners.
At rendition or preparation, `draft-inputs`, `inspect-inputs --choices FILE`
and `stage-inputs` expose `current_input` from those actual owners. Use that
intermediate view to inspect the current text, selected attachments and scopes,
source material available to the author, and native fields. Change the declared
owners and inspect again; a controls-only or recording-only amendment preserves
its existing wording. Preparation continues to own a compiled, executable
request.

## Complete the received input

Use `writing_context.selected_depiction` when present. Preserve its defining
relationships without copying internal labels or unselected alternatives.
Begin from the original commission, applied sources, current wording, native
fields and any actual amendment baseline. For tag-based generation, settle the
visible meaning in the searched wording and supported controls. When the
selected interface receives images, inspect each at its assigned scope. The task points to the same editable work that owns these
inputs. A new composition can start with empty text. Develop and revise its
provisional wording within the commission and applicable source choices. In
amendment, retain the actual
baseline choices outside the authorized change. Preserve literal wording when
the request requires it.

The command returns `writing_context` beside the rendition action. It shows
selected image applications and their positions, supported native field values,
current text and the baseline's role. Its `source_context` retains source uses
outside the image assignments, including an additional use of a source already
attached for another purpose. The complete task links their acquired files and
original applications. These selections inform the author's input judgment.

Read the selected input as the model will receive it. Before editing the
prompt, decide what the images and native fields supply at their assigned
scope, which assignments the model needs, and what required information remains
for text. Inspect the actual image
content and account for unresolved input mappings. Use
[input composition](production-direction.md#carry-the-chosen-depiction-into-the-input)
to make that decision from the existing source applications and received input.
Write an actual image or region's contribution when the model needs the
assignment in text; native reference controls can carry a use at their
documented scope. Express the situation, changes and necessary distinctions
that complete this combination. Choose repeated detail for its function in
this task, such as requested wording or emphasis, unreadable evidence, a source
conflict or an evidenced target limitation. An author-only source needs its
applicable visible meaning carried by text or another usable input. Open
definition and depiction contribute the chosen character and picture here.

For prose, [write visual instructions](#write-visual-instructions) from these
inputs. Treat the request, subject names, scopes and baseline in the writing
context as sources for your decisions. The model receives only what the
selected text, actual media and supported controls communicate.

Author in `content.prompt` using the target's supported prose, tags or mixed
grammar. An authored direction can use
`{{reference:USE:controls|AUTHORED WORDS}}` to bind its unchanged words to a
scoped application. `{{reference:USE:attachment_number}}` follows physical
order. Plain directions also remain valid. A bare `{{reference:USE:controls}}`
copies the application scope verbatim, including any Studio notes. Use it only
for intended model wording. Otherwise write the visual instruction directly or
use the authored words form. Check the resolved channels after any scope edit.
`writing_context.verbatim_scope_uses` lists each bare scope insertion by
channel, reference ID, field, text and range in `current_text`. An empty list
says nothing about manually written words or the suitability of the result. The compiler records marker spans
and the current binding hash; the author compares their meaning with the
actual source and request. A scope edit updates the binding without judging
the retained wording.

For a materialized input directory, add the first prompt at its missing field. Use
`--operation replace` to revise an existing prompt.

```bash
python scripts/authoring_work.py edit RUNTIME/work.json --operation add --pointer /prompt --text-file prompt.txt
python scripts/authoring_work.py input RUNTIME/work.json --out-dir RUNTIME/input
```

A later ordinary or completed `input` replaces current views and removes the
earlier rendition-task file. Immutable assembly snapshots retain observed
inputs. Derive a current task after input choices change. Revise only the
commissioned owners; an input-only change can retain the complete prompt.

The builder returns exact derived UTF-8 `prompt_file` and `negative_file`
values, named `resolved-prompt.txt` and `resolved-negative.txt`. Use those files
for vocabulary lookup and settlement when the target requires it. Complete the
same candidate:

```bash
python scripts/authoring_work.py input RUNTIME/work.json --out-dir RUNTIME/input --complete
```

The completed report identifies structural checks and unresolved bindings.
Judge the complete text, images and fields against the commission and original
sources, then deliver those exact values in the requested conversational form.
The view retains editable text, source applications and resolution traces;
grammar checks, export and request fields consume the resolved text. An upload
slot retains its unresolved status until the provider supplies its value.
Submission uses generation preparation and its existing authority.

## Write visual instructions

For natural language, write from the picture the model can construct with its
actual inputs. Use the following decisions while drafting. Their answers
belong in the existing work, without a second form or mandatory prompt headings.

**Decide what survives.** A new scene can use a portrait for identity, a
sketch for staging and a painting for its brushwork. Preserve each assigned
contribution while giving the subject the new action and setting. When the
request changes a particular existing picture, identify the base, the affected
area, the new visible state and what must stay intact. A wording revision can
describe either kind of picture. Choose a documented service operation
that supports the intended work.

**Resolve the subject before writing the sentence.** Use a Studio name, alias,
role or slot to find the applicable definition, current state and references.
Leave that lookup in Studio. Identify the subject through a visible distinction,
an action or an unambiguous referent in a delivered image. Keep the same
description across related actions. For similar figures, make it clear whose
hand holds what, who looks at whom and which figure changes. Replacing names
with "Character A" and "Character B" still requires a visible way to tell them
apart. If identity matters and the name is all you have, recover the source or
ask for the missing distinction. Guessing from the name can redesign the subject.

For example, if two couriers exchange a parcel, "The courier in the striped
cap holds the parcel out to the taller courier, who takes it with both hands"
connects the hands to the right people when those distinctions are visible.
Use the established distinctions even if the figures swap places.

**Assign each input its job.** Inspect the actual attachments in delivery
order. When prose carries the assignment, connect each image or visible area
to its subject and contribution. Count the images the model receives. A
single image can show several studies of the same subject. A position in
the source locates evidence and leaves placement in the new frame open
unless the framing or layout is also assigned. Resolve conflicts in the
resulting picture, such as taking a pose from
one figure while retaining another's coat. Leave unused reference properties
open unless the request fixes them. For an insert, specify what moves where
and how its scale, perspective, contact, occlusion and light fit the base.

**Write the moment.** Lead with the requested result. Connect the setting,
subject and action, then add the distinctions and constraints the combination
still needs. Express a story premise through its effect here when the premise
alone would leave the performance unclear. For example, a chosen reaction
to a familiar voice off screen can read "She pauses mid-step, one ear
turned toward the doorway." Keep the speaker outside the frame if required.
Let the intended use guide legibility, crop or space for copy when relevant. Preserve a detailed brief.
Develop open details within delegation, without letting incidental props,
secondary figures or a sample's style become new requirements.

Synthetic examples. Studio calls a particular otter "Mira". The design is
a russet otter with a pale chin and a double row of brass buttons on a green
coat. A study shows the requested reaching pose and view. The commission is
one otter retrieving a ticket from under a station bench.

- **A portrait in a new scene.** "Draw the otter from Image 1 in the same
  green coat, crouching to reach a ticket under a station bench." The portrait
  supplies the design. The new action replaces the portrait pose.
- **A separate pose study.** If the study is also supplied, add "Match the
  reaching pose and low, tight side view in Image 2." If both studies already
  appear in one image, use "Take the otter's appearance and coat from the
  figure on the left of Image 1, and the reaching pose and low, tight side
  view from the figure on the right." Keep the same single action and setting.
- **Only the pose study reaches the model.** "A russet otter with a pale chin
  wears a green coat with two rows of brass buttons. Show the otter reaching
  under a station bench for a ticket, matching the pose and low, tight side
  view in Image 1." Supply the missing design even if its portrait was first
  in Studio.
- **Text alone.** Keep that design and action. Replace the unavailable study
  with its relevant construction, for example "Seen close from the side at
  floor level, the otter crouches against the bench, one arm extended under
  the seat, fingertips just short of the ticket." Use only details supported
  by the actual study or chosen within scope.
- **Edit a finished picture instead.** "In Image 1, replace only the reaching
  otter's coat with the green coat from Image 2. Fit the sleeve to the extended
  arm and match the shadow under the seat. Preserve the face, pose, ticket,
  bench, lighting and crop." The second image supplies clothing alone.
- **Requested lettering.** `Print exactly "MIRA" in the center of the ticket.`
  Keep requested copy verbatim and specify its placement and treatment as
  needed. Identify the subject independently. A documented model
  trigger or explicitly required prompt phrase also has its own reason to
  appear. A Studio name alone supplies neither.

**Read the resolved instruction.** Could someone given just these attachments,
fields and words identify each subject, assign every action and distinguish
what changes from what stays? Would renaming the Studio record alone change
the visual instructions? If so, resolve the dependency unless the name has
its own intended use. Check literal readings
of ambiguous words in context. A framing note can become "viewed from floor
level" and a color note can become "pale fur around the mouth". Retain actual
objects when requested. Review the result against the sources at the intended
scale. On a focused retry, carry forward the continuing requirements and
vary one plausible cause of the observed gap at a time, then check the
whole result again. A successful submission alone says nothing about fidelity.

## Apply sources to this candidate

Identify which source or source portion applies to each subject and retained
requirement. Keep the complete source available for context while applying the
portions that govern this work. An identity application carries its adopted
character properties; the current construction chooses how to depict them.
A full-body source can support a close view, and one rendered example can
support another presentation within its assigned scope.

When the work adopts a source change, update its current application and keep
the original available for comparison. Read the actual definitions and their
allowed scope. Identifying the applied material leaves its meaning and
suitability to the author. Compose the actual input through
[input composition](production-direction.md#carry-the-chosen-depiction-into-the-input):
selected media can carry whole design and bodily relationships; prose supplies
the contribution the combined input still needs. Keep source scope decisions
with these applications and derive target conditions from their actual authority.

For a deliberate adaptation, retain the adapted actual content separately
from its original and select it for the intended use. Preserve the original's
applicable requirements and authority. Both versions remain available for
comparison, with a clear current application.

An explicitly commissioned supporting setting, background or similar artifact
can contain no depicted character. That choice comes from the current request.
Open character work proceeds through its character definition. Develop the
request, subjects and source applications progressively, and resolve those
needed for the completed candidate before delivery.

## Compose or amend actual content

Choose the operation from the current request and the relationships it retains
or reopens. Composition develops an actual candidate from the current request
and source applications, revising its provisional means and wording as needed.
An earlier candidate can remain available as comparison without supplying the
new candidate's current choices. Amendment starts from the actual baseline
content and its authorized preservation scope. A request to retain literal
wording applies to that wording in either operation.

[Write the revised image](#write-the-revised-image) from the current request.
Apply that change and its necessary consequences to the actual candidate.
Retain the baseline choices within the current edit's preservation scope, and
update the applicable source selections as the depiction changes. Acquired
originals and the baseline retain their historical content. The current
applications and requirements identify what contributes to this candidate.

Express the current result directly. Reuse suitable wording and replace the
affected descriptions, whether that takes one phrase or a complete rendition.
Editing the whole prompt does not expand the authorized change to its depicted
content. Choose the operation from the relationships retained or reconsidered;
[Revision contract](revision-contract.md#select-the-operation-from-the-request)
compares these scopes from the same baseline.

Keep one actual current candidate. Revise the affected prompt, references,
controls and documents there; derive any delivered copies from that content.
Recorded work uses [Edit recorded content](#edit-recorded-content) for exact
file changes and intermediate extraction.

## Write the revised image

On each revision, including a follow-up in conversation, read the current
request beside the complete existing input: text, supplied images and controls.
Establish the resulting picture before choosing replacement words. Where is
the viewer? What can be seen? What happens between the subjects? Preserve the
baseline's depicted choices within the edit scope, including action, expression,
degree, relationships and source contributions. For a wording cleanup, author
anew from that retained picture and the actual input contributions, recovering
its required choices before selecting phrases. Reuse passages that still carry
those choices. A literal or localized wording request retains the unaffected
wording at the scope the user specified.

Choose how the revised input carries that picture before drafting its prose.
An assigned, readable reference can continue to supply the whole chosen design,
outfit or pose. Its contribution survives through that image and its ordinary
assignment. Write what the revised scene still needs from text: events, changes,
relationships and distinctions the supplied material leaves unresolved. A
request to retain the supplied design is already carried by that assignment;
select a feature sentence for a further requirement it actually communicates. A reference assignment such as "Use Image 1 for the coat" states the
chosen contribution directly. General assertions that those assignments must
be respected add no further image choice; their authority is retained by the
work's source applications. Reusing the baseline's language depends on
whether it still contributes to this received input; preservation of the picture
does not by itself require preservation of its explanations.

Apply [input composition](production-direction.md#carry-the-chosen-depiction-into-the-input)
to the same decision during broader composition. Output dimensions, orientation,
result count and encoding use their supported request fields; prose describes
the composition within that canvas. A technical setting belongs in text when
that is the selected interface's actual input.

Write the instruction the image model will receive. A boundary in the brief can
determine *where the picture ends*. An earlier event can explain a visible
trace. A wardrobe decision can determine which collar shows above a blanket.
Describe the result in the frame. Keep a history, motive or comparison when
the requested artifact calls for the viewer to perceive it. Give an explicit
exclusion when it controls a consequential interpretation of this image.

Synthetic example. A full-length drawing of a violinist in a blue coat is
revised to show the bow hand at the end of a note. The revised prompt can read
"Close on the blue cuff and the bow hand. The fingers ease their pressure as
the last length of horsehair slips across the string." The cuff carries the
coat into the crop, and the contact makes the instant legible.

A hard review criterion governs the picture. Apply it where it has an effect.
Read each clause from the chosen viewpoint. What would an illustrator put
where because of it? An opaque foreground can cut across the subject of a
reference. Describe the portion in view and keep the full outfit in its
design record. When a clause recounts how the scene came about, try reading
the prompt without it. If the intended scene is already clear, its work is
done. If something is missing, develop that visible consequence at its place
in the composition. Use this test while writing the prompt itself.

For a saved wording edit, read the existing prompt, the applied brief and
criteria shown with it. The selected model card gives the supported wording,
parser, channels and vocabulary requirements. For a tag-based target, search
the actual revised wording and check the complete text and settings. For an
image assignment, keep its subject and visible contribution as you edit
around its markers. Change each selection at its existing owner.

Read the whole delivered input as someone seeing only that text and its
attachments. Reconstruct the picture it asks for, then compare it with the
commission. If a phrase needs the edit conversation to make sense, find its
effect on this image and write that, or leave the explanation in the work
record. Repair the actual prompt before handing it over.

## Compare actual candidates

An early picture comparison lives within the current work. Use separate
candidates when the requested alternatives need their own actual inputs.

When the user requests alternatives or a broad reconsideration, compare the actual
proposed constructions as they develop. Begin each
from the applicable request, character definitions and retained requirements.
Keep a candidate's authored choices open at that candidate's owner until their
contribution to the commission has been assessed. The comparison can include
unfinished candidates; develop them far enough to read the consequential
relationships without completing their incidental details.

Read each request and definition, then the complete inputs together: prompt
text, references, controls and selected documents all contribute to the
proposed result. Include other applied material and any comparison baseline.
A baseline remains comparison material or an amendment's starting content
according to the work's operation. Equal wording alone does not establish
equal source authority.

Judge what each complete construction makes the viewer
encounter and whether the common choices themselves serve the commission.
A shared planning note or repeated rationale supplies no comparison of actual
pictures. For broad reconsideration or requested alternatives, identify a
common authored choice that is narrowing the constructions under consideration.
Distinguish it from the request and adopted definitions. When that governing
choice remains open, construct an actual candidate that resolves it another
way before choosing among the resulting inputs. Follow the change through the
whole depiction so its consequences can be compared. The choice comes from
these candidates and this commission; it is not a fixed category to vary.
Develop the consequential question without enumerating every open detail.
Retain shared choices when the comparison supports their contribution to the
request. Select or present the candidates the task calls for, using their
realized differences and fit rather than their names or count.

A routine bounded amendment can proceed through its existing edit and
inspection. Recorded work can derive a comparison from its actual files under
[Compare recorded candidates](#compare-recorded-candidates).

## Inspect and deliver

Read the actual request, applied sources, subjects, retained requirements,
baseline and current content. Check the complete candidate through
[Review the complete input](production-direction.md#review-the-complete-input).
The author judges whether the construction and its actual wording satisfy
the commissioned result. A completed target-specific rendition follows the
selected target's grammar, required real vocabulary work and applicable
documents under [Prompt-only core](prompt-only-core.md).

Use the completed prompt as the source for every delivered copy, request
field and requested translation. When the user supplies completed wording for
translation, that wording is the source; its pictured choices are already set
within the requested translation scope. Translate its actual wording and relationships
after the rendition is settled, then compare that reading with the same text.
Preserve its full meaning, modifier scope, conditions, degree, negation and
ambiguity. A translation conveys this wording rather than composing another
version of the scene from the brief. A later prompt edit updates the affected
copies and translation from the changed source.

Present the completed result in the requested form. Use
[Inspect and export recorded content](#inspect-and-export-recorded-content)
when exporting a file or completing recorded work; a requested prompt package
uses the specialized exporter over that same candidate.

## Begin a recorded candidate

For an exported work file, saved artifact or executable request, preserve
the actual request in a UTF-8 file and acquire its source material. Apply
[Begin from the current request](#begin-from-the-current-request) to the
candidate's meaning and creative scope.

Begin a candidate with the available request and sources:

```bash
python scripts/authoring_work.py begin --operation compose --request request.txt \
  --source character=definition.md --application "character=character#" \
  --subject lead=character --out work.json
```

The files in this command contain this task's actual request and definition.
The application selects the definition's content; `lead` names the character
using it. Use the relevant number of subjects and source applications. The
command can also begin partially resolved work with only the material currently
available. `inspect` exposes the current content and selections. Add the next actual
choice through `context` as the work develops:

```bash
python scripts/authoring_work.py context work.json --source character=definition.md \
  --application "character=character#" --subject lead=character
```

## Record source applications

Record the source decisions from
[Apply sources to this candidate](#apply-sources-to-this-candidate) in the
existing acquired basis.

The source catalog retains acquired material. `basis.applications` owns which
parts are active for this candidate. Each application selects a source and a
JSON Pointer; an empty pointer selects the complete source. Text and binary
sources use the empty pointer. A JSON source can select one exact value with
an RFC6901 pointer, as in `--application "design=source#/definition"`.

Use `--subject SUBJECT=APP[,APP...]` to associate a character with its concrete
source applications. Use `--requirement APP` for a source application that
carries a retained requirement.

Use `context --remove-application APP` or `--remove-subject SUBJECT` to update
those current assignments. Keep subject and requirement references consistent
within the same update. The acquired source catalog remains available for
comparison and later selection. Repeated `--requirement APP` arguments replace
the current requirement selection; its actual ID list can also be edited in
the basis when clearing that selection within authority.

For saved Production work, `inspect-inputs` reports
`AUTHORING_WORK_MISMATCH` with cause `protected-requirement-changed` when a
retained protected requirement differs from the current task criterion.
`expected` and `actual` show those complete values. `repair_owner` identifies
the basis's `/requirements`, `/applications/<ID>` and acquired source selection;
`current_criterion_owner` locates the editable criterion. The report supplies
`authoring_work.py context --help` and a `context_edit` prefix selecting the
basis with `--basis-only`, plus source, application and requirement arguments.
Restore a still-binding criterion, or use an actual instruction
authorizing change to acquire the current requirement sources and select the
complete intended requirement set with repeated `--requirement APP`. Then
inspect the same draft again. The author chooses that scope; inspection changes
no source, selection, saved history or authority, and a context update retains
the acquired source catalog without granting execution authority.
Execution grants keep their own
[protected-criteria scope](production-permissions.md#protected-criteria-across-runs).

Capture a changed source and update its application when the work adopts
that change. The owner checks source hashes and pointers against the acquired
content; a successful binding establishes which material is applied.

For a deliberate adaptation, acquire the adapted actual text or JSON under a
separate source ID and select that source for its intended use. Retain the
original in the acquired catalog with its applicable requirements and authority.
This keeps both the original material and the authored adaptation available for
comparison, with an explicit current application.

The default `focus` is `character`. For an explicitly commissioned supporting
setting, background or similar artifact, select `--focus supporting-setting`
from that request. That work can contain no depicted character. This choice
records the artifact being commissioned; open character work proceeds through
its character definition. `check` and `export` require the current request and,
for character work, subjects linked to applied source content. Beginning and
inspecting work allow these choices to develop progressively.

## Edit recorded content

Use the selected `compose` or `amend` operation from
[Compose or amend actual content](#compose-or-amend-actual-content).
Import actual supplied or already-authored wording with `--prompt FILE`, an
applicable negative with `--negative FILE`, or existing JSON content with
`--content FILE`. For new model-facing wording, use the returned input-selection
task and author from its actual received input. Character definitions and other
content continue at their existing selected owners.

`amend` starts from the actual baseline content supplied with `--baseline FILE`.
For an existing authoring work, extract its actual content to obtain that file:

```bash
python scripts/authoring_work.py extract previous-work.json --pointer '' --out baseline.json
python scripts/authoring_work.py begin --operation amend --request request.txt \
  --baseline baseline.json --source character=definition.md \
  --application "character=character#" --subject lead=character --out work.json
```

Edit `content` in the work file, or use the commands that update that same owner:

```bash
python scripts/authoring_work.py edit work.json --operation add --pointer /prompt --text-file prompt.txt
python scripts/authoring_work.py edit work.json --operation add --pointer /documents --value-file documents.json
python scripts/authoring_work.py replace-text work.json --pointer /prompt --old-file selected-text.txt --new-file replacement.txt
```

Choose `add`, `replace` or `remove` for the actual JSON operation; `replace` is
the default. `add` and `replace` take exact UTF-8 text with `--text-file` or a
JSON value with `--value-file`. `remove` takes no value. The selected value and
its enclosing structure determine the operation's effect; other values retain
their contents. `replace-text` changes the selected text within the
current string. The owner derives the difference from the actual baseline and
current content. Keep one actual content owner; extract its bytes when another
tool needs an intermediate text or JSON file.

`context`, `edit` and `replace-text` own the existing work file through
`execution_contract.file_lock` before reading its current bytes and through
publication of the edit. On a saved basis this coordinates with Production
`acquire-source` on the same file. This scope covers those cooperating
mutations; unrelated editors and commands have their own concurrency behavior.

Use `extract` for the actual editable source or an unfinished baseline:

```bash
python scripts/authoring_work.py extract work.json --pointer /prompt --out authored-prompt.txt
```

It reads the actual current value while allowing unfinished context, and reports
`state: intermediate`. Continue the investigation or edit from those exact bytes,
then use the completed export when delivering the final prompt. For
vocabulary lookup and settlement, use the input builder’s resolved text files
so the binding names the actual model-facing wording.

## Compare recorded candidates

For recorded alternatives, derive their shared view from the actual files.
Apply [Compare actual candidates](#compare-actual-candidates) to judge the
construction and the meaningful consequences of its differences.

```bash
python scripts/authoring_work.py compare work-a.json work-b.json --out comparison.json
```

Supply the works being considered. The operation reads their actual current
values without editing them. It resolves each request, selected subject
definition and requirement, the complete candidate content, other applied
material, and any comparison baseline.

The report's `common` and `differences` derive equal and differing values at
JSON Pointers within each candidate's `view`. Objects and arrays retain their
actual relationships, and an absent value is distinct from `null`. Applied
material outside subject and requirement assignments appears under
`other_applications`. Its shared values can reveal an organizing choice that
all candidates have already selected. Source pointers, original digests and
provenance remain visible alongside the selected values; equal wording alone
does not establish equal source authority. Unapplied catalog material remains
at its acquired owner.

The report is derived working material with `state: intermediate`. It neither
completes the inputs nor judges artistic significance. Its `work_digest` values
identify the JSON works read, and `baseline_changes` exposes each actual change
against an available baseline. Continue through the original work files and
refresh the comparison after relevant edits. The report supplies no second
editable candidate, required rationale field or creative-quality gate. A
routine bounded amendment can proceed through its existing edit and inspection
operations.

## Inspect and export recorded content

Inspect the actual work and complete its current input checks:

```bash
python scripts/authoring_work.py inspect work.json
python scripts/authoring_work.py check work.json
python scripts/authoring_work.py export work.json --pointer /prompt --out prompt.txt
```

Inspection exposes the request, applied sources, subjects, retained
requirements, baseline, current content and derived difference. The scripts
check content, source bindings and structural relationships. Apply
[Inspect and deliver](#inspect-and-deliver) to judge and deliver the same
candidate. For a revision, [Revision contract](revision-contract.md) inspects
that work and its declared authority.

Export the requested pointer from the current candidate. A string exports as
its exact UTF-8 text; structured content exports as JSON. A completed `/prompt`
or `/negative` export checks the candidate's whole prompt input through
[Prompt-only core](prompt-only-core.md), including its selected target's grammar,
required real vocabulary work and selected documents. For an explicit pack
runtime, give `--state-file`, `--cache-dir` and `--managed-root` together, with
repeatable `--pack-root` for additional roots. Present the completed result in
the requested form. The specialized exporter reads the same work when a prompt
package is requested.

## Save or execute the same work

For saving or execution, use [Production authoring](production-authoring.md).
`draft-inputs --operation compose|amend` exposes the same authoring work through
the Studio's editable choices. Supply a changed commission with
`--request-file FILE`. Continuing the same commission can use its saved request.
The registered work goal names the task for navigation; the actual request is
retained for production and review. Source applications determine the active
sources projected into the saved task.

The Studio stores the acquired basis in `work-basis.json` and the actual
candidate in `choices.json` with its selected editable files. `context.json`
records those locations. Acquire or update the request and source material
through the same context command, selecting the basis file explicitly:

```bash
python scripts/authoring_work.py context STUDIO/work/draft/work-basis.json --basis-only \
  --request request.txt --source character=definition.md \
  --application "character=character#" --subject lead=character
```

This changes the acquired basis and derives its hashes while retaining the
candidate's editing sources. Use the Studio's `inspect-inputs --choices FILE`
to inspect their combined current work. `draft-inputs --apply-source ID` can
apply an already acquired source when starting a saved branch. Use this same
acquisition and application operation for a separately authored adaptation.

The saved choices also retain the current authoring stage. Use
`production_workflow.py stage-inputs --root STUDIO --choices work/draft/choices.json --stage STAGE`
to select `definition`, `depiction`, `rendition` or `prepare` as described in
[Read the current stage](production-workflow.md#read-the-current-stage).
Continue these same source files and actual candidate at every stage. A new
stage changes required knowledge and current editing guidance; it neither
replaces the acquired basis nor grants a completed judgment. After compaction,
inspect the saved choices and read the current stage's originals again before
continuing its decisions.

Use the Studio's [current-work comparison](production-authoring.md#keep-branches-and-reopen-completed-work)
to read several saved editable candidates through this same owner:

```bash
python scripts/production_workflow.py compare-inputs --root STUDIO \
  --choices work/first-draft/choices.json --choices work/second-draft/choices.json
```

It resolves the current delivery and selected documents, including task-local
definition edits, before calling the common comparison. The intermediate view
keeps the source choices and saved history intact.

When the compiler materializes a JSON sub-selection, the compiled task source's
`path` names the selected JSON. Its derived `origin: {path, sha256}` identifies
the complete acquired original. The source's `applications` is the public
selection contract, derived from the common basis: each entry contains its
`id`, original JSON `pointer`, assigned `subjects` and `requirement` boolean.
The projector orders applications by application ID and assigned subjects by
subject ID. These derived orders remain stable when the basis is saved and read
again. One application produces its value itself; several produce an array of
their values in that canonical application order. An authored sequence remains
an array within the selected source value.

The snapshot checks the complete original's hash and verifies the ordered
applications and projected content against the acquired basis. Acquiring an exported
task restores each application's pointer, subject assignments and requirement
individually. Two characters using different parts of one original therefore
retain their separate applications. Canonical identity metadata keeps the
authority of its adopted definition. The compiler derives these files and
bindings; update the common applications or acquire changed material through
the context command.

For a task-local definition derived from the currently selected Production
Specification, `source.definition_owner` identifies
`{document: "production_spec", subject_id: ID}`. The compiler derives this
relationship so that task reacquisition restores the actual editable subject.
Changes to that subject's identity or its removal update the applied definition
and subject relationships. A composition that retains an earlier definition
as independent acquired material uses that source's ownership. Canonical and
external definitions likewise keep their own owners.

Save the actual authored revision or prepare its exact model input. Follow
[Production workflow](production-workflow.md) for the requested operation and
its completion. Previous revisions retain their requests, source evidence and
results; the current candidate receives the choices selected for this work.

A public ProductionTask selects the acquired basis with `work_basis`, a path to
that actual basis JSON. The input compiler supplies this path for normal saved
work. When authoring a task directly, acquire its basis through the same core
commands and extract its actual basis:

```bash
python scripts/authoring_work.py extract work.json --basis --out STUDIO/work/basis.json
```

Select `work/basis.json` as the task's `work_basis`. This extraction is an
intermediate artifact. Draft inspection allows unfinished context;
completed checks, saving and preparation require the actual request, applicable
character definitions and consistent applications. They capture the current
delivery and selected documents, then check the task sources and current
Production Specification against those acquired selections. Correct a missing
request or definition at its owner; correct a differing application or document
at the actual selection that owns it.

The editable structure follows
[`authoring-work.schema.json`](../../schemas/authoring/authoring-work.schema.json).
Use `python scripts/authoring_work.py --help` and a command's `--help` for its
exact arguments and diagnostics.

[`test_authoring_work.py`](../../scripts/test_authoring_work.py) exercises actual
composition, exact changes, source selection and completed candidate export.
