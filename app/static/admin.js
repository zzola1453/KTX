// 사용 통계: GET /admin/stats 를 타일·막대로 보여준다. 차트 라이브러리 없이 인라인 SVG.
"use strict";

const fmt = (n) => Number(n || 0).toLocaleString("ko-KR");
const pct = (a, b) => (b ? `${Math.round((a / b) * 100)}%` : "–");
const when = (ts) => (ts ? new Date(typeof ts === "number" && ts < 1e12 ? ts * 1000 : ts).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "");

// 최근 30일 일별 질문 수. 빈 날은 0으로 채운다.
function dailyChart(byDay) {
  const days = [];
  const end = new Date();
  for (let i = 29; i >= 0; i--) {
    const d = new Date(end);
    d.setDate(end.getDate() - i);
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    days.push([key, byDay?.[key] || 0]);
  }
  const max = Math.max(1, ...days.map((d) => d[1]));
  const W = 20, BW = 14, H = 140, top = 16, base = H - 22;
  const bar = (x, h) => {
    if (!h) return "";
    const y = base - h, r = Math.min(4, h);
    return `M${x},${base}V${y + r}Q${x},${y} ${x + r},${y}H${x + BW - r}Q${x + BW},${y} ${x + BW},${y + r}V${base}Z`;
  };
  const marks = days.map(([k, n], i) => {
    const h = Math.round((n / max) * (base - top));
    return `<g class="bar-hit"><rect x="${i * W}" y="0" width="${W}" height="${base}" fill="transparent"/>
      <path d="${bar(i * W + 3, h)}" class="bar"/><title>${k}: ${n}건</title></g>`;
  }).join("");
  // 글자는 SVG 밖(HTML)에 둔다 — 폭에 맞춰 늘어나는 SVG 안에서는 글자가 찌그러진다
  const ticks = days.filter((_, i) => i % 5 === 4).map(([k]) => `<span>${k.slice(5).replace("-", "/")}</span>`).join("");
  return `<div class="chart-cap muted">최대 ${fmt(max)}건/일</div>
    <svg class="chart" viewBox="0 0 ${days.length * W} ${base}" preserveAspectRatio="none" role="img" aria-label="최근 30일 일별 질문 수, 최대 ${max}건">
      <line x1="0" x2="${days.length * W}" y1="${base}" y2="${base}" class="axis"/>${marks}</svg>
    <div class="chart-ticks muted">${ticks}</div>
    <details class="table-view"><summary>표로 보기</summary><div class="table-wrap"><table class="md-table">
      <thead><tr><th>날짜</th><th>질문 수</th></tr></thead>
      <tbody>${days.filter((d) => d[1]).map(([k, n]) => `<tr><td>${k}</td><td>${n}</td></tr>`).join("") || '<tr><td colspan="2">기록 없음</td></tr>'}</tbody>
    </table></div></details>`;
}

const ROUTE_NAMES = { manual: "매뉴얼 검색", error_code: "고장코드", report: "보고서", meta: "인사·안내", clarify: "되묻기" };

function hbars(obj, names = {}) {
  const rows = Object.entries(obj || {}).sort((a, b) => b[1] - a[1]).slice(0, 10);
  if (!rows.length) return '<p class="muted">기록 없음</p>';
  const max = rows[0][1] || 1;
  return `<ul class="hbars">${rows.map(([k, n]) => `<li title="${esc(k)}: ${n}건">
      <span class="hb-label">${esc(names[k] || k)}</span>
      <span class="hb-track"><span class="hb-fill" style="width:${(n / max) * 100}%"></span></span>
      <span class="hb-n">${fmt(n)}</span></li>`).join("")}</ul>`;
}

async function load() {
  const box = $("#stats");
  let s;
  try {
    s = await getJSON("/admin/stats");
  } catch (e) {
    $("#loading").outerHTML = `<p class="error">${esc(e.message)}</p>`;
    return;
  }
  const fb = s.feedback || {};
  const notFound = s.not_found_total ?? (s.not_found || []).length; // 목록이 잘려 오면 비율이 낮게 보일 수 있음
  $("#loading").remove();
  box.insertAdjacentHTML("beforeend", `
    <div class="kpis">
      <div class="card kpi"><small>전체 질문</small><strong>${fmt(s.total)}</strong></div>
      <div class="card kpi"><small>찾지 못함 비율</small><strong>${pct(notFound, s.total)}</strong><span class="muted">${fmt(notFound)}건</span></div>
      <div class="card kpi"><small>👍 도움됨</small><strong>${fmt(fb.up)}</strong></div>
      <div class="card kpi"><small>👎 부족함</small><strong>${fmt(fb.down)}</strong><span class="muted">만족 ${pct(fb.up || 0, (fb.up || 0) + (fb.down || 0))}</span></div>
    </div>
    <section class="card"><h2>일별 질문 수 (최근 30일)</h2>${dailyChart(s.by_day)}</section>
    <div class="grid2">
      <section class="card"><h2>질문 유형</h2>${hbars(s.by_route, ROUTE_NAMES)}</section>
      <section class="card"><h2>많이 인용된 문서</h2>${hbars(s.by_doc, Object.fromEntries(Object.keys(s.by_doc || {}).map((k) => [k, k.split("/").pop()])))}</section>
    </div>
    <div class="grid2">
      <section class="card"><h2>자주 묻는 질문</h2>${(s.top_questions || []).length
        ? `<ol class="plain-list">${s.top_questions.map((t) => `<li><span>${esc(t.q)}</span><span class="badge">${fmt(t.n)}</span></li>`).join("")}</ol>`
        : '<p class="muted">기록 없음</p>'}</section>
      <section class="card"><h2>찾지 못한 질문 <small class="muted">매뉴얼 보강 후보</small></h2>${(s.not_found || []).length
        ? `<ul class="plain-list">${s.not_found.map((t) => `<li><span>${esc(t.q)}</span><small class="muted">${esc(when(t.ts))}</small></li>`).join("")}</ul>`
        : '<p class="muted">없음</p>'}</section>
    </div>
    <section class="card"><h2>최근 의견</h2>${(fb.recent || []).length
      ? `<ul class="plain-list feedback">${fb.recent.map((f) => `<li>
          <span class="rating ${f.rating > 0 ? "up" : "down"}" aria-label="${f.rating > 0 ? "좋아요" : "싫어요"}">${f.rating > 0 ? "👍" : "👎"}</span>
          <span><strong>${esc(f.question)}</strong>${f.comment ? `<br>${esc(f.comment)}` : ""}</span>
          <small class="muted">${esc([f.user, when(f.ts)].filter(Boolean).join(" · "))}</small></li>`).join("")}</ul>`
      : '<p class="muted">없음</p>'}</section>`);
}

load();
