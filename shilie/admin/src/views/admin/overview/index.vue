<script setup lang="ts">
import { computed, ref, onMounted } from "vue";
import { ElMessage } from "element-plus";
import { getAdminOverview, getModerationQueue, span, shortTime } from "@/api/admin";

defineOptions({ name: "AdminOverview" });

const loading = ref(true);
const failed = ref("");
const data = ref<any>({});
const queue = ref<any>({ posts: [], questions: [] });
const generatedAt = ref("");

const kpis = computed(() => {
  const m = data.value.members || {};
  const p = data.value.posts || {};
  const q = data.value.questions || {};
  const s = data.value.sessions || {};
  const a = data.value.audit || {};
  return [
    {
      label: "成员",
      value: m.total ?? 0,
      unit: "人",
      sub: `在岗 ${m.active ?? 0} · 停用 ${m.suspended ?? 0} · 含所有者 ${m.workspace_owner ?? 0}`
    },
    {
      label: "待审内容",
      value: (p.pending ?? 0) + (q.pending_visibility ?? 0),
      unit: "项",
      sub: `帖子 ${p.pending ?? 0} · 问题 ${q.pending_visibility ?? 0}`
    },
    {
      label: "在线会话",
      value: s.live ?? 0,
      unit: "个",
      sub: `涉及 ${s.members_with_live ?? 0} 名成员 · 过期 ${s.expired ?? 0}`
    },
    {
      label: "治理留痕",
      value: a.last_24h ?? 0,
      unit: "条",
      sub: `24 小时内 · 累计 ${a.total ?? 0} 条`
    }
  ];
});

/** 帖子与问题合并成一张待办表，按等待时长降序。 */
const backlog = computed(() => {
  const posts = (queue.value.posts || []).map((p: any) => ({
    kind: "帖子",
    id: p.id,
    title: p.title,
    author: p.author_name,
    state: p.state,
    waiting: p.waiting_seconds,
    version: p.version
  }));
  const questions = (queue.value.questions || []).map((q: any) => ({
    kind: "问题",
    id: q.id,
    title: q.title,
    author: q.author_name,
    state: q.visibility,
    waiting: q.waiting_seconds,
    version: q.version
  }));
  return [...posts, ...questions]
    .sort((a, b) => (b.waiting || 0) - (a.waiting || 0))
    .slice(0, 6);
});

const postRows = computed(() => {
  const p = data.value.posts || {};
  return [
    { key: "待审", value: p.pending ?? 0, hot: (p.pending ?? 0) > 0 },
    { key: "已发布", value: p.published ?? 0 },
    { key: "已驳回", value: p.rejected ?? 0 },
    { key: "已撤回", value: p.withdrawn ?? 0 },
    { key: "草稿", value: p.draft ?? 0 }
  ];
});

const inviteRow = computed(() => {
  const i = data.value.invitations || {};
  return { pending: i.pending ?? 0, next: i.next_expiry };
});

const recent = computed(() =>
  (data.value.recent_audit || []).map((a: any) => ({
    at: shortTime(a.created_at),
    actor: a.actor_name || "—",
    action: a.action,
    target: a.target_name || "—",
    reason: a.reason || "—"
  }))
);

const actionLabel: Record<string, string> = {
  suspend: "停用",
  restore: "恢复",
  set_role: "改角色",
  revoke_sessions: "踢下线"
};

async function load() {
  loading.value = true;
  failed.value = "";
  try {
    const [overview, backlogRes] = await Promise.all([
      getAdminOverview(),
      getModerationQueue(10)
    ]);
    if (!overview.success) {
      failed.value = overview.message;
      ElMessage.error(overview.message);
      return;
    }
    data.value = overview.data;
    generatedAt.value = shortTime(overview.data.generated_at);
    if (backlogRes.success) queue.value = backlogRes.data;
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div v-loading="loading" class="adm">
    <header class="adm-head">
      <div>
        <h1>组织总览</h1>
        <p class="sub">
          数据来自 <code>/api/community/admin/overview</code> · 生成于
          {{ generatedAt || "—" }} · 只读投影
        </p>
      </div>
      <div class="acts">
        <el-button :loading="loading" data-test="overview-refresh" @click="load">刷新</el-button>
      </div>
    </header>

    <el-alert
      v-if="failed"
      class="err"
      type="error"
      :closable="false"
      show-icon
      :title="failed"
      data-test="overview-error"
    />

    <div class="kpis" data-test="overview-kpis">
      <div v-for="k in kpis" :key="k.label" class="kpi">
        <small>{{ k.label }}</small>
        <b class="num">{{ k.value }}</b><em>{{ k.unit }}</em>
        <p>{{ k.sub }}</p>
      </div>
    </div>

    <div class="grid">
      <section class="panel">
        <div class="p-head">
          <h2>等你处理</h2>
          <span>按等待时长排序</span>
        </div>
        <ul v-if="backlog.length" class="queue" data-test="overview-backlog">
          <li v-for="item in backlog" :key="item.id">
            <i class="mark" :class="{ hot: (item.waiting || 0) > 86400 }" />
            <div>
              <b>{{ item.title }}</b>
              <small>{{ item.kind }} · {{ item.author }} · {{ item.state }} · v{{ item.version }}</small>
            </div>
            <time class="num">已等 {{ span(item.waiting) }}</time>
          </li>
        </ul>
        <p v-else class="empty" data-test="overview-backlog-empty">队列为空。</p>
      </section>

      <div class="stack">
        <section class="panel">
          <div class="p-head"><h2>内容分布</h2><span>帖子</span></div>
          <div class="rows">
            <div v-for="r in postRows" :key="r.key">
              <span :class="{ hot: r.hot }">{{ r.key }}</span>
              <b class="num">{{ r.value }}</b>
            </div>
          </div>
        </section>
        <section class="panel">
          <div class="p-head"><h2>邀请</h2><span>未消耗</span></div>
          <div class="rows">
            <div><span>待生效</span><b class="num">{{ inviteRow.pending }}</b></div>
            <div><span>最近到期</span><b class="num">{{ shortTime(inviteRow.next) }}</b></div>
          </div>
        </section>
      </div>
    </div>

    <section class="panel tail">
      <div class="p-head"><h2>最近治理动作</h2><span>来自 member_audit</span></div>
      <el-table v-if="recent.length" :data="recent" size="small" data-test="overview-audit">
        <el-table-column prop="at" label="时间" width="110" />
        <el-table-column prop="actor" label="操作者" width="120" />
        <el-table-column label="动作" width="110">
          <template #default="{ row }">{{ actionLabel[row.action] || row.action }}</template>
        </el-table-column>
        <el-table-column prop="target" label="对象" width="200" />
        <el-table-column prop="reason" label="原因" />
      </el-table>
      <p v-else class="empty">还没有治理动作。</p>
    </section>
  </div>
</template>

<style scoped>
.adm { padding: 16px 20px 40px; }
.adm-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px;
  padding-bottom: 12px; border-bottom: 1px solid var(--el-border-color); margin-bottom: 14px; }
h1 { font-size: 19px; font-weight: 600; margin: 0; }
.sub { margin: 4px 0 0; font-size: 12.5px; color: var(--el-text-color-secondary); }
.acts { display: flex; gap: 8px; }
.err { margin-bottom: 12px; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); border: 1px solid var(--el-border-color);
  border-radius: 8px; background: var(--el-bg-color); overflow: hidden; margin-bottom: 14px; }
.kpi { padding: 12px 16px; border-left: 1px solid var(--el-border-color-lighter); }
.kpi:first-child { border-left: 0; }
.kpi small { display: block; font-size: 11.5px; color: var(--el-text-color-secondary); margin-bottom: 4px; }
.kpi b { font-size: 21px; font-weight: 500; }
.kpi em { font-style: normal; font-size: 11.5px; color: var(--el-text-color-secondary); margin-left: 3px; }
.kpi p { margin: 2px 0 0; font-size: 11.5px; color: var(--el-text-color-secondary); }
.grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 16px; align-items: start; }
.stack { display: grid; gap: 16px; }
.panel { background: var(--el-bg-color); border: 1px solid var(--el-border-color); border-radius: 8px; overflow: hidden; }
.p-head { display: flex; justify-content: space-between; align-items: baseline; padding: 10px 16px 8px;
  border-bottom: 1px solid var(--el-border-color-lighter); }
.p-head h2 { font-size: 13px; font-weight: 600; margin: 0; }
.p-head span { font-size: 11.5px; color: var(--el-text-color-secondary); }
.queue { list-style: none; margin: 0; padding: 0 16px; }
.queue li { display: grid; grid-template-columns: 14px 1fr auto; gap: 10px; align-items: baseline;
  padding: 10px 0; border-top: 1px solid var(--el-border-color-lighter); }
.queue li:first-child { border-top: 0; }
.mark { width: 6px; height: 6px; border-radius: 50%; background: #cdd1d5; display: block; margin-top: 6px; }
.mark.hot { background: #b3261e; }
.queue b { font-size: 12.5px; font-weight: 500; }
.queue small { display: block; color: var(--el-text-color-secondary); font-size: 11.5px; }
.queue time { font-size: 11.5px; color: var(--el-text-color-secondary); white-space: nowrap; }
.rows { padding: 12px 16px; display: grid; gap: 8px; font-size: 12.5px; }
.rows div { display: flex; justify-content: space-between; }
.rows .hot { color: #b3261e; }
.tail { margin-top: 16px; }
.empty { margin: 0; padding: 18px 16px; font-size: 12.5px; color: var(--el-text-color-secondary); }
.num { font-variant-numeric: tabular-nums; }
code { background: var(--el-fill-color-light); padding: 1px 4px; border-radius: 3px; }
</style>
