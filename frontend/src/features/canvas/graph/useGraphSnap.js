import { ref, computed, onScopeDispose } from "vue";
import { NODE_WIDTH, NODE_HEIGHT } from "./constants.js";

// 拖拽吸附 / 框选对齐。
// 吸附：底部工具栏开关打开后，拖动节点自动吸到邻近节点的边缘线
// （顶/中/底、左/中/右共六条线，离哪条近就吸哪条，不看拖动方向；
//  只判定当前可视区域内的节点，视口外的不参与），吸附期间画一条参考线。
// 对齐：框选 2 个及以上节点后，顶部对齐条把选中节点向包围盒的边 / 中线收拢。
// 对齐前先做「刚性分组」：在排开轴线上已经互相对齐的节点（任一条边缘线
// 相差 ≤ 容差）归为一组，整组平移、组内相对位置不变，避免把竖排 / 横排
// 结构拆散；组与组之间沿排开轴做防碰撞排开。

const SNAP_STORAGE_KEY = "ic-canvas-snap";
// 连线显示模式：all（全部）/ selected（仅选中节点的连线）/ none（全部隐藏）
const EDGE_MODE_KEY = "ic-canvas-edge-mode";
const EDGE_MODES = ["all", "selected", "none"];
// 命中阈值（屏幕像素）：吸附判定按当前缩放折算成画布坐标， zoom 越大判定越松
const SNAP_THRESHOLD_PX = 8;

// 节点实际尺寸：Vue Flow 测量过的 dimensions 优先；
// 视口外的节点没被测量（only-render-visible-elements），退回创建时记的 data.w/h
function nodeSize(node) {
  const w = Number(node?.dimensions?.width) || Number(node?.data?.w) || NODE_WIDTH;
  const h = Number(node?.dimensions?.height) || Number(node?.data?.h) || NODE_HEIGHT;
  return { w, h };
}

// 当前可视区域换算成画布坐标：{ x, y, w, h }。
// 拿不到画布容器（比如测试环境没挂载）时返回 null，调用方跳过过滤、全量判定。
function visibleCanvasRect(flow, viewport) {
  const el = flow?.vueFlowRef?.value || flow?.vueFlowRef;
  if (!el?.getBoundingClientRect) return null;
  const rect = el.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const zoom = Number(viewport?.zoom) || 1;
  return {
    x: -(Number(viewport?.x) || 0) / zoom,
    y: -(Number(viewport?.y) || 0) / zoom,
    w: rect.width / zoom,
    h: rect.height / zoom,
  };
}

export function useGraphSnap({ flow, nodes, viewport, layoutRevision, boxSelectedIds, captureUndo }) {
  // 开关只存 localStorage：属于画布操作习惯，不值得进后端配置文件
  const snapEnabled = ref(false);
  try {
    snapEnabled.value = localStorage.getItem(SNAP_STORAGE_KEY) === "1";
  } catch {
    // 隐私模式读不了就用默认值
  }

  // 当前显示的吸附参考线：{ axis: "x" | "y", at, from, to }，坐标为画布坐标
  const snapGuides = ref([]);

  function toggleSnap() {
    snapEnabled.value = !snapEnabled.value;
    try {
      localStorage.setItem(SNAP_STORAGE_KEY, snapEnabled.value ? "1" : "0");
    } catch {
      // 写不了就算了，本次会话内照常生效
    }
    if (!snapEnabled.value) snapGuides.value = [];
  }

  // 连线显示模式：三态循环 all → selected → none → all。
  // 只改显示、不动 edges 数据——隐藏连线不影响连通性、运行，端口也照常高亮
  // （端口的高亮来自 connectedTargets，它读的是 edges，不是「渲染出来的线」）。
  const edgeMode = ref("all");
  try {
    const saved = localStorage.getItem(EDGE_MODE_KEY);
    if (EDGE_MODES.includes(saved)) edgeMode.value = saved;
  } catch {
    // 隐私模式读不了就用默认值
  }

  function cycleEdgeMode() {
    const idx = EDGE_MODES.indexOf(edgeMode.value);
    edgeMode.value = EDGE_MODES[(idx + 1) % EDGE_MODES.length];
    try {
      localStorage.setItem(EDGE_MODE_KEY, edgeMode.value);
    } catch {
      // 写不了就算了，本次会话内照常生效
    }
  }

  // 本次拖动开始时被抓节点的 id 和原始坐标：拖动中靠它算主轴方向
  let dragAnchor = null;

  const offDragStart = flow.onNodeDragStart((payload) => {
    snapGuides.value = [];
    const node = payload?.node || payload?.nodes?.[0];
    dragAnchor = node ? { id: node.id, x: node.position.x, y: node.position.y } : null;
  });

  const offDrag = flow.onNodeDrag((payload) => {
    if (!snapEnabled.value || !dragAnchor) return;
    // payload.nodes 是 Vue Flow 内部状态里的节点对象（带 dimensions），
    // 直接改它们的 position 就能在下一帧渲染里生效
    const dragged = payload?.nodes?.length ? payload.nodes : payload?.node ? [payload.node] : [];
    if (!dragged.length) return;
    const anchor = dragged.find((item) => item.id === dragAnchor.id) || dragged[0];
    const dx = anchor.position.x - dragAnchor.x;
    const dy = anchor.position.y - dragAnchor.y;
    // 还没动 / 纯点击：不做吸附，也不画线
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
    // 吸附不看拖动方向（按累计位移判主轴在来回拖时会失灵），每帧把
    // 横竖两个轴的候选线全部过一遍，谁离命中阈值近就吸谁
    const zoom = Number(viewport.value?.zoom) || 1;
    const threshold = SNAP_THRESHOLD_PX / zoom;
    const draggingIds = new Set(dragged.map((item) => item.id));
    const anchorSize = nodeSize(anchor);
    // 只判定可视区域内的节点：视口外的参考线看不见，吸过去反而莫名其妙
    const view = visibleCanvasRect(flow, viewport.value);
    // 被抓节点的三条候选线（竖：顶/中/底；横：左/中/右）
    const mineV = [
      anchor.position.y,
      anchor.position.y + anchorSize.h / 2,
      anchor.position.y + anchorSize.h,
    ];
    const mineH = [
      anchor.position.x,
      anchor.position.x + anchorSize.w / 2,
      anchor.position.x + anchorSize.w,
    ];

    // 两个轴各自找一个「最近的」候选：竖线（x 轴）和横线（y 轴）可以同时命中。
    // 以前只留一个 best，横竖都够得着时只会取更近的那个轴——拖到角上对齐时
    // 只能吸一边，另一边的线明明也在范围内却没用上。
    let bestX = null;
    let bestY = null;
    const consider = (axis, delta, line, other) => {
      if (Math.abs(delta) > threshold) return;
      const cur = axis === "x" ? bestX : bestY;
      // 同轴多个候选命中时取更近的那条
      if (!cur || Math.abs(delta) < Math.abs(cur.delta)) {
        const hit = { axis, delta, at: line, other };
        if (axis === "x") bestX = hit;
        else bestY = hit;
      }
    };
    for (const other of flow.nodes.value) {
      if (draggingIds.has(other.id)) continue;
      const { w, h } = nodeSize(other);
      // 整块在可视区域外的节点不参与判定
      if (view) {
        const ox = other.position.x;
        const oy = other.position.y;
        if (ox + w < view.x || ox > view.x + view.w || oy + h < view.y || oy > view.y + view.h) continue;
      }
      for (const line of [other.position.y, other.position.y + h / 2, other.position.y + h]) {
        for (const m of mineV) consider("y", line - m, line, other);
      }
      for (const line of [other.position.x, other.position.x + w / 2, other.position.x + w]) {
        for (const m of mineH) consider("x", line - m, line, other);
      }
    }

    if (!bestX && !bestY) {
      snapGuides.value = [];
      return;
    }
    // 多选拖动时整组平移同一个量，保持相对位置不变
    const shiftX = bestX ? bestX.delta : 0;
    const shiftY = bestY ? bestY.delta : 0;
    for (const item of dragged) {
      item.position = { x: item.position.x + shiftX, y: item.position.y + shiftY };
    }
    // 参考线长度：盖住整组被拖节点和目标节点在垂直于吸附轴方向上的并集。
    // 两个轴都命中时各画一条（一竖一横），互不影响
    const spanLine = (best) => {
      let from = Infinity;
      let to = -Infinity;
      const span = (item) => {
        const { w, h } = nodeSize(item);
        if (best.axis === "y") {
          from = Math.min(from, item.position.x);
          to = Math.max(to, item.position.x + w);
        } else {
          from = Math.min(from, item.position.y);
          to = Math.max(to, item.position.y + h);
        }
      };
      for (const item of dragged) span(item);
      span(best.other);
      return { axis: best.axis, at: best.at, from, to };
    };
    const guides = [];
    if (bestX) guides.push(spanLine(bestX));
    if (bestY) guides.push(spanLine(bestY));
    snapGuides.value = guides;
  });

  const offDragStop = flow.onNodeDragStop(() => {
    dragAnchor = null;
    snapGuides.value = [];
  });

  onScopeDispose(() => {
    offDragStart();
    offDrag();
    offDragStop();
  });

  // ---------------------------------------------------------- 框选对齐
  // 选中节点的包围盒（画布坐标）：对齐条靠它定位到框选框上方，
  // viewport 变化时 App.vue 再把它换算成屏幕坐标，实现"跟着画布走"
  const selectionBounds = computed(() => {
    if (boxSelectedIds.size < 2) return null;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    let count = 0;
    for (const item of nodes.value) {
      if (!boxSelectedIds.has(item.id)) continue;
      count += 1;
      const { w, h } = nodeSize(item);
      const x = Number(item.position?.x) || 0;
      const y = Number(item.position?.y) || 0;
      minX = Math.min(minX, x);
      minY = Math.min(minY, y);
      maxX = Math.max(maxX, x + w);
      maxY = Math.max(maxY, y + h);
    }
    if (count < 2) return null;
    return { x: minX, y: minY, w: maxX - minX, h: maxY - minY };
  });

  // 对齐后沿基准线排开时，相邻两个组之间留的画布像素间距
  const ALIGN_GAP = 24;
  // 刚性分组容差（画布像素）：排开轴线上任一条线（左/中/右 或 顶/中/底）
  // 相差在这个值以内的节点视为「已经对齐好了」，归为同一组
  const ALIGN_GROUP_TOL = 8;

  // kind: left / hcenter / right / top / vcenter / bottom，全部相对选中节点的包围盒。
  // 分三步：
  // 0) 刚性分组——垂直对齐类（top/vcenter/bottom）看 x 轴线，节点间左/中/右
  //    任一条线相差 ≤ 容差就归为一组（并查集传递合并）；水平对齐类看 y 轴线。
  //    组是刚体：对齐时整组平移，组内相对位置原样保留。
  // 1) 每个组作为整体收到基准线上（组的边 / 中心落在目标线，组内偏移不变）。
  // 2) 沿排开轴按组做防碰撞排开：组跟组重叠（含间距）才整组顺推，组内不动。
  function alignSelected(kind) {
    // 分布 / 整理不是「对齐」，这里按名字转发
    if (kind === "distribute-horizontal") return distribute("horizontal");
    if (kind === "distribute-vertical") return distribute("vertical");
    if (kind === "tidy") return tidyUp();
    const targets = nodes.value.filter((item) => boxSelectedIds.has(item.id));
    if (targets.length < 2) return;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    const boxes = targets.map((item) => {
      const { w, h } = nodeSize(item);
      const x = Number(item.position?.x) || 0;
      const y = Number(item.position?.y) || 0;
      minX = Math.min(minX, x);
      minY = Math.min(minY, y);
      maxX = Math.max(maxX, x + w);
      maxY = Math.max(maxY, y + h);
      return { item, x, y, w, h };
    });
    // 排开轴：top/vcenter/bottom 改 y、沿 x 排开；left/hcenter/right 反之
    const sweepX = kind === "top" || kind === "vcenter" || kind === "bottom";
    // 分组检测用的三条线：垂直对齐类看 x（左/中/右），水平对齐类看 y（顶/中/底）
    const alignLines = (b) => {
      const p = sweepX ? b.x : b.y;
      const s = sweepX ? b.w : b.h;
      return [p, p + s / 2, p + s];
    };
    // 并查集：任一条线命中容差就并成一组
    const parent = boxes.map((_, i) => i);
    const find = (i) => {
      while (parent[i] !== i) {
        parent[i] = parent[parent[i]];
        i = parent[i];
      }
      return i;
    };
    for (let i = 0; i < boxes.length; i++) {
      const li = alignLines(boxes[i]);
      for (let j = i + 1; j < boxes.length; j++) {
        const lj = alignLines(boxes[j]);
        const hit = li.some((a) => lj.some((b) => Math.abs(a - b) <= ALIGN_GROUP_TOL));
        if (!hit) continue;
        const ri = find(i);
        const rj = find(j);
        if (ri !== rj) parent[rj] = ri;
      }
    }
    const units = [];
    const unitOf = new Map();
    boxes.forEach((b, i) => {
      const r = find(i);
      if (!unitOf.has(r)) {
        unitOf.set(r, []);
        units.push(unitOf.get(r));
      }
      unitOf.get(r).push(b);
    });
    // 第一步：整组收到基准线上。组的对齐轴包围范围 [uMin, uMax]，
    // 按 kind 算整组的平移量 delta，组内每个节点保持相对偏移
    const dest = new Map();
    for (const unit of units) {
      let uMin = Infinity;
      let uMax = -Infinity;
      for (const b of unit) {
        const p = sweepX ? b.y : b.x;
        const s = sweepX ? b.h : b.w;
        uMin = Math.min(uMin, p);
        uMax = Math.max(uMax, p + s);
      }
      let delta;
      if (kind === "left") delta = minX - uMin;
      else if (kind === "top") delta = minY - uMin;
      else if (kind === "right") delta = maxX - uMax;
      else if (kind === "bottom") delta = maxY - uMax;
      else if (kind === "hcenter") delta = (minX + maxX) / 2 - (uMin + uMax) / 2;
      else if (kind === "vcenter") delta = (minY + maxY) / 2 - (uMin + uMax) / 2;
      else return;
      for (const b of unit) {
        dest.set(b.item.id, {
          x: b.x + (sweepX ? 0 : delta),
          y: b.y + (sweepX ? delta : 0),
        });
      }
    }
    // 第二步：组间防碰撞排开。沿排开轴按组范围排开顺序检查：
    // 当前组的起点挤进上一个组的终点 + 间距里就整组顺推
    const unitSpan = (unit, useDest) => {
      let lo = Infinity;
      let hi = -Infinity;
      for (const b of unit) {
        const d = useDest ? dest.get(b.item.id) : b;
        const start = sweepX ? d.x : d.y;
        const end = sweepX ? d.x + b.w : d.y + b.h;
        lo = Math.min(lo, start);
        hi = Math.max(hi, end);
      }
      return [lo, hi];
    };
    const ordered = [...units].sort((a, b) => unitSpan(a, false)[0] - unitSpan(b, false)[0]);
    for (let i = 1; i < ordered.length; i++) {
      const prevEnd = unitSpan(ordered[i - 1], true)[1];
      const [curStart] = unitSpan(ordered[i], true);
      const limit = prevEnd + ALIGN_GAP;
      if (curStart >= limit) continue;
      const push = limit - curStart;
      for (const b of ordered[i]) {
        const d = dest.get(b.item.id);
        if (sweepX) d.x += push;
        else d.y += push;
      }
    }
    // 只把真正动了的节点写回去
    const moves = new Map();
    for (const box of boxes) {
      const d = dest.get(box.item.id);
      if (d.x !== box.x || d.y !== box.y) moves.set(box.item.id, d);
    }
    if (!moves.size) return;
    captureUndo(true);
    // v-model 的监听只看数组引用和长度：原地改 position 不会同步进 Vue Flow
    // 内部状态，必须整表换新数组（粘贴 / 恢复走的就是这条路）
    nodes.value = nodes.value.map((item) =>
      moves.has(item.id) ? { ...item, position: moves.get(item.id) } : item
    );
    layoutRevision.value += 1;
  }

  // ---------------------------------------------------------- 分布（Distribute）
  // 对标 Figma：**首尾固定，中间等间距**。
  // 固定最左和最右（或最上和最下）两个节点，把中间的按「间隙相等」铺开。
  // 和「对齐」不同：对齐是把边收到同一根线上；分布是在两端之间摊开。
  function distribute(axis) {
    const boxes = nodes.value
      .filter((item) => boxSelectedIds.has(item.id))
      .map((item) => {
        const { w, h } = nodeSize(item);
        const x = Number(item.position?.x) || 0;
        const y = Number(item.position?.y) || 0;
        return { item, x, y, w, h };
      });
    if (boxes.length < 3) return;   // 少于 3 个没有「中间」可分布
    const horizontal = axis === "horizontal";
    // 按这个方向上的起点排序（左→右 / 上→下）
    const sorted = [...boxes].sort((a, b) => (horizontal ? a.x - b.x : a.y - b.y));
    const first = sorted[0];
    const last = sorted[sorted.length - 1];
    // 两端的「内侧边」之间可用的总空间
    const spanStart = horizontal ? first.x + first.w : first.y + first.h;
    const spanEnd = horizontal ? last.x : last.y;
    const totalGap = spanEnd - spanStart;
    const inner = sorted.slice(1, -1);
    if (!inner.length) return;
    const widthSum = inner.reduce((sum, b) => sum + (horizontal ? b.w : b.h), 0);
    // 每个间隙 = (总空间 - 中间节点宽度之和) / (间隙数)
    const gap = (totalGap - widthSum) / (inner.length + 1);
    if (!Number.isFinite(gap)) return;
    const moves = new Map();
    let cursor = spanStart + gap;
    for (const b of inner) {
      const pos = Math.round(cursor);
      const next = horizontal ? { x: pos, y: b.y } : { x: b.x, y: pos };
      if (Math.abs(next.x - b.x) > 0.5 || Math.abs(next.y - b.y) > 0.5) moves.set(b.item.id, next);
      cursor += (horizontal ? b.w : b.h) + gap;
    }
    if (!moves.size) return;
    captureUndo(true);
    nodes.value = nodes.value.map((item) =>
      moves.has(item.id) ? { ...item, position: moves.get(item.id) } : item
    );
    layoutRevision.value += 1;
  }

  // ---------------------------------------------------------- 整理（Tidy up）
  // 对标 Figma 的 Tidy up：把散乱的选中节点按「排 / 列」重新摆等距，
  // 关键是**保留行结构**——不像「左对齐」那样把多排全挤成一列。
  //
  // 1) 按 y 方向的重叠把节点聚成「排」（y 有重叠 → 同一排）
  // 2) 每排内部：按 x 排序、保持行内顺序、等间距
  // 3) 排与排之间：等间距
  // 4) 排与排的左边对齐到同一个 x（整个选区的 minX）
  // 这样原本两排的布局，整理完还是两排，只是排内和排间都整齐了。
  function tidyUp() {
    const boxes = nodes.value
      .filter((item) => boxSelectedIds.has(item.id))
      .map((item) => {
        const { w, h } = nodeSize(item);
        const x = Number(item.position?.x) || 0;
        const y = Number(item.position?.y) || 0;
        return { item, x, y, w, h };
      });
    if (boxes.length < 2) return;

    // 按 y 聚类成「排」：**看 y 中心是否接近**，不看范围有没有重叠。
    //
    // 以前是用「范围有重叠」判——那样会像并查集一样传递：
    // 节点 A 和 B 重叠 → 并进一排（范围被拉大）→ C 又和这个范围重叠 → 也进 ...
    // 15 个散落节点被串成一排（2026-12-22 实测：点「整理」全变一行）。
    // 中心线比较没有传递性；阈值取半个节点高（同排的 y 中心就该对齐）
    const rows = [];
    for (const b of [...boxes].sort((p, q) => p.y - q.y)) {
      const centerY = b.y + b.h / 2;
      // 找「中心线最接近」的那一排
      let best = null;
      let bestDist = Infinity;
      for (const row of rows) {
        const rowCenter = row.reduce((sum, r) => sum + (r.y + r.h / 2), 0) / row.length;
        const dist = Math.abs(centerY - rowCenter);
        const tol = (Math.max(b.h, ...row.map((r) => r.h))) / 2;
        if (dist <= tol && dist < bestDist) {
          best = row;
          bestDist = dist;
        }
      }
      if (best) best.push(b);
      else rows.push([b]);
    }
    // 排内按 x 排序（保持用户从左到右的意图）
    for (const row of rows) row.sort((p, q) => p.x - q.x);

    const minX = Math.min(...boxes.map((b) => b.x));
    const moves = new Map();

    // 每排宽 = 节点宽度之和；排内间隙按「统一间隙」铺开
    // 统一间隙取：所有排里「紧挨着两节点」的最小间隙，没有就用对齐用的 ALIGN_GAP
    let rowGap = ALIGN_GAP;
    for (const row of rows) {
      for (let i = 1; i < row.length; i += 1) {
        const g = row[i].x - (row[i - 1].x + row[i - 1].w);
        if (Number.isFinite(g) && g > 0 && g < rowGap) rowGap = g;
      }
    }
    // 排高：取该排最高的节点；排间间隙同样用 ALIGN_GAP
    let cursorY = Math.min(...boxes.map((b) => b.y));
    for (const row of rows) {
      let cursorX = minX;
      for (const b of row) {
        const next = { x: Math.round(cursorX), y: Math.round(cursorY) };
        if (Math.abs(next.x - b.x) > 0.5 || Math.abs(next.y - b.y) > 0.5) moves.set(b.item.id, next);
        cursorX += b.w + rowGap;
      }
      cursorY += Math.max(...row.map((b) => b.h)) + ALIGN_GAP;
    }
    if (!moves.size) return;
    captureUndo(true);
    nodes.value = nodes.value.map((item) =>
      moves.has(item.id) ? { ...item, position: moves.get(item.id) } : item
    );
    layoutRevision.value += 1;
  }

  return {
    snapEnabled, snapGuides, toggleSnap, alignSelected, distribute, tidyUp, selectionBounds,
    edgeMode, cycleEdgeMode,
  };
}