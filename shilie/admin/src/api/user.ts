import { http } from "@/utils/http";
import { realLogin } from "./session";

export type UserResult = {
  success: boolean;
  data: {
    avatar: string;
    username: string;
    nickname: string;
    roles: Array<string>;
    permissions: Array<string>;
    accessToken: string;
    refreshToken: string;
    expires: Date;
  };
};

export type RefreshTokenResult = {
  success: boolean;
  data: {
    accessToken: string;
    refreshToken: string;
    expires: Date;
  };
};

/**
 * 登录：优先走真实工作台会话（/api/session），成功后建立社区会话；
 * 失败时把后端的中文提示原样返回给登录页。
 */
export const getLogin = async (data?: any): Promise<any> => {
  const username = String(data?.username || "").trim();
  const password = String(data?.password || "");
  if (!username || !password) {
    return { success: false, code: 422, message: "请输入账号与密码", data: {} };
  }

  const real = await realLogin(username, password);
  if (real.ok) {
    return {
      success: true,
      code: 200,
      message: "ok",
      data: {
        avatar: "",
        username,
        nickname: username,
        roles: ["owner"],
        permissions: ["*:*:*"],
        accessToken: "session-cookie",
        refreshToken: "session-cookie",
        expires: "2099/12/31 00:00:00"
      }
    };
  }

  return {
    success: false,
    code: real.status || 401,
    message: real.message || "登录失败",
    data: {}
  };
};

/** 退出：清服务端会话（尽力而为） */
export const getLogout = async () => {
  try {
    await fetch("/api/session", { method: "DELETE" });
    await fetch("/api/community/session", { method: "DELETE" });
  } catch {}
  return { success: true, code: 200, data: {}, message: "ok" };
};

/** 刷新`token`（cookie 会话无需刷新，保留接口避免调用处报错） */
export const refreshTokenApi = (data?: object) => {
  return http.request<RefreshTokenResult>("post", "/refresh-token", { data });
};
