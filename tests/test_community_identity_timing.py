"""Opt-in lookup timing does not replace verified identity or quota enforcement."""
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.common.middleware.rate_limiter import RateLimitMiddleware


class IdentityTimingTest(unittest.TestCase):
    def client(self, sample):
        app = FastAPI()
        seen = []

        @app.get('/api/community/topics')
        def topics():
            return {'items': []}

        def lookup(token):
            seen.append(token)
            return 'verified-member'

        app.add_middleware(RateLimitMiddleware, limit=1, read_lookup_limit=10,
                           read_member=lookup, read_timing_sample_every=sample)
        return TestClient(app), seen

    def test_enabled_reports_only_timings_and_does_not_reset_member_quota(self):
        client, seen = self.client(1)
        token = 'a' * 43
        with patch('rag_tech_retriever.common.middleware.rate_limiter.log_event') as log:
            first = client.get('/api/community/topics', headers={'Cookie': '__Secure-community_session=' + token})
            second = client.get('/api/community/topics', headers={'Cookie': '__Secure-community_session=' + token})
        self.assertEqual([first.status_code, second.status_code], [200, 429])
        timings = [c for c in log.call_args_list if c.args[1] == 'identity_dispatch_timing']
        self.assertEqual(len(timings), 2)
        for call in timings:
            self.assertGreaterEqual(call.kwargs['thread_queue_ms'], 0)
            self.assertGreaterEqual(call.kwargs['dispatch_total_ms'], call.kwargs['thread_queue_ms'])
            self.assertEqual(set(call.kwargs), {'request_id', 'thread_queue_ms', 'dispatch_total_ms'})
        self.assertNotIn(token, repr(log.call_args_list))
        self.assertEqual(seen, [token, token])

    def test_disabled_emits_no_timing_event(self):
        client, _ = self.client(0)
        with patch('rag_tech_retriever.common.middleware.rate_limiter.log_event') as log:
            self.assertEqual(client.get('/api/community/topics', headers={'Cookie': '__Secure-community_session=' + 'b' * 43}).status_code, 200)
        log.assert_not_called()

    def test_request_body_stream_and_lifespan_pass_through(self):
        from starlette.responses import StreamingResponse
        app = FastAPI()
        app.add_middleware(RateLimitMiddleware, limit=5)

        @app.post('/api/echo')
        async def echo(body: dict):
            return body

        @app.get('/api/stream')
        async def stream():
            async def parts():
                yield b'first'
                yield b'second'
            return StreamingResponse(parts(), media_type='text/event-stream')

        with TestClient(app) as client:
            self.assertEqual(client.post('/api/echo', json={'text': 'unchanged'}).json(), {'text': 'unchanged'})
            self.assertEqual(client.get('/api/stream').text, 'firstsecond')

    def test_websocket_does_not_enter_http_quota(self):
        from starlette.websockets import WebSocket
        app = FastAPI()
        app.add_middleware(RateLimitMiddleware, limit=1)

        @app.websocket('/api/ws')
        async def websocket(ws: WebSocket):
            await ws.accept()
            await ws.send_text('ok')
            await ws.close()

        with TestClient(app) as client:
            for _ in range(2):
                with client.websocket_connect('/api/ws') as ws:
                    self.assertEqual(ws.receive_text(), 'ok')


if __name__ == '__main__':
    unittest.main()
