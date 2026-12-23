# 时列 Shilie

[![CI](https://github.com/is-not-two/agents/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/is-not-two/agents/actions/workflows/ci.yml)

> 把想做的事，聊成今天就能开始的一步。

时列是一个**个人知识与行动工作台**：用 AI 共创把模糊的想法变成可编辑、可执行的计划，用人生规划跟踪每一步，用独立的私密区保存心愿与日记。项目从技术文档 RAG 检索起步，现已演进为 FastAPI + PostgreSQL/pgvector + Vue 3 的完整工作台。

开源后当前聚焦 **专注版（Focus Edition）**：只保留「AI 共创 → 保存规划 → 执行步骤 → 私密记录」这一条闭环；其他模块仍在收敛中，欢迎围绕这条主线提 Issue 与 PR。

![专注版首页（全新体验账号空态）](docs/assets/focus-home.png)

## 目前能做什么

- **AI 共创**：说清一个方向，AI 给出可手改的初步计划、心愿清单或三条平行人生路线；手改过的字段会被锁定，草稿只有用户确认后才会保存，失败不污染草稿。
- **人生规划**：主线/支线 → 阶段 → 步骤，支持前置依赖、解锁态派生、完成标记、删除范围预检与乐观锁版本历史。
- **私密区**：心愿与日记独立口令校验，内容在落库前用 AES-GCM 加密；口令遗失无法找回。
- **邀请制体验账号**：每个邀请码对应一个独立体验账号与独立 `focus_trial` 数据区，与站主工作区完全隔离；支持每日 AI 次数限额、撤销、轮换邀请码、清除体验数据。
- **完整工作台（持续整理中）**：知识库、求职流水线、学习复习、Agent 技能/工作流、MCP 端点、邀请制社区等。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.10+、FastAPI、Pydantic v2、psycopg2 |
| 数据 | PostgreSQL 16 + pgvector；JSONB 记录 + 追加式版本历史；独立 `focus_trial` schema |
| 前端 | Vue 3、TypeScript、Vite、Pinia、vue-router、lucide-vue-next |
| 模型 | OpenAI 兼容接口（可接 DeepSeek 等）；RAG 可选 `bge-base-zh-v1.5` + `bge-reranker-base` |
| 协议/编排 | 官方 MCP Python SDK 2.x（Streamable HTTP）；LangGraph/自定义工作流运行器 |
| 质量 | pytest、ruff、OpenAPI 快照契约、前端 API 契约扫描、Edge/Playwright 浏览器验收 |

## 快速体验（无需后端）

前端自带演示模式，使用内存里的合成数据，不连接后端，也不需要任何密钥：

```bash
cd shilie
npm ci
npm run dev:demo -- --port 5174 --strictPort
```

打开 <http://127.0.0.1:5174/>，点「进入演示」。演示数据刷新即消失，请勿放入真实私密内容。

构建生产静态资源：

```bash
npm --prefix shilie run build
```

## 本地开发后端

后端依赖 PostgreSQL 16 + pgvector，仓库不包含生产数据与任何密钥。

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -e ".[web,dev]"
cp .env.example .env   # 填 POSTGRES_*；需要真实 AI 共创时再配 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL
```

数据库结构与迁移：

- 工作台表：见 `docs/NATIVE_SCHEMA.md` 与 `scripts/workspace_schema.py`（默认只做只读 `check`，迁移需要管理员显式确认）。
- 专注版体验账号：由数据库管理员执行 `src/rag_tech_retriever/platform/focus_trial.sql`；邀请码、限额与运维说明见 [docs/FOCUS_TRIAL.md](docs/FOCUS_TRIAL.md)。
- 启动：`python scripts/v2e_start_api.py`（默认监听 `127.0.0.1:8770`，端口与鉴权从 `config/web.yaml` 与环境变量读取）。

> 提醒：当前后端完整启动仍涉及若干历史迁移与配置，适合有一定 PostgreSQL 经验的贡献者。只想先熟悉前端或参与逻辑开发，建议从前端演示和纯逻辑测试开始。

## 测试与门禁

测试统一放在 `tests/`，不依赖数据库的纯逻辑用例可直接运行：

```bash
python -m pytest -q tests/test_cocreate.py tests/test_auth_module.py tests/test_frontend_contract.py
python -m ruff check src scripts tests
```

仓库自带的只读门禁（不启动服务、不写库、不依赖 Docker）：

```bash
python scripts/ci_gate.py
```

它覆盖 ruff、OpenAPI 快照、前端 API 契约、Vue wheel 静态资源与纯逻辑测试子集。数据库/浏览器集成回归需要独立的 PostgreSQL 与 Playwright 环境，尚未作为公开一键流程提供；欢迎帮助改进。

## 目录概览

```text
src/rag_tech_retriever/   后端：api、agent、platform、domains、common、rag
shilie/                   前端唯一源码入口（Vue 3 + Vite + TypeScript）
config/                   yaml/json 配置（不含密钥）
scripts/                  构建、门禁、迁移与邀请码管理工具
tests/                    pytest 用例
docs/                     架构、专注版体验账号与数据库说明
```

## 参与贡献

欢迎 Issue、设计讨论与 PR：

- 先读 [CONTRIBUTING.md](CONTRIBUTING.md)；
- 可先从 `good first issue`、小 bug、文档与测试改进入手；
- 提交前请确认**没有提交密钥、真实服务器地址、个人账号、邀请码或私有数据**；
- 参与本项目即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)；
- 安全问题请按 [SECURITY.md](SECURITY.md) 私下报告，不要公开提 Issue。

## 许可证

[MIT License](LICENSE) © 2026 Shilie contributors。

`shilie/admin/` 等带独立 LICENSE 的第三方/衍生目录，其许可优先于根目录许可。
