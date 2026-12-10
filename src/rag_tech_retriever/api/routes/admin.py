"""管理接口：工作台聚合统计与运行状况。

单用户本地模式：鉴权沿用全局令牌中间件（配置令牌后 /api/* 一体保护）。
所有字段只读；向量统计在数据库不可用时显式降级，不冒充可用。
"""

from fastapi import APIRouter, HTTPException, Query, Request

from rag_tech_retriever.api.dependencies import WorkspaceContext
from rag_tech_retriever.platform.record_store import WORKSPACE_KINDS, StorageError


def create_router(context: WorkspaceContext) -> APIRouter:
    router = APIRouter(prefix="/api/admin", tags=["admin"])
    store = context.store
    journal = context.journal
    search = context.search

    def vector_stats() -> dict:
        """向量库条数；连接或查询失败时返回明确的不可用原因。"""
        try:
            from rag_tech_retriever.rag.vector_store.pgvector_client import (
                PgVectorClient,
                VectorStoreError,
            )

            # 向量表名在 settings.yaml（vector_store 段），不在 web.yaml
            table = context.settings.get("vector_store.table_name", "rag_chunks")
            client = PgVectorClient()
            try:
                client.connect()
                namespaces = ("tech_doc",)
                return {
                    "available": True,
                    "counts": {ns: client.count(table, ns) for ns in namespaces},
                }
            finally:
                client.close()
        except (VectorStoreError, OSError, ValueError) as exc:
            # 向量库属可选依赖，失败降级而非 500
            return {"available": False, "reason": str(exc)[:200]}

    @router.get("/stats")
    def stats() -> dict:
        rate_env = context.settings.env("WEB_RATE_LIMIT_PER_MINUTE", "")
        rate_limit = (
            int(rate_env)
            if rate_env.strip().lstrip("-").isdigit()
            else int(context.config.get("web.rate_limit_per_minute", 120))
        )
        kinds = store.kind_counts(WORKSPACE_KINDS)
        stages = journal.list()
        try:
            llm_configured = bool(search.connection.public(search.connection.load())["configured"])
        except StorageError:
            llm_configured = False
        return {
            "storage": "PostgreSQL",
            "kinds": kinds,
            "stages_count": len(stages),
            "latest_stage": stages[0]["title"] if stages else None,
            "llm_configured": llm_configured,
            "auth_enabled": bool(context.settings.env("WORKSPACE_ACCESS_TOKEN", "")),
            "rate_limit_per_minute": rate_limit,
            "vector": vector_stats(),
        }

    # ---- 请求台账：按模块看问题、看请求明细与回执 -------------------------
    def ledger_of(request: Request):
        ledger = getattr(request.app.state, "request_ledger", None)
        if ledger is None:
            raise HTTPException(503, "请求台账未启用")
        return ledger

    @router.get("/request-ledger/summary")
    def ledger_summary(request: Request, window: str = Query(default="1h")) -> dict:
        """模块维度的问题总览；台账表不可用时返回降级说明而不是 500。"""
        ledger = ledger_of(request)
        try:
            return ledger.summary(window)
        except Exception as exc:  # noqa: BLE001 - 台账不可用要能被面板看见
            return {
                "window": window,
                "generated_at": None,
                "totals": {"requests": 0, "errors": 0, "error_rate": None},
                "sampling": {**ledger.status(), "mode": ledger.status().get("sample_mode", "all"),
                             "skipped": ledger.status().get("sample_skipped", 0),
                             "rates_usable": False,
                             "note": "台账表不可用，采样与判定均未生效。"},
                "modules": [],
                "attention": [],
                "thresholds": {},
                "top_codes": [],
                "self": {**ledger.status(), "available": False,
                         "last_error": str(exc)[:200] or ledger.status().get("last_error", "")},
            }

    @router.get("/request-ledger/requests")
    def ledger_requests(request: Request, module: str | None = Query(default=None, max_length=32),
                        errors: bool = Query(default=False),
                        before: str | None = Query(default=None, max_length=20),
                        limit: int = Query(default=50, ge=1, le=200)) -> dict:
        ledger = ledger_of(request)
        before_id = None
        if before:
            if not before.isdigit():
                raise HTTPException(422, "分页参数无效")
            before_id = int(before)
        try:
            return ledger.requests_page(module=module or None, errors_only=errors,
                                        before_id=before_id, limit=limit)
        except Exception as exc:
            raise HTTPException(503, f"请求台账读取失败：{str(exc)[:120]}") from exc

    @router.get("/request-ledger/requests/{request_id}")
    def ledger_receipt(request_id: str, request: Request) -> dict:
        ledger = ledger_of(request)
        try:
            item = ledger.receipt(request_id)
        except Exception as exc:
            raise HTTPException(503, f"请求台账读取失败：{str(exc)[:120]}") from exc
        if not item:
            raise HTTPException(404, "没有这条请求记录，可能已超过保留期")
        return {"item": item}

    return router
