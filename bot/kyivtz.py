"""Київський час для всього бота.

Спершу пробуємо системну базу поясів (zoneinfo / пакет tzdata). Якщо її немає на хостингу —
не падаємо в UTC (це давало зсув на 2–3 год і звіти потрапляли не в той день/тиждень),
а рахуємо Київ самі: UTC+2 взимку, UTC+3 з останньої неділі березня до останньої неділі
жовтня (перехід о 01:00 UTC).
"""
from datetime import datetime, timedelta, timezone, tzinfo

_ZERO, _HOUR = timedelta(0), timedelta(hours=1)


def _last_sunday(year: int, month: int) -> datetime:
    d = datetime(year, month + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() + 1) % 7)


class _Kyiv(tzinfo):
    """Europe/Kyiv без tzdata (правила ЄС, чинні в Україні)."""

    def _dst_utc(self, year: int):
        return _last_sunday(year, 3).replace(hour=1), _last_sunday(year, 10).replace(hour=1)

    def utcoffset(self, dt):
        return timedelta(hours=2) + self.dst(dt)

    def dst(self, dt):
        if dt is None:
            return _ZERO
        start, end = self._dst_utc(dt.year)
        start_wall, end_wall = start + timedelta(hours=2), end + timedelta(hours=3)  # 03:00 березня / 04:00 жовтня
        w = dt.replace(tzinfo=None)
        if start_wall <= w < end_wall - _HOUR:
            return _HOUR
        if end_wall - _HOUR <= w < end_wall:  # година, що повторюється в жовтні
            return _ZERO if dt.fold else _HOUR
        return _ZERO

    def fromutc(self, dt):
        naive = dt.replace(tzinfo=None)
        start, end = self._dst_utc(naive.year)
        if start <= naive < end:
            local = naive + timedelta(hours=3)
            fold = 0
        else:
            local = naive + timedelta(hours=2)
            fold = 1 if end <= naive < end + _HOUR else 0
        return local.replace(tzinfo=self, fold=fold)

    def tzname(self, dt):
        return "EEST" if self.dst(dt) else "EET"

    def __repr__(self):
        return "Europe/Kyiv(builtin)"


try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Kyiv")
except Exception:
    TZ = _Kyiv()


def now() -> datetime:
    return datetime.now(TZ)


def day_start(ms: int | None = None, back: int = 0) -> int:
    """Мітка (мс) київської опівночі дня, що містить ms, мінус back днів."""
    d = datetime.fromtimestamp(ms / 1000, TZ) if ms is not None else datetime.now(TZ)
    day = d.date() - timedelta(days=back)
    return int(datetime(day.year, day.month, day.day, tzinfo=TZ).timestamp() * 1000)
