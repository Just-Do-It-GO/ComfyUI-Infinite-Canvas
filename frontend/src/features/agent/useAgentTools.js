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
import { fetchAgentConfig, reportToolResult, saveAgentConfig, stopAgent } from "./api.js";

export function useAgentTools() {
  const graph = inject("canvasGraph");

// 名字匹配用的归一化：去掉所有空白和零宽字符，再忽略大小写。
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
// 删节点不可撤销，名字差一个字就可能删错另一个节点；同名多个也直接拒绝。
function exactNode(title) {
  const wanted = String(title || "").trim();
  if (!wanted) return { node: null, reason: "节点名为空" };
  if (typeof graph?.findNodeByTitle === "function") {
    const hit = graph.findNodeByTitle(wanted);
    if (hit) return { node: hit };
  }
  const list = graph?.nodes?.value || [];
  const key = normTitle(wanted);
  if (!key) return { node: null, reason: "节点名为空" };
  const exact = list.filter((n) => normTitle(n.data?.title) === key);
  if (exact.length === 1) return { node: exact[0] };
  if (exact.length > 1) {
    return { node: null, reason: `画布上有 ${exact.length} 个同名节点「${wanted}」，请先改名再删` };
  }
  return { node: null, reason: "" };
}

// 确认卡上显示「实际要删的是哪一个」：模型给的名字可能只是前缀或带了说明
function resolveNodeTitle(title) {
  return exactNode(title).node?.data?.title || "";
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
async function fetchAssetFile(filename) {
  for (const type of ["input", "output"]) {
    const params = new URLSearchParams({ type, q: filename, limit: "10" });
    const data = await fetchAssets(params).catch(() => null);
    const hit = (data?.files || []).find((a) => a.filename === filename);
    if (!hit) continue;
    // 原图走 ComfyUI 的 /view 接口
    const viewParams = new URLSearchParams({
      filename: hit.filename,
      subfolder: hit.subfolder || "",
      type: hit.type || type,
    });
    const fileRes = await fetch(`/view?${viewParams.toString()}`);
    if (!fileRes.ok) continue;
    const blob = await fileRes.blob();
    return new File([blob], filename, { type: blob.type || "image/png" });
  }
  return null;
}

// 把模型给的值对齐到字段的真实取值：下拉框必须是选项原文。
// 模型常把「16:9 (Widescreen)」写成「16:9」，写进参数后提交时会被 ComfyUI 校验拒掉，
// 而且报错里看不出是哪个字段，所以在写入前先宽松匹配一次，匹配不上直接报错。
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
async function preflightRun(node) {
  const label = node.data?.title || "节点";
  const workflow = String(node.data?.workflow || "");
  if (!workflow) return `「${label}」还没有选择工作流`;
  const fields = await loadWorkflowFields(workflow);
  if (!fields.length) return `「${label}」的工作流「${workflow}」查不到字段，名字可能不对`;

  const params = node.data?.params || {};
  const value = (f) => params[f.nodeId]?.[f.key];
  const missing = [];

  // 提示词：有 textarea 字段就必须填
  const promptField = fields.find((f) => f.type === "textarea" || f.type === "text");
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
      const pf = promptFields.find((f) => f.type === "textarea" || f.type === "text");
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

      // 运行前把必填项查一遍（提示词 + 没有默认值的字段），缺了就不许跑
      const blocked = await preflightRun(node);
      if (blocked) throw new Error(blocked);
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
            : `已提交运行「${args.nodeTitle}」（异步，立即返回，只提交了这一个节点），结果会填到这个节点`,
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
            : `「${args.nodeTitle}」自身已有 ${ownCount} 张产物，已派发一个新的下游节点运行，`
              + "结果落在新节点上（画布上会多出一个节点）",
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
      // 执行顺序很重要：必须先把节点和连线全部落好，最后才 run。
      // 模型经常把 run 写在 edge 前面，那样提交时还没有连线，
      // waitUpstreamsFree 查不到上游 → 直接拿空输入去跑（真实翻车）。
      // 这里把 run/wait 挪到最后，其他操作保持原顺序。
      const orderedOps = [
        ...ops.filter((op) => !op.__skip && op.op !== "run" && op.op !== "wait"),
        ...ops.filter((op) => !op.__skip && (op.op === "run" || op.op === "wait")),
      ];

      graph.captureUndo?.();
      const made = [];
      const allEdges = [];

      for (const op of orderedOps) {
        const i = Number.isInteger(op.__index) ? op.__index : 0;
        const kind = String(op.op || "");
        if (kind === "node") {
          const id = String(op.id || "").trim();
          const title = idToTitle.get(id) || id;
          const ref = String(op.ref || "").trim();
          // slotInView(width, height) 只认两个数；以前传 {offset:i} 进去，
          // width 变成对象 → 坐标算成 NaN → 所有节点叠在同一处。
          // 每次建之前重新算：addNode 之后占用区变了，下一次要落新空位
          const slot = graph.slotInView?.() || { x: 0, y: 0 };
          const nodeId = graph.addNode(slot);
          if (!nodeId) throw new Error(`建节点「${title}」失败`);
          const node = graph.findNode?.(nodeId);
          if (node) {
            node.data.workflow = ref ? "" : String(op.workflow || "");
            node.data.params = {};
          }
          if (!graph.renameNode?.(nodeId, title)) throw new Error(`改名「${title}」失败`);
          if (ref) {
            const file = await fetchAssetFile(ref);
            if (file) graph.appendMedia?.(nodeId, [file]);
            else problems.push(`第 ${i + 1} 个操作：素材库里找不到「${ref}」，节点建了但没挂上图`);
          }
          made.push({ title, nodeId });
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
          if (node) graph.deleteNode?.(node.id);
        } else if (kind === "param" || kind === "prompt") {
          const node = findNodeByTitle(resolveName(op.node));
          if (!node) { problems.push(`第 ${i + 1} 个操作：找不到节点，参数没设上`); continue; }
          const params = { ...(node.data?.params || {}) };
          if (kind === "param" && op.__field) {
            const value = fitFieldValue(op.__field, op.value);
            params[op.__field.nodeId] = { ...(params[op.__field.nodeId] || {}), [op.__field.key]: value };
          } else if (kind === "prompt" && op.__text) {
            const fields = await getFields(String(node.data?.workflow || ""));
            const pf = fields.find((f) => f.type === "textarea" || f.type === "text");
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
            const pf = fields.find((f) => f.type === "textarea" || f.type === "text");
            if (!pf) { problems.push(`「${name}」没有提示词字段`); continue; }
            const params = { ...(node.data?.params || {}) };
            params[pf.nodeId] = { ...(params[pf.nodeId] || {}), [pf.key]: op.__text };
            graph.writeParams?.(node.id, params);
          }
        } else if (kind === "wait") {
          const node = findNodeByTitle(resolveName(op.node));
          if (!node) continue;
          const limit = Math.min(Math.max(Number(op.timeout) || 180, 5), 900) * 1000;
          const started = Date.now();
          const before = (graph.findNode?.(node.id)?.data?.media || []).length;
          while (Date.now() - started < limit) {
            const current = graph.findNode?.(node.id);
            if (!current) break;
            const media = (current.data?.media || []).length;
            const status = graph.runStates?.[node.id]?.status || "";
            if (media > before || (!status && media > 0)) break;
            if (status === "error") break;
            await new Promise((r) => setTimeout(r, 2000));
          }
        } else if (kind === "run") {
          const node = findNodeByTitle(resolveName(op.node));
          if (node) {
            const blocked = await preflightRun(node);
            if (blocked) {
              problems.push(`第 ${i + 1} 个操作没运行：${blocked}`);
              continue;
            }
            ranTitles.push(node.data?.title || resolveName(op.node));
            // 先清掉旧产物再跑：run_node 一直是这么做的，canvas_ops 漏了这一步。
            // 不清的话节点上会留着上一次的图，新结果再补一张 → 同一个节点两张图
            //（真实翻车：Krea2 节点显示 2 张一样的立绘）
            graph.setNodeMedia?.(node.id, []);
            Promise.resolve(graph.runShotNode(node.id)).catch((err) => {
              toast.error(`「${node.data?.title}」提交失败：${err?.message || err}`);
            });
          } else {
            problems.push(`第 ${i + 1} 个操作：找不到节点，没提交运行`);
          }
        }
      }

      // ranTitles 要在上面的循环里 push，必须提前声明
      // 续写开关自动补齐：段与段之间连了线（A→B 且 A、B 都是同一视频工作流），
      // 说明 B 是续写 A——这时 B 的「参考视频」开关必须打开，否则接不上上一段。
      // 以前只有 build_chain 会自动开，用 canvas_ops 时全靠模型记得，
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
      for (const [src, dst] of chainPairs) {
        const node = findNodeByTitle(dst);
        if (!node) continue;
        const fields = await getFields(String(node.data?.workflow || ""));
        const sw = fields.find(
          (f) => f.type === "switch" && /参考视频|参考|reference|video/i.test(String(f.label || f.key))
        );
        if (!sw) continue;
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
      return {
        ok: true,
        message:
          `已执行 ${okCount}/${ops.length} 个操作，新建 ${made.length} 个节点：\n` +
          (report.length ? report.join("\n") : "（没有新建节点）") +
          asyncNote +
          problemNote +
          (autoSwitched.length
            ? "\n✓ 已自动打开续写开关：" + autoSwitched.join("；")
            : "") +
          verifyNote +
          unrunNote +
          (mergeWarnings.length
            ? "\n⚠️ 结构提醒：\n" + mergeWarnings.map((w) => `  · ${w}`).join("\n")
            : ""),
      };
    }
    case "build_chain": {
      // 一次搭好多段生成链。为什么要有这个工具：
      // 手工建 N 段 = add_node×N + connect_nodes×(2N-1) + set_param×N 起步，
      // 十几个调用里只要错一处（漏连参考图、忘了串链、字段名写错），
      // 出来的就是角色走样、续写接不上的废片，而模型自己发现不了。
      // 这些结构性的东西由代码保证，模型只负责说清「几段、什么提示词」。
      const workflow = String(args.workflow || "").trim();
      if (!workflow) throw new Error("build_chain 需要 workflow（每段用哪个工作流）");
      const count = Math.max(1, Math.min(Number(args.count) || 0, 20));
      if (!count) throw new Error("build_chain 需要 count（建几段）");
      const prompts = Array.isArray(args.prompts) ? args.prompts.map((p) => String(p ?? "")) : [];
      if (prompts.length !== count) {
        throw new Error(
          `prompts 有 ${prompts.length} 条，但 count 是 ${count}——必须一一对应，` +
          "每段写一条完整的提示词（不要用「5」这类参数值凑数）"
        );
      }
      const empty = prompts.findIndex((p) => !p.trim());
      if (empty >= 0) throw new Error(`第 ${empty + 1} 段的提示词是空的`);

      const fields = await loadWorkflowFields(workflow);
      if (!fields.length) throw new Error(`工作流「${workflow}」没有可填字段，检查是否配置正确`);
      const promptField = fields.find((f) => f.type === "textarea" || f.type === "text");
      if (!promptField) throw new Error(`工作流「${workflow}」没有提示词字段`);

      // 参数按 label 匹配：H3 的 key「value」既是提示词又是时长，只按 key 会写错地方
      const sharedParams = [];
      for (const [rawKey, rawValue] of Object.entries(args.params || {})) {
        const field =
          fields.find((f) => f.label === rawKey) ||
          fields.filter((f) => f.key === rawKey).find((f) => f.type !== "textarea" && f.type !== "text");
        if (!field) throw new Error(`工作流「${workflow}」没有参数「${rawKey}」，可用：${fields.map((f) => f.label || f.key).join("、")}`);
        const value = fitFieldValue(field, rawValue);
        sharedParams.push([field, value]);
      }

      // 参考图节点：名字必须真实存在，否则「连上了但没连上」
      const refNames = (Array.isArray(args.refs) ? args.refs : []).map((r) => String(r ?? "").trim()).filter(Boolean);
      const refNodes = [];
      for (const name of refNames) {
        const node = findNodeByTitle(name);
        if (!node) throw new Error(`找不到参考图节点「${name}」，先用 add_image_node 把它放到画布上`);
        refNodes.push(node);
      }

      graph.captureUndo?.();
      const prefix = String(args.titlePrefix || "").trim() || workflow;
      const created = [];
      for (let i = 0; i < count; i += 1) {
        const slot = graph.slotInView?.() || { x: 0, y: 0 };
        const id = graph.addNode(slot);
        if (!id) throw new Error(`第 ${i + 1} 段建节点失败`);
        const node = graph.findNode?.(id);
        if (node) {
          node.data.workflow = workflow;
          node.data.params = {};
        }
        const title = `${prefix}${i + 1}`;
        if (!graph.renameNode?.(id, title)) throw new Error(`第 ${i + 1} 段改名失败`);
        created.push({ id, title });
      }

      // 续写开关：工作流有「参考视频」这类 switch 字段时，第 2 段起必须打开，
      // 否则上一段的产物接不上，续写链等于白串。
      // 以前漏了这一步，链路结构搭对了、跑出来的每段却都是独立开头。
      const chainOn = args.chain !== false;
      const videoSwitch = chainOn
        ? fields.find(
            (f) => f.type === "switch" && /参考视频|参考|reference|video/i.test(String(f.label || f.key))
          )
        : null;

      // 填提示词与参数：直接把 params 写进节点的字段树
      for (let i = 0; i < count; i += 1) {
        const target = graph.findNode?.(created[i].id);
        if (!target) continue;
        const params = {};
        params[promptField.nodeId] = { [promptField.key]: prompts[i] };
        for (const [field, value] of sharedParams) {
          params[field.nodeId] = { ...(params[field.nodeId] || {}), [field.key]: value };
        }
        // 第 2 段起打开续写开关（第 1 段没有上一段可接）
        if (videoSwitch && i > 0) {
          params[videoSwitch.nodeId] = { ...(params[videoSwitch.nodeId] || {}), [videoSwitch.key]: true };
        }
        graph.writeParams?.(target.id, params);
      }

      // 参考图连到**每一段**——这是多段保持角色一致的关键，由代码保证不漏
      for (const ref of refNodes) {
        for (const seg of created) graph.addEdge(ref.id, null, seg.id, null);
      }
      // 段与段串链：续写靠这条线把上一段产物喂给下一段
      if (args.chain !== false) {
        for (let i = 1; i < created.length; i += 1) {
          graph.addEdge(created[i - 1].id, null, created[i].id, null);
        }
      }

      // 建完回读一遍真实状态：不靠"我以为"，靠"我查过"
      const report = created.map((seg, i) => {
        const node = graph.findNode?.(seg.id);
        const own = (node?.data?.params || {});
        const promptText = String(own[promptField.nodeId]?.[promptField.key] ?? "");
        const inputCount = (node?.data?.inputMedia || []).length;
        const edgesIn = (graph.edges?.value || []).filter((e) => e.target === seg.id).length;
        return `${seg.title}（提示词 ${promptText.length} 字，上游 ${Math.max(inputCount, edgesIn)} 条）`;
      });

      if (args.run) {
        for (const seg of created) {
          Promise.resolve(graph.runShotNode(seg.id)).catch((err) => {
            toast.error(`「${seg.title}」提交失败：${err?.message || err}`);
          });
        }
      }

      return {
        ok: true,
        message:
          `已建 ${count} 段「${workflow}」：${report.join("；")}。` +
          (refNodes.length ? `参考图「${refNodes.map((n) => n.data?.title).join("、")}」已连到每一段。` : "") +
          (args.chain !== false && count > 1 ? "各段已串成链（段1→段2→…）。" : "") +
          (args.run ? "已提交运行。" : "还没运行，要跑就说一声。"),
      };
    }
    case "build_parallel": {
      // 每个源节点各建一条独立的链。为什么要有这个工具：
      // 用户说「这三张图各出一版四视图」时，如果让模型手工建，
      // 它很容易把三个源都连到**同一个**下游节点——而 Qwen_2.1 的 image_paths
      // 是 image_list，会把三张图一起喂进去合成一张，和「每个各出一版」完全不同
      //（2026-12-19 真实翻车：6 个节点变成了 4 个，三张图挤在一个节点里）
      const sources = (Array.isArray(args.sources) ? args.sources : [])
        .map((x) => String(x ?? "").trim())
        .filter(Boolean);
      if (!sources.length) throw new Error("build_parallel 需要 sources（每条链的起点节点名）");
      const segments = Array.isArray(args.segments) ? args.segments : [];
      if (!segments.length) throw new Error("build_parallel 需要 segments（至少一段）");

      // 先校验全部输入再动手：建到一半失败会留下半拉子画布
      const sourceNodes = sources.map((name) => {
        const node = findNodeByTitle(name);
        if (!node) throw new Error(`找不到源节点「${name}」`);
        return node;
      });

      const plans = [];
      for (let si = 0; si < segments.length; si += 1) {
        const seg = segments[si] || {};
        const workflow = String(seg.workflow || "").trim();
        if (!workflow) throw new Error(`第 ${si + 1} 段没写 workflow`);
        const bySource = Array.isArray(seg.promptBySource) ? seg.promptBySource : null;
        if (bySource && bySource.length !== sources.length) {
          throw new Error(
            `第 ${si + 1} 段 promptBySource 有 ${bySource.length} 条，但 sources 是 ${sources.length} 个——必须一一对应`
          );
        }
        const fields = await loadWorkflowFields(workflow);
        if (!fields.length) throw new Error(`工作流「${workflow}」没有可填字段`);
        const promptField = fields.find((f) => f.type === "textarea" || f.type === "text");
        const parms = [];
        for (const [rawKey, rawValue] of Object.entries(seg.params || {})) {
          const field =
            fields.find((f) => f.label === rawKey) ||
            fields.filter((f) => f.key === rawKey).find((f) => f.type !== "textarea" && f.type !== "text");
          if (!field) throw new Error(`工作流「${workflow}」没有参数「${rawKey}」`);
          parms.push([field, fitFieldValue(field, rawValue)]);
        }
        plans.push({
          workflow,
          suffix: String(seg.titleSuffix || workflow).trim(),
          prompt: String(seg.prompt || ""),
          bySource,
          fields,
          promptField,
          parms,
        });
      }

      graph.captureUndo?.();
      const linkSegments = args.segmentLink !== false;
      const refFromSource = args.refFromSource === true;
      const created = [];  // [[nodeId, title]] 每条链一组

      for (let srcIdx = 0; srcIdx < sources.length; srcIdx += 1) {
        const sourceNode = sourceNodes[srcIdx];
        const sourceTitle = sourceNode.data?.title || sources[srcIdx];
        const lane = [];
        for (let segIdx = 0; segIdx < plans.length; segIdx += 1) {
          const plan = plans[segIdx];
          const id = graph.addNode(graph.slotInView?.() || { x: 0, y: 0 });
          if (!id) throw new Error(`建「${sourceTitle}${plan.suffix}」失败`);
          const node = graph.findNode?.(id);
          if (node) {
            node.data.workflow = plan.workflow;
            node.data.params = {};
          }
          const title = `${sourceTitle}${plan.suffix}`;
          if (!graph.renameNode?.(id, title)) throw new Error(`改名「${title}」失败`);

          const params = {};
          const promptText = plan.bySource ? plan.bySource[srcIdx] : plan.prompt;
          if (plan.promptField && String(promptText || "").trim()) {
            params[plan.promptField.nodeId] = { [plan.promptField.key]: String(promptText) };
          }
          for (const [field, value] of plan.parms) {
            params[field.nodeId] = { ...(params[field.nodeId] || {}), [field.key]: value };
          }
          graph.writeParams?.(id, params);
          lane.push({ id, title, promptText: String(promptText || "") });
        }
        created.push(lane);

        // 连线：每条链只连自己的源，绝不跨链
        if (refFromSource) {
          // 每一段都直连源（多段视频保持角色一致的场景）
          for (const seg of lane) graph.addEdge(sourceNode.id, null, seg.id, null);
        } else {
          graph.addEdge(sourceNode.id, null, lane[0].id, null);
          if (linkSegments) {
            for (let i = 1; i < lane.length; i += 1) {
              graph.addEdge(lane[i - 1].id, null, lane[i].id, null);
            }
          }
        }
      }

      if (args.run) {
        for (const lane of created) {
          for (const seg of lane) {
            Promise.resolve(graph.runShotNode(seg.id)).catch((err) => {
              toast.error(`「${seg.title}」提交失败：${err?.message || err}`);
            });
          }
        }
      }

      // 回读：确认每条链的连线和提示词都真的落了
      const total = created.reduce((sum, lane) => sum + lane.length, 0);
      const report = created.map((lane, i) => {
        const head = lane[0];
        const inEdges = (graph.edges?.value || []).filter((e) => e.target === head.id).length;
        const ok = inEdges >= 1;
        return `${sources[i]} → ${lane.map((s) => s.title).join(" → ")}${ok ? "" : "（⚠️ 没连上）"}`;
      });

      return {
        ok: true,
        message:
          `已建 ${created.length} 条独立链、共 ${total} 个节点：\n${report.join("\n")}` +
          (refFromSource ? "\n（每段都直连源节点）" : "") +
          (args.run ? "\n已提交运行。" : "\n还没运行。"),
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
      // 只能用精确名字：前缀 / 模糊匹配在这里是删错节点的风险来源
      const found = exactNode(args.nodeTitle);
      if (!found.node) throw new Error(found.reason || nodeNotFound(args.nodeTitle).message);
      graph.deleteNode(found.node.id);
      return { ok: true, message: `已删除节点「${found.node.data?.title || args.nodeTitle}」` };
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
    case "add_image_node": {
      // 真正「把图放到画布上」：新建一个只装图、不绑工作流的图片节点。
      // 和 attach_media 的区别就在这——那个是把文件塞进已有节点的输入，画布上不多东西
      const file = await fetchAssetFile(args.filename);
      if (!file) throw new Error(`素材库里找不到「${args.filename}」，先用 inspect 确认真实文件名`);
      const slot = graph.slotInView?.() || { x: 0, y: 0 };
      graph.captureUndo?.();
      const id = graph.addNode(slot);
      if (!id) throw new Error("在画布上新建图片节点失败");
      // 图片节点不绑工作流：它是纯素材容器，绑了工作流反而会让它去跑图
      const node = graph.findNode?.(id);
      if (node) {
        node.data.workflow = "";
        node.data.params = {};
      }
      // 传 File 本身而不是 {...file}：展开会把 File 变成普通对象，
      // 丢失原型上的 type 取值语义，appendMedia → filesToPlaceholders 里
      // file.type.startsWith(...) 直接抛 "Cannot read properties of undefined"（2026-12-18 实测）
      const ok = graph.appendMedia?.(id, [file]);
      if (!ok) throw new Error(`节点建好了但图片没挂上去：${args.filename}`);
      const title = String(args.title || "").trim() || String(file.name || args.filename);
      const applied = graph.renameNode?.(id, title);
      if (!applied) throw new Error(`图片节点建好了但改名「${title}」失败`);
      return {
        ok: true,
        message:
          `已在画布上新建图片节点「${title}」，装着 ${args.filename}。` +
          "要让它给下游供图，用 connect_nodes 把这个节点连给下游工作流节点，然后只跑下游。",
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
          `想换参考图请用 disconnect_nodes 断掉不要的那条，再把新图用 add_image_node 建成节点后 connect_nodes 连过来`
        );
      }
      const file = await fetchAssetFile(args.filename);
      if (!file) throw new Error(`素材库里找不到「${args.filename}」`);
      const ok = graph.appendMedia(node.id, [file]);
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
  op.result = result;
  op.state = "done";
  // 先把最新画布上报后端再回传结果：否则助手下一步 list_nodes / get_node
  // 读到的还是执行前的旧快照，会出现「刚建好却说画布是空的」
  try {
    await graph.reportCanvasSnapshot?.();
  } catch {
    /* 上报失败不影响工具结果 */
  }
  // 把执行结果回传后端，唤醒挂起的工具循环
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

  return {
    executeTool,
    addResultToCanvas,
    addTextToCanvas,
    runToolOp,
    dismissOps,
    stopGenerating,
    resolveNodeTitle,
  };
}
