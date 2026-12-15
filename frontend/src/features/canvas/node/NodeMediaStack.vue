<template>
  <!-- 媒体预览：只显示本节点自己的素材；上游媒体只在面板里展示 -->
  <div v-if="!culled && items.length" class="node-media">
    <div class="media-stack">
      <div
        v-for="(item, i) in items"
        :key="item.id"
        class="media-stack-card"
        :class="{ 'is-active': i === index }"
        :style="cardStyle(i)"
        :title="item.name"
        @mousedown="onCardMouseDown($event, i)"
        @click="$emit('select', i)"
        @dblclick.stop="$emit('open-preview', i)"
      >
        <!-- 视频不拦截 mousedown，整块区域仍可拖动节点；控制条按钮单独阻止冒泡 -->
        <VideoPlayer v-if="item.kind === 'video' && i === index" :src="item.url" />
        <!-- 非当前视频只显示封面缩略图，避免几十个节点同时请求原片 -->
        <!-- 缩略图还没生成时用占位块，不能把视频地址塞进 <img>（会显示成裂图） -->
        <template v-else-if="item.kind === 'video'">
          <img
            v-if="videoThumb(item)"
            :src="videoThumb(item)"
            class="media-thumb"
            :alt="item.name"
            draggable="false"
            loading="lazy"
            decoding="async"
            @error="$emit('thumb-error', item)"
            @dragstart.prevent
          />
          <div v-else class="media-thumb is-placeholder">
            <span class="media-placeholder-icon">▶</span>
          </div>
        </template>
        <audio
          v-else-if="item.kind === 'audio' && i === index"
          :src="item.url"
          class="media-audio"
          controls
        />
        <AudioThumb v-else-if="item.kind === 'audio'" :name="item.name" />
        <img
          v-else
          :src="cardSrc(item)"
          :alt="item.name"
          draggable="false"
          loading="lazy"
          decoding="async"
          @error="$emit('thumb-error', item)"
          @dragstart.prevent
        />
        <span v-if="item.kind === 'video' && i !== index" class="card-play">▶</span>
        <!-- 上传过程不在素材上做任何提示，只在失败时给个可点击的重试 -->
        <button
          v-if="item.error"
          class="card-upload is-error"
          type="button"
          :title="`${item.error}，点击重试`"
          @pointerdown.stop
          @mousedown.stop
          @click.stop="$emit('retry', item)"
        >
          {{ item.error }} · 重试
        </button>
        <!-- 每张素材右上角的删除按钮 -->
        <button
          class="card-delete"
          type="button"
          title="删除这张素材"
          @pointerdown.stop
          @mousedown.stop
          @click.stop="$emit('remove', i)"
        >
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
    <div v-if="items.length > 1" class="media-dots">
      <span
        v-for="(item, i) in items"
        :key="item.id"
        class="media-dot"
        :class="{ 'is-active': i === index }"
      />
    </div>
  </div>
</template>

<script setup>
import VideoPlayer from "./VideoPlayer.vue";
import AudioThumb from "../../../shared/media/AudioThumb.vue";

const props = defineProps({
  items: { type: Array, default: () => [] },
  index: { type: Number, default: 0 },
  culled: { type: Boolean, default: false },
  // 以下三个是父节点的纯函数：堆叠定位 / 视频封面 / 图片高清地址
  cardStyle: { type: Function, required: true },
  videoThumb: { type: Function, required: true },
  cardSrc: { type: Function, required: true },
});

const emit = defineEmits(["select", "open-preview", "thumb-error", "retry", "remove"]);

// 点非当前卡片只用于切换，不触发节点拖动
function onCardMouseDown(event, i) {
  if (i !== props.index) event.stopPropagation();
}
</script>

<style scoped>
/* 媒体预览区：堆叠卡片 */
.node-media {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
}
.media-stack {
  position: absolute;
  inset: 0;
  overflow: hidden;
  border-radius: 14px;
}
.media-stack-card {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 50%;
  width: 84%;
  overflow: hidden;
  border: 1px solid var(--c-line);
  border-radius: 14px;
  background: var(--c-input-bg);
  box-shadow: 0 10px 24px var(--c-shadow);
  cursor: pointer;
  transition: transform 0.3s cubic-bezier(0.2, 0.8, 0.2, 1), opacity 0.3s ease;
}
/* will-change 只给当前卡片：几百张卡片各自提升成合成层会吃掉大量显存 */
.media-stack-card.is-active {
  border-color: transparent;
  will-change: transform;
}
/* 素材卡片按内容区大小自适应，用 cover 铺满卡片；单个素材时卡片比例已经
   按图片算过，不会裁切，多张不同比例时宁可轻微裁切也不留白 */
.media-stack-card img,
.media-stack-card video {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: cover;
  pointer-events: none;
}
/* 带蒙板的图片：透明区域透出棋盘格 */
.media-stack-card img {
  background-color: var(--c-input-bg);
  background-image:
    linear-gradient(45deg, rgba(255, 255, 255, 0.14) 25%, transparent 25%, transparent 75%, rgba(255, 255, 255, 0.14) 75%),
    linear-gradient(45deg, rgba(255, 255, 255, 0.14) 25%, transparent 25%, transparent 75%, rgba(255, 255, 255, 0.14) 75%);
  background-size: 12px 12px;
  background-position: 0 0, 6px 6px;
}
/* 视频封面还没生成时的占位块（避免把视频地址塞进 img 显示成裂图） */
.media-thumb.is-placeholder {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, var(--c-surface-3), var(--c-surface-2));
  pointer-events: none;
}
.media-placeholder-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: color-mix(in srgb, var(--c-text) 8%, transparent);
  color: var(--c-muted);
  font-size: 12px;
}
/* 非当前视频卡片的播放角标（只显示封面缩略图） */
.card-play {
  position: absolute;
  right: 8px;
  bottom: 8px;
  z-index: 2;
  padding: 1px 6px;
  border-radius: 6px;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  font-size: 10px;
  line-height: 16px;
  pointer-events: none;
}
/* 每张素材右上角的删除按钮 */
.card-delete {
  position: absolute;
  top: 6px;
  right: 6px;
  z-index: 3;
  width: 22px;
  height: 22px;
  padding: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid rgba(255, 255, 255, 0.35);
  border-radius: 50%;
  background: rgba(15, 15, 20, 0.72);
  color: #fff;
  cursor: pointer;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.12s ease, color 0.12s ease, border-color 0.12s ease;
}
.media-stack-card:hover .card-delete {
  opacity: 1;
  pointer-events: all;
}
.card-delete:hover {
  color: var(--c-danger);
  border-color: var(--c-danger);
}
/* 上传状态 / 失败重试：盖在卡片底部，不挡拖动和删除按钮 */
.card-upload {
  position: absolute;
  left: 6px;
  right: 6px;
  bottom: 6px;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 18px;
  padding: 2px 6px;
  border: 0;
  border-radius: 6px;
  background: rgba(12, 12, 16, 0.72);
  color: #fff;
  font-size: 10px;
  line-height: 14px;
  text-align: center;
  cursor: default;
}
.card-upload.is-error {
  color: #ff9b9b;
  cursor: pointer;
}
.card-upload.is-error:hover {
  background: rgba(120, 30, 30, 0.72);
}
/* 底部圆点指示 */
.media-dots {
  position: absolute;
  left: 50%;
  bottom: 8px;
  z-index: 12;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 3px 6px;
  border-radius: 999px;
  background: rgba(12, 12, 16, 0.55);
  pointer-events: none;
}
.media-dot {
  width: 4px;
  height: 4px;
  border-radius: 999px;
  background: rgba(230, 230, 234, 0.45);
  transition: width 0.2s ease, background 0.2s ease;
}
.media-dot.is-active {
  width: 10px;
  background: var(--c-accent);
}
/* 音频控制条的高度由浏览器决定，卡片是块布局会贴顶，这里让它垂直居中 */
.media-audio {
  position: absolute;
  top: 50%;
  left: 0;
  width: 100%;
  transform: translateY(-50%);
}
</style>
