"""Route enablement, entry matching and transport validation; native PG probe is separate."""
import unittest
from contextlib import contextmanager
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.api.routes.community import create_router
from rag_tech_retriever.api.routes.community_questions import public_question_endpoint
from rag_tech_retriever.domains.community_policy import ContentPolicy
from rag_tech_retriever.platform.record_store import StorageError


class QuestionRouteContract(unittest.TestCase):
    def test_wrapped_database_codes_are_preserved_for_questions_and_review(self):
        class DatabaseFailure(Exception):
            def __init__(self,code):self.pgcode=code
        for endpoint,code,status in [
            ("questions","23505",409),("questions","28000",401),
            ("question-reviews","28000",401),("question-reviews","42501",403),
            ("question-reviews","P0002",404),("question-reviews","40001",409),
            ("question-reviews","23505",409),("question-reviews","22023",422),
        ]:
            with self.subTest(endpoint=endpoint,code=code):
                class Cursor:
                    query=""
                    def execute(self,query,args=(),failure_code=code):
                        self.query=query
                        if "submit_question(" in query or "review_question(" in query:
                            raise StorageError("DATABASE_PRIVATE_INFO") from DatabaseFailure(failure_code)
                    def fetchone(self):
                        return {"member_id":str(uuid4())} if "SELECT member_id" in self.query else None
                @contextmanager
                def transaction():yield Cursor()
                app=FastAPI()
                p=ContentPolicy.from_mapping({"version":"v1","max_chars":20000,"rules":[]})
                app.include_router(create_router(transaction,public_origin="https://test.local",session_seconds=300,question_policy=lambda p=p:p))
                body={"request_id":str(uuid4()),"body":"普通问题"} if endpoint=="questions" else {
                    "question_id":str(uuid4()),"expected_version":1,"publish":True,"reason":"checked","request_id":str(uuid4())}
                with TestClient(app,base_url="https://test.local",headers={"Origin":"https://test.local","Cookie":"__Secure-community_session="+"x"*43}) as client:
                    reply=client.post("/api/community/"+endpoint,json=body)
                    self.assertEqual(reply.status_code,status)
                    self.assertNotIn("DATABASE_PRIVATE_INFO",reply.text)

    def test_entry_registry_does_not_open_arbitrary_community_paths(self):
        valid="/api/community/questions/"+str(uuid4())
        for method,path,expected in [
            ("GET","/api/community/questions",True),("POST","/api/community/questions",True),
            ("GET",valid,True),("POST",valid,False),("DELETE",valid,False),
            ("GET",valid+"/private",False),("GET","/api/community/questions/not-a-uuid",False),
            ("GET","/api/community/questions-evil",False),("POST","/api/community/reviews",False),
            ("GET","/api/community/questions/"+str(uuid4())+"/",False),
            ("GET",valid+"/replies",True),("POST",valid+"/replies",True),
            ("POST",valid+"/resolution",True),("GET",valid+"/resolution",False),
            ("POST",valid+"/reopen",True),("DELETE",valid+"/replies",False),
            ("GET","/api/community/question-reply-reviews",True),
            ("POST",valid+"/replies/anything",False),
        ]:
            with self.subTest(method=method,path=path):
                self.assertEqual(public_question_endpoint(method,path),expected)

    def test_feature_absent_unless_explicitly_supplied(self):
        def unavailable():raise AssertionError("DB must not be accessed")
        router=create_router(unavailable,public_origin="https://test.local",session_seconds=300)
        self.assertFalse(any(r.path=="/api/community/questions" for r in router.routes))
        app=FastAPI();app.include_router(router)
        with TestClient(app,base_url="https://test.local") as client:
            self.assertEqual(client.get("/api/community/questions-status").json(),{"enabled":False})

    def test_enabled_router_rejects_malformed_or_unknown_input_without_db_write(self):
        calls=[]
        class Cursor:
            def execute(self,query,args=()):calls.append(query)
            def fetchone(self):return None
        @contextmanager
        def transaction():yield Cursor()
        policy=ContentPolicy.from_mapping({"version":"v1","max_chars":20000,"rules":[]})
        app=FastAPI()
        app.include_router(create_router(transaction,public_origin="https://test.local",session_seconds=300,question_policy=lambda:policy))
        with TestClient(app,base_url="https://test.local") as client:
            for payload in [
                {"request_id":str(uuid4())},
                {"request_id":str(uuid4()),"body":"test","visibility":"public"},
                {"request_id":str(uuid4()),"body":"test","author_id":str(uuid4())},
                {"request_id":"invalid","body":"test"},
            ]:
                with self.subTest(payload=payload):
                    self.assertEqual(client.post("/api/community/questions",json=payload).status_code,422)
            self.assertEqual(client.post("/api/community/questions",json={"request_id":str(uuid4()),"body":"test"},
                                        headers={"Origin":"https://evil.local"}).status_code,403)
            self.assertEqual(client.post("/api/community/questions",json={"request_id":str(uuid4()),"body":"test"},
                                        headers={"Origin":"https://test.local"}).status_code,401)
        self.assertEqual(calls,[])


if __name__=="__main__":unittest.main()
