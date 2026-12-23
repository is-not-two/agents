import { createApp } from "vue";
import { createPinia } from "pinia";
import FocusApp from "./FocusApp.vue";
import { createFocusRouter } from "./router";
import { setApiBase } from "@/api";
import "@/style.css";
import "./focus.css";

// 邀请制体验空间：专注版的全部 API 走独立账号与独立数据区，不碰站主工作区。
setApiBase("/api/focus/");
const pinia = createPinia();
createApp(FocusApp).use(pinia).use(createFocusRouter(pinia)).mount("#app");
