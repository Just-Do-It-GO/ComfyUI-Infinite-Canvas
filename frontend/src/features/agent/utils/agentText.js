/**
 * 对话正文的纯文本工具：剥掉内部代码块、切代码围栏、复制、时间、要不要渲染气泡。
 *
 * 这些函数只吃字符串或消息对象，不碰组件状态，放在 AgentPanel 里只会把 script
 * 越堆越厚，也没法单独验证。
 */
import { fmtBytes } from "./bytes.js";

// agent 回复末尾可能带 ```canvas_ops 代码块，解析成操作列表显示确认卡
export const OPS_RE = /```canvas_ops\s*([\s\S]*?)```/;

// ```lang ... ``` 渲染成带语言标签和复制按钮的代码块，其余按原样铺开。
// 提示词这类内容用户要整段复制走，包在普通段落里只能手动框选
const CODE_FENCE_RE = /```([^\n`]*)\n?([\s\S]*?)```/g;

// 展示文本：流式期间直接显示 text；结束后显示去掉 ops 块的 displayText；
// 历史消息没有 displayText 字段，兜底用 text（并去掉 ops 块）
export function displayText(msg) {
  if (msg.displayText !== undefined) return msg.displayText;
  return (msg.text || "").replace(OPS_RE, "").trim();
}

export function msgParts(msg) {
  const text = displayText(msg) || "";
  if (!text) return [];
  const parts = [];
  let last = 0;
  CODE_FENCE_RE.lastIndex = 0;
  let hit;
  while ((hit = CODE_FENCE_RE.exec(text)) !== null) {
    const before = text.slice(last, hit.index).replace(/^\n+|\n+$/g, "");
    if (before) parts.push({ kind: "text", text: before });
    parts.push({
      kind: "code",
      lang: (hit[1] || "").trim().slice(0, 16),
      text: hit[2].replace(/\n$/, ""),
    });
    last = hit.index + hit[0].length;
  }
  let rest = text.slice(last);
  // 流式期间围栏还没闭合：先把后半段当代码块显示，
  // 否则会先铺成普通文字、等 ``` 落下来再整块跳成代码块
  const open = rest.lastIndexOf("```");
  if (open >= 0) {
    const head = rest.slice(0, open).replace(/^\n+|\n+$/g, "");
    if (head) parts.push({ kind: "text", text: head });
    const after = rest.slice(open + 3);
    const nl = after.indexOf("\n");
    parts.push({
      kind: "code",
      lang: (nl >= 0 ? after.slice(0, nl) : after).trim().slice(0, 16),
      text: nl >= 0 ? after.slice(nl + 1) : "",
    });
  } else {
    rest = rest.replace(/^\n+|\n+$/g, "");
    if (rest) parts.push({ kind: "text", text: rest });
  }
  return parts;
}

// 复制：navigator.clipboard 只在 secure context 存在，
// 用 http://192.168.x.x:8188 打开 ComfyUI 时是 undefined，得退回隐藏 textarea
export async function copyText(value) {
  const text = String(value || "");
  if (!text) return false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* 权限被拒 / 非安全上下文：走下面的兜底 */
  }
  const el = document.createElement("textarea");
  el.value = text;
  el.setAttribute("readonly", "");
  el.style.cssText = "position:fixed;top:-1000px;left:-1000px;opacity:0;";
  document.body.appendChild(el);
  el.select();
  el.setSelectionRange(0, text.length);
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  el.remove();
  return ok;
}

// 消息时间：今天只显示时分；昨天 / 更早补上日期，
// 免得跨天的长对话里一串 17:05 分不清是哪天
export function formatTime(ts) {
  const n = Number(ts) || 0;
  if (!n) return "";
  const date = new Date(n);
  if (Number.isNaN(date.getTime())) return "";
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  const today = new Date();
  const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOfDay(today) - startOfDay(date)) / 86400000);
  if (days === 0) return `${hh}:${mm}`;
  if (days === 1) return `昨天 ${hh}:${mm}`;
  if (date.getFullYear() === today.getFullYear()) return `${date.getMonth() + 1}/${date.getDate()} ${hh}:${mm}`;
  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()} ${hh}:${mm}`;
}

// 文本卡片的第二行：TXT · 128 行 · 15.6 KB
// 刷新后读回来的卡片只有正文没有 lines / size，这里按正文兜底算一遍
export function textMeta(f) {
  const body = typeof f.text === "string" ? f.text : "";
  const lines = Number(f.lines) || (body ? body.split("\n").length : 0);
  const size = Number(f.size) || (body ? new Blob([body]).size : 0);
  return `TXT · ${lines} 行 · ${fmtBytes(size)}`;
}

// 气泡里没有任何内容时整块不渲染：只挂了生成产物的助手消息不该留一个空框
export function hasBubble(msg) {
  return !!(
    msg.streaming ||
    displayText(msg) ||
    (msg.images && msg.images.length) ||
    (msg.files && msg.files.length) ||
    (msg.process && msg.process.length) ||
    // 正在等用户回答的提问：那条消息必须渲染出来，否则面板没地方挂
    msg.askOp
  );
}
