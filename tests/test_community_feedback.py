"""Private draft/list use one body-scoped feedback query; SQL behavior tested on PG."""
import unittest
from contextlib import contextmanager
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.api.routes.community import _AUTHOR_FEEDBACK_JOIN, COOKIE, create_router


class FeedbackContract(unittest.TestCase):
    def setUp(self):
        self.post=str(uuid4());self.actor=str(uuid4());self.queries=[]
        owner=self
        class Cursor:
            row=None
            def execute(self,query,values=()):
                owner.queries.append((query,values))
                self.row={'member_id':owner.actor} if query.startswith('SELECT member_id') else None
                if _AUTHOR_FEEDBACK_JOIN in query:
                    self.row={'id':owner.post,'title':'draft','body':'private draft','state':'rejected','version':4,'author_feedback':'explicit author advice'}
            def fetchone(self):return self.row
            def fetchall(self):return [self.row] if self.row else []
        @contextmanager
        def transaction():yield Cursor()
        app=FastAPI();app.include_router(create_router(transaction,public_origin='https://test.invalid',session_seconds=300))
        self.client=TestClient(app,base_url='https://test.invalid',headers={'Cookie':COOKIE+'='+'a'*43})

    def test_both_owner_endpoints_share_revision_boundary_not_adjacent_version(self):
        listed=self.client.get('/api/community/mine')
        draft=self.client.get('/api/community/draft?post='+self.post)
        self.assertEqual(listed.status_code,200);self.assertEqual(draft.status_code,200)
        self.assertEqual(listed.json()['items'][0]['author_feedback'],'explicit author advice')
        self.assertEqual(draft.json()['item']['author_feedback'],'explicit author advice')
        reads=[(q,v) for q,v in self.queries if _AUTHOR_FEEDBACK_JOIN in q]
        self.assertEqual(len(reads),2)
        for query,values in reads:
            self.assertIn('feedback.version<p.version',query)
            self.assertIn('previous.version>=feedback.version',query)
            self.assertIn('previous.version<p.version',query)
            self.assertIn('ORDER BY feedback.version DESC LIMIT 1',query)
            self.assertNotIn('rationale',query)
            self.assertNotIn('r.version=p.version-1',query)
        self.assertIn('p.author_id=%s',reads[0][0]);self.assertEqual(reads[0][1],(self.actor,))
        self.assertIn('s.member_id=p.author_id',reads[1][0]);self.assertIn('s.token_digest=%s',reads[1][0])
        self.assertEqual(reads[1][1][0],self.post)

    def test_invalid_session_never_queries_private_feedback(self):
        client=TestClient(self.client.app,base_url='https://test.invalid')
        self.assertEqual(client.get('/api/community/mine').status_code,401)
        self.assertEqual(client.get('/api/community/draft?post='+self.post).status_code,401)
        self.assertFalse(self.queries)


if __name__=='__main__':unittest.main()
