/**
 * 真实会话：工作台账号登录 → 建立社区会话。
 * 用原生 fetch，避免 axios 拦截器干扰；cookie 由浏览器自动携带。
 */

export type LoginOutcome = { ok: boolean; status: number; message?: string };

export async function realLogin(username: string, password: string): Promise<LoginOutcome> {
  try {
    const res = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password })
    });
    if (!res.ok) {
      const body = await res.text();
      let message = "账号或密码不正确";
      try {
        message = JSON.parse(body).detail || message;
      } catch {}
      return { ok: false, status: res.status, message };
    }
    // 工作台会话建立后，换社区会话（治理接口需要）
    await fetch("/api/community/workspace-session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}"
    }).catch(() => null);
    return { ok: true, status: 200 };
  } catch (err: any) {
    return { ok: false, status: 0, message: String(err?.message || err) };
  }
}

export async function realLogout() {
  try {
    await fetch("/api/session", { method: "DELETE" });
    await fetch("/api/community/session", { method: "DELETE" });
  } catch {}
}
