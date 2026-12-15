# SDXL and ComfyUI Adapter

Use this adapter for an active SDXL-lineage checkpoint in a characterized local or hosted workflow. For a ComfyUI graph loading another model family, use that model's adapter. Image execution first completes [Image Generation Runtime](../runtime/image-generation.md). Conversation-only rendition follows [Prompt-only Core](../runtime/prompt-only-core.md) and uses the applicable text-conditioning knowledge without generation setup.

For the design or audit of a ComfyUI node, see [ComfyUI Integration Notes](../comfyui-integration-notes.md).

## Prompt and negative rendition

Read the [Prompt Writing Guide Runtime](../runtime/prompt-writing-guide.md) after selecting the exact checkpoint and workflow. When a `prompt-writing-guide` provider is selected, apply its tag ordering, prompt-pressure, attention, LoRA, negative, embedding, and controlled-comparison rules only where the active parser and graph support them.

Use the checkpoint's documented vocabulary and ordering. [Interface rendition](../runtime/prompt-writing-guide.md#carry-the-construction-into-supported-means) covers how to preserve a depiction and identify unmet requirements. For a tag-based model, search the selected vocabulary for both channels. Group each subject's defining traits with the subject. Express the action, pose, visible contacts, framing and setting in the supported tags. Keep settings in native fields. Apply model recommendations under their recorded merge mode and scope.

An observed output may introduce marks, framing or props associated with a learned content cluster. Judge whether they conflict with the commissioned picture before changing its terms or exclusions. Required overlaps, crop and graphic treatment remain part of the intended picture.

## Sampling behavior

Read the exact checkpoint, loaded components, parser and graph before selecting controls. Related workflows can use different encoders, prediction types and sampling controls. The record and platform own what a request may set. The [Prompt Writing Guide Runtime](../runtime/prompt-writing-guide.md) owns prompt-side judgment.

**Encoder layers.** The standard ComfyUI core SDXL path uses CLIP-L and CLIP-G, selects their penultimate hidden layers (-2), concatenates the token features and also uses CLIP-G's pooled output. The same text can therefore have both token-level and pooled conditioning roles. Diffusers v0.35.1's standard SDXL pipeline also defaults to the penultimate layer, but its `clip_skip=n` selects hidden layer `-(n+2)`. Copying a UI's "clip skip 2" into that parameter does not select the default layer. Match the loaded encoders, selected layers and host convention. A derivative or custom node may use another path. These implementation facts do not predict how literally a particular tag will be drawn.

**Token spans.** The standard SDXL CLIP encoders use sequences of 77 positions, normally leaving 75 for prompt tokens after start and end markers. This is neither 75 words nor 75 tags. ComfyUI core's standard CLIP path tokenizes, pads and encodes longer input in chunks, then concatenates the encoded sequences. Each chunk has its own transformer context. Keep a consequential attribute near its subject and inspect actual token boundaries when available. Later chunks are not necessarily discarded, and an earlier position does not guarantee a stronger visual effect.

The bare Diffusers v0.35.1 SDXL pipeline truncates text at the tokenizer's `model_max_length`. A separate embedding library can supply another long-prompt path. AUTOMATIC1111 implements chunking with its own boundary rules and `BREAK`. ComfyUI core's standard tokenizer does not implement that A1111 `BREAK` operation. Select the actual parser and encoding path before relying on either behavior. Remove redundant restatement before losing required concepts, and retain any unmet requirement at its source. To investigate placement, compare a distinctive concept early and beyond the suspected boundary while keeping the other text and execution settings fixed. Keep related words adjacent and record the actual tokenization when available. One concept appearing or disappearing does not prove truncation or parser behavior.

**CFG scale.** In a compatible classifier-free guidance pipeline, the setting changes the combination of positive and unconditioned or negative predictions. It is separate from a token's emphasis weight. [Weight and channel semantics](#text-weights-and-conditioning-channels) explains that distinction. Select the range from the exact checkpoint and workflow. Excessive contrast, color shifts and weaker adherence are observed outcomes to investigate for the selected settings. Distilled or differently guided workflows can require different handling.

**Sampler and steps.** The sampler selects the iterative solver, the scheduler selects the noise levels or times it traverses, and the step count determines its sampling schedule's length. These choices jointly affect the result. A checkpoint's Euler ancestral recommendation does not select every host's scheduler. A deterministic sampler does not imply that changing the step count leaves a picture unchanged. Preserve sampler, scheduler, steps, CFG, seed, dimensions, model, encoders and LoRA settings during a controlled prompt comparison. Use the checkpoint's applicable recommendations for a new trial.

**Seed.** A seed identifies an initial random state in the recorded implementation. Keep character traits explicit in the prompt. Reproduction also depends on the loaded weights, text, scheduler, software and numerical execution. A changed prompt may preserve some structure or change it substantially. Assess identity from the actual result.

**Detail and scale.** Inspect the whole scene at the requested scale. A hand in a wide shot may occupy only a few pixels. In a close view, the finger count and how fingers meet an object can matter as much as the pose. Review contacts, repeated structures, lettering and reflections when they matter to the request. Preserve the requested framing, overlap and visible extent when refining the wording.

**Resolution and aspect.** Use the checkpoint's documented working sizes and the host's dimension rules. Assess unusual aspect ratios and resampling in context. When the offering provides a high-resolution pass, follow its settings and check the result for repeated figures, changed proportions and composition drift.

Send the complete verified negative prompt through separate conditioning. Use `separate-field` only when the loaded model and graph expose that channel.

## Text weights and conditioning channels

ComfyUI core's standard CLIP implementation weights contextual token vectors around
an empty-input baseline using this expression.

```text
weighted = empty + weight * (contextual - empty)
```

This is not a multiplier on the amount of a visible feature. At weight zero,
that token position reaches the empty baseline, but other tokens were encoded
in the original context and the pooled output is not scaled by this transform.
Zeroing a token therefore need not equal deleting its text. A negative numeric
weight is not a reliable logical negation.

Without a CFG override, ComfyUI uses this equation to combine the model predictions.

```text
prediction = negative_prediction + CFG * (positive_prediction - negative_prediction)
```

Token weighting changes a condition used to obtain a prediction. Moving a term
to the negative channel changes the other prediction. They are not interchangeable
with each other or with changing CFG. In this standard equation CFG 1 cancels
the negative contribution. Differently guided or overridden workflows need their
own interpretation. Neither equation measures a tag's visual success rate.

In the same ComfyUI core parser, `(term)` has implicit weight 1.1 and
`(term:1.2)` supplies an explicit value. `(term:0.8)` illustrates a lower value. Escape literal parentheses as `\(` and
`\)`. Explicit numeric weights replace inherited weights in that parser, so
`((term:1.2))` must not be assumed to multiply like AUTOMATIC1111 nesting.
Its standard tokenizer implements neither A1111's square-bracket reduction nor
its `BREAK` operation. The bare Diffusers SDXL pipeline does not supply these
parsers merely because it accepts the same text. See the sampling section for encoder and chunking behavior. These examples do not add a ComfyUI backend
to CPB's hosted-text inspector.

## Provider-backed recommendations

Merge reusable positive or negative recommendations only from the resolved model record, using its merge mode and provenance. Preserve every recommended term. Recommendations suppress model-specific failure patterns and support image quality. Removing or weakening them can reduce quality and strengthen unwanted behavior. Require an explicit user instruction for every removal, replacement or reduction. Record user-authorized removals with exact text and request evidence in `negative_provenance.recommended_prompt_exclusions`. Select additional quality, period, content and exclusion terms from the exact target's documented controls and examples, keeping an example, an authored trial and an observed effect distinct. Follow the target's rating mechanism. A model with a content rating policy takes `render_intent.rating` outside both prompt sources. Preserve user-authored semantic text in full.

## Implementation evidence

The encoder and long-input descriptions above refer to ComfyUI core's [SDXL encoders](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy/sdxl_clip.py), [CLIP tokenizer and encoder](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy/sd1_clip.py) and [CLIPTextEncode node](https://github.com/Comfy-Org/ComfyUI/blob/master/nodes.py), with `master` inspected on 2026-11-15. See also the [Diffusers v0.35.1 SDXL implementation](https://github.com/huggingface/diffusers/blob/v0.35.1/src/diffusers/pipelines/stable_diffusion_xl/pipeline_stable_diffusion_xl.py) and [AUTOMATIC1111's documented prompt features](https://github.com/AUTOMATIC1111/stable-diffusion-webui/wiki/Features). Match the selected installation and custom nodes before applying their implementation-specific behavior.

Consult the [SDXL pipeline documentation](https://huggingface.co/docs/diffusers/api/pipelines/stable_diffusion/stable_diffusion_xl) for that implementation. Check the deployed parser and any CFG overrides for the selected workflow.

- [ComfyUI CLIP parser and token weighting](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy/sd1_clip.py)
- [ComfyUI CFG combination](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy/samplers.py)
- [AUTOMATIC1111 attention parser](https://github.com/AUTOMATIC1111/stable-diffusion-webui/blob/master/modules/prompt_parser.py)
