\
\
\
\
   
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional, List

from fastapi import HTTPException, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from models import User, Vacancy, WeeklyReport, UserRole
from services.repositories.vacancy_repository import VacancyRepository
from services.vacancy_filter import (
    apply_vacancy_filters,
    resolve_work_duration_matching_ids,
    build_work_duration_sort_expr,
)

from services.vacancy_snapshot_service import local_today

                                                                               

def get_current_week_monday() -> date:
    today = local_today()
    return today - timedelta(days=today.weekday())

def get_current_week_info() -> tuple[int, int]:
                                                
    iso = local_today().isocalendar()
    return iso[1], iso[0]

                                                                                

FUNNEL_MAP = {
    "resume_at_customer": "resumes_sent",
    "resume_approved": "candidates_agreed",
    "interviews_fact": "interviews_conducted",
    "interviews_plan": "interviews_planned",
    "offer_made": "offer_made",
    "offer_accepted": "offer_accepted",
}

VACANCY_STATUS_OPEN = "Открыта"
VACANCY_STATUS_HOLD = "Hold"
VACANCY_STATUS_CANCEL = "Отмена"
VACANCY_STATUS_CLOSED = "Закрыта"
TERMINAL_VACANCY_STATUSES = {VACANCY_STATUS_CANCEL, VACANCY_STATUS_CLOSED}
CANDIDATE_STAGE_VACANCY_STATUSES = {
    "Преоффер",
    "Проверка СБ",
    "Согласование фин условий",
    "Оффер",
    "Оффер принят",
    "Подготовка документов",
    "Выход",
}

                                                                                

def vacancy_to_dict(vacancy: Vacancy, metrics=None) -> dict:
\
\
\
       
    if metrics is not None:
        resume_at_customer = metrics.resumes_sent or 0
        resume_approved = metrics.candidates_agreed or 0
        interviews_plan = metrics.interviews_planned or 0
        interviews_fact = metrics.interviews_conducted or 0
        offer_made = metrics.offer_made or 0
        offer_accepted = getattr(metrics, "offer_accepted", 0) or 0
    else:
        resume_at_customer = resume_approved = interviews_plan = interviews_fact = offer_made = offer_accepted = 0

    return {
        "id": vacancy.id,
        "vacancy_id": vacancy.vacancy_id,
        "open_date": vacancy.open_date,
        "quantity": vacancy.quantity,
        "level_id": vacancy.level_id,
        "position_name": vacancy.position_name,
        "status_id": vacancy.status_id,
        "it_role_id": vacancy.it_role_id,
        "admin_manager_id": vacancy.admin_manager_id,
        "team_lead_text": vacancy.team_lead_text,
        "project_id": vacancy.project_id,
        "resume_at_customer": resume_at_customer,
        "resume_approved": resume_approved,
        "interviews_fact": interviews_fact,
        "interviews_plan": interviews_plan,
        "offer_made": offer_made,
        "offer_accepted": offer_accepted,
        "offer_accepted_cnt": vacancy.offer_accepted_cnt or 0,
        "offer_rejection_reason": vacancy.offer_rejection_reason,
        "finalist_rejection_reason": vacancy.finalist_rejection_reason,
        "comment": vacancy.comment,
        "city_id": vacancy.city_id,
        "city_text": vacancy.city_text,
        "source_id": vacancy.source_id,
        "internal_transfer_id": vacancy.internal_transfer_id,
        "recommender_name": vacancy.recommender_name,
        "status_changed_at": vacancy.status_changed_at,
        "close_date": vacancy.close_date,
        "candidate_name": vacancy.candidate_name,
        "candidate_company": vacancy.candidate_company,
        "replacement_type_id": vacancy.replacement_type_id,
        "ex_employee_name": vacancy.ex_employee_name,
        "unit_id": vacancy.unit_id,
        "employment_type_id": vacancy.employment_type_id,
        "feasibility_id": vacancy.feasibility_id,
        "feasibility_text": vacancy.feasibility_text,
        "feasibility_name": vacancy.feasibility_name,
        "iqhr_link": vacancy.iqhr_link,
        "recruiter_id": vacancy.recruiter_id,
        "co_recruiter_id": vacancy.co_recruiter_id,
        "block_id": vacancy.block_id,
        "hold_days": vacancy.hold_days,
        "salary_gross": vacancy.salary_gross,
        "resumes_sent_cnt": vacancy.resumes_sent_cnt,
        "candidates_agreed_cnt": vacancy.candidates_agreed_cnt,
        "interviews_planned_cnt": vacancy.interviews_planned_cnt,
        "interviews_conducted_cnt": vacancy.interviews_conducted_cnt,
        "created_at": vacancy.created_at,
        "recruiter": vacancy.recruiter,
        "co_recruiter": vacancy.co_recruiter,
        "level": vacancy.level,
        "status": vacancy.status,
        "it_role": vacancy.it_role,
        "admin_manager": vacancy.admin_manager,
        "project": vacancy.project,
        "city": vacancy.city,
        "source": vacancy.source,
        "internal_transfer": vacancy.internal_transfer,
        "replacement_type": vacancy.replacement_type,
        "employment_type": vacancy.employment_type,
        "feasibility": vacancy.feasibility,
        "block": vacancy.block,
        "work_duration_days": vacancy.work_duration_days,
        "delegation": getattr(vacancy, "_active_delegation", None),
    }

                                                                                

class VacancyService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = VacancyRepository(db)

    def _build_period_conditions(
        self,
        week_number: Optional[int],
        year: Optional[int],
        start_date: Optional[str],
        end_date: Optional[str],
    ) -> list:
                                                                    
        from datetime import date as _date
        conditions = []

        if week_number is not None or year is not None:
            wn = week_number or get_current_week_info()[0]
            yr = year or get_current_week_info()[1]
            conditions.append(WeeklyReport.week_number == wn)
            conditions.append(WeeklyReport.year == yr)
        elif start_date or end_date:
            if start_date:
                try:
                    conditions.append(WeeklyReport.week_start >= _date.fromisoformat(start_date))
                except ValueError:
                    pass
            if end_date:
                try:
                    conditions.append(WeeklyReport.week_start <= _date.fromisoformat(end_date))
                except ValueError:
                    pass
        else:
            wn, yr = get_current_week_info()
            conditions.append(WeeklyReport.week_number == wn)
            conditions.append(WeeklyReport.year == yr)

        return conditions

    async def list_vacancies(
        self,
        current_user: User,
        skip: int,
        limit: int,
        sort_field: Optional[str],
        sort_order: str,
        week_number: Optional[int],
        year: Optional[int],
        start_date: Optional[str],
        end_date: Optional[str],
        filter_params: dict,
    ) -> tuple[list, int]:
                                                              
        from sqlalchemy import func, select

                               
        clean_params = {k: v for k, v in filter_params.items() if v is not None}

        period_conditions = self._build_period_conditions(week_number, year, start_date, end_date)
        wd_matching_ids = await resolve_work_duration_matching_ids(
            self.db,
            clean_params.get("search_work_duration_days") or clean_params.get("work_duration_days"),
        )

        count_q = select(func.count(Vacancy.id))
        count_q, _ = apply_vacancy_filters(
            count_q,
            current_user,
            period_conditions=period_conditions,
            work_duration_matching_ids=wd_matching_ids,
            **clean_params,
        )
        total = await self.repo.count(count_q)

        data_q = select(Vacancy)
        data_q, _ = apply_vacancy_filters(
            data_q,
            current_user,
            period_conditions=period_conditions,
            work_duration_matching_ids=wd_matching_ids,
            **clean_params,
        )

        wd_sort_expr = None
        if sort_field and any(f.strip() == "work_duration_days" for f in sort_field.split(",")):
            wd_sort_expr = await build_work_duration_sort_expr(self.db)

        vacancies = await self.repo.get_list(
            data_q,
            skip=skip,
            limit=limit,
            sort_field=sort_field,
            sort_order=sort_order,
            period_conditions=period_conditions,
            work_duration_expr=wd_sort_expr,
        )

        metrics_map = {}
        if vacancies:
            metrics_map = await self.repo.get_weekly_metrics(
                [v.id for v in vacancies], period_conditions, current_user=current_user
            )

                                                                  
        if vacancies:
            from services.delegation_service import DelegationService
            delegation_svc = DelegationService(self.db)
            for v in vacancies:
                v._active_delegation = await delegation_svc.get_active_delegation(v.id)

        return vacancies, total, metrics_map

    async def get_vacancy_or_404(self, vacancy_id: int) -> Vacancy:
        vacancy = await self.repo.get_by_id(vacancy_id)
        if not vacancy:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вакансия не найдена")
        return vacancy

    async def check_recruiter_access(self, vacancy: Vacancy, current_user: User) -> None:
                                                                                      
        if current_user.role != UserRole.RECRUITER:
            return
        if vacancy.recruiter_id == current_user.id or vacancy.co_recruiter_id == current_user.id:
            return
        from services.delegation_service import DelegationService
        svc = DelegationService(self.db)
        if await svc.has_delegated_access(vacancy.id, current_user.id):
            return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет доступа к этой вакансии",
        )

    async def _resolve_status_value(self, status_id: Optional[int]) -> Optional[str]:
        if status_id is None:
            return None
        from models import Dictionary
        item = await self.db.get(Dictionary, status_id)
        return item.value if item else None

    async def _validate_manual_status_change(
        self,
        *,
        old_status_val: Optional[str],
        new_status_id: Optional[int],
        current_user: Optional[User],
        is_create: bool,
        allow_override: bool = False,
    ) -> None:
        """
        Ограничивает ручную смену статуса вакансии в «Редактировании вакансии»:
        - Суперадмин (и Админ внутри «Контроля данных») может менять статус без ограничений.
        - Для рекрутера и админа в обычной карточке вакансии:
          * «Закрыта» и кандидатские этапы выставляются только через карточку кандидата в отчёте;
          * из «Отмена» и «Закрыта» менять статус нельзя;
          * с активным кандидатом (кандидатский этап) нельзя переводить в «Открыта», «Hold», «Отмена», «Закрыта»;
          * перевести в «Открыта» вручную можно только из «Hold» (или при создании / если статус был пуст);
          * перевести в «Hold» или «Отмена» можно из «Открыта» (а из «Hold» — в «Открыта» или «Отмена»).
        """
        if not current_user or current_user.role == UserRole.SUPERADMIN or allow_override:
            return

        new_status_val = await self._resolve_status_value(new_status_id)

        if is_create:
            if new_status_val is None:
                return
            if new_status_val == VACANCY_STATUS_CLOSED:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Статус «Закрыта» выставляется только через карточку кандидата в отчёте",
                )
            if new_status_val not in (VACANCY_STATUS_OPEN, VACANCY_STATUS_HOLD, VACANCY_STATUS_CANCEL):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Нельзя создать вакансию со статусом «{new_status_val}». "
                        "Этапы кандидата задаются через карточку кандидата в отчёте"
                    ),
                )
            return

        if new_status_val is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Нельзя очистить статус вакансии",
            )

        if old_status_val in TERMINAL_VACANCY_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Нельзя изменить статус вакансии из «{old_status_val}». "
                    "При ошибке обратитесь к суперадминистратору"
                ),
            )

        if old_status_val in CANDIDATE_STAGE_VACANCY_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"На вакансии активный кандидат (этап «{old_status_val}»). "
                    "Смена этапа, отказ и закрытие выполняются через карточку кандидата в отчёте. "
                    "Для перевода в Hold или Отмену сначала зафиксируйте отказ кандидату"
                ),
            )

        if new_status_val == VACANCY_STATUS_CLOSED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Вакансия закрывается только через карточку кандидата в отчёте (этап «Закрыта»)",
            )

        if new_status_val in CANDIDATE_STAGE_VACANCY_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Этап «{new_status_val}» выставляется только через карточку кандидата в отчёте",
            )

        if old_status_val == VACANCY_STATUS_HOLD:
            if new_status_val not in (VACANCY_STATUS_OPEN, VACANCY_STATUS_CANCEL):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Из статуса «Hold» можно перевести вакансию только в «Открыта» или «Отмена»",
                )
            return

        if old_status_val == VACANCY_STATUS_OPEN:
            if new_status_val not in (VACANCY_STATUS_HOLD, VACANCY_STATUS_CANCEL):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Из статуса «Открыта» можно перевести вакансию только в «Hold» или «Отмена»",
                )
            return

        if old_status_val is None:
            if new_status_val not in (VACANCY_STATUS_OPEN, VACANCY_STATUS_HOLD, VACANCY_STATUS_CANCEL):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="В редактировании вакансии доступны только статусы «Открыта», «Hold» и «Отмена»",
                )
            return

        if new_status_val == VACANCY_STATUS_OPEN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Вручную перевести вакансию в «Открыта» можно только из статуса «Hold»",
            )

    async def create_vacancy(self, vacancy_data: dict, current_user: Optional[User] = None) -> tuple[Vacancy, object]:
        is_superadmin = bool(current_user and current_user.role == UserRole.SUPERADMIN)
        if current_user and not is_superadmin:
            vacancy_data.pop("offer_rejection_reason", None)
            vacancy_data.pop("finalist_rejection_reason", None)
            vacancy_data.pop("close_date", None)
            if vacancy_data.get("status_id") is not None:
                await self._validate_manual_status_change(
                    old_status_val=None,
                    new_status_id=vacancy_data.get("status_id"),
                    current_user=current_user,
                    is_create=True,
                )

        if current_user and current_user.role == UserRole.RECRUITER:
            from services.data_quality_service import RECRUITER_CANDIDATE_FIELDS
            vacancy_data["recruiter_id"] = current_user.id
            vacancy_data["open_date"] = date.today()
            vacancy_data.pop("status_changed_at", None)
            # Рекрутер добавляет кандидатов только через отчёт — при создании вакансии поля кандидата не принимаются
            for cand_field in RECRUITER_CANDIDATE_FIELDS:
                vacancy_data.pop(cand_field, None)
            # Preserve co_recruiter_id so recruiter can assign a co-recruiter
        elif not vacancy_data.get("open_date"):
            vacancy_data["open_date"] = date.today()

        funnel = {
            "resumes_sent": vacancy_data.pop("resume_at_customer", 0) or 0,
            "candidates_agreed": vacancy_data.pop("resume_approved", 0) or 0,
            "interviews_conducted": vacancy_data.pop("interviews_fact", 0) or 0,
            "interviews_planned": vacancy_data.pop("interviews_plan", 0) or 0,
            "offer_made": vacancy_data.pop("offer_made", 0) or 0,
            "offer_accepted": vacancy_data.pop("offer_accepted", 0) or 0,
        }
        if "offer_rejection_reason" in vacancy_data:
            funnel["offer_rejection_reason"] = vacancy_data["offer_rejection_reason"]
        if "finalist_rejection_reason" in vacancy_data:
            funnel["finalist_rejection_reason"] = vacancy_data["finalist_rejection_reason"]
        if "comment" in vacancy_data:
            funnel["comment"] = vacancy_data["comment"]

        vacancy_data["counters_updated_at"] = datetime.now(timezone.utc)
        vacancy_data["offer_accepted_cnt"] = funnel["offer_accepted"]

        # Auto-assign vacancy_id — ignore any user-provided value
        vacancy_data.pop("vacancy_id", None)
        if vacancy_data.get("status_id") and not vacancy_data.get("status_changed_at"):
            vacancy_data["status_changed_at"] = date.today()

        qty = vacancy_data.get("quantity") or 1
        created_list = []
        week_num, yr = get_current_week_info()
        monday = get_current_week_monday()
        now_utc = datetime.now(timezone.utc)

        has_initial_report_data = (
            any(
                (funnel.get(k) or 0) > 0
                for k in (
                    "resumes_sent",
                    "candidates_agreed",
                    "interviews_planned",
                    "interviews_conducted",
                    "offer_made",
                    "offer_accepted",
                )
            )
            or bool(funnel.get("offer_rejection_reason"))
            or bool(funnel.get("finalist_rejection_reason"))
        )

        if qty > 1:
            for _ in range(qty):
                row_data = dict(vacancy_data)
                row_data["quantity"] = 1
                row_data.pop("vacancy_id", None)
                v = await self.repo.create(row_data)
                v.vacancy_id = str(v.id)
                created_list.append(v)
                if has_initial_report_data:
                    await self.repo.create_week_report({
                        "vacancy_id": v.id,
                        "week_number": week_num,
                        "year": yr,
                        "week_start": monday,
                        "report_date": now_utc,
                        "user_id": current_user.id if current_user else None,
                        **funnel,
                    })
            await self.repo.commit()
            vacancy = created_list[0]
        else:
            vacancy = await self.repo.create(vacancy_data)
            vacancy.vacancy_id = str(vacancy.id)
            created_list.append(vacancy)
            if has_initial_report_data:
                await self.repo.create_week_report({
                    "vacancy_id": vacancy.id,
                    "week_number": week_num,
                    "year": yr,
                    "week_start": monday,
                    "report_date": now_utc,
                    "user_id": current_user.id if current_user else None,
                    **funnel,
                })
            await self.repo.commit()

        await self.repo.refresh(vacancy)
        vacancy = await self.repo.get_by_id(vacancy.id)

        if current_user is not None:
            try:
                from services.vacancy_history_service import VacancyHistoryService
                from services.candidate_event_service import CandidateEventService
                _h = VacancyHistoryService(self.db)
                _ces = CandidateEventService(self.db)
                for created_v in created_list:
                    await _h.record_create(created_v, current_user)
                    await _ces.sync_from_vacancy_save(created_v.id, {}, current_user, is_create=True)
                await self.repo.commit()
            except Exception:
                import logging, traceback
                logging.getLogger(__name__).warning(
                    "history CREATE failed:\n%s", traceback.format_exc()
                )

        metrics_row = type("Metrics", (), {
            "resumes_sent": funnel["resumes_sent"],
            "candidates_agreed": funnel["candidates_agreed"],
            "interviews_planned": funnel["interviews_planned"],
            "interviews_conducted": funnel["interviews_conducted"],
            "offer_made": funnel["offer_made"],
            "offer_accepted": funnel["offer_accepted"],
        })()

        return vacancy, metrics_row

    async def update_vacancy(
        self, vacancy_id: int, update_data: dict, current_user: User
    ) -> tuple[Vacancy, object]:
                                                               
        vacancy = await self.get_vacancy_or_404(vacancy_id)
        await self.check_recruiter_access(vacancy, current_user)

        from_data_quality = bool(update_data.pop("from_data_quality", False))
        is_superadmin = bool(current_user and current_user.role == UserRole.SUPERADMIN)
        is_admin = bool(current_user and current_user.role in (UserRole.ADMIN, UserRole.SUPERADMIN))
        is_dq_privileged = is_superadmin or bool(
            current_user and current_user.role == UserRole.ADMIN and from_data_quality
        )
        has_explicit_status_date = "status_changed_at" in update_data
        explicit_status_date = update_data.get("status_changed_at")

        old_status_id = vacancy.status_id
        old_status_val = vacancy.status.value if vacancy.status else None
        is_recruiter_role = bool(current_user and current_user.role == UserRole.RECRUITER)
        is_recruiter_on_closed = bool(is_recruiter_role and old_status_val == VACANCY_STATUS_CLOSED)
        is_recruiter_on_terminal = bool(
            is_recruiter_role and old_status_val in (VACANCY_STATUS_CLOSED, "Отмена")
        )
        is_recruiter_on_hold = bool(is_recruiter_role and old_status_val == "Hold")

        recruiter_flagged_closed: set[str] = set()
        if is_recruiter_role:
            from services.data_quality_service import (
                RECRUITER_CANDIDATE_FIELDS,
                RECRUITER_TERMINAL_VACANCY_SAFE_FIELDS,
                get_recruiter_flagged_closed_fields,
            )
            if is_recruiter_on_closed:
                recruiter_flagged_closed = await get_recruiter_flagged_closed_fields(self.db, vacancy)
                # Если рекрутер дозаполняет пропущенный источник найма значением «Внутренний перевод»,
                # разрешаем одновременно указать тип внутреннего перевода.
                if "source_id" in recruiter_flagged_closed and update_data.get("source_id"):
                    from routers.dashboards_router import _dict_map
                    src_map = await _dict_map(self.db, DictionaryType.SOURCE)
                    next_src_val = (src_map.get(update_data.get("source_id")) or "").strip().lower()
                    if "внутренний перевод" in next_src_val:
                        recruiter_flagged_closed.add("internal_transfer_id")

        if current_user and not is_dq_privileged:
            # Причины отказа и дата закрытия заполняются через карточку кандидата (вручную — Суперадмин / Админ в КД).
            # Исключение: рекрутер в закрытой вакансии может исправить причину отказа, если по ней сработала проверка КД.
            if not (is_recruiter_on_closed and "offer_rejection_reason" in recruiter_flagged_closed):
                update_data.pop("offer_rejection_reason", None)
            if not (is_recruiter_on_closed and "finalist_rejection_reason" in recruiter_flagged_closed):
                update_data.pop("finalist_rejection_reason", None)
            update_data.pop("close_date", None)

        if is_recruiter_role:
            update_data.pop("recruiter_id", None)
            update_data.pop("open_date", None)
            update_data.pop("status_changed_at", None)
            # На открытых / активных вакансиях рекрутер правит кандидата через карточку кандидата, а не напрямую в вакансии
            if not is_recruiter_on_terminal and not is_recruiter_on_hold:
                for cand_field in RECRUITER_CANDIDATE_FIELDS:
                    update_data.pop(cand_field, None)
        elif not is_admin:
            update_data.pop("status_changed_at", None)

        # Проверяем правила ручной смены статуса вакансии (до снимка истории и любых изменений)
        if "status_id" in update_data and update_data.get("status_id") != old_status_id:
            await self._validate_manual_status_change(
                old_status_val=old_status_val,
                new_status_id=update_data.get("status_id"),
                current_user=current_user,
                is_create=False,
                allow_override=is_dq_privileged,
            )

        # На Hold рекрутер может менять статус (Hold -> Открыта/Отмена) и обычные поля заявки,
        # но не может изменять поля финалиста / кандидата.
        if is_recruiter_on_hold:
            def _norm_hold(v):
                if isinstance(v, str):
                    s = v.strip()
                    return s if s else None
                return v

            for cand_key in list(update_data.keys()):
                if cand_key in RECRUITER_CANDIDATE_FIELDS:
                    if _norm_hold(update_data[cand_key]) != _norm_hold(getattr(vacancy, cand_key, None)):
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail="В вакансии со статусом «Hold» рекрутер не может изменять данные финалиста и кандидата",
                        )
                    update_data.pop(cand_key, None)

        # Ограничения редактирования для рекрутера на терминальных статусах (Закрыта, Отмена):
        # - Поля заявки: разрешено заполнять только пустые безопасные поля; перезапись заполненных, названия, статуса, дат и количества запрещена.
        # - Поля финалиста/кандидата:
        #     * на Отмена — полностью запрещены;
        #     * на Закрыта — разрешены СТРОГО только поля, по которым сработало замечание Контроля данных.
        if is_recruiter_on_terminal:
            def _norm_cmp(v):
                if isinstance(v, str):
                    s = v.strip()
                    return s if s else None
                return v

            cleaned_terminal_update: dict = {}
            for field_key, new_val in list(update_data.items()):
                cur_val = getattr(vacancy, field_key, None)
                if _norm_cmp(new_val) == _norm_cmp(cur_val):
                    continue
                if field_key in RECRUITER_CANDIDATE_FIELDS:
                    if not is_recruiter_on_closed:
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"В вакансии со статусом «{old_status_val}» рекрутер не может изменять данные финалиста и кандидата",
                        )
                    if field_key not in recruiter_flagged_closed:
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail="В закрытой вакансии рекрутер может изменять только те поля кандидата, по которым есть замечание в Контроле данных",
                        )
                    cleaned_terminal_update[field_key] = new_val
                    continue

                if field_key not in RECRUITER_TERMINAL_VACANCY_SAFE_FIELDS:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"В вакансии со статусом «{old_status_val}» рекрутер не может изменять это поле",
                    )
                cur_is_empty = (
                    cur_val is None
                    or (isinstance(cur_val, str) and not cur_val.strip())
                )
                if not cur_is_empty:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"В вакансии со статусом «{old_status_val}» рекрутер может заполнять только пустые поля заявки",
                    )
                cleaned_terminal_update[field_key] = new_val
            update_data = cleaned_terminal_update

                                            
        _hist_before = None
        try:
            from services.vacancy_history_service import VacancyHistoryService
            _hist_svc = VacancyHistoryService(self.db)
            _hist_before = _hist_svc.snapshot(vacancy)
        except Exception:
            import logging, traceback
            logging.getLogger(__name__).warning(
                "history snapshot failed:\n%s", traceback.format_exc()
            )

        # Auto-fill status_changed_at on status change and accumulate Hold days
        old_status_id = vacancy.status_id
        new_status_id = update_data.get("status_id")
        if new_status_id is not None and new_status_id != old_status_id:
            old_status_val = vacancy.status.value if vacancy.status else None
            if is_admin and has_explicit_status_date and explicit_status_date is not None and explicit_status_date != vacancy.status_changed_at:
                change_date = explicit_status_date
            else:
                change_date = date.today()
            update_data["status_changed_at"] = change_date

            if old_status_val == "Hold" and vacancy.status_changed_at:
                from services.holidays import calculate_working_days
                hold_wd = max(0, calculate_working_days(vacancy.status_changed_at, change_date))
                vacancy.hold_days = (vacancy.hold_days or 0) + hold_wd
        elif not (is_admin and has_explicit_status_date):
            # Status was not changed (or caller cannot edit date): preserve existing status_changed_at
            update_data.pop("status_changed_at", None)

        if "offer_accepted" in update_data:
            vacancy.offer_accepted_cnt = update_data["offer_accepted"]
        elif "offer_accepted_cnt" in update_data:
            vacancy.offer_accepted_cnt = update_data["offer_accepted_cnt"]

        funnel_updates = {}
        for vacancy_field, report_field in FUNNEL_MAP.items():
            if vacancy_field in update_data:
                val = update_data.pop(vacancy_field)
                funnel_updates[report_field] = val
                if vacancy_field == "offer_accepted":
                    vacancy.offer_accepted_cnt = val
                elif hasattr(vacancy, vacancy_field):
                    setattr(vacancy, vacancy_field, val)
        if "offer_accepted_cnt" in update_data:
            val = update_data.pop("offer_accepted_cnt")
            vacancy.offer_accepted_cnt = val
            funnel_updates["offer_accepted"] = val

        if "comment" in update_data:
            val = update_data["comment"]
            funnel_updates["comment"] = val
            vacancy.comment = val
        if "offer_rejection_reason" in update_data:
            val = update_data["offer_rejection_reason"]
            funnel_updates["offer_rejection_reason"] = val
            vacancy.offer_rejection_reason = val
        if "finalist_rejection_reason" in update_data:
            val = update_data["finalist_rejection_reason"]
            funnel_updates["finalist_rejection_reason"] = val
            vacancy.finalist_rejection_reason = val

        if "feasibility_id" in update_data:
            fid = update_data["feasibility_id"]
            if fid:
                from models import Dictionary
                d_item = await self.db.get(Dictionary, fid)
                vacancy.feasibility_text = d_item.value if d_item else None
            else:
                vacancy.feasibility_text = None
        elif "feasibility_text" in update_data:
            vacancy.feasibility_text = update_data["feasibility_text"]

        await self.repo.update(vacancy, update_data)

        if funnel_updates:
            week_num, yr = get_current_week_info()
            week_report = await self.repo.get_week_report(vacancy_id, week_num, yr)
            has_report_metrics_update = any(
                k != "comment" for k in funnel_updates
            )
            if week_report:
                for field, value in funnel_updates.items():
                    setattr(week_report, field, value)
            elif has_report_metrics_update:
                await self.repo.create_week_report({
                    "vacancy_id": vacancy_id,
                    "week_number": week_num,
                    "year": yr,
                    "week_start": get_current_week_monday(),
                    "report_date": datetime.now(timezone.utc),
                    **funnel_updates,
                })

        await self.repo.commit()

                                                      
        week_num, yr = get_current_week_info()
        current_week_report = await self.repo.get_week_report(vacancy_id, week_num, yr)
                                                                            
        await self.db.flush()
        self.db.expire(vacancy)
        vacancy = await self.repo.get_by_id(vacancy_id)

                               
        if _hist_before is not None:
            try:
                from services.vacancy_history_service import VacancyHistoryService
                from services.candidate_event_service import CandidateEventService
                _hist_svc2 = VacancyHistoryService(self.db)
                await _hist_svc2.record_update(_hist_before, vacancy, current_user)
                await CandidateEventService(self.db).sync_from_vacancy_save(
                    vacancy.id, _hist_before, current_user, is_create=False
                )
                await self.repo.commit()
            except Exception:
                import logging, traceback
                logging.getLogger(__name__).warning(
                    "history UPDATE failed:\n%s", traceback.format_exc()
                )

        return vacancy, current_week_report

    async def delete_vacancy(self, vacancy_id: int, current_user: User) -> None:
        vacancy = await self.get_vacancy_or_404(vacancy_id)
        await self.check_recruiter_access(vacancy, current_user)
                               
        try:
            from services.vacancy_history_service import VacancyHistoryService
            _hist_del = VacancyHistoryService(self.db)
            await _hist_del.record_delete(vacancy, current_user)
        except Exception:
            import logging, traceback
            logging.getLogger(__name__).warning(
                "history DELETE failed:\n%s", traceback.format_exc()
            )
        await self.repo.delete(vacancy)
        await self.repo.commit()