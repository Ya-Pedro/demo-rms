\
\
\
\
   
from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional, List, Dict, Any, Tuple
from io import BytesIO
import logging
import json
import re
from uuid import uuid4
import pandas as pd
from fastapi_cache import FastAPICache

from database import get_db
from models import User, Dictionary, DictionaryType, UserRole, Vacancy, WeeklyReport, SystemSetting
from schemas import (
    VacancyCreate,
    VacancyUpdate,
    VacancyResponse,
    VacancyListResponse,
    BulkDeleteRequest,
    BulkAssignRecruiterRequest,
    VacancyTableViewConfig,
    VacancyTableViewConfigResponse,
)
from auth import get_current_user, get_password_hash
from services.vacancy_service import VacancyService, vacancy_to_dict, get_current_week_info, get_current_week_monday
from datetime import datetime, timezone, date

router = APIRouter(prefix="/vacancies", tags=["Вакансии"])
logger = logging.getLogger(__name__)

@router.get("", response_model=VacancyListResponse)
async def get_vacancies(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    status_id: Optional[List[int]] = Query(None),
    exclude_status_id: Optional[List[int]] = Query(None),
    level_id: Optional[List[int]] = Query(None),
    it_role_id: Optional[List[int]] = Query(None),
    project_id: Optional[List[int]] = Query(None),
    admin_manager_id: Optional[List[int]] = Query(None),
    source_id: Optional[List[int]] = Query(None),
    block_id: Optional[List[int]] = Query(None),
    employment_type_id: Optional[List[int]] = Query(None),
    feasibility_id: Optional[List[str]] = Query(None),
    replacement_type_id: Optional[List[int]] = Query(None),
    internal_transfer_id: Optional[List[int]] = Query(None),
    recruiter_id: Optional[List[int]] = Query(None),
    co_recruiter_id: Optional[List[int]] = Query(None),
    search_recruiter: Optional[str] = Query(None),
    search_co_recruiter: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    search_vacancy_id: Optional[str] = Query(None),
    search_position_name: Optional[str] = Query(None),
    search_candidate_name: Optional[str] = Query(None),
    search_candidate_company: Optional[str] = Query(None),
    search_ex_employee_name: Optional[str] = Query(None),
    search_unit_id: Optional[str] = Query(None),
    search_iqhr_link: Optional[str] = Query(None),
    search_salary_gross: Optional[str] = Query(None),
    search_city_text: Optional[str] = Query(None),
    search_team_lead_text: Optional[str] = Query(None),
    search_feasibility_text: Optional[str] = Query(None),
    search_quantity: Optional[str] = Query(None),
    search_work_duration_days: Optional[str] = Query(None),
    search_resume_at_customer: Optional[str] = Query(None),
    search_resume_approved: Optional[str] = Query(None),
    search_interviews_fact: Optional[str] = Query(None),
    search_interviews_plan: Optional[str] = Query(None),
    search_offer_made: Optional[str] = Query(None),
    search_offer_accepted: Optional[str] = Query(None),
    search_offer_rejection_reason: Optional[str] = Query(None),
    offer_rejection_reason: Optional[List[str]] = Query(None),
    search_finalist_rejection_reason: Optional[str] = Query(None),
    finalist_rejection_reason: Optional[List[str]] = Query(None),
    search_comment: Optional[str] = Query(None),
    search_recommender_name: Optional[str] = Query(None),
    recommender_name: Optional[str] = Query(None),
    search_open_date: Optional[str] = Query(None),
    search_close_date: Optional[str] = Query(None),
    search_status_changed_at: Optional[str] = Query(None),
    search_open_date_from: Optional[str] = Query(None),
    search_open_date_to: Optional[str] = Query(None),
    search_close_date_from: Optional[str] = Query(None),
    search_close_date_to: Optional[str] = Query(None),
    search_status_changed_at_from: Optional[str] = Query(None),
    search_status_changed_at_to: Optional[str] = Query(None),
    open_date: Optional[str] = Query(None),
    close_date: Optional[str] = Query(None),
    status_changed_at: Optional[str] = Query(None),
    open_date_from: Optional[str] = Query(None),
    open_date_to: Optional[str] = Query(None),
    close_date_from: Optional[str] = Query(None),
    close_date_to: Optional[str] = Query(None),
    status_changed_at_from: Optional[str] = Query(None),
    status_changed_at_to: Optional[str] = Query(None),
    sort_field: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: Optional[str] = Query("desc"),
    week_number: Optional[int] = Query(None),
    year: Optional[int] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
):
    print(f"DEBUG get_vacancies: user={current_user.email}, role={current_user.role}, exclude_status_id={exclude_status_id}", flush=True)
    sort_field = sort_field or sort_by
    filter_params = {k: v for k, v in locals().items()
                     if k not in ("db", "current_user", "skip", "limit",
                                  "sort_field", "sort_by", "sort_order", "week_number",
                                  "year", "start_date", "end_date")}
    filter_params["search_recommender_name"] = filter_params.get("search_recommender_name") or recommender_name
    filter_params["search_open_date"] = filter_params.get("search_open_date") or open_date
    filter_params["search_close_date"] = filter_params.get("search_close_date") or close_date
    filter_params["search_status_changed_at"] = filter_params.get("search_status_changed_at") or status_changed_at
    filter_params["search_open_date_from"] = filter_params.get("search_open_date_from") or open_date_from
    filter_params["search_open_date_to"] = filter_params.get("search_open_date_to") or open_date_to
    filter_params["search_close_date_from"] = filter_params.get("search_close_date_from") or close_date_from
    filter_params["search_close_date_to"] = filter_params.get("search_close_date_to") or close_date_to
    filter_params["search_status_changed_at_from"] = filter_params.get("search_status_changed_at_from") or status_changed_at_from
    filter_params["search_status_changed_at_to"] = filter_params.get("search_status_changed_at_to") or status_changed_at_to
    service = VacancyService(db)
    vacancies, total, metrics_map = await service.list_vacancies(
        current_user=current_user, skip=skip, limit=limit,
        sort_field=sort_field, sort_order=sort_order,
        week_number=week_number, year=year,
        start_date=start_date, end_date=end_date,
        filter_params=filter_params,
    )
    items = [VacancyResponse(**vacancy_to_dict(v, metrics_map.get(v.id))) for v in vacancies]
    return VacancyListResponse(items=items, total=total)

@router.post("", response_model=VacancyResponse, status_code=status.HTTP_201_CREATED)
async def create_vacancy(
    vacancy_data: VacancyCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = VacancyService(db)
    vacancy, metrics = await service.create_vacancy(vacancy_data.model_dump(), current_user)
    await FastAPICache.clear(namespace="dashboards")
    return VacancyResponse(**vacancy_to_dict(vacancy, metrics))

@router.post("/bulk-delete", status_code=status.HTTP_200_OK)
async def bulk_delete_vacancies(
    body: BulkDeleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Массовое удаление вакансий — только для суперадмина."""
    if current_user.role != UserRole.SUPERADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Только для суперадмина")
    
    if body.delete_all:
        from sqlalchemy import select
        from models import Vacancy
        result = await db.execute(select(Vacancy.id))
        body.ids = result.scalars().all()
        
    if not body.ids:
        raise HTTPException(status_code=400, detail="Список ID пуст")

    service = VacancyService(db)
    deleted = 0
    errors = []
    for vid in body.ids:
        try:
            await service.delete_vacancy(vid, current_user)
            deleted += 1
        except HTTPException as e:
            errors.append(f"ID {vid}: {e.detail}")
        except Exception as e:
            errors.append(f"ID {vid}: {str(e)}")

    await FastAPICache.clear(namespace="dashboards")
    return {"deleted": deleted, "errors": errors}

@router.post("/bulk-assign-recruiter", status_code=status.HTTP_200_OK)
async def bulk_assign_recruiter(
    body: BulkAssignRecruiterRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Массовое назначение рекрутера на выбранные вакансии."""
    if current_user.role not in (UserRole.SUPERADMIN, UserRole.ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Только для администраторов")
    
    if not body.ids:
        raise HTTPException(status_code=400, detail="Список ID пуст")

    result = await db.execute(select(User).where(User.id == body.recruiter_id, User.is_active == True))
    target_recruiter = result.scalar_one_or_none()
    if not target_recruiter:
        raise HTTPException(status_code=404, detail="Указанный рекрутер не найден или неактивен")

    service = VacancyService(db)
    assigned = 0
    errors = []
    for vid in body.ids:
        try:
            await service.update_vacancy(vid, {"recruiter_id": body.recruiter_id}, current_user)
            assigned += 1
        except Exception as e:
            errors.append(f"ID {vid}: {str(e)}")

    await FastAPICache.clear(namespace="dashboards")
    return {"assigned": assigned, "assigned_count": assigned, "errors": errors}


_VACANCY_FACET_SPECS = [
    ("level_id",               "dict",        "level_id"),
    ("status_id",              "dict",        "status_id"),
    ("it_role_id",             "dict",        "it_role_id"),
    ("admin_manager_id",       "dict",        "admin_manager_id"),
    ("project_id",             "dict",        "project_id"),
    ("source_id",              "dict",        "source_id"),
    ("internal_transfer_id",   "dict",        "internal_transfer_id"),
    ("replacement_type_id",    "dict",        "replacement_type_id"),
    ("employment_type_id",     "dict",        "employment_type_id"),
    ("block_id",               "dict",        "block_id"),
    ("feasibility_id",         "feasibility", "feasibility_id"),
    ("recruiter_id",           "recruiter",   "recruiter_id"),
    ("co_recruiter_id",        "user",        "co_recruiter_id"),
    ("offer_rejection_reason",    "rejection",          "offer_rejection_reason"),
    ("finalist_rejection_reason", "finalist_rejection", "finalist_rejection_reason"),
]

_VACANCY_FIXED_STR_PARAMS = (
    "search", "search_vacancy_id", "vacancy_id", "search_position_name", "position_name",
    "search_candidate_name", "candidate_name", "search_candidate_company", "candidate_company",
    "search_ex_employee_name", "ex_employee_name", "search_unit_id", "unit_id",
    "search_iqhr_link", "iqhr_link", "search_salary_gross", "salary_gross",
    "search_city_text", "city_text", "search_team_lead_text", "team_lead_text",
    "search_feasibility_text", "feasibility_text", "search_comment", "comment",
    "search_recommender_name", "recommender_name", "search_recruiter", "search_co_recruiter",
    "search_quantity", "quantity", "search_work_duration_days", "work_duration_days",
    "search_resume_at_customer", "resume_at_customer",
    "search_resume_approved", "resume_approved",
    "search_interviews_fact", "interviews_fact",
    "search_interviews_plan", "interviews_plan",
    "search_offer_made", "offer_made",
    "search_offer_accepted", "offer_accepted",
    "search_open_date", "open_date", "search_open_date_from", "open_date_from", "search_open_date_to", "open_date_to",
    "search_close_date", "close_date", "search_close_date_from", "close_date_from", "search_close_date_to", "close_date_to",
    "search_status_changed_at", "status_changed_at",
    "search_status_changed_at_from", "status_changed_at_from",
    "search_status_changed_at_to", "status_changed_at_to",
)


@router.get("/filter-options")
async def get_vacancy_filter_options(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает взаимозависимые опции фильтров столбцов для вкладки «Вакансии».
    Для каждой колонки применяются все активные фильтры, кроме фильтра самой этой колонки.
    """
    from services.vacancy_filter import apply_vacancy_filters, resolve_work_duration_matching_ids
    from services.vacancy_snapshot_service import (
        load_reference_maps,
        row_matches_dict_filter,
        row_matches_recruiter_filter,
        row_matches_rejection_filter,
        compute_faceted_options,
    )

    qp = request.query_params

    def _get_int_list(key: str) -> Optional[List[int]]:
        vals = qp.getlist(key)
        res = [int(v) for v in vals if v.lstrip("-").isdigit()]
        return res if res else None

    def _get_feasibility_list(key: str) -> Optional[List[Any]]:
        vals = qp.getlist(key)
        res: List[Any] = []
        for v in vals:
            sv = str(v).strip()
            if not sv:
                continue
            if sv.startswith("text:"):
                res.append(sv)
            elif sv.lstrip("-").isdigit():
                res.append(int(sv))
            else:
                res.append(sv)
        return res if res else None

    def _get_opt_int(key: str) -> Optional[int]:
        v = qp.get(key)
        if v is not None and v.lstrip("-").isdigit():
            return int(v)
        return None

    def _get_str(key: str) -> Optional[str]:
        v = qp.get(key)
        return v if v else None

    exclude_status_id = _get_int_list("exclude_status_id")
    fixed_params: Dict[str, Any] = {}
    if exclude_status_id:
        fixed_params["exclude_status_id"] = exclude_status_id
    for pk in ("city_id", "team_lead_id"):
        vals = _get_int_list(pk)
        if vals:
            fixed_params[pk] = vals
    for sk in _VACANCY_FIXED_STR_PARAMS:
        sv = _get_str(sk)
        if sv is not None:
            fixed_params[sk] = sv

    # Собираем алиасы, как в get_vacancies
    fixed_params["search_recommender_name"] = fixed_params.get("search_recommender_name") or fixed_params.get("recommender_name")
    fixed_params["search_open_date"] = fixed_params.get("search_open_date") or fixed_params.get("open_date")
    fixed_params["search_close_date"] = fixed_params.get("search_close_date") or fixed_params.get("close_date")
    fixed_params["search_status_changed_at"] = fixed_params.get("search_status_changed_at") or fixed_params.get("status_changed_at")
    fixed_params["search_open_date_from"] = fixed_params.get("search_open_date_from") or fixed_params.get("open_date_from")
    fixed_params["search_open_date_to"] = fixed_params.get("search_open_date_to") or fixed_params.get("open_date_to")
    fixed_params["search_close_date_from"] = fixed_params.get("search_close_date_from") or fixed_params.get("close_date_from")
    fixed_params["search_close_date_to"] = fixed_params.get("search_close_date_to") or fixed_params.get("close_date_to")
    fixed_params["search_status_changed_at_from"] = fixed_params.get("search_status_changed_at_from") or fixed_params.get("status_changed_at_from")
    fixed_params["search_status_changed_at_to"] = fixed_params.get("search_status_changed_at_to") or fixed_params.get("status_changed_at_to")
    for alias_pair in (
        ("search_vacancy_id", "vacancy_id"),
        ("search_quantity", "quantity"),
        ("search_salary_gross", "salary_gross"),
        ("search_work_duration_days", "work_duration_days"),
        ("search_resume_at_customer", "resume_at_customer"),
        ("search_resume_approved", "resume_approved"),
        ("search_interviews_fact", "interviews_fact"),
        ("search_interviews_plan", "interviews_plan"),
        ("search_offer_made", "offer_made"),
        ("search_offer_accepted", "offer_accepted"),
    ):
        fixed_params[alias_pair[0]] = fixed_params.get(alias_pair[0]) or fixed_params.get(alias_pair[1])
    fixed_params = {k: v for k, v in fixed_params.items() if v is not None}

    active_facets: Dict[str, Any] = {
        key: (_get_feasibility_list(key) if kind == "feasibility" else _get_int_list(key))
        for key, kind, _ in _VACANCY_FACET_SPECS
        if kind not in ("rejection", "finalist_rejection")
    }
    rej_vals = qp.getlist("offer_rejection_reason")
    if not rej_vals and _get_str("search_offer_rejection_reason"):
        rej_vals = [_get_str("search_offer_rejection_reason")]
    active_facets["offer_rejection_reason"] = rej_vals or None

    fin_rej_vals = qp.getlist("finalist_rejection_reason")
    if not fin_rej_vals and _get_str("search_finalist_rejection_reason"):
        fin_rej_vals = [_get_str("search_finalist_rejection_reason")]
    active_facets["finalist_rejection_reason"] = fin_rej_vals or None

    period_conditions = VacancyService(db)._build_period_conditions(
        week_number=_get_opt_int("week_number"),
        year=_get_opt_int("year"),
        start_date=_get_str("start_date"),
        end_date=_get_str("end_date"),
    )
    wd_matching_ids = await resolve_work_duration_matching_ids(
        db,
        fixed_params.get("search_work_duration_days") or fixed_params.get("work_duration_days"),
    )

    base_q = select(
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
        Vacancy.feasibility_id,
        Vacancy.feasibility_text,
        Vacancy.recruiter_id,
        Vacancy.co_recruiter_id,
        Vacancy.offer_rejection_reason,
        Vacancy.finalist_rejection_reason,
    )
    base_q, _ = apply_vacancy_filters(
        base_q,
        current_user,
        period_conditions=period_conditions,
        work_duration_matching_ids=wd_matching_ids,
        **fixed_params,
    )
    rows = [dict(r._mapping) for r in (await db.execute(base_q)).all()]

    refs = await load_reference_maps(db)
    feas_id_to_val = {
        d["id"]: d["value"]
        for d in refs["dict_ordered"].get(DictionaryType.FEASIBILITY.value, [])
    }

    def _matches_except(row: dict, exclude_key: str) -> bool:
        for fkey, sel in active_facets.items():
            if fkey == exclude_key or not sel:
                continue
            if fkey == "recruiter_id":
                if not row_matches_recruiter_filter(row["recruiter_id"], row["co_recruiter_id"], sel):
                    return False
            elif fkey == "feasibility_id":
                if not row_matches_dict_filter(
                    row["feasibility_id"], sel,
                    text_fallback=row["feasibility_text"], dict_id_to_val=feas_id_to_val,
                ):
                    return False
            elif fkey == "offer_rejection_reason":
                if not row_matches_rejection_filter(row["offer_rejection_reason"], sel):
                    return False
            elif fkey == "finalist_rejection_reason":
                if not row_matches_rejection_filter(row["finalist_rejection_reason"], sel):
                    return False
            else:
                if not row_matches_dict_filter(row[fkey], sel):
                    return False
        return True

    return compute_faceted_options(
        rows,
        _matches_except,
        refs,
        field_specs=_VACANCY_FACET_SPECS,
        exclude_status_ids=set(exclude_status_id or []),
    )


VACANCY_TABLE_VIEW_CONFIG_KEY = "VACANCY_TABLE_VIEW_CONFIG"


def _normalize_table_view_config(payload: VacancyTableViewConfig) -> VacancyTableViewConfig:
    seen_block_ids = set()
    clean_blocks = []
    for block in payload.blocks:
        bid = block.id.strip()
        blabel = block.label.strip()
        if not bid or not blabel:
            raise HTTPException(status_code=422, detail="Идентификатор и название блока не могут быть пустыми")
        if bid in seen_block_ids:
            raise HTTPException(status_code=422, detail=f"Дублирующийся идентификатор блока: {bid}")
        seen_block_ids.add(bid)
        dedup_keys = list(dict.fromkeys(k.strip() for k in block.keys if isinstance(k, str) and k.strip()))
        raw_color = block.color.strip() if isinstance(block.color, str) and block.color.strip() else None
        if raw_color and not re.match(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$", raw_color):
            raise HTTPException(status_code=422, detail=f"Некорректный цвет блока: {raw_color}")
        clean_blocks.append({"id": bid, "label": blabel, "keys": dedup_keys, "color": raw_color})

    seen_preset_ids = set()
    clean_presets = []
    for preset in payload.presets:
        pid = preset.id.strip()
        plabel = preset.label.strip()
        if not pid or not plabel:
            raise HTTPException(status_code=422, detail="Идентификатор и название вида не могут быть пустыми")
        if pid == "all":
            raise HTTPException(status_code=422, detail="Идентификатор 'all' зарезервирован для вида «Все»")
        if pid in seen_preset_ids:
            raise HTTPException(status_code=422, detail=f"Дублирующийся идентификатор вида: {pid}")
        seen_preset_ids.add(pid)
        dedup_cols = list(dict.fromkeys(c.strip() for c in preset.columns if isinstance(c, str) and c.strip()))
        clean_presets.append({"id": pid, "label": plabel, "columns": dedup_cols})

    return VacancyTableViewConfig(blocks=clean_blocks, presets=clean_presets)


@router.get("/table-view-config", response_model=VacancyTableViewConfigResponse)
async def get_vacancy_table_view_config(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(
        select(SystemSetting).where(SystemSetting.key == VACANCY_TABLE_VIEW_CONFIG_KEY)
    )
    row = res.scalar_one_or_none()
    if not row or not row.value:
        return VacancyTableViewConfigResponse(config=None, updated_at=None, updated_by=None)
    try:
        parsed = VacancyTableViewConfig.model_validate(json.loads(row.value))
    except Exception:
        logger.warning("Invalid JSON in %s; falling back to default config", VACANCY_TABLE_VIEW_CONFIG_KEY)
        return VacancyTableViewConfigResponse(config=None, updated_at=row.updated_at, updated_by=row.updated_by)
    return VacancyTableViewConfigResponse(
        config=parsed,
        updated_at=row.updated_at,
        updated_by=row.updated_by,
    )


@router.put("/table-view-config", response_model=VacancyTableViewConfigResponse)
async def update_vacancy_table_view_config(
    payload: VacancyTableViewConfig,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Настраивать блоки столбцов и виды таблицы может только суперадминистратор",
        )
    normalized = _normalize_table_view_config(payload)
    serialized = json.dumps(normalized.model_dump(), ensure_ascii=False)
    res = await db.execute(
        select(SystemSetting).where(SystemSetting.key == VACANCY_TABLE_VIEW_CONFIG_KEY)
    )
    row = res.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if row:
        row.value = serialized
        row.updated_at = now
        row.updated_by = current_user.email
    else:
        row = SystemSetting(
            key=VACANCY_TABLE_VIEW_CONFIG_KEY,
            value=serialized,
            description="Глобальная конфигурация блоков столбцов и видов таблицы вакансий",
            updated_at=now,
            updated_by=current_user.email,
        )
        db.add(row)
    await db.commit()
    await db.refresh(row)
    return VacancyTableViewConfigResponse(
        config=normalized,
        updated_at=row.updated_at,
        updated_by=row.updated_by,
    )


@router.delete("/table-view-config", response_model=VacancyTableViewConfigResponse)
async def reset_vacancy_table_view_config(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Сбрасывать блоки столбцов и виды таблицы может только суперадминистратор",
        )
    res = await db.execute(
        select(SystemSetting).where(SystemSetting.key == VACANCY_TABLE_VIEW_CONFIG_KEY)
    )
    row = res.scalar_one_or_none()
    if row:
        await db.delete(row)
        await db.commit()
    return VacancyTableViewConfigResponse(config=None, updated_at=None, updated_by=None)


@router.get("/{vacancy_id}", response_model=VacancyResponse)
async def get_vacancy(
    vacancy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = VacancyService(db)
    vacancy = await service.get_vacancy_or_404(vacancy_id)
    await service.check_recruiter_access(vacancy, current_user)
    period_conditions = service._build_period_conditions(None, None, None, None)
    metrics_map = await service.repo.get_weekly_metrics(
        [vacancy.id], period_conditions, current_user=current_user
    )
    return VacancyResponse(**vacancy_to_dict(vacancy, metrics_map.get(vacancy.id)))

@router.patch("/{vacancy_id}", response_model=VacancyResponse)
async def update_vacancy(
    vacancy_id: int,
    vacancy_data: VacancyUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = VacancyService(db)
    vacancy, metrics = await service.update_vacancy(
        vacancy_id, vacancy_data.model_dump(exclude_unset=True), current_user
    )
    await FastAPICache.clear(namespace="dashboards")
    return VacancyResponse(**vacancy_to_dict(vacancy, metrics))

@router.delete("/{vacancy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_vacancy(
    vacancy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = VacancyService(db)
    await service.delete_vacancy(vacancy_id, current_user)
    await FastAPICache.clear(namespace="dashboards")

EMPTY_DATE_STRINGS = {
    "-", "—", "–", "нет", "н/д", "н\\д", "n/a", "none", "null",
    ".", "/", "\\", "не указано", "отсутствует", "0", "00.00.0000"
}

def _norm_str(s) -> str:
    if s is None or pd.isna(s):
        return ""
    cleaned = (
        str(s)
        .replace("\xa0", " ")
        .replace("\n", " ")
        .replace("\r", " ")
        .replace("\\", " ")
        .replace("/", " ")
    )
    return " ".join(cleaned.strip().lower().split()).rstrip(":.")

def _clean_dict_val(v) -> str:
    s = _norm_str(v).replace(" +", "+").replace("+ ", "+")
    if s == "внутренее совместительство":
        s = "внутреннее совместительство"
    return s

COLUMN_DEFINITIONS = [
    {
        "field": "vacancy_id",
        "display": "ID вакансии",
        "aliases": ["id вакансии", "ид вакансии", "id", "ид", "номер вакансии", "№ вакансии", "vacancy id", "vacancy_id"],
        "type": "string",
    },
    {
        "field": "position_name",
        "display": "Вакансия",
        "aliases": ["вакансия", "позиция", "наименование вакансии", "название вакансии", "должность", "position_name"],
        "type": "string",
    },
    {
        "field": "quantity",
        "display": "Количество",
        "aliases": ["количество", "кол-во", "кол-во вакансий", "кол во вакансий", "количество вакансий", "quantity"],
        "type": "int",
        "min": 1,
    },
    {
        "field": "salary_gross",
        "display": "Зарплата кандидатов Gross",
        "aliases": ["зарплата кандидатов gross", "зарплата gross", "зарплата", "gross", "оклад", "зарплата кандидатов", "salary_gross"],
        "type": "int",
        "min": 0,
    },
    {
        "field": "candidate_name",
        "display": "ФИО кандидата",
        "aliases": ["фио кандидата", "кандидат", "фио", "candidate_name"],
        "type": "string",
    },
    {
        "field": "candidate_company",
        "display": "Компания кандидата",
        "aliases": ["компания из которой пришел кандидат", "компания кандидата", "текущая компания кандидата", "компания", "candidate_company"],
        "type": "string",
    },
    {
        "field": "ex_employee_name",
        "display": "ФИО бывшего сотр.",
        "aliases": ["фио бывшего сотрудника", "фио бывшего сотр.", "фио бывшего сотр", "бывший сотрудник", "ex_employee_name"],
        "type": "string",
    },
    {
        "field": "unit_id",
        "display": "ID ШЕ",
        "aliases": ["id ше", "ид ше", "ше", "id штатной единицы", "unit_id"],
        "type": "string",
    },
    {
        "field": "iqhr_link",
        "display": "Ссылка IQHR",
        "aliases": [
            "ссылка на вакансию iqhr (если вакансия не заведена- указывай грейд в строчке)",
            "ссылка на вакансию iqhr",
            "ссылка iqhr",
            "ссылка на заявку iqhr",
            "ссылка на iqhr",
            "iqhr",
            "iqhr_link",
        ],
        "type": "string",
    },
    {
        "field": "comment",
        "display": "Комментарий",
        "aliases": ["комментарий", "комментарии", "comment"],
        "type": "string",
    },
    {
        "field": "offer_rejection_reason",
        "display": "Причина отказа от Оффера",
        "aliases": ["причина отказа от оффера", "причина отказа от оффер", "причина отказа", "offer_rejection_reason"],
        "type": "string",
    },
    {
        "field": "finalist_rejection_reason",
        "display": "Причина отказа финалисту",
        "aliases": ["причина отказа финалисту", "причина отказа кандидату", "finalist_rejection_reason"],
        "type": "string",
    },
    # Воронка
    {
        "field": "resume_at_customer",
        "display": "Передано заказчику",
        "aliases": ["резюме у заказчика", "передано заказчику", "направлено резюме", "резюме направлено", "resumes_sent", "resume_at_customer"],
        "type": "funnel",
    },
    {
        "field": "resume_approved",
        "display": "Резюме одобрено",
        "aliases": ["резюме одобрено", "согласовано кандидатов", "одобрено резюме", "candidates_agreed", "resume_approved"],
        "type": "funnel",
    },
    {
        "field": "interviews_fact",
        "display": "Собеседования факт",
        "aliases": [
            "собеседования факт на эту неделю",
            "собеседования факт",
            "проведено интервью",
            "интервью факт",
            "interviews_conducted",
            "interviews_fact",
        ],
        "type": "funnel",
    },
    {
        "field": "interviews_plan",
        "display": "Собеседования план",
        "aliases": [
            "запланировано собеседований на след неделю",
            "собеседования план",
            "запланировано интервью",
            "интервью план",
            "interviews_planned",
            "interviews_plan",
        ],
        "type": "funnel",
    },
    {
        "field": "offer_made",
        "display": "Оффер сделан",
        "aliases": ["сделан оффер", "оффер сделан", "сделано офферов", "offer_made"],
        "type": "funnel",
    },
    {
        "field": "offer_accepted",
        "display": "Оффер принят",
        "aliases": ["оффер принят", "принято офферов", "принят оффер", "offer_accepted"],
        "type": "funnel",
    },
    # Даты
    {
        "field": "open_date",
        "display": "Дата открытия",
        "aliases": ["дата открытия вакансии", "дата открытия", "open_date"],
        "type": "date",
    },
    {
        "field": "close_date",
        "display": "Дата закрытия",
        "aliases": ["дата выхода", "дата выхода кандидата", "дата закрытия", "дата закрытия вакансии", "close_date"],
        "type": "date",
    },
    {
        "field": "status_changed_at",
        "display": "Дата изм. статуса",
        "aliases": ["дата изменения статуса", "дата изм. статуса", "дата изм статуса", "дата смены статуса", "status_changed_at"],
        "type": "date",
    },
    # Справочники
    {
        "field": "level_id",
        "display": "Уровень специалиста",
        "aliases": ["уровень специалиста", "уровень", "грейд", "specialist_level", "level_id"],
        "type": "dict",
        "dict_type": "specialist_level",
        "dict_title": "Уровень специалиста",
    },
    {
        "field": "status_id",
        "display": "Статус вакансии",
        "aliases": ["статус вакансии", "статус", "vacancy_status", "status_id"],
        "type": "dict",
        "dict_type": "vacancy_status",
        "dict_title": "Статус вакансии",
    },
    {
        "field": "it_role_id",
        "display": "ИТ роль",
        "aliases": ["стек", "стек технологий", "ит роль", "it роль", "ит-роль", "it-роль", "роль", "it_role", "it_role_id"],
        "type": "dict",
        "dict_type": "it_role",
        "dict_title": "ИТ роль",
    },
    {
        "field": "project_id",
        "display": "Проект",
        "aliases": ["проект направление", "проект", "project", "project_id"],
        "type": "dict",
        "dict_type": "project",
        "dict_title": "Проект",
    },
    {
        "field": "source_id",
        "display": "Источник найма",
        "aliases": ["источник найма", "источник", "source", "source_id"],
        "type": "dict",
        "dict_type": "source",
        "dict_title": "Источник найма",
    },
    {
        "field": "internal_transfer_id",
        "display": "Внутренний перевод",
        "aliases": ["боруп внутренний перевод", "боруп", "внутренний перевод", "перевод", "internal_transfer", "internal_transfer_id"],
        "type": "dict",
        "dict_type": "internal_transfer",
        "dict_title": "Внутренний перевод",
    },
    {
        "field": "recommender_name",
        "display": "ФИО рекомендателя",
        "aliases": ["фио рекомендателя", "рекомендатель", "рекомендация", "recommender", "recommender_name"],
        "type": "text",
    },
    {
        "field": "replacement_type_id",
        "display": "Новая / Замена",
        "aliases": ["новая замена", "новая / замена", "новая/замена", "новая или замена", "тип вакансии", "replacement_type", "replacement_type_id"],
        "type": "dict",
        "dict_type": "replacement_type",
        "dict_title": "Новая / Замена",
    },
    {
        "field": "employment_type_id",
        "display": "Вид занятости",
        "aliases": ["вид занятости", "тип занятости", "занятость", "employment_type", "employment_type_id"],
        "type": "dict",
        "dict_type": "employment_type",
        "dict_title": "Вид занятости",
    },
    {
        "field": "block_id",
        "display": "Блок",
        "aliases": ["блок", "подразделение", "block", "block_id"],
        "type": "dict",
        "dict_type": "block",
        "dict_title": "Блок",
    },
    {
        "field": "admin_manager_id",
        "display": "Адм. руководитель",
        "aliases": [
            "администратирвный руководитель",
            "административный руководитель",
            "адм. руководитель",
            "адм руководитель",
            "руководитель",
            "admin_manager",
            "admin_manager_id",
        ],
        "type": "dict",
        "dict_type": "admin_manager",
        "dict_title": "Адм. руководитель",
    },
    # Справочники с текстовым фоллбэком
    {
        "field": "city_id",
        "text_field": "city_text",
        "display": "Город",
        "aliases": ["город выхода кандидата", "город выхода", "город", "локация", "city", "city_id"],
        "type": "dict_with_text",
        "dict_type": "city",
        "dict_title": "Город",
    },
    {
        "field": "feasibility_id",
        "text_field": "feasibility_text",
        "display": "ТЭО проекта",
        "aliases": ["тэо проекта", "тэо", "feasibility", "feasibility_id"],
        "type": "dict_with_text",
        "dict_type": "feasibility",
        "dict_title": "ТЭО проекта",
    },
    {
        "field": "team_lead_id",
        "text_field": "team_lead_text",
        "display": "Тимлид",
        "aliases": ["тимлид (кто технически оценивает кандидата)", "тимлид", "тим-лид", "лид", "team_lead", "team_lead_id"],
        "type": "dict_with_text",
        "dict_type": "team_lead",
        "dict_title": "Тимлид",
    },
    # Пользователи
    {
        "field": "recruiter_id",
        "display": "Рекрутер",
        "aliases": ["рекрутер", "ответственный рекрутер", "основной рекрутер", "recruiter", "recruiter_id"],
        "type": "user",
    },
    {
        "field": "co_recruiter_id",
        "display": "Доп. рекрутер",
        "aliases": ["доп. рекрутер", "доп рекрутер", "дополнительный рекрутер", "второй рекрутер", "co_recruiter", "co_recruiter_id"],
        "type": "user",
    },
]

IGNORED_COLUMNS = {
    "срок работы (дней)", "срок работы", "дни в работе",
    "срок работы над вакансией, дни", "срок работы над вакансией дни",
    "месяц", "год", "№", "№ п/п",
}

FUNNEL_MAP_WR = {
    "resume_at_customer": "resumes_sent",
    "resume_approved":    "candidates_agreed",
    "interviews_fact":    "interviews_conducted",
    "interviews_plan":    "interviews_planned",
    "offer_made":         "offer_made",
    "offer_accepted":     "offer_accepted",
}

def _parse_cell_int(val, col_title: str, excel_row: int, min_val: Optional[int] = 0) -> Tuple[Optional[int], Optional[str]]:
    if pd.isna(val) or val is None or str(val).strip() == "":
        return None, None
    s = str(val).replace("\xa0", " ").replace(" ", "").replace(",", ".")
    try:
        num = float(s)
        if not num.is_integer():
            return None, f"Строка {excel_row}, колонка «{col_title}»: значение «{val}» должно быть целым числом"
        int_v = int(num)
        if min_val is not None and int_v < min_val:
            return None, f"Строка {excel_row}, колонка «{col_title}»: значение «{val}» не может быть меньше {min_val}"
        return int_v, None
    except (ValueError, TypeError):
        return None, f"Строка {excel_row}, колонка «{col_title}»: значение «{val}» не является числом"

def _parse_cell_date(val, col_title: str, excel_row: int) -> Tuple[Optional[date], Optional[str]]:
    if pd.isna(val) or val is None or str(val).strip() == "":
        return None, None
    if isinstance(val, (datetime, pd.Timestamp)):
        return val.date(), None
    if isinstance(val, date):
        return val, None
    if isinstance(val, (int, float)):
        try:
            return pd.to_datetime(val, unit="D", origin="1899-12-30").date(), None
        except Exception:
            pass
    s = str(val).strip()
    if s.lower() in EMPTY_DATE_STRINGS:
        return None, None
    try:
        if re.match(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}", s):
            parsed = pd.to_datetime(s, dayfirst=False)
            return parsed.date(), None
        elif re.match(r"^\d{1,2}[-./]\d{1,2}[-./]\d{4}", s):
            parsed = pd.to_datetime(s, dayfirst=True)
            return parsed.date(), None
        else:
            parsed = pd.to_datetime(s)
            return parsed.date(), None
    except Exception:
        return None, f"Строка {excel_row}, колонка «{col_title}»: неверный формат даты «{s}» (ожидается ДД.ММ.ГГГГ)"

def _match_columns(df) -> Tuple[Dict[str, Tuple[str, dict]], Optional[str]]:
    matched_columns = {}
    matched_fields = set()
    for col in df.columns:
        norm_c = _norm_str(col)
        if not norm_c or norm_c in IGNORED_COLUMNS:
            continue
        for defn in COLUMN_DEFINITIONS:
            if defn["field"] in matched_fields:
                continue
            if norm_c == defn["display"].lower() or norm_c in defn["aliases"]:
                matched_columns[defn["field"]] = (str(col), defn)
                matched_fields.add(defn["field"])
                break
    if "vacancy_id" not in matched_columns:
        found_headers = [str(c).strip() for c in df.columns if str(c).strip() and not str(c).startswith("Unnamed")]
        cols_preview = ", ".join(f"«{c}»" for c in found_headers[:10])
        if len(found_headers) > 10:
            cols_preview += f" (всего колонок: {len(found_headers)})"
        elif not found_headers:
            cols_preview = "заголовки колонок не распознаны"
        return {}, f"Не найден обязательный столбец «ID вакансии» (или «ID»). Обнаружены столбцы: {cols_preview}."
    return matched_columns, None

@router.post("/import/preview")
async def preview_vacancies_import(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != UserRole.SUPERADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Только для суперадмина")
    if not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Поддерживаются только .xlsx/.xls файлы")

    contents = await file.read()
    try:
        df = pd.read_excel(BytesIO(contents))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Ошибка чтения файла Excel: {str(e)}")

    if df.empty or len(df.columns) == 0:
        raise HTTPException(
            status_code=400,
            detail={"message": "Файл пуст", "errors": ["В файле нет колонок или данных."]},
        )

    matched_columns, err_msg = _match_columns(df)
    if err_msg:
        raise HTTPException(status_code=400, detail={"message": err_msg, "errors": [err_msg]})

    dict_result = await db.execute(select(Dictionary))
    dict_lookup = {}
    for d in dict_result.scalars().all():
        if d.value:
            key = (d.type.value if hasattr(d.type, 'value') else str(d.type), _clean_dict_val(d.value))
            dict_lookup[key] = d.id

    from models import User as UserModel
    user_result = await db.execute(select(UserModel))
    users = user_result.scalars().all()
    user_lookup_by_name = {}
    user_lookup_by_email = {}
    for u in users:
        if u.full_name:
            user_lookup_by_name[_norm_str(u.full_name)] = u.id
        if u.email:
            user_lookup_by_email[_norm_str(u.email)] = u.id

    existing_rows = (await db.execute(select(Vacancy.vacancy_id, Vacancy.status_changed_at, Vacancy.close_date))).all()
    existing_vids = {r.vacancy_id for r in existing_rows}
    existing_dates_map = {r.vacancy_id: (r.status_changed_at, r.close_date) for r in existing_rows}

    vid_col_name = matched_columns["vacancy_id"][0]
    pos_col_name = matched_columns.get("position_name", (None, None))[0]
    status_col_name = matched_columns.get("status_id", (None, None))[0]
    st_changed_col_name = matched_columns.get("status_changed_at", (None, None))[0]
    close_col_name = matched_columns.get("close_date", (None, None))[0]
    _STATUSES_REQUIRING_DATE = {"отмена", "закрыта", "hold"}

    missing_dict_map = {}
    missing_recruiter_map = {}
    missing_positions = []
    missing_status_dates = []
    dash_dates_count = 0
    other_errors = []
    existing_count = 0
    new_count = 0

    for idx, row in df.iterrows():
        excel_row = idx + 2
        raw_vid = row.get(vid_col_name)
        if pd.isna(raw_vid) or str(raw_vid).strip() == "":
            other_errors.append(f"Строка {excel_row}: не указан ID вакансии")
            continue

        vid_str = str(raw_vid).strip()[:50]
        if vid_str in existing_vids:
            existing_count += 1
        else:
            new_count += 1
            raw_pos = row.get(pos_col_name) if pos_col_name else None
            if pd.isna(raw_pos) or not str(raw_pos).strip():
                missing_positions.append({
                    "row": excel_row,
                    "vacancy_id": vid_str,
                    "suggested_name": f"Вакансия {vid_str}",
                })

        raw_st = row.get(status_col_name) if status_col_name else None
        if raw_st is not None and not pd.isna(raw_st):
            st_norm = _clean_dict_val(raw_st)
            if st_norm in _STATUSES_REQUIRING_DATE:
                raw_st_chg = row.get(st_changed_col_name) if st_changed_col_name else None
                raw_close = row.get(close_col_name) if close_col_name else None
                st_chg_empty = (
                    raw_st_chg is None or pd.isna(raw_st_chg)
                    or str(raw_st_chg).strip() == ""
                    or str(raw_st_chg).strip().lower() in EMPTY_DATE_STRINGS
                )
                close_empty = (
                    raw_close is None or pd.isna(raw_close)
                    or str(raw_close).strip() == ""
                    or str(raw_close).strip().lower() in EMPTY_DATE_STRINGS
                )
                db_st_chg, db_close = existing_dates_map.get(vid_str, (None, None))
                if st_chg_empty and db_st_chg is None:
                    missing_status_dates.append({
                        "row": excel_row,
                        "vacancy_id": vid_str,
                        "status": str(raw_st).strip(),
                        "has_close_date": (not close_empty) or (db_close is not None),
                    })

        for field, (col_name, defn) in matched_columns.items():
            if field == "vacancy_id":
                continue
            raw_val = row.get(col_name)
            if pd.isna(raw_val) or str(raw_val).strip() == "":
                continue

            col_type = defn["type"]
            raw_str = str(raw_val).strip()

            if col_type == "int":
                _, err = _parse_cell_int(raw_val, col_name, excel_row, min_val=defn.get("min", 0))
                if err:
                    other_errors.append(err)
            elif col_type == "funnel":
                _, err = _parse_cell_int(raw_val, col_name, excel_row, min_val=0)
                if err:
                    other_errors.append(err)
            elif col_type == "date":
                if raw_str.lower() in EMPTY_DATE_STRINGS:
                    dash_dates_count += 1
                else:
                    _, err = _parse_cell_date(raw_val, col_name, excel_row)
                    if err:
                        other_errors.append(err)
            elif col_type == "dict":
                norm_v = _clean_dict_val(raw_val)
                dtype = defn["dict_type"]
                dtitle = defn.get("dict_title", col_name)
                if (dtype, norm_v) not in dict_lookup:
                    k = (dtype, dtitle, raw_str)
                    if k not in missing_dict_map:
                        missing_dict_map[k] = {"count": 0, "sample_rows": []}
                    missing_dict_map[k]["count"] += 1
                    if len(missing_dict_map[k]["sample_rows"]) < 5:
                        missing_dict_map[k]["sample_rows"].append(excel_row)
            elif col_type == "user":
                norm_v = _norm_str(raw_val)
                uid = user_lookup_by_name.get(norm_v) or user_lookup_by_email.get(norm_v)
                if not uid:
                    if raw_str not in missing_recruiter_map:
                        missing_recruiter_map[raw_str] = {"count": 0, "roles": set(), "sample_rows": []}
                    missing_recruiter_map[raw_str]["count"] += 1
                    missing_recruiter_map[raw_str]["roles"].add(defn.get("display", "Рекрутер"))
                    if len(missing_recruiter_map[raw_str]["sample_rows"]) < 5:
                        missing_recruiter_map[raw_str]["sample_rows"].append(excel_row)

    missing_dictionaries = [
        {
            "dict_type": dtype,
            "dict_title": dtitle,
            "value": val,
            "count": info["count"],
            "sample_rows": info["sample_rows"],
        }
        for (dtype, dtitle, val), info in sorted(missing_dict_map.items(), key=lambda x: (x[0][1], x[0][2]))
    ]

    missing_recruiters = [
        {
            "name": val,
            "count": info["count"],
            "roles": sorted(list(info["roles"])),
            "sample_rows": info["sample_rows"],
        }
        for val, info in sorted(missing_recruiter_map.items(), key=lambda x: x[0])
    ]

    has_conflicts = bool(missing_dictionaries or missing_recruiters or missing_positions or other_errors)

    return {
        "total_rows": len(df),
        "existing_count": existing_count,
        "new_count": new_count,
        "has_conflicts": has_conflicts,
        "missing_dictionaries": missing_dictionaries,
        "missing_recruiters": missing_recruiters,
        "missing_positions": missing_positions,
        "missing_status_dates": missing_status_dates,
        "dash_dates_count": dash_dates_count,
        "other_errors": other_errors[:50],
    }

@router.post("/import")
async def import_vacancies(
    file: UploadFile = File(...),
    add_dictionaries_json: Optional[str] = Form(None),
    recruiters_action: Optional[str] = Form("leave_empty"),
    create_recruiters_json: Optional[str] = Form(None),
    auto_fill_missing_positions: Optional[bool] = Form(True),
    treat_dash_as_empty_date: Optional[bool] = Form(True),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != UserRole.SUPERADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Только для суперадмина")
    if not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Поддерживаются только .xlsx/.xls файлы")

    contents = await file.read()
    try:
        df = pd.read_excel(BytesIO(contents))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Ошибка чтения файла Excel: {str(e)}")

    if df.empty or len(df.columns) == 0:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Файл пуст",
                "errors": ["В загруженном файле нет колонок или данных для импорта."],
            },
        )

    matched_columns, err_msg = _match_columns(df)
    if err_msg:
        raise HTTPException(status_code=400, detail={"message": err_msg, "errors": [err_msg]})

    dict_result = await db.execute(select(Dictionary))
    dict_lookup = {}
    for d in dict_result.scalars().all():
        if d.value:
            key = (d.type.value if hasattr(d.type, 'value') else str(d.type), _clean_dict_val(d.value))
            dict_lookup[key] = d.id

    # 1. Если переданы новые справочники для добавления
    if add_dictionaries_json:
        try:
            to_add = json.loads(add_dictionaries_json)
            added_any = False
            for item in to_add:
                dtype_str = item.get("type") or item.get("dict_type")
                dval = (item.get("value") or "").strip()
                if not dtype_str or not dval:
                    continue
                clean_val = _clean_dict_val(dval)
                if (dtype_str, clean_val) not in dict_lookup:
                    try:
                        dtype_enum = DictionaryType(dtype_str)
                    except ValueError:
                        continue
                    new_dict = Dictionary(
                        type=dtype_enum,
                        value=dval,
                        sort_order=0,
                        is_active=True,
                    )
                    db.add(new_dict)
                    await db.flush()
                    dict_lookup[(dtype_str, clean_val)] = new_dict.id
                    added_any = True
            if added_any:
                logger.info(f"Auto-created {len(to_add)} dictionaries for import")
        except Exception as e:
            logger.error(f"Error auto-creating dictionaries: {e}")

    # 2. Пользователи
    from models import User as UserModel
    user_result = await db.execute(select(UserModel))
    users = user_result.scalars().all()
    user_lookup_by_name = {}
    user_lookup_by_email = {}
    for u in users:
        if u.full_name:
            user_lookup_by_name[_norm_str(u.full_name)] = u.id
        if u.email:
            user_lookup_by_email[_norm_str(u.email)] = u.id

    # 2.1 Создание рекрутеров с указанными пользователем email
    if create_recruiters_json and recruiters_action == "create_users":
        try:
            r_list = json.loads(create_recruiters_json)
            for item in r_list:
                r_name = (item.get("name") or "").strip()
                r_email = (item.get("email") or "").strip().lower()
                if not r_name:
                    continue
                norm_r_name = _norm_str(r_name)
                if norm_r_name in user_lookup_by_name:
                    continue
                if not r_email:
                    r_email = f"recruiter_{uuid4().hex[:6]}@rms.local"
                existing_u = (await db.execute(select(UserModel).where(UserModel.email == r_email))).scalar_one_or_none()
                if existing_u:
                    user_lookup_by_name[norm_r_name] = existing_u.id
                    user_lookup_by_email[_norm_str(r_email)] = existing_u.id
                else:
                    new_u = UserModel(
                        email=r_email,
                        full_name=r_name,
                        hashed_password=get_password_hash("RMS_recruiter_2026!"),
                        role=UserRole.RECRUITER,
                        is_active=True,
                        is_temporary_password=True,
                    )
                    db.add(new_u)
                    await db.flush()
                    user_lookup_by_name[norm_r_name] = new_u.id
                    user_lookup_by_email[_norm_str(r_email)] = new_u.id
                    logger.info(f"Created new recruiter user: {r_name} <{r_email}>")
        except Exception as e:
            logger.error(f"Error creating recruiters from JSON: {e}")

    created = updated = 0
    errors = []
    week_num, yr = get_current_week_info()
    week_start = get_current_week_monday()

    vid_col_name = matched_columns["vacancy_id"][0]

    for idx, row in df.iterrows():
        excel_row = idx + 2
        row_errors = []
        data, funnel = {}, {}

        # 1. Проверяем vacancy_id
        raw_vid = row.get(vid_col_name)
        if pd.isna(raw_vid) or str(raw_vid).strip() == "":
            row_errors.append(f"Строка {excel_row}, колонка «{vid_col_name}»: не указан идентификатор вакансии (обязательное поле)")
        else:
            data["vacancy_id"] = str(raw_vid).strip()[:50]

        # 2. Проверяем все остальные поля
        for field, (col_name, defn) in matched_columns.items():
            if field == "vacancy_id":
                continue
            raw_val = row.get(col_name)
            if pd.isna(raw_val) or str(raw_val).strip() == "":
                continue

            col_type = defn["type"]
            if col_type == "int":
                iv, err = _parse_cell_int(raw_val, col_name, excel_row, min_val=defn.get("min", 0))
                if err:
                    row_errors.append(err)
                elif iv is not None:
                    data[field] = iv

            elif col_type == "funnel":
                iv, err = _parse_cell_int(raw_val, col_name, excel_row, min_val=0)
                if err:
                    row_errors.append(err)
                elif iv is not None:
                    funnel[field] = iv
                    if field == "resume_at_customer":
                        data["resume_at_customer"] = iv
                    elif field == "resume_approved":
                        data["resume_approved"] = iv
                    elif field == "interviews_fact":
                        data["interviews_fact"] = iv
                    elif field == "interviews_plan":
                        data["interviews_plan"] = iv
                    elif field == "offer_made":
                        data["offer_made"] = iv
                    elif field == "offer_accepted":
                        data["offer_accepted_cnt"] = iv

            elif col_type == "date":
                dv, err = _parse_cell_date(raw_val, col_name, excel_row)
                if err:
                    row_errors.append(err)
                elif dv is not None:
                    data[field] = dv

            elif col_type == "dict":
                norm_v = _clean_dict_val(raw_val)
                raw_str = str(raw_val).strip()
                did = dict_lookup.get((defn["dict_type"], norm_v))
                if not did:
                    row_errors.append(
                        f"Строка {excel_row}, колонка «{col_name}»: значение «{raw_str}» не найдено в справочнике «{defn.get('dict_title', col_name)}»"
                    )
                else:
                    data[field] = did

            elif col_type == "dict_with_text":
                norm_v = _clean_dict_val(raw_val)
                raw_str = str(raw_val).strip()
                did = dict_lookup.get((defn["dict_type"], norm_v))
                data[defn["text_field"]] = raw_str[:255]
                if did:
                    data[field] = did

            elif col_type == "user":
                norm_v = _norm_str(raw_val)
                raw_str = str(raw_val).strip()
                uid = user_lookup_by_name.get(norm_v) or user_lookup_by_email.get(norm_v)
                if not uid:
                    if recruiters_action == "create_users":
                        try:
                            clean_uname = raw_str[:255]
                            email_slug = f"recruiter_{uuid4().hex[:6]}@rms.local"
                            new_u = User(
                                email=email_slug,
                                full_name=clean_uname,
                                hashed_password=get_password_hash("RMS_recruiter_2026!"),
                                role=UserRole.RECRUITER,
                                is_active=True,
                                is_temporary_password=True,
                            )
                            db.add(new_u)
                            await db.flush()
                            uid = new_u.id
                            user_lookup_by_name[norm_v] = uid
                            data[field] = uid
                        except Exception as e:
                            logger.error(f"Failed to auto-create user: {e}")
                            data[field] = None
                    elif recruiters_action == "leave_empty":
                        data[field] = None
                    else:
                        row_errors.append(
                            f"Строка {excel_row}, колонка «{col_name}»: пользователь «{raw_str}» не найден в системе"
                        )
                else:
                    data[field] = uid

            elif col_type == "string":
                raw_str = str(raw_val).strip()
                if field in ("candidate_name", "candidate_company", "ex_employee_name", "comment"):
                    data[field] = raw_str
                elif field in ("position_name", "offer_rejection_reason", "finalist_rejection_reason"):
                    data[field] = raw_str[:255]
                elif field == "unit_id":
                    data[field] = raw_str[:50]
                elif field == "iqhr_link":
                    data[field] = raw_str[:500]
                else:
                    data[field] = raw_str

        if row_errors:
            errors.extend(row_errors)
            continue

        try:
            async with db.begin_nested():
                existing = (await db.execute(select(Vacancy).where(Vacancy.vacancy_id == data["vacancy_id"]))).scalar_one_or_none()
                if existing:
                    for k, v in data.items():
                        if k != "vacancy_id":
                            setattr(existing, k, v)
                    vacancy_obj = existing
                    await db.flush()
                    updated += 1
                else:
                    if not data.get("position_name"):
                        if auto_fill_missing_positions:
                            data["position_name"] = f"Вакансия {data.get('vacancy_id', excel_row)}"
                        else:
                            pos_col = matched_columns.get("position_name", (None, None))[0] or "Вакансия"
                            errors.append(f"Строка {excel_row}, колонка «{pos_col}»: наименование вакансии обязательно для создания новой вакансии")
                            continue
                    vacancy_obj = Vacancy(**data)
                    db.add(vacancy_obj)
                    await db.flush()
                    created += 1

                if vacancy_obj.id:
                    wr_data = {FUNNEL_MAP_WR[k]: v for k, v in (funnel or {}).items() if k in FUNNEL_MAP_WR}
                    if "comment" in data:
                        wr_data["comment"] = data["comment"]
                    if "offer_rejection_reason" in data:
                        wr_data["offer_rejection_reason"] = data["offer_rejection_reason"]
                    if "finalist_rejection_reason" in data:
                        wr_data["finalist_rejection_reason"] = data["finalist_rejection_reason"]

                    wr = (await db.execute(select(WeeklyReport).where(
                        WeeklyReport.vacancy_id == vacancy_obj.id,
                        WeeklyReport.week_number == week_num,
                        WeeklyReport.year == yr,
                    ))).scalar_one_or_none()
                    if wr:
                        for k, v in wr_data.items():
                            setattr(wr, k, v)
                    else:
                        db.add(WeeklyReport(
                            vacancy_id=vacancy_obj.id,
                            week_number=week_num,
                            year=yr,
                            week_start=week_start,
                            report_date=datetime.now(timezone.utc),
                            **wr_data,
                        ))
                    await db.flush()
        except Exception as e:
            errors.append(f"Строка {excel_row}: ошибка сохранения записи — {str(e)}")

    if created == 0 and updated == 0 and errors:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Ошибки в строках файла импорта",
                "errors": errors[:50],
            },
        )

    await db.commit()
    try:
        await FastAPICache.clear(namespace="dashboards")
    except Exception:
        pass
    return {"created": created, "updated": updated, "errors": errors[:50], "total_rows": len(df)}

@router.get("/{vacancy_id}/history", summary="История изменений вакансии")
async def get_vacancy_history(
    vacancy_id: int,
    start_date: Optional[str] = Query(None),
    end_date:   Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from datetime import date as _date
    from services.vacancy_history_service import VacancyHistoryService, ROLE_LABELS
    from services.candidate_event_service import parse_context_snapshot
    import json as _json

    vac_res = await db.execute(select(Vacancy).where(Vacancy.id == vacancy_id))
    vacancy_obj = vac_res.scalar_one_or_none()
    if vacancy_obj is not None:
        await VacancyService(db).check_recruiter_access(vacancy_obj, current_user)
    elif current_user.role == UserRole.RECRUITER:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вакансия не найдена")

    sd = _date.fromisoformat(start_date) if start_date else None
    ed = _date.fromisoformat(end_date)   if end_date   else None

    svc = VacancyHistoryService(db)
    records = await svc.get_history(vacancy_id, sd, ed)

    def _user_info(u):
        if not u:
            return {"id": None, "full_name": "Система", "email": None, "role_label": ""}
        role_val = u.role.value if hasattr(u.role, "value") else str(u.role)
        role_label = ROLE_LABELS.get(role_val, role_val)
        return {
            "id":         u.id,
            "full_name":  u.full_name or u.email or f"ID {u.id}",
            "email":      u.email,
            "role_label": role_label,
        }

    return [
        {
            "id":                      r.id,
            "action_type":             r.action_type,
            "changes":                 _json.loads(r.changes) if r.changes else {},
            "vacancy_snapshot":        r.vacancy_snapshot,
            "context_snapshot":        parse_context_snapshot(r.context_snapshot),
            "candidate_name_snapshot": r.candidate_name_snapshot,
            "recruiter_id_snapshot":   r.recruiter_id_snapshot,
            "status_name_snapshot":    r.status_name_snapshot,
            "project_id_snapshot":     r.project_id_snapshot,
            "created_at":              r.created_at.isoformat() if r.created_at else None,
            "user":                    _user_info(r.user),
        }
        for r in records
    ]