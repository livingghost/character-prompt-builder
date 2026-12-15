# Prompt Writing Guide Runtime

## Activation

Use this runtime when a final prompt is rendered as portable text or for a named model or interface, or when the user asks about any of these:

- prompt order
- comma-separated tags
- parentheses, square brackets, and explicit weights
- LoRA strength
- negative-prompt handling
- Textual Inversion
- prompt-length pressure
- controlled comparison of one term

Resolve the rendition at the scope requested. An exact model or interface uses
its active record and one adapter; an external target can use acquired provider
evidence while recording a missing catalog definition. A family-oriented text
draft uses the applicable family guidance and keeps checkpoint and execution
choices open. A portable prompt uses interface-neutral guidance. Preserve the
depiction through each of these scopes.

## Resolve the active guide

Each model family reads a prompt its own way: rating terms, multi-word tag spellings, working weights, and the blocks of a rendition and their order all differ. A rule proven on one family and handed to another can change the request without the intended effect.

Select the model; the script derives its writing guidance from the record's
`prompt_input`, `prompt_style`, ordering and applicable family knowledge.
The author does not first classify the model as prose-only, tags-only or mixed.
Ordinary selected-model route reading and `draft-inputs` deliver this guidance.
Inspect it directly in one step:

```bash
python scripts/prompt_dialect.py --model <model-id>
```

It returns:

- `prompt_authoring`, with composition instructions, preferred and available
  wording, vocabulary work and the known text-surface status;
- the original input declaration, forms, vocabulary IDs and basis;
- that family's tag grammar, block order, and quality, rating, period, and inert vocabulary;
- the guide sections that apply, and the sections withheld because they belong to another family;
- the record's own recommended text, parameters, and sizes.

Follow `prompt_authoring.composition` and its vocabulary action. The script
retains the declared natural-language and structured-caption forms, tag
vocabulary and any documented combination without treating an authoring
preference as an exhaustive capability list. Unknown forms are reported as
unknown and do not require a classification decision before writing or
finalizing text. A declared absent text surface still rejects a text request.
`--list` names available families; `--dialect <id>` supplies a family's guidance
for inspection or a family-oriented text draft. A requested tag rendition still
uses the actual dictionary search described in [Vocabulary](prompt-vocabulary.md).
Family guidance establishes no individual model's input contract or execution
readiness. An unlisted external target uses its acquired identity and interface
evidence through the ordinary model-file or external-target selection. Missing
form metadata produces unspecified writing guidance; it neither certifies nor
rejects a prose, tag or mixed rendition. Reading a family section supplies no
unsupported parser syntax.

Add a family by adding a dialect entry with its sources; the scripts stay unchanged. Its regression test is `scripts/prompt_dialect_smoke_test.py`. `schemas/prompt-dialect.schema.json` validates the dialect resource, and `schemas/prompt-writing-guide.schema.json` validates the guide.

Read the complete `guide.universal` and `guide.dialect` sections returned by the
resolver before writing the final model-facing rendition. The `withheld` list
identifies sections for other families and needs
no further read for this rendition. The selected model report also supplies its
guidance card; catalog execution fields need inspection when the requested
handoff or execution uses them. Reuse complete applicable guidance already read
in the current context.

Resolve the guide on its own through the same explicit pack state when its
resource is needed for direct inspection:

```bash
python scripts/pack_cli.py resource prompt-writing-guide
```

When reading the resource directly, read its universal sections and the complete
sections belonging to the selected family. When no enabled pack binds a guide,
continue under the selected adapter and exact model or provider evidence.

## Interface rendition

For tag-based generation, read the source material as the author. Resolve names
into visible traits and relationships. Compose the complete positive and negative
text and choose native controls for text-to-image. With no selected treatment, use
the operation-only declaration. A subject, mood or generic artifact type alone
leaves medium, rendering techniques and motion notation to the model. Develop
the intended picture from the commission and chosen sources, using subject,
action, composition, lighting and visible detail as the picture calls for.
Express its selected contributions through the actual images, fields and text.

Use a separate rendering declaration when the user's request or an applied
adopted source selects the treatment. Quote the instruction that selects it and
bind the actual positive prompt occurrence. Record the user as chooser when the
request makes the selection directly. The author chooses how to express that
treatment in tags. Treat a model card's style block as ordering for an explicitly
selected treatment. Choose the intended dictionary sense when one spelling
can describe a physical object or a technique.

Keep each complete model recommendation in its designated channel. That complete
occurrence supplies the rendering terms inside it. A repeated rendering term
elsewhere in the positive needs its own basis, including in a differently
weighted clause. The negative uses its ordinary evidence and syntax contract.

[Production direction](production-direction.md#choose-the-expression) owns the
depiction and its ongoing construction judgment. Use this guide to carry that
meaning into the actual interface, including during revision. Interface
evidence can expose a wording problem or a consequential limitation; resolve
the affected question within that same direction and authorized scope.

For an exact target, select the interface, its catalog record or acquired
external contract, and one adapter. A family-oriented draft uses that family's
supported common wording; model-specific recommendations stay with an exact
selection. A portable rendition keeps interface-neutral wording while the
target remains open. For a catalog target,
resolve service weighting through [Explicit Prompt Weighting](prompt-weighting.md)
and its family through `scripts/prompt_dialect.py --model <model-id>`.
An external target uses only parser behavior its evidence supports. Rules for
another family stay unapplied.

Honor an explicitly requested input form within the target's evidenced capabilities.
When the request leaves the form open, choose supported tags, prose or a mixture
according to the meaning the picture needs. A tag-oriented model is not thereby
restricted to tags when its input contract also supports natural language.
Preserve the depiction, hierarchy, visible scope and necessary identity and
construction detail through the selected input's media, fields and text. Apply
parser-specific separators, attention syntax, LoRA notation, negative transport,
embeddings or editor shortcuts only when the active interface supports that
exact behavior.

Investigate unresolved wording through the catalog, vocabulary or relevant
source. For a tag-based rendition, use the mandatory search in
[Vocabulary](prompt-vocabulary.md#select-wording-for-a-tag-based-model) for its
actual positive and negative terms. Reading a dictionary or knowing a term
does not replace that search. Inspect candidate definitions, usage notes and
the selected model's evidence. Prefer existing vocabulary, including a close
synonym, when it preserves the intended meaning, scope and degree. Retain an
authored phrase when available terms would lose or change a requirement and
the selected input supports that wording. In a supported mixed rendition,
necessary prose can supplement tags; dictionary absence does not require
discarding that meaning. An explicit tags-only request keeps its exclusive form.
Descriptive input needs no invented terminology investigation when its sources
already suffice.

Search results and guide examples supply candidates and grammar demonstrations.
Membership establishes wording evidence rather than image correctness or
learned effectiveness. Integrate useful wording at its selected scope; a source
or populated field needs no separate clause when its meaning is already carried
by the received input.

The Skill-using agent decides which rules are relevant. The exact model or provider contract decides what the interface can receive. The guide governs rendition; image intent and visual authority remain with their owning plans.

### Choose terms for their intended visual sense

Apply the distinction between established facts, current appearance, model
input and returned evidence in
[Production direction](production-direction.md#translate-established-facts-into-the-current-appearance).
In the prompt, words such as `child`, `adult`, `young`, `old`, `student`,
`patient`, `athlete` and `royal` can function as appearance controls. Select the
visual sense required for the depiction under the actual target's evidence;
their everyday meaning is not a declaration of canonical age, health, history
or social role. A term is neither proof of those facts nor a substitute for the
particular face, body, costume, action or arrangement that the image needs.

When target evidence and observations support a term for the wanted appearance,
keep that sense explicit where ambiguity matters. For example, using `child`
to influence youthful proportions does not change a canonical adult's age, and
it does not by itself specify shoulder width, muscle mass or limb length.
Likewise, an adult age in the source does not settle the requested visible
proportions. Preserve the adopted appearance and any authorized variation,
then use specific features or selected references to convey it. Dictionary
membership alone does not establish a model's response.

This distinction between biography and appearance does not decide content
permission. Apply the host's rules to the depicted age, appearance and context;
a canonical adult label cannot authorize a sexualized childlike depiction.
Appearance terminology and alternate renderings must not bypass that boundary.

Add or remove feature terms to refine the visible construction and reduce
unwanted influence or conflict. This does not add or erase underlying
canonical attributes. A negative such as `bodybuilder` can suppress an
unwanted degree of shoulder and chest mass; it makes no claim about the
character's profession or exercise history. Select negatives for the current
goal and observed failure, within the supported channel and scope.

Natural language can also require appearance vocabulary and degree. Terms
such as `childlike facial proportions`, `youthful face`, `mature facial
structure`, `lightly muscular` and `narrow shoulders` describe a selected
visual sense. Bind them to the subject, part and comparison that matter:
"Keep the torso lightly muscular, with narrower shoulders and less chest
bulk than the reference. Retain the same head-to-body ratio and facial identity."
Use a supported direct negation or integrated negative for a necessary
exclusion when no separate negative field exists. Do not invent that field or
require every exclusion to be rewritten positively.

Keep parser rules with [Explicit prompt weighting](prompt-weighting.md).
Changing a term's weight changes its conditioning influence, not a canonical
attribute value. Judge the returned appearance; a changed word or valid
weight expression is no evidence that the requested change succeeded.

### Carry the construction into supported means

Transfer the intended picture, not the surface form of another model's prompt.
A prose instruction can bind an actor, action, location, condition and degree
in one sentence. A list of individually relevant tags may leave those relations
unbound. Conversely, a model's learned compact term can express a useful visual
construction more directly than an explanation. Resolve the actual target's
behavior through its evidence and inspect the generated image.

Before rendition, distinguish the requirements that must survive from the
chosen means that can change. The request's subject, required copy, intended
effect and adopted design remain applicable as requirements, even when a target
cannot realize them all. A particular layout, lighting device or verbal
formulation may be an agent-selected means. Change an open means when target
evidence requires it. Keep an exact requirement unresolved when no available
method can satisfy it; wording alone cannot remove that limitation.
The [visual construction reference](../finishing-layers-specification.md)
supplies relationships to consider while making that choice. Select the actual
carriers before deciding what text must contribute. An assigned readable image
can carry connected design or a whole scene; native controls carry the selected
information their interface supports. When a source is available only to the
author, express its necessary contribution through received text or other
usable controls, including the details and relationships a faithful recreation
requires.

| Construction to preserve | Rendition question |
| --- | --- |
| A recognizable subject in a new situation | Which appearance is carried by delivered media, and what must text or supported controls add? Does the target support that reference operation? |
| A gesture or interaction | Does the received input express who acts on what? Naming participants and objects can leave the relationship open. Supply a supported phrase or conditioning method where it needs one. |
| A hierarchy of large shapes, light and detail | Which carriers convey the selected contrast, spacing and focal relationship? A mood or quality label alone does not establish that organization. |
| Interlocking bodies, lettering, objects or graphic marks | Which form covers which at the consequential crossing, with what opacity and extent? Express the relation through the actual images or other supported means; a generic overlap or foreground term can leave it unresolved. |
| A designed object with a function | Which shape, attachment, contact or in-use evidence makes the function visible, and how is it carried by the input? Preserve that construction rather than reducing the design to its theme name. |
| Several views or multiple subjects | Can this target bind the views and subjects coherently in one request? Use supported regional controls or actual separate operations when required and available. |
| Exact readable copy | Can the available image, text or composition operation preserve the required spelling, script, size and placement? Preserve the copy and choose an evidenced text or composition operation when needed. |

For finished production artwork, use one depicted character per generation as the
default for a tag-only rendition when the result must preserve individual
identity, wardrobe, expression, action ownership or their relationships. This
is an authoring and model-selection baseline, not a claim that every tag target
fails with every group. A target with evidenced per-subject or spatial controls
can support a different choice.

Multiple characters remain available for explicitly selected composition or
pose exploration. Declare that exploratory purpose before generation and review
the result for useful layout, silhouette, gesture or interaction evidence. Do
not treat an exploratory result as final identity evidence or as proof that the
commissioned multi-character scene was rendered correctly.

For finished multi-character artwork, prefer an interface with evidenced
relational or spatial control, or use separate generation, compositing or
regional editing operations. Natural-language input can express actor, action
and relationships together and is a candidate capability; it does not guarantee
correct identity assignment, anatomy or instruction following. Review the
actual result in every case.

A tag rendition selects visual concepts using the dictionary's recorded meanings
and usage, with the target's vocabulary and ordering. Interpret a source in its
whole context and selected scope, including the relationships that make its
contribution recognizable. Choose a compatible combination of tags, delivered
media and supported controls that carries the selected effect within the target's
ability. A faithful whole-image recreation can depend on large-form relationships,
color and value treatment, density, movement, viewpoint, surface and content.
An author-only source needs its selected contribution conveyed in usable input.
This is a new rendition of the picture, not a sentence-by-sentence conversion of
a descriptive prompt. More tags do not necessarily preserve more meaning;
conflicting concepts, dilution and unbound attributes can move the whole result
away from the source.

Separate the depicted content from the checkpoint's learned controls. Subject,
action, viewpoint, material, light and color terms describe the selected picture.
Quality, aesthetic, period, rating and dataset controls can condition a different
part of its learned distribution; they do not supply a missing composition or
set output pixels. Select them for the intended treatment and exact version.
A quality ladder supplies alternatives, not a requirement to stack every band;
a period label refers to that model's corpus grouping, not the current date.
Use the selected dialect's evidence and scoped guide to decide which controls
contribute, and leave an unneeded category unfilled.

Training-caption order, a publisher's example and a reusable recommended prefix
are different evidence. Preserve the exact target's documented groups where
applicable, then keep related content together under the selected encoder and
parser. Neither a quality-first family baseline nor a training order proves a
single optimal sequence for every picture. During a comparison, hold order fixed
unless placement is the change being investigated.

Use the available vocabulary to suggest a construction at the precision it can
support. A perspective or motion term can influence a whole picture without
specifying every limb; a palette or lighting term can influence its treatment
without assigning each color to a precise region. Keep remaining uncertainty
explicit in the handoff. In a tags-only rendition, do not append prose instructions
or disguise them as comma-separated pseudo-tags. In a supported mixed rendition,
keep a necessary authored phrase where it carries a relationship or distinction
that the tags would lose. Group related concepts where the combined input needs
them so the selected subject, action, setting and treatment remain intelligible;
the phrase need not be a final line after every tag. Use weights through the
selected parser to adjust a concept's influence. An unlisted tag or parser token remains available under
the selected input form and parser; the dictionary is not a whitelist. Quality prefixes,
negative stacks and parser syntax retain their exact model and interface scope.

If a requested detail is beyond the selected tag input and the other available
carriers, retain it in the source specification and say what the rendition
approximates or cannot control. A useful approximation should still pursue the
selected visual effect; it need not retreat to an ordinary unobscured character
portrait. Offer another
production method only when it serves an unmet requirement and its actual
availability is established. An optional alternative does not silently replace
a requested tag prompt, and a proposed later operation is not completed work.
Natural-language direction may be a complete rendition or a necessary part of
a supported mixed input. Preserve the full requirement at its source when
neither available terms nor supported prose or controls can express it.

Treat reference images, regional conditioning, masks, pose controls, embeddings
and composition tools as actual capabilities with separate contracts. A model
family name supplies none of them. When a target has no suitable reference
input, a text description may carry recognizable features, but it does not
establish the same identity fidelity as an observed reference-conditioned
result. Record the actual input and assess that limitation against the task.

Readable text and integrated lettering can require different production
methods. Typesetting can preserve an exact message placed on the image surface.
It does not by itself create a character's contact with a letter, lettering
wrapped around a curved object, or a sign's physical light and occlusion.
Choose a supported operation that preserves the selected relationship, then
inspect the complete assembled result. Keep the exact copy at its owner and
record any separately executed generation, editing or composition. A proposed
later step is unfinished work, not a successful rendition. Do not remove fixed
copy or relabel decorative pseudo-lettering as the requested text to fit a
target's weakness.

Read compact wording for its effect on the complete construction. When wording
must carry a relation, choose terms that communicate it. For example, a
monochrome figure against a colored graphic field needs the treatments to
remain in their assigned regions. Global color and monochrome terms can compete
without expressing that division. A group thrusting from depth needs near and
far figures, overlap and a shared direction; a group tag plus a foreshortening
tag leaves those relations open. A small rider on a thick, compressed vehicle
needs their scale contrast, not a global cute treatment that makes both equally
small. Use searched terms for the parts they actually name and a supported
phrase or control for the unresolved relation. Check the entire resulting
picture, including any default framing or treatment that those terms introduce.
When a crossing organizes the picture, preserve its specific parties and degree
through rendition. An opaque mark across a body, an outlined word behind it and
a pattern printed on clothing are different constructions. Dictionary terms
for their parts do not establish that a particular target can bind the relation;
use supported phrasing or controls and inspect the returned image. A readability
repair must retain the commissioned construction or acknowledge the changed
relationship.

Keep a model's weak text handling separate from its visual vocabulary. A
tag-oriented model may express an extreme crop, grouped dark masses, floating
objects, colored rim light or a drawn surface without reliably forming a
specific sentence. Preserve those expressive choices when resolving the text
method. Equally, substituting an empty rectangle for lettering that supports a
body loses a spatial relationship, even if the rectangle is reserved for later
copy. Plan the actual image, glyph shape, support and final assembly together
when that relationship is required. These are construction questions, not
claims that any named checkpoint or unverified control can execute them.

A picture made by a different engine establishes only that engine's response
to its exact input. Its ability to interpret a tag sequence or additional prose
cannot validate the target checkpoint's vocabulary response, binding, text,
negative handling or reference support. Do not count such images or their
similarity scores as target-model results. When a cross-engine illustration is
useful and authorized, retain its exact input, actual engine and separate
purpose. Target-specific generation remains untested until that target runs.

## Describe the intended result first

Apply [Write visual instructions](authoring-work.md#write-visual-instructions)
when composing prose from a brief, reference images or an existing scene.
Distinguish the words that identify a record to the author from those that
identify a figure or a change in the delivered image.

Lead a prose rendition with the artifact or edit and its desired result, then
supply the situation and distinctions the received input needs. An assigned
image can carry a whole scene, action, appearance and connected relationships
within its scope; supported native controls can also carry selected information.
The receiving model has the delivered input; the agent's conversation and source
records are separate knowledge. Supply the premises selected through
[Production direction](production-direction.md#choose-the-expression) where
they make dependent instructions intelligible. Narrative or emotional intent
can guide the current performance, including subtlety or a requested double
reading. Keep authoring conclusions beyond this depiction at their owners.
A tag interface retains its evidenced hierarchy and uses supported terms and
channels for the closest available realization. Keep requirements beyond that
input's control in the handoff under the adaptation procedure above; do not
translate source notes into additional image tasks.

Write direct instructions for the result using
[input composition](production-direction.md#carry-the-chosen-depiction-into-the-input).
Choose each passage for the contribution the picture still needs from prose:
for example, an image assignment, a new situation, a requested change or a
needed distinction. Keep source analysis, selection commentary and routine
confidence qualifiers in the authoring context. Deliver a source assignment,
condition or uncertainty when it changes the intended result or resolves how
the model should use its actual references.

Use the direct name of an activity, state or relationship when it carries the
intended meaning. A useful concept can carry a connected visual construction:
`selfie` relates subject and camera, `foreshortening` relates near and far form,
and `translucent glass` relates a material to transmitted light. Understand that
construction before choosing its wording. A familiar term can be more suitable
than a detailed physical explanation, while a broad label can leave the central
action unresolved. "Holding a tool" does not preserve "passing a tool to a
colleague." Keep the latter relationship through a phrase or supported tag
combination when one dictionary entry cannot express it.

Select concepts the prose needs, and retain the desired appearance's
distinguishing choices through the full input. A glass bird, a bird inside a
glass vessel and a bird-shaped reflection require different constructions
despite sharing nouns. Material, viewpoint,
performance and finish words can work together; they are not independent
slots to maximize. Add wording when the combined input needs a meaningful
distinction, an explicit fine requirement or an evidenced target weakness. A
faithful recreation can require many such distinctions. Ordinary consequences
of a selected concept need no separate clause unless the intended result
depends on controlling them.

Keep each word's contribution at its own scope while combining it with the
others. Clothing state and visible extent are different choices. An emphasized
feature can remain in a detailed surrounding scene; emphasis does not select
one depth-of-field treatment. A reciprocated action specifies the participants'
involvement, while their exact orientation is a staging choice. Develop the
combination that carries the picture, including a needed relation or degree
when a compact term leaves it open.

Use the dictionary to discover related concepts as well as canonical spellings
and close synonyms. Read the definitions and their modifier scope before
selecting a candidate. A lexical definition explains a word; a model-scoped
observation supports a claim about its response. Neither a dictionary entry nor
a successful sample proves that a term is a universal quality control. Quality
labels, artist or style identifiers, embeddings and parser syntax retain their
actual scope. Translate the visual function when moving between interfaces;
do not preserve an unexplained token merely because it occurred in a source.

Keep the force of a requested quality in the actual input. If the brief
calls for a menacing smile, the combined input needs to communicate that
menace. When wording must supply it, name the menace and show how the smile
holds while the gaze hardens. A steady gaze alone could just as easily read as
calm. For a tag model, check the meaning and scope of the chosen terms and
how they work together. Use the supported direct expression when available.
Keep the model's required wording and the user's specific boundaries.

For a corrective rendition, state the selected replacement or remaining quality
before refining its boundaries. Carry its necessary premises and preserved
meaning from the selected baseline and assigned references. Build the main
instruction around that result; a contrast with rejected content is not needed
to introduce it. Select a direct exclusion through
[negative output](prompt-composition.md#negative-output) when the requested
result, applicable adopted content or an observed defect requires that target
boundary. Identify its subject, property or region. Resolve reference assignments
through [input composition](production-direction.md#carry-the-chosen-depiction-into-the-input)
before choosing the wording that carries the result.

A direct exclusion is complete when only that boundary matters. Required
negation, modifier scope and a supported negative channel remain available;
inventing an affirmative substitute can change the meaning. Judge how the full
input defines the wanted image. Negative-term counts, keyword matches and
positive-only wording supply no semantic verdict. Use the
[local-edit form](semantic-instruction-edit.md#resolve-the-intended-change) for
a concise starting rendition without turning that example into a length limit.

Synthetic example: the requested result is a richly decorated hall with a calm
visual hierarchy. "Carved bands frame broad arches, with quiet wall areas
between them" states a possible result. A required exclusion of lettering can
remain alongside it. The carving and spacing explain the desired richness and
order; the exclusion protects a different boundary. If a later image is too
cluttered, revise the distribution and density while retaining the requested
decoration, then reread the complete input with its references.

## Weighting and prompt pressure

Translate the chosen picture's hierarchy into the actual conditioning. Identify
the subject feature, expression, form or action that needs emphasis and the
setting or detail that supplies support. Choose how received images, supported
native controls and wording carry their visible scope, then use the compatible
parser's relative weights where those priorities need stronger or weaker
influence. Select the meaningful concept or related group being adjusted;
surrounding concepts can retain normal influence. A flat list of relevant terms
can lose the main attraction even when each term is individually appropriate.

Read the combined effect of related terms, camera emphasis, pose and
weights. Repeating a scale change through several of these can crowd out
the action even when the individual terms fit. For a revision, compare
the complete wording to the baseline. Identify the contribution of each
change, including any newly exposed area or change in viewpoint. Keep
the choices that realize the requested difference and its physical
consequences. Give separate subjects their own shapes and actions.

Make this an authoring decision from the first input and revisit it against the
actual images. A clearly defined character feature that remains weak can need
more pressure; a supporting environment that dominates can need less pressure
or a different construction. Preserve the chosen amount of visible information.
When framing, pose or relationships compete, rebuild the conflicting choice and
then set weights for the coherent picture. Weighting changes influence, not the
meaning, subject assignment or spatial relationship of an ambiguous term.

Select the actual grammar through [the interface contract](prompt-weighting.md#choose-the-interface-before-writing-parser-syntax).
When the interface exposes a parser control, carry its native selection in the
complete prepared request. Preserve a fixed compatible grammar where declared.
Use its syntax for both increased and reduced attention. In sdEmbeds syntax,
`(selected concept:1.2)` and `(supporting concept:0.85)` illustrate relative
influence; in Compel the numeric suffix has a different form. These placeholders
and numbers explain the operation, not tags or weights to paste into every
prompt. Choose a small number of meaningful adjustments at an appropriate
degree, inspect the complete input and compare the returned images. A weighted
term in a saved text or an accepted string alone proves no visual effect.

Keep each required model recommendation intact in its designated channel.
Adjust the authored depiction at its own scope and preserve authorized source
wording where required. Reducing a positive weight, omitting its term and moving
it to the negative channel are different operations; use [weight and channel
semantics](prompt-weighting.md#weights-and-conditioning-channels). Inspect the
combined meaning in both channels. In natural-language interfaces without this
parser, express priority through the selected scale, focus and relationships
available in the actual input.

Assume nothing about a universal 75-token ceiling: prompt capacity, chunking, and truncation are properties of the active encoder and workflow. Read the applicable model adapter for its encoder, parser and guidance behavior, selected under [Interface rendition](#interface-rendition). A token is neither a word nor a tag, and concatenated chunks are not one long transformer context. Keep consequential concepts together within the supported path, and keep required semantics even when a remembered number argues for cutting them.

Remove incidental detail that contributes no requirement, selected effect or observed correction. Retain the specificity needed for identity, visible construction and the chosen depiction through the actual carriers. A detailed prompt is appropriate when text must supply those distinctions. Consolidate repeated preservation instructions without losing distinct scopes. Preserve the complete canonical identity and scene state at their owners. An omitted detail needs no replacement permission, exclusion or instruction to reveal it.

Use the `negative-policy` resource, available through `python scripts/pack_cli.py resource negative-policy`, to assess applicable sources; a tag family's form is the `negative_form` that `scripts/prompt_dialect.py` returns. Keep required exclusions and corrections scoped to their intended subject, region or failure. A source example's negative can exclude an intentional medium, layout or color treatment, so select its terms by their role in this picture. Resolve a real contradiction by returning to the brief and source authority, then revise the conflicting wording. A repeated word across channels can carry different scopes; the author judges the combined meaning. When exclusions accumulate, use [Production direction](production-direction.md#review-the-complete-input) to reconstruct the result, remove unsupported constraints and resolve a missing target or unclear scope before adding another boundary. Retain necessary exclusions; a retry does not automatically inherit the previous negative stack.

## Controlled comparison

When the task is to test whether a term, placement, weight, LoRA strength, or negative token changes the result, follow the guide's controlled-comparison section. Hold the remaining generation conditions constant and change one variable at a time. Record reference content and ordering as well as prompt and settings. If several change, compare the complete setups without attributing improvement to one change. Treat a result as bounded evidence, not a universal model verdict.

## Pose, framing, and completeness interactions

A tag model can associate a pose, framing, or subject term with a learned presentation that includes the face, linework, shading, background, and visible extent of the subject. It may return a whole figure or a wider scene when the commission leaves the crop open.

For a character-led view at open distance, commit to a near, frame-filling
subject in each first positive draft. Establish the size cue, then fit the
visible extent and pose to it. Search all three in the same pass. Read the
actual wording for what makes the character large. A medium shot may only
specify knees up. An upper body tag may only set the crop. In either case,
supply the size as well. Give it enough emphasis to carry the view. A low angle,
single subject, foreshortened hand or detailed face alone leaves distance
ambiguous. Read the resulting arrangement including the room implied by
props, movement and background tags. Restrict those cues to what supports
the character at that scale.

Choose the visible extent for the encounter. An intentional crop can carry
the gesture through an edge. For a whole figure, keep the outer silhouette
near the edges with enough room to preserve the required design or motion.
Preserve assigned views, margins, poses and requested environment prominence.
Use anti-crop wording only for actual coverage constraints. If the chosen
framing weakens facial detail or finish, assess a supported local correction
within it. Change a pose only within scope. Reassess the complete image after
a change, including effects beyond the edited area.

Visible-teeth smiles coordinate the mouth, eyes, cheeks, and head orientation. Review the whole face after changing expression, pose, framing, or visible extent. Record the model, settings, prompt, and observed result. Keep an unresolved cause marked unresolved.

## Read the rendition back before it is sent

Read the text, actual media and supported fields as a single depiction of the
main subject, action, expression, relationships and framing. Keep its intended
emotion direct. Check that unshown timing, internal knowledge and intentions,
unsupported comparisons and other senses
have not become literal image requirements. Necessary scene premises and
secondary figurative impressions may remain when the primary depiction stands
without them. Check each exclusion against the target boundary selected through
[negative output](prompt-composition.md#negative-output). Keep native settings
in their request fields and authoring
history, internal identifiers and review comments outside the model-facing
text. When a premise is corrected, revise its direction and review criteria
with the wording. A detailed coherent rendition and a concise coherent
rendition are both valid; neither length supplies the missing judgment.

Picture the scene from the model's actual inputs and compare its degree with
the request, applicable adopted sources and deliberately selected depiction.
When that required degree is missing and a milder realization would satisfy
the input, supply the needed distinction through a supported carrier. Keep
permitted variation open. If the input implies incompatible hand positions,
clothing states or focal points, resolve them in one plausible moment while
keeping the requested strength. A comparison that varies only one control
keeps the other prompt text and settings unchanged.

Before parser and request checks, positive, integrated, negative and native-negative
model text drops trailing CR/LF characters. Internal whitespace and line endings
stay unchanged. Vocabulary search, rating insertion, external delivery comparison
and recorded-call verification use the same normalized values. A file's terminal
newline therefore does not enter the model request. The separately authored
upscale-guidance contract is unchanged.

Inspect the exact rendition with the selected parser. Structural checks locate broken delimiters, malformed weights, invalid conditioning clauses, unsupported channels and declared length violations. The report also retains dictionary and dialect evidence for the author's reading.

This inspection supplies the exact positive and negative channels, controls,
actual media and parser evidence to the ongoing judgment in
[Review the complete input](production-direction.md#review-the-complete-input). Keep any
missing premise, changed meaning or added task with its assessment in the
existing review. A source instruction can govern an author's state or adoption
decision without belonging in the renderer's request. Equally, a prior event can be
necessary context for the current performance even though it is outside the
frame. Preserve that distinction in translations, revisions and transport.

```bash
python scripts/check_tag_prompt.py --weighting sdEmbeds --dictionary <prompt-vocabulary/dictionary.json> --prompt "<the rendition>" --negative "<the negative>" --model <model-id>
python scripts/check_tag_prompt.py --weighting sdEmbeds --dictionary <prompt-vocabulary/dictionary.json> --prompt "<the rendition>" --dialect <dialect-id>
```

The example assumes an explicitly selected sdEmbeds parser; use `--weighting compel` for Compel or `literal` when no weighting control is selected. Independent conditioning clauses are checked separately and the original text is retained.

The checks read the resolved vocabulary resource and retain matched definitions, usage notes and declared dialect guidance. `--model` adds the record's declared prompt lengths and negative channel. `--dialect` names an evidenced family directly; an unknown ID is answered with the available IDs. Dictionary absence, repeated words, count terms, rating terms or lexical overlap do not establish a semantic failure.

Output is JSON on stdout with `syntax`, parsed `channels`, structural `findings` and the resolved dialect evidence. A `problem` describes a mechanical contract violation and returns exit status 1. A dictionary path that is not a file exits with a message. Preparation blocks mechanical problems; the author reads the complete positive and negative rendition with its actual media and judges the resulting picture. Its regression test is `scripts/check_tag_prompt_smoke_test.py`.

## Failure policy

Four shortcuts are refused:

- guessing parser support from a model family name;
- automatically adopting a sample quality or negative stack as a reusable default;
- converting a Textual Inversion token into generic prose;
- assuming a negative channel exists.

The author selects documented controls for the current rendition from the intended picture and exact-target evidence, even when no reusable recommendation string is declared. Keep that decision distinct from an automatic merge and from a claim of measured improvement.

Preserve the selected model's complete recommended positive and negative prompt text. Recommendations suppress model-specific failure patterns and support image quality. Removing or weakening them can reduce quality and strengthen unwanted behavior. Require an explicit user instruction for every removal, replacement or reduction. Record each user-authorized removal with exact text and request evidence in `negative_provenance.recommended_prompt_exclusions`.

When guide advice conflicts with a reviewed model record or adapter, the model record and adapter own the transport. When interface behavior is unknown, keep the semantic prompt portable and stop before claiming unsupported syntax or parameters.

## Regression

```bash
python scripts/prompt_writing_guide_smoke_test.py
```

The regression uses a fictional temporary guide. It leaves every owner-maintained pack's current rules, examples, wording, and section count uninspected and unfixed as expectations.

### Final-request dictionary evidence

For an explicitly tag-based model, preparation requires the searched vocabulary
selection for its text, target and parser. Verification performs the searches
again against the current dictionary and selected dialect. Missing evidence or
an unresolved wording choice cannot be replaced with an empty construction
record or a claim that the terms were already understood.

`prepare` also checks the actual sealed positive and negative text after model
recommendations and transport conversion. Mechanical
`problem` findings stop preparation. The complete dictionary and dialect evidence
is saved in `execution_plan.prompt_check` for the existing rendition review.
Inspect that evidence with the complete request before approving it. A known word
can still be wrong for the intended anatomy or garment, and an unlisted phrase
can express it correctly. Fix the authored wording when meaning is wrong.
