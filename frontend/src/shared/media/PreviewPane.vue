<template>
  <!-- 全屏态要挂到 body：.asset-panel / .ap-preview 在玻璃主题下带磨砂
       （backdrop-filter），而 backdrop-filter 会让元素成为 fixed 后代的包含块，
       fixed inset 0 被困在面板里，「全屏」就只有面板那么大。disabled 时保持
       原 DOM 位置，非全屏的布局完全不变。和 TimelineEditor 同一套处理。 -->
  <Teleport to="body" :disabled="!fullscreen">
  <div
    ref="stageEl"
    class="preview-stage"
    :class="{
      'is-zoomed': isImage && zoom > 1,
      'is-pannable': isImage && zoom > 1 && !editing,
      'is-editing': editing,
      'is-pick': pick && isImage && !editing,
      'has-strip': showStrip && isVideo,
      'is-fullscreen': fullscreen,
    }"
    @wheel.prevent="onWheel"
    @pointerdown="onPointerDown"
    @pointermove="onStagePointerMove"
    @click="onStageClick"
    @contextmenu.prevent
  >
    <CompareView
      v-if="comparing && upstream && item"
      ref="compareRef"
      :kind="item.kind"
      :before="upstream"
      :after="item"
      :bottom-inset="showStrip && item.kind === 'video' ? 78 : 0"
    />
    <template v-else>
      <video
        v-if="item && item.kind === 'video'"
        ref="videoEl"
        :src="item.url"
        controls
        playsinline
        preload="metadata"
      />
      <audio v-else-if="item && item.kind === 'audio'" :src="item.url" controls />
      <img
        v-else-if="item"
        ref="imgEl"
        :src="imageSrc"
        :alt="item.name"
        draggable="false"
        :style="imageStyle"
        @load="onImageLoad"
      />
      <!-- 文本类工作流：没有素材时直接大字号展示生成结果 -->
      <div v-else-if="text" class="preview-text">{{ text }}</div>
      <span v-else class="preview-empty">暂无素材</span>
    </template>

    <!-- 编辑状态：直接盖在预览图上的笔迹层 -->
    <canvas
      v-if="editing && isImage && item && !comparing"
      ref="paintEl"
      class="paint-layer"
      :class="{ 'is-hand': panMode, 'is-mask': maskMode }"
      @pointerdown.stop="onPaintPointerDown"
      @contextmenu.prevent
    />
    <!-- 蒙板层：每一笔自带强度，显示层本身不透明（强度已经落在像素里） -->
    <canvas
      v-if="editing && isImage && item && !comparing"
      ref="maskEl"
      class="paint-layer mask-layer"
      :class="{ 'is-active': maskMode, 'is-invisible': !maskVisible }"
      @pointerdown.stop="onPaintPointerDown"
      @contextmenu.prevent
    />

    <!-- 画笔光标：跟随指针显示当前笔刷大小，改滑块时实时变化 -->
    <div
      v-if="showBrushRing"
      class="brush-ring"
      :class="{ 'is-mask': maskMode, 'is-eraser': tool === 'eraser' }"
      :style="brushRingStyle"
    />

    <!-- 视频截帧 / 全屏按钮由右侧工具栏调用 -->

    <!-- 全屏预览时右上角的退出按钮（面板本身的关闭按钮被浮层盖住了） -->
    <button
      v-if="fullscreen"
      type="button"
      class="preview-exit"
      title="退出全屏 (Esc)"
      @pointerdown.stop
      @click.stop="fullscreen = false"
    >
      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
        <path
          d="M6 6l12 12M18 6L6 18"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
        />
      </svg>
    </button>

    <!-- 素材缩略条：编辑时隐藏，避免误切素材 -->
    <div v-if="showStrip && !editing" class="preview-strip" @wheel.stop @pointerdown.stop>
      <button
        v-for="(thumb, i) in thumbs"
        :key="thumb.id || i"
        type="button"
        class="preview-thumb"
        :class="{ 'is-active': i === activeIndex }"
        :title="thumb.name"
        @click.stop="emit('select', i)"
      >
        <img
          v-if="(thumb.kind === 'image' || thumb.kind === 'video') && thumbSrc(thumb)"
          :src="thumbSrc(thumb)"
          alt=""
          draggable="false"
          loading="lazy"
          decoding="async"
          @error="onThumbError(thumb)"
        />
        <!-- 没有可用缩略图（视频拿不到封面 / 地址为空）时给个占位，
             不能把视频原地址塞进 <img>——那会渲染成裂图 -->
        <span v-else class="thumb-kind">{{ thumb.kind === 'video' ? '视频' : '音频' }}</span>
        <span v-if="thumb.kind === 'video'" class="thumb-badge">▶</span>
      </button>
    </div>
  </div>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { canvasToBlob, clamp, loadImage } from "../utils/image.js";
import CompareView from "./CompareView.vue";

const props = defineProps({
  item: { type: Object, default: null },
  media: { type: Array, default: () => [] },
  index: { type: Number, default: 0 },
  // 对比模式：上游第一条素材 + 是否开启对比
  upstream: { type: Object, default: null },
  comparing: { type: Boolean, default: false },
  // 吸管模式：点击预览图时把归一化坐标抛给父组件取样
  pick: { type: Boolean, default: false },
  // 文本类工作流的产物：没有媒体时展示成全文
  text: { type: String, default: "" },
  // 编辑状态：直接在预览图上涂抹
  editing: { type: Boolean, default: false },
  tool: { type: String, default: "brush" },
  color: { type: String, default: "#000000" },
  size: { type: Number, default: 24 },
  // 抓手模式：左键拖动查看，不落笔
  panMode: { type: Boolean, default: false },
  // 蒙板模式：落笔写入蒙板层而不是普通笔迹
  maskMode: { type: Boolean, default: false },
  // 蒙板强度 1-100：只在蒙板模式生效。它改的是**蒙板本身**的强度——
  // 调到 50% 时应用，原图被蒙住的区域就是 50% 透明，而不是画笔颜色变淡。
  maskOpacity: { type: Number, default: 45 },
  // 镜像预览：只改显示，不动素材本身（应用后由面板生成新图）
  flipX: { type: Boolean, default: false },
  flipY: { type: Boolean, default: false },
  // 自动填充：开启后，一笔画回归起点附近（闭合图形）时自动填满内部
  autoFill: { type: Boolean, default: false },
});

const emit = defineEmits(["select", "frame", "edit-state", "mask-strength", "pick-sample"]);

const stageEl = ref(null);
const compareRef = ref(null);
const zoom = ref(1);
const pan = ref({ x: 0, y: 0 });
let drag = null;

const isImage = computed(() => !!props.item && props.item.kind === "image");
const isVideo = computed(() => !!props.item && props.item.kind === "video");
const thumbs = computed(() => props.media || []);
const showStrip = computed(() => thumbs.value.length > 0);

// 底部素材条只加载缩略图；失败时按 id 退回原图
const thumbFails = reactive({});
function onThumbError(thumb) {
  if (thumb && thumb.id) thumbFails[thumb.id] = true;
}
function thumbSrc(thumb) {
  if (!thumb) return "";
  return (thumb.thumbUrl && !thumbFails[thumb.id]) ? thumb.thumbUrl : thumb.url;
}
const activeIndex = computed(() => props.index);

const imageStyle = computed(() => ({
  // 镜像放在缩放后面：绕自身中心翻转，缩放/平移的视觉位置不变
  transform:
    `translate(${pan.value.x}px, ${pan.value.y}px) scale(${zoom.value})` +
    (props.flipX ? " scaleX(-1)" : "") +
    (props.flipY ? " scaleY(-1)" : ""),
  cursor: zoom.value > 1 ? "grab" : "default",
}));

// 带蒙板的素材显示的是合成图；编辑时改用不带 alpha 的原图作底，方便反复修改
const imageSrc = computed(() => {
  const item = props.item;
  if (!item) return "";
  if (props.editing && item.original?.url) return item.original.url;
  return item.url;
});

// 画笔光标位置（相对预览区），改笔刷大小时圈会实时变化
const brushCursor = reactive({ x: 0, y: 0, visible: false });
const showBrushRing = computed(
  () =>
    props.editing &&
    isImage.value &&
    !!props.item &&
    !props.comparing &&
    !props.panMode &&
    brushCursor.visible
);
const brushRingStyle = computed(() => {
  const d = Math.max(4, props.size);
  return {
    width: `${d}px`,
    height: `${d}px`,
    left: `${brushCursor.x}px`,
    top: `${brushCursor.y}px`,
  };
});

// 蒙板强度 0.01-1，同时决定两件事：画布上红色显示有多浓，以及应用后
// 原图被蒙区域有多透明。两者必须是同一个数，否则「看着对、应用后不对」。
const maskStrength = computed(() => clamp(props.maskOpacity, 1, 100) / 100);

function onStagePointerMove(event) {
  if (!props.editing || !isImage.value || props.comparing) return;
  const rect = stageEl.value?.getBoundingClientRect();
  if (!rect) return;
  brushCursor.x = event.clientX - rect.left;
  brushCursor.y = event.clientY - rect.top;
  brushCursor.visible = true;
}

// 吸管取样：以显示中的 <img> 为基准换算归一化坐标。
// 镜像（scaleX/scaleY(-1)）会让视觉左右/上下翻转，nx/ny 要跟着反算；
// getBoundingClientRect 已含 transform，所以比例本身不受缩放/平移影响
function onStageClick(event) {
  if (!props.pick || !isImage.value || props.comparing || props.editing) return;
  const img = imgEl.value;
  if (!img || !img.naturalWidth || !img.naturalHeight) return;
  const rect = img.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  let nx = (event.clientX - rect.left) / rect.width;
  let ny = (event.clientY - rect.top) / rect.height;
  if (props.flipX) nx = 1 - nx;
  if (props.flipY) ny = 1 - ny;
  nx = Math.min(1, Math.max(0, nx));
  ny = Math.min(1, Math.max(0, ny));
  emit("pick-sample", { nx, ny });
}

watch(
  () => props.item && props.item.id,
  () => {
    zoom.value = 1;
    pan.value = { x: 0, y: 0 };
    resetEditState();
  }
);

// 滚轮缩放：以指针位置为中心，仅对图像生效
function onWheel(event) {
  if (props.comparing || !isImage.value || !stageEl.value) return;
  const rect = stageEl.value.getBoundingClientRect();
  const cx = event.clientX - rect.left - rect.width / 2;
  const cy = event.clientY - rect.top - rect.height / 2;
  const factor = Math.exp(-event.deltaY / 600);
  const next = clamp(zoom.value * factor, 0.5, 8);

  const scale = next / zoom.value;
  pan.value = {
    x: cx - (cx - pan.value.x) * scale,
    y: cy - (cy - pan.value.y) * scale,
  };
  zoom.value = next;

  if (next <= 1) pan.value = { x: 0, y: 0 };
}

// 放大后按住拖动查看
function beginPan(event) {
  drag = { x: event.clientX, y: event.clientY, pan: { ...pan.value } };
  window.addEventListener("pointermove", onPointerMove);
  window.addEventListener("pointerup", onPointerUp);
}

function onPointerDown(event) {
  if (props.comparing || !isImage.value) return;
  if (props.editing) {
    // 编辑时左键留给画笔，右键/中键才平移
    if ((event.button === 1 || event.button === 2) && zoom.value > 1) beginPan(event);
    return;
  }
  if (zoom.value <= 1) return;
  beginPan(event);
}

function onPointerMove(event) {
  if (!drag) return;
  pan.value = {
    x: drag.pan.x + (event.clientX - drag.x),
    y: drag.pan.y + (event.clientY - drag.y),
  };
}

function onPointerUp() {
  drag = null;
  window.removeEventListener("pointermove", onPointerMove);
  window.removeEventListener("pointerup", onPointerUp);
}

// ------------------------------------------------------------ 全屏预览
const fullscreen = ref(false);

function toggleFullscreen() {
  fullscreen.value = !fullscreen.value;
}

function onFullscreenKey(event) {
  if (event.key === "Escape") fullscreen.value = false;
}

watch(fullscreen, (on) => {
  if (on) window.addEventListener("keydown", onFullscreenKey);
  else window.removeEventListener("keydown", onFullscreenKey);
});

// ------------------------------------------------------------ 在预览图上直接编辑
const imgEl = ref(null);
const paintEl = ref(null);
const maskEl = ref(null);
const strokes = ref([]);
const redoStack = ref([]);
let activeStroke = null;
let paintSyncRaf = 0;
let stageObserver = null;

// 蒙板：白色笔迹存在 maskWhite 离屏画布里，显示层 tint 成半透明红
const maskStrokes = ref([]);
const maskRedo = ref([]);
const maskVisible = ref(true);
const maskInverted = ref(false);
const maskBase = ref(null); // 已保存的蒙板位图（白色笔迹）
let maskWhite = null;
let maskDirty = false;

const hasStrokes = computed(() => strokes.value.length > 0);
const hasMask = computed(() => maskStrokes.value.length > 0 || !!maskBase.value);
// 当前图层能不能撤销 / 重做：蒙板模式和普通笔迹各有一套历史
const canUndoEdit = computed(() =>
  props.maskMode ? maskStrokes.value.length > 0 : strokes.value.length > 0
);
const canRedoEdit = computed(() =>
  props.maskMode ? maskRedo.value.length > 0 : redoStack.value.length > 0
);

function emitEditState() {
  emit("edit-state", {
    canUndo: canUndoEdit.value,
    canRedo: canRedoEdit.value,
    hasStrokes: hasStrokes.value,
    hasMask: hasMask.value,
  });
}

watch(
  () => [
    props.maskMode,
    strokes.value.length,
    redoStack.value.length,
    maskStrokes.value.length,
    maskRedo.value.length,
  ],
  emitEditState
);

function resetEditState() {
  strokes.value = [];
  redoStack.value = [];
  maskStrokes.value = [];
  maskRedo.value = [];
  maskVisible.value = true;
  maskInverted.value = false;
  maskBase.value = null;
  maskWhite = null;
  maskDirty = false;
  activeStroke = null;
  brushCursor.visible = false;
  emit("edit-state", { canUndo: false, canRedo: false, hasStrokes: false, hasMask: false });
}

// 笔迹层始终贴合当前预览图的位置和大小（缩放、平移、全屏都会变）
function syncPaintRect() {
  const stage = stageEl.value;
  const img = imgEl.value;
  if (!stage || !img) return;
  const s = stage.getBoundingClientRect();
  const r = img.getBoundingClientRect();
  for (const canvas of [paintEl.value, maskEl.value]) {
    if (!canvas) continue;
    canvas.style.left = `${r.left - s.left}px`;
    canvas.style.top = `${r.top - s.top}px`;
    canvas.style.width = `${r.width}px`;
    canvas.style.height = `${r.height}px`;
    // 位图尺寸跟图片原生分辨率一致，笔迹才不会被拉伸
    if (canvas.width !== img.naturalWidth) canvas.width = img.naturalWidth;
    if (canvas.height !== img.naturalHeight) canvas.height = img.naturalHeight;
  }
}

function schedulePaintSync() {
  if (!props.editing || paintSyncRaf) return;
  paintSyncRaf = requestAnimationFrame(() => {
    paintSyncRaf = 0;
    syncPaintRect();
  });
}

function initPaint() {
  const img = imgEl.value;
  const canvas = paintEl.value;
  if (!img || !canvas || !img.naturalWidth) return;
  canvas.width = img.naturalWidth;
  canvas.height = img.naturalHeight;
  canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);

  if (maskEl.value) {
    maskEl.value.width = canvas.width;
    maskEl.value.height = canvas.height;
  }
  maskWhite = document.createElement("canvas");
  maskWhite.width = canvas.width;
  maskWhite.height = canvas.height;
  maskInverted.value = !!props.item?.maskInverted;
  // 素材上存过强度就用它，否则回到默认
  const saved = Number(props.item?.maskStrength);
  if (saved > 0) emit("mask-strength", Math.min(100, Math.max(1, Math.round(saved))));
  maskDirty = false;
  loadMaskBase();
  syncPaintRect();
}

// 已保存的蒙板作为底图载入；没有蒙板时尝试从图片 alpha 里识别（ComfyUI 蒙板编辑器画的）
async function loadMaskBase() {
  maskBase.value = null;
  maskStrokes.value = [];
  maskRedo.value = [];
  const src = props.item?.mask?.url;
  if (src) {
    try {
      maskBase.value = await loadImage(src);
    } catch {
      maskBase.value = null;
    }
  } else {
    importAlphaMask();
  }
  repaintMask();
  emitEditState();
}

// 外部画的蒙板存在 alpha 里（透明处 = 蒙板），转成白色蒙板层
function importAlphaMask() {
  const img = imgEl.value;
  if (!img || !img.naturalWidth || !img.naturalHeight) return;
  try {
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(img, 0, 0);
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;

    const mask = document.createElement("canvas");
    mask.width = canvas.width;
    mask.height = canvas.height;
    const mctx = mask.getContext("2d");
    const out = mctx.createImageData(mask.width, mask.height);
    let found = false;
    for (let i = 0; i < pixels.length; i += 4) {
      const alpha = pixels[i + 3];
      if (alpha >= 250) continue;
      found = true;
      out.data[i] = 255;
      out.data[i + 1] = 255;
      out.data[i + 2] = 255;
      out.data[i + 3] = 255 - alpha;
    }
    if (!found) return;
    mctx.putImageData(out, 0, 0);
    maskBase.value = mask;
  } catch {
    // 读不到像素（画布被污染等）就当作没有蒙板
  }
}

function onImageLoad() {
  if (props.editing) nextTick(initPaint);
}

watch(
  () => props.editing,
  (on) => {
    if (!on) {
      resetEditState();
      return;
    }
    nextTick(() => {
      if (imgEl.value?.complete) initPaint();
    });
  }
);

watch([zoom, () => pan.value.x, () => pan.value.y, fullscreen], schedulePaintSync);

function paintPoint(event) {
  const canvas = paintEl.value;
  const rect = canvas.getBoundingClientRect();
  return {
    x: ((event.clientX - rect.left) / rect.width) * canvas.width,
    y: ((event.clientY - rect.top) / rect.height) * canvas.height,
  };
}

// 笔刷大小按屏幕像素算，缩放后观感一致
function brushSizeNatural() {
  const canvas = paintEl.value;
  const rect = canvas.getBoundingClientRect();
  const scale = canvas.width / Math.max(1, rect.width);
  return Math.max(1, props.size * scale);
}

function strokeCtx(stroke) {
  const canvas = stroke.mask ? maskEl.value : paintEl.value;
  if (!canvas) return null;
  const ctx = canvas.getContext("2d");
  ctx.save();
  if (stroke.mask) {
    // 笔迹一律画满白：强度在整层合成时才施加（见 compositeScaled），
    // 直接写进笔触会让同一笔内部的重叠处越涂越浓
    ctx.globalCompositeOperation =
      stroke.tool === "eraser" ? "destination-out" : "source-over";
    ctx.strokeStyle = "#ffffff";
    ctx.fillStyle = "#ffffff";
  } else {
    ctx.globalCompositeOperation =
      stroke.tool === "eraser" ? "destination-out" : "source-over";
    ctx.strokeStyle = stroke.color;
    ctx.fillStyle = stroke.color;
  }
  ctx.lineWidth = stroke.size;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  return ctx;
}

function drawDot(stroke, point) {
  const ctx = strokeCtx(stroke);
  if (!ctx) return;
  ctx.beginPath();
  ctx.arc(point.x, point.y, stroke.size / 2, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function drawSegment(stroke, from, to) {
  const ctx = strokeCtx(stroke);
  if (!ctx) return;
  ctx.beginPath();
  ctx.moveTo(from.x, from.y);
  ctx.lineTo(to.x, to.y);
  ctx.stroke();
  ctx.restore();
}

// ------------------------------------------------------------ 闭合填充
// 沿路径描一遍（不 beginPath、不 closePath），供描边和填充共用
function tracePath(ctx, points) {
  ctx.moveTo(points[0].x, points[0].y);
  for (let i = 1; i < points.length; i += 1) {
    ctx.lineTo(points[i].x, points[i].y);
  }
}

// 一笔算不算「闭合图形」：自动填充开着、不是橡皮、点数够画个形状，
// 且终点回到起点附近。容差取 2 倍笔宽、下限 12 自然像素 ——
// 放大时不至于要贴得极准，缩小时也不至于随手一划就被判成闭合。
function isClosedStroke(stroke) {
  if (!props.autoFill || stroke.tool === "eraser") return false;
  const pts = stroke.points;
  if (pts.length < 5) return false;
  const a = pts[0];
  const b = pts[pts.length - 1];
  const gap = Math.hypot(a.x - b.x, a.y - b.y);
  return gap <= Math.max(stroke.size * 2, 12);
}

// 把闭合的一笔填充掉。在描边之前调用，填充压在笔迹内缘下面，边缘还是描边。
function fillClosedStroke(stroke) {
  const ctx = strokeCtx(stroke);
  if (!ctx) return;
  ctx.beginPath();
  tracePath(ctx, stroke.points);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

function onPaintPointerDown(event) {
  // 抓手模式：左键也用来平移
  if (props.panMode) {
    event.preventDefault();
    beginPan(event);
    return;
  }
  if (event.button === 1 || event.button === 2) {
    if (zoom.value > 1) {
      event.preventDefault();
      beginPan(event);
    }
    return;
  }
  if (event.button !== 0) return;
  if (props.maskMode ? !maskEl.value : !paintEl.value) return;
  event.preventDefault();
  activeStroke = {
    mask: props.maskMode,
    tool: props.tool,
    color: props.maskMode ? "#ffffff" : props.color,
    size: brushSizeNatural(),
    // 强度在这一笔落下的瞬间定格，之后拖滑块不会再改它
    strength: props.maskMode ? Math.round(maskStrength.value * 100) : undefined,
    points: [paintPoint(event)],
  };
  if (activeStroke.mask) {
    // 蒙板笔和橡皮都实时写进真实蒙板层，和普通画布上的橡皮一样即时。
    // 落笔时先把这一笔的位图准备好，之后每帧「撤销旧的 → 贴上新的」，
    // 这样既不会越拖越深（每帧都是重贴一次），也能立刻看到效果。
    nextTick(() => {
      syncPaintRect();
      scheduleMaskRepaint();
    });
  } else {
    drawDot(activeStroke, activeStroke.points[0]);
  }
  window.addEventListener("pointermove", onPaintMove);
  window.addEventListener("pointerup", onPaintUp);
}

function onPaintMove(event) {
  if (!activeStroke) return;
  const point = paintPoint(event);
  const last = activeStroke.points[activeStroke.points.length - 1];
  if (Math.hypot(point.x - last.x, point.y - last.y) < 0.5) return;
  activeStroke.points.push(point);
  // 蒙板笔和橡皮都实时重画整层：从头重画意味着这一笔只施加一次强度，
  // 既即时又不会越拖越深。整层重画不便宜，用 rAF 合并到每帧一次。
  if (activeStroke.mask) scheduleMaskRepaint();
  else drawSegment(activeStroke, last, point);
}

let maskRepaintRaf = 0;
function scheduleMaskRepaint() {
  if (maskRepaintRaf) return;
  maskRepaintRaf = requestAnimationFrame(() => {
    maskRepaintRaf = 0;
    repaintMask();
  });
}

function onPaintUp() {
  if (activeStroke) {
    // 收笔这一刻判定闭合：标记记在笔画对象上，重画/撤销/恢复都会照着填
    if (isClosedStroke(activeStroke)) activeStroke.filled = true;
    if (activeStroke.mask) {
      // 这一笔已经实时贴在蒙板层上了，这里只是把它转成正式的一笔
      const done = activeStroke;
      activeStroke = null;
      maskStrokes.value = [...maskStrokes.value, done];
      maskRedo.value = [];
      maskDirty = true;
      repaintMask();
    } else {
      strokes.value = [...strokes.value, activeStroke];
      redoStack.value = [];
      // 填充要压在描边下面，实时描的边没法后补，闭合时整层重画一次
      if (activeStroke.filled) repaintEdits();
    }
    activeStroke = null;
  }
  window.removeEventListener("pointermove", onPaintMove);
  window.removeEventListener("pointerup", onPaintUp);
}

function repaintEdits() {
  const canvas = paintEl.value;
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (const stroke of strokes.value) {
    // 先填后描：闭合图形的填充在笔迹内缘下面，边缘保持描边
    if (stroke.filled) fillClosedStroke(stroke);
    if (stroke.points.length === 1) {
      drawDot(stroke, stroke.points[0]);
      continue;
    }
    for (let i = 1; i < stroke.points.length; i += 1) {
      drawSegment(stroke, stroke.points[i - 1], stroke.points[i]);
    }
  }
}

// ------------------------------------------------------------ 蒙板图层
function paintMaskShape(ctx, stroke) {
  ctx.beginPath();
  if (stroke.points.length === 1) {
    ctx.arc(stroke.points[0].x, stroke.points[0].y, stroke.size / 2, 0, Math.PI * 2);
    ctx.fill();
    return;
  }
  // 闭合的蒙板笔同样自动填充：先填内部，再描边（描边压在填充上）
  if (stroke.filled) {
    tracePath(ctx, stroke.points);
    ctx.closePath();
    ctx.fill();
    ctx.beginPath();
  }
  tracePath(ctx, stroke.points);
  ctx.stroke();
}

// 把一笔的形状单独画到一张临时画布上（不掺任何透明度）。
// 擦除笔也照原样画成白色：destination-out 只有在直接作用于累积层时才有效，
// 画在空白临时层上等于什么都没擦，所以这里统一返回纯形状。
function renderMaskStroke(stroke, w, h) {
  const layer = takeScratch(w, h);
  const lctx = layer.getContext("2d");
  lctx.globalCompositeOperation = "source-over";
  lctx.strokeStyle = "#ffffff";
  lctx.fillStyle = "#ffffff";
  lctx.lineWidth = stroke.size;
  lctx.lineCap = "round";
  lctx.lineJoin = "round";
  paintMaskShape(lctx, stroke);
  return layer;
}

// 临时画布复用池：整层重绘每笔都要两张全尺寸画布，
// 拖动时逐帧跑，反复 createElement 会明显掉帧
const scratchPool = [];
let scratchUsed = 0;
function takeScratch(w, h) {
  let c = scratchPool[scratchUsed];
  if (!c) {
    c = document.createElement("canvas");
    scratchPool[scratchUsed] = c;
  }
  scratchUsed += 1;
  if (c.width !== w || c.height !== h) {
    c.width = w;
    c.height = h;
  }
  const ctx = c.getContext("2d");
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = "source-over";
  ctx.clearRect(0, 0, w, h);
  return c;
}
function releaseScratch() {
  scratchUsed = 0;
}

// 把一张不透明的白色蒙板图按给定强度合成进目标画布。
// 擦除笔用 destination-out 直接作用在 target（已累积的蒙板）上，
// 这样它才真的能挖掉先前笔画画出的那部分。
function compositeScaled(target, source, alpha, erasing = false) {
  const op = erasing ? "destination-out" : "source-over";
  if (alpha >= 1) {
    target.globalCompositeOperation = op;
    target.drawImage(source, 0, 0);
    target.globalCompositeOperation = "source-over";
    return;
  }
  // 半透明擦除同样有效：先把形状缩到目标强度，再拿去挖
  const scaled = takeScratch(source.width, source.height);
  const sctx = scaled.getContext("2d");
  sctx.globalAlpha = alpha;
  sctx.drawImage(source, 0, 0);
  target.globalCompositeOperation = op;
  target.drawImage(scaled, 0, 0);
  target.globalCompositeOperation = "source-over";
}

// 一笔的有效强度：没记 strength 的老笔画按 1 算，行为跟改动前一致
function maskAlphaOf(stroke) {
  const v = Number(stroke.strength);
  if (!Number.isFinite(v) || v <= 0) return 1;
  return Math.min(1, v / 100);
}

// 重建蒙板：白色位图 maskWhite 存「形状+强度」的合成结果，
// 红色显示层只负责把它染红。强度逐笔定格，拖滑块不会动先前的笔画。
// 正在画的那一笔也一起算进来 —— 整层每帧从头重画，所以同一笔
// 无论重叠多少次都只施加一次强度，不会越拖越深。
function repaintMask() {
  const display = maskEl.value;
  if (!display || !maskWhite) return;
  const w = maskWhite.width;
  const h = maskWhite.height;
  releaseScratch();
  const wctx = maskWhite.getContext("2d");
  // 上一轮的 globalAlpha / 合成模式会留在上下文里，先归位再画
  wctx.setTransform(1, 0, 0, 1, 0, 0);
  wctx.globalAlpha = 1;
  wctx.globalCompositeOperation = "source-over";
  wctx.clearRect(0, 0, w, h);
  if (maskBase.value) {
    const src = takeScratch(w, h);
    src.getContext("2d").drawImage(maskBase.value, 0, 0, w, h);
    compositeScaled(wctx, src, baseMaskAlpha());
  }
  for (const stroke of maskStrokes.value) {
    const layer = renderMaskStroke(stroke, w, h);
    compositeScaled(wctx, layer, maskAlphaOf(stroke), stroke.tool === "eraser");
  }
  // 正在画的那一笔：橡皮实时挖、画笔实时加，和普通画布一样即时
  if (activeStroke && activeStroke.mask && activeStroke.points.length) {
    const layer = renderMaskStroke(activeStroke, w, h);
    compositeScaled(
      wctx,
      layer,
      maskAlphaOf(activeStroke),
      activeStroke.tool === "eraser"
    );
  }

  const ctx = display.getContext("2d");
  ctx.clearRect(0, 0, display.width, display.height);
  ctx.globalCompositeOperation = "source-over";
  if (maskInverted.value) {
    // 反相：整块铺红，再用蒙板挖空
    ctx.fillStyle = "#ff3b30";
    ctx.fillRect(0, 0, display.width, display.height);
    ctx.globalCompositeOperation = "destination-out";
    ctx.drawImage(maskWhite, 0, 0);
  } else {
    ctx.drawImage(maskWhite, 0, 0);
    ctx.globalCompositeOperation = "source-in";
    ctx.fillStyle = "#ff3b30";
    ctx.fillRect(0, 0, display.width, display.height);
  }
  ctx.globalCompositeOperation = "source-over";
}

// 外部存进来的蒙板底图强度记在素材上，没记就当满强度
function baseMaskAlpha() {
  const v = Number(props.item?.maskStrength);
  if (!Number.isFinite(v) || v <= 0) return 1;
  return Math.min(1, v / 100);
}

function undoEdit() {
  if (props.maskMode) {
    if (!maskStrokes.value.length) return;
    const last = maskStrokes.value[maskStrokes.value.length - 1];
    maskStrokes.value = maskStrokes.value.slice(0, -1);
    maskRedo.value = [...maskRedo.value, last];
    maskDirty = true;
    repaintMask();
    return;
  }
  if (!strokes.value.length) return;
  const last = strokes.value[strokes.value.length - 1];
  strokes.value = strokes.value.slice(0, -1);
  redoStack.value = [...redoStack.value, last];
  repaintEdits();
}

function redoEdit() {
  if (props.maskMode) {
    if (!maskRedo.value.length) return;
    const stroke = maskRedo.value[maskRedo.value.length - 1];
    maskRedo.value = maskRedo.value.slice(0, -1);
    maskStrokes.value = [...maskStrokes.value, stroke];
    maskDirty = true;
    repaintMask();
    return;
  }
  if (!redoStack.value.length) return;
  const stroke = redoStack.value[redoStack.value.length - 1];
  redoStack.value = redoStack.value.slice(0, -1);
  strokes.value = [...strokes.value, stroke];
  repaintEdits();
}

function clearEdit() {
  if (props.maskMode) {
    if (!hasMask.value) return;
    maskStrokes.value = [];
    maskRedo.value = [];
    maskBase.value = null;
    maskInverted.value = false;
    maskDirty = true;
    repaintMask();
    emitEditState();
    return;
  }
  if (!strokes.value.length) return;
  strokes.value = [];
  redoStack.value = [];
  repaintEdits();
}

function toggleMaskVisibility() {
  maskVisible.value = !maskVisible.value;
}

function invertMask() {
  if (!hasMask.value) return;
  maskInverted.value = !maskInverted.value;
  maskDirty = true;
  repaintMask();
  emitEditState();
}

// 保存：原图 + 笔迹合成 PNG
async function exportEdit() {
  const img = imgEl.value;
  const canvas = paintEl.value;
  if (!img || !canvas || !img.naturalWidth) return null;
  const output = document.createElement("canvas");
  output.width = img.naturalWidth;
  output.height = img.naturalHeight;
  const ctx = output.getContext("2d");
  ctx.drawImage(img, 0, 0, output.width, output.height);
  ctx.drawImage(canvas, 0, 0, output.width, output.height);

  const painted = hasStrokes.value ? await canvasToBlob(output) : null;
  if (!hasMask.value) {
    return {
      blob: painted,
      maskTouched: maskDirty,
      maskBlob: null,
      maskedBlob: null,
      maskInverted: false,
      maskStrength: null,
    };
  }

  // maskWhite 里已经是「形状 + 逐笔强度」的合成结果，直接导出即可。
  // 强度已经落在像素的 alpha 上，这里不能再整体缩放一次，否则强度被乘两遍。
  const maskBlob = await canvasToBlob(maskWhite);

  // alpha = 1 - 蒙板；反相后 alpha = 蒙板
  const alpha = document.createElement("canvas");
  alpha.width = maskWhite.width;
  alpha.height = maskWhite.height;
  const actx = alpha.getContext("2d");
  if (maskInverted.value) {
    actx.drawImage(maskWhite, 0, 0);
  } else {
    actx.fillStyle = "#ffffff";
    actx.fillRect(0, 0, alpha.width, alpha.height);
    actx.globalCompositeOperation = "destination-out";
    actx.drawImage(maskWhite, 0, 0);
  }

  const masked = document.createElement("canvas");
  masked.width = output.width;
  masked.height = output.height;
  const mctx = masked.getContext("2d");
  mctx.drawImage(output, 0, 0);
  mctx.globalCompositeOperation = "destination-in";
  mctx.drawImage(alpha, 0, 0);

  return {
    blob: painted,
    maskTouched: maskDirty,
    maskBlob,
    maskedBlob: await canvasToBlob(masked),
    maskInverted: maskInverted.value,
    // 逐笔强度已经烘进像素，这里只把「下一笔的默认值」带出去，
    // 下次进编辑器时滑块就停在你最后用的那个数
    maskStrength: lastMaskStrength(),
  };
}

// 最后一笔用的强度；一笔都没有就保持素材上的原值
function lastMaskStrength() {
  for (let i = maskStrokes.value.length - 1; i >= 0; i -= 1) {
    const v = Number(maskStrokes.value[i].strength);
    if (Number.isFinite(v) && v > 0) return Math.round(v);
  }
  const saved = Number(props.item?.maskStrength);
  return Number.isFinite(saved) && saved > 0 ? Math.round(saved) : null;
}

onMounted(() => {
  if (stageEl.value) {
    stageObserver = new ResizeObserver(() => schedulePaintSync());
    stageObserver.observe(stageEl.value);
  }
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onFullscreenKey);
  window.removeEventListener("pointermove", onPointerMove);
  window.removeEventListener("pointerup", onPointerUp);
  window.removeEventListener("pointermove", onPaintMove);
  window.removeEventListener("pointerup", onPaintUp);
  if (paintSyncRaf) cancelAnimationFrame(paintSyncRaf);
  if (maskRepaintRaf) cancelAnimationFrame(maskRepaintRaf);
  if (stageObserver) stageObserver.disconnect();
});

// ------------------------------------------------------------ 视频截帧
const videoEl = ref(null);
const exporting = ref(false);

const FRAMES = [
  { key: "first", label: "导出首帧", tip: "截取视频第一帧，作为新节点" },
  { key: "current", label: "导出当前帧", tip: "截取播放头所在帧，作为新节点" },
  { key: "last", label: "导出尾帧", tip: "截取视频最后一帧，作为新节点" },
];

// 尾帧不能用 duration 本身：很多视频 seek 到末尾拿不到帧，留 0.05s 余量
function frameTime(kind, video) {
  const duration = Number(video.duration) || 0;
  if (kind === "first") return 0;
  if (kind === "last") return Math.max(0, duration - 0.05);
  return Math.min(video.currentTime || 0, Math.max(0, duration - 0.05));
}

function drawFrame(video) {
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("empty frame"))), "image/png");
  });
}

// 定位到目标时间并在 seeked 后截图；已经在目标位置时直接截，避免 seeked 不触发
function captureFrame(kind) {
  const video = videoEl.value;
  if (!video) return Promise.reject(new Error("no video"));
  if (!video.videoWidth) return Promise.reject(new Error("not ready"));

  const time = frameTime(kind, video);
  if (Math.abs((video.currentTime || 0) - time) < 0.01) return drawFrame(video);

  return new Promise((resolve, reject) => {
    let done = false;
    const finish = (handler) => (value) => {
      if (done) return;
      done = true;
      video.removeEventListener("seeked", onSeeked);
      handler(value);
    };
    const onSeeked = () => {
      drawFrame(video).then(finish(resolve), finish(reject));
    };
    video.addEventListener("seeked", onSeeked);
    video.currentTime = time;
    // 极端情况下 seeked 不来，兜底放弃，避免按钮一直处于禁用态
    setTimeout(() => finish(reject)(new Error("seek timeout")), 4000);
  });
}

async function exportFrame(kind) {
  if (exporting.value) return;
  exporting.value = true;
  try {
    const blob = await captureFrame(kind);
    const base = String(props.item?.name || "video").replace(/\.[^.]+$/, "");
    const label = FRAMES.find((frame) => frame.key === kind)?.label.replace("导出", "") || "帧";
    emit("frame", { blob, name: `${base}_${label}.png` });
  } catch {
    // 截图失败由父级统一提示
    emit("frame", { error: true });
  } finally {
    exporting.value = false;
  }
}

// 右侧工具栏（全屏 / 截帧按钮）通过 ref 调用
// 回到适应窗口的 100%
function resetView() {
  zoom.value = 1;
  pan.value = { x: 0, y: 0 };
  compareRef.value?.reset();
}

defineExpose({
  fullscreen,
  exporting,
  toggleFullscreen,
  exportFrame,
  canUndoEdit,
  canRedoEdit,
  undoEdit,
  redoEdit,
  clearEdit,
  exportEdit,
  resetView,
  maskVisible,
  maskInverted,
  hasMask,
  toggleMaskVisibility,
  invertMask,
});
</script>

<style scoped>
.preview-stage {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  border-radius: 12px;
  background: var(--c-surface);
  user-select: none;
}

/* 吸管模式：十字光标提示「点哪取哪」 */
.preview-stage.is-pick {
  cursor: crosshair;
}

.preview-stage.is-pannable {
  cursor: grab;
}

/* 视频 + 缩略条：给底部预留缩略条高度，竖屏视频的控制条不会被挡住 */
.preview-stage.has-strip {
  box-sizing: border-box;
  padding-bottom: 78px;
}

/* 全屏预览的视频：和缩略条同层绝对定位，舞台的 padding 管不到它。
   竖屏视频顶满全屏高度时，浏览器原生控制条会贴到屏幕最底边，
   和缩略条/系统手势区打架点不到。把视频往上提到缩略条上方，
   控制条完整露出，和小面板的留底逻辑保持一致 */
.preview-stage.is-fullscreen.has-strip video {
  max-height: calc(100% - 114px);
}

.preview-stage img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  transform-origin: center center;
  will-change: transform;
}

/* 编辑笔迹层：位置和大小由 JS 同步到图片的显示区域 */
.paint-layer {
  position: absolute;
  z-index: 2;
  cursor: crosshair;
  touch-action: none;
}

.paint-layer.is-hand {
  cursor: grab;
}

/* 蒙板层：只有蒙板模式才接收指针事件，红色浓度已落在像素里 */
.mask-layer {
  z-index: 3;
  pointer-events: none;
}


.mask-layer.is-active {
  pointer-events: auto;
}

.mask-layer.is-invisible {
  opacity: 0;
}

.paint-layer.is-mask {
  pointer-events: none;
}

.paint-layer.is-hand:active {
  cursor: grabbing;
}

/* 画笔光标：只标出笔刷范围，不接收指针事件 */
.brush-ring {
  position: absolute;
  z-index: 4;
  transform: translate(-50%, -50%);
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.9);
  box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.55);
  pointer-events: none;
}

.brush-ring.is-eraser {
  border-style: dashed;
}

.brush-ring.is-mask {
  border-color: #ff6b60;
  box-shadow:
    0 0 0 1px rgba(0, 0, 0, 0.5),
    0 0 10px rgba(255, 59, 48, 0.35);
}

/* 蒙板 + 橡皮：虚线圈要压住蒙板红的实线圈，否则两种工具看起来一样 */
.brush-ring.is-mask.is-eraser {
  border-style: dashed;
  box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.5);
}

.preview-stage > img {
  background-color: var(--c-surface);
  background-image:
    linear-gradient(45deg, rgba(255, 255, 255, 0.12) 25%, transparent 25%, transparent 75%, rgba(255, 255, 255, 0.12) 75%),
    linear-gradient(45deg, rgba(255, 255, 255, 0.12) 25%, transparent 25%, transparent 75%, rgba(255, 255, 255, 0.12) 75%);
  background-size: 16px 16px;
  background-position: 0 0, 8px 8px;
}

.preview-stage video {
  max-width: 100%;
  max-height: 100%;
}

.preview-empty {
  color: var(--c-muted);
  font-size: 13px;
}

/* 文本产物：可选中复制、可滚动的全文块 */
.preview-text {
  box-sizing: border-box;
  width: min(760px, 100%);
  max-height: 100%;
  padding: 28px 32px;
  border: 1px solid var(--c-line);
  border-radius: 14px;
  background: var(--c-input-bg);
  color: var(--c-text);
  font-size: 14px;
  line-height: 1.9;
  text-align: left;
  white-space: pre-wrap;
  word-break: break-word;
  overflow: auto;
  user-select: text;
}

.preview-stage.is-fullscreen {
  position: fixed;
  inset: 0;
  z-index: 2600;
  padding: 24px;
  border-radius: 0;
  background: var(--c-surface);
}

/* 全屏预览：右上角退出按钮 */
.preview-exit {
  position: absolute;
  top: 16px;
  right: 16px;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border: 1px solid var(--c-border-strong);
  border-radius: 50%;
  background: color-mix(in srgb, var(--c-surface) 86%, transparent);
  color: var(--c-text);
  cursor: pointer;
}

.preview-exit:hover {
  color: var(--c-accent);
  border-color: var(--c-accent);
}

/* 全屏时右上角多了退出按钮：对比的「当前」标签往左让开，别被圆按钮压住。
   对比视图的标签是钉在面板最右的，正好和这个按钮同一个角 */
.preview-stage.is-fullscreen :deep(.cmp-tag.is-right) {
  right: 58px;
}

/* 底部悬浮素材条 */
.preview-strip {
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 8px;
  display: flex;
  gap: 6px;
  padding: 6px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--c-surface) 88%, transparent);
  overflow-x: auto;
}

.preview-thumb {
  position: relative;
  flex: 0 0 auto;
  width: 56px;
  height: 56px;
  padding: 0;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: var(--c-surface-2);
  overflow: hidden;
  cursor: pointer;
}

.preview-thumb.is-active {
  border-color: var(--accent-yellow);
}

.preview-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  pointer-events: none;
}

.thumb-badge {
  position: absolute;
  right: 3px;
  bottom: 2px;
  font-size: 9px;
  line-height: 1;
  color: #fff;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.8);
}

.thumb-kind {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  color: var(--c-muted);
  font-size: 11px;
}
</style>
