<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ArrowRight, Eye, EyeOff } from "lucide-vue-next";
import { useAuth } from "@/stores/auth";

const auth = useAuth();
const route = useRoute();
const router = useRouter();
const code = ref("");
const showPassword = ref(false);
const busy = ref(false);
const error = ref("");
const next = computed(() => {
  const target = route.query.next;
  return typeof target === "string" && /^\/(?:$|module\/(?:cocreate|planning|private)(?:\?|$))/.test(target)
    ? target : "/";
});

async function login() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await auth.login({ token: code.value.trim() });
    // 同一浏览器换体验账号时，不继承上一位留下的未保存草稿。
    try { localStorage.removeItem("shilie.cocreate.draft.v1"); } catch { /* storage blocked */ }
    await router.replace(next.value);
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "登录失败，请重试";
  } finally {
    code.value = "";
    busy.value = false;
  }
}
</script>

<template>
  <main class="fl-page">
    <section class="fl-wrap" aria-labelledby="fl-title">
      <div class="fl-intro">
        <p class="fl-kicker"><span aria-hidden="true"></span> 时列 · 专注版 · 邀请体验</p>
        <h1>先想清楚，<br /><em>再把下一步做完。</em></h1>
        <p class="fl-lead">一个更安静的入口：把想法聊成计划，把计划拆成今天能做的步骤。每个邀请码对应一个独立的体验空间。</p>
        <ul class="fl-points">
          <li><span>01</span> 说清想做的事，AI 先给一份可以手改的草稿</li>
          <li><span>02</span> 你确认后才会保存，手改过的内容不会被覆盖</li>
          <li><span>03</span> 在人生规划里完成每一步，回到今日继续下一件</li>
        </ul>
      </div>
      <section class="fl-card" aria-describedby="fl-card-note">
        <p class="fl-card-kicker">邀请制体验</p>
        <h2 id="fl-title">输入邀请码</h2>
        <p class="fl-sub">邀请码由管理员单独发放，只用于体验空间，不是站主工作区账号。</p>
        <form class="login-form fl-form" @submit.prevent="login">
          <label>邀请码
            <span class="password-field">
              <input
                v-model="code"
                name="invite_code"
                :type="showPassword ? 'text' : 'password'"
                autocomplete="off"
                autocapitalize="characters"
                spellcheck="false"
                placeholder="例如 ABCD-EFGH-JKLM-NPQR"
                required
                maxlength="64"
              />
              <button type="button" class="icon-button" :aria-label="showPassword ? '隐藏邀请码' : '显示邀请码'" @click="showPassword = !showPassword">
                <EyeOff v-if="showPassword" :size="18" aria-hidden="true" /><Eye v-else :size="18" aria-hidden="true" />
              </button>
            </span>
          </label>
          <p v-if="error || auth.statusError" class="form-error" role="alert">{{ error || auth.statusError }}</p>
          <button class="fl-submit" type="submit" :disabled="busy">
            {{ busy ? "验证中…" : "进入体验空间" }} <ArrowRight :size="17" aria-hidden="true" />
          </button>
        </form>
        <p id="fl-card-note" class="fl-note">体验空间只开放 AI 共创、人生规划与私密记录，数据独立保存，不会读取或改动站主工作区。邀请码请勿转发；试用结束可由管理员撤销。</p>
      </section>
    </section>
  </main>
</template>

<style scoped>
.fl-page {
  min-height: 100vh; display: flex; align-items: center; justify-content: center;
  padding: clamp(18px, 4vw, 40px) 20px; box-sizing: border-box;
}
.fl-wrap {
  width: min(100%, 1000px); display: grid; grid-template-columns: minmax(0, 1.08fr) minmax(0, .92fr);
  align-items: stretch; border-radius: 26px; overflow: hidden;
  border: 1px solid rgba(255, 255, 255, .85); background: rgba(255, 253, 248, .72);
  box-shadow: 0 30px 70px -48px rgba(86, 54, 33, .55);
}
.fl-intro {
  padding: clamp(26px, 4.4vw, 52px);
  background:
    radial-gradient(420px 300px at 100% 0%, rgba(230, 183, 142, .42), transparent 68%),
    linear-gradient(150deg, #fffaf2 0%, #f3e3d1 100%);
  display: flex; flex-direction: column; justify-content: center; min-width: 0;
}
.fl-kicker { display: inline-flex; align-items: center; gap: 8px; margin: 0; color: var(--focus-accent-ink); font-size: 12.5px; font-weight: 700; letter-spacing: .12em; }
.fl-kicker span { width: 7px; height: 7px; border-radius: 50%; background: #c5855a; }
.fl-intro h1 {
  margin: 16px 0 14px; color: var(--focus-ink);
  font: 700 clamp(31px, 4.2vw, 48px)/1.22 var(--focus-serif); letter-spacing: -.035em;
}
.fl-intro h1 em { font-style: normal; color: var(--focus-accent); }
.fl-lead { margin: 0; max-width: 28em; color: var(--focus-muted); font-size: 14.5px; line-height: 1.85; }
.fl-points { list-style: none; margin: 24px 0 0; padding: 0; display: grid; gap: 10px; }
.fl-points li { display: flex; align-items: flex-start; gap: 10px; color: #514137; font-size: 13px; line-height: 1.7; }
.fl-points span {
  flex: none; padding-top: 1px; color: var(--focus-accent-ink); font: 700 11.5px/1.6 var(--focus-serif); letter-spacing: .04em;
}
.fl-card { padding: clamp(24px, 4vw, 44px); display: flex; flex-direction: column; justify-content: center; min-width: 0; background: rgba(255, 253, 248, .86); }
.fl-card-kicker { margin: 0 0 6px; color: var(--focus-muted); font-size: 12px; font-weight: 700; letter-spacing: .12em; }
.fl-card h2 { margin: 0; color: var(--focus-ink); font: 700 clamp(26px, 3vw, 33px)/1.25 var(--focus-serif); }
.fl-sub { margin: 8px 0 0; color: var(--focus-muted); font-size: 13.5px; line-height: 1.7; }
.fl-form { margin-top: 20px; }
.fl-form :deep(input:not([type="checkbox"])) { background: #fffdf9; border-color: #dfcfbc; color: var(--focus-ink); }
.fl-form :deep(.icon-button) { background: #fffdf9; border-color: #dfcfbc; color: var(--focus-ink); min-width: 38px; }
.fl-form :deep(input:focus-visible) { outline: 2px solid var(--focus-accent); outline-offset: 1px; }
.fl-submit {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px; width: 100%; min-height: 46px;
  margin-top: 4px; border: 1px solid var(--focus-deep); border-radius: 11px;
  background: var(--focus-deep); color: #fff9f1; font-size: 14.5px; font-weight: 700; cursor: pointer;
}
.fl-submit:hover { background: #3b3029; }
.fl-note { margin: 16px 0 0; color: var(--focus-muted); font-size: 12px; line-height: 1.75; }
@media (max-width: 800px) {
  .fl-wrap { grid-template-columns: minmax(0, 1fr); max-width: 520px; }
  .fl-intro { padding: 24px 22px 22px; }
  .fl-intro h1 { font-size: clamp(29px, 8vw, 37px); margin: 12px 0 10px; }
  .fl-points { display: none; }
  .fl-card { padding: 22px 22px 24px; }
}
@media (max-width: 420px) {
  .fl-page { padding: 14px; align-items: flex-start; }
  .fl-intro { padding: 22px 18px 20px; }
  .fl-card { padding: 20px 18px 22px; }
}
</style>
