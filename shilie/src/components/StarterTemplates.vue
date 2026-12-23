<script setup lang="ts">
import { ArrowRight, Sparkles } from "lucide-vue-next";
import { RouterLink } from "vue-router";

type Starter = { template: "plan" | "parallel" | "wishes"; badge: string; title: string; summary: string; prompt: string };

const props = withDefaults(defineProps<{ mode?: "workspace" | "community" }>(), { mode: "workspace" });

const starters: Starter[] = [
  {
    template: "plan",
    badge: "人生规划 · 转行",
    title: "从测试转做 AI 应用开发",
    summary: "把“想转行”拆成可验证的小实验，先确认方向适不适合自己，再决定投入。",
    prompt: "我想在 3 个月内从测试转向 AI 应用开发，目前有 Python 基础，每周能投入 8 小时，请帮我拆成可执行的步骤。",
  },
  {
    template: "plan",
    badge: "人生规划 · 习惯",
    title: "三个月养成跑步习惯",
    summary: "从几乎不运动起步，把每周三次、每次 30 分钟落到具体安排。",
    prompt: "我想在三个月内养成每周跑步三次的习惯。现在几乎不运动，每次最多 30 分钟，周一、三、六晚上可以跑。请直接帮我拆成能执行的小步骤。",
  },
  {
    template: "plan",
    badge: "人生规划 · 面试",
    title: "两周准备一场面试",
    summary: "把项目复盘、薄弱点练习和模拟问答排进每天一小时。",
    prompt: "我两周后有一场 AI 应用工程师面试，每天能拿出 1 小时，请帮我安排项目复盘、薄弱点练习和模拟问答。",
  },
  {
    template: "parallel",
    badge: "平行人生 · 方向",
    title: "稳住现职，还是全力转型？",
    summary: "同时看到稳健、激进、折中三条路线，再选一条或按步骤混搭。",
    prompt: "今年想转型做 AI 应用开发，但不确定该稳住现职、先做副项目还是全力尝试，请给我三种不同取舍的路线。",
  },
  {
    template: "plan",
    badge: "人生规划 · 项目",
    title: "一个月收尾拖延的个人项目",
    summary: "把范围收敛到一个能演示、能交付的版本，不再继续加功能。",
    prompt: "我手上有一个拖了很久的个人项目，想在一个月内做出可演示的版本，每周能投入 6 小时，请帮我把目标收敛成几步。",
  },
  {
    template: "wishes",
    badge: "心愿清单 · 生活",
    title: "今年学会三道拿手家常菜",
    summary: "把预算、练习时间和想学的内容记成一份以后能回看的心愿清单。",
    prompt: "我想今年学会做三道拿手的家常菜，预算大约 500 元，周末有时间练习，请帮我记下这个心愿。",
  },
];

function communityHref(item: Starter) {
  return "/static/vue/index.html#/module/cocreate?template=" + item.template + "&prompt=" + encodeURIComponent(item.prompt);
}
</script>

<template>
  <section class="starter-templates" :class="{ 'is-community': props.mode === 'community' }" aria-labelledby="starter-title">
    <header class="starter-head">
      <div>
        <p class="starter-kicker"><Sparkles :size="14" aria-hidden="true" /> 不知道从哪开始？</p>
        <h2 id="starter-title">先用一个官方示例，聊出你的第一份计划</h2>
      </div>
      <p class="starter-note">只把问题填入输入框，不会自动发送或保存；发送前可以改成你自己的情况。</p>
    </header>
    <div class="starter-grid">
      <component
        :is="props.mode === 'community' ? 'a' : RouterLink"
        v-for="item in starters"
        :key="item.title"
        class="starter-card"
        v-bind="props.mode === 'community' ? { href: communityHref(item) } : { to: { path: '/module/cocreate', query: { template: item.template, prompt: item.prompt } } }"
      >
        <span class="starter-badge">{{ item.badge }}</span>
        <h3>{{ item.title }}</h3>
        <p class="starter-summary">{{ item.summary }}</p>
        <p class="starter-prompt">“{{ item.prompt }}”</p>
        <span v-if="item.template === 'wishes'" class="starter-caveat">保存前需先设置私密口令</span>
        <span class="starter-cta">套用这个示例 <ArrowRight :size="15" aria-hidden="true" /></span>
      </component>
    </div>
  </section>
</template>

<style scoped>
.starter-templates {
  --st-ink: var(--ink, #2e2622);
  --st-muted: var(--muted, #746558);
  --st-accent: var(--accent-ink, #873b18);
  --st-line: var(--stroke, rgba(109, 76, 56, .2));
  --st-surface: var(--solid, #fffdf9);
  --st-soft: color-mix(in srgb, var(--st-surface) 62%, #f7e8db);
  color: var(--st-ink);
}
:global(html[data-theme="dark"]) .starter-templates {
  --st-ink: #f1e4ea;
  --st-muted: #d0b9c6;
  --st-accent: #ffc6a1;
  --st-line: #695363;
  --st-surface: #372733;
  --st-soft: #463440;
}
.starter-templates { padding: clamp(17px, 2.7vw, 26px); border: 1px solid var(--st-line); border-radius: 20px; background: color-mix(in srgb, var(--st-surface) 82%, transparent); box-shadow: 0 12px 32px -24px rgba(88, 56, 28, .4); }
.starter-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px 26px; flex-wrap: wrap; margin-bottom: 16px; }
.starter-kicker { display: inline-flex; align-items: center; gap: 6px; margin: 0 0 5px; font-size: 12px; font-weight: 700; letter-spacing: .08em; color: var(--st-accent); }
.starter-head h2 { margin: 0; font: 700 clamp(21px, 2.2vw, 28px)/1.35 var(--serif); letter-spacing: -.01em; }
.starter-note { max-width: 340px; margin: 0; font-size: 12px; line-height: 1.7; color: var(--st-muted); }
.starter-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 11px; }
.starter-card { display: flex; flex-direction: column; align-items: flex-start; min-width: 0; padding: 15px 16px 14px; border: 1px solid var(--st-line); border-radius: 14px; background: var(--st-soft); color: var(--st-ink); text-decoration: none; transition: transform .16s ease, border-color .16s ease, box-shadow .16s ease, background .16s ease; }
.starter-card:hover { transform: translateY(-2px); border-color: color-mix(in srgb, var(--st-accent) 55%, var(--st-line)); background: var(--st-surface); box-shadow: 0 12px 24px -20px rgba(88, 56, 28, .55); }
.starter-badge { display: inline-flex; padding: 3px 8px; border: 1px solid color-mix(in srgb, var(--st-accent) 30%, var(--st-line)); border-radius: 999px; font-size: 11px; font-weight: 600; line-height: 1.4; color: var(--st-accent); background: color-mix(in srgb, var(--st-surface) 72%, transparent); }
.starter-card h3 { margin: 9px 0 0; font: 700 19px/1.38 var(--serif); letter-spacing: 0; color: var(--st-ink); }
.starter-summary { flex: 1; margin: 6px 0 0; font-size: 13px; line-height: 1.68; color: var(--st-muted); }
.starter-prompt { display: -webkit-box; margin: 10px 0 0; overflow: hidden; -webkit-line-clamp: 2; -webkit-box-orient: vertical; font-size: 12px; line-height: 1.65; color: var(--st-muted); opacity: .88; }
.starter-caveat { display: inline-flex; align-self: flex-start; margin-top: 8px; padding: 3px 8px; border-radius: 999px; background: color-mix(in srgb, var(--st-accent) 9%, transparent); font-size: 10.5px; font-weight: 600; line-height: 1.5; color: var(--st-accent); }
.starter-cta { display: inline-flex; align-items: center; gap: 5px; margin-top: 11px; font-size: 13px; font-weight: 600; color: var(--st-accent); }
.starter-cta svg { transition: transform .16s ease; }
.starter-card:hover .starter-cta svg { transform: translateX(3px); }
.starter-templates.is-community { margin: 0 0 30px; padding: 20px; border-radius: 14px; }
.starter-templates.is-community .starter-card h3 { font-size: 19px; }
@media (max-width: 980px) {
  .starter-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 600px) {
  .starter-grid { grid-template-columns: minmax(0, 1fr); }
  .starter-head h2 { font-size: 21px; }
  .starter-templates.is-community { padding: 15px; }
}
@media (prefers-reduced-motion: reduce) {
  .starter-card, .starter-cta svg { transition: none; }
}
</style>
