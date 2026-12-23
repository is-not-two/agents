<script setup lang="ts">
import { computed, inject, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { onBeforeRouteLeave, useRoute, useRouter } from "vue-router";
import {
  ArrowDown, ArrowUp, CalendarDays, Check, GitBranch, Heart, ListTodo, Lock, LockOpen, Map, Plus, RotateCcw, Sparkles, Trash2, Undo2,
} from "lucide-vue-next";
import MarkdownText from "@/components/markdown";
import { isDemo, messageOf, request, send, type ApiRequestError } from "@/api";

/* ───────────── 类型与常量 ───────────── */

import DiscoveryStudio from "./DiscoveryStudio.vue";
import ExploreLab from "./ExploreLab.vue";
const lab=ref<InstanceType<typeof ExploreLab>>()
const studio=ref<InstanceType<typeof DiscoveryStudio>>()
type TemplateKey = "plan" | "wishes" | "parallel";
type Priority = "p0" | "p1" | "p2" | "p3";
const PRIORITIES: Priority[] = ["p0", "p1", "p2", "p3"];
const WISH_CATEGORIES = ["旅行", "物件", "体验", "成长", "生活", "心愿"] as const;
type WishCategory = (typeof WISH_CATEGORIES)[number];
const MAX_TASKS = 30;
const MAX_WISHES = 30;
const MAX_ROUTE_TASKS = 8;

interface PlanTask { title: string; due_date: string; priority: Priority }
interface PlanDraft { title: string; kind: "main" | "side"; description: string; tasks: PlanTask[] }
interface WishItem { title: string; category: WishCategory; price: string; note: string }
interface WishesDraft { wishes: WishItem[] }
interface RouteTask { title: string; due_date: string; priority: Priority }
interface LifeRoute {
  key: string; name: string; tagline: string; timeline: string; risk: string;
  reversibility: string; fit: string; avoid: string; tasks: RouteTask[];
}
interface ParallelDraft { topic: string; routes: LifeRoute[] }

interface ChatMessage { id: number; role: "user" | "assistant"; text: string; suggestions?: string[]; note?: boolean; model?: string }
interface HistoryItem { role: "user" | "assistant"; content: string }
interface UndoEntry { draft: PlanDraft | WishesDraft | ParallelDraft; locked: string[] }

interface PlanState {
  key: "plan"; draft: PlanDraft; history: HistoryItem[]; messages: ChatMessage[]; locked: string[];
  undo: UndoEntry[]; busy: boolean; saving: boolean; saved: boolean; savedTitle: string;
  fresh: Record<string, number>; error: string; saveKey: string; saveSig: string;
}
interface WishState {
  key: "wishes"; draft: WishesDraft; history: HistoryItem[]; messages: ChatMessage[]; locked: string[];
  undo: UndoEntry[]; busy: boolean; saving: boolean; saved: boolean; savedTitle: string;
  fresh: Record<string, number>; error: string; saveKey: string; saveSig: string;
}
interface ParallelState {
  key: "parallel"; draft: ParallelDraft; history: HistoryItem[]; messages: ChatMessage[]; locked: string[];
  undo: UndoEntry[]; busy: boolean; saving: boolean; saved: boolean; savedTitle: string;
  fresh: Record<string, number>; error: string; saveKey: string; saveSig: string;
}
type AnyState = PlanState | WishState | ParallelState;
type RouteMode = "single" | "custom";

interface StoredState {
  draft: PlanDraft | WishesDraft | ParallelDraft;
  history: HistoryItem[];
  messages: ChatMessage[];
  locked: string[];
  undo: UndoEntry[];
  saveKey?: string;
  saveSig?: string;
}
interface StoredParallelView { routeMode: RouteMode; chosenKey: string; mixTasks: RouteTask[] }
interface StoredPayload {
  v: 1; savedAt: number; active: TemplateKey;
  inputs: Record<TemplateKey, string>;
  states: Partial<Record<TemplateKey, StoredState>>;
  parallelView?: StoredParallelView;
}

interface TurnResponse {
  template: TemplateKey; reply: string; suggestions: string[]; draft: unknown;
  changed: string[]; model: string; usage: Record<string, unknown>;
}

const CATEGORY_META: Record<WishCategory, { key: string; char: string }> = {
  旅行: { key: "travel", char: "旅" }, 物件: { key: "object", char: "物" }, 体验: { key: "experience", char: "验" },
  成长: { key: "growth", char: "长" }, 生活: { key: "life", char: "生" }, 心愿: { key: "wish", char: "愿" },
};
const categoryKey = (value: string) => CATEGORY_META[value as WishCategory]?.key ?? "wish";
const categoryChar = (value: string) => CATEGORY_META[value as WishCategory]?.char ?? "愿";

/* ───────────── 工具函数 ───────────── */

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
let seq = 0;
const nextId = () => ++seq;

const PLAN_GREETING = "先不急着定计划。你想改变、开始或放下的是什么？说个大概就行，我们一句一句把它聊成能执行的步骤。";
const PLAN_START_CHIPS = ["想转行，换个方向发展", "想把身体练回来", "想把手上项目理顺"];
const WISH_GREETING = "想记下点什么？不用想得很完整，先说一件你想要的体验或东西。";
const WISH_START_CHIPS = ["想去看一次极光", "想换一台轻便笔记本", "想学会自由潜"];
const PARALLEL_GREETING = "同一件事，往往不止一条路。先告诉我你想改变或达成的目标，我把它拆成稳健、激进、折中三条路线给你比较。";
const PARALLEL_START_CHIPS = ["今年想转型做 AI 应用开发", "想把身体练回来", "想启动一个自己的小项目"];

const newPlanTask = (): PlanTask => ({ title: "", due_date: "", priority: "p2" });
const newPlanDraft = (): PlanDraft => ({ title: "", kind: "main", description: "", tasks: [] });
const newWishItem = (): WishItem => ({ title: "", category: "心愿", price: "", note: "" });
const newWishesDraft = (): WishesDraft => ({ wishes: [] });
const newParallelDraft = (): ParallelDraft => ({ topic: "", routes: [] });
const newRouteTask = (): RouteTask => ({ title: "", due_date: "", priority: "p2" });

function baseState(key: TemplateKey) {
  return {
    key, history: [] as HistoryItem[], messages: [] as ChatMessage[], locked: [] as string[],
    undo: [] as UndoEntry[], busy: false, saving: false, saved: false, savedTitle: "",
    fresh: {} as Record<string, number>, error: "", saveKey: "", saveSig: "",
  };
}
function createPlanState(): PlanState {
  return {
    ...baseState("plan"), key: "plan", draft: newPlanDraft(),
    messages: [{ id: nextId(), role: "assistant", text: PLAN_GREETING, suggestions: [...PLAN_START_CHIPS] }],
  };
}
function createWishState(): WishState {
  return {
    ...baseState("wishes"), key: "wishes", draft: newWishesDraft(),
    messages: [{ id: nextId(), role: "assistant", text: WISH_GREETING, suggestions: [...WISH_START_CHIPS] }],
  };
}
function createParallelState(): ParallelState {
  return {
    ...baseState("parallel"), key: "parallel", draft: newParallelDraft(),
    messages: [{ id: nextId(), role: "assistant", text: PARALLEL_GREETING, suggestions: [...PARALLEL_START_CHIPS] }],
  };
}

/* ───────────── 状态 ───────────── */

const active = ref<TemplateKey>("plan");
const plan = reactive<PlanState>(createPlanState());
const wish = reactive<WishState>(createWishState());
const parallel = reactive<ParallelState>(createParallelState());
const inputs = reactive<Record<TemplateKey, string>>({ plan: "", wishes: "", parallel: "" });
const chatEl = ref<HTMLElement | null>(null);
const composerEl = ref<HTMLTextAreaElement | null>(null);
const descEl = ref<HTMLTextAreaElement | null>(null);
const liveText = ref("");
const toastText = ref("");
let toastTimer = 0;
const route = useRoute(), router = useRouter();
const showExplore = ref(false);
const focusEdition = inject<boolean>("focusEdition", false);

const vault = reactive({
  checked: false, loading: false, configured: false, strong: false, ticket: "", password: "",
  unlocking: false, error: "", checkError: "",
  setupPassword: "", setupConfirm: "", settingUp: false,
});

const cur = computed<AnyState>(() => (active.value === "plan" ? plan : active.value === "wishes" ? wish : parallel));
const anyBusy = computed(() => plan.busy || plan.saving || wish.busy || wish.saving || parallel.busy || parallel.saving);
const inputText = computed({
  get: () => inputs[active.value],
  set: (value: string) => { inputs[active.value] = value; },
});
const chips = computed<string[]>(() => {
  const state = cur.value;
  if (state.busy || state.saving || state.saved) return [];
  const last = state.messages[state.messages.length - 1];
  return last?.role === "assistant" ? last.suggestions ?? [] : [];
});
const composerPlaceholder = computed(() => {
  const state = cur.value;
  if (state.saved) return "已保存。点「再写一份」继续整理下一份。";
  if (state.busy) return "AI 正在回复…";
  if (state.key === "plan") return "说说你想改变、开始或放下的方向…";
  if (state.key === "wishes") return "说说你想要的东西、体验或计划…";
  return "说说你的目标，或选择/调整一条路线…";
});

/* ───────────── 就绪与提示文案 ───────────── */

const planMissing = computed<string[]>(() => {
  const draft = plan.draft;
  const missing: string[] = [];
  if (!draft.title.trim()) missing.push("规划名称");
  if (!draft.tasks.length || draft.tasks.some(task => !task.title.trim())) missing.push("行动步骤");
  return missing;
});
const planReady = computed(() => planMissing.value.length === 0);
const wishMissing = computed<string[]>(() => {
  const list = wish.draft.wishes;
  const missing: string[] = [];
  if (!list.length) missing.push("至少一件心愿");
  else if (list.some(item => !item.title.trim())) missing.push("每件心愿的名称");
  return missing;
});
const wishReady = computed(() => wishMissing.value.length === 0);

const planConfirmTitle = computed(() => {
  if (plan.saved) return "已保存为人生规划";
  if (plan.saving) return "正在保存…";
  if (plan.busy) return "正在整理草稿…";
  return planReady.value ? "草稿可以保存了" : "草稿正在成形";
});
const planConfirmDetail = computed(() => {
  if (plan.saved) return "已写入你的规划列表；点「再写一份」可继续整理。";
  if (plan.saving) return "正在写入规划列表，请稍候。";
  if (plan.busy) return "AI 正在整理草稿区。";
  if (!planReady.value) return "还差：" + planMissing.value.join("、") + "。可在草稿区补上，或继续聊。";
  if (!plan.draft.description.trim()) return "确认后写入「人生规划」；「为什么重要」可以先留空，之后在规划里补。";
  return "确认后写入「人生规划」，任务放进阶段「行动步骤」。";
});
const planConfirmLabel = computed(() => (plan.saved ? "已保存" : plan.saving ? "保存中…" : "确认保存为规划"));

const wishConfirmTitle = computed(() => {
  if (wish.saved) return "已保存到私密心愿清单";
  if (wish.saving) return "正在加密保存…";
  if (wish.busy) return "正在整理草稿…";
  if (!wishReady.value) return "草稿正在成形";
  if (!vault.checked) return "正在检查私密区状态…";
  if (!vault.configured) return "设置私密口令后才能保存";
  if (!vault.ticket) return "解锁私密区后即可保存";
  return "草稿可以保存了";
});
const wishConfirmDetail = computed(() => {
  if (wish.saved) return "已逐条加密写入；到「私密区」输入口令即可查看。";
  if (wish.saving) return "正在逐条加密写入私密心愿清单，请稍候。";
  if (wish.busy) return "AI 正在整理草稿区。";
  if (!wishReady.value) return "还差：" + wishMissing.value.join("、") + "。可在草稿区补上，或继续聊。";
  if (!vault.checked) return "正在读取私密区状态…";
  if (!vault.configured) return "先到「私密区」设置私密口令；草稿可继续整理。";
  if (!vault.ticket) return "输入私密口令解锁后即可保存，每条心愿单独加密。";
  return "确认后逐条加密写入「私密心愿清单」。";
});
const wishConfirmLabel = computed(() => (wish.saved ? "已保存" : wish.saving ? "保存中…" : "确认保存心愿清单"));

/* ───────────── 平行人生：路线选择与混搭 ───────────── */

const ROUTE_ORDER = ["steady", "aggressive", "balanced"];
const ROUTE_LABEL: Record<string, string> = { steady: "稳健", aggressive: "激进", balanced: "折中" };
const routeMode = ref<RouteMode>("single");
const chosenKey = ref("steady");
const mixTasks = ref<RouteTask[]>([]);

const sortedRoutes = computed<LifeRoute[]>(() => {
  const routes = [...parallel.draft.routes];
  const rank = (key: string) => {
    const index = ROUTE_ORDER.indexOf(key);
    return index < 0 ? ROUTE_ORDER.length : index;
  };
  return routes.sort((a, b) => rank(a.key) - rank(b.key));
});
const selectedRoute = computed(() => sortedRoutes.value.find(route => route.key === chosenKey.value) ?? sortedRoutes.value[0]);
const parallelMissing = computed<string[]>(() => {
  const draft = parallel.draft;
  const missing: string[] = [];
  if (!draft.topic.trim()) missing.push("目标主题");
  if (!draft.routes.length) missing.push("路线方案");
  else if (draft.routes.some(route => !route.tasks.length || route.tasks.some(task => !task.title.trim()))) {
    missing.push("每条路线的行动步骤");
  }
  if (routeMode.value === "custom" && (!mixTasks.value.length || mixTasks.value.some(task => !task.title.trim()))) {
    missing.push("混搭任务");
  }
  return missing;
});
const parallelReady = computed(() => parallelMissing.value.length === 0);

const parallelConfirmTitle = computed(() => {
  if (parallel.saved) return "已保存为人生规划";
  if (parallel.saving) return "正在保存…";
  if (parallel.busy) return "正在推演路线…";
  return parallelReady.value ? "草稿可以保存了" : "草稿正在成形";
});
const parallelConfirmDetail = computed(() => {
  if (parallel.saved) return "已写入你的规划列表；点「再写一份」可继续推演。";
  if (parallel.saving) return "正在写入规划列表，请稍候。";
  if (parallel.busy) return "AI 正在生成三条路线。";
  if (!parallelReady.value) return "还差：" + parallelMissing.value.join("、") + "。可继续聊或手动补充。";
  if (routeMode.value === "custom") return `确认后把 ${mixTasks.value.length} 项混搭任务写入「人生规划」。`;
  return `确认后把「${selectedRoute.value?.name ?? "所选路线"}」写入「人生规划」，每条路线占一个阶段。`;
});
const parallelConfirmLabel = computed(() => (parallel.saved ? "已保存" : parallel.saving ? "保存中…" : "确认保存为规划"));

const mobileDraftStatus = computed<{ summary: string; action: string; ready: boolean } | null>(() => {
  if (anyBusy.value || cur.value.saved) return null;
  if (active.value === "plan") {
    if (!dirty(plan)) return null;
    return planReady.value
      ? { summary: `草稿可保存 · ${plan.draft.tasks.length} 个步骤`, action: "查看并保存", ready: true }
      : { summary: "草稿还需要补充", action: "查看草稿", ready: false };
  }
  if (active.value === "wishes") {
    if (!dirty(wish)) return null;
    if (!wishReady.value) return { summary: "心愿草稿还需要补充", action: "查看草稿", ready: false };
    return vault.ticket
      ? { summary: `草稿可保存 · ${wish.draft.wishes.length} 件心愿`, action: "查看并保存", ready: true }
      : { summary: "草稿已整理 · 保存前需解锁私密区", action: "查看并保存", ready: true };
  }
  if (!dirty(parallel)) return null;
  if (!parallelReady.value) return { summary: "路线草稿还需要补充", action: "查看草稿", ready: false };
  const count = routeMode.value === "custom" ? mixTasks.value.length : selectedRoute.value?.tasks.length ?? 0;
  return { summary: `草稿可保存 · 已选 ${count} 个步骤`, action: "查看并保存", ready: true };
});

function chooseRoute(key: string) {
  if (parallel.saved || parallel.busy || parallel.saving) return;
  routeMode.value = "single";
  chosenKey.value = key;
  live(`已选择${ROUTE_LABEL[key] ?? key}路线`);
}
function startMix() {
  if (parallel.saved || parallel.busy || parallel.saving) return;
  routeMode.value = "custom";
  const picked = selectedRoute.value?.tasks ?? [];
  mixTasks.value = picked.length
    ? picked.map(task => ({ ...task }))
    : [newRouteTask()];
  live("已进入混搭，可以从各路线挑选任务");
}
function addMixTask() {
  if (parallel.saved || mixTasks.value.length >= MAX_TASKS) return;
  mixTasks.value.push(newRouteTask());
  const index = mixTasks.value.length - 1;
  void nextTick(() => document.getElementById("cocreate-mix-task-" + index)?.focus());
}
function removeMixTask(index: number) {
  if (parallel.saved) return;
  mixTasks.value.splice(index, 1);
}
function editMixTask(index: number, field: "title" | "due_date" | "priority", event: Event) {
  if (parallel.saved) return;
  const task = mixTasks.value[index];
  if (!task) return;
  const value = (event.target as HTMLInputElement | HTMLSelectElement).value;
  if (task[field] === value) return;
  if (field === "priority") {
    task.priority = value === "p0" || value === "p1" || value === "p2" || value === "p3" ? value : "p2";
  } else {
    task[field] = value;
  }
}
function addRouteTaskToMix(route: LifeRoute) {
  if (parallel.saved) return;
  routeMode.value = "custom";
  for (const task of route.tasks) {
    if (!task.title.trim() || inMix(task) || mixTasks.value.length >= MAX_TASKS) continue;
    mixTasks.value.push({ ...task });
  }
}
function addRouteTask(routeKey: string) {
  if (parallel.saved || parallel.busy) return;
  const route = parallel.draft.routes.find(item => item.key === routeKey);
  if (!route || route.tasks.length >= MAX_ROUTE_TASKS) return;
  pushUndo(parallel);
  lockParallel("routes");
  route.tasks.push(newRouteTask());
}
function editRouteTask(routeKey: string, index: number, field: "title" | "due_date" | "priority", event: Event) {
  if (parallel.saved || parallel.busy) return;
  const route = parallel.draft.routes.find(item => item.key === routeKey);
  const task = route?.tasks[index];
  if (!task) return;
  const value = (event.target as HTMLInputElement | HTMLSelectElement).value;
  if (task[field] === value) return;
  lockParallel("routes");
  if (field === "priority") {
    task.priority = value === "p0" || value === "p1" || value === "p2" || value === "p3" ? value : "p2";
  } else {
    task[field] = value;
  }
}
function removeRouteTask(routeKey: string, index: number) {
  if (parallel.saved) return;
  const route = parallel.draft.routes.find(item => item.key === routeKey);
  if (!route) return;
  lockParallel("routes");
  route.tasks.splice(index, 1);
}
function toggleMixFromRoute(route: LifeRoute, task: RouteTask) {
  if (parallel.saved || !task.title.trim()) return;
  const index = mixTasks.value.findIndex(item => item.title === task.title);
  if (index >= 0) {
    mixTasks.value.splice(index, 1);
  } else if (mixTasks.value.length < MAX_TASKS) {
    mixTasks.value.push({ ...task });
  }
}
const inMix = (task: RouteTask) => mixTasks.value.some(item => item.title === task.title);

/* ───────────── 通用界面辅助 ───────────── */

function live(text: string) { liveText.value = text; }
function toast(text: string) {
  toastText.value = text;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => { toastText.value = ""; }, 2600);
}
function scrollChat() {
  void nextTick(() => { if (chatEl.value) chatEl.value.scrollTop = chatEl.value.scrollHeight; });
}
function resizeComposer() {
  const el = composerEl.value;
  if (!el) return;
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 112) + "px";
}
function growDesc() {
  const el = descEl.value;
  if (!el) return;
  el.style.height = "auto";
  el.style.height = Math.min(Math.max(el.scrollHeight, 25), 168) + "px";
}
watch(() => plan.draft.description, () => { void nextTick(growDesc); });
function markFresh(map: Record<string, number>, key: string) {
  const nonce = Date.now() + Math.random();
  map[key] = nonce;
  window.setTimeout(() => { if (map[key] === nonce) delete map[key]; }, 1900);
}

/* ───────────── 撤销栈与草稿比较 ───────────── */

function pushUndo(state: AnyState) {
  if (state.saved) return;
  state.undo.push({ draft: clone(state.draft), locked: [...state.locked] });
  if (state.undo.length > 30) state.undo.shift();
}
function undo(state: AnyState) {
  if (state.saved || state.busy || state.saving || !state.undo.length) return;
  const snapshot = state.undo.pop();
  if (!snapshot) return;
  if (state.key === "plan") state.draft = snapshot.draft as PlanDraft;
  else if (state.key === "wishes") state.draft = snapshot.draft as WishesDraft;
  else state.draft = snapshot.draft as ParallelDraft;
  state.locked = [...snapshot.locked];
  state.fresh = {};
  state.error = "";
  live("已撤销上一步");
}

const sameTask = (a: PlanTask | undefined, b: PlanTask) =>
  !!a && a.title === b.title && a.due_date === b.due_date && a.priority === b.priority;
function samePlan(a: PlanDraft, b: PlanDraft) {
  return a.title === b.title && a.kind === b.kind && a.description === b.description
    && a.tasks.length === b.tasks.length && a.tasks.every((task, i) => sameTask(task, b.tasks[i]));
}
const sameWish = (a: WishItem | undefined, b: WishItem) =>
  !!a && a.title === b.title && a.category === b.category && a.price === b.price && a.note === b.note;
function sameWishes(a: WishesDraft, b: WishesDraft) {
  return a.wishes.length === b.wishes.length && a.wishes.every((item, i) => sameWish(item, b.wishes[i]));
}
const sameRouteTask = (a: RouteTask | undefined, b: RouteTask) =>
  !!a && a.title === b.title && a.due_date === b.due_date && a.priority === b.priority;
function sameParallel(a: ParallelDraft, b: ParallelDraft) {
  if (a.topic !== b.topic || a.routes.length !== b.routes.length) return false;
  return a.routes.every((route, i) => {
    const other = b.routes[i];
    return !!other && route.key === other.key && route.name === other.name && route.tagline === other.tagline
      && route.timeline === other.timeline && route.risk === other.risk && route.reversibility === other.reversibility
      && route.fit === other.fit && route.avoid === other.avoid
      && route.tasks.length === other.tasks.length
      && route.tasks.every((task, j) => sameRouteTask(task, other.tasks[j]));
  });
}

/* ───────────── 模板切换与重置 ───────────── */

function switchTemplate(key: TemplateKey) {
  if (anyBusy.value || key === active.value) return;
  active.value = key;
  if (key === "wishes" && !vault.checked && !vault.loading) void checkVault();
  if (key === "parallel" && !parallel.draft.routes.length && !parallel.history.length) {
    routeMode.value = "single";
    chosenKey.value = "steady";
    mixTasks.value = [];
  }
  scrollChat();
  void nextTick(() => { resizeComposer(); if (key === "plan") growDesc(); });
}
function dirty(state: AnyState): boolean {
  if (state.saved) return false;
  if (state.key === "plan") {
    const draft = state.draft;
    return !!(draft.title.trim() || draft.description.trim() || draft.tasks.length || state.history.length);
  }
  if (state.key === "wishes") return state.draft.wishes.length > 0 || state.history.length > 0;
  return !!state.draft.topic.trim() || state.draft.routes.length > 0 || state.history.length > 0;
}
function resetPlan(force = false) {
  if (plan.busy || plan.saving) return;
  if (!force && dirty(plan) && !window.confirm("当前草稿尚未保存，重新开始会清空它。继续？")) return;
  Object.assign(plan, createPlanState());
  inputs.plan = "";
  live("已重新开始");
  scrollChat();
  void nextTick(() => { resizeComposer(); growDesc(); });
}
function resetWish(force = false) {
  if (wish.busy || wish.saving) return;
  if (!force && dirty(wish) && !window.confirm("当前草稿尚未保存，重新开始会清空它。继续？")) return;
  Object.assign(wish, createWishState());
  inputs.wishes = "";
  live("已重新开始");
  scrollChat();
  void nextTick(resizeComposer);
}
function resetParallel(force = false) {
  if (parallel.busy || parallel.saving) return;
  if (!force && dirty(parallel) && !window.confirm("当前草稿尚未保存，重新开始会清空它。继续？")) return;
  Object.assign(parallel, createParallelState());
  inputs.parallel = "";
  routeMode.value = "single";
  chosenKey.value = "steady";
  mixTasks.value = [];
  live("已重新开始");
  scrollChat();
  void nextTick(resizeComposer);
}
function resetActive() {
  if (active.value === "plan") resetPlan();
  else if (active.value === "wishes") resetWish();
  else resetParallel();
}

/* ───────────── 手动编辑：首次手改推入撤销快照并锁定字段 ───────────── */

type PlanField = "title" | "kind" | "description" | "tasks";
function lockPlan(field: PlanField) {
  if (plan.saved || plan.locked.includes(field)) return;
  pushUndo(plan);
  plan.locked.push(field);
}
function editPlanText(field: "title" | "description", event: Event) {
  if (plan.saved) return;
  const value = (event.target as HTMLInputElement | HTMLTextAreaElement).value;
  if (plan.draft[field] === value) return;
  lockPlan(field);
  plan.draft[field] = value;
  if (field === "description") growDesc();
}
function setPlanKind(kind: PlanDraft["kind"]) {
  if (plan.saved || plan.draft.kind === kind) return;
  lockPlan("kind");
  plan.draft.kind = kind;
}
function editTaskField(index: number, field: "title" | "due_date" | "priority", event: Event) {
  if (plan.saved) return;
  const task = plan.draft.tasks[index];
  if (!task) return;
  const value = (event.target as HTMLInputElement | HTMLSelectElement).value;
  if (field === "title") {
    if (task.title === value) return;
    lockPlan("tasks"); task.title = value;
  } else if (field === "due_date") {
    if (task.due_date === value) return;
    lockPlan("tasks"); task.due_date = value;
  } else {
    if (task.priority === value) return;
    lockPlan("tasks");
    task.priority = value === "p0" || value === "p1" || value === "p2" || value === "p3" ? value : "p2";
  }
}
function addPlanTask() {
  if (plan.saved || plan.draft.tasks.length >= MAX_TASKS) return;
  lockPlan("tasks");
  plan.draft.tasks.push(newPlanTask());
  const index = plan.draft.tasks.length - 1;
  void nextTick(() => document.getElementById("cocreate-task-" + index)?.focus());
}
function removePlanTask(index: number) {
  if (plan.saved) return;
  lockPlan("tasks");
  plan.draft.tasks.splice(index, 1);
}

function lockWish() {
  if (wish.saved || wish.locked.includes("wishes")) return;
  pushUndo(wish);
  wish.locked.push("wishes");
}
function editWish(index: number, field: "title" | "price" | "note" | "category", event: Event) {
  if (wish.saved) return;
  const item = wish.draft.wishes[index];
  if (!item) return;
  const value = (event.target as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement).value;
  if (item[field] === value) return;
  lockWish();
  if (field === "category") {
    item.category = (WISH_CATEGORIES as readonly string[]).includes(value) ? value as WishCategory : "心愿";
  } else {
    item[field] = value;
  }
}
function addWish() {
  if (wish.saved || wish.draft.wishes.length >= MAX_WISHES) return;
  lockWish();
  wish.draft.wishes.push(newWishItem());
  const index = wish.draft.wishes.length - 1;
  void nextTick(() => document.getElementById("cocreate-wish-" + index)?.focus());
}
function removeWish(index: number) {
  if (wish.saved) return;
  lockWish();
  wish.draft.wishes.splice(index, 1);
}

function lockParallel(field: "topic" | "routes") {
  if (parallel.saved || parallel.locked.includes(field)) return;
  pushUndo(parallel);
  parallel.locked.push(field);
}
function editParallelTopic(event: Event) {
  if (parallel.saved) return;
  const value = (event.target as HTMLInputElement).value;
  if (parallel.draft.topic === value) return;
  lockParallel("topic");
  parallel.draft.topic = value;
}

/* ───────────── 对话：一次只发一轮，失败回滚用户消息并归还输入 ───────────── */

function applyTurn(state: AnyState, before: PlanDraft | WishesDraft | ParallelDraft, result: TurnResponse) {
  if (state.key === "plan") {
    const prev = before as PlanDraft;
    const next = result.draft as PlanDraft;
    if (!samePlan(prev, next)) {
      pushUndo(state);
      state.draft = {
        title: next.title,
        kind: next.kind === "side" ? "side" : "main",
        description: next.description,
        tasks: next.tasks.map(task => ({ title: task.title, due_date: task.due_date, priority: task.priority })),
      };
    }
    for (const field of ["title", "kind", "description"] as const) {
      if (result.changed.includes(field)) markFresh(state.fresh, "field:" + field);
    }
    if (result.changed.includes("tasks")) {
      markFresh(state.fresh, "field:tasks");
      state.draft.tasks.forEach((task, i) => {
        if (i >= prev.tasks.length || !sameTask(prev.tasks[i], task)) markFresh(state.fresh, "task:" + i);
      });
    }
  } else if (state.key === "wishes") {
    const prev = before as WishesDraft;
    const next = result.draft as WishesDraft;
    if (!sameWishes(prev, next)) {
      pushUndo(state);
      state.draft = {
        wishes: next.wishes.map(item => ({ title: item.title, category: item.category, price: item.price, note: item.note })),
      };
    }
    if (result.changed.includes("wishes")) {
      markFresh(state.fresh, "field:wishes");
      state.draft.wishes.forEach((item, i) => {
        if (i >= prev.wishes.length || !sameWish(prev.wishes[i], item)) markFresh(state.fresh, "wish:" + i);
      });
    }
  } else {
    const prev = before as ParallelDraft;
    const next = result.draft as ParallelDraft;
    if (!sameParallel(prev, next)) {
      pushUndo(state);
      state.draft = {
        topic: next.topic,
        routes: next.routes.map(route => ({
          key: route.key, name: route.name, tagline: route.tagline, timeline: route.timeline,
          risk: route.risk, reversibility: route.reversibility, fit: route.fit, avoid: route.avoid,
          tasks: route.tasks.map(task => ({ title: task.title, due_date: task.due_date, priority: task.priority })),
        })),
      };
    }
    if (result.changed.includes("topic") || result.changed.includes("routes")) {
      markFresh(state.fresh, "field:routes");
      const keys = state.draft.routes.map(route => route.key);
      if (!keys.includes(chosenKey.value)) chosenKey.value = keys[0] ?? "";
    }
  }
  state.messages.push({
    id: nextId(), role: "assistant", text: result.reply, suggestions: [...(result.suggestions || [])], model: result.model,
  });
  state.history.push({ role: "assistant", content: result.reply });
  live(result.changed.length ? "AI 已回复并更新了草稿区" : "AI 已回复");
}

function fillOpening(text: string) {
  const state = cur.value;
  if (state.busy || state.saved) return;
  inputs[active.value] = text;
  live("已填入输入框，可以改完再发送");
  void nextTick(() => { resizeComposer(); composerEl.value?.focus({ preventScroll: true }); });
}

function revealComposerOnNarrow() {
  if (typeof window === "undefined" || !window.matchMedia("(max-width: 760px)").matches) return;
  void nextTick(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const box = composerEl.value?.closest(".co-composer")?.getBoundingClientRect();
    if (!box) return;
    const hint = document.querySelector(".co-composer-hint")?.getBoundingClientRect();
    const next = document.querySelector(".co-mobile-next")?.getBoundingClientRect();
    const bottom = Math.max(box.bottom, hint?.bottom ?? box.bottom, next?.bottom ?? box.bottom);
    const target = Math.min(document.documentElement.scrollHeight - window.innerHeight, Math.max(0, window.scrollY + bottom - window.innerHeight + 18));
    window.scrollTo({ top: target, behavior: reduce ? "auto" : "smooth" });
  });
}

function revealDraftOnNarrow() {
  const status = mobileDraftStatus.value;
  if (!status || typeof window === "undefined") return;
  const targetEl = document.querySelector(status.ready ? ".co-confirm" : ".co-preview");
  if (!(targetEl instanceof HTMLElement)) return;
  const rect = targetEl.getBoundingClientRect();
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const raw = status.ready
    ? window.scrollY + rect.bottom - window.innerHeight + 18
    : window.scrollY + rect.top - 12;
  const target = Math.min(document.documentElement.scrollHeight - window.innerHeight, Math.max(0, raw));
  window.scrollTo({ top: target, behavior: reduce ? "auto" : "smooth" });
  live(status.ready ? "已到保存确认区" : "已到草稿区");
}

function revealConfirmErrorOnNarrow() {
  if (typeof window === "undefined" || !window.matchMedia("(max-width: 880px)").matches) return;
  const alert = document.querySelector(".co-confirm-error");
  if (!(alert instanceof HTMLElement) || !alert.offsetParent) return;
  const box = alert.getBoundingClientRect();
  const button = document.querySelector(".co-confirm .co-primary")?.getBoundingClientRect();
  const bottom = Math.max(box.bottom, button?.bottom ?? box.bottom);
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const target = Math.min(
    document.documentElement.scrollHeight - window.innerHeight,
    Math.max(0, window.scrollY + bottom - window.innerHeight + 18),
  );
  window.scrollTo({ top: target, behavior: reduce ? "auto" : "smooth" });
}

function saveFingerprint(value: unknown): string {
  const text = JSON.stringify(value);
  let first = 0x811c9dc5;
  let second = 0x9e3779b9;
  for (let index = 0; index < text.length; index += 1) {
    const code = text.charCodeAt(index);
    first = Math.imul(first ^ code, 0x01000193);
    second = Math.imul(second ^ code, 0x85ebca6b);
  }
  return `${text.length}:${(first >>> 0).toString(16)}:${(second >>> 0).toString(16)}`;
}

function saveAttemptKey(state: PlanState | ParallelState, signature: string): string {
  if (!state.saveKey || state.saveSig !== signature) {
    state.saveKey = crypto.randomUUID();
    state.saveSig = signature;
    flushDraft();
  }
  return state.saveKey;
}

function saveFailureMessage(error: unknown): string {
  const base = messageOf(error);
  const status = (error as ApiRequestError | null)?.status;
  if (error instanceof TypeError || status === undefined || status >= 500) {
    return `${base}。网络中断时保存可能已完成：草稿未改可直接再点一次，同一次保存不会重复创建；若草稿已改，请先到「人生规划」核对。`;
  }
  return base;
}

async function sendText(raw: string) {
  const state = cur.value;
  const content = raw.trim();
  if (!content || state.busy || state.saving || state.saved) return;
  const key = active.value;
  state.error = "";
  inputs[key] = "";
  const before = clone(state.draft);
  state.history.push({ role: "user", content });
  state.messages.push({ id: nextId(), role: "user", text: content });
  state.busy = true;
  scrollChat();
  void nextTick(resizeComposer);
  try {
    const result = await send<TurnResponse>("cocreate/turn", {
      template: key,
      messages: state.history.map(item => ({ role: item.role, content: item.content })),
      draft: before,
      locked: [...state.locked],
    });
    applyTurn(state, before, result);
  } catch (error) {
    state.history.pop();
    state.messages.pop();
    if (active.value === key && !inputs[key]) inputs[key] = content;
    state.error = messageOf(error);
  } finally {
    state.busy = false;
    scrollChat();
    void nextTick(() => {
      resizeComposer();
      if (window.matchMedia("(max-width: 760px)").matches) revealComposerOnNarrow();
      else if (!state.saved) composerEl.value?.focus({ preventScroll: true });
    });
  }
}

function onComposerKeydown(event: KeyboardEvent) {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  void sendText(inputText.value);
}

/* ───────────── 私密区：状态查询与口令换票 ───────────── */

async function checkVault() {
  if (isDemo || vault.loading) return;
  vault.loading = true;
  vault.checkError = "";
  try {
    const status = await request<{ configured: boolean; strong_crypto?: boolean }>("private/status");
    vault.configured = !!status.configured;
    vault.strong = !!status.strong_crypto;
    vault.checked = true;
  } catch (error) {
    vault.checkError = messageOf(error);
  } finally {
    vault.loading = false;
  }
}
async function unlockVault() {
  if (vault.unlocking || !vault.password) return;
  vault.unlocking = true;
  vault.error = "";
  try {
    const session = await request<{ ticket: string }>("private/session", {
      method: "POST", body: JSON.stringify({ password: vault.password }),
    });
    vault.ticket = session.ticket;
    vault.password = "";
    vault.checked = true;
    live("私密区已解锁，可以保存心愿了");
  } catch (error) {
    vault.error = messageOf(error);
  } finally {
    vault.unlocking = false;
  }
}
function focusWishVaultSetup() {
  void nextTick(() => {
    const input = document.querySelector<HTMLInputElement>("#cocreate-vault-setup-password");
    if (!input) return;
    input.scrollIntoView({
      block: "center",
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
    input.focus({ preventScroll: true });
  });
}
async function setupInlineVault() {
  if (vault.settingUp || vault.unlocking || wish.saved) return;
  vault.error = "";
  const password = vault.setupPassword;
  if (password.length < 4) {
    vault.error = "私密口令至少需要 4 位。";
    return;
  }
  if (password.length > 128) {
    vault.error = "私密口令不能超过 128 位。";
    return;
  }
  if (password !== vault.setupConfirm) {
    vault.error = "两次输入的口令不一致。";
    return;
  }
  vault.settingUp = true;
  try {
    await send("private/setup", { password });
    vault.configured = true;
    vault.checked = true;
    vault.strong = true;
    vault.setupConfirm = "";
    try {
      const session = await request<{ ticket: string }>("private/session", {
        method: "POST", body: JSON.stringify({ password }),
      });
      vault.ticket = session.ticket;
      vault.setupPassword = "";
      vault.error = "";
      live("私密口令已设置并解锁，保存心愿时会逐条加密写入");
    } catch (error) {
      vault.ticket = "";
      vault.setupPassword = "";
      vault.error = "私密口令已设置，但自动解锁失败：" + messageOf(error) + "。请在上方输入口令解锁。";
    }
  } catch (error) {
    if ((error as ApiRequestError).status === 409) {
      vault.configured = true;
      vault.checked = true;
      vault.setupPassword = "";
      vault.setupConfirm = "";
      vault.ticket = "";
      vault.error = "私密口令已设置，请输入口令解锁后保存。";
    } else {
      vault.error = messageOf(error);
    }
  } finally {
    vault.settingUp = false;
  }
}

/* ───────────── 确认保存：规划一条记录；心愿逐条走既有加密接口 ───────────── */

async function confirmPlan() {
  if (!planReady.value || plan.saved || plan.busy || plan.saving) return;
  plan.saving = true;
  plan.error = "";
  const requestKey = saveAttemptKey(plan, saveFingerprint({ draft: plan.draft }));
  try {
    const saved = await send<{ id: string; version: number; title: string; replayed?: boolean }>("cocreate/plans", {
      draft: clone(plan.draft), request_key: requestKey,
    });
    plan.saved = true;
    plan.savedTitle = saved.title;
    const noteText = saved.replayed ? `已确认上次保存成功，未重复创建：「${saved.title}」。` : `已保存为规划「${saved.title}」。`;
    plan.messages.push({ id: nextId(), role: "assistant", text: noteText, note: true });
    toast(saved.replayed ? `已确认保存「${saved.title}」，没有重复创建` : `已保存为规划「${saved.title}」`);
    live(saved.replayed ? "已确认上次保存成功，未重复创建" : "规划已保存");
    scrollChat();
  } catch (error) {
    plan.error = saveFailureMessage(error);
    void nextTick(revealConfirmErrorOnNarrow);
  } finally {
    plan.saving = false;
  }
}

async function confirmWish() {
  if (!wishReady.value || wish.saved || wish.busy || wish.saving || !vault.ticket) return;
  wish.saving = true;
  wish.error = "";
  const pending: WishItem[] = clone(wish.draft.wishes);
  let savedCount = 0;
  try {
    while (pending.length) {
      const item = pending[0];
      // 复用既有私密加密写入接口：每条心愿单独一条密文记录。
      await send("private/wish", {
        data: {
          title: item.title.trim(), category: item.category, price: item.price, note: item.note,
          emoji: "", done: false,
        },
        ticket: vault.ticket,
      });
      pending.shift();
      savedCount += 1;
    }
    wish.saved = true;
    wish.messages.push({
      id: nextId(), role: "assistant", note: true,
      text: `已把 ${savedCount} 件心愿加密保存到私密心愿清单。`,
    });
    toast(`已保存 ${savedCount} 件心愿`);
    live("心愿已保存到私密心愿清单");
    scrollChat();
  } catch (error) {
    const detail = messageOf(error);
    if (savedCount > 0) {
      // 已保存的从草稿移除，避免再次确认时重复写入；旧撤销快照一并作废。
      wish.draft.wishes = pending;
      wish.undo.splice(0);
      wish.error = `已保存 ${savedCount} 件，剩余 ${pending.length} 件未保存：${detail}。可直接再次确认保存剩余心愿。`;
      live(`已保存 ${savedCount} 件心愿，还有 ${pending.length} 件未保存`);
    } else {
      wish.error = detail;
    }
    if (/解锁票据|口令/.test(detail)) vault.ticket = "";
    void nextTick(revealConfirmErrorOnNarrow);
  } finally {
    wish.saving = false;
  }
}

async function confirmParallel() {
  if (!parallelReady.value || parallel.saved || parallel.busy || parallel.saving) return;
  parallel.saving = true;
  parallel.error = "";
  const selection = routeMode.value === "custom"
    ? { mode: "custom", tasks: mixTasks.value.map(task => ({ ...task })) }
    : { mode: "single", key: selectedRoute.value?.key ?? chosenKey.value };
  const requestKey = saveAttemptKey(parallel, saveFingerprint({ draft: parallel.draft, selection }));
  try {
    const saved = await send<{ id: string; version: number; title: string; replayed?: boolean }>("cocreate/parallel/plans", {
      draft: clone(parallel.draft), selection, request_key: requestKey,
    });
    parallel.saved = true;
    parallel.savedTitle = saved.title;
    parallel.messages.push({
      id: nextId(), role: "assistant", note: true,
      text: saved.replayed
        ? `已确认上次保存成功，未重复创建：「${saved.title}」。`
        : `已把「${selection.mode === "custom" ? "我的混搭" : selectedRoute.value?.name ?? "所选路线"}」保存为规划「${saved.title}」。`,
    });
    toast(saved.replayed ? `已确认保存「${saved.title}」，没有重复创建` : `已保存为规划「${saved.title}」`);
    live(saved.replayed ? "已确认上次保存成功，未重复创建" : "平行人生路线已保存");
    scrollChat();
  } catch (error) {
    parallel.error = saveFailureMessage(error);
    void nextTick(revealConfirmErrorOnNarrow);
  } finally {
    parallel.saving = false;
  }
}

/* ───────────── 本机草稿暂存：未保存草稿跨刷新/换页恢复，保存或重新开始即清除 ───────────── */

const DRAFT_STORAGE_KEY = "shilie.cocreate.draft.v1";
const TEMPLATE_KEYS: TemplateKey[] = ["plan", "wishes", "parallel"];
const PLAN_LOCKABLE = ["title", "kind", "description", "tasks"] as const;
const WISH_LOCKABLE = ["wishes"] as const;
const PARALLEL_LOCKABLE = ["topic", "routes"] as const;
const SAVE_KEY_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const SAVE_SIG_PATTERN = /^\d+:[0-9a-f]{1,8}:[0-9a-f]{1,8}$/;
const MAX_STORED_ROUTES = 12;
const storageAvailable = ref(true);
const storageRestored = ref(false);
const hasStoredDraft = ref(false);
const storedAt = ref(0);
let flushTimer = 0;

const isObj = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const textOf = (value: unknown): string => (typeof value === "string" ? value : "");
const priorityOf = (value: unknown): Priority =>
  value === "p0" || value === "p1" || value === "p2" || value === "p3" ? value : "p2";

function restoreTask(value: unknown): RouteTask | null {
  if (!isObj(value)) return null;
  return { title: textOf(value.title), due_date: textOf(value.due_date), priority: priorityOf(value.priority) };
}
function restoreTaskList(value: unknown, max: number): RouteTask[] {
  if (!Array.isArray(value)) return [];
  return value.slice(0, max).map(restoreTask).filter((task): task is RouteTask => task !== null);
}
function restorePlanDraft(value: unknown): PlanDraft | null {
  if (!isObj(value)) return null;
  return {
    title: textOf(value.title), kind: value.kind === "side" ? "side" : "main",
    description: textOf(value.description),
    tasks: restoreTaskList(value.tasks, MAX_TASKS).map(task => ({ ...task })),
  };
}
function restoreWishDraft(value: unknown): WishesDraft | null {
  if (!isObj(value) || !Array.isArray(value.wishes)) return null;
  const wishes: WishItem[] = [];
  for (const raw of value.wishes.slice(0, MAX_WISHES)) {
    if (!isObj(raw)) continue;
    const category: WishCategory = typeof raw.category === "string" && (WISH_CATEGORIES as readonly string[]).includes(raw.category)
      ? raw.category as WishCategory : "心愿";
    wishes.push({ title: textOf(raw.title), category, price: textOf(raw.price), note: textOf(raw.note) });
  }
  return { wishes };
}
function restoreRoute(value: unknown): LifeRoute | null {
  if (!isObj(value)) return null;
  return {
    key: textOf(value.key), name: textOf(value.name), tagline: textOf(value.tagline), timeline: textOf(value.timeline),
    risk: textOf(value.risk), reversibility: textOf(value.reversibility), fit: textOf(value.fit), avoid: textOf(value.avoid),
    tasks: restoreTaskList(value.tasks, MAX_ROUTE_TASKS),
  };
}
function restoreParallelDraft(value: unknown): ParallelDraft | null {
  if (!isObj(value)) return null;
  const routes = Array.isArray(value.routes)
    ? value.routes.slice(0, MAX_STORED_ROUTES).map(restoreRoute).filter((route): route is LifeRoute => route !== null)
    : [];
  return { topic: textOf(value.topic), routes };
}
function restoreDraftValue(key: TemplateKey, value: unknown): PlanDraft | WishesDraft | ParallelDraft | null {
  if (key === "plan") return restorePlanDraft(value);
  if (key === "wishes") return restoreWishDraft(value);
  return restoreParallelDraft(value);
}
function restoreHistory(value: unknown): HistoryItem[] {
  if (!Array.isArray(value)) return [];
  const out: HistoryItem[] = [];
  for (const raw of value.slice(-200)) {
    if (!isObj(raw) || typeof raw.content !== "string") continue;
    if (raw.role !== "user" && raw.role !== "assistant") continue;
    out.push({ role: raw.role, content: raw.content });
  }
  return out;
}
function restoreMessages(value: unknown, greeting: string, chips: string[]): ChatMessage[] {
  const out: ChatMessage[] = [];
  if (Array.isArray(value)) {
    for (const raw of value.slice(-200)) {
      if (!isObj(raw) || typeof raw.text !== "string") continue;
      const message: ChatMessage = { id: nextId(), role: raw.role === "user" ? "user" : "assistant", text: raw.text };
      if (Array.isArray(raw.suggestions)) {
        const suggestions = raw.suggestions.filter((item): item is string => typeof item === "string").slice(0, 8);
        if (suggestions.length) message.suggestions = suggestions;
      }
      if (typeof raw.model === "string" && /^[A-Za-z0-9_.:/+@-]{1,160}$/.test(raw.model)) message.model = raw.model;
      if (raw.note === true) message.note = true;
      out.push(message);
    }
  }
  if (!out.length) out.push({ id: nextId(), role: "assistant", text: greeting, suggestions: [...chips] });
  return out;
}
function restoreLocked(value: unknown, allowed: readonly string[]): string[] {
  if (!Array.isArray(value)) return [];
  return [...new Set(value.filter((item): item is string => typeof item === "string" && allowed.includes(item)))];
}
function restoreUndo(key: TemplateKey, value: unknown, allowed: readonly string[]): UndoEntry[] {
  if (!Array.isArray(value)) return [];
  const out: UndoEntry[] = [];
  for (const raw of value.slice(-30)) {
    if (!isObj(raw)) continue;
    const draft = restoreDraftValue(key, raw.draft);
    if (!draft) continue;
    out.push({ draft, locked: restoreLocked(raw.locked, allowed) });
  }
  return out;
}
function restoreSaveAttempt(state: PlanState | ParallelState, value: Record<string, unknown>) {
  if (typeof value.saveKey === "string" && SAVE_KEY_PATTERN.test(value.saveKey)
    && typeof value.saveSig === "string" && SAVE_SIG_PATTERN.test(value.saveSig)) {
    state.saveKey = value.saveKey;
    state.saveSig = value.saveSig;
  }
}

function restorePlanFrom(value: Record<string, unknown>): boolean {
  const draft = restorePlanDraft(value.draft);
  if (!draft) return false;
  plan.draft = draft;
  plan.history = restoreHistory(value.history);
  plan.messages = restoreMessages(value.messages, PLAN_GREETING, PLAN_START_CHIPS);
  plan.locked = restoreLocked(value.locked, PLAN_LOCKABLE);
  plan.undo = restoreUndo("plan", value.undo, PLAN_LOCKABLE);
  restoreSaveAttempt(plan, value);
  return true;
}
function restoreWishFrom(value: Record<string, unknown>): boolean {
  const draft = restoreWishDraft(value.draft);
  if (!draft) return false;
  wish.draft = draft;
  wish.history = restoreHistory(value.history);
  wish.messages = restoreMessages(value.messages, WISH_GREETING, WISH_START_CHIPS);
  wish.locked = restoreLocked(value.locked, WISH_LOCKABLE);
  wish.undo = restoreUndo("wishes", value.undo, WISH_LOCKABLE);
  return true;
}
function restoreParallelFrom(value: Record<string, unknown>): boolean {
  const draft = restoreParallelDraft(value.draft);
  if (!draft) return false;
  parallel.draft = draft;
  parallel.history = restoreHistory(value.history);
  parallel.messages = restoreMessages(value.messages, PARALLEL_GREETING, PARALLEL_START_CHIPS);
  parallel.locked = restoreLocked(value.locked, PARALLEL_LOCKABLE);
  parallel.undo = restoreUndo("parallel", value.undo, PARALLEL_LOCKABLE);
  restoreSaveAttempt(parallel, value);
  return true;
}
function dropStoredDraft() {
  try { window.localStorage.removeItem(DRAFT_STORAGE_KEY); } catch { /* storage blocked: keep working in memory */ }
}
function detectStorage(): boolean {
  try {
    const probe = DRAFT_STORAGE_KEY + ".probe";
    window.localStorage.setItem(probe, "1");
    window.localStorage.removeItem(probe);
    return true;
  } catch { return false; }
}
function restoreDraft() {
  storageAvailable.value = detectStorage();
  if (!storageAvailable.value) return;
  let raw: string | null = null;
  try { raw = window.localStorage.getItem(DRAFT_STORAGE_KEY); } catch { storageAvailable.value = false; return; }
  if (!raw) return;
  let data: unknown;
  try { data = JSON.parse(raw); } catch { dropStoredDraft(); return; }
  if (!isObj(data) || data.v !== 1 || !isObj(data.states)) { dropStoredDraft(); return; }
  const states = data.states;
  const restoredKeys: TemplateKey[] = [];
  if (isObj(states.plan) && restorePlanFrom(states.plan)) restoredKeys.push("plan");
  if (isObj(states.wishes) && restoreWishFrom(states.wishes)) restoredKeys.push("wishes");
  if (isObj(states.parallel) && restoreParallelFrom(states.parallel)) restoredKeys.push("parallel");
  let restoredInput = false;
  if (isObj(data.inputs)) {
    for (const key of TEMPLATE_KEYS) {
      const value = data.inputs[key];
      if (typeof value === "string" && value) { inputs[key] = value.slice(0, 800); restoredInput = true; }
    }
  }
  if (restoredKeys.includes("parallel") && isObj(data.parallelView)) {
    const view = data.parallelView;
    routeMode.value = view.routeMode === "custom" ? "custom" : "single";
    chosenKey.value = typeof view.chosenKey === "string" && view.chosenKey ? view.chosenKey : "steady";
    mixTasks.value = restoreTaskList(view.mixTasks, MAX_TASKS);
  }
  if (!restoredKeys.length && !restoredInput) { dropStoredDraft(); return; }
  if (typeof data.active === "string" && (TEMPLATE_KEYS as string[]).includes(data.active)) {
    active.value = data.active as TemplateKey;
  }
  storageRestored.value = true;
  hasStoredDraft.value = true;
  storedAt.value = typeof data.savedAt === "number" && Number.isFinite(data.savedAt) ? data.savedAt : Date.now();
  live("已恢复上次未保存的草稿");
}

function stateFor(key: TemplateKey): AnyState {
  if (key === "plan") return plan;
  if (key === "wishes") return wish;
  return parallel;
}
function worthStoring(key: TemplateKey, state: AnyState): boolean {
  if (state.saved) return false;
  return dirty(state) || state.locked.length > 0 || state.undo.length > 0 || inputs[key].length > 0;
}
function captureState(state: AnyState): StoredState {
  const captured: StoredState = {
    draft: clone(state.draft),
    history: state.history.map(item => ({ role: item.role, content: item.content })),
    messages: state.messages.map(message => {
      const copy: ChatMessage = { id: message.id, role: message.role, text: message.text };
      if (message.suggestions) copy.suggestions = [...message.suggestions];
      if (message.model) copy.model = message.model;
      if (message.note) copy.note = true;
      return copy;
    }),
    locked: [...state.locked],
    undo: state.undo.map(entry => ({ draft: clone(entry.draft), locked: [...entry.locked] })),
  };
  if ((state.key === "plan" || state.key === "parallel") && state.saveKey && state.saveSig) {
    captured.saveKey = state.saveKey;
    captured.saveSig = state.saveSig;
  }
  return captured;
}
function flushDraft() {
  window.clearTimeout(flushTimer);
  flushTimer = 0;
  if (!storageAvailable.value) return;
  const inputSnapshot: Record<TemplateKey, string> = { plan: inputs.plan.slice(0, 800), wishes: inputs.wishes.slice(0, 800), parallel: inputs.parallel.slice(0, 800) };
  for (const key of TEMPLATE_KEYS) {
    if (stateFor(key).saved) inputSnapshot[key] = "";
  }
  const payload: StoredPayload = {
    v: 1, savedAt: Date.now(), active: active.value, inputs: inputSnapshot, states: {},
  };
  for (const key of TEMPLATE_KEYS) {
    const state = stateFor(key);
    if (!worthStoring(key, state)) continue;
    payload.states[key] = captureState(state);
  }
  const hasState = Object.keys(payload.states).length > 0;
  const hasInput = TEMPLATE_KEYS.some(key => inputSnapshot[key].length > 0);
  try {
    if (!hasState && !hasInput) {
      window.localStorage.removeItem(DRAFT_STORAGE_KEY);
      hasStoredDraft.value = false;
      storedAt.value = 0;
      storageRestored.value = false;
      return;
    }
    if (payload.states.parallel) {
      payload.parallelView = { routeMode: routeMode.value, chosenKey: chosenKey.value, mixTasks: mixTasks.value.map(task => ({ ...task })) };
    }
    window.localStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(payload));
    hasStoredDraft.value = true;
    storedAt.value = payload.savedAt;
    storageRestored.value = false;
  } catch {
    // 配额不足或隐私模式禁写：不中断当前编辑，降级为仅本页保存。
    storageAvailable.value = false;
    storageRestored.value = false;
  }
}
function scheduleFlush() {
  if (!storageAvailable.value) return;
  window.clearTimeout(flushTimer);
  flushTimer = window.setTimeout(() => { flushTimer = 0; flushDraft(); }, 250);
}

const stashNote = computed(() => {
  if (!storageAvailable.value) return "本机暂存不可用，草稿仅保留在本页";
  if (storageRestored.value) return "已恢复上次未保存的草稿";
  if (hasStoredDraft.value) {
    const time = new Date(storedAt.value);
    const hh = String(time.getHours()).padStart(2, "0");
    const mm = String(time.getMinutes()).padStart(2, "0");
    return `草稿已暂存到本机 ${hh}:${mm}`;
  }
  return "未保存草稿会自动暂存在本机";
});
const composerHint = computed(() => {
  if (!storageAvailable.value) return "发给当前模型 · 不公开 · 草稿仅留本页 · Enter 发送";
  return active.value === "parallel"
    ? "发给当前模型 · 不公开 · 约 10–60 秒/轮 · Enter 发送"
    : "发给当前模型 · 不公开 · 约 5–25 秒/轮 · Enter 发送";
});
const busyHint = computed(() => active.value === "parallel"
  ? "正在整理三条路线（通常约 10–60 秒）…"
  : "正在整理草稿（通常约 5–25 秒）…");

restoreDraft();
function applyIncomingTemplate() {
  const rawTemplate = route.query.template;
  const template = (Array.isArray(rawTemplate) ? rawTemplate[0] : rawTemplate) as TemplateKey | undefined;
  const requested = template && (TEMPLATE_KEYS as string[]).includes(template) ? template : "";
  if (requested) active.value = requested;
  const rawPrompt = route.query.prompt;
  const prompt = typeof rawPrompt === "string" ? rawPrompt.trim().slice(0, 800) : "";
  if (prompt) {
    const state = stateFor(active.value);
    const pristine = !dirty(state) && !state.saved && !state.locked.length && !state.undo.length
      && !state.history.length && !inputs[active.value].trim();
    if (pristine) {
      inputs[active.value] = prompt;
      live("已载入示例问题，可以直接发送，也可以先改成你的情况");
    } else {
      toast("你已有未保存的草稿，示例问题没有覆盖它；可手动输入或重新开始");
    }
  }
  if (requested || prompt) {
    const query = { ...route.query };
    delete query.template;
    delete query.prompt;
    void router.replace({ path: route.path, query });
  }
}
applyIncomingTemplate();
watch([active, () => plan, () => wish, () => parallel, () => inputs, routeMode, chosenKey, () => mixTasks.value], () => {
  scheduleFlush();
}, { deep: true });

/* ───────────── 生命周期 ───────────── */

onMounted(() => {
  window.addEventListener("pagehide", flushDraft);
  if (active.value === "wishes" && !vault.checked && !vault.loading) void checkVault();
  scrollChat();
  void nextTick(() => {
    resizeComposer(); growDesc();
    composerEl.value?.focus({ preventScroll: true });
  });
});
onUnmounted(() => {
  window.removeEventListener("pagehide", flushDraft);
  flushDraft();
  window.clearTimeout(toastTimer);
  vault.ticket = "";
  vault.password = "";
  vault.setupPassword = "";
  vault.setupConfirm = "";
  vault.settingUp = false;
});

onBeforeRouteLeave(() => {
  if (anyBusy.value) return window.confirm("AI 正在处理或保存，离开会中断当前请求，未返回的结果不会写入。确定离开吗？");
  if (!storageAvailable.value && (dirty(plan) || dirty(wish) || dirty(parallel))) {
    return window.confirm("当前浏览器无法暂存草稿，离开后会丢失。确定离开吗？");
  }
  return true;
});
</script>

<template>
  <section class="co-create">
    <p v-if="isDemo" class="co-demo-note">
      演示模式不连接模型，也不读写私密区。以正式构建打开并配置模型连接后即可使用 AI 共创。
    </p>

    <template v-else>
      <div class="co-top">
        <div class="co-tabs" role="tablist" aria-label="共创模板">
          <button
            type="button" role="tab" class="co-tab" :class="{ 'is-active': active === 'plan' }"
            :aria-selected="active === 'plan'" :disabled="anyBusy" @click="switchTemplate('plan')"
          >
            <span class="co-tab-icon" aria-hidden="true"><Map :size="17" /></span>
            <span class="co-tab-text"><strong>人生规划</strong><small>把方向聊成行动</small></span>
          </button>
          <button
            type="button" role="tab" class="co-tab" :class="{ 'is-active': active === 'wishes' }"
            :aria-selected="active === 'wishes'" :disabled="anyBusy" @click="switchTemplate('wishes')"
          >
            <span class="co-tab-icon" aria-hidden="true"><Heart :size="17" /></span>
            <span class="co-tab-text"><strong>心愿清单</strong><small>把想要的先记下来</small></span>
          </button>
          <button
            type="button" role="tab" class="co-tab" :class="{ 'is-active': active === 'parallel' }"
            :aria-selected="active === 'parallel'" :disabled="anyBusy" @click="switchTemplate('parallel')"
          >
            <span class="co-tab-icon" aria-hidden="true"><GitBranch :size="17" /></span>
            <span class="co-tab-text"><strong>平行人生</strong><small>同一目标，三种走法</small></span>
          </button>
        </div>
        <div class="co-top-side">
          <span class="co-stash" :class="{ 'is-warn': !storageAvailable }" role="status">{{ stashNote }}</span>
          <button v-if="!isDemo && !focusEdition" type="button" class="co-ghost" :aria-expanded="showExplore" aria-controls="cocreate-explore-tools" @click="showExplore = !showExplore">
            <Sparkles :size="13" aria-hidden="true" /> {{ showExplore ? "收起探索工具" : "探索工具" }}
          </button>
          <button type="button" class="co-ghost" :disabled="anyBusy" @click="resetActive">
            <RotateCcw :size="13" aria-hidden="true" /> 重新开始
          </button>
        </div>
      </div>

      <div v-if="showExplore && !isDemo && !focusEdition" id="cocreate-explore-tools" class="co-explore-panel">
        <DiscoveryStudio @experiment="active === 'wishes' ? switchTemplate('plan') : undefined; nextTick(()=>lab?.fromStudio($event))" ref="studio" />
        <ExploreLab v-if="active !== 'wishes'" ref="lab" @review="studio?.review($event)" :route-goal="active !== 'parallel' ? '' : [parallel.draft.topic, routeMode === 'custom' ? '我的混搭' : selectedRoute?.name, ...(routeMode === 'custom' ? mixTasks : selectedRoute?.tasks ?? []).map(t => t.title)].filter(Boolean).join(' · ')" :key="active" :busy="anyBusy" :saved="!!cur.saved" :text="inputText" @insert="inputText = $event; composerEl?.focus()" />
      </div>
      <div class="co-stage">
        <!-- 对话 -->
        <section class="co-dialogue" aria-label="与 AI 对话">
          <div class="co-pane-head">
            <div class="co-pane-title"><span class="co-ai-seal" aria-hidden="true">时</span><h2>对话</h2></div>
            <span class="co-pane-hint">首轮先给初步步骤 · 再追问 1 件事</span>
          </div>
          <div v-if="active === 'wishes' && !wish.saved && vault.checked && !vault.configured && vault.strong" class="co-vault-early" role="status">
            <Lock :size="13" aria-hidden="true" />
            <span>保存心愿前需先设置私密口令；可以先聊，草稿会自动暂存。</span>
            <button type="button" class="co-vault-early-link" @click="focusWishVaultSetup">立即设置</button>
          </div>
          <div ref="chatEl" class="co-chat" :class="{ 'is-empty': !cur.history.length && !cur.busy }" role="log" aria-live="polite" aria-relevant="additions">
            <template v-for="message in cur.messages" :key="message.id">
              <p v-if="message.note" class="co-chat-note">{{ message.text }}</p>
              <div v-else-if="message.role === 'assistant'" class="co-msg co-msg-ai">
                <span class="co-ai-mark" aria-hidden="true">时</span>
                <div class="co-msg-body">
                  <p class="co-msg-name">时列 · AI 共创</p>
                  <MarkdownText class="co-ai-text" :text="message.text" />
                  <p v-if="message.model" class="co-msg-source">由 {{ message.model }} 生成 · 未公开、未保存</p>
                </div>
              </div>
              <div v-else class="co-msg co-msg-user"><p class="co-user-bubble">{{ message.text }}</p></div>
            </template>
            <div v-if="cur.busy" class="co-typing" role="status">
              <span class="co-typing-dots" aria-hidden="true"><i></i><i></i><i></i></span>
              <span>{{ busyHint }}</span>
            </div>
          </div>
          <div v-if="chips.length" class="co-chips" aria-label="快捷回答">
            <span class="co-chips-label">{{ cur.history.length ? "接下来可以这样回（点一下填入，可修改）" : "可以这样开头（点一下填入，可修改）" }}</span>
            <button
              v-for="chip in chips" :key="chip" type="button" class="co-chip"
              :disabled="cur.busy || cur.saved" @click="fillOpening(chip)"
            >{{ chip }}</button>
          </div>
          <p v-if="cur.error" class="co-error" role="alert">{{ cur.error }}</p>
          <form class="co-composer" :class="{ 'is-locked': cur.saved || cur.busy }" @submit.prevent="sendText(inputText)">
            <textarea
              ref="composerEl" v-model="inputText" rows="1" maxlength="800"
              :disabled="cur.saved || cur.busy" :placeholder="composerPlaceholder" aria-label="输入消息"
              @input="resizeComposer" @keydown="onComposerKeydown"
            ></textarea>
            <button
              type="submit" class="co-send" aria-label="发送消息"
              :disabled="cur.saved || cur.busy || !inputText.trim()"
            ><ArrowUp :size="16" aria-hidden="true" /></button>
          </form>
          <div class="co-composer-hint">{{ composerHint }}</div>
          <button v-if="mobileDraftStatus" type="button" class="co-mobile-next" @click="revealDraftOnNarrow">
            <span>{{ mobileDraftStatus.summary }}</span>
            <strong>{{ mobileDraftStatus.action }}<ArrowDown :size="13" aria-hidden="true" /></strong>
          </button>
        </section>

        <!-- 人生规划草稿 -->
        <section v-if="active === 'plan'" class="co-preview" aria-label="实时草稿">
          <div class="co-pane-head co-preview-head">
            <div class="co-prev-left">
              <h2>实时草稿</h2>
              <span class="co-badge" :class="{ working: plan.busy || plan.saving, saved: plan.saved }" role="status">
                <i aria-hidden="true"></i>{{ plan.saved ? "已保存" : plan.saving ? "正在保存…" : plan.busy ? "AI 正在整理…" : "未保存" }}
              </span>
            </div>
            <button
              type="button" class="co-undo"
              :disabled="plan.saved || plan.busy || plan.saving || !plan.undo.length" @click="undo(plan)"
            ><Undo2 :size="13" aria-hidden="true" /> 撤销上一步</button>
          </div>
          <div class="co-paper-scroll">
            <div class="co-paper">
              <div v-if="plan.saved" class="co-saved" role="status">
                <span class="co-saved-icon" aria-hidden="true"><Check :size="14" /></span>
                <div class="co-saved-copy">
                  <strong>已保存为人生规划「{{ plan.savedTitle }}」</strong>
                  <span>已写入你的规划列表。<RouterLink to="/module/planning">去「人生规划」查看</RouterLink></span>
                </div>
              </div>

              <div class="co-field" :class="{ 'is-fresh': !!plan.fresh['field:title'] }">
                <div class="co-field-head">
                  <label class="co-label" for="cocreate-plan-title">规划名称</label>
                  <span v-if="plan.locked.includes('title')" class="co-mark lock"><i aria-hidden="true"></i>已手改 · AI 不会覆盖</span>
                  <span v-else-if="plan.fresh['field:title']" class="co-mark fresh"><i aria-hidden="true"></i>刚刚更新</span>
                </div>
                <input
                  id="cocreate-plan-title" class="co-title-input" type="text" maxlength="160"
                  :value="plan.draft.title" placeholder="给这份规划起个名字…" :disabled="plan.saved"
                  @input="editPlanText('title', $event)"
                />
              </div>

              <div class="co-field" :class="{ 'is-fresh': !!plan.fresh['field:kind'] }">
                <div class="co-field-head">
                  <span id="cocreate-plan-kind-label" class="co-label">类型</span>
                  <span v-if="plan.locked.includes('kind')" class="co-mark lock"><i aria-hidden="true"></i>已手改 · AI 不会覆盖</span>
                  <span v-else-if="plan.fresh['field:kind']" class="co-mark fresh"><i aria-hidden="true"></i>刚刚更新</span>
                </div>
                <div class="co-kind-row" role="group" aria-labelledby="cocreate-plan-kind-label">
                  <button
                    type="button" class="co-kind-btn" :class="{ 'is-active': plan.draft.kind === 'main' }"
                    :aria-pressed="plan.draft.kind === 'main'" :disabled="plan.saved" @click="setPlanKind('main')"
                  >主线 <small>长期方向</small></button>
                  <button
                    type="button" class="co-kind-btn" :class="{ 'is-active': plan.draft.kind === 'side' }"
                    :aria-pressed="plan.draft.kind === 'side'" :disabled="plan.saved" @click="setPlanKind('side')"
                  >支线 <small>并行的尝试</small></button>
                </div>
              </div>

              <div class="co-field" :class="{ 'is-fresh': !!plan.fresh['field:description'] }">
                <div class="co-field-head">
                  <label class="co-label" for="cocreate-plan-desc">为什么重要</label>
                  <span v-if="plan.locked.includes('description')" class="co-mark lock"><i aria-hidden="true"></i>已手改 · AI 不会覆盖</span>
                  <span v-else-if="plan.fresh['field:description']" class="co-mark fresh"><i aria-hidden="true"></i>刚刚更新</span>
                </div>
                <textarea
                  id="cocreate-plan-desc" ref="descEl" class="co-plain-textarea" rows="1" maxlength="4000"
                  :value="plan.draft.description" placeholder="写一句它对你的意义，之后回看时会更清楚…"
                  :disabled="plan.saved" @input="editPlanText('description', $event)"
                ></textarea>
              </div>

              <div class="co-rule" aria-hidden="true"></div>

              <section class="co-section" aria-labelledby="cocreate-tasks-title">
                <div class="co-tasks-head">
                  <div class="co-tasks-title-wrap">
                    <h3 id="cocreate-tasks-title" class="co-tasks-title">行动步骤</h3>
                    <span v-if="plan.draft.tasks.length" class="co-count">{{ plan.draft.tasks.length }} 项</span>
                    <span v-if="plan.locked.includes('tasks')" class="co-mark lock"><i aria-hidden="true"></i>已手改 · AI 不会覆盖</span>
                    <span v-else-if="plan.fresh['field:tasks']" class="co-mark fresh"><i aria-hidden="true"></i>刚刚更新</span>
                  </div>
                  <button
                    type="button" class="co-add"
                    :disabled="plan.saved || plan.draft.tasks.length >= MAX_TASKS" @click="addPlanTask"
                  ><Plus :size="13" aria-hidden="true" /> 添加任务</button>
                </div>
                <ol v-if="plan.draft.tasks.length" class="co-tasks">
                  <li
                    v-for="(task, index) in plan.draft.tasks" :key="index" class="co-task"
                    :class="{ 'is-fresh': !!plan.fresh['task:' + index] }"
                  >
                    <span class="co-task-index" aria-hidden="true">{{ index + 1 }}</span>
                    <div class="co-task-main">
                      <input
                        :id="'cocreate-task-' + index" class="co-task-title" type="text" maxlength="160"
                        :value="task.title" placeholder="这一步具体做什么？" :aria-label="`第 ${index + 1} 项任务名称`"
                        :disabled="plan.saved" @input="editTaskField(index, 'title', $event)"
                      />
                      <div class="co-task-meta">
                        <label class="co-pill">
                          <CalendarDays :size="11" aria-hidden="true" />
                          <input
                            class="co-task-date" type="date" :value="task.due_date"
                            :aria-label="`第 ${index + 1} 项截止日期`" :disabled="plan.saved"
                            @input="editTaskField(index, 'due_date', $event)"
                          />
                        </label>
                        <label class="co-pill">
                          <select
                            class="co-task-priority" :value="task.priority"
                            :aria-label="`第 ${index + 1} 项优先级`" :disabled="plan.saved"
                            @change="editTaskField(index, 'priority', $event)"
                          ><option v-for="priority in PRIORITIES" :key="priority" :value="priority">{{ priority.toUpperCase() }}</option></select>
                        </label>
                      </div>
                    </div>
                    <button
                      type="button" class="co-icon-btn" :aria-label="`删除第 ${index + 1} 项任务`"
                      :disabled="plan.saved" @click="removePlanTask(index)"
                    ><Trash2 :size="14" aria-hidden="true" /></button>
                  </li>
                </ol>
                <div v-else class="co-empty-small">
                  <span class="co-empty-glyph" aria-hidden="true"><ListTodo :size="15" /></span>
                  <p>还没有行动步骤。继续和 AI 聊，或点「添加任务」自己写。</p>
                </div>
              </section>
            </div>
          </div>
          <footer class="co-confirm">
            <p v-if="plan.error" class="co-confirm-error" role="alert">{{ plan.error }}</p>
            <div class="co-confirm-copy"><strong>{{ planConfirmTitle }}</strong><span>{{ planConfirmDetail }}</span></div>
            <div class="co-confirm-actions">
              <button v-if="plan.saved" type="button" class="co-secondary" @click="resetPlan(true)">再写一份</button>
              <button
                type="button" class="co-primary" :class="{ 'is-saved': plan.saved }"
                :disabled="!planReady || plan.busy || plan.saving || plan.saved" @click="confirmPlan"
              >{{ planConfirmLabel }}</button>
            </div>
          </footer>
        </section>

        <!-- 平行人生草稿 -->
        <section v-else-if="active === 'parallel'" class="co-preview" aria-label="路线推演草稿">
          <div class="co-pane-head co-preview-head">
            <div class="co-prev-left">
              <h2>路线推演</h2>
              <span class="co-badge" :class="{ working: parallel.busy || parallel.saving, saved: parallel.saved }" role="status">
                <i aria-hidden="true"></i>{{ parallel.saved ? "已保存" : parallel.saving ? "正在保存…" : parallel.busy ? "AI 正在推演…" : "未保存" }}
              </span>
            </div>
            <button
              type="button" class="co-undo"
              :disabled="parallel.saved || parallel.busy || parallel.saving || !parallel.undo.length" @click="undo(parallel)"
            ><Undo2 :size="13" aria-hidden="true" /> 撤销上一步</button>
          </div>
          <div class="co-paper-scroll">
            <div class="co-paper">
              <div v-if="parallel.saved" class="co-saved" role="status">
                <span class="co-saved-icon" aria-hidden="true"><Check :size="14" /></span>
                <div class="co-saved-copy">
                  <strong>已保存为人生规划「{{ parallel.savedTitle }}」</strong>
                  <span><RouterLink to="/module/planning">去「人生规划」查看</RouterLink>；点「再写一份」继续推演下一个目标。</span>
                </div>
              </div>

              <div class="co-field" :class="{ 'is-fresh': !!parallel.fresh['field:topic'] }">
                <div class="co-field-head">
                  <label class="co-label" for="cocreate-parallel-topic">目标主题</label>
                  <span v-if="parallel.locked.includes('topic')" class="co-mark lock"><i aria-hidden="true"></i>已手改 · AI 不会覆盖</span>
                  <span v-else-if="parallel.fresh['field:topic']" class="co-mark fresh"><i aria-hidden="true"></i>刚刚更新</span>
                </div>
                <input
                  id="cocreate-parallel-topic" class="co-title-input" type="text" maxlength="160"
                  :value="parallel.draft.topic" placeholder="你想改变或达成什么？" :disabled="parallel.saved"
                  @input="editParallelTopic"
                />
              </div>

              <div class="co-route-mode" role="group" aria-label="路线选择方式">
                <button
                  type="button" class="co-kind-btn" :class="{ 'is-active': routeMode === 'single' }"
                  :aria-pressed="routeMode === 'single'" :disabled="parallel.saved || parallel.busy || !sortedRoutes.length"
                  @click="routeMode = 'single'"
                >单选一条 <small>整条路线落库</small></button>
                <button
                  type="button" class="co-kind-btn" :class="{ 'is-active': routeMode === 'custom' }"
                  :aria-pressed="routeMode === 'custom'" :disabled="parallel.saved || parallel.busy || !sortedRoutes.length"
                  @click="startMix"
                >混搭任务 <small>从各路线挑步骤</small></button>
              </div>

              <div v-if="parallel.fresh['field:routes']" class="co-mark fresh" style="margin:8px 0 0"><i aria-hidden="true"></i>路线刚刚更新</div>

              <div v-if="sortedRoutes.length" class="co-routes" :class="{ 'is-single': routeMode === 'single' }">
                <article
                  v-for="(route, index) in sortedRoutes" :key="route.key || index" class="co-route"
                  :class="{ 'is-chosen': routeMode === 'single' && chosenKey === route.key }"
                >
                  <div class="co-route-head">
                    <button
                      type="button" class="co-route-pick" :disabled="parallel.saved || parallel.busy"
                      @click="chooseRoute(route.key)"
                    >
                      <span class="co-route-key">{{ ROUTE_LABEL[route.key] ?? route.key }}</span>
                      <span class="co-route-name">{{ route.name }}</span>
                      <small>{{ route.tagline }}</small>
                      <small v-if="routeMode === 'single'" class="co-route-mobile-note">{{ route.key === chosenKey ? "已选 · 步骤在下方展开" : "点一下选这条路线并展开步骤" }}</small>
                    </button>
                    <span v-if="routeMode === 'single' && chosenKey === route.key" class="co-route-check" aria-hidden="true"><Check :size="14" /></span>
                  </div>
                  <div class="co-route-facts">
                    <span v-if="route.timeline"><strong>周期</strong> {{ route.timeline }}</span>
                    <span v-if="route.risk"><strong>风险</strong> {{ route.risk }}</span>
                    <span v-if="route.reversibility"><strong>可逆</strong> {{ route.reversibility }}</span>
                    <span v-if="route.fit"><strong>适合</strong> {{ route.fit }}</span>
                    <span v-if="route.avoid"><strong>不宜</strong> {{ route.avoid }}</span>
                  </div>
                  <div class="co-route-tasks-head">
                    <span>行动步骤</span>
                    <button
                      v-if="routeMode === 'custom'" type="button" class="co-route-task-add"
                      :disabled="parallel.saved || parallel.busy || route.tasks.length >= MAX_ROUTE_TASKS"
                      @click="addRouteTaskToMix(route)"
                    >全部加入混搭</button>
                    <button
                      v-else type="button" class="co-route-task-add"
                      :disabled="parallel.saved || parallel.busy || route.tasks.length >= MAX_ROUTE_TASKS"
                      @click="addRouteTask(route.key)"
                    >+ 加一步</button>
                  </div>
                  <ol class="co-route-tasks">
                    <li v-for="(task, ti) in route.tasks" :key="ti" class="co-route-task">
                      <button
                        v-if="routeMode === 'custom'" type="button" class="co-mix-toggle"
                        :class="{ 'is-on': inMix(task) }" :disabled="parallel.saved || !task.title.trim()"
                        :aria-label="inMix(task) ? '从混搭移除' : '加入混搭'"
                        @click="toggleMixFromRoute(route, task)"
                      >{{ inMix(task) ? "✓" : "+" }}</button>
                      <span v-else class="co-route-task-index" aria-hidden="true">{{ ti + 1 }}</span>
                      <div class="co-route-task-body">
                        <input
                          class="co-route-task-title" type="text" maxlength="160" :value="task.title"
                          :aria-label="`${route.name}第 ${ti + 1} 步`" :disabled="parallel.saved || parallel.busy"
                          placeholder="这一步具体做什么？"
                          @input="editRouteTask(route.key, ti, 'title', $event)"
                        />
                        <div class="co-task-meta">
                          <label class="co-pill">
                            <CalendarDays :size="11" aria-hidden="true" />
                            <input
                              class="co-task-date" type="date" :value="task.due_date"
                              :aria-label="`${route.name}第 ${ti + 1} 步截止日期`"
                              :disabled="parallel.saved || parallel.busy"
                              @input="editRouteTask(route.key, ti, 'due_date', $event)"
                            />
                          </label>
                          <label class="co-pill">
                            <select
                              class="co-task-priority" :value="task.priority"
                              :aria-label="`${route.name}第 ${ti + 1} 步优先级`"
                              :disabled="parallel.saved || parallel.busy"
                              @change="editRouteTask(route.key, ti, 'priority', $event)"
                            ><option v-for="priority in PRIORITIES" :key="priority" :value="priority">{{ priority.toUpperCase() }}</option></select>
                          </label>
                        </div>
                      </div>
                      <button
                        type="button" class="co-icon-btn" :aria-label="`删除${route.name}第 ${ti + 1} 步`"
                        :disabled="parallel.saved || parallel.busy" @click="removeRouteTask(route.key, ti)"
                      ><Trash2 :size="13" aria-hidden="true" /></button>
                    </li>
                  </ol>
                </article>
              </div>
              <div v-else class="co-empty-small">
                <span class="co-empty-glyph" aria-hidden="true"><GitBranch :size="15" /></span>
                <p>还没有路线。告诉 AI 你的目标，它会给出稳健 / 激进 / 折中三种走法。</p>
              </div>

              <section v-if="routeMode === 'custom'" class="co-mix-section" aria-labelledby="cocreate-mix-title">
                <div class="co-tasks-head">
                  <div class="co-tasks-title-wrap">
                    <h3 id="cocreate-mix-title" class="co-tasks-title">我的混搭</h3>
                    <span class="co-count">{{ mixTasks.length }} 项</span>
                  </div>
                  <button type="button" class="co-add" :disabled="parallel.saved || mixTasks.length >= MAX_TASKS" @click="addMixTask">
                    <Plus :size="13" aria-hidden="true" /> 添加任务
                  </button>
                </div>
                <ol v-if="mixTasks.length" class="co-tasks">
                  <li v-for="(task, index) in mixTasks" :key="index" class="co-task">
                    <span class="co-task-index" aria-hidden="true">{{ index + 1 }}</span>
                    <div class="co-task-main">
                      <input
                        :id="'cocreate-mix-task-' + index" class="co-task-title" type="text" maxlength="160"
                        :value="task.title" placeholder="这一步具体做什么？"
                        :aria-label="`混搭第 ${index + 1} 项任务名称`" :disabled="parallel.saved"
                        @input="editMixTask(index, 'title', $event)"
                      />
                      <div class="co-task-meta">
                        <label class="co-pill">
                          <CalendarDays :size="11" aria-hidden="true" />
                          <input
                            class="co-task-date" type="date" :value="task.due_date"
                            :aria-label="`混搭第 ${index + 1} 项截止日期`" :disabled="parallel.saved"
                            @input="editMixTask(index, 'due_date', $event)"
                          />
                        </label>
                        <label class="co-pill">
                          <select
                            class="co-task-priority" :value="task.priority"
                            :aria-label="`混搭第 ${index + 1} 项优先级`" :disabled="parallel.saved"
                            @change="editMixTask(index, 'priority', $event)"
                          ><option v-for="priority in PRIORITIES" :key="priority" :value="priority">{{ priority.toUpperCase() }}</option></select>
                        </label>
                      </div>
                    </div>
                    <button type="button" class="co-icon-btn" :aria-label="`删除混搭第 ${index + 1} 项`" :disabled="parallel.saved" @click="removeMixTask(index)">
                      <Trash2 :size="14" aria-hidden="true" />
                    </button>
                  </li>
                </ol>
                <div v-else class="co-empty-small">
                  <span class="co-empty-glyph" aria-hidden="true"><ListTodo :size="15" /></span>
                  <p>点路线上方的「+」挑选步骤，或手动添加你自己的任务。</p>
                </div>
              </section>
            </div>
          </div>
          <footer class="co-confirm">
            <p v-if="parallel.error" class="co-confirm-error" role="alert">{{ parallel.error }}</p>
            <div class="co-confirm-copy"><strong>{{ parallelConfirmTitle }}</strong><span>{{ parallelConfirmDetail }}</span></div>
            <div class="co-confirm-actions">
              <button v-if="parallel.saved" type="button" class="co-secondary" @click="resetParallel(true)">再写一份</button>
              <button
                type="button" class="co-primary" :class="{ 'is-saved': parallel.saved }"
                :disabled="!parallelReady || parallel.busy || parallel.saving || parallel.saved" @click="confirmParallel"
              >{{ parallelConfirmLabel }}</button>
            </div>
          </footer>
        </section>

        <!-- 心愿清单草稿 -->
        <section v-else class="co-preview" aria-label="实时草稿">
          <div class="co-pane-head co-preview-head">
            <div class="co-prev-left">
              <h2>实时草稿</h2>
              <span class="co-badge" :class="{ working: wish.busy || wish.saving, saved: wish.saved }" role="status">
                <i aria-hidden="true"></i>{{ wish.saved ? "已保存" : wish.saving ? "正在保存…" : wish.busy ? "AI 正在整理…" : "未保存" }}
              </span>
            </div>
            <button
              type="button" class="co-undo"
              :disabled="wish.saved || wish.busy || wish.saving || !wish.undo.length" @click="undo(wish)"
            ><Undo2 :size="13" aria-hidden="true" /> 撤销上一步</button>
          </div>
          <div class="co-paper-scroll">
            <div class="co-paper">
              <div v-if="wish.saved" class="co-saved" role="status">
                <span class="co-saved-icon" aria-hidden="true"><Check :size="14" /></span>
                <div class="co-saved-copy">
                  <strong>已保存到私密心愿清单</strong>
                  <span>已逐条加密写入。到「私密区」输入口令即可查看。<RouterLink to="/module/private">去「私密区」</RouterLink></span>
                </div>
              </div>

              <div class="co-wish-head">
                <div>
                  <h3 class="co-wish-title">心愿清单</h3>
                  <p class="co-wish-sub">先记下来，不急着实现。</p>
                </div>
                <span class="co-wish-count" aria-hidden="true">{{ String(wish.draft.wishes.length).padStart(2, "0") }}</span>
              </div>

              <div v-if="wish.draft.wishes.length" class="co-wish-list">
                <article
                  v-for="(item, index) in wish.draft.wishes" :key="index" class="co-wish-card"
                  :class="{ 'is-fresh': !!wish.fresh['wish:' + index] }"
                >
                  <span class="co-wish-seal" :class="'cat-' + categoryKey(item.category)" aria-hidden="true">{{ categoryChar(item.category) }}</span>
                  <div class="co-wish-body">
                    <div class="co-wish-top">
                      <input
                        :id="'cocreate-wish-' + index" class="co-wish-title-input" type="text" maxlength="160"
                        :value="item.title" placeholder="想要什么？" :aria-label="`第 ${index + 1} 件心愿名称`"
                        :disabled="wish.saved" @input="editWish(index, 'title', $event)"
                      />
                      <input
                        class="co-wish-price" type="text" maxlength="40" :value="item.price"
                        placeholder="预算，如 ¥6,000 左右" :aria-label="`第 ${index + 1} 件心愿预算`"
                        :disabled="wish.saved" @input="editWish(index, 'price', $event)"
                      />
                    </div>
                    <textarea
                      class="co-wish-note" rows="1" maxlength="2000" :value="item.note"
                      placeholder="备注：为什么想要、什么时候去…" :aria-label="`第 ${index + 1} 件心愿备注`"
                      :disabled="wish.saved" @input="editWish(index, 'note', $event)"
                    ></textarea>
                    <div class="co-wish-foot">
                      <label class="co-wish-cat">
                        分类
                        <select
                          :value="item.category" :aria-label="`第 ${index + 1} 件心愿分类`" :disabled="wish.saved"
                          @change="editWish(index, 'category', $event)"
                        ><option v-for="category in WISH_CATEGORIES" :key="category" :value="category">{{ category }}</option></select>
                      </label>
                      <button
                        type="button" class="co-icon-btn" :aria-label="`删除第 ${index + 1} 件心愿`"
                        :disabled="wish.saved" @click="removeWish(index)"
                      ><Trash2 :size="14" aria-hidden="true" /></button>
                    </div>
                  </div>
                </article>
              </div>
              <div v-else class="co-wish-empty">
                <span class="co-wish-empty-art" aria-hidden="true"><Heart :size="21" /></span>
                <strong>心愿清单还是空的</strong>
                <p>和 AI 聊聊你想要什么，或点下方「再加一件」自己记。</p>
              </div>

              <p v-if="wish.locked.includes('wishes')" class="co-wish-lock lock"><i aria-hidden="true"></i>已手改 · AI 不会覆盖这份清单</p>
              <p v-else-if="wish.fresh['field:wishes']" class="co-wish-lock fresh"><i aria-hidden="true"></i>刚刚更新</p>

              <button
                type="button" class="co-wish-add"
                :disabled="wish.saved || wish.draft.wishes.length >= MAX_WISHES" @click="addWish"
              ><Plus :size="13" aria-hidden="true" /> 再加一件</button>
            </div>
          </div>

          <div v-if="!wish.saved" class="co-vault" aria-label="私密区状态">
            <div v-if="vault.loading || (!vault.checked && !vault.checkError)" class="co-vault-line">正在检查私密区状态…</div>
            <div v-else-if="vault.checkError" class="co-vault-line err" role="alert">
              {{ vault.checkError }}
              <button type="button" class="co-link-btn" @click="checkVault">重试</button>
            </div>
            <div v-else-if="!vault.configured && !vault.strong" class="co-vault-line err">当前后端未启用强加密，无法设置私密口令，也就不能保存心愿。</div>
            <form v-else-if="!vault.configured" class="co-vault-setup" @submit.prevent="setupInlineVault">
              <p class="co-vault-setup-title"><Lock :size="12" aria-hidden="true" /> 首次保存心愿前，设置这个体验账号的私密口令</p>
              <div class="co-vault-setup-row">
                <label for="cocreate-vault-setup-password">新私密口令</label>
                <input
                  id="cocreate-vault-setup-password" v-model="vault.setupPassword" type="password"
                  autocomplete="new-password" minlength="4" maxlength="128" required placeholder="至少 4 位"
                  :disabled="vault.settingUp"
                />
                <label for="cocreate-vault-setup-confirm">再输入一次</label>
                <input
                  id="cocreate-vault-setup-confirm" v-model="vault.setupConfirm" type="password"
                  autocomplete="new-password" maxlength="128" required placeholder="确认口令"
                  :disabled="vault.settingUp"
                />
                <button type="submit" class="co-secondary" :disabled="vault.settingUp || vault.unlocking || !vault.setupPassword || !vault.setupConfirm">
                  {{ vault.settingUp ? "设置并解锁中…" : "设置并解锁" }}
                </button>
              </div>
              <p class="co-vault-setup-note">口令只属于本体验账号，遗失无法找回；设置后会立即解锁，可继续留在本页整理、保存心愿。</p>
              <span v-if="vault.error" class="co-vault-err" role="alert">{{ vault.error }}</span>
            </form>
            <div v-else-if="!vault.strong" class="co-vault-line err">当前后端未启用强加密，无法保存心愿。</div>
            <div v-else-if="vault.ticket" class="co-vault-line ok">
              <LockOpen :size="12" aria-hidden="true" /> 私密区已解锁 · 保存时逐条加密写入
            </div>
            <form v-else class="co-vault-form" @submit.prevent="unlockVault">
              <label for="cocreate-vault-password"><Lock :size="12" aria-hidden="true" /> 私密口令</label>
              <input
                id="cocreate-vault-password" v-model="vault.password" type="password"
                autocomplete="current-password" maxlength="128" required placeholder="解锁后才能保存心愿"
              />
              <button type="submit" class="co-secondary" :disabled="vault.unlocking || !vault.password">
                {{ vault.unlocking ? "解锁中…" : "解锁" }}
              </button>
              <span v-if="vault.error" class="co-vault-err" role="alert">{{ vault.error }}</span>
            </form>
          </div>

          <footer class="co-confirm">
            <p v-if="wish.error" class="co-confirm-error" role="alert">{{ wish.error }}</p>
            <div class="co-confirm-copy"><strong>{{ wishConfirmTitle }}</strong><span>{{ wishConfirmDetail }}</span></div>
            <div class="co-confirm-actions">
              <button v-if="wish.saved" type="button" class="co-secondary" @click="resetWish(true)">再写一份</button>
              <button
                type="button" class="co-primary" :class="{ 'is-saved': wish.saved }"
                :disabled="!wishReady || !vault.ticket || wish.busy || wish.saving || wish.saved" @click="confirmWish"
              >{{ wishConfirmLabel }}</button>
            </div>
          </footer>
        </section>
      </div>

      <Teleport to="body">
        <Transition name="co-toast">
          <div v-if="toastText" class="co-toast" role="status"><i aria-hidden="true"></i>{{ toastText }}</div>
        </Transition>
      </Teleport>
      <div class="co-sr-only" aria-live="polite">{{ liveText }}</div>
    </template>
  </section>
</template>

<style scoped>
.co-create {
  --co-surface: #fffdf9;
  --co-ink: #2b241e;
  --co-ink-soft: #4f4034;
  --co-muted: #746558;
  --co-line: #e8dccb;
  --co-accent: #a94f25;
  --co-accent-deep: #873b18;
  --co-accent-soft: #f6e3d3;
  --co-sage: #466b58;
  --co-sage-deep: #2f5a44;
  --co-sage-soft: #edf5ee;
  --co-shadow: 0 30px 70px -32px rgba(88, 56, 28, .34), 0 4px 14px rgba(88, 56, 28, .05);
  display: grid;
  gap: 10px;
  min-width: 0;
  color: var(--co-ink);
  font-family: var(--sans);
  font-size: 14px;
}
/* 共创页是一屏工作台：底部留白收紧，避免整页出现无意义的滚动条 */
:global(.content-shell:has(.co-create)) { padding-bottom: 8px; }
.co-create button { font-family: inherit; }
.co-create button:focus-visible,
.co-create select:focus-visible,
.co-create a:focus-visible { outline: 2px solid var(--co-accent); outline-offset: 2px; }
.co-create input:focus-visible,
.co-create textarea:focus-visible { outline: none; }
.co-create a { color: var(--co-accent-deep); text-decoration: underline; text-underline-offset: 2px; }
.co-sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
.co-explore-panel { display: grid; gap: 10px; min-width: 0; }
.co-demo-note { margin: 0; padding: 18px 20px; border-radius: 14px; background: #fffdf9; border: 1px solid var(--co-line); color: var(--co-ink-soft); line-height: 1.7; }

/* 顶部：模板切换 + 重新开始 */
.co-top { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.co-tabs { display: inline-flex; gap: 2px; padding: 3px; border-radius: 13px; background: rgba(255, 253, 249, .72); border: 1px solid #eadbc9; flex-wrap: wrap; }
.co-tab { display: inline-flex; align-items: center; gap: 8px; padding: 5px 13px 5px 7px; border-radius: 10px; border: 1px solid transparent; background: transparent; color: #6a594a; cursor: pointer; text-align: left; transition: background .18s ease, border-color .18s ease, color .18s ease, box-shadow .18s ease; }
.co-tab:hover:not(:disabled):not(.is-active) { background: rgba(255, 253, 249, .8); }
.co-tab.is-active { background: #fffdf9; border-color: #ecdccb; box-shadow: 0 6px 14px -10px rgba(97, 61, 30, .45), inset 0 1px 0 #fff; }
.co-tab:disabled { opacity: .6; cursor: default; }
.co-tab-icon { width: 27px; height: 27px; border-radius: 8px; display: grid; place-items: center; flex: none; background: #f3e8da; color: #8b5a3c; transition: background .2s ease, color .2s ease; }
.co-tab.is-active .co-tab-icon { background: linear-gradient(145deg, #b95d31, #9e461f); color: #fff8ef; }
.co-tab-text { display: flex; flex-direction: column; gap: 0; min-width: 0; }
.co-tab-text strong { font-size: 13px; font-weight: 600; line-height: 1.35; letter-spacing: .02em; white-space: nowrap; color: inherit; }
.co-tab.is-active .co-tab-text strong { color: #33271e; }
.co-tab-text small { font-size: 10.5px; line-height: 1.3; color: #8a7868; white-space: nowrap; }
.co-top-side { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.co-stash { display: inline-flex; align-items: center; gap: 5px; max-width: 100%; font-size: 11px; line-height: 1.45; color: #7b6a59; letter-spacing: .015em; }
.co-stash::before { content: ""; flex: none; width: 5px; height: 5px; border-radius: 50%; background: #8aa387; }
.co-stash.is-warn { color: #8c3524; }
.co-stash.is-warn::before { background: #c2674b; }
.co-ghost { display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 32px; padding: 0 12px; border-radius: 10px; border: 1px solid rgba(213, 193, 169, .85); background: rgba(255, 252, 246, .58); color: #5c4a3b; font-size: 12px; font-weight: 500; letter-spacing: .02em; cursor: pointer; transition: background .18s ease, border-color .18s ease, color .18s ease, transform .12s ease; }
.co-ghost:hover:not(:disabled) { background: #fffdf9; border-color: #cfb596; color: #3c2c1f; }
.co-ghost:active:not(:disabled) { transform: translateY(1px); }
.co-ghost:disabled { opacity: .6; cursor: default; }

/* 主舞台 */
.co-stage {
  display: grid; grid-template-columns: minmax(300px, 39%) minmax(0, 1fr);
  height: clamp(500px, calc(100vh - 262px), 880px); min-width: 0;
  border-radius: 22px; overflow: hidden;
  border: 1px solid rgba(255, 255, 255, .78);
  background: var(--co-surface); box-shadow: var(--co-shadow);
}
.co-pane-head { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 18px 22px 12px; }
.co-pane-title { display: flex; align-items: center; gap: 9px; }
.co-pane-title h2, .co-prev-left h2 { margin: 0; font-size: 14.5px; font-weight: 600; letter-spacing: .02em; color: #34281f; }
.co-ai-seal { width: 24px; height: 24px; border-radius: 8px; display: grid; place-items: center; flex: none; background: linear-gradient(145deg, #b95d31, #9b441e); color: #fff8ef; font-family: var(--serif); font-size: 12.5px; font-weight: 700; box-shadow: 0 5px 10px -6px rgba(138, 62, 28, .6); }
.co-pane-hint { font-size: 11px; color: #8a7868; letter-spacing: .02em; white-space: nowrap; }

/* 对话列 */
.co-dialogue { display: flex; flex-direction: column; min-width: 0; min-height: 0; position: relative; background: linear-gradient(180deg, #fcf7ef 0%, #f9f2e8 100%); border-right: 1px solid rgba(224, 207, 187, .72); }
.co-chat { flex: 1; min-height: 0; overflow-y: auto; padding: 8px 22px 6px; display: flex; flex-direction: column; gap: 16px; scrollbar-width: thin; scrollbar-color: #d9c8b4 transparent; }
.co-chat.is-empty { justify-content: center; padding-bottom: 16px; }
.co-vault-early { flex: none; display: flex; align-items: center; flex-wrap: wrap; gap: 5px 8px; margin: 0 22px 4px; padding: 8px 11px; border: 1px solid #ecd5b8; border-radius: 10px; background: #fff6ea; color: #7b5735; font-size: 11.5px; line-height: 1.55; }
.co-vault-early > svg { flex: none; color: #a4612a; }
.co-vault-early > span { flex: 1 1 190px; min-width: 0; }
.co-vault-early-link { flex: none; border: 0; padding: 0; background: transparent; color: var(--co-accent-deep); font: inherit; font-weight: 600; text-decoration: underline; text-underline-offset: 2px; white-space: nowrap; cursor: pointer; }
.co-msg { display: flex; gap: 10px; align-items: flex-start; max-width: 100%; }
.co-msg-ai { animation: co-fade-up .3s cubic-bezier(.2, .7, .3, 1) both; }
.co-ai-mark { width: 25px; height: 25px; border-radius: 50%; flex: none; display: grid; place-items: center; margin-top: 1px; background: #f3e4d2; border: 1px solid #ecd3bb; color: var(--co-accent-deep); font-family: var(--serif); font-size: 12px; font-weight: 700; }
.co-msg-body { min-width: 0; flex: 1; }
.co-msg-name { margin: 0 0 3px; font-size: 11px; font-weight: 500; letter-spacing: .04em; color: #917e6d; }
.co-ai-text { margin: 0; font-family: var(--serif); font-size: 16px; font-weight: 500; line-height: 1.78; letter-spacing: .005em; color: #33281f; overflow-wrap: anywhere; white-space: normal; }
.co-ai-text :deep(p) { margin: 0 0 .65em; }
.co-ai-text :deep(strong) { color: #33281f; font-weight: 700; }
.co-msg-source { margin: 5px 0 0; font-size: 10.5px; line-height: 1.5; color: #948373; letter-spacing: .02em; }
.co-msg-user { justify-content: flex-end; }
.co-user-bubble { margin: 0; max-width: 88%; padding: 9px 14px; border-radius: 16px 16px 5px 16px; background: #f2e5d5; border: 1px solid #ead8c3; color: #3b2e24; font-size: 13.5px; line-height: 1.65; white-space: pre-wrap; overflow-wrap: anywhere; box-shadow: inset 0 1px 0 rgba(255, 255, 255, .55); }
.co-chat-note { margin: 0; align-self: center; padding: 5px 12px; border-radius: 999px; background: var(--co-sage-soft); border: 1px solid #d3e4d6; color: var(--co-sage-deep); font-size: 11.5px; line-height: 1.5; text-align: center; }
.co-typing { display: inline-flex; align-items: center; gap: 8px; padding-top: 2px; font-size: 12px; color: #86715f; letter-spacing: .02em; }
.co-typing-dots { display: inline-flex; align-items: center; gap: 3px; height: 14px; }
.co-typing-dots i { width: 5px; height: 5px; border-radius: 50%; background: #b9805a; animation: co-blink 1.1s infinite ease-in-out; }
.co-typing-dots i:nth-child(2) { animation-delay: .16s; }
.co-typing-dots i:nth-child(3) { animation-delay: .32s; }

.co-chips { flex: none; display: flex; flex-wrap: wrap; gap: 7px; padding: 9px 22px 10px; }
.co-chips-label { flex: none; width: 100%; margin-bottom: -1px; font-size: 10.5px; color: #948373; letter-spacing: .04em; }
.co-chip { appearance: none; max-width: 100%; padding: 7px 12px; border-radius: 999px; border: 1px solid #dccab5; background: rgba(255, 253, 249, .8); color: #564435; font-size: 12px; line-height: 1.25; text-align: left; cursor: pointer; transition: background .18s ease, border-color .18s ease, color .18s ease, transform .15s ease; }
.co-chip:first-child { border-color: #d9a982; background: #fbf0e4; color: #873b19; }
.co-chip:hover:not(:disabled) { border-color: #bb8a68; background: #fff8ef; color: #7c3515; transform: translateY(-1px); }
.co-chip:active:not(:disabled) { transform: translateY(0); }
.co-chip:disabled { opacity: .45; cursor: default; }

.co-error { flex: none; margin: 0 20px 8px; padding: 8px 11px; border-radius: 10px; border: 1px solid #ecc9c0; background: #fdf1ee; color: #8c3524; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }

.co-composer { flex: none; margin: 0 18px; display: flex; align-items: flex-end; gap: 8px; padding: 8px 8px 8px 14px; border-radius: 16px; background: #fffdf9; border: 1px solid #e0d0bc; box-shadow: 0 8px 22px -16px rgba(89, 55, 24, .38), inset 0 1px 0 #fff; transition: border-color .18s ease, box-shadow .18s ease, background .18s ease; }
.co-composer:focus-within { border-color: #c99571; box-shadow: 0 0 0 3px rgba(169, 79, 37, .08), 0 10px 24px -16px rgba(89, 55, 24, .38); }
.co-composer.is-locked { background: #faf6ef; box-shadow: none; }
.co-composer textarea { flex: 1; min-width: 0; min-height: 24px; max-height: 112px; padding: 5px 0; border: 0; outline: 0; background: transparent; resize: none; overflow-y: auto; font: inherit; font-size: 13.5px; line-height: 1.55; color: var(--co-ink); }
.co-composer textarea::placeholder { color: #a08e7d; }
.co-composer textarea:disabled { cursor: default; }
.co-send { width: 36px; height: 36px; flex: none; display: grid; place-items: center; border: 0; border-radius: 11px; background: var(--co-accent); color: #fff8ef; cursor: pointer; box-shadow: 0 6px 14px -8px rgba(138, 62, 28, .66); transition: background .18s ease, transform .12s ease, opacity .18s ease, box-shadow .18s ease; }
.co-send:hover:not(:disabled) { background: var(--co-accent-deep); transform: translateY(-1px); }
.co-send:active:not(:disabled) { transform: translateY(0); }
.co-send:disabled { opacity: .36; cursor: default; box-shadow: none; }
.co-composer-hint { flex: none; padding: 7px 22px 12px; font-size: 10.5px; color: #948373; letter-spacing: .015em; line-height: 1.5; }
.co-mobile-next { display: none; }

/* 草稿列 */
.co-preview { display: flex; flex-direction: column; min-width: 0; min-height: 0; position: relative; background: #fffdf9; }
.co-preview-head { border-bottom: 1px solid #f0e6d8; }
.co-prev-left { display: flex; align-items: center; gap: 10px; min-width: 0; flex-wrap: wrap; }
.co-badge { display: inline-flex; align-items: center; gap: 6px; padding: 3px 9px 3px 8px; border-radius: 999px; border: 1px solid #f1dcc4; background: #fbf1e5; color: #8d572a; font-size: 10.5px; font-weight: 500; letter-spacing: .03em; white-space: nowrap; transition: background .2s ease, color .2s ease, border-color .2s ease; }
.co-badge i { width: 5px; height: 5px; border-radius: 50%; background: #c9823f; flex: none; }
.co-badge.working { background: #f6f0e8; color: #75614e; border-color: #e7dccf; }
.co-badge.working i { background: #b39a80; animation: co-pulse 1s ease-in-out infinite; }
.co-badge.saved { background: var(--co-sage-soft); color: var(--co-sage-deep); border-color: #d3e3d6; }
.co-badge.saved i { background: #5b8a6c; }
.co-undo { appearance: none; display: inline-flex; align-items: center; gap: 5px; padding: 6px 9px; border: 1px solid transparent; border-radius: 9px; background: transparent; color: #746152; font-size: 11.5px; letter-spacing: .02em; cursor: pointer; transition: background .18s ease, color .18s ease, border-color .18s ease, opacity .18s ease; white-space: nowrap; flex: none; }
.co-undo:hover:not(:disabled) { background: #fbf5ec; border-color: #f0e4d5; color: #4e3c2e; }
.co-undo:disabled { opacity: .34; cursor: default; }
.co-paper-scroll { flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: thin; scrollbar-color: #d9c8b4 transparent; background: radial-gradient(620px 240px at 88% 0%, rgba(248, 231, 212, .32), rgba(248, 231, 212, 0) 70%), #fffdf9; }
.co-paper { padding: 18px 26px 22px; min-height: 100%; }

.co-field { position: relative; margin: 0 -10px; padding: 6px 10px 6px; border-radius: 12px; transition: background .24s ease, box-shadow .2s ease; }
.co-field:hover { background: #fcf7f0; }
.co-field:focus-within { background: #fdf8f1; box-shadow: inset 0 0 0 1px #ead8c3; }
.co-field.is-fresh { background: linear-gradient(90deg, rgba(246, 227, 211, .72), rgba(246, 227, 211, 0) 88%); }
.co-field-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-height: 17px; margin-bottom: 2px; }
.co-label { font-size: 11px; font-weight: 500; color: #8b7867; letter-spacing: .05em; }
.co-mark { display: inline-flex; align-items: center; gap: 4px; font-size: 10.5px; font-weight: 500; letter-spacing: .02em; white-space: nowrap; }
.co-mark i, .co-wish-lock i { width: 5px; height: 5px; border-radius: 50%; background: currentColor; display: inline-block; flex: none; }
.co-mark.lock, .co-wish-lock.lock { color: #8b6d54; }
.co-mark.fresh, .co-wish-lock.fresh { color: var(--co-accent-deep); }
.co-title-input { width: 100%; padding: 0; border: 0; outline: 0; background: transparent; font-family: var(--serif); font-size: 26px; font-weight: 700; line-height: 1.3; letter-spacing: .015em; color: #2a1e15; }
.co-title-input::placeholder { color: #c3b2a0; font-weight: 500; }
.co-title-input:disabled, .co-plain-textarea:disabled, .co-task-title:disabled, .co-wish-title-input:disabled, .co-wish-note:disabled, .co-wish-price:disabled { opacity: 1; -webkit-text-fill-color: currentColor; }
.co-kind-row { display: flex; flex-wrap: wrap; gap: 7px; padding-top: 1px; }
.co-kind-btn { appearance: none; display: inline-flex; align-items: center; gap: 6px; padding: 7px 12px; border-radius: 10px; border: 1px solid #e2d3c1; background: transparent; color: #6a5747; font-size: 12px; font-weight: 500; letter-spacing: .02em; cursor: pointer; transition: background .18s ease, border-color .18s ease, color .18s ease; }
.co-kind-btn small { font-size: 10.5px; font-weight: 400; color: #927f6e; letter-spacing: .01em; }
.co-kind-btn:hover:not(:disabled) { border-color: #c89d79; color: #7f3a1a; background: #fdf7ef; }
.co-kind-btn.is-active { background: #30271f; border-color: #30271f; color: #fff8ef; box-shadow: 0 5px 12px -8px rgba(47, 40, 34, .55); }
.co-kind-btn.is-active small { color: rgba(255, 248, 239, .65); }
.co-kind-btn:disabled { cursor: default; opacity: .82; }
.co-plain-textarea { display: block; width: 100%; padding: 0; border: 0; outline: 0; background: transparent; resize: none; overflow-y: auto; font-family: var(--sans); font-size: 13.5px; line-height: 1.7; color: #3e3127; min-height: 25px; max-height: 168px; }
.co-plain-textarea::placeholder { color: #ad9c8c; }
.co-rule { height: 1px; margin: 10px 0 6px; background: linear-gradient(90deg, #eadccb, rgba(234, 220, 203, 0)); }

.co-section { margin-top: 8px; }
.co-tasks-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 0 0 5px; padding: 0 2px; }
.co-tasks-title-wrap { display: flex; align-items: baseline; flex-wrap: wrap; gap: 8px; min-width: 0; }
.co-tasks-title { margin: 0; font-family: var(--serif); font-size: 19px; font-weight: 700; letter-spacing: .02em; color: #2e231b; }
.co-count { font-size: 11px; color: #917e6c; letter-spacing: .02em; }
.co-add, .co-wish-add { appearance: none; cursor: pointer; font-family: inherit; }
.co-add { flex: none; display: inline-flex; align-items: center; gap: 4px; padding: 5px 8px; border: 1px solid transparent; border-radius: 8px; background: transparent; color: var(--co-accent-deep); font-size: 11.5px; font-weight: 500; letter-spacing: .02em; white-space: nowrap; transition: background .18s ease, border-color .18s ease; }
.co-add:hover:not(:disabled) { background: #fbf0e5; border-color: #f0d8c3; }
.co-add:disabled, .co-wish-add:disabled { opacity: .4; cursor: default; }
.co-tasks { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.co-task { display: grid; grid-template-columns: 21px minmax(0, 1fr) auto; gap: 10px; align-items: start; margin: 0 -9px; padding: 11px 9px 10px; border-radius: 11px; border-bottom: 1px solid #f2e9dd; transition: background .3s ease; }
.co-task:last-child { border-bottom-color: transparent; }
.co-task:hover { background: #fdf9f3; }
.co-task.is-fresh { background: linear-gradient(90deg, rgba(246, 227, 211, .7), rgba(246, 227, 211, 0) 88%); }
.co-task-index { width: 20px; height: 20px; margin-top: 1px; border-radius: 50%; display: grid; place-items: center; border: 1.5px solid #d6c2ac; color: #93775f; font-family: Georgia, "Times New Roman", serif; font-size: 10.5px; font-weight: 700; line-height: 1; }
.co-task-main { min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.co-task-title { width: 100%; min-width: 0; padding: 0; border: 0; outline: 0; background: transparent; font-family: var(--sans); font-size: 13.5px; font-weight: 500; line-height: 1.5; color: #382b21; }
.co-task-title::placeholder { color: #b7a695; font-weight: 400; }
.co-task-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.co-pill { display: inline-flex; align-items: center; gap: 5px; padding: 2px 7px; border-radius: 8px; border: 1px solid #efe3d4; background: #fbf6ef; font-size: 11px; color: #7a6755; }
.co-task-date, .co-task-priority { border: 0; outline: 0; background: transparent; font-family: inherit; font-size: 11px; color: #735f4e; padding: 0; cursor: pointer; }
.co-task-date { width: 106px; }
.co-task-priority { cursor: pointer; }
.co-icon-btn { width: 27px; height: 27px; display: grid; place-items: center; border: 1px solid transparent; border-radius: 8px; background: transparent; color: #a08d7b; cursor: pointer; opacity: .62; transition: background .18s ease, color .18s ease, opacity .18s ease; flex: none; }
.co-icon-btn:hover:not(:disabled) { background: #f8ebe0; color: #943b19; opacity: 1; }
.co-icon-btn:disabled { opacity: .28; cursor: default; }
.co-empty-small { display: flex; align-items: center; gap: 10px; padding: 11px 14px; border: 1px dashed #e2d3c1; border-radius: 12px; background: rgba(253, 249, 243, .55); color: #8b7968; font-size: 12px; line-height: 1.6; text-align: left; }
.co-empty-small p { margin: 0; }
.co-empty-glyph { width: 28px; height: 28px; flex: none; border-radius: 9px; display: grid; place-items: center; background: #f6eee4; color: #a08369; }

/* 平行人生沙盒 */
.co-route-mode { display: flex; flex-wrap: wrap; gap: 7px; padding-top: 2px; }
.co-routes { display: flex; flex-direction: column; gap: 11px; margin-top: 12px; }
.co-route { padding: 12px 13px 10px; border: 1px solid #e9ddcd; border-radius: 14px; background: #fdfaf5; transition: border-color .2s ease, box-shadow .2s ease, background .2s ease; }
.co-route.is-chosen { border-color: #c98e68; background: linear-gradient(135deg, #fff7ed, #fdfaf5 70%); box-shadow: 0 8px 22px -18px rgba(138, 62, 28, .6); }
.co-route-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.co-route-pick { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 9px; padding: 0; border: 0; background: transparent; text-align: left; cursor: pointer; font-family: inherit; }
.co-route-pick:disabled { cursor: default; }
.co-route-key { flex: none; padding: 3px 8px; border-radius: 8px; background: #f3e4d2; color: #8b5a3c; font-size: 10.5px; font-weight: 600; }
.co-route-name { font-family: var(--serif); font-size: 17px; font-weight: 700; color: #2f241b; letter-spacing: .02em; }
.co-route-pick small { width: 100%; font-size: 11.5px; line-height: 1.55; color: #8c7967; }
.co-route-pick small.co-route-mobile-note { display: none; }
.co-route-check { width: 22px; height: 22px; flex: none; display: grid; place-items: center; border-radius: 50%; background: var(--co-sage); color: #fff; }
.co-route-facts { display: flex; flex-wrap: wrap; gap: 5px 12px; margin-top: 8px; font-size: 11px; line-height: 1.6; color: #735f4e; }
.co-route-facts span { max-width: 100%; }
.co-route-facts strong { font-weight: 600; color: #9a5c33; }
.co-route-tasks-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 9px 0 2px; padding-top: 8px; border-top: 1px dashed #ecdfd0; font-size: 11px; font-weight: 500; color: #8b7867; }
.co-route-task-add { border: 0; background: transparent; color: var(--co-accent-deep); font-family: inherit; font-size: 11px; cursor: pointer; padding: 2px 4px; border-radius: 6px; }
.co-route-task-add:hover:not(:disabled) { background: #fbf0e5; }
.co-route-task-add:disabled { opacity: .4; cursor: default; }
.co-route-tasks { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.co-route-task { display: grid; grid-template-columns: 22px minmax(0, 1fr) auto; align-items: start; gap: 8px; padding: 7px 2px; }
.co-route-task + .co-route-task { border-top: 1px solid #f4ece1; }
.co-route-task-index { width: 19px; height: 19px; margin-top: 2px; border-radius: 50%; border: 1.5px solid #dcc9b4; display: grid; place-items: center; color: #93775f; font-family: Georgia, "Times New Roman", serif; font-size: 10px; font-weight: 700; }
.co-route-task-body { min-width: 0; display: flex; flex-direction: column; gap: 5px; }
.co-route-task-title { width: 100%; padding: 0; border: 0; outline: 0; background: transparent; font-family: var(--sans); font-size: 12.5px; font-weight: 500; line-height: 1.5; color: #382b21; }
.co-route-task-title::placeholder { color: #b7a695; font-weight: 400; }
.co-mix-toggle { width: 20px; height: 20px; margin-top: 2px; border: 1px solid #dcc9b4; border-radius: 6px; background: #fffdf9; color: #9a7b61; font-size: 12px; line-height: 1; cursor: pointer; }
.co-mix-toggle.is-on { background: var(--co-sage); border-color: var(--co-sage); color: #fff; }
.co-mix-toggle:disabled { opacity: .4; cursor: default; }
.co-mix-section { margin-top: 14px; padding-top: 10px; border-top: 1px solid #eadccb; }

.co-saved { display: flex; align-items: flex-start; gap: 11px; margin-bottom: 15px; padding: 11px 13px; border: 1px solid #d3e4d6; border-radius: 14px; background: linear-gradient(135deg, #edf5ee, #f6fbf7); animation: co-fade-up .3s ease both; }
.co-saved-icon { width: 26px; height: 26px; flex: none; display: grid; place-items: center; border-radius: 50%; background: var(--co-sage); color: #fff; margin-top: 1px; }
.co-saved-copy { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.co-saved-copy strong { font-size: 13px; font-weight: 600; color: #2f5541; letter-spacing: .01em; overflow-wrap: anywhere; }
.co-saved-copy span { font-size: 11.5px; line-height: 1.65; color: #567160; }

/* 心愿清单 */
.co-wish-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; margin-bottom: 14px; padding: 0 2px; }
.co-wish-title { margin: 0; font-family: var(--serif); font-size: 26px; font-weight: 700; letter-spacing: .03em; color: #2b2017; line-height: 1.3; }
.co-wish-sub { margin: 3px 0 0; font-size: 11.5px; color: #8b7868; letter-spacing: .02em; }
.co-wish-count { flex: none; font-family: Georgia, "Times New Roman", serif; font-size: 12px; color: #8d6a4f; letter-spacing: .04em; padding-bottom: 4px; white-space: nowrap; }
.co-wish-list { display: flex; flex-direction: column; gap: 11px; }
.co-wish-card { display: grid; grid-template-columns: 42px minmax(0, 1fr); gap: 12px; padding: 13px 14px 11px; border: 1px solid #eee1d1; border-radius: 16px; background: #fdfaf5; transition: border-color .2s ease, box-shadow .2s ease, background .3s ease; }
.co-wish-card.is-fresh { animation: co-fade-up .3s cubic-bezier(.2, .7, .3, 1) both; background: linear-gradient(135deg, #fff7ec, #fdfaf5 82%); border-color: #e9cfb3; }
.co-wish-card:hover { border-color: #e2cfb8; box-shadow: 0 9px 22px -18px rgba(95, 60, 30, .4); }
.co-wish-card:focus-within { border-color: #d6b493; box-shadow: 0 0 0 3px rgba(169, 79, 37, .06); }
.co-wish-seal { width: 42px; height: 42px; flex: none; display: grid; place-items: center; border-radius: 12px; border: 1px solid transparent; font-family: var(--serif); font-size: 17px; font-weight: 700; line-height: 1; }
.co-wish-seal.cat-travel { background: #e6f0ee; color: #2f6e68; border-color: #cfe3df; }
.co-wish-seal.cat-object { background: #f6e8da; color: #8a552a; border-color: #ecd4bd; }
.co-wish-seal.cat-experience { background: #f7e6e6; color: #99444c; border-color: #eed2d3; }
.co-wish-seal.cat-growth { background: #eaf0e3; color: #4d6b3a; border-color: #d9e4ce; }
.co-wish-seal.cat-life { background: #f7efd9; color: #8a6a26; border-color: #ecdfc0; }
.co-wish-seal.cat-wish { background: #f0ebe5; color: #7a6a5c; border-color: #e4dace; }
.co-wish-body { min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.co-wish-top { display: flex; align-items: flex-start; gap: 8px; flex-wrap: wrap; }
.co-wish-title-input { flex: 1 1 150px; min-width: 0; padding: 0; border: 0; outline: 0; background: transparent; font-family: var(--serif); font-size: 18.5px; font-weight: 700; line-height: 1.45; letter-spacing: .01em; color: #30241b; }
.co-wish-title-input::placeholder { color: #c1b09e; font-weight: 500; }
.co-wish-price { flex: 0 1 168px; min-width: 0; margin-top: 3px; padding: 3px 8px; border-radius: 9px; border: 1px solid #f0dcc8; background: #fbf1e6; color: #7d4b26; font-family: inherit; font-size: 11.5px; line-height: 1.5; outline: 0; }
.co-wish-price::placeholder { color: #b99a80; }
.co-wish-price:focus { border-color: #d9a982; }
.co-wish-note { display: block; width: 100%; min-height: 22px; padding: 0; border: 0; outline: 0; background: transparent; resize: vertical; font-family: var(--sans); font-size: 12.5px; line-height: 1.7; color: #655344; }
.co-wish-note::placeholder { color: #ad9c8c; }
.co-wish-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 1px; }
.co-wish-cat { display: inline-flex; align-items: center; gap: 6px; font-size: 11px; color: #8b7868; }
.co-wish-cat select { appearance: none; padding: 3px 9px; border: 1px solid #e8dac9; border-radius: 7px; background: #fbf7f0; color: #6d5b4b; font-family: inherit; font-size: 11px; cursor: pointer; outline: none; }
.co-wish-cat select:focus-visible { border-color: var(--co-accent); }
.co-wish-foot .co-icon-btn { width: 25px; height: 25px; }
.co-wish-lock { display: inline-flex; align-items: center; gap: 4px; margin: 9px 2px 0; font-size: 10.5px; font-weight: 500; letter-spacing: .02em; }
.co-wish-empty { padding: 32px 22px 28px; border: 1px dashed #e0d0bd; border-radius: 16px; text-align: center; background: radial-gradient(420px 180px at 50% 0%, rgba(246, 227, 211, .5), rgba(246, 227, 211, 0) 72%), rgba(253, 249, 242, .48); }
.co-wish-empty-art { width: 46px; height: 46px; margin: 0 auto 11px; display: grid; place-items: center; border-radius: 15px; background: #f6eadc; border: 1px solid #ecd8c2; color: #a7613c; transform: rotate(-3deg); }
.co-wish-empty strong { display: block; font-family: var(--serif); font-size: 17px; font-weight: 600; color: #403228; letter-spacing: .02em; line-height: 1.6; }
.co-wish-empty p { margin: 5px 0 0; font-size: 11.5px; line-height: 1.75; color: #8e7c6b; }
.co-wish-add { width: 100%; height: 40px; margin-top: 11px; display: flex; align-items: center; justify-content: center; gap: 6px; border: 1px dashed #d9c4ad; border-radius: 13px; background: rgba(253, 249, 243, .55); color: #8b5a36; font-size: 12px; font-weight: 500; letter-spacing: .02em; transition: background .18s ease, border-color .18s ease, color .18s ease; }
.co-wish-add:hover:not(:disabled) { background: #fbf1e5; border-color: #c99d7a; color: #7e3a1a; }

/* 私密区状态条 */
.co-vault { flex: none; padding: 9px 24px; border-top: 1px solid #f0e5d7; background: #fdf8f1; font-size: 11.5px; color: #7c6857; line-height: 1.6; }
.co-vault-line { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.co-vault-line.err, .co-vault-err { color: #9a3a26; }
.co-vault-line.ok { color: var(--co-sage-deep); }
.co-link-btn { border: 0; background: transparent; padding: 0; color: var(--co-accent-deep); font-size: 11.5px; text-decoration: underline; cursor: pointer; }
.co-vault-form { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.co-vault-form label { display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }
.co-vault-form input { flex: 1 1 130px; min-width: 0; height: 30px; padding: 3px 9px; border-radius: 8px; border: 1px solid #e0d0bc; background: #fffdf9; color: var(--co-ink); font: inherit; font-size: 12px; }
.co-vault-form .co-secondary { height: 30px; padding: 0 12px; }
.co-vault-setup { display: grid; gap: 6px; }
.co-vault-setup-title { display: flex; align-items: center; gap: 5px; margin: 0; color: #6e4b2e; font-size: 12px; font-weight: 600; line-height: 1.55; }
.co-vault-setup-row { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 8px; }
.co-vault-setup-row label { flex: none; color: #7c6857; font-size: 11px; white-space: nowrap; }
.co-vault-setup-row input { flex: 1 1 120px; min-width: 0; height: 30px; padding: 3px 9px; border-radius: 8px; border: 1px solid #e0d0bc; background: #fffdf9; color: var(--co-ink); font: inherit; font-size: 12px; }
.co-vault-setup-row input:focus-visible { outline: 2px solid var(--co-accent); outline-offset: 1px; }
.co-vault-setup-row .co-secondary { height: 30px; padding: 0 12px; }
.co-vault-setup-note { margin: 0; color: #917e6d; font-size: 10.5px; line-height: 1.6; }

/* 确认栏 */
.co-confirm { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 11px 24px 12px 26px; border-top: 1px solid #f0e5d7; background: linear-gradient(180deg, #fffdf9, #fcf8f1); }
.co-confirm-error { display: none; }
.co-confirm-copy { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.co-confirm-copy strong { font-size: 12.5px; font-weight: 600; color: #392c22; letter-spacing: .02em; line-height: 1.45; }
.co-confirm-copy span { font-size: 11px; color: #857362; line-height: 1.5; letter-spacing: .01em; }
.co-confirm-actions { flex: none; display: flex; align-items: center; gap: 8px; }
.co-primary { appearance: none; display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 38px; padding: 0 16px; border: 0; border-radius: 11px; background: var(--co-accent); color: #fff8ef; font-size: 12.5px; font-weight: 600; letter-spacing: .03em; white-space: nowrap; cursor: pointer; box-shadow: 0 10px 20px -12px rgba(138, 62, 28, .7); transition: background .18s ease, transform .12s ease, box-shadow .18s ease, opacity .18s ease; }
.co-primary:hover:not(:disabled) { background: var(--co-accent-deep); transform: translateY(-1px); }
.co-primary:active:not(:disabled) { transform: translateY(0); }
.co-primary:disabled { background: #ece2d6; color: #a39283; box-shadow: none; cursor: default; }
.co-primary.is-saved:disabled { background: var(--co-sage); color: #fff; }
.co-secondary { appearance: none; height: 34px; padding: 0 13px; border: 1px solid #d9c7b3; border-radius: 10px; background: #fffdf9; color: #5d4938; font-family: inherit; font-size: 11.5px; font-weight: 500; cursor: pointer; white-space: nowrap; transition: background .18s ease, border-color .18s ease; }
.co-secondary:hover:not(:disabled) { background: #fbf5ec; border-color: #c9ad8f; }
.co-secondary:disabled { opacity: .55; cursor: default; }

/* 通知 */
.co-toast { position: fixed; left: 50%; bottom: 34px; z-index: 90; transform: translate(-50%, 0); display: flex; align-items: center; gap: 8px; padding: 10px 16px; border-radius: 12px; background: #2e2720; color: #fff8ef; font-size: 12px; letter-spacing: .02em; box-shadow: 0 16px 40px -16px rgba(0, 0, 0, .5); white-space: nowrap; max-width: calc(100vw - 32px); overflow: hidden; text-overflow: ellipsis; }
.co-toast i { width: 6px; height: 6px; border-radius: 50%; background: #e0a878; flex: none; }
.co-toast-enter-active, .co-toast-leave-active { transition: opacity .22s ease, transform .22s ease; }
.co-toast-enter-from, .co-toast-leave-to { opacity: 0; transform: translate(-50%, 12px); }

@keyframes co-fade-up { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }
@keyframes co-blink { 0%, 80%, 100% { opacity: .26; transform: translateY(0); } 40% { opacity: 1; transform: translateY(-2px); } }
@keyframes co-pulse { 0%, 100% { opacity: .35; } 50% { opacity: 1; } }

/* 滚动条 */
.co-chat::-webkit-scrollbar, .co-paper-scroll::-webkit-scrollbar, .co-composer textarea::-webkit-scrollbar { width: 8px; }
.co-chat::-webkit-scrollbar-thumb, .co-paper-scroll::-webkit-scrollbar-thumb, .co-composer textarea::-webkit-scrollbar-thumb { background: #e0d1bf; border-radius: 8px; border: 2px solid transparent; background-clip: content-box; }

@media (max-width: 1120px) {
  .co-stage { grid-template-columns: minmax(270px, 38%) minmax(0, 1fr); }
  .co-paper { padding-left: 22px; padding-right: 22px; }
  .co-confirm { padding-left: 22px; padding-right: 22px; }
}
@media (max-width: 880px) {
  .co-stage { grid-template-columns: minmax(0, 1fr); height: auto; }
  .co-dialogue { min-height: 440px; max-height: 72vh; border-right: 0; border-bottom: 1px solid #e0cfb9; }
  .co-preview { min-height: 520px; }
  .co-confirm { flex-wrap: wrap; }
  .co-confirm-error { display: block; flex: 1 0 100%; margin: 0; padding: 8px 10px; border: 1px solid #ecc9c0; border-radius: 10px; background: #fdf1ee; color: #8c3524; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
  .co-mobile-next { display: flex; flex: none; align-items: center; justify-content: space-between; gap: 10px; margin: 0 12px 10px; padding: 8px 8px 8px 14px; border: 1px solid #e2c3a6; border-radius: 14px; background: linear-gradient(135deg, #fff5eb, #fdefe2); color: #7a3517; font-family: inherit; text-align: left; cursor: pointer; box-shadow: 0 8px 18px -14px rgba(112, 57, 25, .55); }
  .co-mobile-next > span { min-width: 0; font-size: 11.5px; line-height: 1.45; color: #785642; letter-spacing: .01em; }
  .co-mobile-next > strong { flex: none; display: inline-flex; align-items: center; gap: 4px; padding: 7px 10px; border-radius: 9px; background: var(--co-accent); color: #fff8ef; font-size: 12px; font-weight: 600; letter-spacing: .02em; white-space: nowrap; }
  .co-mobile-next:hover > strong { background: var(--co-accent-deep); }
  .co-mobile-next:active > strong { transform: translateY(1px); }
  .co-mobile-next:focus-visible { outline: 2px solid var(--co-accent); outline-offset: 2px; }
  .co-route-pick small.co-route-mobile-note { display: block; margin-top: 2px; color: var(--co-accent-deep); font-size: 10.5px; font-weight: 600; letter-spacing: .01em; }
  .co-routes.is-single .co-route:not(.is-chosen) .co-route-tasks-head,
  .co-routes.is-single .co-route:not(.is-chosen) .co-route-tasks { display: none; }
}
@media (max-width: 520px) {
  .co-dialogue { min-height: 416px; }
  .co-pane-head { padding-left: 16px; padding-right: 16px; }
  .co-chat { padding: 6px 16px 8px; }
  .co-chips { padding: 6px 16px; gap: 5px; }
  .co-chip { padding-top: 6px; padding-bottom: 6px; }
  .co-composer { margin-left: 12px; margin-right: 12px; }
  .co-composer-hint { padding-left: 16px; padding-right: 16px; }
  .co-paper { padding: 18px 16px 22px; }
  .co-confirm { flex-wrap: wrap; padding: 11px 16px 12px; }
  .co-wish-top { flex-direction: column; }
  .co-wish-price { flex: 1 1 auto; width: 100%; }
  .co-title-input { font-size: 24px; }
  .co-vault { padding-left: 16px; padding-right: 16px; }
  .co-vault-early { margin-left: 12px; margin-right: 12px; }
}
@media (prefers-reduced-motion: reduce) {
  .co-create *, .co-create *::before, .co-create *::after { animation-duration: .001ms !important; animation-iteration-count: 1 !important; transition-duration: .001ms !important; scroll-behavior: auto !important; }
}
</style>
