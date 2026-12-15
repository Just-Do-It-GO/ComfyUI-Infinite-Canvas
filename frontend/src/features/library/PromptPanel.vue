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
      <span class="lib-title">提示词</span>
    </div>
    <span class="lib-count">{{ filteredPrompts.length }} / {{ prompts.length }} 条</span>
  </header>

  <!-- 类型筛选：同时是拖放目标，把条目拖到某个类型上就改类型 -->
  <div class="prompt-types">
    <button
      v-for="tab in promptTabs"
      :key="tab.value"
      class="prompt-type"
      :class="{
        'is-active': promptType === tab.value,
        'is-drop': typeDrop === tab.value && !!tab.value,
      }"
      type="button"
      @click="promptType = tab.value"
      @dragover.prevent="onTypeDragOver($event, tab.value)"
      @dragleave="onTypeDragLeave($event, tab.value)"
      @drop.prevent.stop="onTypeDrop($event, tab.value)"
    >
      {{ tab.label }}<span class="prompt-type-count">{{ tab.count }}</span>
    </button>
  </div>

  <div class="lib-list">
    <article
      v-for="item in filteredPrompts"
      :key="item.id"
      class="prompt-item"
      :class="{
        'is-dragging': dragId === item.id,
        'is-drop-before': dropId === item.id && !dropAfter,
        'is-drop-after': dropId === item.id && dropAfter,
      }"
      draggable="true"
      @dblclick="onPromptClick(item)"
      @mousedown="onItemMouseDown"
      @dragstart="onPromptDragStart($event, item)"
      @dragover.prevent="onPromptDragOver($event, item)"
      @dragend="resetDrag"
      @drop.prevent.stop="onPromptDrop($event, item)"
    >
      <div class="prompt-name-row">
        <input
          v-if="editingId === item.id"
          ref="nameInputEl"
          v-model="nameDraft"
          class="prompt-name-input"
          maxlength="60"
          placeholder="未命名"
          spellcheck="false"
          @click.stop
          @dblclick.stop
          @keydown.enter.prevent="$event.target.blur()"
          @keydown.esc.prevent="cancelRename($event)"
          @blur="saveName(item)"
        />
        <button
          v-else
          class="prompt-name"
          type="button"
          :title="`${item.name || '未命名'} · 双击改名`"
          @click.stop
          @dblclick.stop="rename(item)"
        >
          {{ item.name || "未命名" }}
        </button>
        <span class="prompt-type-tag">{{ item.type || "通用" }}</span>
      </div>
      <p class="prompt-text">{{ item.text }}</p>
      <button
        class="item-del"
        type="button"
        title="删除"
        aria-label="删除这条提示词"
        @click.stop="removePrompt(item)"
      >
        <!-- 用 svg 而不是「×」字符：字符自带基线偏移，在圆钮里怎么调都对不中 -->
        <svg viewBox="0 0 12 12" width="11" height="11" aria-hidden="true">
          <path
            d="M3.2 3.2 8.8 8.8M8.8 3.2 3.2 8.8"
            fill="none"
            stroke="currentColor"
            stroke-width="1.5"
            stroke-linecap="round"
          />
        </svg>
      </button>
    </article>
    <p v-if="!filteredPrompts.length" class="lib-empty">
      {{ prompts.length ? "这个类型下还没有提示词" : "还没有收藏的提示词" }}
    </p>
  </div>

  <!-- 底部收藏框：上方类型 + 名称，下方内容，收藏按钮压在文本框右下角 -->
  <div class="lib-compose">
    <div class="compose-box">
      <div class="compose-head">
        <SelectBox v-model="draftType" class="compose-type" :options="PROMPT_TYPES" />
        <input
          v-model="draftName"
          class="compose-name"
          maxlength="60"
          placeholder="未命名"
          spellcheck="false"
        />
      </div>
      <div class="compose-text-wrap">
        <textarea
          v-model="draft"
          class="compose-text"
          placeholder="输入要收藏的提示词…"
          spellcheck="false"
          @keydown.ctrl.enter.prevent="addPrompt"
          @keydown.meta.enter.prevent="addPrompt"
        />
        <button
          class="compose-save"
          type="button"
          :disabled="!draft.trim() || saving"
          @click="addPrompt"
        >
          {{ saving ? "保存中" : "收藏" }}
        </button>
      </div>
    </div>
  </div>

  <footer class="lib-foot">
    {{ footerHint }}
  </footer>
</template>

<script setup>
import { nextTick, onMounted, ref, watch } from "vue";
import "./styles/dock-shared.css";
import SelectBox from "../../ui/SelectBox.vue";
import { useLibrary } from "./useLibrary.js";
import {
  PROMPT_TYPES,
  addPrompt,
  cancelRename,
  draft,
  draftName,
  draftType,
  dragId,
  dropAfter,
  dropId,
  editingId,
  filteredPrompts,
  footerHint,
  loadPrompts,
  nameDraft,
  onItemMouseDown,
  onPromptClick,
  onPromptDragOver,
  onPromptDragStart,
  onPromptDrop,
  onTypeDragLeave,
  onTypeDragOver,
  onTypeDrop,
  promptTabs,
  promptType,
  prompts,
  removePrompt,
  resetDrag,
  saveName,
  saving,
  startRename,
  typeDrop,
} from "./usePrompts.js";

const { promptsVersion } = useLibrary();

defineProps({
  pinned: { type: Boolean, default: false },
});
defineEmits(["toggle-pin"]);

// 重命名输入框是模板 ref，只能放在组件里：进入编辑后立刻聚焦并全选
const nameInputEl = ref(null);

async function rename(item) {
  startRename(item);
  await nextTick();
  const el = Array.isArray(nameInputEl.value) ? nameInputEl.value[0] : nameInputEl.value;
  el?.focus();
  el?.select();
}

onMounted(loadPrompts);

// 节点里按 Ctrl+Enter 收藏了一条：面板开着就立刻刷新列表，
// 否则用户会以为没存进去
watch(promptsVersion, loadPrompts);
</script>

<style scoped>
/* 底部收藏框：一个整框装名称 + 内容 */
.lib-compose {
  flex: 0 0 auto;
  padding: 0 12px 10px;
}

.compose-box {
  border: 1px solid var(--c-line-strong);
  border-radius: 10px;
  background: var(--c-surface-3);
  overflow: hidden;
  transition: border-color 0.16s ease;
}

.compose-box:focus-within {
  border-color: var(--c-accent);
}

.compose-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 8px 0 10px;
  border-bottom: 1px solid var(--c-line);
}

.compose-type {
  flex: 0 0 auto;
  height: 22px;
  padding: 0 4px;
  border: 1px solid var(--c-line);
  border-radius: 6px;
  background: var(--c-surface);
  color: var(--c-muted);
  font-size: 11px;
  outline: none;
}

.compose-name {
  display: block;
  flex: 1 1 auto;
  min-width: 0;
  width: auto;
  height: 32px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--c-text);
  font-size: 12px;
  font-weight: 600;
  outline: none;
}

.compose-text-wrap {
  position: relative;
}

.compose-text {
  display: block;
  width: 100%;
  min-height: 74px;
  max-height: 180px;
  /* 给右下角的收藏按钮留出位置，长文本不会压到按钮下面 */
  padding: 8px 10px 34px;
  border: 0;
  background: transparent;
  color: var(--c-text);
  font-size: 12px;
  line-height: 1.5;
  resize: vertical;
  outline: none;
}

.compose-save {
  position: absolute;
  right: 8px;
  bottom: 8px;
  height: 24px;
  padding: 0 10px;
  border: 1px solid var(--accent-yellow);
  border-radius: 7px;
  background: var(--accent-yellow);
  color: var(--c-on-accent);
  font-size: 12px;
  cursor: pointer;
}

.compose-save:disabled {
  opacity: 0.45;
  cursor: default;
}

/* 提示词类型筛选：胶囊 tabs，同时作为拖放目标 */
.prompt-types {
  flex: 0 0 auto;
  display: flex;
  gap: 6px;
  padding: 0 12px 8px;
  overflow-x: auto;
}

.prompt-type {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: 0 0 auto;
  height: 24px;
  padding: 0 9px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  font-size: 11px;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.16s ease, border-color 0.16s ease, background 0.16s ease;
}

.prompt-type:hover {
  color: var(--c-text);
  border-color: var(--c-border-strong);
}

.prompt-type.is-active {
  border-color: color-mix(in srgb, var(--c-accent) 60%, transparent);
  background: var(--c-accent-weak);
  color: var(--c-accent-ink);
}

/* 拖到胶囊上：实心高亮 + 外圈光环，避免和常态胶囊分不清 */
.prompt-type.is-drop {
  border-color: var(--c-accent);
  border-style: solid;
  background: var(--c-accent);
  color: var(--c-on-accent);
  box-shadow: 0 0 0 3px var(--c-accent-weak);
}

.prompt-type.is-drop .prompt-type-count {
  opacity: 0.9;
}

.prompt-type-count {
  font-size: 10px;
  opacity: 0.75;
}

.prompt-item {
  position: relative;
  padding: 9px 28px 9px 10px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-surface);
  cursor: grab;
  transition: border-color 0.16s ease, background 0.16s ease;
}

.prompt-item:hover {
  border-color: color-mix(in srgb, var(--c-accent) 55%, transparent);
  background: var(--c-surface-3);
}

.prompt-item.is-dragging {
  opacity: 0.45;
}

/* 拖拽时的插入位置指示线 */
.prompt-item.is-drop-before::before,

.prompt-item.is-drop-after::after {
  content: "";
  position: absolute;
  left: 4px;
  right: 4px;
  height: 2px;
  border-radius: 2px;
  background: var(--c-accent);
}

.prompt-item.is-drop-before::before {
  top: -5px;
}

.prompt-item.is-drop-after::after {
  bottom: -5px;
}

.prompt-name-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
  min-height: 18px;
}

/* 提示词类型角标 */
.prompt-type-tag {
  flex: 0 0 auto;
  margin-left: auto;
  height: 16px;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--c-surface-3);
  color: var(--c-muted);
  font-size: 10px;
  line-height: 16px;
}

.prompt-name {
  display: block;
  flex: 1 1 auto;
  min-width: 0;
  max-width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--c-text);
  font-size: 12px;
  font-weight: 600;
  text-align: left;
  cursor: text;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.prompt-name:hover {
  color: var(--c-accent-ink);
}

.prompt-name-input {
  width: 100%;
  height: 22px;
  padding: 0 6px;
  border: 1px solid var(--c-accent);
  border-radius: 6px;
  background: var(--c-surface);
  color: var(--c-text);
  font-size: 12px;
  font-weight: 600;
  outline: none;
}

.prompt-text {
  margin: 0;
  display: -webkit-box;
  overflow: hidden;
  color: var(--c-text);
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  /* 双击条目会触发填节点/复制，避免顺手选中正文 */
  user-select: none;
}

.item-del {
  position: absolute;
  top: 4px;
  right: 4px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
}

.item-del:hover {
  background: color-mix(in srgb, var(--c-text) 8%, transparent);
  color: var(--c-danger);
}
</style>
