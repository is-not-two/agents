# 专注版 · 邀请制体验账号与独立数据区

2026-12-23 上线。对外入口 **https://1.12.68.155/**（Nginx 443 → `/static/vue/focus.html#/`）。

## 目标与边界

- **邀请制**：每个邀请码对应一个体验账号；无自助注册。邀请码只在创建/轮换时输出一次，数据库只存 SHA-256 摘要。
- **独立数据区**：全部体验数据落在独立 PostgreSQL schema `focus_trial`，与站主 `workspace_records/workspace_versions`、站主私密库、工作区会话 cookie 完全分离。
- **会话隔离**：体验入口使用独立 cookie `focus_trial_session`；`/api/focus/*` 不认站主令牌/会话，站主 `/api/*` 也不认体验 cookie。
- **单入口范围**：只开放 今日 / AI 共创 / 人生规划 / 私密区；其他模块隐藏且路由回首页。
- **模型限额**：每体验账号每北京自然日 `FOCUS_TRIAL_DAILY_TURNS` 次（默认 20），原子预占；超限 429，不调用模型。
- **私密区**：每个体验账号独立口令（PBKDF2 校验 + AES-GCM 加密记录）；服务端只存口令校验元数据与密文；口令遗失无法找回，可由管理员 `purge` 整个账号。

## 数据表（`focus_trial` schema）

`participants`（邀请码摘要、标签、到期/撤销）、`sessions`（会话令牌摘要、到期）、`records`（规划/心愿/日记，主键 `(participant_id, id)`）、`record_versions`（版本历史）、`private_vaults`（体验账号私密口令元数据）、`ai_usage`（每日调用计数）。

DDL：`src/rag_tech_retriever/platform/focus_trial.sql`；由数据库管理员以 `postgres` 身份执行一次（应用启动不执行 DDL）。运行角色 `shilie_app` 只有 schema USAGE 与这 6 张表的 DML，无 CREATE/DDL。

## 服务端结构

- `src/rag_tech_retriever/platform/focus_trial.py`：`FocusTrialStore`（邀请码/会话/每日限额/记录/口令元数据），所有查询带 `participant_id` 约束。
- `src/rag_tech_retriever/api/routes/focus_trial.py`：`/api/focus/*` 路由，复用 `platform.cocreate`（真实模型调用与 payload 归一化）、`domains.life_planning`（校验/派生状态/删除预检）、`platform.private_store`（AES-GCM）。不调用 `RecordStore`，不触碰 `workspace_*` 表。
- `api/main.py`：`protect` 仅豁免 `/api/focus/*` 的站主鉴权；体验路由在内部逐请求校验体验 cookie；写请求仍经过同源 Origin 校验、请求体大小限制、全局限流。
- `shilie/src/api.ts`：新增 `setApiBase()`；`focus/main.ts` 调用 `setApiBase("/api/focus/")`，专注版复用的 CoCreate/Planning/Private 组件无需改请求路径；原工作台仍用 `/api/`。
- `shilie/src/focus/FocusLogin.vue`：邀请码输入页；登录/退出清掉本机未保存共创草稿，避免同一浏览器下一位体验者继承上一位草稿。

## 邀请码管理（在服务器 release 目录执行）

```bash
set -a; . /etc/shilie/preview.env; set +a
cd /opt/shilie/releases/preview-20261125-1745

# 创建（输出邀请码一次，含账号 ID/标签/到期时间）
.venv/bin/python scripts/focus_trial_admin.py create --label "体验01" --days 14
# 列表（只显示脱敏元数据与数据计数，不含邀请码/摘要）
.venv/bin/python scripts/focus_trial_admin.py list
# 撤销并踢掉全部会话（数据保留）
.venv/bin/python scripts/focus_trial_admin.py revoke <账号ID>
# 生成新邀请码，旧码和旧会话立即作废
.venv/bin/python scripts/focus_trial_admin.py rotate <账号ID> --days 14
# 彻底删除体验账号与全部数据（用于试用结束清理）
.venv/bin/python scripts/focus_trial_admin.py purge <账号ID>
```

注意：`create`/`rotate` 输出的邀请码就是登录凭据，保存到只有你能读的位置；不要贴到公开页面或日志。忘记码可 `rotate`，试玩结束可 `revoke` 或 `purge`。

## 环境变量（均可不配，使用默认值）

| 变量 | 默认 | 说明 |
|---|---|---|
| `FOCUS_TRIAL_DAILY_TURNS` | 20 | 每体验账号每北京自然日 AI 共创调用上限；0 表示不开放 |
| `FOCUS_TRIAL_SESSION_DAYS` | 14 | 体验会话有效期（天），登录时签发 |
| `FOCUS_TRIAL_LOGIN_MAX_FAILURES` | 10 | 单 IP 窗口内邀请码失败次数上限，超过返回 429 |
| `FOCUS_TRIAL_LOGIN_WINDOW_SECONDS` | 300 | 失败限速窗口（秒） |

## 验证与证据（2026-12-23）

- `output/focus-lite-20261222/qa-trial-api.py`：**35/35**，覆盖登录、空数据、保存幂等/409、计划列表/节点完成/预检删除、B 看不到/改不了 A、越权 401、私密问候独立设置/换票/加解密/软删/跨账号拒绝、退出后 401。证据 `qa-trial-api.json`。
- `output/focus-lite-20261222/qa-trial-browser.mjs`：**42/42**，真实 Edge 从 443 邀请码 UI 登录（含错误码提示）→ 新账号空态 → 隐藏路由回首页 → 真实模型（4.5s，给出 2 步）→ 保存 → 首页下一步 → 规划页聚焦、完成任务、添加/删除任务 → 私密区设置口令/解锁/加心愿/标完成 → 退出；B 桌面独立；A 手机 390 四页无溢出。证据 `qa-trial-browser.json` 与 `shots/trial-*.png`。
- `output/focus-lite-20261222/qa-trial-admin.py`：**13/13**，CLI create/list/revoke/rotate/purge 与真实 HTTP 联动（撤销后旧码/旧会话失效、轮换旧码失效、清除后 401）及每日 AI 次数用满 429 且不超发。证据 `qa-trial-admin.json`。
- `qa-old-8771.mjs`：**6/6**，原 8771 工作台/原版 AI 共创仍正常；站主 `/api/plans` 仍 1 条，workspace 表仍 **84 records / 213 versions**。
- 数据库复核：体验测试期间 `workspace_*` 不变；体验心愿存储为 ciphertext（无 `体验验收心愿` 明文）；清理后 `focus_trial` 所有表 0 行。
- `ci_gate.py`：ruff / OpenAPI（已更新 `docs/openapi.json` 到 250 paths，含 14 条 `/api/focus/*`）/ 前端契约 / Vue wheel 静态资源通过；纯逻辑 pytest 仍为既有的环境敏感单测失败 `test_code_workspace.py::test_shell_requires_admin_flag_and_allowlist`（355 passed / 9 skipped / 1 failed），与本轮无关。

## 已知边界

- **TLS**：443 仍复用 `Shilie Preview Local CA` 签发的 IP 证书，陌生设备浏览器会有证书警告；要彻底消除需域名 + 受信任证书。
- **真实用户尚未开始**：本轮交付了邀请制账号/独立数据与发码工具；真实试用反馈需要实际发给体验者并在之后迭代。
- **单 worker 内存态**：体验私密区解锁票据与服务端登录限速在进程内存中，重启后票据失效（重新输口令即可）。若将来开多 worker，需要换共享存储。
- **私密口令无恢复**：体验账号口令遗失只能管理员 `purge` 后重发邀请；这是加密边界的固有代价。
- **模型额度**：按账号每日 20 次默认，未按模型 token 计费；管理员可调环境变量。模型质量/不稳定性仍存在（此前记录 parallel 偶发 503），本轮未新增长期矩阵。
