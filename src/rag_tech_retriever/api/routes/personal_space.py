"""Invite-only archives. No workspace repository access."""
import json
from uuid import UUID

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field


class Archive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0, le=2**63-2)
    body: dict


def register_space(router, session, same_origin, query, config):
    daily = int(config.env("EXPLORE_DAILY_CALLS", "30"))

    def access(request: Request, action="read", archive=None):
        if request.method != "GET":
            same_origin(request)
        key = session(request)
        try:
            member = str(UUID(request.headers.get("X-Community-Member", "")))
        except ValueError as exc:
            raise HTTPException(401, "请先确认登录身份") from exc
        data = json.dumps(archive.body, ensure_ascii=False) if archive else None
        if data and len(data.encode()) > 1048576:
            raise HTTPException(413, "档案超过 1 MiB，请先导出并精简")
        row = query(
            "SELECT * FROM community.personal_space(%s,%s::uuid,%s,%s,%s::jsonb,%s)",
            (key, member, action, archive.revision if archive else None, data, daily),
        )
        if not row:
            raise HTTPException(429, "今日推理次数已用完，次日零点恢复")
        return {**row, "member": member, "limit": daily}

    @router.get("/explore")
    def get_archive(request: Request, response: Response) -> dict:
        response.headers["Cache-Control"] = "private, no-store"
        return access(request)

    @router.put("/explore")
    def save_archive(request: Request, response: Response, archive: Archive) -> dict:
        response.headers["Cache-Control"] = "private, no-store"
        return access(request, "save", archive)

    return access
