"""Community HTTP boundary. Supply a transaction context manager yielding a cursor.

Only invitation digests are stored; community cookies never authenticate workspace APIs.
"""
import hashlib
import json
import secrets
from collections.abc import Callable
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from rag_tech_retriever.platform.community_pagination import decode_cursor, page_result
from rag_tech_retriever.platform.community_summary import retain_public_evidence
from rag_tech_retriever.platform.community_uploads import UploadRejected, validate_upload

COOKIE = "__Secure-community_session"
PREFIX = "/api/community"

# A metadata-only version bump does not replace the reviewed body. A revision
# archives that body, so its feedback must not be attached to the new submission.
_AUTHOR_FEEDBACK_JOIN = """
 LEFT JOIN LATERAL (
  SELECT feedback.author_feedback FROM community.reviews feedback
  WHERE feedback.post_id=p.id AND feedback.version<p.version
  AND NOT EXISTS (
   SELECT 1 FROM community.post_revisions previous
   WHERE previous.post_id=p.id AND previous.version>=feedback.version AND previous.version<p.version
  )
  ORDER BY feedback.version DESC LIMIT 1
 ) r ON true
"""


class MemberCommand(BaseModel):
    """社区成员治理命令；expected_version 是目标成员行上的 CAS 版本。"""

    model_config=ConfigDict(extra="forbid")
    request_id: UUID
    expected_version: int = Field(ge=1)
    command: Literal["suspend","restore","set_role","revoke_sessions"]
    reason: str = Field(default="",max_length=500)
    role: Literal["member","moderator"] | None = None


class Invitation(BaseModel):
    token: str = Field(min_length=40, max_length=128)


class InviteMember(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    request_id: UUID
    client_token: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]{43}$")


class Submission(BaseModel):
    request_id: UUID
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=20000)


class Ask(BaseModel):
    preview_only: bool = False
    question: str = Field(min_length=1,max_length=240)
    keywords: list[str] = Field(min_length=1,max_length=5)


class Attachment(BaseModel):
    post_id: UUID
    version: int | None = Field(default=None, ge=1)
    filename: str = Field(min_length=1,max_length=150)
    content: str = Field(min_length=4,max_length=1398104)


class Withdrawal(BaseModel):
    post_id: UUID
    version: int = Field(ge=1)


class AttachmentRemoval(BaseModel):
    post_id: UUID
    file_id: UUID
    version: int = Field(ge=1)


class Revision(BaseModel):
    """A version-bound, retry-safe author correction."""
    post_id: UUID
    version: int = Field(ge=1)
    request_id: UUID
    title: str = Field(min_length=1,max_length=120)
    body: str = Field(min_length=1,max_length=20000)


class Review(BaseModel):
    post_id: UUID
    version: int = Field(ge=1)
    publish: bool
    score: int = Field(ge=0, le=100)
    rationale: str = Field(min_length=1, max_length=2000)
    public_rationale: bool = False
    author_feedback: str = Field(default="",max_length=2000)


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def create_router(transaction: Callable, *, public_origin: str, session_seconds: int, explore_context=None, member_workers=None, answers=None, owner_authorized: Callable | None = None, public_cache=None,
                  attachment_member_bytes: int = 10485760, attachment_total_bytes: int = 536870912,
                  attachment_minimum_bytes: int = 4096, question_policy: Callable | None = None,
                  collaboration_enabled: bool = False,termination_hours: int = 24,support_grant_hours: int = 8,
                  attachment_release: str = "clean", login_mode: str = "account",
                  rate_limit_per_minute: int = 0) -> APIRouter:
    """Build invite, logout and submission routes; commit precedes success response."""
    router = APIRouter(prefix=PREFIX)
    if not 1048576 <= attachment_member_bytes <= attachment_total_bytes <= 2**63-1:
        raise ValueError('attachment quotas must fit positive bigint storage budgets')
    if not 1024 <= attachment_minimum_bytes <= 1048576:
        raise ValueError('attachment record reservation must be1KiB..1MiB')
    if attachment_release not in ("clean", "structural"):
        raise ValueError('attachment release must be clean or structural')

    def same_origin(request: Request) -> None:
        if request.headers.get("origin") != public_origin:
            raise HTTPException(403, "请求来源不匹配")

    def admin_call(sql, args, *, many=False):
        """治理类调用：函数内部已做授权与校验，这里只把错误码翻译成状态码。"""
        try:
            with transaction() as cur:
                cur.execute(sql, args)
                return cur.fetchall() if many else cur.fetchone()
        except Exception as exc:
            code=getattr(exc,"pgcode",None) or getattr(exc.__cause__,"pgcode",None)
            status={"42501":403,"P0002":404,"23505":409,"40001":409,"22023":422,"28000":401}.get(code)
            if status:raise HTTPException(status,"社区管理操作被拒绝，请核对身份、版本与填写。") from exc
            raise

    def session(request: Request) -> bytes:
        token = request.cookies.get(COOKIE, "")
        if len(token) != 43:
            raise HTTPException(401, "请登录交流区")
        key=digest(token)
        with transaction() as cur:
            cur.execute("""SELECT 1 FROM community.sessions s JOIN community.members m ON m.id=s.member_id
                WHERE s.token_digest=%s AND s.expires_at>now() AND m.subject='system:workspace-owner'""",(key,))
            owner=cur.fetchone()
            expected=request.headers.get("X-Community-Member")
            if expected:
                try:expected=str(UUID(expected))
                except ValueError as exc:raise HTTPException(422,"成员绑定格式无效") from exc
                cur.execute("SELECT member_id FROM community.sessions WHERE token_digest=%s AND expires_at>now()",(key,))
                bound=cur.fetchone()
                if not bound:raise HTTPException(401,"交流区会话已失效")
                if str(bound["member_id"])!=expected:
                    raise HTTPException(409,detail={"code":"identity_changed","message":"交流区成员已变化，请重新核对身份。"})
        if owner and (owner_authorized is None or not owner_authorized(request)):
            raise HTTPException(401,"工作台身份已失效，请重新登录工作台")
        return key

    @router.get("/session")
    def profile(request: Request,response: Response) -> dict:
        """Guest browsing is a normal state, not a failed sign-in.

        Mutating endpoints keep requiring a real member session.  Returning a
        small 200 guest profile here avoids noisy 401s for anonymous readers
        while never exposing member data without a valid session.
        """
        response.headers["Cache-Control"]="no-store"
        token=request.cookies.get(COOKIE,"")
        if len(token)!=43:
            return {"authenticated":False,"member":None}
        key=digest(token)
        with transaction() as cur:
            cur.execute("""SELECT m.display_name,m.role,m.id AS member_id,(m.subject='system:workspace-owner') AS workspace_owner,
                CASE WHEN m.role='member' AND m.subject='invited:'||m.id::text THEN m.id END AS recovery_id
                FROM community.members m JOIN community.sessions s ON s.member_id=m.id
                WHERE s.token_digest=%s AND s.expires_at>now()""",(key,))
            member=cur.fetchone()
        if not member:
            return {"authenticated":False,"member":None}
        if member["workspace_owner"] and (owner_authorized is None or not owner_authorized(request)):
            return {"authenticated":False,"member":None}
        return {"authenticated":True,"member":member}

    @router.post("/workspace-session",status_code=201)
    def workspace_session(request: Request,response: Response) -> dict:
        same_origin(request)
        if owner_authorized is None or not owner_authorized(request):
            raise HTTPException(401,"请先登录已启用鉴权的工作台")
        raw=secrets.token_urlsafe(32)
        with transaction() as cur:
            cur.execute("SELECT id FROM community.members WHERE subject='system:workspace-owner' AND role='moderator'")
            member=cur.fetchone()
            if not member:
                raise HTTPException(503,"社区所有者身份尚未配置")
            previous=request.cookies.get(COOKIE,"")
            if len(previous)==43:
                cur.execute("DELETE FROM community.sessions WHERE token_digest=%s",(digest(previous),))
            cur.execute("INSERT INTO community.sessions(token_digest,member_id,expires_at) VALUES(%s,%s,now()+%s*interval '1 second')",
                        (digest(raw),member["id"],session_seconds))
        response.set_cookie(COOKIE,raw,max_age=session_seconds,path=PREFIX,secure=True,httponly=True,samesite="strict")
        response.headers["Cache-Control"]="no-store"
        return {"authenticated":True}
    @router.get("/owner/invitations")
    def pending_invites(request: Request, response: Response, q: str = Query("", max_length=80),
                        after: UUID | None = None) -> dict:
        """List only unexpired managed invitations, never credentials or digests."""
        if owner_authorized is None or not owner_authorized(request):
            raise HTTPException(403, "仅工作台所有者可查看邀请")
        key = session(request)
        with transaction() as cur:
            cur.execute("""SELECT 1 FROM community.sessions s JOIN community.members m ON s.member_id=m.id
                WHERE s.token_digest=%s AND s.expires_at>now() AND m.subject='system:workspace-owner'""", (key,))
            if not cur.fetchone():
                raise HTTPException(403, "请先使用工作台身份")
            anchor = str(after) if after else None
            cur.execute("""SELECT m.id,m.display_name,i.expires_at FROM community.members m
                JOIN community.invitations i ON i.member_id=m.id AND i.expires_at>now()
                WHERE m.subject='invited:'||m.id::text AND strpos(lower(m.display_name),lower(%s))>0
                AND (%s::uuid IS NULL OR m.id>%s::uuid) ORDER BY m.id LIMIT 26""",
                        (q.strip(), anchor, anchor))
            rows = cur.fetchall()
        response.headers["Cache-Control"] = "no-store"
        return {"items": rows[:25], "next": rows[24]["id"] if len(rows)>25 else None}

    @router.post("/owner/invitations", status_code=201)
    def invite_member(data: InviteMember, request: Request, response: Response) -> dict:
        """Issue a one-time member credential; a moderator session alone is insufficient."""
        same_origin(request)
        if owner_authorized is None or not owner_authorized(request):
            raise HTTPException(403, "仅工作台所有者可发放邀请")
        name = data.display_name.strip()
        if not name:
            raise HTTPException(422, "成员名称不能为空")
        key = session(request)
        with transaction() as cur:
            cur.execute("SELECT * FROM community.issue_member_invite_once(%s,%s,%s,%s)",
                        (key, str(data.request_id), name, digest(data.client_token)))
            member = cur.fetchone()
            if not member:
                raise HTTPException(403, "请先以工作台所有者身份进入交流区")
            if member["outcome"] == "conflict":
                raise HTTPException(409, "该请求编号已用于另一位成员，请核对后重新发放")
            if member["outcome"] == "deleted":
                raise HTTPException(409, "原请求对应的账号已删除，不会重复创建")
        response.headers["Cache-Control"] = "no-store"
        active = member["outcome"] in ("created", "replayed")
        if not active:
            response.status_code = 200
        return {"member_id": member["member_id"], "token": data.client_token if active else None,
                "outcome": member["outcome"], "expires_at": member["expires_at"]}

    @router.get("/owner/members/{member_id}")
    def lookup_member(member_id: UUID, request: Request, response: Response) -> dict:
        """Confirm a managed account by its permanent ID, never by display name alone."""
        if owner_authorized is None or not owner_authorized(request):
            raise HTTPException(403,"仅工作台所有者可核对成员")
        key=session(request)
        with transaction() as cur:
            cur.execute("""SELECT target.id,target.display_name,target.created_at FROM community.members target
                WHERE target.id=%s AND target.subject='invited:'||target.id::text AND target.role='member'
                AND EXISTS (SELECT 1 FROM community.sessions s JOIN community.members owner ON owner.id=s.member_id
                WHERE s.token_digest=%s AND s.expires_at>now() AND owner.subject='system:workspace-owner')""",
                        (str(member_id),key))
            row=cur.fetchone()
            if not row:
                raise HTTPException(404,"未找到可核对的成员")
        response.headers["Cache-Control"]="no-store"
        return row

    @router.post("/owner/members/{member_id}/invitation", status_code=201)
    def return_invite(member_id: UUID, request: Request, response: Response) -> dict:
        """Issue a new login for the same ordinary member; never modify their posts or role."""
        same_origin(request)
        if owner_authorized is None or not owner_authorized(request):
            raise HTTPException(403,"仅工作台所有者可补发邀请")
        key=session(request)
        raw=secrets.token_urlsafe(32)
        with transaction() as cur:
            cur.execute("""SELECT community.return_member_invite(%s,%s) AS id FROM community.sessions s
                JOIN community.members m ON m.id=s.member_id WHERE s.token_digest=%s AND s.expires_at>now()
                AND m.subject='system:workspace-owner'""",(str(member_id),digest(raw),key))
            row=cur.fetchone()
            if not row:
                raise HTTPException(403,"请先使用工作台身份")
            if not row["id"]:
                raise HTTPException(404,"未找到可补发邀请的普通成员")
        response.headers["Cache-Control"]="no-store"
        return {"member_id":member_id,"token":raw,"expires_in_hours":24}

    @router.delete("/owner/invitations/{member_id}", status_code=204)
    def revoke_invite(member_id: UUID, request: Request) -> Response:
        """Remove an unconsumed invitation, never an active member or session."""
        same_origin(request)
        if owner_authorized is None or not owner_authorized(request):
            raise HTTPException(403, "仅工作台所有者可撤销邀请")
        key = session(request)
        with transaction() as cur:
            cur.execute("""DELETE FROM community.invitations i USING community.members invited
                WHERE i.member_id=invited.id AND invited.id=%s AND invited.subject='invited:'||invited.id::text
                AND EXISTS (SELECT 1 FROM community.sessions s JOIN community.members m ON m.id=s.member_id
                    WHERE s.token_digest=%s AND s.expires_at>now() AND m.subject='system:workspace-owner')
                RETURNING i.member_id""", (str(member_id), key))
            if not cur.fetchone():
                raise HTTPException(404, "没有可撤销的邀请")
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    @router.get("/admin/members")
    def admin_members(request: Request, response: Response, q: str = Query("", max_length=80),
                      after: UUID | None = None) -> dict:
        """成员治理名单：只在 moderator 会话下可见，不含任何凭据。"""
        key = session(request)
        rows = admin_call("SELECT * FROM community.member_admin_page(%s,%s,%s)",
                          (key, q.strip(), str(after) if after else None), many=True) or []
        response.headers["Cache-Control"] = "no-store"
        return {"items": rows[:25], "next": str(rows[25]["id"]) if len(rows) > 25 else None}

    @router.post("/admin/members/{member_id}/commands")
    def admin_command(member_id: UUID, data: MemberCommand, request: Request, response: Response) -> dict:
        """停用 / 恢复 / 改角色 / 踢下线；每条命令都要版本号与请求编号。"""
        same_origin(request)
        key = session(request)
        payload = {"reason": data.reason}
        if data.role is not None:
            payload["role"] = data.role
        row = admin_call("SELECT community.member_admin_command(%s,%s,%s,%s,%s,%s::jsonb) AS result",
                         (key, data.command, str(member_id), data.expected_version,
                          str(data.request_id), json.dumps(payload)))
        response.headers["Cache-Control"] = "no-store"
        return {"item": row["result"]}

    @router.get("/admin/audit")
    def admin_audit(request: Request, response: Response, target: UUID | None = None,
                    before: str | None = Query(default=None, max_length=20)) -> dict:
        """治理留痕：按时间倒序，可按目标成员过滤。"""
        key = session(request)
        before_id = None
        if before:
            if not before.isdigit():
                raise HTTPException(422, "分页参数无效")
            before_id = int(before)
        rows = admin_call("SELECT * FROM community.member_audit_page(%s,%s,%s)",
                          (key, str(target) if target else None, before_id), many=True) or []
        response.headers["Cache-Control"] = "no-store"
        return {"items": rows[:25], "next": str(rows[25]["id"]) if len(rows) > 25 else None}

    @router.get("/admin/overview")
    def admin_overview(request: Request, response: Response) -> dict:
        """组织总览：成员、邀请、会话、内容与留痕的只读聚合。"""
        key = session(request)
        row = admin_call("SELECT community.admin_overview(%s) AS payload", (key,))
        response.headers["Cache-Control"] = "no-store"
        return row["payload"]

    @router.get("/admin/moderation-queue")
    def admin_moderation_queue(request: Request, response: Response,
                               limit: int = Query(25, ge=1, le=50)) -> dict:
        """待审队列：待审帖子与待定可见性问题，一次返回。"""
        key = session(request)
        row = admin_call("SELECT community.admin_moderation_queue(%s,%s) AS payload", (key, limit))
        response.headers["Cache-Control"] = "no-store"
        return row["payload"]

    @router.get("/admin/sessions")
    def admin_sessions(request: Request, response: Response, include_expired: bool = False,
                       limit: int = Query(50, ge=1, le=100)) -> dict:
        """在线会话：只给成员身份与时间窗，绝不返回会话令牌摘要。"""
        key = session(request)
        row = admin_call("SELECT community.admin_sessions(%s,%s,%s) AS payload",
                         (key, include_expired, limit))
        response.headers["Cache-Control"] = "no-store"
        return row["payload"]

    @router.get("/admin/settings")
    def admin_settings(request: Request, response: Response) -> dict:
        """运行时生效配置的只读投影；来源写清楚，不在页面上摆不可生效的开关。"""
        key = session(request)
        authorized = admin_call(
            "SELECT 1 FROM community.sessions s JOIN community.members m ON m.id=s.member_id "
            "WHERE s.token_digest=%s AND s.expires_at>clock_timestamp() "
            "AND m.status='active' AND m.role='moderator'",
            (key,),
        )
        if not authorized:
            raise HTTPException(403, "仅在职审核员可查看后台设置")

        def megabytes(value: int) -> str:
            return f"{value / 1048576:.1f} MB"

        hours = session_seconds // 3600
        response.headers["Cache-Control"] = "no-store"
        return {
            "readonly": True,
            "note": "以下是服务端当前生效值，改动需要在部署环境变量里调整后重启，页面不提供在线修改。",
            "groups": [
                {"title": "身份与会话", "items": [
                    {"key": "login_mode", "label": "工作台登录方式",
                     "value": "账号密码 + 访问令牌" if login_mode == "account" else "仅访问令牌",
                     "source": "WORKSPACE_REQUIRE_AUTH"},
                    {"key": "session_seconds", "label": "交流区会话有效期",
                     "value": f"{hours} 小时" if session_seconds % 3600 == 0 else f"{session_seconds} 秒",
                     "source": "COMMUNITY_SESSION_SECONDS"},
                    {"key": "public_origin", "label": "交流区公开来源", "value": public_origin,
                     "source": "COMMUNITY_PUBLIC_ORIGIN"},
                    {"key": "rate_limit", "label": "接口限流阈值",
                     "value": f"{rate_limit_per_minute} 次/分钟" if rate_limit_per_minute else "未启用",
                     "source": "WEB_RATE_LIMIT_PER_MINUTE"},
                ]},
                {"title": "内容与审核", "items": [
                    {"key": "post_review", "label": "发帖审核",
                     "value": "投稿后进入待审队列，审核通过才公开", "source": "代码内置策略"},
                    {"key": "question_review", "label": "提问可见性",
                     "value": "待定 → 公开 / 隐藏" if question_policy else "未启用提问模块",
                     "source": "COMMUNITY_QUESTIONS_ENABLED"},
                    {"key": "collaboration", "label": "协作（求助 / 接单）",
                     "value": "已启用" if collaboration_enabled else "未启用",
                     "source": "COMMUNITY_COLLABORATION_ENABLED"},
                    {"key": "termination_hours", "label": "协作自动终止",
                     "value": f"{termination_hours} 小时", "source": "COMMUNITY_TERMINATION_HOURS"},
                    {"key": "support_grant_hours", "label": "支持授权时长",
                     "value": f"{support_grant_hours} 小时", "source": "COMMUNITY_SUPPORT_GRANT_HOURS"},
                ]},
                {"title": "附件与存储", "items": [
                    {"key": "attachment_release", "label": "附件发布模式",
                     "value": "先隔离扫描后发布" if attachment_release == "clean" else "结构校验后发布",
                     "source": "COMMUNITY_ATTACHMENT_RELEASE"},
                    {"key": "attachment_member_bytes", "label": "单成员配额",
                     "value": megabytes(attachment_member_bytes),
                     "source": "COMMUNITY_ATTACHMENT_MEMBER_BYTES"},
                    {"key": "attachment_total_bytes", "label": "全局配额",
                     "value": megabytes(attachment_total_bytes),
                     "source": "COMMUNITY_ATTACHMENT_TOTAL_BYTES"},
                    {"key": "attachment_minimum_bytes", "label": "最小可存附件",
                     "value": f"{attachment_minimum_bytes} B",
                     "source": "COMMUNITY_ATTACHMENT_MINIMUM_BYTES"},
                ]},
            ],
        }

    @router.post("/session", status_code=201)
    def login(data: Invitation, request: Request, response: Response) -> dict:
        same_origin(request)
        raw = secrets.token_urlsafe(32)
        with transaction() as cur:
            # 邀请消费与会话签发放在同一个函数里：停用账号既不能换新会话，
            # 邀请也不会被消耗（留到过期），避免"停用后又拿到有效会话"。
            cur.execute("SELECT * FROM community.member_login(%s,%s,%s)",
                        (digest(data.token), digest(raw), session_seconds))
            row = cur.fetchone()
        if not row or row["outcome"] == "invalid":
            raise HTTPException(401, "邀请无效或已使用")
        if row["outcome"] == "suspended":
            raise HTTPException(403, "该账号已停用，请联系社区管理员")
        response.set_cookie(COOKIE,raw,max_age=session_seconds,path=PREFIX,secure=True,httponly=True,samesite="strict")
        response.headers["Cache-Control"]="no-store"
        return {"authenticated": True}

    @router.delete("/session", status_code=204)
    def logout(request: Request) -> Response:
        same_origin(request)
        key=session(request)
        with transaction() as cur:
            cur.execute("DELETE FROM community.sessions WHERE token_digest=%s",(key,))
        result=Response(status_code=204)
        result.delete_cookie(COOKIE,path=PREFIX,secure=True,httponly=True,samesite="strict")
        return result

    @router.post("/posts", status_code=201)
    def submit(data: Submission, request: Request) -> dict:
        same_origin(request)
        key=session(request)
        if not data.title.strip() or not data.body.strip():
            raise HTTPException(422,"标题和正文不能为空")
        try:
            with transaction() as cur:
                cur.execute("SELECT community.submit_post(%s,%s,%s,%s) AS id",(key,str(data.request_id),data.title.strip(),data.body.strip()))
                post_id=cur.fetchone()["id"]
        except Exception as exc:
            code=getattr(exc,"pgcode",None) or getattr(exc.__cause__,"pgcode",None)
            if code=="P0002":
                raise HTTPException(401,"会话已失效") from exc
            if code=="22023":
                raise HTTPException(409,"请求编号与已有内容冲突") from exc
            raise
        return {"id":str(post_id)}
    @router.post("/attachments",status_code=201)
    def attach(data: Attachment, request: Request) -> dict:
        same_origin(request)
        key=session(request)
        try:
            name,mime,blob=validate_upload(data.filename,data.content)
        except UploadRejected as exc:
            raise HTTPException(exc.status,exc.message) from None
        with transaction() as cur:
            cur.execute("SELECT set_config('shilie.attachment_minimum_bytes',%s,true)", (str(attachment_minimum_bytes),))
            cur.execute('SELECT * FROM community.add_attachment_once(%s,%s,%s,%s,%s,%s,%s,%s)',
                        (key,str(data.post_id),name,mime,blob,data.version,attachment_member_bytes,attachment_total_bytes))
            result=cur.fetchone()
            if result and result['outcome']=='unauthenticated':
                raise HTTPException(401,'请登录交流区')
            if not result or result['outcome']=='forbidden':
                raise HTTPException(403,'仅可为自己待审的投稿添加附件')
            if result['outcome'] in {'conflict','full'}:
                raise HTTPException(409,'投稿版本已变化或附件已满，请刷新后检查')
            if result['outcome']=='quota':
                raise HTTPException(507,'附件空间不足，请联系管理员处理')
            if result['outcome'] not in {'created','replayed'}:
                raise HTTPException(503,'暂时无法保存附件')
        return {'id':str(result['id']),'state':result['state'],'post_version':result['post_version'],'post_state':result['post_state'],
                'replayed':result['outcome']=='replayed'}

    @router.post('/attachments/remove')
    def remove_attachment(data: AttachmentRemoval, request: Request) -> dict:
        same_origin(request)
        key=session(request)
        with transaction() as cur:
            cur.execute('SELECT * FROM community.remove_attachment_once(%s,%s,%s,%s)',
                        (key,str(data.post_id),str(data.file_id),data.version))
            result=cur.fetchone()
            if result and result['outcome']=='unauthenticated':
                raise HTTPException(401,'请登录交流区')
            if not result or result['outcome']=='forbidden':
                raise HTTPException(403,'请先撤回已发布的投稿，且只能移除自己投稿的附件')
            if result['outcome']=='conflict':
                raise HTTPException(409,'投稿版本已变化，请刷新后检查附件')
            if result['outcome'] not in {'removed','missing'}:
                raise HTTPException(503,'暂时无法移除附件')
        return {'removed':result['outcome']=='removed','post_version':result['post_version'],'post_state':result['post_state']}

    @router.get('/attachments/status')
    def attachment_status(post: UUID, request: Request, response: Response) -> dict:
        key=session(request)
        with transaction() as cur:
            cur.execute('SELECT member_id FROM community.sessions WHERE token_digest=%s AND expires_at>now()', (key,))
            actor=cur.fetchone()
            if not actor:
                raise HTTPException(401,'请登录交流区')
            cur.execute('SELECT id,version,state FROM community.posts WHERE id=%s AND author_id=%s', (str(post),actor['member_id']))
            row=cur.fetchone()
            if not row:
                raise HTTPException(404,'找不到自己的投稿')
            cur.execute('SELECT id,filename,bytes,scan_state FROM community.attachments WHERE post_id=%s ORDER BY filename,id', (str(post),))
            files=cur.fetchall()
        response.headers['Cache-Control']='no-store'
        return {'post_version':row['version'],'post_state':row['state'],'items':files}

    @router.get("/mine")
    def mine(request: Request, before: str | None = Query(default=None,max_length=256)) -> dict:
        key=session(request)
        try:
            boundary=decode_cursor(before,"mine")
        except ValueError:
            raise HTTPException(422,"分页位置无效，请从第一批重新读取") from None
        with transaction() as cur:
            cur.execute("SELECT member_id FROM community.sessions WHERE token_digest=%s AND expires_at>now()",(key,))
            actor=cur.fetchone()
            if not actor:
                raise HTTPException(401,"请登录交流区")
            condition=" AND (p.created_at,p.id)<(%s,%s::uuid)" if boundary else ""
            cur.execute("""SELECT p.id,p.title,p.state,p.version,p.created_at,coalesce(r.author_feedback,'') AS author_feedback,
                (SELECT coalesce(json_agg(json_build_object('id',a.id,'filename',a.filename,'scan_state',a.scan_state,'bytes',a.bytes)
                    ORDER BY a.filename,a.id),'[]'::json) FROM community.attachments a WHERE a.post_id=p.id) AS attachment_status
                FROM community.posts p """+_AUTHOR_FEEDBACK_JOIN+"""
                WHERE p.author_id=%s"""+condition+" ORDER BY p.created_at DESC,p.id DESC LIMIT 31",
                (actor["member_id"],*(boundary or ())))
            return page_result(cur.fetchall(),30,"mine")

    @router.get("/draft")
    def read_draft(post: UUID,request: Request) -> dict:
        """Return only the current author's private draft and explicit feedback."""
        key=session(request)
        with transaction() as cur:
            cur.execute("""SELECT p.id,p.title,p.body,p.state,p.version,coalesce(r.author_feedback,'') AS author_feedback FROM community.posts p
                JOIN community.sessions s ON s.member_id=p.author_id
                """+_AUTHOR_FEEDBACK_JOIN+"""
                WHERE p.id=%s AND s.token_digest=%s AND s.expires_at>now()""",(str(post),key))
            row=cur.fetchone()
        if not row:
            raise HTTPException(404,"找不到你的投稿")
        return {"item":row}

    @router.post("/revise")
    def revise(data: Revision,request: Request) -> dict:
        """Archive the prior version and require new approval, under a row lock."""
        same_origin(request)
        key=session(request)
        title,body=data.title.strip(),data.body.strip()
        if not title or not body:
            raise HTTPException(422,"标题和正文不能为空")
        with transaction() as cur:
            cur.execute("""SELECT p.* FROM community.posts p JOIN community.sessions s ON s.member_id=p.author_id
                WHERE p.id=%s AND s.token_digest=%s AND s.expires_at>now() FOR UPDATE OF p""",(str(data.post_id),key))
            row=cur.fetchone()
            if not row:
                raise HTTPException(404,"找不到你的投稿")
            cur.execute("SELECT version FROM community.post_revisions WHERE post_id=%s AND request_id=%s",
                        (str(data.post_id),str(data.request_id)))
            prior=cur.fetchone()
            if prior:
                if prior["version"]==data.version and row["version"]==data.version+1 and row["title"]==title and row["body"]==body:
                    return {"version":row["version"],"state":row["state"],"reused":True}
                raise HTTPException(409,"改稿请求编号已用于其他版本或内容")
            if row["version"]!=data.version or row["state"] not in {"pending","published","rejected"}:
                raise HTTPException(409,"投稿状态或版本已变化，请重新读取")
            cur.execute("SELECT 1 FROM community.attachments WHERE post_id=%s LIMIT 1",(str(data.post_id),))
            if cur.fetchone():
                raise HTTPException(409,"含附件的投稿暂不支持改稿，请撤回后重新投稿")
            cur.execute("""INSERT INTO community.post_revisions(post_id,version,request_id,title,body,state,score,published_at)
                SELECT id,version,%s,title,body,state,score,published_at FROM community.posts WHERE id=%s""",
                        (str(data.request_id),str(data.post_id)))
            cur.execute("""UPDATE community.posts SET title=%s,body=%s,state='pending',score=0,
                published_at=NULL,version=version+1 WHERE id=%s RETURNING version""",(title,body,str(data.post_id)))
            return {"version":cur.fetchone()["version"],"state":"pending","reused":False}

    @router.post("/withdraw")
    def withdraw(data: Withdrawal, request: Request) -> dict:
        """Withdraw the author's inspected version without physically deleting evidence."""
        same_origin(request)
        key=session(request)
        with transaction() as cur:
            cur.execute("""SELECT p.state,p.version FROM community.posts p JOIN community.sessions s
                ON s.member_id=p.author_id WHERE p.id=%s AND s.token_digest=%s
                AND s.expires_at>now() FOR UPDATE OF p""",(str(data.post_id),key))
            row=cur.fetchone()
            if not row:
                raise HTTPException(404,"找不到可撤回的投稿")
            if row["state"]=="withdrawn":
                return {"state":"withdrawn","version":row["version"]}
            if row["version"]!=data.version or row["state"] not in ("pending","published"):
                raise HTTPException(409,"状态已变化，请刷新后重试")
            cur.execute("""UPDATE community.posts SET state='withdrawn',version=version+1
                WHERE id=%s RETURNING version""",(str(data.post_id),))
            return {"state":"withdrawn","version":cur.fetchone()["version"]}

    @router.get("/download")
    def download(file: UUID) -> Response:
        with transaction() as cur:
            cur.execute("SELECT filename,payload FROM community.downloadable WHERE id=%s",(str(file),))
            row=cur.fetchone()
        if not row:
            raise HTTPException(404,"附件不可下载")
        return Response(bytes(row["payload"]),media_type="application/octet-stream",
                        headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(row["filename"],safe=""),
                                 "Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})

    @router.get("/reviews")
    def pending(request: Request, response: Response, after: str | None = Query(default=None,max_length=256)) -> dict:
        """List other authors' pending posts with metadata, never file contents."""
        key=session(request)
        try:
            boundary=decode_cursor(after,"reviews")
        except ValueError:
            raise HTTPException(422,"分页位置无效，请从第一批重新读取") from None
        with transaction() as cur:
            cur.execute("""SELECT m.id,m.role FROM community.members m JOIN community.sessions s
                ON s.member_id=m.id WHERE s.token_digest=%s AND s.expires_at>now()""",(key,))
            member=cur.fetchone()
            if not member:
                raise HTTPException(401,"请登录交流区")
            if member["role"]!="moderator":
                raise HTTPException(403,"需要审核权限")
            condition=" AND (created_at,id)>(%s,%s::uuid)" if boundary else ""
            # Limit posts first; contents and attachment inventory must describe
            # the same snapshot/version, with no per-row application queries.
            cur.execute("""SELECT p.id,p.title,p.body,p.version,p.created_at,
                (SELECT coalesce(json_agg(json_build_object('id',a.id,'filename',a.filename,
                    'bytes',a.bytes,'scan_state',a.scan_state) ORDER BY a.filename,a.id),'[]'::json)
                 FROM community.attachments a WHERE a.post_id=p.id) AS attachment_status
                FROM (SELECT id,title,body,version,created_at FROM community.posts
                    WHERE state='pending' AND author_id<>%s"""+condition+"""
                    ORDER BY created_at,id LIMIT 21) p
                ORDER BY p.created_at,p.id""",
                (member["id"],*(boundary or ())))
            response.headers["Cache-Control"]="no-store"
            return page_result(cur.fetchall(),20,"reviews")

    @router.post("/reviews")
    def review(data: Review, request: Request) -> dict:
        """Decide once against the inspected version; reviewers cannot grade themselves."""
        same_origin(request)
        key = session(request)
        if not data.publish and not data.author_feedback.strip():
            raise HTTPException(422,"退回时请填写给投稿人的修改建议")
        if not data.rationale.strip() or (data.publish and data.score < 60):
            raise HTTPException(422, "公开需要至少 60 分并记录依据")
        with transaction() as cur:
            cur.execute("""SELECT m.id,m.role FROM community.members m
                JOIN community.sessions s ON m.id=s.member_id
                WHERE s.token_digest=%s AND s.expires_at>now() FOR SHARE OF m,s""",(key,))
            reviewer=cur.fetchone()
            if not reviewer:
                raise HTTPException(401,"会话已失效")
            if reviewer["role"]!="moderator":
                raise HTTPException(403,"需要审核权限")
            cur.execute("SELECT author_id,state,version FROM community.posts WHERE id=%s FOR UPDATE",(str(data.post_id),))
            post=cur.fetchone()
            if not post:
                raise HTTPException(404,"投稿不存在")
            if post["author_id"]==reviewer["id"]:
                raise HTTPException(403,"不能审核自己的投稿")
            if post["state"]!="pending" or post["version"]!=data.version:
                raise HTTPException(409,"投稿状态已变更，请刷新")
            cur.execute("""INSERT INTO community.reviews(post_id,reviewer_id,version,score,rationale,rationale_public,author_feedback)
                VALUES(%s,%s,%s,%s,%s,%s,%s)""",(str(data.post_id),reviewer["id"],data.version,data.score,data.rationale.strip(),data.public_rationale,data.author_feedback.strip()))
            state="published" if data.publish else "rejected"
            cur.execute("""UPDATE community.posts SET state=%s,score=%s,version=version+1,
                published_at=CASE WHEN %s THEN now() ELSE NULL END WHERE id=%s""",
                (state,data.score,data.publish,str(data.post_id)))
        return {"state":state,"version":data.version+1}

    @router.post("/ask")
    def ask(data: Ask, request: Request) -> dict:
        same_origin(request)
        key=session(request)
        terms=list(dict.fromkeys(t.strip().lower() for t in data.keywords))
        if not data.question.strip() or not all(1<=len(t)<=40 for t in terms):
            raise HTTPException(422,"请提供问题和一至五个简短关键词")
        with transaction() as cur:
            cur.execute("SELECT 1 FROM community.sessions WHERE token_digest=%s AND expires_at>now()",(key,))
            if not cur.fetchone():
                raise HTTPException(401,"请登录交流区")
            cur.execute("""SELECT p.id,p.title,p.body,p.version FROM community.public_topics p
                CROSS JOIN LATERAL (SELECT count(*) AS n FROM unnest(%s::text[]) t
                WHERE strpos(lower(p.title || ' ' || p.body),t)>0) matched
                WHERE matched.n>0 ORDER BY matched.n DESC,p.score DESC,p.published_at DESC,p.id LIMIT 8""",(terms,))
            rows=cur.fetchall()
            if not rows:
                cur.execute("SELECT EXISTS(SELECT 1 FROM community.public_topics) AS available")
                if not cur.fetchone()["available"]:
                    # Public availability only; never count/read pending or
                    # private drafts, and no model is useful without sources.
                    return {"mode":"no_evidence","reason_code":"empty_corpus",
                            "reason":"公开技巧库暂时为空。投稿审核通过后才会进入检索。",
                            "evidence":[]}
        if answers is None:
            raise HTTPException(503,"社区 AI 尚未启用")
        result=(answers.preview(data.question,rows,tuple(terms)) if data.preview_only else
                answers.answer(data.question,rows,tuple(terms)))
        if result["evidence"]:
            with transaction() as cur:
                cur.execute("SELECT id,version FROM community.public_topics WHERE id=ANY(%s::uuid[])",([x["post_id"] for x in result["evidence"]],))
                live={(str(x["id"]),x["version"]) for x in cur.fetchall()}
            result=retain_public_evidence(result, live)
        elif result["mode"]=="no_evidence" and not result.get("reason_code"):
            result={**result,"reason_code":"no_passages" if rows else "no_matches",
                    "reason":"匹配的帖子没有可引用的正文。" if rows else "没有找到匹配关键词的公开帖子。"}
        return result

    def public_response(cur,request,key,loader):
        if public_cache is None:
            return loader()
        cur.execute("SELECT token FROM community.public_epoch WHERE id=true")
        epoch=str(cur.fetchone()["token"])
        value=public_cache.get(epoch,key)
        if value is None:
            value=public_cache.put(epoch,key,loader())
        return public_cache.response(value,request.headers.get("accept-encoding",""))

    @router.get("/search",response_model=None)
    def search(request: Request,q: str = Query(min_length=1, max_length=120)) -> Response | dict:
        """Only public search can reuse encoded output; DB token guards every hit."""
        term=q.strip()
        if not term:
            raise HTTPException(422,"请输入关键词")
        with transaction() as cur:
            def load():
                cur.execute("SELECT * FROM community.search_public(%s)",(term,))
                return {"items":cur.fetchall(),"mode":"keyword"}
            return public_response(cur,request,("search",term),load)

    @router.get("/topics",response_model=None)
    def topics(request: Request,before: UUID | None = None, topic: UUID | None = None, expected_version: int | None = Query(default=None,ge=1)) -> Response | dict:
        """Stable feed; optional citation version must match the public revision."""
        if expected_version is not None and topic is None:
            raise HTTPException(422,"引用版本需要同时指定帖子")
        with transaction() as cur:
            if topic is not None:
                cur.execute("SELECT id,title,body,score,version,published_at FROM community.public_topics WHERE id=%s",(str(topic),))
                row=cur.fetchone()
                if not row:
                    raise HTTPException(404,"找不到已公开的帖子")
                if expected_version is not None and row["version"]!=expected_version:
                    raise HTTPException(409,"这条引用对应的版本已变化，请重新检索，不要把新版当作原引用")
                cur.execute("""SELECT id,filename,media_type,bytes FROM community.public_files
                    WHERE post_id=%s ORDER BY filename,id LIMIT 3""",(str(topic),))
                files=cur.fetchall()
                cur.execute("SELECT score,rationale,reviewed_at FROM community.public_review_evidence WHERE post_id=%s",(str(topic),))
                return {"item":{**row,"files":files,"review":cur.fetchone()}}
            def load():
                sql = "SELECT id,title,score,published_at FROM community.public_topics "
                args = ()
                if before is not None:
                    sql += "WHERE (published_at,id)<(SELECT published_at,id FROM community.public_topics WHERE id=%s) "
                    args = (str(before),)
                cur.execute(sql+"ORDER BY published_at DESC,id DESC LIMIT 31",args)
                rows=cur.fetchall()
                return {"items":rows[:30],"next":str(rows[29]["id"]) if len(rows)>30 else None}
            return public_response(cur,request,("feed",str(before) if before else ""),load)

    if question_policy is not None:
        from rag_tech_retriever.api.routes.community_policy_admin import (
            create_router as policy_admin_router,
        )
        from rag_tech_retriever.platform.community_policy_manager import PolicyManager

        policy_manager = PolicyManager(transaction, question_policy)
        router.include_router(policy_admin_router(policy_manager, session_key=session,
                                                  same_origin=same_origin, database=admin_call))
        from rag_tech_retriever.api.routes.community_questions import (
            create_router as questions_router,
        )
        router.include_router(questions_router(transaction,same_origin=same_origin,session_key=session,
                                              policy=policy_manager.current,cookie_name=COOKIE,collaboration_enabled=collaboration_enabled,
                                              termination_hours=termination_hours,support_grant_hours=support_grant_hours,
                                              attachment_release=attachment_release,attachment_member_bytes=attachment_member_bytes,
                                              attachment_total_bytes=attachment_total_bytes))
    @router.get("/collaboration-status")
    def collaboration_status(response: Response) -> dict:
        response.headers["Cache-Control"]="no-store"
        return {"enabled":question_policy is not None and collaboration_enabled}
    @router.get("/questions-status")
    def questions_status(response: Response) -> dict:
        response.headers["Cache-Control"]="no-store"
        return {"enabled":question_policy is not None}

    if explore_context is not None:
        from .cocreate import create_router as build_explore
        from .personal_space import register_space
        access = register_space(router, session, same_origin, admin_call, explore_context.config)
        from .member_items import process_queue, register_items
        register_items(router, session, same_origin, admin_call, explore_context.config)
        handlers = []
        build_explore(explore_context, member_router=router, access=access, handlers=handlers)
        if member_workers is not None:
            interval = max(1, int(explore_context.config.env("MEMBER_QUEUE_SECONDS", "3")))
            member_workers.append(lambda: process_queue(transaction, handlers[0], interval))
    return router









