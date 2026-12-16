// 时列 · Boss直聘内容脚本
// 只读取你正在看的页面：点「立即沟通」时把岗位信息存入待同步队列。
// 不替你点击、不访问 Boss 接口、不读取你没打开的页面。
// 实际写入由时列页面上的 content-app.js 同源完成（后端拒绝跨站写入）。
(() => {
  if (window.__SHILIE_BOSS__) return;
  window.__SHILIE_BOSS__ = true;

  const text = (el) => (el && (el.innerText || el.textContent) || "").trim();
  const firstLine = (s) => s.split("\n")[0].trim();

  // 选择器按「多候选 + 逐个尝试」组织，站点改版时只扩这里。
  const query = (selectors, root = document) => {
    for (const selector of selectors.split("|")) {
      try {
        const value = firstLine(text(root.querySelector(selector)));
        if (value) return value;
      } catch { /* 非法选择器跳过 */ }
    }
    return "";
  };

  const CITIES = "北京 上海 广州 深圳 杭州 南京 成都 武汉 西安 苏州 天津 重庆 长沙 厦门 合肥 郑州 青岛 济南 大连 珠海 东莞 佛山 宁波 无锡 福州 昆明 沈阳 哈尔滨 香港 新加坡 远程".split(" ");
  const cityOf = (s) => CITIES.find((c) => (s || "").includes(c)) || "";
  // 列表页薪资用加密字体，读不出就留空，不猜。
  const salaryOf = (s) => (/\d/.test(s || "") ? s.replace(/[^0-9K\-~]/g, "").slice(0, 40) : "");

  const CARD = ".job-card-box,.job-card-wrapper,.job-card-wrap,[class*=job-card]";

  function fromCard(card) {
    const anchor = card.querySelector('a[href*="job_detail"]');
    return {
      role: query(".job-name|.job-title|[class*=job-name]|[class*=job-title]", card),
      company: query(".boss-name|.company-name|.company-info .name|[class*=company-name]|[class*=boss-name]", card),
      salary: salaryOf(query(".job-salary|.salary|[class*=salary]", card)),
      city: cityOf(query(".company-location|.job-area|[class*=location]|[class*=area]", card)),
      link: anchor ? anchor.href : "",
    };
  }

  // 从「点按钮的位置」回溯出岗位信息：先找卡片，再找详情面板。
  function jobInfo(button) {
    const card = button && button.closest(CARD);
    if (card && card.querySelector(".job-name,.job-title,[class*=job-name]")) {
      return { ...fromCard(card), jd: "" };
    }
    const pane = (button && button.closest(".job-detail-box,.job-detail-container,.job-detail,.job-banner")) || document;
    const active = document.querySelector(
      ".job-card-box.active,[class*=job-card][class*=active],[class*=job-card][class*=selected]"
    );
    const fallback = active ? fromCard(active) : {};
    const role = query(".job-banner .name h1|.job-banner h1|.job-detail-box .job-name|.job-detail-header .job-name|.job-name|h1", pane) || fallback.role || "";
    let company = query(
      ".sider-company .company-info a[title]|.job-detail-box .company-info .name|.job-detail-box [class*=company-name]|.company-info .name|[class*=company-name]",
      pane
    ) || fallback.company || "";
    if (!company) {
      // 标题形如 「岗位 - 公司 - Boss直聘」，拆出公司名兜底。
      const parts = document.title.split(/[\[_|｜\-–—]/).map((s) => s.replace(/招聘|「|」|【|】/g, "").trim()).filter((s) => s && !/BOSS|直聘/i.test(s));
      company = parts[1] || "";
    }
    let jd = "";
    for (const selector of [".job-sec-text", ".job-detail-box .desc", ".job-detail-section", ".job-description"]) {
      const value = text(pane.querySelector(selector) || document.querySelector(selector));
      if (value.length > 20) { jd = value; break; }
    }
    const link = /job_detail/.test(location.href)
      ? location.href.split("?")[0]
      : fallback.link || (document.querySelector('.job-detail-box a[href*="job_detail"]') || {}).href || "";
    return {
      role,
      company,
      jd: jd.slice(0, 6000),
      link,
      salary: salaryOf(query(".job-banner .salary|.job-detail-box .job-salary|.job-salary|.salary", pane)) || fallback.salary || "",
      city: cityOf(query(".text-city|.job-detail-box .job-address-desc|.job-city|.job-area|[class*=location]", pane)) || fallback.city || cityOf(document.title),
      hr: query(".job-boss-info .name|.job-detail-box .boss-info .name|.boss-info-attr", pane),
    };
  }

  const APPLY = /^(立即沟通|投递简历|立即投递|申请职位|立即申请|发送简历)$/;

  // 队列写入 storage；真正的上传由时列页面同源完成，这里只负责采集。
  function enqueue(kind, job, note) {
    const event = {
      kind,
      company: (job.company || "").slice(0, 160),
      role: (job.role || "").slice(0, 160),
      link: (job.link || "").slice(0, 2000),
      jd: (job.jd || "").slice(0, 6000),
      salary: (job.salary || "").slice(0, 80),
      city: (job.city || "").slice(0, 80),
      hr: (job.hr || "").slice(0, 160),
      note: (note || "").slice(0, 4000),
      at: new Date().toISOString(),
      page: location.href.slice(0, 500),
    };
    chrome.storage.local.get({ shilieBossQueue: [] }, (state) => {
      const queue = state.shilieBossQueue || [];
      // 幂等：同 link+kind 已在队列里就不重复入队。
      const dup = queue.some((item) => item.link === event.link && item.kind === event.kind && event.link);
      if (dup) return;
      queue.push(event);
      chrome.storage.local.set({ shilieBossQueue: queue.slice(-200) }, () => {
        chrome.runtime.sendMessage({ type: "shilie-boss-enqueued" }, () => void chrome.runtime.lastError);
      });
    });
  }

  // 1. 点「立即沟通 / 投递」→ 记为已投递
  document.addEventListener("click", (event) => {
    const button = event.target.closest &&
      event.target.closest('a,button,[role=button],[class*=btn],[class*=startchat]');
    if (!button) return;
    const label = text(button).replace(/\s+/g, "");
    if (!APPLY.test(label)) return;
    const job = jobInfo(button);
    if (!job.company || !job.role) return; // 没认出岗位就不写，避免脏数据
    setTimeout(() => enqueue("applied", job, ""), 300);
  }, true);

  // 2. 岗位详情页右下角小按钮 → 记为想投（未投递）
  const chip = (() => {
    const host = document.createElement("div");
    host.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:2147483646";
    const root = host.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        .c{display:flex;align-items:center;gap:7px;padding:8px 13px;border-radius:999px;
           background:#111827;color:#fff;font:600 13px/1 system-ui,sans-serif;cursor:pointer;
           box-shadow:0 6px 18px #0003;border:0}
        .c:hover{background:#1f2937}
        .c.ok{background:#065f46}
        .c.err{background:#991b1b}
      </style>
      <button class="c" type="button">＋ 收藏到时列</button>`;
    const button = root.querySelector(".c");
    let restore = 0;
    const isJobPage = () => !/chat/.test(location.pathname) &&
      !!document.querySelector(".job-banner,.job-detail-box,.job-detail-container,.job-sec-text");
    const refresh = () => { host.style.display = isJobPage() ? "" : "none"; };
    function flash(message, isError) {
      clearTimeout(restore);
      button.classList.remove("ok", "err");
      button.classList.add(isError ? "err" : "ok");
      button.textContent = message;
      host.style.display = "";
      restore = setTimeout(() => {
        restore = 0;
        button.classList.remove("ok", "err");
        button.textContent = "＋ 收藏到时列";
        refresh();
      }, 3200);
    }
    button.onclick = () => {
      const job = jobInfo(document.querySelector(".job-detail-box,.job-banner,.job-detail-container"));
      if (!job.company || !job.role) return flash("没认出这个岗位", true);
      enqueue("wish", job, "");
      flash("✓ 已加入队列", false);
    };
    const mount = () => {
      if (!document.body) return setTimeout(mount, 300);
      document.body.appendChild(host);
      refresh();
      setInterval(refresh, 1500);
    };
    mount();
    return { flash };
  })();

  // 3. 聊天页识别面试邀请 / HR 回复
  const INVITE = /面试|笔试|测评|[一二三四终复初]面|技术面|hr ?面|主管面|腾讯会议|飞书会议|会议号|zoom/i;
  const WHEN = /(\d{1,2}\s*[：:点]|\d{1,2}\s*月\s*\d{1,2}|\d{1,2}[/-]\d{1,2}|明天|后天|今天|周[一二三四五六日天]|星期[一二三四五六日天])/;
  const FRIEND = '.item-friend,[class*="item-friend"],.message-item.friend,[class*="msg-friend"],[class*="message-friend"]';

  function chatHead() {
    return {
      company: query(".chat-conversation .top-info .company|[class*=top-info] [class*=company]|.base-info [class*=company]|.name-box .company"),
      hr: query(".chat-conversation .top-info .name|[class*=top-info] .name|.base-info .name"),
      role: query(".chat-conversation .top-info .position|[class*=top-info] [class*=position]|.base-info .position|.position-name"),
    };
  }

  let box = null;
  let observer = null;
  let timer = 0;

  function checkChat() {
    if (!box || !document.contains(box)) return;
    const head = chatHead();
    if (!head.company || !head.role) return;
    const friends = [...box.querySelectorAll(FRIEND)].filter((el) => text(el));
    const lines = text(box).slice(-800).split("\n").map((s) => s.trim()).filter(Boolean);
    const hit = [...lines].reverse().find((line) => INVITE.test(line) && WHEN.test(line));
    if (hit) {
      enqueue("chat", head, text(box).slice(-3000));
      return;
    }
    if (friends.length) {
      enqueue("reply", head, text(friends[friends.length - 1]).replace(/\s+/g, " ").slice(0, 200));
    }
  }

  setInterval(() => {
    if (!/chat/.test(location.pathname)) {
      if (observer) { observer.disconnect(); observer = null; box = null; }
      return;
    }
    let found = null;
    for (const selector of [".chat-conversation .chat-message", ".chat-message-list", ".message-list", ".chat-record", "[class*=message-list]", ".chat-conversation"]) {
      const el = document.querySelector(selector);
      if (el && text(el).length > 10) { found = el; break; }
    }
    if (found && found !== box) {
      if (observer) observer.disconnect();
      box = found;
      observer = new MutationObserver(() => {
        clearTimeout(timer);
        timer = setTimeout(checkChat, 1200);
      });
      observer.observe(found, { childList: true, subtree: true, characterData: true });
      setTimeout(checkChat, 800);
    }
  }, 2000);
})();
