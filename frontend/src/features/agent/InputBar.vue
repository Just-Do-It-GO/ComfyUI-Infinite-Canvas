<template>
  <footer
    class="ap-input"
    :class="{ 'is-drop': dropActive }"
    @dragover.prevent="onInputDragOver"
    @dragleave.prevent="onInputDragLeave"
    @drop.prevent="onDrop"
  >
    <div v-if="pendingFiles.length" class="ap-pending">
      <div
        v-for="(att, i) in pendingFiles"
        :key="att.id"
        class="ap-pending-item"
        :class="`is-${att.kind}`"
        :title="att.kind === 'text' ? '' : att.name"
      >
        <!-- 粘贴的长文本：没有文件实体，只留一张卡片，正文随消息一起发出去 -->
        <template v-if="att.kind === 'text'">
          <span class="ap-file-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="19" height="19">
              <path
                d="M7.5 2.5h6.2L19 7.8V19a2 2 0 0 1-2 2H7.5a2 2 0 0 1-2-2V4.5a2 2 0 0 1 2-2z"
                fill="currentColor"
                opacity=".85"
              />
              <path d="M13.7 2.5 19 7.8h-5.3z" fill="currentColor" opacity=".45" />
              <path
                d="M9.5 10.6h5M12 10.6v5.4"
                stroke="var(--c-surface-3)"
                stroke-width="1.8"
                stroke-linecap="round"
              />
            </svg>
          </span>
          <span class="ap-file-body">
            <span class="ap-file-name">{{ att.name }}</span>
            <span class="ap-file-meta">{{ textMeta(att) }}</span>
          </span>
          <button
            class="ap-file-del"
            type="button"
            title="移除"
            @click="pendingFiles.splice(i, 1)"
          >
            <svg viewBox="0 0 24 24" width="10" height="10" aria-hidden="true">
              <path
                d="M6 6l12 12M18 6L6 18"
                fill="none"
                stroke="currentColor"
                stroke-width="2.4"
                stroke-linecap="round"
              />
            </svg>
          </button>
        </template>
        <!-- 图片：1:1 的方块缩略图，和其他素材卡一个尺寸 -->
        <template v-else-if="att.kind === 'image'">
          <img :src="att.url" alt="" />
          <span class="ap-pending-name">{{ att.name }}</span>
          <span v-if="att.pending" class="ap-pending-loading" aria-hidden="true" />
          <button
            class="ap-pending-del"
            type="button"
            title="移除"
            @click="pendingFiles.splice(i, 1)"
          >
            <svg viewBox="0 0 24 24" width="9" height="9" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" />
            </svg>
          </button>
        </template>
        <template v-else>
          <video
            v-if="att.kind === 'video'"
            :src="att.url"
            muted
            playsinline
            preload="metadata"
          />
          <span v-else class="ap-pending-kind">音频</span>
          <span class="ap-pending-name">{{ att.name }}</span>
          <span v-if="att.pending" class="ap-pending-loading" aria-hidden="true" />
          <button
            class="ap-pending-del"
            type="button"
            title="移除"
            @click="pendingFiles.splice(i, 1)"
          >
            <svg viewBox="0 0 24 24" width="9" height="9" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" />
            </svg>
          </button>
        </template>
      </div>
    </div>
    <div class="ap-field">
      <!-- 本轮展开的技能：勾上就一直生效（不是只发一次），点 × 就撤掉。
           一个都没勾时整行不出现——技能清单照样发给模型，它需要时会自己用 load_skill 读。
           入口只有输入框里敲 /（和左下角「+」里的安装），行里不再放按钮：
           这一行只用来交代「这条对话带着哪些知识」，不该再塞操作。
           绝对定位浮在输入框上沿、不占文档流：勾选技能时消息区高度一点都不变。
           出现从下往上滑、消失往下沉进输入框（textarea 在 DOM 里更靠后，会把它盖住） -->
      <Transition name="ap-skill-drop">
        <div v-if="activeSkills.length" class="ap-skill-bar">
          <span
            v-for="id in activeSkills"
            :key="id"
            class="ap-skill-chip"
            :title="skillById(id) ? skillById(id).description : ''"
          >
            <svg class="ap-skill-ico" viewBox="0 0 24 24" width="11" height="11" aria-hidden="true">
              <path
                d="M13 4.2 19.8 11l-2.4 2.4L10.6 6.6zM12.4 9.6l2 2L6 20l-2-2z"
                fill="none"
                stroke="currentColor"
                stroke-width="1.8"
                stroke-linejoin="round"
                stroke-linecap="round"
              />
            </svg>
            <span class="ap-skill-name">{{ skillById(id) ? skillById(id).name : id }}</span>
            <button
              class="ap-skill-x"
              type="button"
              :title="`移除「${skillById(id) ? skillById(id).name : id}」`"
              aria-label="移除技能"
              @click="toggleActiveSkill(id)"
            >
              <svg viewBox="0 0 24 24" width="9" height="9" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" />
              </svg>
            </button>
          </span>
        </div>
      </Transition>
      <!-- 输入框里敲 / 弹出来的技能面板：↑↓ 选、回车展开 / 收起，可多选。
           和技能条一样挂在 .ap-field 里、浮在输入框正上方；技能条出来时面板整体
           上移一条技能条的高度，和输入框之间始终留 8px，不会一边贴死一边留白 -->
      <Transition name="ap-pop">
        <div
          v-if="skillMenuOpen"
          ref="skillMenuEl"
          class="ap-skill-menu"
          :class="{ 'is-flush': activeSkills.length }"
          @click.stop
        >
          <div class="ap-skill-menu-head">
            <span>选择技能 · 已安装 {{ installedCount }} 个</span>
            <em>↑↓ 选择 · 回车展开 / 收起 · 可多选</em>
          </div>
          <!-- 列表自己滚，头部不跟着走 -->
          <div ref="skillListEl" class="ap-skill-list">
            <div
              v-for="(s, i) in skills"
              :key="s.id"
              class="ap-skill-item"
              :class="{
                'is-active': i === skillIndex,
                'is-picked': isActive(s.id),
              }"
              role="button"
              tabindex="0"
              @click="onPickSkill(s)"
              @keydown.enter.prevent="onPickSkill(s)"
              @mouseenter="skillIndex = i"
            >
              <span class="ap-skill-item-top">
                <b>{{ s.name }}</b>
                <!-- 勾上 = 这一轮把它的正文整段塞进 system -->
                <i v-if="isActive(s.id)" class="is-on">已展开</i>
                <button
                  class="ap-skill-edit"
                  type="button"
                  title="查看 / 编辑这个技能"
                  aria-label="编辑技能"
                  @click.stop="openSkillDetail(s.id)"
                >
                  <svg viewBox="0 0 24 24" width="11" height="11" aria-hidden="true">
                    <path
                      d="M4 20h4L19 9a2.1 2.1 0 0 0-3-3L5 17v3zM15 6l3 3"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="1.8"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                    />
                  </svg>
                </button>
              </span>
              <span class="ap-skill-item-desc" :title="s.description || ''">{{ s.description || "（没有说明）" }}</span>
            </div>
            <div v-if="!skills.length" class="ap-skill-menu-empty">还没有技能，点左下角「+」安装</div>
          </div>
        </div>
      </Transition>
      <textarea
        ref="draftEl"
        v-model="draft"
        class="ap-textarea"
        rows="3"
        name="ic-agent-draft"
        autocomplete="off"
        :placeholder="
          pendingFiles.length ? '' : '输入消息，敲 / 选技能，可拖入图片 / 视频 / 音频…'
        "
        @keydown="onKeydown"
        @paste="onPaste"
        @input="onDraftInput"
      />
      <div class="ap-field-bar">
        <!-- 左下角：加文件。菜单先只放「添加文件」，后面要加「引用对话中的文件」
             「截图提问」这类入口，往这里继续排就行 -->
        <div ref="plusWrapEl" class="ap-plus-wrap">
          <button
            class="ap-plus"
            :class="{ 'is-on': plusOpen }"
            type="button"
            title="添加"
            aria-label="添加"
            @click="plusOpen = !plusOpen"
          >
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
              <path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
          <!-- 菜单挂在按钮自己的容器里：浮在按钮正上方、向右展开 -->
          <Transition name="ap-menu">
            <div v-if="plusOpen" class="ap-plus-menu">
              <button class="ap-plus-item" type="button" @click="pickFiles">
                <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                  <path
                    d="M20 11.5l-7.6 7.6a4.6 4.6 0 0 1-6.5-6.5l7.7-7.7a3.1 3.1 0 0 1 4.4 4.4l-7.7 7.7a1.6 1.6 0 0 1-2.2-2.2l7-7"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.7"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  />
                </svg>
                <span>添加文件</span>
                <em>图片 / 视频 / 音频</em>
              </button>
              <button class="ap-plus-item" type="button" @click="pickSkillPack">
                <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                  <path
                    d="M12 3l2.4 5.2 5.6.7-4.1 3.9 1 5.6-4.9-2.7-4.9 2.7 1-5.6L4 8.9l5.6-.7z"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.6"
                    stroke-linejoin="round"
                  />
                </svg>
                <span>安装技能</span>
                <em>.zip / .md</em>
              </button>
            </div>
          </Transition>
        </div>
        <input
          ref="fileEl"
          type="file"
          accept="image/*,video/*,audio/*"
          multiple
          hidden
          @change="onFiles"
        />
        <div class="ap-field-right">
          <!-- 上下文用量：点开看分段构成。浮层挂在这个 wrapper 里，所以
               left:50% 就是用量条的中点，浮层会贴着它正上方展开 -->
          <div ref="usageWrapEl" class="ap-usage-wrap">
            <button
              class="ap-usage"
              type="button"
              :aria-expanded="usageOpen"
              @click.stop="usageOpen = !usageOpen"
            >
              <span class="ap-usage-bar" aria-hidden="true">
                <i :style="{ width: `${Math.min(usagePercent, 100)}%` }" />
              </span>
              <span class="ap-usage-text">{{ usageLabel }}</span>
            </button>
            <Transition name="ap-pop">
              <div v-if="usageOpen" class="ap-usage-pop" @click.stop>
                <div class="ap-usage-pop-title">上下文用量</div>
                <div class="ap-usage-pop-main">
                  <strong class="ap-usage-pop-pct">{{ usage ? `${usagePercent}%` : "—" }}</strong>
                  <span class="ap-usage-pop-sub">
                    <template v-if="usage">已使用 {{ fmtTokens(usagePrompt) }} / {{ fmtTokens(usageLimit) }}</template>
                    <template v-else>回复结束后更新</template>
                  </span>
                </div>
                <div v-if="usage" class="ap-usage-seg" aria-hidden="true">
                  <i class="is-system" :style="{ width: `${usageShare(usageParts.system)}%` }" />
                  <i class="is-tools" :style="{ width: `${usageShare(usageParts.tools)}%` }" />
                  <i class="is-messages" :style="{ width: `${usageShare(usageParts.messages)}%` }" />
                </div>
                <div v-if="usage" class="ap-usage-legend">
                  <span><i class="is-system" />系统提示词<b>{{ usageShare(usageParts.system) }}%</b></span>
                  <span><i class="is-tools" />工具定义<b>{{ usageShare(usageParts.tools) }}%</b></span>
                  <span><i class="is-messages" />对话消息<b>{{ usageShare(usageParts.messages) }}%</b></span>
                </div>
              </div>
            </Transition>
          </div>
          <!-- 模型切换：按连接分组列出配置过的模型，改完立刻对后续消息生效 -->
          <div ref="mswEl" class="ap-msw">
            <button
              class="ap-model"
              :class="{ 'is-on': modelMenuOpen }"
              type="button"
              title="切换模型（右键 / 齿轮打开模型配置）"
              @click.stop="toggleModelMenu()"
              @contextmenu.prevent.stop="openSettings"
            >
              <span class="ap-model-name">{{ currentModel || "未配置模型" }}</span>
              <svg viewBox="0 0 24 24" width="9" height="9" aria-hidden="true">
                <path
                  d="M6 9l6 6 6-6"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2.2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              </svg>
            </button>
            <Transition name="ap-pop">
              <div v-if="modelMenuOpen" class="ap-msw-pop" @click.stop>
                <input
                  v-model="modelQuery"
                  class="ap-msw-search"
                  type="text"
                  placeholder="搜索模型"
                  spellcheck="false"
                  @keydown.stop
                />
                <div class="ap-msw-list">
                  <div v-for="p in filteredProviders" :key="p.id" class="ap-msw-group">
                    <div class="ap-msw-group-name">{{ p.name || p.id }}</div>
                    <button
                      v-for="m in filteredModels(p)"
                      :key="m"
                      class="ap-msw-item"
                      :class="{ 'is-active': p.id === currentProvider && m === currentModel }"
                      type="button"
                      :title="m"
                      @click="pickModel(p.id, m)"
                      @mouseenter="openThinkTip($event, p.id, m)"
                      @mouseleave="closeThinkTipSoon"
                    >
                      <span class="ap-msw-item-name">{{ m }}</span>
                      <!-- 开了思考的模型：右侧小箭头提示「悬停还有东西」 -->
                      <svg
                        v-if="thinkingEnabled(p.id, m)"
                        class="ap-msw-item-more"
                        viewBox="0 0 24 24"
                        width="11"
                        height="11"
                        aria-hidden="true"
                      >
                        <path d="M9 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
                      </svg>
                    </button>
                  </div>
                  <div v-if="!providers.length" class="ap-msw-none">
                    还没有配置模型，点下面「管理模型配置」加一个连接
                  </div>
                  <div v-else-if="!filteredProviders.length" class="ap-msw-none">没有匹配的模型</div>
                </div>
                <button class="ap-msw-more" type="button" @click="openSettings">
                  管理模型配置…
                </button>
              </div>
            </Transition>
          </div>
          <!-- 思考强度气泡：悬停模型行时在右侧弹出，用 Teleport + fixed 定位，
               列表滚动不会把它裁掉 -->
          <Teleport to="body">
            <Transition name="ap-fade">
              <div
                v-if="thinkTip.open"
                class="ap-think-tip"
                :style="{ left: thinkTip.x + 'px', top: thinkTip.y + 'px' }"
                @mouseenter="keepThinkTip"
                @mouseleave="closeThinkTipSoon"
                @pointerdown.stop
                @click.stop
              >
                <div class="ap-think-tip-head">
                  <span class="ap-think-tip-title">思考强度</span>
                  <span class="ap-think-tip-model">{{ thinkTip.model }}</span>
                </div>
                <div class="ap-think-tip-row">
                  <button
                    v-for="level in thinkTipLevels"
                    :key="level"
                    class="ap-think-tip-level"
                    :class="{ 'is-active': level === thinkTipLevel }"
                    type="button"
                    @click="pickThinkingFor(level)"
                  >
                    {{ level === "default" ? "默认" : level }}
                  </button>
                </div>
                <div class="ap-think-tip-note">只影响这条对话后续的消息，历史不变</div>
              </div>
            </Transition>
          </Teleport>
          <button
            v-if="streaming"
            class="ap-send"
            type="button"
            title="停止生成"
            @click="emit('stop')"
          >
            <svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">
              <rect x="6.5" y="6.5" width="11" height="11" rx="2" fill="currentColor" />
            </svg>
          </button>
          <button
            v-else
            class="ap-send"
            type="button"
            title="发送"
            :disabled="(!draft.trim() && !pendingFiles.length) || pendingFiles.some((f) => f.pending)"
            @click="emit('send')"
          >
            <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">
              <path
                d="M12 19V5M6 11l6-6 6 6"
                fill="none"
                stroke="currentColor"
                stroke-width="1.9"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
          </button>
        </div>
      </div>
    </div>
  </footer>

  <!-- 安装技能 / 技能详情：两个独立浮窗，各管各的状态，这边只留触发入口 -->
  <SkillInstallDialog ref="installRef" @installed="onSkillInstalled" />
  <SkillDetailDialog ref="detailRef" />
</template>

<script setup>
import { computed, inject, nextTick, onBeforeUnmount, onMounted, reactive, ref } from "vue";
import {
  activeSkills,
  currentModel,
  currentProvider,
  currentThinking,
  draft,
  loadAgentConfig,
  MAX_ACTIVE_SKILLS,
  pendingFiles,
  providerById,
  providers,
  setModel,
  setThinking,
  skillById,
  skills,
  streaming,
  thinkingEnabled,
  toggleActiveSkill,
  usage,
  viewUrlOf,
} from "./useAgent.js";
import { toast } from "../../shared/useToast.js";
import { openDialog } from "../../shared/dialogState.js";
import { textMeta } from "./utils/agentText.js";
import { uploadMediaAttachment } from "./api.js";
// 拖资产库 / 画布节点素材进输入区：载荷和画布那边是同一套私有类型
import { FILE_ASSET_DRAG_TYPE, propertyToInput } from "../../shared/assetDrag.js";
import { useOutsideClose } from "./useFloating.js";
// 安装技能 / 技能详情：入口都在输入区（「+」菜单、技能列表的铅笔）
import SkillInstallDialog from "./SkillInstallDialog.vue";
import SkillDetailDialog from "./SkillDetailDialog.vue";
// 浮层动画和文件卡样式是多组件共用，放全局
import "./styles/transitions.css";
import "./styles/files.css";

const graph = inject("canvasGraph");

// 发送 / 停止都会动对话状态（消息列表、落盘、滚动），这些留在父组件，
// 这边只负责收附件、收浮层，把动作发出去
const emit = defineEmits(["send", "stop"]);

// ---------------------------------------------------------------- 附件（图片 / 视频 / 音频）
// 图片读成 data URL 随消息发送，配置了视觉模型时上游能直接看图；
// 视频 / 音频先传到 ComfyUI 的 input 目录，消息里只留 {filename, subfolder, type} 引用
// ——几十 MB 的 base64 塞进对话既撑爆请求体，模型也吃不下。
// pendingFiles 在 useAgent 里（模块级），关面板不丢
const dragging = ref(false);
const fileEl = ref(null);
const plusOpen = ref(false);
const MAX_FILES = 6;
const MAX_IMAGE = 50 * 1024 * 1024; // 单张图 50MB
const MAX_MEDIA = 64 * 1024 * 1024; // 单个视频 / 音频 64MB
// 粘贴多长的文本才折成卡片：18 行以上、或 2000 字以上。
// 阈值太低会把「两句话分行写」也收走，太高又拦不住整段日志
const TEXT_CARD_LINES = 18;
const TEXT_CARD_CHARS = 2000;
// 节点媒体条拖出来的私有类型；和 App.vue、Node/index.vue 保持同一个字符串
const NODE_MEDIA_DRAG_TYPE = "application/x-infinite-canvas-asset";

// 修饰键拖素材（画布手势）落在输入框上时也会点亮输入区：
// 那条路径不走 HTML5 拖放，拿不到 dragover，只能看 useGraph 的状态
const dropActive = computed(() => dragging.value || !!graph?.mediaDragOverAgent?.value);

let attSeq = 0;
function nextAttId() {
  attSeq += 1;
  return `att-${Date.now()}-${attSeq}`;
}

function kindOf(file) {
  const type = file.type || "";
  if (type.startsWith("image/")) return "image";
  if (type.startsWith("video/")) return "video";
  if (type.startsWith("audio/")) return "audio";
  return "";
}

function pickFiles() {
  plusOpen.value = false;
  fileEl.value?.click();
}

function onFiles(event) {
  addFiles(event.target.files);
  event.target.value = "";
}

function onPaste(event) {
  const data = event.clipboardData;
  if (!data) return;
  const files = data.files;
  if (files && files.length) {
    event.preventDefault();
    addFiles(files);
    return;
  }
  // 纯文本：短的照常插进输入框，长文本（代码、日志、文章）收成一张卡片。
  // 否则输入框被撑成一面墙，想补一句话还得先滚到底
  const text = data.getData("text/plain") || "";
  if (!text) return;
  if (text.split("\n").length >= TEXT_CARD_LINES || text.length >= TEXT_CARD_CHARS) {
    if (addPastedText(text)) event.preventDefault();
  }
}

// 只有输入框接拖放：系统文件、资产库文件、画布节点素材都只认 .ap-input 这块落点，
// 拖到面板其他区域不高亮也不添加
function hasAcceptedDrag(event) {
  const types = Array.from(event.dataTransfer?.types || []);
  return (
    types.includes("Files") ||
    types.includes(FILE_ASSET_DRAG_TYPE) ||
    types.includes(NODE_MEDIA_DRAG_TYPE)
  );
}

function onInputDragOver(event) {
  if (!hasAcceptedDrag(event)) return;
  dragging.value = true;
}

function onInputDragLeave(event) {
  // 在输入框内部子元素（附件芯片、按钮）之间移动不算离开
  if (event.relatedTarget && event.currentTarget.contains(event.relatedTarget)) return;
  dragging.value = false;
}

// 拖到面板外松手 / 按 Esc 取消时，dragleave 不一定补发，这里兜一次底
function resetPanelDrag() {
  dragging.value = false;
}

function onDrop(event) {
  dragging.value = false;
  const dt = event.dataTransfer;
  if (!dt) return;
  // 节点媒体条：载荷只有 {nodeId, index}，按画布数据取回那一条素材
  const nodeRaw = dt.getData(NODE_MEDIA_DRAG_TYPE);
  if (nodeRaw) {
    try {
      const { nodeId, index } = JSON.parse(nodeRaw);
      const node = (graph?.nodes?.value || []).find((item) => item.id === nodeId);
      const media = (node?.data?.media || [])[index];
      if (media?.ref?.filename) {
        addRefs([{ ...media.ref, name: media.name, kind: media.kind }]);
      }
    } catch {
      // 数据不合法就忽略这次拖放
    }
    return;
  }
  // 资产库：和拖到画布是同一种载荷，收藏目录先复制进 input
  const libraryRaw = dt.getData(FILE_ASSET_DRAG_TYPE);
  if (libraryRaw) {
    let refs = [];
    try {
      const parsed = JSON.parse(libraryRaw);
      refs = (Array.isArray(parsed) ? parsed : [parsed]).filter((ref) => ref && ref.filename);
    } catch {
      return;
    }
    if (refs.some((ref) => ref.type === "property")) {
      propertyToInput(refs).then((next) => addRefs(next));
      return;
    }
    addRefs(refs);
    return;
  }
  addFiles(dt.files);
}

// 画布上按住修饰键拖节点素材时，useGraph 把这一批素材发过来
function onAgentAttach(event) {
  const items = event.detail?.items || [];
  addRefs(
    items
      .filter((item) => item?.ref?.filename)
      .map((item) => ({ ...item.ref, name: item.name, kind: item.kind }))
  );
}

function kindOfName(name) {
  const ext = String(name || "").toLowerCase().match(/\.([a-z0-9]+)$/)?.[1] || "";
  if (["png", "jpg", "jpeg", "webp", "gif", "bmp", "avif"].includes(ext)) return "image";
  if (["mp4", "webm", "mov", "mkv", "m4v"].includes(ext)) return "video";
  if (["mp3", "wav", "flac", "m4a", "ogg", "aac"].includes(ext)) return "audio";
  return "";
}

// 画布 / 资产库里的素材已经在 ComfyUI 的目录里了，不再上传：
// 视频音频直接留引用；图片要转 data URL 才能发多模态，转完才算可发送
async function addRefs(refs) {
  for (const ref of refs) {
    if (pendingFiles.value.length >= MAX_FILES) {
      toast.info(`一次最多带 ${MAX_FILES} 个附件`);
      break;
    }
    const kind = ref.kind || kindOfName(ref.filename);
    if (!kind) continue;
    const target = {
      filename: ref.filename,
      subfolder: ref.subfolder || "",
      type: ref.type || "input",
    };
    const name = ref.name || ref.filename;
    if (kind !== "image") {
      pendingFiles.value.push(
        reactive({
          id: nextAttId(),
          kind,
          name,
          url: viewUrlOf(target),
          pending: false,
          ref: target,
          error: "",
        })
      );
      continue;
    }
    // 先拿 /view 当预览，dataUrl 转完再补上；没有 dataUrl 的图片发送时会被跳过。
    // 素材库里选的图本来就在磁盘上，ref 直接带上，工作流能直接引用
    const att = reactive({
      id: nextAttId(),
      kind,
      name,
      url: viewUrlOf(target),
      dataUrl: "",
      pending: true,
      ref: target,
      error: "",
    });
    pendingFiles.value.push(att);
    try {
      const response = await fetch(viewUrlOf(target));
      if (!response.ok) throw new Error("读取失败");
      const blob = await response.blob();
      att.dataUrl = await readDataUrl(new File([blob], ref.filename, { type: blob.type || "image/png" }));
      att.pending = false;
    } catch {
      removePending(att);
      toast.error(`「${name}」读取失败，没加进来`);
    }
  }
  // 加完素材直接把光标交回输入框，接着打字就行
  draftEl.value?.focus();
}

function readDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(new Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}

function addFiles(fileList) {
  if (!fileList) return;
  let skippedTooLarge = 0;
  let skippedUnknownType = 0;
  for (const file of Array.from(fileList)) {
    if (pendingFiles.value.length >= MAX_FILES) break;
    const kind = kindOf(file);
    if (!kind) {
      skippedUnknownType += 1;
      continue;
    }
    if (kind === "image") {
      if (file.size > MAX_IMAGE) {
        skippedTooLarge += 1;
        continue;
      }
      // 图要同时喂给两个地方：data URL 给模型看，落盘后的文件名给工作流。
      // 只留 data URL 的话，模型认得图却叫不出文件名，工具层就断了
      const att = reactive({
        id: nextAttId(),
        kind,
        name: file.name,
        url: "",
        dataUrl: "",
        pending: true,
        ref: null,
        error: "",
      });
      pendingFiles.value.push(att);
      readDataUrl(file)
        .then((dataUrl) => {
          att.dataUrl = dataUrl;
          att.url = dataUrl;
          // 落盘失败也不挡发送：还能当纯视觉输入用，只是工作流引用不了
          return uploadAttachment(file, att, dataUrl);
        })
        .catch(() => removePending(att));
      continue;
    }
    // 视频 / 音频：先落进 input 目录，成功之后再算「可发送」
    if (file.size > MAX_MEDIA) {
      skippedTooLarge += 1;
      continue;
    }
    const att = reactive({ id: nextAttId(), kind, name: file.name, url: "", pending: true, ref: null, error: "" });
    pendingFiles.value.push(att);
    uploadAttachment(file, att);
  }
  if (skippedTooLarge || skippedUnknownType) {
    const parts = [];
    if (skippedTooLarge) parts.push(`${skippedTooLarge} 个文件过大`);
    if (skippedUnknownType) parts.push(`${skippedUnknownType} 个类型不支持`);
    toast.error(`已跳过 ${parts.join("、")}。图片上限 50MB，视频/音频上限 64MB`);
  }
  // 加完素材直接把光标交回输入框，接着打字就行
  draftEl.value?.focus();
}

function removePending(att) {
  const i = pendingFiles.value.indexOf(att);
  if (i >= 0) pendingFiles.value.splice(i, 1);
}

// 粘贴的长文本折成一张卡片：正文原样留在 att.text 里，发送时拼进请求正文。
// 返回 false 表示没折（附件已满 / 空文本），此时让浏览器照常粘进输入框
function addPastedText(raw) {
  if (pendingFiles.value.length >= MAX_FILES) return false;
  const body = raw.replace(/\r\n?/g, "\n").replace(/\s+$/, "");
  if (!body.trim()) return false;
  let name = "粘贴文本.txt";
  let n = 1;
  while (pendingFiles.value.some((f) => f.name === name)) {
    n += 1;
    name = `粘贴文本 ${n}.txt`;
  }
  pendingFiles.value.push(
    reactive({
      id: nextAttId(),
      kind: "text",
      name,
      text: body,
      lines: body.split("\n").length,
      size: new Blob([body]).size,
    })
  );
  return true;
}

async function uploadAttachment(file, att, knownDataUrl = "") {
  try {
    const dataUrl = knownDataUrl || (await readDataUrl(file));
    const data = await uploadMediaAttachment(dataUrl, file.name);
    if (!data?.filename) throw new Error("上传失败");
    att.ref = {
      filename: data.filename,
      subfolder: data.subfolder || "",
      type: data.type || "input",
    };
    att.url = `/view?${new URLSearchParams(att.ref).toString()}`;
    att.error = "";
  } catch (err) {
    att.error = err.message || "上传失败";
  } finally {
    att.pending = false;
  }
}

// ---------------------------------------------------------------- 模型切换
// 配置本身在独立弹窗里（agent/dialogs/AgentSettings.vue），这里只负责「用哪个」
const modelMenuOpen = ref(false);
const modelQuery = ref("");
// 当前连接：用量上限等展示口径跟着它走
const currentProviderCfg = computed(() => providerById(currentProvider.value) || null);

function filteredModels(provider) {
  const query = modelQuery.value.trim().toLowerCase();
  return (provider.models || []).filter((name) => !query || name.toLowerCase().includes(query));
}

// 搜索只过滤模型行：连接名不参与匹配，免得搜 "qwen" 时把整组带出来
const filteredProviders = computed(() => providers.value.filter((p) => filteredModels(p).length));

function toggleModelMenu() {
  if (modelMenuOpen.value) {
    modelMenuOpen.value = false;
    return;
  }
  // 打开前补拉一次：设置弹窗里刚加的模型要能直接看到
  if (!providers.value.length) loadAgentConfig();
  modelQuery.value = "";
  modelMenuOpen.value = true;
}

function closeModelMenu() {
  hideThinkTip();
  modelMenuOpen.value = false;
}

// 切换模型：立刻对后续消息生效，历史保留；选择记在这条会话里
function pickModel(providerId, model) {
  hideThinkTip();
  setModel(providerId, model);
  modelMenuOpen.value = false;
}

// 思考强度气泡：悬停「开了思考」的模型行才出现，位置按该行算
const thinkTip = reactive({ open: false, provider: "", model: "", x: 0, y: 0 });
// 鼠标从模型行移到气泡上有几十像素空隙，直接关会闪，给一个小延迟
let thinkTipTimer = 0;

const thinkTipLevels = computed(() => {
  const provider = providerById(thinkTip.provider);
  return (provider && provider.thinking_values) || [];
});

// 气泡里高亮的档位：只有「气泡指向的模型就是当前模型」时才显示会话当前值，
// 否则说明还没选它，不标任何档，避免误读成这个模型已经是高
const thinkTipLevel = computed(() => {
  const same =
    thinkTip.provider === currentProvider.value && thinkTip.model === currentModel.value;
  return same ? currentThinking.value : "";
});

function openThinkTip(event, providerId, model) {
  if (!thinkingEnabled(providerId, model)) return;
  window.clearTimeout(thinkTipTimer);
  const rect = event.currentTarget.getBoundingClientRect();
  const width = 208;
  const height = 132;
  // 右边放不下就翻到左侧，上下都夹在视口内
  const right = rect.right + 8;
  thinkTip.x = right + width > window.innerWidth - 8 ? Math.max(8, rect.left - width - 8) : right;
  thinkTip.y = Math.min(Math.max(8, rect.top - 6), window.innerHeight - height - 8);
  thinkTip.provider = providerId;
  thinkTip.model = model;
  thinkTip.open = true;
}

function keepThinkTip() {
  window.clearTimeout(thinkTipTimer);
}

function closeThinkTipSoon() {
  window.clearTimeout(thinkTipTimer);
  thinkTipTimer = window.setTimeout(() => {
    thinkTip.open = false;
  }, 140);
}

function hideThinkTip() {
  window.clearTimeout(thinkTipTimer);
  thinkTip.open = false;
}

// 选档位 = 用「这个模型 + 这个强度」：模型不同就先切过去，避免出现
// 「切到 A 模型却用着 B 模型的强度」这种对不上的状态
function pickThinkingFor(level) {
  if (thinkTip.provider !== currentProvider.value || thinkTip.model !== currentModel.value) {
    setModel(thinkTip.provider, thinkTip.model);
  }
  setThinking(level);
}

function openSettings() {
  modelMenuOpen.value = false;
  openDialog("agent-settings");
}

// ---------------------------------------------------------------- 技能
// 技能是知识包：勾上的这一轮把正文整段塞进 system，没勾的只在清单里留一行，
// 模型需要时自己用 load_skill 读。勾选不新开会话、也不清历史，下一条消息生效。
// 入口两个：输入框里敲 /（↑↓ 选、回车展开 / 收起），以及输入框上方的 chip。
const skillMenuOpen = ref(false);
const skillIndex = ref(0);
// 列表容器：↑↓ 换选项时要把选中那条滚进视野。技能一多，光换高亮不滚，
// 用户根本不知道现在选的是哪一个
const skillListEl = ref(null);

/** 把当前选中项滚进列表可视区。只在真的出界时才动，已在视野里就不碰——
 *  否则每按一下都微调一次 scrollTop，看着像列表在抖 */
function scrollSkillIntoView() {
  const list = skillListEl.value;
  const el = list?.children?.[skillIndex.value];
  if (!list || !el) return;
  const box = list.getBoundingClientRect();
  const item = el.getBoundingClientRect();
  // 4px 余量：贴着边缘时留条缝，看得出上面 / 下面还有内容
  if (item.top < box.top) list.scrollTop += item.top - box.top - 4;
  else if (item.bottom > box.bottom) list.scrollTop += item.bottom - box.bottom + 4;
}

function openSkillMenu() {
  // 打开时先落到「第一个已勾的」，没有就从头开始
  const at = skills.value.findIndex((item) => activeSkills.value.includes(item.id));
  skillIndex.value = Math.max(0, at);
  skillMenuOpen.value = true;
  // 面板是 v-if 现挂的，DOM 还没出来：等一帧再滚，
  // 否则技能多的时候打开面板看不到已经勾上的那几条
  nextTick(scrollSkillIntoView);
}

const draftEl = ref(null);

/* 写长了要能看到结尾：输入框只有三行高，原生只在「输的时候光标还在视野里」才自动滚，
   草稿回填、整段粘贴这类改法会停在顶部，看到的一直是开头。
   只在光标位于末尾时滚到底——在中间改字不该把视图拽走 */
function keepDraftAtBottom() {
  const el = draftEl.value;
  if (!el || el.selectionStart < el.value.length) return;
  el.scrollTop = el.scrollHeight;
}

// 面板里点条目：勾上 / 取消勾选。面板不关，方便连着勾几个
function onPickSkill(item) {
  if (!item) return;
  if (toggleActiveSkill(item.id) === "max") {
    toast.info(`最多同时展开 ${MAX_ACTIVE_SKILLS} 个技能`);
  }
  // 点条目会把焦点从输入框拿走，面板又不关：勾完几个接着打字得先点回来，
  // 所以勾完就把焦点还回去
  draftEl.value?.focus();
  // 真正选中技能之后，才把触发面板的那个 "/" 从草稿里去掉
  dropSlash();
}

// 敲 "/" 弹技能面板。"/" 本身照常留在草稿里（敲了就看得见），
// 只有选中技能时才去掉，所以这里不能用 keydown preventDefault 拦输入
const slashAt = ref(-1);

function onDraftInput(event) {
  if (event?.data === "/") {
    slashAt.value = (event.target?.selectionStart ?? draft.value.length) - 1;
    openSkillMenu();
  } else if (skillMenuOpen.value) {
    // 面板已经是「敲 / 那一刻」的入口，接着打别的字就说明不是来选技能的，收起来
    skillMenuOpen.value = false;
  }
  keepDraftAtBottom();
}

function dropSlash() {
  const at = slashAt.value;
  slashAt.value = -1;
  if (at < 0 || draft.value[at] !== "/") return;
  draft.value = draft.value.slice(0, at) + draft.value.slice(at + 1);
  // 光标留在原来的位置，不要因为删了一个字符就跳到末尾
  nextTick(() => draftEl.value?.setSelectionRange(at, at));
}

function isActive(id) {
  return activeSkills.value.includes(id);
}

// ---------------------------------------------------------------- 安装技能 / 技能详情
// 两个浮窗各自管状态（SkillInstallDialog / SkillDetailDialog），这边只留触发入口：
// 先把输入区的菜单收起来，再把动作转给子组件
const installRef = ref(null);
const detailRef = ref(null);

function pickSkillPack() {
  plusOpen.value = false;
  installRef.value?.open();
}

function openSkillDetail(id) {
  skillMenuOpen.value = false;
  detailRef.value?.open(id);
}

/** 刚装完点「立即展开」：直接勾上，省得再去面板里找一遍 */
function onSkillInstalled(id) {
  if (id && !activeSkills.value.includes(id)) toggleActiveSkill(id);
}

// 面板头部「已安装 N 个」：技能全是用户装的，没有内置的那两个了
const installedCount = computed(() => skills.value.length);

// ---------------------------------------------------------------- 上下文用量
// 后端每轮请求前推一次 { prompt, limit, parts }；还没跑过任何一轮时按配置里的
// 上限先显示 0，不至于空着
const usageOpen = ref(false);
const usagePrompt = computed(() => usage.value?.prompt || 0);
const usageLimit = computed(
  () => usage.value?.limit || (Number(currentProviderCfg.value?.context_tokens) || 128) * 1024
);
const usageParts = computed(() => usage.value?.parts || { system: 0, tools: 0, messages: 0 });
const usagePercent = computed(() => {
  const limit = usageLimit.value || 1;
  return Math.round((usagePrompt.value / limit) * 1000) / 10;
});

// 图例和分段条都按「占上下文上限」算：三段加起来正好等于顶部那个百分比，
// 条上剩下的灰色轨道就是还没用到的额度。
// （以前是按「占已用量」算的，三段必然铺满整条，看不出还剩多少）
function usageShare(value) {
  const limit = usageLimit.value || 1;
  return Math.round(((Number(value) || 0) / limit) * 1000) / 10;
}

function fmtTokens(n) {
  const value = Number(n) || 0;
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)}M`;
  if (value >= 1000) return `${(value / 1000).toFixed(1)}K`;
  return String(value);
}

// 还没跑过任何一轮时显示「—」而不是 0：0 会让人以为这轮没算
const usageLabel = computed(() =>
  usage.value
    ? `${fmtTokens(usagePrompt.value)} / ${fmtTokens(usageLimit.value)}`
    : `— / ${fmtTokens(usageLimit.value)}`
);

// ---------------------------------------------------------------- 键盘
function onKeydown(event) {
  // 技能面板开着时键盘归它用：↑↓ 选、回车确认、Esc 关掉
  if (skillMenuOpen.value) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const total = skills.value.length;
      if (total) {
        const step = event.key === "ArrowDown" ? 1 : -1;
        skillIndex.value = (skillIndex.value + step + total) % total;
        // 高亮换了就得让那一条可见，否则选到列表外面去了还不知道
        nextTick(scrollSkillIntoView);
      }
      return;
    }
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      const item = skills.value[skillIndex.value];
      if (item) onPickSkill(item);
      return;
    }
  }
  if (event.key !== "Enter") return;
  if (event.isComposing || event.shiftKey || streaming.value) return;
  event.preventDefault();
  emit("send");
}

// ---------------------------------------------------------------- 浮层的根节点
// 点外面收起：以前集中在父组件的 onDocPointerDown 里按 class 判断，现在是每层自己盯自己
const plusWrapEl = ref(null);
const skillMenuEl = ref(null);
const usageWrapEl = ref(null);
const mswEl = ref(null);

useOutsideClose(plusWrapEl, plusOpen, () => (plusOpen.value = false));
// 技能面板只由「输入框里敲 /」打开，没有触发按钮，只盯面板自己
useOutsideClose(skillMenuEl, skillMenuOpen, () => (skillMenuOpen.value = false));
useOutsideClose(usageWrapEl, usageOpen, () => (usageOpen.value = false));
// 思考强度气泡是 Teleport 到 body 的，在气泡上按下不算「点外面」（模板里 @pointerdown.stop）
useOutsideClose(mswEl, modelMenuOpen, closeModelMenu);

// Esc：先收输入区自己的浮层，全收着就返回 false，让父组件去关面板
function closePopovers() {
  if (modelMenuOpen.value) {
    closeModelMenu();
    return true;
  }
  if (usageOpen.value) {
    usageOpen.value = false;
    return true;
  }
  if (plusOpen.value) {
    plusOpen.value = false;
    return true;
  }
  if (skillMenuOpen.value) {
    skillMenuOpen.value = false;
    return true;
  }
  return false;
}

onMounted(() => {
  window.addEventListener("infinite-canvas:agent-attach", onAgentAttach);
  window.addEventListener("dragend", resetPanelDrag, true);
  window.addEventListener("drop", resetPanelDrag, true);
});

onBeforeUnmount(() => {
  window.removeEventListener("infinite-canvas:agent-attach", onAgentAttach);
  window.removeEventListener("dragend", resetPanelDrag, true);
  window.removeEventListener("drop", resetPanelDrag, true);
});

// 对外：拖放落点就在本组件的输入框上，不再需要父组件转发；Esc 由父组件转发进来
defineExpose({ closePopovers });
</script>

<style scoped>
.ap-input {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  /* 技能条高度：chip 23px + 上下内边距 5px×2。
     附件行要按它让位，所以写成变量和技能条共用一份 */
  --ap-skill-bar-h: 33px;
  /* 圆角和高亮虚线常驻（常态透明），只淡入淡出颜色：
     否则高亮撤掉的瞬间圆角跟着回到 0，底色还在渐隐，会闪一下直角 */
  border-radius: 12px;
  background: transparent;
  transition: background-color 0.15s ease;
}

/* 拖文件 / 素材悬停在输入区上时高亮：底色 + 虚线描边，两种拖拽（HTML5 与修饰键手势）都走这里。
   虚线用伪元素画，outline 的圆角在各浏览器上不一致 */
.ap-input.is-drop {
  background: var(--c-accent-weak);
}

.ap-input::after {
  content: "";
  position: absolute;
  inset: 4px;
  border: 1px dashed transparent;
  border-radius: 10px;
  pointer-events: none;
  transition: border-color 0.15s ease;
}

.ap-input.is-drop::after {
  border-color: var(--c-accent);
}

/* 待发送附件：压在输入框顶部的内边距里，看上去是「输入框里装着素材」。
   一行放不下就横着滚（和技能条一个套路），不往下叠、不把输入框撑高 */
.ap-pending {
  position: absolute;
  /* 输入框外侧 10px 内边距之外，还要让开 1px 边框 + 8px 内缩 */
  /* 输入框外壳的 10px 内边距 + 1px 边框 + 11px 内缩，
     和输入框文字的左内边距对齐 */
  top: 22px;
  left: 22px;
  right: 22px;
  /* 盖在 textarea（z-index 2）和底部工具栏（3）上面 */
  z-index: 4;
  display: flex;
  gap: 6px;
  overflow-x: auto;
  overflow-y: hidden;
  padding-bottom: 2px;
  scrollbar-width: none;
}

.ap-pending::-webkit-scrollbar {
  display: none;
}

/* 附件行占的高度：11px 内缩 + 52px 卡片 + 6px 间距。
   textarea 从这儿往下开始排版，文字才不会钻到卡片底下 */
.ap-input:has(.ap-pending) .ap-textarea {
  padding-top: 69px;
}

.ap-pending-item {
  position: relative;
  width: 52px;
  height: 52px;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid var(--c-line-strong);
}

.ap-pending-item img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

/* 粘贴的长文本：不是缩略图，是一张「文件卡」——图标 + 文件名 + 行数体积。
   覆盖掉方格的固定尺寸和 overflow，否则第二行会被裁掉 */
.ap-pending-item.is-text {
  display: flex;
  align-items: center;
  gap: 8px;
  width: auto;
  height: auto;
  max-width: 100%;
  padding: 7px 8px 7px 9px;
  border-radius: 10px;
  background: var(--c-surface-3);
  overflow: visible;
}

.ap-file-del {
  flex: none;
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
  opacity: 0.65;
}

.ap-file-del:hover {
  opacity: 1;
  background: color-mix(in srgb, var(--c-text) 12%, transparent);
}

.ap-pending-del {
  position: absolute;
  top: 2px;
  right: 2px;
  width: 16px;
  height: 16px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  cursor: pointer;
}

/* 视频 / 音频附件：格子里放名字，图本身在 input 目录里 */
.ap-pending-item video {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.ap-pending-kind {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  background: var(--c-surface-3);
  color: var(--c-muted);
  font-size: 11px;
}

.ap-pending-name {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 2px 4px;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  font-size: 9px;
  line-height: 1.3;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 上传中：压一层遮罩 + 转圈，避免用户以为已经可以发了 */
.ap-pending-loading {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgba(0, 0, 0, 0.4);
}

.ap-pending-loading::after {
  content: "";
  width: 12px;
  height: 12px;
  border: 1.5px solid rgba(255, 255, 255, 0.35);
  border-top-color: #fff;
  border-radius: 50%;
  animation: ap-spin 0.8s linear infinite;
}

@keyframes ap-spin {
  to {
    transform: rotate(360deg);
  }
}

/* 左下角的「+」：点开是加文件菜单。
   菜单不挂在 wrap 上，而是浮到整个输入框上方——挂在 wrap 上会盖住输入框里的字 */
/* 加号按钮的定位容器：菜单相对它浮在按钮正上方、向右展开 */
.ap-plus-wrap {
  position: relative;
  flex: none;
}

/* 加文件：实底圆形按钮。透明背景在深色输入框里几乎看不见，
   做成有填充的圆钮，和右边发送按钮同高 */
.ap-plus {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--c-text) 12%, transparent);
  color: var(--c-text);
  cursor: pointer;
  transition: background 0.15s, color 0.15s, transform 0.2s cubic-bezier(0.2, 0.9, 0.3, 1);
}

.ap-plus:hover,
.ap-plus.is-on {
  background: color-mix(in srgb, var(--c-text) 20%, transparent);
  color: var(--c-text);
}

/* 菜单展开时「+」转 45° 变成「×」：同一颗按钮表达开 / 关 */
.ap-plus.is-on {
  transform: rotate(45deg);
}

.ap-plus-menu {
  position: absolute;
  left: 0;
  bottom: calc(100% + 8px);
  z-index: 12;
  min-width: 208px;
  padding: 4px;
  border: 1px solid var(--c-line-strong);
  border-radius: 10px;
  background: var(--c-surface);
  box-shadow: 0 12px 30px var(--c-shadow);
  /* 从按钮那一角长出来，和「+」转 45° 的动作同一个起点 */
  transform-origin: left bottom;
}

/* 菜单进出：淡入 + 上浮 + 轻微放大，比单纯淡入更有"从按钮弹出"的感觉 */
.ap-menu-enter-active,
.ap-menu-leave-active {
  transition: opacity 0.14s ease, transform 0.14s cubic-bezier(0.2, 0.9, 0.3, 1);
}

.ap-menu-enter-from,
.ap-menu-leave-to {
  opacity: 0;
  transform: translateY(4px) scale(0.96);
}

.ap-plus-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 8px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--c-text);
  font-family: inherit;
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}

.ap-plus-item:hover {
  background: var(--c-hover);
}

.ap-plus-item em {
  margin-left: auto;
  color: var(--c-muted);
  font-style: normal;
  font-size: 10.5px;
}

/* 输入框外壳：左下角加文件，右下角用量 / 模型 / 发送 */
.ap-field {
  --ap-bar-h: 44px; /* 底栏高度：按钮 28px + 上下内边距 8px×2 */
  position: relative;
}

.ap-textarea {
  display: block; /* 去掉行内元素底部那几像素基线间隙，底栏才能和边框对齐 */
  /* 压住技能条：技能条绝对定位在输入框上沿、往下沉那半程要缩到输入框背后。
     它是不透明底色的，抬到技能条上面才能把沉下去的那截挡住 */
  position: relative;
  z-index: 2;
  width: 100%;
  resize: none;
  /* 下内边距留出整条底栏：滚到底时最后一行停在底栏上方，不会钻到按钮底下 */
  padding: 9px 11px var(--ap-bar-h);
  border: 1px solid var(--c-line-strong);
  border-radius: 12px;
  background: var(--c-surface-3);
  color: var(--c-text);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.6;
  outline: none;
  /* 外阴影：技能行贴在它上面时，靠这层阴影把输入框「抬」到色块前面。
     上面那层必须往上投（负 y）——只往下投的话，正好被贴着它的技能行盖住，
     接缝处还是一条平线，看不出前后。下面那层负责把输入框从面板上托起来 */
  box-shadow:
    0 -3px 12px -4px var(--c-shadow),
    0 10px 24px -12px var(--c-shadow);
  transition: border-color 0.15s;
}

.ap-textarea::placeholder {
  color: var(--c-muted);
}

.ap-textarea:focus {
  border-color: var(--c-accent);
}

/* 底栏：浮在输入框底部，从下往上渐隐。
   渐变不是为了好看——textarea 的下内边距只在「滚到最底」时保护最后一行，
   停在中间位置时文字照样会经过底部这条带。实色底会把字硬生生盖掉，
   渐变则让经过的文字自然淡出。和节点上提示词框（.panel-footer）同一套做法。
   pointer-events: none 让渐变区不挡文字的选择与滚动，只有按钮接收事件 */
.ap-field-bar {
  position: absolute;
  left: 1px;
  right: 1px;
  bottom: 1px;
  /* 底栏是叠在 textarea 上的，textarea 抬到 z-index 2 之后这里得再高一层，
     否则按钮会被输入框的底色盖住 */
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 8px;
  border-radius: 0 0 11px 11px;
  background: linear-gradient(
    to top,
    var(--c-surface-3) 0%,
    var(--c-surface-3) 54%,
    transparent 100%
  );
  pointer-events: none;
}

.ap-field-bar > * {
  pointer-events: auto;
}

.ap-field-right {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

/* 用量条的定位容器：浮层相对它居中，才能贴着用量条正上方展开 */
.ap-usage-wrap {
  position: relative;
  display: flex;
}

/* 上下文用量：一条细进度条 + 数字，点开看构成 */
.ap-usage {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 3px 7px;
  border: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--c-text) 7%, transparent);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 10.5px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

.ap-usage:hover {
  background: color-mix(in srgb, var(--c-text) 12%, transparent);
  color: var(--c-text);
}

.ap-usage-bar {
  width: 34px;
  height: 3px;
  border-radius: 2px;
  background: color-mix(in srgb, var(--c-text) 14%, transparent);
  overflow: hidden;
}

.ap-usage-bar i {
  display: block;
  height: 100%;
  background: var(--c-accent);
  transition: width 0.2s;
}

.ap-usage-text {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* 模型切换：底栏右侧的胶囊按钮 + 向上展开的弹层 */
.ap-msw {
  position: relative;
  flex: 0 1 auto;
  min-width: 0;
}

.ap-model {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 150px;
  padding: 3px 8px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  white-space: nowrap;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s;
}

.ap-model-name {
  overflow: hidden;
  text-overflow: ellipsis;
}

.ap-model:hover,
.ap-model.is-on {
  border-color: var(--c-accent);
  color: var(--c-text);
}

/* 弹层贴按钮上沿展开：底栏在最下面，往下展开会顶出面板 */
.ap-msw-pop {
  position: absolute;
  right: 0;
  bottom: calc(100% + 8px);
  z-index: 15;
  display: flex;
  flex-direction: column;
  width: 268px;
  max-height: 340px;
  padding: 8px;
  border: 1px solid var(--c-line-strong);
  border-radius: 12px;
  background: var(--c-surface);
  box-shadow: 0 14px 34px var(--c-shadow);
}

.ap-msw-search {
  flex: 0 0 auto;
  height: 28px;
  margin-bottom: 6px;
  padding: 0 8px;
  border: 1px solid var(--c-line-strong);
  border-radius: 8px;
  background: var(--c-surface-2);
  color: var(--c-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
}

.ap-msw-search:focus {
  border-color: var(--c-accent);
}

.ap-msw-list {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
}

.ap-msw-group + .ap-msw-group {
  margin-top: 6px;
  padding-top: 6px;
  border-top: 1px solid var(--c-line);
}

.ap-msw-group-name {
  padding: 3px 8px;
  color: var(--c-muted);
  font-size: 10.5px;
  letter-spacing: 0.02em;
}

.ap-msw-item {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 6px 9px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--c-text);
  font-family: inherit;
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}

/* 名字过长时自己省略，别把右侧的小箭头挤出去 */
.ap-msw-item-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.ap-msw-item-more {
  flex: 0 0 auto;
  color: var(--c-muted-2);
}

.ap-msw-item:hover .ap-msw-item-more {
  color: var(--c-text);
}

.ap-msw-item:hover {
  background: var(--c-hover);
}

.ap-msw-item.is-active {
  background: var(--c-accent-weak);
  color: var(--c-accent);
}

.ap-msw-none {
  padding: 6px 9px;
  color: var(--c-muted);
  font-size: 11.5px;
}

.ap-msw-more {
  flex: 0 0 auto;
  margin-top: 6px;
  padding: 6px 8px;
  border: 0;
  border-top: 1px solid var(--c-line);
  background: transparent;
  color: var(--c-accent);
  font-family: inherit;
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
}

/* 思考强度气泡：悬停模型行时浮在列表右侧 */
.ap-think-tip {
  position: fixed;
  z-index: 60;
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 208px;
  padding: 10px 11px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-surface-2);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.32);
}

.ap-think-tip-head {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.ap-think-tip-title {
  /* 不能被右边的模型名挤成两行（「思考强 / 度」） */
  flex: 0 0 auto;
  white-space: nowrap;
  color: var(--c-text);
  font-size: 11px;
  font-weight: 600;
}

.ap-think-tip-model {
  flex: 1 1 auto;
  min-width: 0;
  color: var(--c-muted-2);
  font-size: 10.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: right;
}

.ap-think-tip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.ap-think-tip-level {
  padding: 4px 10px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11.5px;
  cursor: pointer;
}

.ap-think-tip-level:hover {
  border-color: var(--c-border-strong);
  color: var(--c-text);
}

.ap-think-tip-level.is-active {
  border-color: color-mix(in srgb, var(--c-accent) 55%, transparent);
  background: var(--c-accent-weak);
  color: var(--c-accent);
}

.ap-think-tip-note {
  color: var(--c-muted-2);
  font-size: 10.5px;
  line-height: 1.45;
}

.ap-msw-more:hover {
  background: var(--c-hover);
}

/* 用量浮层：贴着用量条正上方展开（left:50% 对准它的中点，再用负 margin 拉回半个宽度）。
   宽度固定，所以负 margin 写死比 translateX 好——transform 留给进出动画 */
.ap-usage-pop {
  position: absolute;
  left: 50%;
  margin-left: -126px;
  bottom: calc(100% + 8px);
  z-index: 14;
  width: 252px;
  padding: 12px;
  border: 1px solid var(--c-line-strong);
  border-radius: 12px;
  background: var(--c-surface);
  box-shadow: 0 14px 34px var(--c-shadow);
  /* 从底部中点长出来，视觉上和用量条连着 */
  transform-origin: 50% 100%;
}

.ap-usage-pop-title {
  color: var(--c-muted);
  font-size: 12px;
}

/* 大号百分比 + 具体用量同一行，百分比当主数字 */
.ap-usage-pop-main {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-top: 3px;
}

.ap-usage-pop-pct {
  color: var(--c-text);
  font-size: 20px;
  font-weight: 500;
  line-height: 1.15;
  letter-spacing: -0.01em;
  font-variant-numeric: tabular-nums;
}

.ap-usage-pop-sub {
  color: var(--c-muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.ap-usage-seg {
  display: flex;
  gap: 2px;
  height: 7px;
  margin: 11px 0 10px;
  border-radius: 4px;
  overflow: hidden;
  background: color-mix(in srgb, var(--c-text) 10%, transparent);
}

.ap-usage-seg i,
.ap-usage-legend i {
  display: block;
}

.ap-usage-seg i {
  height: 100%;
  /* 占比很小时也留一丝可见宽度，不然整段直接消失 */
  min-width: 2px;
}

/* 三段各用一个色相：系统提示词紫、工具定义绿、对话消息琥珀。
   原来全是 accent 的三档深浅，挤在一起分不出来。
   项目里没有多色板（只有 accent 黄 + 灰阶），所以这里直接给三个中明度色——
   它们在 #14141a 和 #ffffff 两种底上都能读清，不用跟着主题换 */
.ap-usage-pop {
  --seg-system: #8b7cf6;
  --seg-tools: #10b981;
  --seg-messages: #f59e0b;
}

.ap-usage-seg .is-system,
.ap-usage-legend .is-system {
  background: var(--seg-system);
}

.ap-usage-seg .is-tools,
.ap-usage-legend .is-tools {
  background: var(--seg-tools);
}

.ap-usage-seg .is-messages,
.ap-usage-legend .is-messages {
  background: var(--seg-messages);
}

.ap-usage-legend {
  display: flex;
  flex-direction: column;
  gap: 7px;
  color: var(--c-muted);
  font-size: 12px;
}

.ap-usage-legend span {
  display: flex;
  align-items: center;
  gap: 7px;
}

.ap-usage-legend i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}

.ap-usage-legend b {
  margin-left: auto;
  color: var(--c-text);
  font-weight: 400;
  font-variant-numeric: tabular-nums;
}

.ap-send {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 999px;
  background: var(--c-accent);
  color: var(--c-on-accent);
  cursor: pointer;
  transition: background 0.15s, opacity 0.15s;
}

.ap-send:hover:not(:disabled) {
  filter: brightness(1.08);
}

.ap-send:disabled {
  background: var(--c-line-strong);
  color: var(--c-muted);
  cursor: default;
}

/* ------------------------------------------------------------ 技能 chip / 面板 */
/* 输入框上方的一块「附加贴片」：勾了技能才出现，一个都没勾时整行 v-if 掉。
   **绝对定位、不占文档流**——勾选技能时消息区高度一点不变，不会把对话面板顶上去。
   bottom: 100% 是相对 .ap-field（输入框）算的，所以它永远贴在输入框上沿。
   左右各收 12px 正好是输入框的圆角半径，底边压在顶部直线段上，两侧圆弧绕在外面，
   不会出现弧形缺口。只留上圆角、底部直角，是「从输入框上长出来的一层」。
   底色用文字色兑 6% 到底色上：暗色主题文字是白的、底色被提亮，亮色主题文字是黑的、
   底色被压暗，两套主题都朝「从面板背景里浮出来」的方向走，不用为它单开一个令牌。
   不画边框：有边框就又变成第二个输入框了 */
.ap-skill-bar {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 100%;
  display: flex;
  /* 强制一行、横着滚：条子高度一旦随技能数量变，它往上探进消息区的高度也跟着变。
     固定成变量里那个高度，附件行让位时才能算准 */
  flex-wrap: nowrap;
  align-items: center;
  gap: 6px 8px;
  height: var(--ap-skill-bar-h);
  padding: 5px 8px;
  overflow-x: auto;
  overflow-y: hidden;
  border-radius: 10px 10px 0 0;
  /* 比输入框更暗一档，看起来是压在输入框下面的一层 */
  background: var(--c-surface-2);
  scrollbar-width: none;
}

/* 滚动条不显示：这一条只有 33px 高，出现横条会把 chip 挤扁。
   内容超了会看到最后一条被切掉一半，本身就是「还能往右滚」的提示 */
.ap-skill-bar::-webkit-scrollbar {
  display: none;
}

/* 出现从下往上滑到位，消失再往下沉回去。
   沉下去那半程钻到 textarea 背后（textarea 不透明、z-index 更高），
   看上去就是「从输入框后面长出来、又缩回后面」，而不是浮在输入框上面淡出 */
.ap-skill-drop-enter-active,
.ap-skill-drop-leave-active {
  transition: transform 0.18s ease;
}

/* 不做淡入淡出：位移本身就够了，加透明度会让「从背后出来」变成半透明地浮出来 */
.ap-skill-drop-enter-from,
.ap-skill-drop-leave-to {
  transform: translateY(100%);
}

/* 灰底、无边框：这是「临时展开的知识」而不是对话身份，
   和右边实心的入口按钮拉开层次 */
.ap-skill-chip {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 5px;
  max-width: 42%;
  padding: 3px 7px;
  border: none;
  border-radius: 999px;
  background: var(--c-surface-3);
  color: var(--c-text);
  font-size: 11.5px;
}

.ap-skill-chip .ap-skill-ico {
  opacity: 0.75;
}

.ap-skill-ico {
  flex: none;
  color: color-mix(in srgb, var(--c-text) 55%, transparent);
}

.ap-skill-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ap-skill-x {
  display: grid;
  place-items: center;
  width: 15px;
  height: 15px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
}

.ap-skill-x:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

/* 敲 / 弹出的技能面板：浮在输入框正上方，和加号菜单同一套视觉。
   这里不滚：头部要一直停在顶上，只让下面的列表滚。
   挂在外壳（.ap-field）上而不是技能行上：技能行没勾技能时不存在，面板不能依赖它 */
.ap-skill-menu {
  position: absolute;
  left: 0;
  right: 0;
  bottom: calc(100% + 8px);
  z-index: 13;
  padding: 5px;
  border: 1px solid var(--c-line-strong);
  border-radius: 12px;
  background: var(--c-surface);
  box-shadow: 0 14px 34px var(--c-shadow);
}

/* 有技能行时，面板停在技能条上沿再留 8px：技能条贴死在输入框上、占 33px，
   面板要是只让 8px 就会把它下沿露出半截；直接贴到输入框又会把这段间距吃没，
   勾第一个技能时看着像 padding 突然消失了 */
.ap-skill-menu.is-flush {
  bottom: calc(100% + var(--ap-skill-bar-h) + 8px);
}

/* 技能列表：技能一多就自己滚，头部（选择技能 · 已安装 N 个）不动 */
.ap-skill-list {
  max-height: 244px;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.ap-skill-menu-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 6px 6px;
  color: var(--c-muted);
  font-size: 11px;
}

.ap-skill-menu-head em {
  font-style: normal;
}

.ap-skill-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 100%;
  padding: 6px 8px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--c-text);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.ap-skill-item.is-active {
  background: var(--c-hover);
}

/* 已经挂上的：左侧一道竖条，扫一眼就知道勾了哪几条 */
.ap-skill-item.is-picked {
  box-shadow: inset 2px 0 0 var(--c-accent);
}

.ap-skill-item-top {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
}

/* 编辑图标：钉在标题行最右边，不跟着文字跑 */
.ap-skill-edit {
  flex: none;
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  margin-left: auto;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
}

.ap-skill-edit:hover {
  background: var(--c-hover);
  color: var(--c-text);
}

.ap-skill-item-top i {
  color: var(--c-muted);
  font-style: normal;
  font-size: 10px;
}

/* 已展开：强调色，扫一眼就知道这一轮带了哪几份知识 */
.ap-skill-item-top i.is-on {
  color: var(--c-accent);
}

.ap-skill-item-desc {
  color: var(--c-muted);
  font-size: 11.5px;
  line-height: 1.45;
  /* 说明只露两行：长描述会把列表撑得很散，全文看 title 提示 */
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  overflow: hidden;
}

.ap-skill-menu-empty {
  padding: 10px 8px;
  color: var(--c-muted);
  font-size: 12px;
}
</style>
