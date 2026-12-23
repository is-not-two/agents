<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { ArrowRight, CalendarDays, CheckCircle2, Map, RefreshCw, Sparkles } from "lucide-vue-next";
import StarterTemplates from "@/components/StarterTemplates.vue";
import { messageOf, request } from "@/api";

type Task = { id: string; title: string; done: boolean; due_date?: string; priority?: string; state?: string };
type Plan = {
  id: string;
  version: number;
  data: {
    title: string;
    kind?: string;
    description?: string;
    progress?: { done: number; total: number };
    acts?: { id: string; title: string; nodes?: Task[] }[];
  };
};

const plans = ref<Plan[]>([]);
const loading = ref(true);
const error = ref("");
const priorityRank: Record<string, number> = { p0: 0, p1: 1, p2: 2, p3: 3, p4: 4 };

async function load() {
  loading.value = true;
  error.value = "";
  try {
    plans.value = await request<Plan[]>("plans");
  } catch (reason) {
    error.value = messageOf(reason);
  } finally {
    loading.value = false;
  }
}

onMounted(() => { void load(); });

const openTasks = computed(() => plans.value
  .flatMap(plan => (plan.data.acts ?? []).flatMap(act => (act.nodes ?? [])
    .filter(task => !task.done && task.state !== "locked")
    .map(task => ({ ...task, planId: plan.id, planTitle: plan.data.title }))))
  .sort((a, b) => {
    const da = a.due_date || "9999-99-99";
    const db = b.due_date || "9999-99-99";
    if (da !== db) return da.localeCompare(db);
    return (priorityRank[a.priority ?? ""] ?? 9) - (priorityRank[b.priority ?? ""] ?? 9);
  }));
const nextTask = computed(() => openTasks.value[0]);
const visiblePlans = computed(() => plans.value.slice(0, 4));

function planProgress(plan: Plan) {
  const nodes = (plan.data.acts ?? []).flatMap(act => act.nodes ?? []);
  const total = nodes.length;
  const done = nodes.filter(node => node.done).length;
  return { done, total, ratio: total ? Math.round(done / total * 100) : 0 };
}
function kindLabel(plan: Plan) { return plan.data.kind === "side" ? "支线" : "主线"; }
function nextHref(task: { planId: string; id: string }) {
  return { path: "/module/planning", query: { plan: task.planId, task: task.id } };
}
function scrollToPlans() {
  document.getElementById("focus-plans")?.scrollIntoView({ behavior: "smooth", block: "start" });
}
</script>

<template>
  <div class="focus-home">
    <section class="fh-hero" aria-labelledby="fh-hero-title">
      <div class="fh-hero-copy">
        <p class="fh-kicker"><Sparkles :size="14" aria-hidden="true" /> 时列 · 专注版</p>
        <h1 id="fh-hero-title">把想做的事，<br /><em>聊成今天的一步。</em></h1>
        <p class="fh-lead">只留下最重要的三步：说清你想去哪、收好 AI 给你的计划、然后完成眼前这一件事。</p>
        <div class="fh-actions">
          <RouterLink class="fh-btn fh-btn-primary" to="/module/cocreate"><Sparkles :size="17" aria-hidden="true" /> 开始 AI 共创</RouterLink>
          <button class="fh-btn fh-btn-ghost" type="button" @click="scrollToPlans">看看我的规划</button>
        </div>
        <p class="fh-note">不用会写提示词。也可以从下面的官方示例开始，只预填输入框，不会自动发送或保存。</p>
      </div>
      <aside class="fh-next" aria-live="polite" aria-label="下一步">
        <div class="fh-next-head">
          <span>下一步</span>
          <RouterLink to="/module/planning" class="fh-next-more-link">全部规划 <ArrowRight :size="14" aria-hidden="true" /></RouterLink>
        </div>
        <template v-if="loading">
          <p class="fh-next-empty">正在读取你的规划…</p>
        </template>
        <template v-else-if="error">
          <p class="fh-next-empty" role="alert">{{ error }}</p>
          <button class="fh-next-retry" type="button" @click="load"><RefreshCw :size="14" aria-hidden="true" /> 重新读取</button>
        </template>
        <template v-else-if="nextTask">
          <p class="fh-next-label">当前可以先做的</p>
          <h2>{{ nextTask.title }}</h2>
          <p class="fh-next-meta">
            <span><Map :size="14" aria-hidden="true" /> {{ nextTask.planTitle }}</span>
            <span v-if="nextTask.due_date"><CalendarDays :size="14" aria-hidden="true" /> {{ nextTask.due_date }}</span>
          </p>
          <RouterLink class="fh-next-cta" :to="nextHref(nextTask)">去完成这一步 <ArrowRight :size="16" aria-hidden="true" /></RouterLink>
          <p v-if="openTasks.length > 1" class="fh-next-remaining">后面还有 {{ openTasks.length - 1 }} 件已解锁的事</p>
        </template>
        <template v-else>
          <p class="fh-next-label">今天，从一个想法开始</p>
          <h2>还没有待办步骤。</h2>
          <p class="fh-next-desc">把最近总挂在心上的那件事告诉 AI，先拿到一份可以自己改的初步计划。</p>
          <RouterLink class="fh-next-cta" to="/module/cocreate">去聊聊看 <ArrowRight :size="16" aria-hidden="true" /></RouterLink>
        </template>
      </aside>
    </section>

    <section class="fh-starters" aria-label="官方示例">
      <StarterTemplates />
    </section>

    <section id="focus-plans" class="fh-plans" aria-labelledby="fh-plans-title">
      <div class="fh-section-head">
        <div>
          <p class="fh-section-kicker">已经在手的事</p>
          <h2 id="fh-plans-title">我的规划</h2>
        </div>
        <RouterLink class="fh-text-link" to="/module/planning">打开规划页 <ArrowRight :size="15" aria-hidden="true" /></RouterLink>
      </div>
      <div v-if="loading" class="fh-state">正在读取你的规划…</div>
      <div v-else-if="error" class="fh-state">
        <span role="alert">{{ error }}</span>
        <button class="fh-btn fh-btn-ghost" type="button" @click="load"><RefreshCw :size="15" aria-hidden="true" /> 重试</button>
      </div>
      <div v-else-if="!plans.length" class="fh-empty">
        <div>
          <h3>这里还是空的</h3>
          <p>选上面任意一个示例，或直接对 AI 说出你的目标。只有你确认保存后，计划才会出现在这里。</p>
        </div>
        <RouterLink class="fh-btn fh-btn-ghost" to="/module/cocreate"><Sparkles :size="16" aria-hidden="true" /> 开始第一份规划</RouterLink>
      </div>
      <ul v-else class="fh-plan-list">
        <li v-for="plan in visiblePlans" :key="plan.id" class="fh-plan-card">
          <div class="fh-plan-top">
            <span class="fh-plan-kind">{{ kindLabel(plan) }}</span>
            <h3>{{ plan.data.title }}</h3>
          </div>
          <p class="fh-plan-desc">{{ plan.data.description || "还没有补充说明。" }}</p>
          <div class="fh-progress-row">
            <div class="fh-bar" role="progressbar" :aria-valuemin="0" :aria-valuemax="100" :aria-valuenow="planProgress(plan).ratio" :aria-label="`${plan.data.title} 完成进度`">
              <span :style="{ width: planProgress(plan).ratio + '%' }"></span>
            </div>
            <span class="fh-progress-text">{{ planProgress(plan).done }} / {{ planProgress(plan).total }} 步</span>
          </div>
          <RouterLink class="fh-text-link fh-plan-link" :to="{ path: '/module/planning', query: { plan: plan.id } }">查看步骤 <ArrowRight :size="15" aria-hidden="true" /></RouterLink>
        </li>
      </ul>
    </section>

    <p class="fh-boundary">
      <CheckCircle2 :size="15" aria-hidden="true" />
      <span>专注版只开放「共创 → 保存 → 执行」这条链路。心愿与日记在私密区单独保存；其他工具仍在原工作台，没有搬到这个入口。</span>
    </p>
  </div>
</template>

<style scoped>
.focus-home { min-width: 0; }
.fh-hero {
  position: relative; overflow: hidden; isolation: isolate;
  display: grid; grid-template-columns: minmax(0, 1.16fr) minmax(0, .84fr);
  align-items: center; gap: clamp(22px, 4vw, 54px);
  padding: clamp(24px, 4vw, 48px) clamp(20px, 4vw, 50px);
  border-radius: 26px; border: 1px solid rgba(255, 255, 255, .85);
  background: linear-gradient(135deg, rgba(255, 252, 246, .97), rgba(248, 235, 220, .9));
  box-shadow: 0 26px 60px -44px rgba(86, 54, 33, .6);
}
.fh-hero::after {
  content: ""; position: absolute; z-index: -1; right: -130px; top: -150px; width: 380px; height: 380px;
  border-radius: 50%; background: radial-gradient(circle at 35% 35%, rgba(220, 163, 113, .38), rgba(220, 163, 113, 0) 68%);
  pointer-events: none;
}
.fh-kicker {
  display: inline-flex; align-items: center; gap: 7px; margin: 0; color: var(--focus-accent-ink);
  font-size: 12.5px; font-weight: 700; letter-spacing: .12em;
}
.fh-hero h1 {
  margin: 14px 0 16px; color: var(--focus-ink);
  font: 700 clamp(34px, 4.7vw, 56px)/1.18 var(--focus-serif); letter-spacing: -.035em;
}
.fh-hero h1 em { font-style: normal; color: var(--focus-accent); }
.fh-lead { margin: 0; max-width: 34em; color: var(--focus-muted); font-size: 15.5px; line-height: 1.85; }
.fh-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 24px; }
.fh-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 46px; padding: 0 18px;
  border-radius: 12px; border: 1px solid transparent; font-family: var(--focus-sans);
  font-size: 14px; font-weight: 700; line-height: 1; text-decoration: none; white-space: nowrap; cursor: pointer;
  transition: transform .15s ease, background .15s ease, border-color .15s ease;
}
.fh-btn-primary { background: var(--focus-deep); border-color: var(--focus-deep); color: #fff9f1; }
.fh-btn-primary:hover { background: #3b3029; transform: translateY(-1px); }
.fh-btn-ghost { background: rgba(255, 253, 248, .72); border-color: var(--focus-line); color: var(--focus-ink); }
.fh-btn-ghost:hover { background: var(--focus-surface); border-color: #d8c5ad; }
.fh-btn:focus-visible, .fh-next-cta:focus-visible, .fh-next-retry:focus-visible, .fh-text-link:focus-visible, .fh-next-more-link:focus-visible {
  outline: 2px solid var(--focus-accent); outline-offset: 3px;
}
.fh-note { margin: 15px 0 0; max-width: 36em; color: var(--focus-muted); font-size: 12.5px; line-height: 1.75; }

.fh-next {
  position: relative; min-width: 0; padding: 22px 24px 24px; border-radius: 20px;
  background: var(--focus-deep); color: #fbf1e3;
  box-shadow: 0 22px 44px -30px rgba(30, 20, 12, .75);
}
.fh-next-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 20px; }
.fh-next-head > span { color: #e8c9a8; font-size: 12px; font-weight: 700; letter-spacing: .18em; }
.fh-next-more-link {
  display: inline-flex; align-items: center; gap: 4px; color: #d8c8b8; font-size: 12px; text-decoration: none; white-space: nowrap;
}
.fh-next-more-link:hover { color: #fff3e4; }
.fh-next-label { margin: 0 0 8px; color: #e8c9a8; font-size: 12.5px; letter-spacing: .04em; }
.fh-next h2 {
  margin: 0; color: #fff8ee; font: 700 clamp(22px, 2.5vw, 29px)/1.42 var(--focus-serif);
  letter-spacing: -.01em; overflow-wrap: anywhere;
}
.fh-next-meta { display: flex; flex-wrap: wrap; gap: 6px 14px; margin: 12px 0 0; color: #d8c8b8; font-size: 12.5px; line-height: 1.6; }
.fh-next-meta span { display: inline-flex; align-items: center; gap: 5px; min-width: 0; overflow-wrap: anywhere; }
.fh-next-desc { margin: 10px 0 0; color: #d8c8b8; font-size: 13.5px; line-height: 1.75; }
.fh-next-cta {
  display: inline-flex; align-items: center; gap: 7px; margin-top: 20px; min-height: 42px; padding: 0 15px;
  border-radius: 11px; background: #f3d9bc; color: #32251c; font-size: 13.5px; font-weight: 700; text-decoration: none;
}
.fh-next-cta:hover { background: #fbe8d4; }
.fh-next-remaining { margin: 12px 0 0; color: #bcae9f; font-size: 12px; }
.fh-next-empty { margin: 8px 0 0; color: #d8c8b8; font-size: 13.5px; line-height: 1.8; }
.fh-next-retry {
  display: inline-flex; align-items: center; gap: 6px; margin-top: 14px; min-height: 38px; padding: 0 12px;
  border: 1px solid rgba(243, 217, 188, .5); border-radius: 10px; background: transparent; color: #f3d9bc; font-size: 13px; cursor: pointer;
}

.fh-starters { margin-top: 26px; }
.fh-plans { margin-top: 34px; scroll-margin-top: 86px; }
.fh-section-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px 20px; flex-wrap: wrap; margin-bottom: 14px; }
.fh-section-kicker { margin: 0 0 4px; color: var(--focus-accent-ink); font-size: 12px; font-weight: 700; letter-spacing: .12em; }
.fh-section-head h2 { margin: 0; color: var(--focus-ink); font: 700 clamp(24px, 3vw, 31px)/1.25 var(--focus-serif); }
.fh-text-link {
  display: inline-flex; align-items: center; gap: 5px; color: var(--focus-accent-ink); font-size: 13.5px; font-weight: 600;
  text-decoration: none; white-space: nowrap;
}
.fh-text-link:hover { text-decoration: underline; text-underline-offset: 3px; }
.fh-state {
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 18px 20px; border-radius: 16px;
  border: 1px solid var(--focus-line); background: rgba(255, 253, 248, .72); color: var(--focus-muted); font-size: 13.5px;
}
.fh-empty {
  display: flex; align-items: center; justify-content: space-between; gap: 16px 24px; flex-wrap: wrap;
  padding: 22px 24px; border-radius: 18px; border: 1px dashed #d8c5ad; background: rgba(255, 253, 248, .55);
}
.fh-empty h3 { margin: 0 0 4px; font: 700 19px/1.4 var(--focus-serif); color: var(--focus-ink); }
.fh-empty p { margin: 0; max-width: 38em; color: var(--focus-muted); font-size: 13.5px; line-height: 1.75; }
.fh-plan-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0; padding: 0; list-style: none; }
.fh-plan-card {
  display: flex; flex-direction: column; min-width: 0; padding: 18px 20px 16px; border-radius: 18px;
  border: 1px solid var(--focus-line); background: rgba(255, 253, 248, .86);
  box-shadow: 0 16px 34px -30px rgba(86, 54, 33, .45);
}
.fh-plan-top { display: flex; align-items: flex-start; gap: 9px; min-width: 0; }
.fh-plan-kind {
  flex: none; margin-top: 4px; padding: 2px 8px; border-radius: 999px; border: 1px solid #e3cdb3;
  background: #fbf2e6; color: #835028; font-size: 11px; font-weight: 700; line-height: 1.5;
}
.fh-plan-top h3 { margin: 0; min-width: 0; color: var(--focus-ink); font: 700 19px/1.45 var(--focus-serif); overflow-wrap: anywhere; }
.fh-plan-desc {
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  margin: 8px 0 0; color: var(--focus-muted); font-size: 13px; line-height: 1.72; overflow-wrap: anywhere;
}
.fh-progress-row { display: flex; align-items: center; gap: 10px; margin-top: 15px; }
.fh-bar { flex: 1 1 auto; min-width: 0; height: 6px; border-radius: 999px; background: #efe4d6; overflow: hidden; }
.fh-bar span { display: block; height: 100%; border-radius: inherit; background: linear-gradient(90deg, #b7683e, #cf8a58); }
.fh-progress-text { flex: none; color: var(--focus-muted); font-size: 12px; white-space: nowrap; }
.fh-plan-link { margin-top: 13px; align-self: flex-start; font-size: 13px; }
.fh-boundary {
  display: flex; align-items: flex-start; justify-content: center; gap: 8px; margin: 30px 0 0; padding-top: 18px;
  border-top: 1px solid var(--focus-line); color: var(--focus-muted); font-size: 12px; line-height: 1.75;
}
.fh-boundary svg { flex: none; margin-top: 2px; color: var(--focus-accent); }

@media (max-width: 920px) {
  .fh-hero { grid-template-columns: minmax(0, 1fr); gap: 24px; }
}
@media (max-width: 760px) {
  .fh-plan-list { grid-template-columns: minmax(0, 1fr); }
  .fh-hero { padding: 22px 18px 20px; border-radius: 22px; }
  .fh-hero h1 { font-size: clamp(31px, 9.2vw, 40px); margin-top: 12px; }
  .fh-lead { font-size: 14.5px; }
  .fh-next { padding: 20px 18px 20px; border-radius: 17px; }
  .fh-empty { padding: 18px; }
  .fh-plan-card { padding: 16px 16px 14px; }
  .fh-boundary { justify-content: flex-start; }
}
@media (prefers-reduced-motion: reduce) {
  .fh-btn, .fh-next-cta { transition: none; }
  .fh-btn-primary:hover { transform: none; }
}
</style>
