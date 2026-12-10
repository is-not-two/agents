"""请求台账中间件：记录 API 请求的模块、状态、业务码与耗时。

位置在限流外层、追踪内层：能看到 429/401，也能取到 Tracer 写入的 request_id。
只读响应头里的 X-Error-Code（由统一错误信封写入），不解析响应体、不读正文。
"""

from __future__ import annotations

import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from rag_tech_retriever.platform.request_ledger import RequestLedger

SKIP_PREFIXES = ("/static/", "/docs", "/redoc", "/openapi.json", "/health")


def _cookie_header(scope: Scope) -> str:
    for name, value in scope.get("headers", ()):
        if name.lower() == b"cookie":
            return value.decode("latin-1", "ignore")
    return ""


def actor_kind_of(scope: Scope) -> str:
    """只区分身份类别，不保留任何凭据本身。"""
    cookies = _cookie_header(scope)
    if "workspace_session=" in cookies:
        return "owner"
    if "__Secure-community_session=" in cookies:
        return "member"
    return "anonymous"


class RequestLedgerMiddleware:
    def __init__(self, app: ASGIApp, ledger: RequestLedger) -> None:
        self.app = app
        self.ledger = ledger

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if not path.startswith(("/api/", "/mcp")) or path.startswith(SKIP_PREFIXES):
            await self.app(scope, receive, send)
            return
        # 最外层中间件：先确定 request_id，内层 Tracer 复用它，台账与响应头保持一致。
        state = scope.setdefault("state", {})
        request_id = ""
        if isinstance(state, dict):
            request_id = str(state.get("request_id") or "")
        if not request_id:
            for name, value in scope.get("headers", ()):
                if name.lower() == b"x-request-id":
                    request_id = value.decode("latin-1", "ignore")[:64]
                    break
        if not request_id:
            request_id = uuid.uuid4().hex[:12]
        if isinstance(state, dict):
            state["request_id"] = request_id
        started = time.perf_counter()
        status = 500
        code = ""

        async def send_wrapper(message: Message) -> None:
            nonlocal status, code
            if message["type"] == "http.response.start":
                status = int(message.get("status", 500))
                for name, value in message.get("headers", ()):
                    if name.lower() == b"x-error-code":
                        code = value.decode("latin-1", "ignore")
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000)
            self.ledger.record(
                request_id=request_id,
                method=scope.get("method", ""),
                path=path,
                status=status,
                code=code,
                duration_ms=duration_ms,
                actor_kind=actor_kind_of(scope),
            )
