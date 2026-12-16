<script setup lang="ts">
import { computed, ref, onMounted } from "vue";
import { ElMessage } from "element-plus";
import {
  createInvite,
  getRealMembers,
  listInvites,
  revokeInvite,
  runRealCommand
} from "@/api/admin";

defineOptions({ name: "AdminMembers" });

const rows = ref<any[]>([]);
const total = ref(0);
const keyword = ref("");
const role = ref("");
const loading = ref(false);
const isReal = ref(false);
const failed = ref("");

async function load() {
  loading.value = true;
  failed.value = "";
  try {
    const res: any = await getRealMembers({ keyword: keyword.value, role: role.value });
    if (!res.success) {
      failed.value = res.message;
      rows.value = [];
      total.value = 0;
      return;
    }
    rows.value = res.data.list;
    total.value = res.data.total;
    isReal.value = !!res.data.real;
  } finally {
    loading.value = false;
  }
}

async function command(row: any, action: string, extra: Record<string, any> = {}) {
  const res: any = await runRealCommand({
    id: row.id,
    command: action,
    version: row.version,
    reason: extra.reason || "",
    role: extra.role
  });
  if (!res.success) {
    if (res.code === 403) ElMessage.error(res.message || "没有权限");
    else if (res.code === 409) ElMessage.warning("版本冲突，请刷新后重试");
    else ElMessage.error(res?.message || "操作失败");
    return null;
  }
  ElMessage.success("已执行，已记入审计");
  await load();
  return res;
}

/* ---------- 停用（原因 + 输入成员名） ---------- */
const suspendOpen = ref(false);
const suspendRow = ref<any>(null);
const suspendReason = ref("");
const suspendTyped = ref("");
const suspending = ref(false);
const canSuspend = computed(
  () =>
    !!suspendRow.value &&
    suspendReason.value.trim().length >= 2 &&
    suspendTyped.value.trim() === suspendRow.value.name
);

function openSuspend(row: any) {
  suspendRow.value = row;
  suspendReason.value = "";
  suspendTyped.value = "";
  suspendOpen.value = true;
}

async function confirmSuspend() {
  if (!canSuspend.value) return;
  suspending.value = true;
  try {
    const res = await command(suspendRow.value, "suspend", { reason: suspendReason.value });
    if (res) suspendOpen.value = false;
  } finally {
    suspending.value = false;
  }
}

/* ---------- 其他动作 ---------- */
async function restore(row: any) {
  await command(row, "restore", { reason: "恢复正常" });
}

async function revoke(row: any) {
  await command(row, "revoke_sessions", { reason: "强制下线" });
}

async function changeRole(row: any) {
  try {
    const { ElMessageBox } = await import("element-plus");
    const { value } = await ElMessageBox.prompt(
      `把 ${row.name} 的角色改为（moderator / member）。降级会立即删除其会话。`,
      `改角色「${row.name}」`,
      {
        inputValue: row.role === "moderator" ? "member" : "moderator",
        inputValidator: (v: string) =>
          ["moderator", "member"].includes(v) || "后端只接受 moderator / member"
      }
    );
    await command(row, "set_role", { role: value, reason: "角色调整" });
  } catch {}
}

/* ---------- 邀请 ---------- */
const inviteOpen = ref(false);
const inviteName = ref("");
const inviteBusy = ref(false);
const inviteList = ref<any[]>([]);
const issued = ref<any>(null);

async function openInvite() {
  inviteOpen.value = true;
  issued.value = null;
  inviteName.value = "";
  await loadInvites();
}

async function loadInvites() {
  const res: any = await listInvites();
  if (!res.success) {
    ElMessage.error(res.message || "读取邀请失败");
    inviteList.value = [];
    return;
  }
  inviteList.value = res.data.list;
}

async function submitInvite() {
  inviteBusy.value = true;
  try {
    const res: any = await createInvite(inviteName.value);
    if (!res.success) {
      ElMessage.error(res.message || "发放失败");
      return;
    }
    issued.value = res.data;
    ElMessage.success(res.data.outcome === "replayed" ? "同一请求已发放过，返回原邀请" : "邀请已生成，仅显示这一次");
    await loadInvites();
  } finally {
    inviteBusy.value = false;
  }
}

async function copyToken() {
  try {
    await navigator.clipboard.writeText(issued.value.token);
    ElMessage.success("已复制");
  } catch {
    ElMessage.warning("剪贴板不可用，请手动选中复制");
  }
}

async function dropInvite(row: any) {
  const res: any = await revokeInvite(row.memberId);
  if (!res.success) {
    ElMessage.error(res.message || "撤销失败");
    return;
  }
  ElMessage.success("邀请已撤销（不会影响已生效的成员会话）");
  await loadInvites();
}

onMounted(load);
</script>

<template>
  <div class="adm">
    <header class="adm-head">
      <div>
        <h1>成员与角色</h1>
        <p class="sub">
          治理名单 {{ total }} 人 · {{ isReal ? "真实数据" : "读取失败" }} ·
          工作台所有者不在治理名单内（他会出现在交流区，但永不是治理对象）
        </p>
      </div>
      <div class="acts">
        <el-button data-test="invite-open" @click="openInvite">邀请成员</el-button>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
    </header>

    <el-alert
      v-if="failed"
      class="note"
      type="error"
      :closable="false"
      show-icon
      :title="failed"
      data-test="members-error"
    />

    <div class="toolbar">
      <el-input v-model="keyword" placeholder="搜索成员名" clearable style="width: 240px" @input="load" />
      <el-select v-model="role" placeholder="全部角色" clearable style="width: 140px" @change="load">
        <el-option label="moderator" value="moderator" />
        <el-option label="成员" value="member" />
      </el-select>
      <span class="count num">{{ total }} 人</span>
    </div>

    <el-table v-loading="loading" :data="rows" size="small" border data-test="members-table">
      <el-table-column label="成员" min-width="260">
        <template #default="{ row }">
          <div class="who">
            <b>{{ row.name }}</b>
            <small>
              v{{ row.version }}
              <template v-if="row.statusReason"> · {{ row.statusReason }}</template>
            </small>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="角色" width="120">
        <template #default="{ row }">
          <el-tag size="small" effect="plain">{{ row.role }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="110">
        <template #default="{ row }">
          <span class="state" :class="row.status"><i />{{ row.status === "active" ? "在岗" : "已停用" }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="sessions" label="会话" width="70" align="right" />
      <el-table-column prop="lastAt" label="最近动作" width="120" align="right" />
      <el-table-column label="操作" width="230" align="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" :data-test="'role-' + row.name" @click="changeRole(row)">改角色</el-button>
          <el-button
            v-if="row.status === 'active'"
            link
            type="danger"
            size="small"
            :data-test="'suspend-' + row.name"
            @click="openSuspend(row)"
          >停用</el-button>
          <el-button v-else link type="primary" size="small" :data-test="'restore-' + row.name" @click="restore(row)">恢复</el-button>
          <el-button link size="small" :data-test="'revoke-' + row.name" @click="revoke(row)">踢下线</el-button>
        </template>
      </el-table-column>
    </el-table>

    <p class="foot">
      数据来源 <code>/api/community/admin/members</code>；命令走
      <code>/api/community/admin/members/{id}/commands</code>，成功后写入 <code>member_audit</code>。
    </p>

    <el-dialog v-model="suspendOpen" title="停用成员" width="480px" data-test="suspend-dialog">
      <div v-if="suspendRow" class="form">
        <p class="warn">
          停用 <b>{{ suspendRow.name }}</b> 后，其 <b>{{ suspendRow.sessions }}</b> 个会话会立即删除；
          已发布内容保留，作者名仍可见。
        </p>
        <label>原因（必填，写入审计）</label>
        <el-input v-model="suspendReason" placeholder="例：多次发布未脱敏内容" data-test="suspend-reason" />
        <label>输入成员名以确认</label>
        <el-input v-model="suspendTyped" :placeholder="suspendRow.name" data-test="suspend-typed" />
        <p class="hint">当前版本 v{{ suspendRow.version }} · 若期间被他人修改，提交会返回 409。</p>
      </div>
      <template #footer>
        <el-button @click="suspendOpen = false">取消</el-button>
        <el-button
          type="danger"
          :disabled="!canSuspend"
          :loading="suspending"
          data-test="suspend-confirm"
          @click="confirmSuspend"
        >确认停用</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="inviteOpen" title="邀请成员" width="560px" data-test="invite-dialog">
      <div class="form">
        <p class="hint">
          邀请是一次性凭据：只显示这一屏，离开后无法再次查看，只能撤销后重发。邀请 24 小时过期，
          被邀请人用它登录交流区。
        </p>
        <label>成员名称</label>
        <div class="inline">
          <el-input v-model="inviteName" placeholder="例：陈默" maxlength="80" data-test="invite-name" />
          <el-button type="primary" :loading="inviteBusy" :disabled="!inviteName.trim()" data-test="invite-submit" @click="submitInvite">
            生成邀请
          </el-button>
        </div>

        <div v-if="issued" class="issued" data-test="invite-issued">
          <b>{{ issued.name }}</b>
          <p>到期 {{ issued.expiresAt }} · outcome {{ issued.outcome }}</p>
          <code class="token" data-test="invite-token">{{ issued.token }}</code>
          <el-button size="small" @click="copyToken">复制</el-button>
        </div>

        <label class="mt">未消耗的邀请（{{ inviteList.length }}）</label>
        <ul v-if="inviteList.length" class="invites" data-test="invite-list">
          <li v-for="i in inviteList" :key="i.memberId">
            <b>{{ i.name }}</b>
            <small>{{ i.expiresAt }} 到期 · 剩 {{ i.expiresIn }}</small>
            <el-button link type="danger" size="small" :data-test="'invite-drop-' + i.name" @click="dropInvite(i)">
              撤销
            </el-button>
          </li>
        </ul>
        <p v-else class="hint">没有未消耗的邀请。</p>
      </div>
      <template #footer>
        <el-button @click="inviteOpen = false">关闭</el-button>
      </template>
    </el-dialog>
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
.who b { font-weight: 500; }
.who small { display: block; color: var(--el-text-color-secondary); font-size: 11.5px; }
.state { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; }
.state i { width: 5px; height: 5px; border-radius: 50%; background: #cdd1d5; }
.state.active { color: #247b50; }
.state.active i { background: #247b50; }
.state.suspended { color: #b3261e; }
.state.suspended i { background: #b3261e; }
.foot { margin-top: 10px; font-size: 11.5px; color: var(--el-text-color-secondary); }
code { background: var(--el-fill-color-light); padding: 1px 4px; border-radius: 3px; }
.num { font-variant-numeric: tabular-nums; }
.form { display: grid; gap: 6px; }
.form label { font-size: 12px; color: var(--el-text-color-secondary); margin-top: 6px; }
.form label.mt { margin-top: 14px; }
.form .hint { margin: 8px 0 0; font-size: 11.5px; color: var(--el-text-color-secondary); line-height: 1.7; }
.form .warn { margin: 0 0 6px; font-size: 12.5px; line-height: 1.7; background: #fdecea;
  color: #b3261e; padding: 8px 10px; border-radius: 6px; }
.inline { display: flex; gap: 8px; }
.issued { margin-top: 10px; padding: 10px 12px; border: 1px solid var(--el-border-color); border-radius: 6px;
  background: var(--el-fill-color-lighter); display: grid; gap: 6px; justify-items: start; }
.issued b { font-size: 13px; }
.issued p { margin: 0; font-size: 11.5px; color: var(--el-text-color-secondary); }
.token { font-size: 12px; word-break: break-all; background: #fff; padding: 6px 8px; border-radius: 4px;
  border: 1px solid var(--el-border-color-lighter); width: 100%; }
.invites { list-style: none; margin: 6px 0 0; padding: 0; }
.invites li { display: grid; grid-template-columns: 1fr auto auto; gap: 10px; align-items: baseline;
  padding: 7px 0; border-top: 1px solid var(--el-border-color-lighter); }
.invites b { font-size: 12.5px; font-weight: 500; }
.invites small { color: var(--el-text-color-secondary); font-size: 11.5px; }
</style>
