/**
 * 写类工具的执行：把后端下发的工具调用落到画布上，再把结果回传给挂起的工具循环。
 *
 * 这些函数都要用画布（graph），所以收成一个 composable。组件里调用时自己 inject 一次即可，
 * 状态都在 useAgent / useGraph 里，各自持有一份不会打架。
 */
import { inject } from "vue";
import { toast } from "../../shared/useToast.js";
import { fetchAssets } from "../library/api.js";
import { loadWorkflowFields } from "../../shared/useWorkflowFields.js";
import {
  parseAspect, planCreationSlots, planLayout, sizeForAspect, zoneOf, zoneOfContent, zoneOfNode,
} from "../canvas/graph/tidyLayout.js";
import { fetchAgentConfig, reportToolResult, saveAgentConfig, stopAgent } from "./api.js";

export function useAgentTools() {
  const graph = inject("canvasGraph");

// 名字匹配用的归一化：去掉所有空白和零宽字符，再忽略大小写。
// 布尔参数：模型经常把 true / false 写成字符串（trace 里实测到 dry_run: "true"）。
// 直接用 if (args.x) 判断的话，"false" 是非空字符串、恒为真——
// 「演练一下」变成真执行、「只停一个、下游照跑」变成连坐全停。
// 字符串只在明确是 "false" / "0" / "no" / "" 时才算假。
function asBool(value, fallback = false) {
  if (value === undefined || value === null) return fallback;
  if (typeof value === "boolean") return value;
  if (typeof value === "number") return value !== 0;
  const text = String(value).trim().toLowerCase();
  if (!text) return fallback;
  return !["false", "0", "no", "off", "null", "undefined"].includes(text);
}

// 清单里看着一模一样的「节点1」，实际可能带了个不可见字符或行尾空格，
// 严格相等就会「列表里有、按名字却找不到」
const INVISIBLE_RE = /[\s\u200b-\u200f\u2028\u2029\ufeff]/g;
function normTitle(value) {
  return String(value || "")
    .replace(INVISIBLE_RE, "")
    // 模型常把说明一起抄进名字：B [workflow]、B（类型: workflow）、「B」，统一剥掉
    .replace(/[「」『』"'`]/g, "")
    .replace(/[\[(（][^\])）]*[\])）]/g, "")
    .replace(/[\]:：]+$/, "")
    .toLowerCase();
}

// 删除专用：只接受归一化后完全相等，不做前缀 / 包含匹配。
// 删节点不可撤销，名字差一个字就可能删错另一个节点。
//
// 返回 **所有** 同名节点，不只第一个：
//   以前这里先试 graph.findNodeByTitle，它重名时返回第一个，
//   于是下面的「同名多个」判断根本执行不到——重名保护形同虚设，
//   而且按名字删永远只能删掉每个名字下的一个（画布上 55 个节点重名成 5 个名字，
//   一轮最多删 5 个，模型得跑十一轮，2026-12-21 真实反馈）。
function exactNode(title) {
  const wanted = String(title || "").trim();
  if (!wanted) return { nodes: [], reason: "节点名为空" };
  const key = normTitle(wanted);
  if (!key) return { nodes: [], reason: "节点名为空" };

  // 先看归一化后的精确匹配。store 里刚建好、还没同步到 v-model 的节点
  // 只有 findNodeByTitle 找得到，所以它作为补充并进结果里
  const list = graph?.nodes?.value || [];
  const hits = list.filter((n) => normTitle(n.data?.title) === key);
  if (typeof graph?.findNodeByTitle === "function") {
    const hit = graph.findNodeByTitle(wanted);
    if (hit && !hits.some((n) => n.id === hit.id)) hits.push(hit);
  }
  if (!hits.length) return { nodes: [], reason: "" };
  return { nodes: hits, reason: "" };
}

// 确认卡上显示「实际要删的是哪一个」：模型给的名字可能只是前缀或带了说明
function resolveNodeTitle(title) {
  return exactNode(title).nodes?.[0]?.data?.title || "";
}

// 批量删除的准备：把模型给的节点名解析成真实节点，并统计「删了会损失什么」。
// 为什么不逐个弹窗：删十个节点弹十次确认，用户只会一路点下去——
// 走过场式的确认比没有确认更危险，它给了「我问过了」的假安全感。
// 这里攒成一个集合，由上层一次性问。
function collectDeleteTargets(titles) {
  const found = [];
  const missing = [];
  const seen = new Set();
  for (const raw of titles || []) {
    const hit = exactNode(raw);
    if (!hit.nodes?.length) {
      // 找不到：如实报出来，不要静默跳过（用户可能以为删了）
      missing.push({ title: String(raw || ""), reason: hit.reason || "画布上没有这个节点" });
      continue;
    }
    // 同名多个时全部收进来：按名字删不到具体哪一个，而用户要的通常是
    // 「这些同名的都清掉」。弹窗里会写清楚「某个名字有 N 个」，
    // 不会让人以为只删一个
    for (const node of hit.nodes) {
      if (seen.has(node.id)) continue;
      seen.add(node.id);
      found.push(node);
    }
  }
  // 统计：有产物的删了就找不回来，有连线的说明结构复杂——这两条是真正要在
  // 确认面板上说清的。节点上百个时逐个列名字没人读得完，量级才是有效信息
  const media = found.filter((n) => (n.data?.media || []).length > 0).length;
  const links = found.filter((n) =>
    (graph?.edges?.value || []).some((e) => e.source === n.id || e.target === n.id)
  ).length;
  // 重名情况要说出来：用户以为「删『节点1』」是删一个，实际会删掉 11 个
  const byName = new Map();
  for (const n of found) {
    const t = n.data?.title || n.id;
    byName.set(t, (byName.get(t) || 0) + 1);
  }
  const duplicated = [...byName.entries()]
    .filter(([, count]) => count > 1)
    .map(([title, count]) => ({ title, count }));
  return { nodes: found, missing, media, links, duplicated };
}

function findNodeByTitle(title) {
  const wanted = String(title || "").trim();
  if (!wanted) return null;

  // 1. 精确：store 里刚建好、还没同步到 v-model 的节点也能命中
  if (typeof graph?.findNodeByTitle === "function") {
    const hit = graph.findNodeByTitle(wanted);
    if (hit) return hit;
  }

  // 2. 归一化后相等；3. 唯一前缀（模型常把标题截断成半截）
  const list = graph?.nodes?.value || [];
  const key = normTitle(wanted);
  if (!key) return null;
  const exact = list.filter((n) => normTitle(n.data?.title) === key);
  if (exact.length === 1) return exact[0];
  if (exact.length > 1) return exact[0];
  const prefixed = list.filter((n) => normTitle(n.data?.title).startsWith(key));
  return prefixed.length === 1 ? prefixed[0] : null;
}

// 找不到节点时把画布上真实的节点名带上：模型下一轮就能改对名字，
// 不用拿着一个不存在的名字反复重试（界面上也不再只有一句「找不到」）
function nodeNotFound(title) {
  const names = (graph?.nodes?.value || [])
    .slice(0, 20)
    .map((n) => n.data?.title)
    .filter(Boolean);
  const hint = names.length ? `，当前画布上有：${names.map((n) => `「${n}」`).join("、")}` : "，当前画布上没有节点";
  return new Error(`找不到节点「${title}」${hint}`);
}

// 按文件名从素材库取回 File 对象（input / output 都找）
// 在素材库里按文件名找一份素材，返回它的引用（不下载文件本身）。
//
// 以前这里会把整个文件从 /view 拉下来构造 File，再交给 appendMedia——
// 那等于：从服务器下载一遍 → 再 postMedia 上传回去一遍。
// 文件本来就在服务器的 output/ 里，绕浏览器一整圈纯属浪费，
// 几十 MB 的音频 / 视频尤其明显。
// 而且 /view 对 .flac 这类文件经常不给有效 Content-Type，
// 画布按 MIME 前缀判断素材归属时就认不出，文件被静默丢掉
//（2026-12-21 真实翻车：音频挂不上画布）。
// 现在只取引用：itemsFromRefs 按扩展名判断类型，既不上传也不依赖 MIME。
// 纯文本素材：放上画布时应该是**文本节点**，不是素材节点。
// 后端把 txt / md / csv / log 单独归成 text 一档（core/library.py 的 _TEXT_EXTS），
// 画布这边也有专门的文本节点（type: "text"，只装正文、不绑工作流）。
const TEXT_FILE_RE = /\.(txt|md|csv|log)$/i;

async function findAssetRef(filename) {
  for (const scope of ["input", "output"]) {
    const params = new URLSearchParams({ type: scope, q: filename, limit: "10" });
    const data = await fetchAssets(params).catch(() => null);
    const hit = (data?.files || []).find((a) => a.filename === filename);
    if (!hit) continue;
    return {
      filename: hit.filename,
      subfolder: hit.subfolder || "",
      type: hit.type || scope,
    };
  }
  return null;
}

// 找出「续写开关」字段。
// 线上 MiniMax_H3_Ref 的字段是 {type:"switch", label:"续写开关"}——
// 旧正则只认「参考视频 / 参考 / reference / video」，四个字一个都没命中，
// 于是自动补齐静默跳过，链搭了开关却是关的，第 2 段成了独立开头
//（2026-12-21 真实翻车，证据是导出的真实字段表）。
// 这里按「续写 / 参考视频 / 接力 / 上一段」这类语义名匹配，
// 再兜一层：视频工作流里唯一的 switch 也认为是续写开关
const CONTINUATION_RE = /续写|接续|延续|参考视频|上一段|前一段|continue|continuation|reference|re[-_ ]?video/i;


function pickContinuationSwitch(fields, workflow) {
  const switches = (fields || []).filter((f) => f.type === "switch");
  if (!switches.length) return null;
  const named = switches.find((f) => CONTINUATION_RE.test(`${f.label || ""} ${f.key || ""}`));
  if (named) return named;
  // 名字兜不住时：视频工作流只有一个开关，那它只能管续写
  if (switches.length === 1 && /video|视频|h3|minimax/i.test(String(workflow || ""))) {
    return switches[0];
  }
  return null;
}

// 把模型给的值对齐到字段的真实取值：下拉框必须是选项原文。
// 模型常把「16:9 (Widescreen)」写成「16:9」，写进参数后提交时会被 ComfyUI 校验拒掉，
// 而且报错里看不出是哪个字段，所以在写入前先宽松匹配一次，匹配不上直接报错。
// 「这个工作流的提示词字段是哪个」——后端约定 textarea / text 都算提示词。
// 同一个判断原来散在 4 处（preflightRun、set_prompt 回读、canvas_ops 的 prompt
// 和 prompts 两个分支），改规则时容易只改一半
function promptFieldOf(fields) {
  return (fields || []).find((f) => f.type === "textarea" || f.type === "text") || null;
}

function fitFieldValue(field, value) {
  const kind = field?.type;
  const label = field?.label || field?.key || "";
  if (kind === "select") {
    const options = field.options || [];
    if (!options.length) return value;
    const text = String(value ?? "").trim();
    if (options.includes(text)) return text;
    const probe = text.toLowerCase().replace(/\s+/g, "");
    const same = options.find(
      (option) => String(option).toLowerCase().replace(/\s+/g, "") === probe
    );
    if (same) return same;
    const hits = probe
      ? options.filter((option) =>
          String(option).toLowerCase().replace(/\s+/g, "").startsWith(probe)
        )
      : [];
    if (hits.length === 1) return hits[0];
    throw new Error(`「${label}」不接受「${text}」，只能取：${options.join("、")}`);
  }
  if (["number", "slider", "random"].includes(kind) && typeof value === "string") {
    const text = value.trim();
    if (!text) return value;
    const number = Number(text);
    if (!Number.isFinite(number)) throw new Error(`「${label}」需要数字，收到「${text}」`);
    return number;
  }
  if ((kind === "text" || kind === "textarea") && typeof value !== "string") {
    return String(value);
  }
  return value;
}

// 提示词写入的结果要能区分「填好了」和「没填进去」。
// setNodePrompt 在节点没绑工作流、或该工作流没有 textarea/text 字段时返回 false，
// 且不报错——调用方以前直接忽略返回值，于是模型带着「提示词已填」的错觉去跑，
// 出来一张和需求无关的图，下一轮 inspect 才发现 params 是空的（2026-12-18 真实案例）
// 长期指令里的「以后跑图默认用 XX 工作流」需要由代码兜底：
// 模型未必照着 system 里的当前版本执行，尤其在历史里还留着旧原话的时候。
// 这里用和后端 core/agent/instructions.py 相同的判定口径，保持两边一致
const LONG_TERM_RE = /以后|今后|每次|一律|默认|都(?:用|走|使用)|统一/;
const IMAGE_INTENT_RE = /跑图|出图|生图|画图|文生图|做图|图片|图像/;
const VIDEO_INTENT_RE = /视频|续写|音乐|歌曲|音频/;
const NAME_RE = "[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_.\-\u4e00-\u9fff]*";
const WORKFLOW_PATTERNS = [
  new RegExp(`(?:默认|统一)(?:使用|用|走|调用)\\s*(?:工作流\\s*)?[「『"']?(${NAME_RE})[」』"']?`),
  new RegExp(`(?:使用|用|走|调用)\\s*(?:工作流\\s*)?[「『"']?(${NAME_RE})[」』"']?\\s*(?:工作流|来跑|去跑|跑)`),
  new RegExp(`工作流[「『"']?(${NAME_RE})[」』"']?`),
];

function defaultImageWorkflow(instructions) {
  const text = String(instructions || "");
  if (!text.trim()) return "";
  for (const raw of text.split("\n")) {
    const rule = raw.trim();
    if (!rule || !LONG_TERM_RE.test(rule)) continue;
    if (VIDEO_INTENT_RE.test(rule) && !IMAGE_INTENT_RE.test(rule)) continue;
    if (!IMAGE_INTENT_RE.test(rule)) continue;
    for (const pattern of WORKFLOW_PATTERNS) {
      const m = pattern.exec(rule);
      if (!m) continue;
      const name = String(m[1] || "").replace(/[「」『』"'“”]/g, "").trim();
      if (name && name.length >= 2 && !["工作流", "默认", "统一", "使用"].includes(name)) return name;
    }
  }
  return "";
}

// 事后回读：写完之后重新读一遍，把真实状态回给模型。
// 为什么必须这么做：以前工具一律回「已成功」，而写入可能因为字段对不上、
// 节点被复用等原因没落住——模型带着「已经填好了」的错觉继续往下跑，
// 最后交出一堆空节点（2026-12-19 真实翻车，agent 连续四轮才发现）。
function verifyParams(node, fields, expect) {
  const actual = node?.data?.params || {};
  const problems = [];
  const labels = [];
  for (const [field, value] of expect) {
    const bag = actual[field.nodeId] || {};
    const got = bag[field.key];
    const label = field.label && field.label !== field.key ? field.label : field.key;
    labels.push(`${label}=${String(got ?? "").slice(0, 40)}`);
    if (got === undefined || got === null || String(got) !== String(value)) {
      problems.push(`「${label}」没写进去（期望 ${String(value).slice(0, 30)}，实际 ${String(got ?? "空")}）`);
    }
  }
  return { problems, summary: labels.join("，") };
}

// 运行前的铁律检查：参数没配全就 run，等于拿默认值出一张和需求无关的图。
// 真实翻车：建完 6 个段节点、连好线，直接 run，提示词/时长/开关全空，
// 还汇报「已全部提交」，用户等半天等来一堆废片。
//
// 返回要阻断运行的原因（空串 = 可以跑）
// 一句话说明这个节点的上游现状：谁已出图、谁还没跑过。
// 这是**客观事实**（节点上有没有产物、有没有在跑），不涉及意图判断。
// 为什么重要：画布的规则是「上游在运行时提交下游，下游会等上游」，
// 而上游**没开始跑**时提交下游，下游就当独立任务跑了（拿空输入）。
// 把这件事直接说给模型，它就能自己决定「先跑谁」，不需要我们写规则去猜。
function describeUpstreams(node, graph) {
  const ups = (graph.edges?.value || []).filter((e) => e.target === node.id);
  if (!ups.length) return "";
  const parts = [];
  for (const edge of ups) {
    const up = graph.findNode?.(edge.source);
    if (!up) continue;
    const title = up.data?.title || edge.source;
    const status = graph.runStates?.[edge.source]?.status || "";
    const media = (up.data?.media || []).length;
    if (["running", "queued", "waiting", "scheduling"].includes(status)) {
      parts.push(`「${title}」在跑，等它`);
    } else if (media) {
      parts.push(`「${title}」有 ${media} 张产物`);
    } else {
      parts.push(`「${title}」没跑过（先跑它）`);
    }
  }
  return parts.join("；");
}

async function preflightRun(node) {
  // 这里只校验**客观事实**：这个节点绑没绑工作流、必填项填没填。
  // 这两件事不需要知道用户想干什么，任何情况下都成立。
  //
  // 别在这里加需要猜测用户意图的检查。加过一次「有图片字段 + 没有上游 +
  // 有下游在等 → 拦下」（想防四视图空跑），结果把最常见需求的起点全拦死了：
  // 「先跑一张 Q 版人物图，再拿它做四视图」本来就是从零文生图，它有下游，
  // 于是被判成空跑直接拒绝，整条链卡在第一步。
  //
  // 用户意图的形态是无穷多的：先给 2 个人物再让模型自己出场景、只给场景
  // 让模型补角色、给 3 张图让模型选 2 张…… 任何一条「在这种组合下必须拦」
  // 的规则，都会在另一种组合下拦错。想拦的每一次，都先问自己：
  // 这个判断需不需要知道用户想干什么？需要 → 交给模型（它能看到原话），
  // 或者交给某个不需要意图的机制，不要写进这里。
  const label = node.data?.title || "节点";
  const workflow = String(node.data?.workflow || "");
  if (!workflow) return `「${label}」还没有选择工作流`;
  const fields = await loadWorkflowFields(workflow);
  if (!fields.length) return `「${label}」的工作流「${workflow}」查不到字段，名字可能不对`;

  const params = node.data?.params || {};
  const value = (f) => params[f.nodeId]?.[f.key];
  const missing = [];

  // 提示词：有 textarea 字段就必须填
  const promptField = promptFieldOf(fields);
  if (promptField && !String(value(promptField) ?? "").trim()) {
    missing.push(`${promptField.label && promptField.label !== promptField.key ? promptField.label : "提示词"}`);
  }

  // 其余必填：没有 default 的字段（数值 / 下拉）——有 default 说明工作流自己能兜底
  for (const field of fields) {
    if (field === promptField) continue;
    if (field.type === "image" || field.type === "image_list" || field.type === "video") continue;
    if (field.type === "switch" || field.type === "random") continue;
    const hasDefault = field.default !== undefined && field.default !== null && String(field.default) !== "";
    if (hasDefault) continue;
    const got = value(field);
    if (got === undefined || got === null || String(got).trim() === "") {
      missing.push(String(field.label || field.key));
    }
  }

  if (missing.length) {
    return (
      `「${label}」还有 ${missing.length} 个必填项没填：${missing.join("、")}。` +
      "先把它们设好再运行——直接跑会拿默认值出结果，和用户要的不是一回事。"
    );
  }
  return "";
}

// 两条长期指令是不是在说同一件事。
// 判据：去掉标点后前缀相同（模型常在前一句后面补半句），
// 或长度相近且字面高度重合。宁可判成重复（那是幂等，无害），
// 也不要判成不同（会写进去两条自相矛盾的规则）。
function sameInstruction(a, b) {
  const norm = (s) => String(s || "").replace(/[\s，。,.!！?？、;；:："'「」『』]/g, "");
  const x = norm(a);
  const y = norm(b);
  if (!x || !y) return false;
  if (x === y) return true;
  const short = x.length <= y.length ? x : y;
  const long = x.length <= y.length ? y : x;
  // 短的那条是长的那条的前缀（加了半句）
  if (short.length >= 8 && long.startsWith(short)) return true;
  // 字面高度重合（用较短的当基准算覆盖率）
  const set = new Set(short);
  let hit = 0;
  for (const ch of long) if (set.has(ch)) hit += 1;
  return short.length >= 12 && hit / long.length >= 0.85;
}

const PROMPT_OK = "提示词已填入";

async function fillPrompt(node, text) {
  if (!node) return "找不到节点，提示词没有填进去";
  const value = String(text || "");
  if (!value.trim()) return "提示词是空的，没有填";
  if (node.type === "text") {
    const ok = await graph.setNodePrompt(node.id, value);
    return ok ? PROMPT_OK : "文本节点写入失败";
  }
  const workflow = String(node.data?.workflow || "");
  if (!workflow) return "节点还没绑定工作流，提示词没有填进去（先选工作流再填）";
  let ok = false;
  try {
    ok = await graph.setNodePrompt(node.id, value);
  } catch (err) {
    return `提示词写入报错：${err?.message || err}`;
  }
  if (ok) return PROMPT_OK;
  // 写不进去时把「这个工作流到底有哪些字段」一并告诉模型，
  // 让它改用 set_param 指定真实字段，而不是反复重试同一个空操作
  let keys = [];
  try {
    const fields = await loadWorkflowFields(workflow);
    keys = (fields || []).map((f) => f.label || f.key).filter(Boolean).slice(0, 8);
  } catch {
    keys = [];
  }
  return (
    `提示词没有填进去：工作流「${workflow}」没有可写文本字段` +
    (keys.length ? `（可用字段：${keys.join("、")}，请改用 set_param 指定真正接收提示词的字段）` : "")
  );
}

// 把工具调用映射到 useGraph 的现有方法
async function executeTool(name, args) {
  switch (name) {
    case "add_node": {
      const wf = await graph.ensureWorkflows?.();
      if (!wf) throw new Error("没有可用工作流，请先在「工作流配置」里上传工作流");
      // 用户点名的节点常常已经在画布上，模型却又调了一次 add_node：
      // 直接复用同名节点，避免画布上出现两个同名节点、后续按名字操作时命中错的那个
      const wanted = String(args.title || "").trim();
      const key = wanted ? normTitle(wanted) : "";
      // 模型常把节点名直接写成工作流名（「Qwen_2.1」「Krea2」）却忘了传 workflow：
      // 那样节点会绑到列表第一个工作流上，后面填提示词、跑出来全是错的工作流。
      // 标题能和某个工作流对上时，就按它绑
      let wantedWorkflow = String(args.workflow || "").trim();
      if (!wantedWorkflow && wanted) {
        const list = Array.isArray(wf) ? wf : Array.isArray(wf.workflows) ? wf.workflows : [];
        const names = list.map((item) => String(typeof item === "string" ? item : item?.name || "")).filter(Boolean);
        const hit =
          names.find((name) => normTitle(name) === key) ||
          names.find((name) => normTitle(name).includes(key) || key.includes(normTitle(name)));
        if (hit) wantedWorkflow = hit;
      }
      // 标题对不上任何工作流时，再看长期指令有没有交代「以后跑图默认用 XX」。
      // 放在这里而不是更早：节点名明确指向某个工作流时以节点名为准
      if (!wantedWorkflow) {
        try {
          const cfg = await fetchAgentConfig();
          const fallback = defaultImageWorkflow(cfg.instructions);
          if (fallback) {
            const list = Array.isArray(wf) ? wf : Array.isArray(wf.workflows) ? wf.workflows : [];
            const names = list
              .map((item) => String(typeof item === "string" ? item : item?.name || ""))
              .filter(Boolean);
            const hit = names.find((name) => normTitle(name) === normTitle(fallback));
            if (hit) wantedWorkflow = hit;
          }
        } catch {
          // 取不到配置就当没有规则，不能因为读设置失败就建不了节点
        }
      }
      let existing = key
        ? (graph.nodes?.value || []).find(
            (n) => n.type === "workflow" && normTitle(n.data?.title) === key
          )
        : null;
      // 严格同名没命中时再放宽一次：模型常把「反推」写成「反推工作流」，
      // 严格相等认不出，就会在画布上多建一个节点、多跑一遍工作流。
      // 只在唯一命中时才复用：多个候选说明确实有两个不同节点，宁可新建也不猜
      if (!existing && key) {
        const loose = (graph.nodes?.value || []).filter((n) => {
          if (n.type !== "workflow") return false;
          const title = normTitle(n.data?.title);
          if (!title) return false;
          // 指定了工作流就必须绑同一条，否则「画布」会把「画布(视频)」并掉
          if (wantedWorkflow && n.data?.workflow && n.data.workflow !== wantedWorkflow) return false;
          return title.includes(key) || key.includes(title);
        });
        if (loose.length === 1) existing = loose[0];
      }
      if (existing) {
        const target = graph.findNode?.(existing.id) || existing;
        const before = String(target.data?.workflow || "");
        // 指定/推断出的工作流才参与切换逻辑
        // 复用节点时换工作流：params 里存的是「底层节点 id → 字段」，
        // 换工作流后这些键全对不上，必须整体清空重来
        if (wantedWorkflow && wantedWorkflow !== before) {
          target.data.workflow = wantedWorkflow;
          target.data.params = {};
        }
        // 提示词要看 setNodePrompt 的实际结果：写不进去（节点没绑工作流 / 该工作流
        // 没有提示词字段）时必须如实报告，否则模型会以为填好了，下一轮 inspect 才发现是空的
        const filled = args.prompt ? await fillPrompt(target, args.prompt) : "";
        const switched = !!wantedWorkflow && wantedWorkflow !== before;
        return {
          ok: true,
          message:
            `节点「${target.data?.title || wanted}」已存在，直接复用（未新建）` +
            (switched ? `；工作流已切换为「${wantedWorkflow}」，参数已重置` : "") +
            (args.prompt ? `；${filled}` : ""),
        };
      }
      // 落在当前视窗中心，并复用画布的占位计算（撞上已有节点就往下挪）：
      // 以前是固定坐标 + 粗略碰撞，连续建几个就叠在一起
      const id = graph.addNode(graph.slotInView?.() || { x: 0, y: 0 });
      if (!id) throw new Error("新建节点失败");
      // 指定了工作流（或标题就是工作流名）就换掉默认的：
      // 以前这个参数被静默忽略，模型以为绑上了其实没有
      if (wantedWorkflow) {
        const node = graph.findNode?.(id);
        if (node) {
          node.data.workflow = wantedWorkflow;
          node.data.params = {};
        }
      }
      if (args.title) {
        // renameNode 找不到节点时返回空串。这里必须当成失败，
        // 否则会出现「提示已建好 → 实际还叫节点1 → 下一步按名字找不到」的连锁错误
        const applied = graph.renameNode(id, args.title);
        if (!applied) throw new Error(`节点已创建但改名「${args.title}」失败`);
      }
      if (args.prompt) {
        const filled = await fillPrompt(graph.findNode?.(id), args.prompt);
        if (filled !== PROMPT_OK) {
          // 节点建出来了但提示词没落盘：不能回「已新建」就完事，
          // 模型会带着「提示词已填」的错觉继续往下跑，出一堆无关的图
          return { ok: true, message: `已新建节点「${args.title || ""}」，但${filled}` };
        }
      }
      return { ok: true, message: `已新建节点「${args.title || ""}」` };
    }
    case "set_prompt": {
      const node = findNodeByTitle(args.nodeTitle);
      if (!node) throw nodeNotFound(args.nodeTitle);
      // 用 fillPrompt 而不是裸调 setNodePrompt：写不进去要抛错让模型看见，
      // 否则它会回「已设置提示词」，实际节点参数还是空的
      // 提示词里只有一个数字 / 极短：几乎一定是把时长、分辨率这类参数误当成提示词塞进来了
      //（真实翻车：用户说「每段 5 秒」，节点提示词最后变成了 "5"）
      const raw = String(args.text || "").trim();
      if (raw && raw.length <= 4 && /^[\d\s.·秒s:：]+$/i.test(raw)) {
        throw new Error(
          `「${raw}」看起来是时长 / 数值参数，不像提示词。要设视频时长请用 set_param 的「时长」字段；`
          + "提示词请写完整的一段文字描述。"
        );
      }
      const filled = await fillPrompt(node, args.text);
      if (filled !== PROMPT_OK) throw new Error(`「${args.nodeTitle}」${filled}`);
      // 回读确认：提示词字段里现在确实是这段文字
      const promptFields = await loadWorkflowFields(node.data.workflow || "");
      const pf = promptFieldOf(promptFields);
      if (pf) {
        const check = verifyParams(node, promptFields, [[pf, raw]]);
        if (check.problems.length) {
          throw new Error(`「${args.nodeTitle}」提示词写入失败：${check.problems.join("；")}`);
        }
      }
      return { ok: true, message: `已设置「${args.nodeTitle}」提示词（${raw.length} 字）` };
    }
    case "set_param": {
      const node = findNodeByTitle(args.nodeTitle);
      if (!node) throw nodeNotFound(args.nodeTitle);
      // 先拿到字段定义再写：下拉框要按 options 校准，数字字段要转成数字，
      // 直接写原值会在运行时被 ComfyUI 校验拒掉，而且报错看不出是哪个字段。
      // 必须用 loadWorkflowFields：接口回的是 { fields, previewNodes }，
      // 直接拿响应体当数组会在这一步抛「fields.find is not a function」
      const fields = await loadWorkflowFields(node.data.workflow);
      // 同一个工作流里 key 可能重名（H3 的 「value」既是提示词(textarea) 又是时长(number)），
      // 只按 key 取第一个会把时长 5 写进提示词里——这是真实翻车：
      // 用户说「每段 5 秒」，agent 填完时长，提示词就变成了 "5"。
      // 所以先在 label 里精确找；再在 key 命中的多个字段里按值类型消歧
      const byLabel = fields.filter((f) => f.label === args.field);
      let target = byLabel.length === 1 ? byLabel[0] : null;
      if (!target) {
        const byKey = fields.filter((f) => f.key === args.field);
        if (byKey.length === 1) {
          target = byKey[0];
        } else if (byKey.length > 1) {
          // 多个同 key 字段：按值的形态选——数字给 number/slider，文本给 textarea/text
          const wantsNumber =
            typeof args.value === "number" ||
            (typeof args.value === "string" && args.value.trim() !== "" &&
              Number.isFinite(Number(args.value.trim())));
          target =
            byKey.find((f) =>
              wantsNumber
                ? ["number", "slider", "random"].includes(f.type)
                : ["text", "textarea"].includes(f.type)
            ) || byKey[0];
        }
      }
      if (!target) throw new Error(`节点「${args.nodeTitle}」没有字段「${args.field}」`);
      const value = fitFieldValue(target, args.value);
      const params = { ...(node.data.params || {}) };
      params[target.nodeId] = { ...(params[target.nodeId] || {}), [target.key]: value };
      // 走画布的统一写入：store 与 v-model 两份对象一起更新，
      // 否则快照里还是旧参数，助手会误以为没设置成功
      graph.writeParams?.(node.id, params) ?? (node.data.params = params);
      // 写完回读：确认真的落了，不是「我以为落了」
      const check = verifyParams(node, fields, [[target, value]]);
      if (check.problems.length) {
        throw new Error(`「${args.nodeTitle}」写入失败：${check.problems.join("；")}`);
      }
      // 回一份该节点当前的**全部**参数快照：模型改完一个字段后，
      // 下一步（比如开参考视频开关）很容易把别的字段又写坏——真实翻车：
      // 改完开关，提示词又变回了 "5"。把「现在全是什么」直接回给它，
      // 下一轮它就有依据核对，而不是凭印象
      const current = [];
      for (const [nodeId, bag] of Object.entries(params || {})) {
        for (const [key, value] of Object.entries(bag || {})) {
          const def = fields.find((f) => f.nodeId === nodeId && f.key === key);
          const label = def?.label && def.label !== key ? `${def.label}(${key})` : key;
          const shown = String(value);
          current.push(`${label}=${shown.length > 60 ? shown.slice(0, 60) + "…" : shown}`);
        }
      }
      return {
        ok: true,
        message:
          `已设置「${args.nodeTitle}」${target.label || target.key}` +
          (current.length ? `；该节点当前参数：${current.join("，")}` : ""),
      };
    }
    case "run_node": {
      const node = findNodeByTitle(args.nodeTitle);
      if (!node) throw nodeNotFound(args.nodeTitle);
      // 没选工作流的节点提交必失败，而 runShotNode 是异步的（不 await），
      // 不在这里先拦，工具会回「已提交」、实际什么都没跑
      if (!node.data?.workflow) throw new Error(`节点「${args.nodeTitle}」还没有选择工作流`);

      // 已经在跑 / 在排队 / 在等上游：再提交一次就是**第二份任务**，
      // 两份都会跑完、产物互相覆盖，用户白等一倍时间。
      // 典型场景：模型发现上一次做错了，直接又跑一次——这时该先 stop_node。
      // 这里不替它决定（用户可能就是想再出一版），但要把这件事明确说出来，
      // 并把「想重跑就先停」写在错误里，它才知道下一步怎么做
      const liveState = String(graph.runStates?.[node.id]?.status || "");
      if (["scheduling", "waiting", "queued", "running"].includes(liveState)) {
        const label = { scheduling: "刚排上", waiting: "在等上游出图", queued: "在 ComfyUI 队列里排队", running: "正在跑" }[liveState];
        throw new Error(
          `「${args.nodeTitle}」${label}，不能重复提交（会同时跑两份）。`
          + "要重做先 stop_node 再 run_node；看进度用 inspect。"
        );
      }

      // 运行前把必填项查一遍（提示词 + 没有默认值的字段），缺了就不许跑
      const blocked = await preflightRun(node);
      if (blocked) throw new Error(blocked);
      // 上游现状要在提交前算：提交后状态就变了
      const upstreamInfo = describeUpstreams(node, graph);
      const upstreamNote = upstreamInfo ? `。上游：${upstreamInfo}` : "";
      // 提交失败（上传失败 / ComfyUI 拒单）不会回到工具结果里，只会变成静默的
      // unhandled rejection，界面上就是「说已提交，节点一直不动」。这里兜住并提示
      const submit = (id) => {
        Promise.resolve(graph.runShotNode(id)).catch((err) => {
          toast.error(`「${args.nodeTitle}」提交失败：${err?.message || err}`);
        });
      };
      // 默认原地重跑（rerun）：用户说「跑一下」要的是这个节点重新出图，
      // 不是画布上凭空多一个节点。以前默认 dispatch，节点有产物就派生新节点，
      // 用户只会看到「怎么多了个节点」，然后 agent 又提议删它（2026-12-18 真实案例）
      const mode = String(args.mode || "").trim();
      const rerun = mode !== "dispatch";
      const ownCount = (node.data?.media || []).length;
      if (rerun) {
        graph.setNodeMedia?.(node.id, []);
        submit(node.id);
        // 节点本来是空的时候没有「产物被丢弃」这回事，说成丢弃只会让人以为删了东西。
        // 有产物被覆盖时必须说得很重：用户如果本意是「再做一个新的」，
        // 这里就已经把旧结果弄丢了，模型需要立刻意识到自己做错了（2026-12-18 真实案例：
        // 用户说「弄一个新的人物，创建新的节点」，agent 却原地 rerun 把旧角色覆盖了）
        return {
          ok: true,
          message: ownCount
            ? `已原地重跑「${args.nodeTitle}」（异步立即返回），该节点原有 ${ownCount} 张产物已丢弃、新结果覆盖到此节点。`
              + "⚠️ 如果用户要的是「再做一个新的 / 新建一条链 / 另一个角色」，这次操作是错的："
              + "旧结果已被覆盖。下次这类需求请用 add_node 建新节点并 connect_nodes 连线，不要 rerun 已有节点。"
            : `已提交运行「${args.nodeTitle}」` + upstreamNote,
        };
      }
      const inPlace = !!node.data?.fromPreprocess;
      const inputCount = (node.data?.inputMedia || []).length;
      const targetId = !inPlace && ownCount ? graph.spawnChildNode(node.id) : node.id;
      submit(targetId);
      // 「异步、只提交了这一个」要写明：不写的话模型会以为调用返回就等于跑完了，
      // 于是跑一个就停下来汇报，后面几个节点等用户催（2026-12-11 真实案例）
      return {
        ok: true,
        message:
          targetId === node.id
            ? `已提交运行「${args.nodeTitle}」（异步，立即返回，只提交了这一个节点）`
              + `${inputCount ? `，用 ${inputCount} 张上游素材作输入` : ""}，结果会填到这个节点`
              + upstreamNote
            : `「${args.nodeTitle}」自身已有 ${ownCount} 张产物，已派发一个新的下游节点运行，`
              + "结果落在新节点上（画布上会多出一个节点）",
      };
    }
    case "stop_node": {
      const node = findNodeByTitle(args.nodeTitle);
      if (!node) throw nodeNotFound(args.nodeTitle);
      const withDownstream = asBool(args.downstream, true);

      // 「在跑」的三种状态：scheduling（刚排上、还没提交）、waiting（等上游）、
      // queued / running（已提交给 ComfyUI）。只有后面这些才需要动
      const BUSY = new Set(["scheduling", "waiting", "queued", "running"]);
      const stateOf = (id) => String(graph.runStates?.[id]?.status || "");

      // 收集要停的节点：目标 + （可选）所有正在等它的下游，沿连线递归。
      // 为什么必须一起停：下游在 waiting 时，只清上游的话它等不到结果，
      // 会拿空输入自己跑起来——白跑一份废片，用户还得再发现一次
      const toStop = [];
      const seen = new Set();
      const walk = (id) => {
        if (seen.has(id)) return;
        seen.add(id);
        toStop.push(id);
        if (!withDownstream) return;
        for (const edge of graph.edges?.value || []) {
          if (edge.source !== id) continue;
          // 只有还在忙的下游才跟着停：已经跑完 / 没跑过的不该被波及
          if (BUSY.has(stateOf(edge.target))) walk(edge.target);
        }
      };
      walk(node.id);

      const titleOf = (id) => graph.findNode?.(id)?.data?.title || id;
      const before = toStop.map((id) => ({ id, title: titleOf(id), status: stateOf(id) }));
      const busy = before.filter((row) => BUSY.has(row.status));
      if (!busy.length) {
        return {
          ok: true,
          message: `「${args.nodeTitle}」现在没有在跑（没有排队、运行中或等待中的任务），不用停。`,
        };
      }

      for (const id of toStop) graph.abortPrompt?.(id);

      const stopped = busy.map((row) => `${row.title}（${row.status === "waiting" ? "等待中" : row.status === "queued" ? "排队中" : "运行中"}）`);
      const skipped = before
        .filter((row) => !BUSY.has(row.status))
        .map((row) => row.title);
      return {
        ok: true,
        message:
          `已停止 ${stopped.length} 个：${stopped.join("、")}`
          + (withDownstream && stopped.length > 1 ? "（下游连坐）" : "")
          + "。"
          + (withDownstream ? "" : "按你说的只停了这个节点，下游如果还在等它，可能会拿空输入跑起来。")
          + (skipped.length ? `没有在跑、跳过的：${skipped.join("、")}。` : ""),
      };
    }
    case "rename_node": {
      const node = findNodeByTitle(args.nodeTitle);
      if (!node) throw nodeNotFound(args.nodeTitle);
      const next = String(args.newTitle || "").trim();
      if (!next) throw new Error("新名字不能为空");
      if (next.length > 60) throw new Error("名字太长了（上限 60 字），说短一点");
      const before = String(node.data.title || node.id);
      if (before === next) {
        return { ok: true, message: `「${before}」本来就叫这个，没有改。` };
      }
      // 重名检查：画布上已经有同名节点时，以后按名字找节点会取错
      const clash = (graph.nodes?.value || []).find(
        (n) => n.id !== node.id && String(n.data?.title || "") === next,
      );
      if (clash) {
        throw new Error(`画布上已经有一个叫「${next}」的节点了，换一个名字（否则以后按名字找不到对的那个）`);
      }
      graph.captureUndo?.();
      const applied = graph.renameNode?.(node.id, next);
      if (!applied) throw new Error(`改名「${before}」→「${next}」失败`);
      return { ok: true, message: `已把「${before}」改名为「${next}」。` };
    }
    case "tidy_canvas": {
      // 按区摆整齐：人物 / 四视图 / 场景各占一块，视频一条链一排。
      // 尺寸先按工作流的「宽高比」字段推算——9:16 的节点跑完会比 16:9 高三倍，
      // 按默认尺寸摆的话，素材一落定就会压住下面那排。
      const LAYOUTS = ["lanes", "chain", "row", "column", "zones"];
      const layoutMode = LAYOUTS.includes(args.layout) ? args.layout : "auto";
      // 用户可调的排法参数：指定列数 / 间距 / 只排某几个区。不填就走自动算
      let wantColumns = null;
      if (args.columns && typeof args.columns === "object") {
        // 按区指定：{"图片": 2, "视频素材": 4}
        const map = {};
        for (const [zone, value] of Object.entries(args.columns)) {
          const n = Math.floor(Number(value));
          if (n > 0) map[String(zone)] = n;
        }
        if (Object.keys(map).length) wantColumns = map;
      } else if (Number(args.columns) > 0) {
        wantColumns = Math.floor(Number(args.columns));
      }
      const wantGap = Number(args.gap) > 0 ? Math.floor(Number(args.gap)) : null;
      const wantZones = Array.isArray(args.zones) && args.zones.length
        ? args.zones.map((z) => String(z))
        : null;
      // 整理范围：默认只动视窗附近的节点。上千节点的画布全量重排既慢，
      // 也不是用户想要的——他说「整理一下」指的是眼前这一片
      const dryRun = asBool(args.dry_run);
      const everyNode = (graph.nodes?.value || []).filter((n) => n && n.data);
      // all 不是「模型想用就能用」：它常把用户随口说的「整理一下画布」理解成整张，
      // 结果把没在看的地方也翻一遍，用户手动摆好的结构被冲掉、还很难看出改了啥
      //（2026-12-22 真实反馈：只说「整理一下画布」，模型传了 scope=all 整理 24 个节点）。
      // 工具描述里写了要先问用户，但描述管不住；这里再兜一层——
      // 没走 dry_run 却要全量、而且节点超过一屏放得下的量时，退回 viewport 并说明原因
      // all 不做「节点多就降级」的阈值判断——阈值只能挡住一部分，24 个节点一样能
      // 酿成事故（用户说的 A/B/C 三坨隔着老远，全量重排后 C 区整片飞到 A 区去，
      // 而且越整理越远，因为包围盒基准每次都被最左边那坨拽过去）。
      // 改成「必须显式确认」：只有模型在用户明确表态之后才带 confirmed: true。
      // 没带就一律退回 viewport，并在结果里告诉它下一步该怎么做
      let scopeAll = String(args.scope || "viewport") === "all";
      let scopeNote = "";
      if (scopeAll && !asBool(args.confirmed)) {
        scopeAll = false;
        scopeNote =
          `这次只整理了视窗附近的一批（画布共 ${everyNode.length} 个节点）。`
          + "要整张画布一起排，先让用户确认「要整理全部吗」，得到肯定答复后"
          + "再调 scope=all 并带上 confirmed=true。";
      }
      let list = everyNode;
      if (!scopeAll) {
        let area = null;
        try {
          area = graph.visibleRect?.() || null;
        } catch {
          area = null;
        }
        if (area && area.width > 0) {
          // 只外扩一小圈（12%，且不少于 120px）：够把压在视窗边上的节点算进来，
          // 又不会够到隔着老远的另一坨。
          //
          // 以前是半屏，问题很大：画布上 A / B / C 三坨相隔很远，用户滚到 C 说「整理」，
          // 半屏外扩把 A 那坨也选进来了；而整块定位基准取自「选中节点的包围盒左上角」，
          // A 在最左上 → 整块排版贴着 A，C 的节点当场飞到 A 区去。
          // 而且越整理越离谱：排完位置变了，下次选中的范围又不一样
          //（2026-12-21 用户实测：连点两三次整理，C 区节点全跑到 A 区）
          const padX = Math.max(120, area.width * 0.12);
          const padY = Math.max(120, area.height * 0.12);
          // 用户把视图缩得很小时，visibleRect 换算出来的画布范围会非常大
          // （zoom 0.36 时一屏就是 3900×2300），一勾就是十几二十个节点，
          // 而用户以为自己只框到了眼前那四五个——整理完自然觉得「节点跑到别处去了」
          //（2026-12-22 实测：zoom 0.358，视窗覆盖 3900×2331，选中 15 个节点，
          //  agent 却按 4~5 个汇报）。这里按「屏幕上能看清的节点数」上限收一收：
          // 一屏最多认 3 排 × 5 列，超出的部分按离视窗中心近的优先
          const MAX_PICK = 15;
          const left = area.left - padX;
          const top = area.top - padY;
          const right = area.left + area.width + padX;
          const bottom = area.top + area.height + padY;
          const centerX = area.left + area.width / 2;
          const centerY = area.top + area.height / 2;
          const near = everyNode
            .map((n) => {
              // 位置一律从 Vue Flow store 读：v-model 那份可能还没同步
              const live = graph.findNode?.(n.id) || n;
              const x = Number(live.position?.x) || 0;
              const y = Number(live.position?.y) || 0;
              const w = Number(n.data?.w) || 454;
              const h = Number(n.data?.h) || 226;
              const inside = x < right && left < x + w && y < bottom && top < y + h;
              // 离视窗中心的距离：范围被放大时靠它挑「真正在眼前的那批」
              const dx = x + w / 2 - centerX;
              const dy = y + h / 2 - centerY;
              return { node: n, inside, dist: Math.hypot(dx, dy) };
            })
            .filter((row) => row.inside)
            .sort((a, b) => a.dist - b.dist)
            .slice(0, MAX_PICK)
            .map((row) => row.node);
          // 视窗附近一个都没有：说明用户滚到了空白处。这时候**不能退回全部**——
          // 全部节点分散在画布各处，按视窗为基准排版会把它们整批搬到视窗里，
          // 用户看到的就是「我明明在很远处操作这三个，它们却飞回上面那一坨」
          //（2026-12-21 实测）。就地返回，让模型知道该让用户先滚到目标节点附近
          if (!near.length) {
            return {
              ok: true,
              message:
                "当前视窗附近没有节点。整理只作用于看得见的那一片——"
                + "让用户先滚到要整理的节点旁边，或者说「整理整个画布」我再按 all 处理。",
            };
          }
          list = near;
        }
      }
      if (list.length < 2) {
        return { ok: true, message: "画布上不到两个节点，没什么可整理的。" };
      }

      const aspectOf = (node) => {
        // 节点参数里找「宽高比」类字段（不同工作流 label 不同：宽高比 / 比例 / aspect_ratio）
        const params = node.data.params || {};
        for (const group of Object.values(params)) {
          if (!group || typeof group !== "object") continue;
          for (const [key, value] of Object.entries(group)) {
            if (!/aspect|ratio|比例|宽高/i.test(String(key))) continue;
            const parsed = parseAspect(value);
            if (parsed) return parsed;
          }
        }
        // 素材节点：已经挂了图或视频，按首个素材画幅算
        const media = node.data.media || node.data.inputMedia || [];
        const first = media.find((m) => m && (m.kind === "image" || m.kind === "video") && (m.width || m.w));
        if (first) {
          const w = Number(first.width || first.w);
          const h = Number(first.height || first.h);
          if (w > 0 && h > 0) return w / h;
        }
        return null;
      };

      const prepared = list.map((node) => {
        const size = sizeForAspect(aspectOf(node));
        let zone = zoneOfNode(node.data.title, node.data.workflow);
        // 标题是文件名时（ComfyUI_Krea2_00001_.png / A_guideVideo.mp4），
        // 中文关键词一个都命中不了。这时按节点里装的素材类型兜底分区，
        // 图片归一堆、视频归一堆，用户说「把图片节点竖排」才有得排
        if (zone === "其他") {
          const media = [
            ...(node.data.media || []),
            ...(node.data.inputMedia || []),
          ].map((item) => String(item?.kind || "image"));
          zone = zoneOfContent({
            hasWorkflow: !!node.data.workflow,
            mediaKinds: [...new Set(media)],
          });
        }
        // 带上原坐标：区内排序按「先上后下、先左后右」，保留用户摆的位置关系。
        // 不带的话 tidyLayout 无从判断谁在谁前面，只能退回按标题字典序，
        // 「节点1…节点10」一整理就全乱套（2026-12-22 实测）
        const live = graph.findNode?.(node.id) || node;
        return {
          id: String(node.id),
          title: String(node.data.title || node.id),
          zone,
          width: size.width,
          height: size.height,
          x: Number(live.position?.x) || 0,
          y: Number(live.position?.y) || 0,
        };
      });

      // 以「当前看得见的那块画布」为基准铺：左上角当起点、宽度当可用宽度。
      // 以前从固定的 (120,120) 开始铺，用户视窗在别处时整理完节点全跑到视窗外，
      // 等于整理完反而看不见了（2026-12-21 实测）
      let area = null;
      try {
        area = graph.visibleRect?.() || null;
      } catch {
        area = null;
      }
      // 取不到可见区（老版本 / 挂渲染异常）时退回整块视口，至少别崩
      if (!area || !(area.width > 0)) {
        const el = graph.viewportEl?.() || null;
        const fullW = (el && el.clientWidth) || window.innerWidth || 1440;
        const zoom = Math.max(0.1, Number(graph.viewport?.value?.zoom) || 1);
        area = { left: 0, top: 0, width: fullW / zoom, height: window.innerHeight / zoom, zoom };
      }

      // 只整理视窗附近时，布局区域要跟着**这批节点所在的位置**走，
      // 而不是当前视窗。否则用户视窗停在别处、只整理了远处的三个节点时，
      // 排版会拿「视窗」当基准，把它们拽到视窗里——看起来就是「飞到上面那一坨去了」
      //（2026-12-21 实测：在很远的地方整理三个节点，它们跳回了上方那一堆）
      // 视窗的原始尺寸：下面 area 会被改写成「节点包围盒外扩」，平移上限要按
      // 真正的视窗算，不能拿改写后的大范围算（那样上限跟着变大，等于没限制）
      const viewW = area.width || 1200;
      const viewH = area.height || 800;
      // 视窗左上角的原始坐标：下面 area 会被改写成「节点包围盒外扩」，
      // 定位基准必须用这个原始值，否则又会被远处的节点带偏
      const viewLeft = Number(area.left) || 0;
      const viewTop = Number(area.top) || 0;
      if (!scopeAll && prepared.length) {
        const xs = prepared.map((p) => {
          const node = list.find((n) => String(n.id) === p.id);
          return {
            x: Number(node?.position?.x) || 0,
            y: Number(node?.position?.y) || 0,
            w: p.width,
            h: p.height,
          };
        });
        const padX = Math.max(200, area.width * 0.25);
        const padY = Math.max(200, area.height * 0.25);
        const left = Math.min(...xs.map((b) => b.x)) - padX;
        const right = Math.max(...xs.map((b) => b.x + b.w)) + padX;
        const top = Math.min(...xs.map((b) => b.y)) - padY;
        const bottom = Math.max(...xs.map((b) => b.y + b.h)) + padY;
        area = {
          left: left,
          top: top,
          width: Math.max(area.width, right - left),
          height: Math.max(area.height, bottom - top),
          zoom: area.zoom,
        };
      }
      // 可用宽度按**视窗**算，不按改写后的 area。
      //
      // area 在这之前被改写成「选中节点的包围盒外扩 25%」——节点要是原本横着散开
      // 3000px，area.width 就成了 4000，于是 usable=3920，一行能塞 7 个，
      // 4 个节点被并排挤成一行、整块位置全变，用户看到的就是「我选了视窗，
      // 结果节点还是跑走了」。而且下次包围盒又不同，每次都排得不一样
      //（2026-12-22 真实反馈，选了「窗口」仍然跑走）。
      //
      // 视窗宽度是稳定的直观参照：用户看得见多宽，就按多宽排
      const usable = Math.max(600, Math.min(viewW, area.width) - 80);

      const edges = (graph.edges?.value || []).map((e) => ({ source: e.source, target: e.target }));
      const mode = layoutMode === "auto" ? "lanes" : layoutMode;
      // 先以可见区左上角为原点排一遍，再把整块内容挪到可见区里居中偏上。
      // 只按左上角铺的话，用户视窗停得比较高时会贴顶；停得偏右时会挤在左边
      //（2026-12-21 实测：整块内容落在视窗左上角，右边空一大片）
      const { positions, stats } = planLayout(prepared, edges, usable, {
        layout: mode,
        originX: 0,
        originY: 0,
        ...(wantColumns ? { columns: wantColumns } : {}),
        ...(wantGap ? { gap: wantGap } : {}),
        ...(wantZones ? { zones: wantZones } : {}),
      });

      // 定位基准：**视窗左上角**，不是「选中节点的包围盒」。
      //
      // 用包围盒的话，只要选中范围里混进了一个靠左/靠上的节点，整块就贴到它那儿去——
      // 用户视窗在 C 区，C 区节点和隔壁 A 区在空间上交错（y 差几百、节点高 667，
      // 边框重叠），near 一勾就带上了 A 区的节点；keepLeft 取 A 的最小 x，
      // 于是 C 区整片被拽到 A 区旁边，用户看到的就是「我明明离得老远，
      // 结果 11~20 跑到 1~10 那边去了」（2026-12-22 真实反馈，两次）。
      //
      // 视窗左上角是用户此刻真正的参照物：整理完的东西就该在眼前这块，
      // 不会因为选中集合里恰好有个远处节点而整体漂移。
      // 把整块**居中**放进视窗，不是贴左上角：
      // 贴角的话整理完的东西全挤在左上，右边和下边空一大片，看着像「跑偏了」，
      // 而且和小屏幕上的面板挤在一起。居中的是整块的包围盒中心，不是第一个节点。
      const laidX = Object.values(positions).map((p) => p.x);
      const laidY = Object.values(positions).map((p) => p.y);
      const laidW = Math.max(...prepared.map((it) => it.width || 454));
      const laidH = Math.max(...prepared.map((it) => it.height || 226));
      const blockMinX = Math.min(...laidX);
      const blockMinY = Math.min(...laidY);
      const blockW = Math.max(...laidX) - blockMinX + laidW;
      const blockH = Math.max(...laidY) - blockMinY + laidH;
      // 视窗中心 - 块的一半 = 块左上角该落的位置；再换算成整体平移量
      const targetLeft = viewLeft + (viewW - blockW) / 2;
      const targetTop = viewTop + (viewH - blockH) / 2;
      const dx = Math.round(targetLeft) - blockMinX;
      const dy = Math.round(targetTop) - blockMinY;
      for (const id of Object.keys(positions)) {
        positions[id] = { x: positions[id].x + dx, y: positions[id].y + dy };
      }

      const moving = prepared.filter((item) => {
        const target = positions[item.id];
        const node = graph.findNode?.(item.id) || list.find((n) => String(n.id) === item.id);
        // positions 里没有 = 这个节点不在本次整理的区里，保持原地
        if (!target || !node) return false;
        const x = Number(node.position?.x) || 0;
        const y = Number(node.position?.y) || 0;
        return Math.abs(x - target.x) > 2 || Math.abs(y - target.y) > 2;
      });

      if (!moving.length) {
        return { ok: true, message: `画布已经是整齐的（${prepared.length} 个节点），不用动。` };
      }

      // 整次整理只进一条撤销记录：用户按一次 Ctrl+Z 全部回原位，
      // 而不是按 27 次才退回去。传 true 是强制压栈——不然 1.2 秒内的
      // 连续操作会被合并，整理可能和上一步挤成一条
      if (!dryRun) graph.captureUndo?.(true);

      for (const item of moving) {
        const target = positions[item.id];
        const node = graph.findNode?.(item.id) || list.find((n) => String(n.id) === item.id);
        if (!node || !target) continue;
        if (dryRun) continue;
        // 和拖拽时的写法保持一致：直接给 position 换一个新对象。
        // 不要碰 computedPosition —— 那是 Vue Flow 自己算出来的只读值
        node.position = { x: target.x, y: target.y };
      }

      const zoneText = Object.entries(stats.zones)
        .map(([zone, count]) => `${zone} ${count} 个`)
        .join("、");
      const chainText = mode === "lanes" && stats.chains ? `，视频分成 ${stats.chains} 条链、每条一排` : "";
      if (dryRun) {
        return { ok: true, message: `（演练）准备整理 ${moving.length} 个节点：${zoneText}${chainText}。画布没有改动。` };
      }
      // 位置不对时，把「整理前后这批节点的包围盒」一并写进返回，用户和模型
      // 都能一眼看出是「选区选错了」还是「定位算歪了」——以前只报“已整理 N 个”，
      // 出问题完全靠用户截图去猜（2026-12-21 反复排查三轮）
      const oldBox = prepared.map((item) => {
        const node = list.find((n) => String(n.id) === item.id);
        return { x: Number(node?.position?.x) || 0, y: Number(node?.position?.y) || 0 };
      }).filter(() => true);
      const newBox = moving
        .map((item) => {
          const p = positions[item.id];
          return p ? { x: p.x, y: p.y, width: item.width, height: item.height } : null;
        })
        .filter(Boolean);
      const boxOf = (rows) => (rows.length
        ? `(${Math.round(Math.min(...rows.map((r) => r.x)) ?? 0)}, ${Math.round(Math.min(...rows.map((r) => r.y)) ?? 0)})`
        : "");
      // 实际排成了几行几列：只报起始坐标的话，模型看 y 变了一点就以为
      // 「排成两排了」，而屏幕上其实还是一条长龙——它照着这个假象继续往下说，
      // 用户看到的就是「它说人物一行四视图一行，实际全挤一行」
      //（2026-12-22 真实反馈）
      const rowsOf = (() => {
        const ys = [...new Set(newBox.map((p) => Math.round(p.y)))].sort((a, b) => a - b);
        return ys.length;
      })();
      const shapeText = newBox.length
        ? `实际排成 ${rowsOf} 行（横向跨度 ${Math.round(
          Math.max(...newBox.map((p) => p.x + (p.width || 454)))
          - Math.min(...newBox.map((p) => p.x))
        )}px）`
        : "";
      return {
        ok: true,
        message:
          `已整理 ${moving.length} 个节点：${zoneText}${chainText}。`
          + `${shapeText}。`
          + (scopeNote ? `\n⚠️ ${scopeNote}` : "")
          + (rowsOf > 3 && moving.length > rowsOf
            ? "如果这不是你要的形状，换一种 layout（zones=每区一行 / lanes=按区分列 / row=横排一条线）。"
            : "")
          + "按一次 Ctrl+Z 可以全部退回原来的位置。",
      };
    }
    case "connect_nodes": {
      const from = findNodeByTitle(args.from);
      const to = findNodeByTitle(args.to);
      if (!from) throw new Error(`找不到上游节点「${args.from}」`);
      if (!to) throw new Error(`找不到下游节点「${args.to}」`);
      if (from.id === to.id) throw new Error(`「${args.from}」和「${args.to}」是同一个节点，不能自己连自己`);
      // 重复连线会画出两条重叠的线，也重复触发素材继承：已经连上就跳过
      const linked = (graph.edges?.value || []).some(
        (edge) => edge.source === from.id && edge.target === to.id
      );
      if (!linked) graph.addEdge(from.id, null, to.id, null);
      graph.inheritMedia(from.id, to.id);
      // 把继承到的素材数量回给模型：它据此就知道下游已经拿到上游的图、
      // 下一步直接跑下游节点即可，不用再跑一遍上游
      const fed = (graph.findNode?.(to.id)?.data?.inputMedia || to.data?.inputMedia || []).length;
      return {
        ok: true,
        message:
          `${linked ? "原本已相连" : "已连接"}「${args.from}」→「${args.to}」` +
          (fed ? `，${args.to} 现有 ${fed} 张输入素材` : ""),
      };
    }
    case "canvas_ops": {
      // 画布上的「通用操作台」：模型用一串结构化操作表达任意结构。
      // 为什么要有它：DSH 给模型 bash 能写任意命令，我们却只有十几个固定按钮，
      // 模型想清楚「6 段视频、每段参考图不同、续写可断」这件事却表达不出来，
      // 只能拆成几十次手工调用然后漏——这就是「同一个模型在 DSH 上指哪打哪、
      // 在我们这里像傻子」的根因。
      //
      // 执行策略：**两遍**。第一遍只校验（节点引用、工作流字段、参数 label），
      // 任何一条不合法就整体拒绝、一个节点都不建；第二遍才真正执行。
      const ops = Array.isArray(args.ops) ? args.ops : [];
      if (!ops.length) throw new Error("canvas_ops 需要 ops（操作数组）");
      if (ops.length > 200) throw new Error("一次最多 200 个操作，分批提交");

      // id → 节点标题。模型用 id 引用自己刚建的节点，比靠标题匹配稳
      const idToTitle = new Map();
      const resolveName = (raw) => {
        const text = String(raw || "").trim();
        if (!text) return "";
        return idToTitle.get(text) || text;
      };

      const fieldCache = new Map();
      const getFields = async (workflow) => {
        if (fieldCache.has(workflow)) return fieldCache.get(workflow);
        const fields = await loadWorkflowFields(workflow);
        fieldCache.set(workflow, fields);
        return fields;
      };

      // ---------------- 第一遍：逐条预检（不通过的不中断整批） ----------------
      // 以前是「一条不合法就全部回滚」，实战里很糟：10 个操作只有第 7 个字段名写错，
      // 结果前 6 个也不执行、画布一片空白，模型只能退回手工建——那才是更错的路径。
      // 现在改成：能做的照做，做不了的单独标出来回给模型，让它只补那几条。
      const planNode = new Map();   // id → {title, workflow, ref}
      const problems = [];
      const ranTitles = [];

      for (let i = 0; i < ops.length; i += 1) {
        const op = ops[i] || {};
        op.__index = i;   // 执行阶段按重排顺序跑，报错时要指回用户看到的原位置
        const kind = String(op.op || "");
        const where = `第 ${i + 1} 个操作（${kind || "?"}）`;
        op.__skip = false;
        op.__error = "";
        try {
          if (!kind) throw new Error("缺少 op");
          if (kind === "node") {
            const id = String(op.id || "").trim();
            const ref = String(op.ref || "").trim();
            if (!id) throw new Error("node 操作必须有 id");
            if (!op.workflow && !ref) throw new Error(`「${id}」既没 workflow 也没 ref`);
            const workflow = ref ? "" : String(op.workflow || "");
            if (workflow) {
              const fields = await getFields(workflow);
              if (!fields.length) throw new Error(`工作流「${workflow}」没有可填字段`);
            }
            if (planNode.has(id)) throw new Error(`id「${id}」重复了`);
            const title = String(op.title || "").trim() || id;
            planNode.set(id, { title, workflow, ref });
            idToTitle.set(id, title);
          } else if (kind === "edge" || kind === "remove_edge") {
            const from = resolveName(op.from);
            const to = resolveName(op.to);
            if (!from || !to) throw new Error("需要 from 和 to");
            if (from === to) throw new Error("不能自己连自己");
            for (const name of [from, to]) {
              // 名字可能是本次新建节点的 id 或 title
              const planned = [...planNode.values()].some((p) => p.title === name);
              if (!planned && !findNodeByTitle(name)) {
                throw new Error(`找不到节点「${name}」`);
              }
            }
          } else if (kind === "wait") {
            if (!resolveName(op.node)) throw new Error("需要 node");
          } else if (kind === "param" || kind === "prompt" || kind === "run" || kind === "remove_node") {
            const nodeName = resolveName(op.node);
            if (!nodeName) throw new Error("需要 node");
            const existing = findNodeByTitle(nodeName);
            const planned = [...planNode.values()].find((p) => p.title === nodeName);
            if (!existing && !planned) throw new Error(`找不到节点「${nodeName}」`);
            if (kind === "param") {
              // 工作流优先从计划里的新节点取：这个节点此刻还不在画布上，
              // 从画布取会拿到空串
              const workflow = String(planned?.workflow || existing?.data?.workflow || op.workflow || "");
              if (!workflow) {
                throw new Error(
                  `节点「${nodeName}」没绑工作流，没法确定有哪些字段。` +
                  (planned
                    ? `本次新建的「${nodeName}」请确认 node 操作里写了 workflow。`
                    : `先 inspect（targets 选 node，nodes 填「${nodeName}」）看它绑的是哪个工作流。`)
                );
              }
              const fields = await getFields(workflow);
              if (!fields.length) {
                throw new Error(
                  `工作流「${workflow}」查不到任何字段——名字可能拼错了。` +
                  "先 inspect（targets 选 workflow）确认可用名称。"
                );
              }
              const field =
                fields.find((f) => f.label === op.field) ||
                fields.filter((f) => f.key === op.field).find((f) => f.type !== "textarea" && f.type !== "text");
              if (!field) {
                // 列出可选字段，并提示「用 label 不用 key」
                throw new Error(
                  `工作流「${workflow}」没有字段「${op.field}」。可用字段：` +
                  fields.map((f) => (f.label && f.label !== f.key ? `${f.label}` : f.key)).join("、") +
                  "。请填 label（中文名优先），不要用底层 key。"
                );
              }
              op.__field = field;
            }
            if (kind === "prompt" && op.text != null) op.__text = String(op.text);
          } else if (kind === "move") {
            // 单个节点挪位置。预检只校验「节点找得到、坐标是数字」，
            // 真正的赋值在第二遍执行里
            const nodeName = resolveName(op.node);
            if (!nodeName) throw new Error("需要 node");
            if (!findNodeByTitle(nodeName)) throw new Error(`画布上找不到节点「${nodeName}」`);
            if (!Number.isFinite(Number(op.x)) || !Number.isFinite(Number(op.y))) {
              throw new Error("move 需要 x 和 y 两个数字坐标");
            }
          } else {
            throw new Error(`未知 op「${kind}」`);
          }
        } catch (err) {
          op.__skip = true;
          op.__error = String(err?.message || err);
          problems.push(`第 ${i + 1} 个操作（${kind || "?"}）：${op.__error}`);
        }
      }

      // ---------------- 第二遍：执行（跳过预检没通过的） ----------------
      // 执行顺序：节点 / 连线 / 参数 / 提示词全部落好，再补续写开关
      //（要连线和工作流都在才能判断谁接谁）。
      // 这里没有 run —— 运行是 run_node 的事，见工具描述。
      const orderedOps = ops.filter((op) => !op.__skip);

      graph.captureUndo?.();
      const made = [];
      const allEdges = [];
      // 本次调用新建的节点 id：删自己刚建的不打扰用户（拆烂摊子是常态），
      // 删调用之前就存在的节点要确认——那可能是用户建的
      const createdHere = new Set();
      // 要删的「用户已有节点」：不在执行循环里删，攒起来统一确认
      const userNodesToDelete = [];

      // 建节点的落点先一次算好。以前每个节点都调 slotInView()，它是
      // 「从视窗中心找第一个空位」——一次建 20 个时第 1 个落在正中间、
      // 后面往右往下挤，整块布局向右上溢出、左上角空一大片（2026-12-21 实测）。
      // 这里改成从可见区左上角整块铺，撞上已有节点就跳过那些格子。
      const nodeOpCount = orderedOps.filter((op) => String(op.op || "") === "node").length;
      let creationSlots = [];
      if (nodeOpCount > 1) {
        try {
          const area = graph.visibleRect?.() || null;
          const occupied = (graph.nodes?.value || []).map((n) => ({
            x: Number(n.position?.x) || 0,
            y: Number(n.position?.y) || 0,
            width: Number(n.data?.w) || 454,
            height: Number(n.data?.h) || 226,
          }));
          if (area && area.width > 0) {
            creationSlots = planCreationSlots(nodeOpCount, area, occupied) || [];
          }
        } catch {
          creationSlots = [];
        }
      }
      let slotCursor = 0;

      for (const op of orderedOps) {
        const i = Number.isInteger(op.__index) ? op.__index : 0;
        const kind = String(op.op || "");
        if (kind === "node") {
          const id = String(op.id || "").trim();
          const title = idToTitle.get(id) || id;
          const ref = String(op.ref || "").trim();
          // 优先用预规划好的落点（从可见区左上角整块铺）；只有一个节点、
          // 或者算不出可见区时，退回 slotInView 就近找空位
          const slot = creationSlots[slotCursor] || graph.slotInView?.() || { x: 0, y: 0 };
          slotCursor += 1;
          const nodeId = graph.addNode(slot);
          if (!nodeId) throw new Error(`建节点「${title}」失败`);
          const node = graph.findNode?.(nodeId);
          if (node) {
            node.data.workflow = ref ? "" : String(op.workflow || "");
            node.data.params = {};
          }
          if (!graph.renameNode?.(nodeId, title)) throw new Error(`改名「${title}」失败`);
          if (ref) {
            // 只取引用、不上传：文件本来就在服务器上
            const assetRef = await findAssetRef(ref);
            const items = assetRef ? (graph.itemsFromRefs?.([assetRef]) || []) : [];
            if (items.length) graph.appendItems?.(nodeId, items);
            else problems.push(`第 ${i + 1} 个操作：素材库里找不到「${ref}」，节点建了但没挂上素材`);
          }
          made.push({ title, nodeId });
          createdHere.add(nodeId);
        } else if (kind === "edge") {
          const from = findNodeByTitle(resolveName(op.from));
          const to = findNodeByTitle(resolveName(op.to));
          if (from && to) {
            graph.addEdge(from.id, null, to.id, null);
            // 连线只是画一条线，上游产物要**显式继承**到下游的输入素材里。
            // 漏了这一步：画布上有线、下游的 inputMedia 却是空的，
            // 跑起来拿不到参考图（真实翻车：3 个图连到同一个下游，节点上只显示 1 张输入）
            graph.inheritMedia?.(from.id, to.id);
            allEdges.push([resolveName(op.from), resolveName(op.to)]);
          } else {
            problems.push(`第 ${i + 1} 个操作：连线失败（节点还没建出来）`);
          }
        } else if (kind === "remove_edge") {
          const from = findNodeByTitle(resolveName(op.from));
          const to = findNodeByTitle(resolveName(op.to));
          if (from && to) {
            // 两个方向都认：模型偶尔把 from / to 说反。
            // 以前只匹配 source→target，方向反了就静默不删还回「已完成」，
            // 用户看到的就是「让它断线它说断好了，实际线还在」
            const hits = (graph.edges?.value || []).filter(
              (e) =>
                (e.source === from.id && e.target === to.id) ||
                (e.source === to.id && e.target === from.id)
            );
            if (hits.length) {
              graph.cutEdges?.(hits.map((e) => e.id));
            } else {
              problems.push(`第 ${i + 1} 个操作：「${op.from}」和「${op.to}」之间本来就没有连线`);
            }
          } else {
            problems.push(`第 ${i + 1} 个操作：找不到节点，没断开`);
          }
        } else if (kind === "remove_node") {
          const node = findNodeByTitle(resolveName(op.node));
          if (!node) {
            problems.push(`第 ${i + 1} 个操作：找不到节点，没删除`);
            continue;
          }
          // 自己这次刚建的：直接删。搭错了要拆掉重建是常态，
          // 每删一个都让用户点一次会把这条路彻底堵死
          if (createdHere.has(node.id)) {
            graph.deleteNode?.(node.id);
            continue;
          }
          // 调用之前就存在的节点：可能是用户建的，等所有操作跑完再统一问
          userNodesToDelete.push({ op, node, index: i });
        } else if (kind === "move") {
          // 单个节点挪位置：整理整张画布用 tidy_canvas，这个用来按用户
          // 说的顺序摆、或者微调某一个（tidy_canvas 会整张重排，改不了单个）
          const node = findNodeByTitle(resolveName(op.node));
          if (!node) { problems.push(`第 ${i + 1} 个操作：找不到要移动的节点`); continue; }
          // 支持两种写法：绝对坐标 x/y，或相对当前位置的偏移 dx/dy。
          // 相对写法是给模型用的常态——它常常不知道节点在哪，
          // 从 (0,0) 开始铺会把节点从原位置拽到画布原点（2026-12-21 实测）
          const curX0 = Number(node.position?.x) || 0;
          const curY0 = Number(node.position?.y) || 0;
          const hasDelta = Number.isFinite(Number(op.dx)) || Number.isFinite(Number(op.dy));
          const nx = hasDelta
            ? curX0 + (Number.isFinite(Number(op.dx)) ? Number(op.dx) : 0)
            : Number(op.x);
          const ny = hasDelta
            ? curY0 + (Number.isFinite(Number(op.dy)) ? Number(op.dy) : 0)
            : Number(op.y);
          if (!Number.isFinite(nx) || !Number.isFinite(ny)) {
            problems.push(`第 ${i + 1} 个操作：move 需要 x/y（绝对坐标）或 dx/dy（相对偏移）`);
            continue;
          }
          // 坐标必须在画布现有内容的合理范围里。模型看不到视窗坐标时会瞎编
          // （2026-12-21 实测：把节点挪到 (39000, -38000)，整片画布空掉），
          // 这种值一律拒绝，让它改用 tidy_canvas 或先 inspect 拿真实坐标
          const LIMIT = 200000;
          if (Math.abs(nx) > LIMIT || Math.abs(ny) > LIMIT) {
            problems.push(
              `第 ${i + 1} 个操作：坐标 (${Math.round(nx)}, ${Math.round(ny)}) 太离谱，已拒绝。`
              + "需要排布请用 tidy_canvas；要精确挪某个节点，先 inspect 拿它当前的坐标再在此基础上加减",
            );
            continue;
          }
          // 和现有内容比：跳到离所有人几十万像素外的地方必然是瞎编
          const others = (graph.nodes?.value || []).filter((n) => n.id !== node.id);
          if (others.length) {
            const near = others.some((n) => {
              const x = Number(n.position?.x) || 0;
              const y = Number(n.position?.y) || 0;
              return Math.abs(x - nx) < 20000 && Math.abs(y - ny) < 20000;
            });
            if (!near) {
              problems.push(
                `第 ${i + 1} 个操作：目标坐标 (${Math.round(nx)}, ${Math.round(ny)}) 离画布上所有节点都超过 2 万像素，`
                + "像是猜的，已拒绝。先 inspect 看节点当前位置，再按增量挪",
              );
              continue;
            }
          }
          const curX = Number(node.position?.x) || 0;
          const curY = Number(node.position?.y) || 0;
          // 单次位移上限：模型常用「从 (0,0) 开始整齐铺开」的写法，
          // 但画布坐标是绝对的——节点原本在 (9000, 5000)，一 move 到 (0,0)
          // 就凭空飞走 1 万像素，用户看到的就是「整片节点没了」
          //（2026-12-22 真实事故：8 个节点被铺到 (0,0)/(1200,1000)…，全部飞出视窗）。
          // 距离过大一律拒绝：挪一格两格没问题，跨区域搬家必须用 tidy_canvas
          const jump = Math.hypot(nx - curX, ny - curY);
          const MAX_JUMP = 3000;
          if (jump > MAX_JUMP) {
            problems.push(
              `第 ${i + 1} 个操作：把「${op.node}」从 (${Math.round(curX)}, ${Math.round(curY)}) `
              + `挪到 (${Math.round(nx)}, ${Math.round(ny)}) 要跨 ${Math.round(jump)} 像素，已拒绝。`
              + "这多半是把「从 (0,0) 开始铺」当成了绝对坐标——那样节点会整片飞走。"
              + `要在这个位置附近排布，请用相对偏移 dx/dy（比如 dx=${Math.round(nx - curX)}）；`
              + "要整体重排请用 tidy_canvas",
            );
            continue;
          }
          if (Math.abs(curX - nx) < 2 && Math.abs(curY - ny) < 2) {
            // 目标位置就是当前位置：模型多半是从 inspect 里读到坐标又原样写回来，
            // 以为自己「排」了一次。如实告诉它已经在那个位置，别算成功
            problems.push(
              `第 ${i + 1} 个操作：「${op.node}」已经在 (${Math.round(curX)}, ${Math.round(curY)})，`
              + "move 没产生任何变化。要调整顺序请给不同的坐标",
            );
            continue;
          }
          node.position = { x: Math.round(nx), y: Math.round(ny) };
        } else if (kind === "param" || kind === "prompt") {
          const node = findNodeByTitle(resolveName(op.node));
          if (!node) { problems.push(`第 ${i + 1} 个操作：找不到节点，参数没设上`); continue; }
          const params = { ...(node.data?.params || {}) };
          if (kind === "param" && op.__field) {
            const value = fitFieldValue(op.__field, op.value);
            params[op.__field.nodeId] = { ...(params[op.__field.nodeId] || {}), [op.__field.key]: value };
          } else if (kind === "prompt" && op.__text) {
            const fields = await getFields(String(node.data?.workflow || ""));
            const pf = promptFieldOf(fields);
            if (pf) params[pf.nodeId] = { ...(params[pf.nodeId] || {}), [pf.key]: op.__text };
          }
          graph.writeParams?.(node.id, params);
        } else if (kind === "copy") {
          const src = findNodeByTitle(resolveName(op.node || (op.nodes || [])[0]));
          if (!src) { problems.push(`第 ${i + 1} 个操作：找不到要复制的节点`); continue; }
          // 复制节点带上工作流和参数：用户说「照这个再建一个」时不用重新配
          const newId = graph.duplicateNodeCopy?.(src.id, 40, 40);
          if (newId) {
            const suffix = String(op.titleFromSuffix || "-副本");
            const title = String(op.titleFrom || `${src.data?.title || ""}${suffix}`);
            graph.renameNode?.(newId, title);
            made.push({ title, nodeId: newId });
          } else {
            problems.push(`第 ${i + 1} 个操作：复制「${src.data?.title}」失败`);
          }
        } else if (kind === "prompts") {
          const list = Array.isArray(op.nodes) ? op.nodes : [];
          for (const name of list) {
            const node = findNodeByTitle(resolveName(name));
            if (!node) { problems.push(`第 ${i + 1} 个操作：找不到节点「${name}」`); continue; }
            const fields = await getFields(String(node.data?.workflow || ""));
            const pf = promptFieldOf(fields);
            if (!pf) { problems.push(`「${name}」没有提示词字段`); continue; }
            const params = { ...(node.data?.params || {}) };
            params[pf.nodeId] = { ...(params[pf.nodeId] || {}), [pf.key]: op.__text };
            graph.writeParams?.(node.id, params);
          }
        }
      }

      // ranTitles 要在上面的循环里 push，必须提前声明
      // 续写开关自动补齐：段与段之间连了线（A→B 且 A、B 都是同一视频工作流），
      // 说明 B 是续写 A——这时 B 的「参考视频」开关必须打开，否则接不上上一段。
      // 这个开关以前完全靠模型自己记得，
      // 结果就是「续写链搭了、开关没开、每段都是独立开头」（反复发生的翻车）
      const chainPairs = allEdges.filter(([src, dst]) => {
        const a = findNodeByTitle(src);
        const b = findNodeByTitle(dst);
        if (!a || !b) return false;
        const wa = String(a.data?.workflow || "");
        const wb = String(b.data?.workflow || "");
        return wa && wa === wb && /video|视频|h3|minimax/i.test(wa + wb);
      });
      const autoSwitched = [];
      const switchMissed = [];
      for (const [src, dst] of chainPairs) {
        const node = findNodeByTitle(dst);
        if (!node) continue;
        const fields = await getFields(String(node.data?.workflow || ""));
        const sw = pickContinuationSwitch(fields, node.data?.workflow);
        if (!sw) {
          // 找不到续写开关字段：这个工作流可能本来就不支持续写，
          // 也可能是字段改了名。两种都要说给模型听，别静默跳过——
          // 静默跳过的结果就是「链搭了、开关没开、每段独立开头」还没人知道
          switchMissed.push(`${dst}（工作流里没找到续写开关字段，这条链接不上）`);
          continue;
        }
        const params = { ...(node.data?.params || {}) };
        const current = params[sw.nodeId]?.[sw.key];
        if (current === true || current === "true") continue;
        params[sw.nodeId] = { ...(params[sw.nodeId] || {}), [sw.key]: true };
        graph.writeParams?.(node.id, params);
        autoSwitched.push(`${dst}（续写「${src}」，已打开参考视频开关）`);
      }


      // 多源汇合检查：同一个下游被多个节点连进来时，image_list 类字段会把图全吃进去
      // 合成一张。用户说「各出一版」时这是错的（真实翻车：2 个角色连到同一个 Qwen，
      // 出来是一张图里四个人）。这里只在**多源且来源里有图片节点**时提示，
      // 不阻断执行——「合成一张」本身是合法需求，由模型自己判断要不要改。
      const fanIn = new Map();
      for (const [src, dst] of allEdges) {
        if (!fanIn.has(dst)) fanIn.set(dst, new Set());
        fanIn.get(dst).add(src);
      }
      const mergeWarnings = [];
      for (const [dst, srcs] of fanIn.entries()) {
        if (srcs.size < 2) continue;
        const imageSources = [...srcs].filter((name) => {
          const node = findNodeByTitle(name);
          const wf = String(node?.data?.workflow || "");
          return !wf || /image/i.test(wf);
        });
        if (imageSources.length >= 2) {
          // 只是如实说明「这些图会合成一张」，不下结论说要改——
          // 用户说「合成一张 / 同框」时这正是想要的，乱劝反而会把对的结构改错
          mergeWarnings.push(
            `「${dst}」被 ${srcs.size} 个来源连入（${[...srcs].join("、")}），`
            + "这些图会**合成一个产物**。如果用户要的是「各自出一版」而不是合成，"
            + "那应该是多条独立链；如果用户就是要合在一起，那这样是对的，不用改。"
          );
        }
      }

      // 回读：把每个新节点的真实状态回给模型，它据此判断结构对不对
      const report = made.map(({ title, nodeId }) => {
        const node = graph.findNode?.(nodeId);
        const params = node?.data?.params || {};
        const keys = Object.values(params).flatMap((bag) => Object.keys(bag || {}));
        const inputs = (graph.edges?.value || []).filter((e) => e.target === nodeId).length;
        return `${title}（上游 ${inputs} 条，参数 ${keys.join("/") || "无"}）`;
      });

      // 自动核对：照着模型提交的 ops 逐条回读画布，把「说做了但没做」的挑出来。
      // 这一步是让模型自己发现问题、而不是等用户说「不对劲」——以前
      // canvas_ops 回一句「已完成」它就信了，实际连线没继承素材、参数没落盘都不知道。
      const verifyGaps = [];
      for (const op of ops) {
        if (op.__skip) continue;
        const kind = String(op.op || "");
        if (kind === "node") {
          const title = idToTitle.get(String(op.id || "")) || String(op.id || "");
          if (!findNodeByTitle(title)) verifyGaps.push(`节点「${title}」没建出来`);
        } else if (kind === "edge") {
          const from = findNodeByTitle(resolveName(op.from));
          const to = findNodeByTitle(resolveName(op.to));
          if (!from || !to) continue;
          const linked = (graph.edges?.value || []).some(
            (e) => e.source === from.id && e.target === to.id
          );
          if (!linked) verifyGaps.push(`「${op.from}」→「${op.to}」这条线没连上`);
          else {
            // 连线是否真的把上游素材带下来了
            const fed = (graph.findNode?.(to.id)?.data?.inputMedia || []).length;
            const hasOwn = (from.data?.media || []).length > 0;
            if (hasOwn && !fed) verifyGaps.push(`「${op.from}」→「${op.to}」有线但素材没继承过去`);
          }
        } else if (kind === "param" && op.__field) {
          const node = findNodeByTitle(resolveName(op.node));
          const got = node?.data?.params?.[op.__field.nodeId]?.[op.__field.key];
          const want = fitFieldValue(op.__field, op.value);
          if (String(got ?? "") !== String(want)) {
            verifyGaps.push(`「${op.node}」的「${op.field}」没写进去（期望 ${want}，实际 ${got ?? "空"}）`);
          }
        } else if (kind === "prompt" && op.__text) {
          const node = findNodeByTitle(resolveName(op.node));
          const flat = Object.values(node?.data?.params || {}).flatMap((bag) => Object.values(bag || {}));
          if (!flat.some((v) => String(v) === op.__text)) {
            verifyGaps.push(`「${op.node}」的提示词没写进去`);
          }
        }
      }
      // 建了节点却没 run：画布搭好了但什么都没出，用户会以为卡住了。
      // 工具拿不到用户原话，所以不猜意图，只如实提醒一句
      const unrun = made
        .map((m) => m.title)
        .filter((t) => {
          const node = findNodeByTitle(t);
          return node && String(node.data?.workflow || "") && !ranTitles.includes(t);
        });
      const unrunNote = unrun.length
        ? `\n⚠️ 这些工作流节点建好了但**还没提交运行**：${unrun.join("、")}。`
          + "如果用户是让你出结果，补一条 run 操作；只是让他先看看结构就不用。"
        : "";

      const verifyNote = verifyGaps.length
        ? `\n❌ 回读核对发现 ${verifyGaps.length} 处和预期不一致：\n` +
          verifyGaps.map((g) => `  · ${g}`).join("\n") +
          "\n这些需要修正后再向用户汇报完成。"
        : "";

      const asyncNote = ranTitles.length
        ? `\n⚠️ 已提交运行 ${ranTitles.length} 个节点（${ranTitles.join("、")}），`
          + "但**产物是异步的、几十秒到几分钟才落库**。"
          + "现在去查素材库看不到这些新图，不代表失败；不要因此重跑或反复 inspect。"
          + "要拿产物可以告诉用户「正在跑，好了我告诉你」，或者用 run_node 之外的方式等待。"
        : "";
      const okCount = ops.filter((op) => !op.__skip).length;
      const problemNote = problems.length
        ? `\n⚠️ 有 ${problems.length} 个操作没做成（其余照常执行了，画布上已有的结构是有效的）：\n` +
          problems.map((p) => `  · ${p}`).join("\n") +
          "\n请只补这几条：用 canvas_ops 再提交需要修正的操作，不要推翻已经建好的部分，"
          + "也不要退回 add_node 手工一个个建。"
        : "";
      // 建了几个节点、几条线：用户只想知道这个。
      // 明细（每个节点的上游数 / 参数 / 各种警告）放 detail 里给模型看——
      // 整个 result 会被 json 序列化发给模型，前端卡片只显示 message。
      // 以前把这些全塞进 message，一个 9 节点的结构能刷出十几行，
      // 对话里全是被撑开的卡片
      const edgeCount = allEdges.length;
      const pendingNames = userNodesToDelete.map(({ node }) => node.data?.title || node.id);
      const summary =
        `已建 ${made.length} 个节点` + (edgeCount ? `、${edgeCount} 条连线` : "") + "。"
        + (autoSwitched.length ? "续写开关已自动打开。" : "")
        + (pendingNames.length ? `有 ${pendingNames.length} 个节点待确认删除。` : "");

      const detail =
        `已执行 ${okCount}/${ops.length} 个操作，新建 ${made.length} 个节点：\n` +
        (report.length ? report.join("\n") : "（没有新建节点）") +
        asyncNote +
        problemNote +
        (autoSwitched.length
          ? "\n✓ 已自动打开续写开关：" + autoSwitched.join("；")
          : "") +
        (switchMissed.length
          ? "\n⚠️ 这几条连线本该是续写，但没找到可打开的开关：\n"
            + switchMissed.map((w) => `  · ${w}`).join("\n")
            + "\n如果用户要的是续写，需要告诉用户这个工作流没有续写开关；"
            + "如果不是续写（两条独立链并列），忽略这条提醒。"
          : "") +
        verifyNote +
        unrunNote +
        (mergeWarnings.length
          ? "\n⚠️ 结构提醒：\n" + mergeWarnings.map((w) => `  · ${w}`).join("\n")
          : "");

      return {
        ok: true,
        message: summary,
        detail,
        // 有问题时摘要也要提一句，否则用户看到「已建 9 个节点」以为一切正常
        ...(problems.length || verifyGaps.length
          ? { warning: `有 ${problems.length + verifyGaps.length} 处没做成，详见 detail` }
          : {}),
        // 这些是「调用之前就存在」的节点，删它们要用户点头。
        // 上层拿到这个数组后弹一次确认，点「删除」再真正执行
        ...(userNodesToDelete.length
          ? {
              pendingDeletes: userNodesToDelete.map(({ node }) => ({
                id: node.id,
                title: node.data?.title || node.id,
              })),
            }
          : {}),
      };
    }
    case "disconnect_nodes": {
      const from = findNodeByTitle(args.from);
      const to = findNodeByTitle(args.to);
      if (!from) throw new Error(`找不到节点「${args.from}」`);
      if (!to) throw new Error(`找不到节点「${args.to}」`);
      if (from.id === to.id) throw new Error(`「${args.from}」和「${args.to}」是同一个节点`);
      // 两个方向都认：模型偶尔会把 from / to 说反，方向反了就如实断掉并说明
      const hits = (graph.edges?.value || []).filter(
        (edge) =>
          (edge.source === from.id && edge.target === to.id) ||
          (edge.source === to.id && edge.target === from.id),
      );
      if (!hits.length) {
        throw new Error(`「${args.from}」和「${args.to}」之间没有连线，无需断开`);
      }
      // cutEdges 断线后，useGraphMedia 的监听会按 sourceId 把这条上游
      // 之前贡献的输入素材从下游精确回收，不需要手动清
      const cut = graph.cutEdges?.(hits.map((edge) => edge.id)) || hits.length;
      const fed = (graph.findNode?.(to.id)?.data?.inputMedia || to.data?.inputMedia || []).length;
      return {
        ok: true,
        message:
          `已断开「${args.from}」和「${args.to}」之间的连线（${cut} 条），` +
          `这条上游贡献的输入素材已移除，「${args.to}」现在剩 ${fed} 张输入素材`,
      };
    }
    case "delete_node": {
      // 删全部 / 删某个工作流的全部：按名字删不干净（节点经常重名，
      // 55 个节点可能重名成 5 个名字，一轮最多删 5 个），这条路必须留着
      let plan;
      if (asBool(args.all)) {
        const want = String(args.workflow || "").trim();
        const nodes = (graph?.nodes?.value || []).filter((n) => {
          if (!want) return true;
          return normTitle(n.data?.workflow) === normTitle(want);
        });
        plan = {
          nodes,
          missing: [],
          media: nodes.filter((n) => (n.data?.media || []).length > 0).length,
          links: nodes.filter((n) =>
            (graph?.edges?.value || []).some((e) => e.source === n.id || e.target === n.id)
          ).length,
        };
      } else {
        // 支持一次删多个：每调一次都要用户点确认，删十个点十次没人受得了
        const titles = Array.isArray(args.nodeTitles) && args.nodeTitles.length
          ? args.nodeTitles
          : [args.nodeTitle];
        // 只能用精确名字：前缀 / 模糊匹配在这里是删错节点的风险来源
        plan = collectDeleteTargets(titles);
      }
      if (plan.missing.length && !plan.nodes.length) {
        const first = plan.missing[0];
        throw new Error(first.reason || nodeNotFound(first.title).message);
      }
      if (!plan.nodes.length) throw new Error("没有可删除的节点");
      // 不在这里删：交给上层弹一次确认。删节点的最终执行在
      // AgentPanel 的确认分支里（只有那里知道用户点没点「删除」）
      return {
        ok: true,
        pendingDelete: {
          ids: plan.nodes.map((n) => n.id),
          titles: plan.nodes.map((n) => n.data?.title || n.id),
          media: plan.media,
          links: plan.links,
          duplicated: plan.duplicated || [],
          missing: plan.missing,
        },
        message: "",
      };
    }
    case "remember_instruction": {
      // 长期规则写进设置的 agent_instructions：后端每轮都会把它拼进 system，
      // 不参与历史压缩，所以不会像对话内容那样被挤掉
      const text = String(args.instruction || "").trim();
      if (!text) throw new Error("要记住的规则是空的");
      if (text.length > 2000) throw new Error("单条规则太长了（上限 2000 字），说得简短一点");
      const cfg = await fetchAgentConfig();
      const current = String(cfg.instructions || "").trim();
      // 已经有了就不重复写。除了「一字不差」，还要识别「同一个意思换了个说法」——
      // 模型经常把一条规则拆成两条发出去（「不需要再询问」/「不要再询问，直接出图」），
      // 精确比对认不出，结果弹两次确认卡、用户只确认一张，长期指令里留一条半成品
      const existing = current.split("\n").map((line) => line.trim()).filter(Boolean);
      const dup = existing.find((line) => sameInstruction(line, text));
      if (dup) {
        return {
          ok: true,
          message:
            `这条已经记过了（已有：「${dup}」），没有重复添加。` +
            "如果是要补充细节，请把补充内容合并进同一条重新记，不要分两次发。",
        };
      }
      const next = current ? `${current}\n${text}` : text;
      await saveAgentConfig({
        providers: cfg.providers || [],
        default: cfg.default || {},
        instructions: next,
      });
      return {
        ok: true,
        message: `已把「${text}」写入长期指令，之后每次对话都会生效（用户可在「模型配置 → 长期指令」里修改）`,
      };
    }
    case "place_asset": {
      // 把一份素材摆到画布上：新建一个只装素材、不绑工作流的节点。
      // 和 attach_media 的区别就在这——那个是把文件塞进已有节点的输入，画布上不多东西
      const assetRef = await findAssetRef(args.filename);
      if (!assetRef) {
        throw new Error(`素材库里找不到「${args.filename}」，先用 inspect 确认真实文件名`);
      }
      const slot = graph.slotInView?.() || { x: 0, y: 0 };

      // 文本素材：建成**文本节点**，正文就是文件内容。
      // 不能走素材节点那条路——那边按图片 / 视频 / 音频归类，
      // .txt 会被兜底成 image，节点显示成一张坏掉的图（静默的错误展示）
      if (TEXT_FILE_RE.test(String(args.filename || ""))) {
        const viewParams = new URLSearchParams({
          filename: assetRef.filename,
          subfolder: assetRef.subfolder || "",
          type: assetRef.type || "output",
        });
        const res = await fetch(`/view?${viewParams.toString()}`);
        if (!res.ok) throw new Error(`读取文本素材「${args.filename}」失败`);
        const text = await res.text();
        const id = graph.spawnPromptNode?.(slot);
        if (!id) throw new Error("在画布上新建文本节点失败");
        const node = graph.findNode?.(id);
        if (!node) throw new Error("文本节点建好了但找不到它");
        node.data.text = text;
        const title = String(args.title || "").trim()
          || String(assetRef.filename || args.filename).replace(/\.[a-z0-9]+$/i, "");
        // autoTitle 关掉，否则产物落定时会被文件名覆盖
        node.data.title = title;
        node.data.autoTitle = false;
        return {
          ok: true,
          message:
            `已在画布上新建文本节点「${title}」，正文是 ${args.filename} 的内容（${text.length} 字）。` +
            "文本节点不绑工作流，可以连线给工作流节点当输入。",
        };
      }

      graph.captureUndo?.();
      const id = graph.addNode(slot);
      if (!id) throw new Error("在画布上新建素材节点失败");
      // 素材节点不绑工作流：它是纯容器，绑了工作流反而会让它去跑图
      const node = graph.findNode?.(id);
      if (node) {
        node.data.workflow = "";
        node.data.params = {};
      }
      // 只写引用、不上传：itemsFromRefs 按扩展名判断图片 / 视频 / 音频，
      // 不需要下载文件、也不依赖 /view 返回的 Content-Type
      const items = graph.itemsFromRefs?.([assetRef]) || [];
      const ok = items.length ? graph.appendItems?.(id, items) : false;
      if (!ok) {
        // 节点已经建出来了：告诉模型「节点还在」，别建议用户删掉重来——
        // 修的方式是补挂素材，不是删节点（2026-12-21 真实反馈：
        // 挂音频失败后 agent 让用户删节点，那个节点本来是好的）
        throw new Error(
          `节点「${args.title || args.filename}」建好了，但素材 ${args.filename} 没挂上去。`
          + "节点是好的，不用删——可以先 inspect 确认素材库里的真实文件名，或者换个格式重试。"
        );
      }
      const title = String(args.title || "").trim() || String(assetRef.filename || args.filename);
      const applied = graph.renameNode?.(id, title);
      if (!applied) throw new Error(`素材节点建好了但改名「${title}」失败`);
      return {
        ok: true,
        message:
          `已在画布上新建素材节点「${title}」，装着 ${args.filename}。` +
          "要让它把素材传给下游工作流，用 connect_nodes 把这个节点连给下游，然后只跑下游。",
      };
    }
    case "attach_media": {
      const node = findNodeByTitle(args.nodeTitle);
      if (!node) throw nodeNotFound(args.nodeTitle);
      // 节点已经有上游连线时，再挂素材只会让输入越叠越混（用户的真实诉求往往是
      // 「换参考图」，那应该断旧线连新线）。这里直接拒绝并指路，别默默塞进去
      const upstream = (graph.edges?.value || []).filter((edge) => edge.target === node.id);
      if (upstream.length) {
        const names = new Map((graph.nodes?.value || []).map((n) => [n.id, n.data?.title || n.id]));
        const list = upstream.map((e) => `「${names.get(e.source) || e.source}」`).join("、");
        throw new Error(
          `「${args.nodeTitle}」已经有上游连线（${list}），attach_media 只会往上叠加素材、不会替换。` +
          `想换参考素材请用 disconnect_nodes 断掉不要的那条，再把新素材用 place_asset 建成节点后 connect_nodes 连过来`
        );
      }
      // 同 place_asset：只写引用，不下载不上传
      const assetRef = await findAssetRef(args.filename);
      if (!assetRef) throw new Error(`素材库里找不到「${args.filename}」`);
      const items = graph.itemsFromRefs?.([assetRef]) || [];
      const ok = items.length ? graph.appendItems?.(node.id, items) : false;
      if (!ok) throw new Error(`挂载素材到「${args.nodeTitle}」失败`);
      return { ok: true, message: `已把「${args.filename}」挂到「${args.nodeTitle}」` };
    }
    default:
      throw new Error(`未知工具: ${name}`);
  }
}

// 明细的 params 是数组（[{node, key, value, ...}]），画布节点要的是
// {节点id: {字段: 值}}。这里转成画布格式，并把媒体字段排除掉——
// 媒体由素材堆栈接管，写进 params 反而会和节点上的素材打架
function paramsFromDetail(detail) {
  const rows = detail && Array.isArray(detail.params) ? detail.params : [];
  const out = {};
  for (const row of rows) {
    if (!row || !row.node || !row.key) continue;
    if (row.type === "image_list" || row.type === "image" || row.type === "video") continue;
    if (row.type === "audio") continue;
    out[row.node] = out[row.node] || {};
    out[row.node][row.key] = row.value;
  }
  return out;
}

// 把这次生成的产物摆到画布上：新开一个节点，素材直接用现成的 /view 引用。
// 返回是否真的加上了：调用方据此给用户一句提示，
// 不然取不到素材时按钮点下去毫无反应。
//
// 能还原的尽量还原：绑上当时用的工作流、把实际提交的参数写进节点，
// 这样节点面板里看到的就是这次对话里跑的配置，点「运行」就能复现。
function addResultToCanvas(res) {
  const items = graph.itemsFromRefs?.(res.refs || []);
  if (!items || !items.length) return false;
  // 单独进撤销栈：加错了能 Ctrl+Z 退回去
  graph.captureUndo?.();
  // 落在当前视窗中心，并复用画布的占位计算：被占用了就往下挪，不会压在已有节点上
  const slot = graph.slotInView?.() || { x: (graph.viewport?.value?.x || 0) + 240, y: (graph.viewport?.value?.y || 0) + 180 };
  const id = graph.addNode(slot);
  if (!id) return false;
  graph.appendItems?.(id, items);

  const node = graph.findNode?.(id);
  if (node) {
    // 1. 绑定当时用的工作流：不绑的话节点挂的是列表第一个工作流，
    //    参数名对不上，面板会显示成一堆不相干的字段
    if (res.workflow) node.data.workflow = res.workflow;
    // 2. 参数：提示词 / 比例 / 种子 / 开关都还原成当时提交的值
    const params = paramsFromDetail(res.detail);
    if (Object.keys(params).length) graph.writeParams?.(id, params);
  }

  // 节点标题：单个产物用资产名命名（去掉扩展名），如「ComfyUI_Krea2_00037_.png」
  // → 「ComfyUI_Krea2_00037_」，一眼对上文件；多个产物时装不下，
  // 退回工作流名 / 标签（取素材时是「素材」）
  const refs = res.refs || [];
  const assetName =
    refs.length === 1
      ? String(refs[0].name || refs[0].filename || "").replace(/\.[a-z0-9]+$/i, "").trim()
      : "";
  const title = assetName || res.label || res.workflow;
  if (title) graph.renameNode?.(id, title);
  return true;
}

// 把文本产物摆到画布上：新建一个纯文本节点（不是工作流节点）。
// 文本节点只装提示词、不绑工作流，之后可以连线给工作流节点当输入
function addTextToCanvas(text, label = "") {
  const value = String(text || "");
  if (!value.trim()) return false;
  // 和图片产物同一套占位：落在视窗中心，撞上已有节点会往下挪
  const slot = graph.slotInView?.() || { x: 0, y: 0 };
  // spawnPromptNode 内部已经 captureUndo(true)，加错了能 Ctrl+Z 退回去
  const id = graph.spawnPromptNode?.(slot);
  if (!id) return false;
  const node = graph.findNode?.(id);
  if (!node) return false;
  node.data.text = value;
  // 标题用工作流名（反推 / 打标…），一眼看出这段字是哪来的。
  // autoTitle 关掉，否则产物落定时会被文件名覆盖
  if (label) {
    node.data.title = label;
    node.data.autoTitle = false;
  }
  return true;
}

async function runToolOp(op) {
  if (op.state === "running" || op.state === "done") return;
  op.state = "running";
  op.result = null;
  // 每个工具操作单独进撤销栈：AI 改错了能 Ctrl+Z 退回去，和手动操作一致
  graph.captureUndo?.();
  let result;
  try {
    result = await executeTool(op.name, op.args);
  } catch (err) {
    result = { error: true, message: err.message };
  }
  // 先把最新画布上报后端再回传结果：否则助手下一步 list_nodes / get_node
  // 读到的还是执行前的旧快照，会出现「刚建好却说画布是空的」
  try {
    await graph.reportCanvasSnapshot?.();
  } catch {
    /* 上报失败不影响工具结果 */
  }
  // canvas_ops 里要删「调用之前就存在」的节点：这部分不能自己删，得先问用户。
  // 这里**不回传**结果——回传了这个 command_id 就完成结算，之后没法再补确认
  if (
    (result && Array.isArray(result.pendingDeletes) && result.pendingDeletes.length)
    || (result && result.pendingDelete)
  ) {
    op.result = result;
    op.state = "waiting";
    return result;
  }
  await finishToolResult(op, result);
  return result;
}

// 把执行结果回传后端，唤醒挂起的工具循环
async function finishToolResult(op, result) {
  op.result = result;
  op.state = "done";
  try {
    await reportToolResult({
      canvas: graph.canvasIdOf?.() || "",
      command_id: op.commandId,
      result,
    });
  } catch {
    /* 回传失败时后端会超时，不影响前端展示 */
  }
}

// 忽略：除了把卡片标成已忽略，还得告诉后端，否则它会一直挂着等这个结果
// （后端最多等 300 秒才超时，期间这条对话就一直是「卡住」的状态）
function dismissOps(ops) {
  for (const op of ops || []) {
    if (op.state !== "pending") continue;
    op.state = "dismissed";
    reportToolResult({
      canvas: graph.canvasIdOf?.() || "",
      command_id: op.commandId,
      result: { dismissed: true, message: "用户忽略了该操作，没有执行" },
    }).catch(() => {});
  }
}

// 任务卡上的「中断」：只停当前这个工作流，对话继续
async function stopGenerating(msg) {
  if (!msg.generating || msg.stopping) return;
  msg.stopping = true;
  try {
    const res = await stopAgent({ canvas: graph.canvasIdOf?.() || "" });
    const data = await res.json().catch(() => ({}));
    if (data.action === "idle") {
      // 任务其实已经跑完了，只是结果还没推下来：等 SSE 推 result，别把卡片清早了
      msg.stopping = false;
      return;
    }
    msg.generating = null;
    // 复位：同一条消息后面再跑生成时，按钮不能还停在「中断中…」
    msg.stopping = false;
    toast("已中断");
  } catch {
    msg.stopping = false;
    toast.error("中断失败，请重试");
  }
}

  // ask_user 的回答：不走 executeTool（它不改画布，也没有对应的画布动作），
  // 直接把用户的选择当作工具结果回传，唤醒后端挂起的循环。
  // 跳过时给 skipped: true —— 模型据此知道「用户不想回答」，别再追问同一件事
  // 删除 / 记忆这类：用户点「确认」之后真正执行工具。
  // runToolOp 内部已经把**执行结果**回传给后端了（「已删除节点 X」），
  // 所以这里不能再走 answerAsk——那条路会回传「用户选了 yes」，
  // 把真实结果覆盖掉，模型以为没执行，inspect 一看节点还在就再删一次
  //（2026-12-21 真实翻车：同一个节点弹了两次删除确认）。
  async function answerConfirm(op) {
    if (!op || op.state === "done") return;
    await runToolOp(op);
  }

  async function answerAsk(op, answer) {
    if (!op || op.state === "done") return;
    op.state = "done";
    let payload;
    if (answer && answer.dismissed) {
      // 明确的「不要」：和跳过不同，这是用户对某个动作投了反对票。
      // 后端按 dismissed 记进「拒绝过的规则」，之后同一件事不再追问；
      // 模型也必须知道这是被拒绝，不能理解成「用户回答了一个选项」
      payload = {
        ok: true,
        dismissed: true,
        message: "用户明确选择不要这个操作。不要重复问，也不要说成已经执行了。",
      };
    } else if (answer && answer.skipped) {
      payload = {
        ok: true,
        skipped: true,
        message:
          "用户跳过了这个问题，没有给出选择。不要重复问同一件事——"
          + "按你认为最合理的方式继续，并在回复里说明你替他做了什么决定。",
      };
    } else {
      payload = {
        ok: true,
        choice: String(answer?.custom || "").trim() || undefined,
        picked: Array.isArray(answer?.picked) && answer.picked.length ? answer.picked : undefined,
        message: "",
      };
    }
    if (!payload.message) {
      const parts = [];
      if (payload.picked) parts.push(`选了：${payload.picked.join("、")}`);
      if (payload.choice) parts.push(`用户自己填的：${payload.choice}`);
      payload.message = `用户的回答 —— ${parts.join("；") || "（没有选择）"}`;
    }
    op.result = payload;
    try {
      await reportToolResult({
        canvas: graph.canvasIdOf?.() || "",
        command_id: op.commandId,
        result: payload,
      });
    } catch {
      /* 回传失败后端会超时，不影响前端展示 */
    }
  }

  return {
    answerAsk,
    finishToolResult,
    answerConfirm,
    addResultToCanvas,
    addTextToCanvas,
    runToolOp,
    dismissOps,
    stopGenerating,
    resolveNodeTitle,
  };
}
