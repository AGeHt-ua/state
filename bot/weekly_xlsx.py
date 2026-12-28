"""Тижневий звіт СБУ в Excel для Голови й Заступників: один файл замість трьох шаблонів NG.

  • «Зведена» (шаблон 3): фонд, ліміт, відділи з балами й сумами, керівництво;
  • аркуш кожного відділу (шаблон 2): склад, догани, що зроблено, бали, до виплати;
  • «Докази» (шаблон 1, один на всіх): кожен підтверджений звіт тижня з публічними посиланнями на докази.

Суми — з відомості премій за тиждень (якщо сформована), інакше за тими ж правилами (bonus.calc_rows).
Докази — лише загальнодоступні посилання: відкат, який вписав співробітник, і підписані посилання
на скріни зі сховища «Сови» (pub_file_url, діють PUBLIC_DAYS) — без входу в Discord чи на сайт."""
import hashlib
import hmac
import io
import json
import secrets
from urllib.parse import quote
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
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink

FACTION = "СБУ"
ORDER = ["lead", *OPS_DEPTS, "academy", "press"]
SKIP = ("curator", "prosecutor")
MAX_SHOTS = 3   # колонок «Скрін N» в аркуші доказів; решта — рядком «ще N»


def can_export(u: dict) -> bool:
    return u["rank"] >= 14 and not u.get("curator_ro")


# ---------------------------------------------------------------- публічні посилання на файли
PUBLIC_DAYS = 90   # скільки днів після завантаження файлу посилання відкривається без входу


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


# ---------------------------------------------------------------- оформлення (палітра сайту «Сови»)
GOLD, GOLD2, DARK, HEAD, INK = "C9A05A", "E2C07F", "0E131B", "18212F", "1F2A3A"
GREY, RED, GREEN, ZEBRA, MUTED = "EEF1F5", "F8DEDC", "DFF0E3", "FAF8F3", "8C96A5"
FONT = "Calibri"
THIN = Side(style="thin", color="D5DBE3")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_BOX = Border(left=Side(style="thin", color="2F3D52"), right=Side(style="thin", color="2F3D52"),
                  top=Side(style="thin", color="2F3D52"), bottom=Side(style="medium", color=GOLD))
WRAP = Alignment(wrap_text=True, vertical="center")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
RIGHT = Alignment(horizontal="right", vertical="center")
MONEY = '#,##0 "$";-#,##0 "$";"—"'
LINK = Font(name=FONT, size=10, color="1A5FB4", underline="single")


def title(ws, text: str, cols: int, sub: str = ""):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=cols)
    c = ws.cell(1, 1, "🦉  " + text + (f" · {sub}" if sub else "") + "  ·  ЄІС «СОВА»")
    c.font, c.fill, c.alignment = Font(name=FONT, bold=True, size=15, color=GOLD2), PatternFill("solid", fgColor=DARK), CENTER
    for i in range(1, cols + 1):
        ws.cell(1, i).fill = PatternFill("solid", fgColor=DARK)
        ws.cell(1, i).border = Border(bottom=Side(style="thick", color=GOLD))
    ws.row_dimensions[1].height = 38


def header(ws, row: int, names: list[str], fill: str = HEAD):
    ink = DARK if fill == GOLD else GOLD2
    for i, n in enumerate(names, 1):
        c = ws.cell(row, i, n)
        c.font = Font(name=FONT, bold=True, size=10, color=ink)
        c.fill, c.alignment, c.border = PatternFill("solid", fgColor=fill), CENTER, HEAD_BOX
    ws.row_dimensions[row].height = 34


class F(str):
    """Справжня формула. Будь-який інший текст, що починається з «=», пишеться як текст (захист від формул в іменах і описах)."""


def clean(v):
    """Текст від користувачів: без керуючих символів (через них файл не відкриється) і не довший за межу клітинки Excel."""
    if isinstance(v, str) and not isinstance(v, F):
        v = ILLEGAL_CHARACTERS_RE.sub("", v)[:32000]
    return v


def put(ws, row: int, col: int, v):
    c = ws.cell(row, col, clean(v))
    if isinstance(v, str) and not isinstance(v, F) and c.data_type == "f":
        c.data_type = "s"
    return c


def cells(ws, row: int, values: list, fill: str | None = None):
    for i, v in enumerate(values, 1):
        c = put(ws, row, i, v)
        c.border, c.font = BOX, Font(name=FONT, size=10, color=INK)
        c.alignment = RIGHT if isinstance(v, (int, float)) and not isinstance(v, bool) else WRAP
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
    return row


# кнопки: клітинка з кольоровим тлом, білим жирним написом і білою рамкою-відступом (вигляд кнопки)
BTN = {"video": "1A5FB4", "shot": "2E8B7A", "go": GOLD, "sheet": "2F3D52"}
BTN_EDGE = Side(style="medium", color="FFFFFF")


def button(cell, kind: str, text: str):
    cell.value = text
    cell.fill = PatternFill("solid", fgColor=BTN[kind])
    cell.font = Font(name=FONT, bold=True, size=10, color=DARK if kind == "go" else "FFFFFF")
    cell.alignment = CENTER
    cell.border = Border(left=BTN_EDGE, right=BTN_EDGE, top=BTN_EDGE, bottom=BTN_EDGE)


def link(cell, url: str, text: str | None = None, kind: str | None = None):
    """Зовнішнє посилання; з kind — у вигляді кнопки, повна адреса видна в підказці."""
    url = quote(ILLEGAL_CHARACTERS_RE.sub("", url.strip()), safe=":/?#[]@!$&'()*+,;=%~-._")
    if len(url) > 2000:  # довші посилання Excel не приймає і вважає файл пошкодженим
        cell.value = "🔗 задовге посилання — див. звіт у «Сові»"
        cell.font = Font(name=FONT, size=9, color=MUTED)
        return
    if kind:
        button(cell, kind, text or url)
        cell.hyperlink = Hyperlink(ref=cell.coordinate, target=url, tooltip=url[:250])
        return
    cell.value = text or url
    cell.hyperlink = url
    cell.font = LINK


def inner(cell, sheet: str, ref: str, text: str):
    """Перехід на інший аркуш цього ж файлу: атрибут location, а не «#Аркуш!A1» як зовнішня адреса
    (таке Excel відкриває як файл і нікуди не переходить)."""
    button(cell, "sheet" if sheet != "Докази" else "go", text)
    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{sheet}'!{ref}", display=text, tooltip=f"Перейти: {sheet}")


def widths(ws, w: list[float]):
    for i, x in enumerate(w, 1):
        ws.column_dimensions[get_column_letter(i)].width = x


def polish(wb, tab_colors: dict[str, str], body_from: dict[str, int]):
    """Лише вигляд, без зміни структури: смуги рядків, кольори аркушів, підсвітка сум і статусів, друк."""
    from openpyxl.formatting.rule import CellIsRule, FormulaRule
    from openpyxl.worksheet.properties import PageSetupProperties
    wb.properties.title, wb.properties.creator = "Тижневий звіт СБУ", "ЄІС «Сова»"
    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
        ws.sheet_view.zoomScale = 100
        if ws.title in tab_colors:
            ws.sheet_properties.tabColor = tab_colors[ws.title]
        start = body_from.get(ws.title)
        if start:
            for r in range(start, ws.max_row + 1):
                ws.row_dimensions[r].height = ws.row_dimensions[r].height or None
                if (r - start) % 2:
                    for c in ws[r]:
                        if c.fill is None or c.fill.fgColor is None or c.fill.fill_type is None:
                            c.fill = PatternFill("solid", fgColor=ZEBRA)
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.print_options.horizontalCentered = True
        ws.page_margins.left = ws.page_margins.right = 0.4
        ws.oddFooter.left.text, ws.oddFooter.right.text = "ЄІС «Сова» · СБУ", "Аркуш &P з &N"
        ws.oddFooter.left.size = ws.oddFooter.right.size = 8
    ok_fill, bad_fill = PatternFill("solid", fgColor=GREEN), PatternFill("solid", fgColor=RED)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                if isinstance(v, str) and v.startswith("=IF(") and ("✅" in v or "❌" in v):
                    ws.conditional_formatting.add(c.coordinate, FormulaRule(formula=[f'LEFT({c.coordinate},1)="✅"'], fill=ok_fill,
                                                                             font=Font(bold=True, color="2E7D4F")))
                    ws.conditional_formatting.add(c.coordinate, FormulaRule(formula=[f'LEFT({c.coordinate},1)="❌"'], fill=bad_fill,
                                                                             font=Font(bold=True, color="B03A33")))
                    c.alignment = CENTER


def bars(ws, rng: str):
    """Смужка-прогрес у клітинці (видно в Excel; Google Таблиці показують лише число)."""
    from openpyxl.formatting.rule import DataBarRule
    ws.conditional_formatting.add(rng, DataBarRule(start_type="num", start_value=0, end_type="max", color=GOLD2, showValue=True))


def dashboard(s, totals: dict, lasts: dict, lead_from: int, lead_to: int, tops: list, depts: list):
    """Права панель «Зведеної» (колонки J–N): картки показників, топ-5 тижня, діаграми. Таблиці зліва не змінюються."""
    from openpyxl.chart import BarChart, PieChart, Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.chart.series import DataPoint
    names = [v[0] for v in totals.values()]
    paid = "+".join([f"COUNTIF('{nm}'!J6:J{lasts[d]},\">0\")" for d, (nm, _) in totals.items()] + [f'COUNTIF(G{lead_from}:G{lead_to},">0")'])
    reps = "+".join([f"COUNTIF('{nm}'!E6:E{lasts[d]},\"Так\")" for d, (nm, _) in totals.items()]) or "0"
    cards = [("💰 Фонд", "=D3", True), ("📤 Запрошено", "=E3", True), ("📊 Залишок", "=F3", True),
             ("👥 З виплатою, осіб", "=" + paid, False), ("⚠ Активних доган", "=" + reps, False)]
    for i, (label, f, money) in enumerate(cards):
        col = 10 + i
        h = s.cell(2, col, label)
        h.font, h.fill, h.alignment = Font(name=FONT, bold=True, size=9, color=MUTED), PatternFill("solid", fgColor=DARK), CENTER
        h.border = Border(top=Side(style="thick", color=GOLD), left=Side(style="thin", color=DARK), right=Side(style="thin", color=DARK))
        v = s.cell(3, col, f)
        v.font, v.fill, v.alignment = Font(name=FONT, bold=True, size=16, color=GOLD2), PatternFill("solid", fgColor=DARK), CENTER
        v.border = Border(bottom=Side(style="thin", color=DARK), left=Side(style="thin", color=DARK), right=Side(style="thin", color=DARK))
        v.number_format = MONEY if money else "0"
    s.merge_cells("J4:N4")
    # топ-5
    for j, nm in enumerate(["🏆 Топ тижня", "Співробітник", "Відділ", "Бали", "До виплати ($)"]):
        c = s.cell(5, 10 + j, nm)
        c.font = Font(name=FONT, bold=True, size=10, color=GOLD2)
        c.fill, c.alignment, c.border = PatternFill("solid", fgColor=HEAD), CENTER, HEAD_BOX
    for i in range(5):
        row = 6 + i
        t = tops[i] if i < len(tops) else None
        medal = ["🥇", "🥈", "🥉", "4", "5"][i]
        vals = [medal, t[2], t[3], t[0], t[1]] if t else [medal, "—", "", None, None]
        for j, v in enumerate(vals):
            c = put(s, row, 10 + j, v)
            c.border, c.font = BOX, Font(name=FONT, size=10, color=INK, bold=j in (1, 4))
            c.alignment = CENTER if j in (0, 2, 3) else (RIGHT if j == 4 else WRAP)
            c.fill = PatternFill("solid", fgColor="FBF4E6" if i < 3 else "FFFFFF")
        s.cell(row, 14).number_format = MONEY
    # діаграми
    n = len(names)
    if n:
        data = Reference(s, min_col=6, min_row=5, max_row=5 + n)
        cats = Reference(s, min_col=1, min_row=6, max_row=5 + n)
        bar = BarChart()
        bar.type, bar.style, bar.title = "bar", 10, "До виплати по відділах, $"
        bar.add_data(data, titles_from_data=True)
        bar.set_categories(cats)
        bar.legend = None
        bar.y_axis.numFmt = '#,##0'
        bar.y_axis.majorGridlines = None
        ser = bar.series[0]
        ser.graphicalProperties.solidFill = GOLD
        ser.graphicalProperties.line.solidFill = GOLD
        ser.dLbls = DataLabelList()
        ser.dLbls.showVal = True
        bar.width, bar.height = 17, max(6, 1.1 * n + 2)
        s.add_chart(bar, "J13")
        pie = PieChart()
        pie.title = "Частка фонду"
        pie.add_data(data, titles_from_data=True)
        pie.set_categories(cats)
        ps = pie.series[0]
        for i, d in enumerate(list(totals)[:n]):
            if d in DEPTS:
                pt = DataPoint(idx=i)
                pt.graphicalProperties.solidFill = f"{DEPTS[d]['color']:06X}"
                ps.dPt.append(pt)
        ps.dLbls = DataLabelList()
        ps.dLbls.showPercent = True
        pie.width, pie.height = 17, 8
        s.add_chart(pie, f"J{13 + int(max(6, 1.1 * n + 2) * 2) + 2}")


def money_col(ws, col: str, first: int, last: int):
    """«До виплати»: ненульові — жирним зеленим, нулі — сірим «—»."""
    from openpyxl.formatting.rule import CellIsRule
    rng = f"{col}{first}:{col}{max(first, last)}"
    ws.conditional_formatting.add(rng, CellIsRule(operator="greaterThan", formula=["0"], font=Font(bold=True, color="2E7D4F")))
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=["0"], font=Font(color=MUTED)))


def total_cell(c, big: bool = True):
    c.font = Font(name=FONT, bold=True, size=12 if big else 10, color=DARK)
    c.fill = PatternFill("solid", fgColor="F4EAD7")
    c.alignment = Alignment(horizontal="right", vertical="center")


DOC_PATHS = {"ЗВТ": "act", "РАП": "rap", "КФ": "cases", "АНК": "hr"}  # як на сайті (app.js DOC_PATHS)


def doc_link(cell, no: str):
    """Номер документа — посилання на нього в «Сові» (відкривається після входу)."""
    pre, _, num = no.partition("-")
    if pre not in DOC_PATHS or not num.isdigit():
        return
    path = DOC_PATHS[pre] if pre == "АНК" else f"{DOC_PATHS[pre]}/{int(num)}"
    cell.value = f"{no} ↗"
    cell.hyperlink = Hyperlink(ref=cell.coordinate, target=f"{config.SITE_URL.rstrip('/')}/#/{path}", tooltip=f"Відкрити {no} в ЄІС «Сова»")
    cell.font = LINK


def hint(cell, text: str):
    """Підказка при наведенні на заголовок."""
    from openpyxl.comments import Comment
    cm = Comment(text, "ЄІС «Сова»")
    cm.width, cm.height = 320, 110
    cell.comment = cm


def back(ws, cell_ref: str, merge: str | None = None):
    if merge:
        ws.merge_cells(merge)
    c = ws[cell_ref]
    button(c, "sheet", "⬅  До зведеної")
    c.hyperlink = Hyperlink(ref=c.coordinate, location="'Зведена'!A1", display=c.value, tooltip="Повернутися на «Зведену»")


def sheet_name(d: str | None) -> str:
    n = DEPTS[d]["s"] if d in DEPTS else (d or "Без відділу")
    n = "".join(ch for ch in str(n) if ch not in "[]:*?/\\'«»").strip()[:28]
    return n if n and n not in ("Зведена", "Докази") else f"Відділ {n}".strip()[:28]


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
            staff.append({**(u or {"sid": sid, "name": r.get("name", f"№{sid}"), "rank": r.get("rank", 1), "status": "removed", "dept": None}),
                          **({"dept": r["dept"]} if r.get("dept") else {})})
    for p in staff:
        p["dept"] = p.get("dept") or "lead" if (p.get("rank") or 0) >= 14 else p.get("dept") or "—"
        p["rank"] = int(p.get("rank") or 1)
        p["name"] = p.get("name") or f"№{p['sid']}"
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
    title(ev, f"ДОКАЗИ ВИКОНАНОЇ РОБОТИ · {FACTION} · тиждень {week}", 10 + MAX_SHOTS)
    back(ev, f"{get_column_letter(11 + MAX_SHOTS)}1")
    header(ev, 2, ["Дата", "Співробітник", "Static ID", "Відділ", "Вид роботи", "Кількість", "Балів за 1 дію", "Разом балів",
                   "Відкат / посилання", *[f"Скрін {i}" for i in range(1, MAX_SHOTS + 1)], "Опис", "№ звіту"])
    hint(ev["G2"], "Скільки балів дає одна така дія за поточним прейскурантом «Сови».")
    hint(ev["H2"], "Кількість × бали за 1 дію. Сіре тло — бали керівника за перевірку документів (1 б. за рішення, 2 б. за кейс-файл).")
    hint(ev["I2"], f"Кнопки відкривають відкат і скріни без входу в Discord чи «Сову» (посилання діють {PUBLIC_DAYS} днів).")
    hint(ev[f"{get_column_letter(11 + MAX_SHOTS)}2"], "Номер документа. Натисніть — відкриється в ЄІС «Сова» (потрібен вхід).")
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
            try:
                files = [f for f in json.loads(a["files"] or "[]") if isinstance(f, str)]
            except (ValueError, TypeError):
                files = []
            url = (a["evidence"] or "").strip()
            row = [datetime.fromtimestamp(a["t"] / 1000, core.TZ).replace(tzinfo=None), p["name"], p["sid"], sheet_name(p["dept"]),
                   core.act_name(a), q, per, None, None, *[None] * MAX_SHOTS,
                   " · ".join(x for x in (a.get("subj") or "", a.get("note") or "") if x)[:500], f"ЗВТ-{a['id']:04d}"]
            cells(ev, r, row)
            doc_link(ev.cell(r, 11 + MAX_SHOTS), f"ЗВТ-{a['id']:04d}")
            ev.cell(r, 1).number_format = "DD.MM HH:MM"
            ev.cell(r, 8).value = f"=F{r}*G{r}"
            if url.startswith(("http://", "https://")):
                video = any(h in url for h in ("youtu", "twitch", "streamable", "medal.tv", "rutube", "vk.com/video", "drive.google"))
                link(ev.cell(r, 9), url, "▶  Відкат" if video else "🔗  Посилання", "video")
            for i, fid in enumerate(files[:MAX_SHOTS]):
                link(ev.cell(r, 10 + i), await pub_file_url(fid), f"🖼  Скрін {i + 1}", "shot")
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
            doc_link(ev.cell(r, 11 + MAX_SHOTS), e["no"])
            ev.cell(r, 1).number_format = "DD.MM HH:MM"
            ev.cell(r, 8).value = f"=F{r}*G{r}"
            r += 1
    ev.freeze_panes = "C3"
    ev.auto_filter.ref = f"A2:{get_column_letter(11 + MAX_SHOTS)}{max(3, r - 1)}"
    widths(ev, [12, 22, 10, 12, 30, 10, 11, 11, 17, *[14] * MAX_SHOTS, 40, 11])

    # ---- аркуші відділів
    totals: dict[str, tuple[str, int]] = {}
    lasts: dict[str, int] = {}
    tops: list[tuple] = []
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
                      F(f"=SUM(H6:H{last})"), F(f'=COUNTIFS(B6:B{last},"<>",E6:E{last},"Ні")'), F(f"=SUM(J6:J{last})"), None])
        inner(sh.cell(3, 5), "Докази", "A2", "📂  Усі докази відділу")
        sh.cell(3, 7).number_format = sh.cell(3, 10).number_format = MONEY
        for col in (7, 8, 9, 10):
            total_cell(sh.cell(3, col), col in (8, 10))
        sh.row_dimensions[3].height = 36
        back(sh, "A4", "A4:B4")
        sh.row_dimensions[4].height = 24
        header(sh, 5, ["№", "Ім'я Прізвище", "Static ID", "Звання / Посада", "Активна догана?", "Звіт (докази)", "Що зроблено (коротко)",
                       "Набрано балів", "Ціна 1 балу ($)", "До виплати ($)", "Коментар"])
        hint(sh["E5"], "«Так» — активна догана чи сувора догана протягом тижня: премія 0 $ (п. 1.2). Можна змінити зі списку.")
        hint(sh["F5"], "Кнопка веде до рядків цієї людини на аркуші «Докази»: відкати, скріни, номери звітів.")
        hint(sh["H5"], "Сума балів за підтверджені звіти тижня + бали керівника за перевірку документів (від Заступника начальника відділу).")
        hint(sh["I5"], f"Ціна одного балу за налаштуваннями відомості: {rate} $. Однакова для всіх — це не виплата.")
        hint(sh["J5"], "Сума з відомості премій «Сови»: бали × ціна балу, з урахуванням порогу, ліміту категорії та фонду. Активна догана — 0 $.")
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
                inner(sh.cell(row, 6), "Докази", f"A{first_row[p['sid']]}", "📎  Докази")
            sh.cell(row, 9).number_format = sh.cell(row, 10).number_format = MONEY
            if points:
                tops.append((points, pr.get("amount", 0), p["name"], name))
        money_col(sh, "J", 6, last)
        bars(sh, f"H6:H{last}")
        sh.auto_filter.ref = f"A5:K{last}"
        for rr in range(6, last + 1):
            sh.cell(rr, 1).alignment = sh.cell(rr, 5).alignment = sh.cell(rr, 6).alignment = CENTER
            sh.cell(rr, 8).alignment = CENTER
            sh.cell(rr, 8).font = Font(name=FONT, bold=True, size=10, color=INK)
            if sh.cell(rr, 5).value == "Так":
                sh.cell(rr, 5).font = Font(name=FONT, bold=True, size=10, color="B03A33")
        dv = DataValidation(type="list", formula1='"Ні,Так"', allow_blank=True)
        sh.add_data_validation(dv)
        dv.add(f"E6:E{max(6, last)}")
        sh.freeze_panes = "C6"
        widths(sh, [6, 24, 11, 24, 12, 14, 42, 12, 13, 15, 30])
        totals[dep] = (name, len(crew))
        lasts[dep] = last

    # ---- «Зведена»
    s = summary
    title(s, "ЗВЕДЕНА ТИЖНЕВА ТАБЛИЦЯ ФРАКЦІЇ", 14, FACTION)
    header(s, 2, ["Фракція", "Лідер фракції", "Тиждень", "Ліміт фонду ($)", "Запрошено всього ($)", "Залишок / Переліміт ($)", "Статус ліміту"])
    n = len(totals)
    lead_rows = [p for p in order if p["dept"] == "lead"]
    lead_from = 6 + n + 3
    lead_to = lead_from + max(1, len(lead_rows)) - 1
    cells(s, 3, [FACTION, f"{rank_name(head['rank'])} {head['name']}" if head else "—", week, c.get("limit", 0),
                 F(f"=SUM(F6:F{5 + max(1, n)})+SUM(G{lead_from}:G{lead_to})"), F("=D3-E3"), F('=IF(D3=0,"ліміт не задано",IF(F3>=0,"✅ У межах","❌ Переліміт"))')])
    sova_total = sum(int(x.get("amount", 0) or 0) for x in pay.values())
    for col in (4, 5, 6):
        s.cell(3, col).number_format = MONEY
        total_cell(s.cell(3, col))
    s.row_dimensions[3].height = 36
    header(s, 5, ["Відділ / Сектор", "Начальник відділу", "Аркуш відділу (Табл. №2)", "Особового складу", "Разом балів",
                  "До виплати по відділу ($)", "Примітка Лідера та Куратора"])
    for i, (dep, (name, cnt)) in enumerate(totals.items()):
        row = 6 + i
        crew = [p for p in order if p["dept"] == dep]
        chief = next((p for p in crew if p["rank"] == 12), None) or next((p for p in crew if p["rank"] == 11), None)
        cells(s, row, [name, f"{rank_name(chief['rank'])} {chief['name']}" if chief else "вакантно", None, cnt, F(f"='{name}'!H3"), F(f"='{name}'!J3"), None])
        inner(s.cell(row, 3), name, "A1", f"📋  Відкрити {name}")
        s.cell(row, 6).number_format = MONEY
        s.cell(row, 4).alignment = s.cell(row, 5).alignment = CENTER
        s.cell(row, 1).font = Font(name=FONT, bold=True, size=10, color=INK)
    money_col(s, "F", 6, 5 + max(1, n))
    r = 6 + n + 1
    s.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
    s.cell(r, 1).fill = PatternFill("solid", fgColor="F4EAD7")
    s.row_dimensions[r].height = 24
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
            inner(s.cell(row, 4), "Докази", f"A{first_row[p['sid']]}", "📎  Докази")
        s.cell(row, 7).number_format = s.cell(row, 8).number_format = MONEY
    chk = lead_to + 2
    cells(s, chk, ["Перевірка", "Разом у «Сові» ($)", sova_total, "Разом у файлі ($)", F("=E3"), "Різниця ($)", F(f"=E{chk}-C{chk}"),
                   F(f'=IF(G{chk}=0,"✅ Збігається з «Совою»","❌ Розбіжність — перевірте аркуші")')], GREY)
    for col in (3, 5, 7):
        s.cell(chk, col).number_format = MONEY
    s.cell(chk, 1).font = Font(name=FONT, bold=True, size=10, color=INK)
    for col in (3, 5, 7):
        total_cell(s.cell(chk, col), False)
    s.row_dimensions[chk].height = 28
    note_row = chk + 2
    s.merge_cells(start_row=note_row, start_column=1, end_row=note_row, end_column=8)
    src = f"відомість ВП-{d['sheet']['id']:04d} ({bonus.STATUS.get(d['sheet']['status'], d['sheet']['status'])})" if d["sheet"] else \
        "розрахунок «Сови» (відомість за цей тиждень ще не сформована)"
    s.cell(note_row, 1, f"ℹ️ Суми — {src}: {rate} $ за бал, поріг {c.get('min_pts', 0)} б., активна догана — 0 $. "
                        f"Сформовано ЄІС «Сова» {datetime.now(core.TZ):%d.%m.%Y %H:%M}. Посилання на скріни відкриваються без входу {PUBLIC_DAYS} днів після завантаження.").alignment = WRAP
    s.row_dimensions[note_row].height = 45
    s.cell(note_row, 1).font = Font(name=FONT, italic=True, size=9, color=MUTED)
    hint(s["E2"], "Сума «До виплати» всіх відділів + керівництва з відомості премій «Сови».")
    hint(s["F2"], "Ліміт фонду мінус запрошено. Від'ємне — переліміт.")
    hint(s["E5"], "Сума балів відділу: звіти тижня + бали керівників за перевірку документів.")
    hint(s["F5"], "Сума «До виплати» з аркуша відділу.")
    hint(s[f"A{chk}"], "Звірка: загальна сума у файлі має дорівнювати сумі відомості в «Сові». Якщо ❌ — хтось змінив цифри вручну.")
    s.freeze_panes = "A6"
    widths(s, [20, 28, 26, 18, 34, 22, 28, 24, 3, 17, 24, 17, 17, 17])
    dashboard(s, totals, lasts, lead_from, lead_to, sorted(tops, key=lambda t: (-t[0], -t[1]))[:5], depts)

    for rr in range(3, ev.max_row + 1):
        for col in (3, 6, 7, 8):
            ev.cell(rr, col).alignment = CENTER
        ev.cell(rr, 8).font = Font(name=FONT, bold=True, size=10, color=INK)
    tabs = {"Зведена": GOLD, "Докази": "6F9FD6"}
    for dep in depts:
        if dep in DEPTS:
            tabs[sheet_name(dep)] = f"{DEPTS[dep]['color']:06X}"
    polish(wb, tabs, {**{sheet_name(dep): 6 for dep in depts if dep != "lead"}, "Докази": 3})
    from openpyxl.workbook.properties import CalcProperties
    wb.calculation = CalcProperties(fullCalcOnLoad=True)  # формули й діаграми перераховуються одразу при відкритті
    wb.move_sheet("Докази", offset=len(wb.sheetnames) - 1 - wb.sheetnames.index("Докази"))  # порядок: зведена → відділи → докази
    buf = io.BytesIO()
    wb.save(buf)
    a = datetime.fromtimestamp(ws0 / 1000, core.TZ)
    b = datetime.fromtimestamp((ws0 + 6 * DAY) / 1000, core.TZ)
    return buf.getvalue(), f"SBU_zvit_{a:%d.%m}-{b:%d.%m.%Y}.xlsx"
