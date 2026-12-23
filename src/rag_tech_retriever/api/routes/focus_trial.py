"""邀请制专注版体验 API。

与站主 API 的边界：
- 只有 `/api/focus/*` 使用本路由的 `focus_trial_session` cookie，每个邀请码一个账号；
- 规划/私密记录都落在独立 schema（focus_trial），不读写 workspace_* 表；
- 复用共创、规划校验与私密加密实现，模型额度按“体验账号 × 北京自然日”限额。
"""

from __future__ import annotations

import base64
import secrets
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from rag_tech_retriever.api.auth import LoginThrottle
from rag_tech_retriever.api.dependencies import WorkspaceContext
from rag_tech_retriever.api.models import RecordInput
from rag_tech_retriever.api.routes.cocreate import (
    ParallelCommitInput,
    PlanCommitInput,
    PlanCommitOut,
    TurnInput,
    TurnOut,
)
from rag_tech_retriever.common.config_loader import ConfigLoader
from rag_tech_retriever.domains.life_planning import derive_plan, inspect_branch, validate_plan
from rag_tech_retriever.platform import cocreate
from rag_tech_retriever.platform import private_store as crypto
from rag_tech_retriever.platform.cocreate import CocreateError, CocreateInputError, Limits
from rag_tech_retriever.platform.focus_trial import COOKIE_NAME, FocusTrialStore
from rag_tech_retriever.platform.record_store import RecordMissing

DAY_OFFSET = timedelta(hours=8)
WISH_MAX = 500
DIARY_MAX = 200
TICKET_TTL_SECONDS = 8 * 3600


class TrialSetupInput(BaseModel):
    password: str = Field(min_length=4, max_length=128)


class TrialUnlockInput(BaseModel):
    password: str = Field(default="", max_length=128)


class TrialSaveInput(BaseModel):
    data: dict
    version: int | None = Field(default=None, ge=1)
    ticket: str = ""
    password: str = ""


def _plan_visible(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "data": derive_plan(row["data"])}


def _decrypt_row(row: dict[str, Any], secret: str) -> dict[str, Any]:
    try:
        plain = crypto.decrypt_json(row["data"]["cipher"], secret)
    except (KeyError, TypeError, ValueError):
        return {**row, "data": {"title": "（无法解密）", "note": "", "done": False, "_locked": True}}
    return {**row, "data": plain}


def create_router(context: WorkspaceContext, trial: FocusTrialStore) -> APIRouter:
    router = APIRouter()
    prompts = ConfigLoader(context.settings.settings_path.parent / "prompts.yaml")
    config = context.config
    limits = Limits(
        max_tokens=int(config.get("web.cocreate.max_tokens", 2048)),
        parallel_max_tokens=int(config.get("web.cocreate.parallel_max_tokens", 6144)),
        timeout=int(config.get("web.cocreate.timeout_seconds", 40)),
        parallel_timeout=int(config.get("web.cocreate.parallel_timeout_seconds", 100)),
        max_messages=int(config.get("web.cocreate.max_messages", 30)),
        max_tasks=int(config.get("web.cocreate.max_tasks", 30)),
        max_wishes=int(config.get("web.cocreate.max_wishes", 30)),
    )
    daily_turns = max(0, int(config.env("FOCUS_TRIAL_DAILY_TURNS", "20") or 20))
    session_days = max(1, int(config.env("FOCUS_TRIAL_SESSION_DAYS", "14") or 14))
    login_throttle = LoginThrottle(
        max_failures=int(config.env("FOCUS_TRIAL_LOGIN_MAX_FAILURES", "10") or 10),
        window_seconds=float(config.env("FOCUS_TRIAL_LOGIN_WINDOW_SECONDS", "300") or 300),
    )
    tickets: dict[str, tuple[str, float, str]] = {}

    def require_participant(request: Request) -> dict[str, Any]:
        participant = trial.session_participant(request.cookies.get(COOKIE_NAME, ""))
        if not participant:
            raise HTTPException(401, "请先使用邀请码登录（体验会话已失效）")
        return participant

    def _cookie_secure(request: Request) -> bool:
        return request.url.scheme == "https"

    # ── 邀请码会话 ──────────────────────────────────────────────

    @router.get("/api/focus/session")
    def session_status(request: Request) -> dict[str, Any]:
        participant = trial.session_participant(request.cookies.get(COOKIE_NAME, ""))
        return {
            "required": True,
            "authenticated": bool(participant),
            "account_login": False,
            "trial": True,
            "display_name": participant["label"] if participant else "",
        }

    @router.post("/api/focus/session")
    def login(payload: dict[str, Any], request: Request) -> Response:
        client = request.client.host if request.client else "unknown"
        wait = login_throttle.blocked(client)
        if wait:
            raise HTTPException(
                429, f"登录失败次数过多，请 {wait} 秒后再试", headers={"Retry-After": str(wait)},
            )
        supplied = (
            payload.get("token") or payload.get("invite_code") or payload.get("code") or ""
        )
        if not isinstance(supplied, str):
            supplied = ""
        participant = trial.authenticate_invite(supplied)
        if not participant:
            login_throttle.fail(client)
            raise HTTPException(401, "邀请码无效或已过期，请向管理员确认")
        login_throttle.reset(client)
        token = trial.create_session(participant["id"], session_days)
        response = JSONResponse({
            "authenticated": True,
            "display_name": participant["label"],
            "expires_in_days": session_days,
        })
        response.set_cookie(
            COOKIE_NAME, token, httponly=True, samesite="lax",
            secure=_cookie_secure(request), max_age=session_days * 86400, path="/",
        )
        return response

    @router.delete("/api/focus/session")
    def logout(request: Request) -> Response:
        trial.delete_session(request.cookies.get(COOKIE_NAME, ""))
        response = JSONResponse({"authenticated": False})
        response.delete_cookie(COOKIE_NAME, path="/")
        return response

    # ── AI 共创（无状态推理 + 幂等保存） ─────────────────────────

    @router.post("/api/focus/cocreate/turn", response_model=TurnOut)
    def turn(payload: TurnInput, request: Request) -> TurnOut:
        participant = require_participant(request)
        if trial.consume_ai_turn(participant["id"], daily_turns) is None:
            raise HTTPException(429, "今日体验次数已用完，明天再来；未改动的草稿仍保留在本机")
        template = payload.template
        system = str(prompts.get("cocreate." + template, "") or "")
        messages = [{"role": m.role, "content": m.content} for m in payload.messages]
        today = datetime.now(timezone(DAY_OFFSET)).date().isoformat()
        try:
            result = cocreate.cocreate_turn(
                context.search.connection, system, template, messages,
                payload.draft, payload.locked, limits=limits, today=today,
            )
        except CocreateInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        except CocreateError as exc:
            raise HTTPException(503, str(exc)) from exc
        return TurnOut(template=template, **result)

    def _commit_plan(
        participant_id: str, payload: PlanCommitInput | ParallelCommitInput,
        validated: dict[str, Any], template: str, response: Response,
    ) -> PlanCommitOut:
        try:
            seed = cocreate.save_attempt_seed(template, payload.request_key)
        except CocreateInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        if seed:
            scoped_seed = f"focus-trial:{participant_id}:{seed}"
            record_id = cocreate.save_attempt_record_id(scoped_seed)
            row, created = trial.save_record_once(participant_id, "plan", validated, record_id)
            if created:
                return PlanCommitOut(
                    id=row["id"], version=int(row["version"]), title=row["data"]["title"],
                )
            original = trial.original_version(participant_id, record_id, 1)
            if not original or original.get("data") != validated:
                raise HTTPException(
                    409,
                    "该保存请求键已用于不同内容的草稿，本次没有新建记录。"
                    "请到「人生规划」确认上次保存结果；要另存新内容请重新开始后再保存。",
                )
            response.status_code = 200
            return PlanCommitOut(
                id=record_id, version=int(original["version"]),
                title=original["data"]["title"], replayed=True,
            )
        row = trial.save_record(participant_id, "plan", validated)
        return PlanCommitOut(id=row["id"], version=int(row["version"]), title=row["data"]["title"])

    @router.post("/api/focus/cocreate/plans", status_code=201, response_model=PlanCommitOut)
    def commit_plan(payload: PlanCommitInput, request: Request, response: Response) -> PlanCommitOut:
        participant = require_participant(request)
        try:
            seed = cocreate.save_attempt_seed("plan", payload.request_key)
            scoped_seed = f"focus-trial:{participant['id']}:{seed}" if seed else ""
            data = cocreate.plan_payload(payload.draft, limits=limits, id_seed=scoped_seed)
        except CocreateInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        return _commit_plan(participant["id"], payload, validate_plan(data), "plan", response)

    @router.post("/api/focus/cocreate/parallel/plans", status_code=201, response_model=PlanCommitOut)
    def commit_parallel(
        payload: ParallelCommitInput, request: Request, response: Response,
    ) -> PlanCommitOut:
        participant = require_participant(request)
        try:
            seed = cocreate.save_attempt_seed("parallel", payload.request_key)
            scoped_seed = f"focus-trial:{participant['id']}:{seed}" if seed else ""
            data = cocreate.plan_payload_from_parallel(
                payload.draft, payload.selection, limits=limits, id_seed=scoped_seed,
            )
        except CocreateInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        return _commit_plan(participant["id"], payload, validate_plan(data), "parallel", response)

    # ── 人生规划（体验账号隔离） ─────────────────────────────────

    def tree_plan(participant_id: str, record_id: str) -> dict[str, Any]:
        row = trial.get_record(participant_id, record_id)
        if row["kind"] != "plan":
            raise RecordMissing("规划不存在")
        return deepcopy(row["data"])

    @router.get("/api/focus/plans")
    def plans_list(request: Request, trash: bool = False) -> list[dict[str, Any]]:
        participant = require_participant(request)
        return [
            _plan_visible(row)
            for row in trial.list_records(participant["id"], "plan", deleted=trash)
        ]

    @router.post("/api/focus/plans", status_code=201)
    def plan_create(payload: RecordInput, request: Request) -> dict[str, Any]:
        participant = require_participant(request)
        row = trial.save_record(participant["id"], "plan", validate_plan(payload.data))
        return _plan_visible(row)

    @router.put("/api/focus/plans/{record_id}")
    def plan_update(record_id: str, payload: RecordInput, request: Request) -> dict[str, Any]:
        participant = require_participant(request)
        row = trial.save_record(
            participant["id"], "plan", validate_plan(payload.data), record_id, payload.version,
        )
        return _plan_visible(row)

    @router.post("/api/focus/plans/{record_id}/nodes", status_code=201)
    def node_create(record_id: str, payload: RecordInput, request: Request) -> dict[str, Any]:
        participant = require_participant(request)
        data = tree_plan(participant["id"], record_id)
        parent_id = payload.data.get("parent_id", "")
        if parent_id:
            act = next(
                (a for a in data["acts"] if any(n["id"] == parent_id for n in a["nodes"])), None,
            )
            if act is None:
                raise HTTPException(400, "父节点不存在，请刷新后重试")
        else:
            if not data["acts"]:
                data["acts"].append({"id": uuid4().hex, "title": "任务树", "nodes": []})
            act = data["acts"][0]
        act["nodes"].append({**payload.data, "id": uuid4().hex})
        row = trial.save_record(
            participant["id"], "plan", validate_plan(data), record_id, payload.version,
        )
        return _plan_visible(row)

    @router.put("/api/focus/plans/{record_id}/nodes/{node_id}")
    def node_update(
        record_id: str, node_id: str, payload: RecordInput, request: Request,
    ) -> dict[str, Any]:
        participant = require_participant(request)
        data = tree_plan(participant["id"], record_id)
        target = next(
            (n for a in data["acts"] for n in a["nodes"] if n["id"] == node_id), None,
        )
        if target is None:
            raise RecordMissing("节点不存在")
        target.update({**payload.data, "id": node_id})
        row = trial.save_record(
            participant["id"], "plan", validate_plan(data), record_id, payload.version,
        )
        return _plan_visible(row)

    @router.get("/api/focus/plans/{record_id}/nodes/{node_id}/delete-preview")
    def node_delete_preview(record_id: str, node_id: str, request: Request) -> dict[str, Any]:
        participant = require_participant(request)
        row = trial.get_record(participant["id"], record_id)
        if row["kind"] != "plan":
            raise RecordMissing("规划不存在")
        data = row["data"]
        if not any(n["id"] == node_id for a in data["acts"] for n in a["nodes"]):
            raise RecordMissing("节点不存在")
        return {"version": row["version"], **inspect_branch(data, node_id)}

    @router.delete("/api/focus/plans/{record_id}/nodes/{node_id}")
    def node_delete(
        record_id: str, node_id: str, version: int, request: Request, cascade: bool = False,
    ) -> dict[str, Any]:
        participant = require_participant(request)
        data = tree_plan(participant["id"], record_id)
        nodes = [n for a in data["acts"] for n in a["nodes"]]
        if not any(n["id"] == node_id for n in nodes):
            raise RecordMissing("节点不存在")
        preview = inspect_branch(data, node_id)
        removed = {node["id"] for node in preview["affected"]}
        if len(removed) > 1 and not cascade:
            raise HTTPException(400, "节点包含子节点，请明确确认删除整条分支")
        if not preview["can_delete"]:
            raise HTTPException(400, "其他节点仍依赖这条分支，请先调整前置条件")
        for act in data["acts"]:
            act["nodes"] = [n for n in act["nodes"] if n["id"] not in removed]
        row = trial.save_record(
            participant["id"], "plan", validate_plan(data), record_id, version,
        )
        return _plan_visible(row)

    # ── 私密区（每体验账号独立口令与密文） ───────────────────────

    def _secret_for(participant_id: str, password: str | None, ticket: str | None) -> str:
        if ticket:
            entry = tickets.get(ticket)
            if entry and entry[0] == participant_id and entry[1] > time.time():
                return entry[2]
        if password:
            meta = trial.get_vault(participant_id)
            if not meta:
                raise HTTPException(409, "尚未设置私密口令")
            salt = base64.b64decode(meta["salt"])
            if not crypto.verify_password(password, salt, meta["digest"]):
                raise HTTPException(401, "口令不正确")
            return password
        raise HTTPException(401, "需要有效的解锁票据")

    def _issue_ticket(participant_id: str, password: str) -> str:
        now = time.time()
        for key, (_, expires, _) in list(tickets.items()):
            if expires <= now:
                tickets.pop(key, None)
        ticket = secrets.token_urlsafe(24)
        tickets[ticket] = (participant_id, now + TICKET_TTL_SECONDS, password)
        return ticket

    @router.get("/api/focus/private/status")
    def private_status(request: Request) -> dict[str, Any]:
        participant = require_participant(request)
        meta = trial.get_vault(participant["id"])
        if meta is None:
            return {"configured": False, "strong_crypto": crypto.have_strong_crypto()}
        return {
            "configured": True,
            "requires_password": True,
            "strong_crypto": crypto.have_strong_crypto(),
            "has_recovery": False,
            "updated_at": meta.get("updated_at"),
        }

    @router.post("/api/focus/private/setup", status_code=201)
    def private_setup(payload: TrialSetupInput, request: Request) -> dict[str, Any]:
        participant = require_participant(request)
        if trial.get_vault(participant["id"]) is not None:
            raise HTTPException(409, "私密管理已设置过口令")
        if not crypto.have_strong_crypto():
            raise HTTPException(
                503, "当前环境缺少 cryptography，无法提供加密保护；请先安装后再设置口令",
            )
        salt, digest = crypto.make_verifier(payload.password)
        if not trial.create_vault(
            participant["id"], base64.b64encode(salt).decode("ascii"), digest,
        ):
            raise HTTPException(409, "私密管理已设置过口令")
        return {"ok": True, "notice": "请妥善保存口令；体验账号的私密口令遗失后无法找回。"}

    @router.post("/api/focus/private/session")
    def private_session(payload: TrialUnlockInput, request: Request) -> dict[str, Any]:
        participant = require_participant(request)
        meta = trial.get_vault(participant["id"])
        if not meta:
            raise HTTPException(409, "尚未设置私密口令")
        if not payload.password:
            raise HTTPException(401, "口令不正确")
        salt = base64.b64decode(meta["salt"])
        if not crypto.verify_password(payload.password, salt, meta["digest"]):
            raise HTTPException(401, "口令不正确")
        ticket = _issue_ticket(participant["id"], payload.password)
        return {
            "ticket": ticket,
            "wish_count": len(trial.list_records(participant["id"], "wish")),
            "diary_count": len(trial.list_records(participant["id"], "diary")),
        }

    @router.get("/api/focus/private/{kind}")
    def private_list(
        kind: str, request: Request, ticket: str = "", password: str = "",
        x_private_ticket: str = Header(default=""),
    ) -> list[dict[str, Any]]:
        if kind not in ("wish", "diary"):
            raise HTTPException(404, "未知类型")
        participant = require_participant(request)
        secret = _secret_for(
            participant["id"], password or None, x_private_ticket or ticket or None,
        )
        return [
            _decrypt_row(row, secret)
            for row in trial.list_records(participant["id"], kind)
        ]

    @router.post("/api/focus/private/{kind}", status_code=201)
    def private_create(
        kind: str, payload: TrialSaveInput, request: Request,
    ) -> dict[str, Any]:
        if kind not in ("wish", "diary"):
            raise HTTPException(404, "未知类型")
        participant = require_participant(request)
        secret = _secret_for(participant["id"], payload.password or None, payload.ticket or None)
        limit = WISH_MAX if kind == "wish" else DIARY_MAX
        if len(trial.list_records(participant["id"], kind)) >= limit:
            raise HTTPException(409, f"数量已达上限 {limit} 条")
        title = str(payload.data.get("title", "")).strip()
        if not title:
            raise HTTPException(400, "请填写名称")
        plain = dict(payload.data)
        plain["title"] = title[:160]
        cipher = crypto.encrypt_json(plain, secret)
        row = trial.save_record(participant["id"], kind, {"cipher": cipher})
        return _decrypt_row(row, secret)

    @router.put("/api/focus/private/{kind}/{record_id}")
    def private_update(
        kind: str, record_id: str, payload: TrialSaveInput, request: Request,
    ) -> dict[str, Any]:
        if kind not in ("wish", "diary"):
            raise HTTPException(404, "未知类型")
        participant = require_participant(request)
        secret = _secret_for(participant["id"], payload.password or None, payload.ticket or None)
        row = trial.get_record(participant["id"], record_id)
        if row["kind"] != kind:
            raise RecordMissing("私密条目不存在")
        title = str(payload.data.get("title", "")).strip()
        if not title:
            raise HTTPException(400, "请填写名称")
        plain = dict(payload.data)
        plain["title"] = title[:160]
        cipher = crypto.encrypt_json(plain, secret)
        updated = trial.save_record(
            participant["id"], kind, {"cipher": cipher}, record_id, payload.version,
        )
        return _decrypt_row(updated, secret)

    @router.delete("/api/focus/private/{kind}/{record_id}")
    def private_delete(
        kind: str, record_id: str, version: int, request: Request,
        ticket: str = "", x_private_ticket: str = Header(default=""),
    ) -> dict[str, Any]:
        if kind not in ("wish", "diary"):
            raise HTTPException(404, "未知类型")
        participant = require_participant(request)
        secret = _secret_for(participant["id"], None, x_private_ticket or ticket or None)
        row = trial.delete_record(participant["id"], kind, record_id, version)
        return _decrypt_row(row, secret)

    return router
