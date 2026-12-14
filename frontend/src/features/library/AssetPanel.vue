<template>
  <header class="lib-head">
    <div class="lib-head-main">
      <button
        class="lib-pin"
        :class="{ 'is-on': pinned }"
        type="button"
        :title="pinned ? '取消常驻' : '常驻面板'"
        @click.stop="$emit('toggle-pin')"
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
      <span class="lib-title">资产库</span>
    </div>
    <!-- 上方范围：当前画布的收藏 / 所有画布的收藏 -->
    <div class="lib-switch">
      <button
        type="button"
        :class="{ 'is-active': scope === 'current' }"
        @click="setScope('current')"
      >
        当前画布
      </button>
      <button type="button" :class="{ 'is-active': scope === 'all' }" @click="setScope('all')">
        全部画布
      </button>
    </div>
  </header>

  <!-- 上：收藏管理 -->
  <section class="manage-box">
    <div class="manage-head">
      <span class="manage-title">收藏资产</span>
      <span class="manage-hint">{{ activeLabel || "未选择分类" }}</span>
      <button
        class="manage-btn"
        type="button"
        title="在选中的分类下新建子分类"
        @click="createFolder(null)"
      >
        ＋ 分类
      </button>
    </div>
    <div class="manage-body">
      <aside class="manage-tree" @wheel.stop>
        <div
          v-for="row in flatTree"
          :key="row.path"
          class="tree-row"
          :data-row-path="row.path"
          :class="{
            'is-active': activePath === row.path,
            'is-drop': !!row.path && dropPath === row.path,
          }"
          :style="{ paddingLeft: `${4 + row.depth * 12}px` }"
          @click="selectFolder(row)"
          @dragover.prevent="onFolderDragOver(row)"
          @dragleave="onFolderDragLeave(row)"
          @drop.prevent.stop="onFolderDrop($event, row)"
        >
          <button
            class="tree-caret"
            type="button"
            :disabled="!row.children.length || row.root"
            @click.stop="toggleFolder(row)"
          >
            {{ row.children.length ? (row.root || expanded.has(row.path) ? "▾" : "▸") : "·" }}
          </button>
          <span class="tree-label">
            <span class="tree-name" :title="row.path">{{ row.label }}</span>
            <span v-if="row.orphan" class="tree-orphan">已删除</span>
          </span>
          <span class="tree-count">{{ row.count }}</span>
          <span class="tree-tools">
            <!-- 画布已删除：只能整目录删掉，不再提供「新建子分类」 -->
            <button
              v-if="row.orphan"
              class="is-danger"
              type="button"
              title="删除这个画布的全部收藏"
              @click.stop="removeFolder(row)"
            >
              <svg viewBox="0 0 24 24" width="11" height="11" aria-hidden="true">
                <path
                  d="M4 7h16M9 7V5h6v2M6.5 7l1 13h9l1-13M10 11v6M14 11v6"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              </svg>
            </button>
            <template v-else>
              <button type="button" title="新建子分类" @click.stop="createFolder(row)">＋</button>
              <template v-if="!row.root">
                <button type="button" title="重命名分类" @click.stop="renameFolder(row)">✎</button>
                <button type="button" title="删除分类" @click.stop="removeFolder(row)">×</button>
              </template>
            </template>
          </span>
        </div>
        <p v-if="!flatTree.length" class="tree-empty">
          {{
            scope === "current"
              ? currentCanvasId
                ? "还没有收藏分类"
                : "先打开一个画布"
              : "还没有收藏"
          }}
        </p>
      </aside>
      <div
        class="manage-grid"
        :class="{ 'is-drop': dropPath === GRID_DROP }"
        @wheel="closePreview"
        @dragover.prevent="onGridDragOver"
        @dragleave="onGridDragLeave"
        @drop.prevent.stop="onGridDrop"
      >
        <div
          v-for="file in propAssets"
          :key="assetKey(file)"
          class="asset-cell"
          :data-key="assetKey(file)"
          draggable="true"
          :title="file.filename"
          @dragstart="onPropertyDragStart($event, file)"
          @contextmenu.prevent="openFileMenu($event, file)"
          @mouseenter="openPreview($event, file)"
          @mouseleave="closePreview"
        >
          <img
            v-if="showThumb(file)"
            :src="thumbUrl(file)"
            loading="lazy"
            decoding="async"
            alt=""
            @error="markThumbFailed(file)"
          />
          <span v-else class="asset-ext">{{ extOf(file.filename) }}</span>
          <span v-if="file.category === 'video'" class="asset-badge">▶</span>
          <span v-else-if="file.category === 'audio'" class="asset-badge is-audio">♪</span>
          <span class="asset-name">{{ file.filename }}</span>
          <button
            class="asset-del"
            type="button"
            title="删除"
            aria-label="删除这个素材"
            @click.stop="removePropertyFile(file)"
          >
            <!-- 用 svg 而不是「×」字符：字符自带基线偏移，在圆形钮里对不中 -->
            <svg viewBox="0 0 12 12" width="9" height="9" aria-hidden="true">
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
        <p v-if="!propAssets.length" class="lib-empty">
          {{
            propLoading
              ? "加载中…"
              : flatTree.length
                ? "这个分类下还没有收藏的素材"
                : "先打开一个画布"
          }}
        </p>
      </div>
    </div>
  </section>

  <!-- 上下两区的分隔条：拖动调整高度 -->
  <div
    class="manage-split"
    :class="{ 'is-dragging': splitting }"
    title="拖动调整两区高度"
    @pointerdown.prevent="startSplit"
  >
    <span class="manage-split-grip"></span>
  </div>

  <!-- 下：最近产出（output 目录，滚到底继续加载） -->
  <section class="recent-box">
    <div class="manage-head">
      <span class="manage-title">最新素材</span>
      <span v-if="total" class="manage-hint">{{ assets.length }} / {{ total }}</span>
      <div class="lib-switch">
        <button type="button" :class="{ 'is-active': kind === 'input' }" @click="setKind('input')">
          input
        </button>
        <button type="button" :class="{ 'is-active': kind === 'output' }" @click="setKind('output')">
          output
        </button>
      </div>
      <button class="manage-btn" type="button" @click="openAllAssets">查看全部</button>
    </div>

    <div class="lib-cats">
      <button
        v-for="cat in CATEGORIES"
        :key="cat.value"
        type="button"
        class="lib-cat"
        :class="{ 'is-active': category === cat.value }"
        @click="setCategory(cat.value)"
      >
        {{ cat.label }}
      </button>
    </div>

    <div
      ref="gridEl"
      class="asset-grid is-recent"
      :style="recentGridStyle"
      @scroll="onGridScroll"
      @wheel="closePreview"
    >
      <div
        v-for="(file, index) in assets"
        :key="assetKey(file)"
        class="asset-cell"
        :class="{ 'is-selected': selectedKeys.has(assetKey(file)) }"
        :data-key="assetKey(file)"
        draggable="true"
        :title="file.filename"
        @click="onAssetClick($event, file, index)"
        @dragstart="onAssetDragStart($event, file)"
        @contextmenu.prevent="collectRecent(file)"
        @mouseenter="openPreview($event, file)"
        @mouseleave="closePreview"
      >
        <img
          v-if="showThumb(file)"
          :src="thumbUrl(file)"
          loading="lazy"
          decoding="async"
          alt=""
          @error="markThumbFailed(file)"
        />
        <span v-else class="asset-ext">{{ extOf(file.filename) }}</span>
        <span v-if="file.category === 'video'" class="asset-badge">▶</span>
        <span v-else-if="file.category === 'audio'" class="asset-badge is-audio">♪</span>
        <span class="asset-name">{{ file.filename }}</span>
      </div>
      <p v-if="loadingMore" class="lib-more">加载中…</p>
      <p v-else-if="assets.length && !hasMore" class="lib-more">
        已加载全部 {{ total }} 个
      </p>
      <p v-if="!assets.length" class="lib-empty">
        {{ loading ? "加载中…" : "这个目录里还没有素材" }}
      </p>
    </div>
  </section>

  <footer class="lib-foot">
    把下方素材拖到左边分类即可收藏；从收藏拖到画布上可直接使用
  </footer>

  <!-- 收藏素材的右键菜单：重命名 / 删除 -->
  <Teleport to="body">
    <div
      v-if="fileMenu"
      class="file-menu-mask"
      @pointerdown.self="fileMenu = null"
      @contextmenu.prevent="fileMenu = null"
      @wheel.passive="fileMenu = null"
    >
      <div class="file-menu" :style="{ left: `${fileMenu.x}px`, top: `${fileMenu.y}px` }">
        <button type="button" @click="renamePropertyFile(fileMenu.file)">重命名</button>
        <button
          type="button"
          class="is-danger"
          @click="removePropertyFile(fileMenu.file)"
        >
          删除
        </button>
      </div>
    </div>
  </Teleport>

  <!-- 悬停素材时的快速预览气泡 -->
  <PreviewBubble />
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import "./styles/dock-shared.css";
import { openDialog } from "../../shared/dialogState.js";
import { toast } from "../../shared/useToast.js";
import PreviewBubble from "./PreviewBubble.vue";
import {
  CATEGORIES,
  assetKey,
  assets,
  category,
  extOf,
  hasMore,
  kind,
  loadAssets,
  loadMore,
  loading,
  loadingMore,
  markThumbFailed,
  onAssetClick,
  onAssetDragStart,
  onGridScroll,
  selectedKeys,
  setCategory,
  setKind,
  showThumb,
  thumbUrl,
  total,
} from "./useAssets.js";
import { closePreview, openPreview } from "./useAssetPreview.js";
import {
  GRID_DROP,
  activeCtx,
  activeLabel,
  activePath,
  collectInto,
  createFolder,
  currentCanvasId,
  dropPath,
  expanded,
  fileMenu,
  flatTree,
  loadPropertyTree,
  onFolderDragLeave,
  onFolderDragOver,
  onFolderDrop,
  onGridDragLeave,
  onGridDragOver,
  onGridDrop,
  onLibraryCollect,
  onLibraryCollectHover,
  onPropertyDragStart,
  openFileMenu,
  propAssets,
  propLoading,
  readCanvasId,
  removeFolder,
  removePropertyFile,
  renameFolder,
  renamePropertyFile,
  scope,
  selectFolder,
  setScope,
  toggleFolder,
} from "./usePropertyTree.js";

defineProps({
  pinned: { type: Boolean, default: false },
});
defineEmits(["toggle-pin"]);

const gridEl = ref(null);

// ---------------------------------------------------------------- 上下两区高度
// 拖动分隔条调整「收藏资产」和「最新素材」的高度，结果记在浏览器里
const SPLIT_KEY = "infinite-canvas:asset-split";
const MIN_RECENT_H = 96;
// 0 表示用默认的两行网格高度
const recentHeight = ref(0);
const splitting = ref(false);
const recentGridStyle = computed(() =>
  recentHeight.value ? { height: `${recentHeight.value}px`, aspectRatio: "auto" } : {}
);

function readSplit() {
  try {
    const saved = Number(localStorage.getItem(SPLIT_KEY));
    if (Number.isFinite(saved) && saved >= MIN_RECENT_H) recentHeight.value = Math.round(saved);
  } catch {
    /* 隐私模式下忽略 */
  }
}

function saveSplit() {
  try {
    localStorage.setItem(SPLIT_KEY, String(recentHeight.value || 0));
  } catch {
    /* 隐私模式下忽略 */
  }
}

// 下方最多占到面板底部留出上方 250px，避免把收藏区压没
function maxRecentHeight() {
  const panel = gridEl.value?.closest(".library-panel");
  const height = panel?.getBoundingClientRect().height || 500;
  return Math.max(MIN_RECENT_H, height - 250);
}

function startSplit(event) {
  const grid = gridEl.value;
  if (!grid) return;
  splitting.value = true;
  const startY = event.clientY;
  const startH = grid.getBoundingClientRect().height;
  document.body.style.cursor = "row-resize";
  document.body.style.userSelect = "none";

  const onMove = (moveEvent) => {
    const next = Math.round(startH - (moveEvent.clientY - startY));
    recentHeight.value = Math.min(Math.max(next, MIN_RECENT_H), maxRecentHeight());
  };
  const onUp = () => {
    splitting.value = false;
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    saveSplit();
  };
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
}

function openAllAssets() {
  closePreview();
  openDialog("assets");
}

// 换规格 / 分类后回到顶部，避免停在上一批素材的中间
async function reloadAssets() {
  await loadAssets();
  await nextTick();
  if (gridEl.value) gridEl.value.scrollTop = 0;
}

// 右键产出素材：直接收藏到左侧选中的分类（多选时整批一起收藏）
function collectRecent(file) {
  closePreview();
  if (!activeCtx.value.canvas && !activeCtx.value.path) {
    toast.info("先在左侧选一个分类");
    return;
  }
  const key = assetKey(file);
  const picked =
    selectedKeys.value.has(key) && selectedKeys.value.size > 1
      ? assets.value.filter((item) => selectedKeys.value.has(assetKey(item)))
      : [file];
  collectInto(
    activeCtx.value,
    picked.map((item) => ({
      type: item.type || kind.value,
      subfolder: item.subfolder || "",
      filename: item.filename,
    }))
  );
}

onMounted(() => {
  readSplit();
  // 画布可能刚切换过，进面板时重新读一次当前画布 id
  currentCanvasId.value = readCanvasId();
  reloadAssets();
  loadPropertyTree();
  // Shift 拖节点素材走指针手势，没有 HTML5 的 dragover/drop，靠 useGraph 派发的窗口事件定位落点
  window.addEventListener("infinite-canvas:library-collect-hover", onLibraryCollectHover);
  window.addEventListener("infinite-canvas:library-collect", onLibraryCollect);
});

onBeforeUnmount(() => {
  window.removeEventListener("infinite-canvas:library-collect-hover", onLibraryCollectHover);
  window.removeEventListener("infinite-canvas:library-collect", onLibraryCollect);
});

watch([kind, category], () => reloadAssets());
</script>

<style scoped>
.lib-cats {
  display: flex;
  gap: 6px;
  padding: 0 12px 10px;
  flex: 0 0 auto;
}

.lib-cat {
  height: 24px;
  padding: 0 12px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  font-size: 11px;
  cursor: pointer;
  transition: color 0.16s ease, border-color 0.16s ease, background 0.16s ease;
}

.lib-cat:hover {
  color: var(--c-text);
  border-color: var(--c-border-strong);
}

.lib-cat.is-active {
  border-color: color-mix(in srgb, var(--c-accent) 60%, transparent);
  background: var(--c-accent-weak);
  color: var(--c-accent-ink);
}

.asset-grid {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 0 12px 12px;
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  align-content: start;
  gap: 8px;
}

/* 资产库上区：左侧分类树 + 右侧收藏素材 */
.manage-box {
  flex: 1 1 auto;
  min-height: 120px;
  display: flex;
  flex-direction: column;
  margin: 0 12px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-surface-3);
  overflow: hidden;
}

/* 上下两区之间的拖拽分隔条：细横线 + 中间一小段抓手 */
.manage-split {
  flex: 0 0 auto;
  display: grid;
  place-items: center;
  height: 14px;
  margin: 0 12px;
  cursor: row-resize;
  touch-action: none;
}

.manage-split-grip {
  width: 34px;
  height: 3px;
  border-radius: 2px;
  background: var(--c-line);
  transition: background 0.15s ease, width 0.15s ease;
}

.manage-split:hover .manage-split-grip,

.manage-split.is-dragging .manage-split-grip {
  width: 52px;
  background: var(--c-accent);
}

.manage-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
  padding: 6px 8px;
  border-bottom: 1px solid var(--c-line);
}

.manage-title {
  flex: 0 0 auto;
  color: var(--c-text);
  font-size: 11px;
  font-weight: 600;
}

.manage-hint {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  color: var(--c-muted);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.manage-btn {
  flex: 0 0 auto;
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  font-size: 11px;
  cursor: pointer;
}

.manage-btn:hover {
  color: var(--c-text);
  border-color: var(--c-border-strong);
}

.manage-body {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
}

.manage-tree {
  flex: 0 0 152px;
  overflow-y: auto;
  padding: 4px 2px;
  border-right: 1px solid var(--c-line);
}

.tree-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 3px;
  height: 24px;
  padding-right: 4px;
  border-radius: 6px;
  color: var(--c-muted);
  font-size: 11px;
  cursor: pointer;
  user-select: none;
}

.tree-row:hover {
  background: color-mix(in srgb, var(--c-text) 6%, transparent);
  color: var(--c-text);
}

.tree-row.is-active {
  background: var(--c-accent-weak);
  color: var(--c-accent-ink);
}

/* 拖素材到分类上时的落点高亮 */
.tree-row.is-drop {
  border-radius: 8px;
  outline: 1px dashed var(--c-accent);
  outline-offset: -1px;
  background: color-mix(in srgb, var(--c-accent) 16%, transparent);
}

.tree-caret {
  flex: 0 0 12px;
  width: 12px;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font-size: 9px;
  line-height: 1;
  cursor: pointer;
}

.tree-caret:disabled {
  cursor: default;
  opacity: 0.5;
}

/* 名称和「已删除」标记贴在一起，剩余宽度由这层吃掉，标记不再被推到最右边 */
.tree-label {
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.tree-name {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tree-count {
  flex: 0 0 auto;
  color: var(--c-muted);
  font-size: 10px;
}

/* 画布已删除但收藏保留的标记 */
.tree-orphan {
  flex: 0 0 auto;
  padding: 0 4px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--c-danger) 18%, transparent);
  color: var(--c-danger);
  font-size: 9px;
  line-height: 14px;
}

/* 操作按钮浮在行尾上方，数量原地隐藏：悬停时布局不跳动 */
.tree-tools {
  position: absolute;
  right: 2px;
  top: 50%;
  transform: translateY(-50%);
  display: none;
  gap: 2px;
}

.tree-row:hover .tree-tools {
  display: flex;
}

.tree-row:hover .tree-count {
  visibility: hidden;
}

.tree-tools button {
  width: 16px;
  height: 16px;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--c-muted);
  font-size: 10px;
  line-height: 1;
  cursor: pointer;
}

.tree-tools button:hover {
  background: color-mix(in srgb, var(--c-text) 12%, transparent);
  color: var(--c-text);
}

/* 删除整块无主收藏：红色垃圾桶，和新建 / 重命名区分开 */
.tree-tools button.is-danger {
  display: grid;
  place-items: center;
  color: var(--c-danger);
}

.tree-tools button.is-danger:hover {
  background: color-mix(in srgb, var(--c-danger) 18%, transparent);
  color: var(--c-danger);
}

.tree-empty {
  margin: 8px 6px;
  color: var(--c-muted);
  font-size: 10px;
  line-height: 1.5;
}

.manage-grid {
  flex: 1 1 auto;
  min-width: 0;
  overflow-y: auto;
  padding: 6px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(74px, 1fr));
  align-content: start;
  gap: 6px;
}

/* 拖素材到收藏网格上：整个网格作为落点高亮 */
.manage-grid.is-drop {
  border-radius: 10px;
  outline: 1px dashed var(--c-accent);
  outline-offset: -3px;
  background: color-mix(in srgb, var(--c-accent) 10%, transparent);
}

/* 资产库下区：最新素材，固定 6 列 × 2 行的高度，多了在里面滚动 */
.recent-box {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  /* 底部留 10px：面板底下就是页脚那条 border-top 分隔线，
     不留白的话两个 1px 边框会贴成一条 2px 的粗线 */
  margin: 0 12px 10px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  overflow: hidden;
}

.recent-box .lib-cats {
  /* 下留 8px：分类胶囊和下面的缩略图之间要透气，否则一排胶囊直接压在第一行图顶上 */
  padding: 6px 8px 8px;
}

/* 6 个方块 + 间距 + 内边距换算下来，容器高 ≈ 宽的 1/2.9 刚好两行 */
.asset-grid.is-recent {
  flex: 0 0 auto;
  width: 100%;
  aspect-ratio: 2.9 / 1;
  padding: 8px;
  grid-template-columns: repeat(6, 1fr);
  gap: 6px;
}

/* 收藏素材右上角的删除按钮：悬停才出现 */
.asset-del {
  position: absolute;
  top: 4px;
  right: 4px;
  z-index: 1;
  display: none;
  place-items: center;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.62);
  color: #f4f4f8;
  cursor: pointer;
}

.asset-del svg {
  display: block;
}

.asset-cell:hover .asset-del {
  display: grid;
}

/* 删除按钮和视频角标位置重叠，悬停时只留删除 */
.asset-cell:hover .asset-badge {
  display: none;
}

.asset-del:hover {
  background: var(--c-danger);
}

/* 收藏素材右键菜单 */
.file-menu-mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
}

.file-menu {
  position: fixed;
  min-width: 118px;
  padding: 6px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-panel);
  box-shadow: 0 10px 30px var(--c-shadow);
  backdrop-filter: blur(10px);
}

.file-menu button {
  display: block;
  width: 100%;
  padding: 7px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-text);
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}

.file-menu button:hover {
  background: var(--c-hover);
}

.file-menu button.is-danger {
  color: var(--c-danger);
}

.asset-cell {
  position: relative;
  /* 用 padding-top 撑正方形：grid 自动行高不认 aspect-ratio，行会被压矮导致方块互相压盖 */
  padding-top: 100%;
  overflow: hidden;
  border: 1px solid var(--c-line);
  border-radius: 9px;
  /* 透明区域透出棋盘格：带蒙板的图片能直接看出涂抹范围 */
  background-color: var(--c-surface-2);
  background-image:
    linear-gradient(
      45deg,
      rgba(255, 255, 255, 0.14) 25%,
      transparent 25%,
      transparent 75%,
      rgba(255, 255, 255, 0.14) 75%
    ),
    linear-gradient(
      45deg,
      rgba(255, 255, 255, 0.14) 25%,
      transparent 25%,
      transparent 75%,
      rgba(255, 255, 255, 0.14) 75%
    );
  background-size: 12px 12px;
  background-position: 0 0, 6px 6px;
  cursor: grab;
  user-select: none;
}

.asset-cell:hover {
  border-color: color-mix(in srgb, var(--c-accent) 55%, transparent);
}

.asset-cell.is-selected {
  border-color: var(--c-accent);
  box-shadow: 0 0 0 1px var(--c-accent) inset;
}

.asset-cell.is-selected::after {
  content: "✓";
  position: absolute;
  top: 4px;
  right: 4px;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--c-accent);
  color: var(--c-on-accent);
  font-size: 10px;
  line-height: 1;
}

.asset-cell img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  display: block;
  object-fit: cover;
}

.asset-ext {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  color: var(--c-muted);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.asset-name {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 10px 5px 4px;
  overflow: hidden;
  color: #f4f4f8;
  font-size: 10px;
  text-align: center;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: linear-gradient(transparent, rgba(0, 0, 0, 0.78));
}

/* 视频/音频角标：视频有缩略图，再叠一个播放符号 */
.asset-badge {
  position: absolute;
  top: 5px;
  right: 5px;
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.6);
  color: #f4f4f8;
  font-size: 9px;
  line-height: 1;
}

.asset-badge.is-audio {
  color: var(--accent-yellow, #f2ff59);
}

.lib-more {
  grid-column: 1 / -1;
  margin: 4px 0 8px;
  color: var(--c-muted-2);
  font-size: 11px;
  text-align: center;
}
</style>
