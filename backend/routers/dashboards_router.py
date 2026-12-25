from __future__ import annotations

import os
from collections import Counter, defaultdict
from datetime import date as _date, datetime as _datetime, timedelta, timezone as _timezone
from io import BytesIO
from typing import Optional

from fastapi import APIRouter, Depends, Query, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

from database import get_db
from models import Vacancy, WeeklyReport, Dictionary, DictionaryType, User, UserRole, VacancyHistory, VacancyDelegation, VacancyCandidateEvent
from auth import get_current_user
from services.working_days_service import calculate_net_working_days
from fastapi_cache.decorator import cache

router = APIRouter(prefix="/dashboards", tags=["Дашборды"])


def _local_today() -> _date:
    try:
        import zoneinfo
        tz = zoneinfo.ZoneInfo(os.environ.get("APP_TIMEZONE", "Europe/Moscow"))
        return _datetime.now(tz).date()
    except Exception:
        return (_datetime.now(_timezone.utc) + timedelta(hours=3)).date()


def _local_week_monday() -> _date:
    today = _local_today()
    return today - timedelta(days=today.weekday())


def _to_local_date(val) -> Optional[_date]:
    if val is None:
        return None
    if isinstance(val, _datetime):
        try:
            import zoneinfo
            tz = zoneinfo.ZoneInfo(os.environ.get("APP_TIMEZONE", "Europe/Moscow"))
            if val.tzinfo is None:
                val = val.replace(tzinfo=_timezone.utc)
            return val.astimezone(tz).date()
        except Exception:
            if val.tzinfo is None:
                return (val + timedelta(hours=3)).date()
            return val.astimezone(_timezone(timedelta(hours=3))).date()
    if isinstance(val, _date):
        return val
    return None


async def _dict_map(db: AsyncSession, dtype: DictionaryType) -> dict:
    rows = (await db.execute(
        select(Dictionary.id, Dictionary.value).where(Dictionary.type == dtype)
    )).all()
    return {r.id: r.value for r in rows}


UNSPECIFIED_ID = 0
UNSPECIFIED_LABEL = "Без указания"


def _parse_ids(raw: Optional[str]) -> Optional[list[int]]:
    if not raw:
        return None
    try:
        return [int(x.strip()) for x in raw.split(",") if x.strip()]
    except ValueError:
        return None


def _matches_id_filter(val: Optional[int], selected_ids: Optional[list[int]]) -> bool:
    if not selected_ids:
        return True
    if val is None:
        return UNSPECIFIED_ID in selected_ids
    return val in selected_ids


def _parse_dashboard_filters(
    start_date: Optional[str],
    end_date: Optional[str],
    it_role_ids: Optional[str],
    level_ids: Optional[str],
    admin_manager_ids: Optional[str],
    project_ids: Optional[str],
    recruiter_ids: Optional[str],
    block_ids: Optional[str],
    status_ids: Optional[str],
    vacancy_ids: Optional[str],
    block_id: Optional[int],
    project_id: Optional[int],
    source_ids: Optional[str] = None,
    replacement_type_ids: Optional[str] = None,
    employment_type_ids: Optional[str] = None,
) -> dict:
    dt_start: Optional[_date] = None
    dt_end: Optional[_date] = None
    try:
        if start_date:
            dt_start = _date.fromisoformat(start_date)
        if end_date:
            dt_end = _date.fromisoformat(end_date)
        if dt_start and dt_end and dt_start > dt_end:
            dt_start, dt_end = dt_end, dt_start
    except ValueError:
        pass

    f_blocks = _parse_ids(block_ids)
    f_projects = _parse_ids(project_ids)
    if block_id is not None and not f_blocks:
        f_blocks = [block_id]
    if project_id is not None and not f_projects:
        f_projects = [project_id]

    return {
        "dt_start": dt_start,
        "dt_end": dt_end,
        "f_it_roles": _parse_ids(it_role_ids),
        "f_levels": _parse_ids(level_ids),
        "f_admin_mgrs": _parse_ids(admin_manager_ids),
        "f_projects": f_projects,
        "f_recruiters": _parse_ids(recruiter_ids),
        "f_blocks": f_blocks,
        "f_statuses": _parse_ids(status_ids),
        "f_sources": _parse_ids(source_ids),
        "f_replacement_types": _parse_ids(replacement_type_ids),
        "f_employment_types": _parse_ids(employment_type_ids),
        "f_vac_tokens": set(x.strip() for x in vacancy_ids.split(",") if x.strip()) if vacancy_ids else None,
    }


async def _load_hold_intervals(db: AsyncSession) -> dict[int, list[tuple[Optional[_date], _date]]]:
    """
    Восстанавливает интервалы [hold_start, hold_exit) нахождения вакансий в статусе Hold
    из таблицы VacancyHistory в хронологическом порядке (в локальной таймзоне).
    """
    import json as _json
    hist_hold_rows = (await db.execute(
        select(
            VacancyHistory.vacancy_id,
            VacancyHistory.created_at,
            VacancyHistory.changes,
        ).where(
            VacancyHistory.changes.ilike('%Hold%'),
            VacancyHistory.action_type == "UPDATE",
        ).order_by(VacancyHistory.created_at.asc(), VacancyHistory.id.asc())
    )).all()

    pending_start: dict[int, Optional[_date]] = {}
    intervals: dict[int, list[tuple[Optional[_date], _date]]] = defaultdict(list)

    for hr in hist_hold_rows:
        if hr.vacancy_id is None:
            continue
        try:
            ch = _json.loads(hr.changes) if isinstance(hr.changes, str) else hr.changes
            if not isinstance(ch, dict):
                continue
            st_ch = ch.get("Статус вакансии") or ch.get("status")
            if not isinstance(st_ch, dict):
                continue
            old_val = (st_ch.get("old") or "").strip()
            new_val = (st_ch.get("new") or "").strip()
            rec_d = _to_local_date(hr.created_at)
            if rec_d is None:
                continue

            if new_val == "Hold" and old_val != "Hold":
                pending_start[hr.vacancy_id] = rec_d
            elif old_val == "Hold" and new_val != "Hold":
                h_start = pending_start.pop(hr.vacancy_id, None)
                if h_start is None or h_start < rec_d:
                    intervals[hr.vacancy_id].append((h_start, rec_d))
        except Exception:
            pass

    return intervals


def _was_on_hold_at(
    v_id: int,
    cutoff: _date,
    hold_intervals: dict[int, list[tuple[Optional[_date], _date]]],
) -> bool:
    for h_start, h_end in hold_intervals.get(v_id, ()):
        if cutoff < h_end and (h_start is None or h_start <= cutoff):
            return True
    return False


def _compute_effective_status(
    v,
    dt_start: Optional[_date],
    dt_end: Optional[_date],
    status_map: dict[int, str],
    hold_intervals: dict[int, list[tuple[Optional[_date], _date]]],
) -> Optional[str]:
    if getattr(v, "quantity", 1) == 0.001:
        return None
    if dt_end and v.open_date and v.open_date > dt_end:
        return None

    st_name = status_map.get(v.status_id)
    if not st_name:
        return None
    if not dt_start and not dt_end:
        return st_name

    # Если вакансия находилась в Hold на дату среза dt_end по истории переходов
    if dt_end and _was_on_hold_at(v.id, dt_end, hold_intervals):
        return "Hold"

    if st_name == "Закрыта":
        c_date = v.close_date or _to_local_date(v.status_changed_at)
        if not c_date:
            return None
        if dt_start and c_date < dt_start:
            return None
        if dt_end and c_date > dt_end:
            return "Открыта"
        return "Закрыта"

    if st_name == "Отмена":
        c_date = _to_local_date(v.status_changed_at) or v.close_date
        if not c_date:
            # Отменённая вакансия без даты отмены не должна превращаться в «Открыта»
            return None
        if dt_start and c_date < dt_start:
            return None
        if dt_end and c_date > dt_end:
            return "Открыта"
        return "Отмена"

    if st_name == "Hold":
        h_date = _to_local_date(v.status_changed_at)
        if dt_end and h_date and h_date > dt_end:
            return "Открыта"
        return "Hold"

    return st_name


def _matches_vac_tokens(v, f_vac_tokens: set[str], all_pk_strs: set[str]) -> bool:
    v_pk = str(v.id)
    v_ext = str(v.vacancy_id).strip() if v.vacancy_id else ""
    for tok in f_vac_tokens:
        if tok in all_pk_strs:
            if v_pk == tok:
                return True
        elif v_ext and v_ext == tok:
            return True
    return False


async def _load_active_delegations(db: AsyncSession, cutoff: _date) -> dict[int, list[int]]:
    """
    Загружает активные делегирования (замещения на время отпуска) на дату среза cutoff.
    """
    rows = (await db.execute(
        select(VacancyDelegation.vacancy_id, VacancyDelegation.delegated_to_id)
        .where(
            VacancyDelegation.is_active == True,
            VacancyDelegation.start_date <= cutoff,
            VacancyDelegation.end_date >= cutoff,
        )
    )).all()
    res: dict[int, list[int]] = defaultdict(list)
    for r in rows:
        if r.delegated_to_id and r.delegated_to_id not in res[r.vacancy_id]:
            res[r.vacancy_id].append(r.delegated_to_id)
    return res


def _get_vacancy_recruiter_ids(v, active_delegations: dict[int, list[int]]) -> list[int]:
    """
    Возвращает упорядоченный список уникальных ID всех рекрутеров по вакансии
    для блока «Загрузка рекрутеров»: основной + доп. (со-рекрутер) + замещающие (делегирование).
    """
    ids: list[int] = []
    if getattr(v, "recruiter_id", None):
        ids.append(v.recruiter_id)
    if getattr(v, "co_recruiter_id", None) and v.co_recruiter_id not in ids:
        ids.append(v.co_recruiter_id)
    for del_uid in active_delegations.get(v.id, ()):
        if del_uid not in ids:
            ids.append(del_uid)
    return ids


async def _load_recruiters_lookup(
    db: AsyncSession,
    all_vacs,
    active_delegations: Optional[dict[int, list[int]]] = None,
) -> tuple[dict[int, str], list[dict]]:
    rows = (await db.execute(select(User.id, User.full_name, User.is_active))).all()
    user_name_map = {r.id: r.full_name for r in rows}
    assigned_ids = set()
    for v in all_vacs:
        if v.recruiter_id:
            assigned_ids.add(v.recruiter_id)
        if getattr(v, "co_recruiter_id", None):
            assigned_ids.add(v.co_recruiter_id)
        if active_delegations:
            assigned_ids.update(active_delegations.get(v.id, ()))
    recruiters_opts = sorted(
        [
            {"id": r.id, "value": r.full_name}
            for r in rows
            if r.is_active or r.id in assigned_ids
        ],
        key=lambda x: x["value"],
    )
    return user_name_map, recruiters_opts


def _get_report_week_start(r) -> Optional[_date]:
    if getattr(r, "week_start", None):
        return r.week_start
    if getattr(r, "year", None) and getattr(r, "week_number", None):
        try:
            return _date.fromisocalendar(r.year, r.week_number, 1)
        except ValueError:
            return None
    return None


def _report_in_period(r, dt_start: Optional[_date], dt_end: Optional[_date]) -> bool:
    if not dt_start and not dt_end:
        return True
    rep_d = _get_report_week_start(r)
    if not rep_d:
        return False
    if dt_start and rep_d < dt_start:
        return False
    if dt_end and rep_d > dt_end:
        return False
    return True


def _calculate_recruiter_load(
    vacs,
    user_name_map: dict[int, str],
    status_map: dict[int, str],
    eff_status_fn=None,
    active_delegations: Optional[dict[int, list[int]]] = None,
    f_recruiters: Optional[list[int]] = None,
):
    week_monday = _local_week_monday()
    week_sunday = week_monday + timedelta(days=6)
    ACTIVE_STATUSES = [
        "Выход",
        "Открыта",
        "Оффер",
        "Подготовка документов",
        "Преоффер",
        "Проверка СБ",
        "Согласование фин условий",
    ]
    INACTIVE_TERMINAL = {"Закрыта", "Hold", "Отмена"}
    deleg_map = active_delegations or {}

    recruiter_matrix_map: dict[str, dict] = {}
    for v in vacs:
        rec_ids = _get_vacancy_recruiter_ids(v, deleg_map)
        if not rec_ids:
            continue

        cur_st = status_map.get(v.status_id)
        eff_st = eff_status_fn(v) if eff_status_fn else cur_st
        if not eff_st or eff_st in INACTIVE_TERMINAL:
            continue

        s_name = cur_st if (cur_st and cur_st in ACTIVE_STATUSES) else "Открыта"

        is_new_this_week = (
            s_name == "Открыта"
            and v.open_date is not None
            and (week_monday <= v.open_date <= week_sunday)
        )

        for uid in rec_ids:
            if f_recruiters and uid not in f_recruiters:
                continue
            name = user_name_map.get(uid, f"ID {uid}")
            if name not in recruiter_matrix_map:
                recruiter_matrix_map[name] = {
                    "recruiter": name,
                    "exit": 0,
                    "open": 0,
                    "offer": 0,
                    "docs_prep": 0,
                    "preoffer": 0,
                    "security_check": 0,
                    "fin_approval": 0,
                    "new_this_week": 0,
                    "total_open": 0,
                }
            entry = recruiter_matrix_map[name]
            entry["total_open"] += 1

            if is_new_this_week:
                entry["new_this_week"] += 1
            elif s_name == "Выход":
                entry["exit"] += 1
            elif s_name == "Открыта":
                entry["open"] += 1
            elif s_name == "Оффер":
                entry["offer"] += 1
            elif s_name == "Подготовка документов":
                entry["docs_prep"] += 1
            elif s_name == "Преоффер":
                entry["preoffer"] += 1
            elif s_name == "Проверка СБ":
                entry["security_check"] += 1
            elif s_name == "Согласование фин условий":
                entry["fin_approval"] += 1

    recruiter_load_matrix = sorted(
        [data for data in recruiter_matrix_map.values() if data["total_open"] > 0],
        key=lambda x: x["recruiter"],
    )

    totals = {
        "recruiter": "Итого",
        "exit": sum(r["exit"] for r in recruiter_load_matrix),
        "open": sum(r["open"] for r in recruiter_load_matrix),
        "offer": sum(r["offer"] for r in recruiter_load_matrix),
        "docs_prep": sum(r["docs_prep"] for r in recruiter_load_matrix),
        "preoffer": sum(r["preoffer"] for r in recruiter_load_matrix),
        "security_check": sum(r["security_check"] for r in recruiter_load_matrix),
        "fin_approval": sum(r["fin_approval"] for r in recruiter_load_matrix),
        "new_this_week": sum(r["new_this_week"] for r in recruiter_load_matrix),
        "total_open": sum(r["total_open"] for r in recruiter_load_matrix),
    }

    return recruiter_load_matrix, totals


def _get_recruiter_heatmap_hex(val: int, max_val: int) -> str:
    if not val or val <= 0:
        return "FFFFFF"
    import math
    max_v = max(max_val or 1, 10)
    t = min(1.0, max(0.0, val / max_v))
    factor = math.pow(t, 0.65)
    r = 255
    g = round(255 - factor * 85)
    b = round(255 - factor * 215)
    return f"{r:02X}{g:02X}{b:02X}"


def generate_recruiter_load_excel(matrix: list[dict], totals: dict) -> BytesIO:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Загрузка рекрутеров"
    ws.views.sheetView[0].showGridLines = True

    # 1. Заголовок таблицы (A1:J1)
    ws.merge_cells("A1:J1")
    t_cell = ws["A1"]
    t_cell.value = "Всего активных вакансий в работе у рекрутера"
    t_cell.font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    t_cell.fill = PatternFill(start_color="1677FF", end_color="1677FF", fill_type="solid")
    t_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    # 2. Шапка колонок
    headers = [
        "рекрутер",
        "Выход",
        "Открыта",
        "Оффер",
        "Подготовка документов",
        "Преоффер",
        "Проверка СБ",
        "Согласование фин условий",
        "Новые вакансии за текущую отчетную неделю",
        "Всего открыто на сегодня",
    ]
    thin_border_side = Side(style="thin", color="CCCCCC")
    data_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)

    for col_idx, h in enumerate(headers, 1):
        c = ws.cell(row=2, column=col_idx, value=h)
        c.font = Font(name="Calibri", size=9, bold=True, color="FFFFFF")
        c.fill = PatternFill(start_color="595959", end_color="595959", fill_type="solid")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[2].height = 36

    max_total_open = totals.get("total_open", 100)
    fields = ["exit", "open", "offer", "docs_prep", "preoffer", "security_check", "fin_approval", "new_this_week", "total_open"]

    for row_idx, r in enumerate(matrix, 3):
        ws.row_dimensions[row_idx].height = 20
        c_rec = ws.cell(row=row_idx, column=1, value=r["recruiter"])
        c_rec.font = Font(name="Calibri", size=10)
        c_rec.alignment = Alignment(horizontal="left", vertical="center")
        c_rec.border = data_border

        for col_idx, fld in enumerate(fields, 2):
            val = r.get(fld, 0)
            cell = ws.cell(row=row_idx, column=col_idx, value=val if val > 0 else "")
            cell.font = Font(name="Calibri", size=10, bold=(fld == "total_open"))
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = data_border
            if fld == "total_open":
                hex_fill = _get_recruiter_heatmap_hex(val, max_total_open)
                cell.fill = PatternFill(start_color=hex_fill, end_color=hex_fill, fill_type="solid")

    # Итоговая строка
    tot_row = len(matrix) + 3
    ws.row_dimensions[tot_row].height = 22
    double_bottom_border = Border(
        top=Side(style="thin", color="000000"),
        bottom=Side(style="double", color="000000"),
        left=thin_border_side,
        right=thin_border_side,
    )

    c_tot_label = ws.cell(row=tot_row, column=1, value="Итого")
    c_tot_label.font = Font(name="Calibri", size=10, bold=True)
    c_tot_label.alignment = Alignment(horizontal="left", vertical="center")
    c_tot_label.border = double_bottom_border

    for col_idx, fld in enumerate(fields, 2):
        val = totals.get(fld, 0)
        cell = ws.cell(row=tot_row, column=col_idx, value=val if val > 0 else "")
        cell.font = Font(name="Calibri", size=10, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = double_bottom_border
        if fld == "total_open":
            hex_tot = _get_recruiter_heatmap_hex(val, max_total_open)
            cell.fill = PatternFill(start_color=hex_tot, end_color=hex_tot, fill_type="solid")

    col_widths = {1: 24, 2: 12, 3: 12, 4: 12, 5: 16, 6: 13, 7: 14, 8: 18, 9: 20, 10: 16}
    for col_idx, width in col_widths.items():
        ws.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = width

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


_CLOSED_MONTH_FULL_RU = [
    "Январь", "Февраль", "Март",
    "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь",
    "Октябрь", "Ноябрь", "Декабрь",
]
_CLOSED_MONTH_SHORT_RU = [
    "Янв", "Фев", "Мар",
    "Апр", "Май", "Июн",
    "Июл", "Авг", "Сен",
    "Окт", "Ноя", "Дек",
]


def _calculate_closed_by_recruiter(
    vacs,
    user_name_map: dict[int, str],
    eff_status_fn,
    dt_start: Optional[_date] = None,
    dt_end: Optional[_date] = None,
) -> dict:
    """
    Закрытые вакансии по основному рекрутеру с помесячной и квартальной разбивкой по годам.
    Учитывается только основной рекрутер (без дублирования на доп. рекрутеров),
    чтобы строка «Итого» точно совпадала с общим числом закрытых вакансий.
    """
    today_local = _local_today()
    UNASSIGNED_LABEL = "Без рекрутера"

    # year -> recruiter_name -> [12 month counts]
    year_rec_months: dict[int, dict[str, list[int]]] = {}
    for v in vacs:
        if eff_status_fn(v) != "Закрыта" or not v.close_date:
            continue
        y = v.close_date.year
        m_idx = v.close_date.month - 1
        rec_name = user_name_map.get(v.recruiter_id, f"ID {v.recruiter_id}") if v.recruiter_id else UNASSIGNED_LABEL
        rec_map = year_rec_months.setdefault(y, {})
        if rec_name not in rec_map:
            rec_map[rec_name] = [0] * 12
        rec_map[rec_name][m_idx] += 1

    years = sorted(year_rec_months.keys(), reverse=True)
    if dt_end or dt_start:
        pref_year = (dt_end or dt_start).year
    else:
        pref_year = today_local.year

    if pref_year in year_rec_months:
        default_year = pref_year
    elif years:
        default_year = years[0]
    else:
        default_year = pref_year

    default_quarter = "all"
    if dt_start and dt_end and dt_start.year == dt_end.year:
        q_start = (dt_start.month - 1) // 3 + 1
        q_end = (dt_end.month - 1) // 3 + 1
        if q_start == q_end:
            default_quarter = f"Q{q_start}"

    def _rec_sort_key(item: dict) -> tuple:
        name = item["recruiter"]
        return (1 if name == UNASSIGNED_LABEL else 0, name.lower())

    by_year: dict[str, dict] = {}
    for y in years:
        rec_map = year_rec_months[y]
        rows = []
        tot_months = [0] * 12
        for rec_name, m_arr in rec_map.items():
            q_arr = [
                sum(m_arr[0:3]),
                sum(m_arr[3:6]),
                sum(m_arr[6:9]),
                sum(m_arr[9:12]),
            ]
            total_y = sum(m_arr)
            if total_y <= 0:
                continue
            for idx in range(12):
                tot_months[idx] += m_arr[idx]
            rows.append({
                "recruiter": rec_name,
                "months": m_arr,
                "quarters": q_arr,
                "total": total_y,
            })
        rows.sort(key=_rec_sort_key)
        tot_quarters = [
            sum(tot_months[0:3]),
            sum(tot_months[3:6]),
            sum(tot_months[6:9]),
            sum(tot_months[9:12]),
        ]
        by_year[str(y)] = {
            "rows": rows,
            "totals": {
                "recruiter": "Итого",
                "months": tot_months,
                "quarters": tot_quarters,
                "total": sum(tot_months),
            },
        }

    return {
        "default_year": default_year,
        "default_quarter": default_quarter,
        "years": years,
        "by_year": by_year,
    }


def generate_closed_by_recruiter_excel(
    data: dict,
    year: Optional[int] = None,
    quarter: Optional[str] = "all",
) -> BytesIO:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Закрытые по рекрутерам"
    ws.views.sheetView[0].showGridLines = True

    q_norm = (quarter or "all").strip().upper()
    if q_norm not in ("Q1", "Q2", "Q3", "Q4"):
        q_norm = "ALL"

    target_year = year or data.get("default_year") or _local_today().year
    year_block = (data.get("by_year") or {}).get(str(target_year))
    if not year_block and data.get("years"):
        target_year = data["years"][0]
        year_block = data["by_year"].get(str(target_year))

    rows_raw = (year_block or {}).get("rows", [])
    totals_raw = (year_block or {}).get("totals", {
        "recruiter": "Итого", "months": [0] * 12, "quarters": [0] * 4, "total": 0,
    })

    if q_norm in ("Q1", "Q2", "Q3", "Q4"):
        q_idx = int(q_norm[1]) - 1
        m_indices = [q_idx * 3, q_idx * 3 + 1, q_idx * 3 + 2]
        headers = ["ФИО рекрутера"] + [_CLOSED_MONTH_FULL_RU[m] for m in m_indices] + [f"{q_idx + 1}Q"]
        title_text = f"Закрытые вакансии по рекрутерам — {target_year} ({q_idx + 1}Q)"
        filtered_rows = [r for r in rows_raw if (r["quarters"][q_idx] or 0) > 0]
        summary_col_indices = {5}
    else:
        headers = [
            "ФИО рекрутера",
            "Янв", "Фев", "Мар", "1Q",
            "Апр", "Май", "Июн", "2Q",
            "Июл", "Авг", "Сен", "3Q",
            "Окт", "Ноя", "Дек", "4Q",
            "Итого за год",
        ]
        title_text = f"Закрытые вакансии по рекрутерам — {target_year}"
        filtered_rows = rows_raw
        summary_col_indices = {5, 9, 13, 17, 18}

    total_cols = len(headers)
    end_col_letter = openpyxl.utils.get_column_letter(total_cols)
    ws.merge_cells(f"A1:{end_col_letter}1")
    t_cell = ws["A1"]
    t_cell.value = title_text
    t_cell.font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    t_cell.fill = PatternFill(start_color="1677FF", end_color="1677FF", fill_type="solid")
    t_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    thin_side = Side(style="thin", color="CCCCCC")
    data_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    double_bottom_border = Border(
        top=Side(style="thin", color="000000"),
        bottom=Side(style="double", color="000000"),
        left=thin_side,
        right=thin_side,
    )
    q_fill = PatternFill(start_color="F0F5FF", end_color="F0F5FF", fill_type="solid")
    yr_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")

    for col_idx, h in enumerate(headers, 1):
        c = ws.cell(row=2, column=col_idx, value=h)
        c.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill(
            start_color="1677FF" if col_idx in summary_col_indices else "595959",
            end_color="1677FF" if col_idx in summary_col_indices else "595959",
            fill_type="solid",
        )
        c.alignment = Alignment(horizontal="center" if col_idx > 1 else "left", vertical="center", wrap_text=True)
        c.border = data_border
    ws.row_dimensions[2].height = 26

    def _row_values(entry: dict) -> list[int]:
        if q_norm in ("Q1", "Q2", "Q3", "Q4"):
            q_i = int(q_norm[1]) - 1
            m_ids = [q_i * 3, q_i * 3 + 1, q_i * 3 + 2]
            return [entry["months"][m] for m in m_ids] + [entry["quarters"][q_i]]
        vals = []
        for q_i in range(4):
            for m in range(q_i * 3, q_i * 3 + 3):
                vals.append(entry["months"][m])
            vals.append(entry["quarters"][q_i])
        vals.append(entry["total"])
        return vals

    for row_idx, r in enumerate(filtered_rows, 3):
        ws.row_dimensions[row_idx].height = 20
        c_rec = ws.cell(row=row_idx, column=1, value=r["recruiter"])
        c_rec.font = Font(name="Calibri", size=10)
        c_rec.alignment = Alignment(horizontal="left", vertical="center")
        c_rec.border = data_border

        for col_idx, val in enumerate(_row_values(r), 2):
            is_sum = col_idx in summary_col_indices
            cell = ws.cell(row=row_idx, column=col_idx, value=val if (val > 0 or is_sum) else 0)
            cell.font = Font(name="Calibri", size=10, bold=is_sum)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = data_border
            if col_idx == total_cols and q_norm == "ALL":
                cell.fill = yr_fill
            elif is_sum:
                cell.fill = q_fill

    tot_row = len(filtered_rows) + 3
    ws.row_dimensions[tot_row].height = 22
    c_tot_lbl = ws.cell(row=tot_row, column=1, value="Итого")
    c_tot_lbl.font = Font(name="Calibri", size=10, bold=True)
    c_tot_lbl.alignment = Alignment(horizontal="left", vertical="center")
    c_tot_lbl.border = double_bottom_border

    for col_idx, val in enumerate(_row_values(totals_raw), 2):
        is_sum = col_idx in summary_col_indices
        cell = ws.cell(row=tot_row, column=col_idx, value=val)
        cell.font = Font(name="Calibri", size=10, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = double_bottom_border
        if col_idx == total_cols and q_norm == "ALL":
            cell.fill = yr_fill
        elif is_sum:
            cell.fill = q_fill

    ws.column_dimensions["A"].width = 28
    for col_idx in range(2, total_cols + 1):
        letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[letter].width = 14 if (col_idx == total_cols and q_norm == "ALL") else (12 if q_norm != "ALL" else 7.5)

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


IVAKHIN_PREFERRED_BLOCKS = [
    "эксплуатация",
    "блокразвитиеит",
    "блокдиджитал",
    "прочее",
    "ауп",
    "рткит+",
    "комкластер",
    "рдпру",
]


def _ivakhin_block_sort_key(item: dict) -> tuple:
    name = (item.get("block") or "").strip()
    norm = name.lower().replace(" ", "").replace("-", "")
    for idx, target in enumerate(IVAKHIN_PREFERRED_BLOCKS):
        if norm == target or norm.rstrip("+") == target.rstrip("+"):
            return (0, idx, name.lower())
    return (1, 0, name.lower())


def _calculate_ivakhin_statuses(
    vacs,
    block_map: dict[int, str],
    status_map: dict[int, str],
    hold_intervals: dict[int, list[tuple[Optional[_date], _date]]],
    dt_start: Optional[_date],
    dt_end: Optional[_date],
    allowed_status_names: Optional[set[str]] = None,
) -> list[dict]:
    import calendar
    now = _local_today()

    if not dt_start and not dt_end:
        curr_year = now.year
        months = [(curr_year, m) for m in range(1, 13)]
    else:
        end_y = dt_end.year if dt_end else now.year
        end_m = dt_end.month if dt_end else (now.month if end_y == now.year else 12)
        start_y = dt_start.year if dt_start else end_y
        start_m = dt_start.month if dt_start else 1
        months = []
        y, m = start_y, start_m
        while (y < end_y) or (y == end_y and m <= end_m):
            months.append((y, m))
            m += 1
            if m > 12:
                m = 1
                y += 1

    MONTH_NAMES_RU = {
        1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
        5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
        9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь"
    }

    result = []
    multiple_years = len({y for y, _ in months}) > 1

    for y, m in months:
        m_start = _date(y, m, 1)
        last_day = calendar.monthrange(y, m)[1]
        m_end = _date(y, m, last_day)

        eff_m_start = max(m_start, dt_start) if (dt_start and dt_start > m_start) else m_start
        eff_m_end = min(m_end, dt_end) if (dt_end and dt_end < m_end) else m_end
        if eff_m_start > eff_m_end:
            continue

        m_short = MONTH_NAMES_RU.get(m, str(m))
        m_label = f"{m_short} {y}" if multiple_years else m_short

        block_counts = defaultdict(lambda: {"open": 0, "closed": 0, "hold": 0, "cancel": 0})
        m_open = 0
        m_closed = 0
        m_hold = 0
        m_cancel = 0

        for v in vacs:
            eff = _compute_effective_status(v, eff_m_start, eff_m_end, status_map, hold_intervals)
            if eff is None:
                continue
            if allowed_status_names is not None and eff not in allowed_status_names:
                continue

            b_name = block_map.get(v.block_id, "Не указан") if v.block_id else "Не указан"

            if eff == "Закрыта":
                block_counts[b_name]["closed"] += 1
                m_closed += 1
            elif eff == "Отмена":
                block_counts[b_name]["cancel"] += 1
                m_cancel += 1
            elif eff == "Hold":
                block_counts[b_name]["hold"] += 1
                m_hold += 1
            else:
                block_counts[b_name]["open"] += 1
                m_open += 1

        m_total_val = m_open + m_hold

        if not dt_start and not dt_end and (m_open + m_closed + m_hold + m_cancel == 0) and (y > now.year or (y == now.year and m > now.month)):
            continue

        blocks_list = []
        for b_name, s in block_counts.items():
            b_total = s["open"] + s["hold"]
            if s["open"] > 0 or s["closed"] > 0 or s["hold"] > 0 or s["cancel"] > 0:
                blocks_list.append({
                    "id": f"{y}-{m:02d}_{b_name}",
                    "block": b_name,
                    "open": s["open"],
                    "closed": s["closed"],
                    "hold": s["hold"],
                    "cancel": s["cancel"],
                    "total": b_total,
                })

        blocks_list.sort(key=_ivakhin_block_sort_key)

        result.append({
            "id": f"{y}-{m:02d}",
            "month": m_label,
            "month_short": m_short,
            "year": y,
            "month_num": m,
            "open": m_open,
            "closed": m_closed,
            "hold": m_hold,
            "cancel": m_cancel,
            "total": m_total_val,
            "blocks": blocks_list,
        })

    return result


def generate_ivakhin_statuses_excel(months_data: list[dict]) -> BytesIO:
    wb = openpyxl.Workbook()

    # Лист 1: Детализация по блокам с группировкой (как в Excel)
    ws1 = wb.active
    ws1.title = "Детализация по блокам"
    ws1.views.sheetView[0].showGridLines = True
    ws1.sheet_properties.outlinePr.summaryBelow = True

    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    month_total_fill = PatternFill(start_color="DCE6F1", end_color="DCE6F1", fill_type="solid")
    bold_font = Font(name="Calibri", size=11, bold=True)
    regular_font = Font(name="Calibri", size=11)

    thin_side = Side(style="thin", color="D9D9D9")
    thin_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    total_border = Border(
        left=thin_side,
        right=thin_side,
        top=Side(style="thin", color="366092"),
        bottom=Side(style="thin", color="366092"),
    )
    double_border = Border(
        left=thin_side,
        right=thin_side,
        top=Side(style="thin", color="366092"),
        bottom=Side(style="double", color="366092"),
    )

    headers = ["Месяц", "Ит Блок", "Открыто", "Закрыто", "Hold", "Отмена", "Всего вакансий"]
    ws1.row_dimensions[1].height = 24
    for col_idx, h in enumerate(headers, 1):
        cell = ws1.cell(row=1, column=col_idx, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center" if col_idx > 2 else "left", vertical="center")
        cell.border = thin_border

    current_row = 2
    for m in months_data:
        m_name = m.get("month_short") or m.get("month")
        blocks = m.get("blocks", [])

        for b in blocks:
            ws1.row_dimensions[current_row].height = 20
            ws1.row_dimensions[current_row].outlineLevel = 1

            c1 = ws1.cell(row=current_row, column=1, value=m_name)
            c2 = ws1.cell(row=current_row, column=2, value=b["block"])
            c3 = ws1.cell(row=current_row, column=3, value=b["open"])
            c4 = ws1.cell(row=current_row, column=4, value=b["closed"])
            c5 = ws1.cell(row=current_row, column=5, value=b["hold"])
            c6 = ws1.cell(row=current_row, column=6, value=b["cancel"])
            c7 = ws1.cell(row=current_row, column=7, value=b["total"])

            for c in [c1, c2]:
                c.font = regular_font
                c.alignment = Alignment(horizontal="left", vertical="center")
                c.border = thin_border
            for c in [c3, c4, c5, c6, c7]:
                c.font = regular_font
                c.alignment = Alignment(horizontal="right", vertical="center")
                c.border = thin_border
            current_row += 1

        ws1.row_dimensions[current_row].height = 22
        t1 = ws1.cell(row=current_row, column=1, value=m_name)
        t2 = ws1.cell(row=current_row, column=2, value="")
        t3 = ws1.cell(row=current_row, column=3, value=m["open"])
        t4 = ws1.cell(row=current_row, column=4, value=m["closed"])
        t5 = ws1.cell(row=current_row, column=5, value=m["hold"])
        t6 = ws1.cell(row=current_row, column=6, value=m["cancel"])
        t7 = ws1.cell(row=current_row, column=7, value=m["total"])

        for c in [t1, t2]:
            c.font = bold_font
            c.fill = month_total_fill
            c.alignment = Alignment(horizontal="left", vertical="center")
            c.border = total_border
        for c in [t3, t4, t5, t6, t7]:
            c.font = bold_font
            c.fill = month_total_fill
            c.alignment = Alignment(horizontal="right", vertical="center")
            c.border = total_border
        current_row += 1

    ws1.auto_filter.ref = f"A1:G{current_row - 1}"
    for ci, w in enumerate([16, 30, 14, 14, 14, 14, 18], 1):
        ws1.column_dimensions[openpyxl.utils.get_column_letter(ci)].width = w

    # Лист 2: Свод по месяцам (итоги прописываются снизу подряд, точно как в example_dorabotka_3.jpg)
    ws2 = wb.create_sheet(title="Свод по месяцам")
    ws2.views.sheetView[0].showGridLines = True
    ws2.row_dimensions[1].height = 24
    for col_idx, h in enumerate(headers, 1):
        cell = ws2.cell(row=1, column=col_idx, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center" if col_idx > 2 else "left", vertical="center")
        cell.border = thin_border

    curr_row2 = 2
    tot_open = sum(m.get("open", 0) for m in months_data)
    tot_closed = sum(m.get("closed", 0) for m in months_data)
    tot_hold = sum(m.get("hold", 0) for m in months_data)
    tot_cancel = sum(m.get("cancel", 0) for m in months_data)
    tot_total = tot_open + tot_hold

    for m in months_data:
        m_name = m.get("month_short") or m.get("month")
        ws2.row_dimensions[curr_row2].height = 21

        c1 = ws2.cell(row=curr_row2, column=1, value=m_name)
        c2 = ws2.cell(row=curr_row2, column=2, value="")
        c3 = ws2.cell(row=curr_row2, column=3, value=m.get("open", 0))
        c4 = ws2.cell(row=curr_row2, column=4, value=m.get("closed", 0))
        c5 = ws2.cell(row=curr_row2, column=5, value=m.get("hold", 0))
        c6 = ws2.cell(row=curr_row2, column=6, value=m.get("cancel", 0))
        c7 = ws2.cell(row=curr_row2, column=7, value=m.get("total", 0))

        for c in [c1, c2]:
            c.font = regular_font
            c.alignment = Alignment(horizontal="left", vertical="center")
            c.border = thin_border
        for c in [c3, c4, c5, c6, c7]:
            c.font = regular_font
            c.alignment = Alignment(horizontal="right", vertical="center")
            c.border = thin_border
        curr_row2 += 1

    # Итоговая строка за период
    ws2.row_dimensions[curr_row2].height = 24
    t1 = ws2.cell(row=curr_row2, column=1, value="Итого")
    t2 = ws2.cell(row=curr_row2, column=2, value="")
    t3 = ws2.cell(row=curr_row2, column=3, value=tot_open)
    t4 = ws2.cell(row=curr_row2, column=4, value=tot_closed)
    t5 = ws2.cell(row=curr_row2, column=5, value=tot_hold)
    t6 = ws2.cell(row=curr_row2, column=6, value=tot_cancel)
    t7 = ws2.cell(row=curr_row2, column=7, value=tot_total)

    for c in [t1, t2]:
        c.font = bold_font
        c.fill = month_total_fill
        c.alignment = Alignment(horizontal="left", vertical="center")
        c.border = double_border
    for c in [t3, t4, t5, t6, t7]:
        c.font = bold_font
        c.fill = month_total_fill
        c.alignment = Alignment(horizontal="right", vertical="center")
        c.border = double_border

    ws2.auto_filter.ref = f"A1:G{curr_row2}"
    for ci, w in enumerate([16, 30, 14, 14, 14, 14, 18], 1):
        ws2.column_dimensions[openpyxl.utils.get_column_letter(ci)].width = w

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output

@router.get("/metrics")
@cache(expire=30, namespace="dashboards")
async def get_dashboard_metrics(
    start_date:         Optional[str] = Query(None),
    end_date:           Optional[str] = Query(None),
    it_role_ids:        Optional[str] = Query(None),
    level_ids:          Optional[str] = Query(None),
    admin_manager_ids:  Optional[str] = Query(None),
    project_ids:        Optional[str] = Query(None),
    recruiter_ids:      Optional[str] = Query(None),
    block_ids:          Optional[str] = Query(None),
    status_ids:         Optional[str] = Query(None),
    source_ids:         Optional[str] = Query(None),
    replacement_type_ids: Optional[str] = Query(None),
    employment_type_ids: Optional[str] = Query(None),
    vacancy_ids:        Optional[str] = Query(None),
    group_by:           str           = Query("it_role"),
    block_id:           Optional[int] = Query(None),
    project_id:         Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.ADMIN, UserRole.SUPERADMIN, UserRole.RECRUITER):
        raise HTTPException(
            status_code=403,
            detail="Недостаточно прав для просмотра дашбордов",
        )

    is_recruiter = current_user.role == UserRole.RECRUITER

    flt = _parse_dashboard_filters(
        start_date, end_date, it_role_ids, level_ids, admin_manager_ids,
        project_ids, None if is_recruiter else recruiter_ids, block_ids, status_ids, vacancy_ids,
        block_id, project_id, source_ids, replacement_type_ids, employment_type_ids,
    )
    dt_start = flt["dt_start"]
    dt_end = flt["dt_end"]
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

    status_map      = await _dict_map(db, DictionaryType.VACANCY_STATUS)
    source_map      = await _dict_map(db, DictionaryType.SOURCE)
    block_map       = await _dict_map(db, DictionaryType.BLOCK)
    project_map     = await _dict_map(db, DictionaryType.PROJECT)
    it_role_map     = await _dict_map(db, DictionaryType.IT_ROLE)
    level_map       = await _dict_map(db, DictionaryType.SPECIALIST_LEVEL)
    admin_mgr_map   = await _dict_map(db, DictionaryType.ADMIN_MANAGER)
    replacement_map = await _dict_map(db, DictionaryType.REPLACEMENT_TYPE)
    employment_map  = await _dict_map(db, DictionaryType.EMPLOYMENT_TYPE)

    closed_ids = {k for k, v in status_map.items() if v == "Закрыта"}
    exit_ids   = {k for k, v in status_map.items() if v == "Выход"}

    all_vacs = (await db.execute(
        select(
            Vacancy.id, Vacancy.vacancy_id, Vacancy.status_id, Vacancy.source_id,
            Vacancy.block_id, Vacancy.project_id,
            Vacancy.it_role_id, Vacancy.level_id,
            Vacancy.admin_manager_id, Vacancy.recruiter_id,
            Vacancy.co_recruiter_id,
            Vacancy.candidate_company,
            Vacancy.open_date, Vacancy.close_date,
            Vacancy.status_changed_at,
            Vacancy.replacement_type_id, Vacancy.employment_type_id,
            Vacancy.salary_gross, Vacancy.quantity,
            Vacancy.offer_rejection_reason,
            Vacancy.offer_accepted_cnt,
        )
    )).all()

    if is_recruiter:
        all_vacs = [
            v for v in all_vacs
            if v.recruiter_id == current_user.id or v.co_recruiter_id == current_user.id
        ]

    all_pk_strs = {str(v.id) for v in all_vacs}
    hold_intervals = await _load_hold_intervals(db)
    cutoff_date = dt_end or _local_today()
    active_delegations = await _load_active_delegations(db, cutoff_date)

    eff_status_cache = {
        v.id: _compute_effective_status(v, dt_start, dt_end, status_map, hold_intervals)
        for v in all_vacs
    }

    def get_effective_status(v) -> Optional[str]:
        return eff_status_cache.get(v.id)

    allowed_status_names: Optional[set[str]] = (
        {status_map[sid] for sid in f_statuses if sid in status_map}
        if f_statuses else None
    )

    def matches_filters(v, exclude_field: Optional[str] = None) -> bool:
        eff_st = get_effective_status(v)
        if eff_st is None:
            return False
        if exclude_field != "vacancy" and f_vac_tokens:
            if not _matches_vac_tokens(v, f_vac_tokens, all_pk_strs):
                return False
        if exclude_field != "it_role" and not _matches_id_filter(v.it_role_id, f_it_roles):
            return False
        if exclude_field != "level" and not _matches_id_filter(v.level_id, f_levels):
            return False
        if exclude_field != "admin_manager" and not _matches_id_filter(v.admin_manager_id, f_admin_mgrs):
            return False
        if exclude_field != "project" and not _matches_id_filter(v.project_id, f_projects):
            return False
        if exclude_field != "recruiter" and not _matches_id_filter(v.recruiter_id, f_recruiters):
            return False
        if exclude_field != "block" and not _matches_id_filter(v.block_id, f_blocks):
            return False
        if exclude_field != "source" and not _matches_id_filter(v.source_id, f_sources):
            return False
        if exclude_field != "replacement_type" and not _matches_id_filter(v.replacement_type_id, f_replacement_types):
            return False
        if exclude_field != "employment_type" and not _matches_id_filter(v.employment_type_id, f_employment_types):
            return False
        if exclude_field != "status" and allowed_status_names is not None:
            if eff_st not in allowed_status_names:
                return False
        return True

    vacs = [v for v in all_vacs if matches_filters(v)]

    report_query = select(
        WeeklyReport.vacancy_id,
        WeeklyReport.resumes_sent,
        WeeklyReport.candidates_agreed,
        WeeklyReport.interviews_planned,
        WeeklyReport.interviews_conducted,
        WeeklyReport.offer_made,
        WeeklyReport.offer_accepted,
        WeeklyReport.offer_rejection_reason,
        WeeklyReport.week_start,
        WeeklyReport.year,
        WeeklyReport.week_number,
    )
    all_reports = (await db.execute(report_query)).all()

    reports_by_vac: dict = defaultdict(list)
    for r in all_reports:
        reports_by_vac[r.vacancy_id].append(r)

    final_vac_ids = {
        v.id for v in all_vacs
        if v.status_id in (closed_ids | exit_ids)
        and v.open_date and v.close_date
    }

    history_by_vac: dict[int, list] = defaultdict(list)
    if final_vac_ids:
        hist_rows = (await db.execute(
            select(
                VacancyHistory.vacancy_id,
                VacancyHistory.action_type,
                VacancyHistory.changes,
                VacancyHistory.created_at,
            ).where(
                VacancyHistory.vacancy_id.in_(final_vac_ids),
                VacancyHistory.action_type == "UPDATE",
            ).order_by(VacancyHistory.created_at)
        )).all()
        for r in hist_rows:
            history_by_vac[r.vacancy_id].append(r)

    # Chart 1: Источник найма (только закрытые)
    src_cnt: Counter = Counter()
    for v in vacs:
        if get_effective_status(v) == "Закрыта":
            label = source_map.get(v.source_id, "Не указан") if v.source_id else "Не указан"
            src_cnt[label] += 1
    total1 = sum(src_cnt.values()) or 1
    chart1 = sorted(
        [{"name": k, "value": cnt, "pct": round(cnt / total1 * 100, 1)}
         for k, cnt in src_cnt.items()],
        key=lambda x: -x["value"],
    )

    # Chart 2: Вакансии по статусам
    open_cnt = closed_cnt = hold_cnt = cancel_cnt = 0
    for v in vacs:
        eff = get_effective_status(v)
        if eff == "Закрыта":
            closed_cnt += 1
        elif eff == "Hold":
            hold_cnt += 1
        elif eff == "Отмена":
            cancel_cnt += 1
        else:
            open_cnt += 1

    chart2 = {
        "total":  open_cnt + closed_cnt + hold_cnt + cancel_cnt,
        "open":   open_cnt,
        "closed": closed_cnt,
        "hold":   hold_cnt,
        "cancel": cancel_cnt,
    }

    # Chart 3: Воронка найма (с учётом выбранного периода по неделям отчётов)
    vac_ids3 = {v.id for v in vacs}
    funnel: dict = defaultdict(int)
    for v_id in vac_ids3:
        for r in reports_by_vac.get(v_id, []):
            if not _report_in_period(r, dt_start, dt_end):
                continue
            funnel["resumes_sent"]         += r.resumes_sent         or 0
            funnel["candidates_agreed"]    += r.candidates_agreed    or 0
            funnel["interviews_conducted"] += r.interviews_conducted or 0
            funnel["offer_made"]           += r.offer_made           or 0
            funnel["offer_accepted"]       += r.offer_accepted       or 0

    closed_in_funnel = sum(1 for v in vacs if get_effective_status(v) == "Закрыта")
    if funnel["offer_accepted"] == 0:
        if not dt_start and not dt_end:
            funnel["offer_accepted"] = sum(v.offer_accepted_cnt or 0 for v in vacs)
        else:
            funnel["offer_accepted"] = sum(
                v.offer_accepted_cnt or 0 for v in vacs
                if get_effective_status(v) == "Закрыта"
            )
        if funnel["offer_accepted"] == 0 and closed_in_funnel > 0:
            funnel["offer_accepted"] = closed_in_funnel

    raw_stages = [
        ("Передано заказчику", funnel["resumes_sent"]),
        ("Резюме одобрено",    funnel["candidates_agreed"]),
        ("Собеседования",      funnel["interviews_conducted"]),
        ("Оффер сделан",       funnel["offer_made"]),
        ("Оффер принят",       funnel["offer_accepted"]),
        ("Закрыта",            closed_in_funnel),
    ]

    first_val = raw_stages[0][1] if raw_stages else 0
    chart3 = []
    for i, (stg_name, val) in enumerate(raw_stages):
        prev_val = raw_stages[i - 1][1] if i > 0 else val
        step_pct = round(val / prev_val * 100, 1) if prev_val > 0 else 0.0
        tot_pct  = round(val / first_val * 100, 1) if first_val > 0 else 0.0
        chart3.append({
            "stage": stg_name,
            "value": val,
            "conv_step": step_pct,
            "conv_total": tot_pct,
        })

    # Chart 4: Топ-15 компаний
    comp_cnt: Counter = Counter()
    for v in vacs:
        if get_effective_status(v) == "Закрыта" and v.candidate_company and v.candidate_company.strip():
            comp_cnt[v.candidate_company.strip()] += 1
    chart4 = [{"company": k, "value": cnt} for k, cnt in comp_cnt.most_common(15)]

    # Chart 5: Средний срок закрытия
    use_map    = it_role_map if group_by == "it_role" else level_map
    group_attr = "it_role_id" if group_by == "it_role" else "level_id"

    durations: dict = defaultdict(list)
    for v in vacs:
        if get_effective_status(v) != "Закрыта":
            continue
        if not v.close_date or not v.open_date:
            continue

        days = calculate_net_working_days(
            open_date=v.open_date,
            close_date=v.close_date,
            history_records=history_by_vac.get(v.id, []),
            status_map=status_map,
        )
        if days <= 0:
            continue

        gid   = getattr(v, group_attr)
        label = use_map.get(gid, "Не указано") if gid else "Не указано"
        durations[label].append(days)

    chart5 = sorted(
        [
            {"label": lbl, "avg_days": round(sum(vals) / len(vals), 1), "count": len(vals)}
            for lbl, vals in durations.items() if vals
        ],
        key=lambda x: -x["avg_days"],
    )

    # Chart 6: Детализация статусов (открытые по этапам + финальные)
    st_cnt: Counter = Counter()
    for v in vacs:
        eff = get_effective_status(v)
        if eff in ("Закрыта", "Hold", "Отмена"):
            st_name = eff
        else:
            cur_st = status_map.get(v.status_id)
            if cur_st in ("Закрыта", "Hold", "Отмена") or not cur_st:
                st_name = "Открыта"
            else:
                st_name = cur_st
        st_cnt[st_name] += 1
    chart6 = sorted(
        [{"status": k, "value": cnt} for k, cnt in st_cnt.items()],
        key=lambda x: -x["value"],
    )

    # Chart 7: JO rate
    jo_closed    = sum(1 for v in vacs if get_effective_status(v) == "Закрыта")
    offers_total = sum(
        r.offer_made or 0
        for v in vacs
        for r in reports_by_vac.get(v.id, [])
        if _report_in_period(r, dt_start, dt_end)
    )
    jo_rate = round(jo_closed / offers_total * 100, 1) if offers_total else 0
    chart7  = {
        "closed":       jo_closed,
        "offers_total": offers_total,
        "jo_rate":      jo_rate,
    }

    user_name_map, recruiters_opts = await _load_recruiters_lookup(db, all_vacs, active_delegations)

    # Chart 8 & Recruiter load matrix:
    # Единственный блок, где учитываются основной + доп. рекрутер + замещающий (делегирование)
    vacs_for_recruiter_load = [v for v in all_vacs if matches_filters(v, "recruiter")]
    effective_load_recruiters = [current_user.id] if is_recruiter else f_recruiters
    recruiter_load: dict = defaultdict(int)
    for v in vacs_for_recruiter_load:
        for uid in _get_vacancy_recruiter_ids(v, active_delegations):
            if effective_load_recruiters and uid not in effective_load_recruiters:
                continue
            name = user_name_map.get(uid, f"ID {uid}")
            recruiter_load[name] += 1
    chart8 = sorted(
        [{"recruiter": name, "value": cnt} for name, cnt in recruiter_load.items()],
        key=lambda x: -x["value"],
    )

    recruiter_load_matrix, recruiter_load_totals = _calculate_recruiter_load(
        vacs_for_recruiter_load,
        user_name_map,
        status_map,
        eff_status_fn=get_effective_status,
        active_delegations=active_delegations,
        f_recruiters=effective_load_recruiters,
    )

    vacs_for_closed_by_rec = (
        [v for v in vacs if v.recruiter_id == current_user.id]
        if is_recruiter
        else vacs
    )
    chart_closed_by_recruiter = _calculate_closed_by_recruiter(
        vacs_for_closed_by_rec,
        user_name_map,
        eff_status_fn=get_effective_status,
        dt_start=dt_start,
        dt_end=dt_end,
    )

    # Levels, Replacement, Employment
    lvl_cnt: Counter = Counter()
    for v in vacs:
        label = level_map.get(v.level_id, "Не указан") if v.level_id else "Не указан"
        lvl_cnt[label] += 1
    chart_levels = sorted([{"level": k, "value": cnt} for k, cnt in lvl_cnt.items()], key=lambda x: -x["value"])

    rep_cnt: Counter = Counter()
    for v in vacs:
        label = replacement_map.get(v.replacement_type_id, "Не указан") if v.replacement_type_id else "Не указан"
        rep_cnt[label] += 1
    total_rep = sum(rep_cnt.values()) or 1
    chart_replacement = sorted([{"name": k, "value": cnt, "pct": round(cnt/total_rep*100,1)} for k, cnt in rep_cnt.items()], key=lambda x: -x["value"])

    emp_cnt: Counter = Counter()
    for v in vacs:
        label = employment_map.get(v.employment_type_id, "Не указан") if v.employment_type_id else "Не указан"
        emp_cnt[label] += 1
    total_emp = sum(emp_cnt.values()) or 1
    chart_employment = sorted([{"name": k, "value": cnt, "pct": round(cnt/total_emp*100,1)} for k, cnt in emp_cnt.items()], key=lambda x: -x["value"])

    # Salaries
    import statistics
    sals = [v.salary_gross for v in vacs if v.salary_gross and v.salary_gross > 0]
    if sals:
        sals.sort()
        p50 = statistics.median(sals)
        if len(sals) >= 2:
            try:
                q = statistics.quantiles(sals, n=4)
                p25, p75 = q[0], q[2]
            except Exception:
                n = len(sals)
                p25, p75 = sals[n // 4], sals[(n * 3) // 4]
        else:
            p25, p75 = sals[0], sals[0]
    else:
        p25, p50, p75 = 0, 0, 0
    chart_salaries = {"p25": round(p25), "p50": round(p50), "p75": round(p75), "count": len(sals)}

    # Rejections (с учётом выбранного периода)
    rejection_reason_map = await _dict_map(db, DictionaryType.OFFER_REJECTION_REASON)
    rejection_cnt: dict[str, int] = {name: 0 for name in rejection_reason_map.values()}
    for v in vacs:
        all_v_reps = reports_by_vac.get(v.id, [])
        any_rep_has_reason = any(
            getattr(r, 'offer_rejection_reason', None) and r.offer_rejection_reason.strip()
            for r in all_v_reps
        )
        raw_reasons = [
            r.offer_rejection_reason.strip()
            for r in all_v_reps
            if _report_in_period(r, dt_start, dt_end)
            and getattr(r, 'offer_rejection_reason', None)
            and r.offer_rejection_reason.strip()
        ]
        if not raw_reasons and not any_rep_has_reason and v.offer_rejection_reason and v.offer_rejection_reason.strip():
            raw_reasons.append(v.offer_rejection_reason.strip())

        for raw in raw_reasons:
            for item in raw.split(','):
                rsn = item.strip()
                if rsn:
                    rejection_cnt[rsn] = rejection_cnt.get(rsn, 0) + 1

    total_rejections = sum(rejection_cnt.values()) or 1
    chart_rejections = sorted(
        [
            {"reason": k, "value": cnt, "pct": round(cnt / total_rejections * 100, 1)}
            for k, cnt in rejection_cnt.items()
        ],
        key=lambda x: -x["value"],
    )

    # Причины отказа финалисту: учитываем ТОЛЬКО причины из справочника «Причина отказа финалисту»,
    # чтобы старые причины отказа от оффера из прошлых записей (до появления справочника) не попадали в график.
    finalist_rejection_map = await _dict_map(db, DictionaryType.FINALIST_REJECTION_REASON)
    finalist_rej_cnt: dict[str, int] = {name: 0 for name in finalist_rejection_map.values()}
    allowed_finalist_reasons: dict[str, str] = {
        name.strip().casefold(): name
        for name in finalist_rejection_map.values()
        if name and name.strip()
    }
    filtered_vac_ids = [v.id for v in vacs]
    if filtered_vac_ids and allowed_finalist_reasons:
        fin_ev_stmt = select(
            VacancyCandidateEvent.offer_rejection_reason,
            VacancyCandidateEvent.event_date,
        ).where(
            VacancyCandidateEvent.stage == "Отказ финалисту",
            VacancyCandidateEvent.vacancy_id.in_(filtered_vac_ids),
            VacancyCandidateEvent.offer_rejection_reason.isnot(None),
        )
        if dt_start:
            fin_ev_stmt = fin_ev_stmt.where(VacancyCandidateEvent.event_date >= dt_start)
        if dt_end:
            fin_ev_stmt = fin_ev_stmt.where(VacancyCandidateEvent.event_date <= dt_end)
        fin_ev_rows = (await db.execute(fin_ev_stmt)).all()
        for raw_reason, _ in fin_ev_rows:
            if not raw_reason or not raw_reason.strip():
                continue
            for item in raw_reason.split(','):
                rsn = item.strip()
                if not rsn:
                    continue
                canonical = allowed_finalist_reasons.get(rsn.casefold())
                if canonical is not None:
                    finalist_rej_cnt[canonical] = finalist_rej_cnt.get(canonical, 0) + 1

    total_finalist_rejections = sum(finalist_rej_cnt.values()) or 1
    chart_finalist_rejections = sorted(
        [
            {"reason": k, "value": cnt, "pct": round(cnt / total_finalist_rejections * 100, 1)}
            for k, cnt in finalist_rej_cnt.items()
        ],
        key=lambda x: -x["value"],
    )

    # Конверсия принятия JO (кумулятивная по месяцам, кварталам, году)
    today_local = _local_today()
    target_year = (dt_end or dt_start).year if (dt_end or dt_start) else today_local.year
    closed_vacs_pool = [v for v in vacs if get_effective_status(v) == "Закрыта" and v.close_date]
    year_closed_vacs = [v for v in closed_vacs_pool if v.close_date.year == target_year]

    vac_offers = {}
    for v in year_closed_vacs:
        reps = reports_by_vac.get(v.id, [])
        off = sum(r.offer_made or 0 for r in reps)
        if off == 0:
            off = max(v.offer_accepted_cnt or 0, v.quantity or 1)
        vac_offers[v.id] = off

    min_m = dt_start.month if (dt_start and dt_start.year == target_year) else 1
    if dt_end and dt_end.year == target_year:
        max_m = dt_end.month
    else:
        months_in_data = [v.close_date.month for v in year_closed_vacs]
        max_m = max(months_in_data) if months_in_data else (today_local.month if target_year == today_local.year else 12)
    min_m = max(1, min(12, min_m))
    max_m = max(min_m, min(12, max_m))

    MONTH_NAMES = [
        ("Янв", "январь"), ("Фев", "февраль"), ("Мар", "март"),
        ("Апр", "апрель"), ("Май", "май"), ("Июн", "июнь"),
        ("Июл", "июль"), ("Авг", "август"), ("Сен", "сентябрь"),
        ("Окт", "октябрь"), ("Ноя", "ноябрь"), ("Дек", "декабрь")
    ]

    month_items = []
    for m in range(min_m, max_m + 1):
        cum_vacs = [v for v in year_closed_vacs if v.close_date.month <= m]
        cum_closed = sum(v.quantity or 1 for v in cum_vacs)
        cum_off = sum(vac_offers.get(v.id, 0) for v in cum_vacs)
        rate = round(cum_closed / cum_off * 100, 1) if cum_off > 0 else (100.0 if cum_closed > 0 else 0.0)
        month_items.append({
            "label": MONTH_NAMES[m - 1][0],
            "name": MONTH_NAMES[m - 1][1],
            "closed": cum_closed,
            "offers": cum_off,
            "value": rate,
        })

    Q_NAMES = ["Q1 (янв–мар)", "Q2 (апр–июн)", "Q3 (июл–сен)", "Q4 (окт–дек)"]
    quarter_items = []
    for q in range(1, 5):
        q_start_m = (q - 1) * 3 + 1
        q_end_m = q * 3
        if q_end_m < min_m or q_start_m > max_m:
            continue
        eff_q_end = min(q_end_m, max_m)
        cum_vacs = [v for v in year_closed_vacs if v.close_date.month <= eff_q_end]
        cum_closed = sum(v.quantity or 1 for v in cum_vacs)
        cum_off = sum(vac_offers.get(v.id, 0) for v in cum_vacs)
        rate = round(cum_closed / cum_off * 100, 1) if cum_off > 0 else (100.0 if cum_closed > 0 else 0.0)
        quarter_items.append({
            "label": f"Q{q}",
            "name": Q_NAMES[q - 1],
            "closed": cum_closed,
            "offers": cum_off,
            "value": rate,
        })

    cum_vacs_yr = [v for v in year_closed_vacs if v.close_date.month <= max_m]
    cum_closed_yr = sum(v.quantity or 1 for v in cum_vacs_yr)
    cum_off_yr = sum(vac_offers.get(v.id, 0) for v in cum_vacs_yr)
    rate_yr = round(cum_closed_yr / cum_off_yr * 100, 1) if cum_off_yr > 0 else (100.0 if cum_closed_yr > 0 else 0.0)
    year_items = [{
        "label": f"{target_year}",
        "name": f"{target_year} год",
        "closed": cum_closed_yr,
        "offers": cum_off_yr,
        "value": rate_yr,
    }]

    chart_jo_conversion = {
        "month": month_items,
        "quarter": quarter_items,
        "year": year_items,
    }

    # Динамика среднего срока закрытия вакансий (раб. дни) по месяцам, кварталам, году
    vac_days_map = {}
    for v in closed_vacs_pool:
        if not v.open_date or not v.close_date:
            continue
        d = calculate_net_working_days(
            open_date=v.open_date,
            close_date=v.close_date,
            history_records=history_by_vac.get(v.id, []),
            status_map=status_map,
        )
        if d > 0:
            vac_days_map[v.id] = d

    year_closed_avg = [v for v in closed_vacs_pool if v.close_date.year == target_year and v.id in vac_days_map]

    avg_month_items = []
    for m in range(min_m, max_m + 1):
        m_vacs = [v for v in year_closed_avg if v.close_date.month == m]
        m_days = [vac_days_map[v.id] for v in m_vacs]
        avg_d = round(sum(m_days) / len(m_days), 1) if m_days else 0
        avg_month_items.append({
            "label": MONTH_NAMES[m - 1][0],
            "name": MONTH_NAMES[m - 1][1].capitalize(),
            "value": avg_d,
            "count": len(m_vacs),
        })

    avg_quarter_items = []
    for q in range(1, 5):
        q_start_m = (q - 1) * 3 + 1
        q_end_m = q * 3
        if q_end_m < min_m or q_start_m > max_m:
            continue
        eff_q_end = min(q_end_m, max_m)
        q_vacs = [v for v in year_closed_avg if q_start_m <= v.close_date.month <= eff_q_end]
        q_days = [vac_days_map[v.id] for v in q_vacs]
        avg_d = round(sum(q_days) / len(q_days), 1) if q_days else 0
        avg_quarter_items.append({
            "label": f"Q{q}",
            "name": Q_NAMES[q - 1],
            "value": avg_d,
            "count": len(q_vacs),
        })

    yr_vacs = [v for v in year_closed_avg if v.close_date.month <= max_m]
    yr_days = [vac_days_map[v.id] for v in yr_vacs]
    avg_d_yr = round(sum(yr_days) / len(yr_days), 1) if yr_days else 0
    avg_year_items = [{
        "label": f"{target_year}",
        "name": f"{target_year} год",
        "value": avg_d_yr,
        "count": len(yr_vacs),
    }]

    chart_avg_days_timeline = {
        "month": avg_month_items,
        "quarter": avg_quarter_items,
        "year": avg_year_items,
    }

    # Взаимозависимые фильтры
    def _opts(m: dict, allowed_ids: Optional[set] = None, include_unspecified: bool = False):
        if allowed_ids is not None:
            res = sorted([{"id": k, "value": v} for k, v in m.items() if k in allowed_ids], key=lambda x: x["value"])
        else:
            res = sorted([{"id": k, "value": v} for k, v in m.items()], key=lambda x: x["value"])
        if include_unspecified:
            res.append({"id": UNSPECIFIED_ID, "value": UNSPECIFIED_LABEL})
        return res

    avail_blocks     = {v.block_id for v in all_vacs if v.block_id and matches_filters(v, "block")}
    avail_projects   = {v.project_id for v in all_vacs if v.project_id and matches_filters(v, "project")}
    avail_it_roles   = {v.it_role_id for v in all_vacs if v.it_role_id and matches_filters(v, "it_role")}
    avail_levels     = {v.level_id for v in all_vacs if v.level_id and matches_filters(v, "level")}
    avail_admin_mgrs = {v.admin_manager_id for v in all_vacs if v.admin_manager_id and matches_filters(v, "admin_manager")}
    avail_recruiters = {
        uid
        for v in all_vacs
        if matches_filters(v, "recruiter")
        for uid in _get_vacancy_recruiter_ids(v, active_delegations)
    }
    avail_status_names = {get_effective_status(v) for v in all_vacs if matches_filters(v, "status")}
    avail_status_names.discard(None)
    avail_statuses   = {sid for sid, name in status_map.items() if name in avail_status_names}
    avail_sources           = {v.source_id for v in all_vacs if v.source_id and matches_filters(v, "source")}
    avail_replacement_types = {v.replacement_type_id for v in all_vacs if v.replacement_type_id and matches_filters(v, "replacement_type")}
    avail_employment_types  = {v.employment_type_id for v in all_vacs if v.employment_type_id and matches_filters(v, "employment_type")}

    has_empty_blocks            = any(v.block_id is None and matches_filters(v, "block") for v in all_vacs)
    has_empty_projects          = any(v.project_id is None and matches_filters(v, "project") for v in all_vacs)
    has_empty_it_roles          = any(v.it_role_id is None and matches_filters(v, "it_role") for v in all_vacs)
    has_empty_levels            = any(v.level_id is None and matches_filters(v, "level") for v in all_vacs)
    has_empty_admin_mgrs        = any(v.admin_manager_id is None and matches_filters(v, "admin_manager") for v in all_vacs)
    has_empty_recruiters        = any(v.recruiter_id is None and matches_filters(v, "recruiter") for v in all_vacs)
    has_empty_sources           = any(v.source_id is None and matches_filters(v, "source") for v in all_vacs)
    has_empty_replacement_types = any(v.replacement_type_id is None and matches_filters(v, "replacement_type") for v in all_vacs)
    has_empty_employment_types  = any(v.employment_type_id is None and matches_filters(v, "employment_type") for v in all_vacs)

    filter_blocks            = _opts(block_map, avail_blocks, include_unspecified=has_empty_blocks)
    filter_projects          = _opts(project_map, avail_projects, include_unspecified=has_empty_projects)
    filter_it_roles          = _opts(it_role_map, avail_it_roles, include_unspecified=has_empty_it_roles)
    filter_levels            = _opts(level_map, avail_levels, include_unspecified=has_empty_levels)
    filter_admin_managers    = _opts(admin_mgr_map, avail_admin_mgrs, include_unspecified=has_empty_admin_mgrs)
    filter_recruiters        = [] if is_recruiter else [r for r in recruiters_opts if r["id"] in avail_recruiters]
    if not is_recruiter and has_empty_recruiters:
        filter_recruiters.append({"id": UNSPECIFIED_ID, "value": UNSPECIFIED_LABEL})
    filter_statuses          = _opts(status_map, avail_statuses)
    filter_sources           = _opts(source_map, avail_sources, include_unspecified=has_empty_sources)
    filter_replacement_types = _opts(replacement_map, avail_replacement_types, include_unspecified=has_empty_replacement_types)
    filter_employment_types  = _opts(employment_map, avail_employment_types, include_unspecified=has_empty_employment_types)

    vac_items = []
    for v in all_vacs:
        if matches_filters(v, "vacancy"):
            disp_id = str(v.vacancy_id).strip() if (v.vacancy_id and str(v.vacancy_id).strip()) else str(v.id)
            vac_items.append({"id": v.id, "disp": disp_id, "value": f"№{disp_id}"})

    def _vac_sort_key(item):
        try:
            return (0, int(item["disp"]))
        except ValueError:
            return (1, item["disp"])

    filter_vacancies = sorted(vac_items, key=_vac_sort_key)
    filter_vacancies = [{"id": x["id"], "value": x["value"]} for x in filter_vacancies]

    # График «Вакансии по статусам для Ивахина А» (рекрутерам не нужен и не отдаётся)
    if is_recruiter:
        chart_ivakhin_statuses = []
    else:
        ivakhin_vacs = [
            v for v in all_vacs
            if (v.quantity != 0.001) and
            (not f_vac_tokens or _matches_vac_tokens(v, f_vac_tokens, all_pk_strs)) and
            _matches_id_filter(v.it_role_id, f_it_roles) and
            _matches_id_filter(v.level_id, f_levels) and
            _matches_id_filter(v.admin_manager_id, f_admin_mgrs) and
            _matches_id_filter(v.project_id, f_projects) and
            _matches_id_filter(v.recruiter_id, f_recruiters) and
            _matches_id_filter(v.block_id, f_blocks) and
            _matches_id_filter(v.source_id, f_sources) and
            _matches_id_filter(v.replacement_type_id, f_replacement_types) and
            _matches_id_filter(v.employment_type_id, f_employment_types)
        ]
        chart_ivakhin_statuses = _calculate_ivakhin_statuses(
            ivakhin_vacs, block_map, status_map, hold_intervals, dt_start, dt_end,
            allowed_status_names=allowed_status_names,
        )

    return {
        "chart1_source":           chart1,
        "chart2_open_closed":      chart2,
        "chart3_funnel":           chart3,
        "chart4_companies":        chart4,
        "chart5_avg_days":         chart5,
        "chart6_statuses":         chart6,
        "chart7_jo_rate":          chart7,
        "chart8_recruiter_load":   chart8,
        "recruiter_load_matrix":     recruiter_load_matrix,
        "recruiter_load_totals":     recruiter_load_totals,
        "chart_closed_by_recruiter": chart_closed_by_recruiter,
        "chart_levels":            chart_levels,
        "chart_replacement":       chart_replacement,
        "chart_employment":        chart_employment,
        "chart_salaries":          chart_salaries,
        "chart_rejections":          chart_rejections,
        "chart_finalist_rejections": chart_finalist_rejections,
        "chart_jo_conversion":     chart_jo_conversion,
        "chart_avg_days_timeline": chart_avg_days_timeline,
        "chart_ivakhin_statuses":  chart_ivakhin_statuses,
        "filters": {
            "blocks":            filter_blocks,
            "projects":          filter_projects,
            "it_roles":          filter_it_roles,
            "levels":            filter_levels,
            "admin_managers":    filter_admin_managers,
            "recruiters":        filter_recruiters,
            "statuses":          filter_statuses,
            "sources":           filter_sources,
            "replacement_types": filter_replacement_types,
            "employment_types":  filter_employment_types,
            "vacancies":         filter_vacancies,
        },
    }


@router.get("/export/recruiter-load")
async def export_recruiter_load(
    start_date:         Optional[str] = Query(None),
    end_date:           Optional[str] = Query(None),
    it_role_ids:        Optional[str] = Query(None),
    level_ids:          Optional[str] = Query(None),
    admin_manager_ids:  Optional[str] = Query(None),
    project_ids:        Optional[str] = Query(None),
    recruiter_ids:      Optional[str] = Query(None),
    block_ids:          Optional[str] = Query(None),
    status_ids:         Optional[str] = Query(None),
    source_ids:         Optional[str] = Query(None),
    replacement_type_ids: Optional[str] = Query(None),
    employment_type_ids: Optional[str] = Query(None),
    vacancy_ids:        Optional[str] = Query(None),
    block_id:           Optional[int] = Query(None),
    project_id:         Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.ADMIN, UserRole.SUPERADMIN, UserRole.RECRUITER):
        raise HTTPException(
            status_code=403,
            detail="Недостаточно прав для выгрузки отчёта",
        )

    is_recruiter = current_user.role == UserRole.RECRUITER

    flt = _parse_dashboard_filters(
        start_date, end_date, it_role_ids, level_ids, admin_manager_ids,
        project_ids, None if is_recruiter else recruiter_ids, block_ids, status_ids, vacancy_ids,
        block_id, project_id, source_ids, replacement_type_ids, employment_type_ids,
    )
    dt_start, dt_end = flt["dt_start"], flt["dt_end"]
    f_it_roles = flt["f_it_roles"]
    f_levels = flt["f_levels"]
    f_admin_mgrs = flt["f_admin_mgrs"]
    f_projects = flt["f_projects"]
    f_recruiters = [current_user.id] if is_recruiter else flt["f_recruiters"]
    f_blocks = flt["f_blocks"]
    f_statuses = flt["f_statuses"]
    f_sources = flt["f_sources"]
    f_replacement_types = flt["f_replacement_types"]
    f_employment_types = flt["f_employment_types"]
    f_vac_tokens = flt["f_vac_tokens"]

    status_map = await _dict_map(db, DictionaryType.VACANCY_STATUS)
    all_vacs = (await db.execute(
        select(
            Vacancy.id, Vacancy.vacancy_id, Vacancy.status_id, Vacancy.source_id,
            Vacancy.block_id, Vacancy.project_id,
            Vacancy.it_role_id, Vacancy.level_id,
            Vacancy.admin_manager_id, Vacancy.recruiter_id,
            Vacancy.co_recruiter_id,
            Vacancy.replacement_type_id, Vacancy.employment_type_id,
            Vacancy.open_date, Vacancy.close_date,
            Vacancy.status_changed_at, Vacancy.quantity,
        )
    )).all()
    if is_recruiter:
        all_vacs = [
            v for v in all_vacs
            if v.recruiter_id == current_user.id or v.co_recruiter_id == current_user.id
        ]

    cutoff_date = dt_end or _local_today()
    active_delegations = await _load_active_delegations(db, cutoff_date)
    user_name_map, _ = await _load_recruiters_lookup(db, all_vacs, active_delegations)
    hold_intervals = await _load_hold_intervals(db)
    all_pk_strs = {str(v.id) for v in all_vacs}
    allowed_status_names = (
        {status_map[sid] for sid in f_statuses if sid in status_map}
        if f_statuses else None
    )

    eff_cache = {
        v.id: _compute_effective_status(v, dt_start, dt_end, status_map, hold_intervals)
        for v in all_vacs
    }

    vacs_for_load = [
        v for v in all_vacs
        if eff_cache.get(v.id) is not None and
        (not f_vac_tokens or _matches_vac_tokens(v, f_vac_tokens, all_pk_strs)) and
        _matches_id_filter(v.it_role_id, f_it_roles) and
        _matches_id_filter(v.level_id, f_levels) and
        _matches_id_filter(v.admin_manager_id, f_admin_mgrs) and
        _matches_id_filter(v.project_id, f_projects) and
        _matches_id_filter(v.block_id, f_blocks) and
        _matches_id_filter(v.source_id, f_sources) and
        _matches_id_filter(v.replacement_type_id, f_replacement_types) and
        _matches_id_filter(v.employment_type_id, f_employment_types) and
        (allowed_status_names is None or eff_cache.get(v.id) in allowed_status_names)
    ]

    matrix, totals = _calculate_recruiter_load(
        vacs_for_load,
        user_name_map,
        status_map,
        eff_status_fn=lambda v: eff_cache.get(v.id),
        active_delegations=active_delegations,
        f_recruiters=f_recruiters,
    )
    excel_stream = generate_recruiter_load_excel(matrix, totals)
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="recruiter_load.xlsx"'},
    )


@router.get("/export/ivakhin-statuses")
async def export_ivakhin_statuses(
    start_date:         Optional[str] = Query(None),
    end_date:           Optional[str] = Query(None),
    it_role_ids:        Optional[str] = Query(None),
    level_ids:          Optional[str] = Query(None),
    admin_manager_ids:  Optional[str] = Query(None),
    project_ids:        Optional[str] = Query(None),
    recruiter_ids:      Optional[str] = Query(None),
    block_ids:          Optional[str] = Query(None),
    status_ids:         Optional[str] = Query(None),
    source_ids:         Optional[str] = Query(None),
    replacement_type_ids: Optional[str] = Query(None),
    employment_type_ids: Optional[str] = Query(None),
    vacancy_ids:        Optional[str] = Query(None),
    block_id:           Optional[int] = Query(None),
    project_id:         Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.ADMIN, UserRole.SUPERADMIN):
        raise HTTPException(
            status_code=403,
            detail="Доступ к дашбордам разрешен только администраторам и супер-администраторам",
        )

    flt = _parse_dashboard_filters(
        start_date, end_date, it_role_ids, level_ids, admin_manager_ids,
        project_ids, recruiter_ids, block_ids, status_ids, vacancy_ids,
        block_id, project_id, source_ids, replacement_type_ids, employment_type_ids,
    )
    dt_start, dt_end = flt["dt_start"], flt["dt_end"]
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
    block_map  = await _dict_map(db, DictionaryType.BLOCK)
    hold_intervals = await _load_hold_intervals(db)

    all_vacs = (await db.execute(
        select(
            Vacancy.id, Vacancy.vacancy_id, Vacancy.status_id, Vacancy.source_id,
            Vacancy.block_id, Vacancy.project_id,
            Vacancy.it_role_id, Vacancy.level_id,
            Vacancy.admin_manager_id, Vacancy.recruiter_id,
            Vacancy.replacement_type_id, Vacancy.employment_type_id,
            Vacancy.open_date, Vacancy.close_date,
            Vacancy.status_changed_at, Vacancy.quantity,
        )
    )).all()

    all_pk_strs = {str(v.id) for v in all_vacs}
    allowed_status_names = (
        {status_map[sid] for sid in f_statuses if sid in status_map}
        if f_statuses else None
    )

    ivakhin_vacs = [
        v for v in all_vacs
        if (v.quantity != 0.001) and
        (not f_vac_tokens or _matches_vac_tokens(v, f_vac_tokens, all_pk_strs)) and
        _matches_id_filter(v.it_role_id, f_it_roles) and
        _matches_id_filter(v.level_id, f_levels) and
        _matches_id_filter(v.admin_manager_id, f_admin_mgrs) and
        _matches_id_filter(v.project_id, f_projects) and
        _matches_id_filter(v.recruiter_id, f_recruiters) and
        _matches_id_filter(v.block_id, f_blocks) and
        _matches_id_filter(v.source_id, f_sources) and
        _matches_id_filter(v.replacement_type_id, f_replacement_types) and
        _matches_id_filter(v.employment_type_id, f_employment_types)
    ]

    months_data = _calculate_ivakhin_statuses(
        ivakhin_vacs, block_map, status_map, hold_intervals, dt_start, dt_end,
        allowed_status_names=allowed_status_names,
    )
    excel_stream = generate_ivakhin_statuses_excel(months_data)
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="vacancies_by_status_ivakhin.xlsx"'},
    )


@router.get("/export/closed-by-recruiter")
async def export_closed_by_recruiter(
    start_date:         Optional[str] = Query(None),
    end_date:           Optional[str] = Query(None),
    it_role_ids:        Optional[str] = Query(None),
    level_ids:          Optional[str] = Query(None),
    admin_manager_ids:  Optional[str] = Query(None),
    project_ids:        Optional[str] = Query(None),
    recruiter_ids:      Optional[str] = Query(None),
    block_ids:          Optional[str] = Query(None),
    status_ids:         Optional[str] = Query(None),
    source_ids:         Optional[str] = Query(None),
    replacement_type_ids: Optional[str] = Query(None),
    employment_type_ids: Optional[str] = Query(None),
    vacancy_ids:        Optional[str] = Query(None),
    block_id:           Optional[int] = Query(None),
    project_id:         Optional[int] = Query(None),
    year:               Optional[int] = Query(None),
    quarter:            Optional[str] = Query("all"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.ADMIN, UserRole.SUPERADMIN, UserRole.RECRUITER):
        raise HTTPException(
            status_code=403,
            detail="Недостаточно прав для выгрузки отчёта",
        )

    is_recruiter = current_user.role == UserRole.RECRUITER

    flt = _parse_dashboard_filters(
        start_date, end_date, it_role_ids, level_ids, admin_manager_ids,
        project_ids, None if is_recruiter else recruiter_ids, block_ids, status_ids, vacancy_ids,
        block_id, project_id, source_ids, replacement_type_ids, employment_type_ids,
    )
    dt_start, dt_end = flt["dt_start"], flt["dt_end"]
    f_it_roles = flt["f_it_roles"]
    f_levels = flt["f_levels"]
    f_admin_mgrs = flt["f_admin_mgrs"]
    f_projects = flt["f_projects"]
    f_recruiters = [current_user.id] if is_recruiter else flt["f_recruiters"]
    f_blocks = flt["f_blocks"]
    f_statuses = flt["f_statuses"]
    f_sources = flt["f_sources"]
    f_replacement_types = flt["f_replacement_types"]
    f_employment_types = flt["f_employment_types"]
    f_vac_tokens = flt["f_vac_tokens"]

    status_map = await _dict_map(db, DictionaryType.VACANCY_STATUS)
    hold_intervals = await _load_hold_intervals(db)

    all_vacs = (await db.execute(
        select(
            Vacancy.id, Vacancy.vacancy_id, Vacancy.status_id, Vacancy.source_id,
            Vacancy.block_id, Vacancy.project_id,
            Vacancy.it_role_id, Vacancy.level_id,
            Vacancy.admin_manager_id, Vacancy.recruiter_id,
            Vacancy.co_recruiter_id,
            Vacancy.replacement_type_id, Vacancy.employment_type_id,
            Vacancy.open_date, Vacancy.close_date,
            Vacancy.status_changed_at, Vacancy.quantity,
        )
    )).all()
    if is_recruiter:
        all_vacs = [v for v in all_vacs if v.recruiter_id == current_user.id]

    cutoff_date = dt_end or _local_today()
    active_delegations = await _load_active_delegations(db, cutoff_date)
    user_name_map, _ = await _load_recruiters_lookup(db, all_vacs, active_delegations)
    all_pk_strs = {str(v.id) for v in all_vacs}
    allowed_status_names = (
        {status_map[sid] for sid in f_statuses if sid in status_map}
        if f_statuses else None
    )

    eff_cache = {
        v.id: _compute_effective_status(v, dt_start, dt_end, status_map, hold_intervals)
        for v in all_vacs
    }

    filtered_vacs = [
        v for v in all_vacs
        if eff_cache.get(v.id) is not None and
        (not f_vac_tokens or _matches_vac_tokens(v, f_vac_tokens, all_pk_strs)) and
        _matches_id_filter(v.it_role_id, f_it_roles) and
        _matches_id_filter(v.level_id, f_levels) and
        _matches_id_filter(v.admin_manager_id, f_admin_mgrs) and
        _matches_id_filter(v.project_id, f_projects) and
        _matches_id_filter(v.recruiter_id, f_recruiters) and
        _matches_id_filter(v.block_id, f_blocks) and
        _matches_id_filter(v.source_id, f_sources) and
        _matches_id_filter(v.replacement_type_id, f_replacement_types) and
        _matches_id_filter(v.employment_type_id, f_employment_types) and
        (allowed_status_names is None or eff_cache.get(v.id) in allowed_status_names)
    ]

    closed_data = _calculate_closed_by_recruiter(
        filtered_vacs,
        user_name_map,
        eff_status_fn=lambda v: eff_cache.get(v.id),
        dt_start=dt_start,
        dt_end=dt_end,
    )
    excel_stream = generate_closed_by_recruiter_excel(closed_data, year=year, quarter=quarter)
    q_slug = (quarter or "all").strip().lower()
    yr_slug = year or closed_data.get("default_year") or _local_today().year
    filename = f"closed_vacancies_by_recruiter_{yr_slug}_{q_slug}.xlsx"
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/data-quality")
async def get_dashboard_data_quality(
    start_date:           Optional[str] = Query(None),
    end_date:             Optional[str] = Query(None),
    it_role_ids:          Optional[str] = Query(None),
    level_ids:            Optional[str] = Query(None),
    admin_manager_ids:    Optional[str] = Query(None),
    project_ids:          Optional[str] = Query(None),
    recruiter_ids:        Optional[str] = Query(None),
    block_ids:            Optional[str] = Query(None),
    status_ids:           Optional[str] = Query(None),
    source_ids:           Optional[str] = Query(None),
    replacement_type_ids: Optional[str] = Query(None),
    employment_type_ids:  Optional[str] = Query(None),
    vacancy_ids:          Optional[str] = Query(None),
    block_id:             Optional[int] = Query(None),
    project_id:           Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.SUPERADMIN, UserRole.ADMIN, UserRole.RECRUITER):
        raise HTTPException(
            status_code=403,
            detail="Недостаточно прав для доступа к контролю данных",
        )

    is_recruiter = current_user.role == UserRole.RECRUITER
    flt = _parse_dashboard_filters(
        start_date, end_date, it_role_ids, level_ids, admin_manager_ids,
        project_ids, None if is_recruiter else recruiter_ids, block_ids, status_ids, vacancy_ids,
        block_id, project_id, source_ids, replacement_type_ids, employment_type_ids,
    )
    from services.data_quality_service import run_data_quality_checks
    return await run_data_quality_checks(
        db,
        flt,
        recruiter_scope_id=current_user.id if is_recruiter else None,
        recruiter_mode=is_recruiter,
    )
