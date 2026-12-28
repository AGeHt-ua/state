"""HTTP API для сайту (GitHub Pages). Сайт не має своєї бази — усе тут."""
import asyncio
import hmac
import json
import re
import logging
import secrets
import time

from aiohttp import web

import admin
import callsigns
import castro_link
import games
import promo
import finance
import protocols
import cars
import tasks
import wtasks
import candidates
import bonus
import cases
import depts
import discipline
import flags
import docpost
import kb
import library
import memo
import news
import orders
import petitions
import notify
import config
import core
import review
import tunnel
import overrides as ov
from core import ACTS, RAP_TYPES, Fail
from db import db, now_ms
from roles import DEPTS, OPS_DEPTS, PRESS_ROLE, RANK_ROLES, RANKS, SBU_ROLE, SENIOR_FROM, SENIOR_ROLE, nickname, rank_name

log = logging.getLogger("sova.api")
routes = web.RouteTableDef()
_attempts: dict[str, list[float]] = {}


# ---------------------------------------------------------------- службове
@web.middleware
async def cors_and_errors(request: web.Request, handler):
    origin = request.headers.get("Origin", "")
    allowed = origin if origin in config.SITE_ORIGINS else ""
    if request.method == "OPTIONS":
        resp = web.Response(status=204)
    else:
        try:
            if db.maintenance or db.conn is None:
                raise Fail("Триває обслуговування бази «Сови». Спробуйте за хвилину.", 503)
            resp = await handler(request)
        except Fail as e:
            resp = web.json_response({"error": str(e)}, status=e.status)
        except web.HTTPException as e:
            resp = e
        except Exception:
            log.exception("Помилка API %s %s", request.method, request.path)
            resp = web.json_response({"error": "Внутрішня помилка сервера. Спробуйте ще раз."}, status=500)
    if allowed:
        resp.headers["Access-Control-Allow-Origin"] = allowed
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Max-Age"] = "7200"
    return resp


def token_of(request: web.Request) -> str | None:
    h = request.headers.get("Authorization", "")
    return h[7:] if h.startswith("Bearer ") else None


def client_ip(request: web.Request) -> str:
    """Справжня адреса відвідувача — від ретранслятора ("" — невідома). Заголовку віримо лише разом із ключем
    ретранслятора: інакше той, хто звертається до бота напряму, вписав би будь-яку адресу."""
    if not hmac.compare_digest(request.headers.get("X-Sova-Relay", "").encode(), tunnel.relay_token().encode()):
        return ""
    return request.headers.get("X-Sova-Client-IP", "").strip()


async def auth(request: web.Request) -> dict:
    u = await core.session_user(token_of(request))
    if not u:
        raise Fail("Сесія завершилась. Увійдіть знову.", 401)
    a = await core.access(u)
    if not a["ok"]:
        raise Fail(f"Доступ закрито: {a['why']}.", 403)
    if u["dept"] == "curator":
        # Куратор: бачить усе як Голова, але лише переглядає; змінювати може тільки адмін-панель і схвалення премій
        u = {**u, "rank": 15, "curator": True, "curator_ro": True}
        if request.method != "GET" and not (request.path.startswith("/api/admin") or request.path in ("/api/logout",)
                                             or (request.path.startswith("/api/bonus/") and request.path.endswith("/status"))
                                             or request.path.startswith(("/api/tasks", "/api/wtasks"))  # завдання тижня ставить саме Куратор
                                             or re.fullmatch(r"/api/acts/\d+/decision", request.path)):  # лише звіти за власними завданнями тижня (див. acts_decide)
            raise Fail("Куратор має наглядовий доступ: лише перегляд.", 403)
    return u


async def body(request: web.Request) -> dict:
    try:
        b = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise Fail("Некоректний запит.")
    if not isinstance(b, dict):
        raise Fail("Некоректний запит.")
    return b


def public_user(u: dict) -> dict:
    if u["dept"] == "curator":  # куратор ніде не світиться: у журналах — лише посада
        return {"sid": u["sid"], "name": "Куратор СБУ", "rank": 0, "rankName": "Куратор СБУ", "dept": "curator",
                "deptName": "Куратор СБУ", "since": u["since"], "status": u["status"]}
    return {"sid": u["sid"], "name": u["name"], "rank": u["rank"], "rankName": rank_name(u["rank"]),
            "dept": u["dept"], "deptName": DEPTS[u["dept"]]["n"], "since": u["since"], "status": u["status"]}


async def people_map(sids) -> dict:
    sids = list({s for s in sids if s})
    if not sids:
        return {}
    rows = await db.all(f"SELECT * FROM users WHERE sid IN ({','.join('?' * len(sids))})", *sids)
    return {r["sid"]: public_user(r) for r in rows}


def limit_login(key: str):
    now = time.time()
    hits = [t for t in _attempts.get(key, []) if now - t < 600]
    if len(hits) >= 10:
        raise Fail("Забагато спроб входу. Зачекайте 10 хвилин.", 429)
    hits.append(now)
    _attempts[key] = hits
    if len(_attempts) > 2000:  # старі ключі не накопичуються в памʼяті
        for k in [k for k, v in _attempts.items() if now - v[-1] >= 600]:
            _attempts.pop(k, None)


# ---------------------------------------------------------------- вхід
@routes.post("/api/castro/access")
async def castro_access(request):
    """Сервер CASTRO CONTROL питає, чи може співробітник надсилати оголошення (підпис HMAC, див. castro_link)."""
    return await castro_link.handle_access(request)


@routes.get("/api/health")
async def health(request):
    return web.json_response({"ok": True, "discord": bool(core.guild()), "time": now_ms()})


@routes.get("/api/relay-key")
async def relay_key(request):
    return web.json_response({"key": tunnel.public_key_b64()})


@routes.get("/api/meta")
async def meta(request):
    c = await core.coef()
    return web.json_response({
        "ranks": [{"n": n, "g": g, "days": d} for n, g, d in RANKS],
        "depts": {k: {"s": v["s"], "n": v["n"], "color": f"#{v['color']:06x}"} for k, v in DEPTS.items()},
        "opsDepts": OPS_DEPTS,
        "acts": {k: {"n": v[0], "p": c[k], "d": v[2], "art": v[3], "off": k in core.ACTS_OFF} for k, v in ACTS.items()},
        "rapTypes": RAP_TYPES,
        "orderTo": True,  # бот уміє адресувати накази відділам і людині; без цього сайт такого вибору не дає
    })


@routes.post("/api/login")
async def login(request):
    b = await body(request)
    sid = str(b.get("sid", "")).strip()
    # за тунелем request.remote завжди 127.0.0.1: справжня адреса — від ретранслятора, інакше чужі 10 спроб блокували б вхід власнику номера
    # Спільного ліміту на номер немає навмисно: ним будь-хто блокував би вхід власнику, а випадковий код
    # (10 символів, core.new_password) підібрати з багатьох адрес нереально
    limit_login(f"{client_ip(request) or request.remote}:{sid}")
    u = await db.one("SELECT * FROM users WHERE sid=?", int(sid)) if sid.isdigit() else None
    if not u or not await asyncio.to_thread(core.check_password, str(b.get("password", "")), u["pw_hash"]):  # не блокує API
        raise Fail("Невірний номер жетона або код доступу.", 401)
    a = await core.access(u, fresh=True)
    if not a["ok"]:
        raise Fail(f"Вхід відхилено: {a['why']}.", 403)
    token = await core.new_session(u["sid"])
    return web.json_response({"token": token, "me": public_user(u), "multi": a.get("multi", False)})


@routes.post("/api/logout")
async def logout(request):
    t = token_of(request)
    if t:
        await core.end_session(t)
    return web.json_response({"ok": True})


async def my_stats(u: dict) -> dict:
    """Детальна особиста статистика: бали й звіти за весь час, тижні, види дій, рекорди."""
    from collections import defaultdict
    c = await core.coef()
    rows = await db.all("SELECT type, qty, status, t, custom FROM acts WHERE by_sid=? AND status!='deleted' ORDER BY t", u["sid"])
    pts = lambda a: c.get(a["type"], 0) * (a["qty"] or 1)
    ok = [a for a in rows if a["status"] == "ok"]
    ws0, week = core.week_start(0), 7 * core.DAY
    wk = lambda t: (ws0 - t + week - 1) // week if t < ws0 else 0     # 0 — поточний тиждень, 1 — минулий…
    by_week = defaultdict(lambda: [0, 0])
    for a in ok:
        b = by_week[wk(a["t"])]; b[0] += pts(a); b[1] += 1
    weeks = [{"t": ws0 - i * week, "pts": by_week[i][0], "n": by_week[i][1]} for i in range(11, -1, -1)]
    best = max(by_week.items(), key=lambda kv: kv[1][0], default=None)
    def by_type(items):
        types = defaultdict(lambda: [0, 0])
        for a in items:
            k = core.act_name(a) if a["type"] != core.OTHER else "Інше (свій тип дії)"
            types[k][0] += 1; types[k][1] += pts(a)
        return sorted(({"name": k, "n": v[0], "pts": v[1]} for k, v in types.items()), key=lambda x: -x["pts"])[:10]
    # поточний тиждень: по днях, види дій, стан поданих звітів, місце у відділі
    cur = [a for a in rows if a["t"] >= ws0]
    cur_ok = [a for a in cur if a["status"] == "ok"]
    days = [{"t": ws0 + i * core.DAY, "pts": sum(pts(a) for a in cur_ok if ws0 + i * core.DAY <= a["t"] < ws0 + (i + 1) * core.DAY),
             "n": len([a for a in cur_ok if ws0 + i * core.DAY <= a["t"] < ws0 + (i + 1) * core.DAY])} for i in range(7)]
    allw = await core.week_points_all(0)
    mates = [r["sid"] for r in await db.all("SELECT sid FROM users WHERE dept=? AND status IN ('active','vacation')", u["dept"])]
    board = sorted(((allw.get(s, 0), s) for s in mates), reverse=True)
    place = next((n + 1 for n, (p, s) in enumerate(board) if s == u["sid"] and p > 0), None)  # без балів місця немає
    cur_rej = len([a for a in cur if a["status"] == "rej"])
    week_out = {"pts": sum(pts(a) for a in cur_ok), "ok": len(cur_ok), "rej": cur_rej, "wait": len([a for a in cur if a["status"] == "wait"]),
                "submitted": len(cur), "quality": round(100 * len(cur_ok) / max(1, len(cur_ok) + cur_rej)) if cur_ok or cur_rej else None,
                "days": days, "types": by_type(cur_ok), "place": place, "of": len(board), "prev": by_week[1][0], "prevN": by_week[1][1]}
    first = ok[0]["t"] if ok else None
    n_weeks = max(1, wk(first) + 1) if first else 1
    total = sum(pts(a) for a in ok)
    return {
        "pointsAll": total, "ok": len(ok), "rej": len([a for a in rows if a["status"] == "rej"]), "wait": len([a for a in rows if a["status"] == "wait"]),
        "submitted": len(rows), "quality": round(100 * len(ok) / max(1, len(ok) + len([a for a in rows if a["status"] == "rej"]))),
        "avgWeek": round(total / n_weeks, 1), "first": first, "since": u.get("since"),
        "best": {"t": ws0 - best[0] * week, "pts": best[1][0], "n": best[1][1]} if best else None,
        "weeks": weeks, "types": by_type(ok), "week": week_out,
        "balance": await promo.balance(u),
    }


@routes.get("/api/me/stats")
async def me_stats(request):
    return web.json_response(await my_stats(await auth(request)))


@routes.get("/api/me")
async def me(request):
    u = await auth(request)
    return web.json_response({
        "me": public_user(u),
        "points": await core.week_points(u["sid"]), "pointsPrev": await core.week_points(u["sid"], 1),
        "modules": ov.C("modules"), "banner": (lambda b: b if b["text"] and (not b["until"] or b["until"] > now_ms()) else None)(ov.C("banner")),
        # за весь час: бали підтверджених звітів (за поточною вартістю) і їх кількість — без обмеження списку звітів
        "pointsAll": await promo._points(u["sid"]),
        "actsOk": (await db.one("SELECT COUNT(*) AS n FROM acts WHERE by_sid=? AND status='ok'", u["sid"]))["n"],
        "promo": await core.promo_check(u),
        "allowedActs": [k for k in ACTS if core.act_allowed(u, k)],
        "pending": {
            "acts": len([a for a in await db.all("SELECT * FROM acts WHERE status='wait'") if core.can_approve_act(u, a)]),
            "raps": len([r for r in await db.all("SELECT * FROM raps WHERE status='wait'") if core.can_approve_rap(u, r)]),
            "prot": len(await protocols.to_approve(u)),
            "hr": await hr_pending(u),
            "cases": await cases.pending(u),
            "disc": await disc_pending(u),
            "exams": (await db.one("SELECT COUNT(*) AS n FROM attempts WHERE status='submitted'"))["n"] if library.is_examiner(u) else 0,
            "orders": await orders.pending(u) if orders.can_prepare(u) else 0,
            "callsign": await callsigns.pending(u),
            "fin": await finance.pending(u) if finance.can_view(u) else 0,
            "pet": await petitions.pending(u) if ov.module_on("pet") else 0,
            "cars": await cars.pending(u) if ov.module_on("cars") else 0,
            "tasks": await tasks.pending(u) if ov.module_on("tasks") and u["dept"] != "prosecutor" else 0,
        },
        "fin": finance.rights(u),
        "pet": {"prepare": petitions.can_prepare(u), "approve": petitions.is_approver(u)},
        "callsign": {"eligible": callsigns.eligible(u), "current": u.get("callsign")},
        "hr": hr_rights(u),
        "cases": cases.rights(u),
        "tasks": tasks.rights(u) if u["dept"] != "prosecutor" else None,
        "control": depts.control_depts(u),
        "admin": core.is_admin(u), "curator": bool(u.get("curator_ro")),
        "auditView": u["rank"] >= ov.P("audit_view") or core.has_dept_role(u, "vkpp"),
        "kb": {"sync": u["rank"] >= ov.P("kb_sync"), "lib": library.can_edit_lib(u), "exam": library.is_examiner(u), "memo": memo.can_edit(u)},
        "appoint": {"prepare": True, "sign": orders.can_sign(u), "scope": orders.scope(u)} if orders.can_prepare(u) else None,
        "disc": {"active": len(await discipline.active_blocking(u["sid"])), "journal": discipline.can_journal(u), "vvb": discipline.is_vvb(u)},
        "bonus": {"manage": bonus.can_manage(u) or bool(u.get("curator")), "finalize": bonus.can_finalize(u)},
        "gameBadges": await games.badges(u["sid"]),
    })


# ---------------------------------------------------------------- клопотання (суд, прокурор, Мін'юст, довільні)
def _pet_module():
    if not ov.module_on("pet"):
        raise Fail("Розділ «Клопотання» вимкнено в адмін-панелі.", 403)


@routes.get("/api/petitions")
async def pet_list(request):
    u = await auth(request)
    _pet_module()
    return web.json_response({"items": await petitions.listing(u), "meta": petitions.meta(),
                              "rights": {"prepare": petitions.can_prepare(u), "approve": petitions.is_approver(u)}})


@routes.post("/api/petitions")
async def pet_create(request):
    u = await auth(request)
    _pet_module()
    p = await petitions.create(u, await body(request))
    return web.json_response({"id": p["id"]}, status=201)


@routes.post("/api/petitions/{id:\\d+}")
async def pet_edit(request):
    u = await auth(request)
    p = await petitions.edit(u, int(request.match_info["id"]), await body(request))
    return web.json_response({"id": p["id"]})


@routes.post("/api/petitions/{id:\\d+}/decide")
async def pet_decide(request):
    u = await auth(request)
    b = await body(request)
    await petitions.decide(u, int(request.match_info["id"]), str(b.get("decision") or ""), str(b.get("note") or ""))
    return web.json_response({"ok": True})


@routes.post("/api/petitions/{id:\\d+}/result")
async def pet_result(request):
    u = await auth(request)
    await petitions.result(u, int(request.match_info["id"]), await body(request))
    return web.json_response({"ok": True})


@routes.post("/api/petitions/{id:\\d+}/delete")
async def pet_delete(request):
    u = await auth(request)
    await petitions.delete(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.get("/api/inbox")
async def inbox(request):
    """«Чекає мене»: документи з усіх розділів, що чекають рішення саме цієї людини."""
    u = await auth(request)
    return web.json_response(await notify.inbox(u))


@routes.get("/api/fin")
async def fin_list(request):
    u = await auth(request)
    return web.json_response({"docs": await finance.listing(u), "rights": finance.rights(u), "purposes": finance.PURPOSES})


@routes.get("/api/fin/{id}")
async def fin_one(request):
    u = await auth(request)
    if not finance.can_view(u):
        raise Fail("Немає доступу.", 403)
    return web.json_response(await finance.get(int(request.match_info["id"])))


@routes.post("/api/fin")
async def fin_save(request):
    u = await auth(request)
    return web.json_response(await finance.save(u, await body(request)))


@routes.post("/api/fin/{id}/{action}")
async def fin_act(request):
    u = await auth(request)
    return web.json_response(await finance.act(u, int(request.match_info["id"]), request.match_info["action"], await body(request)))


@routes.get("/api/protocols")
async def prot_list(request):
    u = await auth(request)
    return web.json_response({"items": await protocols.listing(u), "rights": protocols.rights(u), "people": await protocols.people(),
                              "basis": protocols.BASIS, "force": protocols.FORCE, "decision": protocols.DECISION})


def _tasks_on(u: dict):
    if not ov.module_on("tasks"):
        raise Fail("Завдання тижня вимкнено в адмін-панелі.", 403)
    if u["dept"] == "prosecutor":
        raise Fail("Завдання тижня — внутрішній розділ СБУ.", 403)


@routes.get("/api/wtasks")
async def wtasks_list(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await wtasks.listing(u, request.query.get("w")))


@routes.post("/api/wtasks")
async def wtasks_create(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await wtasks.create(u, await body(request)))


@routes.get(r"/api/wtasks/{id:\d+}")
async def wtasks_one(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await wtasks.get(int(request.match_info["id"]), u))


@routes.post(r"/api/wtasks/{id:\d+}/{action}")
async def wtasks_act(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await wtasks.act(u, int(request.match_info["id"]), request.match_info["action"], await body(request)))


@routes.get("/api/tasks")
async def tasks_list(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await tasks.listing(u, request.query.get("w")))


@routes.post("/api/tasks")
async def tasks_create(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await tasks.create(u, await body(request)))


@routes.post("/api/tasks/summary")
async def tasks_summary(request):
    u = await auth(request)
    _tasks_on(u)
    if not tasks.can_manage(u):
        raise Fail("Підсумок надсилає керівництво, яке ставить завдання.", 403)
    n = await tasks.post_summary((await body(request)).get("w"), u)
    if not n:
        raise Fail("На цей тиждень завдань немає — підсумок не надіслано.")
    return web.json_response({"ok": True, "n": n})


@routes.post("/api/tasks/carry")
async def tasks_carry(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await tasks.carry_all(u))


@routes.get("/api/tasks/{id}")
async def tasks_one(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await tasks.get(int(request.match_info["id"]), u))


@routes.post("/api/tasks/{id}/{action}")
async def tasks_act(request):
    u = await auth(request)
    _tasks_on(u)
    return web.json_response(await tasks.act(u, int(request.match_info["id"]), request.match_info["action"], await body(request)))


def _cars_on(u: dict):
    if not ov.module_on("cars"):
        raise Fail("Реєстр особистого транспорту вимкнено в адмін-панелі.", 403)
    if u["dept"] == "prosecutor":
        raise Fail("Реєстр особистого транспорту — внутрішня база СБУ.", 403)


@routes.get("/api/cars")
async def cars_list(request):
    u = await auth(request)
    _cars_on(u)
    return web.json_response({"items": await cars.listing(u), "rights": cars.rights(u),
                              "kind": cars.KIND, "category": cars.CATEGORY, "purpose": cars.PURPOSE})


@routes.post("/api/cars")
async def cars_save(request):
    u = await auth(request)
    _cars_on(u)
    return web.json_response(await cars.save(u, await body(request)))


@routes.get("/api/cars/{id}")
async def cars_one(request):
    u = await auth(request)
    _cars_on(u)
    return web.json_response(await cars.get(int(request.match_info["id"]), u))


@routes.post("/api/cars/{id}/{action}")
async def cars_act(request):
    u = await auth(request)
    _cars_on(u)
    return web.json_response(await cars.act(u, int(request.match_info["id"]), request.match_info["action"], await body(request)))


@routes.get("/api/protocols/{id}")
async def prot_one(request):
    u = await auth(request)
    return web.json_response(await protocols.get(int(request.match_info["id"]), u))


@routes.post("/api/protocols")
async def prot_save(request):
    u = await auth(request)
    return web.json_response(await protocols.save(u, await body(request)))


@routes.post("/api/protocols/{id}/{action}")
async def prot_act(request):
    u = await auth(request)
    return web.json_response(await protocols.act(u, int(request.match_info["id"]), request.match_info["action"], await body(request)))


# ---------------------------------------------------------------- тренажери «Штурм» і «Хвіст»: рейтинги (на бали підвищення й премії не впливають)
async def _game_board(game: str, since: int = 0) -> list[dict]:
    rows = await db.all("SELECT sid, SUM(best) AS score FROM (SELECT sid, level, MAX(score) AS best FROM game_scores WHERE game=? AND t>=? GROUP BY sid, level) "
                        "GROUP BY sid ORDER BY score DESC LIMIT 10", game, since)
    people = await people_map([r["sid"] for r in rows])
    return [{"sid": r["sid"], "score": r["score"], "name": (people.get(r["sid"]) or {}).get("name", f"№{r['sid']}")} for r in rows]


@routes.get("/api/game/people")
async def game_people(request):
    return web.json_response(await games.people(await auth(request)))


@routes.get("/api/game/hub")
async def game_hub(request):
    return web.json_response(await games.hub(await auth(request)))


@routes.get("/api/game/{game}")
async def game_board(request):
    return web.json_response(await games.board(await auth(request), request.match_info["game"]))


@routes.post("/api/game/score")
async def game_score(request):
    u = await auth(request)
    return web.json_response(await games.save(u, await body(request)))


@routes.get("/api/callsign")
async def callsign_home(request):
    return web.json_response(await callsigns.home(await auth(request)))


@routes.post("/api/callsign")
async def callsign_request(request):
    u = await auth(request)
    return web.json_response(await callsigns.request(u, (await body(request)).get("callsign")), status=201)


@routes.post("/api/callsign/{id}/withdraw")
async def callsign_withdraw(request):
    u = await auth(request)
    await callsigns.withdraw(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/callsign/{id}/decide")
async def callsign_decide(request):
    u = await auth(request)
    b = await body(request)
    return web.json_response(await callsigns.decide(u, int(request.match_info["id"]), b.get("decision") == "ok", str(b.get("note") or "")))


@routes.get("/api/me/verify")
async def me_verify(request):
    """Звірка службового посвідчення з Discord: свіжі ролі, звання, відділ, нікнейм (нікнейм за потреби виправляється)."""
    u = await auth(request)
    if u.get("curator") or u["dept"] == "prosecutor":
        return web.json_response({"ok": True, "items": [], "t": now_ms(), "changed": False})
    before = (u["rank"], u["dept"])
    m = await core.member_of(u["discord_id"], fresh=True) if u["discord_id"] else None
    roles = {r.id for r in m.roles} if m else set()
    core._roles_cache[str(u["discord_id"])] = (time.time(), roles if m else None)
    a = await core.apply_roles(u, roles) if m else {"ok": False}
    nick_ok = bool(m) and m.nick == nickname(u["rank"], u["name"], u["sid"], u["dept"], u.get("callsign"))
    if m and not nick_ok:
        nick_ok = await core.set_nick(u, m)
    rank_roles = [i + 1 for i, rid in enumerate(RANK_ROLES) if rid in roles]
    depts_in = [DEPTS[d]["s"] for d in OPS_DEPTS if DEPTS[d]["role"] in roles] + (["Прес-служба"] if PRESS_ROLE in roles else [])
    items = [
        {"t": "Учасник Discord-сервера СБУ", "ok": bool(m)},
        {"t": "Основна роль СБУ", "ok": SBU_ROLE in roles},
        {"t": f"Роль звання: {rank_name(max(rank_roles))}" if rank_roles else "Роль звання відсутня", "ok": bool(rank_roles) and max(rank_roles) == u["rank"]},
        {"t": f"Роль підрозділу: {', '.join(depts_in)}" if depts_in else (f"Підрозділ: {DEPTS[u['dept']]['n']} (за званням)" if u["dept"] in ("academy", "lead") else "Роль підрозділу відсутня"),
         "ok": bool(depts_in) or u["dept"] in ("academy", "lead")},
        {"t": "Службовий нікнейм" + (f": {m.nick or m.display_name}" if m else ""), "ok": nick_ok, "soft": True},
    ]
    if u["rank"] >= SENIOR_FROM:  # бот видає сам під час звірки (може з'явитися за кілька секунд)
        items.insert(4, {"t": "Роль «Старший склад»", "ok": SENIOR_ROLE in roles, "soft": True})
    return web.json_response({"ok": all(i["ok"] for i in items if not i.get("soft")), "items": items, "t": now_ms(),
                              "changed": (u["rank"], u["dept"]) != before, "why": None if a.get("ok") else a.get("why")})


# ---------------------------------------------------------------- звіти
def act_out(a: dict, people: dict) -> dict:
    return {**{k: a[k] for k in ("id", "type", "qty", "t", "subj", "evidence", "note", "status", "reviewed", "dept")}, "custom": a.get("custom"),
            "arts": json.loads(a["arts"] or "[]"), "files": json.loads(a["files"] or "[]"),
            "by": people.get(a["by_sid"]), "reviewer": people.get(a["reviewer"]), "rejNote": a.get("rej_note") if a["status"] == "rej" else None}


@routes.get("/api/acts")
async def acts_list(request):
    u = await auth(request)
    if request.query.get("scope") == "review":
        rows = [a for a in await db.all("SELECT * FROM acts WHERE status='wait' ORDER BY t") if core.can_approve_act(u, a)]
    elif request.query.get("scope") == "journal":  # журнал звітів підрозділів для керівників
        rows = [a for a in await db.all("SELECT * FROM acts WHERE status!='deleted' ORDER BY t DESC LIMIT 600") if a["by_sid"] != u["sid"] and core.can_view_act(u, a)][:200]
    else:
        rows = await db.all("SELECT * FROM acts WHERE by_sid=? AND status!='deleted' ORDER BY t DESC LIMIT 200", u["sid"])
    people = await people_map([r["by_sid"] for r in rows] + [r["reviewer"] for r in rows])
    return web.json_response([act_out(r, people) for r in rows])


@routes.get("/api/acts/{id}")
async def acts_one(request):
    u = await auth(request)
    a = await db.one("SELECT * FROM acts WHERE id=? AND status!='deleted'", int(request.match_info["id"]))
    if not a or not core.can_view_act(u, a):
        raise Fail("Звіт не знайдено або немає допуску.", 404)
    out = act_out(a, await people_map([a["by_sid"], a["reviewer"]]))
    return web.json_response({**out, "canDecide": core.can_approve_act(u, a), "mine": a["by_sid"] == u["sid"]})


@routes.post("/api/acts")
async def acts_create(request):
    u = await auth(request)
    row = await core.create_act(u, await body(request))
    return web.json_response(act_out(row, await people_map([u["sid"]])), status=201)


@routes.post("/api/acts/{id}/decision")
async def acts_decide(request):
    u = await auth(request)
    b = await body(request)
    if u.get("curator_ro"):  # Куратор підтверджує лише звіти за власними завданнями тижня, які сам і ставить
        a = await db.one("SELECT type FROM acts WHERE id=?", int(request.match_info["id"]))
        if not a or not wtasks.is_task_type(a["type"]):
            raise Fail("Куратор має наглядовий доступ: лише перегляд.", 403)
    row = await core.decide_act(u, int(request.match_info["id"]), b.get("decision"), b.get("score"), str(b.get("note") or ""))
    return web.json_response(act_out(row, await people_map([row["by_sid"], row["reviewer"]])))


# ---------------------------------------------------------------- рапорти
def rap_out(r: dict, people: dict) -> dict:
    return {**{k: r[k] for k in ("id", "type", "t", "status", "reviewed", "dept")}, "data": json.loads(r["data"] or "{}"),
            "by": people.get(r["by_sid"]), "reviewer": people.get(r["reviewer"]), "rejNote": r.get("rej_note") if r["status"] == "rej" else None}


def can_view_rap(u: dict, r: dict) -> bool:
    """Повний текст рапорту бачать: автор, той, хто розглядає, ВКПП, керівництво (rap_view_all) і начальники обох відділів."""
    return (r["by_sid"] == u["sid"] or core.can_approve_rap(u, r) or u["rank"] >= ov.P("rap_view_all") or core.has_dept_role(u, "vkpp")
            or core.lead_of(u, r["dept"]) or core.lead_of(u, json.loads(r["data"] or "{}").get("to")))


ARCHIVE_STATUSES = {"done": ("ok", "rej", "cancel"), "ok": ("ok",), "rej": ("rej",), "cancel": ("cancel",), "all": ("ok", "rej", "cancel", "wait")}


async def raps_archive(u: dict, q) -> list[dict]:
    """Архів рапортів: розглянуті (за замовчуванням) рапорти, які людина має право переглядати; найновіші рішення першими."""
    statuses = ARCHIVE_STATUSES.get(q.get("st", "done"), ARCHIVE_STATUSES["done"])
    sql, args = f"SELECT * FROM raps WHERE status IN ({','.join('?' * len(statuses))})", list(statuses)
    if q.get("type") in core.RAP_TYPES:
        sql += " AND type=?"
        args.append(q["type"])
    for key, op in (("from", ">="), ("to", "<=")):
        try:
            sql += f" AND COALESCE(reviewed, t) {op} ?"
            args.append(int(q.get(key) or (0 if op == ">=" else 1 << 62)))
        except ValueError:
            raise Fail("Неправильна дата.")
    sql += " ORDER BY COALESCE(reviewed, t) DESC LIMIT 3000"
    dept = q.get("dept") or ""
    rows = [r for r in await db.all(sql, *args)
            if can_view_rap(u, r) and (not dept or r["dept"] == dept or json.loads(r["data"] or "{}").get("to") == dept)]
    return rows[:300]


@routes.get("/api/raps")
async def raps_list(request):
    u = await auth(request)
    if request.query.get("scope") == "archive":
        rows = await raps_archive(u, request.query)
    elif request.query.get("scope") == "review":
        # на розгляд: що можу погодити зараз + переведення / розподіл мого відділу, які чекають іншу сторону (обидва начальники бачать рапорт)
        rows = []
        for r in await db.all("SELECT * FROM raps WHERE status='wait' ORDER BY t"):
            mine = r["type"] in core.STAGES and r["by_sid"] != u["sid"] and (core.lead_of(u, r["dept"]) or core.lead_of(u, json.loads(r["data"] or "{}").get("to")))
            if core.can_approve_rap(u, r) or mine:
                rows.append(r)
    else:
        rows = await db.all("SELECT * FROM raps WHERE by_sid=? AND status!='deleted' ORDER BY t DESC LIMIT 100", u["sid"])
    people = await people_map([r["by_sid"] for r in rows] + [r["reviewer"] for r in rows])
    return web.json_response([{**rap_out(r, people), "canDecide": core.can_approve_rap(u, r),
                               "stageLabel": core.transfer_label(r, json.loads(r["data"] or "{}").get("stage", "from")) if r["type"] in core.STAGES and r["status"] == "wait" else None}
                              for r in rows])


@routes.post("/api/raps")
async def raps_create(request):
    u = await auth(request)
    row = await core.create_rap(u, await body(request))
    return web.json_response(rap_out(row, await people_map([u["sid"]])), status=201)


@routes.get("/api/raps/{id}")
async def raps_get(request):
    """Повний текст рапорту для перегляду: автор, той, хто розглядає, ВКПП і керівництво."""
    u = await auth(request)
    r = await db.one("SELECT * FROM raps WHERE id=?", int(request.match_info["id"]))
    if not r or r["status"] == "deleted":
        raise Fail("Рапорт не знайдено.", 404)
    if not can_view_rap(u, r):
        raise Fail("Немає доступу до цього рапорту.", 403)
    data = json.loads(r["data"] or "{}")
    out = rap_out(r, await people_map([r["by_sid"], r["reviewer"]]))
    return web.json_response({**out, "text": core.rap_text(r, data), "canDecide": core.can_approve_rap(u, r), "mine": r["by_sid"] == u["sid"],
                              "stageLabel": core.transfer_label(r, data.get("stage", "from")) if r["type"] in core.STAGES and r["status"] == "wait" else None})


@routes.post("/api/raps/{id}/decision")
async def raps_decide(request):
    u = await auth(request)
    b = await body(request)
    row = await core.decide_rap(u, int(request.match_info["id"]), b.get("decision"), str(b.get("note") or ""))
    return web.json_response(rap_out(row, await people_map([row["by_sid"], row["reviewer"]])))


# ---------------------------------------------------------------- склад і аудит
@routes.get("/api/staff")
async def staff(request):
    u = await auth(request)
    if u["rank"] < 8:
        raise Fail("Недостатній рівень допуску.", 403)
    rows = await db.all("SELECT * FROM users WHERE status NOT IN ('dismissed','removed') AND dept!='curator' ORDER BY rank DESC, sid")
    if _structure_cache[1] is not None:  # картки звіряються з Discord у build_structure: беремо свіжі звання й лише чинний склад
        live = {x["sid"]: x for x in _structure_cache[1]}
        rows = [{**r, "rank": live[r["sid"]]["rank"], "dept": live[r["sid"]]["dept"]} for r in rows if r["sid"] in live]
    if u["dept"] != "lead" and not u.get("curator"):
        rows = [r for r in rows if r["dept"] == u["dept"]]
    pts = await core.week_points_all()
    return web.json_response([{**public_user(r), "points": pts.get(r["sid"], 0)} for r in rows])


# ---------------------------------------------------------------- кейс-файли
async def case_people(rows: list[dict]) -> dict:
    return await people_map([c["author"] for c in rows])


@routes.get("/api/cases")
async def cases_list(request):
    u = await auth(request)
    rows = await cases.visible(u)
    people = await case_people(rows)
    return web.json_response([{**cases.out(c, u), "authorUser": people.get(c["author"]), "history": c["history"][-1:]} for c in rows])


@routes.get("/api/cases/{id}")
async def cases_get(request):
    u = await auth(request)
    c = await cases.get(int(request.match_info["id"]))
    if not cases.can_view(u, c):
        raise Fail("Немає доступу до цього кейс-файлу.", 403)
    return web.json_response({**cases.out(c, u), "authorUser": (await case_people([c])).get(c["author"])})


@routes.post("/api/cases")
async def cases_create(request):
    u = await auth(request)
    c = await cases.create(u, await body(request))
    return web.json_response({**cases.out(c, u), "authorUser": public_user(u)}, status=201)


@routes.post("/api/cases/{id}")
async def cases_update(request):
    u = await auth(request)
    c = await cases.update(u, int(request.match_info["id"]), await body(request))
    return web.json_response({**cases.out(c, u), "authorUser": public_user(u)})


@routes.post("/api/cases/{id}/submit")
async def cases_submit(request):
    u = await auth(request)
    c = await cases.submit(u, int(request.match_info["id"]))
    return web.json_response(cases.out(c, u))


@routes.get("/api/cases/{id}/transfer")
async def cases_transfer_targets(request):
    u = await auth(request)
    return web.json_response(await cases.transfer_targets(u, int(request.match_info["id"])))


@routes.post("/api/cases/{id}/transfer")
async def cases_transfer(request):
    u = await auth(request)
    b = await body(request)
    c = await cases.transfer(u, int(request.match_info["id"]), int(b.get("sid") or 0), str(b.get("note") or ""))
    return web.json_response(cases.out(c, u))


@routes.post("/api/cases/{id}/done")
async def cases_done(request):
    u = await auth(request)
    b = await body(request)
    c = await cases.realize(u, int(request.match_info["id"]), str(b.get("note") or "")[:500], bool(b.get("reopen")))
    return web.json_response(cases.out(c, u))


@routes.post("/api/cases/{id}/withdraw")
async def cases_withdraw(request):
    u = await auth(request)
    return web.json_response(cases.out(await cases.withdraw(u, int(request.match_info["id"])), u))


@routes.post("/api/acts/{id}/withdraw")
async def acts_withdraw(request):
    u = await auth(request)
    row = await core.withdraw(u, "act", int(request.match_info["id"]))
    return web.json_response(act_out(row, await people_map([row["by_sid"]])))


@routes.post("/api/raps/{id}/withdraw")
async def raps_withdraw(request):
    u = await auth(request)
    row = await core.withdraw(u, "rap", int(request.match_info["id"]))
    return web.json_response(rap_out(row, await people_map([row["by_sid"]])))


# ---------------------------------------------------------------- видалення (усе, що створюється, можна видалити)
@routes.post("/api/acts/{id}/delete")
async def acts_delete(request):
    u = await auth(request)
    await core.delete_doc(u, "act", int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/raps/{id}/delete")
async def raps_delete(request):
    u = await auth(request)
    await core.delete_doc(u, "rap", int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/cases/{id}/delete")
async def cases_delete(request):
    u = await auth(request)
    await cases.delete(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/bonus/{id}/delete")
async def bonus_delete(request):
    u = await auth(request)
    await bonus.delete(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/hr/cand/{id}/delete")
async def hr_cand_delete(request):
    u = await auth(request)
    r = hr_rights(u)
    if not (r["vvb"] or r["vkpp"]):
        raise Fail("Видаляти анкети може ВВБ, ВКПП або керівництво.", 403)
    await candidates.delete(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/hr/access/{id}/delete")
async def hr_access_delete(request):
    u = await auth(request)
    if not hr_rights(u)["vkpp"]:
        raise Fail("Видаляти заявки на допуск може ВКПП або керівництво.", 403)
    await core.delete_access(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/files/{id}/delete")
async def files_delete(request):
    u = await auth(request)
    await core.delete_file(u, request.match_info["id"])
    return web.json_response({"ok": True})


@routes.post("/api/cases/{id}/decision")
async def cases_decide(request):
    u = await auth(request)
    b = await body(request)
    c = await cases.decide(u, int(request.match_info["id"]), b.get("decision"), str(b.get("note") or ""))
    return web.json_response(cases.out(c, u))


@routes.post("/api/cases/{id}/archive")
async def cases_archive(request):
    """Затверджений кейс-файл у Discord: PDF бланка (сформований сайтом) у полі pdf."""
    u = await auth(request)
    reader = await request.multipart()
    pdf = bytearray()
    while (part := await reader.next()) is not None:
        if part.name == "pdf":
            while chunk := await part.read_chunk(64 * 1024):
                pdf.extend(chunk)
                if len(pdf) > config.MAX_UPLOAD_MB * 1024 * 1024:
                    raise Fail(f"PDF більший за {config.MAX_UPLOAD_MB:g} МБ.", 413)
    c = await cases.archive(u, int(request.match_info["id"]), bytes(pdf))
    return web.json_response(cases.out(c, u))


@routes.get("/api/dept")
async def dept_overview(request):
    u = await auth(request)
    allowed = depts.control_depts(u)
    if not allowed:
        raise Fail("Статистика відділів для вашого звання закрита (адмін-панель → Доступи).", 403)
    d = request.query.get("d") or (u["dept"] if u["dept"] in allowed else allowed[0])
    out = {"allowed": allowed, **await depts.overview(u, d)}
    if request.query.get("p") == "all":
        out["all"] = await depts.alltime(u, d)
    return web.json_response(out)


@routes.post("/api/dept/report")
async def dept_report(request):
    u = await auth(request)
    return web.json_response(await depts.report_now(u, str((await body(request)).get("d") or "")))


# ---------------------------------------------------------------- премії
@routes.get("/api/bonus")
async def bonus_home(request):
    u = await auth(request)
    out = {"mine": await bonus.mine(u)}
    if bonus.can_manage(u) or u.get("curator"):
        rows = await db.all("SELECT * FROM bonuses ORDER BY week DESC LIMIT 20")
        out["list"] = [{k: s[k] for k in ("id", "week", "status", "updated")} | {"label": bonus.week_label(s["week"]),
                        "total": sum(r["amount"] for r in json.loads(s["rows"] or "[]")),
                        "count": len([r for r in json.loads(s["rows"] or "[]") if r["amount"] > 0])} for s in rows]
        out["cfg"] = await bonus.cfg()
        # підказка: хто вже набрав поріг цього тижня (рахуються лише підтверджені звіти)
        cur = await bonus.calc_rows(core.week_start(0), out["cfg"])
        out["now"] = {"active": len([r for r in cur if r["pts"] > 0]), "reached": len([r for r in cur if r["auto"] > 0]),
                      "best": max([r["pts"] for r in cur] or [0]), "total": sum(r["amount"] for r in cur),
                      "wait": (await db.one("SELECT COUNT(*) AS n FROM acts WHERE status='wait' AND t>=?", core.week_start(0)))["n"]}
    return web.json_response(out)


@routes.get("/api/bonus/{id}")
async def bonus_get(request):
    u = await auth(request)
    if not (bonus.can_manage(u) or u.get("curator")):  # куратор відкриває відомість, щоб схвалити
        raise Fail("Відомості премій доступні Голові СБУ, Заступнику та куратору.", 403)
    s = await bonus.get(int(request.match_info["id"]))
    return web.json_response({**s, "report": bonus.report_text(s)})


@routes.post("/api/bonus")
async def bonus_create(request):
    u = await auth(request)
    s = await bonus.create(u, int((await body(request)).get("offset") or 0))
    return web.json_response({**s, "report": bonus.report_text(s)}, status=201)


@routes.post("/api/bonus/cfg")
async def bonus_cfg(request):
    u = await auth(request)
    return web.json_response(await bonus.save_cfg(u, await body(request)))


@routes.post("/api/bonus/{id}")
async def bonus_update(request):
    u = await auth(request)
    s = await bonus.update(u, int(request.match_info["id"]), await body(request))
    return web.json_response({**s, "report": bonus.report_text(s)})


@routes.post("/api/bonus/{id}/recalc")
async def bonus_recalc(request):
    u = await auth(request)
    s = await bonus.recalc(u, int(request.match_info["id"]))
    return web.json_response({**s, "report": bonus.report_text(s)})


@routes.post("/api/bonus/{id}/status")
async def bonus_status(request):
    u = await auth(request)
    b = await body(request)
    s = await bonus.move(u, int(request.match_info["id"]), b.get("to"), tag=b.get("tag"))
    return web.json_response({**s, "report": bonus.report_text(s)})


# ---------------------------------------------------------------- дисципліна
async def disc_pending(u: dict) -> int:
    n = 0
    if u["rank"] >= ov.P("disc_appeal"):
        rows = await db.all("SELECT appeal FROM discipline WHERE status='active' AND appeal IS NOT NULL")
        n += len([r for r in rows if not json.loads(r["appeal"]).get("decision")])
    if discipline.can_resolve(u):
        n += (await db.one("SELECT COUNT(*) AS n FROM inspections WHERE status='sent'"))["n"]
    elif discipline.is_vvb_head(u):
        n += (await db.one("SELECT COUNT(*) AS n FROM inspections WHERE status='head' AND author!=?", u["sid"]))["n"]
    return n


@routes.get("/api/discipline")
async def disc_list(request):
    u = await auth(request)
    return web.json_response(await discipline.listing(u))


@routes.post("/api/discipline")
async def disc_issue(request):
    u = await auth(request)
    o = await discipline.issue(u, await body(request))
    return web.json_response({"id": o["id"], "rolesWarning": o.get("rolesWarning")}, status=201)


@routes.post("/api/discipline/{id}/appeal")
async def disc_appeal(request):
    u = await auth(request)
    await discipline.appeal(u, int(request.match_info["id"]), (await body(request)).get("text"))
    return web.json_response({"ok": True})


@routes.post("/api/discipline/{id}/decide")
async def disc_decide(request):
    u = await auth(request)
    b = await body(request)
    await discipline.decide(u, int(request.match_info["id"]), b.get("action"), str(b.get("note") or ""))
    return web.json_response({"ok": True})


@routes.post("/api/discipline/{id}/delete")
async def disc_delete(request):
    u = await auth(request)
    await discipline.delete(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/holds")
async def holds_create(request):
    u = await auth(request)
    h = await flags.hold(u, await body(request))
    return web.json_response({"id": h["id"]}, status=201)


@routes.post(r"/api/holds/{sid:\d+}/end")
async def holds_end(request):
    u = await auth(request)
    await flags.end(u, int(request.match_info["sid"]), str((await body(request)).get("note") or ""))
    return web.json_response({"ok": True})


@routes.post("/api/inspections")
async def insp_create(request):
    u = await auth(request)
    i = await discipline.insp_save(u, await body(request))
    return web.json_response({"id": i["id"]}, status=201)


@routes.post("/api/inspections/{id}")
async def insp_update(request):
    u = await auth(request)
    i = await discipline.insp_save(u, await body(request), int(request.match_info["id"]))
    return web.json_response({"id": i["id"]})


@routes.post("/api/inspections/{id}/move")
async def insp_move(request):
    u = await auth(request)
    b = await body(request)
    await discipline.insp_move(u, int(request.match_info["id"]), str(b.get("to") or ""), str(b.get("note") or ""))
    return web.json_response({"ok": True})


# ---------------------------------------------------------------- документи в Discord: теги й картинка аркуша А4
# хто може надіслати картинку аркуша для документа цього виду (бачить і веде такі документи)
async def _row_ok(table: str, did: int, check) -> bool:
    row = await db.one(f"SELECT * FROM {table} WHERE id=?", did)
    return bool(row) and check(row)


async def _pet_ok(u: dict, pid: int) -> bool:
    try:
        return petitions.can_view(u, await petitions._row(pid))
    except Fail:
        return False


DOC_IMAGE_RIGHTS = {
    "np": lambda u, i: orders.can_prepare(u),
    "ng": lambda u, i: orders.can_sign(u),
    "act": lambda u, i: _row_ok("acts", i, lambda r: r["by_sid"] == u["sid"] or core.can_view_act(u, r)),
    "rap": lambda u, i: _row_ok("raps", i, lambda r: r["by_sid"] == u["sid"] or u["rank"] >= ov.P("docs_view_all") or core.can_approve_rap(u, r)),
    "ns": lambda u, i: _row_ok("discipline", i, lambda r: u["sid"] in (r["issued_by"], r["sid"]) or u["rank"] >= ov.P("docs_view_all")),  # і сам покараний (скарга)
    "pz": lambda u, i: _row_ok("protocols", i, lambda r: r["author"] == u["sid"] or u["rank"] >= ov.P("docs_view_all") or core.lead_of(u, r["dept"]) or protocols.is_approver(u, r)),
    "fin": lambda u, i: finance.can_view(u),
    "pet": lambda u, i: _pet_ok(u, i),
    "bn": lambda u, i: bonus.can_manage(u) or bonus.can_finalize(u) or bool(u.get("curator")),
    "car": lambda u, i: cars.can_approve(u),  # свідоцтво ОТ-… — у канал погоджених авто
}


@routes.get("/api/doc/tags")
async def doc_tags(request):
    """Кого можна тегнути в Discord: відділи й ролі (поле «Тегнути» у формах документів)."""
    await auth(request)
    return web.json_response(docpost.tag_options())


@routes.post("/api/doc/{kind}/{id}/image")
async def doc_image(request):
    """Картинка аркуша А4, сформована сайтом після створення чи зміни документа, — у його картку в Discord."""
    u = await auth(request)
    kind, did = request.match_info["kind"], int(request.match_info["id"])
    ok = DOC_IMAGE_RIGHTS[kind](u, did) if kind in DOC_IMAGE_RIGHTS else False
    if asyncio.iscoroutine(ok):
        ok = await ok
    if not ok:
        raise Fail("Немає доступу до цього документа.", 403)
    pages, total = [], 0   # довгий документ — кілька картинок (по сторінці А4)
    try:
        reader = await request.multipart()
        while (part := await reader.next()) is not None:
            if part.name == "img":
                data = bytearray()
                while chunk := await part.read_chunk(64 * 1024):
                    data.extend(chunk)
                    total += len(chunk)
                    if total > 9 * 1024 * 1024:
                        raise Fail("Картинки документа завеликі.", 413)
                if data:
                    pages.append(bytes(data))
                if len(pages) > docpost.MAX_PAGES:
                    raise Fail(f"Картинок документа більше {docpost.MAX_PAGES}.", 413)
    except ConnectionResetError:
        # браузер закрили чи зник інтернет посеред завантаження — не помилка бота; картинку можна перемалювати кнопкою на сайті
        log.info("Картинка документа %s-%s: з'єднання обірвалося під час завантаження", kind, did)
        raise Fail("З'єднання обірвалося під час завантаження картинки.", 400)
    ok = await (cars.set_image(did, pages) if kind == "car" else docpost.set_image(kind, did, pages, f"{kind}-{did}"))
    return web.json_response({"ok": ok})


# ---------------------------------------------------------------- накази про призначення
@routes.get("/api/orders")
async def orders_list(request):
    u = await auth(request)
    if not orders.can_appoint(u):
        raise Fail("Накази доступні керівникам відділів, ВКПП та керівництву СБУ.", 403)
    return web.json_response(await orders.listing(u))


@routes.post("/api/orders")
async def orders_create(request):
    u = await auth(request)
    o = await orders.appoint(u, await body(request))
    _structure_cache[0] = 0  # схема оновиться з новим званням
    return web.json_response({"id": o["id"], "rolesWarning": o.get("rolesWarning")}, status=201)


@routes.get("/api/orders/free")
async def orders_free_list(request):
    return web.json_response(await orders.listing_free(await auth(request)))


@routes.post("/api/orders/free")
async def orders_free_create(request):
    u = await auth(request)
    o = await orders.create_free(u, await body(request))
    return web.json_response({"id": o["id"], "missed": o["missed"]}, status=201)


@routes.post("/api/orders/free/{id}/delete")
async def orders_free_delete(request):
    u = await auth(request)
    await orders.delete_free(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/orders/{id}/sign")
async def orders_sign(request):
    u = await auth(request)
    o = await orders.sign(u, int(request.match_info["id"]))
    _structure_cache[0] = 0
    return web.json_response({"ok": True, "rolesWarning": o.get("rolesWarning")})


@routes.post("/api/orders/{id}/approve")
async def orders_approve(request):
    u = await auth(request)
    await orders.approve(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/orders/{id}/resubmit")
async def orders_resubmit(request):
    u = await auth(request)
    await orders.resubmit(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/orders/{id}/reject")
async def orders_reject(request):
    u = await auth(request)
    await orders.reject(u, int(request.match_info["id"]), str((await body(request)).get("note") or ""))
    return web.json_response({"ok": True})


@routes.post("/api/orders/{id}/delete")
async def orders_delete(request):
    u = await auth(request)
    await orders.delete_draft(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/orders/{id}/cancel")
async def orders_cancel(request):
    u = await auth(request)
    r = await orders.cancel(u, int(request.match_info["id"]))
    _structure_cache[0] = 0
    return web.json_response(r)


# ---------------------------------------------------------------- база даних: законодавство, бібліотека, іспити
async def kb_auth(request) -> dict:
    u = await auth(request)
    if u["dept"] == "prosecutor":
        raise Fail("База даних доступна особовому складу СБУ.", 403)
    return u


@routes.get("/api/kb")
async def kb_index(request):
    u = await kb_auth(request)
    rows = await db.all("SELECT slug, title, section, grp, grp_title, faction, faction_abbr, sbu, short, updated, length(text) AS size FROM kb_docs ORDER BY section, grp, title")
    return web.json_response({"docs": rows, "checked": await db.get_setting("kb_checked", None), "syncing": kb._sync_lock.locked(),
                              "canSync": u["rank"] >= ov.P("kb_sync"), "ai": bool(config.AI_KEY),
                              "changes": (await db.one("SELECT COUNT(*) AS n FROM kb_changes"))["n"]})


@routes.get("/api/kb/doc/{slug}")
async def kb_doc(request):
    await kb_auth(request)
    d = await db.one("SELECT slug, title, grp_title, faction_abbr, sbu, html, toc, updated, checked FROM kb_docs WHERE slug=?", request.match_info["slug"])
    if not d:
        raise Fail("Документ не знайдено.", 404)
    d["toc"] = json.loads(d["toc"] or "[]")
    return web.json_response(d)


@routes.get("/api/kb/search")
async def kb_search(request):
    await kb_auth(request)
    return web.json_response(await kb.search(request.query.get("q", ""), request.query.get("sbu") == "1"))


@routes.get("/api/kb/changes")
async def kb_changes(request):
    await kb_auth(request)
    return web.json_response(await db.all("SELECT * FROM kb_changes ORDER BY id DESC LIMIT 100"))


@routes.post("/api/kb/sync")
async def kb_sync(request):
    u = await kb_auth(request)
    if u["rank"] < ov.P("kb_sync") or u.get("curator_ro"):  # поріг — як у кнопці на сайті (адмін-панель → Права)
        raise Fail("Недостатньо повноважень для оновлення законодавчої бази.", 403)
    if kb._sync_lock.locked():
        raise Fail("Оновлення вже триває.", 409)

    async def run():
        try:
            await db.set_setting("kb_last", await kb.sync(u))
        except Exception as e:
            await db.set_setting("kb_last", {"error": str(e)})
    asyncio.create_task(run())
    return web.json_response({"started": True})


@routes.get("/api/kb/sync")
async def kb_sync_state(request):
    await kb_auth(request)
    return web.json_response({"syncing": kb._sync_lock.locked(), "last": await db.get_setting("kb_last", None)})


# ---------------------------------------------------------------- пам'ятка статей і порядок затримання (База даних)
@routes.get("/api/memo")
async def memo_get(request):
    u = await kb_auth(request)
    return web.json_response(await memo.memo(request.query.get("code", "criminal-code"), u))


@routes.post("/api/memo/row")
async def memo_row(request):
    u = await kb_auth(request)
    return web.json_response(await memo.save_row(u, await request.json()))


@routes.get("/api/memo/quick")
async def memo_quick(request):
    u = await kb_auth(request)
    return web.json_response(await memo.quick(u))


@routes.post("/api/memo/quick")
async def memo_quick_save(request):
    u = await kb_auth(request)
    return web.json_response(await memo.save_quick(u, await request.json()))


@routes.get("/api/detain")
async def detain_get(request):
    u = await kb_auth(request)
    return web.json_response(await memo.guide(u))


@routes.post("/api/detain")
async def detain_save(request):
    u = await kb_auth(request)
    return web.json_response(await memo.save_guide(u, await request.json()))


@routes.get("/api/lib")
async def lib_list(request):
    await kb_auth(request)
    return web.json_response({"items": await library.lib_list(), "cats": library.CATS})


@routes.get("/api/lib/{id}")
async def lib_get(request):
    await kb_auth(request)
    return web.json_response(await library.lib_get(int(request.match_info["id"])))


@routes.post("/api/lib")
async def lib_create(request):
    u = await kb_auth(request)
    return web.json_response(await library.lib_save(u, await body(request)), status=201)


@routes.post("/api/lib/{id}")
async def lib_update(request):
    u = await kb_auth(request)
    return web.json_response(await library.lib_save(u, await body(request), int(request.match_info["id"])))


@routes.post("/api/lib/{id}/delete")
async def lib_delete(request):
    u = await kb_auth(request)
    await library.lib_delete(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.get("/api/exams")
async def exams_home(request):
    u = await kb_auth(request)
    return web.json_response(await library.overview(u))


@routes.get("/api/exams/{id}")
async def exams_get(request):
    u = await kb_auth(request)
    if not library.is_examiner(u):
        raise Fail("Повний іспит із відповідями доступний ВКПП.", 403)
    return web.json_response(await library.exam_get(int(request.match_info["id"])))


@routes.post("/api/exams")
async def exams_create(request):
    u = await kb_auth(request)
    return web.json_response(await library.exam_save(u, await body(request)), status=201)


@routes.post("/api/exams/{id}")
async def exams_update(request):
    u = await kb_auth(request)
    return web.json_response(await library.exam_save(u, await body(request), int(request.match_info["id"])))


@routes.post("/api/exams/{id}/delete")
async def exams_delete(request):
    u = await kb_auth(request)
    await library.exam_delete(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/exams/{id}/start")
async def exams_start(request):
    u = await kb_auth(request)
    return web.json_response(await library.start(u, int(request.match_info["id"])))


@routes.post("/api/exams/{id}/submit")
async def exams_submit(request):
    u = await kb_auth(request)
    return web.json_response(await library.submit(u, int(request.match_info["id"]), (await body(request)).get("answers") or {}))


@routes.post("/api/attempts/{id}/grade")
async def attempts_grade(request):
    u = await kb_auth(request)
    b = await body(request)
    return web.json_response(await library.grade(u, int(request.match_info["id"]), b.get("points") or {}, str(b.get("note") or "")))


@routes.post("/api/attempts/{id}/reset-cd")
async def attempts_reset_cd(request):
    u = await kb_auth(request)
    return web.json_response(await library.reset_cd(u, int(request.match_info["id"])))


@routes.post("/api/attempts/{id}/delete")
async def attempts_delete(request):
    u = await kb_auth(request)
    await library.attempt_delete(u, int(request.match_info["id"]))
    return web.json_response({"ok": True})


_structure_cache: list = [0.0, None]
_structure_lock = asyncio.Lock()
_gone: dict[int, float] = {}  # Static ID → коли вперше не знайдено на сервері


async def build_structure() -> list:
    """Увесь чинний склад з ролями прес-служби й відділів (ролі тягнемо з Discord, тому результат кешується)."""
    async with _structure_lock:  # одночасні побудови дублювали б записи синхронізації в аудиті
        return await _build_structure()


async def _build_structure() -> list:
    if not core.guild():
        raise Fail("Бот ще не підключився до Discord. Спробуйте за хвилину.", 503)
    rows = await db.all("SELECT * FROM users WHERE status NOT IN ('dismissed','removed') AND dept!='curator' ORDER BY rank DESC, sid")

    gate = asyncio.Semaphore(2)  # не більше 2 запитів до Discord одночасно — інакше ліміти (429) гальмують увесь сайт

    async def roles(r):
        try:
            if not r["discord_id"]:
                return False
            async with gate:
                fresh = core._roles_cache.get(str(r["discord_id"]))
                roles = await core.member_roles(r["discord_id"])  # кеш 60 с, інакше — свіжі ролі з Discord
                if not fresh or time.time() - fresh[0] >= 60:
                    await asyncio.sleep(0.35)  # рівномірно, щоб не впертися в ліміт Discord (429)
                return roles
        except Exception:
            return False  # Discord не відповів — лишаємо дані картки як є
    all_roles = await asyncio.gather(*(roles(r) for r in rows))
    out = []
    now = time.time()
    for r, rs in zip(rows, all_roles):
        if rs is None and r["discord_id"]:
            # немає на сервері: видаляємо, якщо це підтвердилось двічі з інтервалом ≥ 10 хв (захист від збою Discord)
            first = _gone.setdefault(r["sid"], now)
            if now - first >= 600:
                await core.remove_account(r)
                _gone.pop(r["sid"], None)
            continue
        _gone.pop(r["sid"], None)
        if rs is None or (rs is not False and not core.resolve(rs)["ok"]):
            continue  # вийшов із сервера або зняли ролі СБУ — у структурі не показуємо
        rs = rs or set()
        if rs and core.card_fresh(r["sid"]):
            # Сова щойно сама змінила картку (наказ, рапорт) — правда в картці; якщо Discord ще не такий, доводимо ролі, а не навпаки
            cur = await core.user(r["sid"])
            a = core.resolve(rs)
            if cur and a["ok"] and (a["rank"], a["dept"]) != (cur["rank"], cur["dept"]):
                await core.sync_roles(cur, "Сова: повторна звірка ролей з карткою", notify=False)
            r = cur or r
        elif rs:
            await core.apply_roles(r, rs)  # звання й відділ — як у Discord, навіть якщо людина не заходила на сайт
        out.append({**public_user(r), "press": PRESS_ROLE in rs, "depts": [d for d in OPS_DEPTS if DEPTS[d]["role"] in rs]})
    out.sort(key=lambda x: (-x["rank"], x["sid"]))
    _structure_cache[:] = [time.time(), out]
    return out


async def structure_loop():
    """Фонове оновлення штатної структури кожні 10 хв (без Server Members Intent — по запиту до Discord на кожного, тож не частіше) (і одразу після змін ролей ботом) — сторінка відкривається миттєво."""
    await asyncio.sleep(20)
    while True:
        try:
            await build_structure()
        except Fail:
            pass  # бот ще не на зв'язку з Discord
        except Exception:
            log.exception("Оновлення штатної структури")
        await asyncio.sleep(600)


@routes.get("/api/structure")
async def structure(request):
    """Штатна структура для схеми ієрархії відділів."""
    await auth(request)
    if _structure_cache[1] is None:
        await build_structure()
    elif time.time() - _structure_cache[0] > 660:
        asyncio.create_task(build_structure())  # віддаємо збережене, оновлюємо у фоні
    return web.json_response(_structure_cache[1])


@routes.get("/api/audit")
async def audit(request):
    u = await auth(request)
    if u["rank"] < ov.P("audit_view") and not hr_rights(u)["vkpp"]:
        raise Fail("Недостатній рівень допуску.", 403)
    rows = await db.all("SELECT * FROM audit WHERE action NOT LIKE '⚙%' ORDER BY id DESC LIMIT 200")  # дії адмін-панелі — окремий журнал
    people = await people_map([r["actor"] for r in rows] + [r["target"] for r in rows])
    return web.json_response([{**r, "actorUser": people.get(r["actor"]), "targetUser": people.get(r["target"])} for r in rows])


# ---------------------------------------------------------------- публічна анкета кандидата (без входу)
_cand_hits: dict[str, list[float]] = {}


@routes.post("/api/public/candidate")
async def public_candidate(request):
    # Запити йдуть через ретранслятор Cloudflare: без X-Sova-Client-IP (передає relay/worker.js) у CF-Connecting-IP — адреса
    # самого ретранслятора, однакова для всіх. Тому основне обмеження — за Discord кандидата, а за адресою — лише якщо вона справжня.
    real_ip = client_ip(request)
    now = time.time()
    limits = [("*", 60, "Забагато анкет за останню годину. Спробуйте пізніше.")]
    if real_ip:
        limits.append(("ip:" + real_ip, 5, "З вашої адреси вже подано кілька анкет. Спробуйте пізніше."))
    for key, cap, msg in limits:
        hits = [t for t in _cand_hits.get(key, []) if now - t < 3600]
        if len(hits) >= cap:
            raise Fail(msg, 429)
        _cand_hits[key] = hits
    # multipart: поле data (JSON анкети) і photo (фото персонажа, до 5 МБ)
    # і work (скриншот трудової книжки з гри, до 5 МБ)
    b, imgs = {}, {}
    reader = await request.multipart()
    while (part := await reader.next()) is not None:
        if part.name == "data":
            try:
                b = json.loads(await part.text())
            except ValueError:
                raise Fail("Пошкоджені дані анкети.")
        elif part.name in ("photo", "work"):
            data = bytearray()
            while chunk := await part.read_chunk(64 * 1024):
                data.extend(chunk)
                if len(data) > 5 * 1024 * 1024:
                    raise Fail("Фото більше за 5 МБ." if part.name == "photo" else "Скриншот трудової книжки більший за 5 МБ.", 413)
            imgs[part.name] = (bytes(data), part.filename or part.name)
    dkey = "d:" + " ".join(str(b.get("discord") or "").lower().split())
    if dkey != "d:":
        hits = [t for t in _cand_hits.get(dkey, []) if now - t < 3600]
        if len(hits) >= 3:
            raise Fail("Від цього Discord уже подано кілька анкет за годину. Зачекайте рішення або спробуйте пізніше.", 429)
        _cand_hits[dkey] = hits
    cid = await candidates.submit_form(str(b.get("discord") or ""), b, imgs.get("photo"), imgs.get("work"))
    for key in ("*", dkey, *(["ip:" + real_ip] if real_ip else [])):
        _cand_hits.setdefault(key, []).append(now)
    c = await db.one("SELECT discord_id FROM candidates WHERE id=?", cid)
    return web.json_response({"no": f"АНК-{cid:04d}", "found": bool(c["discord_id"])}, status=201)


# ---------------------------------------------------------------- кадри: анкети кандидатів і заявки на допуск
def hr_rights(u: dict) -> dict:
    return {"vvb": u["rank"] >= ov.P("cand_vvb") or core.has_dept_role(u, "vvb"), "vkpp": u["rank"] >= ov.P("cand_vkpp") or core.has_dept_role(u, "vkpp"),
            "lead": u["rank"] >= ov.P("cand_vkpp")}


async def hr_pending(u: dict) -> int:
    r = hr_rights(u)
    n = 0
    if r["vvb"]:
        n += (await db.one("SELECT COUNT(*) AS n FROM candidates WHERE status='vvb'"))["n"]
    if r["vkpp"]:
        n += (await db.one("SELECT COUNT(*) AS n FROM candidates WHERE status='vkpp'"))["n"]
        n += (await db.one("SELECT COUNT(*) AS n FROM access_requests WHERE status='wait'"))["n"]
    return n


async def reviewer_member(u: dict):
    m = await core.member_of(u["discord_id"], fresh=True) if u["discord_id"] else None
    if not m:
        raise Fail("Вас немає на Discord-сервері СБУ.", 403)
    return m


async def names(ids) -> dict:
    out = {}
    for i in {i for i in ids if i}:
        u = await db.one("SELECT name FROM users WHERE discord_id=?", i)
        out[i] = u["name"] if u else None
    return out


@routes.get("/api/hr")
async def hr_list(request):
    u = await auth(request)
    r = hr_rights(u)
    if not (r["vvb"] or r["vkpp"]):
        raise Fail("Розділ «Кадри» доступний ВВБ, ВКПП і керівництву.", 403)
    stages = [s for s, ok in (("vvb", r["vvb"]), ("vkpp", r["vkpp"])) if ok]
    cand = await db.all(f"SELECT * FROM candidates WHERE status IN ({','.join('?' * len(stages))}) ORDER BY t", *stages)
    done = await db.all("SELECT * FROM candidates WHERE status IN ('ok','rej') ORDER BY COALESCE(vkpp_t, vvb_t) DESC LIMIT 30")
    acc = await db.all("SELECT * FROM access_requests WHERE status='wait' ORDER BY t") if r["vkpp"] else []
    acc_done = await db.all("SELECT * FROM access_requests WHERE status NOT IN ('wait','deleted') ORDER BY reviewed DESC LIMIT 30") if r["vkpp"] else []
    nm = await names([c["vvb_by"] for c in cand + done] + [c["vkpp_by"] for c in cand + done] + [a["reviewer"] for a in acc_done])
    for c in cand:
        act = candidates.claim_active(c)
        c["claim"] = {"name": c["claim_name"], "until": c["claim_until"], "mine": c["claim_by"] == str(u.get("discord_id"))} if act else None
    for c in cand + done:
        c["vvbName"], c["vkppName"] = nm.get(c["vvb_by"]), nm.get(c["vkpp_by"])
        c["extra"] = json.loads(c.get("extra") or "null")
        try:
            c["photoUrl"] = await core.file_url(c["photo"]) if c.get("photo") else None
        except Exception:  # фото видалено в Discord чи Discord не відповідає — анкета все одно показується
            c["photoUrl"] = None
        try:
            c["workUrl"] = await core.file_url(c["extra"]["work"]) if c["extra"] and c["extra"].get("work") else None
        except Exception:
            c["workUrl"] = None
    for a in acc_done:
        a["reviewerName"] = nm.get(a["reviewer"])
    return web.json_response({"rights": r, "cand": cand, "candDone": done, "access": acc, "accessDone": acc_done})


@routes.post("/api/hr/cand/{id}")
async def hr_cand(request):
    u = await auth(request)
    b = await body(request)
    if b.get("decision") not in ("ok", "rej"):
        raise Fail("Невідоме рішення.")
    text = await candidates.decide(int(request.match_info["id"]), await reviewer_member(u), b.get("decision"), (b.get("note") or "").strip())
    return web.json_response({"text": text})


@routes.post("/api/hr/cand/{id}/claim")
async def hr_cand_claim(request):
    u = await auth(request)
    b = await body(request)
    c = await candidates.claim(int(request.match_info["id"]), await reviewer_member(u), release=bool(b.get("release")),
                               force=u["rank"] >= ov.P("cand_vkpp"))
    return web.json_response({"ok": True, "until": c.get("claim_until")})


@routes.post("/api/hr/access/{id}")
async def hr_access(request):
    u = await auth(request)
    text = await core.decide_access(int(request.match_info["id"]), await reviewer_member(u), (await body(request)).get("decision"))
    return web.json_response({"text": text})


# ---------------------------------------------------------------- новини (головна сторінка)
@routes.get("/api/news")
async def news_list(request):
    u = await auth(request)
    return web.json_response(await news.listing(u))


@routes.post("/api/news")
async def news_create(request):
    u = await auth(request)
    return web.json_response(await news.create(u, await body(request)), status=201)


@routes.post("/api/news/{id}/delete")
async def news_delete(request):
    u = await auth(request)
    return web.json_response(await news.delete(u, int(request.match_info["id"])))


# ---------------------------------------------------------------- файли
SHORTCUTS = (".url", ".lnk", ".webloc", ".desktop")  # ярлики замість самого файлу (так буває, коли перетягують посилання з браузера)
_link_cache: dict[str, str | None] = {}


def shortcut_target(data: bytes) -> str | None:
    """Адреса з ярлика Windows (.url: рядок URL=...) або macOS (.webloc) — лише http(s)."""
    text = data[:20000].decode("utf-8", "ignore")
    m = re.search(r"^\s*URL\s*=\s*(\S+)", text, re.M | re.I) or re.search(r"<string>\s*(https?://[^<\s]+)\s*</string>", text)
    link = m.group(1).strip() if m else ""
    return link if re.match(r"^https?://", link, re.I) else None


async def file_link(fid: str) -> str | None:
    """Для вже прикріплених ярликів .url — адреса, на яку вони ведуть (читаємо файл зі сховища один раз)."""
    if fid in _link_cache:
        return _link_cache[fid]
    row = await db.one("SELECT * FROM files WHERE id=?", fid)
    link = None
    if row and str(row["filename"] or "").lower().endswith((".url", ".webloc")):
        try:
            ch = core.bot.get_channel(int(row["ch_id"])) or await core.bot.fetch_channel(int(row["ch_id"]))
            msg = await ch.fetch_message(int(row["msg_id"]))
            if msg.attachments:
                link = shortcut_target(await msg.attachments[0].read())
        except Exception as ex:  # файл недоступний — переглядач просто запропонує завантажити
            log.warning("Ярлик %s не прочитано: %r", fid, ex)
    _link_cache[fid] = link
    return link


@routes.post("/api/files")
async def files_upload(request):
    u = await auth(request)
    reader = await request.multipart()
    part = await reader.next()
    if part is None or part.name != "file":
        raise Fail("Додайте файл у поле «file».")
    data = bytearray()
    max_mb = ov.upload_limit_mb(config.MAX_UPLOAD_MB)  # ліміт з адмін-панелі, не більше за серверний
    limit = int(max_mb * 1024 * 1024)
    while chunk := await part.read_chunk(64 * 1024):
        data.extend(chunk)
        if len(data) > limit:
            raise Fail(f"Файл більший за {max_mb:g} МБ.", 413)
    name = part.filename or "file"
    if name.lower().endswith(SHORTCUTS):
        link = shortcut_target(bytes(data))
        raise Fail("Це ярлик посилання, а не сам файл. Прикріпіть скрін або відео"
                   + (f", а посилання вставте в поле для посилання: {link}" if link else " (збережіть файл на комп'ютер і прикріпіть його)."))
    fid = await core.store_file(bytes(data), name, part.headers.get("Content-Type", ""), u["sid"])
    return web.json_response({"id": fid, "url": f"/api/files/{fid}"}, status=201)


# Де може бути прикріплений файл і хто бачить такий документ. {таблиця: (колонки, перевірка)}
FILE_DOCS = {
    # звіт видно і в завданнях тижня: нові — усій СБУ, архівні — своєму відділу
    "acts": (("files",), lambda u, r: core.can_view_act(u, r) or u["dept"] != "prosecutor"
             and (wtasks.counts_in_task(r["type"], r["t"]) or r["dept"] in tasks.visible_depts(u))),
    "raps": (("data",), can_view_rap),
    "cases": (("data",), cases.can_view),
    "protocols": (("data",), lambda u, r: protocols.can_view(u, {**r, "data": json.loads(r["data"] or "{}")})),
    "discipline": (("files",), lambda u, r: r["sid"] == u["sid"] or discipline.in_journal(u, r)),
    "inspections": (("files", "data"), discipline.insp_can_view),
    "fin_docs": (("data",), lambda u, r: finance.can_view(u)),
    "tasks": (("proof",), lambda u, r: r["dept"] in tasks.visible_depts(u)),
    "candidates": (("photo", "extra"), lambda u, r: any(hr_rights(u).values())),
    "cars": (("data",), cars.can_view),
    "news": (("img",), lambda u, r: True),
    "kb_items": (("files",), lambda u, r: True),
}


async def check_file(u: dict, fid: str):
    """Файл відкриває той, хто його завантажив або бачить хоч один документ, до якого його прикріплено.
    shortcut: перегляд таблиць без індексу й файл без документа відкритий усім; окрема таблиця «файл → документ», якщо база виросте."""
    f = await db.one("SELECT uploader FROM files WHERE id=?", fid)
    if not f:
        raise Fail("Файл не знайдено.", 404)
    if f["uploader"] == u["sid"]:
        return
    attached = False
    for table, (cols, can_view) in FILE_DOCS.items():
        for r in await db.all(f"SELECT * FROM {table} WHERE {' OR '.join(f'instr({c}, ?)' for c in cols)}", *[fid] * len(cols)):
            if can_view(u, r):
                return
            attached = True
    if attached:
        raise Fail("Немає доступу до документа, якому належить цей файл.", 403)


@routes.get("/api/files/{id}/url")
async def files_url(request):
    """Свіже посилання Discord на файл (сайт відкриває його без передачі токена в адресі)."""
    fid = request.match_info["id"]
    await check_file(await auth(request), fid)
    out = {"url": await core.file_url(fid)}
    link = await file_link(fid)
    if link:
        out["link"] = link
    return web.json_response(out)


@routes.get("/api/files/{id}")
async def files_get(request):
    await check_file(await auth(request), request.match_info["id"])
    raise web.HTTPFound(await core.file_url(request.match_info["id"]))


@routes.get("/f/{id}/{sig}")
async def files_public(request):
    """Публічне посилання на доказ (з тижневого Excel): без входу, але лише з підписом, який видав бот, і обмежений час."""
    import weekly_xlsx
    fid = request.match_info["id"]
    page = lambda msg, st: web.Response(text=f"<!doctype html><meta charset=utf-8><title>ЄІС «Сова»</title>"
                                              f"<body style='font:16px sans-serif;background:#0a0d13;color:#e7e2d7;padding:40px'>"
                                              f"<h2 style='color:#e2c07f'>🦉 ЄІС «Сова»</h2><p>{msg}</p>", content_type="text/html", status=st)
    f = await db.one("SELECT t FROM files WHERE id=?", fid)
    if not await weekly_xlsx.check(fid, request.match_info["sig"]) or not f:
        return page("Файл не знайдено або посилання пошкоджене.", 404)
    if (f["t"] or 0) < now_ms() - weekly_xlsx.PUBLIC_DAYS * core.DAY:
        return page(f"Термін дії посилання минув: докази відкриті {weekly_xlsx.PUBLIC_DAYS} днів після завантаження.", 410)
    try:
        url = await core.file_url(fid)
    except Exception as ex:
        log.warning("Публічний файл %s недоступний: %s", fid, ex)
        return page("Цей доказ більше недоступний: файл видалено з Discord або Discord тимчасово не відповідає. Спробуйте пізніше.", 410)
    raise web.HTTPFound(url)


@routes.get("/api/reports/weekly.xlsx")
async def weekly_excel(request):
    """Тижневий звіт СБУ в Excel (зведена фракції + аркуші відділів + докази) — Голова й Заступники."""
    import weekly_xlsx
    u = await auth(request)
    if not weekly_xlsx.can_export(u):
        raise Fail("Тижневий Excel формують Голова СБУ та Заступники.", 403)
    try:
        offset = int(request.query.get("offset", "1"))
    except ValueError:
        offset = 1
    week = None
    if request.query.get("bonus"):  # Excel за тиждень конкретної відомості премій (ВП-…)
        try:
            row = await db.one("SELECT week FROM bonuses WHERE id=?", int(request.query["bonus"]))
        except ValueError:
            row = None
        if not row:
            raise Fail("Відомість не знайдено.", 404)
        week = row["week"]
    data, name = await weekly_xlsx.build(offset, week)
    await db.audit(u["sid"], "Вивантажено тижневий звіт Excel", None, name)
    return web.Response(body=data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})


# ---------------------------------------------------------------- запуск
async def start() -> web.AppRunner:
    app = web.Application(middlewares=[cors_and_errors], client_max_size=int(config.MAX_UPLOAD_MB * 1024 * 1024) + 65536)
    app.add_routes(routes)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, config.API_HOST, config.API_PORT).start()
    log.info("API слухає %s:%s", config.API_HOST, config.API_PORT)
    await ov.load(db)
    await core.load_custom_acts()
    await review.since()  # момент запуску балів за перевірку (ставиться один раз)
    await review.since_all()
    core.ROLES_CHANGED.append(build_structure)
    asyncio.create_task(finance.reminder_loop())
    asyncio.create_task(docpost.reminder_loop())  # нагадування про документи, що чекають рішення понад добу
    asyncio.create_task(core.vacation_loop())     # повернення з відпусток
    asyncio.create_task(games.weekly_loop())
    asyncio.create_task(depts.weekly_loop())      # щонеділі — тижневі звіти відділів у Discord
    asyncio.create_task(flags.loop())             # ролі «Догана» / «Під службовим розслідуванням» за даними «Сови» (і зняття за строком)
    asyncio.create_task(wtasks.loop())            # завдання тижня для всієї СБУ: жива дошка в Discord, новий тиждень (старі по відділах — лише архів)
    asyncio.create_task(structure_loop())
    asyncio.create_task(notify.remind_loop())     # особисті нагадування: документ чекає понад 24 / 48 год
    asyncio.create_task(kb.ensure_seeded())
    asyncio.create_task(cars.publish_missing())   # погоджені авто без картки в каналі погоджених
    asyncio.create_task(cars.purge_gone())        # разово: авто тих, кого звільнили до автоочищення
    return runner


# ---------------------------------------------------------------- адмін-панель (Голова СБУ та Куратор)
async def admin_auth(request) -> dict:
    u = await auth(request)
    admin.need(u)
    return u


@routes.get("/api/admin")
async def admin_home(request):
    await admin_auth(request)
    log_rows = await admin.admin_log()
    people = await people_map([r["actor"] for r in log_rows] + [r["target"] for r in log_rows])
    return web.json_response({
        "users": await admin.users(), "roles": admin.roles_report(), "channels": await admin.channels_view(),
        "mentions": admin.mentions_view(), "perms": ov.perms_view(), "system": await admin.system(), "nick": await admin.nick_view(),
        "log": [{**r, "actorUser": people.get(r["actor"]), "targetUser": people.get(r["target"])} for r in log_rows],
        "ranks": [n for n, _, _ in RANKS],
    })


@routes.post("/api/admin/user/{sid}/{act}")
async def admin_user(request):
    u = await admin_auth(request)
    out = await admin.user_action(u, int(request.match_info["sid"]), request.match_info["act"], await body(request))
    asyncio.create_task(build_structure())
    return web.json_response(out)


@routes.post("/api/admin/channels")
async def admin_channels(request):
    u = await admin_auth(request)
    await admin.save_channels(u, await body(request))
    return web.json_response(await admin.channels_view())


@routes.post("/api/admin/mentions")
async def admin_mentions(request):
    u = await admin_auth(request)
    await admin.save_mentions(u, await body(request))
    return web.json_response(admin.mentions_view())


@routes.get("/api/admin/mgmt")
async def admin_mgmt(request):
    await admin_auth(request)
    return web.json_response(await admin.mgmt_view())


@routes.post("/api/admin/mgmt")
async def admin_mgmt_save(request):
    u = await admin_auth(request)
    return web.json_response(await admin.save_mgmt(u, (await body(request)).get("heads") or {}))


@routes.get("/api/admin/cfg")
async def admin_cfg(request):
    await admin_auth(request)
    return web.json_response(ov.cfg_view())


@routes.post("/api/admin/cfg")
async def admin_cfg_save(request):
    u = await admin_auth(request)
    v = await ov.save_cfg(db, await body(request))
    off = [ov.MODULES[k] for k, on in v["modules"].items() if not on]
    await admin.note(u, "⚙ Змінено налаштування сайту", 0, ", ".join(f"{f['label']}: {v['values'][f['key']]}" for f in v["fields"])
                     + (f"; вимкнено: {', '.join(off)}" if off else "") + ("; оголошення: " + v["banner"]["text"][:60] if v["banner"]["text"] else ""))
    return web.json_response(v)


@routes.post("/api/admin/dept-reports")
async def admin_dept_reports(request):
    u = await admin_auth(request)
    sent = await depts.post_all(u)
    await admin.note(u, "⚙ Тижневі звіти всіх відділів надіслано вручну", 0, f"повідомлень: {sent}")
    return web.json_response({"sent": sent})


@routes.post("/api/admin/perms")
async def admin_perms(request):
    u = await admin_auth(request)
    await admin.save_perms(u, await body(request))
    return web.json_response(ov.perms_view())


@routes.post("/api/admin/sync")
async def admin_sync(request):
    u = await admin_auth(request)
    s = await build_structure()
    await admin.note(u, "Синхронізація ролей усіх", 0, f"{len(s)} співробітників у штаті")
    return web.json_response({"count": len(s)})


@routes.post("/api/admin/nick")
async def admin_nick(request):
    u = await admin_auth(request)
    await admin.save_nick(u, await body(request))
    return web.json_response(await admin.nick_view())


@routes.post("/api/admin/nick/apply")
async def admin_nick_apply(request):
    u = await admin_auth(request)
    return web.json_response(await admin.apply_all(u))


@routes.post("/api/admin/nick/apply/{sid}")
async def admin_nick_apply_one(request):
    u = await admin_auth(request)
    return web.json_response(await admin.apply_one(u, int(request.match_info["sid"])))


@routes.post("/api/admin/callsign/{sid}")
async def admin_callsign(request):
    u = await admin_auth(request)
    return web.json_response(await callsigns.set_direct(u, int(request.match_info["sid"]), (await body(request)).get("callsign")))


@routes.get("/api/admin/promo")
async def admin_promo(request):
    await admin_auth(request)
    c = await core.coef()
    return web.json_response({"cfg": await promo.cfg(), "ranks": [n for n, _, _ in RANKS],
                              "exams": await db.all("SELECT id, title, status FROM exams WHERE status!='deleted' ORDER BY id"),
                              "acts": [{"key": k, "name": v[0], "default": core.BUILTIN_ACTS[k][1] if k in core.BUILTIN_ACTS else v[1], "value": c[k],
                                        "custom": k not in core.BUILTIN_ACTS, "d": v[2], "art": v[3]}
                                       for k, v in ACTS.items() if k not in core.ACTS_OFF and k != core.OTHER],
                              "actDepts": [{"key": k, "s": DEPTS[k]["s"]} for k in core.ACT_DEPTS]})


@routes.post("/api/admin/acts")
async def admin_acts_save(request):
    """Новий пункт звітів або зміна доданого в панелі: назва, бали, хто подає, чи потрібні статті КК."""
    u = await admin_auth(request)
    b = await body(request)
    name = str(b.get("name") or "").strip()[:60]
    if len(name) < 3:
        raise Fail("Вкажіть назву пункту (від 3 символів).")
    try:
        pts = max(0, min(100, int(float(b.get("points")))))
    except (TypeError, ValueError):
        raise Fail("Вкажіть кількість балів.")
    d = b.get("depts")
    depts = d if d in ("all", "instr") else [x for x in (d or []) if x in core.ACT_DEPTS]
    if not depts:
        raise Fail("Оберіть, хто може подавати такий звіт.")
    custom = await db.get_setting("acts_custom", {})
    key = str(b.get("key") or "")
    if key:
        if key not in custom or custom[key].get("off"):
            raise Fail("Змінювати тут можна лише пункти, додані в панелі.", 404)
    else:
        key = "c" + secrets.token_hex(3)
        if any(v[0].lower() == name.lower() for k, v in ACTS.items() if k not in core.ACTS_OFF):
            raise Fail("Пункт з такою назвою вже є.")
    custom[key] = {"n": name, "p": pts, "d": depts, "art": bool(b.get("art"))}
    await db.set_setting("acts_custom", custom)
    await core.load_custom_acts()
    await db.audit(u["sid"], "⚙ " + ("Змінено пункт звітів" if b.get("key") else "Додано пункт звітів"), 0, f"{name} · {pts} б.")
    return web.json_response({"ok": True, "key": key})


@routes.post("/api/admin/acts/{key}/delete")
async def admin_acts_delete(request):
    """Видалення пункту, доданого в панелі. Якщо за ним уже є звіти — пункт ховається (назва в старих звітах лишається)."""
    u = await admin_auth(request)
    key = request.match_info["key"]
    custom = await db.get_setting("acts_custom", {})
    if key not in custom or custom[key].get("off"):
        raise Fail("Видаляти можна лише пункти, додані в панелі.", 404)
    name = custom[key]["n"]
    used = await db.one("SELECT COUNT(*) AS n FROM acts WHERE type=?", key)
    if used and used["n"]:
        custom[key]["off"] = True
    else:
        del custom[key]
    await db.set_setting("acts_custom", custom)
    await core.load_custom_acts()
    await db.audit(u["sid"], "⚙ Видалено пункт звітів", 0, name)
    return web.json_response({"ok": True})


@routes.post("/api/admin/promo")
async def admin_promo_save(request):
    u = await admin_auth(request)
    b = await body(request)
    await promo.save(u, b.get("cfg") or {})
    if isinstance(b.get("acts"), dict):  # вартість звітів у балах
        clean = {k: max(0, min(100, int(float(v)))) for k, v in b["acts"].items()
                 if k in core.BUILTIN_ACTS and k != core.OTHER and str(v).strip() != ""}
        await db.set_setting("coef", {k: v for k, v in clean.items() if v != ACTS[k][1]})
    return web.json_response({"ok": True})


@routes.get("/api/admin/docimages")
async def admin_docimages(request):
    """Усі документи, що мають картку в Discord, — щоб перемалювати їхні картинки А4 (адмін-панель → Система)."""
    await admin_auth(request)
    return web.json_response(await db.all("SELECT kind, id, img FROM doc_msgs ORDER BY kind, id"))


@routes.post("/api/admin/doccards")
async def admin_doccards(request):
    """Перебудувати всі картки документів у Discord у єдиний зразок (у фоні; результат — у журналі адмін-панелі)."""
    u = await admin_auth(request)
    if admin.REBUILD["running"]:
        raise Fail(f"Перебудова вже триває: {admin.REBUILD['done']} з {admin.REBUILD['total']}.", 409)
    n = (await db.one("SELECT COUNT(*) AS n FROM doc_msgs"))["n"]
    asyncio.create_task(admin.rebuild_cards(u))
    return web.json_response({"total": n})


@routes.post("/api/admin/backup")
async def admin_backup(request):
    u = await admin_auth(request)
    return web.json_response(await admin.make_backup(u))
