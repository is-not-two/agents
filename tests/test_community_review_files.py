"""Review queue HTTP permissions, query budget, cache policy and cursor contract."""
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.api.routes.community import COOKIE, create_router
from rag_tech_retriever.platform.community_pagination import decode_cursor


class ReviewFileContract(unittest.TestCase):
    def setUp(self):
        self.queries = []
        self.actor = str(uuid4())
        self.role = "moderator"
        self.stamp = datetime.now(timezone.utc)
        self.rows = [
            {"id": str(uuid4()), "title": "tip", "body": "body", "version": 1,
             "created_at": self.stamp, "attachment_status": []}
            for _ in range(21)
        ]
        owner = self

        class Cursor:
            def execute(self, query, values):
                owner.queries.append((query, values))
                self.query = query

            def fetchone(self):
                if "m.subject='system:workspace-owner'" in self.query:
                    return None
                return {"id": owner.actor, "role": owner.role} if owner.role else None

            def fetchall(self):
                return owner.rows

        @contextmanager
        def transaction():
            yield Cursor()

        app = FastAPI()
        app.include_router(create_router(transaction, public_origin="https://test.invalid", session_seconds=300))
        self.client = TestClient(app, base_url="https://test.invalid")
        self.headers = {"Cookie": COOKIE + "=" + "a" * 43}
        self.url = "/api/community/reviews"

    def tearDown(self):
        self.client.close()

    def test_unauthenticated_invalid_session_and_nonmoderator_cannot_read_files(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertFalse(self.queries)
        for role, expected in [(None, 401), ("member", 403)]:
            self.queries.clear()
            self.role = role
            self.assertEqual(self.client.get(self.url, headers=self.headers).status_code, expected)
            self.assertEqual(len(self.queries), 2)
            self.assertFalse(any("community.attachments" in q for q, _ in self.queries))

    def test_private_metadata_has_bounded_query_count_and_stable_cursor(self):
        page = self.client.get(self.url, headers=self.headers)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["cache-control"], "no-store")
        body = page.json()
        self.assertEqual(len(body["items"]), 20)
        self.assertEqual(body["items"][0]["attachment_status"], [])
        self.assertEqual(decode_cursor(body["next"], "reviews"), (self.stamp, self.rows[19]["id"]))
        self.assertEqual(len(self.queries), 3)  # owner binding, session/role, single bounded page
        query, values = self.queries[-1]
        self.assertEqual(values, (self.actor,))
        for field in ("a.filename", "a.bytes", "a.scan_state", "a.post_id=p.id", "LIMIT 21", "author_id<>%s"):
            self.assertIn(field, query)
        for private in ("payload", "object_key", "attachment_content", "downloadable"):
            self.assertNotIn(private, query)
        self.queries.clear()
        self.rows.clear()
        second = self.client.get(self.url, params={"after": body["next"]}, headers=self.headers)
        self.assertEqual(second.json(), {"items": [], "next": None})
        self.assertEqual(len(self.queries), 3)
        self.assertEqual(self.queries[-1][1], (self.actor, self.stamp, body["items"][-1]["id"]))
