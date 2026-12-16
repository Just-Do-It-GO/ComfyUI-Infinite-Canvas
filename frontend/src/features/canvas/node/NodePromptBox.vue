<template>
        <!-- 提示词框常驻：输入区与底部操作条同一个容器，运行按钮不再跟着面板高度下沉 -->
        <div class="panel-prompt">
          <!-- 翻译按钮：菜单里打开翻译开关后出现。结果写回走和真实输入一样的
               input 事件（合成一个带 target.value 的伪事件），父级无需区分来源 -->
          <TranslateButton
            v-if="!readonly"
            :value="value"
            @update="onTranslate"
          />
          <textarea
            ref="textareaEl"
            class="panel-text"
            :style="{ height: `${height}px` }"
            :value="value"
            :placeholder="placeholder"
            :readonly="readonly"
            spellcheck="false"
            @input="$emit('input', $event)"
            @keydown.stop="$emit('keydown', $event)"
          />

          <!-- 底栏浮在输入区上方，向上渐隐；文字可以一直写到容器底部 -->
          <div class="panel-footer">
            <div class="panel-actions">
              <span v-if="runError" class="panel-error" :title="runError">{{ runError }}</span>
              <button
                v-if="canRerun && !isBusy && !isWaiting && !isUploading"
                class="panel-rerun"
                type="button"
                title="先清空本节点素材，再原地重新生成"
                @click.stop="$emit('rerun')"
              >
                重新运行
              </button>
              <button
                class="panel-run"
                :class="{ 'is-stop': isBusy || isWaiting }"
                type="button"
                :disabled="isUploading"
                @click.stop="$emit('run')"
              >
                {{
                  isUploading ? "上传中" : isBusy || isWaiting ? "中断" : "运行"
                }}
              </button>
            </div>

            <!-- 容器底边的分隔条：居中一小段抓手，拖动改提示词框高度 -->
            <div
              class="panel-split"
              :class="{ 'is-dragging': resizing }"
              title="拖动调整提示词框高度"
              @pointerdown.prevent="$emit('resize-start', $event)"
            >
              <span class="panel-split-grip" />
            </div>
          </div>
        </div>
</template>

<script setup>
import { ref } from "vue";

import TranslateButton from "../../../shared/TranslateButton.vue";

const props = defineProps({
  // 输入框内容 / 占位 / 只读（没选工作流时不可编辑）
  value: { type: String, default: "" },
  placeholder: { type: String, default: "" },
  readonly: { type: Boolean, default: false },
  height: { type: Number, required: true },
  resizing: { type: Boolean, default: false },
  runError: { type: String, default: "" },
  canRerun: { type: Boolean, default: false },
  isBusy: { type: Boolean, default: false },
  isWaiting: { type: Boolean, default: false },
  isUploading: { type: Boolean, default: false },
});

const emit = defineEmits(["input", "keydown", "rerun", "run", "resize-start"]);

// 提示词框的元素要给父级：插入提示词 / 收藏快捷键都按光标位置操作
const textareaEl = ref(null);
defineExpose({ getTextarea: () => textareaEl.value });

// 翻译结果写回：伪造一个带 target.value 的 input 事件，父级的 onPromptInput
// 按同一套逻辑记录值 / 撤销点，翻译和手输在数据层面完全一致
function onTranslate(text) {
  emit("input", { target: { value: text }, data: "" });
}
</script>

<style scoped>
.panel-error {
  font-size: 11px;
  line-height: 1.4;
  color: var(--c-danger);
  word-break: break-all;
}
/* 提示词框常驻，固定在参数区最上方；输入区与底部操作条合成一个容器。
   四边内边距共用 --prompt-pad，文字和按钮对齐同一套留白 */
.panel-prompt {
  --prompt-pad: 8px;
  /* 底栏高度：按钮 28px + 上下内边距 8px×2。输入框的 padding-bottom 也用它，
     滚动到底时最后一行才不会被底栏的实色渐变盖住 */
  --prompt-footer: 44px;
  position: relative;
  display: flex;
  flex-direction: column;
  margin-bottom: 8px;
  overflow: hidden;
  border: 1px solid var(--c-line);
  border-radius: 12px;
  background: var(--c-input-bg);
  transition: border-color 0.16s ease;
}
.panel-prompt:focus-within {
  border-color: color-mix(in srgb, var(--accent-yellow) 52%, var(--c-line));
}
/* 主提示词框：去掉自身边框融进容器，高度由底边的分隔条拖动。
   下内边距留出整条底栏，滚到底时最后一行停在底栏上方而不是被渐变遮住 */
.panel-prompt .panel-text {
  min-height: 106px;
  padding: var(--prompt-pad);
  padding-bottom: var(--prompt-footer);
  border: 0;
  background: transparent;
  resize: none;
}
/* 底栏：绝对定位浮在输入区上方，从下往上渐隐，避免出现一条生硬的横带。
   内边距和输入框同一个变量，运行按钮自然贴在右下角 */
.panel-footer {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  flex-direction: column;
  padding: var(--prompt-pad);
  background: linear-gradient(
    to top,
    var(--c-input-bg) 0%,
    var(--c-input-bg) 54%,
    transparent 100%
  );
  /* 渐变区不挡文字的选择与滚动，只有按钮和分隔条接收事件 */
  pointer-events: none;
}
.panel-footer > * {
  pointer-events: auto;
}
.panel-prompt .panel-actions {
  justify-content: flex-end;
  margin-left: 0;
  padding: 0;
}
.panel-prompt .panel-error {
  margin-right: auto;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  word-break: normal;
}
/* 底边的分隔条：只占抓手那一小块，热区不铺满整行，也不参与布局高度 */
.panel-split {
  position: absolute;
  left: 50%;
  bottom: 3px;
  display: grid;
  place-items: center;
  width: 64px;
  height: 10px;
  transform: translateX(-50%);
  cursor: row-resize;
  touch-action: none;
}
.panel-split-grip {
  width: 34px;
  height: 3px;
  border-radius: 2px;
  /* 输入框底色偏深，比 --c-line 提亮一档，保证不悬停时也看得见 */
  background: var(--c-muted-2);
  transition: background 0.15s ease, width 0.15s ease;
}
.panel-split:hover .panel-split-grip,
.panel-split.is-dragging .panel-split-grip {
  width: 52px;
  background: var(--c-accent);
}
.panel-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}
.panel-rerun {
  height: 28px;
  padding: 0 14px;
  border: 1px solid var(--accent-yellow);
  border-radius: 999px;
  background: transparent;
  color: var(--accent-yellow);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  cursor: pointer;
  transition: background-color 0.18s ease, color 0.18s ease;
}
.panel-rerun:hover {
  background: color-mix(in srgb, var(--accent-yellow) 16%, transparent);
}
.panel-run {
  height: 28px;
  padding: 0 18px;
  border: 1px solid var(--accent-yellow);
  border-radius: 999px;
  background: var(--accent-yellow);
  color: var(--c-on-accent);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  cursor: pointer;
  transition: box-shadow 0.18s ease, background-color 0.18s ease, color 0.18s ease;
}
.panel-run:hover {
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--c-accent) 18%, transparent);
}
/* 中断态：切到危险色，和「运行」一眼区分 */
.panel-run.is-stop {
  /* 基础样式的边框是强调黄，这里必须一起换掉，否则红环外面还套一圈黄边 */
  border-color: var(--c-danger);
  background: transparent;
  color: var(--c-danger);
}
.panel-run.is-stop:hover {
  background: var(--c-danger-soft);
  /* 基础 :hover 的光晕是强调黄，这里换成同色系红晕 */
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--c-danger) 20%, transparent);
}
.panel-run:disabled {
  opacity: 0.6;
  cursor: default;
  filter: none;
}
</style>
