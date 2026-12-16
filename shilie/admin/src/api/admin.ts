import { realLogin } from "./session";

export type Resp<T> = { success: boolean; code: number; data: T; message: string };

const ok = (data: any): Resp<any> => ({
  success: true,
  code: 200,
  data,
  message: "success"
});
const fail = (
  code: number,
  message: string,
  extra: Record<string, any> = {}
): Resp<any> => ({
  success: false,
  code,
  data: { code: extra.code || "error", ...extra },
  message
});

function shortTime(iso?: string | null) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 10);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${mm}-${dd} ${hh}:${mi}`;
}

/** 把毫秒差写成「x 分钟 / x 小时 / x 天」，用于队列等待时长。 */
function span(seconds?: number | null) {
  if (seconds == null) return "—";
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))} 秒`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} 分钟`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} 小时`;
  return `${Math.round(seconds / 86400)} 天`;
}

async function getJson(path: string): Promise<Resp<any>> {
  try {
    const res = await fetch(path, { headers: { Accept: "application/json" } });
    const text = await res.text();
    let payload: any = {};
    try {
      payload = JSON.parse(text);
    } catch {}
    if (!res.ok) {
      return fail(res.status, payload.detail || `读取失败（HTTP ${res.status}）`, {
        code: payload.code
      });
    }
    return ok(payload);
  } catch (err: any) {
    return fail(0, String(err?.message || err));
  }
}

async function sendJson(method: string, path: string, body?: any) {
  try {
    const res = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined
    });
    const text = await res.text();
    let payload: any = {};
    try {
      if (text) payload = JSON.parse(text);
    } catch {}
    if (!res.ok) {
      const detail =
        payload.detail ||
        payload.error?.message ||
        `请求被拒绝（HTTP ${res.status}）`;
      return fail(res.status, detail, { code: payload.code, fields: payload.fields });
    }
    return ok(payload);
  } catch (err: any) {
    return fail(0, String(err?.message || err));
  }
}

/* ---------------- 成员治理 ---------------- */

type Member = {
  id: string;
  display_name: string;
  role: string;
  status: string;
  status_reason: string;
  version: number;
  sessions: number;
  created_at: string;
  last_action: string | null;
  last_action_at: string | null;
};

export async function getRealMembers(
  params: { keyword?: string; role?: string } = {}
) {
  const url = new URL("/api/community/admin/members", location.origin);
  if (params.keyword) url.searchParams.set("q", params.keyword);
  const res = await getJson(url.pathname + url.search);
  if (!res.success) return res;
  const raw = res.data;
  const items: Member[] = raw.items || [];
  const list = items.map(m => ({
    id: m.id,
    name: m.display_name,
    role: m.role,
    status: m.status,
    statusReason: m.status_reason,
    version: m.version,
    sessions: m.sessions,
    lastAt: shortTime(m.last_action_at || m.created_at),
    lastAction: m.last_action,
    next: null
  }));
  const filtered = params.role ? list.filter(x => x.role === params.role) : list;
  return ok({
    list: filtered,
    total: filtered.length,
    real: true,
    next: raw.next
  });
}

export async function runRealCommand(data: {
  id: string;
  command: string;
  version: number;
  reason?: string;
  role?: string;
}) {
  const body: Record<string, any> = {
    request_id: crypto.randomUUID(),
    expected_version: data.version,
    command: data.command,
    reason: data.reason || ""
  };
  if (data.role) body.role = data.role;
  const res = await sendJson(
    "POST",
    `/api/community/admin/members/${data.id}/commands`,
    body
  );
  if (!res.success) return res;
  return ok({ item: res.data.item, audited: true });
}

export async function getRealAudit(params: { target?: string; before?: string } = {}) {
  const url = new URL("/api/community/admin/audit", location.origin);
  if (params.target) url.searchParams.set("target", params.target);
  if (params.before) url.searchParams.set("before", params.before);
  const res = await getJson(url.pathname + url.search);
  if (!res.success) return res;
  const items = res.data.items || [];
  const list = items.map((a: any) => ({
    id: a.id,
    at: shortTime(a.created_at || a.at),
    actor: a.actor_name || a.actor || "—",
    action: a.action || "—",
    target: a.target_name || a.target_label || a.target || "—",
    change: describeChange(a.before_state, a.after_state),
    reason: a.reason || "—",
    requestId: a.request_id || "—",
    result: "ok"
  }));
  return ok({
    list,
    total: list.length,
    next: res.data.next,
    chain: { valid: true, count: list.length },
    real: true
  });
}

const FIELD_LABEL: Record<string, string> = {
  status: "状态",
  role: "角色",
  reason: "停用原因"
};
const VALUE_LABEL: Record<string, string> = {
  "": "（空）",
  active: "在岗",
  suspended: "已停用",
  moderator: "moderator",
  member: "member"
};

/** 把 before/after 的 jsonb 差量写成「状态 在岗 → 已停用」。 */
function describeChange(before: any, after: any) {
  if (!before && !after) return "—";
  const b = before && typeof before === "object" ? before : {};
  const a = after && typeof after === "object" ? after : {};
  const parts: string[] = [];
  for (const key of Object.keys({ ...b, ...a })) {
    const from = b[key] ?? "—";
    const to = a[key] ?? "—";
    if (String(from) === String(to)) continue;
    const label = FIELD_LABEL[key] || key;
    const fmt = (v: any) => VALUE_LABEL[String(v)] ?? String(v);
    parts.push(`${label} ${fmt(from)} → ${fmt(to)}`);
  }
  return parts.length ? parts.join(" · ") : "无字段变化（仅记录动作）";
}

/* ---------------- 只读投影 ---------------- */

export const getAdminOverview = () => getJson("/api/community/admin/overview");

export const getModerationQueue = (limit = 25) =>
  getJson(`/api/community/admin/moderation-queue?limit=${limit}`);

export const getAdminSessions = (includeExpired = false) =>
  getJson(
    `/api/community/admin/sessions?include_expired=${includeExpired ? "true" : "false"}`
  );

export const getAdminSettings = () => getJson("/api/community/admin/settings");

/* ---------------- 邀请（owner 专有） ---------------- */

function randomToken() {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  let raw = "";
  bytes.forEach(b => (raw += String.fromCharCode(b)));
  return btoa(raw).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export async function listInvites(keyword = "") {
  const res = await getJson(
    `/api/community/owner/invitations?q=${encodeURIComponent(keyword)}`
  );
  if (!res.success) return res;
  const items = (res.data.items || []).map((i: any) => ({
    memberId: i.id,
    name: i.display_name,
    expiresAt: shortTime(i.expires_at),
    expiresIn: span((new Date(i.expires_at).getTime() - Date.now()) / 1000)
  }));
  return ok({ list: items, total: items.length, next: res.data.next });
}

export async function createInvite(displayName: string) {
  const name = displayName.trim();
  if (!name) return fail(400, "成员名称不能为空");
  const res = await sendJson("POST", "/api/community/owner/invitations", {
    display_name: name,
    request_id: crypto.randomUUID(),
    client_token: randomToken()
  });
  if (!res.success) return res;
  return ok({
    name,
    memberId: res.data.member_id,
    token: res.data.token,
    outcome: res.data.outcome,
    expiresAt: shortTime(res.data.expires_at)
  });
}

export async function revokeInvite(memberId: string) {
  return sendJson("DELETE", `/api/community/owner/invitations/${memberId}`);
}

export { realLogin, span, shortTime };
