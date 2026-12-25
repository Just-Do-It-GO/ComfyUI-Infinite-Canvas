import { ref } from "vue";

import { createPrompt } from "./api.js";

// 右上角「提示词 / 资产库 / 日志」面板与节点提示词框之间共享的状态
// 模块级单例：App 挂面板，Node 只需要登记自己能接收提示词
const panel = ref(null); // "shortcut" | "prompt" | "workflow-library" | "asset" | "log" | null
// 右上角菜单胶囊的开关：和 panel 分开，菜单打开时不占用右侧滑出面板
const menuOpen = ref(false);
// 面板打开（选中）的节点各自的写入通道：nodeId -> { insert(text, useCaret), isActive() }
const targets = new Map();
// 最近一次聚焦过的写入目标：面板里的点击会让输入框失焦，
// 这里在 mousedown 时先记下来，双击插入时仍能按原光标位置写入
let lastActiveId = null;
// 给面板底部提示用：当前有多少个节点可以接收提示词
const targetCount = ref(0);
// 拖放替换通道：nodeId -> (text) => void。和插入通道分开登记，
// 因为插入通道会"一次写给所有可接收节点"，替换只针对落点那一个
const replaceTargets = new Map();

// 提示词列表的版本号：节点里按 Ctrl/⌘+Enter 收藏后自增，
// 已经打开的面板据此重新拉一次，不用关掉再开才看到新条目
const promptsVersion = ref(0);

// 被嵌在 ComfyUI 的 iframe 里时，异步剪贴板 API 可能因权限或焦点被拒，
// 退回 execCommand + 临时 textarea（点击条目本身是用户手势，仍然有效）
function legacyCopy(text) {
  try {
    const el = document.createElement("textarea");
    el.value = text;
    el.setAttribute("readonly", "");
    el.style.position = "fixed";
    el.style.top = "-1000px";
    el.style.opacity = "0";
    document.body.appendChild(el);
    el.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(el);
    return ok;
  } catch {
    return false;
  }
}

async function copyText(text) {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      return legacyCopy(text);
    }
  }
  return legacyCopy(text);
}

export function useLibrary() {
  function open(name) {
    panel.value = name;
  }

  function close() {
    panel.value = null;
  }

  function toggle(name) {
    panel.value = panel.value === name ? null : name;
  }

  // 菜单胶囊：打开菜单时顺带收起右侧面板，避免两块浮层叠在一起
  function toggleMenu() {
    menuOpen.value = !menuOpen.value;
    if (menuOpen.value) panel.value = null;
  }

  function closeMenu() {
    menuOpen.value = false;
  }

  // 节点面板展开时登记，收起/卸载时注销
  function registerTarget(nodeId, target) {
    targets.set(nodeId, target);
    targetCount.value = targets.size;
  }

  function unregisterTarget(nodeId) {
    if (lastActiveId === nodeId) lastActiveId = null;
    if (!targets.delete(nodeId)) return;
    targetCount.value = targets.size;
  }

  // 在会抢走焦点的操作（面板里 mousedown）之前调用，记住当前聚焦的输入框
  function captureActive() {
    const entry = [...targets.entries()].find(([, target]) => target.isActive?.());
    if (entry) lastActiveId = entry[0];
  }

  // 拖放替换：节点挂载时登记自己"把提示词整体写进去"的能力，
  // 字段怎么找、没有字段时落到草稿，都由节点自己决定
  function registerReplace(nodeId, fn) {
    replaceTargets.set(nodeId, fn);
  }

  function unregisterReplace(nodeId) {
    replaceTargets.delete(nodeId);
  }

  function replacePromptText(nodeId, text) {
    const fn = replaceTargets.get(nodeId);
    if (!fn) return false;
    fn(text);
    return true;
  }

  // 点条目：有聚焦的提示词框就按光标插入（全选时即整体替换），
  // 否则写回最近聚焦过的节点；一个都没选中时复制到剪贴板
  async function insertPrompt(text) {
    if (!text) return "";
    if (!targets.size) {
      return (await copyText(text)) ? "copied" : "failed";
    }
    const active = [...targets.entries()].find(([, target]) => target.isActive?.());
    if (active) {
      active[1].insert(text, true);
    } else {
      const remembered = lastActiveId ? targets.get(lastActiveId) : null;
      if (remembered) remembered.insert(text, true);
      else targets.forEach((target) => target.insert(text, false));
    }
    // 面板保持打开，方便连续插入
    return "inserted";
  }

  // 节点提示词框里按 Ctrl/⌘+Enter：把当前内容原样收藏进提示词库。
  // 和面板底部那个「收藏」走同一个接口，区别只是名称按内容自动截一段
  async function savePrompt(text) {
    const content = String(text || "").trim();
    if (!content) return false;
    // 名称取正文开头（折叠空白、截 20 字），面板里还能再改名
    const name = content.replace(/\s+/g, " ").slice(0, 20);
    try {
      await createPrompt({ name, text: content, type: "通用" });
      promptsVersion.value += 1;
      return true;
    } catch {
      return false;
    }
  }

  return {
    panel,
    menuOpen,
    targetCount,
    promptsVersion,
    open,
    close,
    toggle,
    toggleMenu,
    closeMenu,
    registerTarget,
    unregisterTarget,
    captureActive,
    insertPrompt,
    savePrompt,
    registerReplace,
    unregisterReplace,
    replacePromptText,
  };
}
