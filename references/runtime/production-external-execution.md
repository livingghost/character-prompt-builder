# External host execution

Use this contract for `execution: external`, together with [Prepared request execution](production-request-execution.md), [Permissions](production-permissions.md) and [Recovery](production-recovery.md). The route reader delivers each complete body. The selected host owns authentication and the actual call.

For an external image task, the same `draft-execution` and `execute` commands validate the two decisions, record their separate authorizations, hand the input to its declared service and claim one host call. `execute` returns an `external-execution-instruction` with `host_request` with the exact request, target and supplied-media bindings. The host invokes its named tool once with that input, then receives the actual result as described below. The local command itself does not invoke an external host tool. A claimed external run cannot be executed again; recover that call after interruption.

The request shown by `draft-execution`, the input workspace and execution uses
the same saved-media projection. Declared `local_file: true` media fields name
the run's captured carrier files; every other native field retains its saved
value. The host view also exposes saved original sources, delivered carriers
and their scope/board bindings. It does not ask the host to reopen original
authoring files. The explicit `claim-external` command returns the same host
instruction for an image request while retaining the original claim event.

## External and manually executed work

External non-image work uses `handoff-intent`, `draft-authorization`, `authorize` and `handoff` for its actual handoff, followed by its separately authorized `external-intent` and `claim-external` boundary. Locally authored text uses the saved-revision operation described in [Authored storage](production-authored-storage.md).

External image work uses the shared `draft-execution` and `execute` flow above. Set the task's `image_input`; existing-scene edits also activate `semantic-instruction-edit` and declare `semantic_edit`. Preparation exposes the complete exact request. The submit grant must allow the binding's validation mode and have `request_scope: null`; dispatcher scope cases use their own request contract. Existing explicit authority may supply that grant without another confirmation. The claim commits execution ownership and the external-send boundary before returning the request to the host. Reading a claim again does not permit a second call.

A host exposing a media-storage tool and the code-mode APIs can upload a local
carrier without printing or manually splitting its encoded bytes. Set `studio`
to the absolute Studio root, `skillRoot` and `python` to the installed Skill
root and its selected interpreter, `choices`, `reference`, and `carrier` from
the current draft or input report, `service` to the selected service ID, and
`responseFile` to a new Studio-relative evidence path. Run this complete bridge
in the host's JavaScript tool context; each chunk is an internal tool return,
and only the response path and digest are shown. Do not call the host if a
chunk read or digest check fails. This example applies only when that host
actually exposes the named media-storage tool with `operation` and `media`.

```javascript
const quote = s => "'" + String(s).replace(/'/g, "'\\''") + "'";
const script = skillRoot + '/scripts/production_workflow.py';
const destination = studio + '/' + responseFile;
const preflight = await tools.exec_command({cmd: 'test ! -e ' + quote(destination)});
if (preflight.exit_code !== 0) throw Error('Choose a new response file before upload.');
let offset = 0, digest, mediaType, size, encoded = '';
for (;;) {
  const args = [python, script, 'external-upload-payload', '--root', studio,
    '--choices', choices, '--reference', reference, '--carrier', carrier,
    '--offset', String(offset)];
  if (digest) args.push('--carrier-sha256', digest);
  const part = await tools.exec_command({cmd: args.map(quote).join(' '), max_output_tokens: 100000});
  if (part.exit_code !== 0) throw Error('Could not acquire the selected carrier.');
  const chunk = JSON.parse(part.output);
  if (chunk.offset !== offset || (digest && chunk.carrier_sha256 !== digest) ||
      (mediaType && chunk.media_type !== mediaType) || (size && chunk.size !== size))
    throw Error('The selected carrier changed during acquisition.');
  digest = chunk.carrier_sha256; mediaType = chunk.media_type; size = chunk.size;
  encoded += chunk.base64;
  if (chunk.next_offset === null) break;
  if (chunk.next_offset <= offset) throw Error('Invalid carrier continuation.');
  offset = chunk.next_offset;
}
const upload = tools['mcp__codex_apps__' + service + '_media_storage'];
if (typeof upload !== 'function') throw Error('The selected host has no matching media-storage tool.');
const response = await upload({operation: 'upload', media: 'data:' + mediaType + ';base64,' + encoded});
const saved = await tools.apply_patch('*** Begin Patch\n*** Add File: ' + destination +
  '\n+' + JSON.stringify(response) + '\n*** End Patch');
if (saved && saved.isError) throw Error('Save the actual upload response before continuing.');
text(JSON.stringify({response: responseFile, carrier_sha256: digest}));
```

Then invoke the normal input owner with the printed digest and saved response:

```sh
python scripts/production_workflow.py record-external-upload --root STUDIO --choices CHOICES --reference REFERENCE --carrier CARRIER --response RESPONSE --carrier-sha256 DIGEST
python scripts/production_workflow.py inspect-inputs --root STUDIO --choices CHOICES
```

For a different response representation, `--value-pointer` selects its exact
field using a JSON array. The returned value and source bytes are bound to the
reference only after the response exists. A failed or uncertain upload is not
an instruction to send again; preserve any returned response and recover the
same operation. Do not substitute the prepared request for actual host evidence.

Save the actual host response and optional call record inside the Studio.
Returned files also use Studio-relative paths, or absolute paths inside that
Studio. A host tool can save its image in a separate output directory. Copy that
existing file into the Studio, for example `received/result.png`, preserving
the original image. Receive those same bytes with the existing run and actual
response; this needs no new host call or generation.

An outside `--artifact` returns `INPUT_SCHEMA_INVALID` with its exact `file`,
`root` and `run` before reception starts, including when an earlier repeated
artifact is already inside the Studio. Copy the returned file unchanged and
repeat the same run and response; the failed input does not capture a partial
result or create another execution claim.

Receive the actual host response and returned files in one operation:

```sh
python scripts/production_workflow.py receive-external --root STUDIO --run RUN --response evidence/response.json --artifact received/result.png --reason "The host returned its final response and image."
```

Repeat `--artifact` for several local files. For an image encoded inside the actual response, use `--image-pointer '["result", "image"]'`; repeat it for several fields. The selected value must be a base64 string or an image data URL. Downloaded remote files use `--artifact`. The command decodes and measures each image, stores its bytes and captures it before recording settlement. It performs no provider call, image review, selection or adoption.

The runtime derives the claim, authorized executor, output count, hashes and content-addressed receipt path from the run and actual files. The generated receipt follows `schemas/production-external-receipt.schema.json`. The executor supplies the observed outcome reason and `--pending` when the host has not finished. An optional `--cost-pointer` selects an actual response object containing `currency` and a decimal-string `amount`; without such evidence, usage stays unknown. Native provider responses remain saved in full. No estimate or absent charge becomes zero.

Optional `--call`, `--request-pointer` and `--model-identity-pointer` select real host-call evidence for comparison with the prepared request. A mismatch retains already captured images and prevents a false matching receipt. Every capture commits before settlement, so an interrupted operation can be repeated with the same actual response and files to finish acquisition and recording. It reuses identical image bytes and never sends again. Recovery uses saved production evidence even when original creative sources or grant evidence have moved. Final accounting does not complete artistic review.

For a further external trial, use `draft-inputs --from-run RUN --operation compose|amend`, supply a changed request with `--request-file FILE`, edit the relevant source files, then `prepare --choices FILE`. The source run and its earlier candidates remain intact. A changed target requires its explicit model/interface evidence and applicable route reading; a changed depiction still requires its own input review. For a changed target, `retarget --from RUN --choices FILE --reason REASON --prepare` uses the same compiler and records the previous exact request as lineage. Dispatcher `variant` and `repeat` retain their declared same-target purposes. `production_direction_smoke_test.py` exercises external decisions and reception with synthetic local files and no provider call.


`receive-external` keeps the requested, returned, acquired and final counts separate in its receipt. `--returned-outputs-pointer` selects the complete provider output array, including results whose local download failed; their IDs and acquisition failures remain recorded. Use `--output-id-pointer` and `--output-seed-pointer` to select exact IDs and seeds from the saved response. `--acquired-output-id-pointer` aligns those IDs to each supplied artifact and inline image. A final short or excess result is retained as a terminal outcome; excess images remain candidates, and receiving never sends the host request again.

The saved work-plan `external-result` answer uses the matching fields `returned_outputs_pointer`, `output_id_pointers`, `acquired_output_id_pointers` and `output_seed_pointers`. It records the same receipt counts and failure details beside the run evidence.
## Prepared JSON and recorded host-call evidence

`request-preview.json` and `execution-plan.prepared_request_sha256` identify
the authored prepared arguments. Explicit local media fields are realized as
the saved carrier paths in `host_request.request`; its `request_sha256` records
that actual argument object. Neither view proves that a host invoked its tool.
The external claim pins those arguments and grants one call under the ordinary
handoff and authorization lifecycle. Keep the actual response and saved call
record when the host exposes it.

Supply the actual call record directly when receiving its result. This synthetic example selects the recorded arguments and tool identity without authoring a receipt:

```sh
python scripts/production_workflow.py receive-external --root STUDIO --run RUN --response evidence/response.json --artifact received/result.png --call evidence/host-call.json --request-pointer '["arguments"]' --model-identity-pointer '["tool"]' --reason "The host returned its final response and image."
```

`--output-id-pointer '["images",0,"id"]'` selects the actual provider ID, `--output-seed-pointer '["images",0,"seed"]'` selects its returned seed, and `--returned-outputs-pointer '["images"]'` counts every result in that response array, including one that could not be downloaded into the Studio.

`request_pointer` selects the actual recorded argument object. For endpoint or
tool identity, `model_identity_pointer` selects its exact recorded value; use
null when identity lives in the request's model field. The saved call must
match the projected host request and declared endpoint/tool. Using the prepared JSON
itself, another file with the same bytes, or the runtime's generated execution instruction fails as call evidence.

Settlement returns `request_evidence.status: matched-recorded-call` when the
actor's recorded call matches. Without `--call`, it returns `not-provided`;
result capture and accounting still work. The receipt and supplied call record
remain immutable evidence. A mismatch fails comparison without deleting already
captured results. A matching actor-attested record does not establish provider
execution, visual reference influence, artistic success or acceptance. Those
claims need their own response and image review evidence.
