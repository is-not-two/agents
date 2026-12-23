"""Upload boundary errors and immutable pending state; real SQL covered separately."""
import base64
import unittest
from contextlib import contextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.api.routes.community import COOKIE, create_router


class AttachmentContract(unittest.TestCase):
    def client(self, outcome='created', minimum=4096):
        calls = []
        settings = []

        class Cursor:
            row = None
            def execute(self, query, values=()):
                self.row = None
                if 'set_config' in query:
                    settings.append(values)
                if 'attachment_once' in query:
                    calls.append(values)
                    self.row = {'id': 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'state': 'pending',
                                'post_version': 2, 'post_state': 'pending', 'outcome': outcome}
            def fetchone(self):
                return self.row

        @contextmanager
        def transaction():
            yield Cursor()

        app = FastAPI()
        app.include_router(create_router(transaction, public_origin='https://test.invalid', session_seconds=300,attachment_minimum_bytes=minimum))
        client = TestClient(app, base_url='https://test.invalid', headers={'Origin': 'https://test.invalid', 'Cookie': COOKIE+'='+'a'*43})
        client.attachment_settings = settings
        return client, calls

    def body(self):
        return {'post_id': 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'version': 1,
                'filename': 'note.txt', 'content': base64.b64encode(b'nonprivate fixture').decode()}

    def test_upload_only_sends_decoded_bytes_and_trusted_quotas(self):
        for outcome in ('created', 'replayed'):
            client, calls = self.client(outcome)
            response = client.post('/api/community/attachments', json={**self.body(), 'scan_state': 'clean', 'total_limit': 2**63})
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()['state'], 'pending')
            self.assertEqual(response.json()['replayed'], outcome == 'replayed')
            self.assertEqual(calls[0][4], b'nonprivate fixture')
            self.assertEqual(calls[0][5:], (1, 10485760, 536870912))
            self.assertEqual(client.attachment_settings, [('4096',)])

    def test_admission_errors_are_not_successes(self):
        for outcome, expected in [('unauthenticated', 401), ('forbidden', 403), ('conflict', 409), ('full', 409), ('quota', 507)]:
            client, _ = self.client(outcome)
            self.assertEqual(client.post('/api/community/attachments', json=self.body()).status_code, expected)

    def test_configured_reservation_not_client_input_is_transaction_local(self):
        client,_=self.client(minimum=8192)
        response=client.post('/api/community/attachments',json={**self.body(),'attachment_minimum_bytes':1})
        self.assertEqual(response.status_code,201)
        self.assertEqual(client.attachment_settings,[('8192',)])

    def test_bad_name_type_content_or_size_never_calls_admission(self):
        cases = [({'filename': '../secret.txt'}, 422), ({'filename': 'macro.exe'}, 415),
                 ({'filename': 'fake.png'}, 415), ({'content': 'not base64'}, 422),
                 ({'content': base64.b64encode(b'a'*1048577).decode()}, 413)]
        for patch, status in cases:
            client, calls = self.client()
            self.assertEqual(client.post('/api/community/attachments', json={**self.body(), **patch}).status_code, status)
            self.assertEqual(calls, [])

    def test_cross_origin_upload_does_not_touch_storage(self):
        client, calls = self.client()
        self.assertEqual(client.post('/api/community/attachments', json=self.body(), headers={'Origin': 'https://other.invalid'}).status_code, 403)
        self.assertFalse(calls)

    def test_removal_is_version_bound_and_retryable(self):
        for outcome, removed in [('removed', True), ('missing', False)]:
            client, calls = self.client(outcome)
            response = client.post('/api/community/attachments/remove', json={'post_id': self.body()['post_id'],
                                    'file_id': 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'version': 1})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['removed'], removed)
            self.assertEqual(calls[0][-1], 1)

    def test_invalid_budgets_fail_at_startup(self):
        for member, total in [(0, 536870912), (10485760, 1048576), (1048576, 2**63)]:
            with self.assertRaises(ValueError):
                create_router(lambda: None, public_origin='https://test.invalid', session_seconds=300,
                              attachment_member_bytes=member, attachment_total_bytes=total)
        for minimum in (0, 1023, 1048577):
            with self.assertRaises(ValueError):
                create_router(lambda: None,public_origin='https://test.invalid',session_seconds=300,attachment_minimum_bytes=minimum)


if __name__ == '__main__':
    unittest.main()
