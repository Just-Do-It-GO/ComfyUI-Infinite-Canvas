/**
 * 工具调用的展示文案：名字、参数摘要、轨迹里展开的返回内容、失败原因。
 *
 * 只吃字符串 / 对象，不碰组件状态。消息卡片、调用轨迹、写操作确认卡都用同一套说法，
 * 所以收到这里一份，别在组件里各写一套。
 */

const TOOL_LABELS = {
  add_node: "新建节点",
  set_prompt: "设置提示词",
  set_param: "设置参数",
  run_node: "运行节点",
  connect_nodes: "连接节点",
  disconnect_nodes: "断开连线",
  delete_node: "删除节点",
  attach_media: "挂载素材",
  place_asset: "素材放入画布",
  remember_instruction: "记住长期指令",
  inspect: "查看信息",
  // 合并进 inspect 之前的工具名，技能文件里可能还在用
  list_nodes: "查看画布节点",
  get_node: "读取节点详情",
  list_workflows: "查看工作流列表",
  get_workflow_fields: "查看工作流字段",
  list_assets: "查看素材库",
  view_asset: "查看图片",
  list_prompts: "查看提示词库",
  generate: "生成内容",
  load_skill: "读取技能",
  show_asset: "展示素材",
  canvas_ops: "画布操作",
  tidy_canvas: "整理画布",
  rename_node: "重命名节点",
  stop_node: "停止节点",
  ask_user: "向你确认",
};

// view_asset 的实际动作跟着文件类型走：图片是看图，视频是抽帧，文本是读正文。
// 一律写「查看图片」会出现「查看图片 · xxx.mp4」这种自相矛盾的一行，
// 用户以为它把视频当图片看了（2026-12-20 实测反馈）。
const VIEW_KINDS = [
  [/\.(mp4|webm|mov|mkv|avi|m4v)$/i, {
    label: "分析视频",
    verb: "抽帧分析",
  }],
  [/\.(txt|md|json|csv|log)$/i, {
    label: "读取文本",
    verb: "读取文本",
  }],
  [/\.(mp3|wav|flac|ogg|m4a|aac)$/i, {
    label: "查看音频",
    verb: "查看音频",
  }],
];

// 素材的中文类型名词：图像 / 视频 / 音频 / 文本。
// 工具标签和描述都靠它换说法——"图片放入画布"用在 .flac 上很怪
export function mediaNounOf(filename) {
  const name = String(filename || "");
  if (/\.(mp4|webm|mov|mkv|avi|m4v)$/i.test(name)) return "视频";
  if (/\.(mp3|wav|flac|ogg|m4a|aac)$/i.test(name)) return "音频";
  if (/\.(txt|json|md)$/i.test(name)) return "文本";
  return "图片";
}

export function viewKindOf(filename) {
  const name = String(filename || "");
  for (const [pattern, info] of VIEW_KINDS) {
    if (pattern.test(name)) return info;
  }
  return { label: "查看图片", verb: "查看图片" };
}

/** view_asset 的显示名：按文件类型换说法 */
export function viewLabelOf(filename) {
  return viewKindOf(filename).label;
}

export function toolLabel(name, args) {
  if (name === "view_asset") return viewLabelOf(args && args.filename);
  return TOOL_LABELS[name] || name;
}

/** 文件名中间省略：保留开头和扩展名，砍掉中间那串哈希。
 *
 * ComfyUI 的产物名是 infinite_canvas_<32位哈希>.mp4 / 用户自己起的名字，
 * 真正有区分度的只有结尾几位，中间一长串对用户没有信息量。
 * 直接交给 CSS 结尾省略的话，被截掉的恰好是后面还有用的部分
 * （「分析视频 · xxx.mp4 · 每 0.5s 一帧」里「一帧」会被吃掉），
 * 所以在这里先把文件名本身截短，动作和参数就能完整显示。
 */
export function ellipsisName(name, max = 32) {
  const text = String(name || "");
  if (text.length <= max) return text;
  const dot = text.lastIndexOf(".");
  // 扩展名不参与裁剪：没有扩展名、或者扩展名长得离谱（不是真后缀）时按整串算
  const ext = dot > 0 && text.length - dot <= 6 ? text.slice(dot) : "";
  const base = ext ? text.slice(0, dot) : text;
  const keep = max - ext.length - 1; // 1 是省略号本身
  if (keep <= 2) return text.slice(0, max - 1) + "…";
  // 开头多留一点：前缀通常含工作流名，比哈希尾部更能说明是什么
  const head = Math.ceil(keep * 0.62);
  const tail = Math.max(0, keep - head);
  return `${base.slice(0, head)}…${tail ? base.slice(base.length - tail) : ""}${ext}`;
}

// inspect 一次查多个目标时，界面上要把英文 key 说成人话
const INSPECT_TARGET_LABELS = {
  canvas: "画布",
  node: "节点",
  workflow: "工作流",
  prompt: "提示词库",
  assets: "素材库",
};

/**
 * 过程流里一行工具记录的说法：类别 + 具体目标。
 * 流式期间显示成「正在查看信息 · 工作流 / 素材库」，结束后留在过程列表里。
 */
export function stepSummary(name, args) {
  const opts = args || {};
  const asList = (value) => (Array.isArray(value) ? value : value ? [value] : []);

  if (name === "view_asset") {
    // 视频要说清楚是「按什么间隔抽帧」：用户提了 0.5 秒，界面上就该看到 0.5 秒。
    // 只写「分析视频 · xxx.mp4」看不出它照没照要求做
    const kind = viewKindOf(opts.filename);
    const bits = [];
    if (kind.label === "分析视频") {
      const interval = Number(opts.interval);
      if (Number.isFinite(interval) && interval > 0) bits.push(`每 ${interval}s 一帧`);
      const start = Number(opts.start);
      const end = Number(opts.end);
      if (Number.isFinite(start) || Number.isFinite(end)) {
        bits.push(`${Number.isFinite(start) ? start : 0}s–${Number.isFinite(end) ? `${end}s` : "末尾"}`);
      }
      if (opts.max_frames) bits.push(`最多 ${opts.max_frames} 帧`);
    }
    const tail = bits.length ? ` · ${bits.join("，")}` : "";
    // 文件名在这里先截短：后面「每 0.5s 一帧」这些更要紧，不能被文件名挤掉
    return opts.filename
      ? `${kind.label} · ${ellipsisName(opts.filename)}${tail}`
      : kind.label;
  }
  const base = toolLabel(name, opts);
  if (name === "inspect") {
    const targets = asList(opts.targets).map((t) => INSPECT_TARGET_LABELS[t] || t);
    return targets.length ? `${base} · ${targets.join(" / ")}` : base;
  }
  if (name === "generate") {
    return opts.workflow ? `${base} · ${opts.workflow}` : base;
  }
  if (name === "rename_node") {
    return opts.newTitle ? `${base} · ${opts.nodeTitle} → ${opts.newTitle}` : base;
  }
  if (name === "tidy_canvas") {
    // 默认会带上 layout 参数，对用户没意义；说清楚「按什么排」就够了
    const mode = opts.layout === "chain" ? "按链" : "按区域";
    return opts.dry_run ? `${base} · ${mode}（演练）` : `${base} · ${mode}`;
  }
  if (name === "load_skill") {
    // 读的是哪个技能的哪个文件：file 缺省就是 SKILL.md
    const skill = opts.skill || opts.name || "";
    const file = opts.file && opts.file !== "SKILL.md" ? ` · ${opts.file}` : "";
    return skill ? `${base} · ${skill}${file}` : base;
  }
  // 写类工具：带上节点名 / 素材名，和确认卡说的是同一件事
  const nodeTitle = opts.nodeTitle || opts.title;
  if (nodeTitle) return `${base} · ${nodeTitle}`;
  if (opts.from && opts.to) return `${base} · ${opts.from} → ${opts.to}`;
  // 其余带文件名的工具（place_asset / attach_media / show_asset 的单个文件）
  // 同样先截短：一行之内要同时放下动作和文件名
  if (opts.filename) return `${base} · ${ellipsisName(opts.filename)}`;
  return base;
}

// 过程块的标题：进行中写「正在…」，结束后收成一行摘要。
// 消息里的折叠块和面板顶部的状态条共用这一套说法，别各写一套
export function processStatus(process, streaming) {
  const items = process || [];
  if (streaming) {
    for (let i = items.length - 1; i >= 0; i--) {
      const item = items[i];
      if (item.kind === "tool" && (item.state === "running" || item.state === "waiting")) {
        const text = stepSummary(item.name, item.args);
        return item.state === "waiting" ? `${text} · 等待确认` : `正在${text}`;
      }
    }
    return "正在思考…";
  }
  const tools = items.filter((item) => item.kind === "tool").length;
  const think = items.some((item) => item.kind === "think" && String(item.text || "").trim());
  if (tools && think) return `思考过程 · ${tools} 个操作`;
  if (tools) return tools === 1 ? "1 个操作" : `${tools} 个操作`;
  return "思考过程";
}

// inspect 一次查多个目标时，后端返回 { canvas, node, workflows, workflowFields, prompt, assets }
const INSPECT_TITLES = {
  canvas: "画布",
  node: "节点",
  workflows: "工作流",
  workflowFields: "工作流字段",
  prompt: "提示词库",
  assets: "素材库",
};

// 按数据形状渲染，而不是按工具名：合并后的 inspect 和旧工具名返回同一种结构，
// 形状判断只维护一份，也不会因为新增工具名漏掉渲染
function renderPayload(data) {
  if (!data || typeof data !== "object") return String(data);

  // 一次查了好几个（多个节点 / 多个工作流）：逐个渲染，中间空一行
  if (Array.isArray(data)) {
    if (!data.length) return "（没有）";
    if (data.every((item) => typeof item === "string")) {
      return data.map((item, i) => `${i + 1}. ${item}`).join("\n");
    }
    return data.map((item) => renderPayload(item)).join("\n\n");
  }

  if (Array.isArray(data.workflowFields)) {
    return data.workflowFields.map((w) => `${w.workflow}\n${renderPayload(w)}`).join("\n\n");
  }

  if (Array.isArray(data.workflows)) {
    return data.workflows.length
      ? data.workflows.map((w, i) => `${i + 1}. ${w}`).join("\n")
      : "（还没有工作流）";
  }

  // files / file 有两种形态：素材库给的是对象数组（filename / type / subfolder…），
  // 技能目录给的是纯文件名数组。以前一律按对象读，遇到字符串就渲染成
  // 「undefined · undefined · undefined」（2026-12-19 真实截图）
  const fileLine = (f, i) => {
    if (typeof f === "string") return `${i !== undefined ? `${i + 1}. ` : ""}${f}`;
    if (!f || typeof f !== "object") return String(f ?? "");
    const head = `${f.index ? `${f.index}. ` : i !== undefined ? `${i + 1}. ` : ""}${f.filename || f.name || ""}`;
    const sub = f.subfolder ? `（${f.subfolder}）` : "";
    const type = f.type ? ` · ${f.type}` : "";
    const line = `${head}${sub}${type}`;
    return typeof f.text === "string" ? `${line}\n${f.text}` : line;
  };

  if (Array.isArray(data.files)) {
    if (!data.files.length) return "（没找到文件）";
    return data.files.map(fileLine).filter((line) => line.trim()).join("\n");
  }
  if (data.file) {
    const f = data.file;
    const line = fileLine(f);
    return typeof f?.text === "string" ? `${line}\n${f.text}` : line;
  }

  // input / output 两个目录一起查：分组显示
  if (data.input || data.output) {
    return ["input", "output"]
      .filter((key) => data[key])
      .map((key) => `${key} 目录\n${renderPayload(data[key])}`)
      .join("\n\n");
  }

  if (Array.isArray(data.fields)) {
    if (!data.fields.length) return `（${data.workflow || "该工作流"} 没有暴露字段）`;
    return data.fields.map((f) => `${f.label || f.key}｜${f.key}｜${f.type}`).join("\n");
  }

  // 提示词原文 / view_asset 读到的文本：直接展开内容
  if (typeof data.text === "string") {
    return `${data.name || data.filename || "内容"}${data.type ? `（${data.type}）` : ""}\n${data.text}`;
  }

  if (Array.isArray(data.prompts)) {
    // 列表只给名字（类型）+ 前 120 字预览；按名字取单条（或几条）时回来的是完整原文
    if (data.prompts.length) {
      return data.prompts
        .map((p) =>
          typeof p.text === "string"
            ? `《${p.name}》（${p.type}）\n${p.text}`
            : `${p.name}（${p.type}）${p.preview ? `\n  ${p.preview}` : ""}`
        )
        .join("\n\n");
    }
    return "（提示词库还是空的）";
  }

  if (Array.isArray(data.nodes)) {
    if (!data.nodes.length) return "（画布上还没有节点）";
    const lines = data.nodes.map(
      (n) => `${n.title} · ${n.type}${n.workflow ? ` · ${n.workflow}` : ""}`
    );
    if (Array.isArray(data.connections) && data.connections.length) {
      lines.push(`连线：${data.connections.map((c) => `${c.from} → ${c.to}`).join("，")}`);
    }
    return lines.join("\n");
  }

  if (data.title || data.params) {
    const lines = [`${data.title || data.id || "节点"}${data.type ? ` · ${data.type}` : ""}`];
    if (data.workflow) lines.push(`工作流：${data.workflow}`);
    for (const [nodeId, fields] of Object.entries(data.params || {}).slice(0, 6)) {
      if (fields && typeof fields === "object") {
        for (const [key, value] of Object.entries(fields).slice(0, 12)) {
          lines.push(`${key} = ${typeof value === "object" ? JSON.stringify(value) : value}`);
        }
      } else {
        lines.push(`${nodeId} = ${fields}`);
      }
    }
    return lines.join("\n");
  }

  return JSON.stringify(data, null, 2);
}

// 读类工具返回的内容 -> 展开时显示的几行文字。
// 后端传的是瘦身后的 JSON 串，解析失败（被截断）就原样显示，至少不丢信息。
export function traceText(name, detail) {
  if (!detail) return "";
  let data;
  try {
    data = JSON.parse(detail);
  } catch {
    return detail;
  }
  if (!data || typeof data !== "object") return String(data);

  if (name === "inspect") {
    const parts = Object.keys(INSPECT_TITLES)
      .filter((key) => data[key] !== undefined)
      .map((key) => `${INSPECT_TITLES[key]}\n${renderPayload(data[key])}`);
    if (parts.length) return parts.join("\n\n");
  }
  return renderPayload(data);
}

// 工具参数的一句话描述（确认卡用）
export function toolArgsDesc(name, args) {
  switch (name) {
    case "add_node":
      return `「${args.title || "未命名"}」${args.prompt ? "，提示词已备" : ""}`;
    case "set_prompt":
      return `「${args.nodeTitle}」提示词`;
    case "set_param":
      return `「${args.nodeTitle}」${args.field} = ${args.value}`;
    case "run_node":
      return `运行「${args.nodeTitle}」`;
    case "connect_nodes":
      return `「${args.from}」→「${args.to}」`;
    case "disconnect_nodes":
      return `断开「${args.from}」✕「${args.to}」`;
    case "delete_node":
      return `删除「${args.nodeTitle}」`;
    case "attach_media":
      return `「${args.nodeTitle}」挂载 ${args.filename}`;
    case "place_asset":
      return `画布新建${mediaNounOf(args.filename)}节点 ${args.filename}`;
    case "remember_instruction":
      return `记住这条规则：${args.instruction || ""}`;
    case "inspect":
      return `查看 ${(args.targets || []).join(" / ") || "信息"}`;
    case "load_skill":
      return `读取技能 ${args.skill || args.name || "?"}${args.file ? ` 的 ${args.file}` : ""}`;
    case "view_asset": {
      const kind = viewKindOf(args.filename);
      return `${kind.verb} ${args.filename || ""}`;
    }
    case "show_asset":
      return `展示素材${args.filenames ? `（${[].concat(args.filenames).length} 个）` : ""}`;
    case "generate":
      return `用 ${args.workflow || "工作流"} 生成`;
    default:
      return JSON.stringify(args);
  }
}