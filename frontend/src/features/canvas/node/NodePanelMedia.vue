<template>
        <div v-if="items.length" class="media-strip" @dragover.prevent @wheel="$emit('leave')">
          <template v-for="entry in items" :key="entry.item.id">
            <span v-if="entry.sep" class="strip-sep" />
            <div
              class="strip-item"
              :class="{
                'is-active': entry.group === 'own' && entry.i === index,
                'is-dragging': isDragging(entry),
                'is-over': isOver(entry),
              }"
              draggable="true"
              @mouseenter="$emit('hover', $event, entry)"
              @mouseleave="$emit('leave')"
              @dragstart="$emit('drag-start', $event, entry)"
              @dragover.prevent="$emit('drag-over', $event, entry)"
              @drop.prevent="$emit('drop', $event, entry)"
              @dragend="$emit('drag-end')"
              @click.stop="$emit('click', entry)"
            >
              <AudioThumb v-if="entry.item.kind === 'audio'" :name="entry.item.name" />
              <!-- 面板素材条只加载缩略图，原片留给预览和下载；
                   视频还没生成封面时用占位块，不能把视频地址塞进 <img> -->
              <template v-else-if="entry.item.kind === 'video'">
                <img
                  v-if="videoThumb(entry.item)"
                  :src="videoThumb(entry.item)"
                  :alt="entry.item.name"
                  draggable="false"
                  loading="lazy"
                  decoding="async"
                  @error="$emit('thumb-error', entry.item)"
                  @dragstart.prevent
                />
                <span v-else class="strip-thumb-placeholder">▶</span>
              </template>
              <img
                v-else
                :src="displaySrc(entry.item)"
                :alt="entry.item.name"
                draggable="false"
                loading="lazy"
                decoding="async"
                @error="$emit('thumb-error', entry.item)"
                @dragstart.prevent
              />
              <span v-if="entry.item.kind === 'video'" class="strip-badge">▶</span>
              <span v-if="entry.group === 'input'" class="strip-flag" title="上游媒体" />
              <!-- 自身素材右上角删除按钮；上游素材只读，不提供删除 -->
              <button
                v-if="entry.group === 'own' && !preview"
                class="strip-delete"
                type="button"
                title="删除这张素材"
                @pointerdown.stop
                @mousedown.stop
                @click.stop="$emit('remove', entry.i)"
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
            </div>
          </template>
        </div>
        <!-- 上游文本节点：不可编辑的展示块，运行时拼在当前提示词前面一起提交 -->
        <div v-if="upstreamPrompts.length" class="panel-upstream">
          <div
            v-for="item in upstreamPrompts"
            :key="item.id"
            class="panel-text is-upstream"
            :title="item.label"
          >
            <template v-if="item.text">{{ item.text }}</template>
            <span v-else class="panel-text-empty">未填写</span>
          </div>
        </div>

    <!-- 悬停素材条时的快速预览气泡 -->
    <Teleport to="body">
      <div
        v-if="previewCard"
        class="preview-bubble"
        :style="{
          left: `${previewCard.x}px`,
          top: `${previewCard.y}px`,
          width: previewCard.ready ? `${previewCard.width}px` : 'auto',
          height: previewCard.ready ? `${previewCard.height}px` : 'auto',
          visibility: previewCard.ready ? 'visible' : 'hidden',
        }"
      >
        <!-- 气泡只用缩略图，避免悬停时去拉原片 / 原图 -->
        <img
          v-if="previewThumb(previewCard.item)"
          :src="previewThumb(previewCard.item)"
          :alt="previewCard.item.name"
          draggable="false"
          @load="$emit('bubble-fit', $event)"
          @error="$emit('thumb-error', previewCard.item)"
        />
        <div v-else class="preview-bubble-audio">
          {{ previewCard.item.kind === "video" ? "视频" : "音频" }}
        </div>
        <span class="preview-bubble-name">{{ previewCard.item.name }}</span>
      </div>
    </Teleport>
</template>

<script setup>
import AudioThumb from "../../../shared/media/AudioThumb.vue";

defineProps({
  // 媒体条条目（上游在前、自身在后，带分组与分隔标记）
  items: { type: Array, default: () => [] },
  index: { type: Number, default: 0 },
  preview: { type: Boolean, default: false },
  previewCard: { type: Object, default: null },
  // 上游文本节点：面板里展示成只读块，运行时由父级拼进提示词
  upstreamPrompts: { type: Array, default: () => [] },
  // 以下都是父节点的纯函数：封面地址 / 展示地址 / 拖动与落点判断 / 气泡缩略图
  videoThumb: { type: Function, required: true },
  displaySrc: { type: Function, required: true },
  isDragging: { type: Function, required: true },
  isOver: { type: Function, required: true },
  previewThumb: { type: Function, required: true },
});

defineEmits(["hover", "leave", "drag-start", "drag-over", "drop", "drag-end", "click", "remove", "thumb-error", "bubble-fit"]);
</script>

<style scoped>
/* 面板里的媒体条：展示该节点全部素材，可拖动排序 */
.media-strip {
  display: flex;
  gap: 6px;
  padding: 6px;
  overflow-x: auto;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  background: var(--c-input-bg);
}
.strip-item {
  position: relative;
  flex: 0 0 auto;
  width: 60px;
  height: 60px;
  overflow: hidden;
  border: 1px solid var(--c-line);
  border-radius: 8px;
  cursor: grab;
  transition: border-color 0.15s ease, opacity 0.15s ease, transform 0.15s ease;
}
.strip-item.is-active {
  border-color: var(--c-accent);
}
.strip-item.is-dragging {
  opacity: 0.35;
}
.strip-item.is-over {
  transform: translateY(-2px);
  border-color: var(--c-accent);
}
/* 悬停缩略图时的快速预览气泡：尺寸随资源比例，资源铺满整个框 */
.preview-bubble {
  position: fixed;
  z-index: 40;
  overflow: hidden;
  border: 1px solid var(--c-line-strong);
  border-radius: 14px;
  /* 气泡浮在画布与节点内容之上：底色压成半透明 + 磨砂，
     透出背后的层次但不透出清晰的文字。关掉毛玻璃的主题（像素/蓝图/终端/
     掌机/高对比）在各自的覆盖层里把底色改回不透明，不会出现「透字」 */
  background: color-mix(in srgb, var(--c-surface) 78%, transparent);
  backdrop-filter: blur(18px) saturate(150%);
  -webkit-backdrop-filter: blur(18px) saturate(150%);
  box-shadow: 0 18px 44px var(--c-shadow);
  pointer-events: none;
}
.preview-bubble img,
.preview-bubble video {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: cover;
}
.preview-bubble-audio {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  color: var(--c-muted);
  font-size: 13px;
}
.preview-bubble-name {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 18px 10px 8px;
  overflow: hidden;
  color: #f4f4f8;
  font-size: 11px;
  text-align: center;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: linear-gradient(transparent, rgba(0, 0, 0, 0.78));
}
.strip-item img,
.strip-item video {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: cover;
  pointer-events: none;
}
/* 上游素材与自身素材之间的分隔线 */
.strip-sep {
  flex: 0 0 auto;
  width: 1px;
  align-self: stretch;
  margin: 2px;
  background: var(--c-line);
}
/* 上游素材标记 */
.strip-flag {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--c-accent);
  opacity: 0.8;
  pointer-events: none;
}
.strip-badge {
  position: absolute;
  right: 2px;
  bottom: 2px;
  padding: 0 2px;
  border-radius: 3px;
  background: rgba(0, 0, 0, 0.6);
  color: #fff;
  font-size: 8px;
  line-height: 12px;
  pointer-events: none;
}
/* 缩略图右上角的素材删除按钮 */
.strip-delete {
  position: absolute;
  top: 1px;
  right: 1px;
  z-index: 3;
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
  cursor: pointer;
  opacity: 0.85;
  transition: opacity 0.12s ease, color 0.12s ease, background 0.12s ease;
}
.strip-item:hover .strip-delete {
  opacity: 1;
}
.strip-delete:hover {
  background: rgba(255, 107, 107, 0.85);
  color: #fff;
}
/* 上游文本节点的展示块，排在自身提示词框上方；和提示词框同底色，但不可编辑 */
.panel-upstream {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 8px;
}
.panel-text-empty {
  color: var(--c-muted);
}
/* 视频封面还没生成时的占位块 */
.strip-thumb-placeholder {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  font-size: 14px;
  color: var(--c-muted);
  background: var(--c-surface-3);
}
</style>
