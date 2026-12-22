#!/usr/bin/env python3
"""Prepare, authorize, execute, observe, revise and complete a production task.

Every operation uses the current authored contract. Planning and observation do
not establish consent. Only explicit, scoped grants authorize actions; hashes
prove consistency of recorded bytes, never artistic success or user identity.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
import sys
import operation_context as _operation_context
from production_cli_arguments import (INPUT_COMMANDS, CRAFT_COMMANDS, add_input_arguments, add_craft_arguments, add_variation_arguments)


COMMAND_HELP = {
    'plan': 'Create a saved production plan, inspect its results or refresh changed current judgments.',
    'advance': 'Continue the saved plan and return its next judgment. Input-only completion verifies the selected publications, Studio structure, work trail and activity timeline.',
    'iterate': 'Continue one saved-input trial through preparation, current authority, execution and actual result capture; the same directory resumes the same trial.',
    'check': 'Check a task and show its request preview and execution plan without creating a run.',
    'prepare': 'Check a task and publish its exact request; editable candidate totals above provider capacity become independently approved child runs.',
    'save': 'Save an authored revision from its editable choices, retaining unresolved input when --draft is selected.',
    'record-save': 'Record the saved authored revision after an interrupted publication.',
    'deliver': 'Copy this saved authored revision to a local destination, or record actual external presentation or attachment evidence.',
    'review-authored': 'Record an evidence-backed review of the saved authored artifact against its independent assessment basis.',
    'draft-execution': 'Write the unanswered execution decision file for every operation of a prepared run.',
    'acquire-source': 'Acquire one complete Production source row and regenerate its applications, subjects and derived task sources.',
    'edit-choices': 'Edit authored choices with JSON Pointers, then publish the checked draft and basis together.',
    'record-external-upload': 'Apply an already saved provider upload response to its exact authored image reference without resending.',
    'external-upload-payload': 'Read a bounded, checked part of the selected upload carrier for the host bridge without sending it.',
    'draft-principal-approval': 'Retain an actual instruction and bind an unanswered approval draft to this exact run and request.',
    'draft-initial-authority': 'Open the first editable authority declaration for this prepared run, preserving existing answers and deriving its requirements.',
    'draft-authority-update': 'Draft execution, selection or canonical-use grants, or an evidenced protected-criteria replacement, under registered authority.',
    'execute': 'Apply the separate execution decisions, then dispatch or hand the exact request to its external host once.',
    'resume': 'Recover the saved execution. A claimed external call shows its task lookup when supported. --watch polls pending '
              'dispatcher tasks.',
    'draft-outcome': "Write an evidenced non-execution statement for a claimed dispatcher or external host call.",
    'status': 'Report each run by preparation, readiness, submission, capture, review and disposition.',
    'authority-import': 'Import a work task\'s first complete authority declaration, or update its registered authority with the observed predecessor.',
    'recover-publication': 'Register the intact saved run or candidate child after its publication was interrupted.',
    'staging-cleanup': "List one ended operation's unpublished staging, unclaimed journals and unrecoverable publications.",
    'logs': 'List automatic operation logs, or aggregate recorded calls, reading, edits and time with --summary.',
    'logs-export': 'Copy operation logs to a new directory with a manifest of what it includes.',
    'logs-cleanup': 'List diagnostic operation logs that may be deleted; production records stay.',
    'handoff-intent': 'Show the exact direction operation that a handoff needs authorized.',
    'handoff': 'Record a conversation or manual handoff that happened under an exact direction authorization.',
    'external-intent': 'Show the exact submission operation that an external host call needs authorized.',
    'claim-external': 'Commit the boundary before an external host invokes its tool under an exact authorization.',
    'receive-external': 'Receive actual response files and images and settle the existing host call. Responses from '
                        'a registered host-call adapter must match the prepared task identity.',
    'workspace': 'Read the exact input, decision basis, candidate observation or review context without editing records.',
    'read-report': 'Read complete retained report values in bounded pages; prompt-check separates chosen meanings from their search histories.',
    'draft-authorization': 'Write an unanswered authorization request for one exact operation intent.',
    'authorize': 'Record a completed authorization request for one exact operation of a run.',
    'capture': 'Record a received result file as a candidate of the run.',
    'draft-review': 'Write the unanswered review form of a saved authored revision or one generated candidate.',
    'review': 'Record a completed review of one candidate.',
    'draft-disposition': 'Write the form that records a candidate as not selected.',
    'disposition': 'Record an explicit decision that a candidate is not selected.',
    'candidate-status': "Show one candidate's evaluation and disposition.",
    'draft-selection': 'Write the selection form of one reviewed candidate.',
    'draft-acceptance': 'Write one exact reviewed-result decision for delivery or an existing Studio slot.',
    'accept': 'Apply or recover the reviewed decision, its requested scope and production completion.',
    'selection-intent': 'Show the exact selection operation that a selection file needs authorized.',
    'select': 'Record an authorized selection of a reviewed candidate.',
    'revision-intent': 'Show the exact edit operation that a reviewed repair needs authorized.',
    'revise': 'Prepare a revised task as a new run under an authorized edit of a reviewed repair, or return that run once it exists.',
    'draft-adoption': 'Write one unanswered canonical-use decision, or reassess an existing claim under current authority.',
    'adopt': 'Apply one authored adoption decision, or recover its exact recorded claim.',
    'complete': 'Complete the work task with its required authored results or current selected execution result.',
    'impact': 'Compare a run with its current sources and list what each change affects.',
}
# Every readiness value status reports, with what it tells about the run.
READINESS_HELP = {
    'ready': 'The saved run is usable and nothing reported here blocks the next action; '
             'source-change notices do not select a different revision.',
    'authorization_required': 'A prepared operation of this unsent run has no exact authorization yet; '
                              'draft-execution writes the decision file that execute applies.',
    'configuration_required': 'The next provider step needs a credential that its selected authentication source '
                              'does not supply.',
    'blocked': 'The saved run or fixed runtime cannot be used, or current authority or another execution '
               'requirement prevents continuation; readiness_diagnostics names the required repair.',
    'not-applicable': 'The run is completed or abandoned; it is shown from its retained records and is not compared.',
    'unchecked': 'The run is open and its work task is completed or abandoned, so the view of the whole Studio did '
                 'not compare it; --run RUN compares it.',
    'saved': 'An authored revision whose save is recorded.',
    'published': 'An authored revision published before its save was recorded; record-save records it.',
}
# task_disposition belongs to the run; its work task closes on its own record.
DISPOSITION_HELP = {
    'open': 'The run has neither a completion nor an abandonment; its work task may already be closed.',
    'completed': 'The run holds its completion.',
    'abandoned': 'The run was abandoned.',
}


def _status_epilog() -> str:
    import textwrap
    def block(title: str, values: dict) -> str:
        width = max(map(len, values))
        return title + ':\n' + '\n'.join(
            textwrap.fill(text, 100, initial_indent=f'  {name.ljust(width)}  ', subsequent_indent=' ' * (width + 4))
            for name, text in values.items())
    return (block('readiness values', READINESS_HELP) + '\n\n'
            + block('task_disposition values, of the run and not of its work task', DISPOSITION_HELP)
            + '\n\nBoth status views omit operation log IDs and counts. Follow each run\'s logs_action\n'
              'or use logs --root STUDIO --run RUN to list its retained operations.')


# One sentence for each option, by destination; a (command, destination) entry is more specific.
OPTION_HELP = {
    'root': 'The studio directory that holds the production records.',
    'run': 'ID of the prepared run.',
    'task': 'Studio-relative task JSON file; a file only, not stdin.',
    'out': 'New studio-relative file to write; an existing file is never replaced.',
    'out_dir': 'New studio-relative directory to write.',
    'decisions_file': 'Completed execution decision file from draft-execution, or - for stdin.',
    'outcome_file': "Statement from a recorded outcome actor that the exact claimed call did not execute; evidence contains path/locator selections whose hashes are derived. Use draft-outcome, or - for stdin. Uncertain calls remain unresolved.",
    'grant': 'ID of the grant the drafted decisions use.',
    'expected_event': 'Digest of the current authority event that this import replaces; omit for the first import.',
    'failed': 'Only operations that failed or did not finish.',
    'recipient': 'Who receives the consumer.',
    'method': 'How the consumer is handed over.',
    'authorization': 'Digest of the authorization event that covers this operation.',
    'count': 'Number of outputs the host call makes.',
    'candidate': 'Digest of the candidate event.',
    'artifact': 'Studio-relative file that was received; a file only, not stdin.',
    'note': 'Where the received file came from.',
    'intent': 'Operation intent JSON from an intent command, or - for stdin.',
    'repair': 'ID of the repair in the latest review of the candidate.',
    'character': 'Studio character ID.',
    'iteration': 'Studio iteration ID of the candidate.',
    'registration_record': 'Catalog registration record of a catalog adoption, or - for stdin.',
    'pack_dir': 'Pack directory that receives a catalog adoption.',
    'without_streams': 'Leave stdout.log and stderr.log out of the export.',
    'from_run': 'Saved run of the same work task and production to start from.',
    'choices': 'Editable choices file from draft-inputs.',
    'draft': 'Save unfinished authored text with its unresolved choices instead of claiming finished model input.',
    'focus': 'Craft layer to consult.',
    'inspect': 'Craft asset IDs to show in full.',
    'consultation': 'Studio-relative craft consultation report to apply.',
    'decisions': 'Studio-relative decisions about the consulted craft assets.',
    'spec': 'Studio-relative production specification the decisions annotate.',
    ('status', 'run'): 'Report only this run; an open run is compared with its current sources even after its work task closed.',
    ('logs', 'run'): 'Only operations linked to this run.',
    ('logs-export', 'run'): 'Only operations linked to this run.',
    ('logs', 'root'): 'Studio whose logs to list; without it, the configuration directory.',
    ('logs-export', 'root'): 'Studio whose logs to export; without it, the configuration directory.',
    ('logs-cleanup', 'root'): 'Studio whose logs to assess; without it, the configuration directory.',
    ('logs-export', 'out'): 'New directory for the export; relative to --root, or absolute without --root.',
    ('draft-execution', 'out'): 'Studio-relative execution decision file; preserve an existing file unless --replace explicitly refreshes this same run\'s draft.',
    ('logs', 'operation'): 'Only this operation ID.',
    ('staging-cleanup', 'operation'): 'Owner operation ID whose items --apply removes.',
    ('staging-cleanup', 'apply'): 'Remove the eligible items of --operation; without it, only list them.',
    ('authority-import', 'file'): 'Complete authority declaration, or a run-bound addition to registered authority; use - for stdin.',
    ('authorize', 'file'): 'Completed authorization request file, or - for stdin.',
    ('review', 'file'): 'Completed review file from draft-review, or - for stdin.',
    ('deliver', 'file'): 'Receipt identifying actual presentation or attachment evidence, or - for stdin.',
    ('review-authored', 'file'): 'Completed common review form from draft-review, with observed evidence and limitations, or - for stdin.',
    ('select', 'file'): 'Completed selection file from draft-selection, or - for stdin.',
    ('accept', 'file'): 'Completed owner decision from draft-acceptance, or - for stdin; omit to resume the recorded selection.',
    ('adopt', 'file'): 'Completed canonical-use decision from draft-adoption, or - for stdin; derives approval and exact authorization.',
    ('adopt', 'claim'): 'Exact adoption claim to recover from retained approval and evidence; no new adoption decision is made.',
    ('draft-adoption', 'influence'): 'Required for a new adoption: intended reusable influence. A --claim keeps its recorded influence.',
    ('draft-adoption', 'scope'): 'Destination for the current selection (default sheet); catalog also publishes the chosen record in a pack. A --claim keeps its scope.',
    ('draft-adoption', 'claim'): 'Retained adoption claim to reassess under current authority without changing its approval or destination.',
    ('selection-intent', 'file'): 'Completed selection file from draft-selection, or - for stdin.',
    ('disposition', 'file'): 'Completed disposition file from draft-disposition, or - for stdin.',
    ('revise', 'task'): 'Studio-relative revised task JSON file; a file only, not stdin.',
    ('revision-intent', 'task'): 'Studio-relative revised task JSON file; a file only, not stdin.',
}
# File inputs that accept - for stdin.
STDIN_INPUTS = ('decisions_file', 'file', 'request', 'intent', 'outcome_file', 'registration_record', 'changes_file', 'prompt_file')
# Arguments that name a studio file.
FILE_ARGUMENTS = STDIN_INPUTS + ('task', 'choices', 'artifact', 'artifacts', 'response_file', 'submission_file',
                               'source_row', 'instruction_file', 'approval_evidence', 'value_file', 'criteria_file', 'receipt_file')

SUMMARY_COMMANDS = frozenset({'status', 'check', 'prepare', 'save', 'authority-import', 'draft-execution', 'draft-initial-authority',
    'execute', 'resume', 'draft-inputs', 'stage-inputs', 'inspect-inputs', 'build-inputs', 'acquire-source', 'edit-choices',
    'draft-principal-approval', 'draft-authority-update', 'draft-acceptance', 'draft-adoption',
    'workspace', 'draft-review', 'variant', 'repeat', 'iterate'})


def build_parser():
    """The complete command interface, each command and option with its one-sentence help."""
    from route_reading import PRODUCTION_CONTEXT_COMMANDS, add_context_arguments
    parser = _operation_context.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    add_input_arguments(sub)
    add_craft_arguments(sub)
    add_variation_arguments(sub)
    sub.add_parser('new-production-id', help='Assign an explicit stable identity to a new production series.',
                   description='Assign an explicit stable identity to a new production series.')
    for name in COMMAND_HELP:
        p = sub.add_parser(name, help=COMMAND_HELP[name], description=COMMAND_HELP[name])
        p.add_argument('--root', type=Path, required=name not in {'logs', 'logs-export', 'logs-cleanup'})
        if name not in {'plan', 'advance', 'iterate', 'prepare', 'check', 'save', 'authority-import', 'staging-cleanup', 'logs', 'logs-export', 'logs-cleanup', 'status', 'acquire-source', 'edit-choices', 'record-external-upload', 'external-upload-payload', 'read-report'}:
            p.add_argument('--run', required=True)
        if name in PRODUCTION_CONTEXT_COMMANDS:
            add_context_arguments(p)
        if name == 'iterate':
            from pack_runtime_cli import add_pack_runtime_arguments
            p.add_argument('--from', dest='source_run', required=True, metavar='RUN',
                           help='Saved dispatcher or external image run whose input starts this trial.')
            p.add_argument('--out-dir', required=True,
                           help='Directory below Studio work/. A new directory requests one trial; reuse it to resume that trial.')
            edits = p.add_mutually_exclusive_group()
            edits.add_argument('--choices', help='Current editable choices reopened from --from; omit edits to repeat the saved input.')
            edits.add_argument('--replace-text', nargs=2, metavar=('OLD', 'NEW'),
                               help='Change one unique literal prompt passage at its ordinary amendment owner; requires --reason.')
            p.add_argument('--reason', help='Actual reason for --replace-text; other editable choices retain their own commission.')
            p.add_argument('--receipt-file', help='Studio-relative JSON containing actual receive-external fields, including response_file, final and reason; omit to fill the returned result answer file.')
            add_pack_runtime_arguments(p)
            p.epilog = ('Complete each returned answer_file from the actual instruction, then rerun next_action. '
                'inputs-required needs current reading or authored choices; authority-required needs initial authority; '
                'execution-decision-required needs actual review and approval; host-call-required exposes the exact '
                'request for one external host invocation; host-result-required needs that same call\'s actual response; '
                'result-received retains its receipt; execution-status reports dispatcher recovery. The CLI cannot '
                'invoke a host tool. After a claim, resume or receive its result; never resubmit to resolve an unknown '
                'outcome. A separate --out-dir is an explicit new trial. No answer or receipt is inferred.')
        if name == 'read-report':
            from production_report_view import REPORT_PAGE_BYTES
            p.add_argument('--report', required=True, help='Studio-relative full_report path returned by an operation summary; the saved report remains unchanged.')
            p.add_argument('--report-sha256', help='Expected complete report digest, carried by generated read and continuation actions.')
            p.add_argument('--projection', choices=['full', 'prompt-check'], default='full',
                help='Read the exact selected JSON value, or prompt-check with complete selected definitions, shared categories and links to chosen entries\' search histories. Unresolved entries retain candidates.')
            p.add_argument('--pointer', default='', help='Exact JSON Pointer within the saved report; use /prompt_check for its prompt check, or follow an evidence action.')
            p.add_argument('--unit', type=int, default=0, help='View unit returned by next_action or replay_action.')
            p.add_argument('--offset', type=int, default=0, help='UTF-8 byte offset within that unit, returned by its continuation.')
            p.add_argument('--page-bytes', type=int, default=REPORT_PAGE_BYTES,
                help=f'Maximum complete JSON output bytes including navigation, default {REPORT_PAGE_BYTES}; at least 1024. No source text is omitted. Lower the budget and replay if the host truncates a page.')
            p.epilog = ('Follow next_action until progress.complete is true. A page may contain part of a long original; '
                'its unit pointer, hash, total size and byte range identify the continuation. Use replay_action for '
                'an output the host did not fully display. This read performs no search, choice, review, authority '
                'change or route-reading issuance. Full report and per-entry search evidence remain separately readable. '
                'See references/runtime/production-workflow.md#continue-according-to-the-actual-result.')
        if name in {'plan', 'advance'}:
            p.add_argument('--file', help='Studio-relative work request for plan, or the plan.json to inspect/refresh/advance. '
                'Omit to continue the active task\'s plan; plan otherwise writes a small unanswered request.')
            p.epilog = ('A request selects source and result once. Source names choices, run, request, batch, '
                'or an imported owner. Result scope is save, prepared-input, delivery-only, studio-slot, sheet, '
                'catalog or withdraw. Example: {"source":{"run":"RUN"},'
                '"result":{"scope":"sheet","influence":"identity"}}. '
                'Each returned answer_file contains only the current authored judgment. Complete it and use '
                'advance again; bindings, independent formal events and ledger updates are derived. '
                'See references/runtime/production-work-plan.md and '
                'schemas/authoring/production-work-request.schema.json for complete examples and conditions.')
            p.add_argument('--item', dest='items', action='append', metavar='NAME',
                help='Inspect or advance only this named item in the saved plan. Repeat for a subset. '
                     'Omit to handle the whole plan. Dependencies still require their own completed results.')
            if name == 'plan':
                p.add_argument('--add-item', metavar='NAME',
                    help='Add an independent named request to the current unfinished plan or --file PLAN. '
                         'Use --request-file and --scope, optionally --from-run for a new branch.')
                from production_work_plan import add_request_arguments
                from pack_runtime_cli import add_pack_runtime_arguments
                add_request_arguments(p)
                add_pack_runtime_arguments(p)
                p.epilog = ('For one result, select --run, --choices, --request-file or --batch and --scope. '
                    'Example: plan --root STUDIO --run RUN --scope sheet --influence identity. '
                    'No request JSON is needed. --file selects an existing plan or a multi-item request. '
                    'The intended scope grants no permission; fill only the current authored answer and continue with advance. '
                    'See references/runtime/production-work-plan.md for the complete workflow.')
            else:
                p.add_argument('--jobs', type=int, default=1, metavar='N',
                    help='At most N concurrent dispatcher submissions from independent ready items and '
                         'candidate calls with completed execution decisions. Default 1. No extra outputs, '
                         'approvals or retries are implied.')
                p.add_argument('--answer-file',
                    help='Exact pending answer_file returned by this plan; pair with --answer-json to save an answer and continue.')
                p.add_argument('--answer-json',
                    help='Complete authored answer as an inline JSON object. Saves through the plan owner before continuing; '
                         'does not invent authority, review, selection or completion.')
            p.epilog += (' After individually reviewing the candidates of one input, its comparison answer uses '
                'keep as an array of displayed numbers ([] means none), use as one kept number or null, and actor '
                'and reason for explicit nonselection. Set use to a kept number to select it; null defers selection '
                'even when just one candidate is kept. For one actual candidate, its existing curation answer includes '
                'candidate_decision.use, default true; set it false and name the deciding actor to keep none. '
                'No selection keeps the work open for revision and never resends. '
                'Result counts distinguish requested, returned and acquired; a terminal shortfall leaves work required '
                'while permitting selection from acquired candidates. '
                'The named destination retains its separate authority and adoption decisions.')
        if name in {'status', 'logs', 'logs-export'}:
            p.add_argument('--run')
        if name == 'logs':
            p.add_argument('--summary', action='store_true',
                help='Aggregate recorded command and stage times, reading bytes, structured edits, recovery calls '
                     'and current plan observations. Unknown host or active author time remains unmeasured; '
                     'stage times are inclusive and may overlap. Cannot combine with --failed.')
        if name == 'status':
            p.epilog, p.formatter_class = _status_epilog(), argparse.RawDescriptionHelpFormatter
            p.add_argument('--view', choices=['summary', 'full'], default='summary',
                           help='Current run, all blocker locations and next actions with bounded history, '
                                'diagnostic_ids/action_ref links and total/omitted/full_report counts, '
                                'or full current evidence and declarations.')
        if name == 'execute':
            p.add_argument('--decisions-file')
        if name == 'acquire-source':
            p.add_argument('--choices', required=True, help='Current Studio-relative editable choices.json.')
            p.add_argument('--source-row', required=True,
                help='Studio-relative JSON file containing one public ProductionTask source row: id, path, role, '
                     'disposition, locator, reason and any identity.subject_ids/selectors. Acquisition derives the task sources.')
        if name == 'external-upload-payload':
            p.add_argument('--choices', required=True, help='Studio-relative draft owning the selected image reference.')
            p.add_argument('--reference', required=True, help='Exact authored reference ID returned by its upload action.')
            p.add_argument('--carrier', required=True, help='Saved upload carrier named by that action.')
            p.add_argument('--offset', type=int, default=0, help='Byte offset returned by the preceding payload chunk.')
            p.add_argument('--carrier-sha256', help='Expected digest from the upload action or first payload chunk.')
        if name == 'record-external-upload':
            p.add_argument('--choices', required=True, help='Studio-relative draft owning the selected image reference.')
            p.add_argument('--reference', required=True, help='Exact authored reference ID returned by its upload action.')
            p.add_argument('--carrier', required=True, help='Saved upload carrier named by that action.')
            p.add_argument('--response', dest='response_file', required=True,
                           help='Actual provider response already saved in this Studio; this operation sends nothing.')
            p.add_argument('--value-pointer',
                           help='Optional JSON array locating the returned media identifier; omission derives the unique '
                                'mediaUUID from the actual saved host response.')
            p.add_argument('--carrier-sha256', required=True, help='Carrier digest printed by the original upload action.')
        if name == 'edit-choices':
            p.add_argument('--choices', required=True, help='Current Studio-relative editable choices.json.')
            selection = p.add_mutually_exclusive_group(required=True)
            selection.add_argument('--pointer',
                help='JSON Pointer of one authored owner or its child; use explain-inputs to locate editable fields. '
                     'In Windows Git Bash, prefix the command with MSYS_NO_PATHCONV=1 to preserve the pointer.')
            selection.add_argument('--edits-json',
                help='Inline JSON array of edits, each with pointer, optional operation and a value for add/replace. '
                     'Publish all edits together; any invalid edit leaves the draft unchanged.')
            selection.add_argument('--edits-file',
                help='Studio-relative JSON file containing the same array accepted by --edits-json.')
            p.add_argument('--operation', choices=('add', 'replace', 'remove'), default='replace',
                help='Apply the JSON Pointer operation; replace by default. Array add inserts and a final - appends.')
            value = p.add_mutually_exclusive_group()
            value.add_argument('--value-file',
                help='Studio-relative JSON file containing the exact new value; use this or --value-json for add/replace.')
            value.add_argument('--value-json',
                help='Exact new value as inline JSON, including a quoted string, null, number, object or array; omit for remove.')
            p.epilog = ('Edits retain unfinished authoring judgments and check the registered identity-source boundary before '
                'publishing. Selected delivery and document files own their content; generated bindings and measurements '
                'remain with their builders. A refused identity-source change returns the retained actual proposal and '
                'an explicit draft-inputs --choices action to continue it as compose.')
        if name == 'draft-principal-approval':
            p.add_argument('--instruction-file', required=True, help='Studio-relative UTF-8 file with the actual instruction, retained verbatim.')
            p.add_argument('--actor', required=True, help='The actual instructing principal; drafting does not assert approval.')
        if name == 'draft-initial-authority':
            p.epilog = ('--out names this task\'s editable initial declaration. An existing file is reopened unchanged. '
                'The report supplies required_validation_mode and unanswered fields. Complete issuer, evidence, '
                'actor, permission scope and stop conditions from the actual instruction, then follow next_action. '
                'Drafting records no authority or execution. Use draft-authority-update after authority is registered.')
        if name == 'draft-execution':
            p.add_argument('--replace', action='store_true', help='Regenerate an existing execution draft for this same run; preserve its previous bytes and leave current judgments unanswered.')
            p.epilog = ('The report includes form_guidance with permitted conclusions, stop evidence requirements and '
                'synthetic examples. Rendition conclusions are satisfied, not-satisfied or unmeasured; only satisfied '
                'with an actual reason can execute. Every stop assessment needs id, boolean clear and nonempty '
                'evidence. After authority changes stop definitions, use --replace and reassess the current form.')
        if name == 'draft-authority-update':
            from reference_contract import INTENDED_INFLUENCES
            p.add_argument('--approval-evidence', help='Studio-relative file containing actual approval evidence for this run; absent evidence leaves decisions unanswered.')
            p.add_argument('--phase', choices=['execution', 'selection', 'adoption', 'criteria'], default='execution',
                help='execution drafts direction/submission; selection drafts select/delivery for --candidate; adoption derives adopt/canon from the selected scope; criteria replaces affected protected requirements from --criteria-file within the same task.')
            p.add_argument('--criteria-file', help='For --phase criteria, a Studio-relative current choices.json, complete task, or JSON criteria array. The source --run supplies the same task and production baseline; changed protection requires actual instruction evidence.')
            p.add_argument('--candidate', help='Required reviewed candidate for selection; adoption derives the current selected candidate, or verifies this explicit one.')
            p.add_argument('--scope', choices=['sheet', 'catalog'], help='Adoption destination; defaults to sheet for --phase adoption.')
            p.add_argument('--influence', choices=INTENDED_INFLUENCES, help='Required intended canonical influence for --phase adoption.')
            p.add_argument('--registration-record')
            p.add_argument('--pack-dir', type=Path)
            p.epilog = ('Requires registered authority. For the first declaration, use '
                'draft-initial-authority --root STUDIO --run RUN --out FILE, complete its unanswered choices, then '
                'follow its authority-import action without --expected-event. This command preserves existing grants and derives '
                'the predecessor from current registered authority. --phase criteria retains unaffected grants and '
                'asks for explicit replacement protection and reasons only on affected grants; it does not execute a run.')
        if name == 'resume':
            from execution_watch_options import WATCH_LIMIT_SECONDS
            recovery = p.add_mutually_exclusive_group()
            recovery.add_argument('--outcome-file')
            recovery.add_argument('--watch', action='store_true',
                                  help='Resume, then ask for the provider task again every --interval seconds while it '
                                       'stays pending, registering each output as it finishes, until none is pending '
                                       'or --limit ends.')
            p.add_argument('--interval', type=float, metavar='SECONDS',
                           help='Seconds --watch waits between lookups, the same every time, asking at once. When left '
                                'out, the run\'s sealed service record declares the schedule for its kind of output: '
                                'a first delay after the provider accepted the task, a first wait, and a factor and '
                                'upper bound by which later waits grow. A record that declares none needs --interval.')
            p.add_argument('--limit', type=float, metavar='SECONDS',
                           help='Seconds --watch keeps asking in all, after which it returns the run as a plain resume '
                                f'leaves it; {WATCH_LIMIT_SECONDS} when left out.')
        if name in {'draft-outcome', 'draft-execution', 'logs-export', 'draft-review', 'draft-selection',
                    'draft-authorization', 'draft-disposition', 'draft-acceptance', 'draft-adoption',
                    'draft-principal-approval', 'draft-authority-update', 'draft-initial-authority'}:
            p.add_argument('--out', required=True, help='Editable initial authority file to create or reopen.'
                if name == 'draft-initial-authority' else None)
        if name == 'draft-outcome':
            p.epilog = ('The draft binds run, claim and outcome. Fill actor from the execution\'s recorded '
                        'outcome_actors, reason, and evidence: [{"path": "FILE", "locator": "SCOPE"}]. '
                        'The runtime retains actual bytes and derives hashes. This can record an external host '
                        'call never invoked or a provider request proved not executed; it cannot infer that '
                        'from an error or an inconclusive lookup. Apply with resume --outcome-file; it never '
                        'authorizes another call or replaces a saved result.')
        if name in {'draft-execution', 'draft-authorization', 'draft-acceptance', 'draft-adoption'}:
            p.add_argument('--grant', required=name == 'draft-authorization')
        if name == 'draft-acceptance':
            p.add_argument('--scope', choices=['delivery-only', 'studio-slot'], default='delivery-only',
                           help='Requested result scope; delivery-only leaves Studio acceptance unchanged.')
        if name in {'draft-acceptance', 'draft-adoption'}:
            p.epilog = ('--out contains only the editable decision form. Standard output is a report with choices, '
                        'draft_file, schema, reading_action and next_action. Read the scope-specific knowledge and '
                        'complete the saved file from actual instruction and evidence; use next_action to apply it.')
        if name == 'authority-import':
            p.add_argument('--file', required=True)
            p.add_argument('--expected-event')
            p.epilog = ('For a prepared run\'s first declaration, follow draft-initial-authority and complete its '
                'unanswered choices from actual instruction evidence. evidence.path selects a Studio-relative or '
                'explicit absolute file; import retains its exact bytes and derives a local reference without '
                'changing the authored declaration or its permission choices. Omit '
                '--expected-event until authority is registered. For later changes, use the exact predecessor '
                'in status.authority.update_action; a run-bound addition also retains that predecessor in its draft.')
        if name == 'staging-cleanup':
            p.add_argument('--operation')
            p.add_argument('--apply', action='store_true')
        if name == 'logs':
            p.add_argument('--failed', action='store_true')
            p.add_argument('--operation')
        if name == 'logs-export':
            p.add_argument('--without-streams', action='store_true')
        if name == 'logs-cleanup':
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument('--before', help='Select completed diagnostic operations created before YYYY-MM-DD.')
            group.add_argument('--operation', help='Select one operation ID for cleanup assessment.')
            p.add_argument('--apply', action='store_true', help='Delete eligible diagnostic logs. Omit for a dry-run plan.')
        if name in {'revision-intent', 'revise'}:
            p.add_argument('--task', required=True)
        if name in {'check', 'prepare'}:
            p.epilog = ('Input diagnostics name the source file, field and required_action. Parameter failures include '
                        'the expected value schema or available controls; a combined constraint points to the '
                        'parameter document root. CHECK_NOT_PERFORMED names the failed prerequisite to repair first.')
            source = p.add_mutually_exclusive_group(required=True)
            source.add_argument('--task')
            source.add_argument('--choices')
        if name == 'save':
            p.add_argument('--choices', required=True)
            p.add_argument('--draft', action='store_true')
            p.epilog = ('Save requires a task with authored execution. For an image request, use prepare. '
                'To write only completed prompt text without creating an image, use authoring_work.py export '
                'WORK --pointer /prompt --out FILE. WORK is the actual completed authoring work, including '
                'its applicable target and documents; choices.json is not that work. See '
                'references/runtime/authoring-work.md#inspect-and-deliver.')
        if name in {'prepare', 'check', 'save'}:
            from pack_runtime_cli import add_pack_runtime_arguments
            add_pack_runtime_arguments(p)
        if name in {'handoff', 'handoff-intent'}:
            p.add_argument('--recipient', required=True)
            p.add_argument('--method', required=True, choices=['conversation', 'manual', 'dispatcher'])
        if name in {'handoff', 'claim-external', 'revise'}:
            p.add_argument('--authorization', required=True)
        if name in {'external-intent', 'claim-external'}:
            p.add_argument('--count', type=int, required=True)
        if name in {'draft-selection', 'draft-acceptance', 'draft-disposition', 'candidate-status', 'revision-intent', 'revise'}:
            p.add_argument('--candidate', required=True)
        if name == 'draft-review':
            p.add_argument('--candidate', help='Actual candidate for a generated result; omit for an authored revision.')
            p.epilog = ('--out contains only the unanswered editable review form. Standard output is a report '
                        'with choices (that form), draft_file, review_guide and next_action. The guide names the '
                        'reserved candidate evidence ID, automatic comparison evidence and observation format. '
                        'Complete the saved form from actual observations; submit that file with review or review-authored.')
        if name == 'deliver':
            delivery = p.add_mutually_exclusive_group(required=True)
            delivery.add_argument('--to', help='Studio-relative local destination; an existing different file is a conflict.')
            delivery.add_argument('--file', help='Actual external presentation or attachment evidence, or - for stdin.')
        if name in {'authorize', 'review', 'select', 'selection-intent', 'disposition', 'review-authored'}:
            p.add_argument('--file', required=True)
        if name == 'accept':
            p.add_argument('--file')
        if name == 'adopt':
            chosen = p.add_mutually_exclusive_group(required=True)
            chosen.add_argument('--file')
            chosen.add_argument('--claim')
        if name == 'capture':
            p.add_argument('--artifact', required=True)
            p.add_argument('--note', required=True)
        if name == 'workspace':
            p.add_argument('--phase', required=True, choices=['input', 'decision', 'observe', 'review'],
                           help='input and decision describe the prepared request without --candidate; '
                                'observe exposes --candidate before the assessment basis, and review adds that basis.')
            p.add_argument('--candidate', help='Candidate event ID for observe or review.')
            p.epilog = ('For current Skill originals follow reading.read_action. The decision summary shows prompt-check '
                        'findings and vocabulary counts. Use full_report_action and the displayed JSON locations for '
                        'the complete reading index and saved prompt analysis.')
        if name == 'receive-external':
            p.add_argument('--response', dest='response_file', required=True, help='Actual saved host response file inside the Studio.')
            p.add_argument('--artifact', dest='artifacts', action='append', default=[],
                           help='Received file inside the Studio, named relative to --root or by an absolute path inside it; '
                                'repeat for several files. Copy an outside host file unchanged into the Studio, then '
                                'receive it on the same run; no regeneration is needed.')
            p.add_argument('--image-pointer', dest='image_pointers', action='append', type=json.loads, default=[],
                           help='JSON array of keys/indices selecting a base64 image or image data URL in the response; repeat as needed.')
            p.add_argument('--output-id-pointer', dest='output_id_pointers', action='append', type=json.loads, default=[],
                           help='JSON key/index array selecting each actual provider output ID from the saved response; '
                                'repeat in provider order from the first receipt so partial responses accumulate by identity.')
            p.add_argument('--acquired-output-id-pointer', dest='acquired_output_id_pointers', action='append', type=json.loads, default=[],
                           help='JSON selector for each listed --artifact and --image-pointer, in that combined order; use when acquisition order differs or is partial.')
            p.add_argument('--returned-outputs-pointer', type=json.loads,
                           help='JSON array selector for all outputs the provider returned, including outputs not saved locally.')
            p.add_argument('--output-seed-pointer', dest='output_seed_pointers', action='append', type=json.loads, default=[],
                           help='JSON selector for an exact provider output seed in the saved response; repeat in provider order.')
            p.add_argument('--call', dest='submission_file', help='Actual saved host call, when available.')
            p.add_argument('--request-pointer', type=json.loads, help='JSON key/index array selecting the request in --call; [] selects its root.')
            p.add_argument('--model-identity-pointer', type=json.loads, help='JSON key/index array selecting observed model identity in --call.')
            p.add_argument('--cost-pointer', type=json.loads, help='JSON key/index array selecting actual {currency, amount} in the response.')
            p.add_argument('--pending', action='store_true', help='The host has not delivered its final outcome yet.')
            p.add_argument('--reason', required=True, help='Executor explanation of the observed final or pending outcome.')
            p.epilog = ('When the host saves a returned file outside the Studio, copy that existing file into the '
                'Studio and preserve the original. Pass its Studio-relative path to --artifact and receive it with '
                'the same --run and --response; no new host call is needed. For an inline image in the actual saved '
                'response, --image-pointer selects its base64 or image data URL directly. Use --output-id-pointer '
                'and --output-seed-pointer to retain exact provider identifiers and seeds. --returned-outputs-pointer '
                'counts every entry in this response, even when a local artifact could not be acquired. '
                'output_counts combines saved responses by provider ID; response_output_counts describes only this receipt. '
                'A final provider response keeps missing downloads recoverable on the same run. Different responses '
                'without stable IDs leave the distinct returned total null; no extra generation is started.')
        if name == 'draft-authorization':
            p.add_argument('--intent', required=True)
        if name in {'revision-intent', 'revise'}:
            p.add_argument('--repair', required=True)
        if name == 'draft-adoption':
            from reference_contract import INTENDED_INFLUENCES
            chosen = p.add_mutually_exclusive_group()
            chosen.add_argument('--candidate', help='Verify an explicit candidate; otherwise derive the current selected candidate.')
            chosen.add_argument('--claim')
            p.add_argument('--scope', choices=['sheet', 'catalog'])
            p.add_argument('--influence', choices=INTENDED_INFLUENCES)
            p.add_argument('--registration-record')
            p.add_argument('--pack-dir', type=Path)
        if name == 'adopt':
            from pack_runtime_cli import add_pack_runtime_arguments
            add_pack_runtime_arguments(p)
    for command, child in sub.choices.items():
        if command in SUMMARY_COMMANDS and command != 'status':
            child.add_argument('--view', choices=['summary', 'full'], default='summary',
                help='Show current results with bounded history, diagnostic_ids/action_ref links and '
                     'total/omitted/full_report counts (default), or explicitly select the full JSON result.')
        if child.description is None:
            child.description = next(action.help for action in sub._choices_actions if action.dest == command)
        for action in child._actions:
            if action.help is None and action.dest != 'help':
                action.help = OPTION_HELP.get((command, action.dest), OPTION_HELP.get(action.dest))
    return parser


def _report_diagnostics(result: dict) -> tuple[list[dict], bool]:
    """Collect current report-owned failures, leaving nested history untouched."""
    diagnostics, unclassified = [], False

    def collect(rows) -> bool:
        nonlocal unclassified
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict):
                if row not in diagnostics:
                    diagnostics.append(row)
            else:
                unclassified = True
        return isinstance(rows, list) and bool(rows)

    collect(result.get('diagnostics'))
    if result.get('ok') is False:
        items = result.get('items')
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or item.get('state') not in {'blocked', 'verification-required'}:
                continue
            current = item.get('current')
            owners = [item.get('diagnostic')]
            if isinstance(current, dict):
                owners.append(current.get('diagnostic'))
            if not collect([value for value in owners if value is not None]):
                unclassified = True
        verification = result.get('verification')
        if isinstance(verification, dict) and verification.get('ok') is False:
            explained = collect(verification.get('diagnostics'))
            explained = collect(verification.get('errors')) or explained
            projection = verification.get('projection')
            if isinstance(projection, dict) and projection.get('ok') is False:
                rows = projection.get('diagnostics')
                if not collect(rows):
                    unclassified = True
                explained = True
            if not explained:
                unclassified = True
    return diagnostics, unclassified


def _print_report(args, result: dict, *, runtime_arguments: dict | None = None,
                  context_options: dict | None = None) -> None:
    """Select presentation without changing the outcome of the actual operation."""
    if context_options is not None:
        from route_reading import decorate_context
        result = decorate_context(result, **context_options)
    operation = _operation_context.current()
    if operation is not None:
        diagnostics, unclassified = _report_diagnostics(result)
        errors = [row for row in diagnostics if row.get('severity', 'error') == 'error'
                  and row.get('code') != 'CHECK_NOT_PERFORMED']
        codes = sorted({row['code'] for row in errors if isinstance(row.get('code'), str)})
        if result.get('ok') is False:
            operation.outcome = next((row for row in errors if isinstance(row.get('code'), str)), None)
        operation.event('command_result', ok=result.get('ok', True),
            diagnostic_codes=[row.get('code') for row in diagnostics],
            failure_codes=codes if result.get('ok') is False else [],
            unclassified_failure=result.get('ok') is False and (unclassified or not codes
                or any(not isinstance(row.get('code'), str) for row in errors)),
            state=result.get('state'))
    opening_read = result.pop('opening_read', None) if result.get('state') == 'prompt-draft' else None
    if getattr(args, 'view', 'full') == 'summary' and args.root is not None:
        from production_report_view import present
        result = present(args.root, result, command=args.command,
            run=getattr(args, 'run', None), choices=getattr(args, 'choices', None),
            runtime_arguments=runtime_arguments, context_options=context_options)
    if opening_read is not None:
        import route_reading
        from route_reading_output import PromptDraftOutput
        route_reading.read_page(studio=args.root, stream=PromptDraftOutput(sys.stdout, result),
                                publish_record=True, **opening_read)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


def _studio_arguments(root: Path, args) -> None:
    """Name every file argument relative to the studio root, refusing other forms with the form to use.

    An absolute path is accepted when it lies inside the studio.
    """
    from production_diagnostics import ProductionError
    from production_binding import studio_file

    def normalize(name: str, value: str) -> str:
        if value == '-':
            return value
        option = '--artifact' if name == 'artifacts' else '--' + name.replace('_', '-')
        # A missing task is named here; its compiler reports an unreadable input.
        path = studio_file(root, value, option=option, exists=name != 'task')
        try:
            return path.resolve().relative_to(root).as_posix() if Path(value).is_absolute() else value
        except ValueError as exc:
            repair = ('Copy the existing received file into the studio, preserving the original. Pass the copied '
                      'Studio-relative path to --artifact and retry receive-external with the same --run and '
                      '--response; no regeneration or new host call is needed.' if name == 'artifacts' else
                      'Copy the file into the studio and name it relative to --root.')
            context = ({'root': str(root), 'run': getattr(args, 'run', None),
                        'guidance': {'document_path': 'references/runtime/production-external-execution.md'}}
                       if name == 'artifacts' else {})
            raise ProductionError('INPUT_SCHEMA_INVALID', f'{option} names a file outside the studio: {value}',
                                  phase='arguments', file=str(value), option=option,
                                  required_action=repair, **context) from exc

    for name in FILE_ARGUMENTS:
        value = getattr(args, name, None)
        if value is None:
            continue
        selected = [normalize(name, item) for item in value] if isinstance(value, list) else normalize(name, value)
        setattr(args, name, selected)


def _new_output(root: Path | None, out: str) -> Path:
    """The --out destination, refused when anything already occupies it."""
    from production_binding import new_output
    return new_output(root, out, option='--out')


def _write_new(root: Path, out: str, value: Any) -> None:
    import execution_contract as c
    from production_binding import write_new
    write_new(_new_output(root, out), c.encoded(value), option='--out', value=out)


def _write_decision_draft(root: Path, run: str, kind: str, out: str, value: dict,
                          *, candidate: str | None = None) -> None:
    """Register the exact producer-owned basis before publishing editable answers."""
    import production_operations as operations
    import production_authoring_state
    from production_execution import decision_context
    loaded = operations.read_run(root, run)
    prepared, rows = loaded.prepared, loaded.rows
    grant, scope = None, None
    if kind == 'review':
        reviews = [row for row in rows if row['event'] == 'authored-review'] if candidate is None else [
            row for row in rows if row['event'] == 'review' and row['data']['candidate'] == candidate]
        basis = reviews[-1]['sha256'] if reviews else None
    elif kind == 'selection':
        basis = {'review': value['review'], 'replaces': value['replaces']}
    elif kind == 'acceptance':
        basis = {'review': value['review'], 'expected_slot': value.get('expected_slot'),
                 'expected_placement': value.get('expected_placement'),
                 'expected_selection': value.get('expected_selection'),
                 'authority': value['authority_sha256']}
        grant, scope = value['grant'], value['scope']
    elif kind == 'adoption':
        from production_adoption import decision_basis
        basis = decision_basis(value)
        grant, scope = value['grant'], value['scope']
    elif kind == 'outcome':
        basis = {'claim': value['claim']}
    elif kind == 'execution':
        basis = prepared['input_sha256']
    else:
        raise ValueError('unknown decision draft kind')
    context = decision_context(prepared, candidate=candidate, basis=basis, grant=grant, scope=scope)
    production_authoring_state.remember_decision_draft(root, prepared['task']['task_id'], run,
                                                       kind, out, context=context)
    _write_new(root, out, value)


def _curation_draft_report(root: Path, run: str, kind: str, out: str, choices: dict) -> dict:
    """Keep editable choices separate from the actual scope's reading and apply actions."""
    import production_operations as workflow
    from cli_invocation import python_argv
    from route_reading import curation_action
    loaded = workflow.read_run(root, run)
    command = 'accept' if kind == 'acceptance' else 'adopt'
    reason = ('Complete the selection reason, actual stop judgments and any explicit owner allowance.'
              if kind == 'acceptance' else
              'Complete the canonical approval and reason, confirm shared judgments only where their retained '
              'evidence applies, and author any operation-specific stop replacements.')
    return {'choices': choices, 'draft_file': out, 'schema': f'schemas/authoring/production-{kind}.schema.json',
        'reading_action': curation_action(root, execution=loaded.prepared['task']['execution'], scope=choices['scope']),
        'next_action': {'command': command,
            'argv': python_argv(Path(__file__), command, '--root', str(root), '--run', run, '--file', out),
            'draft': out, 'requires_author_input': True, 'reason': reason},
        'required_action': 'Read the applicable scope through reading_action, then edit only the saved decision '
            'file and follow next_action. The derived bindings need no manual transcription. ' + reason}


def _stdin_inputs(root: Path, args) -> None:
    """Store a JSON input read from stdin as an object of its run, and name it by that object's path.

    Standard input feeds one input per call. Every other JSON input is a file.
    """
    from production_diagnostics import ProductionError
    from production_binding import single_stdin
    single_stdin({'--' + name.replace('_', '-'): getattr(args, name, None) for name in STDIN_INPUTS})
    dashed = [name for name in STDIN_INPUTS if getattr(args, name, None) == '-']
    if not dashed or dashed[0] in ('changes_file', 'prompt_file'):
        return
    import execution_contract as c
    import production_operations as operations
    raw = c.read_input_bytes('-')
    try:
        c.decode(raw)
    except ValueError as exc:
        raise ProductionError('INPUT_SCHEMA_INVALID', 'Standard input is not UTF-8 JSON.', phase='arguments', file='-',
                              pointer='$', cause=str(exc), required_action='Supply one complete JSON document on stdin.') from exc
    base = operations.run_dir(root, args.run) if getattr(args, 'run', None) else c.local(root, 'production', exists=False)
    key = c.object_store(base, raw)
    setattr(args, dashed[0], (base / 'objects' / key).relative_to(root).as_posix())


def main() -> int:
    from production_diagnostics import CompilationError, EXIT_EXECUTION, EXIT_INPUT, exit_code, from_exception, result_exit
    parser = build_parser()
    args = parser.parse_args()
    if args.command == 'new-production-id':
        from pack_manager import generate_uuid7
        print(json.dumps({'production_id': generate_uuid7()}))
        return 0
    import execution_contract as c
    from production_diagnostics import ProductionError
    from route_reading import PRODUCTION_CONTEXT_COMMANDS, resolve_context_options
    name = args.command
    runtime_arguments = None
    context_options = None
    try:
        if name in PRODUCTION_CONTEXT_COMMANDS:
            try:
                context_options = resolve_context_options(args)
            except ValueError as exc:
                raise ProductionError('INPUT_ARGUMENT_INVALID', str(exc), phase='arguments',
                    required_action='Use the current --reading-context ID or start with --fresh-context. '
                                    'See --help for accepted source-page limits.') from exc
        # The user's explicit CLI root may be a volume/system alias. Resolve that
        # choice once, then recheck the canonical ancestors at every internal use.
        # Paths beneath it never gain permission to follow symbolic links.
        args.root = root = c._root(args.root.resolve()) if args.root is not None else None
        if getattr(args, 'out', None) is not None and name not in {'draft-initial-authority', 'draft-execution'}:
            _new_output(root, args.out)
        if root is not None:
            _studio_arguments(root, args)
            _stdin_inputs(root, args)
        if name in {'plan', 'prepare', 'check', 'save', 'retarget'}:
            from pack_runtime_cli import has_pack_runtime_arguments
            if has_pack_runtime_arguments(args):
                from production_input_adapters import configure_runtime
                runtime_arguments = configure_runtime(args, parser)
            elif getattr(args, 'choices', None):
                from production_authoring_state import registered_runtime_arguments
                runtime_arguments = registered_runtime_arguments(root, args.choices)
        if name == 'iterate':
            import production_iteration
            result = production_iteration.command(args, parser, reading_options=context_options)
        elif name in {'plan', 'advance'}:
            import production_work_plan
            if name == 'plan':
                request = production_work_plan.request_from_arguments(root, args)
                if args.add_item is not None:
                    if args.items or request is None:
                        raise ValueError('Use --add-item NAME with --request-file and --scope, without --item.')
                    import production_plan_items
                    result = production_plan_items.add(root, args.file, args.add_item, request)
                else:
                    result = production_work_plan.create(root, args.file, request=request, items=args.items)
            else:
                result = production_work_plan.advance(root, args.file, items=args.items, jobs=args.jobs,
                    answer_file=args.answer_file, **({} if args.answer_json is None else {
                        'answer': c.decode(args.answer_json.encode('utf-8'))}))
        elif name in CRAFT_COMMANDS:
            import craft_consultation
            result = craft_consultation.command(args, parser)
        elif name in {'variant', 'repeat', 'retarget'}:
            import production_variation
            from production_input_adapters import using_runtime
            with using_runtime(runtime_arguments):
                result = production_variation.command(args, parser)
        elif name in INPUT_COMMANDS:
            import production_inputs
            result = production_inputs.command(args, parser)
        elif name == 'acquire-source':
            from production_source_acquisition import acquire_source
            result = acquire_source(root, args.choices, args.source_row)
        elif name == 'external-upload-payload':
            from production_external_inputs import upload_payload
            result = upload_payload(root, args.choices, args.reference, args.carrier,
                                    offset=args.offset, carrier_sha256=args.carrier_sha256)
        elif name == 'record-external-upload':
            from production_external_inputs import record_upload
            result = record_upload(root, args.choices, args.reference, args.carrier, args.response_file,
                                   None if args.value_pointer is None else c.decode(args.value_pointer.encode('utf-8')),
                                   args.carrier_sha256)
        elif name == 'edit-choices':
            from production_choice_edits import edit_choices
            from execution_contract import decode
            inline = {} if args.value_json is None else {'value': decode(args.value_json.encode('utf-8'))}
            result = edit_choices(root, args.choices, args.pointer,
                operation=args.operation, value_file=args.value_file,
                edits=None if args.edits_json is None else decode(args.edits_json.encode('utf-8')),
                edits_file=args.edits_file, **inline)
        elif name == 'draft-initial-authority':
            from production_authority_drafts import open_initial_authority
            result = open_initial_authority(root, args.run, args.out)
        elif name in {'draft-principal-approval', 'draft-authority-update'}:
            from production_execution import draft_principal_approval, draft_authority_update
            result = (draft_principal_approval(root, args.run, args.instruction_file, args.actor)
                if name == 'draft-principal-approval' else
                draft_authority_update(root, args.run, args.approval_evidence,
                    phase=args.phase, candidate=args.candidate, scope=args.scope, influence=args.influence,
                    registration_file=args.registration_record, pack_dir=args.pack_dir,
                    criteria_file=args.criteria_file))
            _write_new(root, args.out, result['choices'])
            result['draft_file'] = args.out
            if name == 'draft-authority-update':
                from cli_invocation import python_argv
                result['next_action'] = {'command': 'authority-import',
                    'argv': python_argv(Path(__file__), 'authority-import', '--root', str(root),
                        '--file', args.out, '--expected-event', result['choices']['expected_event']),
                    'requires_author_input': True,
                    'reason': 'Complete the actual authority choices in the saved draft, then import with this predecessor.'}
            else:
                result['approval_selection'] = {'path': args.out, 'locator': 'whole'}
                result['required_action'] += (' After recording the actual approval judgment, use approval_selection '
                    'as principal_approval in the execution decision; the same file can supply --approval-evidence '
                    'to draft-authority-update when current grants need additions.')
        elif name == 'draft-disposition':
            import production_operations as operations
            result = operations.draft_disposition(root, args.run, args.candidate)
            _write_new(root, args.out, result)
        elif name == 'disposition':
            import production_operations as operations
            result = operations.disposition(root, args.run, args.file)
        elif name == 'candidate-status':
            import production_operations as operations
            result = operations.candidate_state(root, args.run, args.candidate)
        elif name == 'check':
            from production_compiler import check_task
            from production_input_adapters import using_runtime
            with using_runtime(runtime_arguments):
                if args.choices:
                    import production_inputs
                    compiled_choices = production_inputs.compile_choices(root, args.choices,
                                                                          runtime_arguments=runtime_arguments)
                    try:
                        result = compiled_choices.report
                        if result.get('execution_plan') is not None:
                            result['execution_plan']['run'] = None
                    finally:
                        if compiled_choices.directory is not None:
                            shutil.rmtree(compiled_choices.directory)
                else:
                    result = check_task(root, args.task)
        elif name == 'save':
            import production_operations as operations
            from production_input_adapters import using_runtime
            with using_runtime(runtime_arguments):
                result = operations.save(root, args.choices, draft=args.draft)
        elif name == 'record-save':
            from production_authored import record_save
            result = record_save(root, args.run)
        elif name == 'deliver':
            import production_operations as operations
            result = operations.deliver(root, args.run, args.file, destination=args.to)
        elif name == 'review-authored':
            import production_operations as operations
            result = operations.review_authored(root, args.run, args.file)
        elif name == 'draft-execution':
            from production_execution import draft_execution
            import production_authoring_state
            import production_decisions
            result = draft_execution(root, args.run, args.grant)
            result.update(production_decisions.write_draft(root, args.run, args.out, result['choices'],
                                                         replace=args.replace))
            result['next_action'] = production_authoring_state._action(root, 'execute',
                '--run', args.run, '--decisions-file', args.out,
                reason='Complete the selected authority and decisions, then execute this exact saved draft.')
        elif name == 'execute':
            from production_execution import execute
            result = execute(root, args.run, decisions_file=args.decisions_file)
        elif name == 'authority-import':
            import production_store as store
            result = store.import_authority(root, args.file, expected=args.expected_event, report_changes=True)
        elif name == 'recover-publication':
            from production_compiler import recover_publication
            result = recover_publication(root, args.run)
        elif name == 'staging-cleanup':
            from production_compiler import staging_cleanup
            result = staging_cleanup(root, operation_id=args.operation, apply=args.apply)
        elif name == 'logs':
            if args.summary:
                if args.failed:
                    raise ProductionError('INPUT_ARGUMENT_INVALID', '--summary includes every selected outcome.',
                        phase='arguments', required_action='Omit --failed when using logs --summary; '
                            'the summary separates failed, waiting and incomplete calls.')
                import operation_metrics
                result = operation_metrics.summarize(root, run=args.run, operation_id=args.operation)
            else:
                result = {'operations': _operation_context.list_operations(root, run=args.run, failed=args.failed, operation_id=args.operation)}
        elif name == 'logs-export':
            result = _operation_context.export_logs(root, _new_output(root, args.out), run=args.run,
                                                     include_streams=not args.without_streams)
        elif name == 'logs-cleanup':
            result = _operation_context.cleanup_logs(root, before=args.before, operation_id=args.operation, apply=args.apply)
        elif name == 'resume':
            from production_execution import resume, watch
            times = {key: value for key, value in (('interval', args.interval), ('limit', args.limit)) if value is not None}
            if args.watch:
                result = watch(root, args.run, **times)
            elif times:
                raise ProductionError('INPUT_ARGUMENT_INVALID', '--interval and --limit set the waits of resume --watch.',
                                      phase='arguments', run=args.run,
                                      required_action='Add --watch to keep asking while the provider task is pending, or '
                                                      'leave out --interval and --limit to ask once.')
            else:
                result = resume(root, args.run, outcome_file=args.outcome_file)
        elif name == 'draft-outcome':
            from production_execution import draft_outcome
            result = draft_outcome(root, args.run)
            _write_decision_draft(root, args.run, 'outcome', args.out, result)
        elif name == 'prepare':
            import production_operations as operations
            from production_input_adapters import using_runtime
            with using_runtime(runtime_arguments):
                result = operations.prepare(root, args.task, choices=args.choices)
        elif name == 'handoff-intent':
            import production_operations as operations
            result = operations.handoff_intent(root, args.run, args.recipient, args.method)
        elif name == 'handoff':
            import production_operations as operations
            result = operations.handoff(root, args.run, args.recipient, args.method, args.authorization)
        elif name == 'external-intent':
            import production_operations as operations
            result = operations.external_intent(root, args.run, args.count)
        elif name == 'claim-external':
            import production_operations as operations
            from production_execution import external_instruction
            claim = operations.claim_external(root, args.run, args.count, args.authorization)
            result = external_instruction(root, args.run, claim=claim)
        elif name == 'draft-authorization':
            import production_operations as operations
            result = operations.draft_authorization(root, args.run, args.grant, c.load(c.local(root, args.intent)))
            _write_new(root, args.out, result)
        elif name == 'authorize':
            import production_operations as operations
            result = operations.authorize(root, args.run, args.file)
        elif name == 'receive-external':
            import production_operations as operations
            result = operations.receive_external(root, args.run, response_file=args.response_file, artifacts=args.artifacts,
                image_pointers=args.image_pointers, final=not args.pending, reason=args.reason,
                submission_file=args.submission_file, request_pointer=args.request_pointer,
                model_identity_pointer=args.model_identity_pointer, cost_pointer=args.cost_pointer,
                output_id_pointers=args.output_id_pointers,
                acquired_output_id_pointers=args.acquired_output_id_pointers,
                returned_outputs_pointer=args.returned_outputs_pointer,
                output_seed_pointers=args.output_seed_pointers)
        elif name == 'workspace':
            from production_workspace import workspace
            result = workspace(root, args.run, phase=args.phase, candidate=args.candidate)
        elif name == 'read-report':
            from production_report_view import read_report
            result = read_report(root, args.report, report_sha256=args.report_sha256,
                projection=args.projection, pointer=args.pointer, unit=args.unit,
                offset=args.offset, page_bytes=args.page_bytes)
        elif name == 'capture':
            import production_operations as operations
            result = operations.capture(root, args.run, args.artifact, args.note)
        elif name in {'draft-review', 'draft-selection'}:
            import production_operations as operations
            function = operations.draft_review if name == 'draft-review' else operations.draft_selection
            result = function(root, args.run, args.candidate)
            guide = (operations.review_authoring_guide(root, args.run, args.candidate, review_file=args.out)
                     if name == 'draft-review' else None)
            _write_decision_draft(root, args.run, name.removeprefix('draft-'), args.out, result,
                                  candidate=args.candidate)
            if name == 'draft-review':
                result = {'choices': result, 'draft_file': args.out, 'review_guide': guide,
                          'next_action': guide['next_action']}
        elif name == 'review':
            import production_operations as operations
            result = operations.review(root, args.run, args.file)
        elif name == 'selection-intent':
            import production_operations as operations
            result = operations.selection_intent(c.load(c.local(root, args.file)))
        elif name == 'select':
            import production_operations as operations
            result = operations.select(root, args.run, args.file)
        elif name == 'draft-acceptance':
            from production_acceptance import draft
            result = draft(root, args.run, args.candidate, args.grant, scope=args.scope)
            _write_decision_draft(root, args.run, 'acceptance', args.out, result, candidate=args.candidate)
            result = _curation_draft_report(root, args.run, 'acceptance', args.out, result)
        elif name == 'accept':
            from production_acceptance import accept
            result = accept(root, args.run, decision_file=args.file)
        elif name == 'revision-intent':
            import production_operations as operations
            result = operations.revision_intent(root, args.run, args.task, args.candidate, args.repair)
        elif name == 'revise':
            import production_operations as operations
            result = operations.revise(root, args.run, args.task, args.candidate, args.repair, args.authorization)
        elif name == 'draft-adoption':
            import production_adoption
            if args.claim is not None:
                if any(value is not None for value in (args.scope, args.influence, args.registration_record, args.pack_dir)):
                    raise ValueError('claim reassessment retains its scope, influence, catalog record and destination')
                result = production_adoption.draft_reassessment(root, args.run, args.claim, grant=args.grant)
            else:
                if args.influence is None:
                    raise ValueError('a new adoption needs its intended --influence')
                result = production_adoption.draft(root, args.run, args.candidate, scope=args.scope or 'sheet',
                    influence=args.influence, grant=args.grant, registration_file=args.registration_record,
                    pack_dir=args.pack_dir)
            _write_decision_draft(root, args.run, 'adoption', args.out, result, candidate=result['candidate'])
            result = _curation_draft_report(root, args.run, 'adoption', args.out, result)
        elif name == 'adopt':
            import production_adoption
            from pack_runtime_cli import resolve_pack_runtime
            selected_scope = production_adoption.scope(root, args.run, decision_file=args.file, claim_id=args.claim)
            runtime = resolve_pack_runtime(parser, args) if selected_scope == 'catalog' else None
            result = production_adoption.apply(root, args.run, decision_file=args.file, claim_id=args.claim,
                settings=runtime.settings if runtime else None)
        elif name == 'complete':
            import production_operations as operations
            result = operations.complete(root, args.run)
        elif name == 'impact':
            import production_operations as operations
            result = operations.impact(root, args.run)
        else:
            import production_operations as operations
            result = operations.status(root, args.run)
        status = 0 if result.get('ok', True) else result_exit(result.get('diagnostics') or [],
            failure=EXIT_EXECUTION if name in {'execute', 'resume'} else EXIT_INPUT)
        _print_report(args, result, runtime_arguments=runtime_arguments, context_options=context_options)
        return status
    except (ValueError, OSError, UnicodeError, KeyError, TypeError) as exc:
        if isinstance(exc, CompilationError):
            _print_report(args, exc.report, runtime_arguments=runtime_arguments, context_options=context_options)
            return result_exit(exc.report['diagnostics'])
        diagnostic = from_exception(exc, phase='cli')
        if not getattr(exc, 'reading_result_written', False):
            _print_report(args, {'ok': False, 'diagnostics': [diagnostic]}, runtime_arguments=runtime_arguments,
                          context_options=context_options)
        return exit_code(diagnostic['code'])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(_operation_context.run_cli(main))
