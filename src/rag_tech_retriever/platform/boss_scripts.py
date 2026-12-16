"""Boss 招呼/回复话术生成：带出处、可降级、不编造经历。

设计取舍（对齐项目既有口径）：
- 模型只能从服务端给定的编号片段里选依据，话术必须同时引用岗位与原简历片段；
  凑不出简历依据的草稿不入池——这是防「编造经历」的硬闸门，不是提示词约束。
- 单次 512 输出 / 20 秒 / 2 并发，与社区 AI 摘要同档；失败一律给可读 reason_code，
  不重试到过、不当成功，也不阻断其他岗位。
- 草稿落 ``agent_session`` 的 ``data.kind="boss_script"``，不新增 record kind / 表。
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from queue import Empty, Queue
from threading import BoundedSemaphore, Thread

from rag_tech_retriever.common.provider import ProviderError, post_chat
from rag_tech_retriever.domains.life_planning import DomainError, text
from rag_tech_retriever.platform.record_store import RecordMissing, RecordStore

KIND = "agent_session"
DATA_KIND = "boss_script"


class ScriptInvalid(ValueError):
    """模型返回的话术结构或依据不合格；消息本身即 reason_code。"""


SCRIPT_INSTRUCTIONS = """你是求职者的招呼语写作助手。只依据给定的岗位片段和简历片段写作，不得猜测或补充未给出的经历、技能、公司或数字。

输出一个 JSON 对象，不要输出其他文字：
{"script":"招呼语正文","jd_refs":[岗位片段编号],"resume_refs":[简历片段编号],"why":"一句话说明匹配点"}

规则：
1. script 用中文，1-3 句，不吹嘘，不写套话，不超过 180 字；不写薪资、不发联系方式。
2. jd_refs 至少 1 个，取自岗位片段编号；resume_refs 至少 1 个，取自简历片段编号。
3. 只能引用片段里真实出现的内容。简历片段里没有的经历一律不写。
4. 若岗位与简历看不出任何匹配，返回 {"script":"","jd_refs":[],"resume_refs":[],"why":"无匹配依据"}。"""

REPLY_INSTRUCTIONS = """你是求职者的回复助手。只依据给定的岗位片段、简历片段和 HR 消息原文写作，不得编造经历、薪资或时间。

输出一个 JSON 对象，不要输出其他文字：
{"script":"回复正文","jd_refs":[岗位片段编号],"resume_refs":[简历片段编号],"why":"一句话说明依据"}

规则：
1. script 用中文口语，1-3 句，不超过 180 字；不写手机号、微信号、邮箱。
2. resume_refs 至少 1 个；只有岗位信息相关时才带 jd_refs。
3. HR 问到的事实（薪资、到岗时间、离职原因）若片段里没有，就说可以看附件简历，不得猜。
4. 看不出相关依据时返回 {"script":"","jd_refs":[],"resume_refs":[],"why":"无匹配依据"}。"""


def _segments(raw: str, limit: int, cap: int) -> list[str]:
    """按行切有界片段；过短的行合并，避免碎片化吃掉引用额度。"""
    buffer, out = "", []
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line:
            continue
        buffer = (buffer + "\n" + line).strip() if buffer else line
        if len(buffer) >= 80:
            out.append(buffer[:limit])
            buffer = ""
        if len(out) >= cap:
            return out
    if buffer and len(out) < cap:
        out.append(buffer[:limit])
    return out


class ScriptService:
    """单次有界生成；并发槽与超时语义与社区摘要一致。"""

    def __init__(self, store: RecordStore, load_model: Callable[[], dict], resumes,
                 *, concurrency: int = 2, timeout: float = 20.0, max_output_tokens: int = 512,
                 deepseek_thinking: str = "disabled") -> None:
        if not 1 <= concurrency <= 8:
            raise DomainError("话术生成并发配置无效")
        if not 5 <= timeout <= 120:
            raise DomainError("话术生成超时配置无效")
        if not 64 <= max_output_tokens <= 4096:
            raise DomainError("话术生成输出额度配置无效")
        if deepseek_thinking not in {"disabled", "provider"}:
            raise DomainError("话术生成的思考模式配置无效")
        self.store, self.load_model, self.resumes = store, load_model, resumes
        self.slots = BoundedSemaphore(concurrency)
        self.timeout = timeout
        self.max_output_tokens = max_output_tokens
        # 实测（2026-11-30）：deepseek-v4.1-flash 的 reasoning 占 376–785 token，
        # 512 额度下正文只剩约 120 token，两岗位直接 output_limit。关掉思考后
        # 只需 108–130 token 且内容更贴岗位原文，因此默认关闭；只对精确支持的
        # DeepSeek 模型发该字段，不改共享连接或其他 Agent。
        self.deepseek_thinking = deepseek_thinking

    # ---- 素材 ----

    def _resume_text(self) -> tuple[str, str]:
        """取最新一份已解析简历正文；没有就明确报错，不拿空简历生成。"""
        rows = [row for row in self.store.list("resume_version")
                if row["data"].get("parse_status") == "parsed" and row["data"].get("document_id")]
        if not rows:
            raise DomainError("还没有解析成功的简历，请先在「个人简历」上传一份再生成话术")
        rows.sort(key=lambda row: row["updated_at"], reverse=True)
        newest = rows[0]
        try:
            # 复用简历服务：同一私密目录、同一解密路径，不自己拼文件名。
            value = self.resumes.document(newest["id"])
        except RecordMissing as exc:
            # 记录在库里但正文文件不在（例如迁移只带了数据库）：区别于「从未上传」。
            raise DomainError(
                "这条简历只有登记信息，解析正文文件缺失（可能是迁移时未带上私有文件），"
                "请重新上传同一份简历后再生成话术"
            ) from exc
        body = value.get("text") if isinstance(value, dict) else ""
        if not isinstance(body, str) or not body.strip():
            raise DomainError("简历解析正文为空，请重新上传")
        return newest["id"], body

    # ---- 生成 ----

    def _ask(self, instructions: str, payload: dict) -> dict:
        """一次有界调用：并发槽 + 总超时 + 线程内异常转可读状态。"""
        if not self.slots.acquire(blocking=False):
            return {"ok": False, "reason_code": "model_busy", "reason": "模型繁忙，本次未生成"}
        completed: Queue = Queue(maxsize=1)

        def request_model() -> None:
            try:
                config = self.load_model()
                body = {"model": config["model"], "max_tokens": self.max_output_tokens,
                        "temperature": 0,
                        "messages": [{"role": "system", "content": instructions},
                                     {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
                # 只对精确支持的 DeepSeek 模型关闭思考；其他模型不附厂商字段。
                if (self.deepseek_thinking != "provider"
                        and re.fullmatch(r"deepseek-(?:flash|v4(?:\.\d+)?-(?:flash|pro))", config["model"])):
                    body["thinking"] = {"type": self.deepseek_thinking}
                completed.put(("result", post_chat(config, body, self.timeout, 22000)))
            except ProviderError as exc:
                code = ("provider_auth" if exc.status in {401, 403}
                        else "provider_rate_limit" if exc.status == 429 else "provider_error")
                completed.put((code, None))
            except Exception:  # noqa: BLE001 - 线程内异常必须转成状态，不能让等待方挂死
                completed.put(("configuration_error", None))
            finally:
                self.slots.release()

        try:
            Thread(target=request_model, daemon=True, name="boss-script-model").start()
        except (OSError, RuntimeError):
            self.slots.release()
            return {"ok": False, "reason_code": "start_failed", "reason": "模型任务未能启动"}

        try:
            kind, result = completed.get(timeout=self.timeout)
        except Empty:
            return {"ok": False, "reason_code": "model_timeout", "reason": "模型等待超时，本次未生成"}
        if kind != "result":
            messages = {"provider_auth": "模型连接认证失败", "provider_rate_limit": "模型服务限流",
                        "configuration_error": "模型配置暂不可用", "provider_error": "模型服务返回错误"}
            return {"ok": False, "reason_code": kind, "reason": messages.get(kind, "模型暂不可用")}
        try:
            choice = result["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return {"ok": False, "reason_code": "invalid_response", "reason": "模型响应结构不正确"}
        if not isinstance(content, str) or not content.strip():
            if choice.get("finish_reason") == "length":
                return {"ok": False, "reason_code": "output_limit", "reason": "模型输出额度不足"}
            return {"ok": False, "reason_code": "empty_model_response", "reason": "模型未返回正文"}
        return {"ok": True, "content": content}

    @staticmethod
    def _parse(content: str, jd_count: int, resume_count: int) -> dict:
        """只接受完整 JSON 对象；编号越界、缺简历依据一律判无效。"""
        wrapped = re.fullmatch(r"```(?:json)?[ \t]*\r?\n([^\x60]*)\r?\n```", content.strip(), re.IGNORECASE)
        try:
            value = json.loads(wrapped.group(1) if wrapped else content)
        except ValueError as exc:
            raise ScriptInvalid("selection_json") from exc
        if not isinstance(value, dict):
            raise ScriptInvalid("selection_shape")
        script = value.get("script")
        jd_refs, resume_refs = value.get("jd_refs"), value.get("resume_refs")
        if not isinstance(script, str):
            raise ScriptInvalid("selection_shape")
        for refs in (jd_refs, resume_refs):
            if not isinstance(refs, list) or any(type(i) is not int for i in refs):
                raise ScriptInvalid("selection_type")
        if any(not 0 <= i < jd_count for i in jd_refs):
            raise ScriptInvalid("selection_range")
        if any(not 0 <= i < resume_count for i in resume_refs):
            raise ScriptInvalid("selection_range")
        script = script.strip()
        if not script:
            return {"script": "", "reason_code": "no_match", "reason": "模型判断无匹配依据"}
        if not resume_refs:
            # 硬闸门：没有简历依据的话术等于编造经历，不入池。
            raise ScriptInvalid("missing_resume_evidence")
        return {"script": script[:600], "jd_refs": sorted(set(jd_refs)),
                "resume_refs": sorted(set(resume_refs)),
                "why": str(value.get("why", ""))[:300], "reason_code": "", "reason": ""}

    def generate(self, lead_ids: list[str], *, hr_message: str = "", kind: str = "greet") -> dict:
        """批量生成；单条失败只影响自己，返回逐条结果与汇总。"""
        if kind not in {"greet", "reply"}:
            raise DomainError("话术类型不支持")
        if not 1 <= len(lead_ids) <= 30:
            raise DomainError("一次最多生成 30 个岗位的话术")
        instructions = SCRIPT_INSTRUCTIONS if kind == "greet" else REPLY_INSTRUCTIONS
        resume_id, resume_raw = self._resume_text()
        resume_segments = _segments(resume_raw, 300, 8)
        if not resume_segments:
            raise DomainError("简历正文没有可用片段，请检查简历内容")

        results: list[dict] = []
        for lead_id in dict.fromkeys(lead_ids):
            try:
                lead = self.store.get(lead_id)
            except RecordMissing:
                results.append({"lead_id": lead_id, "ok": False, "reason_code": "lead_missing",
                                "reason": "岗位不存在"})
                continue
            if lead["kind"] != "job_lead" or lead.get("deleted"):
                results.append({"lead_id": lead_id, "ok": False, "reason_code": "lead_missing",
                                "reason": "岗位不存在或已归档"})
                continue
            jd_segments = _segments(lead["data"].get("jd_text", ""), 400, 6)
            if not jd_segments:
                results.append({"lead_id": lead_id, "ok": False, "reason_code": "jd_missing",
                                "reason": "该岗位没有 JD 原文，无法生成有依据的话术"})
                continue
            payload = {
                "job": {"company": lead["data"].get("company", ""), "role": lead["data"].get("title", ""),
                        "segments": [[i, seg] for i, seg in enumerate(jd_segments)]},
                "resume": {"segments": [[i, seg] for i, seg in enumerate(resume_segments)]},
            }
            if kind == "reply":
                payload["hr_message"] = text(hr_message, "HR 消息", 2000, True)
            asked = self._ask(instructions, payload)
            if not asked.get("ok"):
                results.append({"lead_id": lead_id, "ok": False,
                                "reason_code": asked["reason_code"], "reason": asked["reason"]})
                continue
            try:
                parsed = self._parse(asked["content"], len(jd_segments), len(resume_segments))
            except ScriptInvalid as exc:
                results.append({"lead_id": lead_id, "ok": False,
                                "reason_code": str(exc) or "selection_invalid",
                                "reason": "模型未返回合格的带依据话术"})
                continue
            if not parsed["script"]:
                results.append({"lead_id": lead_id, "ok": False, **parsed})
                continue
            results.append({
                "lead_id": lead_id, "ok": True, "kind": kind,
                "company": lead["data"].get("company", ""), "role": lead["data"].get("title", ""),
                "script": parsed["script"], "why": parsed["why"],
                "jd_evidence": [jd_segments[i] for i in parsed["jd_refs"]],
                "resume_evidence": [resume_segments[i] for i in parsed["resume_refs"]],
                "resume_id": resume_id,
            })
        ok_count = sum(1 for item in results if item["ok"])
        return {"kind": kind, "total": len(results), "ok": ok_count,
                "failed": len(results) - ok_count, "items": results}

    # ---- 草稿池 ----

    def save_drafts(self, generated: dict) -> list[dict]:
        """只存成功且带简历依据的草稿；幂等键=岗位+类型+话术。"""
        existing = {row["data"].get("idempotency_key") for row in self.store.list(KIND)
                    if row["data"].get("kind") == DATA_KIND}
        saved = []
        for item in generated.get("items", []):
            if not item.get("ok"):
                continue
            key = f"{item['kind']}:{item['lead_id']}:{item['script']}"
            if key in existing:
                continue
            saved.append(self.store.save(KIND, {
                "kind": DATA_KIND, "state": "draft", "action": item["kind"],
                "lead_id": item["lead_id"], "company": item.get("company", ""),
                "role": item.get("role", ""), "content": item["script"], "why": item.get("why", ""),
                "jd_evidence": item.get("jd_evidence", []),
                "resume_evidence": item.get("resume_evidence", []),
                "resume_id": item.get("resume_id", ""),
                "idempotency_key": key,
            }))
            existing.add(key)
        return saved

    def list_drafts(self, limit: int = 50) -> dict:
        rows = [row for row in self.store.list(KIND) if row["data"].get("kind") == DATA_KIND]
        rows.sort(key=lambda row: row["updated_at"], reverse=True)
        return {"drafts": rows[:limit], "total": len(rows)}
