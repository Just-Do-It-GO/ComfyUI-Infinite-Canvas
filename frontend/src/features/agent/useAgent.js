/**
 * AI 助手的多会话状态：会话列表、当前会话消息、流式请求句柄都在模块级，
 * 面板关闭再打开时状态还在（刷新页面从后端重新加载会话列表）。
 */
import { ref } from "vue";
import { toast } from "../../shared/useToast.js";
import {
  createAgentSession,
  deleteAgentSession,
  fetchAgentConfig,
  fetchAgentSession,
  fetchAgentSessions,
  fetchSkillDetail as fetchSkillDetailApi,
  fetchSkillFile as fetchSkillFileApi,
  fetchSkills,
  removeSkillItem,
  saveSkill as saveSkillApi,
  updateAgentSession,
} from "./api.js";

export const sessions = ref([]); // [{id, name, updated, count}]
export const currentId = ref(""); // 当前会话 id，空串表示还没建
export const messages = ref([]); // 当前会话的消息 [{role, text, images?, error?, results?}]
export const streaming = ref(false);
export const loaded = ref(false);
// 输入区状态也放模块级：面板是 v-if 挂载的，收起再打开组件会重建，
// 放在组件里的话「打字打到一半收一下面板」草稿和待发附件就没了。
// 草稿属于当前这条对话，所以切换 / 新建会话时清空（clearComposer）。
export const draft = ref("");
// 待发送附件：[{ id, kind: image|video|audio|text, name, url, dataUrl?, ref?, text?, size?, lines? }]
// 图片走 data URL（随消息发给视觉模型）；视频 / 音频先传到 ComfyUI 的 input 目录，
// 消息里只留 {filename, subfolder, type} 引用，避免把几十 MB 的 base64 塞进对话；
// text 是粘贴进来的长文本，正文随消息发出去，刷新后靠会话里存的那份还原
export const pendingFiles = ref([]);
// 最近一次请求的上下文用量（后端每轮推一次）：{ prompt, limit, parts: {system, tools, messages} }
export const usage = ref(null);

// ------------------------------------------------------------ 模型配置（多连接）
// 一个连接 = 一套 base_url / api_key，下挂多个模型名；对话框下方切换，
// 选择结果按会话记住（刷新页面 / 切会话都能恢复）
export const providers = ref([]); // [{id, name, base_url, api_key, models, ...}]
export const agentDefault = ref({ provider: "", model: "" });
export const currentProvider = ref("");
export const currentModel = ref("");
// 思考强度：连接里配的可选值之一（"default" 表示不传参数，走上游默认）
export const currentThinking = ref("");

// ------------------------------------------------------------ 技能（skill）
// 技能是知识包：勾上的几个这一轮把正文整段塞进 system，没勾的只出现在
// 「其他可用技能」清单里，模型需要时用 load_skill 按需读。
// 它不影响能用哪些工具——那是会话的事，不该由一份说明书决定
export const skills = ref([]); // [{id, name, description}]

// 当前会话里被服务商内容审核拒过的图（"uid#序号"），随会话一起落盘。
//
// 阿里云的 data_inspection_failed 是整次请求被拒：只要历史里还带着那张图，
// 之后每一句提问都会失败（实测把整条对话卡死）。后端按它摘掉这些图，
// 这里再存一份随会话走——后端进程重启后内存记录就没了，重新加载会话
// 时从这份恢复，用户不至于又被同一张图卡死。
export const imagesDenied = ref([]);

// 会话写入版本：后端每次落盘 +1，前端带着自己读到的版本保存。
// 版本对不上说明另一个标签页改过这条会话，后端会把对方独有的消息并回来，
// 不再整份覆盖（见 routes/agent.py 的 save_session）
export const currentRevision = ref(0);

// 消息 uid：多标签页合并时按它对齐。首次落盘 / 读回时补上，
// 不用 crypto.randomUUID（旧浏览器 / 非 https 下不一定有）
let uidSeq = 0;
export function nextUid() {
  uidSeq += 1;
  return `m${Date.now().toString(36)}${uidSeq.toString(36)}`;
}

function compactArgs(args) {
  if (!args || typeof args !== "object") return undefined;
  const out = {};
  for (const [key, value] of Object.entries(args).slice(0, 8)) {
    // 结构化参数（canvas_ops 的 ops、generate 的 params）以前直接丢掉，
    // 结果排障时看不到模型到底提交了什么坐标 / 操作——后端虽然写了压缩存储的逻辑，
    // 但数据在落盘之前就没了，永远走不到那儿。
    // 2026-12-22 实测：canvas_ops 的 args 全是 {}，没法确认 move 用的是绝对坐标还是偏移。
    if (value && typeof value === "object") {
      try {
        const packed = JSON.stringify(value);
        out[key] = packed.length > 800 ? `${packed.slice(0, 800)}…` : packed;
      } catch {
        /* 存不下就跳过，别让一条参数把整次保存搞挂 */
      }
      continue;
    }
    out[key] = String(value ?? "").slice(0, 100);
  }
  return Object.keys(out).length ? out : undefined;
}

/** 过程流 -> 落盘用的工具轨迹：只留名字 / 状态 / 关键参数 */
export function traceFromProcess(process) {
  return (process || [])
    .filter((item) => item && item.kind === "tool" && item.name)
    .slice(-12)
    .map((item) => ({
      name: item.name,
      state: item.state || "",
      args: compactArgs(item.args),
      error: item.error || "",
      // 生成任务的 id：刷新 / 断网后这一轮拿不到 tool_done，产物就「丢」了。
      // 存下来，下次打开会话靠它回 /prompts/{id} 把产物补回来（见 AgentPanel）
      ...(item.promptId ? { promptId: item.promptId } : {}),
      // 提交时的参数明细：断线补回的产物也要能点开「明细」核对提示词 / 种子
      ...(item.detail ? { detail: item.detail } : {}),
      // 执行结果的一句话摘要：不存的话刷新后卡片只剩工具名、结果栏空空，
      // 用户不知道刚才到底做成没做成。完整返回内容（detail 那种）仍然不存
      ...(item.result && item.result.message
        ? { message: String(item.result.message).slice(0, 200) }
        : {}),
    }));
}

/** 落盘的轨迹 -> 过程流：刷新后至少能看到上一轮做过哪些操作 */
export function processFromTrace(trace) {
  return (trace || [])
    .filter((step) => step && step.name)
    .map((step, index) => ({
      kind: "tool",
      id: `trace-${index}`,
      name: step.name,
      args: step.args || {},
      // 落盘时还停在「进行中」= 那一轮被打断了（刷新 / 断网），工具根本没来得及
      // 回报结果，不能算完成。收成「已跳过」；带着任务 id 的那种还能靠 id 把产物补回来
      state:
        step.state === "failed"
          ? "failed"
          : step.state === "skipped" || step.state === "running"
            ? "skipped"
            : "done",
      error: step.error || "",
      // 任务 id 跟着回来：状态是「已跳过 / 失败」但 id 还在的，说明这一轮是
      // 断线掉的，ComfyUI 那边可能已经跑完，产物还能取回来
      promptId: step.promptId || "",
      // 明细跟着回来：补产物时拿它建结果卡，否则「明细」按钮整块消失
      detail: step.detail || null,
      // 结果摘要：刷新后卡片要能显示「已建 9 个节点」，否则只剩一个空的结果栏
      result: step.message ? { ok: true, message: step.message } : null,
      text: "",
    }));
}

/**
 * 落盘消息会用到的全部字段名。
 *
 * 存在意义：后端 routes/agent/sessions.py 是白名单式清洗——只认它列出的字段，
 * 其余静默丢弃。往消息里加新字段却忘了同步后端，「功能没生效」时完全没有提示
 * （detail 就这么丢过一次）。scripts/test_agent.py 会把这个清单和后端白名单比对，
 * 少了一个就断言失败。**加字段时记得两边一起改。**
 */
export const MESSAGE_FIELDS = [
  "role",
  // 正文里代码块的折叠状态：{"段号": bool}，见 MessageItem.vue 的 isCodeOpen
  "codeOpen",
  "text",
  "images",
  "files",
  "results",
  "trace",
  "model",
  // 这一轮展开了哪几个技能（输入框里勾的）：用户消息气泡里要能回看
  "skills",
  "ts",
  "uid",
  "error",
];

/** 产物（results[]）里落盘的字段名，同上 */
export const RESULT_FIELDS = ["label", "workflow", "refs", "texts", "detail", "textOpen"];

/**
 * 把后端合并进来的「另一个标签页的消息」插回本地列表。
 * 不插回去的话，下一次保存（版本已经是最新的）会把这些消息又冲掉。
 */
function insertServerMessages(added) {
  if (!Array.isArray(added) || !added.length) return;
  const have = new Set(messages.value.map((item) => item.uid).filter(Boolean));
  for (const raw of added) {
    if (!raw || !raw.uid || have.has(raw.uid)) continue;
    const item = {
      role: raw.role,
      text: raw.text || "",
      images: raw.images || [],
      error: !!raw.error,
      uid: raw.uid,
      ts: Number(raw.ts) || 0,
      model: raw.model || "",
      // 这一轮展开了哪几个技能（老会话只有单个 skill，兜底按一个读）
      skills: Array.isArray(raw.skills) ? raw.skills : raw.skill ? [raw.skill] : [],
    };
    if (raw.trace && raw.trace.length) item.process = processFromTrace(raw.trace);
    if (raw.files && raw.files.length) item.files = raw.files;
    if (raw.results && raw.results.length) item.results = resultsFromRefs(raw.results);
    // 按时间插回：另一条标签页的消息可能比本地最后一条还早
    const stamp = item.ts;
    let pos = messages.value.length;
    if (stamp) {
      for (let i = 0; i < messages.value.length; i += 1) {
        const current = Number(messages.value[i].ts) || 0;
        if (current > stamp) {
          pos = i;
          break;
        }
      }
    } else {
      pos = 0;
    }
    messages.value.splice(pos, 0, item);
    have.add(item.uid);
  }
}

export function skillById(id) {
  return skills.value.find((item) => item.id === id) || null;
}

// 历史消息里记的技能 id：技能后来被删了就直接显示 id，
// 不能显示成空——那会让一条挂了三个技能的消息看起来什么都没挂
export function skillLabel(id) {
  const item = skillById(id);
  return item ? item.name : String(id || "");
}

export async function loadSkills() {
  try {
    const data = await fetchSkills();
    skills.value = data?.skills || [];
    // 勾着的技能可能被删了：残留的 id 会让请求带上后端认不出的技能
    pruneActiveSkills();
  } catch {
    /* 服务未就绪时静默 */
  }
}

// 本轮展开的技能：勾上就一直生效（不是只发一次），做同一件事的几轮里不用反复去勾。
// 跟着会话走——切回某条对话时恢复当时勾的那几个
export const activeSkills = ref([]);
// 和后端 _pick_skills 的上限对齐：再多 system 会明显变长
export const MAX_ACTIVE_SKILLS = 8;

/** 加入 / 移出本轮展开的技能 */
export function toggleActiveSkill(id) {
  const item = skillById(id);
  if (!item) return null;
  const at = activeSkills.value.indexOf(id);
  if (at >= 0) {
    activeSkills.value = activeSkills.value.filter((value) => value !== id);
    // 勾选是会话设置：立刻落盘，别等下一次发消息才记住
    flushMessages();
    return null;
  }
  if (activeSkills.value.length >= MAX_ACTIVE_SKILLS) return "max";
  activeSkills.value = [...activeSkills.value, id];
  flushMessages();
  return item;
}

/** 技能被删掉之后把残留的 id 摘掉，否则请求里会带着后端认不出的技能 */
export function pruneActiveSkills() {
  const alive = new Set(skills.value.map((item) => item.id));
  activeSkills.value = activeSkills.value.filter((id) => alive.has(id));
}

/** 管理界面用：读某个技能的正文和文件清单 */
export async function fetchSkillDetail(id) {
  return fetchSkillDetailApi(id);
}

/** 详情面板里点开单个文件看内容 */
export async function fetchSkillFile(id, path) {
  return fetchSkillFileApi(id, path);
}

/** 改已装技能的名字 */
export async function saveSkill(id, { name = "" } = {}) {
  const data = await saveSkillApi(id, { name });
  await loadSkills();
  return data.skill;
}

/** 删除已装技能：它正被勾着的话，摘掉并落盘 */
export async function removeSkill(id) {
  await removeSkillItem(id);
  const wasActive = activeSkills.value.includes(id);
  await loadSkills();
  if (wasActive) flushMessages();
  return true;
}

export function providerById(id) {
  return providers.value.find((item) => item.id === id) || null;
}

export function thinkingValues(providerId) {
  const provider = providerById(providerId);
  return (provider && provider.thinking_values) || [];
}

/** 当前模型是否开了思考（连接里的 thinking_models 决定） */
export function thinkingEnabled(providerId = currentProvider.value, model = currentModel.value) {
  const provider = providerById(providerId);
  return !!provider && (provider.thinking_models || []).includes(model);
}

/** 思考强度必须落在连接定义的可选值里，否则退回默认值，避免存了个发不出去的脏值 */
export function normalizeThinking(providerId, value) {
  const provider = providerById(providerId);
  const values = (provider && provider.thinking_values) || [];
  const fallback = (provider && provider.thinking_default) || values[0] || "";
  return values.includes(value) ? value : fallback;
}

/** 某个连接的「默认模型」：设置里指定过就用指定的，否则用列表第一个 */
export function modelOf(providerId) {
  const provider = providerById(providerId);
  const models = (provider && provider.models) || [];
  if (!models.length) return "";
  if (agentDefault.value.provider === providerId && models.includes(agentDefault.value.model)) {
    return agentDefault.value.model;
  }
  return models[0];
}

/** 当前选择失效时的兜底：优先默认连接 */
function fallbackPick() {
  const preferred = providerById(agentDefault.value.provider) || providers.value[0] || null;
  if (!preferred) return { provider: "", model: "" };
  return { provider: preferred.id, model: modelOf(preferred.id) };
}

/** 拉取所有连接 + 默认模型；面板挂载和配置弹窗保存后都要刷一次 */
export async function loadAgentConfig() {
  try {
    const data = await fetchAgentConfig();
    providers.value = data?.providers || [];
    agentDefault.value = data.default || { provider: "", model: "" };
    // 当前选中的连接 / 模型被删了（在设置里删了连接）：退回默认，别留一个发不出去的选择
    const selected = providerById(currentProvider.value);
    if (!selected || !((selected.models || []).includes(currentModel.value))) {
      const pick = fallbackPick();
      currentProvider.value = pick.provider;
      currentModel.value = pick.model;
    }
    currentThinking.value = normalizeThinking(currentProvider.value, currentThinking.value);
  } catch {
    /* 服务未就绪时静默 */
  }
}

/** 切换模型：立刻记住（会话落盘），下一条消息就用新模型 */
export function setModel(providerId, model) {
  currentProvider.value = providerId;
  currentModel.value = model;
  // 换了连接就换了可选值集合：旧的思考强度可能不在新连接里，归一到默认
  currentThinking.value = normalizeThinking(providerId, currentThinking.value);
  // 用户可能切完模型就直接关面板，等到发送时再存就丢了
  flushMessages();
}

/** 切换思考强度：只影响后续消息，历史里已发的不会重跑 */
export function setThinking(value) {
  currentThinking.value = value;
  flushMessages();
}

// 用量按会话缓存到 localStorage：刷新页面内存状态就没了，不读回来的话
// 输入框那一行会从 4.6K 变成 0——看着像「刚才那轮没算」，其实是没存
const USAGE_KEY = "infinite_canvas.agent.usage.";

export function rememberUsage(value) {
  const id = currentId.value;
  if (!id || !value) return;
  try {
    localStorage.setItem(USAGE_KEY + id, JSON.stringify(value));
  } catch {
    /* 隐私模式 / 配额满：不影响本次会话内的显示 */
  }
}

export function restoreUsage(id) {
  if (!id) {
    usage.value = null;
    return;
  }
  try {
    const raw = localStorage.getItem(USAGE_KEY + id);
    usage.value = raw ? JSON.parse(raw) : null;
  } catch {
    usage.value = null;
  }
}

export function clearComposer() {
  draft.value = "";
  pendingFiles.value = [];
}
// 当前会话的历史是否已经真的从后端读回来了。
// 刷新后如果读取失败，这个标记停在 false，此时**绝不允许落盘**：
// 否则会把只有几条新消息的列表整份覆盖上去，把服务端的旧对话冲掉。
export const messagesLoaded = ref(true);

// 「用户刚点了新建对话」：currentId 空着，但这不代表「还没选会话」，而是「就要一条空对话」。
// loadSessions 里「currentId 为空就选最近一个」的逻辑必须认这个标记，否则关掉面板再打开
// （onMounted 会重新 loadSessions + switchSession）会把上一个会话灌回来，看着像新建没生效。
// 存一份到 sessionStorage：刷新页面也还是这条新对话，不然 F5 一下又回到旧会话
const FRESH_KEY = "infinite_canvas.agent.fresh";

function _readFresh() {
  try {
    return sessionStorage.getItem(FRESH_KEY) === "1";
  } catch {
    // 隐私模式 / 禁用存储时退回纯内存标记
    return false;
  }
}

export const freshSession = ref(_readFresh());

function setFresh(value) {
  freshSession.value = !!value;
  try {
    if (value) sessionStorage.setItem(FRESH_KEY, "1");
    else sessionStorage.removeItem(FRESH_KEY);
  } catch {
    /* 存不进去也不影响本次会话内的行为 */
  }
}

// ------------------------------------------------------------ 生成产物地址
// 生成只在 ComfyUI 的 output 目录里留文件，前端拿到的是 {filename, subfolder, type}：
// 原图走 /view，缩略图走后端的缩略图接口（和画布素材同一套规则）
export function viewUrlOf(ref, version = "") {
  const params = new URLSearchParams({
    filename: ref.filename || ref.name || "",
    subfolder: ref.subfolder || "",
    type: ref.type || "output",
  });
  if (version) params.set("v", String(version));
  return `/view?${params.toString()}`;
}

export function thumbUrlOf(ref, version = "") {
  const params = new URLSearchParams({
    filename: ref.filename || ref.name || "",
    subfolder: ref.subfolder || "",
    type: ref.type || "output",
    size: "640",
    tv: "2",
  });
  if (version) params.set("v", String(version));
  return `/infinite_canvas/api/library/thumb?${params.toString()}`;
}

/** 落盘的 refs -> 可渲染的产物（刷新页面 / 切会话后靠它把图还原出来） */

/** refs 里哪一条能真的渲染成画面。
 *
 * 文本产物（SaveText 落盘的 .txt）也进 refs——标题行要拿它显示文件名，
 * 但它本身没有画面：进 items 只会在正文上方多出一个写着文件名的方块。
 * 新消息（AgentPanel.makeResult）和恢复的旧消息（resultsFromRefs）都必须
 * 用这一份判断，否则只会修好其中一条路径（2026-12-20 实测：刷新后老消息
 * 仍然多出一个文件名框）。
 */
export function isRenderableRef(ref) {
  return !!ref && ["image", "video", "audio"].includes(ref.kind || "image");
}

/** refs -> items：只留能渲染的那些 */
export function itemsFromResultRefs(refs) {
  return (refs || [])
    .filter(isRenderableRef)
    .map((ref) => ({
      name: ref.name || ref.filename,
      filename: ref.filename,
      // subfolder / type 必须带上：调用方会再拿这个对象算一次 url，
      // 少一个字段就是另一条路径（视频都在 output/video/ 下，丢了 subfolder
      // 直接 404，刷新页面才正常 —— 2026-12-20 实测）
      subfolder: ref.subfolder || "",
      type: ref.type || "output",
      kind: ref.kind || "image",
      url: viewUrlOf(ref),
      thumbUrl: thumbUrlOf(ref),
    }));
}

/** 正文折叠状态归一：布尔（单段）或布尔数组（多段，每段一项）。
 *  脏值一律返回 null，表示「没存过」，由界面按长度算默认值——
 *  半真半假的数组（[true, "false"]）比没有更糟，会把收起状态错位到别的段上。 */
function foldStateOf(value) {
  if (typeof value === "boolean") return value;
  if (Array.isArray(value) && value.length && value.every((item) => typeof item === "boolean")) {
    return value.slice();
  }
  return null;
}

export function resultsFromRefs(results) {
  return (results || []).map((res) => {
    const refs = res.refs || [];
    return {
      label: res.label || res.workflow || "",
      workflow: res.workflow || "",
      refs,
      // 和 AgentPanel 的 makeResult 共用同一份过滤：文本文件不进 items
      items: itemsFromResultRefs(refs),
      texts: res.texts || [],
      detail: res.detail || null,
      // 折叠状态原样带回；没存过就不写这个字段，让 ResultGrid 按「长文默认收起」判断
      // 判 null 而不是真假：false（收起）是合法值，用 if(x) 会把「收起」当成没设置
      ...(foldStateOf(res.textOpen) !== null ? { textOpen: foldStateOf(res.textOpen) } : {}),
    };
  });
}

// 正在进行的请求：面板卸载时不中断它，重新打开还能看到流式续写
let controller = null;

// 用户主动清空了消息、但空列表还没写回服务端。
// flushMessages 平时遇到空列表直接跳过（那是「还没开始聊」），
// 只有这个标记为 true 时才把空列表 PUT 上去，否则刷新一次旧消息又回来了
let emptyDirty = false;

export function abortStream() {
  controller?.abort();
  controller = null;
}

export function setStreamController(value) {
  controller = value;
}

/** 拉会话列表；currentId 不在列表里时自动选最近更新的一个 */
export async function loadSessions() {
  try {
    const data = await fetchAgentSessions();
    sessions.value = data?.sessions || [];
    if (!currentId.value) {
      // 刚点过「新建对话」就保持空对话，不要替用户挑一个旧会话
      if (!freshSession.value) currentId.value = sessions.value[0]?.id || "";
    } else if (!sessions.value.some((s) => s.id === currentId.value)) {
      // 当前会话已经不在了（别处删掉 / 换了机器）：退回最近一个
      currentId.value = sessions.value[0]?.id || "";
      setFresh(false);
    }
    loaded.value = true;
  } catch {
    /* 服务未就绪时静默 */
  }
}

/** 切换会话：把当前消息先落盘，再拉目标会话。
 *  force=true 用于刷新后恢复：那时 loadSessions 已经把 currentId 填成同一个 id，
 *  不加这个参数会被下面的「同 id 直接返回」挡掉，结果历史一条都拉不回来。 */
export async function switchSession(id, force = false) {
  if (id === currentId.value && !force) return;
  await flushMessages();
  abortStream();
  streaming.value = false;
  currentId.value = id;
  // 每条会话各自缓存一份用量：切回来 / 刷新后接着显示上次的数
  restoreUsage(id);
  // 草稿属于「正在说的这条对话」：换到别的会话就清掉，
  // 否则下次打开面板会在另一条对话的输入框里看到上一条的草稿
  clearComposer();
  // 主动切到某条具体会话，就不再是「新建的空对话」状态
  if (id) setFresh(false);
  if (!id) {
    messages.value = [];
    messagesLoaded.value = true;
    // 新对话没有绑定过模型：回到默认连接 / 默认模型
    const pick = fallbackPick();
    currentProvider.value = pick.provider;
    currentModel.value = pick.model;
    currentThinking.value = normalizeThinking(pick.provider, "");
    activeSkills.value = [];
    return;
  }
  // 读回来之前先标成「没加载」，避免这期间发出的落盘把服务端历史冲掉
  messagesLoaded.value = false;
  try {
    const data = await fetchAgentSession(id);
    // 写入版本：保存时带回去，后端据此发现「另一个标签页也写过」
    currentRevision.value = Number(data.revision) || 0;
    // 会话绑定的模型：切回来就恢复当时用的那个，历史的模型标注也不会错。
    // 连接 / 模型后来被删掉的话，退回这个连接的默认模型
    const saved = providerById(data.provider);
    if (saved) {
      currentProvider.value = saved.id;
      currentModel.value = (saved.models || []).includes(data.model) ? data.model : modelOf(saved.id);
    } else {
      // 配置还没拉回来时 providerById 是空的：先按会话记录原样恢复，
      // 之后 loadAgentConfig 还会校验一遍（被删掉的连接会退回默认）
      const pick = fallbackPick();
      currentProvider.value = data.provider || pick.provider;
      currentModel.value = data.model || pick.model;
    }
    // 思考强度也按会话恢复；值被从配置里删掉了就归到默认值
    currentThinking.value = normalizeThinking(currentProvider.value, data.thinking || "");
    // 勾选的技能跟着会话走：切回这条对话就恢复当时勾的那几个。
    // 老会话存的是单个 skill，兜底按一个读；技能还没加载回来时先原样收下，
    // 之后 loadSkills 会 pruneActiveSkills 把失效的摘掉
    const savedSkills = Array.isArray(data.skills)
      ? data.skills
      : data.skill
        ? [data.skill]
        : [];
    const aliveSkills = savedSkills.filter((id) => !skills.value.length || skillById(id));
    activeSkills.value = aliveSkills.slice(0, MAX_ACTIVE_SKILLS);
    messages.value = (data.messages || []).map((m) => {
      const msg = {
        role: m.role,
        text: m.text || "",
        images: m.images || [],
        error: !!m.error,
        // 消息 uid：下次保存时原样带回，多标签页按它合并
        uid: m.uid || nextUid(),
        // 消息时间（毫秒时间戳）：悬停气泡时显示。老数据没有就是 0，界面上不显示
        ts: Number(m.ts) || 0,
        // 正文代码块的折叠状态，原样带回；老消息没有就交给界面按长度算默认
        ...(m.codeOpen && Object.keys(m.codeOpen).length ? { codeOpen: { ...m.codeOpen } } : {}),
        // 助手回复当时用的模型名：切换模型后历史里仍标着原来的
        model: m.model || "",
        // 这一轮展开了哪几个技能：气泡上方要能回看（老会话只有单个 skill）
        skills: Array.isArray(m.skills) ? m.skills : m.skill ? [m.skill] : [],
      };
      // 工具轨迹还原成过程流：刷新后仍能看到上一轮做过哪些操作
      if (m.trace && m.trace.length) msg.process = processFromTrace(m.trace);
      // 老版本断线时把浏览器原文「network error」拼进了正文，补产物成功后那行会一直
      // 留着，看着像还在出错。读回来时收掉这个前缀，只留后面「连接中断…」那句。
      // 只认句首 + 紧跟括号的形态，模型自己说的内容一个字不动
      msg.text = msg.text.replace(
        /^\s*(?:network error|failed to fetch|load failed)\s*(?=（)/i,
        ""
      );
      // 生成产物只存了 refs，这里重新拼出 /view 地址
      if (m.results && m.results.length) msg.results = resultsFromRefs(m.results);
      // 附件只存了引用 / 正文，原样带回来（缩略图 / 文件名 / 行数体积都靠它渲染）
      if (m.files && m.files.length) msg.files = m.files;
      return msg;
    });
    // 被审核拒过的图跟着会话恢复（后端也有一份内存记录，两边取并集）
    imagesDenied.value = Array.isArray(data.images_denied) ? data.images_denied.slice() : [];
    messagesLoaded.value = true;
  } catch {
    messages.value = [];
    imagesDenied.value = [];
    // 读取失败就保持 false：宁可这次不落盘，也不能覆盖掉服务端的记录
    messagesLoaded.value = false;
  }
}

/** 新建会话（不立即落盘，发第一条消息时才建） */
export function newSession() {
  // 先把当前对话存掉再清空：直接清会把刚聊完、还没落盘的那几轮丢掉。
  // flushMessages 在第一个 await 之前就同步取好了要存的内容，所以这里不 await 也不会存错
  flushMessages();
  abortStream();
  streaming.value = false;
  currentId.value = "";
  messages.value = [];
  usage.value = null;
  // 新会话还没落盘，服务端版本从 0 起算
  currentRevision.value = 0;
  clearComposer();
  // 新会话按设置里的默认模型开，不继承上一条对话的选择
  const pick = fallbackPick();
  currentProvider.value = pick.provider;
  currentModel.value = pick.model;
  currentThinking.value = normalizeThinking(pick.provider, "");
  // 新会话不继承上一条对话勾的技能：技能是「这条对话要不要展开某份知识」
  activeSkills.value = [];
  // 新会话没有被拒过的图：那份记录属于上一条对话
  imagesDenied.value = [];
  // 新会话本来就是空的，落盘覆盖是正常行为
  messagesLoaded.value = true;
  // 打上标记：接下来 loadSessions（关面板重开 / 刷新）不许自动选中旧会话
  setFresh(true);
}

/** 弹窗里新建对话：名字要立刻落盘，否则刷新后又回默认。
 *  建不出来就退回「发第一条消息时再建」，至少不挡用户说话。 */
export async function createSession({ name = "" } = {}) {
  newSession();
  try {
    const data = await createAgentSession({ name: name || "新对话" });
    if (!data || !data.id) return;
    currentId.value = data.id;
    currentRevision.value = Number(data.revision) || 0;
    setFresh(false);
    await loadSessions();
  } catch {
    /* 服务未就绪：先聊，发第一条消息时会自动建 */
  }
}

/** 改会话名：只 PUT 名字，后端走部分更新（不动消息） */
export async function renameSession(id, name) {
  const item = sessions.value.find((s) => s.id === id);
  const previous = item?.name;
  if (item) item.name = name;
  try {
    const saved = await updateAgentSession(id, { name });
    // 局部更新也会让服务端 revision +1：跟上，别让下一次消息保存白跑一次合并
    if (saved && saved.revision !== undefined && id === currentId.value) {
      currentRevision.value = Number(saved.revision) || 0;
    }
    toast(`已改名为「${name}」`);
  } catch {
    // 落盘失败就退回原名，别让界面显示一个服务端没有的名字
    if (item && previous !== undefined) item.name = previous;
    toast.error("改名失败，请重试");
  }
}

/** 删除会话并切走 */
export async function removeSession(id) {
  // 名字要在删之前取：删完 sessions 里就没这条了
  const name = sessions.value.find((s) => s.id === id)?.name || "对话";
  let ok = true;
  try {
    await deleteAgentSession(id);
  } catch {
    ok = false;
    /* 删不掉也照删本地 */
  }
  if (!ok) toast.error("服务端没删掉，本地已移除");
  sessions.value = sessions.value.filter((s) => s.id !== id);
  try {
    localStorage.removeItem(USAGE_KEY + id);
  } catch {
    /* 删不掉缓存不影响删除本身 */
  }
  if (currentId.value === id) {
    // 先清空再切：switchSession 里「id 与当前相同就返回」的判断会让删除后
    // 停在已删会话的消息上，看着像删不掉
    currentId.value = "";
    // 消息也要清：switchSession 开头会 flushMessages()，那时 messages 里还是
    // 刚删掉那个会话的内容，会 POST 出一个新会话把删掉的对话又存回去（删完又复活）
    messages.value = [];
    const next = sessions.value[0]?.id || "";
    if (next) {
      await switchSession(next);
    } else {
      messagesLoaded.value = true;
      setFresh(false);
    }
  }
  toast(`已删除「${name}」`);
}

/** 当前消息落盘：没有 id 就先建会话 */
export async function flushMessages() {
  // 历史没读回来就落盘 = 用残缺列表覆盖服务端记录，直接跳过
  if (!messagesLoaded.value) return;
  // 空列表通常代表「还没开始聊」，没什么可存；
  // 但用户主动清空（clearMessages）时要把空列表写回去，否则刷新时服务端那份旧记录会把消息顶回来。
  // 没有 currentId 就更不用管：清空前本来就没往服务端存过东西，别凭空建一个空会话
  if (!messages.value.length && !(emptyDirty && currentId.value)) return;
  const body = {
    // 会话记住当前连接 / 模型 / 思考强度：换设备或刷新后仍接着上次的选择
    provider: currentProvider.value,
    model: currentModel.value,
    thinking: currentThinking.value,
    // 勾选的技能：切回来时恢复（不落盘的话刷新就一个都不展开了）
    skills: activeSkills.value.slice(),
    // 前端读到的服务端版本：对不上 = 别的标签页也写过，后端会先合并
    base_revision: currentRevision.value,
    // 被审核拒过的图（uid#序号）：跟着会话存，刷新 / 后端重启都还记得
    images_denied: imagesDenied.value.slice(),
    messages: messages.value
      // 只有生成产物、正文为空的消息也要存：否则刷新一下图就没了
      .filter(
        (m) =>
          m.text ||
          (m.images && m.images.length) ||
          (m.files && m.files.length) ||
          (m.results && m.results.length) ||
          // 刚提交生成、还没等到结果的消息：正文是空的，但过程条目里已经有任务 id。
          // 这条必须留住——刷新 / 断网后全靠它把产物捞回来，丢掉就真找不回了
          (m.process || []).some((item) => item && item.promptId)
      )
      .map((m) => {
        // 老消息 / 刚产生的消息都没有 uid：落盘前补一个，下次保存时按它合并
        if (!m.uid) m.uid = nextUid();
        const item = {
          role: m.role,
          text: m.text,
          images: m.images,
          error: m.error,
          uid: m.uid,
        };
        // 消息时间（毫秒）：悬停气泡时显示。老消息没有 ts 就不写这个字段
        const ts = Number(m.ts) || 0;
        if (ts > 0) item.ts = ts;
        // 附件落盘：视频 / 音频只存引用（文件名 + kind + {filename, subfolder, type}）；
        // 粘贴的长文本没有文件实体，正文得一起存，否则刷新后卡片还在、内容丢了
        if (m.files && m.files.length) {
          item.files = m.files.map((f) =>
            f.kind === "text"
              ? {
                  name: f.name || "",
                  kind: "text",
                  size: Number(f.size) || 0,
                  lines: Number(f.lines) || 0,
                  text: f.text || "",
                }
              : {
                  name: f.name || "",
                  kind: f.kind || "",
                  ref: f.ref || null,
                }
          );
        }
        if (m.results && m.results.length) {
          // 只存 refs：url / thumbUrl 是运行时字段，刷新后按 refs 重建
          item.results = m.results.map((res) => ({
            label: res.label || res.workflow || "",
            workflow: res.workflow || "",
            refs: res.refs || [],
            texts: res.texts || [],
            // 实际提交的参数明细（生成时后端回传），刷新后还要能点开核对
            ...(res.detail ? { detail: res.detail } : {}),
            // 正文折叠状态：用户手动点过才存（单段是布尔，多段是逐段的布尔数组），
            // 刷新后保持收起 / 展开的样子
            // 判 null 而不是真假：false（收起）是合法值，用 if(x) 会把「收起」当成没设置
            ...(foldStateOf(res.textOpen) !== null
              ? { textOpen: foldStateOf(res.textOpen) }
              : {}),
          }));
        }
        // 正文代码块的折叠状态：用户点过箭头才存，刷新后保持收起 / 展开的样子
        if (m.codeOpen && Object.keys(m.codeOpen).length) item.codeOpen = { ...m.codeOpen };
        // 助手回复用的模型：切换模型后历史里仍要标出当时是哪个答的
        if (m.role === "assistant" && m.model) item.model = m.model;
        // 这一轮展开了哪几个技能：用户消息上记一份，刷新后气泡上方还能回看
        if (m.skills && m.skills.length) item.skills = m.skills.slice();
        // 工具轨迹：下一轮请求会把它压成一句话回填给模型（见 _trace_note）
        if (m.role === "assistant") {
          const trace = traceFromProcess(m.process);
          if (trace.length) item.trace = trace;
        }
        return item;
      }),
  };
  try {
    let id = currentId.value;
    if (!id) {
      const created = await createAgentSession();
      id = created?.id;
      if (!id) return;
      currentId.value = id;
      currentRevision.value = Number(created.revision) || 0;
      // 流式期间 currentId 还是空的，用量没处存；会话一建出来就补上
      rememberUsage(usage.value);
      // 新会话已经在服务端建好了，不再是「空对话」状态
      setFresh(false);
    }
    // 新会话刚建出来时，body 里的 base_revision 还是建会话之前的 0：
    // 改成刚拿到的版本，否则第一次保存会白走一次「冲突合并」
    body.base_revision = currentRevision.value;
    const saved = await updateAgentSession(id, body);
    // 后端合并过别的标签页的消息时，版本会跳到最新：跟上，否则下一次保存还会走合并。
    // 期间用户可能已切走 / 新建会话，别把旧会话的版本写到新会话上
    if (saved && saved.revision !== undefined && id === currentId.value) {
      currentRevision.value = Number(saved.revision) || 0;
      insertServerMessages(saved.added);
    }
    // 空列表已经写回去了，下次不必再为「清空」跑一趟
    emptyDirty = false;
    await loadSessions();
  } catch {
    /* 落盘失败不打断对话 */
  }
}

export function clearMessages() {
  abortStream();
  messages.value = [];
  clearComposer();
  // 标记「这次空列表是用户主动清空的」，让 flushMessages 别把它当成「还没开始聊」跳过
  emptyDirty = true;
  flushMessages();
}