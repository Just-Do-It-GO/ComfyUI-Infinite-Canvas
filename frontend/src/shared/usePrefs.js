import { ref, watch } from "vue";

import { request } from "./api/client.js";
import { THEMES, setTheme } from "./useTheme.js";

// 全局偏好：常驻显存胶囊（mem_pill）/ 连线流光（edge_flow）/ 主题（theme）。
// 存后端 canvas_settings.json，跟人走不跟浏览器走；开关默认值与旧 localStorage 版一致。
export const memPill = ref(false);
export const edgeFlow = ref(true);

// 启动时 loadPrefs 回填会触发 watch，suppress 期间不回推，避免刚启动就把默认值写回后端
let suppress = false;
let loaded = false;

export async function loadPrefs() {
  if (loaded) return;
  loaded = true;
  try {
    const settings = await request("/settings");
    suppress = true;
    memPill.value = settings.mem_pill === true;
    edgeFlow.value = settings.edge_flow !== false;
    suppress = false;
    // 主题白名单由 useTheme 校验；后端空串 / 脏值 = 没选过，不覆盖本地首屏值
    if (THEMES.includes(settings.theme)) setTheme(settings.theme, false);
  } catch {
    // 拿不到后端就用默认值，不阻塞启动
  }
}

export function setMemPill(on) {
  memPill.value = !!on;
}

export function setEdgeFlow(on) {
  edgeFlow.value = !!on;
}

watch(memPill, (on) => {
  if (suppress) return;
  request("/settings/prefs", { method: "POST", json: { mem_pill: on } }).catch(() => {});
});

watch(edgeFlow, (on) => {
  if (suppress) return;
  request("/settings/prefs", { method: "POST", json: { edge_flow: on } }).catch(() => {});
});