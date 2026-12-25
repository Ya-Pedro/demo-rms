from __future__ import annotations

import os
from datetime import date

os.environ.setdefault("ENV", "development")
os.environ.setdefault("RMS_ALLOW_DEFAULT_SECRET", "1")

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
    WeeklyReport,
)
from server import app, rms_key_builder
from services.data_quality_service import CHECK_DEFINITIONS


async def _setup_env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    FastAPICache.init(InMemoryBackend(), prefix="test-data-quality", key_builder=rms_key_builder)

    async with Session() as db:
        pwd = get_password_hash("Pass123!")
        sa = User(email="sa@dq.test", hashed_password=pwd, full_name="Суперадмин", role=UserRole.SUPERADMIN, is_active=True)
        adm = User(email="adm@dq.test", hashed_password=pwd, full_name="Админ", role=UserRole.ADMIN, is_active=True)
        rec = User(email="rec@dq.test", hashed_password=pwd, full_name="Рекрутер Иванов", role=UserRole.RECRUITER, is_active=True)
        db.add_all([sa, adm, rec])

        dicts = {
            "st_open": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Открыта"),
            "st_closed": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Закрыта"),
            "st_hold": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Hold"),
            "st_cancel": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Отмена"),
            "st_sb": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Проверка СБ"),
            "st_offer": Dictionary(type=DictionaryType.VACANCY_STATUS, value="Оффер"),
            "blk_other": Dictionary(type=DictionaryType.BLOCK, value="Прочее"),
            "blk_dev": Dictionary(type=DictionaryType.BLOCK, value="Блок Развитие ИТ"),
            "src_hh": Dictionary(type=DictionaryType.SOURCE, value="hh"),
            "src_internal": Dictionary(type=DictionaryType.SOURCE, value="Внутренний перевод"),
            "tr_rtk": Dictionary(type=DictionaryType.INTERNAL_TRANSFER, value="Внутри РТК ИТ"),
            "role_be": Dictionary(type=DictionaryType.IT_ROLE, value="Backend разработчик"),
            "lvl_sen": Dictionary(type=DictionaryType.SPECIALIST_LEVEL, value="Senior"),
            "rep_new": Dictionary(type=DictionaryType.REPLACEMENT_TYPE, value="Новая"),
            "rep_replace": Dictionary(type=DictionaryType.REPLACEMENT_TYPE, value="Замена"),
            "emp_staff": Dictionary(type=DictionaryType.EMPLOYMENT_TYPE, value="Штат"),
            "off_rej_money": Dictionary(type=DictionaryType.OFFER_REJECTION_REASON, value="Уровень дохода"),
            "fin_rej_other": Dictionary(type=DictionaryType.FINALIST_REJECTION_REASON, value="Выбрали другого кандидата"),
        }
        db.add_all(dicts.values())
        await db.commit()
        for obj in [sa, adm, rec, *dicts.values()]:
            await db.refresh(obj)

    tokens = {
        "sa": create_access_token({"sub": sa.email, "role": sa.role.value}),
        "adm": create_access_token({"sub": adm.email, "role": adm.role.value}),
        "rec": create_access_token({"sub": rec.email, "role": rec.role.value}),
    }
    return engine, Session, {"sa": sa, "adm": adm, "rec": rec}, dicts, tokens


def _make_clean_closed(dicts, rec_id, code, **overrides) -> Vacancy:
    base = dict(
        vacancy_id=code,
        position_name=f"Вакансия {code}",
        status_id=dicts["st_closed"].id,
        open_date=date(2026, 11, 1),
        close_date=date(2026, 12, 10),
        status_changed_at=date(2026, 12, 10),
        quantity=1,
        recruiter_id=rec_id,
        block_id=dicts["blk_dev"].id,
        source_id=dicts["src_hh"].id,
        it_role_id=dicts["role_be"].id,
        level_id=dicts["lvl_sen"].id,
        replacement_type_id=dicts["rep_new"].id,
        employment_type_id=dicts["emp_staff"].id,
        candidate_name="Петров Пётр",
        candidate_company="Яндекс",
        salary_gross=250_000,
    )
    base.update(overrides)
    return Vacancy(**base)


def _make_clean_open(dicts, rec_id, code, **overrides) -> Vacancy:
    base = dict(
        vacancy_id=code,
        position_name=f"Вакансия {code}",
        status_id=dicts["st_open"].id,
        open_date=date(2026, 11, 5),
        status_changed_at=date(2026, 11, 5),
        quantity=1,
        recruiter_id=rec_id,
        block_id=dicts["blk_dev"].id,
        it_role_id=dicts["role_be"].id,
        level_id=dicts["lvl_sen"].id,
        replacement_type_id=dicts["rep_new"].id,
        employment_type_id=dicts["emp_staff"].id,
    )
    base.update(overrides)
    return Vacancy(**base)


def _add_clean_closed_report(db: AsyncSession, vac_id: int, week_num: int = 49, yr: int = 2026) -> WeeklyReport:
    rep = WeeklyReport(
        vacancy_id=vac_id,
        week_number=week_num,
        year=yr,
        week_start=date.fromisocalendar(yr, week_num, 1),
        resumes_sent=5,
        candidates_agreed=3,
        interviews_conducted=2,
        offer_made=1,
        offer_accepted=1,
    )
    db.add(rep)
    return rep


@pytest.mark.asyncio
async def test_data_quality_rbac_superadmin_only():
    from services.data_quality_service import RECRUITER_ALLOWED_CHECK_KEYS

    engine, _, _, _, tokens = await _setup_env()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_unauth = await client.get("/api/dashboards/data-quality")
            assert r_unauth.status_code in (401, 403)

            # Рекрутер видит только 11 исправляемых проверок по своим вакансиям
            r_rec = await client.get(
                "/api/dashboards/data-quality",
                headers={"Authorization": f"Bearer {tokens['rec']}"},
            )
            assert r_rec.status_code == 200
            rec_payload = r_rec.json()
            assert rec_payload["role_mode"] == "recruiter"
            assert {c["key"] for c in rec_payload["checks"]} == set(RECRUITER_ALLOWED_CHECK_KEYS)
            assert rec_payload["summary"]["total_checks"] == len(RECRUITER_ALLOWED_CHECK_KEYS)

            # Админ видит все 24 проверки наравне с Суперадмином
            r_adm = await client.get(
                "/api/dashboards/data-quality",
                headers={"Authorization": f"Bearer {tokens['adm']}"},
            )
            assert r_adm.status_code == 200
            adm_payload = r_adm.json()
            assert adm_payload["role_mode"] == "admin"
            assert adm_payload["summary"]["total_checks"] == 24
            assert [c["key"] for c in adm_payload["checks"]] == [c["key"] for c in CHECK_DEFINITIONS]

            r_sa = await client.get(
                "/api/dashboards/data-quality",
                headers={"Authorization": f"Bearer {tokens['sa']}"},
            )
            assert r_sa.status_code == 200
            payload = r_sa.json()
            assert payload["summary"]["total_checks"] == 24
            assert len(payload["checks"]) == 24
            assert [c["key"] for c in payload["checks"]] == [c["key"] for c in CHECK_DEFINITIONS]

            # Нельзя создать вакансию с quantity < 1 (0 или отрицательное)
            r_zero_qty = await client.post(
                "/api/vacancies",
                json={"position_name": "Zero Qty Test", "quantity": 0},
                headers={"Authorization": f"Bearer {tokens['sa']}"},
            )
            assert r_zero_qty.status_code == 422
            r_neg_qty = await client.post(
                "/api/vacancies",
                json={"position_name": "Neg Qty Test", "quantity": -2},
                headers={"Authorization": f"Bearer {tokens['sa']}"},
            )
            assert r_neg_qty.status_code == 422
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_all_24_data_quality_checks_detection_and_clean_vacancies():
    engine, Session, users, dicts, tokens = await _setup_env()
    try:
        rec_id = users["rec"].id
        async with Session() as db:
            # 2 completely clean vacancies (MUST NOT appear in ANY of the 24 checks)
            # Note: quantity=2 is valid (>= 1) and must NOT trigger invalid_quantity!
            v_clean_closed = _make_clean_closed(dicts, rec_id, "CLEAN-CLOSED")
            v_clean_open = _make_clean_open(dicts, rec_id, "CLEAN-OPEN", quantity=2)

            # --- Category 1: critical (10 checks) ---
            v01 = _make_clean_open(dicts, rec_id, "CHK-01", status_id=None)
            v02 = _make_clean_closed(dicts, rec_id, "CHK-02", close_date=None, status_changed_at=date(2026, 12, 12))
            v03 = _make_clean_closed(dicts, rec_id, "CHK-03", close_date=None, status_changed_at=None)
            v04 = _make_clean_closed(dicts, rec_id, "CHK-04", open_date=date(2026, 12, 15), close_date=date(2026, 12, 10))
            v05 = _make_clean_closed(dicts, rec_id, "CHK-05", open_date=None)
            v06 = _make_clean_open(dicts, rec_id, "CHK-06", status_id=dicts["st_cancel"].id, status_changed_at=None, close_date=None)
            v07 = _make_clean_open(dicts, rec_id, "CHK-07", status_id=dicts["st_hold"].id, status_changed_at=None)
            v08 = _make_clean_open(dicts, rec_id, "CHK-08", recruiter_id=None)
            v09 = _make_clean_open(dicts, rec_id, "CHK-09", quantity=0)
            v10 = _make_clean_open(dicts, rec_id, "CHK-10", open_date=date(2019, 1, 1))

            # --- Category 2: metrics (6 checks) ---
            v11 = _make_clean_closed(dicts, rec_id, "CHK-11")  # report with resumes/interviews but offer_made=0
            v12 = _make_clean_closed(dicts, rec_id, "CHK-12")  # report with agreed > sent and accepted > made
            v13a = _make_clean_open(dicts, rec_id, "CHK-13A")  # Открыта with active finalist event
            v13b = _make_clean_open(dicts, rec_id, "CHK-13B", status_id=dicts["st_sb"].id, candidate_name="Сидоров")  # Проверка СБ with no active event
            v13c = _make_clean_closed(dicts, rec_id, "CHK-13C", candidate_name="")  # Закрыта with empty candidate_name
            v14 = _make_clean_closed(dicts, rec_id, "CHK-14", salary_gross=5000)
            v15a = _make_clean_open(dicts, rec_id, "CHK-15A")  # Отказ финалисту event with empty reason
            v15b = _make_clean_open(dicts, rec_id, "CHK-15B", finalist_rejection_reason="Левая причина")
            v16a = _make_clean_open(dicts, rec_id, "CHK-16A")  # Отказ от оффера event with empty reason
            v16b = _make_clean_open(dicts, rec_id, "CHK-16B")  # Report with out-of-dict offer_rejection_reason

            # --- Category 3: missing (8 checks) ---
            v17 = _make_clean_open(dicts, rec_id, "CHK-17", block_id=None)
            v18 = _make_clean_closed(dicts, rec_id, "CHK-18", recruiter_id=None)
            v19 = _make_clean_closed(dicts, rec_id, "CHK-19", source_id=None)
            v20 = _make_clean_closed(dicts, rec_id, "CHK-20", candidate_company=None)
            v21 = _make_clean_closed(dicts, rec_id, "CHK-21", salary_gross=None)
            v22 = _make_clean_open(dicts, rec_id, "CHK-22", it_role_id=None)
            v23 = _make_clean_open(dicts, rec_id, "CHK-23", employment_type_id=None)
            v24a = _make_clean_closed(dicts, rec_id, "CHK-24A", source_id=dicts["src_internal"].id, internal_transfer_id=None)
            v24b = _make_clean_open(dicts, rec_id, "CHK-24B", replacement_type_id=dicts["rep_replace"].id, ex_employee_name=None)

            all_seeded = [
                v_clean_closed, v_clean_open,
                v01, v02, v03, v04, v05, v06, v07, v08, v09, v10,
                v11, v12, v13a, v13b, v13c, v14, v15a, v15b, v16a, v16b,
                v17, v18, v19, v20, v21, v22, v23, v24a, v24b,
            ]
            db.add_all(all_seeded)
            await db.flush()

            # Add valid weekly reports to all closed vacancies EXCEPT v11 and v12 so they isolate cleanly
            for vc in (v_clean_closed, v02, v03, v04, v05, v13c, v14, v18, v19, v20, v21, v24a):
                _add_clean_closed_report(db, vc.id)

            # v11: closed with resumes/interviews > 0, but offer_made = 0
            db.add(WeeklyReport(
                vacancy_id=v11.id, week_number=49, year=2026, week_start=date.fromisocalendar(2026, 49, 1),
                resumes_sent=4, candidates_agreed=2, interviews_conducted=1, offer_made=0, offer_accepted=0,
            ))
            # v12: funnel order violation (agreed > sent, offer_accepted > offer_made)
            db.add(WeeklyReport(
                vacancy_id=v12.id, week_number=49, year=2026, week_start=date.fromisocalendar(2026, 49, 1),
                resumes_sent=1, candidates_agreed=4, interviews_conducted=2, offer_made=1, offer_accepted=2,
            ))
            # v16b: report with out-of-dictionary offer rejection reason
            db.add(WeeklyReport(
                vacancy_id=v16b.id, week_number=49, year=2026, week_start=date.fromisocalendar(2026, 49, 1),
                resumes_sent=2, candidates_agreed=1, interviews_conducted=1, offer_made=1, offer_accepted=0,
                offer_rejection_reason="Придуманная причина",
            ))

            # Candidate events for checks 13, 15, 16
            db.add_all([
                VacancyCandidateEvent(
                    vacancy_id=v13a.id, vacancy_code=v13a.vacancy_id, position_name=v13a.position_name,
                    candidate_name="Зависший Кандидат", stage="Проверка СБ", is_offer=False,
                    event_date=date(2026, 12, 10), week_number=50, year=2026,
                ),
                VacancyCandidateEvent(
                    vacancy_id=v15a.id, vacancy_code=v15a.vacancy_id, position_name=v15a.position_name,
                    candidate_name="Отклонённый Финалист", stage="Отказ финалисту", is_offer=False,
                    offer_rejection_reason=None, event_date=date(2026, 12, 10), week_number=50, year=2026,
                ),
                VacancyCandidateEvent(
                    vacancy_id=v16a.id, vacancy_code=v16a.vacancy_id, position_name=v16a.position_name,
                    candidate_name="Отказавшийся от оффера", stage="Отказ от оффера", is_offer=True,
                    offer_rejection_reason="", event_date=date(2026, 12, 10), week_number=50, year=2026,
                ),
            ])
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get(
                "/api/dashboards/data-quality",
                headers={"Authorization": f"Bearer {tokens['sa']}"},
            )
            assert resp.status_code == 200
            data = resp.json()

        checks_map = {c["key"]: c for c in data["checks"]}
        assert len(checks_map) == 24

        # Clean vacancies must NEVER be flagged anywhere
        for key, chk in checks_map.items():
            flagged_codes = {it["vacancy_id"] for it in chk["items"]}
            assert "CLEAN-CLOSED" not in flagged_codes, f"CLEAN-CLOSED unexpectedly flagged by {key}"
            assert "CLEAN-OPEN" not in flagged_codes, f"CLEAN-OPEN unexpectedly flagged by {key}"

        expected_hits = {
            "missing_status": {"CHK-01"},
            "closed_missing_close_date": {"CHK-02"},
            "closed_missing_both_dates": {"CHK-03"},
            "close_before_or_eq_open": {"CHK-04"},
            "closed_missing_open_date": {"CHK-05"},
            "cancel_missing_date": {"CHK-06"},
            "hold_missing_date": {"CHK-07"},
            "open_missing_recruiter": {"CHK-08"},
            "invalid_quantity": {"CHK-09"},
            "anomalous_date_year": {"CHK-10"},
            "closed_without_offer_made": {"CHK-11"},
            "funnel_order_violation": {"CHK-12"},
            "candidate_sync_mismatch": {"CHK-13A", "CHK-13B", "CHK-13C"},
            "anomalous_salary": {"CHK-14"},
            "finalist_rejection_invalid": {"CHK-15A", "CHK-15B"},
            "offer_rejection_invalid": {"CHK-16A", "CHK-16B"},
            "missing_block": {"CHK-17"},
            "closed_missing_recruiter": {"CHK-18"},
            "closed_missing_source": {"CHK-19"},
            "closed_missing_candidate_company": {"CHK-20"},
            "closed_missing_salary": {"CHK-21"},
            "missing_it_role_or_level": {"CHK-22"},
            "missing_replacement_or_employment": {"CHK-23"},
            "missing_transfer_or_ex_employee": {"CHK-24A", "CHK-24B"},
        }

        for key, must_contain in expected_hits.items():
            chk = checks_map[key]
            actual_codes = {it["vacancy_id"] for it in chk["items"]}
            assert must_contain == actual_codes, f"Check {key}: expected {must_contain}, got {actual_codes}"
            assert chk["count"] == len(actual_codes)
            for it in chk["items"]:
                assert it["detail"], f"Empty detail for {key}/{it['vacancy_id']}"
                assert it["focus_fields"], f"Empty focus_fields for {key}/{it['vacancy_id']}"

        summary = data["summary"]
        assert summary["checks_with_issues"] == 24
        assert summary["by_category"]["critical"] == 10
        assert summary["by_category"]["metrics"] == 10
        assert summary["by_category"]["missing"] == 9
        assert summary["total_issues"] == 29
        assert summary["checked_vacancies"] == 31
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_data_quality_filters_and_period_surfacing():
    engine, Session, users, dicts, tokens = await _setup_env()
    try:
        rec_id = users["rec"].id
        async with Session() as db:
            # Closed in October (outside Dec period) with missing salary
            v_oct = _make_clean_closed(
                dicts, rec_id, "OCT-OLD",
                open_date=date(2026, 9, 1), close_date=date(2026, 10, 15),
                status_changed_at=date(2026, 10, 15), salary_gross=None,
                block_id=dicts["blk_other"].id,
            )
            # Closed in Dec without close_date (in block Прочее)
            v_dec = _make_clean_closed(
                dicts, rec_id, "DEC-MISSING-CLOSE",
                open_date=date(2026, 11, 1), close_date=None,
                status_changed_at=date(2026, 12, 15),
                block_id=dicts["blk_other"].id,
            )
            # Closed with BOTH dates missing (MUST still surface even in Dec period!)
            v_no_dates = _make_clean_closed(
                dicts, rec_id, "NO-DATES",
                open_date=date(2026, 11, 1), close_date=None, status_changed_at=None,
                block_id=dicts["blk_other"].id,
            )
            # Cancel with no date (MUST still surface even in Dec period!)
            v_cancel = _make_clean_open(
                dicts, rec_id, "CANCEL-NO-DATE",
                status_id=dicts["st_cancel"].id, open_date=date(2026, 11, 1),
                status_changed_at=None, close_date=None, block_id=dicts["blk_other"].id,
            )
            # Missing status in another block (should be excluded by block filter)
            v_other_blk = _make_clean_open(
                dicts, rec_id, "DEV-NO-ST", status_id=None, block_id=dicts["blk_dev"].id,
            )
            db.add_all([v_oct, v_dec, v_no_dates, v_cancel, v_other_blk])
            await db.flush()
            for vc in (v_oct, v_dec, v_no_dates):
                _add_clean_closed_report(db, vc.id)
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.get(
                f"/api/dashboards/data-quality?start_date=2026-12-01&end_date=2026-12-31&block_ids={dicts['blk_other'].id}",
                headers={"Authorization": f"Bearer {tokens['sa']}"},
            )
            assert r.status_code == 200
            chk = {c["key"]: {it["vacancy_id"] for it in c["items"]} for c in r.json()["checks"]}

        # OCT-OLD ended before Dec 1 -> excluded
        assert "OCT-OLD" not in chk["closed_missing_salary"]
        # DEV-NO-ST is in blk_dev -> excluded by block filter
        assert "DEV-NO-ST" not in chk["missing_status"]
        # Dec vacancy without close_date -> caught!
        assert chk["closed_missing_close_date"] == {"DEC-MISSING-CLOSE"}
        # Broken-date vacancies still surfaced inside period!
        assert chk["closed_missing_both_dates"] == {"NO-DATES"}
        assert chk["cancel_missing_date"] == {"CANCEL-NO-DATE"}
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_data_quality_fix_flow_syncs_checks_and_dashboards():
    """
    Полный сквозной сценарий исправления:
    1) Воспроизводит реальный кейс расхождения 2 vs 1 в декабре (закрыта без close_date в блоке Прочее);
    2) Плюс дефекты воронки, рассинхрона финалиста, причины отказа и аномальной ЗП;
    3) После правок через реальные PATCH-эндпоинты (/vacancies, /reports, /events/candidates)
       каждое расхождение немедленно исчезает из /dashboards/data-quality,
       а /dashboards/metrics сразу показывает сошедшиеся цифры без устаревшего кэша.
    """
    engine, Session, users, dicts, tokens = await _setup_env()
    try:
        rec_id = users["rec"].id
        async with Session() as db:
            # 1 normal closed vacancy in Dec (block Прочее)
            v_ok = _make_clean_closed(
                dicts, rec_id, "DEC-OK",
                open_date=date(2026, 11, 20), close_date=date(2026, 12, 10),
                status_changed_at=date(2026, 12, 10), block_id=dicts["blk_other"].id,
            )
            # 1 broken closed vacancy in Dec (block Прочее): close_date=None -> causes 2 vs 1 mismatch!
            v_broken = _make_clean_closed(
                dicts, rec_id, "DEC-BROKEN",
                open_date=date(2026, 11, 25), close_date=None,
                status_changed_at=date(2026, 12, 18), block_id=dicts["blk_other"].id,
                salary_gross=5000,  # also anomalous_salary
            )
            # 1 vacancy with funnel violation + no offer_made + candidate sync mismatch + bad finalist rejection
            v_metrics = _make_clean_closed(
                dicts, rec_id, "FIX-METRICS",
                open_date=date(2026, 11, 10), close_date=date(2026, 12, 5),
                status_changed_at=date(2026, 12, 5), block_id=dicts["blk_dev"].id,
            )
            v_sync = _make_clean_open(
                dicts, rec_id, "FIX-SYNC",
                open_date=date(2026, 11, 15), status_changed_at=date(2026, 11, 15),
                block_id=dicts["blk_dev"].id,
            )
            db.add_all([v_ok, v_broken, v_metrics, v_sync])
            await db.flush()

            _add_clean_closed_report(db, v_ok.id, week_num=50)
            _add_clean_closed_report(db, v_broken.id, week_num=50)
            rep_bad = WeeklyReport(
                vacancy_id=v_metrics.id, week_number=49, year=2026, week_start=date.fromisocalendar(2026, 49, 1),
                resumes_sent=1, candidates_agreed=3, interviews_conducted=2, offer_made=0, offer_accepted=1,
            )
            db.add(rep_bad)
            ev_stuck = VacancyCandidateEvent(
                vacancy_id=v_sync.id, vacancy_code=v_sync.vacancy_id, position_name=v_sync.position_name,
                candidate_name="Иванов Иван", stage="Проверка СБ", is_offer=False,
                event_date=date(2026, 12, 12), week_number=50, year=2026,
            )
            ev_bad_rej = VacancyCandidateEvent(
                vacancy_id=v_sync.id, vacancy_code=v_sync.vacancy_id, position_name=v_sync.position_name,
                candidate_name="Смирнов Олег", stage="Отказ финалисту", is_offer=False,
                offer_rejection_reason="", event_date=date(2026, 12, 11), week_number=50, year=2026,
            )
            db.add_all([ev_stuck, ev_bad_rej])
            await db.commit()
            for obj in (v_ok, v_broken, v_metrics, v_sync, rep_bad, ev_stuck, ev_bad_rej):
                await db.refresh(obj)

        hdr = {"Authorization": f"Bearer {tokens['sa']}"}
        dec_q = f"start_date=2026-12-01&end_date=2026-12-31&block_ids={dicts['blk_other'].id}"

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # BEFORE FIX: verify 2 vs 1 mismatch on /dashboards/metrics!
            m_before = (await client.get(f"/api/dashboards/metrics?{dec_q}", headers=hdr)).json()
            iv_closed_before = m_before["chart_ivakhin_statuses"][0]["closed"]
            rec_closed_before = m_before["chart_closed_by_recruiter"]["by_year"]["2026"]["totals"]["total"]
            assert iv_closed_before == 2
            assert rec_closed_before == 1  # MISMATCH!

            dq_before = (await client.get("/api/dashboards/data-quality", headers=hdr)).json()
            dq_map_before = {c["key"]: c["count"] for c in dq_before["checks"]}
            assert dq_map_before["closed_missing_close_date"] == 1
            assert dq_map_before["anomalous_salary"] == 1
            assert dq_map_before["closed_without_offer_made"] == 1
            assert dq_map_before["funnel_order_violation"] == 1
            assert dq_map_before["candidate_sync_mismatch"] == 1
            assert dq_map_before["finalist_rejection_invalid"] == 1

            # FIX 1: Patch v_broken (set close_date and normal salary)
            r_fix1 = await client.patch(
                f"/api/vacancies/{v_broken.id}",
                json={"close_date": "2026-12-18", "salary_gross": 220000},
                headers=hdr,
            )
            assert r_fix1.status_code == 200

            # Verify dashboard metrics IMMEDIATELY match 2 == 2 (cache cleared!)
            m_after = (await client.get(f"/api/dashboards/metrics?{dec_q}", headers=hdr)).json()
            iv_closed_after = m_after["chart_ivakhin_statuses"][0]["closed"]
            rec_closed_after = m_after["chart_closed_by_recruiter"]["by_year"]["2026"]["totals"]["total"]
            assert iv_closed_after == 2
            assert rec_closed_after == 2  # EXACT PARITY!

            # FIX 2: Patch rep_bad funnel counts
            r_fix2 = await client.patch(
                f"/api/reports/{rep_bad.id}",
                json={
                    "resumes_sent": 5,
                    "candidates_agreed": 3,
                    "interviews_conducted": 2,
                    "offer_made": 1,
                    "offer_accepted": 1,
                },
                headers=hdr,
            )
            assert r_fix2.status_code == 200

            # FIX 3: Move stuck active finalist to Отказ финалисту with valid reason & fix ev_bad_rej reason
            r_fix3a = await client.patch(
                f"/api/events/candidates/{ev_stuck.id}",
                json={
                    "stage": "Отказ финалисту",
                    "offer_rejection_reason": "Выбрали другого кандидата",
                    "sync_vacancy_card": True,
                },
                headers=hdr,
            )
            assert r_fix3a.status_code == 200

            r_fix3b = await client.patch(
                f"/api/events/candidates/{ev_bad_rej.id}",
                json={
                    "stage": "Отказ финалисту",
                    "offer_rejection_reason": "Выбрали другого кандидата",
                    "sync_vacancy_card": False,
                },
                headers=hdr,
            )
            assert r_fix3b.status_code == 200

            # AFTER ALL FIXES: every single check must be 0!
            dq_after = (await client.get("/api/dashboards/data-quality", headers=hdr)).json()
            assert dq_after["summary"]["total_issues"] == 0, [
                (c["key"], c["items"]) for c in dq_after["checks"] if c["count"] > 0
            ]
            assert dq_after["summary"]["affected_vacancies"] == 0
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
