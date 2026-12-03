# Revision contract

Use this contract when a request changes an actual candidate. Develop the
requested result through [Production direction](production-direction.md), and
perform the change through [Authoring work](authoring-work.md). The author
judges the scope and meaning. The runtime compares the candidate's actual
content and checks its acquired source bindings.

## Select the operation from the request

Read the current request, earlier requests and sources in their assigned roles.
Establish the result now required, including changes to earlier requirements,
and which parts of the selected baseline this edit retains. A prior prompt is
a proposed realization. Its authored choices remain revisable within the
current request and applicable source authority. A scoped amendment preserves
the baseline outside the requested change and its necessary consequences.
That preservation follows this edit's scope; it grants no permanent authority
to the retained choices. Composition builds the current candidate from the
request and source applications. Both operations preserve applicable character
definitions and adopted requirements within their actual scopes.

Synthetic example: a request for a cafe scene has produced this proposal:

```text
A cafe with a blue ceramic cup on a table beside a sunlit window.
```

The window, light and cup are authored choices in this proposal. Compare two
separate continuations from that same baseline:

| New request | Current prompt |
| --- | --- |
| "Make it a windowless basement cafe." | "A cafe in a windowless basement, lit by pendant lamps, with a blue ceramic cup on a table." |
| "Change only the cup's color to red in this scene." | "A cafe with a red ceramic cup on a table beside a sunlit window." |

The first continuation updates the window and its light together. The second
retains the surrounding scene because the current request limits the edit to
the cup's color. A later request can change those retained scene choices.

Before selecting replacement text, [write the revised image](authoring-work.md#write-the-revised-image).
Choose the operation from the relationships being kept or reconsidered. A
small textual change can redirect the picture's organizing idea; a substantial
rewrite can preserve the same construction for another interface. The name of
a property, a count of edited fields or an emotion label does not determine
that judgment. Resolve the open choices within delegation. Seek only the
necessary owner decision for an unresolved requirement or source-authority
conflict after applying the current request at its actual scope.

An assessment or repair recommendation is evidence for a decision. Apply an
edit when the request or existing authority commissions it. A correction to
the reasoning behind a review calls for reassessment of that reasoning.

## Inspect the actual candidate

Authoring work retains the current request, actual candidate, source uses and
its baseline where applicable. Run the inspection against that work:

```bash
python scripts/revision_contract.py WORK --out REPORT
```

Read the derived difference and unresolved source-binding findings. The
comparison uses the actual authored content. Fix an issue at its owning
candidate or source application, then inspect the work again. A report locates
the change and its declared scope; the author evaluates whether the new
construction serves the request and whether its wording carries the intended
meaning.

Choose `edit` for an authored value or `replace-text` for a substring after
resolving the intended change. Reuse wording that already expresses the current
result, and replace the descriptions affected by the change. Read the complete
current input against the request and applicable sources, then review its
derived difference. The extent of a text edit does not expand the authorized
change to the depicted scene. Keep the applicable identity, source allowances
and criteria available to the new candidate and its review. An identity change
requires that owner's actual authority.

For a target conversion, preserve the requested meaning while choosing the
new interface's supported wording and controls. A target limitation that
changes required meaning needs the authorial decision that would authorize
that change. Selected source images keep their assigned subjects, properties
and limits through [Reference Delivery](reference-delivery.md).

## Read and deliver the result

Describe the corrected appearance, action, relationship or degree and its
necessary premises. Use [Select the depiction](prompt-composition.md#select-the-depiction)
to construct the picture and perform its complete-input readback. Carry the
character's relevant concrete definition and researched wording into the
actual input. Keep the full definition available for review even when the
chosen frame shows only part of the character.

Judge the complete candidate against the current request, the retained
requirements and permitted variation. Observe whether the selected construction
provides the intended experience. A mechanically valid change establishes no
rendered success; a textual review establishes no observation of an ungenerated
image. Return the complete current prompt, applicable negative and selected
reference deliverables. Return a diff when requested.

## Saved work and completion

Save or prepare this candidate through [Production authoring](production-authoring.md).
The Studio adapter uses the same authoring work and retains its actual request
and source evidence. [Authored storage](production-authored-storage.md) records
the exact revision, delivery and review that were commissioned. Model execution
prepares its exact input, captures the actual result and binds review and
selection to that result. Canonical adoption records its own decision and
destination.

Use the current status and continuation actions to locate unresolved work.
Complete the operation that was requested, keeping previous revisions and their
observations available. A saved revision, generated image, selected candidate
and canonical adoption each establish their own result.
