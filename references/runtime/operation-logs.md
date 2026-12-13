# Operation diagnostics

Public CLI operations record one local diagnostic operation, starting before argument parsing. The read-only `session_entry_points.py` startup report creates no operation log; its printed follow-up commands record their own operations when explicitly run.
Nested validation and construction stages share the operation ID of their call.
A log never establishes approval, source understanding or image review.

## Where an operation is recorded

- With a selected Studio: `STUDIO/logs/operations/UTC-DATE/OPERATION-ID/`.
- Without a Studio: `logs/operations/UTC-DATE/OPERATION-ID/` in the configuration directory, which `CPB_HOME` names and which is `~/.character-prompt-builder` while `CPB_HOME` is unset.

`--root`, `--production-root` and `--studio-root` name an existing Studio.
`--studio` can also name a directory inside that Studio. A sheet command identifies its Studio through the ancestors of `--sheet` or a locally stored `--spec`.
An unresolved studio and an argument error stay in the configuration directory.
When the configuration directory cannot be written, the operation rebuilds its early record in the Studio and notes `user_log_unavailable`.
Logging alone creates no Studio, task, run, authorization or execution claim.

A child process started during a call records that call as `parent_operation`.
The parent passes its ID in the `CPB_PARENT_OPERATION` environment variable.
An operation lists every candidate and execution claim it touched.
`logs`, `logs-export` and `status` record the run they inspect as `query_run`, so they never join that run's operations.

## What an operation holds

- `operation.json`: the command, its arguments, the linked task, run, candidates and execution claims, the parent operation and the process;
- `events.jsonl`: each stage with its duration, the formal storage events, and a final `completed` event with the exit code;
- `stdout.log` and `stderr.log`: the console output;
- `artifacts.json`: each file the operation wrote, with its SHA-256 when the operation ended.

The `operation.json` of a synthetic `prepare` from `examples/generation/build_example.py`, trimmed:

```json
{"command": "production_workflow.py", "operation_id": "b4fca86d-23a8-473d-8fd9-c3339498b263",
 "parent_operation": null, "pid": 34136, "created_at": "2026-10-03T18:58:41.396315Z",
 "arguments": {"command": "prepare", "root": "C:\\...\\case1\\studio", "task": "task.json", "state_file": "C:\\...\\state.json"},
 "context": {"studio": "C:\\...\\case1\\studio", "run": "01a10321-fceb-77cb-bcd6-ea82826cd107",
             "task": "01a10321-dfe1-7330-84e3-4bd05c8e3073"}}
```

Its `events.jsonl`, three of the first lines and the last of 78:

```text
{"at": "2026-10-03T18:58:41.402501Z", "event": "started"}
{"at": "2026-10-03T18:58:41.476890Z", "event": "arguments_parsed"}
{"at": "2026-10-03T18:58:41.535273Z", "event": "stage_started", "phase": "input-validation"}
{"at": "2026-10-03T18:58:44.242327Z", "complete": true, "duration_seconds": 2.844000000040978, "event": "completed", "exit_code": 0, "log_failures": []}
```

An operation without a `completed` event is incomplete.

## What the records keep

JSON stdout stays machine readable, with no log prefix.
The records omit payload fields such as prompts, terms and renditions, image data and known credentials.
An argument outside the known safe set is recorded as `[VALUE OMITTED]`.
Inputs, the runtime and artifacts are referenced by path and SHA-256.
The complete creative sources stay in the formal production artifacts.
Console output a command prints can still quote work text in `stdout.log` and `stderr.log`.

A credential explicitly registered by the authentication owner is redacted from every later log write of that operation, including a short or numeric string. Automatic discovery from ambient environment variables keeps its length and scalar heuristics so ordinary short words, flags and numbers do not redact unrelated diagnostics.
Unknown secrets embedded in free text cannot be detected with a universal guarantee.

[Studio authentication](studio-authentication.md#logs-and-saved-evidence) owns the Studio's private `credentials.json` and keeps its values out of argument vectors and generated artifact hashes. Credential writes use that private owner; ordinary artifact registration rejects the declared credential file. `logs-export` collects its bounded diagnostic files rather than the Studio's credential JSON. These log rules govern diagnostic records and redacted exit explanations. A command's arbitrary console output and the exact provider response retained as formal evidence have their own contracts; log redaction is not a universal transformation of those bytes. The private-path boundary identifies declared credential state, not arbitrary renamed copies of its contents.

Textual exit diagnostics go to stderr after credential redaction.
An exception keeps its code and phase in the JSON on stdout, with a short safe explanation on stderr.
[Production diagnostics](production-diagnostic-navigation.md#exit-codes) lists the exit status of each diagnostic code.
An argument error's final record carries `INPUT_ARGUMENT_INVALID`.

## Logs and formal records

For a run's operation history use its `logs_action` from `status`, or run
`python scripts/production_workflow.py logs --root STUDIO --run RUN`.
Status leaves the list and count of operations to this explicit inspection.
Logs cannot reconstruct the authoritative execution state.
Inspect the committed Production claim and result records before resuming any external operation.
A failed auxiliary log never invalidates results already saved.
An irreversible effect does not start while its required durable records cannot be saved.
Read-only queries such as `status` stay usable while a new operation cannot save its own log.

## Inspect, export and clean up

```sh
python scripts/production_workflow.py logs --root STUDIO --run RUN
python scripts/production_workflow.py logs --root STUDIO --failed
python scripts/production_workflow.py logs --root STUDIO --operation OPERATION_ID
python scripts/production_workflow.py logs --root STUDIO --summary
python scripts/production_workflow.py logs-export --root STUDIO --run RUN --out diagnostics --without-streams
python scripts/production_workflow.py logs-cleanup --root STUDIO --before YYYY-MM-DD
python scripts/production_workflow.py logs-cleanup --root STUDIO --operation OPERATION_ID
```

Without `--root`, these commands read the logs of the configuration directory, and `logs-export --out` must be absolute.
`logs --failed` lists incomplete operations and nonzero exits other than 3, which means waiting for authority or configuration.

### Measure recorded workflow effort

`logs --summary`, implemented by `scripts/operation_metrics.py`, groups the
selected operations by command and stage. `--run` or `--operation` can narrow
the same report. Keep every outcome in a summary; use ordinary `logs --failed`
for a list of failures rather than combining that filter with `--summary`.

| Field | Measurement |
| --- | --- |
| `totals` and `by_command` | Recorded call counts, completed and incomplete calls, failures, permission/configuration waits and duration sums |
| `by_stage` | Inclusive durations and counts for actual named stages; nested stages can overlap |
| `reading` | Delivered source pages, UTF-8 source bytes and automatically or explicitly reused source bytes; reuse is counted once when each snapshot starts |
| `editing` | Successful structured choice edits, whether they changed files, and the actual choices path and JSON Pointer |
| `provider` | In-process submission, lookup, upload and polling intervals, when recorded; external host-tool duration remains null |
| `judgment_pending` | Time between an unanswered file and its first changed answer; superseded unanswered intervals have separate counts and seconds |
| `plans` | Latest recorded plan, task, current choices, actual run and per-item continuation state |
| `failures_by_category` | Failed calls by current reported repair category, including current blocked items and verification; uncoded failures remain `unclassified` |

For a synthetic command that delivered 100 bytes and reused 200 bytes, followed
by a second page delivering 50 bytes, the reading portion is:

```json
{"delivered_pages": 2, "delivered_bytes": 150, "reused_bytes": 200,
 "reported_calls": 2, "snapshots": 1}
```

Command seconds sum subprocess durations. They are not elapsed session time:
parents can include child time, and concurrent calls overlap.
`top_level_seconds` excludes calls that name a parent, but those top-level calls
can still overlap. Keep stage sums separate from either command measure.
Recorded recovery counts name `resume`, `receive-external`,
`recover-publication` and `record-save`; they do not imply another external send.
`unchanged_continuations` counts explicit unchanged plan observations when
present, without blocking a retry. Its bounded comparison includes the batch
state file and every child panel's selected state, evidence and current answer,
including panels other than the first displayed continuation. It also compares
the current work-step answer, remaining work and verification findings. Unreadable named
inputs make the comparison unknown. It does not replace a production check.

Renewing a judgment records `judgment_superseded` for its original answer and
`judgment_pending` for the replacement. An original unanswered interval closes
in `superseded_intervals` and `superseded_seconds`, separately from answered
intervals; a previously answered interval is not counted again. These times
include downtime, and an edited answer still needs independent validation.
Supersession never means approval or successful application.

Failure categories describe the current report's errors. Historical inspection
reports do not add failures. A call with different current error categories can
appear once in each category, so their sum is not a count of distinct calls.
Uncoded verification findings remain unclassified instead of receiving an
inferred cause. Categorization changes neither the CLI exit status nor its
distinction between failed and waiting calls.

`partial` identifies incomplete or unreadable diagnostic coverage. A truncated
final event leaves its earlier complete events available and supplies no
invented completion time. `LOG_RECORD_UNREADABLE` names a record that could not
be measured; other selected operations remain in the report. Older logs may
lack reading or edit measurements. Edits in another editor, host-tool latency
and the author's active thinking time are not reconstructed from gaps between
commands. The report measures workflow effort and establishes no creative
quality, reading comprehension, approval or canonical adoption.

`logs-export` builds a new directory, relative to `--root`, in staging and publishes it once.
`--without-streams` leaves `stdout.log` and `stderr.log` out.
Its `export.json` states the included files, exclusions, redaction, work content, incomplete operations and omissions.
Unreadable or linked log files appear as omissions, not as copies.
A synthetic export with `--without-streams`, trimmed:

```json
{"included": ["b4fca86d-23a8-473d-8fd9-c3339498b263/artifacts.json",
              "b4fca86d-23a8-473d-8fd9-c3339498b263/events.jsonl",
              "b4fca86d-23a8-473d-8fd9-c3339498b263/operation.json"],
 "excluded": ["image files and image data", "formal production artifacts: requests, responses, candidates and reviews",
              "stdout.log and stderr.log console output"],
 "work_content": "Console output is excluded. The remaining files hold identifiers, paths, digests and diagnostics.",
 "limitations": "Unknown secrets in free text cannot be guaranteed absent.",
 "incomplete_operations": [], "omissions": []}
```

A destination that something else holds, at the start or once the export is built, stays untouched and is reported as `OUTPUT_ALREADY_EXISTS`; choose a new `--out`.
`ARTIFACT_PUBLISH_FAILED` states in `published` whether the export is at `--out`:

- `published: false`: nothing is at `--out`. The directory that holds `--out`, or the export's staging beside it, could not be created or written, or the rename into place was refused. `actual` holds the error number; correct its cause and run `logs-export` again.
- `published: true`: the export is complete at `--out`, and only the flush of the directory that holds it failed. Use the export; a crash before the operating system writes that directory can still lose it. Windows makes no directory flush, so only other systems report this.

A synthetic export whose directory flush was made to fail, trimmed:

```json
{"ok": false, "diagnostics": [{"code": "ARTIFACT_PUBLISH_FAILED", "phase": "logs-export", "file": "C:\\...\\studio\\diagnostics",
  "message": "The diagnostic export is complete at its destination, but the directory that holds it could not be flushed to disk.",
  "required_action": "Use the export at --out; it is complete. If it is missing after a crash or power loss, run logs-export again.",
  "published": true, "actual": {"errno": 5, "winerror": null}}]}
```

Logs stay local and are never uploaded automatically.

`logs-cleanup` is a dry run until `--apply` is given.
It assesses only directories that hold the five owned files with matching operation metadata.
`--apply` checks each listed operation again immediately before removing it. Only ended, owned operations are eligible; concurrent cleanup can safely find that an eligible directory has already been removed.
These stay protected, each with its reason:

- the running operation (`active-operation`);
- an operation without a `completed` event whose process may still run, or that `--operation` names (`incomplete-operation`);
- an operation whose own log is incomplete (`diagnostic-incomplete`);
- a directory with unknown files, linked paths or unreadable metadata (`unowned-or-missing-content`, `diagnostic-corrupt-or-unsafe`);
- a run-linked operation whose studio is unknown (`formal-studio-unknown`);
- an operation whose run has an unresolved external outcome or charge (`remote-outcome-unresolved`), including a host handoff with no settled result;
- with `--apply`, an operation that changed between its assessment and the locked recheck (`changed-since-inspection`).

`--before` lists only operations created before that date.
An incomplete operation created before the `--before` date becomes eligible as `abandoned-incomplete` once its process has ended.
A synthetic dry run, trimmed; the protected operation is the cleanup itself:

```json
{"ok": true, "apply": false, "selector": {"before": "2026-10-05", "operation": null},
 "candidates": [{"operation_id": "b4fca86d-23a8-473d-8fd9-c3339498b263", "eligible": true,
                 "run": "01a10321-fceb-77cb-bcd6-ea82826cd107", "reason": "eligible"}],
 "protected": [{"operation_id": "1992fec6-bf3d-4d6e-8107-9da778655a89", "eligible": false, "run": null,
                "reason": "active-operation"}],
 "deleted": [], "formal_artifacts_deleted": false}
```

`--apply` removes an eligible operation in two steps.
It renames the directory to `.removing-OPERATION-ID` beside it, which takes the operation out of `logs` and `logs-export` at once, and then deletes the renamed directory.
A day directory that the removal leaves empty is removed too; one that still holds anything stays.
A refused rename, such as one met while another program holds one of its files open on Windows, leaves the operation whole and eligible.
When either step fails, the call stops: `LOG_WRITE_FAILED` names the path that remains, and its `deleted` lists the operations that the call removed before the failure. Release the path and run `logs-cleanup --apply` again.
What a failed deletion leaves is listed as `removal-interrupted`. `--operation` with its ID or any `--before` date selects it, and `--apply` removes it while it holds only owned log files.
A remainder that gained another file or a link stays protected as `unowned-or-missing-content`.
A synthetic dry run after a deletion that was made to fail, trimmed:

```json
{"ok": true, "apply": false, "selector": {"before": "2001-01-01", "operation": null},
 "candidates": [{"operation_id": "b4fca86d-23a8-473d-8fd9-c3339498b263",
                 "path": "C:\\...\\studio\\logs\\operations\\2000-01-01\\.removing-b4fca86d-23a8-473d-8fd9-c3339498b263",
                 "eligible": true, "reason": "removal-interrupted"}],
 "protected": [], "deleted": [], "formal_artifacts_deleted": false}
```

Cleanup never removes formal requests, responses, candidates, reviews or other Production evidence.
Receive an external host's actual response and files with `receive-external`; unknown billing is never treated as zero.


## Automatic operator timeline

Successful work transitions also append immutable redacted records under `STUDIO/work/activity/events/`. Each record carries an event ID, UTC timestamp, subject, revision, operation ID when invoked through a public CLI, and links or identifying fields. Candidate registration, adoption, history reoffer, batch allocation/progress, authored sheet edits, review creation, answers, reopened work and task switches are represented. An explicit revision makes retries idempotent.

`work/activity/timeline.jsonl` and `timeline.md` are automatically generated chronological views; `gallery.html` links to them. They are not a second approval or execution ledger. Actual answers and prior task revisions remain in `work/ledger.jsonl` and `work/tasks/`; exact prompts, requests, responses, approvals and images remain with Production and sheet artifact owners. Redaction in the activity view is not deletion of the formal evidence.

After a committed transition, a failed event write returns `ACTIVITY_RECORD_PENDING`; a small redacted retry receipt is saved when storage allows. A failed display refresh returns `PROJECTION_REFRESH_PENDING`. Both retain committed state and mark `work/activity/projections-pending.json` when writable. `studio.py sync` retries queued events and rebuilds the views. The warning says whether a retry receipt could be saved; total storage failure cannot be represented as a successfully saved log. A repeated generation is never a log-repair operation.

Formal execution claims still have to be durable **before** any external effect. This post-commit projection recovery does not relax that rule. Diagnostic cleanup does not remove activity events, task snapshots, required approval evidence or captured artwork.
