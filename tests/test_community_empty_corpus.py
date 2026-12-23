"""An empty public collection is different from a query with no matches."""
import unittest
from contextlib import contextmanager
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.api.routes.community import COOKIE, create_router


class EmptyCorpus(unittest.TestCase):
    def test_both_empty_paths_are_explicit_and_never_call_model(self):
        for available in (False, True):
            for preview in (False, True):
                with self.subTest(available=available,preview=preview):
                    queries=[]
                    class Cursor:
                        def execute(self,sql,args=()):self.sql=sql;queries.append(sql)  # noqa: B023
                        def fetchone(self):
                            if "m.subject='system:workspace-owner'" in self.sql:return None
                            if 'SELECT member_id FROM community.sessions' in self.sql:return None
                            if 'SELECT 1 FROM community.sessions' in self.sql:return {'session':1}
                            if 'AS available' in self.sql:return {'available':available}  # noqa: B023
                            raise AssertionError(self.sql)
                        def fetchall(self):return []
                    @contextmanager
                    def transaction():yield Cursor()
                    engine=Mock()
                    engine.answer.return_value={'mode':'no_evidence','evidence':[]}
                    engine.preview.return_value={'mode':'keyword_preview','evidence':[]}
                    app=FastAPI()
                    app.include_router(create_router(transaction, public_origin='https://test.invalid',session_seconds=300,answers=engine))
                    with TestClient(app,base_url='https://test.invalid') as client:
                        r=client.post('/api/community/ask',json={'question':'自然工作问题','keywords':['名单'],'preview_only':preview},
                            headers={'Origin':'https://test.invalid','Cookie':COOKIE+'='+'a'*43})
                    self.assertEqual(r.status_code,200)
                    if not available:
                        self.assertEqual(r.json()['reason_code'],'empty_corpus')
                        self.assertEqual(r.json()['mode'],'no_evidence')
                        self.assertEqual(r.json()['evidence'],[])
                        engine.answer.assert_not_called();engine.preview.assert_not_called()
                    else:
                        self.assertEqual(r.json()['mode'],'keyword_preview' if preview else 'no_evidence')
                        if not preview:self.assertEqual(r.json()['reason_code'],'no_matches')
                    self.assertTrue(any('EXISTS(SELECT 1 FROM community.public_topics)' in q for q in queries))
                    self.assertFalse(any("state='pending'" in q for q in queries))
