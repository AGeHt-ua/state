"""Тижневий звіт СБУ в Excel для Голови й Заступників: один файл замість трьох шаблонів NG.

  • «Зведена» (шаблон 3): фонд, ліміт, відділи з балами й сумами, керівництво;
  • аркуш кожного відділу (шаблон 2): склад, догани, що зроблено, бали, до виплати;
  • «Докази» (шаблон 1, один на всіх): кожен підтверджений звіт тижня з публічними посиланнями на докази.

Суми — з відомості премій за тиждень (якщо сформована), інакше за тими ж правилами (bonus.calc_rows).
Докази — лише загальнодоступні посилання: відкат, який вписав співробітник, і постійні підписані посилання
на скріни зі сховища «Сови» (pub_file_url) — без входу в Discord чи на сайт."""
import hashlib
import hmac
import io
import json
import secrets
from collections import Counter
from datetime import datetime

import bonus
import config
import core
import review
from core import DAY
from db import db
from roles import DEPTS, OPS_DEPTS, rank_name

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink

FACTION = "СБУ"
ORDER = ["lead", *OPS_DEPTS, "academy", "press"]
SKIP = ("curator", "prosecutor")
MAX_SHOTS = 3   # колонок «Скрін N» в аркуші доказів; решта — рядком «ще N»


def can_export(u: dict) -> bool:
    return u["rank"] >= 14 and not u.get("curator_ro")


# ---------------------------------------------------------------- постійні публічні посилання на файли
async def _secret() -> bytes:
    s = await db.get_setting("pub_file_secret", "")
    if not s:
        s = secrets.token_hex(32)
        await db.set_setting("pub_file_secret", s)
    return s.encode()


async def sign(fid: str) -> str:
    return hmac.new(await _secret(), fid.encode(), hashlib.sha256).hexdigest()[:20]


async def check(fid: str, sig: str) -> bool:
    return hmac.compare_digest(await sign(fid), sig or "")


async def pub_file_url(fid: str) -> str:
    """Посилання, що відкривається будь-ким без входу: ретранслятор → бот → свіжа адреса файлу в Discord."""
    return f"{config.RELAY_URL.rstrip('/')}/f/{fid}/{await sign(fid)}"


# ---------------------------------------------------------------- оформлення
GOLD, DARK, HEAD, GREY, RED, GREEN = "C9A05A", "1F2A3A", "2E3F57", "EEF1F5", "F6D5D3", "D9EED9"
THIN = Side(style="thin", color="B7C0CC")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
MONEY = '#,##0 "$"'


def title(ws, text: str, cols: int, sub: str = ""):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=cols)
    c = ws.cell(1, 1, text + (f" · {sub}" if sub else ""))
    c.font, c.fill, c.alignment = Font(bold=True, size=14, color="FFFFFF"), PatternFill("solid", fgColor=DARK), CENTER
    ws.row_dimensions[1].height = 30


def header(ws, row: int, names: list[str], fill: str = HEAD):
    for i, n in enumerate(names, 1):
        c = ws.cell(row, i, n)
        c.font, c.fill, c.alignment, c.border = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=fill), CENTER, BOX
    ws.row_dimensions[row].height = 32


def cells(ws, row: int, values: list, fill: str | None = None):
    for i, v in enumerate(values, 1):
        c = ws.cell(row, i, v)
        c.border, c.alignment = BOX, WRAP
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
    return row


def link(cell, url: str, text: str | None = None):
    cell.value = text or url
    cell.hyperlink = url
    cell.font = Font(color="1A5FB4", underline="single")


def inner(cell, sheet: str, ref: str, text: str):
    """Перехід на інший аркуш цього ж файлу: атрибут location, а не «#Аркуш!A1» як зовнішня адреса
    (таке Excel відкриває як файл і нікуди не переходить)."""
    cell.value = text
    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{sheet}'!{ref}", display=text, tooltip=f"Перейти: {sheet}")
    cell.font = Font(color="1A5FB4", underline="single")


def widths(ws, w: list[float]):
    for i, x in enumerate(w, 1):
        ws.column_dimensions[get_column_letter(i)].width = x


def sheet_name(d: str) -> str:
    return (DEPTS[d]["s"] if d in DEPTS else d).replace("«", "").replace("»", "")[:28]


# ---------------------------------------------------------------- дані тижня
async def collect(offset: int, week: int | None = None) -> dict:
    ws = week if week is not None else core.week_start(max(0, min(8, offset)))
    we = ws + 7 * DAY
    sheet = await db.one("SELECT * FROM bonuses WHERE week=?", ws)
    c = await bonus.cfg()
    if sheet:
        rows = json.loads(sheet["rows"] or "[]")
        c = {**c, **json.loads(sheet["cfg"] or "{}")}
    else:
        rows = await bonus.calc_rows(ws, c)
    pay = {r["sid"]: r for r in rows}
    staff = await db.all("SELECT * FROM users WHERE status NOT IN ('dismissed','removed') ORDER BY rank DESC, sid")
    staff = [dict(p) for p in staff if p["dept"] not in SKIP]
    acts = await db.all("SELECT * FROM acts WHERE status='ok' AND t>=? AND t<? ORDER BY t", ws, we)
    rv = await review.points_all(ws, we)
    rv_list: dict[int, list] = {}
    for e in sorted(await review.details(ws, we), key=lambda e: e["t"]):
        if e["sid"] in rv:  # лише ті, кому бали справді зараховано (звання від 11)
            rv_list.setdefault(e["sid"], []).append(e)
    pts = await core.coef()
    blocked = {r["sid"] for r in await db.all("SELECT sid FROM discipline WHERE status IN ('active','lifted') AND kind IN ('reprimand','severe') "
                                              "AND issued<? AND expires>?", we, ws)}
    known = {p["sid"] for p in staff}
    for sid in ({a["by_sid"] for a in acts} | set(pay)) - known:  # звільнений чи переведений до куратора після тижня — теж у файлі
        u = await core.user(sid)
        r = pay.get(sid, {})
        if u or r:
            staff.append({**(u or {"sid": sid, "name": r.get("name", f"№{sid}"), "rank": r.get("rank", 1), "status": "removed"}),
                          **({"dept": r["dept"]} if r.get("dept") else {})})
    for p in staff:  # відділ і звання — як у відомості (на момент формування), щоб суми по відділах збігалися з «Совою»
        if p["sid"] in pay and pay[p["sid"]].get("dept"):
            p["dept"] = pay[p["sid"]]["dept"]
    return {"ws": ws, "we": we, "sheet": sheet, "cfg": c, "pay": pay, "staff": staff, "acts": acts, "rv": rv, "rv_list": rv_list, "pts": pts, "blocked": blocked}


def _week(ws: int) -> str:
    a, b = datetime.fromtimestamp(ws / 1000, core.TZ), datetime.fromtimestamp((ws + 6 * DAY) / 1000, core.TZ)
    return f"{a:%d.%m} – {b:%d.%m.%Y}"


# ---------------------------------------------------------------- побудова книги
async def build(offset: int = 1, week: int | None = None) -> tuple[bytes, str]:
    """week — початок тижня (мс) відомості премій; без нього — тиждень за зсувом від поточного."""
    d = await collect(offset, week)
    ws0, c, pay, pts = d["ws"], d["cfg"], d["pay"], d["pts"]
    week = _week(ws0)
    rate = c.get("rate", 0)
    by_person: dict[int, list] = {}
    for a in d["acts"]:
        by_person.setdefault(a["by_sid"], []).append(a)
    people = {p["sid"]: p for p in d["staff"]}
    depts = [x for x in ORDER if any(p["dept"] == x for p in d["staff"])] + \
            sorted({p["dept"] for p in d["staff"]} - set(ORDER))
    head = next((p for p in d["staff"] if p["rank"] == 15), None)

    wb = Workbook()
    summary = wb.active
    summary.title = "Зведена"

    # ---- «Докази»: спершу, щоб знати рядок кожної людини для посилань
    ev = wb.create_sheet("Докази")
    title(ev, f"ДОКАЗИ ВИКОНАНОЇ РОБОТИ · {FACTION} · тиждень {week}", 11 + MAX_SHOTS)
    header(ev, 2, ["Дата", "Співробітник", "Static ID", "Відділ", "Вид роботи", "Кількість", "Балів за 1 дію", "Разом балів",
                   "Відкат / посилання", *[f"Скрін {i}" for i in range(1, MAX_SHOTS + 1)], "Опис", "№ звіту"])
    first_row: dict[int, int] = {}
    r = 3
    order = sorted(people.values(), key=lambda p: (depts.index(p["dept"]) if p["dept"] in depts else 99, -p["rank"], p["sid"]))
    for p in order:
        mine = by_person.get(p["sid"], [])
        extra = d["rv"].get(p["sid"], 0)
        if not mine and not extra:
            continue
        first_row[p["sid"]] = r
        for a in mine:
            q = a["qty"] or 1
            per = pts.get(a["type"], 0)
            files = [f for f in json.loads(a["files"] or "[]") if isinstance(f, str)]
            url = (a["evidence"] or "").strip()
            row = [datetime.fromtimestamp(a["t"] / 1000, core.TZ).replace(tzinfo=None), p["name"], p["sid"], sheet_name(p["dept"]),
                   core.act_name(a), q, per, None, None, *[None] * MAX_SHOTS,
                   " · ".join(x for x in (a.get("subj") or "", a.get("note") or "") if x)[:500], f"ЗВТ-{a['id']:04d}"]
            cells(ev, r, row)
            ev.cell(r, 1).number_format = "DD.MM HH:MM"
            ev.cell(r, 8).value = f"=F{r}*G{r}"
            if url.startswith(("http://", "https://")):
                link(ev.cell(r, 9), url, url[:60])
            for i, fid in enumerate(files[:MAX_SHOTS]):
                link(ev.cell(r, 10 + i), await pub_file_url(fid), f"📎 скрін {i + 1}")
            if len(files) > MAX_SHOTS:
                ev.cell(r, 11 + MAX_SHOTS).value = f"(ще {len(files) - MAX_SHOTS} файли в «Сові») " + (ev.cell(r, 11 + MAX_SHOTS).value or "")
            if not url.startswith(("http://", "https://")) and not files:
                ev.cell(r, 9).value = "⚠ без доказу"
                ev.cell(r, 9).fill = PatternFill("solid", fgColor=RED)
            r += 1
        for e in d["rv_list"].get(p["sid"], []):  # кожен перевірений документ — окремим рядком
            cells(ev, r, [datetime.fromtimestamp(e["t"] / 1000, core.TZ).replace(tzinfo=None), p["name"], p["sid"], sheet_name(p["dept"]),
                          "Перевірка документа (бали керівника)", 1, e["pts"], None, "рішення в ЄІС «Сова»", *[None] * MAX_SHOTS,
                          e["what"], e["no"]], GREY)
            ev.cell(r, 1).number_format = "DD.MM HH:MM"
            ev.cell(r, 8).value = f"=F{r}*G{r}"
            r += 1
    ev.freeze_panes = "C3"
    ev.auto_filter.ref = f"A2:{get_column_letter(11 + MAX_SHOTS)}{max(3, r - 1)}"
    widths(ev, [12, 22, 10, 12, 30, 10, 11, 11, 34, *[13] * MAX_SHOTS, 40, 11])

    # ---- аркуші відділів
    totals: dict[str, tuple[str, int]] = {}
    for dep in depts:
        if dep == "lead":
            continue
        crew = [p for p in order if p["dept"] == dep]
        sh = wb.create_sheet(sheet_name(dep))
        name = sheet_name(dep)
        title(sh, f"ТИЖНЕВИЙ ЗВІТ ПІДРОЗДІЛУ · {DEPTS.get(dep, {}).get('n', dep)}", 11)
        chief = next((p for p in crew if p["rank"] == 12), None) or next((p for p in crew if p["rank"] == 11), None)
        header(sh, 2, ["Фракція", "Підрозділ", "Начальник підрозділу", "Тиждень", "Докази", "", "Ціна 1 балу ($)", "Разом балів",
                       "Без доган (осіб)", "Разом по відділу ($)", ""])
        sh.merge_cells("E2:F2"), sh.merge_cells("J2:K2"), sh.merge_cells("E3:F3"), sh.merge_cells("J3:K3")
        last = 5 + max(1, len(crew))
        cells(sh, 3, [FACTION, name, f"{rank_name(chief['rank'])} {chief['name']}" if chief else "вакантно", week, None, None, rate,
                      f"=SUM(H6:H{last})", f'=COUNTIFS(B6:B{last},"<>",E6:E{last},"Ні")', f"=SUM(J6:J{last})", None])
        inner(sh.cell(3, 5), "Докази", "A2", "аркуш «Докази» (фільтр за відділом)")
        sh.cell(3, 7).number_format = sh.cell(3, 10).number_format = MONEY
        header(sh, 5, ["№", "Ім'я Прізвище", "Static ID", "Звання / Посада", "Активна догана?", "Звіт (докази)", "Що зроблено (коротко)",
                       "Набрано балів", "Ціна 1 балу ($)", "До виплати ($)", "Коментар"])
        for i, p in enumerate(crew, 1):
            row = 5 + i
            mine = by_person.get(p["sid"], [])
            cnt = Counter()
            for a in mine:
                cnt[core.act_name(a)] += a["qty"] or 1
            done = ", ".join(f"{k} ×{v}" if v > 1 else k for k, v in cnt.most_common())
            if d["rv"].get(p["sid"]):
                done += ("; " if done else "") + f"перевірка документів: {d['rv'][p['sid']]} б."
            pr = pay.get(p["sid"], {})
            fresh = sum(pts.get(a["type"], 0) * (a["qty"] or 1) for a in mine) + d["rv"].get(p["sid"], 0)
            points = pr.get("pts", fresh) if d["sheet"] else fresh
            rep = p["sid"] in d["blocked"]
            note = pr.get("note") or ("активна догана (п. 1.2)" if rep else "звільнений" if p["status"] in ("dismissed", "removed") else "")
            if pr and pr.get("amount", 0) < pr.get("pts", 0) * rate and not note:
                note = "обмежено лімітом категорії / фонду"
            if points and p["sid"] not in first_row:
                note = (note + "; " if note else "") + "⚠ бали з відомості, але підтверджених звітів за тиждень немає (анульовано після формування?)"
            if d["sheet"] and fresh != points:
                note = (note + "; " if note else "") + f"зараз {fresh} б. — відомість сформовано раніше, перерахуйте її в «Сові»"
            cells(sh, row, [i, p["name"], p["sid"], rank_name(p["rank"]), "Так" if rep else "Ні", None, done or "—", points, rate,
                            pr.get("amount", 0), note], RED if rep else (GREY if not points else None))
            if p["sid"] in first_row:
                inner(sh.cell(row, 6), "Докази", f"A{first_row[p['sid']]}", "→ докази")
            sh.cell(row, 9).number_format = sh.cell(row, 10).number_format = MONEY
        dv = DataValidation(type="list", formula1='"Ні,Так"', allow_blank=True)
        sh.add_data_validation(dv)
        dv.add(f"E6:E{max(6, last)}")
        sh.freeze_panes = "C6"
        widths(sh, [6, 24, 11, 24, 12, 14, 42, 12, 13, 15, 30])
        totals[dep] = (name, len(crew))

    # ---- «Зведена»
    s = summary
    title(s, "ЗВЕДЕНА ТИЖНЕВА ТАБЛИЦЯ ФРАКЦІЇ", 7, FACTION)
    header(s, 2, ["Фракція", "Лідер фракції", "Тиждень", "Ліміт фонду ($)", "Запрошено всього ($)", "Залишок / Переліміт ($)", "Статус ліміту"])
    n = len(totals)
    lead_rows = [p for p in order if p["dept"] == "lead"]
    lead_from = 6 + n + 3
    lead_to = lead_from + max(1, len(lead_rows)) - 1
    cells(s, 3, [FACTION, f"{rank_name(head['rank'])} {head['name']}" if head else "—", week, c.get("limit", 0),
                 f"=SUM(F6:F{5 + max(1, n)})+SUM(G{lead_from}:G{lead_to})", "=D3-E3", '=IF(D3=0,"ліміт не задано",IF(F3>=0,"✅ У межах","❌ Переліміт"))'])
    sova_total = sum(int(x.get("amount", 0) or 0) for x in pay.values())
    for col in (4, 5, 6):
        s.cell(3, col).number_format = MONEY
    header(s, 5, ["Відділ / Сектор", "Начальник відділу", "Аркуш відділу (Табл. №2)", "Особового складу", "Разом балів",
                  "До виплати по відділу ($)", "Примітка Лідера та Куратора"])
    for i, (dep, (name, cnt)) in enumerate(totals.items()):
        row = 6 + i
        crew = [p for p in order if p["dept"] == dep]
        chief = next((p for p in crew if p["rank"] == 12), None) or next((p for p in crew if p["rank"] == 11), None)
        cells(s, row, [name, f"{rank_name(chief['rank'])} {chief['name']}" if chief else "вакантно", None, cnt, f"='{name}'!H3", f"='{name}'!J3", None])
        inner(s.cell(row, 3), name, "A1", f"→ аркуш «{name}»")
        s.cell(row, 6).number_format = MONEY
    r = 6 + n + 1
    s.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
    s.cell(r, 1, "👑 КЕРІВНИЦТВО (Голова й Заступники): «До виплати» — з відомості «Сови» (входить у «Запрошено всього»); «Сума Куратора» заповнює Куратор").font = Font(bold=True, color=DARK)
    header(s, r + 1, ["Посада", "Ім'я Прізвище", "Static ID", "Звіт за тиждень", "Коротко про роботу", "Бали", "До виплати ($)", "Сума Куратора ($)"], GOLD)
    for i, p in enumerate(lead_rows):
        row = lead_from + i
        mine = by_person.get(p["sid"], [])
        cnt = Counter()
        for a in mine:
            cnt[core.act_name(a)] += a["qty"] or 1
        done = ", ".join(f"{k} ×{v}" if v > 1 else k for k, v in cnt.most_common())
        if d["rv"].get(p["sid"]):
            done += ("; " if done else "") + f"перевірка документів: {d['rv'][p['sid']]} б."
        pr = pay.get(p["sid"], {})
        fresh = sum(pts.get(a["type"], 0) * (a["qty"] or 1) for a in mine) + d["rv"].get(p["sid"], 0)
        cells(s, row, [rank_name(p["rank"]), p["name"], p["sid"], None, done or "—", pr.get("pts", fresh) if d["sheet"] else fresh,
                       pr.get("amount", 0), None])
        if p["sid"] in first_row:
            inner(s.cell(row, 4), "Докази", f"A{first_row[p['sid']]}", "→ докази")
        s.cell(row, 7).number_format = s.cell(row, 8).number_format = MONEY
    chk = lead_to + 2
    cells(s, chk, ["Перевірка", "Разом у «Сові» ($)", sova_total, "Разом у файлі ($)", "=E3", "Різниця ($)", f"=E{chk}-C{chk}",
                   f'=IF(G{chk}=0,"✅ Збігається з «Совою»","❌ Розбіжність — перевірте аркуші")'], GREY)
    for col in (3, 5, 7):
        s.cell(chk, col).number_format = MONEY
    s.cell(chk, 1).font = Font(bold=True)
    note_row = chk + 2
    s.merge_cells(start_row=note_row, start_column=1, end_row=note_row, end_column=8)
    src = f"відомість ВП-{d['sheet']['id']:04d} ({bonus.STATUS.get(d['sheet']['status'], d['sheet']['status'])})" if d["sheet"] else \
        "розрахунок «Сови» (відомість за цей тиждень ще не сформована)"
    s.cell(note_row, 1, f"ℹ️ Суми — {src}: {rate} $ за бал, поріг {c.get('min_pts', 0)} б., активна догана — 0 $. "
                        f"Сформовано ЄІС «Сова» {datetime.now(core.TZ):%d.%m.%Y %H:%M}. Посилання на скріни постійні й відкриваються без входу.").alignment = WRAP
    s.row_dimensions[note_row].height = 45
    s.freeze_panes = "A6"
    widths(s, [20, 28, 26, 18, 34, 22, 28, 24])

    wb.move_sheet("Докази", offset=len(wb.sheetnames) - 1 - wb.sheetnames.index("Докази"))  # порядок: зведена → відділи → докази
    buf = io.BytesIO()
    wb.save(buf)
    a = datetime.fromtimestamp(ws0 / 1000, core.TZ)
    b = datetime.fromtimestamp((ws0 + 6 * DAY) / 1000, core.TZ)
    return buf.getvalue(), f"SBU_zvit_{a:%d.%m}-{b:%d.%m.%Y}.xlsx"
