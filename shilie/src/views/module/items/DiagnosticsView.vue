<script setup lang="ts">
import { onMounted, ref } from "vue";
import { isDemo, messageOf, request } from "@/api";
type Stats = { storage: string; stages_count: number; rate_limit_per_minute: number; auth_enabled: boolean; llm_configured: boolean;
  kinds?: Record<string, { active: number; trash: number }>; vector?: { available: boolean; reason?: string; counts?: Record<string,number> } };
type Mcp = { server: string; transport: string; mount: string; tools?: { name: string; enabled: boolean; permission: string }[] };
type Report = { passed: boolean; profile: string; request_id?: string; checks: { id: string; status: string; message: string }[] };
type LedgerError = { request_id: string; path: string; status: number; code: string; at: string } | null;
type LedgerModule = { module: string; label: string; requests: number; server_errors: number; client_errors: number;
  error_rate: number | null; p95_ms: number | null; max_ms: number; health: { level: string; reasons: string[] }; last_error: LedgerError };
type LedgerSelf = { available: boolean; queued: number; dropped: number; flush_failures: number; last_error: string; retention_days: number;
  sample_mode?: string; sample_skipped?: number };
type LedgerSampling = { mode: string; skipped: number; rates_usable: boolean; note: string };
type LedgerSummary = { window: string; totals: { requests: number; errors: number; error_rate: number | null };
  sampling?: LedgerSampling;
  modules: LedgerModule[]; attention: { module: string; label: string; level: string; reasons: string[] }[];
  thresholds: Record<string, number>; top_codes: { code: string; count: number; hint: string }[]; self: LedgerSelf };
type LedgerRow = { id: string; request_id: string; module: string; method: string; path: string; status: number;
  code: string; duration_ms: number; actor_kind: string; at: string };
type Receipt = LedgerRow & { hint: string; outcome: string };
const windows = ["15m", "1h", "6h", "24h", "7d"];
const stats = ref<Stats>(), mcp = ref<Mcp>(), report = ref<Report>(), ledger = ref<LedgerSummary>();
const rows = ref<LedgerRow[]>([]), next = ref<string | null>(null), activeModule = ref<string>("");
const receipt = ref<Receipt>(), errors = ref<string[]>([]), busy = ref(false), ledgerBusy = ref(false);
const window = ref("1h");
function time(value?: string | null) { return value ? new Date(value).toLocaleString("zh-CN") : "—"; }
async function refresh() {
  if (busy.value || isDemo) return;
  busy.value = true; errors.value = [];
  const errorsFound: string[] = [];
  const read = async <T,>(label: string, path: string) => {
    try { return await request<T>(path); } catch (reason) { errorsFound.push(label + "：" + messageOf(reason)); return undefined; }
  };
  stats.value = await read<Stats>("存储", "admin/stats");
  mcp.value = await read<Mcp>("MCP", "mcp/status");
  report.value = await read<Report>("诊断", "admin/diagnostics");
  ledger.value = await read<LedgerSummary>("请求台账", "admin/request-ledger/summary?window=" + encodeURIComponent(window.value));
  errors.value = errorsFound; busy.value = false;
}
async function loadLedger() {
  ledgerBusy.value = true;
  try {
    ledger.value = await request<LedgerSummary>("admin/request-ledger/summary?window=" + encodeURIComponent(window.value));
  } catch (reason) { errors.value = ["请求台账：" + messageOf(reason)]; }
  finally { ledgerBusy.value = false; }
}
async function setWindow(value: string) { window.value = value; rows.value = []; next.value = null; activeModule.value = ""; await loadLedger(); }
async function openModule(module: string) {
  activeModule.value = module; rows.value = []; next.value = null; receipt.value = undefined;
  try {
    const data = await request<{ items: LedgerRow[]; next: string | null }>(
      "admin/request-ledger/requests?module=" + encodeURIComponent(module) + "&limit=20");
    rows.value = data.items; next.value = data.next;
  } catch (reason) { errors.value = ["请求明细：" + messageOf(reason)]; }
}
async function more() {
  if (!next.value) return;
  try {
    const data = await request<{ items: LedgerRow[]; next: string | null }>(
      "admin/request-ledger/requests?module=" + encodeURIComponent(activeModule.value) + "&before=" + encodeURIComponent(next.value) + "&limit=20");
    rows.value = [...rows.value, ...data.items]; next.value = data.next;
  } catch (reason) { errors.value = ["请求明细：" + messageOf(reason)]; }
}
async function openReceipt(requestId: string) {
  try {
    const data = await request<{ item: Receipt }>("admin/request-ledger/requests/" + encodeURIComponent(requestId));
    receipt.value = data.item;
  } catch (reason) { errors.value = ["回执：" + messageOf(reason)]; }
}
function download() {
  if (!report.value) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(report.value, null, 2)], { type: "application/json" }));
  const link = document.createElement("a"); link.href = url; link.download = "shilie-diagnostics.json"; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
onMounted(refresh);
</script>
<template>
  <section class="business-stack">
    <p v-if="isDemo">演示不读取真实服务诊断。</p>
    <template v-else>
      <div class="business-actions"><button type="button" class="secondary" :disabled="busy" @click="refresh">刷新诊断</button>
        <button type="button" class="secondary" :disabled="busy || !report" @click="download">下载诊断报告</button></div>
      <p v-if="busy" role="status">正在读取诊断…</p>
      <ul v-if="errors.length" role="alert" class="form-error"><li v-for="error in errors" :key="error">{{ error }}</li></ul>

      <article v-if="ledger" class="business-panel glass">
        <h2>请求台账 · 按模块看问题</h2>
        <p class="muted">每条请求只记路径、状态、业务码、耗时与身份类别（不含正文 / cookie / IP），保留 {{ ledger.self.retention_days }} 天。点模块看明细，点错误看回执。</p>
        <div class="business-actions">
          <button v-for="item in windows" :key="item" type="button" :class="item === window ? 'primary' : 'secondary'"
            :disabled="ledgerBusy" @click="setWindow(item)">{{ item }}</button>
          <button type="button" class="secondary" :disabled="ledgerBusy" @click="loadLedger">刷新台账</button>
        </div>
        <p v-if="!ledger.self.available" role="alert" class="form-error">台账不可用：{{ ledger.self.last_error || '表未创建或运行角色无权限' }}（业务请求不受影响）</p>
        <p v-if="ledger.sampling && ledger.sampling.mode !== 'all'" class="ledger-sample">采样已开启（{{ ledger.sampling.mode }}）：只记录错误与慢请求，启动后跳过 {{ ledger.sampling.skipped }} 条；错误率与 p95 不代表全局，判定只按 5xx 次数。</p>
        <p v-if="ledger.attention.length" role="alert" class="ledger-alert">需要关注：<template v-for="(item, i) in ledger.attention" :key="item.module">{{ i ? "；" : "" }}{{ item.label }}（{{ item.reasons.join("、") }}）</template></p>
        <p>窗口内请求 {{ ledger.totals.requests }} · 出错 {{ ledger.totals.errors }}（{{ ledger.totals.error_rate === null ? '采样不计' : ledger.totals.error_rate + '%' }}） · 队列 {{ ledger.self.queued }} · 丢弃 {{ ledger.self.dropped }} · 落库失败 {{ ledger.self.flush_failures }}</p>
        <p class="muted">判定阈值：5xx ≥ {{ ledger.thresholds.problem_5xx }} 次、错误率 ≥ {{ ledger.thresholds.problem_error_rate }}% 或 p95 ≥ {{ ledger.thresholds.problem_p95_ms }}ms 记为问题；错误率 ≥ {{ ledger.thresholds.attention_error_rate }}% 或 p95 ≥ {{ ledger.thresholds.attention_p95_ms }}ms 记为留意（5 条以上样本才按错误率判定）。</p>
        <p v-if="!ledger.modules.length" class="muted">这个窗口还没有请求记录。</p>
        <ul v-else class="simple-list">
          <li v-for="item in ledger.modules" :key="item.module">
            <button type="button" class="secondary" @click="openModule(item.module)">
              <span class="ledger-level" :class="'level-' + item.health.level">{{ item.health.level === 'problem' ? '问题' : item.health.level === 'attention' ? '留意' : '正常' }}</span>
              {{ item.label }} · {{ item.module }}
            </button>
            <span>请求 {{ item.requests }} · 4xx {{ item.client_errors }} · 5xx {{ item.server_errors }} · 错误率 {{ item.error_rate === null ? '—' : item.error_rate + '%' }} · p95 {{ item.p95_ms === null ? '—' : item.p95_ms + 'ms' }} · 最慢 {{ item.max_ms }}ms<span v-if="item.health.reasons.length" class="muted"> · {{ item.health.reasons.join('、') }}</span></span>
            <button v-if="item.last_error" type="button" class="status-pill" @click="openReceipt(item.last_error.request_id)">
              最近问题 {{ item.last_error.code || item.last_error.status }} · {{ time(item.last_error.at) }}
            </button>
          </li>
        </ul>
        <p v-if="ledger.top_codes.length" class="muted">高频错误码：<template v-for="(code, i) in ledger.top_codes" :key="code.code">{{ i ? ' · ' : '' }}{{ code.code }} × {{ code.count }}</template></p>
        <p v-if="ledger.top_codes.length && ledger.top_codes[0].hint" class="muted">处置提示：{{ ledger.top_codes[0].hint }}</p>

        <details v-if="rows.length" open>
          <summary>{{ activeModule || '全部' }} 的最近请求（{{ rows.length }}）</summary>
          <ul class="simple-list">
            <li v-for="row in rows" :key="row.id">
              <button type="button" class="secondary" @click="openReceipt(row.request_id)">{{ row.method }} {{ row.path }}</button>
              <span>{{ row.status }}{{ row.code ? ' · ' + row.code : '' }} · {{ row.duration_ms }}ms · {{ row.actor_kind }} · {{ time(row.at) }}</span>
            </li>
          </ul>
          <p v-if="next"><button type="button" class="secondary" @click="more">读取更早</button></p>
        </details>

        <article v-if="receipt" class="business-panel">
          <h3>请求回执 · {{ receipt.request_id }}</h3>
          <dl class="business-fields">
            <dt>结果</dt><dd>{{ receipt.status }} · {{ receipt.code || '无业务码' }} · {{ receipt.outcome }}</dd>
            <dt>方法 / 路径</dt><dd>{{ receipt.method }} {{ receipt.path }}</dd>
            <dt>耗时</dt><dd>{{ receipt.duration_ms }}ms</dd>
            <dt>身份类别</dt><dd>{{ receipt.actor_kind }}</dd>
            <dt>时间</dt><dd>{{ time(receipt.at) }}</dd>
            <dt>处置提示</dt><dd>{{ receipt.hint || '暂无针对性提示，按 request_id 查服务端日志。' }}</dd>
          </dl>
          <button type="button" class="secondary" @click="receipt = undefined">关闭回执</button>
        </article>
      </article>

      <article v-if="stats" class="business-panel glass"><h2>存储与鉴权</h2>
        <p>{{ stats.storage }} · 阶段 {{ stats.stages_count }} · 限流 {{ stats.rate_limit_per_minute }}/分钟 · {{ stats.auth_enabled ? '鉴权开启' : '未开启鉴权' }} · {{ stats.llm_configured ? '已配置模型' : '未配置模型' }}</p>
        <p v-if="stats.vector">向量库：{{ stats.vector.available ? '可用' : '不可用 · ' + (stats.vector.reason || '原因未知') }}</p>
        <dl class="business-fields"><template v-for="(count,kind) in stats.kinds" :key="kind"><dt>{{ kind }}</dt><dd>有效 {{ count.active }} · 归档 {{ count.trash }}</dd></template></dl>
      </article>
      <article v-if="mcp" class="business-panel glass"><h2>MCP 服务</h2><p>{{ mcp.server }} · {{ mcp.transport }} · {{ mcp.mount }}</p>
        <ul><li v-for="tool in mcp.tools" :key="tool.name">{{ tool.name }} · {{ tool.enabled ? '启用' : '关闭' }} · {{ tool.permission }}</li></ul></article>
      <article v-if="report" class="business-panel glass"><h2>运行诊断：{{ report.passed ? '通过' : '存在待处理项' }}</h2>
        <p>{{ report.profile }} · {{ report.request_id }}</p>
        <ul><li v-for="(item,i) in report.checks" :key="i" :class="{ 'form-error': item.status === 'fail' }">{{ item.id }} · {{ item.status }} · {{ item.message }}</li></ul></article>
    </template>
  </section>
</template>
