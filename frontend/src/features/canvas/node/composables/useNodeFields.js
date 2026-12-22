// 节点参数：工作流字段的加载与取值、媒体字段到素材文件的映射、LoRA / 边界框 / 随机数
// 这些特殊字段的读写。参数值存在节点自己的 data.params 里，没填过就落回工作流的默认值。
import { computed, ref, watch } from "vue";
import { resolutionSize } from "../../utils/bbox.js";
import { loadWorkflowFields } from "../../../../shared/useWorkflowFields.js";

// 素材字段的值来自节点素材，节点面板上不显示
const MEDIA_TYPES = new Set(["image", "image_list", "audio", "video"]);

export function useNodeFields({ props, graph, ownMedia, inputMedia, displaySrc }) {
  // 当前工作流暴露给画布的字段（定义在工作流配置里）
  const fields = ref([]);

  // 取某个工作流的字段定义，不改动当前节点状态（走共用缓存）
  async function fetchFields(name) {
    return loadWorkflowFields(name);
  }

  async function loadFields() {
    // 预览模式：字段来自外部传入的内存数据，接口里还是保存前的旧配置，别去拉
    if (props.fieldsOverride) return;
    fields.value = await fetchFields(props.data.workflow);
  }

  // 外部字段变化（工作流配置里勾选 / 改类型 / 改标签）立刻反映到面板上
  watch(
    () => props.fieldsOverride,
    (list) => {
      if (list) fields.value = list;
    },
    { immediate: true }
  );

  // 参数值存在节点自己的 data.params 里，没填过就落回工作流里的默认值
  function valueOf(field) {
    const value = props.data.params?.[field.nodeId]?.[field.key];
    return value === undefined ? field.default : value;
  }

  // record=false 用于执行前刷新随机数这类内部写入，不该占用撤销步骤
  function setValue(field, value, record = true) {
    if (record) graph?.captureUndo?.();
    const params = { ...(props.data.params || {}) };
    params[field.nodeId] = { ...(params[field.nodeId] || {}), [field.key]: value };
    props.data.params = params;
  }

  // 恢复默认：直接删掉节点自己存的这个值，让 valueOf 落回 field.default
  //（工作流定义里的当前值）。不能写成「渲染时用默认值」——那样只是看起来回去了，
  // 参数里还留着旧值，跑起来照样用旧的
  function resetValue(field) {
    graph?.captureUndo?.();
    const params = { ...(props.data.params || {}) };
    const group = { ...(params[field.nodeId] || {}) };
    delete group[field.key];
    if (Object.keys(group).length) params[field.nodeId] = group;
    else delete params[field.nodeId];
    props.data.params = params;
  }

  function toNumber(raw) {
    const num = Number(raw);
    return Number.isFinite(num) ? num : raw;
  }

  // 滑块圆钮位置：当前值换算成 0~1
  function ratioOf(field) {
    const value = Number(valueOf(field));
    const min = Number(field.min ?? 0);
    const max = Number(field.max ?? 100);
    if (!Number.isFinite(value) || !Number.isFinite(min) || !Number.isFinite(max) || max <= min) {
      return 0;
    }
    return Math.min(1, Math.max(0, (value - min) / (max - min)));
  }

  // 下拉框没配选项时，至少把当前值显示出来，避免看起来是空的
  function optionsOf(field) {
    if (field.options?.length) return field.options;
    const value = valueOf(field);
    return typeof value === "string" && value ? [value] : [];
  }

  // ComfyUI 的图片/音频输入用的是 "子目录/文件名" 这种相对路径
  function fileNameOf(ref) {
    if (!ref?.filename) return "";
    return ref.subfolder ? `${ref.subfolder}/${ref.filename}` : ref.filename;
  }

  // 素材顺序：上游在前，自身在后。
  // 预处理派发的分镜节点只认上游素材：自身媒体是产物，不能再当参考素材
  function mediaNames(kind) {
    const pool = props.data.fromPreprocess
      ? inputMedia.value
      : [...inputMedia.value, ...ownMedia.value];
    return pool
      .filter((item) => item.kind === kind && item.ref?.filename)
      // 带蒙板的图片用「原图 + 蒙板」合成出来的 RGBA 文件
      .map((item) => fileNameOf(item.masked?.ref || item.ref));
  }

  // 多 LoRA 字段单独占一块，不混在普通参数网格里
  const editableFields = computed(() =>
    fields.value.filter(
      (field) => !MEDIA_TYPES.has(field.type) && field.type !== "lora" && field.type !== "bbox"
    )
  );
  const loraFields = computed(() => fields.value.filter((field) => field.type === "lora"));
  const bboxFields = computed(() => fields.value.filter((field) => field.type === "bbox"));

  // LoRA 列表的展开状态：只影响显示，存在节点数据里随画布保存，刷新/重开面板后保持
  function loraOpenOf(field) {
    const map = props.data.loraOpen;
    return !!(map && map[field.id]);
  }

  // 整体替换对象，撤销快照才能拿到稳定的旧值
  function setLoraOpen(field, open) {
    props.data.loraOpen = { ...(props.data.loraOpen || {}), [field.id]: !!open };
  }

  // 提示词框常驻：优先用显式标记「主提示词」的文本字段，没标时退回第一个文本字段；
  // 都没有就只作占位输入。有多个多行文本时，靠位置猜很容易被拖拽排序带跑，所以给了显式标记
  const promptField = computed(() => {
    const texts = editableFields.value.filter(
      (field) => field.type === "textarea" || field.type === "text"
    );
    return texts.find((field) => field.primary) || texts[0] || null;
  });
  const promptDraft = ref("");

  function promptText() {
    return promptField.value ? valueOf(promptField.value) : promptDraft.value;
  }

  function writePrompt(text) {
    if (promptField.value) setValue(promptField.value, text);
    else promptDraft.value = text;
  }

  // 参数网格严格按字段定义里的顺序渲染。以前这里按类型重排（开关→下拉→其他→随机数），
  // 但那样工作流配置里排好的顺序一上画布就被打乱，而且用户没法自己调。
  // 现在顺序完全由「工作流配置右侧拖动参数」决定，这里只负责按顺序画出来
  const gridFields = computed(() =>
    editableFields.value.filter((field) => field.id !== promptField.value?.id)
  );

  // 随机数默认就是"每次运行刷新"，只有显式关掉才用固定值
  function isRandom(field) {
    return props.data.randomFields?.[field.id] !== false;
  }

  function randomInt(field) {
    const min = Number(field.min ?? 0);
    const max = Number(field.max ?? 4294967295);
    const lo = Number.isFinite(min) ? Math.max(0, Math.ceil(min)) : 0;
    const hi = Number.isFinite(max) && max >= lo ? Math.floor(max) : 4294967295;
    return lo + Math.floor(Math.random() * (hi - lo + 1));
  }

  // 点骰子：开启时输入框只读、每次运行前重新取值；关闭后沿用当前固定值
  function toggleRandom(field) {
    const flags = { ...(props.data.randomFields || {}) };
    if (isRandom(field)) {
      flags[field.id] = false;
    } else {
      delete flags[field.id];
      setValue(field, randomInt(field));
    }
    props.data.randomFields = flags;
  }

  function onRandomInput(field, event) {
    if (isRandom(field)) return;
    setValue(field, toNumber(event.target.value));
  }

  // 媒体字段没有可用素材时退回工作流里的默认值，避免给 ComfyUI 传空路径
  function defaultValueOf(field) {
    return field.default === undefined || field.default === null ? "" : field.default;
  }

  // 节点 id 形如 "46" / "500:13"，按数字段比较，避免 "100" 排在 "46" 前面
  function compareNodeId(a, b) {
    const parts = (value) =>
      String(value)
        .split(":")
        .map((part) => {
          const n = Number(part);
          return Number.isFinite(n) ? n : Number.MAX_SAFE_INTEGER;
        });
    const left = parts(a);
    const right = parts(b);
    for (let i = 0; i < Math.max(left.length, right.length); i += 1) {
      const diff = (left[i] ?? -1) - (right[i] ?? -1);
      if (diff) return diff;
    }
    return String(a).localeCompare(String(b));
  }

  // 单张媒体字段按节点编号升序领取素材：与 fields.json 的数组顺序无关，
  // 重新启用 / 修改某个字段都不会让它跑到别的位置
  function buildMediaRanks(list) {
    const ranks = new Map();
    ["image", "audio", "video"].forEach((type) => {
      list
        .filter((field) => field.type === type)
        .slice()
        .sort((a, b) => compareNodeId(a.nodeId, b.nodeId))
        .forEach((field, index) => {
          ranks.set(`${type}:${field.nodeId}:${field.key}`, index);
        });
    });
    return ranks;
  }

  // ------------------------------------------------------------ 边界框
  function bboxValue(field) {
    const value = valueOf(field);
    if (value && typeof value === "object" && Array.isArray(value.__value__)) return value;
    return { __value__: [] };
  }

  // 尺寸跟随分辨率选择器；节点面板上改比例 / 百万像素时立即重算
  function bboxSizeOf(field) {
    const size = field.size || {};
    const pick = (key) =>
      fields.value.find(
        (item) => String(item.nodeId) === String(size.nodeId) && item.key === key
      );
    if (!size.nodeId) {
      return {
        width: Number(size.width) || 1024,
        height: Number(size.height) || 1024,
      };
    }
    const ratioField = pick("aspect_ratio");
    const megapixelField = pick("megapixels");
    const multipleField = pick("multiple");
    const computed = resolutionSize(
      ratioField ? String(valueOf(ratioField)) : size.aspectRatio,
      Number(megapixelField ? valueOf(megapixelField) : size.megapixels ?? 1),
      Number(multipleField ? valueOf(multipleField) : size.multiple ?? 8)
    );
    return (
      computed || {
        width: Number(size.width) || 1024,
        height: Number(size.height) || 1024,
      }
    );
  }

  // 背景图与加载图像字段共用同一张素材：节点有多图时跟着它的索引走
  function bboxBackground(field) {
    const pool = (props.data.fromPreprocess
      ? inputMedia.value
      : [...inputMedia.value, ...ownMedia.value]
    ).filter((item) => item.kind === "image" && item.ref?.filename);
    if (!pool.length) return "";
    let rank = 0;
    const background = field.background;
    if (background) {
      const imageField = fields.value.find(
        (item) =>
          item.type === "image" &&
          String(item.nodeId) === String(background.nodeId) &&
          item.key === background.key
      );
      if (imageField) {
        const ranks = buildMediaRanks(fields.value);
        rank = Number.isInteger(imageField.mediaIndex)
          ? imageField.mediaIndex
          : ranks.get(`image:${imageField.nodeId}:${imageField.key}`) ?? 0;
      }
    }
    const item = pool[Math.min(rank, pool.length - 1)];
    return displaySrc(item) || item.url || "";
  }

  function saveBbox(field, boxes) {
    setValue(field, { __value__: boxes });
  }

  // 实际提交给工作流的值：媒体字段从节点素材解析，随机字段按模式生成。
  // ranks：该字段在同类型单张字段里的序号（按节点编号升序）；
  // 工作流配置里指定了 mediaIndex 时以指定为准，素材不够时重复最后一张
  function resolveValue(field, pools, ranks) {
    if (field.type === "image" || field.type === "audio" || field.type === "video") {
      const names = pools[field.type];
      if (!names.length) return defaultValueOf(field);
      const rank = Number.isInteger(field.mediaIndex)
        ? field.mediaIndex
        : ranks.get(`${field.type}:${field.nodeId}:${field.key}`) ?? 0;
      return names[Math.min(rank, names.length - 1)];
    }
    if (field.type === "image_list") {
      const names = pools.image;
      if (!names.length) return defaultValueOf(field);
      // ImagePicker 这类输入是 JSON 字符串（默认值 "[]"），数组型输入才直接给数组
      return typeof field.default === "string" ? JSON.stringify(names) : names;
    }
    if (field.type === "random" && isRandom(field)) {
      const value = randomInt(field);
      setValue(field, value, false);
      return value;
    }
    return valueOf(field);
  }

  return {
    fields,
    fetchFields,
    loadFields,
    valueOf,
    setValue,
    toNumber,
    ratioOf,
    optionsOf,
    fileNameOf,
    mediaNames,
    editableFields,
    loraFields,
    resetValue,
    bboxFields,
    loraOpenOf,
    setLoraOpen,
    promptField,
    promptDraft,
    promptText,
    writePrompt,
    gridFields,
    isRandom,
    randomInt,
    toggleRandom,
    onRandomInput,
    defaultValueOf,
    compareNodeId,
    buildMediaRanks,
    bboxValue,
    bboxSizeOf,
    bboxBackground,
    saveBbox,
    resolveValue,
  };
}
