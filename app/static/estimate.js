// 견적 검토: 견적서 업로드 → /estimate/review → 항목별 품셈 비교 표 → 실정보고서(F06)
"use strict";

const won = (v) => (v == null ? "-" : Math.round(v).toLocaleString("ko-KR"));
const pct = (v) => (v == null ? "-" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const VERDICT_CLASS = { 적정: "ok", 과다: "bad", 과소: "warn", "물량 확인 필요": "warn", "매칭 실패": "muted" };

// 경유 단가는 매주 바뀌어 서버 단가표에 두지 않는다. 마지막 입력값만 이 브라우저에 기억한다.
const DIESEL_KEY = "ko-chat:diesel";
try {
  const v = localStorage.getItem(DIESEL_KEY);
  if (v) $("#diesel").value = v;
} catch {}

$("#estForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const v = $("#diesel").value;
    if (v) localStorage.setItem(DIESEL_KEY, v);
  } catch {}
  if (!$("#diesel").value) e.target.diesel.disabled = true; // 빈 값은 보내지 않는다(서버가 단가표 기본값 사용)
  const btn = $("#estBtn");
  const auto = $("#autoAll").checked;
  btn.disabled = true;
  btn.textContent = auto ? "검토·분석·보고서 작성 중…" : "검토 중…";
  try {
    const body = new FormData(e.target);
    if (auto) {
      // 한 번에: 검토 결과 표 → 에이전트 진행 단계 → 원인 분석 → 보고서 파일 카드를 차례로 그린다
      const res = await request("/estimate/auto", { method: "POST", body });
      if (!res.ok) throw new Error(await errorMessage(res));
      for await (const { event, data } of readSSE(res.body)) {
        const ev = JSON.parse(data);
        if (event === "review") {
          render(ev);
          $("#agentBtn").disabled = true;
          $("#agentBtn").textContent = "조사 중…";
        } else if (event === "step") $("#agentSteps").appendChild(stepItem(ev));
        else if (event === "final") {
          renderAgent(ev);
          $("#agentBtn").disabled = false;
          $("#agentBtn").textContent = "다시 분석하기";
        } else if (event === "report") showReport(ev);
        else if (event === "error") throw new Error(ev.message);
      }
    } else {
      const res = await request("/estimate/review", { method: "POST", body });
      if (!res.ok) throw new Error(await errorMessage(res));
      render(await res.json());
    }
  } catch (err) {
    toast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "검토하기";
    e.target.diesel.disabled = false;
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
    const miss = it.missing ? `<div class="muted small">⚠ 기준에서 빠진 단가: ${it.missing.map(esc).join(", ")} (기준 금액이 그만큼 낮게 잡힘)</div>` : "";
    const trend = it.vendor_trend ? `<div class="muted small">이 업체 과거 ${it.vendor_trend.count}건 평균 ${pct(it.vendor_trend.avg_pct)}</div>` : "";
    const detail = it.detail ? `<details><summary class="muted small">산출 근거</summary><div class="small">${esc(it.basis || "")}<br>${it.detail.map(esc).join("<br>")}<br>공구손료: 노무비 × ${(r.standard.tool_rate * 100).toFixed(0)}%</div></details>` : "";
    return `<tr>
      <td>${i + 1}</td>
      <td><strong>${esc(it.name)}</strong> <span class="muted">${esc(it.spec || "")}</span>${sub}${miss}${trend}</td>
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
    <p class="muted small">기준: ${esc(r.standard.catalog_label || "표준품셈")} · ${r.standard.year}년 · 노임 ${esc(r.standard.wage_source)} · 자재 ${esc(r.standard.material_source)} · ${r.standard.diesel ? `경유 ${won(r.standard.diesel)}원/ℓ(${esc(r.standard.diesel_source)})` : "경유 단가 미입력"} · 적정 범위 ±${(r.tolerance * 100).toFixed(0)}%${r.standard.synthetic ? " · 가상 기준 자료" : ""}</p>
    <div class="table-wrap"><table class="md-table est-table">
      <thead><tr><th>#</th><th>견적 항목</th><th>품셈 공종</th><th>수량</th><th>업체 금액</th><th>품셈 기준</th><th>차이</th><th>판정</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>
    <section class="card agent-box">
      <div class="agent-head"><strong>원인 분석 (AI 에이전트 · 시제품)</strong>
        <button type="button" class="btn ghost" id="agentBtn">원인 분석하기</button></div>
      <p class="muted small">판정이 '적정'이 아닌 항목을 단가 분해·다른 공종 후보·업체 이력·매뉴얼로 조사합니다. 금액은 코드가 계산하고, 설명에 근거 없는 숫자가 있으면 버립니다.</p>
      <ol class="agent-steps" id="agentSteps"></ol>
      <div id="agentResult"></div>
    </section>
    <div class="actions"><button type="button" class="btn" id="reportBtn">실정보고서 만들기</button><span id="reportLinks"></span></div>`;
  if (r.agent) renderAgent(r.agent);
  $("#agentBtn").addEventListener("click", () => runAgent(r.id));
  $("#reportBtn").addEventListener("click", async () => {
    try {
      showReport(await postJSON(`/estimate/review/${r.id}/report`, {}));
    } catch (err) {
      toast(err.message);
    }
  });
}

// 실정보고서 파일 카드. 자동 생성분은 초안이므로 담당자 검토가 필요하다고 함께 적는다.
function showReport(f) {
  $("#reportBtn").textContent = "실정보고서 다시 만들기";
  $("#reportLinks").innerHTML = ` <a class="file-btn primary" href="/reports/${f.id}/docx" download>Word 다운로드</a> <a class="file-btn" href="/reports/${f.id}/md" download>.md</a>
    <span class="muted small">초안입니다. 원인 분석은 AI 보조 분석이라 담당자가 검토·수정한 뒤 결재하세요.</span>`;
}

// ── 원인 분석 에이전트: POST /estimate/review/{id}/agent (SSE step → final) ──
async function* readSSE(body) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value.replace(/\r\n?/g, "\n");
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let event = "message";
      const data = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
      }
      if (data.length) yield { event, data: data.join("\n") };
    }
  }
}

function stepItem(ev) {
  const li = document.createElement("li");
  const what = ev.tool === "search_manual" ? `“${esc(ev.query)}”` : ev.item ? `#${ev.item}` : "";
  li.innerHTML = `<details><summary><strong>${esc(ev.label)}</strong> ${what}${ev.auto ? ' <span class="muted small">(자동 보충)</span>' : ""}</summary><pre class="small">${esc(ev.observation)}</pre></details>`;
  return li;
}

function renderAgent(a) {
  const list = (a.analysis || []).map((l) => `<li>${esc(l.replace(/^- /, ""))}</li>`).join("");
  const qs = (a.questions || []).map((q) => `<li>${esc(q)}</li>`).join("");
  $("#agentResult").innerHTML = `
    ${a.note ? `<p>${esc(a.note)}</p>` : ""}
    ${list ? `<h3>항목별 원인</h3><ul class="agent-list">${list}</ul>` : ""}
    ${qs ? `<h3>업체 확인 요청 사항</h3><ul class="agent-list">${qs}</ul>` : ""}
    ${a.dropped?.length ? `<p class="muted small">근거 없는 숫자가 있어 버린 설명 ${a.dropped.length}줄 → 코드 문장으로 대체</p>` : ""}
    <p class="muted small">${esc(a.model || "")} · ${esc(a.date || "")} · 실정보고서에 '항목별 원인 분석'으로 들어갑니다.</p>`;
}

async function runAgent(id) {
  const btn = $("#agentBtn");
  const steps = $("#agentSteps");
  btn.disabled = true;
  btn.textContent = "조사 중…";
  steps.innerHTML = "";
  $("#agentResult").innerHTML = "";
  try {
    const res = await request(`/estimate/review/${id}/agent`, { method: "POST" });
    if (!res.ok) throw new Error(await errorMessage(res));
    for await (const { event, data } of readSSE(res.body)) {
      const ev = JSON.parse(data);
      if (event === "step") steps.appendChild(stepItem(ev));
      else if (event === "final") renderAgent(ev);
      else if (event === "error") throw new Error(ev.message);
    }
  } catch (err) {
    toast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "다시 분석하기";
  }
}
