<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessage } from "element-plus";
import { getRealAudit } from "@/api/admin";

defineOptions({ name: "AdminAudit" });

const rows = ref<any[]>([]);
const next = ref<string | null>(null);
const target = ref("");
const loading = ref(false);
const failed = ref("");

const actionLabel: Record<string, string> = {
  suspend: "停用成员",
  restore: "恢复成员",
  set_role: "改角色",
  revoke_sessions: "踢下线"
};

async function load(more = false) {
  loading.value = true;
  failed.value = "";
  try {
    const res: any = await getRealAudit({
      target: target.value.trim() || undefined,
      before: more ? next.value || undefined : undefined
    });
    if (!res.success) {
      failed.value = res.message;
      ElMessage.error(res.message);
      return;
    }
    rows.value = more ? [...rows.value, ...res.data.list] : res.data.list;
    next.value = res.data.next || null;
  } finally {
    loading.value = false;
  }
}

function copyId(id: string) {
  navigator.clipboard
    ?.writeText(id)
    .then(() => ElMessage.success("已复制 request_id"))
    .catch(() => ElMessage.warning("剪贴板不可用"));
}

onMounted(() => load(false));
</script>

<template>
  <div class="adm">
    <header class="adm-head">
      <div>
        <h1>审计留痕</h1>
        <p class="sub">
          来自 <code>member_audit</code> · 已加载 {{ rows.length }} 条 · 只追加：
          应用角色没有该表的 UPDATE / DELETE 权限，写入与业务提交同一事务
        </p>
      </div>
      <div class="acts">
        <el-button :loading="loading" data-test="audit-refresh" @click="load(false)">刷新</el-button>
        <el-button v-if="next" :loading="loading" data-test="audit-more" @click="load(true)">加载更多</el-button>
      </div>
    </header>

    <el-alert
      v-if="failed"
      class="note"
      type="error"
      :closable="false"
      show-icon
      :title="failed"
      data-test="audit-error"
    />

    <div class="toolbar">
      <el-input
        v-model="target"
        placeholder="按目标成员 UUID 过滤（留空为全部）"
        clearable
        style="width: 340px"
        data-test="audit-target"
        @keyup.enter="load(false)"
      />
      <el-button @click="load(false)">应用筛选</el-button>
      <span class="count num">{{ rows.length }} 条</span>
    </div>

    <el-table v-if="rows.length" :data="rows" size="small" border data-test="audit-table">
      <el-table-column prop="at" label="时间" width="110" align="right" />
      <el-table-column prop="actor" label="操作者" width="120" />
      <el-table-column label="动作" width="110">
        <template #default="{ row }">{{ actionLabel[row.action] || row.action }}</template>
      </el-table-column>
      <el-table-column prop="target" label="对象" width="200" />
      <el-table-column prop="change" label="变更" min-width="240" />
      <el-table-column prop="reason" label="原因" min-width="160" />
      <el-table-column label="request_id" width="170">
        <template #default="{ row }">
          <el-button link size="small" @click="copyId(row.requestId)">
            {{ String(row.requestId).slice(0, 8) }}…
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <p v-else-if="!loading" class="empty" data-test="audit-empty">没有符合条件的留痕。</p>

    <p class="foot">
      留痕只有「成功执行」才写入：被拒绝的命令（越权、版本冲突、自治理）不会留下审计行，
      它们以 4xx 状态码返回给调用方。要看失败原因请查服务端日志的 <code>request_id</code>。
    </p>
  </div>
</template>

<style scoped>
.adm { padding: 16px 20px 40px; }
.adm-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px;
  padding-bottom: 12px; border-bottom: 1px solid var(--el-border-color); margin-bottom: 12px; }
h1 { font-size: 19px; font-weight: 600; margin: 0; }
.sub { margin: 4px 0 0; font-size: 12.5px; color: var(--el-text-color-secondary); }
.acts { display: flex; gap: 8px; }
.note { margin-bottom: 12px; }
.toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.count { margin-left: auto; font-size: 12px; color: var(--el-text-color-secondary); }
.empty { font-size: 12.5px; color: var(--el-text-color-secondary); }
.foot { margin-top: 12px; font-size: 11.5px; color: var(--el-text-color-secondary); line-height: 1.9; }
.num { font-variant-numeric: tabular-nums; }
code { background: var(--el-fill-color-light); padding: 1px 4px; border-radius: 3px; }
</style>
