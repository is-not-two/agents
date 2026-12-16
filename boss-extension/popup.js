// 弹窗：显示待同步条数，一键打开时列页面触发同源上传。
const countEl = document.getElementById("count");

function refresh() {
  chrome.storage.local.get({ shilieBossQueue: [] }, (state) => {
    countEl.textContent = String((state.shilieBossQueue || []).length);
  });
}

document.getElementById("open").addEventListener("click", () => {
  // 打开时列首页：content-app.js 会在页面加载后自动 flush 队列。
  chrome.tabs.create({ url: "https://1.12.68.155:8771/#/module/job-boss-sync" });
  window.close();
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.shilieBossQueue) {
    countEl.textContent = String((changes.shilieBossQueue.newValue || []).length);
  }
});

refresh();
