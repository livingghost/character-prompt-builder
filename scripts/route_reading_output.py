"""Display the selected originals and the next reading action."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import secrets
from typing import TextIO

import execution_contract as c


class TextReadingOutput:
    """Write to the host stream. A caller can also select a directory for a JSON export."""

    def __init__(self, directory: Path | None, stream: TextIO, *, continuous: bool = False):
        self.stream = stream
        self.continuous = continuous
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            # Plain source text keeps its own CR/LF bytes on every host. The
            # CLI's standard-stream owner already selects UTF-8 encoding.
            reconfigure(newline='\n')
        self.directory = directory.absolute() if directory is not None else None
        if self.directory is not None:
            c.assert_public_path(self.directory)
        self.begun = False
        self.metadata = {}

    def begin(self, body: list[dict], metadata: dict) -> None:
        self.metadata = metadata
        self.body = body if self.directory is not None else None
        self.begun = True
        for row in body:
            source, text = row['metadata'], row['text']
            raw = text.encode('utf-8')
            start, end = source.get('start', 0), source.get('end', len(raw))
            if len(raw) != end - start:
                raise ValueError('The displayed reading body differs from its declared byte range.')
            identity = (source['document_id'] + '#' + source['section_id']
                        if source['kind'] == 'document-section' else source.get('path', source['kind']))
            self.stream.write('\n=== ' + identity
                + ' | body bytes ' + str(start) + ':' + str(end) + ' ===\n')
            self.stream.write(text)
        self.stream.flush()

    def _actions(self, value):
        """Carry presentation through read actions without changing their scope."""
        result = copy.deepcopy(value)
        def visit(item):
            if isinstance(item, dict):
                argv = item.get('argv')
                if isinstance(argv, list):
                    scripts = [number for number, word in enumerate(argv)
                               if isinstance(word, str) and Path(word).name == 'execution_routes.py']
                    if scripts and argv[scripts[0] + 1:scripts[0] + 2] == ['read']:
                        options = {'--view': 'text'}
                        if self.directory is not None:
                            options['--response-dir'] = str(self.directory)
                        for option, selected in options.items():
                            if option in argv:
                                argv[argv.index(option) + 1] = selected
                            else:
                                argv.extend((option, selected))
                for child in item.values():
                    visit(child)
            elif isinstance(item, list):
                for child in item:
                    visit(child)
        for name in ('actions', 'context_reuse', 'section_selection', 'source_navigation', 'after_reading'):
            if name in result:
                visit(result[name])
        return result

    def finish(self, value: dict) -> None:
        if self.continuous and self.directory is None and value.get('ok') and value.get('remaining_bytes'):
            return
        visible = self._actions(value)
        if self.directory is not None:
            path = self.directory / ('reading-' + secrets.token_hex(16) + '.json')
            raw = c.encoded({'metadata': self.metadata, 'body': self.body, **visible})
            c.atomic(path, raw)
            from operation_context import current
            if current() is not None:
                current().artifact(path, content_sha256=c.digest(raw), size=len(raw))
        failed = (visible.get('ok') is False or visible.get('error') is not None
                  or (visible.get('choices_binding') or {}).get('bound') is False)
        if visible.get('mode') == 'index':
            fields = ('selector', 'document_id', 'path', 'kind', 'size',
                      'selected_by', 'selection_reason_ids', 'selection_scope')
            sections = ('selector', 'section_id', 'heading', 'bytes', 'selection_reason_ids')
            sources = [{**{key: row[key] for key in fields if key in row},
                        'sections': [{key: part[key] for key in sections if key in part}
                                     for part in row.get('sections', [])]}
                       for row in visible.get('index', [])]
            self.stream.write(json.dumps({'scope': self.metadata, 'sources': sources,
                'selection_reasons': visible.get('selection_reasons', {})}, ensure_ascii=False) + '\n')
        if failed:
            # Exceptional responses retain every diagnostic and repair action.
            controls = visible
        else:
            actions = visible.get('actions') or {}
            next_action = next((actions[name] for name in ('continue', 'next', 'all') if actions.get(name)), None)
            if visible.get('reading') is not None:
                next_action = None
            controls = {key: visible[key] for key in ('ok', 'snapshot', 'cursor', 'same_context_required', 'reading_context') if key in visible}
            controls.update(progress={key: visible.get('progress', {}).get(key) for key in
                ('required_bytes', 'reused_bytes', 'delivered_bytes', 'remaining_bytes',
                 'fresh_context_bytes', 'same_context_new_bytes')},
                reading=visible.get('reading'), choices_binding=visible.get('choices_binding'),
                next_action=next_action)
            for key in ('warnings', 'warning', 'diagnostics', 'notices', 'limitations', 'unresolved_target', 'after_reading'):
                if key in visible:
                    controls[key] = visible[key]
        if self.directory is not None:
            controls['response_file'] = str(path)
        self.stream.write('\n=== READING CONTROL ===\n' + json.dumps(controls, ensure_ascii=False) + '\n')
        self.stream.flush()


class PromptDraftOutput(TextReadingOutput):
    """Display the original writing instructions beside the saved prompt before recording their delivery."""

    def __init__(self, stream, draft):
        super().__init__(None, stream)
        self.action = draft['next_action']
        self.draft = {key: value for key, value in draft.items() if key not in {'ok', 'next_action'}}

    def begin(self, body, metadata):
        guidance = []
        for row in body:
            source = row['metadata']
            entry = {key: source[key] for key in ('document_id', 'section_id', 'path', 'start', 'end') if key in source}
            guidance.append({**entry, 'text': row['text']})
        self.stream.write(json.dumps({**self.draft, 'writing_guidance': guidance}, ensure_ascii=False, indent=2)[:-1])
        self.stream.flush()
        self.begun = True

    def finish(self, value):
        if value.get('ok') is False:
            tail = {'ok': False, 'reading_error': value}
        elif value.get('reading'):
            tail = {'ok': True, 'reading': value['reading'], 'next_action': None}
        else:
            action = {**self.action, 'reason': f"Read the remaining {value['remaining_bytes']} source bytes, then use the issued reading."}
            tail = {'ok': True, 'next_action': action}
        self.stream.write(', ' + json.dumps(tail, ensure_ascii=False)[1:] + '\n')
        self.stream.flush()
