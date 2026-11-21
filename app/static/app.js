// 코레일챗(ko-chat) 채팅 화면. 공통 도우미는 common.js(먼저 로드).
// 대화 목록은 브라우저 localStorage에, 대화 맥락(최근 4턴)은 서버 세션에 있다.
"use strict";

const KEY = "ko-chat:v1";

const store = {
  load() {
    try { return JSON.parse(localStorage.getItem(KEY)) || { convs: [], currentId: null }; }
    catch { return { convs: [], currentId: null }; }
  },
  save() {
    for (;;) {
      try { localStorage.setItem(KEY, JSON.stringify({ convs: state.convs, currentId: state.currentId })); return; }
      catch {
        // 용량 초과(약 5MB)는 대개 사진 썸네일 때문이다. 가장 오래된 사진부터 빼고 다시 저장한다.
        const m = state.convs.flatMap((c) => c.messages).find((x) => x.image);
        if (!m) return; // 사생활 보호 모드 등 — 메모리로만 동작
        delete m.image;
      }
    }
  },
};

const state = { ...store.load(), ctrl: null, image: null }; // image: 첨부 대기 중 {full, thumb}
const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
const current = () => state.convs.find((c) => c.id === state.currentId) || null;
const msgOf = (el) => current()?.messages.find((x) => `m-${x.id}` === el.closest(".msg")?.id);
const questionBefore = (m) => {
  const msgs = current()?.messages || [];
  return msgs.slice(0, msgs.indexOf(m)).reverse().find((x) => x.role === "user")?.content || "";
};

// ── 렌더링 ──────────────────────────────────────────
function sourceCard(s) {
  const page = s.page_label || s.page_start;
  const title = [s.section_no, s.section_title].filter(Boolean).join(" ") || "(섹션 미상)";
  const href = s.url || `/files/${encodeURI(s.source_file)}#page=${s.page_start}`;
  const label = /\.pdf$/i.test(s.source_file) ? `p.${esc(String(page))}` : "원문";
  const figs = (s.figures || []).map((u) =>
    `<button type="button" class="fig" data-src="${esc(u)}" aria-label="그림 크게 보기"><img src="${esc(u)}" loading="lazy" alt="근거 그림"></button>`).join("");
  return `<div class="source" data-ref="${s.ref}">
    <div class="source-top">
      <span class="n">${s.ref}</span>
      <span class="title">${esc(title)}</span>
      ${s.org && s.org !== "공통" ? `<span class="badge">${esc(s.org)}</span>` : ""}
      ${s.updated ? `<span class="badge new" title="최근 재색인에서 내용이 바뀐 섹션">개정 ${esc(s.updated)}</span>` : ""}
      <a class="src-open" href="${esc(href)}" target="_blank" rel="noopener" data-title="${esc(`${s.source_file.split("/").pop()} · ${title}`)}">${label} ↗</a>
    </div>
    ${s.section_path ? `<div class="source-path">${esc(s.section_path)}</div>` : ""}
    <div class="source-snippet">${esc(s.snippet)}</div>
    ${figs ? `<div class="figs">${figs}</div>` : ""}
  </div>`;
}

function caseCard(c) {
  const meta = [c.date, c.location, c.equipment].filter(Boolean).map(esc).join(" · ");
  return `<div class="source case">
    <div class="source-top">
      <span class="title">${meta || esc(c.id)}</span>
      ${c.error_code ? `<span class="badge">${esc(c.error_code)}</span>` : ""}
      ${c.url ? `<a class="src-open" href="${esc(c.url)}" target="_blank" rel="noopener" data-title="${esc(meta || c.id)}">보기 ↗</a>` : ""}
    </div>
    <div class="case-summary">${esc(c.summary)}</div>
    ${c.result || c.downtime_min != null ? `<div class="source-path">${c.result ? `결과: ${esc(c.result)}` : ""}${c.downtime_min != null ? ` · 지연 ${c.downtime_min}분` : ""}</div>` : ""}
  </div>`;
}

const fold = (cls, head, body) =>
  `<div class="sources ${cls}"><button type="button" class="sources-head">${ICON.chevron}${head}</button><div class="source-list">${body}</div></div>`;

// 보고서 요청(route=report) 답변에 붙는 파일 카드. 파일은 서버 Data/using/reports에 7일 보관된다.
function fileCard(f) {
  const base = `/reports/${encodeURIComponent(f.id)}`;
  return `<div class="file-card">
    <span class="file-icon">${ICON.doc}</span>
    <div class="file-meta"><strong>${esc(f.title)}</strong><small>Word 문서 · Markdown</small></div>
    <div class="file-actions">
      <button type="button" class="file-btn preview" data-id="${esc(f.id)}" data-title="${esc(f.title)}">미리보기</button>
      <a class="file-btn primary" href="${base}/docx" download>${ICON.download}Word</a>
      <a class="file-btn" href="${base}/md" download>.md</a>
    </div>
  </div>`;
}

function botInner(m) {
  if (m.pending && !m.content) return '<div class="thinking"><span class="cursor"></span>매뉴얼을 찾는 중…</div>';
  let html;
  if (!m.pending && m.found === false) {
    html = `<div class="notfound">${ICON.info}<div>${renderMarkdown(m.content)}</div></div>`;
  } else {
    html = `<div class="answer">${renderMarkdown(m.content)}</div>`;
  }
  if (!m.pending && m.file) html += fileCard(m.file);
  if (m.stopped) html += '<p class="error">응답을 중지했습니다.</p>';
  if (m.error) html += `<p class="error">${esc(m.error)}</p>`;
  if (!m.pending && m.warnings?.length) {
    html += `<div class="warnings" role="note">${ICON.warn}<ul>${m.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>`;
  }
  if (!m.pending && m.sources?.length) html += fold("", `출처 ${m.sources.length}개`, m.sources.map(sourceCard).join(""));
  if (!m.pending && m.cases?.length) html += fold("cases", `과거 유사 사례 ${m.cases.length}건`, m.cases.map(caseCard).join(""));
  if (!m.pending && m.content) {
    const took = m.elapsed != null ? `<span class="elapsed" title="질문을 보낸 뒤 답변이 끝날 때까지">${m.elapsed.toFixed(1)}초</span>` : "";
    const rated = (r) => (m.rating === r ? " on" : "");
    html += `<div class="actions">
      <button type="button" class="icon-btn copy" title="답변 복사" aria-label="답변 복사">${ICON.copy}</button>
      ${"speechSynthesis" in window ? `<button type="button" class="icon-btn speak" title="읽어주기" aria-label="답변 읽어주기">${ICON.speaker}</button>` : ""}
      <button type="button" class="icon-btn rate${rated(1)}" data-r="1" title="도움이 됐어요" aria-label="좋아요" aria-pressed="${m.rating === 1}">${ICON.up}</button>
      <button type="button" class="icon-btn rate${rated(-1)}" data-r="-1" title="틀렸거나 부족해요" aria-label="싫어요" aria-pressed="${m.rating === -1}">${ICON.down}</button>
      ${took}
    </div>`;
  }
  return html;
}

// innerHTML을 바꾼 뒤 DOM 후처리: 용어 툴팁, 번호 단계 체크리스트(A2)
function decorate(el, m) {
  const ans = $(".answer", el);
  if (m.pending || !ans) return;
  applyGlossary(ans);
  // 안내(meta)·되묻기 답변의 번호 목록은 기능 목록·선택지라 조치 단계가 아니다 (고장코드 답의 '조치' 목록은 단계)
  const steps = m.file || ["meta", "clarify"].includes(m.route) ? [] : $$(":scope > ol > li", ans);
  if (steps.length < 2) return;
  steps.forEach((li, i) => {
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.className = "step-check";
    cb.dataset.i = i;
    cb.checked = !!m.checked?.includes(i);
    cb.setAttribute("aria-label", `${i + 1}번째 단계 완료`);
    li.prepend(cb);
    li.classList.add("step");
    li.classList.toggle("done", cb.checked);
  });
  $(".actions", el)?.insertAdjacentHTML("beforeend", '<button type="button" class="file-btn report-btn">조치 보고서 만들기</button>');
}

function messageEl(m) {
  const el = document.createElement("div");
  el.id = `m-${m.id}`;
  if (m.role === "user") {
    el.className = "msg user";
    el.innerHTML = `<div class="bubble">${m.image ? `<img class="bubble-img" src="${esc(m.image)}" alt="첨부 사진">` : ""}${esc(m.content)}</div>`;
  } else {
    el.className = "msg bot";
    el.innerHTML = `<span class="logo avatar">ko</span><div class="body">${botInner(m)}</div>`;
    decorate(el, m);
  }
  return el;
}

function updateBot(m) {
  const el = document.getElementById(`m-${m.id}`);
  if (!el) return; // 다른 대화를 보고 있음
  const stick = nearBottom();
  $(".body", el).innerHTML = botInner(m);
  decorate(el, m);
  if (m.pending) {
    // 스트리밍 중에는 마지막 글자 뒤에 커서 표시
    const host = $(".answer", el);
    const last = host && ([...host.querySelectorAll("p, li")].at(-1) || host);
    last?.classList.add("cursor");
  }
  if (stick) scrollToBottom();
}

const thread = $("#thread");
const nearBottom = () => thread.scrollHeight - thread.scrollTop - thread.clientHeight < 120;
const scrollToBottom = () => { thread.scrollTop = thread.scrollHeight; };

function renderThread() {
  const conv = current();
  thread.replaceChildren();
  if (!conv || !conv.messages.length) {
    thread.append($("#emptyTpl").content.cloneNode(true));
    return;
  }
  for (const m of conv.messages) thread.append(messageEl(m));
  requestAnimationFrame(() => { thread.style.scrollBehavior = "auto"; scrollToBottom(); thread.style.scrollBehavior = ""; });
}

function groupLabel(ts) {
  const day = 86400000;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  if (ts >= today.getTime()) return "오늘";
  if (ts >= today.getTime() - day) return "어제";
  if (ts >= today.getTime() - 7 * day) return "지난 7일";
  return "이전";
}

const recentConvs = () => state.convs.filter((c) => c.messages.length).sort((a, b) => b.updatedAt - a.updatedAt);

function renderHistory() {
  const nav = $("#history");
  nav.replaceChildren();
  let lastLabel = null;
  for (const c of recentConvs()) {
    const label = groupLabel(c.updatedAt);
    if (label !== lastLabel) {
      const h = document.createElement("h3");
      h.textContent = label;
      nav.append(h);
      lastLabel = label;
    }
    const row = document.createElement("div");
    row.className = "conv" + (c.id === state.currentId ? " active" : "");
    row.innerHTML = `<a href="#" data-id="${c.id}" title="${esc(c.title)}">${esc(c.title)}</a>
      <button type="button" class="del" data-id="${c.id}" aria-label="대화 삭제" title="삭제">${ICON.trash}</button>`;
    nav.append(row);
  }
}

// ── 용어 툴팁: /glossary 용어의 답변 내 첫 등장에 <abbr title> ─────
let glossary = [];
const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
getJSON("/glossary").then((items) => {
  glossary = items.flatMap((g) => [g.term, g.abbr].filter(Boolean).map((t) => ({
    t,
    def: t === g.term ? g.definition : `${g.term}: ${g.definition}`,
    // 영문 약어는 단어 경계에서만 (ATS가 ATSC 안에서, PT가 고장코드 PT-01 안에서 걸리지 않게)
    re: /^[A-Za-z0-9-]+$/.test(t) ? new RegExp(`(?<![A-Za-z0-9-])${escRe(t)}(?![A-Za-z0-9-])`) : null,
  }))).sort((a, b) => b.t.length - a.t.length);
  if (!state.ctrl) renderThread();
}).catch(() => { /* 용어집 없음 — 툴팁 없이 동작 */ });

function applyGlossary(root) {
  // ponytail: 용어마다 텍스트 노드를 다시 훑는다(용어 수 × 노드 수). 용어집이 수천 개가 되면 정규식 하나로 합칠 것.
  for (const g of glossary) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.parentElement.closest("code, a, button, abbr") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    for (let n; (n = walker.nextNode());) {
      const i = g.re ? n.data.search(g.re) : n.data.indexOf(g.t);
      if (i < 0) continue;
      const hit = n.splitText(i);
      hit.splitText(g.t.length);
      const ab = document.createElement("abbr");
      ab.title = g.def;
      ab.tabIndex = 0;
      ab.textContent = g.t;
      hit.replaceWith(ab);
      break;
    }
  }
}

// ── 대화 조작 ──────────────────────────────────────
function newChat() {
  if (state.ctrl) return;
  state.currentId = null;
  store.save();
  renderHistory();
  renderThread();
  closeNav();
  input.focus();
}

function openConv(id) {
  if (state.ctrl) return;
  state.currentId = id;
  store.save();
  renderHistory();
  renderThread();
  closeNav();
}

// 사이트 디자인에 맞춘 확인 대화상자. <dialog method="dialog">라 누른 버튼의 value가
// returnValue로 들어오고, Esc로 닫으면 빈 문자열이 되므로 '취소'와 같게 처리된다.
function askConfirm({ title, body, okText }) {
  const dlg = $("#confirmModal");
  if (typeof dlg?.showModal !== "function") return Promise.resolve(confirm(`${title}\n\n${body}`));
  $("#confirmTitle", dlg).textContent = title;
  $("#confirmBody", dlg).textContent = body;
  $("#confirmOk", dlg).textContent = okText;
  dlg.returnValue = "";
  return new Promise((resolve) => {
    dlg.addEventListener("close", () => resolve(dlg.returnValue === "ok"), { once: true });
    dlg.showModal();
  });
}

async function deleteConv(id) {
  if (state.ctrl && id === state.currentId) return;
  // 대화는 이 브라우저의 localStorage에만 있다. 어디서 지워지는지 문구로 알린다.
  const ok = await askConfirm({
    title: "대화를 삭제할까요?",
    body: "이 브라우저에서만 지워지며, 되돌릴 수 없습니다.",
    okText: "삭제",
  });
  if (!ok) return;
  state.convs = state.convs.filter((c) => c.id !== id);
  if (state.currentId === id) state.currentId = null;
  store.save();
  renderHistory();
  renderThread();
}

// fetch 응답 본문을 SSE 이벤트로 나눈다 (EventSource는 POST를 못 쓰므로 직접 파싱).
async function* readSSE(body) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  let tail = ""; // 청크 경계에 걸린 \r
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    let s = tail + value;
    tail = s.endsWith("\r") ? "\r" : "";
    if (tail) s = s.slice(0, -1);
    buf += s.replace(/\r\n?/g, "\n");
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let event = "message";
      const data = [];
      for (const line of block.split("\n")) {
        if (!line || line.startsWith(":")) continue;
        const j = line.indexOf(":");
        const field = j < 0 ? line : line.slice(0, j);
        let val = j < 0 ? "" : line.slice(j + 1);
        if (val.startsWith(" ")) val = val.slice(1);
        if (field === "event") event = val;
        else if (field === "data") data.push(val);
      }
      if (data.length) yield { event, data: data.join("\n") };
    }
  }
}

async function send(question, image = null) {
  question = question.trim();
  if (!question || state.ctrl) return;

  let conv = current();
  if (!conv) {
    conv = { id: uid(), title: question.slice(0, 40), sessionId: null, messages: [], updatedAt: Date.now() };
    state.convs.push(conv);
    state.currentId = conv.id;
    thread.replaceChildren();
  }
  // localStorage에는 작은 썸네일만 남긴다(원본 data URL은 수 MB)
  const user = { id: uid(), role: "user", content: question, image: image?.thumb };
  const bot = { id: uid(), role: "bot", content: "", sources: [], found: true, pending: true };
  conv.messages.push(user, bot);
  conv.updatedAt = Date.now();
  store.save();
  renderHistory();
  thread.append(messageEl(user), messageEl(bot));
  scrollToBottom();

  state.ctrl = new AbortController();
  setBusy(true);
  const t0 = performance.now();
  let frame = 0;
  let gotSources = false;
  const body = { question, session_id: conv.sessionId, user: getUser() };
  if (image) body.image = image.full;
  if (formSel.value) body.form = formSel.value;
  try {
    const res = await request("/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: state.ctrl.signal,
    });
    if (!res.ok) throw new Error(await errorMessage(res));
    for await (const ev of readSSE(res.body)) {
      if (ev.event === "meta") {
        const d = JSON.parse(ev.data);
        conv.sessionId = d.session_id;
        bot.route = d.route;
      } else if (ev.event === "token") {
        bot.content += ev.data;
        if (!frame) frame = requestAnimationFrame(() => { frame = 0; updateBot(bot); });
      } else if (ev.event === "sources") {
        const d = JSON.parse(ev.data);
        bot.found = d.found;
        bot.sources = d.sources;
        bot.file = d.file || null;
        bot.warnings = d.warnings || [];
        bot.cases = d.cases || [];
        gotSources = true;
      }
    }
    if (!gotSources) bot.error = "응답이 중간에 끊겼습니다. 다시 시도해 주세요.";
  } catch (e) {
    if (e.name === "AbortError") bot.stopped = true;
    else if (isNetError(e)) bot.error = "답변 중 서버 연결이 끊겼습니다. 잠시 후 다시 질문해 주세요."; // 스트림 도중 끊김
    else bot.error = e.message;
    if (!bot.stopped) checkHealth();
  } finally {
    cancelAnimationFrame(frame);
    bot.pending = false;
    bot.elapsed = (performance.now() - t0) / 1000;
    if (!bot.content && bot.error) bot.found = true; // 오류는 '찾을 수 없음' 박스로 표시하지 않음
    state.ctrl = null;
    conv.updatedAt = Date.now();
    store.save();
    setBusy(false);
    updateBot(bot);
  }
}

// ── 입력창·UI 상태 ───────────────────────────────────
const input = $("#input");
const sendBtn = $("#send");
const formSel = $("#formSel");

function setBusy(busy) {
  sendBtn.classList.toggle("stop", busy);
  sendBtn.setAttribute("aria-label", busy ? "응답 중지" : "보내기");
  syncSend();
}
const syncSend = () => { sendBtn.disabled = !state.ctrl && !input.value.trim() && !state.image; };

function autosize() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 200) + "px";
}

function submit() {
  if (state.ctrl) { state.ctrl.abort(); return; }
  const image = state.image;
  const q = input.value.trim() || (image ? "사진 속 설비 상태를 보고 조치 방법을 알려줘" : "");
  if (!q) return;
  input.value = "";
  setImage(null);
  autosize();
  send(q, image);
}

$("#composer").addEventListener("submit", (e) => { e.preventDefault(); submit(); });
input.addEventListener("input", () => { autosize(); syncSend(); });
input.addEventListener("keydown", (e) => {
  // 한글 조합 중 Enter는 글자 확정이므로 전송하지 않는다
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault();
    if (!state.ctrl) submit();
  }
});

function insertText(text) {
  if (!text) return;
  input.value = input.value ? `${input.value.trimEnd()} ${text}` : text;
  autosize();
  syncSend();
  input.focus();
}

// ── 사진 첨부: 긴 변 1280px JPEG로 줄여 보낸다 ──────────────
async function downscale(file, max, quality) {
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const s = Math.min(1, max / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement("canvas");
    c.width = Math.round(img.naturalWidth * s);
    c.height = Math.round(img.naturalHeight * s);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    return c.toDataURL("image/jpeg", quality);
  } finally {
    URL.revokeObjectURL(url);
  }
}

function setImage(img) {
  state.image = img;
  const box = $("#attachPreview");
  box.hidden = !img;
  if (img) $("img", box).src = img.thumb;
  syncSend();
}

$("#attachBtn").addEventListener("click", () => $("#photoInput").click());
$("#photoInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    setImage({ full: await downscale(file, 1280, 0.85), thumb: await downscale(file, 320, 0.7) });
  } catch {
    toast("사진을 읽을 수 없습니다.");
  }
});
$("#attachRemove").addEventListener("click", () => setImage(null));

// ── 음성 입력: 서버 /stt(MediaRecorder) → 없으면 브라우저 음성 인식 ──────
// 녹음 중 음량을 보고 말이 끝나면(무음이 silenceMs 이어지면) 스스로 멈춘다. 설정은 이 브라우저에만 저장.
const mic = $("#micBtn");
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let sttMode = navigator.mediaDevices?.getUserMedia && window.MediaRecorder ? "server" : SR ? "web" : null;
let listening = null; // 진행 중인 MediaRecorder 또는 SpeechRecognition
mic.hidden = !sttMode;
$("#micSettingsBtn").hidden = !navigator.mediaDevices?.getUserMedia;

const MIC_KEY = "ko-chat:mic";
const micCfg = (() => {
  const def = { deviceId: "", autoStop: true, silenceMs: 1500, autoSend: false };
  try { return { ...def, ...JSON.parse(localStorage.getItem(MIC_KEY)) }; } catch { return def; }
})();
const saveMic = () => { try { localStorage.setItem(MIC_KEY, JSON.stringify(micCfg)); } catch { /* 무시 */ } };
const NO_SPEECH_MS = 8000; // 말을 시작하지 않으면 이만큼 듣고 멈춘다
const MAX_MS = 60000;
const MIN_LEVEL = 0.015; // 말소리로 보는 최소 음량(RMS). 주변 소음이 크면 소음의 3배를 기준으로 올린다

function setMic(on) {
  mic.classList.toggle("on", on);
  mic.setAttribute("aria-label", on ? "음성 입력 끝내기" : "음성으로 입력");
  mic.title = on ? "듣는 중 — 말을 멈추면 자동으로 끝납니다 (누르면 바로 끝냄)" : "음성 입력";
  if (!on) mic.style.removeProperty("--lvl");
}

mic.addEventListener("click", () => {
  if (listening) { listening.stop(); return; }
  if (sttMode === "server") startRecorder();
  else startWebSpeech();
});

async function openMicStream() {
  const audio = micCfg.deviceId ? { deviceId: { exact: micCfg.deviceId } } : true;
  try {
    return await navigator.mediaDevices.getUserMedia({ audio });
  } catch (e) {
    if (micCfg.deviceId && (e.name === "OverconstrainedError" || e.name === "NotFoundError")) {
      micCfg.deviceId = ""; saveMic(); // 고른 마이크가 빠졌으면 기본 마이크로
      toast("선택한 마이크를 찾을 수 없어 기본 마이크를 씁니다.");
      return navigator.mediaDevices.getUserMedia({ audio: true });
    }
    throw e;
  }
}

// 스트림 음량(RMS 0~1)을 100ms마다 onLevel로 넘긴다. 돌려준 함수를 부르면 멈춤
function watchLevel(stream, onLevel) {
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const an = ctx.createAnalyser();
  an.fftSize = 2048;
  ctx.createMediaStreamSource(stream).connect(an);
  const buf = new Float32Array(an.fftSize);
  const id = setInterval(() => {
    an.getFloatTimeDomainData(buf);
    let sum = 0;
    for (const v of buf) sum += v * v;
    onLevel(Math.sqrt(sum / buf.length));
  }, 100);
  return () => { clearInterval(id); ctx.close(); };
}

async function startRecorder() {
  let stream;
  try { stream = await openMicStream(); }
  catch {
    if (SR) { sttMode = "web"; startWebSpeech(); } else toast("마이크를 사용할 수 없습니다. 마이크 설정과 브라우저 권한을 확인하세요.");
    return;
  }
  const chunks = [];
  const rec = new MediaRecorder(stream);
  const t0 = Date.now();
  let floor = null, spoke = false, quietSince = null, peak = 0;
  const stopWatch = watchLevel(stream, (lvl) => {
    peak = Math.max(peak, lvl);
    mic.style.setProperty("--lvl", Math.min(1, lvl * 12).toFixed(2));
    const now = Date.now();
    if (now - t0 < 300) { floor = Math.max(floor ?? 0, lvl); return; } // 처음 0.3초로 주변 소음 측정
    const speaking = lvl > Math.max(MIN_LEVEL, (floor ?? 0) * 3);
    if (speaking) { spoke = true; quietSince = null; } else quietSince ??= now;
    if (rec.state !== "recording") return;
    if ((micCfg.autoStop && spoke && quietSince !== null && now - quietSince >= micCfg.silenceMs) || (!spoke && now - t0 >= NO_SPEECH_MS) || now - t0 >= MAX_MS) {
      rec.stop();
    }
  });
  rec.ondataavailable = (e) => chunks.push(e.data);
  rec.onstop = async () => {
    stopWatch();
    stream.getTracks().forEach((t) => t.stop());
    listening = null;
    setMic(false);
    if (!spoke) {
      toast(peak < 0.005 ? "마이크 입력이 없습니다. '마이크 설정'에서 마이크를 바꿔 보세요." : "말소리가 들리지 않았습니다. 다시 눌러 말씀해 주세요.");
      return;
    }
    const fd = new FormData();
    fd.append("audio", new Blob(chunks, { type: rec.mimeType || "audio/webm" }), "voice.webm");
    mic.classList.add("busy");
    try {
      const res = await request("/stt", { method: "POST", body: fd });
      if (res.status === 501 || res.status === 404) {
        sttMode = SR ? "web" : null;
        mic.hidden = !sttMode;
        toast(SR ? "서버 음성 인식이 없어 브라우저 인식으로 바꿉니다. 다시 말씀해 주세요." : "음성 인식을 사용할 수 없습니다.");
        if (SR) startWebSpeech();
        return;
      }
      if (!res.ok) throw new Error(await errorMessage(res));
      voiceText((await res.json()).text?.trim());
    } catch (e) {
      toast(e.message);
    } finally {
      mic.classList.remove("busy");
    }
  };
  rec.start(250);
  listening = rec;
  setMic(true);
}

function voiceText(text) {
  if (!text) { toast("음성을 알아듣지 못했습니다. 마이크 가까이에서 다시 말씀해 주세요."); return; }
  insertText(text);
  if (micCfg.autoSend && !state.ctrl) submit();
}

function startWebSpeech() {
  const r = new SR();
  r.lang = "ko-KR";
  r.interimResults = false; // 브라우저 인식은 말이 끝나면 스스로 멈춘다
  r.onresult = (e) => voiceText(e.results[0][0].transcript);
  r.onerror = (e) => {
    if (e.error === "no-speech" || e.error === "aborted") return;
    toast(e.error === "network" ? "브라우저 음성 인식은 인터넷 연결이 필요합니다. 관리자에게 서버 음성 인식(faster-whisper) 설치를 요청하세요."
      : e.error === "not-allowed" || e.error === "service-not-allowed" ? "마이크 권한이 막혀 있습니다. 주소창 왼쪽 자물쇠 아이콘에서 마이크를 허용하세요."
      : "음성 인식에 실패했습니다. 다시 눌러 말씀해 주세요.");
  };
  r.onend = () => { listening = null; setMic(false); };
  try { r.start(); listening = r; setMic(true); } catch { toast("음성 인식을 시작할 수 없습니다."); }
}

// ── 마이크 설정: 장치 선택·입력 음량 확인·자동 끝냄 ─────────
const micModal = $("#micModal");
let stopTest = null;

async function micTest() {
  stopTest?.();
  stopTest = null;
  const hint = $("#micHint"), bar = $("#micLevel");
  let stream;
  try { stream = await openMicStream(); }
  catch (e) {
    hint.textContent = e.name === "NotAllowedError" ? "마이크 권한이 막혀 있습니다. 주소창 왼쪽 자물쇠 아이콘에서 마이크를 허용하세요."
      : e.name === "NotReadableError" ? "다른 프로그램(화상회의 등)이 마이크를 쓰고 있습니다. 그 프로그램을 닫고 다시 여세요."
      : "마이크를 찾을 수 없습니다. 마이크가 연결돼 있는지 확인하세요.";
    return;
  }
  // 권한을 받은 뒤라야 장치 이름이 보인다
  const sel = $("#micDevice");
  const devs = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput" && d.deviceId !== "default");
  sel.innerHTML = '<option value="">기본 마이크</option>' +
    devs.map((d, i) => `<option value="${esc(d.deviceId)}">${esc(d.label || `마이크 ${i + 1}`)}</option>`).join("");
  sel.value = devs.some((d) => d.deviceId === micCfg.deviceId) ? micCfg.deviceId : "";
  let peak = 0;
  const stop = watchLevel(stream, (lvl) => {
    peak = Math.max(peak * 0.97, lvl);
    bar.style.width = `${Math.min(100, lvl * 1200)}%`;
    hint.textContent = peak < 0.005 ? "소리가 들어오지 않습니다. 다른 마이크를 골라 보세요."
      : peak < MIN_LEVEL ? "소리가 작습니다. 마이크에 더 가까이 말하거나 Windows 마이크 볼륨을 올리세요."
      : "잘 들립니다.";
  });
  stopTest = () => { stop(); stream.getTracks().forEach((t) => t.stop()); };
}

$("#micThresh").style.left = `${Math.min(100, MIN_LEVEL * 1200)}%`;
$("#micSettingsBtn").addEventListener("click", () => {
  if (listening) listening.stop();
  $("#micAutoStop").checked = micCfg.autoStop;
  $("#micSilence").value = String(micCfg.silenceMs);
  $("#micAutoSend").checked = micCfg.autoSend;
  micModal.showModal();
  micTest();
});
$("#micDevice").addEventListener("change", (e) => { micCfg.deviceId = e.target.value; saveMic(); micTest(); });
$("#micAutoStop").addEventListener("change", (e) => { micCfg.autoStop = e.target.checked; saveMic(); });
$("#micSilence").addEventListener("change", (e) => { micCfg.silenceMs = Number(e.target.value); saveMic(); });
$("#micAutoSend").addEventListener("change", (e) => { micCfg.autoSend = e.target.checked; saveMic(); });
micModal.addEventListener("close", () => { stopTest?.(); stopTest = null; });

// ── 답변 위 동작(클릭 위임) ─────────────────────────────
let speakingId = null;
function speak(m) {
  const again = speakingId === m.id;
  speechSynthesis.cancel();
  speakingId = null;
  if (again) return; // 읽는 중에 다시 누르면 멈춤
  const u = new SpeechSynthesisUtterance(plainText(m.content));
  u.lang = "ko-KR";
  u.onend = () => { if (speakingId === m.id) speakingId = null; };
  speakingId = m.id;
  speechSynthesis.speak(u);
}

async function sendFeedback(m, rating, comment = null) {
  const conv = current();
  try {
    await postJSON("/feedback", {
      session_id: conv?.sessionId,
      question: questionBefore(m).slice(0, 2000),
      answer: m.content.slice(0, 20000),
      rating,
      comment,
      chunk_ids: (m.sources || []).map((s) => s.chunk_id),
      route: m.route || null,
      user: getUser(),
    });
    m.rating = rating;
    store.save();
    updateBot(m);
    toast("의견을 보냈습니다. 고맙습니다.");
  } catch (e) {
    toast(e.message);
  }
}

// 체크한 단계만 "조치 완료: 1) …, 2) …"로 붙여 보고서 요청을 보낸다.
function requestReport(el, m) {
  const done = $$(".answer > ol > li.step", el).filter((li) => $(".step-check", li).checked).map((li) => {
    const c = li.cloneNode(true);
    c.querySelectorAll("input, .cite, ol, ul").forEach((x) => x.remove());
    return c.textContent.replace(/\s+/g, " ").trim();
  });
  const topic = questionBefore(m).replace(/[?？.\s]+$/, "").split("\n")[0];
  let q = `${topic} 조치 보고서 작성해줘`;
  if (done.length) q += `\n조치 완료: ${done.map((t, i) => `${i + 1}) ${t}`).join(", ")}`;
  send(q.slice(0, 2000));
}

// ── 출처 원문 보기 패널 ──────────────────────────────
// 출처 링크를 새 탭 대신 채팅 옆 패널(iframe)로 연다. Ctrl/가운데 클릭은 원래대로 새 탭.
// 자료실 링크(/library?f=…)는 embed=1을 붙여 머리글·자료 목록 없이 본문만 보여준다.
const docPanel = $("#docPanel");
const DOC_W_KEY = "ko-chat:docw";

function openDoc(href, title) {
  const url = new URL(href, location.origin);
  if (url.pathname === "/library") url.searchParams.set("embed", "1");
  $("#docPanelTitle").textContent = title || decodeURIComponent(url.pathname.split("/").pop());
  $("#docPanelTitle").title = $("#docPanelTitle").textContent;
  $("#docPanelTab").href = href;
  // 같은 PDF의 다른 쪽(#page만 다름)은 src만 바꾸면 이동하지 않아 iframe을 새로 만든다
  $("#docPanelBody").innerHTML = `<iframe src="${esc(url.pathname + url.search + url.hash)}" title="원문"></iframe>`;
  try { const w = +localStorage.getItem(DOC_W_KEY); if (w) docPanel.style.width = `${w}px`; } catch { /* 무시 */ }
  docPanel.hidden = false;
  $("#app").classList.add("doc-open");
}

function closeDoc() {
  docPanel.hidden = true;
  $("#app").classList.remove("doc-open");
  $("#docPanelBody").innerHTML = "";
}

$("#docPanelClose").addEventListener("click", closeDoc);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !docPanel.hidden && !document.querySelector("dialog[open]")) closeDoc();
});

// 왼쪽 가장자리를 끌어 너비 조절. 끄는 동안 iframe이 마우스를 가로채지 않게 막는다.
$("#docResizer").addEventListener("pointerdown", (e) => {
  e.preventDefault();
  const bar = e.currentTarget;
  bar.setPointerCapture(e.pointerId);
  docPanel.classList.add("resizing");
  const right = docPanel.getBoundingClientRect().right;
  const move = (ev) => {
    // 사이드바(260px) + 채팅 최소 340px은 남긴다. 중간 폭은 CSS max-width가 다시 막는다
    const w = Math.round(Math.max(Math.min(right - ev.clientX, innerWidth - 600), 320));
    docPanel.style.width = `${w}px`;
  };
  const up = () => {
    docPanel.classList.remove("resizing");
    bar.removeEventListener("pointermove", move);
    try { localStorage.setItem(DOC_W_KEY, String(parseInt(docPanel.style.width, 10) || "")); } catch { /* 무시 */ }
  };
  bar.addEventListener("pointermove", move);
  bar.addEventListener("pointerup", up, { once: true });
  bar.addEventListener("pointercancel", up, { once: true });
});

thread.addEventListener("click", (e) => {
  const sug = e.target.closest(".suggestions button");
  if (sug) { send(sug.dataset.q); return; }

  const src = e.target.closest("a.src-open");
  if (src) {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    openDoc(src.getAttribute("href"), src.dataset.title);
    return;
  }

  const cite = e.target.closest(".cite");
  if (cite) {
    const msg = cite.closest(".msg");
    const card = msg && $(`.source[data-ref="${cite.dataset.ref}"]`, msg);
    if (!card) return;
    card.closest(".sources").classList.add("open");
    card.scrollIntoView({ behavior: "smooth", block: "nearest" });
    card.classList.remove("flash");
    void card.offsetWidth;
    card.classList.add("flash");
    setTimeout(() => card.classList.remove("flash"), 1500);
    return;
  }

  // 터치 화면에는 title 툴팁이 없으므로 눌러서 뜻을 펼친다
  const ab = e.target.closest("abbr[title]");
  if (ab) {
    // 화면 오른쪽 끝 용어의 풀이가 화면 밖(가로 스크롤)으로 나가지 않게 왼쪽으로 민다
    const left = ab.getBoundingClientRect().left;
    ab.style.setProperty("--tip-shift", `${Math.min(0, innerWidth - 12 - left - Math.min(280, innerWidth * 0.7))}px`);
    ab.classList.toggle("show");
    return;
  }

  const fig = e.target.closest(".fig");
  if (fig) { $("#imageView").src = fig.dataset.src; $("#imageModal").showModal(); return; }

  const pv = e.target.closest(".file-btn.preview");
  if (pv) { openPreview(pv.dataset.id, pv.dataset.title); return; }

  const head = e.target.closest(".sources-head");
  if (head) { head.parentElement.classList.toggle("open"); return; }

  const m = msgOf(e.target);
  if (!m) return;

  // 단계 줄 아무 곳이나 눌러도 체크(작은 체크박스만 누르기 어려운 현장 터치 대비)
  const li = e.target.closest("li.step");
  if (li && !e.target.closest("a, button, abbr")) {
    const cb = $(".step-check", li);
    if (e.target !== cb) cb.checked = !cb.checked;
    li.classList.toggle("done", cb.checked);
    m.checked = $$(".step-check", li.closest(".answer")).filter((x) => x.checked).map((x) => +x.dataset.i);
    store.save();
    return;
  }

  if (e.target.closest(".report-btn")) { requestReport(e.target.closest(".msg"), m); return; }
  if (e.target.closest(".speak")) { speak(m); return; }

  const rate = e.target.closest(".rate");
  if (rate) {
    if (rate.dataset.r === "1") { if (m.rating !== 1) sendFeedback(m, 1); return; }
    const actions = rate.closest(".actions");
    if ($(".fb-form", actions.parentElement)) return;
    actions.insertAdjacentHTML("afterend", `<form class="fb-form">
      <input type="text" maxlength="2000" placeholder="무엇이 틀렸거나 부족했나요? (선택)" aria-label="의견">
      <button type="submit" class="file-btn primary">보내기</button>
      <button type="button" class="file-btn fb-cancel">취소</button>
    </form>`);
    $(".fb-form input", actions.parentElement).focus();
    return;
  }
  if (e.target.closest(".fb-cancel")) { e.target.closest(".fb-form").remove(); return; }

  const copy = e.target.closest(".copy");
  if (copy) {
    copyText(m.content).then(() => {
      copy.innerHTML = ICON.check;
      setTimeout(() => { copy.innerHTML = ICON.copy; }, 1200);
    });
  }
});

thread.addEventListener("submit", (e) => {
  const f = e.target.closest(".fb-form");
  if (!f) return;
  e.preventDefault();
  const m = msgOf(f);
  if (m) sendFeedback(m, -1, $("input", f).value.trim() || null);
});

// 아직 생성되지 않은 그림은 썸네일을 숨긴다(error는 버블링하지 않아 캡처 단계에서 받음)
thread.addEventListener("error", (e) => { if (e.target.matches?.(".fig img")) e.target.parentElement.remove(); }, true);

$("#imageClose").addEventListener("click", () => $("#imageModal").close());
$("#imageModal").addEventListener("click", (e) => { if (e.target.id === "imageModal") e.target.close(); });

// 미리보기: 보고서 .md를 받아 문서 모양으로 보여준다. Word 파일과 내용은 같고 서식만 다르다.
async function openPreview(id, title) {
  const dlg = $("#previewModal");
  const base = `/reports/${encodeURIComponent(id)}`;
  $("#previewTitle").textContent = title;
  $("#previewDocx").href = `${base}/docx`;
  $("#previewMd").href = `${base}/md`;
  const paper = $("#previewPaper");
  paper.innerHTML = '<div class="thinking">불러오는 중…</div>';
  dlg.showModal();
  try {
    const res = await request(`${base}/md`);
    if (!res.ok) throw new Error(await errorMessage(res));
    paper.innerHTML = renderMarkdown(await res.text());
  } catch (e) {
    paper.innerHTML = `<p class="error">${esc(e.message)}</p>`;
  }
}
$("#previewClose").addEventListener("click", () => $("#previewModal").close());

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return; } catch { /* http 원격 접속 등 비보안 컨텍스트 */ }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.append(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
}

// ── 교대 인수인계서: 최근 대화 → /handover (F05) ─────────────
const handover = $("#handoverModal");
$("#handoverBtn").addEventListener("click", () => {
  const today = new Date().setHours(0, 0, 0, 0);
  const convs = recentConvs().slice(0, 20);
  $("#handoverList").innerHTML = convs.length
    ? convs.map((c) => `<label class="pick"><input type="checkbox" value="${c.id}"${c.updatedAt >= today ? " checked" : ""}>
        <span>${esc(c.title)}</span><small>${new Date(c.updatedAt).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}</small></label>`).join("")
    : '<p class="muted">대화가 없습니다.</p>';
  const f = $("#handoverForm");
  if (!f.from.value) f.from.value = getUser() || "";
  $("#handoverErr").hidden = true;
  closeNav();
  handover.showModal();
});
$("#handoverCancel").addEventListener("click", () => handover.close());
$("#handoverForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const ids = $$("#handoverList input:checked").map((x) => x.value);
  const items = [];
  for (const c of state.convs.filter((x) => ids.includes(x.id))) {
    c.messages.forEach((m, i) => {
      const a = c.messages[i + 1];
      // 인사·되묻기 답(설비 분류 목록)은 인계 내용이 아니다. 넣으면 요약이 그 목록을 '문의 사항'으로 지어낸다
      if (m.role === "user" && a?.role === "bot" && a.content && !a.pending && !["meta", "clarify"].includes(a.route)) {
        items.push({ question: m.content.slice(0, 2000), answer: a.content.slice(0, 20000) });
      }
    });
  }
  const err = $("#handoverErr");
  if (!items.length) { err.textContent = "인계할 대화를 하나 이상 고르세요."; err.hidden = false; return; }
  const btn = $("button[type=submit]", f);
  btn.disabled = true;
  btn.textContent = "만드는 중…";
  try {
    const d = await postJSON("/handover", {
      items: items.slice(-50),
      from_user: f.from.value.trim() || null,
      to_user: f.to.value.trim() || null,
      note: f.note.value.trim() || null,
    });
    handover.close();
    openPreview(d.file.id, d.file.title);
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "만들기";
  }
});

$("#history").addEventListener("click", (e) => {
  const del = e.target.closest(".del");
  if (del) { deleteConv(del.dataset.id); return; }
  const a = e.target.closest("a[data-id]");
  if (a) { e.preventDefault(); openConv(a.dataset.id); }
});

$("#newChat").addEventListener("click", newChat);
$("#newChatTop").addEventListener("click", newChat);

const app = $("#app");
const closeNav = () => app.classList.remove("nav-open");
$("#openSidebar").addEventListener("click", () => app.classList.add("nav-open"));
$("#closeSidebar").addEventListener("click", closeNav);
$("#scrim").addEventListener("click", closeNav);

// ── 서버 상태 ─────────────────────────────────────
async function checkHealth() {
  const box = $("#status");
  const text = $(".status-text", box);
  try {
    const h = await (await fetch("/health", { cache: "no-store" })).json();
    const ok = h.qdrant === "ok" && h.ollama === "ok" && h.indexed_chunks > 0 && Object.values(h.models_ready || {}).every(Boolean);
    box.className = "status " + (ok ? "ok" : "err");
    if (ok) text.textContent = "매뉴얼 연결됨";
    else if (h.qdrant !== "ok") text.textContent = "Qdrant 연결 안 됨";
    else if (!h.indexed_chunks) text.textContent = "색인 없음 (ingest 필요)";
    else if (h.ollama !== "ok") text.textContent = "Ollama 연결 안 됨";
    else text.textContent = "모델 미설치: " + Object.keys(h.models_ready).filter((k) => !h.models_ready[k]).join(", ");
    box.title = JSON.stringify(h, null, 2);
  } catch {
    box.className = "status err";
    text.textContent = "서버 연결 끊김 — 다시 확인 중";
    box.title = NET_ERR;
  }
}
setInterval(checkHealth, 30000); // ponytail: 30초 폴링. 서버가 많아지면 SSE 하트비트로

// 새로고침 중 끊긴 스트리밍 메시지 정리
for (const c of state.convs) for (const m of c.messages) {
  if (m.pending) { m.pending = false; m.stopped = true; }
}

renderHistory();
renderThread();
checkHealth();
input.focus();
