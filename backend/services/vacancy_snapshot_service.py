from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    Dictionary,
    DictionaryType,
    User,
    Vacancy,
    VacancyHistory,
    WeeklyReport,
)
from services.holidays import calculate_working_days, compute_work_duration_days
from services.vacancy_filter import _EMPTY_TEXT_KEYWORDS, parse_numeric_filter

DEFAULT_OFFER_REJECTION_REASONS = [
    "Контроффер от текущего работодателя",
    "Не устроила заработная плата / условия",
    "Не подошел проект / стек технологий",
    "Личные / семейные обстоятельства",
    "Выбрал другое предложение",
    "Не подошел формат работы (удаленка/офис)",
    "Отказ без объяснения причин",
]

DEFAULT_FINALIST_REJECTION_REASONS = [
    "Не прошел проверку СБ",
    "Выбрали другого кандидата",
    "Отмена потребности",
]

_WEEK_LABEL_RE = re.compile(r"Неделя\s+(\d+)\s*,\s*(\d{4})")

_EMPTY_DATE_KEYWORDS = {
    "empty", "null", "none", "is_null", "пусто", "без даты", "-",
    "__empty__", "not_set", "undefined",
}

_NOT_EMPTY_DATE_KEYWORDS = {
    "not_empty", "not_null", "is_not_null", "не пусто", "заполнено",
}

# Маппинг русских меток в VacancyHistory -> конфигурация восстановления поля:
# (kind, key_or_spec)
HIST_LABEL_TO_SPEC: dict[str, tuple[str, Any]] = {
    "ID вакансии":                   ("str",  "vacancy_ext_id"),
    "Должность":                     ("str",  "vacancy_name"),
    "Дата открытия":                 ("date", "open_date"),
    "Количество вакансий":           ("num",  "quantity"),
    "Уровень специалиста":           ("dict", (DictionaryType.SPECIALIST_LEVEL.value,  "level_id",             "level_name")),
    "Статус вакансии":               ("dict", (DictionaryType.VACANCY_STATUS.value,    "status_id",            "status_name")),
    "ИТ роль":                       ("dict", (DictionaryType.IT_ROLE.value,           "it_role_id",           "it_role_name")),
    "Административный руководитель": ("dict", (DictionaryType.ADMIN_MANAGER.value,     "admin_manager_id",     "admin_manager_name")),
    "Тимлид":                        ("str",  "team_lead_text"),
    "Тимлид (справочник)":           ("dict", (DictionaryType.TEAM_LEAD.value,         "team_lead_id",         "_team_lead_dict_name")),
    "Проект":                        ("dict", (DictionaryType.PROJECT.value,           "project_id",           "project_name")),
    "Блок":                          ("dict", (DictionaryType.BLOCK.value,             "block_id",             "block_name")),
    "Дата изменения статуса":        ("date", "status_changed_at"),
    "Дата закрытия":                 ("date", "close_date"),
    "Дней в холде":                  ("int",  "hold_days"),
    "Город":                         ("str",  "city_text"),
    "Город (справочник)":            ("dict", (DictionaryType.CITY.value,              "city_id",              "_city_dict_name")),
    "ФИО кандидата":                 ("str",  "candidate_name"),
    "Компания кандидата":            ("str",  "candidate_company"),
    "ФИО бывшего сотрудника":        ("str",  "ex_employee_name"),
    "Зарплата (Gross)":              ("int",  "salary_gross"),
    "Источник найма":                ("dict", (DictionaryType.SOURCE.value,            "source_id",            "source_name")),
    "Внутренний перевод":            ("dict", (DictionaryType.INTERNAL_TRANSFER.value, "internal_transfer_id", "internal_transfer_name")),
    "ФИО рекомендателя":             ("str",  "recommender_name"),
    "Новая/Замена":                  ("dict", (DictionaryType.REPLACEMENT_TYPE.value,  "replacement_type_id",  "replacement_type_name")),
    "Вид занятости":                 ("dict", (DictionaryType.EMPLOYMENT_TYPE.value,   "employment_type_id",   "employment_type_name")),
    "ТЭО проекта":                   ("dict", (DictionaryType.FEASIBILITY.value,       "feasibility_id",       "_feasibility_dict_name")),
    "ТЭО проекта (текст)":           ("str",  "feasibility_text"),
    "ID ШЕ":                         ("str",  "unit_id"),
    "Ссылка IQHR":                   ("str",  "iqhr_link"),
    "Рекрутер":                      ("user", ("recruiter_id",    "recruiter_name")),
    "Дополнительный рекрутер":       ("user", ("co_recruiter_id", "co_recruiter_name")),
    "Причина отказа от оффера":      ("str",  "offer_rejection_reason"),
    "Причина отказа финалисту":      ("str",  "finalist_rejection_reason"),
    "Комментарий":                   ("str",  "comment"),
}


def _app_timezone():
    """Таймзона приложения из APP_TIMEZONE (по умолчанию Europe/Moscow)."""
    try:
        import zoneinfo
        return zoneinfo.ZoneInfo(os.environ.get("APP_TIMEZONE", "Europe/Moscow"))
    except Exception:
        return timezone(timedelta(hours=3))


def local_today() -> date:
    """Текущая дата в локальной таймзоне приложения."""
    return datetime.now(_app_timezone()).date()


def to_local_datetime(val: Any) -> Optional[datetime]:
    """Приводит datetime к локальной таймзоне приложения."""
    if not isinstance(val, datetime):
        return None
    dt = val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
    return dt.astimezone(_app_timezone())


def to_local_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        loc_dt = to_local_datetime(val)
        return loc_dt.date() if loc_dt else None
    if isinstance(val, date):
        return val
    return None


def local_day_bounds_utc(day: date, is_start: bool, is_pg: bool = True) -> datetime:
    """Возвращает границу локальных суток (00:00 или 23:59:59.999999) в UTC."""
    dt_local = datetime(
        day.year,
        day.month,
        day.day,
        0 if is_start else 23,
        0 if is_start else 59,
        0 if is_start else 59,
        0 if is_start else 999999,
        tzinfo=_app_timezone(),
    )
    dt_utc = dt_local.astimezone(timezone.utc)
    return dt_utc if is_pg else dt_utc.replace(tzinfo=None)


def get_week_start(year: int, week: int) -> date:
    jan4 = date(year, 1, 4)
    start_of_week1 = jan4 - timedelta(days=jan4.weekday())
    return start_of_week1 + timedelta(weeks=week - 1)


def get_week_end(year: int, week: int) -> date:
    return get_week_start(year, week) + timedelta(days=6)


def resolve_period_bounds(
    *,
    year: Optional[int] = None,
    week_number: Optional[int] = None,
    month: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> tuple[Optional[date], Optional[date]]:
    """Вычисляет границы выбранного отчётного периода (p_start, p_end)."""
    p_start: Optional[date] = None
    p_end: Optional[date] = None

    if week_number is not None:
        y = year if year is not None else datetime.now().year
        p_start = get_week_start(y, week_number)
        p_end = get_week_end(y, week_number)
    elif month is not None:
        y = year if year is not None else datetime.now().year
        p_start = date(y, month, 1)
        p_end = (
            date(y + 1, 1, 1) - timedelta(days=1)
            if month == 12
            else date(y, month + 1, 1) - timedelta(days=1)
        )
    elif year is not None:
        p_start = date(year, 1, 1)
        p_end = date(year, 12, 31)

    sd_str = start_date or date_from
    ed_str = end_date or date_to
    if isinstance(sd_str, str):
        try:
            sd_d = date.fromisoformat(sd_str)
            p_start = max(p_start, sd_d) if p_start else sd_d
        except (ValueError, TypeError):
            pass
    if isinstance(ed_str, str):
        try:
            ed_d = date.fromisoformat(ed_str)
            p_end = min(p_end, ed_d) if p_end else ed_d
        except (ValueError, TypeError):
            pass

    return p_start, p_end


async def load_reference_maps(db: AsyncSession) -> dict[str, Any]:
    """Загружает справочники и пользователей для резолва истории и фасетных опций."""
    dict_rows = (
        await db.execute(
            select(Dictionary.id, Dictionary.type, Dictionary.value, Dictionary.sort_order)
            .order_by(Dictionary.sort_order.asc(), Dictionary.value.asc())
        )
    ).all()
    user_rows = (
        await db.execute(
            select(User.id, User.full_name).order_by(User.full_name.asc())
        )
    ).all()

    dict_ordered: dict[str, list[dict]] = defaultdict(list)
    dict_by_id: dict[int, tuple[str, str]] = {}
    dict_exact_lookup: dict[tuple[str, str], int] = {}
    dict_lower_lookup: dict[tuple[str, str], int] = {}

    for r in dict_rows:
        dtype = r.type.value if hasattr(r.type, "value") else str(r.type)
        val = (r.value or "").strip()
        dict_by_id[r.id] = (dtype, val)
        dict_ordered[dtype].append({"id": r.id, "value": val})
        if val:
            dict_exact_lookup.setdefault((dtype, val), r.id)
            dict_lower_lookup.setdefault((dtype, val.lower()), r.id)

    users_ordered: list[dict] = []
    user_by_id: dict[int, str] = {}
    user_exact_lookup: dict[str, int] = {}
    user_lower_lookup: dict[str, int] = {}

    for u in user_rows:
        name = (u.full_name or "").strip()
        user_by_id[u.id] = name
        users_ordered.append({"id": u.id, "value": name})
        if name:
            user_exact_lookup.setdefault(name, u.id)
            user_lower_lookup.setdefault(name.lower(), u.id)

    return {
        "dict_ordered":      dict(dict_ordered),
        "dict_by_id":        dict_by_id,
        "dict_exact_lookup": dict_exact_lookup,
        "dict_lower_lookup": dict_lower_lookup,
        "users_ordered":     users_ordered,
        "user_by_id":        user_by_id,
        "user_exact_lookup": user_exact_lookup,
        "user_lower_lookup": user_lower_lookup,
    }


def _hist_to_raw(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s == "—":
        return None
    return s


def _parse_hist_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y"):
        try:
            return datetime.strptime(val.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _parse_hist_int(val: Optional[str]) -> Optional[int]:
    if not val:
        return None
    try:
        return int(float(val.strip().replace(",", ".")))
    except (ValueError, TypeError):
        return None


def _parse_hist_num(val: Optional[str]):
    if not val:
        return None
    s = val.strip().replace(",", ".")
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except (ValueError, TypeError):
        return None


def _resolve_history_event_date(
    action_type: str,
    changes_dict: dict,
    created_at: Optional[datetime],
) -> Optional[date]:
    if isinstance(changes_dict, dict):
        wk_ch = changes_dict.get("Неделя")
        if isinstance(wk_ch, dict) and wk_ch.get("new"):
            m = _WEEK_LABEL_RE.search(str(wk_ch["new"]))
            if m:
                wk_num, yr_num = int(m.group(1)), int(m.group(2))
                if 1 <= wk_num <= 53 and 2000 <= yr_num <= 2100:
                    try:
                        return get_week_end(yr_num, wk_num)
                    except Exception:
                        pass
    return to_local_date(created_at)


def _baseline_vacancy_dict(v: Vacancy, metrics_row: Any = None) -> dict[str, Any]:
    """Преобразует текущий ORM-объект Vacancy в рабочий словарь значений."""
    team_lead_dict_val = v.team_lead.value if v.team_lead else None
    city_dict_val = v.city.value if v.city else None
    feas_dict_val = v.feasibility.value if v.feasibility else None

    res = {
        "id":                        v.id,
        "vacancy_id":                v.id,
        "vacancy_ext_id":            v.vacancy_id,
        "vacancy_name":              v.position_name,
        "open_date":                 v.open_date,
        "close_date":                v.close_date,
        "status_changed_at":         v.status_changed_at,
        "quantity":                  v.quantity,
        "hold_days":                 v.hold_days or 0,
        "salary_gross":              v.salary_gross,
        "level_id":                  v.level_id,
        "level_name":                v.level.value if v.level else None,
        "status_id":                 v.status_id,
        "status_name":               v.status.value if v.status else None,
        "it_role_id":                v.it_role_id,
        "it_role_name":              v.it_role.value if v.it_role else None,
        "admin_manager_id":          v.admin_manager_id,
        "admin_manager_name":        v.admin_manager.value if v.admin_manager else None,
        "team_lead_id":              v.team_lead_id,
        "team_lead_text":            v.team_lead_text,
        "_team_lead_dict_name":      team_lead_dict_val,
        "project_id":                v.project_id,
        "project_name":              v.project.value if v.project else None,
        "city_id":                   v.city_id,
        "city_text":                 v.city_text,
        "_city_dict_name":           city_dict_val,
        "source_id":                 v.source_id,
        "source_name":               v.source.value if v.source else None,
        "internal_transfer_id":      v.internal_transfer_id,
        "internal_transfer_name":    v.internal_transfer.value if v.internal_transfer else None,
        "recommender_name":          v.recommender_name,
        "candidate_name":            v.candidate_name,
        "comment":                   v.comment,
        "candidate_company":         v.candidate_company,
        "replacement_type_id":       v.replacement_type_id,
        "replacement_type_name":     v.replacement_type.value if v.replacement_type else None,
        "ex_employee_name":          v.ex_employee_name,
        "unit_id":                   v.unit_id,
        "employment_type_id":        v.employment_type_id,
        "employment_type_name":      v.employment_type.value if v.employment_type else None,
        "feasibility_id":            v.feasibility_id,
        "feasibility_text":          v.feasibility_text,
        "_feasibility_dict_name":    feas_dict_val,
        "iqhr_link":                 v.iqhr_link,
        "offer_rejection_reason":    v.offer_rejection_reason,
        "finalist_rejection_reason": v.finalist_rejection_reason,
        "recruiter_id":              v.recruiter_id,
        "recruiter_name":            v.recruiter.full_name if v.recruiter else None,
        "co_recruiter_id":           v.co_recruiter_id,
        "co_recruiter_name":         v.co_recruiter.full_name if v.co_recruiter else None,
        "block_id":                  v.block_id,
        "block_name":                v.block.value if v.block else None,
        "work_duration_days":        v.work_duration_days,
    }

    if metrics_row is not None:
        min_y = getattr(metrics_row, "min_year", None)
        max_y = getattr(metrics_row, "max_year", None)
        res.update({
            "min_year":                   min_y,
            "max_year":                   max_y,
            "year":                       f"{min_y}" if min_y == max_y else f"{min_y}-{max_y}",
            "total_resumes_sent":         metrics_row.total_resumes_sent or 0,
            "total_candidates_agreed":    metrics_row.total_candidates_agreed or 0,
            "total_interviews_planned":   metrics_row.total_interviews_planned or 0,
            "total_interviews_conducted": metrics_row.total_interviews_conducted or 0,
            "total_offer_made":           metrics_row.total_offer_made or 0,
            "total_offer_accepted":       metrics_row.total_offer_accepted or 0,
            "first_report_date":          metrics_row.first_report_date,
            "last_updated":               metrics_row.last_updated or metrics_row.first_report_date,
            "report_count":               metrics_row.report_count or 0,
        })
    else:
        res.update({
            "min_year":                   None,
            "max_year":                   None,
            "year":                       "None",
            "total_resumes_sent":         0,
            "total_candidates_agreed":    0,
            "total_interviews_planned":   0,
            "total_interviews_conducted": 0,
            "total_offer_made":           0,
            "total_offer_accepted":       0,
            "first_report_date":          None,
            "last_updated":               None,
            "report_count":               0,
        })
    return res


def _finalize_computed_fields(row: dict[str, Any], as_of_date: Optional[date]) -> dict[str, Any]:
    """Пересчитывает составные отображаемые поля и срок работы на дату среза."""
    row["customer"] = row.get("admin_manager_name")
    row["team_lead_name"] = row.get("_team_lead_dict_name") or (row.get("team_lead_text") or None)
    row["city_name"] = row.get("_city_dict_name") or (row.get("city_text") or None)
    row["feasibility_name"] = (row.get("feasibility_text") or None) or row.get("_feasibility_dict_name")

    if as_of_date is not None:
        row["work_duration_days"] = compute_work_duration_days(
            open_date=row.get("open_date"),
            close_date=row.get("close_date"),
            hold_days=row.get("hold_days"),
            status_value=row.get("status_name"),
            status_changed_at=row.get("status_changed_at"),
            as_of=as_of_date,
        )
    return row


async def reconstruct_vacancy_snapshots(
    db: AsyncSession,
    vacancies: Iterable[Vacancy],
    cutoff_date: date,
    metrics_map: dict[int, Any],
    refs: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    Восстанавливает состояние каждой вакансии на конец периода cutoff_date
    (учитывая все изменения до cutoff_date включительно и откатывая правки > cutoff_date).
    """
    vac_list = list(vacancies)
    if not vac_list:
        return []

    vac_ids = [v.id for v in vac_list]
    hist_rows = (
        await db.execute(
            select(
                VacancyHistory.id,
                VacancyHistory.vacancy_id,
                VacancyHistory.action_type,
                VacancyHistory.changes,
                VacancyHistory.context_snapshot,
                VacancyHistory.created_at,
            )
            .where(
                VacancyHistory.vacancy_id.in_(vac_ids),
                VacancyHistory.action_type.in_(["CREATE", "UPDATE", "OFFER_REJECTION", "REPORT", "CANDIDATE_EVENT"]),
            )
            .order_by(VacancyHistory.created_at.asc(), VacancyHistory.id.asc())
        )
    ).all()

    events_by_vac: dict[int, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))
    legacy_cand_events_by_vac: dict[int, list[tuple]] = defaultdict(list)
    for hr in hist_rows:
        if not hr.changes:
            continue
        try:
            ch_dict = json.loads(hr.changes) if isinstance(hr.changes, str) else hr.changes
        except Exception:
            continue
        if not isinstance(ch_dict, dict):
            continue
        if hr.action_type == "CANDIDATE_EVENT":
            ctx_dict: dict[str, Any] = {}
            if hr.context_snapshot:
                try:
                    parsed_ctx = (
                        json.loads(hr.context_snapshot)
                        if isinstance(hr.context_snapshot, str)
                        else hr.context_snapshot
                    )
                    if isinstance(parsed_ctx, dict):
                        ctx_dict = parsed_ctx
                except Exception:
                    ctx_dict = {}

            cand_ev_date = (
                _parse_hist_date(str(ctx_dict["action_date"]))
                if ctx_dict.get("action_date")
                else None
            )
            if cand_ev_date is None:
                ev_dt_ch = ch_dict.get("Дата события")
                if isinstance(ev_dt_ch, dict) and ev_dt_ch.get("new"):
                    cand_ev_date = _parse_hist_date(_hist_to_raw(ev_dt_ch.get("new")))
            if cand_ev_date is None:
                cand_ev_date = _resolve_history_event_date(hr.action_type, ch_dict, hr.created_at)
            if cand_ev_date is None:
                continue

            card_diff = ctx_dict.get("vacancy_card_diff")
            if isinstance(card_diff, dict):
                for label, ch in card_diff.items():
                    if label not in HIST_LABEL_TO_SPEC or not isinstance(ch, dict):
                        continue
                    events_by_vac[hr.vacancy_id][label].append((
                        cand_ev_date,
                        hr.created_at or datetime.min.replace(tzinfo=timezone.utc),
                        hr.id,
                        hr.action_type,
                        _hist_to_raw(ch.get("old")),
                        _hist_to_raw(ch.get("new")),
                    ))
            else:
                legacy_cand_events_by_vac[hr.vacancy_id].append((
                    cand_ev_date,
                    hr.created_at or datetime.min.replace(tzinfo=timezone.utc),
                    hr.id,
                    ctx_dict,
                    ch_dict,
                ))
            continue
        ev_date = _resolve_history_event_date(hr.action_type, ch_dict, hr.created_at)
        if ev_date is None:
            continue
        for label, ch in ch_dict.items():
            if label not in HIST_LABEL_TO_SPEC or not isinstance(ch, dict):
                continue
            events_by_vac[hr.vacancy_id][label].append((
                ev_date,
                hr.created_at or datetime.min.replace(tzinfo=timezone.utc),
                hr.id,
                hr.action_type,
                _hist_to_raw(ch.get("old")),
                _hist_to_raw(ch.get("new")),
            ))

    # Загружаем WeeklyReport до cutoff_date (включительно) на случай,
    # если пост-срезная OFFER_REJECTION/REPORT не зафиксировала старое значение ("old": "—").
    wr_rows = (
        await db.execute(
            select(
                WeeklyReport.vacancy_id,
                WeeklyReport.year,
                WeeklyReport.week_number,
                WeeklyReport.week_start,
                WeeklyReport.offer_rejection_reason,
                WeeklyReport.finalist_rejection_reason,
                WeeklyReport.comment,
            )
            .where(WeeklyReport.vacancy_id.in_(vac_ids))
            .order_by(WeeklyReport.year.desc(), WeeklyReport.week_number.desc(), WeeklyReport.id.desc())
        )
    ).all()

    wr_by_vac_reason: dict[int, Optional[str]] = {}
    wr_by_vac_fin_reason: dict[int, Optional[str]] = {}
    wr_by_vac_comment: dict[int, Optional[str]] = {}
    for wr in wr_rows:
        try:
            wr_end = get_week_end(wr.year, wr.week_number) if (wr.year and wr.week_number) else wr.week_start
        except Exception:
            wr_end = wr.week_start
        if wr_end is None or wr_end > cutoff_date:
            continue
        if wr.vacancy_id not in wr_by_vac_reason and wr.offer_rejection_reason and wr.offer_rejection_reason.strip():
            wr_by_vac_reason[wr.vacancy_id] = wr.offer_rejection_reason.strip()
        if wr.vacancy_id not in wr_by_vac_fin_reason and wr.finalist_rejection_reason and wr.finalist_rejection_reason.strip():
            wr_by_vac_fin_reason[wr.vacancy_id] = wr.finalist_rejection_reason.strip()
        if wr.vacancy_id not in wr_by_vac_comment and wr.comment and wr.comment.strip():
            wr_by_vac_comment[wr.vacancy_id] = wr.comment.strip()

    dict_exact = refs["dict_exact_lookup"]
    dict_lower = refs["dict_lower_lookup"]
    user_exact = refs["user_exact_lookup"]
    user_lower = refs["user_lower_lookup"]

    snapshots: list[dict[str, Any]] = []
    for v in vac_list:
        row = _baseline_vacancy_dict(v, metrics_map.get(v.id))
        vac_events = events_by_vac.get(v.id, {})

        for label, ev_list in vac_events.items():
            ev_list.sort(key=lambda e: (e[0], e[1], e[2]))
            before_or_on = [e for e in ev_list if e[0] <= cutoff_date]
            after = [e for e in ev_list if e[0] > cutoff_date and e[3] != "CREATE"]

            if not after:
                # Изменений после конца выбранной недели не было -> актуальное значение уже на cutoff_date
                continue

            first_after = after[0]
            raw_val = first_after[4]  # "old" первого изменения после cutoff_date

            # Если первое изменение после среза — запись отчёта (где old ошибочно писался как "—"),
            # восстанавливаем последнее значение с предыдущих/текущей недель <= cutoff_date.
            if first_after[3] in ("OFFER_REJECTION", "REPORT") and raw_val is None:
                if before_or_on:
                    raw_val = before_or_on[-1][5]
                elif label == "Причина отказа от оффера":
                    raw_val = wr_by_vac_reason.get(v.id)
                elif label == "Причина отказа финалисту":
                    raw_val = wr_by_vac_fin_reason.get(v.id)
                elif label == "Комментарий":
                    raw_val = wr_by_vac_comment.get(v.id)

            kind, spec = HIST_LABEL_TO_SPEC[label]
            if kind == "str":
                row[spec] = raw_val
            elif kind == "date":
                row[spec] = _parse_hist_date(raw_val)
            elif kind == "int":
                parsed_i = _parse_hist_int(raw_val)
                row[spec] = (parsed_i if parsed_i is not None else 0) if spec == "hold_days" else parsed_i
            elif kind == "num":
                row[spec] = _parse_hist_num(raw_val)
            elif kind == "dict":
                dtype, id_key, name_key = spec
                row[name_key] = raw_val
                if raw_val:
                    did = dict_exact.get((dtype, raw_val)) or dict_lower.get((dtype, raw_val.lower()))
                    row[id_key] = did
                else:
                    row[id_key] = None
            elif kind == "user":
                id_key, name_key = spec
                row[name_key] = raw_val
                if raw_val:
                    uid = user_exact.get(raw_val) or user_lower.get(raw_val.lower())
                    row[id_key] = uid
                else:
                    row[id_key] = None

        # Fallback для исторических записей CANDIDATE_EVENT, созданных до появления vacancy_card_diff:
        # если после cutoff_date были изменения этапов финалистов без diff-а карточки вакансии,
        # восстанавливаем статус, дату изменения статуса, дату закрытия и кандидата на cutoff_date.
        legacy_evs = sorted(
            legacy_cand_events_by_vac.get(v.id, []),
            key=lambda e: (e[0], e[1], e[2]),
        )
        legacy_after = [
            e for e in legacy_evs
            if e[0] > cutoff_date and isinstance(e[4].get("Этап"), dict)
        ]
        if legacy_after:
            first_leg = legacy_after[0]
            first_leg_ctx = first_leg[3]
            first_leg_ch = first_leg[4]
            legacy_before = [e for e in legacy_evs if e[0] <= cutoff_date]
            st_dtype = DictionaryType.VACANCY_STATUS.value

            st_after_exact = [
                e for e in vac_events.get("Статус вакансии", [])
                if e[0] > cutoff_date and e[3] != "CREATE"
            ]
            has_earlier_exact_status = bool(
                st_after_exact
                and min(st_after_exact, key=lambda e: (e[0], e[1], e[2]))[:3] <= first_leg[:3]
            )
            if not has_earlier_exact_status:
                # В legacy CANDIDATE_EVENT поле ctx["status_name"] хранило статус вакансии ДО синхронизации
                cand_prev_status = _hist_to_raw(first_leg_ctx.get("status_name"))
                prev_stage_val = _hist_to_raw(first_leg_ch.get("Этап", {}).get("old"))
                resolved_status = None
                for candidate_st in (cand_prev_status, prev_stage_val):
                    if candidate_st and (
                        (st_dtype, candidate_st) in dict_exact
                        or (st_dtype, candidate_st.lower()) in dict_lower
                    ):
                        resolved_status = candidate_st
                        break
                if not resolved_status:
                    resolved_status = "Открыта"
                row["status_name"] = resolved_status
                row["status_id"] = (
                    dict_exact.get((st_dtype, resolved_status))
                    or dict_lower.get((st_dtype, resolved_status.lower()))
                )

            cd_after_exact = [
                e for e in vac_events.get("Дата закрытия", [])
                if e[0] > cutoff_date and e[3] != "CREATE"
            ]
            has_earlier_exact_cd = bool(
                cd_after_exact
                and min(cd_after_exact, key=lambda e: (e[0], e[1], e[2]))[:3] <= first_leg[:3]
            )
            if not has_earlier_exact_cd:
                if row.get("close_date") is not None and (
                    row["close_date"] > cutoff_date or row.get("status_name") != "Закрыта"
                ):
                    row["close_date"] = None

            sc_after_exact = [
                e for e in vac_events.get("Дата изменения статуса", [])
                if e[0] > cutoff_date and e[3] != "CREATE"
            ]
            has_earlier_exact_sc = bool(
                sc_after_exact
                and min(sc_after_exact, key=lambda e: (e[0], e[1], e[2]))[:3] <= first_leg[:3]
            )
            if not has_earlier_exact_sc and row.get("status_changed_at") is not None and row["status_changed_at"] > cutoff_date:
                prev_dates: list[date] = []
                for e in vac_events.get("Дата изменения статуса", []):
                    if e[0] <= cutoff_date:
                        pd_val = _parse_hist_date(e[5])
                        if pd_val and pd_val <= cutoff_date:
                            prev_dates.append(pd_val)
                for e in vac_events.get("Статус вакансии", []):
                    if e[0] <= cutoff_date:
                        prev_dates.append(e[0])
                for e in legacy_before:
                    if isinstance(e[4].get("Этап"), dict):
                        prev_dates.append(e[0])
                row["status_changed_at"] = max(prev_dates) if prev_dates else None

            cn_after_exact = [
                e for e in vac_events.get("ФИО кандидата", [])
                if e[0] > cutoff_date and e[3] != "CREATE"
            ]
            has_earlier_exact_cn = bool(
                cn_after_exact
                and min(cn_after_exact, key=lambda e: (e[0], e[1], e[2]))[:3] <= first_leg[:3]
            )
            if not has_earlier_exact_cn:
                st_old_raw = _hist_to_raw(first_leg_ch.get("Этап", {}).get("old"))
                st_new_raw = _hist_to_raw(first_leg_ch.get("Этап", {}).get("new"))
                cand_ch = first_leg_ch.get("Кандидат")
                leg_cand_name = _hist_to_raw(first_leg_ctx.get("candidate_name"))
                if (
                    st_old_raw
                    and st_old_raw not in ("Отказ от оффера", "Отказ финалисту")
                    and st_new_raw in ("Отказ от оффера", "Отказ финалисту")
                    and leg_cand_name
                ):
                    row["candidate_name"] = leg_cand_name
                    if first_leg_ctx.get("salary_gross") is not None:
                        row["salary_gross"] = first_leg_ctx.get("salary_gross")
                elif (
                    isinstance(cand_ch, dict)
                    and _hist_to_raw(cand_ch.get("old")) is None
                    and _hist_to_raw(cand_ch.get("new")) == row.get("candidate_name")
                    and not legacy_before
                ):
                    row["candidate_name"] = None

        snapshots.append(_finalize_computed_fields(row, cutoff_date))

    return snapshots


# ---------------------------------------------------------------------------
# Фильтрация, сортировка и расчёт взаимозависимых (каскадных) опций в памяти
# ---------------------------------------------------------------------------

def _is_empty_kw(val: str) -> bool:
    return val.strip().lower() in _EMPTY_TEXT_KEYWORDS


def _parse_date_str(val: str) -> Optional[date]:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(val.strip(), fmt).date()
        except ValueError:
            continue
    return None


def row_matches_dict_filter(
    row_id: Optional[int],
    selected_ids: Optional[list[Any]],
    *,
    text_fallback: Optional[str] = None,
    dict_id_to_val: Optional[dict[int, str]] = None,
) -> bool:
    if not selected_ids:
        return True
    has_zero = False
    valid_ids: list[int] = []
    custom_texts: set[str] = set()
    for v in selected_ids:
        if v is None:
            continue
        if isinstance(v, int):
            if v == 0:
                has_zero = True
            else:
                valid_ids.append(v)
        else:
            sv = str(v).strip()
            if not sv:
                continue
            if sv == "0" or _is_empty_kw(sv):
                has_zero = True
            elif sv.startswith("text:"):
                tv = sv[5:].strip()
                if tv:
                    custom_texts.add(tv.lower())
            elif sv.lstrip("-").isdigit():
                iv = int(sv)
                if iv == 0:
                    has_zero = True
                else:
                    valid_ids.append(iv)
            else:
                custom_texts.add(sv.lower())

    if text_fallback is not None:
        clean_fb = (text_fallback or "").strip()
        clean_fb_low = clean_fb.lower()
        is_empty = (row_id is None and clean_fb == "")
        if has_zero and is_empty:
            return True
        if valid_ids:
            if row_id in valid_ids:
                return True
            if row_id is None and clean_fb and dict_id_to_val:
                valid_vals_low = {
                    dict_id_to_val[vid].strip().lower()
                    for vid in valid_ids
                    if vid in dict_id_to_val and dict_id_to_val[vid]
                }
                if clean_fb_low in valid_vals_low:
                    return True
        if custom_texts and clean_fb_low in custom_texts:
            return True
        return False

    if has_zero and row_id is None:
        return True
    return bool(valid_ids and row_id in valid_ids)


def row_matches_recruiter_filter(
    rec_id: Optional[int],
    co_rec_id: Optional[int],
    selected_ids: Optional[list[int]],
) -> bool:
    _ = co_rec_id
    if not selected_ids:
        return True
    has_zero = 0 in selected_ids
    valid_ids = [v for v in selected_ids if v != 0]
    if has_zero and rec_id is None:
        return True
    if valid_ids and rec_id in valid_ids:
        return True
    return False


def row_matches_rejection_filter(
    reason_val: Optional[str],
    raw_reasons: Optional[list[str]],
) -> bool:
    if not raw_reasons:
        return True
    cleaned = [str(x).strip() for x in raw_reasons if x is not None and str(x).strip()]
    if not cleaned:
        return True
    txt = (reason_val or "").strip()
    txt_low = txt.lower()
    for r_str in cleaned:
        if _is_empty_kw(r_str) or r_str == "0":
            if txt == "":
                return True
        elif r_str.lower() in txt_low:
            return True
    return False


def row_matches_text_filter(
    val: Optional[str],
    search_val: Optional[str],
    *,
    alt_val: Optional[str] = None,
) -> bool:
    if not search_val or not str(search_val).strip():
        return True
    q = str(search_val).strip()
    t1 = (val or "").strip()
    t2 = (alt_val or "").strip() if alt_val is not None else ""
    if _is_empty_kw(q):
        return t1 == "" and (alt_val is None or t2 == "")
    q_low = q.lower()
    if q_low in t1.lower():
        return True
    if alt_val is not None and q_low in t2.lower():
        return True
    return False


def row_matches_vacancy_ext_filter(
    vacancy_ext_id: Optional[str],
    db_id: int,
    search_val: Optional[str],
    *,
    substring_mode: bool = False,
) -> bool:
    if not search_val or not str(search_val).strip():
        return True
    s_vid = str(search_val).strip()
    ext = (vacancy_ext_id or "").strip()
    if _is_empty_kw(s_vid):
        return ext == ""
    if substring_mode:
        return s_vid.lower() in ext.lower()
    if "," in s_vid:
        tokens = [x.strip() for x in s_vid.split(",") if x.strip()]
        tokens_low = {x.lower() for x in tokens}
        return ext.lower() in tokens_low or (ext == "" and str(db_id) in tokens)
    return ext.lower() == s_vid.lower() or (ext == "" and str(db_id) == s_vid)


def row_matches_num_filter(val: Any, search_val: Optional[str], *, empty_is_zero: bool = False, caster=float) -> bool:
    if search_val is None or not str(search_val).strip():
        return True
    s = str(search_val).strip()
    if _is_empty_kw(s):
        return (val is None or val == 0) if empty_is_zero else (val is None)
    target = parse_numeric_filter(s, caster)
    if target is None:
        return False
    if val is None:
        return empty_is_zero and target == 0
    try:
        return float(val) == float(target)
    except (ValueError, TypeError):
        return False


def row_matches_date_filters(
    d_val: Optional[date],
    *,
    point: Optional[str] = None,
    d_from: Optional[str] = None,
    d_to: Optional[str] = None,
) -> bool:
    if point is not None and str(point).strip():
        vs = str(point).strip().lower()
        if vs in _EMPTY_DATE_KEYWORDS:
            if d_val is not None:
                return False
        elif vs in _NOT_EMPTY_DATE_KEYWORDS:
            if d_val is None:
                return False
        else:
            parsed = _parse_date_str(vs)
            if not parsed or d_val != parsed:
                return False

    vf = str(d_from).strip().lower() if d_from else ""
    vt = str(d_to).strip().lower() if d_to else ""
    if vf in _EMPTY_DATE_KEYWORDS or vt in _EMPTY_DATE_KEYWORDS:
        return d_val is None
    if vf:
        pf = _parse_date_str(vf)
        if not pf or d_val is None or d_val < pf:
            return False
    if vt:
        pt = _parse_date_str(vt)
        if not pt or d_val is None or d_val > pt:
            return False
    return True


def row_matches_inactive_period_rule(
    row: dict[str, Any],
    inactive_ids: set[int],
    p_start: Optional[date],
    p_end: Optional[date],
) -> bool:
    """Точное соответствие правилу неактивных статусов (Закрыта/Отмена/Hold) из reports_router."""
    if not inactive_ids or (not p_start and not p_end):
        if p_end is not None:
            od = row.get("open_date")
            return od is None or od <= p_end
        return True

    st_id = row.get("status_id")
    od = row.get("open_date")
    cd = row.get("close_date")
    sc = row.get("status_changed_at")

    if st_id not in inactive_ids:
        return p_end is None or od is None or od <= p_end

    # status_id in inactive_ids
    def _in_range(d: Optional[date]) -> bool:
        if d is None:
            return False
        if p_start and d < p_start:
            return False
        if p_end and d > p_end:
            return False
        return True

    return _in_range(cd) or _in_range(sc)


def sort_snapshot_rows(
    rows: list[dict[str, Any]],
    sort_field: Optional[str],
    sort_order: Optional[str] = "desc",
) -> list[dict[str, Any]]:
    """
    Сортировка восстановленных строк с идентичной SQL семантикой:
    NULL/пусто/пробелы минимальны (ASC: пустые сверху, DESC: пустые в конце).
    """
    ordered = sorted(rows, key=lambda r: r["id"], reverse=True)
    if not sort_field:
        return ordered

    specs: dict[str, tuple[str, str]] = {
        "vacancy_ext_id":             ("vid",  "vacancy_ext_id"),
        "vacancy_name":               ("text", "vacancy_name"),
        "open_date":                  ("raw",  "open_date"),
        "close_date":                 ("raw",  "close_date"),
        "quantity":                   ("raw",  "quantity"),
        "salary_gross":               ("raw",  "salary_gross"),
        "work_duration_days":         ("raw",  "work_duration_days"),
        "total_resumes_sent":         ("zero", "total_resumes_sent"),
        "total_candidates_agreed":    ("zero", "total_candidates_agreed"),
        "total_interviews_conducted": ("zero", "total_interviews_conducted"),
        "total_interviews_planned":   ("zero", "total_interviews_planned"),
        "total_offer_made":           ("zero", "total_offer_made"),
        "total_offer_accepted":       ("zero", "total_offer_accepted"),
        "report_count":               ("zero", "report_count"),
        "year":                       ("year", "year"),
        "first_report_date":          ("raw",  "first_report_date"),
        "last_updated":               ("raw",  "last_updated"),
        "level_name":                 ("text", "level_name"),
        "status_name":                ("text", "status_name"),
        "it_role_name":               ("text", "it_role_name"),
        "customer":                   ("text", "customer"),
        "team_lead_name":             ("text", "team_lead_name"),
        "project_name":               ("text", "project_name"),
        "city_name":                  ("text", "city_name"),
        "source_name":                ("text", "source_name"),
        "internal_transfer_name":     ("text", "internal_transfer_name"),
        "recommender_name":           ("text", "recommender_name"),
        "status_changed_at":          ("raw",  "status_changed_at"),
        "candidate_name":             ("text", "candidate_name"),
        "comment":                    ("text", "comment"),
        "candidate_company":          ("text", "candidate_company"),
        "replacement_type_name":      ("text", "replacement_type_name"),
        "ex_employee_name":           ("text", "ex_employee_name"),
        "unit_id":                    ("text", "unit_id"),
        "employment_type_name":       ("text", "employment_type_name"),
        "feasibility_name":           ("text", "feasibility_name"),
        "iqhr_link":                  ("text", "iqhr_link"),
        "offer_rejection_reason":     ("text", "offer_rejection_reason"),
        "finalist_rejection_reason":  ("text", "finalist_rejection_reason"),
        "recruiter_name":             ("text", "recruiter_name"),
        "co_recruiter_name":          ("text", "co_recruiter_name"),
        "block_name":                 ("text", "block_name"),
    }

    fields = [f.strip() for f in sort_field.split(",") if f.strip()]
    orders = [o.strip().lower() for o in sort_order.split(",")] if sort_order else []

    parsed_sorts: list[tuple[str, str, bool]] = []
    for i, f in enumerate(fields):
        spec = specs.get(f)
        if not spec:
            continue
        o_dir = orders[i] if i < len(orders) else "desc"
        parsed_sorts.append((spec[0], spec[1], o_dir != "asc"))

    for mode, key, rev in reversed(parsed_sorts):
        if mode == "zero":
            ordered.sort(key=lambda r, k=key: r.get(k) or 0, reverse=rev)
        elif mode == "text":
            def _tkey(r, k=key):
                v = r.get(k)
                s = str(v).strip() if v is not None else ""
                return (0, "") if not s else (1, s.lower())
            ordered.sort(key=_tkey, reverse=rev)
        elif mode == "vid":
            def _vkey(r, k=key):
                v = r.get(k)
                s = str(v).strip() if v is not None else ""
                if not s:
                    return (0, 0, 0, "")
                digits = re.sub(r"\D", "", s)
                return (1, 1 if digits else 0, int(digits) if digits else 0, s.lower())
            ordered.sort(key=_vkey, reverse=rev)
        elif mode == "year":
            def _ykey(r):
                miny = r.get("min_year")
                maxy = r.get("max_year")
                if miny is None:
                    return (0, 0, 0)
                return (1, miny, maxy or miny)
            ordered.sort(key=_ykey, reverse=rev)
        else:
            def _rkey(r, k=key):
                v = r.get(k)
                if v is None:
                    return (0, 0)
                if isinstance(v, datetime):
                    dt = v if v.tzinfo is not None else v.replace(tzinfo=timezone.utc)
                    return (1, dt.timestamp())
                return (1, v)
            ordered.sort(key=_rkey, reverse=rev)

    return ordered


def compute_faceted_options(
    rows: list[dict[str, Any]],
    matches_except_fn: Callable[[dict[str, Any], str], bool],
    refs: dict[str, Any],
    *,
    field_specs: list[tuple[str, str, str]],
    exclude_status_ids: Optional[set[int]] = None,
) -> dict[str, dict[str, Any]]:
    """
    Универсальный однопроходный расчёт взаимозависимых опций фильтров.
    field_specs: список (output_key, kind, row_attr_or_dtype)
      kind in ('dict', 'feasibility', 'recruiter', 'user', 'rejection')
    """
    dict_ordered = refs["dict_ordered"]
    dict_lower_lookup = refs["dict_lower_lookup"]
    users_ordered = refs["users_ordered"]

    rej_dict_items = dict_ordered.get(DictionaryType.OFFER_REJECTION_REASON.value, [])
    known_rej_values = (
        [d["value"] for d in rej_dict_items if d.get("value")]
        if rej_dict_items
        else list(DEFAULT_OFFER_REJECTION_REASONS)
    )
    fin_rej_dict_items = dict_ordered.get(DictionaryType.FINALIST_REJECTION_REASON.value, [])
    known_fin_rej_values = (
        [d["value"] for d in fin_rej_dict_items if d.get("value")]
        if fin_rej_dict_items
        else list(DEFAULT_FINALIST_REJECTION_REASONS)
    )

    avail_ids: dict[str, set] = {out_k: set() for out_k, _, _ in field_specs}
    has_empty: dict[str, bool] = {out_k: False for out_k, _, _ in field_specs}
    custom_reasons_by_key: dict[str, dict[str, str]] = {}
    custom_feas_by_key: dict[str, dict[str, str]] = {}

    for row in rows:
        for out_key, kind, target in field_specs:
            if not matches_except_fn(row, out_key):
                continue

            if kind == "dict":
                val = row.get(target)
                if val is not None:
                    avail_ids[out_key].add(val)
                else:
                    has_empty[out_key] = True

            elif kind == "feasibility":
                fid = row.get("feasibility_id")
                ftext = (row.get("feasibility_text") or "").strip()
                if fid is not None:
                    avail_ids[out_key].add(fid)
                elif ftext:
                    matched_id = dict_lower_lookup.get((DictionaryType.FEASIBILITY.value, ftext.lower()))
                    if matched_id is not None:
                        avail_ids[out_key].add(matched_id)
                    else:
                        fmap = custom_feas_by_key.setdefault(out_key, {})
                        fmap.setdefault(ftext.lower(), ftext)
                else:
                    has_empty[out_key] = True

            elif kind == "recruiter":
                rid = row.get("recruiter_id")
                if rid is not None:
                    avail_ids[out_key].add(rid)
                else:
                    has_empty[out_key] = True

            elif kind == "user":
                uid = row.get(target)
                if uid is not None:
                    avail_ids[out_key].add(uid)
                else:
                    has_empty[out_key] = True

            elif kind in ("rejection", "finalist_rejection"):
                known_list = known_fin_rej_values if kind == "finalist_rejection" else known_rej_values
                custom_map = custom_reasons_by_key.setdefault(out_key, {})
                rtxt = (row.get(target) or "").strip()
                if not rtxt:
                    has_empty[out_key] = True
                else:
                    rtxt_low = rtxt.lower()
                    matched_any = False
                    for known in known_list:
                        if known.lower() in rtxt_low:
                            avail_ids[out_key].add(known)
                            matched_any = True
                    if not matched_any:
                        for part in [p.strip() for p in rtxt.split(",") if p.strip()]:
                            custom_map.setdefault(part.lower(), part)
                            avail_ids[out_key].add(custom_map[part.lower()])

    result: dict[str, dict[str, Any]] = {}
    excl_st = exclude_status_ids or set()
    dtype_by_dict_field = {
        "level_id":             DictionaryType.SPECIALIST_LEVEL.value,
        "status_id":            DictionaryType.VACANCY_STATUS.value,
        "it_role_id":           DictionaryType.IT_ROLE.value,
        "admin_manager_id":     DictionaryType.ADMIN_MANAGER.value,
        "project_id":           DictionaryType.PROJECT.value,
        "source_id":            DictionaryType.SOURCE.value,
        "internal_transfer_id": DictionaryType.INTERNAL_TRANSFER.value,
        "replacement_type_id":  DictionaryType.REPLACEMENT_TYPE.value,
        "employment_type_id":   DictionaryType.EMPLOYMENT_TYPE.value,
        "block_id":             DictionaryType.BLOCK.value,
        "feasibility_id":       DictionaryType.FEASIBILITY.value,
    }

    for out_key, kind, target in field_specs:
        allowed = avail_ids[out_key]
        if kind in ("dict", "feasibility"):
            dtype = DictionaryType.FEASIBILITY.value if kind == "feasibility" else dtype_by_dict_field[target]
            items = [
                {"id": d["id"], "value": d["value"]}
                for d in dict_ordered.get(dtype, [])
                if d["id"] in allowed and not (dtype == DictionaryType.VACANCY_STATUS.value and d["id"] in excl_st)
            ]
            if kind == "feasibility":
                for _low, label in sorted(custom_feas_by_key.get(out_key, {}).items(), key=lambda kv: kv[0]):
                    items.append({"id": f"text:{label}", "value": label})
        elif kind in ("recruiter", "user"):
            items = [
                {"id": u["id"], "value": u["value"]}
                for u in users_ordered
                if u["id"] in allowed
            ]
        elif kind in ("rejection", "finalist_rejection"):
            known_list = known_fin_rej_values if kind == "finalist_rejection" else known_rej_values
            seen_rej = set()
            items = []
            for known in known_list:
                if known in allowed:
                    items.append({"id": known, "value": known})
                    seen_rej.add(known)
            for extra in sorted(allowed - seen_rej):
                items.append({"id": extra, "value": extra})
        else:
            items = []

        result[out_key] = {
            "items": items,
            "has_empty": has_empty[out_key],
        }

    return result
