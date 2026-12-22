<template>
  <div class="lora-box">
    <div class="lora-head">
      <div class="lora-head-main">
        <span class="lora-title" :title="hint">{{ label }}</span>
        <button
          v-if="rows.length > COLLAPSED_ROWS"
          class="lora-toggle"
          :class="{ 'is-open': isOpen }"
          type="button"
          :title="isOpen ? `收起（只显示 ${COLLAPSED_ROWS} 条）` : `展开全部 ${rows.length} 条`"
          @click.stop="toggleOpen"
        >
          <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">
            <path
              d="M6 9l6 6 6-6"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </button>
        <!-- 批量操作：紧贴在标题后面。全禁用 = 每条 enabled=false；
             恢复默认 = 清掉值，落回工作流的 field.default -->
        <button
          class="lora-batch"
          type="button"
          :disabled="!rows.length || !rows.some((row) => row.enabled)"
          title="把这一组 LoRA 全部禁用（强度/触发词保留）"
          @click.stop="disableAll"
        >
          禁用全部
        </button>
        <button
          class="lora-batch"
          type="button"
          :disabled="!rows.length"
          title="恢复成工作流的默认状态（丢掉这里改过的 LoRA 配置）"
          @click.stop="resetDefault"
        >
          恢复默认
        </button>
      </div>
      <div class="lora-head-actions">
        <button class="lora-add" type="button" @click.stop="addRow">+ 添加 LoRA</button>
      </div>
    </div>

    <div v-if="!rows.length" class="lora-empty">
      {{ broken ? "原 lora_bundle 不是合法 JSON，添加后会覆盖" : "还没有 LoRA，点右上角添加" }}
    </div>

    <div
      v-else
      ref="listEl"
      class="lora-list"
      :class="{ 'is-open': isOpen, 'is-animating': animate }"
      :style="listStyle"
    >
      <div
        v-for="(row, i) in rows"
        :key="i"
        class="lora-row"
        :class="{ 'is-off': !row.enabled }"
      >
        <label class="lora-switch" :class="{ 'is-on': row.enabled }" :title="row.enabled ? '已启用' : '已禁用'">
          <input
            type="checkbox"
            :checked="row.enabled"
            @change="patchRow(i, { enabled: $event.target.checked })"
            @keydown.stop
          />
          <span class="switch-track"><span class="switch-thumb" /></span>
        </label>

        <SelectBox
          class="lora-input lora-pick"
          filterable
          :model-value="row.lora"
          :options="selectOptionsOf(row)"
          @change="patchRow(i, { lora: $event })"
          @keydown.stop
        />

        <input
          class="lora-input lora-num"
          type="number"
          step="0.05"
          :value="row.strength"
          title="模型强度"
          @input="setStrength(i, $event.target.value)"
          @keydown.stop
        />
        <button
          class="lora-clip"
          :class="{ 'is-on': clipOpen[i] }"
          type="button"
          title="单独调整 CLIP 强度"
          @click.stop="clipOpen[i] = !clipOpen[i]"
        >
          CLIP
        </button>
        <input
          v-if="clipOpen[i]"
          class="lora-input lora-num"
          type="number"
          step="0.05"
          :value="row.strengthClip"
          title="CLIP 强度"
          @input="patchRow(i, { strengthClip: Number($event.target.value) || 0 })"
          @keydown.stop
        />

        <input
          class="lora-input lora-words"
          type="text"
          :value="row.triggerWords"
          placeholder="触发词"
          spellcheck="false"
          @input="patchRow(i, { triggerWords: $event.target.value })"
          @keydown.stop
        />

        <button class="lora-remove" type="button" title="删除这条 LoRA" @click.stop="removeRow(i)">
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
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from "vue";
import { useLoras } from "../../../library/useLoras.js";
import SelectBox from "../../../../ui/SelectBox.vue";

// 值是 ND Super LoRA Loader 的 lora_bundle：JSON 字符串数组
const props = defineProps({
  label: { type: String, default: "LoRA" },
  hint: { type: String, default: "" },
  value: { type: [String, Array], default: "" },
  // 展开状态可以由外层托管（存进节点数据，随画布保存）；不传时退化成组件内部状态
  open: { type: Boolean, default: null },
});
const emit = defineEmits(["update", "toggle", "reset"]);

const { loras, load } = useLoras();
const clipOpen = reactive({});

// 折叠状态下露出几行；必须和 .lora-list 的 max-height 计算保持一致
const COLLAPSED_ROWS = 5;
const innerOpen = ref(false);
const listEl = ref(null);

const isOpen = computed(() => (props.open == null ? innerOpen.value : props.open));

// 展开时要有个具体的 max-height 才能过渡（none 无法参与 transition），
// 所以量一次完整内容高度作为目标值；行数变化时重新量
const fullHeight = ref(0);
const animate = ref(false);

const listStyle = computed(() =>
  isOpen.value && fullHeight.value ? { maxHeight: `${fullHeight.value}px` } : null
);

function measureList() {
  const el = listEl.value;
  if (!el) return;
  // scrollHeight 给的是不受 max-height 裁剪的内容高度
  fullHeight.value = el.scrollHeight;
}

function toggleOpen() {
  const next = !isOpen.value;
  if (next) measureList();
  if (props.open == null) innerOpen.value = next;
  emit("toggle", next);
}

// 兼容后端读取的别名字段（on / strengthTwo / triggerWord），输出时统一成标准字段
function normalize(item) {
  const strength = Number(item.strength);
  const clip = Number(item.strengthClip ?? item.strengthTwo);
  const model = Number.isFinite(strength) ? strength : 1;
  return {
    ...item,
    lora: String(item.lora || ""),
    enabled: item.enabled !== undefined ? !!item.enabled : !!item.on,
    strength: model,
    strengthClip: Number.isFinite(clip) ? clip : model,
    triggerWords: String(item.triggerWords ?? item.triggerWord ?? ""),
    tag: item.tag || "General",
    autoFetched: !!item.autoFetched,
  };
}

const rows = computed(() => {
  const raw = props.value;
  if (Array.isArray(raw)) return raw.map(normalize);
  if (typeof raw !== "string" || !raw.trim()) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((item) => item && typeof item === "object").map(normalize) : [];
  } catch {
    return [];
  }
});

// 原配置不是合法 JSON 时给个提示，避免用户以为只是没配 LoRA
const broken = computed(() => {
  const raw = props.value;
  if (typeof raw !== "string" || !raw.trim()) return false;
  try {
    return !Array.isArray(JSON.parse(raw));
  } catch {
    return true;
  }
});

function write(list) {
  emit("update", JSON.stringify(list));
}

async function addRow() {
  const list = rows.value.slice();
  list.push({
    lora: "",
    enabled: true,
    strength: 1,
    strengthClip: 1,
    triggerWords: "",
    tag: "General",
    autoFetched: false,
  });
  write(list);
  load();
  // 新行加在末尾，折叠状态下可能落在可视区外，滚到底让人看见
  await nextTick();
  if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight;
}

function patchRow(index, patch) {
  const list = rows.value.slice();
  if (!list[index]) return;
  list[index] = { ...list[index], ...patch };
  write(list);
}

// 强度默认联动：改模型强度时同步 CLIP，点 CLIP 按钮后才拆开
function setStrength(index, raw) {
  const num = Number(raw);
  const strength = Number.isFinite(num) ? num : 0;
  patchRow(index, clipOpen[index] ? { strength } : { strength, strengthClip: strength });
}

function removeRow(index) {
  write(rows.value.filter((_, i) => i !== index));
}

// 把每条都改成禁用——强度 / 触发词不动，只是不生效。
// 画布上「先全关掉看看效果」是最常做的操作，之前只能一行行点
function disableAll() {
  if (!rows.value.length) return;
  write(rows.value.map((row) => ({ ...row, enabled: false })));
}

// 恢复默认：交给父组件把 field 上存的值清掉，节点就落回工作流的默认值。
// 不在这里自己写一个「默认 JSON」——默认值来自工作流定义（field.default），
// 组件看不到它
function resetDefault() {
  emit("reset");
}

// 下拉里始终保留当前值：文件被删掉时也能看到原来的选择
function optionsOf(row) {
  if (row.lora && !loras.value.includes(row.lora)) return [row.lora, ...loras.value];
  return loras.value;
}

// 下拉的选项：还没选 LoRA 时补一个不可点的占位项
function selectOptionsOf(row) {
  const options = optionsOf(row).map((name) => ({ value: name, label: name }));
  if (!row.lora) options.unshift({ value: "", label: "选择 LoRA", disabled: true });
  return options;
}

// 行数变化（增删）或展开状态变化后重新量高度，展开时 max-height 才能跟着内容走
watch([() => rows.value.length, isOpen], async () => {
  await nextTick();
  measureList();
});

onMounted(async () => {
  load();
  measureList();
  // 首帧直接落到最终高度，之后再开启过渡，避免面板一打开列表自己动一下
  await nextTick();
  animate.value = true;
});
</script>

<style scoped>
.lora-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-input-bg);
}

.lora-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.lora-head-main {
  display: flex;
  align-items: center;
  flex: 1 1 auto;
  gap: 4px;
  min-width: 0;
}

/* 展开 / 收起：只在超出 COLLAPSED_ROWS 行时出现 */
.lora-toggle {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  padding: 0;
  border: 1px solid color-mix(in srgb, var(--accent-yellow) 42%, transparent);
  border-radius: 6px;
  background: color-mix(in srgb, var(--accent-yellow) 14%, transparent);
  color: var(--accent-yellow);
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}

.lora-toggle:hover {
  border-color: var(--accent-yellow);
  background: var(--accent-yellow);
  color: var(--c-on-accent);
}

.lora-toggle svg {
  transition: transform 0.18s ease;
}

.lora-toggle.is-open svg {
  transform: rotate(180deg);
}

/* 默认只露 5 行，超出滚动但不出滚动条（28px 行高 + 6px 间距）。
   展开时由 listStyle 注入具体的 max-height，才能过渡 */
.lora-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: calc(28px * 5 + 6px * 4);
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: none;
  -ms-overflow-style: none;
}

.lora-list.is-animating {
  transition: max-height 0.24s cubic-bezier(0.4, 0, 0.2, 1);
}

@media (prefers-reduced-motion: reduce) {
  .lora-list.is-animating {
    transition: none;
  }
}

.lora-list::-webkit-scrollbar {
  width: 0;
  height: 0;
}

.lora-title {
  min-width: 0;
  font-size: 11px;
  color: var(--c-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lora-add {
  flex: 0 0 auto;
  height: 22px;
  padding: 0 10px;
  border: 1px solid var(--accent-yellow);
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent-yellow) 16%, transparent);
  color: var(--accent-yellow);
  font-family: inherit;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}

.lora-add:hover {
  background: var(--accent-yellow);
  color: var(--c-on-accent);
}

/* 批量操作区：和「添加 LoRA」并排，靠右 */
.lora-head-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;
}

.lora-batch {
  flex: 0 0 auto;   /* 标题行窄的时候也不许被压扁 */
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}

.lora-batch:hover:not(:disabled) {
  border-color: var(--c-text);
  color: var(--c-text);
}

.lora-batch:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.lora-empty {
  font-size: 11px;
  color: var(--c-muted);
}

.lora-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.lora-row.is-off .lora-pick,
.lora-row.is-off .lora-num,
.lora-row.is-off .lora-words {
  opacity: 0.55;
}

.lora-pick {
  /* 基准宽度必须是 0：auto 会按各自 LoRA 名字的长度取基准，
     长名字的行下拉框就被撑得更宽，几行之间参差不齐。
     增长系数比触发词大一档：文件名普遍很长，多给它一些宽度 */
  flex: 3 1 0;
  min-width: 0;
  max-width: none;
  padding: 0 6px;
}

.lora-num {
  flex: 0 0 auto;
  width: 58px;
  padding: 0 6px;
}

.lora-words {
  flex: 1 1 56px;
  min-width: 48px;
  padding: 0 6px;
}

.lora-input {
  height: 28px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: var(--c-input-bg);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
}

.lora-clip {
  flex: 0 0 auto;
  height: 22px;
  padding: 0 6px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 10px;
  cursor: pointer;
}

.lora-clip.is-on {
  color: var(--c-accent);
  border-color: var(--c-accent);
}

.lora-remove {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
}

.lora-remove:hover {
  color: var(--c-danger);
}

/* 开关：和普通节点面板里的紧凑版一致 */
.lora-switch {
  position: relative;
  display: inline-flex;
  align-items: center;
  flex: 0 0 auto;
  width: 34px;
  height: 20px;
  cursor: pointer;
}

.lora-switch input {
  position: absolute;
  inset: 0;
  margin: 0;
  opacity: 0;
  cursor: pointer;
}

.switch-track {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  width: 100%;
  height: 100%;
  padding: 0 2px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: var(--c-input-bg);
  transition: background 0.18s ease, border-color 0.18s ease;
}

.switch-thumb {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: var(--c-muted-2);
  transition: transform 0.18s ease, background 0.18s ease;
}

.lora-switch.is-on .switch-track {
  border-color: var(--accent-yellow);
  background: var(--accent-yellow);
}

.lora-switch.is-on .switch-thumb {
  transform: translateX(14px);
  background: var(--c-on-accent);
}
</style>
