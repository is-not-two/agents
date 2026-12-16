<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessage } from "element-plus";
import { getAdminSettings } from "@/api/admin";

defineOptions({ name: "AdminSettings" });

const loading = ref(true);
const failed = ref("");
const groups = ref<any[]>([]);
const note = ref("");
const readonly = ref(true);

async function load() {
  loading.value = true;
  failed.value = "";
  try {
    const res = await getAdminSettings();
    if (!res.success) {
      failed.value = res.message;
      ElMessage.error(res.message);
      return;
    }
    groups.value = res.data.groups || [];
    note.value = res.data.note || "";
    readonly.value = res.data.readonly !== false;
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
        <h1>系统设置</h1>
        <p class="sub">
          数据来自 <code>/api/community/admin/settings</code> ·
          {{ readonly ? "只读投影（值等于服务端当前生效值）" : "可写" }}
        </p>
      </div>
      <div class="acts">
        <el-button :loading="loading" data-test="settings-refresh" @click="load">刷新</el-button>
      </div>
    </header>

    <el-alert
      v-if="note"
      class="note"
      type="info"
      :closable="false"
      show-icon
      :title="note"
      data-test="settings-note"
    />

    <el-alert
      v-if="failed"
      class="note"
      type="error"
      :closable="false"
      show-icon
      :title="failed"
      data-test="settings-error"
    />

    <section v-for="group in groups" :key="group.title" class="panel">
      <div class="p-head">
        <h2>{{ group.title }}</h2>
        <span>{{ group.items.length }} 项</span>
      </div>
      <div class="rows" :data-test="'settings-' + group.title">
        <div v-for="item in group.items" :key="item.key" class="row">
          <div class="label">
            <b>{{ item.label }}</b>
            <small>{{ item.key }}</small>
          </div>
          <div class="value">{{ item.value }}</div>
          <div class="source"><code>{{ item.source }}</code></div>
        </div>
      </div>
    </section>

    <p class="foot">
      这些值的改动流程是：改服务器环境变量 → 重启服务 → 页面随之变化。控制台不提供在线开关，
      避免「界面上能点、实际不生效」的假配置。治理类变更（停用、改角色、踢下线）请到
      <router-link to="/admin/members">成员与角色</router-link>，每条都会写入 <code>member_audit</code>。
    </p>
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
.rows { padding: 0 16px; }
.row { display: grid; grid-template-columns: minmax(160px, 1.1fr) minmax(200px, 1.4fr) minmax(220px, 1fr);
  gap: 12px; align-items: baseline; padding: 9px 0; border-top: 1px solid var(--el-border-color-lighter); }
.row:first-child { border-top: 0; }
.label b { font-size: 12.5px; font-weight: 500; }
.label small { display: block; color: var(--el-text-color-placeholder); font-size: 11px; }
.value { font-size: 12.5px; }
.source { text-align: right; }
.source code { font-size: 11px; color: var(--el-text-color-secondary); background: var(--el-fill-color-light);
  padding: 1px 5px; border-radius: 3px; }
.foot { margin-top: 6px; font-size: 11.5px; color: var(--el-text-color-secondary); line-height: 1.9; }
.foot a { color: var(--el-color-primary); text-decoration: none; }
code { background: var(--el-fill-color-light); padding: 1px 4px; border-radius: 3px; }
</style>
