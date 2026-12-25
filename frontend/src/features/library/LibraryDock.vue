<template>
  <div class="library-dock">
    <!-- 右上角圆角 tab：快捷键 / 提示词 / 资产库 / 日志 + 菜单胶囊 -->
    <LibraryTabs />

    <!-- 右侧滑出面板 -->
    <Transition name="dock">
      <section
        v-if="panel"
        class="library-panel"
        :class="{
          'is-wide': panel === 'asset',
          'is-shortcut': panel === 'shortcut',
          'is-workflow': panel === 'workflow-library',
        }"
        @wheel.stop
        @mousedown.stop
      >
        <ShortcutSheet
          v-if="panel === 'shortcut'"
          :pinned="pinned"
          @toggle-pin="pinned = !pinned"
          @close="close"
        />
        <PromptPanel
          v-else-if="panel === 'prompt'"
          :pinned="pinned"
          @toggle-pin="pinned = !pinned"
        />
        <WorkflowLibraryPanel
          v-else-if="panel === 'workflow-library'"
          :pinned="pinned"
          @toggle-pin="pinned = !pinned"
          @close="close"
        />
        <AssetPanel
          v-else-if="panel === 'asset'"
          :pinned="pinned"
          @toggle-pin="pinned = !pinned"
        />
        <LogPanel v-else :pinned="pinned" @toggle-pin="pinned = !pinned" />
      </section>
    </Transition>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import ShortcutSheet from "../../ui/ShortcutSheet.vue";
import { toast } from "../../shared/useToast.js";
import LibraryTabs from "./LibraryTabs.vue";
import AssetPanel from "./AssetPanel.vue";
import PromptPanel from "./PromptPanel.vue";
import WorkflowLibraryPanel from "../workflow/WorkflowLibraryPanel.vue";
import LogPanel from "./LogPanel.vue";
import { closePreview } from "./useAssetPreview.js";
import { useLibrary } from "./useLibrary.js";
import {
  currentCanvasId,
  loadCanvasTitles,
  loadPropertyTree,
  readCanvasId,
  resetTreeState,
} from "./usePropertyTree.js";

const { panel, menuOpen, close, closeMenu } = useLibrary();

// 销钉：开启后点击画布不收起面板，状态记在浏览器本地
const PIN_KEY = "infinite-canvas:dock-pinned";
const pinned = ref(localStorage.getItem(PIN_KEY) !== "0");
watch(pinned, (value) => {
  localStorage.setItem(PIN_KEY, value ? "1" : "0");
});

function onDocPointerDown(event) {
  // 点菜单胶囊外部时收起菜单面板
  if (menuOpen.value && event.target instanceof Element && !event.target.closest(".canvas-menu")) {
    closeMenu();
  }
  if (!panel.value || pinned.value) return;
  // 右键菜单是 Teleport 到 body 的，点它不算点到面板外面
  if (event.target instanceof Element && event.target.closest(".library-dock, .file-menu-mask")) {
    return;
  }
  close();
}

// 画布节点右键「收藏资产」写入后由 App 派发：面板开着就刷新树和素材
function onAssetsChanged(event) {
  const detail = event.detail || {};
  if (detail.error) toast.error(detail.error);
  else toast(`已收藏到 ${String(detail.path || "").split("/").pop() || "分类"}`);
  if (panel.value !== "asset") return;
  currentCanvasId.value = readCanvasId();
  loadPropertyTree();
}

// 切换 / 新建画布：面板常驻时也得跟着换成新画布的分类和收藏
function onCanvasSwitched() {
  resetTreeState();
  currentCanvasId.value = readCanvasId();
  loadCanvasTitles();
  if (panel.value === "asset") loadPropertyTree();
}

// 画布列表变了（新建 / 改名 / 删除）：树根上的画布名要跟着刷新
function onCanvasesChanged() {
  loadCanvasTitles();
  if (panel.value !== "asset") return;
  // 删掉的是当前画布时，退回第一个
  currentCanvasId.value = readCanvasId();
  loadPropertyTree();
}

onMounted(() => {
  document.addEventListener("pointerdown", onDocPointerDown, true);
  window.addEventListener("infinite-canvas:assets-changed", onAssetsChanged);
  window.addEventListener("infinite-canvas:canvas-switched", onCanvasSwitched);
  window.addEventListener("infinite-canvas:canvases-changed", onCanvasesChanged);
});

onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", onDocPointerDown, true);
  window.removeEventListener("infinite-canvas:assets-changed", onAssetsChanged);
  window.removeEventListener("infinite-canvas:canvas-switched", onCanvasSwitched);
  window.removeEventListener("infinite-canvas:canvases-changed", onCanvasesChanged);
});

// 换面板时收起悬停气泡：上一块面板的素材和这一块无关
watch(panel, () => closePreview());
</script>

<style scoped>
.library-dock {
  position: absolute;
  top: 12px;
  right: 12px;
  bottom: 12px;
  z-index: 6;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
  pointer-events: none;
}

.library-panel {
  position: relative;
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  width: min(340px, 34vw);
  min-height: 0;
  overflow: hidden;
  border: 1px solid var(--c-line-strong);
  border-radius: 14px;
  background: var(--c-surface);
  box-shadow: 0 20px 48px var(--c-shadow);
  pointer-events: auto;
}

/* 资产库改成上下布局后要更宽：左边分类树，右边素材网格 */
.library-panel.is-wide {
  width: min(560px, 48vw);
}

/* 快捷键说明比资产库再宽一点：Windows 下 Ctrl 键帽更宽，
   两列要留够说明文字的折行空间，否则会挤出孤字 */
.library-panel.is-shortcut {
  width: min(720px, 56vw);
}

/* 工作流库：卡片里要放名称 + 编辑按钮 + 开启开关，比默认面板稍宽 */
.library-panel.is-workflow {
  width: min(380px, 36vw);
}

.dock-enter-from,

.dock-leave-to {
  opacity: 0;
  transform: translateX(28px);
}

.dock-enter-active,

.dock-leave-active {
  transition: opacity 0.22s ease, transform 0.22s ease;
}

/* 拖拽中：胶囊整体提亮，右侧给一行操作提示 */
.library-panel.is-dragging .prompt-type {
  border-color: var(--c-border-strong);
  color: var(--c-text);
}

/* 悬停中的目标胶囊始终压过拖拽态的提亮 */
.library-panel.is-dragging .prompt-type.is-drop {
  border-color: var(--c-accent);
  background: var(--c-accent);
  color: var(--c-on-accent);
}
</style>
