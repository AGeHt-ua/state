"""Протоколи затримання (ст. 41 ПК штату NG). Складає будь-який співробітник від Молодшого агента; після підпису протокол
(ПЗ-0001) затверджує заступник начальника відділу і вище; затвердження саме створює звіт автора, а напарникам — бали
(core.credit_team). Ініціатор затримання (data.initiator, 0 — сам автор) — хто безпосередньо посадив людину в ІТТ: йому повні бали. Відхилений автор виправляє й подає знову. Бачать автор, учасники,
керівництво відділу автора, ВВБ, Голова й Заступник, куратор. Чернетку можна видалити, підписаний — анулювати з причиною."""
import json
import logging

import discord

import core
import docpost
import discipline
import notify
import overrides as ov
import style
from core import Fail
from db import db, now_ms
from roles import DEPTS, rank_name

log = logging.getLogger("sova.protocols")
STATUS = {"draft": "Чернетка", "wait": "На затвердженні", "rej": "Відхилено", "signed": "Затверджено", "void": "Анульовано", "deleted": "Видалено"}
BASIS = {"scene": "Затримання на місці вчинення злочину", "traces": "Очевидні сліди злочину на особі, одязі чи при ній",
         "witness": "Свідки / потерпілі прямо вказують на особу", "warrant": "ОРД-АРЕШТ (ордер на арешт)", "orient": "Орієнтування / розшук"}
FORCE = {"none": "Не застосовувалися", "phys": "Фізична сила", "special": "Спецзасоби (кайданки, тайзер)", "weapon": "Вогнепальна зброя"}
DECISION = {"short": "Скорочене провадження — позбавлення волі", "kpz": "Поміщено до КПЗ до рішення суду",
            "dbr": "Передано до ДБР / іншого органу", "released": "Звільнено (підстави відпали / під зобов'язання)"}
MIN_RANK = 2
FIRST = "НА ЗАТВЕРДЖЕННІ"


def no(p: dict) -> str:
    return f"ПЗ-{p['id']:04d}"


def can_create(u: dict) -> bool:
    return u["rank"] >= MIN_RANK and not u.get("curator_ro")


def is_chief(u: dict) -> bool:
    return u["rank"] >= ov.P("rap_override") and not u.get("curator_ro")


def is_approver(u: dict, p: dict) -> bool:
    """Заступник начальника, начальник відділу — свого відділу; начальник управління — своїх відділів; керівництво — будь-які."""
    return (u["rank"] >= ov.P("pz_approve") and not u.get("curator_ro")
            and core.can_approve_act(u, {"by_sid": p["author"], "status": "wait", "type": "arrest", "dept": p["dept"]}))


def can_approve(u: dict, p: dict) -> bool:
    return p["status"] == "wait" and u["sid"] not in p["data"].get("team", []) and is_approver(u, p)  # учасник затримання собі балів не дає


def status_name(p: dict, approved: bool) -> str:
    return "Зареєстровано" if p["status"] == "signed" and not approved else STATUS.get(p["status"], p["status"])  # старі, до появи затвердження


async def to_approve(u: dict) -> list[dict]:
    if u["rank"] < ov.P("pz_approve"):
        return []
    rows = [r | {"data": json.loads(r["data"] or "{}")} for r in await db.all("SELECT * FROM protocols WHERE status='wait' ORDER BY signed")]
    return [r for r in rows if can_approve(u, r)]


def can_view(u: dict, p: dict) -> bool:
    if p["author"] == u["sid"] or u["sid"] in p["data"].get("team", []) or u.get("curator") or u["rank"] >= ov.P("rap_override"):
        return True
    return p["status"] != "draft" and (core.lead_of(u, p["dept"]) or discipline.is_vvb(u) or is_approver(u, p))


def rights(u: dict) -> dict:
    return {"create": can_create(u), "chief": is_chief(u), "vvb": discipline.is_vvb(u), "approve": u["rank"] >= ov.P("pz_approve") and not u.get("curator_ro"),
            "initiator": True}  # сайт бачить, що бот уже зберігає ініціатора затримання


def _clean(b: dict) -> dict:
    s = lambda k, n=200: str(b.get(k) or "").strip()[:n]
    num = lambda k: max(0, min(10 ** 6, int(float(b.get(k) or 0))))
    return {
        "when": int(b.get("when") or now_ms()), "place": s("place"),
        "team": list(dict.fromkeys(int(x) for x in (b.get("team") or []) if str(x).isdigit()))[:10],
        "initiator": num("initiator"),
        "who": s("who", 120), "whoId": s("whoId", 40), "whoMore": s("whoMore", 300), "whoGov": bool(b.get("whoGov")),
        "photo": s("photo", 40), "photoSide": s("photoSide", 40),
        "basis": b.get("basis") if b.get("basis") in BASIS else "scene", "warrant": s("warrant", 60),
        "arts": [str(a).strip()[:12] for a in (b.get("arts") or []) if str(a).strip()][:12],
        "desc": s("desc", 4000), "force": b.get("force") if b.get("force") in FORCE else "none", "forceWhy": s("forceWhy", 600),
        "rights": bool(b.get("rights")), "rightsAt": s("rightsAt", 10),
        "call": bool(b.get("call")), "lawyer": bool(b.get("lawyer")), "prosecutor": bool(b.get("prosecutor")), "prosecutorName": s("prosecutorName", 80),
        "items": [{"name": str(i.get("name") or "").strip()[:120], "qty": str(i.get("qty") or "").strip()[:20]}
                  for i in (b.get("items") or []) if str(i.get("name") or "").strip()][:20],
        "handover": s("handover", 200),
        "video": s("video", 400) if s("video", 400).startswith(("http://", "https://")) else "", "videoAt": s("videoAt", 40),
        "files": [str(f)[:40] for f in (b.get("files") or []) if f][:10],
        "decision": b.get("decision") if b.get("decision") in DECISION else "short", "term": num("term"), "fine": num("fine"),
        "remarks": s("remarks", 1500),
    }


async def _person(sid: int | None) -> dict | None:
    p = await core.user(sid) if sid else None
    return {"sid": p["sid"], "name": p["name"], "rankName": rank_name(p["rank"]), "dept": p["dept"],
            "deptName": DEPTS.get(p["dept"], {}).get("s", "")} if p else None


async def get(pid: int, u: dict | None = None) -> dict:
    p = await db.one("SELECT * FROM protocols WHERE id=? AND status!='deleted'", pid)
    if not p:
        raise Fail("Протокол не знайдено.", 404)
    p["data"] = json.loads(p["data"] or "{}")
    p["history"] = json.loads(p["history"] or "[]")
    if u and not can_view(u, p):
        raise Fail("Протокол доступний автору, учасникам, керівництву відділу, ВВБ і керівництву СБУ.", 403)
    p["no"] = no(p)
    last = next((h for h in reversed(p["history"]) if h["action"] in ("ok", "rej", "sign")), None)
    p["approver"] = last if last and last["action"] == "ok" else None
    p["rejNote"] = last["note"] if last and p["status"] == "rej" else None
    p["statusName"] = status_name(p, bool(p["approver"]))
    p["canDecide"] = bool(u) and can_approve(u, p)
    p["authorUser"] = await _person(p["author"])
    p["teamUsers"] = [x for x in [await _person(s) for s in p["data"].get("team", [])] if x]
    a = await db.one("SELECT status FROM acts WHERE id=?", p["act_id"]) if p.get("act_id") else None
    p["actStatus"] = a["status"] if a else None
    return p


LIST_KEYS = ("when", "place", "who", "whoId", "arts", "basis", "decision", "term", "team", "initiator", "photo")


async def listing(u: dict) -> list[dict]:
    """Реєстр для списку й архіву: лише поля рядка, повний протокол відкривається окремо.
    shortcut: останні 1000 протоколів, фільтри працюють на сайті; якщо їх стане більше — фільтрувати тут"""
    names = {r["sid"]: r for r in await db.all("SELECT sid, name FROM users")}
    out = []
    for p in await db.all("SELECT p.id, p.author, p.dept, p.status, p.data, p.act_id, p.signed, p.updated, a.status actStatus, instr(p.history, '\"action\": \"ok\"') approved "
                          "FROM protocols p LEFT JOIN acts a ON a.id=p.act_id WHERE p.status!='deleted' ORDER BY p.id DESC LIMIT 1000"):
        p["data"] = json.loads(p["data"] or "{}")
        if not can_view(u, p):
            continue
        ok = can_approve(u, p)
        p["data"] = {k: p["data"].get(k) for k in LIST_KEYS}
        out.append(p | {"no": no(p), "statusName": status_name(p, bool(p["approved"])), "canDecide": ok, "authorUser": names.get(p["author"])})
    return out


async def people() -> list[dict]:
    rows = await db.all("SELECT sid, name, rank, dept FROM users WHERE status NOT IN ('dismissed','removed') AND dept!='curator' AND rank>0 ORDER BY rank DESC, sid")
    return [{"sid": r["sid"], "name": r["name"], "rankName": rank_name(r["rank"])} for r in rows]


def _hist(p: dict | None, u: dict, action: str, note: str = "") -> str:
    h = (p or {}).get("history", []) + [{"t": now_ms(), "sid": u["sid"], "name": u["name"], "rank": rank_name(u["rank"]), "action": action, "note": note[:300]}]
    return json.dumps(h, ensure_ascii=False)


def problems(x: dict) -> list[str]:
    """Що не дає підписати протокол (обов'язкові реквізити ст. 41 ПК)."""
    bad = []
    if not x.get("place"):
        bad.append("місце затримання")
    if not x.get("who"):
        bad.append("ПІБ затриманого")
    if not x.get("arts"):
        bad.append("статті КК, що інкримінуються")
    if x.get("basis") == "warrant" and not x.get("warrant"):
        bad.append("номер ОРД-АРЕШТ")
    if x.get("force") != "none" and not x.get("forceWhy"):
        bad.append("обґрунтування застосування сили")
    if not x.get("rights"):
        bad.append("позначку про роз'яснення прав")
    if not (x.get("video") or x.get("files")):
        bad.append("відеофіксацію (посилання) або файл")
    return bad


async def save(u: dict, b: dict) -> dict:
    if not can_create(u):
        raise Fail("Протокол затримання складає співробітник від звання Молодшого агента.", 403)
    x = _clean(b.get("data") or {})
    x["team"] = [t for t in x["team"] if t != u["sid"]]  # автор — не напарник сам собі
    if x["initiator"] not in x["team"]:
        x["initiator"] = 0
    data = json.dumps(x, ensure_ascii=False)
    if b.get("id"):
        p = await get(int(b["id"]), u)
        if p["author"] != u["sid"] or p["status"] not in ("draft", "rej"):
            raise Fail("Редагувати можна лише власну чернетку або відхилений протокол.", 403)
        await db.run("UPDATE protocols SET data=?, updated=? WHERE id=?", data, now_ms(), p["id"])
        return await get(p["id"], u)
    pid = await db.run("INSERT INTO protocols(author,dept,status,data,history,created,updated) VALUES(?,?,?,?,?,?,?)",
                       u["sid"], u["dept"], "draft", data, _hist(None, u, "create"), now_ms(), now_ms())
    return await get(pid, u)


async def _report(p: dict) -> int | None:
    """Затверджений протокол → звіт автора про діяльність. Без звіту: протокол підписано пізніше ніж через 7 діб після події
    (бали закритого тижня не змінюємо) або автор уже не служить."""
    x, u = p["data"], await core.user(p["author"])
    if x["when"] < p["signed"] - 7 * core.DAY or not u or u["status"] in ("dismissed", "removed") or p["dept"] in ("prosecutor", "curator"):
        return None
    team = "; напарники: " + ", ".join(f"{t['name']} №{t['sid']}" for t in p["teamUsers"]) if p["teamUsers"] else ""
    # відділ — той, що в протоколі; статус — щоб затвердження не повернуло автора з відпустки
    kind = "warrant" if x["basis"] == "warrant" else "arrest"
    row = await core.create_act({**u, "dept": p["dept"], "status": "active"}, {
        "type": core.PZ_ACTS[kind] if x.get("initiator") else kind, "arts": x["arts"], "t": x["when"], "subj": x["who"],
        "evidence": x["video"], "files": x["files"], "note": f"Протокол затримання {p['no']} · {x['place']}{team}"}, protocol=True)
    return row["id"]


async def _drop_report(u: dict, p: dict):
    """Анульований чи видалений протокол балів не дає: звіт автора знімається, участь напарників — теж."""
    if not p.get("act_id"):
        return
    await db.run("UPDATE acts SET status='cancel', reviewer=?, reviewed=? WHERE id=? AND status IN ('wait','ok')", u["sid"], now_ms(), p["act_id"])
    await db.run("UPDATE acts SET status='deleted', reviewer=?, reviewed=? WHERE parent=?", u["sid"], now_ms(), p["act_id"])
    try:
        await core.refresh_card("act", await db.one("SELECT * FROM acts WHERE id=?", p["act_id"]))
    except Exception:
        log.exception("Картка звіту №%s", p["act_id"])


@core.serialized("pz")
async def act(u: dict, pid: int, action: str, b: dict) -> dict:
    p = await get(pid, u)
    note = str(b.get("note") or "").strip()
    mine = p["author"] == u["sid"]
    if action == "sign":
        if not mine or p["status"] not in ("draft", "rej"):
            raise Fail("Підписати можна власну чернетку або виправлений після відмови протокол.", 403)
        bad = problems(p["data"])
        if bad:
            raise Fail("Не заповнено: " + ", ".join(bad) + ".")
        again = p["status"] == "rej" or any(h["action"] == "sign" for h in p["history"])
        await db.run("UPDATE protocols SET status='wait', signed=?, history=?, updated=? WHERE id=?", now_ms(), _hist(p, u, "sign"), now_ms(), p["id"])
        p = await get(p["id"], u)
        await journal(p, u, "ПОДАНО ПОВТОРНО" if again else FIRST, tag=b.get("tag"))
        notify.later(notify.next_step("pz", p["id"], u))
        await db.audit(u["sid"], "Складено протокол затримання", None, f"{p['no']} · {p['data']['who']} · ст. {', '.join(p['data']['arts'])} КК")
    elif action == "recall":
        if not mine or p["status"] != "wait":
            raise Fail("Відкликати можна власний протокол, поки його не розглянули.", 403)
        await db.run("UPDATE protocols SET status='draft', history=?, updated=? WHERE id=?", _hist(p, u, "recall"), now_ms(), p["id"])
        p = await get(p["id"], u)
        await journal(p, u, "ВІДКЛИКАНО АВТОРОМ")
    elif action in ("ok", "rej"):
        if not can_approve(u, p):
            raise Fail("Затверджує протокол заступник начальника відділу і вище — свого відділу; не автор і не учасник затримання.", 403)
        reason = core.rej_reason(action, note)
        if action == "ok":
            act_id = await _report(p)
            await db.run("UPDATE protocols SET status='signed', act_id=?, history=?, updated=? WHERE id=?",
                         act_id, _hist(p, u, "ok", f"звіт №{act_id}" if act_id else ""), now_ms(), p["id"])
            if act_id:  # бали авторові й напарникам — одразу, окремо звіт не перевіряють
                await core.decide_act(u, act_id, "ok")
        else:
            await db.run("UPDATE protocols SET status='rej', history=?, updated=? WHERE id=?", _hist(p, u, "rej", reason), now_ms(), p["id"])
        p = await get(p["id"], u)
        await journal(p, u, "ЗАТВЕРДЖЕНО" if action == "ok" else f"ВІДХИЛЕНО: {reason}")
        await db.audit(u["sid"], "Затверджено протокол затримання" if action == "ok" else "Відхилено протокол затримання", p["author"], f"{p['no']}{f' · {reason}' if reason else ''}")
        notify.later(notify.outcome("pz", p["id"], p["author"], "Затверджено" if action == "ok" else "Відмовлено: виправте й подайте знову", u, reason or ""))
    elif action == "void":
        if not (mine or is_chief(u) or core.lead_of(u, p["dept"]) or discipline.is_vvb(u)) or p["status"] != "signed":
            raise Fail("Анулювати затверджений протокол може автор, керівництво відділу, ВВБ або Голова.", 403)
        if not note:
            raise Fail("Вкажіть причину анулювання.")
        await db.run("UPDATE protocols SET status='void', history=?, updated=? WHERE id=?", _hist(p, u, "void", note), now_ms(), p["id"])
        await _drop_report(u, p)
        p = await get(p["id"], u)
        await journal(p, u, f"АНУЛЬОВАНО: {note}")
        await db.audit(u["sid"], "Анульовано протокол затримання", p["author"], f"{p['no']} · {note}")
    elif action == "restore":
        if not (is_chief(u) or discipline.is_vvb(u)) or p["status"] != "void":
            raise Fail("Відновити анульований протокол може ВВБ або Голова.", 403)
        await db.run("UPDATE protocols SET status='wait', history=?, updated=? WHERE id=?", _hist(p, u, "restore", note), now_ms(), p["id"])
        p = await get(p["id"], u)
        await journal(p, u, "ВІДНОВЛЕНО, ЗНОВУ НА ЗАТВЕРДЖЕННІ" + (f": {note}" if note else ""))
    elif action == "delete":
        if not ((mine and p["status"] in ("draft", "rej")) or is_chief(u)):
            raise Fail("Видалити можна власну чернетку або відхилений протокол; решту — лише Голова або Заступник.", 403)
        await db.run("UPDATE protocols SET status='deleted', history=?, updated=? WHERE id=?", _hist(p, u, "delete", note), now_ms(), p["id"])
        await _drop_report(u, p)
        if p["status"] != "draft":
            await db.audit(u["sid"], "Видалено протокол затримання", p["author"], p["no"])
        await docpost.remove("pz", p["id"])  # видалено — прибрати і з Discord
        return {"ok": True}
    else:
        raise Fail("Невідома дія.")
    return p


async def pz_embed(p: dict) -> discord.Embed:
    """Картка протоколу затримання — єдиний зразок документа."""
    x = p["data"]
    label, color = {"void": ("⛔ Анульовано", style.GRAY), "wait": ("🕓 На затвердженні", style.GOLD), "rej": ("❌ Відхилено", style.RED),
                    "draft": ("↩️ Відкликано автором", style.GRAY)}.get(p["status"], (f"✅ {p['statusName']}", style.GREEN))
    term = f" · {x['term']} р." if x.get("decision") == "short" and x.get("term") else ""
    who = lambda t: f"{t.get('rankName', '')} {style.esc(t['name'])} · №{t['sid']}".strip()
    crew = [t for t in [p.get("authorUser"), *(p.get("teamUsers") or [])] if t]
    lead = x.get("initiator") or p["author"]
    crew.sort(key=lambda t: t["sid"] != lead)
    what = " ".join((x.get("desc") or "").split())
    e = style.card(p["no"], "Протокол затримання · ст. 41 ПК", label, color, t=x.get("when"), fields=[
        ("Хто затримав", "\n".join(who(t) + (" · **ініціатор**" if t["sid"] == lead else "") for t in crew) or "—"),
        ("Кого", f"**{style.esc(x.get('who') or '—')}**" + (f"\n{style.esc(x['whoId'])}" if x.get("whoId") else "")),
        ("За що", f"**ст. {style.esc(', '.join(x.get('arts', [])) or '—')} КК**" + (f"\n{style.esc(what[:300])}{'…' if len(what) > 300 else ''}" if what else ""), False),
        ("Затвердив", style.esc((p.get("approver") or {}).get("name", "—"))),
        ("Місце", style.esc(x.get("place") or "—")),
        ("Рішення", f"{DECISION.get(x.get('decision'), '—')}{term}"),
        ("Матеріали", await core.materials(x.get("video"), x.get("files")), False),
    ])
    return e


async def journal(p: dict, u: dict, label: str, tag: str | None = None):
    """Протокол — одне повідомлення: картка з аркушем А4 і тегами (хто склав, обрана роль/відділ); анулювання й відновлення
    оновлюють картку з короткою відповіддю."""
    ch = await core.channel("prot") or await core.channel(p["dept"]) or await core.channel("log")
    e = await pz_embed(p)
    await docpost.journal("pz", p["id"], ch, e, users=await docpost.people(p["author"]), tag=tag,
                          ping=None if label == FIRST else f"🔔 Протокол {p['no']}: {label[:150]}")
