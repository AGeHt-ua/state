"""Бали за перевірку документів — кожному, хто ухвалив рішення.

За кожне своє рішення (погодив, відхилив, повернув) керівник отримує бали:
  • звіт, протокол затримання, рапорт (кожна віза рапорту на переведення / розподіл), анкета кандидата (ВВБ і ВКПП), запит на допуск — 1 бал;
  • рішення по кейс-файлу — 2 бали;
  • решта документів — за PTS (журнал review_log, запис робиться в момент рішення; за власний документ балів немає).
Рахуються лише рішення після запуску системи (налаштування «review_pts_since»), щоб накопичені бали й підвищення
не змінились заднім числом. Бали додаються до тижневих (премії, рейтинг, статистика відділів) і до балів на підвищення.
До «review_all_since» бали отримували лише звання від 11 — старі рішення молодших так і лишаються без балів."""
import json
import time

from db import db, now_ms

DOC_PTS, CASE_PTS, MIN_RANK = 1, 2, 11
PTS = {"pet": 1, "np": 1, "callsign": 1, "car": 1, "appeal": 2, "insp": 3, "fin": 2, "bonus": 2, "exam": 2}
CASE_ACTIONS = ("ok", "return", "rej")
FAR = 1 << 62
STAGED_RAPS = ("transfer", "assign")   # рапорти з кількома візами: бал за кожну візу


async def since(key: str = "review_pts_since") -> int:
    """Момент запуску нарахування; ставиться один раз при першому старті."""
    t = await db.get_setting(key, None)
    if not t:
        t = now_ms()
        await db.set_setting(key, t)
    return int(t)


async def since_all() -> int:
    """Звідки бали отримують і ті, хто нижче 11 звання."""
    return await since("review_all_since")


async def credit(u: dict, kind: str, no: str, what: str, author: int | None = None):
    """Бали за щойно ухвалене рішення (PTS); за документ, який людина подала сама, — нічого."""
    if u["sid"] != author:
        await db.run("INSERT INTO review_log(sid,pts,t,no,what) VALUES(?,?,?,?,?)", u["sid"], PTS[kind], now_ms(), no, what)


DECISION = {"ok": "погоджено", "rej": "відхилено", "return": "повернуто на доопрацювання"}


async def details(t0: int, t1: int) -> list[dict]:
    """Кожне рішення в проміжку [t0, t1): хто (sid), бали, коли, який документ і що вирішено — для звітів і перевірки."""
    t0 = max(t0, await since())
    if t0 >= t1:
        return []
    out: list[dict] = []

    def add(sid, pts, t, no, what):
        out.append({"sid": sid, "pts": pts, "t": int(t or 0), "no": no, "what": what})

    for r in await db.all("SELECT id, reviewer, reviewed, status, by_sid FROM acts WHERE reviewer IS NOT NULL AND parent IS NULL AND status IN ('ok','rej') "
                          "AND reviewed>=? AND reviewed<?", t0, t1):
        add(r["reviewer"], DOC_PTS, r["reviewed"], f"ЗВТ-{r['id']:04d}", f"Звіт №{r['by_sid']}: {DECISION.get(r['status'], r['status'])}")
    q = ",".join("?" * len(STAGED_RAPS))
    for r in await db.all(f"SELECT id, type, reviewer, reviewed, status, by_sid FROM raps WHERE reviewer IS NOT NULL AND status IN ('ok','rej') "
                          f"AND type NOT IN ({q}) AND reviewed>=? AND reviewed<?", *STAGED_RAPS, t0, t1):
        add(r["reviewer"], DOC_PTS, r["reviewed"], f"РАП-{r['id']:04d}", f"Рапорт №{r['by_sid']} ({r['type']}): {DECISION.get(r['status'], r['status'])}")
    for r in await db.all(f"SELECT id, type, by_sid, data FROM raps WHERE type IN ({q}) AND status!='deleted' AND COALESCE(reviewed, ?)>=?",
                          *STAGED_RAPS, FAR, t0):
        for v in json.loads(r["data"] or "{}").get("visas", []):
            if v.get("sid") and t0 <= int(v.get("t") or 0) < t1:
                add(v["sid"], DOC_PTS, v["t"], f"РАП-{r['id']:04d}", f"Віза на рапорті №{r['by_sid']} ({r['type']})")
    for r in await db.all("SELECT id, history FROM cases WHERE updated>=?", t0):
        for h in json.loads(r["history"] or "[]"):
            if isinstance(h, dict) and h.get("action") in CASE_ACTIONS and h.get("sid") and t0 <= int(h.get("t") or 0) < t1:
                add(h["sid"], CASE_PTS, h["t"], f"КФ-{r['id']:04d}", f"Кейс-файл: {DECISION.get(h['action'], h['action'])}")
    for r in await db.all("SELECT id, author, history FROM protocols WHERE updated>=?", t0):
        for h in json.loads(r["history"] or "[]"):  # затвердження зі звітом уже пораховано вище як рішення щодо звіту
            if (h["action"] == "rej" or (h["action"] == "ok" and not h["note"])) and t0 <= int(h.get("t") or 0) < t1:
                add(h["sid"], DOC_PTS, h["t"], f"ПЗ-{r['id']:04d}", f"Протокол затримання №{r['author']}: {DECISION[h['action']]}")
    # анкети й запити на допуск зберігають Discord ID того, хто вирішив
    sid_of = {str(u["discord_id"]): u["sid"] for u in await db.all("SELECT sid, discord_id FROM users WHERE discord_id IS NOT NULL")}
    rows = [(r["vvb_by"], r["vvb_t"], f"АНК-{r['id']:04d}", f"Анкета кандидата №{r['sid']}: розгляд ВВБ")
            for r in await db.all("SELECT id, sid, vvb_by, vvb_t FROM candidates WHERE vvb_by IS NOT NULL AND vvb_t>=? AND vvb_t<?", t0, t1)] \
        + [(r["vkpp_by"], r["vkpp_t"], f"АНК-{r['id']:04d}", f"Анкета кандидата №{r['sid']}: розгляд ВКПП")
           for r in await db.all("SELECT id, sid, vkpp_by, vkpp_t FROM candidates WHERE vkpp_by IS NOT NULL AND vkpp_t>=? AND vkpp_t<?", t0, t1)] \
        + [(r["reviewer"], r["reviewed"], f"ЗД-{r['id']:04d}", f"Заявка на допуск: {DECISION.get(r['status'], r['status'])}")
           for r in await db.all("SELECT id, reviewer, reviewed, status FROM access_requests WHERE reviewer IS NOT NULL "
                                 "AND status IN ('ok','rej') AND reviewed>=? AND reviewed<?", t0, t1)]
    for who, t, no, what in rows:
        if str(who) in sid_of:
            add(sid_of[str(who)], DOC_PTS, t, no, what)
    for r in await db.all("SELECT sid, pts, t, no, what FROM review_log WHERE t>=? AND t<?", t0, t1):
        add(r["sid"], r["pts"], r["t"], r["no"], r["what"])
    every, leads = await since_all(), {r["sid"] for r in await db.all("SELECT sid FROM users WHERE rank>=?", MIN_RANK)}
    return [e for e in out if e["t"] >= every or e["sid"] in leads]


async def _events(t0: int, t1: int) -> list[tuple[int, int]]:
    """(sid, бали) за кожне рішення в проміжку [t0, t1)."""
    return [(e["sid"], e["pts"]) for e in await details(t0, t1)]


_cache: dict[tuple[int, int], tuple[float, dict[int, int]]] = {}
CACHE_S = 30  # одна сторінка кабінету питає бали кілька разів — не перераховувати щоразу всю історію


async def points_all(t0: int = 0, t1: int = FAR) -> dict[int, int]:
    """Бали за перевірку всіх, хто ухвалював рішення, за проміжок (кеш на CACHE_S секунд)."""
    hit = _cache.get((t0, t1))
    if hit and time.monotonic() - hit[0] < CACHE_S:
        return dict(hit[1])
    out = await _points_all(t0, t1)
    if len(_cache) > 64:
        _cache.clear()
    _cache[(t0, t1)] = (time.monotonic(), out)
    return dict(out)


async def _points_all(t0: int, t1: int) -> dict[int, int]:
    events = await _events(t0, t1)
    if not events:
        return {}
    staff = {r["sid"] for r in await db.all("SELECT sid FROM users WHERE rank>0 AND status NOT IN ('dismissed','removed')")}  # куратор і прокурор — без звання
    out: dict[int, int] = {}
    for sid, p in events:
        if sid in staff:
            out[sid] = out.get(sid, 0) + p
    return out


async def points(sid: int, t0: int = 0, t1: int = FAR) -> int:
    return (await points_all(t0, t1)).get(sid, 0)
