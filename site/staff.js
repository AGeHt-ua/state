/* «Склад і структура»: ланцюг командування з підрозділами, склад обраного підрозділу і таблиця особового складу. */
(() => {
const S = window.SOVA;
const { esc, call, fmtDT } = S;
const st = { list: false, unit: "", q: "", dept: "" };
let ALL = [], UNITS = [];
const DAY = 864e5;
const plural = (n, a, b, c) => n % 10 === 1 && n % 100 !== 11 ? a : n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14) ? b : c;
const people = (n) => `${n} ${plural(n, "особа", "особи", "осіб")}`;
const inRank = (p) => { const d = Math.max(0, Math.floor((Date.now() - p.since) / DAY)); return !p.since ? "—" : !d ? "менше доби" : `${d} ${plural(d, "доба", "доби", "діб")}`; };
const onLeave = (ps) => ps.filter((p) => p.status === "vacation").length;
const byRank = (ps, a, b) => ps.filter((p) => p.rank >= a && p.rank <= b);
const insignia = (p) => `<i class="st-ins" aria-hidden="true">${p.rank}</i>`;

function load(all) {
  ALL = all.filter((p) => p.dept !== "prosecutor");
  const D = S.META().depts;
  // начальник двох відділів входить до складу обох
  const inDept = (k) => ALL.filter((p) => p.rank < 13 && (p.dept === k || (p.rank >= 11 && p.depts.includes(k))));
  UNITS = S.META().opsDepts.map((k) => ({ k, ps: inDept(k) }));
  const vk = UNITS.find((u) => u.k === "vkpp");
  // Академію очолює керівництво ВКПП: показуємо його, але до курсантів не рахуємо
  UNITS.push({ k: "academy", ps: ALL.filter((p) => p.dept === "academy"), heads: byRank(vk ? vk.ps : [], 11, 12) });
  const press = ALL.filter((p) => p.press || p.dept === "press");
  if (press.length) UNITS.push({ k: "press", ps: press, free: true });
  UNITS.forEach((u) => { u.d = D[u.k]; u.heads = u.free ? [] : u.heads || byRank(u.ps, 11, 12); u.head = u.heads.find((p) => p.rank === 12); });
}

/* ---------- ланцюг командування ---------- */
const plate = (role, p) => `<div class="st-plate${p ? "" : " vacant"}${p && p.sid === S.ME().me.sid ? " mine" : ""}">${p ? insignia(p) : '<i class="st-ins" aria-hidden="true">?</i>'}
  <div><span>${role}</span><b>${p ? esc(p.name) : "Вакантно"}</b>${p && p.status === "vacation" ? "<small>у відпустці</small>" : ""}</div></div>`;
// силует підрозділу: стовпчик — людина, висота — звання, порожній — у відпустці
const profile = (ps) => `<span class="st-prof" aria-hidden="true">${ps.map((p) => `<i class="${p.status === "vacation" ? "off" : ""}${p.sid === S.ME().me.sid ? " mine" : ""}" style="--r:${p.rank}"></i>`).join("")}</span>`;
function tile(u) {
  const off = onLeave(u.ps);
  return `<button class="st-unit" style="--c:${u.d.color}" data-a="stunit" data-v="${u.k}" aria-pressed="${!st.q && u === cur()}">
    <b>${esc(u.d.s)}</b><span class="st-n">${people(u.ps.length)}${off ? `, ${off} у відпустці` : ""}</span>
    <span class="st-hd${u.head || u.free ? "" : " vacant"}">${u.free ? "Позаштатна служба" : u.head ? esc(u.head.name) : "Начальника немає"}</span>${profile(u.ps)}</button>`;
}
function chain() {
  const of = (r) => ALL.filter((p) => p.rank === r), D = S.META().depts, mgmt = of(13);
  // підрозділи з тими самими начальниками управління — одна гілка; без куратора — напряму Голові
  const br = new Map();
  UNITS.forEach((u) => {
    const key = u.k === "academy" ? "vkpp" : u.k, bosses = mgmt.filter((p) => p.depts.includes(key)), id = bosses.map((p) => p.sid).join();
    if (!br.has(id)) br.set(id, { bosses, units: [] });
    br.get(id).units.push(u);
  });
  const free = mgmt.filter((p) => !p.depts.length);
  const branches = [...br.values()].sort((a, b) => b.bosses.length - a.bosses.length);
  const dep = of(14);
  return `<section class="st-chain" aria-label="Ланцюг командування">
    <div class="st-top">${(of(15).length ? of(15) : [null]).map((p) => plate("Голова СБУ", p)).join("")}</div>
    <div class="st-top st-dep">${(dep.length ? dep : [null]).map((p) => plate("Заступник Голови", p)).join("")}${free.map((p) => plate("Начальник управління", p)).join("")}</div>
    <div class="st-brs${branches.length > 1 && branches.length < 4 ? " rail" : ""}">${branches.map((b) => `<div class="st-br">
      ${b.bosses.length ? b.bosses.map((p) => plate(`Управління ${p.depts.map((k) => esc(D[k].s)).join(", ")}`, p)).join("") : '<div class="st-direct">Підпорядковані Голові та заступнику</div>'}
      <div class="st-units">${b.units.map(tile).join("")}</div></div>`).join("")}</div>
  </section>`;
}

/* ---------- склад підрозділу ---------- */
const cur = () => UNITS.find((u) => u.k === st.unit) || UNITS.find((u) => u.k === S.ME().me.dept) || UNITS[0];
const card = (p, unit) => `<li class="st-p${p.status === "vacation" ? " off" : ""}${p.sid === S.ME().me.sid ? " mine" : ""}" style="--c:${(S.META().depts[p.dept] || {}).color || "var(--gold)"}">${insignia(p)}
  <div><b>${esc(p.name)}</b><span>${esc(p.rankName)}${unit ? `, ${esc((S.META().depts[p.dept] || {}).s || "")}` : ""}</span>
    <small>№${p.sid}, на званні ${inRank(p)}</small></div>
  ${p.sid === S.ME().me.sid ? '<em class="you">Ви</em>' : p.status === "vacation" ? "<em>Відпустка</em>" : p.press ? '<em class="pr">Прес</em>' : ""}</li>`;
const group = (title, ps, note = "", unit) => ps.length ? `<section class="st-g"><h4>${title} <span>${ps.length}</span></h4>${note ? `<p>${note}</p>` : ""}<ul>${ps.map((p) => card(p, unit)).join("")}</ul></section>` : "";
function pane() {
  const q = st.q.trim().toLowerCase();
  if (q) {
    const hit = ALL.filter((p) => q.split(/\s+/).every((w) => `${p.name} ${p.sid} ${p.rankName} ${(S.META().depts[p.dept] || {}).s || ""}`.toLowerCase().includes(w)));
    return `<header class="st-ph"><div><h3>Пошук по всій Службі</h3><p>Знайдено: ${people(hit.length)}</p></div></header>${group("Збіги", hit, "", true) || '<div class="empty">Нікого не знайдено. Перевірте ім\'я, номер жетона або звання.</div>'}`;
  }
  const u = cur(), ps = u.ps, off = onLeave(ps), dep = u.heads.find((p) => p.rank === 11);
  const boss = u.free ? "Усі, хто має роль прес-секретаря" : `Начальник: ${u.head ? esc(u.head.name) : '<i>вакантно</i>'}. Заступник: ${dep ? esc(dep.name) : "<i>вакантно</i>"}`;
  const body = u.free ? group("Прес-секретарі", ps, "", true)
    : u.k === "academy" ? group("Керівництво Академії", u.heads, "Академію очолює керівництво ВКПП.") + group("Старший склад", byRank(ps, 5, 12)) + group("Випускники", byRank(ps, 4, 4), "Чекають розподілу до підрозділу.") + group("Новобранці", byRank(ps, 0, 3))
    : group("Керівництво", u.heads) + group(u.k === "vkpp" ? "Викладачі, керівники груп і секторів" : "Керівники груп, секторів та інструктори", byRank(ps, 8, 10))
      + group("Оперативний склад", byRank(ps, 5, 7)) + group("Старші агенти", byRank(ps, 4, 4), "Випускники Академії.")
      + group("Звання 1–3 у відділі", byRank(ps, 0, 3), "За структурою вони мають навчатися в Академії.");
  return `<header class="st-ph" style="--c:${u.d.color}"><span class="st-abbr">${esc(u.d.s)}</span><div><h3 id="st-h" tabindex="-1">${esc(u.d.n)}</h3><p>${boss}</p></div>
      <p class="st-sum"><b>${ps.length - off}</b> у строю${off ? `, <b>${off}</b> у відпустці` : ""}</p>
      ${(S.ME().control || []).includes(u.k) ? `<a class="btn sm" href="#/dept/${u.k}">Статистика</a>` : ""}</header>
    ${body || '<div class="empty">У підрозділі ще нікого немає.</div>'}`;
}

async function tree() {
  load(await call("/api/structure"));
  const off = onLeave(ALL), vac = [...(ALL.some((p) => p.rank === 15) ? [] : ["Голова СБУ"]), ...(ALL.some((p) => p.rank === 14) ? [] : ["заступник Голови"]),
    ...UNITS.filter((u) => !u.head && !u.free && u.k !== "academy").map((u) => `начальник ${u.d.s}`)];
  return `<div class="st"><div class="st-bar"><p><b>${ALL.length}</b> у Службі</p><p><b>${ALL.length - off}</b> у строю</p><p><b>${off}</b> у відпустці</p>
      <p class="${vac.length ? "bad" : ""}">${vac.length ? `Вакантні посади: ${esc(vac.join(", "))}` : "Усі начальники на місцях"}</p>
      <input class="i" type="search" id="st-q" value="${esc(st.q)}" placeholder="Знайти: ім'я, жетон, звання" aria-label="Знайти співробітника" autocomplete="off"></div>
    ${chain()}
    <p class="st-key">${profile([{ rank: 12 }, { rank: 7 }, { rank: 3 }])} Стовпчик — одна людина, що вищий, то старше звання. ${profile([{ rank: 7, status: "vacation" }])} У відпустці. ${profile([{ rank: 7, sid: S.ME().me.sid }])} Ви. Дані оновлюються з ролей Discord.</p>
    <section class="st-pane" id="st-pane" aria-label="Склад підрозділу">${pane()}</section></div>`;
}

/* ---------- таблиця ---------- */
async function table() {
  const all = await call("/api/staff"), D = S.META().depts, ks = [...new Set(all.map((p) => p.dept))].filter((k) => D[k]);
  if (!ks.includes(st.dept)) st.dept = "";
  const list = all.filter((p) => !st.dept || p.dept === st.dept), max = Math.max(1, ...all.map((p) => p.points));
  const chips = ks.length > 1 ? `<div class="st-fl" role="group" aria-label="Підрозділ">${[["", "Усі", all.length], ...ks.map((k) => [k, D[k].s, all.filter((p) => p.dept === k).length])]
    .map(([k, l, n]) => `<button style="--c:${k ? D[k].color : "var(--gold)"}" data-a="stdept" data-v="${k}" aria-pressed="${k === st.dept}">${esc(l)} <span>${n}</span></button>`).join("")}</div>`
    : `<p class="note">Особовий склад вашого відділу: ${esc(S.ME().me.deptName)}.</p>`;
  return `${chips}<div class="card"><div class="tbl-wrap"><table class="t st-t"><thead><tr><th>Співробітник</th><th>Звання</th><th>Відділ</th><th>На званні</th><th class="r">Бали тижня</th><th>Статус</th></tr></thead><tbody>
    ${list.map((p) => { const d = D[p.dept] || {}; return `<tr style="--c:${d.color || "var(--gold)"}"><td><div class="st-who">${insignia(p)}<div><b>${esc(p.name)}</b><span class="mono muted small">№${p.sid}</span></div></div></td><td>${esc(p.rankName)}</td>
      <td><span class="dtag" style="--c:${d.color || ""}">${esc(d.s || "—")}</span></td><td class="num" title="з ${fmtDT(p.since)}">${inRank(p)}</td>
      <td class="r"><span class="pts-bar"><i style="width:${Math.max(0, p.points) / max * 100}%"></i></span><span class="num mono">${p.points}</span></td>
      <td>${p.status === "vacation" ? '<span class="chip info">Відпустка</span>' : '<span class="chip ok">На службі</span>'}</td></tr>`; }).join("") || '<tr><td colspan="6" class="muted">Нікого немає.</td></tr>'}
    </tbody></table></div></div>`;
}

/* ---------- розділ ---------- */
S.views.staff = async () => {
  const can = S.ME().me.rank >= 8;  // таблицю з балами сервер віддає з 8-го звання
  if (!can) st.list = false;
  const head = can ? `<div class="tabs">${[["", "Штатна структура"], ["list", "Таблиця складу"]].map(([k, l]) => `<button class="tb ${st.list === !!k ? "on" : ""}" data-a="sttab" data-v="${k}"${st.list === !!k ? ' aria-current="page"' : ""}>${l}</button>`).join("")}</div>` : "";
  return head + await (st.list ? table() : tree());
};
S.onNav.push(() => Object.assign(st, { list: false, unit: "", q: "", dept: "" }));
// адреса: #/staff · #/staff/orv (підрозділ) · #/staff/list · #/staff/list/orv
S.routes.staff = {
  get: () => st.list ? ["list", st.dept] : [st.unit],
  set: (p) => { st.list = p[0] === "list"; st.dept = st.list ? p[1] || "" : ""; st.unit = !st.list && p[0] !== "tree" ? p[0] || "" : ""; st.q = ""; },
};
const redraw = async (sel) => { await S.render(); if (document.activeElement === document.body) S.$(sel)?.focus({ preventScroll: true }); };
const paint = () => {
  S.$("#st-pane").innerHTML = pane();
  document.querySelectorAll(".st-unit").forEach((b) => b.setAttribute("aria-pressed", !st.q && b.dataset.v === cur().k));
};
Object.assign(S.actions, {
  sttab: (b) => { st.list = !!b.dataset.v; st.q = ""; redraw(`[data-a=sttab][data-v="${b.dataset.v}"]`); },
  stdept: (b) => { st.dept = b.dataset.v; redraw(`[data-a=stdept][data-v="${b.dataset.v}"]`); },
  stunit: (b) => {  // без перезавантаження: змінюється лише нижня частина
    st.unit = b.dataset.v; st.q = ""; S.$("#st-q").value = "";
    paint();
    S.syncPath();
    if (S.$("#st-pane").getBoundingClientRect().top > innerHeight * 0.6) S.$("#st-pane").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth" });
  },
});
document.addEventListener("input", (e) => { if (e.target.id === "st-q") { st.q = e.target.value; paint(); } });
})();
