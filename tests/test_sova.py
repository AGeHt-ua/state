"""Тести бота «Сови» без Discord: справжня база SQLite у тимчасовій папці й справжній HTTP API.

Запуск з кореня репозиторію: python -m unittest discover -s tests"""
import asyncio
import base64
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

_TMP = tempfile.TemporaryDirectory(prefix="sova-tests-", ignore_cleanup_errors=True)
os.environ["DATA_DIR"] = _TMP.name   # до імпорту config: справжня база не зачіпається
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot"))

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

import api  # noqa: E402
import backup  # noqa: E402
import bonus  # noqa: E402
import config  # noqa: E402
import core  # noqa: E402
import discipline  # noqa: E402
import docpost  # noqa: E402
import notify  # noqa: E402
import tunnel  # noqa: E402
import weekly_xlsx  # noqa: E402
import wtasks  # noqa: E402
from db import db, now_ms  # noqa: E402
from roles import DEPTS, RANK_ROLES  # noqa: E402

PASSWORD = "kod-dostupu"


def quick_hash(pw: str) -> str:
    """Той самий формат, що в core.hash_password, але з 1 ітерацією — тести не чекають PBKDF2."""
    return f"pbkdf2$1${'00' * 16}${hashlib.pbkdf2_hmac('sha256', pw.encode(), bytes(16), 1).hex()}"


class SovaCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for f in config.DATA_DIR.glob("*.*"):
            if f.is_file():
                f.unlink()
        await db.open()
        await db.conn.execute("PRAGMA synchronous=OFF")   # тимчасова база: не чекаємо диск
        api._attempts.clear()
        core._url_cache.clear()
        core._roles_cache.clear()
        patch = mock.patch.object(core, "access", mock.AsyncMock(return_value={"ok": True}))   # ролі Discord
        patch.start()
        self.addCleanup(patch.stop)
        app = web.Application(middlewares=[api.cors_and_errors])
        app.add_routes(api.routes)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await db.close()

    async def user(self, sid, rank=3, dept="orv"):
        await db.run("INSERT INTO users(sid,name,discord_id,pw_hash,rank,dept,since,created) VALUES(?,?,?,?,?,?,?,?)",
                     sid, f"Агент {sid}", str(sid), quick_hash(PASSWORD), rank, dept, now_ms(), now_ms())
        return await core.user(sid)

    async def headers(self, sid):
        return {"Authorization": "Bearer " + await core.new_session(sid)}

    async def act(self, sid, dept="orv", kind="patrol", qty=1, status="ok", files=()):
        return await db.run("INSERT INTO acts(by_sid,dept,type,qty,t,status,files) VALUES(?,?,?,?,?,?,?)",
                            sid, dept, kind, qty, core.week_start(0) + 1000, status, json.dumps(list(files)))

    async def login(self, sid, password, **headers):
        r = await self.client.post("/api/login", json={"sid": str(sid), "password": password}, headers={"X-Sova-Relay": tunnel.relay_token(), **headers})
        return r.status


class LoginTests(SovaCase):
    async def test_password_hash_round_trip(self):
        stored = core.hash_password("abc")
        self.assertTrue(core.check_password("abc", stored))
        self.assertFalse(core.check_password("abd", stored))
        self.assertFalse(core.check_password("abc", None))

    async def test_session_works_until_logout(self):
        await self.user(7)
        h = await self.headers(7)
        self.assertEqual((await self.client.get("/api/me/stats", headers=h)).status, 200)
        await self.client.post("/api/logout", headers=h)
        self.assertEqual((await self.client.get("/api/me/stats", headers=h)).status, 401)

    async def test_strangers_cannot_lock_the_owner_out(self):
        await self.user(7)
        for n in range(45):
            await self.login(7, "wrong", **{"X-Sova-Client-IP": f"10.0.0.{n}"})
        self.assertEqual(await self.login(7, PASSWORD, **{"X-Sova-Client-IP": "192.0.2.1"}), 200)

    async def test_one_address_gets_ten_attempts(self):
        await self.user(7)
        codes = [await self.login(7, "wrong", **{"X-Sova-Client-IP": "10.0.0.1"}) for _ in range(11)]
        self.assertEqual(codes, [401] * 10 + [429])

    async def test_address_header_needs_the_relay_token(self):
        await self.user(7)
        codes = [await self.login(7, "wrong", **{"X-Sova-Client-IP": f"10.0.0.{n}", "X-Sova-Relay": "forged"}) for n in range(11)]
        self.assertEqual(codes[-1], 429, "вигадані адреси без ключа ретранслятора — одна адреса")
        self.assertEqual(await self.login(7, PASSWORD, **{"X-Sova-Client-IP": "192.0.2.1"}), 200)

    async def test_the_relay_gets_the_token_in_the_signed_announcement(self):
        got = []

        async def upstream(request):
            got.append(await request.json())
            return web.json_response({})
        app = web.Application()
        app.router.add_post("/__sova/upstream", upstream)
        async with TestServer(app) as relay:
            with mock.patch.object(config, "RELAY_URL", str(relay.make_url(""))), mock.patch.object(tunnel, "current_url", "https://x"):
                await tunnel.announce("https://x", quiet=True)
        b = got[0]
        self.assertEqual(b["token"], tunnel.relay_token())
        tunnel.signing_key().public_key().verify(base64.b64decode(b["sig"]), f"https://x|{b['ts']}|{b['token']}".encode())

    async def test_password_check_does_not_freeze_the_api(self):
        await self.user(7)
        with mock.patch.object(core, "check_password", side_effect=lambda *_: time.sleep(0.6) or False):
            t = time.monotonic()
            login = asyncio.create_task(self.login(7, "wrong"))
            await asyncio.sleep(0.1)
            await self.client.get("/api/health")
            self.assertLess(time.monotonic() - t, 0.5)
            await login

    async def test_token_in_the_address_is_not_accepted(self):
        await self.user(7)
        token = await core.new_session(7)
        self.assertEqual((await self.client.get(f"/api/me/stats?t={token}")).status, 401)


class RestoreTests(SovaCase):
    def database(self, *sql) -> bytes:
        path = config.DATA_DIR / "made.sqlite"
        con = sqlite3.connect(path)
        for s in sql:
            con.execute(s)
        con.commit()
        con.close()
        data = path.read_bytes()
        path.unlink()
        return data

    async def restore(self, data):
        with mock.patch.object(backup, "make_backup", mock.AsyncMock(return_value=("before.db.gz", 1))):
            return await backup.restore(data, "sova.db")

    async def test_restores_a_backup(self):
        await self.user(7)
        await db.snapshot(str(config.DATA_DIR / "copy.sqlite"))
        data = (config.DATA_DIR / "copy.sqlite").read_bytes()
        await self.user(8)
        await self.restore(data)
        self.assertIsNotNone(await core.user(7))
        self.assertIsNone(await core.user(8))
        self.assertFalse(db.maintenance)

    async def test_unusable_backup_keeps_the_current_database(self):
        await self.user(7)
        bad = self.database("CREATE TABLE users(x)", "CREATE TABLE acts(x)", "CREATE TABLE raps(x)")
        with self.assertRaises(core.Fail):
            await self.restore(bad)
        self.assertFalse(db.maintenance, "сайт не лишається на обслуговуванні")
        self.assertIsNotNone(await core.user(7), "попередня база повернулась")
        self.assertEqual((await self.client.get("/api/health")).status, 200)


class FileTests(SovaCase):
    async def file(self, fid, uploader=99, age_days=0):
        await db.run("INSERT INTO files(id,ch_id,msg_id,filename,uploader,t,url,url_exp) VALUES(?,?,?,?,?,?,?,?)",
                     fid, "1", "1", "a.png", uploader, now_ms() - age_days * core.DAY, "https://cdn.example/a.png", int(time.time()) + 9999)

    async def opens(self, sid, fid):
        h = await self.headers(sid)
        one = (await self.client.get(f"/api/files/{fid}/url", headers=h)).status
        two = (await self.client.get(f"/api/files/{fid}", headers=h, allow_redirects=False)).status
        self.assertEqual(one == 200, two == 302, "обидві адреси файлу мають однакові права")
        return one == 200

    async def test_report_file_opens_only_for_those_who_see_the_report(self):
        await self.user(1), await self.user(2, dept="atc"), await self.user(3, rank=14, dept="lead"), await self.user(4, rank=10)
        await self.file("report_file", uploader=1)
        await self.act(1, files=["report_file"])
        self.assertTrue(await self.opens(1, "report_file"), "автор")
        self.assertTrue(await self.opens(3, "report_file"), "керівництво")
        self.assertTrue(await self.opens(4, "report_file"), "керівник відділу")
        self.assertFalse(await self.opens(2, "report_file"), "чужий відділ")

    async def test_weekly_task_report_is_open_to_the_service(self):
        await self.user(1), await self.user(2, dept="atc"), await self.user(5, rank=15, dept="prosecutor")
        await self.file("wtask_file", uploader=1)
        await self.act(1, kind="wt3", files=["wtask_file"])
        self.assertTrue(await self.opens(2, "wtask_file"))

    async def test_inspection_file_is_hidden_from_its_subject(self):
        await self.user(1), await self.user(2, rank=9, dept="vvb"), await self.user(3, rank=14, dept="lead")
        await self.file("insp_file", uploader=2)
        await db.run("INSERT INTO inspections(sid,author,files,status) VALUES(1,2,?,'open')", json.dumps(["insp_file"]))
        self.assertFalse(await self.opens(1, "insp_file"))
        self.assertTrue(await self.opens(2, "insp_file"))
        self.assertTrue(await self.opens(3, "insp_file"))

    async def test_discipline_evidence_opens_for_the_punished_and_the_journal(self):
        await self.user(1), await self.user(2, dept="atc"), await self.user(3, rank=11), await self.user(4, rank=11, dept="atc")
        await self.file("ns_file")
        await db.run("INSERT INTO discipline(sid,dept,kind,files,issued_by) VALUES(1,'orv','remark',?,99)", json.dumps(["ns_file"]))
        self.assertTrue(await self.opens(1, "ns_file"))
        self.assertTrue(await self.opens(3, "ns_file"))
        self.assertFalse(await self.opens(2, "ns_file"))
        self.assertFalse(await self.opens(4, "ns_file"))

    async def test_case_protocol_rapport_finance_and_candidate_files_are_closed_to_others(self):
        await self.user(1), await self.user(2, dept="atc"), await self.user(3, rank=15, dept="lead")
        x = lambda fid: json.dumps({"files": [fid], "team": []})
        for fid in ("case_f", "prot_f", "rap_f", "fin_f", "cand_f"):
            await self.file(fid)
        await db.run("INSERT INTO cases(dept,author,data) VALUES('orv',1,?)", json.dumps({"evidence": [{"files": ["case_f"]}]}))
        await db.run("INSERT INTO protocols(author,dept,status,data) VALUES(1,'orv','signed',?)", x("prot_f"))
        await db.run("INSERT INTO raps(by_sid,dept,type,data) VALUES(1,'orv','refund',?)", x("rap_f"))
        await db.run("INSERT INTO fin_docs(kind,author,data) VALUES('report',3,?)", x("fin_f"))
        await db.run("INSERT INTO candidates(discord_id,sid,name,photo) VALUES('5',5,'К','cand_f')")
        for fid in ("case_f", "prot_f", "rap_f", "fin_f", "cand_f"):
            self.assertFalse(await self.opens(2, fid), fid)
            self.assertTrue(await self.opens(3, fid), fid)
        for fid in ("case_f", "prot_f", "rap_f"):
            self.assertTrue(await self.opens(1, fid), fid)

    async def test_news_and_library_files_are_open_to_everyone(self):
        await self.user(2)
        await self.file("news_f"), await self.file("lib_f")
        await db.run("INSERT INTO news(author,title,img) VALUES(1,'Н','news_f')")
        await db.run("INSERT INTO kb_items(title,files) VALUES('Б',?)", json.dumps(["lib_f"]))
        self.assertTrue(await self.opens(2, "news_f"))
        self.assertTrue(await self.opens(2, "lib_f"))

    async def test_public_evidence_link_expires(self):
        await self.file("fresh"), await self.file("old", age_days=weekly_xlsx.PUBLIC_DAYS + 1)
        for fid, status in (("fresh", 302), ("old", 410)):
            r = await self.client.get(f"/f/{fid}/{await weekly_xlsx.sign(fid)}", allow_redirects=False)
            self.assertEqual(r.status, status, fid)
        self.assertEqual((await self.client.get("/f/fresh/bad", allow_redirects=False)).status, 404)


class RightsTests(SovaCase):
    async def test_who_approves_a_report(self):
        author, chief = await self.user(1), await self.user(3, rank=14, dept="lead")
        mate, head, other = await self.user(2), await self.user(4, rank=10), await self.user(5, rank=10, dept="atc")
        a = {"by_sid": 1, "status": "wait", "type": "patrol", "dept": "orv", "t": now_ms()}
        self.assertEqual([core.can_approve_act(u, a) for u in (author, mate, head, other, chief)], [False, False, True, False, True])
        self.assertFalse(core.can_approve_act(chief, {**a, "status": "ok"}), "вже розглянуто")
        self.assertFalse(core.can_approve_act(chief, {**a, "by_sid": 3}), "власний звіт")

    async def test_department_heads_approve_reports_that_count_in_a_weekly_task(self):
        deputy, head, other = await self.user(2, rank=11), await self.user(3, rank=12), await self.user(5, rank=12, dept="atc")
        chief = await self.user(4, rank=14, dept="lead")
        await db.run("INSERT INTO wtasks(week,cat,title,mode,act,target) VALUES(?,'easy','П','act','patrol',50)", core.week_start(0))
        await wtasks.register()
        a = {"by_sid": 1, "status": "wait", "type": "patrol", "dept": "orv", "t": core.week_start(0) + 1000}
        self.assertEqual([core.can_approve_act(u, a) for u in (deputy, head, other, chief)], [True, True, False, True])
        own = {**a, "type": "wt9"}   # власне завдання тижня — лише керівництво
        self.assertEqual([core.can_approve_act(u, own) for u in (deputy, head, chief)], [False, False, True])

    async def test_a_department_head_opens_the_archive_with_a_promotion_in_it(self):
        head = await self.user(3, rank=12)
        core._roles_cache[str(head["discord_id"])] = (time.time(), {"1"})
        rap = {"by_sid": 1, "dept": "atc", "type": "promo", "status": "ok", "data": '{"to": 4}'}   # «to» — звання, не відділ
        self.assertFalse(api.can_view_rap(head, rap))
        self.assertTrue(api.can_view_rap(head, {**rap, "dept": "orv"}))

    async def test_refund_is_approved_only_by_the_leadership(self):
        head, chief = await self.user(4, rank=12), await self.user(3, rank=14, dept="lead")
        r = {"by_sid": 1, "status": "wait", "type": "refund", "dept": "orv", "data": "{}"}
        self.assertFalse(core.can_approve_rap(head, r))
        self.assertTrue(core.can_approve_rap(chief, r))
        self.assertFalse(core.can_approve_rap({**chief, "curator_ro": True}, r))

    async def test_rejection_is_reported_as_saved_when_discord_is_down(self):
        await self.user(1)
        await self.user(2, rank=15, dept="lead")
        act = await self.act(1, status="wait")
        rap = await db.run("INSERT INTO raps(by_sid,dept,type,data,t) VALUES(1,'orv','vac','{}',?)", now_ms())
        for url in (f"/api/acts/{act}/decision", f"/api/raps/{rap}/decision"):
            r = await self.client.post(url, json={"decision": "rej", "note": "немає доказів"}, headers=await self.headers(2))
            self.assertEqual((r.status, (await r.json())["status"]), (200, "rej"))



class ReviewPointsTests(SovaCase):
    """Бали за перевірку документів: кожному, хто вирішив, але не за свій документ і не заднім числом."""
    async def pts(self, sid):
        import review
        review._cache.clear()
        return await review.points(sid)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        import review
        await review.since()
        await review.since_all()
        self.head, self.chief, self.agent = await self.user(15, 15, "lead"), await self.user(14, 14, "lead"), await self.user(3, 3)

    async def test_every_kind_of_review_is_counted(self):
        import callsigns
        import cars
        import finance
        import library
        import petitions
        now = now_ms()
        total = 0

        async def step(coro, pts):
            nonlocal total
            await coro
            total += pts
            self.assertEqual(await self.pts(15), total)
        p = await petitions.create(self.agent, {"kind": "other", "subject": "Камери", "addressee": "Суд", "body": "Прошу надати записи."})
        await step(petitions.decide(self.head, p["id"], "ok"), 1)
        cs = await db.run("INSERT INTO callsigns(sid,dept,callsign,status,t) VALUES(3,'orv','ГРІМ','wait',?)", now)
        await step(callsigns.decide(self.head, cs, False, "зайнятий"), 1)
        car = await db.run("INSERT INTO cars(owner,status,data,history,created,updated) VALUES(3,'wait',?,'[]',?,?)", json.dumps({"model": "A", "plate": "AA1"}), now, now)
        await step(cars.act(self.head, car, "approve", {}), 1)
        ns = await db.run("INSERT INTO discipline(sid,dept,kind,violation,reason,status,issued_by,issued,history,appeal) VALUES(3,'orv','remark','other','х','active',14,?,'[]',?)",
                          now, json.dumps({"t": now, "text": "незаконно", "decision": None}))
        await step(discipline.decide(self.head, ns, "uphold"), 2)
        fin = await db.run("INSERT INTO fin_docs(kind,author,status,data,history,created,updated) VALUES('petition',14,'wait','{}','[]',?,?)", now, now)
        await step(finance.act(self.head, fin, "rej", {"note": "не зараз"}), 2)
        bn = await db.run("INSERT INTO bonuses(week,status,rows,cfg,history,created_by,created,updated) VALUES(?,'sent','[]','{}','[]',14,?,?)", core.week_start(1), now, now)
        await step(bonus.move(self.head, bn, "approved"), 2)
        sp = await db.run("INSERT INTO inspections(sid,title,conclusion,files,kind,data,status,author,created,updated,visas,history) "
                          "VALUES(3,'Справа','висновок','[]','check','{}','sent',14,?,?,'[]','[]')", now, now)
        await step(discipline.insp_move(self.head, sp, "closed"), 3)
        ex = await db.run("INSERT INTO exams(title,questions,status,author,t) VALUES('Статут',?,'published',14,?)",
                          json.dumps([{"id": 1, "type": "text", "q": "?", "options": [], "correct": [], "points": 5}]), now)
        at = await db.run("INSERT INTO attempts(exam_id,sid,answers,total,status,started,finished) VALUES(?,3,'{}',5,'submitted',?,?)", ex, now, now)
        await step(library.grade(self.head, at, {"1": 5}, ""), 2)
        await step(library.grade(self.head, at, {"1": 4}, ""), 0)  # виправлення оцінки балів не додає

    async def test_order_signed_by_its_author_gives_nothing(self):
        import orders
        ids = [await db.run("INSERT INTO orders(sid,kind,from_rank,to_rank,from_dept,to_dept,by_sid,t,status,otype,stage,route,visas) "
                            "VALUES(3,'appoint',3,4,'orv','orv',?,?,'draft','appoint','sign','sign','[]')", by, now_ms()) for by in (15, 14)]
        await orders.reject(self.head, ids[0], "помилка")
        self.assertEqual(await self.pts(15), 0)
        await orders.reject(self.head, ids[1], "помилка")
        self.assertEqual(await self.pts(15), 1)

    async def test_deputy_signs_as_deputy_and_others_only_prepare(self):
        import orders
        import overrides
        head, deputy, mgr = await self.user(25, 15, "lead"), await self.user(24, 14, "lead"), await self.user(23, 13, "lead")
        with mock.patch.dict(overrides._perms, {"order_sign": 11}):   # навіть з опущеним порогом
            self.assertEqual([orders.can_sign(x) for x in (head, deputy, mgr)], [True, True, False])
        for sid, by in ((31, head), (32, deputy)):
            await self.user(sid)
            oid = await db.run("INSERT INTO orders(sid,kind,from_rank,to_rank,from_dept,to_dept,by_sid,t,status,otype,stage,route,visas) "
                               "VALUES(?,'appoint',3,4,'orv','orv',23,?,'draft','appoint','sign','sign','[]')", sid, now_ms())
            await orders.sign(by, oid)
            await orders.create_free(by, {"title": "Наказ", "body": "Текст наказу для всіх."})
        await db.run("UPDATE users SET rank=15 WHERE sid=24")   # підвищення не змінює старий підпис
        want = {25: "Голова", 24: "Заступник Голови"}
        nps = await orders.listing(head)
        self.assertEqual({o["signed_by"]: o["signTitle"] for o in nps if o["signed_by"]}, want)
        self.assertEqual({o["by_sid"]: o["signTitle"] for o in await orders.listing_free(head)}, want)

    async def test_junior_reviewers_are_counted_only_from_now_on(self):
        await self.user(8, 8, "academy")
        await db.set_setting("review_pts_since", 1)
        t = now_ms()
        old, new = await self.act(3), await self.act(3)
        for a, when in ((old, t - 86_400_000), (new, t + 1000)):
            await db.run("UPDATE acts SET reviewer=8, reviewed=? WHERE id=?", when, a)
        self.assertEqual(await self.pts(8), 1)
        await db.run("UPDATE acts SET reviewer=14 WHERE reviewer=8")
        self.assertEqual(await self.pts(14), 2)


class WeekTaskTests(SovaCase):
    async def task(self, week, title="Air-drop", status="open", repeat=0):
        return await db.run("INSERT INTO wtasks(week,cat,title,mode,pts,target,status,repeat) VALUES(?,'easy',?,'custom',2,3,?,?)", week, title, status, repeat)

    async def report(self, u, tid, when):
        return (await core.create_act(u, {"type": f"wt{tid}", "evidence": "https://x.test/a", "t": when}))["type"]

    async def test_report_goes_to_the_same_task_of_the_event_week(self):
        u, cur, prev = await self.user(3), core.week_start(0), core.week_start(1)
        now = cur + 3600_000   # понеділок, 01:00: завдання минулого тижня ще у списку
        old, gone, new = await self.task(prev, status="done"), await self.task(cur, status="cancel"), await self.task(cur, "Air-Drop")
        other = await self.task(prev, "Інше завдання")
        with mock.patch.object(wtasks, "now_ms", lambda: now), mock.patch.object(core, "now_ms", lambda: now):
            await wtasks.register()
            self.assertIn(wtasks.week_label(prev), core.ACTS[f"wt{old}"][0])
            self.assertNotIn(wtasks.week_label(cur), core.ACTS[f"wt{new}"][0])
            for tid in (old, gone, new):
                self.assertEqual(await self.report(u, tid, now), f"wt{new}")
            self.assertEqual(await self.report(u, new, cur - 3600_000), f"wt{old}")   # подія неділі
            with self.assertRaises(core.Fail):
                await self.report(u, other, now)

    async def test_weekly_repeat_does_not_duplicate_a_manual_task(self):
        cur, prev = core.week_start(0), core.week_start(1)
        old, manual = await self.task(prev, repeat=1), await self.task(cur, "Air-Drop")
        await self.task(prev, "Лекція", repeat=1)
        with mock.patch.object(wtasks, "refresh_board", mock.AsyncMock()), mock.patch.object(wtasks, "ping", mock.AsyncMock()):
            await wtasks.rollover(cur)
            await wtasks.rollover(cur)
        rows = await db.all("SELECT id, title, repeat, parent FROM wtasks WHERE week=? ORDER BY id", cur)
        self.assertEqual([r["title"] for r in rows], ["Air-Drop", "Лекція"])
        self.assertEqual((rows[0]["id"], rows[0]["repeat"], rows[0]["parent"]), (manual, 1, old))


class ProtocolTests(SovaCase):
    DATA = {"place": "Vinewood", "who": "Іван Тест", "arts": ["263"], "desc": "Затримано на місці злочину зі зброєю.", "rights": True,
            "video": "https://example.com/v", "decision": "short", "term": 5, "team": [2, 2, 1, 4], "photo": "abc"}

    async def post(self, sid, url, body=None, status=200):
        r = await self.client.post(url, json=body or {}, headers=await self.headers(sid))
        out = await r.json()
        self.assertEqual(r.status, status, out)
        return out

    async def points(self):
        return [await core.week_points(s) for s in (1, 2, 4)]

    async def signed(self, **extra):
        for sid, rank, dept in ((1, 3, "orv"), (2, 3, "atc"), (3, 15, "lead"), (4, 3, "curator")):
            await self.user(sid, rank, dept)
        p = await self.post(1, "/api/protocols", {"data": {**self.DATA, "when": now_ms(), **extra}})
        return await self.post(1, f"/api/protocols/{p['id']}/sign", {})

    async def decide(self, p, sid=3, decision="ok", status=200, note="не видно обличчя"):
        return await self.post(sid, f"/api/protocols/{p['id']}/{decision}", {"note": note} if decision == "rej" else {}, status)

    async def test_points_come_only_with_the_approval_and_partners_get_one_less(self):
        p = await self.signed()
        self.assertEqual((p["data"]["team"], p["data"]["photo"], p["status"], p["act_id"]), ([2, 4], "abc", "wait", None))
        self.assertEqual(await self.points(), [0, 0, 0])
        p = await self.decide(p)
        self.assertEqual((p["status"], p["actStatus"], p["approver"]["sid"]), ("signed", "ok", 3))
        self.assertEqual(await self.points(), [3, 2, 0])   # куратору балів не буває
        await self.decide(p, status=403)                   # вдруге не затвердити
        await db.set_setting("coef", {"arrest": 6})
        self.assertEqual(await self.points(), [6, 5, 0])

    async def test_who_may_approve(self):
        p = await self.signed()
        for sid, rank, dept in ((10, 10, "orv"), (11, 11, "atc"), (12, 11, "orv"), (13, 12, "orv")):
            await self.user(sid, rank, dept)
        for sid in (1, 2, 10, 11):  # автор, напарник, керівник сектору, заступник іншого відділу
            await self.decide(p, sid, status=403)
        pend = lambda sid: self.client.get("/api/me", headers=sid)
        self.assertEqual([(await (await pend(await self.headers(s))).json())["pending"]["prot"] for s in (10, 11, 12, 13, 3)], [0, 0, 1, 1, 1])
        await self.decide(p, 12)

    async def test_a_partner_cannot_approve(self):
        await self.user(12, 12, "orv")
        p = await self.signed(team=[12])
        await self.decide(p, 12, status=403)
        await self.decide(p, 3)

    async def test_warrant_detention_gives_five_and_four(self):
        await self.decide(await self.signed(basis="warrant", warrant="ОРД-1"))
        self.assertEqual(await self.points(), [5, 4, 0])

    async def test_initiator_gets_full_points_and_the_author_one_less(self):
        import protocols
        p = await self.signed(initiator=2)
        self.assertIn("№2 · **ініціатор**", (await protocols.pz_embed(await protocols.get(p["id"]))).fields[0].value)
        p = await self.decide(p)
        self.assertEqual(await self.points(), [2, 3, 0])
        await self.post(1, f"/api/protocols/{p['id']}/void", {"note": "помилка в даних"})
        self.assertEqual(await self.points(), [0, 0, 0])

    async def test_initiator_by_warrant(self):
        await self.decide(await self.signed(initiator=2, basis="warrant", warrant="ОРД-1"))
        self.assertEqual(await self.points(), [4, 5, 0])

    async def test_initiator_outside_the_team_means_the_author(self):
        p = await self.signed(initiator=3)
        self.assertEqual(p["data"]["initiator"], 0)
        await self.decide(p)
        self.assertEqual(await self.points(), [3, 2, 0])

    async def test_description_and_term_are_optional(self):
        self.assertEqual((await self.signed(desc="", term=0))["status"], "wait")

    async def test_void_takes_the_points_back_and_restore_needs_a_new_approval(self):
        p = await self.decide(await self.signed())
        await self.post(1, f"/api/protocols/{p['id']}/void", {"note": "помилка в даних"})
        self.assertEqual(await self.points(), [0, 0, 0])
        self.assertEqual((await self.post(3, f"/api/protocols/{p['id']}/restore"))["status"], "wait")
        self.assertEqual(await self.points(), [0, 0, 0])
        await self.decide(p)
        self.assertEqual(await self.points(), [3, 2, 0])

    async def test_rejected_protocol_is_corrected_and_sent_again(self):
        p = await self.signed()
        await self.decide(p, decision="rej", note="", status=400)
        r = await self.decide(p, decision="rej")
        self.assertEqual((r["status"], r["rejNote"], await self.points()), ("rej", "не видно обличчя", [0, 0, 0]))
        await self.post(1, "/api/protocols", {"id": p["id"], "data": {**p["data"], "place": "Paleto"}})
        self.assertEqual((await self.post(1, f"/api/protocols/{p['id']}/sign"))["status"], "wait")
        await self.post(1, "/api/protocols", {"id": p["id"], "data": p["data"]}, 403)  # на затвердженні не редагують
        await self.decide(p)
        self.assertEqual(await self.points(), [3, 2, 0])

    async def test_author_recalls_a_protocol_to_a_draft(self):
        p = await self.signed()
        self.assertEqual((await self.post(1, f"/api/protocols/{p['id']}/recall"))["status"], "draft")
        await self.decide(p, status=403)

    async def test_deleting_the_report_removes_partner_points(self):
        p = await self.decide(await self.signed())
        await self.post(3, f"/api/acts/{p['act_id']}/delete")
        self.assertEqual(await self.points(), [0, 0, 0])

    async def test_reviewer_gets_a_point_for_a_rejection_and_an_approval(self):
        import review
        await review.since()  # облік починається з першого виклику
        p = await self.signed()
        await self.decide(p, decision="rej")
        await self.post(1, f"/api/protocols/{p['id']}/sign")
        await self.decide(p)
        self.assertEqual(sum(e["pts"] for e in await review.details(0, review.FAR) if e["sid"] == 3), 2)

    async def test_card_says_who_detained_whom_and_for_what(self):
        import protocols
        p = await self.signed(desc="Погрожував зброєю " * 40)
        e = await protocols.pz_embed(await protocols.get(p["id"]))
        f = {x.name: x.value for x in e.fields}
        self.assertIn("№1", f["Хто затримав"])
        self.assertIn(self.DATA["who"], f["Кого"])
        self.assertIn(", ".join(self.DATA["arts"]), f["За що"])
        self.assertIn("Погрожував зброєю", f["За що"])
        self.assertLess(len(f["За що"]), 400)

    async def test_protocols_and_petitions_have_their_own_channels(self):
        import petitions
        import protocols
        seen = []

        async def channel(key):
            seen.append(key)
            return key
        p = await self.signed()
        with mock.patch.object(core, "channel", channel), mock.patch.object(docpost, "journal", mock.AsyncMock()) as j:
            await protocols.journal(await protocols.get(p["id"]), await core.user(1), protocols.FIRST)
            await petitions.create(await core.user(1), {"kind": "other", "subject": "Доступ до камер", "addressee": "Суд", "body": "Прошу надати доступ до записів."})
        self.assertEqual([c.args[2] for c in j.call_args_list], ["prot", "pet"])

    async def test_detention_is_not_a_manual_report(self):
        await self.user(1)
        for kind in ("arrest", "warrant", "arrest_p"):
            await self.post(1, "/api/acts", {"type": kind, "arts": ["263"], "evidence": "https://example.com/v"}, 400)
        me = await (await self.client.get("/api/me", headers=await self.headers(1))).json()
        self.assertFalse({"arrest", "warrant", "arrest_p", "warrant_p"} & set(me["allowedActs"]))

    async def test_an_old_detention_is_registered_without_points(self):
        p = await self.signed(when=now_ms() - 8 * core.DAY)
        p = await self.decide(p)
        self.assertEqual((p["status"], p["act_id"]), ("signed", None))
        self.assertEqual(await self.points(), [0, 0, 0])

    async def test_registry_hides_other_departments_and_drafts(self):
        await self.signed()
        await self.user(5, 3, "deb")
        seen = lambda sid: self.client.get("/api/protocols", headers=sid)
        self.assertEqual((await (await seen(await self.headers(1))).json())["items"][0]["status"], "wait")
        self.assertEqual([len((await (await seen(await self.headers(s))).json())["items"]) for s in (1, 2, 3, 5)], [1, 1, 1, 0])


class BonusTests(SovaCase):
    async def rows(self, **cfg):
        return {r["sid"]: r for r in await bonus.calc_rows(core.week_start(0), {**bonus.DEFAULT_CFG, **cfg})}

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await db.set_setting("coef", {"patrol": 1})

    async def test_rate_threshold_and_personal_cap(self):
        for sid, qty in ((1, 9), (2, 12), (3, 90)):
            await self.user(sid)
            await self.act(sid, qty=qty)
        await self.act(1, qty=50, status="wait")   # не підтверджено — не рахується
        self.assertEqual({s: r["amount"] for s, r in (await self.rows()).items()}, {1: 0, 2: 12000, 3: 25000})

    async def test_active_reprimand_blocks_the_bonus(self):
        await self.user(1)
        await self.act(1, qty=20)
        await db.run("INSERT INTO discipline(sid,kind,status,issued,expires) VALUES(1,'reprimand','active',?,?)", now_ms() - core.DAY, now_ms() + core.DAY)
        self.assertEqual((await self.rows())[1]["amount"], 0)

    async def test_total_never_exceeds_the_limit(self):
        for sid in (1, 2, 3):
            await self.user(sid)
            await self.act(sid, qty=20)
        amounts = [r["amount"] for r in (await self.rows(limit=10000)).values()]
        self.assertLessEqual(sum(amounts), 10000)
        self.assertEqual(amounts, [3300] * 3)


class OrderLinkTests(SovaCase):
    async def test_discord_and_the_inbox_open_the_very_order(self):
        chief = await self.user(1, rank=15, dept="lead")
        await self.user(5, rank=6)
        oid = await db.run("INSERT INTO orders(sid,kind,from_rank,to_rank,from_dept,to_dept,by_sid,t,status,otype,stage,route,visas) "
                           "VALUES(5,'appoint',6,7,'orv','orv',9,?,'draft','promo','sign','sign','[]')", now_ms())
        self.assertTrue(docpost.link("np", oid).endswith(f"/site/#/orders/np/{oid}"))
        self.assertTrue(docpost.link("ng", 4).endswith("/site/#/orders/ng/4"))
        self.assertEqual([x["path"] for x in await notify.inbox(chief) if x["kind"] == "Наказ"], [f"orders/np/{oid}"])


class OrderAudienceTests(SovaCase):
    """Наказ Голови: усім, окремим відділам (закриті канали) або одній людині."""
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.sent = []   # (ключ каналу, текст із тегами)
        self.closed = set()
        async def channel(key):
            if key in self.closed:
                return None
            async def send(**kw):
                self.sent.append((key, kw["content"] or ""))
                return mock.Mock(id=len(self.sent), channel=mock.Mock(id=key))
            return mock.Mock(send=send)
        p = mock.patch.object(core, "channel", channel)
        p.start()
        self.addCleanup(p.stop)
        for sid, rank, dept in ((1, 15, "lead"), (2, 14, "lead"), (5, 3, "orv"), (6, 12, "orv"), (7, 3, "deb"), (8, 12, "vkpp"), (9, 0, "prosecutor")):
            await self.user(sid, rank, dept)

    async def issue(self, status=201, **kw):
        r = await self.client.post("/api/orders/free", headers=await self.headers(1), json={"title": "Таємна назва", "body": "НАКАЗУЮ виконати", **kw})
        self.assertEqual(r.status, status, await r.text())
        return await r.json()

    async def sees(self, sid):
        r = await self.client.get("/api/orders/free", headers=await self.headers(sid))
        return [o["id"] for o in await r.json()]

    async def test_departments_only(self):
        o = await self.issue(to="depts", depts=["orv", "atc"])
        self.assertEqual(o["missed"], [])
        self.assertEqual({k for k, _ in self.sent}, {"order:orv", "order:atc"})
        for key, text in self.sent:
            want = {DEPTS[key[6:]]["role"], RANK_ROLES[10], RANK_ROLES[11]}
            self.assertEqual({int(x) for x in re.findall(r"<@&(\d+)>", text)}, want)
            self.assertNotIn("<@1>", text)
        for sid, ok in ((1, True), (2, True), (5, True), (6, True), (7, False), (8, False), (9, False)):
            self.assertEqual(o["id"] in await self.sees(sid), ok, sid)
        core._roles_cache["7"] = (time.time(), {DEPTS["atc"]["role"]})   # друга роль відділу в Discord
        self.assertIn(o["id"], await self.sees(7))
        r = await self.client.get("/api/audit", headers=await self.headers(8))   # аудит бачать і чужі начальники
        self.assertNotIn("Таємна назва", await r.text())
        row = await db.one("SELECT * FROM doc_msgs WHERE kind='ng' AND id=?", o["id"])
        self.assertEqual(1 + len(json.loads(row["extra"])), 2)   # картинка й скасування оновлять обидва повідомлення

    async def test_closed_channel_never_falls_back(self):
        self.closed = {"order:orv"}
        o = await self.issue(to="depts", depts=["orv", "deb"])
        self.assertEqual(o["missed"], ["канал відділу ОРВ"])
        self.assertEqual([k for k, _ in self.sent], ["order:deb"])
        self.closed = {"order:orv", "order:deb"}
        o = await self.issue(to="depts", depts=["orv"])
        r = await self.client.post(f"/api/orders/free/{o['id']}/delete", headers=await self.headers(1), json={})
        self.assertEqual(r.status, 200)
        self.assertEqual(len(self.sent), 1)

    async def test_person_and_everyone(self):
        o = await self.issue(to="person", sid="7")
        self.assertEqual(self.sent, [("orders", "<@7>")])
        a = await self.issue()
        self.assertEqual(self.sent[1], ("orders", " ".join(f"<@&{r}>" for r in config.MENTIONS["order"])))
        self.assertEqual(set(await self.sees(5)), {a["id"], o["id"]})

    async def test_site_knows_bot_supports_audience(self):
        self.assertIs((await (await self.client.get("/api/meta")).json())["orderTo"], True)

    async def test_bad_audience(self):
        for kw in ({"to": "depts"}, {"to": "depts", "depts": ["lead"]}, {"to": "depts", "depts": ["orv", "x"]}, {"to": "person"}, {"to": "person", "sid": 999}, {"to": "person", "sid": 9}, {"to": "zzz"}):
            await self.issue(400, **kw)
        self.assertEqual(self.sent, [])


class DismissTests(SovaCase):
    async def dismiss(self, kick_error=None):
        await self.user(1, rank=15, dept="lead")
        await self.user(7)
        role = lambda default, ok: mock.Mock(is_default=lambda: default, is_assignable=lambda: ok)
        everyone, sbu, other, boost = role(True, False), role(False, True), role(False, True), role(False, False)
        m = mock.Mock(id=7, roles=[everyone, sbu, other, boost], edit=mock.AsyncMock())

        async def kick(**_):
            if kick_error:
                raise kick_error
            await core.member_left(m)   # Discord одразу надсилає боту подію про вихід
        m.kick = mock.AsyncMock(side_effect=kick)
        rid = await db.run("INSERT INTO raps(by_sid,dept,type,data,t) VALUES(7,'orv','dismiss','{}',?)", now_ms())
        with mock.patch.object(core, "member_of", mock.AsyncMock(return_value=m)), \
                mock.patch.object(core, "refresh_card", mock.AsyncMock()), mock.patch.object(core, "send_audit", mock.AsyncMock()):
            await core.decide_rap(await core.user(1), rid, "ok")
        self.assertEqual(m.edit.await_args.kwargs["roles"], [boost])
        m.kick.assert_awaited_once()
        self.assertEqual((await db.one("SELECT status FROM users WHERE sid=7"))["status"], "dismissed")
        self.assertEqual((await db.one("SELECT status FROM raps WHERE id=?", rid))["status"], "ok")
        return (await db.one("SELECT details FROM audit ORDER BY id DESC LIMIT 1"))["details"]

    async def order(self, by, status=201, **b):
        r = await self.client.post("/api/orders", headers=await self.headers(by), json={"otype": "dismiss", "sid": 7, "reason": "За прогули", **b})
        out = await r.json()
        self.assertEqual(r.status, status, out)
        return out

    async def test_order_signed_at_once_strips_roles_and_kicks(self):
        await self.user(1, rank=15, dept="lead")
        await self.user(7)
        m = mock.Mock(id=7, roles=[], edit=mock.AsyncMock(), kick=mock.AsyncMock())
        await self.order(1, 400, sign=True, reason=" ")
        with mock.patch.object(core, "member_of", mock.AsyncMock(return_value=m)):
            r = await self.order(1, sign=True)
        self.assertIsNone(r["rolesWarning"])
        m.edit.assert_awaited_once()
        m.kick.assert_awaited_once()
        self.assertEqual((await core.user(7))["status"], "dismissed")
        a = await db.one("SELECT action, details FROM audit WHERE target=7 ORDER BY id DESC LIMIT 1")
        self.assertEqual((a["action"], a["details"]), ("Звільнення (наказ)", f"НП-{r['id']:04d} · ролі знято · виключено з Discord-сервера"))
        o = (await (await self.client.get("/api/orders", headers=await self.headers(1))).json())[0]
        self.assertEqual((o["status"], o["otypeName"]), ("active", "Про звільнення зі служби"))
        c = await self.client.post(f"/api/orders/{r['id']}/cancel", headers=await self.headers(1), json={})
        self.assertEqual((await c.json())["reverted"], False)
        self.assertEqual((await core.user(7))["status"], "dismissed")

    async def test_order_project_changes_nothing_until_signed(self):
        await self.user(1, rank=15, dept="lead")
        await self.user(12, rank=12)
        await self.user(7)
        await self.user(8, dept="atc")
        await self.order(12, 403, sid=8)                      # чужий відділ
        with mock.patch.object(core, "has_dept_role", lambda u, d: u["dept"] == d), \
                mock.patch.object(core, "member_of", mock.AsyncMock(return_value=None)) as member:
            oid = (await self.order(12, sign=True))["id"]     # начальник відділу сам не підписує
            self.assertEqual((await core.user(7))["status"], "active")
            member.assert_not_awaited()
            await db.run("INSERT INTO holds(sid,since) VALUES(7,?)", now_ms())
            sign = lambda: self.client.post(f"/api/orders/{oid}/sign", headers=h, json={})
            h = await self.headers(1)
            self.assertEqual((await sign()).status, 409)      # під службовим розслідуванням
            await db.run("UPDATE holds SET ended=?", now_ms())
            r = await sign()
            self.assertEqual(r.status, 200, await r.text())
        self.assertEqual((await core.user(7))["status"], "dismissed")

    async def test_signed_report_strips_roles_and_kicks(self):
        self.assertEqual(await self.dismiss(), "ролі знято · виключено з Discord-сервера")

    async def test_kick_failure_keeps_dismissal_and_is_reported(self):
        self.assertIn("НЕ ВИКЛЮЧЕНО", await self.dismiss(RuntimeError("Missing Permissions")))


if __name__ == "__main__":
    unittest.main()
