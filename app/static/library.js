// 자료실: 원본 자료(Data/raw) 열람 + 사람 검수. ?f=<경로>#s-2.1 / #r-12 로 바로 연다.
"use strict";

const GROUPS = { upload: "올린 자료", manual: "매뉴얼", table: "표", form: "양식", quote: "견적서 예시", image: "그림", scenario: "시나리오", other: "기타" };
const groupOf = (k) => (k === "pdf" ? "manual" : k in GROUPS ? k : "other");
const STATUS = [["ok", "맞음"], ["wrong", "틀림"], ["unchecked", "미확인"]];
const fileUrl = (p) => "/files/" + p.split("/").map(encodeURIComponent).join("/");
const ext = (p) => p.split(".").pop().toLowerCase();

const tree = $("#tree");
const viewer = $("#viewer");
let items = [];
let cur = null; // 열린 파일 경로
let reviews = {}; // 섹션 → {status, note, user, updated}, 파일 전체는 ""

// ── 왼쪽 트리 ───────────────────────────────────
async function loadTree() {
  try {
    items = await getJSON("/library/tree");
  } catch (e) {
    tree.innerHTML = `<p class="error">${esc(e.message)}</p>`;
    return;
  }
  // 양식은 .docx만 보이고 같은 이름 .md는 미리보기로 쓴다
  const paths = new Set(items.map((i) => i.path));
  const shown = items.filter((i) => !(i.path.endsWith(".md") && paths.has(i.path.replace(/\.md$/, ".docx"))));
  tree.innerHTML = Object.entries(GROUPS).map(([k, label]) => {
    const list = shown.filter((i) => groupOf(i.kind) === k);
    if (!list.length) return "";
    return `<div class="tree-group"><h3>${label} <small>${list.length}</small></h3>${list.map((i) =>
      `<a href="?f=${encodeURIComponent(i.path)}" data-path="${esc(i.path)}" title="${esc(i.path)}">
        <span class="status-dot ${esc(i.review?.status || "")}" title="${i.review ? STATUS.find((s) => s[0] === i.review.status)?.[1] || "" : "검수 전"}"></span>
        <span class="name">${esc(i.name)}</span></a>`).join("")}</div>`;
  }).join("") || '<p class="muted">자료가 없습니다.</p>';
  markActive();
}

const markActive = () => $$("a[data-path]", tree).forEach((a) => a.classList.toggle("active", a.dataset.path === cur));

tree.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-path]");
  if (!a) return;
  e.preventDefault();
  history.pushState(null, "", `?f=${encodeURIComponent(a.dataset.path)}`);
  openFile(a.dataset.path, "");
});
addEventListener("popstate", fromUrl);
addEventListener("hashchange", () => scrollToHash(location.hash));

function fromUrl() {
  const f = new URLSearchParams(location.search).get("f");
  if (f) openFile(f, location.hash);
}

// ── 오른쪽 뷰어 ─────────────────────────────────
async function openFile(path, hash) {
  cur = path;
  markActive();
  if (matchMedia("(max-width: 768px)").matches) $("#treeBox").open = false;
  const name = path.split("/").pop();
  const e = ext(path);
  const dl = ["docx", "pdf", "csv", "xlsx", "txt"].includes(e) ? `<a class="file-btn" href="${fileUrl(path)}" download>${ICON.download}내려받기</a>` : "";
  const del = path.startsWith("uploads/") ? '<button type="button" class="file-btn" id="delUpload">삭제</button>' : "";
  viewer.innerHTML = `
    ${path.startsWith("synthetic/") ? '<div class="banner">임의 생성(가상) 자료 — 시스템 검증용이며 실제 규정·제원과 다를 수 있습니다.</div>' : ""}
    <div class="doc-head"><div><h1>${esc(name)}</h1><small class="muted">${esc(path)}</small></div>${dl}${del}</div>
    <div class="review-slot" data-sec=""></div>
    <div class="doc" id="doc"><div class="thinking">불러오는 중…</div></div>`;
  $("#delUpload")?.addEventListener("click", () => deleteUpload(path));
  const doc = $("#doc");
  try {
    if (e === "md") doc.innerHTML = renderMd(await fetchText(path), path);
    else if (e === "xlsx" || (e === "docx" && !path.includes("/forms/"))) doc.innerHTML = '<p class="muted">미리보기가 없는 형식입니다. 내려받아 확인하세요. 내용은 색인되어 채팅 근거로 쓰입니다.</p>';
    else if (e === "docx") doc.innerHTML = `<p class="muted">Word 양식의 미리보기입니다(같은 이름의 .md). 서식은 내려받은 파일에서 확인하세요.</p>
      <article class="paper answer">${renderMarkdown(await fetchText(path.replace(/\.docx$/i, ".md")))}</article>`;
    else if (e === "csv") renderCsv(doc, await fetchText(path));
    else if (e === "jsonl") doc.innerHTML = renderJsonl(await fetchText(path));
    else if (/^(png|jpe?g|gif|webp|svg)$/.test(e)) doc.innerHTML = `<figure><img src="${fileUrl(path)}" alt="${esc(name)}"></figure>`;
    else if (e === "pdf") doc.innerHTML = `<iframe class="pdf" src="${fileUrl(path)}" title="${esc(name)}"></iframe>`;
    else doc.innerHTML = `<pre class="raw">${esc(await fetchText(path))}</pre>`;
  } catch (ex) {
    doc.innerHTML = `<p class="error">${esc(ex.message)}</p>`;
  }
  $$("[data-sec]", doc).forEach((h) => h.insertAdjacentHTML("beforeend",
    `<button type="button" class="sec-review" data-for="${esc(h.dataset.sec)}" aria-label="${esc(h.dataset.sec)} 섹션 검수"><span class="status-dot"></span>검수</button>`));
  await loadReviews(path);
  scrollToHash(hash);
}

async function fetchText(path) {
  const res = await request(fileUrl(path)); // 서버가 꺼졌으면 'Failed to fetch' 대신 한국어 안내
  if (!res.ok) throw new Error(res.status === 404 ? "파일이 없습니다." : await errorMessage(res));
  return res.text();
}

// md 안 그림 경로(../images/X.png)는 md 파일 위치 기준으로 /files/… 로 바꾼다
function renderMd(src, path) {
  const base = new URL(fileUrl(path), location.origin);
  return `<div class="answer md">${renderMarkdown(src, {
    ids: true,
    img: (alt, href) => `<figure><img src="${esc(new URL(href, base).pathname)}" alt="${esc(alt)}" loading="lazy"><figcaption>${esc(alt)}</figcaption></figure>`,
  })}</div>`;
}

// 아직 생성하지 않은 그림은 파일 이름이 적힌 자리표시 상자로
viewer.addEventListener("error", (e) => {
  const img = e.target;
  if (img.tagName !== "IMG") return;
  const box = document.createElement("div");
  box.className = "img-missing";
  box.textContent = `그림 준비 중 · ${decodeURIComponent(img.src.split("/").pop())}`;
  img.replaceWith(box);
}, true);

function parseCsv(text) {
  const rows = [];
  let row = [], f = "", q = false;
  text = text.replace(/^﻿/, "");
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c !== '"') f += c;
      else if (text[i + 1] === '"') { f += '"'; i++; }
      else q = false;
    } else if (c === '"') q = true;
    else if (c === ",") { row.push(f); f = ""; }
    else if (c === "\n") { row.push(f); rows.push(row); row = []; f = ""; }
    else if (c !== "\r") f += c;
  }
  if (f || row.length) { row.push(f); rows.push(row); }
  return rows;
}

// 행 번호(r-1부터)는 머리글을 뺀 데이터 행 순서 = 색인 meta.row
function renderCsv(doc, text) {
  const [head, ...rows] = parseCsv(text).filter((r) => r.some(Boolean));
  doc.innerHTML = `<input type="search" class="csv-filter" placeholder="표에서 찾기 (코드·설비·증상…)" aria-label="표 검색">
    <div class="table-wrap"><table class="md-table csv">
      <thead><tr><th>#</th>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r, i) => `<tr id="r-${i + 1}"><td class="muted">${i + 1}</td>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody>
    </table></div>`;
  $(".csv-filter", doc).addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    $$("tbody tr", doc).forEach((tr) => { tr.hidden = !!q && !tr.textContent.toLowerCase().includes(q); });
  });
}

function renderJsonl(text) {
  const val = (v) => Array.isArray(v)
    ? `<ol>${v.map((x) => `<li>${esc(typeof x === "object" ? JSON.stringify(x) : x)}</li>`).join("")}</ol>`
    : esc(typeof v === "object" ? JSON.stringify(v) : v);
  return text.split("\n").filter((l) => l.trim()).map((line, i) => {
    let o;
    try { o = JSON.parse(line); } catch { return `<div class="card"><pre class="raw">${esc(line)}</pre></div>`; }
    const title = o.title || o.id || `${i + 1}번째 항목`;
    return `<div class="card jcard" id="r-${i + 1}"><h2>${esc(title)}</h2><dl>${Object.entries(o).filter(([k]) => k !== "title")
      .map(([k, v]) => `<dt>${esc(k)}</dt><dd>${val(v)}</dd>`).join("")}</dl></div>`;
  }).join("");
}

function scrollToHash(hash) {
  const el = hash && document.getElementById(decodeURIComponent(hash.slice(1)));
  if (!el) return;
  // 화면보다 긴 요소(좁은 화면의 표 행·긴 섹션)는 가운데로 맞추면 머리가 위로 잘린다
  el.scrollIntoView({ block: el.offsetHeight > innerHeight * 0.6 ? "start" : "center" });
  el.classList.remove("hl");
  void el.offsetWidth;
  el.classList.add("hl");
}

// ── 검수 ───────────────────────────────────────
// GET /library/review?path= 응답은 {섹션: 검수} 형태로 가정한다. 파일 전체는 "" (또는 file/_file) 키.
async function loadReviews(path) {
  let d = {};
  try { d = await getJSON(`/library/review?path=${encodeURIComponent(path)}`); } catch { /* 검수 기록 없음 */ }
  const { file, _file, sections, ...rest } = d || {};
  reviews = { ...rest, ...(sections || {}) };
  if (file || _file) reviews[""] = file || _file;
  if (path !== cur) return;
  $(".review-slot[data-sec='']", viewer).innerHTML = `<div class="review-file"><strong>파일 검수</strong>${reviewForm("")}</div>`;
  $$(".sec-review", viewer).forEach((b) => { $(".status-dot", b).className = `status-dot ${reviews[b.dataset.for]?.status || ""}`; });
}

function reviewForm(sec) {
  const r = reviews[sec];
  return `<form class="review" data-sec="${esc(sec)}">
    <div class="seg" role="group" aria-label="검수 상태">${STATUS.map(([v, l]) =>
      `<button type="button" class="${v}" data-v="${v}" aria-pressed="${r?.status === v}">${l}</button>`).join("")}</div>
    <input name="note" maxlength="2000" placeholder="메모 (틀린 내용·고칠 점)" value="${esc(r?.note || "")}" aria-label="검수 메모">
    <button type="submit" class="btn">저장</button>
    ${r ? `<small class="muted">${esc([r.user, (r.updated || "").replace("T", " ")].filter(Boolean).join(" · "))}</small>` : ""}
  </form>`;
}

viewer.addEventListener("click", (e) => {
  const seg = e.target.closest(".review .seg button");
  if (seg) {
    $$("button", seg.parentElement).forEach((b) => b.setAttribute("aria-pressed", String(b === seg)));
    return;
  }
  const btn = e.target.closest(".sec-review");
  if (btn) {
    const h = btn.closest("[data-sec]");
    const open = h.nextElementSibling?.matches(".review-slot") && h.nextElementSibling;
    if (open) { open.remove(); return; }
    h.insertAdjacentHTML("afterend", `<div class="review-slot">${reviewForm(btn.dataset.for)}</div>`);
  }
});

viewer.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const status = $(".seg [aria-pressed=true]", f)?.dataset.v;
  if (!status) { toast("맞음·틀림·미확인 중 하나를 고르세요."); return; }
  const sec = f.dataset.sec;
  try {
    await postJSON("/library/review", { path: cur, section: sec || null, status, note: f.note.value.trim() || null, user: getUser() });
    reviews[sec] = { status, note: f.note.value.trim(), user: getUser(), updated: new Date().toISOString().slice(0, 10) };
    toast("검수 결과를 저장했습니다.");
    if (sec) {
      $(`.sec-review[data-for="${CSS.escape(sec)}"] .status-dot`, viewer).className = `status-dot ${status}`;
      f.parentElement.remove();
    } else {
      const dot = $(`a[data-path="${CSS.escape(cur)}"] .status-dot`, tree);
      if (dot) dot.className = `status-dot ${status}`;
    }
  } catch (ex) {
    toast(ex.message);
  }
});

loadTree().then(fromUrl);

// ── 자료 올리기: 저장 후 서버가 전체 재색인 → 바로 채팅 근거로 쓰인다 ─────────
$("#uploadInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const label = $("#uploadLabel");
  label.classList.add("busy");
  label.firstChild.textContent = "색인 중…";
  try {
    const body = new FormData();
    body.append("file", file);
    const res = await request("/library/upload", { method: "POST", body });
    if (!res.ok) throw new Error(await errorMessage(res));
    const r = await res.json();
    toast(`올렸습니다. 이제 채팅에서 이 자료로 물어볼 수 있습니다. (${r.chunks}개 조각)`);
    await loadTree();
    history.pushState(null, "", `?f=${encodeURIComponent(r.path)}`);
    openFile(r.path, "");
  } catch (err) {
    toast(err.message);
  } finally {
    label.classList.remove("busy");
    label.firstChild.textContent = "자료 올리기";
    e.target.value = "";
  }
});

async function deleteUpload(path) {
  try {
    const res = await request(`/library/upload?path=${encodeURIComponent(path)}`, { method: "DELETE" });
    if (!res.ok) throw new Error(await errorMessage(res));
    toast("삭제했습니다. 이제 채팅 근거로 쓰이지 않습니다.");
    history.pushState(null, "", "/library");
    viewer.innerHTML = '<div class="viewer-empty"><h1>자료실</h1></div>';
    cur = null;
    loadTree();
  } catch (err) {
    toast(err.message);
  }
}
