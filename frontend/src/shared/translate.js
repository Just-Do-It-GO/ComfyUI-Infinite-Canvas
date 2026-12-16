import { reactive } from "vue";

import { request } from "./api/client.js";

// 提示词翻译的全局状态：菜单面板里的配置 + 开关，和各节点文本框里的翻译按钮共用。
// 密钥不落前端：后端只回传「是否已配置 + 遮码」，翻译时后端自己解密使用。
export const translateState = reactive({
  enabled: false,
  appid: "",
  secretSet: false,
  secretMask: "",
});

let loaded = false;

export async function loadTranslate() {
  if (loaded) return;
  loaded = true;
  try {
    const config = await request("/translate/config");
    Object.assign(translateState, config);
  } catch {
    // 拿不到后端就用默认值，翻译按钮点了再报错
  }
}

export async function saveTranslateConfig(patch) {
  const config = await request("/translate/config", { method: "POST", json: patch });
  Object.assign(translateState, config);
  return config;
}

/** 翻译开关：先改本地值让按钮立刻出现，再落盘；失败不回滚（下次启动以后端为准） */
export function setTranslateEnabled(on) {
  translateState.enabled = !!on;
  saveTranslateConfig({ enabled: !!on }).catch(() => {});
}

/** 调后端翻译；结果与原文相同时后端回空串，调用方自己判断提示 */
export async function translateText(text) {
  const data = await request("/translate", { method: "POST", json: { text } });
  return (data && data.text) || "";
}

/** AppID 和密钥都齐了才算配置好，按钮点击前先查这个 */
export function translateConfigured() {
  return !!translateState.appid && !!translateState.secretSet;
}