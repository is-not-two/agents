"""Member-owned source documents, ordered workflows and durable AI runs."""
import asyncio
import logging
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operation: Literal["save", "run", "cancel", "delete"]
    id: UUID | None = None
    revision: int | None = Field(None, ge=1, le=2**63-1)
    kind: Literal["note", "flow"] | None = None
    title: str = Field("", max_length=120)
    content: str = Field("", max_length=7500)
    source_id: UUID | None = None
    steps: list[str] = Field(default_factory=list, max_length=5)
    note_revision: int | None = Field(None, ge=1, le=2**63-1)


def register_items(router, session, same_origin, query, config):
    """Never resolve a note, task or flow by ID outside a member transaction."""
    daily = int(config.env("EXPLORE_DAILY_CALLS", "30"))

    def call(request, response, payload=None):
        if payload:
            same_origin(request)
        key = session(request)
        try:
            member = str(UUID(request.headers.get("X-Community-Member", "")))
        except ValueError as exc:
            raise HTTPException(401, "请确认成员身份") from exc
        response.headers["Cache-Control"] = "private, no-store"
        row = query(
            "SELECT community.member_action(%s,%s::uuid,%s,%s::jsonb,%s) AS result",
            (key, member, payload.operation if payload else "list",
             payload.model_dump_json() if payload else "{}", daily),
        )
        if row["result"] is None:
            raise HTTPException(429, "今日推理额度不足")
        return row["result"]

    @router.get("/items")
    def listing(request: Request, response: Response) -> list[dict]:
        return call(request, response)

    @router.post("/items")
    def change(request: Request, response: Response, payload: Change) -> dict:
        if payload.operation == "save":
            valid = payload.title and (
                (payload.kind == "note" and payload.content and not payload.steps and not payload.source_id)
                or (payload.kind == "flow" and payload.source_id and not payload.content and payload.steps
                    and all(0 < len(step) <= 800 for step in payload.steps))
            )
            if not valid:
                raise HTTPException(422, "请填写标题、正文或工作流来源与步骤")
        return call(request, response, payload)


async def process_queue(transaction, infer, interval):
    """One claimed step at a time; no owner tools or user-supplied URLs."""
    def tick(task=None, answer=None):
        args = (task["member_id"], task["id"], task["revision"], answer) if task else (None,)*4
        with transaction() as cur:
            cur.execute("SELECT community.member_tick(%s::uuid,%s::uuid,%s,%s) AS result", args)
            return cur.fetchone()["result"]

    while True:
        try:
            task = await asyncio.to_thread(tick)
            while task and task["state"] == "running":
                try:
                    evidence = task["content"]
                    if task["results"]:
                        evidence += "\n上一节点输出：\n" + task["results"][-1][:4400]
                    step = task["steps"][len(task["results"])]
                    answer = await asyncio.to_thread(infer, step, evidence)
                except (HTTPException, ValueError, KeyError, IndexError):
                    logger.warning("Member inference failed; no automatic replay")
                    answer = None
                task = await asyncio.to_thread(tick, task, answer)
        except Exception:  # noqa: BLE001 - preserve worker without logging user material
            logger.error("Member queue unavailable; retrying")
        await asyncio.sleep(interval)
