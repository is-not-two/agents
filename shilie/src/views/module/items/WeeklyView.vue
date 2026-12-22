<script setup lang="ts">
import { onMounted, ref } from "vue";
import { messageOf, request, send } from "@/api";
import { labels } from "./jobs-data";
import MarkdownText from "@/components/markdown";
import { dateText } from "@/records";
type Week = { week_start: string; as_of: string; metrics: Record<string, number | null>; pipeline_current: Record<string, number>;
  top_questions: { question: string; count: number }[]; top_weak_points: { point: string; count: number }[];
  notes: string[]; markdown?: string; status?: string };
const data = ref<{ current: Week; saved: Week | null; stale: boolean }>(), day = ref("");
const error = ref(""), notice = ref(""), busy = ref(false);
const metrics = { applications_submitted: "本周投递", interviews_recorded: "本周面试复盘", cohort_interviewed: "投递组已记录面试",
  reviews_recorded: "本周复习", knowledge_added: "本周新增知识", plan_completion_events: "规划完成事件", followups_due: "当前待跟进", reviews_due: "当前待复习" };
const path = "jobs/report/weekly";
function metricText(key: string, value: number | null | undefined) {
  if (key === "cohort_interview_rate") return value == null ? "无分母" : (value * 100).toFixed(1) + "%";
  return value == null ? "—" : String(value);
}
function hasItems(value: unknown) {
  return !!value && (Array.isArray(value) ? value.length > 0 : Object.keys(value as Record<string, unknown>).length > 0);
}
async function action(mode: "read" | "statistics" | "model" | "repeat" | "notify" = "read") {
  if (busy.value) return;
  const model = mode === "model" || mode === "repeat";
  if (model && !confirm(mode === "repeat" ? "重新发送本周统计给模型？这可能重复收费。" : "允许将本周统计发送给已配置的模型？")) return;
  if (mode === "notify" && !confirm("生成纯统计周报并加入通知队列？入队不会立即发送。")) return;
  busy.value = true; error.value = ""; notice.value = "";
  try {
    if (mode === "notify") {
      await send(path + "/notify", { day: day.value, confirmation: "加入周报通知队列" }); notice.value = "已加入通知队列，未发送。";
    } else if (mode !== "read") {
      await send(path, { day: day.value, mode: model ? "model" : "statistics",
        confirmation: model ? "发送统计进行周报增强" : "生成并保存周报", request_id: mode === "repeat" ? crypto.randomUUID() : "" });
    }
    data.value = await request(path + "?" + new URLSearchParams({ day: day.value }));
    if (!day.value) day.value = data.value?.current.week_start || "";
  } catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}
function download() {
  const saved = data.value?.saved;
  if (!saved?.markdown) return;
  const url = URL.createObjectURL(new Blob([saved.markdown], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a"); link.href = url; link.download = "shilie-week-" + saved.week_start + ".md"; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
onMounted(() => action());
</script>
<template>
  <section class="business-stack">
    <form class="business-form glass" @submit.prevent="action()">
      <label>周内任意日期<input v-model="day" type="date" :disabled="busy" /></label>
      <div class="business-actions"><button class="secondary" :disabled="busy">查看这一周</button></div>
    </form>
    <p v-if="busy" role="status">正在处理周报…</p><p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <article v-if="data" class="business-panel glass weekly-report">
      <header class="weekly-head">
        <div><p class="weekly-kicker">周报</p><h2>{{ data.current.week_start }} 起的一周</h2></div>
        <p class="weekly-asof">截至 {{ dateText(data.current.as_of) }}</p>
      </header>
      <dl class="weekly-metrics">
        <div v-for="(label, key) in metrics" :key="key" class="weekly-metric">
          <dt>{{ label }}</dt><dd>{{ metricText(String(key), data.current.metrics[key]) }}</dd>
        </div>
        <div class="weekly-metric"><dt>累计进面率</dt><dd>{{ metricText("cohort_interview_rate", data.current.metrics.cohort_interview_rate) }}</dd></div>
      </dl>
      <div class="weekly-sections">
        <section class="weekly-section">
          <h3>当前管道分布</h3>
          <ul v-if="hasItems(data.current.pipeline_current)" class="weekly-count-list">
            <li v-for="(count, key) in data.current.pipeline_current" :key="key"><span>{{ labels[key] || key }}</span><strong>{{ count }}</strong></li>
          </ul>
          <p v-else class="weekly-empty">还没有进入流程的投递。记录投递后，这里会显示各阶段的数量。</p>
        </section>
        <section class="weekly-section">
          <h3>高频追问</h3>
          <ul v-if="data.current.top_questions.length" class="weekly-count-list">
            <li v-for="item in data.current.top_questions" :key="item.question"><span>{{ item.question }}</span><strong>{{ item.count }} 次</strong></li>
          </ul>
          <p v-else class="weekly-empty">还没有面试复盘数据。记录面试中被问到的问题后，这里会汇总出现最多的追问。</p>
        </section>
        <section class="weekly-section">
          <h3>薄弱点</h3>
          <ul v-if="data.current.top_weak_points.length" class="weekly-count-list">
            <li v-for="item in data.current.top_weak_points" :key="item.point"><span>{{ item.point }}</span><strong>{{ item.count }} 次</strong></li>
          </ul>
          <p v-else class="weekly-empty">还没有复盘记录的薄弱点。完成面试复盘并标记薄弱项后，这里会列出最需要关注的内容。</p>
        </section>
      </div>
      <details v-if="data.current.notes.length" class="weekly-notes">
        <summary>统计口径与说明</summary>
        <ul><li v-for="note in data.current.notes" :key="note">{{ note }}</li></ul>
      </details>
      <div class="business-actions weekly-actions"><button class="primary" type="button" :disabled="busy" @click="action('statistics')">保存纯统计周报</button>
        <button class="secondary" type="button" :disabled="busy" @click="action('model')">模型排序关注项</button>
        <button v-if="data.saved?.status === 'running'" class="secondary" type="button" :disabled="busy" @click="action('repeat')">核对后重新调用模型</button>
        <button class="secondary" type="button" :disabled="busy" @click="action('notify')">加入通知队列</button></div>
    </article>
    <article v-if="data" class="business-panel glass"><h2>已保存周报</h2>
      <p v-if="data.stale" class="form-hint">记录已变化。下面是留档快照，不会自动覆盖。</p>
      <p v-if="data.saved?.status === 'running'" class="form-hint">上次模型请求未记账，不会自动重复发送。</p>
      <template v-if="data.saved?.markdown"><MarkdownText :text="data.saved.markdown" /><div class="business-actions"><button type="button" class="secondary" @click="download">下载 Markdown</button></div></template>
      <p v-else class="weekly-empty">这周还没有留档。需要保留本周统计时，可点上方“保存纯统计周报”。</p>
    </article>
  </section>
</template>

<style scoped>
.weekly-report { display: grid; gap: 18px; }
.weekly-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 10px 18px; flex-wrap: wrap; }
.weekly-head h2 { margin: 2px 0 0; }
.weekly-kicker { margin: 0; font-size: 12px; font-weight: 700; letter-spacing: .16em; color: var(--accent-ink); }
.weekly-asof { margin: 0; font-size: 13px; color: var(--muted); }
.weekly-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 0; }
.weekly-metric { display: grid; gap: 5px; min-width: 0; padding: 13px 15px; border: 1px solid var(--stroke); border-radius: 12px; background: color-mix(in srgb, var(--solid) 72%, transparent); }
.weekly-metric dt { font-size: 13px; font-weight: 500; color: var(--muted); }
.weekly-metric dd { margin: 0; font: 700 25px/1.2 var(--serif); color: var(--ink); font-variant-numeric: tabular-nums; }
.weekly-sections { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.weekly-section { min-width: 0; padding: 14px 16px; border: 1px solid var(--stroke); border-radius: 12px; background: color-mix(in srgb, var(--solid) 55%, transparent); }
.weekly-section h3 { margin: 0 0 9px; font: 700 17px/1.35 var(--serif); }
.weekly-count-list { display: grid; gap: 7px; margin: 0; padding: 0; list-style: none; }
.weekly-count-list li { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; padding-top: 7px; border-top: 1px solid color-mix(in srgb, var(--stroke) 65%, transparent); font-size: 14px; }
.weekly-count-list li:first-child { padding-top: 0; border-top: 0; }
.weekly-count-list strong { flex: none; color: var(--accent-ink); font-variant-numeric: tabular-nums; }
.weekly-empty { margin: 0; padding: 10px 0 2px; font-size: 13px; line-height: 1.7; color: var(--muted); }
.weekly-notes { padding: 10px 14px; border: 1px solid var(--stroke); border-radius: 10px; background: color-mix(in srgb, var(--solid) 40%, transparent); font-size: 13px; color: var(--muted); }
.weekly-notes summary { cursor: pointer; font-weight: 600; }
.weekly-notes ul { margin: 8px 0 0; padding-left: 1.3em; line-height: 1.7; }
.weekly-actions { margin-top: 4px; }
@media (max-width: 900px) {
  .weekly-sections { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 640px) {
  .weekly-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .weekly-metric { padding: 11px 12px; }
  .weekly-metric dd { font-size: 22px; }
}
</style>
