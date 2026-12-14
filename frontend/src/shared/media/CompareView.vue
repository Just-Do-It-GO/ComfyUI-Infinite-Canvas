<template>
  <div
    v-if="kind === 'image'"
    ref="stageEl"
    class="cmp-image"
    :class="{ 'is-overlay': mode === 'overlay', 'is-zoomed': zoom > 1 }"
    @pointerdown="startDrag"
    @wheel.prevent="onWheel"
  >
    <div class="cmp-layer">
      <img
        :src="before.url"
        :alt="before.name"
        draggable="false"
        :style="[beforeImgStyle, zoomStyle]"
        @load="onBeforeLoad"
      />
    </div>
    <div class="cmp-layer" :style="afterStyle">
      <img
        :src="after.url"
        :alt="after.name"
        draggable="false"
        :style="[afterImgStyle, zoomStyle]"
        @load="onAfterLoad"
      />
    </div>
    <span class="cmp-tag is-left">
      上游<em v-if="beforeSize" class="cmp-res">{{ sizeText(beforeSize) }}</em>
    </span>
    <span class="cmp-tag is-right">
      当前<em v-if="afterSize" class="cmp-res">{{ sizeText(afterSize) }}</em>
    </span>
    <div v-if="mode === 'split'" class="cmp-line" :style="{ left: splitX }">
      <span class="cmp-handle">
        <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">
          <path
            d="M10 7l-5 5 5 5M14 7l5 5-5 5"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
      </span>
    </div>

    <!-- 对比模式切换：分割 / 叠加；比例不一致时再给出填充 / 适配 -->
    <div class="cmp-modes" @pointerdown.stop @click.stop>
      <button
        class="cmp-mode"
        :class="{ 'is-active': mode === 'split' }"
        type="button"
        @click="mode = 'split'"
      >
        分割
      </button>
      <button
        class="cmp-mode"
        :class="{ 'is-active': mode === 'overlay' }"
        type="button"
        @click="mode = 'overlay'"
      >
        叠加
      </button>
      <template v-if="showFitToggle">
        <span class="cmp-sep" aria-hidden="true"></span>
        <button
          class="cmp-mode"
          :class="{ 'is-active': effectiveFit === 'fill' }"
          type="button"
          title="上游放大后居中裁切，与当前图严格重合"
          @click="fitMode = 'fill'"
        >
          填充
        </button>
        <button
          class="cmp-mode"
          :class="{ 'is-active': effectiveFit === 'contain' }"
          type="button"
          title="上游完整显示，居中留边，不裁切"
          @click="fitMode = 'contain'"
        >
          适配
        </button>
      </template>
    </div>
    <div v-if="mode === 'overlay'" class="cmp-opacity" @pointerdown.stop @click.stop @wheel.stop>
      <span>当前图</span>
      <input v-model.number="opacity" type="range" min="0" max="100" step="1" />
      <span class="cmp-opacity-num">{{ opacity }}%</span>
    </div>
  </div>

  <div v-else class="cmp-video" :style="{ bottom: `${bottomInset}px` }">
    <div class="cmp-side">
      <video
        ref="videoA"
        :src="before.url"
        muted
        playsinline
        preload="metadata"
        @timeupdate="onTimeA"
        @loadedmetadata="onMeta"
        @play="playing = true"
        @pause="playing = false"
        @ended="onEnded"
      />
      <span class="cmp-tag is-left">上游</span>
    </div>

    <div class="cmp-mid">
      <button class="cmp-play" type="button" :title="playing ? '同步暂停' : '同步播放'" @click="toggle">
        <svg v-if="!playing" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
          <path d="M7 4.5v15l13-7.5z" fill="currentColor" />
        </svg>
        <svg v-else viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
          <path
            d="M7 4.5v15M17 4.5v15"
            fill="none"
            stroke="currentColor"
            stroke-width="2.4"
            stroke-linecap="round"
          />
        </svg>
      </button>
      <span class="cmp-time">{{ formatTime(current) }} / {{ formatTime(duration) }}</span>
    </div>

    <div class="cmp-side">
      <video
        ref="videoB"
        :src="after.url"
        playsinline
        preload="metadata"
        @loadedmetadata="onMeta"
        @ended="onEnded"
      />
      <span class="cmp-tag is-right">当前</span>
    </div>

    <!-- 底部进度条：拖动时两路同步 seek -->
    <div class="cmp-progress" @pointerdown.stop @click.stop>
      <input
        type="range"
        min="0"
        :max="duration || 0"
        step="0.01"
        :value="current"
        :disabled="!duration"
        @input="onSeek"
      />
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { matchShortcut } from "../keyboard/keymap.js";

const props = defineProps({
  kind: { type: String, default: "image" },
  before: { type: Object, required: true },
  after: { type: Object, required: true },
  // 底部缩略条占用的高度，避免进度条被遮住
  bottomInset: { type: Number, default: 0 },
});

// ---------------- 图片：分割 / 叠加对比 ----------------
const stageEl = ref(null);
const pos = ref(50);
const mode = ref("split");
const opacity = ref(60);
let dragging = false;

// 两张图的原生分辨率：既用于标签展示，也用于确定共用的「内容框」比例
const beforeSize = ref(null);
const afterSize = ref(null);
// 预览区实际尺寸，窗口 / 全屏变化时同步更新
const stageSize = ref({ w: 0, h: 0 });
let stageObserver = null;

function onBeforeLoad(event) {
  const img = event.target;
  if (img && img.naturalWidth && img.naturalHeight) {
    beforeSize.value = { w: img.naturalWidth, h: img.naturalHeight };
  }
}

function onAfterLoad(event) {
  const img = event.target;
  if (img && img.naturalWidth && img.naturalHeight) {
    afterSize.value = { w: img.naturalWidth, h: img.naturalHeight };
  }
}

function sizeText(size) {
  return size ? `${size.w}×${size.h}` : "";
}

// 宽高比差异，0 表示完全一致
const ratioDiff = computed(() => {
  const a = afterSize.value;
  const b = beforeSize.value;
  if (!a || !b || !a.h || !b.h) return 0;
  const ra = a.w / a.h;
  const rb = b.w / b.h;
  return Math.abs(ra - rb) / Math.max(ra, rb);
});

// 对齐方式：auto = 比例接近时填充（严格重合），差异大时适配（不裁内容）
const fitMode = ref("auto");
const effectiveFit = computed(() => {
  if (fitMode.value !== "auto") return fitMode.value;
  return ratioDiff.value <= 0.02 ? "fill" : "contain";
});
// 比例一致时两种方式没有区别，不显示切换按钮
const showFitToggle = computed(
  () => !!beforeSize.value && !!afterSize.value && ratioDiff.value > 0.005
);

// 共用内容框：以当前图的宽高比 contain 进预览区。
// 两张图都按这个尺寸渲染，中心严格重合，分割线与缩放才落在同一坐标系里
const frame = computed(() => {
  const stage = stageSize.value;
  if (!stage.w || !stage.h) return null;
  const a = afterSize.value;
  // 当前图还没测到尺寸（刚换素材 / 加载失败）时先不锁定，退回普通的等比适配
  if (!a || !a.w || !a.h) return null;
  const ratio = a.w / a.h;
  let w = stage.w;
  let h = stage.w / ratio;
  if (h > stage.h) {
    h = stage.h;
    w = stage.h * ratio;
  }
  return { w: Math.max(1, w), h: Math.max(1, h) };
});

const beforeImgStyle = computed(() => {
  const f = frame.value;
  if (!f) return {};
  return {
    width: `${f.w}px`,
    height: `${f.h}px`,
    // 填充 = cover（放大后居中裁切），适配 = contain（完整显示、留边）
    objectFit: effectiveFit.value === "fill" ? "cover" : "contain",
  };
});

// 内容框比例取自当前图本身，fill 与 contain 等价，用 fill 避免 1px 黑边
const afterImgStyle = computed(() => {
  const f = frame.value;
  if (!f) return {};
  return { width: `${f.w}px`, height: `${f.h}px`, objectFit: "fill" };
});

const frameLeft = computed(() => {
  const f = frame.value;
  const stage = stageSize.value;
  if (!f || !stage.w) return 0;
  return Math.max(0, (stage.w - f.w) / 2);
});

// 分割位置按内容框宽度换算，0~100% 始终落在图片范围内
const splitX = computed(() => {
  const f = frame.value;
  if (!f) return `${pos.value}%`;
  return `${frameLeft.value + (pos.value / 100) * f.w}px`;
});

function syncStageSize() {
  if (!stageEl.value) return;
  const rect = stageEl.value.getBoundingClientRect();
  if (rect.width && rect.height) stageSize.value = { w: rect.width, h: rect.height };
}

// 缩放 / 平移：两张图用同一套变换，分割线仍在预览区坐标系里
const zoom = ref(1);
const pan = ref({ x: 0, y: 0 });
let panDrag = null;

const zoomStyle = computed(() => ({
  transform: `translate(${pan.value.x}px, ${pan.value.y}px) scale(${zoom.value})`,
}));

const afterStyle = computed(() =>
  mode.value === "overlay"
    ? { opacity: `${opacity.value}%` }
    : { clipPath: `inset(0 0 0 ${splitX.value})` }
);

// 切换对比的素材时回到 100%，并重新测量尺寸、回到自动对齐
watch(
  () => [props.before?.url, props.after?.url],
  () => {
    zoom.value = 1;
    pan.value = { x: 0, y: 0 };
    beforeSize.value = null;
    afterSize.value = null;
    fitMode.value = "auto";
  }
);

function onWheel(event) {
  if (props.kind !== "image" || !stageEl.value) return;
  const rect = stageEl.value.getBoundingClientRect();
  const cx = event.clientX - rect.left - rect.width / 2;
  const cy = event.clientY - rect.top - rect.height / 2;
  const factor = Math.exp(-event.deltaY / 600);
  const next = Math.min(8, Math.max(0.5, zoom.value * factor));
  const scale = next / zoom.value;
  pan.value = {
    x: cx - (cx - pan.value.x) * scale,
    y: cy - (cy - pan.value.y) * scale,
  };
  zoom.value = next;
  if (next <= 1) pan.value = { x: 0, y: 0 };
}

function beginPan(event) {
  panDrag = { x: event.clientX, y: event.clientY, pan: { ...pan.value } };
  window.addEventListener("pointermove", onPanMove);
  window.addEventListener("pointerup", endPan);
}

function onPanMove(event) {
  if (!panDrag) return;
  pan.value = {
    x: panDrag.pan.x + (event.clientX - panDrag.x),
    y: panDrag.pan.y + (event.clientY - panDrag.y),
  };
}

function endPan() {
  panDrag = null;
  window.removeEventListener("pointermove", onPanMove);
  window.removeEventListener("pointerup", endPan);
}

// 放大后拖动预览区是平移，分割线改用中间的圆形把手拖动
function startDrag(event) {
  if (props.kind !== "image" || !stageEl.value) return;
  const target = event.target;
  const onHandle = !!(target && target.closest && target.closest(".cmp-handle"));
  if (mode.value === "split" && (zoom.value <= 1 || onHandle)) {
    dragging = true;
    updatePos(event);
    window.addEventListener("pointermove", updatePos);
    window.addEventListener("pointerup", endDrag);
    return;
  }
  if (zoom.value > 1) beginPan(event);
}

function updatePos(event) {
  if (!dragging || !stageEl.value) return;
  const rect = stageEl.value.getBoundingClientRect();
  const f = frame.value;
  if (!f || !f.w) return;
  // 按内容框换算，拖动范围严格对应图片宽度（框外自动贴边）
  const left = (rect.width - f.w) / 2;
  const next = ((event.clientX - rect.left - left) / f.w) * 100;
  pos.value = Math.min(100, Math.max(0, next));
}

function endDrag() {
  dragging = false;
  window.removeEventListener("pointermove", updatePos);
  window.removeEventListener("pointerup", endDrag);
}

// 回到 100%（与普通预览的 resetView 一致）
function reset() {
  zoom.value = 1;
  pan.value = { x: 0, y: 0 };
}

defineExpose({ reset });

onMounted(() => {
  syncStageSize();
  if (stageEl.value && typeof ResizeObserver !== "undefined") {
    stageObserver = new ResizeObserver(syncStageSize);
    stageObserver.observe(stageEl.value);
  }
});

onBeforeUnmount(() => {
  endDrag();
  endPan();
  pauseAll();
  if (stageObserver) {
    stageObserver.disconnect();
    stageObserver = null;
  }
});

// ---------------- 视频：左右同步播放 ----------------
const videoA = ref(null);
const videoB = ref(null);
const playing = ref(false);
const current = ref(0);
const duration = ref(0);

function formatTime(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "0:00";
  const min = Math.floor(seconds / 60);
  const sec = Math.floor(seconds % 60);
  return `${min}:${String(sec).padStart(2, "0")}`;
}

function onTimeA() {
  const a = videoA.value;
  const b = videoB.value;
  if (!a) return;
  current.value = a.currentTime;
  if (Number.isFinite(a.duration)) duration.value = Math.max(duration.value, a.duration);
  // 播放中修正两路视频的进度漂移
  if (playing.value && b && Math.abs(b.currentTime - a.currentTime) > 0.3) {
    b.currentTime = a.currentTime;
  }
}

async function toggle() {
  const a = videoA.value;
  const b = videoB.value;
  if (!a || !b) return;
  if (playing.value) {
    pauseAll();
    return;
  }
  if (a.currentTime >= (a.duration || 0)) a.currentTime = 0;
  b.currentTime = a.currentTime;
  a.muted = true;
  b.muted = false;
  try {
    await Promise.all([a.play(), b.play()]);
    playing.value = true;
  } catch {
    playing.value = false;
  }
}

function pauseAll() {
  playing.value = false;
  if (videoA.value) videoA.value.pause();
  if (videoB.value) videoB.value.pause();
}

function onEnded() {
  pauseAll();
  const a = videoA.value;
  if (a && Number.isFinite(a.duration)) {
    duration.value = a.duration;
    current.value = a.duration;
  }
}

// 两路视频取较长的时长作为进度条范围
function onMeta() {
  const times = [videoA.value, videoB.value]
    .filter(Boolean)
    .map((video) => video.duration)
    .filter((time) => Number.isFinite(time));
  if (times.length) duration.value = Math.max(...times);
}

// 拖动进度条：暂停并让两路同步跳转
function seekTo(seconds) {
  if (!duration.value) return;
  const target = Math.min(Math.max(seconds, 0), duration.value);
  pauseAll();
  current.value = target;
  if (videoA.value) videoA.value.currentTime = target;
  if (videoB.value) videoB.value.currentTime = target;
}

function onSeek(event) {
  seekTo(parseFloat(event.target.value));
}

// 空格播放/暂停，左右方向键逐帧（按 30fps 估算）
const FRAME = 1 / 30;

function onKeydown(event) {
  if (props.kind !== "video") return;
  const target = event.target;
  const tag = (target && target.tagName) || "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (target && target.isContentEditable)) {
    return;
  }
  const action = matchShortcut(event, "compare");
  if (action === "compare.play") {
    event.preventDefault();
    event.stopPropagation();
    toggle();
  } else if (action === "compare.prevFrame" || action === "compare.nextFrame") {
    event.preventDefault();
    event.stopPropagation();
    seekTo(current.value + (action === "compare.nextFrame" ? FRAME : -FRAME));
  }
}

onMounted(() => window.addEventListener("keydown", onKeydown, true));
onBeforeUnmount(() => window.removeEventListener("keydown", onKeydown, true));
</script>

<style scoped>
.cmp-image {
  position: absolute;
  inset: 0;
  overflow: hidden;
  background: #0c0c10;
  cursor: ew-resize;
  touch-action: none;
  /* 下面按预览区宽度决定模式切换放哪一行：窄面板时标签会占到中间 */
  container-type: inline-size;
}

.cmp-image.is-overlay {
  cursor: default;
}

.cmp-image.is-zoomed {
  cursor: grab;
}

.cmp-layer {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
}

.cmp-layer img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  transform-origin: center center;
  will-change: transform;
  pointer-events: none;
  user-select: none;
}

.cmp-tag {
  position: absolute;
  top: 10px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 6px;
  background: rgba(0, 0, 0, 0.55);
  color: #e6e6e6;
  font-size: 11px;
  line-height: 1.4;
  pointer-events: none;
}

/* 标签里的原生分辨率：等宽数字，弱化处理，不抢主体 */
.cmp-res {
  font-style: normal;
  font-variant-numeric: tabular-nums;
  opacity: 0.62;
}

/* 上游 / 当前两个标签：钉在预览面板的最左、最右，不跟着图片内容框走。
   竖图两侧留黑边时，标签贴着图跑会挤到中间和模式切换撞在一起，
   而且换一张比例不同的图位置就变——固定贴边才稳定 */
.cmp-tag.is-left {
  left: 10px;
}

.cmp-tag.is-right {
  right: 10px;
}

.cmp-line {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 2px;
  background: var(--accent-yellow);
  transform: translateX(-1px);
  pointer-events: none;
}

.cmp-handle {
  position: absolute;
  top: 50%;
  left: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 1px solid var(--accent-yellow);
  border-radius: 50%;
  background: color-mix(in srgb, var(--c-surface) 82%, transparent);
  color: var(--c-accent);
  transform: translate(-50%, -50%);
  /* 放大后只能拖把手调整分割线，其余区域留给平移 */
  pointer-events: auto;
  cursor: ew-resize;
}

/* ---------------- 视频对比 ---------------- */
.cmp-video {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: stretch;
  background: #0c0c10;
}

.cmp-side {
  position: relative;
  flex: 1 1 0;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #000;
}

.cmp-side video {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.cmp-mid {
  flex: 0 0 64px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  background: var(--c-surface);
}

.cmp-play {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border: 1px solid color-mix(in srgb, var(--c-accent) 75%, transparent);
  border-radius: 50%;
  background: var(--c-accent-weak);
  color: var(--c-accent);
  cursor: pointer;
}

.cmp-play:hover {
  background: color-mix(in srgb, var(--c-accent) 22%, transparent);
}

.cmp-time {
  font-size: 10px;
  color: var(--c-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* ---------------- 图片对比模式切换 ---------------- */
/* 居中用 left/right + 自动外边距，不用 left:50% + translateX：
   后者在窄面板下可用宽度只剩一半，按钮文字会被挤成两行 */
.cmp-modes {
  position: absolute;
  top: 10px;
  right: 0;
  left: 0;
  z-index: 20;
  display: flex;
  gap: 2px;
  width: max-content;
  max-width: calc(100% - 20px);
  margin: 0 auto;
  padding: 2px;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: color-mix(in srgb, var(--c-surface) 92%, transparent);
}

.cmp-mode {
  padding: 3px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  font-size: 11px;
  line-height: 1.4;
  white-space: nowrap;
  cursor: pointer;
}

.cmp-mode:hover {
  color: var(--c-text);
}

.cmp-mode.is-active {
  background: var(--c-accent-weak);
  color: var(--c-accent);
}

/* 分割 / 叠加 与 填充 / 适配 之间的分隔线 */
.cmp-sep {
  width: 1px;
  align-self: stretch;
  margin: 2px 4px;
  background: var(--c-line);
}

.cmp-opacity {
  position: absolute;
  top: 44px;
  right: 0;
  left: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  gap: 8px;
  width: max-content;
  max-width: calc(100% - 20px);
  margin: 0 auto;
  padding: 5px 10px;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: color-mix(in srgb, var(--c-surface) 92%, transparent);
  color: var(--c-text);
  font-size: 11px;
}

.cmp-opacity input {
  width: 130px;
  margin: 0;
  accent-color: var(--accent-yellow);
}

.cmp-opacity-num {
  min-width: 32px;
  color: var(--c-muted);
  font-variant-numeric: tabular-nums;
  text-align: right;
}

/* 窄面板（约 430px 以下）：两个标签贴着两边之后，中间那一排会被压住。
   这时把模式切换挪到第二行，标签保住顶行——分辨率是这里最该看清的东西，
   不能被按钮挤掉 */
@container (max-width: 430px) {
  .cmp-modes {
    top: 40px;
  }

  .cmp-opacity {
    top: 74px;
  }
}

/* ---------------- 视频对比进度条 ---------------- */
.cmp-progress {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 8px;
  z-index: 20;
  display: flex;
}

.cmp-progress input {
  width: 100%;
  height: 14px;
  margin: 0;
  accent-color: var(--accent-yellow);
  cursor: pointer;
}

.cmp-progress input:disabled {
  cursor: default;
  opacity: 0.5;
}
</style>
