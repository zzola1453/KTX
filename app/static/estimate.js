// 견적 검토: 견적서 업로드 → /estimate/review → 항목별 품셈 비교 표 → 실정보고서(F06)
"use strict";

const won = (v) => (v == null ? "-" : Math.round(v).toLocaleString("ko-KR"));
const pct = (v) => (v == null ? "-" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const VERDICT_CLASS = { 적정: "ok", 과다: "bad", 과소: "warn", "물량 확인 필요": "warn", "매칭 실패": "muted" };

$("#estForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("#estBtn");
  btn.disabled = true;
  btn.textContent = "검토 중…";
  try {
    const res = await request("/estimate/review", { method: "POST", body: new FormData(e.target) });
    if (!res.ok) throw new Error(await errorMessage(res));
    render(await res.json());
  } catch (err) {
    toast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "검토하기";
  }
});

function render(r) {
  const s = r.summary;
  const v = s.verdicts;
  const rows = r.items.map((it, i) => {
    const qty = it.qty_used ?? it.qty;
    const sub = it.split
      ? `<div class="muted small">1식 분해(품셈 비율): 재료 ${won(it.split.material)} · 노무 ${won(it.split.labor)} · 경비 ${won(it.split.expense)}${it.implied_qty ? ` · 품셈 단가로 약 ${it.implied_qty}${esc(it.std_unit)} 분량` : ""}</div>`
      : "";
    const trend = it.vendor_trend ? `<div class="muted small">이 업체 과거 ${it.vendor_trend.count}건 평균 ${pct(it.vendor_trend.avg_pct)}</div>` : "";
    const detail = it.detail ? `<details><summary class="muted small">산출 근거</summary><div class="small">${esc(it.basis || "")}<br>${it.detail.map(esc).join("<br>")}<br>공구손료: 노무비 × ${(r.standard.tool_rate * 100).toFixed(0)}%</div></details>` : "";
    return `<tr>
      <td>${i + 1}</td>
      <td><strong>${esc(it.name)}</strong> <span class="muted">${esc(it.spec || "")}</span>${sub}${trend}</td>
      <td>${it.std_name ? `${esc(it.std_name)}<div class="muted small">${esc(it.code)} · ${esc(it.match)}</div>${detail}` : '<span class="muted">-</span>'}</td>
      <td class="num">${it.lump && !it.qty_used ? `1 ${esc(it.unit || "식")}` : qty == null ? "-" : `${qty} ${esc(it.std_unit || it.unit || "")}`}</td>
      <td class="num">${won(it.amount)}</td>
      <td class="num">${won(it.std_amount)}</td>
      <td class="num">${pct(it.pct)}</td>
      <td><span class="verdict ${VERDICT_CLASS[it.verdict] || ""}">${esc(it.verdict)}</span></td>
    </tr>`;
  }).join("");
  $("#estResult").innerHTML = `
    <div class="kpis">
      <div class="card kpi"><small>견적 금액</small><strong>${won(s.amount)}</strong></div>
      <div class="card kpi"><small>비교 가능 항목 품셈 기준</small><strong>${won(s.std_amount)}</strong></div>
      <div class="card kpi"><small>기준 대비</small><strong>${pct(s.pct)}</strong></div>
      <div class="card kpi"><small>과다 / 과소 / 확인 필요</small><strong>${v["과다"]} / ${v["과소"]} / ${v["물량 확인 필요"] + v["매칭 실패"]}</strong></div>
    </div>
    <p class="muted small">기준: ${r.standard.year}년 품셈 · 노임 ${esc(r.standard.wage_source)} · 적정 범위 ±${(r.tolerance * 100).toFixed(0)}%</p>
    <div class="table-wrap"><table class="md-table est-table">
      <thead><tr><th>#</th><th>견적 항목</th><th>품셈 공종</th><th>수량</th><th>업체 금액</th><th>품셈 기준</th><th>차이</th><th>판정</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>
    <div class="actions"><button type="button" class="btn" id="reportBtn">실정보고서 만들기</button><span id="reportLinks"></span></div>`;
  $("#reportBtn").addEventListener("click", async () => {
    try {
      const f = await postJSON(`/estimate/review/${r.id}/report`, {});
      $("#reportLinks").innerHTML = ` <a class="file-btn primary" href="/reports/${f.id}/docx" download>Word 다운로드</a> <a class="file-btn" href="/reports/${f.id}/md" download>.md</a>`;
    } catch (err) {
      toast(err.message);
    }
  });
}
