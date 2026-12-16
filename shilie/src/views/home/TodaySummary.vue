<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { request } from "@/api";
import type { Row } from "@/records";
import { getJobs, labels } from "@/views/module/items/jobs-data";
import type { Overview } from "@/views/module/items/jobs-data";
type Task = { id: string; title: string; due_date: string; done: boolean };
type Plan = Row<{ title: string; acts: { nodes: Task[] }[] }>;
type Note = Row<{ title: string }>;
const plans = ref<Plan[]>(), notes = ref<Note[]>(), jobs = ref<Overview>(), busy = ref(true);
function localDay(now: Date) {
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(part => String(part).padStart(2, "0")).join("-");
}
const due = computed(() => {
  const today = localDay(new Date());
  return (plans.value || []).flatMap(plan => plan.data.acts.flatMap(act => act.nodes
    .filter(task => !task.done && task.due_date === today)
    .map(task => ({ ...task, planId: plan.id, planTitle: plan.data.title })))).slice(0, 5);
});
/** 今日跟进：服务端已经按 follow_up_at <= now 算好 due_application_ids，这里只做展示。 */
const followUps = computed(() => {
  const overview = jobs.value;
  if (!overview) return [];
  const ids = new Set(overview.due_application_ids || []);
  return (overview.application || [])
    .filter(app => ids.has(app.id))
    .sort((a, b) => String(a.data.follow_up_at || "").localeCompare(String(b.data.follow_up_at || "")))
    .slice(0, 5);
});
const latest = computed(() => [...(notes.value || [])]
  .sort((a, b) => (Date.parse(b.updated_at || "") || 0) - (Date.parse(a.updated_at || "") || 0)).slice(0, 3));
async function refresh() {
  busy.value = true;
  const [p, n, j] = await Promise.allSettled([request<Plan[]>("plans"), request<Note[]>("knowledge"), getJobs()]);
  plans.value = p.status === "fulfilled" ? p.value : undefined;
  notes.value = n.status === "fulfilled" ? n.value : undefined;
  jobs.value = j.status === "fulfilled" ? j.value : undefined;
  busy.value = false;
}
onMounted(refresh);
</script>

<template>
  <section class="today-summary" aria-label="今日工作区">
    <div class="today-grid">
      <article class="business-panel glass">
        <h2>今日到期</h2>
        <p v-if="busy" role="status">正在读取规划…</p>
        <p v-else-if="!plans">暂时无法读取规划。</p>
        <p v-else-if="!due.length">今天没有到期的未完成任务。</p>
        <ul v-else class="simple-list"><li v-for="task in due" :key="task.planId + ':' + task.id">
          <RouterLink :to="{ path: '/module/planning', query: { plan: task.planId, task: task.id } }">{{ task.title }}</RouterLink>
          <small> · {{ task.planTitle }}</small>
        </li></ul>
      </article>
      <article class="business-panel glass" data-test="today-followups">
        <h2>今日跟进</h2>
        <p v-if="busy" role="status">正在读取求职跟进…</p>
        <p v-else-if="!jobs">暂时无法读取求职跟进。</p>
        <p v-else-if="!followUps.length">今天没有到期的投递跟进。</p>
        <ul v-else class="simple-list"><li v-for="app in followUps" :key="app.id">
          <RouterLink :to="{ path: '/module/jobs', query: { status: 'due' } }">{{ app.data.title || '投递记录' }}</RouterLink>
          <small> · {{ labels[app.data.status] || app.data.status }}</small>
        </li></ul>
      </article>
      <article class="business-panel glass">
        <h2>最近笔记</h2>
        <p v-if="busy" role="status">正在读取笔记…</p>
        <p v-else-if="!notes">暂时无法读取笔记。</p>
        <p v-else-if="!latest.length">还没有笔记。</p>
        <ul v-else class="simple-list"><li v-for="note in latest" :key="note.id">
          <RouterLink :to="{ name: 'item-detail', params: { moduleId: 'knowledge', itemId: note.id } }">{{ note.data.title }}</RouterLink>
        </li></ul>
      </article>
    </div>
    <button v-if="!busy && (!plans || !notes || !jobs)" class="secondary" type="button" @click="refresh">重新读取今日工作区</button>
  </section>
</template>

<style scoped>
.today-summary { display: grid; gap: 10px; }
.today-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.today-summary > .secondary { justify-self: start; }
@media (max-width: 1000px) { .today-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
