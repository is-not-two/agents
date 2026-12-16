<script setup lang="ts">
import { computed, ref, onMounted } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { getAdminSessions, runRealCommand, shortTime, span } from "@/api/admin";

defineOptions({ name: "AdminSessions" });

const loading = ref(false);
const failed = ref("");
const includeExpired = ref(false);
const items = ref<any[]>([]);
const liveTotal = ref(0);
const expiredTotal = ref(0);

const rows = computed(() =>
  items.value.map((s: any) => {
    const left = (new Date(s.expires_at).getTime() - Date.now()) / 1000;
    return {
      ...s,
      lastSeen: shortTime(s.last_seen),
      expires: shortTime(s.expires_at),
      left: s.all_expired ? "已过期" : `剩 ${span(left)}`,
      isSelf: !!s.workspace_owner
    };
  })
);

async function load() {
  loading.value = true;
  failed.value = "";
  try {
    const res = await getAdminSessions(includeExpired.value);
    if (!res.success) {
      failed.value = res.message;
      ElMessage.error(res.message);
      return;
    }
    items.value = res.data.items || [];
    liveTotal.value = res.data.live_total ?? 0;
    expiredTotal.value = res.data.expired_total ?? 0;
  } finally {
    loading.value = false;
  }
}

/** 踢下线只删会话，不改角色与状态；版本号用会话列表里的 member_version。 */
async function revoke(row: any) {
  try {
    await ElMessageBox.confirm(
      `删除「${row.display_name}」的全部交流区会话（${row.session_count} 个）。角色与内容不变，下次需重新登录。`,
      "踢下线",
      { type: "warning", confirmButtonText: "确认踢下线", cancelButtonText: "取消" }
    );
  } catch {
    return;
  }
  const res: any = await runRealCommand({
    id: row.member_id,
    command: "revoke_sessions",
    version: row.member_version,
    reason: "控制台会话页强制下线"
  });
  if (!res.success) {
    if (res.code === 409) ElMessage.warning("版本已变化，请刷新后重试");
    else ElMessage.error(res.message || "操作失败");
    return;
  }
  ElMessage.success(`已删除 ${res.data.item.sessions_revoked} 个会话，已记入审计`);
  await load();
}

onMounted(load);
</script>

<template>
  <div v-loading="loading" class="adm">
    <header class="adm-head">
      <div>
        <h1>会话与设备</h1>
        <p class="sub">
          数据来自 <code>/api/community/admin/sessions</code> ·
          在线 <b class="num">{{ liveTotal }}</b> · 已过期 <b class="num">{{ expiredTotal }}</b> ·
          只给成员与时间窗，不返回会话令牌
        </p>
      </div>
      <div class="acts">
        <el-switch
          v-model="includeExpired"
          active-text="含已过期"
          data-test="sessions-toggle-expired"
          @change="load"
        />
        <el-button :loading="loading" data-test="sessions-refresh" @click="load">刷新</el-button>
      </div>
    </header>

    <el-alert
      v-if="failed"
      class="note"
      type="error"
      :closable="false"
      show-icon
      :title="failed"
      data-test="sessions-error"
    />

    <el-table v-if="rows.length" :data="rows" size="small" border data-test="sessions-table">
      <el-table-column label="成员" min-width="240">
        <template #default="{ row }">
          <div class="who">
            <b>{{ row.display_name }}</b>
            <el-tag v-if="row.isSelf" size="small" effect="plain" class="tag">当前身份</el-tag>
            <small>{{ row.role }} · v{{ row.member_version }} · {{ row.status === "active" ? "在岗" : "已停用" }}</small>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="会话" width="80" align="right">
        <template #default="{ row }"><span class="num">{{ row.session_count }}</span></template>
      </el-table-column>
      <el-table-column prop="lastSeen" label="最近建立" width="120" align="right" />
      <el-table-column prop="expires" label="最晚到期" width="120" align="right" />
      <el-table-column label="剩余" width="110" align="right">
        <template #default="{ row }">
          <span class="num" :class="{ dim: row.all_expired }">{{ row.left }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="120" align="right">
        <template #default="{ row }">
          <span v-if="row.isSelf" class="hint">当前身份</span>
          <el-button v-else link type="danger" size="small" :data-test="'kick-' + row.display_name" @click="revoke(row)">
            踢下线
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <p v-else-if="!loading" class="empty" data-test="sessions-empty">没有会话。</p>

    <p class="foot">
      踢下线走 <code>/api/community/admin/members/{id}/commands</code> 的
      <code>revoke_sessions</code>，带 <code>expected_version</code> 与 <code>request_id</code>，成功后写入
      <code>member_audit</code>；版本冲突返回 409，不会静默覆盖。
    </p>
  </div>
</template>

<style scoped>
.adm { padding: 16px 20px 40px; }
.adm-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px;
  padding-bottom: 12px; border-bottom: 1px solid var(--el-border-color); margin-bottom: 14px; }
h1 { font-size: 19px; font-weight: 600; margin: 0; }
.sub { margin: 4px 0 0; font-size: 12.5px; color: var(--el-text-color-secondary); }
.acts { display: flex; gap: 12px; align-items: center; }
.note { margin-bottom: 12px; }
.who b { font-weight: 500; }
.who small { display: block; color: var(--el-text-color-secondary); font-size: 11.5px; }
.tag { margin-left: 6px; }
.hint { font-size: 11.5px; color: var(--el-text-color-placeholder); }
.dim { color: var(--el-text-color-placeholder); }
.empty { font-size: 12.5px; color: var(--el-text-color-secondary); }
.foot { margin-top: 12px; font-size: 11.5px; color: var(--el-text-color-secondary); line-height: 1.8; }
.num { font-variant-numeric: tabular-nums; }
code { background: var(--el-fill-color-light); padding: 1px 4px; border-radius: 3px; }
</style>
