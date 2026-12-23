"""Invitation retries keep identity without replaying revoked credentials."""
import unittest
from contextlib import contextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.api.routes.community import COOKIE, create_router


class InviteRetryContract(unittest.TestCase):
    def client(self, outcome="created", authorized=True):
        calls=[]
        class Cursor:
            row=None
            def execute(self, query, values=()):
                if "issue_member_invite_once" in query:
                    calls.append(values)
                    self.row={"member_id":"aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                              "outcome":outcome,"expires_at":None}
                else:self.row=None
            def fetchone(self):return self.row
        @contextmanager
        def transaction():yield Cursor()
        app=FastAPI()
        app.include_router(create_router(transaction,public_origin="https://preview.test",session_seconds=300,
                                        owner_authorized=lambda request:authorized))
        client=TestClient(app,base_url="https://preview.test",headers={"Origin":"https://preview.test",
                          "Cookie":COOKIE+"="+"a"*43})
        return client,calls

    def payload(self):
        return {"display_name":" Alice ","request_id":"bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb","client_token":"x"*43}

    def test_created_and_replayed_only_echo_the_supplied_credential(self):
        for outcome in ("created","replayed"):
            with self.subTest(outcome=outcome):
                client,calls=self.client(outcome)
                response=client.post("/api/community/owner/invitations",json=self.payload())
                self.assertEqual(response.status_code,201)
                self.assertEqual(response.json()["token"],"x"*43)
                self.assertEqual(calls[0][2],"Alice")
                self.assertEqual(len(calls[0][3]),32)
                self.assertNotIn("x"*43,repr(calls))

    def test_recovery_never_returns_a_raw_credential(self):
        client,_=self.client("recover")
        response=client.post("/api/community/owner/invitations",json=self.payload())
        self.assertEqual(response.status_code,200)
        self.assertIsNone(response.json()["token"])
        self.assertEqual(response.headers["cache-control"],"no-store")

    def test_request_rebinding_and_deleted_accounts_are_conflicts(self):
        for outcome in ("conflict","deleted"):
            client,_=self.client(outcome)
            self.assertEqual(client.post("/api/community/owner/invitations",json=self.payload()).status_code,409)

    def test_old_or_malformed_requests_do_not_create_members(self):
        client,calls=self.client()
        for payload in ({"display_name":"Alice"},{**self.payload(),"client_token":"bad"},
                        {**self.payload(),"request_id":"not-a-uuid"}):
            self.assertEqual(client.post("/api/community/owner/invitations",json=payload).status_code,422)
        self.assertFalse(calls)

    def test_private_owner_and_same_origin_are_still_required(self):
        client,calls=self.client(authorized=False)
        self.assertEqual(client.post("/api/community/owner/invitations",json=self.payload()).status_code,403)
        self.assertFalse(calls)
        client,calls=self.client()
        self.assertEqual(client.post("/api/community/owner/invitations",headers={"Origin":"https://evil.test"},json=self.payload()).status_code,403)
        self.assertFalse(calls)


if __name__=="__main__":unittest.main()
