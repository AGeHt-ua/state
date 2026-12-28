"""Завдання тижня для всієї СБУ (з 18.12.2026 замість завдань по відділах — ті лишились в архіві, tasks.py).

Куратор, Заступник Голови й Голова (поріг «task_manage») ставлять на тиждень (Пн–Нд, Київ) завдання в трьох категоріях:
Легкі / Середні / Важкі (лише групування). Ціль спільна для всієї організації: «50 процесуальних затримань» —
рахуються підтверджені звіти всіх співробітників за тиждень.

Два способи:
- з наявних пунктів звітів (mode «act»): бали за одиницю — як у звичайного звіту. Звіт можна подати і з розділу
  «Завдання тижня», і звичайним службовим звітом — зараховується однаково, перевіряють як завжди;
- власне завдання (mode «custom»): назва й бали за одиницю. Воно стає окремим пунктом звітів «wt<номер>»
  (у формі звіту теж), тож бали самі йдуть у тижневі бали, премії й підвищення. Такі звіти підтверджує лише
  керівництво, яке ставить завдання (core.can_approve_act).

У Discord (канал «tasks_copy») — ОДНЕ повідомлення (банер + жива дошка), яке лише редагується після кожного звіту
й на новий тиждень; пінг ролі про нове завдання зникає сам за кілька хвилин."""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

import discord

import config
import core
import docpost
import overrides as ov
import style
from core import ACTS, Fail
from db import db, now_ms
from roles import rank_name
from tasks import act_units, can_manage, week_label

log = logging.getLogger("sova.wtasks")
CATS = {"easy": ("Легкі", "🟢", style.GREEN), "mid": ("Середні", "🟡", style.GOLD), "hard": ("Важкі", "🔴", style.RED)}
STATE = {"open": "В роботі", "done": "Виконано", "fail": "Не виконано", "cancel": "Скасовано"}
PREFIX = "wt"
TARGET_MAX, PTS_MAX = 1000, 100
GRACE = core.DAY  # звіт за останній день тижня можна подати ще добу після неділі
_lock = asyncio.Lock()
_board_lock = asyncio.Lock()
_dirty = asyncio.Event()
_meta: dict[str, dict] = {}  # key «wt12» → {id, week, status}: для перевірки звіту без запиту
_act_weeks: dict[str, set[int]] = {}  # пункт звітів → тижні, де він рахується в завдання тижня (файли таких звітів видно всій СБУ)


def key_of(t: dict) -> str:
    return t["act"] if t["mode"] == "act" else f"{PREFIX}{t['id']}"


def is_task_type(k) -> bool:
    return str(k or "").startswith(PREFIX) and str(k)[len(PREFIX):].isdigit()


def week_end(w: int) -> int:
    """Кінець тижня (наступний понеділок 00:00 за Києвом) — з урахуванням переходу на літній / зимовий час."""
    d = datetime.fromtimestamp(w / 1000, core.TZ or timezone.utc) + timedelta(days=7)
    return int(datetime(d.year, d.month, d.day, tzinfo=core.TZ or timezone.utc).timestamp() * 1000)


def site_url(path: str = "tasks") -> str:
    return f"{config.SITE_URL.rstrip('/')}/site/#/{path}"


# ---------------------------------------------------------------- пункти звітів для власних завдань
async def register():
    """Власні завдання → пункти звітів у core.ACTS (викликається з core.load_custom_acts і після кожної зміни).
    Активні (тиждень іде, завдання не скасовано) — доступні в формі звіту; решта — лише назва для старих звітів."""
    _act_weeks.clear()
    for r in await db.all("SELECT act, week FROM wtasks WHERE mode='act' AND status NOT IN ('deleted','cancel')"):
        _act_weeks.setdefault(r["act"], set()).add(r["week"])
    rows = await db.all("SELECT id, week, title, pts, status FROM wtasks WHERE mode='custom' AND status!='deleted'")
    used = {r["type"] for r in await db.all(f"SELECT DISTINCT type FROM acts WHERE type LIKE '{PREFIX}%'")}
    now = now_ms()
    for k in [k for k in ACTS if is_task_type(k)]:
        del ACTS[k]
        core.ACTS_OFF.discard(k)
    _meta.clear()
    for r in rows:
        k = f"{PREFIX}{r['id']}"
        active = r["status"] in ("open", "done") and r["week"] <= now < week_end(r["week"]) + GRACE
        if not active and k not in used:
            continue
        late = active and now >= week_end(r["week"])  # минулий тиждень, доба на звіт за неділю: у списку видно, що це не нове завдання
        ACTS[k] = (f"Завдання тижня{' ' + week_label(r['week']) if late else ''}: {r['title']}", int(r["pts"] or 0), "all", False)
        _meta[k] = {"id": r["id"], "week": r["week"], "status": r["status"]}
        if not active:
            core.ACTS_OFF.add(k)


async def resolve(k: str, when: int) -> str:
    """Завдання з такою самою назвою в тижні події: минулотижневе чи скасоване «Air-drop» у списку не має давати помилку,
    якщо на потрібний тиждень таке завдання є."""
    rows = await db.all("SELECT id, week, title, status FROM wtasks WHERE mode='custom'")
    me = next((r for r in rows if f"{PREFIX}{r['id']}" == k), None)
    fit = [r for r in rows if me and r["title"].casefold() == me["title"].casefold() and r["status"] in ("open", "done")
           and r["week"] <= when < week_end(r["week"]) and now_ms() < week_end(r["week"]) + GRACE]
    return k if not fit or me in fit else f"{PREFIX}{fit[-1]['id']}"


def check_report(k: str, when: int):
    """Звіт за власним завданням — лише за подію в тижні цього завдання."""
    m = _meta.get(k)
    if not m:
        raise Fail("Це завдання тижня вже недоступне.")
    if not m["week"] <= when < week_end(m["week"]):
        raise Fail(f"Звіт за цим завданням — лише за подію тижня {week_label(m['week'])}.")


def approver_ok(actor: dict) -> bool:
    return can_manage(actor)


def counts_in_task(k, when) -> bool:
    """Звіт за пунктом, що в цьому тижні рахується в завдання тижня (власне чи з наявних пунктів)."""
    if is_task_type(k):
        return True
    return any(w <= (when or 0) < week_end(w) for w in _act_weeks.get(k, ()))


# ---------------------------------------------------------------- читання
async def _row(tid: int) -> dict:
    t = await db.one("SELECT * FROM wtasks WHERE id=? AND status!='deleted'", tid)
    if not t:
        raise Fail("Завдання не знайдено.", 404)
    return t


async def _names(sids) -> dict[int, str]:
    out = {}
    for sid in set(sids):
        p = await core.user(sid)
        out[sid] = p["name"] if p else f"№{sid}"
    return out


async def progress(t: dict, full: bool = False) -> dict:
    rows = await db.all("SELECT id, by_sid, type, qty, t, status, evidence, files, ch_id, msg_id FROM acts "
                        "WHERE type=? AND status IN ('ok','wait') AND t>=? AND t<? ORDER BY t", key_of(t), t["week"], week_end(t["week"]))
    ok = [a for a in rows if a["status"] == "ok"]
    who: dict[int, int] = {}
    for a in ok:
        who[a["by_sid"]] = who.get(a["by_sid"], 0) + act_units(a)
    names = await _names(who) if who else {}
    out = {"n": sum(act_units(a) for a in ok), "wait": sum(act_units(a) for a in rows if a["status"] == "wait"),
           "who": [{"sid": s, "name": names[s], "units": n} for s, n in sorted(who.items(), key=lambda x: -x[1])]}
    if full:
        allnames = await _names(a["by_sid"] for a in rows)
        out["acts"] = [{"id": a["id"], "no": style.doc_no("ЗВТ", a["id"]), "by": a["by_sid"], "byName": allnames[a["by_sid"]], "t": a["t"],
                        "units": act_units(a), "status": a["status"], "evidence": a["evidence"] or "", "files": json.loads(a["files"] or "[]")}
                       for a in reversed(rows)]
    return out


async def present(t: dict, u: dict | None = None, full: bool = False) -> dict:
    c = await core.coef()
    k = key_of(t)
    p = await progress(t, full)
    target = max(1, int(t["target"] or 1))
    pts = int(t["pts"] or 0) if t["mode"] == "custom" else c.get(k, ACTS[k][1] if k in ACTS else 0)
    state = t["status"]
    if state == "open" and now_ms() >= week_end(t["week"]):
        state = "fail"
    by = await core.user(t["by_sid"]) if t["by_sid"] else None
    out = {"id": t["id"], "week": t["week"], "cat": t["cat"], "title": t["title"], "descr": t["descr"] or "", "mode": t["mode"], "key": k,
           "actName": (ACTS[k][0] if k in ACTS else k) if t["mode"] == "act" else t["title"], "pts": pts, "target": target,
           "n": p["n"], "wait": p["wait"], "pct": min(100, round(100 * p["n"] / target)), "status": t["status"], "state": state,
           "stateName": STATE.get(state, state), "repeat": bool(t["repeat"]), "created": t["created"], "doneAt": t["done_at"],
           "who": p["who"][:10], "people": len(p["who"]),
           "by": ("Куратор СБУ" if by["dept"] == "curator" else f"{rank_name(by['rank'])} {by['name']}") if by else None,
           "open": state == "open" or (state == "done" and now_ms() < week_end(t["week"]))}
    if u:
        out["mine"] = next((w["units"] for w in p["who"] if w["sid"] == u["sid"]), 0)
        out["canReport"] = out["open"] and k in ACTS and core.act_allowed(u, k)
    if full:
        out["acts"] = p["acts"]
        out["actInfo"] = {"art": bool(ACTS[k][3]) if k in ACTS else False, "patrol": k == "patrol"}
    return out


async def week_items(w: int, u: dict | None = None) -> list[dict]:
    rows = await db.all("SELECT * FROM wtasks WHERE week=? AND status!='deleted' ORDER BY CASE cat WHEN 'easy' THEN 0 WHEN 'mid' THEN 1 ELSE 2 END, id", w)
    return [await present(t, u) for t in rows]


def catalog(u: dict | None = None) -> list[dict]:
    """Пункти звітів, з яких можна обрати завдання (без «Інше» й без самих завдань тижня)."""
    return [{"key": k, "n": v[0], "p": v[1], "art": v[3], "d": v[2]} for k, v in ACTS.items()
            if k not in core.ACTS_OFF and k != core.OTHER and not is_task_type(k)]


async def listing(u: dict, w=None) -> dict:
    import tasks
    cur = core.week_start(0)
    w = tasks.norm_week(w) if w else cur
    items = await week_items(w, u)
    c = await core.coef()
    done = sum(1 for x in items if x["state"] == "done")
    live = [x for x in items if x["status"] != "cancel"]
    old = await db.one("SELECT COUNT(*) AS n FROM tasks WHERE status!='deleted'")
    return {"week": w, "current": cur, "label": week_label(w), "isCurrent": w == cur, "items": items,
            "stats": {"total": len(live), "done": done, "pct": round(100 * done / len(live)) if live else 0,
                      "mine": sum(x.get("mine", 0) * x["pts"] for x in items)},
            "cats": {k: {"n": v[0], "ic": v[1]} for k, v in CATS.items()},
            "rights": {"manage": can_manage(u)}, "catalog": [x | {"p": c.get(x["key"], x["p"])} for x in catalog(u)] if can_manage(u) else [],
            "archive": bool(old and old["n"])}


async def get(tid: int, u: dict) -> dict:
    return await present(await _row(tid), u, full=True)


# ---------------------------------------------------------------- зміни
def _clean(b: dict, t: dict | None = None) -> dict:
    title = " ".join(str(b.get("title") or "").split())[:120]
    if len(title) < 3:
        raise Fail("Вкажіть назву завдання (від 3 символів).")
    cat = b.get("cat")
    if cat not in CATS:
        raise Fail("Оберіть категорію: Легкі, Середні чи Важкі.")
    try:
        target = int(b.get("target") or 0)
    except (TypeError, ValueError):
        target = 0
    if not 1 <= target <= TARGET_MAX:
        raise Fail(f"Ціль — від 1 до {TARGET_MAX} одиниць.")
    x = {"title": title, "descr": str(b.get("descr") or "").strip()[:1500], "cat": cat, "target": target}
    mode = t["mode"] if t else b.get("mode")
    if mode not in ("act", "custom"):
        raise Fail("Оберіть: з наявних пунктів звітів чи власне завдання.")
    x["mode"] = mode
    if mode == "act":
        act = t["act"] if t else b.get("act")
        if act not in {c["key"] for c in catalog()}:
            raise Fail("Оберіть пункт звітів, який рахується в завдання.")
        x["act"], x["pts"] = act, None
    else:
        try:
            pts = int(b.get("pts") or 0)
        except (TypeError, ValueError):
            pts = 0
        if not 1 <= pts <= PTS_MAX:
            raise Fail(f"Бали за одиницю — від 1 до {PTS_MAX}.")
        x["act"], x["pts"] = None, pts
    return x


def _who(u: dict) -> str:
    return "Куратор СБУ" if u.get("dept") == "curator" else f"{rank_name(u['rank'])} {u['name']}"


async def create(u: dict, b: dict) -> dict:
    if not can_manage(u):
        raise Fail("Ставити завдання тижня можуть Куратор, Заступник Голови та Голова СБУ.", 403)
    async with _lock:
        x = _clean(b)
        cur = core.week_start(0)
        w = week_end(cur) if b.get("week") == "next" else cur
        same = await db.all("SELECT title FROM wtasks WHERE week=? AND status NOT IN ('deleted','cancel')", w)
        if any(r["title"].casefold() == x["title"].casefold() for r in same):  # lower() у SQLite не знає кирилиці
            raise Fail("Завдання з такою назвою на цей тиждень уже є.")
        tid = await db.run("INSERT INTO wtasks(week,cat,title,descr,mode,act,pts,target,status,repeat,by_sid,created,updated) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", w, x["cat"], x["title"], x["descr"], x["mode"], x["act"], x["pts"],
                           x["target"], "open", 1 if b.get("repeat") else 0, u["sid"], now_ms(), now_ms())
        await register()
    await db.audit(u["sid"], "Поставлено завдання тижня", None, f"{CATS[x['cat']][0]} · {x['title']} · ціль {x['target']} · {week_label(w)}")
    await check_done(tid)  # ціль могла бути досягнута ще до створення (звіти тижня вже є)
    t = await _row(tid)
    if w == cur:
        asyncio.create_task(announce(t, u))
    touch()
    return {"ok": True, "id": tid, "week": w}


async def act(u: dict, tid: int, action: str, b: dict) -> dict:
    if not can_manage(u):
        raise Fail("Змінювати завдання тижня можуть Куратор, Заступник Голови та Голова СБУ.", 403)
    async with _lock:
        t = await _row(tid)
        used = await db.one("SELECT COUNT(*) AS n FROM acts WHERE type=? AND t>=? AND t<?", key_of(t), t["week"], week_end(t["week"]))
        has_reports = bool(used and used["n"])
        if action == "edit":
            if t["status"] not in ("open", "done"):
                raise Fail("Змінити можна лише завдання в роботі.")
            x = _clean(b, t)
            if t["mode"] == "custom" and has_reports and x["pts"] != t["pts"]:
                raise Fail("За завданням уже є звіти — бали за одиницю змінити не можна (інакше перерахуються вже нараховані бали).")
            await db.run("UPDATE wtasks SET cat=?, title=?, descr=?, pts=?, target=?, repeat=?, updated=? WHERE id=?",
                         x["cat"], x["title"], x["descr"], x["pts"], x["target"], 1 if b.get("repeat") else 0, now_ms(), tid)
            await db.audit(u["sid"], "Змінено завдання тижня", None, f"{x['title']} · ціль {x['target']}")
            if t["status"] == "done" and (await progress(t))["n"] < x["target"]:  # ціль підняли — знову в роботі
                await db.run("UPDATE wtasks SET status='open', done_at=NULL WHERE id=?", tid)
        elif action == "cancel":
            if t["status"] != "open":
                raise Fail("Скасувати можна лише завдання в роботі.")
            await db.run("UPDATE wtasks SET status='cancel', updated=? WHERE id=?", now_ms(), tid)
            await db.audit(u["sid"], "Скасовано завдання тижня", None, t["title"])
        elif action == "delete":
            if has_reports:
                raise Fail("За завданням уже подано звіти — його можна лише скасувати (бали за підтверджені звіти лишаються).")
            await db.run("UPDATE wtasks SET status='deleted', updated=? WHERE id=?", now_ms(), tid)
            await db.audit(u["sid"], "Видалено завдання тижня", None, t["title"])
        elif action == "repeat":
            await db.run("UPDATE wtasks SET repeat=?, updated=? WHERE id=?", 0 if t["repeat"] else 1, now_ms(), tid)
        else:
            raise Fail("Невідома дія.", 404)
        await register()
    await check_done(t["id"])
    touch()
    return {"ok": True}


async def check_done(tid: int):
    """Ціль досягнуто → «Виконано» (раз); на дошці — ✅."""
    t = await db.one("SELECT * FROM wtasks WHERE id=?", tid)
    if not t or t["status"] != "open" or now_ms() >= week_end(t["week"]) + GRACE:
        return
    p = await progress(t)
    if p["n"] >= int(t["target"] or 1):
        await db.run("UPDATE wtasks SET status='done', done_at=?, updated=? WHERE id=? AND status='open'", now_ms(), now_ms(), tid)


async def on_act(a: dict):
    """Звіт подано / підтверджено / відхилено: прогрес завдань тижня з цим пунктом звітів."""
    try:
        if not a or not a.get("type") or not a.get("t"):
            return
        w = core.week_start(0)
        rows = await db.all("SELECT id, week FROM wtasks WHERE status IN ('open','done') AND week<=? AND week>=? AND (act=? OR ?=('wt' || id))",
                            a["t"], a["t"] - 8 * core.DAY, a["type"], a["type"])
        hit = False
        for r in rows:
            if r["week"] <= a["t"] < week_end(r["week"]):
                hit = True
                if a.get("status") == "ok":
                    await check_done(r["id"])
        if hit and any(r["week"] >= w - core.DAY for r in rows):
            touch()
    except Exception:
        log.exception("Завдання тижня: звіт №%s", a.get("id"))


# ---------------------------------------------------------------- Discord: одне повідомлення-дошка
# У каналі «tasks_copy» живе ОДНЕ повідомлення (банер + дошка), яке лише редагується: новий тиждень, нові завдання,
# прогрес — усе в ньому. Пінг ролі про нове завдання — коротким повідомленням, яке бот сам видаляє за PING_TTL.
BANNER = f"{config.SITE_URL.rstrip('/')}/site/tasks-banner.png?v=1"
PING_TTL = 300
CELL = {"easy": "🟩", "mid": "🟨", "hard": "🟥"}


def bar(pct: int, n: int = 10, cell: str = "🟩") -> str:
    k = max(0, min(n, round(pct / 100 * n)))
    return cell * k + "⬛" * (n - k)


def _icon(x: dict) -> str:
    return {"done": "✅", "fail": "❌", "cancel": "▫️"}.get(x["state"], "🔸" if x["n"] else "▪️")


def _line(x: dict) -> str:
    head = f"{_icon(x)} **{style.esc(x['title'])}**"
    if x["state"] == "cancel":
        return f"{head} · ~~скасовано~~"
    prog = f"{bar(x['pct'], 10, CELL.get(x['cat'], '🟩'))} `{x['n']}/{x['target']}` **{x['pct']}%**"
    extra = [style.esc(x["actName"])] if x["mode"] == "act" else []
    extra.append(f"{x['pts']} б./од.")
    if x["wait"]:
        extra.append(f"+{x['wait']} на перевірці")
    if x["who"]:
        extra.append("👤 " + ", ".join(f"{style.esc(w['name'])} {w['units']}" for w in x["who"][:3]))
    return f"{head}\n{prog}\n-# {' · '.join(extra)}"


def _top(items: list[dict], n: int = 5) -> list[tuple[str, int]]:
    pts: dict[int, list] = {}
    for x in items:
        for wh in x["who"]:
            s = pts.setdefault(wh["sid"], [wh["name"], 0])
            s[1] += wh["units"] * x["pts"]
    return [tuple(v) for v in sorted(pts.values(), key=lambda v: -v[1])[:n]]


async def board_view(w: int | None = None) -> discord.ui.LayoutView:
    """Дошка у форматі карток (Components V2, як панель допуску): головна картка з банером і прогресом,
    картки Легкі / Середні / Важкі (кольорова смужка; біля завдання — кнопка «Подати звіт», якщо карток небагато)
    і картка підсумку. Ліміти Discord: 40 компонентів і 4000 символів тексту на повідомлення."""
    w = w or core.week_start(0)
    items = [x for x in await week_items(w) if x["status"] != "cancel"]  # скасовані на дошці не показуємо
    done = sum(1 for x in items if x["state"] == "done")
    pct = round(100 * done / len(items)) if items else 0
    left = max(0, -(-(week_end(w) - now_ms()) // core.DAY))
    UI = discord.ui
    v = UI.LayoutView(timeout=None)
    head = [f"## 📅 Тиждень {week_label(w)}"]
    if items:
        head += [f"Виконано **{done}** з **{len(items)}** завдань", f"{bar(pct, 12)} **{pct}%**"]
    else:
        head.append("Завдань ще немає — щойно керівництво їх поставить, вони з'являться тут.")
    head.append(f"⏳ До кінця тижня: **{left} дн.**" if left else "🏁 Тиждень завершується")
    v.add_item(UI.Container(UI.MediaGallery(discord.MediaGalleryItem(BANNER)), UI.TextDisplay("\n".join(head)),
                            accent_colour=style.GREEN if items and done == len(items) else style.GOLD))
    buttons = len(items) <= 7  # кожне завдання з кнопкою — 3 компоненти (ліміт Discord — 40 на повідомлення)
    budget = 2600 // 3
    for k, (cname, ic, color) in CATS.items():
        xs = [x for x in items if x["cat"] == k]
        d = sum(1 for x in xs if x["state"] == "done")
        parts: list = [UI.TextDisplay(f"### {ic} {cname}" + (f" · {d}/{len(xs)}" if xs else ""))]
        if not xs:
            parts.append(UI.TextDisplay("-# Завдань цієї категорії на тиждень немає."))
        elif buttons:
            for x in xs:
                txt = _line(x)[:500]
                if x["open"]:
                    btn = UI.Button(label="Подати звіт", emoji="📨", url=site_url(f"tasks/{x['id']}"))
                else:
                    btn = UI.Button(label="Деталі", emoji="📄", url=site_url(f"tasks/{x['id']}"))
                parts.append(UI.Section(UI.TextDisplay(txt), accessory=btn))
        else:
            body, hidden = "", 0
            for x in xs:
                ln = _line(x)
                if len(body) + len(ln) + 2 > budget:
                    hidden += 1
                    continue
                body = f"{body}\n\n{ln}" if body else ln
            if hidden:
                body += f"\n\n-# …ще {hidden} — у «Сові»"
            parts.append(UI.TextDisplay(body))
        v.add_item(UI.Container(*parts, accent_colour=color if xs else 0x5A6272))
    foot: list = []
    medal = ["🥇", "🥈", "🥉", "4.", "5."]
    t5 = _top(items)
    if t5:
        foot.append("### 🏅 Найбільший внесок \n" + "\n".join(f"{medal[i]} {style.esc(n)[:40]} — **{p} б.**" for i, (n, p) in enumerate(t5)))
    prev = [x for x in await week_items(w - 7 * core.DAY) if x["status"] != "cancel"]
    if prev:
        pd = sum(1 for x in prev if x["state"] == "done")
        best = _top(prev, 1)
        foot.append(f"### 📊 Минулий тиждень \nВиконано **{pd}** з **{len(prev)}** {bar(round(100 * pd / len(prev)), 8)}"
                    + (f"\n🥇 {style.esc(best[0][0])[:40]} — {best[0][1]} б." if best else ""))
    foot.append("### ℹ️ Як виконати \nЄІС «Сова» → **Завдання тижня** → «Подати звіт» або звичайний службовий звіт. "
                "Ціль спільна для всієї СБУ; бали за одиницю — до тижневих балів після підтвердження.\n"
                f"-# Оновлено {style.when()} · оновлюється автоматично")
    fp: list = []
    for n_, t in enumerate(foot):
        if n_:
            fp.append(UI.Separator())
        fp.append(UI.TextDisplay(t))
    fp.append(UI.ActionRow(UI.Button(label="Завдання тижня в «Сові»", emoji="🦉", url=site_url())))
    v.add_item(UI.Container(*fp, accent_colour=style.GOLD))
    return v


async def refresh_board(w: int | None = None):
    """Єдине повідомлення-дошка: є — редагуємо, немає (видалили / змінили канал / старий формат) — створюємо й закріплюємо.
    Збій Discord не ламає дій на сайті."""
    async with _board_lock:
        try:
            ch = await core.channel("tasks_copy")
            if not ch:
                return
            view = await board_view()
            b = await db.get_setting("wt_board", {})
            if b and str(b.get("ch")) == str(ch.id):
                old = ch.get_partial_message(int(b["msg"]))
                try:
                    await old.edit(view=view, embed=None, content=None)
                    return
                except discord.NotFound:
                    pass
                except discord.HTTPException:  # старе повідомлення з embed у картки не перетворити — замінюємо новим
                    try:
                        await old.delete()
                    except discord.HTTPException:
                        pass
            msg = await ch.send(view=view, allowed_mentions=discord.AllowedMentions.none())
            await db.set_setting("wt_board", {"ch": str(ch.id), "msg": str(msg.id)})
            try:
                await msg.pin(reason="Дошка завдань тижня")
            except discord.HTTPException:
                pass
            await _tidy(ch, msg.id)
        except Exception:
            log.exception("Завдання тижня: дошка")


async def _tidy(ch, keep: int):
    """Канал — лише дошка: прибираємо службові «… закріпив повідомлення» і старі дошки / пінги бота."""
    try:
        old = {int(v["msg"]) for v in (await db.get_setting("wt_boards", {}) or {}).values() if v.get("msg")}
        me = core.bot.user.id if core.bot and core.bot.user else None
        async for m in ch.history(limit=50):
            if m.id == keep or not me or m.author.id != me:
                continue
            titles = " ".join(e.title or "" for e in m.embeds)
            if (m.type == discord.MessageType.pins_add or m.id in old or "Нове завдання тижня" in (m.content or "")
                    or any(t in titles for t in ("НОВЕ ЗАВДАННЯ ТИЖНЯ", "ЗАВДАННЯ ТИЖНЯ ВИКОНАНО", "НОВИЙ ТИЖДЕНЬ", "ЗАВДАННЯ ТИЖНЯ ·"))):
                try:
                    await m.delete()
                except discord.HTTPException:
                    pass
        if old:
            await db.set_setting("wt_boards", {})
    except Exception:
        log.exception("Завдання тижня: прибирання каналу")


def board_link(b: dict | None) -> str | None:
    g = core.guild()
    return f"https://discord.com/channels/{g.id}/{b['ch']}/{b['msg']}" if b and b.get("msg") and g else None


async def ping(text: str):
    """Пінг ролі (адмін-панель → Згадки «tasks_copy») коротким повідомленням, яке зникає за PING_TTL:
    сповіщення люди отримують, а в каналі лишається тільки дошка."""
    try:
        ch = await core.channel("tasks_copy")
        roles = docpost.key_roles("tasks_copy")
        if not ch or not roles:
            return
        m = docpost.mentions([], roles=roles)
        link = board_link(await db.get_setting("wt_board", {}))
        msg = await ch.send(content=f"{m['content']} {text}" + (f" → {link}" if link else ""), allowed_mentions=m["allowed_mentions"],
                            suppress_embeds=True)
        await msg.delete(delay=PING_TTL)
    except Exception:
        log.exception("Завдання тижня: пінг")


async def announce(t: dict, u: dict | None):
    """Нове завдання: дошка оновлюється одразу, роль отримує пінг (повідомлення зникне саме)."""
    await refresh_board()
    cname, ic, _ = CATS.get(t["cat"], ("", "", 0))
    await ping(f"🆕 Нове завдання тижня ({ic} {cname}): **{style.esc(t['title'])}**")


def touch():
    """Оновити дошку (з невеликою затримкою, щоб серія звітів дала одне редагування)."""
    _dirty.set()


# ---------------------------------------------------------------- тиждень
async def rollover(cur: int):
    """Новий тиждень: невиконані — «Не виконано», щотижневі — копії на новий тиждень, дошка — на новий тиждень."""
    prev = core.week_start(1)
    await db.run("UPDATE wtasks SET status='fail', updated=? WHERE week<? AND status='open'", now_ms(), cur)
    made = []
    for t in await db.all("SELECT * FROM wtasks WHERE week=? AND repeat=1 AND status NOT IN ('deleted','cancel')", prev):
        if await db.one("SELECT id FROM wtasks WHERE parent=? AND week=?", t["id"], cur):
            continue
        same = next((r for r in await db.all("SELECT id, title FROM wtasks WHERE week=? AND status NOT IN ('deleted','cancel')", cur)
                     if r["title"].casefold() == t["title"].casefold()), None)
        if same:  # таке завдання на новий тиждень уже поставили вручну — не дублюємо, далі повторюється воно
            await db.run("UPDATE wtasks SET repeat=1, parent=? WHERE id=?", t["id"], same["id"])
            continue
        made.append(await db.run("INSERT INTO wtasks(week,cat,title,descr,mode,act,pts,target,status,repeat,parent,by_sid,created,updated) "
                                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", cur, t["cat"], t["title"], t["descr"], t["mode"], t["act"], t["pts"],
                                 t["target"], "open", 1, t["id"], t["by_sid"], now_ms(), now_ms()))
    await register()
    await refresh_board()
    if made:
        await ping(f"📋 Новий тиждень **{week_label(cur)}** — завдань: **{len(made)}**")


async def loop():
    """Дошка оновлюється після звітів (не частіше ніж раз на ~5 с) і раз на 15 хв; щопонеділка — новий тиждень."""
    await asyncio.sleep(60)
    last = 0.0
    tidied = False
    while True:
        try:
            await asyncio.wait_for(_dirty.wait(), timeout=60)
        except asyncio.TimeoutError:
            pass
        try:
            if ov.module_on("tasks"):
                cur = core.week_start(0)
                if await db.get_setting("wt_rolled") != cur:
                    await db.set_setting("wt_rolled", cur)
                    await rollover(cur)
                loop_t = asyncio.get_running_loop().time()
                if _dirty.is_set() or loop_t - last > 900:
                    _dirty.clear()
                    await asyncio.sleep(5)
                    await register()
                    for r in await db.all("SELECT id FROM wtasks WHERE week=? AND status='open'", cur):
                        await check_done(r["id"])  # напр., ціль досягнуто ще до створення завдання
                    await refresh_board()
                    last = loop_t
                    if not tidied:  # раз після запуску: службові «закріпив повідомлення» тощо
                        tidied = True
                        b = await db.get_setting("wt_board", {})
                        ch = await core.channel("tasks_copy")
                        if ch and b.get("msg"):
                            await _tidy(ch, int(b["msg"]))
        except Exception:
            log.exception("Завдання тижня: цикл")
            await asyncio.sleep(30)
