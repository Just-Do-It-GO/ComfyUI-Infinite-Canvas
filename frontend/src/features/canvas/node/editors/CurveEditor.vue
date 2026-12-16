<template>
  <!-- 面板必须挂到 body 根下：调用方（编辑弹窗 .asset-panel）在玻璃主题下
       带 backdrop-filter，会成为 fixed 后代的包含块，面板留在弹窗 DOM 里
       算出的视口坐标会整体飞偏、跑出屏幕；传送到 body 后 fixed 才相对视口 -->
  <Teleport to="body">
  <div ref="rootEl" class="curve-panel" :style="dockStyle" @wheel.stop @pointerdown.stop @dblclick.stop>
    <!-- 标题栏当拖拽把手：按住可以把面板拖去不挡图的地方，双击回默认位 -->
    <div class="curve-head" title="按住拖拽移动面板 · 双击回到默认位置" @pointerdown="onHeadPointerDown" @dblclick="resetDock">
      <span class="curve-head-left">
        <!-- 拖拽把手图标：明确告诉用户标题栏可以按住拖走 -->
        <span class="curve-grip" aria-hidden="true">
          <svg viewBox="0 0 10 14" width="10" height="14">
            <circle cx="3" cy="2.5" r="1.4" />
            <circle cx="7" cy="2.5" r="1.4" />
            <circle cx="3" cy="7" r="1.4" />
            <circle cx="7" cy="7" r="1.4" />
            <circle cx="3" cy="11.5" r="1.4" />
            <circle cx="7" cy="11.5" r="1.4" />
          </svg>
        </span>
        <span class="curve-title">曲线调色</span>
      </span>
      <div class="curve-actions">
        <button type="button" class="curve-icon-btn" title="撤销（Ctrl/Cmd+Z）" :disabled="!canUndo" @click="emit('undo')">
          <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
            <path d="M9 14L4 9l5-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
            <path d="M4 9h10a6 6 0 016 6v1" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
          </svg>
        </button>
        <button type="button" class="curve-icon-btn" title="重做（Ctrl/Cmd+Shift+Z）" :disabled="!canRedo" @click="emit('redo')">
          <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
            <path d="M15 14l5-5-5-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
            <path d="M20 9H10a6 6 0 00-6 6v1" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
          </svg>
        </button>
        <button type="button" class="curve-icon-btn" :class="{ 'is-active': pick }" title="吸管：在预览图上点一下，把该处亮度/通道值加成曲线点" @click="emit('update:pick', !pick)">
          <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
            <path d="M17 3a2.8 2.8 0 014 4l-2.5 2.5-4-4L17 3z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
            <path d="M14.5 5.5L4 16v4h4L18.5 9.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
          </svg>
        </button>
        <button type="button" class="curve-btn" title="恢复直线和默认滑杆（不调色）" @click="applyLine">重置</button>
        <button type="button" class="curve-btn curve-close" title="关闭调色" @click="emit('close')">
          <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
            <path
              d="M6 6l12 12M18 6L6 18"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
            />
          </svg>
        </button>
      </div>
    </div>

    <!-- 通道页签 + 按住看原图 -->
    <div class="curve-row">
      <div class="curve-tabs">
        <button
          v-for="c in CHANNELS"
          :key="c.key"
          type="button"
          class="curve-tab"
          :class="{ 'is-active': channel === c.key }"
          :style="channel === c.key ? { color: c.color, borderColor: c.color } : null"
          :title="c.key === 'rgb' ? '复合 RGB 曲线' : `单通道 ${c.label} 曲线`"
          @click="emit('update:channel', c.key)"
        >
          <span class="curve-tab-dot" :style="{ background: c.color }" />
          {{ c.label }}
        </button>
      </div>
      <button
        type="button"
        class="curve-icon-btn"
        :class="{ 'is-active': compareHold }"
        title="按住看原图（或按住 \ 键）"
        @pointerdown="setCompareHold(true)"
        @pointerup="setCompareHold(false)"
        @pointerleave="setCompareHold(false)"
        @pointercancel="setCompareHold(false)"
      >
        <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
          <path d="M2 12s3.8-7 10-7 10 7 10 7-3.8 7-10 7-10-7-10-7z" fill="none" stroke="currentColor" stroke-width="1.8" />
          <circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="1.8" />
        </svg>
      </button>
    </div>

    <!-- 曲线预设：常用形状一键上，和 PS 曲线对话框的预设排一个意思 -->
    <div class="curve-presets">
      <button
        v-for="p in CURVE_PRESETS"
        :key="p.key"
        type="button"
        class="curve-chip"
        :title="p.adjust ? '应用曲线并微调滑杆' : '应用曲线'"
        @click="applyPreset(p)"
      >
        {{ p.name }}
      </button>
    </div>

    <svg
      ref="svgEl"
      class="curve-svg"
      viewBox="-5 -5 110 110"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="endDrag"
      @pointercancel="endDrag"
      @dblclick="onDblClick"
      @contextmenu.prevent="onContextMenu"
    >
      <!-- 直方图：和 PS 一样垫在网格后面，先看分布再拉曲线 -->
      <path v-if="histogramPath" class="curve-hist" :style="{ fill: histFill }" :d="histogramPath" />
      <!-- 网格：每 25% 一条，和 PS 曲线对话框的观感一致 -->
      <g class="curve-grid">
        <line x1="25" y1="0" x2="25" y2="100" />
        <line x1="50" y1="0" x2="50" y2="100" />
        <line x1="75" y1="0" x2="75" y2="100" />
        <line x1="0" y1="25" x2="100" y2="25" />
        <line x1="0" y1="50" x2="100" y2="50" />
        <line x1="0" y1="75" x2="100" y2="75" />
      </g>
      <!-- 对角参考线：曲线偏离它多少，调色就改了多少 -->
      <line class="curve-base" x1="0" y1="100" x2="100" y2="0" />
      <path class="curve-path" :style="{ stroke: channelColor }" :d="pathD" />
      <circle
        v-for="(p, i) in points"
        :key="i"
        class="curve-point"
        :class="{ 'is-endpoint': i === 0 || i === points.length - 1 }"
        :cx="p.x * 100"
        :cy="(1 - p.y) * 100"
        r="2.8"
        @pointerdown.stop="startDrag(i, $event)"
      />
    </svg>

    <!-- 基础调节：滑杆和曲线共用同一次像素处理；强度控制整体和原图的混合比例 -->
    <div class="curve-sliders">
      <label v-for="s in SLIDERS" :key="s.key" class="curve-slider">
        <span class="curve-slider-name">{{ s.label }}</span>
        <!-- 原生 input 只留交互；轨道和圆点自绘，尺寸压小，和项目其他滑杆同一套手法 -->
        <span class="curve-slider-track" :style="{ '--slider-ratio': sliderRatio(s) }">
          <input
            type="range"
            :min="s.min"
            :max="s.max"
            step="1"
            :value="adjust[s.key]"
            @input="onSlider(s.key, $event)"
          />
          <span class="curve-slider-knob" />
        </span>
        <span class="curve-slider-val">{{ adjust[s.key] }}</span>
      </label>
    </div>

    <div class="curve-tip">{{ pick && pickReadout ? pickReadout : "线上拖拽加点 · 双击/右键删点 · 方向键微调" }}</div>
  </div>
  </Teleport>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import {
  LINE_POINTS,
  DEFAULT_ADJUST,
  CHANNEL_KEYS,
  CURVE_PRESETS,
  clonePoints,
  curvePathD,
  sampleCurve,
} from "../../../../shared/utils/curve.js";

const props = defineProps({
  // 四通道曲线 { rgb, r, g, b }，父组件持有，改动通过 update:curves 整体提交
  curves: { type: Object, required: true },
  // 当前编辑的通道：rgb 复合 / r / g / b
  channel: { type: String, default: "rgb" },
  // 亮度直方图（{ luma, r, g, b } 各 256 档），画在网格后面当参考；没有就不画
  histogram: { type: Object, default: null },
  // 滑杆参数（亮度/对比度/…/强度），改动通过 update:adjust 整体提交
  adjust: { type: Object, required: true },
  // 吸管模式：父组件拦截预览图点击取样后调 update:curves 加点
  pick: { type: Boolean, default: false },
  // 吸管最近一次取样读数，显示在提示行
  pickReadout: { type: String, default: "" },
  // 按住看原图：面板按下时父组件让预览回到原图
  compareHold: { type: Boolean, default: false },
  canUndo: { type: Boolean, default: false },
  canRedo: { type: Boolean, default: false },
  // 停靠锚点元素（编辑弹窗 .asset-panel）。面板被 Teleport 到 body 后
  // closest() 找不到弹窗，父组件必须用 prop 把锚点传进来
  anchor: { type: Object, default: null },
  // 避让锚点（弹窗右侧工具栏）：右侧放不下时面板贴进弹窗内、避开工具栏
  avoid: { type: Object, default: null },
});

const emit = defineEmits([
  "update:curves",
  "update:channel",
  "update:adjust",
  "update:pick",
  "compare-hold",
  "undo",
  "redo",
  "close",
]);

// 通道页签：颜色和曲线描边/直方图 tint 同一套
const CHANNELS = [
  { key: "rgb", label: "RGB", color: "var(--accent-yellow, #ffd60a)" },
  { key: "r", label: "R", color: "#ff6b6b" },
  { key: "g", label: "G", color: "#69db7c" },
  { key: "b", label: "B", color: "#74c0fc" },
];
const CHANNEL_COLOR = { rgb: "#ffd60a", r: "#ff6b6b", g: "#69db7c", b: "#74c0fc" };
const HIST_FILL = {
  rgb: "rgba(255, 255, 255, 0.13)",
  r: "rgba(255, 107, 107, 0.16)",
  g: "rgba(105, 219, 124, 0.16)",
  b: "rgba(116, 192, 252, 0.16)",
};

// 滑杆定义：色相范围 ±180°，其余 ±100，强度 0-100
const SLIDERS = [
  { key: "brightness", label: "亮度", min: -100, max: 100 },
  { key: "contrast", label: "对比度", min: -100, max: 100 },
  { key: "saturation", label: "饱和度", min: -100, max: 100 },
  { key: "hue", label: "色相", min: -180, max: 180 },
  { key: "temperature", label: "色温", min: -100, max: 100 },
  { key: "strength", label: "强度", min: 0, max: 100 },
];

function onSlider(key, event) {
  emit("update:adjust", { ...props.adjust, [key]: Number(event.target.value) });
}

// 0-1 的滑杆比例，喂给 CSS 变量定位自绘圆点和轨道分界
function sliderRatio(s) {
  const span = s.max - s.min;
  if (!span) return 0;
  return (Number(props.adjust[s.key]) - s.min) / span;
}

const svgEl = ref(null);
const rootEl = ref(null);
const dragIndex = ref(-1);
// 方向键微调的目标点：最近一次拖动/插入/吸管加点的那个
const activeIndex = ref(-1);

const points = computed(() => props.curves?.[props.channel] || LINE_POINTS);
const pathD = computed(() => curvePathD(points.value));
const channelColor = computed(() => CHANNEL_COLOR[props.channel] || CHANNEL_COLOR.rgb);
const histFill = computed(() => HIST_FILL[props.channel] || HIST_FILL.rgb);

function commit(next) {
  emit("update:curves", { ...props.curves, [props.channel]: clonePoints(next) });
}

// 预设：曲线套到复合 RGB 上（页签同时切回 RGB），附带的滑杆微调叠加在当前值上
function applyPreset(preset) {
  const next = { ...props.curves, rgb: clonePoints(preset.points || LINE_POINTS) };
  emit("update:curves", next);
  emit("update:channel", "rgb");
  activeIndex.value = -1;
  if (preset.adjust) emit("update:adjust", { ...props.adjust, ...preset.adjust });
}

// 重置：四个通道回直线，滑杆回默认，一次清干净
function applyLine() {
  dragIndex.value = -1;
  activeIndex.value = -1;
  const reset = {};
  for (const key of CHANNEL_KEYS) reset[key] = clonePoints(LINE_POINTS);
  emit("update:curves", reset);
  emit("update:adjust", { ...DEFAULT_ADJUST });
}

function setCompareHold(value) {
  emit("compare-hold", value);
}

// ------------------------------------------------------------ 浮窗停靠
// 面板从一开始就是 fixed 浮窗：默认贴编辑弹窗右侧外 10px、底边对齐，
// 拖标题栏后可以跟指针去屏幕任意位置，双击标题栏回默认位（存过位置就回存的位置）。
// 不做 absolute/fixed 中途切换，避免按下抓取的那一瞬间面板跳位。
const DOCK_KEY = "ic-grade-dock";
const dockPos = ref(null);
const userMoved = ref(false);
const dockStyle = computed(() =>
  dockPos.value
    ? {
        position: "fixed",
        left: `${dockPos.value.x}px`,
        top: `${dockPos.value.y}px`,
        // right/bottom 必须重置成 auto，否则和 left/top 同时生效会把
        // 面板拉伸变形；zIndex 压在弹窗（.asset-mask 999）之上
        right: "auto",
        bottom: "auto",
        zIndex: 1001,
      }
    : // 默认位还没算出来：先藏到屏幕外，避免在 body 末尾闪一帧
      {
        position: "fixed",
        left: "-9999px",
        top: "0px",
        right: "auto",
        bottom: "auto",
        visibility: "hidden",
      }
);

function savedDock() {
  try {
    const raw = localStorage.getItem(DOCK_KEY);
    if (!raw) return null;
    const saved = JSON.parse(raw);
    return Number.isFinite(saved?.x) && Number.isFinite(saved?.y) ? saved : null;
  } catch {
    return null;
  }
}

function saveDock() {
  if (!dockPos.value) return;
  try {
    localStorage.setItem(DOCK_KEY, JSON.stringify({ x: Math.round(dockPos.value.x), y: Math.round(dockPos.value.y) }));
  } catch {
    // 存储不可用就算了，不影响功能
  }
}

function clampToViewport(x, y) {
  const w = rootEl.value?.getBoundingClientRect().width || 260;
  const h = rootEl.value?.getBoundingClientRect().height || 420;
  return {
    x: Math.min(Math.max(8, x), Math.max(8, window.innerWidth - w - 8)),
    y: Math.min(Math.max(8, y), Math.max(8, window.innerHeight - h - 8)),
  };
}

// 默认位 = 编辑弹窗（anchor，即 .asset-panel）右侧外 10px、底边与弹窗底边对齐。
// 视口右边放不下（弹窗太宽）时改为贴进弹窗内侧、避开右侧工具栏（avoid），
// 不然会被视口夹回屏幕右缘、正好盖住工具栏按钮；存过拖拽位置就用存的
function defaultDock() {
  if (!rootEl.value) return;
  const saved = savedDock();
  if (saved) {
    dockPos.value = clampToViewport(saved.x, saved.y);
    return;
  }
  const anchor =
    props.anchor ||
    rootEl.value.closest(".asset-panel") ||
    rootEl.value.parentElement;
  if (!anchor || typeof anchor.getBoundingClientRect !== "function") return;
  const a = anchor.getBoundingClientRect();
  const r = rootEl.value.getBoundingClientRect();
  const w = r.width || 260;
  const h = r.height || 420;
  let x;
  const outsideX = a.right + 10;
  if (outsideX + w + 8 <= window.innerWidth) {
    x = outsideX;
  } else {
    const av =
      props.avoid && typeof props.avoid.getBoundingClientRect === "function"
        ? props.avoid.getBoundingClientRect()
        : null;
    const leftBound = av ? av.left - w - 8 : a.right - w - 8;
    x = Math.max(a.left + 8, Math.min(leftBound, window.innerWidth - w - 8));
  }
  dockPos.value = {
    x: Math.max(8, x),
    y: Math.max(8, Math.min(a.bottom - h, window.innerHeight - h - 8)),
  };
}

function resetDock() {
  userMoved.value = false;
  defaultDock();
}

function clampDock() {
  if (!dockPos.value) return;
  dockPos.value = clampToViewport(dockPos.value.x, dockPos.value.y);
}

function onWindowResize() {
  // 没手动拖过就跟锚点/存档走；拖过就只夹回视口
  if (userMoved.value) clampDock();
  else defaultDock();
}

// 锚点尺寸跟踪：弹窗大小/位置一变（没手动拖过时）面板跟着回默认位。
// anchor 是父组件模板 ref，首渲染时为 null、随后才赋上，所以用 watch 接
let dockObserver = null;
watch(
  () => props.anchor,
  (el) => {
    if (dockObserver) {
      dockObserver.disconnect();
      dockObserver = null;
    }
    if (el && typeof ResizeObserver !== "undefined") {
      dockObserver = new ResizeObserver(() => {
        if (!userMoved.value) defaultDock();
      });
      dockObserver.observe(el);
    }
    if (!userMoved.value) defaultDock();
  },
  { immediate: true }
);

onMounted(() => {
  defaultDock();
  // 首帧布局可能还没稳定（字体/图片加载、弹窗居中计算），下一帧再算一次
  requestAnimationFrame(() => {
    if (!userMoved.value) defaultDock();
  });
  window.addEventListener("resize", onWindowResize);
  window.addEventListener("keydown", onKeyDown);
});

let headDrag = null;

function onHeadPointerDown(event) {
  if (event.button !== 0) return;
  // 标题栏上的按钮（重置/关闭等）不参与拖拽
  if (event.target.closest("button")) return;
  // 纯增量拖拽：只记录上一次指针坐标，移动量累加到面板当前位置。
  // 不用"抓取点减偏移"的绝对锚定——一旦 rect 与 clientX/Y 坐标空间有
  // 常量差（某些缩放/变换环境），绝对锚定会在第一次移动时把误差一次性
  // 灌进面板（跳位），增量法里常量差在相减时自动抵消。
  headDrag = { lx: event.clientX, ly: event.clientY };
  userMoved.value = true;
  // 捕获指针：move/up 一定回到标题栏（冒泡到 window），
  // 拖出窗口边缘或被别的元素抢走也不会丢手势
  try {
    event.currentTarget.setPointerCapture(event.pointerId);
  } catch {
    // 捕获失败也不影响：move/up 监听在 window 上
  }
  window.addEventListener("pointermove", onHeadMove);
  window.addEventListener("pointerup", onHeadUp);
  window.addEventListener("pointercancel", onHeadUp);
}

function onHeadMove(event) {
  if (!headDrag || !rootEl.value) return;
  const dx = event.clientX - headDrag.lx;
  const dy = event.clientY - headDrag.ly;
  headDrag.lx = event.clientX;
  headDrag.ly = event.clientY;
  if (!dx && !dy) return;
  const rect = rootEl.value.getBoundingClientRect();
  // 起点用当前 dockPos（挂载时就算好了）；拿不到就退回面板现在的 rect
  const base = dockPos.value || { x: rect.left, y: rect.top };
  const x = Math.min(
    Math.max(0, base.x + dx),
    Math.max(0, window.innerWidth - rect.width)
  );
  const y = Math.min(
    Math.max(0, base.y + dy),
    Math.max(0, window.innerHeight - 40)
  );
  dockPos.value = { x, y };
}

function onHeadUp(event) {
  headDrag = null;
  window.removeEventListener("pointermove", onHeadMove);
  window.removeEventListener("pointerup", onHeadUp);
  window.removeEventListener("pointercancel", onHeadUp);
  // 存之前先夹回视口：存档位置和重开时的显示位置必须一致，
  // 不然重开会被 clampToViewport 再夹一次，差出几像素
  clampDock();
  saveDock();
  try {
    if (event && event.pointerId != null && rootEl.value) {
      rootEl.value.releasePointerCapture(event.pointerId);
    }
  } catch {
    // ignore
  }
}

// 方向键微调当前控制点：一步 1%，Shift 五步 5%。
// 端点 x 钉死只能上下；中间点 x 卡在相邻点之间。滑杆聚焦时让给原生行为。
function onKeyDown(event) {
  const key = event.key;
  if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(key)) return;
  const tag = (event.target?.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || event.target?.isContentEditable) return;
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  const list = points.value;
  if (!list.length) return;
  let idx = activeIndex.value;
  if (idx < 0 || idx >= list.length) idx = Math.min(1, list.length - 1);
  const step = event.shiftKey ? 0.05 : 0.01;
  const dx = key === "ArrowLeft" ? -step : key === "ArrowRight" ? step : 0;
  const dy = key === "ArrowUp" ? step : key === "ArrowDown" ? -step : 0;
  if (!dx && !dy) return;
  event.preventDefault();
  const next = clonePoints(list);
  const p = next[idx];
  const isFirst = idx === 0;
  const isLast = idx === next.length - 1;
  if (!isFirst && !isLast) {
    const minX = next[idx - 1].x + 0.02;
    const maxX = next[idx + 1].x - 0.02;
    p.x = Math.min(maxX, Math.max(minX, p.x + dx));
  }
  p.y = Math.min(1, Math.max(0, p.y + dy));
  activeIndex.value = idx;
  commit(next);
}

onBeforeUnmount(() => {
  onHeadUp();
  if (dockObserver) dockObserver.disconnect();
  window.removeEventListener("resize", onWindowResize);
  window.removeEventListener("keydown", onKeyDown);
});

// 直方图 → 填充路径：按最高峰归一化，垫底画成一块灰色山形
const histogramPath = computed(() => {
  const hist = props.histogram?.[props.channel === "rgb" ? "luma" : props.channel];
  if (!hist || !hist.length) return "";
  let max = 0;
  for (let i = 0; i < hist.length; i += 1) if (hist[i] > max) max = hist[i];
  if (!max) return "";
  const parts = [];
  const last = hist.length - 1;
  for (let i = 0; i <= last; i += 1) {
    const x = (i / last) * 100;
    const y = 100 - (hist[i] / max) * 100;
    parts.push(`${i === 0 ? "M" : "L"}${x.toFixed(2)} ${y.toFixed(2)}`);
  }
  parts.push("L100 100", "L0 100", "Z");
  return parts.join(" ");
});

// 屏幕坐标 → 曲线坐标 0-100（y 翻转：值越大越靠上，和 PS 一致）。
// viewBox 四周留了 5 的白边（-5 -5 110 110），换算时要减掉，
// 不然端点圆点会被视口边缘裁掉半截
const VIEW_PAD = 5;
const VIEW_SPAN = 110;
function toSvg(event) {
  const rect = svgEl.value.getBoundingClientRect();
  return {
    x: ((event.clientX - rect.left) / rect.width) * VIEW_SPAN - VIEW_PAD,
    y: 100 - (((event.clientY - rect.top) / rect.height) * VIEW_SPAN - VIEW_PAD),
  };
}

// 当前曲线在 xPct（0-100）处的 y 值（0-100），用均匀采样线性插值，够精确
function curveYAt(xPct) {
  const samples = sampleCurve(points.value, 200);
  const step = 100 / (samples.length - 1);
  const idx = Math.min(samples.length - 2, Math.max(0, Math.floor(xPct / step)));
  const a = samples[idx];
  const b = samples[idx + 1];
  const span = (b.x - a.x) * 100 || 1;
  const t = (xPct - a.x * 100) / span;
  return (a.y + (b.y - a.y) * t) * 100;
}

// pos 是曲线值空间（x、y 都 0-100，y 向上）；圆点画在屏上时 y 翻转过
// （cy = (1 - p.y) * 100），这里比较必须用 p.y * 100，用翻转值会差成镜像
function nearestPoint(pos, threshold = 6) {
  let best = -1;
  let bestDist = threshold;
  points.value.forEach((p, i) => {
    const dist = Math.hypot(p.x * 100 - pos.x, p.y * 100 - pos.y);
    if (dist < bestDist) {
      bestDist = dist;
      best = i;
    }
  });
  return best;
}

function onPointerDown(event) {
  if (event.button !== 0) return;
  const pos = toSvg(event);
  const idx = nearestPoint(pos);
  if (idx >= 0) {
    startDrag(idx, event);
    return;
  }
  // 点在曲线附近：插一个新控制点，并且直接进入拖动 ——
  // 「在线上按住拉」一次手势就完成加点 + 拉曲线，不用松手再抓一次点
  if (pos.x <= 2 || pos.x >= 98) return;
  if (Math.abs(pos.y - curveYAt(pos.x)) >= 8) return;
  const next = clonePoints(points.value);
  let insertAt = next.length - 1;
  for (let i = 0; i < next.length; i += 1) {
    if (next[i].x * 100 > pos.x) {
      insertAt = i;
      break;
    }
  }
  const prev = next[insertAt - 1];
  const after = next[insertAt];
  let x = pos.x;
  if (prev) x = Math.max(x, prev.x * 100 + 2);
  if (after) x = Math.min(x, after.x * 100 - 2);
  next.splice(insertAt, 0, {
    x: x / 100,
    y: Math.min(100, Math.max(0, pos.y)) / 100,
  });
  activeIndex.value = insertAt;
  commit(next);
  startDrag(insertAt, event);
}

function startDrag(i, event) {
  if (event.button !== 0) return;
  dragIndex.value = i;
  activeIndex.value = i;
  try {
    svgEl.value.setPointerCapture(event.pointerId);
  } catch {
    // 捕获失败也不影响：移动事件已在 svg 上
  }
}

function onPointerMove(event) {
  if (dragIndex.value < 0) return;
  const pos = toSvg(event);
  const next = clonePoints(points.value);
  const i = dragIndex.value;
  if (i >= next.length) {
    dragIndex.value = -1;
    return;
  }
  const p = next[i];
  const isFirst = i === 0;
  const isLast = i === next.length - 1;
  if (!isFirst && !isLast) {
    // 中间点：x 卡在相邻两点之间，保证曲线单调
    const minX = next[i - 1].x * 100 + 2;
    const maxX = next[i + 1].x * 100 - 2;
    p.x = Math.min(maxX, Math.max(minX, pos.x)) / 100;
  }
  // 端点 x 钉死在 0/1，只能上下拖（和 PS 一样）
  p.y = Math.min(100, Math.max(0, pos.y)) / 100;
  commit(next);
}

function endDrag(event) {
  if (dragIndex.value < 0) return;
  dragIndex.value = -1;
  try {
    svgEl.value.releasePointerCapture(event.pointerId);
  } catch {
    // ignore
  }
}

// 双击 / 右键删除控制点；两端点不删
function removeNearest(event) {
  const pos = toSvg(event);
  const idx = nearestPoint(pos, 6);
  if (idx <= 0 || idx >= points.value.length - 1) return;
  const next = clonePoints(points.value);
  next.splice(idx, 1);
  if (activeIndex.value === idx) activeIndex.value = -1;
  commit(next);
}

function onDblClick(event) {
  removeNearest(event);
}

function onContextMenu(event) {
  event.preventDefault();
  removeNearest(event);
}
</script>

<style scoped>
.curve-panel {
  width: 260px;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border: 1px solid var(--c-border-strong);
  border-radius: 12px;
  /* 浮在照片上：半透 + 毛玻璃，和 AlignBar / 右键菜单同一套质感 */
  background: color-mix(in srgb, var(--c-surface-3) 78%, transparent);
  backdrop-filter: blur(16px) saturate(140%);
  -webkit-backdrop-filter: blur(16px) saturate(140%);
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
  user-select: none;
}

.curve-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  cursor: grab;
  user-select: none;
}

.curve-head-left {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

/* 拖拽把手：六点 grip 图标，和标题一起当拖拽区域 */
.curve-grip {
  display: inline-flex;
  align-items: center;
  color: var(--c-muted);
  flex: none;
}

.curve-grip svg {
  fill: currentColor;
  display: block;
}

.curve-head:active .curve-grip {
  color: var(--c-text);
}

.curve-head:active {
  cursor: grabbing;
}

.curve-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--c-text);
}

.curve-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.curve-btn {
  height: 22px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--c-border-strong);
  border-radius: 6px;
  background: var(--c-surface);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
}

.curve-btn:hover {
  color: var(--c-text);
}

/* 图标小钮：撤销/重做/吸管/按住看原图 */
.curve-icon-btn {
  width: 22px;
  height: 22px;
  padding: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--c-border-strong);
  border-radius: 6px;
  background: var(--c-surface);
  color: var(--c-muted);
  cursor: pointer;
  flex: none;
}

.curve-icon-btn:hover:not(:disabled) {
  color: var(--c-text);
}

.curve-icon-btn:disabled {
  opacity: 0.4;
  cursor: default;
}

.curve-icon-btn.is-active {
  color: var(--accent-yellow, #ffd60a);
  border-color: var(--accent-yellow, #ffd60a);
}

.curve-close {
  padding: 0 6px;
}

/* 通道页签行：左边四个页签，右边按住看原图 */
.curve-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.curve-tabs {
  display: flex;
  gap: 4px;
  min-width: 0;
}

.curve-tab {
  height: 20px;
  padding: 0 7px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 1px solid var(--c-border-strong);
  border-radius: 6px;
  background: var(--c-surface);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 10px;
  font-weight: 600;
  cursor: pointer;
}

.curve-tab-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
  opacity: 0.55;
}

.curve-tab.is-active {
  background: color-mix(in srgb, var(--c-surface) 60%, transparent);
}

.curve-tab.is-active .curve-tab-dot {
  opacity: 1;
}

/* 预设 chips：一行放不下自动换行 */
.curve-presets {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.curve-chip {
  height: 18px;
  padding: 0 7px;
  border: 1px solid var(--c-border-strong);
  border-radius: 9px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 10px;
  cursor: pointer;
}

.curve-chip:hover {
  color: var(--c-text);
  border-color: var(--accent-yellow, #ffd60a);
}

.curve-svg {
  width: 100%;
  aspect-ratio: 1 / 1;
  display: block;
  border-radius: 8px;
  background: color-mix(in srgb, var(--c-surface) 55%, #000);
  cursor: crosshair;
  touch-action: none;
}

.curve-hist {
  fill: rgba(255, 255, 255, 0.13);
  pointer-events: none;
}

.curve-grid line {
  stroke: rgba(255, 255, 255, 0.08);
  stroke-width: 0.5;
}

.curve-base {
  stroke: rgba(255, 255, 255, 0.22);
  stroke-width: 0.6;
  stroke-dasharray: 2 2;
}

.curve-path {
  fill: none;
  stroke: var(--accent-yellow, #ffd60a);
  stroke-width: 1.4;
  stroke-linecap: round;
}

.curve-point {
  fill: #ffffff;
  stroke: rgba(0, 0, 0, 0.55);
  stroke-width: 0.8;
  cursor: grab;
}

.curve-point.is-endpoint {
  cursor: ns-resize;
}

.curve-sliders {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.curve-slider {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--c-muted);
}

.curve-slider-name {
  width: 36px;
  flex: none;
}

/* 轨道容器：原生 input 铺满做交互区，圆点绝对定位叠在上面 */
.curve-slider-track {
  position: relative;
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  height: 14px;
}

.curve-slider input {
  width: 100%;
  height: 14px;
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  appearance: none;
  -webkit-appearance: none;
  outline: none;
  cursor: pointer;
}

/* 轨道：3px 细线，滑过的部分用主题色，分界点和圆点中心对齐 */
.curve-slider input::-webkit-slider-runnable-track {
  height: 3px;
  border-radius: 1.5px;
  background: linear-gradient(
    90deg,
    color-mix(in srgb, var(--accent-yellow) 72%, transparent) 0,
    color-mix(in srgb, var(--accent-yellow) 72%, transparent)
      calc(6px + (100% - 12px) * var(--slider-ratio, 0)),
    var(--c-line) calc(6px + (100% - 12px) * var(--slider-ratio, 0)),
    var(--c-line) 100%
  );
}

/* 原生钮压透明，只当拖拽热区 */
.curve-slider input::-webkit-slider-thumb {
  width: 12px;
  height: 12px;
  border: 0;
  border-radius: 50%;
  background: transparent;
  appearance: none;
  -webkit-appearance: none;
  cursor: grab;
}

.curve-slider input::-moz-range-track {
  height: 3px;
  border-radius: 1.5px;
  background: var(--c-line);
}

.curve-slider input::-moz-range-progress {
  height: 3px;
  border-radius: 1.5px;
  background: var(--accent-yellow);
}

.curve-slider input::-moz-range-thumb {
  width: 10px;
  height: 10px;
  border: 0;
  border-radius: 50%;
  background: var(--accent-yellow);
  cursor: grab;
}

/* 自绘圆点：10px 小圆，跟着 --slider-ratio 走 */
.curve-slider-knob {
  position: absolute;
  top: 50%;
  left: calc(6px + (100% - 12px) * var(--slider-ratio, 0));
  width: 10px;
  height: 10px;
  transform: translate(-50%, -50%);
  border-radius: 50%;
  background: var(--accent-yellow);
  pointer-events: none;
}

.curve-slider-val {
  width: 30px;
  flex: none;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.curve-tip {
  font-size: 11px;
  color: var(--c-muted);
  text-align: center;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>