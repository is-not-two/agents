"""PostgreSQL 工作台：知识、规划、版本恢复、查询与阶段记录。"""

from __future__ import annotations

import asyncio
import mimetypes
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from rag_tech_retriever.agent.capability_runtime import AgentRuntime
from rag_tech_retriever.agent.collaboration import CollaborationService
from rag_tech_retriever.api.auth import SESSION_COOKIE, Authenticator, LoginThrottle, issue_session
from rag_tech_retriever.api.dependencies import WorkspaceContext
from rag_tech_retriever.api.request_guard import body_within_limit
from rag_tech_retriever.api.routes import admin as admin_routes
from rag_tech_retriever.api.routes import automation, history, knowledge, planning
from rag_tech_retriever.api.routes import bookmarks as bookmark_routes
from rag_tech_retriever.api.routes import capabilities as capability_routes
from rag_tech_retriever.api.routes import chat as chat_routes
from rag_tech_retriever.api.routes import cocreate as cocreate_routes
from rag_tech_retriever.api.routes import collaboration as collaboration_routes
from rag_tech_retriever.api.routes import draft_projects as draft_project_routes
from rag_tech_retriever.api.routes import evaluation as evaluation_routes
from rag_tech_retriever.api.routes import exports as export_routes
from rag_tech_retriever.api.routes import focus_trial as focus_trial_routes
from rag_tech_retriever.api.routes import interview_prep as interview_prep_routes
from rag_tech_retriever.api.routes import job_insights as job_insight_routes
from rag_tech_retriever.api.routes import jobs as job_routes
from rag_tech_retriever.api.routes import learning as learning_routes
from rag_tech_retriever.api.routes import lessons as lesson_routes
from rag_tech_retriever.api.routes import mcp as mcp_routes
from rag_tech_retriever.api.routes import model_connection as connection_routes
from rag_tech_retriever.api.routes import notifications as notification_routes
from rag_tech_retriever.api.routes import operations as operations_routes
from rag_tech_retriever.api.routes import private as private_routes
from rag_tech_retriever.api.routes import prompts as prompt_routes
from rag_tech_retriever.api.routes import queue as queue_routes
from rag_tech_retriever.api.routes import resume_optimizer as resume_optimizer_routes
from rag_tech_retriever.api.routes import search as search_routes
from rag_tech_retriever.api.routes import self_traits as self_trait_routes
from rag_tech_retriever.api.routes import stages as stage_routes
from rag_tech_retriever.api.routes.community_help import public_help_endpoint
from rag_tech_retriever.api.routes.community_questions import public_question_endpoint
from rag_tech_retriever.common.account_auth import is_configured, verify_login
from rag_tech_retriever.common.config_loader import PROJECT_ROOT, ConfigLoader
from rag_tech_retriever.common.middleware.compression import NegotiatedGZipMiddleware
from rag_tech_retriever.common.middleware.exception import (
    AppError,
    ErrorCode,
    error_payload,
)
from rag_tech_retriever.common.middleware.logger import get_logger, log_event
from rag_tech_retriever.common.middleware.rate_limiter import RateLimitMiddleware
from rag_tech_retriever.common.middleware.request_ledger import RequestLedgerMiddleware
from rag_tech_retriever.common.middleware.tracer import (
    TracerMiddleware,
    current_request_id,
    new_request_id,
)
from rag_tech_retriever.common.schema_policy import resolve_schema_mode
from rag_tech_retriever.common.stage_journal import StageJournal
from rag_tech_retriever.platform.agent_capabilities import CapabilityService
from rag_tech_retriever.platform.focus_trial import FocusTrialStore
from rag_tech_retriever.platform.mcp_client import ToolError
from rag_tech_retriever.platform.mcp_policy import business_enabled, validate_mcp_config
from rag_tech_retriever.platform.model_connection import ModelConnection
from rag_tech_retriever.platform.operations import configuration_report
from rag_tech_retriever.platform.record_store import (
    RecordMissing,
    RecordStore,
    StorageError,
    VersionConflict,
)
from rag_tech_retriever.platform.request_ledger import RequestLedger
from rag_tech_retriever.platform.search_service import SearchService

# WebP 在部分系统的 mimetypes 库里没有登记，静态资源会以 application/octet-stream
# 返回，浏览器可能下载而不是渲染；显式登记，保证图片按 image/webp 提供。
mimetypes.add_type("image/webp", ".webp")


def close_store(store: object) -> None:
    """释放注入的存储；测试替身可能没有 close，不能因此让应用退出失败。"""
    close = getattr(store, "close", None)
    if callable(close):
        close()


def create_app(
    store: RecordStore | None = None, root: Path = PROJECT_ROOT, token: str | None = None
) -> FastAPI:
    """创建应用；测试可以注入隔离表、目录和令牌。"""
    settings = ConfigLoader.load_default()
    config = ConfigLoader(settings.settings_path.parent / "web.yaml")
    store = store or RecordStore(
        str(config.get("web.table_prefix", "workspace")),
        config=config,
        pool_size=int(config.get("web.db_pool_size", 0)),
        pool_wait_seconds=float(config.get("web.db_pool_wait_seconds", 5)),
        pool_min_size=int(config.get("web.db_pool_min_size", 1)),
    )
    secret = str(settings.env("WORKSPACE_ACCESS_TOKEN", "")) if token is None else token
    mcp_secret = str(settings.env("WORKSPACE_MCP_TOKEN", ""))
    # 账号密码登录（可选）：仅当账号与密码哈希都配置时启用；未配置则登录页回退令牌方式。
    account_user = str(settings.env("WORKSPACE_USER", "") or "")
    account_hash = str(settings.env("WORKSPACE_PASSWORD_HASH", "") or "")
    account_enabled = is_configured(account_user, account_hash)
    if mcp_secret and (len(mcp_secret) < 32 or mcp_secret != mcp_secret.strip() or secrets.compare_digest(mcp_secret, secret)):
        raise RuntimeError("MCP独立令牌须至少32位、无首尾空白且不同于工作台令牌")
    mcp_config = mcp_routes._load_mcp_config()
    validate_mcp_config(mcp_config)
    if business_enabled(mcp_config) and not mcp_secret:
        raise RuntimeError("启用业务MCP查询必须配置独立WORKSPACE_MCP_TOKEN")
    if str(settings.env("WORKSPACE_REQUIRE_AUTH", "false")).lower() == "true" and not secret:
        raise RuntimeError("请设置 WORKSPACE_ACCESS_TOKEN")
    profile = str(settings.env("WORKSPACE_PROFILE", config.get("operations.profile", "local")))
    if profile not in {"local", "production"}:
        raise RuntimeError("WORKSPACE_PROFILE 必须为 local 或 production")
    schema_mode = resolve_schema_mode(profile, str(settings.env("WORKSPACE_SCHEMA_MODE", "")))
    if profile == "production":
        report = configuration_report(settings.settings_path.parent.parent, profile, settings.env)
        if not report["passed"]:
            raise RuntimeError("生产配置预检失败；请运行 release_gate.py 检查脱敏报告")
    journal = StageJournal(root, root / str(config.get("web.stages_dir", "output/stages")))
    exports = root / str(config.get("web.export_dir", "data/local/exports"))
    search = SearchService(
        store,
        int(config.get("web.search_limit", 10)),
        int(config.get("llm.timeout_seconds", 25)),
        int(config.get("llm.max_tokens", 800)),
        ModelConnection(
            root / str(config.get("llm.connection_file", "data/local/llm-connection.json")),
            int(config.get("llm.test_timeout_seconds", 12)),
        ),
        corpus_root=root if (root / "config/corpora.yaml").exists() else None,
    )

    # 挂载的子应用（MCP）需要其自身 lifespan 初始化会话管理器；
    # FastAPI 挂载不会代跑子应用 lifespan，故在父 lifespan 中手动接力。
    member_workers = []
    mounted_lifespans: list = []
    # 请求台账：热路径只入内存队列，后台批量落库；表不存在时降级为不可用，不影响业务。
    ledger = RequestLedger(
        store.transaction,
        retention_days=int(config.env("REQUEST_LEDGER_RETENTION_DAYS", "7")),
        alert_5xx=int(config.env("REQUEST_LEDGER_ALERT_5XX", "3")),
        alert_error_rate=float(config.env("REQUEST_LEDGER_ALERT_ERROR_RATE", "50")),
        alert_slow_ms=int(config.env("REQUEST_LEDGER_ALERT_SLOW_MS", "2000")),
        sample_mode=config.env("REQUEST_LEDGER_SAMPLE", "all"),
    )
    application_ledger = ledger

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        ledger_task = asyncio.create_task(ledger.flush_loop())
        try:
            if schema_mode == "verify":
                store.verify_schema(require_runtime_role=profile == "production")
            else:
                store.ensure_schema()
            if not mounted_lifespans:
                yield
                return
            import contextlib

            async with contextlib.AsyncExitStack() as stack:
                for sub_app in mounted_lifespans:
                    await stack.enter_async_context(sub_app.router.lifespan_context(sub_app))
                workers = [asyncio.create_task(start()) for start in member_workers]
                try:
                    yield
                finally:
                    for worker in workers:
                        worker.cancel()
                    await asyncio.gather(*workers, return_exceptions=True)
        finally:
            ledger_task.cancel()
            try:
                await ledger_task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - 台账循环异常不能影响关闭
                get_logger("request_ledger").warning("ledger loop exit error")
            # 释放连接池；注入的测试替身可能没有 close（探针/桩），不能因此让退出失败。
            close_store(store)

    application = FastAPI(title="时列 · 个人工作台", lifespan=lifespan)
    # 中间件：add 顺序越晚越靠外层——限流在内，追踪最外（访问日志覆盖限流响应）。
    # 限流阈值：WEB_RATE_LIMIT_PER_MINUTE 环境变量 > web.yaml；<=0 关闭（回归/压测场景）。
    rate_limit_env = settings.env("WEB_RATE_LIMIT_PER_MINUTE", "")
    rate_limit = (
        int(rate_limit_env)
        if rate_limit_env.strip().lstrip("-").isdigit()
        else int(config.get("web.rate_limit_per_minute", 120))
    )
    from random import randrange

    from rag_tech_retriever.platform.community_read_identity import public_read_member
    identity_sample_every = int(config.env("COMMUNITY_IDENTITY_SAMPLE_EVERY", "0"))
    def resolve_read_member(token: str) -> str | None:
        observe = None
        if identity_sample_every > 0 and randrange(identity_sample_every) == 0:
            def observe(fields):
                log_event(get_logger("community_identity"), "identity_timing",
                          request_id=current_request_id(), **fields)
        return public_read_member(store.transaction, token, observe=observe)

    application.add_middleware(
        RateLimitMiddleware,
        read_member=resolve_read_member,
        read_timing_sample_every=identity_sample_every,
        read_lookup_limit=int(config.env("COMMUNITY_READ_LOOKUPS_PER_IP_MINUTE", "0")) if config.env("COMMUNITY_PUBLIC_ORIGIN", "") else 0,
        limit=rate_limit,
        window_seconds=60,
        max_clients=int(settings.env(
            "WEB_RATE_LIMIT_MAX_CLIENTS", str(config.get("web.rate_limit_max_clients", 4096)),
        )),
        max_events=int(settings.env(
            "WEB_RATE_LIMIT_MAX_EVENTS", str(config.get("web.rate_limit_max_events", 131072)),
        )),
    )
    application.add_middleware(TracerMiddleware)
    # 静态资源与 JSON 响应压缩：app.css 约 177KB，自托管服务器上不压缩会明显拖慢首屏。
    # Starlette 默认跳过 text/event-stream（MCP/SSE 不受影响）。
    application.add_middleware(NegotiatedGZipMiddleware, minimum_size=1024)
    application.state.store = store
    application.state.journal = journal
    application.state.search = search
    application.state.request_ledger = application_ledger

    auth = Authenticator(secret, mcp_secret)
    login_throttle = LoginThrottle(
        max_failures=int(config.get("web.login_max_failures", 10)),
        window_seconds=float(config.get("web.login_window_seconds", 300)),
    )

    def guard_error(request: Request, detail: str, code: str, status: int) -> JSONResponse:
        """protect 早退响应：统一错误信封并回传请求 ID（与访问日志可关联）。"""
        request_id = rid(request)
        return JSONResponse(
            error_payload(detail, code, request_id),
            status_code=status,
            headers={"X-Request-ID": request_id},
        )

    @application.middleware("http")
    async def protect(request: Request, call_next):
        mcp_bearer = auth.is_mcp_token(request)
        mcp_path = request.url.path == "/mcp" or request.url.path.startswith("/mcp/")
        if mcp_bearer and request.url.path.startswith("/api/"):
            return guard_error(request, "MCP令牌只允许只读协议入口", ErrorCode.UNAUTHORIZED, 401)
        mcp_authorized = False
        if mcp_path and mcp_secret:
            mcp_authorized = mcp_bearer or bool(secret and auth.authenticated(request))
        if (
            request.url.path.startswith(("/api/", "/mcp"))
            and request.url.path != "/api/session"
            and not request.url.path.startswith("/api/focus/")
            and not (community_origin and (
                (request.method, request.url.path) in community_endpoints
                # 成员治理是社区会话域的动作（函数内部要求 moderator），不走工作台鉴权；
                # 动态路径无法穷举，因此按前缀放行，授权仍由数据库函数把关。
                or request.url.path.startswith("/api/community/admin/")
                or (community_questions_enabled and public_question_endpoint(request.method,request.url.path))
                or (community_collaboration_enabled and public_help_endpoint(request.method,request.url.path))
            ))
            and not (mcp_authorized if mcp_path and mcp_secret else auth.authenticated(request))
        ):
            return guard_error(request, "请先登录", ErrorCode.UNAUTHORIZED, 401)
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host"):
                return guard_error(request, "拒绝跨站写入", ErrorCode.FORBIDDEN, 403)
            limit_key = (
                "web.max_import_bytes"
                if request.url.path in {"/api/import", "/api/import/preview", "/api/knowledge/import/markdown",
                                        "/api/jobs/resumes/upload"}
                else "web.max_body_bytes"
            )
            limit = int(config.get(limit_key, 2097152))
            if not await body_within_limit(request, limit):
                # 按块计数：已知或未知长度超限都不把整包读进内存。
                return guard_error(request, "提交内容超过大小限制", ErrorCode.PAYLOAD_TOO_LARGE, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.middleware("http")
    async def mcp_path_alias(request: Request, call_next):
        """MCP 客户端通常按挂载点 /mcp 连接；Starlette 对尾斜杠会 307，部分客户端不跟随。

        在路由前把 /mcp 归一化为 /mcp/，使两种写法等价、不产生重定向。
        """
        if request.url.path == "/mcp":
            request.scope["path"] = "/mcp/"
            request.scope["raw_path"] = b"/mcp/"
        return await call_next(request)

    # 台账必须最后注册（最外层）：限流 429、鉴权 401 与压缩响应都要入账；
    # request_id 由它先生成，内层 Tracer 复用，保证响应头与台账一致。
    application.add_middleware(RequestLedgerMiddleware, ledger=ledger)

    error_log = get_logger("unhandled")
    # Starlette 内置 404/405 的英文默认文案，替换为面向用户的说法（自定义 detail 不受影响）
    default_http_detail = {"Not Found": "接口不存在", "Method Not Allowed": "该接口不支持此方法"}
    http_error_codes = {
        400: ErrorCode.VALIDATION,
        401: ErrorCode.UNAUTHORIZED,
        403: ErrorCode.FORBIDDEN,
        404: ErrorCode.NOT_FOUND,
        405: ErrorCode.METHOD_NOT_ALLOWED,
        409: ErrorCode.VERSION_CONFLICT,
        413: ErrorCode.PAYLOAD_TOO_LARGE,
        422: ErrorCode.VALIDATION,
        429: ErrorCode.RATE_LIMITED,
        503: ErrorCode.STORAGE,
    }

    def rid(request: Request) -> str:
        """错误信封的 request_id：优先取追踪器挂在 request.state 的值（与访问日志一致）。"""
        return getattr(request.state, "request_id", "") or current_request_id() or new_request_id()

    def error_response(request: Request, payload: dict, status: int, headers: dict | None = None) -> JSONResponse:
        """统一错误信封响应：回传 X-Request-ID，并让台账从响应头取业务码。"""
        response_headers = {"X-Request-ID": payload["request_id"]}
        if payload.get("code"):
            response_headers["X-Error-Code"] = str(payload["code"])[:64]
        if headers:
            response_headers.update(headers)
        return JSONResponse(payload, status_code=status, headers=response_headers)

    @application.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        """业务异常：code 与 HTTP 状态来自异常类本身（DomainError/JournalError 同属此类）。"""
        return error_response(request, exc.payload(rid(request)), exc.http_status)

    @application.exception_handler(StorageError)
    async def storage_error(request: Request, exc: StorageError):
        code, status = (
            (ErrorCode.NOT_FOUND, 404)
            if isinstance(exc, RecordMissing)
            else (ErrorCode.VERSION_CONFLICT, 409)
            if isinstance(exc, VersionConflict)
            else (ErrorCode.STORAGE, 503)
        )
        return error_response(request, error_payload(str(exc), code, rid(request)), status)

    @application.exception_handler(ToolError)
    async def tool_error(request: Request, exc: ToolError):
        return error_response(request, error_payload(str(exc), ErrorCode.TOOL, rid(request)), 503)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # 统一脱敏：只回显字段位置与规则说明，绝不回显提交内容（input/ctx/url 全部剥离）。
        # 替代历史按 URL 前缀特例化脱敏：新端点无需记得登记即不泄漏。
        fields = [
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": str(error.get("msg", "")),
                "type": str(error.get("type", "")),
            }
            for error in exc.errors()
        ]
        payload = error_payload("提交内容不符合要求，请检查输入", ErrorCode.VALIDATION, rid(request))
        payload["fields"] = fields
        return error_response(request, payload, 400)

    # 注册 Starlette 基类：路由层抛出的 405/404（以及 FastAPI HTTPException 子类）
    # 都走统一信封；否则它们由 Starlette 默认处理，返回无 code / 无 request_id 的裸 detail。
    @application.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        # 路由可用 detail={"code":..,"message":..} 声明业务码；信封必须原样透传，
        # 否则前端只能拿到通用 VALIDATION_ERROR，无法区分内容拦截/身份变化等分支。
        code = http_error_codes.get(exc.status_code, ErrorCode.INTERNAL)
        detail = "请求无法完成"
        raw = exc.detail
        if isinstance(raw, dict):
            declared = raw.get("code")
            if isinstance(declared, str) and declared:
                code = declared
            for key in ("message", "detail", "reason"):
                value = raw.get(key)
                if isinstance(value, str) and value:
                    detail = value
                    break
        elif isinstance(raw, str) and raw:
            detail = default_http_detail.get(raw, raw)
        return error_response(
            request,
            error_payload(detail, code, rid(request)),
            exc.status_code,
            getattr(exc, "headers", None),
        )

    @application.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        request_id = rid(request)
        log_event(
            error_log,
            "unhandled_error",
            request_id=request_id,
            path=request.url.path,
            error=f"{type(exc).__name__}: {exc}",
        )
        return error_response(
            request,
            error_payload("服务器内部错误，请稍后重试", ErrorCode.INTERNAL, request_id),
            500,
        )

    @application.get("/api/session")
    def session_status(request: Request) -> dict:
        return {
            "required": bool(secret),
            "authenticated": auth.authenticated(request),
            "account_login": account_enabled,
        }

    @application.post("/api/session")
    def login(payload: dict, request: Request):
        """登录：账号密码（可记住 30 天）或访问令牌，签发同一 HMAC 会话 cookie。

        账号路径与令牌路径互不回退：账号密码错即 401，避免把枚举压力放到令牌上。
        同一客户端地址连续失败达到上限会短暂进入 429，成功登录立即清零。
        """
        client = request.client.host if request.client else "unknown"
        wait = login_throttle.blocked(client)
        if wait:
            raise HTTPException(
                429, f"登录失败次数过多，请 {wait} 秒后再试",
                headers={"Retry-After": str(wait)},
            )

        def deny(message: str) -> None:
            login_throttle.fail(client)
            raise HTTPException(401, message)

        remember = bool(payload.get("remember"))
        if "username" in payload or "password" in payload:
            if not account_enabled:
                deny("账号登录未配置，请改用访问令牌")
            username, password = payload.get("username", ""), payload.get("password", "")
            if not isinstance(username, str) or not isinstance(password, str):
                deny("账号或密码不正确")
            if not verify_login(username, password, account_user, account_hash):
                deny("账号或密码不正确")
        else:
            supplied = payload.get("token", "")
            if not isinstance(supplied, str) or (
                secret and not secrets.compare_digest(supplied, secret)
            ):
                deny("访问令牌不正确")
        login_throttle.reset(client)
        response = JSONResponse({"authenticated": True})
        if remember:
            lifetime = int(config.get("web.remember_days", 30)) * 86400
        else:
            lifetime = int(config.get("web.session_hours", 12)) * 3600
        response.set_cookie(
            SESSION_COOKIE,
            issue_session(secret, lifetime),
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            max_age=lifetime,
        )
        return response

    @application.delete("/api/session")
    def logout():
        response = JSONResponse({"authenticated": False})
        response.delete_cookie(SESSION_COOKIE)
        return response

    @application.get("/api/status")
    def status() -> dict:
        plans_total = store.count("plan")
        nodes = store.plan_stats()
        try:
            llm_configured = search.connection.public(search.connection.load())["configured"]
        except StorageError:
            llm_configured = False
        return {
            "storage": "PostgreSQL",
            "knowledge_count": store.count("knowledge"),
            "plan_count": plans_total,
            "node_count": nodes["node_count"],
            "done_count": nodes["done_count"],
            "lessons_count": store.count("lesson"),
            "stages_count": len(journal.list()),
            "export_directory": str(exports),
            "auth_enabled": bool(secret),
            "llm_configured": llm_configured,
        }

    @application.get("/health")
    def health() -> dict:
        with store.transaction() as cursor:
            cursor.execute("SELECT 1")
        return {"status": "ok", "storage": "PostgreSQL", "pid": os.getpid()}

    context = WorkspaceContext(store, journal, search, exports, settings, config)
    context.capabilities = CapabilityService(root, store, search, settings.env)
    context.runtime = AgentRuntime(store, search.connection, context.capabilities)
    context.collaboration = CollaborationService(root, store, search.connection, context.capabilities)
    application.include_router(operations_routes.create_router(context))
    community_origin = config.env("COMMUNITY_PUBLIC_ORIGIN", "")
    community_questions_enabled = config.env("COMMUNITY_QUESTIONS_ENABLED","0")=="1"
    community_collaboration_enabled = community_questions_enabled and config.env("COMMUNITY_COLLABORATION_ENABLED","0")=="1"
    community_endpoints = frozenset({
        ("GET", "/api/community/items"), ("POST", "/api/community/items"),
        ("GET", "/api/community/explore"), ("PUT", "/api/community/explore"),
        ("GET", "/api/community/explore/models"), ("GET", "/api/community/explore/opportunities"),
        ("POST", "/api/community/explore/studio"), ("POST", "/api/community/explore/turn"),
        ("GET", "/api/community/questions-status"),
        ("GET", "/api/community/collaboration-status"),
        ("POST", "/api/community/session"), ("DELETE", "/api/community/session"), ("GET", "/api/community/session"), ("GET", "/api/community/draft"), ("POST", "/api/community/revise"),
        ("POST", "/api/community/posts"), ("POST", "/api/community/attachments"), ("POST", "/api/community/attachments/remove"),
        ("GET", "/api/community/attachments/status"), ("GET", "/api/community/download"), ("GET", "/api/community/topics"),
        ("POST", "/api/community/reviews"), ("GET", "/api/community/reviews"), ("GET", "/api/community/search"), ("POST", "/api/community/ask"), ("POST", "/api/community/withdraw"), ("GET", "/api/community/mine"),
    })
    if community_origin:
        from rag_tech_retriever.api.routes.community import create_router as community_router
        from rag_tech_retriever.platform.community_answers import CommunityAnswers
        from rag_tech_retriever.platform.community_policy_loader import PolicyProvider
        from rag_tech_retriever.platform.community_public_cache import PublicResponseCache
        application.include_router(community_router(
            store.transaction, public_origin=community_origin, explore_context=context, member_workers=member_workers,
            answers=CommunityAnswers(search.connection.load,int(config.env("COMMUNITY_AI_CONCURRENCY","2")),int(config.env("COMMUNITY_AI_TIMEOUT","20")),int(config.env("COMMUNITY_AI_MAX_OUTPUT_TOKENS","512")),deepseek_thinking=config.env("COMMUNITY_AI_DEEPSEEK_THINKING","disabled")),
            session_seconds=int(config.env("COMMUNITY_SESSION_SECONDS", "28800")),
            question_policy=PolicyProvider(root/"config/community-content.json").get if community_questions_enabled else None,
            collaboration_enabled=community_collaboration_enabled,
            termination_hours=int(config.env("COMMUNITY_TERMINATION_HOURS","24")),
            support_grant_hours=int(config.env("COMMUNITY_SUPPORT_GRANT_HOURS","8")),
            owner_authorized=lambda request: auth.enabled and not auth.is_mcp_token(request) and auth.authenticated(request),
            attachment_member_bytes=int(config.env('COMMUNITY_ATTACHMENT_MEMBER_BYTES','10485760')),
            attachment_total_bytes=int(config.env('COMMUNITY_ATTACHMENT_TOTAL_BYTES','536870912')),
            attachment_minimum_bytes=int(config.env('COMMUNITY_ATTACHMENT_MINIMUM_BYTES','4096')),
            attachment_release=config.env('COMMUNITY_ATTACHMENT_RELEASE','clean'),
            login_mode="account" if auth.enabled else "token",
            rate_limit_per_minute=int(config.env("WEB_RATE_LIMIT_PER_MINUTE","0")),
            public_cache=PublicResponseCache(int(config.env("COMMUNITY_PUBLIC_CACHE_ENTRIES","64")),int(config.env("COMMUNITY_PUBLIC_CACHE_BYTES","2097152"))) if int(config.env("COMMUNITY_PUBLIC_CACHE_ENTRIES","64")) else None,
        ))
    application.state.context = context
    application.state.agent_runtime = context.runtime
    application.state.collaboration_service = context.collaboration
    for module in (
        collaboration_routes,
        knowledge,
        bookmark_routes,
        planning,
        history,
        search_routes,
        chat_routes,
        admin_routes,
        lesson_routes,
        job_routes,
        interview_prep_routes,
        job_insight_routes,
        learning_routes,
        notification_routes,
        export_routes,
        stage_routes,
        automation,
        draft_project_routes,
        connection_routes,
        private_routes,
        prompt_routes,
        cocreate_routes,
        capability_routes,
        mcp_routes,
        evaluation_routes,
        self_trait_routes,
        resume_optimizer_routes,
        queue_routes,
    ):
        application.include_router(module.create_router(context))
    # 邀请制体验入口：独立 cookie/数据区（focus_trial schema），不进入站主工作区鉴权。
    application.include_router(
        focus_trial_routes.create_router(context, FocusTrialStore(store.transaction))
    )

    # MCP 标准协议端点（Streamable HTTP）；鉴权与 /api/ 一致（protect 已覆盖 /mcp）
    mcp_asgi = mcp_routes.streamable_app(context.search, mcp_config)
    mounted_lifespans.append(mcp_asgi)
    application.mount("/mcp", mcp_asgi)

    vue_dir = Path(__file__).parent / "static" / "vue"
    # Isolated QA may supply the exact verified build under its private root.
    if not (vue_dir / "index.html").is_file() and (root / "frontend/vue/index.html").is_file():
        vue_dir = root / "frontend/vue"
    vue_index = vue_dir / "index.html"
    if vue_index.is_file():
        application.mount("/static/vue", StaticFiles(directory=vue_dir), name="static")

    @application.get("/")
    def index():
        if not vue_index.is_file():
            raise HTTPException(status_code=503, detail="Vue 前端尚未构建")
        return FileResponse(vue_index)

    return application


app = create_app()







