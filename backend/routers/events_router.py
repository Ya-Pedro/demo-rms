from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from typing import Any, List, Optional
from urllib.parse import quote

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from fastapi_cache import FastAPICache
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from auth import get_current_user
from database import get_db
from models import Dictionary, DictionaryType, User, UserRole, Vacancy, VacancyCandidateEvent, VacancyHistory
from schemas import (
    CANDIDATE_FINAL_STAGES,
    CandidateEventCreate,
    CandidateEventResponse,
    CandidateEventUpdate,
    EventsViewPreferencesRequest,
)
from services.candidate_event_service import (
    CandidateEventService,
    HistoryBackfillService,
)
from services.vacancy_snapshot_service import (
    DEFAULT_FINALIST_REJECTION_REASONS,
    DEFAULT_OFFER_REJECTION_REASONS,
    to_local_datetime,
)

router = APIRouter(prefix="/events", tags=["События и история"])

ACTION_LABELS_RU = {
    "CREATE": "Создание",
    "UPDATE": "Изменение",
    "DELETE": "Удаление",
    "DELEGATE": "Делегирование",
    "UNDELEGATE": "Отзыв делегирования",
    "REPORT": "Еженедельный отчёт",
    "OFFER_REJECTION": "Отказ от оффера",
    "CANDIDATE_EVENT": "Кандидат / оффер",
}


async def _clear_dashboards_cache() -> None:
    try:
        await FastAPICache.clear(namespace="dashboards")
    except Exception:
        pass


def _parse_optional_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Неверный формат даты: {s} (ожидается YYYY-MM-DD)",
        )


def _excel_streaming_response(buf: BytesIO, filename: str) -> StreamingResponse:
    buf.seek(0)
    encoded = quote(filename)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
            "Cache-Control": "no-cache",
        },
    )


def _build_excel_workbook(
    sheet_name: str,
    columns: list[tuple[str, int]],
    rows: list[list[Any]],
) -> BytesIO:
    col_names = [title for title, _ in columns]
    df = pd.DataFrame(rows, columns=col_names)
    buf = BytesIO()
    tab_name = sheet_name[:31]
    with pd.ExcelWriter(buf, engine="xlsxwriter") as writer:
        df.to_excel(writer, sheet_name=tab_name, index=False)
        wb = writer.book
        ws = writer.sheets[tab_name]
        hdr_fmt = wb.add_format({
            "bold": True,
            "bg_color": "#F5F5F5",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
            "text_wrap": True,
        })
        for idx, col in enumerate(df.columns):
            max_cell_len = (
                df[col]
                .astype(str)
                .map(lambda s: max((len(line) for line in s.splitlines()), default=0))
                .max()
                if len(df) > 0
                else 0
            )
            max_len = max(int(max_cell_len), len(col)) + 2
            ws.set_column(idx, idx, min(max_len, 40))
            ws.write(0, idx, col, hdr_fmt)
        if len(rows) > 0:
            ws.autofilter(0, 0, len(rows), len(df.columns) - 1)
        ws.freeze_panes(1, 0)
    return buf


@router.get("/options")
async def get_event_options(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    accessible_ids = await svc.get_accessible_vacancy_ids(current_user)

    vac_q = (
        select(Vacancy)
        .options(
            selectinload(Vacancy.project),
            selectinload(Vacancy.it_role),
            selectinload(Vacancy.status),
            selectinload(Vacancy.recruiter),
            selectinload(Vacancy.co_recruiter),
            selectinload(Vacancy.source),
            selectinload(Vacancy.admin_manager),
        )
        .order_by(Vacancy.id.desc())
    )
    if accessible_ids is not None:
        if accessible_ids:
            vac_q = vac_q.where(Vacancy.id.in_(list(accessible_ids)))
        else:
            vac_q = vac_q.where(Vacancy.id == -1)

    vac_rows = list((await db.execute(vac_q)).scalars().all())
    vacancies_out = [
        {
            "id": v.id,
            "vacancy_id": v.vacancy_id,
            "position_name": v.position_name,
            "it_role_id": v.it_role_id,
            "it_role_name": v.it_role.value if v.it_role else None,
            "project_id": v.project_id,
            "project_name": v.project.value if v.project else None,
            "admin_manager_name": v.admin_manager.value if v.admin_manager else None,
            "status_name": v.status.value if v.status else None,
            "recruiter_id": v.recruiter_id,
            "recruiter_name": v.recruiter.full_name if v.recruiter else None,
            "co_recruiter_id": v.co_recruiter_id,
            "co_recruiter_name": v.co_recruiter.full_name if v.co_recruiter else None,
            "candidate_name": v.candidate_name,
            "candidate_company": v.candidate_company,
            "recommender_name": v.recommender_name,
            "city_text": v.city_text,
            "source_id": v.source_id,
            "internal_transfer_id": v.internal_transfer_id,
            "salary_gross": v.salary_gross,
            "writable": True,
        }
        for v in vac_rows
    ]

    dict_rows = (
        await db.execute(
            select(Dictionary).order_by(Dictionary.sort_order.asc(), Dictionary.value.asc())
        )
    ).scalars().all()

    all_projects = [{"id": d.id, "value": d.value} for d in dict_rows if d.type == DictionaryType.PROJECT]
    all_it_roles = [{"id": d.id, "value": d.value} for d in dict_rows if d.type == DictionaryType.IT_ROLE]
    sources = [{"id": d.id, "value": d.value} for d in dict_rows if d.type == DictionaryType.SOURCE]
    internal_transfers = [
        {"id": d.id, "value": d.value}
        for d in dict_rows
        if d.type == DictionaryType.INTERNAL_TRANSFER and d.is_active
    ]
    statuses = list(
        dict.fromkeys([
            *(d.value for d in dict_rows if d.type == DictionaryType.VACANCY_STATUS),
            *CANDIDATE_FINAL_STAGES,
        ])
    )
    dict_reasons = [d.value for d in dict_rows if d.type == DictionaryType.OFFER_REJECTION_REASON]
    reasons_merged = list(dict.fromkeys([*dict_reasons, *DEFAULT_OFFER_REJECTION_REASONS]))
    dict_finalist_reasons = [
        d.value for d in dict_rows if d.type == DictionaryType.FINALIST_REJECTION_REASON
    ]
    finalist_reasons_merged = list(
        dict.fromkeys([*dict_finalist_reasons, *DEFAULT_FINALIST_REJECTION_REASONS])
    )
    dict_admin_managers = [
        d.value for d in dict_rows if d.type == DictionaryType.ADMIN_MANAGER and d.value
    ]

    if svc.is_admin(current_user):
        projects = all_projects
        it_roles = all_it_roles
        user_rows = (
            await db.execute(select(User).order_by(User.full_name.asc()))
        ).scalars().all()
        recruiters = [
            {
                "id": u.id,
                "full_name": u.full_name,
                "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            }
            for u in user_rows
        ]
        ev_am_rows = (
            await db.execute(
                select(VacancyCandidateEvent.admin_manager_name)
                .where(VacancyCandidateEvent.admin_manager_name.isnot(None))
                .distinct()
            )
        ).scalars().all()
        admin_managers = list(
            dict.fromkeys([
                *dict_admin_managers,
                *[am.strip() for am in ev_am_rows if am and am.strip()],
            ])
        )
    else:
        ev_conds = [
            VacancyCandidateEvent.owner_recruiter_id == current_user.id,
            VacancyCandidateEvent.co_recruiter_id == current_user.id,
            VacancyCandidateEvent.created_by_id == current_user.id,
        ]
        if accessible_ids:
            ev_conds.append(VacancyCandidateEvent.vacancy_id.in_(list(accessible_ids)))
        ev_scope_rows = (
            await db.execute(
                select(
                    VacancyCandidateEvent.vacancy_id,
                    VacancyCandidateEvent.project_id,
                    VacancyCandidateEvent.owner_recruiter_id,
                    VacancyCandidateEvent.co_recruiter_id,
                    VacancyCandidateEvent.created_by_id,
                    VacancyCandidateEvent.admin_manager_name,
                ).where(or_(*ev_conds))
            )
        ).all()

        hist_conds = [
            VacancyHistory.user_id == current_user.id,
            VacancyHistory.recruiter_id_snapshot == current_user.id,
        ]
        if accessible_ids:
            hist_conds.append(VacancyHistory.vacancy_id.in_(list(accessible_ids)))
        hist_scope_rows = (
            await db.execute(
                select(
                    VacancyHistory.vacancy_id,
                    VacancyHistory.project_id_snapshot,
                    VacancyHistory.recruiter_id_snapshot,
                    VacancyHistory.user_id,
                ).where(or_(*hist_conds))
            )
        ).all()

        known_vac_ids = {v["id"] for v in vacancies_out}
        extra_vac_ids = (
            {r[0] for r in ev_scope_rows if r[0] is not None}
            | {r[0] for r in hist_scope_rows if r[0] is not None}
        ) - known_vac_ids
        if extra_vac_ids:
            extra_vacs = (
                await db.execute(
                    select(Vacancy)
                    .options(
                        selectinload(Vacancy.project),
                        selectinload(Vacancy.it_role),
                        selectinload(Vacancy.status),
                        selectinload(Vacancy.recruiter),
                        selectinload(Vacancy.co_recruiter),
                        selectinload(Vacancy.admin_manager),
                    )
                    .where(Vacancy.id.in_(list(extra_vac_ids)))
                    .order_by(Vacancy.id.desc())
                )
            ).scalars().all()
            for v in extra_vacs:
                vacancies_out.append({
                    "id": v.id,
                    "vacancy_id": v.vacancy_id,
                    "position_name": v.position_name,
                    "it_role_id": v.it_role_id,
                    "it_role_name": v.it_role.value if v.it_role else None,
                    "project_id": v.project_id,
                    "project_name": v.project.value if v.project else None,
                    "admin_manager_name": v.admin_manager.value if v.admin_manager else None,
                    "status_name": v.status.value if v.status else None,
                    "recruiter_id": v.recruiter_id,
                    "recruiter_name": v.recruiter.full_name if v.recruiter else None,
                    "co_recruiter_id": v.co_recruiter_id,
                    "co_recruiter_name": v.co_recruiter.full_name if v.co_recruiter else None,
                    "candidate_name": v.candidate_name,
                    "candidate_company": v.candidate_company,
                    "recommender_name": v.recommender_name,
                    "city_text": v.city_text,
                    "source_id": v.source_id,
                    "internal_transfer_id": v.internal_transfer_id,
                    "salary_gross": v.salary_gross,
                    "writable": False,
                })

        acc_proj_ids = {v["project_id"] for v in vacancies_out if v["project_id"] is not None}
        ev_proj_ids = {r[1] for r in ev_scope_rows if r[1] is not None} | {
            r[1] for r in hist_scope_rows if r[1] is not None
        }
        allowed_proj = acc_proj_ids | ev_proj_ids
        projects = [p for p in all_projects if p["id"] in allowed_proj]
        allowed_it_roles = {v["it_role_id"] for v in vacancies_out if v.get("it_role_id") is not None}
        it_roles = [r for r in all_it_roles if r["id"] in allowed_it_roles]
        allowed_am = {
            *(v["admin_manager_name"] for v in vacancies_out if v.get("admin_manager_name")),
            *(r[5] for r in ev_scope_rows if r[5]),
        }
        admin_managers = sorted(allowed_am, key=lambda s: s.casefold())

        rec_ids = {current_user.id}
        for v in vacancies_out:
            if v["recruiter_id"]:
                rec_ids.add(v["recruiter_id"])
            if v["co_recruiter_id"]:
                rec_ids.add(v["co_recruiter_id"])
        for row in ev_scope_rows:
            for uid in row[2:5]:
                if uid is not None:
                    rec_ids.add(uid)
        for row in hist_scope_rows:
            for uid in row[2:]:
                if uid is not None:
                    rec_ids.add(uid)
        rec_rows = (
            await db.execute(
                select(User).where(User.id.in_(list(rec_ids))).order_by(User.full_name.asc())
            )
        ).scalars().all()
        recruiters = [
            {
                "id": u.id,
                "full_name": u.full_name,
                "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            }
            for u in rec_rows
        ]

    return {
        "stages": CANDIDATE_FINAL_STAGES,
        "action_types": [{"value": k, "label": v} for k, v in ACTION_LABELS_RU.items()],
        "vacancies": vacancies_out,
        "recruiters": recruiters,
        "it_roles": it_roles,
        "projects": projects,
        "admin_managers": admin_managers,
        "sources": sources,
        "internal_transfers": internal_transfers,
        "statuses": statuses,
        "rejection_reasons": reasons_merged,
        "finalist_rejection_reasons": finalist_reasons_merged,
    }


@router.get("/candidates")
async def list_candidate_events(
    search: Optional[str] = Query(None),
    stage: Optional[List[str]] = Query(None),
    is_offer: Optional[bool] = Query(None),
    it_role_id: Optional[int] = Query(None),
    project_id: Optional[int] = Query(None),
    vacancy_id: Optional[int] = Query(None),
    vacancy_code: Optional[str] = Query(None),
    admin_manager: Optional[str] = Query(None),
    owner_recruiter_id: Optional[int] = Query(None),
    rejection_reason: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    week_number: Optional[int] = Query(None, ge=1, le=53),
    year: Optional[int] = Query(None, ge=2020, le=2100),
    only_with_rejection: bool = Query(False),
    sort_by: Optional[str] = Query(None),
    sort_order: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    result = await svc.list_events(
        current_user,
        search=search,
        stages=stage,
        is_offer=is_offer,
        it_role_id=it_role_id,
        project_id=project_id,
        vacancy_id=vacancy_id,
        vacancy_code=vacancy_code,
        admin_manager=admin_manager,
        owner_recruiter_id=owner_recruiter_id,
        rejection_reason=rejection_reason,
        date_from=_parse_optional_date(date_from),
        date_to=_parse_optional_date(date_to),
        week_number=week_number,
        year=year,
        only_with_rejection=only_with_rejection,
        sort_by=sort_by,
        sort_order=sort_order,
        skip=skip,
        limit=limit,
    )
    return {
        "items": [CandidateEventResponse.model_validate(item).model_dump(mode="json") for item in result["items"]],
        "total": result["total"],
        "summary": result["summary"],
    }


@router.get("/vacancies/{vacancy_id}/latest-candidate")
async def get_latest_vacancy_candidate(
    vacancy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    res = await svc.get_latest_candidate_for_vacancy(vacancy_id, current_user)
    ev = res["event"]
    return {
        "event": CandidateEventResponse.model_validate(ev).model_dump(mode="json") if ev is not None else None,
        "is_active": res["is_active"],
    }


@router.get("/vacancies/{vacancy_id}/report-candidates")
async def get_report_vacancy_candidates(
    vacancy_id: int,
    week_number: Optional[int] = Query(None, ge=1, le=53),
    year: Optional[int] = Query(None, ge=2020, le=2100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    res = await svc.get_report_candidates_for_vacancy(
        vacancy_id,
        current_user,
        week_number=week_number,
        year=year,
    )
    return {
        "items": [CandidateEventResponse.model_validate(ev).model_dump(mode="json") for ev in res["items"]],
        "active_count": res["active_count"],
        "leading_event_id": res["leading_event_id"],
    }


@router.get("/vacancies/{vacancy_id}/close-check")
async def get_vacancy_close_check(
    vacancy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    return await svc.get_close_check_for_vacancy(vacancy_id, current_user)


@router.post("/candidates", response_model=CandidateEventResponse, status_code=status.HTTP_201_CREATED)
async def create_candidate_event(
    payload: CandidateEventCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    ev = await svc.create_event(payload, current_user)
    await _clear_dashboards_cache()
    return ev


@router.patch("/candidates/{event_id}", response_model=CandidateEventResponse)
async def update_candidate_event(
    event_id: int,
    payload: CandidateEventUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    ev = await svc.update_event(event_id, payload, current_user)
    await _clear_dashboards_cache()
    return ev


@router.get("/candidates/export")
async def export_candidate_events(
    search: Optional[str] = Query(None),
    stage: Optional[List[str]] = Query(None),
    is_offer: Optional[bool] = Query(None),
    it_role_id: Optional[int] = Query(None),
    project_id: Optional[int] = Query(None),
    vacancy_id: Optional[int] = Query(None),
    vacancy_code: Optional[str] = Query(None),
    admin_manager: Optional[str] = Query(None),
    owner_recruiter_id: Optional[int] = Query(None),
    rejection_reason: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    week_number: Optional[int] = Query(None, ge=1, le=53),
    year: Optional[int] = Query(None, ge=2020, le=2100),
    only_with_rejection: bool = Query(False),
    sort_by: Optional[str] = Query(None),
    sort_order: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    result = await svc.list_events(
        current_user,
        search=search,
        stages=stage,
        is_offer=is_offer,
        it_role_id=it_role_id,
        project_id=project_id,
        vacancy_id=vacancy_id,
        vacancy_code=vacancy_code,
        admin_manager=admin_manager,
        owner_recruiter_id=owner_recruiter_id,
        rejection_reason=rejection_reason,
        date_from=_parse_optional_date(date_from),
        date_to=_parse_optional_date(date_to),
        week_number=week_number,
        year=year,
        only_with_rejection=only_with_rejection,
        sort_by=sort_by,
        sort_order=sort_order,
        skip=0,
        limit=0,
    )

    columns = [
        ("Дата", 13),
        ("Дата выхода", 13),
        ("Неделя", 12),
        ("ID вакансии", 14),
        ("Вакансия", 30),
        ("ИТ роль", 22),
        ("Проект", 24),
        ("Блок", 20),
        ("Заказчик", 24),
        ("ФИО кандидата", 26),
        ("Компания кандидата", 22),
        ("Город", 18),
        ("ФИО рекомендателя", 24),
        ("Источник", 18),
        ("Внутренний перевод", 24),
        ("ЗП (Gross)", 14),
        ("Этап", 24),
        ("Оффер", 10),
        ("Причина отказа", 30),
        ("Ответственный рекрутер", 24),
        ("Доп. рекрутер", 22),
        ("Комментарий", 32),
        ("Источник записи", 20),
        ("Автор записи", 22),
    ]

    rows: list[list[Any]] = []
    for ev in result["items"]:
        rows.append([
            ev.event_date.strftime("%d.%m.%Y") if ev.event_date else "",
            ev.exit_date.strftime("%d.%m.%Y") if ev.exit_date else "",
            f"Нед. {ev.week_number}, {ev.year}",
            ev.vacancy_code or f"#{ev.vacancy_id or ''}",
            ev.position_name,
            ev.it_role_name or "",
            ev.project_name or "",
            ev.block_name or "",
            ev.admin_manager_name or "",
            ev.candidate_name,
            ev.candidate_company or "",
            ev.city_text or "",
            ev.recommender_name or "",
            ev.source_name or "",
            ev.internal_transfer_name or "",
            ev.salary_gross if ev.salary_gross is not None else "",
            ev.stage,
            "Да" if ev.is_offer else "Нет",
            ev.offer_rejection_reason or "",
            ev.owner_recruiter_name or "",
            ev.co_recruiter_name or "",
            ev.comment or "",
            "Из истории" if ev.is_migrated else "Текущий учёт",
            ev.created_by_name or "",
        ])

    buf = _build_excel_workbook("Финалисты и офферы", columns, rows)
    stamp = datetime.now().strftime("%Y-%m-%d")
    return _excel_streaming_response(buf, f"rms_candidates_offers_{stamp}.xlsx")


@router.get("/history")
async def search_global_history(
    search: Optional[str] = Query(None),
    action_type: Optional[List[str]] = Query(None),
    status_name: Optional[str] = Query(None),
    it_role_id: Optional[int] = Query(None),
    project_id: Optional[int] = Query(None),
    vacancy_id: Optional[int] = Query(None),
    vacancy_code: Optional[str] = Query(None),
    admin_manager: Optional[str] = Query(None),
    user_id: Optional[int] = Query(None),
    recruiter_id: Optional[int] = Query(None),
    candidate_name: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    week_number: Optional[int] = Query(None, ge=1, le=53),
    year: Optional[int] = Query(None, ge=2020, le=2100),
    sort_by: Optional[str] = Query(None),
    sort_order: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    res = await svc.search_global_history(
        current_user,
        search=search,
        action_types=action_type,
        status_name=status_name,
        it_role_id=it_role_id,
        project_id=project_id,
        vacancy_id=vacancy_id,
        vacancy_code=vacancy_code,
        admin_manager=admin_manager,
        user_id=user_id,
        recruiter_id=recruiter_id,
        candidate_name=candidate_name,
        date_from=_parse_optional_date(date_from),
        date_to=_parse_optional_date(date_to),
        week_number=week_number,
        year=year,
        sort_by=sort_by,
        sort_order=sort_order,
        skip=skip,
        limit=limit,
    )
    items_out = []
    for item in res["items"]:
        created = item["created_at"]
        items_out.append({
            **item,
            "created_at": created.isoformat() if isinstance(created, datetime) else created,
        })
    return {"items": items_out, "total": res["total"]}


@router.get("/history/export")
async def export_global_history(
    search: Optional[str] = Query(None),
    action_type: Optional[List[str]] = Query(None),
    status_name: Optional[str] = Query(None),
    it_role_id: Optional[int] = Query(None),
    project_id: Optional[int] = Query(None),
    vacancy_id: Optional[int] = Query(None),
    vacancy_code: Optional[str] = Query(None),
    admin_manager: Optional[str] = Query(None),
    user_id: Optional[int] = Query(None),
    recruiter_id: Optional[int] = Query(None),
    candidate_name: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    week_number: Optional[int] = Query(None, ge=1, le=53),
    year: Optional[int] = Query(None, ge=2020, le=2100),
    sort_by: Optional[str] = Query(None),
    sort_order: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    res = await svc.search_global_history(
        current_user,
        search=search,
        action_types=action_type,
        status_name=status_name,
        it_role_id=it_role_id,
        project_id=project_id,
        vacancy_id=vacancy_id,
        vacancy_code=vacancy_code,
        admin_manager=admin_manager,
        user_id=user_id,
        recruiter_id=recruiter_id,
        candidate_name=candidate_name,
        date_from=_parse_optional_date(date_from),
        date_to=_parse_optional_date(date_to),
        week_number=week_number,
        year=year,
        sort_by=sort_by,
        sort_order=sort_order,
        skip=0,
        limit=0,
    )

    columns = [
        ("Дата и время", 18),
        ("Тип события", 22),
        ("ID вакансии", 14),
        ("Вакансия", 30),
        ("ИТ роль", 22),
        ("Проект", 24),
        ("Адм. руководитель", 22),
        ("Статус (на момент события)", 24),
        ("Кандидат (на момент события)", 26),
        ("Рекрутер (на момент события)", 24),
        ("Кто изменил", 22),
        ("Изменения", 46),
    ]

    rows: list[list[Any]] = []
    for item in res["items"]:
        dt_val = item.get("created_at")
        dt_str = ""
        if isinstance(dt_val, datetime):
            loc_dt = to_local_datetime(dt_val)
            dt_str = (loc_dt or dt_val).strftime("%d.%m.%Y %H:%M")
        changes_parsed = item.get("changes_parsed") or {}
        changes_lines = [
            f"{k}: {v.get('old', '—')} -> {v.get('new', '—')}" if isinstance(v, dict) else f"{k}: {v}"
            for k, v in changes_parsed.items()
        ]
        user_obj = item.get("user")
        rows.append([
            dt_str,
            ACTION_LABELS_RU.get(item.get("action_type"), item.get("action_type")),
            item.get("vacancy_code") or (f"#{item['vacancy_id']}" if item.get("vacancy_id") else ""),
            item.get("vacancy_snapshot") or "",
            item.get("it_role_name") or "",
            item.get("project_name") or "",
            item.get("admin_manager_name") or "",
            item.get("status_name_snapshot") or "",
            item.get("candidate_name_snapshot") or "",
            item.get("recruiter_name_snapshot") or "",
            user_obj.get("full_name") if isinstance(user_obj, dict) else "",
            "\n".join(changes_lines),
        ])

    buf = _build_excel_workbook("Журнал событий", columns, rows)
    stamp = datetime.now().strftime("%Y-%m-%d")
    return _excel_streaming_response(buf, f"rms_history_log_{stamp}.xlsx")


@router.post("/backfill")
async def backfill_history_and_candidates(
    dry_run: bool = Query(True),
    batch_limit: Optional[int] = Query(None, ge=50, le=5000),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in (UserRole.ADMIN, UserRole.SUPERADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только администратор может запускать восстановление истории",
        )
    svc = HistoryBackfillService(db)
    res = await svc.run_backfill(dry_run=dry_run, batch_limit=batch_limit)
    if not dry_run:
        await _clear_dashboards_cache()
    return res


@router.get("/preferences")
async def get_events_preferences(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    return await svc.get_events_preferences(current_user)


@router.put("/preferences")
async def save_events_preferences(
    payload: EventsViewPreferencesRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    svc = CandidateEventService(db)
    return await svc.save_events_preferences(
        payload.model_dump(exclude_none=True),
        current_user,
    )
