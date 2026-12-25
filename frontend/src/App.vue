<template>
  <div class="page">
    <div
      ref="wrapEl"
      class="flow-wrap"
      :class="{ 'is-drop-file': dragging, 'is-far': isFarZoom }"
      @dblclick.capture="onDblClick"
      @click.capture="blurChromeButton"
      @mousemove.passive="onCanvasPointerMove"
      @mouseleave="clearPastePointer"
      @click="rememberNode"
      @dragover.prevent="onDragOver"
      @dragleave="onDragLeave"
      @drop.prevent="onDrop"
      @contextmenu="onContextMenu"
    >
      <!-- connection-radius 设为 0：落点只认"鼠标在节点上"，
           否则光标离节点还有 70px 就会被端口吸过去 -->
      <VueFlow
        id="canvas"
        v-model:nodes="nodes"
        v-model:edges="edges"
        :node-types="nodeTypes"
        :edge-types="edgeTypes"
        :default-viewport="defaultViewport"
        :min-zoom="0.02"
        :max-zoom="2"
        :zoom-on-double-click="false"
        :connection-radius="0"
        connection-mode="strict"
        :selection-key-code="selectionKeyCode"
        :delete-key-code="deleteKeyCode"
        only-render-visible-elements
      >
        <Background :pattern-color="canvasGridColor" :gap="20" />

        <!-- 连接预览线：鼠标落在节点上时吸附到该节点的默认端口（左入 / 右出） -->
        <template #connection-line="line">
          <path
            :d="connectLinePath(line)"
            class="vue-flow__connection-path"
            :class="{ 'is-snapped': !!connectSnap }"
          />
        </template>
      </VueFlow>

      <!-- 划线切断连线：按住 Ctrl / Option 在空白处拖出一条红线 -->
      <svg
        v-if="cutting"
        class="cut-layer"
        :width="cutSize.w"
        :height="cutSize.h"
      >
        <path :d="cutPath" class="cut-line" />
      </svg>

      <!-- 拖拽吸附参考线：跟随视口平移缩放，纯展示不接事件 -->
      <div v-if="snapGuides.length" class="snap-guides">
        <div
          v-for="(guide, i) in snapGuides"
          :key="i"
          class="snap-guide"
          :class="guide.axis === 'y' ? 'snap-guide--h' : 'snap-guide--v'"
          :style="snapGuideStyle(guide)"
        />
      </div>

      <!-- 框选 2 个及以上节点：对齐条浮在框选框正上方，跟着画布平移缩放走 -->
      <AlignBar
        v-if="selectionBounds"
        :count="boxSelectedIds.size"
        :style="alignBarStyle"
        @align="alignSelected"
      />

      <!-- 右上角：提示词 / 资产库 面板 -->
      <LibraryDock />

      <!-- 底部居中：视图与配置快捷栏 -->
      <TabBar
        :agent-open="agentOpen"
        :snap="snapEnabled"
        :edge-mode="edgeMode"
        @toggle-snap="toggleSnap"
        @cycle-edge-mode="cycleEdgeMode"
        @focus="focusLastNode"
        @fit="fitCanvasView"
        @canvas="openDialog('canvas')"
        @assets="openDialog('assets')"
        @workflow="openDialog('workflow')"
        @locate="locateByTitle"
        @agent="toggleAgentPanel"
      />

      <!-- 右下角画布缩略图：只画节点轮廓 + 当前视口框，点击跳转 -->
      <CanvasMinimap />

      <!-- Agent 对话面板：由底部工具栏右侧的机器人按钮唤起 -->
      <AgentPanel v-if="agentOpen" @close="closeAgentPanel" />
    </div>

    <!-- 右键画布空白处：在鼠标位置弹出的节点菜单 -->
    <CanvasContextMenu
      :open="contextMenu.open"
      :x="contextMenu.x"
      :y="contextMenu.y"
      :items="contextMenuItems"
      :header="contextMenuHeader"
      @pick="onContextPick"
      @close="closeContextMenu"
    />

    <component v-for="dialog in dialogs" :is="dialog.component" :key="dialog.key" />

    <!-- 内嵌 ComfyUI 原生节点图编辑器：保存后自动同步为 API 供画布节点使用 -->
    <WorkflowEditorModal
      v-if="editorTarget"
      :name="editorTarget"
      @close="editorTarget = ''"
    />

    <!-- 全站轻提示：所有「已保存 / 已复制 / 失败」都走这一个出口 -->
    <ToastHost />

    <!-- 全站二次确认：confirm() / prompt() 统一在这里渲染，不再各写气泡 -->
    <ConfirmHost />

    <!-- Shift 拖动节点时的素材影子：独立组件，只有它跟着指针重渲染 -->
    <MediaDragGhost :drag="mediaDrag" />
  </div>
</template>

<script setup>
import { computed, markRaw, nextTick, onBeforeUnmount, onMounted, provide, ref, watch } from "vue";
import { VueFlow, getBezierPath } from "@vue-flow/core";
import { Background } from "@vue-flow/background";
import { gestureHeld, matchShortcut } from "./shared/keyboard/keymap.js";
import WorkflowNode from "./features/canvas/node/Node.vue";
import PreprocessNode from "./features/canvas/node/PreprocessNode.vue";
import TimelineNode from "./features/canvas/node/TimelineNode.vue";
import PromptNode from "./features/canvas/node/PromptNode.vue";
import CanvasEdge from "./features/canvas/Edge.vue";
import CanvasContextMenu from "./features/canvas/CanvasContextMenu.vue";
import MediaDragGhost from "./features/canvas/MediaDragGhost.vue";
import CanvasMinimap from "./features/canvas/CanvasMinimap.vue";
import TabBar from "./features/canvas/TabBar.vue";
import AlignBar from "./features/canvas/AlignBar.vue";
import AgentPanel from "./features/agent/AgentPanel.vue";
import LibraryDock from "./features/library/LibraryDock.vue";
import WorkflowEditorModal from "./features/workflow/WorkflowEditorModal.vue";
import ToastHost from "./ui/ToastHost.vue";
import ConfirmHost from "./ui/ConfirmHost.vue";
import { dialogs } from "./dialogs.js";
import { openDialog, closeAllDialogs } from "./shared/dialogState.js";
import { useGraph } from "./features/canvas/useGraph.js";
import { useCanvas } from "./features/canvas/useCanvas.js";
import { useLibrary } from "./features/library/useLibrary.js";
import { FILE_ASSET_DRAG_TYPE, PROMPT_DRAG_TYPE, propertyToInput } from "./shared/assetDrag.js";
import { useTheme } from "./shared/useTheme.js";
import { saveBlob } from "./shared/utils/download.js";
import { reportCanvas } from "./features/agent/api.js";
import { fetchPropertyTree, packageAssets, propertyAction } from "./features/library/api.js";

const { canvasGridColor } = useTheme();
// 拖提示词落到普通节点：优先交给节点自己的替换通道（和双击写提示词同一条路）
const { replacePromptText } = useLibrary();

// ---------------------------------------------------------------- 连接预览线吸附
// 拉线时整块节点都是连接热区，所以预览线也要吸到节点的默认端口（左入 / 右出），
// 而不是停在鼠标位置直接插进节点里，保持和正常连线一致的视觉。
// 吸附点由 useGraph 在拉线过程中计算（它还要用同一个结果决定松手连到哪个节点）

function connectLinePath(line) {
  // Vue Flow 靠近合法端口时已经把 connectionPosition 换成端口坐标，这里只补节点主体的情况
  const snap = connectSnap.value;
  const [d] = getBezierPath({
    sourceX: line.sourceX,
    sourceY: line.sourceY,
    sourcePosition: line.sourcePosition,
    targetX: snap ? snap.x : line.targetX,
    targetY: snap ? snap.y : line.targetY,
    targetPosition: snap ? snap.position : line.targetPosition,
  });
  return d;
}

// 缩小到 45% 以下时，节点和卡片的阴影基本看不出来，但每一层阴影都要单独合成；
// 节点一多就是纯 GPU 负担，直接关掉
const isFarZoom = computed(() => (Number(viewport.value?.zoom) || 1) < 0.45);

// 吸附参考线：画布坐标 → 屏幕坐标（和 visibleNodeIds 反推视口用的是同一套变换）
function snapGuideStyle(guide) {
  const pan = viewport.value || { x: 0, y: 0, zoom: 1 };
  const zoom = Number(pan.zoom) || 1;
  if (guide.axis === "y") {
    // 横线：定 top，横向从 from 铺到 to
    return {
      top: `${guide.at * zoom + pan.y}px`,
      left: `${guide.from * zoom + pan.x}px`,
      width: `${(guide.to - guide.from) * zoom}px`,
    };
  }
  // 竖线：定 left，纵向从 from 铺到 to
  return {
    left: `${guide.at * zoom + pan.x}px`,
    top: `${guide.from * zoom + pan.y}px`,
    height: `${(guide.to - guide.from) * zoom}px`,
  };
}

const nodeTypes = {
  workflow: markRaw(WorkflowNode),
  preprocess: markRaw(PreprocessNode),
  text: markRaw(PromptNode),
  timeline: markRaw(TimelineNode),
};
const edgeTypes = { canvas: markRaw(CanvasEdge) };

// 画布初始缩放：改 zoom 即可（1 = 100%）
const defaultViewport = { x: 0, y: 0, zoom: 0.7 };

const {
  nodes,
  edges,
  connectSnap,
  connectedSources,
  connectedTargets,
  boxSelectedIds,
  visibleNodeIds,
  viewport,
  viewportEl,
  visibleRect,
  runStates,
  submitExecution,
  trackPrompt,
  abortPrompt,
  onDblClick,
  importMedia,
  appendMedia,
  appendItems,
  appendFilesToShot,
  spawnChildNode,
  spawnPreprocessNode,
  spawnTimelineNode,
  spawnPromptNode,
  runPreprocess,
  cancelPreprocess,
  createShot,
  preprocessStates,
  edgeFlow,
  toggleEdgeFlow,
  canvasPoint,
  addNode,
  slotInView,
  runShotNode,
  // canvas_ops 连环 run 时要先同步占位再提交：
  // 光按拓扑序调用不够，preflightRun 里的 await 会让出事件循环，
  // 上游字段请求慢一点，下游就先占位提交了（时好时坏的根因）
  markScheduling,
  clearScheduling,
  ensureWorkflows,
  addEdge,
  inheritMedia,
  duplicateNode,
  duplicateNodeCopy,
  deleteNode,
  spawnMediaNodeAt,
  spawnItemsNodeAt,
  spawnPromptNodeAt,
  setNodePrompt,
  writeParams,
  setNodeMedia,
  itemsFromRefs,
  setPastePointer,
  clearPastePointer,
  uploadAsset,
  retryUpload,
  waitForUploads,
  markUploading,
  clearUploading,
  markWaiting,
  clearWaiting,
  nodeBusy,
  replaceMediaItem,
  spawnDetachedNode,
  exportCanvas,
  loadCanvas,
  resetCanvas,
  focusNode,
  fitCanvas,
  locateByTitle,
  renameNode,
  findNode,
  findNodeByTitle,
  captureUndo,
  undo,
  cutEdges,
  layoutRevision,
  setRunScope,
  restoreRunStates,
  mediaDropTarget,
  mediaDragZone,
  mediaDrag,
  mediaDragOverAgent,
  selectionKeyCode,
  deleteKeyCode,
  snapEnabled,
  snapGuides,
  toggleSnap,
  edgeMode,
  cycleEdgeMode,
  alignSelected,
  selectionBounds,
} = useGraph();

// 对齐条位置：选中节点包围盒（画布坐标）→ 屏幕坐标，钉在框上方居中。
// 上方放不下（贴近视口顶）就翻到框下方；左右也夹在可视范围内。
const alignBarStyle = computed(() => {
  const box = selectionBounds.value;
  if (!box) return {};
  const pan = viewport.value || { x: 0, y: 0, zoom: 1 };
  const zoom = Number(pan.zoom) || 1;
  const halfBar = 130; // 对齐条大约半宽，用于左右夹取
  const left = Math.min(
    Math.max((box.x + box.w / 2) * zoom + pan.x, halfBar),
    Math.max(window.innerWidth - halfBar, halfBar),
  );
  const above = box.y * zoom + pan.y - 10;
  if (above < 56) {
    // 上方不够放：翻到框选框下方
    return {
      left: `${left}px`,
      top: `${(box.y + box.h) * zoom + pan.y + 10}px`,
      transform: "translateX(-50%)",
    };
  }
  return {
    left: `${left}px`,
    top: `${above}px`,
    transform: "translate(-50%, -100%)",
  };
});

// 影子叠几张卡片由组件自己算尺寸，这里只负责把拖拽状态传进去

// 记录鼠标停在画布上的位置：Ctrl/Cmd + V 时把副本粘到这里；
// 鼠标在资产库、工具栏等浮层上时不算画布位置，退回原有落位逻辑
function onCanvasPointerMove(event) {
  if (!(event.target instanceof Element) || !event.target.closest(".vue-flow")) {
    clearPastePointer();
    return;
  }
  setPastePointer(event.clientX, event.clientY);
}

// 最近一次点过的节点：纸飞机按钮优先聚焦它（没有点过节点就只是恢复默认视图）
const lastNodeId = ref(null);

function rememberNode(event) {
  const el = event.target instanceof Element ? event.target.closest(".vue-flow__node") : null;
  if (!el || !el.dataset.id) return;
  lastNodeId.value = el.dataset.id;
  // 点开的节点不再算框选，参数面板正常展开
  boxSelectedIds.delete(el.dataset.id);
}

// 鼠标点完工具栏 / 右上角胶囊上的按钮就让它失焦。
// Shift 是画布上的框选手势键，按钮留着焦点时按下 Shift，浏览器会把输入方式切回键盘、
// 给按钮补一圈默认焦点框，看着像画布上误触发了一个选框。
// 键盘触发的 click（Tab + Enter）detail 为 0，那种情况保留焦点，方便接着用键盘操作
function blurChromeButton(event) {
  if (event.detail === 0) return;
  const btn = event.target instanceof Element ? event.target.closest("button") : null;
  if (!btn || !btn.closest(".tabbar-row, .library-dock")) return;
  btn.blur();
}

function focusLastNode() {
  closeAllDialogs();
  // 优先定位正在运行的节点（多个时取最后开始的），没有运行中的再回退到最近点过的节点
  const running = Object.keys(runStates).filter(
    (id) => runStates[id]?.status === "running" && nodes.value.some((node) => node.id === id)
  );
  focusNode(running.length ? running[running.length - 1] : lastNodeId.value);
}

function fitCanvasView() {
  closeAllDialogs();
  fitCanvas();
}

// ---------------------------------------------------------------- Agent 对话面板
// 入口在底部工具栏右侧；面板实现见 AgentPanel.vue
const agentOpen = ref(false);

function toggleAgentPanel() {
  const opening = !agentOpen.value;
  agentOpen.value = opening;
  closeAllDialogs();
  // 打开面板时立即上报一次快照，确保 agent 问到时数据是新鲜的
  if (opening) reportCanvasSnapshot();
}

function closeAgentPanel() {
  agentOpen.value = false;
}

// ---------------------------------------------------------------- 画布快照上报
// 把节点/连线概要 POST 给后端，agent 提问时注入提示词，让它「看见」画布。
// 变更防抖 2 秒 + 每 30 秒兜底一次，避免频繁请求。
let snapshotTimer = 0;
let snapshotDebounce = 0;

/** 快照里要上报的节点：视窗内的那些（含一点外扩，避免边界上的节点被漏掉）。
 *
 * 上限再兜一层：视窗里真挤了 500 个也截到 120，
 * 剩下的靠 totalNodes 让模型知道还有多少。
 */
const SNAPSHOT_MAX_NODES = 120;
function visibleNodesForSnapshot() {
  const all = nodes.value || [];
  if (!all.length) return all;
  let rect = null;
  try {
    rect = visibleRect?.() || null;
  } catch {
    rect = null;
  }
  if (!rect || !(rect.width > 0)) return all.slice(0, SNAPSHOT_MAX_NODES);
  // 外扩半个视窗：用户往往在边界外一点的地方操作，全漏掉反而不对
  const padX = rect.width * 0.5;
  const padY = rect.height * 0.5;
  const left = rect.left - padX;
  const top = rect.top - padY;
  const right = rect.left + rect.width + padX;
  const bottom = rect.top + rect.height + padY;
  const picked = all.filter((n) => {
    const x = Number(n.position?.x) || 0;
    const y = Number(n.position?.y) || 0;
    const w = Number(n.data?.w) || 454;
    const h = Number(n.data?.h) || 226;
    return x < right && left < x + w && y < bottom && top < y + h;
  });
  // 视窗内一个都没有（用户滚到空白处）：退回最近的若干个，别让模型以为画布是空的
  if (!picked.length) {
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height / 2;
    return [...all]
      .sort((a, b) => {
        const da = Math.hypot((a.position?.x || 0) - cx, (a.position?.y || 0) - cy);
        const db = Math.hypot((b.position?.x || 0) - cx, (b.position?.y || 0) - cy);
        return da - db;
      })
      .slice(0, 12);
  }
  return picked.slice(0, SNAPSHOT_MAX_NODES);
}

async function reportCanvasSnapshot() {
  // Vue Flow 用 flow.addNodes 建节点，nodes（v-model）要等下一个 tick 才同步；
  // 助手刚建完节点紧接着查画布时，不等这一步就会看到「画布上没有节点」
  await nextTick();
  const payload = {
    // 用时间戳而不是页面内计数器：计数器刷新后归零，会被后端的「拒绝旧版本」
    // 判断当成过期数据整批丢掉，后端就一直停在刷新前那份（往往是空画布）快照
    seq: Date.now(),
    // 画布 id：后端按画布分别存快照，多标签页 / 多画布不会互相覆盖
    canvas: canvasIdOf(),
    // 只上报「视窗内的节点」：上千个节点的画布全量塞给模型，
    // 光节点清单就要 80k token，比整个上下文还大（2026-12-21 估算）。
    // 用户说「把视频排成一排」时指的也只是他看得见的那几个。
    // 视窗外的靠 totalNodes 让他知道「还有多少」，需要时用 scope=all 显式处理。
    totalNodes: nodes.value.length,
    nodes: visibleNodesForSnapshot().map((n) => ({
      id: n.id,
      type: n.type,
      // 坐标和尺寸：助手要排布就得知道现在谁在哪、占多大。
      // 以前只给清单不给坐标，用户说「把视频排成一排」时它只能盲调，
      // 改完还说不出到底对不对（2026-12-21 实测，连着试了七八轮）
      position: {
        x: Math.round(Number(n.position?.x) || 0),
        y: Math.round(Number(n.position?.y) || 0),
      },
      size: {
        w: Math.round(Number(n.data?.w) || 0),
        h: Math.round(Number(n.data?.h) || 0),
      },
      data: {
        title: n.data?.title || "",
        workflow: n.data?.workflow || "",
        params: n.data?.params || {},
        // 产物 / 输入素材数量：助手靠它判断这个节点有没有图、能不能直接跑，
        // 不再靠猜（以前它只看得到名字和工作流，很容易跑错节点）
        mediaCount: (n.data?.media || []).length,
        inputCount: (n.data?.inputMedia || []).length,
      },
    })),
    edges: edges.value.map((e) => ({ source: e.source, target: e.target })),
  };
  return reportCanvas(payload);
}

function scheduleSnapshot() {
  clearTimeout(snapshotDebounce);
  snapshotDebounce = setTimeout(reportCanvasSnapshot, 2000);
}

watch([nodes, edges], scheduleSnapshot, { deep: false });

const editorTarget = ref("");
function onEditWorkflowNodes(event) {
  editorTarget.value = event.detail?.name || "";
}

onMounted(() => {
  window.addEventListener("keydown", onEdgeModeKey);
  window.addEventListener("infinite-canvas:edit-workflow-nodes", onEditWorkflowNodes);
  reportCanvasSnapshot();
  snapshotTimer = setInterval(reportCanvasSnapshot, 30000);
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onEdgeModeKey);
  window.removeEventListener("infinite-canvas:edit-workflow-nodes", onEditWorkflowNodes);
  clearInterval(snapshotTimer);
  clearTimeout(snapshotDebounce);
});

// ---------------------------------------------------------------- 划线切断连线
// 按住 Ctrl / Option 在画布空白处拖拽，红线扫过的连线直接删除。
// pointerdown 必须挂在捕获阶段，否则 Vue Flow 会先把它当成画布平移
const wrapEl = ref(null);
const cutting = ref(false);

const cutPoints = ref([]);
const cutSize = ref({ w: 0, h: 0 });
let cutRect = { left: 0, top: 0 };
let cutFrame = 0;
// 两次重绘之间收到的点先攒在普通数组里，避免每个 pointermove 都触发一次渲染
let cutPending = [];
// 一次划线内只需要给所有连线采样一次（期间画布不会平移缩放）
let cutSamples = [];
let markedGroups = new Set();
const CUT_THRESHOLD = 6;

// 用二次贝塞尔把折线磨平：每段以采样点作为控制点、相邻点中点为端点，
// 拖动快了也能得到一条顺滑的曲线，而不是带棱角的折线
const cutPath = computed(() => {
  const points = cutPoints.value;
  if (points.length < 2) return "";
  let d = `M${points[0].x.toFixed(1)},${points[0].y.toFixed(1)}`;
  for (let i = 1; i < points.length - 1; i += 1) {
    const midX = (points[i].x + points[i + 1].x) / 2;
    const midY = (points[i].y + points[i + 1].y) / 2;
    d += ` Q${points[i].x.toFixed(1)},${points[i].y.toFixed(1)} ${midX.toFixed(1)},${midY.toFixed(1)}`;
  }
  const last = points[points.length - 1];
  d += ` L${last.x.toFixed(1)},${last.y.toFixed(1)}`;
  return d;
});

// 节点、面板、输入框上的拖拽不算划线
function isCutBlocked(target) {
  if (!(target instanceof Element)) return true;
  return !!target.closest(
    ".vue-flow__node, .vue-flow__handle, .library-dock, .canvas-tabbar, .canvas-menu, .node-panel, input, textarea, select, [contenteditable='true']"
  );
}

function onCutPointerDown(event) {
  if (event.button !== 0 || !gestureHeld("canvas.cutWire", event)) return;
  const wrap = wrapEl.value;
  if (!wrap || isCutBlocked(event.target)) return;

  // 拦掉画布平移，也避免选中文本
  event.preventDefault();
  event.stopPropagation();

  cutRect = wrap.getBoundingClientRect();
  cutSize.value = { w: cutRect.width, h: cutRect.height };
  cutPending = [];
  cutSamples = buildCutSamples();
  cutPoints.value = [
    { x: event.clientX - cutRect.left, y: event.clientY - cutRect.top },
  ];
  cutting.value = true;
  document.body.style.cursor = "crosshair";

  window.addEventListener("pointermove", onCutPointerMove, true);
  window.addEventListener("pointerup", onCutPointerUp, true);
  window.addEventListener("keydown", onCutKeyDown, true);
  window.addEventListener("blur", onCutCancel);
}

function onCutPointerMove(event) {
  // 合并掉一帧内的多个事件，点更密也更跟手
  const batch = event.getCoalescedEvents?.() || [];
  for (const item of batch.length ? batch : [event]) {
    const x = item.clientX - cutRect.left;
    const y = item.clientY - cutRect.top;
    const last = cutPending[cutPending.length - 1] || cutPoints.value[cutPoints.value.length - 1];
    if (!last) continue;
    if (Math.abs(x - last.x) < 1.5 && Math.abs(y - last.y) < 1.5) continue;
    cutPending.push({ x, y });
  }
  if (!cutPending.length) return;
  if (!cutFrame) cutFrame = requestAnimationFrame(flushCut);
}

// 每帧只重绘一次曲线，并只用新画出的线段做命中判定
function flushCut() {
  cutFrame = 0;
  if (!cutPending.length) return;
  const pending = cutPending;
  cutPending = [];
  let from = cutPoints.value[cutPoints.value.length - 1];
  cutPoints.value = cutPoints.value.concat(pending);
  for (const point of pending) {
    if (from) testCutSegment(from, point);
    from = point;
  }
}

function distanceToSegment(point, a, b) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const lengthSq = dx * dx + dy * dy;
  if (!lengthSq) return Math.hypot(point.x - a.x, point.y - a.y);
  let t = ((point.x - a.x) * dx + (point.y - a.y) * dy) / lengthSq;
  t = Math.min(1, Math.max(0, t));
  return Math.hypot(point.x - (a.x + t * dx), point.y - (a.y + t * dy));
}

// 划线开始时不采样路径点，只取每条连线的包围盒（getBBox 很快）。
// 以前每条边都要 getTotalLength + 逐个 getPointAtLength，那是 O(n²)，
// 连线一多按下去就会卡好几秒
function buildCutSamples() {
  const entries = [];
  const wrap = wrapEl.value;
  if (!wrap) return entries;

  const zoom = viewport.value.zoom || 1;
  const offsetX = viewport.value.x || 0;
  const offsetY = viewport.value.y || 0;

  for (const path of wrap.querySelectorAll(".vue-flow__edge-path")) {
    const group = path.closest(".vue-flow__edge");
    if (!group || !path.getBBox) continue;
    const box = path.getBBox();
    if (!box.width && !box.height) continue;
    entries.push({
      group,
      path,
      minX: box.x * zoom + offsetX,
      minY: box.y * zoom + offsetY,
      maxX: (box.x + box.width) * zoom + offsetX,
      maxY: (box.y + box.height) * zoom + offsetY,
      points: null,
    });
  }
  return entries;
}

// 线段扫到包围盒后，才真正把这条路径采样成屏幕坐标点，结果缓存在 entry 上
function sampleEntry(entry) {
  if (entry.points) return entry.points;
  const zoom = viewport.value.zoom || 1;
  const offsetX = viewport.value.x || 0;
  const offsetY = viewport.value.y || 0;
  const step = Math.max(5 / zoom, 2);
  const total = entry.path.getTotalLength ? entry.path.getTotalLength() : 0;
  const points = [];
  for (let length = 0; length < total; length += step) {
    const point = entry.path.getPointAtLength(length);
    points.push({ x: point.x * zoom + offsetX, y: point.y * zoom + offsetY });
  }
  if (total) {
    const end = entry.path.getPointAtLength(total);
    points.push({ x: end.x * zoom + offsetX, y: end.y * zoom + offsetY });
  }
  entry.points = points;
  return points;
}

// 新线段与已采样连线的最近距离：包围盒先排除，命中就高亮（只加不撤）
function testCutSegment(a, b) {
  const minX = Math.min(a.x, b.x) - CUT_THRESHOLD;
  const minY = Math.min(a.y, b.y) - CUT_THRESHOLD;
  const maxX = Math.max(a.x, b.x) + CUT_THRESHOLD;
  const maxY = Math.max(a.y, b.y) + CUT_THRESHOLD;

  for (const entry of cutSamples) {
    if (markedGroups.has(entry.group)) continue;
    if (
      entry.maxX < minX ||
      entry.minX > maxX ||
      entry.maxY < minY ||
      entry.minY > maxY
    ) continue;
    const points = sampleEntry(entry);
    for (const point of points) {
      if (distanceToSegment(point, a, b) <= CUT_THRESHOLD) {
        entry.group.classList.add("is-cutting");
        markedGroups.add(entry.group);
        break;
      }
    }
  }
}

function stopCutListeners() {
  window.removeEventListener("pointermove", onCutPointerMove, true);
  window.removeEventListener("pointerup", onCutPointerUp, true);
  window.removeEventListener("keydown", onCutKeyDown, true);
  window.removeEventListener("blur", onCutCancel);
  if (cutFrame) {
    cancelAnimationFrame(cutFrame);
    cutFrame = 0;
  }
}

function resetCut() {
  stopCutListeners();
  for (const group of markedGroups) group.classList.remove("is-cutting");
  markedGroups = new Set();
  cutSamples = [];
  cutPending = [];
  cutting.value = false;
  cutPoints.value = [];
  document.body.style.cursor = "";
}

function onCutPointerUp(event) {
  // 松手前最后一帧的点也要判定，否则末尾一段扫过的连线会漏掉
  if (cutPending.length) flushCut();
  stopCutListeners();
  if (event.button === 0) {
    const ids = [...markedGroups]
      .map((group) => group.getAttribute("data-id"))
      .filter(Boolean);
    if (ids.length) cutEdges(ids);
  }
  resetCut();
}

function onCutCancel() {
  resetCut();
}

function onCutKeyDown(event) {
  if (event.key !== "Escape") return;
  event.preventDefault();
  resetCut();
}

// 连线显示切换（默认 Alt+E，可在快捷键面板里改）。
// 焦点在输入框 / 面板里的时候不接，免得抢了打字
function onEdgeModeKey(event) {
  if (event.defaultPrevented || event.isComposing) return;
  const target = event.target;
  if (target instanceof HTMLElement) {
    if (target.isContentEditable) return;
    const tag = target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  }
  if (matchShortcut(event, "canvas") !== "canvas.cycleEdgeMode") return;
  event.preventDefault();
  cycleEdgeMode();
}

// 右键画布空白处：在鼠标位置弹出节点菜单。落在节点 / 面板 / 输入框上的右键保持原样
const contextMenu = ref({ open: false, x: 0, y: 0, nodeId: "", point: { x: 0, y: 0 } });
// 节点改名请求：由节点组件监听后打开左上角输入框
const renameRequest = ref("");
const CONTEXT_MENU_WIDTH = 176;
const CONTEXT_MENU_HEIGHT = 160;
const CONTEXT_MENU_NODE_HEIGHT = 224;

// 菜单标题：区分「新建节点」和「操作某个节点」
const contextMenuHeader = computed(() => {
  const id = contextMenu.value.nodeId;
  if (!id) return "新建节点";
  return nodes.value.find((item) => item.id === id)?.data?.title || "节点";
});

// 菜单项：有 nodeId 时是普通节点菜单，否则是画布空白处菜单
const contextMenuItems = computed(() => {
  const id = contextMenu.value.nodeId;
  if (!id) {
    return [
      { key: "prompt", label: "提示词节点", icon: ["M12 5v14", "M5 12h14"] },
      {
        key: "preprocess",
        label: "预处理节点",
        icon: ["M12 3l9 5-9 5-9-5 9-5Z", "M3 14l9 5 9-5"],
      },
      {
        key: "timeline",
        label: "时间线节点",
        icon: ["M4 5h16v14H4z", "M8 5v14M16 5v14", "M4 12h16"],
      },
    ];
  }
  const node = nodes.value.find((item) => item.id === id);
  const count = (node?.data?.media || []).filter((item) => item.ref?.filename).length;
  return [
    { key: "rename", label: "重命名", icon: ["M4 20h4L20 8l-4-4L4 16v4Z"] },
    { key: "copyNode", label: "复制节点", icon: ["M9 9h10v10H9z", "M5 15V5h10"] },
    {
      key: "deleteNode",
      label: "删除节点",
      danger: true,
      icon: ["M4 7h16", "M9 7V4h6v3", "M6 7l1 13h10l1-13"],
    },
    {
      key: "download",
      label: count > 1 ? "打包下载资产" : "下载资产",
      disabled: count === 0,
      icon: ["M12 3v12", "M7 11l5 5 5-5", "M4 20h16"],
    },
    {
      key: "collect",
      label: "收藏资产",
      disabled: count === 0,
      icon: ["M12 4l2.4 5.2 5.6.7-4.1 4 1 5.6L12 16.9 6.1 19.5l1-5.6-4.1-4 5.6-.7L12 4Z"],
      // 二级菜单：当前画布的收藏分类，点哪个就收藏到哪个（带层级图标，和资产面板的树一致）
      children: collectFolders.value.map((folder) => ({
        key: `collect:${folder.path}`,
        label: folder.name,
        depth: folder.depth,
        branch: folder.branch,
      })),
    },
  ];
});

// 右键节点时把当前画布的分类树拉下来，给「收藏资产」的二级菜单用
const collectFolders = ref([]);

async function loadCollectFolders() {
  let canvasId = "";
  try {
    canvasId = localStorage.getItem("infinite-canvas:last") || "";
  } catch {
    canvasId = "";
  }
  if (!canvasId) {
    collectFolders.value = [];
    return;
  }
  try {
    const data = await fetchPropertyTree(`?canvas=${encodeURIComponent(canvasId)}`);
    const flat = [];
    const walk = (list, depth) =>
      (list || []).forEach((node) => {
        flat.push({
          path: node.path,
          name: node.name,
          depth,
          // 有下级的分类显示展开箭头，叶子显示圆点，和资产面板的树一致
          branch: (node.children || []).length > 0,
        });
        walk(node.children, depth + 1);
      });
    walk(data.tree, 0);
    collectFolders.value = flat;
  } catch {
    collectFolders.value = [];
  }
}

// 把节点里的素材收藏到指定分类
async function collectNodeAssets(nodeId, targetPath) {
  const node = nodes.value.find((item) => item.id === nodeId);
  const sources = (node?.data?.media || [])
    .filter((item) => item.ref?.filename)
    .map((item) => ({
      type: item.ref.type || "output",
      subfolder: item.ref.subfolder || "",
      filename: item.ref.filename,
    }));
  if (!sources.length) return;
  let detail = { path: targetPath };
  try {
    const data = (await propertyAction("add", { canvas: canvasIdOf(), path: targetPath, sources })) || {};
    if (data.error) detail = { error: data.error || "收藏失败" };
    else if (data.skipped) detail = { path: targetPath, error: `${data.skipped} 个素材被跳过` };
  } catch (error) {
    detail = { error: error?.message || "收藏失败" };
  }
  window.dispatchEvent(new CustomEvent("infinite-canvas:assets-changed", { detail }));
}

function canvasIdOf() {
  try {
    return localStorage.getItem("infinite-canvas:last") || "";
  } catch {
    return "";
  }
}

// macOS 上 Ctrl + 左键会被系统当成右键，会弹出右键菜单。
// 只要这个修饰键被某个「以左键按下开始」的画布手势占用了，就得把菜单压掉，
// 否则用户按住它一拖，先弹出来的是菜单，手势根本没机会开始。
// 反过来，没被任何手势占用的修饰键（比如把切线改走之后的 Ctrl）要把右键还给系统。
const CANVAS_DRAG_GESTURES = [
  "canvas.selectBox",
  "canvas.cutWire",
  "canvas.mediaGhost",
  "canvas.duplicateDrag",
];

function canvasDragHeld(event) {
  return CANVAS_DRAG_GESTURES.some((id) => gestureHeld(id, event));
}

function onContextMenu(event) {
  if (canvasDragHeld(event)) {
    event.preventDefault();
    // 还要掐断冒泡：Vue Flow 在 window 上监听 contextmenu 并清空"按住的键"，
    // 不拦住的话，按住 Ctrl 拖框选会在 mousedown 那一刻被它把状态清掉
    event.stopPropagation();
    return;
  }
  const target = event.target;
  if (!(target instanceof Element)) return;
  // 编辑器、输入框、面板、连线上的右键保留原生行为
  if (
    target.closest(
      ".node-panel, .agent-panel, .float-window, .float-mask, .library-dock, .canvas-tabbar, .canvas-menu, .vue-flow__handle, .vue-flow__edge, input, textarea, select, [contenteditable='true']"
    )
  ) {
    return;
  }
  // 普通节点用节点菜单；预处理 / 文本节点保持原生右键
  const nodeEl = target.closest(".workflow-node");
  const wrapper = nodeEl?.closest(".vue-flow__node");
  if (!wrapper && target.closest(".vue-flow__node")) return;
  event.preventDefault();
  // 菜单不能超出窗口，靠近边缘时往回收
  const nodeId = wrapper?.dataset.id || "";
  // 节点菜单要展示「收藏资产」的分类二级菜单，先刷新一次分类树
  if (nodeId) loadCollectFolders();
  const menuHeight = nodeId ? CONTEXT_MENU_NODE_HEIGHT : CONTEXT_MENU_HEIGHT;
  contextMenu.value = {
    open: true,
    nodeId,
    x: Math.max(8, Math.min(event.clientX, window.innerWidth - CONTEXT_MENU_WIDTH)),
    y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight)),
    point: canvasPoint(event.clientX, event.clientY),
  };
}

function closeContextMenu() {
  if (!contextMenu.value.open) return;
  contextMenu.value = { ...contextMenu.value, open: false };
}

function onContextPick(key) {
  const point = contextMenu.value.point;
  const nodeId = contextMenu.value.nodeId;
  closeContextMenu();
  if (nodeId) {
    if (key === "rename") renameRequest.value = nodeId;
    else if (key === "copyNode") duplicateNodeCopy(nodeId);
    else if (key === "deleteNode") deleteNode(nodeId);
    else if (key === "download") downloadNodeAssets(nodeId);
    else if (key.startsWith("collect:")) collectNodeAssets(nodeId, key.slice(8));
    return;
  }
  if (key === "preprocess") {
    spawnPreprocessNode(point);
    return;
  }
  if (key === "timeline") {
    spawnTimelineNode(point);
    return;
  }
  if (key === "prompt") {
    spawnPromptNode(point);
  }
}

// 右键菜单里的下载：单个资产直接下载，多个交给后端打包成 zip
async function downloadNodeAssets(nodeId) {
  const node = nodes.value.find((item) => item.id === nodeId);
  const media = (node?.data?.media || []).filter((item) => item.ref?.filename);
  if (!media.length) return;
  const name = node?.data?.title || "assets";
  try {
    if (media.length === 1) {
      const item = media[0];
      const response = await fetch(item.url);
      if (!response.ok) throw new Error("下载失败");
      saveBlob(await response.blob(), item.name || item.ref.filename);
      return;
    }
    const refs = media.map((item) => ({
      filename: item.ref.filename,
      subfolder: item.ref.subfolder || "",
      type: item.ref.type || "output",
    }));
    const response = await packageAssets(refs, name);
    if (!response.ok) throw new Error("打包失败");
    saveBlob(await response.blob(), `${name}.zip`);
  } catch (error) {
    console.warn("[Infinite-Canvas] 下载资产失败", error);
  }
}

// Vue Flow 的画布平移走的是 d3-zoom 的 mousedown，pointerdown 拦不住它
function onCutMouseDown(event) {
  if (event.button !== 0 || !gestureHeld("canvas.cutWire", event)) return;
  if (isCutBlocked(event.target)) return;
  event.preventDefault();
  event.stopPropagation();
}

onMounted(() => {
  wrapEl.value?.addEventListener("pointerdown", onCutPointerDown, true);
  wrapEl.value?.addEventListener("mousedown", onCutMouseDown, true);
});

onBeforeUnmount(() => {
  wrapEl.value?.removeEventListener("pointerdown", onCutPointerDown, true);
  wrapEl.value?.removeEventListener("mousedown", onCutMouseDown, true);
  resetCut();
});

// 节点组件需要往画布上派生节点 / 追加素材，通过 provide 复用同一份图数据
provide("canvasGraph", {
  nodes,
  edges,
  edgeMode,
  appendMedia,
  appendItems,
  mediaDropTarget,
  mediaDragZone,
  mediaDrag,
  mediaDragOverAgent,
  appendFilesToShot,
  spawnChildNode,
  spawnTimelineNode,
  duplicateNode,
  itemsFromRefs,
  uploadAsset,
  retryUpload,
  waitForUploads,
  markUploading,
  clearUploading,
  markWaiting,
  clearWaiting,
  nodeBusy,
  replaceMediaItem,
  spawnDetachedNode,
  connectedSources,
  connectedTargets,
  boxSelectedIds,
  visibleNodeIds,
  viewport,
  // 画布视口 DOM：agent 整理画布时要量「面板右侧还剩多宽」
  viewportEl,
  visibleRect,
  runStates,
  preprocessStates,
  edgeFlow,
  toggleEdgeFlow,
  runPreprocess,
  cancelPreprocess,
  createShot,
  canvasPoint,
  addNode,
  // 文本产物「加到画布」要建纯文本节点，不是工作流节点
  spawnPromptNode,
  slotInView,
  reportCanvasSnapshot,
  runShotNode,
  // canvas_ops 连环 run 时要先同步占位再提交：光按拓扑序调用不够，
  // preflightRun 里的 await 会让出事件循环，上游字段请求慢一点，
  // 下游就先占位提交了（「有时候出现、有时候正常」的根因）
  markScheduling,
  clearScheduling,
  ensureWorkflows,
  addEdge,
  inheritMedia,
  deleteNode,
  setNodePrompt,
  writeParams,
  canvasIdOf,
  setNodeMedia,
  submitExecution,
  trackPrompt,
  abortPrompt,
  captureUndo,
  undo,
  renameNode,
  findNode,
  findNodeByTitle,
  renameRequest,
});

// 画布管理：列表 / 切换 / 自动保存
const canvasStore = useCanvas({
  nodes,
  edges,
  viewport,
  layoutRevision,
  exportCanvas,
  loadCanvas,
  resetCanvas,
  setRunScope,
  restoreRunStates,
});
provide("canvasStore", canvasStore);
onMounted(() => canvasStore.bootstrap());

// 从系统里拖动文件进画布
const dragging = ref(false);
// 节点内部会拦下部分 drop（如分镜素材区），事件不再冒泡到画布，
// 在捕获阶段兜底复位拖拽提示，避免整块虚框一直挂着
function resetDragging() {
  dragging.value = false;
}
window.addEventListener("drop", resetDragging, true);
window.addEventListener("dragend", resetDragging, true);
// 从节点媒体条里拖出来的素材用这个私有类型，避免和系统文件混淆
const ASSET_DRAG_TYPE = "application/x-infinite-canvas-asset";

function hasFiles(event) {
  return !!event.dataTransfer && Array.from(event.dataTransfer.types || []).includes("Files");
}

function hasAsset(event) {
  if (!event.dataTransfer) return false;
  const types = Array.from(event.dataTransfer.types || []);
  return types.includes(ASSET_DRAG_TYPE) || types.includes(FILE_ASSET_DRAG_TYPE);
}

function hasPrompt(event) {
  if (!event.dataTransfer) return false;
  return Array.from(event.dataTransfer.types || []).includes(PROMPT_DRAG_TYPE);
}

function onDragOver(event) {
  // 落在 agent 对话面板上时走面板自己的附件通道，不触发画布拖放
  if (event.target instanceof Element && event.target.closest(".agent-panel")) {
    dragging.value = false;
    return;
  }
  if (hasPrompt(event)) {
    event.dataTransfer.dropEffect = "copy";
    return;
  }
  if (hasAsset(event)) {
    event.dataTransfer.dropEffect = "copy";
    return;
  }
  if (!hasFiles(event)) return;
  event.dataTransfer.dropEffect = "copy";
  dragging.value = true;
}

function onDragLeave(event) {
  // 在子元素之间移动时不算离开
  if (event.relatedTarget && event.currentTarget.contains(event.relatedTarget)) return;
  dragging.value = false;
}

async function onDrop(event) {
  dragging.value = false;

  // 落在右上角面板上不算画布操作
  if (event.target instanceof Element && event.target.closest(".library-dock")) return;
  // 落在 agent 对话面板上：由面板处理附件，画布不建节点
  if (event.target instanceof Element && event.target.closest(".agent-panel")) return;

  // 从提示词面板拖出来的提示词：落在节点上替换它的提示词，落在空白处新建文本节点
  const promptRaw = event.dataTransfer?.getData(PROMPT_DRAG_TYPE);
  if (promptRaw) {
    let prompt = null;
    try {
      prompt = JSON.parse(promptRaw);
    } catch {
      return;
    }
    const text = (prompt?.text || "").trim();
    if (!text) return;
    const promptTargetEl =
      event.target instanceof Element ? event.target.closest(".vue-flow__node") : null;
    const promptTargetId = promptTargetEl?.dataset.id;
    if (promptTargetId) {
      // 节点在线时由它自己写（含没有文本字段时落到草稿）；未登记时退回字段缓存
      if (!replacePromptText(promptTargetId, text)) {
        captureUndo(true);
        await setNodePrompt(promptTargetId, text);
      }
      return;
    }
    // 文本节点用提示词标题命名
    spawnPromptNodeAt(text, event.clientX, event.clientY, prompt?.name || "");
    return;
  }

  // 从节点媒体条拖出来的素材：落在画布空白处新建一个节点；
  // 落在节点/面板上不处理（面板内部那一下是排序）
  const asset = event.dataTransfer?.getData(ASSET_DRAG_TYPE);
  if (asset) {
    if (event.target instanceof Element && event.target.closest(".vue-flow__node")) return;
    try {
      const { nodeId, index } = JSON.parse(asset);
      spawnMediaNodeAt(nodeId, index, event.clientX, event.clientY);
    } catch {
      // 数据不合法就忽略这次拖放
    }
    return;
  }

  // 从资产库拖出来的文件：支持一次带多张（Ctrl/⌘ 多选），拖到节点上追加素材，落在空白处新建节点
  const libraryAsset = event.dataTransfer?.getData(FILE_ASSET_DRAG_TYPE);
  if (libraryAsset) {
    let refs = [];
    try {
      const parsed = JSON.parse(libraryAsset);
      refs = (Array.isArray(parsed) ? parsed : [parsed]).filter((ref) => ref && ref.filename);
    } catch {
      return;
    }
    // 收藏目录里的素材不在 input/output 下，/view 取不到，先复制一份进 input
    if (refs.some((ref) => ref.type === "property")) {
      refs = await propertyToInput(refs);
      if (!refs.length) return;
    }
    const items = itemsFromRefs(refs);
    if (!items.length) return;

    const targetEl = event.target instanceof Element ? event.target.closest(".vue-flow__node") : null;
    const targetId = targetEl?.dataset.id;
    // 落在节点上就交给节点自己处理：同名素材会被去重跳过，
    // 但这次拖放已经被节点消费，不能再额外新建一个节点
    if (targetId) {
      appendItems(targetId, items);
      return;
    }
    spawnItemsNodeAt(items, event.clientX, event.clientY);
    return;
  }

  const files = Array.from(event.dataTransfer?.files || []);
  if (!files.length) return;

  // 拖到已有节点上：素材追加到该节点，不再新建
  const nodeEl = event.target instanceof Element ? event.target.closest(".vue-flow__node") : null;
  const nodeId = nodeEl?.dataset.id;
  if (nodeId && (await appendMedia(nodeId, files))) return;

  // 一次拖入的多个文件会放进同一个新节点
  await importMedia(event.clientX, event.clientY, files);
}
</script>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.flow-wrap {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
}

.flow-wrap .vue-flow {
  width: 100%;
  height: 100%;
}

/* 画布本身不参与文本选中：Shift 是「框选节点」的手势键，
   按住它在画布上拖动时，浏览器会顺手把经过的文字刷蓝（连工具栏的文字一起），
   留下的那段选区还会让「画布外有选区」的判定成立，Delete / Backspace 直接失效 */
.flow-wrap .vue-flow,
.flow-wrap :deep(.vue-flow *) {
  user-select: none;
}

/* 需要选字的地方还回来：提示词框、参数输入、显式标记 .selectable 的文本 */
.flow-wrap :deep(.vue-flow input),
.flow-wrap :deep(.vue-flow textarea),
.flow-wrap :deep(.vue-flow select),
.flow-wrap :deep(.vue-flow [contenteditable]:not([contenteditable="false"])),
.flow-wrap :deep(.vue-flow .selectable) {
  user-select: text;
}

/* Vue Flow 节点容器自带样式，这里只做最小覆盖 */
.flow-wrap :deep(.vue-flow__node) {
  padding: 0;
  border: 0;
  background: transparent;
  font-size: 13px;
}

.flow-wrap :deep(.vue-flow__node.selected) {
  box-shadow: none;
}

/* 缩小到 45% 以下：关掉节点和素材卡片的阴影与层提升，减少合成开销 */
.flow-wrap.is-far :deep(.workflow-node),
.flow-wrap.is-far :deep(.pp-node),
.flow-wrap.is-far :deep(.media-stack-card) {
  box-shadow: none;
}

.flow-wrap.is-far :deep(.media-stack-card) {
  will-change: auto;
}

/* 拖入文件时的落点提示框 */
.flow-wrap.is-drop-file::after {
  content: "";
  position: absolute;
  inset: 10px;
  border: 2px dashed color-mix(in srgb, var(--c-text) 55%, transparent);
  border-radius: 18px;
  background: color-mix(in srgb, var(--c-text) 4%, transparent);
  pointer-events: none;
  z-index: 6;
}

/* 连线虚线 */
.flow-wrap :deep(.vue-flow__edge-path) {
  stroke: var(--c-edge);
  stroke-dasharray: 6 5;
}

/* 拉线预览：默认虚线；吸到节点端口时变主题色实线，明确"会连到这里" */
.flow-wrap :deep(.vue-flow__connection-path) {
  fill: none;
  stroke: var(--c-edge);
  stroke-width: 1.5;
  stroke-dasharray: 6 5;
}

.flow-wrap :deep(.vue-flow__connection-path.is-snapped) {
  stroke: var(--c-accent);
  stroke-width: 2;
  stroke-dasharray: none;
}

/* 与选中节点相连的线：只留一层很淡的底色，视觉重点交给流光 */
.flow-wrap :deep(.vue-flow__edge-path.is-highlight) {
  stroke: color-mix(in srgb, var(--c-accent) 55%, var(--c-edge));
  stroke-width: 2;
  stroke-dasharray: none;
}

/* 划线切断连线：覆盖层只负责绘制，不拦截任何鼠标事件 */
.cut-layer {
  position: absolute;
  inset: 0;
  z-index: 8;
  pointer-events: none;
}

.cut-line {
  fill: none;
  stroke: #ff3b3b;
  stroke-width: 2.5;
  stroke-linecap: round;
  stroke-linejoin: round;
  filter: drop-shadow(0 0 5px rgba(255, 59, 59, 0.55));
}

/* 拖拽过程中高亮即将被切断的连线 */
.flow-wrap :deep(.vue-flow__edge.is-cutting .vue-flow__edge-path) {
  stroke: #ff3b3b;
  stroke-width: 3;
  stroke-dasharray: none;
}

/* 拖拽吸附参考线：和切断线一样是纯展示覆盖层，不拦截鼠标事件 */
.snap-guides {
  position: absolute;
  inset: 0;
  z-index: 9;
  pointer-events: none;
}

.snap-guide {
  position: absolute;
}

.snap-guide--h {
  height: 0;
  border-top: 1px dashed var(--c-accent);
}

.snap-guide--v {
  width: 0;
  border-left: 1px dashed var(--c-accent);
}
</style>
