<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ArrowUpRight, MessagesSquare, Search, X } from "lucide-vue-next";
import { CATEGORIES } from "@/views/category/categories.config";

import {tools, slugs} from "@/explore"
const dialog = ref<HTMLDialogElement>();
const input = ref<HTMLInputElement>();
const query = ref("");
const active = ref(0);
const router = useRouter();
let returnFocus: HTMLElement | undefined;
const aliases: Record<string, string> = {
  knowledge: "笔记 摘录 错题 导入 markdown 搜索",
  bookmarks: "收藏 书签 网页 链接 网址",
  documents: "文档 检索 搜索 向量 rag 技术资料 问答 评测",
  learning: "复习 卡片 记忆 到期 遗忘 间隔重复",
  cocreate: "ai 共创 对话 规划 心愿 愿望 平行人生 拆分目标",
  planning: "人生规划 目标 计划 任务 进度 主线 支线",
  stages: "阶段 记录 快照 回滚",
  lessons: "谨记 教训 踩坑 反思",
  "self-traits": "特质 性格 优势 待改进 自我观察",
  private: "私密 加密 日记 愿望 口令",
  "agent-studio": "助手 agent 智能体 工作流 流程 运行 调试",
  "task-queue": "任务队列 异步 排队 后台 队列",
  runs: "运行记录 审批 审计 产物 记录",
  collaboration: "协作 交接 白名单 步骤 审批",
  "agent-memory": "记忆 长期记忆 候选 遗忘",
  "agent-capabilities": "技能 工具 授权 权限 mcp 插件",
  notifications: "通知 摘要 提醒 消息 待办",
  connections: "模型 连接 api 地址 密钥 测试连接 服务商 接口 诊断",
  diagnostics: "诊断 状态 请求台账 延迟 错误 健康检查",
  backup: "备份 导出 导入 恢复 json markdown 下载",
  appearance: "界面 外观 主题 深色 暗色 浅色 明亮 动效 动画 壁纸 字体 显示",
  "job-flow": "求职 流水线 公司 岗位 投递 面试 offer",
  "job-tables": "单表 表格 管理 资料",
};
const destinations = CATEGORIES.flatMap((category) => [
  { key: "cat-" + category.id, name: category.name, context: "分类", keywords: "", to: "/category/" + category.id },
  ...category.modules.map((module) => ({ key: module.id, name: module.name, context: category.name,
    keywords: aliases[module.id] || "", to: "/module/" + module.id })),
]);
tools.forEach((name,i)=>destinations.push({name,key:slugs[i],context:"成员探索空间",keywords:"模拟 推演 实验室",to:"/explore/"+slugs[i]}))
destinations.push({ key: "community", name: "技巧交流区", context: "社区", keywords: "社区 论坛 帖子 技巧 求助 问答", to: location.origin + "/static/vue/community.html" });
const results = computed(() => {
  const q = query.value.trim().toLowerCase();
  return destinations.filter((entry) => [entry.name, entry.context, entry.key, entry.keywords].some((value) => value.toLowerCase().includes(q))).slice(0, 10);
});
function show() {
  if (!dialog.value || dialog.value.open) return;
  returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : undefined;
  query.value = ""; active.value = 0;
  dialog.value.showModal();
  nextTick(() => input.value?.focus());
}
function open(to?: string) {
  if (!to) return;
  dialog.value?.close();
  if (/^https?:\/\//.test(to)) { window.location.assign(to); return; }
  void router.push(to);
}
function keyboard(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    if (dialog.value?.open) dialog.value.close();
    else show();
  }
}
function move(by: number) {
  const count = results.value.length;
  if (count) {
    active.value = (active.value + by + count) % count;
    nextTick(() => document.getElementById("command-result-" + active.value)?.scrollIntoView({ block: "nearest" }));
  }
}
onMounted(() => addEventListener("keydown", keyboard));
onUnmounted(() => removeEventListener("keydown", keyboard));
defineExpose({ show });
</script>

<template>
  <dialog ref="dialog" class="palette" aria-label="快速打开模块" @close="returnFocus?.focus()">
    <div class="palette-input">
      <Search :size="20" aria-hidden="true" />
      <input ref="input" v-model="query" aria-label="搜索模块" placeholder="搜索分类或模块…" @input="active = 0"
        @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)" @keydown.enter.prevent="open(results[active]?.to)" />
      <button class="icon-button" type="button" aria-label="关闭快速打开" @click="dialog?.close()"><X :size="18" /></button>
    </div>
    <ul v-if="results.length" class="palette-results">
      <li v-for="(result, index) in results" :key="result.key">
        <button :id="'command-result-' + index" type="button" :class="{ 'result-active': index === active }"
          @pointerenter="active = index" @click="open(result.to)">
          <span><strong>{{ result.name }}</strong><small>{{ result.context }}</small></span><ArrowUpRight :size="17" aria-hidden="true" />
        </button>
      </li>
    </ul>
    <p v-else class="palette-empty" role="status">没有匹配的模块。</p>
    <p class="palette-hint"><kbd>↑</kbd> <kbd>↓</kbd> 选择　<kbd>Enter</kbd> 打开　<kbd>Esc</kbd> 关闭</p>
  </dialog>
</template>
