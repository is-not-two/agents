# 权限矩阵（Authz Matrix）· v1

> 状态：草案，待拍板。落地位置建议 `docs/authz/matrix.md` + `tests/test_authz_matrix.py` 同源。
> 依据：现有 `community` 角色（owner / moderator / member）+ `member_audit` 硬规则 + 求助协作状态机。
> 角色模板参考：GitHub Organization roles、Notion workspace roles、Linear Admin/Member/Guest。

---

## 1. 角色定义（4 个，先定系统预置）

| 角色 | 定位 | 典型人 | 说明 |
|---|---|---|---|
| `owner` | 组织所有者 | 你 / 客户方负责人 | 唯一不可被停用、不可被降级的角色；至少保留 1 名 |
| `admin` | 组织管理员 | 客户的 IT / 运营负责人 | 管成员、管配置、管集成；**不能改 owner，不能自审** |
| `moderator` | 内容审核员 | 社区运营 | 审核内容、处理求助、停用违规成员；**不能改角色、不能碰管理员** |
| `member` | 普通成员 | 全体用户 | 只能管自己的内容；无后台入口 |

自定义角色（v2 再开）：`billing`（只看账单）、`auditor`（只读审计 + 导出）。

---

## 2. 权限点（20 个，按域分组）

命名规则：`资源:动作[:限定]`，全小写，冒号分隔。**前端只判断权限点，不判断角色名。**

### 组织与成员（10）
| # | 权限点 | 中文 | 说明 |
|---|---|---|---|
| 1 | `org:read` | 看组织信息 | 名称、空间、成员规模 |
| 2 | `org:update` | 改组织设置 | 名称、默认空间、可见性策略 |
| 3 | `member:read` | 看成员列表 | 姓名/邮箱/角色/状态/会话数 |
| 4 | `member:invite` | 邀请成员 | 发邀请、撤销邀请、批量导入 |
| 5 | `member:suspend` | 停用成员 | 立即删会话 |
| 6 | `member:restore` | 恢复成员 | 从 suspended 回 active |
| 7 | `member:role:assign` | 分配角色 | 含降级；触发删会话 |
| 8 | `member:session:revoke` | 踢下线 | 强制失效全部会话 |
| 9 | `member:export` | 导出成员 | CSV，含审计记录 |
| 10 | `space:manage` | 管空间 | 建/归档空间、分配成员 |

### 内容与治理（7）
| # | 权限点 | 中文 | 说明 |
|---|---|---|---|
| 11 | `content:read_all` | 看全部内容 | 含未公开草稿、他人私有求助 |
| 12 | `content:moderate` | 处理内容 | 隐藏、关闭、删除、置顶 |
| 13 | `question:review` | 审核提问 | 草稿 → 公开 |
| 14 | `help:review` | 审核求助 | 草稿 → 公开 |
| 15 | `help:assign` | 选定帮助者 | 从申请里选人、冻结约定 |
| 16 | `attachment:release` | 附件放行 | clean / quarantined 判定 |
| 17 | `abuse:handle` | 处置滥用 | 举报、限流、封禁 |

### 合规与平台（3）
| # | 权限点 | 中文 | 说明 |
|---|---|---|---|
| 18 | `audit:read` | 查看审计 | 全部治理留痕 |
| 19 | `audit:export` | 导出审计 | JSONL/CSV，动作本身入审计 |
| 20 | `settings:write` | 改系统设置 | 限流、采样、通知、集成密钥 |

> 计费与 SSO 放 v2：`billing:manage`、`integration:sso`、`apikey:manage`。**先不放进 v1，避免 20 个权限点还没跑通就扩到 30 个。**

---

## 3. 矩阵（权限点 × 角色）

图例：✅ 允许 · ❌ 拒绝 · 🔸 有条件（见 §4） · — 不适用

| # | 权限点 | owner | admin | moderator | member |
|---|---|---|---|---|---|
| 1 | `org:read` | ✅ | ✅ | ✅ | ✅ |
| 2 | `org:update` | ✅ | ✅ | ❌ | ❌ |
| 3 | `member:read` | ✅ | ✅ | 🔸 仅本空间 | ❌ |
| 4 | `member:invite` | ✅ | ✅ | ❌ | ❌ |
| 5 | `member:suspend` | ✅ | ✅ | 🔸 仅 member 角色 | ❌ |
| 6 | `member:restore` | ✅ | ✅ | 🔸 仅 member 角色 | ❌ |
| 7 | `member:role:assign` | ✅ | 🔸 不可授 owner/admin | ❌ | ❌ |
| 8 | `member:session:revoke` | ✅ | ✅ | 🔸 仅 member 角色 | ❌ |
| 9 | `member:export` | ✅ | ✅ | ❌ | ❌ |
| 10 | `space:manage` | ✅ | ✅ | ❌ | ❌ |
| 11 | `content:read_all` | ✅ | ✅ | ✅ | ❌ |
| 12 | `content:moderate` | ✅ | ✅ | ✅ | ❌ |
| 13 | `question:review` | ✅ | ✅ | ✅ | ❌ |
| 14 | `help:review` | ✅ | ✅ | ✅ | ❌ |
| 15 | `help:assign` | ✅ | ✅ | ✅ | ❌ |
| 16 | `attachment:release` | ✅ | ✅ | 🔸 仅 clean → quarantine | ❌ |
| 17 | `abuse:handle` | ✅ | ✅ | ✅ | ❌ |
| 18 | `audit:read` | ✅ | ✅ | ✅ | ❌ |
| 19 | `audit:export` | ✅ | ✅ | ❌ | ❌ |
| 20 | `settings:write` | ✅ | ✅ | ❌ | ❌ |

统计：owner 20/20 · admin 20/20（受限） · moderator 11 允许 + 5 有条件 · member 1。

---

## 4. 条件规则（后端硬约束，前端只做体验）

这些**不写进矩阵**，因为它们与“谁”无关，是对象级不变量。后端 SQL 函数兜底，前端提前禁用按钮并写原因。

| 规则 | 触发条件 | 期望结果 | 前端表现 |
|---|---|---|---|
| R1 不能治理自己 | 目标 = 当前登录成员 | 403 `self_governance` | 该行按钮禁用，title「不能治理自己」 |
| R2 owner 永不是目标 | 目标角色 = owner | 403 `owner_protected` | 行内所有治理按钮禁用 |
| R3 最后一名管理员 | 目标是最后一个在岗 admin | 409 `last_admin` | 禁用 + 「最后一名在岗管理员」 |
| R4 不能提权超过自己 | admin 授 owner/admin | 403 `privilege_escalation` | 角色下拉只列 ≤ 自己的角色 |
| R5 不能审核自己的内容 | 作者 = 审核员 | 403 `self_review` | 审核按钮禁用 + 提示 |
| R6 跨空间不可见 | 资源 `space_id` ∉ 我的空间 | 404（不 403） | 列表里不出现 |
| R7 停用即删会话 | suspend / 降级 / revoke | 会话立即失效 | 确认框写明「将删除其 N 个会话」 |
| R8 全部治理动作入审计 | 任意 ✅/🔸 动作 | `member_audit` 追加 | 操作后提示「已记入审计」 |

---

## 5. 服务端判定顺序（三层，缺一不可）

```
1) capability   角色是否拥有该权限点          → 403 capability_denied
2) resource     对象是否在我的空间 / 我是否当事人 → 404（不泄露存在性）
3) invariant    §4 的 R1–R8                  → 403 / 409，带具体 code
```

超管（跨租户平台运营）**不走这张表**，独立 `platform:*` 命名空间，且与租户数据物理隔离。

---

## 6. 前端契约（`GET /api/me` 返回）

```json
{
  "member": { "id": "m_01", "name": "luojiee", "tenant": "t_demo", "spaces": ["s_dev", "s_ops"] },
  "roles": ["owner"],
  "capabilities": ["org:read", "org:update", "member:read", "member:invite", "member:suspend",
                   "member:restore", "member:role:assign", "member:session:revoke", "member:export",
                   "space:manage", "content:read_all", "content:moderate", "question:review",
                   "help:review", "help:assign", "attachment:release", "abuse:handle",
                   "audit:read", "audit:export", "settings:write"],
  "limits": { "role_ceiling": "owner", "space_scope": "all" }
}
```

前端只用 `capabilities` 做显隐；`limits` 用于「不能提权超过自己」的下拉过滤。

---

## 7. 测试同源（矩阵即用例）

`tests/test_authz_matrix.py` 直接读这张表生成用例，禁止两处各写一遍：

```python
# 从 md 表格解析，或从本文件同目录的 matrix.json 读
CASES = load_matrix("docs/authz/matrix.md")   # [(perm, role, expect_allowed, condition)]
```

判定口径：

| 场景 | 期望状态码 |
|---|---|
| 有权限 + 合法对象 | 200/201 |
| 无权限 | 403 + `capability_denied` |
| 对象不可见 | 404 |
| 触发 R1–R5 | 403/409 + 对应 code |
| 同 request_id 重放 | 200 + `replayed: true` |
| expected_version 过期 | 409 + `version_conflict` |

---

## 8. 变更流程

1. 新增动作 → 先在本表加权限点（改 md + matrix.json）
2. 跑 `pytest tests/test_authz_matrix.py`（未实现的权限点会 fail，成为 TODO 清单）
3. 同步前端 `<Can>` 使用处 + 菜单过滤
4. 记录到 DESIGN.md（决策 + 依据）

**边界**：本表只管“能不能”，不管“能不能撤销”。审批流（双人复核）属 v2，届时在 `member:suspend` / `member:role:assign` 上加 `requires_approval: true`。

---

## 9. 实现状态（2026-12-08 核对真实端点）

本表是**目标态规格**（4 档角色、20 个权限点）。线上真实能力如下，读表时按这张对照，别把规格当现状：

| 权限点 | 真实端点 | 状态 |
|---|---|---|
| `member:read` | `GET /api/community/admin/members` | ✅ 已实现（`community.member_admin_page`，排除 workspace-owner） |
| `member:suspend` / `member:restore` / `member:role:assign` / `member:session:revoke` | `POST /api/community/admin/members/{id}/commands` | ✅ 已实现（CAS + `request_id` 幂等 + `member_audit`） |
| `member:invite` | `GET/POST /api/community/owner/invitations`、`DELETE /owner/invitations/{id}` | ✅ 已实现（owner 专有，一次性凭据） |
| `audit:read` | `GET /api/community/admin/audit` | ✅ 已实现（`community.member_audit_page`，只追加） |
| `org:read` | `GET /api/community/admin/overview` | ✅ 新增（只读聚合；成员/邀请/会话/内容/留痕） |
| `content:read_all` / `question:review`（读侧） | `GET /api/community/admin/moderation-queue` | ✅ 新增（只读队列） |
| `member:session:revoke`（读侧） | `GET /api/community/admin/sessions` | ✅ 新增（按成员聚合，不返回 `token_digest`） |
| 运行时配置读 | `GET /api/community/admin/settings` | ✅ 新增（只读投影，逐项标注环境变量来源） |
| `settings:write` | — | ⛔ **有意延后**：生效值全在环境变量，热改需业务层改为读库；不提供“点了不生效”的假开关 |
| `content:moderate` / `question:review`（写） | `POST /api/community/reviews` 等（交流区） | ⛔ 控制台不重复实现，队列页跳转交流区处理 |
| `org:update` / `space:manage` / `member:export` / `audit:export` / `help:*` / `attachment:release` / `abuse:handle` | — | ⛔ 未实现（无对应后端） |

角色现实差异：线上社区只有 `moderator` / `member` 两档普通角色，加上一个 `subject='system:workspace-owner'` 且**不可治理**的所有者身份；表里的 `owner` / `admin` 两档是目标态。控制台的 `GET /api/community/admin/*` 一律要求“在职 moderator”（`community.member_admin_actor`），伪造成员会话被 SQL 拒成 403。

验证：`tests/test_admin_console.py`（16 项，需 `QA_BASE_URL` + 账号）+ `output/web/admin-formalize-20261208/verify-admin.mjs`（17 项浏览器）。


### 权限补测范围（当前版本）
保留现行权限：工作区所有者和有效 moderator 可读后台设置，普通会员禁止读取。设置只读。四角色与设置写入等 86 项目标规格待开发，不计通过。现行权限另测 75 次请求，不替代目标规格。
