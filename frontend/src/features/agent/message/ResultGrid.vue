<template>
  <!-- 生成产物铺在气泡外：气泡只有 86% 宽，图片挤在里面看不清 -->
  <div v-if="msg.generating" class="ap-gen is-running">
    <span class="ap-gen-dot" aria-hidden="true" />
    <div class="ap-gen-run">
      <span>{{ generatingTitle }}</span>
      <!-- 采样百分比来自 ComfyUI 的 /ws；只拿到队列位置时不画进度条 -->
      <div
        v-if="progressPct !== null"
        class="ap-gen-bar"
        role="progressbar"
        :aria-valuenow="progressPct"
        aria-valuemin="0"
        aria-valuemax="100"
      >
        <i :style="{ width: `${progressPct}%` }" />
      </div>
      <span class="ap-gen-note">{{ generatingNote }}</span>
    </div>
    <button
      class="ap-gen-stop"
      type="button"
      :disabled="msg.stopping"
      title="中断这个任务"
      @click="stopGenerating(msg)"
    >
      {{ msg.stopping ? "中断中…" : "中断" }}
    </button>
  </div>
  <div v-for="(res, ri) in msg.results || []" :key="`res-${ri}`" class="ap-gen">
    <div class="ap-gen-head">
      <span class="ap-gen-name">{{ res.label || res.workflow || "生成结果" }}</span>
      <!-- 文件名统一跟在标题后面：视频卡底部被播放条占住、多图时格子又放不下，
           两条路径都显示不出文件名。放在标题行后，图片 / 视频 / 音频 / 文本
           的位置完全一致，不用到卡片各处去找。
           多产物时格子是扇形堆叠，标题只写数量，具体名字在 title 里 -->
      <span
        v-if="fileLabelOf(res)"
        class="ap-gen-filetag"
        :title="fileNamesOf(res)"
      >{{ fileLabelOf(res) }}</span>
      <!-- 折叠开关：紧跟标题（反推 / 打标这类文本产物经常几千字，整块铺满对话）。
           状态存在 res.textOpen 里随消息落盘，刷新后保持用户上次的选择 -->
      <button
        v-if="hasCollapsibleText(res) && !isMultiText(res)"
        class="ap-gen-fold"
        type="button"
        :class="{ 'is-open': isTextOpen(res) }"
        :title="isTextOpen(res) ? '收起正文' : '展开正文'"
        :aria-expanded="isTextOpen(res) ? 'true' : 'false'"
        @click="toggleText(res)"
      >
        <svg viewBox="0 0 24 24" width="10" height="10" aria-hidden="true">
          <path
            d="M6 9l6 6 6-6"
            fill="none"
            stroke="currentColor"
            stroke-width="2.6"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
      </button>
      <!-- 标题行的全部动作放同一个容器：间距只由容器的 gap 决定，
           不会因为按钮分属不同层级被推成「分居两端」 -->
      <div class="ap-gen-acts">
        <!-- 参数明细：这次到底提交了什么提示词 / 种子 / 比例，点开看完整 JSON -->
        <button
          v-if="res.detail"
          class="ap-gen-act"
          type="button"
          :title="detailOpen[ri] ? '收起参数明细' : '查看这次实际提交的参数'"
          @click="toggleDetail(ri)"
        >
          {{ detailOpen[ri] ? "收起明细" : "明细" }}
        </button>
        <!-- 「加到画布」只留一个按钮，按产物类型分流：文本产物建成文本节点，
             图片 / 视频 / 音频作为素材挂到节点上。两个按钮都叫「加到画布」
             时用户分不清点哪个（2026-12-20 实测） -->
        <button
          v-if="canAddToCanvas(res)"
          class="ap-gen-act"
          type="button"
          :title="addToCanvasHint(res)"
          @click="addToCanvas(res)"
        >
          加到画布
        </button>
        <!-- 文本产物额外给「复制」：反推出的提示词通常要拿去别处用 -->
        <template v-if="res.texts && res.texts.length === 1">
          <button
            class="ap-gen-act"
            type="button"
            title="复制这段文字"
            @click="copyResultText(res.texts[0])"
          >
            复制
          </button>
        </template>
      </div>
    </div>
    <!-- 参数明细：默认收起。用户想核对「到底传了什么提示词 / 种子」时才展开，
         不占常驻版面；内容是后端记录的实际提交值，不是模型的自述 -->
    <div v-if="detailOpen[ri] && res.detail" class="ap-gen-detail">
      <div class="ap-gen-detail-head">
        <span>本次实际提交</span>
        <button
          class="ap-gen-detail-copy"
          type="button"
          :title="promptTextOf(res.detail) ? '复制这次实际提交的提示词' : '本次没有文本提示词'"
          :disabled="!promptTextOf(res.detail)"
          @click="copyPromptOf(res.detail)"
        >
          复制提示词
        </button>
      </div>
      <table v-if="detailRows(res.detail).length" class="ap-gen-detail-table">
        <tr v-for="row in detailRows(res.detail)" :key="`${row.node}-${row.key}`">
          <th :title="`${row.node} · ${row.key}`">{{ row.label }}</th>
          <td>
            <code>{{ row.text }}</code>
          </td>
        </tr>
      </table>
      <pre v-else class="ap-gen-detail-raw">{{ detailJson(res.detail) }}</pre>
      <div v-if="res.detail.ignored && res.detail.ignored.length" class="ap-gen-detail-note">
        未生效的参数：{{ res.detail.ignored.join("、") }}
      </div>
    </div>
    <div v-if="res.items.length" class="ap-gen-grid" :class="`is-${res.items.length > 1 ? 'multi' : 'single'}`">
      <!-- 产物可以直接拖到画布：落空白处新建节点，落节点上给它追加素材；
           点一下走节点那套全屏预览（滚轮缩放 / 放大后拖动 / 底部素材条） -->
      <div
        v-for="(item, ii) in res.items"
        :key="ii"
        class="ap-gen-item"
        :class="`is-${item.kind || 'image'}`"
        role="button"
        tabindex="0"
        draggable="true"
        :title="`${item.name}　点击全屏预览，拖到画布新建节点 / 拖到节点上追加素材`"
        @click="openPreview(res, ii)"
        @dblclick="onItemDblClick($event, res, ii)"
        @keydown.enter.prevent="openPreview(res, ii)"
        @mousedown="onItemMouseDown"
        @dragstart="onItemDragStart($event, res, ii)"
      >
        <!-- 文件名统一挪到标题行后面了（见 .ap-gen-filetag），格子里不再重复：
             单图时卡片宽度跟图走，格子里再写一遍名字反而把卡片撑宽 -->
        <template v-if="item.kind === 'image'">
          <img
            :src="item.thumbUrl || item.url"
            :alt="item.name"
            loading="lazy"
            draggable="false"
          />
        </template>
        <!-- 视频不自动播，也不挂原生 controls：
             原生 controls 会让浏览器在双击 / 右键时抢走全屏，而 dblclick 的
             preventDefault 拦不住这条内置媒体行为。所以改用底部控制条 +
             pointer-events:none 的视频层：点画面 / 双击都稳稳走应用自己的
             全屏预览，进度条拖拽也不会误触预览。 -->
        <!-- 视频和控制条必须包在同一个 template 里走同一条 v-if / v-else-if 链：
              div 单独平级插进来会把链截断，后面的 <span v-else> 文件名就会
              错挂到图片条目上（图片下面冒出文件名、卡片被长文件名撑宽，
              图反而填不满格子） -->
        <template v-else-if="item.kind === 'video'">
          <video
            :src="item.url"
            class="ap-gen-video"
            playsinline
            preload="metadata"
            draggable="false"
            @loadedmetadata="onVideoMeta(item, $event)"
            @timeupdate="onVideoTime(item, $event)"
            @play="onVideoPlayState(item, true)"
            @pause="onVideoPlayState(item, false)"
            @ended="onVideoPlayState(item, false)"
          />
          <!-- 控制条自己吃掉点击 / 双击 / 拖拽事件：拖进度条、点播放键都不会
               冒泡到格子（那会打开全屏预览或发起拖节点） -->
          <div
            class="ap-gen-vbar"
            @click.stop
            @dblclick.stop
            @mousedown.stop="onBarMouseDown"
            @dragstart.stop.prevent
          >
          <button
            class="ap-gen-vbtn"
            type="button"
            :title="vstate(item).playing ? '暂停' : '播放'"
            @click.stop="toggleVideoPlay($event)"
          >
            <svg v-if="!vstate(item).playing" viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
              <path d="M7 4.5v15l13-7.5z" fill="currentColor" />
            </svg>
            <svg v-else viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">
              <path d="M7 4.5v15M17 4.5v15" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" />
            </svg>
          </button>
          <span class="ap-gen-vtime">
            {{ fmtTime(vstate(item).current) }} / {{ fmtTime(vstate(item).duration) }}
          </span>
          <input
            class="ap-gen-vseek"
            type="range"
            min="0"
            :max="vstate(item).duration || 0"
            step="0.01"
            :value="vstate(item).current"
            :style="{ '--progress': videoProgress(item) }"
            :aria-label="`${item.name} 播放进度`"
            @input="seekVideo($event)"
          />
          </div>
        </template>
        <audio
          v-else-if="item.kind === 'audio'"
          :src="item.url"
          controls
          preload="metadata"
          draggable="false"
          @click.stop
        />
        <span v-else class="ap-gen-file">{{ item.name }}</span>
      </div>
    </div>
    <!-- 文本产物（反推 / 打标 / 润色这类工作流）。
         一段的时候动作在标题行里；多段（打标一次出好几条）每段各自带动作，
         标题行放不下，退化成贴在各自文本框上方 -->
    <template v-for="(text, ti) in res.texts" :key="`t${ti}`">
      <div v-if="res.texts.length > 1" class="ap-gen-textbar">
        <!-- 每段一个折叠开关：只收自己这一段（多段常见是中英文各一份，
             用户往往只想留中文） -->
        <button
          class="ap-gen-fold"
          type="button"
          :class="{ 'is-open': isTextOpen(res, ti) }"
          :title="isTextOpen(res, ti) ? '收起这一段' : '展开这一段'"
          :aria-expanded="isTextOpen(res, ti) ? 'true' : 'false'"
          @click="toggleText(res, ti)"
        >
          <svg viewBox="0 0 24 24" width="10" height="10" aria-hidden="true">
            <path
              d="M6 9l6 6 6-6"
              fill="none"
              stroke="currentColor"
              stroke-width="2.6"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </button>
        <span class="ap-gen-textno">文本 {{ ti + 1 }}</span>
        <button
          class="ap-gen-act"
          type="button"
          title="把这段文字建成画布上的文本节点"
          @click="pushTextToCanvas(text, res.label || res.workflow)"
        >
          加到画布
        </button>
        <button
          class="ap-gen-act"
          type="button"
          title="复制这段文字"
          @click="copyResultText(text)"
        >
          复制
        </button>
      </div>
      <pre
        :ref="(el) => setTextEl(res, ti, el)"
        class="ap-gen-text"
        :class="{ 'is-collapsed': !isTextOpen(res, ti) }"
      >{{ text }}</pre>
    </template>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watchEffect } from "vue";
import { toast } from "../../../shared/useToast.js";
import { FILE_ASSET_DRAG_TYPE } from "../../../shared/assetDrag.js";
import { setDragPreview } from "../../../shared/dragPreview.js";
import { copyText } from "../utils/agentText.js";
import { useAgentTools } from "../useAgentTools.js";
import { openPreview } from "../useAgentPreview.js";
import { flushMessages } from "../useAgent.js";

const props = defineProps({
  // 一条助手消息：只用到 generating / stopping / results 三个字段
  msg: { type: Object, required: true },
});

const { addResultToCanvas, addTextToCanvas, stopGenerating } = useAgentTools();

// 标题行里的文件名：图片 / 视频 / 音频 / 文本统一在这里显示。
// 视频卡底部被播放条占住、多产物格子又放不下文件名，两处都显示不出来；
// 放到标题后，四种类型的文件名位置一致。
// 中间省略保留头尾（infinite_canvas_c…b2a21.mp4），整串太长会把动作按钮挤走
function ellipsisFileName(name, max = 34) {
  const text = String(name || "");
  if (text.length <= max) return text;
  const dot = text.lastIndexOf(".");
  const ext = dot > 0 && text.length - dot <= 6 ? text.slice(dot) : "";
  const base = ext ? text.slice(0, dot) : text;
  const keep = max - ext.length - 1;
  if (keep <= 2) return text.slice(0, max - 1) + "…";
  const head = Math.ceil(keep * 0.6);
  const tail = Math.max(0, keep - head);
  return `${base.slice(0, head)}…${tail ? base.slice(base.length - tail) : ""}${ext}`;
}

/** 一个产物里的文件名列表。
 *
 * 看 items 而不是只认 items：items 只装能渲染成图片 / 视频 / 音频的东西，
 * 纯文本文产（反推的 .txt、打标结果）只出现在 refs 里。之前只读 items，
 * 文本卡片的标题后就是空的（2026-12-20 实测）。
 */
function namesOf(res) {
  if (!res) return [];
  const rows = (res.items && res.items.length ? res.items : res.refs) || [];
  return rows
    .map((item) => String(item.name || item.filename || ""))
    .filter(Boolean);
}

/** 标题后面的文件名标签；没有可显示的文件（纯文本产物）时返回空串 */
function fileLabelOf(res) {
  const names = namesOf(res);
  if (!names.length) return "";
  if (names.length === 1) return ellipsisFileName(names[0]);
  // 多产物：标题只给数量，别把标题行撑满
  return `${names.length} 个文件`;
}

/** 悬停看全部文件名（多产物时标题只写了数量） */
function fileNamesOf(res) {
  return namesOf(res).join("\n");
}

// 图片 / 视频产物的「加到画布」：和文本产物一样给一句反馈，
// 取不到素材时不能点了没反应
function pushResultToCanvas(res) {
  if (addResultToCanvas(res)) toast("已加到画布");
  else toast.error("加到画布失败");
}

// ---------------------------------------------------------------- 加到画布：按类型分流
// 卡片上只留一个「加到画布」，点下去由产物类型决定做什么：
//   · 文本产物（反推 / 打标出的提示词）→ 建成画布上的文本节点，内容直接可改可跑
//   · 图片 / 视频 / 音频               → 作为素材挂到新节点上
// 以前是两个独立按钮，都叫「加到画布」，用户分不清点哪个（2026-12-20 实测）。
// 判断「是不是文本产物」看 texts 而不是 refs 里的 kind：一串文本加了文件之后
// refs 里会同时出现 .txt 和正文，真正有价值的动作是拿正文去跑，不是挂那个文件。

/** 这个产物能不能加到画布（有正文，或者有非文本类的素材文件） */
function canAddToCanvas(res) {
  if (!res) return false;
  if (Array.isArray(res.texts) && res.texts.length === 1) return true;
  return mediaRefsOf(res).length > 0;
}

/** 悬停提示：说清这个按钮点下去会发生什么 */
function addToCanvasHint(res) {
  if (isTextProduct(res)) return "把这段文字建成画布上的文本节点";
  return "把这次生成的产物摆到画布上";
}

/** 文本产物：单段正文。多段的不知道该建哪一段，不给加（正文里自己复制） */
function isTextProduct(res) {
  return !!(res && Array.isArray(res.texts) && res.texts.length === 1);
}

/** 能当素材挂的引用：图片 / 视频 / 音频。文本文件不算——那是文件的镜像，
 *  真正要落到画布上的是正文（见 isTextProduct） */
function mediaRefsOf(res) {
  const refs = Array.isArray(res?.refs) ? res.refs : [];
  return refs.filter((ref) => ref && ref.filename && (ref.kind || "image") !== "text");
}

/** 单纯是文本产物（没有可挂的媒体）时，走文本节点那条路 */
function addToCanvas(res) {
  if (isTextProduct(res) && !mediaRefsOf(res).length) {
    pushTextToCanvas(res.texts[0], res.label || res.workflow);
    return;
  }
  // 既有媒体又有正文（少见）：媒体挂节点，正文留给「复制」
  if (mediaRefsOf(res).length) {
    pushResultToCanvas(res);
    return;
  }
  pushTextToCanvas(res.texts[0], res.label || res.workflow);
}

// 文本产物的两个小动作：复制到剪贴板 / 建成画布上的文本节点
async function copyResultText(text) {
  const ok = await copyText(String(text || ""));
  if (ok) toast("已复制");
  else toast.error("复制失败，请手动选中");
}

function pushTextToCanvas(text, label) {
  if (addTextToCanvas(text, label)) toast("已加到画布");
  else toast.error("加到画布失败");
}

// 生成状态由后端 SSE 的 progress 帧更新：{status, pct, value, max, position}
const progressPct = computed(() => {
  const gen = props.msg.generating;
  return gen && typeof gen.pct === "number" ? gen.pct : null;
});

const generatingTitle = computed(() => {
  const gen = props.msg.generating || {};
  const workflow = gen.args && gen.args.workflow ? `「${gen.args.workflow}」` : "";
  if (gen.status === "failed") return `工作流执行失败${workflow}`;
  if (gen.status === "finished") return "生成完成，正在整理产物…";
  // 先判采样：进度帧是合并进 generating 的，排队时留下的 position 可能还在
  if (gen.status === "sampling" && typeof gen.pct === "number") {
    return `正在跑工作流${workflow} ${gen.pct}%`;
  }
  if (gen.status === "queued") {
    return `排队中${gen.position ? `（第 ${gen.position} 位）` : ""}${workflow ? ` ${workflow}` : ""}`;
  }
  return `正在跑工作流${workflow}…`;
});

const generatingNote = computed(() => {
  const gen = props.msg.generating || {};
  if (gen.status === "queued") return "排在别的任务后面，轮到后会自动开始";
  if (gen.status === "finished") return "产物马上铺到对话里";
  if (gen.status === "sampling" && gen.max) {
    const value = gen.value ?? "?";
    return `采样 ${value}/${gen.max}`;
  }
  if (gen.status === "failed") return "看对话里的失败原因，或稍后重试";
  return "出图几十秒、视频几分钟，先别关面板";
});

// 控制条和「拖格子去画布 / 对话框」是两套手势，不能互相抢：
// 按在控制条上就是要拖进度条。但 HTML5 拖拽的源是 draggable 的格子本身，
// dragstart 也发在格子上，拦截器放在条子上收不到；于是按下时记一个
// 「这次按在条上」的标记，格子的 dragstart 见到标记就取消拖拽——
// 取消之后 mousemove 回到进度条上，拖动就变成正常的 seek。
let barPress = false;

function onBarMouseDown() {
  barPress = true;
}

function onItemMouseDown() {
  // 条子上的 mousedown 被 .stop 拦在下面，传不到这里；
  // 能传到这里的都是条子以外的按压，顺手清掉标记，
  // 免得上一次按条子的残留误杀下一次真拖拽
  barPress = false;
}

function releaseBarPress() {
  barPress = false;
}

// 拖产物到画布 / 对话框：载荷和资产库拖图完全一致（[{filename, subfolder, type}]），
// 所以落空白处新建节点、落节点上追加素材、落进输入框加附件都由各自那段代码接管
function onItemDragStart(event, res, index) {
  if (barPress) {
    barPress = false;
    // 这次拖动是从控制条上起的手：取消 HTML5 拖拽，把鼠标事件还给进度条
    event.preventDefault();
    return;
  }
  const ref = refOfItem(res, index);
  if (!ref || !event.dataTransfer) return;
  event.dataTransfer.effectAllowed = "copy";
  event.dataTransfer.setData("text/plain", ref.filename);
  event.dataTransfer.setData(
    FILE_ASSET_DRAG_TYPE,
    JSON.stringify([
      {
        filename: ref.filename,
        subfolder: ref.subfolder || "",
        type: ref.type || "output",
      },
    ])
  );
  // 和其他素材入口共用同一套堆叠影像；图片 / 视频用缩略图，音频等仍克隆格子显示名称
  const item = res.items?.[index];
  const layer =
    item && (item.kind === "image" || item.kind === "video")
      ? item.thumbUrl || event.currentTarget
      : event.currentTarget;
  setDragPreview(event, [layer]);
}

/** 产物对应的文件引用。正常从 refs 拿；个别老消息 / 推送路径只有 url 的话，
 *  从 /view 地址把 filename / subfolder / type 解回来，拖放照样能用 */
function refOfItem(res, index) {
  const ref = res?.refs?.[index];
  if (ref && ref.filename) return ref;
  const item = res?.items?.[index];
  const query = new URLSearchParams(String(item?.url || "").split("?")[1] || "");
  const filename = query.get("filename");
  if (!filename) return null;
  return {
    filename,
    subfolder: query.get("subfolder") || "",
    type: query.get("type") || "output",
    name: item?.name || filename,
    kind: item?.kind || "",
  };
}

// 双击产物时走应用自己的全屏预览，而不是让浏览器接管。
function onItemDblClick(event, res, index) {
  event.preventDefault();
  event.stopPropagation();
  openPreview(res, index);
}

// ---------------------------------------------------------------- 视频控制条
// 每个视频格子一份播放状态（按 url 记），控制条靠它显示进度 / 时间。
// 操作落到具体的 <video> 上时从事件目标反查所在格子——currentSrc 是解析后
// 的绝对地址，和 item.url 的相对路径对不上，不能拿 src 匹配。
const videoStates = reactive({});

function vstate(item) {
  const key = item.url || item.name;
  if (!videoStates[key]) videoStates[key] = { current: 0, duration: 0, playing: false };
  return videoStates[key];
}

function videoElFrom(event) {
  return event.currentTarget?.closest?.('.ap-gen-item')?.querySelector('video') || null;
}

function toggleVideoPlay(event) {
  const el = videoElFrom(event);
  if (!el) return;
  if (el.paused) {
    try {
      el.play();
    } catch {
      // 浏览器策略拦截时保持暂停即可
    }
  } else {
    el.pause();
  }
}

function seekVideo(event) {
  const el = videoElFrom(event);
  if (!el) return;
  el.currentTime = Number(event.target.value) || 0;
}

function onVideoMeta(item, event) {
  const s = vstate(item);
  s.duration = event.target.duration || 0;
  s.current = event.target.currentTime || 0;
}

function onVideoTime(item, event) {
  vstate(item).current = event.target.currentTime || 0;
}

function onVideoPlayState(item, playing) {
  vstate(item).playing = playing;
}

function videoProgress(item) {
  const s = vstate(item);
  if (!s.duration) return "0%";
  return `${Math.min(100, (s.current / s.duration) * 100)}%`;
}

function fmtTime(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "0:00";
  const min = Math.floor(seconds / 60);
  const sec = Math.floor(seconds % 60);
  return `${min}:${String(sec).padStart(2, "0")}`;
}

// ---------------------------------------------------------------- 正文折叠
// 折叠状态记在产物自己身上（res.textOpen），而不是组件里的临时状态：
// 消息落盘时它会跟着 results 一起存，刷新 / 换设备打开还是收起的样子。
//
// 两段式结构：
//   单段文本  textOpen 是布尔值        —— 整块一个开关
//   多段文本  textOpen 是布尔值数组    —— 每段各自一个开关（打标一次出好几条，
//             常是中英文各一段，用户只想留中文、把英文收起来）
// 没记录过的老产物按「长文默认收起」现场算，见 isTextOpen。
//
// 判据用**渲染高度**而不是字数：中文一行才二十来字，500 字的提示词已经是
// 两屏多；而 900 个字的中英混排可能只有 6 行。按字数设阈值，中文长文会漏收、
// 英文长文会误收（实测同样 900 字符，中文 476px、英文 361px）。
const FOLD_OVER_PX = 200; // 超过这个高度就默认收起（一屏大约能看这么多）

function textAt(res, index) {
  const texts = res && Array.isArray(res.texts) ? res.texts : [];
  return String(texts[index] ?? "");
}

/** 这个产物分段没有：多段时标题行那个开关收起全部，每段的开关各管自己 */
function isMultiText(res) {
  return Array.isArray(res?.texts) && res.texts.length > 1;
}

/** 有没有正文可折 */
function hasCollapsibleText(res) {
  return !!(res && Array.isArray(res.texts) && res.texts.length);
}


// 每个产物的每一段量一个「自然高度」。
//
// 为什么不用 watch + reactive 存：高度属于 DOM 事实，不是业务状态——
// 窗口宽度一变，同一段文字的高度就变了，存个 reactive 值会立刻过期。
// 这里用 WeakMap（键是产物对象，WeakMap 不参与响应式）当缓存，
// 靠下面 watchEffect 在「宽度 / 内容 / 段数」变化时重算，算完顺手把值留在缓存里，
// 模板里的 isTextOpen 直接读它——不依赖任何 mounted 时机。
const natural = new WeakMap();
// 产物对象本身当键（外层 WeakMap），段号在里层 Map：
// 不能用 label + workflow 拼字符串——同一条消息里跑两次「反推」时两个产物
// 的这两个字段完全一样，key 会撞到一起，量到的是另一个块的高度
const textEls = new WeakMap(); // res -> Map(段号 -> <pre>)

function setTextEl(res, index, el) {
  if (!res) return;
  let slots = textEls.get(res);
  if (!el) {
    if (slots) slots.delete(index);
    return;
  }
  if (!slots) {
    slots = new Map();
    textEls.set(res, slots);
  }
  slots.set(index, el);
}

/** 实测高度；拿不到元素或量不出时返回 null，调用方回落到字符数估算 */
function measureText(res, index) {
  const target = textEls.get(res)?.get(index);
  if (!target) return null;
  const wasCollapsed = target.classList.contains("is-collapsed");
  try {
    // 收起态把 max-height 限死了，scrollHeight 量的是裁剪后的内容：
    // 先摘类，再读 offsetHeight 强制一次同步重排，拿到的是自然高度
    if (wasCollapsed) target.classList.remove("is-collapsed");
    // 读 scrollHeight 前先触发重排，否则可能读到摘类前的布局值
    void target.offsetHeight;
    const height = target.scrollHeight;
    return height > 0 ? height : null;
  } finally {
    if (wasCollapsed) target.classList.add("is-collapsed");
  }
}

function naturalHeight(res, index) {
  return natural.get(res)?.[index]?.height ?? null;
}

/** 第 index 段是否展开。
 *  用户点过 → 听用户的；没点过 → 内容超出一屏（FOLD_OVER_PX）就收起。
 *  高度优先实测（中英文混排也准），量不到时按字符数粗估 */
function isTextOpen(res, index = 0) {
  const stored = res?.textOpen;
  const explicit = isMultiText(res)
    ? Array.isArray(stored)
      ? stored[index]
      : undefined
    : stored;
  if (typeof explicit === "boolean") return explicit;

  const measured = naturalHeight(res, index);
  if (measured !== null) return measured <= FOLD_OVER_PX;
  return textAt(res, index).length <= ESTIMATE_PER_PX * FOLD_OVER_PX;
}

// 量不到元素时的兜底：一行约 22 个汉字，200px 大约 9 行，即 200 字上下
const ESTIMATE_PER_PX = 1.1;

// 重新测量：宽度变了（换行数变）、正文变了（流式 / 切会话）、段数变了，
// 都需要按新的实际高度重判。rAF 里做，等 DOM 布局稳定再读数
let measureFrame = 0;

function measureAll() {
  measureFrame = 0;
  for (const res of props.msg.results || []) {
    const texts = Array.isArray(res.texts) ? res.texts : [];
    const entries = texts.map((text, index) => ({ height: measureText(res, index), text }));
    natural.set(res, entries);
  }
}

function scheduleMeasure() {
  if (measureFrame) return;
  measureFrame = requestAnimationFrame(measureAll);
}

// 视口宽度：布局换行取决于它，宽度一变高度就变
const windowWidth = ref(0);
function onResize() {
  windowWidth.value = window.innerWidth;
  scheduleMeasure();
}

onMounted(() => {
  windowWidth.value = window.innerWidth;
  window.addEventListener("resize", onResize);
  // 按在控制条上但没拖成（比如点了一下播放键就松手）也要清标记
  window.addEventListener("mouseup", releaseBarPress);
  scheduleMeasure();
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", onResize);
  window.removeEventListener("mouseup", releaseBarPress);
  if (measureFrame) cancelAnimationFrame(measureFrame);
});

// 内容 / 段数 / 宽度变化后重量一次
watchEffect(() => {
  // 读一遍依赖：结果列表、每段正文、窗口宽度
  for (const res of props.msg.results || []) {
    if (Array.isArray(res.texts)) res.texts.join("");
  }
  // windowWidth 参与依赖：换行数变了，高度就得重量
  windowWidth.value;
  nextTick(scheduleMeasure);
});

/** 点某一格的开关：单段改布尔，多段只改自己那一项 */
function toggleText(res, index = 0) {
  const next = !isTextOpen(res, index);
  if (!isMultiText(res)) {
    res.textOpen = next;
  } else {
    // 多段：把没存过的那几项先按默认值铺出来，否则数组会缺位
    const current = res.texts.map((_, i) => isTextOpen(res, i));
    current[index] = next;
    res.textOpen = current;
  }
  // 立刻落盘：消息只在发消息 / 切会话时保存，不主动存的话点完就刷新会丢
  flushMessages();
}

// ---------------------------------------------------------------- 参数明细
// 每条产物一个展开状态，默认收起：明细是排查用的，不该常驻把对话顶长
const detailOpen = reactive({});

function toggleDetail(index) {
  detailOpen[index] = !detailOpen[index];
}

/** 明细的逐行展开：表格里完整显示值，长提示词自动折行 */
function detailRows(detail) {
  const params = detail && Array.isArray(detail.params) ? detail.params : [];
  return params
    .filter((row) => row && (row.label || row.key))
    .map((row) => {
      const raw = row.value;
      const text =
        raw && typeof raw === "object"
          ? JSON.stringify(raw)
          : String(raw ?? "");
      return {
        node: row.node || "",
        key: row.key || "",
        label: row.label || row.key || "",
        text,
      };
    });
}

function detailJson(detail) {
  try {
    return JSON.stringify(detail, null, 2);
  } catch {
    return String(detail);
  }
}

/** 这次提交的提示词正文：取文本类字段里最长的那条。
 *  工作流的文本字段不止一个（正向 / 反向 / 文件名），提示词一定是其中最长的
 *  ——模型写的往往是一大段描述，反向词和标签都很短。 */
function promptTextOf(detail) {
  const params = detail && Array.isArray(detail.params) ? detail.params : [];
  let best = "";
  for (const row of params) {
    if (row.type !== "text" && row.type !== "textarea") continue;
    const text = typeof row.value === "string" ? row.value : "";
    if (text.length > best.length) best = text;
  }
  // 没有任何文本字段时就退回最长的那条字符串值（有些工作流把提示词放在别的类型里）
  if (!best) {
    for (const row of params) {
      const text = typeof row.value === "string" ? row.value : "";
      if (!text.includes("infinite_canvas_") && text.length > best.length) best = text;
    }
  }
  return best.trim();
}

async function copyPromptOf(detail) {
  const text = promptTextOf(detail);
  if (!text) {
    toast.error("这次没有文本提示词");
    return;
  }
  const ok = await copyText(text);
  if (ok) toast("提示词已复制");
  else toast.error("复制失败，请手动选中");
}
</script>

<style scoped>
.ap-gen {
  width: 100%;
  margin-top: 10px;
  padding: 8px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-inset);
}

/* 跑工作流时的占位：一个呼吸的圆点 + 一句「别关面板」 */
.ap-gen.is-running {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  font-size: 12px;
  color: var(--c-muted);
}

.ap-gen-run {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  /* 占满剩余宽度，中断按钮才会被推到最右边 */
  flex: 1;
}

/* 运行中的任务卡：右侧「中断」，只停这个工作流，对话继续。
   卡片里是「标题 / 进度条 / 采样」三行，按钮单独居中，不跟着第一行贴顶 */
.ap-gen-stop {
  flex: none;
  align-self: center;
  margin-left: auto;
  padding: 3px 9px;
  border: 1px solid var(--c-line-strong);
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  font-size: 11px;
  line-height: 1.5;
  cursor: pointer;
  transition: color 0.12s, border-color 0.12s;
}

.ap-gen-stop:hover:not(:disabled) {
  color: var(--c-danger);
  border-color: color-mix(in srgb, var(--c-danger) 55%, transparent);
}

.ap-gen-stop:disabled {
  opacity: 0.6;
  cursor: default;
}

.ap-gen-dot {
  flex: none;
  width: 7px;
  height: 7px;
  /* 和第一行文字的视觉中线对齐 */
  margin-top: 5px;
  border-radius: 50%;
  background: var(--c-accent);
  animation: ap-gen-pulse 1.2s ease-in-out infinite;
}

@keyframes ap-gen-pulse {
  0%,
  100% {
    opacity: 0.3;
    transform: scale(0.8);
  }
  50% {
    opacity: 1;
    transform: scale(1);
  }
}

.ap-gen-note {
  font-size: 11px;
  opacity: 0.7;
}

/* 采样进度条：宽度按 ComfyUI /ws 的 value/max 算 */
.ap-gen-bar {
  height: 3px;
  margin: 3px 0 2px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--c-accent) 18%, var(--c-line));
  overflow: hidden;
}

.ap-gen-bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--c-accent);
  transition: width 0.25s ease;
}

.ap-gen-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.ap-gen-name {
  /* flex: 1 让标题吃掉剩余宽度、自己负责省略号；文件名标签跟在它后面，
     动作按钮靠右。没有 flex 时三个都是 auto，长标题会把整行撑爆 */
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11.5px;
  color: var(--c-muted);
}

/* 标题后面的文件名：图片 / 视频 / 音频 / 文本都在同一个位置。
   flex: 0 1 auto + min-width: 0 让它在标题很长时先被压缩，
   但不能把右边的「明细 / 加到画布」挤走 */
.ap-gen-filetag {
  flex: 0 1 auto;
  min-width: 0;
  max-width: 46%;
  padding: 1px 6px;
  border-radius: 5px;
  background: color-mix(in srgb, var(--c-text) 7%, transparent);
  color: var(--c-muted-2);
  font-size: 10.5px;
  line-height: 1.6;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 按钮本身不定位：贴右由 .ap-gen-acts 容器统一负责。
   以前每个按钮都写 margin-left: auto，再用 `+ .ap-gen-act` 抵消；
   而「明细」和「加到画布」分属不同层级（标题行 / 文本动作组），
   抵消规则够不着，auto 就把组内间距撑成了「分居两端」 */
.ap-gen-act {
  flex: none;
  padding: 2px 8px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: transparent;
  color: var(--c-text);
  font-size: 11px;
  cursor: pointer;
}

/* 正文折叠开关：紧跟标题的小箭头，和过程流里的 caret 保持同一套视觉 */
.ap-gen-fold {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--c-muted);
  cursor: pointer;
  transition: transform 0.16s ease, color 0.16s ease;
}

/* 展开时箭头朝上，收起时朝下：和内容的方向一致，不用记「开 = 向下还是向上」 */
.ap-gen-fold.is-open {
  transform: rotate(180deg);
}

.ap-gen-fold:hover {
  color: var(--c-text);
}

/* 标题行的动作区：整体贴右（margin-left: auto 加在容器上，不散在每个按钮上），
   内部间距和标题行的 gap 一致。标题再长也只会把动作区推满宽度，按钮仍贴着右边缘 */
.ap-gen-acts {
  display: flex;
  flex: none;
  gap: 8px;
  margin-left: auto;
}

/* 只有一两个按钮时标题容易把动作挤到换行：动作区不收缩，标题自己缩（上面已省略号） */
.ap-gen-acts > * {
  flex: none;
}

.ap-gen-act:hover {
  border-color: var(--c-accent);
  color: var(--c-accent);
}

/* 参数明细：贴左对齐的紧凑表格，长提示词折行显示 */
.ap-gen-detail {
  margin-bottom: 6px;
  padding: 8px 10px;
  border: 1px solid var(--c-line);
  border-radius: 10px;
  background: var(--c-surface-2);
  font-size: 11px;
  color: var(--c-muted);
}

.ap-gen-detail-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  color: var(--c-text);
}

.ap-gen-detail-copy {
  margin-left: auto;
  padding: 1px 8px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: transparent;
  color: var(--c-muted);
  font-size: 10.5px;
  cursor: pointer;
}

.ap-gen-detail-copy:hover:not(:disabled) {
  border-color: var(--c-accent);
  color: var(--c-accent);
}

/* 没有文本提示词时（纯图生图 / 视频工作流）按钮置灰，点了也没东西可复制 */
.ap-gen-detail-copy:disabled {
  opacity: 0.45;
  cursor: default;
}

.ap-gen-detail-table {
  width: 100%;
  border-collapse: collapse;
}

.ap-gen-detail-table th {
  width: 1%;
  padding: 2px 8px 2px 0;
  /* 右对齐：参数名贴着各自的值，长短不一（value / image_paths / 随机种子）
     也不会像左对齐那样在中间留出一片参差的空白 */
  text-align: right;
  font-weight: 500;
  color: var(--c-muted);
  white-space: nowrap;
  vertical-align: top;
}

.ap-gen-detail-table td {
  padding: 2px 0;
  vertical-align: top;
  word-break: break-word;
}

/* 值这一格限高：明细是拿来核对参数的，不是拿来通读的。
   提示词动辄几千字，一张卡就能把整屏对话顶走——限高后内部可滚，
   短值（种子 / 步数 / 比例）本来就装得下，不受影响。
   必须用 block：表格单元格上的 max-height / overflow 不生效。
   滚动条不显示（和全局一致），所以高度取 148 而不是整行数：
   一行约 16px，148 会裁在第 10 行中间，露出半行才看得出下面还有 */
.ap-gen-detail-table code {
  display: block;
  max-height: 148px;
  overflow-y: auto;
  /* 滚到边界别带动整个对话区跟着滚 */
  overscroll-behavior: contain;
  /* 每个值单独一个色块：长提示词和短值都能一眼看出边界，
     不至于和左边的参数名糊成一片。上下 2px 保持紧凑，左右留 6px 别让文字贴边 */
  padding: 2px 6px;
  border-radius: 5px;
  background: color-mix(in srgb, var(--c-text) 6%, transparent);
  color: var(--c-text);
  font-size: 10.5px;
  font-family: var(--font-mono, ui-monospace, monospace);
}

/* 表格渲染不出来时的兜底（整份 JSON）：和上面那一格用同一个高度，
   两块内容在对话里的观感才一致 */
.ap-gen-detail-raw {
  margin: 0;
  max-height: 140px;
  overflow: auto;
  overscroll-behavior: contain;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 10.5px;
  font-family: var(--font-mono, ui-monospace, monospace);
}

.ap-gen-detail-note {
  margin-top: 6px;
  color: var(--accent-yellow);
}

.ap-gen-grid {
  display: grid;
  gap: 6px;
}

/* 多图：统一 4:3 裁切。不同比例混在一起时，不裁就没法对齐格子，
   竖图旁边会空出一大块；单张仍然按原始比例显示，不牺牲构图 */
.ap-gen-grid.is-multi {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.ap-gen-grid.is-multi .ap-gen-item.is-image,
.ap-gen-grid.is-multi .ap-gen-item.is-video {
  aspect-ratio: 4 / 3;
}

.ap-gen-grid.is-multi .ap-gen-item.is-image img,
.ap-gen-grid.is-multi .ap-gen-item.is-video video {
  height: 100%;
  /* 多图模式下取消单图的 360px 封顶：格子已经是固定比例了 */
  max-height: none;
  object-fit: cover;
}

/* 音频 / 其它文件在 4:3 的格子里会被拉长，让它们按自身高度贴顶 */
.ap-gen-grid.is-multi .ap-gen-item.is-audio {
  align-self: start;
}

.ap-gen-grid.is-single {
  grid-template-columns: minmax(0, 1fr);
}

/* 单图：按原始比例显示，框跟着图收缩并居中。
   不留 max-height + contain 那种左右灰边 —— 一张 9:16 的竖图应该就是窄窄一条，
   而不是塞进一个 4:3 的框里两边填空 */
.ap-gen-grid.is-single .ap-gen-item.is-image {
  width: fit-content;
  max-width: 100%;
  margin: 0 auto;
}

.ap-gen-grid.is-single .ap-gen-item.is-image img {
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: 360px;
}

/* 单图的文件名：width:0 让它在 fit-content 宽度计算里贡献为 0，
   min-width:100% 再拉回到卡片（=图片）宽度内换行——长文件名不会把卡片撑宽；
   border-box 保证左右 padding 算在 100% 里，不溢出卡片 */
.ap-gen-grid.is-single .ap-gen-item.is-image .ap-gen-file {
  box-sizing: border-box;
  width: 0;
  min-width: 100%;
}

/* 单条视频同单图：按原始比例显示、居中。9:16 竖屏视频就是窄窄一条，
   不塞进宽框里两边留灰边——底部控制条是 absolute 贴格子底边的，
   格子收到跟画面同宽后，进度条也就和画面对齐了 */
.ap-gen-grid.is-single .ap-gen-item.is-video {
  width: fit-content;
  max-width: 100%;
  margin: 0 auto;
}

.ap-gen-grid.is-single .ap-gen-item.is-video video {
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: 360px;
}

.ap-gen-item {
  display: block;
  border-radius: 8px;
  overflow: hidden;
  background: color-mix(in srgb, var(--c-text) 6%, transparent);
  /* 点一下全屏预览，拖出去也能放到画布上 */
  cursor: zoom-in;
}

.ap-gen-item:active {
  cursor: grabbing;
}

/* 视频层：pointer-events:none，让点击/双击穿透到父格子（走应用预览），
   彻底杜绝浏览器原生 controls 抢全屏。播放和进度由底部控制条接管。 */
.ap-gen-item .ap-gen-video {
  display: block;
  width: 100%;
  height: auto;
  max-height: 360px;
  object-fit: contain;
  pointer-events: none;
}

.ap-gen-item.is-video {
  position: relative;
}

/* 底部控制条：播放 / 进度 / 时间。样式对齐画布上的视频节点（VideoPlayer），
   渐变压在画面下缘；格子是 position:relative，条子贴格子底边 */
.ap-gen-vbar {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 9px 7px;
  background: linear-gradient(transparent, rgba(0, 0, 0, 0.72) 40%);
  cursor: default;
}

.ap-gen-vbtn {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  padding: 0;
  border: 0;
  background: transparent;
  color: #f2f2f2;
  cursor: pointer;
}

.ap-gen-vbtn:hover {
  color: var(--accent-yellow);
}

.ap-gen-vtime {
  flex: 0 0 auto;
  font-size: 10px;
  line-height: 1;
  color: #e6e6e6;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.ap-gen-vseek {
  flex: 1 1 auto;
  min-width: 0;
  height: 3px;
  margin: 0;
  border-radius: 2px;
  outline: none;
  cursor: pointer;
  appearance: none;
  background: linear-gradient(
    to right,
    var(--accent-yellow) 0,
    var(--accent-yellow) var(--progress, 0%),
    rgba(255, 255, 255, 0.32) var(--progress, 0%),
    rgba(255, 255, 255, 0.32) 100%
  );
}

.ap-gen-vseek::-webkit-slider-thumb {
  appearance: none;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--accent-yellow);
  border: 0;
}

.ap-gen-vseek::-moz-range-thumb {
  width: 9px;
  height: 9px;
  border: 0;
  border-radius: 50%;
  background: var(--accent-yellow);
}

.ap-gen-item img,
.ap-gen-item video {
  display: block;
  width: 100%;
  height: auto;
  /* 竖图 / 长视频封顶，避免一条产物把整段对话顶到屏幕外 */
  max-height: 360px;
  object-fit: contain;
}

.ap-gen-item audio {
  display: block;
  width: 100%;
}

.ap-gen-file {
  display: block;
  padding: 10px;
  font-size: 12px;
  word-break: break-all;
}

/* 标题行下面直接跟文本框：别再叠一份上间距 */
.ap-gen-head + .ap-gen-text {
  margin-top: 0;
}

/* 多段文本时每段上方的小工具条：左侧标序号，右侧是动作 */
.ap-gen-textbar {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}

.ap-gen-textbar .ap-gen-act {
  margin-left: 0;
}

.ap-gen-textno {
  margin-right: auto;
  font-size: 11px;
  color: var(--c-muted);
}

/* 紧跟着工具条的文本框：别再多叠一份上间距，否则按钮和文字离太远 */
.ap-gen-textbar + .ap-gen-text {
  margin-top: 4px;
}

/* 文本类产物（SaveText 之类）：等宽排版，长行折行不横向滚动。
   **这里不设 max-height**：高度完全交给折叠开关（收起 132px / 展开自然高度）。
   之前为了「别把对话顶穿」加过 max-height: 460px，结果和折叠逻辑打架——
   内容已经被容器截断，再判断「长不长」就没有意义了，而且展开态的滚动条
   让收起按钮看起来没效果。要变短就点箭头，要全看就点箭头，不再有第二种截断 */
.ap-gen-text {
  margin: 6px 0 0;
  padding: 8px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--c-text) 6%, transparent);
  font-family: inherit;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

/* 收起状态：只露前面几行，点箭头展开。
   必须排在 .ap-gen-text 之后：这里用了 margin 简写，会把 margin-top 一起重置，
   所以要把 `.ap-gen-textbar + .ap-gen-text` 的 4px 直接写全，别指望继承。
   max-height 而不是 display:none——留个「还有内容」的视觉暗示；
   底部渐隐用 mask，不额外铺背景色，亮暗主题都能用 */
.ap-gen-text.is-collapsed {
  max-height: 132px;
  margin: 4px 0 0;
  overflow: hidden;
  -webkit-mask-image: linear-gradient(to bottom, #000 72%, transparent 100%);
  mask-image: linear-gradient(to bottom, #000 72%, transparent 100%);
}

/* 流式回复尚未吐出内容时的三点动画 */
</style>
