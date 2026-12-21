/**
 * 验证 tidy_canvas「把节点摆回原位附近」这段定位逻辑不会抛错。
 *
 * 2026-12-21 线上事故：这段代码里 before 声明在使用之后，
 * 一整理就抛 `Cannot access 'before' before initialization`，
 * agent 连试两次都失败，只能建议用户刷新。
 * 纯函数验证脚本覆盖不到这里（它在执行层里），所以单独做一份等价复现。
 */

import { planLayout, sizeForAspect } from "../src/features/canvas/graph/tidyLayout.js";

let failed = 0;
function check(name, ok, detail = "") {
  if (ok) console.log(`  ok   ${name}`);
  else { failed += 1; console.log(`  FAIL ${name}${detail ? ` — ${detail}` : ""}`); }
}

/** useAgentTools 里那段定位计算的等价实现（保持同步） */
function computeOffsets(prepared, list, positions, area, usable) {
  const boxes = prepared.filter((it) => positions[it.id])
    .map((it) => ({ x: positions[it.id].x, y: positions[it.id].y, w: it.width, h: it.height }));
  if (!boxes.length) return null;
  const minX = Math.min(...boxes.map((b) => b.x));
  const minY = Math.min(...boxes.map((b) => b.y));
  const maxX = Math.max(...boxes.map((b) => b.x + b.w));
  const maxY = Math.max(...boxes.map((b) => b.y + b.h));
  const contentW = maxX - minX;
  const contentH = maxY - minY;

  // ← 这里曾经把 before 写在使用之后
  const before = prepared.filter((it) => positions[it.id]).map((it) => {
    const node = list.find((n) => String(n.id) === it.id);
    return node
      ? { x: Number(node.position?.x) || 0, y: Number(node.position?.y) || 0, w: it.width, h: it.height }
      : null;
  }).filter(Boolean);

  // 直接用原来的左上角，不再夹回 area：
  // area 本身是按「节点包围盒 + 外扩」算的，再夹一次就会把节点一路推走
  const keepLeft = before.length ? Math.min(...before.map((b) => b.x)) : minX;
  const dx = Math.round(keepLeft) - minX;

  const keepTop = before.length ? Math.min(...before.map((b) => b.y)) : minY;
  const dy = Math.round(keepTop) - minY;
  return { dx, dy, contentW, contentH };
}

console.log("=== 定位计算不抛错 ===");
{
  const s = sizeForAspect(16 / 9);
  const list = [];
  for (let i = 0; i < 27; i += 1) {
    list.push({
      id: `n${i}`, title: `节点${i}`, zone: "其他", width: s.width, height: s.height,
      position: { x: 800 + (i % 5) * 500, y: 600 + Math.floor(i / 5) * 400 },
    });
  }
  const prepared = list.map((n) => ({ id: n.id, title: n.title, zone: n.zone, width: n.width, height: n.height }));
  const area = { left: 700, top: 100, width: 1800, height: 1200 };
  let out = null;
  let err = null;
  try {
    const { positions } = planLayout(prepared, [], area.width - 80, { layout: "lanes", originX: 0, originY: 0 });
    out = computeOffsets(prepared, list, positions, area, area.width - 80);
  } catch (e) {
    err = e;
  }
  check("27 个节点定位不抛错", !err, err && err.message);
  check("算出了偏移", !!out, JSON.stringify(out));
  check("偏移是有限数", !!out && Number.isFinite(out.dx) && Number.isFinite(out.dy));
}

console.log("=== 节点留在原处附近，不被整批搬走 ===");
{
  const s = sizeForAspect(16 / 9);
  // 4 个节点挤在视窗中部一小块：整理后不该远离它们原来的位置
  const list = [];
  for (let i = 0; i < 4; i += 1) {
    list.push({
      id: `k${i}`, title: `图${i}`, zone: "图片", width: s.width, height: s.height,
      position: { x: 1200 + i * 60, y: 900 },
    });
  }
  const prepared = list.map((n) => ({ id: n.id, title: n.title, zone: n.zone, width: n.width, height: n.height }));
  const area = { left: 1000, top: 700, width: 1600, height: 1000 };
  const { positions } = planLayout(prepared, [], area.width - 80, { layout: "lanes", originX: 0, originY: 0 });
  const off = computeOffsets(prepared, list, positions, area, area.width - 80);
  const newTop = Math.min(...prepared.map((p) => positions[p.id].y)) + off.dy;
  const newLeft = Math.min(...prepared.map((p) => positions[p.id].x)) + off.dx;
  check("整理后最上边仍在视窗内", newTop >= area.top && newTop <= area.top + area.height, `y=${newTop}`);
  check("整理后最左边仍在视窗内", newLeft >= area.left && newLeft <= area.left + area.width, `x=${newLeft}`);
  check("没被搬到离原位很远", Math.abs(newTop - 900) < area.height, `原 900 → ${newTop}`);
}

console.log("=== 连续整理多次不漂移 ===");
{
  // 用户在远处建了 3 个节点，连着换几种布局试：位置必须原地不动
  const s = sizeForAspect(16 / 9);
  let nodes = [
    { id: "a", title: "节点9", zone: "其他", ...s, x: 5000, y: 4000 },
    { id: "b", title: "节点10", zone: "其他", ...s, x: 5100, y: 4100 },
    { id: "c", title: "节点11", zone: "其他", ...s, x: 5200, y: 4200 },
  ];
  const win = { left: 4800, top: 3800, width: 1600, height: 1000 };
  const run = (rows, layout) => {
    // computeOffsets 要从 node.position 读原位置，所以这里带上
    const withPos = rows.map((n) => ({ ...n, position: { x: n.x, y: n.y } }));
    const prepared = withPos.map((n) => ({ id: n.id, title: n.title, zone: n.zone, width: s.width, height: s.height }));
    const padX = Math.max(200, win.width * 0.25);
    const padY = Math.max(200, win.height * 0.25);
    const area = {
      left: Math.min(...rows.map((b) => b.x)) - padX,
      top: Math.min(...rows.map((b) => b.y)) - padY,
      width: Math.max(win.width, (Math.max(...rows.map((b) => b.x + s.width)) - Math.min(...rows.map((b) => b.x))) + padX * 2),
      height: Math.max(win.height, (Math.max(...rows.map((b) => b.y + s.height)) - Math.min(...rows.map((b) => b.y))) + padY * 2),
    };
    const { positions } = planLayout(prepared, [], area.width - 80, { layout, originX: 0, originY: 0 });
    const off = computeOffsets(prepared, withPos, positions, area, area.width - 80);
    const minX = Math.min(...prepared.map((it) => positions[it.id].x));
    const minY = Math.min(...prepared.map((it) => positions[it.id].y));
    const left = Math.round(minX + off.dx);
    const top = Math.round(minY + off.dy);
    return rows.map((n) => ({ ...n, x: Math.round(positions[n.id].x + off.dx), y: Math.round(positions[n.id].y + off.dy), left, top }));
  };

  let cur = nodes;
  let baseLeft = Math.min(...cur.map((n) => n.x));
  let baseTop = Math.min(...cur.map((n) => n.y));
  for (const layout of ["column", "row", "column", "row"]) {
    cur = run(cur, layout);
  }
  const nowLeft = Math.min(...cur.map((n) => n.x));
  const nowTop = Math.min(...cur.map((n) => n.y));
  check("四次整理后最左边不变", Math.abs(nowLeft - baseLeft) < 2, `原 ${baseLeft} → ${nowLeft}`);
  check("四次整理后最上边不变", Math.abs(nowTop - baseTop) < 2, `原 ${baseTop} → ${nowTop}`);
}

console.log("");
if (failed) {
  console.log(`${failed} 条用例失败`);
  process.exit(1);
}
console.log("全部通过");
