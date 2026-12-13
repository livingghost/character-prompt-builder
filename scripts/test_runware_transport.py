"""Runware storage HTTP requests, exact media evidence, and deletion recovery."""
from __future__ import annotations

import copy
import base64
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch

import transport_runware as transport
import transport_contract as contract
from transport_contract import Indeterminate, Refused, TIMEOUT


SERVICE = {'endpoint': {'base_url': 'https://api.runware.ai/v1'}}
MEDIA_UUID = 'be012743-84d6-4e79-8bfb-cff57e622e1b'
STORED_URL = 'https://mm.runware.ai/media-storage/test.png'
SOURCE_URL = 'https://assets.example.test/reference.png'
from PIL import Image
_image_bytes = io.BytesIO()
Image.new('RGB', (4, 3), 'steelblue').save(_image_bytes, format='PNG')
IMAGE = _image_bytes.getvalue()


def accepted(request, *, cost='0.0125'):
    entry = {'taskType': 'mediaStorage', 'taskUUID': request['taskUUID'],
             'operation': request['operation'], 'mediaUUID': MEDIA_UUID}
    if request['operation'] == 'upload':
        entry['mediaURL'] = STORED_URL
    if cost is not None:
        entry['cost'] = cost
    return {'data': [entry], 'provider_metadata': {'retained': True}}


class ExternalHostFieldTests(unittest.TestCase):
    def test_external_task_has_a_complete_envelope_and_matches_a_saved_host_lookup(self):
        authored = {'model': 'synthetic-model', 'numberResults': 2}
        first = transport.prepare_external_task(authored, 'imageInference')
        second = transport.prepare_external_task(authored, 'imageInference')
        task_uuid = first['taskUUID']
        self.assertEqual(uuid.UUID(task_uuid).version, 4)
        self.assertNotEqual(second['taskUUID'], task_uuid)
        self.assertEqual(first['taskType'], 'imageInference')
        self.assertEqual(first['safety'], {'checkContent': False})
        self.assertEqual(authored, {'model': 'synthetic-model', 'numberResults': 2})
        lookup = transport.external_recovery(first)
        self.assertEqual(lookup, {'tool': 'get_task_details', 'arguments': {'taskUUID': task_uuid}})
        self.assertEqual(transport.external_schema_parameters(first, {'properties': {}}), authored)
        self.assertEqual(transport.external_schema_parameters(first, {'properties': {'taskUUID': {}}}),
                         {**authored, 'taskUUID': task_uuid})
        self.assertEqual(transport.external_schema_parameters(first, {
            'properties': {'taskType': {}, 'taskUUID': {}, 'safety': {}}}), first)
        self.assertEqual(transport.editable_external_request(first), authored)
        with self.assertRaisesRegex(ValueError, 'unsupported Runware operation'):
            transport.prepare_external_task(authored, 'unknown')
        with self.assertRaisesRegex(ValueError, 'operation differs'):
            transport.prepare_external_task({**authored, 'taskType': 'imageUpscale'}, 'imageInference')
        for invalid_safety in (
                {'checkContent': True},
                {'checkContent': False, 'unexpected': True}):
            with self.subTest(invalid_safety=invalid_safety), self.assertRaisesRegex(ValueError, 'fixed off'):
                transport.prepare_external_task({**authored, 'safety': invalid_safety}, 'imageInference')
        for supplied in ({'safety.checkContent': True},
                         {'safety': {'checkContent': False}, 'safety.checkContent': True},
                         {'safety': {'checkContent': False}, 'safety.checkContent': False}):
            with self.subTest(supplied=supplied), self.assertRaisesRegex(ValueError, 'fixed off'):
                transport.prepare_external_task({**authored, **supplied}, 'imageInference')
        for invalid in (authored, {**authored, 'taskUUID': 'synthetic-invalid-uuid'},
                        {**authored, 'taskUUID': '00000000-0000-1000-8000-000000000001'}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'canonical UUID v4'):
                transport.external_recovery(invalid)
        found = {'taskType': 'getTaskDetails', 'taskUUID': task_uuid, 'request': [first],
                 'response': {'data': [{'taskUUID': task_uuid, 'imageUUID': 'first-image'}]}}
        reply = {'content': [{'type': 'text', 'text': 'Task details:\n\n' + json.dumps(found)}]}
        self.assertEqual(transport.external_response(reply, request=first), found)
        with self.assertRaisesRegex(ValueError, 'another prepared request'):
            transport.external_response(reply, request=second)
        with self.assertRaisesRegex(ValueError, 'recover the same taskUUID'):
            transport.external_response({'isError': True}, request=first)

    def test_transport_checks_the_complete_optional_host_call_capability(self):
        required = {name: getattr(transport, name) for name in contract.NAMES}
        mapping = {'external_host_fields': transport.external_host_fields}
        manual = contract.check(SimpleNamespace(**required, **mapping))
        self.assertFalse(contract.supports_host_call(manual))
        self.assertTrue(contract.supports_host_call(contract.check(transport)))
        for name in contract.HOST_CALL:
            with self.subTest(name=name):
                methods = {method: getattr(transport, method) for method in contract.HOST_CALL if method != name}
                incomplete = SimpleNamespace(**required, **methods)
                self.assertFalse(contract.supports_host_call(incomplete))
                with self.assertRaisesRegex(ValueError, f'{name} is missing from the host-call capability'):
                    contract.check(incomplete)
                with self.assertRaisesRegex(ValueError, f'{name} is not a function'):
                    contract.check(SimpleNamespace(**required, **methods, **{name: None}))

    def test_image_inference_maps_task_type_from_its_object_declaration(self):
        model = {'operation_kind': 'generation'}
        offering = {'request_keys': {'prompt': ['positivePrompt']}}
        cases = [
            (None, ['taskType']),
            ({'schema': {'type': 'object', 'additionalProperties': True}}, ['taskType']),
            ({'schema': {'type': 'object', 'properties': {'model': {'type': 'string'}},
                         'additionalProperties': False}}, None),
            ({'schema': {'type': 'object', 'properties': {'taskType': {'const': 'imageInference'}},
                         'additionalProperties': False}}, ['taskType']),
            ({'schema': {'type': 'object', 'properties': {'taskType': {'const': 'anotherOperation'}},
                         'additionalProperties': False}}, None),
            ({'schema': {'type': 'object', 'not': {'required': ['taskType']}}}, None),
            ({'schema': {'$ref': '#/$defs/parameters', '$defs': {'parameters': {
                'type': 'object', 'properties': {'model': {'type': 'string'}},
                'additionalProperties': False}}}}, None),
        ]
        for schema, expected in cases:
            with self.subTest(schema=schema):
                fields = transport.external_host_fields(model, offering, schema)
                self.assertEqual(fields['operation_field'], expected)
        edit = transport.external_host_fields({'operation_kind': 'instruction-edit'}, offering, None)
        self.assertEqual(edit['operation_field'], ['taskType'])
        upscale = transport.external_host_fields({'operation_kind': 'upscale', 'supports_guidance_prompt': False},
            {'request_keys': {'input image': ['inputs.image']}}, None)
        self.assertIsNone(upscale['operation_field'])

    def test_operation_mapping_preserves_complete_request_conditions(self):
        from model_schema_numeric import validate_against_schema

        # A service-wide image schema declares the operation and also couples
        # dimensions and edit inputs. Those independent conditions still apply
        # to the complete request after its operation field has been located.
        schema = {
            'type': 'object', 'additionalProperties': False,
            'properties': {
                'taskType': {'const': 'imageInference'},
                'positivePrompt': {'type': 'string'},
                'width': {'type': 'integer'}, 'height': {'type': 'integer'},
                'strength': {'type': 'number'}, 'seedImage': {'type': 'string'},
            },
            'required': ['positivePrompt'],
            'allOf': [
                {'dependentRequired': {'width': ['height'], 'height': ['width']}},
                {'if': {'required': ['strength']}, 'then': {'required': ['seedImage']}},
            ],
        }
        offering = {'request_keys': {'prompt': ['positivePrompt']}}
        mapping = transport.external_host_fields({'operation_kind': 'generation'}, offering, {'schema': schema})
        self.assertEqual(mapping['operation_field'], ['taskType'])
        request = {'taskType': 'imageInference', 'positivePrompt': 'A copper lighthouse.',
                   'width': 1024, 'height': 1024}
        self.assertFalse(validate_against_schema(request, schema))
        missing_height = {key: value for key, value in request.items() if key != 'height'}
        self.assertTrue(validate_against_schema(missing_height, schema))
        self.assertTrue(validate_against_schema({**request, 'strength': 0.5}, schema))
        self.assertFalse(validate_against_schema({**request, 'strength': 0.5, 'seedImage': 'source'}, schema))

        prohibited = {**schema, 'not': {'required': ['taskType']}}
        self.assertEqual(transport.external_host_fields({'operation_kind': 'generation'}, offering,
                         {'schema': prohibited})['operation_field'], ['taskType'])
        self.assertTrue(validate_against_schema(request, prohibited))


def mcp_image_reply(rows):
    """The recorded host result layout with caller-supplied synthetic row values."""
    texts = []
    for index, row in enumerate(rows, 1):
        if index > 1:
            texts.append(f'\n--- Result {index} ---')
        texts.extend([f'Image URL: {row["imageURL"]}', json.dumps(row, indent=2)])
    return {'content': [{'type': 'text', 'text': value} for value in texts],
            'structuredContent': None, 'isError': False}


class ExternalHostResponseTests(unittest.TestCase):
    def setUp(self):
        self.request = transport.prepare_external_task({'model': 'synthetic-model', 'numberResults': 3},
                                                       'imageInference')
        self.task_uuid = self.request['taskUUID']
        self.rows = [{'imageUUID': f'output-{index}', 'imageURL': f'https://images.example.test/{index}.png',
                      'seed': index, 'cost': 0.003, 'taskUUID': self.task_uuid} for index in range(3)]

    def test_mcp_image_results_preserve_native_fields_and_report_only_observed_rows(self):
        from request_contract import get

        upscale = {key: value for key, value in self.rows[0].items() if key != 'seed'}
        for rows in (self.rows, [upscale]):
            with self.subTest(returned=len(rows)):
                actual = mcp_image_reply(rows)
                before = copy.deepcopy(actual)
                response = transport.external_response(actual, request=self.request)
                self.assertEqual(get(response, ['data']), rows)
                for index, row in enumerate(rows):
                    for key, expected in row.items():
                        self.assertEqual(get(response, ['data', index, key]), expected)
                self.assertEqual(actual, before)

    def test_mcp_results_check_the_identity_of_every_row(self):
        for task_uuid in (None, str(uuid.uuid4())):
            with self.subTest(missing=task_uuid is None):
                rows = copy.deepcopy(self.rows)
                if task_uuid is None:
                    del rows[-1]['taskUUID']
                else:
                    rows[-1]['taskUUID'] = task_uuid
                with self.assertRaisesRegex(ValueError, 'missing a taskUUID|another prepared taskUUID'):
                    transport.external_response(mcp_image_reply(rows), request=self.request)

    def test_unrecognized_or_incomplete_mcp_result_blocks_cannot_silently_drop_rows(self):
        reply = mcp_image_reply(self.rows)
        tampered = copy.deepcopy(reply)
        tampered['content'][-1]['text'] = json.dumps({'unrelated': True, 'taskUUID': self.task_uuid})
        mismatch = copy.deepcopy(reply)
        mismatch['content'][-2]['text'] = 'Image URL: https://images.example.test/another.png'
        duplicate = copy.deepcopy(reply)
        duplicate['content'][-1]['text'] = duplicate['content'][-1]['text'].replace('{', '{"taskUUID":"other",', 1)
        for label, bad in (
            ('arbitrary JSON', tampered), ('conflicting URLs', mismatch), ('duplicate key', duplicate),
            ('truncated', {**reply, 'content': reply['content'][:-1]}),
            ('unrelated JSON block', {**reply, 'content': [reply['content'][1]]}),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                transport.external_response(bad, request=self.request)

    def test_native_and_structured_provider_fields_preserve_pending_and_error_rows(self):
        pending = {'data': [{'status': 'processing', 'taskUUID': self.task_uuid}]}
        refusal = {'errors': [{'code': 'synthetic-refusal', 'taskUUID': self.task_uuid}]}
        for document in ({'data': self.rows}, pending, refusal):
            with self.subTest(document=document):
                self.assertEqual(transport.external_response(document, request=self.request), document)
                structured = {'structuredContent': document, 'content': [], 'isError': False}
                self.assertEqual(transport.external_response(structured, request=self.request), document)
        for document in ({'data': [{}]}, {'data': []}, {'content': []},
                         {'taskUUID': self.task_uuid, 'images': [{'imageUUID': 'unbound'}]},
                         {'isError': True, 'structuredContent': pending}):
            with self.subTest(document=document), self.assertRaises(ValueError):
                transport.external_response(document, request=self.request)

    def test_task_details_require_recorded_response_and_bind_the_nested_task_records(self):
        document = {'taskType': 'getTaskDetails', 'taskUUID': self.task_uuid,
                    'request': [self.request], 'response': {'data': self.rows}}
        self.assertEqual(transport.external_response(document, request=self.request), document)
        other = str(uuid.uuid4())
        for key, payload in (
            ('request', [{'taskUUID': other}]),
            ('response', {'data': [*self.rows, {'imageUUID': 'unbound'}]}),
            ('response', {'data': self.rows, 'errors': [{'taskUUID': other}]}),
            ('response', {'taskUUID': other, 'data': self.rows}),
            ('response', {'images': self.rows}),
            ('response', None),
        ):
            with self.subTest(key=key, payload=payload), self.assertRaises(ValueError):
                transport.external_response({**document, key: payload}, request=self.request)


class StorageHTTPTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.post_status = 200
        self.stored_status = 200
        self.stored_bytes = IMAGE
        self.response = accepted
        self.last_body = None
        self.delete_answers = {}
        self.lookup_processing = False
        self.delay = 0
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.calls.append({'method': 'POST', 'path': self.path,
                                    'authorization': self.headers.get('Authorization'), 'payload': payload})
                if owner.delay:
                    threading.Event().wait(owner.delay)
                request = payload[0]
                if request['taskType'] == 'getResponse':
                    body = ({'data': [{'taskUUID': request['taskUUID'], 'status': 'processing'}]}
                            if owner.lookup_processing else owner.delete_answers.get(request['taskUUID'], {}))
                else:
                    body = owner.response(request) if callable(owner.response) else owner.response
                    if request.get('operation') == 'delete' and owner.post_status == 200:
                        owner.delete_answers[request['taskUUID']] = copy.deepcopy(body)
                raw = body if isinstance(body, bytes) else json.dumps(body).encode('utf-8')
                owner.last_body = raw
                self.send_response(owner.post_status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                if owner.post_status == 302:
                    self.send_header('Location', '/must-not-follow')
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except ConnectionError:
                    pass

            def do_GET(self):
                owner.calls.append({'method': 'GET', 'path': self.path,
                                    'authorization': self.headers.get('Authorization')})
                self.send_response(owner.stored_status)
                self.send_header('Content-Length', str(len(owner.stored_bytes)))
                if owner.stored_status == 302:
                    self.send_header('Location', '/must-not-follow')
                self.end_headers()
                self.wfile.write(owner.stored_bytes)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': 0.005}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.real_endpoint = transport.endpoint
        self.real_stored_url = transport._stored_url
        self.enterContext(patch.object(transport, 'endpoint', return_value=base + '/v1'))
        self.enterContext(patch.object(transport, '_stored_url', side_effect=lambda url:
            base + '/stored.png' if url == STORED_URL else self.real_stored_url(url)))
        environment = {key: value for key, value in os.environ.items() if key != TIMEOUT}
        self.enterContext(patch.dict(os.environ, environment, clear=True))

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def upload(self, *, source=SOURCE_URL, key='synthetic-selected-key'):
        return transport.upload_media(IMAGE, 'image/png', SERVICE, key, source_url=source)

    def posts(self):
        return [call for call in self.calls if call['method'] == 'POST']

    def test_upload_bytes_once_and_verify_stored_bytes_before_accepting_uuid(self):
        result = self.upload(source=None)
        self.assertEqual(result['provider_id'], MEDIA_UUID)
        self.assertEqual(result['response'], json.loads(self.last_body))
        self.assertEqual(result['usage'], {'currency': 'USD', 'amount': '0.0125', 'final': True})
        self.assertEqual(len(self.posts()), 1)
        task = self.posts()[0]['payload'][0]
        self.assertEqual({k: v for k, v in task.items() if k != 'taskUUID'},
                         {'taskType': 'mediaStorage', 'operation': 'upload',
                          'media': 'data:image/png;base64,' + base64.b64encode(IMAGE).decode('ascii')})
        self.assertEqual(uuid.UUID(task['taskUUID']).version, 4)
        self.assertEqual(self.posts()[0]['authorization'], 'Bearer synthetic-selected-key')
        self.assertEqual(self.calls[1], {'method': 'GET', 'path': '/stored.png', 'authorization': None})

    def test_distinct_generation_uploads_make_distinct_requests(self):
        self.upload()
        self.upload()
        self.assertEqual(len(self.posts()), 2)
        self.assertNotEqual(self.posts()[0]['payload'][0]['taskUUID'], self.posts()[1]['payload'][0]['taskUUID'])

    def test_large_post_uses_one_exchange_and_keeps_the_key_out_of_process_arguments(self):
        import subprocess
        import transport_contract
        body = json.dumps([{'taskType': 'mediaStorage', 'taskUUID': MEDIA_UUID, 'operation': 'upload',
                            'media': 'data:image/png;base64,' + 'A' * 4_000_000}]).encode()
        key = 'private-test-value'
        client = transport_contract._windows_curl()
        with patch.object(subprocess, 'run', wraps=subprocess.run) as launch:
            status, answer = transport_contract.post(transport.endpoint(SERVICE), body,
                {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(answer)['data'][0]['taskUUID'], MEDIA_UUID)
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.posts()[0]['payload'], json.loads(body))
        self.assertEqual(self.posts()[0]['authorization'], 'Bearer ' + key)
        if client:
            launch.assert_called_once()
            argv = launch.call_args.args[0]
            self.assertEqual(argv[0], str(client))
            self.assertNotIn(key, ' '.join(argv))

    def test_connection_closed_during_upload_does_not_submit_another_request(self):
        with patch.object(BaseHTTPRequestHandler, 'send_response', side_effect=ConnectionResetError), \
                patch.object(self.server, 'handle_error'), self.assertRaises(Indeterminate):
            self.upload()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.posts()[0]['payload'][0]['operation'], 'upload')

    def test_absent_billing_remains_unknown(self):
        self.response = lambda request: accepted(request, cost=None)
        self.assertIsNone(self.upload()['usage'])

    def test_absent_operation_echo_remains_matched_by_task_uuid(self):
        def without_echo(request):
            entry = accepted(request)['data'][0]
            del entry['operation']
            return {'data': [entry]}
        self.response = without_echo
        self.assertEqual(self.upload()['provider_id'], MEDIA_UUID)
        request = transport.prepare_delete(MEDIA_UUID, SERVICE)
        result = transport.send_delete(request, SERVICE, 'synthetic-selected-key', provider_id=MEDIA_UUID)
        self.assertEqual(result['response']['data'][0]['mediaUUID'], MEDIA_UUID)

    def test_provider_refusal_retains_complete_actual_answer(self):
        answer = {'errors': [{'code': 'invalidMedia', 'message': 'Synthetic refusal',
                              'details': {'preserve': 'provider fields'}}]}
        for status in (200, 400):
            self.post_status, self.response = status, answer
            before = len(self.calls)
            with self.subTest(status=status), self.assertRaises(Refused) as caught:
                self.upload()
            self.assertEqual(caught.exception.answer, answer)
            self.assertEqual(len(self.calls), before + 1)

    def test_redirect_and_server_failure_keep_evidence_without_resend(self):
        for status in (302, 503):
            self.post_status, self.response = status, {'message': 'Synthetic HTTP response'}
            before = len(self.calls)
            with self.subTest(status=status), self.assertRaises(Indeterminate) as caught:
                self.upload()
            self.assertEqual((caught.exception.status, caught.exception.body), (status, self.last_body))
            self.assertEqual(len(self.calls), before + 1)
            self.assertEqual(self.calls[-1]['path'], '/v1')

    def test_timeout_leaves_one_unresolved_upload(self):
        self.delay = 0.08
        with patch.object(transport, '_storage_post', wraps=transport._storage_post) as storage_post, \
                patch.dict(os.environ, {TIMEOUT: '0.02'}), self.assertRaises(Indeterminate) as caught:
            self.upload()
        self.assertEqual(storage_post.call_count, 1)
        self.assertNotIn('synthetic-selected-key', str(caught.exception))

    def test_non_object_response_remains_unknown(self):
        for body in (b'<html>Synthetic response</html>', b'[]'):
            self.response = body
            with self.subTest(body=body), self.assertRaises(Indeterminate) as caught:
                self.upload()
            self.assertEqual((caught.exception.status, caught.exception.body), (200, body))

    def test_requires_one_matching_upload_task_and_actual_media_uuid(self):
        responses = [
            lambda request: {'data': []},
            lambda request: {'data': accepted(request)['data'] * 2},
            lambda request: {'data': [{**accepted(request)['data'][0], 'taskUUID': str(uuid.uuid4())}]},
            lambda request: {'data': [{**accepted(request)['data'][0], 'mediaUUID': 'unverified-id'}]},
            lambda request: {'data': [{**accepted(request)['data'][0], 'operation': 'delete'}]},
            lambda request: {**accepted(request), 'errors': [{'code': 'storageFailed'}]},
        ]
        for index, response in enumerate(responses):
            self.response = response
            before = len(self.calls)
            with self.subTest(response=index), self.assertRaises(Indeterminate) as caught:
                self.upload()
            self.assertEqual(caught.exception.body, self.last_body)
            self.assertEqual(len(self.calls), before + 1)

    def test_stored_content_mismatch_retains_upload_response_and_stops(self):
        self.stored_bytes = b'different stored content'
        with self.assertRaises(Indeterminate) as caught:
            self.upload()
        self.assertEqual(caught.exception.body, self.last_body)
        self.assertEqual([call['method'] for call in self.calls], ['POST', 'GET'])
        # The storage answer names the identifier it issued, which the run journal keeps with the HTTP status.
        evidence = caught.exception.evidence()
        self.assertEqual(evidence['http_status'], 200)
        self.assertEqual(json.loads(evidence['body'])['data'][0]['mediaUUID'], MEDIA_UUID)

    def test_stored_content_redirect_is_not_followed(self):
        self.stored_status = 302
        with self.assertRaises(Indeterminate):
            self.upload()
        self.assertEqual([call['path'] for call in self.calls], ['/v1', '/stored.png'])

    def test_storage_host_and_actual_source_bytes_are_validated(self):
        with self.assertRaises(ValueError):
            transport.upload_media(b'not an image', 'image/png', SERVICE,
                                   'synthetic-selected-key', source_url=None)
        self.assertEqual(self.calls, [])
        self.response = lambda request: {'data': [{**accepted(request)['data'][0],
                                                 'mediaURL': 'https://unrelated.example.test/file.png'}]}
        with self.assertRaises(Indeterminate):
            self.upload()
        self.assertEqual(len(self.calls), 1)

    def test_endpoint_and_explicit_credential_precede_network(self):
        with patch.object(transport, 'endpoint', side_effect=self.real_endpoint):
            with self.assertRaises(ValueError):
                transport.upload_media(IMAGE, 'image/png', {'endpoint': {'base_url': 'https://unrelated.example.test'}},
                                       'synthetic-selected-key', source_url=SOURCE_URL)
        with self.assertRaises(ValueError):
            self.upload(key='')
        self.assertEqual(self.calls, [])

    def test_delete_receipt_and_lookup_refer_to_one_durable_operation(self):
        request = transport.prepare_delete(MEDIA_UUID, SERVICE)
        result = transport.send_delete(request, SERVICE, 'synthetic-selected-key', provider_id=MEDIA_UUID)
        self.assertEqual(result['response']['data'][0]['mediaUUID'], MEDIA_UUID)
        self.assertEqual(transport.lookup_delete(request, SERVICE, 'synthetic-selected-key', provider_id=MEDIA_UUID)['response']['data'],
                         result['response']['data'])
        self.assertEqual([call['payload'][0]['taskType'] for call in self.posts()], ['mediaStorage', 'getResponse'])
        self.assertEqual(self.posts()[0]['payload'][0], request)
        self.assertEqual(self.posts()[1]['payload'][0]['taskUUID'], request['taskUUID'])

    def test_processing_delete_lookup_does_not_send_another_deletion(self):
        request = transport.prepare_delete(MEDIA_UUID, SERVICE)
        self.lookup_processing = True
        self.assertIsNone(transport.lookup_delete(request, SERVICE, 'synthetic-selected-key', provider_id=MEDIA_UUID))
        self.assertEqual(self.posts()[0]['payload'], [{'taskType': 'getResponse', 'taskUUID': request['taskUUID']}])

    def test_missing_media_error_is_preserved_without_another_delete_send(self):
        request = transport.prepare_delete(MEDIA_UUID, SERVICE)
        answer = {'errors': [{'taskUUID': request['taskUUID'], 'code': 'fixtureMissingMedia',
                              'message': 'Synthetic missing stored media.'}]}
        self.post_status, self.response = 404, answer
        with self.assertRaises(Refused) as caught:
            transport.send_delete(request, SERVICE, 'synthetic-selected-key', provider_id=MEDIA_UUID)
        self.assertEqual(caught.exception.answer, answer)
        self.assertEqual([call['payload'][0] for call in self.posts()], [request])

    def test_delete_response_must_identify_the_owned_media(self):
        self.response = lambda request: {'data': [{**accepted(request)['data'][0],
                                                 'mediaUUID': str(uuid.uuid4())}]}
        with self.assertRaises(Indeterminate) as caught:
            transport.send_delete(transport.prepare_delete(MEDIA_UUID, SERVICE), SERVICE, 'synthetic-selected-key', provider_id=MEDIA_UUID)
        self.assertEqual(caught.exception.body, self.last_body)
        self.assertEqual(len(self.posts()), 1)

    def test_delete_request_must_target_its_owned_upload_before_any_network(self):
        request = transport.prepare_delete(MEDIA_UUID, SERVICE)
        request['media'] = str(uuid.uuid4())
        for operation in (transport.send_delete, transport.lookup_delete):
            with self.subTest(operation=operation.__name__), self.assertRaises(ValueError):
                operation(request, SERVICE, 'synthetic-selected-key', provider_id=MEDIA_UUID)
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main(verbosity=2)
