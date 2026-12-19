"""Free help recruitment and bilateral selection; no workspace or payment authority."""
import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from rag_tech_retriever.domains.community_policy import PolicyError
from rag_tech_retriever.platform.community_pagination import decode_cursor, page_result
from rag_tech_retriever.platform.community_policy_loader import PolicyUnavailable
from rag_tech_retriever.platform.community_uploads import UploadRejected, validate_upload


class Command(BaseModel):
    model_config=ConfigDict(extra="forbid")
    request_id: UUID


class VersionCommand(Command):
    expected_version: int = Field(ge=1)


class HelpDraft(Command):
    mode: Literal["free"]
    title: str = Field(min_length=1,max_length=120)
    summary: str = Field(min_length=1,max_length=8000)
    private_context: str = Field(default="",max_length=12000)
    category: str = Field(min_length=1,max_length=40)
    service_kind: Literal["diagnosis","guidance","delivery"]


class Publish(VersionCommand):
    public_confirmed: Literal[True]


class HelpUpdate(HelpDraft):
    expected_version: int = Field(ge=1)


class HelpReview(VersionCommand):
    publish: StrictBool
    reason: str = Field(min_length=1,max_length=2000)


class Application(Command):
    approach: str = Field(min_length=1,max_length=4000)
    estimate: str = Field(min_length=1,max_length=400)


class ApplicationUpdate(Application):
    expected_version: int = Field(ge=1)


class Agreement(BaseModel):
    model_config=ConfigDict(extra="forbid")
    deliverables: str = Field(min_length=1,max_length=4000)
    acceptance_criteria: str = Field(min_length=1,max_length=4000)
    excluded_scope: str = Field(min_length=1,max_length=2000)
    deadline_at: datetime | None = None
    max_revisions: int = Field(ge=0,le=20)

    @field_validator("deadline_at")
    @classmethod
    def aware_deadline(cls,value):
        """Never silently interpret a user deadline using the server time zone."""
        if value is not None and value.tzinfo is None:raise ValueError("deadline needs a time zone")
        return value


class Selection(VersionCommand):
    application_id: UUID
    requester_confirmed: Literal[True]
    agreement: Agreement


class AgreementAcceptance(VersionCommand):
    agreement_id: UUID


class ReasonCommand(VersionCommand):
    reason: str = Field(min_length=1,max_length=2000)


class Message(VersionCommand):
    body: str = Field(min_length=1,max_length=8000)


class Delivery(VersionCommand):
    agreement_id: UUID
    body: str = Field(min_length=1,max_length=12000)
    file_ids: list[UUID] = Field(default_factory=list,max_length=3)


class Revision(ReasonCommand):
    delivery_id: UUID
    within_scope_confirmed: Literal[True]


class HelpFileUpload(Command):
    """私有协作附件：与帖子附件同一套准入规则（1 MiB、类型白名单、魔数/结构校验）。"""

    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=150)
    content: str = Field(min_length=1, max_length=2_000_000)


class Acceptance(VersionCommand):
    delivery_id: UUID
    agreement_id: UUID
    verified: Literal[True]


class TerminationResponse(ReasonCommand):
    termination_request_id: UUID


class DisputeResolution(ReasonCommand):
    outcome: Literal["resume","cancel"]


class SupportAccess(ReasonCommand):
    case_id: UUID


class SupportDecision(ReasonCommand):
    approve: StrictBool
    permission: Literal["read","resolve","files","resolve_files"]


CASE_COMMANDS=frozenset({"message","deliver","revise","accept_delivery","dispute","termination_request","termination_confirm","termination_reject","termination_withdraw","resolve"})


_UUID=r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


def public_help_endpoint(method: str,path: str) -> bool:
    """Exact transport entry only; each database function enforces object scope."""
    root="/api/community/"
    if path==root+"help-requests":return method in {"GET","POST"}
    if path==root+"help-reviews":return method=="GET"
    if path==root+"notifications":return method=="GET"
    if path==root+"my/participation":return method=="GET"
    if path==root+"support/access-requests":return method in {"GET","POST"}
    if path in {root+"support/disputes",root+"support/grants"}:return method=="GET"
    if re.fullmatch(root+r"support/access-requests/"+_UUID+r"/decisions",path):return method=="POST"
    if re.fullmatch(root+r"help-requests/"+_UUID,path):return method in {"GET","PATCH"}
    if re.fullmatch(root+r"help-requests/"+_UUID+r"/applications",path):return method in {"GET","POST"}
    if re.fullmatch(root+r"help-requests/"+_UUID+r"/(publish|review|selection|close)",path):return method=="POST"
    if re.fullmatch(root+r"applications/"+_UUID,path):return method=="PATCH"
    if re.fullmatch(root+r"applications/"+_UUID+r"/withdraw",path):return method=="POST"
    if re.fullmatch(root+r"notifications/[1-9][0-9]{0,18}/read",path):return method=="POST"
    if re.fullmatch(root+r"cases/"+_UUID,path):return method=="GET"
    if re.fullmatch(root+r"cases/"+_UUID+r"/files",path):return method in {"GET","POST"}
    if re.fullmatch(root+r"cases/"+_UUID+r"/files/"+_UUID,path):return method=="GET"
    if re.fullmatch(root+r"cases/"+_UUID+r"/files/"+_UUID+r"/remove",path):return method=="POST"
    if re.fullmatch(root+r"cases/"+_UUID+r"/(messages|deliveries)",path):return method in {"GET","POST"}
    if re.fullmatch(root+r"cases/"+_UUID+r"/events",path):return method=="GET"
    if re.fullmatch(root+r"cases/"+_UUID+r"/(revision-requests|acceptance|disputes|termination-requests|termination-confirmations|termination-rejections|termination-withdrawals)",path):return method=="POST"
    if re.fullmatch(root+r"support/cases/"+_UUID+r"/resolutions",path):return method=="POST"
    return method=="POST" and bool(re.fullmatch(root+r"cases/"+_UUID+r"/(agreement-acceptances|decline|cancel-selection)",path))


def create_router(transaction: Callable, *, same_origin: Callable, session_key: Callable,
                  optional_key: Callable, validate_actor: Callable, policy: Callable,termination_hours: int = 24,support_grant_hours: int = 8,
                  attachment_release: str = "clean", attachment_member_bytes: int = 10485760,
                  attachment_total_bytes: int = 536870912) -> APIRouter:
    """Share community sessions, keep raw/private tables out of application grants."""
    router=APIRouter()
    if not 1<=termination_hours<=168:raise ValueError("termination hours must be 1..168")
    if not 1<=support_grant_hours<=24:raise ValueError("support grant hours must be 1..24")
    if attachment_release not in ("clean","structural"):
        raise ValueError("attachment release must be clean or structural")
    if not 1048576<=attachment_member_bytes<=attachment_total_bytes<=2**63-1:
        raise ValueError("attachment quotas must fit positive bigint storage budgets")

    def database_error(exc):
        code=getattr(exc,"pgcode",None) or getattr(exc.__cause__,"pgcode",None)
        if code=="23505":
            # 幂等键冲突（同一 request_id 换了内容）与版本冲突要分开，前端文案不同。
            diag=getattr(getattr(exc,"__cause__",None),"diag",None) or getattr(exc,"diag",None)
            primary=(getattr(diag,"message_primary","") or "").lower()
            if "operation key" in primary or "request" in primary:
                raise HTTPException(409,detail={"code":"request_conflict","message":"该请求编号已用于其他内容，请核对后再提交。"}) from exc
            raise HTTPException(409,"协作请求暂不能处理，请核对身份、版本与填写。") from exc
        status={"28000":401,"42501":403,"P0002":404,"40001":409,
                "22023":422,"23514":422,"23502":422,"22P02":422,"22007":422}.get(code)
        if status:raise HTTPException(status,"协作请求暂不能处理，请核对身份、版本与填写。") from exc
        raise exc

    def query(sql,args,*,many=False):
        try:
            with transaction() as cur:
                # 放行口径随事务下发：clean=只认扫描 clean；structural=允许结构校验通过（未扫描）。
                cur.execute("SELECT set_config('shilie.attachment_release',%s,true)",(attachment_release,))
                cur.execute(sql,args)
                return cur.fetchall() if many else cur.fetchone()
        except Exception as exc:
            database_error(exc)
            raise

    def checked_content(*texts):
        try:
            snapshot=policy()
            if any(snapshot.evaluate(text).action=="block" for text in texts if text):
                raise HTTPException(422,detail={"code":"content_blocked","message":"内容包含不允许发布的信息，请修改后重试。"})
        except PolicyUnavailable as exc:raise HTTPException(503,detail={"code":"policy_unavailable","message":"内容检查暂不可用，请保留输入稍后重试。"}) from exc
        except PolicyError as exc:raise HTTPException(422,detail={"code":"invalid_content","message":"请检查标题、说明与背景的格式与长度。"}) from exc

    def command(kind,target,data,request,response,*,texts=()):
        same_origin(request);key=session_key(request)
        payload=data.model_dump(mode="json",exclude={"request_id","expected_version"})
        args=(key,kind,str(target) if target else None,getattr(data,"expected_version",None),str(data.request_id),json.dumps(payload))
        if texts:
            with transaction() as cur:validate_actor(cur,key)
            probe_args=(key,"case:"+kind if kind in CASE_COMMANDS else kind,*args[2:])
            probe=query("SELECT community.help_operation_probe(%s,%s,%s,%s,%s,%s::jsonb) AS result",probe_args)
            if probe and probe.get("result"):
                response.headers["Cache-Control"]="no-store";response.status_code=200
                return probe["result"]
            checked_content(*texts)
        if kind in CASE_COMMANDS:
            # A pending termination past its deadline must not freeze delivery forever.
            query("SELECT community.help_expire_case(%s) AS changed",(str(target),))
            row=query("SELECT community.help_case_command(%s,%s,%s,%s,%s,%s::jsonb,%s) AS result",(*args,termination_hours))
        else:row=query("SELECT community.help_command(%s,%s,%s,%s,%s,%s::jsonb) AS result",args)
        result=row["result"];response.headers["Cache-Control"]="no-store"
        response.status_code=200 if result["replayed"] or kind not in {"create","apply","select","message","deliver"} else 201
        return result

    def cursor(before,kind):
        try:return decode_cursor(before,kind)
        except ValueError as exc:raise HTTPException(422,"分页参数无效") from exc

    @router.post("/help-requests")
    def create(data: HelpDraft,request: Request,response: Response) -> dict:
        return command("create",None,data,request,response,texts=(data.title,data.summary,data.private_context,data.category))

    @router.get("/help-requests")
    def listing(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        pos=cursor(before,"help-requests")
        rows=query("SELECT * FROM community.help_requests_page(%s,NULL,%s,%s)",(b"",pos[0] if pos else None,pos[1] if pos else None),many=True)
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,"help-requests")

    @router.patch("/help-requests/{target}")
    def edit(target: UUID,data: HelpUpdate,request: Request,response: Response) -> dict:
        return command("edit",target,data,request,response,texts=(data.title,data.summary,data.private_context,data.category))

    @router.get("/help-requests/{target}")
    def detail(target: UUID,request: Request,response: Response) -> dict:
        key=optional_key(request)
        # One snapshot, no separate auth/read race for the private field.
        row=query("SELECT h.*,community.help_private_context(%s,h.id) AS private_context,community.help_visible_case_for_request(%s,h.id) AS active_case_id FROM community.help_requests_page(%s,%s,NULL,NULL) h",(key,key,key,str(target)))
        if row is None:raise HTTPException(404,"需求不存在或尚未公开")
        if not row["viewer_is_author"]:row.pop("private_context",None)
        if row.get("active_case_id") is None:row.pop("active_case_id",None)
        response.headers["Cache-Control"]="no-store"
        return {"item":row}

    @router.post("/help-requests/{target}/publish")
    def publish(target: UUID,data: Publish,request: Request,response: Response) -> dict:
        same_origin(request);key=session_key(request)
        row=query("SELECT * FROM community.help_requests_page(%s,%s,NULL,NULL)",(key,str(target)))
        if not row or not row["viewer_is_author"]:raise HTTPException(404,"需求不存在")
        checked_content(row["title"],row["summary"])
        return command("publish",target,data,request,response)

    @router.get("/help-reviews")
    def review_queue(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        pos=cursor(before,"help-reviews")
        rows=query("SELECT * FROM community.help_review_queue(%s,%s,%s)",(session_key(request),pos[0] if pos else None,pos[1] if pos else None),many=True)
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,"help-reviews")

    @router.post("/help-requests/{target}/review")
    def review(target: UUID,data: HelpReview,request: Request,response: Response) -> dict:
        return command("review",target,data,request,response)

    @router.get("/help-requests/{target}/applications")
    def applications(target: UUID,request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        kind="help-applications:"+str(target);pos=cursor(before,kind)
        rows=query(
            "SELECT a.*,h.accepted_cases,h.distinct_requests,r.reputation FROM community.help_applications_page(%s,%s,%s,%s) a "
            "LEFT JOIN LATERAL community.help_pair_history(%s,a.id) h ON true "
            "LEFT JOIN LATERAL community.helper_reputation(%s,a.id) r ON true",
            (session_key(request),str(target),pos[0] if pos else None,pos[1] if pos else None,session_key(request),session_key(request)),
            many=True,
        )
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,kind)

    @router.post("/help-requests/{target}/applications")
    def apply(target: UUID,data: Application,request: Request,response: Response) -> dict:
        return command("apply",target,data,request,response,texts=(data.approach,data.estimate))

    @router.patch("/applications/{target}")
    def update(target: UUID,data: ApplicationUpdate,request: Request,response: Response) -> dict:
        return command("update_application",target,data,request,response,texts=(data.approach,data.estimate))

    @router.post("/applications/{target}/withdraw")
    def withdraw(target: UUID,data: VersionCommand,request: Request,response: Response) -> dict:
        return command("withdraw",target,data,request,response)

    @router.post("/help-requests/{target}/selection")
    def select(target: UUID,data: Selection,request: Request,response: Response) -> dict:
        return command("select",target,data,request,response)

    @router.get("/cases/{target}")
    def case(target: UUID,request: Request,response: Response) -> dict:
        query("SELECT community.help_expire_case(%s) AS changed",(str(target),))
        row=query("SELECT community.help_case_work_view(%s,%s) AS item",(session_key(request),str(target)))
        response.headers["Cache-Control"]="no-store"
        return row

    # ---- 私有协作附件：只有本 case 双方（或 can_read 审核者）可见，交付时引用 --------
    @router.post("/cases/{target}/files",status_code=201)
    def upload_file(target: UUID,data: HelpFileUpload,request: Request,response: Response) -> dict:
        same_origin(request)
        key=session_key(request)
        try:
            name,mime,blob=validate_upload(data.filename,data.content)
        except UploadRejected as exc:
            raise HTTPException(exc.status,exc.message) from None
        row=query("SELECT * FROM community.add_help_file_once(%s,%s,%s,%s,%s,%s,%s)",
                  (key,str(target),name,mime,blob,attachment_member_bytes,attachment_total_bytes))
        outcome=row["outcome"]
        if outcome=="unauthenticated":raise HTTPException(401,"请登录交流区")
        if outcome=="forbidden":raise HTTPException(403,"只有该协作的双方可以添加附件")
        if outcome=="full":raise HTTPException(409,"该协作的附件已达 6 个上限")
        if outcome=="quota":raise HTTPException(507,"附件空间不足，请联系管理员处理")
        if outcome not in {"created","replayed"}:raise HTTPException(503,"暂时无法保存附件")
        response.headers["Cache-Control"]="no-store"
        response.status_code=200 if outcome=="replayed" else 201
        return {"id":str(row["id"]),"scan_state":row["scan_state"],"replayed":outcome=="replayed"}

    @router.get("/cases/{target}/files")
    def list_files(target: UUID,request: Request,response: Response) -> dict:
        key=session_key(request)
        rows=query("SELECT f.*,community.help_file_download_allowed(%s,%s) AS may_download FROM community.help_files_page(%s,%s) f",(key,str(target),key,str(target)),many=True) or []
        response.headers["Cache-Control"]="no-store"
        return {"items":[{"id":str(row["id"]),"filename":row["filename"],"media_type":row["media_type"],
                          "bytes":row["bytes"],"scan_state":row["scan_state"],"can_download":bool(row["may_download"]),
                          "delivery_id":str(row["delivery_id"]) if row["delivery_id"] else None,
                          "uploader_id":str(row["uploader_id"]),"created_at":row["created_at"].isoformat()} for row in rows],
                "release":attachment_release}

    @router.get("/cases/{target}/files/{file_id}")
    def download_file(target: UUID,file_id: UUID,request: Request) -> Response:
        row=query("SELECT * FROM community.help_file_for_download(%s,%s,%s)",
                  (session_key(request),str(target),str(file_id)))
        if not row or row["outcome"]=="missing":raise HTTPException(404,"附件不存在或已删除")
        if row["outcome"]!="ok":raise HTTPException(423,"附件尚未通过安全检查，暂不能下载")
        return Response(bytes(row["payload"]),media_type="application/octet-stream",
                        headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(row["filename"],safe=""),
                                 "Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
                                 "X-Scan-Status":row["scan_state"]})

    @router.post("/cases/{target}/files/{file_id}/remove")
    def remove_file(target: UUID,file_id: UUID,request: Request) -> dict:
        same_origin(request)
        row=query("SELECT * FROM community.remove_help_file_once(%s,%s,%s)",
                  (session_key(request),str(target),str(file_id)))
        outcome=row["outcome"]
        if outcome=="unauthenticated":raise HTTPException(401,"请登录交流区")
        if outcome=="missing":raise HTTPException(404,"附件不存在或不是本人上传")
        if outcome=="locked":raise HTTPException(409,"该附件已被交付引用，不能删除")
        if outcome!="removed":raise HTTPException(503,"暂时无法移除附件")
        return {"removed":True}

    @router.get("/notifications")
    def notifications(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        fingerprint="help-notifications"
        try:pos=decode_cursor(before,fingerprint,bigint=True)
        except ValueError as exc:raise HTTPException(422,"分页参数无效") from exc
        key=session_key(request)
        rows=query("SELECT * FROM community.help_notifications_page(%s,%s,%s)",(key,pos[0] if pos else None,int(pos[1]) if pos else None),many=True)
        unread=query("SELECT community.help_notifications_unread(%s) AS unread",(key,))["unread"]
        for row in rows:row["id"]=str(row["id"])
        response.headers["Cache-Control"]="no-store"
        return {**page_result(rows,20,fingerprint),"unread":unread}

    @router.post("/notifications/{target}/read")
    def read_notification(target: int,data: Command,request: Request,response: Response) -> dict:
        same_origin(request)
        row=query("SELECT community.help_notification_read(%s,%s,%s) AS result",(session_key(request),target,str(data.request_id)))
        response.headers["Cache-Control"]="no-store"
        response.status_code=200
        return row["result"]

    @router.post("/cases/{target}/agreement-acceptances")
    def accept(target: UUID,data: AgreementAcceptance,request: Request,response: Response) -> dict:
        return command("accept",target,data,request,response)

    @router.post("/cases/{target}/decline")
    def decline(target: UUID,data: ReasonCommand,request: Request,response: Response) -> dict:
        return command("decline",target,data,request,response)

    @router.post("/cases/{target}/cancel-selection")
    def cancel(target: UUID,data: ReasonCommand,request: Request,response: Response) -> dict:
        return command("cancel_selection",target,data,request,response)

    @router.post("/help-requests/{target}/close")
    def close(target: UUID,data: ReasonCommand,request: Request,response: Response) -> dict:
        return command("close",target,data,request,response)

    @router.get("/my/participation")
    def participation(request: Request,response: Response,kind: Literal["requests","cases"]="cases",
                      before: str | None=Query(default=None,max_length=256)) -> dict:
        fingerprint="help-my-"+kind;pos=cursor(before,fingerprint)
        function={"requests":"help_my_requests","cases":"help_my_cases"}[kind]
        rows=query("SELECT * FROM community."+function+"(%s,%s,%s)",(session_key(request),pos[0] if pos else None,pos[1] if pos else None),many=True)
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,fingerprint)

    @router.get("/cases/{target}/messages")
    def messages(target: UUID,request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        fingerprint="help-messages:"+str(target);pos=cursor(before,fingerprint)
        rows=query("SELECT * FROM community.help_messages_page(%s,%s,%s,%s)",(session_key(request),str(target),pos[0] if pos else None,pos[1] if pos else None),many=True)
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,fingerprint)

    @router.get("/cases/{target}/deliveries")
    def deliveries(target: UUID,request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        fingerprint="help-deliveries:"+str(target);pos=cursor(before,fingerprint)
        rows=query("SELECT * FROM community.help_deliveries_page(%s,%s,%s,%s)",(session_key(request),str(target),pos[0] if pos else None,pos[1] if pos else None),many=True)
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,fingerprint)

    @router.get("/cases/{target}/events")
    def events(target: UUID,request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        fingerprint="help-events:"+str(target)
        try:pos=decode_cursor(before,fingerprint,bigint=True)
        except ValueError as exc:raise HTTPException(422,"分页参数无效") from exc
        rows=query("SELECT * FROM community.help_work_events(%s,%s,%s,%s)",(session_key(request),str(target),pos[0] if pos else None,int(pos[1]) if pos else None),many=True)
        for row in rows:row["id"]=str(row["id"])
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,fingerprint)

    @router.post("/cases/{target}/messages")
    def send_message(target: UUID,data: Message,request: Request,response: Response) -> dict:
        return command("message",target,data,request,response,texts=(data.body,))

    @router.post("/cases/{target}/deliveries")
    def deliver(target: UUID,data: Delivery,request: Request,response: Response) -> dict:
        return command("deliver",target,data,request,response,texts=(data.body,))

    @router.post("/cases/{target}/revision-requests")
    def revise(target: UUID,data: Revision,request: Request,response: Response) -> dict:
        return command("revise",target,data,request,response)

    @router.post("/cases/{target}/acceptance")
    def acceptance(target: UUID,data: Acceptance,request: Request,response: Response) -> dict:
        return command("accept_delivery",target,data,request,response)

    @router.post("/cases/{target}/disputes")
    def dispute(target: UUID,data: ReasonCommand,request: Request,response: Response) -> dict:
        return command("dispute",target,data,request,response)

    @router.post("/cases/{target}/termination-requests")
    def termination(target: UUID,data: ReasonCommand,request: Request,response: Response) -> dict:
        return command("termination_request",target,data,request,response)

    @router.post("/cases/{target}/termination-confirmations")
    def confirm_termination(target: UUID,data: TerminationResponse,request: Request,response: Response) -> dict:
        return command("termination_confirm",target,data,request,response)

    @router.post("/cases/{target}/termination-rejections")
    def reject_termination(target: UUID,data: TerminationResponse,request: Request,response: Response) -> dict:
        return command("termination_reject",target,data,request,response)

    @router.post("/cases/{target}/termination-withdrawals")
    def withdraw_termination(target: UUID,data: TerminationResponse,request: Request,response: Response) -> dict:
        return command("termination_withdraw",target,data,request,response)

    @router.post("/support/cases/{target}/resolutions")
    def resolve_dispute(target: UUID,data: DisputeResolution,request: Request,response: Response) -> dict:
        return command("resolve",target,data,request,response)

    def support_command(kind,target,data,request,response):
        same_origin(request)
        payload=data.model_dump(mode="json",exclude={"case_id","request_id","expected_version"})
        row=query("SELECT community.help_support_command(%s,%s,%s,%s,%s,%s::jsonb,%s) AS result",
                  (session_key(request),kind,str(target),data.expected_version,str(data.request_id),json.dumps(payload),support_grant_hours))
        response.headers["Cache-Control"]="no-store"
        return row["result"]

    @router.post("/support/access-requests")
    def request_access(data: SupportAccess,request: Request,response: Response) -> dict:
        return support_command("request",data.case_id,data,request,response)

    @router.post("/support/access-requests/{target}/decisions")
    def decide_access(target: UUID,data: SupportDecision,request: Request,response: Response) -> dict:
        return support_command("decide",target,data,request,response)

    def support_queue(kind,request,response,before):
        fingerprint="help-support-"+kind;pos=cursor(before,fingerprint)
        key=session_key(request)
        rows=query("""SELECT q.*,m.support_id,m.support_name,m.support_role,m.support_status,m.case_state
            FROM community.help_support_queue(%s,%s,%s,%s) q
            JOIN LATERAL community.help_support_queue_metadata(%s,%s,q.id) m ON true""",
            (key,kind,pos[0] if pos else None,pos[1] if pos else None,key,kind),many=True)
        response.headers["Cache-Control"]="no-store"
        return page_result(rows,20,fingerprint)

    @router.get("/support/disputes")
    def support_disputes(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        return support_queue("disputes",request,response,before)

    @router.get("/support/access-requests")
    def access_queue(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        return support_queue("requests",request,response,before)

    @router.get("/support/grants")
    def grants(request: Request,response: Response,before: str | None=Query(default=None,max_length=256)) -> dict:
        return support_queue("grants",request,response,before)

    return router
