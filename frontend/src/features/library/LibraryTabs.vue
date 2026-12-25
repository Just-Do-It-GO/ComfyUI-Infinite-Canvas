<template>
  <div class="library-tabs">
    <!-- 常驻显存胶囊：菜单里打开开关才出现，排在所有胶囊左边 -->
    <div v-if="memPill" class="mem-pill" :title="memTip">
      <div class="mem-metric">
        <div class="mem-line">
          <span class="mem-label">显存</span>
          <span class="mem-value">{{ memText(memStats && memStats.vram) }}</span>
        </div>
        <span class="mem-track">
          <i :style="{ width: `${memPercent(memStats && memStats.vram)}%` }" />
        </span>
      </div>
      <div class="mem-metric">
        <div class="mem-line">
          <span class="mem-label">内存</span>
          <span class="mem-value">{{ memText(memStats && memStats.ram) }}</span>
        </div>
        <span class="mem-track">
          <i :style="{ width: `${memPercent(memStats && memStats.ram)}%` }" />
        </span>
      </div>
      <button
        class="mem-clean"
        type="button"
        :title="freeLabel"
        :disabled="freeState === 'busy'"
        @click.stop="freeMemory"
      >
        <!-- 清理成功短暂换成对勾，跟菜单里那行文案同步 -->
        <svg v-if="freeState === 'done'" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
          <path d="M5 12.5l4.5 4.5L19 7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
        <!-- 扫帚：一眼能看出是「清理」，橡皮擦容易误读成删除 -->
        <svg v-else viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
          <path
            fill="currentColor"
            d="M19.36 2.72L20.78 4.14L15.06 9.85C16.13 11.39 16.28 13.24 15.38 14.44L9.06 8.12C10.26 7.22 12.11 7.37 13.65 8.44L19.36 2.72M5.93 17.57C3.92 15.56 2.69 13.16 2.35 10.92L7.23 8.83L14.67 16.27L12.58 21.15C10.34 20.81 7.94 19.58 5.93 17.57Z"
          />
        </svg>
      </button>
    </div>
    <button
      class="lib-tab"
      :class="{ 'is-active': panel === 'shortcut' }"
      type="button"
      title="快捷键说明"
      @click="toggle('shortcut')"
    >
      <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
        <rect x="2" y="6" width="20" height="12" rx="2" fill="none" stroke="currentColor" stroke-width="2" />
        <path d="M6 10h1M10 10h1M14 10h1M18 10h.5M6 14h12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
      </svg>
      快捷键
    </button>
    <button
      class="lib-tab"
      :class="{ 'is-active': panel === 'prompt' }"
      type="button"
      @click="toggle('prompt')"
    >
      <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
        <path
          d="M4 6h16M4 12h10M4 18h13"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
        />
      </svg>
      提示词
    </button>
    <button
      class="lib-tab"
      :class="{ 'is-active': panel === 'workflow-library' }"
      type="button"
      @click="toggle('workflow-library')"
    >
      <svg viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true">
        <circle cx="4" cy="3.5" r="1.8" stroke="currentColor" stroke-width="1.3" />
        <circle cx="4" cy="12.5" r="1.8" stroke="currentColor" stroke-width="1.3" />
        <circle cx="12" cy="8" r="1.8" stroke="currentColor" stroke-width="1.3" />
        <path d="M4 5.3v5.4M5.8 3.5h2.4a1.8 1.8 0 0 1 1.8 1.8v1M5.8 12.5h2.4a1.8 1.8 0 0 0 1.8-1.8v-1" stroke="currentColor" stroke-width="1.3" />
      </svg>
      工作流库
    </button>
    <button
      class="lib-tab"
      :class="{ 'is-active': panel === 'asset' }"
      type="button"
      @click="toggle('asset')"
    >
      <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
        <rect x="3" y="4" width="18" height="16" rx="2" fill="none" stroke="currentColor" stroke-width="2" />
        <circle cx="9" cy="10" r="1.6" fill="currentColor" />
        <path d="M4.5 18l5-5 4 4 2.5-2.5 3.5 3.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" />
      </svg>
      资产库
    </button>
    <button
      class="lib-tab"
      :class="{ 'is-active': panel === 'log' }"
      type="button"
      @click="toggle('log')"
    >
      <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
        <path
          d="M4 7h3M4 12h3M4 17h3"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
        />
        <path
          d="M11 7h9M11 12h9M11 17h6"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
        />
      </svg>
      日志
    </button>

    <!-- 菜单胶囊：排在日志右边，弹层向下展开，复用原右下角菜单的内容 -->
    <div class="canvas-menu" @click.stop>
      <Transition name="cm-fade">
        <div v-if="menuOpen" class="cm-pop">
          <!-- 主题二十选一：以前是「暗色模式」开关，主题变多之后开关表达不了，
               改成「标签 + 网格按钮」。按钮由 themes 数组 v-for 渲染，
               往 useTheme.js 的 THEMES 里加一项这里会自动多一格 -->
          <div class="cm-item cm-theme">
            <span class="cm-theme-label">
              <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
                <path
                  d="M12 3.2a8.8 8.8 0 1 0 0 17.6 8.8 8.8 0 0 0 0-17.6z"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.6"
                />
                <path d="M12 3.2v17.6" fill="none" stroke="currentColor" stroke-width="1.6" />
                <path d="M12 3.2a8.8 8.8 0 0 1 0 17.6z" fill="currentColor" opacity=".28" />
              </svg>
              <span>主题</span>
            </span>
            <div class="cm-seg" role="group" aria-label="主题">
              <button
                v-for="name in themes"
                :key="name"
                class="cm-seg-btn"
                :class="{ 'is-active': theme === name }"
                type="button"
                :title="`${THEME_LABELS[name]}主题`"
                @click="setTheme(name)"
              >
                {{ THEME_LABELS[name] }}
              </button>
            </div>
            <!-- 自定义背景组：和主题网格同款内嵌小盒。单槽位图片，独立于主题；
                 有图时显示缩略图 + 更换/移除，没图时只有上传；文件输入框藏起来，由按钮触发 -->
            <div class="cm-bg-box">
              <div class="cm-bg-side">
                <img v-if="hasBg" class="cm-bg-thumb" :src="bgUrl" alt="自定义背景缩略图" />
                <span v-else class="cm-bg-hint">支持自定义背景</span>
                <span class="cm-bg-actions">
                  <button class="cm-bg-btn" type="button" :disabled="bgBusy" @click="pickBgImage">
                    {{ hasBg ? "更换" : "上传" }}
                  </button>
                  <button
                    v-if="hasBg"
                    class="cm-bg-btn"
                    type="button"
                    :disabled="bgBusy"
                    @click="removeBgImage"
                  >
                    移除
                  </button>
                </span>
                <input
                  ref="bgInput"
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/gif"
                  hidden
                  @change="onBgPicked"
                />
              </div>
              <!-- 透明度 / 亮度只作用于背景层，有图才显示；小尺寸滑杆，行内标签 + 数值 -->
                <div v-if="hasBg" class="cm-bg-sliders">
                  <label class="cm-bg-slider">
                    <span>透明度</span>
                    <input
                      type="range"
                      min="10"
                      max="100"
                      step="5"
                      :value="bgOpacity"
                      @input="setBgOpacity($event.target.value)"
                    />
                    <b>{{ bgOpacity }}%</b>
                  </label>
                  <label class="cm-bg-slider">
                    <span>亮度</span>
                    <input
                      type="range"
                      min="20"
                      max="150"
                      step="5"
                      :value="bgBrightness"
                      @input="setBgBrightness($event.target.value)"
                    />
                    <b>{{ bgBrightness }}%</b>
                  </label>
                </div>
              </div>
            </div>
          <!-- 释放显存 + 右侧常驻胶囊开关：整行要放两个可点区域，所以外面用 div，不再是一个 button -->
          <div class="cm-item cm-row">
            <button
              class="cm-row-main"
              type="button"
              title="卸载已加载的模型并清空显存 / 内存缓存"
              :disabled="freeState === 'busy'"
              @click="freeMemory"
            >
              <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
                <rect x="7" y="7" width="10" height="10" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.6" />
                <path
                  d="M4 10h3M4 14h3M17 10h3M17 14h3M10 4v3M14 4v3M10 17v3M14 17v3"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.6"
                  stroke-linecap="round"
                />
              </svg>
              <span>{{ freeLabel }}</span>
            </button>
            <button
              class="cm-switch"
              :class="{ 'is-on': memPill }"
              type="button"
              role="switch"
              :aria-checked="memPill"
              :title="memPill ? '收起右上角的显存胶囊' : '在右上角常驻显存 / 内存胶囊'"
              @click.stop="memPill = !memPill"
            >
              <span class="cm-switch-dot" />
            </button>
          </div>
          <button class="cm-item" type="button" @click.stop="toggleFlow">
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
              <path
                d="M3 14c2.5 0 2.5-4 5-4s2.5 4 5 4 2.5-4 5-4 2.5 4 3 4"
                fill="none"
                stroke="currentColor"
                stroke-width="1.6"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
            <span>连线流光</span>
            <span class="cm-state">{{ flowOn ? "开" : "关" }}</span>
          </button>
          <!-- 功能设置：统一的辅助配置入口。左列功能区、右列明细，各功能独立保存 -->
          <button class="cm-item" type="button" @click.stop="openSettingsDialog">
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
              <circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="1.6" />
              <path
                d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.01a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"
                fill="none"
                stroke="currentColor"
                stroke-width="1.6"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
            <span>功能设置</span>
          </button>
          <button class="cm-item is-danger" type="button" @click="exitCanvas">
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
              <path
                d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 12H3M6.5 8.5L3 12l3.5 3.5"
                fill="none"
                stroke="currentColor"
                stroke-width="1.8"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
            <span>退出画布</span>
          </button>
        </div>
      </Transition>
      <button
        class="cm-fab"
        :class="{ 'is-open': menuOpen }"
        type="button"
        title="菜单"
        aria-label="菜单"
        @click.stop="toggleMenu"
      >
        <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
          <path
            d="M4 7h16M4 12h16M4 17h16"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
          />
        </svg>
        菜单
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, onMounted, ref } from "vue";
import { useTheme } from "../../shared/useTheme.js";
import { useCustomBg } from "../../shared/useCustomBg.js";
import { useLibrary } from "./useLibrary.js";
import { openDialog } from "../../shared/dialogState.js";
import {
  freeLabel,
  freeMemory,
  freeState,
  memError,
  memPercent,
  memPill,
  memStats,
  memText,
  memTip,
  onVisibilityChange,
  startMemStats,
  stopMemStats,
} from "./useMemStats.js";

const { theme, themes, setTheme, THEME_LABELS } = useTheme();

// 自定义背景：状态在 useCustomBg 单例里，这里只管菜单上的按钮和文件选择
const {
  hasBg,
  bgUrl,
  busy: bgBusy,
  opacity: bgOpacity,
  brightness: bgBrightness,
  setOpacity: setBgOpacity,
  setBrightness: setBgBrightness,
  upload: uploadBg,
  remove: removeBg,
} = useCustomBg();
const bgInput = ref(null);
function pickBgImage() {
  bgInput.value?.click();
}
function onBgPicked(e) {
  const file = e.target.files && e.target.files[0];
  // 清掉 value，连选同一张图也能再次触发 change
  e.target.value = "";
  if (file) uploadBg(file);
}
function removeBgImage() {
  removeBg();
}
const graph = inject("canvasGraph");
const { panel, menuOpen, toggle, toggleMenu, closeMenu } = useLibrary();

// 菜单胶囊里的开关与动作：和原 CanvasMenu 保持一致
const flowOn = computed(() => graph?.edgeFlow?.value !== false);
function toggleFlow() {
  graph?.toggleEdgeFlow?.();
}

// 功能设置弹窗（dialogs/FeatureSettings.vue），菜单只当入口：
// 先收菜单再开弹窗，避免弹窗被菜单面板压住
function openSettingsDialog() {
  closeMenu();
  openDialog("settings");
}

// 被嵌进 ComfyUI 弹窗时通知外层关闭；直接打开页面（本地调试）时退回上一页或 ComfyUI 首页
const embedded = ref(false);

function exitCanvas() {
  closeMenu();
  if (embedded.value) {
    window.parent.postMessage({ type: "infinite-canvas:close" }, window.location.origin);
    return;
  }
  if (document.referrer) {
    window.history.back();
    return;
  }
  // 没有来源页（比如直接输入地址打开）就回 ComfyUI 首页
  window.location.href = "/";
}

onMounted(() => {
  embedded.value = window.self !== window.top;
  document.addEventListener("visibilitychange", onVisibilityChange);
  startMemStats();
});

onBeforeUnmount(() => {
  document.removeEventListener("visibilitychange", onVisibilityChange);
  stopMemStats();
});
</script>

<style scoped>
.library-tabs {
  display: flex;
  gap: 8px;
  pointer-events: auto;
}

.lib-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 14px;
  border: 1px solid var(--c-line-strong);
  border-radius: 999px;
  background: var(--c-surface);
  color: var(--c-text);
  font-size: 12px;
  cursor: pointer;
  transition: color 0.18s ease, border-color 0.18s ease, background 0.18s ease;
}

.lib-tab:hover {
  color: var(--c-text);
  border-color: var(--c-border-strong);
}

/* 选中态：浅色主题下 12% 的淡底压在白色胶囊上几乎看不出来，
   这里把填充提到 22%（按各自的 surface 调，玻璃主题仍是半透明），
   再用一道 inset 阴影把描边加粗到 2px——不改 border 宽度，
   选中时胶囊尺寸不会跳 */
.lib-tab.is-active {
  border-color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 22%, var(--c-surface));
  color: var(--c-accent-ink);
  box-shadow: inset 0 0 0 1px var(--c-accent);
}

/* 常驻显存胶囊：与右侧胶囊同高同款描边，内容分成显存 / 内存两格 + 清理按钮 */
.mem-pill {
  display: flex;
  align-items: center;
  gap: 12px;
  height: 30px;
  padding: 0 6px 0 12px;
  border: 1px solid var(--c-line-strong);
  border-radius: 999px;
  background: var(--c-surface);
  color: var(--c-text);
  font-size: 11px;
}

.mem-metric {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 72px;
}

.mem-line {
  display: flex;
  align-items: baseline;
  gap: 5px;
  line-height: 1;
  white-space: nowrap;
}

.mem-label {
  color: var(--c-muted);
  font-size: 10px;
}

.mem-value {
  font-variant-numeric: tabular-nums;
}

.mem-track {
  display: block;
  height: 2px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--c-text) 14%, transparent);
  overflow: hidden;
}

.mem-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--c-accent);
  transition: width 0.3s ease;
}

.mem-clean {
  flex: 0 0 auto;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

.mem-clean:hover {
  background: var(--c-hover);
  color: var(--c-strong-text);
}

.mem-clean:disabled {
  opacity: 0.55;
  cursor: default;
}

/* 菜单胶囊：排在日志右边，弹层向下展开 */
.canvas-menu {
  position: relative;
  pointer-events: auto;
}

.cm-fab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 14px;
  border: 1px solid var(--c-line-strong);
  border-radius: 999px;
  background: var(--c-surface);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.18s ease, border-color 0.18s ease, background 0.18s ease;
}

.cm-fab:hover {
  color: var(--c-text);
  border-color: var(--c-border-strong);
}

/* 菜单胶囊打开态：和上面几个胶囊同一套「选中」观感，
   浅色主题下也要一眼看出菜单是开着的 */
.cm-fab.is-open {
  border-color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 22%, var(--c-surface));
  color: var(--c-accent-ink);
  box-shadow: inset 0 0 0 1px var(--c-accent);
}

.cm-fab svg,

.cm-item svg {
  pointer-events: none;
}

.cm-pop {
  position: absolute;
  top: 38px;
  right: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  /* 宽度按主题网格定：5 列 × 约 43px + 间距 + 内边距，再窄「高对比」就要换行 */
  min-width: 262px;
  padding: 5px;
  border: 1px solid var(--c-line-strong);
  border-radius: 10px;
  background: var(--c-surface);
  box-shadow: 0 20px 48px var(--c-shadow);
}

.cm-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-text);
  font-size: 13px;
  text-align: left;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

.cm-item:hover {
  background: var(--c-hover);
  color: var(--c-strong-text);
}

.cm-item:disabled {
  opacity: 0.65;
  cursor: default;
}

.cm-item:disabled:hover {
  background: transparent;
  color: var(--c-text);
}

.cm-item.is-danger {
  color: var(--c-danger);
}

.cm-item.is-danger:hover {
  background: color-mix(in srgb, var(--c-danger) 12%, transparent);
}

/* 开关状态文字靠右 */
.cm-state {
  margin-left: auto;
  color: var(--c-muted);
  font-size: 12px;
}

/* 主题二十选一：标签单独一行，下面是 5 列网格自动换行（20 套 = 4 行）的按钮。
   按钮横着排会把菜单撑到 500px 以上，网格是唯一能塞进右下角的排法。
   整行不可点，只有按钮可点 */
.cm-theme {
  flex-direction: column;
  align-items: stretch;
  gap: 6px;
  padding: 8px 10px 9px;
  cursor: default;
}

.cm-theme:hover {
  background: transparent;
}

.cm-theme-label {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* 自定义背景盒：和主题网格 .cm-seg 同款边框 + 圆角 + 内凹底，竖排放按钮行和滑杆 */
.cm-bg-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 6px;
  border: 1px solid var(--c-line);
  border-radius: 7px;
  background: var(--c-inset);
}

/* 背景盒第一行：左缩略图 / 提示文案，右按钮组，两端对齐 */
.cm-bg-side {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.cm-bg-hint {
  font-size: 11px;
  color: var(--c-muted);
}

.cm-bg-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.cm-bg-thumb {
  width: 48px;
  height: 30px;
  object-fit: cover;
  border: 1px solid var(--c-line);
  border-radius: 6px;
}

.cm-bg-btn {
  padding: 4px 10px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: var(--c-inset);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11.5px;
  line-height: 1.3;
  cursor: pointer;
}

.cm-bg-btn:hover {
  color: var(--c-text);
}

.cm-bg-btn:disabled {
  opacity: 0.5;
  cursor: default;
}

/* 背景调节：两根小滑杆竖排，行内 标签 + 滑杆 + 数值 */
.cm-bg-sliders {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.cm-bg-slider {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  color: var(--c-muted);
}

.cm-bg-slider > span {
  flex: none;
  width: 40px;
}

.cm-bg-slider > b {
  flex: none;
  width: 36px;
  text-align: right;
  font-weight: 400;
  color: var(--c-text);
  font-variant-numeric: tabular-nums;
}

/* 小尺寸滑杆：4px 轨 + 12px 圆点，比编辑器里的 RangeSlider 细一圈 */
.cm-bg-slider input[type="range"] {
  flex: 1;
  min-width: 0;
  -webkit-appearance: none;
  appearance: none;
  height: 4px;
  border-radius: 2px;
  background: var(--c-line);
  outline: none;
  cursor: pointer;
}

.cm-bg-slider input[type="range"]::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: none;
  background: var(--c-accent);
  cursor: pointer;
}

.cm-bg-slider input[type="range"]::-moz-range-thumb {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: none;
  background: var(--c-accent);
  cursor: pointer;
}

.cm-seg {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--c-line);
  border-radius: 7px;
  background: var(--c-inset);
  /* 主题显示 4.5 行，超出滚动（滚动条全局隐藏，不显示）；
     第 5 行露出一半，天然提示「下面还有」 */
  max-height: 113px; /* 4 行按钮(23px×4) + 3 行距(2px×3) + 半行(≈11.5px) + 上下内边距(2px×2) */
  overflow-y: auto;
}

.cm-seg-btn {
  padding: 4px 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11.5px;
  line-height: 1.3;
  text-align: center;
  white-space: nowrap;
  cursor: pointer;
}

.cm-seg-btn:hover {
  color: var(--c-text);
}

.cm-seg-btn.is-active {
  background: var(--c-accent-weak);
  color: var(--c-accent);
}

/* 「释放显存」这一行拆成两个可点区域：左边清理，右边常驻胶囊开关 */
.cm-row {
  padding: 0 10px 0 0;
  cursor: default;
}

.cm-row-main {
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 0 8px 10px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.cm-row-main:disabled {
  opacity: 0.65;
  cursor: default;
}

.cm-switch {
  position: relative;
  flex: 0 0 auto;
  width: 30px;
  height: 17px;
  padding: 0;
  border: 1px solid var(--c-line-strong);
  border-radius: 999px;
  background: color-mix(in srgb, var(--c-text) 12%, transparent);
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.cm-switch-dot {
  position: absolute;
  top: 1px;
  left: 1px;
  width: 13px;
  height: 13px;
  border-radius: 50%;
  background: var(--c-surface);
  box-shadow: 0 1px 2px var(--c-shadow);
  transition: transform 0.15s ease, background 0.15s ease;
}

.cm-switch.is-on {
  border-color: var(--c-accent);
  background: var(--c-accent);
}

.cm-switch.is-on .cm-switch-dot {
  transform: translateX(13px);
  background: var(--c-on-accent);
}

.cm-fade-enter-active,

.cm-fade-leave-active {
  transition: opacity 0.12s ease, transform 0.12s ease;
}

.cm-fade-enter-from,

.cm-fade-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
</style>
