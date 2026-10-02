// Aurora Wallet 增长看板：原生 JS + 内联 SVG，没有任何外部库，双击 index.html 即可打开（file:// 也行）。
// 数据全部来自页面里内嵌的 JSON（<script id="dashboard-data">），由 src/dashboard/build_dashboard.py 生成。
// 图表规范（dataviz）：细线 2px、柱子 ≤ 24px 且只在数据端圆角、发丝级网格、参考线虚线、文字不用系列色、
// 每张图都有"查看数据表"（不靠悬停也能读到每个数）、浅色/深色各自选色。
"use strict";
const DATA = JSON.parse(document.getElementById("dashboard-data").textContent);
const SVG_NS = "http://www.w3.org/2000/svg";   // SVG 的命名空间标识（不是网络请求）

// ---------------- 小工具 ----------------
function svgEl(tag, attrs, parent) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "style") node.style.cssText = v; else if (k === "text") node.textContent = v; else node.setAttribute(k, v);
  }
  if (parent) parent.appendChild(node);
  return node;
}
function htmlEl(tag, attrs, parent) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "text") node.textContent = v; else if (k === "style") node.style.cssText = v; else node.setAttribute(k, v);
  }
  if (parent) parent.appendChild(node);
  return node;
}
const nf = (d) => new Intl.NumberFormat("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const fmt = {
  int: (v) => nf(0).format(v),
  pct: (v, d = 1) => nf(d).format(v * 100) + "%",
  pp: (v, d = 1) => (v > 0 ? "+" : v < 0 ? "−" : "") + nf(d).format(Math.abs(v)) + "pp",
  usd: (v, d = 2) => "$" + nf(d).format(v),
  x: (v, d = 2) => nf(d).format(v),
  compact: (v) => (Math.abs(v) >= 10000 ? nf(0).format(v / 1000) + "K" : nf(0).format(v)),
};
function scale(d0, d1, r0, r1) { return (v) => r0 + (v - d0) / (d1 - d0 || 1) * (r1 - r0); }
function niceTicks(lo, hi, count) {
  const span = hi - lo, raw = span / Math.max(count, 1), mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) || 10 * mag;
  const ticks = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + step * 1e-9; t += step) ticks.push(+t.toFixed(10));
  return ticks;
}
function width(el) { return Math.max(280, Math.floor(el.clientWidth || 600)); }
function monthLabel(d) { return Number(d.slice(5, 7)) + "月"; }

// ---------------- 悬停提示（只增强，不是唯一读数途径：每张图都有数据表） ----------------
const tip = document.getElementById("tip");
function showTip(evt, head, rows) {
  tip.replaceChildren();
  htmlEl("div", { class: "t-head", text: head }, tip);
  for (const r of rows) {
    const row = htmlEl("div", { class: "t-row" }, tip);
    if (r.color) htmlEl("span", { class: "key-line", style: `background:var(${r.color})` }, row);
    htmlEl("b", { text: r.value }, row);
    htmlEl("span", { class: "t-name", text: r.name }, row);
  }
  tip.style.display = "block";
  const rect = evt.target && evt.clientX === undefined ? evt.target.getBoundingClientRect() : null;
  const x = rect ? rect.right : evt.clientX, y = rect ? rect.top : evt.clientY;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.min(window.innerWidth - w - 8, x + 14) + "px";
  tip.style.top = Math.max(8, Math.min(window.innerHeight - h - 8, y - h - 10)) + "px";
}
function hideTip() { tip.style.display = "none"; }
function hoverable(node, head, rows) {          // 柱、点、格子：自己就是热区；键盘聚焦显示同样内容
  node.setAttribute("tabindex", "0");
  node.setAttribute("class", (node.getAttribute("class") || "") + " mark");
  node.setAttribute("aria-label", head + "：" + rows.map((r) => r.name + " " + r.value).join("，"));
  const show = (e) => showTip(e, head, rows);
  node.addEventListener("pointermove", show);
  node.addEventListener("focus", show);
  node.addEventListener("pointerleave", hideTip);
  node.addEventListener("blur", hideTip);
}

// ---------------- 数据表（每张图的无障碍孪生） ----------------
function tableView(parent, columns, rows, title) {
  const det = htmlEl("details", { class: "table-view" }, parent);
  htmlEl("summary", { text: "查看数据表" + (title ? "：" + title : "") }, det);
  const box = htmlEl("div", { class: "table-scroll" }, det);
  const table = htmlEl("table", {}, box);
  const tr = htmlEl("tr", {}, htmlEl("thead", {}, table));
  columns.forEach((c) => htmlEl("th", { text: c.name }, tr));
  const body = htmlEl("tbody", {}, table);
  for (const r of rows) {
    const row = htmlEl("tr", {}, body);
    columns.forEach((c) => {
      const v = r[c.key];
      const td = htmlEl("td", { text: v === null || v === undefined || v === "" ? "—" : (c.fmt ? c.fmt(v, r) : v) }, row);
      if (c.flag && c.flag(r)) td.className = "flag";
    });
  }
  return det;
}
function legend(id, items) {
  const box = document.getElementById(id);
  box.replaceChildren();
  for (const it of items) {
    const s = htmlEl("span", {}, box);
    if (it.kind === "dash") htmlEl("i", { class: "key-dash" }, s);
    else if (it.kind === "rect") htmlEl("i", { class: "key-rect", style: `background:var(${it.color})` }, s);
    else if (it.kind === "tri") {
      const svg = svgEl("svg", { width: 12, height: 12, viewBox: "0 0 12 12", "aria-hidden": "true" }, s);
      svgEl("path", { d: "M6 1 L11 10 L1 10 Z", style: "fill:var(--critical)" }, svg);
    } else htmlEl("i", { class: "key-line", style: `background:var(${it.color})` }, s);
    htmlEl("span", { text: it.name }, s);
  }
}
function setText(id, text) { const n = document.getElementById(id); if (n) n.textContent = text || ""; }

// ---------------- 折线图：十字准线找 X，一个提示框列出所有系列 ----------------
function lineChart(el, o) {
  el.replaceChildren();
  const W = width(el), H = o.height || 240, m = { t: 22, r: o.endLabels ? 78 : 16, b: 26, l: 46 };
  const svg = svgEl("svg", { width: W, height: H, role: "img", "aria-label": o.aria }, el);
  const n = o.x.length;
  const all = o.series.flatMap((s) => s.values.filter((v) => v !== null));
  const lo = o.yMin !== undefined ? o.yMin : Math.min(...all), hi = o.yMax !== undefined ? o.yMax : Math.max(...all);
  const ticks = niceTicks(lo, hi, o.yTicks || 4);
  const y0 = Math.min(lo, ticks[0]), y1 = Math.max(hi, ticks[ticks.length - 1]);
  const xs = scale(0, n - 1, m.l, W - m.r), ys = scale(y0, y1, H - m.b, m.t);
  for (const b of o.bands || []) {                       // 事件区间（大跌周、事故）：浅灰底 + 名称
    const i0 = o.x.indexOf(b.start), i1 = o.x.indexOf(b.end);
    if (i0 < 0 || i1 < 0) continue;
    const x0 = xs(i0) - (n > 1 ? (xs(1) - xs(0)) / 2 : 0), x1 = xs(i1) + (n > 1 ? (xs(1) - xs(0)) / 2 : 0);
    svgEl("rect", { x: x0, y: m.t, width: Math.max(2, x1 - x0), height: H - m.b - m.t, style: "fill:var(--band)" }, svg);
    svgEl("text", { x: b.anchor === "end" ? x1 : x0, y: m.t - 6, class: "ref-text", "text-anchor": b.anchor || "start", text: b.label }, svg);
  }
  for (const t of ticks) {
    svgEl("line", { x1: m.l, x2: W - m.r, y1: ys(t), y2: ys(t), style: "stroke:var(--grid);stroke-width:1" }, svg);
    svgEl("text", { x: m.l - 6, y: ys(t) + 4, class: "tick", "text-anchor": "end", text: o.yFmt(t, true) }, svg);
  }
  svgEl("line", { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, style: "stroke:var(--axis);stroke-width:1" }, svg);
  let lastMonth = "";
  o.x.forEach((d, i) => {                                // 每个月第一次出现时标一次月份
    const mo = d.slice(0, 7);
    if (mo !== lastMonth) {
      lastMonth = mo;
      svgEl("text", { x: xs(i), y: H - m.b + 16, class: "tick", "text-anchor": "middle", text: monthLabel(d) }, svg);
    }
  });
  for (const s of o.series) {
    let d = "";
    s.values.forEach((v, i) => { if (v !== null) d += (d && s.values[i - 1] !== null ? "L" : "M") + xs(i).toFixed(1) + " " + ys(v).toFixed(1); });
    svgEl("path", { d, style: `fill:none;stroke:var(${s.color});stroke-width:${s.width || 2};stroke-linejoin:round;stroke-linecap:round` + (s.dash ? ";stroke-dasharray:6 4" : "") }, svg);
    if (o.endLabels) {                                   // 末端：带表面色描边的圆点 + 名称和最新值（文字用文本色）
      const i = s.values.length - 1, v = s.values[i];
      svgEl("circle", { cx: xs(i), cy: ys(v), r: 4, style: `fill:var(${s.color});stroke:var(--surface);stroke-width:2` }, svg);
      svgEl("text", { x: xs(i) + 8, y: ys(v) - 2, class: "label-text", text: s.name }, svg);
      svgEl("text", { x: xs(i) + 8, y: ys(v) + 12, class: "label-sub", text: o.yFmt(v) }, svg);
    }
  }
  const cross = svgEl("line", { y1: m.t, y2: H - m.b, style: "stroke:var(--axis);stroke-width:1;display:none" }, svg);
  const dots = o.series.map((s) => svgEl("circle", { r: 4, style: `fill:var(${s.color});stroke:var(--surface);stroke-width:2;display:none` }, svg));
  const hit = svgEl("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, style: "fill:transparent" }, svg);
  hit.addEventListener("pointermove", (e) => {
    const box = svg.getBoundingClientRect();
    const i = Math.max(0, Math.min(n - 1, Math.round((e.clientX - box.left - m.l) / ((W - m.l - m.r) / (n - 1 || 1)))));
    cross.setAttribute("x1", xs(i)); cross.setAttribute("x2", xs(i)); cross.style.display = "";
    o.series.forEach((s, k) => {
      const v = s.values[i];
      if (v === null) { dots[k].style.display = "none"; return; }
      dots[k].setAttribute("cx", xs(i)); dots[k].setAttribute("cy", ys(v)); dots[k].style.display = "";
    });
    showTip(e, (o.xLabel ? o.xLabel(o.x[i]) : o.x[i]),
      o.series.map((s) => ({ color: s.color, name: s.name, value: s.values[i] === null ? "—" : o.yFmt(s.values[i]) })));
  });
  hit.addEventListener("pointerleave", () => { cross.style.display = "none"; dots.forEach((d) => (d.style.display = "none")); hideTip(); });
  return { svg, xs, ys, m, W, H };
}

// ---------------- 横向柱状图（可分组）：柱子 ≤ 24px、只在数据端圆角、相邻柱 2px 间隙、末端一个数字 ----------------
function barPath(x0, x1, y, h) {                         // 从基线 x0 长到 x1，数据端 4px 圆角，基线端方角
  const r = Math.min(4, Math.abs(x1 - x0) / 2, h / 2);
  if (x1 >= x0) return `M${x0} ${y}H${x1 - r}Q${x1} ${y} ${x1} ${y + r}V${y + h - r}Q${x1} ${y + h} ${x1 - r} ${y + h}H${x0}Z`;
  return `M${x0} ${y}H${x1 + r}Q${x1} ${y} ${x1} ${y + r}V${y + h - r}Q${x1} ${y + h} ${x1 + r} ${y + h}H${x0}Z`;
}
function hbarChart(el, o) {
  el.replaceChildren();
  const W = width(el), bar = o.bar || 16, gap = 2, groupGap = o.groupGap || 14;
  const k = o.series.length, groupH = k * bar + (k - 1) * gap;
  const m = { t: o.refLines && o.refLines.length ? 22 : 6, r: 64, b: o.xAxis ? 24 : 4, l: o.labelWidth || 120 };
  const H = m.t + m.b + o.rows.length * groupH + (o.rows.length - 1) * groupGap;
  const svg = svgEl("svg", { width: W, height: H, role: "img", "aria-label": o.aria }, el);
  const vals = o.rows.flatMap((r) => o.series.map((s) => r[s.key])).filter((v) => v !== null && v !== undefined);
  const hi = Math.max(o.xMax || 0, ...vals, ...(o.refLines || []).map((r) => r.value));
  const xs = scale(0, hi, m.l, W - m.r);
  if (o.xAxis) {
    for (const t of niceTicks(0, hi, 4)) {
      svgEl("line", { x1: xs(t), x2: xs(t), y1: m.t, y2: H - m.b, style: "stroke:var(--grid);stroke-width:1" }, svg);
      svgEl("text", { x: xs(t), y: H - m.b + 15, class: "tick", "text-anchor": "middle", text: o.fmt(t, true) }, svg);
    }
  }
  svgEl("line", { x1: m.l, x2: m.l, y1: m.t, y2: H - m.b, style: "stroke:var(--axis);stroke-width:1" }, svg);
  o.rows.forEach((r, i) => {
    const gy = m.t + i * (groupH + groupGap);
    svgEl("text", { x: m.l - 8, y: gy + groupH / 2 + 4, class: "label-text", "text-anchor": "end", text: r.label }, svg);
    o.series.forEach((s, j) => {
      const v = r[s.key];
      if (v === null || v === undefined) return;
      const y = gy + j * (bar + gap);
      const color = typeof s.color === "function" ? s.color(r) : s.color;
      const p = svgEl("path", { d: barPath(xs(0), Math.max(xs(0) + 1, xs(v)), y, bar), style: `fill:var(${color})` }, svg);
      hoverable(p, r.label, [{ color, name: s.name, value: o.fmt(v) }].concat(o.extra ? o.extra(r) : []));
      svgEl("text", { x: xs(v) + 6, y: y + bar / 2 + 4, class: "label-sub", text: o.fmt(v) }, svg);
    });
  });
  for (const ref of o.refLines || []) {                  // 参考线：1.5px 虚线、次要文字色，名称和数值写在顶端
    svgEl("line", { x1: xs(ref.value), x2: xs(ref.value), y1: m.t - 4, y2: H - m.b, style: "stroke:var(--text2);stroke-width:1.5;stroke-dasharray:6 4" }, svg);
    svgEl("text", { x: xs(ref.value), y: m.t - 8, class: "ref-text", "text-anchor": "middle", text: ref.label }, svg);
  }
  return svg;
}

// ---------------- 留存热力图：单色顺序色阶（越深 = 留存越高），观察不满的格子标"未满" ----------------
function heatmap(el, o) {
  el.replaceChildren();
  const W = width(el), m = { t: 22, r: 8, b: 8, l: 92 }, cellH = 15, gap = 2;
  const H = m.t + m.b + o.rows.length * (cellH + gap);
  const svg = svgEl("svg", { width: W, height: H, role: "img", "aria-label": o.aria }, el);
  const cw = (W - m.l - m.r - gap * (o.cols.length - 1)) / o.cols.length;
  o.cols.forEach((c, j) => svgEl("text", { x: m.l + j * (cw + gap) + cw / 2, y: m.t - 8, class: "tick", "text-anchor": "middle", text: c.name }, svg));
  o.rows.forEach((r, i) => {
    const y = m.t + i * (cellH + gap);
    if (i % 2 === 0) svgEl("text", { x: m.l - 8, y: y + cellH - 3, class: "tick", "text-anchor": "end", text: r.cohort_week.slice(5) + " 周" }, svg);
    o.cols.forEach((c, j) => {
      const v = r[c.key], x = m.l + j * (cw + gap);
      // 只在同一列内比较深浅：D1 和 D30 量级差很多，共用一个色阶会让 D30 全部变成浅色
      const colVals = o.rows.map((rr) => rr[c.key]).filter((t) => t !== null);
      const cl = Math.min(...colVals), ch = Math.max(...colVals);
      const share = v === null ? 0 : Math.round(12 + 88 * (v - cl) / (ch - cl || 1));
      const cell = svgEl("rect", { x, y, width: cw, height: cellH, rx: 2,
        style: v === null ? "fill:var(--na)" : `fill:color-mix(in oklab, var(--seq-hi) ${share}%, var(--seq-lo))` }, svg);
      hoverable(cell, r.cohort_week + " 注册的 cohort（" + fmt.int(r.cohort_size) + " 人）",
        [{ name: c.name + " 留存", value: v === null ? "未满（观察期不够）" : fmt.pct(v) }]);
    });
  });
  return svg;
}

// ---------------- 小多图：四个格子的注册完成率 vs 滞后基线，告警日用三角形标出 ----------------
function monitorPanel(el, seg, rows, events) {
  el.replaceChildren();
  htmlEl("div", { class: "label", text: seg, style: "font-weight:600;margin-bottom:2px" }, el);
  const box = htmlEl("div", { class: "chart" }, el);
  const n = rows.filter((r) => r.alert).length;
  const r = lineChart(box, {
    height: 170, x: rows.map((d) => d.date), yMin: 0.4, yMax: 1.0, yTicks: 3, yFmt: (v) => fmt.pct(v, 0),
    xLabel: (d) => d + "（" + seg + "）", aria: seg + "：注册完成率与基线，告警 " + n + " 天", bands: events,
    series: [{ name: "注册完成率", color: "--s1", values: rows.map((d) => d.completion_rate) },
             { name: "滞后基线", color: "--text2", width: 1.5, dash: true, values: rows.map((d) => d.baseline) }],
  });
  rows.forEach((d, i) => {
    if (!d.alert) return;
    const x = r.xs(i), y = r.ys(d.completion_rate);
    const tri = svgEl("path", { d: `M${x} ${y - 7} L${x + 6} ${y + 4} L${x - 6} ${y + 4} Z`, style: "fill:var(--critical);stroke:var(--surface);stroke-width:1.5" }, r.svg);
    hoverable(tri, d.date + " 告警（" + seg + "）", [{ name: "完成率", value: fmt.pct(d.completion_rate) },
      { name: "基线", value: fmt.pct(d.baseline) }, { name: "开始注册", value: fmt.int(d.started) }]);
  });
}

// ---------------- 召回实验：点 + 95% CI 须线，0 和事前 MDE 作为参考线 ----------------
function ciChart(el, o) {
  el.replaceChildren();
  const W = width(el), rowH = 46, m = { t: 26, r: 70, b: 26, l: 92 };
  const H = m.t + m.b + o.rows.length * rowH;
  const svg = svgEl("svg", { width: W, height: H, role: "img", "aria-label": o.aria }, el);
  const lo = Math.min(0, ...o.rows.map((r) => r.ci_low_pp)), hi = Math.max(o.mde, ...o.rows.map((r) => r.ci_high_pp));
  const ticks = niceTicks(lo, hi, 5);
  const xs = scale(Math.min(lo, ticks[0]), Math.max(hi, ticks[ticks.length - 1]), m.l, W - m.r);
  for (const t of ticks) {
    svgEl("line", { x1: xs(t), x2: xs(t), y1: m.t, y2: H - m.b, style: `stroke:var(${t === 0 ? "--axis" : "--grid"});stroke-width:1` }, svg);
    svgEl("text", { x: xs(t), y: H - m.b + 16, class: "tick", "text-anchor": "middle", text: (t > 0 ? "+" : "") + t + "pp" }, svg);
  }
  svgEl("line", { x1: xs(o.mde), x2: xs(o.mde), y1: m.t - 4, y2: H - m.b, style: "stroke:var(--text2);stroke-width:1.5;stroke-dasharray:6 4" }, svg);
  svgEl("text", { x: xs(o.mde), y: m.t - 8, class: "ref-text", "text-anchor": "middle", text: o.mdeLabel }, svg);
  o.rows.forEach((r, i) => {
    const y = m.t + i * rowH + rowH / 2, color = r.significant ? "--s1" : "--muted";
    svgEl("text", { x: m.l - 10, y: y + 4, class: "label-text", "text-anchor": "end", text: r.label }, svg);
    svgEl("line", { x1: xs(r.ci_low_pp), x2: xs(r.ci_high_pp), y1: y, y2: y, style: `stroke:var(${color});stroke-width:2;stroke-linecap:round` }, svg);
    for (const e of [r.ci_low_pp, r.ci_high_pp]) svgEl("line", { x1: xs(e), x2: xs(e), y1: y - 5, y2: y + 5, style: `stroke:var(${color});stroke-width:2` }, svg);
    const dot = svgEl("circle", { cx: xs(r.uplift_pp), cy: y, r: 6, style: `fill:var(${color});stroke:var(--surface);stroke-width:2` }, svg);
    svgEl("text", { x: xs(r.ci_high_pp) + 8, y: y + 4, class: "label-sub", text: fmt.pp(r.uplift_pp) + (r.significant ? "" : "（不显著）") }, svg);
    hoverable(dot, r.label, [{ name: "提升", value: fmt.pp(r.uplift_pp, 2) },
      { name: "95% CI", value: fmt.pp(r.ci_low_pp, 2) + " ~ " + fmt.pp(r.ci_high_pp, 2) },
      { name: "对照 → 实验", value: fmt.pct(r.return_control) + " → " + fmt.pct(r.return_treatment) }]);
  });
  return svg;
}

// ---------------- 组装各区块 ----------------
const T = DATA.texts;
function renderHeader() {
  setText("subtitle", T.subtitle);
  setText("notice", "");
  const notice = document.getElementById("notice");
  htmlEl("strong", { text: "模拟数据：" }, notice);
  notice.appendChild(document.createTextNode(T.notice));
  const foot = document.getElementById("footer");
  foot.replaceChildren();
  for (const p of T.footer) htmlEl("p", { text: p }, foot);
}
function renderKpis() {
  const box = document.getElementById("kpis");
  box.replaceChildren();
  for (const c of DATA.kpis) {
    const tile = htmlEl("div", { class: "tile" + (c.hero ? " hero" : "") }, box);
    htmlEl("div", { class: "label", text: c.label }, tile);
    htmlEl("div", { class: "value", text: fmt[c.fmt](c.value, c.digits) }, tile);
    if (c.delta !== undefined) {
      const up = c.delta > 0;
      htmlEl("div", { class: "delta" + (up ? " up" : ""), text: (up ? "▲ +" : "▼ ") + nf(1).format(c.delta) + "% " + c.delta_label }, tile);
    }
    if (c.hero) {                                       // 迷你趋势线：近 12 周，去强调色 + 本周用主色
      const w = DATA.weekly.slice(-12).map((d) => d.watu), sp = htmlEl("div", { class: "chart", style: "margin-top:6px" }, tile);
      const W = 240, H = 40, xs = scale(0, w.length - 1, 2, W - 6), ys = scale(Math.min(...w), Math.max(...w), H - 4, 4);
      const svg = svgEl("svg", { width: W, height: H, role: "img", "aria-label": "近 12 周 WATU 趋势" }, sp);
      svgEl("path", { d: w.map((v, i) => (i ? "L" : "M") + xs(i) + " " + ys(v)).join(""), style: "fill:none;stroke:var(--muted);stroke-width:2;stroke-linejoin:round" }, svg);
      svgEl("circle", { cx: xs(w.length - 1), cy: ys(w[w.length - 1]), r: 4, style: "fill:var(--s1);stroke:var(--surface);stroke-width:2" }, svg);
    }
    if (c.note) htmlEl("div", { class: "note", text: c.note }, tile);
  }
}
function renderTrends() {
  const ev = DATA.events;
  setText("t-weekly", T.weekly);
  legend("lg-weekly", [{ name: "WAU（周活跃）", color: "--s2" }, { name: "WATU（周活跃交易用户，北极星）", color: "--s1" }]);
  const wk = DATA.weekly, c1 = document.getElementById("c-weekly");
  lineChart(c1, { x: wk.map((d) => d.week_start), yMin: 0, yFmt: (v, axis) => (axis ? fmt.compact(v) : fmt.int(v)), endLabels: true,
    xLabel: (d) => d + " 那周", aria: T.weekly, bands: [{ start: ev[0].week, end: ev[0].week, label: ev[0].short }],
    series: [{ name: "WAU", color: "--s2", values: wk.map((d) => d.wau) }, { name: "WATU", color: "--s1", values: wk.map((d) => d.watu) }] });
  tableView(c1, [{ name: "周一", key: "week_start" }, { name: "WAU", key: "wau", fmt: fmt.int }, { name: "WATU", key: "watu", fmt: fmt.int },
    { name: "WATU/WAU", key: "watu_to_wau", fmt: (v) => fmt.pct(v) }, { name: "净手续费", key: "net_fee_revenue_usd", fmt: (v) => fmt.usd(v, 0) }], wk);
  setText("t-daily", T.daily);
  legend("lg-daily", [{ name: "DAU", color: "--muted" }, { name: "7 日均线", color: "--s1" }]);
  const dy = DATA.daily, c2 = document.getElementById("c-daily");
  lineChart(c2, { x: dy.map((d) => d.date), yMin: 0, yFmt: (v, axis) => (axis ? fmt.compact(v) : fmt.int(v)), aria: T.daily,
    bands: ev.map((e) => ({ start: e.start, end: e.end, label: e.short, anchor: e.anchor })),
    series: [{ name: "DAU", color: "--muted", values: dy.map((d) => d.dau) }, { name: "7 日均线", color: "--s1", values: dy.map((d) => d.dau_7d_avg) }] });
  tableView(c2, [{ name: "日期", key: "date" }, { name: "DAU", key: "dau", fmt: fmt.int }, { name: "7 日均线", key: "dau_7d_avg", fmt: (v) => fmt.x(v, 0) }], dy);
}
function renderFunnel() {
  setText("t-funnel", T.funnel);
  const el = document.getElementById("c-funnel");
  hbarChart(el, { rows: DATA.funnel, labelWidth: 110, bar: 20, groupGap: 10, fmt: (v) => fmt.pct(v), aria: T.funnel,
    series: [{ key: "pct_of_step1", name: "占开始注册", color: (r) => (r.biggest_drop ? "--s1" : "--muted") }],
    extra: (r) => [{ name: "人数", value: fmt.int(r.users) }, { name: "上一步转化", value: r.step_conversion === null ? "—" : fmt.pct(r.step_conversion) }] });
  tableView(el, [{ name: "步骤", key: "label" }, { name: "人数", key: "users", fmt: fmt.int }, { name: "占开始注册", key: "pct_of_step1", fmt: (v) => fmt.pct(v) },
    { name: "上一步转化", key: "step_conversion", fmt: (v) => fmt.pct(v) }], DATA.funnel);
}
function renderRetention() {
  setText("t-retention", T.retention);
  legend("lg-retention", [{ name: "越接近这个颜色 = 同一列里留存越高（每列单独定色阶）", kind: "rect", color: "--seq-hi" }, { name: "未满：观察期还不够", kind: "rect", color: "--na" }]);
  const cols = [{ key: "d1_retention", name: "D1" }, { key: "d7_retention", name: "D7" }, { key: "d14_retention", name: "D14" }, { key: "d30_retention", name: "D30" }];
  const el = document.getElementById("c-retention");
  heatmap(el, { rows: DATA.retention, cols, aria: T.retention });
  tableView(el, [{ name: "注册周", key: "cohort_week" }, { name: "人数", key: "cohort_size", fmt: fmt.int }].concat(cols.map((c) => ({ name: c.name, key: c.key, fmt: (v) => fmt.pct(v) }))), DATA.retention);
}
function renderChannels() {
  setText("t-channels", T.channels);
  setText("cv-channels", T.channels_caveat);
  legend("lg-channels", [{ name: "30 天窗口", kind: "rect", color: "--muted" }, { name: "90 天窗口（预算决策用）", kind: "rect", color: "--s1" }, { name: "回本线", kind: "dash" }]);
  const el = document.getElementById("c-channels");
  hbarChart(el, { rows: DATA.channels, labelWidth: 96, bar: 12, groupGap: 14, xAxis: true, fmt: (v) => fmt.x(v), aria: T.channels,
    refLines: [{ value: 1, label: "回本线 1.0" }],
    series: [{ key: "ltv_to_cac_30d", name: "30 天 LTV/CAC", color: "--muted" }, { key: "ltv_to_cac", name: "90 天 LTV/CAC", color: "--s1" }],
    extra: (r) => [{ name: "CAC", value: fmt.usd(r.cac) }, { name: "90 天人均净手续费", value: fmt.usd(r.ltv) }] });
  tableView(el, [{ name: "渠道", key: "label" }, { name: "CAC", key: "cac", fmt: (v) => fmt.usd(v) }, { name: "90 天 LTV", key: "ltv", fmt: (v) => fmt.usd(v) },
    { name: "LTV90/CAC", key: "ltv_to_cac", fmt: (v) => fmt.x(v) }, { name: "LTV30/CAC", key: "ltv_to_cac_30d", fmt: (v) => fmt.x(v) }], DATA.channels);
  setText("t-quality", T.quality);
  const q = document.getElementById("c-quality");
  q.replaceChildren();
  const box = htmlEl("div", { class: "table-scroll", style: "max-height:none" }, q);
  const table = htmlEl("table", {}, box);
  const cols = [["渠道", "label"], ["CAC", "cac", (v) => fmt.usd(v)], ["D30 留存", "d30", (v) => fmt.pct(v)],
    ["快进快出", "quick_cashout", (v) => fmt.pct(v)], ["第 8–29 天消失", "gone_after_d7", (v) => fmt.pct(v)], ["90 天人均净充值", "net_deposit", (v) => fmt.usd(v, 0)]];
  const tr = htmlEl("tr", {}, htmlEl("thead", {}, table));
  cols.forEach((c) => htmlEl("th", { text: c[0] }, tr));
  const tb = htmlEl("tbody", {}, table);
  for (const r of DATA.channels) {
    const row = htmlEl("tr", {}, tb);
    cols.forEach((c) => htmlEl("td", { text: c[2] ? c[2](r[c[1]]) : r[c[1]] }, row));
  }
  htmlEl("p", { class: "caveat", text: T.quality_caveat }, q);
}
function renderMonitor() {
  setText("t-monitor", T.monitor);
  setText("cv-monitor", T.monitor_caveat);
  legend("lg-monitor", [{ name: "注册完成率", color: "--s1" }, { name: "滞后基线", kind: "dash" }, { name: "告警日（比基线低 15pp 以上）", kind: "tri" }]);
  const box = document.getElementById("c-monitor");
  box.replaceChildren();
  const segs = [...new Set(DATA.monitor.map((r) => r.segment))];
  const inc = DATA.events.find((e) => e.kind === "incident");
  // 先把四个面板都放进网格、再画：否则第一个面板画的时候网格里只有它一个，会按整行宽度量尺寸
  const panels = segs.map(() => htmlEl("div", { class: "chart" }, box));
  segs.forEach((s, i) => monitorPanel(panels[i], s, DATA.monitor.filter((r) => r.segment === s),
    [{ start: inc.start, end: inc.end, label: inc.short }]));
  const al = document.getElementById("c-alerts");
  al.replaceChildren();
  const det = tableView(al, [{ name: "格子", key: "segment" }, { name: "指标", key: "metric_cn" }, { name: "开始", key: "start" }, { name: "结束", key: "end" },
    { name: "告警天数", key: "n_alert_days", flag: (r) => r.n_alert_days >= DATA.min_alert_days }, { name: "最低 z", key: "min_z", fmt: (v) => fmt.x(v, 1) },
    { name: "判定", key: "verdict", flag: (r) => r.n_alert_days >= DATA.min_alert_days }], DATA.alerts, "全部告警段（含单日波动）");
  det.open = true;
  det.classList.add("alerts");
  tableView(al, [{ name: "日期", key: "date" }, { name: "格子", key: "segment" }, { name: "开始注册", key: "started", fmt: fmt.int },
    { name: "完成率", key: "completion_rate", fmt: (v) => fmt.pct(v) }, { name: "基线", key: "baseline", fmt: (v) => fmt.pct(v) },
    { name: "告警", key: "alert", fmt: (v) => (v ? "是" : "否") }], DATA.monitor, "每日明细");
}
function renderExperiment() {
  setText("t-uplift", T.uplift);
  legend("lg-uplift", [{ name: "显著（Holm 校正后）", color: "--s1" }, { name: "不显著：CI 含 0", color: "--muted" }, { name: "事前约定的 MDE", kind: "dash" }]);
  const el = document.getElementById("c-uplift");
  ciChart(el, { rows: DATA.experiment, mde: DATA.mde_pp, mdeLabel: "事前 MDE " + fmt.pp(DATA.mde_pp, 0), aria: T.uplift });
  tableView(el, [{ name: "价值层", key: "label" }, { name: "实验组", key: "n_treatment", fmt: fmt.int }, { name: "对照组", key: "n_control", fmt: fmt.int },
    { name: "对照回流", key: "return_control", fmt: (v) => fmt.pct(v) }, { name: "实验回流", key: "return_treatment", fmt: (v) => fmt.pct(v) },
    { name: "提升", key: "uplift_pp", fmt: (v) => fmt.pp(v, 2) }, { name: "CI 下限", key: "ci_low_pp", fmt: (v) => fmt.pp(v, 2) },
    { name: "CI 上限", key: "ci_high_pp", fmt: (v) => fmt.pp(v, 2) }], DATA.experiment);
  setText("t-cost", T.cost);
  setText("cv-cost", T.cost_caveat);
  legend("lg-cost", [{ name: "召回：每多召回 1 人的券成本", kind: "rect", color: "--s1" }, { name: "拉新：每个注册用户的 CAC", kind: "rect", color: "--muted" }]);
  const c = document.getElementById("c-cost");
  hbarChart(c, { rows: DATA.cost, labelWidth: 120, bar: 20, groupGap: 10, xAxis: true, fmt: (v, axis) => fmt.usd(v, axis ? 0 : 2), aria: T.cost,
    series: [{ key: "usd", name: "USD/人", color: (r) => (r.kind === "recall" ? "--s1" : "--muted") }] });
  tableView(c, [{ name: "项目", key: "label" }, { name: "USD/人", key: "usd", fmt: (v) => fmt.usd(v) }, { name: "说明", key: "note" }], DATA.cost);
}

// ---------------- 主题切换：跟随系统 → 浅色 → 深色 ----------------
const THEMES = [["", "跟随系统"], ["light", "浅色"], ["dark", "深色"]];
let themeIdx = 0;
document.getElementById("theme-btn").addEventListener("click", () => {
  themeIdx = (themeIdx + 1) % THEMES.length;
  const [val, name] = THEMES[themeIdx];
  if (val) document.documentElement.setAttribute("data-theme", val); else document.documentElement.removeAttribute("data-theme");
  document.getElementById("theme-btn").textContent = "主题：" + name;
});

function renderAll() {
  renderHeader(); renderKpis(); renderTrends(); renderFunnel(); renderRetention(); renderChannels(); renderMonitor(); renderExperiment();
}
renderAll();
let resizeTimer = null;
window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(renderAll, 150); });
