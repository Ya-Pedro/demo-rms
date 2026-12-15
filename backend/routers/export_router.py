\
\
\
\
   
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_
from sqlalchemy.orm import selectinload
from typing import Optional, List
from io import BytesIO
from datetime import datetime, timedelta, date
from enum import Enum
import pandas as pd

from database import get_db
from models import User, Vacancy, WeeklyReport, UserRole
from schemas import SmartExportRequest
from auth import get_current_user
from services.vacancy_filter import (
    apply_vacancy_filters,
    resolve_work_duration_matching_ids,
    build_work_duration_sort_expr,
)
from services.repositories.vacancy_repository import apply_vacancy_sorting
from services.vacancy_service import get_current_week_info

router = APIRouter(prefix="/export", tags=["Экспорт"])

class ExportPeriod(str, Enum):
    CURRENT_WEEK = "current_week"
    CURRENT_MONTH = "current_month"
    LAST_MONTH = "last_month"
    CURRENT_YEAR = "current_year"
    ALL_TIME = "all_time"
    CUSTOM = "custom"

def get_period_dates(period: str, start_date: Optional[date] = None, end_date: Optional[date] = None):
                                                   
    today = datetime.now().date()
    
    if period == "current_week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    elif period == "current_month":
        start = today.replace(day=1)
        if today.month == 12:
            end = today.replace(year=today.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            end = today.replace(month=today.month + 1, day=1) - timedelta(days=1)
    elif period == "last_month":
        first_of_this = today.replace(day=1)
        end = first_of_this - timedelta(days=1)
        start = end.replace(day=1)
    elif period == "current_year":
        start = today.replace(month=1, day=1)
        end = today.replace(month=12, day=31)
    elif period == "custom" and start_date and end_date:
        start = start_date
        end = end_date
    else:            
        start = None
        end = None
    
    return start, end

def _build_export_period_conditions(
    period: Optional[str],
    filter_start: Optional[date],
    filter_end: Optional[date],
) -> list:
    conds = []
    if period == "current_week":
        wn, yr = get_current_week_info()
        conds.append(WeeklyReport.week_number == wn)
        conds.append(WeeklyReport.year == yr)
    elif filter_start or filter_end:
        if filter_start:
            conds.append(WeeklyReport.week_start >= filter_start)
        if filter_end:
            conds.append(WeeklyReport.week_start <= filter_end)
    return conds


def build_vacancy_query_with_filters(
    query,
    current_user: User,
    filters: Optional[dict] = None,
    search: Optional[str] = None,
    sort_field: Optional[str] = None,
    sort_order: Optional[str] = "desc",
    filter_start: Optional[date] = None,
    filter_end: Optional[date] = None,
    dialect_name: str = "postgresql",
    period_conditions: Optional[list] = None,
    work_duration_matching_ids: Optional[list[int]] = None,
    work_duration_expr=None,
):
    kwargs: dict = {}
    if filters:
        for field, values in filters.items():
            if values:
                kwargs[field] = values

    query, _ = apply_vacancy_filters(
        query,
        current_user,
        search=search,
        date_from=filter_start,
        date_to=filter_end,
        period_conditions=period_conditions,
        work_duration_matching_ids=work_duration_matching_ids,
        **kwargs,
    )

    funnel_col_map = None
    if sort_field:
        fields = [f.strip() for f in sort_field.split(",")]
        funnel_keys = {
            "resume_at_customer", "resume_approved", "interviews_fact",
            "interviews_plan", "offer_made", "offer_accepted",
        }
        if any(f in funnel_keys for f in fields):
            metrics_subq = select(
                WeeklyReport.vacancy_id.label("_mv_id"),
                func.coalesce(func.sum(WeeklyReport.resumes_sent), 0).label("_mv_resumes_sent"),
                func.coalesce(func.sum(WeeklyReport.candidates_agreed), 0).label("_mv_candidates_agreed"),
                func.coalesce(func.sum(WeeklyReport.interviews_conducted), 0).label("_mv_interviews_conducted"),
                func.coalesce(func.sum(WeeklyReport.interviews_planned), 0).label("_mv_interviews_planned"),
                func.coalesce(func.sum(WeeklyReport.offer_made), 0).label("_mv_offer_made"),
                func.coalesce(func.sum(WeeklyReport.offer_accepted), 0).label("_mv_offer_accepted"),
            )
            if period_conditions:
                metrics_subq = metrics_subq.where(and_(*period_conditions))
            metrics_subq = metrics_subq.group_by(WeeklyReport.vacancy_id).subquery()
            query = query.outerjoin(metrics_subq, Vacancy.id == metrics_subq.c._mv_id)
            funnel_col_map = {
                "resume_at_customer": metrics_subq.c._mv_resumes_sent,
                "resume_approved": metrics_subq.c._mv_candidates_agreed,
                "interviews_fact": metrics_subq.c._mv_interviews_conducted,
                "interviews_plan": metrics_subq.c._mv_interviews_planned,
                "offer_made": metrics_subq.c._mv_offer_made,
                "offer_accepted": metrics_subq.c._mv_offer_accepted,
            }

    query = apply_vacancy_sorting(
        query,
        sort_field=sort_field,
        sort_order=sort_order,
        funnel_col_map=funnel_col_map,
        dialect_name=dialect_name,
        work_duration_expr=work_duration_expr,
    )

    return query

def get_report_date(r) -> Optional[date]:
    if r.week_start:
        return r.week_start
    if r.year and r.week_number:
        try:
            return date.fromisocalendar(r.year, r.week_number, 1)
        except Exception:
            return None
    return None

def build_excel_from_vacancies(
    vacancies: List[Vacancy],
    period: str,
    filter_start: Optional[date] = None,
    filter_end: Optional[date] = None,
) -> tuple[BytesIO, str]:
    data = []
    for v in vacancies:
        reports = v.weekly_reports or []
        if filter_start or filter_end:
            def rep_matches(r):
                rd = get_report_date(r)
                if not rd:
                    return False
                if filter_start and rd < filter_start:
                    return False
                if filter_end and rd > filter_end:
                    return False
                return True
            reports = [r for r in reports if rep_matches(r)]
        elif period == "current_week":
            cur_year, cur_week, _ = datetime.now().isocalendar()
            reports = [r for r in reports if r.week_number == cur_week and r.year == cur_year]
        resume_at_customer = sum(r.resumes_sent or 0        for r in reports)
        resume_approved    = sum(r.candidates_agreed or 0   for r in reports)
        interviews_fact    = sum(r.interviews_conducted or 0 for r in reports)
        interviews_plan    = sum(r.interviews_planned or 0  for r in reports)
        offer_made         = sum(r.offer_made or 0          for r in reports)
        offer_accepted     = sum(r.offer_accepted or 0      for r in reports)

        work_duration = v.work_duration_days
        if work_duration is None and v.open_date and v.close_date:
            work_duration = (v.close_date - v.open_date).days

        row = {
            "ID вакансии":                    v.vacancy_id or "",
            "Дата открытия":                  v.open_date.strftime("%d.%m.%Y") if v.open_date else "",
            "Количество":                     v.quantity or 0,
            "Уровень специалиста":            v.level.value if v.level else "",
            "Вакансия":                       v.position_name or "",
            "Статус вакансии":                v.status.value if v.status else "",
            "ИТ роль":                        v.it_role.value if v.it_role else "",
            "Адм. руководитель":              v.admin_manager.value if v.admin_manager else "",
            "Тимлид":                         v.team_lead.value if v.team_lead else (v.team_lead_text or ""),
            "Проект":                         v.project.value if v.project else "",
            "Передано заказчику":             resume_at_customer,
            "Резюме одобрено":                resume_approved,
            "Собеседования факт":             interviews_fact,
            "Собеседования план":             interviews_plan,
            "Оффер сделан":                   offer_made,
            "Оффер принят":                   offer_accepted,
            "Причина отказа от Оффера":       v.offer_rejection_reason or "",
            "Причина отказа финалисту":       v.finalist_rejection_reason or "",
            "Город":                          v.city.value if v.city else (v.city_text or ""),
            "Источник найма":                 v.source.value if v.source else "",
            "Внутренний перевод":             v.internal_transfer.value if v.internal_transfer else "",
            "ФИО рекомендателя":              v.recommender_name or "",
            "Дата изм. статуса":              v.status_changed_at.strftime("%d.%m.%Y") if v.status_changed_at else "",
            "Дата закрытия":                  v.close_date.strftime("%d.%m.%Y") if v.close_date else "",
            "ФИО кандидата":                  v.candidate_name or "",
            "Комментарий":                    v.comment or "",
            "Компания кандидата":             v.candidate_company or "",
            "Новая / Замена":                 v.replacement_type.value if v.replacement_type else "",
            "ФИО бывшего сотр.":              v.ex_employee_name or "",
            "ID ШЕ":                          v.unit_id or "",
            "Вид занятости":                  v.employment_type.value if v.employment_type else "",
            "ТЭО проекта":                    v.feasibility_text or (v.feasibility.value if v.feasibility else ""),
            "Ссылка IQHR":                    v.iqhr_link or "",
            "Рекрутер":                       v.recruiter.full_name if v.recruiter else "",
            "Доп. рекрутер":                  v.co_recruiter.full_name if v.co_recruiter else "",
            "Блок":                           v.block.value if v.block else "",
            "Срок работы (дней)":             work_duration if work_duration is not None else "",
            "Зарплата кандидатов Gross":      v.salary_gross or "",
        }
        data.append(row)

    df = pd.DataFrame(data)

    output = BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df.to_excel(writer, sheet_name='Вакансии', index=False, startrow=0)

        workbook  = writer.book
        worksheet = writer.sheets['Вакансии']

        if len(data) > 0:
            max_row = len(data)
            max_col = len(df.columns) - 1
            worksheet.add_table(0, 0, max_row, max_col, {
                'name': 'VacanciesTable',
                'style': 'Table Style Medium 9',
                'columns': [{'header': col} for col in df.columns],
            })
            for idx, col in enumerate(df.columns):
                max_len = max(df[col].astype(str).map(len).max(), len(col)) + 2
                worksheet.set_column(idx, idx, min(max_len, 35))

    output.seek(0)

    period_names = {
        "current_week": "week", "current_month": "month",
        "current_year": "year", "all_time": "all", "custom": "custom",
    }
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    filename = f"vacancies_{period_names.get(period, 'export')}_{timestamp}.xlsx"

    return output, filename

@router.get("/vacancies")
async def export_vacancies_excel(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    period: ExportPeriod = Query(ExportPeriod.ALL_TIME, description="Export period"),
    start_date: Optional[date] = Query(None, description="Custom start date"),
    end_date: Optional[date] = Query(None, description="Custom end date"),
                                                          
    status_id: Optional[List[int]] = Query(None),
    exclude_status_id: Optional[List[int]] = Query(None),
    project_id: Optional[List[int]] = Query(None),
    recruiter_id: Optional[List[int]] = Query(None),
    co_recruiter_id: Optional[List[int]] = Query(None),
    search_recruiter: Optional[str] = Query(None),
    search_co_recruiter: Optional[str] = Query(None),
    it_role_id: Optional[List[int]] = Query(None),
    level_id: Optional[List[int]] = Query(None),
    city_id: Optional[List[int]] = Query(None),
    source_id: Optional[List[int]] = Query(None),
    block_id: Optional[List[int]] = Query(None),
    employment_type_id: Optional[List[int]] = Query(None),
    feasibility_id: Optional[List[str]] = Query(None),
    replacement_type_id: Optional[List[int]] = Query(None),
    admin_manager_id: Optional[List[int]] = Query(None),
    team_lead_id: Optional[List[int]] = Query(None),
    internal_transfer_id: Optional[List[int]] = Query(None),
                         
    search_vacancy_id: Optional[str] = Query(None),
    search_position_name: Optional[str] = Query(None),
    search_candidate_name: Optional[str] = Query(None),
    search_candidate_company: Optional[str] = Query(None),
    search_ex_employee_name: Optional[str] = Query(None),
    search_unit_id: Optional[str] = Query(None),
    search_salary_gross: Optional[str] = Query(None),
    search_iqhr_link: Optional[str] = Query(None),
    search_feasibility_text: Optional[str] = Query(None),
    search_recommender_name: Optional[str] = Query(None),
    recommender_name: Optional[str] = Query(None),
    offer_rejection_reason: Optional[List[str]] = Query(None),
    search_offer_rejection_reason: Optional[str] = Query(None),
    finalist_rejection_reason: Optional[List[str]] = Query(None),
    search_finalist_rejection_reason: Optional[str] = Query(None),
):
    query = select(Vacancy).options(
        selectinload(Vacancy.recruiter),
        selectinload(Vacancy.co_recruiter),
        selectinload(Vacancy.level),
        selectinload(Vacancy.status),
        selectinload(Vacancy.it_role),
        selectinload(Vacancy.admin_manager),
        selectinload(Vacancy.team_lead),
        selectinload(Vacancy.project),
        selectinload(Vacancy.city),
        selectinload(Vacancy.source),
        selectinload(Vacancy.internal_transfer),
        selectinload(Vacancy.replacement_type),
        selectinload(Vacancy.employment_type),
        selectinload(Vacancy.feasibility),
        selectinload(Vacancy.block),
        selectinload(Vacancy.weekly_reports),
    )
    
    filter_start, filter_end = get_period_dates(period.value, start_date, end_date)
    export_period_conds = _build_export_period_conditions(period.value, filter_start, filter_end)
    query, _ = apply_vacancy_filters(
        query,
        current_user,
        period_conditions=export_period_conds,
        status_id=status_id,
        exclude_status_id=exclude_status_id,
        project_id=project_id,
        recruiter_id=recruiter_id,
        co_recruiter_id=co_recruiter_id,
        search_recruiter=search_recruiter,
        search_co_recruiter=search_co_recruiter,
        it_role_id=it_role_id,
        level_id=level_id,
        city_id=city_id,
        source_id=source_id,
        block_id=block_id,
        employment_type_id=employment_type_id,
        feasibility_id=feasibility_id,
        replacement_type_id=replacement_type_id,
        admin_manager_id=admin_manager_id,
        team_lead_id=team_lead_id,
        internal_transfer_id=internal_transfer_id,
        search_vacancy_id=search_vacancy_id,
        search_position_name=search_position_name,
        search_candidate_name=search_candidate_name,
        search_candidate_company=search_candidate_company,
        search_ex_employee_name=search_ex_employee_name,
        search_unit_id=search_unit_id,
        search_salary_gross=search_salary_gross,
        search_iqhr_link=search_iqhr_link,
        search_feasibility_text=search_feasibility_text,
        search_recommender_name=search_recommender_name or recommender_name,
        offer_rejection_reason=offer_rejection_reason,
        search_offer_rejection_reason=search_offer_rejection_reason,
        finalist_rejection_reason=finalist_rejection_reason,
        search_finalist_rejection_reason=search_finalist_rejection_reason,
    )
    query = query.order_by(Vacancy.id)
    result = await db.execute(query)
    all_vacancies = result.scalars().all()

    def vacancy_matches_period(v: Vacancy) -> bool:
        if v.quantity == 0.001:
            return False
        if period == ExportPeriod.ALL_TIME or (not filter_start and not filter_end):
            return True

        if filter_end and v.open_date and v.open_date > filter_end:
            return False

        st_name = v.status.value if v.status else None

        if st_name == "Закрыта":
            if not v.close_date:
                return False
            if filter_start and v.close_date < filter_start:
                return False
            if filter_end and v.close_date > filter_end:
                return False
            return True

        if st_name == "Отмена":
            if v.status_changed_at is None:
                return True
            if filter_start and v.status_changed_at < filter_start:
                return False
            if filter_end and v.status_changed_at > filter_end:
                return False
            return True

        if st_name == "Hold":
            if v.status_changed_at is None:
                return True
            filter_year = (filter_end or filter_start).year if (filter_end or filter_start) else None
            if filter_year and v.status_changed_at.year != filter_year:
                return False
            return True

        return True

    vacancies = [v for v in all_vacancies if vacancy_matches_period(v)]

    output, filename = build_excel_from_vacancies(vacancies, period.value, filter_start, filter_end)
    
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        }
    )

@router.post("/vacancies/smart")
async def export_vacancies_smart(
    export_request: SmartExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
\
\
\
\
\
\
\
\
\
\
\
\
\
\
\
\
\
\
       
    
                                    
    query = select(Vacancy).options(
        selectinload(Vacancy.recruiter),
        selectinload(Vacancy.co_recruiter),
        selectinload(Vacancy.level),
        selectinload(Vacancy.status),
        selectinload(Vacancy.it_role),
        selectinload(Vacancy.admin_manager),
        selectinload(Vacancy.team_lead),
        selectinload(Vacancy.project),
        selectinload(Vacancy.city),
        selectinload(Vacancy.source),
        selectinload(Vacancy.internal_transfer),
        selectinload(Vacancy.replacement_type),
        selectinload(Vacancy.employment_type),
        selectinload(Vacancy.feasibility),
        selectinload(Vacancy.block),
        selectinload(Vacancy.weekly_reports),
    )
    
    filter_start, filter_end = get_period_dates(
        export_request.period or "all_time",
        export_request.start_date,
        export_request.end_date
    )
    
    filters_to_apply = export_request.filters if export_request.apply_filters else None
    
    dialect_obj = getattr(getattr(db, "bind", None), "dialect", None)
    dialect_str = dialect_obj.name if dialect_obj else "postgresql"

    export_period_conds = _build_export_period_conditions(
        export_request.period or "all_time",
        filter_start,
        filter_end,
    )
    wd_matching_ids = None
    if filters_to_apply:
        wd_matching_ids = await resolve_work_duration_matching_ids(
            db,
            filters_to_apply.get("search_work_duration_days") or filters_to_apply.get("work_duration_days"),
        )
    wd_sort_expr = (
        await build_work_duration_sort_expr(db)
        if export_request.sort_field
        and any(f.strip() == "work_duration_days" for f in export_request.sort_field.split(","))
        else None
    )

    query = build_vacancy_query_with_filters(
        query=query,
        current_user=current_user,
        filters=filters_to_apply,
        search=export_request.search if export_request.apply_filters else None,
        sort_field=export_request.sort_field,
        sort_order=export_request.sort_order,
        filter_start=filter_start,
        filter_end=filter_end,
        dialect_name=dialect_str,
        period_conditions=export_period_conds,
        work_duration_matching_ids=wd_matching_ids,
        work_duration_expr=wd_sort_expr,
    )
    
    result = await db.execute(query)
    vacancies = result.scalars().all()
    
    output, filename = build_excel_from_vacancies(
        vacancies,
        export_request.period or "all_time",
        filter_start,
        filter_end,
    )
    
                                                    
    if export_request.apply_filters and export_request.filters:
        filename = filename.replace(".xlsx", "_filtered.xlsx")
    
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        }
    )