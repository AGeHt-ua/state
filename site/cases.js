/* Кейс-файли: реєстр (теки), редактор чернетки, документ справи з візами, PDF після затвердження Генеральним прокурором.
   Підключається після app.js; використовує його глобальні SOVA-хелпери (window.SOVA). */
(() => {
const S = window.SOVA;
const { esc, fmtDT, call, toast, $ } = S;
const GRIF = { dsk: "ДЛЯ СЛУЖБОВОГО КОРИСТУВАННЯ", secret: "ТАЄМНО", top: "ЦІЛКОМ ТАЄМНО" };
const REQ = { search: "Ордер на обшук", arrest: "Ордер на арешт (затримання)", op: "Санкція на проведення спецоперації",
  surv: "Санкція на негласне стеження та прослуховування", suspect: "Повідомлення про підозру", other: "Інше клопотання" };
const ROLES = ["підозрюваний", "фігурант", "свідок", "потерпілий", "джерело"];
const ROUTE = [["draft", "Виконавець"], ["head", "Начальник відділу"], ["mgmt", "Начальник управління"], ["chief", "Голова СБУ"], ["prosecutor", "Генеральний прокурор"]];
const route = (c) => ROUTE.filter(([k]) => k !== "mgmt" || !c.noMgmt);  // АТЦ, ЦСО «А» — без начальника управління
const ORDER = { draft: 0, head: 1, mgmt: 2, chief: 3, prosecutor: 4, approved: 5, done: 6, rejected: -1 };
// сортування реєстру
const SORTS = { upd: ["Останні зміни", (a, b) => b.updated - a.updated], new: ["Нові справи", (a, b) => b.created - a.created],
  old: ["Старі справи", (a, b) => a.created - b.created], stage: ["За етапом", (a, b) => (ORDER[a.status] - ORDER[b.status]) || (b.updated - a.updated)],
  title: ["За назвою", (a, b) => String(a.data.title || "").localeCompare(String(b.data.title || ""), "uk")],
  dept: ["За відділом", (a, b) => String(dept(a.dept).s).localeCompare(String(dept(b.dept).s), "uk") || (b.updated - a.updated)] };
const no = (id) => `КФ-${String(id).padStart(4, "0")}`;
const dept = (k) => S.META().depts[k] || { s: k, n: k, color: "#c9a05a" };
const UIc = { id: null, edit: null, tab: null, sort: "upd", dept: "" };
S.cases_ui_set = (k, v) => { UIc[k] = v; S.render(); };

/* ---------- реєстр ---------- */
function folder(c) {
  const d = dept(c.dept), st = c.status, step = ORDER[st];
  return `<article class="kf ${st === "done" ? "kf-done" : ""}" data-a="kfopen" data-id="${c.id}" style="--dc:${d.color}" tabindex="0">
    <div class="kf-tab"><b>${no(c.id)}</b><span>${esc(d.s)}</span></div>
    <div class="kf-body">
      <div class="kf-grif g-${esc(c.data.grif)}">${GRIF[c.data.grif] || ""}</div>
      <div class="kf-op">Операція</div><h3>«${esc(c.data.title || "без назви")}»</h3>
      <div class="kf-org">${esc(c.data.org || "—")}</div>
      <div class="kf-steps">${route(c).map(([k]) => `<i class="${st === "rejected" ? "bad" : step > ORDER[k] ? "done" : step === ORDER[k] ? "cur" : ""}"></i>`).join("")}<i class="${["approved", "done"].includes(st) ? "done" : ""}"></i></div>
      <div class="kf-meta"><span class="${st === "approved" ? "ok" : st === "rejected" ? "bad" : c.canDecide ? "act" : ""}">${esc(c.stageName)}</span><span>${fmtDT(c.updated)}</span></div>
      <div class="kf-by">Виконавець: ${c.authorUser ? esc(c.authorUser.name) : "№" + c.author}</div>
    </div>
    ${st === "approved" ? '<div class="kf-ok">ЗАТВЕРДЖЕНО</div>' : st === "done" ? '<div class="kf-ok kf-real">РЕАЛІЗОВАНО</div>' : ""}
  </article>`;
}

async function vList() {
  const list = await call("/api/cases");
  const r = S.ME().cases || {};
  const mine = list.filter((c) => c.author === S.ME().me.sid), todo = list.filter((c) => c.canDecide);
  const t = UIc.tab || (todo.length ? "todo" : r.create && r.create.length ? "mine" : "all");
  const tabs = [["todo", "На моєму погодженні", todo.length], ...(r.create && r.create.length ? [["mine", "Мої справи", mine.length]] : []),
    ["all", "Реєстр", list.length], ["ok", "Затверджені", list.filter((c) => c.status === "approved").length],
    ["done", "Реалізовані", list.filter((c) => c.status === "done").length]];
  const depts = [...new Set(list.map((c) => c.dept))];
  const shown = ({ todo, mine, all: list, ok: list.filter((c) => c.status === "approved"), done: list.filter((c) => c.status === "done") }[t] || list)
    .filter((c) => !UIc.dept || c.dept === UIc.dept).sort((SORTS[UIc.sort] || SORTS.upd)[1]);
  return `<div class="kf-head"><div class="tabs">${tabs.map(([v, l, n]) => `<button class="tb ${t === v ? "on" : ""}" data-a="kftab" data-v="${v}">${l}<span class="cnt">${n}</span></button>`).join("")}</div>
      ${r.create && r.create.length ? '<button class="btn gold" data-a="kfnew">+ Завести кейс-файл</button>' : ""}</div>
    <div class="kf-sort"><label>Сортувати <select class="i" data-kfs="sort">${Object.entries(SORTS).map(([k, [n]]) => `<option value="${k}" ${UIc.sort === k ? "selected" : ""}>${n}</option>`).join("")}</select></label>
      ${depts.length > 1 ? `<label>Відділ <select class="i" data-kfs="dept"><option value="">Усі</option>${depts.map((k) => `<option value="${k}" ${UIc.dept === k ? "selected" : ""}>${esc(dept(k).s)}</option>`).join("")}</select></label>` : ""}</div>
    ${shown.length ? `<div class="kf-grid">${shown.map(folder).join("")}</div>` : `<div class="empty">${t === "todo" ? "Немає справ, що очікують вашого рішення." : "Справ немає."}</div>`}`;
}

/* ---------- документ ---------- */
function visas(c) {
  // Візи лише поточного кола погодження: з останнього подання; після відкликання — порожньо
  const all = c.history || [];
  const i = all.map((x) => x.action).lastIndexOf("submit");
  const h = all.length && all[all.length - 1].action === "withdraw" ? [] : i >= 0 ? all.slice(i) : [];
  const last = (stage, acts) => [...h].reverse().find((x) => x.stage === stage && acts.includes(x.action));
  return `<div class="kf-visas">${route(c).map(([k, label]) => {
    const v = k === "draft" ? last("draft", ["submit"]) : last(k, ["ok", "return", "rej"]);
    const skipped = !v && ORDER[c.status] > ORDER[k] && k !== "draft" && c.status !== "rejected";
    const cls = v ? { submit: "ok", ok: "ok", return: "warn", rej: "bad" }[v.action] : c.status === k ? "cur" : "";
    const word = v ? { submit: "ПІДГОТУВАВ", ok: k === "prosecutor" ? "ЗАТВЕРДЖЕНО" : "ПОГОДЖЕНО", return: "ПОВЕРНУТО", rej: "ВІДМОВЛЕНО" }[v.action] : skipped ? "—" : c.status === k ? "НА РОЗГЛЯДІ" : "";
    return `<div class="kf-visa ${cls}"><div class="kf-visa-t">${label}</div>
      ${word ? `<div class="kf-visa-s">${word}</div>` : '<div class="kf-visa-e">очікує</div>'}
      ${v ? `<div class="kf-sign">${esc(v.name)}${S.seal(k === "chief" ? { ...v, rank: 15 } : v, v.action === "ok" && k !== "prosecutor")}</div><div class="kf-visa-d">${fmtDT(v.t)}</div>${v.note ? `<div class="kf-visa-n">«${esc(v.note)}»</div>` : ""}` : ""}</div>`;
  }).join("")}</div>`;
}

function docHtml(c, pdf) {
  const d = c.data, dp = dept(c.dept);
  const sec = (n, t, body) => `<section class="kd-sec"><h4><b>${n}</b>${t}</h4>${body}</section>`;
  const approvedBy = c.status === "approved" ? [...(c.history || [])].reverse().find((x) => x.stage === "prosecutor" && x.action === "ok") : null;
  return `<div class="kd ${pdf ? "pdf" : ""}" style="--dc:${dp.color}">
    <div class="kd-grif g-${esc(d.grif)}">${GRIF[d.grif]}</div>
    <header class="kd-head">
      <img src="sbu-logo.webp" alt="" width="84" height="84">
      <div><div class="kd-agency">Служба безпеки штату NG</div><div class="kd-dept">${esc(dp.n)}</div></div>
      <div class="kd-no"><span>Кейс-файл</span><b>№ ${no(c.id)}</b><span>${fmtDT(c.created)}</span></div>
    </header>
    <div class="kd-title"><span>Оперативна справа · операція</span><h2>«${esc(d.title)}»</h2>${d.org ? `<div>Об'єкт розробки: <b>${esc(d.org)}</b></div>` : ""}</div>
    <dl class="kd-meta"><dt>Виконавець</dt><dd>${c.authorUser ? `${esc(c.authorUser.rankName)} ${esc(c.authorUser.name)}, жетон №${c.author}` : "№" + c.author}</dd>
      <dt>Підрозділ</dt><dd>${esc(dp.n)}</dd><dt>Стан</dt><dd>${esc(c.stageName)}</dd><dt>Оновлено</dt><dd>${fmtDT(c.updated)}</dd></dl>
    ${sec("I", "Фабула справи", `<p class="kd-text">${esc(d.summary || "—")}</p>`)}
    ${sec("II", "Фігуранти", (d.persons || []).length ? `<div class="kd-persons">${d.persons.map((p, i) => `<div class="kd-p r-${esc(p.role)}">
        <div class="kd-p-n">${i + 1}</div><div><b>${esc(p.name)}</b>${p.sid ? ` <span class="mono">· ${esc(p.sid)}</span>` : ""}<div class="kd-p-r">${esc(p.role)}${p.org ? ` · ${esc(p.org)}` : ""}</div>${p.note ? `<div class="kd-p-x">${esc(p.note)}</div>` : ""}</div></div>`).join("")}</div>` : "<p>—</p>")}
    ${sec("III", "Кваліфікація", `<div class="kd-arts">${(d.arts || []).map((a) => `<span>ст. ${esc(a)} КК штату NG</span>`).join("") || "—"}</div>`)}
    ${sec("IV", "Докази", (d.evidence || []).length ? `<ol class="kd-ev">${d.evidence.map((e) => `<li><div>${esc(e.desc || "без опису")}</div>
        ${pdf ? (e.url ? `<div class="mono small">${esc(e.url)}</div>` : "") : `<div class="files">${S.safeUrl(e.url) ? `<a class="btn sm" href="${esc(S.safeUrl(e.url))}" target="_blank" rel="noopener">▶ Матеріал</a>` : ""}${(e.files || []).map((f, i) => `<button class="btn sm" data-a="file" data-id="${esc(f)}">📎 Додаток ${i + 1}</button>`).join("")}</div>`}
        ${pdf && (e.files || []).length ? `<div class="small">Додатків: ${e.files.length} (зберігаються в ЄІС «Сова»)</div>` : ""}</li>`).join("")}</ol>` : "<p>—</p>")}
    ${sec("V", "Хід розслідування", (d.timeline || []).length ? `<ol class="kd-tl">${d.timeline.map((x) => `<li><span class="kd-tl-w">${esc(x.when || "—")}</span><div class="kd-tl-t">${esc(x.text)}</div></li>`).join("")}</ol>` : "<p>—</p>")}
    ${sec("VI", "Проведені оперативно-розшукові заходи", `<p class="kd-text">${esc(d.measures || "—")}</p>`)}
    ${sec("VII", "Клопотання", `<div class="kd-req"><div class="kd-req-t">${esc(REQ[(d.request || {}).type] || "")}</div><p class="kd-text">${esc((d.request || {}).text || "—")}</p></div>`)}
    ${sec("VIII", "Візи погодження", visas(c))}
    ${approvedBy ? `<div class="kd-approved"><b>ЗАТВЕРДЖУЮ</b><span>Генеральний прокурор штату NG</span><span class="kf-sign">${esc(approvedBy.name)}</span><span>${fmtDT(approvedBy.t)}</span></div>` : ""}
    <footer class="kd-foot">ЄІС «Сова» · ${no(c.id)} · ${GRIF[d.grif]} · Розголошення відомостей тягне відповідальність згідно із Законом «Про Державну та Службову таємницю»</footer>
  </div>`;
}

function history(c) {
  const W = { create: "Заведено справу", transfer: "Передано іншому виконавцю", withdraw: "Відкликано виконавцем з погодження", submit: "Подано на погодження", ok: "Погоджено", return: "Повернуто на доопрацювання", rej: "Відмовлено", archive: "Відправлено в Discord (PDF + посилання)" };
  return `<div class="card"><header><h3>Рух документа</h3></header><div class="aud">${(c.history || []).slice().reverse().map((h) => `
    <div class="aud-it k-${h.action === "ok" || h.action === "submit" ? "in" : h.action === "rej" ? "down" : h.action === "return" ? "up" : "misc"}"><i></i>
      <div class="aud-when"><b>${new Date(h.t).toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit" })}</b><span>${new Date(h.t).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}</span></div>
      <div class="aud-body"><div class="aud-act">${W[h.action] || h.action}</div><div class="aud-who"><b>${esc(h.name)}</b>${h.note ? ` · «${esc(h.note)}»` : ""}</div></div></div>`).join("")}</div></div>`;
}

async function vCase(id) {
  const c = await call(`/api/cases/${id}`);
  S.cache.case = c;
  const pros = c.status === "prosecutor";
  const bar = `<div class="kd-bar"><button class="btn" data-a="kfback">← До реєстру</button><span class="sp"></span>
    ${c.canEdit ? `<button class="btn" data-a="kfedit">Редагувати</button><button class="btn gold" data-a="kfsubmit">Подати на погодження</button>` : ""}
    ${c.canWithdraw ? '<button class="btn" data-a="kfwd">↩ Відкликати з погодження</button>' : ""}
    ${c.canDecide ? `<button class="btn ok" data-a="kfdec" data-d="ok">${pros ? "Затвердити" : "Погодити"}</button><button class="btn" data-a="kfdec" data-d="return">Повернути на доопрацювання</button><button class="btn bad" data-a="kfdec" data-d="rej">Відмовити</button>` : ""}
    ${["approved", "done"].includes(c.status) ? '<button class="btn gold" data-a="kfpdf">⬇ Завантажити PDF</button>' : ""}
    ${c.canDone ? '<button class="btn ok" data-a="kfdone">✅ Реалізовано</button>' : ""}
    ${c.canReopen ? '<button class="btn" data-a="kfreopen">↩ Повернути в роботу</button>' : ""}
    ${c.canArchive ? `<button class="btn" data-a="kfsend">📤 ${c.archived ? "Відправити в ДС повторно" : "Відправити в ДС"}</button>` : ""}
    ${c.canTransfer ? '<button class="btn" data-a="kftransfer">⇄ Передати іншому агенту</button>' : ""}
    ${c.canDelete && c.status !== "deleted" ? '<button class="btn bad" data-a="kfdelete">🗑 Видалити справу</button>' : ""}</div>`;
  // автор не може погоджувати власну справу (навіть якщо пізніше отримав роль прокурора чи керівника)
  const me = S.ME().me;
  const self = !c.canDecide && c.author === me.sid && ["head", "mgmt", "chief", "prosecutor"].includes(c.status)
    && ((c.status === "prosecutor" && me.dept === "prosecutor") || (c.status === "chief" && me.rank >= 14) || c.status === "head" || c.status === "mgmt");
  const note = self ? `<p class="note warn">Ви — автор цієї справи, тому погодити чи затвердити її не можете (конфлікт інтересів). Справу має розглянути інша посадова особа${c.status === "prosecutor" ? " — Генеральний прокурор або його заступник" : ""}.</p>` : "";
  return bar + note + `<div class="kd-wrap">${docHtml(c, false)}</div>` + history(c);
}

/* ---------- редактор ---------- */
const blankCase = () => ({ dept: (S.ME().cases.create || [])[0], data: { title: "", org: "", grif: "secret", summary: "", measures: "", arts: [], persons: [{ name: "", sid: "", role: "підозрюваний", org: "", note: "" }], evidence: [{ desc: "", url: "", files: [] }], timeline: [{ when: "", text: "" }], request: { type: "search", text: "" } } });

function editor(c) {
  const d = c.data, depts = S.ME().cases.create || [];
  return `<div class="kd-bar"><button class="btn" data-a="kfback">← До реєстру</button><span class="sp"></span><span class="muted small">${c.id ? `Чернетка ${no(c.id)}` : "Нова справа"}</span></div>
  <form class="card kf-ed" data-f="kfsave">
    <header class="paper-head"><div><div class="eyebrow">Служба безпеки штату NG</div><h3>КЕЙС-ФАЙЛ · ${c.id ? "РЕДАГУВАННЯ" : "НОВА СПРАВА"}</h3></div><div class="paper-no">${c.id ? no(c.id) : "КФ-нов."}</div></header>
    <div class="form-grid">
      <label class="f"><span>Кодова назва операції</span><input class="i" id="kf-title" maxlength="80" value="${esc(d.title)}" placeholder="напр. ЯСТРУБ" required></label>
      <label class="f"><span>Підрозділ</span><select class="i" id="kf-dept">${depts.map((k) => `<option value="${k}" ${k === c.dept ? "selected" : ""}>${esc(dept(k).n)}</option>`).join("")}</select></label>
      <label class="f"><span>Гриф секретності</span><select class="i" id="kf-grif">${Object.entries(GRIF).map(([k, v]) => `<option value="${k}" ${k === d.grif ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="f"><span>Об'єкт розробки (угруповання, організація)</span><input class="i" id="kf-org" maxlength="120" value="${esc(d.org)}"></label>
      <label class="f wide"><span>I. Фабула справи</span><textarea class="i kf-big" id="kf-summary" maxlength="30000" placeholder="Що встановлено: час, місце, обставини, зв'язки">${esc(d.summary)}</textarea></label>
    </div>
    <div class="kf-ed-sec"><div class="kf-ed-h"><b>II</b> Фігуранти <button type="button" class="btn sm" data-a="kfadd" data-k="persons">+ Додати</button></div>
      <div id="kf-persons">${(d.persons || []).map((p) => `<div class="kf-row kf-person">
        <input class="i" data-f="name" placeholder="Ім'я Прізвище" value="${esc(p.name)}"><input class="i mono" data-f="sid" placeholder="Static ID" value="${esc(p.sid)}">
        <select class="i" data-f="role">${ROLES.map((r) => `<option ${r === p.role ? "selected" : ""}>${r}</option>`).join("")}</select>
        <input class="i" data-f="org" placeholder="Угруповання" value="${esc(p.org)}"><input class="i wide" data-f="note" placeholder="Роль у справі, прикмети, зв'язки" value="${esc(p.note)}">
        <button type="button" class="btn sm bad" data-a="kfdel" title="Прибрати">✕</button></div>`).join("")}</div></div>
    <div class="form-grid"><label class="f wide"><span>III. Кваліфікація: статті КК (через кому)</span><input class="i mono" id="kf-arts" value="${esc((d.arts || []).join(", "))}" placeholder="255, 258, 263"></label></div>
    <div class="kf-ed-sec"><div class="kf-ed-h"><b>IV</b> Докази <button type="button" class="btn sm" data-a="kfadd" data-k="evidence">+ Додати</button></div>
      <div id="kf-evidence">${(d.evidence || []).map((e) => `<div class="kf-row kf-ev" data-files="${esc((e.files || []).join(","))}">
        <input class="i wide" data-f="desc" placeholder="Опис доказу" value="${esc(e.desc)}"><input class="i" data-f="url" placeholder="Посилання на відкат / матеріал" value="${esc(e.url)}">
        <input class="i" data-f="file" type="file" accept="image/*,video/mp4,application/pdf" multiple>
        <span class="kf-files">${(e.files || []).map((f, i) => `<span class="kf-file">📎 ${i + 1}<button type="button" data-a="kffiledel" data-id="${esc(f)}" title="Видалити файл">✕</button></span>`).join("")}</span>
        <button type="button" class="btn sm bad" data-a="kfdel" title="Прибрати">✕</button></div>`).join("")}</div></div>
    <div class="kf-ed-sec"><div class="kf-ed-h"><b>V</b> Хід розслідування <button type="button" class="btn sm" data-a="kfadd" data-k="timeline">+ Додати запис</button></div>
      <p class="muted small">Хронологія: коли що сталося, які докази й від кого здобуто, які дії проведено. Записи йдуть у тому порядку, як ви їх додаєте.</p>
      <div id="kf-timeline">${(d.timeline || []).map((x) => `<div class="kf-row kf-tl">
        <input class="i mono" data-f="when" maxlength="30" placeholder="05.11 18:40" value="${esc(x.when)}">
        <textarea class="i" data-f="text" maxlength="600" rows="2" placeholder="Що відбулося: напр. отримано відеозапис з камери біля банку від свідка J. Doe">${esc(x.text)}</textarea>
        <button type="button" class="btn sm bad" data-a="kfdel" title="Прибрати">✕</button></div>`).join("")}</div></div>
    <div class="form-grid">
      <label class="f wide"><span>VI. Проведені оперативно-розшукові заходи</span><textarea class="i" id="kf-measures" maxlength="12000">${esc(d.measures)}</textarea></label>
      <label class="f"><span>VII. Клопотання</span><select class="i" id="kf-rtype">${Object.entries(REQ).map(([k, v]) => `<option value="${k}" ${k === (d.request || {}).type ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="f wide"><span>Зміст клопотання</span><textarea class="i" id="kf-rtext" maxlength="3000" placeholder="Прошу надати санкцію на...">${esc((d.request || {}).text)}</textarea></label>
    </div>
    <div class="paper-sign"><span class="muted small">Чернетку бачите лише ви. Після подання справа піде начальнику відділу, далі Голові СБУ та Генеральному прокурору.</span>
      <div class="acts"><button class="btn" type="submit" data-then="save">Зберегти чернетку</button><button class="btn gold" type="submit" data-then="submit">Зберегти й подати</button></div></div>
  </form>`;
}

function collect() {
  const v = (id) => ($(id) ? $(id).value.trim() : "");
  const rows = (sel) => [...document.querySelectorAll(sel)];
  return {
    dept: v("#kf-dept"),
    data: {
      title: v("#kf-title"), org: v("#kf-org"), grif: v("#kf-grif"), summary: v("#kf-summary"), measures: v("#kf-measures"),
      arts: v("#kf-arts").split(/[,;\s]+/).filter(Boolean),
      persons: rows(".kf-person").map((r) => Object.fromEntries(["name", "sid", "role", "org", "note"].map((k) => [k, r.querySelector(`[data-f=${k}]`).value.trim()]))),
      evidence: rows(".kf-ev").map((r) => ({ desc: r.querySelector("[data-f=desc]").value.trim(), url: r.querySelector("[data-f=url]").value.trim(),
        files: (r.dataset.files || "").split(",").filter(Boolean), _input: r.querySelector("[data-f=file]") })),
      timeline: rows(".kf-tl").map((r) => ({ when: r.querySelector("[data-f=when]").value.trim(), text: r.querySelector("[data-f=text]").value.trim() })),
      request: { type: v("#kf-rtype"), text: v("#kf-rtext") },
    },
  };
}

async function save(then) {
  const draft = collect();
  for (const e of draft.data.evidence) {
    if (e._input && e._input.files.length) {
      e.files = e.files.concat(await S.uploadFiles(e._input));
      const row = e._input.closest(".kf-ev");  // завантажені файли — у рядок доказу, щоб повтор не вантажив їх удруге
      if (row) row.dataset.files = e.files.join(",");
      e._input.value = "";
    }
    delete e._input;
  }
  const body = { dept: draft.dept, ...draft.data };
  const id = UIc.edit && UIc.edit.id;
  let c = await call(id ? `/api/cases/${id}` : "/api/cases", { json: body });
  if (UIc.edit) UIc.edit.id = c.id;  // справу створено: якщо подання нижче не вдасться, повтор оновить її, а не створить другу
  if (then === "submit") c = await call(`/api/cases/${c.id}/submit`, { json: {} });
  stashDrop();
  UIc.edit = null;
  UIc.id = c.id;
  toast(then === "submit" ? "Кейс-файл подано на погодження" : "Чернетку збережено");
}

/* ---------- PDF і картинки документів ----------
   Власне малювання замість html2pdf: бланк кладемо в окремий невидимий кадр (iframe) рівно на ширину аркуша —
   без прокрутки сторінки, без центрування, без залежності від розміру екрана — і знімаємо html2canvas
   з чітко заданими межами. Тому аркуш не зсувається й не обрізається ні на широкому моніторі, ні на телефоні. */
const LIBS = {};
function loadLib(key, src) {
  return LIBS[key] || (LIBS[key] = new Promise((ok, bad) => {
    const s = document.createElement("script");
    s.src = src;
    s.onload = ok;
    s.onerror = () => { delete LIBS[key]; bad(new Error("Не вдалося завантажити модуль PDF / картинок. Перевірте інтернет і спробуйте ще раз.")); };
    document.head.append(s);
  }));
}
const loadCanvas = () => window.html2canvas ? Promise.resolve() : loadLib("h2c", "https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/html2canvas.min.js");
const loadJsPdf = () => window.jspdf ? Promise.resolve() : loadLib("jspdf", "https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js");
const MAX_PX = 16e6;  // найбільше полотно, яке тягнуть усі браузери (iPhone / iPad — ~16,7 млн пікселів)

// Бланк → полотно. host — клас обгортки (a4-host — аркуш А4, pdf-host — бланк .kd), width — ширина аркуша, bg — колір паперу
async function sheetCanvas(html, { host = "a4-host", width = 794, bg = "#f6f1e5", scale = 2, prep } = {}) {
  await loadCanvas();
  const fr = document.createElement("iframe");
  fr.setAttribute("aria-hidden", "true");
  fr.tabIndex = -1;
  fr.style.cssText = `position:fixed;left:0;top:0;width:${width}px;height:1200px;border:0;margin:0;opacity:0;pointer-events:none;z-index:-1`;
  document.body.append(fr);
  try {
    const d = fr.contentDocument;
    const css = [...document.querySelectorAll('link[rel="stylesheet"], style')].map((n) => n.outerHTML).join("");
    d.open();
    d.write(`<!doctype html><html lang="uk"><head><meta charset="utf-8"><base href="${esc(document.baseURI)}">${css}
<style>html,body{margin:0!important;padding:0!important;width:${width}px!important;min-width:0!important;height:auto!important;min-height:0!important;overflow:hidden!important;background:${bg}!important}
.sheet-host{position:static!important;left:0!important;top:0!important;width:${width}px!important;margin:0!important;padding:0!important;z-index:auto!important;transform:none!important}</style></head>
<body><div class="${host} sheet-host">${html}</div></body></html>`);
    d.close();
    await Promise.all([...d.querySelectorAll('link[rel="stylesheet"]')].map((l) => l.sheet ? 0 : new Promise((ok) => { l.onload = l.onerror = ok; setTimeout(ok, 6000); })));
    const el = d.querySelector(".sheet-host").firstElementChild;
    el.querySelectorAll("button, .files, .no-pdf, input, iframe").forEach((n) => n.remove());  // кнопки й посилання на екрані — не для паперу
    if (prep) prep(el);
    await d.fonts.ready;
    await Promise.all([...d.images].map((i) => i.complete ? 0 : new Promise((ok) => { i.onload = i.onerror = ok; setTimeout(ok, 6000); })));
    const h = Math.ceil(el.getBoundingClientRect().height);
    fr.style.height = h + "px";
    const k = Math.min(scale, Math.sqrt(MAX_PX / (width * h)));  // дуже довгий документ — трохи менша роздільність, але цілий
    return await window.html2canvas(el, { scale: k, backgroundColor: bg, useCORS: true, logging: false,
      x: 0, y: 0, width, height: h, windowWidth: width, windowHeight: h, scrollX: 0, scrollY: 0 });
  } finally { fr.remove(); }
}

// Полотно → PDF сторінками А4 (794×1123 px). Сторінку розрізаємо по порожньому рядку, щоб не різати текст навпіл.
const PW = 794, PH = 1123;  // сторінка А4 у px
// Полотно → сторінки А4 (окремі полотна). Розрізаємо по порожньому рядку, щоб не різати текст навпіл.
function canvasPages(canvas, { margin = 0, bg = "#f6f1e5", merge = false } = {}) {  // merge — короткий хвіст приклеїти до останньої сторінки (для картинок)
  const k = canvas.width / (PW - 2 * margin);  // пікселів полотна на 1 px сторінки
  const pageH = Math.floor((PH - 2 * margin) * k), ctx = canvas.getContext("2d"), out = [];
  for (let y = 0; y < canvas.height - 2;) {
    let cut = Math.min(canvas.height, y + pageH);
    if (cut < canvas.height) cut = blankRow(ctx, canvas.width, y + Math.floor(pageH * 0.7), cut) || cut;
    if (merge && canvas.height - cut < pageH * 0.15) cut = canvas.height;
    const part = document.createElement("canvas");
    part.width = canvas.width;
    part.height = cut - y;
    const p = part.getContext("2d");
    p.fillStyle = bg;
    p.fillRect(0, 0, part.width, part.height);
    p.drawImage(canvas, 0, y, canvas.width, cut - y, 0, 0, canvas.width, cut - y);
    out.push({ canvas: part, h: (cut - y) / k });
    y = cut;
  }
  return out;
}
// Полотно → PDF сторінками А4 (794×1123 px)
async function canvasPdf(canvas, { margin = 0, bg = "#f6f1e5", quality = 0.95 } = {}) {
  await loadJsPdf();
  const pdf = new window.jspdf.jsPDF({ unit: "px", format: [PW, PH], orientation: "portrait", hotfixes: ["px_scaling"], compress: true });
  canvasPages(canvas, { margin, bg }).forEach((pg, i) => {
    if (i) pdf.addPage([PW, PH], "portrait");
    pdf.setFillColor(bg);
    pdf.rect(0, 0, PW, PH, "F");
    pdf.addImage(pg.canvas.toDataURL("image/jpeg", quality), "JPEG", margin, margin, PW - 2 * margin, pg.h);
  });
  return pdf;
}
// Найнижчий рядок між from і to, де в робочій частині аркуша немає тексту (лише папір)
function blankRow(ctx, w, from, to) {
  const x0 = Math.floor(w * 0.1), x1 = Math.ceil(w * 0.9);
  for (let y = to - 1; y >= from; y--) {
    const d = ctx.getImageData(x0, y, x1 - x0, 1).data;
    let ok = true;
    for (let i = 4; i < d.length; i += 4) {
      if (Math.abs(d[i] - d[0]) + Math.abs(d[i + 1] - d[1]) + Math.abs(d[i + 2] - d[2]) > 30) { ok = false; break; }
    }
    if (ok) return y;
  }
  return 0;
}
const fileName = (name, ext) => `${String(name || "документ").replace(/[^\p{L}\p{N}-]+/gu, "_").slice(0, 80)}.${ext}`;
const KD = (scale = 2) => ({ host: "pdf-host", width: 733, bg: "#f3eee2", scale,
  prep: (el) => { el.classList.add("pdf"); el.querySelectorAll("details").forEach((n) => { n.open = true; }); } });  // згорнуті розділи — у PDF повністю

// Спільний генератор PDF для документів на бланку (.kd): кейс-файли, витяги з законів.
// asBlob — повернути файл (для відправки в Discord) замість завантаження
async function pdfFrom(html, filename, avoid = [], asBlob = false) {
  const canvas = await sheetCanvas(html, KD());
  const pdf = await canvasPdf(canvas, { margin: 30.5, bg: "#f3eee2", quality: asBlob ? 0.85 : 0.96 });  // поля ~8 мм
  return asBlob ? pdf.output("blob") : pdf.save(String(filename || "документ.pdf"));
}
S.pdf = pdfFrom;
// Картинка PNG з бланка (для вставки на форум)
S.pngBtn = async (b, html, name) => {
  const old = b.textContent;
  b.disabled = true; b.textContent = "Формую PNG…";
  try {
    const canvas = await sheetCanvas(html, KD());
    const a = document.createElement("a");
    a.href = canvas.toDataURL("image/png");
    a.download = fileName(name, "png");
    a.click();
  } catch (e) { S.toast(e.message, 1); }
  finally { b.disabled = false; b.textContent = old; }
};
// Кнопка «⬇ PDF» для будь-якого документа: html бланка або селектор елемента на сторінці
S.pdfBtn = async (b, src, name) => {
  const html = src.startsWith("<") ? src : (document.querySelector(src) || {}).outerHTML;
  if (!html) return S.toast("Документ не знайдено на сторінці", 1);
  const old = b.textContent;
  b.disabled = true; b.textContent = "Формую PDF…";
  try { await pdfFrom(html, `${String(name || "документ").replace(/[^\p{L}\p{N}-]+/gu, "_").slice(0, 80)}.pdf`, [".kd-sec h4", ".kd-ev li", ".kd-approved", "tr", "p", "li", "h2", "h3"]); }
  catch (e) { S.toast(e.message, 1); }
  finally { b.disabled = false; b.textContent = old; }
};

/* ---------- аркуш А4: однаковий для PDF і картинки документа в Discord ---------- */
// inner — HTML бланка; no — номер документа; opts.noTo — сховати рядок «СЛУЖБА БЕЗПЕКИ ШТАТУ NG» (він уже в шапці аркуша)
// opts.bare — бланк уже має власну шапку з емблемою (службовий звіт, відомість): шапку аркуша не дублюємо
S.a4 = (inner, no, opts = {}) => `<div class="a4 ${opts.noTo ? "no-to" : ""} ${opts.bare ? "bare" : ""}">
  ${opts.bare ? "" : `<header class="a4-head"><img src="sbu-logo.webp" alt="" crossorigin="anonymous"><div><div class="a4-agency">СЛУЖБА БЕЗПЕКИ ШТАТУ NG</div><div class="a4-sub">${esc(opts.sub || "Єдина інформаційна система «Сова»")}</div></div>
    <div class="a4-no">${esc(no || "")}<span>${esc(opts.date || new Date().toLocaleDateString("uk-UA"))}</span></div></header>`}
  <div class="a4-body">${inner}</div>
  <footer class="a4-foot"><span>ЄІС «Сова» · ${esc(no || "")}</span><span>${esc(opts.foot || "Документ сформовано автоматично")}</span></footer></div>`;
// PDF аркуша А4
S.pdfA4 = async (b, html, name) => {
  const old = b.textContent;
  b.disabled = true; b.textContent = "Формую PDF…";
  try { (await canvasPdf(await sheetCanvas(html, { scale: 2 }))).save(fileName(name, "pdf")); }
  catch (e) { S.toast(e.message, 1); }
  finally { b.disabled = false; b.textContent = old; }
};
// Картинка аркуша → картка документа в Discord. Довгий документ — по картинці на кожну сторінку А4, як у PDF
// (до 10 сторінок: стільки картинок Discord показує в одному повідомленні). Тихо: якщо не вийшло, документ уже є в Discord карткою.
const DOC_PAGES = 10, DOC_BYTES = 8.5 * 1024 * 1024;
const toBlob = (c, type, q) => new Promise((ok) => c.toBlob(ok, type, q));
S.docImage = async (kind, id, html) => {
  try {
    const canvas = await sheetCanvas(html, { scale: 1.5 });
    if (canvas.width < 700 || canvas.height < 900) throw new Error(`аркуш вийшов неповним: ${canvas.width}×${canvas.height}`);
    const pages = canvasPages(canvas, { merge: true }).slice(0, DOC_PAGES);
    let blobs = null;
    if (pages.length === 1) {
      const png = await toBlob(pages[0].canvas, "image/png");
      if (png && png.size <= DOC_BYTES) blobs = [png];
    }
    for (const q of [0.9, 0.78, 0.62]) {  // усі сторінки разом мають влізти в ліміт вкладень Discord
      if (blobs) break;
      const b = await Promise.all(pages.map((p) => toBlob(p.canvas, "image/jpeg", q)));
      if (b.every(Boolean) && b.reduce((n, x) => n + x.size, 0) <= DOC_BYTES) blobs = b;
    }
    if (!blobs) throw new Error("картинки сторінок завеликі");
    const fd = new FormData();
    blobs.forEach((blob, i) => fd.append("img", blob, `${kind}-${id}-${i + 1}.${blob.type === "image/png" ? "png" : "jpg"}`));
    const r = await S.call(`/api/doc/${kind}/${id}/image`, { method: "POST", body: fd });
    return !!(r && r.ok);
  } catch (e) { console.warn("Картинка документа", kind, id, e); return false; }
};
// «🔄 Оновити картинку в Discord» — для керівництва, якщо картинка не сформувалася (закрили вкладку тощо).
// Кожен розділ реєструє, як перемалювати свій документ: S.docImageFns[вид] = async (id) => true/false
S.docImageFns = S.docImageFns || {};
S.docImgBtn = (kind, id, sm) => S.ME().me.rank >= 14 || S.ME().curator
  ? `<button class="btn ${sm ? "sm" : ""}" data-a="docimg" data-kind="${kind}" data-id="${id}" title="Перемалювати аркуш А4 у картці документа в Discord">🔄 Картинка в Discord</button>` : "";
S.actions.docimg = async (b) => {
  const fn = S.docImageFns[b.dataset.kind];
  if (!fn) return;
  const t = b.textContent;
  b.disabled = true; b.innerHTML = '<span class="spin"></span> Оновлюю…';
  const ok = await fn(+b.dataset.id).catch(() => false);
  S.toast(ok ? "Картинку документа в Discord оновлено" : "Не вдалося: документ створено до запуску картинок або його повідомлення в Discord видалено", !ok);
  b.disabled = false; b.textContent = t;
};
// Поле «Тегнути в Discord»: відділ або роль (автор і той, кого стосується, тегаються завжди)
S.loadTags = async () => S.cache.tags || S.call("/api/doc/tags").then((t) => (S.cache.tags = t)).catch(() => null);  // невдачу не запам'ятовуємо
S.tagSelect = (attr, value) => {
  const t = S.cache.tags || { depts: [], roles: [] };
  const opt = (x) => `<option value="${esc(x.id)}" ${x.id === value ? "selected" : ""}>${esc(x.n)}</option>`;
  return `<label class="f"><span>Тегнути в Discord <i class="muted">· автор і співробітник тегаються завжди</i></span><select class="i" ${attr}>
    <option value="">— нікого додатково —</option><optgroup label="Відділ">${t.depts.map(opt).join("")}</optgroup><optgroup label="Роль">${t.roles.map(opt).join("")}</optgroup></select></label>`;
};

async function makePdf(c, asBlob = false) {
  return pdfFrom(docHtml(c, true), `${no(c.id)}_${(c.data.title || "").replace(/[^\p{L}\p{N}]+/gu, "_")}.pdf`, [".kd-p", ".kd-ev li", ".kd-tl li", ".kd-approved"], asBlob);
}
// Затверджений кейс-файл → архівний канал Discord: сайт формує PDF, бот додає .txt з посиланнями
async function sendToDiscord(id) {
  const c = await call(`/api/cases/${id}`);
  const fd = new FormData();
  fd.append("pdf", await makePdf(c, true), `${no(c.id)}.pdf`);
  return call(`/api/cases/${id}/archive`, { method: "POST", body: fd });
}

/* ---------- підключення до кабінету ---------- */
S.views.cases = async () => {
  if (UIc.edit) return editor(UIc.edit);
  if (UIc.id) return vCase(UIc.id);
  return vList();
};
Object.assign(S.actions, {
  kftab: (b) => { UIc.tab = b.dataset.v; S.render(); },
  kfdone: async (b) => {
    const note = prompt("Справу реалізовано — її буде закрито (стане сірою в реєстрі).\nРезультат (необов'язково), напр. «затримано 3 особи, вилучено зброю»:", "");
    if (note === null) return;
    b.disabled = true;
    try { await call(`/api/cases/${UIc.id}/done`, { json: { note } }); toast("Справу позначено «Реалізовано»"); await S.refreshMe(); S.render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  kfreopen: async (b) => {
    if (!confirm("Повернути справу в роботу (зняти «Реалізовано»)?")) return;
    b.disabled = true;
    try { await call(`/api/cases/${UIc.id}/done`, { json: { reopen: true } }); toast("Справу повернуто в роботу"); S.render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  kfopen: (b) => { UIc.id = +b.dataset.id; S.render(); scrollTo(0, 0); },
  kfback: () => { if (UIc.edit) stashDrop(); UIc.id = null; UIc.edit = null; S.render(); },
  kfnew: () => { UIc.edit = blankCase(); S.render(); },
  kfedit: () => { UIc.edit = JSON.parse(JSON.stringify(S.cache.case)); S.render(); },
  kfadd: (b) => {
    const cur = collect();
    UIc.edit = { ...(UIc.edit || {}), dept: cur.dept, data: { ...cur.data, evidence: cur.data.evidence.map(({ _input, ...e }) => e) } };
    const k = b.dataset.k;
    if (!UIc.edit.data[k]) UIc.edit.data[k] = [];
    UIc.edit.data[k].push(k === "persons" ? { name: "", sid: "", role: "фігурант", org: "", note: "" } : k === "timeline" ? { when: "", text: "" } : { desc: "", url: "", files: [] });
    S.render();
  },
  kfdel: (b) => b.closest(".kf-row").remove(),
  kfsubmit: async (b) => {
    if (!confirm("Подати кейс-файл на погодження? Після подання редагування закривається.")) return;
    b.disabled = true;
    try { await call(`/api/cases/${UIc.id}/submit`, { json: {} }); toast("Кейс-файл подано на погодження"); await S.refreshMe(); S.render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  kfdelete: async (b) => {
    if (!confirm("Видалити кейс-файл? Його буде прибрано з реєстру, у журналі руху лишиться запис.")) return;
    b.disabled = true;
    try { await call(`/api/cases/${UIc.id}/delete`, { json: {} }); toast("Кейс-файл видалено"); UIc.id = null; await S.refreshMe(); S.render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  kffiledel: async (b) => {
    if (!confirm("Видалити цей файл зі сховища?")) return;
    try {
      await call(`/api/files/${encodeURIComponent(b.dataset.id)}/delete`, { json: {} });
      const row = b.closest(".kf-ev");
      row.dataset.files = (row.dataset.files || "").split(",").filter((x) => x && x !== b.dataset.id).join(",");
      b.closest(".kf-file").remove();
      toast("Файл видалено. Збережіть чернетку.");
    } catch (e) { toast(e.message, 1); }
  },
  // передача справи іншому агенту: вибір співробітника відділу справи + примітка
  kftransfer: async (b) => {
    b.disabled = true;
    let list;
    try { list = await call(`/api/cases/${UIc.id}/transfer`); } catch (e) { toast(e.message, 1); b.disabled = false; return; }
    b.disabled = false;
    const c = S.cache.case;
    if (!list.length) return toast("У відділі немає інших співробітників, яким можна передати справу", 1);
    const el = document.createElement("div");
    el.className = "kf-modal";
    el.innerHTML = `<form class="card kf-tr" data-f="kftransfer"><header><h3>Передати кейс-файл іншому агенту</h3></header>
      <p class="muted small">КФ-${String(c.id).padStart(4, "0")} «${esc(c.data.title || "")}». Новий виконавець отримає справу у свій реєстр і повідомлення в Discord.
        Етап погодження не змінюється.</p>
      <label class="f"><span>Новий виконавець</span><select class="i" name="sid" required><option value="">— оберіть співробітника —</option>
        ${list.map((p) => `<option value="${p.sid}">${esc(p.rankName)} · ${esc(p.name)} · №${p.sid}${p.vacation ? " · у відпустці" : ""}</option>`).join("")}</select></label>
      <label class="f"><span>Примітка (необов'язково)</span><input class="i" name="note" maxlength="300" placeholder="Напр.: на час відпустки виконавця"></label>
      <div class="acts"><button class="btn" type="button" data-a="kftrx">Скасувати</button><button class="btn gold" type="submit">⇄ Передати</button></div></form>`;
    el.addEventListener("click", (e) => { if (e.target === el) el.remove(); });
    document.body.appendChild(el);
  },
  kftrx: () => document.querySelector(".kf-modal")?.remove(),
  kfwd: async (b) => {
    if (!confirm("Відкликати справу з погодження? Вона повернеться у вашу чернетку.")) return;
    b.disabled = true;
    try { await call(`/api/cases/${UIc.id}/withdraw`, { json: {} }); toast("Справу відкликано в чернетку"); await S.refreshMe(); S.render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  kfdec: async (b) => {
    const d = b.dataset.d;
    let note = "";
    if (d !== "ok") { note = prompt(d === "return" ? "Що доопрацювати? (виконавець побачить)" : "Причина відмови:", ""); if (note === null) return; }
    else if (!confirm(S.cache.case.status === "prosecutor" ? "Затвердити кейс-файл?" : "Погодити й передати далі?")) return;
    b.disabled = true;
    try {
      const r = await call(`/api/cases/${UIc.id}/decision`, { json: { decision: d, note } });
      toast(d === "ok" ? "Рішення внесено" : d === "return" ? "Повернуто виконавцю" : "Відмовлено");
      if (r.status === "approved") {  // затвердив Генпрокурор — одразу PDF + посилання в Discord
        b.innerHTML = '<span class="spin"></span> Відправляю в Discord…';
        try { await sendToDiscord(r.id); toast("Кейс-файл відправлено в Discord: PDF + посилання"); }
        catch (e) { toast("Затверджено, але не відправлено в Discord: " + e.message + ". Голова СБУ або заступник може відправити кнопкою.", 1); }
      }
      await S.refreshMe(); S.render();
    }
    catch (e) { toast(e.message, 1); b.disabled = false; }
  },
  kfsend: async (b) => {
    if (S.cache.case.archived && !confirm("Кейс-файл уже є в Discord. Відправити заново? Попереднє повідомлення буде замінено.")) return;
    b.disabled = true; const t = b.textContent; b.innerHTML = '<span class="spin"></span> Відправляю…';
    try { await sendToDiscord(UIc.id); toast("Кейс-файл відправлено в Discord: PDF + посилання"); S.render(); }
    catch (e) { toast(e.message, 1); b.disabled = false; b.textContent = t; }
  },
  kfpdf: async (b) => {
    b.disabled = true; const t = b.textContent; b.innerHTML = '<span class="spin"></span> Формую PDF…';
    try { await makePdf(S.cache.case); } catch (e) { toast(e.message, 1); }
    b.disabled = false; b.textContent = t;
  },
});
S.forms.kftransfer = async (f) => {
  const sid = +f.sid.value, opt = f.sid.selectedOptions[0];
  if (!sid) return toast("Оберіть нового виконавця", 1);
  if (!confirm(`Передати справу: ${opt.textContent}?`)) return;
  const btn = f.querySelector("[type=submit]"); btn.disabled = true;
  try {
    await call(`/api/cases/${UIc.id}/transfer`, { json: { sid, note: f.note.value } });
    f.closest(".kf-modal").remove(); toast("Справу передано іншому виконавцю"); await S.refreshMe(); S.render();
  } catch (e) { toast(e.message, 1); btn.disabled = false; }
};
S.forms.kfsave = async (f, ev) => {
  const then = (ev.submitter && ev.submitter.dataset.then) || "save";
  const btns = f.querySelectorAll("button[type=submit]");
  btns.forEach((x) => (x.disabled = true));
  try { await save(then); await S.refreshMe(); S.render(); scrollTo(0, 0); }
  catch (e) { toast(e.message, 1); btns.forEach((x) => (x.disabled = false)); }
};
S.onNav.push((v) => { if (v !== "cases") { UIc.id = null; UIc.edit = null; } });
// чернетка редактора у вкладці: зберігається разом з іншими формами (під час введення й перед завершенням сесії)
const stashKey = () => "sova-kf:" + S.ME().me.sid;
function stashGet() {
  try {
    const x = JSON.parse(sessionStorage.getItem(stashKey()) || "null");
    return x && Date.now() - x.t < 864e5 ? x.e : null;
  } catch (e) { return null; }
}
function stashDrop() { try { sessionStorage.removeItem(stashKey()); } catch (e) {} }
S.snapshots.push(() => {
  if (!UIc.edit || !document.querySelector("#view form[data-f=kfsave]")) return;
  const cur = collect();
  const e = { ...UIc.edit, dept: cur.dept, data: { ...cur.data, evidence: cur.data.evidence.map(({ _input, ...x }) => x) } };
  try { sessionStorage.setItem(stashKey(), JSON.stringify({ t: Date.now(), e })); } catch (err) {}
});
// адреса: #/cases/вкладка · #/cases/7 · #/cases/7/edit · #/cases/new
const isId = (x) => /^\d+$/.test(x || "");
S.routes.cases = {
  get: () => UIc.edit ? (UIc.edit.id ? [UIc.edit.id, "edit"] : ["new"]) : UIc.id ? [UIc.id] : [UIc.tab],
  set: (p) => {
    UIc.edit = null;
    UIc.id = isId(p[0]) ? +p[0] : null;
    if (!UIc.id) UIc.tab = p[0] && p[0] !== "new" ? p[0] : null;
    if (p[0] === "new" && ((S.ME().cases || {}).create || []).length) UIc.edit = blankCase();
    const st = stashGet();  // незбережений редактор (сесія завершилась, сторінку перезавантажено)
    if (st && (p[0] === "new" ? !st.id : UIc.id && st.id === UIc.id && p[1] === "edit")) {
      UIc.edit = st;
      setTimeout(() => toast("Відновлено незбережену чернетку кейс-файлу"), 300);
    }
  },
};
})();

// сортування й фільтр реєстру кейс-файлів
document.addEventListener("change", (e) => {
  const k = e.target.dataset && e.target.dataset.kfs;
  if (!k) return;
  window.SOVA.cases_ui_set(k, e.target.value);
});
