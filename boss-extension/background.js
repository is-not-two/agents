// 时列扩展后台：维护待同步计数徽标，不发任何网络请求。
// 真正的写入只在时列页面上下文里发生（同源），这里只做状态与角标。

function updateBadge(count) {
  chrome.action.setBadgeText({ text: count > 0 ? String(Math.min(count, 99)) : "" });
  chrome.action.setBadgeBackgroundColor({ color: count > 0 ? "#b45309" : "#6b7280" });
}

function refreshBadge() {
  chrome.storage.local.get({ shilieBossQueue: [] }, (state) => {
    updateBadge((state.shilieBossQueue || []).length);
  });
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message && message.type === "shilie-boss-enqueued") {
    refreshBadge();
    sendResponse({ ok: true });
    return true;
  }
  return false;
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.shilieBossQueue) {
    updateBadge((changes.shilieBossQueue.newValue || []).length);
  }
});

// 扩展安装/启动时先同步一次角标。
chrome.runtime.onInstalled.addListener(refreshBadge);
chrome.runtime.onStartup.addListener(refreshBadge);
refreshBadge();
