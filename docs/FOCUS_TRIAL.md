# 专注版 · 邀请制体验账号与独立数据区

专注版入口（`shilie/focus.html`）采用邀请制：每个邀请码对应一个体验账号与一份独立数据，不读写站主工作区。

## 边界与行为

- **邀请码**：随机生成，数据库只保存 SHA-256 摘要；创建或轮换时只显示一次。邀请码可设有效期、可撤销、可轮换。
- **会话**：登录成功签发独立的 HttpOnly cookie `focus_trial_session`，与站主 `workspace_session`/访问令牌完全分离。
  - `/api/focus/*` 只认体验会话；站主令牌与站主 cookie 不能访问。
  - 体验 cookie 不能访问站主 `/api/*`；`/api/focus/*` 在请求守卫中单独豁免站主鉴权，但仍经过同源 Origin 校验、请求体限制与全局限流。
- **数据隔离**：规划、心愿、日记、版本历史、私密口令元数据、会话与每日计数全部保存在独立 schema `focus_trial`。记录主键为 `(participant_id, id)`，所有查询都带 `participant_id` 约束。
- **AI 限额**：每位体验账号按北京时间自然日计数，默认每天 20 次 AI 共创调用（`FOCUS_TRIAL_DAILY_TURNS`）；用满后返回 429 且不调用模型。
- **私密区**：每个体验账号单独设置口令。口令只以 PBKDF2 派生密钥的摘要参与校验；心愿/日记正文在写入前用 AES-GCM（或依赖缺失时的兼容兜底）加密。口令遗失无法找回，只能由管理员清除账号后重发邀请。
- **专注版页面**：只提供 今日 / AI 共创 / 人生规划 / 私密区 四个入口；其他路径重定向回首页。

## 数据表（`focus_trial` schema）

| 表 | 用途 |
|---|---|
| `participants` | 体验账号、邀请码摘要、标签、到期/撤销时间 |
| `sessions` | 会话令牌摘要与到期时间 |
| `records` | 规划 / 心愿 / 日记记录，主键 `(participant_id, id)` |
| `record_versions` | 追加式版本历史 |
| `private_vaults` | 体验账号独立的私密口令校验元数据 |
| `ai_usage` | 每账号每自然日的 AI 调用次数 |

建表脚本：[`src/rag_tech_retriever/platform/focus_trial.sql`](../src/rag_tech_retriever/platform/focus_trial.sql)。
它由数据库管理员手动执行一次（应用启动不会自动执行 DDL）。应用运行账号只需该 schema 的 `USAGE` 与这些表的 DML 权限，不需要 `CREATE`。

## 相关实现

- `src/rag_tech_retriever/platform/focus_trial.py`：`FocusTrialStore`，账号/会话/每日限额/记录/口令元数据的持久化与隔离查询。
- `src/rag_tech_retriever/api/routes/focus_trial.py`：`/api/focus/*` 路由；复用既有的 AI 共创归一化与幂等保存、人生规划校验/派生状态/删除预检、私密区加密实现。
- `src/rag_tech_retriever/api/main.py`：挂载体验路由，仅对 `/api/focus/*` 调整站主鉴权的豁免条件。
- `shilie/src/api.ts`：`setApiBase()`；`shilie/src/focus/main.ts` 将入口请求前缀设为 `/api/focus/`，原工作台保持 `/api/`。
- `shilie/src/focus/FocusLogin.vue`：邀请码登录页，登录/退出时清理本机未保存的共创草稿。
- `scripts/focus_trial_admin.py`：邀请码管理 CLI。

## 邀请码管理

在已安装项目（`pip install -e ".[web]"`）并设置好 `POSTGRES_HOST / POSTGRES_PORT / POSTGRES_DB / POSTGRES_USER / POSTGRES_PASSWORD` 的环境里执行：

```bash
# 创建体验账号，输出一次邀请码（含账号 ID / 标签 / 到期时间）
python scripts/focus_trial_admin.py create --label "体验成员A" --days 14

# 列表：只显示脱敏元数据与数据数量，不含邀请码或摘要
python scripts/focus_trial_admin.py list

# 撤销并踢掉全部会话（数据保留）
python scripts/focus_trial_admin.py revoke <账号ID>

# 生成新邀请码，旧码与旧会话立即作废；--days 0 保持原到期时间
python scripts/focus_trial_admin.py rotate <账号ID> --days 14

# 彻底删除体验账号及其所有数据
python scripts/focus_trial_admin.py purge <账号ID>
```

`create` / `rotate` 打印的邀请码就是该账号的登录凭据：只私下发给对应体验者，不要提交进仓库、贴进 Issue 或放进公开日志。

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `FOCUS_TRIAL_DAILY_TURNS` | `20` | 每体验账号每自然日 AI 共创调用上限；`0` 表示不开放 AI 调用 |
| `FOCUS_TRIAL_SESSION_DAYS` | `14` | 体验会话有效期（天） |
| `FOCUS_TRIAL_LOGIN_MAX_FAILURES` | `10` | 单 IP 在限速窗口内的邀请码失败次数上限 |
| `FOCUS_TRIAL_LOGIN_WINDOW_SECONDS` | `300` | 登录失败限速窗口（秒） |

以上变量都可不配，使用默认值；详见 `.env.example` 的说明。

## 已知边界

- 登录失败限速与私密区解锁票据都保存在单 worker 进程内存中；服务重启后需重新输入私密口令解锁，多 worker 部署需要改为共享存储。
- 体验账号私密口令没有恢复机制；遗忘后由管理员 `purge` 账号并重新发邀请。
- AI 每日限额按调用次数，不按 token 计费。
- 对外部署时请配置 HTTPS 与受信任证书；仓库不包含任何生产证书、账号或连接串。
