// 会话与设备 / 系统设置（追加 mock，不改原 admin.ts）
import { defineFakeRoute } from "vite-plugin-fake-server/client";

const ok = (data: any) => ({ success: true, code: 200, data, message: "success" });

const sessions = [
  { id: "s1", member: "luojiee", device: "macOS · Chrome 141", ip: "10.4.22.8", lastAt: "12-03 16:04", current: true },
  { id: "s2", member: "luojiee", device: "iPad · Safari", ip: "10.4.22.8", lastAt: "12-02 21:10", current: false },
  { id: "s3", member: "lin", device: "Windows · Edge 131", ip: "10.4.19.31", lastAt: "12-03 15:58", current: false },
  { id: "s4", member: "wu.ops", device: "Linux · Firefox 133", ip: "10.4.19.7", lastAt: "12-03 14:21", current: false },
  { id: "s5", member: "zhang", device: "macOS · Chrome 140", ip: "10.4.30.12", lastAt: "12-03 11:36", current: false },
  { id: "s6", member: "chen.ext", device: "Windows · Chrome 139", ip: "203.0.113.44", lastAt: "12-01 09:14", current: false }
];

let settings = {
  rateLimit: 120,
  ledgerSampling: "all",
  auditRetentionDays: 365,
  notifyChannel: "email",
  requireApproval: true,
  ssoProvider: "none"
};

const invited: string[] = ["luojiee@example.com", "lin@example.com"];

export default defineFakeRoute([
  {
    url: "/admin/invite",
    method: "post",
    response: ({ body }) => {
      const email = String(body?.email || "").trim().toLowerCase();
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        return { success: false, code: 422, data: { code: "invalid_email" }, message: "邮箱格式不正确" };
      }
      if (body?.role === "owner") {
        return { success: false, code: 403, data: { code: "role_ceiling" }, message: "不能邀请为 owner" };
      }
      if (invited.includes(email)) {
        return { success: false, code: 409, data: { code: "already_exists" }, message: "该邮箱已在组织中" };
      }
      invited.push(email);
      return ok({ invitation: { email, role: body.role, spaces: body.spaces, state: "pending" }, audited: true });
    }
  },
  {
    url: "/admin/sessions",
    method: "post",
    response: () => ok({ list: sessions, total: sessions.length })
  },
  {
    url: "/admin/session-revoke",
    method: "post",
    response: ({ body }) => {
      const s = sessions.find(x => x.id === body?.id);
      if (!s) return { success: false, code: 404, data: {}, message: "会话不存在" };
      if (s.current) return { success: false, code: 409, data: { code: "current_session" }, message: "不能踢掉当前会话" };
      s.lastAt = "已失效";
      s.device = s.device + "（已踢下线）";
      return ok({ session: s, audited: true });
    }
  },
  {
    url: "/admin/settings",
    method: "post",
    response: () => ok({ settings })
  },
  {
    url: "/admin/settings-save",
    method: "post",
    response: ({ body }) => {
      settings = { ...settings, ...body };
      return ok({ settings, audited: true });
    }
  }
]);
