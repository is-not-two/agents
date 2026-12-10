"""Moderator-only keyword policy editing; not a public policy/debug oracle."""
import json
from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from rag_tech_retriever.domains.community_policy import ContentPolicy, PolicyError
from rag_tech_retriever.platform.community_policy_loader import PolicyUnavailable
from rag_tech_retriever.platform.community_policy_manager import PolicyManager, canonical


class PolicyPublication(BaseModel):
    """A publication is bound to the exact revision displayed to the moderator."""
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    expected_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    policy: dict
    reason: str = Field(min_length=1, max_length=500)


class PolicyPreview(BaseModel):
    """Moderator-only dry-run; sample text is never stored."""
    model_config = ConfigDict(extra='forbid')
    policy: dict
    sample: str = Field(min_length=1, max_length=20000)


def create_router(manager: PolicyManager, *, session_key: Callable, same_origin: Callable, database: Callable) -> APIRouter:
    """Only already-authorized community sessions can inspect, preview or publish rules."""
    router = APIRouter()

    def snapshot(key, target=None):
        row = database('SELECT * FROM community.content_policy_read(%s,%s)', (key, target))
        if row is not None:
            return {'revision': row['revision'], 'policy': json.loads(row['document']),
                    'digest': row['digest'], 'source': 'database', 'reason': row['reason'],
                    'created_at': row['created_at']}
        try:
            value = manager.configured_document()
            return {'revision': 0, 'policy': value, 'digest': ContentPolicy.from_mapping(value).digest,
                    'source': 'file', 'reason': '尚未启用数据库管理，发布时会先归档当前配置。'}
        except PolicyUnavailable as exc:
            raise HTTPException(503, '词库配置暂时不可用，请修复配置后重试。') from exc

    @router.get('/admin/content-policy')
    def read(request: Request, response: Response, revision: int | None = Query(None, ge=1)) -> dict:
        result = snapshot(session_key(request), revision)
        response.headers['Cache-Control'] = 'no-store'
        return {'item': result}

    @router.get('/admin/content-policy/history')
    def history(request: Request, response: Response, before: int | None = Query(None, ge=1)) -> dict:
        rows = database('SELECT * FROM community.content_policy_history(%s,%s)',
                        (session_key(request), before), many=True) or []
        response.headers['Cache-Control'] = 'no-store'
        return {'items': rows[:20], 'next': rows[19]['revision'] if len(rows) > 20 else None}

    @router.post('/admin/content-policy')
    def publish(data: PolicyPublication, request: Request, response: Response) -> dict:
        same_origin(request)
        key = session_key(request)
        # Authenticate before validating or returning policy details.
        active = database('SELECT * FROM community.content_policy_read(%s,NULL)', (key,))
        try:
            encoded = canonical(data.policy)
        except (PolicyError, ValueError, TypeError, RecursionError) as exc:
            raise HTTPException(422, '词库格式无效，请检查版本号、规则及数量限制。') from exc
        baseline = None
        if data.expected_revision == 0 and active is None:
            try:
                baseline = canonical(manager.configured_document())
            except PolicyUnavailable as exc:
                raise HTTPException(503, '原配置不可读取，不能导入数据库管理。') from exc
        row = database('SELECT community.content_policy_publish(%s,%s,%s,%s,%s,%s,%s) AS result',
                       (key, str(data.request_id), data.expected_revision, data.expected_digest,
                        encoded, data.reason, baseline))
        response.headers['Cache-Control'] = 'no-store'
        return {'item': row['result']}

    @router.post('/admin/content-policy/preview')
    def preview(data: PolicyPreview, request: Request, response: Response) -> dict:
        same_origin(request)
        database('SELECT * FROM community.content_policy_read(%s,NULL)', (session_key(request),))
        try:
            checked = ContentPolicy.from_mapping(json.loads(canonical(data.policy)))
            decision = checked.evaluate(data.sample)
        except (PolicyError, ValueError, TypeError, RecursionError) as exc:
            raise HTTPException(422, '规则或测试文字无效，请检查后重试。') from exc
        response.headers['Cache-Control'] = 'no-store'
        return {'action': decision.action, 'rule_ids': decision.rule_ids,
                'version': decision.policy_version, 'digest': decision.policy_digest}

    return router
