<template>
  <!-- 产物全屏预览：直接复用节点上的预览面板，缩放 / 拖动 / 素材条都是同一套手感。
       挂到 body，避免被面板的宽高和层叠上下文裁掉 -->
  <Teleport to="body">
    <div v-if="preview" class="ap-preview" @pointerdown.self="closePreview">
      <PreviewPane
        :key="preview.index"
        :item="preview.media[preview.index]"
        :media="preview.media"
        :index="preview.index"
        @select="preview.index = $event"
      />
      <button class="ap-preview-exit" type="button" title="关闭 (Esc)" @click="closePreview">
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
    </div>
  </Teleport>
</template>

<script setup>
import { watch } from "vue";
import { currentId } from "../useAgent.js";
import { preview, closePreview } from "../useAgentPreview.js";
// 点开产物用节点上的预览面板，缩放、拖动、素材条都是用户已经熟悉的那套
import PreviewPane from "../../../shared/media/PreviewPane.vue";

// 换会话时把预览关掉：留着看的是上一个对话的图，容易误会
watch(currentId, () => closePreview());
</script>

<style scoped>
.ap-preview {
  position: fixed;
  inset: 0;
  z-index: 2600;
  display: flex;
  padding: 24px;
  background: var(--c-surface);
}

.ap-preview :deep(.preview-stage) {
  flex: 1;
  min-width: 0;
  border-radius: 0;
  /* 底由 .ap-preview 统一刷：stage 自带一层 6% 白底，叠上去会在
     24px padding 环里显出一圈色差、中间亮一块"小一圈的矩形" */
  background: transparent;
}

/* 退出按钮：位置和样式照抄节点的 .preview-exit，用户不用重新找 */
.ap-preview-exit {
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

.ap-preview-exit:hover {
  color: var(--c-accent);
  border-color: var(--c-accent);
}
</style>
