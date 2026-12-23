"""Transport constraints complement the separate real PG authorization/race probe."""
import unittest
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from rag_tech_retriever.api.routes.community import create_router
from rag_tech_retriever.api.routes.community_help import Agreement, public_help_endpoint
from rag_tech_retriever.domains.community_policy import ContentPolicy


class HelpContract(unittest.TestCase):
    def test_disabled_help_flag_does_not_mount_commands(self):
        def unavailable():raise AssertionError("no database needed")
        policy=ContentPolicy.from_mapping({"version":"v1","max_chars":20000,"rules":[]})
        for question_policy,enabled in ((None,True),(lambda:policy,False)):
            with self.subTest(policy=question_policy is not None,enabled=enabled):
                app=FastAPI();app.include_router(create_router(unavailable,public_origin="https://test.local",session_seconds=300,
                                                              question_policy=question_policy,collaboration_enabled=enabled))
                with TestClient(app,base_url="https://test.local") as client:
                    self.assertEqual(client.get("/api/community/collaboration-status").json(),{"enabled":False})
                    self.assertEqual(client.get("/api/community/help-requests").status_code,404)

    def test_exact_entry_paths_do_not_open_payments_or_workspace(self):
        item=str(uuid4());base="/api/community/"
        cases=[("GET","help-requests",True),("POST","help-requests",True),("DELETE","help-requests",False),
               ("GET","help-requests/"+item,True),("PATCH","help-requests/"+item,True),
               ("POST","help-requests/"+item+"/selection",True),("GET","help-requests/"+item+"/selection",False),
               ("GET","help-requests/"+item+"/applications",True),("POST","help-requests/"+item+"/applications",True),
               ("POST","help-requests/"+item+"/applications/extra",False),
               ("GET","cases/"+item,True),("GET","cases/"+item+"/private",False),
               ("GET","cases/"+item+"/messages",True),("POST","cases/"+item+"/messages",True),
               ("GET","cases/"+item+"/events",True),("POST","cases/"+item+"/events",False),
               ("POST","cases/"+item+"/acceptance",True),("GET","cases/"+item+"/acceptance",False),
               ("POST","cases/"+item+"/termination-confirmations",True),
               ("POST","support/cases/"+item+"/resolutions",True),
               ("GET","support/disputes",True),("POST","support/disputes",False),
               ("POST","support/access-requests/"+item+"/decisions",True),
               ("GET","support/access-requests/"+item+"/decisions",False),
               ("POST","cases/"+item+"/agreement-acceptances",True),("POST","cases/"+item+"/paid",False),
               ("PATCH","applications/"+item,True),("DELETE","applications/"+item,False),
               ("GET","help-reviews",True),("POST","help-reviews",False),
               ("GET","help-requests/not-a-uuid",False),("GET","help-requests/"+item+"/",False),
               ("GET","workspace-session",False),("POST","wallets",False)]
        for method,path,expected in cases:
            with self.subTest(method=method,path=path):self.assertEqual(public_help_endpoint(method,base+path),expected)

    def test_payload_overposting_and_unauthenticated_calls_never_write(self):
        def unavailable():raise AssertionError("validation/auth must precede database")
        policy=ContentPolicy.from_mapping({"version":"v1","max_chars":20000,"rules":[]})
        app=FastAPI();app.include_router(create_router(unavailable,public_origin="https://test.local",session_seconds=300,
                                                      question_policy=lambda:policy,collaboration_enabled=True))
        payload={"request_id":str(uuid4()),"mode":"free","title":"test","summary":"test","category":"test","service_kind":"guidance"}
        with TestClient(app,base_url="https://test.local") as client:
            for extra in ({"mode":"paid"},{"requester_id":str(uuid4())},{"visibility":"public"},{"budget":100},
                          {"title":"x"*121},{"private_context":"x"*12001},{"service_kind":"anything"}):
                with self.subTest(extra=next(iter(extra))):
                    self.assertEqual(client.post("/api/community/help-requests",json={**payload,**extra}).status_code,422)
            self.assertEqual(client.post("/api/community/help-requests",json=payload).status_code,403)
            self.assertEqual(client.post("/api/community/help-requests",json=payload,headers={"Origin":"https://test.local"}).status_code,401)
            target="/api/community/help-requests/"+str(uuid4())+"/selection"
            self.assertEqual(client.post(target,json={"request_id":str(uuid4()),"expected_version":1,"application_id":str(uuid4()),
                                                      "requester_confirmed":False,"agreement":{}}).status_code,422)

    def test_agreement_has_explicit_scope_and_timezone(self):
        valid={"deliverables":"test","acceptance_criteria":"test","excluded_scope":"test","max_revisions":2}
        self.assertIsNone(Agreement(**valid).deadline_at)
        self.assertIsNotNone(Agreement(**valid,deadline_at="2027-01-01T20:00:00+08:00").deadline_at)
        for patch in ({"deadline_at":"2027-01-01T20:00:00"},{"max_revisions":-1},{"max_revisions":21},{"excluded_scope":""},
                      {"payments":True}):
            with self.subTest(patch=patch),self.assertRaises(ValidationError):Agreement(**{**valid,**patch})

    def test_case_transport_requires_current_references_and_explicit_confirmations(self):
        def unavailable():raise AssertionError("invalid payload must not access the database")
        policy=ContentPolicy.from_mapping({"version":"v1","max_chars":20000,"rules":[]})
        app=FastAPI();app.include_router(create_router(unavailable,public_origin="https://test.local",session_seconds=300,question_policy=lambda:policy,collaboration_enabled=True))
        base="/api/community/cases/"+str(uuid4())+"/"
        command={"request_id":str(uuid4()),"expected_version":1}
        with TestClient(app,base_url="https://test.local") as client:
            for endpoint,payload in [
                ("messages",{**command,"body":"","author_id":str(uuid4())}),
                ("messages",{"request_id":str(uuid4()),"body":"missing version"}),
                ("deliveries",{**command,"body":"test","agreement_id":str(uuid4()),"file_ids":[str(uuid4()) for _ in range(4)]}),
                ("acceptance",{**command,"delivery_id":str(uuid4()),"agreement_id":str(uuid4()),"verified":False}),
                ("revision-requests",{**command,"delivery_id":str(uuid4()),"reason":"test","within_scope_confirmed":False}),
                ("termination-confirmations",{**command,"reason":"missing request"}),
            ]:
                with self.subTest(endpoint=endpoint):self.assertEqual(client.post(base+endpoint,json=payload).status_code,422)
            self.assertEqual(client.post("/api/community/support/access-requests/"+str(uuid4())+"/decisions",json={**command,"approve":"true","permission":"read","reason":"test"}).status_code,422)


if __name__=="__main__":unittest.main()
