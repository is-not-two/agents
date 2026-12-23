<script setup lang="ts">
import { computed, provide, ref } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";
import { Heart, House, LogOut, Map, Sparkles } from "lucide-vue-next";
import { useAuth } from "@/stores/auth";

const route = useRoute();
const router = useRouter();
const auth = useAuth();
const error = ref("");
// 专注版只保留核心闭环：让复用的共创页隐藏进阶的「探索工具」入口。
provide("focusEdition", true);

const nav = [
  { to: "/", label: "今日", icon: House },
  { to: "/module/cocreate", label: "AI 共创", icon: Sparkles },
  { to: "/module/planning", label: "人生规划", icon: Map },
  { to: "/module/private", label: "私密区", icon: Heart },
];

function isActive(to: string) {
  if (to === "/") return route.path === "/";
  return route.path === to || route.path.startsWith(to + "/");
}

const page = computed(() => ({
  title: typeof route.meta.title === "string" ? route.meta.title : "",
  subtitle: typeof route.meta.subtitle === "string" ? route.meta.subtitle : "",
}));

async function logout() {
  error.value = "";
  try {
    await auth.logout();
    await router.replace("/login");
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "退出失败，请重试";
  }
}

function skipToContent() {
  document.getElementById("focus-main")?.focus();
}
</script>

<template>
  <div class="focus-app">
    <a class="skip-link" href="#focus-main" @click.prevent="skipToContent">跳到主要内容</a>
    <header class="focus-header">
      <div class="focus-header-inner">
        <RouterLink to="/" class="focus-brand" aria-label="时列 专注版 首页">
          <span class="focus-mark" aria-hidden="true">时</span>
          <span class="focus-brand-text"><strong>时列</strong><small>专注版</small></span>
        </RouterLink>
        <nav class="focus-nav" aria-label="专注版主导航">
          <RouterLink
            v-for="item in nav"
            :key="item.to"
            :to="item.to"
            class="focus-nav-link"
            :class="{ 'is-active': isActive(item.to) }"
            :aria-current="isActive(item.to) ? 'page' : undefined"
          >
            <component :is="item.icon" :size="16" aria-hidden="true" /><span>{{ item.label }}</span>
          </RouterLink>
        </nav>
        <button class="focus-logout" type="button" aria-label="退出登录" @click="logout">
          <LogOut :size="16" aria-hidden="true" /><span>退出</span>
        </button>
      </div>
      <p v-if="error" class="focus-shell-error" role="alert">{{ error }}</p>
    </header>
    <main id="focus-main" class="focus-main" tabindex="-1">
      <header v-if="page.title" class="focus-page-head">
        <h1>{{ page.title }}</h1>
        <p v-if="page.subtitle">{{ page.subtitle }}</p>
      </header>
      <RouterView />
    </main>
    <footer class="focus-footer">时列 · 专注版 —— 先想清楚，再把下一步做完。</footer>
  </div>
</template>

<style scoped>
.focus-header {
  position: sticky; top: 0; z-index: 20;
  background: rgba(250, 245, 237, .88);
  backdrop-filter: blur(16px);
  border-bottom: 1px solid rgba(191, 165, 137, .28);
}
.focus-header-inner {
  width: min(100% - 40px, var(--focus-max));
  margin: 0 auto; min-height: 68px;
  display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 18px;
}
.focus-brand { display: inline-flex; align-items: center; gap: 10px; color: var(--focus-ink); text-decoration: none; }
.focus-mark {
  width: 36px; height: 36px; border-radius: 11px; display: grid; place-items: center;
  background: var(--focus-deep); color: #f7e8d4; font-family: var(--focus-serif); font-size: 20px; font-weight: 700;
}
.focus-brand-text { display: flex; align-items: baseline; gap: 7px; white-space: nowrap; }
.focus-brand-text strong { font: 700 19px/1 var(--focus-serif); letter-spacing: .1em; }
.focus-brand-text small {
  font-size: 11px; letter-spacing: .12em; color: var(--focus-muted);
  border: 1px solid var(--focus-line); padding: 2px 6px; border-radius: 999px;
}
.focus-nav { display: flex; align-items: center; justify-content: center; gap: 4px; min-width: 0; }
.focus-nav-link {
  display: inline-flex; align-items: center; gap: 7px; min-height: 40px; padding: 0 14px;
  border-radius: 999px; color: var(--focus-muted); font-size: 14px; font-weight: 600;
  text-decoration: none; white-space: nowrap; transition: background .15s, color .15s;
}
.focus-nav-link:hover { color: var(--focus-ink); background: rgba(44, 36, 32, .055); }
.focus-nav-link.is-active { color: #fdf8f0; background: var(--focus-deep); }
.focus-nav-link:focus-visible, .focus-brand:focus-visible, .focus-logout:focus-visible { outline: 2px solid var(--focus-accent); outline-offset: 3px; }
.focus-logout {
  justify-self: end; display: inline-flex; align-items: center; gap: 6px; min-height: 38px; padding: 0 12px;
  border-radius: 10px; border: 1px solid var(--focus-line); background: rgba(255, 253, 248, .6);
  color: var(--focus-muted); font-size: 13px; font-weight: 600; cursor: pointer;
}
.focus-logout:hover { color: var(--focus-ink); background: var(--focus-surface); }
.focus-shell-error { margin: 0; padding: 6px 20px 10px; color: #943643; font-size: 13px; text-align: center; }
.focus-main {
  width: min(100% - 40px, var(--focus-max)); margin: 0 auto; padding: 30px 0 40px; outline: none;
}
.focus-page-head { margin: 2px 0 20px; }
.focus-page-head h1 { font: 700 clamp(26px, 4vw, 38px)/1.25 var(--focus-serif); letter-spacing: -.02em; color: var(--focus-ink); }
.focus-page-head p { margin-top: 6px; color: var(--focus-muted); font-size: 14px; line-height: 1.7; }
.focus-footer {
  width: min(100% - 40px, var(--focus-max)); margin: 0 auto; padding: 0 0 30px;
  color: var(--focus-muted); font-size: 12px; text-align: center; line-height: 1.7;
}
@media (max-width: 860px) {
  .focus-header-inner { grid-template-columns: 1fr auto; gap: 4px 12px; padding: 10px 0 8px; }
  .focus-brand { grid-column: 1; grid-row: 1; }
  .focus-logout { grid-column: 2; grid-row: 1; }
  .focus-nav {
    grid-column: 1 / -1; grid-row: 2; justify-content: flex-start;
    overflow-x: auto; padding-bottom: 2px; scrollbar-width: none;
  }
  .focus-nav::-webkit-scrollbar { display: none; }
  .focus-nav-link { padding: 0 12px; min-height: 38px; font-size: 13.5px; }
  .focus-main { padding-top: 22px; }
}
@media (max-width: 420px) {
  .focus-header-inner, .focus-main, .focus-footer { width: min(100% - 28px, var(--focus-max)); }
  .focus-brand-text small { display: none; }
  .focus-logout { width: 40px; padding: 0; justify-content: center; }
  .focus-logout span { display: none; }
}
</style>
