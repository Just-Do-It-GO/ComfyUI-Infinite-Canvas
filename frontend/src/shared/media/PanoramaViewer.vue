<template>
  <!-- 全景查看：等距柱状图（2:1）用透视投影渲染到 canvas。
       拖动 = 转视角，滚轮 = 缩放（改 FOV）。 -->
  <div
    ref="stageEl"
    class="panorama-stage"
    :class="{ 'is-dragging': dragging }"
    @pointerdown="onDown"
    @pointermove="onMove"
    @pointerup="onUp"
    @pointercancel="onUp"
    @wheel.prevent="onWheel"
    @contextmenu.prevent
  >
    <canvas ref="cv" class="panorama-cv" />
    <div v-if="loading" class="panorama-loading">加载中…</div>
    <div v-else-if="failed" class="panorama-error">全景图加载失败</div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps({
  // 素材项：{ url, name, kind }
  item: { type: Object, default: null },
  // 视窗比例：'1:1' | '4:3' | '3:4' | '16:9' | '9:16'
  aspect: { type: String, default: "16:9" },
});

const emit = defineEmits(["ready", "error"]);

const stageEl = ref(null);
const cv = ref(null);
const loading = ref(true);
const failed = ref(false);
const dragging = ref(false);

// 视角状态：yaw 左右（弧度），pitch 上下（弧度，夹在 ±85°），fov 竖直视场角（弧度）
let yaw = 0;
let pitch = 0;
let fov = Math.PI / 2;          // 默认 90°
const MIN_FOV = Math.PI / 6;    // 最大放大 6 倍
const MAX_FOV = Math.PI * 0.95; // 最宽（几乎看到全部）

let img = null;
let imgBitmap = null;
// 源图像素缓存：只读一次，别每帧都 getImageData
let srcData = null;
let srcW = 0;
let srcH = 0;
let ctx = null;
let dpr = 1;
let rafId = 0;

// 把 aspect 字符串换成数值宽高比（这是镜头画面的比例，不是原图比例）
function aspectRatio() {
  const a = String(props.aspect || "16:9");
  const m = a.match(/^(\d+):(\d+)$/);
  return m ? Number(m[1]) / Number(m[2]) : 16 / 9;
}

// 画布尺寸跟容器走，但要按 aspect 约束（居中留边）
function resize() {
  const el = stageEl.value;
  const canvas = cv.value;
  if (!el || !canvas) return;
  const rect = el.getBoundingClientRect();
  dpr = Math.min(2, window.devicePixelRatio || 1);
  const cw = Math.max(2, rect.width);
  const ch = Math.max(2, rect.height);
  // 目标宽高比（0 = 自由，铺满）
  const want = aspectRatio();
  let cw2 = cw;
  let ch2 = ch;
  if (want > 0) {
    if (cw / ch > want) {
      // 容器更宽 → 按高度算宽
      cw2 = ch * want;
    } else {
      ch2 = cw / want;
    }
  }
  // 居中
  const left = Math.round((cw - cw2) / 2);
  const top = Math.round((ch - ch2) / 2);
  const w = Math.max(2, Math.round(cw2 * dpr));
  const h = Math.max(2, Math.round(ch2 * dpr));
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  // 用 CSS 定位居中
  canvas.style.width = `${Math.round(cw2)}px`;
  canvas.style.height = `${Math.round(ch2)}px`;
  canvas.style.position = "absolute";
  canvas.style.left = `${left}px`;
  canvas.style.top = `${top}px`;
}

// 透视投影：把等距柱状图渲染到当前视角的平面。
// 逐像素反查（每个屏幕像素 → 视线方向 → 经纬度 → 源图像素）。
// 用 ImageData 直接写，避免 fillRect 逐列造成的接缝/锯齿。
function render() {
  if (!ctx || !img) return;
  const canvas = cv.value;
  if (!canvas) return;
  const W = canvas.width;
  const H = canvas.height;
  const imageData = ctx.createImageData(W, H);
  const out = imageData.data;
  const sw = srcW;
  const sh = srcH;
  const sdata = srcData;
  if (!sdata) return;

  const tanHalf = Math.tan(fov / 2);
  const aspect = W / H;
  const cy = Math.cos(yaw), sy = Math.sin(yaw);
  const cp = Math.cos(pitch), sp = Math.sin(pitch);

  for (let y = 0; y < H; y += 1) {
    // 屏幕 y：-1（顶）→ 1（底）
    const ndcY = 1 - (2 * (y + 0.5)) / H;
    const dirY0 = ndcY * tanHalf;
    for (let x = 0; x < W; x += 1) {
      const ndcX = (2 * (x + 0.5)) / W - 1;
      const dirX0 = ndcX * tanHalf * aspect;
      // 相机空间的视线方向
      let dx = dirX0;
      let dy = dirY0;
      let dz = 1;
      // 先绕 X 轴（pitch），再绕 Y 轴（yaw）
      // pitch: 往上看
      const dy2 = dy * cp - dz * sp;
      const dz2 = dy * sp + dz * cp;
      // yaw: 往右看
      const dx2 = dx * cy + dz2 * sy;
      const dz3 = -dx * sy + dz2 * cy;
      // 归一化
      const len = Math.hypot(dx2, dy2, dz3) || 1;
      const nx = dx2 / len;
      const ny = dy2 / len;
      const nz = dz3 / len;

      // 经纬度
      const lon = Math.atan2(nx, nz);            // -π..π
      const lat = Math.asin(Math.max(-1, Math.min(1, ny)));   // -π/2..π/2

      // 映射到源图（等距柱状图：u 水平，v 垂直）
      const u = ((lon / (Math.PI * 2)) + 0.5);
      const v = (0.5 - lat / Math.PI);
      // 双线性插值采样：最近邻在放大（FOV 小）时是块状模糊
      const fx = Math.min(sw - 1, Math.max(0, u * (sw - 1)));
      const fy = Math.min(sh - 1, Math.max(0, v * (sh - 1)));
      const x0 = Math.floor(fx);
      const y0 = Math.floor(fy);
      const x1 = Math.min(sw - 1, x0 + 1);
      const y1 = Math.min(sh - 1, y0 + 1);
      const tx = fx - x0;
      const ty = fy - y0;
      const i00 = (y0 * sw + x0) * 4;
      const i10 = (y0 * sw + x1) * 4;
      const i01 = (y1 * sw + x0) * 4;
      const i11 = (y1 * sw + x1) * 4;
      const di = (y * W + x) * 4;
      for (let c = 0; c < 4; c += 1) {
        const top = sdata[i00 + c] * (1 - tx) + sdata[i10 + c] * tx;
        const bot = sdata[i01 + c] * (1 - tx) + sdata[i11 + c] * tx;
        out[di + c] = Math.round(top * (1 - ty) + bot * ty);
      }
    }
  }
  ctx.putImageData(imageData, 0, 0);
}

function scheduleRender() {
  if (rafId) return;
  rafId = requestAnimationFrame(() => {
    rafId = 0;
    render();
  });
}

// 拖动平移：每像素转多少角度和 fov 相关（广角时转得快一点）
let lastX = 0;
let lastY = 0;
function onDown(event) {
  if (event.button !== 0 && event.button !== 1) return;
  dragging.value = true;
  lastX = event.clientX;
  lastY = event.clientY;
  stageEl.value?.setPointerCapture?.(event.pointerId);
}
function onMove(event) {
  if (!dragging.value) return;
  const rect = stageEl.value?.getBoundingClientRect();
  const w = rect?.width || 800;
  const degPerPx = (fov * 180) / Math.PI / w;
  yaw -= (event.clientX - lastX) * (degPerPx * Math.PI / 180) * 1.6;
  pitch += (event.clientY - lastY) * (degPerPx * Math.PI / 180) * 1.6;
  pitch = Math.max(-Math.PI * 0.47, Math.min(Math.PI * 0.47, pitch));
  lastX = event.clientX;
  lastY = event.clientY;
  scheduleRender();
}
function onUp(event) {
  if (!dragging.value) return;
  dragging.value = false;
  stageEl.value?.releasePointerCapture?.(event.pointerId);
}

function onWheel(event) {
  // 滚轮往上是放大（fov 变小）
  const delta = event.deltaY > 0 ? 1.12 : 1 / 1.12;
  fov = Math.max(MIN_FOV, Math.min(MAX_FOV, fov * delta));
  scheduleRender();
}

// 导出当前视角：把当前 canvas 画面导出成 PNG
function exportView() {
  if (!cv.value) return null;
  return new Promise((resolve) => {
    cv.value.toBlob((blob) => resolve(blob), "image/png");
  });
}

function resetView() {
  yaw = 0;
  pitch = 0;
  fov = Math.PI / 2;
  scheduleRender();
}

async function load() {
  loading.value = true;
  failed.value = false;
  img = null;
  const url = props.item?.url;
  if (!url) { loading.value = false; failed.value = true; emit("error"); return; }
  try {
    // 用 fetch → blob → createImageBitmap，避免跨域 canvas 污染
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const blob = await resp.blob();
    imgBitmap = await createImageBitmap(blob);
    img = imgBitmap;
    // 源图像素只读一次（getImageData 很贵，之前每帧都在读）
    const sc = document.createElement("canvas");
    sc.width = imgBitmap.width;
    sc.height = imgBitmap.height;
    const sctx = sc.getContext("2d");
    sctx.drawImage(imgBitmap, 0, 0);
    srcData = sctx.getImageData(0, 0, imgBitmap.width, imgBitmap.height).data;
    srcW = imgBitmap.width;
    srcH = imgBitmap.height;
    loading.value = false;
    resize();
    ctx = cv.value?.getContext("2d", { willReadFrequently: true }) || null;
    scheduleRender();
    emit("ready");
  } catch {
    loading.value = false;
    failed.value = true;
    emit("error");
  }
}

let resizeObserver = null;
onMounted(() => {
  load();
  resizeObserver = new ResizeObserver(() => {
    resize();
    scheduleRender();
  });
  if (stageEl.value) resizeObserver.observe(stageEl.value);
});
onBeforeUnmount(() => {
  resizeObserver?.disconnect();
  if (rafId) cancelAnimationFrame(rafId);
  imgBitmap?.close?.();
});

watch(
  () => props.item?.url,
  () => load()
);

// 换比例：重新算画布尺寸并重绘
watch(
  () => props.aspect,
  () => {
    resize();
    scheduleRender();
  }
);

defineExpose({ exportView, resetView });
</script>

<style scoped>
.panorama-stage {
  position: relative;
  /* 父级 .preview-shell 是 block 布局，flex:1 不起作用；
     要撑满就得用百分比高度 */
  width: 100%;
  height: 100%;
  min-width: 0;
  min-height: 0;
  border-radius: 8px;
  overflow: hidden;
  background: #000;
  cursor: grab;
  user-select: none;
  touch-action: none;
}
.panorama-stage.is-dragging { cursor: grabbing; }
.panorama-cv {
  display: block;
  width: 100%;
  height: 100%;
}
.panorama-loading,
.panorama-error {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  color: #fff;
  font-size: 13px;
  opacity: 0.7;
}
</style>
