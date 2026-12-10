"""Version-bound replies and author-only resolution, mounted within community auth."""
from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from rag_tech_retriever.domains.community_policy import PolicyError
from rag_tech_retriever.platform.community_pagination import decode_cursor, page_result
from rag_tech_retriever.platform.community_policy_loader import PolicyUnavailable


class ReplySubmission(BaseModel):
    model_config=ConfigDict(extra="forbid")
    request_id: UUID
    body: str = Field(min_length=1,max_length=8000)


class ReplyReview(BaseModel):
    model_config=ConfigDict(extra="forbid")
    reply_id: UUID
    expected_version: int = Field(ge=1)
    request_id: UUID
    publish: StrictBool
    reason: str = Field(min_length=1,max_length=2000)


class Resolution(BaseModel):
    model_config=ConfigDict(extra="forbid")
    request_id: UUID
    expected_version: int = Field(ge=1)
    reply_id: UUID
    reply_version: int = Field(ge=1)
    reason: str = Field(default="",max_length=2000)


class Reopening(BaseModel):
    model_config=ConfigDict(extra="forbid")
    request_id: UUID
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1,max_length=2000)


def create_router(transaction: Callable, *, same_origin: Callable, session_key: Callable,
                  optional_key: Callable, validate_actor: Callable, policy: Callable,
                  database_error: Callable) -> APIRouter:
    """Reuse the original session bridge and its revoked-owner checks."""
    router=APIRouter()

    def cursor_value(value,kind):
        try:return decode_cursor(value,kind)
        except ValueError as exc:raise HTTPException(422,"分页参数无效") from exc

    def invoke(query,args):
        try:
            with transaction() as cur:
                cur.execute(query,args);return cur.fetchone()
        except Exception as exc:
            database_error(exc)
            raise

    @router.post("/questions/{question_id}/replies",status_code=201)
    def reply(question_id: UUID,data: ReplySubmission,request: Request,response: Response) -> dict:
        same_origin(request);key=session_key(request)
        with transaction() as cur:validate_actor(cur,key)
        probe=invoke("SELECT community.question_reply_probe(%s,%s,%s,%s) AS result",(key,str(question_id),str(data.request_id),data.body))
        if probe and probe.get("result"):
            response.status_code=200;response.headers["Cache-Control"]="no-store"
            return probe["result"]
        try:decision=policy().evaluate(data.body)
        except PolicyUnavailable as exc:raise HTTPException(503,detail={"code":"policy_unavailable","message":"检查暂不可用，请保留输入。"}) from exc
        except PolicyError as exc:raise HTTPException(422,detail={"code":"invalid_content","message":"正文格式无效。"}) from exc
        if decision.action=="block":raise HTTPException(422,detail={"code":"content_blocked","message":"内容不可发布。"})
        row=invoke("SELECT * FROM community.submit_question_reply(%s,%s,%s,%s,%s,%s,%s)",(
            key,str(question_id),str(data.request_id),data.body,decision.policy_version,decision.policy_digest,list(decision.rule_ids)))
        if row["replayed"]:response.status_code=200
        response.headers["Cache-Control"]="no-store"
        return {"id":str(row["reply_id"]),"version":row["reply_version"],"visibility":row["reply_visibility"],"replayed":row["replayed"],"code":"reply_review_required"}

    @router.get("/questions/{question_id}/replies")
    def replies(question_id: UUID,request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        key=optional_key(request);cursor=cursor_value(before,"question-replies:"+str(question_id))
        try:
            with transaction() as cur:
                cur.execute("SELECT * FROM community.visible_question_replies(%s,%s,%s,%s)",(
                    key,str(question_id),cursor[0] if cursor else None,cursor[1] if cursor else None))
                rows=cur.fetchall()
        except Exception as exc:
            database_error(exc)
            raise
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,"question-replies:"+str(question_id))

    @router.get("/question-reply-reviews")
    def queue(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        key=session_key(request);cursor=cursor_value(before,"question-reply-reviews")
        try:
            with transaction() as cur:
                cur.execute("SELECT * FROM community.question_reply_review_queue(%s,%s,%s)",(
                    key,cursor[0] if cursor else None,cursor[1] if cursor else None));rows=cur.fetchall()
        except Exception as exc:
            database_error(exc)
            raise
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,"question-reply-reviews")

    @router.post("/question-reply-reviews")
    def review(data: ReplyReview,request: Request,response: Response) -> dict:
        same_origin(request);key=session_key(request)
        row=invoke("SELECT * FROM community.review_question_reply(%s,%s,%s,%s,%s,%s)",(
            key,str(data.reply_id),data.expected_version,data.publish,data.reason,str(data.request_id)))
        response.headers["Cache-Control"]="no-store"
        return {"id":str(row["reply_id"]),"version":row["reply_version"],"visibility":row["reply_visibility"],"replayed":row["replayed"]}

    def resolve(key,question_id,data,chosen,chosen_version,response):
        row=invoke("SELECT * FROM community.resolve_question(%s,%s,%s,%s,%s,%s,%s)",(
            key,str(question_id),data.expected_version,chosen,chosen_version,data.reason,str(data.request_id)))
        response.headers["Cache-Control"]="no-store"
        return {"id":str(row["question_id"]),"version":row["question_version"],"state":row["question_state"],
                "accepted_reply_id":str(row["accepted_reply_id"]) if row["accepted_reply_id"] else None,
                "accepted_reply_version":row["accepted_reply_version"],"replayed":row["replayed"]}

    @router.post("/questions/{question_id}/resolution")
    def accept(question_id: UUID,data: Resolution,request: Request,response: Response) -> dict:
        same_origin(request)
        return resolve(session_key(request),question_id,data,str(data.reply_id),data.reply_version,response)

    @router.post("/questions/{question_id}/reopen")
    def reopen(question_id: UUID,data: Reopening,request: Request,response: Response) -> dict:
        same_origin(request)
        return resolve(session_key(request),question_id,data,None,None,response)

    return router
