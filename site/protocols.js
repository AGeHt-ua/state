/* Звіти → Протоколи затримання (ст. 41 ПК штату NG): реєстр ПЗ-0001… і архів, форма з фото затриманого, напарниками
   й контролем заповнення, підпис = реєстрація + звіт про діяльність, анулювання з причиною, PDF / PNG. */
(() => {
const S = window.SOVA;
const { esc, call, toast, fmtDT } = S;
const st = { id: null, edit: null, doc: null, meta: null };
const pad = (n) => String(n).padStart(2, "0");
const dt = (t) => { const d = KYIV.parts(t || Date.now()); return `${pad(d.d)}.${pad(d.m)}.${d.y} ${pad(d.h)}:${pad(d.mi)}`; };
const local = (t) => KYIV.input(t || Date.now());
// статті з ПК / КК штату NG, на які спираються підказки
const SECURITY = ["111", "113", "258"];                                   // ст. 15 ч.5 п.2 «в» ПК — обов'язковий виклик прокурора
const NO_BAIL = ["109", "110", "111", "113", "115", "119", "121", "122", "258", "260", "263", "309", "328", "342", "348"];  // ст. 16.1 ПК
const art = (a) => String(a).split(/[.\s]/)[0];

function hints(x) {
  const out = [], arts = (x.arts || []).map(art), warn = (t) => out.push(["warn", t]), info = (t) => out.push(["info", t]);
  if (!x.rights) warn("Права не роз'яснено: будь-які показання затриманого — недопустимі докази (ст. 15 ч.2 п.5 ПК).");
  if (arts.some((a) => SECURITY.includes(a)) && !x.prosecutor) warn("Державна зрада, диверсія чи тероризм (ст. 111, 113, 258 КК): виклик чергового прокурора або ДБР обов'язковий (ст. 15 ч.5 п.2 «в» ПК).");
  if (x.whoGov && !x.prosecutor) warn("Затримано співробітника державного органу: обов'язковий виклик прокурора, ДБР або керівництва (ст. 15 ч.5 п.2 «а», ст. 16.2 ПК).");
  if (x.lawyer && x.decision === "short") info("Затриманий вимагав адвоката: рішення одноосібно приймається лише без такої вимоги (ст. 15 ч.5 п.1 ПК). Зафіксуйте участь адвоката.");
  if (x.decision === "short" && +x.term > 15) warn("Скорочене провадження — лише якщо санкція (сукупність) не перевищує 15 років позбавлення волі (ст. 15 ч.4 ПК).");
  if (x.decision === "kpz" && arts.some((a) => NO_BAIL.includes(a))) info("За цими статтями застава заборонена (ст. 16.1 ч.3 ПК).");
  if ((x.items || []).some((i) => i.name) && !x.handover) warn("Вилучене здається до кімнати зберігання речових доказів не пізніше ніж за 30 хвилин (ст. 22 ПК) — вкажіть, кому і коли.");
  return out;
}

// що ще не дає підписати (ті самі вимоги, що перевіряє бот) → поле, куди перейти
function missing(x) {
  const no = [["who", "Ім'я затриманого", !x.who], ["place", "Місце затримання", !x.place], ["arts", "Статті КК", !(x.arts || []).length],
    ["warrant", "Номер ОРД-АРЕШТ", x.basis === "warrant" && !x.warrant],
    ["forceWhy", "Чому застосовано силу", x.force !== "none" && !x.forceWhy], ["rights", "Роз'яснення прав", !x.rights],
    ["video", "Відео або файл із доказами", !x.video && !(x.files || []).length && !(document.getElementById("prot-files") || { files: [] }).files.length]];
  return no.filter((m) => m[2]);
}

/* ---------- фото затриманого ---------- */
const SHOTS = [["photo", "Анфас"], ["photoSide", "Профіль"]];
const FACE = '<svg viewBox="0 0 60 80" aria-hidden="true"><circle cx="30" cy="27" r="13"/><path d="M6 80c0-20 9-32 24-32s24 12 24 32z"/></svg>';
const imgTag = (fid) => st.shots[fid] ? `<img src="${st.shots[fid].url}" alt="">` : `<img data-fid="${esc(fid)}" alt="">`;
const shot = (x, k, label, no) => `<figure class="pz-shot">${x[k] ? imgTag(x[k]) : FACE}<figcaption><b>${esc(no)}</b>${x[k] ? label : "Фото немає"}</figcaption></figure>`;

/* ---------- бланк ---------- */
function blank(p, author) {
  const x = p.data || {}, a = author || p.authorUser || {}, M = st.meta || {}, team = p.teamUsers || [], no = p.no || "ПЗ-____";
  let secN = 0;  // порожні розділи не друкуємо, тож номери — по порядку
  const sec = (t, body) => `<section class="kd-sec"><h4><b>${["I", "II", "III", "IV", "V", "VI"][secN++]}</b>${t}</h4>${body}</section>`;
  const items = (x.items || []).filter((i) => i.name), shots = SHOTS.filter(([k], i) => !i || x[k]);
  const right = (on, t, more) => `<li class="${on ? "on" : ""}"><i>${on ? "✓" : "–"}</i><div><b>${t}</b><span>${on ? esc(more || "так") : "ні"}</span></div></li>`;
  const verdict = `${esc((M.decision || {})[x.decision] || "—")}${x.decision === "short" && +x.term ? `, строк ${+x.term} р.` : ""}`;
  const member = (t, role) => `<tr><td>${role}</td><td><b>${esc(t.name || "")}</b><br>${esc(t.rankName || "")}</td><td>№ ${esc(t.sid || "—")}</td><td>${esc(t.deptName || "—")}</td></tr>`;
  const [sw, sc] = { signed: [(p.statusName || "").toUpperCase(), "ok"], wait: ["НА ЗАТВЕРДЖЕННІ", "wait"], rej: ["ВІДХИЛЕНО", "bad"], void: ["АНУЛЬОВАНО", "bad"] }[p.status] || ["ЧЕРНЕТКА", "mute"];
  return `<div class="kd pz"><img class="pz-mark" src="sbu-logo.webp" alt="">
    <header class="kd-head"><img src="sbu-logo.webp" alt="" width="84" height="84">
      <div><div class="kd-agency">Служба безпеки штату NG</div><div class="kd-dept">${esc(a.deptName || "")}</div></div>
      <div class="kd-no"><b>${esc(no)}</b><span>${p.approver ? `затверджено ${dt(p.approver.t)}` : p.signed && p.status !== "draft" ? `складено ${dt(p.signed)}` : "чернетка"}</span></div></header>
    <div class="pz-title"><h2>Протокол затримання</h2><p>Складено відповідно до статей 15 і 41 Процесуального кодексу штату NG</p></div>
    <section class="pz-id"><div class="pz-shots">${shots.map(([k, l]) => shot(x, k, l, no)).join("")}</div>
      <div class="pz-who"><span>Затриманий</span><h3>${esc(x.who) || "—"}</h3>
        <dl><dt>ID / паспорт</dt><dd>${esc(x.whoId) || "не встановлено"}</dd>
          ${x.whoGov ? "<dt>Статус</dt><dd><b>Співробітник державного органу</b></dd>" : ""}
          ${x.whoMore ? `<dt>Прикмети</dt><dd>${esc(x.whoMore)}</dd>` : ""}</dl>
        <span>Інкриміновано</span><div class="kd-arts">${(x.arts || []).length ? x.arts.map((n) => `<span>ст. ${esc(n)} КК</span>`).join("") : "—"}</div></div></section>
    <dl class="pz-facts"><div><dt>Коли</dt><dd>${dt(x.when)}</dd></div><div><dt>Де</dt><dd>${esc(x.place) || "—"}</dd></div>
      <div><dt>Підстава, ст. 14 ПК</dt><dd>${esc((M.basis || {})[x.basis] || "—")}${x.basis === "warrant" && x.warrant ? ` № ${esc(x.warrant)}` : ""}</dd></div></dl>
    ${sec("Перебіг затримання", `${x.desc ? `<p class="kd-text">${esc(x.desc)}</p>` : ""}
      <p class="pz-line"><b>Сила та спецзасоби:</b> ${esc((M.force || {})[x.force] || "—")}${x.force !== "none" && x.forceWhy ? `. ${esc(x.forceWhy)}` : ""}</p>`)}
    ${sec("Права затриманого", `<ul class="pz-rights">${right(x.rights, "Права роз'яснено", x.rightsAt && `о ${x.rightsAt}`)}${right(x.call, "Надано дзвінок")}${right(x.lawyer, "Викликано адвоката")}${right(x.prosecutor, "Викликано прокурора", x.prosecutorName)}</ul>`)}
    ${items.length ? sec("Вилучено", `<table class="pz-t"><thead><tr><th>№</th><th>Предмет</th><th>Кількість</th></tr></thead><tbody>${items.map((i, n) => `<tr><td>${n + 1}</td><td>${esc(i.name)}</td><td>${esc(i.qty) || "1"}</td></tr>`).join("")}</tbody></table>
      ${x.handover ? `<p class="pz-line"><b>Передано:</b> ${esc(x.handover)}</p>` : ""}`) : ""}
    ${sec("Докази", `${x.video ? `<p class="pz-line"><b>Відеозапис${x.videoAt ? `, ${esc(x.videoAt)}` : ""}:</b> <span class="mono small">${esc(x.video)}</span></p>` : ""}
      ${(x.files || []).length ? `<p class="pz-line"><b>Файлів у справі:</b> ${x.files.length}</p>` : x.video ? "" : '<p class="kd-text">—</p>'}
      <div class="files">${S.safeUrl(x.video) ? `<a class="btn sm" href="${esc(S.safeUrl(x.video))}" target="_blank" rel="noopener">Відкрити відео</a>` : ""}${(x.files || []).map((f, i) => `<button type="button" class="btn sm" data-a="file" data-id="${esc(f)}">Файл ${i + 1}</button>`).join("")}</div>`)}
    ${sec("Рішення", `<div class="pz-verdict"><b>${verdict}</b>${+x.fine ? `<span>Штраф $${(+x.fine).toLocaleString("uk-UA")}</span>` : ""}</div>${x.remarks ? `
      <p class="pz-line"><b>Зауваження учасників:</b> ${esc(x.remarks)}</p>` : ""}`)}
    ${sec("Група затримання", `<table class="pz-t"><thead><tr><th>Роль</th><th>Співробітник</th><th>Жетон</th><th>Підрозділ</th></tr></thead><tbody>${member(a, x.initiator ? "Склав протокол" : "Ініціатор затримання, склав протокол")}${team.map((t) => member(t, t.sid === x.initiator ? "Ініціатор затримання" : "Напарник")).join("")}</tbody></table>`)}
    <div class="pz-sign"><span>Підпис особи, яка склала протокол</span><span class="kf-sign">${p.signed && p.status !== "draft" ? esc(a.name || "") : ""}${S.seal(a, p.status === "signed")}</span></div>
    ${p.status === "draft" ? "" : `<div class="pz-sign"><span>${p.approver ? `Затвердив: ${esc(p.approver.rank)}, № ${esc(p.approver.sid)}, ${dt(p.approver.t)}` : "Затвердив"}</span><span class="kf-sign">${p.approver ? esc(p.approver.name) : ""}${p.approver ? S.seal({ name: p.approver.name, rankName: p.approver.rank }, p.status === "signed") : ""}</span></div>`}
    <div class="act-stamp ${sc}">${sw}</div>
    <footer class="kd-foot">ЄІС «Сова», ${esc(no)}. Для службового користування</footer></div>`;
}

/* ---------- реєстр і архів ---------- */
const load = async () => (st.meta = await call("/api/protocols"));
const mine = (p) => p.author === S.ME().me.sid || (p.data.team || []).includes(S.ME().me.sid);
const pts = (p, partner) => { const k = p.data.basis === "warrant" ? "warrant" : "arrest", A = S.META().acts; return ((partner ? A[k + "_p"] : A[k]) || {}).p; };
// ініціатор затримання — хто посадив людину в ІТТ: йому повні бали; не вказано — це автор
const leads = (p, sid) => p.data.initiator ? p.data.initiator === sid : p.author === sid;
const ST = { signed: "ok", void: "rej", rej: "rej", wait: "wait" };
const decideBtns = (id, sm = "") => `<button class="btn ${sm} ok" data-a="protd" data-id="${id}" data-d="ok">Затвердити</button><button class="btn ${sm} bad" data-a="protd" data-id="${id}" data-d="rej">Відхилити</button>`;
function row(p, review) {
  const x = p.data, n = pts(p, !leads(p, S.ME().me.sid));
  const sub = [(x.arts || []).length && `ст. ${x.arts.map(esc).join(", ")}`, x.place && esc(x.place), `склав ${esc((p.authorUser || {}).name || "—")}`,
    (x.team || []).length && `напарників: ${x.team.length}`].filter(Boolean).join(", ");
  return `<article class="act-row st-${ST[p.status] || "cancel"}" data-a="protopen" data-id="${p.id}">
    <div class="ar-no"><b class="mono">${esc(p.no)}</b><span>${fmtDT(x.when)}</span></div>
    <div class="ar-main"><button class="ar-t" data-a="protopen" data-id="${p.id}">${esc(x.who || "Ім'я не вказано")}</button>${mine(p) && p.status === "signed" && p.actStatus === "ok" && n ? `<span class="ar-p">+${n} б.</span>` : ""}<p>${sub}</p></div>
    <div class="ar-end">${review === true ? decideBtns(p.id, "sm") : `<span class="act-s">${esc(p.statusName)}</span>`}</div></article>`;
}
const top = (t) => `<div class="pz-top"><nav class="pz-sub" aria-label="Протоколи">${[["prot", "Мої протоколи"], ...(st.meta.rights.approve ? [["protrev", "На затвердження", S.ME().pending.prot]] : []), ["protarc", "Архів"]].map(([v, l, n]) =>
    `<button data-a="tab" data-k="act" data-v="${v}" ${t === v ? 'class="on" aria-current="page"' : ""}>${l}${n ? ` <b>${n}</b>` : ""}</button>`).join("")}</nav>
  ${st.meta.rights.create ? '<button class="btn gold" data-a="goto" data-path="act/prot/new">Новий протокол</button>' : ""}</div>`;
async function mineView() {
  const r = await load(), list = r.items.filter(mine);
  return `${top("prot")}<p class="muted">Протоколи, які ви склали або де вас указали напарником. Після підпису протокол затверджує керівництво відділу, і тоді бали нараховуються самі.</p>
    ${list.length ? `<div class="docs act-list">${list.map((p) => row(p)).join("")}</div>` : `<div class="empty">Протоколів ще немає.${r.rights.create ? " Натисніть «Новий протокол», щоб оформити затримання." : ""}</div>`}`;
}
async function revView() {
  const r = await load(), list = r.items.filter((p) => p.canDecide).reverse();
  return `${top("protrev")}<p class="muted">Після затвердження бали одразу отримують ініціатор затримання й решта учасників. Відхилений протокол повертається автору на виправлення.</p>
    ${list.length ? `<div class="docs act-list">${list.map((p) => row(p, true)).join("")}</div>` : '<div class="empty">Немає протоколів, що чекають вашого рішення.</div>'}`;
}
function arcList() {
  const f = st.f, q = f.q.toLowerCase(), day = (d, end) => d ? KYIV.parse(d + (end ? "T23:59" : "T00:00")) : NaN, from = day(f.from), to = day(f.to, 1);
  const list = st.meta.items.filter((p) => p.status !== "draft" && (!f.st || p.status === f.st) && (!f.dept || p.dept === f.dept)
    && !(p.data.when < from) && !(p.data.when > to + 59999)
    && (!q || [p.no, p.data.who, p.data.whoId, p.data.place, (p.data.arts || []).join(" "), p.author, (p.authorUser || {}).name, (p.data.team || []).join(" ")].join(" ").toLowerCase().includes(q)));
  const n = (s) => list.filter((p) => p.status === s).length;
  return `<p class="muted" role="status">Знайдено ${list.length}: затверджено ${n("signed")}, на затвердженні ${n("wait")}, відхилено ${n("rej")}, анульовано ${n("void")}.</p>
    ${list.length ? `<div class="act-list">${list.map((p) => row(p)).join("")}</div>` : '<div class="empty">За цими фільтрами протоколів немає.</div>'}`;
}
async function arcView() {
  await load();
  const f = st.f, opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`, D = S.META().depts;
  const depts = [...new Set(st.meta.items.map((p) => p.dept))].filter((k) => D[k]);
  return `${top("protarc")}<div class="card rap-arc-f">
      <label class="f"><span>Пошук</span><input class="i" type="search" data-pf="q" value="${esc(f.q)}" placeholder="Номер, ім'я, жетон, стаття"></label>
      <label class="f"><span>Статус</span><select class="i" data-pf="st">${opt("", "Усі", f.st)}${opt("signed", "Затверджені", f.st)}${opt("wait", "На затвердженні", f.st)}${opt("rej", "Відхилені", f.st)}${opt("void", "Анульовані", f.st)}</select></label>
      <label class="f"><span>Відділ</span><select class="i" data-pf="dept">${opt("", "Усі доступні", f.dept)}${depts.map((k) => opt(k, D[k].n, f.dept)).join("")}</select></label>
      <label class="f"><span>Затримано з</span><input class="i" type="date" data-pf="from" value="${esc(f.from)}"></label>
      <label class="f"><span>по</span><input class="i" type="date" data-pf="to" value="${esc(f.to)}"></label>
      <button class="btn sm" data-a="protarcreset">Скинути</button></div><div id="prot-arc">${arcList()}</div>`;
}

/* ---------- форма ---------- */
const teamHtml = () => { const x = st.edit.data;
  return st.meta.people.filter((p) => x.team.includes(p.sid)).map((p) => { const n = pts(st.edit, p.sid !== x.initiator); return `<li><div><b>${esc(p.name)}</b><span>${esc(p.rankName)}, № ${p.sid}</span></div>
    <label class="chk"><input type="checkbox" data-init="${p.sid}" ${p.sid === x.initiator ? "checked" : ""}> Ініціатор затримання</label>${n === undefined ? "" : `<span class="ar-p">+${n} б.</span>`}
    <button type="button" class="btn sm" data-a="protteamdel" data-sid="${p.sid}" aria-label="Прибрати: ${esc(p.name)}">Прибрати</button></li>`; }).join(""); };
const itemsHtml = () => st.edit.data.items.map((i, n) => `<div class="fin-item"><input class="i" data-pi="${n}" data-k="name" value="${esc(i.name)}" placeholder="Предмет, ознаки, номер зброї" aria-label="Предмет ${n + 1}">
  <input class="i" data-pi="${n}" data-k="qty" value="${esc(i.qty)}" placeholder="Кількість" aria-label="Кількість ${n + 1}"><button class="btn sm" type="button" data-a="protitemdel" data-n="${n}" aria-label="Прибрати предмет ${n + 1}">✕</button></div>`).join("");
const upHtml = (k, l) => { const v = st.edit.data[k];
  return `<label class="pz-up"><div class="pz-shot">${v ? imgTag(v) : FACE}</div><span>${v ? "Замінити" : "Додати"}: ${l.toLowerCase()}</span><input type="file" accept="image/png,image/jpeg,image/webp" data-shot="${k}"></label>
    ${v ? `<button type="button" class="btn sm" data-a="protshotdel" data-k="${k}">Прибрати</button>` : ""}`; };
const checkHtml = (x) => { const m = missing(x), all = 5 + (x.basis === "warrant") + (x.force !== "none");
  return `<h3>${m.length ? `Залишилося заповнити: ${m.length}` : "Можна підписувати"}</h3><div class="pz-bar"><i style="width:${Math.round(100 * Math.max(0, all - m.length) / all)}%"></i></div>
    ${m.map(([k, t]) => `<button type="button" data-a="protgo" data-k="${k}">${t}</button>`).join("")}`; };
const hintsHtml = (x) => hints(x).map(([k, t]) => `<p class="note ${k === "warn" ? "warn" : ""}">${esc(t)}</p>`).join("");
const meAuthor = () => { const m = S.ME().me; return { name: m.name, rankName: m.rankName, sid: m.sid, deptName: (S.META().depts[m.dept] || {}).n || m.deptName }; };
const draftDoc = () => ({ ...st.edit, status: "draft", teamUsers: st.meta.people.filter((q) => st.edit.data.team.includes(q.sid)) });

const teamNote = () => pts(st.edit, true) === undefined ? "" : `Ініціатору +${pts(st.edit)} б., решті по +${pts(st.edit, true)} б. після затвердження`;
// чи заповнено щось у «Додатково» — тоді блок одразу відкритий
const hasMore = (x) => { const d = fresh(); return ["photoSide", "whoMore", "whoGov", "force", "rightsAt", "call", "lawyer", "prosecutor", "handover", "videoAt", "decision", "remarks"].some((k) => x[k] !== d[k]) || +x.term || +x.fine || x.items.some((i) => i.name); };
function editView() {
  const e = st.edit, x = e.data, M = st.meta, me = S.ME().me;
  const opt = (o, v) => Object.entries(o).map(([k, l]) => `<option value="${k}" ${v === k ? "selected" : ""}>${esc(l)}</option>`).join("");
  const f = (k, l, attr = "", cls = "") => `<label class="f ${cls}"><span>${l}</span><input class="i" data-px="${k}" value="${esc(x[k] || "")}" ${attr}></label>`;
  const chk = (k, l) => `<label class="chk"><input type="checkbox" data-px="${k}" ${x[k] ? "checked" : ""}> ${l}</label>`;
  const card = (t, body, note = "") => `<section class="card"><header><h3>${t}</h3>${note ? `<span class="muted small">${note}</span>` : ""}</header><div class="form-grid">${body}</div></section>`;
  return `<div class="kd-bar"><button class="btn" data-a="protback">← До протоколів</button><span class="sp"></span>
      <button class="btn" data-a="protsave">Зберегти чернетку</button><button class="btn gold" data-a="protsave" data-sign="1">Підписати й подати</button></div>
    <div class="pz-edit"><form class="pz-form" onsubmit="return false">
      ${card("Затриманий", `<div class="wide pz-ups"><div id="up-photo">${upHtml("photo", "Анфас")}</div>
          <div class="pz-ups-f">${f("who", "Ім'я та прізвище")}${f("whoId", "ID або паспорт")}</div></div>`)}
      ${card("Затримання", `<label class="f"><span>Дата і час</span><input class="i" type="datetime-local" data-px="when" value="${local(x.when)}"></label>
        ${f("place", "Місце затримання", 'placeholder="Vinewood Blvd, біля АЗС"')}
        <label class="f wide"><span>Статті КК, через кому</span><input class="i mono" data-px="arts" value="${esc((x.arts || []).join(", "))}" placeholder="263, 342"></label>
        <label class="f"><span>Підстава, ст. 14 ПК</span><select class="i" data-px="basis">${opt(M.basis, x.basis)}</select></label>
        ${f("warrant", "Номер ОРД-АРЕШТ", x.basis === "warrant" ? "" : "disabled")}
        <label class="f wide"><span>Коротко, що сталося (за бажанням)</span><textarea class="i" data-px="desc">${esc(x.desc)}</textarea></label>
        <div class="wide">${chk("rights", "Права роз'яснено (Міранда)")}</div>`)}
      ${card("Хто затримував", `<label class="f wide"><span>Додати напарника</span><select class="i" id="prot-team-sel"><option value="">Оберіть співробітника</option>
          ${M.people.filter((p) => p.sid !== me.sid).map((p) => `<option value="${p.sid}">${esc(p.name)} · ${esc(p.rankName)} · ${p.sid}</option>`).join("")}</select></label>
        <ul class="wide pz-team" id="prot-team">${teamHtml()}</ul>
        <p class="wide muted small" style="margin:0">Позначте того, хто безпосередньо посадив людину в ІТТ. Якщо нікого не позначено, ініціатор — ви.</p>`, `<span id="prot-pts">${teamNote()}</span>`)}
      ${card("Докази", `${f("video", "Посилання на відео", 'placeholder="https://…"', "wide")}
        <label class="f wide"><span>Або скріни, відео, PDF, до 5 файлів${(x.files || []).length ? `. Уже додано: ${x.files.length}` : ""}</span><input class="i" id="prot-files" type="file" multiple accept="image/*,video/mp4,application/pdf"></label>${S.tagSelect('id="prot-tag"', st.tag || "")}`)}
      <details class="card pz-more" ${hasMore(x) ? "open" : ""}><summary>Додатково, за потреби <span class="muted small">сила, вилучене, адвокат, строк і штраф</span></summary><div class="form-grid">
        <div class="wide pz-ups"><div id="up-photoSide">${upHtml("photoSide", "Профіль")}</div>
          <div class="pz-ups-f">${f("whoMore", "Прикмети, організація")}${chk("whoGov", "Співробітник державного органу або силовик")}</div></div>
        <label class="f"><span>Сила та спецзасоби</span><select class="i" data-px="force">${opt(M.force, x.force)}</select></label>
        ${f("forceWhy", "Чому застосували", x.force === "none" ? "disabled" : "")}
        <div class="wide pz-chk">${chk("call", "Надано дзвінок, до 3 хв")}${chk("lawyer", "Викликано адвоката")}${chk("prosecutor", "Викликано прокурора або ДБР")}</div>
        ${f("rightsAt", "О котрій роз'яснено права", 'placeholder="14:05"')}${f("prosecutorName", "Ім'я прокурора", x.prosecutor ? "" : "disabled")}
        <div class="wide fin-items" id="prot-items">${itemsHtml()}</div><div class="wide"><button class="btn sm" type="button" data-a="protitemadd">Додати вилучений предмет</button></div>
        ${f("handover", "Кому і коли передано вилучене", 'placeholder="Кімната речових доказів, 14:30"')}${f("videoAt", "Таймкод відео", 'placeholder="02:15–07:40"')}
        <label class="f wide"><span>Рішення</span><select class="i" data-px="decision">${opt(M.decision, x.decision)}</select></label>
        ${f("term", "Строк, років", `type="number" min="0" ${x.decision === "short" ? "" : "disabled"}`)}${f("fine", "Штраф, $", 'type="number" min="0"')}
        <label class="f wide"><span>Зауваження затриманого чи учасників</span><textarea class="i" data-px="remarks">${esc(x.remarks)}</textarea></label></div></details>
    </form>
    <aside class="pz-side"><div class="card pz-check" id="prot-check" aria-live="polite">${checkHtml(x)}</div><div id="prot-hints">${hintsHtml(x)}</div>
      <div class="pz-prev" id="prot-prev">${blank(draftDoc(), meAuthor())}</div></aside></div>`;
}

/* ---------- сторінка протоколу ---------- */
async function docView(id) {
  const [p] = await Promise.all([call(`/api/protocols/${id}`), st.meta || load()]);
  st.doc = p;
  const my = p.author === S.ME().me.sid, R = st.meta.rights, x = p.data;
  const act = (a, l, cls = "") => `<button class="btn ${cls}" data-a="protx" data-x="${a}">${l}</button>`;
  const W = { create: "Створено чернетку", sign: "Підписано й подано на затвердження", recall: "Відкликано автором", ok: "Затверджено", rej: "Відхилено", report: "Звіт подано повторно", void: "Анульовано", restore: "Відновлено", delete: "Видалено" };
  const late = !(p.status === "signed" && p.act_id) && x.when < p.signed - 7 * 864e5;
  const credit = !["wait", "signed"].includes(p.status) ? "" : `<div class="pz-pts"><b>${late ? "Без балів: подано пізніше ніж за 7 діб" : p.status === "wait" ? "Бали після затвердження" : { wait: "Звіт чекає підтвердження", ok: "Бали зараховано" }[p.actStatus] || "Балів немає"}</b>
      ${!late && (p.status === "wait" || ["wait", "ok"].includes(p.actStatus)) && pts(p, true) !== undefined ? `<ul>${[p.authorUser || { sid: p.author, name: "Автор" }, ...p.teamUsers].map((t) => `<li>${esc(t.name)}${leads(p, t.sid) ? ", ініціатор" : ""}<span class="ar-p">+${pts(p, !leads(p, t.sid))} б.</span></li>`).join("")}</ul>` : ""}
      ${p.status === "signed" && p.act_id && p.actStatus && p.actStatus !== "deleted" && (my || S.ME().me.rank >= 8) ? `<button class="btn sm" data-a="actopen" data-id="${p.act_id}">Відкрити звіт</button>` : ""}</div>`;
  return `<div class="kd-bar"><button class="btn" data-a="protback">← До протоколів</button><span class="sp"></span>
      ${p.status === "draft" ? (my ? '<button class="btn" data-a="protedit">Редагувати</button><button class="btn gold" data-a="protsign">Підписати й подати</button>' : "")
        : `${p.canDecide ? decideBtns(p.id) : ""}${my && p.status === "rej" ? '<button class="btn gold" data-a="protedit">Виправити й подати знову</button>' : ""}${my && p.status === "wait" ? act("recall", "Відкликати") : ""}<button class="btn" data-a="protpdf">PDF</button><button class="btn" data-a="protpng">PNG</button>${S.docImgBtn("pz", p.id)}`}
      ${p.status === "void" && (R.chief || R.vvb) ? act("restore", "Відновити", "ok") : ""}</div>
    <div class="act-page"><div class="kd-wrap">${blank(p)}</div>
    <aside class="card act-trail">${p.rejNote ? `<div class="rej-note"><b>Причина відмови:</b> ${esc(p.rejNote)}</div>` : ""}${credit}<header><h3>Рух документа</h3></header><div class="aud">${p.history.slice().reverse().map((h) => `<div class="aud-it k-${["void", "delete", "rej"].includes(h.action) ? "down" : "in"}"><i></i>
      <div class="aud-when"><b>${new Date(h.t).toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit" })}</b><span>${new Date(h.t).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}</span></div>
      <div class="aud-body"><div class="aud-act">${W[h.action] || h.action}</div><div class="aud-who"><b>${esc(h.name)}</b>, ${esc(h.rank || "")}${h.note && !["sign", "report", "ok"].includes(h.action) ? `: «${esc(h.note)}»` : ""}</div></div></div>`).join("")}</div>
      ${(p.status === "signed" && (my || R.chief || R.vvb || S.ME().me.rank >= 11)) || (my && ["draft", "rej"].includes(p.status)) || R.chief ? `<div class="act-del acts">
        ${p.status === "signed" && (my || R.chief || R.vvb || S.ME().me.rank >= 11) ? act("void", "Анулювати", "sm bad") : ""}${(my && ["draft", "rej"].includes(p.status)) || R.chief ? act("delete", "Видалити", "sm bad") : ""}</div>` : ""}</aside></div>`;
}

S.protView = async (t) => {
  if (st.edit) { if (!st.meta) await load(); return editView(); }
  return st.id ? docView(st.id) : t === "protarc" ? arcView() : t === "protrev" ? revView() : mineView();
};

/* ---------- редактор: живий бланк, підказки, контроль заповнення ---------- */
const $id = (id) => document.getElementById(id);
const read = () => {
  const x = st.edit.data;
  document.querySelectorAll("[data-px]").forEach((el) => {
    const k = el.dataset.px;
    x[k] = el.type === "checkbox" ? el.checked : k === "when" ? (el.value ? KYIV.parse(el.value) || Date.now() : Date.now())
      : k === "arts" ? el.value.split(/[,;\s]+/).map((s) => s.replace(/^ст\.?/i, "").trim()).filter(Boolean) : el.value;
  });
  document.querySelectorAll("[data-pi]").forEach((el) => { x.items[+el.dataset.pi][el.dataset.k] = el.value; });
};
const preview = () => {
  const x = st.edit.data;
  if (!$id("prot-prev")) return;
  $id("prot-prev").innerHTML = blank(draftDoc(), meAuthor());
  $id("prot-hints").innerHTML = hintsHtml(x);
  $id("prot-check").innerHTML = checkHtml(x);
  const dis = (k, on) => { document.querySelector(`[data-px="${k}"]`).disabled = !on; };
  dis("warrant", x.basis === "warrant"); dis("forceWhy", x.force !== "none"); dis("prosecutorName", x.prosecutor); dis("term", x.decision === "short");
};
// зміна поза полями вводу (напарники, предмети, фото): перемалювати лише свій блок, введене лишається на місці
const patch = (id, html) => { $id(id).innerHTML = html(); preview(); S.setDirty(true); };
const onEdit = (e) => {
  if (!st.edit) return;
  const d = e.target.dataset;
  if (d.px || d.pi) { read(); if (d.px === "basis") { $id("prot-team").innerHTML = teamHtml(); $id("prot-pts").innerHTML = teamNote(); } preview(); }
  else if (e.target.id === "prot-files") preview();
};
document.addEventListener("input", onEdit);
document.addEventListener("change", (e) => {
  onEdit(e);
  const d = e.target.dataset, f = e.target.files && e.target.files[0];
  if (d.shot && st.edit && f) {
    if (!/^image\/(png|jpeg|webp)$/.test(f.type)) return toast("Лише фото: PNG, JPG або WEBP", 1);
    const key = `local${Object.keys(st.shots).length}`;  // справжній номер файлу з'явиться після збереження
    st.shots[key] = { url: URL.createObjectURL(f), file: f };
    st.edit.data[d.shot] = key;
    patch(`up-${d.shot}`, () => upHtml(d.shot, Object.fromEntries(SHOTS)[d.shot]));
  }
  if (e.target.id === "prot-team-sel" && st.edit && e.target.value) {
    const v = +e.target.value, x = st.edit.data;
    e.target.value = "";
    if (x.team.length >= 10) return toast("Не більше 10 напарників", 1);
    if (!x.team.includes(v)) x.team.push(v);
    patch("prot-team", teamHtml);
  }
  if (d.init && st.edit) {  // ініціатор один: нова галочка знімає попередню
    st.edit.data.initiator = e.target.checked ? +d.init : 0;
    patch("prot-team", teamHtml);
    document.querySelector(`[data-init="${d.init}"]`).focus();
  }
});
const onFilter = (e) => { const k = e.target.dataset.pf; if (k) { st.f[k] = e.target.value; $id("prot-arc").innerHTML = arcList(); } };
document.addEventListener("input", onFilter);

const run = async (b, fn) => { if (b) b.disabled = true; try { await fn(); } catch (e) { toast(e.message, 1); } if (b) b.disabled = false; };
const docName = () => `${st.doc.no}_Протокол_затримання_${st.doc.data.who || ""}`;
const NOF = { q: "", st: "", dept: "", from: "", to: "" };
const fresh = () => ({ when: Date.now(), place: "", team: [], initiator: 0, who: "", whoId: "", whoMore: "", whoGov: false, photo: "", photoSide: "", basis: "scene", warrant: "", arts: [], desc: "",
  force: "none", forceWhy: "", rights: true, rightsAt: "", call: false, lawyer: false, prosecutor: false, prosecutorName: "",
  items: [{ name: "", qty: "" }], handover: "", video: "", videoAt: "", files: [], decision: "short", term: 0, fine: 0, remarks: "" });
Object.assign(st, { f: { ...NOF }, shots: {} });

// бланк для паперу: фото вбудовуємо в сам документ, бо чужі адреси на картинку не малюються
async function printHtml(p) {
  let html = blank(p);
  for (const [k] of SHOTS) {
    const fid = p.data[k];
    if (!fid) continue;
    let src = "";
    try { src = await S.photoData(fid, 450, 570); } catch (e) { console.warn("Фото для бланка", e); }
    html = html.split(imgTag(fid)).join(src ? `<img src="${src}" alt="">` : FACE);
  }
  return html;
}
const protA4 = async (p) => S.a4(await printHtml(p), p.no || "", { bare: true });
async function protImage(id) {
  try { const p = await call(`/api/protocols/${id}`); return await S.docImage("pz", id, await protA4(p)); } catch (e) { console.warn(e); return false; }
}
S.docImageFns.pz = protImage;
// сайт оновлюється раніше за бота: старий бот не зберіг би ініціатора затримання
const botReady = async () => {
  if ((await load()).rights.initiator === undefined) throw new Error("Бот саме оновлюється. Не закривайте сторінку й спробуйте за кілька хвилин.");
};
const askSign = () => S.ask("Підписати протокол? Він піде на затвердження керівництву відділу. Поки його не розглянули, протокол можна відкликати й виправити.", "Підписати", { bad: false });
const sign = async (id) => {
  await call(`/api/protocols/${id}/sign`, { json: { tag: st.tag || "" } });
  toast("Протокол подано на затвердження");
  protImage(id);  // картинка для Discord малюється у фоні
};
Object.assign(S.actions, {
  protopen: (b) => { st.id = +b.dataset.id; st.edit = null; S.render(); scrollTo(0, 0); },
  protback: () => { if (st.edit) { st.id = st.edit.id || null; st.edit = null; } else st.id = null; S.render(); },
  protedit: () => { const p = st.doc; st.edit = { id: p.id, data: { ...fresh(), ...JSON.parse(JSON.stringify(p.data)) } }; if (!st.edit.data.items.length) st.edit.data.items.push({ name: "", qty: "" }); S.render(); scrollTo(0, 0); },
  protarcreset: () => { st.f = { ...NOF }; S.render(); },
  protgo: (b) => { const el = document.querySelector(`[data-px="${b.dataset.k}"]`), more = el.closest("details"); if (more) more.open = true; el.scrollIntoView({ block: "center" }); el.focus({ preventScroll: true }); },
  protteamdel: (b) => { st.edit.data.team = st.edit.data.team.filter((s) => s !== +b.dataset.sid); if (st.edit.data.initiator === +b.dataset.sid) st.edit.data.initiator = 0; patch("prot-team", teamHtml); },
  protitemadd: () => { read(); st.edit.data.items.push({ name: "", qty: "" }); patch("prot-items", itemsHtml); $id("prot-items").lastElementChild.querySelector("input").focus(); },
  protitemdel: (b) => { read(); st.edit.data.items.splice(+b.dataset.n, 1); patch("prot-items", itemsHtml); },
  protshotdel: (b) => { const k = b.dataset.k; st.edit.data[k] = ""; patch(`up-${k}`, () => upHtml(k, Object.fromEntries(SHOTS)[k])); },
  protsave: (b) => run(b, async () => {
    read();
    await botReady();
    const e = st.edit, x = e.data, f = $id("prot-files"), toSign = !!b.dataset.sign, m = missing(x);
    st.tag = ($id("prot-tag") || {}).value || "";
    if (toSign && m.length) { S.actions.protgo({ dataset: { k: m[0][0] } }); throw new Error(`Не заповнено: ${m.map((i) => i[1]).join("; ")}`); }
    if (toSign && !await askSign()) return;
    for (const [k] of SHOTS) {
      const s = st.shots[x[k]];
      if (s) x[k] = s.fid || (s.fid = (await S.uploadFiles({ files: [s.file] }))[0]);
    }
    if (f.files.length) { x.files = [...(x.files || []), ...(await S.uploadFiles(f))].slice(0, 10); f.value = ""; }
    const p = await call("/api/protocols", { json: { id: e.id, data: x } });
    st.edit = null; st.id = p.id;
    if (toSign) { try { await sign(p.id); } catch (err) { toast(err.message, 1); } } else toast("Чернетку збережено");
    await S.refreshMe(); S.render(); scrollTo(0, 0);
  }),
  protsign: (b) => run(b, async () => { await botReady(); if (await askSign()) { await sign(st.doc.id); await S.refreshMe(); S.render(); } }),
  protd: (b) => run(b, async () => {
    const id = +b.dataset.id, ok = b.dataset.d === "ok", body = {};
    if (!ok) { body.note = await S.ask("Чому відхиляєте протокол? Автор побачить причину на сайті й у Discord.", "Відхилити", { reason: true }); if (!body.note) return; }
    await call(`/api/protocols/${id}/${b.dataset.d}`, { json: body });
    toast(ok ? "Протокол затверджено" : "Протокол відхилено");
    protImage(id);
    await S.refreshMe(); S.render();
  }),
  protx: (b) => run(b, async () => {
    const x = b.dataset.x, body = {}, id = st.doc.id;
    if (x === "void") { body.note = await S.ask("Чому анулюєте протокол? Бали всіх учасників за нього буде знято.", "Анулювати", { reason: true }); if (!body.note) return; }
    if (x === "delete" && !await S.ask(["draft", "rej"].includes(st.doc.status) ? "Видалити цей протокол? Його ще не затверджено." : "Видалити протокол? Бали всіх учасників за нього буде знято.", "Видалити")) return;
    await call(`/api/protocols/${id}/${x}`, { json: body });
    toast({ recall: "Протокол відкликано, це знову чернетка", void: "Протокол анульовано", restore: "Протокол відновлено, він знову на затвердженні", delete: "Видалено" }[x]);
    if (x === "delete") st.id = null;
    else protImage(id);
    await S.refreshMe(); S.render();
  }),
  protpdf: (b) => run(b, async () => S.pdfA4(b, await protA4(st.doc), docName())),
  protpng: (b) => run(b, async () => S.pngBtn(b, await printHtml(st.doc), docName())),
});
S.onNav.push(() => { st.id = st.edit = null; });
// адреса: #/act/prot · #/act/protrev · #/act/protarc · #/act/prot/12 · #/act/prot/12/edit · #/act/prot/new
const isId = (x) => /^\d+$/.test(x || "");
S.protRoute = {
  get: () => st.edit ? [st.edit.id || "new", st.edit.id ? "edit" : null] : st.id ? [st.id] : [],
  set: (p) => { st.id = isId(p[0]) ? +p[0] : null; st.edit = p[0] === "new" ? { data: fresh() } : null; },
};
})();
