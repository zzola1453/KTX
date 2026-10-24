// 코레일챗 페이지 공통 도우미(채팅·자료실·훈련·통계). 빌드 도구·외부 CDN 없음.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ── 마크다운(필요한 만큼만) ─────────────────────────────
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

// opts.ids: 제목에 단계(#~###)를 살리고 "## 2.1 제목"이면 id="s-2.1"을 단다(자료실).
// opts.img(alt, src): "![alt](src)" 줄을 그릴 HTML. 없으면 그림 줄은 건너뛴다.
function renderMarkdown(src, opts = {}) {
  const out = [];
  const stack = []; // 열린 목록: {type, indent}
  let para = [];
  let blank = false;
  const flush = () => { if (para.length) { out.push(`<p>${para.map(inline).join("<br>")}</p>`); para = []; } };
  const closeTo = (indent) => { while (stack.length && stack.at(-1).indent > indent) out.push(`</li></${stack.pop().type}>`); };

  // 표(보고서 양식의 결재란 등). 구분 줄(|---|)은 건너뛰고 첫 줄을 머리글로 쓴다.
  let rows = [];
  const flushTable = () => {
    if (!rows.length) return;
    const tr = (r, tag) => `<tr>${r.map((c) => `<${tag}>${inline(c)}</${tag}>`).join("")}</tr>`;
    out.push(`<div class="table-wrap"><table class="md-table"><thead>${tr(rows[0], "th")}</thead><tbody>${rows.slice(1).map((r) => tr(r, "td")).join("")}</tbody></table></div>`);
    rows = [];
  };

  for (const raw of src.split("\n")) {
    const line = raw.replace(/\s+$/, "").replace(/^>\s?/, ""); // 인용(> ※ …)은 일반 줄로
    if (/^\s*\|.*\|$/.test(line)) {
      flush(); closeTo(-1);
      if (!/^\s*\|[\s:|]*-[\s:|-]*\|$/.test(line)) rows.push(line.trim().slice(1, -1).split("|").map((c) => c.trim()));
      continue;
    }
    flushTable();
    const indent = line.match(/^\s*/)[0].replace(/\t/g, "    ").length;
    const item = line.match(/^\s*(?:(\d+)[.)]|[-*•·])\s+(.*)$/);

    if (!line) { flush(); blank = true; continue; }

    const img = line.trim().match(/^!\[([^\]]*)\]\(([^)]+)\)$/);
    if (img) {
      flush(); closeTo(-1);
      if (opts.img) out.push(opts.img(img[1], img[2]));
      blank = false;
      continue;
    }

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
      const h = line.match(/^(#{1,6})\s+(.*)$/);
      if (h && opts.ids) {
        flush();
        const tag = `h${Math.min(h[1].length + 1, 4)}`;
        const no = h[2].match(/^(\d+(?:\.\d+)*)\s/);
        out.push(no ? `<${tag} id="s-${no[1]}" data-sec="${no[1]}">${inline(h[2])}</${tag}>` : `<${tag}>${inline(h[2])}</${tag}>`);
      } else if (h) { flush(); out.push(`<h3>${inline(h[2])}</h3>`); }
      else if (line.trim().startsWith("※")) { flush(); out.push(`<p class="note">${inline(line.trim())}</p>`); }
      else para.push(line.trim());
    }
    blank = false;
  }
  flush();
  flushTable();
  closeTo(-1);
  return out.join("");
}

// 읽어주기·보고서 요청용: 마크다운 기호와 [n] 인용 표기를 뺀 평문
const plainText = (s) => s
  .replace(/\[(\d{1,2}(?:\s*[-~,]\s*\d{1,2})*)\]/g, "")
  .replace(/\*\*|`|^#+\s*|^\s*[-*•·]\s+/gm, "")
  .replace(/[ \t]+/g, " ")
  .trim();

const ICON = {
  copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M5 12l5 5L20 7"/></svg>',
  chevron: '<svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
  info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></svg>',
  warn: '<svg viewBox="0 0 24 24"><path d="M12 3l10 18H2zM12 10v5M12 18h.01"/></svg>',
  doc: '<svg viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h6"/></svg>',
  download: '<svg viewBox="0 0 24 24"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg>',
  up: '<svg viewBox="0 0 24 24"><path d="M7 11v9H4v-9zM7 11l4-8a2 2 0 0 1 3 2l-1 5h6a2 2 0 0 1 2 2l-2 7a2 2 0 0 1-2 1H7"/></svg>',
  down: '<svg viewBox="0 0 24 24"><path d="M7 13V4H4v9zM7 13l4 8a2 2 0 0 0 3-2l-1-5h6a2 2 0 0 0 2-2l-2-7a2 2 0 0 0-2-1H7"/></svg>',
  speaker: '<svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9zM16 9a4 4 0 0 1 0 6M19 6a8 8 0 0 1 0 12"/></svg>',
  mic: '<svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>',
};

async function errorMessage(res) {
  let detail = "";
  try { detail = (await res.json()).detail; } catch { /* 본문이 JSON이 아님 */ }
  if (res.status === 422) return "입력 형식이 올바르지 않습니다.";
  if (res.status >= 500) return `서버 오류(${res.status}). Qdrant와 Ollama가 실행 중인지 확인하세요.`;
  return typeof detail === "string" && detail ? detail : `요청 실패 (${res.status})`;
}

// 서버가 꺼졌거나 재시작 중이면 fetch는 브라우저마다 다른 영어 문구("Failed to fetch" 등)의 TypeError를 던진다.
const NET_ERR = "서버에 연결할 수 없습니다. 서버가 다시 시작되는 중일 수 있으니 잠시 후 다시 시도하세요. 계속되면 관리자에게 알려 주세요.";
const isNetError = (e) => e instanceof TypeError;

// fetch + 연결 실패를 한국어 오류로. 중지(AbortError)는 그대로 던진다.
async function request(url, opts) {
  try { return await fetch(url, opts); }
  catch (e) { throw isNetError(e) ? new Error(NET_ERR) : e; }
}

async function getJSON(url) {
  const res = await request(url);
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}

async function postJSON(url, body) {
  const res = await request(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}

// 화면 아래 잠깐 뜨는 알림(스크린리더에도 읽힘)
function toast(msg) {
  let el = document.getElementById("toast");
  if (!el) {
    el = Object.assign(document.createElement("div"), { id: "toast", className: "toast" });
    el.setAttribute("role", "status");
    document.body.append(el);
  }
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => el.classList.remove("show"), 3000);
}

// ── 사용자 이름(사번): 감사 로그·피드백·검수에 붙는다 ─────────
const USER_KEY = "ko-chat:user";
const getUser = () => { try { return localStorage.getItem(USER_KEY) || null; } catch { return null; } };
{
  const box = document.getElementById("userName");
  if (box) {
    box.value = getUser() || "";
    box.addEventListener("change", () => { try { localStorage.setItem(USER_KEY, box.value.trim()); } catch { /* 무시 */ } });
  }
}

// ── 테마 ─────────────────────────────────────────
const THEME_KEY = "ko-chat:theme";
function applyTheme(t) {
  if (t) document.documentElement.dataset.theme = t;
  else delete document.documentElement.dataset.theme;
}
try { applyTheme(localStorage.getItem(THEME_KEY)); } catch { /* 무시 */ }
document.getElementById("themeToggle")?.addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme
    ? document.documentElement.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  const next = dark ? "light" : "dark";
  applyTheme(next);
  try { localStorage.setItem(THEME_KEY, next); } catch { /* 무시 */ }
});
