// 时列后台 · 本地假数据（vite-plugin-fake-server）
// 之后接 FastAPI 时，删掉本文件、把 src/api/admin.ts 的地址指向 8771 即可。
import { defineFakeRoute } from "vite-plugin-fake-server/client";

const ok = (data: any) => ({ success: true, code: 200, data, message: "success" });

const members = [
  { id: 1, name: "luojiee", email: "luojiee@example.com", role: "owner", status: "active", sessions: 3, lastAt: "12-03 16:02", self: true, lastAdmin: false },
  { id: 2, name: "lin", email: "lin@example.com", role: "moderator", status: "active", sessions: 2, lastAt: "12-03 14:22", self: false, lastAdmin: false },
  { id: 3, name: "wu.ops", email: "wu@example.com", role: "admin", status: "active", sessions: 1, lastAt: "12-03 14:20", self: false, lastAdmin: true },
  { id: 4, name: "zhou", email: "zhou@example.com", role: "member", status: "suspended", sessions: 0, lastAt: "12-03 14:20", self: false, lastAdmin: false },
  { id: 5, name: "zhang", email: "zhang@example.com", role: "member", status: "active", sessions: 4, lastAt: "12-03 11:35", self: false, lastAdmin: false },
  { id: 6, name: "chen.ext", email: "chen@partner.example", role: "member", status: "active", sessions: 1, lastAt: "12-01 09:12", self: false, lastAdmin: false },
  { id: 7, name: "sun", email: "sun@example.com", role: "member", status: "active", sessions: 2, lastAt: "12-02 17:40", self: false, lastAdmin: false },
  { id: 8, name: "qian", email: "qian@example.com", role: "moderator", status: "active", sessions: 1, lastAt: "12-02 10:11", self: false, lastAdmin: false }
];

const queue = [
  { id: 812, title: "向量维度不可逆怎么迁移", kind: "问题", author: "lin", wait: "39 分", state: "待审核", hot: false, space: "研发", body: "pgvector 建表时维度写死，换模型必须重建表并重灌。请问有没有不停机迁移的路径？我们现在 237 条，768 维，考虑换 1024 维模型。" },
  { id: 501, title: "求助 · 把 FastAPI 依赖注入讲清楚", kind: "求助", author: "zhang", wait: "2 天", state: "超时", hot: true, space: "研发", body: "想要一份从 Depends 到 yield 生命周期的讲解，最好能对上我们现有的 lifespan 写法。" },
  { id: 77, title: "附件 · pgsql-rollback.pdf", kind: "附件", author: "zhou", wait: "5 小时", state: "quarantined", hot: false, space: "客服", body: "结构校验未通过，需人工判定是否放行。" },
  { id: 502, title: "求助 · 帮我看看这份备份脚本", kind: "求助", author: "chen.ext", wait: "1 天", state: "待审核", hot: false, space: "外部协作", body: "pg_dump 到 /var/tmp 再 restore，中间有一次读不到文件，想确认是不是权限问题。" },
  { id: 813, title: "MCP 工具权限怎么最小化", kind: "问题", author: "wu.ops", wait: "3 小时", state: "待审核", hot: false, space: "研发", body: "现在 /mcp 暴露了 5 个只读工具，想知道有没有更细的按资源授权方式。" }
];

const audit = [
  { at: "12-03 16:02", actor: "luojiee", action: "suspend.pending", target: "member·zhou", change: "active → pending", reason: "未脱敏内容 ×3", result: "pending" },
  { at: "12-03 15:41", actor: "lin", action: "question.submit", target: "question·812", change: "— → draft", reason: "—", result: "ok" },
  { at: "12-03 14:22", actor: "luojiee", action: "role.assign", target: "member·lin", change: "member → moderator", reason: "运营组负责人", result: "ok" },
  { at: "12-03 14:20", actor: "wu.ops", action: "suspend", target: "member·zhou", change: "active → suspended", reason: "附件未通过扫描", result: "ok" },
  { at: "12-03 14:20", actor: "wu.ops", action: "session.revoke", target: "member·zhou", change: "3 → 0", reason: "随停用联动", result: "ok" },
  { at: "12-03 11:08", actor: "system", action: "attachment.quarantine", target: "file·pgsql-rollback.pdf", change: "unscanned → quarantined", reason: "结构校验未通过", result: "ok" },
  { at: "12-02 22:03", actor: "luojiee", action: "role.assign", target: "member·self", change: "—", reason: "—", result: "refused" },
  { at: "12-02 19:40", actor: "wu.ops", action: "config.update", target: "web.rate_limit", change: "120 → 300 /min", reason: "回归脚本压测", result: "ok" }
];

export default defineFakeRoute([
  {
    url: "/admin/overview",
    method: "post",
    response: () =>
      ok({
        title: "示例科技",
        spaces: 4,
        members: { total: 63, active: 58, suspended: 5 },
        pending: { total: 7, question: 3, help: 4 },
        actions: { month: 24, approved: 22, rejected: 2 },
        slo: { availability: "99.62", budget: 41, p95: 132, storage: "12.4 / 50 GB", rpo: "1h", rto: "30min" },
        spaceList: [
          { name: "研发", members: 28 },
          { name: "运营", members: 19 },
          { name: "客服", members: 11 },
          { name: "外部协作", members: 5 }
        ],
        todo: [
          { id: 1, hot: true, title: "求助「把 FastAPI 依赖注入讲清楚」待选人", sub: "2 份申请 · 公开发布 · 已等 2 天", at: "12-01 20:14" },
          { id: 2, hot: false, title: "问题「向量维度不可逆怎么迁移」待审核", sub: "提交人 lin · 命中敏感词库 0 次", at: "12-03 15:41" },
          { id: 3, hot: false, title: "附件 2 个处于 quarantined，等待放行判定", sub: "case #14 · 上传者 zhou · 结构校验通过", at: "12-03 11:08" },
          { id: 4, hot: false, title: "成员 zhou 申请恢复使用", sub: "停用于 12-03 14:20 · 原因：多次发布未脱敏内容", at: "12-03 16:02" }
        ],
        recent: audit.slice(0, 5)
      })
  },
  {
    url: "/admin/members",
    method: "post",
    response: ({ body }) => {
      const q = String(body?.keyword || "").toLowerCase();
      const role = body?.role || "";
      const list = members.filter(m => (!q || m.name.includes(q) || m.email.includes(q)) && (!role || m.role === role));
      return ok({ list, total: list.length });
    }
  },
  {
    url: "/admin/commands",
    method: "post",
    response: ({ body }) => {
      const m = members.find(x => x.id === body?.id);
      if (!m) return { success: false, code: 404, data: { code: "not_found" }, message: "成员不存在" };
      if (m.self) return { success: false, code: 403, data: { code: "self_governance" }, message: "不能治理自己" };
      if (m.role === "owner") return { success: false, code: 403, data: { code: "owner_protected" }, message: "owner 永不是目标" };
      if (m.lastAdmin && body?.action !== "revoke_sessions") return { success: false, code: 409, data: { code: "last_admin" }, message: "最后一名在岗管理员不可停用或降级" };
      if (body?.action === "suspend") m.status = "suspended";
      if (body?.action === "restore") m.status = "active";
      if (body?.action === "revoke_sessions") m.sessions = 0;
      if (body?.action === "set_role" && body?.role) m.role = body.role;
      return ok({ member: m, audited: true });
    }
  },
  {
    url: "/admin/queue",
    method: "post",
    response: () => ok({ list: queue, total: queue.length })
  },
  {
    url: "/admin/review",
    method: "post",
    response: ({ body }) => {
      const item = queue.find(x => x.id === body?.id);
      if (!item) return { success: false, code: 404, data: {}, message: "不存在" };
      item.state = body?.decision === "publish" ? "已公开" : body?.decision === "reject" ? "已驳回" : item.state;
      return ok({ item, audited: true });
    }
  },
  {
    url: "/admin/audit",
    method: "post",
    response: () => ok({ list: audit, total: 1284, chain: { valid: true, count: 1284 } })
  }
]);
