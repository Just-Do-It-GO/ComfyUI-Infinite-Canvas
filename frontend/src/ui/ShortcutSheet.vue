<template>
  <div class="shortcut-sheet">
    <header class="sc-head">
      <div class="sc-head-main">
        <!-- 常驻开关：和提示词 / 资产库 / 日志 面板同一个位置、同一个图标 -->
        <button
          class="sc-pin"
          :class="{ 'is-on': pinned }"
          type="button"
          :title="pinned ? '取消常驻' : '常驻面板'"
          @click.stop="emit('toggle-pin')"
        >
          <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">
            <path d="M12 17v5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            <path
              d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </button>
        <span class="sc-title">快捷键</span>
        <span class="sc-count">{{ total }} 个</span>
        <button v-if="hasCustom" class="sc-reset-all" type="button" @click="resetAll">
          恢复默认
        </button>
      </div>

      <!-- 平台切换：默认 Windows（多数用户），可切到 Mac 核对键位 -->
      <div class="sc-plat" role="group" aria-label="键位平台">
        <button
          v-for="p in PLATFORMS"
          :key="p.id"
          type="button"
          class="sc-plat-btn"
          :class="{ 'is-active': platform === p.id }"
          :title="p.tip"
          @click="platform = p.id"
        >
          {{ p.label }}
        </button>
      </div>
      <button
        class="sc-close"
        type="button"
        title="关闭（Esc）"
        @click="emit('close')"
      >
        <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
          <path
            d="M6 6l12 12M18 6L6 18"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
          />
        </svg>
      </button>
    </header>

    <!-- 按作用域分组：同一组里的键都在同一个上下文生效，避免和别处的同键混淆 -->
    <!--
      两列纵向堆叠，而不是 CSS 多列：多列在固定高度下会把超出的内容
      推到第三列（横向溢出到屏幕外），后面的分组就直接看不见了。
      分组按实测高度分配给较矮的一列，两列才会等高、不留大块空白。
    -->
    <div ref="bodyEl" class="sc-body" @wheel.stop>
      <div v-for="(col, ci) in columns" :key="ci" class="sc-col">
        <section
          v-for="group in col"
          :key="group.id"
          class="sc-group"
          :data-group="group.id"
        >
          <h4 class="sc-group-title">
            {{ group.label }}
            <span v-if="group.hint" class="sc-group-hint">{{ group.hint }}</span>
          </h4>
          <ul class="sc-list">
            <li
              v-for="(item, i) in group.items"
              :key="item.id || `${group.id}-${i}`"
              class="sc-item"
            >
              <!--
                手势类：只有前面的修饰键是可点的按钮，手势词留在按钮外面。
                这样鼠标移入时高亮只罩住「能改的那一格」，不会连手势词一起框住。
              -->
              <template v-if="item.bindable && isGestureAction(item)">
                <span class="sc-gesture-combo">
                  <button
                    class="sc-combo"
                    :class="{
                      'is-recording': recordingId === item.id,
                      'is-custom': isCustomized(item.id),
                    }"
                    type="button"
                    :title="
                      recordingId === item.id
                        ? '按 Esc 取消，Backspace 恢复默认'
                        : '点击改前面的修饰键'
                    "
                    @click="startRecord(item)"
                  >
                    <kbd v-if="recordingId === item.id" class="sc-key is-live">按键…</kbd>
                    <kbd v-else class="sc-key">{{ keyLabel(modifierOf(item), platform) }}</kbd>
                  </button>
                  <span class="sc-plus">+</span>
                  <span class="sc-gesture">{{ gestureTokenOf(item) }}</span>
                </span>
              </template>

              <!-- 纯键盘动作：整组键帽是一个按钮，点一下进入录制 -->
              <button
                v-else-if="item.bindable"
                class="sc-combo"
                :class="{
                  'is-recording': recordingId === item.id,
                  'is-custom': isCustomized(item.id),
                }"
                type="button"
                :title="
                  recordingId === item.id
                    ? '按 Esc 取消，Backspace 恢复默认'
                    : '点击改键'
                "
                @click="startRecord(item)"
              >
                <template v-if="recordingId === item.id">
                  <kbd class="sc-key is-live">按键…</kbd>
                </template>
                <template v-else>
                  <template v-for="(token, k) in item.shown[0]" :key="k">
                    <kbd v-if="!isGestureWord(token)" class="sc-key">{{ keyLabel(token, platform) }}</kbd>
                    <span v-else class="sc-gesture">{{ token }}</span>
                    <span v-if="k < item.shown[0].length - 1" class="sc-plus">+</span>
                  </template>
                </template>
              </button>
              <span v-else class="sc-combo is-static">
                <template v-for="(token, k) in item.shown[0]" :key="k">
                  <kbd v-if="!isGestureWord(token)" class="sc-key">{{ keyLabel(token, platform) }}</kbd>
                  <span v-else class="sc-gesture">{{ token }}</span>
                  <span v-if="k < item.shown[0].length - 1" class="sc-plus">+</span>
                </template>
              </span>

              <!-- 备选键紧跟在主键后面：Delete / Backspace -->
              <span v-for="(combo, ci2) in item.shown.slice(1)" :key="ci2" class="sc-alt">
                <span class="sc-alt-sep">/</span>
                <span class="sc-keys">
                  <template v-for="(token, k) in combo" :key="k">
                    <kbd v-if="!isGestureWord(token)" class="sc-key">{{ keyLabel(token, platform) }}</kbd>
                    <span v-else class="sc-gesture">{{ token }}</span>
                    <span v-if="k < combo.length - 1" class="sc-plus">+</span>
                  </template>
                </span>
              </span>

              <span class="sc-label">{{ item.label }}</span>

              <button
                v-if="item.bindable && isCustomized(item.id)"
                class="sc-reset"
                type="button"
                title="恢复这一条的默认键位"
                @click.stop="resetItem(item)"
              >
                ↺
              </button>
            </li>
          </ul>
        </section>
      </div>
    </div>

    <footer class="sc-foot">
      <span v-if="recordError" class="sc-error">{{ recordError }}</span>
      <span v-else-if="recordingId" class="sc-tip">
        {{ recordingGesture ? "按下要绑定的修饰键（Ctrl / Shift / Alt）" : "按下要绑定的键" }}，Esc 取消，Backspace 恢复默认
      </span>
      <span v-else class="sc-tip">
        点键帽可以改键；输入框里打字时不会触发画布快捷键
      </span>
      <!-- 导入导出：整份配置层面的操作，放右下角和提示同一行 -->
      <span class="sc-foot-tools">
        <button class="sc-tool" type="button" title="把当前键位导出成 JSON 文件" @click="doExport">
          导出
        </button>
        <button class="sc-tool" type="button" title="从 JSON 文件导入键位（整份替换）" @click="pickImport">
          导入
        </button>
        <input
          ref="fileEl"
          class="sc-file"
          type="file"
          accept="application/json,.json"
          @change="onFilePicked"
        />
      </span>
    </footer>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { GESTURE_TOKENS, keyLabel, SHORTCUT_GROUPS } from "../shared/keyboard/shortcuts.js";
import {
  comboFromEvent,
  effectiveCombos,
  exportKeymap,
  getAction,
  gestureComboFromEvent,
  gestureTokenOf,
  hasCustom,
  importKeymap,
  isCustomized,
  isGestureAction,
  resetAllCombos,
  resetCombo,
  setCombo,
} from "../shared/keyboard/keymap.js";
import { keyOf } from "../shared/utils/keys.js";
import { toast } from "../shared/useToast.js";

const props = defineProps({
  // 面板是否常驻：状态由 LibraryDock 统一持有，这里只负责显示和请求切换
  pinned: { type: Boolean, default: false },
});

const emit = defineEmits(["close", "toggle-pin"]);

// Windows 放第一个：绝大多数用户是 Windows，Mac 用户切一下就好
const PLATFORMS = [
  { id: "win", label: "Windows", tip: "显示 Ctrl / Alt 键位" },
  { id: "mac", label: "Mac", tip: "显示 ⌘ / ⌥ / ⌃ 键位" },
];

const platform = ref("win");

// 注册表 + 用户覆盖 = 实际显示的键位。改键后这里会自动重算
const groups = computed(() =>
  SHORTCUT_GROUPS.map((group) => ({
    ...group,
    items: group.items.map((item) => ({ ...item, shown: effectiveCombos(item) })),
  }))
);

// 手势词（"拖拽" / "拖节点" / "滚轮" / "双击空白"）不是按键，
// 不用键帽样式渲染，免得看起来像"按这个键"
function isGestureWord(token) {
  return GESTURE_TOKENS.has(token) || /^(双击|单击|拖拽|拖节点|滚轮)/.test(token);
}

// 手势组合里的修饰键（"Shift + 拖拽" 的 Shift）；手势词本身返回空串
function modifierOf(item) {
  const combo = item.shown?.[0] || [];
  return combo.find((token) => !isGestureWord(token)) || "";
}

const total = computed(() =>
  groups.value.reduce((sum, group) => sum + group.items.length, 0)
);

const bodyEl = ref(null);
// 每块卡片的实测高度（含间距）：文字折行会让实际高度差很多，
// 按条目数估算会把「预览图编辑」这种长卡片算矮，导致两列一高一矮。
const heights = ref({});

function measureGroups() {
  const el = bodyEl.value;
  if (!el) return;
  const map = {};
  el.querySelectorAll("[data-group]").forEach((node) => {
    // 卡片下外边距 10px 一并算进去，分配时才是真实占位
    map[node.dataset.group] = node.offsetHeight + 10;
  });
  heights.value = map;
}

onMounted(() => nextTick(measureGroups));
// 切平台会换键帽文案，改键会换键帽数量，宽度变化都可能引起折行，高度得重新量
watch(platform, () => nextTick(measureGroups));

// 分列：primary 分组固定进左列并按原顺序排在最前（用户指定的常用几组），
// 其余分组依次放进当前较矮的一列，两列才会等高、不留大块空白。
// 实测高度还没拿到时（首帧）先按条目数估一个，避免闪一下再跳。
const columns = computed(() => {
  const list = groups.value;
  const measured = heights.value;
  const ready = list.every((group) => measured[group.id]);
  const weightOf = (group) =>
    ready ? measured[group.id] : group.items.length * 26 + 40;
  const left = [];
  const right = [];
  let leftH = 0;
  let rightH = 0;
  for (const group of list) {
    if (group.primary || leftH <= rightH) {
      left.push(group);
      leftH += weightOf(group);
    } else {
      right.push(group);
      rightH += weightOf(group);
    }
  }
  return [left, right];
});

// ---------------------------------------------------------------- 改键

const recordingId = ref("");
const recordError = ref("");

// 正在录的是不是鼠标手势（这类只收修饰键）
const recordingGesture = computed(() => isGestureAction(getAction(recordingId.value)));

function startRecord(item) {
  if (!item.bindable) return;
  if (recordingId.value === item.id) {
    cancelRecord();
    return;
  }
  recordError.value = "";
  recordingId.value = item.id;
  window.addEventListener("keydown", onRecordKey, true);
  window.addEventListener("pointerdown", onRecordPointerDown, true);
}

function cancelRecord() {
  recordingId.value = "";
  recordError.value = "";
  window.removeEventListener("keydown", onRecordKey, true);
  window.removeEventListener("pointerdown", onRecordPointerDown, true);
}

// 点到别处就退出录制：包括点空白、点另一条键位
function onRecordPointerDown(event) {
  if (!recordingId.value) return;
  const target = event.target;
  if (!(target instanceof Element)) return;

  const combo = document.querySelector(".sc-combo.is-recording");
  if (combo) {
    // 点在正在录制的那一格上不算"点到别处"，交给它的 click 收尾（再点一下 = 取消）
    if (combo.contains(target)) return;
    // 复位类按钮也不在这里收：复位要「退出录制 + 恢复键位」一次做完，
    // 分成两步会先闪一下"已修改"的键位再跳回默认
    if (target.closest(".sc-reset") && combo.closest(".sc-item")?.contains(target)) return;
  }
  // 全局「恢复默认」同理，它自己也调了 cancelRecord
  if (target.closest(".sc-reset-all")) return;
  cancelRecord();
}

function commitCombo(id, combo) {
  const result = setCombo(id, combo);
  if (!result.ok) {
    recordError.value = result.error;
    return;
  }
  cancelRecord();
  nextTick(measureGroups);
}

// 只按修饰键的按键（Shift / Ctrl / Alt / ⌘）
const MODIFIER_KEYS = new Set(["Shift", "Control", "Alt", "Meta", "OS", "AltGraph"]);

function recordGesture(item, event) {
  const key = keyOf(event);
  if (!MODIFIER_KEYS.has(key)) {
    recordError.value = "拖拽手势只能改前面的修饰键（Ctrl / Shift / Alt）";
    return;
  }
  const combo = gestureComboFromEvent(event, gestureTokenOf(item));
  // 一个修饰键都没按：继续等，别把「光秃秃的拖拽」存进去
  if (!combo) return;
  // 选框走 Vue Flow 的 selectionKeyCode，它只认单个键名
  if (item.id === "canvas.selectBox" && combo.length > 2) {
    recordError.value = "选框手势只能用一个修饰键";
    return;
  }
  commitCombo(item.id, combo);
}

function onRecordKey(event) {
  if (!recordingId.value) return;
  // 录制期间独占键盘：既不让画布收到，也不让浏览器执行默认动作
  event.preventDefault();
  event.stopPropagation();
  event.stopImmediatePropagation();

  if (event.key === "Escape") {
    cancelRecord();
    return;
  }
  // Backspace / Delete 当作「恢复这一条的默认键位」
  if (event.key === "Backspace" || event.key === "Delete") {
    const id = recordingId.value;
    cancelRecord();
    resetCombo(id);
    nextTick(measureGroups);
    return;
  }

  const item = getAction(recordingId.value);
  if (isGestureAction(item)) {
    recordGesture(item, event);
    return;
  }

  const combo = comboFromEvent(event);
  // 只按了修饰键（Ctrl / Shift 等），继续等真正的键
  if (!combo) return;
  commitCombo(recordingId.value, combo);
}

function resetItem(item) {
  if (!item.id) return;
  // 点复位图标时如果还在录这一条，先把录制收掉，别让键帽继续停在「按键…」
  cancelRecord();
  resetCombo(item.id);
  nextTick(measureGroups);
}

function resetAll() {
  resetAllCombos();
  cancelRecord();
  nextTick(measureGroups);
}

// ---------------------------------------------------------------- 导入导出

const fileEl = ref(null);

function doExport() {
  const blob = new Blob([JSON.stringify(exportKeymap(), null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "infinite-canvas-keymap.json";
  document.body.appendChild(link);
  link.click();
  link.remove();
  // 立刻回收会让部分浏览器来不及下载，等一下再撤
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast("已导出键位配置");
}

function pickImport() {
  fileEl.value?.click();
}

async function onFilePicked(event) {
  const input = event.target;
  const file = input.files?.[0];
  // 清空 value：同一个文件再选一次也能触发 change
  input.value = "";
  if (!file) return;
  let text = "";
  try {
    text = await file.text();
  } catch {
    toast.error("读不了这个文件");
    return;
  }
  const result = importKeymap(text);
  if (!result.ok) {
    toast.error(result.error);
    return;
  }
  cancelRecord();
  nextTick(measureGroups);
  toast(
    result.skipped
      ? `已导入 ${result.count} 项，忽略 ${result.skipped} 项未知动作`
      : `已导入 ${result.count} 项键位`
  );
}

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onRecordKey, true);
  window.removeEventListener("pointerdown", onRecordPointerDown, true);
});
</script>

<style scoped>
.shortcut-sheet {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
  color: var(--c-text);
}

/* 窄屏（面板宽 min(720px, 56vw)）时宁可换行，也不要把标题挤成竖排。
   标题和列表之间不画分隔线：下面紧跟着卡片，多一条横线反而是噪音 */
.sc-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  padding: 12px 14px 10px;
}

.sc-head-main {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1 0 auto;
  min-width: 0;
}

.sc-title,
.sc-count,
.sc-reset-all {
  white-space: nowrap;
}

/* 销钉：和 LibraryDock 里的 .lib-pin 同款，作用域隔离所以在这里复刻一份 */
.sc-pin {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
  transition: color 0.18s ease, background-color 0.18s ease, border-color 0.18s ease;
}

.sc-pin:hover {
  color: var(--c-text);
  background: var(--c-hover);
}

.sc-pin.is-on {
  border-color: color-mix(in srgb, var(--accent-yellow) 45%, transparent);
  background: color-mix(in srgb, var(--accent-yellow) 14%, transparent);
  color: var(--accent-yellow);
}

.sc-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--c-strong-text);
}

.sc-count {
  font-size: 11px;
  color: var(--c-muted);
  font-variant-numeric: tabular-nums;
}

/* 有改动时才出现的全局复位 */
.sc-reset-all {
  margin-left: 2px;
  padding: 2px 7px;
  border: 1px solid var(--c-line);
  border-radius: 5px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  line-height: 1.4;
  cursor: pointer;
}

.sc-reset-all:hover {
  border-color: var(--c-border-strong);
  color: var(--c-text);
}

/* 平台切换：两段式小控件，比下拉更直接 */
.sc-plat {
  display: inline-flex;
  flex: 0 0 auto;
  padding: 2px;
  border: 1px solid var(--c-line);
  border-radius: 7px;
  background: var(--c-input-bg);
}

.sc-plat-btn {
  height: 20px;
  padding: 0 8px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  line-height: 1;
  cursor: pointer;
  transition: color 0.16s ease, background 0.16s ease;
}

.sc-plat-btn:hover {
  color: var(--c-text);
}

.sc-plat-btn.is-active {
  background: var(--c-accent-weak);
  color: var(--c-accent-ink);
}

.sc-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  /* 极窄时会被挤到第二行，钉在右端看着才像"关闭"而不是散落的图标 */
  margin-left: auto;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
}

.sc-close:hover {
  border-color: var(--c-border-strong);
  color: var(--c-text);
}

/* 两列并排，整体只纵向滚动 */
.sc-body {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 12px 12px 2px;
  overflow-y: auto;
}

.sc-col {
  flex: 1 1 0;
  min-width: 0;
}

/* 每个分组一张深色卡片：区块之间靠底色和圆角分开，比只靠标题更清楚 */
.sc-group {
  margin-bottom: 10px;
  padding: 10px 12px 12px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-inset);
}

.sc-group-title {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin: 0 0 8px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--c-muted);
}

.sc-group-hint {
  font-weight: 400;
  font-size: 10px;
  letter-spacing: 0;
  color: var(--c-muted-2);
}

.sc-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

/*
  一条快捷键一行：键帽 / 同义键 / 说明，全部排在同一行。
  说明用 flex:1 + min-width:0，长文案在自己的空间里折行，键帽永远留在左侧。
  纵向居中：说明折成两行时，键帽落在两行文字的中线上，不会吊在顶端。
*/
.sc-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 0;
  font-size: 12px;
  line-height: 1.5;
}

/* 键帽组：可改的是一个按钮，不可改的是同样排版的静态块 */
.sc-combo {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  flex: 0 0 auto;
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  color: inherit;
}

/*
  手势行：[修饰键按钮] + [手势词]。外面这层只负责把它们按 2px 间距拼起来，
  间距和普通键帽组一致；按钮只有修饰键那一格，所以移入高亮也只罩住那一格。
*/
.sc-gesture-combo {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  flex: 0 0 auto;
}

.sc-combo.is-static {
  cursor: default;
}

button.sc-combo {
  border-radius: 6px;
  cursor: pointer;
  outline: 1px dashed transparent;
  outline-offset: 2px;
}

button.sc-combo:hover {
  outline-color: var(--c-border-strong);
}

button.sc-combo.is-custom .sc-key {
  border-color: color-mix(in srgb, var(--accent-yellow) 55%, transparent);
  color: var(--accent-yellow);
}

button.sc-combo.is-recording {
  outline-color: var(--accent-yellow);
}

.sc-keys {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  flex: 0 0 auto;
}

.sc-key {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  border: 1px solid var(--c-border-strong);
  border-bottom-width: 2px;
  border-radius: 5px;
  background: var(--c-input-bg);
  color: var(--c-text);
  font-family: inherit;
  font-size: 11px;
  line-height: 1;
  white-space: nowrap;
}

/* 录制中：键帽换成提示文字，用虚线告诉用户这里正在等按键 */
.sc-key.is-live {
  min-width: 46px;
  border-style: dashed;
  color: var(--accent-yellow);
  animation: sc-blink 1s ease-in-out infinite;
}

/*
  手势词（拖拽 / 拖节点 / 双击空白 / 滚轮）不是键盘按键，
  所以不给它键帽的边框和底色，只留浅一档的文字——
  一眼能分出「这个要按键」和「这个是鼠标动作」。
*/
.sc-gesture {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 1px;
  color: var(--c-muted);
  font-size: 11px;
  line-height: 1;
  white-space: nowrap;
}

@keyframes sc-blink {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.45;
  }
}

.sc-plus {
  color: var(--c-muted-2);
  font-size: 10px;
}

.sc-label {
  flex: 1 1 auto;
  min-width: 0;
  color: var(--c-text);
  /* 长说明在键帽右侧折行，不会顶开整行 */
  overflow-wrap: anywhere;
}

/* 同义键（如 / Backspace）：和主键同一行，整体压小一档 */
.sc-alt {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;
  opacity: 0.85;
}

.sc-alt .sc-key {
  min-width: 18px;
  height: 18px;
  padding: 0 4px;
  font-size: 10px;
}

.sc-alt-sep {
  color: var(--c-muted-2);
  font-size: 10px;
}

/* 单条复位：只在改过的条目上出现，不占常态版面 */
.sc-reset {
  flex: 0 0 auto;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 12px;
  line-height: 1;
  cursor: pointer;
}

.sc-reset:hover {
  border-color: var(--c-border-strong);
  color: var(--c-text);
}

.sc-foot {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 10px;
  /* 高度固定，录制/报错切换时整块不会上下跳 */
  min-height: 34px;
  padding: 8px 14px 10px;
  border-top: 1px solid var(--c-line);
  color: var(--c-muted);
  font-size: 11px;
  line-height: 1.5;
}

/* 提示/报错占满剩余宽度，导出导入钉在右下角 */
.sc-tip,
.sc-error {
  flex: 1 1 auto;
  min-width: 0;
}

.sc-foot-tools {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
}

/* 导出 / 导入：和「恢复默认」同一套小按钮样式 */
.sc-tool {
  padding: 2px 8px;
  border: 1px solid var(--c-line);
  border-radius: 5px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  line-height: 1.4;
  cursor: pointer;
  transition: color 0.16s ease, border-color 0.16s ease, background 0.16s ease;
}

.sc-tool:hover {
  border-color: var(--c-border-strong);
  color: var(--c-text);
}

.sc-file {
  display: none;
}

.sc-tip {
  color: var(--c-muted);
}

.sc-error {
  color: var(--status-danger, #e5484d);
}
</style>
