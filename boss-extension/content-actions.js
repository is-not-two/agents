// 时列 · Boss 动作执行器
// 只执行时列后端已批准（state=approved）的动作；未批准的一律不碰。
// 风控节奏：随机停顿、每次动作间隔、页面不在 Boss 时不执行、执行后写回执队列。
(() => {
  if (window.__SHILIE_ACT__) return;
  window.__SHILIE_ACT__ = true;

  const text = (el) => (el && (el.innerText || el.textContent) || "").trim();
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const jitter = (base) => base + Math.floor(Math.random() * base * 0.6);

  // 聊天输入框与发送按钮：多候选，Boss 改版时只扩这里。
  const INPUTS = "textarea,[contenteditable=true],.chat-input textarea,.input-box textarea";
  const SENDS = "button:has-text('发送'),.send-btn,[class*=send-btn],button[type=submit]";

  function chatBox() {
    for (const sel of INPUTS.split(",")) {
      try {
        const el = document.querySelector(sel);
        if (el && el.isConnected) return el;
      } catch { /* 非法选择器跳过 */ }
    }
    return null;
  }

  function sendButton() {
    // :has-text 不是原生 CSS，这里用文本遍历替代。
    const buttons = [...document.querySelectorAll("button,[class*=send]")];
    return buttons.find((b) => /^(发送|送出|发消息)$/.test(text(b))) ||
      buttons.find((b) => /send/i.test(b.className || "")) || null;
  }

  async function typeInto(el, value) {
    el.focus();
    if (el.tagName === "TEXTAREA") {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
      setter?.call(el, value);
    } else {
      const setter = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "innerText")?.set;
      setter?.call(el, value);
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    await sleep(jitter(300));
  }

  /** 执行单个已批准动作；返回 {ok, detail}。 */
  async function perform(item) {
    if (!/zhipin\.com/.test(location.host)) {
      return { ok: false, detail: "当前不在 Boss 页面，未执行" };
    }
    const box = chatBox();
    if (!box) return { ok: false, detail: "没找到聊天输入框，未执行" };
    await typeInto(box, item.content || "");
    const button = sendButton();
    if (!button || button.disabled) {
      return { ok: false, detail: "没找到可用的发送按钮，内容已保留在输入框" };
    }
    await sleep(jitter(500));
    button.click();
    await sleep(jitter(800));
    return { ok: true, detail: `已发送${item.action === "greet" ? "招呼" : "回复"}：${(item.content || "").slice(0, 60)}` };
  }

  /** 从队列取一个动作，执行后写回执；一次只处理一个，符合人工逐个确认语义。
   *  批准状态由时列页 content-app.js 拉取时确认（同源 /api/jobs/boss/actions），
   *  Boss 页不跨域访问时列 API（会被 protect 的跨站检查拒绝）。 */
  async function drainOne() {
    const state = await chrome.storage.local.get({ shilieBossActions: [], shilieBossReceipts: [] });
    const actions = state.shilieBossActions || [];
    const receipts = state.shilieBossReceipts || [];
    if (!actions.length) return false;
    const item = actions[0];

    const result = await perform(item);
    receipts.push({
      action_id: item.action_id,
      version: item.version,
      ok: result.ok,
      detail: result.detail,
      at: new Date().toISOString(),
    });
    await chrome.storage.local.set({
      shilieBossActions: actions.slice(1),
      shilieBossReceipts: receipts.slice(-100),
    });
    chrome.runtime.sendMessage({ type: "shilie-boss-action-done" }, () => void chrome.runtime.lastError);
    return true;
  }

  // 每 8–14 秒检查一次队列；有动作才执行，且一次一个。
  setInterval(async () => {
    try { await drainOne(); } catch { /* 单条失败不阻断后续 */ }
  }, jitter(8000));

  // 页面加载后先等一下，让人工确认的时间窗口不被抢占。
  setTimeout(() => { void drainOne(); }, 6000);
})();
