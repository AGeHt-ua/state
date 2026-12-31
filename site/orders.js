/* Розділ «Накази»: спільний журнал (НП — щодо особового складу, НГ — накази Голови) і створення наказів з живим бланком.
   НП готують керівники відділів, ВКПП і керівництво, підписує Голова або Заступник;
   НГ бачать усі, крім адресованих окремим відділам: їх сервер віддає лише цим відділам і керівництву. */
(() => {
const S = window.SOVA;
const { esc, call, toast, fmtDT } = S;
const st = { f: {}, tab: "", sel: null, flt: "all", hit: false };
const no = (id) => `НП-${String(id).padStart(4, "0")}`;
const OPS = () => S.META().opsDepts;
// Типові управління: начальник управління веде два відділи (ролі обох видає бот)
const PAIRS = [["alpha", "atc"], ["orv", "deb"]];
const mgmt = (f) => [...new Set([f.m0, f.m1].filter((k) => OPS().includes(k)))];
const extras = (o) => (o.extras || String(o.extra || "").split(",")).filter((k) => S.META().depts[k]);
const dnames = (ks, key) => ks.map((k) => esc(S.META().depts[k][key])).join(", ");

const OT = { appoint: "Призначення на посаду", promo: "Присвоєння чергового звання", transfer: "Переведення до іншого відділу", dismiss: "Звільнення зі служби" };
const OT_TITLE = { appoint: "Про призначення на посаду", promo: "Про присвоєння чергового звання", transfer: "Про переведення", dismiss: "Про звільнення зі служби" };
const otype = (f) => OT[f.otype] ? f.otype : "appoint";
const SC = () => (S.ME().appoint || {}).scope || { all: true, depts: [], maxRank: 15 };
// кого людина може обрати: керівник відділу — свій відділ і молодших за званням
const allowed = (x) => SC().all || (SC().depts.includes(x.dept) && x.rank < SC().maxRank);
// звання за видом наказу: підвищення — наступне, переведення — те саме
function rankFor(f, p) {
  if (otype(f) === "promo") return p ? p.rank + 1 : 0;
  if (["transfer", "dismiss"].includes(otype(f))) return p ? p.rank : 0;
  return +f.rank || 0;
}

function deptFor(f, p) {
  if (["promo", "dismiss"].includes(otype(f))) return p ? p.dept : "";
  if (otype(f) === "transfer") return OPS().includes(f.dept) && (!p || f.dept !== p.dept) ? f.dept : OPS().find((k) => !p || k !== p.dept);
  const r = +f.rank || (p && p.rank) || 0;
  if (r >= 13) return "lead";
  if (r && r <= 4 && !OPS().includes(f.dept)) return "academy";
  return f.dept || (p && OPS().includes(p.dept) ? p.dept : OPS()[0]);
}

// підпис: Голова або Заступник Голови; посаду підписаного наказу віддає бот (signTitle)
const signer = (t) => `${t || "Голова"} Служби безпеки штату NG`;
const myTitle = () => S.ME().me.rank === 14 ? "Заступник Голови" : "Голова";
// правова підстава й підсумок для бланка; п. 5.2 Статуту — лише про призначення
const LAW = (ot) => `Керуючись Внутрішнім статутом Служби безпеки штату NG${ot === "dismiss" ? "" : " (р. V, п. 5.2)"},`;
const FIRE = "<b>звільнити зі служби</b> в Службі безпеки штату NG";
const SIGN_ASK = (ot) => ot === "dismiss" ? "Підписати наказ про звільнення? Бот одразу зніме з людини всі ролі й виключить її з Discord-сервера СБУ." : "Підписати наказ? Бот одразу змінить звання й ролі в Discord.";
const SIGN_OK = (ot) => ot === "dismiss" ? "Наказ підписано: ролі знято, людину виключено з Discord-сервера" : "Наказ підписано. Ролі в Discord перевірено — збігаються з наказом";
function blank(staff) {
  const f = st.f, me = S.ME().me, D = S.META().depts, R = S.META().ranks;
  const p = staff.find((x) => String(x.sid) === String(f.sid));
  const r = rankFor(f, p), d = deptFor(f, p), ot = otype(f);
  const what = ot === "dismiss" ? FIRE : ot === "promo" ? `присвоїти чергове звання <b>${r && R[r - 1] ? esc(R[r - 1].n.toLowerCase()) : "________"}</b>`
    : ot === "transfer" ? `перевести до <b>${d && D[d] ? esc(D[d].n) : "________"}</b> зі збереженням звання`
    : `призначити на посаду <b>${r ? esc(R[r - 1].n.toLowerCase()) : "________"}</b>${r === 13 && mgmt(f).length ? ` (${dnames(mgmt(f), "n")})` : d && D[d] && d !== "lead" ? ` (${esc(D[d].n)}${r === 12 && f.extra && f.extra !== d ? `, ${esc(D[f.extra].n)}` : ""})` : ""}`;
  return `<div class="blank ns-blank" id="ap-blank">
    <div class="blank-to">СЛУЖБА БЕЗПЕКИ ШТАТУ NG</div>
    <div class="blank-title">Н А К А З</div>
    <div style="text-align:center;margin:-8px 0 18px">№ НП-нов. · ${new Date().toLocaleDateString("uk-UA")} · ${OT_TITLE[ot]}</div>
    <p>${f.reason ? `${esc(f.reason)}. ` : ""}${LAW(ot)}</p>
    <p style="text-indent:0"><b>НАКАЗУЮ:</b> ${p ? `${esc(p.rankName.toLowerCase())} ${esc(p.name)}, жетон №${p.sid},` : "________________,"}
      ${what}.</p>
    <p style="text-indent:0">Відділу кадрів та підготовки персоналу внести зміни до особової справи.</p>
    <div class="blank-sign"><span>${signer(S.ME().appoint.sign && myTitle())}</span><span>${S.ME().appoint.sign ? `<span class="kf-sign">${esc(me.name)}</span>` : "__________ (підпис)"}</span></div>
    ${S.ME().appoint.sign ? "" : `<div class="small" style="margin-top:8px">Проєкт підготував: ${esc(me.rankName)} ${esc(me.name)}</div>`}
    <div class="blank-stamp">ЄІС «СОВА»</div>
  </div>`;
}

// бланк наказу з реєстру (для PDF)
function apDoc(o) {
  const D = S.META().depts;
  const signed = o.status === "active";
  return `<div class="blank ns-blank">
    <div class="blank-to">СЛУЖБА БЕЗПЕКИ ШТАТУ NG</div>
    <div class="blank-title">Н А К А З</div>
    <div style="text-align:center;margin:-8px 0 18px">№ ${no(o.id)} · ${fmtDT(o.signed || o.t)} · ${OT_TITLE[o.otype] || OT_TITLE.appoint}</div>
    <p>${o.reason ? `${esc(o.reason)}. ` : ""}${LAW(o.otype)}</p>
    <p style="text-indent:0"><b>НАКАЗУЮ:</b> ${esc((o.fromRank || "").toLowerCase())} ${esc(o.name)}, жетон №${o.sid},
      ${o.otype === "dismiss" ? FIRE : o.otype === "promo" ? `присвоїти чергове звання <b>${esc((o.toRank || "").toLowerCase())}</b>`
        : o.otype === "transfer" ? `перевести до <b>${esc((D[o.to_dept] || {}).n || "")}</b> зі збереженням звання`
        : `призначити на посаду <b>${esc((o.toRank || "").toLowerCase())}</b>${o.to_dept === "lead" ? (extras(o).length ? ` (${dnames(extras(o), "n")})` : "") : D[o.to_dept] ? ` (${[o.to_dept, ...extras(o)].map((k) => esc(D[k].n)).join(", ")})` : ""}`}.</p>
    ${(o.visas || []).length ? `<div class="small" style="margin-top:8px">Погоджено: ${o.visas.map((v) => esc(v.name)).join(", ")}</div>` : ""}
    <p style="text-indent:0">Відділу кадрів та підготовки персоналу внести зміни до особової справи.</p>
    <div class="blank-sign"><span>${signer(signed && o.signTitle)}</span><span>${signed && o.signedName ? `<span class="kf-sign">${esc(o.signedName)}${S.seal({ rank: 15, name: o.signedName })}</span>` : "__________ (підпис)"}</span></div>
    ${signed && o.by_sid === o.signed_by ? "" : `<div class="small" style="margin-top:8px">Проєкт підготував: ${esc(o.byName || "")}${o.status === "rejected" ? ` · ВІДХИЛЕНО${o.note ? ": " + esc(o.note) : ""}` : o.status === "draft" ? " · ПРОЄКТ, не підписано" : ""}</div>`}
    <div class="blank-stamp">ЄІС «СОВА»</div>
  </div>`;
}

// аркуш А4 наказу про призначення (PDF і картинка в Discord)
const apA4 = (o) => S.a4(apDoc(o), no(o.id), { noTo: true, date: fmtDT(o.signed || o.t), sub: "Наказ · " + (OT_TITLE[o.otype] || OT_TITLE.appoint).toLowerCase() });
// після створення чи підпису — свіжий бланк картинкою в картку наказу в Discord
async function apImage(id) {
  const list = await call("/api/orders").catch(() => []);
  const o = list.find((x) => x.id === id);
  return o ? S.docImage("np", id, apA4(o)) : false;
}
S.docImageFns.np = apImage;

/* ---------- накази Голови / Заступника (НГ-…): видають звання 14–15, адресат — усі, відділи або одна людина ---------- */
const fs = { title: "", body: "", to: "all", depts: [], sid: "" };
// старий бот не знає адресата й оголосив би закритий наказ усім — тоді вибору немає
const canTo = () => !!S.META().orderTo;
const TO = { all: ["Весь особовий склад", "Загальний канал, тег ролі СБУ"], depts: ["Окремі відділи", "Лише закриті канали цих відділів"], person: ["Одна особа", "Загальний канал, тег лише цієї людини"] };
const ngTo = () => { const p = (S.cache.apStaff || []).find((x) => String(x.sid) === String(fs.sid));
  return fs.to === "depts" ? fs.depts.map((k) => S.META().depts[k].s).join(", ") || "оберіть відділи" : fs.to === "person" ? (p ? `${p.name} · №${p.sid}` : "оберіть співробітника") : "Увесь особовий склад СБУ"; };
const ngNo = (id) => `НГ-${String(id).padStart(4, "0")}`;
const ngPaper = (o, draft) => `<article class="blank ng-doc">
    <div class="rap-no">${draft ? "НГ-нов." : ngNo(o.id)}</div>
    <div class="blank-to">СЛУЖБА БЕЗПЕКИ ШТАТУ NG</div>
    <div class="blank-title">Н А К А З</div>
    <div style="text-align:center;margin:-8px 0 16px">${draft ? new Date().toLocaleDateString("uk-UA") : fmtDT(o.t)}</div>
    <h3 class="ng-title">${esc(o.title || "Назва наказу")}</h3>
    <p class="ng-to">Кому: ${esc(draft ? ngTo() : o.toName || "Увесь особовий склад СБУ")}</p>
    <p class="ng-body">${esc(o.body || "Текст наказу…")}</p>
    <div class="blank-sign"><span>${signer(draft ? myTitle() : o.signTitle)}</span><span class="kf-sign">${esc(o.byName || S.ME().me.name)}${S.seal({ rank: 15, name: o.byName }, !draft)}</span></div>
    <div class="blank-stamp">ЄІС «СОВА»</div>
  </article>`;
const ngA4 = (o) => S.a4(ngPaper(o, false), ngNo(o.id), { noTo: true, date: fmtDT(o.t), sub: "Наказ Голови Служби безпеки" });

/* ---------- журнал: реєстр ліворуч, документ на столі праворуч ---------- */
const canHead = () => S.ME().me.rank >= 14;
const STAMP = { draft: "На погодженні", active: "Чинний", rejected: "Відхилено" };
const FL = [["all", "Усі", () => true], ["act", "Чекають на вас", (x) => x.o.canAct], ["draft", "На погодженні", (x) => x.status === "draft"],
  ["active", "Чинні", (x) => x.status === "active"], ["rejected", "Відхилені", (x) => x.status === "rejected"], ["ng", "Накази Голови", (x) => x.k === "ng"]];
const flt = () => (FL.find((f) => f[0] === st.flt) || FL[0]);
const isSel = (x) => !!st.sel && x.k === st.sel.k && x.id === st.sel.id;

async function loadAll() {
  const [np, ng] = await Promise.all([S.ME().appoint ? call("/api/orders") : [], call("/api/orders/free")]);
  S.cache.apList = Object.fromEntries(np.map((o) => [o.id, o]));
  S.cache.ngList = Object.fromEntries(ng.map((o) => [o.id, o]));
  const all = [...np.map((o) => ({ k: "np", id: o.id, no: no(o.id), status: o.status, o })), ...ng.map((o) => ({ k: "ng", id: o.id, no: ngNo(o.id), status: "active", o }))];
  const w = (x) => x.o.canAct ? 0 : x.status === "draft" ? 1 : 2;  // спершу ті, що чекають вашого рішення
  return (S.cache.orders = all.sort((a, b) => w(a) - w(b) || b.o.t - a.o.t));
}

// погон: номер звання в кольорі підрозділу
const rk = (n, name, dept, more = "") => { const d = S.META().depts[dept] || {};
  return `<div class="od-rk" style="--c:${d.color || "var(--gold)"}"><i aria-hidden="true">${n || "?"}</i><span><b>${esc(name || "—")}</b><small>${esc(d.s || "")}${more}</small></span></div>`; };
const move = (a, b) => `<div class="od-move">${a}<svg viewBox="0 0 24 24" role="img" aria-label="стає"><path d="M4 12h15M13 6l6 6-6 6"/></svg>${b}</div>`;
const moreDepts = (o) => { const x = extras(o); return !x.length ? "" : o.to_dept === "lead" ? ` (${dnames(x, "s")})` : x.map((k) => ` + ${esc(S.META().depts[k].s)}`).join(""); };

// маршрут погодження: проєкт → візи → підпис
function track(o) {
  const at = o.status === "active" ? o.route.length : Math.max(0, o.route.indexOf(o.stageName));
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const step = (cls, t, sub) => `<li class="${cls}"${cls === "cur" ? ' aria-current="step"' : ""}><i aria-hidden="true"></i><b>${esc(t)}</b>${sub ? `<span>${sub}</span>` : ""}</li>`;
  return `<ol class="od-track" aria-label="Маршрут погодження">${step("done", "Проєкт", `${esc(o.byName)}, ${fmtDT(o.t)}`)}${o.route.map((s, i) => {
    const v = (o.visas || [])[i], last = i === o.route.length - 1;
    if (i < at) return step("done", cap(s), last && o.signedName ? `${esc(o.signedName)}, ${fmtDT(o.signed)}` : v ? `${esc(v.name)}, ${fmtDT(v.t)}` : "");
    if (i > at) return step("", cap(s));
    return o.status === "rejected" ? step("bad", cap(s), `Відхилено: ${esc(o.signedName || "")}`) : step("cur", cap(s), o.canAct ? "Чекає вашого рішення" : "Зараз тут");
  }).join("")}</ol>`;
}

function npDesk(o) {
  const me = S.ME().me, sign = S.ME().appoint.sign;
  const main = o.canSign ? `<button class="btn gold" data-a="apsign" data-id="${o.id}">Підписати</button>` : o.canAct ? `<button class="btn gold" data-a="apok" data-id="${o.id}">Погодити</button>` : "";
  return { title: o.name, sub: o.otypeName || OT_TITLE.appoint, paper: apDoc(o),
    info: (o.otype === "dismiss" ? rk(o.from_rank, o.fromRank, o.from_dept) : move(rk(o.from_rank, o.fromRank, o.from_dept), rk(o.to_rank, o.toRank, o.to_dept, moreDepts(o)))) + track(o)
      + (o.status === "rejected" && o.note ? `<p class="note bad"><b>Відхилено:</b> ${esc(o.note)}</p>` : ""),
    acts: `${main}
      ${o.canAct ? `<button class="btn bad" data-a="apreject" data-id="${o.id}">Відхилити</button>` : ""}
      ${o.status === "rejected" && o.by_sid === me.sid ? `<button class="btn" data-a="apresub" data-id="${o.id}">↻ Подати знову</button>` : ""}
      <button class="btn" data-a="appdf" data-id="${o.id}">⬇ PDF</button>${S.docImgBtn("np", o.id)}
      ${o.status === "active" && sign ? `<button class="btn bad" data-a="apcancel" data-id="${o.id}">↩ Скасувати наказ</button>` : ""}
      ${o.status !== "active" && (sign || o.by_sid === me.sid) ? `<button class="btn" data-a="apdel" data-id="${o.id}">🗑 Видалити</button>` : ""}` };
}
const ngDesk = (o) => ({ title: o.title, sub: `${o.signTitle || "Голова"} СБУ ${o.byName}`, paper: ngPaper(o, false),
  info: o.to === "depts" ? `<p class="note">Для відділів: <b>${esc(o.toName)}</b>. Інші відділи цього наказу не бачать.</p>` : "",
  acts: `<button class="btn" data-a="ngpdf" data-id="${o.id}">⬇ PDF</button>${S.docImgBtn("ng", o.id)}
    ${o.by_sid === S.ME().me.sid || S.ME().me.rank === 15 ? `<button class="btn bad" data-a="ngdel" data-id="${o.id}">↩ Скасувати наказ</button>` : ""}` });

function desk(x) {
  const back = '<button class="btn sm od-back" data-a="odback">← До журналу</button>';
  if (!x) return st.sel ? `${back}<div class="empty">Наказ ${st.sel.k === "np" ? no(st.sel.id) : ngNo(st.sel.id)} скасовано, видалено або він вам недоступний. Оберіть інший у журналі.</div>` : '<div class="empty">Оберіть наказ у журналі.</div>';
  const d = x.k === "np" ? npDesk(x.o) : ngDesk(x.o), hit = st.hit;
  st.hit = false;
  return `${back}<header class="od-dh"><span class="od-no">${x.no}</span><h3 id="od-h" tabindex="-1">${esc(d.title)}</h3><p>${esc(d.sub)}</p></header>
    ${d.info}<div class="od-acts">${d.acts}</div>
    <div class="od-paper">${d.paper}<span class="od-stamp s-${x.status}${hit ? " hit" : ""}">${STAMP[x.status]}</span></div>`;
}

function row(x, on) {
  const o = x.o, D = S.META().depts, np = x.k === "np";
  // прихований текст — лише для пошуку: жетон, підстава, хто готував і підписував, текст наказу
  const find = np ? [o.sid, o.reason, o.note, o.byName, o.signedName, ...(o.visas || []).map((v) => v.name)] : [o.byName, o.toName, o.body];
  return `<article class="od-it s-${x.status}${o.canAct ? " act" : ""}"><button data-a="odopen" data-k="${x.k}" data-id="${x.id}"${on ? ' aria-current="true"' : ""}>
    <span class="od-no">${x.no}</span><span class="od-st">${o.canAct ? "Чекає на вас" : STAMP[x.status]}</span>
    <b>${esc(np ? o.name : o.title)}</b>
    <span class="od-sub">${np ? `${esc(o.fromRank)}, ${esc((D[o.from_dept] || {}).s || "")} → ${o.otype === "dismiss" ? "звільнення зі служби" : `${esc(o.toRank)}, ${esc((D[o.to_dept] || {}).s || "")}${moreDepts(o)}`}` : `${o.to === "depts" ? "Лише для: " : ""}${esc(o.toName || "Увесь особовий склад СБУ")}`}</span>
    <time>${fmtDT(o.t)}</time></button><span hidden>${esc(find.filter(Boolean).join(" "))}</span></article>`;
}

async function journal() {
  const all = await loadAll(), sel = st.sel && all.find(isSel);
  if (sel && !flt()[2](sel)) st.flt = "all";  // відкритий документ завжди видно в списку
  const f = flt(), rows = all.filter(f[2]), x = st.sel ? sel : rows[0];
  const filters = !S.ME().appoint ? "" : `<div class="od-fl" role="group" aria-label="Фільтр журналу">${FL.map(([k, l, fn]) => { const n = all.filter(fn).length;
    return `<button data-a="odf" data-v="${k}" aria-pressed="${k === f[0]}"${k === "act" && n ? ' class="hot"' : ""}><b>${n}</b><span>${l}</span></button>`; }).join("")}</div>`;
  return `${filters}<div class="od"><div class="od-in${st.sel ? " has-sel" : ""}">
    <section class="od-reg" aria-label="Журнал наказів">${rows.length ? `<div class="docs od-list">${rows.map((r) => row(r, r === x)).join("")}</div>`
      : `<div class="empty">${f[0] === "act" ? "Усе розглянуто: на вас нічого не чекає." : "Наказів ще немає."}</div>`}</section>
    <section class="od-desk" id="od-desk" aria-label="Документ">${desk(x)}</section></div></div>`;
}

/* ---------- новий наказ щодо особового складу ---------- */
const OT_HINT = { appoint: "Нове звання й підрозділ", promo: "Наступне звання, той самий підрозділ", transfer: "Інший відділ, те саме звання", dismiss: "Зняти всі ролі й виключити з Discord" };
async function npForm() {
  const [staff] = await Promise.all([S.cached("/api/structure"), S.loadTags()]);
  S.cache.apStaff = staff;
  const f = st.f, D = S.META().depts, R = S.META().ranks, me = S.ME().me;
  const p = staff.find((x) => String(x.sid) === String(f.sid));
  const ot = otype(f), r = rankFor(f, p), d = deptFor(f, p);
  const maxR = Math.min(14, SC().maxRank - 1);
  const more = ot !== "appoint" ? "" : moreDepts({ to_dept: d, extras: r === 13 ? mgmt(f) : r === 12 && f.extra && f.extra !== d ? [f.extra] : [] });
  return `<div class="grid2 rap-wrap"><form class="card" data-f="apsave">
      <header><h3>Наказ щодо особового складу</h3></header>
      <div class="od-kinds" role="group" aria-label="Вид наказу">${Object.entries(OT).map(([k, n]) => `<button type="button" data-a="odkind" data-v="${k}" aria-pressed="${ot === k}"><b>${n}</b><span>${OT_HINT[k]}</span></button>`).join("")}</div>
      ${SC().all ? "" : `<p class="note">Ви готуєте накази щодо співробітників ${esc(SC().depts.map((k) => (D[k] || {}).s || k).join(", "))}, молодших за вас; нове звання — нижче за ваше.</p>`}
      <div class="form-grid">
        <label class="f wide"><span>Співробітник</span><select class="i" data-ap="sid"><option value="">— оберіть —</option>${staff.filter((x) => x.sid !== me.sid && x.dept !== "prosecutor" && x.rank < 15 && allowed(x))
          .map((x) => `<option value="${x.sid}" ${String(x.sid) === String(f.sid) ? "selected" : ""}>${esc(x.name)} · ${esc(x.rankName)} · ${esc((D[x.dept] || {}).s || "")} · ${x.sid}</option>`).join("")}</select></label>
        ${ot === "dismiss" ? `<label class="f"><span>Звання</span><input class="i" value="${p ? esc(p.rankName) : "—"}" disabled></label>
          <label class="f"><span>Підрозділ</span><input class="i" value="${p ? esc((D[p.dept] || {}).n || "") : "—"}" disabled></label>`
        : ot === "promo" ? `<label class="f"><span>Нове звання</span><input class="i" value="${p && R[r - 1] ? `${r}. ${esc(R[r - 1].n)}` : "—"}" disabled></label>
          <label class="f"><span>Підрозділ</span><input class="i" value="${p ? esc((D[p.dept] || {}).n || "") : "—"}" disabled></label>`
        : ot === "transfer" ? `<label class="f"><span>Звання</span><input class="i" value="${p ? esc(p.rankName) : "—"}" disabled></label>
          <label class="f"><span>Куди переводиться</span><select class="i" data-ap="dept">${OPS().filter((k) => !p || k !== p.dept).map((k) => `<option value="${k}" ${d === k ? "selected" : ""}>${esc(D[k].n)}</option>`).join("")}</select></label>`
        : `<label class="f"><span>Нове звання</span><select class="i" data-ap="rank"><option value="">—</option>${R.slice(0, maxR).map((x, i) => `<option value="${i + 1}" ${r === i + 1 ? "selected" : ""}>${i + 1}. ${esc(x.n)}</option>`).join("")}</select></label>
        <label class="f"><span>Підрозділ</span>${r >= 13 ? '<input class="i" value="Керівництво СБУ" disabled>'
          : `<select class="i" data-ap="dept">${r && r <= 4 ? `<option value="academy" ${d === "academy" ? "selected" : ""}>Академія СБУ</option>` : ""}${OPS().filter((k) => SC().all || SC().depts.includes(k)).map((k) => `<option value="${k}" ${d === k ? "selected" : ""}>${esc(D[k].n)}</option>`).join("")}</select>`}</label>`}
        ${ot === "appoint" && r === 13 ? `<div class="f wide"><span>Відділи управління · бот видасть ролі саме цих відділів, інші ролі відділів зніме</span>
          <div class="ap-pairs">${PAIRS.map((pr) => `<button type="button" class="btn sm ${mgmt(f).join() === pr.join() ? "gold" : ""}" data-a="appair" data-v="${pr.join()}">${dnames(pr, "s").replace(", ", " + ")}</button>`).join("")}</div>
          <div class="ap-pairs">${["m0", "m1"].map((m, i) => `<select class="i" data-ap="${m}" aria-label="${i ? "Другий" : "Перший"} відділ управління"><option value="">— ${i ? "другий" : "перший"} відділ —</option>${OPS().map((k) => `<option value="${k}" ${f[m] === k ? "selected" : ""}>${esc(D[k].n)}</option>`).join("")}</select>`).join("")}</div></div>` : ""}
        ${ot === "appoint" && r === 12 ? `<label class="f wide"><span>Другий відділ (якщо начальник веде два, напр. ОРВ + ДЕБ)</span><select class="i" data-ap="extra"><option value="">— немає —</option>${OPS().filter((k) => k !== d).map((k) => `<option value="${k}" ${f.extra === k ? "selected" : ""}>${esc(D[k].n)}</option>`).join("")}</select></label>` : ""}
        <label class="f wide"><span>${ot === "dismiss" ? "Підстава для звільнення" : "Підстава (необов'язково)"}</span><input class="i" data-ap="reason" maxlength="800" value="${esc(f.reason || "")}" ${ot === "dismiss" ? 'required placeholder="напр. за систематичне невиконання службових обов\'язків"' : `placeholder="напр. за зразкове виконання службових обов'язків"`}></label>
        ${S.tagSelect('data-ap="tag"', f.tag || "")}
      </div>
      ${p && ot === "promo" && p.rank >= 12 ? '<p class="note warn">Керівні звання (від начальника управління) — через «Призначення на посаду».</p>' : ""}
      ${ot === "dismiss" ? '<p class="note warn">Після підпису бот одразу зніме з людини всі ролі й виключить її з Discord-сервера СБУ. Скасування наказу на сервер не повертає.</p>' : ""}
      ${p && r && r < p.rank ? '<p class="note warn">Нове звання нижче за поточне. Для пониження як стягнення краще використати «Дисципліну».</p>' : ""}
      <div class="acts">${S.ME().appoint.sign ? '<button class="btn" type="submit" data-sign="0">Зберегти як проєкт</button><button class="btn gold" type="submit" data-sign="1">Підписати наказ</button>'
        : '<button class="btn gold" type="submit" data-sign="0">Подати проєкт на підпис</button>'}</div>
      <details class="od-how"><summary>Як проєкт стає наказом</summary><p>При переведенні — віза начальника відділу, куди переводять; для ОРВ і ДЕБ (або відділів з вкладки «Управління») — начальник управління; далі підпис Голови СБУ або Заступника Голови СБУ. Після підпису бот змінить звання, відділ, ролі в Discord і нікнейм, а за наказом про звільнення — зніме всі ролі й виключить із сервера.</p></details></form>
    <section class="od-desk" aria-label="Попередній перегляд наказу">${p && ot === "dismiss" ? rk(p.rank, p.rankName, p.dept) : p && r ? move(rk(p.rank, p.rankName, p.dept), rk(r, (R[r - 1] || {}).n, d, more)) : ""}<div class="od-paper">${blank(staff)}</div></section></div>`;
}

/* ---------- новий наказ Голови ---------- */
async function ngForm() {
  const staff = S.cache.apStaff = await S.cached("/api/structure"), D = S.META().depts;
  return `<div class="grid2 rap-wrap"><form class="card" data-f="ngsave"><header><h3>Новий наказ Голови СБУ</h3></header>
      ${canTo() ? `<div class="od-kinds" role="group" aria-label="Кому адресовано наказ">${Object.entries(TO).map(([k, [n, h]]) => `<button type="button" data-a="ngto" data-v="${k}" aria-pressed="${fs.to === k}"><b>${n}</b><span>${h}</span></button>`).join("")}</div>` : '<p class="note">Вибір відділів або особи з\'явиться після оновлення бота. Зараз наказ буде оголошено всьому особовому складу.</p>'}
      ${fs.to === "depts" ? `<div class="od-depts" role="group" aria-label="Відділи">${OPS().map((k) => `<button type="button" style="--c:${D[k].color}" data-a="ngdept" data-v="${k}" aria-pressed="${fs.depts.includes(k)}">${esc(D[k].s)}</button>`).join("")}</div>
      <p class="note">У каналі кожного відділу бот тегне роль відділу, начальника й заступника. На сайті наказ побачать лише ці відділи та керівництво СБУ.</p>` : ""}
      <div class="form-grid">${fs.to === "person" ? `<label class="f wide"><span>Кому</span><select class="i" data-ng="sid"><option value="">— оберіть —</option>${staff.filter((x) => !["curator", "prosecutor"].includes(x.dept))
        .map((x) => `<option value="${x.sid}" ${String(x.sid) === String(fs.sid) ? "selected" : ""}>${esc(x.name)} · ${esc(x.rankName)} · ${esc((D[x.dept] || {}).s || "")} · ${x.sid}</option>`).join("")}</select></label>` : ""}<label class="f wide"><span>Назва наказу</span><input class="i" data-ng="title" maxlength="150" value="${esc(fs.title)}" placeholder="напр. Про посилення патрулювання в районі порту"></label>
        <label class="f wide"><span>Текст наказу</span><textarea class="i kf-big" data-ng="body" maxlength="3500" placeholder="Керуючись… НАКАЗУЮ: 1. … 2. …">${esc(fs.body)}</textarea></label></div>
      <div><button class="btn gold" type="submit">Підписати й оголосити</button></div></form>
      <section class="od-desk" aria-label="Попередній перегляд наказу"><div class="od-paper" id="ng-prev">${ngPaper(fs, true)}</div></section></div>`;
}

/* ---------- розділ ---------- */
S.views.orders = async () => {
  const ap = S.ME().appoint, n = (S.ME().pending || {}).orders || 0;
  const tabs = [["", "Журнал наказів"], ...(ap ? [["new", "Новий наказ"]] : []), ...(canHead() ? [["head", "Наказ Голови СБУ"]] : [])];
  if (!tabs.some((t) => t[0] === st.tab)) st.tab = "";  // адреса вкладки, на яку немає прав, — журнал
  const body = st.tab === "new" ? await npForm() : st.tab === "head" ? await ngForm() : await journal();
  const word = n % 10 === 1 && n % 100 !== 11 ? "наказ чекає" : n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14) ? "накази чекають" : "наказів чекають";
  return `<header class="od-head${tabs.length > 1 ? " tabbed" : ""}"><img src="sbu-logo.webp" alt="" width="72" height="72">
      <div><h2>Канцелярія Служби безпеки</h2><p>${!ap ? "Накази Голови СБУ: загальні й адресовані вашому відділу" : n ? `${n} ${word} вашого рішення` : "Усі накази, що чекали на вас, розглянуто"}</p></div>
      <span class="od-dsk" aria-hidden="true">Для службового користування</span>
      ${tabs.length > 1 ? `<div class="tabs">${tabs.map(([k, l]) => `<button class="tb ${st.tab === k ? "on" : ""}" data-a="odtab" data-v="${k}"${st.tab === k ? ' aria-current="page"' : ""}>${l}${!k && n ? `<span class="cnt">${n}</span>` : ""}</button>`).join("")}</div>` : ""}</header>${body}`;
};
S.onNav.push(() => { st.tab = ""; st.sel = null; st.flt = "all"; });
// адреса: #/orders · #/orders/act (фільтр) · #/orders/np/12 · #/orders/ng/5 · #/orders/new · #/orders/head
S.routes.orders = {
  get: () => st.tab ? [st.tab] : st.sel ? [st.sel.k, st.sel.id] : [flt()[0] === "all" ? "" : flt()[0]],
  set: (p) => {
    st.tab = ["new", "head"].includes(p[0]) ? p[0] : "";
    st.sel = ["np", "ng"].includes(p[0]) && /^\d+$/.test(p[1] || "") ? { k: p[0], id: +p[1] } : null;
    if (!st.sel) st.flt = p[0] || "all";
  },
};
// після перемальовування фокус лишається там, де працювала людина (клавіатура)
const redraw = async (sel) => { await S.render(); if (document.activeElement === document.body) S.$(sel)?.focus({ preventScroll: true }); };
const openDoc = (k, id) => { st.tab = ""; st.sel = { k, id: +id }; st.hit = true; S.render(); scrollTo(0, 0); };
Object.assign(S.actions, {
  odtab: (b) => { st.tab = b.dataset.v; st.sel = null; redraw(`[data-a=odtab][data-v="${b.dataset.v}"]`); },
  odf: (b) => { st.flt = b.dataset.v; st.sel = null; redraw(`[data-a=odf][data-v="${b.dataset.v}"]`); },
  ngto: (b) => { fs.to = b.dataset.v; redraw(`[data-a=ngto][data-v="${fs.to}"]`); },
  ngdept: (b) => { const k = b.dataset.v; fs.depts = OPS().filter((d) => (d === k) !== fs.depts.includes(d)); redraw(`[data-a=ngdept][data-v="${k}"]`); },
  odkind: (b) => { read(); st.f.otype = b.dataset.v; redraw(`[data-a=odkind][data-v="${b.dataset.v}"]`); },
  odopen: (b) => {  // без перезавантаження журналу: пошук і прокрутка списку лишаються
    st.sel = { k: b.dataset.k, id: +b.dataset.id }; st.hit = true;
    const pane = S.$("#od-desk"), wrap = b.closest(".od-in");
    wrap.querySelectorAll("[aria-current]").forEach((x) => x.removeAttribute("aria-current"));
    b.setAttribute("aria-current", "true");
    pane.innerHTML = desk((S.cache.orders || []).find(isSel));
    wrap.classList.add("has-sel");
    S.syncPath();
    if (!b.offsetParent) S.$("#od-h")?.focus({ preventScroll: true });  // вузький екран: список сховано, далі — документ
    if (!b.offsetParent || pane.getBoundingClientRect().top < 0) pane.scrollIntoView();
  },
  odback: () => {
    const cur = S.$(".od-it [aria-current]");
    st.sel = null;
    S.$(".od-in").classList.remove("has-sel");
    S.syncPath();
    if (cur) { cur.focus({ preventScroll: true }); cur.scrollIntoView({ block: "center" }); }
  },
});

const read = () => { document.querySelectorAll("[data-ap]").forEach((el) => { st.f[el.dataset.ap] = el.value; }); };
document.addEventListener("change", (e) => { if (e.target.dataset && e.target.dataset.ap && e.target.tagName === "SELECT") { read(); redraw(`[data-ap="${e.target.dataset.ap}"]`); } });
document.addEventListener("input", (e) => {
  if (!e.target.dataset || e.target.dataset.ap !== "reason") return;
  read();
  const b = document.getElementById("ap-blank");
  if (b) b.outerHTML = blank(S.cache.apStaff || []);
});
S.forms.apsave = async (form, ev) => {
  read();
  const btn = (ev && ev.submitter) || form.querySelector("button[type=submit]");
  const signNow = btn.dataset.sign === "1";
  const ot = otype(st.f);
  if (!st.f.sid || (ot === "appoint" && !st.f.rank)) return toast(ot === "appoint" ? "Оберіть співробітника й нове звання." : "Оберіть співробітника.", 1);
  if (ot === "appoint" && +st.f.rank === 13 && !mgmt(st.f).length) return toast("Оберіть відділи, якими керуватиме начальник управління.", 1);
  if (ot === "dismiss" && !(st.f.reason || "").trim()) return toast("Вкажіть підставу для звільнення.", 1);
  if (!confirm(signNow ? SIGN_ASK(ot) : "Подати проєкт наказу на погодження?")) return;
  btn.disabled = true;
  try {
    const p = (S.cache.apStaff || []).find((x) => String(x.sid) === String(st.f.sid));
    const r = await call("/api/orders", { json: { otype: ot, sid: st.f.sid, rank: rankFor(st.f, p), dept: deptFor(st.f, p), extra: ot === "appoint" && +st.f.rank === 13 ? mgmt(st.f).join(",") : ot === "appoint" ? st.f.extra || null : null, reason: st.f.reason || "", sign: signNow, tag: st.f.tag || "" } });
    if (r.rolesWarning) alert(r.rolesWarning); else toast(signNow ? SIGN_OK(ot) : "Проєкт наказу подано на погодження");
    await apImage(r.id);
    st.f = {};
    await S.refreshMe();
    openDoc("np", r.id);
  } catch (e) { toast(e.message, 1); btn.disabled = false; }
};
const act = async (b, url, body, ok, img) => {
  b.disabled = true;
  try { const r = await call(url, { json: body || {} }); if (r && r.rolesWarning) alert(r.rolesWarning); else toast(ok); if (img) await apImage(img); st.sel = img ? { k: "np", id: img } : null; await S.refreshMe(); st.hit = true; S.render(); }
  catch (e) { toast(e.message, 1); b.disabled = false; }
};
S.actions.appair = (b) => { read(); [st.f.m0, st.f.m1] = b.dataset.v.split(","); S.render(); };
S.actions.apsign = (b) => { const ot = ((S.cache.apList || {})[b.dataset.id] || {}).otype; if (confirm(SIGN_ASK(ot))) act(b, `/api/orders/${b.dataset.id}/sign`, null, SIGN_OK(ot), +b.dataset.id); };
S.actions.apreject = (b) => { const note = prompt("Причина відхилення (побачить той, хто готував проєкт):", ""); if (note !== null) act(b, `/api/orders/${b.dataset.id}/reject`, { note }, "Проєкт відхилено", +b.dataset.id); };
S.actions.apok = (b) => { if (confirm("Погодити проєкт наказу? Він піде на наступний етап.")) act(b, `/api/orders/${b.dataset.id}/approve`, null, "Погоджено — проєкт пішов далі", +b.dataset.id); };
S.actions.apresub = (b) => { if (confirm("Подати проєкт знову? Маршрут погодження почнеться спочатку.")) act(b, `/api/orders/${b.dataset.id}/resubmit`, null, "Проєкт подано знову", +b.dataset.id); };
S.actions.appdf = (b) => { const o = (S.cache.apList || {})[b.dataset.id]; if (o) S.pdfA4(b, apA4(o), `${no(o.id)}_${o.name}`); };
S.actions.apdel = (b) => { if (confirm("Видалити проєкт наказу?")) act(b, `/api/orders/${b.dataset.id}/delete`, null, "Проєкт видалено"); };
S.actions.apcancel = async (b) => {
  const fired = ((S.cache.apList || {})[b.dataset.id] || {}).otype === "dismiss";
  if (!confirm(fired ? "Скасувати наказ про звільнення? На сервер бот людину не поверне: їй потрібне запрошення, а допуск вона оформить знову." : "Скасувати наказ? Якщо звання з того часу не змінювалось, бот поверне попереднє звання й підрозділ.")) return;
  b.disabled = true;
  try {
    const r = await call(`/api/orders/${b.dataset.id}/cancel`, { json: {} });
    if (r.rolesWarning) alert(r.rolesWarning);
    else toast(r.fired ? "Наказ про звільнення скасовано" : r.reverted ? "Наказ скасовано, попереднє звання й ролі повернуто" : "Наказ скасовано (звання вже змінювалось — повертайте окремо)");
    st.sel = null; S.render();
  } catch (e) { toast(e.message, 1); b.disabled = false; }
};

document.addEventListener("input", (e) => {
  if (!e.target.dataset || !e.target.dataset.ng) return;
  fs[e.target.dataset.ng] = e.target.value;
  const p = document.getElementById("ng-prev");
  if (p) p.innerHTML = ngPaper(fs, true);
});
S.forms.ngsave = async (f) => {
  const b = f.querySelector("button[type=submit]");
  if (fs.to === "depts" && !fs.depts.length) return toast("Оберіть хоча б один відділ.", 1);
  if (fs.to === "person" && !fs.sid) return toast("Оберіть співробітника, якому адресовано наказ.", 1);
  if (!confirm(`Підписати й оголосити наказ?\nКому: ${ngTo()}`)) return;
  b.disabled = true;
  try {
    const r = await call("/api/orders/free", { json: fs });
    if ((r.missed || []).length) alert(`Наказ збережено, але в Discord не надіслано в ${r.missed.join(", ")}. Перевірте, чи бот бачить канал і може в ньому писати.`); else toast("Наказ оголошено");
    const o = (await call("/api/orders/free").catch(() => [])).find((x) => x.id === r.id);
    if (o) await S.docImage("ng", r.id, ngA4(o));
    Object.assign(fs, { title: "", body: "", to: "all", depts: [], sid: "" }); openDoc("ng", r.id);
  }
  catch (e) { toast(e.message, 1); b.disabled = false; }
};
S.docImageFns.ng = async (id) => { const o = (await call("/api/orders/free").catch(() => [])).find((x) => x.id === id); return o ? S.docImage("ng", id, ngA4(o)) : false; };
S.actions.ngpdf = (b) => { const o = (S.cache.ngList || {})[b.dataset.id]; if (o) S.pdfA4(b, ngA4(o), `${ngNo(o.id)}_${o.title || ""}`); };
S.actions.ngdel = async (b) => {
  if (!confirm("Скасувати наказ? У Discord з'явиться повідомлення про скасування.")) return;
  b.disabled = true;
  try { await call(`/api/orders/free/${b.dataset.id}/delete`, { json: {} }); toast("Наказ скасовано"); st.sel = null; S.render(); }
  catch (e) { toast(e.message, 1); b.disabled = false; }
};
})();
