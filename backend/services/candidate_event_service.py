from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional, Iterable

from fastapi import HTTPException, status
from sqlalchemy import func, inspect, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models import (
    Dictionary,
    DictionaryType,
    SystemSetting,
    User,
    UserRole,
    Vacancy,
    VacancyCandidateEvent,
    VacancyHistory,
    WeeklyReport,
)
from schemas import (
    CANDIDATE_FINAL_STAGES,
    OFFER_STAGES,
    REPORT_OFFER_MADE_STAGES,
    CandidateEventCreate,
    CandidateEventUpdate,
)
from services.delegation_service import DelegationService
from services.vacancy_snapshot_service import (
    _resolve_history_event_date,
    load_reference_maps,
    local_day_bounds_utc,
    local_today,
    to_local_date,
)

logger = logging.getLogger(__name__)

EMPTY_DISPLAY_VALUES = {"", "-", "—", "none", "null", "undefined"}
HISTORY_ACTION_SORT_LABELS = {
    "CANDIDATE_EVENT": "Кандидат / оффер",
    "OFFER_REJECTION": "Отказ от оффера",
    "UPDATE": "Изменение",
    "REPORT": "Отчёт",
    "CREATE": "Создание",
    "DELETE": "Удаление",
    "DELEGATE": "Делегирование",
    "UNDELEGATE": "Отзыв делегирования",
}
VACANCY_AUTO_SYNC_STAGES = {
    "Преоффер",
    "Согласование фин условий",
    "Проверка СБ",
    "Оффер",
    "Подготовка документов",
    "Выход",
    "Закрыта",
}
ACCEPTED_STAGES = {"Оффер принят", "Подготовка документов", "Выход", "Закрыта"}
REJECTED_STAGES = {"Отказ от оффера", "Отказ финалисту"}
IN_PROGRESS_STAGES = {"Преоффер", "Согласование фин условий", "Проверка СБ", "Оффер"}
ACTIVE_CANDIDATE_VACANCY_STATUSES = {
    "Преоффер",
    "Согласование фин условий",
    "Проверка СБ",
    "Оффер",
    "Подготовка документов",
    "Выход",
}
CANDIDATE_STAGE_PRIORITY: dict[str, int] = {
    "Преоффер": 1,
    "Проверка СБ": 2,
    "Согласование фин условий": 3,
    "Оффер": 4,
    "Оффер принят": 5,
    "Подготовка документов": 6,
    "Выход": 7,
    "Закрыта": 8,
}
AUTO_REJECT_OTHER_CANDIDATES_REASON = "Выбрали другого кандидата"
VALID_CANDIDATE_STAGES = set(CANDIDATE_FINAL_STAGES)


def _effective_offer_made_week(ev: VacancyCandidateEvent) -> Optional[tuple[int, int]]:
    if ev.offer_made_week and ev.offer_made_year:
        return (int(ev.offer_made_week), int(ev.offer_made_year))
    if ev.is_offer or ev.stage in REPORT_OFFER_MADE_STAGES:
        return (int(ev.week_number), int(ev.year))
    return None


def _effective_offer_accepted_week(ev: VacancyCandidateEvent) -> Optional[tuple[int, int]]:
    if ev.stage not in ACCEPTED_STAGES:
        return None
    if ev.offer_accepted_week and ev.offer_accepted_year:
        return (int(ev.offer_accepted_week), int(ev.offer_accepted_year))
    return (int(ev.week_number), int(ev.year))


def _effective_rejected_week(ev: VacancyCandidateEvent) -> Optional[tuple[int, int]]:
    if ev.stage not in REJECTED_STAGES:
        return None
    if ev.rejected_week and ev.rejected_year:
        return (int(ev.rejected_week), int(ev.rejected_year))
    return (int(ev.week_number), int(ev.year))


def _cand_key_for_event(ev: VacancyCandidateEvent) -> str:
    norm = normalize_candidate_name(ev.candidate_name)
    return norm.casefold() if norm else f"__id_{ev.id}"


def _candidate_priority_key(
    ev: VacancyCandidateEvent,
    preferred_event_id: Optional[int] = None,
) -> tuple[int, int, float, int]:
    prio = CANDIDATE_STAGE_PRIORITY.get(ev.stage, 0)
    is_pref = 1 if (preferred_event_id is not None and ev.id == preferred_event_id) else 0
    ts = _dt_sort_key(ev.updated_at or ev.created_at) or 0.0
    return (prio, is_pref, ts, int(ev.id or 0))


def normalize_candidate_stage(stage: Optional[str]) -> str:
    s = (stage or "").strip()
    if s in ("Отказ / снят", "Отказ кандидату"):
        return "Отказ финалисту"
    return s


def _apply_comment_to_vacancy(
    vacancy: Vacancy,
    new_comment: Optional[str],
    old_comment: Optional[str] = None,
) -> None:
    """Перезаписывает поле comment вакансии актуальным комментарием кандидата (старая запись заменяется)."""
    new_clean = _parse_snap_str(new_comment)
    old_clean = _parse_snap_str(old_comment)
    cur_clean = _parse_snap_str(vacancy.comment)

    if old_clean and old_clean == new_clean:
        return

    if new_clean:
        vacancy.comment = new_clean
    elif old_clean and cur_clean == old_clean:
        vacancy.comment = None

_WEEK_LABEL_RE = re.compile(r"Неделя\s+(\d+)\s*,\s*(\d{4})")


def normalize_candidate_name(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    cleaned = " ".join(str(name).strip().split())
    if cleaned.lower() in EMPTY_DISPLAY_VALUES:
        return None
    return cleaned


def _parse_snap_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    if s.lower() in EMPTY_DISPLAY_VALUES:
        return None
    return s


def _parse_snap_int(val: Any) -> int:
    s = _parse_snap_str(val)
    if s is None:
        return 0
    cleaned = re.sub(r"[\s\u00a0₽]+", "", s).replace(",", ".")
    if not cleaned:
        return 0
    try:
        return int(float(cleaned))
    except (ValueError, TypeError, OverflowError):
        return 0


def _parse_optional_snap_int(val: Any) -> Optional[int]:
    s = _parse_snap_str(val)
    if s is None:
        return None
    cleaned = re.sub(r"[\s\u00a0₽]+", "", s).replace(",", ".")
    if not cleaned:
        return None
    try:
        return int(float(cleaned))
    except (ValueError, TypeError, OverflowError):
        return None


def infer_is_offer(stage: str, explicit: Optional[bool] = None) -> bool:
    if explicit is not None:
        return bool(explicit)
    return stage in OFFER_STAGES


def resolve_event_week(event_date: Optional[date] = None) -> tuple[date, int, int]:
    d = event_date or local_today()
    iso = d.isocalendar()
    return d, int(iso[1]), int(iso[0])


def _normalize_sort_order(sort_order: Optional[str]) -> str:
    val = (sort_order or "").strip().lower()
    if val in ("asc", "ascend"):
        return "asc"
    return "desc"


def _ru_sort_key(val: Any) -> Optional[tuple[str, str]]:
    if val is None:
        return None
    s = " ".join(str(val).strip().split())
    if not s or s.casefold() in EMPTY_DISPLAY_VALUES:
        return None
    cf = s.casefold()
    return (cf.replace("ё", "е"), cf)


def _dt_sort_key(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, datetime):
        dt = val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    if isinstance(val, date):
        return datetime(val.year, val.month, val.day, tzinfo=timezone.utc).timestamp()
    return None


def _sort_with_nulls_last(items: list[Any], key_fn, order: str) -> list[Any]:
    present: list[tuple[Any, Any]] = []
    missing: list[Any] = []
    for item in items:
        k = key_fn(item)
        if k is None:
            missing.append(item)
        else:
            present.append((k, item))
    present.sort(key=lambda pair: pair[0], reverse=(order == "desc"))
    return [item for _, item in present] + missing


def _sort_candidate_events(
    rows: list[VacancyCandidateEvent],
    sort_by: Optional[str],
    sort_order: Optional[str],
) -> list[VacancyCandidateEvent]:
    field = (sort_by or "").strip()
    if not field:
        return rows
    order = _normalize_sort_order(sort_order)

    def _vac_code_key(r: VacancyCandidateEvent) -> Optional[tuple[int, Any]]:
        raw = _parse_snap_str(r.vacancy_code or (r.vacancy.vacancy_id if r.vacancy else None))
        if not raw:
            return None
        digits = re.sub(r"\D+", "", raw)
        if digits:
            return (0, int(digits), raw.casefold())
        return (1, raw.casefold())

    key_extractors = {
        "event_date": lambda r: (r.event_date, r.id) if r.event_date is not None else None,
        "candidate_name": lambda r: _ru_sort_key(r.candidate_name),
        "position_name": lambda r: _ru_sort_key(r.position_name),
        "vacancy_code": _vac_code_key,
        "it_role_name": lambda r: _ru_sort_key(
            r.it_role_name
            or (r.vacancy.it_role.value if r.vacancy and r.vacancy.it_role else None)
        ),
        "project_name": lambda r: _ru_sort_key(r.project_name or r.block_name),
        "admin_manager_name": lambda r: _ru_sort_key(
            r.admin_manager_name
            or (r.vacancy.admin_manager.value if r.vacancy and r.vacancy.admin_manager else None)
        ),
        "stage": lambda r: _ru_sort_key(r.stage),
        "offer_rejection_reason": lambda r: _ru_sort_key(r.offer_rejection_reason),
        "owner_recruiter_name": lambda r: _ru_sort_key(r.owner_recruiter_name),
        "comment": lambda r: _ru_sort_key(r.comment),
        "salary_gross": lambda r: r.salary_gross if r.salary_gross is not None else None,
    }
    extractor = key_extractors.get(field)
    if extractor is None:
        return rows
    return _sort_with_nulls_last(rows, extractor, order)


def _sort_history_rows(
    rows: list[dict[str, Any]],
    sort_by: Optional[str],
    sort_order: Optional[str],
) -> list[dict[str, Any]]:
    field = (sort_by or "").strip()
    if not field:
        return rows
    order = _normalize_sort_order(sort_order)

    def _recruiter_author_key(item: dict[str, Any]):
        rec_key = _ru_sort_key(item.get("recruiter_name_snapshot"))
        if rec_key is None:
            return None
        user_obj = item.get("user")
        author_name = user_obj.get("full_name") if isinstance(user_obj, dict) else None
        author_key = _ru_sort_key(author_name) or ("", "")
        return (rec_key, author_key)

    def _created_at_key(item: dict[str, Any]):
        ts = _dt_sort_key(item.get("created_at"))
        if ts is None:
            return None
        return (ts, item.get("id") or 0)

    def _changes_key(item: dict[str, Any]):
        parsed = item.get("changes_parsed")
        if not isinstance(parsed, dict) or len(parsed) == 0:
            return None
        return len(parsed)

    key_extractors = {
        "created_at": _created_at_key,
        "action_type": lambda item: _ru_sort_key(
            HISTORY_ACTION_SORT_LABELS.get(item.get("action_type"), item.get("action_type"))
        ),
        "vacancy_snapshot": lambda item: _ru_sort_key(item.get("vacancy_snapshot")),
        "status_name_snapshot": lambda item: _ru_sort_key(item.get("status_name_snapshot")),
        "candidate_name_snapshot": lambda item: _ru_sort_key(item.get("candidate_name_snapshot")),
        "recruiter_author": _recruiter_author_key,
        "recruiter_name_snapshot": _recruiter_author_key,
        "changes_parsed": _changes_key,
    }
    extractor = key_extractors.get(field)
    if extractor is None:
        return rows
    return _sort_with_nulls_last(rows, extractor, order)


def _iso_week_monday(year: int, week_number: int) -> date:
    jan4 = date(year, 1, 4)
    return jan4 - timedelta(days=jan4.weekday()) + timedelta(weeks=week_number - 1)


def _safe_rel_attr(obj: Any, rel_name: str, attr_name: str = "value") -> Any:
    if obj is None:
        return None
    try:
        state = inspect(obj)
        if rel_name in state.unloaded:
            return None
    except Exception:
        pass
    rel_obj = getattr(obj, rel_name, None)
    if rel_obj is None:
        return None
    return getattr(rel_obj, attr_name, None)


def build_vacancy_context_snapshot(
    vacancy: Optional[Vacancy],
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    ctx: dict[str, Any] = {}
    if vacancy is not None:
        ctx = {
            "vacancy_id": vacancy.id,
            "vacancy_code": vacancy.vacancy_id,
            "position_name": vacancy.position_name,
            "it_role_id": vacancy.it_role_id,
            "it_role_name": _safe_rel_attr(vacancy, "it_role", "value"),
            "project_id": vacancy.project_id,
            "project_name": _safe_rel_attr(vacancy, "project", "value"),
            "block_id": vacancy.block_id,
            "block_name": _safe_rel_attr(vacancy, "block", "value"),
            "status_id": vacancy.status_id,
            "status_name": _safe_rel_attr(vacancy, "status", "value"),
            "recruiter_id": vacancy.recruiter_id,
            "recruiter_name": _safe_rel_attr(vacancy, "recruiter", "full_name"),
            "co_recruiter_id": vacancy.co_recruiter_id,
            "co_recruiter_name": _safe_rel_attr(vacancy, "co_recruiter", "full_name"),
            "admin_manager_name": _safe_rel_attr(vacancy, "admin_manager", "value"),
            "candidate_name": normalize_candidate_name(vacancy.candidate_name),
            "candidate_company": _parse_snap_str(vacancy.candidate_company),
            "source_id": vacancy.source_id,
            "source_name": _safe_rel_attr(vacancy, "source", "value"),
            "salary_gross": vacancy.salary_gross,
            "offer_rejection_reason": _parse_snap_str(vacancy.offer_rejection_reason),
        }
    if extra:
        for k, v in extra.items():
            if v is not None:
                ctx[k] = v
    return ctx


def _strip_nul_recursive(obj: Any) -> Any:
    if isinstance(obj, str):
        return obj.replace("\x00", "")
    if isinstance(obj, dict):
        return {k: _strip_nul_recursive(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_strip_nul_recursive(v) for v in obj]
    return obj


def serialize_context_snapshot(ctx: dict[str, Any]) -> str:
    return json.dumps(_strip_nul_recursive(ctx), ensure_ascii=False, default=str)


def parse_context_snapshot(raw: Optional[str]) -> Optional[dict[str, Any]]:
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        return None


def extract_history_snapshot_columns(
    vacancy: Optional[Vacancy],
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    ctx = build_vacancy_context_snapshot(vacancy, extra=extra)
    if not ctx:
        return {
            "context_snapshot": None,
            "candidate_name_snapshot": None,
            "recruiter_id_snapshot": None,
            "status_name_snapshot": None,
            "project_id_snapshot": None,
        }
    cand = normalize_candidate_name(ctx.get("candidate_name"))
    rec_id = ctx.get("owner_recruiter_id") or ctx.get("recruiter_id")
    status_name = _parse_snap_str(ctx.get("stage") or ctx.get("status_name"))
    proj_id = ctx.get("project_id")
    return {
        "context_snapshot": serialize_context_snapshot(ctx),
        "candidate_name_snapshot": cand,
        "recruiter_id_snapshot": rec_id,
        "status_name_snapshot": status_name,
        "project_id_snapshot": proj_id,
    }


def _normalize_vacancy_code_query(val: Any) -> Optional[str]:
    s = _parse_snap_str(val)
    if not s:
        return None
    cleaned = s.lstrip("#").strip()
    return cleaned or None


def _event_matches_search(ev: VacancyCandidateEvent, q_cf: str) -> bool:
    haystack = [
        ev.candidate_name,
        ev.candidate_company,
        ev.recommender_name,
        ev.city_text,
        ev.vacancy_code,
        ev.position_name,
        ev.it_role_name,
        ev.project_name,
        ev.block_name,
        ev.admin_manager_name,
        ev.owner_recruiter_name,
        ev.co_recruiter_name,
        ev.source_name,
        ev.stage,
        ev.offer_rejection_reason,
        ev.comment,
    ]
    return any(q_cf in str(val).casefold() for val in haystack if val)


def _history_matches_search(
    h: VacancyHistory,
    ctx: Optional[dict[str, Any]],
    q_cf: str,
) -> bool:
    fields = [
        h.vacancy_snapshot,
        h.candidate_name_snapshot,
        h.status_name_snapshot,
        h.changes,
        h.action_type,
        h.user.full_name if h.user else None,
        _safe_rel_attr(h.vacancy, "it_role", "value") if h.vacancy else None,
    ]
    if ctx:
        fields.extend([
            ctx.get("vacancy_code"),
            ctx.get("it_role_name"),
            ctx.get("project_name"),
            ctx.get("block_name"),
            ctx.get("admin_manager_name"),
            ctx.get("recruiter_name"),
            ctx.get("co_recruiter_name"),
            ctx.get("candidate_name"),
            ctx.get("offer_rejection_reason"),
        ])
    return any(q_cf in str(val).casefold() for val in fields if val)


def _is_internal_transfer_source(source_name: Optional[str]) -> bool:
    if not source_name:
        return False
    return "внутренний перевод" in str(source_name).strip().lower()


def _resolve_candidate_action_date(
    req_week: Optional[int],
    req_year: Optional[int],
    explicit_date: Optional[date] = None,
) -> date:
    """
    Определяет дату действия для исторического среза отчётов и status_changed_at:
    - если явно передана event_date -> используем её;
    - если передана отчётная неделя отличная от текущей -> конец прошлой недели (или начало будущей);
    - иначе -> сегодняшняя локальная дата.
    """
    if explicit_date is not None:
        return explicit_date
    today = local_today()
    if req_week and req_year:
        cur_iso = today.isocalendar()
        if int(cur_iso[0]) == int(req_year) and int(cur_iso[1]) == int(req_week):
            return today
        wk_start = _iso_week_monday(int(req_year), int(req_week))
        wk_end = wk_start + timedelta(days=6)
        return wk_end if wk_end < today else wk_start
    return today


def _snapshot_vacancy_card_for_history(vacancy: Optional[Vacancy]) -> dict[str, str]:
    """Снимок полей карточки вакансии в метках HIST_LABEL_TO_SPEC для точного исторического отката."""
    if vacancy is None:
        return {}

    def _fmt_d(val: Any) -> str:
        return val.strftime("%d.%m.%Y") if val else "—"

    city_val = _parse_snap_str(vacancy.city_text) or _safe_rel_attr(vacancy, "city", "value") or "—"
    return {
        "Статус вакансии": _safe_rel_attr(vacancy, "status", "value") or "—",
        "Дата изменения статуса": _fmt_d(vacancy.status_changed_at),
        "Дата закрытия": _fmt_d(vacancy.close_date),
        "ФИО кандидата": _parse_snap_str(vacancy.candidate_name) or "—",
        "Компания кандидата": _parse_snap_str(vacancy.candidate_company) or "—",
        "Источник найма": _safe_rel_attr(vacancy, "source", "value") or "—",
        "Внутренний перевод": _safe_rel_attr(vacancy, "internal_transfer", "value") or "—",
        "Зарплата (Gross)": str(vacancy.salary_gross) if vacancy.salary_gross is not None else "—",
        "ФИО рекомендателя": _parse_snap_str(vacancy.recommender_name) or "—",
        "Город": city_val,
        "Причина отказа от оффера": _parse_snap_str(vacancy.offer_rejection_reason) or "—",
        "Причина отказа финалисту": _parse_snap_str(vacancy.finalist_rejection_reason) or "—",
        "Комментарий": _parse_snap_str(vacancy.comment) or "—",
    }


def _build_vacancy_card_diff(
    before: dict[str, str],
    after: dict[str, str],
) -> dict[str, dict[str, str]]:
    return {
        label: {"old": before.get(label, "—"), "new": after.get(label, "—")}
        for label in after
        if before.get(label, "—") != after.get(label, "—")
    }


class CandidateEventService:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def is_admin(user: User) -> bool:
        return user.role in (UserRole.ADMIN, UserRole.SUPERADMIN)

    async def _is_postgres(self) -> bool:
        try:
            bind = self.db.get_bind()
            return bind is not None and bind.dialect.name == "postgresql"
        except Exception:
            return False

    async def load_vacancy_full(self, vacancy_id: int) -> Optional[Vacancy]:
        result = await self.db.execute(
            select(Vacancy)
            .options(
                selectinload(Vacancy.status),
                selectinload(Vacancy.level),
                selectinload(Vacancy.it_role),
                selectinload(Vacancy.project),
                selectinload(Vacancy.block),
                selectinload(Vacancy.admin_manager),
                selectinload(Vacancy.team_lead),
                selectinload(Vacancy.source),
                selectinload(Vacancy.internal_transfer),
                selectinload(Vacancy.replacement_type),
                selectinload(Vacancy.employment_type),
                selectinload(Vacancy.feasibility),
                selectinload(Vacancy.city),
                selectinload(Vacancy.recruiter),
                selectinload(Vacancy.co_recruiter),
            )
            .where(Vacancy.id == vacancy_id)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def get_accessible_vacancy_ids(self, user: User) -> Optional[set[int]]:
        if self.is_admin(user):
            return None
        own_rows = (
            await self.db.execute(
                select(Vacancy.id).where(
                    or_(
                        Vacancy.recruiter_id == user.id,
                        Vacancy.co_recruiter_id == user.id,
                    )
                )
            )
        ).scalars().all()
        delegated_ids = await DelegationService(self.db).get_delegated_vacancy_ids(user.id)
        return set(own_rows) | set(delegated_ids or [])

    async def ensure_vacancy_write_access(self, vacancy: Vacancy, user: User) -> None:
        if self.is_admin(user):
            return
        if vacancy.recruiter_id == user.id or vacancy.co_recruiter_id == user.id:
            return
        delegated = await DelegationService(self.db).has_delegated_access(vacancy.id, user.id)
        if not delegated:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нет прав на изменение событий по этой вакансии",
            )

    async def ensure_event_write_access(
        self,
        event: VacancyCandidateEvent,
        user: User,
    ) -> None:
        if self.is_admin(user):
            return
        if event.vacancy_id:
            accessible_ids = await self.get_accessible_vacancy_ids(user)
            if accessible_ids and event.vacancy_id in accessible_ids:
                return
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нет прав на редактирование событий по этой вакансии",
            )
        if (
            event.owner_recruiter_id == user.id
            or event.co_recruiter_id == user.id
            or event.created_by_id == user.id
        ):
            return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет прав на редактирование этой записи",
        )

    def _apply_event_scope(
        self,
        stmt,
        user: User,
        accessible_ids: Optional[set[int]],
    ):
        if accessible_ids is None:
            return stmt
        conds = [
            VacancyCandidateEvent.owner_recruiter_id == user.id,
            VacancyCandidateEvent.co_recruiter_id == user.id,
            VacancyCandidateEvent.created_by_id == user.id,
        ]
        if accessible_ids:
            conds.append(VacancyCandidateEvent.vacancy_id.in_(list(accessible_ids)))
        return stmt.where(or_(*conds))

    def _apply_event_sql_filters(
        self,
        stmt,
        *,
        is_postgres: bool,
        search: Optional[str] = None,
        stages: Optional[list[str]] = None,
        is_offer: Optional[bool] = None,
        it_role_id: Optional[int] = None,
        project_id: Optional[int] = None,
        vacancy_id: Optional[int] = None,
        vacancy_code: Optional[str] = None,
        admin_manager: Optional[str] = None,
        owner_recruiter_id: Optional[int] = None,
        rejection_reason: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        week_number: Optional[int] = None,
        year: Optional[int] = None,
        only_with_rejection: bool = False,
    ):
        if stages:
            norm_stages = [normalize_candidate_stage(s) for s in stages if s]
            stmt = stmt.where(VacancyCandidateEvent.stage.in_(norm_stages))
        if is_offer is not None:
            stmt = stmt.where(VacancyCandidateEvent.is_offer == is_offer)
        if it_role_id is not None:
            stmt = stmt.where(VacancyCandidateEvent.vacancy.has(Vacancy.it_role_id == it_role_id))
        if project_id is not None:
            stmt = stmt.where(VacancyCandidateEvent.project_id == project_id)
        if vacancy_id is not None:
            stmt = stmt.where(VacancyCandidateEvent.vacancy_id == vacancy_id)
        if owner_recruiter_id is not None:
            stmt = stmt.where(
                or_(
                    VacancyCandidateEvent.owner_recruiter_id == owner_recruiter_id,
                    VacancyCandidateEvent.co_recruiter_id == owner_recruiter_id,
                )
            )
        if date_from is not None:
            stmt = stmt.where(VacancyCandidateEvent.event_date >= date_from)
        if date_to is not None:
            stmt = stmt.where(VacancyCandidateEvent.event_date <= date_to)
        if week_number is not None:
            stmt = stmt.where(VacancyCandidateEvent.week_number == week_number)
        if year is not None:
            stmt = stmt.where(VacancyCandidateEvent.year == year)
        if only_with_rejection:
            stmt = stmt.where(
                VacancyCandidateEvent.offer_rejection_reason.isnot(None),
                VacancyCandidateEvent.offer_rejection_reason != "",
            )

        if is_postgres:
            code_q = _normalize_vacancy_code_query(vacancy_code)
            if code_q:
                pat = f"%{code_q}%"
                stmt = stmt.where(
                    or_(
                        VacancyCandidateEvent.vacancy_code.ilike(pat),
                        VacancyCandidateEvent.vacancy.has(Vacancy.vacancy_id.ilike(pat)),
                    )
                )
            am_q = _parse_snap_str(admin_manager)
            if am_q:
                am_cf = am_q.casefold()
                stmt = stmt.where(
                    or_(
                        func.lower(VacancyCandidateEvent.admin_manager_name) == am_cf,
                        VacancyCandidateEvent.vacancy.has(
                            Vacancy.admin_manager.has(func.lower(Dictionary.value) == am_cf)
                        ),
                    )
                )
            if rejection_reason:
                pattern = f"%{rejection_reason.strip()}%"
                stmt = stmt.where(VacancyCandidateEvent.offer_rejection_reason.ilike(pattern))
            if search:
                pattern = f"%{search.strip()}%"
                stmt = stmt.where(
                    or_(
                        VacancyCandidateEvent.candidate_name.ilike(pattern),
                        VacancyCandidateEvent.candidate_company.ilike(pattern),
                        VacancyCandidateEvent.recommender_name.ilike(pattern),
                        VacancyCandidateEvent.city_text.ilike(pattern),
                        VacancyCandidateEvent.vacancy_code.ilike(pattern),
                        VacancyCandidateEvent.position_name.ilike(pattern),
                        VacancyCandidateEvent.vacancy.has(
                            Vacancy.it_role.has(Dictionary.value.ilike(pattern))
                        ),
                        VacancyCandidateEvent.project_name.ilike(pattern),
                        VacancyCandidateEvent.block_name.ilike(pattern),
                        VacancyCandidateEvent.owner_recruiter_name.ilike(pattern),
                        VacancyCandidateEvent.offer_rejection_reason.ilike(pattern),
                        VacancyCandidateEvent.comment.ilike(pattern),
                    )
                )
        return stmt

    @staticmethod
    def _compute_summary(rows: Iterable[VacancyCandidateEvent]) -> dict[str, int]:
        total = offers = accepted = rejected = in_progress = 0
        for ev in rows:
            total += 1
            if ev.is_offer:
                offers += 1
            if ev.stage in ACCEPTED_STAGES:
                accepted += 1
            elif ev.stage in REJECTED_STAGES:
                rejected += 1
            elif ev.stage in IN_PROGRESS_STAGES:
                in_progress += 1
        return {
            "total": total,
            "offers": offers,
            "accepted": accepted,
            "rejected": rejected,
            "in_progress": in_progress,
        }

    async def list_events(
        self,
        user: User,
        *,
        search: Optional[str] = None,
        stages: Optional[list[str]] = None,
        is_offer: Optional[bool] = None,
        it_role_id: Optional[int] = None,
        project_id: Optional[int] = None,
        vacancy_id: Optional[int] = None,
        vacancy_code: Optional[str] = None,
        admin_manager: Optional[str] = None,
        owner_recruiter_id: Optional[int] = None,
        rejection_reason: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        week_number: Optional[int] = None,
        year: Optional[int] = None,
        only_with_rejection: bool = False,
        sort_by: Optional[str] = None,
        sort_order: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        accessible_ids = await self.get_accessible_vacancy_ids(user)
        is_pg = await self._is_postgres()

        stmt = select(VacancyCandidateEvent).options(
            selectinload(VacancyCandidateEvent.vacancy).selectinload(Vacancy.admin_manager),
            selectinload(VacancyCandidateEvent.vacancy).selectinload(Vacancy.it_role),
        )
        stmt = self._apply_event_scope(stmt, user, accessible_ids)
        stmt = self._apply_event_sql_filters(
            stmt,
            is_postgres=is_pg,
            search=search,
            stages=stages,
            is_offer=is_offer,
            it_role_id=it_role_id,
            project_id=project_id,
            vacancy_id=vacancy_id,
            vacancy_code=vacancy_code,
            admin_manager=admin_manager,
            owner_recruiter_id=owner_recruiter_id,
            rejection_reason=rejection_reason,
            date_from=date_from,
            date_to=date_to,
            week_number=week_number,
            year=year,
            only_with_rejection=only_with_rejection,
        )
        stmt = stmt.order_by(
            VacancyCandidateEvent.event_date.desc(),
            VacancyCandidateEvent.id.desc(),
        )
        rows = list((await self.db.execute(stmt)).scalars().all())

        if not is_pg:
            code_q = _normalize_vacancy_code_query(vacancy_code)
            if code_q:
                code_cf = code_q.casefold()
                rows = [
                    r for r in rows
                    if (r.vacancy_code and code_cf in r.vacancy_code.casefold())
                    or (r.vacancy and r.vacancy.vacancy_id and code_cf in r.vacancy.vacancy_id.casefold())
                ]
            am_q = _parse_snap_str(admin_manager)
            if am_q:
                am_cf = am_q.casefold()
                rows = [
                    r for r in rows
                    if (r.admin_manager_name and r.admin_manager_name.strip().casefold() == am_cf)
                    or (
                        r.vacancy
                        and r.vacancy.admin_manager
                        and r.vacancy.admin_manager.value
                        and r.vacancy.admin_manager.value.strip().casefold() == am_cf
                    )
                ]
            if rejection_reason:
                rcf = rejection_reason.strip().casefold()
                rows = [
                    r for r in rows
                    if r.offer_rejection_reason and rcf in r.offer_rejection_reason.casefold()
                ]
            if search and search.strip():
                q_cf = search.strip().casefold()
                rows = [r for r in rows if _event_matches_search(r, q_cf)]

        summary = self._compute_summary(rows)
        rows = _sort_candidate_events(rows, sort_by, sort_order)
        total = len(rows)
        paged = rows[skip: skip + limit] if limit > 0 else rows[skip:]
        return {"items": paged, "total": total, "summary": summary}

    async def _resolve_user_name(self, user_id: Optional[int]) -> Optional[str]:
        if not user_id:
            return None
        row = (
            await self.db.execute(select(User.full_name).where(User.id == user_id))
        ).scalar_one_or_none()
        return row

    async def _resolve_dict_value(self, dict_id: Optional[int]) -> Optional[str]:
        if not dict_id:
            return None
        return (
            await self.db.execute(select(Dictionary.value).where(Dictionary.id == dict_id))
        ).scalar_one_or_none()

    async def _resolve_status_dict_id(self, stage: str) -> Optional[int]:
        if stage == "Оффер принят":
            direct = (
                await self.db.execute(
                    select(Dictionary.id).where(
                        Dictionary.type == DictionaryType.VACANCY_STATUS,
                        Dictionary.value == "Оффер принят",
                    )
                )
            ).scalar_one_or_none()
            if direct is not None:
                return direct
            stage = "Оффер"
        if stage not in VACANCY_AUTO_SYNC_STAGES:
            return None
        return (
            await self.db.execute(
                select(Dictionary.id).where(
                    Dictionary.type == DictionaryType.VACANCY_STATUS,
                    Dictionary.value == stage,
                )
            )
        ).scalar_one_or_none()

    async def _resolve_open_status_id(self) -> Optional[int]:
        return (
            await self.db.execute(
                select(Dictionary.id).where(
                    Dictionary.type == DictionaryType.VACANCY_STATUS,
                    Dictionary.value == "Открыта",
                )
            )
        ).scalar_one_or_none()

    async def _sync_vacancy_from_event_payload(
        self,
        vacancy: Vacancy,
        *,
        candidate_name: str,
        candidate_company: Optional[str],
        source_id: Optional[int],
        salary_gross: Optional[int],
        stage: str,
        offer_rejection_reason: Optional[str],
        event_date: date,
        status_change_date: Optional[date] = None,
        exit_date: Optional[date] = None,
        recommender_name: Optional[str] = None,
        city_text: Optional[str] = None,
        internal_transfer_id: Optional[int] = None,
        explicit_fields: Optional[set[str]] = None,
    ) -> None:
        exp = explicit_fields or set()
        effective_status_date = status_change_date or event_date

        if stage in REJECTED_STAGES:
            # При отказе от оффера или отказе финалисту вакансия возвращается в «Открыта»,
            # а поля текущего активного кандидата на карточке очищаются (история остаётся в событиях).
            open_status_id = await self._resolve_open_status_id()
            if open_status_id and vacancy.status_id != open_status_id:
                vacancy.status_id = open_status_id
                vacancy.status_changed_at = local_today()
            vacancy.candidate_name = None
            vacancy.candidate_company = None
            vacancy.recommender_name = None
            vacancy.city_text = None
            vacancy.source_id = None
            vacancy.internal_transfer_id = None
            vacancy.salary_gross = None
            vacancy.close_date = None
            if stage == "Отказ от оффера" and offer_rejection_reason:
                vacancy.offer_rejection_reason = offer_rejection_reason
                vacancy.finalist_rejection_reason = None
            elif stage == "Отказ финалисту" and offer_rejection_reason:
                vacancy.offer_rejection_reason = None
                vacancy.finalist_rejection_reason = offer_rejection_reason
            else:
                vacancy.offer_rejection_reason = None
                vacancy.finalist_rejection_reason = None
            return

        vacancy.candidate_name = candidate_name
        if candidate_company is not None or "candidate_company" in exp:
            vacancy.candidate_company = candidate_company
        if source_id is not None or "source_id" in exp:
            vacancy.source_id = source_id
        if internal_transfer_id is not None or "internal_transfer_id" in exp:
            vacancy.internal_transfer_id = internal_transfer_id
        if salary_gross is not None or "salary_gross" in exp:
            vacancy.salary_gross = salary_gross
        if recommender_name is not None or "recommender_name" in exp:
            vacancy.recommender_name = recommender_name
        if city_text is not None or "city_text" in exp:
            vacancy.city_text = city_text

        vacancy.offer_rejection_reason = None
        vacancy.finalist_rejection_reason = None

        status_dict_id = await self._resolve_status_dict_id(stage)
        if status_dict_id and vacancy.status_id != status_dict_id:
            vacancy.status_id = status_dict_id
            vacancy.status_changed_at = effective_status_date

        if exit_date is not None:
            vacancy.close_date = exit_date
        elif "exit_date" in exp and stage != "Закрыта":
            vacancy.close_date = None
        elif stage == "Закрыта" and not vacancy.close_date:
            vacancy.close_date = effective_status_date

    async def _get_dedup_vacancy_events(self, vacancy_id: int) -> list[VacancyCandidateEvent]:
        all_rows = list(
            (
                await self.db.execute(
                    select(VacancyCandidateEvent)
                    .options(selectinload(VacancyCandidateEvent.vacancy).selectinload(Vacancy.it_role))
                    .where(VacancyCandidateEvent.vacancy_id == vacancy_id)
                    .order_by(VacancyCandidateEvent.id.asc())
                )
            )
            .scalars()
            .all()
        )
        latest_by_cand: dict[str, VacancyCandidateEvent] = {}
        for ev in all_rows:
            latest_by_cand[_cand_key_for_event(ev)] = ev
        return list(latest_by_cand.values())

    async def _sync_vacancy_card_from_all_events(
        self,
        vacancy: Vacancy,
        *,
        trigger_event: Optional[VacancyCandidateEvent] = None,
        status_change_date: Optional[date] = None,
        force_open_if_empty: bool = False,
    ) -> Optional[VacancyCandidateEvent]:
        """
        Синхронизирует карточку вакансии с наиболее продвинутым активным кандидатом.
        Приоритет этапов: Закрыта > Выход > Подготовка документов > Оффер принят >
        Оффер > Согласование фин условий > Проверка СБ > Преоффер.
        Если активных кандидатов не осталось — переводит вакансию в «Открыта» и очищает поля кандидата.
        """
        dedup_events = await self._get_dedup_vacancy_events(vacancy.id)
        active_events = [ev for ev in dedup_events if ev.stage not in REJECTED_STAGES]

        if active_events:
            pref_id = trigger_event.id if (trigger_event and trigger_event.vacancy_id == vacancy.id) else None
            leader = max(active_events, key=lambda e: _candidate_priority_key(e, preferred_event_id=pref_id))
            eff_status_date = status_change_date or leader.event_date or local_today()
            vacancy.candidate_name = leader.candidate_name
            vacancy.candidate_company = leader.candidate_company
            vacancy.source_id = leader.source_id
            vacancy.internal_transfer_id = leader.internal_transfer_id
            vacancy.salary_gross = leader.salary_gross
            vacancy.recommender_name = leader.recommender_name
            vacancy.city_text = leader.city_text
            vacancy.offer_rejection_reason = None
            vacancy.finalist_rejection_reason = None

            status_dict_id = await self._resolve_status_dict_id(leader.stage)
            if status_dict_id and vacancy.status_id != status_dict_id:
                vacancy.status_id = status_dict_id
                vacancy.status_changed_at = eff_status_date

            if leader.exit_date is not None:
                vacancy.close_date = leader.exit_date
            elif leader.stage == "Закрыта":
                if not vacancy.close_date:
                    vacancy.close_date = eff_status_date
            else:
                vacancy.close_date = None
            return leader

        # Активных кандидатов не осталось
        vacancy.candidate_name = None
        vacancy.candidate_company = None
        vacancy.recommender_name = None
        vacancy.city_text = None
        vacancy.source_id = None
        vacancy.internal_transfer_id = None
        vacancy.salary_gross = None
        vacancy.close_date = None

        last_rej: Optional[VacancyCandidateEvent] = None
        if trigger_event is not None and trigger_event.vacancy_id == vacancy.id and trigger_event.stage in REJECTED_STAGES:
            last_rej = trigger_event
        else:
            rejected_events = [ev for ev in dedup_events if ev.stage in REJECTED_STAGES]
            if rejected_events:
                last_rej = max(rejected_events, key=lambda e: int(e.id or 0))

        if last_rej is not None and last_rej.stage == "Отказ от оффера" and last_rej.offer_rejection_reason:
            vacancy.offer_rejection_reason = last_rej.offer_rejection_reason
            vacancy.finalist_rejection_reason = None
        elif last_rej is not None and last_rej.stage == "Отказ финалисту" and last_rej.offer_rejection_reason:
            vacancy.offer_rejection_reason = None
            vacancy.finalist_rejection_reason = last_rej.offer_rejection_reason
        else:
            vacancy.offer_rejection_reason = None
            vacancy.finalist_rejection_reason = None

        cur_status_val = vacancy.status.value if vacancy.status else None
        should_reopen = (
            force_open_if_empty
            or (last_rej is not None and trigger_event is not None and trigger_event.vacancy_id == vacancy.id)
            or cur_status_val in ACTIVE_CANDIDATE_VACANCY_STATUSES
            or cur_status_val == "Закрыта"
        )
        if should_reopen:
            open_status_id = await self._resolve_open_status_id()
            if open_status_id and vacancy.status_id != open_status_id:
                vacancy.status_id = open_status_id
                vacancy.status_changed_at = status_change_date or local_today()
        return None

    async def _auto_reject_other_active_candidates(
        self,
        vacancy: Vacancy,
        winner_event: VacancyCandidateEvent,
        action_week: int,
        action_year: int,
        current_user: User,
    ) -> set[tuple[int, int]]:
        """
        При закрытии вакансии победителем (stage == 'Закрыта') автоматически переводит всех остальных
        активных кандидатов по этой вакансии в «Отказ финалисту» с причиной «Выбрали другого кандидата».
        Возвращает набор затронутых (week_number, year) для пересчёта еженедельных отчётов.
        """
        from services.vacancy_history_service import VacancyHistoryService

        affected_weeks: set[tuple[int, int]] = set()
        dedup_events = await self._get_dedup_vacancy_events(vacancy.id)
        winner_key = _cand_key_for_event(winner_event)
        others = [
            ev
            for ev in dedup_events
            if ev.id != winner_event.id
            and _cand_key_for_event(ev) != winner_key
            and ev.stage not in REJECTED_STAGES
            and ev.stage != "Закрыта"
        ]
        if not others:
            return affected_weeks

        hist = VacancyHistoryService(self.db)
        vacancy_full = await self.load_vacancy_full(vacancy.id) or vacancy

        for ev in others:
            old_fields = VacancyHistoryService.build_candidate_event_fields(ev)
            old_made = _effective_offer_made_week(ev)
            old_acc = _effective_offer_accepted_week(ev)
            old_rej = _effective_rejected_week(ev)

            if old_made:
                affected_weeks.add(old_made)
                ev.offer_made_week, ev.offer_made_year = old_made
            if old_acc:
                affected_weeks.add(old_acc)
            if old_rej:
                affected_weeks.add(old_rej)
            affected_weeks.add((int(ev.week_number), int(ev.year)))

            ev.offer_accepted_week = None
            ev.offer_accepted_year = None
            ev.stage = "Отказ финалисту"
            ev.offer_rejection_reason = AUTO_REJECT_OTHER_CANDIDATES_REASON
            ev.rejected_week = action_week
            ev.rejected_year = action_year
            affected_weeks.add((action_week, action_year))

            await hist.record_candidate_event(
                vacancy=vacancy_full,
                event=ev,
                user=current_user,
                is_update=True,
                old_fields=old_fields,
                extra_context={
                    "action_date": _resolve_candidate_action_date(action_week, action_year).isoformat(),
                },
            )

        await self.db.flush()
        return affected_weeks

    async def _restore_vacancy_from_remaining_events(
        self,
        vacancy: Vacancy,
        *,
        status_change_date: Optional[date] = None,
    ) -> None:
        """Восстанавливает карточку вакансии после переноса кандидата на другую вакансию."""
        await self._sync_vacancy_card_from_all_events(
            vacancy,
            trigger_event=None,
            status_change_date=status_change_date,
            force_open_if_empty=False,
        )

    async def _sync_weekly_report_from_events(
        self,
        vacancy: Vacancy,
        week_number: int,
        year: int,
        event: Optional[VacancyCandidateEvent],
        current_user: User,
        *,
        allow_clear_reason: bool = True,
    ) -> None:
        """
        Автоматизирует и синхронизирует WeeklyReport (offer_made, offer_accepted, offer_rejection_reason)
        и итоговые счётчики Vacancy из событий кандидатов:
        - «Оффер сделан» засчитывается в неделю offer_made_week (не дублируется в последующих неделях и сохраняется при отказе);
        - «Оффер принят» засчитывается в неделю offer_accepted_week (текущую неделю принятия); при последующем отказе списывается обратно в 0;
        - 1 уникальный кандидат = максимум 1 «Оффер сделан» и максимум 1 «Оффер принят».
        """
        all_events = list(
            (
                await self.db.execute(
                    select(VacancyCandidateEvent)
                    .where(VacancyCandidateEvent.vacancy_id == vacancy.id)
                    .order_by(VacancyCandidateEvent.id.asc())
                )
            )
            .scalars()
            .all()
        )

        target_wk = (int(week_number), int(year))
        latest_by_cand: dict[str, VacancyCandidateEvent] = {}
        offered_cands_in_week: set[str] = set()
        for ev in all_events:
            key = _cand_key_for_event(ev)
            latest_by_cand[key] = ev
            made_wk = _effective_offer_made_week(ev)
            if made_wk == target_wk:
                offered_cands_in_week.add(key)

        week_offers = len(offered_cands_in_week)
        week_accepted = sum(
            1
            for e in latest_by_cand.values()
            if _effective_offer_accepted_week(e) == target_wk
        )

        rejected_reasons = list(
            dict.fromkeys(
                e.offer_rejection_reason.strip()
                for e in latest_by_cand.values()
                if e.stage == "Отказ от оффера"
                and _effective_rejected_week(e) == target_wk
                and e.offer_rejection_reason
                and e.offer_rejection_reason.strip()
            )
        )
        week_rejection_reason = ", ".join(rejected_reasons) if rejected_reasons else None

        finalist_rejected_reasons = list(
            dict.fromkeys(
                e.offer_rejection_reason.strip()
                for e in latest_by_cand.values()
                if e.stage == "Отказ финалисту"
                and _effective_rejected_week(e) == target_wk
                and e.offer_rejection_reason
                and e.offer_rejection_reason.strip()
            )
        )
        week_finalist_rejection_reason = (
            ", ".join(finalist_rejected_reasons) if finalist_rejected_reasons else None
        )

        wr_rows = list(
            (
                await self.db.execute(
                    select(WeeklyReport)
                    .where(
                        WeeklyReport.vacancy_id == vacancy.id,
                        WeeklyReport.week_number == week_number,
                        WeeklyReport.year == year,
                    )
                    .order_by(WeeklyReport.id.asc())
                )
            )
            .scalars()
            .all()
        )

        if not wr_rows:
            if (
                week_offers > 0
                or week_accepted > 0
                or week_rejection_reason
                or week_finalist_rejection_reason
            ):
                report_user_id = (
                    current_user.id
                    if current_user.role == UserRole.RECRUITER
                    else (
                        (event.owner_recruiter_id if event else None)
                        or vacancy.recruiter_id
                        or current_user.id
                    )
                )
                self.db.add(
                    WeeklyReport(
                        vacancy_id=vacancy.id,
                        week_number=week_number,
                        year=year,
                        week_start=_iso_week_monday(year, week_number),
                        resumes_sent=0,
                        candidates_agreed=0,
                        interviews_planned=0,
                        interviews_conducted=0,
                        offer_made=week_offers,
                        offer_accepted=week_accepted,
                        offer_rejection_reason=week_rejection_reason,
                        finalist_rejection_reason=week_finalist_rejection_reason,
                        comment=_parse_snap_str(event.comment) if event else None,
                        user_id=report_user_id,
                    )
                )
        else:
            preferred_uid = (event.owner_recruiter_id if event else None) or current_user.id
            target_wr = next((r for r in wr_rows if r.user_id == preferred_uid), None)
            if target_wr is None:
                target_wr = next((r for r in wr_rows if r.user_id == current_user.id), None)
            if target_wr is None:
                target_wr = next((r for r in wr_rows if r.user_id is None), None)
            if target_wr is None:
                target_wr = wr_rows[0]

            if len(wr_rows) == 1:
                target_wr.offer_made = week_offers
                target_wr.offer_accepted = week_accepted
            else:
                other_rows = [r for r in wr_rows if r.id != target_wr.id]
                other_made = sum(r.offer_made or 0 for r in other_rows)
                if other_made <= week_offers:
                    target_wr.offer_made = week_offers - other_made
                else:
                    target_wr.offer_made = 0
                    excess = other_made - week_offers
                    for r in reversed(other_rows):
                        if excess <= 0:
                            break
                        cur_v = r.offer_made or 0
                        dec = min(cur_v, excess)
                        r.offer_made = cur_v - dec
                        excess -= dec

                other_acc = sum(r.offer_accepted or 0 for r in other_rows)
                if other_acc <= week_accepted:
                    target_wr.offer_accepted = week_accepted - other_acc
                else:
                    target_wr.offer_accepted = 0
                    excess = other_acc - week_accepted
                    for r in reversed(other_rows):
                        if excess <= 0:
                            break
                        cur_v = r.offer_accepted or 0
                        dec = min(cur_v, excess)
                        r.offer_accepted = cur_v - dec
                        excess -= dec

            if week_rejection_reason:
                target_wr.offer_rejection_reason = week_rejection_reason
            elif allow_clear_reason:
                for r in wr_rows:
                    r.offer_rejection_reason = None

            if week_finalist_rejection_reason:
                target_wr.finalist_rejection_reason = week_finalist_rejection_reason
            elif allow_clear_reason:
                for r in wr_rows:
                    r.finalist_rejection_reason = None

        await self.db.flush()

        all_totals = (
            await self.db.execute(
                select(
                    func.coalesce(func.sum(WeeklyReport.offer_made), 0),
                    func.coalesce(func.sum(WeeklyReport.offer_accepted), 0),
                ).where(WeeklyReport.vacancy_id == vacancy.id)
            )
        ).one()
        vacancy.offer_made = max(0, int(all_totals[0] or 0))
        vacancy.offer_accepted_cnt = max(0, int(all_totals[1] or 0))

    async def get_latest_candidate_for_vacancy(
        self,
        vacancy_id: int,
        current_user: User,
    ) -> dict[str, Any]:
        vacancy = await self.load_vacancy_full(vacancy_id)
        if not vacancy:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Вакансия не найдена",
            )
        accessible_ids = await self.get_accessible_vacancy_ids(current_user)
        if accessible_ids is not None and vacancy.id not in accessible_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нет доступа к этой вакансии",
            )
        dedup_events = await self._get_dedup_vacancy_events(vacancy_id)
        active_events = [ev for ev in dedup_events if ev.stage not in REJECTED_STAGES]
        if active_events:
            leader = max(active_events, key=lambda e: _candidate_priority_key(e))
            return {"event": leader, "is_active": True}
        latest = max(dedup_events, key=lambda e: int(e.id or 0)) if dedup_events else None
        return {
            "event": latest,
            "is_active": False,
        }

    async def get_report_candidates_for_vacancy(
        self,
        vacancy_id: int,
        current_user: User,
        *,
        week_number: Optional[int] = None,
        year: Optional[int] = None,
    ) -> dict[str, Any]:
        """
        Возвращает список финалистов по вакансии для окна «Редактировать отчёт» и карточки вакансии:
        - при указании week_number/year: все активные финалисты, существовавшие к выбранной неделе
          (тянутся из недели в неделю), + кандидаты с событиями/отказами в этой неделе;
        - без week_number/year: все активные финалисты вакансии.
        Отсортировано: активные по приоритету этапа (ведущий первым), затем отказы.
        """
        vacancy = await self.load_vacancy_full(vacancy_id)
        if not vacancy:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Вакансия не найдена",
            )
        accessible_ids = await self.get_accessible_vacancy_ids(current_user)
        if accessible_ids is not None and vacancy.id not in accessible_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нет доступа к этой вакансии",
            )

        dedup_events = await self._get_dedup_vacancy_events(vacancy_id)
        active_events = [ev for ev in dedup_events if ev.stage not in REJECTED_STAGES]
        active_sorted = sorted(active_events, key=lambda e: _candidate_priority_key(e), reverse=True)
        leading_event_id = active_sorted[0].id if active_sorted else None

        if week_number is None or year is None:
            return {
                "items": active_sorted,
                "active_count": len(active_sorted),
                "leading_event_id": leading_event_id,
            }

        target_ym = (int(year), int(week_number))
        target_wk = (int(week_number), int(year))

        visible_active: list[VacancyCandidateEvent] = []
        visible_rejected: list[VacancyCandidateEvent] = []

        for ev in dedup_events:
            created_ym = (int(ev.year), int(ev.week_number))
            in_week = (
                created_ym == target_ym
                or _effective_offer_made_week(ev) == target_wk
                or _effective_offer_accepted_week(ev) == target_wk
                or _effective_rejected_week(ev) == target_wk
            )
            if ev.stage not in REJECTED_STAGES:
                if created_ym <= target_ym or in_week:
                    visible_active.append(ev)
            else:
                if in_week:
                    visible_rejected.append(ev)

        visible_active.sort(key=lambda e: _candidate_priority_key(e), reverse=True)
        visible_rejected.sort(key=lambda e: int(e.id or 0), reverse=True)

        return {
            "items": [*visible_active, *visible_rejected],
            "active_count": len(visible_active),
            "leading_event_id": visible_active[0].id if visible_active else None,
        }

    _CLOSE_PATCH_FIELDS = (
        "block_id",
        "it_role_id",
        "level_id",
        "employment_type_id",
        "replacement_type_id",
        "ex_employee_name",
        "project_id",
    )

    async def _compute_vacancy_funnel_alignment(self, vacancy_id: int) -> dict[str, Any]:
        """
        Рассчитывает текущую накопленную воронку по отчётам вакансии и минимальное
        выравнивание при переходе в «Закрыта»:
        1) При нулевой воронке (0 собеседований) — дотягиваем минимум до 1 / 1 / 1.
        2) Резюме одобрено < Собеседования (факт) -> дотягиваем одобрено до собеседований (если больше — не трогаем).
        3) Передано заказчику < Резюме одобрено -> дотягиваем передано до одобрено (если больше — не трогаем).
        """
        row = (
            await self.db.execute(
                select(
                    func.coalesce(func.sum(WeeklyReport.resumes_sent), 0),
                    func.coalesce(func.sum(WeeklyReport.candidates_agreed), 0),
                    func.coalesce(func.sum(WeeklyReport.interviews_conducted), 0),
                ).where(WeeklyReport.vacancy_id == vacancy_id)
            )
        ).one()
        cur_s = max(0, int(row[0] or 0))
        cur_a = max(0, int(row[1] or 0))
        cur_i = max(0, int(row[2] or 0))

        target_i = max(cur_i, 1)
        target_a = max(cur_a, target_i)
        target_s = max(cur_s, target_a)

        delta_i = target_i - cur_i
        delta_a = target_a - cur_a
        delta_s = target_s - cur_s

        return {
            "current": {
                "resumes_sent": cur_s,
                "candidates_agreed": cur_a,
                "interviews_conducted": cur_i,
            },
            "target": {
                "resumes_sent": target_s,
                "candidates_agreed": target_a,
                "interviews_conducted": target_i,
            },
            "delta": {
                "resumes_sent": delta_s,
                "candidates_agreed": delta_a,
                "interviews_conducted": delta_i,
            },
            "needs_alignment": bool(delta_s > 0 or delta_a > 0 or delta_i > 0),
            "is_zero_funnel": bool(cur_s == 0 and cur_a == 0 and cur_i == 0),
        }

    async def _compute_missing_close_vacancy_fields(self, vacancy: Vacancy) -> list[str]:
        missing: list[str] = []
        if not vacancy.block_id:
            missing.append("block_id")
        if not vacancy.it_role_id:
            missing.append("it_role_id")
        if not vacancy.level_id:
            missing.append("level_id")
        if not vacancy.employment_type_id:
            missing.append("employment_type_id")
        if not vacancy.replacement_type_id:
            missing.append("replacement_type_id")
        else:
            rep_val = (
                vacancy.replacement_type.value
                if vacancy.replacement_type
                else await self._resolve_dict_value(vacancy.replacement_type_id)
            )
            if (rep_val or "").strip().lower() == "замена" and not (vacancy.ex_employee_name or "").strip():
                missing.append("ex_employee_name")
        if not vacancy.project_id:
            missing.append("project_id")
        return missing

    async def get_close_check_for_vacancy(
        self,
        vacancy_id: int,
        current_user: User,
    ) -> dict[str, Any]:
        vacancy = await self.load_vacancy_full(vacancy_id)
        if not vacancy:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Вакансия не найдена",
            )
        await self.ensure_vacancy_write_access(vacancy, current_user)
        missing_vac = await self._compute_missing_close_vacancy_fields(vacancy)
        funnel = await self._compute_vacancy_funnel_alignment(vacancy.id)
        return {
            "vacancy": {
                "id": vacancy.id,
                "vacancy_id": vacancy.vacancy_id,
                "position_name": vacancy.position_name,
                "block_id": vacancy.block_id,
                "it_role_id": vacancy.it_role_id,
                "level_id": vacancy.level_id,
                "employment_type_id": vacancy.employment_type_id,
                "replacement_type_id": vacancy.replacement_type_id,
                "replacement_type_name": vacancy.replacement_type.value if vacancy.replacement_type else None,
                "ex_employee_name": vacancy.ex_employee_name,
                "project_id": vacancy.project_id,
            },
            "missing_vacancy_fields": missing_vac,
            "funnel": funnel,
        }

    async def _apply_close_vacancy_patch_and_validate(
        self,
        *,
        vacancy: Vacancy,
        vacancy_patch: Optional[dict[str, Any]],
        enforce_close_validation: bool,
        cand_name: Optional[str],
        source_id: Optional[int],
        source_name: Optional[str],
        internal_transfer_id: Optional[int],
        salary_gross: Optional[int],
        candidate_company: Optional[str],
        city_text: Optional[str],
        exit_date: Optional[date],
        current_user: User,
    ) -> None:
        before_patch_snap: Optional[dict[str, Any]] = None
        patched_changed = False
        if vacancy_patch:
            from services.vacancy_history_service import VacancyHistoryService
            _hist_svc = VacancyHistoryService(self.db)
            before_patch_snap = _hist_svc.snapshot(vacancy)
            vid = vacancy.id
            for fkey in self._CLOSE_PATCH_FIELDS:
                if fkey not in vacancy_patch:
                    continue
                new_val = vacancy_patch[fkey]
                if fkey == "ex_employee_name":
                    new_val = _parse_snap_str(new_val)
                elif new_val in ("", None):
                    new_val = None
                else:
                    new_val = int(new_val)
                if getattr(vacancy, fkey, None) != new_val:
                    setattr(vacancy, fkey, new_val)
                    patched_changed = True
            if patched_changed:
                await self.db.flush()
                self.db.expire(vacancy)
                reloaded = await self.load_vacancy_full(vid)
                if reloaded is not None:
                    vacancy = reloaded

        if enforce_close_validation:
            missing_labels: list[str] = []
            if not (cand_name or "").strip():
                missing_labels.append("ФИО кандидата")
            if not source_id:
                missing_labels.append("Источник найма")
            elif _is_internal_transfer_source(source_name) and not internal_transfer_id:
                missing_labels.append("Тип внутреннего перевода")
            if not salary_gross or int(salary_gross) <= 0:
                missing_labels.append("Зарплата (Gross)")
            if not (candidate_company or "").strip():
                missing_labels.append("Компания кандидата")
            if not (city_text or "").strip():
                missing_labels.append("Город")
            if not exit_date:
                missing_labels.append("Дата выхода")

            vac_field_labels = {
                "block_id": "ИТ-блок",
                "it_role_id": "ИТ-роль",
                "level_id": "Уровень",
                "employment_type_id": "Вид занятости",
                "replacement_type_id": "Тип вакансии (Новая / Замена)",
                "ex_employee_name": "ФИО бывшего сотрудника",
                "project_id": "Проект",
            }
            missing_vac = await self._compute_missing_close_vacancy_fields(vacancy)
            for key in missing_vac:
                missing_labels.append(vac_field_labels.get(key, key))

            if missing_labels:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Для закрытия вакансии заполните обязательные поля: {', '.join(missing_labels)}",
                )

        if patched_changed and before_patch_snap is not None:
            from services.vacancy_history_service import VacancyHistoryService
            await VacancyHistoryService(self.db).record_update(before_patch_snap, vacancy, current_user)

    async def _auto_level_funnel_on_close(
        self,
        *,
        vacancy: Vacancy,
        action_week: int,
        action_year: int,
        funnel_adjustment: Optional[dict[str, int]],
        current_user: User,
    ) -> dict[str, int]:
        alignment = await self._compute_vacancy_funnel_alignment(vacancy.id)
        cur = alignment["current"]
        req = alignment["delta"]

        adj_i = req["interviews_conducted"]
        adj_a = req["candidates_agreed"]
        adj_s = req["resumes_sent"]

        if isinstance(funnel_adjustment, dict):
            user_i = max(0, int(funnel_adjustment.get("interviews_conducted") or 0))
            user_a = max(0, int(funnel_adjustment.get("candidates_agreed") or 0))
            user_s = max(0, int(funnel_adjustment.get("resumes_sent") or 0))
            adj_i = max(adj_i, user_i)
            adj_a = max(adj_a, user_a)
            adj_s = max(adj_s, user_s)
            # Гарантируем монотонность: передано >= одобрено >= собеседования >= 1
            final_i = cur["interviews_conducted"] + adj_i
            if cur["candidates_agreed"] + adj_a < final_i:
                adj_a = final_i - cur["candidates_agreed"]
            final_a = cur["candidates_agreed"] + adj_a
            if cur["resumes_sent"] + adj_s < final_a:
                adj_s = final_a - cur["resumes_sent"]

        if adj_s <= 0 and adj_a <= 0 and adj_i <= 0:
            return {"resumes_sent": 0, "candidates_agreed": 0, "interviews_conducted": 0}

        rep = (
            await self.db.execute(
                select(WeeklyReport)
                .where(
                    WeeklyReport.vacancy_id == vacancy.id,
                    WeeklyReport.week_number == action_week,
                    WeeklyReport.year == action_year,
                )
                .order_by(WeeklyReport.id.desc())
            )
        ).scalars().first()

        if rep is None:
            rep = WeeklyReport(
                vacancy_id=vacancy.id,
                week_number=action_week,
                year=action_year,
                week_start=_iso_week_monday(action_year, action_week),
                report_date=datetime.now(timezone.utc),
                user_id=current_user.id,
                resumes_sent=adj_s,
                candidates_agreed=adj_a,
                interviews_conducted=adj_i,
                interviews_planned=0,
                offer_made=0,
                offer_accepted=0,
            )
            self.db.add(rep)
        else:
            rep.resumes_sent = (rep.resumes_sent or 0) + adj_s
            rep.candidates_agreed = (rep.candidates_agreed or 0) + adj_a
            rep.interviews_conducted = (rep.interviews_conducted or 0) + adj_i

        await self.db.flush()

        # Синхронизируем итоговые счётчики на карточке вакансии
        tot_row = (
            await self.db.execute(
                select(
                    func.coalesce(func.sum(WeeklyReport.resumes_sent), 0),
                    func.coalesce(func.sum(WeeklyReport.candidates_agreed), 0),
                    func.coalesce(func.sum(WeeklyReport.interviews_conducted), 0),
                ).where(WeeklyReport.vacancy_id == vacancy.id)
            )
        ).one()
        vacancy.resumes_sent_cnt = int(tot_row[0] or 0)
        vacancy.candidates_agreed_cnt = int(tot_row[1] or 0)
        vacancy.interviews_conducted_cnt = int(tot_row[2] or 0)

        # Фиксируем автовыравнивание в Истории изменений
        from services.vacancy_history_service import VacancyHistoryService
        changes_map: dict[str, dict[str, Any]] = {}
        if adj_s > 0:
            changes_map["Автовыравнивание: Передано заказчику"] = {
                "old": cur["resumes_sent"],
                "new": f"{cur['resumes_sent'] + adj_s} (+{adj_s})",
            }
        if adj_a > 0:
            changes_map["Автовыравнивание: Резюме одобрено"] = {
                "old": cur["candidates_agreed"],
                "new": f"{cur['candidates_agreed'] + adj_a} (+{adj_a})",
            }
        if adj_i > 0:
            changes_map["Автовыравнивание: Собеседования (факт)"] = {
                "old": cur["interviews_conducted"],
                "new": f"{cur['interviews_conducted'] + adj_i} (+{adj_i})",
            }
        hist_svc = VacancyHistoryService(self.db)
        snap = await hist_svc._snapshot_kwargs(
            vacancy.id,
            vacancy=vacancy,
            extra={"week_number": action_week, "year": action_year},
        )
        self.db.add(
            VacancyHistory(
                vacancy_id=vacancy.id,
                user_id=current_user.id,
                action_type="REPORT",
                changes=json.dumps(changes_map, ensure_ascii=False),
                vacancy_snapshot=vacancy.position_name,
                **snap,
            )
        )
        await self.db.flush()
        return {"resumes_sent": adj_s, "candidates_agreed": adj_a, "interviews_conducted": adj_i}

    async def create_event(
        self,
        payload: CandidateEventCreate,
        current_user: User,
    ) -> VacancyCandidateEvent:
        stage = normalize_candidate_stage(payload.stage)
        if stage not in VALID_CANDIDATE_STAGES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Недопустимый этап кандидата: {stage}",
            )
        cand_name = normalize_candidate_name(payload.candidate_name)
        if not cand_name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Укажите ФИО кандидата",
            )

        vacancy = await self.load_vacancy_full(payload.vacancy_id)
        if not vacancy:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Вакансия не найдена",
            )
        await self.ensure_vacancy_write_access(vacancy, current_user)

        vac_status_val = vacancy.status.value if vacancy.status else None
        if vac_status_val in ("Hold", "Отмена"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Нельзя добавлять кандидата для вакансии в статусе «{vac_status_val}»",
            )
        if current_user.role == UserRole.RECRUITER and vac_status_val == "Закрыта":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нельзя добавлять кандидата для закрытой вакансии",
            )

        if current_user.role == UserRole.RECRUITER:
            # Рекрутер не может назначать другого ответственного или доп. рекрутера на событие
            owner_rec_id = current_user.id
            co_rec_id = vacancy.co_recruiter_id
        else:
            owner_rec_id = payload.owner_recruiter_id if payload.owner_recruiter_id is not None else vacancy.recruiter_id
            co_rec_id = payload.co_recruiter_id if payload.co_recruiter_id is not None else vacancy.co_recruiter_id
        owner_rec_name = await self._resolve_user_name(owner_rec_id)
        if owner_rec_id is not None and owner_rec_name is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Ответственный рекрутер не найден",
            )
        co_rec_name = (
            await self._resolve_user_name(co_rec_id)
            if co_rec_id != vacancy.co_recruiter_id
            else (vacancy.co_recruiter.full_name if vacancy.co_recruiter else None)
        )

        fields_set = payload.model_fields_set
        existing_vac_cand = normalize_candidate_name(vacancy.candidate_name)
        inherit_from_vac = (
            existing_vac_cand is None
            or existing_vac_cand.casefold() == cand_name.casefold()
        )
        src_id = (
            payload.source_id
            if "source_id" in fields_set
            else (vacancy.source_id if inherit_from_vac else None)
        )
        src_name = (
            await self._resolve_dict_value(src_id)
            if src_id != vacancy.source_id
            else (vacancy.source.value if vacancy.source else None)
        )
        if _is_internal_transfer_source(src_name):
            itr_id = (
                payload.internal_transfer_id
                if "internal_transfer_id" in fields_set
                else (vacancy.internal_transfer_id if inherit_from_vac else None)
            )
            itr_name = (
                await self._resolve_dict_value(itr_id)
                if itr_id != vacancy.internal_transfer_id
                else (vacancy.internal_transfer.value if vacancy.internal_transfer else None)
            )
        else:
            itr_id = None
            itr_name = None
        sal_val = (
            payload.salary_gross
            if "salary_gross" in fields_set
            else (vacancy.salary_gross if inherit_from_vac else None)
        )
        rec_name_val = (
            _parse_snap_str(payload.recommender_name)
            if "recommender_name" in fields_set
            else (_parse_snap_str(vacancy.recommender_name) if inherit_from_vac else None)
        )
        city_val = (
            _parse_snap_str(payload.city_text)
            if "city_text" in fields_set
            else (_parse_snap_str(vacancy.city_text) if inherit_from_vac else None)
        )

        if payload.report_week_number and payload.report_year:
            week_num = int(payload.report_week_number)
            yr = int(payload.report_year)
            if payload.event_date:
                ev_date = payload.event_date
            else:
                today = local_today()
                cur_iso = today.isocalendar()
                if int(cur_iso[0]) == yr and int(cur_iso[1]) == week_num:
                    ev_date = today
                else:
                    ev_date = _iso_week_monday(yr, week_num) + timedelta(days=4)
        else:
            ev_date, week_num, yr = resolve_event_week(payload.event_date)

        exit_dt = payload.exit_date
        is_offer_val = infer_is_offer(stage, payload.is_offer)
        comment_clean = _parse_snap_str(payload.comment)

        if stage == "Закрыта" and payload.sync_vacancy_card:
            await self._apply_close_vacancy_patch_and_validate(
                vacancy=vacancy,
                vacancy_patch=payload.vacancy_patch,
                enforce_close_validation=bool(payload.enforce_close_validation),
                cand_name=cand_name,
                source_id=src_id,
                source_name=src_name,
                internal_transfer_id=itr_id,
                salary_gross=sal_val,
                candidate_company=_parse_snap_str(payload.candidate_company),
                city_text=city_val,
                exit_date=exit_dt,
                current_user=current_user,
            )
            vacancy = await self.load_vacancy_full(vacancy.id) or vacancy

        offer_made_wk = week_num if (is_offer_val or stage in REPORT_OFFER_MADE_STAGES) else None
        offer_made_yr = yr if offer_made_wk is not None else None
        offer_acc_wk = week_num if stage in ACCEPTED_STAGES else None
        offer_acc_yr = yr if offer_acc_wk is not None else None
        rej_wk = week_num if stage in REJECTED_STAGES else None
        rej_yr = yr if rej_wk is not None else None

        event = VacancyCandidateEvent(
            vacancy_id=vacancy.id,
            vacancy_code=vacancy.vacancy_id,
            position_name=vacancy.position_name,
            project_id=vacancy.project_id,
            project_name=vacancy.project.value if vacancy.project else None,
            block_id=vacancy.block_id,
            block_name=vacancy.block.value if vacancy.block else None,
            admin_manager_name=vacancy.admin_manager.value if vacancy.admin_manager else None,
            candidate_name=cand_name,
            candidate_company=_parse_snap_str(payload.candidate_company),
            recommender_name=rec_name_val,
            city_text=city_val,
            source_id=src_id,
            source_name=src_name,
            internal_transfer_id=itr_id,
            internal_transfer_name=itr_name,
            salary_gross=sal_val,
            owner_recruiter_id=owner_rec_id,
            owner_recruiter_name=owner_rec_name,
            co_recruiter_id=co_rec_id,
            co_recruiter_name=co_rec_name,
            stage=stage,
            is_offer=is_offer_val,
            offer_rejection_reason=(
                _parse_snap_str(payload.offer_rejection_reason)
                if stage in REJECTED_STAGES
                else None
            ),
            event_date=ev_date,
            exit_date=exit_dt,
            week_number=week_num,
            year=yr,
            offer_made_week=offer_made_wk,
            offer_made_year=offer_made_yr,
            offer_accepted_week=offer_acc_wk,
            offer_accepted_year=offer_acc_yr,
            rejected_week=rej_wk,
            rejected_year=rej_yr,
            comment=comment_clean,
            created_by_id=current_user.id,
            created_by_name=current_user.full_name,
            is_migrated=False,
        )
        self.db.add(event)
        await self.db.flush()

        before_card = _snapshot_vacancy_card_for_history(vacancy)
        extra_weeks_to_sync: set[tuple[int, int]] = set()
        if payload.sync_vacancy_card:
            if stage == "Закрыта":
                extra_weeks_to_sync |= await self._auto_reject_other_active_candidates(
                    vacancy, event, week_num, yr, current_user
                )
            await self._sync_vacancy_card_from_all_events(
                vacancy,
                trigger_event=event,
                status_change_date=ev_date,
            )
            _apply_comment_to_vacancy(vacancy, comment_clean, old_comment=None)
            await self.db.flush()

            weeks_to_sync = {(week_num, yr)} | extra_weeks_to_sync
            for sync_wk, sync_yr in sorted(weeks_to_sync, key=lambda pair: (pair[1], pair[0])):
                await self._sync_weekly_report_from_events(
                    vacancy,
                    sync_wk,
                    sync_yr,
                    event if (sync_wk == week_num and sync_yr == yr) else None,
                    current_user,
                )
            if stage == "Закрыта":
                await self._auto_level_funnel_on_close(
                    vacancy=vacancy,
                    action_week=week_num,
                    action_year=yr,
                    funnel_adjustment=payload.funnel_adjustment,
                    current_user=current_user,
                )
            await self.db.flush()

        from services.vacancy_history_service import VacancyHistoryService
        hist = VacancyHistoryService(self.db)
        vacancy_reloaded = await self.load_vacancy_full(vacancy.id)
        after_card = _snapshot_vacancy_card_for_history(vacancy_reloaded or vacancy)
        card_diff = _build_vacancy_card_diff(before_card, after_card) if payload.sync_vacancy_card else {}
        create_extra_ctx: dict[str, Any] = {"action_date": ev_date.isoformat()}
        if card_diff:
            create_extra_ctx["vacancy_card_diff"] = card_diff
        await hist.record_candidate_event(
            vacancy=vacancy_reloaded or vacancy,
            event=event,
            user=current_user,
            is_update=False,
            extra_context=create_extra_ctx,
        )

        await self.db.commit()
        reloaded = (
            await self.db.execute(
                select(VacancyCandidateEvent)
                .options(selectinload(VacancyCandidateEvent.vacancy).selectinload(Vacancy.it_role))
                .where(VacancyCandidateEvent.id == event.id)
            )
        ).scalar_one_or_none()
        return reloaded or event

    async def update_event(
        self,
        event_id: int,
        payload: CandidateEventUpdate,
        current_user: User,
    ) -> VacancyCandidateEvent:
        event = (
            await self.db.execute(
                select(VacancyCandidateEvent).where(VacancyCandidateEvent.id == event_id)
            )
        ).scalar_one_or_none()
        if not event:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Событие кандидата не найдено",
            )
        await self.ensure_event_write_access(event, current_user)

        from services.vacancy_history_service import VacancyHistoryService
        old_fields = VacancyHistoryService.build_candidate_event_fields(event)
        old_vacancy_id = event.vacancy_id
        old_event_date = event.event_date
        old_week = int(event.week_number)
        old_year = int(event.year)
        old_stage = event.stage
        old_made_wk = _effective_offer_made_week(event)
        old_acc_wk = _effective_offer_accepted_week(event)
        old_rej_wk = _effective_rejected_week(event)
        old_comment = event.comment
        old_vac_label = f"#{event.vacancy_code or event.vacancy_id} {event.position_name}" if event.vacancy_id else "—"

        update_data = payload.model_dump(exclude_unset=True)
        sync_card = bool(update_data.pop("sync_vacancy_card", True))
        target_vacancy_id = update_data.pop("vacancy_id", None)
        req_report_week = update_data.pop("report_week_number", None)
        req_report_year = update_data.pop("report_year", None)
        req_vacancy_patch = update_data.pop("vacancy_patch", None)
        req_funnel_adjustment = update_data.pop("funnel_adjustment", None)
        req_enforce_close_validation = bool(update_data.pop("enforce_close_validation", False))

        if current_user.role == UserRole.RECRUITER:
            # Рекрутер не может менять ответственного или доп. рекрутера на событии кандидата
            update_data.pop("owner_recruiter_id", None)
            update_data.pop("co_recruiter_id", None)

        old_vacancy = await self.load_vacancy_full(old_vacancy_id) if old_vacancy_id else None
        if old_vacancy is not None:
            old_vac_status_val = old_vacancy.status.value if old_vacancy.status else None
            if old_vac_status_val in ("Hold", "Отмена"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Нельзя редактировать кандидата для вакансии в статусе «{old_vac_status_val}»",
                )
            if current_user.role == UserRole.RECRUITER and old_vac_status_val == "Закрыта":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Нельзя редактировать кандидата для закрытой вакансии",
                )
        transferred = target_vacancy_id is not None and target_vacancy_id != old_vacancy_id
        new_vacancy = old_vacancy
        if transferred:
            new_vacancy = await self.load_vacancy_full(target_vacancy_id)
            if not new_vacancy:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Целевая вакансия не найдена",
                )
            await self.ensure_vacancy_write_access(new_vacancy, current_user)
            new_vac_status_val = new_vacancy.status.value if new_vacancy.status else None
            if new_vac_status_val in ("Hold", "Отмена"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Нельзя перенести кандидата в вакансию со статусом «{new_vac_status_val}»",
                )
            if current_user.role == UserRole.RECRUITER and new_vac_status_val == "Закрыта":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Нельзя перенести кандидата в закрытую вакансию",
                )

        if "candidate_name" in update_data:
            cand_name = normalize_candidate_name(update_data["candidate_name"])
            if not cand_name:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="ФИО кандидата не может быть пустым",
                )
            event.candidate_name = cand_name

        if "candidate_company" in update_data:
            event.candidate_company = _parse_snap_str(update_data["candidate_company"])
        if "recommender_name" in update_data:
            event.recommender_name = _parse_snap_str(update_data["recommender_name"])
        if "city_text" in update_data:
            event.city_text = _parse_snap_str(update_data["city_text"])
        if "salary_gross" in update_data:
            event.salary_gross = update_data["salary_gross"]
        if "comment" in update_data:
            event.comment = _parse_snap_str(update_data["comment"])
        if "offer_rejection_reason" in update_data:
            event.offer_rejection_reason = _parse_snap_str(update_data["offer_rejection_reason"])
        if "exit_date" in update_data:
            event.exit_date = update_data["exit_date"]

        if "source_id" in update_data:
            event.source_id = update_data["source_id"]
            event.source_name = await self._resolve_dict_value(event.source_id)

        if "internal_transfer_id" in update_data:
            event.internal_transfer_id = update_data["internal_transfer_id"]
            event.internal_transfer_name = await self._resolve_dict_value(event.internal_transfer_id)

        if not _is_internal_transfer_source(event.source_name):
            event.internal_transfer_id = None
            event.internal_transfer_name = None

        if "owner_recruiter_id" in update_data:
            rec_id = update_data["owner_recruiter_id"]
            rec_name = await self._resolve_user_name(rec_id)
            if rec_id is not None and rec_name is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Рекрутер не найден")
            event.owner_recruiter_id = rec_id
            event.owner_recruiter_name = rec_name

        if "co_recruiter_id" in update_data:
            co_id = update_data["co_recruiter_id"]
            event.co_recruiter_id = co_id
            event.co_recruiter_name = await self._resolve_user_name(co_id)

        if "stage" in update_data and update_data["stage"] is not None:
            new_stage = normalize_candidate_stage(update_data["stage"])
            if new_stage not in VALID_CANDIDATE_STAGES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Недопустимый этап кандидата: {new_stage}",
                )
            event.stage = new_stage
            if "is_offer" not in update_data:
                event.is_offer = bool(event.is_offer) or (new_stage in REPORT_OFFER_MADE_STAGES)

        if "is_offer" in update_data and update_data["is_offer"] is not None:
            event.is_offer = bool(update_data["is_offer"])

        if event.stage not in REJECTED_STAGES:
            event.offer_rejection_reason = None

        event_date_changed = False
        if "event_date" in update_data and update_data["event_date"] is not None:
            ev_date, week_num, yr = resolve_event_week(update_data["event_date"])
            event_date_changed = (week_num != old_week or yr != old_year)
            event.event_date = ev_date
            event.week_number = week_num
            event.year = yr

        if req_report_week and req_report_year:
            action_week, action_year = int(req_report_week), int(req_report_year)
        else:
            action_week, action_year = int(event.week_number), int(event.year)

        # Обновляем недели ключевых вех кандидата (без дублирования offer_made между неделями)
        if old_made_wk is not None:
            if event_date_changed and old_made_wk == (old_week, old_year):
                event.offer_made_week = int(event.week_number)
                event.offer_made_year = int(event.year)
            else:
                event.offer_made_week, event.offer_made_year = old_made_wk
        elif event.is_offer or event.stage in REPORT_OFFER_MADE_STAGES:
            event.offer_made_week = action_week
            event.offer_made_year = action_year

        if event.stage in ACCEPTED_STAGES:
            if old_acc_wk is not None:
                if event_date_changed and old_acc_wk == (old_week, old_year):
                    event.offer_accepted_week = int(event.week_number)
                    event.offer_accepted_year = int(event.year)
                else:
                    event.offer_accepted_week, event.offer_accepted_year = old_acc_wk
            else:
                event.offer_accepted_week = action_week
                event.offer_accepted_year = action_year
        else:
            event.offer_accepted_week = None
            event.offer_accepted_year = None

        if event.stage in REJECTED_STAGES:
            if old_rej_wk is not None and old_stage == event.stage and not event_date_changed:
                event.rejected_week, event.rejected_year = old_rej_wk
            else:
                event.rejected_week = action_week
                event.rejected_year = action_year
        else:
            event.rejected_week = None
            event.rejected_year = None

        if transferred and new_vacancy is not None:
            event.vacancy_id = new_vacancy.id
            event.vacancy_code = new_vacancy.vacancy_id
            event.position_name = new_vacancy.position_name
            event.project_id = new_vacancy.project_id
            event.project_name = new_vacancy.project.value if new_vacancy.project else None
            event.block_id = new_vacancy.block_id
            event.block_name = new_vacancy.block.value if new_vacancy.block else None
            event.admin_manager_name = new_vacancy.admin_manager.value if new_vacancy.admin_manager else None
            event.co_recruiter_id = new_vacancy.co_recruiter_id
            event.co_recruiter_name = new_vacancy.co_recruiter.full_name if new_vacancy.co_recruiter else None

        await self.db.flush()

        before_old_card = _snapshot_vacancy_card_for_history(old_vacancy)
        before_new_card = _snapshot_vacancy_card_for_history(new_vacancy)
        effective_action_date = _resolve_candidate_action_date(
            req_report_week,
            req_report_year,
            explicit_date=(
                event.event_date
                if ("event_date" in update_data and event.event_date != old_event_date)
                else None
            ),
        )

        # Если кандидат перенесён с другой вакансии — откатываем старую вакансию и все затронутые недели её отчётов
        if transferred and old_vacancy is not None:
            _apply_comment_to_vacancy(old_vacancy, None, old_comment=old_comment)
            await self._restore_vacancy_from_remaining_events(
                old_vacancy,
                status_change_date=effective_action_date,
            )
            old_vac_weeks = {
                wk
                for wk in ((old_week, old_year), old_made_wk, old_acc_wk, old_rej_wk)
                if wk is not None
            }
            for sync_wk, sync_yr in sorted(old_vac_weeks, key=lambda pair: (pair[1], pair[0])):
                await self._sync_weekly_report_from_events(
                    old_vacancy,
                    sync_wk,
                    sync_yr,
                    None,
                    current_user,
                    allow_clear_reason=True,
                )
            await self.db.flush()

            hist_old = VacancyHistoryService(self.db)
            new_vac_label = f"#{new_vacancy.vacancy_id or new_vacancy.id} {new_vacancy.position_name}" if new_vacancy else "—"
            old_vacancy_reloaded = await self.load_vacancy_full(old_vacancy.id) or old_vacancy
            old_card_diff = _build_vacancy_card_diff(
                before_old_card,
                _snapshot_vacancy_card_for_history(old_vacancy_reloaded),
            )
            old_extra_ctx: dict[str, Any] = {
                "candidate_name": event.candidate_name,
                "event_id": event.id,
                "action_date": effective_action_date.isoformat(),
            }
            if old_card_diff:
                old_extra_ctx["vacancy_card_diff"] = old_card_diff
            old_snap = await hist_old._snapshot_kwargs(
                old_vacancy.id,
                vacancy=old_vacancy_reloaded,
                extra=old_extra_ctx,
            )
            self.db.add(
                VacancyHistory(
                    vacancy_id=old_vacancy.id,
                    user_id=current_user.id,
                    action_type="CANDIDATE_EVENT",
                    changes=json.dumps(
                        {
                            "Перенос кандидата": {
                                "old": f"{event.candidate_name} ({old_vac_label})",
                                "new": f"Перенесён в {new_vac_label}",
                            }
                        },
                        ensure_ascii=False,
                    ),
                    vacancy_snapshot=old_vacancy.position_name,
                    **old_snap,
                )
            )

        vacancy = new_vacancy
        extra_weeks_to_sync: set[tuple[int, int]] = set()
        if sync_card and vacancy is not None:
            if event.stage == "Закрыта":
                await self._apply_close_vacancy_patch_and_validate(
                    vacancy=vacancy,
                    vacancy_patch=req_vacancy_patch,
                    enforce_close_validation=req_enforce_close_validation,
                    cand_name=event.candidate_name,
                    source_id=event.source_id,
                    source_name=event.source_name,
                    internal_transfer_id=event.internal_transfer_id,
                    salary_gross=event.salary_gross,
                    candidate_company=event.candidate_company,
                    city_text=event.city_text,
                    exit_date=event.exit_date,
                    current_user=current_user,
                )
                vacancy = await self.load_vacancy_full(vacancy.id) or vacancy
                event.project_id = vacancy.project_id
                event.project_name = vacancy.project.value if vacancy.project else None
                event.block_id = vacancy.block_id
                event.block_name = vacancy.block.value if vacancy.block else None
                extra_weeks_to_sync |= await self._auto_reject_other_active_candidates(
                    vacancy, event, action_week, action_year, current_user
                )
            await self._sync_vacancy_card_from_all_events(
                vacancy,
                trigger_event=event,
                status_change_date=effective_action_date,
            )
            if transferred:
                _apply_comment_to_vacancy(vacancy, event.comment, old_comment=None)
            elif "comment" in update_data:
                _apply_comment_to_vacancy(vacancy, event.comment, old_comment=old_comment)

        await self.db.flush()
        if sync_card and vacancy is not None:
            new_made_wk = _effective_offer_made_week(event)
            new_acc_wk = _effective_offer_accepted_week(event)
            new_rej_wk = _effective_rejected_week(event)
            weeks_to_sync = {
                wk
                for wk in (
                    (int(event.week_number), int(event.year)),
                    (action_week, action_year),
                    new_made_wk,
                    new_acc_wk,
                    new_rej_wk,
                )
                if wk is not None
            } | extra_weeks_to_sync
            if not transferred:
                for wk in ((old_week, old_year), old_made_wk, old_acc_wk, old_rej_wk):
                    if wk is not None:
                        weeks_to_sync.add(wk)

            for sync_wk, sync_yr in sorted(weeks_to_sync, key=lambda pair: (pair[1], pair[0])):
                await self._sync_weekly_report_from_events(
                    vacancy,
                    sync_wk,
                    sync_yr,
                    event if (sync_wk == action_week and sync_yr == action_year) else None,
                    current_user,
                    allow_clear_reason=True,
                )
            if event.stage == "Закрыта" and (old_stage != "Закрыта" or req_funnel_adjustment):
                await self._auto_level_funnel_on_close(
                    vacancy=vacancy,
                    action_week=action_week,
                    action_year=action_year,
                    funnel_adjustment=req_funnel_adjustment,
                    current_user=current_user,
                )
            await self.db.flush()

        hist = VacancyHistoryService(self.db)
        vacancy_reloaded = await self.load_vacancy_full(vacancy.id) if vacancy else None
        new_card_diff = (
            _build_vacancy_card_diff(
                before_new_card,
                _snapshot_vacancy_card_for_history(vacancy_reloaded or vacancy),
            )
            if (sync_card and vacancy is not None)
            else {}
        )
        upd_extra_ctx: dict[str, Any] = {"action_date": effective_action_date.isoformat()}
        if new_card_diff:
            upd_extra_ctx["vacancy_card_diff"] = new_card_diff
        if transferred:
            new_vac_label = f"#{vacancy.vacancy_id or vacancy.id} {vacancy.position_name}" if vacancy else "—"
            old_fields["Вакансия"] = old_vac_label
            await hist.record_candidate_event(
                vacancy=vacancy_reloaded or vacancy,
                event=event,
                user=current_user,
                is_update=True,
                old_fields=old_fields,
                extra_changes={"Вакансия": {"old": old_vac_label, "new": new_vac_label}},
                extra_context=upd_extra_ctx,
            )
        else:
            await hist.record_candidate_event(
                vacancy=vacancy_reloaded or vacancy,
                event=event,
                user=current_user,
                is_update=True,
                old_fields=old_fields,
                extra_context=upd_extra_ctx,
            )

        await self.db.commit()
        reloaded = (
            await self.db.execute(
                select(VacancyCandidateEvent)
                .options(selectinload(VacancyCandidateEvent.vacancy).selectinload(Vacancy.it_role))
                .where(VacancyCandidateEvent.id == event.id)
            )
        ).scalar_one_or_none()
        return reloaded or event

    async def _find_recent_candidate_event(
        self,
        vacancy_id: int,
        candidate_name: str,
        target_date: date,
    ) -> Optional[VacancyCandidateEvent]:
        rows = (
            await self.db.execute(
                select(VacancyCandidateEvent)
                .where(VacancyCandidateEvent.vacancy_id == vacancy_id)
                .order_by(VacancyCandidateEvent.event_date.desc(), VacancyCandidateEvent.id.desc())
            )
        ).scalars().all()
        target_cf = candidate_name.casefold()
        _, wk, yr = resolve_event_week(target_date)
        for ev in rows:
            ev_name = normalize_candidate_name(ev.candidate_name)
            if not ev_name or ev_name.casefold() != target_cf:
                continue
            if (ev.week_number == wk and ev.year == yr) or abs((target_date - ev.event_date).days) <= 45:
                return ev
        return None

    async def sync_from_vacancy_save(
        self,
        vacancy_id: int,
        before_snap: dict[str, Any],
        current_user: User,
        is_create: bool = False,
    ) -> Optional[VacancyCandidateEvent]:
        vacancy = await self.load_vacancy_full(vacancy_id)
        if not vacancy:
            return None

        cand_name = normalize_candidate_name(vacancy.candidate_name)
        old_cand_name = normalize_candidate_name(_parse_snap_str(before_snap.get("candidate_name")))
        status_val = vacancy.status.value if vacancy.status else None
        reason_now = _parse_snap_str(vacancy.offer_rejection_reason)
        reason_before = _parse_snap_str(before_snap.get("offer_rejection_reason"))
        reason_changed = bool(reason_now and reason_now != reason_before)

        offer_made_delta = (vacancy.offer_made or 0) - _parse_snap_int(before_snap.get("offer_made"))
        offer_acc_delta = (vacancy.offer_accepted_cnt or 0) - _parse_snap_int(before_snap.get("offer_accepted_cnt"))

        in_final_status = status_val in VACANCY_AUTO_SYNC_STAGES
        should_sync = bool(
            cand_name
            and (in_final_status or reason_changed or offer_made_delta > 0 or offer_acc_delta > 0)
        )

        # Edge case: rejection entered when user simultaneously cleared candidate_name -> attribute to old candidate
        effective_cand = cand_name
        if not effective_cand and reason_changed and old_cand_name:
            effective_cand = old_cand_name
            should_sync = True

        if not should_sync or not effective_cand:
            return None

        target_date = (
            (vacancy.close_date if status_val == "Закрыта" else None)
            or vacancy.status_changed_at
            or vacancy.close_date
            or local_today()
        )
        ev_date, week_num, yr = resolve_event_week(target_date)
        existing = (
            None
            if is_create
            else await self._find_recent_candidate_event(vacancy.id, effective_cand, ev_date)
        )
        if existing is None and not is_create and status_val == "Закрыта":
            # Для старых закрытых вакансий (>45 дней) ищем закрытое событие кандидата без ограничения окна,
            # чтобы дозаполнение полей обновляло существующую запись, а не создавало дубль.
            closed_evs = (
                await self.db.execute(
                    select(VacancyCandidateEvent)
                    .where(
                        VacancyCandidateEvent.vacancy_id == vacancy.id,
                        VacancyCandidateEvent.stage == "Закрыта",
                    )
                    .order_by(VacancyCandidateEvent.id.desc())
                )
            ).scalars().all()
            eff_cf = effective_cand.casefold()
            existing = next(
                (
                    e
                    for e in closed_evs
                    if normalize_candidate_name(e.candidate_name)
                    and normalize_candidate_name(e.candidate_name).casefold() == eff_cf
                ),
                closed_evs[0] if closed_evs else None,
            )

        if reason_changed:
            stage = "Отказ от оффера"
        elif status_val == "Закрыта":
            stage = "Закрыта"
        elif offer_acc_delta > 0 and status_val not in ("Подготовка документов", "Выход"):
            stage = "Оффер принят"
        elif in_final_status:
            stage = status_val
        elif offer_made_delta > 0:
            if existing is not None and existing.stage in (ACCEPTED_STAGES | REJECTED_STAGES):
                stage = existing.stage
            else:
                stage = "Оффер"
        elif reason_now:
            stage = "Отказ от оффера"
        else:
            return None

        effective_reason = reason_now if stage in REJECTED_STAGES else None

        if existing is not None:
            existing.stage = stage
            existing.is_offer = existing.is_offer or (stage in OFFER_STAGES)
            if stage in REJECTED_STAGES:
                if effective_reason:
                    existing.offer_rejection_reason = effective_reason
            else:
                existing.offer_rejection_reason = None
            if vacancy.candidate_company:
                existing.candidate_company = vacancy.candidate_company
            if vacancy.recommender_name:
                existing.recommender_name = vacancy.recommender_name
            if vacancy.city_text:
                existing.city_text = vacancy.city_text
            if vacancy.source_id:
                existing.source_id = vacancy.source_id
                existing.source_name = vacancy.source.value if vacancy.source else existing.source_name
            if vacancy.internal_transfer_id:
                existing.internal_transfer_id = vacancy.internal_transfer_id
                existing.internal_transfer_name = (
                    vacancy.internal_transfer.value
                    if vacancy.internal_transfer
                    else existing.internal_transfer_name
                )
            if vacancy.salary_gross is not None:
                existing.salary_gross = vacancy.salary_gross
            if vacancy.comment:
                existing.comment = vacancy.comment
            existing.project_id = vacancy.project_id
            existing.project_name = vacancy.project.value if vacancy.project else existing.project_name
            existing.block_id = vacancy.block_id
            existing.block_name = vacancy.block.value if vacancy.block else existing.block_name
            existing.admin_manager_name = (
                vacancy.admin_manager.value if vacancy.admin_manager else existing.admin_manager_name
            )
            if not existing.owner_recruiter_id:
                existing.owner_recruiter_id = (
                    current_user.id if current_user.role == UserRole.RECRUITER else vacancy.recruiter_id
                )
                existing.owner_recruiter_name = (
                    current_user.full_name
                    if current_user.role == UserRole.RECRUITER
                    else (vacancy.recruiter.full_name if vacancy.recruiter else None)
                )
            existing.co_recruiter_id = vacancy.co_recruiter_id
            existing.co_recruiter_name = (
                vacancy.co_recruiter.full_name if vacancy.co_recruiter else existing.co_recruiter_name
            )
            return existing

        owner_rec_id = (
            current_user.id if current_user.role == UserRole.RECRUITER else vacancy.recruiter_id
        )
        owner_rec_name = (
            current_user.full_name
            if owner_rec_id == current_user.id
            else (vacancy.recruiter.full_name if vacancy.recruiter else None)
        )
        event = VacancyCandidateEvent(
            vacancy_id=vacancy.id,
            vacancy_code=vacancy.vacancy_id,
            position_name=vacancy.position_name,
            project_id=vacancy.project_id,
            project_name=vacancy.project.value if vacancy.project else None,
            block_id=vacancy.block_id,
            block_name=vacancy.block.value if vacancy.block else None,
            admin_manager_name=vacancy.admin_manager.value if vacancy.admin_manager else None,
            candidate_name=effective_cand,
            candidate_company=_parse_snap_str(vacancy.candidate_company),
            recommender_name=_parse_snap_str(vacancy.recommender_name),
            city_text=_parse_snap_str(vacancy.city_text),
            source_id=vacancy.source_id,
            source_name=vacancy.source.value if vacancy.source else None,
            internal_transfer_id=vacancy.internal_transfer_id,
            internal_transfer_name=vacancy.internal_transfer.value if vacancy.internal_transfer else None,
            salary_gross=vacancy.salary_gross,
            owner_recruiter_id=owner_rec_id,
            owner_recruiter_name=owner_rec_name,
            co_recruiter_id=vacancy.co_recruiter_id,
            co_recruiter_name=vacancy.co_recruiter.full_name if vacancy.co_recruiter else None,
            stage=stage,
            is_offer=stage in OFFER_STAGES,
            offer_rejection_reason=effective_reason,
            event_date=ev_date,
            week_number=week_num,
            year=yr,
            comment=_parse_snap_str(vacancy.comment),
            created_by_id=current_user.id,
            created_by_name=current_user.full_name,
            is_migrated=False,
        )
        self.db.add(event)
        return event

    async def sync_from_report_save(
        self,
        vacancy_id: int,
        week_number: int,
        year: int,
        offer_rejection_reason: Optional[str],
        old_offer_rejection_reason: Optional[str],
        offer_made_delta: int,
        offer_accepted_delta: int,
        comment: Optional[str],
        current_user: User,
    ) -> Optional[VacancyCandidateEvent]:
        vacancy = await self.load_vacancy_full(vacancy_id)
        if not vacancy:
            return None

        if offer_made_delta != 0 or offer_accepted_delta != 0:
            wr_totals = (
                await self.db.execute(
                    select(
                        func.coalesce(func.sum(WeeklyReport.offer_made), 0),
                        func.coalesce(func.sum(WeeklyReport.offer_accepted), 0),
                    ).where(WeeklyReport.vacancy_id == vacancy.id)
                )
            ).one()
            if offer_made_delta != 0:
                vacancy.offer_made = max(0, int(wr_totals[0] or 0))
            if offer_accepted_delta != 0:
                vacancy.offer_accepted_cnt = max(0, int(wr_totals[1] or 0))

        cand_name = normalize_candidate_name(vacancy.candidate_name)
        if not cand_name:
            return None

        norm_new_reason = _parse_snap_str(offer_rejection_reason)
        norm_old_reason = _parse_snap_str(old_offer_rejection_reason)
        reason_changed = bool(norm_new_reason and norm_new_reason != norm_old_reason)

        if not reason_changed and offer_made_delta <= 0 and offer_accepted_delta <= 0:
            return None

        today = local_today()
        cur_iso = today.isocalendar()
        if int(cur_iso[0]) == year and int(cur_iso[1]) == week_number:
            ev_date = today
        else:
            ev_date = _iso_week_monday(year, week_number) + timedelta(days=4)

        existing = await self._find_recent_candidate_event(vacancy.id, cand_name, ev_date)
        week_events = (
            await self.db.execute(
                select(VacancyCandidateEvent).where(
                    VacancyCandidateEvent.vacancy_id == vacancy.id,
                    VacancyCandidateEvent.year == year,
                    VacancyCandidateEvent.week_number == week_number,
                )
            )
        ).scalars().all()
        has_other_rejected = any(
            e.stage in REJECTED_STAGES and (existing is None or e.id != existing.id)
            for e in week_events
        )
        preserve_accepted = (
            existing is not None
            and existing.stage in ACCEPTED_STAGES
            and (offer_accepted_delta > 0 or has_other_rejected)
        )
        preserve_rejected = (
            existing is not None
            and existing.stage in REJECTED_STAGES
            and (bool(norm_new_reason) or offer_made_delta > 0)
        )

        if reason_changed and not preserve_accepted and not (offer_accepted_delta > 0 and has_other_rejected):
            stage = "Отказ от оффера"
        elif offer_accepted_delta > 0 and not preserve_rejected:
            if existing is not None and existing.stage in ("Подготовка документов", "Выход", "Закрыта"):
                stage = existing.stage
            else:
                stage = "Оффер принят"
        elif existing is not None and existing.stage in (ACCEPTED_STAGES | REJECTED_STAGES):
            stage = existing.stage
        else:
            stage = "Оффер"

        event_reason = norm_new_reason if stage in REJECTED_STAGES else None

        if existing is not None:
            existing.stage = stage
            existing.is_offer = True
            existing.week_number = week_number
            existing.year = year
            existing.event_date = ev_date
            if stage in REJECTED_STAGES:
                if event_reason:
                    existing.offer_rejection_reason = event_reason
            else:
                existing.offer_rejection_reason = None
            if _parse_snap_str(comment):
                existing.comment = _parse_snap_str(comment)
            return existing

        owner_rec_id = (
            current_user.id if current_user.role == UserRole.RECRUITER else vacancy.recruiter_id
        )
        owner_rec_name = (
            current_user.full_name
            if owner_rec_id == current_user.id
            else (vacancy.recruiter.full_name if vacancy.recruiter else None)
        )
        event = VacancyCandidateEvent(
            vacancy_id=vacancy.id,
            vacancy_code=vacancy.vacancy_id,
            position_name=vacancy.position_name,
            project_id=vacancy.project_id,
            project_name=vacancy.project.value if vacancy.project else None,
            block_id=vacancy.block_id,
            block_name=vacancy.block.value if vacancy.block else None,
            admin_manager_name=vacancy.admin_manager.value if vacancy.admin_manager else None,
            candidate_name=cand_name,
            candidate_company=_parse_snap_str(vacancy.candidate_company),
            recommender_name=_parse_snap_str(vacancy.recommender_name),
            city_text=_parse_snap_str(vacancy.city_text),
            source_id=vacancy.source_id,
            source_name=vacancy.source.value if vacancy.source else None,
            internal_transfer_id=vacancy.internal_transfer_id,
            internal_transfer_name=vacancy.internal_transfer.value if vacancy.internal_transfer else None,
            salary_gross=vacancy.salary_gross,
            owner_recruiter_id=owner_rec_id,
            owner_recruiter_name=owner_rec_name,
            co_recruiter_id=vacancy.co_recruiter_id,
            co_recruiter_name=vacancy.co_recruiter.full_name if vacancy.co_recruiter else None,
            stage=stage,
            is_offer=True,
            offer_rejection_reason=event_reason,
            event_date=ev_date,
            week_number=week_number,
            year=year,
            comment=_parse_snap_str(comment),
            created_by_id=current_user.id,
            created_by_name=current_user.full_name,
            is_migrated=False,
        )
        self.db.add(event)
        return event

    async def _query_global_history_rows(
        self,
        user: User,
        *,
        search: Optional[str] = None,
        action_types: Optional[list[str]] = None,
        status_name: Optional[str] = None,
        it_role_id: Optional[int] = None,
        project_id: Optional[int] = None,
        vacancy_id: Optional[int] = None,
        vacancy_code: Optional[str] = None,
        admin_manager: Optional[str] = None,
        user_id: Optional[int] = None,
        recruiter_id: Optional[int] = None,
        candidate_name: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        week_number: Optional[int] = None,
        year: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        accessible_ids = await self.get_accessible_vacancy_ids(user)
        is_pg = await self._is_postgres()

        q = select(VacancyHistory).options(
            selectinload(VacancyHistory.user),
            selectinload(VacancyHistory.vacancy).selectinload(Vacancy.admin_manager),
            selectinload(VacancyHistory.vacancy).selectinload(Vacancy.it_role),
        )

        if accessible_ids is not None:
            scope_conds = [
                VacancyHistory.user_id == user.id,
                VacancyHistory.recruiter_id_snapshot == user.id,
            ]
            if accessible_ids:
                scope_conds.append(VacancyHistory.vacancy_id.in_(list(accessible_ids)))
            q = q.where(or_(*scope_conds))

        if action_types:
            q = q.where(VacancyHistory.action_type.in_(action_types))
        if project_id is not None:
            q = q.where(VacancyHistory.project_id_snapshot == project_id)
        if vacancy_id is not None:
            q = q.where(VacancyHistory.vacancy_id == vacancy_id)
        if user_id is not None:
            q = q.where(VacancyHistory.user_id == user_id)
        if recruiter_id is not None:
            q = q.where(VacancyHistory.recruiter_id_snapshot == recruiter_id)

        eff_from = date_from
        eff_to = date_to
        if week_number is not None:
            yr = year or local_today().year
            jan4 = date(yr, 1, 4)
            w_start = jan4 - timedelta(days=jan4.weekday()) + timedelta(weeks=week_number - 1)
            w_end = w_start + timedelta(days=6)
            eff_from = max(eff_from, w_start) if eff_from else w_start
            eff_to = min(eff_to, w_end) if eff_to else w_end
        elif year is not None and not date_from and not date_to:
            eff_from = date(year, 1, 1)
            eff_to = date(year, 12, 31)

        if eff_from is not None:
            q = q.where(
                VacancyHistory.created_at >= local_day_bounds_utc(eff_from, True, is_pg)
            )
        if eff_to is not None:
            q = q.where(
                VacancyHistory.created_at <= local_day_bounds_utc(eff_to, False, is_pg)
            )

        code_q = _normalize_vacancy_code_query(vacancy_code)
        am_q = _parse_snap_str(admin_manager)

        if is_pg:
            if status_name:
                q = q.where(func.lower(func.trim(VacancyHistory.status_name_snapshot)) == status_name.strip().lower())
            if candidate_name:
                q = q.where(VacancyHistory.candidate_name_snapshot.ilike(f"%{candidate_name.strip()}%"))
            if it_role_id is not None:
                q = q.where(
                    or_(
                        VacancyHistory.vacancy.has(Vacancy.it_role_id == it_role_id),
                        VacancyHistory.context_snapshot.ilike(f"%{it_role_id}%"),
                    )
                )
            if code_q:
                pat_code = f"%{code_q}%"
                q = q.where(
                    or_(
                        VacancyHistory.context_snapshot.ilike(pat_code),
                        VacancyHistory.vacancy.has(Vacancy.vacancy_id.ilike(pat_code)),
                    )
                )
            if am_q:
                pat_am = f"%{am_q}%"
                q = q.where(
                    or_(
                        VacancyHistory.context_snapshot.ilike(pat_am),
                        VacancyHistory.vacancy.has(
                            Vacancy.admin_manager.has(func.lower(Dictionary.value) == am_q.casefold())
                        ),
                    )
                )
            if search and search.strip():
                pat = f"%{search.strip()}%"
                q = q.where(
                    or_(
                        VacancyHistory.vacancy_snapshot.ilike(pat),
                        VacancyHistory.candidate_name_snapshot.ilike(pat),
                        VacancyHistory.status_name_snapshot.ilike(pat),
                        VacancyHistory.changes.ilike(pat),
                        VacancyHistory.context_snapshot.ilike(pat),
                        VacancyHistory.user.has(User.full_name.ilike(pat)),
                        VacancyHistory.vacancy.has(
                            Vacancy.it_role.has(Dictionary.value.ilike(pat))
                        ),
                    )
                )

        q = q.order_by(VacancyHistory.created_at.desc(), VacancyHistory.id.desc())
        rows = list((await self.db.execute(q)).scalars().all())

        # Resolve any user names needed for context display
        user_names = dict(
            (await self.db.execute(select(User.id, User.full_name))).all()
        )

        filtered: list[dict[str, Any]] = []
        status_cf = status_name.strip().casefold() if status_name and not is_pg else None
        cand_cf = candidate_name.strip().casefold() if candidate_name and not is_pg else None
        search_cf = search.strip().casefold() if search and search.strip() and not is_pg else None
        code_cf = code_q.casefold() if code_q else None
        am_cf = am_q.casefold() if am_q else None

        for h in rows:
            ctx = parse_context_snapshot(h.context_snapshot)
            vac_code = (ctx.get("vacancy_code") if ctx else None) or (
                h.vacancy.vacancy_id if h.vacancy else None
            )
            am_name = (ctx.get("admin_manager_name") if ctx else None) or (
                h.vacancy.admin_manager.value if h.vacancy and h.vacancy.admin_manager else None
            )
            row_it_role_id = (ctx.get("it_role_id") if ctx else None) or (
                h.vacancy.it_role_id if h.vacancy else None
            )
            row_it_role_name = (ctx.get("it_role_name") if ctx else None) or (
                h.vacancy.it_role.value if h.vacancy and h.vacancy.it_role else None
            )

            if status_cf and not (
                h.status_name_snapshot and h.status_name_snapshot.strip().casefold() == status_cf
            ):
                continue
            if cand_cf and not (
                h.candidate_name_snapshot and cand_cf in h.candidate_name_snapshot.casefold()
            ):
                continue
            if it_role_id is not None and row_it_role_id != it_role_id:
                continue
            if code_cf and not (vac_code and code_cf in str(vac_code).casefold()):
                continue
            if am_cf and not (am_name and am_name.strip().casefold() == am_cf):
                continue
            if search_cf and not _history_matches_search(h, ctx, search_cf):
                continue

            changes_parsed = {}
            if h.changes:
                try:
                    loaded = json.loads(h.changes)
                    if isinstance(loaded, dict):
                        changes_parsed = loaded
                except (ValueError, TypeError):
                    pass

            rec_name = (
                ctx.get("recruiter_name")
                if ctx
                else (user_names.get(h.recruiter_id_snapshot) if h.recruiter_id_snapshot else None)
            )
            filtered.append({
                "id": h.id,
                "vacancy_id": h.vacancy_id,
                "vacancy_code": vac_code,
                "vacancy_snapshot": h.vacancy_snapshot,
                "it_role_id": row_it_role_id,
                "it_role_name": row_it_role_name,
                "project_id": h.project_id_snapshot,
                "project_name": ctx.get("project_name") if ctx else None,
                "admin_manager_name": am_name,
                "action_type": h.action_type,
                "changes": h.changes,
                "changes_parsed": changes_parsed,
                "context_snapshot": ctx,
                "candidate_name_snapshot": h.candidate_name_snapshot,
                "recruiter_id_snapshot": h.recruiter_id_snapshot,
                "recruiter_name_snapshot": rec_name,
                "status_name_snapshot": h.status_name_snapshot,
                "created_at": h.created_at,
                "user": (
                    {
                        "id": h.user.id,
                        "full_name": h.user.full_name,
                        "role": h.user.role.value if hasattr(h.user.role, "value") else str(h.user.role),
                    }
                    if h.user
                    else None
                ),
            })

        return filtered

    async def search_global_history(
        self,
        user: User,
        *,
        search: Optional[str] = None,
        action_types: Optional[list[str]] = None,
        status_name: Optional[str] = None,
        it_role_id: Optional[int] = None,
        project_id: Optional[int] = None,
        vacancy_id: Optional[int] = None,
        vacancy_code: Optional[str] = None,
        admin_manager: Optional[str] = None,
        user_id: Optional[int] = None,
        recruiter_id: Optional[int] = None,
        candidate_name: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        week_number: Optional[int] = None,
        year: Optional[int] = None,
        sort_by: Optional[str] = None,
        sort_order: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        filtered = await self._query_global_history_rows(
            user,
            search=search,
            action_types=action_types,
            status_name=status_name,
            it_role_id=it_role_id,
            project_id=project_id,
            vacancy_id=vacancy_id,
            vacancy_code=vacancy_code,
            admin_manager=admin_manager,
            user_id=user_id,
            recruiter_id=recruiter_id,
            candidate_name=candidate_name,
            date_from=date_from,
            date_to=date_to,
            week_number=week_number,
            year=year,
        )
        filtered = _sort_history_rows(filtered, sort_by, sort_order)
        total = len(filtered)
        paged = filtered[skip: skip + limit] if limit > 0 else filtered[skip:]
        return {"items": paged, "total": total}

    async def get_events_preferences(self, current_user: User) -> dict[str, Any]:
        key = f"events_ui_prefs:{current_user.id}"
        row = (
            await self.db.execute(select(SystemSetting).where(SystemSetting.key == key))
        ).scalar_one_or_none()
        if not row or not row.value:
            return {}
        try:
            parsed = json.loads(row.value)
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            return {}

    async def save_events_preferences(
        self,
        prefs: dict[str, Any],
        current_user: User,
    ) -> dict[str, Any]:
        if not self.is_admin(current_user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Настройка вида доступна администраторам и суперадминистраторам",
            )
        key = f"events_ui_prefs:{current_user.id}"
        row = (
            await self.db.execute(select(SystemSetting).where(SystemSetting.key == key))
        ).scalar_one_or_none()
        serialized = json.dumps(prefs, ensure_ascii=False)
        actor = current_user.full_name or current_user.email
        if row is None:
            self.db.add(
                SystemSetting(
                    key=key,
                    value=serialized,
                    description="Персональные настройки отображения раздела История и офферы",
                    updated_by=actor,
                )
            )
        else:
            row.value = serialized
            row.updated_by = actor
        await self.db.commit()
        return prefs


_INT32_MIN = -2_147_483_648
_INT32_MAX = 2_147_483_647
_BACKFILL_CHUNK_SIZE = 250


def _clean_text(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).replace("\x00", "").strip()
    return s or None


def _trunc_str(val: Any, max_len: int) -> Optional[str]:
    if val is None:
        return None
    s = str(val).replace("\x00", "").strip()
    if not s:
        return None
    s = s[:max_len].strip()
    return s or None


def _safe_int32(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    try:
        if isinstance(val, float) and (val != val or val in (float("inf"), float("-inf"))):
            return None
        iv = int(val)
    except (ValueError, TypeError, OverflowError):
        return None
    if iv < _INT32_MIN or iv > _INT32_MAX:
        return None
    return iv


def _ensure_date(val: Any) -> date:
    """Нормализует дату/datetime в чистый date в разумных пределах 1970..2100."""
    d: Optional[date] = None
    if isinstance(val, datetime):
        d = to_local_date(val)
    elif isinstance(val, date):
        d = val
    elif isinstance(val, str):
        s = val.strip()
        if s:
            try:
                d = date.fromisoformat(s[:10])
            except ValueError:
                d = None
    if d is None or d.year < 1970 or d.year > 2100:
        return local_today()
    return d


def _flat_vacancy_state(row: Any, refs: dict[str, Any]) -> dict[str, Any]:
    """Строит словарь состояния вакансии из плоской строки SELECT без selectinload."""
    dict_by_id = refs["dict_by_id"]
    user_by_id = refs["user_by_id"]

    def _dval(did: Optional[int]) -> Optional[str]:
        if not did:
            return None
        pair = dict_by_id.get(did)
        return pair[1] if pair else None

    def _uval(uid: Optional[int]) -> Optional[str]:
        if not uid:
            return None
        return user_by_id.get(uid)

    return {
        "id": row.id,
        "vacancy_id": row.id,
        "vacancy_ext_id": row.vacancy_id,
        "vacancy_name": row.position_name,
        "open_date": row.open_date,
        "close_date": row.close_date,
        "status_changed_at": row.status_changed_at,
        "salary_gross": row.salary_gross,
        "status_id": row.status_id,
        "status_name": _dval(row.status_id),
        "it_role_id": row.it_role_id,
        "it_role_name": _dval(row.it_role_id),
        "admin_manager_id": row.admin_manager_id,
        "admin_manager_name": _dval(row.admin_manager_id),
        "project_id": row.project_id,
        "project_name": _dval(row.project_id),
        "city_id": row.city_id,
        "city_text": row.city_text or _dval(row.city_id),
        "source_id": row.source_id,
        "source_name": _dval(row.source_id),
        "internal_transfer_id": row.internal_transfer_id,
        "internal_transfer_name": _dval(row.internal_transfer_id),
        "recommender_name": row.recommender_name,
        "candidate_name": row.candidate_name,
        "comment": row.comment,
        "candidate_company": row.candidate_company,
        "offer_rejection_reason": row.offer_rejection_reason,
        "recruiter_id": row.recruiter_id,
        "recruiter_name": _uval(row.recruiter_id),
        "co_recruiter_id": row.co_recruiter_id,
        "co_recruiter_name": _uval(row.co_recruiter_id),
        "block_id": row.block_id,
        "block_name": _dval(row.block_id),
    }


class HistoryBackfillService:
    """
    Идемпотентное восстановление исторических снимков VacancyHistory и событий
    финальных этапов / офферов (VacancyCandidateEvent) из накопленной истории.
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def _rewind_state_from_changes(
        state: dict[str, Any],
        changes: dict[str, Any],
        refs: dict[str, Any],
    ) -> None:
        """Откатывает state на шаг назад по полям old из VacancyHistory.changes."""
        label_map = {
            "Должность": ("str", "vacancy_name"),
            "ID вакансии": ("str", "vacancy_ext_id"),
            "Статус вакансии": ("dict", DictionaryType.VACANCY_STATUS.value, "status_id", "status_name"),
            "ИТ роль": ("dict", DictionaryType.IT_ROLE.value, "it_role_id", "it_role_name"),
            "Проект": ("dict", DictionaryType.PROJECT.value, "project_id", "project_name"),
            "Блок": ("dict", DictionaryType.BLOCK.value, "block_id", "block_name"),
            "Административный руководитель": ("dict", DictionaryType.ADMIN_MANAGER.value, "admin_manager_id", "admin_manager_name"),
            "Источник найма": ("dict", DictionaryType.SOURCE.value, "source_id", "source_name"),
            "Внутренний перевод": ("dict", DictionaryType.INTERNAL_TRANSFER.value, "internal_transfer_id", "internal_transfer_name"),
            "Рекрутер": ("user", "recruiter_id", "recruiter_name"),
            "Дополнительный рекрутер": ("user", "co_recruiter_id", "co_recruiter_name"),
            "ФИО кандидата": ("str", "candidate_name"),
            "Компания кандидата": ("str", "candidate_company"),
            "ФИО рекомендателя": ("str", "recommender_name"),
            "Город": ("str", "city_text"),
            "Зарплата (Gross)": ("int", "salary_gross"),
            "Причина отказа от оффера": ("str", "offer_rejection_reason"),
        }
        for label, entry in changes.items():
            if not isinstance(entry, dict) or label not in label_map:
                continue
            spec = label_map[label]
            old_raw = _parse_snap_str(entry.get("old"))
            kind = spec[0]
            if kind == "str":
                state[spec[1]] = old_raw
            elif kind == "int":
                state[spec[1]] = _safe_int32(_parse_optional_snap_int(old_raw)) if old_raw else None
            elif kind == "dict":
                dtype, id_key, name_key = spec[1], spec[2], spec[3]
                state[name_key] = old_raw
                state[id_key] = (
                    refs["dict_exact_lookup"].get((dtype, old_raw))
                    or refs["dict_lower_lookup"].get((dtype, old_raw.lower()))
                    if old_raw
                    else None
                )
            elif kind == "user":
                id_key, name_key = spec[1], spec[2]
                state[name_key] = old_raw
                state[id_key] = (
                    refs["user_exact_lookup"].get(old_raw)
                    or refs["user_lower_lookup"].get(old_raw.lower())
                    if old_raw
                    else None
                )

    @staticmethod
    def _state_to_context(state: dict[str, Any], vacancy_id: Optional[int]) -> dict[str, Any]:
        return {
            "vacancy_id": vacancy_id,
            "vacancy_code": _clean_text(state.get("vacancy_ext_id")),
            "position_name": _clean_text(state.get("vacancy_name")),
            "it_role_id": _safe_int32(state.get("it_role_id")),
            "it_role_name": _clean_text(state.get("it_role_name")),
            "project_id": _safe_int32(state.get("project_id")),
            "project_name": _clean_text(state.get("project_name")),
            "block_id": _safe_int32(state.get("block_id")),
            "block_name": _clean_text(state.get("block_name")),
            "status_id": _safe_int32(state.get("status_id")),
            "status_name": _clean_text(state.get("status_name")),
            "recruiter_id": _safe_int32(state.get("recruiter_id")),
            "recruiter_name": _clean_text(state.get("recruiter_name")),
            "co_recruiter_id": _safe_int32(state.get("co_recruiter_id")),
            "co_recruiter_name": _clean_text(state.get("co_recruiter_name")),
            "admin_manager_name": _clean_text(state.get("admin_manager_name")),
            "candidate_name": _clean_text(normalize_candidate_name(state.get("candidate_name"))),
            "candidate_company": _clean_text(state.get("candidate_company")),
            "source_id": _safe_int32(state.get("source_id")),
            "source_name": _clean_text(state.get("source_name")),
            "salary_gross": _safe_int32(state.get("salary_gross")),
            "offer_rejection_reason": _clean_text(_parse_snap_str(state.get("offer_rejection_reason"))),
        }

    def _detect_historical_candidate_trigger(
        self,
        h: Any,
        changes: dict[str, Any],
        state_after: dict[str, Any],
        user_by_id: dict[int, str],
    ) -> Optional[dict[str, Any]]:
        status_chg = changes.get("Статус вакансии") if isinstance(changes.get("Статус вакансии"), dict) else None
        cand_chg = changes.get("ФИО кандидата") if isinstance(changes.get("ФИО кандидата"), dict) else None
        reason_chg = changes.get("Причина отказа от оффера") if isinstance(changes.get("Причина отказа от оффера"), dict) else None
        offer_made_chg = changes.get("Оффер сделан") if isinstance(changes.get("Оффер сделан"), dict) else None
        offer_acc_chg = changes.get("Оффер принят") if isinstance(changes.get("Оффер принят"), dict) else None

        cand_now = normalize_candidate_name(state_after.get("candidate_name"))
        if not cand_now and cand_chg:
            cand_now = normalize_candidate_name(cand_chg.get("new")) or normalize_candidate_name(cand_chg.get("old"))
        cand_now = _trunc_str(cand_now, 255)
        if not cand_now:
            return None

        new_status = _parse_snap_str(status_chg.get("new")) if status_chg else None
        new_reason = _parse_snap_str(reason_chg.get("new")) if reason_chg else None
        made_delta = (
            _parse_snap_int(offer_made_chg.get("new")) - _parse_snap_int(offer_made_chg.get("old"))
            if offer_made_chg
            else 0
        )
        acc_delta = (
            _parse_snap_int(offer_acc_chg.get("new")) - _parse_snap_int(offer_acc_chg.get("old"))
            if offer_acc_chg
            else 0
        )

        stage: Optional[str] = None
        if h.action_type == "OFFER_REJECTION" or new_reason:
            stage = "Отказ от оффера"
        elif h.action_type in ("CREATE", "UPDATE"):
            if acc_delta > 0 and state_after.get("status_name") not in ("Подготовка документов", "Выход", "Закрыта"):
                stage = "Оффер принят"
            elif new_status in VACANCY_AUTO_SYNC_STAGES:
                stage = new_status
            elif made_delta > 0:
                stage = "Оффер"
            elif cand_chg and _parse_snap_str(cand_chg.get("new")) and state_after.get("status_name") in VACANCY_AUTO_SYNC_STAGES:
                stage = state_after.get("status_name")
        elif h.action_type == "REPORT":
            if acc_delta > 0:
                stage = "Оффер принят"
            elif made_delta > 0:
                stage = "Оффер"

        if not stage:
            return None

        ev_date = _ensure_date(_resolve_history_event_date(h.action_type, changes, h.created_at))
        _, wk, yr = resolve_event_week(ev_date)
        return {
            "legacy_history_id": h.id,
            "vacancy_id": h.vacancy_id,
            "state": dict(state_after),
            "candidate_name": cand_now,
            "stage": stage,
            "is_offer": stage in OFFER_STAGES,
            "offer_rejection_reason": (
                _clean_text(new_reason or _parse_snap_str(state_after.get("offer_rejection_reason")))
                if stage in REJECTED_STAGES
                else None
            ),
            "event_date": ev_date,
            "week_number": wk,
            "year": yr,
            "created_by_id": h.user_id,
            "created_by_name": user_by_id.get(h.user_id) if h.user_id else None,
        }

    async def run_backfill(
        self,
        dry_run: bool = True,
        batch_limit: Optional[int] = None,
    ) -> dict[str, Any]:
        refs = await load_reference_maps(self.db)
        user_by_id: dict[int, str] = refs["user_by_id"]

        # Плоские SELECT без selectinload — в ~10 раз быстрее и меньше RAM на больших базах
        vac_rows = (
            await self.db.execute(
                select(
                    Vacancy.id,
                    Vacancy.vacancy_id,
                    Vacancy.position_name,
                    Vacancy.open_date,
                    Vacancy.close_date,
                    Vacancy.status_changed_at,
                    Vacancy.created_at,
                    Vacancy.salary_gross,
                    Vacancy.status_id,
                    Vacancy.it_role_id,
                    Vacancy.admin_manager_id,
                    Vacancy.project_id,
                    Vacancy.city_id,
                    Vacancy.city_text,
                    Vacancy.source_id,
                    Vacancy.internal_transfer_id,
                    Vacancy.recommender_name,
                    Vacancy.candidate_name,
                    Vacancy.comment,
                    Vacancy.candidate_company,
                    Vacancy.offer_rejection_reason,
                    Vacancy.recruiter_id,
                    Vacancy.co_recruiter_id,
                    Vacancy.block_id,
                )
            )
        ).all()
        vac_map: dict[int, Any] = {v.id: v for v in vac_rows}

        hist_rows = (
            await self.db.execute(
                select(
                    VacancyHistory.id,
                    VacancyHistory.vacancy_id,
                    VacancyHistory.user_id,
                    VacancyHistory.action_type,
                    VacancyHistory.changes,
                    VacancyHistory.vacancy_snapshot,
                    VacancyHistory.context_snapshot,
                    VacancyHistory.created_at,
                ).order_by(VacancyHistory.created_at.asc(), VacancyHistory.id.asc())
            )
        ).all()

        existing_events = (
            await self.db.execute(
                select(
                    VacancyCandidateEvent.vacancy_id,
                    VacancyCandidateEvent.candidate_name,
                    VacancyCandidateEvent.week_number,
                    VacancyCandidateEvent.year,
                    VacancyCandidateEvent.legacy_history_id,
                )
            )
        ).all()

        valid_user_ids: set[int] = set(user_by_id.keys())
        valid_vacancy_ids: set[int] = set(vac_map.keys())
        existing_legacy_ids: set[int] = {
            e.legacy_history_id for e in existing_events if e.legacy_history_id is not None
        }
        existing_dedup_keys: set[tuple[Optional[int], str, int, int]] = set()
        existing_vac_cand_pairs: set[tuple[Optional[int], str]] = set()
        for e in existing_events:
            c_norm = _trunc_str(normalize_candidate_name(e.candidate_name), 255)
            if c_norm:
                existing_dedup_keys.add((e.vacancy_id, c_norm.casefold(), e.week_number, e.year))
                existing_vac_cand_pairs.add((e.vacancy_id, c_norm.casefold()))

        hist_by_vac: dict[Optional[int], list[Any]] = defaultdict(list)
        for h in hist_rows:
            hist_by_vac[h.vacancy_id].append(h)

        snapshots_to_fill = 0
        snapshots_filled = 0
        history_updates: list[dict[str, Any]] = []
        candidate_proposals: list[dict[str, Any]] = []
        skipped_existing = 0

        for vid, entries in hist_by_vac.items():
            if vid is not None and vid in vac_map:
                state = _flat_vacancy_state(vac_map[vid], refs)
            else:
                state = {"vacancy_name": entries[-1].vacancy_snapshot if entries else None}

            # Rewind newest -> oldest so each row sees exact post-change state
            for h in reversed(entries):
                changes: dict[str, Any] = {}
                if h.changes:
                    try:
                        parsed = json.loads(h.changes)
                        if isinstance(parsed, dict):
                            changes = parsed
                    except (ValueError, TypeError):
                        pass

                if not h.context_snapshot:
                    snapshots_to_fill += 1
                    if not dry_run and (batch_limit is None or len(history_updates) < batch_limit):
                        ctx = self._state_to_context(state, vid)
                        history_updates.append({
                            "id": h.id,
                            "context_snapshot": serialize_context_snapshot(ctx),
                            "candidate_name_snapshot": _trunc_str(ctx.get("candidate_name"), 255),
                            "recruiter_id_snapshot": _safe_int32(ctx.get("recruiter_id")),
                            "status_name_snapshot": _trunc_str(ctx.get("status_name"), 128),
                            "project_id_snapshot": _safe_int32(ctx.get("project_id")),
                        })

                if vid is not None:
                    prop = self._detect_historical_candidate_trigger(h, changes, state, user_by_id)
                    if prop is not None:
                        candidate_proposals.append(prop)

                if h.action_type in ("UPDATE", "CREATE", "OFFER_REJECTION") and changes:
                    self._rewind_state_from_changes(state, changes, refs)

        # Keep chronological order and collapse stage progressions for same (vacancy, candidate) within 45 days
        candidate_proposals.sort(key=lambda p: (p["event_date"], p["legacy_history_id"] or 0))
        clusters_by_cand: dict[tuple[Optional[int], str], list[dict[str, Any]]] = defaultdict(list)
        for prop in candidate_proposals:
            pair_key = (prop["vacancy_id"], prop["candidate_name"].casefold())
            cand_clusters = clusters_by_cand[pair_key]
            prop_ids = {prop["legacy_history_id"]} if prop["legacy_history_id"] is not None else set()
            if cand_clusters and (prop["event_date"] - cand_clusters[-1]["event_date"]).days <= 45:
                prev = cand_clusters[-1]
                prev["legacy_history_ids"].update(prop_ids)
                prev["legacy_history_id"] = prop["legacy_history_id"] or prev["legacy_history_id"]
                prev["state"] = prop["state"]
                prev["stage"] = prop["stage"]
                prev["is_offer"] = prev["is_offer"] or prop["is_offer"]
                prev["offer_rejection_reason"] = (
                    (prop["offer_rejection_reason"] or prev["offer_rejection_reason"])
                    if prop["stage"] in REJECTED_STAGES
                    else None
                )
                prev["event_date"] = prop["event_date"]
                prev["week_number"] = prop["week_number"]
                prev["year"] = prop["year"]
                prev["created_by_id"] = prop["created_by_id"] or prev["created_by_id"]
                prev["created_by_name"] = prop["created_by_name"] or prev["created_by_name"]
            else:
                cand_clusters.append({**prop, "legacy_history_ids": set(prop_ids)})

        final_to_create: list[dict[str, Any]] = []
        seen_legacy_ids: set[int] = set(existing_legacy_ids)
        for pair_key, cand_clusters in clusters_by_cand.items():
            for prop in cand_clusters:
                week_key = (prop["vacancy_id"], prop["candidate_name"].casefold(), prop["week_number"], prop["year"])
                if (prop["legacy_history_ids"] & seen_legacy_ids) or (week_key in existing_dedup_keys):
                    skipped_existing += 1
                    continue
                if prop.get("legacy_history_id") is not None:
                    seen_legacy_ids.add(prop["legacy_history_id"])
                existing_dedup_keys.add(week_key)
                existing_vac_cand_pairs.add(pair_key)
                final_to_create.append(prop)

        # Fallback for vacancies with current candidate in final stage / rejection reason and zero prior events
        dict_by_id = refs["dict_by_id"]
        for vac in vac_rows:
            cand = _trunc_str(normalize_candidate_name(vac.candidate_name), 255)
            if not cand:
                continue
            st_pair = dict_by_id.get(vac.status_id) if vac.status_id else None
            status_val = st_pair[1] if st_pair else None
            reason_val = _clean_text(_parse_snap_str(vac.offer_rejection_reason))
            if status_val not in VACANCY_AUTO_SYNC_STAGES and not reason_val:
                continue
            if (vac.id, cand.casefold()) in existing_vac_cand_pairs:
                continue
            ev_date = _ensure_date(
                (vac.close_date if status_val == "Закрыта" else None)
                or vac.status_changed_at
                or vac.close_date
                or vac.open_date
                or to_local_date(vac.created_at)
                or local_today()
            )
            _, wk, yr = resolve_event_week(ev_date)
            if status_val == "Закрыта":
                stage = "Закрыта"
                ev_reason = None
            elif reason_val:
                stage = "Отказ от оффера"
                ev_reason = reason_val
            else:
                stage = status_val
                ev_reason = None
            state_v = _flat_vacancy_state(vac, refs)
            existing_vac_cand_pairs.add((vac.id, cand.casefold()))
            final_to_create.append({
                "legacy_history_id": None,
                "vacancy_id": vac.id,
                "state": state_v,
                "candidate_name": cand,
                "stage": stage,
                "is_offer": stage in OFFER_STAGES,
                "offer_rejection_reason": ev_reason,
                "event_date": ev_date,
                "week_number": wk,
                "year": yr,
                "created_by_id": vac.recruiter_id,
                "created_by_name": user_by_id.get(vac.recruiter_id) if vac.recruiter_id else None,
            })

        total_candidates_pending = len(final_to_create)
        events_slice = final_to_create[:batch_limit] if (not dry_run and batch_limit is not None) else final_to_create

        created_count = 0
        if not dry_run:
            now_utc = datetime.now(timezone.utc)
            try:
                bind = self.db.get_bind()
                is_pg = bind is not None and bind.dialect.name == "postgresql"

                # Блокировка от параллельных запусков backfill (double-click / 2 вкладки)
                if is_pg:
                    async with self.db.begin_nested():
                        await self.db.execute(text("SELECT pg_advisory_xact_lock(7812345)"))

                # 1. Пакетное обновление снимков VacancyHistory (чанками по 250)
                if history_updates:
                    upd_stmt = update(VacancyHistory)
                    for i in range(0, len(history_updates), _BACKFILL_CHUNK_SIZE):
                        await self.db.execute(upd_stmt, history_updates[i: i + _BACKFILL_CHUNK_SIZE])
                    snapshots_filled = len(history_updates)

                # 2. В PostgreSQL безопасно синхронизируем sequence внутри savepoint
                if is_pg and events_slice:
                    try:
                        async with self.db.begin_nested():
                            await self.db.execute(
                                text(
                                    "SELECT CASE WHEN pg_get_serial_sequence('vacancy_candidate_events', 'id') IS NOT NULL "
                                    "THEN setval("
                                    "pg_get_serial_sequence('vacancy_candidate_events', 'id'), "
                                    "GREATEST(COALESCE((SELECT MAX(id) FROM vacancy_candidate_events), 1), 1), "
                                    "(SELECT COUNT(*) > 0 FROM vacancy_candidate_events)"
                                    ") END"
                                )
                            )
                    except Exception as seq_exc:
                        logger.warning("Sequence sync skipped safely: %s", seq_exc)

                # 3. Пакетная вставка VacancyCandidateEvent с санитацией VARCHAR, INT32, NUL-байтов и FK
                if events_slice:
                    used_leg_ids: set[int] = set(existing_legacy_ids)
                    event_rows: list[dict[str, Any]] = []
                    for prop in events_slice:
                        st = prop["state"]
                        vid_val = prop["vacancy_id"] if prop["vacancy_id"] in valid_vacancy_ids else None
                        owner_rec_id = _safe_int32(st.get("recruiter_id"))
                        if owner_rec_id not in valid_user_ids:
                            owner_rec_id = None
                        co_rec_id = _safe_int32(st.get("co_recruiter_id"))
                        if co_rec_id not in valid_user_ids:
                            co_rec_id = None
                        created_by_id = _safe_int32(prop["created_by_id"])
                        if created_by_id not in valid_user_ids:
                            created_by_id = None

                        leg_id = _safe_int32(prop.get("legacy_history_id"))
                        if leg_id is not None:
                            if leg_id in used_leg_ids:
                                leg_id = None
                            else:
                                used_leg_ids.add(leg_id)

                        ev_date_val = _ensure_date(prop["event_date"])
                        event_rows.append({
                            "vacancy_id": vid_val,
                            "vacancy_code": _trunc_str(st.get("vacancy_ext_id"), 50),
                            "position_name": _trunc_str(st.get("vacancy_name"), 255) or f"Вакансия #{prop['vacancy_id'] or 0}",
                            "project_id": _safe_int32(st.get("project_id")),
                            "project_name": _trunc_str(st.get("project_name"), 255),
                            "block_id": _safe_int32(st.get("block_id")),
                            "block_name": _trunc_str(st.get("block_name"), 255),
                            "admin_manager_name": _trunc_str(st.get("admin_manager_name"), 255),
                            "candidate_name": _trunc_str(prop["candidate_name"], 255) or "—",
                            "candidate_company": _trunc_str(st.get("candidate_company"), 255),
                            "recommender_name": _clean_text(st.get("recommender_name")),
                            "city_text": _trunc_str(st.get("city_text"), 255),
                            "source_id": _safe_int32(st.get("source_id")),
                            "source_name": _trunc_str(st.get("source_name"), 255),
                            "internal_transfer_id": _safe_int32(st.get("internal_transfer_id")),
                            "internal_transfer_name": _trunc_str(st.get("internal_transfer_name"), 255),
                            "salary_gross": _safe_int32(st.get("salary_gross")),
                            "owner_recruiter_id": owner_rec_id,
                            "owner_recruiter_name": _trunc_str(st.get("recruiter_name"), 255),
                            "co_recruiter_id": co_rec_id,
                            "co_recruiter_name": _trunc_str(st.get("co_recruiter_name"), 255),
                            "stage": _trunc_str(prop["stage"], 64) or "Оффер",
                            "is_offer": bool(prop["is_offer"]),
                            "offer_rejection_reason": _clean_text(prop["offer_rejection_reason"]),
                            "event_date": ev_date_val,
                            "week_number": int(prop["week_number"]),
                            "year": int(prop["year"]),
                            "comment": _clean_text(st.get("comment")),
                            "created_by_id": created_by_id,
                            "created_by_name": _trunc_str(prop["created_by_name"], 255),
                            "is_migrated": True,
                            "legacy_history_id": leg_id,
                            "created_at": now_utc,
                        })

                    if is_pg:
                        from sqlalchemy.dialects.postgresql import insert as pg_insert
                        ins_stmt = pg_insert(VacancyCandidateEvent.__table__).on_conflict_do_nothing(
                            index_elements=["legacy_history_id"]
                        )
                    else:
                        ins_stmt = VacancyCandidateEvent.__table__.insert()

                    for i in range(0, len(event_rows), _BACKFILL_CHUNK_SIZE):
                        await self.db.execute(ins_stmt, event_rows[i: i + _BACKFILL_CHUNK_SIZE])
                    created_count = len(event_rows)

                await self.db.commit()
            except HTTPException:
                await self.db.rollback()
                raise
            except Exception as exc:
                await self.db.rollback()
                logger.exception("Backfill failed: %s", exc)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Ошибка переноса истории ({type(exc).__name__}): {str(exc)[:300]}",
                )

        remaining_snapshots = max(0, snapshots_to_fill - snapshots_filled) if not dry_run else snapshots_to_fill
        remaining_events = max(0, total_candidates_pending - created_count) if not dry_run else total_candidates_pending
        has_more = (not dry_run) and (remaining_snapshots > 0 or remaining_events > 0)

        preview = [
            {
                "vacancy_id": p["vacancy_id"],
                "vacancy_code": p["state"].get("vacancy_ext_id"),
                "position_name": p["state"].get("vacancy_name"),
                "candidate_name": p["candidate_name"],
                "stage": p["stage"],
                "offer_rejection_reason": p["offer_rejection_reason"],
                "owner_recruiter_name": p["state"].get("recruiter_name"),
                "event_date": str(p["event_date"]),
                "week_number": p["week_number"],
                "year": p["year"],
            }
            for p in final_to_create[:25]
        ]

        return {
            "dry_run": dry_run,
            "history_snapshots_to_fill": snapshots_to_fill,
            "history_snapshots_filled": snapshots_filled,
            "history_snapshots_remaining": remaining_snapshots,
            "candidate_events_to_create": total_candidates_pending,
            "candidate_events_created": created_count,
            "candidate_events_remaining": remaining_events,
            "candidate_events_skipped_existing": skipped_existing,
            "has_more": has_more,
            "preview_candidates": preview,
        }
