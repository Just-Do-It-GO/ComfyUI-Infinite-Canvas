/**
 * 画布整理：按区域摆节点，视频按「一条链一排」排下去。
 *
 * 为什么单独成模块：分区规则、尺寸推算、行排算法都是纯函数，
 * 不碰 Vue Flow 的实例。这样能在 Node 里直接跑断言，也能在改动前后对比布局结果。
 *
 * 核心约束是**尺寸必须先算对**：9:16 的节点高 667，16:9 只有 226，
 * 差三倍。按默认 226 摆 9:16 的节点，跑完之后素材一加载、节点一长高，
 * 下面那排就被压住了。所以这里按工作流的「宽高比」字段把最终尺寸推出来。
 */

import {
  NODE_WIDTH, NODE_HEIGHT, NODE_GAP_Y, NODE_PADDING, MAX_NODE_H, CARD_WIDTH_RATIO,
} from "./constants.js";

// 区与区之间的间距：比同区内的行间距大一档，让人一眼看出「换了一组」
const ZONE_GAP = 220;
// 同一条链内部，行与行之间用默认间距
const CHAIN_ROW_GAP = NODE_GAP_Y;
// 布局四周的留白
const MARGIN = 120;
// 一行最多排几个（再宽也不超过这个数，否则一行拉得太长看不出顺序）
const MAX_COLS = 8;
// 行数超过这个值就强行加列，避免纵向拉成一条长龙
const SOFT_MAX_ROWS = 8;
// 一条链最多排几个再折行：18 段视频一行铺开就是 9500px，没人受得了
const CHAIN_MAX_PER_ROW = 8;

// 分区规则：按节点标题认，第一个命中的说了算。
//
// 顺序是「产物优先」：视频排在最前。因为视频节点的标题天然会带上源头的词——
// 「角色视频-沈砚」「视频段1 角色图」「场景视频」，这些都属于视频区，
// 但把「人物 / 场景」放前面就会把它们抢走，视频区只剩标题里没别的词的那么几个，
// 链也就串不起来了（2026-12-22 实测：角色视频全被归进人物区）。
//
// 「四视图」排在「人物」前面：「四视图-沈砚」两个词都沾边，要认更具体的那个。
const ZONE_RULES = [
  { zone: "视频", pattern: /视频|片段|镜头|动画|续写/ },
  { zone: "四视图", pattern: /四视图|三视图|多视图|视图/ },
  { zone: "人物", pattern: /人物|角色|立绘|人设/ },
  { zone: "场景", pattern: /场景|背景|环境/ },
];
const ZONE_OTHER = "其他";
// 标题认不出时按内容命名的两个区：图片素材 / 视频素材
const ZONE_IMAGE = "图片";
const ZONE_VIDEO = "视频素材";
const ZONE_ORDER = ["人物", "四视图", "场景", "视频", ZONE_IMAGE, ZONE_VIDEO, ZONE_OTHER];

// 三列排法（数据流从左往右）：
//   第 0 列：人物（竖排）
//   第 1 列：四视图（上半）+ 场景（下半），竖排
//   第 2 列：视频，占右边剩下的宽度
// 这么排的好处是连线方向一致——人物/场景都在视频左边，线不会来回折。
// 其他（认不出区的）放最右边，不打断主结构。
const COLUMNS = [
  { zones: ["人物"], kind: "stack" },
  { zones: ["四视图", "场景"], kind: "stack" },
  { zones: ["视频"], kind: "flow" },
  // 标题认不出时按内容分的两块：图片横排、视频横排
  { zones: [ZONE_IMAGE, ZONE_VIDEO], kind: "stack" },
  // 认不出区的节点横排：它们往往是一堆同类（比如全是文件名标题的素材图），
  // 竖排会把内容撑得很高、整理完比原来还散（2026-12-21 实测）
  { zones: [ZONE_OTHER], kind: "grid" },
];
// 列与列之间的横向间距
const COL_GAP = 90;

/** 标题 → 区名。认不出来归「其他」 */
export function zoneOf(title) {
  const text = String(title || "");
  for (const rule of ZONE_RULES) {
    if (rule.pattern.test(text)) return rule.zone;
  }
  return ZONE_OTHER;
}

// 只靠标题认区会认错：「K2-四视图源1」这个词里带「四视图」，但它其实是
// Krea2 出的原始图，应该和人物图放一起，不是四视图产物区
//（2026-12-22 实测：8 个节点全被归进「四视图」区，排成一行 4136px）。
// 标题 + 工作流一起看：标题说的是「源 / 原图 / 立绘」时，就算撞了别的词也归图片源。
const SOURCE_HINT = /源|原图|立绘|初稿|草图|参考图/;
export function zoneOfNode(title, workflow) {
  const byTitle = zoneOf(title);
  const wf = String(workflow || "");
  if (SOURCE_HINT.test(String(title || ""))) {
    // 会被当成产物的那几个区，退回「人物」（图的源头）
    if (byTitle === "四视图" || byTitle === "视频") return "人物";
  }
  // 标题完全认不出、但绑了 Krea2 这类文生图工作流：也是图片源头
  if (byTitle === ZONE_OTHER && /krea|t2i|text2image|sd|flux/i.test(wf)) return "人物";
  return byTitle;
}

/**
 * 标题认不出来时，按节点自身内容推断区名。
 *
 * 标题常常就是素材文件名（ComfyUI_Krea2_00001_.png / A_guideVideo.mp4），
 * 一个中文关键词都命中不了。这时候看节点里装的素材类型更准：
 *   只有图片和素材 → 图
 *   只有视频/音频   → 媒体
 *   绑了工作流      → 产物（归到「其他」以外的哪一类都说不好）
 *
 * info: { hasWorkflow: boolean, mediaKinds: string[] }
 */
export function zoneOfContent(info) {
  const kinds = (info && info.mediaKinds) || [];
  if (info && info.hasWorkflow) return ZONE_OTHER;   // 有工作流的是加工节点，按标题认更靠谱
  if (!kinds.length) return ZONE_OTHER;
  const onlyImages = kinds.every((k) => k === "image");
  if (onlyImages) return ZONE_IMAGE;
  const hasVideo = kinds.some((k) => k === "video");
  if (hasVideo) return ZONE_VIDEO;
  return ZONE_OTHER;
}

/** 「9:16 (Portrait Widescreen)」/「9:16」/「0.5625」→ 宽高比数值（宽/高） */
export function parseAspect(value) {
  if (value === null || value === undefined || value === "") return null;
  const text = String(value).trim();
  const colon = text.match(/(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)/);
  if (colon) {
    const w = Number(colon[1]);
    const h = Number(colon[2]);
    if (w > 0 && h > 0) return w / h;
  }
  // 纯数字：有的是「宽/高」，有的是「高/宽」，没法判断，不猜
  return null;
}

/**
 * 按宽高比算节点最终尺寸——和 useGraphMedia.applyNodeRatio 同一套公式。
 *
 * 必须和它保持一致：这里算错了，节点跑完一变高就会压住下一行。
 */
export function sizeForAspect(aspect) {
  if (!aspect || !(aspect > 0)) return { width: NODE_WIDTH, height: NODE_HEIGHT };
  const ratio = 1 / aspect; // 高/宽
  let width = NODE_WIDTH;
  let height = Math.round(NODE_PADDING + (width - NODE_PADDING) * CARD_WIDTH_RATIO * ratio);
  if (height > MAX_NODE_H) {
    height = MAX_NODE_H;
  } else if (height < NODE_HEIGHT) {
    height = NODE_HEIGHT;
    width = Math.round((height - NODE_PADDING) / (CARD_WIDTH_RATIO * ratio) + NODE_PADDING);
  }
  return { width: Math.max(NODE_WIDTH, width), height };
}

/**
 * 一条链里要排的节点数 → 几列几行。
 *
 * usableWidth 是「扣掉 agent 面板、再按当前缩放换算到画布坐标」的可用宽度。
 * 横向溢出比纵向长更难受（左右滚动还要重新找上下对应关系），
 * 所以优先保「一行放得下」；但行数太夸张时反过来多加一列。
 */
export function planGrid(count, nodeWidth, usableWidth) {
  const total = Math.max(0, Math.floor(count));
  if (!total) return { cols: 1, rows: 0 };
  // 可用宽度进来时已经扣过边距了（调用方量的是「面板右侧剩下的那块」），
  // 这里不再减 MARGIN —— 之前减两次，窄屏上直接把一行压成 1 列
  const usable = Math.max(nodeWidth, Number(usableWidth) || 0);
  let cols = Math.floor((usable + NODE_GAP_Y) / (nodeWidth + NODE_GAP_Y));
  cols = Math.min(MAX_COLS, Math.max(1, cols));
  cols = Math.min(cols, total);
  let rows = Math.ceil(total / cols);
  while (rows > SOFT_MAX_ROWS && cols < total && cols < MAX_COLS) {
    cols += 1;
    rows = Math.ceil(total / cols);
  }
  return { cols, rows };
}

/**
 * 从连线里找出「链」：A→B→C 这种首尾相连的一组视频节点。
 *
 * 分叉 / 汇聚不拆链，而是**合并成一个连通块**：A→B、A→C 时三个节点是一条
 * 结构的三个部分，排在同一块里从左往右铺，看起来就是「A 分出 B 和 C」。
 * 以前分叉处直接断开，A、B、C 被当成三条独立的链、上下摞三层，
 * 2 个下游就撑出 1700px 高（2026-12-22 实测），比原来还散。
 *
 * 返回按链头顺序排列的数组，每条链是节点 id 数组。
 */
export function findChains(chainNodes, edges) {
  const ids = new Set(chainNodes.map((n) => String(n.id)));
  // 并查集：只有双向都连着的节点才归到同一块
  const parent = new Map();
  const find = (x) => {
    if (!parent.has(x)) parent.set(x, x);
    let root = x;
    while (parent.get(root) !== root) root = parent.get(root);
    // 路径压缩
    let cur = x;
    while (parent.get(cur) !== root) {
      const next = parent.get(cur);
      parent.set(cur, root);
      cur = next;
    }
    return root;
  };
  const union = (a, b) => {
    const ra = find(a);
    const rb = find(b);
    if (ra !== rb) parent.set(ra, rb);
  };

  const order = [];      // 每个节点在序列里的位置，用来还原从头到尾的顺序
  const successor = new Map();
  for (const node of chainNodes) find(String(node.id));
  for (const edge of edges || []) {
    const source = String(edge.source);
    const target = String(edge.target);
    if (!ids.has(source) || !ids.has(target) || source === target) continue;
    union(source, target);
    // 顺带记下一条「主链」走向：同一块里按这个顺序排，读起来才是数据流方向。
    // 分叉时只保留第一次见到的走向，其余下游排在它后面
    if (!successor.has(source)) successor.set(source, target);
    if (!order.includes(source)) order.push(source);
    if (!order.includes(target)) order.push(target);
  }

  // 按连通块分组
  const blocks = new Map();
  for (const node of chainNodes) {
    const root = find(String(node.id));
    if (!blocks.has(root)) blocks.set(root, []);
    blocks.get(root).push(String(node.id));
  }

  const chains = [];
  for (const members of blocks.values()) {
    if (members.length === 1) {
      chains.push(members);
      continue;
    }
    const set = new Set(members);
    // 块内从头开始顺着 successor 走，走不到的在后面按原顺序补上
    const head = members.find((id) => {
      // 没有块内前驱的就是头
      return !(edges || []).some(
        (e) => String(e.target) === id && set.has(String(e.source)) && String(e.source) !== id
      );
    }) || members[0];
    const seq = [];
    const seen = new Set();
    let cur = head;
    while (cur && set.has(cur) && !seen.has(cur)) {
      seen.add(cur);
      seq.push(cur);
      const next = successor.get(cur);
      cur = next && set.has(next) && !seen.has(next) ? next : null;
    }
    for (const id of members) if (!seen.has(id)) seq.push(id);
    chains.push(seq);
  }
  return chains;
}

/**
 * 主入口：算出每个节点的新位置。
 *
 * nodes: [{ id, title, zone, width, height }]  —— 尺寸由调用方按宽高比算好
 * edges: [{ source, target }]
 * usableWidth: 可用宽度（画布坐标）
 *
 * 返回 { positions: {id: {x,y}}, stats }，positions 用节点左上角坐标
 * （Vue Flow 的 position 就是左上角）。
 */
export function planLayout(nodes, edges, usableWidth, options = {}) {
  const layout = options.layout || "lanes";
  // 起点默认 (margin, margin)；调用方会把「当前可见区左上角」传进来，
  // 这样整理完节点就落在用户眼下的那块画布里，不会整批跑到视窗外
  const originX = Number.isFinite(options.originX) ? options.originX : MARGIN;
  const originY = Number.isFinite(options.originY) ? options.originY : MARGIN;
  // 排法：grid（默认网格）/ row（横一行）/ column（竖一列）
  const mode = ["row", "column", "grid"].includes(options.direction) ? options.direction : "grid";
  // columns 可以是数字（全局统一）或对象（按区指定：{"图片": 2, "视频素材": 4}）
  const zoneColumns = options.columns && typeof options.columns === "object" ? options.columns : null;
  const columns = Number.isFinite(options.columns) && options.columns > 0 ? options.columns : null;
  // 只排这几个区，其他节点原地不动（用户说「把图片排两排」时，视频区不该跟着变）
  const onlyZones = Array.isArray(options.zones) && options.zones.length
    ? new Set(options.zones)
    : null;
  const colsFor = (zone) => {
    if (zoneColumns && Number.isFinite(zoneColumns[zone]) && zoneColumns[zone] > 0) {
      return Math.floor(zoneColumns[zone]);
    }
    return columns;
  };
  const gap = Number.isFinite(options.gap) && options.gap > 0 ? options.gap : NODE_GAP_Y;
  const positions = {};
  const stats = { zones: {}, chains: 0, rows: 0 };

  // 按区分组，区内保持稳定顺序（视频-1 排在视频-10 前面）
  const byZone = new Map();
  for (const node of nodes) {
    // 注意：chain 模式**不能**把所有节点都塞进「视频」区——
    // 那样其他区在 byZone 里根本不存在，下面想给它们分行排也拿不到数据，
    // 结果人物 / 四视图 / 场景各自竖着一列列往下摞（2026-12-22 实测：29 个节点
    // 排出 12601px 高）。分区照常认，视频区在 chain 分支里单独按链铺
    const zone = node.zone || zoneOf(node.title);
    // 只整理指定区时，其他区的节点不参与布局（调用方据此不回写它们的位置）
    if (onlyZones && !onlyZones.has(zone)) continue;
    if (!byZone.has(zone)) byZone.set(zone, []);
    byZone.get(zone).push(node);
  }
  // 区内顺序：**按节点原来的空间位置**（先上后下、先左后右），不是按标题。
  //
  // 以前按标题 localeCompare：「节点1…节点10」这种没语义的名字只能按字典序排，
  // 用户明明把几个节点拖成了一排、或者自己摆了个顺序，整理一下全被打乱——
  // 屏幕上看到的就是「节点互相换了位置、一片跑走」，而其实一步都没离开视窗
  //（2026-12-22 实测：节点7 从 x=712 跳到 -478、节点6 从 x=88 跳到 2152）。
  //
  // 按空间顺序排的好处：整理只「收紧/对齐」，不改用户心里那套顺序；
  // 排整齐的画布再整理一次基本不动。标题相同时用 id 兜底，保证可复现。
  for (const list of byZone.values()) {
    list.sort((a, b) => {
      const ay = Number(a.y), by = Number(b.y);
      const ax = Number(a.x), bx = Number(b.x);
      // 同一「行」（y 差小于半个节点高）内按 x 从左到右
      const rowH = Math.max(NODE_HEIGHT, ...list.map((n) => Number(n.height) || NODE_HEIGHT)) * 0.5;
      if (Number.isFinite(ay) && Number.isFinite(by) && Math.abs(ay - by) > rowH) return ay - by;
      if (Number.isFinite(ax) && Number.isFinite(bx) && ax !== bx) return ax - bx;
      return String(a.id).localeCompare(String(b.id));
    });
  }

  // 整块横排 / 竖排：不分区，所有节点按顺序排成一行或一列。
  // 用户说「横过来整理」「排成一条线」时要的就是这个——分区分列反而会
  // 把人 / 四视图 / 场景拆到不同的列里去
  // zones 模式：每个区各自一行，整块往下叠。
  //   人物1 人物2 人物3
  //   四视图1 四视图2 四视图3
  //   视频段1 视频段2
  // 用户说「人物一行、四视图一行」时就是这个意思。
  // 和 lanes 的区别：lanes 是竖着分列（人物一列、四视图一列，横向并排），
  // zones 是横着分行（每个区铺满一行，纵向叠）。
  if (layout === "zones") {
    let cursorY = originY;
    for (const zone of ZONE_ORDER) {
      const list = byZone.get(zone) || [];
      if (!list.length) continue;
      stats.zones[zone] = list.length;
      const want = colsFor(zone) || columns;
      cursorY = placeRows(list, originX, cursorY, usableWidth, positions,
        want ? "grid" : "row", want, gap);
      cursorY += ZONE_GAP - gap;
    }
    return { positions, stats };
  }

  if (layout === "row" || layout === "column") {
    const all = [];
    for (const zone of ZONE_ORDER) {
      const list = byZone.get(zone) || [];
      if (!list.length) continue;
      stats.zones[zone] = list.length;
      all.push(...list);
    }
    // columns 可能是对象（{"四视图": 2}）——那种写法在这里没法按区生效（已经并成一块了），
    // 但至少要让「有 columns 就折行」这件事成立，否则 layout=row 会把 8 个节点
    // 铺成 4136px 的一行，columns 等于白传（2026-12-22 实测）
    const flatCols = Number.isFinite(columns) && columns > 0
      ? Math.floor(columns)
      : (zoneColumns ? Math.max(...Object.values(zoneColumns).filter((v) => Number.isFinite(v) && v > 0), 0) || null : null);
    const dir = layout === "row" ? (flatCols ? "grid" : "row") : (flatCols ? "grid" : "column");
    placeRows(all, originX, originY, usableWidth, positions, dir, flatCols, gap);
    return { positions, stats };
  }

  // 只有视频时（chain 模式 / 画布上全是视频）不需要分列，整块按链铺
  const onlyVideo = byZone.size === 1 && byZone.has("视频");
  if (layout === "chain" || onlyVideo) {
    let cursorY = originY;
    // chain 模式也要管其他区：以前只取视频，人物 / 四视图 / 场景原地不动——
    // 用户说「整理画布」、模型选了 chain，结果一半节点没动，看着像没生效
    //（2026-12-22 真实反馈：第一次整理只排了视频，后面改用 lanes 才对）
    if (layout === "chain") {
      for (const zone of ZONE_ORDER) {
        if (zone === "视频") continue;
        const others = byZone.get(zone) || [];
        if (!others.length) continue;
        stats.zones[zone] = others.length;
        // 一律用 grid 按可用宽度折行：用 row 的话 13 个非视频节点一字排开
        // 有 6800px 宽，整块会被撑得又长又扁，还跟下面的视频块对不齐
        const otherCols = colsFor(zone) || columns;
        cursorY = placeRows(others, originX, cursorY, usableWidth, positions,
          "grid", otherCols, gap);
        cursorY += ZONE_GAP - gap;
      }
    }
    const list = byZone.get("视频") || [];
    stats.zones["视频"] = list.length;
    const chains = findChains(list, edges);
    stats.chains = chains.length;
    const byId = new Map(list.map((n) => [String(n.id), n]));
    for (const chain of chains) {
      const items = chain.map((id) => byId.get(id)).filter(Boolean);
      if (!items.length) continue;
      // 一条链排一排，但**有上限**：18 段视频串成一条 9500px 的长条谁也看不过来，
      // 而且整块宽度远超视窗，用户得横着滚好几次才发现后半段。
      // 超过 CHAIN_MAX_PER_ROW 就折行，行与行之间还是紧挨着（仍是一块）。
      // columns 是用户明确指定的列数，那个优先
      const chainCols = columns || Math.min(items.length, CHAIN_MAX_PER_ROW);
      cursorY = placeRows(items, originX, cursorY, usableWidth, positions,
        "grid", chainCols, gap);
      // 链与链之间多留一档，一眼看出「换了一幕」
      cursorY += ZONE_GAP - CHAIN_ROW_GAP;
    }
    return { positions, stats };
  }

  // 三列排法：从左往右
  let cursorX = originX;
  for (const column of COLUMNS) {
    const zoneLists = column.zones
      .map((zone) => ({ zone, list: byZone.get(zone) || [] }))
      .filter((item) => item.list.length);
    if (!zoneLists.length) continue;
    for (const { zone, list } of zoneLists) stats.zones[zone] = list.length;

    // 这一列里最宽的节点决定列宽（21:9 会比标准宽）
    const colWidth = zoneLists.reduce(
      (max, { list }) => Math.max(max, ...list.map((n) => n.width || NODE_WIDTH)),
      NODE_WIDTH,
    );

    if (column.kind === "flow") {
      // 视频列：按链一段一排。
      //
      // 可用宽度**不能**拿「扣掉前两列之后剩下的那点」——人物 + 四视图两列
      // 各占 544，1400 宽的画布到这里只剩 192px，一行放不下第二段视频，
      // 于是整条链退化成竖着摞，「一条链一排」这个核心卖点直接失效
      //（2026-12-22 实测：v1 y=120、v2 y=1092，差了一屏）。
      //
      // 视频是这条流水线的产物，最值得占用横向空间：给它整张画布的宽度，
      // 不够就往右延伸——用户横向滚一下，总比把一条链拆成十几行好认。
      const list = zoneLists[0].list;
      const remain = Math.max(colWidth, usableWidth);
      const chains = findChains(list, edges);
      stats.chains += chains.length;
      const byId = new Map(list.map((n) => [String(n.id), n]));
      let cursorY = originY;
      for (const chain of chains) {
        const items = chain.map((id) => byId.get(id)).filter(Boolean);
        if (!items.length) continue;
        // 一条链默认排成一排（不按可用宽度折行）：链通常 3-6 段，
        // 「视频段1 视频段2 / 视频段3 视频段4」折成两排读起来像两组而不是一条链。
        // 放不下就让用户横向滚，画布本来就可以拖。
        //
        // 但用户明确要了列数（全局或按区 columns）就听他的——
        // 视频多到几十段时，一排铺开谁都不想要
        cursorY = placeRows(items, cursorX, cursorY, remain, positions,
          columns ? mode : "row", columns, gap);
        cursorY += ZONE_GAP - CHAIN_ROW_GAP;
      }
      cursorX += colWidth + COL_GAP;
      continue;
    }

    // 普通列：默认是「区内一个个往下排，多个区共用一列时上下叠」。
    // direction=row 时改成每个区横排（人物一行、场景一行），整块往下叠。
    let cursorY = originY;
    if (mode === "row") {
      for (const { list } of zoneLists) {
        cursorY = placeRows(list, cursorX, cursorY, usableWidth, positions, "row", columns, gap);
        cursorY += ZONE_GAP - gap;
      }
      // 横排会把这块撑得很宽：后续列的起点跟着右移
      const widestRows = zoneLists.reduce((max, { list }) => {
        const cols = Number.isFinite(columns) && columns > 0 ? Math.min(columns, list.length) : list.length;
        return Math.max(max, cols);
      }, 1);
      cursorX += Math.max(colWidth, widestRows * (colWidth + gap)) + COL_GAP;
    } else if (column.kind === "grid") {
      // 按可用宽度自动折行（横排 + 自动换行），比竖排矮得多
      for (const { list } of zoneLists) {
        cursorY = placeRows(list, cursorX, cursorY, usableWidth, positions, "grid", columns, gap);
        cursorY += ZONE_GAP - gap;
      }
    } else if (columns || zoneColumns) {
      // 用户指定了列数（全局或按区）：按那个列数排
      for (const { zone, list } of zoneLists) {
        const want = colsFor(zone);
        cursorY = placeRows(list, cursorX, cursorY, usableWidth, positions, "grid", want, gap);
        cursorY += ZONE_GAP - gap;
      }
      const widest = Math.min(
        colsFor(zoneLists[0].zone) || zoneLists[0].list.length,
        zoneLists.reduce((max, { list }) => Math.max(max, list.length), 1),
      );
      cursorX += Math.max(colWidth, widest * (colWidth + gap)) + COL_GAP;
    } else {
      for (const { list } of zoneLists) {
        for (const node of list) {
          positions[String(node.id)] = { x: Math.round(cursorX), y: Math.round(cursorY) };
          cursorY += (node.height || NODE_HEIGHT) + gap;
        }
        cursorY += ZONE_GAP;
      }
      cursorX += colWidth + COL_GAP;
    }
  }

  return { positions, stats };
}

/**
 * 把一组节点排好，返回下一块的起始 y。
 *
 * mode 决定排法：
 *   grid   按可用宽度网格铺（默认，最省地方）
 *   row    横排一行，不折行（可能超宽，用户横向滚）
 *   column 竖排一列
 * columns 传了就按指定列数，不再按可用宽度算——用户说「排 3 列」时要听他的
 */
/**
 * 数一数这批节点现在摆成了几列。
 *
 * 做法：按 x 聚成「列簇」——x 相差不到半个节点宽就算同一列。
 * 返回簇的个数。横着排开的一行会得到 N（每个各占一列），
 * 摆成 5×2 的网格会得到 5。
 */
function detectColumns(list, gap = NODE_GAP_Y) {
  if (list.length <= 1) return list.length;
  const width = list.reduce((max, n) => Math.max(max, n.width || NODE_WIDTH), NODE_WIDTH);
  const tol = width * 0.5;
  const xs = list
    .map((n) => Number(n.x))
    .filter((x) => Number.isFinite(x))
    .sort((a, b) => a - b);
  if (xs.length !== list.length) return 0;   // 有节点没坐标，判断不了
  let clusters = 1;
  for (let i = 1; i < xs.length; i += 1) {
    if (xs[i] - xs[i - 1] > tol) clusters += 1;
  }
  return clusters;
}

function placeRows(list, left, top, usableWidth, positions, mode = "grid", columns = null, gap = NODE_GAP_Y) {
  if (!list.length) return top;
  const width = list.reduce((max, n) => Math.max(max, n.width || NODE_WIDTH), NODE_WIDTH);
  // 沿用原来的列数：节点本来已经摆成几列，就还排几列，只把间距对齐。
  //
  // 不这么做的话，一次「整理」会把列数改成「按当前缩放能塞下几个」——
  // 平时 5 列 2 行摆得好好的，zoom 0.36 时一屏能塞 6 列，整理完 10 个节点集体挪位，
  // 用户看到的就是「节点全乱了，还跑出去了」（2026-12-22 实测：
  // 节点7 从 x=712 跳到 -478、节点6 从 y=8 跳到 -397）
  const originalCols = detectColumns(list, gap);
  let cols;
  if (Number.isFinite(columns) && columns > 0) {
    cols = Math.min(Math.floor(columns), list.length);
  } else if (mode === "row") {
    cols = list.length;                     // 一行到底
  } else if (mode === "column") {
    cols = 1;                               // 一列到底
  } else if (originalCols > 1 && originalCols <= list.length) {
    cols = originalCols;                    // 保持用户摆好的列数
  } else {
    cols = planGrid(list.length, width, usableWidth).cols;
  }
  let y = top;
  for (let i = 0; i < list.length; i += cols) {
    const row = list.slice(i, i + cols);
    // 行高 = 这一行里最高的那个：9:16 和 16:9 混排时不会互相压住
    const rowHeight = row.reduce((max, n) => Math.max(max, n.height || NODE_HEIGHT), NODE_HEIGHT);
    row.forEach((node, col) => {
      positions[String(node.id)] = {
        x: Math.round(left + col * (width + gap)),
        y: Math.round(y),
      };
    });
    y += rowHeight + gap;
  }
  return y;
}

/**
 * 批量建节点时的落点规划：一次算好 n 个位置，按顺序分配。
 *
 * 为什么不能沿用 slotInView：它是「从视窗中心开始找第一个空位」，
 * 适合放单个节点。一次建 20 个时，第 1 个落在正中间，后面往右往下挤，
 * 整块布局自然就向右上溢出、左上角空一大片（2026-12-21 实测）。
 *
 * 这里反过来：先看可见区里**没被占的地方**在哪儿，从那里整块铺。
 *
 * area: { left, top, width, height }  可见区（画布坐标）
 * occupied: [{ x, y, width, height }] 已有节点占的矩形
 * 返回 [{ x, y }]（节点中心，和 addNode 的入参一致）
 */
export function planCreationSlots(count, area, occupied = [], options = {}) {
  const total = Math.max(0, Math.floor(count));
  if (!total || !area) return [];
  const nodeWidth = options.nodeWidth || NODE_WIDTH;
  const nodeHeight = options.nodeHeight || NODE_HEIGHT;
  const gap = NODE_GAP_Y;
  const stepX = nodeWidth + gap;
  const stepY = nodeHeight + gap;
  const pad = 40;

  const limitX = area.left + area.width - pad;
  const cols = Math.max(1, Math.floor((area.width - pad * 2 + gap) / stepX));

  // 起点和 tidy_canvas 保持一致：水平居中、垂直从上方 1/5 开始。
  // 以前用 area.left/top + 40，节点贴着顶部标题栏建出来，看着像「偏左上」
  //（2026-12-21 实测：建两个节点也贴在顶上）
  //
  // 居中要按**实际节点数**算宽度，不能用 cols：cols 是「这行最多能放几个」，
  // 建 2 个时 cols 可能是 3，按 3 列居中会把 2 个节点推到偏左（真机反馈「太靠左」）
  const actualCols = Math.min(cols, total);
  const actualRows = Math.ceil(total / actualCols);
  const blockW = Math.min(area.width - pad * 2, actualCols * stepX - gap);
  const blockH = actualRows * stepY - gap;
  const startX = Math.max(area.left + pad, Math.round(area.left + (area.width - blockW) / 2));
  const startY = Math.round(area.top + Math.max(60, area.height / 5));
  const hits = (x, y) => {
    const box = { x, y, width: nodeWidth, height: nodeHeight };
    return (occupied || []).some((item) => (
      box.x < item.x + item.width && item.x < box.x + box.width
      && box.y < item.y + item.height && item.y < box.y + box.height
    ));
  };

  // 找到第一个「这一整块都空着」的起点：按网格逐个跳过被占的格子
  let cursorRow = 0;
  let cursorCol = 0;
  const slots = [];
  let guard = 0;
  while (slots.length < total && guard < total * 40) {
    guard += 1;
    const x = startX + cursorCol * stepX;
    const y = startY + cursorRow * stepY;
    // 横向到头就换行
    if (x + nodeWidth > limitX && cursorCol > 0) {
      cursorCol = 0;
      cursorRow += 1;
      continue;
    }
    if (hits(x, y)) {
      // 这次落点撞上已有节点：往右挪一格（挪出这一行就换行）
      cursorCol += 1;
      if (cursorCol >= cols) {
        cursorCol = 0;
        cursorRow += 1;
      }
      continue;
    }
    slots.push({ x: x + Math.round(nodeWidth / 2), y: y + 36 });
    occupied = [...occupied, { x, y, width: nodeWidth, height: nodeHeight }];
    cursorCol += 1;
    if (cursorCol >= cols) {
      cursorCol = 0;
      cursorRow += 1;
    }
  }
  return slots;
}

export const TIDY_CONSTANTS = {
  ZONE_GAP, CHAIN_ROW_GAP, MARGIN, MAX_COLS, SOFT_MAX_ROWS, CHAIN_MAX_PER_ROW,
  ZONE_ORDER, ZONE_OTHER,
};