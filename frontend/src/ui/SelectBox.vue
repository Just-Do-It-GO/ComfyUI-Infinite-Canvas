<template>
  <!-- 原生 select 的下拉层由操作系统绘制，样式和主题完全对不上，这里换成自绘。
       外壳是一个 div：调用方原有的类（高度 / 内边距 / 边框 / 底色）留在它身上，
       所以替换前后布局一致；真正的交互元素是里面铺满的 button。
       外壳必须是单根节点，父组件的 scoped 样式正是按「子组件根元素」匹配的 -->
  <div ref="rootEl" class="selbox" :class="{ 'is-open': open, 'is-disabled': disabled }">
    <button
      class="selbox-trigger"
      type="button"
      :disabled="disabled"
      role="combobox"
      aria-haspopup="listbox"
      :aria-expanded="open ? 'true' : 'false'"
      @click="toggle"
      @keydown="onKeydown"
    >
      <span class="selbox-label" :class="{ 'is-empty': isEmpty }">{{ currentLabel }}</span>
      <svg class="selbox-caret" viewBox="0 0 10 6" aria-hidden="true">
        <path
          d="M1 1l4 4 4-4"
          fill="none"
          stroke="currentColor"
          stroke-width="1.6"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </button>

    <!-- 弹层挂到 body：节点画布整体有 scale 变换、面板普遍 overflow:hidden，
         留在原位会被裁掉或跟着缩放，挂出去按视口定位才稳 -->
    <Teleport to="body">
      <div
        v-if="open"
        ref="popEl"
        class="selbox-pop"
        role="listbox"
        :style="popStyle"
        @mousedown.prevent
        @click.stop
      >
        <button
          v-for="(item, index) in items"
          :key="`${index}-${item.value}`"
          class="selbox-opt"
          type="button"
          role="option"
          tabindex="-1"
          :class="{
            'is-active': index === activeIndex,
            'is-selected': isSelected(item),
            'is-empty': item.value === '',
          }"
          :aria-selected="isSelected(item) ? 'true' : 'false'"
          :disabled="item.disabled"
          @mouseenter="activeIndex = index"
          @click="choose(item)"
        >
          <!-- 勾选位始终占宽，切换选项时行内文字不会左右跳 -->
          <svg class="selbox-check" viewBox="0 0 12 10" aria-hidden="true">
            <path
              v-if="isSelected(item)"
              d="M1 5.2l3.2 3.2L11 1.4"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
          <span class="selbox-opt-label">{{ item.label }}</span>
        </button>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref } from "vue";

const props = defineProps({
  modelValue: { type: [String, Number], default: "" },
  // 字符串数组，或 { value, label, disabled } 对象数组
  options: { type: Array, default: () => [] },
  disabled: { type: Boolean, default: false },
});

const emit = defineEmits(["update:modelValue", "change"]);

// 外壳（带调用方类名的那个 div）：定位和「点外面关掉」都以它为准
const rootEl = ref(null);
const popEl = ref(null);
const open = ref(false);
const activeIndex = ref(-1);
const popStyle = ref({});

const items = computed(() =>
  props.options.map((option) => {
    if (option && typeof option === "object") {
      return {
        value: option.value,
        label: option.label ?? String(option.value),
        disabled: Boolean(option.disabled),
      };
    }
    return { value: option, label: String(option), disabled: false };
  })
);

const current = computed(() => items.value.find((item) => isSelected(item)));
const currentLabel = computed(() => (current.value ? current.value.label : ""));
// 值为空串的选项（「选择工作流」这类提示项）按占位符的灰字渲染
const isEmpty = computed(() => !current.value || current.value.value === "");

// 原生 select 的 v-model 是按「值相等」匹配的（"5" 能对上 5），
// 画布里参数值常是字符串、选项是数字，这里跟着放宽，避免显示不出当前值
function isSelected(item) {
  if (item.value === props.modelValue) return true;
  if (item.value == null || props.modelValue == null) return false;
  return String(item.value) === String(props.modelValue);
}

/* ---------------------------------------------------------------- 定位 */
function updatePosition() {
  const el = rootEl.value;
  if (!el) return;
  const rect = el.getBoundingClientRect();
  const margin = 8;
  const spaceBelow = window.innerHeight - rect.bottom - margin;
  const spaceAbove = rect.top - margin;
  // 内容高度量到了（弹层已渲染）就按真实高度决定朝上还是朝下，
  // 量不到时（首帧）先按 160px 估，nextTick 里会再纠正一次，不会闪
  const contentHeight = popEl.value ? popEl.value.scrollHeight + 10 : 0;
  let placeAbove;
  if (contentHeight) {
    if (contentHeight <= spaceBelow) placeAbove = false;
    else if (contentHeight <= spaceAbove) placeAbove = true;
    else placeAbove = spaceAbove > spaceBelow;
  } else {
    placeAbove = spaceBelow < 160 && spaceAbove > spaceBelow;
  }
  const minWidth = Math.max(120, Math.round(rect.width));
  const maxWidth = Math.max(minWidth, Math.min(440, window.innerWidth - margin * 2));
  const style = {
    left: `${Math.max(margin, Math.min(Math.round(rect.left), window.innerWidth - margin - minWidth))}px`,
    minWidth: `${minWidth}px`,
    maxWidth: `${maxWidth}px`,
    maxHeight: `${Math.max(140, Math.min(320, placeAbove ? spaceAbove : spaceBelow))}px`,
  };
  // 上翻时用 bottom 定位，不需要先量出弹层高度
  if (placeAbove) style.bottom = `${Math.round(window.innerHeight - rect.top + 4)}px`;
  else style.top = `${Math.round(rect.bottom + 4)}px`;
  popStyle.value = style;
}

function scrollActiveIntoView() {
  const el = popEl.value?.querySelector(".selbox-opt.is-active");
  el?.scrollIntoView({ block: "nearest" });
}

function firstEnabled() {
  return items.value.findIndex((item) => !item.disabled);
}

function lastEnabled() {
  for (let i = items.value.length - 1; i >= 0; i -= 1) {
    if (!items.value[i].disabled) return i;
  }
  return -1;
}

/* ---------------------------------------------------------------- 开关 */
function onDocPointerDown(event) {
  if (rootEl.value?.contains(event.target) || popEl.value?.contains(event.target)) return;
  closePop();
}

function openPop() {
  if (props.disabled || open.value || !items.value.length) return;
  open.value = true;
  const selected = items.value.findIndex((item) => item.value === props.modelValue && !item.disabled);
  activeIndex.value = selected >= 0 ? selected : firstEnabled();
  updatePosition();
  document.addEventListener("pointerdown", onDocPointerDown, true);
  window.addEventListener("scroll", updatePosition, true);
  window.addEventListener("resize", updatePosition);
  // 焦点固定在触发器上：键盘事件都走这里，弹层里的选项不参与 Tab 序列。
  // 显式 focus 是因为 Safari 点按钮不给焦点，不补这一下键盘就用不了
  rootEl.value?.querySelector("button")?.focus();
  nextTick(() => {
    updatePosition();
    scrollActiveIntoView();
  });
}

function closePop(refocus = false) {
  if (!open.value) return;
  open.value = false;
  document.removeEventListener("pointerdown", onDocPointerDown, true);
  window.removeEventListener("scroll", updatePosition, true);
  window.removeEventListener("resize", updatePosition);
  if (refocus) rootEl.value?.querySelector("button")?.focus();
}

function toggle() {
  if (open.value) closePop();
  else openPop();
}

function choose(item) {
  if (!item || item.disabled) return;
  // 先更新再发 change：调用方的 change 处理里读到的已经是新值
  emit("update:modelValue", item.value);
  emit("change", item.value);
  closePop(true);
}

/* ---------------------------------------------------------------- 键盘 */
function moveActive(step) {
  const list = items.value;
  if (!list.length) return;
  let index = activeIndex.value;
  for (let i = 0; i < list.length; i += 1) {
    index = (index + step + list.length) % list.length;
    if (!list[index].disabled) {
      activeIndex.value = index;
      break;
    }
  }
  scrollActiveIntoView();
}

function onKeydown(event) {
  if (props.disabled) return;
  const { key } = event;

  if (!open.value) {
    if (key === "Enter" || key === " " || key === "ArrowDown" || key === "ArrowUp") {
      // 拦掉默认行为：button 的 Enter / 空格本来会再触发一次 click
      event.preventDefault();
      event.stopPropagation();
      openPop();
    }
    return;
  }

  switch (key) {
    case "ArrowDown":
      event.preventDefault();
      event.stopPropagation();
      moveActive(1);
      break;
    case "ArrowUp":
      event.preventDefault();
      event.stopPropagation();
      moveActive(-1);
      break;
    case "Home":
      event.preventDefault();
      event.stopPropagation();
      activeIndex.value = firstEnabled();
      scrollActiveIntoView();
      break;
    case "End":
      event.preventDefault();
      event.stopPropagation();
      activeIndex.value = lastEnabled();
      scrollActiveIntoView();
      break;
    case "Enter":
    case " ":
      event.preventDefault();
      event.stopPropagation();
      choose(items.value[activeIndex.value]);
      break;
    case "Escape":
      event.preventDefault();
      event.stopPropagation();
      closePop(true);
      break;
    case "Tab":
      // 让焦点正常离开，但弹层要收掉
      closePop();
      break;
    default:
      break;
  }
}

onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", onDocPointerDown, true);
  window.removeEventListener("scroll", updatePosition, true);
  window.removeEventListener("resize", updatePosition);
});
</script>

<style scoped>
/* 外壳只做「盒子」：高度 / 内边距 / 边框 / 底色全部来自调用方的类，
   这样替换前后布局一致。里面那个 button 铺满外壳、去掉自己的默认外观 */
.selbox {
  display: inline-flex;
  align-items: stretch;
  min-width: 0;
  overflow: hidden;
}

.selbox.is-disabled {
  opacity: 0.5;
}

.selbox-trigger {
  display: flex;
  flex: 1 1 auto;
  align-items: center;
  gap: 4px;
  min-width: 0;
  width: 100%;
  height: 100%;
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  overflow: hidden;
}

.selbox.is-disabled .selbox-trigger {
  cursor: default;
}

/* 原生 select 聚焦时调用方的 :focus 规则匹配不到了，
   这里统一给外壳描一圈强调色 */
.selbox:focus-within {
  border-color: var(--c-accent);
}

.selbox-trigger:focus {
  outline: none;
}

.selbox-label {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.selbox-label.is-empty {
  color: var(--c-muted);
}

.selbox-caret {
  flex: 0 0 auto;
  width: 10px;
  height: 10px;
  opacity: 0.55;
  transition: transform 0.15s ease;
}

.selbox.is-open .selbox-caret {
  transform: rotate(180deg);
}

/* 弹层：和菜单弹层（.cm-pop）同一套观感，颜色全走令牌，
   二十套主题都不需要单独适配 */
.selbox-pop {
  position: fixed;
  z-index: 6000;
  padding: 4px;
  overflow-y: auto;
  overscroll-behavior: contain;
  border: 1px solid var(--c-line-strong);
  border-radius: 9px;
  background: var(--c-panel);
  box-shadow: 0 14px 32px var(--c-shadow);
  color: var(--c-text);
  font-size: 12px;
}

.selbox-opt {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 6px 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.selbox-opt.is-active {
  background: var(--c-hover);
}

.selbox-opt.is-selected {
  color: var(--c-accent);
}

.selbox-opt.is-selected.is-active {
  background: var(--c-accent-weak);
}

.selbox-opt.is-empty {
  color: var(--c-muted);
}

.selbox-opt:disabled {
  cursor: default;
  opacity: 0.45;
}

.selbox-check {
  flex: 0 0 auto;
  width: 11px;
  height: 9px;
  color: var(--c-accent);
}

.selbox-opt-label {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
