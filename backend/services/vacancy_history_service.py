\
\
   
from __future__ import annotations

import json
import logging
import traceback
from datetime import date, datetime, timezone
from typing import Optional, List, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models import VacancyHistory, Vacancy, User
from services.vacancy_snapshot_service import local_day_bounds_utc

logger = logging.getLogger(__name__)

                                                                                

FIELD_LABELS: dict[str, str] = {
    # Основная информация
    "vacancy_id":              "ID вакансии",
    "open_date":               "Дата открытия",
    "quantity":                "Количество вакансий",
    "position_name":           "Должность",
    "status_id":               "Статус вакансии",
    "level_id":                "Уровень специалиста",
    "it_role_id":              "ИТ роль",
    "project_id":              "Проект",
    "block_id":                "Блок",
    "status_changed_at":       "Дата изменения статуса",
    "close_date":              "Дата закрытия",
    "hold_days":               "Дней в холде",

    # Руководство и локация
    "admin_manager_id":        "Административный руководитель",
    "team_lead_text":          "Тимлид",
    "team_lead_id":            "Тимлид (справочник)",
    "city_text":               "Город",
    "city_id":                 "Город (справочник)",

    # Кандидат и условия
    "candidate_name":          "ФИО кандидата",
    "candidate_company":       "Компания кандидата",
    "ex_employee_name":        "ФИО бывшего сотрудника",
    "salary_gross":            "Зарплата (Gross)",
    "source_id":               "Источник найма",
    "internal_transfer_id":    "Внутренний перевод",
    "recommender_name":        "ФИО рекомендателя",
    "replacement_type_id":     "Новая/Замена",
    "employment_type_id":      "Вид занятости",
    "feasibility_id":          "ТЭО проекта",
    "feasibility_text":        "ТЭО проекта (текст)",
    "unit_id":                 "ID ШЕ",
    "iqhr_link":               "Ссылка IQHR",

    # Рекрутеры
    "recruiter_id":            "Рекрутер",
    "co_recruiter_id":         "Дополнительный рекрутер",

    # Воронка и действия (из карточки вакансии)
    "resume_at_customer":      "Передано заказчику",
    "resume_approved":         "Резюме одобрено",
    "interviews_plan":         "Собеседования план",
    "interviews_fact":         "Собеседования факт",
    "offer_made":              "Оффер сделан",
    "offer_accepted_cnt":      "Оффер принят",

    # Причина отказа и комментарий
    "offer_rejection_reason":    "Причина отказа от оффера",
    "finalist_rejection_reason": "Причина отказа финалисту",
    "comment":                   "Комментарий",
}

SKIP_FIELDS = {
    "id", "created_at", "updated_at", "counters_updated_at",
    "resumes_sent_cnt", "candidates_agreed_cnt",
    "interviews_planned_cnt", "interviews_conducted_cnt",
}

FK_RELATION_MAP: dict[str, tuple[str, str]] = {
    "status_id":            ("status",            "value"),
    "level_id":             ("level",             "value"),
    "it_role_id":           ("it_role",           "value"),
    "admin_manager_id":     ("admin_manager",     "value"),
    "team_lead_id":         ("team_lead",         "value"),
    "project_id":           ("project",           "value"),
    "city_id":              ("city",              "value"),
    "source_id":            ("source",            "value"),
    "internal_transfer_id": ("internal_transfer", "value"),
    "replacement_type_id":  ("replacement_type",  "value"),
    "employment_type_id":   ("employment_type",   "value"),
    "feasibility_id":       ("feasibility",       "value"),
    "block_id":             ("block",             "value"),
    "recruiter_id":         ("recruiter",         "full_name"),
    "co_recruiter_id":      ("co_recruiter",      "full_name"),
}

REPORT_FIELD_LABELS = {
    "resumes_sent":         "Передано заказчику",
    "candidates_agreed":    "Резюме одобрено",
    "interviews_planned":   "Собеседования план",
    "interviews_conducted": "Собеседования факт",
    "offer_made":           "Оффер сделан",
    "offer_accepted":       "Оффер принят",
}

ROLE_LABELS = {
    "superadmin": "суперадмин",
    "admin":      "администратор",
    "recruiter":  "рекрутер",
}

                                                                                

def _serialize_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    s = str(value).strip()
    return s if s else "—"

def _user_label(user: User) -> str:
                                              
    role_str = ROLE_LABELS.get(str(user.role.value if hasattr(user.role, 'value') else user.role), "")
    name = user.full_name or user.email or f"ID {user.id}"
    return f"{name} ({role_str})" if role_str else name

def _resolve_fk(vacancy: Vacancy, field: str) -> Optional[str]:
    if field not in FK_RELATION_MAP:
        return None
    rel_attr, disp_attr = FK_RELATION_MAP[field]
    try:
        obj = getattr(vacancy, rel_attr, None)
        if obj is not None:
            val = getattr(obj, disp_attr, None)
            if val:
                return str(val).strip() or None
        return None
    except Exception:
        return None

def _snapshot_vacancy(vacancy: Vacancy) -> dict:
    snap = {}
    for field in FIELD_LABELS:
        if field in SKIP_FIELDS:
            continue
        text = _resolve_fk(vacancy, field)
        if text is not None and text:
            snap[field] = text
        else:
            raw = getattr(vacancy, field, None)
            snap[field] = _serialize_value(raw)
    return snap

def _build_diff(before: dict, after: dict) -> dict:
    diff = {}
    for field in set(before) | set(after):
        old_v = before.get(field, "—")
        new_v = after.get(field, "—")
        if old_v != new_v:
            label = FIELD_LABELS.get(field, field)
            diff[label] = {"old": old_v, "new": new_v}
    return diff

                                                                                

class VacancyHistoryService:
    def __init__(self, db: AsyncSession):
        self.db = db

    def snapshot(self, vacancy: Vacancy) -> dict:
        return _snapshot_vacancy(vacancy)

    def _add(self, entry: VacancyHistory) -> None:
        self.db.add(entry)

    async def _snapshot_kwargs(
        self,
        vacancy_id: Optional[int],
        vacancy: Optional[Vacancy] = None,
        extra: Optional[dict] = None,
    ) -> dict:
        from sqlalchemy import inspect as _sa_inspect
        from services.candidate_event_service import (
            CandidateEventService,
            extract_history_snapshot_columns,
        )

        target_vac = vacancy
        need_load = False
        if target_vac is None and vacancy_id is not None:
            need_load = True
        elif target_vac is not None and getattr(target_vac, "id", None) is not None:
            try:
                unloaded = _sa_inspect(target_vac).unloaded
                if any(
                    rel in unloaded
                    for rel in ("status", "project", "block", "admin_manager", "source", "recruiter", "co_recruiter", "it_role")
                ):
                    need_load = True
            except Exception:
                pass

        if need_load and (vacancy_id or getattr(target_vac, "id", None)):
            vid = vacancy_id or target_vac.id
            loaded = await CandidateEventService(self.db).load_vacancy_full(vid)
            if loaded is not None:
                target_vac = loaded

        return extract_history_snapshot_columns(target_vac, extra=extra)

    async def record_create(self, vacancy: Vacancy, user: User) -> None:
        changes = {}
        for field, label in FIELD_LABELS.items():
            if field in SKIP_FIELDS:
                continue
            text = _resolve_fk(vacancy, field)
            raw = text if (text is not None and text) else getattr(vacancy, field, None)
            if raw is not None and raw not in ("—", "", 0):
                val = text if (text is not None and text) else _serialize_value(raw)
                if val and val != "—":
                    changes[label] = {"old": "—", "new": val}

        snap_kwargs = await self._snapshot_kwargs(vacancy.id, vacancy=vacancy)
        self._add(VacancyHistory(
            vacancy_id=vacancy.id,
            user_id=user.id,
            action_type="CREATE",
            changes=json.dumps(changes, ensure_ascii=False),
            vacancy_snapshot=vacancy.position_name,
            **snap_kwargs,
        ))
        logger.debug("history CREATE vacancy_id=%s user=%s fields=%d",
                     vacancy.id, user.id, len(changes))

    async def record_update(
        self,
        before_snap: dict,
        vacancy_after: Vacancy,
        user: User,
    ) -> None:
        after_snap = _snapshot_vacancy(vacancy_after)
        diff = _build_diff(before_snap, after_snap)

        logger.debug(
            "history UPDATE vacancy_id=%s user=%s diff_fields=%s",
            vacancy_after.id, user.id, list(diff.keys())
        )

        if not diff:
            logger.debug("history UPDATE: no diff, skipping")
            return

        snap_kwargs = await self._snapshot_kwargs(vacancy_after.id, vacancy=vacancy_after)
        self._add(VacancyHistory(
            vacancy_id=vacancy_after.id,
            user_id=user.id,
            action_type="UPDATE",
            changes=json.dumps(diff, ensure_ascii=False),
            vacancy_snapshot=vacancy_after.position_name,
            **snap_kwargs,
        ))

    async def record_delete(self, vacancy: Vacancy, user: User) -> None:
        changes = {"Вакансия": {"old": vacancy.position_name, "new": "—"}}
        snap_kwargs = await self._snapshot_kwargs(vacancy.id, vacancy=vacancy)
        self._add(VacancyHistory(
            vacancy_id=None,
            user_id=user.id,
            action_type="DELETE",
            changes=json.dumps(changes, ensure_ascii=False),
            vacancy_snapshot=f"{vacancy.position_name} (ID: {vacancy.vacancy_id or vacancy.id})",
            **snap_kwargs,
        ))

    async def record_delegation_created(
        self,
        vacancy_id: int,
        vacancy_name: str,
        delegated_to_name: str,
        start_date: date,
        end_date: date,
        user: User,
        vacancy: Optional[Vacancy] = None,
    ) -> None:
        changes = {
            "Временный рекрутер": {"old": "—", "new": delegated_to_name},
            "Период": {
                "old": "—",
                "new": f"{start_date.strftime('%d.%m.%Y')} – {end_date.strftime('%d.%m.%Y')}",
            },
        }
        snap_kwargs = await self._snapshot_kwargs(vacancy_id, vacancy=vacancy)
        self._add(VacancyHistory(
            vacancy_id=vacancy_id,
            user_id=user.id,
            action_type="DELEGATE",
            changes=json.dumps(changes, ensure_ascii=False),
            vacancy_snapshot=vacancy_name,
            **snap_kwargs,
        ))

    async def record_delegation_revoked(
        self,
        vacancy_id: int,
        vacancy_name: str,
        delegated_to_name: str,
        user: User,
        reason: str = "Отозвано",
        vacancy: Optional[Vacancy] = None,
    ) -> None:
        changes = {
            "Временный рекрутер": {"old": delegated_to_name, "new": "—"},
            "Причина":            {"old": "—", "new": reason},
        }
        snap_kwargs = await self._snapshot_kwargs(vacancy_id, vacancy=vacancy)
        self._add(VacancyHistory(
            vacancy_id=vacancy_id,
            user_id=user.id,
            action_type="UNDELEGATE",
            changes=json.dumps(changes, ensure_ascii=False),
            vacancy_snapshot=vacancy_name,
            **snap_kwargs,
        ))

    async def record_report_created(
        self,
        vacancy_id: int,
        vacancy_name: str,
        week_number: int,
        year: int,
        metrics: dict,
        user: User,
        offer_rejection_reason: Optional[str] = None,
        comment: Optional[str] = None,
        old_offer_rejection_reason: Optional[str] = None,
        old_comment: Optional[str] = None,
        vacancy: Optional[Vacancy] = None,
    ) -> None:
        changes: dict = {}
        for field, label in REPORT_FIELD_LABELS.items():
            v = metrics.get(field, 0) or 0
            if v:
                changes[label] = {"old": "—", "new": str(v)}

        norm_old_comment = (old_comment or "").strip() or "—"
        if comment and str(comment).strip():
            changes["Комментарий"] = {"old": norm_old_comment, "new": str(comment).strip()}

        if not changes:
            changes["Неделя"] = {"old": "—", "new": f"Неделя {week_number}, {year}"}

        report_snap = await self._snapshot_kwargs(
            vacancy_id,
            vacancy=vacancy,
            extra={"week_number": week_number, "year": year},
        )
        self._add(VacancyHistory(
            vacancy_id=vacancy_id,
            user_id=user.id,
            action_type="REPORT",
            changes=json.dumps(changes, ensure_ascii=False),
            vacancy_snapshot=vacancy_name,
            **report_snap,
        ))
        logger.debug("history REPORT vacancy_id=%s week=%s/%s", vacancy_id, week_number, year)

        # Track offer rejection reason separately if provided
        if offer_rejection_reason and str(offer_rejection_reason).strip():
            norm_old_reason = (old_offer_rejection_reason or "").strip() or "—"
            rej_snap = await self._snapshot_kwargs(
                vacancy_id,
                vacancy=vacancy,
                extra={
                    "week_number": week_number,
                    "year": year,
                    "stage": "Отказ от оффера",
                    "offer_rejection_reason": str(offer_rejection_reason).strip(),
                },
            )
            self._add(VacancyHistory(
                vacancy_id=vacancy_id,
                user_id=user.id,
                action_type="OFFER_REJECTION",
                changes=json.dumps({
                    "Причина отказа от оффера": {"old": norm_old_reason, "new": str(offer_rejection_reason).strip()},
                    "Неделя": {"old": "—", "new": f"Неделя {week_number}, {year}"},
                }, ensure_ascii=False),
                vacancy_snapshot=vacancy_name,
                **rej_snap,
            ))

    async def record_report_updated(
        self,
        vacancy_id: int,
        vacancy_name: str,
        week_number: int,
        year: int,
        old_metrics: dict,
        new_metrics: dict,
        user: User,
        old_offer_rejection_reason: Optional[str] = None,
        new_offer_rejection_reason: Optional[str] = None,
        old_comment: Optional[str] = None,
        new_comment: Optional[str] = None,
        vacancy: Optional[Vacancy] = None,
    ) -> None:
        changes: dict = {}
        for field, label in REPORT_FIELD_LABELS.items():
            old_v = old_metrics.get(field, 0) or 0
            new_v = new_metrics.get(field, 0) or 0
            if old_v != new_v:
                changes[label] = {"old": str(old_v), "new": str(new_v)}

        norm_old_comment = (old_comment or "").strip()
        norm_new_comment = (new_comment or "").strip()
        if new_comment is not None and norm_new_comment != norm_old_comment:
            changes["Комментарий"] = {
                "old": norm_old_comment or "—",
                "new": norm_new_comment or "—",
            }

        if changes:
            report_snap = await self._snapshot_kwargs(
                vacancy_id,
                vacancy=vacancy,
                extra={"week_number": week_number, "year": year},
            )
            self._add(VacancyHistory(
                vacancy_id=vacancy_id,
                user_id=user.id,
                action_type="REPORT",
                changes=json.dumps(changes, ensure_ascii=False),
                vacancy_snapshot=vacancy_name,
                **report_snap,
            ))

        # Track offer rejection reason separately if changed
        norm_old_reason = (old_offer_rejection_reason or "").strip()
        norm_new_reason = (new_offer_rejection_reason or "").strip()
        if new_offer_rejection_reason is not None and norm_new_reason != norm_old_reason:
            rej_snap = await self._snapshot_kwargs(
                vacancy_id,
                vacancy=vacancy,
                extra={
                    "week_number": week_number,
                    "year": year,
                    "stage": "Отказ от оффера" if norm_new_reason else None,
                    "offer_rejection_reason": norm_new_reason or None,
                },
            )
            self._add(VacancyHistory(
                vacancy_id=vacancy_id,
                user_id=user.id,
                action_type="OFFER_REJECTION",
                changes=json.dumps({
                    "Причина отказа от оффера": {
                        "old": norm_old_reason or "—",
                        "new": norm_new_reason or "—",
                    },
                    "Неделя": {"old": "—", "new": f"Неделя {week_number}, {year}"},
                }, ensure_ascii=False),
                vacancy_snapshot=vacancy_name,
                **rej_snap,
            ))

    @staticmethod
    def build_candidate_event_fields(event) -> dict[str, str]:
        return {
            "Кандидат": getattr(event, "candidate_name", None) or "—",
            "Этап": getattr(event, "stage", None) or "—",
            "Дата события": event.event_date.strftime("%d.%m.%Y") if getattr(event, "event_date", None) else "—",
            "Дата выхода": event.exit_date.strftime("%d.%m.%Y") if getattr(event, "exit_date", None) else "—",
            "Неделя": f"Неделя {event.week_number}, {event.year}",
            "Ответственный рекрутер": getattr(event, "owner_recruiter_name", None) or "—",
            "Дополнительный рекрутер": getattr(event, "co_recruiter_name", None) or "—",
            "Компания кандидата": getattr(event, "candidate_company", None) or "—",
            "ФИО рекомендателя": getattr(event, "recommender_name", None) or "—",
            "Город": getattr(event, "city_text", None) or "—",
            "Источник найма": getattr(event, "source_name", None) or "—",
            "Внутренний перевод": getattr(event, "internal_transfer_name", None) or "—",
            "Зарплата (Gross)": str(event.salary_gross) if getattr(event, "salary_gross", None) is not None else "—",
            "Причина отказа от оффера": (
                (getattr(event, "offer_rejection_reason", None) or "—")
                if getattr(event, "stage", None) == "Отказ от оффера"
                else "—"
            ),
            "Причина отказа финалисту": (
                (getattr(event, "offer_rejection_reason", None) or "—")
                if getattr(event, "stage", None) == "Отказ финалисту"
                else "—"
            ),
            "Комментарий": getattr(event, "comment", None) or "—",
        }

    async def record_candidate_event(
        self,
        vacancy: Optional[Vacancy],
        event,
        user: User,
        *,
        is_update: bool = False,
        old_fields: Optional[dict[str, str]] = None,
        extra_changes: Optional[dict[str, dict[str, str]]] = None,
        extra_context: Optional[dict[str, Any]] = None,
    ) -> None:
        after_fields = self.build_candidate_event_fields(event)
        if is_update:
            before = old_fields or {}
            changes = {
                label: {"old": before.get(label, "—"), "new": new_val}
                for label, new_val in after_fields.items()
                if before.get(label, "—") != new_val
            }
            if extra_changes:
                changes.update(extra_changes)
            if not changes:
                return
        else:
            changes = {
                label: {"old": "—", "new": new_val}
                for label, new_val in after_fields.items()
                if new_val and new_val != "—"
            }
            if extra_changes:
                changes.update(extra_changes)

        extra_snap: dict[str, Any] = {
            "candidate_name": event.candidate_name,
            "owner_recruiter_id": event.owner_recruiter_id,
            "recruiter_name": event.owner_recruiter_name,
            "stage": event.stage,
            "is_offer": event.is_offer,
            "offer_rejection_reason": event.offer_rejection_reason,
            "week_number": event.week_number,
            "year": event.year,
            "event_id": event.id,
        }
        if extra_context:
            extra_snap.update(extra_context)

        snap_kwargs = await self._snapshot_kwargs(
            event.vacancy_id,
            vacancy=vacancy,
            extra=extra_snap,
        )
        self._add(VacancyHistory(
            vacancy_id=event.vacancy_id,
            user_id=user.id,
            action_type="CANDIDATE_EVENT",
            changes=json.dumps(changes, ensure_ascii=False),
            vacancy_snapshot=event.position_name,
            **snap_kwargs,
        ))

                                                                                

    async def get_history(
        self,
        vacancy_id: int,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[VacancyHistory]:
        q = (
            select(VacancyHistory)
            .options(selectinload(VacancyHistory.user))
            .where(VacancyHistory.vacancy_id == vacancy_id)
        )
        try:
            bind = self.db.get_bind()
            is_pg = bind is not None and bind.dialect.name == "postgresql"
        except Exception:
            is_pg = False
        if start_date:
            q = q.where(VacancyHistory.created_at >= local_day_bounds_utc(start_date, True, is_pg))
        if end_date:
            q = q.where(VacancyHistory.created_at <= local_day_bounds_utc(end_date, False, is_pg))
        q = q.order_by(VacancyHistory.created_at.desc())
        result = await self.db.execute(q)
        return result.scalars().all()