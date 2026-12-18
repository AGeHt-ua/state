"""Статусні ролі в Discord, синхронні з «Совою»:
• «Догана» — поки діє письмова чи сувора догана (видали → роль є; зняли, скасували, минув строк → ролі немає);
• «Під службовим розслідуванням» — поки співробітника оголошено фігурантом розслідування.
  На цей час звільнення неможливе: ні рапортом за власним бажанням, ні перенесенням в архів
  (дисциплінарне звільнення за висновком розслідування — можливе, воно й завершує статус).
Ролі бот створює сам (якщо їх немає на сервері) і звіряє кожні 10 хвилин — так знімаються догани, у яких минув строк."""
import asyncio
import json
import logging

import discord

import core
import overrides as ov
from core import Fail
from db import db, now_ms
from roles import rank_name

log = logging.getLogger("sova.flags")

FLAGS = {  # ключ: (назва ролі в Discord, колір)
    "reprimand": ("Догана", 0xC0392B),
    "invest": ("Під службовим розслідуванням", 0xE67E22),
}
REASON_MAX = 500
_lock = asyncio.Lock()
_ids: dict[str, int] = {}


# ---------------------------------------------------------------- ролі
async def role_ids() -> dict[str, int]:
    """ID ролей; немає на сервері — бот створює (нова роль стає нижче ролі бота, тож він може її видавати)."""
    g = core.guild()
    if not g:
        return dict(_ids)
    saved = await db.get_setting("flag_roles", {}) or {}
    changed = False
    for k, (name, color) in FLAGS.items():
        r = g.get_role(int(saved[k])) if saved.get(k) else None
        if not r:
            r = discord.utils.get(g.roles, name=name)
        if not r:
            try:
                r = await g.create_role(name=name, colour=discord.Colour(color), mentionable=False, hoist=False,
                                        reason="Сова: статусна роль (синхронізується з карткою)")
                log.info("Створено роль «%s»", name)
            except discord.HTTPException as ex:
                log.warning("Не вдалося створити роль «%s»: %s", name, ex)
                continue
        _ids[k] = r.id
        if str(saved.get(k)) != str(r.id):
            saved[k], changed = str(r.id), True
    if changed:
        await db.set_setting("flag_roles", saved)
    return dict(_ids)


async def wanted(sid: int) -> set[str]:
    u = await core.user(sid)
    if not u or u["status"] in ("dismissed", "removed"):
        return set()
    out = set()
    if await db.one("SELECT id FROM discipline WHERE sid=? AND status='active' AND kind IN ('reprimand','severe') AND expires>?", sid, now_ms()):
        out.add("reprimand")
    if await active_hold(sid):
        out.add("invest")
    return out


async def sync(sid: int, reason: str = "Сова: статус співробітника") -> bool:
    """Ролі «Догана» / «Під службовим розслідуванням» однієї людини — за даними «Сови». Збій Discord не ламає дію на сайті."""
    try:
        async with _lock:
            ids = await role_ids()
            u = await core.user(sid)
            if not ids or not u or not u.get("discord_id"):
                return False
            m = await core.member_of(u["discord_id"], fresh=True)
            if not m:
                return False
            want = {ids[k] for k in await wanted(sid) if k in ids}
            have = {r.id for r in m.roles} & set(ids.values())
            g = m.guild
            add = [g.get_role(r) for r in want - have if g.get_role(r)]
            rem = [g.get_role(r) for r in have - want if g.get_role(r)]
            if add:
                await m.add_roles(*add, reason=reason)
            if rem:
                await m.remove_roles(*rem, reason=reason)
            if add or rem:
                log.info("Статусні ролі №%s: +%s −%s", sid, [r.name for r in add], [r.name for r in rem])
            return True
    except discord.Forbidden:
        log.warning("Немає прав змінити статусні ролі №%s — роль бота має бути вище «Догана» / «Під службовим розслідуванням»", sid)
    except Exception:
        log.exception("Статусні ролі №%s", sid)
    return False


def later(sid: int, reason: str = "Сова: статус співробітника"):
    asyncio.create_task(sync(sid, reason))


async def reconcile():
    """Повна звірка: усі, кому роль потрібна, і всі, хто її має (у кеші сервера), — ролі за даними «Сови»."""
    ids = await role_ids()
    g = core.guild()
    if not g or not ids:
        return
    t = now_ms()
    sids = {r["sid"] for r in await db.all("SELECT DISTINCT sid FROM discipline WHERE status='active' AND kind IN ('reprimand','severe') AND expires>?", t)}
    sids |= {r["sid"] for r in await db.all("SELECT DISTINCT sid FROM holds WHERE ended IS NULL")}
    # нещодавно погашені / зняті (за 30 діб) — щоб зняти роль, навіть якщо людини немає в кеші сервера
    old = t - 30 * core.DAY
    recent = {r["sid"] for r in await db.all("SELECT DISTINCT sid FROM discipline WHERE kind IN ('reprimand','severe') AND issued>?", old)}
    recent |= {r["sid"] for r in await db.all("SELECT DISTINCT sid FROM holds WHERE ended>?", old)}
    prev = {int(x) for x in (await db.get_setting("flag_sids", []) or [])}  # кому ролі видавали минулого разу — щоб зняти й тим, кого немає в кеші
    holders = set()
    for rid in ids.values():
        r = g.get_role(rid)
        for m in (r.members if r else []):
            u = await db.one("SELECT sid FROM users WHERE discord_id=?", str(m.id))
            if u:
                holders.add(u["sid"])
            else:  # роль у людини без картки «Сови» — знімаємо
                try:
                    await m.remove_roles(r, reason="Сова: немає картки співробітника")
                except discord.HTTPException:
                    pass
    for sid in sids | holders | prev | recent:
        await sync(sid, "Сова: звірка статусних ролей")
    await db.set_setting("flag_sids", sorted(sids))


async def loop():
    await asyncio.sleep(90)
    while True:
        try:
            await reconcile()
        except Exception:
            log.exception("Звірка статусних ролей")
        await asyncio.sleep(600)


# ---------------------------------------------------------------- службове розслідування (статус фігуранта)
def can_hold(u: dict) -> bool:
    """Оголошувати й знімати статус: ВВБ або керівництво СБУ (поріг «disc_chief»)."""
    import discipline
    return not u.get("curator_ro") and (discipline.is_vvb(u) or u["rank"] >= ov.P("disc_chief"))


async def active_hold(sid: int) -> dict | None:
    return await db.one("SELECT * FROM holds WHERE sid=? AND ended IS NULL ORDER BY id DESC LIMIT 1", sid)


async def dismiss_block(sid: int):
    """Звільнення неможливе, поки людина під службовим розслідуванням."""
    h = await active_hold(sid)
    if h:
        raise Fail(f"Співробітник перебуває під службовим розслідуванням (з {_d(h['since'])}) — звільнення неможливе до його завершення.", 409)


def _d(t: int) -> str:
    import style
    return style.when(t)


async def hold(u: dict, b: dict) -> dict:
    if not can_hold(u):
        raise Fail("Оголошувати службове розслідування можуть ВВБ і керівництво СБУ.", 403)
    try:
        sid = int(b.get("sid") or 0)
    except (TypeError, ValueError):
        sid = 0
    t = await core.user(sid)
    if not t or t["status"] in ("dismissed", "removed"):
        raise Fail("Співробітника не знайдено.")
    if t["sid"] == u["sid"]:
        raise Fail("Не можна оголосити розслідування щодо себе.")
    if t["dept"] in ("curator", "prosecutor"):
        raise Fail("Це не співробітник СБУ.")
    if await active_hold(sid):
        raise Fail("Співробітник уже під службовим розслідуванням.")
    reason = " ".join(str(b.get("reason") or "").split())[:REASON_MAX]
    if len(reason) < 5:
        raise Fail("Вкажіть підставу (коротко, за що розслідування).")
    insp = None
    if b.get("inspection"):
        import discipline
        try:
            insp = await discipline.insp_get(int(b["inspection"]))
        except (TypeError, ValueError):
            raise Fail("Некоректний номер справи ВВБ.")
        if insp["sid"] != sid:
            raise Fail("Справа ВВБ стосується іншого співробітника.")
        if insp["status"] == "closed":
            raise Fail("За цією справою висновок уже затверджено.")
    hid = await db.run("INSERT INTO holds(sid,reason,inspection,by_sid,since) VALUES(?,?,?,?,?)",
                       sid, reason, insp["id"] if insp else None, u["sid"], now_ms())
    await db.audit(u["sid"], "Оголошено службове розслідування", sid, reason[:120] + (f" · {insp.get('regno') or ''}" if insp else ""))
    later(sid, "Сова: оголошено службове розслідування")
    asyncio.create_task(_notice(t, u, True, reason))
    return await db.one("SELECT * FROM holds WHERE id=?", hid)


async def end(u: dict | None, sid: int, note: str = "", auto: str = "") -> bool:
    """Завершити статус (рішення ВВБ / керівництва або автоматично: справу закрито, людину звільнено наказом)."""
    h = await active_hold(sid)
    if not h:
        if u and not auto:
            raise Fail("Співробітник не перебуває під службовим розслідуванням.")
        return False
    if u and not auto and not can_hold(u):
        raise Fail("Завершити розслідування можуть ВВБ і керівництво СБУ.", 403)
    note = (auto or " ".join(str(note or "").split()))[:REASON_MAX]
    await db.run("UPDATE holds SET ended=?, ended_by=?, end_note=? WHERE id=?", now_ms(), u["sid"] if u else 0, note or None, h["id"])
    await db.audit(u["sid"] if u else 0, "Завершено службове розслідування", sid, note[:120])
    later(sid, "Сова: службове розслідування завершено")
    t = await core.user(sid)
    if t and t["status"] not in ("dismissed", "removed"):
        asyncio.create_task(_notice(t, u, False, note))
    return True


async def on_case(iid: int, why: str):
    """Справу ВВБ закрито / видалено — пов'язаний статус завершується."""
    for h in await db.all("SELECT sid FROM holds WHERE inspection=? AND ended IS NULL", iid):
        await end(None, h["sid"], auto=why)


async def _notice(t: dict, u: dict | None, on: bool, text: str):
    """Особисто фігуранту: оголошено / завершено (без матеріалів справи)."""
    try:
        if not t.get("discord_id"):
            return
        m = await core.member_of(t["discord_id"])
        if not m:
            return
        import style
        if on:
            e = discord.Embed(title="🔎 Вас оголошено фігурантом службового розслідування", color=FLAGS["invest"][1],
                              description=f"**Підстава:** {style.esc(text)}\n\nДо завершення розслідування **звільнення неможливе** "
                                          "(ні рапортом за власним бажанням, ні іншим шляхом). Матеріали справи веде ВВБ.")
        else:
            e = discord.Embed(title="✅ Службове розслідування щодо вас завершено", color=0x5FB37A,
                              description=f"{style.esc(text)}" if text else None)
        if u:
            e.set_footer(text=f"{rank_name(u['rank'])} {u['name']} · ЄІС «Сова»")
        await m.send(embed=e)
    except discord.HTTPException:
        pass
    except Exception:
        log.exception("Сповіщення про розслідування №%s", t.get("sid"))


async def listing(u: dict) -> dict:
    """Для сторінки «Дисципліна»: хто зараз під розслідуванням (бачать ВВБ і керівництво) + свій статус."""
    mine = await active_hold(u["sid"])
    out = {"can": can_hold(u), "mine": {"since": mine["since"]} if mine else None, "active": [], "past": []}
    if not (can_hold(u) or u["rank"] >= ov.P("disc_journal_all")):
        return out
    rows = await db.all("SELECT * FROM holds ORDER BY id DESC LIMIT 150")
    for h in rows:
        p, by = await core.user(h["sid"]), await core.user(h["by_sid"])
        eb = await core.user(h["ended_by"]) if h["ended_by"] else None
        insp = await db.one("SELECT id, regno, status FROM inspections WHERE id=?", h["inspection"]) if h["inspection"] else None
        x = {"id": h["id"], "sid": h["sid"], "reason": h["reason"], "since": h["since"], "ended": h["ended"], "endNote": h["end_note"],
             "target": {"name": p["name"], "rankName": rank_name(p["rank"]), "dept": p["dept"]} if p else None,
             "by": f"{rank_name(by['rank'])} {by['name']}" if by else "—",
             "endedBy": (f"{rank_name(eb['rank'])} {eb['name']}" if eb else ("автоматично" if h["ended"] else None)),
             "case": {"id": insp["id"], "regno": insp["regno"]} if insp and insp["status"] != "deleted" else None}
        (out["active"] if not h["ended"] else out["past"]).append(x)
    out["past"] = out["past"][:30]
    return out


async def on_user_gone(sid: int, why: str):
    """Людину звільнено наказом / вона пішла із сервера: статус завершується, ролі знімаються."""
    await end(None, sid, auto=why)
    later(sid, "Сова: звільнення")
