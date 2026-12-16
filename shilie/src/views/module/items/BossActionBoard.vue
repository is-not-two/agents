<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import { Check, CheckCircle2, Clock3, Send, X } from "lucide-vue-next";
import { messageOf, request, send } from "@/api";

type ActionRow = {
  id: string;
  version: number;
  data: {
    kind: string;
    state: string;
    action: string;
    content: string;
    company: string;
    role: string;
    lead_id: string;
    confirmation: string;
    proposed_at: string;
    approved_at: string;
    executed_at: string;
    result?: { ok: boolean; detail: string };
    notes?: string[];
  };
};

type Board = {
  actions: ActionRow[];
  usage: { day: string; greet: number; reply: number };
  limits: { greet: number; reply: number };
  confirmation: string;
};

const board = ref<Board | null>(null);
const error = ref("");
const note = ref("");
const busy = ref(false);
const showForm = ref(false);
const form = ref({ action: "greet", lead_id: "", content: "", company: "", role: "" });

const STATE_LABEL: Record<string, string> = {
  awaiting_confirmation: "待确认",
  approved: "已批准 · 待执行",
  executed: "已执行",
  rejected: "已拒绝",
  failed: "执行失败",
};

/** ISO 时间转本地可读格式；解析失败时原样显示，不吞掉信息。 */
function when(value?: string): string {
  if (!value) return "";
  const at = new Date(value);
  if (Number.isNaN(at.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

async function load() {
  busy.value = true; error.value = "";
  try { board.value = await request<Board>("jobs/boss/actions?limit=50"); }
  catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}

async function decide(row: ActionRow, approve: boolean) {
  if (approve && !confirm(`批准后将由扩展在 Boss 页面执行该动作：\n\n${row.data.content}\n\n确认执行？`)) return;
  busy.value = true; error.value = ""; note.value = "";
  try {
    const result = await send<ActionRow>(
      `jobs/boss/actions/${encodeURIComponent(row.id)}/confirm`,
      { version: row.version, approve, confirmation: approve ? row.data.confirmation : "" },
    );
    note.value = approve ? "已批准，等待扩展执行。" : "已拒绝，未执行任何外部动作。";
    void result;
    await load();
  } catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}

async function propose() {
  if (!form.value.content.trim() || !form.value.lead_id.trim()) {
    error.value = "请填写岗位 ID 和动作内容。"; return;
  }
  busy.value = true; error.value = ""; note.value = "";
  try {
    const result = await send<{ replayed: boolean }>("jobs/boss/actions", {
      action: form.value.action, lead_id: form.value.lead_id, content: form.value.content,
      company: form.value.company, role: form.value.role,
    });
    note.value = result.replayed ? "该动作已存在，未重复建单。" : "提案已生成，等待人工确认。";
    showForm.value = false;
    form.value = { action: "greet", lead_id: "", content: "", company: "", role: "" };
    await load();
  } catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}

async function runActions() {
  const api = (window as Window & { __SHILIE_BOSS_SYNC__?: { runActions?: () => Promise<unknown> } }).__SHILIE_BOSS_SYNC__;
  if (!api?.runActions) { note.value = "还没检测到扩展，请先安装并刷新本页。"; return; }
  busy.value = true; note.value = "";
  try {
    const result = await api.runActions();
    note.value = `已拉取/上报：${JSON.stringify(result)}`;
    await load();
  } catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}

let timer = 0;
onMounted(() => { void load(); timer = window.setInterval(() => void load(), 10000); });
onUnmounted(() => window.clearInterval(timer));
</script>

<template>
  <section class="business-stack">
    <article class="business-panel glass">
      <header class="board-head">
        <div>
          <h2>动作审批台</h2>
          <p>打招呼与回复都先生成提案，人工确认后才由扩展执行；额度按自然日统计。</p>
        </div>
        <div class="business-actions">
          <button class="secondary" type="button" :disabled="busy" @click="load">刷新</button>
          <button class="secondary" type="button" :disabled="busy" @click="runActions">扩展拉取/回执</button>
          <button class="primary" type="button" @click="showForm = !showForm">新建提案</button>
        </div>
      </header>

      <p v-if="note" role="status">{{ note }}</p>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>

      <div v-if="board" class="usage">
        <span><Clock3 :size="14" /> {{ board.usage.day }}</span>
        <span>打招呼 {{ board.usage.greet }}/{{ board.limits.greet }}</span>
        <span>回复 {{ board.usage.reply }}/{{ board.limits.reply }}</span>
      </div>

      <form v-if="showForm" class="business-form glass" @submit.prevent="propose">
        <h3>新建动作提案</h3>
        <label>动作<select v-model="form.action">
          <option value="greet">打招呼</option><option value="reply">回复 HR</option>
        </select></label>
        <label>岗位 ID<input v-model="form.lead_id" required maxlength="100" /></label>
        <div class="business-columns">
          <label>公司<input v-model="form.company" maxlength="160" /></label>
          <label>岗位<input v-model="form.role" maxlength="160" /></label>
        </div>
        <label>话术内容<textarea v-model="form.content" rows="3" required maxlength="2000" /></label>
        <div class="business-actions">
          <button class="primary" type="submit" :disabled="busy">生成提案</button>
          <button class="secondary" type="button" @click="showForm = false">取消</button>
        </div>
      </form>

      <ul v-if="board && board.actions.length" class="action-list">
        <li v-for="row in board.actions" :key="row.id" class="action-item"
          :data-state="row.data.state">
          <div class="action-title">
            <strong>{{ row.data.action === 'greet' ? '打招呼' : '回复' }} · {{ row.data.company || row.data.role || '未命名' }}</strong>
            <span class="state">{{ STATE_LABEL[row.data.state] || row.data.state }}</span>
          </div>
          <p class="content">{{ row.data.content }}</p>
          <p class="meta">提出 {{ when(row.data.proposed_at) }}
            <template v-if="row.data.approved_at"> · 批准 {{ when(row.data.approved_at) }}</template>
            <template v-if="row.data.executed_at"> · 执行 {{ when(row.data.executed_at) }}</template>
          </p>
          <p v-if="row.data.result" class="result" :class="{ ok: row.data.result.ok, bad: !row.data.result.ok }">
            {{ row.data.result.ok ? '✓' : '✕' }} {{ row.data.result.detail }}
          </p>
          <p v-if="row.data.notes?.length" class="meta">{{ row.data.notes.join('；') }}</p>
          <div v-if="row.data.state === 'awaiting_confirmation'" class="business-actions">
            <button class="primary" type="button" :disabled="busy" @click="decide(row, true)">
              <Check :size="14" />批准执行
            </button>
            <button class="secondary" type="button" :disabled="busy" @click="decide(row, false)">
              <X :size="14" />拒绝
            </button>
          </div>
          <p v-else-if="row.data.state === 'approved'" class="meta">
            <CheckCircle2 :size="13" /> 已批准，等待扩展在 Boss 页面执行。
          </p>
        </li>
      </ul>
      <p v-else-if="board" class="meta">还没有动作提案。新建一条，确认后才执行。</p>
    </article>
  </section>
</template>

<style scoped>
.board-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.usage { display: flex; gap: 14px; flex-wrap: wrap; font-size: 13px; color: var(--muted); }
.usage span { display: inline-flex; align-items: center; gap: 5px; }
.action-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
.action-item { padding: 12px 14px; border: 1px solid var(--stroke); border-radius: 11px; background: #fffdfc; min-width: 0; }
.action-item[data-state="awaiting_confirmation"] { border-color: var(--accent); }
.action-title { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.action-title strong { font-size: 14px; overflow-wrap: anywhere; }
.state { font-size: 12px; color: var(--muted); flex: 0 0 auto; }
.action-item[data-state="awaiting_confirmation"] .state { color: var(--accent-ink); font-weight: 700; }
.content { margin: 7px 0; font-size: 14px; overflow-wrap: anywhere; }
.meta { margin: 4px 0; font-size: 12px; color: var(--muted); display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.result { font-size: 13px; margin: 6px 0 0; }
.result.ok { color: #065f46; }
.result.bad { color: #991b1b; }
</style>
