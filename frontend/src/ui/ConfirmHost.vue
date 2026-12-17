<template>
  <!-- 统一二次确认：跟着鼠标位置弹的小气泡。
       全站所有「删除 / 清空 / 覆盖」都走这里，样式和按键行为只维护一份。
       没有遮罩变暗，气泡贴在用户刚点下去的地方，视线不用离开正在操作的东西 -->
  <Teleport to="body">
    <!-- 磨砂层：不带任何过渡，出现即满 opacity。
         Chrome 对「正在做 opacity 过渡」的元素会推迟它的 backdrop-filter
         生效（录屏 + 对照实验证实：自身 opacity 动画期间背景完全不糊），
         所以这层不能淡入，必须第一帧就是糊的。气泡内容层的缩放/淡入
         照旧走 cf 过渡，磨砂垫在底下不受影响。
         普通主题下这层完全透明无副作用 -->
    <div v-if="confirmState.open" class="cf-glass" :style="glassStyle" aria-hidden="true"></div>
    <Transition name="cf" @after-leave="pos.ready = false">
      <div v-if="confirmState.open" class="cf-layer" @pointerdown.self="cancelConfirm">
        <div
          ref="boxEl"
          class="cf-box confirm-dialog"
          :class="{ 'is-placing': !pos.ready }"
          role="dialog"
          :aria-label="opt.title"
          :style="boxStyle"
        >
          <p class="cf-title">{{ opt.title }}</p>
          <p v-if="opt.text" class="cf-text">{{ opt.text }}</p>

          <label v-if="opt.checkbox" class="cf-check">
            <input v-model="checked" type="checkbox" />
            <span>{{ opt.checkbox.label }}</span>
          </label>
          <p v-if="opt.checkbox && hintText" class="cf-hint">{{ hintText }}</p>

          <input
            v-if="opt.input"
            ref="inputEl"
            v-model="value"
            class="cf-input"
            type="text"
            spellcheck="false"
            :placeholder="opt.input.placeholder"
            :maxlength="opt.input.maxlength || undefined"
            @keydown.stop
          />

          <div class="cf-actions">
            <button class="cf-btn" type="button" @click="cancelConfirm">
              {{ opt.cancelText }}
            </button>
            <button
              class="cf-btn"
              :class="opt.danger ? 'is-danger' : 'is-primary'"
              type="button"
              :disabled="submitDisabled"
              @click="submit"
            >
              {{ opt.confirmText }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { answerConfirm, cancelConfirm, confirmState } from "../shared/confirm.js";

// 光标和气泡之间留的空隙
const GAP = 8;
// 气泡离视口边缘至少留的距离
const MARGIN = 12;
// 气泡右边缘比光标再往右探一点：确认按钮正好落在光标下方
const INSET = 14;

const opt = computed(() => confirmState.options || {});
const checked = ref(false);
const value = ref("");
const inputEl = ref(null);
const boxEl = ref(null);

// left / top 是算出来的最终位置；origin 让缩放动画从光标那一侧长出来
const pos = reactive({ left: 0, top: 0, origin: "0 0", ready: false });
// 气泡的实测尺寸：玻璃磨砂层 .cf-glass 要和它同宽同高，
// 气泡内容（标题 / 正文 / 输入框）会变，用 ResizeObserver 跟着量
const boxSize = reactive({ width: 0, height: 0 });

const boxStyle = computed(() => ({
  left: `${pos.left}px`,
  top: `${pos.top}px`,
  transformOrigin: pos.origin,
}));

// 磨砂层用同一位置 + 实测尺寸（不带 transformOrigin，它不参与缩放动画）
const glassStyle = computed(() => ({
  left: `${pos.left}px`,
  top: `${pos.top}px`,
  width: `${boxSize.width}px`,
  height: `${boxSize.height}px`,
}));

const hintText = computed(() => {
  const hint = opt.value.checkbox?.hint;
  if (typeof hint === "function") return hint(checked.value) || "";
  return hint || "";
});

const submitDisabled = computed(
  () => !!opt.value.input?.required && !String(value.value).trim()
);

// 按锚点摆位：右对齐到光标（确认按钮就长在光标下方，鼠标几乎不用移），
// 右边界放不下就整块往左推；下方放不下翻到上方，两边都放不下贴底边
async function place() {
  await nextTick();
  const el = boxEl.value;
  if (!el) return;

  // 用 offsetWidth/Height 而不是 getBoundingClientRect：
  // 入场动画带 scale，rect 量到的是缩放后的尺寸，气泡会偏半个缩放差
  const width = el.offsetWidth;
  const height = el.offsetHeight;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const anchor = confirmState.anchor || { x: vw / 2, y: vh / 2 };

  const maxLeft = Math.max(MARGIN, vw - width - MARGIN);
  const left = Math.min(Math.max(anchor.x - width + INSET, MARGIN), maxLeft);

  let top = anchor.y + GAP;
  let below = true;
  if (top + height > vh - MARGIN) {
    const above = anchor.y - GAP - height;
    if (above >= MARGIN) {
      top = above;
      below = false;
    } else {
      top = Math.max(MARGIN, vh - height - MARGIN);
    }
  }

  // 光标在气泡横向范围内时，缩放原点对准光标；被视口夹住时退到最近的那条边
  const originX = Math.min(Math.max(anchor.x - left, 0), width);
  pos.left = left;
  pos.top = top;
  pos.origin = `${originX}px ${below ? 0 : height}px`;
  pos.ready = true;
}

// 每次打开都按 options 重置：勾选默认值、输入框初值，并重新摆位
watch(
  () => confirmState.open,
  async (open) => {
    if (!open) return;
    checked.value = !!opt.value.checkbox?.checked;
    value.value = opt.value.input?.value ?? "";
    // 先藏一帧再摆位：不藏的话会先在左上角闪一下。窗口 resize 时不藏，避免闪
    pos.ready = false;
    // 必须等摆完位再聚焦：量尺寸那一帧气泡还是 visibility: hidden，
    // 隐藏元素聚焦不进去，得等它真的可见了再 focus + 全选
    await place();
    await nextTick();
    if (opt.value.input) {
      inputEl.value?.focus();
      inputEl.value?.select();
    }
  }
);

// 窗口尺寸变了气泡可能跑到屏幕外，重新摆一次
function onResize() {
  if (confirmState.open) place();
}

function submit() {
  if (submitDisabled.value) return;
  answerConfirm({ checked: checked.value, value: String(value.value) });
}

// Esc 取消、Enter 确认。挂在 window 捕获阶段，抢在画布 / 弹窗的按键处理之前。
// 其它按键一律放行：在捕获阶段 stopPropagation 会连输入框都收不到按键，没法打字。
// 画布快捷键那边靠 `role="dialog"` 认出「焦点在弹窗里」自己跳过（见 isUiSurface）
function onKeydown(event) {
  if (!confirmState.open) return;
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    cancelConfirm();
    return;
  }
  if (event.key === "Enter") {
    // 焦点在按钮上时交给按钮自己响应（Enter 会触发 click），避免一次按键执行两遍
    const active = document.activeElement;
    if (active instanceof HTMLElement && active.tagName === "BUTTON") return;
    event.preventDefault();
    event.stopPropagation();
    submit();
  }
}

// 气泡尺寸变化（标题 / 正文 / 输入框撑出来的高度不同）时同步给磨砂层
let sizeObserver = null;
watch(boxEl, (el) => {
  if (sizeObserver) {
    sizeObserver.disconnect();
    sizeObserver = null;
  }
  if (!el) return;
  const sync = () => {
    boxSize.width = el.offsetWidth;
    boxSize.height = el.offsetHeight;
  };
  sync();
  sizeObserver = new ResizeObserver(sync);
  sizeObserver.observe(el);
});

onMounted(() => {
  window.addEventListener("keydown", onKeydown, true);
  window.addEventListener("resize", onResize);
});
onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown, true);
  window.removeEventListener("resize", onResize);
  if (sizeObserver) sizeObserver.disconnect();
});
</script>

<style scoped>
/* 透明的一层，只负责「点外面就取消」，不再把整屏压暗 */
.cf-layer {
  position: fixed;
  inset: 0;
  /* 在画布（≤15）、通用弹窗（18/20）之上，轻提示（3000）之下 */
  z-index: 40;
}

/* 玻璃主题的磨砂载体：独立一层，不参与气泡的缩放/位移动画，
   也不能有任何 opacity 过渡——Chrome 对正在做 opacity 过渡的元素会
   推迟它的 backdrop-filter 生效（对照实验证实），所以这层出现即满 opacity。
   z-index 必须和 .cf-layer 一致（40）：layer 的 z-index 创建了堆叠上下文，
   glass 若用 auto 会被压在下层，磨砂永远显示不出来。DOM 顺序 glass 在前，
   同层级下先绘制 glass、后绘制 layer，气泡正好盖在磨砂上。
   普通主题下这层完全透明无副作用。
   pointer-events: none 让点击穿透到下面的 .cf-layer */
.cf-glass {
  position: fixed;
  pointer-events: none;
  border-radius: 10px;
  z-index: 40;
}

/* 小气泡：尺寸和原来的「清空对话」确认框一个量级，
   鼠标点完按钮往下挪十来像素就能落到确认 / 取消上 */
.cf-box {
  position: fixed;
  width: min(248px, calc(100vw - 24px));
  max-height: calc(100vh - 24px);
  overflow: auto;
  padding: 10px 11px 9px;
  border: 1px solid var(--c-line-strong);
  border-radius: 10px;
  background: var(--c-surface-3);
  box-shadow: 0 12px 28px var(--c-shadow);
  color: var(--c-text);
}

/* 量尺寸的那一帧先藏起来，避免气泡从左上角闪一下 */
.cf-box.is-placing {
  visibility: hidden;
}

.cf-title {
  margin: 0;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  /* 长文件名（删除确认里常见）在任意字符处折行，
     不撑破气泡也不出横向滚动条 */
  overflow-wrap: anywhere;
  word-break: break-word;
}

.cf-text {
  margin: 3px 0 0;
  color: var(--c-muted);
  font-size: 11px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.cf-check {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 8px;
  color: var(--c-text);
  font-size: 11.5px;
  line-height: 1.45;
  cursor: pointer;
}

.cf-check input {
  margin: 2px 0 0;
  accent-color: var(--c-accent);
}

.cf-hint {
  margin: 3px 0 0;
  color: var(--c-muted);
  font-size: 10.5px;
  line-height: 1.45;
}

.cf-input {
  width: 100%;
  margin-top: 8px;
  padding: 5px 8px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: var(--c-input-bg);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
}

.cf-input:focus {
  border-color: var(--c-border-strong);
}

.cf-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  margin-top: 9px;
}

.cf-btn {
  padding: 3px 10px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: var(--c-surface);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11.5px;
  line-height: 1.4;
  cursor: pointer;
  transition: border-color 0.12s ease, background 0.12s ease, color 0.12s ease;
}

.cf-btn:hover {
  color: var(--c-text);
  border-color: var(--c-line-strong);
}

.cf-btn.is-primary {
  border-color: transparent;
  background: var(--c-accent);
  color: var(--c-on-accent);
  font-weight: 600;
}

.cf-btn.is-primary:hover {
  background: color-mix(in srgb, var(--c-accent) 88%, #fff);
  color: var(--c-on-accent);
}

.cf-btn.is-danger {
  color: var(--c-danger);
  border-color: var(--c-danger);
}

.cf-btn.is-danger:hover {
  background: var(--c-danger);
  color: var(--c-surface);
  border-color: var(--c-danger);
}

.cf-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.cf-btn:disabled:hover {
  background: var(--c-surface);
  border-color: var(--c-line);
  color: var(--c-muted);
}

/* 从光标那一侧轻微放大出现，和画布上其它浮层保持同一节奏 */
.cf-enter-active,
.cf-leave-active {
  transition: opacity 0.13s ease;
}

.cf-enter-active .cf-box,
.cf-leave-active .cf-box {
  transition: transform 0.13s ease;
}

.cf-enter-from,
.cf-leave-to {
  opacity: 0;
}

.cf-enter-from .cf-box,
.cf-leave-to .cf-box {
  transform: scale(0.94);
}
</style>
