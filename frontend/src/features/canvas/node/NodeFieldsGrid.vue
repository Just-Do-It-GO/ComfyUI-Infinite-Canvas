<template>
        <!-- 其余字段：自动换行的小控件，顺序就是字段定义里的顺序（工作流配置右侧可拖动调整）。
             落点由容器统一算，不再挂到每个格子上：字段之间的空隙、最后一行右边的空白
             都不属于任何格子，只给格子挂 drop 的话拖到最后面会直接丢空 -->
        <div
          v-if="fields.length"
          ref="fieldsEl"
          class="panel-fields"
          :class="{ 'is-drop-end': preview && canDropField && dropIndex >= fields.length }"
          @dragover="preview && $emit('dragover', $event)"
          @dragleave="preview && $emit('dragleave', $event)"
          @drop="preview && $emit('drop', $event)"
        >
          <div
            v-for="(field, index) in fields"
            :key="field.id"
            class="panel-field"
            :class="{
              'is-wide': field.type === 'textarea',
              'is-dragging': preview && dragFieldId === field.id,
              'is-drop-target': preview && canDropField && dropIndex === index,
            }"
          >
            <!-- 标签可以为空：图像列表 / 提示词这类字段本身位置就明确，不需要再加名字 -->
            <label
              v-if="field.label"
              class="panel-field-label"
              :draggable="preview ? 'true' : 'false'"
              :title="
                preview
                  ? `点击定位节点 · 拖动调整顺序 · #${field.nodeId} ${field.key}`
                  : `#${field.nodeId} ${field.key}`
              "
              @pointerdown="preview && $emit('grip-down')"
              @click="$emit('label-click', field)"
              @dragstart="preview && $emit('drag-start', field, $event)"
              @dragend="preview && $emit('drag-end')"
            >
              {{ field.label }}
            </label>

            <!-- 没有名字的字段（非主提示词的多行文本之类）本来没有抓手，预览模式下补个角标 -->
            <span
              v-if="preview && !field.label"
              class="panel-field-grip"
              draggable="true"
              title="点击定位节点 · 拖动调整顺序"
              @pointerdown="$emit('grip-down')"
              @click="$emit('label-click', field)"
              @dragstart="$emit('drag-start', field, $event)"
              @dragend="$emit('drag-end')"
            >
              <svg viewBox="0 0 10 10" width="8" height="8" aria-hidden="true">
                <circle cx="3" cy="2.5" r="0.9" fill="currentColor" />
                <circle cx="7" cy="2.5" r="0.9" fill="currentColor" />
                <circle cx="3" cy="5" r="0.9" fill="currentColor" />
                <circle cx="7" cy="5" r="0.9" fill="currentColor" />
                <circle cx="3" cy="7.5" r="0.9" fill="currentColor" />
                <circle cx="7" cy="7.5" r="0.9" fill="currentColor" />
              </svg>
            </span>

            <!-- 多行文本：输入框 + 翻译按钮 + 抓手放在同一个相对定位容器里，
                 按钮贴住输入框右上角；外层字段上面还有标签行 -->
            <div v-if="field.type === 'textarea'" class="panel-field-box">
              <textarea
                class="panel-text"
                :style="{ height: `${fieldHeightOf(field)}px` }"
                :value="valueOf(field)"
                :placeholder="field.label"
                spellcheck="false"
                @input="$emit('set-value', field, $event.target.value)"
                @keydown.stop
              />
              <!-- 多行参数的翻译按钮：写回走已有的 set-value 通道 -->
              <TranslateButton
                v-if="!preview"
                :value="valueOf(field)"
                @update="$emit('set-value', field, $event)"
              />
              <!-- 提示词以外的多行文本：底部居中一条抓手，和主提示词框同一个样子 -->
              <div
                class="panel-text-grip"
                :class="{ 'is-dragging': fieldResizing === field.id }"
                title="拖动调整高度"
                @pointerdown.stop.prevent="$emit('field-resize-start', field, $event)"
                @mousedown.stop
                @click.stop
              >
                <span class="panel-text-grip-bar" />
              </div>
            </div>
            <input
              v-else-if="field.type === 'text'"
              class="panel-input panel-input-wide"
              type="text"
              :value="valueOf(field)"
              :placeholder="field.label"
              spellcheck="false"
              @input="$emit('set-value', field, $event.target.value)"
              @keydown.stop
            />
            <input
              v-else-if="field.type === 'number'"
              class="panel-input"
              type="number"
              :value="valueOf(field)"
              :min="field.min"
              :max="field.max"
              :step="field.step"
              @input="$emit('set-value', field, toNumber($event.target.value))"
              @keydown.stop
            />
            <div
              v-else-if="field.type === 'slider'"
              class="panel-slider"
              :style="{ '--slider-ratio': `${ratioOf(field)}` }"
            >
              <input
                type="range"
                :value="valueOf(field)"
                :min="field.min ?? 0"
                :max="field.max ?? 100"
                :step="field.step ?? 1"
                @input="$emit('set-value', field, toNumber($event.target.value))"
              />
              <!-- 圆钮里直接显示当前数值，不再单独占一列 -->
              <span class="panel-slider-thumb">{{ valueOf(field) }}</span>
            </div>
            <SelectBox
              v-else-if="field.type === 'select'"
              class="panel-select"
              :model-value="valueOf(field)"
              :options="optionsOf(field)"
              @change="$emit('set-value', field, $event)"
              @keydown.stop
            />
            <label
              v-else-if="field.type === 'switch'"
              class="panel-switch"
              :class="{ 'is-on': !!valueOf(field) }"
            >
              <input
                type="checkbox"
                :checked="!!valueOf(field)"
                @change="$emit('set-value', field, $event.target.checked)"
                @keydown.stop
              />
              <span class="switch-track">
                <span class="switch-thumb" />
              </span>
            </label>

            <!-- 随机数：点骰子切换为每次运行刷新，输入框变只读 -->
            <div v-else-if="field.type === 'random'" class="panel-random">
              <input
                class="panel-input"
                type="number"
                :value="valueOf(field)"
                :readonly="isRandom(field)"
                :min="field.min"
                :max="field.max"
                :step="field.step"
                @input="$emit('random-input', field, $event)"
                @keydown.stop
              />
              <button
                class="panel-dice"
                :class="{ 'is-on': isRandom(field) }"
                type="button"
                :title="isRandom(field) ? '每次运行自动刷新（点击恢复固定值）' : '点击后每次运行随机刷新'"
                @click.stop="$emit('toggle-random', field)"
              >
                <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                  <rect
                    x="3"
                    y="3"
                    width="18"
                    height="18"
                    rx="4"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.6"
                  />
                  <circle cx="8.5" cy="8.5" r="1.4" fill="currentColor" />
                  <circle cx="15.5" cy="8.5" r="1.4" fill="currentColor" />
                  <circle cx="12" cy="12" r="1.4" fill="currentColor" />
                  <circle cx="8.5" cy="15.5" r="1.4" fill="currentColor" />
                  <circle cx="15.5" cy="15.5" r="1.4" fill="currentColor" />
                </svg>
              </button>
            </div>
          </div>
        </div>
</template>

<script setup>
import { ref } from "vue";
import SelectBox from "../../../ui/SelectBox.vue";
import TranslateButton from "../../../shared/TranslateButton.vue";
import "./styles/panel-widgets.css";

// 指针落点由父级按容器坐标计算，这里把容器交出去
const fieldsEl = ref(null);
defineExpose({ getFieldsEl: () => fieldsEl.value });


const props = defineProps({
  fields: { type: Array, default: () => [] },
  preview: { type: Boolean, default: false },
  dragFieldId: { type: String, default: "" },
  dropIndex: { type: Number, default: -1 },
  canDropField: { type: Boolean, default: false },
  fieldResizing: { type: String, default: "" },
  // 以下都是父节点的纯函数：取值 / 文本域高度 / 下拉选项 / 滑块位置 / 随机模式 / 数字转换
  valueOf: { type: Function, required: true },
  fieldHeightOf: { type: Function, required: true },
  optionsOf: { type: Function, required: true },
  ratioOf: { type: Function, required: true },
  isRandom: { type: Function, required: true },
  toNumber: { type: Function, required: true },
});

const emit = defineEmits(["dragover", "dragleave", "drop", "grip-down", "label-click", "drag-start", "drag-end", "set-value", "random-input", "toggle-random", "field-resize-start"]);
</script>

<style scoped>
/* 其余字段：按内容最短宽度横向排列，放不下时自动换行 */
.panel-fields {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 8px 12px;
}
.panel-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 0 0 auto;
  max-width: 100%;
}
/* 多行文本容器：翻译按钮和抓手都以它为定位基准 */
.panel-field-box {
  position: relative;
}
.panel-field-label {
  font-size: 11px;
  color: var(--c-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* 预览模式：参数可以拖动调整顺序，抓手在字段名上（输入框里拖动仍然是选文字） */
.workflow-node.is-preview .panel-field {
  position: relative;
}
.workflow-node.is-preview .panel-field-label {
  cursor: grab;
  user-select: none;
}
.workflow-node.is-preview .panel-field.is-dragging {
  opacity: 0.35;
}
/* 落点提示：拖到哪个格子，就插到那个格子的位置 */
.workflow-node.is-preview .panel-field.is-drop-target::before {
  content: "";
  position: absolute;
  left: -7px;
  top: -2px;
  bottom: -2px;
  width: 2px;
  border-radius: 2px;
  background: var(--c-accent);
  pointer-events: none;
}
/* 没有名字的字段：抓手挪到右上角，不然预览模式下拖不动 */
.workflow-node.is-preview .panel-field-grip {
  position: absolute;
  top: -2px;
  right: 0;
  display: flex;
  color: var(--c-muted);
  cursor: grab;
  opacity: 0.55;
}
.workflow-node.is-preview .panel-field-grip:hover {
  opacity: 1;
}
/* 落点在最后：容器尾部补一条线。它是个 flex 项，紧跟在最后一个字段后面，
   拖到最后一行右边的空白时也能看出「会放到这里」 */
.workflow-node.is-preview .panel-fields.is-drop-end::after {
  content: "";
  flex: 0 0 2px;
  align-self: stretch;
  min-height: 22px;
  border-radius: 2px;
  background: var(--c-accent);
}
/* 提示词以外的多行文本：不挤在参数网格里，单独占一整行 */
.panel-field.is-wide {
  position: relative;
  flex: 0 0 100%;
  max-width: 100%;
}
</style>
