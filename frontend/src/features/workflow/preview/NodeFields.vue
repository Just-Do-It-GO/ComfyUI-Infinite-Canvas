<template>
  <!-- 点击遮罩不关闭：只有右上角关闭按钮或完成/保存才会关闭 -->
  <div v-if="visible" class="nf-mask">
    <div class="nf-card">
      <header class="nf-head">
        <div class="nf-head-text">
          <div class="nf-title">
            <span class="nf-dot" />
            {{ title }}
          </div>
          <div class="nf-sub">{{ nodeId ? `${nodeType} · #${nodeId}` : "" }}</div>
        </div>
        <button class="nf-close" type="button" title="关闭" @click="close">×</button>
      </header>

      <div class="nf-list">
        <div v-for="entry in entries" :key="entry.key" class="nf-item">
          <!-- 只有勾选框和参数名是 label：点整行不再切换启用状态。
               这样拉取按钮放在同一行也不用靠 stopPropagation 抢事件 -->
          <div class="nf-enable">
            <label class="nf-toggle">
              <input
                v-model="entry.enabled"
                type="checkbox"
                class="nf-check"
                @change="onEnabledChange(entry)"
              />
              <span class="nf-key" :title="entry.key">{{ entry.key }}</span>
            </label>
            <!-- 手动拉取：点一下去 ComfyUI 取这个输入的真实选项并回填 -->
            <button
              v-if="canFetchOptions(entry)"
              class="nf-fetch"
              :class="{ 'is-busy': entry.fetching }"
              type="button"
              :disabled="entry.fetching"
              :title="entry.fetchNote || '从 ComfyUI 拉取该字段的选项并回填'"
              aria-label="从 ComfyUI 拉取选项"
              @click="fetchOptions(entry)"
            >
              <svg viewBox="0 0 12 12" width="11" height="11" aria-hidden="true">
                <path
                  d="M10.2 5.4A4.2 4.2 0 1 0 9 8.6"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.4"
                  stroke-linecap="round"
                />
                <path
                  d="M10.6 2.2v3.4H7.2"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.4"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              </svg>
            </button>
            <span class="nf-default" :title="entry.defaultText">
              默认值: {{ entry.defaultText }}
            </span>
          </div>

          <div v-if="entry.enabled" class="nf-detail">
            <div class="nf-row">
              <SelectBox
                v-model="entry.type"
                class="nf-select"
                :options="TYPE_OPTIONS"
                @change="onTypeChange(entry)"
              />
              <input
                v-model="entry.label"
                class="nf-input"
                placeholder="显示名"
                spellcheck="false"
              />
            </div>

            <!-- 多个文本字段时，靠位置猜哪个是提示词会被拖拽顺序带跑，这里明确指定。
                 主提示词全局唯一，右边标出当前生效的是谁，勾了就是接管 -->
            <label v-if="isTextType(entry.type)" class="nf-primary">
              <input
                v-model="entry.primary"
                type="checkbox"
                class="nf-check"
                @change="onPrimaryChange(entry)"
              />
              <span class="nf-primary-text">作为主提示词（画布上显示为顶部大输入框）</span>
              <span v-if="entry.primary" class="nf-primary-now is-on">当前生效</span>
              <span v-else-if="isCurrentPrimary(entry)" class="nf-primary-now">默认生效</span>
              <span
                v-else-if="primary"
                class="nf-primary-now"
                :title="`当前主提示词：${primary.label || primary.key}（#${primary.nodeId}）`"
              >
                当前：{{ primary.label || primary.key }}
              </span>
            </label>

            <div v-if="entry.type === 'select'" class="nf-options">
              <div v-for="(_, i) in entry.options" :key="i" class="nf-row">
                <input
                  v-model="entry.options[i]"
                  class="nf-input"
                  :placeholder="`选项 ${i + 1}`"
                  spellcheck="false"
                  @input="entry.autoOptions = false"
                />
                <button
                  class="nf-remove"
                  type="button"
                  title="删除这个选项"
                  aria-label="删除这个选项"
                  @click="removeOption(entry, i)"
                >
                  <svg viewBox="0 0 12 12" width="10" height="10" aria-hidden="true">
                    <path
                      d="M3.2 3.2 8.8 8.8M8.8 3.2 3.2 8.8"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="1.7"
                      stroke-linecap="round"
                    />
                  </svg>
                </button>
              </div>
              <button class="nf-add" type="button" @click="addOption(entry)">
                + 添加选项
              </button>
            </div>

            <div
              v-if="entry.type === 'slider' || entry.type === 'number' || entry.type === 'random'"
              class="nf-row nf-nums"
            >
              <label class="nf-num">
                最小
                <input v-model="entry.min" class="nf-input" type="number" />
              </label>
              <label class="nf-num">
                最大
                <input v-model="entry.max" class="nf-input" type="number" />
              </label>
              <label class="nf-num">
                步长
                <input v-model="entry.step" class="nf-input" type="number" />
              </label>
            </div>

            <div v-if="isSingleMedia(entry.type)" class="nf-row">
              <SelectBox
                v-model="entry.mediaIndex"
                class="nf-select nf-select-wide"
                :options="mediaOptions(entry.type)"
              />
            </div>

            <div v-if="isMediaType(entry.type)" class="nf-note">
              运行时自动取节点上的{{ MEDIA_LABELS[entry.type] }}，优先上游、其次自身，这里不用填{{ isSingleMedia(entry.type) ? "；也可在上方指定第几个" : "" }}。
            </div>
            <div v-if="entry.type === 'lora'" class="nf-note">
              运行时在节点面板里增删 LoRA、调整强度和触发词，写回该节点的 lora_bundle；这里只决定是否暴露给画布。
            </div>
            <div v-if="entry.type === 'bbox'" class="nf-note">
              运行时在节点面板里绘制边界框，写回该节点的 editor_state；画布尺寸自动跟随分辨率选择器，背景图跟随加载图像字段。
            </div>
          </div>
        </div>

        <div v-if="!entries.length" class="nf-empty">
          这个节点没有可直接修改的参数（连线字段不可暴露）
        </div>
      </div>

      <footer class="nf-foot">
        <span class="nf-count">已启用 {{ enabledCount }} 个字段</span>
        <button class="nf-done" type="button" @click="close">完成</button>
      </footer>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import {
  MEDIA_INDEX_MAX,
  MEDIA_LABELS,
  MEDIA_UNITS,
  TYPE_OPTIONS,
  fieldPreview as preview,
  guessFieldType as guessType,
  isBboxValue,
  isMediaType,
  isSingleMedia,
  isTextType,
  matchFieldType,
  toNumber as toNum,
} from "../utils/fieldType.js";
import { fetchNodeInputs } from "../../../shared/api/workflows.js";
import SelectBox from "../../../ui/SelectBox.vue";

const props = defineProps({
  visible: { type: Boolean, default: false },
  nodeId: { type: String, default: "" },
  nodeType: { type: String, default: "" },
  node: { type: Object, default: null },
  fields: { type: Array, default: () => [] },
  title: { type: String, default: "" },
  // 整个工作流当前生效的主提示词（可能属于别的节点）。
  // 主提示词全局唯一，不告诉弹窗的话，第二个勾选会「看起来成功了但被静默覆盖」
  primary: { type: Object, default: null },
});

// 这个字段就是当前生效的主提示词
function isCurrentPrimary(entry) {
  const primary = props.primary;
  if (!primary) return false;
  return String(primary.nodeId) === String(props.nodeId) && primary.key === entry.key;
}

const emit = defineEmits(["close", "change"]);

// 媒体序号下拉：空串表示「自动」，其余是 1 起的序号对应 0 起的下标
function mediaOptions(type) {
  const options = [{ value: "", label: "自动（按节点编号顺序）" }];
  for (let n = 1; n <= MEDIA_INDEX_MAX; n += 1) {
    options.push({ value: n - 1, label: `第 ${n} ${MEDIA_UNITS[type]}` });
  }
  return options;
}

const entries = ref([]);
const enabledCount = computed(() => entries.value.filter((entry) => entry.enabled).length);
// 上次向上抛出的结果，避免初始化 / 无变化时反复触发
let lastPayload = "";

function buildEntries() {
  const inputs = (props.node && props.node.inputs) || {};
  const saved = new Map((props.fields || []).map((field) => [field.key, field]));
  const list = [];
  for (const [key, value] of Object.entries(inputs)) {
    // last_incoming 是边界框节点自己维护的内部状态，不暴露到画布
    if (key === "last_incoming") continue;
    // 连线（数组）和嵌套对象都不能通过表单直接修改；边界框的 editor_state 除外
    const bbox = isBboxValue(value);
    if (!bbox && (Array.isArray(value) || (value !== null && typeof value === "object"))) continue;
    const field = saved.get(key);
    const savedOptions = [...(field?.options || [])];
    // 还没配选项时，用当前值作为第一个选项，省得面对空下拉框；
    // autoOptions 标记这只是一个占位，等节点定义的选项拉回来后会整体替换
    const autoOptions = !savedOptions.length;
    let options = savedOptions;
    if (autoOptions && typeof value === "string" && value) options = [value];
    list.push({
      key,
      enabled: !!field,
      saved: !!field,
      isString: typeof value === "string",
      autoOptions,
      type: field?.type || guessType(value, key),
      label: field?.label || "",
      options,
      min: field?.min ?? "",
      max: field?.max ?? "",
      step: field?.step ?? "",
      mediaIndex: Number.isInteger(field?.mediaIndex) ? field.mediaIndex : "",
      primary: !!field?.primary,
      defaultText: preview(value),
      // 工作流的原始值：手动拉选项时用来判断「默认值是否在选项里」
      defaultRaw: value,
      // 这个字段正在拉 ComfyUI 选项 / 上一轮拉取的结果提示
      fetching: false,
      fetchNote: "",
      // 用户在这个面板里手动改过控件类型：之后不再被节点定义自动改回去
      typeTouched: false,
    });
  }
  entries.value = list;
  lastPayload = JSON.stringify(collect());
}

// 节点定义里的输入信息（ComfyUI object_info）：下拉选项 + 真实类型。
// 打开面板时按类名拉一次，用来在「启用字段」时自动挑对控件（下拉框 / 滑块 / 开关…）。
// 类名 -> 选项表的会话级缓存：来回切换节点类型不用重复请求（后端还有一层进程内缓存）
const OPTIONS_CACHE = new Map();

function looksLikeOptions(list) {
  return Array.isArray(list) && list.length > 0;
}

// 刷新按钮只对已启用的字符串输入显示：
// 没启用的字段拉回来也没地方用，先让它保持干净；数字 / 布尔没有「选项列表」这回事
function canFetchOptions(entry) {
  if (!entry.enabled) return false;
  if (!entry.isString) return false;
  if (["number", "switch", "slider", "random", "image", "audio", "video"].includes(entry.type)) {
    return false;
  }
  return Boolean(props.nodeType);
}

// 把一个字段的选项换成拉到的真实列表；拉不到时保持原样，不能把用户已有配置清空
function applyFetchedOptions(entry, list) {
  const options = list.map(String);
  // 工作流里的当前值不一定在 ComfyUI 的选项里（模型被删过、路径改过），
  // 缺了就补在最前面，否则回填后默认值反而选不中
  const current = entry.defaultRaw;
  if (typeof current === "string" && current && !options.includes(current)) {
    options.unshift(current);
  }
  entry.options = options;
  entry.autoOptions = false;
  entry.fetchNote = `已从 ComfyUI 拉取 ${options.length} 个选项`;
}

// 用节点定义给这个字段挑控件类型。
// 只选类型、不填值：选项列表和数值范围都要用户自己点刷新按钮或手填，
// 否则一勾启用就冒出一大串模型名，还得逐条删。
// 只在「用户刚启用、还没保存过」时生效：已落盘的配置、面板里手动改过的类型都尊重原样
function applyDefType(entry) {
  const def = OPTIONS_CACHE.get(String(props.nodeType || ""));
  if (!def) return;
  if (entry.typeTouched || entry.saved) return;
  const kind = def.types && def.types[entry.key];
  const meta = (def.meta && def.meta[entry.key]) || {};
  const matched = matchFieldType({
    key: entry.key,
    nodeType: props.nodeType,
    kind,
    meta,
  });
  if (!matched) return;
  entry.type = matched;
}

// 拉一次节点定义：打开面板时调用，只为了拿到「每个输入是什么类型」，据此把控件选对。
// 不会往字段里填任何值（选项 / 范围都留空），失败就静默退回按值猜测。
// 只给「还没启用」的字段预备类型；已启用的保持原样，等用户真的勾选时才匹配
async function loadDefTypes() {
  const type = String(props.nodeType || "");
  const applyToIdle = () => {
    for (const entry of entries.value) {
      if (!entry.enabled) applyDefType(entry);
    }
  };
  if (!type || OPTIONS_CACHE.has(type)) {
    applyToIdle();
    return;
  }
  try {
    const data = await fetchNodeInputs(type);
    OPTIONS_CACHE.set(type, {
      options: (data && data.options) || {},
      types: (data && data.types) || {},
      meta: (data && data.meta) || {},
    });
    applyToIdle();
  } catch (error) {
    // 拿不到节点定义（ComfyUI 没起来 / 节点包缺失）就保持原来的猜测结果
    console.warn("[Infinite-Canvas] 读取节点输入定义失败，按值推断类型", error);
  }
}

async function fetchOptions(entry) {
  const type = String(props.nodeType || "");
  if (!type || entry.fetching) return;
  const cached = OPTIONS_CACHE.get(type);
  if (cached) {
    const list = cached.options && cached.options[entry.key];
    if (looksLikeOptions(list)) {
      applyFetchedOptions(entry, list);
    } else {
      entry.fetchNote = "该字段在节点定义里没有可选列表";
    }
    return;
  }

  entry.fetching = true;
  try {
    const data = await fetchNodeInputs(type);
    const def = {
      options: (data && data.options) || {},
      types: (data && data.types) || {},
      meta: (data && data.meta) || {},
    };
    OPTIONS_CACHE.set(type, def);
    // 同一次拉取把所有符合条件的字段一起回填，省得逐个点
    for (const other of entries.value) {
      if (!looksLikeOptions(def.options[other.key])) continue;
      applyFetchedOptions(other, def.options[other.key]);
    }
    if (!looksLikeOptions(def.options[entry.key])) {
      entry.fetchNote = "该字段在节点定义里没有可选列表";
    }
  } catch (error) {
    const message = (error && error.message) || String(error);
    entry.fetchNote = `拉取失败: ${message}`;
    console.warn("[Infinite-Canvas] 读取节点下拉选项失败", error);
  } finally {
    entry.fetching = false;
  }
}

function onTypeChange(entry) {
  // 用户手动选了类型就不再被节点定义覆盖
  entry.typeTouched = true;
  // 切成下拉框时，如果这个节点已经拉过选项就直接用，不必再点一次刷新
  const cached = OPTIONS_CACHE.get(String(props.nodeType || ""));
  const list = cached && cached.options && cached.options[entry.key];
  if (looksLikeOptions(list)) applyFetchedOptions(entry, list);
}

// 启用一个字段时按 ComfyUI 的真实类型把控件选对（下拉 / 滑块 / 开关 / 多行文本）
function onEnabledChange(entry) {
  if (!entry.enabled) return;
  applyDefType(entry);
}

watch(
  () => [props.visible, props.nodeId, props.nodeType],
  ([visible]) => {
    if (!visible) return;
    buildEntries();
    // 打开面板就拉一次节点定义：启用字段时要靠它把控件选对
    loadDefTypes();
  },
  { immediate: true }
);

function collect() {
  return entries.value
    .filter((entry) => entry.enabled)
    .map((entry) => {
      const field = {
        nodeId: props.nodeId,
        key: entry.key,
        type: entry.type,
        label: entry.label.trim() || entry.key,
      };
      if (entry.type === "select") {
        field.options = entry.options
          .map((item) => String(item).trim())
          .filter(Boolean);
      }
      if (entry.type === "number" || entry.type === "slider") {
        const min = toNum(entry.min);
        const max = toNum(entry.max);
        const step = toNum(entry.step);
        if (min !== undefined) field.min = min;
        if (max !== undefined) field.max = max;
        if (step !== undefined) field.step = step;
      }
      // 指定序号只在"非自动"时写入；自动由运行时的节点编号顺序决定
      if (isSingleMedia(entry.type)) {
        const index = toNum(entry.mediaIndex);
        if (index !== undefined) field.mediaIndex = index;
      }
      // 主提示词：只有文本类字段能标，全局唯一由父组件保证
      if (isTextType(entry.type) && entry.primary) field.primary = true;
      return field;
    });
}

// 同一节点内只能有一个主提示词：勾上一个就把其他的取消
function onPrimaryChange(entry) {
  if (!entry.primary) return;
  for (const other of entries.value) {
    if (other !== entry) other.primary = false;
  }
}

function addOption(entry) {
  entry.autoOptions = false;
  entry.options.push("");
}

function removeOption(entry, index) {
  entry.autoOptions = false;
  entry.options.splice(index, 1);
}

function notify() {
  const payload = collect();
  const text = JSON.stringify(payload);
  if (text === lastPayload) return;
  lastPayload = text;
  emit("change", payload);
}

// 所有控件都通过 v-model 改 entry，改动落地后统一抛给父级
watch(entries, notify, { deep: true });

function close() {
  emit("close");
}
</script>

<style scoped>
.nf-mask {
  position: absolute;
  inset: 0;
  z-index: 15;
  /* 跟着容器走圆角：遮罩铺满整块预览区，不圆的话四个角会盖出四块直角黑边 */
  border-radius: inherit;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: var(--c-backdrop);
  backdrop-filter: blur(2px);
}

.nf-card {
  display: flex;
  flex-direction: column;
  width: min(520px, 100%);
  max-height: 100%;
  border: 1px solid var(--c-border-strong);
  border-radius: 16px;
  background: var(--c-surface);
  box-shadow: 0 20px 50px var(--c-shadow);
  overflow: hidden;
}

.nf-head {
  flex: 0 0 auto;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  padding: 14px 14px 10px;
  border-bottom: 1px solid var(--c-line);
}

.nf-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
}

.nf-dot {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  background: var(--accent-yellow);
  transform: rotate(45deg);
}

.nf-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--c-muted);
}

.nf-close {
  width: 26px;
  height: 26px;
  flex: 0 0 auto;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--c-muted);
  font-size: 16px;
  line-height: 1;
}

.nf-close:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

.nf-list {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  overflow-y: auto;
}

.nf-item {
  padding: 9px 10px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-surface-2);
}

/* 标题行：勾选框 + 参数名 + 拉取按钮在左，默认值推到最右 */
.nf-enable {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* 勾选热区只到参数名为止，不占整行 */
.nf-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  cursor: pointer;
}

/* 主提示词勾选：文本类字段的从属设置，比「启用」弱一档 */
.nf-primary {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--c-muted);
  cursor: pointer;
}

.nf-primary-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 当前主提示词归属：勾之前就知道会替换掉谁 */
.nf-primary-now {
  flex: 0 0 auto;
  margin-left: auto;
  font-size: 11px;
  color: var(--c-muted-2);
  white-space: nowrap;
}

.nf-primary-now.is-on {
  color: var(--accent-yellow);
}

.nf-check {
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  margin: 0;
  border: 1px solid var(--c-border-strong);
  border-radius: 4px;
  background: var(--c-surface-2);
  appearance: none;
  -webkit-appearance: none;
  cursor: pointer;
}

.nf-check:hover {
  border-color: var(--c-border-strong);
}

.nf-check:checked {
  border-color: var(--accent-yellow);
  background: var(--accent-yellow);
}

/* 参数名按内容宽度，太长时才省略；拉取按钮紧跟在它后面 */
.nf-key {
  flex: 0 1 auto;
  min-width: 0;
  max-width: 100%;
  font-size: 12px;
  color: var(--c-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 从 ComfyUI 拉选项的小刷新按钮：贴在字段名右边。
   边框保持原来的灰，只把图标本体设成强调色——「这里可以拉取」要一眼看见 */
.nf-fetch {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: transparent;
  color: var(--accent-yellow);
  cursor: pointer;
  transition: color 0.14s ease, border-color 0.14s ease, background 0.14s ease;
}

/* 悬停只提亮边框和背景，图标已经是强调色了，不用再变 */
.nf-fetch:hover {
  border-color: var(--c-border-strong);
  background: rgba(255, 255, 255, 0.06);
}

.nf-fetch.is-busy {
  border-color: var(--c-border-strong);
  background: rgba(255, 255, 255, 0.06);
  cursor: progress;
}

/* 转圈：拉取期间图标整体旋转 */
.nf-fetch.is-busy svg {
  animation: nf-spin 0.9s linear infinite;
}

@keyframes nf-spin {
  to {
    transform: rotate(360deg);
  }
}

/* 默认值贴最右，最多占一半宽；margin-left:auto 把它推过去 */
.nf-default {
  margin-left: auto;
  flex: 0 1 50%;
  min-width: 0;
  font-size: 11px;
  color: var(--c-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: right;
}

/* 展开区：不再画横跨整行的虚线，只用间距把标题和控件分开 */
.nf-detail {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 8px;
}

.nf-row {
  display: flex;
  gap: 6px;
}

.nf-select,
.nf-input {
  height: 28px;
  padding: 0 8px;
  border: 1px solid var(--c-border-strong);
  border-radius: 7px;
  background: var(--c-surface-2);
  color: var(--c-text);
  font-size: 12px;
  outline: none;
  min-width: 0;
}

.nf-select:focus,
.nf-input:focus {
  border-color: var(--c-accent);
}

.nf-select {
  flex: 0 0 108px;
}

.nf-select-wide {
  flex: 1 1 auto;
}

.nf-input {
  flex: 1 1 auto;
}

.nf-nums {
  gap: 8px;
}

.nf-options {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.nf-note {
  padding: 6px 8px;
  border-radius: 7px;
  background: var(--c-surface-2);
  font-size: 11px;
  line-height: 1.5;
  color: var(--c-muted);
}

.nf-remove {
  flex: 0 0 auto;
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: 1px solid var(--c-border-strong);
  border-radius: 7px;
  background: var(--c-surface-2);
  color: var(--c-muted);
}

.nf-remove svg {
  display: block;
}

.nf-remove:hover {
  border-color: var(--c-danger-line);
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

.nf-add {
  height: 28px;
  border: 1px dashed color-mix(in srgb, var(--c-accent) 45%, transparent);
  border-radius: 7px;
  background: transparent;
  color: var(--c-accent);
  font-size: 11px;
}

.nf-add:hover {
  background: var(--c-accent-weak);
}

.nf-num {
  flex: 1 1 0;
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  font-size: 11px;
  color: var(--c-muted);
  white-space: nowrap;
}

.nf-num .nf-input {
  width: 100%;
}

.nf-empty {
  padding: 26px 10px;
  border: 1px dashed var(--c-line);
  border-radius: 10px;
  font-size: 12px;
  color: var(--c-muted);
  text-align: center;
}

.nf-foot {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px 12px;
  border-top: 1px solid var(--c-line);
}

.nf-count {
  font-size: 11px;
  color: var(--c-muted);
}

.nf-done {
  height: 30px;
  padding: 0 16px;
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--accent-yellow);
  color: var(--c-on-accent);
  font-size: 12px;
  font-weight: 600;
}

.nf-done:hover {
  filter: brightness(0.94);
}
</style>
