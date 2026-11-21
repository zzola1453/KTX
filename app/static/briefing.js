// 아침 안전교육 브리핑: 계획서 읽기(OCR) → 사람이 확인·수정 → 검토 결과·음성·영상
let plans = [];
let current = 0;
let codeNames = {};
const CODE_GROUP = /(건축|설비|공통|사무|승강)\s*[-‐–—~]\s*((?:\d+\s*[,.、·\s]\s*)*\d+)/g;

function parseCodes(text) {
  const out = [];
  for (const m of (text || "").matchAll(CODE_GROUP)) {
    for (const n of m[2].match(/\d+/g)) {
      const c = `${m[1]}-${parseInt(n, 10)}`;
      if (!out.includes(c)) out.push(c);
    }
  }
  return out;
}

function setStep(n) {
  $$("#steps span[data-s]").forEach((s) => (s.getAttribute("data-s") === String(n) ? s.setAttribute("aria-current", "step") : s.removeAttribute("aria-current")));
}

const busy = (msg) => `<p class="bf-busy"><span class="spinner" aria-hidden="true"></span>${esc(msg)}</p>`;
const lines = (s) => s.split("\n").map((x) => x.trim()).filter(Boolean);

function blankPlan() {
  return { no: "", site: "", supervisor: "", tasks: [], amount: "", date: "", workers: "", steps: [], methods: [], hazards: [], risk_text: "", risk_codes: [], rules: [], notes: "", pages: [] };
}

function fillForm(p) {
  const f = $("#planForm");
  for (const k of ["no", "site", "supervisor", "amount", "date", "workers", "risk_text", "notes"]) f[k].value = p[k] || "";
  for (const k of ["tasks", "steps", "methods"]) f[k].value = (p[k] || []).join("\n");
  f.rules.value = (p.rules || []).join(", ");
  f.hazards.value = (p.hazards || []).map((h) => [h.phase, h.hazard, h.measure].join(" | ")).join("\n");
  renderCodes();
}

function readForm() {
  const f = $("#planForm");
  const p = blankPlan();
  for (const k of ["no", "site", "supervisor", "amount", "date", "workers", "risk_text", "notes"]) p[k] = f[k].value.trim();
  for (const k of ["tasks", "steps", "methods"]) p[k] = lines(f[k].value);
  p.rules = f.rules.value.split(/[,，]/).map((x) => x.trim()).filter(Boolean);
  p.hazards = lines(f.hazards.value).map((l) => {
    const [a, b, c] = l.split("|").map((x) => x.trim());
    return c === undefined ? { phase: "", hazard: a || "", measure: b || "" } : { phase: a, hazard: b, measure: c };
  });
  p.risk_codes = parseCodes(p.risk_text);
  p.pages = (plans[current] || {}).pages || [];
  return p;
}

function renderCodes() {
  const codes = parseCodes($("#planForm").risk_text.value);
  $("#codeChips").innerHTML = codes.length
    ? codes.map((c) => `<span class="bf-code${codeNames[c] ? "" : " bad"}" title="${esc(codeNames[c] || "위험성평가표에 없는 코드")}">${esc(c)}${codeNames[c] ? " " + esc(codeNames[c]) : " ?"}</span>`).join("")
    : '<span class="hint">인식된 코드가 없습니다.</span>';
}

function renderTabs() {
  $("#planTabs").innerHTML = plans.length > 1
    ? `<div class="seg">${plans.map((p, i) => `<button type="button" data-i="${i}" aria-pressed="${i === current}">${i + 1}. ${esc(p.no || (p.tasks[0] || "계획서").slice(0, 20))}</button>`).join("")}</div>`
    : "";
}

function showEditor() {
  $("#editCard").hidden = false;
  renderTabs();
  fillForm(plans[current]);
  setStep(2);
  $("#editCard").scrollIntoView({ behavior: "smooth", block: "start" });
}

$("#planTabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-i]");
  if (!b) return;
  plans[current] = readForm();
  current = Number(b.dataset.i);
  renderTabs();
  fillForm(plans[current]);
});

$("#planForm").risk_text.addEventListener("input", renderCodes);

$("#blankBtn").addEventListener("click", () => {
  plans = [blankPlan()];
  current = 0;
  showEditor();
});

$("#readForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("#readBtn");
  btn.disabled = true;
  $("#readStatus").innerHTML = busy("계획서를 읽는 중입니다… (스캔본은 쪽당 수십 초)");
  try {
    const res = await request("/briefing/read", { method: "POST", body: new FormData(e.target) });
    if (!res.ok) throw new Error(await errorMessage(res));
    const data = await res.json();
    plans = data.plans.length ? data.plans : [blankPlan()];
    current = 0;
    $("#readStatus").innerHTML = `<p class="hint">${esc(data.file)}에서 계획서 ${data.plans.length}건을 읽었습니다. 원본과 대조해 고친 뒤 검토하세요.</p>`;
    showEditor();
  } catch (err) {
    $("#readStatus").innerHTML = `<p class="error">${esc(isNetError(err) ? NET_ERR : err.message)}</p>`;
  } finally {
    btn.disabled = false;
  }
});

$("#planForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const plan = readForm();
  plans[current] = plan;
  if (!plan.risk_codes.length && !confirm("위험성 평가 코드가 없습니다. 그래도 검토할까요?")) return;
  const btn = $("#reviewBtn");
  btn.disabled = true;
  $("#reviewStatus").innerHTML = busy("검토하고 교육자료를 만드는 중입니다…");
  try {
    const res = await postJSON("/briefing/review", { plan });
    renderResult(res);
    $("#reviewStatus").innerHTML = "";
    setStep(3);
  } catch (err) {
    $("#reviewStatus").innerHTML = `<p class="error">${esc(isNetError(err) ? NET_ERR : err.message)}</p>`;
  } finally {
    btn.disabled = false;
  }
});

function renderResult(r) {
  const sug = r.codes.filter((c) => c.suggested);
  const reviews = [
    ...r.step_review.map((x) => `<li><b>작업순서</b> ${esc(x)}</li>`),
    ...r.safety_review.map((x) => `<li><b>안전조치</b> ${esc(x)}</li>`),
    ...(r.unknown_codes.length ? [`<li><b>코드 확인</b> 위험성평가표에 없는 코드: ${r.unknown_codes.map(esc).join(", ")}</li>`] : []),
    ...(sug.length ? [`<li><b>추가 권고</b> ${sug.map((c) => `<span class="bf-code sug">${esc(c.code)} ${esc(c.name)}</span>`).join(" ")}</li>`] : []),
  ];
  const chems = r.codes.flatMap((c) => c.chemicals.map((x) => `<li><b>${esc(c.code)}</b> ${esc(x)}</li>`));
  $("#result").innerHTML = `
    <section class="card bf-section">
      <h2>③ 핵심 체크포인트</h2>
      <div>${r.checkpoints.map((c, i) => `<div class="bf-cp"><span class="n">${i + 1}</span><div><strong>${esc(c.title)}</strong> <span class="bf-code">${esc(c.code)}</span><p>${esc(c.detail)}</p></div></div>`).join("")}</div>
    </section>
    <section class="card bf-section">
      <h2>필수 보호구 · 공구</h2>
      <div class="bf-chips">${r.ppe.map((x) => `<span class="bf-chip">${esc(x)}</span>`).join("") || '<span class="hint">확인 필요</span>'}</div>
      ${r.tools.length ? `<div class="bf-chips" style="margin-top:8px">${r.tools.map((x) => `<span class="bf-chip tool">${esc(x)}</span>`).join("")}</div>` : ""}
    </section>
    <section class="card bf-section">
      <h2>작업순서 · 안전조치 검토</h2>
      <ul class="bf-review">${reviews.join("") || "<li>특이사항 없음</li>"}</ul>
      ${chems.length ? `<h2 style="margin-top:12px">물질안전보건자료(MSDS) · 장비 정보</h2><ul class="bf-review">${chems.join("")}</ul><p class="hint">화학물질은 해당 제품 MSDS의 취급·보호구·응급조치 항목을 작업 전 확인하세요.</p>` : ""}
    </section>
    <section class="card bf-section">
      <h2>교육자료</h2>
      <div class="bf-media" id="media"></div>
    </section>
    <section class="card bf-section bf-script">
      <h2>낭독 대본</h2>
      ${r.script_parts.map((p) => `<p>${esc(p)}</p>`).join("")}
    </section>
    <section class="card bf-section">
      <h2>위험성평가 세부 (계획서 코드 펼침)</h2>
      ${r.codes.map((c) => `<details class="bf-detail"><summary>${esc(c.code)} ${esc(c.name)}${c.suggested ? ' <span class="bf-code sug">추가 권고</span>' : ""}</summary>
        <div class="table-wrap"><table class="bf-table"><thead><tr><th>유해·위험요인</th><th>재해형태</th><th>안전보건조치</th></tr></thead><tbody>
        ${c.items.map((i) => `<tr><td>${esc(i.hazard)}</td><td>${esc(i.accident)}</td><td>${i.measures.map(esc).join("<br>")}</td></tr>`).join("")}
        </tbody></table></div>${c.rules.length ? `<p class="hint">관련 작업수칙: ${c.rules.map(esc).join(", ")}</p>` : ""}</details>`).join("")}
    </section>`;
  renderMedia(r.id, r.media);
  $("#result").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function renderMedia(id, media) {
  const box = $("#media");
  const docx = `<a class="btn ghost" href="/briefing/${id}/docx" download>브리핑 문서 (Word)</a>`;
  if (media.status === "pending") {
    box.innerHTML = `${docx}${busy("음성과 슬라이드 영상을 만드는 중입니다…")}`;
    setTimeout(async () => {
      try {
        renderMedia(id, await getJSON(`/briefing/${id}/status`));
      } catch {
        box.innerHTML = `${docx}<p class="error">상태를 확인하지 못했습니다.</p>`;
      }
    }, 3000);
    return;
  }
  if (media.status === "done") {
    const cards = Array.from({ length: media.cards || 0 }, (_, i) => `<img src="/briefing/${id}/card/${i}" alt="슬라이드 ${i + 1}" loading="lazy">`).join("");
    box.innerHTML = `<video controls preload="metadata" src="/briefing/${id}/mp4"></video>
      <audio controls preload="none" src="/briefing/${id}/wav"></audio>
      <div style="display:flex;gap:8px;flex-wrap:wrap">${docx}<a class="btn ghost" href="/briefing/${id}/mp4" download>영상 (mp4)</a><a class="btn ghost" href="/briefing/${id}/wav" download>음성 (wav)</a>${media.srt ? `<a class="btn ghost" href="/briefing/${id}/srt" download>자막 (srt)</a>` : ""}</div>
      <div class="bf-cards">${cards}</div>`;
    return;
  }
  const why = media.status === "error" ? `음성·영상을 만들지 못했습니다: ${esc(media.error || "")}` : "서버에 음성 합성(pyttsx3)이 없어 문서만 만들었습니다.";
  box.innerHTML = `${docx}<p class="hint">${why}</p>`;
}

getJSON("/briefing/codes").then((list) => { codeNames = Object.fromEntries(list.map((c) => [c.code, c.name])); renderCodes(); }).catch(() => {});
