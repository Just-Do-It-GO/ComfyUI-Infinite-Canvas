<template>
  <!-- 音频没有可用的封面，用「音符 + 截断文件名」占位：
       只看缩略图也能认出是哪个文件，完整名字放在悬停提示里 -->
  <span class="audio-thumb" :title="name">
    <svg class="audio-thumb-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M9 17.5V6.2l9-1.7v9.6"
        fill="none"
        stroke="currentColor"
        stroke-width="1.8"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
      <circle cx="6.6" cy="17.6" r="2.6" fill="currentColor" />
      <circle cx="15.6" cy="15.4" r="2.6" fill="currentColor" />
    </svg>
    <span class="audio-thumb-name">{{ name }}</span>
  </span>
</template>

<script setup>
defineProps({
  name: { type: String, default: "" },
});
</script>

<style scoped>
.audio-thumb {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  width: 100%;
  height: 100%;
  padding: 4px;
  overflow: hidden;
  background: var(--c-surface-3);
  color: var(--c-muted);
}

.audio-thumb-icon {
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  opacity: 0.85;
}

/* 两行截断：60px 宽的小卡也放得下六七个字，长名字靠 title 补全 */
.audio-thumb-name {
  display: -webkit-box;
  max-width: 100%;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  font-size: 9px;
  line-height: 1.25;
  text-align: center;
  word-break: break-all;
}
</style>
