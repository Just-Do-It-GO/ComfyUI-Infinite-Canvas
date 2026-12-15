import { ref } from "vue";
import { request, apiUrl } from "./api/client.js";
import { toast } from "./useToast.js";

/**
 * 自定义画布背景：单槽位图片，存在后端 custom_bg/ 目录，
 * 启用时铺到一个独立的固定层 div（#ic-bg-layer，见 base.css）上：
 * 盖住主题底色、被面板和节点盖住，透明度和亮度只作用于这一层。
 *
 * 与主题解耦：切主题不影响它，移除后回落到主题自身的背景。
 * 透明度 / 亮度也存后端（canvas_settings.json 的 custom_bg_adjust 键），跟图一起持久化，
 * 换机器 / 重装插件都还在；滑杆拖动时防抖 400ms 再落盘。
 * 状态是模块级单例——main.js 启动时调一次恢复，菜单组件调同一份看状态。
 */
const hasBg = ref(false);
const bgUrl = ref("");
const busy = ref(false);

// 百分比语义：透明度 10–100（100 = 不透明），亮度 20–150（100 = 原图）
const OPACITY_MIN = 10;
const OPACITY_MAX = 100;
const BRIGHTNESS_MIN = 20;
const BRIGHTNESS_MAX = 150;

const opacity = ref(100);
const brightness = ref(100);

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function urlFor(mtime) {
  // mtime 当版本号：换图后 URL 变，浏览器不会拿旧缓存
  return `${apiUrl("/custom-bg/file")}?t=${mtime || Date.now()}`;
}

function layerEl() {
  let el = document.getElementById("ic-bg-layer");
  if (!el) {
    el = document.createElement("div");
    el.id = "ic-bg-layer";
    document.body.insertBefore(el, document.body.firstChild);
  }
  return el;
}

function applyToLayer() {
  const el = layerEl();
  if (hasBg.value) {
    el.style.backgroundImage = `url("${bgUrl.value}")`;
    el.style.opacity = String(opacity.value / 100);
    el.style.filter = `brightness(${brightness.value / 100})`;
  } else {
    el.style.backgroundImage = "";
    el.style.opacity = "";
    el.style.filter = "";
  }
}

// 拖动滑杆会连发事件，防抖合并成一次保存
let saveTimer = 0;
function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    request("/custom-bg/adjust", {
      method: "POST",
      json: { opacity: opacity.value, brightness: brightness.value },
      errorLabel: "背景调节保存失败",
    }).catch((exc) => {
      toast.error(exc.message || "背景调节保存失败");
    });
  }, 400);
}

function setOpacity(value) {
  opacity.value = clamp(Number(value), OPACITY_MIN, OPACITY_MAX);
  applyToLayer();
  scheduleSave();
}

function setBrightness(value) {
  brightness.value = clamp(Number(value), BRIGHTNESS_MIN, BRIGHTNESS_MAX);
  applyToLayer();
  scheduleSave();
}

async function refresh() {
  try {
    const data = await request("/custom-bg");
    hasBg.value = !!(data && data.exists);
    bgUrl.value = hasBg.value ? urlFor(data.mtime) : "";
    if (data && typeof data.opacity === "number") opacity.value = clamp(data.opacity, OPACITY_MIN, OPACITY_MAX);
    if (data && typeof data.brightness === "number") brightness.value = clamp(data.brightness, BRIGHTNESS_MIN, BRIGHTNESS_MAX);
  } catch {
    // 后端没起 / 没这条路由时当「没有背景」，不拦启动
    hasBg.value = false;
    bgUrl.value = "";
  }
  applyToLayer();
}

async function upload(file) {
  const form = new FormData();
  form.append("file", file);
  busy.value = true;
  try {
    const data = await request("/custom-bg", {
      method: "POST",
      body: form,
      errorLabel: "背景上传失败",
    });
    hasBg.value = true;
    bgUrl.value = urlFor(data && data.mtime);
    applyToLayer();
    toast("自定义背景已更新");
  } catch (exc) {
    toast.error(exc.message || "背景上传失败");
  } finally {
    busy.value = false;
  }
}

async function remove() {
  busy.value = true;
  try {
    await request("/custom-bg", { method: "DELETE", errorLabel: "移除背景失败" });
    hasBg.value = false;
    bgUrl.value = "";
    applyToLayer();
    toast("已移除自定义背景");
  } catch (exc) {
    toast.error(exc.message || "移除背景失败");
  } finally {
    busy.value = false;
  }
}

let started = false;
export function useCustomBg() {
  if (!started) {
    started = true;
    refresh();
  }
  return { hasBg, bgUrl, busy, opacity, brightness, setOpacity, setBrightness, upload, remove };
}