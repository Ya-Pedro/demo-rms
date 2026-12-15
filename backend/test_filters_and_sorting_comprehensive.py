"""
Полный регрессионный тест фильтров, чекбокса «Только пустые», взаимозависимых опций
и сортировок для разделов «Вакансии», «Отчёты» (текущий и исторический срезы) и «Журнал событий».
"""
import asyncio
import os
import sys
from datetime import date, datetime, timedelta, timezone

os.environ["RMS_ALLOW_DEFAULT_SECRET"] = "1"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from server import app
from auth import create_access_token, get_password_hash
from models import (
    Dictionary,
    DictionaryType,
    User,
    UserRole,
    Vacancy,
    VacancyHistory,
    WeeklyReport,
)
from services.holidays import calculate_working_days, _get_ru_holidays, local_today_date
from services.vacancy_service import get_current_week_info


def _naive_working_days(start: date, end: date) -> int:
    if not start or not end or end < start:
        return 0
    hols = _get_ru_holidays(start.year, end.year)
    c = 0
    cur = start
    while cur <= end:
        if cur.weekday() < 5 and cur not in hols:
            c += 1
        cur += timedelta(days=1)
    return c


def test_working_days_equivalence():
    samples = [
        (date(2026, 12, 15), date(2026, 12, 28)),
        (date(2025, 12, 25), date(2026, 1, 15)),
        (date(2026, 1, 1), date(2026, 1, 1)),
        (date(2026, 1, 1), date(2026, 12, 31)),
        (date(2024, 2, 20), date(2026, 6, 20)),
        (date(2026, 5, 1), date(2026, 5, 15)),
        (date(2026, 12, 28), date(2026, 12, 15)),
    ]
    base = date(2025, 1, 1)
    for d1 in range(0, 60, 7):
        for span in (0, 1, 2, 3, 5, 6, 7, 10, 14, 30, 95):
            s = base + timedelta(days=d1)
            e = s + timedelta(days=span)
            samples.append((s, e))
    for s, e in samples:
        fast = calculate_working_days(s, e)
        slow = _naive_working_days(s, e)
        assert fast == slow, f"Mismatch for {s}..{e}: fast={fast} != slow={slow}"
    print(f"[PASS] calculate_working_days O(1) matches naive loop across {len(samples)} ranges")


async def run_api_tests():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    cur_wk, cur_yr = get_current_week_info()
    today = local_today_date()
    jan4 = date(cur_yr, 1, 4)
    cur_week_start = jan4 - timedelta(days=jan4.weekday()) + timedelta(weeks=cur_wk - 1)
    prev_week_start = cur_week_start - timedelta(days=7)
    prev_iso = prev_week_start.isocalendar()
    prev_wk, prev_yr = prev_iso[1], prev_iso[0]

    async with SessionLocal() as db:
        admin = User(
            email="sa@test.ru",
            hashed_password=get_password_hash("Pass123!"),
            full_name="Супер Админ",
            role=UserRole.SUPERADMIN,
            is_active=True,
            is_temporary_password=False,
        )
        rec1 = User(
            email="rec1@test.ru",
            hashed_password=get_password_hash("Pass123!"),
            full_name="Иванова Анна",
            role=UserRole.RECRUITER,
            is_active=True,
            is_temporary_password=False,
        )
        rec2 = User(
            email="rec2@test.ru",
            hashed_password=get_password_hash("Pass123!"),
            full_name="Петрова Елена",
            role=UserRole.RECRUITER,
            is_active=True,
            is_temporary_password=False,
        )
        db.add_all([admin, rec1, rec2])
        await db.flush()

        # Dictionaries
        d_open = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Открыта", sort_order=1)
        d_exit = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Выход", sort_order=2)
        d_hold = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Hold", sort_order=3)
        d_closed = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Закрыта", sort_order=4)
        d_mid = Dictionary(type=DictionaryType.SPECIALIST_LEVEL, value="Мидл", sort_order=1)
        d_sen = Dictionary(type=DictionaryType.SPECIALIST_LEVEL, value="Сеньор", sort_order=2)
        d_role1 = Dictionary(type=DictionaryType.IT_ROLE, value="Backend", sort_order=1)
        d_role2 = Dictionary(type=DictionaryType.IT_ROLE, value="QA", sort_order=2)
        d_proj1 = Dictionary(type=DictionaryType.PROJECT, value="Альфа", sort_order=1)
        d_proj2 = Dictionary(type=DictionaryType.PROJECT, value="Бета", sort_order=2)
        d_am1 = Dictionary(type=DictionaryType.ADMIN_MANAGER, value="Сидоров С.С.", sort_order=1)
        d_src1 = Dictionary(type=DictionaryType.SOURCE, value="HH", sort_order=1)
        d_blk1 = Dictionary(type=DictionaryType.BLOCK, value="ИТ", sort_order=1)
        d_emp1 = Dictionary(type=DictionaryType.EMPLOYMENT_TYPE, value="Штат", sort_order=1)
        d_rep1 = Dictionary(type=DictionaryType.REPLACEMENT_TYPE, value="Новая", sort_order=1)
        d_itr1 = Dictionary(type=DictionaryType.INTERNAL_TRANSFER, value="Нет", sort_order=1)
        d_feas1 = Dictionary(type=DictionaryType.FEASIBILITY, value="TEO-DICT-01", sort_order=1)
        db.add_all([
            d_open, d_exit, d_hold, d_closed, d_mid, d_sen, d_role1, d_role2,
            d_proj1, d_proj2, d_am1, d_src1, d_blk1, d_emp1, d_rep1, d_itr1, d_feas1,
        ])
        await db.flush()

        # Vacancy 9155 (exact reproduction of user's bug!):
        # Static Vacancy.interviews_fact = 0, but current-week WeeklyReport.interviews_conducted = 6!
        # open_date=2026-12-15, close_date=2026-12-28 => calendar=13, working=10!
        v9155 = Vacancy(
            vacancy_id="9155",
            open_date=date(2026, 12, 15),
            close_date=date(2026, 12, 28),
            status_changed_at=date(2026, 12, 15),
            quantity=1,
            level_id=d_mid.id,
            position_name="Администратор проекта",
            status_id=d_exit.id,
            it_role_id=d_role1.id,
            admin_manager_id=d_am1.id,
            team_lead_text="Тимлид Альфа",
            project_id=d_proj1.id,
            resume_at_customer=0,
            resume_approved=0,
            interviews_fact=0,
            interviews_plan=0,
            offer_made=0,
            offer_accepted_cnt=0,
            city_text="Москва",
            source_id=d_src1.id,
            internal_transfer_id=d_itr1.id,
            recommender_name="Рекомендатель 1",
            candidate_name="Иванов Иван",
            candidate_company="ООО Тест",
            replacement_type_id=d_rep1.id,
            ex_employee_name="Бывший Сотр",
            unit_id="UNIT-1",
            employment_type_id=d_emp1.id,
            feasibility_id=d_feas1.id,
            feasibility_text="TEO-DICT-01",
            iqhr_link="https://iqhr.local/9155",
            recruiter_id=rec1.id,
            co_recruiter_id=rec2.id,
            block_id=d_blk1.id,
            hold_days=0,
            salary_gross=150000,
            offer_rejection_reason="Контроффер от текущего работодателя",
            finalist_rejection_reason="Не прошел проверку СБ",
            comment="Актуальный комментарий",
        )

        # Vacancy 9156: NO weekly reports (all funnel = 0), custom text feasibility ("OPEX"),
        # Hold status with live hold_days, empty candidate/salary/close_date/status_changed_at
        v9156 = Vacancy(
            vacancy_id="9156",
            open_date=today - timedelta(days=20),
            close_date=None,
            status_changed_at=today - timedelta(days=3),
            quantity=2,
            level_id=d_sen.id,
            position_name="QA Инженер",
            status_id=d_hold.id,
            it_role_id=d_role2.id,
            project_id=d_proj2.id,
            team_lead_text=None,
            city_text=None,
            feasibility_id=None,
            feasibility_text="OPEX",
            recruiter_id=rec2.id,
            co_recruiter_id=None,
            hold_days=2,
            salary_gross=None,
            offer_rejection_reason=None,
            finalist_rejection_reason=None,
            comment=None,
        )

        # Vacancy 9157: open_date IS NULL (empty work_duration_days), status_id IS NULL,
        # all-digit custom feasibility_text ("01000504255235"), recruiter_id IS NULL,
        # weekly report with all zeros
        v9157 = Vacancy(
            vacancy_id="9157",
            open_date=None,
            close_date=None,
            status_changed_at=None,
            quantity=1,
            level_id=None,
            position_name="Пустая вакансия",
            status_id=None,
            it_role_id=None,
            project_id=None,
            feasibility_id=None,
            feasibility_text="01000504255235",
            recruiter_id=None,
            co_recruiter_id=None,
            hold_days=0,
            salary_gross=200000,
        )

        # Vacancy 9158: case-insensitive fallback feasibility matching dict ("тэо-dict-01"),
        # empty feasibility_id, empty vacancy_id ("") -> tests empty text & case-insensitive match
        v9158 = Vacancy(
            vacancy_id="",
            open_date=date(2026, 12, 1),
            close_date=date(2026, 12, 4),
            status_changed_at=date(2026, 12, 4),
            quantity=1,
            level_id=None,
            position_name="Без кода",
            status_id=d_open.id,
            feasibility_id=None,
            feasibility_text="teo-dict-01",
            recruiter_id=rec1.id,
            hold_days=0,
            salary_gross=None,
        )

        # Vacancy 9159: completely empty feasibility (both id=None, text=None),
        # static Vacancy.interviews_fact = 9 (stale!), but current-week WR has interviews_conducted = 0!
        v9159 = Vacancy(
            vacancy_id="9159",
            open_date=date(2026, 12, 10),
            close_date=date(2026, 12, 14),
            status_changed_at=date(2026, 12, 14),
            quantity=1,
            position_name="Устаревшие счётчики",
            status_id=d_open.id,
            interviews_fact=9,
            resume_at_customer=99,
            feasibility_id=None,
            feasibility_text=None,
            recruiter_id=rec1.id,
            hold_days=0,
        )

        db.add_all([v9155, v9156, v9157, v9158, v9159])
        await db.flush()

        # Weekly reports for current week
        wr_9155_cur = WeeklyReport(
            vacancy_id=v9155.id,
            week_number=cur_wk,
            year=cur_yr,
            week_start=cur_week_start,
            resumes_sent=15,
            candidates_agreed=10,
            interviews_conducted=6,
            interviews_planned=4,
            offer_made=1,
            offer_accepted=1,
            user_id=rec1.id,
        )
        wr_9156_prev = WeeklyReport(
            vacancy_id=v9156.id,
            week_number=prev_wk,
            year=prev_yr,
            week_start=prev_week_start,
            resumes_sent=3,
            candidates_agreed=2,
            interviews_conducted=1,
            interviews_planned=0,
            offer_made=0,
            offer_accepted=0,
            user_id=rec2.id,
        )
        wr_9157_cur = WeeklyReport(
            vacancy_id=v9157.id,
            week_number=cur_wk,
            year=cur_yr,
            week_start=cur_week_start,
            resumes_sent=0,
            candidates_agreed=0,
            interviews_conducted=0,
            interviews_planned=0,
            offer_made=0,
            offer_accepted=0,
            user_id=admin.id,
        )
        wr_9159_cur = WeeklyReport(
            vacancy_id=v9159.id,
            week_number=cur_wk,
            year=cur_yr,
            week_start=cur_week_start,
            resumes_sent=0,
            candidates_agreed=0,
            interviews_conducted=0,
            interviews_planned=0,
            offer_made=0,
            offer_accepted=0,
            user_id=rec1.id,
        )
        db.add_all([wr_9155_cur, wr_9156_prev, wr_9157_cur, wr_9159_cur])

        # History rows for testing exact status filter ("Оффер" vs "Преоффер" vs "Оффер принят" vs "Отказ от оффера")
        now_utc = datetime.now(timezone.utc)
        for st in ("Оффер", "Преоффер", "Оффер принят", "Отказ от оффера"):
            db.add(VacancyHistory(
                vacancy_id=v9155.id,
                user_id=admin.id,
                action_type="UPDATE",
                changes='{"Статус вакансии": {"old": "Открыта", "new": "' + st + '"}}',
                vacancy_snapshot=f"9155 — {st}",
                status_name_snapshot=st,
                recruiter_id_snapshot=rec1.id,
                project_id_snapshot=d_proj1.id,
                created_at=now_utc,
            ))

        await db.commit()

        # Store IDs for assertions
        from services.holidays import compute_work_duration_days
        ids = {
            "v9155": v9155.id, "v9156": v9156.id, "v9157": v9157.id,
            "v9158": v9158.id, "v9159": v9159.id,
            "d_open": d_open.id, "d_exit": d_exit.id, "d_hold": d_hold.id,
            "d_feas1": d_feas1.id, "d_proj1": d_proj1.id, "rec1": rec1.id, "rec2": rec2.id,
            "v9156_wd": compute_work_duration_days(
                v9156.open_date, v9156.close_date, v9156.hold_days, "Hold", v9156.status_changed_at
            ),
        }

    token = create_access_token({"sub": "sa@test.ru", "role": "superadmin"})
    headers = {"Authorization": f"Bearer {token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. REGRESSION TEST: Vacancy 9155 funnel filters ("0", "__empty__", exact value, invalid)
        funnel_tests = [
            ("search_resume_at_customer", "resume_at_customer", 15),
            ("search_resume_approved",    "resume_approved",    10),
            ("search_interviews_fact",    "interviews_fact",    6),
            ("search_interviews_plan",    "interviews_plan",    4),
            ("search_offer_made",         "offer_made",         1),
            ("search_offer_accepted",     "offer_accepted",     1),
        ]
        for param, field, val9155 in funnel_tests:
            # Filter "0" MUST exclude 9155 AND include 9159 (which has stale static 9/99 but 0 in WR!)
            r0 = await client.get(f"/api/vacancies?week_number={cur_wk}&year={cur_yr}&{param}=0", headers=headers)
            assert r0.status_code == 200, r0.text
            got0 = {x["id"] for x in r0.json()["items"]}
            assert ids["v9155"] not in got0, f"BUG: 9155 appeared for {param}=0!"
            assert ids["v9159"] in got0, f"BUG: 9159 missing for {param}=0 (stale static column leaked!)"
            assert got0 == {ids["v9156"], ids["v9157"], ids["v9158"], ids["v9159"]}, f"{param}=0 got {got0}"
            assert all(x[field] == 0 for x in r0.json()["items"])

            # Filter "__empty__" (Только пустые) MUST give exact same set as "0"
            re_ = await client.get(f"/api/vacancies?week_number={cur_wk}&year={cur_yr}&{param}=__empty__", headers=headers)
            assert re_.status_code == 200
            gote = {x["id"] for x in re_.json()["items"]}
            assert gote == got0, f"{param}=__empty__ mismatch: {gote} != {got0}"

            # Filter exact value of 9155 MUST return ONLY 9155
            rv = await client.get(f"/api/vacancies?week_number={cur_wk}&year={cur_yr}&{param}={val9155}", headers=headers)
            assert rv.status_code == 200
            gotv = {x["id"] for x in rv.json()["items"]}
            assert gotv == {ids["v9155"]}, f"{param}={val9155} expected only 9155, got {gotv}"
            assert rv.json()["items"][0][field] == val9155

            # Filter invalid string MUST return 0 rows (NOT all rows!)
            rbad = await client.get(f"/api/vacancies?week_number={cur_wk}&year={cur_yr}&{param}=abc", headers=headers)
            assert rbad.status_code == 200
            assert rbad.json()["total"] == 0, f"{param}=abc returned {rbad.json()['total']} instead of 0"

        # Check /vacancies/filter-options respects funnel filter + week_number/year!
        ropts = await client.get(
            f"/api/vacancies/filter-options?week_number={cur_wk}&year={cur_yr}&search_interviews_fact=6",
            headers=headers,
        )
        assert ropts.status_code == 200
        status_opts = [x["value"] for x in ropts.json()["status_id"]["items"]]
        assert status_opts == ["Выход"], f"filter-options for interviews_fact=6 returned {status_opts}"
        print("[PASS] All 6 funnel column filters ('0', '__empty__', exact, invalid, filter-options) verified!")

        # 2. work_duration_days EXACT WORKING DAYS filter & sorting (Vacancies & Reports)
        # 9155: 2026-12-15..2026-12-28 => working days = 10, calendar = 13
        r_wd10 = await client.get("/api/vacancies?search_work_duration_days=10", headers=headers)
        assert r_wd10.status_code == 200
        assert {x["id"] for x in r_wd10.json()["items"]} == {ids["v9155"]}, f"wd=10 got {r_wd10.json()['items']}"

        r_wd13 = await client.get("/api/vacancies?search_work_duration_days=13", headers=headers)
        assert ids["v9155"] not in {x["id"] for x in r_wd13.json()["items"]}, "BUG: calendar days 13 matched 9155!"

        # Hold vacancy (9156) live hold deduction
        r_9156 = await client.get("/api/vacancies?search_vacancy_id=9156", headers=headers)
        assert r_9156.json()["items"][0]["work_duration_days"] == ids["v9156_wd"]
        r_wd_hold = await client.get(f"/api/vacancies?search_work_duration_days={ids['v9156_wd']}", headers=headers)
        assert ids["v9156"] in {x["id"] for x in r_wd_hold.json()["items"]}, "Hold vacancy work_duration_days filter failed"

        # Empty work_duration_days -> ONLY v9157 (open_date IS NULL)
        r_wd_emp = await client.get("/api/vacancies?search_work_duration_days=__empty__", headers=headers)
        assert {x["id"] for x in r_wd_emp.json()["items"]} == {ids["v9157"]}

        # Invalid work_duration_days -> 0 rows
        r_wd_bad = await client.get("/api/vacancies?search_work_duration_days=notanumber", headers=headers)
        assert r_wd_bad.json()["total"] == 0

        # Sorting by work_duration_days ASC (NULL first, then strictly ascending displayed values)
        r_wd_asc = await client.get("/api/vacancies?sort_field=work_duration_days&sort_order=asc", headers=headers)
        wds_asc = [x["work_duration_days"] for x in r_wd_asc.json()["items"]]
        assert wds_asc[0] is None, f"ASC should put NULL first, got {wds_asc}"
        non_null_asc = [w for w in wds_asc if w is not None]
        assert non_null_asc == sorted(non_null_asc), f"work_duration_days ASC out of order: {wds_asc}"

        # Sorting by work_duration_days DESC (strictly descending displayed values, NULL last)
        r_wd_desc = await client.get("/api/vacancies?sort_field=work_duration_days&sort_order=desc", headers=headers)
        wds_desc = [x["work_duration_days"] for x in r_wd_desc.json()["items"]]
        assert wds_desc[-1] is None, f"DESC should put NULL last, got {wds_desc}"
        non_null_desc = [w for w in wds_desc if w is not None]
        assert non_null_desc == sorted(non_null_desc, reverse=True), f"work_duration_days DESC out of order: {wds_desc}"
        print(f"[PASS] work_duration_days filter & ASC/DESC sorting verified! ASC={wds_asc}, DESC={wds_desc}")

        # 3. Numeric salary_gross with spaces ("150 000"), empty, invalid, quantity empty
        r_sal_sp = await client.get("/api/vacancies?search_salary_gross=150%20000", headers=headers)
        assert {x["id"] for x in r_sal_sp.json()["items"]} == {ids["v9155"]}
        r_sal_emp = await client.get("/api/vacancies?search_salary_gross=__empty__", headers=headers)
        assert {x["id"] for x in r_sal_emp.json()["items"]} == {ids["v9156"], ids["v9158"], ids["v9159"]}
        r_sal_bad = await client.get("/api/vacancies?search_salary_gross=150.5", headers=headers)
        assert r_sal_bad.json()["total"] == 0
        r_qty2 = await client.get("/api/vacancies?search_quantity=2", headers=headers)
        assert {x["id"] for x in r_qty2.json()["items"]} == {ids["v9156"]}
        r_qty_emp = await client.get("/api/vacancies?search_quantity=__empty__", headers=headers)
        assert r_qty_emp.status_code == 200 and r_qty_emp.json()["total"] == 0
        r_qty_bad = await client.get("/api/vacancies?search_quantity=abc", headers=headers)
        assert r_qty_bad.status_code == 200 and r_qty_bad.json()["total"] == 0
        print("[PASS] salary_gross (with spaces, empty, invalid) & quantity empty verified!")

        # 4. Hybrid feasibility_id filter & /filter-options (dict ID, case-insensitive text, custom text:OPEX, all-digit text:, empty 0)
        rf_opts = await client.get("/api/vacancies/filter-options", headers=headers)
        feas_items = rf_opts.json()["feasibility_id"]["items"]
        feas_ids = {x["id"] for x in feas_items}
        assert ids["d_feas1"] in feas_ids, f"Dict feasibility missing: {feas_items}"
        assert "text:OPEX" in feas_ids, f"Custom text:OPEX missing: {feas_items}"
        assert "text:01000504255235" in feas_ids, f"All-digit custom feasibility missing: {feas_items}"
        assert rf_opts.json()["feasibility_id"]["has_empty"] is True

        # Dict ID matches BOTH v9155 (feasibility_id=d_feas1) AND v9158 (feasibility_id=None, text="тэо-dict-01" case-insensitive!)
        rf_dict = await client.get(f"/api/vacancies?feasibility_id={ids['d_feas1']}", headers=headers)
        assert {x["id"] for x in rf_dict.json()["items"]} == {ids["v9155"], ids["v9158"]}
        # Custom text:OPEX -> v9156
        rf_opex = await client.get("/api/vacancies?feasibility_id=text:OPEX", headers=headers)
        assert {x["id"] for x in rf_opex.json()["items"]} == {ids["v9156"]}
        # Custom all-digit text:01000504255235 -> v9157
        rf_dig = await client.get("/api/vacancies?feasibility_id=text:01000504255235", headers=headers)
        assert {x["id"] for x in rf_dig.json()["items"]} == {ids["v9157"]}
        # Empty 0 -> ONLY v9159
        rf_emp = await client.get("/api/vacancies?feasibility_id=0", headers=headers)
        assert {x["id"] for x in rf_emp.json()["items"]} == {ids["v9159"]}
        print("[PASS] Hybrid feasibility_id filter (dict, case-insensitive, custom text, all-digit text, empty) verified!")

        # 5. Date filters (range, partial from, partial to, empty, invalid)
        r_d_range = await client.get("/api/vacancies?search_open_date_from=2026-12-10&search_open_date_to=2026-12-15", headers=headers)
        assert {x["id"] for x in r_d_range.json()["items"]} >= {ids["v9155"], ids["v9159"]}
        assert ids["v9158"] not in {x["id"] for x in r_d_range.json()["items"]}
        assert ids["v9157"] not in {x["id"] for x in r_d_range.json()["items"]}

        r_d_emp = await client.get("/api/vacancies?search_open_date=empty", headers=headers)
        assert {x["id"] for x in r_d_emp.json()["items"]} == {ids["v9157"]}

        r_d_bad = await client.get("/api/vacancies?search_open_date_from=not-a-date", headers=headers)
        assert r_d_bad.json()["total"] == 0
        print("[PASS] Date filters (range, empty, invalid) verified!")

        # 6. Text filters + empty + vacancy_id empty
        r_vid_emp = await client.get("/api/vacancies?search_vacancy_id=__empty__", headers=headers)
        assert {x["id"] for x in r_vid_emp.json()["items"]} == {ids["v9158"]}
        r_vid_exact = await client.get("/api/vacancies?search_vacancy_id=9155", headers=headers)
        assert {x["id"] for x in r_vid_exact.json()["items"]} == {ids["v9155"]}
        r_cand_emp = await client.get("/api/vacancies?search_candidate_name=__empty__", headers=headers)
        assert ids["v9155"] not in {x["id"] for x in r_cand_emp.json()["items"]}
        assert len(r_cand_emp.json()["items"]) == 4

        # Recruiter empty (0) vs valid
        r_rec_emp = await client.get("/api/vacancies?recruiter_id=0", headers=headers)
        assert {x["id"] for x in r_rec_emp.json()["items"]} == {ids["v9157"]}

        # Offer & finalist rejection reasons (exact & __empty__)
        r_orr = await client.get("/api/vacancies?offer_rejection_reason=Контроффер%20от%20текущего%20работодателя", headers=headers)
        assert {x["id"] for x in r_orr.json()["items"]} == {ids["v9155"]}
        r_orr_emp = await client.get("/api/vacancies?offer_rejection_reason=__empty__", headers=headers)
        assert ids["v9155"] not in {x["id"] for x in r_orr_emp.json()["items"]}
        r_frr = await client.get("/api/vacancies?finalist_rejection_reason=Не%20прошел%20проверку%20СБ", headers=headers)
        assert {x["id"] for x in r_frr.json()["items"]} == {ids["v9155"]}
        print("[PASS] Text, vacancy_id, recruiter, rejection reason filters verified!")

        # 7. ALL sortable columns on /api/vacancies (both ASC & DESC return 200 without errors)
        vac_sort_fields = [
            "vacancy_id", "open_date", "quantity", "level_id", "position_name", "status_id",
            "it_role_id", "admin_manager_id", "team_lead_text", "project_id",
            "resume_at_customer", "resume_approved", "interviews_fact", "interviews_plan",
            "offer_made", "offer_accepted", "offer_rejection_reason", "finalist_rejection_reason",
            "city_text", "source_id", "internal_transfer_id", "recommender_name",
            "status_changed_at", "close_date", "candidate_name", "comment",
            "candidate_company", "replacement_type_id", "ex_employee_name", "unit_id",
            "employment_type_id", "feasibility_id", "iqhr_link", "recruiter_id",
            "co_recruiter_id", "block_id", "work_duration_days", "salary_gross",
        ]
        for sf in vac_sort_fields:
            for so in ("asc", "desc"):
                rs = await client.get(f"/api/vacancies?sort_field={sf}&sort_order={so}&week_number={cur_wk}&year={cur_yr}", headers=headers)
                assert rs.status_code == 200, f"Vacancy sort {sf} {so} failed: {rs.text}"
        print(f"[PASS] All {len(vac_sort_fields)} Vacancy columns sorted ASC & DESC cleanly!")

        # 8. REPORTS (/api/reports/all, /api/reports/filter-options & /api/reports/all/export) — current SQL path
        r_rf_opts = await client.get(f"/api/reports/filter-options?year={cur_yr}&week_number={cur_wk}", headers=headers)
        assert r_rf_opts.status_code == 200, f"/reports/filter-options failed: {r_rf_opts.text}"
        r_rf_exp = await client.get(f"/api/reports/all/export?year={cur_yr}&week_number={cur_wk}&sort_field=work_duration_days&sort_order=desc", headers=headers)
        assert r_rf_exp.status_code == 200, f"/reports/all/export failed: {r_rf_exp.text}"

        # Verify status_id IS NULL (v9157) is NOT dropped when period is selected!
        r_rep_cur = await client.get(f"/api/reports/all?year={cur_yr}&week_number={cur_wk}", headers=headers)
        assert r_rep_cur.status_code == 200
        rep_ids = {x["id"] for x in r_rep_cur.json()["items"]}
        assert ids["v9157"] in rep_ids, "BUG: status_id IS NULL vacancy was dropped by SQL inactive-period rule!"
        assert ids["v9155"] in rep_ids

        # Reports funnel HAVING: "0", "__empty__", exact, invalid
        r_rh0 = await client.get(f"/api/reports/all?year={cur_yr}&week_number={cur_wk}&total_interviews_conducted=0", headers=headers)
        assert ids["v9155"] not in {x["id"] for x in r_rh0.json()["items"]}
        r_rh6 = await client.get(f"/api/reports/all?year={cur_yr}&week_number={cur_wk}&total_interviews_conducted=6", headers=headers)
        assert {x["id"] for x in r_rh6.json()["items"]} == {ids["v9155"]}
        r_rh_bad = await client.get(f"/api/reports/all?year={cur_yr}&week_number={cur_wk}&total_interviews_conducted=abc", headers=headers)
        assert r_rh_bad.json()["total"] == 0, f"Reports HAVING invalid returned {r_rh_bad.json()['total']}"
        r_rh_emp = await client.get(f"/api/reports/all?year={cur_yr}&week_number={cur_wk}&total_interviews_conducted=__empty__", headers=headers)
        assert {x["id"] for x in r_rh_emp.json()["items"]} == {x["id"] for x in r_rh0.json()["items"]}

        # Reports work_duration_days exact working days filter & sort
        r_rwd10 = await client.get("/api/reports/all?work_duration_days=10", headers=headers)
        assert {x["id"] for x in r_rwd10.json()["items"]} == {ids["v9155"]}
        r_rwd_asc = await client.get("/api/reports/all?sort_field=work_duration_days&sort_order=asc", headers=headers)
        rwds = [x["work_duration_days"] for x in r_rwd_asc.json()["items"]]
        assert rwds[0] is None and [w for w in rwds if w is not None] == sorted([w for w in rwds if w is not None])

        # Reports historical snapshot path (prev_wk, prev_yr -> cutoff_date < today; v9156 existed before prev_wk!)
        r_hist_rep = await client.get(f"/api/reports/all?year={prev_yr}&week_number={prev_wk}&total_interviews_conducted=1&status_name={ids['d_hold']}", headers=headers)
        assert r_hist_rep.status_code == 200
        assert {x["id"] for x in r_hist_rep.json()["items"]} == {ids["v9156"]}, f"Historical got {r_hist_rep.json()['items']}"
        r_hist_bad = await client.get(f"/api/reports/all?year={prev_yr}&week_number={prev_wk}&total_interviews_conducted=abc", headers=headers)
        assert r_hist_bad.json()["total"] == 0, "Historical snapshot invalid num returned non-zero!"

        # ALL sortable columns on /api/reports/all (current SQL + historical)
        rep_sort_fields = [
            "vacancy_ext_id", "open_date", "quantity", "level_name", "vacancy_name", "status_name",
            "it_role_name", "customer", "team_lead_name", "project_name",
            "total_resumes_sent", "total_candidates_agreed", "total_interviews_conducted",
            "total_interviews_planned", "total_offer_made", "total_offer_accepted",
            "offer_rejection_reason", "finalist_rejection_reason", "city_name", "source_name",
            "internal_transfer_name", "recommender_name", "status_changed_at", "close_date",
            "candidate_name", "comment", "candidate_company", "replacement_type_name",
            "ex_employee_name", "unit_id", "employment_type_name", "feasibility_name",
            "iqhr_link", "recruiter_name", "co_recruiter_name", "block_name",
            "work_duration_days", "salary_gross", "year", "report_count",
            "first_report_date", "last_updated",
        ]
        for sf in rep_sort_fields:
            for so in ("asc", "desc"):
                rs1 = await client.get(f"/api/reports/all?sort_field={sf}&sort_order={so}", headers=headers)
                assert rs1.status_code == 200, f"Reports SQL sort {sf} {so} failed: {rs1.text}"
                rs2 = await client.get(f"/api/reports/all?year={prev_yr}&week_number={prev_wk}&sort_field={sf}&sort_order={so}", headers=headers)
                assert rs2.status_code == 200, f"Reports historical sort {sf} {so} failed: {rs2.text}"
        print(f"[PASS] All {len(rep_sort_fields)} Report columns sorted ASC & DESC (SQL + historical) cleanly!")

        # 9. History exact status filter ("Оффер" must NOT match "Преоффер" / "Оффер принят" / "Отказ от оффера")
        r_ev_h = await client.get("/api/events/history?status_name=Оффер", headers=headers)
        assert r_ev_h.status_code == 200
        got_statuses = [x["status_name_snapshot"] for x in r_ev_h.json()["items"]]
        assert got_statuses == ["Оффер"], f"History status_name='Оффер' leaked: {got_statuses}"
        print("[PASS] History exact status_name filter verified (no substring bleed)!")

    app.dependency_overrides.clear()
    await engine.dispose()
    print("\nALL COMPREHENSIVE FILTER & SORTING TESTS PASSED 100%!")


if __name__ == "__main__":
    test_working_days_equivalence()
    asyncio.run(run_api_tests())
