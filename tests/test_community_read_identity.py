from contextlib import contextmanager
from unittest.mock import Mock

from rag_tech_retriever.platform.community_read_identity import public_read_member


def test_only_database_identity_allocates_member_bucket():
    cur=Mock()
    @contextmanager
    def transaction():
        yield cur
    assert public_read_member(transaction,"invalid") is None
    cur.execute.assert_not_called()
    cur.fetchone.return_value=None
    assert public_read_member(transaction,"a"*43) is None
    statement,params=cur.execute.call_args.args
    assert "expires_at>now()" in statement and len(params[0])==32
    cur.fetchone.return_value={"member_id":"same-member"}
    assert public_read_member(transaction,"a"*43)==public_read_member(transaction,"b"*43)=="same-member"
def test_shared_ip_routes_member_and_caps_lookups():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from rag_tech_retriever.common.middleware.rate_limiter import RateLimitMiddleware
    app=FastAPI()
    calls=[]
    def member(token):
        calls.append(token)
        return {"a"*43:"first","b"*43:"second","c"*43:"first"}.get(token)
    app.add_middleware(RateLimitMiddleware,limit=1,read_lookup_limit=5,read_member=member)
    @app.get("/api/community/topics")
    def topics():
        return {}
    with TestClient(app) as client:
        def read(char):
            return client.get("/api/community/topics",headers={"Cookie":"__Secure-community_session="+char*43}).status_code
        assert [read(c) for c in "abcxyz"]==[200,200,429,200,429,429]
        assert len(calls)==5

def test_identity_timing_excludes_token_and_separates_phases(monkeypatch):
    from rag_tech_retriever.platform import community_read_identity as identity
    ticks=iter([0,.01,.012,.015])
    monkeypatch.setattr(identity,"perf_counter",lambda:next(ticks))
    cur=Mock()
    cur.fetchone.return_value=None
    @contextmanager
    def transaction():
        yield cur
    samples=[]
    assert identity.public_read_member(transaction,"a"*43,observe=samples.append) is None
    assert {k:round(v) for k,v in samples[0].items()}=={"enter_ms":10,"query_ms":2,"exit_ms":3}


def test_private_reads_use_same_verified_member_budget_not_shared_ip():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from rag_tech_retriever.common.middleware.rate_limiter import (
        COMMUNITY_MEMBER_READ_PATHS,
        RateLimitMiddleware,
    )
    for path in COMMUNITY_MEMBER_READ_PATHS:
        calls=[]
        def member(token):
            calls.append(token)  # noqa: B023
            return {'a'*43:'first','b'*43:'second','c'*43:'first'}.get(token)
        app=FastAPI();app.add_middleware(RateLimitMiddleware,limit=1,read_lookup_limit=10,read_member=member)
        app.get(path)(lambda: {})  # noqa: PIE807
        with TestClient(app) as client:
            def read(char):return client.get(path,headers={'Cookie':'__Secure-community_session='+char*43}).status_code  # noqa: B023
            assert [read(c) for c in 'abcxy']==[200,200,429,200,429],path
            assert len(calls)==5


def test_private_identity_shares_public_quota_and_does_not_cover_writes_or_arbitrary_paths():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from rag_tech_retriever.common.middleware.rate_limiter import RateLimitMiddleware
    calls=[]
    def member(token):calls.append(token);return 'same-member'
    app=FastAPI();app.add_middleware(RateLimitMiddleware,limit=1,read_lookup_limit=10,read_member=member)
    for path in ['/api/community/topics','/api/community/mine','/api/community/topics/unknown']:
        app.get(path)(lambda: {})  # noqa: PIE807
    app.post('/api/community/mine')(lambda: {})  # noqa: PIE807
    cookie={'Cookie':'__Secure-community_session='+'a'*43}
    with TestClient(app) as client:
        assert client.get('/api/community/topics',headers=cookie).status_code==200
        assert client.get('/api/community/mine',headers=cookie).status_code==429
        assert len(calls)==2
        assert client.post('/api/community/mine',headers=cookie).status_code==200
        assert client.get('/api/community/topics/unknown',headers=cookie).status_code==429
        assert len(calls)==2
