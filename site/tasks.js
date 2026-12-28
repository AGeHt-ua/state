/* «Завдання тижня» для всієї СБУ (з 18.12.2026): Куратор, Заступник Голови й Голова ставлять завдання на тиждень (Пн–Нд)
   у трьох категоріях — Легкі / Середні / Важкі. Ціль спільна: рахуються підтверджені звіти всіх співробітників.
   З наявних пунктів звітів — звіт подається тут або звичайним службовим звітом; власне завдання — свій пункт звітів
   з балами за одиницю (підтверджує керівництво). У Discord — жива дошка тижня. Архів колишніх завдань по відділах — tasks_old.js. */
(() => {
const S = window.SOVA;
const { esc, call, toast, fmtDT } = S;
const DAY = 86400000, WEEK = 7 * DAY;
const st = { w: null, id: null, edit: null, o: null, doc: null, arch: false };
const CAT = { easy: { n: "Легкі", ic: "🟢", c: "var(--ok)" }, mid: { n: "Середні", ic: "🟡", c: "var(--gold)" }, hard: { n: "Важкі", ic: "🔴", c: "var(--bad)" } };
const CHIP = { open: "info", done: "ok", fail: "bad", cancel: "mute" };
const dd = (ms) => new Date(ms).toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit" });
const icon = (x) => ({ done: "✅", fail: "❌", cancel: "▫️" })[x.state] || (x.n ? "🟡" : "⬜");
const unit = (x) => x.mode === "act" ? esc(x.actName) : "одиниць";
const pbar = (x, big) => `<div class="tk-bar${big ? " big" : ""}${x.state === "done" ? " ok" : x.state === "fail" ? " bad" : ""}"><i style="width:${x.pct}%"></i></div>`;
const run = async (b, fn) => { if (b) b.disabled = true; try { await fn(); } catch (e) { toast(e.message, 1); } if (b) b.disabled = false; };

async function load() {
  st.o = await call("/api/wtasks" + (st.w ? "?w=" + st.w : ""));
  st.w = st.o.week;
  return st.o;
}

const protBtn = (x) => x.state !== "cancel" && x.open && /^(arrest|warrant)$/.test(x.key) ? '<button class="btn sm gold" data-a="goto" data-path="act/prot/new">Скласти протокол</button>' : "";
function tile(x) {
  return `<li class="wt-it st-${x.state}" data-a="wtopen" data-id="${x.id}">
    <div class="wt-top"><span class="tk-ic">${icon(x)}</span><b class="tk-t">${esc(x.title)}</b>${x.repeat ? '<span class="chip mute" title="Повторюється щотижня">↻</span>' : ""}<span class="sp"></span>
      <span class="chip ${CHIP[x.state] || "mute"}">${esc(x.stateName)}</span></div>
    <div class="tk-g">Ціль: <b>${x.target}</b> × ${unit(x)} · <b>${x.pts}</b> б. за одиницю</div>
    ${x.state === "cancel" ? "" : `${pbar(x)}<div class="wt-nums"><b class="num">${x.n}/${x.target}</b><span class="muted small">${x.pct}%${x.wait ? ` · +${x.wait} на перевірці` : ""}${x.people ? ` · учасників: ${x.people}` : ""}</span>
      <span class="sp"></span>${x.mine ? `<span class="chip gold" title="Ваш внесок">ви: ${x.mine} · +${x.mine * x.pts} б.</span>` : ""}
      ${x.canReport ? `<button class="btn sm gold" data-a="wtopen" data-id="${x.id}" data-rep="1">📨 Подати звіт</button>` : protBtn(x)}</div>`}
  </li>`;
}

async function listView() {
  if (st.arch && S.tasksOld) return `<div class="kd-bar"><button class="btn" data-a="wtarch" data-v="0">← Завдання тижня</button><span class="chip mute">Архів · завдання по відділах (до 18.12.2026)</span></div>${await S.tasksOld.view()}`;
  const o = await load(), R = o.rights, s = o.stats;
  const past = o.week < o.current, future = o.week > o.current;
  const left = Math.max(0, Math.ceil((o.current + WEEK - Date.now()) / DAY));
  const cats = Object.keys(CAT).filter((k) => o.items.some((x) => x.cat === k) || R.manage);
  return `<div class="tk-head">
      <div><div class="eyebrow">Завдання для всієї СБУ · ${past ? "архів" : future ? "заплановано" : "поточний тиждень"}</div>
        <div class="tk-week"><button class="btn sm" data-a="wtw" data-v="-1" title="Попередній тиждень">←</button><b>${esc(o.label)}</b>
          <button class="btn sm" data-a="wtw" data-v="1" title="Наступний тиждень" ${!R.manage && !past ? "disabled" : ""}>→</button>
          ${o.isCurrent ? "" : '<button class="btn sm" data-a="wtw" data-v="0">Поточний тиждень</button>'}</div></div>
      <span class="sp"></span>
      ${o.archive ? '<button class="btn" data-a="wtarch" data-v="1" title="Колишні завдання по відділах">🗂 Архів</button>' : ""}
      ${R.manage ? '<button class="btn gold" data-a="wtnew">+ Нове завдання</button>' : ""}
    </div>
    <div class="dp-kpi tk-kpi">
      <div class="k gold"><span>Виконано</span><b>${s.pct}%</b><small>${s.done} з ${s.total} завдань</small></div>
      <div class="k"><span>Завдань тижня</span><b>${s.total}</b><small>${cats.map((k) => `${CAT[k].ic} ${o.items.filter((x) => x.cat === k && x.status !== "cancel").length}`).join(" · ") || "—"}</small></div>
      <div class="k ${s.mine ? "ok" : ""}"><span>Мій внесок</span><b>${s.mine}</b><small>балів за завдання</small></div>
      <div class="k"><span>${past ? "Тиждень" : "До кінця тижня"}</span><b>${past ? "закрито" : future ? "—" : left + " дн."}</b><small>Пн–Нд, за Києвом</small></div>
    </div>
    ${o.items.length ? `<div class="wt-board">${cats.map((k) => {
      const xs = o.items.filter((x) => x.cat === k), live = xs.filter((x) => x.status !== "cancel"), d = live.filter((x) => x.state === "done").length;
      return `<section class="card wt-cat" style="--cc:${CAT[k].c}"><header><b>${CAT[k].ic} ${CAT[k].n}</b><span class="sp"></span><span class="tk-pct">${d}/${live.length}</span></header>
        ${xs.length ? `<ul class="wt-list">${xs.map(tile).join("")}</ul>` : `<div class="empty small">Немає завдань${R.manage ? `<br><button class="btn sm" data-a="wtnew" data-cat="${k}">+ Додати</button>` : ""}</div>`}</section>`;
    }).join("")}</div>`
      : `<div class="empty">${R.manage ? "На цей тиждень завдань ще немає. Натисніть «+ Нове завдання»." : "На цей тиждень завдань ще немає."}</div>`}
    <p class="muted small tk-foot">Ціль спільна для всієї СБУ: рахуються підтверджені звіти всіх співробітників за тиждень. Звіт за завданням з наявного пункту
      можна подати тут або звичайним службовим звітом — зарахується однаково. Бали за одиницю йдуть у тижневі бали. Прогрес — на живій дошці в Discord.</p>`;
}

function repForm(x) {
  const I = x.actInfo || {};
  return `<form class="card form-grid" data-f="wtrep" id="wt-rep"><header class="wide"><h3>📨 Подати звіт за завданням</h3>
      <div class="muted small">${x.mode === "act" ? `Звичайний службовий звіт «${esc(x.actName)}» — перевіряє керівник, як завжди.` : "Звіт за власним завданням — підтверджує Голова, Заступник Голови або Куратор."}
        Після підтвердження: +${x.pts} б. і +1 до цілі.</div></header>
    <label class="f"><span>Дата і час</span><input class="i" id="wr-t" type="datetime-local" value="${KYIV.input(Date.now())}"></label>
    ${I.patrol ? '<label class="f"><span>Блоків патрулювання по 30 хв</span><input class="i" id="wr-qty" type="number" min="1" max="12" value="1"></label>' : ""}
    ${I.art ? '<label class="f"><span>Статті КК (через кому)</span><input class="i mono" id="wr-arts" placeholder="напр. 263, 342"></label>' : ""}
    <label class="f"><span>Фігурант (якщо є)</span><input class="i" id="wr-subj" placeholder="ім'я або «невстановлена особа»"></label>
    <label class="f wide"><span>Доказ: посилання на відкат</span><input class="i" id="wr-ev" placeholder="https://..."></label>
    <label class="f wide"><span>Скріни (до 5 файлів)</span><input class="i" id="wr-files" type="file" accept="image/*,video/mp4,application/pdf" multiple></label>
    <label class="f wide"><span>Що зроблено</span><textarea class="i" id="wr-note" maxlength="1500"></textarea></label>
    <div class="wide"><button class="btn gold">Надіслати на перевірку</button></div></form>`;
}

async function docView(id) {
  const x = await call(`/api/wtasks/${id}`);
  st.doc = x;
  const R = (st.o && st.o.rights) || {}, c = CAT[x.cat] || CAT.mid;
  const btn = R.manage ? [
    ["open", "done"].includes(x.status) && x.open && '<button class="btn" data-a="wtedit">Редагувати</button>',
    `<button class="btn" data-a="wtx" data-x="repeat">${x.repeat ? "↻ Не повторювати" : "↻ Повторювати щотижня"}</button>`,
    x.status === "open" && '<button class="btn bad" data-a="wtx" data-x="cancel">Скасувати</button>',
    !x.acts.length && '<button class="btn bad" data-a="wtx" data-x="delete" title="Видалити">🗑</button>',
  ].filter(Boolean).join("") : "";
  const SL = { ok: ["ok", "Підтверджено"], wait: ["wait", "На перевірці"] };
  return `<div class="kd-bar"><button class="btn" data-a="wtback">← До завдань</button><span class="chip ${CHIP[x.state] || "mute"}">${esc(x.stateName)}</span><span class="sp"></span>${btn}</div>
    <div class="fin-page"><div class="tk-doc">
      <section class="card tk-hero" style="--dc:${c.c}">
        <div class="eyebrow">${c.ic} ${c.n} · тиждень ${dd(x.week)}–${dd(x.week + 6 * DAY)}</div>
        <h2>${icon(x)} ${esc(x.title)}</h2>
        <div class="tk-tags"><span class="chip ${x.mode === "act" ? "info" : "gold"}">${x.mode === "act" ? "З пунктів звітів" : "Власне завдання"}</span>${x.repeat ? '<span class="chip mute">↻ щотижня</span>' : ""}</div>
        ${x.descr ? `<p class="tk-descr">${esc(x.descr).replace(/\n/g, "<br>")}</p>` : ""}
        <div class="tk-goal">Ціль: <b>${x.target}</b> × ${unit(x)} · <b>${x.pts}</b> б. за одиницю</div>
        ${pbar(x, true)}<div class="tk-big"><b class="num">${x.n}/${x.target}</b> <span class="muted">· ${x.pct}%${x.wait ? ` · +${x.wait} на перевірці` : ""}</span>${x.mine ? ` <span class="chip gold">ваш внесок: ${x.mine} · +${x.mine * x.pts} б.</span>` : ""}</div>
        <div class="muted small">Поставив: ${esc(x.by || "—")} · ${fmtDT(x.created)}${x.doneAt ? ` · ціль досягнуто ${fmtDT(x.doneAt)}` : ""}</div>
      </section>
      ${x.canReport ? repForm(x) : protBtn(x)}
      <section class="card"><header><h3>Звіти за завданням</h3><span class="sp cnt-b">${x.acts.length}</span></header>
        ${x.acts.length ? `<div class="tbl-wrap"><table class="t"><thead><tr><th>Звіт</th><th>Виконавець</th><th>Коли</th><th>Стан</th><th>Докази</th></tr></thead><tbody>
          ${x.acts.map((a) => `<tr><td class="mono"><a href="#/act/${a.id}">${esc(a.no)}</a>${a.units > 1 ? ` <span class="muted small">×${a.units}</span>` : ""}</td>
            <td>${esc(a.byName)}</td><td class="muted">${fmtDT(a.t)}</td><td><span class="chip ${(SL[a.status] || [])[0] || "mute"}">${(SL[a.status] || [])[1] || esc(a.status)}</span></td>
            <td>${S.safeUrl(a.evidence) ? `<a href="${esc(S.safeUrl(a.evidence))}" target="_blank" rel="noopener">🔗 відкат</a> ` : ""}${(a.files || []).map((f, i) => `<button class="btn sm" data-a="wtfile" data-id="${esc(f)}">📎 ${i + 1}</button>`).join(" ")}</td></tr>`).join("")}
        </tbody></table></div>` : '<div class="empty">Звітів за цим завданням цього тижня ще немає.</div>'}</section>
    </div>
    <aside class="card"><header><h3>🏅 Внесок</h3></header>${x.who.length ? `<ol class="wt-who">${x.who.map((w) => `<li><span>${esc(w.name)}</span><b>${w.units}</b><span class="muted small">+${w.units * x.pts} б.</span></li>`).join("")}</ol>`
      : '<div class="empty small">Ще ніхто не виконав. Будьте першим!</div>'}</aside></div>`;
}

function editView() {
  const e = st.edit, o = st.o || {}, cat = o.catalog || [];
  const opt = (k) => cat.find((c) => c.key === k);
  return `<div class="kd-bar"><button class="btn" data-a="wtback">← До завдань</button><span class="sp"></span>
      <button class="btn gold" data-a="wtsave">${e.id ? "💾 Зберегти" : "📨 Поставити завдання"}</button></div>
    <div class="grid2 rap-wrap prot-wrap"><form class="card form-grid" onsubmit="return false"><header class="wide"><h3>${e.id ? "Редагування завдання" : "Нове завдання тижня"}</h3></header>
      <div class="f wide"><span>Категорія</span><div class="wt-cats">${Object.entries(CAT).map(([k, c]) => `<label class="wt-catopt" style="--cc:${c.c}"><input type="radio" name="wt-cat" value="${k}" ${e.cat === k ? "checked" : ""}><span>${c.ic} ${c.n}</span></label>`).join("")}</div></div>
      ${e.id ? `<div class="f wide"><span>Як рахується</span><b>${e.mode === "act" ? `З пункту звітів: ${esc((opt(e.act) || {}).n || e.act)}` : "Власне завдання"}</b></div>` : `<div class="f wide"><span>Як рахується</span>
        <label class="chk"><input type="radio" name="wt-mode" value="act" ${e.mode === "act" ? "checked" : ""}> <span><b>З наявних пунктів звітів</b> — бали як у звіті; звіт можна подати тут або звичайним службовим звітом</span></label>
        <label class="chk"><input type="radio" name="wt-mode" value="custom" ${e.mode === "custom" ? "checked" : ""}> <span><b>Власне завдання</b> — свої назва й бали за одиницю; звіти підтверджує керівництво</span></label></div>`}
      ${e.id ? "" : `<label class="f wide wt-m-act" ${e.mode === "act" ? "" : "hidden"}><span>Пункт звітів</span><select class="i" id="wt-act">${cat.map((c) => `<option value="${c.key}" ${e.act === c.key ? "selected" : ""}>${esc(c.n)} · ${c.p} б.</option>`).join("")}</select></label>`}
      <label class="f wide"><span>Назва<i class="wt-m-act" ${e.mode === "act" ? "" : "hidden"}> (необов'язково — інакше «пункт × ціль»)</i></span><input class="i" id="wt-title" value="${esc(e.title || "")}" maxlength="120" placeholder="Напр. Зробити 50 процесуальних затримань"></label>
      <label class="f"><span>Ціль: скільки одиниць за тиждень (для всієї СБУ)</span><input class="i mono" id="wt-target" type="number" min="1" max="1000" value="${esc(e.target || 10)}"></label>
      <label class="f wt-m-custom" ${e.mode === "custom" ? "" : "hidden"}><span>Бали за одиницю</span><input class="i mono" id="wt-pts" type="number" min="1" max="100" value="${esc(e.pts || 2)}"></label>
      <label class="f wide"><span>Опис і вимоги до доказів (необов'язково)</span><textarea class="i" id="wt-descr" maxlength="1500">${esc(e.descr || "")}</textarea></label>
      ${e.id ? "" : `<label class="f"><span>Тиждень</span><select class="i" id="wt-week"><option value="cur">Поточний (${dd(o.current)}–${dd(o.current + 6 * DAY)})</option>
        <option value="next" ${e.week === "next" ? "selected" : ""}>Наступний (${dd(o.current + WEEK)}–${dd(o.current + WEEK + 6 * DAY)})</option></select></label>`}
      <div class="f wide"><label class="chk"><input type="checkbox" id="wt-repeat" ${e.repeat ? "checked" : ""}> ↻ Повторювати щотижня (щопонеділка створюється знову)</label></div>
    </form>
    <div class="prot-side"><div class="prot-hints"><div class="eyebrow">Як це працює</div>
      <p class="note"><b>Ціль спільна.</b> Рахуються підтверджені звіти всіх співробітників СБУ за тиждень (Пн–Нд, Київ). Досягли цілі — завдання «Виконано», а звіти далі приймаються до кінця тижня.</p>
      <p class="note"><b>З наявних пунктів.</b> Наприклад «Процесуальне затримання» × 50: кожен підтверджений звіт цього типу — +1 до цілі й бали, як у звичайному звіті.</p>
      <p class="note"><b>Власне.</b> Наприклад «Охорона заходу», 3 б. за одиницю: з'являється пункт у формі звіту, а підтверджує Куратор, Заступник Голови або Голова.</p>
      <p class="note">Нове завдання на поточний тиждень одразу йде в Discord з пінгом ролі, а жива дошка тижня оновлюється після кожного звіту.</p></div></div></div>`;
}

S.views.tasks = async () => { if (st.edit && !st.o) { await load(); if (!st.edit.id) st.edit = { ...fresh(st.edit.cat), week: st.edit.week }; } return st.arch ? listView() : st.edit ? editView() : st.id ? docView(st.id) : listView(); };

document.addEventListener("change", (ev) => {
  if (ev.target.name === "wt-mode") {
    document.querySelectorAll(".wt-m-act").forEach((el) => { el.hidden = ev.target.value !== "act"; });
    document.querySelectorAll(".wt-m-custom").forEach((el) => { el.hidden = ev.target.value !== "custom"; });
    st.edit.mode = ev.target.value;
  }
});
const val = (id) => (document.getElementById(id) || {}).value;
S.forms.wtrep = (f) => run(f.querySelector("button"), async () => {
  const x = st.doc;
  const fi = document.getElementById("wr-files");
  const files = fi && fi.files.length ? await S.uploadFiles(fi) : [];
  const r = await call("/api/acts", { json: { type: x.key, t: KYIV.parse(val("wr-t")) || Date.now(), qty: +val("wr-qty") || 1,
    arts: (val("wr-arts") || "").split(/[,;\s]+/).filter(Boolean), subj: val("wr-subj") || "", evidence: (val("wr-ev") || "").trim(), files, note: val("wr-note") || "" } });
  toast("Звіт надіслано на перевірку");
  try { await (S.docImageFns || {}).act?.(r.id); } catch (e) { console.warn(e); }
  S.render();
});
const fresh = (cat) => ({ cat: cat || "mid", mode: "act", act: ((st.o || {}).catalog || [])[0]?.key, target: 10, pts: 2, title: "", descr: "", repeat: false, week: "cur" });
Object.assign(S.actions, {
  wtw: (b) => { const v = +b.dataset.v; st.w = v === 0 ? null : (st.w || st.o.current) + v * WEEK + 3 * 3600000; st.id = null; S.render(); },
  wtarch: (b) => { st.arch = b.dataset.v === "1"; st.id = null; st.edit = null; if (S.tasksOld) S.tasksOld.reset(); S.render(); scrollTo(0, 0); },
  wtopen: (b, ev) => { st.id = +b.dataset.id; st.edit = null; S.render(); if (b.dataset.rep) setTimeout(() => document.getElementById("wt-rep")?.scrollIntoView({ behavior: "smooth" }), 300); else scrollTo(0, 0); },
  wtback: () => { if (st.edit) { st.id = st.edit.id || null; st.edit = null; } else st.id = null; S.render(); },
  wtnew: (b) => { st.edit = { ...fresh(b && b.dataset.cat), week: st.o && st.w > st.o.current ? "next" : "cur" }; S.render(); scrollTo(0, 0); },
  wtedit: () => { const x = st.doc; st.edit = { id: x.id, cat: x.cat, mode: x.mode, act: x.key, target: x.target, pts: x.pts, title: x.title, descr: x.descr, repeat: x.repeat }; S.render(); scrollTo(0, 0); },
  wtfile: (b) => S.showFile(b.dataset.id),
  wtsave: (b) => run(b, async () => {
    const e = st.edit;
    const body = { cat: (document.querySelector("[name=wt-cat]:checked") || {}).value, title: val("wt-title").trim(), target: +val("wt-target"),
      descr: val("wt-descr"), repeat: !!document.getElementById("wt-repeat").checked };
    if (!body.cat) throw new Error("Оберіть категорію: Легкі, Середні чи Важкі.");
    const mode = e.id ? e.mode : (document.querySelector("[name=wt-mode]:checked") || {}).value;
    if (mode === "custom") body.pts = +val("wt-pts");
    if (!e.id) { body.mode = mode; body.week = val("wt-week"); if (mode === "act") body.act = val("wt-act"); }
    if (!body.title && mode === "act") {
      const c = ((st.o || {}).catalog || []).find((k) => k.key === (body.act || e.act));
      body.title = `${c ? c.n : "Звіти"} × ${body.target}`;
    }
    if (e.id) {
      await call(`/api/wtasks/${e.id}/edit`, { json: body });
      st.id = e.id; toast("Завдання змінено");
    } else {
      const r = await call("/api/wtasks", { json: body });
      st.w = r.week; st.id = null;
      toast(r.week > (st.o || {}).current ? "Завдання заплановано на наступний тиждень" : "Завдання поставлено й надіслано в Discord");
    }
    st.edit = null;
    S.render();
  }),
  wtx: (b) => run(b, async () => {
    const x = b.dataset.x, t = st.doc;
    if (x === "cancel" && !confirm("Скасувати завдання? Нові звіти за ним не прийматимуться (бали за підтверджені лишаються).")) return;
    if (x === "delete" && !confirm("Видалити завдання остаточно?")) return;
    await call(`/api/wtasks/${t.id}/${x}`, { json: {} });
    toast({ cancel: "Завдання скасовано", delete: "Завдання видалено", repeat: "Збережено" }[x] || "Готово");
    if (x === "delete") st.id = null;
    S.render();
  }),
});
// адреса: #/tasks · #/tasks/w/<понеділок> · #/tasks/12 · #/tasks/new · #/tasks/12/edit · #/tasks/archive
const isId = (v) => /^\d+$/.test(v || "");
S.routes.tasks = {
  get: () => st.arch ? ["archive"] : st.edit ? [st.edit.id || "new", st.edit.id ? "edit" : null].filter(Boolean) : st.id ? [st.id] : st.w && st.o && st.w !== st.o.current ? ["w", st.w] : [],
  set: (p) => {
    st.edit = null; st.id = null; st.arch = false;
    if (p[0] === "w" && isId(p[1])) st.w = +p[1];
    else if (p[0] === "archive") st.arch = true;
    else if (isId(p[0])) st.id = +p[0];
    else if (p[0] === "new") st.edit = fresh();
    else st.w = null;
  },
};
S.onNav.push((v) => { if (v !== "tasks") { st.id = null; st.edit = null; st.arch = false; } });
})();
