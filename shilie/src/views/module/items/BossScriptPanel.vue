<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { AlertTriangle, FileText, Sparkles, Trash2 } from "lucide-vue-next";
import { messageOf, request, send } from "@/api";

type Draft = {
  id: string;
  version: number;
  data: {
    kind: string;
    state: string;
    action: string;
    content: string;
    why: string;
    company: string;
    role: string;
    lead_id: string;
    jd_evidence: string[];
    resume_evidence: string[];
    updated_at?: string;
  };
};

type Generated = {
  kind: string;
  total: number;
  ok: number;
  failed: number;
  items: {
    lead_id: string; ok: boolean; reason_code?: string; reason?: string;
    company?: string; role?: string; script?: string;
  }[];
};

const drafts = ref<Draft[]>([]);
const leads = ref<{ id: string; data: { company: string; title: string } }[]>([]);
const error = ref("");
const note = ref("");
const busy = ref(false);
const kind = ref<"greet" | "reply">("greet");
const hrMessage = ref("");
const selected = ref<string[]>([]);
const lastGenerated = ref<Generated | null>(null);
const promoted = ref<Record<string, boolean>>({});

const failedItems = computed(() =>
  (lastGenerated.value?.items ?? []).filter((item) => !item.ok));

const REASON: Record<string, string> = {
  output_limit: "输出额度不足",
  model_busy: "模型繁忙",
  model_timeout: "模型超时",
  provider_auth: "连接认证失败",
  provider_rate_limit: "模型限流",
  configuration_error: "模型配置不可用",
  jd_missing: "岗位没有 JD",
  lead_missing: "岗位不存在",
  no_match: "判断为无匹配",
  missing_resume_evidence: "未引用简历，已拦下",
  selection_json: "返回不是 JSON",
  selection_range: "引用编号越界",
  selection_type: "引用格式错误",
  selection_shape: "结构不符",
};

async function load() {
  busy.value = true; error.value = "";
  try {
    const [listing, overview] = await Promise.all([
      request<{ drafts: Draft[]; total: number }>("jobs/boss/scripts?limit=50"),
      request<{ job_lead: { id: string; data: { company: string; title: string } }[] }>("jobs"),
    ]);
    drafts.value = listing.drafts;
    leads.value = overview.job_lead.filter((row) => row.data.company && row.data.title);
  } catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}

function toggle(id: string) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter((item) => item !== id)
    : [...selected.value, id];
}

function selectAll() {
  selected.value = selected.value.length === leads.value.length
    ? [] : leads.value.map((row) => row.id);
}

async function generate() {
  if (!selected.value.length) { error.value = "请先勾选要生成话术的岗位。"; return; }
  if (kind.value === "reply" && !hrMessage.value.trim()) {
    error.value = "生成回复前请填写 HR 的消息原文。"; return;
  }
  busy.value = true; error.value = ""; note.value = "";
  try {
    const result = await send<{ generated: Generated; saved_count: number }>(
      "jobs/boss/scripts/generate",
      { lead_ids: selected.value, kind: kind.value, hr_message: hrMessage.value },
    );
    lastGenerated.value = result.generated;
    note.value = `成功 ${result.generated.ok} / 失败 ${result.generated.failed}，入库 ${result.saved_count} 条草稿。`;
    await load();
  } catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}

/** 把草稿推进审批台：生成 boss_action 提案，仍需人工确认才执行。 */
async function promote(row: Draft) {
  busy.value = true; error.value = ""; note.value = "";
  try {
    await send("jobs/boss/actions", {
      action: row.data.action, lead_id: row.data.lead_id, content: row.data.content,
      company: row.data.company, role: row.data.role,
      key: "script:" + row.id,
    });
    promoted.value = { ...promoted.value, [row.id]: true };
    note.value = "已加入动作审批台，请到上方确认执行。";
  } catch (reason) { error.value = messageOf(reason); }
  finally { busy.value = false; }
}

onMounted(load);
</script>

<template>
  <article class="business-panel glass">
    <header class="script-head">
      <div>
        <h3>AI 生成话术</h3>
        <p>读岗位 JD 与本机简历，生成带出处的话术；没有简历依据的会被拦下，不写入草稿池。</p>
      </div>
      <div class="business-actions">
        <button class="secondary" type="button" :disabled="busy" @click="load">刷新</button>
      </div>
    </header>

    <p v-if="note" role="status">{{ note }}</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <div class="script-controls">
      <label>类型<select v-model="kind">
        <option value="greet">打招呼</option><option value="reply">回复 HR</option>
      </select></label>
      <label v-if="kind === 'reply'">HR 消息原文
        <textarea v-model="hrMessage" rows="2" maxlength="2000" placeholder="粘贴 HR 发来的那句话" />
      </label>
    </div>

    <div class="lead-picker">
      <div class="business-actions">
        <button class="secondary" type="button" @click="selectAll">
          {{ selected.length === leads.length ? "取消全选" : "全选岗位" }}
        </button>
        <span class="muted">已选 {{ selected.length }} / {{ leads.length }}</span>
      </div>
      <ul>
        <li v-for="row in leads" :key="row.id">
          <label class="pick">
            <input type="checkbox" :checked="selected.includes(row.id)" @change="toggle(row.id)" />
            <span>{{ row.data.company }} · {{ row.data.title }}</span>
          </label>
        </li>
      </ul>
    </div>

    <div class="business-actions">
      <button class="primary" type="button" :disabled="busy || !leads.length" @click="generate">
        <Sparkles :size="15" />{{ busy ? "生成中…" : "生成话术" }}
      </button>
    </div>

    <details v-if="failedItems.length" class="failed">
      <summary><AlertTriangle :size="14" /> {{ failedItems.length }} 个岗位未生成</summary>
      <ul>
        <li v-for="item in failedItems" :key="item.lead_id">
          {{ item.company || item.lead_id }} · {{ item.role || "" }}
          —— {{ REASON[item.reason_code || ""] || item.reason_code }}
          <small v-if="item.reason">（{{ item.reason }}）</small>
        </li>
      </ul>
    </details>

    <h4 class="section-title">草稿池（{{ drafts.length }}）</h4>
    <p v-if="!drafts.length" class="muted">还没有草稿。勾选岗位后点「生成话术」。</p>
    <ul v-else class="draft-list">
      <li v-for="row in drafts" :key="row.id" class="draft-item">
        <div class="draft-top">
          <strong>{{ row.data.company || row.data.role || "未命名" }}</strong>
          <span class="tag">{{ row.data.action === "greet" ? "打招呼" : "回复" }}</span>
        </div>
        <p class="script-text">{{ row.data.content }}</p>
        <p v-if="row.data.why" class="muted">匹配点：{{ row.data.why }}</p>
        <details class="evidence">
          <summary><FileText :size="13" />查看出处（JD {{ row.data.jd_evidence?.length || 0 }} · 简历 {{ row.data.resume_evidence?.length || 0 }}）</summary>
          <p class="ev-label">岗位依据</p>
          <blockquote v-for="(text, i) in row.data.jd_evidence" :key="'j' + i">{{ text }}</blockquote>
          <p class="ev-label">简历依据</p>
          <blockquote v-for="(text, i) in row.data.resume_evidence" :key="'r' + i">{{ text }}</blockquote>
        </details>
        <div class="business-actions">
          <button class="primary" type="button" :disabled="busy || promoted[row.id]" @click="promote(row)">
            {{ promoted[row.id] ? "已加入审批台" : "加入审批台" }}
          </button>
        </div>
      </li>
    </ul>
  </article>
</template>

<style scoped>
.script-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.script-controls { display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-start; margin-top: 8px; }
.script-controls label { display: grid; gap: 5px; min-width: 0; font-size: 14px; }
.script-controls textarea, .script-controls select {
  padding: 7px 9px; border: 1px solid var(--stroke); border-radius: 8px;
  background: var(--solid); color: var(--ink); font: inherit;
}
.lead-picker { margin-top: 10px; }
.lead-picker ul { list-style: none; padding: 0; margin: 6px 0 0; display: grid; gap: 4px; max-height: 190px; overflow: auto; }
.pick { display: flex; align-items: center; gap: 7px; font-size: 13.5px; overflow-wrap: anywhere; }
.muted { color: var(--muted); font-size: 13px; }
.failed { margin-top: 10px; font-size: 13px; color: #92400e; }
.failed ul { margin: 6px 0 0; padding-left: 20px; display: grid; gap: 3px; }
.section-title { margin-top: 16px; font-size: 15px; }
.draft-list { list-style: none; padding: 0; margin: 8px 0 0; display: grid; gap: 10px; }
.draft-item { padding: 12px 14px; border: 1px solid var(--stroke); border-radius: 11px; background: #fffdfc; min-width: 0; }
.draft-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.draft-top strong { font-size: 14px; overflow-wrap: anywhere; }
.tag { font-size: 11.5px; color: var(--accent-ink); background: #f8e6e2; padding: 2px 7px; border-radius: 999px; flex: 0 0 auto; }
.script-text { margin: 8px 0 6px; font-size: 14px; overflow-wrap: anywhere; }
.evidence { font-size: 13px; }
.evidence summary { cursor: pointer; color: var(--accent-ink); display: flex; align-items: center; gap: 5px; }
.evidence blockquote {
  margin: 5px 0; padding: 7px 10px; border-left: 3px solid var(--stroke);
  background: #fff; font-size: 12.5px; color: #4b5563; overflow-wrap: anywhere;
}
.ev-label { margin: 8px 0 2px; font-size: 12px; color: var(--muted); }
</style>
