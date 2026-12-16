# 时列 · Boss 直聘投递同步扩展

在 Boss直聘 网页上点「立即沟通」时，把岗位记进时列的求职流水线。
**只读取你当前打开的页面**，不替你点击、不调用 Boss 接口、不上传数据到第三方。

## 工作原理

```
Boss 页面(content-boss.js) → 采集岗位 → chrome.storage 队列
        ↓
打开时列页面(content-app.js) → 同源 POST /api/jobs/boss/sync → 写入流水线
```

- 后端 `protect` 拒绝跨站写入（Origin ≠ Host → 403），所以上报必须在时列页面上下文里同源完成。
- 幂等键：岗位按 `source_url`（公司+岗位兜底）查重；投递按 `lead_id` 查重，重复事件跳过。
- 状态机 HR 回复→`following`，面试邀请→`interviewing`，都走 `JobsService` 的既有校验，不绕过状态迁移。

## 安装

1. Edge/Chrome 打开 `edge://extensions` / `chrome://extensions`，开启「开发人员模式」。
2. 点「加载解压缩的扩展」，选中本文件夹。
3. 登录 Boss直聘；点岗位「立即沟通」会入队；打开时列「求职 → Boss 同步」页自动上报。

也可在时列 Boss 同步页下载 `boss-extension.zip` 后解压加载。

## 文件

| 文件 | 作用 |
|---|---|
| `manifest.json` | MV3 声明：Boss 与时列两个内容脚本域 |
| `content-boss.js` | 读岗位/投递/聊天，入队（多候选选择器，改版只扩这里） |
| `content-app.js` | 在时列页同源 flush 队列，暴露 `window.__SHILIE_BOSS_SYNC__` |
| `background.js` | 角标计数，不发网络请求 |
| `popup.html` / `popup.js` | 显示待同步条数，一键打开时列 |

## 边界

- 只覆盖网页版 `*.zhipin.com`，App 端不支持。
- Boss 改版或加密字体可能让某些字段读不出；读不出公司/岗位就不入队，避免脏数据。
- 岗位 JD 字段会截断到 6000 字；薪资加密字体读不出时留空。
- 扩展是可选入口：手动在「投递记录」新建完全等价。
