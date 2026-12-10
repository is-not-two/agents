"""Free questions: explicit admission, replay-safe writes and scoped visibility."""
import re
from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from rag_tech_retriever.domains.community_policy import PolicyError
from rag_tech_retriever.platform.community_pagination import decode_cursor, page_result
from rag_tech_retriever.platform.community_policy_loader import PolicyUnavailable


def public_question_endpoint(method: str,path: str) -> bool:
    """Exact enabled entry paths only; granting entry never grants object ownership."""
    if path in {"/api/community/questions","/api/community/question-reviews","/api/community/question-reply-reviews"}:
        return method in {"GET","POST"}
    suffix=re.fullmatch(
        r"/api/community/questions/[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}/(replies|resolution|reopen)",path)
    if suffix:return method=="POST" or (method=="GET" and suffix.group(1)=="replies")
    return method=="GET" and re.fullmatch(
        r"/api/community/questions/[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",path
    ) is not None


class QuestionSubmission(BaseModel):
    """Only a body is required besides the retry-safe request identifier."""
    model_config=ConfigDict(extra="forbid")
    request_id: UUID
    body: str = Field(min_length=1,max_length=20000)
    title: str = Field(default="",max_length=120)


class QuestionReview(BaseModel):
    """A moderator decision bound to the version actually inspected."""
    model_config=ConfigDict(extra="forbid")
    question_id: UUID
    expected_version: int = Field(ge=1)
    publish: StrictBool
    reason: str = Field(min_length=1,max_length=2000)
    request_id: UUID


def create_router(transaction: Callable, *, same_origin: Callable, session_key: Callable,
                  policy: Callable, cookie_name: str, collaboration_enabled: bool = False,termination_hours: int = 24,support_grant_hours: int = 8,
                  attachment_release: str = "clean", attachment_member_bytes: int = 10485760,
                  attachment_total_bytes: int = 536870912) -> APIRouter:
    """Mount inside the existing community router; this module never authorizes workspace."""
    router=APIRouter()

    def actor(cur,key):
        cur.execute("SELECT member_id FROM community.sessions WHERE token_digest=%s AND expires_at>now()",(key,))
        if not cur.fetchone():raise HTTPException(401,detail={"code":"session_expired","message":"请重新登录交流区。"})

    def optional_key(request):
        # Existing owner bridge must be revalidated if a community cookie is present.
        return session_key(request) if request.cookies.get(cookie_name) else b""

    def review_error(exc):
        code=getattr(exc,"pgcode",None) or getattr(exc.__cause__,"pgcode",None)
        if code=="28000":raise HTTPException(401,"请重新登录交流区。") from exc
        if code=="42501":raise HTTPException(403,"当前身份不能审核该问题。") from exc
        if code=="P0002":raise HTTPException(404,"问题不存在。") from exc
        if code=="23505":
            # 同一 request_id 换了正文/回复内容：这是可重试的请求编号冲突，不是版本过期。
            diag=getattr(getattr(exc,"__cause__",None),"diag",None) or getattr(exc,"diag",None)
            primary=(getattr(diag,"message_primary","") or "").lower()
            if "request" in primary or "operation key" in primary:
                raise HTTPException(409,detail={"code":"request_conflict","message":"该请求编号已用于其他内容，请核对后再提交。"}) from exc
            raise HTTPException(409,"问题版本或审核请求已变化，请重新核对。") from exc
        if code=="40001":raise HTTPException(409,"问题版本或审核请求已变化，请重新核对。") from exc
        if code=="22023":raise HTTPException(422,"请填写有效审核理由。") from exc
        raise exc

    @router.get("/question-reviews")
    def review_queue(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        key=session_key(request)
        try:cursor=decode_cursor(before,"question-reviews")
        except ValueError as exc:raise HTTPException(422,"分页参数无效") from exc
        try:
            with transaction() as cur:
                cur.execute("SELECT * FROM community.question_review_queue(%s,%s,%s)",(key,cursor[0] if cursor else None,cursor[1] if cursor else None))
                rows=cur.fetchall()
        except Exception as exc:
            review_error(exc)
            raise
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,"question-reviews")

    @router.post("/question-reviews")
    def review(data: QuestionReview,request: Request,response: Response) -> dict:
        same_origin(request);key=session_key(request)
        try:
            with transaction() as cur:
                cur.execute("SELECT * FROM community.review_question(%s,%s,%s,%s,%s,%s)",(
                    key,str(data.question_id),data.expected_version,data.publish,data.reason,str(data.request_id)))
                row=cur.fetchone()
        except Exception as exc:
            review_error(exc)
            raise
        response.headers["Cache-Control"]="no-store"
        return {"id":str(row["question_id"]),"version":row["question_version"],"visibility":row["question_visibility"],"replayed":row["replayed"]}

    @router.post('/questions',status_code=201)
    def submit(data: QuestionSubmission, request: Request, response: Response) -> dict:
        same_origin(request)
        key=session_key(request)
        with transaction() as cur:actor(cur,key)
        try:
            with transaction() as cur:
                cur.execute("SELECT community.question_submission_probe(%s,%s,%s,%s) AS result",(key,str(data.request_id),data.title,data.body))
                probe=cur.fetchone()
        except Exception as exc:
            review_error(exc)
            raise
        if probe and probe.get("result"):
            response.status_code=200;response.headers['Cache-Control']='no-store'
            return probe["result"]
        try:
            snapshot=policy()
            decision=snapshot.evaluate(data.body)
            if data.title: title_decision=snapshot.evaluate(data.title)
            else:title_decision=decision
        except PolicyUnavailable as exc:
            raise HTTPException(503,detail={"code":"policy_unavailable","message":"提问检查暂不可用，请保留内容稍后重试。"}) from exc
        except PolicyError as exc:
            raise HTTPException(422,detail={"code":"invalid_content","message":"请检查正文长度及字符。"}) from exc
        # Combine title/body; do not let an unsafe title bypass the body policy.
        decisions=[decision,title_decision]
        action=max((d.action for d in decisions),key={"allow":0,"review":1,"block":2}.get)
        if action=='block':
            raise HTTPException(422,detail={"code":"content_blocked","message":"内容包含不允许发布的信息，请修改后发送。"})
        try:
            with transaction() as cur:
                cur.execute("SELECT * FROM community.submit_question(%s,%s,%s,%s,%s,%s,%s,%s)",
                    (key,str(data.request_id),data.title,data.body,action,decision.policy_version,decision.policy_digest,
                     sorted(set().union(*(d.rule_ids for d in decisions)))))
                row=cur.fetchone()
        except Exception as exc:
            code=getattr(exc,"pgcode",None) or getattr(exc.__cause__,"pgcode",None)
            if code=='28000':raise HTTPException(401,"会话已失效") from exc
            if code=='23505':raise HTTPException(409,detail={"code":"request_conflict","message":"该请求已用于其他内容，请检查已发送的问题。"}) from exc
            raise
        if row['replayed']:response.status_code=200
        response.headers['Cache-Control']='no-store'
        return {"id":str(row['question_id']),"version":row['question_version'],"visibility":row['question_visibility'],
                "replayed":row['replayed'],"code":"content_review_required" if row['question_visibility']=='pending' else "submitted"}

    @router.get('/questions')
    def listing(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        # The feed is public only, independent of whoever is logged in.
        try:cursor=decode_cursor(before,"questions")
        except ValueError as exc:raise HTTPException(422,"分页参数无效") from exc
        with transaction() as cur:
            cur.execute("SELECT id,title,left(body,180) AS excerpt,state,visibility,version,created_at FROM community.visible_questions(%s,NULL,%s,%s)",
                        (b"",cursor[0] if cursor else None,cursor[1] if cursor else None))
            rows=cur.fetchall()
        response.headers['Cache-Control']='no-store'
        return page_result(rows,20,"questions")

    @router.get('/questions/{question_id}')
    def detail(question_id: UUID,request: Request,response: Response) -> dict:
        key=optional_key(request)
        with transaction() as cur:
            cur.execute("SELECT q.*,r.* FROM community.visible_questions(%s,%s,NULL,NULL) q JOIN LATERAL community.question_resolution_info(%s,q.id) r ON true",(key,str(question_id),key))
            row=cur.fetchone()
        if not row:raise HTTPException(404,"内容不存在或尚未公开。")
        response.headers['Cache-Control']='no-store'
        return {"item":row}

    from rag_tech_retriever.api.routes.community_question_discussion import (
        create_router as discussion_router,
    )
    router.include_router(discussion_router(transaction,same_origin=same_origin,session_key=session_key,
                                          optional_key=optional_key,validate_actor=actor,policy=policy,database_error=review_error))
    if collaboration_enabled:
        from rag_tech_retriever.api.routes.community_help import create_router as help_router
        router.include_router(help_router(transaction,same_origin=same_origin,session_key=session_key,
                                          optional_key=optional_key,validate_actor=actor,policy=policy,termination_hours=termination_hours,support_grant_hours=support_grant_hours,
                                          attachment_release=attachment_release,attachment_member_bytes=attachment_member_bytes,
                                          attachment_total_bytes=attachment_total_bytes))
    return router
