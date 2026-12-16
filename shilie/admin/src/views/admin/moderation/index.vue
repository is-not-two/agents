<script setup lang="ts">
import { computed, ref, onMounted } from "vue";
import { ElMessage } from "element-plus";
import { getModerationQueue, span } from "@/api/admin";

defineOptions({ name: "AdminModeration" });

const loading = ref(true);
const failed = ref("");
const limit = ref(25);
const payload = ref<any>({ posts: [], questions: [] });

const posts = computed(() =>
  (payload.value.posts || []).map((p: any) => ({
    ...p,
    waiting: span(p.waiting_seconds),
    excerpt: (p.excerpt || "").replace(/\s+/g, " ").trim()
  }))
);
const questions = computed(() =>
  (payload.value.questions || []).map((q: any) => ({
    ...q,
    waiting: span(q.waiting_seconds),
    excerpt: (q.excerpt || "").replace(/\s+/g, " ").trim()
  }))
);
const postsTotal = computed(() => payload.value.posts_total ?? 0);
const questionsTotal = computed(() => payload.value.questions_total ?? 0);

async function load() {
  loading.value = true;
  failed.value = "";
  try {
    const res = await getModerationQueue(limit.value);
    if (!res.success) {
      failed.value = res.message;
      ElMessage.error(res.message);
      return;
    }
    payload.value = res.data;
  } finally {
    loading.value = false;
  }
}

/** 审核动作（评分 + 理由 + 是否公开理由）在交流区完成，这里只负责看见与分发。 */
function openInCommunity() {
  window.open("/community.html", "_blank", "noopener");
}

onMounted(load);
</script>

<template>
  <div v-loading="loading" class="adm">
    <header class="adm-head">
      <div>
        <h1>审核队列</h1>
        <p class="sub">
          数据来自 <code>/api/community/admin/moderation-queue</code> ·
          帖子待审 <b class="num">{{ postsTotal }}</b> ·
          问题待定 <b class="num">{{ questionsTotal }}</b> · 只显示前 {{ payload.cap ?? limit }} 条
        </p>
      </div>
      <div class="acts">
        <el-button @click="openInCommunity">去交流区审核</el-button>
        <el-button :loading="loading" data-test="queue-refresh" @click="load">刷新</el-button>
      </div>
    </header>

    <el-alert
      class="note"
      type="info"
      :closable="false"
      show-icon
      title="本页只读"
      description="审核要写评分、理由与「是否公开理由」，还会做自审拦截与版本比对，这一步在交流区里完成。控制台负责让你先看见积压与等待时长。"
    />

    <el-alert
      v-if="failed"
      class="note"
      type="error"
      :closable="false"
      show-icon
      :title="failed"
      data-test="queue-error"
    />

    <section class="panel">
      <div class="p-head">
        <h2>待审帖子</h2>
        <span>state = pending</span>
      </div>
      <el-table v-if="posts.length" :data="posts" size="small" data-test="queue-posts">
        <el-table-column label="标题" min-width="240">
          <template #default="{ row }">
            <div class="title">{{ row.title }}</div>
            <small class="excerpt">{{ row.excerpt }}</small>
          </template>
        </el-table-column>
        <el-table-column prop="author_name" label="作者" width="140" />
        <el-table-column label="版本" width="70" align="right">
          <template #default="{ row }">v{{ row.version }}</template>
        </el-table-column>
        <el-table-column label="已等" width="100" align="right">
          <template #default="{ row }">
            <span class="num" :class="{ hot: (row.waiting_seconds || 0) > 86400 }">{{ row.waiting }}</span>
          </template>
        </el-table-column>
      </el-table>
      <p v-else class="empty" data-test="queue-posts-empty">没有待审帖子。</p>
    </section>

    <section class="panel">
      <div class="p-head">
        <h2>待定可见性问题</h2>
        <span>visibility = pending</span>
      </div>
      <el-table v-if="questions.length" :data="questions" size="small" data-test="queue-questions">
        <el-table-column label="标题" min-width="240">
          <template #default="{ row }">
            <div class="title">{{ row.title }}</div>
            <small class="excerpt">{{ row.excerpt }}</small>
          </template>
        </el-table-column>
        <el-table-column prop="author_name" label="作者" width="140" />
        <el-table-column label="版本" width="70" align="right">
          <template #default="{ row }">v{{ row.version }}</template>
        </el-table-column>
        <el-table-column label="已等" width="100" align="right">
          <template #default="{ row }">
            <span class="num" :class="{ hot: (row.waiting_seconds || 0) > 86400 }">{{ row.waiting }}</span>
          </template>
        </el-table-column>
      </el-table>
      <p v-else class="empty" data-test="queue-questions-empty">
        没有待定问题（提问模块未启用时这里恒为空）。
      </p>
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
.note { margin-bottom: 12px; }
.panel { background: var(--el-bg-color); border: 1px solid var(--el-border-color); border-radius: 8px;
  overflow: hidden; margin-bottom: 14px; }
.p-head { display: flex; justify-content: space-between; align-items: baseline; padding: 10px 16px 8px;
  border-bottom: 1px solid var(--el-border-color-lighter); }
.p-head h2 { font-size: 13px; font-weight: 600; margin: 0; }
.p-head span { font-size: 11.5px; color: var(--el-text-color-secondary); }
.title { font-size: 12.5px; font-weight: 500; }
.excerpt { display: block; margin-top: 2px; color: var(--el-text-color-secondary); font-size: 11.5px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 620px; }
.empty { margin: 0; padding: 18px 16px; font-size: 12.5px; color: var(--el-text-color-secondary); }
.hot { color: #b3261e; }
.num { font-variant-numeric: tabular-nums; }
code { background: var(--el-fill-color-light); padding: 1px 4px; border-radius: 3px; }
</style>
