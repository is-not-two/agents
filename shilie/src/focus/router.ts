import { createRouter, createWebHashHistory } from "vue-router";
import type { Pinia } from "pinia";
import { useAuth } from "@/stores/auth";

/**
 * 专注版路由：只挂载「AI 共创 → 人生规划 / 私密记录」这一条闭环。
 * 其他工作台模块不注册路由；地址栏输入旧路径会被兜底重定向回首页。
 */
export function createFocusRouter(pinia: Pinia) {
  const router = createRouter({
    history: createWebHashHistory(),
    routes: [
      { path: "/login", name: "focus-login", component: () => import("./FocusLogin.vue") },
      {
        path: "/",
        component: () => import("./FocusShell.vue"),
        children: [
          { path: "", name: "focus-home", component: () => import("./FocusHome.vue") },
          { path: "module/cocreate", name: "focus-cocreate", component: () => import("@/views/module/items/CoCreateView.vue") },
          {
            path: "module/planning", name: "focus-planning", component: () => import("@/views/module/items/PlanningView.vue"),
            meta: { title: "人生规划", subtitle: "查看 AI 共创保存的计划，完成已经能开始的步骤。" },
          },
          {
            path: "module/private", name: "focus-private", component: () => import("@/views/module/items/PrivateView.vue"),
            meta: { title: "私密区", subtitle: "心愿与日记在这里单独加密保存，需要你的私密口令才能查看。" },
          },
          { path: ":pathMatch(.*)*", redirect: "/" },
        ],
      },
    ],
    scrollBehavior: (_to, _from, saved) => saved ?? { top: 0 },
  });
  router.beforeEach(async (to) => {
    const auth = useAuth(pinia);
    await auth.ensure();
    if (to.name !== "focus-login" && !auth.authenticated) {
      return { path: "/login", query: { next: to.fullPath } };
    }
    if (to.name === "focus-login" && auth.authenticated) return { path: "/" };
    return true;
  });
  return router;
}
