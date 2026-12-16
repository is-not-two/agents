"""求职路由：现有鉴权/错误语义下暴露业务闭环。"""
from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel, Field

from rag_tech_retriever.api.dependencies import WorkspaceContext
from rag_tech_retriever.api.models import JobsOverviewOut, RecordInput, RecordOut
from rag_tech_retriever.domains.life_planning import DomainError
from rag_tech_retriever.platform.boss_actions import BossActionService
from rag_tech_retriever.platform.boss_scripts import ScriptService
from rag_tech_retriever.platform.jobs import JobsService
from rag_tech_retriever.platform.record_store import RecordMissing, VersionConflict
from rag_tech_retriever.platform.resume_service import ResumeService


class ResumeAnalyzeInput(BaseModel):
    lead_id: str = Field(min_length=1, max_length=100)


class BossSyncEvent(BaseModel):
    """浏览器扩展采集的 Boss 直聘事件；只接受白名单字段，不透传任意 JSON。"""

    kind: str = Field(default="applied", max_length=20)
    company: str = Field(default="", max_length=160)
    role: str = Field(default="", max_length=160)
    link: str = Field(default="", max_length=2000)
    jd: str = Field(default="", max_length=50000)
    salary: str = Field(default="", max_length=80)
    city: str = Field(default="", max_length=80)
    hr: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=4000)
    at: str = Field(default="", max_length=80)


class BossSyncInput(BaseModel):
    events: list[BossSyncEvent] = Field(default_factory=list, max_length=100)


class BossActionInput(BaseModel):
    """扩展或用户提出的 Boss 动作；内容必须人工确认后才执行。"""

    action: str = Field(min_length=1, max_length=20)
    lead_id: str = Field(default="", max_length=100)
    content: str = Field(default="", max_length=2000)
    key: str = Field(default="", max_length=400)
    company: str = Field(default="", max_length=160)
    role: str = Field(default="", max_length=160)


class BossConfirmInput(BaseModel):
    """对齐 C-lite 审批：version CAS + 精确确认文案。"""

    version: int = Field(ge=1)
    approve: bool
    confirmation: str = Field(default="", max_length=100)


class BossReceiptInput(BaseModel):
    version: int = Field(ge=1)
    ok: bool
    detail: str = Field(default="", max_length=2000)


class BossScriptInput(BaseModel):
    """批量生成话术：只接受岗位 ID 列表与可选的 HR 消息原文。"""

    lead_ids: list[str] = Field(default_factory=list, max_length=30)
    kind: str = Field(default="greet", max_length=20)
    hr_message: str = Field(default="", max_length=2000)


def create_router(context: WorkspaceContext) -> APIRouter:
    """单用户求职，不抓取外部 URL、不读取本机简历原文件。"""
    router = APIRouter()
    service = JobsService(context.store, context.config)
    resumes = ResumeService(context.store, context.journal.root, context.config)
    boss_actions = BossActionService(
        context.store,
        {key: context.config.get(f"web.boss.daily_{key}_limit") for key in ("greet", "reply")},
        # 与求职周报同一时区口径，避免「今日额度」和「本周」跨日不一致。
        timezone_offset_minutes=int(context.config.get("web.boss.timezone_offset_minutes", 480)),
    )
    # 模型连接随检索服务注入（main 用同一个 ModelConnection 实例），与搜索共用配置。
    connection = getattr(getattr(context, "search", None), "connection", None)
    boss_scripts = ScriptService(
        context.store,
        (connection.load if connection is not None else (lambda: {
            "api_key": "", "base_url": "", "model": ""})),
        resumes,
        concurrency=int(context.config.get("web.boss.script_concurrency", 2)),
        timeout=float(context.config.get("web.boss.script_timeout_seconds", 20)),
        max_output_tokens=int(context.config.get("web.boss.script_max_tokens", 512)),
        deepseek_thinking=str(context.config.get("web.boss.script_deepseek_thinking", "disabled")),
    )

    @router.get("/api/jobs", response_model=JobsOverviewOut)
    def overview(trash: bool = False) -> dict:
        return service.overview(trash)

    def endpoints(path: str, kind: str) -> None:
        def listing(trash: bool = False) -> list:
            return context.store.list(kind, deleted=trash)

        def create(payload: RecordInput) -> dict:
            return service.save(kind, payload.data)

        def detail(record_id: str) -> dict:
            row = context.store.get(record_id)
            if row["kind"] != kind:
                raise RecordMissing("求职记录不存在")
            return row

        def update(record_id: str, payload: RecordInput) -> dict:
            return service.save(kind, payload.data, record_id, payload.version)

        def patch(record_id: str, payload: RecordInput) -> dict:
            return service.save(kind, payload.data, record_id, payload.version, patch=True)

        router.add_api_route(path, listing, methods=["GET"], name=kind + "_list",
                             response_model=list[RecordOut])
        router.add_api_route(path, create, methods=["POST"], status_code=201,
                             name=kind + "_create", response_model=RecordOut)
        router.add_api_route(path + "/{record_id}", detail, methods=["GET"],
                             name=kind + "_get", response_model=RecordOut)
        router.add_api_route(path + "/{record_id}", update, methods=["PUT"],
                             name=kind + "_update", response_model=RecordOut)
        router.add_api_route(path + "/{record_id}", patch, methods=["PATCH"],
                             name=kind + "_patch", response_model=RecordOut)

    endpoints("/api/jobs/leads", "job_lead")
    endpoints("/api/jobs/applications", "application")
    endpoints("/api/jobs/reports", "interview_report")
    endpoints("/api/jobs/resumes", "resume_version")
    endpoints("/api/jobs/capabilities", "company_capability")

    def boss_find_lead(link: str, company: str, role: str) -> dict | None:
        """按来源链接优先、公司+岗位兜底找已有岗位；同步的幂等键。"""
        rows = context.store.list("job_lead")
        if link:
            for row in rows:
                if row["data"].get("source_url") == link:
                    return row
        for row in rows:
            if row["data"].get("company") == company and row["data"].get("title") == role:
                return row
        return None

    @router.post("/api/jobs/boss/sync", status_code=200)
    def boss_sync(payload: BossSyncInput) -> dict:
        """接收扩展采集的 Boss 直聘事件，幂等落成岗位与投递。

        只写入扩展上报的字段；重复事件按 source_url 命中已有岗位，
        已存在的投递不重建，只按状态机推进，避免重复投递记录。
        """
        created_leads = 0
        created_apps = 0
        updated_apps = 0
        skipped = 0
        errors: list[str] = []
        for event in payload.events:
            if event.kind not in {"applied", "wish", "reply", "chat"}:
                skipped += 1
                continue
            company, role = event.company.strip(), event.role.strip()
            if not company or not role:
                skipped += 1
                continue
            try:
                lead = boss_find_lead(event.link.strip(), company, role)
                if lead is None:
                    lead = service.save("job_lead", {
                        "title": role, "company": company,
                        "source_url": event.link.strip(), "jd_text": event.jd,
                        "notes": event.note,
                    })
                    created_leads += 1
                if event.kind == "wish":
                    skipped += 1
                    continue
                existing = next(
                    (row for row in context.store.list("application")
                     if row["data"]["lead_id"] == lead["id"] and not row["deleted"]),
                    None,
                )
                if event.kind == "applied":
                    if existing is not None:
                        skipped += 1
                        continue
                    service.save("application", {
                        "title": "", "lead_id": lead["id"], "resume_version_id": "",
                        "channel": "Boss直聘", "status": "applied",
                        "applied_at": event.at, "follow_up_at": "",
                        "notes": event.note,
                    })
                    created_apps += 1
                    continue
                # reply/chat 推进已有投递：HR 已回复→跟进中；面试邀请→面试中
                if existing is None:
                    skipped += 1
                    continue
                target = "following" if event.kind == "reply" else "interviewing"
                if existing["data"]["status"] == target:
                    skipped += 1
                    continue
                service.save("application", {"status": target},
                             existing["id"], existing["version"], patch=True)
                updated_apps += 1
            except (DomainError, RecordMissing, VersionConflict) as exc:
                errors.append(f"{company} / {role}: {exc}")
        return {
            "created_leads": created_leads, "created_applications": created_apps,
            "updated_applications": updated_apps, "skipped": skipped,
            "errors": errors[:20],
        }

    @router.get("/api/jobs/boss/sync/status")
    def boss_sync_status() -> dict:
        """扩展连接状态与已同步量，供前端显示上次同步结果。"""
        leads = context.store.list("job_lead")
        apps = context.store.list("application")
        boss_leads = [row for row in leads if row["data"].get("source_url")]
        boss_apps = [row for row in apps if row["data"].get("channel") == "Boss直聘"]
        return {
            "endpoint": "/api/jobs/boss/sync",
            "leads": len(boss_leads),
            "applications": len(boss_apps),
            "statuses": {
                status: sum(row["data"]["status"] == status for row in boss_apps)
                for status in ("applied", "following", "interviewing", "offered", "rejected")
            },
        }

    # ---- Boss 自动动作：提案 → 人工确认 → 执行回执（C-lite 门禁语义） ----

    @router.post("/api/jobs/boss/actions", status_code=201)
    def boss_action_propose(payload: BossActionInput) -> dict:
        """提出打招呼/回复动作；只落 awaiting_confirmation，不执行任何外部动作。"""
        result = boss_actions.propose(
            payload.action, payload.lead_id, payload.content,
            key=payload.key, company=payload.company, role=payload.role,
        )
        return result

    @router.get("/api/jobs/boss/actions")
    def boss_action_list(limit: int = 50) -> dict:
        """动作审批台：提案列表 + 今日额度/用量 + 批准文案。"""
        if not 1 <= limit <= 200:
            raise DomainError("列表条数需在 1–200 之间")
        return boss_actions.list_actions(limit)

    @router.post("/api/jobs/boss/actions/{record_id}/confirm")
    def boss_action_confirm(record_id: str, payload: BossConfirmInput) -> dict:
        """精确文案 + version CAS；拒绝无副作用，确认后扩展才可执行。"""
        return boss_actions.confirm(record_id, payload.version, payload.approve, payload.confirmation)

    @router.post("/api/jobs/boss/actions/{record_id}/receipt")
    def boss_action_receipt(record_id: str, payload: BossReceiptInput) -> dict:
        """扩展执行回执；只有 approved 状态可结案，重复回执 CAS 拒绝。"""
        return boss_actions.receipt(record_id, payload.version, payload.ok, payload.detail)

    # ---- Boss 话术生成：带出处草稿池，凑不出简历依据不入池 ----

    @router.post("/api/jobs/boss/scripts/generate")
    def boss_script_generate(payload: BossScriptInput) -> dict:
        """批量生成话术并只保存合格草稿；逐条失败不影响其他岗位。"""
        if not payload.lead_ids:
            raise DomainError("请至少选择一个岗位")
        generated = boss_scripts.generate(
            payload.lead_ids, hr_message=payload.hr_message, kind=payload.kind)
        saved = boss_scripts.save_drafts(generated)
        return {"generated": generated, "saved": [{"id": row["id"], "data": row["data"]} for row in saved],
                "saved_count": len(saved)}

    @router.get("/api/jobs/boss/scripts")
    def boss_script_list(limit: int = 50) -> dict:
        """草稿池：按更新时间倒序，附岗位与依据，供人工筛选。"""
        if not 1 <= limit <= 200:
            raise DomainError("列表条数需在 1–200 之间")
        return boss_scripts.list_drafts(limit)

    @router.get("/api/jobs/applications/{application_id}/reports", response_model=list[RecordOut])
    def reports(application_id: str) -> list:
        row = context.store.get(application_id)
        if row["kind"] != "application":
            raise RecordMissing("投递记录不存在")
        return [report for report in context.store.list("interview_report") if report["data"]["application_id"] == application_id]

    @router.post("/api/jobs/applications/{application_id}/reports", status_code=201,
                 response_model=RecordOut)
    def report_create(application_id: str, payload: RecordInput) -> dict:
        if payload.data.get("application_id", application_id) != application_id:
            raise DomainError("路径与复盘所属投递不一致")
        return service.save("interview_report", {**payload.data, "application_id": application_id})

    @router.post("/api/jobs/resumes/upload", status_code=201)
    async def resume_upload(file: UploadFile = File(...), title: str = Form("")) -> dict:  # noqa: B008
        """上传即解析；原文件不落公共库，只保留私密解析文本与公开元数据。"""
        raw = await file.read()
        return resumes.upload(file.filename or "", raw, title)

    @router.get("/api/jobs/resumes/{record_id}/document")
    def resume_document(record_id: str) -> dict:
        return resumes.document(record_id)

    @router.get("/api/jobs/resumes/{record_id}/diff")
    def resume_diff(record_id: str, against: str) -> dict:
        return resumes.diff(record_id, against)

    @router.post("/api/jobs/resumes/{record_id}/analyze")
    def resume_analyze(record_id: str, payload: ResumeAnalyzeInput) -> dict:
        return resumes.analyze(record_id, payload.lead_id)

    return router
