<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import { ArrowRight, CheckCircle2, Download, RefreshCw, Upload } from "lucide-vue-next";
import { messageOf, request, send } from "@/api";
import BossActionBoard from "./BossActionBoard.vue";
import BossScriptPanel from "./BossScriptPanel.vue";

type SyncStatus = {
  endpoint: string;
  leads: number;
  applications: number;
  statuses: Record<string, number>;
};

type FlushResult = { sent?: number; pending?: number; error?: string };

const status = ref<SyncStatus | null>(null);
const error = ref("");
const busy = ref(false);
const note = ref("");
const pending = ref<number | null>(null);
const extensionPresent = ref(false);
const lastResult = ref<FlushResult | null>(null);

/** 扩展注入的同源同步句柄；没装扩展时为 undefined。 */
declare global {
  interface Window {
    __SHILIE_BOSS_SYNC__?: { flush: () => Promise<FlushResult>; pending: () => Promise<number> };
  }
}

async function load() {
  busy.value = true; error.value = "";
  try { status.value = await request<SyncStatus>("jobs/boss/sync/status"); }
  catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}

async function readQueue() {
  extensionPresent.value = !!window.__SHILIE_BOSS_SYNC__;
  if (!window.__SHILIE_BOSS_SYNC__) { pending.value = null; return; }
  try { pending.value = await window.__SHILIE_BOSS_SYNC__!.pending(); }
  catch { pending.value = null; }
}

/** 手动触发一次同源上报；没有扩展时给明确提示而不是静默失败。 */
async function syncNow() {
  if (!window.__SHILIE_BOSS_SYNC__) {
    note.value = "还没检测到扩展，请先安装并刷新本页。";
    return;
  }
  busy.value = true; note.value = ""; error.value = "";
  try {
    const result = await window.__SHILIE_BOSS_SYNC__!.flush();
    lastResult.value = result;
    if (result.error) note.value = "同步未完成：" + result.error;
    else if (result.sent) note.value = `已同步 ${result.sent} 条，队列还剩 ${result.pending ?? 0} 条。`;
    else note.value = "队列为空，没有待同步的投递。";
    await Promise.all([load(), readQueue()]);
  } catch (reason) {
    error.value = messageOf(reason);
  } finally { busy.value = false; }
}

function onSyncEvent(event: Event) {
  const detail = (event as CustomEvent<FlushResult>).detail;
  lastResult.value = detail;
  void readQueue();
  void load();
}

onMounted(() => {
  window.addEventListener("shilie:boss-sync", onSyncEvent);
  void load();
  void readQueue();
  // 页面停留期间轮询队列，扩展入队后能看到数字变化。
  const timer = window.setInterval(() => void readQueue(), 4000);
  onUnmounted(() => window.clearInterval(timer));
});
onUnmounted(() => window.removeEventListener("shilie:boss-sync", onSyncEvent));
</script>

<template>
  <section class="business-stack">
    <BossActionBoard />
    <BossScriptPanel />
    <article class="business-panel glass">
      <h2>Boss 直聘投递同步</h2>
      <p>在 Boss直聘 网页上点「立即沟通」，扩展把岗位记进队列；打开本页时自动同源上报，落到求职流水线的「投递」阶段。</p>

      <div class="business-actions">
        <button class="primary" type="button" :disabled="busy" @click="syncNow">
          <RefreshCw :size="15" :class="{ spin: busy }" />立即同步
        </button>
        <button class="secondary" type="button" :disabled="busy" @click="load">刷新状态</button>
      </div>

      <p v-if="note" role="status">{{ note }}</p>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>

      <dl v-if="status" class="business-fields">
        <dt>已同步岗位</dt><dd>{{ status.leads }} 个</dd>
        <dt>已同步投递</dt><dd>{{ status.applications }} 条</dd>
        <dt>扩展状态</dt>
        <dd>
          <span v-if="extensionPresent" class="ok-line"><CheckCircle2 :size="14" /> 已连接</span>
          <span v-else class="muted-line">未检测到扩展</span>
        </dd>
        <dt>待同步队列</dt>
        <dd>{{ pending === null ? (extensionPresent ? "读取中" : "—") : pending + " 条" }}</dd>
        <template v-if="status.applications">
          <dt>投递分布</dt>
          <dd>
            已投递 {{ status.statuses.applied || 0 }} · 跟进中 {{ status.statuses.following || 0 }}
            · 面试中 {{ status.statuses.interviewing || 0 }} · Offer {{ status.statuses.offered || 0 }}
            · 结束 {{ status.statuses.rejected || 0 }}
          </dd>
        </template>
      </dl>

      <p v-if="lastResult && lastResult.sent" class="muted-line">
        最近一次：写入 {{ lastResult.sent }} 条，剩余 {{ lastResult.pending ?? 0 }} 条。
      </p>
    </article>

    <article class="business-panel glass">
      <h2>安装扩展</h2>
      <p>扩展只读取你当前打开的 Boss 页面，不替你点击、不调用 Boss 接口、不上传任何数据到第三方。</p>
      <ol class="steps">
        <li>下载 <code>boss-extension</code> 文件夹到本机任意位置。</li>
        <li>浏览器打开 <code>edge://extensions</code>（Chrome 为 <code>chrome://extensions</code>），打开「开发人员模式」。</li>
        <li>点「加载解压缩的扩展」，选择该文件夹。</li>
        <li>登录 Boss直聘，点岗位上的「立即沟通」；再回到本页点「立即同步」。</li>
      </ol>
      <div class="business-actions">
        <a class="secondary" href="/static/vue/boss-extension.zip" download>
          <Download :size="15" />下载扩展包
        </a>
        <RouterLink class="secondary" to="/module/job-flow">
          <ArrowRight :size="15" />查看求职流水线
        </RouterLink>
      </div>
      <p class="muted-line">
        <Upload :size="13" /> 同步是可选的：手动在「投递记录」里新建也完全可用。
      </p>
    </article>
  </section>
</template>

<style scoped>
.steps { margin: 8px 0 0; padding-left: 20px; display: grid; gap: 6px; font-size: 14px; }
.steps code { background: #f3f4f6; padding: 1px 5px; border-radius: 4px; font-size: 13px; }
.ok-line { display: inline-flex; align-items: center; gap: 5px; color: #065f46; font-weight: 600; }
.muted-line { color: var(--muted); font-size: 13px; display: inline-flex; align-items: center; gap: 5px; }
.spin { animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .spin { animation: none; } }
</style>
