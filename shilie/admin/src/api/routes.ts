import { http } from "@/utils/http";

type Result = {
  success: boolean;
  data: Array<any>;
};

/** 构建版（没有 mock 服务）时的菜单兜底，与 mock/asyncRoutes.ts 保持一致 */
const demoRoutes = [
  {
    path: "/admin",
    meta: { title: "组织管理", icon: "ep:setting", rank: 1 },
    children: [
      { path: "/admin/overview", name: "AdminOverview", component: "admin/overview/index", meta: { title: "组织总览", icon: "ep:home-filled" } },
      { path: "/admin/members", name: "AdminMembers", component: "admin/members/index", meta: { title: "成员与角色", icon: "ep:user" } },
      { path: "/admin/moderation", name: "AdminModeration", component: "admin/moderation/index", meta: { title: "审核队列", icon: "ep:finished" } },
      { path: "/admin/sessions", name: "AdminSessions", component: "admin/sessions/index", meta: { title: "会话与设备", icon: "ep:monitor" } },
      { path: "/admin/settings", name: "AdminSettings", component: "admin/settings/index", meta: { title: "系统设置", icon: "ep:tools" } },
      { path: "/admin/audit", name: "AdminAudit", component: "admin/audit/index", meta: { title: "审计留痕", icon: "ep:list" } }
    ]
  }
];

export const getAsyncRoutes = async () => {
  try {
    const res: any = await http.request<Result>("get", "/get-async-routes");
    if (res && res.success && Array.isArray(res.data) && res.data.length) return res;
    return { success: true, data: demoRoutes } as Result;
  } catch {
    return { success: true, data: demoRoutes } as Result;
  }
};
