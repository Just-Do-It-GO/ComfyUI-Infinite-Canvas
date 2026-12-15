<template>
  <!-- 悬停素材 / 任务时的快速预览气泡：挂到 body，避免被面板的裁剪与层叠上下文切掉 -->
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
      <video
        v-if="previewCard.file.category === 'video'"
        :src="assetUrl(previewCard.file)"
        autoplay
        muted
        loop
        playsinline
        @loadedmetadata="fitPreview"
      />
      <img
        v-else-if="previewCard.file.category === 'photo'"
        :src="thumbUrl(previewCard.file, 640)"
        @load="fitPreview"
      />
      <div v-else class="preview-bubble-audio">音频</div>
      <span class="preview-bubble-name">{{ previewCard.file.filename }}</span>
    </div>
  </Teleport>
</template>

<script setup>
import { previewCard, fitPreview } from "./useAssetPreview.js";
import { assetUrl, thumbUrl } from "./useAssets.js";
</script>

<style scoped>
/* 悬停预览气泡（Teleport 到 body）
   底色半透明 + 磨砂，和节点素材条的预览气泡一致；
   关掉毛玻璃的主题在各自覆盖层里把底色改回不透明 */
.preview-bubble {
  position: fixed;
  z-index: 40;
  overflow: hidden;
  border: 1px solid var(--c-line-strong);
  border-radius: 14px;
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
  /* 蒙板区域显示为棋盘格 */
  background-color: var(--c-surface-2);
  background-image:
    linear-gradient(45deg, rgba(255, 255, 255, 0.14) 25%, transparent 25%, transparent 75%, rgba(255, 255, 255, 0.14) 75%),
    linear-gradient(45deg, rgba(255, 255, 255, 0.14) 25%, transparent 25%, transparent 75%, rgba(255, 255, 255, 0.14) 75%);
  background-size: 12px 12px;
  background-position: 0 0, 6px 6px;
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
  color: #eaeaef;
  font-size: 11px;
  text-align: center;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: linear-gradient(transparent, rgba(0, 0, 0, 0.78));
}
</style>
