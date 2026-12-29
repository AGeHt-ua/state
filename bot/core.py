"""Ядро «Сови»: доступ, звіти, рапорти, файли, картки в Discord. Рішення ухвалюються на сайті, Discord — оформлений журнал."""
import hashlib
import hmac
import io
import json
import re
import logging
import secrets
import time
import asyncio
from datetime import datetime, timedelta, timezone

import discord

import config
import overrides as ov
import review
import style
from db import db, now_ms
from roles import (ALL_SBU_ROLES, CURATOR_ROLE, DEPTS, OPS_DEPTS, PRESS_ROLE, RANK_ROLES, RANKS, SBU_ROLE, SENIOR_FROM, SENIOR_ROLE,
                   nickname, rank_name, resolve, roles_for)

log = logging.getLogger("sova")
bot: discord.Client | None = None
DAY = 86_400_000

from kyivtz import TZ  # Київ завжди (і без tzdata на хостингу)

# ---------------------------------------------------------------- довідники
ACTS = {  # id: (назва, бали, відділи або "all"/"instr", потрібні статті)
    "arrest":    ("Процесуальне затримання", 3, "all", True),
    "warrant":   ("Затримання за ОРД-АРЕШТ", 5, "all", True),
    "patrol":    ("Патрулювання (за 30 хв)", 1, "all", False),
    "patrol2":   ("Посилений патруль", 3, "all", False),
    "checkpoint": ("Блокпост", 2, "all", False),
    "vzh":       ("ВЗХ", 2, "all", False),
    "lect":      ("Лекція", 2, "all", False),
    # колишній «Лекція або тренування» (3 б., інструктори): ключ той самий, щоб старі звіти й бали не змінились
    "lecture":   ("Тренування", 3, "all", False),
    "interrog":  ("Вербальний допит з протоколом", 2, ["orv", "atc", "alpha", "vvb", "lead"], False),
    "covert":    ("Негласний захід / впровадження", 6, ["orv", "atc"], False),
    "raid":      ("Рейд або спецоперація", 6, ["orv", "atc", "alpha", "deb", "lead"], False),
    "escort":    ("Охорона свідка, судді або конвой", 4, ["alpha"], False),
    "supply":    ("Супровід поставки", 3, ["orv", "atc", "alpha", "deb", "vvb", "vkpp", "lead"], False),
    "block":     ("Блокування рахунку за КФ", 4, ["deb"], False),
    "fin":       ("Фінансовий моніторинг (звіт)", 3, ["deb"], False),
    "check":     ("Службова перевірка ВВБ", 5, ["vvb"], False),
    "interview": ("Співбесіда з кандидатом", 2, "instr", False),
    "exam":      ("Прийнятий залік у стажера", 2, "instr", False),
    "gov":       ("Оголошення в державну хвилю", 1, ["press"], False),
    "pr":        ("Брифінг або медіаматеріал", 3, ["press"], False),
    "other":     ("Інше (свій тип дії)", 1, "all", False),
    "arrest_p":  ("Участь у затриманні (напарник)", 2, "all", False),
    "warrant_p": ("Участь у затриманні за ОРД-АРЕШТ (напарник)", 4, "all", False),
}
# Затримання оформлюють лише протоколом (protocols.py): звіт автора з'являється, коли протокол
# затверджено. Повні бали — ініціатору затримання (хто посадив у ІТТ; не вказано — автор), решті «участь» — на 1 бал менше (coef).
PZ_ACTS = {"arrest": "arrest_p", "warrant": "warrant_p"}
# «Інше»: виконавець сам описує дію, а бали (1–6) ставить той, хто перевіряє звіт.
# Оцінка зберігається в qty при коефіцієнті 1 — тож тижневі бали, премії й підвищення рахуються як завжди.
OTHER, OTHER_MAX = "other", 6
BUILTIN_ACTS = dict(ACTS)
# Пункти звітів, додані в адмін-панелі (налаштування «acts_custom»): {key: {n, p, d, art, off}}.
# Вони вливаються прямо в ACTS. off=True — пункт видалено, але старі звіти з ним ще є: назва лишається, нові звіти не подаються.
ACTS_NEVER = {OTHER, *PZ_ACTS.values()}  # ніколи не обирають ні у звіті, ні в завданнях
ACTS_OFF: set[str] = set(ACTS_NEVER)  # «Інше» прибрано (2026-12-03): нові звіти не подаються, старі лишаються й перевіряються як були
ACT_DEPTS = ("orv", "deb", "atc", "alpha", "vvb", "vkpp", "academy", "press", "lead")


async def load_custom_acts():
    custom = await db.get_setting("acts_custom", {})
    for k in [k for k in ACTS if k not in BUILTIN_ACTS]:
        del ACTS[k]
    ACTS_OFF.clear()
    ACTS_OFF.update(ACTS_NEVER)
    for k, v in custom.items():
        if k in BUILTIN_ACTS:
            continue
        ACTS[k] = (v["n"], int(v["p"]), v["d"], bool(v.get("art")))
        if v.get("off"):
            ACTS_OFF.add(k)
    import wtasks  # власні завдання тижня — теж пункти звітів («wt<номер>»)
    await wtasks.register()


RAP_TYPES = {"promo": "Рапорт на підвищення", "vac": "Рапорт на відпустку",
             "dismiss": "Рапорт на звільнення (ПСЖ)", "transfer": "Рапорт на переведення між відділами",
             "assign": "Рапорт про розподіл до підрозділу", "refund": "Рапорт на відшкодування коштів"}


class Fail(Exception):
    """Помилка, яку можна показати людині як є."""
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# Одне рішення щодо документа за раз: кнопка в Discord і сайт (або два кліки) інакше обидва проходили перевірку
# «ще на розгляді» й застосовували наслідки двічі (подвійне списання балів, «відхилено» після «погоджено» тощо).
import functools
import weakref
_doc_locks: "weakref.WeakValueDictionary[tuple, asyncio.Lock]" = weakref.WeakValueDictionary()


def doc_lock(kind: str, rid) -> asyncio.Lock:
    lock = _doc_locks.get((kind, rid))
    if lock is None:
        lock = _doc_locks[(kind, rid)] = asyncio.Lock()
    return lock


def serialized(kind: str, pos: int = 1):
    """Декоратор: виклики з тим самим номером документа (позиційний аргумент pos) виконуються по черзі."""
    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(*a, **k):
            async with doc_lock(kind, a[pos]):
                return await fn(*a, **k)
        return wrapper
    return deco


def week_start(offset: int = 0) -> int:
    now = datetime.now(TZ)
    d = now.date() - timedelta(days=now.weekday() + 7 * offset)  # київський понеділок, 00:00 (з урахуванням переходу на літній час)
    return int(datetime(d.year, d.month, d.day, tzinfo=TZ).timestamp() * 1000)


def has_role(u: dict, role_id: int) -> bool:
    hit = _roles_cache.get(str(u.get("discord_id")))
    return bool(hit and hit[1] and role_id in hit[1])


def act_allowed(u: dict, act_id: str) -> bool:
    if act_id not in ACTS or act_id in ACTS_OFF or act_id in PZ_ACTS:
        return False
    _, _, depts, _ = ACTS[act_id]
    if u["rank"] == 1:
        return act_id in ("patrol", "lecture", "lect", "vzh")
    if depts == "all":
        return True
    if depts == "instr":
        return u["rank"] == 8 or u["rank"] >= 11 or has_dept_role(u, "vkpp")
    if "press" in depts and (u["dept"] == "press" or has_role(u, PRESS_ROLE)):  # прес-служба позаштатна
        return True
    return any(d == u["dept"] or (d in DEPTS and DEPTS[d]["role"] and has_dept_role(u, d)) for d in depts)


async def coef() -> dict:
    saved = await db.get_setting("coef", {})
    c = {k: int(saved.get(k, v[1])) for k, v in ACTS.items()} | {OTHER: 1}
    return c | {p: max(0, c[a] - 1) for a, p in PZ_ACTS.items()}


def act_name(a: dict) -> str:
    """Назва дії зі звіту: для «Інше» — те, що вписав виконавець."""
    if a.get("type") == OTHER and a.get("custom"):
        return a["custom"]
    return ACTS[a["type"]][0] if a.get("type") in ACTS else str(a.get("type") or "—")


async def week_points(sid: int, offset: int = 0) -> int:
    ws = week_start(offset)
    rows = await db.all("SELECT type, qty FROM acts WHERE by_sid=? AND status='ok' AND t>=? AND t<?", sid, ws, ws + 7 * DAY)
    c = await coef()
    return sum(c.get(r["type"], 0) * (r["qty"] or 1) for r in rows) + await review.points(sid, ws, ws + 7 * DAY)


async def week_points_all(offset: int = 0) -> dict[int, int]:
    """Бали тижня всіх одразу (один запит замість запиту на кожного співробітника)."""
    ws = week_start(offset)
    rows = await db.all("SELECT by_sid, type, SUM(COALESCE(qty,1)) AS n FROM acts WHERE status='ok' AND t>=? AND t<? GROUP BY by_sid, type",
                        ws, ws + 7 * DAY)
    c = await coef()
    out: dict[int, int] = {}
    for r in rows:
        out[r["by_sid"]] = out.get(r["by_sid"], 0) + c.get(r["type"], 0) * r["n"]
    for sid, p in (await review.points_all(ws, ws + 7 * DAY)).items():  # бали керівників за перевірку документів
        out[sid] = out.get(sid, 0) + p
    return out


# ---------------------------------------------------------------- паролі й сесії
def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2$200000${salt.hex()}${digest.hex()}"


def check_password(pw: str, stored: str | None) -> bool:
    try:
        _, it, salt, digest = (stored or "").split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(calc.hex(), digest)
    except ValueError:
        return False


def new_password() -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(10))


async def new_session(sid: int) -> str:
    raw = secrets.token_urlsafe(32)
    t = now_ms()
    await db.run("INSERT INTO sessions(token_hash,sid,created,expires) VALUES(?,?,?,?)",
                 hashlib.sha256(raw.encode()).hexdigest(), sid, t, t + config.SESSION_DAYS * DAY)
    return raw


async def session_user(raw: str | None) -> dict | None:
    if not raw:
        return None
    row = await db.one("SELECT sid, expires FROM sessions WHERE token_hash=?", hashlib.sha256(raw.encode()).hexdigest())
    if not row or row["expires"] < now_ms():
        return None
    return await db.one("SELECT * FROM users WHERE sid=?", row["sid"])


async def end_session(raw: str):
    await db.run("DELETE FROM sessions WHERE token_hash=?", hashlib.sha256(raw.encode()).hexdigest())


# ---------------------------------------------------------------- Discord-ролі
_roles_cache: dict[str, tuple[float, set[int] | None]] = {}


def guild() -> discord.Guild | None:
    """Сервер СБУ: з GUILD_ID, а якщо його не задано — єдиний сервер, де є бот."""
    if not bot:
        return None
    if config.GUILD_ID:
        return bot.get_guild(config.GUILD_ID)
    return bot.guilds[0] if len(bot.guilds) == 1 else None


async def member_of(discord_id: str | int, fresh: bool = False) -> discord.Member | None:
    """Учасник сервера СБУ. fresh=True — завжди свіжі дані з Discord: без Server Members Intent
    бот не отримує подій про зміну ролей, і його локальна копія учасника застаріває."""
    g = guild()
    if not g:
        raise Fail("Бот ще не підключився до Discord. Спробуйте за хвилину.", 503)
    m = None if fresh else g.get_member(int(discord_id))
    if m:
        return m
    try:
        return await g.fetch_member(int(discord_id))
    except discord.NotFound:
        return None


class DiscordDown(Fail):
    """Discord недоступний (бот ще не підключився, перебій, обмеження запитів) — а свіжих ролей у кеші немає."""
    def __init__(self, msg: str = "Discord тимчасово не відповідає. Спробуйте за хвилину."):
        super().__init__(msg, 503)


ROLES_FRESH, ROLES_STALE_OK = 60, 15 * 60  # секунд: звичайне оновлення ролей / скільки довіряти кешу під час збою Discord


async def member_roles(discord_id: str, fresh: bool = False) -> set[int] | None:
    hit = _roles_cache.get(discord_id)
    if hit and not fresh and time.time() - hit[0] < ROLES_FRESH:
        return hit[1]
    try:
        m = await asyncio.wait_for(member_of(discord_id, fresh=True), 5)
    except (discord.HTTPException, Fail, asyncio.TimeoutError) as ex:
        if isinstance(ex, Fail) and ex.status != 503:
            raise
        # Discord перевантажений, обмежив запити чи бот ще не підключився: працюємо з останніми відомими ролями, а не валимо сайт
        if hit and time.time() - hit[0] < ROLES_STALE_OK:
            log.warning("Discord не відповів (%s) — ролі %s з кешу", getattr(ex, "status", type(ex).__name__), discord_id)
            return hit[1]
        raise DiscordDown()
    roles = {r.id for r in m.roles} if m else None
    _roles_cache[discord_id] = (time.time(), roles)
    return roles


async def access(u: dict, fresh: bool = False) -> dict:
    """Звіряє ролі в Discord і синхронізує картку співробітника."""
    if u["status"] == "dismissed":
        return {"ok": False, "why": "Співробітника звільнено"}
    if u["status"] == "removed":
        return {"ok": False, "why": "Обліковий запис видалено: вас немає на Discord-сервері СБУ"}
    if u.get("blocked"):
        return {"ok": False, "why": "Доступ до сайту заблоковано адміністратором"}
    if not u["discord_id"]:
        return {"ok": False, "why": "Обліковий запис не прив'язано до Discord"}
    try:
        roles = await member_roles(u["discord_id"], fresh)
    except DiscordDown:
        # Discord недоступний і ролей у кеші немає (напр. одразу після перезапуску): пускаємо за карткою в базі,
        # щоб кабінет працював; ролі звіримо, щойно Discord відповість
        log.warning("Discord недоступний — доступ №%s за карткою в базі", u["sid"])
        return {"ok": True, "rank": u["rank"], "dept": u["dept"], "degraded": True}
    if roles is None:
        return {"ok": False, "why": "Вас немає на Discord-сервері СБУ"}
    a = await apply_roles(u, roles)
    if a.get("changed"):
        try:
            await set_nick(u)
        except Exception as ex:  # нікнейм — не привід відмовити у вході
            log.warning("Нікнейм №%s не оновлено: %s", u["sid"], ex)
    return a


async def apply_roles(u: dict, roles: set[int]) -> dict:
    """Ролі в Discord — джерело правди: звання й відділ у картці приводяться до них (без входу людини на сайт)."""
    a = resolve(roles)
    if a["ok"] and (a["rank"] != u["rank"] or a["dept"] != u["dept"]):
        since = now_ms() if a["rank"] != u["rank"] else u["since"]
        await db.run("UPDATE users SET rank=?, dept=?, since=? WHERE sid=?", a["rank"], a["dept"], since, u["sid"])
        await db.audit(0, "Синхронізація з Discord", u["sid"],
                       f"{rank_name(u['rank'])} / {DEPTS.get(u['dept'], {}).get('s', u['dept'])} → {rank_name(a['rank'])} / {DEPTS[a['dept']]['s']}")
        u.update(rank=a["rank"], dept=a["dept"], since=since)
        a["changed"] = True
    if a["ok"] and a["dept"] not in ("curator", "prosecutor") and u.get("discord_id") and \
            (a["rank"] >= SENIOR_FROM) != (SENIOR_ROLE in roles):
        _senior_fix(u, a["rank"] >= SENIOR_FROM)
    return a


_senior_tries: dict[int, float] = {}


def _senior_fix(u: dict, give: bool):
    """Роль «Старший склад» має відповідати званню (11+). Звання часто міняють прямо в Discord — тоді бот
    сам доводить цю роль під час звичайної звірки ролей. Не частіше разу на 10 хв на людину (якщо бракує прав — не спамимо)."""
    sid = u["sid"]
    if time.time() - _senior_tries.get(sid, 0) < 600:
        return
    _senior_tries[sid] = time.time()

    async def run():
        try:
            m = await member_of(u["discord_id"], fresh=True)
            r = m.guild.get_role(SENIOR_ROLE) if m else None
            if not r or (r in m.roles) == give:
                return
            why = "Сова: старший склад за званням" if give else "Сова: звання нижче старшого складу"
            await (m.add_roles(r, reason=why) if give else m.remove_roles(r, reason=why))
            _roles_cache.pop(str(u["discord_id"]), None)
            log.info("Старший склад: %s %s (№%s)", "видано" if give else "знято", u.get("name"), sid)
        except discord.Forbidden:
            log.warning("Немає прав на роль «Старший склад» — роль бота має стояти вище за неї")
        except Exception as ex:
            log.warning("Роль «Старший склад» для №%s: %s", sid, ex)

    asyncio.get_running_loop().create_task(run())


async def set_nick(u: dict, member: discord.Member | None = None) -> bool:
    """Ставить нікнейм «Звання | Ім'я Прізвище | Static ID». Потрібне право бота «Керувати нікнеймами»."""
    if u.get("status") == "dismissed" or not u.get("discord_id") or u.get("dept") in ("prosecutor", "curator"):
        return False
    m = member or await member_of(u["discord_id"], fresh=True)
    if not m:
        return False
    if "callsign" not in u:  # картку могли зібрати без позивного — беремо з бази
        row = await db.one("SELECT callsign FROM users WHERE sid=?", u["sid"])
        u = {**u, "callsign": row["callsign"] if row else None}
    nick = nickname(u["rank"], u["name"], u["sid"], u.get("dept"), u.get("callsign"))
    if m.nick == nick:
        return True
    try:
        await m.edit(nick=nick, reason="Сова: службовий нікнейм")
        return True
    except discord.Forbidden:
        log.warning("Не можу змінити нікнейм %s: немає права «Керувати нікнеймами» або роль учасника вища за роль бота", m)
        return False


# після будь-якої зміни ролей ботом — одразу оновити штатну структуру й картки (підписується api.py)
ROLES_CHANGED: list = []


def roles_changed():
    import asyncio
    for cb in ROLES_CHANGED:
        asyncio.get_running_loop().create_task(cb())


# Коли Сова востаннє сама змінила звання / відділ людини (наказ, рапорт, стягнення).
# Поки свіже — фонова синхронізація НЕ бере звання з Discord назад у картку (інакше старі ролі «відкочували» щойно підписаний наказ).
CARD_TOUCH: dict[int, float] = {}
CARD_TRUST_S = 15 * 60


def card_fresh(sid: int) -> bool:
    return time.time() - CARD_TOUCH.get(sid, 0) < CARD_TRUST_S


def _role_diff(u: dict, m: discord.Member) -> tuple[set[int], set[int]]:
    """Яких ролей СБУ бракує (add) і які зайві (remove) — відносно картки."""
    have = {r.id for r in m.roles} & ALL_SBU_ROLES
    want = set() if u["status"] == "dismissed" else roles_for(u["rank"], u["dept"])
    # керівництво й начальники відділів (можуть вести два відділи) зберігають ролі відділів; прес-служба — позаштатна, роль не чіпаємо
    keep_dept = u["dept"] == "lead" or (u["rank"] >= 12 and u["status"] != "dismissed")
    remove = {r for r in have - want if not (keep_dept and r in {DEPTS[d]["role"] for d in OPS_DEPTS})}
    if u["status"] != "dismissed":
        remove.discard(PRESS_ROLE)
    return want - have, remove


async def sync_roles(u: dict, reason: str, *, extra_add: set[int] | None = None, extra_remove: set[int] | None = None,
                     notify: bool = True) -> dict:
    """Приводить ролі в Discord до картки (після підвищення, переведення, звільнення) — із суворою перевіркою:
    щоразу свіжі ролі з Discord (не кеш бота), після змін — повторне читання й до 3 спроб.
    Повертає {"ok", "missing", "extra", "error"}: чого так і не вдалося досягти (назви ролей)."""
    res = {"ok": True, "missing": [], "extra": [], "error": None}
    if not u.get("discord_id"):
        return res
    CARD_TOUCH[u["sid"]] = time.time()
    extra_add, extra_remove = set(extra_add or ()), set(extra_remove or ()) - set(extra_add or ())
    m = None
    for attempt in range(3):
        m = await member_of(u["discord_id"], fresh=True)  # без Server Members Intent кеш учасника застаріває — лише свіжі дані
        if not m:
            res.update(ok=False, error="Людини немає на сервері Discord")
            break
        add, remove = _role_diff(u, m)
        cur = {r.id for r in m.roles}
        add |= extra_add - cur
        remove = (remove | (extra_remove & cur)) - extra_add
        if not add and not remove:
            res.update(ok=True, missing=[], extra=[], error=None)
            break
        g = m.guild
        names = lambda ids: [(g.get_role(r).name if g.get_role(r) else str(r)) for r in ids]
        res.update(ok=False, missing=names(add), extra=names(remove))
        if attempt == 2:
            break
        try:
            if add:
                await m.add_roles(*[g.get_role(r) for r in add if g.get_role(r)], reason=reason)
            if remove:
                await m.remove_roles(*[g.get_role(r) for r in remove if g.get_role(r)], reason=reason)
        except discord.Forbidden:
            res["error"] = "Боту бракує прав: його роль має стояти вище за ролі СБУ, і потрібне право «Керувати ролями»"
            log.warning("Немає прав змінити ролі %s — роль бота має бути вище ролей СБУ", m)
            break
        except discord.HTTPException as ex:
            res["error"] = f"Discord не прийняв зміну ролей: {ex}"
            log.warning("Ролі %s: %s", m, ex)
        await asyncio.sleep(1.5 * (attempt + 1))
    if not res["ok"]:
        log.warning("Ролі %s (№%s) не збігаються з карткою: бракує %s, зайві %s%s", u.get("name"), u["sid"],
                    res["missing"], res["extra"], f" — {res['error']}" if res["error"] else "")
    if m:
        res["nick"] = await set_nick(u, await member_of(u["discord_id"], fresh=True))
    _roles_cache.pop(str(u["discord_id"]), None)
    CARD_TOUCH[u["sid"]] = time.time()
    if notify:
        roles_changed()
    return res


def roles_problem(res: dict | None) -> str | None:
    """Текст для сайту, якщо ролі не вдалося привести до наказу."""
    if not res or res.get("ok"):
        return None
    parts = [res["error"]] if res.get("error") else []
    if res.get("missing"):
        parts.append("не додано: " + ", ".join(res["missing"]))
    if res.get("extra"):
        parts.append("не знято: " + ", ".join(res["extra"]))
    return "Звання в Сові змінено, але ролі в Discord не збігаються — " + "; ".join(parts) + ". Перевірте ролі вручну або натисніть ⟳ у адмін-панелі."


# ---------------------------------------------------------------- права
def is_curator(u: dict) -> bool:
    """Куратор СБУ: окремий прихований обліковий запис (dept curator) або співробітник із роллю куратора."""
    return u.get("dept") == "curator" or bool(u.get("curator")) or has_role(u, CURATOR_ROLE)


def is_admin(u: dict) -> bool:
    """Адмін-панель: Голова СБУ та Куратор."""
    return is_curator(u) or (u["rank"] == 15 and u.get("dept") == "lead")


def _mgmt_act(actor: dict, a: dict) -> bool | None:
    """Начальник управління (13) бачить і перевіряє звіти лише відділів свого управління
    (адмін-панель → «Управління», інакше — за ролями відділів у Discord; з ВКПП — і Академія). Для інших звань — None."""
    if actor["rank"] != 13:
        return None
    import depts  # depts імпортує core — лише тут, не на рівні модуля
    return bool(a["dept"]) and a["dept"] in depts.mgmt_depts(actor)


def can_approve_act(actor: dict, a: dict) -> bool:
    if a["by_sid"] == actor["sid"] or a["status"] != "wait":
        return False
    import wtasks  # власне завдання тижня — підтверджує керівництво, що ставить завдання; звичайний звіт — як завжди, навіть якщо рахується в завдання
    if wtasks.is_task_type(a["type"]):
        return wtasks.approver_ok(actor)
    if (m := _mgmt_act(actor, a)) is not None:
        return m
    if actor["rank"] >= ov.P("act_any"):
        return True
    if a["dept"] == "academy":
        return actor["rank"] == 8 or (actor["rank"] >= ov.P("act_dept") and has_dept_role(actor, "vkpp"))
    if a["dept"] == "press":  # звіти позаштатної прес-служби перевіряє керівництво
        return False
    # керівник групи і вище свого відділу; начальник, що веде два відділи, — обох
    return actor["rank"] >= ov.P("act_dept") and has_dept_role(actor, a["dept"])


def can_view_act(actor: dict, a: dict) -> bool:
    """Повний звіт бачать автор, керівництво (14+), начальник управління — своїх відділів,
    і керівники підрозділу звіту (з роллю відділу; Академія — інструктори й ВКПП)."""
    if a["by_sid"] == actor["sid"]:
        return True
    if (m := _mgmt_act(actor, a)) is not None:
        return m
    if actor["rank"] >= ov.P("act_any"):
        return True
    if a["dept"] == "academy":
        return actor["rank"] == 8 or (actor["rank"] >= ov.P("act_dept") and has_dept_role(actor, "vkpp"))
    return actor["rank"] >= ov.P("act_dept") and bool(a["dept"]) and has_dept_role(actor, a["dept"])


# Рапорти з візами: переведення — начальник «звідки» → начальник «куди» → Голова або заступник;
# розподіл випускника Академії — Начальник академії (ВКПП) → начальник відділу, куди проситься
STAGES = {"transfer": ("from", "to"), "assign": ("from", "to")}  # начальник «звідки» → начальник «куди» → ролі міняються одразу
TRANSFER_STAGES = STAGES["transfer"]


def head_of(u: dict, dept: str | None) -> bool:
    dept = "vkpp" if dept == "academy" else dept  # Начальник академії — начальник ВКПП
    return bool(dept) and u["rank"] == 12 and (u["dept"] == dept or has_dept_role(u, dept))


def lead_of(u: dict, dept: str | None) -> bool:
    """Віза на переведення / розподіл: начальник відділу або його заступник (з роллю відділу)."""
    dept = "vkpp" if dept == "academy" else dept
    return bool(dept) and u["rank"] in (11, 12) and (u["dept"] == dept or has_dept_role(u, dept))


def transfer_stage(r: dict) -> str:
    return json.loads(r["data"] or "{}").get("stage", "from")


def can_approve_rap(actor: dict, r: dict) -> bool:
    if r["by_sid"] == actor["sid"] or r["status"] != "wait":
        return False
    if r["type"] in STAGES:
        st = transfer_stage(r)
        if actor["rank"] >= ov.P("rap_override"):  # Голова й заступник можуть поставити візу й за відсутності начальника відділу
            return True
        return (st == "from" and lead_of(actor, r["dept"])) or (st == "to" and lead_of(actor, json.loads(r["data"] or "{}").get("to")))
    if r["type"] == "refund":  # відшкодування з бюджету СБУ — Голова або Заступник
        return actor["rank"] >= ov.P("rap_override") and not actor.get("curator_ro")
    if r["type"] == "vac":  # відпустку погоджує начальник або заступник начальника свого відділу (Голова й заступник — за відсутності)
        if actor["rank"] >= ov.P("rap_override"):
            return True
        dept = "vkpp" if r["dept"] == "academy" else r["dept"]
        return bool(dept) and actor["rank"] in (11, 12) and (actor["dept"] == dept or has_dept_role(actor, dept))
    # Усі кадрові рапорти розглядає ВКПП або керівництво (Начальник управління, Заступник Голови, Голова)
    return actor["rank"] >= ov.P("rap_hr") or has_dept_role(actor, "vkpp")


def has_dept_role(u: dict, dept: str) -> bool:
    """Чи є в людини роль відділу (з кешу ролей; навіть якщо основний відділ у картці інший)."""
    if u.get("dept") == dept:
        return True
    hit = _roles_cache.get(str(u.get("discord_id")))
    # у рапорті на підвищення «to» — звання, а не відділ
    return bool(hit and hit[1] and dept in DEPTS and DEPTS[dept]["role"] in hit[1])


async def promo_check(u: dict) -> dict | None:
    import promo  # єдина система підвищення за балами (налаштування — адмін-панель)
    return await promo.check(u)


# ---------------------------------------------------------------- канали
CHANNEL_KEYS = [k for k in DEPTS if DEPTS[k]["channel"]] + ["audit", "files", "backups", "log"]


async def channel(key: str) -> discord.TextChannel | None:
    if bot is None or not bot.is_ready():  # Discord ще не підключено — повідомлення пропускаємо, дія не падає
        return None
    ids = await db.get_setting("channels", {})
    cid = ov.channels.get(key) or config.CHANNELS.get(key) or ids.get(key)  # спершу — з адмін-панелі
    if not cid:
        return None
    ch = bot.get_channel(int(cid))
    if ch is None:
        try:
            ch = await bot.fetch_channel(int(cid))
        except (discord.HTTPException, ValueError):
            return None
    return ch


async def ensure_channels(g: discord.Guild):
    """Створює категорію й канали «Сови», якщо їх немає. Видимість — за ролями."""
    ids = await db.get_setting("channels", {})
    cat_id = ids.get("_category")
    category = g.get_channel(int(cat_id)) if cat_id else None
    if category is None:
        category = discord.utils.get(g.categories, name=config.CATEGORY_NAME) or await g.create_category(
            config.CATEGORY_NAME, reason="Сова: канали кабінету",
            overwrites={g.default_role: discord.PermissionOverwrite(view_channel=False),
                        g.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True,
                                                          attach_files=True, read_message_history=True, manage_messages=True)})
        ids["_category"] = str(category.id)

    def role(rid):
        return g.get_role(rid)

    lead_roles = [role(r) for r in RANK_ROLES[12:]]
    see = discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=False)
    names = {k: v["channel"] for k, v in DEPTS.items()} | {"audit": "сова-кадровий-аудит", "files": "сова-сховище-файлів", "backups": "сова-бекапи", "log": "сова-журнал"}
    for key in CHANNEL_KEYS:
        if key in config.CHANNELS:  # наявний канал сервера, нічого не створюємо
            if not g.get_channel(config.CHANNELS[key]):
                log.warning("Канал %s (%s) не знайдено або бот його не бачить", key, config.CHANNELS[key])
            continue
        existing = g.get_channel(int(ids[key])) if ids.get(key) else None
        if existing:
            continue
        viewers = list(lead_roles)
        if key in OPS_DEPTS:
            viewers.append(role(DEPTS[key]["role"]))
        elif key == "academy":
            viewers += [role(DEPTS["vkpp"]["role"]), role(RANK_ROLES[7]), role(RANK_ROLES[0]), role(RANK_ROLES[1])]
        elif key == "press":
            viewers.append(role(PRESS_ROLE))
        elif key in ("audit", "log"):
            viewers += [role(RANK_ROLES[11]), role(DEPTS["vkpp"]["role"])]
        elif key in ("files", "backups"):
            viewers = [role(RANK_ROLES[14])]
        overwrites = {g.default_role: discord.PermissionOverwrite(view_channel=False),
                      g.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True,
                                                        attach_files=True, read_message_history=True)}
        for r in viewers:
            if r:
                overwrites[r] = see
        ch = await g.create_text_channel(names[key], category=category, overwrites=overwrites, reason="Сова: канали кабінету")
        ids[key] = str(ch.id)
        log.info("Створено канал #%s", ch.name)
    await db.set_setting("channels", ids)


# ---------------------------------------------------------------- картки
async def user(sid: int) -> dict | None:
    return await db.one("SELECT * FROM users WHERE sid=?", sid)


def who(u: dict | None) -> str:
    return f"{u['name']} · №{u['sid']}" if u else "—"


async def state_line(status: str, reviewer_sid: int | None, reviewed: int | None, ok_word: str = "Погоджено",
                     wait_word: str = "На розгляді") -> tuple[str, int]:
    """Рядок стану документа для картки і її колір: хто й коли ухвалив рішення."""
    if status == "wait":
        return f"🕓 {wait_word}", style.GOLD
    rev = await user(reviewer_sid) if reviewer_sid else None
    tail = (f" · {style.esc(rev['name'])}" if rev and status != "cancel" else "") + f" · {style.when(reviewed)}"
    if status == "ok":
        return f"✅ {ok_word}{tail}", style.GREEN
    if status == "rej":
        return f"⛔ Відмовлено{tail}", style.RED
    if status == "cancel":
        return f"↩ Відкликано виконавцем{tail}", style.GRAY
    if status == "deleted":
        return f"🗑 Документ видалено{tail}", style.DARK
    return status, style.GRAY


def dept_name(d: str | None) -> str:
    return DEPTS.get(d or "", DEPTS["lead"])["n"]


async def file_links(fids: list) -> str:
    """Посилання на файли-докази у сховищі «Сови» (Discord)."""
    g, out = guild(), []
    for i, fid in enumerate(fids or [], 1):
        f = await db.one("SELECT ch_id, msg_id, filename FROM files WHERE id=?", fid)
        if f and g:
            name = (f["filename"] or f"Файл {i}")[:40].replace("[", "(").replace("]", ")")  # у тексті посилання екранування видно як «\_»
            out.append(f"[📎 {name}](https://discord.com/channels/{g.id}/{f['ch_id']}/{f['msg_id']})")
    return "\n".join(out)


async def materials(urls: list | str | None = None, fids: list | None = None) -> str:
    """Матеріали документа для поля картки: веб-посилання (відео, відкат) і файли зі сховища «Сови» — клікабельно.
    Ліміт поля Discord — 1024 символи: що не влізло, підсумовується рядком «…ще N»."""
    urls = [urls] if isinstance(urls, str) else list(urls or [])
    lines = []
    for u in urls:
        u = str(u or "").strip()
        if u.startswith(("http://", "https://")):
            host = u.split("/")[2].removeprefix("www.")[:40]
            lines.append(f"[▶ {host}]({u})")
    if links := await file_links(fids or []):
        lines += links.split("\n")
    out = ""
    for i, ln in enumerate(lines):
        if len(out) + len(ln) + 12 > 1024:
            return out + f"\n…ще {len(lines) - i}"
        out += ("\n" if out else "") + ln
    return out


async def act_embed(a: dict) -> discord.Embed:
    author = await user(a["by_sid"]) or {"name": "—", "sid": a["by_sid"], "rank": 1}
    pts = (await coef()).get(a["type"], 0) * (a["qty"] or 1)
    other = a["type"] == OTHER
    arts = json.loads(a["arts"] or "[]")
    state, color = await state_line(a["status"], a["reviewer"], a["reviewed"], "Підтверджено", "На перевірці")
    ev = await materials(a["evidence"], json.loads(a["files"] or "[]"))
    return style.card(style.doc_no("ЗВТ", a["id"]), "Службовий звіт", state, color, t=a["t"], fields=[
        ("Від", style.person(author)),
        ("Підрозділ", dept_name(a["dept"])),
        ("Дія", style.esc(act_name(a)) + (" · інше" if other else f" ×{a['qty']}" if (a["qty"] or 1) > 1 else "")),
        ("Час події", style.when(a["t"])),
        ("Бали", f"оцінить перевіряючий (1–{OTHER_MAX})" if other and a["status"] == "wait" else "—" if other and a["status"] != "ok" else str(pts)),
        ("Статті КК", style.esc(", ".join(arts))),
        ("Фігурант", style.esc(a["subj"][:100]) if a["subj"] else None),
        ("Матеріали", ev, False),
        ("Причина відмови", style.esc(a.get("rej_note") or "")[:1000] if a["status"] == "rej" and a.get("rej_note") else None, False),
    ])


RAP_HEAD = {"promo": "на підвищення у званні", "vac": "на відпустку", "dismiss": "на звільнення зі служби", "transfer": "на переведення",
            "refund": "на відшкодування витрат"}


def rap_text(r: dict, data: dict) -> str:
    if r["type"] == "promo":
        if "need" in data:
            done = ", ".join(f"{ACTS[k][0].lower()} — {v}" for k, v in (data.get("acts") or {}).items() if k in ACTS)
            return (f"Прошу присвоїти мені чергове спеціальне звання «{rank_name(data['to'])}» у зв'язку з виконанням вимог єдиної системи "
                    f"підвищення: набрано {data['balance']} балів при порозі {data['need']}. Дисциплінарних стягнень не маю."
                    + (f" Підтверджені звіти на поточному званні: {done}." if done else ""))
        return (f"Прошу присвоїти мені чергове спеціальне звання «{rank_name(data['to'])}» у зв'язку з виконанням "
                f"вимог щодо вислуги. Дисциплінарних стягнень не маю. За поточний тиждень набрано {data.get('points', 0)} "
                f"балів, за минулий — {data.get('points_prev', 0)}.")
    if r["type"] == "vac":
        return (f"Прошу надати мені планову відпустку тривалістю {data.get('days')} діб з {data.get('from') or 'дати погодження'}"
                + (f". Причина: {data['reason']}" if data.get("reason") else "")
                + ". Службове посвідчення, табельну зброю та спецзасоби зобов'язуюсь здати на склад.")
    if r["type"] == "dismiss":
        return ("Прошу звільнити мене зі служби в Службі безпеки штату NG за власним бажанням. "
                + (data.get("reason", "") + " " if data.get("reason") else "")
                + "Жетон, посвідчення, табельну зброю та спорядження зобов'язуюсь здати.")
    if r["type"] == "assign":
        return (f"Прошу розподілити мене після закінчення Академії СБУ до підрозділу {DEPTS[data['to']]['s']} ({DEPTS[data['to']]['n']})"
                + (f". Обґрунтування: {data['reason']}" if data.get("reason") else "") + ".")
    if r["type"] == "refund":
        return (f"Прошу відшкодувати мені власні кошти у сумі ${data.get('amount', 0):,}".replace(",", " ")
                + f", витрачені {data.get('spent') or 'під час служби'} на службові потреби: {data.get('reason', '')}. "
                + "Підтвердні докази додаю до рапорту.")
    if r["type"] == "transfer":
        return (f"Прошу перевести мене з підрозділу {DEPTS[r['dept']]['s']} до підрозділу {DEPTS[data['to']]['s']} "
                f"({DEPTS[data['to']]['n']})" + (f". Обґрунтування: {data['reason']}" if data.get("reason") else "") + ".")
    return data.get("reason", "")


def transfer_label(r: dict, st: str) -> str:
    data = json.loads(r["data"] or "{}")
    return {"from": "начальник академії" if r["dept"] == "academy" else f"начальник {DEPTS.get(r['dept'], DEPTS['lead'])['s']}", "to": f"начальник {DEPTS.get(data.get('to'), DEPTS['lead'])['s']}",
            "chief": "Голова СБУ або заступник"}[st]


def transfer_visas(r: dict) -> str:
    """Візи погодження переведення / розподілу — рядками для поля картки."""
    data = json.loads(r["data"] or "{}")
    cur = data.get("stage", "from")
    visas = {v["stage"]: v for v in data.get("visas", [])}
    out = []
    for st in STAGES[r["type"]]:
        label = transfer_label(r, st)
        label = label[:1].upper() + label[1:]
        v = visas.get(st)
        if v:
            out.append(f"{'✅' if v.get('ok', True) else '⛔'} {label}: {style.esc(v['name'])}")
        elif r["status"] == "wait" and st == cur:
            out.append(f"🕓 {label}: очікує візи")
        else:
            out.append(f"▫️ {label}: —")
    return "\n".join(out)


async def rap_embed(r: dict) -> discord.Embed:
    author = await user(r["by_sid"]) or {"name": "—", "sid": r["by_sid"], "rank": 1}
    data = json.loads(r["data"] or "{}")
    state, color = await state_line(r["status"], r["reviewer"], r["reviewed"])
    t = r["type"]
    fields = [("Від", style.person(author)), ("Підрозділ", dept_name(r["dept"]))]
    if t == "promo":
        fields.append(("Звання", f"{rank_name(int(data.get('to') or 1) - 1)} → {rank_name(int(data.get('to') or 0))}"))
        if "need" in data:
            fields.append(("Бали", f"{data.get('balance')} з {data.get('need')}"))
    elif t == "vac":
        fields.append(("Відпустка", f"{data.get('days')} діб · з {style.esc(data.get('from') or 'дати погодження')}"))
    elif t in STAGES:
        fields.append(("Напрямок", f"{DEPTS.get(r['dept'], DEPTS['lead'])['s']} → {DEPTS.get(data.get('to'), DEPTS['lead'])['s']}"))
        fields.append(("Візи", transfer_visas(r), False))
    elif t == "refund":
        fields.append(("Сума", f"**${data.get('amount', 0):,}**".replace(",", " ")))
    fields.append(("Матеріали", await materials(data.get("evidence"), data.get("files")), False))
    if r["status"] == "rej" and r.get("rej_note"):
        fields.append(("Причина відмови", style.esc(r["rej_note"])[:1000], False))
    return style.card(style.doc_no("РАП", r["id"]), RAP_TYPES.get(t, "Рапорт"), state, color, t=r["t"], fields=fields)


class ActButton(discord.ui.DynamicItem[discord.ui.Button], template=r"sova:act:(?P<id>\d+):(?P<d>ok|rej)"):
    def __init__(self, act_id: int, decision: str):
        super().__init__(discord.ui.Button(
            label="Підтвердити" if decision == "ok" else "Відхилити",
            style=discord.ButtonStyle.success if decision == "ok" else discord.ButtonStyle.danger,
            custom_id=f"sova:act:{act_id}:{decision}"))
        self.act_id, self.decision = act_id, decision

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["d"])

    async def callback(self, interaction: discord.Interaction):
        await button_decision(interaction, "act", self.act_id, self.decision)


class RapButton(discord.ui.DynamicItem[discord.ui.Button], template=r"sova:rap:(?P<id>\d+):(?P<d>ok|rej)"):
    def __init__(self, rap_id: int, decision: str):
        super().__init__(discord.ui.Button(
            label="Погодити" if decision == "ok" else "Відмовити",
            style=discord.ButtonStyle.success if decision == "ok" else discord.ButtonStyle.danger,
            custom_id=f"sova:rap:{rap_id}:{decision}"))
        self.rap_id, self.decision = rap_id, decision

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["d"])

    async def callback(self, interaction: discord.Interaction):
        await button_decision(interaction, "rap", self.rap_id, self.decision)


class ScoreView(discord.ui.View):
    """Оцінка звіту «Інше» з Discord: кнопки 1–6 (видно лише тому, хто перевіряє)."""
    def __init__(self, act_id: int):
        super().__init__(timeout=600)
        for n in range(1, OTHER_MAX + 1):
            b = discord.ui.Button(label=str(n), style=discord.ButtonStyle.success)
            b.callback = self._pick(act_id, n)
            self.add_item(b)

    @staticmethod
    def _pick(act_id: int, n: int):
        async def cb(interaction: discord.Interaction):
            try:
                await decide_act(await actor_from_discord(interaction.user), act_id, "ok", n)
                await interaction.response.edit_message(content=f"Звіт підтверджено: {n} б. Сайт оновлено.", view=None)
            except Fail as e:
                await interaction.response.edit_message(content=str(e), view=None)
        return cb


def decision_view(kind: str, rid: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    cls = ActButton if kind == "act" else RapButton
    v.add_item(cls(rid, "ok"))
    v.add_item(cls(rid, "rej"))
    return v


async def actor_from_discord(member: discord.Member) -> dict:
    u = await db.one("SELECT * FROM users WHERE discord_id=?", str(member.id))
    if not u:
        raise Fail("У вас немає облікового запису в кабінеті «Сова». Зверніться до Голови СБУ.")
    a = await access(u, fresh=True)
    if not a["ok"]:
        raise Fail(a["why"])
    return u


class RejectModal(discord.ui.Modal, title="Причина відмови"):
    """Відмова кнопкою в Discord (старі картки): причина обов'язкова, її побачить автор."""
    reason = discord.ui.TextInput(label="Чому відхилено (побачить автор)", style=discord.TextStyle.paragraph, min_length=3, max_length=500)

    def __init__(self, kind: str, rid: int):
        super().__init__()
        self.kind, self.rid = kind, rid

    async def on_submit(self, interaction: discord.Interaction):
        try:
            actor = await actor_from_discord(interaction.user)
            if self.kind == "act":
                await decide_act(actor, self.rid, "rej", note=str(self.reason.value))
            else:
                await decide_rap(actor, self.rid, "rej", note=str(self.reason.value))
            await interaction.response.send_message("Відхилено. Автор побачить причину на сайті й в особистих.", ephemeral=True)
        except Fail as e:
            await interaction.response.send_message(str(e), ephemeral=True)


async def button_decision(interaction: discord.Interaction, kind: str, rid: int, decision: str):
    if decision != "ok":
        return await interaction.response.send_modal(RejectModal(kind, rid))
    try:
        actor = await actor_from_discord(interaction.user)
        if kind == "act":
            a = await db.one("SELECT * FROM acts WHERE id=?", rid)
            if decision == "ok" and a and a["type"] == OTHER and a["status"] == "wait":
                if not can_approve_act(actor, a):
                    raise Fail("Ви не можете розглядати цей звіт (свій звіт, уже розглянутий або інший відділ).")
                await interaction.response.send_message(f"Звіт «Інше»: оцініть від 1 до {OTHER_MAX} балів.", view=ScoreView(rid), ephemeral=True)
                return
            await decide_act(actor, rid, decision)
        else:
            await decide_rap(actor, rid, decision)
        await interaction.response.send_message("Рішення збережено. Сайт оновлено.", ephemeral=True)
    except Fail as e:
        await interaction.response.send_message(str(e), ephemeral=True)


def mention(key: str | None, users: list | None = None) -> dict:
    """Згадка ролей для документа (config.MENTIONS) і, за потреби, конкретних людей (Discord ID):
    content + дозвіл пінгувати лише їх."""
    ids = (ov.mentions[key] if key in ov.mentions else config.MENTIONS.get(key) or []) if key else []  # адмін-панель має пріоритет
    uids = [int(x) for x in (users or []) if x]
    if not ids and not uids:
        return {"allowed_mentions": discord.AllowedMentions.none()}
    return {"content": " ".join([f"<@{x}>" for x in uids] + [f"<@&{r}>" for r in ids]),
            "allowed_mentions": discord.AllowedMentions(everyone=False, users=[discord.Object(x) for x in uids], roles=[discord.Object(r) for r in ids])}


async def post_card_safe(kind: str, row: dict, tag: str | None = None):
    """Документ уже збережено в базі: збій Discord (права каналу, перебій) не повинен повертати користувачу помилку,
    інакше він подасть удруге і вийде дубль."""
    try:
        await post_card(kind, row, tag=tag)
    except Exception:
        log.exception("Картка %s #%s не надіслана в Discord", kind, row.get("id"))


async def post_card(kind: str, row: dict, tag: str | None = None):
    import docpost  # тут, а не вгорі: docpost сам імпортує core
    special = f"rap:{row['type']}" if kind == "rap" else None
    if kind == "rap" and row["type"] == "transfer":
        special = f"rapdept:{row['dept']}"  # рапорт на переведення — лише в канали начальників відділів (звідки й куди)
    ch = (await channel(special) if special in config.CHANNELS or special in ov.channels else None) or await channel(row["dept"]) or await channel("lead")
    if not ch:
        return
    embed = await (act_embed(row) if kind == "act" else rap_embed(row))
    # згадується той, хто подав документ, ролі, яким він адресований, і роль/відділ, обрані у формі; рішення — лише в ЄІС «Сова»
    sender = await user(row["by_sid"])
    who = [sender["discord_id"]] if sender and sender.get("discord_id") else []
    tags = docpost.mentions(who, tag, docpost.key_roles(f"rap:{row['type']}" if kind == "rap" else None))
    docpost.concerns_field(embed, who, tag)
    link = docpost.link_view(kind, row["id"])  # кнопка «Відкрити в Сові»
    msg = await ch.send(embed=embed, **tags, **({"view": link} if link else {}))
    sent = [msg]
    table = "acts" if kind == "act" else "raps"
    await db.run(f"UPDATE {table} SET ch_id=?, msg_id=? WHERE id=?", str(ch.id), str(msg.id), row["id"])
    if kind == "rap" and row["type"] in STAGES:
        # копії начальникам обох відділів — «звідки» (для Академії — ВКПП) і «куди»
        data = json.loads(row["data"] or "{}")
        copies = []
        for d in dict.fromkeys(["vkpp" if row["dept"] == "academy" else row["dept"], data.get("to")]):
            # канал начальника відділу: з адмін-панелі (Канали) або стандартний; якщо його немає — загальний канал відділу
            c = await channel(f"rapdept:{d}") or await channel(d)
            if not c or c.id == ch.id:
                if not c:
                    log.warning("Копія рапорту: немає каналу для відділу %s (адмін-панель → Канали → «Рапорти на переведення»)", d)
                continue
            try:
                m = await c.send(embed=embed, **tags, **({"view": docpost.link_view(kind, row["id"])} if link else {}))
                copies.append([str(c.id), str(m.id)])
                sent.append(m)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException) as ex:
                log.warning("Копія рапорту в канал відділу %s: %s", d, ex)
        if copies:
            await db.run("UPDATE raps SET copies=? WHERE id=?", json.dumps(copies), row["id"])
    await docpost.register(kind, row["id"], sent, users=who, tag=tag)  # далі сайт додасть картинку аркуша А4


async def refresh_card(kind: str, row: dict):
    if not row.get("msg_id"):
        return
    embed = await (act_embed(row) if kind == "act" else rap_embed(row))
    import docpost
    if await docpost._row(kind, row["id"]):  # картка з картинкою аркуша: оновити, зберігши картинку й «Стосується»
        await docpost.update(kind, row["id"], embed, view=None,
                             ping={"ok": "✅ Погоджено." if kind == "rap" else "✅ Звіт підтверджено.", "rej": "⛔ Відхилено."}.get(row["status"]))
        cards = []
    else:
        cards = [[row["ch_id"], row["msg_id"]], *json.loads(row.get("copies") or "[]")]
    for cid, mid in cards:
        try:  # основна картка й копії в каналах відділів
            ch = bot.get_channel(int(cid)) or await bot.fetch_channel(int(cid))
            await (await ch.fetch_message(int(mid))).edit(embed=embed, view=None)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass
    if row["status"] != "wait":
        reviewer = await user(row["reviewer"]) if row.get("reviewer") else None
        author = await user(row["by_sid"])
        what = act_name(row) if kind == "act" else RAP_TYPES.get(row["type"], "Рапорт")
        await post_log(row["ch_id"], row["msg_id"], style.doc_no("ЗВТ" if kind == "act" else "РАП", row["id"]), what,
                       who(author), row["status"], who(author if row["status"] == "cancel" else reviewer), row.get("reviewed"),
                       f"причина: {row['rej_note']}" if row["status"] == "rej" and row.get("rej_note") else "")


async def delete_doc(u: dict, kind: str, rid: int) -> dict:
    async with doc_lock(kind, rid):
        return await _delete_doc(u, kind, rid)


async def _delete_doc(u: dict, kind: str, rid: int) -> dict:
    """Видалення звіту чи рапорту: автор — свій нерозглянутий/відхилений/відкликаний; Голова й заступник — будь-який (анулювання)."""
    table = "acts" if kind == "act" else "raps"
    row = await db.one(f"SELECT * FROM {table} WHERE id=?", rid)
    if not row or row["status"] == "deleted":
        raise Fail("Документ не знайдено.", 404)
    own = row["by_sid"] == u["sid"] and row["status"] in ("wait", "rej", "cancel")
    if not (own or u["rank"] >= ov.P("docs_manage")):
        raise Fail("Видалити можна власний документ до погодження (або після відмови). Погоджені анулює лише керівництво СБУ.", 403)
    await db.run(f"UPDATE {table} SET status='deleted', reviewer=?, reviewed=? WHERE id=?", u["sid"], now_ms(), rid)
    if kind == "act":
        await db.run("UPDATE acts SET status='deleted', reviewer=?, reviewed=? WHERE parent=?", u["sid"], now_ms(), rid)  # бали напарників
        shared = await db.one("SELECT id FROM protocols WHERE act_id=? AND status!='deleted'", rid)  # файли ще потрібні протоколу
        for fid in [] if shared else json.loads(row["files"] or "[]"):
            try:
                await delete_file(u, fid, force=True)
            except Fail:
                pass
    if row["status"] == "ok":
        await db.audit(u["sid"], "Анульовано документ", row["by_sid"], f"{'ЗВТ' if kind == 'act' else 'РАП'}-{rid:04d}")
    row = await db.one(f"SELECT * FROM {table} WHERE id=?", rid)
    await refresh_card(kind, row)
    return row


async def delete_file(u: dict, fid: str, force: bool = False):
    """Видаляє файл зі сховища (повідомлення в каналі файлів) і з бази. Власник або Голова/заступник."""
    row = await db.one("SELECT * FROM files WHERE id=?", fid)
    if not row:
        raise Fail("Файл не знайдено.", 404)
    if not force and row["uploader"] != u["sid"] and u["rank"] < ov.P("docs_manage"):
        raise Fail("Видалити можна лише власний файл.", 403)
    try:
        ch = bot.get_channel(int(row["ch_id"])) or await bot.fetch_channel(int(row["ch_id"]))
        await (await ch.fetch_message(int(row["msg_id"]))).delete()
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass
    await db.run("DELETE FROM files WHERE id=?", fid)
    _url_cache.pop(fid, None)


async def withdraw(u: dict, kind: str, rid: int) -> dict:
    async with doc_lock(kind, rid):
        return await _withdraw(u, kind, rid)


async def _withdraw(u: dict, kind: str, rid: int) -> dict:
    """Виконавець відкликає власний звіт чи рапорт, поки його ще не розглянули."""
    table = "acts" if kind == "act" else "raps"
    row = await db.one(f"SELECT * FROM {table} WHERE id=?", rid)
    if not row or row["by_sid"] != u["sid"]:
        raise Fail("Відкликати можна лише власний документ.", 403)
    if row["status"] != "wait":
        raise Fail("Документ уже розглянуто — відкликати не можна.")
    await db.run(f"UPDATE {table} SET status='cancel', reviewer=NULL, reviewed=? WHERE id=?", now_ms(), rid)
    row = await db.one(f"SELECT * FROM {table} WHERE id=?", rid)
    await refresh_card(kind, row)
    return row


async def post_log(ch_id, msg_id, no: str, what: str, subject: str, status: str, by: str, t: int | None = None, note: str = ""):
    """Запис журналу про рішення: у #сова-журнал (категорія «СОВА · кабінет») з посиланням на документ;
    якщо журналу немає — відповіддю під карткою документа."""
    jlog = await channel("log")
    try:
        ch = jlog or bot.get_channel(int(ch_id)) or await bot.fetch_channel(int(ch_id))
    except (discord.NotFound, discord.Forbidden, TypeError, ValueError):
        return
    label, color, ecolor = style.STATUS.get(status, (status.upper(), "white", 0x8C96A5))
    lines = [style.kv("ДОКУМЕНТ", f"{no} · {what}", "white", True), style.kv("СТОСУЄТЬСЯ", subject, "white"),
             style.kv("РІШЕННЯ", label, color, True), style.kv("УХВАЛИВ", by or "—", "white"), style.kv("ДАТА", style.when(t), "gray")]
    if note:
        lines += [style.rule()] + [style.kv("ПРИЧИНА" if i == 0 else "", p, "white") for i, p in enumerate(style.wrap(note, 28))]
    g = guild()
    link = f"[Відкрити документ](https://discord.com/channels/{g.id}/{ch_id}/{msg_id})\n" if jlog and g and ch_id and msg_id else ""
    e = style.document("ЖУРНАЛ РІШЕНЬ", ecolor, desc=link + style.block(*lines), footer="Рішення ухвалено в ЄІС «Сова»")
    ref = discord.MessageReference(message_id=int(msg_id), channel_id=int(ch_id), fail_if_not_exists=False) if msg_id and not jlog else None
    try:
        await ch.send(embed=e, reference=ref, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException as ex:
        log.warning("Журнал рішень: %s", ex)


# ---------------------------------------------------------------- звіти
async def create_act(u: dict, body: dict, protocol: bool = False) -> dict:
    t = body.get("type")
    if u["dept"] in ("prosecutor", "curator"):
        raise Fail("Службові звіти подає особовий склад СБУ.", 403)
    if t in PZ_ACTS and not protocol:
        raise Fail("Затримання оформлюється протоколом: Звіти → Протоколи затримання. Звіт і бали створяться автоматично.")
    try:
        when = int(body.get("t") or now_ms())
    except (TypeError, ValueError):
        when = now_ms()
    import wtasks
    if wtasks.is_task_type(t):
        t = await wtasks.resolve(t, min(when, now_ms()))
    if t not in ACTS or not (protocol or act_allowed(u, t)):
        raise Fail("Цей тип дії недоступний для вашої посади або відділу.")
    ev = str(body.get("evidence", "")).strip()[:500]
    files = [f for f in body.get("files", []) if isinstance(f, str)][:10]
    if ev and not ev.startswith(("http://", "https://")):  # лише веб-посилання: інше (javascript: тощо) на сайті стало б шкідливою кнопкою
        raise Fail("Посилання на відкат має починатися з http:// або https://")
    if not ev and not files:
        raise Fail("Додайте посилання на відкат або завантажте файл. Без доказу звіт не зараховується.")
    arts = [str(a).strip() for a in body.get("arts", []) if str(a).strip()][:10]
    if ACTS[t][3] and not arts:
        raise Fail("Для затримання вкажіть статті, які оголошено затриманому.")
    qty = max(1, min(12, int(body.get("qty") or 1))) if t == "patrol" else 1  # кількість — лише блоки патрулювання по 30 хв
    custom = None
    if t == OTHER:
        custom = " ".join(str(body.get("custom") or "").split())[:100]
        if len(custom) < 3:
            raise Fail("Впишіть, яку саме дію виконано (тип дії для «Інше»).")
        qty = 0  # бали поставить перевіряючий
    if when < now_ms() - 7 * DAY and not protocol:  # звіт «заднім числом» потрапив би в уже закритий тиждень (бали, премії)
        raise Fail("Звіт подається не пізніше ніж через 7 діб після події.")
    if wtasks.is_task_type(t):
        wtasks.check_report(t, min(when, now_ms()))
    dept = "press" if ACTS[t][2] == ["press"] else u["dept"]
    if u.get("status") == "vacation":
        await back_from_vacation(u["sid"], "подав службовий звіт — вийшов на службу раніше")
    rid = await db.run("INSERT INTO acts(by_sid,dept,type,qty,t,arts,subj,evidence,files,note,custom) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       u["sid"], dept, t, qty, min(when, now_ms()), json.dumps(arts, ensure_ascii=False),
                       str(body.get("subj", ""))[:200], ev[:500], json.dumps(files), str(body.get("note", ""))[:1500], custom)
    row = await db.one("SELECT * FROM acts WHERE id=?", rid)
    await post_card_safe("act", row, tag=body.get("tag"))
    await wtasks.on_act(row)  # «на перевірці» на дошці завдань тижня
    return row


# ---------------------------------------------------------------- відпустка: кінець — автоматично
def vacation_until(data: dict, approved: int) -> int:
    """Кінець відпустки: з дати «з» (якщо вона пізніше за погодження) або з моменту погодження + кількість діб."""
    start = approved
    try:
        d = datetime.strptime(str(data.get("from") or "")[:10], "%Y-%m-%d").replace(tzinfo=TZ or timezone.utc)
        start = max(start, int(d.timestamp() * 1000))
    except ValueError:
        pass
    return start + max(1, int(data.get("days") or 1)) * DAY


async def back_from_vacation(sid: int, why: str):
    await db.run("UPDATE users SET status='active', vac_until=NULL WHERE sid=? AND status='vacation'", sid)
    await db.audit(0, "Повернення з відпустки", sid, why)


async def vacation_loop():
    """Раз на 30 хв: хто відгуляв відпустку — знову «на службі». Старі відпустки (без дати кінця) — за останнім погодженим рапортом."""
    import asyncio
    await asyncio.sleep(120)
    while True:
        try:
            now = now_ms()
            await db.run("DELETE FROM sessions WHERE expires < ?", now)  # прострочені входи
            for u in await db.all("SELECT sid, vac_until FROM users WHERE status='vacation'"):
                until = u["vac_until"]
                if not until:
                    r = await db.one("SELECT data, reviewed FROM raps WHERE by_sid=? AND type='vac' AND status='ok' ORDER BY reviewed DESC LIMIT 1", u["sid"])
                    until = vacation_until(json.loads(r["data"] or "{}"), r["reviewed"] or now) if r else now
                    await db.run("UPDATE users SET vac_until=? WHERE sid=?", until, u["sid"])
                if until <= now:
                    try:
                        await back_from_vacation(u["sid"], f"строк відпустки минув {style.when(until)}")
                    except Exception as ex:  # один збійний запис не зупиняє повернення решти
                        log.warning("Повернення з відпустки №%s: %s", u["sid"], ex)
        except Exception as ex:
            log.warning("Повернення з відпусток: %s", ex)
        await asyncio.sleep(1800)


def rej_reason(decision: str, note) -> str | None:
    """Причина відмови обов'язкова: автор документа бачить її на сайті, у картці Discord і в особистих."""
    if decision == "ok":
        return None
    note = " ".join(str(note or "").split())[:500]
    if len(note) < 3:
        raise Fail("Вкажіть причину відмови — її побачить автор документа.")
    return note


async def notify_rejected(kind: str, row: dict, actor: dict):
    """Автору — в особисті: що відхилено, ким і чому (без змісту документа)."""
    author = await user(row["by_sid"])
    if not author or not author.get("discord_id"):
        return
    try:  # рішення вже в базі: збій Discord не повинен показувати його як помилку
        m = await member_of(author["discord_id"])
    except (Fail, discord.HTTPException):
        log.exception("Автора не сповіщено про відмову: %s #%s", kind, row["id"])
        return
    if not m:
        return
    what = act_name(row) if kind == "act" else RAP_TYPES.get(row["type"], "Рапорт")
    no = style.doc_no("ЗВТ" if kind == "act" else "РАП", row["id"])
    try:
        await m.send(embed=style.document("ДОКУМЕНТ ВІДХИЛЕНО", style.RED, no=no, desc=style.block(
            style.kv("ДОКУМЕНТ", f"{'Звіт' if kind == 'act' else 'Рапорт'} · {what}", bold=True),
            style.kv("РОЗГЛЯНУВ", f"{rank_name(actor['rank'])} {actor['name']}"),
            style.kv("ПРИЧИНА", row.get("rej_note") or "—", bold=True), style.rule(),
            style.c("Виправте зауваження й подайте документ повторно в ЄІС «Сова»."))), view=style.site_view())
    except discord.HTTPException:
        pass


@serialized("act")
async def decide_act(actor: dict, act_id: int, decision: str, score=None, note: str = "") -> dict:
    a = await db.one("SELECT * FROM acts WHERE id=?", act_id)
    if not a:
        raise Fail("Звіт не знайдено.", 404)
    if not can_approve_act(actor, a):
        raise Fail("Ви не можете розглядати цей звіт (свій звіт, уже розглянутий або інший відділ).", 403)
    reason = rej_reason(decision, note)
    qty = a["qty"]
    if decision == "ok" and a["type"] == OTHER:
        try:
            qty = int(score)
        except (TypeError, ValueError):
            qty = 0
        if not 1 <= qty <= OTHER_MAX:
            raise Fail(f"Оцініть звіт «Інше»: від 1 до {OTHER_MAX} балів.")
    await db.run("UPDATE acts SET status=?, reviewer=?, reviewed=?, qty=?, rej_note=? WHERE id=?",
                 "ok" if decision == "ok" else "rej", actor["sid"], now_ms(), qty, reason, act_id)
    a = await db.one("SELECT * FROM acts WHERE id=?", act_id)
    await refresh_card("act", a)
    if reason:
        await notify_rejected("act", a, actor)
    import wtasks  # завдання тижня для всієї СБУ: прогрес і дошка
    await wtasks.on_act(a)
    if decision == "ok":
        import tasks  # завдання тижня за звітами: могло виконатися
        import promo
        team = await credit_team(a)
        for x in team:
            await wtasks.on_act(x)
        for x in [a, *team]:
            await tasks.on_act(x)
            try:
                await promo.notify_if_ready(x["by_sid"])
            except Exception:
                log.exception("Повідомлення про підвищення")
    return a


async def credit_team(a: dict) -> list[dict]:
    """Підтверджено звіт за протоколом затримання → напарникам із протоколу зараховується участь (на 1 бал менше), ініціатору затримання — повні бали."""
    full = next((k for k, part in PZ_ACTS.items() if a["type"] in (k, part)), None)
    pz = await db.one("SELECT * FROM protocols WHERE act_id=? AND status='signed'", a["id"]) if full else None
    if not pz:
        return []
    x, out = json.loads(pz["data"] or "{}"), []
    for sid in dict.fromkeys(x.get("team") or []):
        p = await user(sid)
        if (not p or sid == a["by_sid"] or p["status"] in ("dismissed", "removed") or p["dept"] in ("prosecutor", "curator")
                or await db.one("SELECT id FROM acts WHERE parent=? AND by_sid=? AND status!='deleted'", a["id"], sid)):
            continue
        lead = sid == x.get("initiator")
        rid = await db.run("INSERT INTO acts(by_sid,dept,type,qty,t,arts,subj,evidence,note,status,reviewer,reviewed,parent) VALUES(?,?,?,1,?,?,?,?,?,'ok',?,?,?)",
                           sid, p["dept"], full if lead else PZ_ACTS[full], a["t"], a["arts"], a["subj"], a["evidence"], f"{'Ініціатор затримання' if lead else 'Напарник'} за протоколом ПЗ-{pz['id']:04d}",
                           a["reviewer"], a["reviewed"], a["id"])
        out.append(await db.one("SELECT * FROM acts WHERE id=?", rid))
    return out


# ---------------------------------------------------------------- рапорти
async def create_rap(u: dict, body: dict) -> dict:
    t = body.get("type")
    if u["dept"] in ("prosecutor", "curator"):
        raise Fail("Рапорти подає особовий склад СБУ.", 403)
    if t not in RAP_TYPES:
        raise Fail("Невідомий тип рапорту.")
    if t != "refund" and await db.one("SELECT id FROM raps WHERE by_sid=? AND type=? AND status='wait'", u["sid"], t):
        raise Fail("Такий рапорт уже на розгляді.")
    data = {"reason": str(body.get("reason", ""))[:1500]}
    # докази до будь-якого рапорту: файли (зберігаються в Discord) і посилання на відео
    files = [str(f)[:40] for f in (body.get("files") or []) if f][:10]
    ev = str(body.get("evidence") or "").strip()[:500]
    if ev and not ev.startswith(("http://", "https://")):
        raise Fail("Посилання на доказ має починатися з http:// або https://")
    if files:
        data["files"] = files
    if ev:
        data["evidence"] = ev
    if t == "promo":
        pc = await promo_check(u)
        if not pc or not pc["eligible"]:
            raise Fail("Умови для підвищення не виконано.")
        if pc.get("mode") == "order":
            raise Fail("Це звання присвоюється наказом Голови СБУ.")
        rows = await db.all("SELECT type, qty FROM acts WHERE by_sid=? AND status='ok' AND t>=?", u["sid"], u["since"] or 0)
        acts = {}
        for a in rows:
            acts[a["type"]] = acts.get(a["type"], 0) + (1 if a["type"] == OTHER else a["qty"] or 1)  # в «Інше» qty — це оцінка
        data.update(to=pc["next"], balance=pc["points"], need=pc["need"], acts=acts,
                    points=await week_points(u["sid"]), points_prev=await week_points(u["sid"], 1))
    elif t == "vac":
        data.update(days=max(1, min(7, int(body.get("days") or 1))), **{"from": str(body.get("from", ""))[:20]})
    elif t == "transfer":
        to = body.get("to")
        if u["dept"] == "academy":
            raise Fail("Випускники Академії подають рапорт про розподіл до підрозділу.")
        if to not in OPS_DEPTS or to == u["dept"]:
            raise Fail("Оберіть інший відділ.")
        data["to"] = to
    elif t == "assign":
        if u["dept"] != "academy" or u["rank"] != 4:
            raise Fail("Рапорт про розподіл подає старший агент — випускник Академії.")
        to = body.get("to")
        if to not in OPS_DEPTS:
            raise Fail("Оберіть підрозділ.")
        data["to"] = to
    elif t == "dismiss" and not data["reason"]:
        raise Fail("Напишіть текст рапорту.")
    if t == "dismiss":
        import flags
        await flags.dismiss_block(u["sid"])
    elif t == "refund":
        try:
            amount = int(float(str(body.get("amount") or 0).replace(" ", "").replace("$", "")))
        except ValueError:
            amount = 0
        if not 1 <= amount <= 10_000_000:
            raise Fail("Вкажіть суму відшкодування в доларах.")
        if len(data["reason"]) < 5:
            raise Fail("Опишіть, на що витрачено кошти.")
        if not files and not ev:
            raise Fail("Додайте докази витрат: скріни чеків, переказів або посилання на відео.")
        data.update(amount=amount, spent=str(body.get("spent") or "")[:20])
    rid = await db.run("INSERT INTO raps(by_sid,dept,type,data,t) VALUES(?,?,?,?,?)",
                       u["sid"], u["dept"], t, json.dumps(data, ensure_ascii=False), now_ms())
    row = await db.one("SELECT * FROM raps WHERE id=?", rid)
    await post_card_safe("rap", row, tag=body.get("tag"))
    return row


@serialized("rap")
async def decide_rap(actor: dict, rap_id: int, decision: str, note: str = "") -> dict:
    r = await db.one("SELECT * FROM raps WHERE id=?", rap_id)
    if not r:
        raise Fail("Рапорт не знайдено.", 404)
    if not can_approve_rap(actor, r):
        raise Fail("Ви не можете розглядати цей рапорт.", 403)
    ok = decision == "ok"
    reason = rej_reason(decision, note)
    if ok and r["type"] == "dismiss":  # під службовим розслідуванням звільнення неможливе (оголосити могли вже після подання рапорту)
        import flags
        await flags.dismiss_block(r["by_sid"])
    if ok and r["type"] == "promo":  # за час розгляду звання могли змінити наказом або анулювати звіти — тоді рапорт застарів
        import promo
        target, data = await user(r["by_sid"]), json.loads(r["data"] or "{}")
        to = int(data.get("to") or 0)
        if not target or target["rank"] != to - 1:
            raise Fail("Звання співробітника вже змінилося після подання рапорту — рапорт застарів. Відмовте його; за потреби співробітник подасть новий.")
        need, bal = (await promo.cfg())[to]["pts"], await promo.balance(target)
        if bal < need:
            raise Fail(f"У співробітника вже недостатньо балів для підвищення ({bal} з {need}): звіти могли анулювати. Відмовте рапорт.")
    if r["type"] in STAGES:
        data = json.loads(r["data"] or "{}")
        st = data.get("stage", "from")
        chain = STAGES[r["type"]]
        data.setdefault("visas", []).append({"stage": st, "sid": actor["sid"], "name": actor["name"], "rank": actor["rank"],
                                             "t": now_ms(), "ok": ok, **({"note": reason} if reason else {})})
        if ok and st != chain[-1]:
            data["stage"] = chain[chain.index(st) + 1]
            await db.run("UPDATE raps SET data=? WHERE id=?", json.dumps(data, ensure_ascii=False), rap_id)
            r = await db.one("SELECT * FROM raps WHERE id=?", rap_id)
            await refresh_card("rap", r)
            await post_log(r["ch_id"], r["msg_id"], style.doc_no("РАП", rap_id), f"{RAP_TYPES[r['type']]} · віза",
                           who(await user(r["by_sid"])), "ok", who(actor), now_ms(), f"далі: {transfer_label(r, data['stage'])}")
            try:
                await notify_stage(r, data["stage"], actor)
            except Exception:
                log.exception("Сповіщення про чергу візи")
            return r
        await db.run("UPDATE raps SET data=? WHERE id=?", json.dumps(data, ensure_ascii=False), rap_id)
    await db.run("UPDATE raps SET status=?, reviewer=?, reviewed=?, rej_note=? WHERE id=?", "ok" if ok else "rej", actor["sid"], now_ms(), reason, rap_id)
    if ok:
        await apply_rap(actor, r)
    r = await db.one("SELECT * FROM raps WHERE id=?", rap_id)
    await refresh_card("rap", r)
    if reason:
        await notify_rejected("rap", r, actor)
    return r


async def notify_stage(r: dict, stage: str, actor: dict):
    """Рапорт перейшов на наступну візу — пінг тих, чия черга: начальник і заступник відділу (або Голова й Заступник Голови)."""
    data = json.loads(r["data"] or "{}")
    if stage == "chief":
        ids = [RANK_ROLES[13], RANK_ROLES[14]]
        ping, users_ = " ".join(f"<@&{i}>" for i in ids), []
        d = data.get("to")
    else:
        d = r["dept"] if stage == "from" else data.get("to")
        d = "vkpp" if d == "academy" else d
        rows = await db.all("SELECT * FROM users WHERE status='active' AND rank IN (11,12) AND discord_id IS NOT NULL")
        users_ = [u["discord_id"] for u in rows if u["dept"] == d or has_dept_role(u, d)]
        ids, ping = [], " ".join(f"<@{x}>" for x in users_)
    key = f"rapdept:{d}"
    ch = await channel(key) if (key in config.CHANNELS or key in ov.channels) else None
    ch = ch or await channel(d) or await channel("log")
    if not ch or not ping:
        return
    author = await user(r["by_sid"])
    lines = [style.kv("РАПОРТ", f"{style.doc_no('РАП', r['id'])} · {RAP_TYPES[r['type']].replace('Рапорт ', '')}", "white", True),
             style.kv("ВІД", f"{author['name']} · №{author['sid']}" if author else "—", "white"),
             style.kv("НАПРЯМОК", f"{DEPTS.get(r['dept'], {}).get('s', '')} → {DEPTS.get(data.get('to'), {}).get('s', '')}", "cyan"),
             style.kv("ПОПЕРЕДНЯ ВІЗА", f"{actor['name']} ✔", "green"), style.rule(),
             style.c("Ваша черга погодити: ЄІС «Сова» → Рапорти → На розгляд.", "gold")]
    await ch.send(content=f"⏩ {ping} — ваша віза", embed=style.document("РАПОРТ ЧЕКАЄ ВАШОЇ ВІЗИ", 0xC9A05A, desc=style.block(*lines)),
                  view=style.site_view(), allowed_mentions=discord.AllowedMentions(everyone=False, users=[discord.Object(int(x)) for x in users_],
                                                                                  roles=[discord.Object(i) for i in ids]))


async def apply_rap(actor: dict, r: dict):
    u = await user(r["by_sid"])
    data = json.loads(r["data"] or "{}")
    if r["type"] == "promo":
        import promo
        await promo.promoted(u["sid"], data["to"])  # поріг списується з балансу до зміни звання
        await db.run("UPDATE users SET rank=?, since=? WHERE sid=?", data["to"], now_ms(), u["sid"])
        await db.audit(actor["sid"], "Підвищення", u["sid"], f"{rank_name(data['to'] - 1)} → {rank_name(data['to'])}")
    elif r["type"] == "assign":
        await db.run("UPDATE users SET dept=? WHERE sid=?", data["to"], u["sid"])
        await db.audit(actor["sid"], "Розподіл до підрозділу", u["sid"], f"Академія → {DEPTS[data['to']]['s']}")
    elif r["type"] == "transfer":
        await db.run("UPDATE users SET dept=? WHERE sid=?", data["to"], u["sid"])
        await db.audit(actor["sid"], "Переведення", u["sid"], f"{DEPTS[u['dept']]['s']} → {DEPTS[data['to']]['s']}")
    elif r["type"] == "dismiss":
        await dismiss(actor, u, "Звільнення (ПСЖ)", f"звільнення за власним бажанням (РАП-{r['id']:04d})")
    elif r["type"] == "vac":
        until = vacation_until(data, now_ms())
        await db.run("UPDATE users SET status='vacation', vac_until=? WHERE sid=?", until, u["sid"])
        await db.audit(actor["sid"], "Відпустка", u["sid"], f"{data.get('days')} діб · до {style.when(until)}")
    elif r["type"] == "refund":
        await db.audit(actor["sid"], "Відшкодування коштів", u["sid"], f"${data.get('amount', 0):,} · рапорт №{r['id']}".replace(",", " "))
    u = await user(r["by_sid"])
    if r["type"] in ("promo", "transfer", "assign"):
        await sync_roles(u, f"Сова: рапорт №{r['id']}")
    if r["type"] == "promo":
        await set_nick(u)
    await post_audit(actor, r["type"], u)


AUDIT_COLORS = {"Підвищення": 0x5FB37A, "Переведення": 0x6F9FD6, "Звільнення (ПСЖ)": 0xD4605A, "Звільнення (наказ)": 0xD4605A, "Відпустка": 0x6F9FD6,
                "Вийшов із сервера": 0xD4605A, "Оформлено допуск до ЄІС": 0xC9A05A, "Зміна персональних даних": 0xD9A23D}


def audit_embed(row: dict, u: dict | None, actor: dict | None = None) -> discord.Embed:
    """Запис кадрового аудиту як службовий документ (п. 1.11 Загальних правил держорганізацій)."""
    lines = [
        style.kv("ДІЯ", row["action"].upper(), "gold", True),
        style.kv("СПІВРОБІТНИК", f"{rank_name(u['rank'])} {u['name']}" if u else f"№{row['target']}", "white", True),
    ]
    if u:
        lines.append(style.kv("ЖЕТОН · ВІДДІЛ", f"№{u['sid']} · {DEPTS.get(u['dept'], DEPTS['lead'])['s']}", "cyan"))
    lines += [style.rule()] + [style.kv("ПОДРОБИЦІ" if i == 0 else "", part, "white") for i, part in enumerate(style.wrap(row["details"] or "—", 28))]
    lines += [style.rule(), style.kv("ПІДСТАВА", (f"{rank_name(actor['rank'])} {actor['name']}" if actor else "ЄІС «Сова», автоматично"), "gray"),
              style.kv("ДАТА", style.when(row["t"]), "gray")]
    return style.document("КАДРОВИЙ АУДИТ", AUDIT_COLORS.get(row["action"], 0x8C96A5), desc=style.block(*lines),
                          no=style.doc_no("АУД", row["id"]), footer="Журнал кадрового обліку СБУ")


async def send_audit(u: dict | None, actor: dict | None = None):
    """Надсилає останній запис аудиту в канал кадрового аудиту."""
    if (u and u.get("dept") == "curator") or (actor and actor.get("dept") == "curator"):
        return  # куратор у Discord-журналах не світиться
    ch = await channel("audit")
    row = await db.one("SELECT * FROM audit ORDER BY id DESC LIMIT 1")
    if ch and row:
        await ch.send(embed=audit_embed(row, u, actor))


async def post_audit(actor: dict, kind: str, u: dict):
    await send_audit(u, actor)


def credentials_embed(sid: int, code: str, name: str, *, title: str = "ДОПУСК ДО ЄІС «СОВА» ОФОРМЛЕНО", warn: str | None = None) -> discord.Embed:
    """Службове посвідчення з кодом доступу (особисті повідомлення та приховані відповіді)."""
    lines = [
        style.kv("ВЛАСНИК", name, "white", True),
        style.kv("НОМЕР ЖЕТОНА", f"№{sid}", "cyan", True),
        style.kv("КОД ДОСТУПУ", code, "gold", True),
        style.rule(),
        style.c("Код доступу є службовою таємницею.", "red"),
        style.c("Не передавайте його нікому, зокрема", "gray"),
        style.c("колегам і керівництву.", "gray"),
    ]
    desc = style.block(*lines) + f"\nВхід до кабінету: **{config.SITE_URL}**"
    if warn:
        desc += f"\n\n⚠️ {warn}"
    return style.document(title, 0xC9A05A, desc=desc, footer="Положення про захист службової інформації СБУ")


def rejection_embed(name: str, note: str = "") -> discord.Embed:
    lines = [style.kv("ЗАЯВНИК", name, "white", True), style.kv("РІШЕННЯ", "У ДОПУСКУ ВІДМОВЛЕНО", "red", True)]
    if note:
        lines += [style.rule()] + [style.kv("ПРИЧИНА" if i == 0 else "", p, "white") for i, p in enumerate(style.wrap(note, 28))]
    lines += [style.rule(), style.c("Для з'ясування звертайтесь до ВКПП.", "gray")]
    return style.document("ВІДМОВА У ДОПУСКУ ДО ЄІС «СОВА»", 0xD4605A, desc=style.block(*lines), footer="Відділ кадрів та підготовки персоналу")


# ---------------------------------------------------------------- самостійна реєстрація
BADGE_BUSY = ("Номер жетона №{sid} закріплено за іншим учасником сервера ({name}). Якщо це ваш старий Discord-акаунт — "
              "попросіть ВКПП або керівництво відв'язати його в адмін-панелі «Сови» (⛓), після чого подайте заявку знову.")


async def badge_holder(sid: int, discord_id: str) -> tuple[str, dict | None]:
    """Чия чинна картка з цим жетоном: free — немає; mine — цього ж Discord; orphan — картка без Discord
    або її Discord уже не на сервері (людина змінила акаунт / відв'язали) — можна перепривʼязати; busy — інший учасник сервера."""
    row = await db.one("SELECT * FROM users WHERE sid=? AND status NOT IN ('removed','dismissed')", sid)
    if not row:
        return "free", None
    if row["discord_id"] and str(row["discord_id"]) == str(discord_id):
        return "mine", row
    if not row["discord_id"]:
        return "orphan", row
    try:
        holder = await member_of(row["discord_id"])
    except (ValueError, TypeError):
        holder = None
    return ("busy" if holder else "orphan"), row


def card_roles(card: dict) -> tuple[int, ...]:
    """Ролі СБУ за карткою (звання, відділ, старший склад) — для тієї самої людини на новому Discord-акаунті."""
    if card.get("dept") in ("curator", "prosecutor") or not 1 <= int(card.get("rank") or 0) <= len(RANK_ROLES):
        return ()
    return tuple(roles_for(int(card["rank"]), card["dept"]))


async def relinked_here(sid: int, discord_id: str) -> bool:
    """Картку з цим жетоном перепривʼязали саме до цього Discord (тоді ролі з картки можна відновити)."""
    row = await db.one("SELECT details FROM audit WHERE target=? AND action='Перепривʼязано Discord' ORDER BY id DESC LIMIT 1", sid)
    return bool(row and str(row["details"] or "").rstrip().endswith(str(discord_id)))


async def request_access(member: discord.Member, sid: int, name: str) -> int:
    """Людина подає заявку кнопкою «Отримати допуск»; заявка йде на підтвердження в канал заявок."""
    own = await db.one("SELECT sid FROM users WHERE discord_id=? AND status NOT IN ('removed','dismissed')", str(member.id))
    if own:
        raise Fail(f"Допуск уже оформлено на жетон №{own['sid']}. Загубили код доступу — натисніть «Відновити код доступу».")
    state, holder = await badge_holder(sid, str(member.id))
    if state == "busy":
        raise Fail(BADGE_BUSY.format(sid=sid, name=holder["name"]))
    if await db.one("SELECT id FROM access_requests WHERE status='wait' AND (discord_id=? OR sid=?)", str(member.id), sid):
        raise Fail("Заявку вже подано й вона очікує підтвердження. Код доступу надійде в особисті повідомлення.")
    rid = await db.run("INSERT INTO access_requests(discord_id,sid,name,t) VALUES(?,?,?,?)", str(member.id), sid, name[:60], now_ms())
    req = await db.one("SELECT * FROM access_requests WHERE id=?", rid)
    req["cand_id"] = await approved_candidate(sid)
    if state == "orphan":
        req["relink"] = holder["name"]
    ch = await channel("access")
    if ch:
        msg = await ch.send(embed=access_embed(req, member), **mention("access"))
        await db.run("UPDATE access_requests SET ch_id=?, msg_id=? WHERE id=?", str(ch.id), str(msg.id), rid)
    else:
        log.warning("Канал заявок на допуск не знайдено — заявку №%s збережено без картки", rid)
    return rid


_nudged: dict[int, float] = {}  # заявка → коли востаннє нагадували ВКПП


async def access_status(member: discord.Member) -> dict:
    """Кнопка «Перевірити допуск»: що з обліковим записом і заявкою; за потреби — повторно видає ролі або нагадує ВКПП."""
    u = await db.one("SELECT * FROM users WHERE discord_id=? AND status NOT IN ('removed','dismissed')", str(member.id))
    if u:
        roles = {r.id for r in member.roles}
        cand = await approved_candidate(u["sid"])
        want = set(config.JOIN_ROLES) | ({RANK_ROLES[0]} if cand and not roles & set(RANK_ROLES) else set())
        if not roles & set(RANK_ROLES) and await relinked_here(u["sid"], str(member.id)):
            want |= set(card_roles(u))  # картку перепривʼязали, а ролі на новому акаунті не видались — відновлюємо з картки
        if u["dept"] in ("prosecutor", "curator"):
            want = set()
        give = [r for r in (member.guild.get_role(rid) for rid in want - roles) if r]
        failed = False
        if give:
            try:
                await member.add_roles(*give, reason="Сова: повторна видача ролей допуску")
            except discord.Forbidden:
                failed = True
                log.warning("Не можу видати ролі %s — роль бота має бути вище цих ролей", member)
        _roles_cache.pop(str(member.id), None)
        roles_changed()
        a = await access(u, fresh=True)
        await set_nick(u, member)
        norank = not (({r.id for r in member.roles} | {r.id for r in give}) & set(RANK_ROLES)) and u["dept"] not in ("prosecutor", "curator")
        return {"state": "account", "user": u, "access": a, "given": [r.name for r in give] if not failed else [], "failed": failed, "norank": norank}
    req = await db.one("SELECT * FROM access_requests WHERE discord_id=? ORDER BY id DESC LIMIT 1", str(member.id))
    if req and req["status"] == "wait":
        waited = (now_ms() - req["t"]) / 60000
        nudged = False
        if waited >= 15 and time.time() - _nudged.get(req["id"], 0) > 1800:  # нагадування ВКПП — не частіше раз на 30 хв
            ch = await channel("access")
            if ch:
                link = f"https://discord.com/channels/{ch.guild.id}/{req['ch_id']}/{req['msg_id']}" if req["msg_id"] else ""
                m = mention("access")
                await ch.send(content=(m.get("content", "") + f" ⏰ Заявка {style.doc_no('ЗД', req['id'])} ({req['name']}, №{req['sid']}) чекає рішення "
                                       f"{int(waited)} хв. {link}").strip(), allowed_mentions=m.get("allowed_mentions"))
                _nudged[req["id"]] = time.time()
                nudged = True
        return {"state": "wait", "req": req, "waited": int(waited), "nudged": nudged}
    if req and req["status"] == "rej":
        return {"state": "rej", "req": req}
    return {"state": "none"}


async def approved_candidate(sid: int) -> int | None:
    """Номер анкети кандидата з цим Static ID, яку погодили ВВБ і ВКПП (якщо є)."""
    row = await db.one("SELECT id FROM candidates WHERE sid=? AND status='ok' ORDER BY id DESC", sid)
    return row["id"] if row else None


def can_approve_access(member: discord.Member) -> bool:
    ids = {r.id for r in member.roles}
    if ids & set(config.ACCESS_APPROVER_ROLES):
        return True
    a = resolve(ids)
    return a["ok"] and a["rank"] >= 14  # Голова й заступник теж можуть


def access_embed(req: dict, member: discord.Member | None) -> discord.Embed:
    _, _, color = style.STATUS[req["status"]]
    lines = [
        style.kv("ЗАЯВНИК", req["name"], "white", True),
        style.kv("НОМЕР ЖЕТОНА", f"№{req['sid']}", "cyan", True),
    ]
    if member:
        a = resolve({r.id for r in member.roles})
        lines.append(style.kv("СЛУЖБОВИЙ СТАТУС", f"{rank_name(a['rank'])} · {DEPTS[a['dept']]['s']}" if a["ok"] else "не у складі СБУ",
                              "green" if a["ok"] else "gray"))
        age = (discord.utils.utcnow() - member.created_at).days
        lines.append(style.kv("АКАУНТ DISCORD", f"{age} дн." + ("  ⚠ новий" if age < 14 else ""), "red" if age < 14 else "white"))
    if req.get("relink"):
        lines.append(style.kv("ЖЕТОН", f"картка «{req['relink']}» без чинного Discord", "gold", True))
        lines.append(style.kv("", "підтвердження перепривʼяже її сюди", "gold"))
    if req.get("cand_id"):
        lines.append(style.kv("АНКЕТА", f"АНК-{req['cand_id']:04d} · погоджено ВВБ і ВКПП", "green", True))
    lines += [style.kv("ПОДАНО", style.when(req["t"]), "gray"), style.rule()]
    if req["status"] == "wait":
        lines.append(style.kv("РЕЗОЛЮЦІЯ", "очікує рішення ВКПП", "gold", True))
    else:
        lines.append(style.kv("РЕЗОЛЮЦІЯ", {"ok": "ДОПУСК НАДАНО", "deleted": "ЗАЯВКУ ВИДАЛЕНО"}.get(req["status"], "ВІДМОВЛЕНО"),
                              {"ok": "green", "deleted": "gray"}.get(req["status"], "red"), True))
        if req.get("reviewer_name"):
            lines.append(style.kv("", req["reviewer_name"], "white"))
        lines.append(style.kv("", style.when(req["reviewed"]), "gray"))
    return style.document("ЗАЯВКА НА ДОПУСК ДО ЄІС «СОВА»", color, desc=f"Discord: <@{req['discord_id']}>\n" + style.block(*lines),
                          no=style.doc_no("ЗД", req["id"]), footer="Розгляд ВКПП: ЄІС «Сова» → Кадри")


class AccessButton(discord.ui.DynamicItem[discord.ui.Button], template=r"sova:acc:(?P<id>\d+):(?P<d>ok|rej)"):
    def __init__(self, req_id: int, decision: str):
        super().__init__(discord.ui.Button(
            label="Підтвердити допуск" if decision == "ok" else "Відмовити",
            style=discord.ButtonStyle.success if decision == "ok" else discord.ButtonStyle.danger,
            custom_id=f"sova:acc:{req_id}:{decision}"))
        self.req_id, self.decision = req_id, decision

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["d"])

    async def callback(self, interaction: discord.Interaction):
        try:
            text = await decide_access(self.req_id, interaction.user, self.decision)
            await interaction.response.send_message(text, ephemeral=True)
        except Fail as e:
            await interaction.response.send_message(str(e), ephemeral=True)


def access_view(req_id: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(AccessButton(req_id, "ok"))
    v.add_item(AccessButton(req_id, "rej"))
    return v


@serialized("acc", 0)
async def decide_access(req_id: int, reviewer: discord.Member, decision: str) -> str:
    if not isinstance(reviewer, discord.Member) or not can_approve_access(reviewer):
        raise Fail("Підтверджувати заявки на допуск може лише ВКПП або керівництво СБУ.")
    req = await db.one("SELECT * FROM access_requests WHERE id=?", req_id)
    if not req or req["status"] != "wait":
        raise Fail("Цю заявку вже розглянуто.")
    member = await member_of(req["discord_id"])
    note, pw = "", None
    if decision == "ok":
        if not member:
            decision, note = "rej", "Людина вже не на сервері."
        else:
            # Хто ще не має звання (новобранець), після підтвердження ВКПП отримує «Стажер»; хто вже служить — лише стартові ролі
            cand = await approved_candidate(req["sid"])
            no_rank = not ({r.id for r in member.roles} & set(RANK_ROLES))
            existing = await db.one("SELECT * FROM users WHERE discord_id=? AND status NOT IN ('removed','dismissed')", str(member.id))
            try:
                if existing:  # допуск уже є, але без звання — заявка на зарахування: лише видаємо ролі
                    await enroll_roles(member, existing, reviewer)
                else:
                    state, holder = await badge_holder(req["sid"], str(member.id))
                    if state == "orphan":  # та сама людина на новому акаунті — ролі (звання, відділ) з її картки
                        extra = card_roles(holder) if no_rank else ()
                    else:
                        extra = (RANK_ROLES[0],) if cand or no_rank else ()
                    _, pw = await register(member, req["sid"], req["name"], reviewer, extra_roles=extra)
                if cand:
                    await db.run("UPDATE candidates SET discord_id=? WHERE id=?", str(member.id), cand)
            except Fail as e:
                decision, note = "rej", str(e)
    await db.run("UPDATE access_requests SET status=?, reviewer=?, reviewed=? WHERE id=?",
                 "ok" if decision == "ok" else "rej", str(reviewer.id), now_ms(), req_id)
    req = await db.one("SELECT * FROM access_requests WHERE id=?", req_id)
    req["reviewer_name"] = reviewer.display_name
    req["cand_id"] = await approved_candidate(req["sid"])
    if req["ch_id"] and req["msg_id"]:
        try:
            ch = bot.get_channel(int(req["ch_id"])) or await bot.fetch_channel(int(req["ch_id"]))
            msg = await ch.fetch_message(int(req["msg_id"]))
            await msg.edit(embed=access_embed(req, member), view=None)
        except (discord.NotFound, discord.Forbidden):
            pass
        await post_log(req["ch_id"], req["msg_id"], style.doc_no("ЗД", req_id), "Заявка на допуск до ЄІС",
                       f"{req['name']} · №{req['sid']}", "ok" if decision == "ok" else "rej", reviewer.display_name, req["reviewed"], note)
    if decision == "ok":
        sent = False
        try:
            if pw:
                await member.send(embed=credentials_embed(req["sid"], pw, req["name"], title="ДОПУСК ДО ЄІС «СОВА» ПІДТВЕРДЖЕНО"),
                                  view=style.site_view())
            else:
                await member.send(embed=style.document("ВАС ЗАРАХОВАНО ДО СКЛАДУ СБУ", 0x5FB37A, desc=style.block(
                    style.kv("НОМЕР ЖЕТОНА", f"№{req['sid']}", "cyan", True), style.kv("ЗВАННЯ", "Стажер", "white", True), style.rule(),
                    style.c("Вхід на сайт відкрито — ваш код доступу той самий.", "white"),
                    style.c("Загубили код — «Відновити код доступу» в панелі.", "gray"))), view=style.site_view())
            sent = True
        except discord.Forbidden:
            pass
        warn = ""
        try:  # чи пустить сайт насправді (ролі могли не видатись — напр. роль бота нижча за ролі СБУ)
            fresh = await member_of(member.id, fresh=True)
            chk = resolve({r.id for r in fresh.roles}) if fresh else {"ok": False, "why": "людини немає на сервері"}
            if not chk["ok"]:
                warn = (f"\n⚠️ Вхід на сайт поки закрито: {chk['why']}. Видайте ролі вручну в Discord "
                        "(або перевірте, що роль бота стоїть вище за ролі СБУ) — людина зможе увійти одразу.")
        except Exception as ex:
            log.warning("Перевірка ролей після допуску №%s: %s", req["sid"], ex)
        return ("Допуск видано, код доступу надіслано в особисті." if sent else
                "Допуск видано, але особисті повідомлення закриті. Нехай людина натисне «Відновити код доступу» в панелі.") + warn
    if member:
        try:
            await member.send(embed=rejection_embed(req["name"], note))
        except discord.Forbidden:
            pass
    return "Заявку відхилено." + (f" Причина: {note}" if note else "")


async def delete_access(u: dict, req_id: int):
    """Видалення заявки на допуск (спам, дубль) — ВКПП або керівництво."""
    req = await db.one("SELECT * FROM access_requests WHERE id=?", req_id)
    if not req or req["status"] == "deleted":
        raise Fail("Заявку не знайдено.", 404)
    await db.run("UPDATE access_requests SET status='deleted', reviewed=? WHERE id=?", now_ms(), req_id)
    req = await db.one("SELECT * FROM access_requests WHERE id=?", req_id)
    req["reviewer_name"] = u["name"]
    if req["ch_id"] and req["msg_id"]:
        try:
            ch = bot.get_channel(int(req["ch_id"])) or await bot.fetch_channel(int(req["ch_id"]))
            msg = await ch.fetch_message(int(req["msg_id"]))
            await msg.edit(embed=access_embed(req, await member_of(req["discord_id"])), view=None)
        except (discord.NotFound, discord.Forbidden):
            pass
        await post_log(req["ch_id"], req["msg_id"], style.doc_no("ЗД", req_id), "Заявка на допуск до ЄІС",
                       f"{req['name']} · №{req['sid']}", "deleted", u["name"], req["reviewed"])


async def enroll_roles(member: discord.Member, u: dict, reviewer: discord.Member | None = None):
    """Зарахування людини, яка вже має обліковий запис, але не має звання: стартові ролі + «Стажер»."""
    roles = {r.id for r in member.roles}
    want = set(config.JOIN_ROLES) | ({RANK_ROLES[0]} if not roles & set(RANK_ROLES) else set())
    give = [r for r in (member.guild.get_role(rid) for rid in want - roles) if r]
    if give:
        try:
            await member.add_roles(*give, reason="Сова: зарахування до складу СБУ")
        except discord.Forbidden:
            raise Fail("Бот не може видати ролі: його роль на сервері нижча за ролі СБУ.")
    _roles_cache.pop(str(member.id), None)
    roles_changed()
    await access(u, fresh=True)
    await set_nick(u, member)
    approver = await db.one("SELECT sid FROM users WHERE discord_id=?", str(reviewer.id)) if reviewer else None
    await db.audit(approver["sid"] if approver else 0, "Зараховано до складу СБУ", u["sid"], "видано ролі: " + (", ".join(r.name for r in give) or "вже були"))
    await send_audit(u)


async def request_enroll(member: discord.Member) -> int:
    """Обліковий запис є, а звання немає: заявка ВКПП на зарахування (та сама черга заявок на допуск)."""
    u = await db.one("SELECT * FROM users WHERE discord_id=? AND status NOT IN ('removed','dismissed')", str(member.id))
    if not u:
        raise Fail("Допуск ще не оформлено. Натисніть «Отримати допуск».")
    if {r.id for r in member.roles} & set(RANK_ROLES):
        raise Fail("У вас уже є звання СБУ — заявка не потрібна. Натисніть «Перевірити допуск».")
    if await db.one("SELECT id FROM access_requests WHERE status='wait' AND discord_id=?", str(member.id)):
        raise Fail("Заявку вже подано, вона на розгляді у ВКПП. «Перевірити допуск» покаже статус і нагадає ВКПП.")
    rid = await db.run("INSERT INTO access_requests(discord_id,sid,name,t) VALUES(?,?,?,?)", str(member.id), u["sid"], u["name"], now_ms())
    req = await db.one("SELECT * FROM access_requests WHERE id=?", rid)
    req["cand_id"] = await approved_candidate(u["sid"])
    ch = await channel("access")
    if ch:
        m = mention("access")
        msg = await ch.send(content=(m.get("content", "") + " Заявка на **зарахування**: допуск уже оформлено, потрібне звання «Стажер».").strip(),
                            embed=access_embed(req, member), allowed_mentions=m.get("allowed_mentions"))
        await db.run("UPDATE access_requests SET ch_id=?, msg_id=? WHERE id=?", str(ch.id), str(msg.id), rid)
    return rid


async def register(member: discord.Member, sid: int, name: str, reviewer: discord.Member | None = None,
                   extra_roles: tuple[int, ...] = ()) -> tuple[dict, str]:
    """Створює допуск (після підтвердження заявки або командою Голови): ролі, нікнейм, код доступу."""
    old = await db.one("SELECT sid, status FROM users WHERE discord_id=?", str(member.id))
    if old and old["status"] not in ("dismissed", "removed"):
        raise Fail("Цій людині допуск уже оформлено.")
    state, holder = await badge_holder(sid, str(member.id))
    if state == "busy":
        raise Fail(BADGE_BUSY.format(sid=sid, name=holder["name"]))
    if old and old["sid"] != sid:  # звільнений повертається з іншим жетоном — стара картка лишається в архіві
        await db.run("UPDATE users SET discord_id=NULL WHERE sid=?", old["sid"])
    give = [r for r in (member.guild.get_role(rid) for rid in (*config.JOIN_ROLES, *extra_roles)) if r and r not in member.roles]
    if resolve({r.id for r in member.roles}).get("dept") in ("prosecutor", "curator"):
        give = []  # Генеральному прокурору й куратору ролі СБУ не видаються
    if give:
        try:
            await member.add_roles(*give, reason="Сова: оформлено допуск до ЄІС")
        except discord.Forbidden:
            log.warning("Не можу видати ролі %s — роль бота має бути вище цих ролей", member)
    _roles_cache.pop(str(member.id), None)
    roles_changed()
    a = resolve({r.id for r in member.roles} | {r.id for r in give})
    rank, dept = (a["rank"], a["dept"]) if a["ok"] else (1, "academy")
    pw = new_password()
    t = now_ms()
    if state == "orphan":  # та сама людина з новим / відв'язаним Discord: картка й історія лишаються, змінюється прив'язка й код
        if not a["ok"]:
            rank, dept = holder["rank"], holder["dept"]
        await db.run("UPDATE users SET name=?, discord_id=?, pw_hash=?, pw_set=?, rank=?, dept=? WHERE sid=?",
                     name[:60], str(member.id), hash_password(pw), t, rank, dept, sid)
        await db.run("DELETE FROM sessions WHERE sid=?", sid)
        _roles_cache.pop(str(holder.get("discord_id")), None)
        await db.audit(0, "Перепривʼязано Discord", sid, f"{holder.get('discord_id') or 'без Discord'} → {member.id}")
    elif await db.one("SELECT sid FROM users WHERE sid=? AND status IN ('removed','dismissed')", sid):  # повернувся — той самий жетон, оновлена картка
        await db.run("UPDATE users SET name=?, discord_id=?, pw_hash=?, pw_set=?, rank=?, dept=?, since=?, status='active', blocked=0, callsign=NULL WHERE sid=?",
                     name[:60], str(member.id), hash_password(pw), t, rank, dept, t, sid)
    else:
        await db.run("INSERT INTO users(sid,name,discord_id,pw_hash,pw_set,rank,dept,since,created) VALUES(?,?,?,?,?,?,?,?,?)",
                     sid, name[:60], str(member.id), hash_password(pw), t, rank, dept, t, t)
    approver = await db.one("SELECT sid FROM users WHERE discord_id=?", str(reviewer.id)) if reviewer else None
    await db.audit(approver["sid"] if approver else 0, "Оформлено допуск до ЄІС", sid,
                   f"{'підтвердив ' + reviewer.display_name if reviewer else 'через Discord'} · {rank_name(rank) if a['ok'] else 'без ролей СБУ'}")
    new_u = {"sid": sid, "name": name[:60], "rank": rank, "dept": dept, "discord_id": str(member.id)}
    if a["ok"]:
        await set_nick(new_u, member)
    await send_audit(new_u, await user(approver["sid"]) if approver else None)
    return a, pw


async def change_name(member: discord.Member, name: str) -> dict:
    """Зміна імені персонажа: оновлює картку й нікнейм, повідомляє керівництво через кадровий аудит."""
    u = await db.one("SELECT * FROM users WHERE discord_id=?", str(member.id))
    if not u:
        raise Fail("Допуск ще не оформлено. Натисніть «Отримати допуск».")
    old = u["name"]
    await db.run("UPDATE users SET name=? WHERE sid=?", name[:60], u["sid"])
    u["name"] = name[:60]
    await db.audit(0, "Зміна персональних даних", u["sid"], f"{old} → {u['name']}")
    await send_audit(u)
    await set_nick(u, member)
    return u


async def reset_own_password(member: discord.Member) -> tuple[dict, str]:
    u = await db.one("SELECT * FROM users WHERE discord_id=? AND status NOT IN ('removed','dismissed')", str(member.id))
    if not u:
        raise Fail(await no_account_reason(member))
    pw = new_password()
    await db.run("UPDATE users SET pw_hash=?, pw_set=? WHERE sid=?", hash_password(pw), now_ms(), u["sid"])
    await db.run("DELETE FROM sessions WHERE sid=?", u["sid"])
    await db.audit(0, "Новий код доступу", u["sid"], "самостійно через Discord, попередні входи завершено")
    return u, pw


async def no_account_reason(member: discord.Member) -> str:
    """Чому за цим Discord немає чинного допуску — і що саме робити далі (щоб людина не ходила по колу)."""
    did = str(member.id)
    req = await db.one("SELECT * FROM access_requests WHERE discord_id=? ORDER BY id DESC LIMIT 1", did)
    if req and req["status"] == "wait":
        return (f"Заявку {style.doc_no('ЗД', req['id'])} (жетон №{req['sid']}) ще розглядає ВКПП — код надійде в особисті одразу після "
                "підтвердження. «Перевірити допуск» покаже статус і нагадає ВКПП.")
    gone = await db.one("SELECT sid, status FROM users WHERE discord_id=?", did)
    if gone:
        why = "звільнення" if gone["status"] == "dismissed" else "вихід із сервера чи зняття ролей"
        return f"Допуск на жетон №{gone['sid']} анульовано ({why}). Натисніть «Отримати допуск» — картку з тим самим жетоном буде відновлено."
    sid = None
    if req:
        sid = req["sid"]
    else:  # жетон із нікнейму «… | 12345»
        m = re.search(r"(\d{3,8})\s*$", member.display_name or "")
        sid = int(m.group(1)) if m else None
    if sid:
        state, holder = await badge_holder(sid, did)
        if state == "orphan":
            return (f"Картка з жетоном №{sid} прив'язана до іншого (старого або відв'язаного) Discord-акаунта. Натисніть «Отримати допуск» "
                    "і вкажіть цей самий жетон — після підтвердження ВКПП картку буде перепривʼязано до цього акаунта, історія збережеться.")
        if state == "busy":
            return BADGE_BUSY.format(sid=sid, name=holder["name"])
    return "Допуск ще не оформлено. Натисніть «Отримати допуск» і вкажіть номер жетона та ім'я персонажа."


async def member_left(member: discord.Member):
    """Вийшов або кікнули з сервера — усі входи в кабінет завершуються одразу."""
    u = await db.one("SELECT * FROM users WHERE discord_id=?", str(member.id))
    _roles_cache.pop(str(member.id), None)
    if not u or u["status"] == "dismissed":  # звільненого вже оформлено; картка лишається в архіві як «звільнений»
        return
    await remove_account(u)


async def offboard(sid: int, reason: str):
    """Співробітник більше не в СБУ (звільнення, архів, вихід / кік із Discord): особисті документи прибираються.
    Збій тут не скасовує саме звільнення — лише пишеться в журнал."""
    try:
        import flags
        await flags.on_user_gone(sid, f"Звільнено / вибув: {reason}")
    except Exception:
        log.exception("Статус розслідування №%s (%s)", sid, reason)
    try:
        await db.run("UPDATE callsigns SET status='cancel' WHERE sid=? AND status='wait'", sid)
        import cars
        await cars.purge_owner(sid, reason)
    except Exception:
        log.exception("Не вдалося прибрати особисті документи №%s (%s)", sid, reason)


async def dismiss(actor: dict, u: dict, action: str, basis: str, ref: str = "") -> str | None:
    """Звільнення: архів, вихід із кабінету, усі ролі, виключення з Discord, кадровий аудит. Повертає, чого Discord не дав зробити."""
    await db.run("UPDATE users SET status='dismissed' WHERE sid=?", u["sid"])
    await db.run("DELETE FROM sessions WHERE sid=?", u["sid"])
    await offboard(u["sid"], basis)
    text, ok = await expel(u, f"Сова: {basis}")
    await db.audit(actor["sid"], action, u["sid"], ref + text)
    roles_changed()
    return None if ok else text


async def expel(u: dict, reason: str) -> tuple[str, bool]:
    """Знімає всі ролі й виключає з Discord-сервера. Повертає підсумок для кадрового аудиту й чи все вдалося; збій Discord не скасовує звільнення."""
    if not u.get("discord_id"):
        return "Discord не прив'язано — ролі й сервер перевірте вручну", False
    done, ok = [], True
    try:
        m = await member_of(u["discord_id"], fresh=True)
        if not m:
            return "на сервері Discord уже немає", True
        try:  # окремо від виключення: якщо бракує права виключати, ролі все одно знято
            # ролі інтеграцій (буст) і вищі за роль бота Discord зняти не дасть
            await m.edit(roles=[r for r in m.roles if not r.is_default() and not r.is_assignable()], reason=reason)
            done.append("ролі знято")
        except discord.HTTPException as ex:
            log.warning("Звільнення №%s: ролі не знято: %s", u["sid"], ex)
            done.append("РОЛІ НЕ ЗНЯТО")
            ok = False
        await m.kick(reason=reason)
        done.append("виключено з Discord-сервера")
    except Exception as ex:
        log.warning("Звільнення №%s: не виключено з сервера: %s", u["sid"], ex)
        done.append("НЕ ВИКЛЮЧЕНО з Discord — перевірте права бота й виключіть вручну")
        ok = False
    finally:
        _roles_cache.pop(str(u["discord_id"]), None)
    return " · ".join(done), ok


async def remove_account(u: dict):
    """Немає на Discord-сервері → обліковий запис видаляється з сайту (вхід закрито, зникає з усіх списків).
    Запис лишається в архіві бази, щоб не зламати історію документів; повернувся на сервер — «Отримати допуск» знову (той самий жетон)."""
    if u["status"] == "removed":
        return
    await db.run("UPDATE users SET status='removed', discord_id=NULL, callsign=NULL WHERE sid=?", u["sid"])
    await db.run("DELETE FROM sessions WHERE sid=?", u["sid"])
    await db.run("UPDATE callsigns SET status='cancel' WHERE sid=? AND status='wait'", u["sid"])
    _roles_cache.pop(str(u.get("discord_id")), None)
    await db.audit(0, "Видалено обліковий запис", u["sid"], f"немає на Discord-сервері СБУ · {rank_name(u['rank'])} · Discord {u.get('discord_id')}")
    await send_audit(u)
    log.info("Видалено обліковий запис №%s %s: немає на сервері", u["sid"], u["name"])
    await offboard(u["sid"], "вихід або виключення з Discord-сервера СБУ")


# ---------------------------------------------------------------- файли
# Посилання Discord на вкладення підписане й діє ~добу (параметр ex= у посиланні — час закінчення, hex-секунди).
# Тримаємо його в пам'яті й у базі до закінчення терміну — після перезапуску бот не перепитує Discord про кожен файл.
_url_cache: dict[str, tuple[float, str]] = {}  # fid → (діє до, unix-секунди; посилання)
_url_gate = asyncio.Semaphore(3)  # не більше 3 запитів до каналу файлів одночасно — інакше ліміт Discord (429)


def _url_until(url: str) -> float:
    """До якого моменту посилання можна віддавати: за пів години до ex=, інакше — 6 годин."""
    now = time.time()
    try:
        ex = int(url.split("ex=", 1)[1].split("&", 1)[0], 16)
        if now < ex < now + 30 * 86400:
            return ex - 1800
    except (IndexError, ValueError):
        pass
    return now + 6 * 3600


async def _remember_url(fid: str, url: str):
    until = _url_until(url)
    _url_cache[fid] = (until, url)
    await db.run("UPDATE files SET url=?, url_exp=? WHERE id=?", url, int(until), fid)


async def store_file(data: bytes, filename: str, ctype: str, uploader: int) -> str:
    max_mb = ov.upload_limit_mb(config.MAX_UPLOAD_MB)
    if len(data) > max_mb * 1024 * 1024:
        raise Fail(f"Файл більший за {max_mb:g} МБ.", 413)
    ch = await channel("files")
    if not ch:
        raise Fail("Сховище файлів ще не налаштовано.", 503)
    msg = await ch.send(content=f"Файл від №{uploader}", file=discord.File(io.BytesIO(data), filename=filename[:100] or "file"))
    fid = secrets.token_urlsafe(12)
    await db.run("INSERT INTO files(id,ch_id,msg_id,filename,ctype,size,uploader,t) VALUES(?,?,?,?,?,?,?,?)",
                 fid, str(ch.id), str(msg.id), filename[:100], ctype[:100], len(data), uploader, now_ms())
    if msg.attachments:
        await _remember_url(fid, msg.attachments[0].url)
    return fid


async def file_url(fid: str) -> str:
    """Посилання Discord на файл живе ~доба: чинне беремо з пам'яті чи бази, прострочене — свіже з повідомлення."""
    hit = _url_cache.get(fid)
    if hit and time.time() < hit[0]:
        return hit[1]
    row = await db.one("SELECT * FROM files WHERE id=?", fid)
    if not row:
        raise Fail("Файл не знайдено.", 404)
    if row.get("url") and time.time() < (row.get("url_exp") or 0):
        _url_cache[fid] = (row["url_exp"], row["url"])
        return row["url"]
    async with _url_gate:
        hit = _url_cache.get(fid)  # поки чекали в черзі, інший запит міг уже взяти це посилання
        if hit and time.time() < hit[0]:
            return hit[1]
        ch = bot.get_channel(int(row["ch_id"])) or await bot.fetch_channel(int(row["ch_id"]))
        msg = await ch.fetch_message(int(row["msg_id"]))
        if not msg.attachments:
            raise Fail("Файл видалено з Discord.", 410)
        await _remember_url(fid, msg.attachments[0].url)
    return msg.attachments[0].url
