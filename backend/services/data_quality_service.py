from __future__ import annotations

from collections import defaultdict
from datetime import date as _date
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    DictionaryType,
    Vacancy,
    VacancyCandidateEvent,
    WeeklyReport,
)

VACANCY_CANDIDATE_STAGES = {
    "Преоффер",
    "Проверка СБ",
    "Согласование фин условий",
    "Оффер",
    "Оффер принят",
    "Подготовка документов",
    "Выход",
}

TERMINAL_EVENT_STAGES = {
    "Отказ от оффера",
    "Отказ финалисту",
    "Отказ / снят",
    "Отказ кандидату",
    "Закрыта",
}

OFFER_REJECTION_STAGE = "Отказ от оффера"
FINALIST_REJECTION_STAGES = {"Отказ финалисту", "Отказ / снят", "Отказ кандидату"}
NON_FINALIST_VACANCY_STATUSES = {"Открыта", "Hold", "Отмена"}
INACTIVE_TERMINAL_STATUSES = {"Закрыта", "Hold", "Отмена"}

MIN_REASONABLE_YEAR = 2023
MIN_SALARY_GROSS = 20_000
MAX_SALARY_GROSS = 3_000_000


CHECK_DEFINITIONS: list[dict[str, Any]] = [
    # --- Category 1: critical (10 checks) ---
    {
        "key": "missing_status",
        "category": "critical",
        "title": "Нет статуса",
        "impact": "Все дашборды",
        "focus_fields": ["status_id"],
    },
    {
        "key": "closed_missing_close_date",
        "category": "critical",
        "title": "Закрыта без даты закрытия",
        "impact": "ИТ-блоки / Закрытые",
        "focus_fields": ["close_date"],
    },
    {
        "key": "closed_missing_both_dates",
        "category": "critical",
        "title": "Закрыта без даты закрытия и даты изм. статуса",
        "impact": "Графики за период",
        "focus_fields": ["close_date", "status_changed_at"],
    },
    {
        "key": "close_before_or_eq_open",
        "category": "critical",
        "title": "Дата закрытия ≤ даты открытия",
        "impact": "Сроки / ИТ-блоки",
        "focus_fields": ["open_date", "close_date"],
    },
    {
        "key": "closed_missing_open_date",
        "category": "critical",
        "title": "Закрыта без даты открытия",
        "impact": "Средний срок закрытия",
        "focus_fields": ["open_date"],
    },
    {
        "key": "cancel_missing_date",
        "category": "critical",
        "title": "Отмена без даты изменения статуса",
        "impact": "Статусы / ИТ-блоки",
        "focus_fields": ["status_changed_at"],
    },
    {
        "key": "hold_missing_date",
        "category": "critical",
        "title": "Hold без даты изменения статуса",
        "impact": "ИТ-блоки / Дни в работе",
        "focus_fields": ["status_changed_at"],
    },
    {
        "key": "open_missing_recruiter",
        "category": "critical",
        "title": "Открытая вакансия без рекрутера",
        "impact": "Загрузка рекрутеров",
        "focus_fields": ["recruiter_id"],
    },
    {
        "key": "invalid_quantity",
        "category": "critical",
        "title": "Количество вакансий < 1",
        "impact": "Конверсия JO",
        "focus_fields": ["quantity"],
    },
    {
        "key": "anomalous_date_year",
        "category": "critical",
        "title": "Аномальный год в датах",
        "impact": "Периоды / Сроки",
        "focus_fields": ["open_date", "close_date", "status_changed_at"],
    },
    # --- Category 2: metrics (6 checks) ---
    {
        "key": "closed_without_offer_made",
        "category": "metrics",
        "title": "Закрыта с 0 в «Оффер сделан»",
        "impact": "JO Rate / Воронка",
        "focus_fields": ["__reports__"],
    },
    {
        "key": "funnel_order_violation",
        "category": "metrics",
        "title": "Нарушен порядок цифр в воронке",
        "impact": "Воронка найма",
        "focus_fields": ["__reports__"],
    },
    {
        "key": "candidate_sync_mismatch",
        "category": "metrics",
        "title": "Рассинхрон статуса вакансии и финалиста",
        "impact": "Финалисты / Загрузка",
        "focus_fields": ["status_id", "candidate_name", "__candidates__"],
    },
    {
        "key": "anomalous_salary",
        "category": "metrics",
        "title": "Аномальная зарплата (Gross)",
        "impact": "Медианная ЗП",
        "focus_fields": ["salary_gross"],
    },
    {
        "key": "finalist_rejection_invalid",
        "category": "metrics",
        "title": "Отказ финалисту без причины или вне справочника",
        "impact": "Причины отказа финалисту",
        "focus_fields": ["finalist_rejection_reason", "__candidates__"],
    },
    {
        "key": "offer_rejection_invalid",
        "category": "metrics",
        "title": "Отказ от оффера без причины или вне справочника",
        "impact": "Причины отказа от оффера",
        "focus_fields": ["offer_rejection_reason", "__candidates__"],
    },
    # --- Category 3: missing (8 checks) ---
    {
        "key": "missing_block",
        "category": "missing",
        "title": "Не указан ИТ-блок",
        "impact": "По ИТ-блокам",
        "focus_fields": ["block_id"],
    },
    {
        "key": "closed_missing_recruiter",
        "category": "missing",
        "title": "Закрыта без рекрутера",
        "impact": "Закрытые по рекрутерам",
        "focus_fields": ["recruiter_id"],
    },
    {
        "key": "closed_missing_source",
        "category": "missing",
        "title": "Закрыта без источника найма",
        "impact": "Источник найма",
        "focus_fields": ["source_id"],
    },
    {
        "key": "closed_missing_candidate_company",
        "category": "missing",
        "title": "Закрыта без компании кандидата",
        "impact": "Топ-15 компаний",
        "focus_fields": ["candidate_company"],
    },
    {
        "key": "closed_missing_salary",
        "category": "missing",
        "title": "Закрыта без зарплаты (Gross)",
        "impact": "Медианная ЗП",
        "focus_fields": ["salary_gross"],
    },
    {
        "key": "missing_it_role_or_level",
        "category": "missing",
        "title": "Не указана ИТ-роль или уровень",
        "impact": "Сроки / Уровни",
        "focus_fields": ["it_role_id", "level_id"],
    },
    {
        "key": "missing_replacement_or_employment",
        "category": "missing",
        "title": "Не указана «Новая / Замена» или вид занятости",
        "impact": "Структура вакансий",
        "focus_fields": ["replacement_type_id", "employment_type_id"],
    },
    {
        "key": "missing_transfer_or_ex_employee",
        "category": "missing",
        "title": "Нет типа внутр. перевода или бывшего сотрудника",
        "impact": "Детализация вакансий",
        "focus_fields": ["internal_transfer_id", "ex_employee_name"],
    },
]

# Проверки, которые рекрутер реально может исправить сам (без дат, количества, назначения рекрутера и старых отчётов)
RECRUITER_ALLOWED_CHECK_KEYS: frozenset[str] = frozenset({
    "candidate_sync_mismatch",
    "anomalous_salary",
    "finalist_rejection_invalid",
    "offer_rejection_invalid",
    "missing_block",
    "closed_missing_source",
    "closed_missing_candidate_company",
    "closed_missing_salary",
    "missing_it_role_or_level",
    "missing_replacement_or_employment",
    "missing_transfer_or_ex_employee",
})

# Безопасные поля заявки (не относящиеся к кандидату/финалисту), которые рекрутер может дозаполнять в закрытой / отменённой / Hold вакансии
RECRUITER_TERMINAL_VACANCY_SAFE_FIELDS: frozenset[str] = frozenset({
    "block_id",
    "project_id",
    "it_role_id",
    "level_id",
    "employment_type_id",
    "replacement_type_id",
    "ex_employee_name",
    "feasibility_id",
    "unit_id",
    "iqhr_link",
    "admin_manager_id",
    "team_lead_text",
})

# Поля финалиста / кандидата: рекрутер НЕ может редактировать их напрямую в карточке вакансии
# на статусах Открыта / активных этапах / Отмена / Hold, а на Закрыта — СТРОГО только если
# по конкретному полю сработало замечание Контроля данных.
RECRUITER_CANDIDATE_FIELDS: frozenset[str] = frozenset({
    "candidate_name",
    "candidate_company",
    "source_id",
    "internal_transfer_id",
    "salary_gross",
    "city_text",
    "recommender_name",
    "offer_rejection_reason",
    "finalist_rejection_reason",
})

# Совокупный список безопасных полей для обратной совместимости импортов
RECRUITER_CLOSED_SAFE_FIELDS: frozenset[str] = (
    RECRUITER_TERMINAL_VACANCY_SAFE_FIELDS | RECRUITER_CANDIDATE_FIELDS
)


async def get_recruiter_flagged_closed_fields(db: AsyncSession, vacancy: Vacancy) -> set[str]:
    """
    Возвращает поля кандидата/финалиста на закрытой вакансии, по которым реально сработала
    проверка Контроля данных (только их рекрутер может исправить в закрытой вакансии).
    """
    from routers.dashboards_router import _dict_map

    flagged: set[str] = set()

    # 1. Закрыта без ФИО кандидата (candidate_sync_mismatch)
    if not (vacancy.candidate_name or "").strip():
        flagged.add("candidate_name")

    # 2. Закрыта без источника найма (closed_missing_source)
    if vacancy.source_id is None:
        flagged.add("source_id")

    # 3. Закрыта без компании кандидата (closed_missing_candidate_company)
    if not (vacancy.candidate_company or "").strip():
        flagged.add("candidate_company")

    # 4. Закрыта без ЗП или аномальная ЗП (closed_missing_salary / anomalous_salary)
    if (
        vacancy.salary_gross is None
        or vacancy.salary_gross <= 0
        or vacancy.salary_gross < MIN_SALARY_GROSS
        or vacancy.salary_gross > MAX_SALARY_GROSS
    ):
        flagged.add("salary_gross")

    # 5. Источник «Внутренний перевод» без типа перевода (missing_transfer_or_ex_employee)
    if vacancy.source_id is not None and vacancy.internal_transfer_id is None:
        source_map = await _dict_map(db, DictionaryType.SOURCE)
        src_val = (source_map.get(vacancy.source_id) or "").strip().lower()
        if "внутренний перевод" in src_val:
            flagged.add("internal_transfer_id")

    # 6. Причины отказа вне справочника (offer_rejection_invalid / finalist_rejection_invalid)
    if (vacancy.offer_rejection_reason or "").strip():
        offer_map = await _dict_map(db, DictionaryType.OFFER_REJECTION_REASON)
        allowed = {v.strip().casefold() for v in offer_map.values() if v and v.strip()}
        if allowed and any(tok.casefold() not in allowed for tok in _split_reasons(vacancy.offer_rejection_reason)):
            flagged.add("offer_rejection_reason")

    if (vacancy.finalist_rejection_reason or "").strip():
        fin_map = await _dict_map(db, DictionaryType.FINALIST_REJECTION_REASON)
        allowed_fin = {v.strip().casefold() for v in fin_map.values() if v and v.strip()}
        if allowed_fin and any(tok.casefold() not in allowed_fin for tok in _split_reasons(vacancy.finalist_rejection_reason)):
            flagged.add("finalist_rejection_reason")

    return flagged


def _fmt_date(d: Optional[_date]) -> str:
    if not d:
        return "—"
    return d.strftime("%d.%m.%Y")


def _fmt_rub(val: int) -> str:
    return f"{val:,}".replace(",", " ") + " ₽"


def _split_reasons(raw: Optional[str]) -> list[str]:
    if not raw or not raw.strip():
        return []
    return [tok.strip() for tok in raw.split(",") if tok.strip()]


def _event_in_period(ev_date: Optional[_date], dt_start: Optional[_date], dt_end: Optional[_date]) -> bool:
    if not dt_start and not dt_end:
        return True
    if not ev_date:
        return True
    if dt_start and ev_date < dt_start:
        return False
    if dt_end and ev_date > dt_end:
        return False
    return True


async def run_data_quality_checks(
    db: AsyncSession,
    flt: dict[str, Any],
    *,
    recruiter_scope_id: Optional[int] = None,
    recruiter_mode: bool = False,
) -> dict[str, Any]:
    """
    Выполняет проверки качества данных по вакансиям, отчётам и финалистам
    с учётом активных фильтров дашбордов и роли пользователя.
    """
    from routers.dashboards_router import (
        UNSPECIFIED_ID,
        _compute_effective_status,
        _dict_map,
        _get_vacancy_recruiter_ids,
        _load_active_delegations,
        _load_hold_intervals,
        _load_recruiters_lookup,
        _local_today,
        _matches_id_filter,
        _matches_vac_tokens,
        _report_in_period,
        _to_local_date,
    )

    dt_start: Optional[_date] = flt["dt_start"]
    dt_end: Optional[_date] = flt["dt_end"]
    f_it_roles = flt["f_it_roles"]
    f_levels = flt["f_levels"]
    f_admin_mgrs = flt["f_admin_mgrs"]
    f_projects = flt["f_projects"]
    f_recruiters = flt["f_recruiters"]
    f_blocks = flt["f_blocks"]
    f_statuses = flt["f_statuses"]
    f_sources = flt["f_sources"]
    f_replacement_types = flt["f_replacement_types"]
    f_employment_types = flt["f_employment_types"]
    f_vac_tokens = flt["f_vac_tokens"]

    status_map = await _dict_map(db, DictionaryType.VACANCY_STATUS)
    source_map = await _dict_map(db, DictionaryType.SOURCE)
    block_map = await _dict_map(db, DictionaryType.BLOCK)
    replacement_map = await _dict_map(db, DictionaryType.REPLACEMENT_TYPE)
    offer_rejection_map = await _dict_map(db, DictionaryType.OFFER_REJECTION_REASON)
    finalist_rejection_map = await _dict_map(db, DictionaryType.FINALIST_REJECTION_REASON)

    allowed_offer_reasons = {
        val.strip().casefold()
        for val in offer_rejection_map.values()
        if val and val.strip()
    }
    allowed_finalist_reasons = {
        val.strip().casefold()
        for val in finalist_rejection_map.values()
        if val and val.strip()
    }

    all_vacs = (
        await db.execute(
            select(
                Vacancy.id,
                Vacancy.vacancy_id,
                Vacancy.position_name,
                Vacancy.status_id,
                Vacancy.source_id,
                Vacancy.internal_transfer_id,
                Vacancy.block_id,
                Vacancy.project_id,
                Vacancy.it_role_id,
                Vacancy.level_id,
                Vacancy.admin_manager_id,
                Vacancy.recruiter_id,
                Vacancy.co_recruiter_id,
                Vacancy.candidate_name,
                Vacancy.candidate_company,
                Vacancy.ex_employee_name,
                Vacancy.open_date,
                Vacancy.close_date,
                Vacancy.status_changed_at,
                Vacancy.replacement_type_id,
                Vacancy.employment_type_id,
                Vacancy.salary_gross,
                Vacancy.quantity,
                Vacancy.offer_rejection_reason,
                Vacancy.finalist_rejection_reason,
                Vacancy.offer_accepted_cnt,
            ).order_by(Vacancy.id.desc())
        )
    ).all()

    all_pk_strs = {str(v.id) for v in all_vacs}
    hold_intervals = await _load_hold_intervals(db)
    today = _local_today()
    max_reasonable_year = today.year + 1
    cutoff_date = dt_end or today
    active_delegations = await _load_active_delegations(db, cutoff_date)
    user_name_map, _ = await _load_recruiters_lookup(db, all_vacs, active_delegations)

    allowed_status_names: Optional[set[str]] = (
        {status_map[sid] for sid in f_statuses if sid in status_map}
        if f_statuses
        else None
    )
    allow_unspecified_status = (not f_statuses) or (UNSPECIFIED_ID in f_statuses)

    # Filter vacancies identically to dashboards_router, while preserving vacancies whose
    # missing status/date caused _compute_effective_status to return None so critical
    # checks (missing_status, closed_missing_both_dates, cancel_missing_date) surface them.
    vacs_eval: list[tuple[Any, Optional[str], Optional[str]]] = []
    for v in all_vacs:
        if getattr(v, "quantity", 1) == 0.001:
            continue
        if recruiter_scope_id is not None:
            if v.recruiter_id != recruiter_scope_id and v.co_recruiter_id != recruiter_scope_id:
                continue
        if f_vac_tokens and not _matches_vac_tokens(v, f_vac_tokens, all_pk_strs):
            continue
        if not _matches_id_filter(v.it_role_id, f_it_roles):
            continue
        if not _matches_id_filter(v.level_id, f_levels):
            continue
        if not _matches_id_filter(v.admin_manager_id, f_admin_mgrs):
            continue
        if not _matches_id_filter(v.project_id, f_projects):
            continue
        if recruiter_scope_id is None and not _matches_id_filter(v.recruiter_id, f_recruiters):
            continue
        if not _matches_id_filter(v.block_id, f_blocks):
            continue
        if not _matches_id_filter(v.source_id, f_sources):
            continue
        if not _matches_id_filter(v.replacement_type_id, f_replacement_types):
            continue
        if not _matches_id_filter(v.employment_type_id, f_employment_types):
            continue

        raw_st = status_map.get(v.status_id) if v.status_id is not None else None
        eff_st = _compute_effective_status(v, dt_start, dt_end, status_map, hold_intervals)

        if eff_st is None:
            # Respect open_date <= dt_end when period is set
            if dt_end and v.open_date and v.open_date > dt_end:
                continue
            if raw_st is None:
                if not allow_unspecified_status:
                    continue
                vacs_eval.append((v, None, None))
            elif raw_st == "Закрыта" and v.close_date is None and v.status_changed_at is None:
                if allowed_status_names is not None and "Закрыта" not in allowed_status_names:
                    continue
                vacs_eval.append((v, "Закрыта", raw_st))
            elif raw_st == "Отмена" and v.status_changed_at is None and v.close_date is None:
                if allowed_status_names is not None and "Отмена" not in allowed_status_names:
                    continue
                vacs_eval.append((v, "Отмена", raw_st))
            else:
                # Legitimately ended before dt_start
                continue
        else:
            if allowed_status_names is not None and eff_st not in allowed_status_names:
                continue
            vacs_eval.append((v, eff_st, raw_st))

    checked_vac_ids = [v.id for v, _, _ in vacs_eval]

    reports_by_vac: dict[int, list] = defaultdict(list)
    events_by_vac: dict[int, list] = defaultdict(list)

    if checked_vac_ids:
        rep_rows = (
            await db.execute(
                select(
                    WeeklyReport.id,
                    WeeklyReport.vacancy_id,
                    WeeklyReport.resumes_sent,
                    WeeklyReport.candidates_agreed,
                    WeeklyReport.interviews_conducted,
                    WeeklyReport.offer_made,
                    WeeklyReport.offer_accepted,
                    WeeklyReport.offer_rejection_reason,
                    WeeklyReport.week_start,
                    WeeklyReport.year,
                    WeeklyReport.week_number,
                ).where(WeeklyReport.vacancy_id.in_(checked_vac_ids))
            )
        ).all()
        for r in rep_rows:
            reports_by_vac[r.vacancy_id].append(r)

        ev_rows = (
            await db.execute(
                select(
                    VacancyCandidateEvent.id,
                    VacancyCandidateEvent.vacancy_id,
                    VacancyCandidateEvent.candidate_name,
                    VacancyCandidateEvent.stage,
                    VacancyCandidateEvent.offer_rejection_reason,
                    VacancyCandidateEvent.event_date,
                ).where(VacancyCandidateEvent.vacancy_id.in_(checked_vac_ids))
                .order_by(VacancyCandidateEvent.event_date.desc(), VacancyCandidateEvent.id.desc())
            )
        ).all()
        for ev in ev_rows:
            if ev.vacancy_id is not None:
                events_by_vac[ev.vacancy_id].append(ev)

    items_by_check: dict[str, list[dict[str, Any]]] = {c["key"]: [] for c in CHECK_DEFINITIONS}

    def add_issue(
        check_key: str,
        v: Any,
        display_status: Optional[str],
        detail: str,
        focus_fields: Optional[list[str]] = None,
    ) -> None:
        rec_name = user_name_map.get(v.recruiter_id) if v.recruiter_id else None
        blk_name = block_map.get(v.block_id) if v.block_id else None
        items_by_check[check_key].append(
            {
                "id": v.id,
                "vacancy_id": (str(v.vacancy_id).strip() if v.vacancy_id else str(v.id)),
                "position_name": v.position_name or "—",
                "status": display_status or "Не указан",
                "recruiter": rec_name or "—",
                "block": blk_name or "—",
                "detail": detail,
                "focus_fields": focus_fields,
            }
        )

    for v, st, raw_st in vacs_eval:
        status_changed_d = _to_local_date(v.status_changed_at)

        # 1. missing_status
        if v.status_id is None or v.status_id not in status_map:
            add_issue(
                "missing_status",
                v,
                None,
                "Статус не задан" if v.status_id is None else f"Статус ID={v.status_id} отсутствует в справочнике",
                ["status_id"],
            )

        # 2. closed_missing_close_date
        if st == "Закрыта" and v.close_date is None and status_changed_d is not None:
            add_issue(
                "closed_missing_close_date",
                v,
                st,
                f"Дата изм. статуса: {_fmt_date(status_changed_d)}, дата закрытия пуста",
                ["close_date"],
            )

        # 3. closed_missing_both_dates
        if st == "Закрыта" and v.close_date is None and status_changed_d is None:
            add_issue(
                "closed_missing_both_dates",
                v,
                st,
                "Пустые дата закрытия и дата изм. статуса",
                ["close_date", "status_changed_at"],
            )

        # 4. close_before_or_eq_open
        if v.open_date is not None and v.close_date is not None and v.close_date <= v.open_date:
            add_issue(
                "close_before_or_eq_open",
                v,
                st,
                f"Открыта {_fmt_date(v.open_date)}, закрыта {_fmt_date(v.close_date)}",
                ["open_date", "close_date"],
            )

        # 5. closed_missing_open_date
        if st == "Закрыта" and v.open_date is None:
            add_issue(
                "closed_missing_open_date",
                v,
                st,
                "Нет даты открытия — исключена из расчёта среднего срока",
                ["open_date"],
            )

        # 6. cancel_missing_date
        if st == "Отмена" and status_changed_d is None and v.close_date is None:
            add_issue(
                "cancel_missing_date",
                v,
                st,
                "Нет даты отмены — не попадает в графики за период",
                ["status_changed_at"],
            )

        # 7. hold_missing_date
        if st == "Hold" and status_changed_d is None:
            add_issue(
                "hold_missing_date",
                v,
                st,
                "Нет даты перевода в Hold",
                ["status_changed_at"],
            )

        # 8. open_missing_recruiter
        if st is not None and st not in INACTIVE_TERMINAL_STATUSES:
            rec_ids = _get_vacancy_recruiter_ids(v, active_delegations)
            if not rec_ids:
                add_issue(
                    "open_missing_recruiter",
                    v,
                    st,
                    f"Статус «{st}», рекрутер не назначен",
                    ["recruiter_id"],
                )

        # 9. invalid_quantity (< 1 или пусто; 1 и больше — корректно)
        if v.quantity is None or v.quantity < 1:
            add_issue(
                "invalid_quantity",
                v,
                st,
                f"Количество: {v.quantity if v.quantity is not None else 'пусто'} (должно быть ≥ 1)",
                ["quantity"],
            )

        # 10. anomalous_date_year
        bad_dates: list[str] = []
        bad_date_fields: list[str] = []
        for fname, label, dval in (
            ("open_date", "Открыта", v.open_date),
            ("close_date", "Закрыта", v.close_date),
            ("status_changed_at", "Изм. статуса", status_changed_d),
        ):
            if dval is not None and (dval.year < MIN_REASONABLE_YEAR or dval.year > max_reasonable_year):
                bad_dates.append(f"{label}: {_fmt_date(dval)}")
                bad_date_fields.append(fname)
        if bad_dates:
            add_issue(
                "anomalous_date_year",
                v,
                st,
                "; ".join(bad_dates),
                bad_date_fields,
            )

        # --- Category 2: metrics ---
        v_reps = reports_by_vac.get(v.id, [])
        all_sent = sum(r.resumes_sent or 0 for r in v_reps)
        all_agreed = sum(r.candidates_agreed or 0 for r in v_reps)
        all_interviews = sum(r.interviews_conducted or 0 for r in v_reps)
        all_offer_made = sum(r.offer_made or 0 for r in v_reps)
        all_offer_accepted = sum(r.offer_accepted or 0 for r in v_reps)

        # 11. closed_without_offer_made
        if st == "Закрыта" and all_offer_made <= 0:
            add_issue(
                "closed_without_offer_made",
                v,
                st,
                "Сумма «Оффер сделан» по отчётам = 0",
                ["__reports__"],
            )

        # 12. funnel_order_violation
        funnel_reasons: list[str] = []
        if any(
            (r.resumes_sent or 0) < 0
            or (r.candidates_agreed or 0) < 0
            or (r.interviews_conducted or 0) < 0
            or (r.offer_made or 0) < 0
            or (r.offer_accepted or 0) < 0
            for r in v_reps
        ):
            funnel_reasons.append("отрицательные значения в отчётах")
        if all_offer_accepted > all_offer_made:
            funnel_reasons.append(f"принято офферов ({all_offer_accepted}) > сделано ({all_offer_made})")
        if all_agreed > all_sent and all_agreed > 0:
            funnel_reasons.append(f"одобрено ({all_agreed}) > передано ({all_sent})")
        if all_interviews > all_agreed and all_interviews > 0:
            funnel_reasons.append(f"собеседований ({all_interviews}) > одобрено ({all_agreed})")
        if st == "Закрыта" and all_sent == 0 and all_agreed == 0 and all_interviews == 0:
            funnel_reasons.append("закрыта с нулевой воронкой (0 резюме / 0 собеседований)")
        if funnel_reasons:
            add_issue(
                "funnel_order_violation",
                v,
                st,
                "; ".join(funnel_reasons),
                ["__reports__"],
            )

        # 13. candidate_sync_mismatch (uses live raw_st against live candidate fields/events)
        v_events = events_by_vac.get(v.id, [])
        active_events = [e for e in v_events if e.stage not in TERMINAL_EVENT_STAGES]
        cand_name = (v.candidate_name or "").strip()
        if raw_st in NON_FINALIST_VACANCY_STATUSES and active_events:
            if not (recruiter_mode and raw_st in ("Hold", "Отмена")):
                first_ev = active_events[0]
                extra = f" (+{len(active_events) - 1})" if len(active_events) > 1 else ""
                add_issue(
                    "candidate_sync_mismatch",
                    v,
                    raw_st,
                    f"Статус «{raw_st}», но есть активный финалист: {first_ev.candidate_name} ({first_ev.stage}){extra}",
                    ["status_id", "candidate_name", "__candidates__"],
                )
        elif raw_st in VACANCY_CANDIDATE_STAGES:
            if not cand_name and not active_events:
                add_issue(
                    "candidate_sync_mismatch",
                    v,
                    raw_st,
                    f"Статус «{raw_st}», но нет ФИО кандидата и активного события",
                    ["status_id", "candidate_name", "__candidates__"],
                )
            elif not cand_name:
                add_issue(
                    "candidate_sync_mismatch",
                    v,
                    raw_st,
                    f"Статус «{raw_st}», но не заполнено ФИО кандидата в вакансии",
                    ["candidate_name", "__candidates__"],
                )
            elif not active_events:
                add_issue(
                    "candidate_sync_mismatch",
                    v,
                    raw_st,
                    f"Статус «{raw_st}», но нет активного кандидата в «Финалистах и офферах»",
                    ["status_id", "__candidates__"],
                )
        elif raw_st == "Закрыта" and not cand_name:
            add_issue(
                "candidate_sync_mismatch",
                v,
                raw_st,
                "Статус «Закрыта», но не заполнено ФИО кандидата",
                ["candidate_name", "__candidates__"],
            )

        # 14. anomalous_salary (для рекрутера не показываем на Hold / Отмена, где кандидатские поля заблокированы)
        if not (recruiter_mode and raw_st in ("Hold", "Отмена")) and (
            v.salary_gross is not None and v.salary_gross != 0 and (
                v.salary_gross < MIN_SALARY_GROSS or v.salary_gross > MAX_SALARY_GROSS
            )
        ):
            add_issue(
                "anomalous_salary",
                v,
                st,
                f"ЗП Gross: {_fmt_rub(v.salary_gross)} (норма 20 000 – 3 000 000 ₽)",
                ["salary_gross"],
            )

        # 15. finalist_rejection_invalid
        fin_issues: list[str] = []
        for ev in v_events:
            if ev.stage not in FINALIST_REJECTION_STAGES:
                continue
            if not _event_in_period(ev.event_date, dt_start, dt_end):
                continue
            tokens = _split_reasons(ev.offer_rejection_reason)
            if not tokens:
                fin_issues.append(f"{ev.candidate_name}: не указана причина")
            else:
                bad = [t for t in tokens if t.casefold() not in allowed_finalist_reasons]
                if bad:
                    fin_issues.append(f"{ev.candidate_name}: вне справочника («{', '.join(bad)}»)")
        vac_fin_tokens = _split_reasons(v.finalist_rejection_reason)
        if vac_fin_tokens:
            bad_vac_fin = [t for t in vac_fin_tokens if t.casefold() not in allowed_finalist_reasons]
            if bad_vac_fin:
                fin_issues.append(f"В вакансии вне справочника: «{', '.join(bad_vac_fin)}»")
        if fin_issues and not (recruiter_mode and raw_st in ("Hold", "Отмена")):
            add_issue(
                "finalist_rejection_invalid",
                v,
                st,
                "; ".join(fin_issues),
                ["finalist_rejection_reason", "__candidates__"],
            )

        # 16. offer_rejection_invalid
        off_issues: list[str] = []
        for ev in v_events:
            if ev.stage != OFFER_REJECTION_STAGE:
                continue
            if not _event_in_period(ev.event_date, dt_start, dt_end):
                continue
            tokens = _split_reasons(ev.offer_rejection_reason)
            if not tokens:
                off_issues.append(f"{ev.candidate_name}: не указана причина")
            else:
                bad = [t for t in tokens if t.casefold() not in allowed_offer_reasons]
                if bad:
                    off_issues.append(f"{ev.candidate_name}: вне справочника («{', '.join(bad)}»)")
        # Check weekly report & vacancy offer_rejection_reason values against dictionary
        bad_rep_reasons: list[str] = []
        for r in v_reps:
            if not _report_in_period(r, dt_start, dt_end):
                continue
            for tok in _split_reasons(r.offer_rejection_reason):
                if tok.casefold() not in allowed_offer_reasons and tok not in bad_rep_reasons:
                    bad_rep_reasons.append(tok)
        if bad_rep_reasons:
            off_issues.append(f"В отчётах вне справочника: «{', '.join(bad_rep_reasons)}»")
        bad_vac_off = [
            tok for tok in _split_reasons(v.offer_rejection_reason)
            if tok.casefold() not in allowed_offer_reasons
        ]
        if bad_vac_off:
            off_issues.append(f"В вакансии вне справочника: «{', '.join(bad_vac_off)}»")
        if off_issues and not (recruiter_mode and raw_st in ("Hold", "Отмена")):
            off_focus = ["offer_rejection_reason", "__candidates__"]
            if bad_rep_reasons:
                off_focus.append("__reports__")
            add_issue(
                "offer_rejection_invalid",
                v,
                st,
                "; ".join(off_issues),
                off_focus,
            )

        # --- Category 3: missing ---

        # 17. missing_block
        if v.block_id is None:
            add_issue(
                "missing_block",
                v,
                st,
                "ИТ-блок не выбран",
                ["block_id"],
            )

        # 18. closed_missing_recruiter
        if st == "Закрыта" and v.recruiter_id is None:
            add_issue(
                "closed_missing_recruiter",
                v,
                st,
                "Не указан основной рекрутер",
                ["recruiter_id"],
            )

        # 19. closed_missing_source
        if st == "Закрыта" and v.source_id is None:
            add_issue(
                "closed_missing_source",
                v,
                st,
                "Не указан источник найма",
                ["source_id"],
            )

        # 20. closed_missing_candidate_company
        if st == "Закрыта" and not (v.candidate_company or "").strip():
            add_issue(
                "closed_missing_candidate_company",
                v,
                st,
                "Не заполнена компания кандидата",
                ["candidate_company"],
            )

        # 21. closed_missing_salary
        if st == "Закрыта" and (v.salary_gross is None or v.salary_gross <= 0):
            add_issue(
                "closed_missing_salary",
                v,
                st,
                "Не указана зарплата (Gross)",
                ["salary_gross"],
            )

        # 22. missing_it_role_or_level
        if v.it_role_id is None or v.level_id is None:
            missing_parts = []
            ff = []
            if v.it_role_id is None:
                missing_parts.append("ИТ-роль")
                ff.append("it_role_id")
            if v.level_id is None:
                missing_parts.append("уровень")
                ff.append("level_id")
            add_issue(
                "missing_it_role_or_level",
                v,
                st,
                f"Не указано: {', '.join(missing_parts)}",
                ff,
            )

        # 23. missing_replacement_or_employment
        if v.replacement_type_id is None or v.employment_type_id is None:
            missing_parts = []
            ff = []
            if v.replacement_type_id is None:
                missing_parts.append("тип вакансии")
                ff.append("replacement_type_id")
            if v.employment_type_id is None:
                missing_parts.append("вид занятости")
                ff.append("employment_type_id")
            add_issue(
                "missing_replacement_or_employment",
                v,
                st,
                f"Не указано: {', '.join(missing_parts)}",
                ff,
            )

        # 24. missing_transfer_or_ex_employee
        src_val = (source_map.get(v.source_id) or "").strip().lower() if v.source_id else ""
        rep_val = (replacement_map.get(v.replacement_type_id) or "").strip().lower() if v.replacement_type_id else ""
        miss_transfer = (
            ("внутренний перевод" in src_val)
            and (v.internal_transfer_id is None)
            and not (recruiter_mode and raw_st in ("Hold", "Отмена"))
        )
        miss_ex = (rep_val == "замена") and not (v.ex_employee_name or "").strip()
        if miss_transfer or miss_ex:
            parts = []
            ff = []
            if miss_transfer:
                parts.append("тип внутреннего перевода")
                ff.append("internal_transfer_id")
            if miss_ex:
                parts.append("ФИО бывшего сотрудника")
                ff.append("ex_employee_name")
            add_issue(
                "missing_transfer_or_ex_employee",
                v,
                st,
                f"Не заполнено: {', '.join(parts)}",
                ff,
            )

    checks_out: list[dict[str, Any]] = []
    by_category = {"critical": 0, "metrics": 0, "missing": 0}
    affected_vac_ids: set[int] = set()
    total_issues = 0
    checks_with_issues = 0

    active_defs = (
        [c for c in CHECK_DEFINITIONS if c["key"] in RECRUITER_ALLOWED_CHECK_KEYS]
        if recruiter_mode
        else CHECK_DEFINITIONS
    )

    for cdef in active_defs:
        key = cdef["key"]
        cat = cdef["category"]
        items = items_by_check[key]
        cnt = len(items)
        total_issues += cnt
        by_category[cat] += cnt
        if cnt > 0:
            checks_with_issues += 1
            for it in items:
                affected_vac_ids.add(it["id"])
        checks_out.append(
            {
                "key": key,
                "category": cat,
                "title": cdef["title"],
                "impact": cdef["impact"],
                "focus_fields": cdef["focus_fields"],
                "count": cnt,
                "items": items,
            }
        )

    return {
        "role_mode": "recruiter" if recruiter_mode else "admin",
        "summary": {
            "total_issues": total_issues,
            "affected_vacancies": len(affected_vac_ids),
            "checked_vacancies": len(vacs_eval),
            "checks_with_issues": checks_with_issues,
            "total_checks": len(active_defs),
            "by_category": by_category,
        },
        "checks": checks_out,
    }
