// 时列页面上的内容脚本：把 Boss 采集队列同源上报给时列后端。
// 后端 protect 会拒绝 Origin 与 Host 不一致的写入，所以必须在时列自己的
// 页面上下文里发请求（同源、带会话 cookie），而不是在 zhipin.com 页面上直发。
(() => {
  if (window.__SHILIE_FLUSH__) return;
  window.__SHILIE_FLUSH__ = true;

  const ENDPOINT = "/api/jobs/boss/sync";

  function report(result) {
    try {
      window.dispatchEvent(new CustomEvent("shilie:boss-sync", { detail: result }));
    } catch { /* 页面未监听不影响上报 */ }
  }

  // 单次 flush：取出队列 → 同源 POST → 成功才清空，失败保留等下次。
  async function flush() {
    const state = await chrome.storage.local.get({ shilieBossQueue: [] });
    const queue = (state.shilieBossQueue || []).filter((item) => item && item.kind);
    if (!queue.length) return { sent: 0, pending: 0 };

    let response;
    try {
      response = await fetch(ENDPOINT, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "Accept": "application/json" },
        body: JSON.stringify({ events: queue.slice(0, 100) }),
      });
    } catch (error) {
      // 网络失败：队列原样保留，下次打开时列再试。
      return { sent: 0, pending: queue.length, error: String(error && error.message || error) };
    }

    if (response.status === 401 || response.status === 403) {
      // 未登录或被拒：保留队列，让用户先登录。
      return { sent: 0, pending: queue.length, error: "需要先登录时列", status: response.status };
    }
    if (!response.ok) {
      return { sent: 0, pending: queue.length, error: "HTTP " + response.status, status: response.status };
    }

    const body = await response.json().catch(() => ({}));
    // 上报成功：只清掉已发送的那一批（前 100 条），新采集的留在队列。
    const sent = Math.min(queue.length, 100);
    const rest = queue.slice(sent);
    await chrome.storage.local.set({ shilieBossQueue: rest });
    return { sent, pending: rest.length, body };
  }

  // 暴露给时列页面：可手动触发，也可读队列长度。
  window.__SHILIE_BOSS_SYNC__ = {
    flush,
    async pending() {
      const state = await chrome.storage.local.get({ shilieBossQueue: [] });
      return (state.shilieBossQueue || []).length;
    },
    async runActions() {
      const pulled = await pullActions();
      const reported = await flushReceipts();
      const result = { ...pulled, receipts: reported };
      report({ type: "actions", ...result });
      return result;
    },
  };

  /** 把执行回执同源上报；成功才从队列清除，失败保留重试。 */
  async function flushReceipts() {
    const state = await chrome.storage.local.get({ shilieBossReceipts: [] });
    const receipts = state.shilieBossReceipts || [];
    if (!receipts.length) return 0;
    let sent = 0;
    const rest = [];
    for (const r of receipts.slice(0, 50)) {
      try {
        const response = await fetch(`/api/jobs/boss/actions/${encodeURIComponent(r.action_id)}/receipt`, {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify({ version: r.version, ok: r.ok, detail: r.detail }),
        });
        if (response.ok) { sent += 1; continue; }
      } catch { /* 保留重试 */ }
      rest.push(r);
    }
    await chrome.storage.local.set({ shilieBossReceipts: [...rest, ...receipts.slice(50)] });
    return sent;
  }

  /** 拉取已批准动作到扩展队列；只拉 approved，其余一律不执行。 */
  async function pullActions() {
    let response;
    try {
      response = await fetch("/api/jobs/boss/actions?limit=50", {
        credentials: "same-origin", headers: { "Accept": "application/json" },
      });
    } catch (error) {
      return { pulled: 0, error: String(error && error.message || error) };
    }
    if (!response.ok) return { pulled: 0, error: "HTTP " + response.status };
    const body = await response.json().catch(() => ({}));
    const approved = (body.actions || []).filter((row) =>
      row && row.data && row.data.kind === "boss_action" && row.data.state === "approved");
    if (!approved.length) return { pulled: 0, pending: 0 };
    const state = await chrome.storage.local.get({ shilieBossActions: [], shilieBossReceipts: [] });
    let actions = state.shilieBossActions || [];
    const receipts = state.shilieBossReceipts || [];
    // 撤销保护：后端已不在 approved 的队列项先清掉，避免 Boss 页继续执行。
    const approvedIds = new Set(approved.map((row) => row.id));
    const kept = actions.filter((a) => approvedIds.has(a.action_id));
    const removed = actions.length - kept.length;
    actions = kept;
    let added = 0;
    for (const row of approved) {
      const d = row.data;
      // 幂等：同一动作 id 只入队一次；已回执的不再拉。
      if (receipts.some((r) => r.action_id === row.id)) continue;
      if (actions.some((a) => a.action_id === row.id)) continue;
      actions.push({
        action_id: row.id,
        version: row.version,
        action: d.action,
        content: d.content,
        lead_id: d.lead_id,
        company: d.company,
        role: d.role,
      });
      added += 1;
    }
    await chrome.storage.local.set({ shilieBossActions: actions.slice(-100) });
    chrome.runtime.sendMessage({ type: "shilie-boss-actions-pulled" }, () => void chrome.runtime.lastError);
    return { pulled: added, pending: actions.length, revoked: removed };
  }

  // 打开时列页面自动同步一次，并拉取已批准动作。
  const run = async () => {
    const result = await flush();
    if (result.sent) report(result);
    const receipts = await flushReceipts();
    if (receipts) report({ type: "receipts", sent: receipts });
    await pullActions();
  };
  if (document.readyState === "complete" || document.readyState === "interactive") setTimeout(run, 400);
  else addEventListener("DOMContentLoaded", () => setTimeout(run, 400));

  // 采集侧入队后会发消息，收到就立刻同步，不用等下次刷新。
  chrome.runtime.onMessage.addListener((message) => {
    if (message && message.type === "shilie-boss-enqueued") setTimeout(run, 600);
    if (message && message.type === "shilie-boss-action-done") setTimeout(() => void run(), 500);
    if (message && message.type === "shilie-boss-actions-pulled") setTimeout(() => void pullActions(), 300);
    return false;
  });
})();
