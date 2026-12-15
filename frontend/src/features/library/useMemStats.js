import { computed, ref, watch } from "vue";

import { fetchSystemStats, freeMemoryRequest } from "./api.js";
import { memPill } from "../../shared/usePrefs.js";

// 显存 / 内存胶囊：菜单里打开开关后常驻在胶囊行最左边，每 3 秒问一次后端
// （后端转发 ComfyUI /system_stats）。模块级单例；开关状态存后端
// canvas_settings.json（mem_pill 键），见 shared/usePrefs.js

export { memPill };

const MEM_POLL_MS = 3000;
const GB = 1024 ** 3;
// null = 还没拿到数据；memError = 这次请求失败，胶囊显示「—」
export const memStats = ref(null);
export const memError = ref(false);
let memTimer = null;

export const freeState = ref("idle");
let freeTimer = null;

export const freeLabel = computed(
  () =>
    ({
      idle: "释放显存",
      busy: "正在释放…",
      done: "显存已释放",
      error: "释放失败",
    })[freeState.value]
);

export function memPercent(part) {
  if (!part || !part.total) return 0;
  return Math.min(100, Math.max(0, (part.used / part.total) * 100));
}

function gbText(bytes) {
  return `${(bytes / GB).toFixed(1)}G`;
}

export function memText(part) {
  if (memError.value) return "—";
  // 首次还没回来：占位，避免胶囊宽度跳一下
  if (!part) return "…";
  // 没有显存的设备（纯 CPU / 部分 MPS）后端会给 total = 0
  if (!part.total) return "—";
  return `${gbText(part.used)} / ${gbText(part.total)}`;
}

export const memTip = computed(() => {
  if (memError.value) return "读不到 ComfyUI 的显存 / 内存占用";
  if (!memStats.value) return "正在读取 ComfyUI 的显存 / 内存占用";
  const { vram, ram } = memStats.value;
  return `ComfyUI 已用显存 ${gbText(vram.used)} / ${gbText(vram.total)}，已用内存 ${gbText(ram.used)} / ${gbText(ram.total)}`;
});

export async function loadMemStats() {
  try {
    memStats.value = await fetchSystemStats();
    memError.value = false;
  } catch {
    memError.value = true;
  }
}

function stopMemTimer() {
  clearInterval(memTimer);
  memTimer = null;
}

function startMemTimer() {
  stopMemTimer();
  if (memPill.value) {
    loadMemStats();
    // 页面在后台只保留定时器空转，切回前台再补一次，避免白请求
    memTimer = setInterval(() => {
      if (!document.hidden) loadMemStats();
    }, MEM_POLL_MS);
  }
}

export function onVisibilityChange() {
  if (memPill.value && !document.hidden) loadMemStats();
}

// 开关的持久化在 usePrefs 里统一 POST，这里只负责跟着开关起停轮询
watch(memPill, () => {
  startMemTimer();
});

// 胶囊行挂载时启动（跟随开关），卸载时收掉
export function startMemStats() {
  if (memPill.value) startMemTimer();
}

export function stopMemStats() {
  stopMemTimer();
  clearTimeout(freeTimer);
}

export async function freeMemory() {
  if (freeState.value === "busy") return;
  freeState.value = "busy";
  clearTimeout(freeTimer);
  try {
    await freeMemoryRequest();
    freeState.value = "done";
    // 清理完数字要立刻降下来，不等下一次轮询
    if (memPill.value) loadMemStats();
  } catch {
    freeState.value = "error";
  }
  freeTimer = setTimeout(() => {
    freeState.value = "idle";
  }, 2000);
}
