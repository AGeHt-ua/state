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

У Discord (канал «tasks_copy») — жива дошка тижня: одне повідомлення, яке оновлюється після кожного звіту,
і окреме сповіщення з пінгом ролі про кожне нове завдання."""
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
        ACTS[k] = (f"Завдання тижня: {r['title']}", int(r["pts"] or 0), "all", False)
        _meta[k] = {"id": r["id"], "week": r["week"], "status": r["status"]}
        if not active:
            core.ACTS_OFF.add(k)


def check_report(k: str, when: int):
    """Звіт за власним завданням — лише за подію в тижні цього завдання."""
    m = _meta.get(k)
    if not m:
        raise Fail("Це завдання тижня вже недоступне.")
    if not m["week"] <= when < week_end(m["week"]):
        raise Fail(f"Звіт за цим завданням — лише за подію тижня {week_label(m['week'])}.")


def approver_ok(actor: dict) -> bool:
    return can_manage(actor)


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
    """Ціль досягнуто → «Виконано» (раз) і коротке повідомлення в канал."""
    t = await db.one("SELECT * FROM wtasks WHERE id=?", tid)
    if not t or t["status"] != "open" or now_ms() >= week_end(t["week"]) + GRACE:
        return
    p = await progress(t)
    if p["n"] >= int(t["target"] or 1):
        await db.run("UPDATE wtasks SET status='done', done_at=?, updated=? WHERE id=? AND status='open'", now_ms(), now_ms(), tid)
        asyncio.create_task(announce_done(await db.one("SELECT * FROM wtasks WHERE id=?", tid), p))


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


# ---------------------------------------------------------------- Discord
def bar(pct: int, n: int = 10) -> str:
    k = max(0, min(n, round(pct / 100 * n)))
    return "▰" * k + "▱" * (n - k)


def _icon(x: dict) -> str:
    return {"done": "✅", "fail": "❌", "cancel": "▫️"}.get(x["state"], "🟡" if x["n"] else "⬜")


def _goal(x: dict) -> str:
    unit = f"{x['actName']}" if x["mode"] == "act" else "одиниць"
    return f"{x['target']} × {unit} · {x['pts']} б. за одиницю"


def _line(x: dict) -> str:
    head = f"{_icon(x)} **{style.esc(x['title'])}**"
    if x["state"] == "cancel":
        return f"{head} · ~~скасовано~~"
    prog = f"`{bar(x['pct'])}` **{x['n']}/{x['target']}** · {x['pct']}%"
    extra = [f"{x['pts']} б./од."]
    if x["mode"] == "act":
        extra.insert(0, style.esc(x["actName"]))
    if x["wait"]:
        extra.append(f"+{x['wait']} на перевірці")
    if x["who"]:
        extra.append("👤 " + ", ".join(f"{style.esc(w['name'])} {w['units']}" for w in x["who"][:3]))
    return f"{head}\n{prog}\n-# {' · '.join(extra)}"


def _fields(name: str, lines: list[str]) -> list[tuple[str, str]]:
    """Рядки категорії → поля embed до 1024 символів (довгий перелік — у кілька полів)."""
    out, cur = [], ""
    for ln in lines:
        ln = ln[:1000]
        if cur and len(cur) + len(ln) + 2 > 1024:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{ln}" if cur else ln
    if cur:
        out.append(cur)
    return [(name if i == 0 else f"{name} (далі)", v) for i, v in enumerate(out)]


async def board_embed(w: int) -> discord.Embed | None:
    items = await week_items(w)
    if not items:
        return None
    live = [x for x in items if x["status"] != "cancel"]
    done = sum(1 for x in live if x["state"] == "done")
    pct = round(100 * done / len(live)) if live else 0
    over = now_ms() >= week_end(w)
    color = style.GREEN if live and done == len(live) else (style.GRAY if over else style.GOLD)
    desc = [f"**Виконано {done} з {len(live)}** · `{bar(pct, 14)}` {pct}%", ""]
    desc.append("🏁 **Тиждень завершено.** Підсумок нижче." if over else
                "Подавайте звіти в ЄІС «Сова» → **Завдання тижня** або звичайним службовим звітом — зараховується автоматично після підтвердження.")
    e = discord.Embed(title=f"📋 ЗАВДАННЯ ТИЖНЯ · {week_label(w)}", description="\n".join(desc), color=color, url=site_url())
    e.set_author(name=style.AUTHOR, icon_url=style.LOGO, url=config.SITE_URL)
    e.set_thumbnail(url=style.LOGO)
    nfields = 0
    for k, (cname, ic, _) in CATS.items():
        xs = [x for x in items if x["cat"] == k]
        if not xs:
            continue
        d = sum(1 for x in xs if x["state"] == "done")
        for name, val in _fields(f"{ic} {cname.upper()} · {d}/{len([x for x in xs if x['status'] != 'cancel'])}", [_line(x) for x in xs]):
            if nfields < 22 and len(e) + len(name) + len(val) < 5600:
                e.add_field(name=name, value=val, inline=False)
                nfields += 1
    pts: dict[int, list] = {}
    for x in items:
        for wh in x["who"]:
            s = pts.setdefault(wh["sid"], [wh["name"], 0])
            s[1] += wh["units"] * x["pts"]
    top = sorted(pts.values(), key=lambda v: -v[1])[:5]
    if top and nfields < 24:
        medal = ["🥇", "🥈", "🥉", "4.", "5."]
        e.add_field(name="🏅 НАЙБІЛЬШИЙ ВНЕСОК", value="\n".join(f"{medal[i]} {style.esc(n)} — **{p} б.**" for i, (n, p) in enumerate(top)), inline=False)
    e.set_footer(text=("Підсумок тижня" if over else "Оновлюється автоматично") + " · ЄІС «Сова»", icon_url=style.LOGO)
    e.timestamp = datetime.now(timezone.utc)
    return e


def _view() -> discord.ui.View:
    v = discord.ui.View()
    v.add_item(discord.ui.Button(label="Завдання тижня в «Сові»", url=site_url(), emoji="🦉"))
    return v


async def refresh_board(w: int | None = None):
    """Створити або оновити дошку тижня (одне повідомлення на тиждень). Збій Discord не ламає дій на сайті."""
    async with _board_lock:
        try:
            w = w or core.week_start(0)
            ch = await core.channel("tasks_copy")
            if not ch:
                return
            boards = await db.get_setting("wt_boards", {})
            e = await board_embed(w)
            b = boards.get(str(w))
            if b:
                try:
                    msg = ch.get_partial_message(int(b["msg"])) if str(ch.id) == str(b["ch"]) else None
                    if msg:
                        if e:
                            await msg.edit(embed=e, view=_view())
                        else:
                            await msg.delete()
                            boards.pop(str(w))
                            await db.set_setting("wt_boards", boards)
                        return
                except discord.NotFound:
                    pass
            if not e:
                return
            msg = await ch.send(embed=e, view=_view(), allowed_mentions=discord.AllowedMentions.none())
            try:
                await msg.pin(reason="Дошка завдань тижня")
                old = boards.get(str(w - 7 * core.DAY)) or next((v for k, v in sorted(boards.items()) if int(k) < w), None)
                if old and str(old.get("ch")) == str(ch.id):
                    try:
                        await ch.get_partial_message(int(old["msg"])).unpin(reason="Тиждень завершено")
                    except discord.HTTPException:
                        pass
            except discord.HTTPException:
                pass
            boards[str(w)] = {"ch": str(ch.id), "msg": str(msg.id)}
            boards = dict(sorted(boards.items())[-12:])
            await db.set_setting("wt_boards", boards)
        except Exception:
            log.exception("Завдання тижня: дошка")


def board_link(boards: dict, w: int) -> str | None:
    b = boards.get(str(w))
    g = core.guild()
    return f"https://discord.com/channels/{g.id}/{b['ch']}/{b['msg']}" if b and g else None


async def announce(t: dict, u: dict | None):
    """Сповіщення про нове завдання з пінгом ролі (адмін-панель → Згадки «tasks_copy»)."""
    try:
        ch = await core.channel("tasks_copy")
        if not ch:
            return
        await refresh_board(t["week"])
        x = await present(t)
        cname, ic, color = CATS[x["cat"]]
        lines = [f"## {style.esc(x['title'])}"]
        if x["descr"]:
            lines.append(style.esc(x["descr"])[:1500])
        lines += ["", f"**Категорія:** {ic} {cname}", f"**Ціль:** {x['target']}" + (f" × {style.esc(x['actName'])}" if x["mode"] == "act" else " одиниць"),
                  f"**Бали:** {x['pts']} б. за одиницю (до тижневих балів)", f"**Тиждень:** {week_label(x['week'])}"]
        if u:
            lines.append(f"**Поставив:** {style.esc(_who(u))}")
        lines += ["", "Як виконати: ЄІС «Сова» → **Завдання тижня** → «Подати звіт»" +
                  (" або звичайний службовий звіт цього типу." if x["mode"] == "act" else " (або в формі звіту — пункт «Завдання тижня: …»). Підтверджує керівництво.")]
        e = discord.Embed(title="🆕 НОВЕ ЗАВДАННЯ ТИЖНЯ", description="\n".join(lines)[:4000], color=color, url=site_url(f"tasks/{x['id']}"))
        e.set_author(name=style.AUTHOR, icon_url=style.LOGO, url=config.SITE_URL)
        e.set_footer(text="ЄІС «Сова» · завдання для всієї СБУ", icon_url=style.LOGO)
        v = _view()
        link = board_link(await db.get_setting("wt_boards", {}), t["week"])
        if link:
            v.add_item(discord.ui.Button(label="Дошка тижня", url=link, emoji="📋"))
        await ch.send(embed=e, view=v, **docpost.mentions([], roles=docpost.key_roles("tasks_copy")))
    except Exception:
        log.exception("Завдання тижня №%s: сповіщення", t.get("id"))


async def announce_done(t: dict, p: dict):
    try:
        ch = await core.channel("tasks_copy")
        if not ch:
            return
        who = ", ".join(f"{style.esc(w['name'])} ({w['units']})" for w in p["who"][:8])
        e = discord.Embed(title="✅ ЗАВДАННЯ ТИЖНЯ ВИКОНАНО",
                          description=f"**{style.esc(t['title'])}** — {p['n']}/{t['target']}" + (f"\n\n👤 {who}" if who else ""), color=style.GREEN)
        e.set_author(name=style.AUTHOR, icon_url=style.LOGO, url=config.SITE_URL)
        await ch.send(embed=e, view=_view(), allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        log.exception("Завдання тижня №%s: повідомлення про виконання", t.get("id"))


def touch():
    """Оновити дошку (з невеликою затримкою, щоб серія звітів дала одне редагування)."""
    _dirty.set()


# ---------------------------------------------------------------- тиждень
async def rollover(cur: int):
    """Новий тиждень: дошка минулого — у підсумок, невиконані — «Не виконано», щотижневі — копії на новий тиждень."""
    prev = core.week_start(1)
    await db.run("UPDATE wtasks SET status='fail', updated=? WHERE week<? AND status='open'", now_ms(), cur)
    await refresh_board(prev)
    made = []
    for t in await db.all("SELECT * FROM wtasks WHERE week=? AND repeat=1 AND status NOT IN ('deleted','cancel')", prev):
        if await db.one("SELECT id FROM wtasks WHERE parent=? AND week=?", t["id"], cur):
            continue
        made.append(await db.run("INSERT INTO wtasks(week,cat,title,descr,mode,act,pts,target,status,repeat,parent,by_sid,created,updated) "
                                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", cur, t["cat"], t["title"], t["descr"], t["mode"], t["act"], t["pts"],
                                 t["target"], "open", 1, t["id"], t["by_sid"], now_ms(), now_ms()))
    await register()
    if made:
        await refresh_board(cur)
        await announce_week(cur, len(made))


async def announce_week(w: int, n: int):
    try:
        ch = await core.channel("tasks_copy")
        if not ch:
            return
        link = board_link(await db.get_setting("wt_boards", {}), w)
        e = discord.Embed(title="📋 НОВИЙ ТИЖДЕНЬ — НОВІ ЗАВДАННЯ", color=style.GOLD,
                          description=f"На тиждень **{week_label(w)}** поставлено завдань: **{n}**. Перелік і прогрес — на дошці тижня.")
        e.set_author(name=style.AUTHOR, icon_url=style.LOGO, url=config.SITE_URL)
        v = _view()
        if link:
            v.add_item(discord.ui.Button(label="Дошка тижня", url=link, emoji="📋"))
        await ch.send(embed=e, view=v, **docpost.mentions([], roles=docpost.key_roles("tasks_copy")))
    except Exception:
        log.exception("Завдання тижня: сповіщення про новий тиждень")


async def loop():
    """Дошка оновлюється після звітів (не частіше ніж раз на ~5 с) і раз на 15 хв; щопонеділка — новий тиждень."""
    await asyncio.sleep(60)
    last = 0.0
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
                    await refresh_board(cur)
                    last = loop_t
        except Exception:
            log.exception("Завдання тижня: цикл")
            await asyncio.sleep(30)
