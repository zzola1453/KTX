// 코레일챗(ko-chat) 프런트엔드. 빌드 도구·외부 CDN 없이 동작한다(사내망 대비).
// 대화 목록은 브라우저 localStorage에, 대화 맥락(최근 4턴)은 서버 세션에 있다.
"use strict";

const KEY = "ko-chat:v1";
const THEME_KEY = "ko-chat:theme";
const $ = (s, el = document) => el.querySelector(s);

const store = {
  load() {
    try { return JSON.parse(localStorage.getItem(KEY)) || { convs: [], currentId: null }; }
    catch { return { convs: [], currentId: null }; }
  },
  save() {
    try { localStorage.setItem(KEY, JSON.stringify({ convs: state.convs, currentId: state.currentId })); }
    catch { /* 저장 불가(사생활 보호 모드 등) — 메모리로만 동작 */ }
  },
};

const state = { ...store.load(), ctrl: null };
const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
const current = () => state.convs.find((c) => c.id === state.currentId) || null;

// ── 마크다운(필요한 만큼만) ─────────────────────────────
const esc = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function inline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\[(\d{1,2}(?:\s*[-~,]\s*\d{1,2})*)\]/g, (_, g) => citeNums(g).map(citeChip).join(""));
}

// [1], [1-2](범위), [1, 2](나열) → [1, 2]. 서버 chat.py의 cite_numbers와 같은 규칙.
function citeNums(g) {
  const out = [];
  for (const part of g.split(",")) {
    const [a, b = a] = part.replace(/\s/g, "").replace("~", "-").split("-").map(Number);
    for (let n = a; n <= (b >= a ? b : a); n++) if (!out.includes(n)) out.push(n);
  }
  return out;
}
const citeChip = (n) => `<button type="button" class="cite" data-ref="${n}" title="근거 ${n} 보기">${n}</button>`;

function renderMarkdown(src) {
  const out = [];
  const stack = []; // 열린 목록: {type, indent}
  let para = [];
  let blank = false;
  const flush = () => { if (para.length) { out.push(`<p>${para.map(inline).join("<br>")}</p>`); para = []; } };
  const closeTo = (indent) => { while (stack.length && stack.at(-1).indent > indent) out.push(`</li></${stack.pop().type}>`); };

  for (const raw of src.split("\n")) {
    const line = raw.replace(/\s+$/, "");
    const indent = line.match(/^\s*/)[0].replace(/\t/g, "    ").length;
    const item = line.match(/^\s*(?:(\d+)[.)]|[-*•·])\s+(.*)$/);

    if (!line) { flush(); blank = true; continue; }

    if (item) {
      flush();
      const type = item[1] ? "ol" : "ul";
      closeTo(indent);
      if (stack.length && stack.at(-1).indent === indent && stack.at(-1).type !== type) out.push(`</li></${stack.pop().type}>`);
      if (stack.length && stack.at(-1).indent === indent) out.push("</li>");
      else { out.push(`<${type}>`); stack.push({ type, indent }); }
      out.push(item[1] ? `<li value="${item[1]}">` : "<li>", inline(item[2]));
    } else if (stack.length && (indent > 0 || !blank) && !/^(#|※)/.test(line.trim())) {
      out.push("<br>", inline(line.trim())); // 목록 항목의 이어지는 줄
    } else {
      closeTo(-1);
      const h = line.match(/^#{1,6}\s+(.*)$/);
      if (h) { flush(); out.push(`<h3>${inline(h[1])}</h3>`); }
      else if (line.trim().startsWith("※")) { flush(); out.push(`<p class="note">${inline(line.trim())}</p>`); }
      else para.push(line.trim());
    }
    blank = false;
  }
  flush();
  closeTo(-1);
  return out.join("");
}

// ── 렌더링 ──────────────────────────────────────────
const ICON = {
  copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M5 12l5 5L20 7"/></svg>',
  chevron: '<svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
  info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg>',
};

function sourceCard(s) {
  const page = s.page_label || s.page_start;
  const title = [s.section_no, s.section_title].filter(Boolean).join(" ") || "(섹션 미상)";
  const href = `/files/${encodeURIComponent(s.source_file)}#page=${s.page_start}`;
  return `<div class="source" data-ref="${s.ref}">
    <div class="source-top">
      <span class="n">${s.ref}</span>
      <span class="title">${esc(title)}</span>
      ${s.org && s.org !== "공통" ? `<span class="badge">${esc(s.org)}</span>` : ""}
      <a href="${href}" target="_blank" rel="noopener">p.${esc(String(page))} ↗</a>
    </div>
    ${s.section_path ? `<div class="source-path">${esc(s.section_path)}</div>` : ""}
    <div class="source-snippet">${esc(s.snippet)}</div>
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
  if (m.stopped) html += '<p class="error">응답을 중지했습니다.</p>';
  if (m.error) html += `<p class="error">${esc(m.error)}</p>`;
  if (!m.pending && m.sources?.length) {
    html += `<div class="sources">
      <button type="button" class="sources-head">${ICON.chevron}출처 ${m.sources.length}개</button>
      <div class="source-list">${m.sources.map(sourceCard).join("")}</div>
    </div>`;
  }
  if (!m.pending && m.content) {
    const took = m.elapsed != null ? `<span class="elapsed" title="질문을 보낸 뒤 답변이 끝날 때까지">${m.elapsed.toFixed(1)}초</span>` : "";
    html += `<div class="actions"><button type="button" class="icon-btn copy" title="답변 복사" aria-label="답변 복사">${ICON.copy}</button>${took}</div>`;
  }
  return html;
}

function messageEl(m) {
  const el = document.createElement("div");
  el.id = `m-${m.id}`;
  if (m.role === "user") {
    el.className = "msg user";
    el.innerHTML = `<div class="bubble">${esc(m.content)}</div>`;
  } else {
    el.className = "msg bot";
    el.innerHTML = `<span class="logo avatar">ko</span><div class="body">${botInner(m)}</div>`;
  }
  return el;
}

function updateBot(m) {
  const el = document.getElementById(`m-${m.id}`);
  if (!el) return; // 다른 대화를 보고 있음
  const stick = nearBottom();
  $(".body", el).innerHTML = botInner(m);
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

function renderHistory() {
  const nav = $("#history");
  nav.replaceChildren();
  let lastLabel = null;
  const convs = state.convs.filter((c) => c.messages.length).sort((a, b) => b.updatedAt - a.updatedAt);
  for (const c of convs) {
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

async function send(question) {
  question = question.trim();
  if (!question || state.ctrl) return;

  let conv = current();
  if (!conv) {
    conv = { id: uid(), title: question.slice(0, 40), sessionId: null, messages: [], updatedAt: Date.now() };
    state.convs.push(conv);
    state.currentId = conv.id;
    thread.replaceChildren();
  }
  const user = { id: uid(), role: "user", content: question };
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
  try {
    const res = await fetch("/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, session_id: conv.sessionId }),
      signal: state.ctrl.signal,
    });
    if (!res.ok) throw new Error(await errorMessage(res));
    for await (const ev of readSSE(res.body)) {
      if (ev.event === "meta") {
        const d = JSON.parse(ev.data);
        conv.sessionId = d.session_id;
      } else if (ev.event === "token") {
        bot.content += ev.data;
        if (!frame) frame = requestAnimationFrame(() => { frame = 0; updateBot(bot); });
      } else if (ev.event === "sources") {
        const d = JSON.parse(ev.data);
        bot.found = d.found;
        bot.sources = d.sources;
        gotSources = true;
      }
    }
    if (!gotSources) bot.error = "응답이 중간에 끊겼습니다. 다시 시도해 주세요.";
  } catch (e) {
    if (e.name === "AbortError") bot.stopped = true;
    else bot.error = e.message === "Failed to fetch" ? "서버에 연결할 수 없습니다. uvicorn이 실행 중인지 확인하세요." : e.message;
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

async function errorMessage(res) {
  let detail = "";
  try { detail = (await res.json()).detail; } catch { /* 본문이 JSON이 아님 */ }
  if (res.status === 422) return "질문 형식이 올바르지 않습니다 (최대 2000자).";
  if (res.status >= 500) return `서버 오류(${res.status}). Qdrant와 Ollama가 실행 중인지 확인하세요.`;
  return typeof detail === "string" && detail ? detail : `요청 실패 (${res.status})`;
}

// ── 입력창·UI 상태 ───────────────────────────────────
const input = $("#input");
const sendBtn = $("#send");

function setBusy(busy) {
  sendBtn.classList.toggle("stop", busy);
  sendBtn.setAttribute("aria-label", busy ? "응답 중지" : "보내기");
  syncSend();
}
const syncSend = () => { sendBtn.disabled = !state.ctrl && !input.value.trim(); };

function autosize() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 200) + "px";
}

function submit() {
  if (state.ctrl) { state.ctrl.abort(); return; }
  const q = input.value;
  if (!q.trim()) return;
  input.value = "";
  autosize();
  syncSend();
  send(q);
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

thread.addEventListener("click", (e) => {
  const sug = e.target.closest(".suggestions button");
  if (sug) { send(sug.dataset.q); return; }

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

  const head = e.target.closest(".sources-head");
  if (head) { head.parentElement.classList.toggle("open"); return; }

  const copy = e.target.closest(".copy");
  if (copy) {
    const m = current()?.messages.find((x) => `m-${x.id}` === copy.closest(".msg").id);
    if (m) copyText(m.content).then(() => {
      copy.innerHTML = ICON.check;
      setTimeout(() => { copy.innerHTML = ICON.copy; }, 1200);
    });
  }
});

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

// ── 테마 ─────────────────────────────────────────
function applyTheme(t) {
  if (t) document.documentElement.dataset.theme = t;
  else delete document.documentElement.dataset.theme;
}
try { applyTheme(localStorage.getItem(THEME_KEY)); } catch { /* 무시 */ }
$("#themeToggle").addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme
    ? document.documentElement.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  const next = dark ? "light" : "dark";
  applyTheme(next);
  try { localStorage.setItem(THEME_KEY, next); } catch { /* 무시 */ }
});

// ── 서버 상태 ─────────────────────────────────────
async function checkHealth() {
  const box = $("#status");
  const text = $(".status-text", box);
  try {
    const h = await (await fetch("/health")).json();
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
    text.textContent = "API 서버 연결 안 됨";
  }
}

// 새로고침 중 끊긴 스트리밍 메시지 정리
for (const c of state.convs) for (const m of c.messages) {
  if (m.pending) { m.pending = false; m.stopped = true; }
}

renderHistory();
renderThread();
checkHealth();
input.focus();
