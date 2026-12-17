"""AI 共创路由：模型逐轮更新草稿；用户确认后把规划草稿落库。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from rag_tech_retriever.api.dependencies import WorkspaceContext
from rag_tech_retriever.common.config_loader import ConfigLoader
from rag_tech_retriever.domains.life_planning import validate_plan
from rag_tech_retriever.platform import cocreate
from rag_tech_retriever.platform.cocreate import CocreateError, CocreateInputError, Limits

DAY_OFFSET = timedelta(hours=8)


class TurnMessage(BaseModel):
    """一条对话消息；只有 user / assistant 两种角色。"""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class TurnInput(BaseModel):
    """一轮共创请求：模板、截至本轮的全部对话、当前草稿与手改锁定字段。"""

    template: Literal["plan", "wishes", "parallel"]
    messages: list[TurnMessage] = Field(min_length=1, max_length=60)
    draft: dict = Field(default_factory=dict)
    locked: list[str] = Field(default_factory=list, max_length=16)


class TurnOut(BaseModel):
    """模型回复、快捷回复与合并锁定字段后的完整草稿。"""

    template: str
    reply: str
    suggestions: list[str]
    draft: dict
    changed: list[str]
    model: str
    usage: dict


class PlanCommitInput(BaseModel):
    """确认保存的规划草稿；服务端重新归一化并走既有规划校验。"""

    draft: dict


class ParallelCommitInput(BaseModel):
    """确认保存的平行人生选择；草稿与选择都需在服务端重新校验。"""

    draft: dict
    selection: dict


class PlanCommitOut(BaseModel):
    """保存后的规划标识。"""

    id: str
    version: int
    title: str


def create_router(context: WorkspaceContext) -> APIRouter:
    router = APIRouter()
    prompts = ConfigLoader(context.settings.settings_path.parent / "prompts.yaml")
    config = context.config
    store = context.store
    limits = Limits(
        max_tokens=int(config.get("web.cocreate.max_tokens", 1200)),
        parallel_max_tokens=int(config.get("web.cocreate.parallel_max_tokens", 2600)),
        timeout=int(config.get("web.cocreate.timeout_seconds", 40)),
        parallel_timeout=int(config.get("web.cocreate.parallel_timeout_seconds", 100)),
        max_messages=int(config.get("web.cocreate.max_messages", 30)),
        max_tasks=int(config.get("web.cocreate.max_tasks", 30)),
        max_wishes=int(config.get("web.cocreate.max_wishes", 30)),
    )

    @router.post("/api/cocreate/turn", response_model=TurnOut)
    def turn(payload: TurnInput) -> TurnOut:
        """调用模型一次：确认前不写库，失败时不改动任何草稿。"""
        template = payload.template
        system = str(prompts.get("cocreate." + template, "") or "")
        messages = [{"role": m.role, "content": m.content} for m in payload.messages]
        today = datetime.now(timezone(DAY_OFFSET)).date().isoformat()
        try:
            result = cocreate.cocreate_turn(
                context.search.connection,
                system,
                template,
                messages,
                payload.draft,
                payload.locked,
                limits=limits,
                today=today,
            )
        except CocreateInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        except CocreateError as exc:
            raise HTTPException(503, str(exc)) from exc
        return TurnOut(template=template, **result)

    @router.post("/api/cocreate/plans", status_code=201, response_model=PlanCommitOut)
    def commit_plan(payload: PlanCommitInput) -> PlanCommitOut:
        """把规划草稿保存为一条规划记录；校验失败时不落库。"""
        try:
            data = cocreate.plan_payload(payload.draft, limits=limits)
        except CocreateInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        row = store.save("plan", validate_plan(data))
        return PlanCommitOut(id=row["id"], version=row["version"], title=row["data"]["title"])

    @router.post("/api/cocreate/parallel/plans", status_code=201, response_model=PlanCommitOut)
    def commit_parallel(payload: ParallelCommitInput) -> PlanCommitOut:
        """把选中的人生路线保存为既有规划；每条路线/混搭任务成为一个阶段。"""
        try:
            data = cocreate.plan_payload_from_parallel(payload.draft, payload.selection, limits=limits)
        except CocreateInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        row = store.save("plan", validate_plan(data))
        return PlanCommitOut(id=row["id"], version=row["version"], title=row["data"]["title"])

    return router
