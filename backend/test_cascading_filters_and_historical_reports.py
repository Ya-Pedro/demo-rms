import asyncio
import json
import os
from datetime import date, datetime, timezone
from io import BytesIO

os.environ["RMS_ALLOW_DEFAULT_SECRET"] = "1"
os.environ["ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

try:
    import pytest
    asyncio_mark = pytest.mark.asyncio
except ImportError:
    def asyncio_mark(fn):
        return fn

import httpx
import openpyxl
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from auth import create_access_token, get_password_hash
from database import Base, get_db
from models import (
    Dictionary,
    DictionaryType,
    User,
    UserRole,
    Vacancy,
    VacancyHistory,
    WeeklyReport,
)
from server import app, rms_key_builder


async def _setup_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    @event.listens_for(engine.sync_engine, "connect")
    def _register_utf8_lower(dbapi_conn, _conn_record):
        dbapi_conn.create_function("lower", 1, lambda s: s.lower() if isinstance(s, str) else s)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    async with SessionLocal() as db:
        pwd = get_password_hash("TestPass123!")
        sa = User(email="sa@test.ru", hashed_password=pwd, full_name="Super Admin", role=UserRole.SUPERADMIN, is_active=True)
        rec1 = User(email="rec1@test.ru", hashed_password=pwd, full_name="Иванов Иван", role=UserRole.RECRUITER, is_active=True)
        rec2 = User(email="rec2@test.ru", hashed_password=pwd, full_name="Петров Петр", role=UserRole.RECRUITER, is_active=True)
        db.add_all([sa, rec1, rec2])

        st_open = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Открыта", sort_order=1)
        st_offer = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Оффер", sort_order=2)
        st_closed = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Закрыта", sort_order=3)
        st_cancel = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Отмена", sort_order=4)
        st_hold = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Hold", sort_order=5)

        role_py = Dictionary(type=DictionaryType.IT_ROLE, value="Python разработчик", sort_order=1)
        role_java = Dictionary(type=DictionaryType.IT_ROLE, value="Java разработчик", sort_order=2)
        role_qa = Dictionary(type=DictionaryType.IT_ROLE, value="QA инженер", sort_order=3)
        role_unused = Dictionary(type=DictionaryType.IT_ROLE, value="Неиспользуемая роль", sort_order=4)

        lvl_mid = Dictionary(type=DictionaryType.SPECIALIST_LEVEL, value="Middle", sort_order=1)
        lvl_sen = Dictionary(type=DictionaryType.SPECIALIST_LEVEL, value="Senior", sort_order=2)

        proj_a = Dictionary(type=DictionaryType.PROJECT, value="Альфа", sort_order=1)
        proj_b = Dictionary(type=DictionaryType.PROJECT, value="Бета", sort_order=2)

        feas_aurora = Dictionary(type=DictionaryType.FEASIBILITY, value="ТЭО Аврора", sort_order=1)

        rej_family = Dictionary(type=DictionaryType.OFFER_REJECTION_REASON, value="Личные / семейные обстоятельства", sort_order=1)
        rej_salary = Dictionary(type=DictionaryType.OFFER_REJECTION_REASON, value="Заработная плата / Условия / Проект / Стек технологий", sort_order=2)
        rej_other = Dictionary(type=DictionaryType.OFFER_REJECTION_REASON, value="Выбрал другое предложение", sort_order=3)

        db.add_all([
            st_open, st_offer, st_closed, st_cancel, st_hold,
            role_py, role_java, role_qa, role_unused,
            lvl_mid, lvl_sen, proj_a, proj_b, feas_aurora,
            rej_family, rej_salary, rej_other,
        ])
        await db.flush()

        # 1. Вакансия для рекрутера rec1: Python, Middle, Альфа, Открыта
        v1 = Vacancy(
            vacancy_id="1001", position_name="Python Middle Dev",
            status_id=st_open.id, it_role_id=role_py.id, level_id=lvl_mid.id, project_id=proj_a.id,
            recruiter_id=rec1.id, open_date=date(2025, 10, 1),
        )
        # 2. Вакансия для рекрутера rec1: Java, Senior, Бета, Оффер
        v2 = Vacancy(
            vacancy_id="1002", position_name="Java Senior Dev",
            status_id=st_offer.id, it_role_id=role_java.id, level_id=lvl_sen.id, project_id=proj_b.id,
            recruiter_id=rec1.id, open_date=date(2025, 10, 5),
        )
        # 3. Вакансия для rec2 (и co_recruiter=rec1): QA, Middle, Альфа, Открыта, гибридный ТЭО текст
        v3 = Vacancy(
            vacancy_id="1003", position_name="QA Middle",
            status_id=st_open.id, it_role_id=role_qa.id, level_id=lvl_mid.id, project_id=proj_a.id,
            recruiter_id=rec2.id, co_recruiter_id=rec1.id, feasibility_text="ТЭО Аврора",
            open_date=date(2025, 10, 10),
        )
        # 4. Историческая вакансия 7974 (воспроизведение видео):
        #    Нед 43 (2025-10-19..25): создана Открытой + причина отказа "Личные / семейные обстоятельства"
        #    Нед 46 (2025-11-15): отчет без текстовых изменений
        #    Нед 47 (2025-11-16..22): изменений текста не было
        #    Нед 48 (2025-11-23, 27): Тимлид, кандидат Головань -> Шилин, статус Оффер, дата статуса 27.11.2025, город Брянск, причина ЗП
        #    Нед 49 (2025-11-30): кандидат Шилин -> Кузнецов (ещё более новое изменение)
        v_7974 = Vacancy(
            vacancy_id="7974", position_name="Разработчик",
            status_id=st_offer.id, it_role_id=role_py.id, level_id=lvl_mid.id, project_id=proj_a.id,
            recruiter_id=rec2.id, open_date=date(2025, 10, 19),
            status_changed_at=date(2025, 11, 27),
            team_lead_text="Бабич Дмитрий",
            city_text="Брянск",
            candidate_name="Кузнецов Сергей",
            offer_rejection_reason="Заработная плата / Условия / Проект / Стек технологий",
        )
        # 5. Вакансия закрытая в Нед 48 (2025-11-27), но в Нед 47 бывшая Открытой
        v_closed_w48 = Vacancy(
            vacancy_id="8001", position_name="Closed in W48",
            status_id=st_closed.id, it_role_id=role_java.id, level_id=lvl_sen.id, project_id=proj_b.id,
            recruiter_id=rec2.id, open_date=date(2025, 10, 10),
            close_date=date(2025, 11, 27), status_changed_at=date(2025, 11, 27),
        )
        # 6. Вакансия с отчётом за Нед 47, поданным в понедельник Нед 48 ("Неделя 47, 2025")
        v_cross_week = Vacancy(
            vacancy_id="8002", position_name="Cross Week Rejection",
            status_id=st_open.id, it_role_id=role_qa.id, level_id=lvl_mid.id, project_id=proj_a.id,
            recruiter_id=rec2.id, open_date=date(2025, 10, 15),
            offer_rejection_reason="Выбрал другое предложение",
        )
        # 7. Вакансия открытая только в Нед 48 (не должна попадать в Нед 47!)
        v_future_open = Vacancy(
            vacancy_id="8003", position_name="Opened in W48",
            status_id=st_open.id, it_role_id=role_qa.id, level_id=lvl_sen.id, project_id=proj_b.id,
            recruiter_id=rec2.id, open_date=date(2025, 11, 25),
        )

        db.add_all([v1, v2, v3, v_7974, v_closed_w48, v_cross_week, v_future_open])
        await db.flush()

        # WeeklyReports за 2025 год:
        # В Нед 47 (2025-11-17..23? Примечание: в 2025 году Неделя 47 = 17.11-23.11, Неделя 48 = 24.11-30.11!
        # Проверим ISO недели 2025: 2025-11-17..23 -> W47; 2025-11-24..30 -> W48; 2025-12-01..07 -> W49)
        db.add_all([
            WeeklyReport(vacancy_id=v1.id, year=2025, week_number=47, week_start=date(2025, 11, 17), resumes_sent=3),
            WeeklyReport(vacancy_id=v_7974.id, year=2025, week_number=46, week_start=date(2025, 11, 10), resumes_sent=10),
            WeeklyReport(vacancy_id=v_7974.id, year=2025, week_number=47, week_start=date(2025, 11, 17), resumes_sent=0),
            WeeklyReport(vacancy_id=v_7974.id, year=2025, week_number=48, week_start=date(2025, 11, 24), resumes_sent=5, offer_rejection_reason="Заработная плата / Условия / Проект / Стек технологий"),
        ])

        # История изменений:
        db.add_all([
            VacancyHistory(
                vacancy_id=v_7974.id, user_id=sa.id, action_type="CREATE",
                created_at=datetime(2025, 10, 19, 10, 0, tzinfo=timezone.utc),
                changes=json.dumps({
                    "ID вакансии": {"old": "—", "new": "7974"},
                    "Статус вакансии": {"old": "—", "new": "Открыта"},
                    "ИТ роль": {"old": "—", "new": "Python разработчик"},
                }, ensure_ascii=False),
            ),
            VacancyHistory(
                vacancy_id=v_7974.id, user_id=sa.id, action_type="OFFER_REJECTION",
                created_at=datetime(2025, 10, 25, 12, 0, tzinfo=timezone.utc),
                changes=json.dumps({
                    "Причина отказа от оффера": {"old": "—", "new": "Личные / семейные обстоятельства"},
                    "Неделя": {"old": "—", "new": "Неделя 43, 2025"},
                }, ensure_ascii=False),
            ),
            VacancyHistory(
                vacancy_id=v_7974.id, user_id=rec2.id, action_type="REPORT",
                created_at=datetime(2025, 11, 15, 15, 0, tzinfo=timezone.utc),
                changes=json.dumps({
                    "Передано заказчику": {"old": "—", "new": "10"},
                }, ensure_ascii=False),
            ),
            # Неделя 48 (24-30 ноября 2025):
            VacancyHistory(
                vacancy_id=v_7974.id, user_id=rec2.id, action_type="UPDATE",
                created_at=datetime(2025, 11, 24, 9, 0, tzinfo=timezone.utc),
                changes=json.dumps({
                    "Тимлид": {"old": "—", "new": "Бабич Дмитрий"},
                    "ФИО кандидата": {"old": "—", "new": "Головань Павел"},
                }, ensure_ascii=False),
            ),
            VacancyHistory(
                vacancy_id=v_7974.id, user_id=rec2.id, action_type="OFFER_REJECTION",
                created_at=datetime(2025, 11, 24, 11, 0, tzinfo=timezone.utc),
                # Имитация исторической записи от create_report, где old="—"
                changes=json.dumps({
                    "Причина отказа от оффера": {"old": "—", "new": "Заработная плата / Условия / Проект / Стек технологий"},
                    "Неделя": {"old": "—", "new": "Неделя 48, 2025"},
                }, ensure_ascii=False),
            ),
            VacancyHistory(
                vacancy_id=v_7974.id, user_id=rec2.id, action_type="UPDATE",
                created_at=datetime(2025, 11, 27, 14, 0, tzinfo=timezone.utc),
                changes=json.dumps({
                    "ФИО кандидата": {"old": "Головань Павел", "new": "Шилин Александр"},
                    "Статус вакансии": {"old": "Открыта", "new": "Оффер"},
                    "Дата изменения статуса": {"old": "—", "new": "27.11.2025"},
                    "Город": {"old": "—", "new": "Брянск"},
                }, ensure_ascii=False),
            ),
            # Неделя 49 (1 декабря 2025): еще одно изменение кандидата уже после Нед 48
            VacancyHistory(
                vacancy_id=v_7974.id, user_id=rec2.id, action_type="UPDATE",
                created_at=datetime(2025, 12, 1, 10, 0, tzinfo=timezone.utc),
                changes=json.dumps({
                    "ФИО кандидата": {"old": "Шилин Александр", "new": "Кузнецов Сергей"},
                }, ensure_ascii=False),
            ),
            # Закрытие v_closed_w48 в Неделю 48:
            VacancyHistory(
                vacancy_id=v_closed_w48.id, user_id=sa.id, action_type="UPDATE",
                created_at=datetime(2025, 11, 27, 16, 0, tzinfo=timezone.utc),
                changes=json.dumps({
                    "Статус вакансии": {"old": "Открыта", "new": "Закрыта"},
                    "Дата закрытия": {"old": "—", "new": "27.11.2025"},
                    "Дата изменения статуса": {"old": "—", "new": "27.11.2025"},
                }, ensure_ascii=False),
            ),
            # Кросс-недельная запись за Нед 47, сохранённая в понедельник Нед 48 (2025-11-24)
            VacancyHistory(
                vacancy_id=v_cross_week.id, user_id=rec2.id, action_type="OFFER_REJECTION",
                created_at=datetime(2025, 11, 24, 10, 0, tzinfo=timezone.utc),
                changes=json.dumps({
                    "Причина отказа от оффера": {"old": "—", "new": "Выбрал другое предложение"},
                    "Неделя": {"old": "—", "new": "Неделя 47, 2025"},
                }, ensure_ascii=False),
            ),
        ])

        await db.commit()

        meta = {
            "sa_id": sa.id,
            "rec1_id": rec1.id,
            "rec2_id": rec2.id,
            "st_open": st_open.id,
            "st_offer": st_offer.id,
            "st_closed": st_closed.id,
            "st_cancel": st_cancel.id,
            "st_hold": st_hold.id,
            "role_py": role_py.id,
            "role_java": role_java.id,
            "role_qa": role_qa.id,
            "role_unused": role_unused.id,
            "lvl_mid": lvl_mid.id,
            "lvl_sen": lvl_sen.id,
            "proj_a": proj_a.id,
            "proj_b": proj_b.id,
            "feas_aurora": feas_aurora.id,
            "v_cross_id": v_cross_week.id,
        }

    FastAPICache.init(InMemoryBackend(), prefix="test-cascading", key_builder=rms_key_builder)
    tok_sa = create_access_token({"sub": "sa@test.ru", "role": "superadmin"})
    tok_r2 = create_access_token({"sub": "rec2@test.ru", "role": "recruiter"})
    return engine, meta, {"Authorization": f"Bearer {tok_sa}"}, {"Authorization": f"Bearer {tok_r2}"}


@asyncio_mark
async def test_cascading_filters_and_historical_reports():
    engine, m, hdr_sa, hdr_r2 = await _setup_db()
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # ================================================================
            # 1. ВЗАИМОЗАВИСИМЫЕ ФИЛЬТРЫ НА ВКЛАДКЕ «ВАКАНСИИ»
            # ================================================================
            # 1.1 Без фильтров: неиспользуемая ИТ роль не попадает в опции
            r0 = await client.get("/api/vacancies/filter-options", headers=hdr_sa)
            assert r0.status_code == 200
            d0 = r0.json()
            role_ids_all = {x["id"] for x in d0["it_role_id"]["items"]}
            assert role_ids_all == {m["role_py"], m["role_java"], m["role_qa"]}
            assert m["role_unused"] not in role_ids_all

            # 1.2 Выбираем рекрутера rec1 -> в колонке «ИТ роль» остаются только его основные вакансии (Python, Java),
            # а v3 (где rec1 только доп. рекрутер) НЕ попадает в фильтр основного рекрутера;
            # при этом в самом фильтре рекрутеров по-прежнему видны все рекрутеры (можно добавить ещё)
            r1 = await client.get(
                "/api/vacancies/filter-options",
                params={"recruiter_id": [m["rec1_id"]]},
                headers=hdr_sa,
            )
            assert r1.status_code == 200
            d1 = r1.json()
            assert {x["id"] for x in d1["it_role_id"]["items"]} == {m["role_py"], m["role_java"]}
            assert d1["it_role_id"]["has_empty"] is False
            assert {x["id"] for x in d1["status_id"]["items"]} == {m["st_open"], m["st_offer"]}
            assert {x["id"] for x in d1["recruiter_id"]["items"]} == {m["rec1_id"], m["rec2_id"]}

            # 1.2b Регрессия #7948: выбор доп. рекрутера rec1 показывает в фильтре «Рекрутер» ТОЛЬКО rec2 (не rec1!),
            # а одновременный выбор co_recruiter_id=rec1 и recruiter_id=rec1 возвращает 0 вакансий
            r_co_opts = await client.get(
                "/api/vacancies/filter-options",
                params={"co_recruiter_id": [m["rec1_id"]]},
                headers=hdr_sa,
            )
            assert r_co_opts.status_code == 200
            d_co = r_co_opts.json()
            assert [x["id"] for x in d_co["recruiter_id"]["items"]] == [m["rec2_id"]]
            assert [x["id"] for x in d_co["it_role_id"]["items"]] == [m["role_qa"]]

            r_co_and_rec = await client.get(
                "/api/vacancies",
                params={"co_recruiter_id": [m["rec1_id"]], "recruiter_id": [m["rec1_id"]]},
                headers=hdr_sa,
            )
            assert r_co_and_rec.status_code == 200
            assert r_co_and_rec.json()["total"] == 0

            # 1.3 Добавляем уровень Senior -> при rec1 + Senior в «ИТ роль» остаётся только Java!
            r2 = await client.get(
                "/api/vacancies/filter-options",
                params={"recruiter_id": [m["rec1_id"]], "level_id": [m["lvl_sen"]]},
                headers=hdr_sa,
            )
            d2 = r2.json()
            assert [x["id"] for x in d2["it_role_id"]["items"]] == [m["role_java"]]
            assert [x["id"] for x in d2["project_id"]["items"]] == [m["proj_b"]]

            # 1.4 Гибридное ТЭО ("ТЭО Аврора" только у v3): выбор ТЭО Аврора сужает ИТ роль до [QA]
            r_feas = await client.get(
                "/api/vacancies/filter-options",
                params={"feasibility_id": [m["feas_aurora"]]},
                headers=hdr_sa,
            )
            assert [x["id"] for x in r_feas.json()["it_role_id"]["items"]] == [m["role_qa"]]

            # 1.5 Рекрутер с exclude_status_id не видит закрытых/отменённых статусов и опций от закрытых вакансий
            r_rec2 = await client.get(
                "/api/vacancies/filter-options",
                params={"exclude_status_id": [m["st_closed"], m["st_cancel"], m["st_hold"]]},
                headers=hdr_r2,
            )
            dr2 = r_rec2.json()
            assert m["st_closed"] not in {x["id"] for x in dr2["status_id"]["items"]}
            assert {x["id"] for x in dr2["status_id"]["items"]} == {m["st_open"], m["st_offer"]}

            # 1.6 Текстовый фильтр сужает выпадающие списки (position_name="Cross Week" -> только QA)
            r_txt = await client.get(
                "/api/vacancies/filter-options",
                params={"search_position_name": "Cross Week"},
                headers=hdr_sa,
            )
            assert [x["id"] for x in r_txt.json()["it_role_id"]["items"]] == [m["role_qa"]]

            # ================================================================
            # 2. ВЗАИМОЗАВИСИМЫЕ ФИЛЬТРЫ НА ВКЛАДКЕ «ОТЧЁТЫ»
            # ================================================================
            # 2.1 «Только с движениями за период» в Нед 47 сужает отчёты только к v1 -> Python, Middle, rec1
            rr_act = await client.get(
                "/api/reports/filter-options",
                params={"year": 2025, "week_number": 47, "only_active_work": "true"},
                headers=hdr_sa,
            )
            assert rr_act.status_code == 200
            dr_act = rr_act.json()
            assert [x["id"] for x in dr_act["it_role_name"]["items"]] == [m["role_py"]]
            assert [x["id"] for x in dr_act["recruiter_name"]["items"]] == [m["rec1_id"]]

            # 2.2 Выбор рекрутера rec1 в Отчётах (без периода) сужает ИТ роли строго к его основным вакансиям
            rr_r1 = await client.get(
                "/api/reports/filter-options",
                params={"recruiter_name": [m["rec1_id"]], "level_name": [m["lvl_mid"]]},
                headers=hdr_sa,
            )
            assert {x["id"] for x in rr_r1.json()["it_role_name"]["items"]} == {m["role_py"]}

            # 2.2b Регрессия #7948 на Отчётах: фильтр по доп. рекрутеру rec1 -> в фильтре «Рекрутер» только rec2
            rr_co_opts = await client.get(
                "/api/reports/filter-options",
                params={"co_recruiter_name": [m["rec1_id"]]},
                headers=hdr_sa,
            )
            assert rr_co_opts.status_code == 200
            assert [x["id"] for x in rr_co_opts.json()["recruiter_name"]["items"]] == [m["rec2_id"]]
            rr_co_and_rec = await client.get(
                "/api/reports/all",
                params={"co_recruiter_name": [m["rec1_id"]], "recruiter_name": [m["rec1_id"]]},
                headers=hdr_sa,
            )
            assert rr_co_and_rec.status_code == 200
            assert rr_co_and_rec.json()["total"] == 0

            # ================================================================
            # 3. ИСТОРИЧЕСКИЕ СРЕЗЫ ТЕКСТОВЫХ ПОЛЕЙ В «ОТЧЁТАХ» ПО НЕДЕЛЯМ
            # ================================================================
            # 3.1 Вакансия 7974 в Неделю 47 (17.11–23.11.2025):
            # - Воронка: Нед 47 = 0
            # - Статус: "Открыта" (НЕ "Оффер" из Нед 48!)
            # - ФИО кандидата: None (НЕ "Шилин" из Нед 48 и НЕ "Кузнецов" из Нед 49!)
            # - Тимлид, Город, Дата изменения статуса: None (появились только в Нед 48!)
            # - Причина отказа: "Личные / семейные обстоятельства" (тянутся с Нед 43, НЕ ЗП из Нед 48!)
            rep_w47 = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 47, "search_vacancy_id": "7974"},
                headers=hdr_sa,
            )
            assert rep_w47.status_code == 200
            items47 = rep_w47.json()["items"]
            assert len(items47) == 1
            row47 = items47[0]
            assert row47["total_resumes_sent"] == 0
            assert row47["status_name"] == "Открыта", f"Expected Открыта on W47, got {row47['status_name']}"
            assert row47["candidate_name"] is None, f"Future candidate leaked to W47: {row47['candidate_name']}"
            assert row47["team_lead_name"] is None, f"Future team_lead leaked to W47: {row47['team_lead_name']}"
            assert row47["city_name"] is None, f"Future city leaked to W47: {row47['city_name']}"
            assert row47["status_changed_at"] is None, f"Future status_changed_at leaked: {row47['status_changed_at']}"
            assert row47["offer_rejection_reason"] == "Личные / семейные обстоятельства", (
                f"Expected W43 reason on W47, got {row47['offer_rejection_reason']}"
            )

            # 3.2 Срок работы в Нед 47 считается на конец Нед 47 (2025-11-23), а не на today
            # Рабочие дни с 2025-10-19 (вс) по 2025-11-23 (вс): не больше 25 раб. дней
            assert row47["work_duration_days"] is not None and row47["work_duration_days"] <= 26, row47["work_duration_days"]

            # 3.3 Вакансия 7974 в Неделю 48 (24.11–30.11.2025):
            # - Показывает данные Нед 48 ("Оффер", "Шилин Александр", "Бабич Дмитрий", "Брянск", 27.11.2025, ЗП),
            #   НО НЕ изменение Нед 49 ("Кузнецов Сергей")!
            rep_w48 = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 48, "search_vacancy_id": "7974"},
                headers=hdr_sa,
            )
            assert rep_w48.status_code == 200
            row48 = rep_w48.json()["items"][0]
            assert row48["total_resumes_sent"] == 5
            assert row48["status_name"] == "Оффер"
            assert row48["candidate_name"] == "Шилин Александр", f"Expected W48 candidate, got {row48['candidate_name']}"
            assert row48["team_lead_name"] == "Бабич Дмитрий"
            assert row48["city_name"] == "Брянск"
            assert row48["status_changed_at"] == "2025-11-27"
            assert row48["offer_rejection_reason"] == "Заработная плата / Условия / Проект / Стек технологий"

            # 3.4 Без периода (актуальное состояние) — показывает Нед 49 ("Кузнецов Сергей")
            rep_now = await client.get(
                "/api/reports/all",
                params={"search_vacancy_id": "7974"},
                headers=hdr_sa,
            )
            assert rep_now.json()["items"][0]["candidate_name"] == "Кузнецов Сергей"

            # 3.5 Вакансия закрытая в Нед 48 (8001) НЕ исчезает в Нед 47 и отображается как "Открыта"!
            # А вакансия 8003, открытая в Нед 48 (25.11), НЕ попадает в Нед 47!
            rep_all_w47 = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 47},
                headers=hdr_sa,
            )
            by_ext_47 = {it["vacancy_ext_id"]: it for it in rep_all_w47.json()["items"]}
            assert "8001" in by_ext_47, "Vacancy closed in W48 was wrongly hidden from W47!"
            assert by_ext_47["8001"]["status_name"] == "Открыта"
            assert by_ext_47["8001"]["close_date"] is None
            assert "8003" not in by_ext_47, "Vacancy opened in W48 leaked into W47!"

            # 3.6 Кросс-недельный отчёт за Нед 47, сохранённый в пн Нед 48 ("Неделя 47, 2025"):
            # В Нед 47 причина ЕСТЬ, а в Нед 46 её ЕЩЁ НЕТ!
            assert by_ext_47["8002"]["offer_rejection_reason"] == "Выбрал другое предложение"
            rep_all_w46 = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 46, "search_vacancy_id": "8002"},
                headers=hdr_sa,
            )
            assert rep_all_w46.json()["items"][0]["offer_rejection_reason"] is None

            # 3.7 Фильтрация по историческому состоянию в Нед 47 и опции filter-options в Нед 47
            r_w47_open = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 47, "status_name": [m["st_open"]], "search_vacancy_id": "7974"},
                headers=hdr_sa,
            )
            assert r_w47_open.json()["total"] == 1
            r_w47_offer = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 47, "status_name": [m["st_offer"]], "search_vacancy_id": "7974"},
                headers=hdr_sa,
            )
            assert r_w47_offer.json()["total"] == 0

            r_w47_opts = await client.get(
                "/api/reports/filter-options",
                params={"year": 2025, "week_number": 47, "recruiter_name": [m["rec2_id"]]},
                headers=hdr_sa,
            )
            w47_st_ids = {x["id"] for x in r_w47_opts.json()["status_name"]["items"]}
            assert m["st_closed"] not in w47_st_ids
            assert m["st_open"] in w47_st_ids

            # 3.8 Экспорт в Excel за Нед 47 также содержит исторический срез
            r_xl = await client.get(
                "/api/reports/all/export",
                params={"year": 2025, "week_number": 47, "search_vacancy_id": "7974"},
                headers=hdr_sa,
            )
            assert r_xl.status_code == 200
            wb = openpyxl.load_workbook(BytesIO(r_xl.content))
            ws = wb["Отчеты"]
            hdrs = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
            assert ws.max_row == 2
            assert ws.cell(2, hdrs.index("Статус вакансии") + 1).value == "Открыта"
            assert (ws.cell(2, hdrs.index("ФИО кандидата") + 1).value or "") == ""
            assert (ws.cell(2, hdrs.index("Тимлид") + 1).value or "") == ""
            assert ws.cell(2, hdrs.index("Причина отказа от Оффера") + 1).value == "Личные / семейные обстоятельства"

            # 3.9 Сортировка исторического среза Нед 47 (сортирует по восстановленным полям, а не будущим)
            r_w47_sort = await client.get(
                "/api/reports/all",
                params={"year": 2025, "week_number": 47, "sort_field": "offer_rejection_reason", "sort_order": "desc"},
                headers=hdr_sa,
            )
            assert r_w47_sort.status_code == 200
            reasons_desc = [it["offer_rejection_reason"] for it in r_w47_sort.json()["items"]]
            assert reasons_desc[0] == "Личные / семейные обстоятельства"
            assert reasons_desc[1] == "Выбрал другое предложение"
            assert reasons_desc[-1] is None

            # 3.10 Создание нового отчёта сохраняет реальное "old" в OFFER_REJECTION
            r_post_rep = await client.post(
                "/api/reports",
                json={
                    "vacancy_id": m["v_cross_id"],
                    "week_number": 49,
                    "year": 2025,
                    "resumes_sent": 1,
                    "offer_rejection_reason": "Контроффер",
                },
                headers=hdr_sa,
            )
            assert r_post_rep.status_code == 201
            r_hist = await client.get(f"/api/vacancies/{m['v_cross_id']}/history", headers=hdr_sa)
            assert r_hist.status_code == 200
            latest_rej = next(h for h in r_hist.json() if h["action_type"] == "OFFER_REJECTION")
            assert latest_rej["changes"]["Причина отказа от оффера"]["old"] == "Выбрал другое предложение"
            assert latest_rej["changes"]["Причина отказа от оффера"]["new"] == "Контроффер"

            # 4. Фильтр «Без указания» (0) для столбца «Рекрутер» на Вакансиях и Отчётах
            r_unassigned = await client.post(
                "/api/vacancies",
                json={
                    "position_name": "Вакансия без рекрутера",
                    "status_id": m["st_open"],
                    "recruiter_id": None,
                    "co_recruiter_id": m["rec1_id"],
                },
                headers=hdr_sa,
            )
            assert r_unassigned.status_code == 201
            unassigned_id = r_unassigned.json()["id"]

            vac_opts_empty = await client.get("/api/vacancies/filter-options", headers=hdr_sa)
            assert vac_opts_empty.json()["recruiter_id"]["has_empty"] is True
            vac_empty_res = await client.get("/api/vacancies", params={"recruiter_id": [0]}, headers=hdr_sa)
            assert vac_empty_res.status_code == 200
            assert [it["id"] for it in vac_empty_res.json()["items"]] == [unassigned_id]

            rep_opts_empty = await client.get("/api/reports/filter-options", headers=hdr_sa)
            assert rep_opts_empty.json()["recruiter_name"]["has_empty"] is True
            rep_empty_res = await client.get("/api/reports/all", params={"recruiter_name": [0]}, headers=hdr_sa)
            assert rep_empty_res.status_code == 200
            assert [it["vacancy_id"] for it in rep_empty_res.json()["items"]] == [unassigned_id]

            print("ALL CASCADING FILTER & HISTORICAL REPORT TESTS PASSED (100%)!")

    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(test_cascading_filters_and_historical_reports())
