// 曲线调色共用工具：控制点 → 单调三次插值 → 256 级 LUT → 应用到画布。
//
// 曲线模型和 PS「曲线」一致：x 是输入亮度（0=黑，1=白），y 是输出亮度，
// 两端固定 (0, ·) 和 (1, ·)。插值用 Fritsch–Carlson 单调三次 Hermite，
// 保证曲线不会回折 —— 调色输出必须随输入单调，否则会出现色彩反转和色带。

// 默认/重置用的恒等直线
export const LINE_POINTS = [
  { x: 0, y: 0 },
  { x: 1, y: 1 },
];

export function clonePoints(points) {
  return (points || []).map((p) => ({ x: p.x, y: p.y }));
}

// 按 x 排序并夹紧到 [0,1]，去重同 x 的点（保留先出现的）
function normalize(points) {
  const sorted = clonePoints(points || [])
    .map((p) => ({
      x: Math.min(1, Math.max(0, Number(p.x) || 0)),
      y: Math.min(1, Math.max(0, Number(p.y) || 0)),
    }))
    .sort((a, b) => a.x - b.x);
  const result = [];
  for (const p of sorted) {
    const last = result[result.length - 1];
    if (last && Math.abs(last.x - p.x) < 1e-6) continue;
    result.push(p);
  }
  // 端点必须钉在 x=0 / x=1，和 PS 一样只能上下拖
  if (!result.length) return clonePoints(LINE_POINTS);
  result[0].x = 0;
  result[result.length - 1].x = 1;
  return result;
}

// Fritsch–Carlson 单调三次插值：返回求值函数 f(x) -> y
function makeInterpolator(pts) {
  const n = pts.length;
  if (n === 1) return () => pts[0].y;
  const delta = [];
  for (let i = 0; i < n - 1; i += 1) {
    const h = pts[i + 1].x - pts[i].x;
    delta.push(h > 0 ? (pts[i + 1].y - pts[i].y) / h : 0);
  }
  const m = new Array(n);
  m[0] = delta[0];
  m[n - 1] = delta[n - 2];
  for (let i = 1; i < n - 1; i += 1) {
    // 相邻两段斜率异号说明这里是局部极值，切线压平
    m[i] = delta[i - 1] * delta[i] <= 0 ? 0 : (delta[i - 1] + delta[i]) / 2;
  }
  // FC 限制器：切线过大时压回，保住单调性
  for (let i = 0; i < n - 1; i += 1) {
    if (delta[i] === 0) {
      m[i] = 0;
      m[i + 1] = 0;
    } else {
      const a = m[i] / delta[i];
      const b = m[i + 1] / delta[i];
      if (a > 3) m[i] = 3 * delta[i];
      if (b > 3) m[i + 1] = 3 * delta[i];
    }
  }

  return function evaluate(x) {
    const value = Math.min(1, Math.max(0, Number(x) || 0));
    // 线性扫描找所在段（点数很少，256 次采样完全够快）
    let i = 0;
    while (i < n - 2 && value > pts[i + 1].x) i += 1;
    const x0 = pts[i].x;
    const h = pts[i + 1].x - x0;
    if (h <= 0) return pts[i + 1].y;
    const t = (value - x0) / h;
    const t2 = t * t;
    const t3 = t2 * t;
    const h00 = 2 * t3 - 3 * t2 + 1;
    const h10 = t3 - 2 * t2 + t;
    const h01 = -2 * t3 + 3 * t2;
    const h11 = t3 - t2;
    return (
      h00 * pts[i].y +
      h10 * h * m[i] +
      h01 * pts[i + 1].y +
      h11 * h * m[i + 1]
    );
  };
}

// 控制点 → 256 级查找表：lut[输入值] = 输出值（0-255）
export function buildLut(points) {
  const evaluate = makeInterpolator(normalize(points));
  const lut = new Uint8ClampedArray(256);
  for (let v = 0; v < 256; v += 1) {
    lut[v] = Math.round(evaluate(v / 255) * 255);
  }
  return lut;
}

// 通道键：rgb 复合 + 单通道 R/G/B
export const CHANNEL_KEYS = ["rgb", "r", "g", "b"];

// 四通道曲线 → 四张 LUT。缺省/直线通道给恒等表，像素 pass 里可以直接套
export function identityLut() {
  const lut = new Uint8ClampedArray(256);
  for (let v = 0; v < 256; v += 1) lut[v] = v;
  return lut;
}

export function buildChannelLuts(curves) {
  const c = curves || {};
  return {
    rgb: c.rgb ? buildLut(c.rgb) : identityLut(),
    r: c.r ? buildLut(c.r) : identityLut(),
    g: c.g ? buildLut(c.g) : identityLut(),
    b: c.b ? buildLut(c.b) : identityLut(),
  };
}

// 曲线预设：和 PS 曲线对话框的预设排一个意思，一点就换一条常用形状。
// points 给复合 RGB 曲线；adjust 可选（比如褪色带一点降饱和）
// 「清回直线」不占预设位：头部「重置」按钮一键还原全部，Ctrl+Z 也能撤。
export const CURVE_PRESETS = [
  {
    key: "contrast-mid",
    name: "中对比",
    points: [
      { x: 0, y: 0 },
      { x: 0.25, y: 0.21 },
      { x: 0.75, y: 0.79 },
      { x: 1, y: 1 },
    ],
  },
  {
    key: "contrast-hard",
    name: "强对比",
    points: [
      { x: 0, y: 0 },
      { x: 0.3, y: 0.19 },
      { x: 0.7, y: 0.81 },
      { x: 1, y: 1 },
    ],
  },
  {
    key: "film-fade",
    name: "胶片褪色",
    points: [
      { x: 0, y: 0.07 },
      { x: 0.5, y: 0.53 },
      { x: 1, y: 0.93 },
    ],
    adjust: { saturation: -22 },
  },
  {
    key: "bright-air",
    name: "通透提亮",
    points: [
      { x: 0, y: 0 },
      { x: 0.35, y: 0.43 },
      { x: 1, y: 1 },
    ],
    adjust: { brightness: 8 },
  },
];

// 沿曲线均匀采样，给 SVG 画路径用。返回 x 升序的 {x, y}（0-1）
export function sampleCurve(points, count = 160) {
  const evaluate = makeInterpolator(normalize(points));
  const samples = [];
  const steps = Math.max(2, count);
  for (let i = 0; i <= steps; i += 1) {
    const x = i / steps;
    samples.push({ x, y: Math.min(1, Math.max(0, evaluate(x))) });
  }
  return samples;
}

// SVG 路径（0-100 视口，y 轴翻转：曲线值越大画得越靠上，和 PS 一致）
export function curvePathD(points, size = 100) {
  const samples = sampleCurve(points, 160);
  return samples
    .map((p, i) => `${i === 0 ? "M" : "L"}${(p.x * size).toFixed(2)} ${((1 - p.y) * size).toFixed(2)}`)
    .join(" ");
}

// 是否是直线（没调色）：所有点都贴在对角线上
export function isIdentityCurve(points) {
  const list = points || [];
  if (list.length < 2) return true;
  return list.every((p) => Math.abs(p.y - p.x) <= 0.005);
}

// 直方图（256 档 × 4 层）：luma 复合 + R/G/B 单通道，给曲线面板当背景用。
// 和 PS 曲线对话框背后那层灰山一个意思：看明暗分布再决定曲线怎么拉；
// 切到单通道页签时画对应通道的分布。
export function buildHistogram(image) {
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth || image.width;
  canvas.height = image.naturalHeight || image.height;
  const context = canvas.getContext("2d");
  context.drawImage(image, 0, 0);
  const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
  const luma = new Uint32Array(256);
  const r = new Uint32Array(256);
  const g = new Uint32Array(256);
  const b = new Uint32Array(256);
  for (let i = 0; i < data.length; i += 4) {
    const rv = data[i];
    const gv = data[i + 1];
    const bv = data[i + 2];
    // 77+150+29 = 256，右移 8 位就是归一化 luma
    luma[(rv * 77 + gv * 150 + bv * 29) >> 8] += 1;
    r[rv] += 1;
    g[gv] += 1;
    b[bv] += 1;
  }
  return { luma, r, g, b };
}

// 滑杆参数默认值：强度 0-100 控制「调色结果」和原图的混合比例
export const DEFAULT_ADJUST = {
  brightness: 0,
  contrast: 0,
  saturation: 0,
  hue: 0,
  temperature: 0,
  strength: 100,
};

// 除强度外是否还有任何滑杆动了：全没动时强度 meaningless，不用重算
export function hasAdjustEffect(adjust) {
  if (!adjust) return false;
  return (
    adjust.brightness !== 0 ||
    adjust.contrast !== 0 ||
    adjust.saturation !== 0 ||
    adjust.hue !== 0 ||
    adjust.temperature !== 0
  );
}

// 保亮度的色相旋转矩阵（SVG feColorMatrix hueRotate 同款），h 为弧度
function hueMatrix(cos, sin) {
  return [
    0.213 + cos * 0.787 - sin * 0.213,
    0.715 - cos * 0.715 - sin * 0.715,
    0.072 - cos * 0.072 + sin * 0.928,
    0.213 - cos * 0.213 + sin * 0.143,
    0.715 + cos * 0.285 + sin * 0.14,
    0.072 - cos * 0.072 - sin * 0.283,
    0.213 - cos * 0.213 - sin * 0.787,
    0.715 - cos * 0.715 + sin * 0.715,
    0.072 + cos * 0.928 + sin * 0.072,
  ];
}

function clampByte(v) {
  return v < 0 ? 0 : v > 255 ? 255 : v;
}

// 一次像素 pass 完成全部调色：色温 → 亮度 → 对比度 → 饱和度 → 色相 → 曲线 LUT → 强度混合。
// 顺序和常见调色软件一致：先定调（温/亮/对比），再动色彩（饱和/色相），最后曲线和整体强度。
// luts 是 buildChannelLuts 的四通道表（也兼容传单张复合表）：先复合后单通道，
// 单通道只动自己那一路，和 PS 选通道拉曲线的语义一致。alpha 原样保留。
export function applyGradeToCanvas(image, luts, adjust) {
  const lutSet =
    luts && luts.rgb
      ? luts
      : { rgb: luts || identityLut(), r: identityLut(), g: identityLut(), b: identityLut() };
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth || image.width;
  canvas.height = image.naturalHeight || image.height;
  const context = canvas.getContext("2d");
  context.drawImage(image, 0, 0);
  const imageData = context.getImageData(0, 0, canvas.width, canvas.height);
  const data = imageData.data;
  const a = { ...DEFAULT_ADJUST, ...(adjust || {}) };

  const temp = a.temperature * 0.25; // 色温：R 加 B 减，±25 封顶
  const bright = a.brightness * 0.6; // 亮度：三通道平移
  const cf = 1 + a.contrast * 0.009; // 对比度：绕中灰 128 拉伸，±0.9 倍
  const sat = 1 + a.saturation * 0.01; // 饱和度：绕亮度轴拉距离，0-2 倍
  const useHue = a.hue !== 0;
  const hueRad = (a.hue * Math.PI) / 180;
  const m = useHue ? hueMatrix(Math.cos(hueRad), Math.sin(hueRad)) : null;
  const strength = a.strength / 100;

  for (let i = 0; i < data.length; i += 4) {
    const or = data[i];
    const og = data[i + 1];
    const ob = data[i + 2];
    let r = or;
    let g = og;
    let b = ob;

    if (temp !== 0) {
      r += temp;
      b -= temp;
    }
    if (bright !== 0) {
      r += bright;
      g += bright;
      b += bright;
    }
    if (cf !== 1) {
      r = (r - 128) * cf + 128;
      g = (g - 128) * cf + 128;
      b = (b - 128) * cf + 128;
    }
    if (sat !== 1) {
      const luma = r * 0.299 + g * 0.587 + b * 0.114;
      r = luma + (r - luma) * sat;
      g = luma + (g - luma) * sat;
      b = luma + (b - luma) * sat;
    }
    if (m) {
      const nr = m[0] * r + m[1] * g + m[2] * b;
      const ng = m[3] * r + m[4] * g + m[5] * b;
      const nb = m[6] * r + m[7] * g + m[8] * b;
      r = nr;
      g = ng;
      b = nb;
    }

    // 曲线 LUT 最后上（滑杆先定调，曲线做形状）：先复合 RGB，再单通道
    r = lutSet.r[lutSet.rgb[clampByte(r + 0.5) | 0]];
    g = lutSet.g[lutSet.rgb[clampByte(g + 0.5) | 0]];
    b = lutSet.b[lutSet.rgb[clampByte(b + 0.5) | 0]];

    if (strength !== 1) {
      r = or + (r - or) * strength;
      g = og + (g - og) * strength;
      b = ob + (b - ob) * strength;
    }

    data[i] = r;
    data[i + 1] = g;
    data[i + 2] = b;
  }
  context.putImageData(imageData, 0, 0);
  return canvas;
}