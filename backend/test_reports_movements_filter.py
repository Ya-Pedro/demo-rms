"""
Комплексные автотесты фильтра «Только с движениями за период» (only_active_work=true)
на вкладке «Отчёты» (/api/reports/all, /api/reports/filter-options, /api/reports/all/export).

Покрываемые сценарии:
1. Точный сценарий руководителя: оффер сделан и принят на прошлой неделе (W50),
   затем вакансия закрыта 18 декабря (W51) с 0 числовых показателей воронки в W51 —
   в отчёте за W51 (как по week_number=51, так и по custom start_date..end_date)
   с only_active_work=true вакансия ОБЯЗАНА отображаться в таблице, filter-options и Excel.
2. Ручная смена статуса на Hold / Отмена и возврат с Hold в Открыта без числовых движений по воронке.
3. Переход этапа кандидата между неделями (Преоффер в W50 -> Проверка СБ / Отказ финалисту в W51)
   без новых числовых счётчиков в W51.
4. Историческое перекрытие статусов: в W50 вакансия ушла в Hold, в W51 вернулась в Открыта —
   движение фиксируется в ОБЕИХ неделях (W50 и W51).
5. Откат закрытия через CANDIDATE_EVENT после cutoff_date: закрытие в W52 (21 декабря) не ломает
   отображение вакансии в отчёте за прошлую неделю W51 и корректно попадает в движения W52.
6. Негативный контроль: нетронутая старая Открыта, свежесозданная Открыта без движений
   (open_date == status_changed_at), а также давно закрытая вакансия (W49) НЕ попадают
   в «Только с движениями за период» за W51.
7. Проверка всех режимов (историческая неделя, произвольный период, текущая неделя SQL-ветка,
   весь период без дат) + RBAC рекрутера.
"""
import asyncio
import json
import os
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

os.environ["RMS_ALLOW_DEFAULT_SECRET"] = "1"
os.environ["ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

import openpyxl
import pytest
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from auth import create_access_token, get_password_hash
from database import Base, get_db
from models import (
    Dictionary,
    DictionaryType,
    User,
    UserRole,
    Vacancy,
    VacancyCandidateEvent,
    VacancyHistory,
    WeeklyReport,
)
from server import app, rms_key_builder


async def _build_env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    FastAPICache.init(InMemoryBackend(), prefix="test-rep-mov", key_builder=rms_key_builder)

    async with Session() as db:
        pwd = get_password_hash("Pass123!")
        sa = User(email="sa@mov.test", hashed_password=pwd, full_name="Супер Админ", role=UserRole.SUPERADMIN, is_active=True)
        rec1 = User(email="rec1@mov.test", hashed_password=pwd, full_name="Новикова Юлия", role=UserRole.RECRUITER, is_active=True)
        rec2 = User(email="rec2@mov.test", hashed_password=pwd, full_name="Другой Рекрутер", role=UserRole.RECRUITER, is_active=True)
        db.add_all([sa, rec1, rec2])
        await db.flush()

        statuses = {}
        for name in (
            "Открыта", "Hold", "Отмена", "Закрыта",
            "Преоффер", "Проверка СБ", "Согласование фин условий",
            "Оффер", "Подготовка документов", "Выход",
        ):
            d = Dictionary(type=DictionaryType.VACANCY_STATUS, value=name)
            db.add(d)
            statuses[name] = d

        role_be = Dictionary(type=DictionaryType.IT_ROLE, value="Backend")
        role_qa = Dictionary(type=DictionaryType.IT_ROLE, value="QA")
        role_pm = Dictionary(type=DictionaryType.IT_ROLE, value="PM")
        src_hh = Dictionary(type=DictionaryType.SOURCE, value="hh")
        db.add_all([role_be, role_qa, role_pm, src_hh])
        await db.flush()

        # Фиксированные прошлые недели в 2025 году (всегда исторический срез!)
        # 2025-W49: 01.12.2025 - 07.12.2025
        # 2025-W50: 08.12.2025 - 14.12.2025
        # 2025-W51: 15.12.2025 - 21.12.2025  (18 декабря = четверг W51)
        # 2025-W52: 22.12.2025 - 28.12.2025

        # 1. Точный кейс руководителя: оффер+принят в W50, закрыта 18.12 (W51) с нулевой воронкой в W51
        v_closed_dec18 = Vacancy(
            vacancy_id="9001", position_name="Closed Dec 18 Cross-Week",
            status_id=statuses["Закрыта"].id, it_role_id=role_be.id, recruiter_id=rec1.id,
            open_date=date(2025, 11, 1), status_changed_at=date(2025, 12, 18), close_date=date(2025, 12, 18),
            candidate_name="Иванов И.И.",
        )

        # 2. Ручной перевод в Hold в W51 (16.12) без числовых движений в воронке
        v_hold_w51 = Vacancy(
            vacancy_id="9002", position_name="Hold W51 No Funnel",
            status_id=statuses["Hold"].id, it_role_id=role_qa.id, recruiter_id=rec1.id,
            open_date=date(2025, 12, 16), status_changed_at=date(2025, 12, 16),
        )

        # 3. Ручная Отмена в W51 (17.12) без числовых движений в воронке
        v_cancel_w51 = Vacancy(
            vacancy_id="9003", position_name="Cancel W51 No Funnel",
            status_id=statuses["Отмена"].id, it_role_id=role_be.id, recruiter_id=rec2.id,
            open_date=date(2025, 11, 10), status_changed_at=date(2025, 12, 17),
        )

        # 4. Перекрытие статусов: W50 -> Hold (10.12), W51 -> возврат в Открыта (18.12), 0 воронки
        v_hold_then_reopen = Vacancy(
            vacancy_id="9004", position_name="Hold W50 Reopen W51",
            status_id=statuses["Открыта"].id, it_role_id=role_pm.id, recruiter_id=rec1.id,
            open_date=date(2025, 11, 5), status_changed_at=date(2025, 12, 18),
        )

        # 5. Переход этапа кандидата: Преоффер в W50 -> Отказ финалисту в W51 (0 воронки в W51!)
        v_stage_move_w51 = Vacancy(
            vacancy_id="9005", position_name="Finalist Rejected W51",
            status_id=statuses["Открыта"].id, it_role_id=role_qa.id, recruiter_id=rec1.id,
            open_date=date(2025, 11, 12), status_changed_at=date(2025, 12, 19),
            finalist_rejection_reason="Не прошел проверку СБ",
        )

        # 6. Закрыта через CANDIDATE_EVENT уже в W52 (22.12), а в W51 была в статусе Выход
        v_closed_w52_cand = Vacancy(
            vacancy_id="9006", position_name="Closed in W52 via Candidate",
            status_id=statuses["Закрыта"].id, it_role_id=role_be.id, recruiter_id=rec1.id,
            open_date=date(2025, 11, 15), status_changed_at=date(2025, 12, 22), close_date=date(2025, 12, 22),
            candidate_name="Петров П.П.",
        )

        # 7. Обычная вакансия с числовым движением в W51 (резюме=2)
        v_funnel_w51 = Vacancy(
            vacancy_id="9007", position_name="Funnel Activity W51",
            status_id=statuses["Открыта"].id, it_role_id=role_be.id, recruiter_id=rec1.id,
            open_date=date(2025, 11, 1),
        )

        # 8. НЕГАТИВ: старая открытая вакансия без движений вообще
        v_idle_old = Vacancy(
            vacancy_id="9008", position_name="Idle Old Open",
            status_id=statuses["Открыта"].id, it_role_id=role_pm.id, recruiter_id=rec1.id,
            open_date=date(2025, 10, 1),
        )

        # 9. НЕГАТИВ: свежесозданная открытая вакансия в W51 (open_date == status_changed_at, 0 движений)
        v_fresh_open_w51 = Vacancy(
            vacancy_id="9009", position_name="Fresh Untouched Open W51",
            status_id=statuses["Открыта"].id, it_role_id=role_pm.id, recruiter_id=rec1.id,
            open_date=date(2025, 12, 18), status_changed_at=date(2025, 12, 18),
        )

        # 10. НЕГАТИВ: закрыта ещё в W49 (03.12), в W51 никаких движений
        v_closed_w49 = Vacancy(
            vacancy_id="9010", position_name="Closed Earlier W49",
            status_id=statuses["Закрыта"].id, it_role_id=role_qa.id, recruiter_id=rec1.id,
            open_date=date(2025, 10, 1), status_changed_at=date(2025, 12, 3), close_date=date(2025, 12, 3),
        )

        # 11. Текущая неделя (SQL-ветка, cutoff_date is None): закрыта сегодня без числовых показателей
        today = date.today()
        cur_year, cur_week, _ = today.isocalendar()
        v_closed_today_sql = Vacancy(
            vacancy_id="9011", position_name="Closed Today SQL Path",
            status_id=statuses["Закрыта"].id, it_role_id=role_be.id, recruiter_id=rec1.id,
            open_date=today - timedelta(days=20), status_changed_at=today, close_date=today,
        )

        db.add_all([
            v_closed_dec18, v_hold_w51, v_cancel_w51, v_hold_then_reopen,
            v_stage_move_w51, v_closed_w52_cand, v_funnel_w51,
            v_idle_old, v_fresh_open_w51, v_closed_w49, v_closed_today_sql,
        ])
        await db.flush()

        # Еженедельные отчёты
        db.add_all([
            # v_closed_dec18: оффер и принят были в W50, а в W51 — пустой отчёт (0,0,0,0,0,0)
            WeeklyReport(
                vacancy_id=v_closed_dec18.id, year=2025, week_number=50,
                week_start=date(2025, 12, 8), offer_made=1, offer_accepted=1,
            ),
            WeeklyReport(
                vacancy_id=v_closed_dec18.id, year=2025, week_number=51,
                week_start=date(2025, 12, 15), resumes_sent=0, offer_made=0, offer_accepted=0,
            ),
            # v_hold_w51: нулевой отчёт в W51
            WeeklyReport(
                vacancy_id=v_hold_w51.id, year=2025, week_number=51,
                week_start=date(2025, 12, 15), resumes_sent=0,
            ),
            # v_stage_move_w51: оффер в W50, в W51 всё по нулям
            WeeklyReport(
                vacancy_id=v_stage_move_w51.id, year=2025, week_number=50,
                week_start=date(2025, 12, 8), offer_made=1,
            ),
            # v_funnel_w51: резюме в W51
            WeeklyReport(
                vacancy_id=v_funnel_w51.id, year=2025, week_number=51,
                week_start=date(2025, 12, 15), resumes_sent=2,
            ),
            # v_fresh_open_w51: нулевой отчёт при создании
            WeeklyReport(
                vacancy_id=v_fresh_open_w51.id, year=2025, week_number=51,
                week_start=date(2025, 12, 15), resumes_sent=0,
            ),
            # v_closed_w52_cand: резюме в W51 (чтобы проверить, что в W51 она не исчезла после закрытия в W52!)
            WeeklyReport(
                vacancy_id=v_closed_w52_cand.id, year=2025, week_number=51,
                week_start=date(2025, 12, 15), resumes_sent=1,
            ),
        ])

        # События кандидатов
        db.add_all([
            VacancyCandidateEvent(
                vacancy_id=v_closed_dec18.id, vacancy_code="9001", position_name=v_closed_dec18.position_name,
                candidate_name="Иванов И.И.", stage="Закрыта", is_offer=True,
                event_date=date(2025, 12, 10), week_number=50, year=2025,
                offer_made_week=50, offer_made_year=2025,
                offer_accepted_week=50, offer_accepted_year=2025,
                owner_recruiter_id=rec1.id, owner_recruiter_name=rec1.full_name,
            ),
            VacancyCandidateEvent(
                vacancy_id=v_stage_move_w51.id, vacancy_code="9005", position_name=v_stage_move_w51.position_name,
                candidate_name="Сидоров С.С.", stage="Отказ финалисту", is_offer=True,
                offer_rejection_reason="Не прошел проверку СБ",
                event_date=date(2025, 12, 10), week_number=50, year=2025,
                offer_made_week=50, offer_made_year=2025,
                rejected_week=51, rejected_year=2025,
                owner_recruiter_id=rec1.id, owner_recruiter_name=rec1.full_name,
            ),
            VacancyCandidateEvent(
                vacancy_id=v_closed_w52_cand.id, vacancy_code="9006", position_name=v_closed_w52_cand.position_name,
                candidate_name="Петров П.П.", stage="Закрыта", is_offer=True,
                event_date=date(2025, 12, 16), week_number=51, year=2025,
                offer_made_week=50, offer_made_year=2025,
                offer_accepted_week=50, offer_accepted_year=2025,
                owner_recruiter_id=rec1.id, owner_recruiter_name=rec1.full_name,
            ),
        ])

        # История изменений
        db.add_all([
            VacancyHistory(
                vacancy_id=v_closed_dec18.id, user_id=rec1.id, action_type="CANDIDATE_EVENT",
                created_at=datetime(2025, 12, 18, 12, 0, tzinfo=timezone.utc),
                status_name_snapshot="Закрыта",
                changes=json.dumps({"Этап": {"old": "Выход", "new": "Закрыта"}}, ensure_ascii=False),
            ),
            VacancyHistory(
                vacancy_id=v_hold_w51.id, user_id=rec1.id, action_type="UPDATE",
                created_at=datetime(2025, 12, 16, 10, 0, tzinfo=timezone.utc),
                status_name_snapshot="Hold",
                changes=json.dumps({
                    "Статус вакансии": {"old": "Открыта", "new": "Hold"},
                    "Дата изменения статуса": {"old": "—", "new": "16.12.2025"},
                }, ensure_ascii=False),
            ),
            VacancyHistory(
                vacancy_id=v_hold_then_reopen.id, user_id=rec1.id, action_type="UPDATE",
                created_at=datetime(2025, 12, 10, 10, 0, tzinfo=timezone.utc),
                status_name_snapshot="Hold",
                changes=json.dumps({
                    "Статус вакансии": {"old": "Открыта", "new": "Hold"},
                    "Дата изменения статуса": {"old": "—", "new": "10.12.2025"},
                }, ensure_ascii=False),
            ),
            VacancyHistory(
                vacancy_id=v_hold_then_reopen.id, user_id=rec1.id, action_type="UPDATE",
                created_at=datetime(2025, 12, 18, 11, 0, tzinfo=timezone.utc),
                status_name_snapshot="Открыта",
                changes=json.dumps({
                    "Статус вакансии": {"old": "Hold", "new": "Открыта"},
                    "Дата изменения статуса": {"old": "10.12.2025", "new": "18.12.2025"},
                }, ensure_ascii=False),
            ),
            VacancyHistory(
                vacancy_id=v_closed_w52_cand.id, user_id=rec1.id, action_type="CANDIDATE_EVENT",
                created_at=datetime(2025, 12, 22, 9, 0, tzinfo=timezone.utc),
                status_name_snapshot="Закрыта",
                changes=json.dumps({"Этап": {"old": "Выход", "new": "Закрыта"}}, ensure_ascii=False),
            ),
        ])

        await db.commit()

        meta = {
            "cur_year": cur_year,
            "cur_week": cur_week,
            "today": today,
            "sa_hdr": {"Authorization": f"Bearer {create_access_token({'sub': sa.email, 'role': sa.role.value})}"},
            "rec1_hdr": {"Authorization": f"Bearer {create_access_token({'sub': rec1.email, 'role': rec1.role.value})}"},
            "st_closed": statuses["Закрыта"].id,
            "st_hold": statuses["Hold"].id,
            "st_cancel": statuses["Отмена"].id,
            "st_exit": statuses["Выход"].id,
            "v_closed_dec18": v_closed_dec18.id,
            "v_hold_w51": v_hold_w51.id,
            "v_cancel_w51": v_cancel_w51.id,
            "v_hold_then_reopen": v_hold_then_reopen.id,
            "v_stage_move_w51": v_stage_move_w51.id,
            "v_closed_w52_cand": v_closed_w52_cand.id,
            "v_funnel_w51": v_funnel_w51.id,
            "v_idle_old": v_idle_old.id,
            "v_fresh_open_w51": v_fresh_open_w51.id,
            "v_closed_w49": v_closed_w49.id,
            "v_closed_today_sql": v_closed_today_sql.id,
        }
    return engine, meta


@pytest.mark.asyncio
async def test_only_active_work_includes_status_changes_and_closures_across_all_modes():
    engine, m = await _build_env()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            sa_hdr = m["sa_hdr"]
            rec1_hdr = m["rec1_hdr"]

            # 1. ИСТОРИЧЕСКАЯ НЕДЕЛЯ W51 (15.12–21.12.2025) с only_active_work=true (суперадмин)
            r_w51 = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 51, "only_active_work": "true", "limit": 200},
                headers=sa_hdr,
            )
            assert r_w51.status_code == 200
            by_id_w51 = {item["id"]: item for item in r_w51.json()["items"]}

            # Все вакансии с реальными движениями в W51 обязаны быть в списке:
            assert m["v_closed_dec18"] in by_id_w51, "Вакансия, закрытая 18.12 с нулевой воронкой в W51, пропала!"
            assert by_id_w51[m["v_closed_dec18"]]["status_name"] == "Закрыта"
            assert by_id_w51[m["v_closed_dec18"]]["close_date"] == "2025-12-18"
            assert by_id_w51[m["v_closed_dec18"]]["total_offer_made"] == 0
            assert by_id_w51[m["v_closed_dec18"]]["total_offer_accepted"] == 0

            assert m["v_hold_w51"] in by_id_w51, "Перевод в Hold в W51 без воронки не попал в движения!"
            assert m["v_cancel_w51"] in by_id_w51, "Отмена в W51 без воронки не попала в движения!"
            assert m["v_hold_then_reopen"] in by_id_w51, "Возврат Hold -> Открыта в W51 не попал в движения!"
            assert m["v_stage_move_w51"] in by_id_w51, "Отказ финалисту в W51 (rejected_week=51) не попал в движения!"
            assert m["v_funnel_w51"] in by_id_w51, "Вакансия с резюме в W51 не попала в движения!"

            # Откат закрытия через CANDIDATE_EVENT в W52: в W51 вакансия видна в статусе Выход!
            assert m["v_closed_w52_cand"] in by_id_w51, "Закрытие в W52 через кандидата сломало срез W51!"
            assert by_id_w51[m["v_closed_w52_cand"]]["status_name"] == "Выход"
            assert by_id_w51[m["v_closed_w52_cand"]]["close_date"] is None

            # Негативный контроль — НЕ должны попадать в W51:
            assert m["v_idle_old"] not in by_id_w51, "Нетронутая старая вакансия попала в движения!"
            assert m["v_fresh_open_w51"] not in by_id_w51, "Свежая Открыта без движений попала в движения!"
            assert m["v_closed_w49"] not in by_id_w51, "Закрытая ещё в W49 вакансия попала в W51!"

            # 2. Произвольный диапазон дат (15.12–21.12.2025) с only_active_work=true -> 1-в-1 совпадение с W51!
            r_custom = await client.get(
                "/api/reports/all",
                params={"start_date": "2025-12-15", "end_date": "2025-12-21", "only_active_work": "true", "limit": 200},
                headers=sa_hdr,
            )
            assert r_custom.status_code == 200
            assert {item["id"] for item in r_custom.json()["items"]} == set(by_id_w51.keys())

            # 3. Взаимозависимые опции фильтров (/api/reports/filter-options) включают Закрыта, Hold, Отмена
            r_opts = await client.get(
                "/api/reports/filter-options",
                params={"year": 2025, "week_number": 51, "only_active_work": "true"},
                headers=sa_hdr,
            )
            assert r_opts.status_code == 200
            opt_status_ids = {x["id"] for x in r_opts.json()["status_name"]["items"]}
            assert {m["st_closed"], m["st_hold"], m["st_cancel"], m["st_exit"]}.issubset(opt_status_ids)

            # 4. Excel-выгрузка (/api/reports/all/export) за W51 с only_active_work=true содержит v_closed_dec18
            r_exp = await client.get(
                "/api/reports/all/export",
                params={"year": 2025, "week_number": 51, "only_active_work": "true"},
                headers=sa_hdr,
            )
            assert r_exp.status_code == 200
            wb = openpyxl.load_workbook(BytesIO(r_exp.content))
            ws = wb.active
            headers_row = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
            id_col = headers_row.index("ID вакансии") + 1
            exported_codes = {str(ws.cell(r, id_col).value) for r in range(2, ws.max_row + 1)}
            assert {"9001", "9002", "9003", "9004", "9005", "9006", "9007"}.issubset(exported_codes)
            assert "9008" not in exported_codes
            assert "9009" not in exported_codes
            assert "9010" not in exported_codes

            # 5. Историческая неделя W50: v_hold_then_reopen уходила в Hold 10.12 (перезаписано в W51!) -> видна в W50!
            r_w50 = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 50, "only_active_work": "true", "limit": 200},
                headers=sa_hdr,
            )
            assert r_w50.status_code == 200
            by_id_w50 = {item["id"]: item for item in r_w50.json()["items"]}
            assert m["v_hold_then_reopen"] in by_id_w50
            assert by_id_w50[m["v_hold_then_reopen"]]["status_name"] == "Hold"
            assert m["v_closed_dec18"] in by_id_w50  # оффер+принят в W50
            assert m["v_idle_old"] not in by_id_w50

            # 6. Историческая неделя W52: v_closed_w52_cand закрылась 22.12 без числовой воронки -> видна в W52!
            r_w52 = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 52, "only_active_work": "true", "limit": 200},
                headers=sa_hdr,
            )
            assert r_w52.status_code == 200
            by_id_w52 = {item["id"]: item for item in r_w52.json()["items"]}
            assert m["v_closed_w52_cand"] in by_id_w52
            assert by_id_w52[m["v_closed_w52_cand"]]["status_name"] == "Закрыта"
            assert m["v_closed_dec18"] not in by_id_w52

            # 7. Текущая неделя (SQL-ветка, cutoff_date is None): закрытая сегодня без воронки -> видна!
            r_cur = await client.get(
                "/api/reports/all",
                params={
                    "year": m["cur_year"],
                    "week_number": m["cur_week"],
                    "only_active_work": "true",
                    "limit": 200,
                },
                headers=sa_hdr,
            )
            assert r_cur.status_code == 200
            cur_ids = {item["id"] for item in r_cur.json()["items"]}
            assert m["v_closed_today_sql"] in cur_ids, "В SQL-ветке текущей недели закрытая сегодня вакансия пропала!"
            assert m["v_idle_old"] not in cur_ids

            # 8. Весь период без дат (SQL-ветка all_time): закрытые и менявшие статус видны, idle/fresh_open — нет!
            r_all_time = await client.get(
                "/api/reports/all",
                params={"only_active_work": "true", "limit": 200},
                headers=sa_hdr,
            )
            assert r_all_time.status_code == 200
            all_time_ids = {item["id"] for item in r_all_time.json()["items"]}
            assert m["v_closed_dec18"] in all_time_ids
            assert m["v_hold_w51"] in all_time_ids
            assert m["v_closed_today_sql"] in all_time_ids
            assert m["v_idle_old"] not in all_time_ids
            assert m["v_fresh_open_w51"] not in all_time_ids

            # 9. RBAC рекрутера rec1: видит свои движения за W51, не видит чужую v_cancel_w51 (rec2)
            r_rec1 = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 51, "only_active_work": "true", "limit": 200},
                headers=rec1_hdr,
            )
            assert r_rec1.status_code == 200
            rec1_ids = {item["id"] for item in r_rec1.json()["items"]}
            assert m["v_closed_dec18"] in rec1_ids
            assert m["v_hold_w51"] in rec1_ids
            assert m["v_cancel_w51"] not in rec1_ids
            assert m["v_idle_old"] not in rec1_ids
            assert m["v_fresh_open_w51"] not in rec1_ids
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_e2e_api_cross_week_close_and_hold_appear_in_only_active_work():
    """
    Сквозной E2E-тест через реальные API-эндпоинты:
    1. Рекрутер создаёт вакансию и заводит кандидата на «Оффер принят» на прошлой неделе
       (offer_made=1, offer_accepted=1 записываются в прошлую неделю).
    2. На текущей неделе рекрутер переводит этого же кандидата в «Закрыта»
       (числовые счётчики текущей недели остаются 0!).
    3. На вкладке «Отчёты» за текущую неделю с галочкой «Только с движениями за период»
       вакансия ОБЯЗАНА отображаться со статусом «Закрыта» (и в filter-options, и в Excel).
    4. Вторая вакансия переводится в «Hold» вручную без отчёта — тоже обязана отображаться.
    5. Третья свежесозданная «Открыта» без движений — НЕ должна отображаться.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    FastAPICache.init(InMemoryBackend(), prefix="test-rep-mov-e2e", key_builder=rms_key_builder)

    try:
        async with Session() as db:
            pwd = get_password_hash("Pass123!")
            rec = User(email="rec@e2e-mov.test", hashed_password=pwd, full_name="Рекрутер E2E", role=UserRole.RECRUITER, is_active=True)
            db.add(rec)
            dicts = {}
            for name in ("Открыта", "Hold", "Отмена", "Закрыта", "Оффер", "Выход"):
                d = Dictionary(type=DictionaryType.VACANCY_STATUS, value=name)
                db.add(d)
                dicts[name] = d
            src = Dictionary(type=DictionaryType.SOURCE, value="hh")
            db.add(src)
            await db.commit()
            await db.refresh(rec)
            for d in dicts.values():
                await db.refresh(d)
            await db.refresh(src)

        hdr = {"Authorization": f"Bearer {create_access_token({'sub': rec.email, 'role': rec.role.value})}"}
        today = date.today()
        cur_year, cur_week, _ = today.isocalendar()
        prev_day = today - timedelta(days=7)
        prev_year, prev_week, _ = prev_day.isocalendar()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Создаём 3 вакансии
            v_close = (await client.post("/api/vacancies", json={
                "position_name": "E2E Cross-Week Close",
                "status_id": dicts["Открыта"].id,
                "quantity": 1,
            }, headers=hdr)).json()

            v_hold = (await client.post("/api/vacancies", json={
                "position_name": "E2E Hold Without Funnel",
                "status_id": dicts["Открыта"].id,
                "quantity": 1,
            }, headers=hdr)).json()

            v_untouched = (await client.post("/api/vacancies", json={
                "position_name": "E2E Untouched Fresh Open",
                "status_id": dicts["Открыта"].id,
                "quantity": 1,
            }, headers=hdr)).json()

            # На прошлой неделе кандидат принимает оффер (offer_made=1, offer_accepted=1 в prev_week)
            ev_r = await client.post("/api/events/candidates", json={
                "vacancy_id": v_close["id"],
                "candidate_name": "Финалист Тестовый",
                "stage": "Выход",
                "event_date": prev_day.isoformat(),
                "source_id": src.id,
            }, headers=hdr)
            assert ev_r.status_code in (200, 201), ev_r.text
            ev_id = ev_r.json()["id"]

            # На текущей неделе переводим кандидата в «Закрыта»
            upd_r = await client.patch(f"/api/events/candidates/{ev_id}", json={
                "stage": "Закрыта",
                "report_week_number": cur_week,
                "report_year": cur_year,
            }, headers=hdr)
            assert upd_r.status_code == 200, upd_r.text

            # Вторую вакансию переводим в Hold без воронки
            hold_r = await client.patch(f"/api/vacancies/{v_hold['id']}", json={
                "status_id": dicts["Hold"].id,
            }, headers=hdr)
            assert hold_r.status_code == 200, hold_r.text

            # Проверяем Отчёты за текущую неделю с «Только с движениями за период»
            rep_cur = await client.get(
                "/api/reports/all",
                params={"year": cur_year, "week_number": cur_week, "only_active_work": "true"},
                headers=hdr,
            )
            assert rep_cur.status_code == 200
            cur_by_id = {x["id"]: x for x in rep_cur.json()["items"]}

            assert v_close["id"] in cur_by_id, "Закрытая через кандидата вакансия (оффер был на прошлой неделе) не показана!"
            assert cur_by_id[v_close["id"]]["status_name"] == "Закрыта"
            assert cur_by_id[v_close["id"]]["total_offer_made"] == 0
            assert cur_by_id[v_close["id"]]["total_offer_accepted"] == 0

            assert v_hold["id"] in cur_by_id, "Вакансия, переведённая в Hold без воронки, не показана!"
            assert cur_by_id[v_hold["id"]]["status_name"] == "Hold"

            assert v_untouched["id"] not in cur_by_id, "Свежая открытая вакансия без движений не должна попадать в фильтр!"

            # Также проверяем Excel-выгрузку за текущую неделю
            exp_r = await client.get(
                "/api/reports/all/export",
                params={"year": cur_year, "week_number": cur_week, "only_active_work": "true"},
                headers=hdr,
            )
            assert exp_r.status_code == 200 and exp_r.content[:2] == b"PK"
            wb = openpyxl.load_workbook(BytesIO(exp_r.content))
            ws = wb.active
            assert ws.max_row == 3  # 1 header + 2 rows (v_close, v_hold)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(test_only_active_work_includes_status_changes_and_closures_across_all_modes())
    asyncio.run(test_e2e_api_cross_week_close_and_hold_appear_in_only_active_work())
    print("REPORTS MOVEMENTS FILTER TESTS PASSED 100%!")
