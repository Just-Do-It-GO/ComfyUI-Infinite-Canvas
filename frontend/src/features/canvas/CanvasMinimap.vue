<template>
  <!-- 画布缩略图：右下角一个小画布，只画节点轮廓 + 当前视口框。
       点一下把视窗跳过去。
       用 <canvas> 而不是 SVG / DOM：画布可能有上千个节点，
       SVG 要维护上千个 rect 元素，每次视口变化都改一遍属性会卡；
       canvas 一次 fillRect 循环在百来像素的面板上不到 1ms。 -->
  <div
    ref="host"
    class="minimap"
    :style="{ height: H + 'px' }"
    :class="{ 'is-dragging': dragging }"
    :title="`画布缩略图（${nodeCount} 个节点）· 点击跳转`"
    @mousedown.prevent="onDown"
  >
    <canvas ref="cv" class="minimap-cv" />
  </div>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useVueFlow } from "@vue-flow/core";

const flow = useVueFlow("canvas");
// 运行中状态（{ [nodeId]: { status } }）
const graph = inject("canvasGraph", null);
const runStates = graph?.runStates || {};

// 面板宽度固定，高度跟着窗口比例走（视口框才能贴边）
const W = 200;
const H = computed(() => Math.round(W * (window.innerHeight || 900) / (window.innerWidth || 1440)));
// 内容四周留白（圆角容器需要，否则会切到内容）
const PAD = 6;

const host = ref(null);
const cv = ref(null);
const dragging = ref(false);

const nodeCount = computed(() => (flow.nodes.value || []).length);

// 所有节点的包围盒（画布坐标）
const bounds = computed(() => {
  const list = flow.nodes.value || [];
  if (!list.length) return null;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const n of list) {
    const x = Number(n.position?.x) || 0;
    const y = Number(n.position?.y) || 0;
    // 节点宽高：优先 data 上写死的（节点布局用的就是它）
    const w = Number(n.data?.w) || 454;
    const h = Number(n.data?.h) || 226;
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x + w > maxX) maxX = x + w;
    if (y + h > maxY) maxY = y + h;
  }
  return { minX, minY, maxX, maxY, w: maxX - minX, h: maxY - minY };
});

// 缩略图的世界范围：节点包围盒 ∪ 当前视口
function worldBox() {
  const nodes = flow.nodes.value || [];
  if (!nodes.length) return null;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const n of nodes) {
    const x = Number(n.position?.x) || 0;
    const y = Number(n.position?.y) || 0;
    const w = Number(n.data?.w) || 454;
    const h = Number(n.data?.h) || 226;
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x + w > maxX) maxX = x + w;
    if (y + h > maxY) maxY = y + h;
  }
  // 把视口也并进来
  const vp = flow.viewport?.value || { x: 0, y: 0, zoom: 1 };
  const zoom = Math.max(0.02, Number(vp.zoom) || 1);
  const vw = (window.innerWidth || 1440) / zoom;
  const vh = (window.innerHeight || 900) / zoom;
  const vLeft = (-Number(vp.x) || 0) / zoom;
  const vTop = (-Number(vp.y) || 0) / zoom;
  if (vLeft < minX) minX = vLeft;
  if (vTop < minY) minY = vTop;
  if (vLeft + vw > maxX) maxX = vLeft + vw;
  if (vTop + vh > maxY) maxY = vTop + vh;

  // 四周留点边
  const padX = (maxX - minX) * 0.06 + 60;
  const padY = (maxY - minY) * 0.06 + 60;
  return {
    minX: minX - padX, minY: minY - padY,
    maxX: maxX + padX, maxY: maxY + padY,
    w: maxX - minX + padX * 2, h: maxY - minY + padY * 2,
  };
}

// 画布坐标 -> 面板坐标
function mapper(box) {
  if (!box || box.w <= 0 || box.h <= 0) return null;
  const availW = W - PAD * 2;
  const availH = H.value - PAD * 2;
  const scale = Math.min(availW / box.w, availH / box.h);
  const shiftX = PAD + (availW - box.w * scale) / 2;
  const shiftY = PAD + (availH - box.h * scale) / 2;
  return {
    scale,
    toPanel: (x, y) => ({ x: (x - box.minX) * scale + shiftX, y: (y - box.minY) * scale + shiftY }),
    toFlow: (px, py) => ({ x: (px - shiftX) / scale + box.minX, y: (py - shiftY) / scale + box.minY }),
  };
}

// CSS 变量缓存（getComputedStyle 每帧调用太贵），主题变了再重读
let colorCache = { muted: "", accent: "", running: "" };
function ensureColors() {
  if (colorCache.muted && colorCache.accent && colorCache.running) return colorCache;
  const cs = getComputedStyle(host.value || document.documentElement);
  colorCache = {
    muted: cs.getPropertyValue("--c-muted").trim() || "rgba(139,139,153,0.7)",
    accent: cs.getPropertyValue("--c-accent").trim() || "rgba(76,139,245,0.9)",
    // 运行中的节点颜色
    running: cs.getPropertyValue("--c-success").trim() || "rgba(74,222,128,0.95)",
  };
  return colorCache;
}

// 在跑 / 排队的节点：scheduling / uploading / queued / running
const RUNNING_STATUSES = new Set(["scheduling", "uploading", "queued", "running"]);
function isNodeRunning(nodeId) {
  const st = runStates?.[nodeId]?.status;
  return !!st && RUNNING_STATUSES.has(st);
}

function draw() {
  const canvas = cv.value;
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  // 按 DPR 缩放
  const hh = H.value;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  if (canvas.width !== W * dpr) canvas.width = W * dpr;
  if (canvas.height !== hh * dpr) canvas.height = hh * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, hh);

  const box = worldBox();
  const map = mapper(box);
  if (!map) return;

  // 节点只画轮廓
  const colors = ensureColors();
  ctx.strokeStyle = colors.muted;
  ctx.lineWidth = 1;
  ctx.beginPath();
  // 在跑的节点用亮色再描一遍
  const runningRects = [];
  for (const n of flow.nodes.value || []) {
    const x = Number(n.position?.x) || 0;
    const y = Number(n.position?.y) || 0;
    const w = Number(n.data?.w) || 454;
    const h = Number(n.data?.h) || 226;
    const p = map.toPanel(x, y);
    const rw = w * map.scale;
    const rh = h * map.scale;
    // 圆角半径按尺寸缩，小矩形不会变成胶囊
    const r = Math.min(3, rw / 6, rh / 6);
    if (ctx.roundRect) ctx.roundRect(p.x, p.y, rw, rh, r);
    else ctx.rect(p.x, p.y, rw, rh);
    if (isNodeRunning(n.id)) runningRects.push({ x: p.x, y: p.y, w: rw, h: rh, r });
  }
  ctx.stroke();

  // 运行中的节点
  if (runningRects.length) {
    ctx.strokeStyle = colors.running;
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    for (const rc of runningRects) {
      if (ctx.roundRect) ctx.roundRect(rc.x, rc.y, rc.w, rc.h, rc.r);
      else ctx.rect(rc.x, rc.y, rc.w, rc.h);
    }
    ctx.stroke();
  }

  // 视口框
  const vp = flow.viewport?.value || { x: 0, y: 0, zoom: 1 };
  const zoom = Math.max(0.02, Number(vp.zoom) || 1);
  const vw = (window.innerWidth || 1440) / zoom;
  const vh = (window.innerHeight || 900) / zoom;
  // 画布坐标 = (屏幕坐标 - 平移) / zoom
  const left = (-Number(vp.x) || 0) / zoom;
  const top = (-Number(vp.y) || 0) / zoom;
  const tl = map.toPanel(left, top);
  // 视口框：世界范围已包含视口，直接按真实位置画
  ctx.strokeStyle = ensureColors().accent;
  ctx.lineWidth = 1.5;
  const rr = 3;
  ctx.beginPath();
  const sx = vw * map.scale;
  const sy = vh * map.scale;
  if (ctx.roundRect) ctx.roundRect(tl.x, tl.y, sx, sy, rr);
  else ctx.rect(tl.x, tl.y, sx, sy);
  ctx.stroke();
}

// 视口/节点变化的合并重绘
let rafId = 0;
function scheduleDraw() {
  if (rafId) return;
  rafId = requestAnimationFrame(() => {
    rafId = 0;
    draw();
  });
}

watch(bounds, scheduleDraw);
watch(
  () => (flow.nodes.value || []).length,
  scheduleDraw
);

// 视口变化靠轮询：flow.viewport 读出的值变化时才重画
let lastSig = "";
function tick() {
  const vp = flow.viewport?.value || { x: 0, y: 0, zoom: 1 };
  // 签名带上「在跑的节点集合」：任务开始/结束时没有视口变化，也得重画
  const runningSig = Object.keys(runStates || {})
    .filter((id) => isNodeRunning(id))
    .sort()
    .join(",");
  const sig = `${Math.round(vp.x)}|${Math.round(vp.y)}|${Number(vp.zoom).toFixed(4)}|${runningSig}`;
  if (sig !== lastSig) {
    lastSig = sig;
    draw();
  }
  rafLoop = requestAnimationFrame(tick);
}
let rafLoop = 0;

// 点击 / 拖动缩略图 → 把视窗跳过去（以点击处为中心）
function onDown(event) {
  const box = worldBox();
  const map = mapper(box);
  if (!map || !host.value) return;
  dragging.value = true;
  const rect = host.value.getBoundingClientRect();
  const moveTo = (ev) => {
    const px = Math.min(W, Math.max(0, ev.clientX - rect.left));
    const py = Math.min(H.value, Math.max(0, ev.clientY - rect.top));
    const pt = map.toFlow(px, py);
    // 以这个点为中心：视窗中心放到 (pt.x, pt.y)
    const vp = flow.viewport?.value || { zoom: 1 };
    const zoom = vp.zoom || 1;
    const sx = (window.innerWidth || 1440) / zoom;
    const sy = (window.innerHeight || 900) / zoom;
    flow.setViewport({
      x: -(pt.x - sx / 2) * zoom,
      y: -(pt.y - sy / 2) * zoom,
      zoom,
    });
  };
  moveTo(event);
  const onMove = (ev) => moveTo(ev);
  const onUp = () => {
    dragging.value = false;
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
  };
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
}

let resizeObserver = null;
let themeObserver = null;
onMounted(() => {
  draw();
  rafLoop = requestAnimationFrame(tick);
  // 切主题（html[data-theme] 变了）就重读颜色 —— 不然缩略图还停在旧配色
  themeObserver = new MutationObserver(() => {
    colorCache = { muted: "", accent: "" };
    scheduleDraw();
  });
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  resizeObserver = new ResizeObserver(scheduleDraw);
  if (host.value) resizeObserver.observe(host.value);
  window.addEventListener("resize", scheduleDraw);
});
onBeforeUnmount(() => {
  resizeObserver?.disconnect();
  themeObserver?.disconnect();
  window.removeEventListener("resize", scheduleDraw);
  if (rafId) cancelAnimationFrame(rafId);
  if (rafLoop) cancelAnimationFrame(rafLoop);
});
</script>

<style scoped>
/* 右下角浮层：和底部工具条同一套表面 + 模糊，视觉上是「画布上的东西」 */
.minimap {
  position: absolute;
  right: 16px;
  bottom: 16px;
  z-index: 6;
  width: 200px;
  /* 圆角容器要有内边距，否则视口框贴着圆角会被切掉 */
  padding: 6px;
  box-sizing: border-box;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: color-mix(in srgb, var(--c-surface) 92%, transparent);
  box-shadow: 0 10px 28px var(--c-shadow);
  backdrop-filter: blur(10px);
  cursor: pointer;
  user-select: none;
  overflow: hidden;
}

.minimap.is-dragging {
  cursor: grabbing;
}

.minimap-cv {
  display: block;
  width: 100%;
  height: 100%;
  /* 画布本身也给个圆角，和容器一起收边 */
  border-radius: 6px;
}
</style>
