// 模拟后端动态生成路由（时列后台）
import { defineFakeRoute } from "vite-plugin-fake-server/client";

const adminRouter = {
  path: "/admin",
  meta: {
    title: "组织管理",
    icon: "ep:setting",
    rank: 1
  },
  children: [
    {
      path: "/admin/overview",
      name: "AdminOverview",
      component: "admin/overview/index",
      meta: { title: "组织总览", icon: "ep:home-filled" }
    },
    {
      path: "/admin/members",
      name: "AdminMembers",
      component: "admin/members/index",
      meta: { title: "成员与角色", icon: "ep:user" }
    },
    {
      path: "/admin/moderation",
      name: "AdminModeration",
      component: "admin/moderation/index",
      meta: { title: "审核队列", icon: "ep:finished" }
    },
    {
      path: "/admin/sessions",
      name: "AdminSessions",
      component: "admin/sessions/index",
      meta: { title: "会话与设备", icon: "ep:monitor" }
    },
    {
      path: "/admin/settings",
      name: "AdminSettings",
      component: "admin/settings/index",
      meta: { title: "系统设置", icon: "ep:tools" }
    },
    {
      path: "/admin/audit",
      name: "AdminAudit",
      component: "admin/audit/index",
      meta: { title: "审计留痕", icon: "ep:list" }
    }
  ]
};

export default defineFakeRoute([
  {
    url: "/get-async-routes",
    method: "get",
    response: () => {
      return {
        success: true,
        data: [adminRouter]
      };
    }
  }
]);
