// 훈련: 시나리오를 고르고 조치 순서를 적으면 /training/grade 가 채점한다.
"use strict";

let scenarios = [];
let diff = "";
let picked = null;

async function load() {
  try {
    scenarios = await getJSON("/training/scenarios");
  } catch (e) {
    $("#scenarios").innerHTML = `<p class="error">${esc(e.message)}</p>`;
    return;
  }
  const diffs = [...new Set(scenarios.map((s) => s.difficulty))];
  $("#diffFilter").innerHTML = ["", ...diffs].map((d) =>
    `<button type="button" data-d="${esc(d)}" aria-pressed="${d === diff}">${esc(d || "전체")}</button>`).join("");
  renderList();
}

function renderList() {
  const list = scenarios.filter((s) => !diff || s.difficulty === diff);
  $("#scenarios").innerHTML = list.map((s) => `<button type="button" class="card scenario${picked?.id === s.id ? " active" : ""}" data-id="${esc(s.id)}">
      <span class="badge">${esc(s.difficulty)}</span><strong>${esc(s.title)}</strong><span class="muted">${esc(s.situation)}</span>
    </button>`).join("") || '<p class="muted">시나리오가 없습니다.</p>';
}

$("#diffFilter").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  diff = b.dataset.d;
  $$("button", e.currentTarget).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  renderList();
});

$("#scenarios").addEventListener("click", (e) => {
  const b = e.target.closest(".scenario");
  if (!b) return;
  picked = scenarios.find((s) => s.id === b.dataset.id);
  renderList();
  $("#drillTitle").textContent = picked.title;
  $("#drillDiff").textContent = picked.difficulty;
  $("#drillSituation").textContent = picked.situation;
  $("#answer").value = "";
  $("#result").innerHTML = "";
  $("#drill").hidden = false;
  $("#drill").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#answer").focus({ preventScroll: true });
});

$("#answerForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("#gradeBtn");
  btn.disabled = true;
  btn.textContent = "채점 중…";
  try {
    const r = await postJSON("/training/grade", { id: picked.id, answer: $("#answer").value.trim(), user: getUser() });
    const tone = r.score >= 80 ? "ok" : r.score >= 50 ? "mid" : "low";
    const list = (xs, cls) => (xs.length ? `<ul class="marks ${cls}">${xs.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : '<p class="muted">없음</p>');
    const ref = r.url ? `<a class="btn ghost" href="${esc(r.url)}" target="_blank" rel="noopener">매뉴얼 ${esc(r.manual_ref || "원문")} 보기 ↗</a>` : r.manual_ref ? `<span class="muted">근거: ${esc(r.manual_ref)}</span>` : "";
    $("#result").innerHTML = `<div class="grade">
        <div class="gauge ${tone}" style="--p:${r.score}" role="img" aria-label="${r.score}점"><span>${r.score}<small>점</small></span></div>
        <p class="grade-feedback">${esc(r.feedback)}</p>
      </div>
      <div class="grade-cols">
        <div><h3>맞힌 단계</h3>${list(r.matched, "hit")}</div>
        <div><h3>빠진 단계</h3>${list(r.missed, "miss")}</div>
      </div>
      <h3>매뉴얼 기준 조치 순서</h3>
      <ol>${r.expected_steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
      ${ref}`;
    $("#result").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (ex) {
    $("#result").innerHTML = `<p class="error">${esc(ex.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "채점하기";
  }
});

load();
