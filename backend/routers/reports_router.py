\
\
\
\
\
\
   
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, or_, case, Integer, BigInteger, cast, String, literal
from sqlalchemy.orm import selectinload
from typing import Optional, List
from datetime import datetime, date, timedelta
from io import BytesIO
import json
import logging

import pandas as pd
from fastapi_cache import FastAPICache

from database import get_db
from models import (
    User,
    Vacancy,
    WeeklyReport,
    VacancyHistory,
    VacancyCandidateEvent,
    UserRole,
    Dictionary,
    DictionaryType,
)
from schemas import (
    WeeklyReportCreate, WeeklyReportUpdate, WeeklyReportResponse, WeeklyReportListResponse
)
from auth import get_current_user
from services.vacancy_filter import (
    apply_vacancy_filters,
    _is_empty_kw,
    _empty_text_cond,
    parse_numeric_filter,
    resolve_work_duration_matching_ids,
    build_work_duration_sort_expr,
)
from services.repositories.vacancy_repository import order_expr
from services.delegation_service import DelegationService
from services.vacancy_snapshot_service import (
    local_today,
    to_local_date,
    get_week_start,
    get_week_end,
    _parse_hist_date,
    _resolve_history_event_date,
    resolve_period_bounds,
    load_reference_maps,
    reconstruct_vacancy_snapshots,
    row_matches_dict_filter,
    row_matches_recruiter_filter,
    row_matches_rejection_filter,
    row_matches_text_filter,
    row_matches_vacancy_ext_filter,
    row_matches_num_filter,
    row_matches_date_filters,
    row_matches_inactive_period_rule,
    sort_snapshot_rows,
    compute_faceted_options,
)

router = APIRouter(prefix="/reports", tags=["Еженедельные отчеты"])
logger = logging.getLogger(__name__)

def get_current_week_info():
    from services.vacancy_snapshot_service import local_today
    iso = local_today().isocalendar()
    return iso[1], iso[0]

def _get_week_start(year: int, week: int) -> date:
                                                   
    jan4 = date(year, 1, 4)
    start_of_week1 = jan4 - timedelta(days=jan4.weekday())
    return start_of_week1 + timedelta(weeks=week - 1)

def _get_week_end(year: int, week: int) -> date:
    return _get_week_start(year, week) + timedelta(days=6)

def is_week_editable_for_recruiter(week_number: int, year: int) -> bool:
    """Recruiter can only edit/create reports for current week and previous week."""
    now = datetime.now()
    cur_year, cur_week, _ = now.isocalendar()
    week_start = _get_week_start(year, week_number)
    cur_week_start = _get_week_start(cur_year, cur_week)
    diff_days = (cur_week_start - week_start).days
    return diff_days <= 7

async def _get_inactive_status_ids(db: AsyncSession) -> list[int]:
    result = await db.execute(
        select(Dictionary.id).where(
            Dictionary.type == DictionaryType.VACANCY_STATUS,
            Dictionary.value.in_(["Закрыта", "Отмена", "Hold"]),
        )
    )
    return list(result.scalars().all())

@router.post("", response_model=WeeklyReportResponse, status_code=status.HTTP_201_CREATED)
async def create_report(
    report_data: WeeklyReportCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.role == UserRole.RECRUITER and not is_week_editable_for_recruiter(report_data.week_number, report_data.year):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Рекрутер может редактировать отчеты только за текущую и предыдущую недели"
        )

    result = await db.execute(
        select(Vacancy)
        .options(selectinload(Vacancy.status))
        .where(Vacancy.id == report_data.vacancy_id)
    )
    vacancy = result.scalar_one_or_none()
    
    if not vacancy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вакансия не найдена")

    vac_status_val = vacancy.status.value if vacancy.status else None
    if vac_status_val in ("Hold", "Отмена"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Нельзя добавлять отчёт для вакансии в статусе «{vac_status_val}»",
        )
    
    if current_user.role == UserRole.RECRUITER and vacancy.recruiter_id != current_user.id and vacancy.co_recruiter_id != current_user.id:
        delegation_svc = DelegationService(db)
        if not await delegation_svc.has_delegated_access(vacancy.id, current_user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Нет доступа к этой вакансии")
    
                         
    # Existing report check
    existing_q = select(WeeklyReport).where(
        WeeklyReport.vacancy_id == report_data.vacancy_id,
        WeeklyReport.week_number == report_data.week_number,
        WeeklyReport.year == report_data.year,
    )
    if current_user.role == UserRole.RECRUITER:
        existing_q = existing_q.where(
            or_(
                WeeklyReport.user_id == current_user.id,
                and_(WeeklyReport.user_id.is_(None), vacancy.recruiter_id == current_user.id),
            )
        )
    existing = await db.execute(existing_q)
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Отчет за неделю {report_data.week_number} уже существует. Используйте редактирование."
        )
    
    week_start = _get_week_start(report_data.year, report_data.week_number)
    
    report_dict = report_data.model_dump()
    report_dict['week_start'] = week_start
    report_dict['report_date'] = datetime.now()
    report_dict['user_id'] = current_user.id

    # Если офферы не переданы явно, подтягиваем автоматические значения из событий кандидатов по milestone-неделям
    if (
        "offer_made" not in report_data.model_fields_set
        and "offer_accepted" not in report_data.model_fields_set
    ):
        from models import VacancyCandidateEvent
        from services.candidate_event_service import (
            _cand_key_for_event,
            _effective_offer_accepted_week,
            _effective_offer_made_week,
        )
        all_evs = (
            await db.execute(
                select(VacancyCandidateEvent)
                .where(VacancyCandidateEvent.vacancy_id == vacancy.id)
                .order_by(VacancyCandidateEvent.id.asc())
            )
        ).scalars().all()
        if all_evs:
            target_wk = (int(report_data.week_number), int(report_data.year))
            latest_by_c = {}
            offered_cands = set()
            for ev in all_evs:
                k = _cand_key_for_event(ev)
                latest_by_c[k] = ev
                if _effective_offer_made_week(ev) == target_wk:
                    offered_cands.add(k)
            report_dict['offer_made'] = len(offered_cands)
            report_dict['offer_accepted'] = sum(
                1 for e in latest_by_c.values() if _effective_offer_accepted_week(e) == target_wk
            )
    
    new_report = WeeklyReport(**report_dict)
    db.add(new_report)

    # If offer_rejection_reason or comment provided, update vacancy-level as well
    prev_offer_rejection_reason = vacancy.offer_rejection_reason
    prev_comment = vacancy.comment
    if getattr(report_data, 'offer_rejection_reason', None):
        vacancy.offer_rejection_reason = report_data.offer_rejection_reason
    if getattr(report_data, 'finalist_rejection_reason', None):
        vacancy.finalist_rejection_reason = report_data.finalist_rejection_reason
    if getattr(report_data, 'comment', None):
        vacancy.comment = report_data.comment

    await db.commit()
    await db.refresh(new_report)

    try:
        from services.vacancy_history_service import VacancyHistoryService
        from services.candidate_event_service import CandidateEventService
        _hist = VacancyHistoryService(db)
        await _hist.record_report_created(
            vacancy_id=vacancy.id,
            vacancy_name=vacancy.position_name,
            week_number=report_data.week_number,
            year=report_data.year,
            metrics={
                "resumes_sent":         report_data.resumes_sent,
                "candidates_agreed":    report_data.candidates_agreed,
                "interviews_planned":   report_data.interviews_planned,
                "interviews_conducted": report_data.interviews_conducted,
                "offer_made":           report_data.offer_made,
                "offer_accepted":       getattr(report_data, 'offer_accepted', 0),
            },
            user=current_user,
            offer_rejection_reason=getattr(report_data, 'offer_rejection_reason', None),
            comment=getattr(report_data, 'comment', None),
            old_offer_rejection_reason=prev_offer_rejection_reason,
            old_comment=prev_comment,
            vacancy=vacancy,
        )
        await CandidateEventService(db).sync_from_report_save(
            vacancy_id=vacancy.id,
            week_number=report_data.week_number,
            year=report_data.year,
            offer_rejection_reason=getattr(report_data, 'offer_rejection_reason', None),
            old_offer_rejection_reason=prev_offer_rejection_reason,
            offer_made_delta=report_data.offer_made or 0,
            offer_accepted_delta=getattr(report_data, 'offer_accepted', 0) or 0,
            comment=getattr(report_data, 'comment', None),
            current_user=current_user,
        )
        await db.commit()
        await FastAPICache.clear(namespace="dashboards")
    except Exception:
        import logging, traceback
        logging.getLogger(__name__).warning(
            "history REPORT create failed:\n%s", traceback.format_exc()
        )

    return new_report

@router.get("/vacancy/{vacancy_id}", response_model=WeeklyReportListResponse)
async def get_vacancy_reports(
    vacancy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    skip: int = Query(0, ge=0),
    limit: int = Query(52, ge=1, le=100),
):
                                                        
    result = await db.execute(select(Vacancy).where(Vacancy.id == vacancy_id))
    vacancy = result.scalar_one_or_none()
    
    if not vacancy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вакансия не найдена")
    
    if current_user.role == UserRole.RECRUITER and vacancy.recruiter_id != current_user.id and vacancy.co_recruiter_id != current_user.id:
        delegation_svc = DelegationService(db)
        if not await delegation_svc.has_delegated_access(vacancy.id, current_user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Нет доступа к этой вакансии")
    
    count_query = select(func.count(WeeklyReport.id)).where(WeeklyReport.vacancy_id == vacancy_id)
    total = (await db.execute(count_query)).scalar()
    
    query = select(WeeklyReport).where(
        WeeklyReport.vacancy_id == vacancy_id
    ).order_by(
        WeeklyReport.year.desc(),
        WeeklyReport.week_number.desc()
    ).offset(skip).limit(limit)
    
    result = await db.execute(query)
    reports = result.scalars().all()
    
    return WeeklyReportListResponse(items=reports, total=total)

@router.get("/current-week")
async def get_current_week(current_user: User = Depends(get_current_user)):
                                          
    week_number, year = get_current_week_info()
    return {"week_number": week_number, "year": year}

_REPORT_VACANCY_LOAD_OPTIONS = [
    selectinload(Vacancy.recruiter),
    selectinload(Vacancy.co_recruiter),
    selectinload(Vacancy.project),
    selectinload(Vacancy.admin_manager),
    selectinload(Vacancy.team_lead),
    selectinload(Vacancy.status),
    selectinload(Vacancy.level),
    selectinload(Vacancy.it_role),
    selectinload(Vacancy.city),
    selectinload(Vacancy.source),
    selectinload(Vacancy.internal_transfer),
    selectinload(Vacancy.replacement_type),
    selectinload(Vacancy.employment_type),
    selectinload(Vacancy.feasibility),
    selectinload(Vacancy.block),
]


def _apply_reports_sorting(
    agg_q,
    sort_field: Optional[str],
    sort_order: Optional[str],
    dialect_name: str = "postgresql",
    work_duration_expr=None,
):
    """Единая сортировка сводного отчёта для таблицы и Excel-экспорта."""
    if not sort_field:
        return agg_q.order_by(Vacancy.id.desc())

    def _dict_val(fk_col):
        return select(Dictionary.value).where(Dictionary.id == fk_col).scalar_subquery()

    def _user_val(fk_col):
        return select(User.full_name).where(User.id == fk_col).scalar_subquery()

    def _hybrid_expr(primary_col, secondary_col):
        return func.coalesce(func.nullif(func.trim(primary_col), ""), func.nullif(func.trim(secondary_col), ""))

    wd_col = (
        work_duration_expr
        if work_duration_expr is not None
        else (func.coalesce(Vacancy.close_date, func.current_date()) - Vacancy.open_date - func.coalesce(Vacancy.hold_days, 0))
    )

    # (expr, mode): mode in ('text', 'raw', 'zero', 'vid', 'year')
    sort_specs = {
        'vacancy_ext_id':             (Vacancy.vacancy_id, 'vid'),
        'vacancy_name':               (Vacancy.position_name, 'text'),
        'open_date':                  (Vacancy.open_date, 'raw'),
        'close_date':                 (Vacancy.close_date, 'raw'),
        'quantity':                   (Vacancy.quantity, 'raw'),
        'salary_gross':               (Vacancy.salary_gross, 'raw'),
        'work_duration_days':         (wd_col, 'raw'),
        'total_resumes_sent':         (func.coalesce(func.sum(WeeklyReport.resumes_sent), 0), 'zero'),
        'total_candidates_agreed':    (func.coalesce(func.sum(WeeklyReport.candidates_agreed), 0), 'zero'),
        'total_interviews_conducted': (func.coalesce(func.sum(WeeklyReport.interviews_conducted), 0), 'zero'),
        'total_interviews_planned':   (func.coalesce(func.sum(WeeklyReport.interviews_planned), 0), 'zero'),
        'total_offer_made':           (func.coalesce(func.sum(WeeklyReport.offer_made), 0), 'zero'),
        'total_offer_accepted':       (func.coalesce(func.sum(WeeklyReport.offer_accepted), 0), 'zero'),
        'report_count':               (func.count(WeeklyReport.id), 'zero'),
        'year':                       (func.min(WeeklyReport.year), 'year'),
        'first_report_date':          (func.min(WeeklyReport.created_at), 'raw'),
        'last_updated':               (func.coalesce(func.max(WeeklyReport.updated_at), func.min(WeeklyReport.created_at)), 'raw'),
        'level_name':                 (_dict_val(Vacancy.level_id), 'text'),
        'status_name':                (_dict_val(Vacancy.status_id), 'text'),
        'it_role_name':               (_dict_val(Vacancy.it_role_id), 'text'),
        'customer':                   (_dict_val(Vacancy.admin_manager_id), 'text'),
        'team_lead_name':             (_hybrid_expr(_dict_val(Vacancy.team_lead_id), Vacancy.team_lead_text), 'text'),
        'project_name':               (_dict_val(Vacancy.project_id), 'text'),
        'city_name':                  (_hybrid_expr(_dict_val(Vacancy.city_id), Vacancy.city_text), 'text'),
        'source_name':                (_dict_val(Vacancy.source_id), 'text'),
        'internal_transfer_name':     (_dict_val(Vacancy.internal_transfer_id), 'text'),
        'recommender_name':           (Vacancy.recommender_name, 'text'),
        'status_changed_at':          (Vacancy.status_changed_at, 'raw'),
        'candidate_name':             (Vacancy.candidate_name, 'text'),
        'comment':                    (Vacancy.comment, 'text'),
        'candidate_company':          (Vacancy.candidate_company, 'text'),
        'replacement_type_name':      (_dict_val(Vacancy.replacement_type_id), 'text'),
        'ex_employee_name':           (Vacancy.ex_employee_name, 'text'),
        'unit_id':                    (Vacancy.unit_id, 'text'),
        'employment_type_name':       (_dict_val(Vacancy.employment_type_id), 'text'),
        'feasibility_name':           (_hybrid_expr(Vacancy.feasibility_text, _dict_val(Vacancy.feasibility_id)), 'text'),
        'iqhr_link':                  (Vacancy.iqhr_link, 'text'),
        'offer_rejection_reason':     (Vacancy.offer_rejection_reason, 'text'),
        'finalist_rejection_reason':  (Vacancy.finalist_rejection_reason, 'text'),
        'recruiter_name':             (_user_val(Vacancy.recruiter_id), 'text'),
        'co_recruiter_name':          (_user_val(Vacancy.co_recruiter_id), 'text'),
        'block_name':                 (_dict_val(Vacancy.block_id), 'text'),
    }

    fields = sort_field.split(',')
    orders = sort_order.split(',') if sort_order else []
    for i, f in enumerate(fields):
        spec = sort_specs.get(f.strip())
        if not spec:
            continue
        expr, mode = spec
        order_dir = orders[i].strip().lower() if i < len(orders) else 'desc'
        if order_dir not in ('asc', 'desc'):
            order_dir = 'desc'

        if mode == 'vid':
            clean_vid = func.nullif(func.trim(expr), '')
            has_val = case((clean_vid.is_(None), None), else_=1)
            agg_q = agg_q.order_by(order_expr(has_val, order_dir))
            if dialect_name == 'postgresql':
                num_expr = func.cast(
                    func.nullif(func.regexp_replace(clean_vid, r'\D', '', 'g'), ''),
                    BigInteger,
                )
                agg_q = agg_q.order_by(order_expr(num_expr, order_dir))
            agg_q = agg_q.order_by(order_expr(clean_vid, order_dir, is_text=True))
        elif mode == 'year':
            agg_q = agg_q.order_by(
                order_expr(func.min(WeeklyReport.year), order_dir),
                order_expr(func.max(WeeklyReport.year), order_dir),
            )
        elif mode == 'zero':
            agg_q = agg_q.order_by(expr.asc() if order_dir == 'asc' else expr.desc())
        elif mode == 'text':
            agg_q = agg_q.order_by(order_expr(expr, order_dir, is_text=True))
        else:
            agg_q = agg_q.order_by(order_expr(expr, order_dir, is_text=False))

    return agg_q.order_by(Vacancy.id.desc())


_REPORT_FACET_SPECS = [
    ("level_name",             "dict",      "level_id"),
    ("status_name",            "dict",      "status_id"),
    ("it_role_name",           "dict",      "it_role_id"),
    ("customer",               "dict",      "admin_manager_id"),
    ("project_name",           "dict",      "project_id"),
    ("source_name",            "dict",      "source_id"),
    ("internal_transfer_name", "dict",      "internal_transfer_id"),
    ("replacement_type_name",  "dict",      "replacement_type_id"),
    ("employment_type_name",   "dict",      "employment_type_id"),
    ("block_name",             "dict",      "block_id"),
    ("recruiter_name",         "recruiter", "recruiter_id"),
    ("co_recruiter_name",      "user",      "co_recruiter_id"),
    ("offer_rejection_reason",    "rejection",          "offer_rejection_reason"),
    ("finalist_rejection_reason", "finalist_rejection", "finalist_rejection_reason"),
]


def _parse_reports_filter_spec(
    request: Request,
    *,
    year: Optional[int] = None,
    week_number: Optional[int] = None,
    month: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    recruiter_id: Optional[List[int]] = None,
    project_id: Optional[List[int]] = None,
    vacancy_search: Optional[str] = None,
    search_vacancy_id: Optional[str] = None,
    search_vacancy_name: Optional[str] = None,
    search_recruiter: Optional[str] = None,
    search_status: Optional[str] = None,
    search_candidate: Optional[str] = None,
) -> dict:
    qp = request.query_params

    def get_list(key: str):
        vals = qp.getlist(key)
        if not vals:
            return None
        res = [int(v) for v in vals if v.lstrip('-').isdigit()]
        return res if res else None

    def get_str(key: str):
        v = qp.get(key)
        return v if v else None

    rec_vals = qp.getlist('recruiter_name')
    rec_ids = [int(v) for v in rec_vals if v.lstrip('-').isdigit()] or None
    rec_str = next((v for v in rec_vals if not v.lstrip('-').isdigit() and v.strip()), None) or get_str('search_recruiter') or search_recruiter

    co_rec_vals = qp.getlist('co_recruiter_name')
    co_rec_ids = [int(v) for v in co_rec_vals if v.lstrip('-').isdigit()] or None
    co_rec_str = next((v for v in co_rec_vals if not v.lstrip('-').isdigit() and v.strip()), None) or get_str('search_co_recruiter')

    rej_vals = qp.getlist('offer_rejection_reason') or None
    eff_rej_list = rej_vals or ([get_str('search_offer_rejection_reason')] if get_str('search_offer_rejection_reason') else None)

    fin_rej_vals = qp.getlist('finalist_rejection_reason') or None
    eff_fin_rej_list = fin_rej_vals or ([get_str('search_finalist_rejection_reason')] if get_str('search_finalist_rejection_reason') else None)

    p_start, p_end = resolve_period_bounds(
        year=year,
        week_number=week_number,
        month=month,
        start_date=start_date,
        end_date=end_date,
        date_from=date_from,
        date_to=date_to,
    )
    today = local_today()
    cutoff_date = p_end if (p_end is not None and p_end < today) else None

    top_rec_ids = recruiter_id or get_list('recruiter_id')
    top_proj_ids = project_id or get_list('project_id')
    col_proj_ids = get_list('project_name')
    eff_rec_ids = rec_ids or top_rec_ids
    eff_proj_ids = col_proj_ids or top_proj_ids

    facets = {
        "level_name":             get_list('level_name') or get_list('level_id'),
        "status_name":            get_list('status_name') or get_list('status_id'),
        "it_role_name":           get_list('it_role_name') or get_list('it_role_id'),
        "customer":               get_list('customer') or get_list('admin_manager_id'),
        "project_name":           eff_proj_ids,
        "source_name":            get_list('source_name') or get_list('source_id'),
        "internal_transfer_name": get_list('internal_transfer_name') or get_list('internal_transfer_id'),
        "replacement_type_name":  get_list('replacement_type_name') or get_list('replacement_type_id'),
        "employment_type_name":   get_list('employment_type_name') or get_list('employment_type_id'),
        "block_name":             get_list('block_name') or get_list('block_id'),
        "recruiter_name":         eff_rec_ids,
        "co_recruiter_name":      co_rec_ids or get_list('co_recruiter_id'),
        "offer_rejection_reason":    eff_rej_list,
        "finalist_rejection_reason": eff_fin_rej_list,
    }

    return {
        "year": year,
        "week_number": week_number,
        "p_start": p_start,
        "p_end": p_end,
        "cutoff_date": cutoff_date,
        "facets": facets,
        "top_recruiter_id": top_rec_ids,
        "top_project_id": top_proj_ids,
        "col_project_ids": col_proj_ids,
        "rec_ids": rec_ids,
        "co_rec_ids": co_rec_ids,
        "rej_vals": rej_vals,
        "fin_rej_vals": fin_rej_vals,
        "rec_str": rec_str,
        "co_rec_str": co_rec_str,
        "search_feasibility_text": get_str('feasibility_name') or get_str('feasibility_text'),
        "vacancy_ext_id": get_str('vacancy_ext_id'),
        "vacancy_name": get_str('vacancy_name'),
        "candidate_name": get_str('candidate_name'),
        "recommender_name": get_str('recommender_name') or get_str('search_recommender_name'),
        "team_lead_name": get_str('team_lead_name'),
        "city_name": get_str('city_name'),
        "candidate_company": get_str('candidate_company'),
        "ex_employee_name": get_str('ex_employee_name'),
        "unit_id": get_str('unit_id'),
        "iqhr_link": get_str('iqhr_link'),
        "comment": get_str('comment'),
        "search_offer_rejection_reason":    get_str('search_offer_rejection_reason'),
        "search_finalist_rejection_reason": get_str('search_finalist_rejection_reason'),
        "quantity": get_str('quantity'),
        "salary_gross": get_str('salary_gross'),
        "work_duration_days": get_str('work_duration_days'),
        "open_date": get_str('open_date') or get_str('search_open_date'),
        "open_date_from": get_str('open_date_from') or get_str('search_open_date_from'),
        "open_date_to": get_str('open_date_to') or get_str('search_open_date_to'),
        "close_date": get_str('close_date') or get_str('search_close_date'),
        "close_date_from": get_str('close_date_from') or get_str('search_close_date_from'),
        "close_date_to": get_str('close_date_to') or get_str('search_close_date_to'),
        "status_changed_at": get_str('status_changed_at') or get_str('search_status_changed_at'),
        "status_changed_at_from": get_str('status_changed_at_from') or get_str('search_status_changed_at_from'),
        "status_changed_at_to": get_str('status_changed_at_to') or get_str('search_status_changed_at_to'),
        "vacancy_search": vacancy_search or get_str('vacancy_search'),
        "search_vacancy_id": search_vacancy_id or get_str('search_vacancy_id'),
        "search_vacancy_name": search_vacancy_name or get_str('search_vacancy_name'),
        "search_status": search_status or get_str('search_status'),
        "search_candidate": search_candidate or get_str('search_candidate'),
        "only_active_work": (get_str('only_active_work') or get_str('only_with_movements')) in ('true', '1', 'True'),
        "having_metrics": {
            'total_resumes_sent':         get_str('total_resumes_sent'),
            'total_candidates_agreed':    get_str('total_candidates_agreed'),
            'total_interviews_planned':   get_str('total_interviews_planned'),
            'total_interviews_conducted': get_str('total_interviews_conducted'),
            'total_offer_made':           get_str('total_offer_made'),
            'total_offer_accepted':       get_str('total_offer_accepted'),
            'report_count':               get_str('report_count'),
        },
    }


def _date_in_period(
    d: Optional[date],
    p_start: Optional[date],
    p_end: Optional[date],
) -> bool:
    if d is None:
        return False
    if p_start is not None and d < p_start:
        return False
    if p_end is not None and d > p_end:
        return False
    return True


def _week_in_period(yr: Optional[int], wk: Optional[int], fspec: dict) -> bool:
    if not yr or not wk:
        return False
    if fspec.get("week_number") is not None:
        target_y = fspec["year"] if fspec.get("year") is not None else datetime.now().year
        return int(yr) == int(target_y) and int(wk) == int(fspec["week_number"])
    p_start = fspec.get("p_start")
    p_end = fspec.get("p_end")
    if p_start is None and p_end is None:
        return True
    try:
        ws = get_week_start(int(yr), int(wk))
        we = get_week_end(int(yr), int(wk))
    except Exception:
        return False
    if p_start is not None and we < p_start:
        return False
    if p_end is not None and ws > p_end:
        return False
    return True


def _row_has_snapshot_status_movement(row: dict, fspec: dict) -> bool:
    """
    Проверяет, было ли на самом снимке вакансии движение по закрытию или смене статуса
    в выбранном периоде (исключая первичное создание открытой вакансии без изменений).
    """
    p_start = fspec.get("p_start")
    p_end = fspec.get("p_end")
    cd = row.get("close_date")
    if _date_in_period(cd, p_start, p_end):
        return True

    sc = row.get("status_changed_at")
    if _date_in_period(sc, p_start, p_end):
        st_name = (row.get("status_name") or "").strip()
        od = row.get("open_date")
        if st_name != "Открыта" or od is None or sc != od:
            return True
    return False


async def _get_non_funnel_movement_vacancy_ids(
    db: AsyncSession,
    fspec: dict,
    *,
    include_vacancy_dates: bool = True,
) -> set[int]:
    """
    Возвращает множество ID вакансий с нечисловыми движениями за выбранный период
    (или за всё время, если период не задан):
    - закрытие вакансии (close_date в периоде);
    - смена статуса вакансии (status_changed_at в периоде, кроме первичного создания «Открыта»);
    - запись в VacancyHistory о смене статуса/даты закрытия (UPDATE) или этапа кандидата (CANDIDATE_EVENT);
    - событие кандидата (VacancyCandidateEvent) с датой или milestone-неделей в периоде.
    """
    p_start = fspec.get("p_start")
    p_end = fspec.get("p_end")
    has_bounds = (p_start is not None) or (p_end is not None) or (fspec.get("week_number") is not None)
    moved_ids: set[int] = set()

    # 1. Прямые даты на Vacancy (для SQL-режима; в историческом режиме проверяются по снимку)
    if include_vacancy_dates:
        open_res = await db.execute(
            select(Dictionary.id).where(
                Dictionary.type == DictionaryType.VACANCY_STATUS,
                Dictionary.value == "Открыта",
            )
        )
        open_status_ids = [r[0] for r in open_res.all()]

        close_conds = [Vacancy.close_date.is_not(None)]
        status_date_conds = [Vacancy.status_changed_at.is_not(None)]
        if p_start is not None:
            close_conds.append(Vacancy.close_date >= p_start)
            status_date_conds.append(Vacancy.status_changed_at >= p_start)
        if p_end is not None:
            close_conds.append(Vacancy.close_date <= p_end)
            status_date_conds.append(Vacancy.status_changed_at <= p_end)

        non_initial_open_conds = [
            Vacancy.open_date.is_(None),
            Vacancy.status_changed_at != Vacancy.open_date,
        ]
        if open_status_ids:
            non_initial_open_conds.append(
                or_(Vacancy.status_id.not_in(open_status_ids), Vacancy.status_id.is_(None))
            )
        status_date_conds.append(or_(*non_initial_open_conds))

        vac_date_rows = (
            await db.execute(
                select(Vacancy.id).where(or_(and_(*close_conds), and_(*status_date_conds)))
            )
        ).all()
        moved_ids.update(r[0] for r in vac_date_rows if r[0] is not None)

    # 2. История изменений: смена статуса / даты закрытия (UPDATE) и этапы финалистов (CANDIDATE_EVENT)
    hist_rows = (
        await db.execute(
            select(
                VacancyHistory.vacancy_id,
                VacancyHistory.action_type,
                VacancyHistory.changes,
                VacancyHistory.context_snapshot,
                VacancyHistory.created_at,
            ).where(
                VacancyHistory.vacancy_id.is_not(None),
                VacancyHistory.action_type.in_(["UPDATE", "CANDIDATE_EVENT"]),
            )
        )
    ).all()

    for hr in hist_rows:
        if hr.vacancy_id in moved_ids or not hr.changes:
            continue
        try:
            ch_dict = json.loads(hr.changes) if isinstance(hr.changes, str) else hr.changes
        except Exception:
            continue
        if not isinstance(ch_dict, dict):
            continue

        if hr.action_type == "UPDATE":
            if "Статус вакансии" not in ch_dict and "Дата закрытия" not in ch_dict:
                continue
            if not has_bounds:
                moved_ids.add(hr.vacancy_id)
                continue
            cand_dates: list[Optional[date]] = [to_local_date(hr.created_at)]
            for d_key in ("Дата закрытия", "Дата изменения статуса"):
                d_ch = ch_dict.get(d_key)
                if isinstance(d_ch, dict) and d_ch.get("new"):
                    cand_dates.append(_parse_hist_date(str(d_ch["new"])))
            if any(_date_in_period(d, p_start, p_end) for d in cand_dates):
                moved_ids.add(hr.vacancy_id)
        elif hr.action_type == "CANDIDATE_EVENT":
            ctx_dict: dict = {}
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
            card_diff = ctx_dict.get("vacancy_card_diff") if isinstance(ctx_dict.get("vacancy_card_diff"), dict) else {}
            has_stage_or_status = (
                "Этап" in ch_dict
                or "Перенос кандидата" in ch_dict
                or "Статус вакансии" in card_diff
                or "Дата закрытия" in card_diff
            )
            if not has_stage_or_status:
                continue
            if not has_bounds:
                moved_ids.add(hr.vacancy_id)
                continue
            resolved_d = (
                _parse_hist_date(str(ctx_dict["action_date"]))
                if ctx_dict.get("action_date")
                else None
            )
            if resolved_d is None:
                ev_dt_ch = ch_dict.get("Дата события")
                if isinstance(ev_dt_ch, dict) and ev_dt_ch.get("new"):
                    resolved_d = _parse_hist_date(str(ev_dt_ch.get("new")))
            if resolved_d is None:
                resolved_d = _resolve_history_event_date(hr.action_type, ch_dict, hr.created_at)
            if _date_in_period(resolved_d, p_start, p_end):
                moved_ids.add(hr.vacancy_id)

    # 3. События кандидатов (VacancyCandidateEvent): event_date и milestone-недели
    ev_rows = (
        await db.execute(
            select(
                VacancyCandidateEvent.vacancy_id,
                VacancyCandidateEvent.event_date,
                VacancyCandidateEvent.year,
                VacancyCandidateEvent.week_number,
                VacancyCandidateEvent.offer_made_year,
                VacancyCandidateEvent.offer_made_week,
                VacancyCandidateEvent.offer_accepted_year,
                VacancyCandidateEvent.offer_accepted_week,
                VacancyCandidateEvent.rejected_year,
                VacancyCandidateEvent.rejected_week,
            ).where(VacancyCandidateEvent.vacancy_id.is_not(None))
        )
    ).all()

    for ev in ev_rows:
        if ev.vacancy_id in moved_ids:
            continue
        if not has_bounds:
            moved_ids.add(ev.vacancy_id)
            continue
        if _date_in_period(ev.event_date, p_start, p_end):
            moved_ids.add(ev.vacancy_id)
            continue
        for yr, wk in (
            (ev.year, ev.week_number),
            (ev.offer_made_year, ev.offer_made_week),
            (ev.offer_accepted_year, ev.offer_accepted_week),
            (ev.rejected_year, ev.rejected_week),
        ):
            if _week_in_period(yr, wk, fspec):
                moved_ids.add(ev.vacancy_id)
                break

    return moved_ids


def _build_report_join_conditions(fspec: dict) -> list:
    conds = [WeeklyReport.vacancy_id == Vacancy.id]
    week_number = fspec["week_number"]
    year = fspec["year"]
    p_start = fspec["p_start"]
    p_end = fspec["p_end"]

    if week_number is not None:
        y = year if year is not None else datetime.now().year
        conds.append(WeeklyReport.week_number == week_number)
        conds.append(WeeklyReport.year == y)
    elif p_start and p_end:
        conds.append(WeeklyReport.week_start >= p_start)
        conds.append(WeeklyReport.week_start <= p_end)
    elif p_start:
        conds.append(WeeklyReport.week_start >= p_start)
    elif p_end:
        conds.append(WeeklyReport.week_start <= p_end)
    return conds


async def _build_reports_agg_query(
    db: AsyncSession,
    request: Request,
    current_user: User,
    *,
    fspec: Optional[dict] = None,
    include_facets: bool = True,
    include_inactive_rule: bool = True,
    year: Optional[int] = None,
    week_number: Optional[int] = None,
    month: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    recruiter_id: Optional[List[int]] = None,
    project_id: Optional[List[int]] = None,
    vacancy_search: Optional[str] = None,
    search_vacancy_id: Optional[str] = None,
    search_vacancy_name: Optional[str] = None,
    search_recruiter: Optional[str] = None,
    search_candidate: Optional[str] = None,
):
    if fspec is None:
        fspec = _parse_reports_filter_spec(
            request,
            year=year, week_number=week_number, month=month,
            start_date=start_date, end_date=end_date, date_from=date_from, date_to=date_to,
            recruiter_id=recruiter_id, project_id=project_id,
            vacancy_search=vacancy_search, search_vacancy_id=search_vacancy_id,
            search_vacancy_name=search_vacancy_name, search_recruiter=search_recruiter,
            search_candidate=search_candidate,
        )

    conditions = []
    facets = fspec["facets"]

    filter_kwargs = {
        "search_feasibility_text":       fspec["search_feasibility_text"],
        "search_recruiter":              fspec["rec_str"],
        "search_co_recruiter":           fspec["co_rec_str"],
        "search_vacancy_id":             fspec["vacancy_ext_id"],
        "search_position_name":          fspec["vacancy_name"],
        "search_candidate_name":         fspec["candidate_name"],
        "search_recommender_name":       fspec["recommender_name"],
        "search_team_lead_text":         fspec["team_lead_name"],
        "search_city_text":              fspec["city_name"],
        "search_candidate_company":      fspec["candidate_company"],
        "search_ex_employee_name":       fspec["ex_employee_name"],
        "search_unit_id":                fspec["unit_id"],
        "search_iqhr_link":              fspec["iqhr_link"],
        "search_comment":                fspec["comment"],
        "search_quantity":               fspec["quantity"],
        "search_salary_gross":           fspec["salary_gross"],
        "search_work_duration_days":     fspec["work_duration_days"],
        "search_open_date":              fspec["open_date"],
        "search_open_date_from":         fspec["open_date_from"],
        "search_open_date_to":           fspec["open_date_to"],
        "search_close_date":             fspec["close_date"],
        "search_close_date_from":        fspec["close_date_from"],
        "search_close_date_to":          fspec["close_date_to"],
        "search_status_changed_at":      fspec["status_changed_at"],
        "search_status_changed_at_from": fspec["status_changed_at_from"],
        "search_status_changed_at_to":   fspec["status_changed_at_to"],
    }
    if include_facets:
        filter_kwargs.update({
            "status_id":                     facets["status_name"],
            "level_id":                      facets["level_name"],
            "it_role_id":                    facets["it_role_name"],
            "project_id":                    fspec.get("col_project_ids"),
            "admin_manager_id":              facets["customer"],
            "source_id":                     facets["source_name"],
            "block_id":                      facets["block_name"],
            "employment_type_id":            facets["employment_type_name"],
            "replacement_type_id":           facets["replacement_type_name"],
            "internal_transfer_id":          facets["internal_transfer_name"],
            "recruiter_id":                  fspec["rec_ids"],
            "co_recruiter_id":               fspec["co_rec_ids"],
            "offer_rejection_reason":           fspec["rej_vals"],
            "search_offer_rejection_reason":    fspec["search_offer_rejection_reason"],
            "finalist_rejection_reason":        fspec["fin_rej_vals"],
            "search_finalist_rejection_reason": fspec["search_finalist_rejection_reason"],
        })

    wd_matching_ids = await resolve_work_duration_matching_ids(db, fspec["work_duration_days"])

    _, vacancy_conditions = apply_vacancy_filters(
        query=select(Vacancy),
        current_user=current_user,
        work_duration_matching_ids=wd_matching_ids,
        **filter_kwargs,
    )
    conditions.extend(vacancy_conditions)

    if current_user.role == UserRole.RECRUITER:
        from datetime import date as _date
        from models import VacancyDelegation
        today = _date.today()
        delegated_subq = (
            select(VacancyDelegation.vacancy_id)
            .where(
                VacancyDelegation.delegated_to_id == current_user.id,
                VacancyDelegation.is_active == True,
                VacancyDelegation.start_date <= today,
                VacancyDelegation.end_date >= today,
            )
        )
        conditions.append(
            or_(
                Vacancy.recruiter_id == current_user.id,
                Vacancy.co_recruiter_id == current_user.id,
                Vacancy.id.in_(delegated_subq),
            )
        )

    p_start = fspec["p_start"]
    p_end = fspec["p_end"]
    report_join_conditions = _build_report_join_conditions(fspec)

    explicit_status = facets["status_name"]
    if include_inactive_rule and not explicit_status:
        inactive_ids = await _get_inactive_status_ids(db)
        if inactive_ids and (p_start or p_end):
            status_or_conditions = []
            active_cond = or_(Vacancy.status_id.not_in(inactive_ids), Vacancy.status_id.is_(None))
            if p_end:
                active_cond = and_(active_cond, or_(Vacancy.open_date <= p_end, Vacancy.open_date.is_(None)))
            status_or_conditions.append(active_cond)

            if p_start and p_end:
                status_or_conditions.append(
                    and_(
                        Vacancy.status_id.in_(inactive_ids),
                        or_(
                            and_(Vacancy.close_date >= p_start, Vacancy.close_date <= p_end),
                            and_(Vacancy.status_changed_at >= p_start, Vacancy.status_changed_at <= p_end),
                        )
                    )
                )
            elif p_start:
                status_or_conditions.append(
                    and_(
                        Vacancy.status_id.in_(inactive_ids),
                        or_(
                            Vacancy.close_date >= p_start,
                            Vacancy.status_changed_at >= p_start,
                        )
                    )
                )
            elif p_end:
                status_or_conditions.append(
                    and_(
                        Vacancy.status_id.in_(inactive_ids),
                        or_(
                            Vacancy.close_date <= p_end,
                            Vacancy.status_changed_at <= p_end,
                        )
                    )
                )
            conditions.append(or_(*status_or_conditions))
        elif p_end:
            conditions.append(or_(Vacancy.open_date <= p_end, Vacancy.open_date.is_(None)))

    if include_facets:
        if fspec["top_recruiter_id"]:
            if 0 in fspec["top_recruiter_id"]:
                valid_rids = [v for v in fspec["top_recruiter_id"] if v != 0]
                if valid_rids:
                    conditions.append(or_(Vacancy.recruiter_id.in_(valid_rids), Vacancy.recruiter_id.is_(None)))
                else:
                    conditions.append(Vacancy.recruiter_id.is_(None))
            else:
                conditions.append(Vacancy.recruiter_id.in_(fspec["top_recruiter_id"]))
        if fspec["top_project_id"]:
            if 0 in fspec["top_project_id"]:
                valid_pids = [v for v in fspec["top_project_id"] if v != 0]
                if valid_pids:
                    conditions.append(or_(Vacancy.project_id.in_(valid_pids), Vacancy.project_id.is_(None)))
                else:
                    conditions.append(Vacancy.project_id.is_(None))
            else:
                conditions.append(Vacancy.project_id.in_(fspec["top_project_id"]))

    if fspec.get("search_status"):
        ss = str(fspec["search_status"]).strip()
        if _is_empty_kw(ss):
            conditions.append(Vacancy.status_id.is_(None))
        elif ss:
            st_subq = select(Dictionary.id).where(
                Dictionary.type == DictionaryType.VACANCY_STATUS,
                func.lower(func.trim(Dictionary.value)) == ss.lower(),
            )
            conditions.append(Vacancy.status_id.in_(st_subq))

    if fspec["vacancy_search"]:
        vs = fspec["vacancy_search"]
        conditions.append(
            (Vacancy.position_name.ilike(f"%{vs}%")) |
            (Vacancy.vacancy_id.ilike(f"%{vs}%"))
        )

    eff_search_vid = fspec["search_vacancy_id"]
    if eff_search_vid:
        s_vid = str(eff_search_vid).strip()
        if _is_empty_kw(s_vid):
            conditions.append(_empty_text_cond(Vacancy.vacancy_id))
        elif "," in s_vid:
            ids = [x.strip() for x in s_vid.split(",") if x.strip()]
            ids_lower = [x.lower() for x in ids]
            conditions.append(or_(
                func.lower(func.trim(Vacancy.vacancy_id)).in_(ids_lower),
                and_(_empty_text_cond(Vacancy.vacancy_id), cast(Vacancy.id, String).in_(ids)),
            ))
        else:
            conditions.append(or_(
                func.lower(func.trim(Vacancy.vacancy_id)) == s_vid.lower(),
                and_(_empty_text_cond(Vacancy.vacancy_id), cast(Vacancy.id, String) == s_vid),
            ))

    eff_search_vname = fspec["search_vacancy_name"]
    if eff_search_vname:
        sv = str(eff_search_vname).strip()
        if _is_empty_kw(sv):
            conditions.append(_empty_text_cond(Vacancy.position_name))
        else:
            conditions.append(Vacancy.position_name.ilike(f"%{sv}%"))

    eff_search_cand = fspec["search_candidate"]
    if eff_search_cand:
        sc = str(eff_search_cand).strip()
        if _is_empty_kw(sc):
            conditions.append(_empty_text_cond(Vacancy.candidate_name))
        else:
            conditions.append(Vacancy.candidate_name.ilike(f"%{sc}%"))

    agg_q = (
        select(
            Vacancy.id.label('vacancy_db_id'),
            Vacancy.vacancy_id.label('vacancy_ext_id'),
            Vacancy.position_name.label('vacancy_name'),
            func.coalesce(func.sum(WeeklyReport.resumes_sent), 0).label('total_resumes_sent'),
            func.coalesce(func.sum(WeeklyReport.candidates_agreed), 0).label('total_candidates_agreed'),
            func.coalesce(func.sum(WeeklyReport.interviews_planned), 0).label('total_interviews_planned'),
            func.coalesce(func.sum(WeeklyReport.interviews_conducted), 0).label('total_interviews_conducted'),
            func.coalesce(func.sum(WeeklyReport.offer_made), 0).label('total_offer_made'),
            func.coalesce(func.sum(WeeklyReport.offer_accepted), 0).label('total_offer_accepted'),
            func.min(WeeklyReport.created_at).label('first_report_date'),
            func.max(WeeklyReport.updated_at).label('last_updated'),
            func.min(WeeklyReport.year).label('min_year'),
            func.max(WeeklyReport.year).label('max_year'),
            func.count(WeeklyReport.id).label('report_count'),
        )
        .select_from(Vacancy)
        .outerjoin(WeeklyReport, and_(*report_join_conditions))
    )

    if conditions:
        agg_q = agg_q.where(and_(*conditions))

    agg_q = agg_q.group_by(Vacancy.id, Vacancy.vacancy_id, Vacancy.position_name)

    having_specs = [
        ('total_resumes_sent',         func.coalesce(func.sum(WeeklyReport.resumes_sent), 0)),
        ('total_candidates_agreed',    func.coalesce(func.sum(WeeklyReport.candidates_agreed), 0)),
        ('total_interviews_planned',   func.coalesce(func.sum(WeeklyReport.interviews_planned), 0)),
        ('total_interviews_conducted', func.coalesce(func.sum(WeeklyReport.interviews_conducted), 0)),
        ('total_offer_made',           func.coalesce(func.sum(WeeklyReport.offer_made), 0)),
        ('total_offer_accepted',       func.coalesce(func.sum(WeeklyReport.offer_accepted), 0)),
        ('report_count',               func.count(WeeklyReport.id)),
    ]
    having_conditions = []
    for hkey, hexpr in having_specs:
        hval = fspec["having_metrics"].get(hkey)
        if not hval:
            continue
        hval_s = str(hval).strip()
        if not hval_s:
            continue
        if _is_empty_kw(hval_s):
            having_conditions.append(hexpr == 0)
        else:
            parsed_h = parse_numeric_filter(hval_s, int)
            if parsed_h is None:
                having_conditions.append(literal(False))
            else:
                having_conditions.append(hexpr == parsed_h)

    if fspec["only_active_work"]:
        movement_vac_ids = await _get_non_funnel_movement_vacancy_ids(
            db, fspec, include_vacancy_dates=True
        )
        funnel_positive = (
            func.coalesce(func.sum(WeeklyReport.resumes_sent), 0) +
            func.coalesce(func.sum(WeeklyReport.candidates_agreed), 0) +
            func.coalesce(func.sum(WeeklyReport.interviews_planned), 0) +
            func.coalesce(func.sum(WeeklyReport.interviews_conducted), 0) +
            func.coalesce(func.sum(WeeklyReport.offer_made), 0) +
            func.coalesce(func.sum(WeeklyReport.offer_accepted), 0)
        ) > 0
        if movement_vac_ids:
            having_conditions.append(or_(funnel_positive, Vacancy.id.in_(movement_vac_ids)))
        else:
            having_conditions.append(funnel_positive)

    if having_conditions:
        agg_q = agg_q.having(and_(*having_conditions))

    return agg_q


def _matches_historical_fixed_filters(
    row: dict,
    fspec: dict,
    movement_vac_ids: Optional[set[int]] = None,
) -> bool:
    if not row_matches_text_filter(row.get("recruiter_name"), fspec["rec_str"], alt_val=row.get("co_recruiter_name")):
        return False
    if not row_matches_text_filter(row.get("co_recruiter_name"), fspec["co_rec_str"]):
        return False

    if fspec["vacancy_search"]:
        vs = fspec["vacancy_search"].strip().lower()
        if vs not in (row.get("vacancy_name") or "").lower() and vs not in (row.get("vacancy_ext_id") or "").lower():
            return False

    if not row_matches_vacancy_ext_filter(row.get("vacancy_ext_id"), row["id"], fspec["vacancy_ext_id"]):
        return False
    if not row_matches_vacancy_ext_filter(row.get("vacancy_ext_id"), row["id"], fspec["search_vacancy_id"]):
        return False

    if not row_matches_text_filter(row.get("vacancy_name"), fspec["vacancy_name"]):
        return False
    if not row_matches_text_filter(row.get("vacancy_name"), fspec["search_vacancy_name"]):
        return False

    if not row_matches_text_filter(row.get("candidate_name"), fspec["candidate_name"]):
        return False
    if not row_matches_text_filter(row.get("candidate_name"), fspec["search_candidate"]):
        return False

    if not row_matches_text_filter(row.get("feasibility_text"), fspec["search_feasibility_text"], alt_val=row.get("_feasibility_dict_name")):
        return False
    if not row_matches_text_filter(row.get("team_lead_text"), fspec["team_lead_name"], alt_val=row.get("_team_lead_dict_name")):
        return False
    if not row_matches_text_filter(row.get("city_text"), fspec["city_name"], alt_val=row.get("_city_dict_name")):
        return False

    for rk in ("recommender_name", "candidate_company", "ex_employee_name", "unit_id", "iqhr_link", "comment"):
        if not row_matches_text_filter(row.get(rk), fspec[rk]):
            return False

    if fspec.get("search_status"):
        ss = str(fspec["search_status"]).strip()
        st_val = (row.get("status_name") or "").strip()
        if _is_empty_kw(ss):
            if st_val != "":
                return False
        elif st_val.lower() != ss.lower():
            return False

    if not row_matches_num_filter(row.get("quantity"), fspec["quantity"], caster=float):
        return False
    if not row_matches_num_filter(row.get("salary_gross"), fspec["salary_gross"], caster=int):
        return False
    if fspec["work_duration_days"]:
        s_wd = str(fspec["work_duration_days"]).strip()
        if _is_empty_kw(s_wd):
            if row.get("open_date") is not None:
                return False
        elif not row_matches_num_filter(row.get("work_duration_days"), s_wd, caster=int):
            return False

    if not row_matches_date_filters(
        row.get("open_date"), point=fspec["open_date"],
        d_from=fspec["open_date_from"], d_to=fspec["open_date_to"],
    ):
        return False
    if not row_matches_date_filters(
        row.get("close_date"), point=fspec["close_date"],
        d_from=fspec["close_date_from"], d_to=fspec["close_date_to"],
    ):
        return False
    if not row_matches_date_filters(
        row.get("status_changed_at"), point=fspec["status_changed_at"],
        d_from=fspec["status_changed_at_from"], d_to=fspec["status_changed_at_to"],
    ):
        return False

    for hkey, hval in fspec["having_metrics"].items():
        if not row_matches_num_filter(row.get(hkey, 0), hval, empty_is_zero=True, caster=int):
            return False

    if fspec["only_active_work"]:
        movements = (
            (row.get("total_resumes_sent") or 0) +
            (row.get("total_candidates_agreed") or 0) +
            (row.get("total_interviews_planned") or 0) +
            (row.get("total_interviews_conducted") or 0) +
            (row.get("total_offer_made") or 0) +
            (row.get("total_offer_accepted") or 0)
        )
        has_status_or_event_movement = (
            _row_has_snapshot_status_movement(row, fspec)
            or (movement_vac_ids is not None and row["id"] in movement_vac_ids)
        )
        if movements <= 0 and not has_status_or_event_movement:
            return False

    return True


def _make_report_facet_matcher(fspec: dict, inactive_ids: set[int]):
    facets = fspec["facets"]
    p_start = fspec["p_start"]
    p_end = fspec["p_end"]
    explicit_status = facets["status_name"]

    def _matches(row: dict, exclude_key: Optional[str] = None) -> bool:
        if exclude_key == "status_name" or not explicit_status:
            if not row_matches_inactive_period_rule(row, inactive_ids, p_start, p_end):
                return False

        for fkey, kind, attr in _REPORT_FACET_SPECS:
            if fkey == exclude_key:
                continue
            sel = facets.get(fkey)
            if not sel:
                continue
            if kind == "recruiter":
                if not row_matches_recruiter_filter(row.get("recruiter_id"), row.get("co_recruiter_id"), sel):
                    return False
            elif kind in ("rejection", "finalist_rejection"):
                if not row_matches_rejection_filter(row.get(attr), sel):
                    return False
            else:
                if not row_matches_dict_filter(row.get(attr), sel):
                    return False
        return True

    return _matches


async def _load_historical_report_state(
    db: AsyncSession,
    current_user: User,
    fspec: dict,
):
    """Загружает и восстанавливает срез отчёта на cutoff_date для исторических периодов."""
    wr_conds = _build_report_join_conditions(fspec)
    # Отдельно агрегируем WeeklyReport по vacancy_id за выбранный период
    wr_where = [c for c in wr_conds if c is not wr_conds[0]]
    metrics_q = select(
        WeeklyReport.vacancy_id.label('vacancy_db_id'),
        func.coalesce(func.sum(WeeklyReport.resumes_sent), 0).label('total_resumes_sent'),
        func.coalesce(func.sum(WeeklyReport.candidates_agreed), 0).label('total_candidates_agreed'),
        func.coalesce(func.sum(WeeklyReport.interviews_planned), 0).label('total_interviews_planned'),
        func.coalesce(func.sum(WeeklyReport.interviews_conducted), 0).label('total_interviews_conducted'),
        func.coalesce(func.sum(WeeklyReport.offer_made), 0).label('total_offer_made'),
        func.coalesce(func.sum(WeeklyReport.offer_accepted), 0).label('total_offer_accepted'),
        func.min(WeeklyReport.created_at).label('first_report_date'),
        func.max(WeeklyReport.updated_at).label('last_updated'),
        func.min(WeeklyReport.year).label('min_year'),
        func.max(WeeklyReport.year).label('max_year'),
        func.count(WeeklyReport.id).label('report_count'),
    )
    if wr_where:
        metrics_q = metrics_q.where(and_(*wr_where))
    metrics_q = metrics_q.group_by(WeeklyReport.vacancy_id)
    metrics_rows = (await db.execute(metrics_q)).all()
    metrics_map = {m.vacancy_db_id: m for m in metrics_rows}

    vac_q = select(Vacancy).options(*_REPORT_VACANCY_LOAD_OPTIONS)
    if current_user.role == UserRole.RECRUITER:
        from datetime import date as _date
        from models import VacancyDelegation
        today = _date.today()
        delegated_subq = (
            select(VacancyDelegation.vacancy_id)
            .where(
                VacancyDelegation.delegated_to_id == current_user.id,
                VacancyDelegation.is_active == True,
                VacancyDelegation.start_date <= today,
                VacancyDelegation.end_date >= today,
            )
        )
        vac_q = vac_q.where(
            or_(
                Vacancy.recruiter_id == current_user.id,
                Vacancy.co_recruiter_id == current_user.id,
                Vacancy.id.in_(delegated_subq),
            )
        )

    vacancies = (await db.execute(vac_q)).scalars().all()
    refs = await load_reference_maps(db)
    snapshots = await reconstruct_vacancy_snapshots(
        db, vacancies, fspec["cutoff_date"], metrics_map, refs
    )
    movement_vac_ids: Optional[set[int]] = None
    if fspec["only_active_work"]:
        movement_vac_ids = await _get_non_funnel_movement_vacancy_ids(
            db, fspec, include_vacancy_dates=False
        )
    base_rows = [
        s for s in snapshots
        if _matches_historical_fixed_filters(s, fspec, movement_vac_ids=movement_vac_ids)
    ]
    inactive_ids = set(await _get_inactive_status_ids(db))
    matches_facets = _make_report_facet_matcher(fspec, inactive_ids)
    return base_rows, matches_facets, refs


def _snapshot_to_report_item(s: dict) -> dict:
    od = s.get("open_date")
    cd = s.get("close_date")
    sc = s.get("status_changed_at")
    frd = s.get("first_report_date")
    lu = s.get("last_updated") or frd
    return {
        "id":                         s["id"],
        "vacancy_id":                 s["vacancy_id"],
        "vacancy_ext_id":             s.get("vacancy_ext_id"),
        "vacancy_name":               s.get("vacancy_name"),
        "open_date":                  od.isoformat() if od else None,
        "close_date":                 cd.isoformat() if cd else None,
        "quantity":                   s.get("quantity"),
        "level_name":                 s.get("level_name"),
        "status_name":                s.get("status_name"),
        "it_role_name":               s.get("it_role_name"),
        "customer":                   s.get("customer"),
        "admin_manager_name":         s.get("admin_manager_name"),
        "team_lead_name":             s.get("team_lead_name"),
        "recruiter_name":             s.get("recruiter_name"),
        "co_recruiter_name":          s.get("co_recruiter_name"),
        "co_recruiter_id":            s.get("co_recruiter_id"),
        "project_name":               s.get("project_name"),
        "city_name":                  s.get("city_name"),
        "source_name":                s.get("source_name"),
        "internal_transfer_name":     s.get("internal_transfer_name"),
        "recommender_name":           s.get("recommender_name"),
        "status_changed_at":          sc.isoformat() if sc else None,
        "candidate_name":             s.get("candidate_name"),
        "comment":                    s.get("comment"),
        "candidate_company":          s.get("candidate_company"),
        "replacement_type_name":      s.get("replacement_type_name"),
        "ex_employee_name":           s.get("ex_employee_name"),
        "unit_id":                    s.get("unit_id"),
        "employment_type_name":       s.get("employment_type_name"),
        "feasibility_name":           s.get("feasibility_name"),
        "iqhr_link":                  s.get("iqhr_link"),
        "offer_rejection_reason":     s.get("offer_rejection_reason"),
        "finalist_rejection_reason":  s.get("finalist_rejection_reason"),
        "block_name":                 s.get("block_name"),
        "work_duration_days":         s.get("work_duration_days"),
        "salary_gross":               s.get("salary_gross"),
        "year":                       s.get("year", "None"),
        "total_resumes_sent":         s.get("total_resumes_sent", 0),
        "total_candidates_agreed":    s.get("total_candidates_agreed", 0),
        "total_interviews_planned":   s.get("total_interviews_planned", 0),
        "total_interviews_conducted": s.get("total_interviews_conducted", 0),
        "total_offer_made":           s.get("total_offer_made", 0),
        "total_offer_accepted":       s.get("total_offer_accepted", 0),
        "first_report_date":          frd.isoformat() if frd else None,
        "last_updated":               lu.isoformat() if lu else None,
        "report_count":               s.get("report_count", 0),
    }


def _snapshot_to_excel_row(s: dict) -> dict:
    od = s.get("open_date")
    cd = s.get("close_date")
    sc = s.get("status_changed_at")
    frd = s.get("first_report_date")
    lu = s.get("last_updated")
    min_y = s.get("min_year")
    max_y = s.get("max_year")
    yr_str = f"{min_y}" if (min_y == max_y and min_y is not None) else (f"{min_y}-{max_y}" if min_y and max_y else "")
    return {
        "ID вакансии":                s.get("vacancy_ext_id") or "",
        "Дата открытия":              od.strftime("%d.%m.%Y") if od else "",
        "Количество":                 s.get("quantity") if s.get("quantity") is not None else "",
        "Уровень специалиста":        s.get("level_name") or "",
        "Вакансия":                   s.get("vacancy_name") or "",
        "Статус вакансии":            s.get("status_name") or "",
        "ИТ роль":                    s.get("it_role_name") or "",
        "Адм. руководитель":          s.get("admin_manager_name") or "",
        "Тимлид":                     s.get("team_lead_name") or "",
        "Проект":                     s.get("project_name") or "",
        "Передано заказчику":         s.get("total_resumes_sent", 0),
        "Резюме одобрено":            s.get("total_candidates_agreed", 0),
        "Собеседования факт":         s.get("total_interviews_conducted", 0),
        "Собеседования план":         s.get("total_interviews_planned", 0),
        "Оффер сделан":               s.get("total_offer_made", 0),
        "Оффер принят":               s.get("total_offer_accepted", 0),
        "Причина отказа от Оффера":   s.get("offer_rejection_reason") or "",
        "Причина отказа финалисту":   s.get("finalist_rejection_reason") or "",
        "Город":                      s.get("city_name") or "",
        "Источник найма":             s.get("source_name") or "",
        "Внутренний перевод":         s.get("internal_transfer_name") or "",
        "ФИО рекомендателя":          s.get("recommender_name") or "",
        "Дата изм. статуса":          sc.strftime("%d.%m.%Y") if sc else "",
        "Дата закрытия":              cd.strftime("%d.%m.%Y") if cd else "",
        "ФИО кандидата":              s.get("candidate_name") or "",
        "Комментарий":                s.get("comment") or "",
        "Компания кандидата":         s.get("candidate_company") or "",
        "Новая / Замена":             s.get("replacement_type_name") or "",
        "ФИО бывшего сотр.":          s.get("ex_employee_name") or "",
        "ID ШЕ":                      s.get("unit_id") or "",
        "Вид занятости":              s.get("employment_type_name") or "",
        "ТЭО проекта":                s.get("feasibility_name") or "",
        "Ссылка IQHR":                s.get("iqhr_link") or "",
        "Рекрутер":                   s.get("recruiter_name") or "",
        "Доп. рекрутер":              s.get("co_recruiter_name") or "",
        "Блок":                       s.get("block_name") or "",
        "Срок работы (дней)":         s.get("work_duration_days") if s.get("work_duration_days") is not None else "",
        "Зарплата кандидатов Gross":  s.get("salary_gross") or "",
        "Год":                        yr_str,
        "Кол-во отчётов":             s.get("report_count", 0),
        "Дата создания":              frd.strftime("%d.%m.%Y %H:%M") if frd else "",
        "Дата обновления":            lu.strftime("%d.%m.%Y %H:%M") if lu else "",
    }


def _write_reports_excel_response(excel_rows: list[dict]) -> Response:
    df = pd.DataFrame(excel_rows)
    output = BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        df.to_excel(writer, sheet_name="Отчеты", index=False)
        if len(excel_rows) > 0:
            wb = writer.book
            ws = writer.sheets["Отчеты"]
            ws.autofilter(0, 0, len(excel_rows), len(df.columns) - 1)
            hdr_fmt = wb.add_format({
                'bold': True, 'bg_color': '#F5F5F5', 'border': 1,
                'align': 'center', 'valign': 'vcenter', 'text_wrap': True,
            })
            for idx, col in enumerate(df.columns):
                max_len = max(df[col].astype(str).map(len).max() if len(df) > 0 else 0, len(col)) + 2
                ws.set_column(idx, idx, min(max_len, 40))
                ws.write(0, idx, col, hdr_fmt)
            ws.freeze_panes(1, 0)
    output.seek(0)

    filename = f"reports_export_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/filter-options")
async def get_report_filter_options(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    year: Optional[int] = Query(None),
    week_number: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    recruiter_id: Optional[List[int]] = Query(None),
    project_id: Optional[List[int]] = Query(None),
    vacancy_search: Optional[str] = Query(None),
    search_vacancy_id: Optional[str] = Query(None),
    search_vacancy_name: Optional[str] = Query(None),
    search_recruiter: Optional[str] = Query(None),
    search_status: Optional[str] = Query(None),
    search_candidate: Optional[str] = Query(None),
):
    """
    Возвращает взаимозависимые опции фильтров столбцов для вкладки «Отчеты»
    с учётом периода (включая исторический срез) и всех остальных активных фильтров.
    """
    fspec = _parse_reports_filter_spec(
        request,
        year=year, week_number=week_number, month=month,
        start_date=start_date, end_date=end_date, date_from=date_from, date_to=date_to,
        recruiter_id=recruiter_id, project_id=project_id,
        vacancy_search=vacancy_search, search_vacancy_id=search_vacancy_id,
        search_vacancy_name=search_vacancy_name, search_recruiter=search_recruiter,
        search_status=search_status,
        search_candidate=search_candidate,
    )

    if fspec["cutoff_date"] is not None:
        base_rows, matches_facets, refs = await _load_historical_report_state(db, current_user, fspec)
        return compute_faceted_options(
            base_rows, matches_facets, refs, field_specs=_REPORT_FACET_SPECS
        )

    agg_q = await _build_reports_agg_query(
        db=db, request=request, current_user=current_user,
        fspec=fspec, include_facets=False, include_inactive_rule=False,
    )
    matched_subq = agg_q.subquery()
    base_rows_q = (
        select(
            Vacancy.id,
            Vacancy.level_id,
            Vacancy.status_id,
            Vacancy.it_role_id,
            Vacancy.admin_manager_id,
            Vacancy.project_id,
            Vacancy.source_id,
            Vacancy.internal_transfer_id,
            Vacancy.replacement_type_id,
            Vacancy.employment_type_id,
            Vacancy.block_id,
            Vacancy.recruiter_id,
            Vacancy.co_recruiter_id,
            Vacancy.offer_rejection_reason,
            Vacancy.finalist_rejection_reason,
            Vacancy.open_date,
            Vacancy.close_date,
            Vacancy.status_changed_at,
        )
        .join(matched_subq, Vacancy.id == matched_subq.c.vacancy_db_id)
    )
    rows = [dict(r._mapping) for r in (await db.execute(base_rows_q)).all()]
    refs = await load_reference_maps(db)
    inactive_ids = set(await _get_inactive_status_ids(db))
    matches_facets = _make_report_facet_matcher(fspec, inactive_ids)

    return compute_faceted_options(
        rows, matches_facets, refs, field_specs=_REPORT_FACET_SPECS
    )


@router.get("/all")
async def get_all_reports(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=10000),
    year: Optional[int] = Query(None),
    week_number: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    recruiter_id: Optional[List[int]] = Query(None),
    project_id: Optional[List[int]] = Query(None),
    vacancy_search: Optional[str] = Query(None),
                          
    sort_field: Optional[str] = Query(None),
    sort_order: Optional[str] = Query("desc"),
                                   
    search_vacancy_id: Optional[str] = Query(None),
    search_vacancy_name: Optional[str] = Query(None),
    search_recruiter: Optional[str] = Query(None),
    search_status: Optional[str] = Query(None),
    search_candidate: Optional[str] = Query(None),
):
    fspec = _parse_reports_filter_spec(
        request,
        year=year, week_number=week_number, month=month,
        start_date=start_date, end_date=end_date, date_from=date_from, date_to=date_to,
        recruiter_id=recruiter_id, project_id=project_id,
        vacancy_search=vacancy_search, search_vacancy_id=search_vacancy_id,
        search_vacancy_name=search_vacancy_name, search_recruiter=search_recruiter,
        search_status=search_status,
        search_candidate=search_candidate,
    )

    if fspec["cutoff_date"] is not None:
        base_rows, matches_facets, _ = await _load_historical_report_state(db, current_user, fspec)
        matched = [r for r in base_rows if matches_facets(r)]
        total = len(matched)
        ordered = sort_snapshot_rows(matched, sort_field=sort_field, sort_order=sort_order)
        page_rows = ordered[skip: skip + limit]
        return {"items": [_snapshot_to_report_item(s) for s in page_rows], "total": total}

    agg_q = await _build_reports_agg_query(
        db=db,
        request=request,
        current_user=current_user,
        fspec=fspec,
    )

    count_subq = agg_q.subquery()
    count_q = select(func.count()).select_from(count_subq)
    total = (await db.execute(count_q)).scalar()

    dialect_name = getattr(getattr(db, "bind", None), "dialect", None)
    dialect_str = dialect_name.name if dialect_name else "postgresql"
    wd_sort_expr = (
        await build_work_duration_sort_expr(db)
        if sort_field and any(f.strip() == "work_duration_days" for f in sort_field.split(","))
        else None
    )
    agg_q = _apply_reports_sorting(
        agg_q,
        sort_field=sort_field,
        sort_order=sort_order,
        dialect_name=dialect_str,
        work_duration_expr=wd_sort_expr,
    )
    agg_q = agg_q.offset(skip).limit(limit)

    rows = (await db.execute(agg_q)).all()

    vacancy_ids = [r.vacancy_db_id for r in rows]
    if vacancy_ids:
        vac_q = (
            select(Vacancy)
            .options(*_REPORT_VACANCY_LOAD_OPTIONS)
            .where(Vacancy.id.in_(vacancy_ids))
        )
        vac_result = await db.execute(vac_q)
        vac_map = {v.id: v for v in vac_result.scalars().all()}
    else:
        vac_map = {}

    from services.vacancy_snapshot_service import _baseline_vacancy_dict, _finalize_computed_fields
    items = []
    for r in rows:
        v = vac_map.get(r.vacancy_db_id)
        if v:
            snap = _finalize_computed_fields(_baseline_vacancy_dict(v, r), as_of_date=None)
            items.append(_snapshot_to_report_item(snap))
        else:
            items.append({
                "id": r.vacancy_db_id, "vacancy_id": r.vacancy_db_id,
                "vacancy_ext_id": r.vacancy_ext_id, "vacancy_name": r.vacancy_name,
            })

    return {"items": items, "total": total}


@router.get("/all/export")
async def export_all_reports(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    year: Optional[int] = Query(None),
    week_number: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    recruiter_id: Optional[List[int]] = Query(None),
    project_id: Optional[List[int]] = Query(None),
    vacancy_search: Optional[str] = Query(None),
    sort_field: Optional[str] = Query(None),
    sort_order: Optional[str] = Query("desc"),
    search_vacancy_id: Optional[str] = Query(None),
    search_vacancy_name: Optional[str] = Query(None),
    search_status: Optional[str] = Query(None),
    search_candidate: Optional[str] = Query(None),
):
    fspec = _parse_reports_filter_spec(
        request,
        year=year, week_number=week_number, month=month,
        start_date=start_date, end_date=end_date, date_from=date_from, date_to=date_to,
        recruiter_id=recruiter_id, project_id=project_id,
        vacancy_search=vacancy_search, search_vacancy_id=search_vacancy_id,
        search_vacancy_name=search_vacancy_name, search_status=search_status,
        search_candidate=search_candidate,
    )

    if fspec["cutoff_date"] is not None:
        base_rows, matches_facets, _ = await _load_historical_report_state(db, current_user, fspec)
        matched = [r for r in base_rows if matches_facets(r)]
        ordered = sort_snapshot_rows(matched, sort_field=sort_field, sort_order=sort_order)
        return _write_reports_excel_response([_snapshot_to_excel_row(s) for s in ordered])

    agg_q = await _build_reports_agg_query(
        db=db,
        request=request,
        current_user=current_user,
        fspec=fspec,
    )

    dialect_name = getattr(getattr(db, "bind", None), "dialect", None)
    dialect_str = dialect_name.name if dialect_name else "postgresql"
    wd_sort_expr = (
        await build_work_duration_sort_expr(db)
        if sort_field and any(f.strip() == "work_duration_days" for f in sort_field.split(","))
        else None
    )
    agg_q = _apply_reports_sorting(
        agg_q,
        sort_field=sort_field,
        sort_order=sort_order,
        dialect_name=dialect_str,
        work_duration_expr=wd_sort_expr,
    )

    rows = (await db.execute(agg_q)).all()

    vacancy_ids = [r.vacancy_db_id for r in rows]
    vac_map = {}
    if vacancy_ids:
        vac_q = (
            select(Vacancy)
            .options(*_REPORT_VACANCY_LOAD_OPTIONS)
            .where(Vacancy.id.in_(vacancy_ids))
        )
        vac_result = await db.execute(vac_q)
        vac_map = {v.id: v for v in vac_result.scalars().all()}

    from services.vacancy_snapshot_service import _baseline_vacancy_dict, _finalize_computed_fields
    excel_rows = []
    for r in rows:
        v = vac_map.get(r.vacancy_db_id)
        if v:
            snap = _finalize_computed_fields(_baseline_vacancy_dict(v, r), as_of_date=None)
            excel_rows.append(_snapshot_to_excel_row(snap))

    return _write_reports_excel_response(excel_rows)

@router.get("/{report_id}", response_model=WeeklyReportResponse)
async def get_report(
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
                                     
    result = await db.execute(
        select(WeeklyReport)
        .options(selectinload(WeeklyReport.vacancy))
        .where(WeeklyReport.id == report_id)
    )
    report = result.scalar_one_or_none()
    
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отчет не найден")
    
    if current_user.role == UserRole.RECRUITER and report.vacancy.recruiter_id != current_user.id and report.vacancy.co_recruiter_id != current_user.id:
        delegation_svc = DelegationService(db)
        if not await delegation_svc.has_delegated_access(report.vacancy.id, current_user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Нет доступа к этому отчету")
    
    return report

@router.patch("/{report_id}", response_model=WeeklyReportResponse)
async def update_report(
    report_id: int,
    report_data: WeeklyReportUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
                                                                       
    result = await db.execute(
        select(WeeklyReport)
        .options(selectinload(WeeklyReport.vacancy).selectinload(Vacancy.status))
        .where(WeeklyReport.id == report_id)
    )
    report = result.scalar_one_or_none()

    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отчет не найден")

    vac_status_val = (
        report.vacancy.status.value
        if report.vacancy and report.vacancy.status
        else None
    )
    if vac_status_val in ("Hold", "Отмена"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Нельзя редактировать отчёт для вакансии в статусе «{vac_status_val}»",
        )

    if current_user.role == UserRole.RECRUITER:
        if not is_week_editable_for_recruiter(report.week_number, report.year):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Рекрутер может редактировать отчеты только за текущую и предыдущую недели"
            )
        if report.vacancy.recruiter_id != current_user.id and report.vacancy.co_recruiter_id != current_user.id:
            delegation_svc = DelegationService(db)
            if not await delegation_svc.has_delegated_access(report.vacancy.id, current_user.id):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Нет доступа к этому отчету")

    update_data = report_data.model_dump(exclude_unset=True)

    _old_metrics = {
        "resumes_sent":         report.resumes_sent,
        "candidates_agreed":    report.candidates_agreed,
        "interviews_planned":   report.interviews_planned,
        "interviews_conducted": report.interviews_conducted,
        "offer_made":           report.offer_made,
        "offer_accepted":       report.offer_accepted,
    }

    _old_reason = report.offer_rejection_reason
    _old_comment = report.comment

    if report.user_id is None:
        report.user_id = current_user.id

    for field, value in update_data.items():
        setattr(report, field, value)

    # If offer_rejection_reason or comment was updated, reflect on vacancy level as well
    if "offer_rejection_reason" in update_data and report.vacancy:
        report.vacancy.offer_rejection_reason = report.offer_rejection_reason
    if "finalist_rejection_reason" in update_data and report.vacancy:
        report.vacancy.finalist_rejection_reason = report.finalist_rejection_reason
    if "comment" in update_data and report.vacancy:
        report.vacancy.comment = report.comment

    await db.commit()
    await db.refresh(report)

    try:
        from services.vacancy_history_service import VacancyHistoryService
        from services.candidate_event_service import CandidateEventService
        _hist2 = VacancyHistoryService(db)
        _new_metrics = {
            "resumes_sent":         report.resumes_sent,
            "candidates_agreed":    report.candidates_agreed,
            "interviews_planned":   report.interviews_planned,
            "interviews_conducted": report.interviews_conducted,
            "offer_made":           report.offer_made,
            "offer_accepted":       report.offer_accepted,
        }
        await _hist2.record_report_updated(
            vacancy_id=report.vacancy_id,
            vacancy_name=report.vacancy.position_name if report.vacancy else f"Вакансия #{report.vacancy_id}",
            week_number=report.week_number,
            year=report.year,
            old_metrics=_old_metrics,
            new_metrics=_new_metrics,
            user=current_user,
            old_offer_rejection_reason=_old_reason,
            new_offer_rejection_reason=report.offer_rejection_reason,
            old_comment=_old_comment,
            new_comment=report.comment,
            vacancy=report.vacancy,
        )
        await CandidateEventService(db).sync_from_report_save(
            vacancy_id=report.vacancy_id,
            week_number=report.week_number,
            year=report.year,
            offer_rejection_reason=report.offer_rejection_reason,
            old_offer_rejection_reason=_old_reason,
            offer_made_delta=(report.offer_made or 0) - (_old_metrics.get("offer_made") or 0),
            offer_accepted_delta=(report.offer_accepted or 0) - (_old_metrics.get("offer_accepted") or 0),
            comment=report.comment,
            current_user=current_user,
        )
        await db.commit()
        await FastAPICache.clear(namespace="dashboards")
    except Exception:
        import logging, traceback
        logging.getLogger(__name__).warning(
            "history REPORT update failed:\n%s", traceback.format_exc()
        )

    return report

@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_report(
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
                                
    result = await db.execute(
        select(WeeklyReport)
        .options(selectinload(WeeklyReport.vacancy))
        .where(WeeklyReport.id == report_id)
    )
    report = result.scalar_one_or_none()
    
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отчет не найден")
    
    if current_user.role == UserRole.RECRUITER:
        if not is_week_editable_for_recruiter(report.week_number, report.year):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Рекрутер может удалять отчеты только за текущую и предыдущую недели"
            )
        if report.vacancy.recruiter_id != current_user.id and report.vacancy.co_recruiter_id != current_user.id:
            delegation_svc = DelegationService(db)
            if not await delegation_svc.has_delegated_access(report.vacancy.id, current_user.id):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Нет доступа к этому отчету")
    
    from fastapi_cache import FastAPICache
    await db.delete(report)
    await db.commit()
    await FastAPICache.clear(namespace="dashboards")
    return None