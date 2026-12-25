"""
Автотесты функционала v0.6.3:
1. Дашборды для роли RECRUITER (изоляция по своим вакансиям: основной + со-рекрутер,
   в «Закрытые по рекрутерам» — только основной без дублирования, без графика для Ивахина А,
   изоляция кэша между рекрутерами и админами).
2. «Контроль данных» для ADMIN (полные права, как у SUPERADMIN, через from_data_quality)
   и для RECRUITER (только 11 исправляемых проверок, только свои вакансии, лояльный режим №2
   редактирования закрытых вакансий + синхронизация кандидатских полей даже для старых закрытых).
3. Обязательные поля при закрытии вакансии (GET /close-check + enforce_close_validation + vacancy_patch)
   и автовыравнивание воронки при переходе в «Закрыта» по правилам Юлии (0/0/0 -> 1/1/1,
   10/2/4 -> 10/4/4, 1/4/2 -> 4/4/2, 8/5/3 -> 8/5/3, и ручное увеличение в окне подтверждения).
4. Ручная правка offer_made / offer_accepted администратором и суперадминистратором в отчётах.
"""
from datetime import date
import os

import pytest
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

os.environ.setdefault("ENV", "development")
os.environ.setdefault("RMS_ALLOW_DEFAULT_SECRET", "1")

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
from services.data_quality_service import RECRUITER_ALLOWED_CHECK_KEYS


async def _setup_v063_env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    FastAPICache.init(InMemoryBackend(), prefix="test-v063", key_builder=rms_key_builder)

    async with Session() as db:
        pwd = get_password_hash("Pass123!")
        sa = User(email="sa@v063.ru", hashed_password=pwd, full_name="Суперадмин Тест", role=UserRole.SUPERADMIN, is_active=True)
        adm = User(email="adm@v063.ru", hashed_password=pwd, full_name="Админ Тест", role=UserRole.ADMIN, is_active=True)
        rec_a = User(email="reca@v063.ru", hashed_password=pwd, full_name="Рекрутер Анна", role=UserRole.RECRUITER, is_active=True)
        rec_b = User(email="recb@v063.ru", hashed_password=pwd, full_name="Рекрутер Борис", role=UserRole.RECRUITER, is_active=True)
        db.add_all([sa, adm, rec_a, rec_b])

        dicts = {
            "st_open": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Открыта"),
            "st_closed": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Закрыта"),
            "st_offer": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Оффер"),
            "st_exit": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Выход"),
            "st_hold": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Hold"),
            "st_cancel": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Отмена"),
            "blk_other": Dictionary(type=DictionaryType.BLOCK, value="Прочее"),
            "blk_dev": Dictionary(type=DictionaryType.BLOCK, value="Блок Развитие ИТ"),
            "proj_main": Dictionary(type=DictionaryType.PROJECT, value="Основной проект"),
            "src_hh": Dictionary(type=DictionaryType.SOURCE, value="hh"),
            "src_int": Dictionary(type=DictionaryType.SOURCE, value="Внутренний перевод"),
            "itr_rtk": Dictionary(type=DictionaryType.INTERNAL_TRANSFER, value="Внутри РТК ИТ"),
            "role_be": Dictionary(type=DictionaryType.IT_ROLE, value="Backend разработчик"),
            "lvl_sen": Dictionary(type=DictionaryType.SPECIALIST_LEVEL, value="Senior"),
            "rep_new": Dictionary(type=DictionaryType.REPLACEMENT_TYPE, value="Новая"),
            "rep_rep": Dictionary(type=DictionaryType.REPLACEMENT_TYPE, value="Замена"),
            "emp_staff": Dictionary(type=DictionaryType.EMPLOYMENT_TYPE, value="Штат"),
            "off_rej": Dictionary(type=DictionaryType.OFFER_REJECTION_REASON, value="Уровень дохода"),
            "fin_rej": Dictionary(type=DictionaryType.FINALIST_REJECTION_REASON, value="Выбрали другого кандидата"),
        }
        db.add_all(dicts.values())
        await db.commit()
        for obj in [sa, adm, rec_a, rec_b, *dicts.values()]:
            await db.refresh(obj)

        tokens = {
            "sa": create_access_token({"sub": sa.email, "role": "superadmin"}),
            "adm": create_access_token({"sub": adm.email, "role": "admin"}),
            "rec_a": create_access_token({"sub": rec_a.email, "role": "recruiter"}),
            "rec_b": create_access_token({"sub": rec_b.email, "role": "recruiter"}),
        }
        users = {"sa": sa, "adm": adm, "rec_a": rec_a, "rec_b": rec_b}
        return engine, Session, users, dicts, tokens


@pytest.mark.asyncio
async def test_recruiter_dashboards_isolation_cache_and_exports():
    engine, Session, users, dicts, tokens = await _setup_v063_env()
    try:
        rec_a_id = users["rec_a"].id
        rec_b_id = users["rec_b"].id

        async with Session() as db:
            # 1) Recruiter A primary closed
            v_a_closed = Vacancy(
                vacancy_id="RA-1", position_name="Java Dev A",
                status_id=dicts["st_closed"].id,
                open_date=date(2026, 10, 1), close_date=date(2026, 12, 10), status_changed_at=date(2026, 12, 10),
                recruiter_id=rec_a_id, block_id=dicts["blk_dev"].id, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                source_id=dicts["src_hh"].id, replacement_type_id=dicts["rep_new"].id,
                employment_type_id=dicts["emp_staff"].id, candidate_name="Канд А1",
                candidate_company="Яндекс", salary_gross=250000, quantity=1,
            )
            # 2) Recruiter A primary open
            v_a_open = Vacancy(
                vacancy_id="RA-2", position_name="Go Dev A",
                status_id=dicts["st_open"].id,
                open_date=date(2026, 11, 1), status_changed_at=date(2026, 11, 1),
                recruiter_id=rec_a_id, block_id=dicts["blk_dev"].id, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                replacement_type_id=dicts["rep_new"].id, employment_type_id=dicts["emp_staff"].id, quantity=1,
            )
            # 3) Recruiter B primary + Recruiter A co-recruiter (closed!)
            v_b_co_a = Vacancy(
                vacancy_id="RB-CO-A", position_name="Python Dev Shared",
                status_id=dicts["st_closed"].id,
                open_date=date(2026, 10, 5), close_date=date(2026, 12, 12), status_changed_at=date(2026, 12, 12),
                recruiter_id=rec_b_id, co_recruiter_id=rec_a_id,
                block_id=dicts["blk_other"].id, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                source_id=dicts["src_hh"].id, replacement_type_id=dicts["rep_new"].id,
                employment_type_id=dicts["emp_staff"].id, candidate_name="Канд Общий",
                candidate_company="VK", salary_gross=280000, quantity=1,
            )
            # 4) Recruiter B private closed (Recruiter A must NEVER see!)
            v_b_priv = Vacancy(
                vacancy_id="RB-PRIV", position_name="Private B Vacancy",
                status_id=dicts["st_closed"].id,
                open_date=date(2026, 10, 10), close_date=date(2026, 12, 15), status_changed_at=date(2026, 12, 15),
                recruiter_id=rec_b_id, block_id=dicts["blk_other"].id, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                source_id=dicts["src_hh"].id, replacement_type_id=dicts["rep_new"].id,
                employment_type_id=dicts["emp_staff"].id, candidate_name="Канд Б",
                candidate_company="Сбер", salary_gross=310000, quantity=1,
            )
            db.add_all([v_a_closed, v_a_open, v_b_co_a, v_b_priv])
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Call sequentially WITHOUT clearing cache to verify rms_key_builder isolates SA vs RecA vs RecB!
            r_sa = await client.get("/api/dashboards/metrics", headers={"Authorization": f"Bearer {tokens['sa']}"})
            assert r_sa.status_code == 200
            sa_data = r_sa.json()
            assert sa_data["chart2_open_closed"]["total"] == 4
            assert len(sa_data["chart_ivakhin_statuses"]) > 0

            # Recruiter A: even with spoofed ?recruiter_ids=<rec_b_id>, sees strictly their 3 vacancies (2 primary + 1 co)
            r_a = await client.get(
                f"/api/dashboards/metrics?recruiter_ids={rec_b_id}",
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_a.status_code == 200
            a_data = r_a.json()
            assert a_data["chart2_open_closed"]["total"] == 3
            assert a_data["chart2_open_closed"]["open"] == 1
            assert a_data["chart2_open_closed"]["closed"] == 2
            assert a_data["chart_ivakhin_statuses"] == []
            assert a_data["filters"]["recruiters"] == []
            # In recruiter_load_matrix: only Recruiter A's row!
            assert [row["recruiter"] for row in a_data["recruiter_load_matrix"]] == ["Рекрутер Анна"]
            # In chart_closed_by_recruiter: ONLY primary closures (1, NOT 2; and NO Recruiter B!)
            a_closed_rows = a_data["chart_closed_by_recruiter"]["by_year"]["2026"]["rows"]
            assert len(a_closed_rows) == 1
            assert a_closed_rows[0]["recruiter"] == "Рекрутер Анна"
            assert a_closed_rows[0]["total"] == 1

            # Recruiter B: cached separately from Recruiter A! Sees only their 2 vacancies
            r_b = await client.get(
                "/api/dashboards/metrics",
                headers={"Authorization": f"Bearer {tokens['rec_b']}"},
            )
            assert r_b.status_code == 200
            b_data = r_b.json()
            assert b_data["chart2_open_closed"]["total"] == 2
            assert b_data["chart2_open_closed"]["closed"] == 2
            b_closed_rows = b_data["chart_closed_by_recruiter"]["by_year"]["2026"]["rows"]
            assert len(b_closed_rows) == 1
            assert b_closed_rows[0]["recruiter"] == "Рекрутер Борис"
            assert b_closed_rows[0]["total"] == 2

            # Exports RBAC: Ivakhin forbidden for recruiter, load & closed allowed!
            assert (await client.get("/api/dashboards/export/ivakhin-statuses", headers={"Authorization": f"Bearer {tokens['rec_a']}"})).status_code == 403
            assert (await client.get("/api/dashboards/export/ivakhin-statuses", headers={"Authorization": f"Bearer {tokens['adm']}"})).status_code == 200
            assert (await client.get("/api/dashboards/export/recruiter-load", headers={"Authorization": f"Bearer {tokens['rec_a']}"})).status_code == 200
            assert (await client.get("/api/dashboards/export/closed-by-recruiter", headers={"Authorization": f"Bearer {tokens['rec_a']}"})).status_code == 200
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_data_quality_admin_parity_and_recruiter_loyal_closed_editing():
    engine, Session, users, dicts, tokens = await _setup_v063_env()
    try:
        rec_a_id = users["rec_a"].id
        rec_b_id = users["rec_b"].id

        async with Session() as db:
            # Closed vacancy > 60 days ago owned by Recruiter A:
            # - block_id is ALREADY filled (blk_dev) -> recruiter must NOT overwrite it
            # - salary_gross is 250 (flagged anomalous_salary!) -> recruiter CAN fix it!
            # - candidate_company is None (empty!) -> recruiter CAN fill it!
            # - close_date is None (critical check, hidden from recruiter, fixable by ADMIN via from_data_quality!)
            v_a = Vacancy(
                vacancy_id="DQ-REC-A", position_name="Old Closed Vac A",
                status_id=dicts["st_closed"].id,
                open_date=date(2026, 8, 1), close_date=None, status_changed_at=date(2026, 9, 10),
                recruiter_id=rec_a_id, block_id=dicts["blk_dev"].id, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                source_id=dicts["src_hh"].id, replacement_type_id=dicts["rep_new"].id,
                employment_type_id=dicts["emp_staff"].id, candidate_name="Сидоров Сергей",
                candidate_company=None, salary_gross=250, quantity=1,
            )
            # Recruiter B's closed vacancy with missing block (Recruiter A must NOT see in DQ!)
            v_b = Vacancy(
                vacancy_id="DQ-REC-B", position_name="Other Recruiter Vac B",
                status_id=dicts["st_closed"].id,
                open_date=date(2026, 10, 1), close_date=date(2026, 11, 1), status_changed_at=date(2026, 11, 1),
                recruiter_id=rec_b_id, block_id=None, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                source_id=dicts["src_hh"].id, replacement_type_id=dicts["rep_new"].id,
                employment_type_id=dicts["emp_staff"].id, candidate_name="Иванов Иван",
                candidate_company="Яндекс", salary_gross=250000, quantity=1,
            )
            db.add_all([v_a, v_b])
            await db.flush()
            # Existing closed candidate event from 3 months ago
            ev_a = VacancyCandidateEvent(
                vacancy_id=v_a.id, vacancy_code="DQ-REC-A", position_name=v_a.position_name,
                candidate_name="Сидоров Сергей", stage="Закрыта", is_offer=True,
                salary_gross=250, candidate_company=None,
                event_date=date(2026, 9, 10), week_number=37, year=2026,
                owner_recruiter_id=rec_a_id, owner_recruiter_name="Рекрутер Анна",
            )
            db.add(ev_a)
            await db.commit()
            v_a_id = v_a.id
            ev_a_id = ev_a.id

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1) Recruiter A DQ sees ONLY 11 allowed checks and ONLY DQ-REC-A (NOT DQ-REC-B, NOT date checks!)
            r_dq_a = await client.get(
                "/api/dashboards/data-quality",
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_dq_a.status_code == 200
            dq_a = r_dq_a.json()
            assert {c["key"] for c in dq_a["checks"]} == set(RECRUITER_ALLOWED_CHECK_KEYS)
            chk_map_a = {c["key"]: {it["vacancy_id"] for it in c["items"]} for c in dq_a["checks"]}
            assert chk_map_a["anomalous_salary"] == {"DQ-REC-A"}
            assert chk_map_a["closed_missing_candidate_company"] == {"DQ-REC-A"}
            assert "DQ-REC-B" not in chk_map_a["missing_block"]
            assert "closed_missing_close_date" not in chk_map_a

            # 2) Recruiter A CANNOT overwrite already-filled non-flagged block_id or position_name on closed vacancy
            r_forbid_blk = await client.patch(
                f"/api/vacancies/{v_a_id}",
                json={"block_id": dicts["blk_other"].id},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_forbid_blk.status_code == 403

            r_forbid_pos = await client.patch(
                f"/api/vacancies/{v_a_id}",
                json={"position_name": "Hacked Title"},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_forbid_pos.status_code == 403

            # 3) Recruiter A CANNOT change status on closed vacancy (400)
            r_forbid_st = await client.patch(
                f"/api/vacancies/{v_a_id}",
                json={"status_id": dicts["st_open"].id},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_forbid_st.status_code == 400

            # 4) Recruiter A CAN fill empty candidate_company AND fix anomalous salary_gross (250 -> 250000)!
            r_fix_rec = await client.patch(
                f"/api/vacancies/{v_a_id}",
                json={"candidate_company": "Яндекс", "salary_gross": 250000},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_fix_rec.status_code == 200
            assert r_fix_rec.json()["candidate_company"] == "Яндекс"
            assert r_fix_rec.json()["salary_gross"] == 250000

            # Verify old (>60d) closed candidate event was updated IN PLACE (no duplicate created!)
            async with Session() as db:
                evs = (await db.execute(select(VacancyCandidateEvent).where(VacancyCandidateEvent.vacancy_id == v_a_id))).scalars().all()
                assert len(evs) == 1
                assert evs[0].id == ev_a_id
                assert evs[0].candidate_company == "Яндекс"
                assert evs[0].salary_gross == 250000

            # Now salary_gross=250000 is valid -> Recruiter A can NO LONGER overwrite salary_gross!
            r_forbid_sal2 = await client.patch(
                f"/api/vacancies/{v_a_id}",
                json={"salary_gross": 300000},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_forbid_sal2.status_code == 403

            # On Закрыта, an UNFLAGGED candidate field (even if empty, like city_text) CANNOT be edited by recruiter!
            r_forbid_city = await client.patch(
                f"/api/vacancies/{v_a_id}",
                json={"city_text": "Казань"},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_forbid_city.status_code == 403

            # Both checks disappeared for Recruiter A!
            r_dq_a2 = await client.get(
                "/api/dashboards/data-quality",
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            chk_map_a2 = {c["key"]: c["count"] for c in r_dq_a2.json()["checks"]}
            assert chk_map_a2["anomalous_salary"] == 0
            assert chk_map_a2["closed_missing_candidate_company"] == 0

            # 4b) Cancelled (Отмена) & Hold vacancies for Recruiter A:
            # - candidate/finalist fields MUST be strictly forbidden (403)
            # - already-filled vacancy fields & position_name MUST be forbidden (403)
            # - empty application fields (e.g. block_id) CAN be filled (200)
            async with Session() as db:
                v_cancel = Vacancy(
                    vacancy_id="DQ-CANCEL-A", position_name="Cancelled Vac A",
                    status_id=dicts["st_cancel"].id,
                    open_date=date(2026, 9, 1), status_changed_at=date(2026, 9, 20),
                    recruiter_id=rec_a_id, block_id=None, project_id=dicts["proj_main"].id,
                    it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                    replacement_type_id=dicts["rep_new"].id, employment_type_id=dicts["emp_staff"].id,
                    quantity=1,
                )
                v_open_a = Vacancy(
                    vacancy_id="DQ-OPEN-A", position_name="Open Vac A",
                    status_id=dicts["st_open"].id,
                    open_date=date(2026, 11, 1),
                    recruiter_id=rec_a_id, block_id=None, project_id=dicts["proj_main"].id,
                    it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                    replacement_type_id=dicts["rep_new"].id, employment_type_id=dicts["emp_staff"].id,
                    quantity=1,
                )
                db.add_all([v_cancel, v_open_a])
                await db.commit()
                v_cancel_id = v_cancel.id
                v_open_a_id = v_open_a.id

            # Cancelled: candidate fields -> 403
            assert (await client.patch(
                f"/api/vacancies/{v_cancel_id}",
                json={"candidate_name": "Нельзя"},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )).status_code == 403
            assert (await client.patch(
                f"/api/vacancies/{v_cancel_id}",
                json={"salary_gross": 250000},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )).status_code == 403
            # Cancelled: position_name & filled project -> 403
            assert (await client.patch(
                f"/api/vacancies/{v_cancel_id}",
                json={"position_name": "Changed Title"},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )).status_code == 403
            # Cancelled: empty block_id -> 200
            r_cancel_blk = await client.patch(
                f"/api/vacancies/{v_cancel_id}",
                json={"block_id": dicts["blk_dev"].id},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_cancel_blk.status_code == 200
            assert r_cancel_blk.json()["block_id"] == dicts["blk_dev"].id

            # Open vacancy: direct candidate fields sent by recruiter are ignored (must be edited via candidate card!)
            r_open_cand = await client.patch(
                f"/api/vacancies/{v_open_a_id}",
                json={"block_id": dicts["blk_dev"].id, "candidate_name": "Обход карточки", "salary_gross": 190000},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_open_cand.status_code == 200
            assert r_open_cand.json()["block_id"] == dicts["blk_dev"].id
            assert r_open_cand.json()["candidate_name"] is None
            assert r_open_cand.json()["salary_gross"] is None

            # Create vacancy: recruiter CANNOT sneak candidate fields into POST /api/vacancies!
            r_cr_rec = await client.post(
                "/api/vacancies",
                json={
                    "position_name": "Created By Recruiter",
                    "status_id": dicts["st_open"].id,
                    "candidate_name": "Обход создания",
                    "candidate_company": "ООО Тест",
                    "salary_gross": 220000,
                },
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_cr_rec.status_code == 201
            assert r_cr_rec.json()["candidate_name"] is None
            assert r_cr_rec.json()["candidate_company"] is None
            assert r_cr_rec.json()["salary_gross"] is None

            # Closed vacancy: recruiter CANNOT create or edit candidate events via /api/events/candidates!
            assert (await client.post(
                "/api/events/candidates",
                json={"vacancy_id": v_a_id, "candidate_name": "Лишний", "stage": "Оффер"},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )).status_code == 403
            assert (await client.patch(
                f"/api/events/candidates/{ev_a_id}",
                json={"candidate_name": "Подмена"},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )).status_code == 403

            # 5) ADMIN has full parity with SUPERADMIN in Data Quality (can see & fix close_date via from_data_quality=True!)
            r_dq_adm = await client.get(
                "/api/dashboards/data-quality",
                headers={"Authorization": f"Bearer {tokens['adm']}"},
            )
            assert r_dq_adm.status_code == 200
            chk_map_adm = {c["key"]: {it["vacancy_id"] for it in c["items"]} for c in r_dq_adm.json()["checks"]}
            assert "DQ-REC-A" in chk_map_adm["closed_missing_close_date"]

            r_adm_fix = await client.patch(
                f"/api/vacancies/{v_a_id}",
                json={"close_date": "2026-09-10", "from_data_quality": True},
                headers={"Authorization": f"Bearer {tokens['adm']}"},
            )
            assert r_adm_fix.status_code == 200
            assert r_adm_fix.json()["close_date"] == "2026-09-10"

            # Admin CAN still edit candidate event on a closed vacancy if needed
            assert (await client.patch(
                f"/api/events/candidates/{ev_a_id}",
                json={"comment": "Админская правка"},
                headers={"Authorization": f"Bearer {tokens['adm']}"},
            )).status_code == 200
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_close_validation_vacancy_patch_and_funnel_auto_leveling():
    engine, Session, users, dicts, tokens = await _setup_v063_env()
    try:
        rec_a_id = users["rec_a"].id

        async with Session() as db:
            # Vac 1: missing vacancy fields + ZERO funnel (0/0/0) -> must level to 1/1/1!
            v1 = Vacancy(
                vacancy_id="CL-ZERO", position_name="Zero Funnel Vac",
                status_id=dicts["st_open"].id, open_date=date(2026, 11, 1),
                recruiter_id=rec_a_id, block_id=None, project_id=None,
                it_role_id=None, level_id=None, replacement_type_id=None,
                employment_type_id=None, quantity=1,
            )
            # Vac 2: 10 sent / 2 agreed / 4 interviews -> must level to 10 / 4 / 4 (keep sent=10!)
            v2 = Vacancy(
                vacancy_id="CL-10-2-4", position_name="Funnel 10-2-4 Vac",
                status_id=dicts["st_open"].id, open_date=date(2026, 11, 1),
                recruiter_id=rec_a_id, block_id=dicts["blk_dev"].id, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                replacement_type_id=dicts["rep_new"].id, employment_type_id=dicts["emp_staff"].id, quantity=1,
            )
            # Vac 3: 1 sent / 4 agreed / 2 interviews -> must level to 4 / 4 / 2 (keep agreed=4, int=2!)
            v3 = Vacancy(
                vacancy_id="CL-1-4-2", position_name="Funnel 1-4-2 Vac",
                status_id=dicts["st_open"].id, open_date=date(2026, 11, 1),
                recruiter_id=rec_a_id, block_id=dicts["blk_dev"].id, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                replacement_type_id=dicts["rep_new"].id, employment_type_id=dicts["emp_staff"].id, quantity=1,
            )
            # Vac 4: 8 sent / 5 agreed / 3 interviews -> already valid (0 delta!)
            v4 = Vacancy(
                vacancy_id="CL-OK", position_name="Funnel Valid Vac",
                status_id=dicts["st_open"].id, open_date=date(2026, 11, 1),
                recruiter_id=rec_a_id, block_id=dicts["blk_dev"].id, project_id=dicts["proj_main"].id,
                it_role_id=dicts["role_be"].id, level_id=dicts["lvl_sen"].id,
                replacement_type_id=dicts["rep_new"].id, employment_type_id=dicts["emp_staff"].id, quantity=1,
            )
            db.add_all([v1, v2, v3, v4])
            await db.flush()
            db.add_all([
                WeeklyReport(
                    vacancy_id=v2.id, week_number=50, year=2026,
                    week_start=date.fromisocalendar(2026, 50, 1),
                    resumes_sent=10, candidates_agreed=2, interviews_conducted=4,
                    offer_made=1, offer_accepted=0, user_id=rec_a_id,
                ),
                WeeklyReport(
                    vacancy_id=v3.id, week_number=50, year=2026,
                    week_start=date.fromisocalendar(2026, 50, 1),
                    resumes_sent=1, candidates_agreed=4, interviews_conducted=2,
                    offer_made=1, offer_accepted=0, user_id=rec_a_id,
                ),
                WeeklyReport(
                    vacancy_id=v4.id, week_number=50, year=2026,
                    week_start=date.fromisocalendar(2026, 50, 1),
                    resumes_sent=8, candidates_agreed=5, interviews_conducted=3,
                    offer_made=1, offer_accepted=0, user_id=rec_a_id,
                ),
            ])
            await db.commit()
            v1_id, v2_id, v3_id, v4_id = v1.id, v2.id, v3.id, v4.id

        hdr = {"Authorization": f"Bearer {tokens['rec_a']}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1) Pre-close check on v1
            cc1 = (await client.get(f"/api/events/vacancies/{v1_id}/close-check", headers=hdr)).json()
            assert set(cc1["missing_vacancy_fields"]) == {
                "block_id", "it_role_id", "level_id", "employment_type_id", "replacement_type_id", "project_id"
            }
            assert cc1["funnel"]["is_zero_funnel"] is True
            assert cc1["funnel"]["delta"] == {"resumes_sent": 1, "candidates_agreed": 1, "interviews_conducted": 1}

            # 2) Enforce close validation rejects missing candidate & vacancy fields with 422
            r_fail = await client.post(
                "/api/events/candidates",
                headers=hdr,
                json={
                    "vacancy_id": v1_id,
                    "candidate_name": "Петров Пётр",
                    "stage": "Закрыта",
                    "enforce_close_validation": True,
                },
            )
            assert r_fail.status_code == 422
            assert "Источник найма" in r_fail.json()["detail"]
            assert "ИТ-блок" in r_fail.json()["detail"]

            # 3) Close v1 with complete fields + inline vacancy_patch (Replacement=Замена requires ex_employee_name!)
            r_fail_ex = await client.post(
                "/api/events/candidates",
                headers=hdr,
                json={
                    "vacancy_id": v1_id,
                    "candidate_name": "Петров Пётр",
                    "source_id": dicts["src_int"].id,
                    "internal_transfer_id": dicts["itr_rtk"].id,
                    "salary_gross": 240000,
                    "candidate_company": "РТК ИТ",
                    "city_text": "Москва",
                    "exit_date": "2026-12-28",
                    "stage": "Закрыта",
                    "enforce_close_validation": True,
                    "vacancy_patch": {
                        "block_id": dicts["blk_dev"].id,
                        "project_id": dicts["proj_main"].id,
                        "it_role_id": dicts["role_be"].id,
                        "level_id": dicts["lvl_sen"].id,
                        "employment_type_id": dicts["emp_staff"].id,
                        "replacement_type_id": dicts["rep_rep"].id,  # Замена without ex_employee_name!
                    },
                },
            )
            assert r_fail_ex.status_code == 422
            assert "ФИО бывшего сотрудника" in r_fail_ex.json()["detail"]

            # Now provide ex_employee_name -> succeeds & auto-levels 0/0/0 -> 1/1/1!
            r_ok1 = await client.post(
                "/api/events/candidates",
                headers=hdr,
                json={
                    "vacancy_id": v1_id,
                    "candidate_name": "Петров Пётр",
                    "source_id": dicts["src_int"].id,
                    "internal_transfer_id": dicts["itr_rtk"].id,
                    "salary_gross": 240000,
                    "candidate_company": "РТК ИТ",
                    "city_text": "Москва",
                    "exit_date": "2026-12-28",
                    "stage": "Закрыта",
                    "report_week_number": 52,
                    "report_year": 2026,
                    "enforce_close_validation": True,
                    "vacancy_patch": {
                        "block_id": dicts["blk_dev"].id,
                        "project_id": dicts["proj_main"].id,
                        "it_role_id": dicts["role_be"].id,
                        "level_id": dicts["lvl_sen"].id,
                        "employment_type_id": dicts["emp_staff"].id,
                        "replacement_type_id": dicts["rep_rep"].id,
                        "ex_employee_name": "Бывший Иванов",
                    },
                },
            )
            assert r_ok1.status_code == 201, r_ok1.text

            # 4) Close v2 (10 / 2 / 4 -> 10 / 4 / 4, sent stays 10!)
            cc2 = (await client.get(f"/api/events/vacancies/{v2_id}/close-check", headers=hdr)).json()
            assert cc2["funnel"]["delta"] == {"resumes_sent": 0, "candidates_agreed": 2, "interviews_conducted": 0}
            r_ok2 = await client.post(
                "/api/events/candidates",
                headers=hdr,
                json={
                    "vacancy_id": v2_id,
                    "candidate_name": "Кандидат 2",
                    "source_id": dicts["src_hh"].id,
                    "salary_gross": 260000,
                    "candidate_company": "Яндекс",
                    "city_text": "СПб",
                    "exit_date": "2026-12-28",
                    "stage": "Закрыта",
                    "report_week_number": 52,
                    "report_year": 2026,
                    "enforce_close_validation": True,
                },
            )
            assert r_ok2.status_code == 201

            # 5) Close v3 (1 / 4 / 2 -> 4 / 4 / 2, user enters higher resumes_sent +5 -> 6 / 4 / 2!)
            cc3 = (await client.get(f"/api/events/vacancies/{v3_id}/close-check", headers=hdr)).json()
            assert cc3["funnel"]["delta"] == {"resumes_sent": 3, "candidates_agreed": 0, "interviews_conducted": 0}
            r_ok3 = await client.post(
                "/api/events/candidates",
                headers=hdr,
                json={
                    "vacancy_id": v3_id,
                    "candidate_name": "Кандидат 3",
                    "source_id": dicts["src_hh"].id,
                    "salary_gross": 270000,
                    "candidate_company": "VK",
                    "city_text": "Москва",
                    "exit_date": "2026-12-28",
                    "stage": "Закрыта",
                    "report_week_number": 52,
                    "report_year": 2026,
                    "enforce_close_validation": True,
                    "funnel_adjustment": {"resumes_sent": 5, "candidates_agreed": 0, "interviews_conducted": 0},
                },
            )
            assert r_ok3.status_code == 201

            # 6) Close v4 (8 / 5 / 3 -> untouched 8 / 5 / 3!)
            cc4 = (await client.get(f"/api/events/vacancies/{v4_id}/close-check", headers=hdr)).json()
            assert cc4["funnel"]["needs_alignment"] is False
            r_ok4 = await client.post(
                "/api/events/candidates",
                headers=hdr,
                json={
                    "vacancy_id": v4_id,
                    "candidate_name": "Кандидат 4",
                    "source_id": dicts["src_hh"].id,
                    "salary_gross": 290000,
                    "candidate_company": "Озон",
                    "city_text": "Казань",
                    "exit_date": "2026-12-28",
                    "stage": "Закрыта",
                    "report_week_number": 52,
                    "report_year": 2026,
                    "enforce_close_validation": True,
                },
            )
            assert r_ok4.status_code == 201

        async with Session() as db:
            async def _totals(vid):
                reps = (await db.execute(select(WeeklyReport).where(WeeklyReport.vacancy_id == vid))).scalars().all()
                return (
                    sum(r.resumes_sent or 0 for r in reps),
                    sum(r.candidates_agreed or 0 for r in reps),
                    sum(r.interviews_conducted or 0 for r in reps),
                )

            assert await _totals(v1_id) == (1, 1, 1)
            assert await _totals(v2_id) == (10, 4, 4)
            assert await _totals(v3_id) == (6, 4, 2)
            assert await _totals(v4_id) == (8, 5, 3)

            # Verify vacancy_patch persisted on v1 and history recorded auto-leveling!
            v1_db = await db.get(Vacancy, v1_id)
            assert v1_db.ex_employee_name == "Бывший Иванов"
            assert v1_db.block_id == dicts["blk_dev"].id
            h_v2 = (await db.execute(select(VacancyHistory).where(VacancyHistory.vacancy_id == v2_id))).scalars().all()
            assert any("Автовыравнивание: Резюме одобрено" in (h.changes or "") for h in h_v2)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_admin_can_manually_adjust_past_offer_counts():
    engine, Session, users, dicts, tokens = await _setup_v063_env()
    try:
        rec_a_id = users["rec_a"].id
        async with Session() as db:
            v = Vacancy(
                vacancy_id="OFF-DUP", position_name="Dup Offer Vac",
                status_id=dicts["st_offer"].id, open_date=date(2026, 11, 1),
                recruiter_id=rec_a_id, block_id=dicts["blk_dev"].id,
                candidate_name="Смирнов Алексей", offer_made=2, offer_accepted_cnt=1, quantity=1,
            )
            db.add(v)
            await db.flush()
            rep = WeeklyReport(
                vacancy_id=v.id, week_number=48, year=2026,
                week_start=date.fromisocalendar(2026, 48, 1),
                resumes_sent=5, candidates_agreed=3, interviews_conducted=2,
                offer_made=2, offer_accepted=1, user_id=rec_a_id,
            )
            db.add(rep)
            await db.commit()
            v_id, rep_id = v.id, rep.id

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Recruiter cannot edit old week 48 (403)
            r_rec = await client.patch(
                f"/api/reports/{rep_id}",
                json={"offer_made": 1},
                headers={"Authorization": f"Bearer {tokens['rec_a']}"},
            )
            assert r_rec.status_code == 403

            # Admin CAN manually fix duplicate offer_made 2 -> 1 and offer_accepted 1 -> 0!
            r_adm = await client.patch(
                f"/api/reports/{rep_id}",
                json={"offer_made": 1, "offer_accepted": 0},
                headers={"Authorization": f"Bearer {tokens['adm']}"},
            )
            assert r_adm.status_code == 200
            assert r_adm.json()["offer_made"] == 1
            assert r_adm.json()["offer_accepted"] == 0

        async with Session() as db:
            v_db = await db.get(Vacancy, v_id)
            assert v_db.offer_made == 1
            assert v_db.offer_accepted_cnt == 0
            # No fake candidate events created when reducing offers
            evs = (await db.execute(select(VacancyCandidateEvent).where(VacancyCandidateEvent.vacancy_id == v_id))).scalars().all()
            assert len(evs) == 0
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
