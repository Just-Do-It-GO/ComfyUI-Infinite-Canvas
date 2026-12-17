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
        :class="{ 'has-filter': filterable }"
        role="listbox"
        :style="popStyle"
        @mousedown.prevent
        @click.stop
      >
        <!-- 检索框：选项多的下拉（模型 / LoRA 列表）靠它过滤。
             filterable 才渲染，普通下拉行为完全不变。
             sticky 定位让它始终贴在弹层顶部，选项区滚多远它都不动 -->
        <div v-if="filterable" class="selbox-filter">
          <input
            ref="filterEl"
            v-model="query"
            class="selbox-filter-input"
            type="text"
            placeholder="输入以筛选…"
            spellcheck="false"
            @keydown.stop="onFilterKeydown"
          />
        </div>
        <button
          v-for="(item, index) in visibleItems"
          :key="item.value"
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
        <p v-if="filterable && !visibleItems.length" class="selbox-empty">没有匹配项</p>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";

const props = defineProps({
  modelValue: { type: [String, Number], default: "" },
  // 字符串数组，或 { value, label, disabled } 对象数组
  options: { type: Array, default: () => [] },
  disabled: { type: Boolean, default: false },
  // 弹层顶部带检索框，按 label 子串过滤（不区分大小写）。
  // 选项多的下拉（模型 / LoRA / 工作流列表）建议开启
  filterable: { type: Boolean, default: false },
});

const emit = defineEmits(["update:modelValue", "change"]);

// 外壳（带调用方类名的那个 div）：定位和「点外面关掉」都以它为准
const rootEl = ref(null);
const popEl = ref(null);
const filterEl = ref(null);
const open = ref(false);
const activeIndex = ref(-1);
const popStyle = ref({});
// 检索关键字：只在 filterable 且有检索框时生效
const query = ref("");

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

// 过滤后的选项列表：空关键字不过滤；activeIndex 始终索引这个列表
const visibleItems = computed(() => {
  const keyword = query.value.trim().toLowerCase();
  if (!props.filterable || !keyword) return items.value;
  return items.value.filter((item) => item.label.toLowerCase().includes(keyword));
});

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
// 弹层打开期间锁定的朝向：null = 还没定，"above" / "below" = 打开时定的。
// 定了就不再随内容高度变——否则用户一输入过滤，列表变短、下方空间“够”了，
// 弹层会突然跳到触发器下面去，视线被弹走
const lockedPlacement = ref(null);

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
  if (lockedPlacement.value) {
    // 打开时已定朝向：锁定，不随过滤后的列表高度重新计算
    placeAbove = lockedPlacement.value === "above";
  } else if (contentHeight) {
    if (contentHeight <= spaceBelow) placeAbove = false;
    else if (contentHeight <= spaceAbove) placeAbove = true;
    else placeAbove = spaceAbove > spaceBelow;
    lockedPlacement.value = placeAbove ? "above" : "below";
  } else {
    placeAbove = spaceBelow < 160 && spaceAbove > spaceBelow;
  }
  const minWidth = Math.max(120, Math.round(rect.width));
  const maxWidth = Math.max(minWidth, Math.min(440, window.innerWidth - margin * 2));
  // 高度按内容实际需要的空间给（上限 320），不是一上来就撑满可用空间。
  // 收缩动画的前提是「过滤后的 DOM 已经渲染」——Vue 在同一个 nextTick 里
  // 先 patch 列表再跑我们的回调，所以这里量到的就是新列表；
  // 行高从真实 DOM 量（.selbox-opt 的实际 offsetHeight），别硬编码
  const optEl = popEl.value?.querySelector(".selbox-opt");
  const optRowHeight = optEl ? optEl.offsetHeight : 30;
  const optCount = visibleItems.value.length;
  const optHeight = optCount * optRowHeight;
  const filterHeight = props.filterable
    ? Math.ceil(popEl.value?.querySelector(".selbox-filter")?.offsetHeight || 0)
    : 0;
  // 有过滤时弹层是 overflow: hidden（见样式），内容高度必须完全精确，
  // 差一个像素都不给滚。检索框上下 padding 6/4 + 边框 1 = 11，
  // 选项区首尾各 4px 边距；没有过滤时弹层 overflow-y: auto，+2 兜底即可
  const listPadding = props.filterable ? 15 : 2;
  const wantedHeight = Math.min(320, optHeight + filterHeight + listPadding);
  // 可用空间下限放宽到 wantedHeight：内容装得下时绝不压缩，
  // 只有内容超高（超过 320 上限或视口实在放不下）才让 overflow 滚动。
  // 之前 Math.max(140, ...) 会在小视口里把本来就装得下的列表压出滚动条
  const availableHeight = Math.max(wantedHeight, placeAbove ? spaceAbove : spaceBelow);
  const style = {
    left: `${Math.max(margin, Math.min(Math.round(rect.left), window.innerWidth - margin - minWidth))}px`,
    minWidth: `${minWidth}px`,
    maxWidth: `${maxWidth}px`,
  };
  // 高度直接写 height 而不是 max-height：过渡期间 max-height 一旦大于内容
  // 实际高度，浏览器就按内容渲染，max-height 的过渡值根本看不出来，
  // 列表从 10 条变 2 条时内容立刻塌缩、容器再慢慢收——两段动作，
  // 用户看到的就是「先跳小再缩」。写死 height 后容器和过渡完全同步。
  // 带过滤时高度已按内容精确算足（overflow: hidden 不需要滚动），
  // 无过滤时内容超高才靠 overflow-y: auto 滚动
  style.height = `${Math.min(wantedHeight, availableHeight)}px`;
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
  return visibleItems.value.findIndex((item) => !item.disabled);
}

function lastEnabled() {
  for (let i = visibleItems.value.length - 1; i >= 0; i -= 1) {
    if (!visibleItems.value[i].disabled) return i;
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
  // 每次打开都清空检索词：上次筛到一半的状态不该带进来
  query.value = "";
  open.value = true;
  const selected = visibleItems.value.findIndex(
    (item) => String(item.value) === String(props.modelValue) && !item.disabled
  );
  activeIndex.value = selected >= 0 ? selected : firstEnabled();
  updatePosition();
  document.addEventListener("pointerdown", onDocPointerDown, true);
  window.addEventListener("scroll", updatePosition, true);
  window.addEventListener("resize", updatePosition);
  // 焦点固定在触发器上：键盘事件都走这里，弹层里的选项不参与 Tab 序列。
  // 显式 focus 是因为 Safari 点按钮不给焦点，不补这一下键盘就用不了。
  // 有检索框时焦点给检索框：打字即筛选，回车 / 方向键由检索框转发给弹层。
  // 检索框是 v-if 渲染的，open 置 true 后它要到 nextTick 才存在，焦点必须延后给
  if (props.filterable) {
    nextTick(() => filterEl.value?.focus());
  } else {
    rootEl.value?.querySelector("button")?.focus();
  }
  nextTick(() => {
    updatePosition();
    scrollActiveIntoView();
  });
}

function closePop(refocus = false) {
  if (!open.value) return;
  open.value = false;
  // 关闭后解除朝向锁定：下次打开按当时的空间重新决定朝上还是朝下
  lockedPlacement.value = null;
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
  const list = visibleItems.value;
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

// 检索框里的键盘：上下选择、回车确认、Esc 关闭都照常工作，
// 其余字符交给 v-model 走过滤。检索词变化时 activeIndex 归零重算
watch(query, () => {
  if (!open.value) return;
  activeIndex.value = firstEnabled();
  nextTick(() => {
    updatePosition();
    scrollActiveIntoView();
  });
});

function onFilterKeydown(event) {
  const { key } = event;
  event.stopPropagation();
  switch (key) {
    case "ArrowDown":
      event.preventDefault();
      moveActive(1);
      break;
    case "ArrowUp":
      event.preventDefault();
      moveActive(-1);
      break;
    case "Home":
      event.preventDefault();
      activeIndex.value = firstEnabled();
      scrollActiveIntoView();
      break;
    case "End":
      event.preventDefault();
      activeIndex.value = lastEnabled();
      scrollActiveIntoView();
      break;
    case "Enter":
      event.preventDefault();
      choose(visibleItems.value[activeIndex.value]);
      break;
    case "Escape":
      event.preventDefault();
      closePop(false);
      break;
    case "Tab":
      closePop();
      break;
    default:
      break;
  }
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
      choose(visibleItems.value[activeIndex.value]);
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
  /* 弹层高度随过滤结果变化时平滑过渡，不再硬生生跳变。
     过渡的是 height（updatePosition 里写死的目标高度），
     不是 max-height——内容塌缩和容器收高必须同一帧起步，
     否则用户看到的就是「先跳小、再缩一遍」两段动作 */
  transition: height 0.18s ease, opacity 0.15s ease;
}

/* 检索过滤时选项的进出场：新出现的选项淡入 + 轻微上移，
   避免列表长度突变带来的视觉跳变。key 用 item.value 保证
   过滤后同一选项复用 DOM 节点，Vue 只做增量移动 */
.selbox-opt {
  transition: background 0.12s ease, color 0.12s ease;
}

@keyframes selbox-opt-in {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.selbox-pop.has-filter .selbox-opt {
  animation: selbox-opt-in 0.15s ease backwards;
}

/*  stagger 动画延迟：按索引递增，最多 8 项，避免长列表尾部等太久 */
.selbox-pop.has-filter .selbox-opt:nth-child(n + 9) {
  animation-delay: 0.08s;
}

/* 带检索框时弹层内部纵向排：检索框 sticky 钉在顶部，
   选项区随弹层一起滚（弹层本身 overflow-y: auto 负责滚动），
   检索框跟着滚走就不对了，所以它必须 sticky */
.selbox-pop.has-filter {
  display: flex;
  flex-direction: column;
  padding: 0;
}

.selbox-filter {
  position: sticky;
  top: 0;
  z-index: 1;
  flex: 0 0 auto;
  padding: 6px 6px 4px;
  border-bottom: 1px solid var(--c-line);
  /* sticky 元素滚动时底下透出选项文字。玻璃主题下 --c-panel 只有 0.55
     透明度，blur 只能糊掉边缘、大字依然透过来。纯色底不用 color-mix
     （混合后 alpha 会乘回去，还是半透），直接垫 --c-bg 实色再叠一层
     78% 的 --c-panel 保留主题色调，合计接近不透明 */
  background: linear-gradient(color-mix(in srgb, var(--c-panel) 78%, transparent), color-mix(in srgb, var(--c-panel) 78%, transparent)), var(--c-bg);
  backdrop-filter: blur(12px) saturate(130%);
  -webkit-backdrop-filter: blur(12px) saturate(130%);
}

.selbox-filter-input {
  width: 100%;
  padding: 5px 8px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: var(--c-input-bg);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
}

.selbox-filter-input:focus {
  border-color: var(--c-border-strong);
}

.selbox-filter-input::placeholder {
  color: var(--c-muted);
}

/* 检索框下面的选项区：占满剩余高度、单独滚动。
   用直接子选择器包住检索框之后的所有选项 + 空态提示 */
.selbox-pop.has-filter > .selbox-opt,
.selbox-pop.has-filter > .selbox-empty {
  flex-shrink: 0;
}

.selbox-pop.has-filter > .selbox-opt:first-of-type {
  margin-top: 4px;
}

.selbox-pop.has-filter > .selbox-opt:last-of-type {
  margin-bottom: 4px;
}

/* 带过滤时弹层不自己滚：高度由 updatePosition 按「检索框 + 选项数 × 行高 + 边距」
   精确算足，天然不溢出。overflow-y: auto 配合固定 height，内容只要差几个像素
   （首尾 4px 边距、sticky 边框）就冒出一条没意义的滚动条——3 个选项也能滚就是它 */
.selbox-pop.has-filter {
  overflow-y: hidden;
}

.selbox-empty {
  margin: 0;
  padding: 10px 8px;
  color: var(--c-muted);
  font-size: 11px;
  text-align: center;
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
