<template>
  <!-- 节点上方扇形操作：两边小、中间大 -->
  <div v-if="fanMounted || panelOpen" class="node-actions" :class="{ 'is-open': fanOpen }">
    <button
      v-for="(action, i) in actions"
      :key="action.key"
      class="fan-btn"
      :class="{ 'is-enabled': !isDisabled(action) }"
      :style="fanStyle(i)"
      type="button"
      :title="action.label"
      :disabled="isDisabled(action)"
      @pointerdown.stop
      @mousedown.stop
      @click.stop="trigger(action)"
    >
      <svg
        viewBox="0 0 24 24"
        :width="Math.round(fanSizes[i] * 0.48)"
        :height="Math.round(fanSizes[i] * 0.48)"
        aria-hidden="true"
      >
        <path
          v-for="(d, k) in action.paths"
          :key="k"
          :d="d"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </button>
  </div>

  <!-- 操作面板：预览 / 裁切 / 扩图 / 宫格编辑 -->
  <Teleport to="body">
    <div v-if="panelOpen" class="asset-mask" @mousedown.self="closePanel">
      <div ref="assetPanelEl" class="asset-panel" @mousedown.stop @click.stop @wheel.stop>
        <!-- 关闭按钮放在弹层外框右上角 -->
        <button class="asset-close" type="button" title="关闭" @click="closePanel">
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
            <path
              d="M6 6l12 12M18 6L6 18"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
            />
          </svg>
        </button>

        <div class="asset-body">
          <aside ref="assetSideEl" class="asset-side">
            <div class="side-tools">
              <button
                v-for="action in actions"
                :key="action.key"
                class="tool-btn"
                :class="{ 'is-active': mode === modeOf(action) }"
                type="button"
                :title="action.label"
                :disabled="isDisabled(action)"
                @click="trigger(action)"
              >
                <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
                  <path
                    v-for="(d, k) in action.paths"
                    :key="k"
                    :d="d"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.8"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  />
                </svg>
                <span>{{ action.label }}</span>
              </button>
            </div>

            <!-- 参数控件由当前编辑器 Teleport 进来 -->
            <div ref="controlsEl" class="side-controls">
              <!-- 宫格：分割 / 拼接 -->
              <div v-if="mode === 'grid'" class="side-switch">
                <button
                  type="button"
                  :class="{ 'is-active': gridMode === 'split' }"
                  @click="setGridMode('split')"
                >
                  分割
                </button>
                <button
                  type="button"
                  :class="{ 'is-active': gridMode === 'merge' }"
                  @click="setGridMode('merge')"
                >
                  拼接
                </button>
              </div>

              

              <!-- 绘制 / 全景 / 调色：一组，间距和下面的镜像组一致 -->
              <div v-if="mode === 'preview' && isImage" class="side-edit-group">
              <!-- 绘制：在预览图上直接涂抹 -->
              <button
                v-if="!panorama"
                class="side-action side-edit"
                :class="{ 'is-active': editing }"
                type="button"
                @click="toggleEdit"
              >
                <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                  <path
                    d="M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.8"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  />
                </svg>
                <span>{{ editing ? "退出绘制" : "绘制" }}</span>
              </button>

              <!-- 全景：等距柱状图（360 全图）的交互查看，拖动转视角 / 滚轮缩放 -->
              <button
                v-if="mode === 'preview' && isImage && !editing"
                class="side-action side-panorama"
                :class="{ 'is-active': panorama }"
                type="button"
                :title="panorama ? '退出全景' : '全景查看（360 图）'"
                @click="togglePanorama"
              >
                <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                  <ellipse
                    cx="12" cy="12" rx="9" ry="4.5"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.8"
                  />
                  <path
                    d="M3 12a9 4.5 0 0 0 18 0"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.8"
                  />
                  <path
                    d="M12 7.5v9"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.4"
                    stroke-linecap="round"
                  />
                </svg>
                <span>{{ panorama ? "退出全景" : "全景" }}</span>
              </button>

              <!-- 调色：PS 曲线风格的调色板；绘制中隐藏，避免和笔迹打架 -->
              <button
                v-if="mode === 'preview' && isImage && !editing && !panorama"
                class="side-action side-grade"
                :class="{ 'is-active': grading }"
                type="button"
                title="曲线调色"
                @click="toggleGrade"
              >
                <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                  <path
                    d="M3 21c7 0 5-18 18-18"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.8"
                    stroke-linecap="round"
                  />
                </svg>
                <span>调色</span>
              </button>
              </div>

              <!-- 蒙板操作：进入蒙板模式后在右侧提供显示/隐藏与反相 -->
              <template v-if="mode === 'preview' && editing && maskMode">
                <button
                  class="side-compare"
                  :class="{ 'is-active': previewMaskVisible }"
                  type="button"
                  @click="previewRef?.toggleMaskVisibility()"
                >
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                    <path
                      d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12z"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="1.8"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                    />
                    <circle cx="12" cy="12" r="2.6" fill="none" stroke="currentColor" stroke-width="1.8" />
                    <path
                      v-if="!previewMaskVisible"
                      d="M4 4l16 16"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="1.8"
                      stroke-linecap="round"
                    />
                  </svg>
                  <span>{{ previewMaskVisible ? "隐藏蒙板" : "显示蒙板" }}</span>
                </button>
                <button
                  class="side-compare"
                  :class="{ 'is-active': previewMaskInverted }"
                  type="button"
                  @click="previewRef?.invertMask()"
                >
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                    <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="1.8" />
                    <path d="M12 3a9 9 0 010 18z" fill="currentColor" opacity="0.55" />
                  </svg>
                  <span>{{ previewMaskInverted ? "取消反相" : "反相" }}</span>
                </button>
              </template>

              <!-- 对比：自身与上游第一条素材类型一致时显示 -->
              <button
                v-if="mode === 'preview' && canCompare && !editing && !panorama"
                class="side-compare"
                :class="{ 'is-active': comparing }"
                type="button"
                @click="toggleCompare"
              >
                <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                  <path
                    d="M12 3v18M7 8l-4 4 4 4M17 8l4 4-4 4"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.8"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  />
                </svg>
                <span>{{ comparing ? "退出对比" : "对比" }}</span>
              </button>

              <!-- 预览工具：镜像 + 全屏 + 视频截帧，固定在工具栏底部。
                   全景模式下面板内容不同：不要 auto margin，否则中间的间距会被撑大 -->
              <div v-if="mode === 'preview'" class="side-extra" :class="{ 'is-panorama': panorama }">
                                <!-- 镜像 + 全屏：和上面的绘制/全景/调色拉开一点距离 -->
                <div v-if="!panorama" class="side-mirror">
<template v-if="isImage && !editing">
                  <button
                    class="side-action"
                    :class="{ 'is-active': mirrorH }"
                    type="button"
                    :disabled="mirrorBusy"
                    title="水平镜像（再次点击取消）"
                    @click="toggleMirror('horizontal')"
                  >
                    <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                      <path
                        d="M12 3v18"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.6"
                        stroke-dasharray="2 2.5"
                        stroke-linecap="round"
                      />
                      <path
                        d="M8 7L4 12l4 5V7zM16 7l4 5-4 5V7z"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.6"
                        stroke-linejoin="round"
                      />
                    </svg>
                    <span>水平镜像</span>
                  </button>
                  <button
                    class="side-action"
                    :class="{ 'is-active': mirrorV }"
                    type="button"
                    :disabled="mirrorBusy"
                    title="垂直镜像（再次点击取消）"
                    @click="toggleMirror('vertical')"
                  >
                    <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                      <path
                        d="M3 12h18"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.6"
                        stroke-dasharray="2 2.5"
                        stroke-linecap="round"
                      />
                      <path
                        d="M7 8l5-4 5 4H7zM7 16l5 4 5-4H7z"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.6"
                        stroke-linejoin="round"
                      />
                    </svg>
                    <span>垂直镜像</span>
                  </button>
                </template>
<button v-if="!panorama" class="side-action" type="button" @click="previewRef?.toggleFullscreen()">
                  <svg v-if="previewFullscreen" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                    <path
                      d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="2"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                    />
                  </svg>
                  <svg v-else viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                    <path
                      d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="2"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                    />
                  </svg>
                  <span>{{ previewFullscreen ? "退出全屏" : "全屏预览" }}</span>
                </button>
                </div>

<!-- 全景模式：还原视角（滚轮/拖动之后一键回默认） -->
                <button
                  v-if="panorama"
                  class="side-action"
                  type="button"
                  title="还原视角（回到初始视角）"
                  @click="panoramaRef?.resetView()"
                >
                  <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                    <path
                      d="M4 12a8 8 0 1 1 2.3 5.6M4 18v-5h5"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="1.8"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                    />
                  </svg>
                  <span>还原视角</span>
                </button>

                <!-- 全景模式：视窗比例（默认 16:9） -->
                <div v-if="panorama" class="side-aspect">
                  <SelectBox v-model="panoAspect" class="ratio-select" :options="PANO_ASPECTS" />
                </div>

                <template v-if="previewIsVideo">
                  <!-- 截帧导出和上面的镜像/全屏拉开一点距离：它们是另一类操作 -->
                  <div class="side-frames">
                    <button
                      v-for="frame in FRAME_ACTIONS"
                      :key="frame.key"
                      class="side-action"
                      type="button"
                      :disabled="previewBusy"
                      @click="previewRef?.exportFrame(frame.key)"
                    >
                      <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
                        <rect
                          x="3"
                          y="6"
                          width="18"
                          height="12"
                          rx="2"
                          fill="none"
                          stroke="currentColor"
                          stroke-width="1.8"
                        />
                        <path
                          d="M3 10h18M10 6v12"
                          fill="none"
                          stroke="currentColor"
                          stroke-width="1.8"
                        />
                      </svg>
                      <span>{{ frame.label }}</span>
                    </button>
                  </div>
                </template>
              </div>
            </div>

            <!-- 应用按钮同样由编辑器 Teleport 进来，沉底 -->
            <div
              ref="applyEl"
              class="side-apply"
              :class="{ 'is-hidden': mode === 'preview' && !editing && !mirrorPending && !gradingPending && !panorama }"
            >
              <button
                v-if="mode === 'preview' && editing"
                class="apply-btn"
                type="button"
                :disabled="!previewEdit.hasStrokes && !previewEdit.hasMask"
                @click="applyEdit"
              >
                应用
              </button>
              <button
                v-if="mode === 'preview' && !editing && mirrorPending"
                class="apply-btn"
                type="button"
                :disabled="mirrorBusy"
                @click="applyMirror"
              >
                {{ mirrorBusy ? "处理中…" : "应用" }}
              </button>
              <button
                v-if="mode === 'preview' && !editing && gradingPending"
                class="apply-btn"
                type="button"
                :disabled="gradeBusy"
                @click="applyGrade"
              >
                {{ gradeBusy ? "处理中…" : "应用" }}
              </button>
              <button
                v-if="mode === 'preview' && !editing && grading && gradingPending && batchOthers.length"
                class="apply-btn"
                type="button"
                :disabled="gradeBatchBusy"
                @click="batchOpen = !batchOpen"
              >
                {{ gradeBatchBusy ? "批量中…" : "批量…" }}
              </button>
              <button
                v-if="mode === 'preview' && panorama"
                class="apply-btn"
                type="button"
                :disabled="panoramaExporting"
                @click="exportPanoramaView"
              >
                {{ panoramaExporting ? "导出中…" : "导出当前视角" }}
              </button>
            </div>
          </aside>

          <div class="asset-main">
            <template v-if="showContent">
              <div v-if="mode === 'preview'" class="preview-shell">
                <!-- 编辑状态：工具栏直接摆在预览图上方 -->
                <div v-if="editing" class="edit-top">
                  <div class="edit-row">
                    <!--
                      蒙板是图层开关，不是工具：工具（画笔/橡皮）决定「拿什么笔」，
                      这个开关决定「涂在图像上还是蒙板上」。所以它不跟工具按钮排在一起，
                      也不做四选一的互斥高亮 —— 打开蒙板时画笔仍然是亮的，因为它确实还在用。
                      放在最前面：先决定画在哪，再决定拿什么笔，符合操作顺序。
                    -->
                    <label
                      class="edit-layer"
                      :class="{ 'is-on': maskMode }"
                      :title="`蒙板图层（${keyHint('edit.maskToggle')}）：打开后用画笔/橡皮涂的是蒙板，不是图像`"
                      @mousedown.stop
                    >
                      <span class="edit-layer-text">蒙板</span>
                      <span class="edit-switch" :class="{ 'is-on': maskMode }">
                        <input
                          type="checkbox"
                          :checked="maskMode"
                          @change="maskMode = $event.target.checked"
                        />
                        <span class="edit-switch-track"><span class="edit-switch-thumb" /></span>
                      </span>
                    </label>

                    <div class="edit-tools">
                      <button
                        type="button"
                        class="edit-tool"
                        :class="{ 'is-active': editTool === 'hand' }"
                        :title="`抓手（${keyHint('edit.hand')}，按住${keyHint('edit.panHold')}临时切换）`"
                        @click="toggleHandTool"
                      >
                        抓手
                      </button>
                      <button
                        type="button"
                        class="edit-tool edit-tool-brush"
                        :class="{ 'is-active': editTool === 'brush' }"
                        :title="`画笔（${keyHint('edit.brush')}）`"
                        @click="editTool = 'brush'"
                      >
                        画笔
                        <!--
                          自动填充开关嵌在画笔按钮里：开启后，一笔画回归
                          起点附近（闭合）时自动填满内部。普通笔迹和蒙板笔都生效。
                        -->
                        <span
                          class="edit-switch"
                          :class="{ 'is-on': autoFill }"
                          title="自动填充：开启后，画笔一笔画回归起点附近形成闭合图形时，自动填满内部"
                        >
                          <input
                            type="checkbox"
                            :checked="autoFill"
                            @change="autoFill = $event.target.checked"
                          />
                          <span class="edit-switch-track"><span class="edit-switch-thumb" /></span>
                        </span>
                      </button>
                      <button
                        type="button"
                        class="edit-tool"
                        :class="{ 'is-active': editTool === 'eraser' }"
                        :title="`橡皮（${keyHint('edit.eraser')}）`"
                        @click="editTool = 'eraser'"
                      >
                        橡皮
                      </button>
                    </div>

                    <div v-if="editTool === 'brush' && !maskMode" class="edit-colors">
                      <button
                        v-for="color in EDIT_COLORS"
                        :key="color"
                        type="button"
                        class="edit-swatch"
                        :class="{ 'is-active': editColor === color }"
                        :style="{ background: color }"
                        :title="color"
                        @click="editColor = color"
                      />
                    </div>

                    <label v-if="editTool !== 'hand'" class="edit-size">
                      <span>大小</span>
                      <input
                        v-model.number="editSize"
                        type="range"
                        min="2"
                        max="160"
                        step="1"
                        @pointerup="$event.target.blur()"
                      />
                      <span class="edit-size-value">{{ editSize }}px</span>
                    </label>

                    <!-- 蒙板强度只在蒙板模式出现：它改的是蒙板本身，不是画笔颜色 -->
                    <label
                      v-if="maskMode && editTool !== 'hand'"
                      class="edit-size edit-opacity"
                      title="蒙板强度：调到 50% 时应用，原图被蒙住的区域就是 50% 透明"
                    >
                      <span>强度</span>
                      <input
                        v-model.number="maskStrength"
                        type="range"
                        min="1"
                        max="100"
                        step="1"
                        @pointerup="$event.target.blur()"
                      />
                      <span class="edit-size-value">{{ maskStrength }}%</span>
                    </label>

                    <div class="edit-history">
                      <button
                        type="button"
                        class="edit-mini"
                        :disabled="!previewEdit.canUndo"
                        :title="`撤销上一笔（${keyHint('edit.undo')}）`"
                        @click="previewRef?.undoEdit()"
                      >
                        撤销
                      </button>
                      <button
                        type="button"
                        class="edit-mini"
                        :disabled="!previewEdit.canRedo"
                        :title="`恢复刚撤销的那一笔（${keyHint('edit.redo')}）`"
                        @click="previewRef?.redoEdit()"
                      >
                        恢复
                      </button>
                      <button
                        type="button"
                        class="edit-mini"
                        :disabled="maskMode ? !previewEdit.hasMask : !previewEdit.hasStrokes"
                        title="清空当前图层的全部笔迹"
                        @click="previewRef?.clearEdit()"
                      >
                        清空
                      </button>
                    </div>
                  </div>
                </div>

                <PanoramaViewer
                  v-if="panorama && isImage"
                  ref="panoramaRef"
                  :item="previewItem"
                  :aspect="panoAspect"
                  @ready="onPanoramaReady"
                  @error="onPanoramaError"
                />

                <PreviewPane
                  v-else
                  ref="previewRef"
                  :item="previewItem"
                  :media="media"
                  :index="index"
                  :upstream="upstreamFirst"
                  :comparing="comparing"
                  :pick="gradePick"
                  :flip-x="mirrorH"
                  :flip-y="mirrorV"
                  :text="resultText"
                  :editing="editing"
                  :tool="editTool"
                  :color="editColor"
                  :size="editSize"
                  :mask-opacity="maskStrength"
                  :pan-mode="handMode"
                  :mask-mode="maskMode"
                  :auto-fill="autoFill"
                  @select="emit('select', $event)"
                  @frame="onExportFrame"
                  @edit-state="onEditState"
                  @mask-strength="maskStrength = $event"
                  @pick-sample="onPickSample"
                />

                <!-- 调色曲线面板：组件内部自己 Teleport 到 body 悬浮，
                     锚点（弹窗外框）用 prop 传入，停靠位置由面板自算 -->
                <CurveEditor
                  v-if="grading && isImage"
                  :curves="gradeCurves"
                  :channel="gradeChannel"
                  :histogram="gradeHistogram"
                  :adjust="gradeAdjust"
                  :pick="gradePick"
                  :pick-readout="gradePickReadout"
                  :compare-hold="gradeCompareHold"
                  :can-undo="gradePast.length > 0"
                  :can-redo="gradeFuture.length > 0"
                  :anchor="assetPanelEl"
                  :avoid="assetSideEl"
                  @update:curves="gradeCurves = $event"
                  @update:channel="gradeChannel = $event"
                  @update:adjust="onAdjustUpdate"
                  @update:pick="gradePick = $event"
                  @compare-hold="gradeCompareHold = $event"
                  @undo="gradeUndo"
                  @redo="gradeRedo"
                  @close="resetGrade"
                />
              </div>

              <CropEditor
                v-else-if="mode === 'crop' && isImage"
                :src="current.url"
                :name="current.name"
                :controls-el="controlsEl"
                :apply-el="applyEl"
                @apply="onReplace"
              />
              <ExpandEditor
                v-else-if="mode === 'expand' && isImage"
                :src="current.url"
                :name="current.name"
                :controls-el="controlsEl"
                :apply-el="applyEl"
                @apply="onReplace"
              />
              <SplitEditor
                v-else-if="mode === 'grid' && gridMode === 'split' && isImage"
                :src="current.url"
                :name="current.name"
                :controls-el="controlsEl"
                :apply-el="applyEl"
                @apply="onSplit"
              />
              <MergeEditor
                v-else-if="mode === 'grid' && gridMode === 'merge'"
                :media="media"
                :name="label"
                :controls-el="controlsEl"
                :apply-el="applyEl"
                @apply="onMerge"
              />

              <span v-else class="asset-empty">该素材不支持此操作</span>
            </template>
          </div>
        </div>

        <!-- 批量应用调色：把当前参数套到节点里的其他图片上。
             传送到 body + fixed：弹窗在 .asset-mask（z 999）的层叠上下文里，
             而调色浮窗 Teleport 到 body 且 z 1001，留在弹窗内会被它整个盖住点不到；
             批量弹窗自己也上 body、z 压过浮窗，才能勾选操作 -->
        <Teleport to="body">
          <div
            v-if="batchOpen"
            class="grade-batch"
            :style="batchStyle"
            @pointerdown.stop
            @click.stop
            @wheel.stop
          >
            <div class="grade-batch-title">批量应用调色</div>
            <div class="grade-batch-list">
              <label v-for="x in batchOthers" :key="x.i" class="grade-batch-item">
                <input
                  type="checkbox"
                  :checked="batchSel.includes(x.i)"
                  @change="toggleBatchItem(x.i)"
                />
                <span class="grade-batch-name">{{ x.item.name || `素材 ${x.i + 1}` }}</span>
              </label>
              <span v-if="!batchOthers.length" class="grade-batch-empty">节点里没有其他图片</span>
            </div>
            <div class="grade-batch-actions">
              <button type="button" class="grade-batch-cancel" @click="batchOpen = false">取消</button>
              <button
                type="button"
                class="grade-batch-ok"
                :disabled="!batchSel.length || gradeBatchBusy"
                @click="applyBatch"
              >
                {{ gradeBatchBusy ? "处理中…" : `应用所选（${batchSel.length}）` }}
              </button>
            </div>
          </div>
        </Teleport>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, inject, nextTick, onBeforeUnmount, reactive, ref, watch } from "vue";
import { baseName, canvasToBlob, loadImage } from "../../../shared/utils/image.js";
import PreviewPane from "../../../shared/media/PreviewPane.vue";
import PanoramaViewer from "../../../shared/media/PanoramaViewer.vue";
import CropEditor from "./editors/CropEditor.vue";
import ExpandEditor from "./editors/ExpandEditor.vue";
import SplitEditor from "./editors/SplitEditor.vue";
import MergeEditor from "./editors/MergeEditor.vue";
import CurveEditor from "./editors/CurveEditor.vue";
import SelectBox from "../../../ui/SelectBox.vue";
import {
  LINE_POINTS,
  DEFAULT_ADJUST,
  CHANNEL_KEYS,
  clonePoints,
  buildChannelLuts,
  buildHistogram,
  sampleCurve,
  isIdentityCurve,
  hasAdjustEffect,
  applyGradeToCanvas,
} from "../../../shared/utils/curve.js";
import { saveBlob } from "../../../shared/utils/download.js";
import { comboText, effectiveCombos, getAction, matchShortcut } from "../../../shared/keyboard/keymap.js";
import { toast } from "../../../shared/useToast.js";
import { packageAssets } from "../../library/api.js";

const props = defineProps({
  visible: { type: Boolean, default: false },
  nodeId: { type: String, default: "" },
  media: { type: Array, default: () => [] },
  // 上游节点传入该节点的素材（用于对比）
  inputMedia: { type: Array, default: () => [] },
  index: { type: Number, default: 0 },
  label: { type: String, default: "" },
});

const emit = defineEmits(["select"]);

const graph = inject("canvasGraph");

// 预览工具栏：全屏与截帧按钮放在右侧工具栏，实际动作交给 PreviewPane
const previewRef = ref(null);
const previewFullscreen = computed(() => !!previewRef.value?.fullscreen);
// 双击节点是「只借全屏」：退出全屏时把面板一起收起，不用再关一次小预览
const fullscreenOnly = ref(false);
watch(previewFullscreen, (on) => {
  if (on || !fullscreenOnly.value) return;
  closePanel();
});
const previewBusy = computed(() => !!previewRef.value?.exporting);
// 镜像是一次性图片操作：正在读图/上传时禁掉两个按钮，避免连点重复生成
const mirrorBusy = ref(false);
const previewIsVideo = computed(() => current.value?.kind === "video");
// 蒙板状态由 PreviewPane 持有，右侧按钮通过 ref 读取/操作
const previewMaskVisible = computed(() => previewRef.value?.maskVisible !== false);
const previewMaskInverted = computed(() => !!previewRef.value?.maskInverted);
const FRAME_ACTIONS = [
  { key: "first", label: "导出首帧" },
  { key: "current", label: "导出当前帧" },
  { key: "last", label: "导出尾帧" },
];

// ------------------------------------------------------------ 视频截帧导出
// 截出来的帧先上传成素材，再在源节点旁边建一个不连线的新节点，结果交给全局提示

async function onExportFrame(payload) {
  if (!payload || payload.error || !payload.blob) {
    toast.error("截帧失败，请重试");
    return;
  }
  try {
    const item = await graph?.uploadAsset?.(payload.blob, payload.name);
    if (!item) throw new Error("upload failed");
    graph?.spawnDetachedNode?.(props.nodeId, [item]);
    toast(`已导出为节点：${payload.name}`);
  } catch {
    toast.error("截帧失败，请重试");
  }
}

const panelOpen = ref(false);
// 弹窗外框元素：传给传送到 body 的调色面板当停靠锚点
const assetPanelEl = ref(null);
// 弹窗右侧工具栏：调色面板默认停靠位放不下时要避开它，别挡住按钮
const assetSideEl = ref(null);

// 扇形按钮只在悬停/选中时挂载：节点一多就常驻几百个按钮 DOM，没必要。
// 先挂载、下一帧再加 is-open，保住展开动画；收起动画结束后再卸载
const fanMounted = ref(false);
const fanOpen = ref(false);
let fanTimer = 0;
watch(
  () => props.visible,
  (on) => {
    clearTimeout(fanTimer);
    if (on) {
      fanMounted.value = true;
      nextTick(() => {
        fanOpen.value = true;
      });
    } else {
      fanOpen.value = false;
      fanTimer = setTimeout(() => {
        fanMounted.value = false;
      }, 220);
    }
  },
  { immediate: true }
);
// 面板两阶段渲染：先挂右列（Teleport 目标），下一帧再挂编辑器
const showContent = ref(false);
const controlsEl = ref(null);
const applyEl = ref(null);
const mode = ref("preview");
// 宫格图标下再分「分割 / 拼接」两个子模式
const gridMode = ref("split");
const current = computed(() => props.media[props.index] || null);
const isImage = computed(() => !!current.value && current.value.kind === "image");

// 文本类工作流的产物：没有素材时预览面板展示全文
const resultText = computed(() => {
  const node = (graph?.nodes?.value || []).find((item) => item.id === props.nodeId);
  return String(node?.data?.textResult || "");
});

// 对比：自身与上游都有素材，第一条类型一致（只支持图片/视频），
// 且当前预览的必须是第一个素材
const comparing = ref(false);
// 镜像预览：两个轴独立开关，点右下角「应用」才真正生成新图
const mirrorH = ref(false);
const mirrorV = ref(false);
const mirrorPending = computed(() => mirrorH.value || mirrorV.value);
// 换一张素材就丢掉没应用的镜像/调色，避免「调着上一张、回过去应用」的错位
watch(
  () => props.index,
  () => {
    resetMirror();
    resetGrade();
  }
);
const upstreamFirst = computed(() => props.inputMedia[0] || null);
const canCompare = computed(() => {
  const own = props.media[0];
  const up = upstreamFirst.value;
  if (!own || !up) return false;
  if (own.kind !== up.kind) return false;
  if (own.kind !== "image" && own.kind !== "video") return false;
  return props.index === 0;
});

watch(
  () => [canCompare.value, props.index, props.media.length, props.inputMedia.length],
  () => {
    if (!canCompare.value) comparing.value = false;
  }
);

function toggleCompare() {
  if (!canCompare.value) return;
  // 对比是「原样」视图，开着镜像/调色时先丢掉未应用的效果
  if (!comparing.value) {
    resetMirror();
    resetGrade();
  }
  comparing.value = !comparing.value;
}

// ------------------------------------------------------------ 预览图上直接编辑
const editing = ref(false);
// 全景查看：等距柱状图（360 全图）的交互查看；进来后主区换成全景 canvas
const panorama = ref(false);
const panoramaRef = ref(null);
// 全景视窗比例：默认 16:9
const PANO_ASPECTS = [
  { value: "1:1", label: "1:1" },
  { value: "4:3", label: "4:3" },
  { value: "3:4", label: "3:4" },
  { value: "16:9", label: "16:9" },
  { value: "21:9", label: "21:9" },
  { value: "9:16", label: "9:16" },
];
const panoAspect = ref("16:9");
const editTool = ref("brush");
const editColor = ref("#000000");
const editSize = ref(24);
// 蒙板强度（1-100）：改的是**蒙板本身**。调到 50% 时应用，原图被蒙住的区域
// 就是 50% 透明，不是画笔颜色变淡。画布上红色的浓度和最终 alpha 是同一个数，
// 保证「看着对、应用后也对」。默认 45 = 旧版写死的红色浓度。
const DEFAULT_MASK_STRENGTH = 45;
const maskStrength = ref(DEFAULT_MASK_STRENGTH);
// 蒙板模式：落笔写入红色蒙板层
const maskMode = ref(false);
// 自动填充：闭合笔画自动填满内部（普通笔迹和蒙板笔都生效）
const autoFill = ref(false);
const EDIT_COLORS = ["#000000", "#ffffff", "#ff3b30", "#ffcc00", "#34c759", "#0a84ff"];
const previewEdit = reactive({ canUndo: false, canRedo: false, hasStrokes: false, hasMask: false });
// 按住空格临时进入抓手
const spaceHand = ref(false);
const handMode = computed(
  () => editing.value && (editTool.value === "hand" || spaceHand.value)
);
// 再按一次 H 回到之前的画笔工具
const lastDrawTool = ref("brush");
watch(editTool, (tool) => {
  if (tool !== "hand") lastDrawTool.value = tool;
});

function toggleHandTool() {
  editTool.value = editTool.value === "hand" ? lastDrawTool.value : "hand";
}

function onEditState(state) {
  Object.assign(previewEdit, state);
}

function toggleEdit() {
  if (!isImage.value) return;
  if (!editing.value) comparing.value = false;
  // 进出绘制前丢掉没应用的镜像/调色，避免笔迹画在翻转或调过色的底图上
  resetMirror();
  resetGrade();
  editing.value = !editing.value;
}

async function applyEdit() {
  const result = await previewRef.value?.exportEdit();
  if (!result) return;
  const old = current.value;
  if (!old) return;
  const base = baseName(old.name || "image");
  // 之前的原图（没有 alpha 的底图），用于再次编辑与取消蒙板
  const oldOriginal = old.original || {
    url: old.url,
    ref: old.ref,
    name: old.name,
    thumbUrl: old.thumbUrl,
  };
  let item = old;
  try {
    let painted = null;
    if (result.blob) painted = await graph.uploadAsset(result.blob, `${base}-edit.png`);

    if (result.maskBlob && result.maskedBlob) {
      const maskItem = await graph.uploadAsset(result.maskBlob, `${base}-mask.png`);
      const maskedItem = await graph.uploadAsset(result.maskedBlob, `${base}-masked.png`);
      if (maskedItem) {
        // 和 ComfyUI 一样，应用后节点直接载入带蒙板的合成图；原图留作再次编辑
        item = {
          ...maskedItem,
          original: painted
            ? { url: painted.url, ref: painted.ref, name: painted.name, thumbUrl: painted.thumbUrl }
            : oldOriginal,
          mask: maskItem ? { url: maskItem.url, ref: maskItem.ref, name: maskItem.name } : null,
          maskInverted: !!result.maskInverted,
          // 蒙板强度跟着素材走：下次进编辑器直接是上次那个值，不用重新拖
          maskStrength: Number(result.maskStrength) || DEFAULT_MASK_STRENGTH,
        };
      }
    } else if (result.maskTouched) {
      // 蒙板被清空：图像恢复成不带 alpha 的原图，强度也回到默认
      const restored = painted || oldOriginal;
      item = {
        ...old,
        url: restored.url,
        ref: restored.ref,
        name: restored.name,
        thumbUrl: restored.thumbUrl,
        original: null,
        mask: null,
        maskInverted: false,
        maskStrength: null,
      };
    } else if (painted) {
      item = { ...painted, original: null, mask: null, maskInverted: false, maskStrength: null };
    }
    if (item !== old) graph.replaceMediaItem(props.nodeId, props.index, { ...item, id: old.id });
  } catch (error) {
    console.warn("[Infinite-Canvas] 保存编辑失败", error);
  }
  editing.value = false;
  maskMode.value = false;
}

// 编辑时拦截 Ctrl/⌘+Z，别让画布的撤销快捷键吃掉
function shieldKey(event) {
  event.preventDefault();
  event.stopImmediatePropagation();
}

function isTypingTarget(target) {
  if (!target) return false;
  if (target.isContentEditable) return true;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT") return true;
  if (tag !== "INPUT") return false;
  // 滑块、复选、单选、按钮不输入文字，快捷键照常生效
  const type = String(target.type || "text").toLowerCase();
  return !["range", "checkbox", "radio", "button", "color", "file"].includes(type);
}

// 工具栏提示里的键位跟着绑定走：用户改了键，提示也跟着变。
// 读的是 overrides，所以在模板里调用会跟着改键一起重渲染
function keyHint(id) {
  const action = getAction(id);
  if (!action) return "";
  return comboText(effectiveCombos(action)[0]);
}

// 强度只在蒙板模式下有意义，抓手时也不调
function stepMaskStrength(delta) {
  if (!maskMode.value || editTool.value === "hand") return false;
  maskStrength.value = Math.min(100, Math.max(1, maskStrength.value + delta));
  return true;
}

// 快捷键只认动作 id，具体按哪个键由注册表（keymap.js）决定，用户可以在面板里改。
// 返回 false 表示这次按键在当前上下文里不成立（比如没开蒙板时按 -），不吃掉事件
function applyEditAction(id) {
  switch (id) {
    case "edit.undo":
      requestUndo();
      return true;
    case "edit.redo":
      requestRedo();
      return true;
    case "edit.resetView":
      previewRef.value?.resetView();
      return true;
    case "edit.hand":
      toggleHandTool();
      return true;
    case "edit.brush":
      editTool.value = "brush";
      return true;
    case "edit.eraser":
      editTool.value = "eraser";
      return true;
    case "edit.maskToggle":
      maskMode.value = !maskMode.value;
      return true;
    case "edit.brushSmaller":
      editSize.value = Math.min(160, Math.max(2, editSize.value - 2));
      return true;
    case "edit.brushBigger":
      editSize.value = Math.min(160, Math.max(2, editSize.value + 2));
      return true;
    case "edit.maskWeaker":
      return stepMaskStrength(-1);
    case "edit.maskStronger":
      return stepMaskStrength(1);
    case "edit.maskWeakerBig":
      return stepMaskStrength(-10);
    case "edit.maskStrongerBig":
      return stepMaskStrength(10);
    case "edit.maskReset":
      if (!maskMode.value) return false;
      maskStrength.value = DEFAULT_MASK_STRENGTH;
      return true;
    case "edit.panHold":
      spaceHand.value = true;
      return true;
    default:
      return false;
  }
}

function onEditKeyDown(event) {
  if (!editing.value) return;

  // Ctrl/⌘ 组合先处理：焦点在输入框里也要能撤销
  if (event.ctrlKey || event.metaKey) {
    const id = matchShortcut(event, "editor");
    if (id && applyEditAction(id)) shieldKey(event);
    return;
  }

  // 输入框里不抢普通字母
  if (isTypingTarget(event.target)) return;

  // 滑块上按快捷键时顺手移除焦点，避免看起来像被选中
  if (event.target instanceof HTMLInputElement && event.target.type === "range") {
    event.target.blur();
  }

  const id = matchShortcut(event, "editor");
  if (!id) return;
  if (applyEditAction(id)) shieldKey(event);
}

// 撤销 / 恢复：没东西可退时给一句提示。
// 否则按下去毫无反应，看起来像快捷键坏了（尤其是「恢复」——必须先撤销一笔才有内容）。
// 能不能退直接问预览组件，不用父级那份异步同步过来的状态
function requestUndo() {
  if (!previewRef.value?.canUndoEdit) {
    toast.info("没有可撤销的笔迹");
    return;
  }
  previewRef.value?.undoEdit();
}

function requestRedo() {
  if (!previewRef.value?.canRedoEdit) {
    toast.info(`没有可恢复的笔迹，先按 ${keyHint("edit.undo")} 撤销一笔`);
    return;
  }
  previewRef.value?.redoEdit();
}

function onEditKeyUp(event) {
  // 临时抓手松开就恢复。跟着同一个绑定走，用户改键后依然对得上
  if (matchShortcut(event, "editor") === "edit.panHold") spaceHand.value = false;
}

function onWindowBlur() {
  spaceHand.value = false;
}

watch(editing, (on) => {
  if (on) {
    window.addEventListener("keydown", onEditKeyDown, true);
    window.addEventListener("keyup", onEditKeyUp, true);
    window.addEventListener("blur", onWindowBlur);
  } else {
    window.removeEventListener("keydown", onEditKeyDown, true);
    window.removeEventListener("keyup", onEditKeyUp, true);
    window.removeEventListener("blur", onWindowBlur);
    spaceHand.value = false;
    maskMode.value = false;
  }
});

watch(
  () => props.index,
  () => {
    editing.value = false;
  }
);

// 切到裁切/扩图等模式时退出编辑，避免快捷键还挂在预览上
watch(mode, () => {
  editing.value = false;
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onEditKeyDown, true);
  window.removeEventListener("keyup", onEditKeyUp, true);
  window.removeEventListener("blur", onWindowBlur);
  window.removeEventListener("keydown", onGradeKeyDown, true);
  window.removeEventListener("keyup", onGradeKeyUp, true);
  clearTimeout(gradeTimer);
  clearTimeout(gradeSaveTimer);
  clearTimeout(gradeHistTimer);
  if (gradedObjectUrl) URL.revokeObjectURL(gradedObjectUrl);
});

const zipRefs = computed(() =>
  props.media
    .filter((item) => item.ref && item.ref.filename)
    .map((item) => ({
      filename: item.ref.filename,
      subfolder: item.ref.subfolder || "",
      type: item.ref.type || "output",
    }))
);

// 扇形位置：x 为相对节点中心，top 为圆心距节点上沿的高度；中间两个最大
const fanSizes = [30, 34, 38, 38, 34, 30];
const FAN = [
  { x: -120, y: 28 },
  { x: -78, y: 40 },
  { x: -30, y: 48 },
  { x: 30, y: 48 },
  { x: 78, y: 40 },
  { x: 120, y: 28 },
];

function fanStyle(i) {
  const size = fanSizes[i];
  return {
    left: `${FAN[i].x}px`,
    top: `${-FAN[i].y}px`,
    width: `${size}px`,
    height: `${size}px`,
    transform: "translate(-50%, -50%)",
  };
}

const actions = [
  {
    key: "crop",
    label: "裁切",
    mode: "crop",
    imageOnly: true,
    paths: ["M8 4v12h12", "M4 8h12v12"],
  },
  {
    key: "expand",
    label: "扩图",
    mode: "expand",
    imageOnly: true,
    paths: ["M4 9V4h5", "M20 15v5h-5", "M15 4h5v5", "M9 20H4v-5"],
  },
  {
    key: "preview",
    label: "预览",
    mode: "preview",
    paths: ["M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z", "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z"],
  },
  {
    key: "grid",
    label: "宫格",
    mode: "grid",
    imageOnly: true,
    paths: ["M4 4h6v6H4z", "M14 4h6v6h-6z", "M4 14h6v6H4z", "M14 14h6v6h-6z"],
  },
  {
    key: "download",
    label: "下载",
    paths: ["M12 3v12", "M7 11l5 5 5-5", "M4 20h16"],
  },
  {
    key: "downloadAll",
    label: "全部下载",
    paths: ["M12 2v9", "M8.5 8.5 12 12l3.5-3.5", "M3 14v5a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"],
  },
];

function modeOf(action) {
  return action.mode || "";
}

// 按钮可用规则：
// - 批量下载：节点自身至少两个文件才可用
// - 裁切 / 扩图 / 宫格：只对图片可用（音频、视频禁用）
// - 下载：当前有素材即可用
function isDisabled(action) {
  if (action.key === "downloadAll") return props.media.length < 2;
  if (action.key === "download") return !current.value;
  return !!action.imageOnly && !isImage.value;
}

function trigger(action) {
  if (isDisabled(action)) return;
  if (action.key === "download") {
    downloadCurrent();
    return;
  }
  if (action.key === "downloadAll") {
    downloadAll();
    return;
  }
  panelOpen.value = true;
  showContent.value = false;
  fullscreenOnly.value = false;
  resetMirror();
  resetGrade();
  mode.value = action.mode || "preview";
  // 每次从图标进入宫格都先落在「分割」
  if (action.key === "grid") gridMode.value = "split";
  nextTick(() => {
    showContent.value = true;
  });
}

// 宫格分割 / 拼接切换后重新挂起编辑器
function setGridMode(next) {
  if (gridMode.value === next) return;
  showContent.value = false;
  gridMode.value = next;
  nextTick(() => {
    showContent.value = true;
  });
}

function closePanel() {
  panelOpen.value = false;
  showContent.value = false;
  comparing.value = false;
  editing.value = false;
  resetMirror();
  resetGrade();
  fullscreenOnly.value = false;
  mode.value = "preview";
}

// 双击节点素材时由父组件调用：直接进全屏预览，不留下小预览面板
function openPreviewPanel() {
  panelOpen.value = true;
  showContent.value = false;
  comparing.value = false;
  editing.value = false;
  resetMirror();
  resetGrade();
  fullscreenOnly.value = true;
  mode.value = "preview";
  nextTick(() => {
    showContent.value = true;
    // 预览组件挂上之后才能切全屏；已经在全屏就别再切回去
    nextTick(() => {
      if (previewRef.value && !previewRef.value.fullscreen) {
        previewRef.value.toggleFullscreen();
      }
    });
  });
}

defineExpose({ openPreviewPanel });

// 下载文件名以节点名称为准，扩展名沿用素材原名
function downloadName(item) {
  const raw = item?.name || item?.ref?.filename || "";
  const dot = raw.lastIndexOf(".");
  const ext = dot > 0 ? raw.slice(dot) : "";
  // 节点名可能本身就是文件名（带后缀），先去掉媒体后缀再拼，避免出现 xxx.png.png
  const base = String(props.label || "")
    .trim()
    .replace(/[\\/:*?"<>|]/g, "_")
    .replace(/\.(png|jpe?g|webp|gif|bmp|mp4|webm|mov|mkv|mp3|wav|flac|ogg|m4a)$/i, "");
  return `${base || raw.slice(0, dot > 0 ? dot : undefined) || "asset"}${ext}`;
}

// 下载当前显示的资产（走 /view 拉二进制，确保文件名可控）
async function downloadCurrent() {
  const item = current.value;
  if (!item) return;
  const filename = downloadName(item);
  try {
    const response = await fetch(item.url);
    if (!response.ok) throw new Error("下载失败");
    saveBlob(await response.blob(), filename);
  } catch (error) {
    console.warn("[Infinite-Canvas] 下载失败", error);
  }
}

// 全部下载：由后端把节点自身素材打包成 zip
async function downloadAll() {
  if (!zipRefs.value.length) return;
  try {
    const response = await packageAssets(zipRefs.value, props.label || "assets");
    if (!response.ok) throw new Error("打包失败");
    saveBlob(await response.blob(), `${props.label || "assets"}.zip`);
  } catch (error) {
    console.warn("[Infinite-Canvas] 打包失败", error);
  }
}

// 镜像：水平 / 垂直分别开关，只在预览上翻转，点「应用」才生成新图覆盖素材
function toggleMirror(axis) {
  if (mirrorBusy.value) return;
  // 对比视图里翻转会误导，先退出对比
  comparing.value = false;
  if (axis === "horizontal") mirrorH.value = !mirrorH.value;
  else mirrorV.value = !mirrorV.value;
}

function resetMirror() {
  mirrorH.value = false;
  mirrorV.value = false;
}

async function applyMirror() {
  const item = current.value;
  if (!item || item.kind !== "image" || mirrorBusy.value) return;
  const flipH = mirrorH.value;
  const flipV = mirrorV.value;
  if (!flipH && !flipV) return;
  mirrorBusy.value = true;
  try {
    const image = await loadImage(item.url);
    const w = image.naturalWidth;
    const h = image.naturalHeight;
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const context = canvas.getContext("2d");
    context.translate(flipH ? w : 0, flipV ? h : 0);
    context.scale(flipH ? -1 : 1, flipV ? -1 : 1);
    context.drawImage(image, 0, 0);
    const blob = await canvasToBlob(canvas);
    const suffix = flipH && flipV ? "flip-hv" : flipH ? "flip-h" : "flip-v";
    const uploaded = await graph.uploadAsset(blob, `${baseName(item.name)}-${suffix}.png`);
    if (uploaded) graph.replaceMediaItem(props.nodeId, props.index, uploaded);
    resetMirror();
  } catch (error) {
    console.warn("[Infinite-Canvas] 镜像失败", error);
    toast.error("镜像失败");
  } finally {
    mirrorBusy.value = false;
  }
}

// ------------------------------------------------------------ 曲线调色
// 和镜像同一套流程：调色只改预览，点「应用」才生成新图覆盖素材。
// 预览实现：四通道曲线 → 各自 256 级 LUT → canvas 重画 → blob URL，顶替 PreviewPane 的素材 url。
const grading = ref(false);
// 四通道曲线：复合 RGB + R/G/B 单通道。默认全直线，打开调色不擅自改图
const gradeCurves = ref({
  rgb: clonePoints(LINE_POINTS),
  r: clonePoints(LINE_POINTS),
  g: clonePoints(LINE_POINTS),
  b: clonePoints(LINE_POINTS),
});
// 当前编辑的通道页签
const gradeChannel = ref("rgb");
// 滑杆参数：和曲线共用同一次像素处理
const gradeAdjust = reactive({ ...DEFAULT_ADJUST });
const gradeBusy = ref(false);
const gradeBatchBusy = ref(false);
const gradedUrl = ref("");
// 吸管模式：点亮后预览图变十字光标，点一下取样并给当前通道加点
const gradePick = ref(false);
const gradePickReadout = ref("");
// 按住看原图：面板上的眼睛按钮 / 按住 \ 键，松开回调色预览
const gradeCompareHold = ref(false);
// 任一通道曲线没动且滑杆没动 = 没效果，不用重生成预览
const gradeHasEffect = computed(
  () =>
    CHANNEL_KEYS.some((key) => !isIdentityCurve(gradeCurves.value[key])) ||
    hasAdjustEffect(gradeAdjust)
);
const gradingPending = computed(() => grading.value && gradeHasEffect.value);
// 开着调色时 PreviewPane 显示调色图；按住对比时临时回原图。
// id 保持不变，缩放/拖动状态不会被重置
const previewItem = computed(() => {
  const item = current.value;
  if (!item || !grading.value || !gradedUrl.value) return item;
  if (gradeCompareHold.value) return item;
  return { ...item, url: gradedUrl.value };
});

// ------------------------------------------------------------ 参数持久化 + 撤销/重做
// 上次参数（曲线/滑杆/通道）存 localStorage，下次开调色接着调；
// 停靠位存 CurveEditor 自己（ic-grade-dock）
const GRADE_STORAGE_KEY = "ic-grade-params";
let gradeSaveTimer = 0;
let gradeHistTimer = 0;
// 恢复历史快照时挂起 watcher：不然 undo  itself 会被记成一次新编辑
let gradeRestoring = false;
const gradePast = ref([]);
const gradeFuture = ref([]);
// 上一次「落定」的状态：编辑会话结束（停顿 500ms）时把它压进撤销栈，
// 这样拖一条曲线只会记一笔，而不是每帧一条
let gradeSettled = null;

function gradeSnapshot() {
  return {
    curves: JSON.parse(JSON.stringify(gradeCurves.value)),
    adjust: { ...gradeAdjust },
  };
}

function applyGradeSnapshot(snapshot) {
  gradeRestoring = true;
  const next = {};
  for (const key of CHANNEL_KEYS) {
    const pts = snapshot?.curves?.[key];
    next[key] =
      Array.isArray(pts) && pts.length >= 2 ? clonePoints(pts) : clonePoints(LINE_POINTS);
  }
  gradeCurves.value = next;
  Object.assign(gradeAdjust, DEFAULT_ADJUST, snapshot?.adjust || {});
  gradeSettled = gradeSnapshot();
  nextTick(() => {
    gradeRestoring = false;
  });
}

function gradeUndo() {
  if (!gradePast.value.length) return;
  clearTimeout(gradeHistTimer);
  gradeFuture.value.push(gradeSnapshot());
  applyGradeSnapshot(gradePast.value.pop());
}

function gradeRedo() {
  if (!gradeFuture.value.length) return;
  clearTimeout(gradeHistTimer);
  gradePast.value.push(gradeSnapshot());
  applyGradeSnapshot(gradeFuture.value.pop());
}

function loadGradeParams() {
  try {
    const raw = localStorage.getItem(GRADE_STORAGE_KEY);
    if (!raw) return false;
    const data = JSON.parse(raw);
    if (!data || typeof data !== "object") return false;
    let loaded = false;
    const next = {};
    for (const key of CHANNEL_KEYS) {
      const pts = data.curves?.[key];
      if (Array.isArray(pts) && pts.length >= 2) {
        next[key] = clonePoints(pts);
        loaded = true;
      } else {
        next[key] = clonePoints(LINE_POINTS);
      }
    }
    if (!loaded) return false;
    gradeRestoring = true;
    gradeCurves.value = next;
    Object.assign(gradeAdjust, DEFAULT_ADJUST, data.adjust || {});
    if (CHANNEL_KEYS.includes(data.channel)) gradeChannel.value = data.channel;
    gradeSettled = gradeSnapshot();
    nextTick(() => {
      gradeRestoring = false;
    });
    return true;
  } catch {
    return false;
  }
}

// 参数一变：节流存盘 + 编辑会话落定后记一笔历史
watch(
  [gradeCurves, gradeAdjust],
  () => {
    if (gradeRestoring) return;
    clearTimeout(gradeSaveTimer);
    gradeSaveTimer = setTimeout(() => {
      try {
        localStorage.setItem(
          GRADE_STORAGE_KEY,
          JSON.stringify({
            curves: gradeCurves.value,
            adjust: gradeAdjust,
            channel: gradeChannel.value,
          })
        );
      } catch {
        // 存储不可用（隐私模式等）就算了，不影响功能
      }
    }, 300);
    clearTimeout(gradeHistTimer);
    gradeHistTimer = setTimeout(() => {
      if (gradeSettled) {
        gradePast.value.push(gradeSettled);
        if (gradePast.value.length > 60) gradePast.value.shift();
        gradeFuture.value = [];
      }
      gradeSettled = gradeSnapshot();
    }, 500);
  },
  { deep: true }
);

const GRADE_PREVIEW_INTERVAL = 150;
let gradeTimer = 0;
let gradeLastRun = 0;
let gradedObjectUrl = "";
// 缓存原图：调曲线时不用每张都重新解码
let gradeSource = { url: "", image: null };
// 原图的亮度直方图，画在曲线面板背后当明暗分布参考
const gradeHistogram = ref(null);

async function ensureGradeSource() {
  const item = current.value;
  if (!item) return null;
  if (gradeSource.url !== item.url || !gradeSource.image) {
    let image;
    try {
      image = await loadImage(item.url);
    } catch (error) {
      // 带 CORS 头的加载失败（服务器没回 Access-Control-Allow-Origin、
      // 或请求需要凭据等）：退回普通加载。普通加载能显示但画布可能被
      // 污染，直方图/调色预览能不能算要看下面 buildHistogram 的兜底
      console.warn(
        "[Infinite-Canvas] 调色源图带 CORS 加载失败，退回普通加载",
        item.url,
        error
      );
      image = await loadImage(item.url, { plain: true });
    }
    gradeSource = { url: item.url, image };
    try {
      gradeHistogram.value = buildHistogram(image);
    } catch (error) {
      // getImageData 在画布被污染时会抛：直方图画不了，至少留个线索
      console.warn("[Infinite-Canvas] 直方图计算失败（画布被污染？）", error);
      gradeHistogram.value = null;
    }
  }
  return gradeSource.image;
}

function clearGradedUrl() {
  if (gradedObjectUrl) URL.revokeObjectURL(gradedObjectUrl);
  gradedObjectUrl = "";
  gradedUrl.value = "";
}

// 曲线变化后节流重生成预览图（拖动中约每 150ms 刷一次，停下后再刷一次收尾）
function scheduleGradePreview() {
  clearTimeout(gradeTimer);
  if (!grading.value || !current.value) {
    clearGradedUrl();
    return;
  }
  // 直方图和曲线无关：开着面板就先算好，拉成直线也能看见分布
  ensureGradeSource();
  if (!gradeHasEffect.value) {
    clearGradedUrl();
    return;
  }
  const wait = Math.max(0, GRADE_PREVIEW_INTERVAL - (Date.now() - gradeLastRun));
  gradeTimer = setTimeout(() => {
    gradeLastRun = Date.now();
    regenerateGradePreview();
  }, wait);
}

async function regenerateGradePreview() {
  const item = current.value;
  if (!item || item.kind !== "image") return;
  if (!grading.value || !gradeHasEffect.value) return;
  try {
    const image = await ensureGradeSource();
    if (!image) return;
    const canvas = applyGradeToCanvas(image, buildChannelLuts(gradeCurves.value), gradeAdjust);
    const blob = await canvasToBlob(canvas);
    const url = URL.createObjectURL(blob);
    if (gradedObjectUrl) URL.revokeObjectURL(gradedObjectUrl);
    gradedObjectUrl = url;
    gradedUrl.value = url;
  } catch (error) {
    console.warn("[Infinite-Canvas] 调色预览生成失败", error);
  }
}

watch([grading, gradeCurves, () => current.value?.url], scheduleGradePreview);
watch(gradeAdjust, scheduleGradePreview, { deep: true });

// 全景查看：进出全景前丢掉未应用的编辑态，避免和别的模式打架
function togglePanorama() {
  if (!isImage.value) return;
  if (panorama.value) {
    panorama.value = false;
    return;
  }
  // 进全景前退出其他编辑模式
  comparing.value = false;
  resetMirror();
  resetGrade();
  if (editing.value) editing.value = false;
  panorama.value = true;
}

function onPanoramaReady() {
  panoramaExporting.value = false;
}

function onPanoramaError() {
  toast.error("全景图加载失败");
}

const panoramaExporting = ref(false);

// 导出当前视角：截当前全景 canvas 的画面，上传后派生一个新节点
async function exportPanoramaView() {
  if (panoramaExporting.value) return;
  panoramaExporting.value = true;
  try {
    const blob = await panoramaRef.value?.exportView();
    if (!blob) throw new Error("no blob");
    const old = current.value;
    const base = baseName(old?.name || "panorama");
    const name = `${base}_全景视角.png`;
    const item = await graph?.uploadAsset?.(blob, name);
    if (!item) throw new Error("upload failed");
    graph?.spawnDetachedNode?.(props.nodeId, [item]);
    toast(`已导出为节点：${name}`);
  } catch {
    toast.error("导出视角失败，请重试");
  } finally {
    panoramaExporting.value = false;
  }
}

function toggleGrade() {
  if (grading.value) {
    resetGrade();
    return;
  }
  // 对比视图看的是「原样」，先进调色就退出对比
  comparing.value = false;
  // 打开时清历史、恢复上次存的参数（从没存过就回默认直线）
  gradePast.value = [];
  gradeFuture.value = [];
  gradePick.value = false;
  gradePickReadout.value = "";
  gradeCompareHold.value = false;
  if (!loadGradeParams()) {
    gradeRestoring = true;
    const next = {};
    for (const key of CHANNEL_KEYS) next[key] = clonePoints(LINE_POINTS);
    gradeCurves.value = next;
    Object.assign(gradeAdjust, DEFAULT_ADJUST);
    gradeChannel.value = "rgb";
    gradeSettled = gradeSnapshot();
    nextTick(() => {
      gradeRestoring = false;
    });
  }
  grading.value = true;
}

function resetGrade() {
  grading.value = false;
  clearTimeout(gradeTimer);
  gradeTimer = 0;
  // 参数不再随面板关闭清零：已持久化到 localStorage，下次打开接着调
  gradePick.value = false;
  gradeCompareHold.value = false;
  clearGradedUrl();
}

function onAdjustUpdate(next) {
  Object.assign(gradeAdjust, next);
}

async function applyGrade() {
  const item = current.value;
  if (!item || item.kind !== "image" || gradeBusy.value) return;
  if (!gradeHasEffect.value) return;
  gradeBusy.value = true;
  try {
    const image = await loadImage(item.url);
    const canvas = applyGradeToCanvas(image, buildChannelLuts(gradeCurves.value), gradeAdjust);
    const blob = await canvasToBlob(canvas);
    const uploaded = await graph.uploadAsset(blob, `${baseName(item.name)}-grade.png`);
    if (uploaded) graph.replaceMediaItem(props.nodeId, props.index, uploaded);
    resetGrade();
  } catch (error) {
    console.warn("[Infinite-Canvas] 调色失败", error);
    toast.error("调色失败");
  } finally {
    gradeBusy.value = false;
  }
}

// ------------------------------------------------------------ 批量应用
// 把当前调色参数套到节点里的其他图片：勾选后逐张处理、逐张覆盖素材
const batchOpen = ref(false);
const batchSel = ref([]);
const batchOthers = computed(() =>
  props.media
    .map((item, i) => ({ item, i }))
    .filter((x) => x.item && x.item.kind === "image" && x.i !== props.index)
);

function toggleBatchItem(i) {
  const at = batchSel.value.indexOf(i);
  if (at >= 0) batchSel.value.splice(at, 1);
  else batchSel.value.push(i);
}

// 批量弹窗跟弹窗右下角对齐（fixed + Teleport 到 body，层叠原因见模板注释）
const batchStyle = computed(() => {
  const a = assetPanelEl.value?.getBoundingClientRect?.();
  if (!a) return { position: "fixed", right: "16px", bottom: "16px", zIndex: 1002 };
  return {
    position: "fixed",
    right: `${Math.max(8, window.innerWidth - a.right + 16)}px`,
    bottom: `${Math.max(8, window.innerHeight - a.bottom + 16)}px`,
    zIndex: 1002,
  };
});

async function applyBatch() {
  if (gradeBatchBusy.value || !batchSel.value.length) return;
  gradeBatchBusy.value = true;
  try {
    const luts = buildChannelLuts(gradeCurves.value);
    let done = 0;
    for (const i of [...batchSel.value]) {
      const item = props.media[i];
      if (!item || item.kind !== "image") continue;
      try {
        let image;
        try {
          image = await loadImage(item.url);
        } catch {
          image = await loadImage(item.url, { plain: true });
        }
        const canvas = applyGradeToCanvas(image, luts, gradeAdjust);
        const blob = await canvasToBlob(canvas);
        const uploaded = await graph.uploadAsset(blob, `${baseName(item.name)}-grade.png`);
        if (uploaded) {
          graph.replaceMediaItem(props.nodeId, i, uploaded);
          done += 1;
        }
      } catch (error) {
        console.warn("[Infinite-Canvas] 批量调色失败", item?.name, error);
      }
    }
    if (done) toast(`已把调色应用到 ${done} 张图`);
    else toast.error("批量调色失败");
    batchOpen.value = false;
    batchSel.value = [];
  } finally {
    gradeBatchBusy.value = false;
  }
}

// ------------------------------------------------------------ 吸管拾色
// PreviewPane 抛来的归一化坐标 → 取 1×1 样值 → 换算成当前通道的值，
// 在曲线 x=该值 处插一个控制点（y 取曲线现值，不擅自改变图，只是给个抓手）
function curveValueAt(list, v) {
  const samples = sampleCurve(list, 200);
  for (let i = 0; i < samples.length - 1; i += 1) {
    const a = samples[i];
    const b = samples[i + 1];
    if (v <= b.x || i === samples.length - 2) {
      const span = b.x - a.x || 1;
      const t = Math.min(1, Math.max(0, (v - a.x) / span));
      return a.y + (b.y - a.y) * t;
    }
  }
  return v;
}

async function onPickSample(pos) {
  const image = await ensureGradeSource();
  if (!image || !pos) return;
  const sx = Math.min(image.naturalWidth - 1, Math.max(0, Math.floor(pos.nx * image.naturalWidth)));
  const sy = Math.min(image.naturalHeight - 1, Math.max(0, Math.floor(pos.ny * image.naturalHeight)));
  let r = 0;
  let g = 0;
  let b = 0;
  try {
    const canvas = document.createElement("canvas");
    canvas.width = 1;
    canvas.height = 1;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(image, sx, sy, 1, 1, 0, 0, 1, 1);
    [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
  } catch {
    // 画布被污染（跨域图）时取不了样
    toast.error("取样失败：图片跨域被限制");
    return;
  }
  const ch = gradeChannel.value;
  const channelVal =
    ch === "r" ? r : ch === "g" ? g : ch === "b" ? b : Math.round((r * 77 + g * 150 + b * 29) / 256);
  gradePickReadout.value =
    `已拾取 R${r} G${g} B${b} · ` +
    (ch === "rgb" ? `亮度 ${Math.round(channelVal / 2.55)}` : `${ch.toUpperCase()} ${channelVal}`);
  const v = channelVal / 255;
  const list = clonePoints(gradeCurves.value[ch]);
  // 2% 内已有控制点就不重复加
  if (list.some((p) => Math.abs(p.x - v) < 0.02)) return;
  let insertAt = list.length;
  for (let i = 0; i < list.length; i += 1) {
    if (list[i].x > v) {
      insertAt = i;
      break;
    }
  }
  list.splice(insertAt, 0, { x: v, y: curveValueAt(list, v) });
  gradeCurves.value = { ...gradeCurves.value, [ch]: list };
}

// ------------------------------------------------------------ 调色快捷键
// 面板开着才生效：撤销/重做（Ctrl/Cmd+Z、Shift+Z、Ctrl+Y）、Esc 关面板、
// 按住 \ 看原图。方向键微调在 CurveEditor 内部处理
function onGradeKeyDown(event) {
  if (!grading.value || editing.value) return;
  const mod = event.metaKey || event.ctrlKey;
  const key = event.key.toLowerCase();
  if (mod && key === "z") {
    event.preventDefault();
    if (event.shiftKey) gradeRedo();
    else gradeUndo();
    return;
  }
  if (mod && key === "y") {
    event.preventDefault();
    gradeRedo();
    return;
  }
  if (event.key === "Escape") {
    event.preventDefault();
    resetGrade();
    return;
  }
  if (event.key === "\\" && !event.repeat) {
    event.preventDefault();
    gradeCompareHold.value = true;
  }
}

function onGradeKeyUp(event) {
  if (event.key === "\\") gradeCompareHold.value = false;
}

watch(grading, (on) => {
  if (on) {
    window.addEventListener("keydown", onGradeKeyDown, true);
    window.addEventListener("keyup", onGradeKeyUp, true);
  } else {
    window.removeEventListener("keydown", onGradeKeyDown, true);
    window.removeEventListener("keyup", onGradeKeyUp, true);
    gradeCompareHold.value = false;
  }
});

// 裁切 / 扩图：新图直接覆盖当前素材
async function onReplace(blob, filename) {
  try {
    const item = await graph.uploadAsset(blob, filename);
    if (item) graph.replaceMediaItem(props.nodeId, props.index, item);
    mode.value = "preview";
  } catch (error) {
    console.warn("[Infinite-Canvas] 覆盖素材失败", error);
  }
}

// 宫格分割：所有切片放进旁边新建的节点
async function onSplit(pieces) {
  const items = [];
  for (const piece of pieces) {
    const item = await graph.uploadAsset(piece.blob, piece.name);
    if (item) items.push(item);
  }
  if (items.length) graph.spawnDetachedNode(props.nodeId, items);
  closePanel();
}

// 宫格拼接：合成图放进旁边新建的节点
async function onMerge(blob, filename) {
  try {
    const item = await graph.uploadAsset(blob, filename);
    if (item) graph.spawnDetachedNode(props.nodeId, [item]);
    closePanel();
  } catch (error) {
    console.warn("[Infinite-Canvas] 拼接结果保存失败", error);
  }
}
</script>

<style scoped>
/* 扇形操作层：锚在节点上沿中心，隐藏时不占交互 */
.node-actions {
  position: absolute;
  left: 50%;
  /* 再往上让出节点名称那一行，底边与名字之间留约 5px */
  bottom: calc(100% + 18px);
  z-index: 25;
  width: 0;
  height: 0;
  pointer-events: none;
  opacity: 0;
  transform: translateY(8px);
  transition: opacity 0.16s ease, transform 0.16s ease;
}

.node-actions.is-open {
  opacity: 1;
  transform: none;
}

.node-actions.is-open .fan-btn {
  pointer-events: auto;
}

.fan-btn {
  position: absolute;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid var(--c-border-strong);
  border-radius: 50%;
  background: var(--c-surface-3);
  box-shadow: 0 6px 16px var(--c-shadow);
  color: var(--c-text);
  cursor: pointer;
  transition: color 0.14s ease, border-color 0.14s ease, background 0.14s ease;
}

.fan-btn:hover {
  border-color: var(--c-accent);
  background: var(--c-hover);
  color: var(--c-accent);
}

/* 可用按钮高亮：黄色描边 + 淡黄底；不可用按钮降透明度并禁用指针 */
.fan-btn.is-enabled {
  border-color: color-mix(in srgb, var(--c-accent) 75%, transparent);
  color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 10%, transparent);
}

.fan-btn.is-enabled:hover {
  border-color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 20%, transparent);
}

.fan-btn:disabled {
  opacity: 0.32;
  cursor: not-allowed;
  box-shadow: none;
}

.fan-btn:disabled:hover {
  border-color: var(--c-border-strong);
  background: var(--c-surface-3);
  color: var(--c-text);
}

/* 弹层 */
.asset-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--c-backdrop);
}

.asset-panel {
  position: relative;
  display: flex;
  flex-direction: column;
  width: min(1120px, 93vw);
  height: min(720px, 90vh);
  padding: 12px;
  border: 1px solid var(--c-border-strong);
  border-radius: 18px;
  background: var(--c-surface);
  box-shadow: 0 24px 60px var(--c-shadow);
}

/* 批量应用调色的勾选弹窗：fixed 贴弹窗右下角（inline style 定位），
   玻璃质感和工具条一致；z 1002 压过调色浮窗（1001）保证能点 */
.grade-batch {
  width: 260px;
  max-height: 320px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border: 1px solid var(--c-border-strong);
  border-radius: 12px;
  background: color-mix(in srgb, var(--c-surface-3) 88%, transparent);
  backdrop-filter: blur(16px) saturate(140%);
  -webkit-backdrop-filter: blur(16px) saturate(140%);
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
}

.grade-batch-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--c-text);
}

.grade-batch-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  overflow-y: auto;
  min-height: 0;
}

.grade-batch-item {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--c-muted);
  cursor: pointer;
}

.grade-batch-item input {
  accent-color: var(--accent-yellow, #ffd60a);
}

.grade-batch-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.grade-batch-empty {
  font-size: 12px;
  color: var(--c-muted);
}

.grade-batch-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}

.grade-batch-cancel,
.grade-batch-ok {
  height: 24px;
  padding: 0 10px;
  border: 1px solid var(--c-border-strong);
  border-radius: 6px;
  background: var(--c-surface);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
}

.grade-batch-ok {
  border-color: var(--accent-yellow, #ffd60a);
  color: var(--accent-yellow, #ffd60a);
}

.grade-batch-ok:disabled {
  opacity: 0.5;
  cursor: default;
}

.asset-close {
  position: absolute;
  top: 8px;
  right: 8px;
  z-index: 3;
  width: 28px;
  height: 28px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid var(--c-border-strong);
  border-radius: 50%;
  background: color-mix(in srgb, var(--c-surface) 86%, transparent);
  color: var(--c-text);
  cursor: pointer;
}

.asset-close:hover {
  color: var(--c-accent);
  border-color: var(--c-accent);
}

.asset-body {
  display: flex;
  flex: 1;
  min-height: 0;
  gap: 12px;
}

.asset-main {
  position: relative;
  order: 1;
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  overflow: hidden;
  border-radius: 12px;
  background: var(--c-surface-2);
}

/* 预览 + 顶部编辑工具栏（工具栏浮在预览上方，不占布局高度） */
.preview-shell {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
}



.edit-top {
  position: absolute;
  top: 8px;
  left: 8px;
  right: 8px;
  z-index: 4;
  padding: 8px 10px;
  border: 1px solid var(--c-border-strong);
  border-radius: 12px;
  background: color-mix(in srgb, var(--c-surface-3) 90%, transparent);
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.35);
  backdrop-filter: blur(8px);
}

.edit-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.edit-tools,
.edit-history {
  display: flex;
  gap: 6px;
}

.edit-tool {
  width: 60px;
  height: 28px;
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--c-surface);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
}

.edit-tool.is-active {
  border-color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 16%, transparent);
  color: var(--c-accent);
}

/*
  蒙板图层开关：标签 + switch，和工具按钮明显区分开 ——
  按钮表达「选哪个工具」，开关表达「在哪个图层上画」，两种控件不该长一样。
*/
.edit-layer {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 28px;
  padding: 0 9px;
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--c-surface);
  color: var(--c-muted);
  font-size: 12px;
  cursor: pointer;
  user-select: none;
  transition: border-color 0.16s ease, color 0.16s ease;
}

/* 开启状态只体现在 switch 本身（黄轨 + 滑块右移），外框不变色 */
.edit-layer.is-on {
  color: var(--c-text);
}

.edit-layer-text {
  white-space: nowrap;
}

/* 填充开关嵌在画笔按钮里：文字 + switch，按钮加宽放下 */
.edit-tool-brush {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  width: auto;
  padding: 0 8px;
}

.edit-switch {
  position: relative;
  display: inline-flex;
  align-items: center;
  width: 32px;
  height: 18px;
  cursor: pointer;
}

.edit-switch input {
  position: absolute;
  inset: 0;
  margin: 0;
  opacity: 0;
  cursor: pointer;
}

.edit-switch-track {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  width: 100%;
  height: 100%;
  padding: 0 2px;
  border: 1px solid var(--c-line);
  border-radius: 999px;
  background: var(--c-input-bg);
  transition: background 0.18s ease, border-color 0.18s ease;
}

.edit-switch-thumb {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--c-muted-2);
  transition: transform 0.18s ease, background 0.18s ease;
}

.edit-switch.is-on .edit-switch-track {
  border-color: var(--accent-yellow);
  background: var(--accent-yellow);
}

.edit-switch.is-on .edit-switch-thumb {
  transform: translateX(14px);
  background: var(--c-on-accent);
}

.edit-colors {
  display: flex;
  gap: 8px;
}

.edit-swatch {
  width: 20px;
  height: 20px;
  padding: 0;
  /* 未选中的色块外圈统一灰色：透明边框会让色块自身的颜色透到外圈，
     一排看过去每个颜色都自带一圈同色描边，很花 */
  border: 2px solid var(--c-border-strong);
  border-radius: 50%;
  box-shadow: inset 0 0 0 1px var(--c-border-strong);
  cursor: pointer;
}

.edit-swatch.is-active {
  border-color: var(--c-accent);
}

.edit-size {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1 1 180px;
  min-width: 150px;
  color: var(--c-muted);
  font-size: 12px;
}

.edit-size input[type="range"] {
  flex: 1;
  min-width: 0;
}

.edit-size-value {
  width: 42px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

/* 透明度滑块：和「大小」并排，但不抢宽度，避免把工具栏挤成两行 */
.edit-opacity {
  flex: 0 1 140px;
  min-width: 120px;
}

.edit-mini {
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--c-surface);
  color: var(--c-muted);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
}

.edit-mini:hover:not(:disabled) {
  color: var(--c-text);
  border-color: var(--c-accent);
}

.edit-mini:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.apply-btn {
  width: 100%;
  height: 32px;
  padding: 0 14px;
  border-radius: 8px;
  border: 1px solid var(--accent-yellow);
  background: var(--accent-yellow);
  color: var(--c-on-accent);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.apply-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.asset-empty {
  margin: auto;
  color: var(--c-muted);
  font-size: 13px;
}

/* 右侧控制列：图标 → 参数 → 应用（沉底） */
.asset-side {
  order: 2;
  flex: 0 0 128px;
  min-height: 0;
  /* 顶部留出关闭按钮的位置 */
  padding-top: 30px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.side-tools {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 0 0 auto;
}

.tool-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 5px 4px;
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--c-surface-3);
  color: var(--c-text);
  font-size: 10px;
  line-height: 1.2;
  cursor: pointer;
  transition: color 0.14s ease, border-color 0.14s ease, background 0.14s ease;
}

.tool-btn:hover:not(:disabled) {
  border-color: var(--c-accent);
  background: var(--c-hover);
  color: var(--c-accent);
}

.tool-btn.is-active {
  border-color: var(--c-accent);
  color: var(--c-accent);
}

.tool-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* 宫格子模式切换 */
.side-switch {
  flex: 0 0 auto;
  display: flex;
  gap: 3px;
  padding: 3px;
  border-radius: 8px;
  background: var(--c-surface-3);
}

.side-switch button {
  flex: 1;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--c-muted);
  font-size: 11px;
  cursor: pointer;
}

.side-switch button.is-active {
  background: var(--accent-yellow);
  color: var(--c-on-accent);
  font-weight: 600;
}

/* 参数控件容器：编辑器 Teleport 进来 */
.side-controls {
  flex: 0 1 auto;
  min-height: 0;
  max-height: 100%;
  margin-top: 6px;
  padding: 10px;
  border-radius: 10px;
  background: var(--c-surface-3);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.side-controls:empty {
  display: none;
}

.side-hint {
  color: var(--c-muted);
  font-size: 11px;
  line-height: 1.7;
}

/* 对比开关：放在预览工具列里 */
.side-compare {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  height: 34px;
  margin-top: 0;
  border: 1px solid color-mix(in srgb, var(--c-accent) 60%, transparent);
  border-radius: 8px;
  background: color-mix(in srgb, var(--c-accent) 8%, transparent);
  color: var(--c-accent);
  font-size: 12px;
  cursor: pointer;
}

.side-compare:hover,
.side-compare.is-active {
  border-color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 20%, transparent);
}

/* 应用按钮容器：编辑器 Teleport 进来，沉底 */
.side-apply {
  flex: 0 0 auto;
  margin-top: auto;
}

.side-apply.is-hidden {
  display: none;
}

/* 预览工具：全屏 + 截帧按钮，沉到工具栏底部 */
.side-extra {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* 绘制 / 全景 / 调色 一组：组内间距和下面各组一致 */
.side-edit-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* 镜像 + 全屏：和上面的绘制/全景/调色拉开距离 */
.side-mirror {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* 视频截帧导出：和上面的镜像/全屏拉开距离 */
.side-frames {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* 导出当前视角：和上面的比例框拉开距离（它是这个模式的主操作） */
.side-action.is-panorama-export {
  margin-top: 10px;
}

.side-action {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  height: 32px;
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--c-surface-2);
  color: var(--c-text);
  font-size: 12px;
  cursor: pointer;
}

/* 全景视窗比例下拉：照搬 CropEditor 的 .ratio-select 样式 */
.side-aspect {
  width: 100%;
}

.ratio-select {
  width: 100%;
  height: 28px;
  padding: 0 8px;
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--c-surface-3);
  color: var(--c-text);
  font-size: 12px;
  outline: none;
}

.side-action:hover:not(:disabled) {
  color: var(--c-accent);
  border-color: var(--c-accent);
}

.side-action:disabled {
  opacity: 0.5;
  cursor: default;
}

/* 镜像开关：正在预览的轴高亮，再点一次取消 */
.side-action.is-active {
  color: var(--c-accent);
  border-color: var(--c-accent);
  background: color-mix(in srgb, var(--c-accent) 14%, transparent);
}

/* 绘制中：按钮变成「退出绘制」，用危险色，和右侧其它动作区分开 */
.side-edit.is-active,
.side-edit.is-active:hover {
  color: var(--c-danger);
  border-color: color-mix(in srgb, var(--c-danger) 70%, transparent);
  background: color-mix(in srgb, var(--c-danger) 12%, transparent);
}

/* 全景中：按钮变成「退出全景」，同样用危险色 */
.side-panorama.is-active,
.side-panorama.is-active:hover {
  color: var(--c-danger);
  border-color: color-mix(in srgb, var(--c-danger) 70%, transparent);
  background: color-mix(in srgb, var(--c-danger) 12%, transparent);
}
</style>
