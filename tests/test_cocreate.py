"""AI 共创纯逻辑：草稿归一化、锁定合并、JSON 解析、模型调用与规划草稿落库。"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.api.routes import cocreate as routes
from rag_tech_retriever.domains.life_planning import validate_plan
from rag_tech_retriever.platform import cocreate as module
from rag_tech_retriever.platform.cocreate import (
    CocreateError,
    CocreateInputError,
    Limits,
    build_chat,
    changed_fields,
    clean_locked,
    clean_messages,
    cocreate_turn,
    extract_turn,
    merge_locked,
    normalize_draft,
    plan_payload,
    plan_payload_from_parallel,
    save_attempt_record_id,
    save_attempt_seed,
)

PLAN_EMPTY = {"title": "", "kind": "main", "description": "", "tasks": []}
WISH_EMPTY = {"wishes": []}
PARALLEL_EMPTY = {"topic": "", "routes": []}
PARALLEL_DRAFT = {
    "topic": "今年转型做 AI 应用开发",
    "routes": [
        {
            "key": "steady", "name": "稳健路线", "tagline": "在职转型",
            "timeline": "6 个月", "risk": "进度慢", "reversibility": "高", "fit": "不能断收入", "avoid": "急需转行",
            "tasks": [{"title": "每晚学习 1 小时", "due_date": "2026-12-31", "priority": "p1"}],
        },
        {
            "key": "aggressive", "name": "激进路线", "tagline": "全力冲刺",
            "timeline": "3 个月", "risk": "收入中断", "reversibility": "低", "fit": "有存款", "avoid": "有家庭负担",
            "tasks": [{"title": "投递 20 份岗位", "priority": "p0"}],
        },
        {
            "key": "balanced", "name": "折中路线", "tagline": "副业验证",
            "timeline": "4 个月", "risk": "精力分散", "reversibility": "中", "fit": "想先验证", "avoid": "追求速成",
            "tasks": [{"title": "完成一个 RAG 小项目", "priority": "p2"}],
        },
    ],
}


# ── normalize_draft ────────────────────────────────────────────────────────


def test_normalize_plan_cleans_fields_and_drops_untitled_tasks():
    raw = {
        "title": "  转行做 AI 应用开发  ",
        "kind": "主线",
        "description": "想做出自己的产品",
        "tasks": [
            {"title": "完成一个 RAG 小项目", "due_date": "2026/1/5", "priority": "P1"},
            {"title": "   ", "due_date": "2026-01-01"},
            "not a task",
            {"title": "投 3 份简历", "due_date": "2026-13-40", "priority": "high"},
        ],
    }
    clean = normalize_draft("plan", raw)
    assert clean == {
        "title": "转行做 AI 应用开发",
        "kind": "main",
        "description": "想做出自己的产品",
        "tasks": [
            {"title": "完成一个 RAG 小项目", "due_date": "2026-01-05", "priority": "p1"},
            {"title": "投 3 份简历", "due_date": "", "priority": "p2"},
        ],
    }


def test_normalize_plan_keeps_previous_values_when_fields_missing():
    previous = {
        "title": "把手上的项目理清楚",
        "kind": "side",
        "description": "",
        "tasks": [{"title": "列出全部待办", "due_date": "", "priority": "p2"}],
    }
    clean = normalize_draft("plan", {"description": "先稳住节奏"}, previous)
    assert clean["title"] == "把手上的项目理清楚"
    assert clean["kind"] == "side"
    assert clean["description"] == "先稳住节奏"
    assert clean["tasks"] == previous["tasks"]

    cleared = normalize_draft("plan", {"tasks": []}, previous)
    assert cleared["tasks"] == []


def test_normalize_plan_respects_max_tasks_and_non_dict_payload():
    raw = {"tasks": [{"title": f"任务{i}"} for i in range(10)]}
    assert len(normalize_draft("plan", raw, limits=Limits(max_tasks=3))["tasks"]) == 3
    assert normalize_draft("plan", "not a dict") == PLAN_EMPTY
    assert normalize_draft("plan", {"kind": "nonsense"})["kind"] == "main"


def test_normalize_wishes_falls_back_to_default_category_and_caps_length():
    raw = {
        "wishes": [
            {"title": "去看一次极光", "category": "旅行", "price": "¥6,000 左右", "note": "冬天"},
            {"title": "学自由潜", "category": "户外运动", "price": 3000},
            {"title": "", "category": "旅行"},
            None,
        ]
    }
    clean = normalize_draft("wishes", raw)
    assert clean["wishes"] == [
        {"title": "去看一次极光", "category": "旅行", "price": "¥6,000 左右", "note": "冬天"},
        {"title": "学自由潜", "category": "心愿", "price": "3000", "note": ""},
    ]
    capped = normalize_draft(
        "wishes",
        {"wishes": [{"title": f"心愿{i}"} for i in range(6)]},
        limits=Limits(max_wishes=2),
    )
    assert [item["title"] for item in capped["wishes"]] == ["心愿0", "心愿1"]


def test_normalize_draft_rejects_unknown_template():
    with pytest.raises(CocreateInputError):
        normalize_draft("diary", {})


# ── 锁定与变更 ─────────────────────────────────────────────────────────────


def test_clean_locked_keeps_known_fields_only():
    assert clean_locked("plan", ["title", "title", "acts", 3, "tasks"]) == ["title", "tasks"]
    assert clean_locked("wishes", ["wishes", "title"]) == ["wishes"]
    assert clean_locked("wishes", "wishes") == []


def test_merge_locked_restores_manual_fields_and_reports_changes():
    incoming = {
        "title": "我手写的标题",
        "kind": "side",
        "description": "",
        "tasks": [{"title": "保留这条", "due_date": "2026-12-24", "priority": "p0"}],
    }
    base = normalize_draft("plan", incoming)
    model_draft = normalize_draft(
        "plan",
        {
            "title": "AI 想起的标题",
            "kind": "main",
            "description": "AI 写的说明",
            "tasks": [{"title": "AI 想加的任务", "priority": "p1"}],
        },
        base,
    )
    merged = merge_locked("plan", model_draft, base, ["title", "tasks"])
    assert merged["title"] == "我手写的标题"
    assert merged["tasks"] == base["tasks"]
    assert merged["kind"] == "main"
    assert merged["description"] == "AI 写的说明"
    assert changed_fields("plan", base, merged) == ["kind", "description"]


def test_merge_locked_on_wishes_keeps_manual_cards():
    incoming = {"wishes": [{"title": "手改心愿", "category": "成长", "price": "", "note": ""}]}
    base = normalize_draft("wishes", incoming)
    model_draft = normalize_draft("wishes", {"wishes": [{"title": "AI 心愿"}]}, base)
    merged = merge_locked("wishes", model_draft, base, ["wishes"])
    assert merged["wishes"] == incoming["wishes"]


# ── 模型回复解析 ───────────────────────────────────────────────────────────


def test_extract_turn_accepts_plain_and_fenced_json():
    payload = {"reply": "先聊聊你为什么想转行？", "suggestions": ["想做出自己的产品"], "draft": {"title": "转行"}}
    plain = extract_turn(json.dumps(payload, ensure_ascii=False))
    assert plain["reply"] == "先聊聊你为什么想转行？"
    assert plain["suggestions"] == ["想做出自己的产品"]
    assert plain["draft"] == {"title": "转行"}

    fenced = extract_turn("```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```")
    assert fenced == plain

    wrapped = extract_turn("好的，结果如下：\n" + json.dumps(payload, ensure_ascii=False) + "\n希望有帮助")
    assert wrapped == plain


def test_extract_turn_sanitizes_suggestions():
    raw = json.dumps(
        {
            "reply": "回应",
            "suggestions": ["去看极光", "去看极光", "  ", 5, "x" * 80, "预算 6000", "c", "d", "e"],
            "draft": {},
        },
        ensure_ascii=False,
    )
    result = extract_turn(raw)
    assert result["suggestions"][0] == "去看极光"
    assert len(result["suggestions"]) <= 4
    assert all(len(item) <= 24 for item in result["suggestions"])
    assert "5" in result["suggestions"] or len(result["suggestions"]) == 4


def test_extract_turn_falls_back_to_message_for_reply():
    result = extract_turn(json.dumps({"message": "备用回复", "draft": {}}, ensure_ascii=False))
    assert result["reply"] == "备用回复"


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "不是 JSON",
        '{"reply": "缺少草稿"}',
        '{"draft": {}}',
        '{"reply": "   ", "draft": {}}',
        '{"reply": 123, "draft": {}}',
        '{"reply": "有草稿但不是对象", "draft": []}',
    ],
)
def test_extract_turn_rejects_unusable_output(raw):
    with pytest.raises(CocreateError):
        extract_turn(raw)


# ── 对话清理与拼装 ─────────────────────────────────────────────────────────


def test_clean_messages_requires_user_last_and_bounded_history():
    good = [
        {"role": "user", "content": " 我想转行 "},
        {"role": "assistant", "content": "为什么？"},
        {"role": "user", "content": "想做产品"},
    ]
    cleaned = clean_messages(good)
    assert cleaned[0]["content"] == "我想转行"
    assert cleaned[-1] == {"role": "user", "content": "想做产品"}

    with pytest.raises(CocreateInputError):
        clean_messages([])
    with pytest.raises(CocreateInputError):
        clean_messages([{"role": "assistant", "content": "只有 AI"}])
    with pytest.raises(CocreateInputError):
        clean_messages([{"role": "system", "content": "越权"}, {"role": "user", "content": "hi"}])
    with pytest.raises(CocreateInputError):
        clean_messages([{"role": "user", "content": "   "}])
    with pytest.raises(CocreateInputError):
        clean_messages([{"role": "user", "content": "hi"}] * 4, limits=Limits(max_messages=3))


def test_build_chat_embeds_draft_locks_and_day_before_history():
    history = [{"role": "user", "content": "我想转行"}]
    chat = build_chat("系统提示", history, {"title": "转行"}, ["tasks"], today="2026-12-17")
    assert chat[0]["role"] == "system"
    system = chat[0]["content"]
    assert system.startswith("系统提示")
    assert "<current_draft>" in system and '"title": "转行"' in system
    assert "<locked_fields>" in system and '["tasks"]' in system
    assert "2026-12-17" in system
    assert "尚未保存" in system and "不得说" in system and "已记进清单" in system
    assert chat[1:] == history


# ── 模型调用 ───────────────────────────────────────────────────────────────


class _Connection:
    def __init__(self, config):
        self.config = config

    def load(self):
        return self.config


def _fake_post(captured, reply_payload, usage=None):
    def fake_post(config, body, timeout, max_chars):
        captured.update(config=config, body=body, timeout=timeout, max_chars=max_chars)
        return {
            "choices": [{"message": {"content": reply_payload}}],
            "usage": usage or {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        }

    return fake_post


def test_cocreate_turn_builds_bounded_request_and_merges(monkeypatch):
    captured = {}
    model_reply = json.dumps(
        {
            "reply": "先聊聊：你希望在多久内转成 AI 应用开发？",
            "suggestions": ["三个月内", "半年左右"],
            "draft": {
                "title": "转行 AI 应用开发",
                "kind": "main",
                "description": "想做出自己的产品",
                "tasks": [{"title": "完成一个 RAG 项目", "due_date": "2026-12-24", "priority": "p1"}],
            },
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(module, "post_chat", _fake_post(captured, model_reply))
    connection = _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"})
    result = cocreate_turn(
        connection,
        "你是规划共创助手",
        "plan",
        [{"role": "user", "content": "我想转行做 AI 应用开发"}],
        {"title": "我手写的标题", "kind": "main", "description": "", "tasks": []},
        ["title"],
        limits=Limits(max_tokens=900, timeout=20),
        today="2026-12-17",
    )
    assert result["reply"].startswith("先聊聊")
    assert "已保留你手改的规划名称" in result["reply"]
    assert result["suggestions"] == ["三个月内", "半年左右"]
    assert result["draft"]["title"] == "我手写的标题"
    assert result["draft"]["description"] == "想做出自己的产品"
    assert result["draft"]["tasks"][0]["title"] == "完成一个 RAG 项目"
    assert result["changed"] == ["description", "tasks"]
    assert result["model"] == "m"
    assert result["usage"]["total_tokens"] == 30
    body = captured["body"]
    assert body["model"] == "m"
    assert body["max_tokens"] == 900
    assert body["temperature"] == 0.4
    assert body["stream"] is False
    assert captured["timeout"] == 20
    assert body["messages"][0]["role"] == "system"
    assert "我手写的标题" in body["messages"][0]["content"]
    assert body["messages"][1] == {"role": "user", "content": "我想转行做 AI 应用开发"}


def test_cocreate_turn_requires_complete_connection(monkeypatch):
    def never_called(*args, **kwargs):  # pragma: no cover - 不应被调用
        raise AssertionError("模型未配置时不应发起请求")

    monkeypatch.setattr(module, "post_chat", never_called)
    with pytest.raises(CocreateError, match="尚未配置模型连接"):
        cocreate_turn(
            _Connection({"api_key": "", "base_url": "", "model": ""}),
            "提示词",
            "plan",
            [{"role": "user", "content": "你好"}],
            {},
            [],
        )
    with pytest.raises(CocreateError, match="未配置共创提示词"):
        cocreate_turn(
            _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"}),
            "   ",
            "plan",
            [{"role": "user", "content": "你好"}],
            {},
            [],
        )


def test_cocreate_turn_hides_provider_details_and_keeps_draft_on_error(monkeypatch):
    from rag_tech_retriever.common.provider import ProviderError

    calls = []

    def failing_post(*args, **kwargs):
        calls.append(1)
        raise ProviderError("upstream secret detail", status=500)

    monkeypatch.setattr(module, "post_chat", failing_post)
    with pytest.raises(CocreateError) as captured:
        cocreate_turn(
            _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"}),
            "提示词",
            "wishes",
            [{"role": "user", "content": "想去看极光"}],
            WISH_EMPTY,
            [],
        )
    assert "secret" not in str(captured.value)
    assert "暂时不可用" in str(captured.value)
    assert len(calls) == 2, "临时 5xx 应自动再试一次，仍失败才报错"

    monkeypatch.setattr(module, "post_chat", _fake_post({}, "这不是 JSON"))
    with pytest.raises(CocreateError, match="JSON"):
        cocreate_turn(
            _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"}),
            "提示词",
            "wishes",
            [{"role": "user", "content": "想去看极光"}],
            WISH_EMPTY,
            [],
        )


def test_cocreate_turn_does_not_retry_auth_failure(monkeypatch):
    from rag_tech_retriever.common.provider import ProviderError

    calls = []

    def unauthorized(*args, **kwargs):
        calls.append(1)
        raise ProviderError("upstream body", status=401)

    monkeypatch.setattr(module, "post_chat", unauthorized)
    with pytest.raises(CocreateError, match="鉴权失败"):
        cocreate_turn(
            _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"}),
            "提示词",
            "plan",
            [{"role": "user", "content": "你好"}],
            {},
            [],
        )
    assert len(calls) == 1


def test_extract_turn_accepts_raw_control_characters_inside_strings():
    raw = '{"reply": "第一行\n第二行\t带制表符", "draft": {"title": "换行\n标题"}}'
    result = extract_turn(raw)
    assert result["reply"] == "第一行\n第二行\t带制表符"
    assert result["draft"]["title"] == "换行\n标题"


def test_cocreate_turn_retries_once_on_unusable_reply(monkeypatch):
    replies = iter(["抱歉，我这轮没按 JSON 输出", '{"reply": "重试成功", "suggestions": [], "draft": {"title": "T"}}'])
    bodies = []

    def fake_post(config, body, timeout, max_chars):
        bodies.append(json.loads(json.dumps(body)))
        return {
            "choices": [{"message": {"content": next(replies)}}],
            "usage": {"total_tokens": 21},
        }

    monkeypatch.setattr(module, "post_chat", fake_post)
    result = cocreate_turn(
        _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"}),
        "提示词",
        "plan",
        [{"role": "user", "content": "帮我拆成三步"}],
        PLAN_EMPTY,
        [],
    )
    assert result["reply"] == "重试成功"
    assert result["draft"]["title"] == "T"
    assert result["usage"]["total_tokens"] == 21
    assert len(bodies) == 2
    first, second = bodies
    assert second["messages"][:-1] == first["messages"]
    assert second["messages"][-1] == {"role": "user", "content": module.RETRY_NOTE}


def test_cocreate_turn_gives_up_after_two_unusable_replies(monkeypatch):
    calls = []

    def always_bad(config, body, timeout, max_chars):
        calls.append(1)
        return {"choices": [{"message": {"content": "仍然不是 JSON"}}], "usage": {}}

    monkeypatch.setattr(module, "post_chat", always_bad)
    with pytest.raises(CocreateError, match="JSON"):
        cocreate_turn(
            _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"}),
            "提示词",
            "plan",
            [{"role": "user", "content": "帮我拆成三步"}],
            PLAN_EMPTY,
            [],
        )
    assert len(calls) == 2


def test_cocreate_turn_retries_transient_provider_error_once(monkeypatch):
    from rag_tech_retriever.common.provider import ProviderError

    calls = []

    def flaky(config, body, timeout, max_chars):
        calls.append(1)
        if len(calls) == 1:
            raise ProviderError("timeout", status=504)
        return {
            "choices": [{"message": {"content": '{"reply": "恢复成功", "draft": {"wishes": [{"title": "去看极光"}]}}'}}],
            "usage": {"total_tokens": 9},
        }

    monkeypatch.setattr(module, "post_chat", flaky)
    result = cocreate_turn(
        _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"}),
        "提示词",
        "wishes",
        [{"role": "user", "content": "想去看极光"}],
        WISH_EMPTY,
        [],
    )
    assert len(calls) == 2
    assert result["reply"] == "恢复成功"
    assert result["draft"]["wishes"][0]["title"] == "去看极光"


def test_cocreate_turn_wishes_updates_and_respects_locked_list(monkeypatch):
    monkeypatch.setattr(
        module,
        "post_chat",
        _fake_post(
            {},
            json.dumps(
                {
                    "reply": "记下了，预算大概多少？",
                    "suggestions": ["预算 6000 左右", "先不设预算"],
                    "draft": {
                        "wishes": [
                            {"title": "去看一次极光", "category": "旅行", "price": "6000", "note": ""},
                            {"title": "AI 自作主张加的心愿", "category": "体验"},
                        ]
                    },
                },
                ensure_ascii=False,
            ),
        ),
    )
    connection = _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"})
    unlocked = cocreate_turn(
        connection, "提示词", "wishes",
        [{"role": "user", "content": "想在冬天去看一次极光，预算 6000 左右"}],
        WISH_EMPTY, [],
    )
    assert [item["title"] for item in unlocked["draft"]["wishes"]] == ["去看一次极光", "AI 自作主张加的心愿"]
    assert unlocked["changed"] == ["wishes"]

    locked_current = {"wishes": [{"title": "我手改的心愿", "category": "生活", "price": "", "note": "备注"}]}
    locked = cocreate_turn(
        connection, "提示词", "wishes",
        [{"role": "user", "content": "继续"}],
        locked_current, ["wishes"],
    )
    assert locked["draft"]["wishes"] == locked_current["wishes"]
    assert locked["changed"] == []
    assert locked["reply"].startswith("记下了，预算大概多少？")
    assert "已保留你手改的心愿清单" in locked["reply"]


def test_cocreate_turn_does_not_add_lock_note_when_model_respects_lock(monkeypatch):
    monkeypatch.setattr(
        module,
        "post_chat",
        _fake_post(
            {},
            json.dumps(
                {
                    "reply": "好的，继续说说第二件。",
                    "suggestions": [],
                    "draft": {
                        "title": "我手写的标题",
                        "kind": "main",
                        "description": "AI 补充的说明",
                        "tasks": [],
                    },
                },
                ensure_ascii=False,
            ),
        ),
    )
    result = cocreate_turn(
        _Connection({"api_key": "k", "base_url": "https://api.example.com", "model": "m"}),
        "提示词", "plan",
        [{"role": "user", "content": "继续"}],
        {"title": "我手写的标题", "kind": "main", "description": "", "tasks": []},
        ["title"],
    )
    assert result["reply"] == "好的，继续说说第二件。"
    assert result["draft"]["title"] == "我手写的标题"
    assert result["changed"] == ["description"]


# ── 规划草稿 → 规划文档 ────────────────────────────────────────────────────


def test_plan_payload_passes_existing_validation_and_keeps_task_fields():
    draft = {
        "title": "转行 AI 应用开发",
        "kind": "main",
        "description": "想做出自己的产品",
        "tasks": [
            {"title": "完成一个 RAG 项目", "due_date": "2026-12-24", "priority": "p1"},
            {"title": "投 3 份简历", "due_date": "", "priority": "p2"},
        ],
    }
    payload = plan_payload(draft)
    validated = validate_plan(payload)
    assert validated["title"] == "转行 AI 应用开发"
    assert validated["kind"] == "main"
    nodes = validated["acts"][0]["nodes"]
    assert [node["title"] for node in nodes] == ["完成一个 RAG 项目", "投 3 份简历"]
    assert nodes[0]["due_date"] == "2026-12-24" and nodes[0]["priority"] == "p1"
    assert nodes[0]["kind"] == "main" and nodes[1]["kind"] == "main"
    assert all(node["done"] is False and node["requires"] == [] for node in nodes)
    assert len({payload["acts"][0]["id"], *[node["id"] for node in nodes]}) == 3


def test_plan_payload_side_plan_uses_side_nodes():
    validated = validate_plan(
        plan_payload({"title": "侧边项目", "kind": "side", "tasks": [{"title": "写 README"}]})
    )
    assert validated["kind"] == "side"
    assert validated["acts"][0]["nodes"][0]["kind"] == "side"


@pytest.mark.parametrize(
    ("draft", "message"),
    [
        ({"title": "  ", "tasks": [{"title": "x"}]}, "请填写规划名称"),
        ({"title": "有标题", "tasks": []}, "至少需要一项行动步骤"),
        ({"title": "有标题", "tasks": [{"title": "  "}]}, "至少需要一项行动步骤"),
    ],
)
def test_plan_payload_requires_title_and_a_named_task(draft, message):
    with pytest.raises(CocreateInputError, match=message):
        plan_payload(draft)


def test_prompt_config_has_all_cocreate_templates():
    from rag_tech_retriever.common.config_loader import PROJECT_ROOT, ConfigLoader

    prompts = ConfigLoader(PROJECT_ROOT / "config" / "prompts.yaml")
    plan = str(prompts.get("cocreate.plan", ""))
    wishes = str(prompts.get("cocreate.wishes", ""))
    parallel = str(prompts.get("cocreate.parallel", ""))
    assert "JSON" in plan and "locked_fields" in plan
    assert "JSON" in wishes and "wishes" in wishes
    assert "JSON" in parallel and "平行人生" in parallel
    assert len({plan, wishes, parallel}) == 3


def test_parallel_budget_config_and_default_match_6144():
    from rag_tech_retriever.common.config_loader import PROJECT_ROOT, ConfigLoader

    web = ConfigLoader(PROJECT_ROOT / "config" / "web.yaml")
    assert int(web.get("web.cocreate.parallel_max_tokens")) == 6144
    assert int(web.get("web.cocreate.max_tokens")) == 2048
    assert Limits().max_tokens == 2048
    assert Limits().parallel_max_tokens == 6144
    parallel = str(ConfigLoader(PROJECT_ROOT / "config" / "prompts.yaml").get("cocreate.parallel", ""))
    assert "不得出现第 7 条" in parallel and "reply 控制在 180 字内" in parallel


# ── 平行人生沙盒 ───────────────────────────────────────────────────────────


def test_normalize_parallel_keeps_three_distinct_routes():
    clean = normalize_draft("parallel", PARALLEL_DRAFT)
    assert clean["topic"] == "今年转型做 AI 应用开发"
    assert [route["key"] for route in clean["routes"]] == ["steady", "aggressive", "balanced"]
    assert all(len(route["tasks"]) == 1 for route in clean["routes"])
    assert clean["routes"][0]["reversibility"] == "高"


def test_normalize_parallel_drops_duplicate_keys_and_unnamed_routes():
    raw = {
        "topic": "目标",
        "routes": [
            {"key": "steady", "name": "A"},
            {"key": "steady", "name": "重复"},
            {"name": ""},
            {"key": "balanced", "name": "B", "tasks": [{"title": "做一件"}]},
        ],
    }
    clean = normalize_draft("parallel", raw)
    assert [route["name"] for route in clean["routes"]] == ["A", "B"]


def test_normalize_parallel_infers_keys_from_names_and_fills_missing():
    raw = {
        "topic": "目标",
        "routes": [
            {"key": "稳健", "name": "保守路线", "tasks": [{"title": "a"}]},
            {"name": "全力冲刺路线", "tasks": [{"title": "b"}]},
            {"name": "折中验证路线", "tasks": [{"title": "c"}]},
        ],
    }
    clean = normalize_draft("parallel", raw)
    assert [route["key"] for route in clean["routes"]] == ["steady", "aggressive", "balanced"]

    unkeyed = {
        "topic": "目标",
        "routes": [
            {"name": "路线甲", "tasks": [{"title": "a"}]},
            {"name": "路线乙", "tasks": [{"title": "b"}]},
            {"name": "路线丙", "tasks": [{"title": "c"}]},
        ],
    }
    filled = normalize_draft("parallel", unkeyed)
    assert [route["key"] for route in filled["routes"]] == ["steady", "aggressive", "balanced"]
    payload = plan_payload_from_parallel(filled, {"mode": "single", "key": "aggressive"})
    assert validate_plan(payload)["acts"][0]["title"] == "路线乙"


def test_normalize_parallel_caps_each_route_at_six_tasks():
    raw = {
        "topic": "硬上限验证",
        "routes": [
            {
                "key": "steady",
                "name": "稳健路线",
                "tasks": [{"title": f"步骤 {i}", "priority": "p1"} for i in range(1, 9)],
            },
            {
                "key": "aggressive",
                "name": "激进路线",
                "tasks": [{"title": f"冲刺 {i}", "priority": "p0"} for i in range(1, 8)],
            },
            {
                "key": "balanced",
                "name": "折中路线",
                "tasks": [{"title": f"平衡 {i}", "priority": "p2"} for i in range(1, 7)],
            },
        ],
    }
    clean = normalize_draft("parallel", raw)
    assert [len(route["tasks"]) for route in clean["routes"]] == [6, 6, 6]
    assert [task["title"] for task in clean["routes"][0]["tasks"]] == [f"步骤 {i}" for i in range(1, 7)]
    assert [task["title"] for task in clean["routes"][1]["tasks"]] == [f"冲刺 {i}" for i in range(1, 7)]
    assert module.MAX_ROUTE_TASKS == 6


def test_parallel_turn_trims_model_extra_tasks_and_logs_without_content(monkeypatch, caplog):
    draft = deepcopy(PARALLEL_DRAFT)
    draft["routes"][0]["tasks"] = [{"title": f"验证步骤 {i}", "priority": "p1"} for i in range(1, 9)]
    draft["routes"][1]["tasks"] = [{"title": f"冲刺步骤 {i}", "priority": "p0"} for i in range(1, 8)]

    def fake_post(config, body, timeout, max_chars):
        return {
            "choices": [{
                "finish_reason": "stop",
                "message": {"content": json.dumps({
                    "reply": "三条路线已生成。", "suggestions": ["选稳健", "选激进"], "draft": draft,
                }, ensure_ascii=False)},
            }],
            "usage": {"total_tokens": 40},
        }

    monkeypatch.setattr(module, "post_chat", fake_post)
    with caplog.at_level("WARNING", logger="shilie.cocreate"):
        result = cocreate_turn(
            _Connection({"api_key": "k", "base_url": "https://api", "model": "m"}),
            "你是平行人生沙盒助手", "parallel", [{"role": "user", "content": "帮我规划"}],
            PARALLEL_EMPTY, [], limits=Limits(parallel_max_tokens=6144, parallel_timeout=100),
        )
    assert [len(route["tasks"]) for route in result["draft"]["routes"]] == [6, 6, 1]
    assert result["draft"]["routes"][0]["tasks"][-1]["title"] == "验证步骤 6"
    assert any("routes_over=2" in record.getMessage() and "kept=[6, 6, 1]" in record.getMessage()
               for record in caplog.records)
    assert all("验证步骤" not in record.getMessage() and "冲刺步骤" not in record.getMessage()
               for record in caplog.records)


def test_parallel_commit_single_route_becomes_one_stage():
    payload = plan_payload_from_parallel(PARALLEL_DRAFT, {"mode": "single", "key": "aggressive"})
    validated = validate_plan(payload)
    assert validated["title"] == "今年转型做 AI 应用开发"
    assert [act["title"] for act in validated["acts"]] == ["激进路线"]
    assert validated["acts"][0]["nodes"][0]["description"] == "全力冲刺"
    assert "【稳健路线】" in validated["description"]
    assert "可逆性：低" in validated["description"]


def test_parallel_commit_mix_uses_custom_tasks_as_one_stage():
    payload = plan_payload_from_parallel(
        PARALLEL_DRAFT,
        {
            "mode": "custom",
            "tasks": [
                {"title": "完成 RAG 小项目", "priority": "p1"},
                {"title": "投递 20 份岗位", "priority": "p0"},
            ],
        },
    )
    validated = validate_plan(payload)
    assert [act["title"] for act in validated["acts"]] == ["我的混搭"]
    assert [node["title"] for node in validated["acts"][0]["nodes"]] == [
        "完成 RAG 小项目", "投递 20 份岗位",
    ]


@pytest.mark.parametrize(
    ("draft", "selection", "message"),
    [
        (PARALLEL_EMPTY, {"mode": "single", "key": "steady"}, "请填写目标主题"),
        (PARALLEL_DRAFT, {"mode": "single", "key": "unknown"}, "所选路线不存在"),
        (PARALLEL_DRAFT, {"mode": "mix", "keys": []}, "请至少选择一条路线"),
        (PARALLEL_DRAFT, {"mode": "custom", "tasks": []}, "至少需要一项行动步骤"),
        (PARALLEL_DRAFT, {"mode": "unknown"}, "未知的路线选择方式"),
    ],
)
def test_parallel_commit_rejects_invalid_input(draft, selection, message):
    with pytest.raises(CocreateInputError, match=message):
        plan_payload_from_parallel(draft, selection)


def test_parallel_turn_uses_larger_token_budget(monkeypatch):
    bodies = []
    timeouts = []

    def fake_post(config, body, timeout, max_chars):
        bodies.append(body)
        timeouts.append(timeout)
        return {
            "choices": [{"message": {"content": json.dumps({
                "reply": "三条路线已生成。",
                "suggestions": ["选稳健", "选激进", "再调整"],
                "draft": PARALLEL_DRAFT,
            }, ensure_ascii=False)}}],
            "usage": {"total_tokens": 40},
        }

    monkeypatch.setattr(module, "post_chat", fake_post)
    connection = _Connection({"api_key": "k", "base_url": "https://api", "model": "m"})
    result = cocreate_turn(
        connection,
        "你是平行人生沙盒助手",
        "parallel",
        [{"role": "user", "content": "我想转行"}],
        PARALLEL_EMPTY,
        [],
        limits=Limits(max_tokens=2048, parallel_max_tokens=6144, timeout=40, parallel_timeout=100),
    )
    assert result["draft"]["routes"][0]["name"] == "稳健路线"
    assert bodies[0]["max_tokens"] == 6144
    assert timeouts[0] == 100


def test_plan_turn_keeps_original_timeout(monkeypatch):
    captured = []

    def fake_post(config, body, timeout, max_chars):
        captured.append(timeout)
        return {
            "choices": [{"message": {"content": json.dumps({"reply": "好", "draft": {}}, ensure_ascii=False)}}],
            "usage": {},
        }

    monkeypatch.setattr(module, "post_chat", fake_post)
    cocreate_turn(
        _Connection({"api_key": "k", "base_url": "https://api", "model": "m"}),
        "提示词",
        "plan",
        [{"role": "user", "content": "你好"}],
        PLAN_EMPTY,
        [],
        limits=Limits(timeout=40, parallel_timeout=100),
    )
    assert captured[0] == 40


# ── 保存幂等：确定性 ID、历史原样重放、同键不同内容拒绝 ───────────────────

READY_PLAN = {
    "title": "两周整理作品集",
    "kind": "main",
    "description": "",
    "tasks": [
        {"title": "列出可展示的三个项目", "due_date": "", "priority": "p0"},
        {"title": "补一段项目结果说明", "due_date": "2027-01-05", "priority": "p1"},
    ],
}
SAVE_KEY = "12345678-1234-4234-8234-123456789abc"


def test_plan_and_parallel_payload_ids_deterministic_only_with_seed():
    seed = save_attempt_seed("plan", SAVE_KEY)
    first = plan_payload(READY_PLAN, id_seed=seed)
    second = plan_payload(READY_PLAN, id_seed=seed)
    other = plan_payload(READY_PLAN, id_seed=save_attempt_seed("plan", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"))
    plain_a = plan_payload(READY_PLAN)
    plain_b = plan_payload(READY_PLAN)
    assert first == second
    assert validate_plan(first) == validate_plan(second)
    assert first["acts"][0]["id"] != other["acts"][0]["id"]
    assert first["acts"][0]["nodes"][0]["id"] != other["acts"][0]["nodes"][0]["id"]
    assert plain_a["acts"][0]["id"] != plain_b["acts"][0]["id"]

    selection = {"mode": "single", "key": "steady"}
    pseed = save_attempt_seed("parallel", SAVE_KEY)
    pfirst = plan_payload_from_parallel(PARALLEL_DRAFT, selection, id_seed=pseed)
    psecond = plan_payload_from_parallel(PARALLEL_DRAFT, selection, id_seed=pseed)
    assert pfirst == psecond
    assert validate_plan(pfirst) == validate_plan(psecond)
    assert pfirst["acts"][0]["id"] != first["acts"][0]["id"]
    assert save_attempt_record_id(pseed) != save_attempt_record_id(seed)


def test_save_attempt_seed_normalizes_uuid_and_rejects_junk():
    assert save_attempt_seed("plan", " " + SAVE_KEY.upper() + " ") == f"plan:{SAVE_KEY}"
    assert save_attempt_seed("plan", "") == ""
    for bad in ("not-a-key", "12345678-1234-4234-8234-123456789ab", "../same-record"):
        with pytest.raises(CocreateInputError, match="保存请求键格式无效"):
            save_attempt_seed("plan", bad)
    with pytest.raises(CocreateInputError, match="保存请求键格式无效"):
        save_attempt_seed("wishes", SAVE_KEY)


class _OnceStore:
    """内存记录店：保留首次版本，支持故意“后来被改过”的并发/后续编辑重放测试。"""

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.versions: dict[str, list[dict]] = {}
        self.save_calls = 0

    def _snapshot(self, row):
        return deepcopy(row)

    def save(self, kind, data, record_id=None, version=None):
        self.save_calls += 1
        row = {"id": record_id or f"legacy-{self.save_calls}", "kind": kind, "version": 1, "data": deepcopy(data)}
        self.rows[row["id"]] = row
        self.versions[row["id"]] = [self._snapshot(row)]
        return self._snapshot(row)

    def save_once(self, kind, data, record_id):
        if record_id in self.rows:
            return self._snapshot(self.rows[record_id]), False
        return self.save(kind, data, record_id=record_id), True

    def history(self, record_id):
        return list(reversed(self.versions.get(record_id, [])))


def _client(store):
    context = SimpleNamespace(
        settings=SimpleNamespace(settings_path=Path(__file__).resolve().parents[1] / "config/settings.yaml"),
        store=store, config={},
    )
    app = FastAPI()
    app.include_router(routes.create_router(context))
    return TestClient(app)


def test_plan_commit_replays_same_key_after_lost_response_even_if_record_later_edited():
    store = _OnceStore()
    with _client(store) as client:
        payload = {"draft": READY_PLAN, "request_key": SAVE_KEY}
        first = client.post("/api/cocreate/plans", json=payload)
        assert first.status_code == 201
        assert first.json()["replayed"] is False
        record_id = first.json()["id"]
        assert store.save_calls == 1
        # 保存成功后被用户手改：当前行变了，但原始请求的版本 1 永远可证明首次结果。
        store.rows[record_id]["version"] = 2
        store.rows[record_id]["data"]["title"] = "后来手改过"
        store.rows[record_id]["data"]["acts"][0]["title"] = "后来加的阶段"
        replay = client.post("/api/cocreate/plans", json=payload)
        assert replay.status_code == 200
        body = replay.json()
        assert body == {"id": record_id, "version": 1, "title": READY_PLAN["title"], "replayed": True}
        assert len(store.rows) == 1 and store.save_calls == 1
        assert len(store.versions[record_id]) == 1
        assert store.rows[record_id]["data"]["title"] == "后来手改过"


def test_same_save_key_with_changed_draft_is_rejected_without_writing():
    store = _OnceStore()
    with _client(store) as client:
        first = client.post("/api/cocreate/plans", json={"draft": READY_PLAN, "request_key": SAVE_KEY})
        assert first.status_code == 201
        changed = deepcopy(READY_PLAN)
        changed["title"] = "同一个键却换了内容"
        conflict = client.post("/api/cocreate/plans", json={"draft": changed, "request_key": SAVE_KEY})
        assert conflict.status_code == 409
        assert "没有新建记录" in conflict.json()["detail"]
        assert len(store.rows) == 1 and store.save_calls == 1
        assert store.rows[first.json()["id"]]["data"]["title"] == READY_PLAN["title"]


def test_parallel_commit_replays_same_key_and_legacy_without_key_still_saves():
    store = _OnceStore()
    with _client(store) as client:
        body = {"draft": PARALLEL_DRAFT, "selection": {"mode": "single", "key": "steady"}, "request_key": SAVE_KEY}
        first = client.post("/api/cocreate/parallel/plans", json=body)
        replay = client.post("/api/cocreate/parallel/plans", json=body)
        assert first.status_code == 201 and first.json()["replayed"] is False
        assert replay.status_code == 200 and replay.json()["replayed"] is True
        assert replay.json()["id"] == first.json()["id"] and store.save_calls == 1

        legacy_a = client.post("/api/cocreate/plans", json={"draft": READY_PLAN})
        legacy_b = client.post("/api/cocreate/plans", json={"draft": READY_PLAN})
        assert legacy_a.status_code == legacy_b.status_code == 201
        assert legacy_a.json()["replayed"] is False
        assert legacy_a.json()["id"] != legacy_b.json()["id"]
        assert store.save_calls == 3


def test_invalid_save_key_returns_400_before_validation_or_writes():
    store = _OnceStore()
    with _client(store) as client:
        for path, body in (
            ("/api/cocreate/plans", {"draft": READY_PLAN, "request_key": "bad-key"}),
            ("/api/cocreate/parallel/plans", {
                "draft": PARALLEL_DRAFT, "selection": {"mode": "single", "key": "steady"}, "request_key": "'; drop",
            }),
        ):
            response = client.post(path, json=body)
            assert response.status_code == 400
            assert "保存请求键格式无效" in response.json()["detail"]
        assert not store.rows and store.save_calls == 0
