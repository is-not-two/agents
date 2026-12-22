<script setup lang="ts">
import { nextTick, ref } from "vue";
import { ArrowDown, Sparkles } from "lucide-vue-next";
import CategoryCard from "@/components/CategoryCard.vue";
import StatCard from "@/components/StatCard.vue";
import PromptDraft from "@/components/PromptDraft.vue";
import StarterTemplates from "@/components/StarterTemplates.vue";
import TodaySummary from "./TodaySummary.vue";
import { CATEGORIES } from "@/views/category/categories.config";

// 统计含子功能的总数；只数顶层模块会把 31 项功能显示成 13 个模块。
const moduleCount = CATEGORIES.reduce((sum, category) => sum + category.modules.length, 0);
const tools = ref<HTMLDetailsElement | null>(null);
function showCategories() {
  if (tools.value) tools.value.open = true;
  void nextTick(() => document.getElementById("home-categories")?.scrollIntoView({ block: "start" }));
}
</script>

<template>
  <div class="home-page page-frame">
    <section class="home-hero" aria-labelledby="hero-title">
      <div class="hero-copy">
        <p class="hero-kicker"><span></span> 时列 · 个人工作区</p>
        <h1 id="hero-title"><span>把每一步，</span><span>留在这里。</span></h1>
        <p class="hero-description">把转行、求职或一个拖了很久的想法，聊成今天就能开始的小步骤。<br class="desktop-break" />先从下面的示例开始，也可以直接告诉 AI 你的事。</p>
        <div class="hero-actions">
          <RouterLink class="primary" to="/module/cocreate"><Sparkles :size="16" aria-hidden="true" />开始 AI 共创</RouterLink>
          <button type="button" class="secondary" @click="showCategories">浏览全部工具 <ArrowDown :size="16" aria-hidden="true" /></button>
        </div>
      </div>
      <div class="hero-plate" aria-label="工作区规模">
        <div class="plate-top"><span></span> 工作区概览</div>
        <div class="plate-stats"><StatCard :value="CATEGORIES.length" label="分类" /><StatCard :value="moduleCount" label="项功能" /></div>
      </div>
    </section>
    <div class="home-starters"><StarterTemplates /></div>
    <div class="home-today"><TodaySummary /></div>
    <details ref="tools" class="home-tools">
      <summary>
        <span><strong>全部工具</strong><small>按分类浏览 5 类 · {{ moduleCount }} 项功能</small></span>
        <ArrowDown :size="18" aria-hidden="true" />
      </summary>
      <section id="home-categories" class="home-categories" aria-labelledby="home-categories-title">
        <div class="section-line"><h2 id="home-categories-title">从这里进入</h2><span>按你现在要做的事选择</span></div>
        <nav class="category-grid" aria-label="五个工作区分类">
          <CategoryCard v-for="(category, index) in CATEGORIES" :key="category.id" :category="category" :index="index" />
        </nav>
      </section>
    </details>
    <PromptDraft />
  </div>
</template>

<style scoped>
.hero-actions { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.hero-actions .primary { text-decoration: none; }
.home-starters { margin-top: 18px; }
.home-today { margin-top: 18px; }
.home-tools { margin-top: 18px; border: 1px solid var(--edge); border-radius: 16px; background: color-mix(in srgb, var(--solid) 58%, transparent); }
.home-tools > summary { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 15px 20px; cursor: pointer; list-style: none; }
.home-tools > summary::-webkit-details-marker { display: none; }
.home-tools > summary > span { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.home-tools > summary strong { font: 700 19px/1.4 var(--serif); }
.home-tools > summary small { font-size: 13px; color: var(--muted); }
.home-tools > summary svg { flex: none; color: var(--muted); transition: transform .16s ease; }
.home-tools[open] > summary svg { transform: rotate(180deg); }
.home-tools[open] > summary { border-bottom: 1px solid var(--stroke); }
.home-tools .home-categories { margin: 0; padding: 18px 20px 22px; }
.home-tools :deep(.category-card) { animation: none; }
@media (max-width: 760px) {
  .home-starters { margin-top: 14px; }
  .home-tools > summary { padding: 13px 15px; }
  .home-tools .home-categories { padding: 15px; }
}
</style>
