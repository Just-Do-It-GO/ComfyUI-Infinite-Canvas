/**
 * 键位绑定：把「哪个键触发哪个动作」从组件里抽出来。
 *
 * 三层关系：
 *   注册表（shortcuts.js）→ 生效绑定（默认 + 用户覆盖）→ matchShortcut(event, scope)
 *
 * 组件只认动作 id，不再写 `key === "b"`：
 *   const id = matchShortcut(event, "editor");
 *   if (id === "edit.brush") ...
 *
 * 存储：只存用户改过的项（diff），默认值永远留在注册表里。
 * 这样以后加动作、调默认键，不会把用户的旧配置顶死。
 * 第一期存 localStorage（全局一份，跟着浏览器走）；接后端时把 persist() 换掉即可。
 */
import { computed, reactive } from "vue";
import { keyOf } from "../utils/keys.js";
import { GESTURE_TOKENS, keyLabel, SHORTCUT_GROUPS } from "./shortcuts.js";
import { fetchKeymap, saveKeymap } from "../api/keymap.js";

const STORAGE_KEY = "infinite-canvas:keymap";
// 改键是零碎操作，攒一下再发：连着改三个键只写一次后端
const SAVE_DELAY = 500;
const MODIFIERS = ["Mod", "Ctrl", "Alt", "Shift"];
// 浏览器/系统会先一步截走的组合，录制时直接拒绝，免得改完按不出来
const RESERVED_KEYS = new Set(["escape", "f5", "f11", "f12"]);
const RESERVED_MOD_KEYS = new Set(["w", "t", "n", "r", "q", "l"]);

function isMacPlatform() {
  if (typeof navigator === "undefined") return false;
  const hint = `${navigator.platform || ""} ${navigator.userAgent || ""}`;
  return /mac|iphone|ipad/i.test(hint);
}

export const IS_MAC = isMacPlatform();

// 只留「动作 id -> 组合键数组」这种形状，脏数据直接丢
function sanitizeOverrides(raw) {
  const out = {};
  if (!raw || typeof raw !== "object") return out;
  for (const [id, combo] of Object.entries(raw)) {
    if (!id || typeof id !== "string" || id.length > 64) continue;
    if (!Array.isArray(combo) || !combo.length || combo.length > 4) continue;
    if (!combo.every((token) => typeof token === "string" && token && token.length <= 24)) continue;
    // macOS 的 Alt+字母 会存成 "Dead"（dead key），那是录制时 keyOf 还没处理
    // Dead 留下的坏数据——留着会让那条快捷键永远匹配不上，直接丢掉这条覆盖
    // （落回默认键位，用户重新录一遍就是对的）
    if (combo.some((token) => token.toLowerCase() === "dead")) continue;
    out[id] = combo.slice();
  }
  return out;
}

// 本地缓存带时间戳：和远端的比新旧，谁新用谁。
// 只有 map 的老数据当成 ts=0 兼容读进来
function readLocal() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (!raw || typeof raw !== "object") return { ts: 0, overrides: {} };
    if (raw.overrides && typeof raw.overrides === "object") {
      return { ts: Number(raw.ts) || 0, overrides: sanitizeOverrides(raw.overrides) };
    }
    return { ts: 0, overrides: sanitizeOverrides(raw) };
  } catch {
    // 读不出来就当没改过，默认键位永远可用
    return { ts: 0, overrides: {} };
  }
}

const local = readLocal();

// 用户覆盖：actionId -> 主键组合
export const overrides = reactive(local.overrides);

// 这份键位最后一次改动的时间（毫秒）。和后端存的 ts 比较，决定开机用哪份
let stamp = local.ts;
// 本次会话改过键位：等待远端期间改的，回来也不许覆盖
let dirty = false;
let saveTimer = 0;

function writeLocal() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ ts: stamp, overrides }));
  } catch {
    // 隐私模式写不了，就只在这次会话里生效
  }
}

function replaceOverrides(next) {
  for (const id of Object.keys(overrides)) delete overrides[id];
  Object.assign(overrides, next);
}

// 后端落盘：canvas_settings.json 里跟着地址、工作流顺序放一起
async function pushRemote() {
  saveTimer = 0;
  if (typeof fetch !== "function") return;
  try {
    await saveKeymap({ ts: stamp, overrides });
  } catch {
    // 后端不可用就只留本地，下次改动会再试
  }
}

function persist() {
  stamp = Date.now();
  dirty = true;
  writeLocal();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(pushRemote, SAVE_DELAY);
}

/**
 * 开机同步：后端有更新的配置就用它，否则把本地这份推上去。
 * 拿不到后端（离线、刚装还没起来）就安静地用本地，不影响使用。
 */
export async function hydrateKeymap() {
  if (typeof fetch !== "function") return;
  let remote;
  try {
    const data = await fetchKeymap();
    remote = { ts: Number(data?.ts) || 0, overrides: sanitizeOverrides(data?.overrides) };
  } catch {
    return;
  }
  // 等待期间用户已经改过键，本地为准，别把刚改的顶掉
  if (dirty) return;
  if (remote.ts > stamp) {
    stamp = remote.ts;
    replaceOverrides(remote.overrides);
    writeLocal();
    return;
  }
  if (stamp > remote.ts || Object.keys(overrides).length) pushRemote();
}

// id -> 动作（带 scope），匹配和冲突检测都从这里查
const ACTION_MAP = new Map();
for (const group of SHORTCUT_GROUPS) {
  for (const item of group.items) {
    if (item.id) ACTION_MAP.set(item.id, { ...item, scope: group.scope, group: group.id });
  }
}

export function getAction(id) {
  return ACTION_MAP.get(id) || null;
}

export function isBindable(id) {
  return !!ACTION_MAP.get(id)?.bindable;
}

// 生效组合：第一组可能被用户改过，后面的备选键保持默认
export function effectiveCombos(item) {
  if (!item || !item.combos) return [];
  const own = overrides[item.id];
  if (!own) return item.combos;
  return [own, ...item.combos.slice(1)];
}

export function isCustomized(id) {
  return !!overrides[id];
}

export const hasCustom = computed(() => Object.keys(overrides).length > 0);

// ---------------------------------------------------------------- 匹配

function modFlags(combo) {
  const flags = { mod: false, ctrl: false, alt: false, shift: false };
  for (const token of combo) {
    if (token === "Mod") flags.mod = true;
    else if (token === "Ctrl") flags.ctrl = true;
    else if (token === "Alt") flags.alt = true;
    else if (token === "Shift") flags.shift = true;
  }
  return flags;
}

function keyTokenOf(combo) {
  return combo.find((token) => !MODIFIERS.includes(token)) || "";
}

// 符号键按**物理键位**（event.code）判定。
// 原因：Shift+= 打出来的是 "+"，Shift+- 打出来的是 "_"，用字符比会出现
// 「同一个物理键的两个 Shift 状态被混在一起」——轻则 10% 步进失效，
// 重则把「降低」改到别的键后，单按 - 反而触发了 Shift+- 的 10% 步进。
const SYMBOL_CODES = {
  Equal: "=",
  Minus: "-",
  BracketLeft: "[",
  BracketRight: "]",
  Backslash: "\\",
  Semicolon: ";",
  Quote: "'",
  Comma: ",",
  Period: ".",
  Slash: "/",
  Backquote: "`",
};
const SYMBOL_TOKENS = new Set(Object.values(SYMBOL_CODES));

// 录制时把 Shift 打出来的字符还原成物理键，避免存出 "Shift + +" 这种写法
const SHIFTED_SYMBOLS = {
  "+": "=",
  _: "-",
  "{": "[",
  "}": "]",
  ":": ";",
  '"': "'",
  "<": ",",
  ">": ".",
  "?": "/",
  "~": "`",
};

// 事件里的空格是 " "，注册表里写的是 "Space"：统一成同一个 token 再比
function eventKeyToken(event) {
  const key = keyOf(event);
  if (key === " " || key.toLowerCase() === "spacebar") return "Space";
  return key;
}

export function matchesCombo(event, combo) {
  if (!combo || !combo.length) return false;
  if (!matchesModifiers(event, combo)) return false;

  const key = keyTokenOf(combo);
  if (SYMBOL_TOKENS.has(key)) return SYMBOL_CODES[event.code] === key;
  return eventKeyToken(event).toLowerCase() === key.toLowerCase();
}

/**
 * 只比修饰键，不管主键。鼠标手势（「Ctrl + 拖拽」）靠它判断。
 *
 * exact（默认）：修饰键要一模一样——绑了 Shift 拖拽，Ctrl+Shift 拖拽就不算。
 * loose：只要求「包含」——用于按下/松开修饰键时重算状态，
 *        按住 Shift 再补按 Alt 不会把已经生效的状态抖掉。
 */
export function matchesModifiers(event, combo, loose = false) {
  if (!combo || !combo.length) return false;
  const flags = modFlags(combo);
  const wantCtrl = flags.ctrl || (flags.mod && !IS_MAC);
  const wantMeta = flags.mod && IS_MAC;
  if (loose) {
    if (wantCtrl && !event.ctrlKey) return false;
    if (wantMeta && !event.metaKey) return false;
    if (flags.alt && !event.altKey) return false;
    if (flags.shift && !event.shiftKey) return false;
    return true;
  }
  if (event.ctrlKey !== wantCtrl) return false;
  if (event.metaKey !== wantMeta) return false;
  if (event.altKey !== flags.alt) return false;
  if (event.shiftKey !== flags.shift) return false;
  return true;
}

// ---------------------------------------------------------------- 鼠标手势

// 组合键里的手势词（"拖拽" / "拖节点"）；纯键盘动作返回空串
export function gestureTokenOf(item) {
  if (!item) return "";
  return keyTokenOf(item.combos?.[0] || "");
}

export function isGestureAction(item) {
  return GESTURE_TOKENS.has(gestureTokenOf(item));
}

/**
 * 鼠标手势是否被触发：修饰键按「一模一样」比，手势本身由调用方判断
 * （在空白处按下就是「拖拽」，在节点上按下就是「拖节点」）。
 */
export function gestureHeld(id, event, loose = false) {
  const item = ACTION_MAP.get(id);
  if (!item) return false;
  return effectiveCombos(item).some((combo) => matchesModifiers(event, combo, loose));
}

/**
 * 录制手势类动作：只收修饰键，手势词原样接在后面。
 * 一个修饰键都没按返回 null——光秃秃的拖拽会和「平移画布」抢。
 */
export function gestureComboFromEvent(event, token) {
  const combo = [];
  if (IS_MAC ? event.metaKey : event.ctrlKey) combo.push("Mod");
  if (IS_MAC && event.ctrlKey) combo.push("Ctrl");
  if (event.altKey) combo.push("Alt");
  if (event.shiftKey) combo.push("Shift");
  if (!combo.length) return null;
  combo.push(token);
  return combo;
}

// Vue Flow 的 selectionKeyCode 只认单个键名，所以选框手势只能一个修饰键
const FLOW_KEY_NAMES = { Mod: IS_MAC ? "Meta" : "Control", Ctrl: "Control", Alt: "Alt", Shift: "Shift" };

// 把我们的组合键翻译成 Vue Flow 的写法："Shift+D"、"Control+Z"、"Delete"
function flowKeyOf(combo) {
  if (!combo || !combo.length) return "";
  return combo.map((token) => FLOW_KEY_NAMES[token] || token).join("+");
}

export function gestureKeyCode(id) {
  const item = ACTION_MAP.get(id);
  if (!item) return null;
  const combo = effectiveCombos(item)[0] || [];
  const modifier = combo.find((token) => MODIFIERS.includes(token));
  return modifier ? FLOW_KEY_NAMES[modifier] || null : null;
}

/**
 * 一组组合键翻译成 Vue Flow 的 KeyCode 数组。
 * 删除节点实际是 Vue Flow 执行的（deleteKeyCode），这里不跟着改键走的话，
 * 用户把「删除选中节点」改到别的键上，新键不会删、旧键还在删。
 */
export function flowKeyCodes(id) {
  const item = ACTION_MAP.get(id);
  if (!item) return [];
  return effectiveCombos(item).map(flowKeyOf).filter(Boolean);
}

/**
 * 在某个作用域里解析这次按键，返回动作 id；没命中返回 null。
 * 修饰键要求「不多不少」：绑了 Ctrl+Shift+Z，单按 Ctrl+Z 不会命中。
 */
export function matchShortcut(event, scope) {
  if (!event || event.defaultPrevented) return null;
  for (const item of ACTION_MAP.values()) {
    if (!item.bindable || item.scope !== scope) continue;
    // 鼠标手势不走键盘派发，由 gestureHeld 单独判断
    if (isGestureAction(item)) continue;
    if (effectiveCombos(item).some((combo) => matchesCombo(event, combo))) return item.id;
  }
  return null;
}

// ---------------------------------------------------------------- 录制

/**
 * 把一次 keydown 转成组合键；只按了修饰键、或按的是保留键时返回 null。
 */
export function comboFromEvent(event) {
  const key = eventKeyToken(event);
  const lower = key.toLowerCase();
  if (!key || ["shift", "control", "alt", "meta", "os", "process"].includes(lower)) return null;
  if (RESERVED_KEYS.has(lower)) return null;

  const combo = [];
  if (IS_MAC ? event.metaKey : event.ctrlKey) combo.push("Mod");
  if (IS_MAC && event.ctrlKey) combo.push("Ctrl");
  if (event.altKey) combo.push("Alt");
  if (event.shiftKey) combo.push("Shift");

  let token = key;
  if (token.length === 1) token = token.toUpperCase();
  // Shift 打出来的符号还原成物理键，存进去才是 "Shift + =" 而不是 "Shift + +"
  if (event.shiftKey && SHIFTED_SYMBOLS[token]) token = SHIFTED_SYMBOLS[token];
  if (combo.includes("Mod") && RESERVED_MOD_KEYS.has(token.toLowerCase())) return null;
  combo.push(token);
  return combo;
}

// 冲突判定用的规范串：修饰键顺序固定，字母统一小写。
// Mod 先按平台落成 ctrl / meta —— 否则 Windows 上「Mod+Z」和「Ctrl+Z」
// 明明是同一个物理键，却算成两个不同的绑定，冲突检测就漏了。
function canonCombo(combo) {
  const flags = modFlags(combo);
  const ctrl = flags.ctrl || (flags.mod && !IS_MAC);
  const meta = flags.mod && IS_MAC;
  const parts = [];
  if (ctrl) parts.push("ctrl");
  if (meta) parts.push("meta");
  if (flags.alt) parts.push("alt");
  if (flags.shift) parts.push("shift");
  parts.push(keyTokenOf(combo).toLowerCase());
  return parts.join("+");
}

// 同作用域内找占用同一组合的动作（备选键也算占用）
export function findConflict(scope, combo, excludeId = "") {
  const target = canonCombo(combo);
  for (const item of ACTION_MAP.values()) {
    if (!item.bindable || item.scope !== scope || item.id === excludeId) continue;
    if (effectiveCombos(item).some((own) => canonCombo(own) === target)) return item;
  }
  return null;
}

/**
 * 改键。成功返回 { ok: true }，冲突返回 { ok: false, error }。
 * 冲突时保持原绑定不动，让用户在面板里重按一个键。
 */
export function setCombo(id, combo) {
  const item = ACTION_MAP.get(id);
  if (!item) return { ok: false, error: "这个动作不支持改键" };
  const conflict = findConflict(item.scope, combo, id);
  if (conflict) return { ok: false, error: `和「${conflict.label}」冲突了` };
  // 按出来的还是默认键：当成没改过，免得黄色标记和复位按钮白占地方
  if (canonCombo(combo) === canonCombo(item.combos[0] || [])) {
    resetCombo(id);
    return { ok: true };
  }
  overrides[id] = combo;
  persist();
  return { ok: true };
}

export function resetCombo(id) {
  if (!overrides[id]) return;
  delete overrides[id];
  persist();
}

export function resetAllCombos() {
  for (const id of Object.keys(overrides)) delete overrides[id];
  persist();
}

// 组合键的显示文字，用于提示语和 toast
export function comboText(combo, platform = IS_MAC ? "mac" : "win") {
  return combo.map((token) => keyLabel(token, platform)).join(" + ");
}

// ---------------------------------------------------------------- 导入导出

// 只保留注册表里真实存在的动作：导入的旧文件、删掉的动作都不会挂着
function keepKnown(map) {
  const out = {};
  let skipped = 0;
  for (const [id, combo] of Object.entries(map)) {
    if (ACTION_MAP.has(id)) out[id] = combo;
    else skipped += 1;
  }
  return { out, skipped };
}

// 导出成可以直接存盘 / 贴给别人的 JSON
export function exportKeymap() {
  return {
    app: "infinite-canvas",
    kind: "keymap",
    version: 1,
    exportedAt: new Date().toISOString(),
    overrides: JSON.parse(JSON.stringify(overrides)),
  };
}

/**
 * 导入：整份替换，不是合并。
 * 接受 JSON 字符串或已解析的对象；也认只放了 map 的裸文件。
 */
export function importKeymap(raw) {
  let data = raw;
  if (typeof raw === "string") {
    try {
      data = JSON.parse(raw);
    } catch {
      return { ok: false, error: "文件不是合法的 JSON" };
    }
  }
  if (!data || typeof data !== "object") return { ok: false, error: "文件内容看不懂" };
  if (data.kind && data.kind !== "keymap") {
    return { ok: false, error: "这不是快捷键配置文件" };
  }
  const source = data.overrides && typeof data.overrides === "object" ? data.overrides : data;
  const clean = sanitizeOverrides(source);
  if (!Object.keys(clean).length) return { ok: false, error: "文件里没有可用的键位" };
  const { out, skipped } = keepKnown(clean);
  replaceOverrides(out);
  persist();
  return { ok: true, count: Object.keys(out).length, skipped };
}
