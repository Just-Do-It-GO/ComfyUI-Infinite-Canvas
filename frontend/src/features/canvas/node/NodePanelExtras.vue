<template>
        <!-- 多 LoRA 加载器：增删/启用/强度/触发词，最终写回 lora_bundle（JSON 字符串） -->
        <LoraEditor
          v-for="field in loraFields"
          :key="field.id"
          :label="field.label"
          :hint="`#${field.nodeId} ${field.key}`"
          :value="valueOf(field)"
          :open="loraOpenOf(field)"
          @update="$emit('set-value', field, $event)"
          @toggle="$emit('toggle-lora', field, $event)"
          @reset="$emit('reset-value', field)"
        />

        <!-- 边界框：固定放在所有参数与 LoRA 之后 -->
        <div v-for="field in bboxFields" :key="field.id" class="panel-bbox">
          <div class="panel-lora-head panel-bbox-head">
            <span class="panel-lora-title" :title="`#${field.nodeId} ${field.key}`">
              {{ field.label }}
            </span>
            <span class="panel-bbox-meta">
              <span class="panel-bbox-size">
                {{ bboxSizeOf(field).width }} × {{ bboxSizeOf(field).height }}
              </span>
              <span>{{ bboxValue(field).__value__.length }} 个框</span>
              <span class="panel-bbox-tip">拖动创建；选中后可移动、八向缩放，Delete 删除</span>
            </span>
          </div>
          <BboxEditor
            :value="bboxValue(field)"
            :width="bboxSizeOf(field).width"
            :height="bboxSizeOf(field).height"
            :background-url="bboxBackground(field)"
            hide-head
            @update="$emit('save-bbox', field, $event)"
          />
        </div>
</template>

<script setup>
import BboxEditor from "./editors/BboxEditor.vue";
import LoraEditor from "./editors/LoraEditor.vue";

defineProps({
  loraFields: { type: Array, default: () => [] },
  bboxFields: { type: Array, default: () => [] },
  // 以下都是父节点的纯函数：取值 / LoRA 展开状态 / 边界框数据与尺寸、背景图
  valueOf: { type: Function, required: true },
  loraOpenOf: { type: Function, required: true },
  bboxValue: { type: Function, required: true },
  bboxSizeOf: { type: Function, required: true },
  bboxBackground: { type: Function, required: true },
});

defineEmits(["set-value", "toggle-lora", "save-bbox"]);
</script>

<style scoped>
.panel-bbox {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-input-bg);
}
.panel-lora-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.panel-lora-title {
  min-width: 0;
  font-size: 11px;
  color: var(--c-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* 边界框：标题与尺寸 / 数量 / 操作提示排在同一行 */
.panel-bbox-head {
  justify-content: flex-start;
  flex-wrap: wrap;
  row-gap: 4px;
}
.panel-bbox-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  color: var(--c-muted);
}
.panel-bbox-size {
  font-variant-numeric: tabular-nums;
  color: var(--c-text);
}
</style>
