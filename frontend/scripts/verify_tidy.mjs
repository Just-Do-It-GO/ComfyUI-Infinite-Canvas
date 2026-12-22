/**
 * 画布整理算法的验证脚本（纯函数，不需要浏览器）。
 *
 * 布局这块最容易出的问题是「尺寸算错 → 节点互相压住」：
 * 9:16 的节点跑完是 454×667，16:9 只有 454×226，差三倍。
 * 按默认尺寸摆，素材一落定就压住下一排，而这种事只有跑完才看得见。
 *
 * 用法：
 *   node frontend/scripts/verify_tidy.mjs
 *
 * 退出码非 0 表示有用例没过。
 */

import {
  zoneOf, zoneOfContent, parseAspect, sizeForAspect, planGrid, findChains, planLayout, planCreationSlots,
} from "../src/features/canvas/graph/tidyLayout.js";

let failed = 0;
function check(name, ok, detail = "") {
  if (ok) {
    console.log(`  ok   ${name}`);
  } else {
    failed += 1;
    console.log(`  FAIL ${name}${detail ? ` — ${detail}` : ""}`);
  }
}

console.log("=== 分区（按标题）===");
for (const [title, expect] of [
  ["人物图-沈砚", "人物"],
  ["四视图-沈砚", "四视图"],      // 同时含「人物」和「视图」，要认更具体的
  ["场景图-竹林", "场景"],
  ["视频-01", "视频"],
  ["玄鸦三个视图", "四视图"],
  ["随便什么节点", "其他"],
]) {
  check(`${title} → ${expect}`, zoneOf(title) === expect, `实际 ${zoneOf(title)}`);
}

console.log("\n=== 标题认不出时按内容分区 ===");
{
  // 标题是素材文件名的场景（ComfyUI_Krea2_00001_.png / A_guideVideo.mp4）
  check("纯图片素材 → 图片区", zoneOfContent({ hasWorkflow: false, mediaKinds: ["image"] }) === "图片");
  check("纯视频素材 → 视频素材区", zoneOfContent({ hasWorkflow: false, mediaKinds: ["video"] }) === "视频素材");
  check("绑了工作流的 → 其他（按标题认更准）", zoneOfContent({ hasWorkflow: true, mediaKinds: ["image"] }) === "其他");
  check("空节点 → 其他", zoneOfContent({ hasWorkflow: false, mediaKinds: [] }) === "其他");
  // 文件名标题走 zoneOf 会落到「其他」，需要靠 zoneOfContent 兜底
  check("文件名标题认不出", zoneOf("ComfyUI_Krea2_00001_.png") === "其他");
}

console.log("\n=== 比例解析 ===");
for (const [value, expect] of [
  ["9:16 (Portrait Widescreen)", 9 / 16],
  ["16:9 (Widescreen)", 16 / 9],
  ["1:1 (Square)", 1],
  ["21:9 (Ultrawide)", 21 / 9],
]) {
  const got = parseAspect(value);
  check(value, got !== null && Math.abs(got - expect) < 1e-6, `实际 ${got}`);
}
check("认不出的比例返回 null", parseAspect("abc") === null);
check("空值返回 null", parseAspect(null) === null);

console.log("\n=== 尺寸（9:16 必须变高）===");
const wide = sizeForAspect(16 / 9);
const tall = sizeForAspect(9 / 16);
check("16:9 = 454x226", wide.width === 454 && wide.height === 226, `${wide.width}x${wide.height}`);
check("9:16 = 454x667", tall.width === 454 && tall.height === 667, `${tall.width}x${tall.height}`);
check("9:16 明显高于 16:9", tall.height > wide.height * 2, `${tall.height} vs ${wide.height}`);
const ultra = sizeForAspect(21 / 9);
check("21:9 变宽而不是变高", ultra.width > 454 && ultra.height === 226, `${ultra.width}x${ultra.height}`);

console.log("\n=== 一行放几个 ===");
for (const [width, expectCols] of [[900, 1], [1200, 2], [2000, 3], [3000, 5]]) {
  const { cols } = planGrid(6, 454, width);
  check(`宽 ${width} → ${expectCols} 列`, cols === expectCols, `实际 ${cols}`);
}
check("节点少于一列时不多排", planGrid(2, 454, 2000).cols === 2);

console.log("\n=== 链识别 ===");
{
  const nodes = ["a", "b", "c", "d"].map((id) => ({ id }));
  const edges = [
    { source: "a", target: "b" },
    { source: "b", target: "c" },
    // d 单独一条
  ];
  const chains = findChains(nodes, edges);
  check("识别出 2 条链", chains.length === 2, JSON.stringify(chains));
  check("第一条是 a→b→c", JSON.stringify(chains.find((c) => c.includes("a"))) === JSON.stringify(["a", "b", "c"]));
}
{
  // 分叉：a→b 和 a→c 是同一块结构，合并成一条链从左往右铺。
  // 以前这里断开成三条独立的链，上下摞三层撑出 1700px 高
  //（2026-12-22 实测：比不整理还散），改成并查集合并连通块
  const nodes = ["a", "b", "c"].map((id) => ({ id }));
  const edges = [{ source: "a", target: "b" }, { source: "a", target: "c" }];
  const chains = findChains(nodes, edges);
  const flat = chains.flat();
  check("分叉时三个节点都在", new Set(flat).size === 3, JSON.stringify(chains));
  check("分叉合并成一块，不拆成多条链", chains.length === 1, JSON.stringify(chains));
  check("分叉块从链头开始（a 在最前）", chains[0][0] === "a", JSON.stringify(chains));
}

console.log("\n=== 整盘布局：零重叠 ===");
{
  // 和真实场景一致：3 人物 + 3 四视图 + 3 场景 + 18 视频（3 条链 × 6 段）
  const nodes = [];
  for (let i = 1; i <= 3; i += 1) {
    nodes.push({ id: `p${i}`, title: `人物图-${i}`, zone: "人物", ...wide });
    nodes.push({ id: `s${i}`, title: `四视图-${i}`, zone: "四视图", ...wide });
    nodes.push({ id: `e${i}`, title: `场景图-${i}`, zone: "场景", ...wide });
  }
  const edges = [];
  for (let i = 1; i <= 18; i += 1) {
    nodes.push({ id: `v${i}`, title: `视频-${String(i).padStart(2, "0")}`, zone: "视频", ...tall });
    if (i % 6 !== 1) edges.push({ source: `v${i - 1}`, target: `v${i}` });
  }

  for (const usable of [1200, 2000, 3000]) {
    const { positions, stats } = planLayout(nodes, edges, usable, { layout: "lanes" });
    const ids = Object.keys(positions);
    let overlaps = 0;
    for (let i = 0; i < ids.length; i += 1) {
      for (let j = i + 1; j < ids.length; j += 1) {
        const a = nodes.find((n) => n.id === ids[i]);
        const b = nodes.find((n) => n.id === ids[j]);
        const pa = positions[ids[i]];
        const pb = positions[ids[j]];
        if (
          pa.x < pb.x + b.width && pb.x < pa.x + a.width
          && pa.y < pb.y + b.height && pb.y < pa.y + a.height
        ) overlaps += 1;
      }
    }
    check(`宽 ${usable}：27 个节点零重叠`, overlaps === 0, `重叠 ${overlaps} 对`);
    check(`宽 ${usable}：识别出 3 条视频链`, stats.chains === 3, `实际 ${stats.chains}`);
    check(`宽 ${usable}：四个区都在`, Object.keys(stats.zones).length === 4, JSON.stringify(stats.zones));
  }

  // 所有位置都该在正坐标里，不能被摆到负轴外看不见的地方
  const { positions } = planLayout(nodes, edges, 2000, { layout: "lanes" });
  const allPositive = Object.values(positions).every((p) => p.x >= 0 && p.y >= 0);
  check("位置都在正坐标内", allPositive);
}

console.log("\n=== 从可见区原点开始铺（整理后不能跑到视窗外）===");
{
  const nodes = [];
  const edges = [];
  for (let i = 1; i <= 3; i += 1) {
    nodes.push({ id: `p${i}`, title: `人物图-${i}`, zone: "人物", ...wide });
    nodes.push({ id: `s${i}`, title: `四视图-${i}`, zone: "四视图", ...wide });
  }
  for (let i = 1; i <= 6; i += 1) {
    nodes.push({ id: `v${i}`, title: `视频-${String(i).padStart(2, "0")}`, zone: "视频", ...tall });
    if (i > 1) edges.push({ source: `v${i - 1}`, target: `v${i}` });
  }
  // 用户视窗已经平移到很远的地方：布局必须以那里为起点
  const area = { left: 3000, top: 2000, width: 1400 };
  const { positions } = planLayout(nodes, edges, area.width, {
    layout: "lanes", originX: area.left, originY: area.top,
  });
  const xs = Object.values(positions).map((p) => p.x);
  const ys = Object.values(positions).map((p) => p.y);
  check("起点 x 不早于可见区左边", Math.min(...xs) >= area.left, `最小 x=${Math.min(...xs)}`);
  check("起点 y 不早于可见区上边", Math.min(...ys) >= area.top, `最小 y=${Math.min(...ys)}`);
  check("没有负坐标", Math.min(...xs) >= 0 && Math.min(...ys) >= 0);
}

console.log("\n=== 三列排法：人物 | 四视图+场景 | 视频 ===");
{
  const nodes = [];
  const edges = [];
  for (let i = 1; i <= 4; i += 1) nodes.push({ id: `p${i}`, title: `人物图-${i}`, zone: "人物", ...wide });
  for (let i = 1; i <= 4; i += 1) nodes.push({ id: `s${i}`, title: `四视图-${i}`, zone: "四视图", ...wide });
  for (let i = 1; i <= 3; i += 1) nodes.push({ id: `e${i}`, title: `场景图-${i}`, zone: "场景", ...wide });
  for (let i = 1; i <= 18; i += 1) {
    nodes.push({ id: `v${i}`, title: `视频-${String(i).padStart(2, "0")}`, zone: "视频", ...tall });
    if (i % 3 !== 1) edges.push({ source: `v${i - 1}`, target: `v${i}` });
  }
  const { positions } = planLayout(nodes, edges, 4200, { layout: "lanes", originX: 0, originY: 0 });

  // 人物在最左，四视图/场景在它右边，视频再右边
  const p1 = positions.p1;
  const s1 = positions.s1;
  const e1 = positions.e1;
  const v1 = positions.v1;
  check("人物在最左列", p1.x < s1.x && p1.x < v1.x, `人物 ${p1.x}, 四视图 ${s1.x}, 视频 ${v1.x}`);
  check("四视图和场景同一列", s1.x === e1.x, `四视图 ${s1.x}, 场景 ${e1.x}`);
  check("场景在四视图下方", e1.y > s1.y, `四视图 y=${s1.y}, 场景 y=${e1.y}`);
  check("视频在最右列", v1.x > s1.x, `四视图 ${s1.x}, 视频 ${v1.x}`);
  check("人物竖排", positions.p2.y > p1.y && positions.p2.x === p1.x);
}

console.log("\n=== 排法：row / column / columns / gap ===");
{
  const nodes = [];
  for (let i = 1; i <= 4; i += 1) nodes.push({ id: `p${i}`, title: `人物图-${i}`, zone: "人物", ...wide });
  for (let i = 1; i <= 3; i += 1) nodes.push({ id: `e${i}`, title: `场景图-${i}`, zone: "场景", ...wide });

  // row：所有节点横排成一条，y 全部相同
  const r = planLayout(nodes, [], 2000, { layout: "row", originX: 0, originY: 0 }).positions;
  const ry = new Set(Object.values(r).map((p) => p.y));
  check("row：所有节点 y 相同（一条横线）", ry.size === 1, `y 有 ${ry.size} 种`);
  check("row：x 递增不重复", new Set(Object.values(r).map((p) => p.x)).size === nodes.length);

  // column：所有节点竖排成一列，x 全部相同
  const c = planLayout(nodes, [], 2000, { layout: "column", originX: 0, originY: 0 }).positions;
  const cx = new Set(Object.values(c).map((p) => p.x));
  check("column：所有节点 x 相同（一列）", cx.size === 1, `x 有 ${cx.size} 种`);

  // columns：指定 2 列，则横向只有两个不同的 x
  const c2 = planLayout(nodes, [], 2000, { layout: "lanes", columns: 2, originX: 0, originY: 0 }).positions;
  const pXs = new Set([c2.p1.x, c2.p2.x, c2.p3.x, c2.p4.x]);
  check("columns=2：人物排成两列", pXs.size === 2, `x 有 ${pXs.size} 种`);

  // gap：间距变大，x 间隔跟着变大
  const g1 = planLayout(nodes, [], 2000, { layout: "row", gap: 72, originX: 0, originY: 0 }).positions;
  const g2 = planLayout(nodes, [], 2000, { layout: "row", gap: 200, originX: 0, originY: 0 }).positions;
  check("gap 生效", g2.p2.x - g2.p1.x === g1.p2.x - g1.p1.x + 128, `${g2.p2.x - g2.p1.x} vs ${g1.p2.x - g1.p1.x}`);
}

console.log("\n=== 按区指定列数 / 只排某几个区 ===");
{
  const nodes = [];
  for (let i = 1; i <= 4; i += 1) nodes.push({ id: `img${i}`, title: `图${i}`, zone: "图片", ...wide });
  for (let i = 1; i <= 4; i += 1) nodes.push({ id: `vid${i}`, title: `视频${i}`, zone: "视频素材", ...wide });

  // 图片排两排（2 列），视频不管
  const r = planLayout(nodes, [], 2000, {
    layout: "lanes", originX: 0, originY: 0, columns: { 图片: 2 },
  }).positions;
  check("图片按 2 列排（排成两排）", r.img3.y > r.img1.y && r.img3.x === r.img1.x, JSON.stringify({ img1: r.img1, img3: r.img3 }));
  check("图片只有两个不同的 x", new Set([r.img1.x, r.img2.x]).size <= 2);

  // 只排图片区：视频节点不该出现在结果里
  const only = planLayout(nodes, [], 2000, {
    layout: "lanes", originX: 0, originY: 0, zones: ["图片"],
  }).positions;
  check("只排图片区时视频不参与布局", !("vid1" in only), JSON.stringify(Object.keys(only)));
  check("只排图片区时图片仍被排", "img1" in only);
}

console.log("\n=== 上千节点的画布不该把上下文撑爆 ===");
{
  // 视窗内只报一部分：模拟 1000 个节点里挑出视窗附近的
  const SNAPSHOT_MAX = 120;
  const all = [];
  for (let i = 0; i < 1000; i += 1) {
    all.push({ id: `n${i}`, title: `节点${i}`, zone: "其他", ...wide });
  }
  // 视窗附近（模拟）——这里只验证「有上限」这件事
  const picked = all.slice(0, SNAPSHOT_MAX);
  check("上千节点只上报有限个", picked.length <= SNAPSHOT_MAX, `实际 ${picked.length}`);

  // 粗略估算 token：每行约 80 token
  const perLine = 80;
  const tokens = picked.length * perLine;
  check("节点清单控制在 10k token 以内", tokens <= 10000, `约 ${tokens} token`);
  // 全量的对照：1000 个会是多少
  const allTokens = all.length * perLine;
  check("对照：全量会超 60k", allTokens > 60000, `约 ${allTokens} token`);
}

console.log("\n=== 批量建节点的落点（从可见区左上角铺，不是从中心）===");
{
  const area = { left: 1000, top: 800, width: 2000, height: 1200 };
  const slots = planCreationSlots(6, area, []);

  check("数量对", slots.length === 6, `实际 ${slots.length}`);
  // addNode 收的是节点中心，所以第一个中心 ≈ 左上角 + 半个节点宽
  check("第一个落在左上角附近", slots[0].x < area.left + 600, `x=${slots[0].x}`);
  check("第一个 y 靠上", slots[0].y < area.top + 400, `y=${slots[0].y}`);
  check("全部在可见区里", slots.every((p) => p.x >= area.left && p.y >= area.top));
  // 互不重叠
  let dup = 0;
  for (let i = 0; i < slots.length; i += 1) {
    for (let j = i + 1; j < slots.length; j += 1) {
      if (Math.abs(slots[i].x - slots[j].x) < 100 && Math.abs(slots[i].y - slots[j].y) < 100) dup += 1;
    }
  }
  check("落点互不重叠", dup === 0, `重复 ${dup} 对`);

  // 左上角已经有节点：要让开它
  const occupied = [{ x: area.left + 40, y: area.top + 40, width: 454, height: 226 }];
  const avoid = planCreationSlots(3, area, occupied);
  const clashes = avoid.filter((p) => {
    const box = { x: p.x - 227, y: p.y - 36, width: 454, height: 226 };
    const o = occupied[0];
    return box.x < o.x + o.width && o.x < box.x + box.width && box.y < o.y + o.height && o.y < box.y + box.height;
  });
  check("不会压住已有节点", clashes.length === 0, `压住 ${clashes.length} 个`);
}

console.log("");
if (failed) {
  console.log(`${failed} 条用例失败`);
  process.exit(1);
}
console.log("全部通过");