"""AI 共创：逐轮把对话变成结构化草稿；确认前不落库，草稿只回传客户端。

职责边界：
- 本模块只做「模型调用 + JSON 解析 + 草稿归一化/锁定合并」，不读写数据库。
- 规划草稿的落库由路由调用既有 `validate_plan` 与 `RecordStore.save` 完成；
  心愿清单仍走既有私密加密接口，本模块不接触明文口令或票据。
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from itertools import count
from uuid import NAMESPACE_URL, uuid4, uuid5

from rag_tech_retriever.common.provider import (
    DEFAULT_CONTEXT_CHARS,
    ProviderError,
    post_chat,
    usage_metadata,
)
from rag_tech_retriever.platform.model_connection import ModelConnection, StorageError

logger = logging.getLogger("shilie.cocreate")

TEMPORARY_PROVIDER_STATUS = {None, 408, 429, 500, 502, 503, 504}
RETRY_NOTE = (
    "上一条回复无法解析为约定的 JSON（必须包含非空 reply、suggestions、draft，可能过长被截断或漏写 reply）。"
    "请返回更紧凑的合法 JSON：先写非空 reply，再写 suggestions 与完整 draft；平行人生每条路线最多 6 个步骤；"
    "不要代码块、解释或前后缀。"
)
ATTEMPTS = 2
FIRST_TURN_COMPLETION_NOTES = {
    "plan": (
        "上一版首轮草稿不完整。请保留已回应用户的内容，并补出非空 title 和至少 2 条具体、"
        "现在就能开始的 tasks；不要以缺信息为由留空，due_date 可以为空。仍只追问一个最关键的问题，"
        "只返回一个合法 JSON 对象。"
    ),
    "wishes": (
        "上一版首轮草稿缺了心愿条目。只要用户已经说出想要的东西、体验或计划，就至少写入一件心愿；"
        "没说的预算或日期留空，不要编造。仍只追问一个最关键的问题，只返回一个合法 JSON 对象。"
    ),
    "parallel": (
        "上一版首轮草稿不完整：需要三条不同路线，每条路线必须有 2–6 条具体行动步骤（最多 6 条，不得出现第 7 条）。"
        "请保留已有内容并补齐或压缩到 2–6 条；reply 保持非空、简洁，仍只追问一个最关键的问题，只返回一个合法 JSON 对象。"
    ),
}
_GOAL_HINT = re.compile(r"想|要|打算|计划|目标|准备|帮|怎么|怎样|如何|开始|完成|养成|学会|安排|拆|转|做")
_NO_PLAN_HINT = re.compile(
    r"不是来.*(?:计划|规划)|不要(?:给|排|做).{0,4}(?:计划|规划|步骤)|别(?:给|排|做).{0,4}(?:计划|规划|步骤)"
    r"|只想(?:先)?(?:了解|知道|问问|咨询|看)|只是(?:想)?(?:了解|问问|看看)|先别(?:排|做|给)|先不(?:用)?(?:排|做)"
)
LOCK_LABELS = {
    "title": "规划名称",
    "kind": "类型",
    "description": "为什么重要",
    "tasks": "行动步骤",
    "wishes": "心愿清单",
    "topic": "目标主题",
    "routes": "路线方案",
}

TEMPLATES = ("plan", "wishes", "parallel")
PLAN_FIELDS = ("title", "kind", "description", "tasks")
WISH_FIELDS = ("wishes",)
PARALLEL_FIELDS = ("topic", "routes")
ROUTE_KEYS = ("steady", "aggressive", "balanced")
ROUTE_TEXT_FIELDS = ("name", "tagline", "risk", "reversibility", "timeline", "fit", "avoid")
PRIORITIES = ("p0", "p1", "p2", "p3")
WISH_CATEGORIES = ("旅行", "物件", "体验", "成长", "生活", "心愿")

TITLE_LIMIT = 160
DESCRIPTION_LIMIT = 4000
NOTE_LIMIT = 2000
PRICE_LIMIT = 40
REPLY_LIMIT = 4000
SUGGESTION_LIMIT = 4
SUGGESTION_CHARS = 24
MAX_LOCKED = 16
ROUTE_TITLE_LIMIT = 120
ROUTE_TEXT_LIMIT = 300
# 提示词要求每条路线 2–6 条；归一化硬截断到 6，避免模型多写的第 7 条进入草稿。
MAX_ROUTE_TASKS = 6
TEMPERATURE = 0.4

_DATE_PATTERN = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_FENCE_PATTERN = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)
_SAVE_KEY_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class CocreateError(RuntimeError):
    """模型不可用或返回内容不可用；可安全回传给客户端。"""


class CocreateInputError(ValueError):
    """客户端输入不符合共创协议（不是模型故障）。"""


@dataclass(frozen=True)
class Limits:
    """单次共创调用的边界；由路由从 web.yaml 读取后传入。"""

    max_tokens: int = 2048
    parallel_max_tokens: int = 6144
    timeout: int = 40
    parallel_timeout: int = 100
    max_messages: int = 30
    max_tasks: int = 30
    max_wishes: int = 30


DEFAULT_LIMITS = Limits()


def save_attempt_seed(template: str, request_key: object) -> str:
    """把客户端保存请求键收敛为确定性命名空间；空键返回空串表示旧客户端一次性保存。"""
    raw = str(request_key or "").strip()
    if not raw:
        return ""
    if template not in ("plan", "parallel") or not _SAVE_KEY_PATTERN.fullmatch(raw):
        raise CocreateInputError("保存请求键格式无效；请重新开始后再保存")
    return f"{template}:{raw.lower()}"


def save_attempt_record_id(seed: str) -> str:
    """同一保存请求键映射到固定记录 ID；UUID5 命名空间隔离记录与节点。"""
    if not seed:
        raise ValueError("seed required")
    return uuid5(NAMESPACE_URL, f"urn:shilie:cocreate:record:{seed}").hex


def _id_factory(seed: str) -> Callable[[], str]:
    """有保存种子时生成可重放的确定性节点 ID；旧客户端继续用 uuid4。"""
    if not seed:
        return lambda: uuid4().hex
    stream = count(1)
    return lambda: uuid5(NAMESPACE_URL, f"urn:shilie:cocreate:item:{seed}:{next(stream)}").hex


def _text(value: object, limit: int) -> str:
    """把模型/客户端给出的标量收敛成定长文本；对象与布尔值一律视为空。"""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _due_date(value: object) -> str:
    """只接受真实存在的日期；斜杠或一位月日会被规整成 YYYY-MM-DD，其余置空。"""
    raw = _text(value, 24)
    match = _DATE_PATTERN.match(raw)
    if not match:
        return ""
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError:
        return ""


def _plan_kind(value: object, fallback: str = "main") -> str:
    raw = _text(value, 16).lower()
    if raw in {"main", "主线"}:
        return "main"
    if raw in {"side", "支线"}:
        return "side"
    return fallback


def _normalize_task(raw: object) -> dict | None:
    """单条行动步骤；名称为空或不是对象的条目直接丢弃。"""
    if not isinstance(raw, dict):
        return None
    title = _text(raw.get("title"), TITLE_LIMIT)
    if not title:
        return None
    priority = _text(raw.get("priority"), 8).lower()
    return {
        "title": title,
        "due_date": _due_date(raw.get("due_date")),
        "priority": priority if priority in PRIORITIES else "p2",
    }


def _normalize_plan(raw: object, fallback: dict, limits: Limits) -> dict:
    """草稿缺字段或类型不对时保留上一版；列表字段只要给了数组就以数组为准。"""
    result = {
        "title": fallback["title"],
        "kind": fallback["kind"],
        "description": fallback["description"],
        "tasks": [dict(item) for item in fallback["tasks"]],
    }
    if not isinstance(raw, dict):
        return result
    if "title" in raw:
        result["title"] = _text(raw.get("title"), TITLE_LIMIT)
    if "kind" in raw:
        result["kind"] = _plan_kind(raw.get("kind"), result["kind"])
    if "description" in raw:
        result["description"] = _text(raw.get("description"), DESCRIPTION_LIMIT)
    if isinstance(raw.get("tasks"), list):
        tasks: list[dict] = []
        for item in raw["tasks"]:
            task = _normalize_task(item)
            if task is not None:
                tasks.append(task)
            if len(tasks) >= limits.max_tasks:
                break
        result["tasks"] = tasks
    return result


def _normalize_wish(raw: object) -> dict | None:
    """单件心愿；名称为空的卡片丢弃，分类不在白名单时回落为「心愿」。"""
    if not isinstance(raw, dict):
        return None
    title = _text(raw.get("title"), TITLE_LIMIT)
    if not title:
        return None
    category = _text(raw.get("category"), 16)
    return {
        "title": title,
        "category": category if category in WISH_CATEGORIES else "心愿",
        "price": _text(raw.get("price"), PRICE_LIMIT),
        "note": _text(raw.get("note"), NOTE_LIMIT),
    }


def _normalize_wishes(raw: object, fallback: dict, limits: Limits) -> dict:
    result = {"wishes": [dict(item) for item in fallback["wishes"]]}
    if isinstance(raw, dict) and isinstance(raw.get("wishes"), list):
        wishes: list[dict] = []
        for item in raw["wishes"]:
            wish = _normalize_wish(item)
            if wish is not None:
                wishes.append(wish)
            if len(wishes) >= limits.max_wishes:
                break
        result["wishes"] = wishes
    return result


def _route_key(raw_key: object, name: str) -> str:
    """路线 key 归一化：优先白名单，其次按名称关键词推断，避免模型不守约定时整条不可用。"""
    key = _text(raw_key, 16).lower()
    if key in ROUTE_KEYS:
        return key
    text = (name + " " + _text(raw_key, 32)).lower()
    if any(token in text for token in ("稳健", "保守", "稳妥", "steady", "conservative")):
        return "steady"
    if any(token in text for token in ("激进", "冲刺", "冒险", "aggressive", "bold")):
        return "aggressive"
    if any(token in text for token in ("折中", "平衡", "兼顾", "balanced", "moderate", "hybrid")):
        return "balanced"
    return ""


def _normalize_route(raw: object) -> dict | None:
    """单条人生路线；名称为空或类型不对的条目直接丢弃。"""
    if not isinstance(raw, dict):
        return None
    name = _text(raw.get("name"), ROUTE_TITLE_LIMIT)
    if not name:
        return None
    key = _route_key(raw.get("key"), name)
    tasks: list[dict] = []
    if isinstance(raw.get("tasks"), list):
        for item in raw["tasks"][:MAX_ROUTE_TASKS]:
            task = _normalize_task(item)
            if task is not None:
                tasks.append(task)
    route: dict[str, object] = {
        "key": key,
        "name": name,
        "tagline": _text(raw.get("tagline"), ROUTE_TITLE_LIMIT),
        "tasks": tasks,
    }
    for field in ROUTE_TEXT_FIELDS:
        if field in {"name", "tagline"}:
            continue
        route[field] = _text(raw.get(field), ROUTE_TEXT_LIMIT)
    return route


def _normalize_parallel(raw: object, fallback: dict, limits: Limits) -> dict:
    """平行人生草稿：主题文本 + 最多三条路线；模型漏字段时沿用上一版。

    模型可能把 key 写成中文或漏掉；按名称推断后仍无法归类时，按出现顺序补齐
    为 steady/aggressive/balanced，保证前端与落库有稳定标识。
    """
    result = {
        "topic": fallback.get("topic", ""),
        "routes": [dict(item) for item in fallback.get("routes", [])],
    }
    if not isinstance(raw, dict):
        return result
    if "topic" in raw:
        result["topic"] = _text(raw.get("topic"), TITLE_LIMIT)
    if isinstance(raw.get("routes"), list):
        routes: list[dict] = []
        seen: set[str] = set()
        for item in raw["routes"]:
            route = _normalize_route(item)
            if route is None:
                continue
            key = str(route["key"])
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            routes.append(route)
            if len(routes) >= 3:
                break
        # 给仍缺 key 的路线按出现顺序补位，跳过已占用的 key。
        free_keys = [candidate for candidate in ROUTE_KEYS if candidate not in seen]
        for route in routes:
            if not route["key"] and free_keys:
                route["key"] = free_keys.pop(0)
        result["routes"] = routes
    return result


def _parallel_routes_over_task_limit(raw: object) -> int:
    """统计模型原始草稿中超过每条路线硬上限的路线数，用于截断告警（不记录正文）。"""
    if not isinstance(raw, dict) or not isinstance(raw.get("routes"), list):
        return 0
    return sum(
        1 for route in raw["routes"]
        if isinstance(route, dict) and isinstance(route.get("tasks"), list)
        and len(route["tasks"]) > MAX_ROUTE_TASKS
    )


def _empty_draft(template: str, limits: Limits) -> dict:
    if template == "plan":
        return {"title": "", "kind": "main", "description": "", "tasks": []}
    if template == "wishes":
        return {"wishes": []}
    if template == "parallel":
        return {"topic": "", "routes": []}
    raise CocreateInputError("未知的共创模板")


def allowed_fields(template: str) -> tuple[str, ...]:
    """可手改锁定/可被 AI 更新的顶层字段。"""
    if template == "plan":
        return PLAN_FIELDS
    if template == "wishes":
        return WISH_FIELDS
    if template == "parallel":
        return PARALLEL_FIELDS
    raise CocreateInputError("未知的共创模板")


def normalize_draft(
    template: str,
    raw: object,
    fallback: dict | None = None,
    *,
    limits: Limits = DEFAULT_LIMITS,
) -> dict:
    """把任意来源的草稿归一化成该模板的规范结构。

    fallback 为上一版已归一化的草稿：模型漏掉的字段沿用上一版，避免一輪回复
    把整份草稿清空。fallback 为空时以空草稿为底。
    """
    allowed_fields(template)
    base = _empty_draft(template, limits)
    if isinstance(fallback, dict):
        base = normalize_draft(template, fallback, None, limits=limits)
    if template == "plan":
        return _normalize_plan(raw, base, limits)
    if template == "wishes":
        return _normalize_wishes(raw, base, limits)
    if template == "parallel":
        return _normalize_parallel(raw, base, limits)
    raise CocreateInputError("未知的共创模板")  # pragma: no cover - allowed_fields 已拦截


def clean_locked(template: str, locked: object) -> list[str]:
    """去重并丢弃不属于该模板的锁定字段名。"""
    fields = allowed_fields(template)
    if not isinstance(locked, (list, tuple)):
        return []
    result: list[str] = []
    for item in locked:
        if isinstance(item, str) and item in fields and item not in result:
            result.append(item)
        if len(result) >= MAX_LOCKED:
            break
    return result


def merge_locked(
    template: str,
    draft: dict,
    incoming: dict,
    locked: list[str],
    *,
    limits: Limits = DEFAULT_LIMITS,
) -> dict:
    """用客户端当前草稿覆盖锁定字段，确保 AI 不覆盖用户手改内容。"""
    base = normalize_draft(template, incoming, None, limits=limits)
    for field in clean_locked(template, locked):
        draft[field] = base[field]
    return draft


def changed_fields(template: str, before: dict, after: dict) -> list[str]:
    """对比前后两版归一化草稿，返回发生变化的顶层字段名。"""
    return [field for field in allowed_fields(template) if before.get(field) != after.get(field)]


def _loads_first_object(text: str) -> dict | None:
    """容忍模型在 JSON 前后加解释文字，也容忍字符串里的裸控制字符。

    先按严格模式解析；失败后再用 strict=False 重试（部分模型会在字符串值里
    直接输出换行）。随后从每个 `{` 起尝试解析第一个对象，忽略前后说明文字。
    """
    for strict in (True, False):
        try:
            value = json.loads(text, strict=strict)
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
        decoder = json.JSONDecoder(strict=strict)
        for index, char in enumerate(text):
            if char != "{":
                continue
            try:
                value, _ = decoder.raw_decode(text, index)
            except ValueError:
                continue
            if isinstance(value, dict):
                return value
    return None


def extract_turn(content: object) -> dict:
    """解析模型的一次回复：reply、suggestions 与原始 draft（未归一化）。"""
    raw = str(content or "").strip()
    if not raw:
        raise CocreateError("模型没有返回内容，请稍后重试")
    fenced = _FENCE_PATTERN.match(raw)
    if fenced:
        raw = fenced.group(1).strip()
    value = _loads_first_object(raw)
    if value is None:
        raise CocreateError("模型返回的格式不是可解析的 JSON，本次未改动草稿，请重试")
    reply = value.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        for key in ("message", "text"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                reply = candidate
                break
    if not isinstance(reply, str) or not reply.strip():
        raise CocreateError("模型没有返回给用户的回复，本次未改动草稿，请重试")
    draft = value.get("draft")
    if not isinstance(draft, dict):
        raise CocreateError("模型没有返回可用的草稿，本次未改动草稿，请重试")
    suggestions: list[str] = []
    raw_suggestions = value.get("suggestions")
    if isinstance(raw_suggestions, list):
        for item in raw_suggestions:
            text = _text(item, SUGGESTION_CHARS)
            if text and text not in suggestions and len(suggestions) < SUGGESTION_LIMIT:
                suggestions.append(text)
    return {"reply": reply.strip()[:REPLY_LIMIT], "suggestions": suggestions, "draft": draft}


def clean_messages(messages: object, *, limits: Limits = DEFAULT_LIMITS) -> list[dict]:
    """校验对话历史：只允许 user/assistant、非空内容，且最后一条必须是用户消息。"""
    if not isinstance(messages, list) or not messages:
        raise CocreateInputError("对话消息不能为空")
    if len(messages) > limits.max_messages:
        raise CocreateInputError(f"对话轮次超过上限（{limits.max_messages} 条），请重新开始")
    result: list[dict] = []
    for item in messages:
        if not isinstance(item, dict):
            raise CocreateInputError("对话消息格式错误")
        role = item.get("role")
        content = item.get("content")
        if role not in {"user", "assistant"}:
            raise CocreateInputError("对话消息角色只支持 user 或 assistant")
        if not isinstance(content, str) or not content.strip():
            raise CocreateInputError("对话消息不能为空")
        if len(content) > DESCRIPTION_LIMIT * 2:
            raise CocreateInputError("单条对话消息过长，请精简后重试")
        result.append({"role": role, "content": content.strip()})
    if result[-1]["role"] != "user":
        raise CocreateInputError("最后一条对话消息必须来自用户")
    return result


def first_turn_needs_completion(template: str, draft: dict, history: list[dict], base: dict) -> bool:
    """首轮已经在描述目标却只回了空壳时，触发一次补全重试。

    纯问候或只问信息不强制塞计划；用户若给出目标，至少应有可修改的初步步骤。
    这里只判断结构完整性，不替模型编造内容。
    """
    if len(history) != 1 or history[0].get("role") != "user":
        return False
    if _NO_PLAN_HINT.search(history[0]["content"]):
        return False
    if template == "plan":
        if base["title"] or base["description"] or base["tasks"]:
            return False
        looks_like_goal = len(history[0]["content"].strip()) >= 4 and bool(_GOAL_HINT.search(history[0]["content"]))
        return looks_like_goal and (not draft["title"] or len(draft["tasks"]) < 2)
    if template == "wishes":
        if base["wishes"]:
            return False
        looks_like_wish = len(history[0]["content"].strip()) >= 4 and bool(_GOAL_HINT.search(history[0]["content"]))
        return looks_like_wish and not draft["wishes"]
    if template == "parallel":
        if base["topic"] or base["routes"]:
            return False
        looks_like_goal = len(history[0]["content"].strip()) >= 4 and bool(_GOAL_HINT.search(history[0]["content"]))
        routes = draft["routes"]
        return looks_like_goal and (len(routes) < 3 or any(len(route["tasks"]) < 2 for route in routes))
    return False


def build_chat(system: str, history: list[dict], draft: dict, locked: list[str], *, today: str = "") -> list[dict]:
    """把系统提示词、当前草稿与锁定字段拼成 chat messages；草稿放在 system 末尾。"""
    context = [
        "<current_draft>",
        json.dumps(draft, ensure_ascii=False),
        "</current_draft>",
        "<locked_fields>",
        json.dumps(locked, ensure_ascii=False),
        "</locked_fields>",
    ]
    if today:
        context.append(f"今天是 {today}（UTC+8）。")
    context.append(
        "当前草稿只在草稿区，尚未保存。除非用户已确认保存，reply 不得说“已保存”“已记进清单”“已写入”或“已创建”；"
        "只能说“先放进草稿/清单草稿”，需要时提示可在草稿区确认保存。"
    )
    context.append(
        '请只返回一个 JSON 对象：{"reply": "给用户的回应", "suggestions": ["快捷回复"], "draft": {…}}；不要代码块或额外文字。'
    )
    return [{"role": "system", "content": system.rstrip() + "\n\n" + "\n".join(context)}, *history]


def _provider_message(status: int | None) -> str:
    """把供应商状态收敛成可给用户看的提示；不泄露上游正文。"""
    if status in (401, 403):
        return "模型服务鉴权失败，请到「模型连接」检查配置；本次未改动草稿"
    if status == 404:
        return "模型名称或接口地址不正确，请到「模型连接」检查；本次未改动草稿"
    return "模型服务暂时不可用，本次未改动草稿，请稍后重试"


def cocreate_turn(
    connection: ModelConnection,
    system: str,
    template: str,
    messages: object,
    incoming: object,
    locked: object,
    *,
    limits: Limits = DEFAULT_LIMITS,
    today: str = "",
) -> dict:
    """调用模型更新草稿并返回归一化结果；不读写数据库。

    模型输出偶发不是合法 JSON 或上游偶发 5xx/超时时，自动再试一次（最多两次）：
    格式失败会在重试请求末尾追加一条纠正提示；仍失败则抛出 CocreateError，
    调用方据此保证「失败不改草稿」。每次重试都会记录一条不含正文的告警日志。
    """
    allowed_fields(template)  # 未知模板在调用模型前就拒绝
    history = clean_messages(messages, limits=limits)
    base = normalize_draft(template, incoming, None, limits=limits)
    locks = clean_locked(template, locked)
    if not isinstance(system, str) or not system.strip():
        raise CocreateError("未配置共创提示词，请检查服务器配置")
    try:
        config = connection.load()
    except StorageError as exc:
        raise CocreateError("无法读取模型连接，请检查服务器配置") from exc
    if not all(config.get(key) for key in ("api_key", "base_url", "model")):
        raise CocreateError("尚未配置模型连接，无法使用 AI 共创")
    request_messages = build_chat(system, history, base, locks, today=today)
    parsed: dict | None = None
    envelope: dict | None = None
    raw_draft: dict | None = None
    last_error = "模型未返回可用结果，本次未改动草稿，请稍后重试"
    for attempt in range(ATTEMPTS):
        body = {
            "model": config["model"],
            "messages": request_messages,
            "max_tokens": limits.parallel_max_tokens if template == "parallel" else limits.max_tokens,
            "temperature": TEMPERATURE,
            "stream": False,
        }
        timeout = limits.parallel_timeout if template == "parallel" else limits.timeout
        try:
            envelope = post_chat(config, body, timeout, DEFAULT_CONTEXT_CHARS)
            content = envelope["choices"][0]["message"]["content"]
        except ProviderError as exc:
            logger.warning("cocreate provider error template=%s status=%s code=%s attempt=%s",
                           template, exc.status, exc.code, attempt + 1)
            last_error = _provider_message(exc.status)
            if attempt + 1 < ATTEMPTS and exc.status in TEMPORARY_PROVIDER_STATUS:
                continue
            raise CocreateError(last_error) from exc
        except (KeyError, IndexError, TypeError) as exc:
            logger.warning("cocreate invalid envelope template=%s attempt=%s", template, attempt + 1)
            last_error = "模型未返回可用结果，本次未改动草稿，请稍后重试"
            if attempt + 1 < ATTEMPTS:
                continue
            raise CocreateError(last_error) from exc
        try:
            parsed = extract_turn(content)
            over_limit = _parallel_routes_over_task_limit(parsed["draft"]) if template == "parallel" else 0
            candidate = normalize_draft(template, parsed["draft"], base, limits=limits)
            if over_limit:
                logger.warning(
                    "cocreate parallel routes capped to %s tasks template=%s attempt=%s routes_over=%s kept=%s",
                    MAX_ROUTE_TASKS, template, attempt + 1, over_limit,
                    [len(route["tasks"]) for route in candidate["routes"]],
                )
            if first_turn_needs_completion(template, candidate, history, base):
                logger.warning("cocreate incomplete first draft template=%s attempt=%s", template, attempt + 1)
                last_error = "模型首轮草稿不完整，本次未改动草稿，请重试"
                if attempt + 1 < ATTEMPTS:
                    request_messages = [*request_messages, {"role": "user", "content": FIRST_TURN_COMPLETION_NOTES[template]}]
                    continue
            raw_draft = candidate
            break
        except CocreateError as exc:
            choices = envelope.get("choices") if isinstance(envelope, dict) else []
            choice = choices[0] if isinstance(choices, list) and choices else {}
            finish = choice.get("finish_reason") if isinstance(choice, dict) else ""
            usage = usage_metadata(envelope.get("usage") if isinstance(envelope, dict) else {})
            logger.warning(
                "cocreate unusable reply template=%s attempt=%s finish=%s completion_tokens=%s: %s",
                template, attempt + 1, str(finish or "unknown")[:24], usage.get("completion_tokens"), exc,
            )
            last_error = str(exc)
            if attempt + 1 < ATTEMPTS:
                request_messages = [*request_messages, {"role": "user", "content": RETRY_NOTE}]
                continue
            raise
    if parsed is None or envelope is None or raw_draft is None:  # pragma: no cover - 循环内已抛出
        raise CocreateError(last_error)
    attempted = changed_fields(template, base, raw_draft)
    preserved = [LOCK_LABELS[field] for field in locks if field in attempted]
    updated = merge_locked(template, raw_draft, base, locks, limits=limits)
    reply = parsed["reply"]
    if preserved:
        # 模型可能仍尝试改动手改字段；明确告诉用户那些内容被保留了，避免回复与草稿不一致。
        reply = f"{reply}\n\n（已保留你手改的{'、'.join(preserved)}，没有被 AI 覆盖。）"
    return {
        "reply": reply,
        "suggestions": parsed["suggestions"],
        "draft": updated,
        "changed": changed_fields(template, base, updated),
        "model": config["model"],
        "usage": usage_metadata(envelope.get("usage")),
    }


def plan_payload(draft: object, *, limits: Limits = DEFAULT_LIMITS, id_seed: str = "") -> dict:
    """把归一化的规划草稿转成 validate_plan 可接受的规划文档（尚未校验）。

    所有任务放进同一个阶段「行动步骤」；节点类型跟随规划类型，避免主线规划
    下出现支线节点之类的规则冲突。至少需要名称与一项行动步骤。
    """
    clean = normalize_draft("plan", draft, None, limits=limits)
    if not clean["title"]:
        raise CocreateInputError("请填写规划名称")
    if not clean["tasks"]:
        raise CocreateInputError("至少需要一项行动步骤")
    new_id = _id_factory(id_seed)
    nodes = [
        {
            "id": new_id(),
            "title": task["title"],
            "description": "",
            "due_date": task["due_date"],
            "done": False,
            "priority": task["priority"],
            "parent_id": "",
            "requires": [],
            "kind": clean["kind"],
        }
        for task in clean["tasks"]
    ]
    return {
        "title": clean["title"],
        "kind": clean["kind"],
        "description": clean["description"],
        "acts": [{"id": new_id(), "title": "行动步骤", "description": "", "nodes": nodes}],
    }


def plan_payload_from_parallel(
    draft: object,
    selection: object,
    *,
    limits: Limits = DEFAULT_LIMITS,
    id_seed: str = "",
) -> dict:
    """把用户选中的一条或多条路线合成既有规划文档。

    selection 支持三种形式：
    - {"mode": "single", "key": "steady"}
    - {"mode": "mix", "keys": ["steady", "aggressive"]}
    - {"mode": "custom", "tasks": [{"title": "…", "due_date": "", "priority": "p2"}]}

    每条路线占一个阶段；custom 任务进入「我的混搭」阶段。
    """
    clean = normalize_draft("parallel", draft, None, limits=limits)
    if not clean["topic"]:
        raise CocreateInputError("请填写目标主题")
    routes = {str(route.get("key")): route for route in clean["routes"] if route.get("key")}
    if not selection or not isinstance(selection, dict):
        raise CocreateInputError("请先选择一条路线或进行混搭")
    mode = _text(selection.get("mode"), 16)
    chosen: list[tuple[str, str, list[dict]]] = []
    if mode == "single":
        key = _text(selection.get("key"), 16)
        route = routes.get(key)
        if route is None:
            raise CocreateInputError("所选路线不存在，请重新选择")
        chosen.append((str(route["name"]), str(route.get("tagline") or ""), list(route["tasks"])))
    elif mode == "mix":
        keys = selection.get("keys")
        if not isinstance(keys, list) or not keys:
            raise CocreateInputError("请至少选择一条路线进行混搭")
        seen: set[str] = set()
        for raw_key in keys:
            key = _text(raw_key, 16)
            if not key or key in seen:
                continue
            route = routes.get(key)
            if route is None:
                raise CocreateInputError("所选路线不存在，请重新选择")
            seen.add(key)
            chosen.append((str(route["name"]), str(route.get("tagline") or ""), list(route["tasks"])))
    elif mode == "custom":
        tasks: list[dict] = []
        raw_tasks = selection.get("tasks")
        if not isinstance(raw_tasks, list):
            raise CocreateInputError("混搭任务格式错误")
        for item in raw_tasks:
            task = _normalize_task(item)
            if task is not None:
                tasks.append(task)
            if len(tasks) >= limits.max_tasks:
                break
        chosen.append(("我的混搭", "从多条路线中挑选组合的行动步骤", tasks))
    else:
        raise CocreateInputError("未知的路线选择方式")
    if not chosen or not any(tasks for _, _, tasks in chosen):
        raise CocreateInputError("至少需要一项行动步骤")
    new_id = _id_factory(id_seed)
    acts = []
    total = 0
    for title, description, tasks in chosen:
        nodes = []
        for task in tasks:
            total += 1
            if total > limits.max_tasks:
                break
            nodes.append({
                "id": new_id(),
                "title": task["title"],
                "description": description,
                "due_date": task["due_date"],
                "done": False,
                "priority": task["priority"],
                "parent_id": "",
                "requires": [],
                "kind": "main",
            })
        if nodes:
            acts.append({
                "id": new_id(),
                "title": title,
                "description": description,
                "nodes": nodes,
            })
    if not acts:
        raise CocreateInputError("至少需要一项行动步骤")
    notes = []
    for key in ROUTE_KEYS:
        route = routes.get(key)
        if not route:
            continue
        bits = [f"【{route['name']}】"]
        for field, label in (("timeline", "周期"), ("risk", "风险"), ("reversibility", "可逆性"),
                             ("fit", "适合"), ("avoid", "不宜")):
            value = _text(route.get(field), ROUTE_TEXT_LIMIT)
            if value:
                bits.append(f"{label}：{value}")
        notes.append(" ".join(bits))
    description = clean["topic"]
    if notes:
        description += "\n\n路线参考：\n" + "\n".join(notes)
    return {
        "title": clean["topic"],
        "kind": "main",
        "description": description[:DESCRIPTION_LIMIT],
        "acts": acts,
    }
