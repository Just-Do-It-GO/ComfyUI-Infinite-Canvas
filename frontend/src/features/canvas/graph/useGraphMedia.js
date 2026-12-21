// 素材挂载与节点尺寸：图片 / 视频探测、按首屏素材定比例、拖入 / 追加 / 替换、
// 素材指纹同步与下游素材继承。
import { computed, nextTick, reactive, ref, watch } from "vue";
import {
  NODE_WIDTH, NODE_HEIGHT, NODE_GAP_Y, NODE_PADDING, MAX_NODE_H, CARD_WIDTH_RATIO,
  FIT_TOLERANCE_RATIO, FIT_TOLERANCE_MIN,
} from "./constants.js";
import { defaultWorkflow } from "./workflowCache.js";
import { mediaUrl, mediaThumbUrl, guessKind, newId, mediaKeyOf } from "./mediaUtils.js";

export function useGraphMedia({
  flow,
  nodes,
  edges,
  addNode,
  baseData,
  nextTitle,
  renameNode,
  runUpload,
  writeParams,
  filesToPlaceholders,
  nextNodeSeq,
  nextEdgeSeq,
  getLoading,
  isRestoring,
  captureUndo,
}) {
  // ------------------------------------------------------------ 节点自适应尺寸
  // 让「素材实际显示区域」（84% 宽度 × 内容区高度）严格等于素材宽高比：
  // 以节点当前宽度为基准算高度，高度落在 [225, 900] 之间；
  // 宽幅素材算出来低于最小高度时，反过来补足宽度，保证不裁切也不留黑边
  function measureImage(url) {
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => resolve({ w: img.naturalWidth, h: img.naturalHeight });
      img.onerror = () => resolve(null);
      img.src = url;
    });
  }

  // 视频拿不到封面时，直接读视频元数据取比例
  function measureVideo(url) {
    return new Promise((resolve) => {
      const video = document.createElement("video");
      video.preload = "metadata";
      video.muted = true;
      video.onloadedmetadata = () =>
        resolve(video.videoWidth && video.videoHeight ? { w: video.videoWidth, h: video.videoHeight } : null);
      video.onerror = () => resolve(null);
      video.src = url;
    });
  }

  // 按比例把节点调整到素材宽高比；已经是这个比例就不动（容忍 2%）
  function applyNodeRatio(nodeId, w, h) {
    if (!w || !h) return false;
    // 素材加载期间节点可能已被删除；时间线 / 预处理 / 文本节点有自己的布局，不能被素材比例改尺寸
    const node = flow.findNode(nodeId);
    if (!node || node.type !== "workflow") return false;

    const ratio = h / w;
    let width = Math.max(NODE_WIDTH, Number(node.data.w) || NODE_WIDTH);
    // 卡片宽度只有内容区的 84%，按这个宽度算高度才能保证卡片区域正好是素材比例
    let height = Math.round(NODE_PADDING + (width - NODE_PADDING) * CARD_WIDTH_RATIO * ratio);

    if (height > MAX_NODE_H) {
      // 超长竖图 / 竖屏视频：高度封顶，宽度保持不缩
      height = MAX_NODE_H;
    } else if (height < NODE_HEIGHT) {
      // 宽幅素材：保持最小高度，反过来补足宽度
      height = NODE_HEIGHT;
      width = Math.round((height - NODE_PADDING) / (CARD_WIDTH_RATIO * ratio) + NODE_PADDING);
    }

    const nextWidth = Math.max(NODE_WIDTH, width);
    const curWidth = Number(node.data.w) || NODE_WIDTH;
    const curHeight = Number(node.data.h) || NODE_HEIGHT;
    const widthTolerance = Math.max(FIT_TOLERANCE_MIN, curWidth * FIT_TOLERANCE_RATIO);
    const heightTolerance = Math.max(FIT_TOLERANCE_MIN, curHeight * FIT_TOLERANCE_RATIO);
    if (Math.abs(nextWidth - curWidth) <= widthTolerance && Math.abs(height - curHeight) <= heightTolerance) {
      return false;
    }

    node.data.w = nextWidth;
    node.data.h = height;
    return true;
  }

  // 新建 / 首次拿到素材时按第一张（图片或视频）的比例撑开节点
  async function fitNodeToFirstMedia(nodeId, items) {
    const first = (items || []).find(
      (item) => item && (item.kind === "image" || item.kind === "video") && (item.thumbUrl || item.url)
    );
    if (!first) return false;
    // 缩略图（webp 封面）保留原比例，视频也优先用它量
    let size = await measureImage(first.thumbUrl || first.url);
    if (!size) {
      // 封面还没生成 / 生成失败：图片退回原图，视频读元数据
      size = first.kind === "video" ? await measureVideo(first.url || "") : await measureImage(first.url || "");
    }
    if (!size) return false;
    return applyNodeRatio(nodeId, size.w, size.h);
  }


  // 一次拖入的多个文件放进同一个节点，节点内用堆叠卡片切换
  // 先把本地占位塞进节点（立刻可见），上传在后台跑，卡片上显示进度
  function addMediaNode(position, files) {
    const media = filesToPlaceholders(files);
    if (!media.length) return null;

    captureUndo();
    const id = String(nextNodeSeq());
    nodes.value = [
      ...nodes.value,
      {
        id,
        type: "workflow",
        position: {
          x: Math.round(position.x - NODE_WIDTH / 2),
          y: Math.round(position.y - NODE_HEIGHT / 2),
        },
        data: {
          ...baseData(`${id}`),
          title: media[0]?.name || "节点",
          autoTitle: false,
          media,
          index: 0,
        },
      },
    ];
    // 从 nodes 里取回来的是响应式代理，状态更新才会触发渲染
    nodes.value
      .find((node) => node.id === id)
      ?.data.media.forEach((item) => runUpload(item).catch(() => {}));
    // 拖入多张时以第一张的宽高比撑开节点，避免竖图显示不全
    fitNodeToFirstMedia(id, media);
    return id;
  }

  // 同名素材只保留一份：后加入的重复文件直接忽略
  function uniqueByName(existing, items) {
    const names = new Set((existing || []).map((item) => item.name));
    return (items || []).filter((item) => {
      if (!item || names.has(item.name)) return false;
      names.add(item.name);
      return true;
    });
  }

  // 往已有节点上继续追加素材（同样先放本地占位，后台补传）
  function appendMedia(nodeId, files) {
    // 和 renameNode 一样必须走 store：addNode() 刚建好的节点还在 flow 里，
    // nodes.value 要等下一个 tick 才同步，查这里会「节点不见了」
    const node = flow.findNode(nodeId) || nodes.value.find((item) => item.id === nodeId);
    if (!node) return false;
    // 预处理节点：素材先落到总素材区，由用户手动拖进分镜
    if (node.type === "preprocess") {
      const items = uniqueByName(node.data.pool, filesToPlaceholders(files));
      if (!items.length) return false;
      captureUndo();
      node.data.pool = [...(node.data.pool || []), ...items];
      items.forEach((item) => runUpload(item).catch(() => {}));
      return true;
    }
    const items = filesToPlaceholders(files);
    if (!items.length) return false;
    captureUndo();
    const media = node.data.media || [];
    const wasEmpty = !media.length;
    node.data.media = [...media, ...items];
    if (wasEmpty) node.data.index = 0;
    node.data.media.slice(media.length).forEach((item) => runUpload(item).catch(() => {}));
    // 只有在节点本来是空的时候才按这批素材的第一次比例定尺寸
    if (wasEmpty) fitNodeToFirstMedia(nodeId, items);
    return true;
  }

  // 清空 / 替换节点自身的素材：重新运行前丢弃旧产物用。
  // 和 writeParams 一样要写两份（store 与 v-model），否则快照和面板看到的是旧素材
  function setNodeMedia(nodeId, items) {
    const node = flow.findNode(nodeId) || nodes.value.find((item) => item.id === nodeId);
    if (!node) return false;
    const next = Array.isArray(items) ? items : [];
    node.data.media = next;
    node.data.index = 0;
    const model = nodes.value.find((item) => item.id === nodeId);
    if (model && model !== node) {
      model.data.media = next;
      model.data.index = 0;
    }
    return true;
  }

  // 直接把已构造好的媒体项追加到节点（执行产物走这里，不再经过上传）
  function appendItems(nodeId, items) {
    if (!items || !items.length) return false;

    // 同 appendMedia：刚 addNode 出来的节点只在 flow 的 store 里，nodes.value 还没同步
    const node = flow.findNode(nodeId) || nodes.value.find((item) => item.id === nodeId);
    if (!node) return false;
    if (node.type === "preprocess") {
      const added = uniqueByName(node.data.pool, items);
      if (!added.length) return false;
      node.data.pool = [...(node.data.pool || []), ...added];
      return true;
    }
    const media = node.data.media || [];
    const wasEmpty = !media.length;
    node.data.media = [...media, ...items];
    if (wasEmpty) node.data.index = 0;
    // 空节点落首个产物时按它的比例定尺寸；已有素材时保持原有比例不变
    if (wasEmpty) fitNodeToFirstMedia(nodeId, items);
    return true;
  }

  // 把已构造好的媒体项直接放进预处理节点的某个分镜（Shift 拖手势力走这里）；
  // 和拖文件进分镜保持一致：分镜内同名不重复，同时往暂存池补一份方便复用
  function appendItemsToShot(preprocessId, shotId, items) {
    if (!items || !items.length) return false;
    const node = flow.findNode(preprocessId) || nodes.value.find((item) => item.id === preprocessId);
    if (!node || node.type !== "preprocess") return false;
    const shot = (node.data.shots || []).find((item) => item.id === shotId);
    if (!shot) return false;
    const added = uniqueByName(shot.media, items);
    if (!added.length) return false;
    const poolAdds = uniqueByName(node.data.pool, added);
    node.data.pool = [...(node.data.pool || []), ...poolAdds];
    node.data.shots = (node.data.shots || []).map((entry) =>
      entry.id === shotId
        ? { ...entry, media: [...(entry.media || []), ...added], locked: false }
        : entry
    );
    return true;
  }

  // 把系统文件直接拖进预处理节点的某个分镜：先放本地占位卡片，再后台上传；
  // 同名文件不重复加，同时往暂存池补一份，方便复用
  function appendFilesToShot(preprocessId, shotId, files) {
    const node = nodes.value.find((item) => item.id === preprocessId);
    if (!node || node.type !== "preprocess") return false;
    const shot = (node.data.shots || []).find((item) => item.id === shotId);
    if (!shot) return false;
    const items = uniqueByName(shot.media, filesToPlaceholders(files));
    if (!items.length) return false;
    const poolAdds = uniqueByName(node.data.pool, items);
    captureUndo();
    node.data.pool = [...(node.data.pool || []), ...poolAdds];
    node.data.shots = (node.data.shots || []).map((entry) =>
      entry.id === shotId
        ? { ...entry, media: [...(entry.media || []), ...items], locked: false }
        : entry
    );
    items.forEach((item) => runUpload(item).catch(() => {}));
    return true;
  }

  // 从 (x, y) 开始往下找一块没被占用的空位：命中已有节点就整块往下挪一行，
  // skipId 用于跳过发起这次排布的那个节点本身
  function placeClearBelow(x, y, width, height, skipId = null) {
    const hit = (node) => {
      if (node.id === skipId) return false;
      const w = Math.max(NODE_WIDTH, Number(node.data?.w) || NODE_WIDTH);
      const h = Math.max(NODE_HEIGHT, Number(node.data?.h) || NODE_HEIGHT);
      const nx = Number(node.position?.x) || 0;
      const ny = Number(node.position?.y) || 0;
      return x < nx + w && nx < x + width && y < ny + h && ny < y + height;
    };
    // 用 store 里的节点做占用检测：addNode() 刚建好的节点还在 store 里，
    // nodes.value 要等下一个 tick 才同步，否则连着建两个会算成同一块空位
    const occupied = flow.getNodes.value || nodes.value;
    for (let guard = 0; guard < 200 && occupied.some(hit); guard += 1) {
      y += height + NODE_GAP_Y;
    }
    return y;
  }

  // 当前视窗的中心点（flow 坐标）。
  // 注意：flow.viewportRef 指向的是 .vue-flow__viewport（被 translate/scale 改过的
  // 内容层），它的 rect 会随内容大小变化，不能拿来当「可见区域」。
  // 这里用 Vue Flow 自己量出来的容器尺寸 + 外层容器原点，再扣掉左侧浮层（对话面板）占的宽度。
  function viewportCenter() {
    let outerRect = null;
    try {
      const el = flow.viewportRef?.value || flow.viewportRef;
      outerRect = el?.closest?.(".vue-flow")?.getBoundingClientRect() || null;
    } catch {
      outerRect = null;
    }
    const dims = flow.dimensions?.value || {};
    const originLeft = outerRect?.left || 0;
    const originTop = outerRect?.top || 0;
    const width = dims.width || outerRect?.width || window.innerWidth;
    const height = dims.height || outerRect?.height || window.innerHeight;

    // 对话面板是浮在画布上的：把被它盖住的左边一条排除，取真正看得见的那块的中心
    let left = originLeft;
    let visible = width;
    try {
      const panel = document.querySelector(".agent-panel");
      if (panel) {
        const pr = panel.getBoundingClientRect();
        const covered = pr.right - originLeft;
        if (covered > 0 && covered < width) {
          left = originLeft + covered;
          visible = width - covered;
        }
      }
    } catch {
      /* 面板取不到就按整块算 */
    }

    return flow.screenToFlowCoordinate({
      x: left + visible / 2,
      y: originTop + height / 2,
    });
  }

  // 在「当前视窗」里给新节点找一块空位：先试视窗中心，中间被占了就往右挪，
  // 右边一排也满了再往下挪一行。返回 addNode() 需要的位置（中心偏上）。
  function slotInView(width = NODE_WIDTH, height = NODE_HEIGHT) {
    const center = viewportCenter();
    const left = Math.round(center.x - width / 2);
    const top = Math.round(center.y - height / 2);
    const occupied = flow.getNodes.value || nodes.value;
    const taken = (x, y) =>
      occupied.some((node) => {
        const w = Math.max(NODE_WIDTH, Number(node.data?.w) || NODE_WIDTH);
        const h = Math.max(NODE_HEIGHT, Number(node.data?.h) || NODE_HEIGHT);
        const nx = Number(node.position?.x) || 0;
        const ny = Number(node.position?.y) || 0;
        return x < nx + w && nx < x + width && y < ny + h && ny < y + height;
      });
    const stepX = width + NODE_GAP_Y;
    const stepY = height + NODE_GAP_Y;
    for (let row = 0; row < 8; row += 1) {
      for (let col = 0; col < 6; col += 1) {
        const x = Math.round(left + col * stepX);
        const y = Math.round(top + row * stepY);
        if (!taken(x, y)) return { x: x + Math.round(width / 2), y: y + 36 };
      }
    }
    return { x: left + Math.round(width / 2), y: top + 36 };
  }

  // 下游节点的落位：第一个紧贴源节点右侧，之后在同一列里往下排开。
  // 横向一直排会把画布拉成一条长龙，纵向一列更像"同一个节点的多次产出"。
  // 依然做占用检测，避免压住放大过的上游节点或已有节点
  function placeChildOf(source) {
    const gap = NODE_WIDTH / 2;
    const sourceW = Math.max(NODE_WIDTH, Number(source.data?.w) || NODE_WIDTH);
    const x = Math.round(source.position.x + sourceW + gap);
    const y = placeClearBelow(x, Math.round(source.position.y), NODE_WIDTH, NODE_HEIGHT, source.id);
    return { x, y };
  }

  // 以当前节点为输入派生一个下游节点（右侧一列，自动向下排开）：自动连线 + 继承自身媒体
  // items 为新节点自身的首批素材（运行产物）
  // options.inherit = false 时不把上游媒体塞进 inputMedia（时间线导出产物走这里）
  function spawnChildNode(sourceId, items = [], options = {}) {
    const source = nodes.value.find((item) => item.id === sourceId);
    if (!source) return null;

    // 继承的素材在创建时就带上，避免新建后再改 data 被 v-model 同步覆盖
    const inherited =
      options.inherit === false
        ? []
        : (source.data.media || []).map((item) => ({ ...item, sourceId }));
    const slot = placeChildOf(source);

    const id = String(nextNodeSeq());
    nodes.value = [
      ...nodes.value,
      {
        id,
        type: "workflow",
        position: slot,
        data: {
          ...baseData(`${id}`),
          // 带产物派生时直接用产物文件名；空节点按「节点n」
          title: items.length ? items[0].name || "节点" : nextTitle("节点"),
          autoTitle: !items.length,
          // 生成参数沿用上游节点
          params: JSON.parse(JSON.stringify(source.data.params || {})),
          randomFields: JSON.parse(JSON.stringify(source.data.randomFields || {})),
          workflow: source.data.workflow || defaultWorkflow(),
          media: items,
          index: 0,
          inputMedia: inherited,
        },
      },
    ];

    addEdge(sourceId, null, id, null);
    if (items.length) fitNodeToFirstMedia(id, items);
    return id;
  }

  // 从屏幕坐标拖入文件：转画布坐标后建节点
  async function importMedia(clientX, clientY, files) {
    return addMediaNode(
      flow.screenToFlowCoordinate({ x: clientX, y: clientY }),
      files
    );
  }

  function addEdge(source, sourceHandle, target, targetHandle) {
    const edgeId = String(nextEdgeSeq());
    edges.value = [
      ...edges.value,
      {
        id: `e${edgeId}`,
        type: "canvas",
        source,
        sourceHandle: sourceHandle || null,
        target,
        targetHandle: targetHandle || null,
      },
    ];
  }

  // 节点输出给下游时只带自身媒体（不含它自己的上游输入）
  function inheritMedia(sourceId, targetId) {
    const source = flow.findNode(sourceId);
    const target = flow.findNode(targetId);
    if (!source || !target) return;

    const own = source.data.media || [];
    if (!own.length) return;

    const existing = target.data.inputMedia || [];
    const seen = new Set(existing.map((item) => item.id));
    const added = [];
    for (const item of own) {
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      // sourceId 用于断开连线时精确回收
      added.push({ ...item, sourceId });
    }
    if (!added.length) return;

    target.data.inputMedia = [...existing, ...added];
  }

  // 断开连线后，把这条上游贡献的媒体从下游移除
  function dropInputMedia(targetId, sourceId) {
    if (edges.value.some((edge) => edge.target === targetId && edge.source === sourceId)) {
      return;
    }
    const node = nodes.value.find((item) => item.id === targetId);
    if (!node) return;

    const list = node.data.inputMedia || [];
    const kept = list.filter((item) => item.sourceId !== sourceId);
    if (kept.length !== list.length) node.data.inputMedia = kept;
  }

  // 上游跑完、产物落定时，把新产物同步给所有下游。
  //
  // 为什么必须有这一步：inheritMedia 是在**建线那一刻**把上游已有的素材
  // 复制到下游的 inputMedia。但 canvas_ops / agent 搭链的典型顺序是
  // 「先建节点 → 连线 → 最后才 run」，建线时上游还没产物、media 是空的，
  // inheritMedia 直接 return（见上面 `if (!own.length) return`）。
  // 等上游几十秒到几分钟跑完、产物回填到它自己身上时，没有任何机制再通知下游——
  // 于是画布上有线、下游的输入素材却是空的，跑起来拿空输入出废片。
  // 2026-12-21 真实翻车：四视图 → 视频段1/段2 的链就是这么断的。
  //
  // 只在「上游有了新产物」时补一次，不重复追加（按 id 去重）。
  function syncMediaToDownstream(sourceId) {
    const source = flow.findNode(sourceId) || nodes.value.find((item) => item.id === sourceId);
    if (!source) return 0;
    const own = source.data.media || [];
    if (!own.length) return 0;
    const targets = (edges.value || []).filter((edge) => edge.source === sourceId);
    if (!targets.length) return 0;
    const seenDown = new Set();
    let synced = 0;
    for (const edge of targets) {
      if (seenDown.has(edge.target)) continue;
      seenDown.add(edge.target);
      const target = flow.findNode(edge.target) || nodes.value.find((item) => item.id === edge.target);
      if (!target) continue;
      const existing = target.data.inputMedia || [];
      const seen = new Set(existing.map((item) => item.id));
      const added = [];
      for (const item of own) {
        if (seen.has(item.id)) continue;
        seen.add(item.id);
        added.push({ ...item, sourceId });
      }
      if (!added.length) continue;
      target.data.inputMedia = [...existing, ...added];
      synced += 1;
    }
    return synced;
  }

  // 监听连线被删除（手动删除校验，节点删除也会触发）。
  // 不能用 deep watch：拖动节点时 Vue Flow 每帧都在改连线的 sourceX/sourceY，
  // deep 会把全部连线深遍历一遍；只比较 id 拼接出的签名即可
  const edgeEnds = new Map();
  const edgeSignature = computed(() => edges.value.map((edge) => edge.id).join(","));
  watch(edgeSignature, () => {
    const alive = new Set();
    for (const edge of edges.value) {
      alive.add(edge.id);
      edgeEnds.set(edge.id, { source: edge.source, target: edge.target });
    }
    for (const [id, ends] of [...edgeEnds]) {
      if (alive.has(id)) continue;
      edgeEnds.delete(id);
      if (getLoading() || isRestoring()) continue;
      dropInputMedia(ends.target, ends.source);
    }
  });

  // 上游自身媒体被重排/删除/追加后，同步给所有直接下游
  function syncDownstream(sourceId) {
    const source = nodes.value.find((item) => item.id === sourceId);
    if (!source) return;

    const own = (source.data.media || []).map((item) => ({ ...item, sourceId }));
    const targets = new Set(
      edges.value.filter((edge) => edge.source === sourceId).map((edge) => edge.target)
    );

    for (const targetId of targets) {
      const target = nodes.value.find((item) => item.id === targetId);
      if (!target) continue;

      // 用最新自身媒体替换该来源原来占的那一段，其他来源的位置保持不变
      const kept = [];
      let at = -1;
      for (const item of target.data.inputMedia || []) {
        if (item.sourceId === sourceId) {
          if (at === -1) at = kept.length;
          continue;
        }
        kept.push(item);
      }
      if (at === -1) at = kept.length;

      target.data.inputMedia = [...kept.slice(0, at), ...own, ...kept.slice(at)];
    }
  }

  // 自身媒体的 id 序列快照：序列一变就说明被重排/删除/追加，通知下游
  const mediaKeys = new Map();

  function snapshotMediaKeys() {
    mediaKeys.clear();
    for (const node of nodes.value) {
      mediaKeys.set(node.id, mediaKeyOf(node));
    }
  }

  // 只比较素材指纹：拖拽时节点 position 每帧都在变，
  // deep watch 会把所有节点的 data（素材、参数）整体深遍历一遍
  const mediaSignature = computed(() => {
    return nodes.value
      .map((node) => `${node.id}:${mediaKeyOf(node)}`)
      .join("|");
  });
  watch(mediaSignature, () => {
    if (getLoading() || isRestoring()) return;
    const alive = new Set();
    for (const node of nodes.value) {
      alive.add(node.id);
      const key = mediaKeyOf(node);
      const prev = mediaKeys.get(node.id);
      mediaKeys.set(node.id, key);
      if (prev !== undefined && prev !== key) syncDownstream(node.id);
    }

    // 节点被删掉后清掉快照
    for (const id of [...mediaKeys.keys()]) {
      if (!alive.has(id)) mediaKeys.delete(id);
    }
  });

  return {
    addEdge, appendFilesToShot, appendItems, appendItemsToShot, appendMedia, applyNodeRatio, fitNodeToFirstMedia,
    importMedia, inheritMedia, syncMediaToDownstream, measureImage, measureVideo, placeClearBelow, setNodeMedia,
    slotInView, snapshotMediaKeys, spawnChildNode,
  };
}
