/* Кабінет СБУ «Сова» — сайт. Своєї бази не має: усі дані бере з бота через API. */
(function () {
"use strict";

const DEFAULT_API = "https://sova.d-f-12339.workers.dev";
const qs = new URLSearchParams(location.search);
// ?api= — лише для локальної перевірки (localhost / 127.0.0.1): чужа адреса в посиланні не повинна отримати пароль із форми входу
const API_OVERRIDE = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?\/?$/.test(qs.get("api") || "") ? qs.get("api") : "";
const API = (API_OVERRIDE || DEFAULT_API).replace(/\/$/, "");
const KEY = "sova-token";

const store = {
  get() { try { return localStorage.getItem(KEY); } catch (e) { return null; } },
  set(v) { try { v ? localStorage.setItem(KEY, v) : localStorage.removeItem(KEY); } catch (e) {} },
};

let TOKEN = store.get();
let META = null, ME = null;
const UI = { view: "home", tabs: {}, rapType: "promo", busy: false };

/* ---------------- утиліти ---------------- */
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// Гербова печатка СБУ — на документах, які погодив або підписав Голова СБУ чи Заступник Голови (звання 14–15).
// p — підписант {rank?, rankName?}; on — умова (документ справді погоджено/підписано). Ставиться одразу після .kf-sign.
const TOP_RANKS = ["Голова СБУ", "Заступник Голови СБУ"];
const isTop = (p) => !!p && (Number(p.rank) >= 14 || TOP_RANKS.includes(p.rankName));
const seal = (p, on = true) => {
  if (!on || !isTop(p)) return "";
  const k = [...String(p.name || p.sid || "")].reduce((a, c) => a + c.charCodeAt(0), 0);  // кут сталий для людини, але «живий»
  return `<span class="seal" aria-label="Печатка СБУ"><img src="sbu-stamp.webp" alt="" crossorigin="anonymous" style="--r:${-20 + k % 17}deg"></span>`;
};
// дата з роком (службові документи, PDF і картинки в Discord), напр. «05.11.2026, 20:31»
const fmtDT = (t) => t ? new Date(t).toLocaleString("uk-UA", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";
// посилання з даних користувачів — лише веб-адреси (javascript: та інше стало б шкідливою кнопкою)
const safeUrl = (u) => /^https?:\/\//i.test(String(u || "").trim()) ? String(u).trim() : "";
const localInput = (t) => KYIV.input(t);
const tab = (k, d) => UI.tabs[k] || d;
const deptTag = (d) => META && META.depts[d] ? `<span class="dtag" style="--c:${META.depts[d].color}">${esc(META.depts[d].s)}</span>` : "";
const who = (u) => u ? `${esc(u.name)} <span class="muted small">№${u.sid}</span>` : "—";

function toast(msg, bad) {
  const d = document.createElement("div");
  d.textContent = msg;
  if (bad) d.className = "bad";
  $("#toast").appendChild(d);
  setTimeout(() => d.remove(), 4000);
}

// власне віконце замість confirm/prompt. Повертає true (або текст, якщо задано reason) чи null, якщо передумали
function ask(q, ok, { bad = true, reason } = {}) {
  const [, title, more] = q.match(/^(.*?[?!.]|.*$)\s*(.*)$/s);
  const d = document.createElement("dialog");
  d.className = "ask"; d.setAttribute("aria-labelledby", "ask-h");
  d.innerHTML = `<form method="dialog"><h3 id="ask-h">${esc(title)}</h3>${more ? `<p>${esc(more)}</p>` : ""}
    ${reason ? '<textarea class="i" rows="4" maxlength="500" aria-label="Причина" autofocus></textarea><p class="err" role="alert"></p>' : ""}
    <div class="acts"><button class="btn" type="button">Скасувати</button><button class="btn ${bad ? "danger" : "gold"}" value="ok">${esc(ok)}</button></div></form>`;
  const text = d.querySelector("textarea");
  d.querySelector("[type=button]").onclick = () => d.close();
  d.querySelector("form").onsubmit = (e) => {
    if (text && text.value.trim().length < 3) { e.preventDefault(); d.querySelector(".err").textContent = "Напишіть причину хоча б кількома словами."; text.focus(); }
  };
  document.body.append(d);
  d.showModal();
  return new Promise((res) => { d.onclose = () => { d.remove(); res(d.returnValue === "ok" ? (text ? text.value.trim() : true) : null); }; });
}

async function call(path, opts = {}) {
  const headers = Object.assign({}, opts.headers);
  if (TOKEN) headers.Authorization = "Bearer " + TOKEN;
  let body = opts.body;
  if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.json); }
  let r;
  const method = opts.method || (body ? "POST" : "GET");
  const fail = (msg, status) => Object.assign(new Error(msg), { status });
  try {
    r = await fetch(API + path, { method, headers, body });
  } catch (e) {
    throw fail("Немає зв'язку з ботом «Сова». Перевірте інтернет або спробуйте за хвилину.", 0);
  }
  if (opts.blob && r.ok) return r.blob();  // файл (Excel тощо), а не JSON
  let data = null;
  try { data = await r.json(); } catch (e) {}
  if (r.status === 401 && path !== "/api/login") {
    saveDraft();  // текст відкритої форми повернеться після повторного входу
    logout(true);
    throw fail("Сесія завершилась. Увійдіть знову — введений текст збережено.", 401);
  }
  if (!r.ok) throw fail((data && data.error) || `Помилка ${r.status}`, r.status);
  if (method !== "GET") { for (const k in CACHE) delete CACHE[k]; PAGES.clear(); }  // щось змінилось — кешовані списки й екрани застаріли
  if (method !== "GET" && path !== "/api/files" && path !== "/api/login") dropDraft();  // збережено на сервері — чернетка вже не потрібна
  return data;
}

// короткий кеш GET-запитів для довідників (список співробітників тощо): форми не тягнуть його заново при кожній зміні поля
const CACHE = {};
// останній вигляд кожного екрана (адреса → HTML): повторний перехід показує його одразу, поки їдуть свіжі дані
const PAGES = new Map();
async function cached(path, ttl = 60_000) {
  const c = CACHE[path];
  if (c && Date.now() - c.t < ttl) return c.v;
  const v = await call(path);
  CACHE[path] = { t: Date.now(), v };
  return v;
}

/* ---------------- чернетки форм ----------------
   Введений текст тримається у вкладці (sessionStorage), поки його не збережено на сервері:
   переживає завершення сесії (повторний вхід), перезавантаження сторінки й збій зв'язку. */
const DRAFT = "sova-draft:";
const SNAP = [];  // модулі зі складними формами (кейс-файли) зберігають свій стан самі
const ss = {
  get(k) { try { return JSON.parse(sessionStorage.getItem(k) || "null"); } catch (e) { return null; } },
  set(k, v) { try { v ? sessionStorage.setItem(k, JSON.stringify(v)) : sessionStorage.removeItem(k); } catch (e) {} },
  clear(prefix) { try { Object.keys(sessionStorage).filter((k) => k.startsWith(prefix)).forEach((k) => sessionStorage.removeItem(k)); } catch (e) {} },
};
const draftKey = () => DRAFT + (ME && ME.me ? ME.me.sid : "") + ":" + routePath();
const SKIP_T = /^(file|password|search|hidden|checkbox|radio|submit|button|range|color|date)$/;
const draftFields = () => [...document.querySelectorAll("#view textarea[id], #view input[id]")].filter((el) => !SKIP_T.test(el.type) && !/-q$/.test(el.id));
function saveDraft() {
  if (!ME || !$("#view") || $("#view").inert) return;  // inert — на екрані ще форма попередньої адреси
  SNAP.forEach((f) => { try { f(); } catch (e) {} });
  const v = {};
  for (const el of draftFields()) if (el.value.trim() && el.value !== el.defaultValue) v[el.id] = el.value;
  ss.set(draftKey(), Object.keys(v).length ? { t: Date.now(), v } : null);
}
function dropDraft() { if (ME) ss.set(draftKey(), null); }
function restoreDraft() {
  const d = ss.get(draftKey());
  if (!d) return;
  if (Date.now() - d.t > 864e5) return dropDraft();
  let n = 0;
  for (const [id, val] of Object.entries(d.v || {})) {
    const el = document.getElementById(id);
    if (el && el.closest("#view") && !SKIP_T.test(el.type) && el.value === el.defaultValue && el.value !== val) {
      el.value = val;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      n++;
    }
  }
  if (n) { DIRTY = true; toast("Відновлено незбережений текст форми"); }
}
let draftT = 0;
addEventListener("pagehide", () => saveDraft());

/* ---------------- вхід ---------------- */
function viewLogin(err) {
  return `<div class="login"><div class="login-card">
    <img src="sbu-logo.webp" alt="Емблема Служби безпеки штату NG" width="140" height="140">
    <h1>СЛУЖБА БЕЗПЕКИ ШТАТУ NG</h1>
    <p class="sub">Єдина інформаційна система «СОВА» · вхід для особового складу</p>
    <form data-f="login" autocomplete="on">
      <label class="f"><span>Static ID (номер жетона)</span><input class="i mono" id="lg-id" name="username" inputmode="numeric" autocomplete="username" required></label>
      <label class="f"><span>Код доступу</span><input class="i" id="lg-pw" name="password" type="password" autocomplete="current-password" required></label>
      <p class="err" id="lg-err" role="alert">${esc(err || "")}</p>
      <button class="btn gold" type="submit" id="lg-btn">Увійти до системи</button>
    </form>
    <p class="botstate" id="botstate"><span class="spin"></span> Перевіряю зв'язок з ботом…</p>
    <p class="fine">Немає допуску? На сервері «Служба Безпеки NG» натисніть <b>«Отримати допуск»</b>; після підтвердження ВКПП код доступу надійде в особисті.
      Вхід лише для складу СБУ; звання й підрозділ підтягуються автоматично.</p>
  </div></div>`;
}

async function checkBot() {
  const el = $("#botstate");
  if (!el) return;
  try {
    const h = await call("/api/health");
    el.className = "botstate " + (h.discord ? "ok" : "bad");
    el.textContent = h.discord ? "● Бот «Сова» на зв'язку" : "● Бот працює, але не під'єднаний до Discord";
  } catch (e) {
    el.className = "botstate bad";
    el.textContent = "● " + e.message;
  }
}

async function doLogin() {
  const btn = $("#lg-btn");
  btn.disabled = true;
  btn.innerHTML = '<span class="spin"></span> Перевірка ролей у Discord…';
  $("#lg-err").textContent = "";
  try {
    const r = await call("/api/login", { json: { sid: $("#lg-id").value.trim(), password: $("#lg-pw").value } });
    TOKEN = r.token;
    store.set(TOKEN);
    if (r.multi) toast("У вас кілька ролей відділів — вхід до першого.");
    await boot();
  } catch (e) {
    if (!btn.isConnected) return render(e.message);
    // форма лишається на місці: введений жетон не стирається, анімація входу не починається заново
    $("#lg-err").textContent = e.message;
    btn.disabled = false;
    btn.textContent = "Увійти до системи";
    $("#lg-pw").select();
  }
}

function logout(silent) {
  if (TOKEN && !silent) call("/api/logout", { method: "POST" }).catch(() => {});
  TOKEN = null;
  ME = null;
  PAGES.clear();
  store.set(null);
  // наступний користувач планшета не бачить, де був попередній: адреса, вкладки, відкриті документи й кеш — з нуля
  if (!silent) {
    Object.assign(UI, { view: "home", tabs: {}, actId: null, rapId: null, file: null, rapArc: null });
    ss.clear(DRAFT); ss.clear("sova-kf:");
    HOOKS.forEach((f) => f("home"));
    if (window.SOVA) for (const k of Object.keys(window.SOVA.cache)) delete window.SOVA.cache[k];
    try { history.replaceState(null, "", location.pathname + location.search); } catch (e) {}
    if (typeof closeViewer === "function") closeViewer();
  }
  render();
}

/* ---------------- оболонка ---------------- */
const IC = {
  kb: '<path d="M4 5a2 2 0 0 1 2-2h12v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5M8 7h7M8 11h7"/>',
  disc: '<path d="M12 3v18M7 21h10M5 7h14M5 7l-2.5 6a3 3 0 0 0 5 0zM19 7l-2.5 6a3 3 0 0 0 5 0z"/>',
  bonus: '<circle cx="12" cy="12" r="8.5"/><path d="M14.8 9.2c-.5-.9-1.6-1.4-2.8-1.4-1.6 0-2.8.8-2.8 2 0 2.8 5.6 1.4 5.6 4.2 0 1.2-1.2 2.1-2.8 2.1-1.3 0-2.4-.6-2.9-1.5M12 6.3v1.5M12 16.9v1.4"/>',
  dept: '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/><path d="M8.5 12.5l2.3 2.3 4.7-5"/>',
  cases: '<path d="M3 7a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/><path d="M8 13h8M8 16h5"/>',
  find: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  home: '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  act: '<path d="M4 19V5m0 14h16M8 15l4-4 3 3 5-6"/>',
  rap: '<path d="M7 3h8l4 4v14H7zM15 3v4h4M10 12h6M10 16h6"/>',
  staff: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c.6-3.4 3-5.4 6-5.4s5.4 2 6 5.4M16 4.5a3 3 0 0 1 0 6M21 19c-.4-2.4-1.7-4-3.6-4.7"/>',
  orders: '<path d="M6 3h9l4 4v6M6 3v18h6M15 3v4h4M9 10h6M9 14h3"/><circle cx="17" cy="17" r="3"/><path d="M15.5 19.5V23l1.5-1 1.5 1v-3.5"/>',
  audit: '<path d="M5 4h14v16H5zM9 8h6M9 12h6M9 16h3"/>',
  hr: '<circle cx="10" cy="8" r="3.4"/><path d="M3.5 20c.7-3.6 3.3-5.6 6.5-5.6 1.6 0 3 .5 4.1 1.4M15 18l2 2 4-4.5"/>',
  soon: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>',
  game: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 1v5M12 18v5M1 12h5M18 12h5"/>',
  fin: '<rect x="3" y="6" width="18" height="12" rx="1"/><circle cx="12" cy="12" r="2.5"/><path d="M6 9v6M18 9v6"/>',
  pet: '<path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4M10 12h5M10 16h5"/>',
  tasks: '<path d="M9 5h11M9 12h11M9 19h11"/><path d="M3.5 5l1.3 1.3L7 4M3.5 12l1.3 1.3L7 11M3.5 19l1.3 1.3L7 18"/>',
  admin: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
};
const ico = (k) => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${IC[k] || IC.soon}</svg>`;
const NAV = [  // [розділ, назва, кому видно, група меню]
  ["home", "Головна", () => true, "Служба"],
  ["act", "Звіти", () => true, "Служба"],
  ["rap", "Рапорти", () => true, "Служба"],
  ["tasks", "Завдання тижня", () => !!(ME.tasks && (ME.tasks.manage || ME.tasks.depts.length)), "Служба"],
  ["cases", "Кейс-файли", () => !!(ME.cases && ME.cases.view), "Служба"],
  ["pet", "Клопотання", () => !!(ME.pet && ME.pet.prepare), "Служба"],
  ["fin", "Клопотання Мінфіну", () => !!(ME.fin && ME.fin.view), "Служба"],
  ["staff", "Особовий склад", () => true, "Склад"],
  ["orders", "Накази", () => true, "Склад"],
  ["bonus", "Премії", () => true, "Склад"],
  ["disc", "Дисципліна", () => true, "Склад"],
  ["kb", "База даних", () => true, "Навчання й довідка"],
  ["game", "Тренажери", () => true, "Навчання й довідка"],
  ["dept", "Статистика відділів", () => !!(ME.control && ME.control.length), "Керування"],
  ["hr", "Кадри", () => !!(ME.hr && (ME.hr.vvb || ME.hr.vkpp)), "Керування"],
  ["audit", "Кадровий аудит", (u) => ME.auditView !== undefined ? !!ME.auditView : (u.rank >= 12 || !!(ME.hr && ME.hr.vkpp)), "Керування"],
  ["admin", "Адмін-панель", () => !!ME.admin, "Керування"],
];
const SOON = [];
// Генеральний прокурор (не співробітник СБУ) бачить лише кейс-файли
// розділи, вимкнені в адмін-панелі («Налаштування»), зникають з меню (адмін-панель — завжди)
// Розділи всередині інших: Мінфін — у «Клопотаннях», решта — в «Особовому складі». Адреси в них свої;
// окремим пунктом меню такий розділ стає, лише якщо головний вимкнено
const HUB = { fin: "pet", disc: "staff", dept: "staff", hr: "staff", audit: "staff" };
const hubOf = (k) => HUB[k] && navOk(NAV.find((n) => n[0] === HUB[k])) ? HUB[k] : k;
const hubNav = (h) => NAV.filter((n) => navOk(n) && hubOf(n[0]) === h);
const navOk = (n) => n[2](ME.me) && (ME.me.dept !== "prosecutor" || n[0] === "cases") && (n[0] === "admin" || (ME.modules || {})[n[0]] !== false);
const navShown = () => NAV.filter((n) => navOk(n) && hubOf(n[0]) === n[0]);
const BANNER_TONE = { info: "📢", warn: "⚠", bad: "⛔", ok: "✅" };
const TITLES = { home: "Головна", act: "Звіти про діяльність", rap: "Рапорти", staff: "Особовий склад і штатна структура", orders: "Накази", audit: "Кадровий аудит", hr: "Кадри: кандидати й допуски", cases: "Кейс-файли", dept: "Статистика відділів", tasks: "Завдання тижня", bonus: "Премії", disc: "Дисципліна", kb: "База даних", admin: "Адмін-панель", fin: "Клопотання до Мінфіну", pet: "Клопотання", game: "Тренажери СБУ" };

function viewShell(inner) {
  const p = ME.pending || {};
  const badge = { kb: p.exams, orders: p.orders, act: (p.acts || 0) + (p.prot || 0), rap: p.raps, hr: p.hr, cases: p.cases, fin: p.fin, pet: p.pet, tasks: p.tasks, disc: p.disc || (ME.disc && ME.disc.active) || 0 };
  const cnt = (n) => n ? `<span class="cnt">${n}</span>` : "";
  const cur = hubOf(UI.view), inStaff = cur === "staff" ? hubNav("staff") : [];
  const dp = META.depts[ME.me.dept] || {};
  const c = dp.color || "#8a94a6";
  return `<div class="shell" style="--dept:${c}">
  <aside class="side">
    <div class="brand"><img src="sbu-logo.webp" alt="" width="46" height="46"><div><b>СОВА</b><span>ЄІС Служби безпеки штату NG</span></div></div>
    <div class="me"><span class="dp">${esc(ME.me.deptName)}</span><span class="nm">${esc(ME.me.name)}</span><span class="rk">${esc(ME.me.rankName)}</span>
      <div class="meta"><span>${esc(dp.s || "")}</span><span>№${ME.me.sid}</span></div></div>
    <nav class="nav" aria-label="Розділи"><i class="nav-pill" aria-hidden="true"></i>
      ${navShown().map(([k, l, , g], i, all) => { const on = cur === k;
        return `${!i || all[i - 1][3] !== g ? `<div class="sec">${g}</div>` : ""}<a href="#/${k}" data-a="nav" data-v="${k}"${on ? ' class="on" aria-current="page"' : ""}>${ico(k)}<span>${l}</span>${cnt(hubNav(k).reduce((s, n) => s + (badge[n[0]] || 0), 0))}</a>`; }).join("")}
      ${SOON.length && ME.me.dept !== "prosecutor" ? '<div class="sec">У розробці</div>' : ""}
      ${ME.me.dept === "prosecutor" ? "" : SOON.map((l) => `<button class="soon" disabled>${ico("soon")}<span>${l}</span></button>`).join("")}
    </nav>
    <div class="side-foot"><a class="tt-link" href="https://www.tiktok.com/@ng_sbu" target="_blank" rel="noopener" title="Офіційна медіасторінка СБУ в TikTok">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16.6 3c.4 2.2 1.8 3.7 4 3.9v3.2c-1.5.1-2.8-.3-4-1.1v6.1c0 3.4-2.6 5.9-5.9 5.9S4.8 18.5 4.8 15.1c0-3.3 2.6-5.9 5.9-5.9.3 0 .7 0 1 .1v3.3a2.7 2.7 0 0 0-1-.2 2.7 2.7 0 1 0 2.7 2.7V3h3.2z"/></svg>
          <span>Медіа СБУ</span></a>
      <button data-a="logout">Вийти</button></div>
  </aside>
  <main class="main" style="--vc:${c}">
    <div class="fx-class"><span>ДЛЯ СЛУЖБОВОГО КОРИСТУВАННЯ</span><span class="r"><span class="live">ЗАХИЩЕНИЙ СЕАНС</span></span></div>
    <header class="top"><h2>${esc(TITLES[UI.view])}</h2>
      <div class="right"><span class="fx-clock" id="fx-clock"></span><button class="docgo" data-a="palette" aria-haspopup="dialog" aria-keyshortcuts="Control+K">${ico("find")}<span>Пошук</span><kbd>Ctrl K</kbd></button></div></header>
    ${ME.curator ? '<div class="note cur-note">👁 Наглядовий режим куратора: перегляд усіх розділів СБУ. Зміни — лише в адмін-панелі та схвалення відомостей премій. На сайті вас не видно.</div>' : ""}
    ${ME.banner ? `<div class="site-banner t-${esc(ME.banner.tone)}"><b>${BANNER_TONE[ME.banner.tone] || "📢"}</b><span>${esc(ME.banner.text)}</span></div>` : ""}
    ${inStaff.length > 1 ? `<nav class="hub" aria-label="Особовий склад">${inStaff.map(([k, l]) =>
      `<a href="#/${k}" data-a="nav" data-v="${k}"${UI.view === k ? ' aria-current="page"' : ""}>${ico(k)}<span>${k === "staff" ? "Склад і структура" : l}</span>${cnt(badge[k])}</a>`).join("")}</nav>` : ""}
    <section class="view" id="view">${inner}</section>
  </main></div>`;
}

const TAB_IN = { protrev: "prot", protarc: "prot" };  // підвкладка → вкладка, яку підсвітити
const tabsBar = (key, items, def, extra) => `<div class="tabs">${items.map(([v, l, n]) => `<button class="tb ${[tab(key, def), TAB_IN[tab(key, def)]].includes(v) ? "on" : ""}" data-a="tab" data-k="${key}" data-v="${v}">${l}${n !== undefined ? `<span class="cnt">${n}</span>` : ""}</button>`).join("")}${extra || ""}</div>`;
const loading = '<div class="empty"><span class="spin"></span> Завантаження…</div>';
const stChip = (s) => s === "ok" ? '<span class="chip ok">Підтверджено</span>' : s === "wait" ? '<span class="chip wait">На розгляді</span>' : '<span class="chip bad">Відхилено</span>';

/* ---------------- головна ---------------- */
const deptColor = (k) => (META.depts[k] || {}).color || "#e2c07f";
// службова драбина: 15 звань, наступна сходинка заповнюється балами до підвищення
const ladder = (rank, part) => `<div class="hm-ladder" role="img" aria-label="Звання ${rank} з ${META.ranks.length}">${META.ranks.map((r, i) =>
  `<i class="${i < rank ? "done" : ""}${i === rank - 1 ? " cur" : ""}" title="${i + 1}. ${esc(r.n)}">${i === rank && part ? `<b style="width:${Math.round(Math.min(1, part) * 100)}%"></b>` : ""}</i>`).join("")}</div>`;

// Звірка посвідчення з ролями Discord: свіжі ролі → звання й відділ на сайті, службовий нікнейм
async function verifyCard(btn, tries = 0) {
  const box = document.getElementById("idver");
  if (!box) { if (tries < 40) setTimeout(() => verifyCard(btn, tries + 1), 150); return; }  // сторінка ще вставляється
  if (box.dataset.done && !btn) return;
  box.dataset.done = "1";
  const box0 = box;
  if (btn) btn.disabled = true;
  try {
    const v = await call("/api/me/verify");
    const box = document.getElementById("idver") || box0;  // сторінка могла перемалюватися, поки йшла звірка
    if (v.changed) { toast("Звання або підрозділ оновлено з Discord"); await refreshMe(); return render(); }
    const bad = v.items.filter((i) => !i.ok && !i.soft).length;
    box.className = `idcard-ver ${v.ok ? "ok" : "bad"}`;
    box.innerHTML = `<span class="iv-st">${v.ok ? "✔ Звірено з Discord" : `✖ Розбіжності: ${bad}`}</span><span class="iv-t">${new Date(v.t).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}</span>
      <button class="iv-btn" data-a="verify" title="Звірити ще раз">⟳</button>
      ${v.items.length ? `<ul>${v.items.map((i) => `<li class="${i.ok ? "ok" : i.soft ? "soft" : "no"}">${esc(i.t)}</li>`).join("")}</ul>` : ""}${v.why ? `<p>${esc(v.why)}</p>` : ""}`;
  } catch (e) { box.innerHTML = `<span class="iv-st">Звірка недоступна: ${esc(e.message)}</span>`; }
  if (btn) btn.disabled = false;
}

// Позивний: подання (АТЦ, ДЕБ, ЦСО «А», ВВБ) і затвердження начальником відділу
const CS_ST = { wait: ["На розгляді", "wait"], ok: ["Затверджено", "ok"], rej: ["Відмовлено", "bad"] };
function callsignCard(c) {
  if (!c || (!c.eligible && !c.todo.length && !c.current)) return "";
  const wait = c.mine.find((r) => r.status === "wait");
  return `<div class="card cs-card" id="cs-card"><header><h3>Позивний</h3>${c.current ? `<span class="sp cs-badge">${esc(c.current)}</span>` : ""}</header>
    ${c.eligible ? `<div class="cs-nick"><span>Ваш нікнейм у Discord</span><b class="mono">${esc(c.nick || "")}</b></div>
      ${wait ? `<div class="note">Заявка на позивний <b>${esc(wait.callsign)}</b> на розгляді у начальника відділу · ${fmtDT(wait.t)}
          <button class="btn sm" data-a="cswd" data-id="${wait.id}">↩ Відкликати</button></div>`
        : `<form class="cs-form" data-f="cs"><input class="i mono" id="cs-in" maxlength="16" placeholder="${c.current ? "Новий позивний" : "Напр. LEO, ВОВК-7"}" autocomplete="off">
          <button class="btn gold" type="submit">${c.current ? "Подати зміну" : "Подати на затвердження"}</button></form>
          <p class="muted small">2–16 символів: літери, цифри, дефіс. Після затвердження начальником відділу позивний <b class="mono" id="cs-prev">ПОЗИВНИЙ</b>
            з'явиться в «Сові» та на документах. Нікнейм у Discord не змінюється.</p>`}
      ${c.mine.filter((r) => r.status !== "wait").slice(0, 3).map((r) => `<div class="cs-hist"><span class="chip ${CS_ST[r.status][1]}">${CS_ST[r.status][0]}</span><b class="mono">${esc(r.callsign)}</b><span class="muted small">${fmtDT(r.reviewed || r.t)}${r.reviewerName ? " · " + esc(r.reviewerName) : ""}${r.note ? " · «" + esc(r.note) + "»" : ""}</span></div>`).join("")}`
      : ""}
    ${c.todo.length ? `<div class="cs-todo"><div class="eyebrow">На затвердження · ${c.todo.length}</div>${c.todo.map((r) => `<div class="cs-req">
        <div><b>${esc(r.name || "№" + r.sid)}</b> <span class="muted small">${esc(r.rankName)} · №${r.sid} · ${esc((META.depts[r.dept] || {}).s || "")}</span>
          <div>Позивний: <b class="mono cs-badge">${esc(r.callsign)}</b> → нікнейм <span class="mono">${esc(r.preview)}</span></div></div>
        <div class="acts"><button class="btn sm ok" data-a="csdec" data-id="${r.id}" data-d="ok">Затвердити</button><button class="btn sm bad" data-a="csdec" data-id="${r.id}" data-d="rej">Відмовити</button></div></div>`).join("")}</div>` : ""}
  </div>`;
}

// скільки чекає документ: «25 хв», «3 год», «2 дн»
const ago = (t) => { const m = Math.max(0, Math.round((Date.now() - (t || 0)) / 6e4)); return m < 60 ? `${m} хв` : m < 1440 ? `${Math.round(m / 60)} год` : `${Math.round(m / 1440)} дн`; };

async function vHome() {
  const cs = (ME.callsign && ME.callsign.eligible) || (ME.pending && ME.pending.callsign) ? call("/api/callsign").catch(() => null) : null;
  const newsP = call("/api/news").catch(() => null);
  const pendAll = Object.entries(ME.pending || {}).reduce((s, [k, v]) => s + (k === "callsign" ? 0 : +v || 0), 0);
  const inboxP = pendAll ? call("/api/inbox").catch(() => []) : Promise.resolve([]);
  const acts = await call("/api/acts");
  const csData = await cs, newsData = await newsP, inbox = await inboxP;
  setTimeout(() => { verifyCard(); loadNewsImgs(); }, 60);  // після вставки сторінки (render вставляє HTML одразу після цього return)
  const pc = ME.promo;
  const pend = ME.pending || {};
  const me = ME.me, d = META.depts[me.dept];
  const wait = acts.filter((a) => a.status === "wait").length, okN = acts.filter((a) => a.status === "ok").length;
  const goal = Math.max(ME.pointsPrev, 20);
  const todo = [  // [іконка, адреса, підпис, кількість]
    pend.acts && ["act", "act/review", "Звіти на перевірку", pend.acts],
    pend.prot && ["act", "act/protrev", "Протоколи на затвердження", pend.prot],
    pend.raps && ["rap", "rap/review", "Рапорти на розгляд", pend.raps],
    pend.orders && ["orders", "orders/act", "Накази на погодження", pend.orders],
    pend.cases && ["cases", "cases/todo", "Кейс-файли на погодженні", pend.cases],
    pend.disc && ["disc", "disc/journal", "Скарги й службові перевірки", pend.disc],
    pend.pet && ["pet", "pet/review", "Клопотання на погодження", pend.pet],
    pend.fin && ["fin", "fin", "Клопотання Мінфіну", pend.fin],
    pend.exams && ["kb", "kb/exams", "Іспити на перевірку", pend.exams],
    pend.hr && ["hr", "hr/cand", "Кадрові справи", pend.hr],
    pend.callsign && ["home", "", "Позивні на затвердження", pend.callsign],
  ].filter(Boolean);
  const pct = Math.min(100, Math.round(ME.points / goal * 100));
  window.SOVA.cache.acts = { ...(window.SOVA.cache.acts || {}), ...Object.fromEntries(acts.map((a) => [a.id, a])) };
  const sec = (title, extra = "") => `<header class="hm-sh"><h3>${title}</h3>${extra}</header>`;
  const step = pc && (pc.need ? pc.points / pc.need : (pc.items.find((i) => i.pct !== undefined) || {}).pct);
  const inboxRow = (x) => `<button class="ib-it" data-a="goto" data-path="${esc(x.path)}">
      <span class="ib-kind">${esc(x.kind)}</span><b class="mono">${esc(x.no)}</b><span class="ib-t">${esc(x.title || "")}${x.by ? ` · <i>${esc(x.by)}</i>` : ""}</span>
      <span class="ib-age ${Date.now() - x.since > 864e5 ? "old" : ""}">${ago(x.since)}</span></button>`;
  return `<div class="home" style="--dc:${deptColor(me.dept)}">
  <section class="hm-id">
    <img src="sbu-logo.webp" alt="" width="84" height="84" class="hm-logo">
    <div class="hm-who">
      <h3>${esc(me.name)}</h3>
      <p>${esc(me.rankName)}, ${esc(d.n)}</p>
      <dl><div><dt>Жетон</dt><dd>${me.sid}</dd></div><div><dt>На званні з</dt><dd>${fmtDT(me.since)}</dd></div></dl>
      ${(ME.gameBadges || []).length ? `<div class="hm-badges">${ME.gameBadges.map((b) => `<span title="Тренажери СБУ">${b.icon} ${esc(b.t)}</span>`).join("")}</div>` : ""}
      <div class="idcard-ver" id="idver"><span class="iv-st">Звіряю з Discord…</span></div>
    </div>
    <div class="hm-week">
      <p><b class="num">${ME.points}</b> балів цього тижня</p>
      <div class="hm-bar" role="progressbar" aria-label="Мета тижня" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><b style="width:${pct}%"></b></div>
      <small>Мета ${goal}${ME.pointsPrev > 20 ? ", як минулого тижня" : ""}</small>
      <button class="btn sm" data-a="mystats">Моя статистика</button>
    </div>
    <div class="hm-career">
      <div class="hm-career-t"><span>Звання ${me.rank} з ${META.ranks.length}</span><span>${pc ? `Далі ${esc(pc.name)}${pc.need !== undefined ? `: ${pc.points} з ${pc.need} балів` : ""}` : "Найвище звання у відомстві"}</span></div>
      ${ladder(me.rank, step)}
    </div>
    <dl class="hm-nums">
      <div><dt>Минулий тиждень</dt><dd>${ME.pointsPrev}</dd></div>
      <div><dt>Балів за весь час</dt><dd>${ME.pointsAll ?? "—"}</dd></div>
      <div><dt>Підтверджено звітів</dt><dd>${ME.actsOk ?? okN}</dd></div>
      <div class="${wait ? "warn" : ""}"><dt>Чекають на перевірку</dt><dd>${wait}</dd></div>
    </dl>
  </section>

  ${todo.length || inbox.length ? `<section class="hm-panel hm-todo">${sec("Чекає вашого рішення")}<div class="hm-pbody">
    ${todo.length ? `<div class="hm-todo-row">${todo.map(([v, path, l, n]) => `<button class="hm-todo-it" data-a="${v === "home" ? "csgo" : "goto"}" data-path="${path}">${ico(v === "home" ? "staff" : v)}<span>${l}</span><b class="num">${n}</b></button>`).join("")}</div>` : ""}
    ${inbox.length ? `<div class="ib-list">${inbox.slice(0, 5).map(inboxRow).join("")}</div>` : ""}
    ${inbox.length > 5 ? `<details><summary>Показати ще ${inbox.length - 5}</summary><div class="ib-list">${inbox.slice(5).map(inboxRow).join("")}</div></details>` : ""}</div></section>` : ""}

  <div class="hm-grid${pc ? "" : " solo"}">
    ${pc ? `<section class="hm-panel">${sec("Наступне звання", `<span class="chip ${pc.eligible ? "ok" : "wait"}">${pc.eligible ? "Можна подати рапорт" : "Умови ще не виконано"}</span>`)}
      <div class="hm-pbody"><p class="hm-next">${esc(pc.name)}${pc.need !== undefined && pc.points > pc.need ? `<em>+${pc.points - pc.need} балів перейде далі</em>` : ""}</p>
        <ul class="checklist">${pc.items.map((i) => `<li class="${i.ok ? "" : i.soft ? "soft" : "no"}">${esc(i.t)}</li>`).join("")}</ul>
        <div><button class="btn ${pc.eligible ? "gold" : ""}" data-a="go" data-v="rap" data-tab="new" ${pc.eligible ? "" : "disabled"}>Подати рапорт на підвищення</button></div></div>
    </section>` : ""}
    <section class="hm-panel">${sec("Швидкі дії")}
      <div class="hm-pbody"><div class="quick">
        <button data-a="go" data-v="act" data-tab="new">${ico("act")}<b>Звіт про дію</b><span>арешт, патруль, операція</span></button>
        <button data-a="go" data-v="rap" data-tab="new">${ico("rap")}<b>Рапорт</b><span>підвищення, відпустка, переведення</span></button>
        <button data-a="go" data-v="staff" data-tab="tree">${ico("staff")}<b>Штатна структура</b><span>хто є хто у відділах</span></button>
      </div>
      <div class="do-line"><span>Відіграш жетона</span><code>/do На поясі закріплений жетон на якому написано [СБУ] [${esc(d.s)}] [${me.sid}].</code></div></div>
    </section>
  </div>

  ${(ME.modules || {}).news === false ? "" : newsCard(newsData)}

  <section class="hm-panel hm-recent">${sec("Останні звіти", `<button class="btn sm gold" data-a="go" data-v="act" data-tab="new">+ Новий звіт</button>`)}
    ${acts.length ? `<div class="hm-acts">${acts.slice(0, 8).map((a) => `<button class="hm-act st-${a.status}" data-a="actopen" data-id="${a.id}" title="Відкрити звіт">
        <span class="hm-act-no mono">${docNo("ЗВТ", a.id)}</span><span class="hm-act-t">${esc(actName(a))}${a.type !== "other" && a.qty > 1 ? ` <i>×${a.qty}</i>` : ""}${a.rejNote ? `<small class="hm-act-rej">Причина: ${esc(a.rejNote)}</small>` : ""}</span>
        <span class="hm-act-d">${fmtDT(a.t)}</span><span class="hm-act-p">${a.type === "other" && a.status !== "ok" ? "" : "+"}${actPts(a)}</span>
        <span class="act-s">${stLabel[a.status] || a.status}</span></button>`).join("")}</div>
      <div class="hm-more"><button class="btn sm" data-a="go" data-v="act" data-tab="mine">Усі мої звіти</button></div>`
      : '<div class="empty">Звітів ще немає. Додайте перший після зміни.</div>'}
  </section>

  ${callsignCard(csData)}
  </div>`;
}


/* ---------------- новини (головна) ---------------- */
// Інформаційний бюлетень СБУ: остання новина — великим блоком, решта — картками під «Попередні новини» (згорнуто). Публікують керівництво й Прес-служба;
// новина одночасно йде в канал Discord зі згадкою ролі СБУ
const NEWS_MORE = 280;  // довгий текст згортається
const newsNo = (id) => `НВ-${String(id).padStart(4, "0")}`;
function newsCard(N) {
  if (!N) return "";
  const form = N.canPost && UI.newsForm ? `<form class="nw-form" data-f="newspub">
      <div class="nw-form-h"><span class="nw-stamp">Новий випуск</span><span class="muted small">Новина з'явиться в бюлетені й у Discord зі згадкою СБУ</span></div>
      <label class="f"><span>Заголовок</span><input class="i" name="title" maxlength="200" required placeholder="Напр.: Підсумки спецоперації «Світанок»"></label>
      <label class="f"><span>Текст</span><textarea class="i" name="body" rows="5" maxlength="3500" placeholder="Що сталося, кого стосується, що робити…"></textarea></label>
      <div class="nw-img-row"><label class="btn sm">🖼 Картинка<input type="file" id="nw-img" accept="image/png,image/jpeg,image/gif,image/webp" hidden></label>
        <span class="muted small" id="nw-img-name">не обрано</span><button class="btn sm" type="button" data-a="newsimgclear" id="nw-img-x" hidden>✕</button></div>
      <img id="nw-prev" class="nw-prev" alt="" hidden>
      <div class="acts"><button class="btn gold" type="submit">📢 Опублікувати</button><button class="btn" type="button" data-a="newsform">Скасувати</button></div></form>` : "";
  const pic = (n, cls) => n.img
    ? `<button class="${cls}" data-a="file" data-id="${esc(n.img)}" title="Відкрити картинку"><img data-fid="${esc(n.img)}" alt=""></button>`
    : `<div class="${cls} nw-blank"><img src="sbu-logo.webp" alt=""></div>`;
  const text = (n, max) => {
    if (!n.body) return "";
    const long = n.body.length > max && !UI.newsOpen?.[n.id];
    return `<p class="nw-text">${esc(long ? n.body.slice(0, max).trimEnd() + "…" : n.body)}</p>${long ? `<button class="nw-more" data-a="newsmore" data-id="${n.id}">Читати повністю →</button>` : ""}`;
  };
  const meta = (n) => `<div class="nw-meta"><span class="nw-no">${newsNo(n.id)}</span><span>${fmtDT(n.t)}</span>
      ${n.discord ? `<span class="nw-ds" title="Опубліковано в Discord">● Discord</span>` : ""}<span class="sp"></span>
      ${n.canDelete ? `<button class="nw-del" data-a="newsdel" data-id="${n.id}" title="Видалити новину (і з Discord)">✕</button>` : ""}</div>`;
  const by = (n) => `<div class="nw-by">${esc(n.author.rankName)} <b>${esc(n.author.name)}</b></div>`;
  const [lead, ...rest] = N.items;
  return `<section class="nw">
    <header class="nw-head"><div class="nw-ttl"><h3>Інформаційний бюлетень</h3></div>
      <span class="sp"></span>${N.items.length ? `<span class="nw-count">${N.items.length} ${N.items.length === 1 ? "випуск" : N.items.length < 5 ? "випуски" : "випусків"}</span>` : ""}
      ${N.canPost && !UI.newsForm ? `<button class="btn sm gold" data-a="newsform">+ Новина</button>` : ""}</header>
    ${form}
    ${lead ? `<article class="nw-lead">${pic(lead, "nw-lead-pic")}<span class="nw-flag">Головне</span>
        <div class="nw-lead-body">${meta(lead)}<h4>${esc(lead.title)}</h4>${text(lead, NEWS_MORE * 2)}${by(lead)}</div></article>
      ${rest.length ? `<details class="nw-old" ${UI.newsAll ? "open" : ""}><summary data-a="newsall">Попередні новини <i>${rest.length}</i></summary><div class="nw-grid">${rest.map((n) => `<article class="nw-it">${pic(n, "nw-pic")}
        <div class="nw-body">${meta(n)}<h4>${esc(n.title)}</h4>${text(n, NEWS_MORE / 2)}${by(n)}</div></article>`).join("")}</div></details>` : ""}`
      : `<div class="nw-empty"><img src="sbu-logo.webp" alt=""><span>Нових випусків поки немає</span></div>`}
  </section>`;
}
// картинки новин: посилання Discord на файл беремо окремим запитом (токен в адресі не світиться)
async function loadNewsImgs() {
  for (const img of document.querySelectorAll("img[data-fid]:not([src])")) {
    if (img.closest(".nw-old:not([open])")) continue;  // згорнуті — коли розгорнуть
    try { img.src = (await call(`/api/files/${encodeURIComponent(img.dataset.fid)}/url`)).url; } catch (e) { img.closest(".nw-pic")?.remove(); }
  }
}

/* ---------------- детальна особиста статистика ---------------- */
let STATS = null;
const STAT_DOW = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"];
function statTypes(types) {
  const tmax = Math.max(1, ...types.map((x) => x.pts));
  return types.length ? `<div class="stat-types">${types.map((x) => `<div class="stat-type"><span>${esc(x.name)}</span>
      <div><b style="width:${Math.round(x.pts / tmax * 100)}%"></b></div><em>${x.n} зв. · ${x.pts} б.</em></div>`).join("")}</div>` : '<p class="muted small">Підтверджених звітів ще немає.</p>';
}
function statWeek(s) {
  const w = s.week, d = (t) => new Date(t).toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit" });
  const max = Math.max(1, ...w.days.map((x) => x.pts)), today = Math.floor((Date.now() - w.days[0].t) / 864e5);
  const diff = w.pts - w.prev;
  return `<div class="stat-tiles">
      <div><i>Балів за тиждень</i><b>${w.pts}</b><small>${w.prev ? `${diff >= 0 ? "▲" : "▼"} ${Math.abs(diff)} до минулого (${w.prev})` : "минулого тижня — 0"}</small></div>
      <div><i>Звітів підтверджено</i><b>${w.ok}</b><small>подано ${w.submitted}</small></div>
      <div><i>На перевірці</i><b>${w.wait}</b></div><div><i>Відхилено</i><b>${w.rej}</b><small>${w.quality === null ? "" : `якість ${w.quality}%`}</small></div>
      <div><i>Місце у відділі</i><b>${w.place ? `${w.place}` : "—"}</b><small>${w.place ? `з ${w.of} за балами тижня` : ""}</small></div>
      <div><i>Минулий тиждень</i><b>${w.prev}</b><small>звітів ${w.prevN}</small></div></div>
    <section><h4>По днях · тиждень з ${d(w.days[0].t)}</h4><div class="stat-bars d7">${w.days.map((x, i) => `<div class="stat-bar ${i === today ? "now" : ""}" title="${STAT_DOW[i]} ${d(x.t)}: ${x.pts} б., звітів ${x.n}">
      <span style="height:${Math.round(x.pts / max * 100)}%"><em>${x.pts || ""}</em></span><i>${STAT_DOW[i]} ${d(x.t)}</i></div>`).join("")}</div></section>
    <section><h4>За видами дій цього тижня</h4>${statTypes(w.types)}</section>`;
}
function statAll(s) {
  const max = Math.max(1, ...s.weeks.map((w) => w.pts));
  const d = (t) => new Date(t).toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit" });
  const pr = ME.promo;
  return `<div class="stat-tiles">
      <div><i>Балів за весь час</i><b>${s.pointsAll}</b></div><div><i>Звітів підтверджено</i><b>${s.ok}</b></div>
      <div><i>Цей тиждень</i><b>${ME.points}</b></div><div><i>Минулий тиждень</i><b>${ME.pointsPrev}</b></div>
      <div><i>Середнє за тиждень</i><b>${s.avgWeek}</b></div><div><i>Найкращий тиждень</i><b>${s.best ? s.best.pts : 0}</b><small>${s.best ? "з " + d(s.best.t) : ""}</small></div>
      <div><i>Якість звітів</i><b>${s.quality}%</b><small>відхилено ${s.rej}</small></div><div><i>На перевірці</i><b>${s.wait}</b></div></div>
    <section><h4>Бали за 12 тижнів</h4><div class="stat-bars">${s.weeks.map((w, i) => `<div class="stat-bar ${i === s.weeks.length - 1 ? "now" : ""}" title="Тиждень з ${d(w.t)}: ${w.pts} б., звітів ${w.n}">
      <span style="height:${Math.round(w.pts / max * 100)}%"><em>${w.pts || ""}</em></span><i>${d(w.t)}</i></div>`).join("")}</div></section>
    <section><h4>За видами дій · весь час</h4>${statTypes(s.types)}</section>
    ${pr ? `<section><h4>До звання «${esc(pr.name)}»</h4><div class="stat-promo"><div><b style="width:${Math.min(100, Math.round(pr.points / Math.max(1, pr.need) * 100))}%"></b></div>
      <span>Баланс для підвищення: <b>${pr.points}</b> з ${pr.need}</span></div></section>` : ""}
    <p class="muted small">Перший підтверджений звіт: ${s.first ? fmtDT(s.first) : "—"}.</p>`;
}
function showStats(s, tab = "week") {
  if (s) STATS = s;
  s = STATS;
  let el = document.getElementById("stat-modal");
  if (!el) {
    el = document.createElement("div"); el.id = "stat-modal"; el.className = "stat-modal";
    el.addEventListener("click", (e) => { if (e.target === el) el.remove(); });
    document.body.appendChild(el);
  }
  const m = ME.me, dep = (META.depts[m.dept] || {}).n || "";
  el.innerHTML = `<div class="stat-card" role="dialog" aria-label="Детальна статистика">
    <header class="stat-h"><img src="sbu-logo.webp" alt="" class="stat-logo">
      <div class="stat-ttl"><div class="eyebrow">Служба безпеки штату NG · ЄІС «Сова»</div><h3>Службова статистика</h3>
        <div class="stat-who">${esc(m.rankName || "")} <b>${esc(m.name)}</b> · ${esc(dep)} · жетон №${m.sid}</div></div>
      <span class="stat-stamp">Для службового<br>користування</span><button class="stat-x" data-a="statclose" title="Закрити">✕</button></header>
    <nav class="stat-tabs">${[["week", "За тиждень"], ["all", "За весь час"]].map(([k, l]) => `<button class="${tab === k ? "on" : ""}" data-a="stattab" data-t="${k}">${l}</button>`).join("")}
      <span class="stat-no">Довідка СТ-${String(m.sid).padStart(5, "0")} · ${new Date().toLocaleDateString("uk-UA")}</span></nav>
    <div class="stat-body">${tab === "week" ? statWeek(s) : statAll(s)}
    <p class="stat-foot">Бали — за чинною вартістю звітів (адмін-панель → Підвищення). Тиждень — з понеділка 00:00.</p></div></div>`;
}

/* ---------------- звіти ---------------- */
const stLabel = { ok: "Підтверджено", wait: "На перевірці", rej: "Відхилено", cancel: "Відкликано" };
// «Інше»: свій тип дії від виконавця, бали 1–6 ставить перевіряючий
const OTHER_MAX = 6;
const actName = (a) => (a.type === "other" && a.custom) ? a.custom : (META.acts[a.type] || { n: a.type }).n;
const actPts = (a) => a.type === "other" ? (a.status === "ok" ? `${a.qty} б.` : a.status === "wait" ? `оцінка 1–${OTHER_MAX}` : "—")
  : `${(META.acts[a.type] || { p: 0 }).p * (a.qty || 1)} б.`;
const scoreSel = (a) => a.type === "other" ? `<select class="i act-score" id="act-score-${a.id}" title="Оцінка за звіт «Інше»"><option value="">Оцінка…</option>${
  Array.from({ length: OTHER_MAX }, (_, i) => `<option value="${i + 1}">${i + 1} б.</option>`).join("")}</select>` : "";
const ACT_STAMP = { ok: ["ПІДТВЕРДЖЕНО", "ok"], rej: ["ВІДХИЛЕНО", "bad"], wait: ["НА ПЕРЕВІРЦІ", "wait"], cancel: ["ВІДКЛИКАНО", "mute"] };
// Повний бланк службового звіту (той самий для перегляду й PDF)
function actDoc(a) {
  const meta = META.acts[a.type] || { n: a.type, p: 0 }, dp = META.depts[a.dept] || {}, by = a.by || ME.me, q = a.qty || 1;
  const [sw, sc] = ACT_STAMP[a.status] || ["", ""];
  const sec = (n, t, body) => `<section class="kd-sec"><h4><b>${n}</b>${t}</h4>${body}</section>`;
  return `<div class="kd act-kd" style="--dc:${dp.color || "#c9a24d"}">
    <div class="kd-grif g-dsk">ДСК · Службовий</div>
    <header class="kd-head"><img src="sbu-logo.webp" alt="" width="84" height="84">
      <div><div class="kd-agency">Служба безпеки штату NG</div><div class="kd-dept">${esc(dp.n || "")}</div></div>
      <div class="kd-no"><span>Службовий звіт</span><b>${docNo("ЗВТ", a.id)}</b><span>${fmtDT(a.t)}</span></div></header>
    <div class="kd-title"><span>Звіт про виконану роботу${a.type === "other" ? " · інше" : ""}</span><h2>${esc(actName(a))}</h2></div>
    <dl class="kd-meta"><dt>Виконавець</dt><dd>${esc(by.rankName || "")} ${esc(by.name || "")}${by.sid ? `, жетон №${by.sid}` : ""}</dd><dt>Підрозділ</dt><dd>${esc(dp.n || "—")}</dd>
      <dt>Дата і час</dt><dd>${fmtDT(a.t)}</dd><dt>Обсяг</dt><dd>${a.type === "other" ? actPts(a) : `${q > 1 ? `×${q} · ` : ""}${meta.p * q} б.`}</dd></dl>
    ${sec("I", "Фігурант", `<p class="kd-text">${esc(a.subj || "—")}</p>`)}
    ${sec("II", "Кваліфікація", a.arts.length ? `<div class="kd-arts">${a.arts.map((n) => `<span>ст. ${esc(n)} КК штату NG</span>`).join("")}</div>` : "<p>—</p>")}
    ${sec("III", "Обставини", `<p class="kd-text">${esc(a.note || "—")}</p>`)}
    ${sec("IV", "Докази", a.evidence || a.files.length ? `<ol class="kd-ev">${a.evidence ? `<li><div>Відеозапис (відкат)</div><div class="mono small">${esc(a.evidence)}</div>
        ${safeUrl(a.evidence) ? `<div class="files"><a class="btn sm" href="${esc(safeUrl(a.evidence))}" target="_blank" rel="noopener">▶ Відкрити</a></div>` : ""}</li>` : ""}
      ${a.files.length ? `<li><div>Додатки: ${a.files.length} (зберігаються в ЄІС «Сова»)</div><div class="files">${a.files.map((f, i) => `<button class="btn sm" data-a="file" data-id="${esc(f)}">📎 Файл ${i + 1}</button>`).join("")}</div></li>` : ""}</ol>` : "<p>—</p>")}
    ${sec("V", "Резолюція", `<p class="kd-text">${a.status === "wait" ? "Очікує перевірки керівником підрозділу." : `${esc(stLabel[a.status] || "")}${a.reviewer ? ` · ${esc(a.reviewer.rankName || "")} <span class="kf-sign">${esc(a.reviewer.name)}</span>${seal(a.reviewer, a.status === "ok")}` : ""}${a.reviewed ? ` · ${fmtDT(a.reviewed)}` : ""}`}</p>`)}
    <div class="act-stamp ${sc}">${sw}</div>
    <footer class="kd-foot">ЄІС «Сова» · ${docNo("ЗВТ", a.id)} · Для службового користування</footer></div>`;
}
// аркуші А4 (PDF і картинка в картці Discord)
const actA4 = (a) => window.SOVA.a4(actDoc(a), docNo("ЗВТ", a.id), { bare: true });
const rapA4 = (r) => window.SOVA.a4(rapDoc(r), docNo("РАП", r.id), { date: fmtDT(r.t), sub: (META.rapTypes[r.type] || "Рапорт") });
async function actImage(id) { try { const a = await call(`/api/acts/${id}`); return await window.SOVA.docImage("act", id, actA4(a)); } catch (e) { console.warn(e); return false; } }
async function rapImage(id) { try { const r = await call(`/api/raps/${id}`); return await window.SOVA.docImage("rap", id, rapA4(r)); } catch (e) { console.warn(e); return false; } }

// картинка для Discord малюється довго: екран оновлюємо одразу, а картинки йдуть у фоні по одній
let imgQ = Promise.resolve();
const laterImage = (fn, id) => { imgQ = imgQ.then(() => fn(id)); };

function actFeed(list, review) {
  window.SOVA.cache.acts = { ...(window.SOVA.cache.acts || {}), ...Object.fromEntries(list.map((a) => [a.id, a])) };
  return `<div class="docs act-list">${list.map((a) => {
    const sub = [review && `<b>${esc((a.by || {}).name || "—")}</b>`, review && esc((META.depts[a.dept] || {}).s || ""), a.subj && `Фігурант: ${esc(a.subj)}`,
      a.arts.length && `ст. ${a.arts.map(esc).join(", ")}`, a.note && esc(a.note)].filter(Boolean);
    const files = (safeUrl(a.evidence) ? `<a class="btn sm" href="${esc(safeUrl(a.evidence))}" target="_blank" rel="noopener">Відкат</a>` : "")
      + a.files.map((f, i) => `<button class="btn sm" data-a="file" data-id="${esc(f)}">Файл ${i + 1}</button>`).join("");
    return `<article class="act-row st-${a.status}" data-a="actopen" data-id="${a.id}">
      <div class="ar-no"><b class="mono">${docNo("ЗВТ", a.id)}</b><span>${fmtDT(a.t)}</span></div>
      <div class="ar-main"><button class="ar-t" data-a="actopen" data-id="${a.id}">${esc(actName(a))}${a.type !== "other" && a.qty > 1 ? ` ×${a.qty}` : ""}</button><span class="ar-p">${a.type === "other" && a.status !== "ok" ? "" : "+"}${actPts(a)}</span>
        ${sub.length ? `<p title="${esc([a.subj, a.note].filter(Boolean).join(". "))}">${sub.join(", ")}</p>` : ""}${rejBox(a.rejNote)}${files ? `<div class="files">${files}</div>` : ""}</div>
      <div class="ar-end">${review === "review"
        ? `${scoreSel(a)}<button class="btn sm ok" data-a="actd" data-id="${a.id}" data-d="ok">Підтвердити</button><button class="btn sm bad" data-a="actd" data-id="${a.id}" data-d="rej">Відхилити</button>`
        : `<span class="act-s">${stLabel[a.status]}</span>${a.reviewer ? `<small>${esc(a.reviewer.name)}</small>` : ""}`}</div>
    </article>`;
  }).join("")}</div>`;
}

async function vActView(id) {
  const a = await call(`/api/acts/${id}`);
  window.SOVA.cache.acts = { ...(window.SOVA.cache.acts || {}), [a.id]: a };
  const ev = [[a.t, "Звіт складено й подано на перевірку", a.by]];
  if (a.reviewed) ev.push([a.reviewed, a.status === "ok" ? "Підтверджено, бали нараховано" : a.status === "rej" ? "Відхилено" : stLabel[a.status], a.reviewer, a.rejNote]);
  return `<div class="kd-bar"><button class="btn" data-a="actback">← До звітів</button><span class="sp"></span>
      <button class="btn" data-a="actpdf" data-id="${a.id}">PDF</button>${window.SOVA.docImgBtn("act", a.id)}
      ${a.canDecide ? `${scoreSel(a)}<button class="btn ok" data-a="actd" data-id="${a.id}" data-d="ok">Підтвердити</button><button class="btn bad" data-a="actd" data-id="${a.id}" data-d="rej">Відхилити</button>` : ""}
      ${a.mine && a.status === "wait" ? `<button class="btn" data-a="wd" data-k="acts" data-id="${a.id}">Відкликати</button>` : ""}</div>
    <div class="act-page"><div class="kd-wrap">${actDoc(a)}</div>
      <aside class="card act-trail"><header><h3>Рух документа</h3></header>${rejBox(a.rejNote)}<div class="aud">${ev.map(([t, l, u, note]) => `<div class="aud-it k-${l.startsWith("Відхил") ? "down" : "in"}"><i></i>
        <div class="aud-when"><b>${new Date(t).toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit" })}</b><span>${new Date(t).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}</span></div>
        <div class="aud-body"><div class="aud-act">${esc(l)}</div><div class="aud-who">${u ? `<b>${esc(u.name)}</b> · ${esc(u.rankName || "")}` : ""}${note ? ` · «${esc(note)}»` : ""}</div></div></div>`).join("")}</div>
        ${a.mine && ["wait", "rej", "cancel"].includes(a.status) ? `<div class="act-del"><button class="btn sm bad" data-a="del" data-url="/api/acts/${a.id}/delete" data-q="Видалити звіт? Його буде прибрано з кабінету, у журналі Discord лишиться запис.">Видалити звіт</button></div>` : ""}</aside></div>`;
}

async function vAct() {
  if (UI.actId) return vActView(UI.actId);
  const canRev = ME.me.rank >= 8;
  const canJournal = ME.me.rank >= 8 || !!(ME.hr && ME.hr.vkpp);
  const t = tab("act", "mine");
  const head = tabsBar("act", [["mine", "Мої звіти"], ["new", "Новий звіт"], ...(canRev ? [["review", "На перевірку", ME.pending.acts || 0]] : []), ...(canJournal ? [["journal", "Журнал підрозділів"]] : []), ["prot", "Протоколи затримання", ME.pending.prot || undefined]], "mine");
  if (/^prot/.test(t)) { const inner = await window.SOVA.protView(t); return window.SOVA.protRoute.get().length ? inner : head + inner; }
  if (t === "new") {
    const allowed = ME.allowedActs.map((k) => [k, META.acts[k]]);
    return head + `<div class="card act-form"><header><h3>Новий звіт</h3></header>
      ${ME.me.rank === 1 ? '<p class="note warn">Стажер не проводить затримань самостійно (Положення про стажування, р. IV). Доступні патруль з наставником і навчання.</p>'
        : '<p class="muted">Затримання оформлюють протоколом: звіт і бали створяться самі. <button class="btn sm" data-a="goto" data-path="act/prot/new">Новий протокол</button></p>'}
      <form data-f="act" class="form-grid">
        <label class="f"><span>Тип дії</span><select class="i" id="a-type">${allowed.map(([k, a]) => `<option value="${k}">${k === "other" ? `Інше (свій тип) · 1–${OTHER_MAX} б.` : `${esc(a.n)} · ${a.p} б.`}</option>`).join("")}</select></label>
        <label class="f wide" id="a-custom-f" ${allowed[0] && allowed[0][0] === "other" ? "" : "hidden"}><span>Ваш тип дії</span><input class="i" id="a-custom" maxlength="100" placeholder="напр. Супровід інкасації"></label>
        <label class="f"><span>Дата і час</span><input class="i" id="a-t" type="datetime-local" value="${localInput(Date.now())}"></label>
        <label class="f wide" id="a-qty-f" ${allowed[0] && allowed[0][0] === "patrol" ? "" : "hidden"}><span>Кількість блоків патрулювання по 30 хв</span><input class="i" id="a-qty" type="number" min="1" max="12" value="1"></label>
        <label class="f"><span>Статті КК (через кому)</span><input class="i mono" id="a-arts" placeholder="напр. 263, 342"></label>
        <label class="f"><span>Фігурант</span><input class="i" id="a-subj" placeholder="ім'я або «невстановлена особа»"></label>
        <label class="f"><span>Доказ: посилання на відкат</span><input class="i" id="a-ev" placeholder="https://..."></label>
        ${window.SOVA.tagSelect('id="a-tag"', "")}
        <label class="f wide"><span>Скріни (до 5 файлів, зберігаються в Discord)</span><input class="i" id="a-files" type="file" accept="image/*,video/mp4,application/pdf" multiple></label>
        <label class="f wide"><span>Обставини</span><textarea class="i" id="a-note" placeholder="Що сталося, хто був у наряді"></textarea></label>
        <div class="wide paper-sign"><span class="muted small">Звіт піде на перевірку керівнику; запис з'явиться в журналі відділу в Discord. Бали — після підтвердження.</span>
          <button class="btn gold" type="submit" id="a-btn">Надіслати на перевірку</button></div>
      </form></div>`;
  }
  let list;
  try { list = await call("/api/acts" + (t === "review" || t === "journal" ? "?scope=" + t : "")); } catch (e) { return head + errBox(e); }
  const empty = { review: "Немає звітів, що очікують перевірки.", journal: "У ваших підрозділах звітів ще немає." }[t] || "Звітів ще немає.";
  return head + (t === "journal" ? '<p class="note">Усі звіти співробітників підрозділів, якими ви керуєте. Натисніть на звіт, щоб відкрити його повністю.</p>' : "")
    + (list.length ? actFeed(list, t === "mine" ? false : t) : `<div class="empty">${empty}</div>`);
}

async function uploadFiles(input) {
  const ids = [];
  for (const f of [...input.files].slice(0, 5)) {
    if (/\.(url|lnk|webloc|desktop)$/i.test(f.name)) {  // ярлик з браузера замість скріну — підкажемо одразу
      const m = /^\s*URL\s*=\s*(\S+)/im.exec(await f.text().catch(() => ""));
      throw new Error(`«${f.name}» — це ярлик посилання, а не сам файл. Прикріпіть скрін або відео${m ? `, а посилання вставте в поле для посилання: ${m[1]}` : "."}`);
    }
    const fd = new FormData();
    fd.append("file", f, f.name);
    const r = await call("/api/files", { method: "POST", body: fd });
    ids.push(r.id);
  }
  return ids;
}

/* ---------------- рапорти ---------------- */
// Візи рапорту на переведення: начальник відділу «звідки» → «куди» → Голова
function trVisas(r) {
  const d = r.data || {}, st = d.stage || "from", vis = Object.fromEntries((d.visas || []).map((v) => [v.stage, v]));
  const steps = r.type === "assign" ? [["from", "нач. академії"], ["to", "нач. " + (META.depts[d.to] || {}).s]]
    : [["from", "нач. " + (META.depts[r.dept] || {}).s], ["to", "нач. " + (META.depts[d.to] || {}).s]];
  return `<div class="tr-visas">${steps.map(([k, l]) => `<span class="${vis[k] ? (vis[k].ok === false ? "bad" : "ok") : r.status === "wait" && st === k ? "cur" : ""}">${vis[k] ? (vis[k].ok === false ? "✖" : "✔") : "○"} ${esc(l)}${vis[k] ? ` · ${esc(vis[k].name)}` : ""}</span>`).join("")}</div>`;
}

function rapDesc(r) {
  const d = r.data || {}, why = d.reason ? esc(d.reason) : "";
  return ({
    promo: () => [`до звання «${esc(META.ranks[d.to - 1] ? META.ranks[d.to - 1].n : d.to)}»`],
    vac: () => [`${esc(d.days)} діб${d.from ? " з " + esc(d.from.split("-").reverse().join(".")) : ""}`, why],
    assign: () => [`Академія → ${esc((META.depts[d.to] || {}).s || "")}`, why],
    transfer: () => [`${esc((META.depts[r.dept] || {}).s || "")} → ${esc((META.depts[d.to] || {}).s || "")}`, why],
    refund: () => [`$${(d.amount || 0).toLocaleString("uk-UA")}`, why],
  }[r.type] || (() => [why]))().filter(Boolean).join(", ");
}
// позначка «є докази» в списку рапортів
const evTag = (d) => (d.files || []).length || d.evidence ? `<span class="chip info">Доказів: ${(d.files || []).length + (d.evidence ? 1 : 0)}</span>` : "";
// докази в повному бланку рапорту: на екрані — кнопки, у PDF — перелік
const rapEvidence = (d) => (d.files || []).length || d.evidence ? `<div class="rap-evd"><b>Додатки (докази):</b>
  ${d.evidence ? `<div class="mono small">▶ ${esc(d.evidence)}</div>` : ""}${(d.files || []).length ? `<div class="small">Файлів: ${d.files.length} (зберігаються в ЄІС «Сова»)</div>` : ""}
  <div class="files">${safeUrl(d.evidence) ? `<a class="btn sm" href="${esc(safeUrl(d.evidence))}" target="_blank" rel="noopener">▶ Відкрити відео</a>` : ""}${(d.files || []).map((f, i) => `<button class="btn sm" data-a="file" data-id="${esc(f)}">📎 Файл ${i + 1}</button>`).join("")}</div></div>` : "";

// причина відмови: обов'язкова (бачить автор); null — передумали відхиляти
const askReject = async (decision, what) => decision === "ok" ? "" : ask(`Чому відхиляєте ${what}? Автор побачить причину на сайті й у Discord.`, "Відхилити", { reason: true });
const rejBox = (note) => note ? `<div class="rej-note"><b>Причина відмови:</b> ${esc(note)}</div>` : "";

const RAP_ST = { ok: "Погоджено", rej: "Відмовлено", wait: "На розгляді", cancel: "Відкликано" };
const rapName = (t) => { const n = (META.rapTypes[t] || "Рапорт").replace("Рапорт ", ""); return n[0].toUpperCase() + n.slice(1); };
// рядок рапорту в списках: мої, на розгляд, архів
function rapRow(r, scope) {
  const sub = [scope && `<b>${esc((r.by || {}).name || "—")}</b>`, scope && esc((META.depts[r.dept] || {}).s || ""), rapDesc(r)].filter(Boolean).join(", ");
  const extra = (["transfer", "assign"].includes(r.type) ? trVisas(r) : "") + evTag(r.data || {});
  return `<article class="act-row st-${r.status}" data-a="rapopen" data-id="${r.id}">
      <div class="ar-no"><b class="mono">${docNo("РАП", r.id)}</b><span>${fmtDT(r.t)}</span></div>
      <div class="ar-main"><button class="ar-t" data-a="rapopen" data-id="${r.id}">${esc(rapName(r.type))}</button>${sub ? `<p>${sub}</p>` : ""}${extra ? `<div class="ar-x">${extra}</div>` : ""}${rejBox(r.rejNote)}</div>
      <div class="ar-end">${scope === "review" && r.canDecide !== false
        ? `<button class="btn sm ok" data-a="rapd" data-id="${r.id}" data-d="ok">Погодити</button><button class="btn sm bad" data-a="rapd" data-id="${r.id}" data-d="rej">Відмовити</button>`
        : scope === "review" ? `<span class="act-s">Чекає візи</span><small>${esc(r.stageLabel || "іншої сторони")}</small>`
        : `<span class="act-s">${RAP_ST[r.status] || ""}</span>${r.reviewer ? `<small>${esc(r.reviewer.name)}${scope && r.reviewed ? `, ${fmtDT(r.reviewed)}` : ""}</small>` : ""}`}</div>
    </article>`;
}

const RAP_STAMP = { ok: ["ПОГОДЖЕНО", "ok"], rej: ["ВІДМОВЛЕНО", "bad"], wait: ["НА РОЗГЛЯДІ", "wait"], cancel: ["ВІДКЛИКАНО", "mute"] };
async function vRapView(id) {
  const r = await call(`/api/raps/${id}`);
  const a = r.by || { name: "—", rankName: "", sid: "" }, d = META.depts[r.dept] || {};
  const [sw, sc] = RAP_STAMP[r.status] || ["", ""];
  const bar = `<div class="kd-bar"><button class="btn" data-a="rapback">← До рапортів</button><span class="sp"></span>
    <button class="btn" data-a="rappdf">PDF</button>${window.SOVA.docImgBtn("rap", r.id)}
    ${r.canDecide ? `<button class="btn ok" data-a="rapd" data-id="${r.id}" data-d="ok">Погодити</button><button class="btn bad" data-a="rapd" data-id="${r.id}" data-d="rej">Відмовити</button>` : ""}
    ${r.mine && r.status === "wait" ? `<button class="btn" data-a="wd" data-k="raps" data-id="${r.id}">Відкликати</button>` : ""}</div>`;
  window.SOVA.cache.rap = r;
  return bar + `<div class="rap-view">${rapDoc(r)}
    ${r.mine && ["wait", "rej", "cancel"].includes(r.status) ? `<div class="act-del"><button class="btn sm bad" data-a="del" data-url="/api/raps/${r.id}/delete" data-q="Видалити рапорт? Його буде прибрано з кабінету, у журналі Discord лишиться запис.">Видалити рапорт</button></div>` : ""}</div>`;
}
function rapDoc(r) {
  const a = r.by || { name: "—", rankName: "", sid: "" }, d = META.depts[r.dept] || {};
  const [sw, sc] = RAP_STAMP[r.status] || ["", ""];
  return `<div class="blank rap-doc">
      <div class="rap-no">${docNo("РАП", r.id)}</div>
      <div class="blank-to">Голові Служби безпеки штату NG<br>від ${esc((a.rankName || "").toLowerCase())}<br>${esc(d.n || "")}<br><b>${esc(a.name)}</b>, жетон №${a.sid}</div>
      <div class="blank-title">Р А П О Р Т</div>
      <div class="rap-sub">${esc((META.rapTypes[r.type] || "").replace("Рапорт ", ""))}</div>
      <p>${esc(r.text)}</p>
      ${r.type === "refund" ? `<div class="rap-sum">До відшкодування: <b>$${((r.data || {}).amount || 0).toLocaleString("uk-UA")}</b></div>` : ""}
      ${rapEvidence(r.data || {})}
      <div class="blank-sign"><span>${new Date(r.t).toLocaleString("uk-UA", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" })}</span><span class="kf-sign">${esc(a.name)}</span></div>
      ${["transfer", "assign"].includes(r.type) ? `<div class="rap-visas"><b>Візи погодження</b>${trVisas(r)}</div>` : ""}
      <div class="rap-res"><b>Резолюція:</b> ${r.status === "wait" ? `очікує розгляду${r.stageLabel ? " · зараз: " + esc(r.stageLabel) : ""}` : esc(sw.toLowerCase())}
        ${r.reviewer ? ` · ${esc(r.reviewer.rankName || "")} <span class="kf-sign">${esc(r.reviewer.name)}</span>${seal(r.reviewer, r.status === "ok")}` : ""}${r.reviewed ? ` · ${fmtDT(r.reviewed)}` : ""}
        ${r.rejNote ? `<div class="rap-rej"><b>Причина відмови:</b> ${esc(r.rejNote)}</div>` : ""}</div>
      <div class="rap-stamp ${sc}">${sw}</div>
    </div>`;
}

const errBox = (e) => `<p class="note bad">${esc(e.message)}</p>`;
async function vRap() {
  if (UI.rapId) return vRapView(UI.rapId);
  const canRev = ME.me.rank >= 11 || !!(ME.hr && ME.hr.vkpp) || (ME.pending.raps || 0) > 0;
  const t = tab("rap", "mine");
  const canArc = ME.me.rank >= 11 || !!(ME.hr && ME.hr.vkpp);
  const head = tabsBar("rap", [["mine", "Мої рапорти"], ["new", "Подати рапорт"], ...(canRev ? [["review", "На розгляд", ME.pending.raps || 0]] : []), ...(canArc ? [["archive", "Архів"]] : [])], "mine");
  if (t === "new") return head + rapForm();
  if (t === "archive" && canArc) { try { return head + await rapArchive(); } catch (e) { return head + errBox(e) + '<button class="btn sm" data-a="arcreset">Скинути фільтри</button>'; } }
  let list;
  try { list = await call("/api/raps" + (t === "review" ? "?scope=review" : "")); } catch (e) { return head + errBox(e); }
  if (!list.length) return head + `<div class="empty">${t === "review" ? "Немає рапортів на розгляд." : "Ви ще не подавали рапортів."}</div>`;
  return head + `<div class="docs act-list">${list.map((r) => rapRow(r, t === "review" ? t : "")).join("")}</div>`;
}

// Архів рапортів: розглянуті рапорти, які ви маєте право переглядати (керівництво — усі, начальники — своїх відділів, ВКПП)
const RAP_ARC_ST = [["done", "Усі розглянуті"], ["ok", "Погоджені"], ["rej", "Відмовлені"], ["cancel", "Відкликані"], ["all", "Усі, разом із тими, що на розгляді"]];
async function rapArchive() {
  const f = UI.rapArc || (UI.rapArc = { st: "done", type: "", dept: "", from: "", to: "" });
  const day = (iso, end) => { const t = iso ? KYIV.parse(iso + (end ? "T23:59:59.999" : "T00:00:00")) : NaN; return isNaN(t) ? "" : String(t); };
  const qs = new URLSearchParams({ scope: "archive", st: f.st, type: f.type, dept: f.dept, from: day(f.from), to: day(f.to, 1) });
  const list = await call("/api/raps?" + qs);
  const opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`;
  const depts = Object.entries(META.depts).filter(([k]) => k !== "curator");
  const n = (s) => list.filter((r) => r.status === s).length;
  const bar = `<div class="card rap-arc-f">
      <label class="f"><span>Статус</span><select class="i" data-arc="st">${RAP_ARC_ST.map(([v, l]) => opt(v, l, f.st)).join("")}</select></label>
      <label class="f"><span>Тип рапорту</span><select class="i" data-arc="type">${opt("", "Усі типи", f.type)}${Object.entries(META.rapTypes).map(([k, l]) => opt(k, l.replace("Рапорт ", ""), f.type)).join("")}</select></label>
      <label class="f"><span>Відділ</span><select class="i" data-arc="dept">${opt("", "Усі доступні", f.dept)}${depts.map(([k, d]) => opt(k, d.n, f.dept)).join("")}</select></label>
      <label class="f"><span>Розглянуто з</span><input class="i" type="date" data-arc="from" value="${esc(f.from)}"></label>
      <label class="f"><span>по</span><input class="i" type="date" data-arc="to" value="${esc(f.to)}"></label>
      <button class="btn sm" data-a="arcreset">Скинути</button></div>
    <p class="muted">Знайдено ${list.length}${list.length >= 300 ? " (показано останні 300, звузьте фільтр)" : ""}: погоджено ${n("ok")}, відмовлено ${n("rej")}, відкликано ${n("cancel")}${n("wait") ? `, на розгляді ${n("wait")}` : ""}.</p>`;
  if (!list.length) return bar + `<div class="empty">За цими фільтрами рапортів немає.</div>`;
  return bar + `<div class="docs act-list">${list.map((r) => rapRow(r, "archive")).join("")}</div>`;
}

const RAP_ICONS = { refund: "M3 7h18v10H3zM7 12h.01M17 12h.01M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z", assign: "M12 3l8 4-8 4-8-4zM6 9.5V14c0 1.7 2.7 3 6 3s6-1.3 6-3V9.5M20 7v6", promo: "M12 4l6 6h-4v10h-4V10H6z", vac: "M4 20h16M7 20V9l5-5 5 5v11M10 14h4", dismiss: "M6 6l12 12M18 6L6 18", transfer: "M4 8h13l-3-3M20 16H7l3 3" };
function rapForm() {
  const academy = ME.me.dept === "academy";
  const types = Object.keys(META.rapTypes).filter((k) => k === "promo" ? ME.promo : k === "assign" ? academy && ME.me.rank === 4 : !(k === "transfer" && academy));
  if (!types.includes(UI.rapType)) UI.rapType = types[0];
  const t = UI.rapType;
  let body = "", ok = true;
  if (t === "promo") {
    const pc = ME.promo;
    ok = !!(pc && pc.eligible);
    body = `<div class="promo"><span class="from">${esc(ME.me.rankName)}</span><i></i><span class="to">${esc(pc.name)}</span></div><ul class="checklist">${pc.items.map((i) => `<li class="${i.ok ? "" : i.soft ? "soft" : "no"}">${esc(i.t)}</li>`).join("")}</ul>
      <p class="muted small" style="margin:0">До рапорту автоматично додаються бали на поточному званні й перелік підтверджених звітів. Надлишок балів перейде на наступне звання. Після погодження бот змінить роль звання в Discord.</p>`;
  } else if (t === "vac") {
    body = `<div class="form-grid"><label class="f"><span>З дати</span><input class="i" type="date" id="r-from" value="${KYIV.date()}"></label>
      <label class="f"><span>Кількість діб (до 7, ст. 19 ТК)</span><input class="i" type="number" id="r-days" min="1" max="7" value="3"></label>
      <label class="f wide"><span>Причина</span><input class="i" id="r-reason"></label></div>
      <p class="note">На час відпустки здати посвідчення, табельну зброю та спецзасоби.</p>`;
  } else if (t === "dismiss") {
    body = `<label class="f"><span>Мотивування</span><textarea class="i" id="r-reason" placeholder="за власним бажанням у зв'язку з..."></textarea></label>
      <p class="note warn">Після погодження бот зніме всі ролі й виключить вас із Discord-сервера СБУ. Здайте жетон, посвідчення, зброю та спорядження (п. 5.3 Регламенту).</p>`;
  } else if (t === "assign") {
    body = `<div class="form-grid"><label class="f"><span>Підрозділ, до якого проситесь</span><select class="i" id="r-to">${META.opsDepts.map((k) => `<option value="${k}">${esc(META.depts[k].n)}</option>`).join("")}</select></label>
      <label class="f wide"><span>Чому саме цей підрозділ</span><input class="i" id="r-reason"></label></div>
      <p class="note">Погодження: Начальник академії → начальник обраного відділу. Після погодження бот видасть роль відділу.</p>`;
  } else if (t === "refund") {
    body = `<div class="form-grid"><label class="f"><span>Сума, $</span><input class="i mono" type="number" id="r-amount" min="1" step="1" placeholder="напр. 15000"></label>
      <label class="f"><span>Коли витрачено</span><input class="i" type="date" id="r-spent" value="${KYIV.date()}"></label>
      <label class="f wide"><span>На що витрачено (службова потреба)</span><textarea class="i" id="r-reason" placeholder="напр. заправка службового авто під час операції, ремонт після погоні, купівля спецзасобів…"></textarea></label></div>
      <p class="note">Докази витрат обов'язкові: скріни чеків, банківських переказів або відео. Розглядає Голова СБУ або Заступник.</p>`;
  } else if (t === "transfer") {
    const opts = META.opsDepts.filter((k) => k !== ME.me.dept);
    body = `<div class="form-grid"><label class="f"><span>До відділу</span><select class="i" id="r-to">${opts.map((k) => `<option value="${k}">${esc(META.depts[k].n)}</option>`).join("")}</select></label>
      <label class="f wide"><span>Обґрунтування</span><input class="i" id="r-reason"></label></div>
      <p class="note">Погодження: начальник вашого відділу → начальник відділу, куди переводитесь → Голова СБУ або заступник. Після останньої візи бот замінить роль відділу в Discord.</p>`;
  }
  return `<div class="rap-types">${types.map((k) => `<button type="button" class="${k === t ? "on" : ""}" aria-pressed="${k === t}" data-a="raptype" data-v="${k}">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="${RAP_ICONS[k] || RAP_ICONS.promo}"/></svg><span>${esc(rapName(k))}</span></button>`).join("")}</div>
  <div class="grid2 rap-wrap">
    <div class="card"><header><h3>${esc(rapName(t))}</h3></header><form data-f="rap" style="display:grid;gap:14px">${body}
      <fieldset class="rap-ev"><legend>Докази ${t === "refund" ? "(обов'язково)" : "(за потреби)"}</legend>
        <label class="f"><span>Посилання на відео / відкат</span><input class="i" id="r-ev" placeholder="https://…"></label>
        <label class="f"><span>Файли: скріни, чеки, PDF (до 5)</span><input class="i" id="r-files" type="file" multiple accept="image/*,video/mp4,application/pdf"></label></fieldset>
      ${window.SOVA.tagSelect('id="r-tag"', "")}
      <div><button class="btn gold" type="submit" id="r-btn" ${ok ? "" : "disabled"}>Подати рапорт</button></div></form></div>
    <div class="blank" id="rap-prev">${rapPreview()}</div>
  </div>`;
}

const RAP_ASK = { refund: "відшкодувати мені власні кошти", assign: "розподілити мене після закінчення Академії СБУ до підрозділу", promo: "присвоїти мені чергове спеціальне звання", vac: "надати мені відпустку", dismiss: "звільнити мене зі служби в Службі безпеки штату NG", transfer: "перевести мене до іншого підрозділу" };
function rapPreview() {
  const t = UI.rapType, v = (id) => ($(id) ? $(id).value.trim() : "");
  let ask = RAP_ASK[t] || "";
  if (t === "promo" && ME.promo) ask += ` «${ME.promo.name}»`;
  const dmy = (iso) => iso ? iso.split("-").reverse().join(".") : new Date().toLocaleDateString("uk-UA");
  if (t === "vac") ask += ` тривалістю ${v("#r-days") || "3"} діб з ${dmy(v("#r-from"))}`;
  if ((t === "transfer" || t === "assign") && $("#r-to")) ask += ` — ${META.depts[$("#r-to").value].n}`;
  if (t === "refund") ask += ` у сумі ${(+v("#r-amount") || 0).toLocaleString("uk-UA")}, витрачені ${v("#r-spent") ? dmy(v("#r-spent")) : "…"} на службові потреби`;
  const why = v("#r-reason");
  return `<div class="blank-to">Голові Служби безпеки штату NG<br>від ${esc(ME.me.rankName.toLowerCase())}<br>${esc(META.depts[ME.me.dept].n)}<br><b>${esc(ME.me.name)}</b>, жетон №${ME.me.sid}</div>
    <div class="blank-title">Р А П О Р Т</div>
    <p>Прошу ${esc(ask)}${why ? `, ${esc(why)}` : ""}.</p>
    <div class="blank-sign"><span>${new Date().toLocaleDateString("uk-UA")}</span><span>${esc(ME.me.name)}</span></div>
    <div class="blank-stamp">ЄІС «СОВА»</div>`;
}

/* ---------------- кадровий аудит ---------------- */
const AUD_KIND = (a) => /Підвищ/.test(a) ? "up" : /Пониж|Звільн|Відмов|анульов/i.test(a) ? "down" : /допуск|Прийнят|зарахув/i.test(a) ? "in" : /Переведен|Відпуст/.test(a) ? "move" : "misc";
async function vAudit() {
  const list = await call("/api/audit");
  const f = UI.auditF || "all";
  const kinds = [["all", "Усі"], ["in", "Прийом і допуск"], ["up", "Підвищення"], ["move", "Переведення й відпустки"], ["down", "Звільнення й відмови"], ["misc", "Інше"]];
  const q = (UI.auditQ || "").trim().toLowerCase();
  const shown = list.filter((a) => (f === "all" || AUD_KIND(a.action) === f) && (!q || (a.action + " " + a.details + " " + (a.targetUser ? a.targetUser.name : "") + " " + a.target).toLowerCase().includes(q)));
  return `<div class="aud-bar"><div class="aud-f">${kinds.map(([k, l]) => `<button class="${k === f ? "on" : ""}" data-a="auditf" data-v="${k}">${l}</button>`).join("")}</div>
    <input class="i aud-q" id="aud-q" placeholder="Пошук: ім'я, жетон, дія…" value="${esc(UI.auditQ || "")}"></div>
  <div class="aud">${shown.map((a) => `<div class="aud-it k-${AUD_KIND(a.action)}" data-q="${esc((a.action + " " + a.details + " " + (a.targetUser ? a.targetUser.name : "") + " " + a.target + " " + (a.actorUser ? a.actorUser.name : "")).toLowerCase())}">
      <i></i><div class="aud-when"><b>${new Date(a.t).toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit" })}</b><span>${new Date(a.t).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}</span></div>
      <div class="aud-body"><div class="aud-act">${esc(a.action)} <span class="mono muted small">${docNo("АУД", a.id)}</span></div>
        <div class="aud-who"><b>${a.targetUser ? esc(a.targetUser.name) : a.target ? "№" + a.target : "—"}</b>${a.details ? ` · ${esc(a.details)}` : ""}</div>
        <div class="muted small">Ухвалив: ${a.actorUser ? esc(a.actorUser.name) : "система «Сова»"}</div></div></div>`).join("") || '<div class="empty">Записів немає.</div>'}</div>`;
}

/* ---------------- кадри: анкети кандидатів (ВВБ → ВКПП) і заявки на допуск ---------------- */
const CST = { vvb: ["chip wait", "Перевірка ВВБ"], vkpp: ["chip wait", "Очікує ВКПП"], ok: ["chip ok", "Погоджено · зв'язатись"], rej: ["chip bad", "Відмовлено"] };
const candChip = (c) => `<span class="${CST[c.status][0]}">${CST[c.status][1]}</span>`;
const docNo = (p, n) => `${p}-${String(n).padStart(4, "0")}`;

const CDOCS = { passport: "Паспорт громадянина", med: "Медична карта", military: "Військовий квиток", kmb: "КМБ у НГУ (замість квитка)", idcard: "Посвідчення особи" };
const CDRIVE = { A: "A", B: "B", CD: "C/D", water: "Водний", air: "Повітряний" };
const CLICS = { weapon: "На зброю", hunt: "На полювання", fish: "На рибальство" };
const CHOUSE = { none: "Немає", flat: "Квартира", house: "Будинок", rent: "Орендоване" };
const dash = (v) => esc(v && String(v).trim() && !/^(немає|нема|-|—)$/i.test(String(v).trim()) ? v : "—");

/* Перевірка вимог: п. 1.4 Положення про стажування СБУ, ст. 8 Закону «Про державні документи», пп. 1.35/1.37/1.38 правил держорганізацій */
function candChecks(x) {
  const d = x.docs || [];
  return [
    ["Паспорт громадянина", d.includes("passport")], ["Медична карта", d.includes("med")], [d.includes("kmb") && !d.includes("military") ? "Військовий квиток → КМБ у НГУ" : "Військовий квиток", d.includes("military") || d.includes("kmb")],
    ["Не перебуває в розшуку", !x.wanted], ["Без активного Warn", !x.warn], ["Не звільнявся протягом доби", !x.fired_1d],
  ];
}

function candRoute(c) {
  const st = c.status, rejAt = st === "rej" ? (c.vkpp_t ? "vkpp" : "vvb") : null;
  const steps = [
    ["Подано", "done", fmtDT(c.t)],
    ["Перевірка ВВБ", rejAt === "vvb" ? "bad" : c.vvb_t ? "done" : "cur", c.vvb_t ? `${esc(c.vvbName || "—")} · ${fmtDT(c.vvb_t)}` : "очікує"],
    ["Рішення ВКПП", rejAt === "vkpp" ? "bad" : c.vkpp_t ? "done" : st === "vkpp" ? "cur" : "", c.vkpp_t ? `${esc(c.vkppName || "—")} · ${fmtDT(c.vkpp_t)}` : st === "vkpp" ? "очікує" : ""],
    ["Зв'язок і допуск", st === "ok" ? "cur" : "", st === "ok" ? "ВКПП запрошує на сервер" : ""],
  ];
  return `<ol class="dz-route">${steps.map(([t, s, sub]) => `<li class="${s}"><i></i><b>${t}</b>${sub ? `<span>${sub}</span>` : ""}</li>`).join("")}</ol>`;
}

function candCard(c, r) {
  if (c.claim && c.claim.until <= Date.now()) c = { ...c, claim: null };  // бронь минула — анкета знову вільна
  const x = c.extra || { docs: [], drive: [], lics: [] };
  const mine = (c.status === "vvb" && r.vvb) || (c.status === "vkpp" && r.vkpp);
  const checks = candChecks(x);
  const fit = checks.every((k) => k[1]);
  const stamp = c.status === "rej" ? ["bad", "ВІДМОВЛЕНО"] : c.status === "ok" ? ["ok", "ПОГОДЖЕНО"] : fit ? ["ok", "ВІДПОВІДАЄ ВИМОГАМ"] : ["bad", "НЕ ВІДПОВІДАЄ ВИМОГАМ"];
  const legal = [x.record && "Судимості", x.wanted && "У розшуку"].filter(Boolean);
  return `<article class="card dz" id="cand-${c.id}">
  <header class="dz-head">
    <div><div class="dz-eyebrow">Служба безпеки штату NG · ВВБ / ВКПП</div><h3>ОСОБОВА СПРАВА КАНДИДАТА</h3></div>
    <div class="dz-no"><span>справа</span><b>${docNo("АНК", c.id)}</b>${candChip(c)}<button class="btn sm" data-a="pdfel" data-sel="#cand-${c.id}" data-name="${docNo("АНК", c.id)}_${esc(c.name)}">⬇ PDF</button></div>
  </header>
  <div class="dz-grif">ДЛЯ СЛУЖБОВОГО КОРИСТУВАННЯ</div>
  <div class="dz-top">
    <figure class="dz-photo">${c.photoUrl ? `<img src="${esc(c.photoUrl)}" alt="Фото кандидата" loading="lazy">` : "<div>ФОТО<br>ВІДСУТНЄ</div>"}
      <figcaption>STATIC ID ${c.sid}</figcaption></figure>
    <div class="dz-id">
      <div class="dz-name">${esc(c.name)}</div>
      <dl class="dz-kv">
        <dt>Static ID</dt><dd class="mono">${c.sid}</dd>
        <dt>Дата народження</dt><dd>${dash(x.birth)}</dd>
        <dt>Стать</dt><dd>${x.gender === "ж" ? "Жіноча" : x.gender === "ч" ? "Чоловіча" : "—"}</dd>
        <dt>Телефон (IC)</dt><dd class="mono">${dash(x.phone)}</dd>
        <dt>Discord</dt><dd class="mono">${dash(c.discord_name)}</dd>
        <dt>OOC</dt><dd>${esc(c.age || "—")} р.${x.online ? " · онлайн " + esc(x.online) : ""}</dd>
      </dl>
    </div>
    <div class="dz-verdict">
      <div class="dz-stamp ${stamp[0]}">${stamp[1]}</div>
      <ul class="dz-checks">${checks.map(([t, ok]) => `<li class="${ok ? "ok" : "bad"}">${t}</li>`).join("")}</ul>
    </div>
  </div>
  <div class="dz-grid">
    <section><h4><b>I</b>Документи</h4>
      <div class="dz-docs">${["passport", "med", (x.docs || []).includes("kmb") && !(x.docs || []).includes("military") ? "kmb" : "military", "idcard"].filter((k) => k !== "idcard" || (x.docs || []).includes(k))
        .map((k) => `<span class="${k === "kmb" ? "warn" : (x.docs || []).includes(k) ? "ok" : "bad"}">${CDOCS[k]}</span>`).join("")}</div>
      <dl class="dz-kv"><dt>Посвідчення водія</dt><dd>${esc((x.drive || []).map((d) => CDRIVE[d]).join(" · ") || "—")}</dd>
        <dt>Ліцензії</dt><dd>${esc((x.lics || []).map((l) => CLICS[l]).join(" · ") || "—")}</dd></dl></section>
    <section><h4><b>II</b>Майно</h4>
      <dl class="dz-kv"><dt>Житло</dt><dd>${esc(CHOUSE[x.housing] || "—")}${x.housing_note ? ` <span class="muted">(${esc(x.housing_note)})</span>` : ""}</dd>
        <dt>Транспорт</dt><dd>${dash(x.cars)}</dd><dt>Бізнес</dt><dd>${dash(x.business)}</dd></dl></section>
    <section><h4><b>III</b>Правова історія</h4>
      <div class="dz-docs">${legal.length ? legal.map((t) => `<span class="bad">${t}</span>`).join("") : '<span class="ok">Судимостей і розшуку немає</span>'}</div>
      <dl class="dz-kv">${x.record_note ? `<dt>Судимості</dt><dd>${esc(x.record_note)}</dd>` : ""}<dt>Адмінпорушення</dt><dd>${dash(x.admin_note)}</dd></dl></section>
    <section><h4><b>IV</b>Службовий досвід</h4><p class="dz-text">${esc(c.exp || "—")}</p></section>
    <section class="wide"><h4><b>V</b>Мотивація</h4><p class="dz-text quote">${esc(c.motive || "—")}</p></section>
    <section class="wide"><h4><b>VI</b>Трудова книжка</h4>${c.workUrl
      ? `<a href="${esc(c.workUrl)}" target="_blank" rel="noopener" title="Відкрити в повному розмірі"><img src="${esc(c.workUrl)}" alt="Трудова книжка кандидата" loading="lazy" style="display:block;max-width:100%;max-height:520px;border:1px solid var(--line2)"></a>`
      : '<p class="dz-text muted">Не додано (анкета подана до запровадження цього пункту).</p>'}</section>
  </div>
  ${c.note ? `<div class="dz-note"><b>Причина відмови:</b> ${esc(c.note)}</div>` : ""}
  ${candRoute(c)}
  ${r.vvb || r.vkpp ? `<div class="dz-del"><button class="btn sm bad" data-a="del" data-url="/api/hr/cand/${c.id}/delete" data-q="Видалити анкету ${docNo("АНК", c.id)} (спам, дубль)? Фото кандидата й трудову книжку теж буде видалено.">🗑 Видалити анкету</button></div>` : ""}
  ${mine ? `<footer class="dz-act"><span class="muted small">${c.status === "vvb" ? "Висновок Відділу внутрішньої безпеки" : "Рішення Відділу кадрів та підготовки персоналу"}
      ${c.claim ? `<br><b class="${c.claim.mine ? "" : "warn"}">🔒 В роботі: ${c.claim.mine ? "у вас" : esc(c.claim.name)} — до ${new Date(c.claim.until).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}</b>` : ""}</span>
    <div class="acts">${!c.claim ? `<button class="btn" data-a="candclaim" data-id="${c.id}">🔒 Взяти в роботу (1 год)</button>`
      : c.claim.mine ? `<button class="btn sm" data-a="candclaim" data-id="${c.id}">+1 год</button><button class="btn sm" data-a="candclaim" data-id="${c.id}" data-rel="1">Звільнити</button>`
      : r.lead ? `<button class="btn sm" data-a="candclaim" data-id="${c.id}" data-rel="1">Зняти бронь</button>` : ""}
    ${!c.claim || c.claim.mine ? `<button class="btn ok" data-a="cand" data-id="${c.id}" data-d="ok">${c.status === "vvb" ? "Погодити й передати до ВКПП" : "Погодити зарахування"}</button>
    <button class="btn bad" data-a="cand" data-id="${c.id}" data-d="rej">Відмовити</button>` : '<span class="muted small">Рішення ухвалює той, хто взяв анкету в роботу.</span>'}</div></footer>` : ""}
</article>`;
}

async function vHr() {
  const d = await call("/api/hr");
  const r = d.rights;
  const t = tab("hr", "cand");
  const head = tabsBar("hr", [["cand", "Анкети кандидатів", d.cand.length], ...(r.vkpp ? [["access", "Заявки на допуск", d.access.length]] : []), ["done", "Архів рішень"]], "cand");
  const stage = r.vvb && r.vkpp ? "ВВБ перевіряє анкети, ВКПП приймає на службу." : r.vvb ? "Ви перевіряєте анкети як ВВБ: погоджена анкета йде до ВКПП." : "Ви погоджуєте зарахування як ВКПП: після погодження зв'яжіться з кандидатом у Discord і запросіть на сервер, там він оформить допуск і отримає «Стажера».";
  const note = `<p class="note">${stage} Усі рішення бот дублює в Discord: картки в каналах оновлюються.</p>`;
  if (t === "access") {
    if (!d.access.length) return head + note + '<div class="empty">Немає заявок на допуск.</div>';
    return head + note + `<div class="card"><div class="tbl-wrap"><table class="t"><thead><tr><th>Заявка</th><th>Ім'я</th><th>Static ID</th><th>Подано</th><th class="r">Рішення</th></tr></thead><tbody>
      ${d.access.map((a) => `<tr><td class="mono">${docNo("ЗД", a.id)}</td><td>${esc(a.name)}</td><td class="num">№${a.sid}</td><td class="muted num">${fmtDT(a.t)}</td>
        <td class="r"><div class="acts" style="justify-content:flex-end"><button class="btn sm ok" data-a="accd" data-id="${a.id}" data-d="ok">Надати допуск</button><button class="btn sm bad" data-a="accd" data-id="${a.id}" data-d="rej">Відмовити</button><button class="btn sm" data-a="del" data-url="/api/hr/access/${a.id}/delete" data-q="Видалити заявку на допуск (спам, дубль)?" title="Видалити">🗑</button></div></td></tr>`).join("")}
      </tbody></table></div></div>`;
  }
  if (t === "done") {
    const acc = d.accessDone.map((a) => `<tr><td class="mono">${docNo("ЗД", a.id)}</td><td>${esc(a.name)} <span class="muted">№${a.sid}</span></td><td>${a.status === "ok" ? '<span class="chip ok">Допуск надано</span>' : '<span class="chip bad">Відмовлено</span>'}</td><td>${esc(a.reviewerName || "—")}</td><td class="muted num">${fmtDT(a.reviewed)}</td></tr>`).join("");
    return head + (d.candDone.length ? d.candDone.map((c) => candCard(c, r)).join("") : '<div class="empty">Розглянутих анкет ще немає.</div>')
      + (acc ? `<div class="card"><header><h3>Заявки на допуск</h3></header><div class="tbl-wrap"><table class="t"><thead><tr><th>Заявка</th><th>Заявник</th><th>Рішення</th><th>Хто</th><th>Коли</th></tr></thead><tbody>${acc}</tbody></table></div></div>` : "");
  }
  return head + note + (d.cand.length ? d.cand.map((c) => candCard(c, r)).join("") : '<div class="empty">Немає анкет на розгляд.</div>');
}

const HOOKS = [];
const VIEWS = { home: vHome, act: vAct, rap: vRap, audit: vAudit, hr: vHr };

/* ---------------- адреси сторінок: #/розділ/вкладка/документ ----------------
   Кожен екран має свою адресу: працюють «Назад» / «Вперед» (браузер, планшет), оновлення сторінки й посилання.
   Розділ описує свій стан у ROUTES[розділ] = { get: () => [частини адреси], set: (частини) => стан }.
   Без опису — адреса з поточної вкладки розділу. Переглядач файлів додає «/~/<id файлу>». */
const ROUTES = {};
const defRoute = (v) => ({ get: () => [UI.tabs[v]], set: (p) => { if (p[0]) UI.tabs[v] = p[0]; else delete UI.tabs[v]; } });
const isId = (x) => /^\d+$/.test(x || "");
ROUTES.home = { get: () => [], set: () => {} };
ROUTES.act = { get: () => UI.actId ? [UI.actId] : /^prot/.test(UI.tabs.act) ? [UI.tabs.act, ...window.SOVA.protRoute.get()] : [UI.tabs.act],
  set: (p) => { UI.actId = isId(p[0]) ? +p[0] : null; if (!UI.actId) { if (p[0]) UI.tabs.act = p[0]; else delete UI.tabs.act; }
    window.SOVA.protRoute.set(/^prot/.test(p[0]) ? p.slice(1) : []); } };
ROUTES.rap = { get: () => UI.rapId ? [UI.rapId] : UI.tabs.rap === "new" ? ["new", UI.rapType] : [UI.tabs.rap],
  set: (p) => { UI.rapId = isId(p[0]) ? +p[0] : null; if (!UI.rapId) { if (p[0]) UI.tabs.rap = p[0]; else delete UI.tabs.rap; } if (p[0] === "new" && p[1]) UI.rapType = p[1]; } };
let fromHistory = false, lastPath = "", DIRTY = false;
function routePath() {
  const parts = ((ROUTES[UI.view] || defRoute(UI.view)).get() || []).filter((x) => x !== null && x !== undefined && x !== "");
  return "#/" + UI.view + (parts.length ? "/" + parts.map((x) => encodeURIComponent(x)).join("/") : "") + (UI.file ? "/~/" + encodeURIComponent(UI.file) : "");
}
// розібрати адресу: розділ, його частини й відкритий у переглядачі файл
function parseRoute(hash) {
  const parts = (hash || "").replace(/^#\/kb\/prot/, "#/act/prot")  // старі посилання з Discord
    .replace(/^#\/staff\/appoint(?=\/|$)/, "#/orders").replace(/^#\/staff\/orders(?=\/|$)/, "#/orders/ng")
    .replace(/^#\/?/, "").split("/").filter(Boolean).map((x) => { try { return decodeURIComponent(x); } catch (e) { return x; } });
  const fi = parts.indexOf("~");
  return { view: parts[0] || "home", parts: (fi >= 0 ? parts.slice(0, fi) : parts).slice(1), file: fi >= 0 ? parts[fi + 1] || null : null };
}
function applyRoute(hash) {
  const r = parseRoute(hash);
  if (r.view !== UI.view) HOOKS.forEach((f) => f(r.view));  // інші розділи скидають свій стан, як при переході з меню
  UI.view = r.view;
  UI.actId = null; UI.rapId = null;
  try { (ROUTES[r.view] || defRoute(r.view)).set(r.parts); } catch (e) { console.warn("Адреса", hash, e); }
  UI.file = r.file;
}
// після кожного рендеру — записати адресу; новий екран = новий запис в історії, той самий — без змін
function syncUrl() {
  const p = routePath();
  if (p !== location.hash) {
    if (fromHistory || !location.hash || !lastPath) history.replaceState({ y: 0 }, "", p);
    else history.pushState({ y: 0 }, "", p);
  }
  lastPath = p; fromHistory = false;
  document.title = `${TITLES[UI.view]} · СОВА`;
  const open = document.getElementById("viewer");
  if (UI.file && !(open && !open.hidden && open.dataset.id === UI.file)) openViewer(UI.file);
  else if (!UI.file) closeViewer();
}
// позиція прокрутки кожного запису історії — щоб «Назад» повертав на те саме місце
history.scrollRestoration = "manual";  // інакше браузер після «Назад» перебиває її своєю
let scrollT = 0;
let sideY = null;  // null — прокрутку змінює сам сайт (перехід, нові дані), меню лишається на місці
const holdSide = () => { sideY = null; setTimeout(() => { sideY ??= scrollY; }, 50); };
addEventListener("scroll", () => {
  const side = $(".side"), d = sideY === null ? 0 : scrollY - sideY;
  if (side && d) {  // меню, вище за вікно, гортається разом зі сторінкою і доходить до краю не пізніше за неї
    const page = d > 0 ? document.documentElement.scrollHeight - innerHeight - sideY : sideY;
    const menu = d > 0 ? side.scrollHeight - side.clientHeight - side.scrollTop : side.scrollTop;
    side.scrollTop += d * Math.max(1, page > 0 ? menu / page : 1);
  }
  sideY = scrollY;
  clearTimeout(scrollT);
  // поки вантажиться новий екран, адреса ще стара, а прокрутка вже скинута — не записуємо її старому екрану
  scrollT = setTimeout(() => { if (routePath() !== location.hash) return; try { history.replaceState({ ...(history.state || {}), y: scrollY }, ""); } catch (e) {} }, 250);
}, { passive: true });
addEventListener("popstate", () => {
  $("dialog.ask, dialog.pal")?.close();
  if (!TOKEN || !ME) return;
  const was = parseRoute(lastPath), now = parseRoute(location.hash);
  const sameScreen = was.view === now.view && was.parts.join("/") === now.parts.join("/");
  if (!sameScreen && DIRTY && !confirm("Є незбережені зміни у формі. Вийти без збереження?")) { history.pushState({ y: scrollY }, "", lastPath); return; }
  if (sameScreen) {  // змінився лише переглядач файлу — без перемальовування сторінки
    UI.file = now.file; lastPath = location.hash;
    return now.file ? openViewer(now.file) : closeViewer();
  }
  DIRTY = false;
  applyRoute(location.hash);
  fromHistory = true;
  render();  // прокрутку з історії відновлює сам render()
});
// незбережені зміни: введення у формах на сторінці; попередження при виході зі сторінки чи закритті вкладки
document.addEventListener("input", (e) => {
  if (e.target.closest("#view form, #view .kf-ed, #view [data-f]") && e.target.type !== "search" && !/-q$/.test(e.target.id || "")) {
    DIRTY = true;
    clearTimeout(draftT); draftT = setTimeout(saveDraft, 700);
  }
});
// після надсилання форми DIRTY скидає render() — лише коли збереження вдалося; при помилці попередження про вихід лишається
addEventListener("beforeunload", (e) => { if (DIRTY) { e.preventDefault(); e.returnValue = ""; } });
// кнопки переходу поза формою (меню, вкладки, «← назад», відкрити документ) — спитати, якщо форма змінена
const LEAVE = /^(nav|go|goto|tab|\w*back|\w*open|\w*tab|kbopen|dpsel)$/;
const CANCEL = /^(\w*back|\w*cancel)$/;  // «Скасувати» / «← Назад» усередині форми — теж вихід без збереження
function leaveOk(b) {
  const a = b.dataset.a || "";
  const leaving = (LEAVE.test(a) && !b.closest("form")) || CANCEL.test(a);
  if (!DIRTY || !leaving) return true;
  if (!confirm("Є незбережені зміни у формі. Вийти без збереження?")) return false;
  DIRTY = false;
  return true;
}

/* ---------------- переглядач скрінів і відео всередині сайту (своя адреса: «Назад» закриває його) ---------------- */
async function openViewer(id) {
  let box = document.getElementById("viewer");
  if (!box) {
    box = document.createElement("div");
    box.id = "viewer";
    box.className = "viewer";
    box.addEventListener("click", (e) => { if (e.target === box || e.target.closest("[data-vclose]")) closeFile(); });
    document.body.append(box);
  }
  box.dataset.id = id;
  box.innerHTML = '<div class="viewer-bar"><span class="spin"></span><span class="sp"></span><button class="btn sm" data-vclose>✕ Закрити</button></div>';
  box.hidden = false;
  document.body.classList.add("viewer-on");
  try {
    const r = await call(`/api/files/${encodeURIComponent(id)}/url`);
    if (box.dataset.id !== id) return;
    const ext = (new URL(r.url).pathname.split(".").pop() || "").toLowerCase();
    const link = safeUrl(r.link || "");
    const media = link ? `<div class="viewer-file"><p>🔗 Це ярлик посилання (.${esc(ext)}), а не сам файл. Він веде сюди:</p><code class="viewer-link">${esc(link)}</code>
        <a class="btn gold" href="${esc(link)}" target="_blank" rel="noopener">Відкрити посилання</a></div>`
      : /^(png|jpe?g|gif|webp|bmp)$/.test(ext) ? `<img src="${esc(r.url)}" alt="Файл">`
      : /^(mp4|webm|mov|m4v)$/.test(ext) ? `<video src="${esc(r.url)}" controls autoplay playsinline></video>`
      : `<div class="viewer-file"><p>Цей файл (.${esc(ext)}) не відкривається в переглядачі.</p><a class="btn gold" href="${esc(r.url)}" target="_blank" rel="noopener">Відкрити файл</a></div>`;
    box.innerHTML = `<div class="viewer-bar"><a class="btn sm" href="${esc(r.url)}" target="_blank" rel="noopener" download>⬇ Завантажити</a><span class="sp"></span><button class="btn sm" data-vclose>✕ Закрити</button></div><div class="viewer-body">${media}</div>`;
  } catch (e) {
    box.innerHTML = `<div class="viewer-bar"><span class="sp"></span><button class="btn sm" data-vclose>✕ Закрити</button></div><div class="viewer-body"><p class="note bad">${esc(e.message)}</p></div>`;
  }
}
function closeViewer() {
  const box = document.getElementById("viewer");
  if (box) { box.hidden = true; box.innerHTML = ""; delete box.dataset.id; }
  document.body.classList.remove("viewer-on");
}
// відкрити файл: новий запис історії; закрити — «Назад» (якщо відкрили ми) або просто прибрати з адреси
function showFile(id) {
  UI.file = id;
  const p = routePath();
  history.pushState({ y: scrollY, file: id }, "", p);
  lastPath = p;
  openViewer(id);
}
function closeFile() {
  if (history.state && history.state.file) return history.back();
  UI.file = null;
  const p = routePath();
  history.replaceState({ y: scrollY }, "", p);
  lastPath = p;
  closeViewer();
}
addEventListener("keydown", (e) => { if (e.key === "Escape" && UI.file) closeFile(); });

/* ---------------- рендер ---------------- */
async function boot() {
  try {
    [META, ME] = await Promise.all([META || call("/api/meta"), call("/api/me"), window.SOVA.loadTags && window.SOVA.loadTags()]);
    meAt = Date.now();
  } catch (e) {
    if (!TOKEN) return render();
    // Бот перезапускається або тунель ще не піднявся: вхід збережено — чекаємо й пробуємо знову, а не показуємо екран входу
    if (e.status === 0 || e.status >= 500 || /зв'язку/.test(e.message)) {
      if (!$("#rejoin")) $("#app").innerHTML = `<div class="login" id="rejoin"><div class="login-card"><img src="sbu-logo.webp" alt="" width="120" height="120">
        <h1>ЄІС «СОВА»</h1><p class="sub"><span class="spin"></span> Відновлюю зв'язок із ботом… Вхід збережено, сторінка відкриється автоматично.</p></div></div>`;
      return setTimeout(boot, 5000);
    }
    return render(e.message);
  }
  applyRoute(location.hash);
  fromHistory = true;  // перший екран — замінити запис, а не додавати
  await render();
}

// Оболонка (меню, шапка) не перебудовується: у старій змінюється лише те, що відрізняється від нової.
// keep — #view, який лишається як є, поки їдуть свіжі дані
function morph(a, b, keep) {
  if (a.id === "fx-clock" || a.className === "nav-pill" || a.isEqualNode(b)) return;
  if (a.nodeName !== b.nodeName || a.id !== b.id || a.id === "view") return a.replaceWith(b);
  if (a.nodeType !== 1) { a.data = b.data; return; }
  for (const { name } of [...a.attributes]) if (!b.hasAttribute(name)) a.removeAttribute(name);
  for (const { name, value } of [...b.attributes]) if (a.getAttribute(name) !== value) a.setAttribute(name, value);
  const end = keep && keep.parentNode === a ? keep : null;  // #view — останній у .main
  const was = [...a.childNodes].filter((n) => n !== end), now = [...b.childNodes].filter((n) => !end || n.id !== "view");
  now.forEach((n, i) => { if (was[i]) morph(was[i], n, keep); else a.insertBefore(n, end); });
  was.slice(now.length).forEach((n) => n.remove());
}
function paintShell(html, keep) {
  const old = $(".shell");
  if (!old) { $("#app").innerHTML = html; return; }
  const t = document.createElement("template");
  t.innerHTML = html;
  morph(old, t.content.firstElementChild, keep);
}
// підсвітка активного пункту меню переїжджає, а не блимає
function placePill() {
  const pill = $(".nav-pill"), on = $("nav.nav a.on");
  if (!pill) return;
  pill.hidden = !on;
  if (!on) return;
  const first = !pill.style.width;
  if (first) pill.style.transition = "none";
  Object.assign(pill.style, { translate: `${on.offsetLeft}px ${on.offsetTop}px`, width: on.offsetWidth + "px", height: on.offsetHeight + "px" });
  if (first) { void pill.offsetWidth; pill.style.transition = ""; }
}
addEventListener("resize", placePill);
document.fonts?.ready.then(placePill);  // зі справжнім шрифтом пункти трохи іншої висоти

async function render(err) {
  if (!TOKEN || !ME) {
    document.title = "Кабінет СБУ «Сова»";
    $("#app").innerHTML = viewLogin(err);
    checkBot();
    return;
  }
  if (!NAV.find((n) => n[0] === UI.view && navOk(n))) UI.view = (NAV.find(navOk) || ["home"])[0];
  const meP = Date.now() - meAt > ME_FRESH ? refreshMe() : null;  // не чекаємо: екран перемикається одразу
  const gen = ++RENDER_GEN;
  holdSide();
  // та сама сторінка (дія над документом, фільтр) — показуємо попередній вміст і повертаємо прокрутку, а не «Завантаження…» зверху
  const same = !!$("#view") && LAST_PATH === routePath();
  const back = fromHistory ? (history.state && history.state.y) || 0 : null;  // «Назад» — на те саме місце
  const y = scrollY, cur = $("#view");
  const path = routePath(), saved = same || UI.view === "game" ? undefined : PAGES.get(path);  // тренажери самі запускають код на своїй сторінці
  const nav = $("nav.nav"), side = $(".side"), navAt = nav && [side.scrollTop, nav.scrollLeft], navFocus = nav && nav.contains(document.activeElement), hubFocus = !!document.activeElement?.closest(".hub");
  // інша вкладка чи документ того ж розділу — попередній вміст лишається, доки не приїде новий
  const stay = same || (!!cur && saved === undefined && UI.view !== "game" && cur.dataset.v === UI.view);
  try {
    paintShell(viewShell(stay ? "" : saved ?? loading), stay ? cur : null);
    if (stay) {
      cur.dataset.quiet = "1";
      cur.inert = !same;
      cur.toggleAttribute("aria-busy", false);
      if (same) scrollTo(0, y); else cur.setAttribute("aria-busy", "true");
    }
    else if (saved !== undefined) {
      $("#view").setAttribute("aria-busy", "true");
      $("#view").querySelectorAll("form").forEach((f) => { f.inert = true; });  // введене в стару форму зникло б разом із нею
      if (back !== null) scrollTo(0, back);
    }
    keepNav(navAt, navFocus);
    if (hubFocus) $(".hub [aria-current]")?.focus({ preventScroll: true });
  } catch (e) {
    $("#app").innerHTML = `<div class="login"><div class="login-card"><p class="note bad">${esc(e.message)}</p><button class="btn" data-a="logout">Вийти</button></div></div>`;
    return;
  }
  const view = UI.view;
  try {
    const html = await VIEWS[view]();
    if (gen !== RENDER_GEN) return;  // поки чекали відповіді, відкрито інший екран
    if (UI.view === view && $("#view")) {
      const now = scrollY;  // поки їхали дані, людина могла прогорнути сторінку
      if (saved !== undefined) $("#view").dataset.quiet = "1";
      $("#view").inert = false;
      $("#view").dataset.v = view;
      $("#view").innerHTML = html; holdSide();
      if (same || saved !== undefined) scrollTo(0, now); else if (back !== null || stay) scrollTo(0, back || 0);
      // екрани з формами не запам'ятовуємо (чернетка, таймер іспиту); на головній форма другорядна — там вона лише вимкнена до оновлення
      if (view === "home" || !html.includes("<form")) PAGES.set(routePath(), html); else PAGES.delete(routePath());
    }
  } catch (e) {
    if (gen !== RENDER_GEN) return;
    if ($("#view")) { $("#view").inert = false; $("#view").innerHTML = `<p class="note bad">${esc(e.message)}</p>`; }
  }
  if (!TOKEN || !ME) return;  // сесія завершилась, поки чекали: уже показано вхід
  $("#view")?.removeAttribute("aria-busy");
  DIRTY = false;
  if (UI.view === view) { syncUrl(); restoreDraft(); LAST_PATH = routePath(); a11y(); }
  // бали, права чи лічильники в меню змінились — тихо перемалювати, якщо людина ще на цьому екрані й нічого не вводить
  if (meP) meP.then((changed) => { if (changed && TOKEN && ME && gen === RENDER_GEN && !DIRTY) render(); });
}
// меню перемальовується разом зі сторінкою: лишаємо його прокрутку й фокус, а на телефоні показуємо активний пункт
function keepNav(at, focus) {
  const nav = $("nav.nav"), on = nav.querySelector(".on");
  if (at) { $(".side").scrollTop = at[0]; nav.scrollLeft = at[1]; }
  placePill();
  if (!on) return;
  const n = nav.getBoundingClientRect(), o = on.getBoundingClientRect();
  const side = $(".side"), below = o.bottom - side.getBoundingClientRect().bottom;
  if (below > 0 && side.scrollHeight > side.clientHeight) side.scrollTop += below + 12;
  if (o.left < n.left || o.right > n.right) nav.scrollLeft += o.left - n.left - (n.width - o.width) / 2;
  if (focus) on.focus({ preventScroll: true });
}
let RENDER_GEN = 0, LAST_PATH = "";
// клавіатура й екранні читачі: клікабельні картки фокусуються, кнопки-іконки мають підпис
const ICON_LABEL = { "🗑": "Видалити", "✕": "Прибрати", "+1 год": "Продовжити бронь на годину" };
function a11y() {
  document.querySelectorAll("#view [data-a]:not(button):not(a):not(input):not(select):not(textarea):not([tabindex])").forEach((el) => {
    el.tabIndex = 0; el.setAttribute("role", "button");
  });
  document.querySelectorAll("#view button:not([aria-label])").forEach((b) => {
    const l = ICON_LABEL[b.textContent.trim()];
    if (l) { b.setAttribute("aria-label", l); if (!b.title) b.title = l; }
  });
}
document.addEventListener("keydown", (e) => {
  if ((e.key !== "Enter" && e.key !== " ") || !e.target.matches || !e.target.matches("[data-a][role=button]")) return;
  e.preventDefault(); e.target.click();
});

let meAt = 0;  // коли востаннє оновлювали дані співробітника (бали, баланс для підвищення, лічильники в меню)
const ME_FRESH = 30_000;
async function refreshMe() {  // true — щось змінилось
  const was = JSON.stringify(ME);
  try { ME = await call("/api/me"); meAt = Date.now(); } catch (e) {}
  return JSON.stringify(ME) !== was;
}
// Повернення у вкладку чи застосунок: свіжі бали (напр., поки людини не було, начальник підтвердив звіт).
// Форму, яку людина заповнює, не чіпаємо; прокрутка лишається на місці.
// Нова версія сайту: сторінка, відкрита давно (планшет, вкладка на весь день), сама перезавантажується —
// інакше людина й далі працює старим кодом (напр., шле в Discord криві картинки документів). Форму, яку заповнюють, не перериваємо.
const assetVer = (doc) => [...doc.querySelectorAll("script[src*=\"?v=\"], link[href*=\"?v=\"]")].map((n) => n.getAttribute("src") || n.getAttribute("href")).sort().join("|");
let updTold = false;
async function checkUpdate() {
  try {
    const html = await (await fetch(`index.html?u=${Date.now()}`, { cache: "no-store" })).text();
    const live = assetVer(new DOMParser().parseFromString(html, "text/html")), mine = assetVer(document);
    if (!live || !mine || live === mine || $("dialog[open]")) return;
    if (!DIRTY) return location.reload();
    if (!updTold) { updTold = true; toast("Вийшло оновлення сайту: збережіть форму — і сторінка оновиться сама", 1); }
  } catch (e) {}
}
setInterval(checkUpdate, 5 * 60 * 1000);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") checkUpdate(); });
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || !TOKEN || !ME || DIRTY || Date.now() - meAt < ME_FRESH) return;
  render();
});

// номер документа → його адреса на сайті
const DOC_PATHS = { "ЗВТ": "act/{}", "РАП": "rap/{}", "КФ": "cases/{}", "ПЗ": "act/prot/{}", "КЛ": "fin/{}", "КЛП": "pet/{}", "ПВС": "pet/{}", "ЗВК": "fin/{}", "ВП": "bonus/{}",
  "НС": "disc/journal", "НП": "orders/np/{}", "НГ": "orders/ng/{}", "АНК": "hr" };
const LAT = { Z: "З", V: "В", T: "Т", R: "Р", A: "А", P: "П", K: "К", F: "Ф", L: "Л", N: "Н", S: "С", G: "Г", H: "Н", C: "С" };
function docPath(q) {
  const m = String(q || "").trim().toUpperCase().replace(/[A-Z]/g, (c) => LAT[c] || c).match(/^([А-ЯІЇЄҐ]{2,3})[\s№#-]*0*(\d{1,6})$/);
  return m && DOC_PATHS[m[1]] ? DOC_PATHS[m[1]].replace("{}", m[2]) : null;
}

/* ---------------- швидкий пошук (Ctrl+K): розділ, часта дія або документ за номером ---------------- */
function paletteItems() {
  const p = ME.pending || {}, ok = (v) => navOk(NAV.find((n) => n[0] === v));
  return [
    ["Новий звіт", "act/new", true], ["Рапорт на підвищення", "rap/new/promo", !!ME.promo], ["Рапорт на відпустку", "rap/new/vac", true],
    ["Звіти на перевірку", "act/review", p.acts], ["Рапорти на розгляд", "rap/review", p.raps],
  ].filter(([, path, on]) => on && ok(path.split("/")[0])).map(([t, path, n]) => ({ t, path, ic: path.split("/")[0], k: n === true ? "Дія" : `Чекають: ${n}` }))
    .concat(NAV.filter(navOk).map(([v, t]) => ({ t, path: v, ic: v, k: "Розділ" })));
}
function openPalette() {
  if ($("dialog[open]")) return;
  const all = paletteItems(), d = document.createElement("dialog"), low = (s) => s.toLowerCase().replace(/[’ʼ`]/g, "'");
  let list = all, at = 0;
  d.className = "pal"; d.setAttribute("aria-label", "Швидкий пошук");
  d.innerHTML = `<input class="pal-q" role="combobox" aria-expanded="true" aria-controls="pal-l" aria-label="Розділ, дія або номер документа" placeholder="Розділ, дія або № документа" autocomplete="off" spellcheck="false">
    <ul id="pal-l" role="listbox" aria-label="Результати"></ul><p class="pal-none" role="status" hidden>Нічого не знайдено. Спробуйте назву розділу або номер, напр. ЗВТ-0042.</p>`;
  const inp = d.querySelector("input"), ul = d.querySelector("ul");
  const mark = () => {
    [...ul.children].forEach((li, i) => li.setAttribute("aria-selected", i === at));
    inp.setAttribute("aria-activedescendant", list.length ? "pal-" + at : "");
    ul.children[at]?.scrollIntoView({ block: "nearest" });
  };
  const draw = () => {
    ul.innerHTML = list.map((x, i) => `<li id="pal-${i}" role="option">${ico(x.ic)}<span>${esc(x.t)}</span><small>${esc(x.k)}</small></li>`).join("");
    d.querySelector(".pal-none").hidden = list.length > 0;
    mark();
  };
  const go = (x) => {
    if (!x) return;
    d.close();
    if (DIRTY && !confirm("Є незбережені зміни у формі. Вийти без збереження?")) return;
    DIRTY = false;
    A.goto({ dataset: { path: x.path } });
  };
  inp.oninput = () => {
    const words = low(inp.value).split(/\s+/).filter(Boolean), doc = docPath(inp.value), v = doc && doc.split("/")[0];
    list = all.filter((x) => words.every((w) => low(x.t).includes(w)));
    if (doc && navOk(NAV.find((n) => n[0] === v))) list.unshift({ t: `Відкрити ${inp.value.trim().toUpperCase()}`, path: doc, ic: v, k: "Документ" });
    at = 0; draw();
  };
  inp.onkeydown = (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step && list.length) { e.preventDefault(); at = (at + step + list.length) % list.length; mark(); }
    if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); go(list[at]); }
  };
  ul.onmousemove = (e) => { const i = [...ul.children].indexOf(e.target.closest("li")); if (i >= 0 && i !== at) { at = i; mark(); } };
  ul.onclick = (e) => { const i = [...ul.children].indexOf(e.target.closest("li")); if (i >= 0) go(list[i]); };
  d.onclick = (e) => { if (e.target === d) d.close(); };  // клік повз вікно
  d.onclose = () => d.remove();
  document.body.append(d);
  draw();
  d.showModal();
}

const A = {
  palette: openPalette,
  goto: (b) => { applyRoute("#/" + (b.dataset.path || "home")); render(); scrollTo(0, 0); },
  nav: (b) => { UI.view = b.dataset.v; UI.rapId = null; HOOKS.forEach((f) => f(UI.view)); render(); scrollTo(0, 0); },
  go: (b) => { UI.actId = null; UI.view = b.dataset.v; if (b.dataset.tab) UI.tabs[b.dataset.v] = b.dataset.tab; render(); scrollTo(0, 0); },
  rapopen: (b) => { UI.rapId = +b.dataset.id; render(); scrollTo(0, 0); },
  arcreset: () => { UI.rapArc = null; render(); },
  rapback: () => { UI.rapId = null; render(); },
  raptype: (b) => switchRapType(b.dataset.v),
  auditf: (b) => { UI.auditF = b.dataset.v; render(); },
  tab: (b) => { UI.rapId = null; UI.actId = null; UI.tabs[b.dataset.k] = b.dataset.v; render(); },
  logout: () => logout(false),
  file: async (b) => {
    showFile(b.dataset.id);
  },
  mystats: async (b) => {
    b.disabled = true;
    try { showStats(await call("/api/me/stats")); } catch (e) { toast(e.message, 1); }
    b.disabled = false;
  },
  statclose: () => { const m = document.getElementById("stat-modal"); if (m) m.remove(); },
  stattab: (b) => showStats(null, b.dataset.t),
  newsform: () => { UI.newsForm = !UI.newsForm; UI.newsImg = null; render(); },
  newsmore: (b) => { UI.newsOpen = { ...(UI.newsOpen || {}), [b.dataset.id]: true }; render(); },
  newsall: (b) => { const d = b.parentElement; d.open = UI.newsAll = !d.open; loadNewsImgs(); },  // стан пам'ятаємо для перемальовування
  newsimgclear: () => { UI.newsImg = null; const i = $("#nw-img"); if (i) i.value = ""; $("#nw-prev").hidden = true; $("#nw-img-x").hidden = true; $("#nw-img-name").textContent = "не обрано"; },
  newsdel: async (b) => {
    if (!await ask("Видалити новину? Її буде прибрано й з Discord.", "Видалити")) return;
    b.disabled = true;
    try { await call(`/api/news/${b.dataset.id}/delete`, { json: {} }); toast("Новину видалено"); render(); } catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  // універсальна кнопка PDF: data-sel — селектор бланка на сторінці, data-name — назва файлу
  verify: (b) => verifyCard(b),
  csgo: () => document.getElementById("cs-card")?.scrollIntoView({ behavior: "smooth", block: "center" }),
  cswd: async (b) => {
    if (!await ask("Відкликати заявку на позивний?", "Відкликати")) return;
    b.disabled = true;
    try { await call(`/api/callsign/${b.dataset.id}/withdraw`, { json: {} }); toast("Заявку відкликано"); await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  csdec: async (b) => {
    let note = "";
    if (b.dataset.d === "rej") { note = await ask("Чому відмовляєте у позивному? Співробітник побачить причину.", "Відмовити", { reason: true }); if (note === null) return; }
    b.disabled = true;
    try { await call(`/api/callsign/${b.dataset.id}/decide`, { json: { decision: b.dataset.d, note } }); toast(b.dataset.d === "ok" ? "Позивний затверджено — нікнейм змінено" : "Відмовлено"); await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  pdfel: (b) => window.SOVA.pdfBtn(b, b.dataset.sel, b.dataset.name),
  actopen: (b) => { UI.actId = +b.dataset.id; UI.view = "act"; render(); scrollTo(0, 0); },
  actback: () => { UI.actId = null; render(); },
  actpdf: (b) => {
    const a = window.SOVA.cache.acts && window.SOVA.cache.acts[b.dataset.id];
    if (a) window.SOVA.pdfA4(b, actA4(a), `${docNo("ЗВТ", a.id)}_${actName(a) || ""}`);
  },
  rappdf: (b) => { const r = window.SOVA.cache.rap; if (r) window.SOVA.pdfA4(b, rapA4(r), `${docNo("РАП", r.id)}_${META.rapTypes[r.type] || ""}`); },
  actd: async (b) => {
    const sel = document.getElementById(`act-score-${b.dataset.id}`);
    if (b.dataset.d === "ok" && sel && !sel.value) { sel.focus(); return toast(`Оберіть оцінку за звіт «Інше»: від 1 до ${OTHER_MAX} балів`, 1); }
    const note = await askReject(b.dataset.d, "звіт");
    if (note === null) return;
    b.disabled = true;
    try { await call(`/api/acts/${b.dataset.id}/decision`, { json: { decision: b.dataset.d, score: sel ? +sel.value || null : null, note } }); toast(b.dataset.d === "ok" ? `Звіт підтверджено${sel ? ` · ${sel.value} б.` : ""}` : "Звіт відхилено"); laterImage(actImage, +b.dataset.id); await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  candclaim: async (b) => {
    b.disabled = true;
    try {
      const r = await call(`/api/hr/cand/${b.dataset.id}/claim`, { json: { release: !!b.dataset.rel } });
      toast(b.dataset.rel ? "Анкету звільнено — вона знову доступна всім" : `Анкету взято в роботу до ${new Date(r.until).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}`);
      render();
    } catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  cand: async (b) => {
    let note = "";
    if (b.dataset.d === "rej") { note = prompt("Причина відмови (кандидат її побачить):", ""); if (note === null) return; }
    else if (!confirm(b.textContent.trim() + "?")) return;
    b.disabled = true;
    try { const r = await call(`/api/hr/cand/${b.dataset.id}`, { json: { decision: b.dataset.d, note } }); toast(r.text); await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  accd: async (b) => {
    if (b.dataset.d === "rej" && !confirm("Відмовити в допуску?")) return;
    b.disabled = true;
    try { const r = await call(`/api/hr/access/${b.dataset.id}`, { json: { decision: b.dataset.d } }); toast(r.text); await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  del: async (b) => {
    if (!await ask(b.dataset.q || "Видалити?", "Видалити")) return;
    b.disabled = true;
    try { await call(b.dataset.url, { json: {} }); toast("Видалено"); UI.rapId = UI.actId = null; await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  wd: async (b) => {
    if (!await ask(b.dataset.k === "acts" ? "Відкликати звіт з перевірки?" : "Відкликати рапорт з розгляду?", "Відкликати")) return;
    b.disabled = true;
    try { await call(`/api/${b.dataset.k}/${b.dataset.id}/withdraw`, { json: {} }); toast("Документ відкликано"); laterImage(b.dataset.k === "acts" ? actImage : rapImage, +b.dataset.id); await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  rapd: async (b) => {
    const note = await askReject(b.dataset.d, "рапорт");
    if (note === null) return;
    b.disabled = true;
    try { await call(`/api/raps/${b.dataset.id}/decision`, { json: { decision: b.dataset.d, note } }); toast(b.dataset.d === "ok" ? "Рапорт погоджено. Бот оновив ролі й журнал аудиту" : "Рапорт відхилено"); laterImage(rapImage, +b.dataset.id); await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
};

const F = {
  newspub: async (f) => {
    const btn = f.querySelector("button[type=submit]"), title = f.title.value.trim();
    if (title.length < 3) return toast("Додайте заголовок новини", 1);
    btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Публікую…';
    try {
      let img = null;
      if (UI.newsImg) {
        const fd = new FormData();
        fd.append("file", UI.newsImg, UI.newsImg.name || "news.png");
        img = (await call("/api/files", { method: "POST", body: fd })).id;
      }
      const r = await call("/api/news", { json: { title, body: f.body.value, img } });
      UI.newsForm = false; UI.newsImg = null;
      toast(r.warn || "Новину опубліковано на сайті й у Discord", !!r.warn);
      render();
    } catch (e) { toast(e.message, 1); btn.disabled = false; btn.textContent = "📢 Опублікувати"; }
  },
  cs: async (f) => {
    const b = f.querySelector("[type=submit]"), v = $("#cs-in").value.trim();
    if (!v) return toast("Вкажіть позивний", 1);
    b.disabled = true;
    try { await call("/api/callsign", { json: { callsign: v } }); toast("Позивний подано начальнику відділу"); await refreshMe(); render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  login: doLogin,
  act: async () => {
    const btn = $("#a-btn");
    btn.disabled = true;
    btn.innerHTML = '<span class="spin"></span> Надсилаю…';
    try {
      const files = await uploadFiles($("#a-files"));
      const r = await call("/api/acts", { json: {
        type: $("#a-type").value, t: KYIV.parse($("#a-t").value) || Date.now(), qty: +$("#a-qty").value || 1, custom: $("#a-custom") ? $("#a-custom").value.trim() : "",
        arts: $("#a-arts").value.split(/[,;\s]+/).filter(Boolean), subj: $("#a-subj").value, evidence: $("#a-ev").value.trim(), files, note: $("#a-note").value,
        tag: $("#a-tag") ? $("#a-tag").value : "",
      } });
      toast("Звіт надіслано. Картка з'явилась у каналі відділу");
      laterImage(actImage, r.id);
      UI.tabs.act = "mine";
      render();
    } catch (e) { toast(e.message, 1); btn.disabled = false; btn.textContent = "Надіслати на перевірку"; }
  },
  rap: async () => {
    const btn = $("#r-btn");
    btn.disabled = true;
    const v = (id) => ($(id) ? $(id).value.trim() : "");
    try {
      const files = $("#r-files") && $("#r-files").files.length ? await uploadFiles($("#r-files")) : [];
      const r = await call("/api/raps", { json: { type: UI.rapType, reason: v("#r-reason"), days: +v("#r-days") || undefined, from: v("#r-from"), to: v("#r-to"),
        amount: v("#r-amount") || undefined, spent: v("#r-spent") || undefined, evidence: v("#r-ev"), files, tag: v("#r-tag") } });
      toast("Рапорт подано");
      laterImage(rapImage, r.id);
      UI.tabs.rap = "mine";
      await refreshMe();
      render();
    } catch (e) { toast(e.message, 1); btn.disabled = false; }
  },
};

// живий приклад позивного під полем
document.addEventListener("input", (e) => {
  if (e.target.id !== "cs-in") return;
  const p = document.getElementById("cs-prev");
  if (p) p.textContent = e.target.value.replace(/\s+/g, "").toUpperCase().slice(0, 16) || "ПОЗИВНИЙ";
});
addEventListener("keydown", (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.code !== "KeyK" || !$(".shell")) return;
  e.preventDefault(); openPalette();
});
document.addEventListener("click", (e) => { const b = e.target.closest("[data-a]"); if (!b || b.disabled) return; if (b.matches("a[href]") && (e.ctrlKey || e.metaKey || e.shiftKey)) return; const ln = e.target.closest("a[href], select, input, textarea"); if (ln && ln !== b && b.contains(ln)) return; const f = A[b.dataset.a]; if (f) { e.preventDefault(); if (leaveOk(b)) f(b); } });
document.addEventListener("submit", (e) => { const f = e.target.closest("[data-f]"); if (!f) return; e.preventDefault(); const h = F[f.dataset.f]; if (h) h(f, e); });
document.addEventListener("input", (e) => {
  if (e.target.closest("form[data-f=rap]") && $("#rap-prev")) $("#rap-prev").innerHTML = rapPreview();
  if (e.target.id === "aud-q") {
    UI.auditQ = e.target.value;
    const q = e.target.value.trim().toLowerCase();
    document.querySelectorAll(".aud-it").forEach((el) => { el.hidden = !!q && !el.dataset.q.includes(q); });
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "nw-img") {  // картинка до новини: попередній перегляд
    const f = e.target.files[0];
    if (f && !/^image\/(png|jpe?g|gif|webp)$/.test(f.type)) { e.target.value = ""; return toast("Лише картинка: PNG, JPG, GIF або WEBP", 1); }
    if (f && f.size > 8 * 1024 * 1024) { e.target.value = ""; return toast("Картинка більша за 8 МБ", 1); }
    UI.newsImg = f || null;
    const p = $("#nw-prev");
    if (p.src) URL.revokeObjectURL(p.src);
    p.hidden = !f; if (f) p.src = URL.createObjectURL(f);
    $("#nw-img-x").hidden = !f; $("#nw-img-name").textContent = f ? f.name : "не обрано";
  }
  // фільтри архіву рапортів; дату — лише повну (Chrome шле change на кожну цифру року)
  if (e.target.dataset.arc && UI.rapArc && !(e.target.type === "date" && e.target.value && +e.target.value.slice(0, 4) < 2000)) { UI.rapArc[e.target.dataset.arc] = e.target.value; render(); }
  if (e.target.id === "a-type" && $("#a-custom-f")) $("#a-custom-f").hidden = e.target.value !== "other";
  if (e.target.id === "a-type" && $("#a-qty-f")) { $("#a-qty-f").hidden = e.target.value !== "patrol"; if (e.target.value !== "patrol") $("#a-qty").value = 1; }
  if (e.target.closest("form[data-f=rap]") && $("#rap-prev")) $("#rap-prev").innerHTML = rapPreview(); if (e.target.dataset.change === "raptype") switchRapType(e.target.value); });
// інший тип рапорту — інша форма, але вже написаний текст обґрунтування не губиться
async function switchRapType(t) {
  const keep = $("#r-reason") ? $("#r-reason").value : "";
  UI.rapType = t;
  await render();
  if (keep && $("#r-reason") && !$("#r-reason").value) { $("#r-reason").value = keep; DIRTY = true; }
}

// модуль сам змінив частину екрана (без render) — записати нову адресу
const syncPath = () => { syncUrl(); LAST_PATH = routePath(); };
// Спільні хелпери для модулів (cases.js)
window.SOVA = { esc, fmtDT, call, toast, ask, $, seal, isTop, uploadFiles, render, refreshMe, views: VIEWS, actions: A, forms: F, onNav: HOOKS, cache: {},
  ME: () => ME, META: () => META, routes: ROUTES, syncPath, safeUrl, showFile, cached, setDirty: (v) => { DIRTY = !!v; }, snapshots: SNAP, reloadMeta: async () => { META = await call("/api/meta"); } };

window.SOVA.docImageFns = Object.assign(window.SOVA.docImageFns || {}, { act: actImage, rap: rapImage });
// старт — коли підключено всі модулі (memo.js, kb.js…): швидка відповідь API не повинна випередити їх завантаження
const start = () => (TOKEN ? boot() : render());
document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", start) : start();
})();
