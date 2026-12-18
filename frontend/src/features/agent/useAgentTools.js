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
import { reportToolResult, stopAgent } from "./api.js";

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
      const filled = await fillPrompt(node, args.text);
      if (filled !== PROMPT_OK) throw new Error(`「${args.nodeTitle}」${filled}`);
      return { ok: true, message: `已设置「${args.nodeTitle}」提示词` };
    }
    case "set_param": {
      const node = findNodeByTitle(args.nodeTitle);
      if (!node) throw nodeNotFound(args.nodeTitle);
      // 先拿到字段定义再写：下拉框要按 options 校准，数字字段要转成数字，
      // 直接写原值会在运行时被 ComfyUI 校验拒掉，而且报错看不出是哪个字段。
      // 必须用 loadWorkflowFields：接口回的是 { fields, previewNodes }，
      // 直接拿响应体当数组会在这一步抛「fields.find is not a function」
      const fields = await loadWorkflowFields(node.data.workflow);
      const target = fields.find((f) => f.key === args.field || f.label === args.field);
      if (!target) throw new Error(`节点「${args.nodeTitle}」没有字段「${args.field}」`);
      const value = fitFieldValue(target, args.value);
      const params = { ...(node.data.params || {}) };
      params[target.nodeId] = { ...(params[target.nodeId] || {}), [target.key]: value };
      // 走画布的统一写入：store 与 v-model 两份对象一起更新，
      // 否则快照里还是旧参数，助手会误以为没设置成功
      graph.writeParams?.(node.id, params) ?? (node.data.params = params);
      return { ok: true, message: `已设置「${args.nodeTitle}」${target.label || target.key}` };
    }
    case "run_node": {
      const node = findNodeByTitle(args.nodeTitle);
      if (!node) throw nodeNotFound(args.nodeTitle);
      // 没选工作流的节点提交必失败，而 runShotNode 是异步的（不 await），
      // 不在这里先拦，工具会回「已提交」、实际什么都没跑
      if (!node.data?.workflow) throw new Error(`节点「${args.nodeTitle}」还没有选择工作流`);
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
