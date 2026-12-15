from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import os
from typing import Optional

try:
    import holidays as _holidays_lib
    _HAS_HOLIDAYS_LIB = True
except ImportError:
    _HAS_HOLIDAYS_LIB = False


def local_today_date() -> date:
    """Текущая дата в таймзоне приложения (по умолчанию Europe/Moscow)."""
    try:
        import zoneinfo
        return datetime.now(zoneinfo.ZoneInfo(os.environ.get("APP_TIMEZONE", "Europe/Moscow"))).date()
    except Exception:
        return (datetime.now(timezone.utc) + timedelta(hours=3)).date()


def calculate_working_days(
    start: Optional[date],
    end: Optional[date],
    extra_holidays: Optional[set[date]] = None,
    extra_workdays: Optional[set[date]] = None,
) -> int:
    if not start or not end or end < start:
        return 0

    ru_holidays = _get_ru_holidays(start.year, end.year)

    if extra_holidays:
        ru_holidays = ru_holidays | extra_holidays
    workday_overrides: set[date] = extra_workdays or set()

    total_days = (end - start).days + 1
    full_weeks, rem = divmod(total_days, 7)
    count = full_weeks * 5
    start_wd = start.weekday()
    for i in range(rem):
        if (start_wd + i) % 7 < 5:
            count += 1

    for h in ru_holidays:
        if start <= h <= end and h.weekday() < 5 and h not in workday_overrides:
            count -= 1

    if workday_overrides:
        for w in workday_overrides:
            if start <= w <= end and w.weekday() >= 5:
                count += 1

    return count


def compute_work_duration_days(
    open_date: Optional[date],
    close_date: Optional[date],
    hold_days: Optional[int],
    status_value: Optional[str],
    status_changed_at: Optional[date],
    as_of: Optional[date] = None,
) -> Optional[int]:
    """Единый расчёт срока работы вакансии в рабочих днях (совпадает с отображением в таблицах)."""
    if not open_date:
        return None
    today = as_of or local_today_date()
    end = close_date or today
    wd = calculate_working_days(open_date, end) if end >= open_date else 0
    total_hold = hold_days or 0
    if status_value == "Hold" and status_changed_at and status_changed_at <= today:
        total_hold += calculate_working_days(status_changed_at, today)
    return max(0, wd - total_hold)


@lru_cache(maxsize=10)
def _get_ru_holidays(year_from: int, year_to: int) -> frozenset[date]:
    if _HAS_HOLIDAYS_LIB:
        all_dates: set[date] = set()
        for year in range(year_from, year_to + 1):
            ru = _holidays_lib.Russia(years=year)
            all_dates.update(ru.keys())
        return frozenset(all_dates)
    else:
        import logging
        logging.getLogger(__name__).warning(
            "Библиотека `holidays` не установлена. "
            "Используется захардкоженный набор праздников 2026 года. "
            "Установите: pip install holidays"
        )
        return _FALLBACK_RU_HOLIDAYS_2026


_FALLBACK_RU_HOLIDAYS_2026 = frozenset({
    date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 4),
    date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7), date(2026, 1, 8),
    date(2026, 2, 23),
    date(2026, 3, 8),
    date(2026, 5, 1), date(2026, 5, 9),
    date(2026, 6, 12),
    date(2026, 11, 4),
})
