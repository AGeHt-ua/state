"""Ролі Discord-сервера СБУ та правила доступу до кабінету."""
import overrides as ov

SBU_ROLE = 1553695043947077686      # основна роль, обов'язкова для всіх
PRESS_ROLE = 1564014095836119140    # Прес-секретар
CURATOR_ROLE = 1553695044253523997     # Куратор СБУ: прихований нагляд + адмін-панель; на сайті ніде не показується
PROSECUTOR_ROLE = 1566246794214641714  # Генеральний прокурор: не співробітник СБУ, бачить лише кейс-файли на погодженні
SENIOR_ROLE = 1565436596516552704      # Старший склад: бот видає автоматично зі звання SENIOR_FROM і вище, знімає при пониженні / звільненні
SENIOR_FROM = 11                       # 11 Заступник начальника відділу, 12 Начальник відділу, 13 Начальник управління, 14 Заступник Голови, 15 Голова

# Індекс = звання - 1
RANK_ROLES = [
    1553695044169506969,  # 1  Стажер
    1553695044169506970,  # 2  Молодший агент
    1553695044169506975,  # 3  Агент
    1553695044169506976,  # 4  Старший агент
    1553695044169506972,  # 5  Молодший оперуповноважений
    1553695044169506973,  # 6  Оперуповноважений
    1553695044169506974,  # 7  Старший оперуповноважений
    1566139705446109265,  # 8  Інструктор
    1553695044253523988,  # 9  Керівник групи
    1553695044253523989,  # 10 Керівник сектору
    1553695044253523990,  # 11 Заступник начальника відділу
    1553695044253523991,  # 12 Начальник відділу
    1553695044253523992,  # 13 Начальник управління
    1553695044253523995,  # 14 Заступник Голови СБУ
    1553695044253523996,  # 15 Голова СБУ (адміністратор сайту)
]

# (назва, група, мінімальна вислуга в добах для переходу НА це звання; None — наказом Голови)
RANKS = [
    ("Стажер", "jr", None), ("Молодший агент", "jr", 0), ("Агент", "jr", 1),
    ("Старший агент", "op", 2), ("Молодший оперуповноважений", "op", 3), ("Оперуповноважений", "op", 4),
    ("Старший оперуповноважений", "op", 5), ("Інструктор", "mid", None), ("Керівник групи", "mid", None),
    ("Керівник сектору", "mid", None), ("Заступник начальника відділу", "lead", None), ("Начальник відділу", "lead", None),
    ("Начальник управління", "lead", None), ("Заступник Голови СБУ", "lead", None), ("Голова СБУ", "lead", None),
]

DEPTS = {
    "lead":    {"s": "Керівництво", "n": "Керівництво СБУ", "role": None, "color": 0xE2C07F, "channel": "сова-керівництво"},
    "orv":     {"s": "ОРВ", "n": "Оперативно-розшуковий відділ", "role": 1553695044169506967, "color": 0xD9A441, "channel": "сова-орв"},
    "vvb":     {"s": "ВВБ", "n": "Відділ внутрішньої безпеки", "role": 1553695043947077692, "color": 0xD4605A, "channel": "сова-ввб"},
    "atc":     {"s": "АТЦ", "n": "Антитерористичний центр", "role": 1553695043947077690, "color": 0x6F9FD6, "channel": "сова-атц"},
    "alpha":   {"s": "ЦСО «А»", "n": "Центр спеціальних операцій «Альфа»", "role": 1562021631713349632, "color": 0x8FB35F, "channel": "сова-альфа"},
    "deb":     {"s": "ДЕБ", "n": "Департамент економічної безпеки", "role": 1553695044169506968, "color": 0x4FB3A6, "channel": "сова-деб"},
    "vkpp":    {"s": "ВКПП", "n": "Відділ кадрів та підготовки персоналу", "role": 1553695043947077691, "color": 0xE0866B, "channel": "сова-вкпп"},
    "academy": {"s": "Академія", "n": "Академія СБУ", "role": None, "color": 0xA68AD6, "channel": "сова-академія"},
    "press":   {"s": "Прес-служба", "n": "Прес-служба СБУ", "role": None, "color": 0xC98AB8, "channel": "сова-прес"},
    "curator": {"s": "Куратор", "n": "Куратор СБУ", "role": None, "color": 0x7A6FD8, "channel": None},
    "prosecutor": {"s": "Прокуратура", "n": "Офіс Генерального прокурора", "role": None, "color": 0x9AA7B8, "channel": None},
}
OPS_DEPTS = ["orv", "vvb", "atc", "alpha", "deb", "vkpp"]


# Скорочення звань для нікнейму (Discord дозволяє не більше 32 символів)
RANK_SHORT = ["Стажер", "МА", "Агент", "СА", "МО", "Опер", "СО", "Інстр", "КГ", "КС", "ЗНВ", "НВ", "НУ", "ЗГ", "Голова"]


NICK_TPL = "{rank} | {dept} | {name} | {sid}"   # нікнейм у Discord для всіх: НВ | АТЦ | Dominic Castro | 256
OLD_NICK_TPLS = ("{rank} | {name} | {sid}",)    # колишній стандарт — вважаємо незміненим і беремо новий
CALLSIGN_TPL = "{dept} | {callsign} | {sid}"    # більше не застосовується: позивний — лише в «Сові» й на документах
NICK_DEPT = {"lead": ""}                         # керівництво без підрозділу: Звання | Ім'я | Static ID
CALLSIGN_DEPTS = ["atc", "deb", "alpha", "vvb"]


def callsign_depts() -> list[str]:
    return ov.nick.get("depts") or CALLSIGN_DEPTS


def rank_short(rank: int) -> str:
    shorts = ov.nick.get("ranks") or RANK_SHORT
    return shorts[rank - 1] if 1 <= rank <= len(shorts) and shorts[rank - 1] else (RANK_SHORT[rank - 1] if 1 <= rank <= 15 else "СБУ")


def nickname(rank: int, name: str, sid: int, dept: str | None = None, callsign: str | None = None) -> str:
    """Службовий нікнейм у Discord за шаблоном з адмін-панелі: звання | підрозділ | ім'я | Static ID.
    Без підрозділу (керівництво, невідомий відділ) — без цієї частини: звання | ім'я | Static ID.
    Позивний у нікнейм не потрапляє — він лише в «Сові» й на документах (параметр callsign лишено для сумісності).
    Discord дозволяє 32 символи: довге ім'я скорочується до «І. Прізвище»."""
    tpl = ov.nick.get("tpl") or NICK_TPL
    if tpl in OLD_NICK_TPLS or "{callsign}" in tpl:
        tpl = NICK_TPL
    d = NICK_DEPT[dept] if dept in NICK_DEPT else DEPTS.get(dept or "", {}).get("s", "")
    if not d:  # немає підрозділу — частину {dept} прибираємо разом із роздільником, без «СБУ»
        for part in ("{dept} | ", " | {dept}", "{dept}"):
            tpl = tpl.replace(part, "")
    fill = lambda n: tpl.replace("{rank}", rank_short(rank)).replace("{name}", n).replace("{sid}", str(sid)).replace("{dept}", d)
    # скорочуємо лише ім'я — звання, позивний і Static ID лишаються цілими: «Ім'я Прізвище» → «І. Прізвище» → «Прізвище» → обрізане прізвище
    parts = name.split()
    variants = [name] + ([f"{parts[0][0]}. {' '.join(parts[1:])}", " ".join(parts[1:])] if len(parts) >= 2 else [])
    for v in variants:
        nick = fill(v)
        if len(nick) <= 32:
            return nick
    last = variants[-1]
    while last and len(fill(last)) > 32:
        last = last[:-1]
    return fill(last.rstrip())[:32]


def rank_name(rank: int) -> str:
    return RANKS[rank - 1][0] if 1 <= rank <= len(RANKS) else "—"


def resolve(role_ids: set[int]) -> dict:
    """Визначає доступ за ролями учасника. Повертає ok, why, rank, dept, multi."""
    if SBU_ROLE not in role_ids:
        if CURATOR_ROLE in role_ids:
            return {"ok": True, "rank": 0, "dept": "curator", "multi": False}
        if PROSECUTOR_ROLE in role_ids:
            return {"ok": True, "rank": 0, "dept": "prosecutor", "multi": False}
        return {"ok": False, "why": "Немає основної ролі СБУ"}
    rank = 0
    for i, rid in enumerate(RANK_ROLES):
        if rid in role_ids:
            rank = max(rank, i + 1)
    if not rank:
        return {"ok": False, "why": "Немає ролі звання СБУ"}
    depts = [k for k in OPS_DEPTS if DEPTS[k]["role"] in role_ids]
    if rank >= 13:
        return {"ok": True, "rank": rank, "dept": "lead", "multi": False}
    if depts:
        return {"ok": True, "rank": rank, "dept": depts[0], "multi": len(depts) > 1}
    if rank <= 4:  # Академія: новобранці (1–3) і випускники — старші агенти (4) до розподілу в підрозділ
        return {"ok": True, "rank": rank, "dept": "academy", "multi": False}
    if PRESS_ROLE in role_ids:  # прес-служба позаштатна; основним підрозділом стає лише коли іншого немає
        return {"ok": True, "rank": rank, "dept": "press", "multi": False}
    return {"ok": False, "why": "Немає ролі відділу (ОРВ, ВВБ, АТЦ, ЦСО «А», ДЕБ або ВКПП)"}


def roles_for(rank: int, dept: str) -> set[int]:
    """Набір ролей СБУ, які мають бути в співробітника за карткою."""
    out = {SBU_ROLE, RANK_ROLES[rank - 1]}
    if DEPTS.get(dept, {}).get("role"):
        out.add(DEPTS[dept]["role"])
    if dept == "press":
        out.add(PRESS_ROLE)
    if rank >= SENIOR_FROM:
        out.add(SENIOR_ROLE)
    return out


ALL_SBU_ROLES = {SBU_ROLE, PRESS_ROLE, SENIOR_ROLE, *RANK_ROLES, *(d["role"] for d in DEPTS.values() if d["role"])}
