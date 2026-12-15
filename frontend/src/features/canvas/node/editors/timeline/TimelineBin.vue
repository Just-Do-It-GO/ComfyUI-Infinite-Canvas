<template>
  <!-- 素材暂存池 -->
  <div
    class="tl-bin nodrag"
    :class="{ 'is-drop': dropHot || hot }"
    @dragover.prevent="hot = true"
    @dragleave="onDragLeave"
    @drop="hot = false"
  >
    <div class="tl-bin-scroll">
      <div
        v-for="item in items"
        :key="item.id"
        class="tl-bin-item"
        :class="{ 'is-input': !isOwn(item) }"
        :title="`${item.name}（拖到轨道，或双击加到播放头）`"
        @pointerdown="startDrag(item, $event)"
        @dblclick="$emit('add', item)"
        @mouseenter="openPreview($event, item)"
        @mouseleave="closePreview"
      >
        <img
          v-if="thumbOf(item)"
          :src="thumbOf(item)"
          alt=""
          draggable="false"
          loading="lazy"
          decoding="async"
        />
        <!-- 上传中 / 音频等还没有可用封面时给文字占位，避免 <img> 闪出裂图图标。
             音频带上截断的文件名，只看缩略图也能认出是哪个文件 -->
        <AudioThumb v-else-if="item.kind === 'audio'" :name="item.name" />
        <span v-else class="tl-bin-audio">
          {{ item.pending ? "上传中" : item.kind === "video" ? "视频" : "素材" }}
        </span>
        <span v-if="item.kind !== 'audio'" class="tl-bin-kind">{{ labelOf(item.kind) }}</span>
        <span v-if="item.pending" class="tl-bin-dur">上传中…</span>
        <span v-else-if="durationOf(item)" class="tl-bin-dur">
          {{ formatTimecode(durationOf(item), fps) }}
        </span>
        <!-- 自身素材右上角可删；上游连进来的只读，左上角标一个小圆点 -->
        <button
          v-if="isOwn(item)"
          class="tl-bin-delete"
          type="button"
          title="从暂存区删除"
          @pointerdown.stop
          @mousedown.stop
          @click.stop="remove(item)"
        >
          <svg viewBox="0 0 24 24" width="10" height="10" aria-hidden="true">
            <path
              d="M6 6l12 12M18 6L6 18"
              fill="none"
              stroke="currentColor"
              stroke-width="2.5"
              stroke-linecap="round"
            />
          </svg>
        </button>
        <span v-else class="tl-bin-flag" title="上游素材" />
      </div>
      <button class="tl-bin-add" type="button" title="上传图片 / 视频 / 音频" @click="pickFiles">
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
          <path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
        </svg>
      </button>
      <span v-if="!items.length" class="tl-bin-empty">上游素材会自动出现在这里，也可以直接拖文件进来</span>
    </div>
    <input ref="fileEl" type="file" accept="image/*,video/*,audio/*" multiple hidden @change="onFilesPicked" />
  </div>

  <!-- 拖拽影子 -->
  <Teleport to="body">
    <div
      v-if="ghost"
      class="tl-ghost"
      :style="{ left: `${ghost.x}px`, top: `${ghost.y}px` }"
    >
      <img v-if="thumbOf(ghost.item)" :src="thumbOf(ghost.item)" alt="" />
      <span v-else>{{ ghost.item.kind === "audio" ? "音频" : ghost.item.kind === "video" ? "视频" : "素材" }}</span>
    </div>
  </Teleport>

  <!-- 素材气泡预览：和节点上的素材气泡一致，悬停素材池时出现在旁边 -->
  <Teleport to="body">
    <div
      v-if="preview"
      class="tl-bubble"
      :style="{
        left: `${preview.x}px`,
        top: `${preview.y}px`,
        width: preview.ready ? `${preview.width}px` : 'auto',
        height: preview.ready ? `${preview.height}px` : 'auto',
        visibility: preview.ready ? 'visible' : 'hidden',
      }"
    >
      <video
        v-if="preview.kind === 'video'"
        :src="preview.src"
        :poster="preview.poster"
        autoplay
        muted
        loop
        playsinline
        @loadedmetadata="fitPreview"
      />
      <img
        v-else
        :src="preview.src"
        alt=""
        @load="fitPreview"
        @error="closePreview"
      />
      <span v-if="preview.name" class="tl-bubble-name">{{ preview.name }}</span>
    </div>
  </Teleport>
</template>

<script setup>
import { onBeforeUnmount, ref } from "vue";
import { formatTimecode } from "../../../utils/timeline.js";
import AudioThumb from "../../../../../shared/media/AudioThumb.vue";

const props = defineProps({
  items: { type: Array, default: () => [] },
  fps: { type: Number, default: 30 },
  // 以下三个都是父级的纯函数：判断是否自身素材 / 取封面 / 取类型名
  isOwn: { type: Function, required: true },
  thumbOf: { type: Function, required: true },
  labelOf: { type: Function, required: true },
  // 素材时长（秒），没探测出来时为 0
  durationOf: { type: Function, required: true },
  // 指针拖拽停在暂存区上时点亮（原生拖放 / Shift 手势共用）
  dropHot: { type: Boolean, default: false },
});

// 拖拽的落点判断在父级：这里只负责影子跟随，并把坐标交出去
const emit = defineEmits(["add", "remove", "files", "drag-start", "drag-move", "drag-end"]);

const fileEl = ref(null);
const ghost = ref(null);
// 原生拖放（资产库 / 系统文件）停在暂存区上时点亮；Shift 手势走 dropHot
const hot = ref(false);

function onDragLeave(event) {
  if (event.currentTarget?.contains?.(event.relatedTarget)) return;
  hot.value = false;
}

const PREVIEW_MAX_W = 360;
const PREVIEW_MAX_H = 520;
const preview = ref(null);
let previewTimer = 0;

function pickFiles() {
  fileEl.value?.click();
}

function onFilesPicked(event) {
  const files = Array.from(event.target.files || []);
  event.target.value = "";
  if (files.length) emit("files", files);
}

function remove(item) {
  closePreview();
  emit("remove", item);
}

function startDrag(item, event) {
  if (event.button !== 0) return;
  event.preventDefault();
  closePreview();
  ghost.value = { item, x: event.clientX, y: event.clientY };
  emit("drag-start", item);
  const move = (moveEvent) => {
    ghost.value = { item, x: moveEvent.clientX, y: moveEvent.clientY };
    emit("drag-move", item, moveEvent);
  };
  const up = (upEvent) => {
    window.removeEventListener("pointermove", move);
    ghost.value = null;
    emit("drag-end", item, upEvent);
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up, { once: true });
}

function openPreview(event, item) {
  clearTimeout(previewTimer);
  if (!item || item.kind === "audio") return;
  // 视频直接用原片地址，气泡里静音自动播放；图片用缩略图
  const src = item.kind === "video" ? item.url || "" : props.thumbOf(item);
  if (!src) return;
  const rect = event.currentTarget.getBoundingClientRect();
  previewTimer = setTimeout(() => {
    preview.value = {
      kind: item.kind,
      src,
      poster: item.thumbUrl || "",
      name: item.name || "",
      x: 0,
      y: 0,
      width: PREVIEW_MAX_W,
      height: PREVIEW_MAX_W,
      ready: false,
      anchor: { left: rect.left, right: rect.right, top: rect.top, height: rect.height },
    };
  }, 220);
}

// 媒体就绪后按真实宽高比定气泡尺寸：最长边 360、最高 520
function fitPreview(event) {
  const card = preview.value;
  const el = event.currentTarget;
  if (!card || !el) return;
  const width = el.videoWidth || el.naturalWidth || 0;
  const height = el.videoHeight || el.naturalHeight || 0;
  if (!width || !height) return;
  const scale = Math.min(1, PREVIEW_MAX_W / width, PREVIEW_MAX_H / height);
  placePreview(Math.round(width * scale), Math.round(height * scale));
}

// 优先放右侧，放不下翻到左侧，再夹在视口内；高度按素材比例，上限 520
function placePreview(width, height) {
  const anchor = preview.value?.anchor;
  if (!anchor) return;
  const gap = 12;
  const maxTop = window.innerHeight - height - 8;
  let x = anchor.right + gap;
  if (x + width > window.innerWidth - 8) x = anchor.left - width - gap;
  x = Math.max(8, Math.min(x, window.innerWidth - width - 8));
  const y = Math.max(8, Math.min(anchor.top + anchor.height / 2 - height / 2, maxTop));
  preview.value = { ...preview.value, x, y, width, height, ready: true };
}

function closePreview() {
  clearTimeout(previewTimer);
  preview.value = null;
}

onBeforeUnmount(() => {
  clearTimeout(previewTimer);
  ghost.value = null;
});
</script>

<style scoped>
/* ---------------------------------------------------------------- 素材池 */
.tl-bin {
  flex: 0 0 auto;
  height: 62px;
  padding: 4px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-surface-2);
  overflow: hidden;
}

/* 拖拽进入暂存区：和预处理节点的暂存池同一套高亮 */
.tl-bin.is-drop {
  border-color: var(--c-accent);
  background: var(--c-accent-weak);
}

.tl-bin-scroll {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 100%;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
  overscroll-behavior: contain;
}

.tl-bin-scroll::-webkit-scrollbar {
  display: none;
}

.tl-bin-item {
  position: relative;
  flex: 0 0 auto;
  width: 84px;
  height: 52px;
  border: 1px solid var(--c-line);
  border-radius: 7px;
  background: var(--c-surface-3);
  overflow: hidden;
  cursor: grab;
}

.tl-bin-item:active {
  cursor: grabbing;
}

.tl-bin-item img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  pointer-events: none;
}

.tl-bin-audio {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  color: var(--c-muted);
  font-size: 10px;
  pointer-events: none;
}

.tl-bin-kind {
  position: absolute;
  left: 3px;
  top: 3px;
  padding: 0 3px;
  border-radius: 3px;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  font-size: 9px;
  line-height: 13px;
  pointer-events: none;
}

.tl-bin-dur {
  position: absolute;
  right: 3px;
  bottom: 2px;
  color: #fff;
  font-size: 9px;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.8);
  pointer-events: none;
}

/* 自身素材右上角删除按钮：和普通节点的素材条一致，常驻的圆形小按钮 */
.tl-bin-delete {
  position: absolute;
  top: 2px;
  right: 2px;
  z-index: 2;
  width: 16px;
  height: 16px;
  padding: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 50%;
  background: rgba(15, 15, 20, 0.78);
  color: var(--c-text);
  opacity: 0.85;
  cursor: pointer;
  transition: opacity 0.12s ease, color 0.12s ease, background 0.12s ease;
}

.tl-bin-item:hover .tl-bin-delete {
  opacity: 1;
}

.tl-bin-delete:hover {
  background: rgba(255, 107, 107, 0.85);
  color: #fff;
}

/* 上游素材：左上角亮色小圆点，类型标签往右让位 */
.tl-bin-flag {
  position: absolute;
  top: 4px;
  left: 4px;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--c-accent);
  opacity: 0.85;
  pointer-events: none;
}

.tl-bin-item.is-input .tl-bin-kind {
  left: 12px;
}

.tl-bin-add {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 36px;
  height: 52px;
  border: 1px dashed var(--c-line);
  border-radius: 7px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
}

.tl-bin-add:hover {
  color: var(--c-text);
  border-color: var(--c-muted);
}

.tl-bin-empty {
  color: var(--c-muted-2);
  font-size: 10px;
  white-space: nowrap;
  padding-left: 4px;
}

/* ---------------------------------------------------------------- 拖拽影子 */
.tl-ghost {
  position: fixed;
  z-index: 4000;
  width: 84px;
  height: 52px;
  margin-left: -42px;
  margin-top: -26px;
  border-radius: 7px;
  border: 1px solid var(--accent-yellow);
  background: var(--c-surface-3);
  overflow: hidden;
  pointer-events: none;
  box-shadow: 0 6px 18px var(--c-shadow);
}

.tl-ghost img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.tl-ghost span {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  color: var(--c-text);
  font-size: 10px;
}

/* 素材气泡预览：与节点上的素材气泡同款 */
.tl-bubble {
  position: fixed;
  z-index: 3500;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: var(--c-panel);
  box-shadow: 0 18px 40px var(--c-shadow);
  pointer-events: none;
  overflow: hidden;
}

.tl-bubble img,
.tl-bubble video {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.tl-bubble-name {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 6px 8px;
  background: linear-gradient(transparent, rgba(0, 0, 0, 0.6));
  color: #fff;
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
