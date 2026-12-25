import io
import json
import os
import sys
import types
from datetime import date, datetime, timedelta, timezone

import openpyxl
import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI, Header, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

os.environ.setdefault("RMS_ALLOW_DEFAULT_SECRET", "1")
os.environ.setdefault("ENV", "development")

if "fastapi_cache" not in sys.modules:
    _fc_mod = types.ModuleType("fastapi_cache")

    class _DummyFastAPICache:
        @staticmethod
        def init(*args, **kwargs):
            return None

        @staticmethod
        async def clear(*args, **kwargs):
            return None

    _fc_mod.FastAPICache = _DummyFastAPICache
    _fc_deco = types.ModuleType("fastapi_cache.decorator")

    def _dummy_cache(*args, **kwargs):
        def _wrapper(fn):
            return fn
        return _wrapper

    _fc_deco.cache = _dummy_cache
    sys.modules["fastapi_cache"] = _fc_mod
    sys.modules["fastapi_cache.decorator"] = _fc_deco

from auth import get_current_user
from database import Base, get_db
from models import (
    Dictionary,
    DictionaryType,
    User,
    UserRole,
    Vacancy,
    VacancyCandidateEvent,
    VacancyDelegation,
    VacancyHistory,
    WeeklyReport,
)
from routers.dashboards_router import router as dashboards_router
from routers.delegation_router import router as delegation_router
from routers.events_router import router as events_router
from routers.reports_router import router as reports_router
from routers.vacancies_router import router as vacancies_router
from services.candidate_event_service import resolve_event_week
from services.vacancy_snapshot_service import local_today


@pytest_asyncio.fixture
async def cross_ctx():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _register_utf8_lower(dbapi_conn, _conn_record):
        dbapi_conn.create_function("lower", 1, lambda s: s.lower() if isinstance(s, str) else s)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    SessionLocal = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with SessionLocal() as seed_db:
        users = [
            User(id=1, email="sa@test.local", hashed_password="x", full_name="Суперадмин Главный", role=UserRole.SUPERADMIN, is_active=True),
            User(id=2, email="adm@test.local", hashed_password="x", full_name="Админ Проверяющий", role=UserRole.ADMIN, is_active=True),
            User(id=3, email="rec_a@test.local", hashed_password="x", full_name="Анна Основная", role=UserRole.RECRUITER, is_active=True),
            User(id=4, email="rec_b@test.local", hashed_password="x", full_name="Борис Сорекрутер", role=UserRole.RECRUITER, is_active=True),
            User(id=5, email="rec_c@test.local", hashed_password="x", full_name="Вера Делегат", role=UserRole.RECRUITER, is_active=True),
            User(id=6, email="rec_d@test.local", hashed_password="x", full_name="Глеб Сторонний", role=UserRole.RECRUITER, is_active=True),
        ]
        seed_db.add_all(users)

        dicts = [
            Dictionary(id=1, type=DictionaryType.VACANCY_STATUS, value="Открыта", sort_order=1),
            Dictionary(id=2, type=DictionaryType.VACANCY_STATUS, value="Согласование фин условий", sort_order=2),
            Dictionary(id=3, type=DictionaryType.VACANCY_STATUS, value="Проверка СБ", sort_order=3),
            Dictionary(id=4, type=DictionaryType.VACANCY_STATUS, value="Оффер", sort_order=4),
            Dictionary(id=5, type=DictionaryType.VACANCY_STATUS, value="Подготовка документов", sort_order=5),
            Dictionary(id=6, type=DictionaryType.VACANCY_STATUS, value="Выход", sort_order=6),
            Dictionary(id=7, type=DictionaryType.VACANCY_STATUS, value="Закрыта", sort_order=7),
            Dictionary(id=8, type=DictionaryType.VACANCY_STATUS, value="Hold", sort_order=8),
            Dictionary(id=9, type=DictionaryType.VACANCY_STATUS, value="Отмена", sort_order=9),
            Dictionary(id=15, type=DictionaryType.VACANCY_STATUS, value="Преоффер", sort_order=2),
            Dictionary(id=10, type=DictionaryType.PROJECT, value="Альфа Система", sort_order=1),
            Dictionary(id=11, type=DictionaryType.PROJECT, value="Бета Платформа", sort_order=2),
            Dictionary(id=20, type=DictionaryType.BLOCK, value="ИТ Блок", sort_order=1),
            Dictionary(id=30, type=DictionaryType.SOURCE, value="HeadHunter", sort_order=1),
            Dictionary(id=40, type=DictionaryType.ADMIN_MANAGER, value="Иванов К.П.", sort_order=1),
            Dictionary(id=41, type=DictionaryType.ADMIN_MANAGER, value="Петрова М.А.", sort_order=2),
            Dictionary(id=50, type=DictionaryType.SPECIALIST_LEVEL, value="Senior", sort_order=1),
            Dictionary(id=60, type=DictionaryType.IT_ROLE, value="Backend разработчик", sort_order=1),
            Dictionary(id=61, type=DictionaryType.IT_ROLE, value="QA инженер", sort_order=2),
            Dictionary(id=70, type=DictionaryType.OFFER_REJECTION_REASON, value="Контроффер от текущего работодателя", sort_order=1),
            Dictionary(id=71, type=DictionaryType.OFFER_REJECTION_REASON, value="Не устроила заработная плата / условия", sort_order=2),
            Dictionary(id=80, type=DictionaryType.FINALIST_REJECTION_REASON, value="Не прошел проверку СБ", sort_order=1),
            Dictionary(id=81, type=DictionaryType.FINALIST_REJECTION_REASON, value="Выбрали другого кандидата", sort_order=2),
            Dictionary(id=82, type=DictionaryType.FINALIST_REJECTION_REASON, value="Отмена потребности", sort_order=3),
        ]
        seed_db.add_all(dicts)
        await seed_db.commit()

    app = FastAPI()
    app.include_router(vacancies_router, prefix="/api")
    app.include_router(reports_router, prefix="/api")
    app.include_router(delegation_router, prefix="/api")
    app.include_router(dashboards_router, prefix="/api")
    app.include_router(events_router, prefix="/api")

    async def _override_get_db():
        async with SessionLocal() as session:
            yield session

    async def _override_get_current_user(
        x_test_user_id: int = Header(1, alias="X-Test-User-Id"),
        db: AsyncSession = Depends(_override_get_db),
    ):
        u = (await db.execute(select(User).where(User.id == x_test_user_id))).scalar_one_or_none()
        if not u:
            raise HTTPException(status_code=401, detail="User not found")
        return u

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_get_current_user

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield {
            "client": client,
            "session_factory": SessionLocal,
        }

    await engine.dispose()


def _hdr(uid: int) -> dict[str, str]:
    return {"X-Test-User-Id": str(uid)}


def _extract_funnel_map(dash_json: dict) -> dict[str, int]:
    return {item["stage"]: item["value"] for item in dash_json.get("chart3_funnel", [])}


@pytest.mark.asyncio
async def test_cross_tab_numbers_and_sync_all_roles(cross_ctx):
    client: AsyncClient = cross_ctx["client"]
    sf = cross_ctx["session_factory"]
    today = local_today()
    _, cur_week, cur_year = resolve_event_week(today)

    # 1. Primary recruiter (3) creates V1 with co_recruiter (4), then delegates to rec_c (5)
    v1_res = await client.post(
        "/api/vacancies",
        headers=_hdr(3),
        json={
            "position_name": "Синхронизированный Архитектор",
            "quantity": 1,
            "status_id": 1,
            "project_id": 10,
            "block_id": 20,
            "level_id": 50,
            "it_role_id": 60,
            "admin_manager_id": 40,
            "recruiter_id": 3,
            "co_recruiter_id": 4,
            "open_date": today.isoformat(),
            "resume_at_customer": 5,
            "resume_approved": 3,
            "interviews_plan": 2,
            "interviews_fact": 2,
        },
    )
    assert v1_res.status_code == 201, v1_res.text
    v1 = v1_res.json()

    del_res = await client.post(
        f"/api/vacancies/{v1['id']}/delegations",
        headers=_hdr(1),
        json={
            "delegated_to_id": 5,
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=7)).isoformat(),
        },
    )
    assert del_res.status_code in (200, 201), del_res.text

    # 2. Create Candidate Event with sync_vacancy_card=True -> must sync Vacancy, WeeklyReport & Dashboard
    ev1_res = await client.post(
        "/api/events/candidates",
        headers=_hdr(3),
        json={
            "vacancy_id": v1["id"],
            "candidate_name": "Кандидат Альфа",
            "candidate_company": "ФинТех",
            "source_id": 30,
            "salary_gross": 320000,
            "owner_recruiter_id": 3,
            "stage": "Оффер",
            "event_date": today.isoformat(),
            "sync_vacancy_card": True,
        },
    )
    assert ev1_res.status_code == 201, ev1_res.text
    ev1 = ev1_res.json()

    # Check ALL 5 authorized roles see identical offer_made=1 across Vacancies, Reports, and Events!
    for uid in (1, 2, 3, 4, 5):
        v_list = (await client.get("/api/vacancies", headers=_hdr(uid))).json()
        v1_row = next(x for x in v_list["items"] if x["id"] == v1["id"])
        assert v1_row["offer_made"] == 1, f"uid={uid} /api/vacancies offer_made={v1_row['offer_made']}"
        assert v1_row["offer_accepted"] == 0
        assert v1_row["candidate_name"] == "Кандидат Альфа"
        assert v1_row["status"]["value"] == "Оффер"

        r_all = (
            await client.get(
                f"/api/reports/all?week_number={cur_week}&year={cur_year}",
                headers=_hdr(uid),
            )
        ).json()
        r1_row = next(x for x in r_all["items"] if x["id"] == v1["id"])
        assert r1_row["total_offer_made"] == 1, f"uid={uid} reports total_offer_made={r1_row['total_offer_made']}"
        assert r1_row["total_offer_accepted"] == 0
        assert sum(x["total_offer_made"] for x in r_all["items"]) == 1
        assert r1_row["total_resumes_sent"] == 5

        ev_list = (await client.get("/api/events/candidates", headers=_hdr(uid))).json()
        assert ev_list["summary"] == {"total": 1, "offers": 1, "accepted": 0, "rejected": 0, "in_progress": 1}

    # Unrelated recruiter (6) sees 0 everywhere
    assert (await client.get("/api/vacancies", headers=_hdr(6))).json()["total"] == 0
    assert (await client.get("/api/reports/all", headers=_hdr(6))).json()["total"] == 0
    assert (await client.get("/api/events/candidates", headers=_hdr(6))).json()["total"] == 0
    assert (await client.get("/api/events/history", headers=_hdr(6))).json()["total"] == 0

    # 3. Idempotent update of ev1 with sync_vacancy_card=True -> NO double counting!
    upd1 = await client.patch(
        f"/api/events/candidates/{ev1['id']}",
        headers=_hdr(3),
        json={"candidate_name": "Кандидат Альфа-Исправленный", "sync_vacancy_card": True},
    )
    assert upd1.status_code == 200, upd1.text
    r_after_upd = next(x for x in (await client.get("/api/vacancies", headers=_hdr(3))).json()["items"] if x["id"] == v1["id"])
    assert r_after_upd["offer_made"] == 1
    assert r_after_upd["candidate_name"] == "Кандидат Альфа-Исправленный"

    # 4. Add second candidate in same week -> Оффер принят -> counts must become 2 offers, 1 accepted
    ev2_res = await client.post(
        "/api/events/candidates",
        headers=_hdr(4),  # co-recruiter edits/creates!
        json={
            "vacancy_id": v1["id"],
            "candidate_name": "Кандидат Бета",
            "stage": "Оффер принят",
            "event_date": today.isoformat(),
            "sync_vacancy_card": True,
        },
    )
    assert ev2_res.status_code == 201, ev2_res.text
    ev2 = ev2_res.json()

    for uid in (1, 2, 3, 4, 5):
        v1_row = next(x for x in (await client.get("/api/vacancies", headers=_hdr(uid))).json()["items"] if x["id"] == v1["id"])
        r1_row = next(x for x in (await client.get("/api/reports/all", headers=_hdr(uid))).json()["items"] if x["id"] == v1["id"])
        assert v1_row["offer_made"] == 2
        assert v1_row["offer_accepted"] == 1
        assert v1_row["offer_accepted_cnt"] == 1
        assert r1_row["total_offer_made"] == 2
        assert r1_row["total_offer_accepted"] == 1

    # Dashboard consistency for admin, superadmin & recruiter (recruiter sees own scope, no Ivakhin chart)
    rec_dash = await client.get("/api/dashboards/metrics", headers=_hdr(3))
    assert rec_dash.status_code == 200
    assert rec_dash.json()["chart_ivakhin_statuses"] == []
    assert (await client.get("/api/dashboards/export/ivakhin-statuses", headers=_hdr(3))).status_code == 403
    for uid in (1, 2):
        dash_resp = await client.get("/api/dashboards/metrics", headers=_hdr(uid))
        assert dash_resp.status_code == 200
        fmap = _extract_funnel_map(dash_resp.json())
        assert fmap["Оффер сделан"] == 2, f"uid={uid} dash funnel={fmap}"
        assert fmap["Оффер принят"] == 1, f"uid={uid} dash funnel={fmap}"

    # Sorting on /api/vacancies by offer_made matches displayed value for recruiter
    sorted_vacs = (await client.get("/api/vacancies?sort_by=offer_made&sort_order=desc", headers=_hdr(3))).json()
    assert sorted_vacs["items"][0]["offer_made"] == 2

    # 5. Advance ev2 -> "Выход", then bump report offer_made 2->3 directly -> must NOT regress ev2 stage!
    await client.patch(
        f"/api/events/candidates/{ev2['id']}",
        headers=_hdr(1),
        json={"stage": "Выход", "sync_vacancy_card": True},
    )
    async with sf() as db:
        wr = (
            await db.execute(
                select(WeeklyReport).where(
                    WeeklyReport.vacancy_id == v1["id"],
                    WeeklyReport.week_number == cur_week,
                    WeeklyReport.year == cur_year,
                )
            )
        ).scalars().first()
        assert wr is not None
        wr_id = wr.id

    rep_patch = await client.patch(
        f"/api/reports/{wr_id}",
        headers=_hdr(3),
        json={"offer_made": 3},
    )
    assert rep_patch.status_code == 200, rep_patch.text

    evs_after_bump = (await client.get(f"/api/events/candidates?vacancy_id={v1['id']}", headers=_hdr(1))).json()
    ev2_after = next(x for x in evs_after_bump["items"] if x["id"] == ev2["id"])
    assert ev2_after["stage"] == "Выход", f"Unexpected stage regression: {ev2_after['stage']}"

    v1_bumped = next(x for x in (await client.get("/api/vacancies", headers=_hdr(3))).json()["items"] if x["id"] == v1["id"])
    r1_bumped = next(x for x in (await client.get("/api/reports/all", headers=_hdr(3))).json()["items"] if x["id"] == v1["id"])
    assert v1_bumped["offer_made"] == 3
    assert r1_bumped["total_offer_made"] == 3

    # Also test Reports "only_active_work=true" filter + week_number filter parity
    r_active = (
        await client.get(
            f"/api/reports/all?only_active_work=true&week_number={cur_week}&year={cur_year}",
            headers=_hdr(3),
        )
    ).json()
    assert any(x["id"] == v1["id"] and x["total_offer_made"] == 3 for x in r_active["items"])

    # 6. Admin creates V2 for rec_a (3) and adds an event -> rec_a must see non-zero metrics in BOTH Vacancies and Reports!
    v2 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(2),
            json={
                "position_name": "Админ Вакансия Для Рекрутера",
                "quantity": 1,
                "status_id": 1,
                "project_id": 11,
                "recruiter_id": 3,
                "open_date": today.isoformat(),
            },
        )
    ).json()
    await client.post(
        "/api/events/candidates",
        headers=_hdr(2),
        json={
            "vacancy_id": v2["id"],
            "candidate_name": "Сидоров Пётр",
            "stage": "Оффер",
            "event_date": today.isoformat(),
            "sync_vacancy_card": True,
        },
    )
    rec_a_vacs = (await client.get("/api/vacancies", headers=_hdr(3))).json()["items"]
    v2_for_rec_a = next(x for x in rec_a_vacs if x["id"] == v2["id"])
    assert v2_for_rec_a["offer_made"] == 1
    assert v2_for_rec_a["status"]["value"] == "Оффер"

    # Transition V2 directly from Оффер -> Закрыта with offer_accepted_cnt=1 -> event advances to Закрыта
    close_res = await client.patch(
        f"/api/vacancies/{v2['id']}",
        headers=_hdr(1),
        json={
            "status_id": 7,
            "close_date": today.isoformat(),
            "offer_accepted": 1,
            "offer_accepted_cnt": 1,
        },
    )
    assert close_res.status_code == 200, close_res.text
    v2_evs = (await client.get(f"/api/events/candidates?vacancy_id={v2['id']}", headers=_hdr(3))).json()["items"]
    assert len(v2_evs) == 1
    assert v2_evs[0]["stage"] == "Закрыта"

    # Reports XLSX export total must equal Reports API total!
    rep_all_adm = (await client.get("/api/reports/all", headers=_hdr(1))).json()
    expected_rep_offer_made = sum(x["total_offer_made"] for x in rep_all_adm["items"])
    expected_rep_offer_acc = sum(x["total_offer_accepted"] for x in rep_all_adm["items"])
    rep_xlsx = await client.get("/api/reports/all/export", headers=_hdr(1))
    assert rep_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(rep_xlsx.content))
    ws = wb.active
    headers = [ws.cell(1, col).value for col in range(1, ws.max_column + 1)]
    offer_made_col = next(i for i, h in enumerate(headers, 1) if h and "Оффер сделан" in str(h))
    offer_acc_col = next(i for i, h in enumerate(headers, 1) if h and "Оффер принят" in str(h))
    xlsx_offer_sum = sum(int(ws.cell(r, offer_made_col).value or 0) for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value not in (None, "Итого"))
    xlsx_acc_sum = sum(int(ws.cell(r, offer_acc_col).value or 0) for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value not in (None, "Итого"))
    assert xlsx_offer_sum == expected_rep_offer_made
    assert xlsx_acc_sum == expected_rep_offer_acc


@pytest.mark.asyncio
async def test_delegation_lifecycle_and_reassigned_vacancy_options(cross_ctx):
    client: AsyncClient = cross_ctx["client"]
    sf = cross_ctx["session_factory"]
    today = local_today()

    # Create V3 assigned to rec_a (3) + create historical candidate event
    v3 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "Переданная Вакансия",
                "quantity": 1,
                "status_id": 4,
                "project_id": 11,
                "recruiter_id": 3,
                "candidate_name": "Исторический Кандидат",
                "offer_made": 1,
                "open_date": today.isoformat(),
            },
        )
    ).json()

    # Unrelated recruiter (6) cannot create delegations (403); owner/admin/superadmin creates & revokes
    forbid_del = await client.post(
        f"/api/vacancies/{v3['id']}/delegations",
        headers=_hdr(6),
        json={
            "delegated_to_id": 5,
            "start_date": (today - timedelta(days=2)).isoformat(),
            "end_date": (today + timedelta(days=2)).isoformat(),
        },
    )
    assert forbid_del.status_code == 403

    del_post = await client.post(
        f"/api/vacancies/{v3['id']}/delegations",
        headers=_hdr(1),
        json={
            "delegated_to_id": 5,
            "start_date": (today - timedelta(days=2)).isoformat(),
            "end_date": (today + timedelta(days=2)).isoformat(),
        },
    )
    assert del_post.status_code in (200, 201), del_post.text
    d_active = del_post.json()
    assert any(x["vacancy_id"] == v3["id"] for x in (await client.get("/api/events/candidates", headers=_hdr(5))).json()["items"])
    # Check expired delegation in DB doesn't grant access to rec_d (6)
    async with sf() as db:
        db.add(
            VacancyDelegation(
                vacancy_id=v3["id"],
                delegated_to_id=6,
                delegated_by_id=1,
                start_date=today - timedelta(days=10),
                end_date=today - timedelta(days=1),
                is_active=True,
            )
        )
        await db.commit()
    assert (await client.get("/api/vacancies", headers=_hdr(6))).json()["total"] == 0
    assert (await client.get("/api/events/candidates", headers=_hdr(6))).json()["total"] == 0

    # Revoke active delegation -> rec_c (5) loses Vacancy scope for V3
    rev_res = await client.delete(f"/api/delegations/{d_active['id']}", headers=_hdr(1))
    assert rev_res.status_code == 204
    assert (await client.get("/api/vacancies", headers=_hdr(5))).json()["total"] == 0

    # Reassign V3 from rec_a (3) -> rec_b (4)
    re_res = await client.patch(
        f"/api/vacancies/{v3['id']}",
        headers=_hdr(1),
        json={"recruiter_id": 4},
    )
    assert re_res.status_code == 200

    # rec_a STILL sees own historical candidate event and history for V3,
    # and /api/events/options includes V3 with writable=False AND merges statuses
    opts = (await client.get("/api/events/options", headers=_hdr(3))).json()
    assert "Оффер принят" in opts["statuses"]
    assert "Отказ от оффера" in opts["statuses"]
    assert "Открыта" in opts["statuses"]

    v3_opt = next((v for v in opts["vacancies"] if v["id"] == v3["id"]), None)
    assert v3_opt is not None, "Reassigned historical vacancy missing from options filter list"
    assert v3_opt["writable"] is False
    assert any(r["id"] == 4 for r in opts["recruiters"]), "New recruiter on historical event should appear in options"

    # Creating a new event on reassigned V3 by rec_a must fail with 403
    forbid_res = await client.post(
        "/api/events/candidates",
        headers=_hdr(3),
        json={"vacancy_id": v3["id"], "candidate_name": "Нельзя", "stage": "Оффер"},
    )
    assert forbid_res.status_code == 403


@pytest.mark.asyncio
async def test_all_filters_search_timezone_and_exports_every_role(cross_ctx):
    client: AsyncClient = cross_ctx["client"]
    sf = cross_ctx["session_factory"]

    v_alpha = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "DevOps Платформа",
                "quantity": 1,
                "status_id": 1,
                "project_id": 10,
                "recruiter_id": 3,
                "open_date": "2026-12-01",
            },
        )
    ).json()
    v_beta = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "QA Инженер",
                "quantity": 1,
                "status_id": 1,
                "project_id": 11,
                "recruiter_id": 4,
                "open_date": "2026-12-01",
            },
        )
    ).json()

    seed_events = [
        {"vacancy_id": v_alpha["id"], "candidate_name": "Сергей Согласование", "stage": "Согласование фин условий", "event_date": "2026-12-02", "owner_recruiter_id": 3},
        {"vacancy_id": v_alpha["id"], "candidate_name": "Мария СБ", "stage": "Проверка СБ", "event_date": "2026-12-02", "owner_recruiter_id": 3},
        {"vacancy_id": v_alpha["id"], "candidate_name": "Олег Оффер", "stage": "Оффер", "event_date": "2026-12-03", "owner_recruiter_id": 3},
        {"vacancy_id": v_alpha["id"], "candidate_name": "Ирина Принят", "stage": "Оффер принят", "event_date": "2026-12-03", "owner_recruiter_id": 3},
        {"vacancy_id": v_beta["id"], "candidate_name": "Николай Выход", "stage": "Выход", "event_date": "2026-12-04", "owner_recruiter_id": 4},
        {"vacancy_id": v_beta["id"], "candidate_name": "Елена Отказ", "stage": "Отказ от оффера", "offer_rejection_reason": "Контроффер от текущего работодателя", "event_date": "2026-12-04", "owner_recruiter_id": 4},
        {"vacancy_id": v_beta["id"], "candidate_name": "Павел Снят", "stage": "Отказ финалисту", "offer_rejection_reason": "Зарплатные ожидания", "event_date": "2026-12-04", "owner_recruiter_id": 4},
    ]
    for ev_payload in seed_events:
        r = await client.post("/api/events/candidates", headers=_hdr(1), json={**ev_payload, "sync_vacancy_card": False})
        assert r.status_code == 201, r.text

    # 1. Verify stat-tile parity: summary counters MUST equal matching table filters!
    all_cands = (await client.get("/api/events/candidates", headers=_hdr(1))).json()
    assert all_cands["summary"] == {"total": 7, "offers": 5, "accepted": 2, "rejected": 2, "in_progress": 3}

    offers_only = (await client.get("/api/events/candidates?is_offer=true", headers=_hdr(1))).json()
    assert offers_only["total"] == all_cands["summary"]["offers"] == 5

    accepted_tile = (await client.get("/api/events/candidates?stage=Оффер принят&stage=Подготовка документов&stage=Выход", headers=_hdr(1))).json()
    assert accepted_tile["total"] == all_cands["summary"]["accepted"] == 2

    rejected_tile = (await client.get("/api/events/candidates?stage=Отказ от оффера&stage=Отказ финалисту", headers=_hdr(1))).json()
    assert rejected_tile["total"] == all_cands["summary"]["rejected"] == 2

    # 2. Mixed-case Cyrillic search, rejection_reason, project_id, owner_recruiter_id, date range
    assert (await client.get("/api/events/candidates?search=сергей", headers=_hdr(1))).json()["total"] == 1
    assert (await client.get("/api/events/candidates?search=devops", headers=_hdr(1))).json()["total"] == 4
    assert (await client.get("/api/events/candidates?search=QA Инженер", headers=_hdr(1))).json()["total"] == 3
    assert (await client.get("/api/events/candidates?rejection_reason=Контроффер", headers=_hdr(1))).json()["total"] == 1
    assert (await client.get("/api/events/candidates?project_id=10", headers=_hdr(1))).json()["total"] == 4
    assert (await client.get("/api/events/candidates?owner_recruiter_id=4", headers=_hdr(1))).json()["total"] == 3
    assert (await client.get("/api/events/candidates?date_from=2026-12-04&date_to=2026-12-04", headers=_hdr(1))).json()["total"] == 3

    # Pagination integrity
    p1 = (await client.get("/api/events/candidates?skip=0&limit=3", headers=_hdr(1))).json()
    p2 = (await client.get("/api/events/candidates?skip=3&limit=10", headers=_hdr(1))).json()
    assert p1["total"] == p2["total"] == 7
    ids1 = {x["id"] for x in p1["items"]}
    ids2 = {x["id"] for x in p2["items"]}
    assert len(ids1) == 3 and len(ids2) == 4 and ids1.isdisjoint(ids2)

    # 3. Moscow timezone midnight boundary & author search in Журнал событий + VacancyHistory + XLSX!
    async with sf() as db:
        h_before_msk_midnight = VacancyHistory(
            vacancy_id=v_alpha["id"],
            user_id=2,  # Админ Проверяющий
            action_type="UPDATE",
            changes='{"Комментарий": {"old": "—", "new": "До полуночи МСК"}}',
            vacancy_snapshot="DevOps Платформа",
            status_name_snapshot="Проверка СБ",
            project_id_snapshot=10,
            recruiter_id_snapshot=3,
            created_at=datetime(2026, 12, 3, 20, 30, 0, tzinfo=timezone.utc),  # 23:30 MSK Dec 3
        )
        h_after_msk_midnight = VacancyHistory(
            vacancy_id=v_alpha["id"],
            user_id=2,
            action_type="UPDATE",
            changes='{"Комментарий": {"old": "—", "new": "После полуночи МСК"}}',
            vacancy_snapshot="DevOps Платформа",
            status_name_snapshot="Оффер принят",
            project_id_snapshot=10,
            recruiter_id_snapshot=3,
            created_at=datetime(2026, 12, 3, 21, 30, 0, tzinfo=timezone.utc),  # 00:30 MSK Dec 4!
        )
        db.add_all([h_before_msk_midnight, h_after_msk_midnight])
        await db.commit()

    # Dec 4 MSK query MUST return the 21:30 UTC Dec 3 entry (00:30 MSK Dec 4) and exclude 20:30 UTC Dec 3 (23:30 MSK Dec 3)!
    dec4_hist = (await client.get(
        "/api/events/history?date_from=2026-12-04&date_to=2026-12-04&search=ПОЛУНОЧИ",
        headers=_hdr(3),
    )).json()
    assert dec4_hist["total"] == 1
    assert dec4_hist["items"][0]["status_name_snapshot"] == "Оффер принят"

    # Vacancy drawer /history date filter MUST also match Moscow bounds!
    v_hist_dec4 = (await client.get(
        f"/api/vacancies/{v_alpha['id']}/history?start_date=2026-12-04&end_date=2026-12-04",
        headers=_hdr(3),
    )).json()
    assert any("После полуночи МСК" in json.dumps(it.get("changes") or {}, ensure_ascii=False) for it in v_hist_dec4)
    assert not any("До полуночи МСК" in json.dumps(it.get("changes") or {}, ensure_ascii=False) for it in v_hist_dec4)

    # Status snapshot filter for candidate stages + author search + XLSX local MSK time + default #F5F5F5 styling!
    st_hist = (await client.get("/api/events/history?status_name=Оффер принят&search=Проверяющий", headers=_hdr(1))).json()
    assert any(x["status_name_snapshot"] == "Оффер принят" for x in st_hist["items"])

    xlsx_hist = await client.get("/api/events/history/export?date_from=2026-12-04&date_to=2026-12-04&status_name=Оффер принят", headers=_hdr(1))
    assert xlsx_hist.status_code == 200
    wb_h = openpyxl.load_workbook(io.BytesIO(xlsx_hist.content))
    ws_h = wb_h.active
    col1_vals = [ws_h.cell(r, 1).value for r in range(2, ws_h.max_row + 1)]
    assert "04.12.2026 00:30" in col1_vals, f"Expected MSK time 04.12.2026 00:30, got {col1_vals}"
    hdr_fill_rgb = str(ws_h.cell(1, 1).fill.start_color.rgb or "")
    assert "1D39C4" not in hdr_fill_rgb.upper()

    # Candidate XLSX export default styling
    xlsx_c = await client.get("/api/events/candidates/export?is_offer=true", headers=_hdr(1))
    assert xlsx_c.status_code == 200
    wb_c = openpyxl.load_workbook(io.BytesIO(xlsx_c.content))
    ws_c = wb_c.active
    assert ws_c.max_row == 6  # 1 header + 5 offers (incl. Согласование фин условий)


@pytest.mark.asyncio
async def test_rbac_delete_preferences_and_negative_cases(cross_ctx):
    client: AsyncClient = cross_ctx["client"]

    v = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(3),
            json={"position_name": "Права Тест", "quantity": 1, "status_id": 1, "recruiter_id": 3},
        )
    ).json()

    # Invalid stage -> 422
    bad_stage = await client.post(
        "/api/events/candidates",
        headers=_hdr(3),
        json={"vacancy_id": v["id"], "candidate_name": "Тест", "stage": "НесуществующийЭтап"},
    )
    assert bad_stage.status_code == 422

    # Unrelated recruiter cannot edit or delete
    ev = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={"vacancy_id": v["id"], "candidate_name": "Тест Право", "stage": "Оффер"},
        )
    ).json()
    assert (await client.patch(f"/api/events/candidates/{ev['id']}", headers=_hdr(6), json={"stage": "Выход"})).status_code == 403
    for uid in (6, 3, 2, 1):
        assert (await client.delete(f"/api/events/candidates/{ev['id']}", headers=_hdr(uid))).status_code in (404, 405)

    # History deletion endpoints are completely removed even for SUPERADMIN; backfill RBAC stays enforced
    hist_items = (await client.get("/api/events/history", headers=_hdr(1))).json()["items"]
    assert len(hist_items) >= 2
    hid1 = hist_items[0]["id"]

    for uid in (3, 2, 1):
        assert (await client.delete(f"/api/events/history/{hid1}", headers=_hdr(uid))).status_code in (404, 405)
        assert (await client.post("/api/events/history/bulk-delete", headers=_hdr(uid), json={"ids": [hid1]})).status_code in (404, 405)
    assert (await client.post("/api/events/backfill", headers=_hdr(3))).status_code == 403
    assert (await client.post("/api/events/backfill?dry_run=true", headers=_hdr(2))).status_code == 200

    # Preferences per-account isolation (admin=2 vs superadmin=1) + recruiter 403
    assert (await client.put("/api/events/preferences", headers=_hdr(3), json={"candidates": {}})).status_code == 403
    await client.put("/api/events/preferences", headers=_hdr(1), json={"candidates": {"showMigratedBadge": False}})
    await client.put("/api/events/preferences", headers=_hdr(2), json={"candidates": {"showMigratedBadge": True}})
    assert (await client.get("/api/events/preferences", headers=_hdr(1))).json()["candidates"]["showMigratedBadge"] is False
    assert (await client.get("/api/events/preferences", headers=_hdr(2))).json()["candidates"]["showMigratedBadge"] is True


@pytest.mark.asyncio
async def test_adding_accepted_candidate_after_rejection_preserves_accepted_stage(cross_ctx):
    """Regression test for #7979:
    Adding an accepted finalist in a week that already has a rejected candidate + saving the WeeklyReport
    must never inherit the previous candidate's rejection reason or downgrade 'Оффер принят' to 'Отказ от оффера'.
    """
    client: AsyncClient = cross_ctx["client"]
    sf = cross_ctx["session_factory"]

    vac = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "Системный аналитик",
                "quantity": 1,
                "status_id": 4,
                "recruiter_id": 3,
            },
        )
    ).json()
    vid = vac["id"]

    # 1. Candidate 1 rejected in the week
    r1 = await client.post(
        "/api/events/candidates",
        headers=_hdr(1),
        json={
            "vacancy_id": vid,
            "candidate_name": "Рочняк Алексей",
            "stage": "Отказ от оффера",
            "offer_rejection_reason": "Отказ без объяснения причин",
            "sync_vacancy_card": True,
        },
    )
    assert r1.status_code == 201, r1.text
    ev1 = r1.json()
    assert ev1["stage"] == "Отказ от оффера"
    assert ev1["offer_rejection_reason"] == "Отказ без объяснения причин"

    # Fetch the week's report and set baseline metrics (e.g. offer_made=3, offer_accepted=2)
    reps = (await client.get(f"/api/reports/vacancy/{vid}", headers=_hdr(1))).json()["items"]
    assert len(reps) == 1
    rep = reps[0]
    rep_patch_init = await client.patch(
        f"/api/reports/{rep['id']}",
        headers=_hdr(1),
        json={
            "offer_made": 3,
            "offer_accepted": 2,
            "offer_rejection_reason": "Отказ без объяснения причин",
        },
    )
    assert rep_patch_init.status_code == 200, rep_patch_init.text

    # 2. Add Candidate 2 as "Оффер принят" (even if stale offer_rejection_reason is mistakenly passed)
    r2 = await client.post(
        "/api/events/candidates",
        headers=_hdr(1),
        json={
            "vacancy_id": vid,
            "candidate_name": "Соловенчук Галина",
            "stage": "Оффер принят",
            "offer_rejection_reason": "Отказ без объяснения причин",
            "sync_vacancy_card": True,
        },
    )
    assert r2.status_code == 201, r2.text
    ev2 = r2.json()
    assert ev2["stage"] == "Оффер принят"
    assert ev2["offer_rejection_reason"] is None

    # DB WeeklyReport must preserve the earlier rejection reason while Candidate 1 is still rejected
    reps_mid = (await client.get(f"/api/reports/vacancy/{vid}", headers=_hdr(1))).json()["items"]
    assert reps_mid[0]["offer_rejection_reason"] == "Отказ без объяснения причин"

    # 3. User clicks "Сохранить" in the open Report modal (bumps offer_accepted 2 -> 3 while keeping report reason)
    rep_save = await client.patch(
        f"/api/reports/{rep['id']}",
        headers=_hdr(1),
        json={
            "offer_made": 3,
            "offer_accepted": 3,
            "offer_rejection_reason": "Отказ без объяснения причин",
        },
    )
    assert rep_save.status_code == 200, rep_save.text

    ev_list = (
        await client.get("/api/events/candidates", headers=_hdr(1), params={"vacancy_id": vid})
    ).json()
    by_name = {item["candidate_name"]: item for item in ev_list["items"]}
    assert by_name["Рочняк Алексей"]["stage"] == "Отказ от оффера"
    assert by_name["Рочняк Алексей"]["offer_rejection_reason"] == "Отказ без объяснения причин"
    assert by_name["Соловенчук Галина"]["stage"] == "Оффер принят"
    assert by_name["Соловенчук Галина"]["offer_rejection_reason"] is None

    # 4. Also verify sole-candidate stage edit (Отказ от оффера -> Оффер принят) DOES clear single-offer report reason
    vac2 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={"position_name": "Единственный кандидат", "quantity": 1, "status_id": 4, "recruiter_id": 3},
        )
    ).json()
    ev_sole = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(1),
            json={
                "vacancy_id": vac2["id"],
                "candidate_name": "Единый Кандидат",
                "stage": "Отказ от оффера",
                "offer_rejection_reason": "Низкая ЗП",
                "sync_vacancy_card": True,
            },
        )
    ).json()
    ev_sole_upd = await client.patch(
        f"/api/events/candidates/{ev_sole['id']}",
        headers=_hdr(1),
        json={"stage": "Оффер принят", "sync_vacancy_card": True},
    )
    assert ev_sole_upd.status_code == 200
    assert ev_sole_upd.json()["offer_rejection_reason"] is None
    reps2 = (await client.get(f"/api/reports/vacancy/{vac2['id']}", headers=_hdr(1))).json()["items"]
    assert reps2[0]["offer_rejection_reason"] is None

    # Double-check persisted DB rows directly
    async with sf() as check_db:
        rows = (
            await check_db.execute(
                select(VacancyCandidateEvent).where(VacancyCandidateEvent.vacancy_id == vid)
            )
        ).scalars().all()
        assert {r.candidate_name: r.stage for r in rows} == {
            "Рочняк Алексей": "Отказ от оффера",
            "Соловенчук Галина": "Оффер принят",
        }


@pytest.mark.asyncio
async def test_events_admin_manager_vacancy_code_filters_and_filtered_bulk_delete(cross_ctx):
    client: AsyncClient = cross_ctx["client"]

    v1 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "7979",
                "position_name": "Аналитик Альфа",
                "quantity": 1,
                "status_id": 4,
                "recruiter_id": 3,
                "admin_manager_id": 40,
            },
        )
    ).json()
    v2 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "8844",
                "position_name": "Разработчик Бета",
                "quantity": 1,
                "status_id": 4,
                "recruiter_id": 3,
                "admin_manager_id": 41,
            },
        )
    ).json()
    v_del = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "9999",
                "position_name": "Удаляемая Вакансия",
                "quantity": 1,
                "status_id": 1,
                "recruiter_id": 3,
                "admin_manager_id": 41,
            },
        )
    ).json()

    await client.post(
        "/api/events/candidates",
        headers=_hdr(1),
        json={
            "vacancy_id": v1["id"],
            "candidate_name": "Кандидат Семёнов",
            "stage": "Оффер принят",
            "sync_vacancy_card": True,
        },
    )
    await client.post(
        "/api/events/candidates",
        headers=_hdr(1),
        json={
            "vacancy_id": v2["id"],
            "candidate_name": "Кандидат Орлова",
            "stage": "Оффер",
            "sync_vacancy_card": True,
        },
    )
    del_resp = await client.delete(f"/api/vacancies/{v_del['id']}", headers=_hdr(1))
    assert del_resp.status_code == 204

    v1_code = v1["vacancy_id"]
    v2_code = v2["vacancy_id"]
    assert v1_code and v2_code and v1_code != v2_code

    # 1. Options include both admin_managers
    opts = (await client.get("/api/events/options", headers=_hdr(1))).json()
    assert "Иванов К.П." in opts["admin_managers"]
    assert "Петрова М.А." in opts["admin_managers"]

    # Recruiter options stay scoped
    opts_rec = (await client.get("/api/events/options", headers=_hdr(3))).json()
    assert "Иванов К.П." in opts_rec["admin_managers"]

    # 2. Candidates filter by vacancy_code (with and without '#') and admin_manager
    cand_code = (
        await client.get("/api/events/candidates", headers=_hdr(1), params={"vacancy_code": f"#{v1_code}"})
    ).json()
    assert cand_code["total"] == 1
    assert cand_code["items"][0]["candidate_name"] == "Кандидат Семёнов"

    cand_am = (
        await client.get("/api/events/candidates", headers=_hdr(1), params={"admin_manager": "Петрова М.А."})
    ).json()
    assert cand_am["total"] == 1
    assert cand_am["items"][0]["candidate_name"] == "Кандидат Орлова"

    # 3. History filter by vacancy_code & admin_manager + excel export
    hist_code = (
        await client.get("/api/events/history", headers=_hdr(1), params={"vacancy_code": v1_code})
    ).json()
    assert hist_code["total"] >= 2
    assert all(item["vacancy_code"] == v1_code for item in hist_code["items"])

    hist_am = (
        await client.get("/api/events/history", headers=_hdr(1), params={"admin_manager": "Иванов К.П."})
    ).json()
    assert hist_am["total"] == hist_code["total"]
    assert all(item["admin_manager_name"] == "Иванов К.П." for item in hist_am["items"])

    xlsx_hist = await client.get(
        "/api/events/history/export",
        headers=_hdr(1),
        params={"admin_manager": "Иванов К.П."},
    )
    assert xlsx_hist.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_hist.content))
    ws = wb.active
    hdrs = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    assert "Адм. руководитель" in hdrs

    # 4. History entries are immutable: history delete endpoints return 404/405 even for SUPERADMIN
    hist_before = (await client.get("/api/events/history", headers=_hdr(1))).json()
    del_only = (
        await client.get("/api/events/history", headers=_hdr(1), params={"action_type": ["DELETE"]})
    ).json()
    assert del_only["total"] == 1
    assert hist_before["total"] > 1

    bulk_del = await client.post(
        "/api/events/history/bulk-delete",
        headers=_hdr(1),
        json={"delete_all": True, "action_type": ["DELETE"]},
    )
    assert bulk_del.status_code in (404, 405)
    hist_after = (await client.get("/api/events/history", headers=_hdr(1))).json()
    assert hist_after["total"] == hist_before["total"]


@pytest.mark.asyncio
async def test_recruiter_and_co_recruiter_filters_strict_and_empty(cross_ctx):
    """Regression test for #7948 & 'Без указания' recruiter filter:
    - Filtering by co_recruiter_id must only expose actual primary recruiter_ids in the 'Рекрутер' facet.
    - Filtering by recruiter_id must match strictly primary recruiter_id (not co_recruiter_id).
    - Filtering by recruiter_id=0 / recruiter_name=0 ('Без указания') returns vacancies without primary recruiter
      even if co_recruiter_id is set.
    """
    client: AsyncClient = cross_ctx["client"]

    # Vacancy like #7948: primary recruiter=3 (Анна), co_recruiter=4 (Борис)
    v_7948 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={"position_name": "Вакансия 7948", "quantity": 1, "status_id": 1, "recruiter_id": 3, "co_recruiter_id": 4},
        )
    ).json()
    # Vacancy without primary recruiter, with co_recruiter=4
    v_no_rec = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={"position_name": "Без основного рекрутера", "quantity": 1, "status_id": 1, "recruiter_id": None, "co_recruiter_id": 4},
        )
    ).json()

    # 1. Vacancies filter-options with co_recruiter_id=4 -> recruiter_id facet must contain ONLY [3] + has_empty=True (NOT 4!)
    vac_opts = (
        await client.get("/api/vacancies/filter-options", headers=_hdr(1), params={"co_recruiter_id": [4]})
    ).json()
    assert [x["id"] for x in vac_opts["recruiter_id"]["items"]] == [3]
    assert vac_opts["recruiter_id"]["has_empty"] is True

    # Selecting co_recruiter_id=4 AND recruiter_id=4 must yield 0 vacancies
    vac_both_4 = (
        await client.get("/api/vacancies", headers=_hdr(1), params={"co_recruiter_id": [4], "recruiter_id": [4]})
    ).json()
    assert vac_both_4["total"] == 0

    # Selecting recruiter_id=0 ('Без указания') returns v_no_rec
    vac_empty = (
        await client.get("/api/vacancies", headers=_hdr(1), params={"recruiter_id": [0]})
    ).json()
    assert [it["id"] for it in vac_empty["items"]] == [v_no_rec["id"]]

    # Selecting recruiter_id=3 returns strictly v_7948
    vac_rec3 = (
        await client.get("/api/vacancies", headers=_hdr(1), params={"recruiter_id": [3]})
    ).json()
    assert [it["id"] for it in vac_rec3["items"]] == [v_7948["id"]]

    # 2. Same checks on Reports (/api/reports/filter-options & /api/reports/all)
    rep_opts = (
        await client.get("/api/reports/filter-options", headers=_hdr(1), params={"co_recruiter_name": [4]})
    ).json()
    assert [x["id"] for x in rep_opts["recruiter_name"]["items"]] == [3]
    assert rep_opts["recruiter_name"]["has_empty"] is True

    rep_both_4 = (
        await client.get("/api/reports/all", headers=_hdr(1), params={"co_recruiter_name": [4], "recruiter_name": [4]})
    ).json()
    assert rep_both_4["total"] == 0

    rep_empty = (
        await client.get("/api/reports/all", headers=_hdr(1), params={"recruiter_name": [0]})
    ).json()
    assert [it["vacancy_id"] for it in rep_empty["items"]] == [v_no_rec["id"]]


@pytest.mark.asyncio
async def test_events_it_role_filter_and_closed_stage_visibility(cross_ctx):
    client: AsyncClient = cross_ctx["client"]
    sf = cross_ctx["session_factory"]
    today = local_today()

    # 1. Create two vacancies with different IT roles: rec_a owns Backend (60), rec_d owns QA (61)
    v_back = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "ROLE-100",
                "position_name": "Python Tech Lead",
                "quantity": 1,
                "status_id": 4,  # Оффер
                "it_role_id": 60,  # Backend разработчик
                "project_id": 10,
                "recruiter_id": 3,
                "candidate_name": "Орлов Денис",
                "offer_made": 1,
                "open_date": today.isoformat(),
            },
        )
    ).json()

    v_qa = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "ROLE-200",
                "position_name": "Lead QA Automation",
                "quantity": 1,
                "status_id": 7,  # Закрыта directly with candidate_name and offer_accepted_cnt=0
                "it_role_id": 61,  # QA инженер
                "project_id": 11,
                "recruiter_id": 6,
                "candidate_name": "Смирнова Елена",
                "open_date": (today - timedelta(days=10)).isoformat(),
                "close_date": today.isoformat(),
            },
        )
    ).json()

    # 2. Seed a legacy closed vacancy with candidate_name & leftover rejection reason (no event yet) for backfill test
    async with sf() as db:
        legacy_closed = Vacancy(
            vacancy_id="LEG-CLOSED-1",
            position_name="Legacy Backend Dev",
            quantity=1,
            status_id=7,  # Закрыта
            it_role_id=60,
            project_id=10,
            recruiter_id=3,
            candidate_name="Захаров Олег",
            offer_rejection_reason="Старая причина прошлого кандидата",
            open_date=date(2026, 8, 1),
            close_date=date(2026, 9, 15),
        )
        db.add(legacy_closed)
        await db.commit()
        await db.refresh(legacy_closed)
        legacy_closed_id = legacy_closed.id

    # 3. Verify /api/events/options includes Закрыта in stages and RBAC-scoped it_roles
    adm_opts = (await client.get("/api/events/options", headers=_hdr(1))).json()
    assert "Закрыта" in adm_opts["stages"]
    assert {r["id"] for r in adm_opts["it_roles"]} == {60, 61}

    rec_a_opts = (await client.get("/api/events/options", headers=_hdr(3))).json()
    assert "Закрыта" in rec_a_opts["stages"]
    assert [r["id"] for r in rec_a_opts["it_roles"]] == [60]

    # 4. Verify directly closed vacancy v_qa immediately created event with stage=Закрыта and it_role_name=QA инженер
    closed_only = (
        await client.get("/api/events/candidates", headers=_hdr(1), params={"stage": ["Закрыта"]})
    ).json()
    assert closed_only["total"] == 1
    assert closed_only["items"][0]["candidate_name"] == "Смирнова Елена"
    assert closed_only["items"][0]["stage"] == "Закрыта"
    assert closed_only["items"][0]["is_offer"] is True
    assert closed_only["items"][0]["it_role_id"] == 61
    assert closed_only["items"][0]["it_role_name"] == "QA инженер"
    assert closed_only["summary"]["offers"] == 1
    assert closed_only["summary"]["accepted"] == 1

    # 5. Backfill restores legacy closed vacancy with stage=Закрыта, event_date=close_date, reason=None (idempotent)
    bf = (await client.post("/api/events/backfill?dry_run=false", headers=_hdr(1))).json()
    assert bf["candidate_events_created"] >= 1
    bf2 = (await client.post("/api/events/backfill?dry_run=false", headers=_hdr(1))).json()
    assert bf2["candidate_events_created"] == 0

    closed_after_bf = (
        await client.get("/api/events/candidates", headers=_hdr(1), params={"stage": ["Закрыта"]})
    ).json()
    assert closed_after_bf["total"] == 2
    legacy_ev = next(x for x in closed_after_bf["items"] if x["vacancy_id"] == legacy_closed_id)
    assert legacy_ev["candidate_name"] == "Захаров Олег"
    assert legacy_ev["stage"] == "Закрыта"
    assert legacy_ev["event_date"] == "2026-09-15"
    assert legacy_ev["offer_rejection_reason"] is None
    assert legacy_ev["it_role_id"] == 60
    assert legacy_ev["it_role_name"] == "Backend разработчик"

    # 6. Closing v_back transitions its existing event from Оффер -> Закрыта, and weekly report save does NOT downgrade it
    upd_close = await client.patch(
        f"/api/vacancies/{v_back['id']}",
        headers=_hdr(1),
        json={"status_id": 7, "close_date": today.isoformat()},
    )
    assert upd_close.status_code == 200
    back_evs = (
        await client.get("/api/events/candidates", headers=_hdr(3), params={"vacancy_id": v_back["id"]})
    ).json()["items"]
    assert len(back_evs) == 1
    assert back_evs[0]["stage"] == "Закрыта"

    rep_list = (await client.get(f"/api/reports/vacancy/{v_back['id']}", headers=_hdr(3))).json()
    rep_id = rep_list["items"][0]["id"]
    wr_res = await client.patch(
        f"/api/reports/{rep_id}",
        headers=_hdr(3),
        json={
            "offer_made": 1,
            "offer_accepted": 1,
        },
    )
    assert wr_res.status_code == 200, wr_res.text
    back_evs_after_wr = (
        await client.get("/api/events/candidates", headers=_hdr(3), params={"vacancy_id": v_back["id"]})
    ).json()["items"]
    assert back_evs_after_wr[0]["stage"] == "Закрыта"

    # 7. Filter by it_role_id on BOTH /events/candidates and /events/history + text search by IT role
    cand_qa = (await client.get("/api/events/candidates", headers=_hdr(1), params={"it_role_id": 61})).json()
    assert cand_qa["total"] == 1
    assert cand_qa["items"][0]["vacancy_id"] == v_qa["id"]

    cand_search_role = (await client.get("/api/events/candidates", headers=_hdr(1), params={"search": "QA инженер"})).json()
    assert cand_search_role["total"] == 1
    assert cand_search_role["items"][0]["vacancy_id"] == v_qa["id"]

    hist_qa = (await client.get("/api/events/history", headers=_hdr(1), params={"it_role_id": 61})).json()
    assert hist_qa["total"] >= 1
    assert all(h["it_role_id"] == 61 and h["it_role_name"] == "QA инженер" for h in hist_qa["items"])

    # 8. Excel exports include "ИТ роль" column and respect it_role_id & stage=Закрыта filters
    cand_xlsx = await client.get(
        "/api/events/candidates/export",
        headers=_hdr(1),
        params={"it_role_id": 61, "stage": ["Закрыта"]},
    )
    assert cand_xlsx.status_code == 200
    wb_c = openpyxl.load_workbook(io.BytesIO(cand_xlsx.content))
    ws_c = wb_c.active
    hdr_c = [ws_c.cell(1, c).value for c in range(1, ws_c.max_column + 1)]
    assert "ИТ роль" in hdr_c
    role_col_c = hdr_c.index("ИТ роль") + 1
    assert ws_c.max_row == 2
    assert ws_c.cell(2, role_col_c).value == "QA инженер"

    hist_xlsx = await client.get(
        "/api/events/history/export",
        headers=_hdr(1),
        params={"it_role_id": 61},
    )
    assert hist_xlsx.status_code == 200
    wb_h = openpyxl.load_workbook(io.BytesIO(hist_xlsx.content))
    ws_h = wb_h.active
    hdr_h = [ws_h.cell(1, c).value for c in range(1, ws_h.max_column + 1)]
    assert "ИТ роль" in hdr_h
    role_col_h = hdr_h.index("ИТ роль") + 1
    assert ws_h.max_row >= 2
    assert ws_h.cell(2, role_col_h).value == "QA инженер"


@pytest.mark.asyncio
async def test_vacancy_edit_restrictions_hold_cancel_block_candidate_sync_and_dashboards(cross_ctx):
    client: AsyncClient = cross_ctx["client"]
    today = local_today()

    # 1. Create vacancies in Открыта, Hold, Отмена, plus 2 more Открыта for candidate stage progression
    v_open = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "Open Vacancy",
                "quantity": 1,
                "status_id": 1,  # Открыта
                "project_id": 10,
                "block_id": 20,
                "recruiter_id": 3,
                "open_date": (today - timedelta(days=20)).isoformat(),
            },
        )
    ).json()

    v_sec = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "Security Check Vacancy",
                "quantity": 1,
                "status_id": 1,  # starts Открыта, candidate advances it to Проверка СБ
                "project_id": 10,
                "block_id": 20,
                "recruiter_id": 3,
                "open_date": (today - timedelta(days=20)).isoformat(),
            },
        )
    ).json()

    v_exit = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "Exit Candidate Vacancy",
                "quantity": 1,
                "status_id": 1,  # starts Открыта, candidate advances it to Выход
                "project_id": 10,
                "block_id": 20,
                "recruiter_id": 3,
                "open_date": (today - timedelta(days=20)).isoformat(),
            },
        )
    ).json()

    v_closed = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "Closed Vacancy",
                "quantity": 1,
                "status_id": 1,
                "project_id": 10,
                "block_id": 20,
                "recruiter_id": 3,
                "open_date": (today - timedelta(days=20)).isoformat(),
            },
        )
    ).json()

    v_hold = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "Hold Vacancy",
                "quantity": 1,
                "status_id": 8,  # Hold
                "project_id": 10,
                "block_id": 20,
                "recruiter_id": 3,
                "open_date": (today - timedelta(days=20)).isoformat(),
                "resume_at_customer": 1,
            },
        )
    ).json()

    v_cancel = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "position_name": "Cancel Vacancy",
                "quantity": 1,
                "status_id": 9,  # Отмена
                "project_id": 10,
                "block_id": 20,
                "recruiter_id": 3,
                "open_date": (today - timedelta(days=20)).isoformat(),
                "resume_at_customer": 1,
            },
        )
    ).json()

    # 2. Verify Hold and Отмена block report create/update AND candidate creation for all roles
    iso = today.isocalendar()
    for blocked_v in (v_hold, v_cancel):
        rep_items = (await client.get(f"/api/reports/vacancy/{blocked_v['id']}", headers=_hdr(1))).json()["items"]
        assert len(rep_items) >= 1
        existing_rep_id = rep_items[0]["id"]

        for hdr in (_hdr(1), _hdr(3)):
            r_patch = await client.patch(
                f"/api/reports/{existing_rep_id}",
                headers=hdr,
                json={"resumes_sent": 5},
            )
            assert r_patch.status_code == 403, f"Expected 403 on PATCH report for status {blocked_v['status']['value']}: {r_patch.text}"

            prev_wk = max(1, int(iso[1]) - 1)
            r_post = await client.post(
                "/api/reports",
                headers=hdr,
                json={"vacancy_id": blocked_v["id"], "week_number": prev_wk, "year": int(iso[0]), "resumes_sent": 2},
            )
            assert r_post.status_code == 403, f"Expected 403 on POST report for status {blocked_v['status']['value']}: {r_post.text}"

            c_post = await client.post(
                "/api/events/candidates",
                headers=hdr,
                json={
                    "vacancy_id": blocked_v["id"],
                    "candidate_name": "Заблокированный Кандидат",
                    "stage": "Оффер",
                    "sync_vacancy_card": True,
                },
            )
            assert c_post.status_code == 403, f"Expected 403 on POST candidate for status {blocked_v['status']['value']}: {c_post.text}"

    # 3. Sync ALL 5 candidate fields (candidate_name, recommender_name, source_id, salary_gross, city_text) + stage from /events/candidates
    ev_sec = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_sec["id"],
                "candidate_name": "Ковалёв Артём",
                "recommender_name": "Иванов Сергей",
                "source_id": 30,  # HeadHunter
                "salary_gross": 260000,
                "city_text": "Москва",
                "stage": "Проверка СБ",
                "event_date": today.isoformat(),
                "sync_vacancy_card": True,
            },
        )
    )
    assert ev_sec.status_code == 201, ev_sec.text
    ev_sec_data = ev_sec.json()
    assert ev_sec_data["recommender_name"] == "Иванов Сергей"
    assert ev_sec_data["city_text"] == "Москва"
    assert ev_sec_data["salary_gross"] == 260000
    assert ev_sec_data["source_id"] == 30

    vac_sec_after = (await client.get(f"/api/vacancies/{v_sec['id']}", headers=_hdr(3))).json()
    assert vac_sec_after["status"]["value"] == "Проверка СБ"
    assert vac_sec_after["candidate_name"] == "Ковалёв Артём"
    assert vac_sec_after["recommender_name"] == "Иванов Сергей"
    assert vac_sec_after["source_id"] == 30
    assert vac_sec_after["salary_gross"] == 260000
    assert vac_sec_after["city_text"] == "Москва"

    # Update candidate event with sync_vacancy_card=True -> updates vacancy card & clears recommender when set to None
    ev_sec_upd = await client.patch(
        f"/api/events/candidates/{ev_sec_data['id']}",
        headers=_hdr(3),
        json={
            "city_text": "Казань",
            "recommender_name": None,
            "salary_gross": 275000,
            "sync_vacancy_card": True,
        },
    )
    assert ev_sec_upd.status_code == 200, ev_sec_upd.text
    vac_sec_updated = (await client.get(f"/api/vacancies/{v_sec['id']}", headers=_hdr(3))).json()
    assert vac_sec_updated["city_text"] == "Казань"
    assert vac_sec_updated["recommender_name"] is None
    assert vac_sec_updated["salary_gross"] == 275000
    assert vac_sec_updated["status"]["value"] == "Проверка СБ"

    # Advance v_exit to Выход via candidate event, then save unrelated vacancy comment (simulating Edit Drawer save)
    ev_exit_res = await client.post(
        "/api/events/candidates",
        headers=_hdr(3),
        json={
            "vacancy_id": v_exit["id"],
            "candidate_name": "Морозова Ольга",
            "recommender_name": "Петров Пётр",
            "source_id": 30,
            "salary_gross": 340000,
            "city_text": "Санкт-Петербург",
            "stage": "Выход",
            "event_date": today.isoformat(),
            "sync_vacancy_card": True,
        },
    )
    assert ev_exit_res.status_code == 201, ev_exit_res.text

    # Editing unrelated field on v_exit must preserve candidate status Выход and all 5 synced fields
    vac_edit_res = await client.patch(
        f"/api/vacancies/{v_exit['id']}",
        headers=_hdr(3),
        json={"comment": "Комментарий обновлён"},
    )
    assert vac_edit_res.status_code == 200
    vac_exit_after = vac_edit_res.json()
    assert vac_exit_after["status"]["value"] == "Выход"
    assert vac_exit_after["candidate_name"] == "Морозова Ольга"
    assert vac_exit_after["recommender_name"] == "Петров Пётр"
    assert vac_exit_after["source_id"] == 30
    assert vac_exit_after["salary_gross"] == 340000
    assert vac_exit_after["city_text"] == "Санкт-Петербург"
    assert vac_exit_after["quantity"] == 1

    # Add candidate to v_closed with source=HeadHunter & salary=300000, then close vacancy via Edit Drawer
    assert (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_closed["id"],
                "candidate_name": "Соколов Игорь",
                "source_id": 30,
                "salary_gross": 300000,
                "city_text": "Новосибирск",
                "stage": "Выход",
                "event_date": today.isoformat(),
                "sync_vacancy_card": True,
            },
        )
    ).status_code == 201
    assert (
        await client.patch(
            f"/api/vacancies/{v_closed['id']}",
            headers=_hdr(1),
            json={"status_id": 7, "close_date": today.isoformat()},
        )
    ).status_code == 200

    # 4. Verify Dashboards (/api/dashboards/metrics): every status bucket, breakdown, recruiter load, source & salary must be exact!
    dash = (await client.get("/api/dashboards/metrics", headers=_hdr(1))).json()
    c2 = dash["chart2_open_closed"]
    assert c2["open"] == 3, f"Expected 3 open (Открыта + Проверка СБ + Выход), got {c2}"
    assert c2["closed"] == 1, f"Expected 1 closed, got {c2}"
    assert c2["hold"] == 1, f"Expected 1 hold, got {c2}"
    assert c2["cancel"] == 1, f"Expected 1 cancel, got {c2}"
    assert c2["total"] == 6

    c6 = {x["status"]: x["value"] for x in dash["chart6_statuses"]}
    assert c6 == {
        "Открыта": 1,
        "Проверка СБ": 1,
        "Выход": 1,
        "Закрыта": 1,
        "Hold": 1,
        "Отмена": 1,
    }, f"Unexpected chart6_statuses breakdown: {c6}"
    assert sum(c6.values()) == c2["total"]

    rl_tot = dash["recruiter_load_totals"]
    assert rl_tot["open"] == 1
    assert rl_tot["security_check"] == 1
    assert rl_tot["exit"] == 1
    assert rl_tot["total_open"] == 3

    # Chart 1 (closed vacancy source) reflects source_id synced from candidate modal
    c1 = {x["name"]: x["value"] for x in dash["chart1_source"]}
    assert c1 == {"HeadHunter": 1}, f"Expected HeadHunter=1 from candidate sync, got {c1}"

    # Salaries chart reflects salaries synced from candidate modal (275000, 300000, 340000 -> median 300000)
    assert dash["chart_salaries"]["count"] == 3
    assert dash["chart_salaries"]["p50"] == 300000

    # Filtering dashboards by candidate-synced status (Проверка СБ = 3) and Hold (8) works cleanly
    dash_sec = (await client.get("/api/dashboards/metrics", headers=_hdr(1), params={"status_ids": "3"})).json()
    assert dash_sec["chart2_open_closed"]["total"] == 1
    assert dash_sec["chart2_open_closed"]["open"] == 1
    assert {x["status"]: x["value"] for x in dash_sec["chart6_statuses"]} == {"Проверка СБ": 1}

    dash_hold = (await client.get("/api/dashboards/metrics", headers=_hdr(1), params={"status_ids": "8"})).json()
    assert dash_hold["chart2_open_closed"]["total"] == 1
    assert dash_hold["chart2_open_closed"]["hold"] == 1

    # 5. Reopening Hold vacancy back to Открыта immediately restores report & candidate editing!
    assert (await client.patch(f"/api/vacancies/{v_hold['id']}", headers=_hdr(1), json={"status_id": 1})).status_code == 200
    hold_rep_id = (await client.get(f"/api/reports/vacancy/{v_hold['id']}", headers=_hdr(3))).json()["items"][0]["id"]
    assert (await client.patch(f"/api/reports/{hold_rep_id}", headers=_hdr(3), json={"resumes_sent": 4})).status_code == 200
    assert (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={"vacancy_id": v_hold["id"], "candidate_name": "Возобновлённый Кандидат", "stage": "Оффер", "sync_vacancy_card": True},
        )
    ).status_code == 201

    # 6. Candidates Excel export includes Город & ФИО рекомендателя
    cand_xlsx = await client.get("/api/events/candidates/export", headers=_hdr(1), params={"vacancy_id": v_exit["id"]})
    assert cand_xlsx.status_code == 200
    wb_e = openpyxl.load_workbook(io.BytesIO(cand_xlsx.content))
    ws_e = wb_e.active
    hdr_e = [ws_e.cell(1, c).value for c in range(1, ws_e.max_column + 1)]
    assert "Город" in hdr_e and "ФИО рекомендателя" in hdr_e
    assert ws_e.cell(2, hdr_e.index("Город") + 1).value == "Санкт-Петербург"
    assert ws_e.cell(2, hdr_e.index("ФИО рекомендателя") + 1).value == "Петров Пётр"


@pytest.mark.asyncio
async def test_events_both_tabs_column_sorting_and_export(cross_ctx):
    """Comprehensive test for server-side column sorting on BOTH EventsPage tabs:
    - Tab 1 ('Финалисты и офферы'): all sortable columns asc/desc, Russian Ё/Е collation,
      NULLS LAST in both directions, pagination stability, invalid sort_by fallback, Excel export order.
    - Tab 2 ('Журнал событий'): all sortable columns asc/desc (including Russian UI action_type labels
      and changes_parsed count), NULLS LAST, filter+sort, pagination stability, Excel export order.
    """
    client: AsyncClient = cross_ctx["client"]
    SessionLocal = cross_ctx["session_factory"]

    # Create 4 distinct vacancies covering filled and null fields
    v1 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "S-101",
                "position_name": "Архитектор систем",
                "quantity": 1,
                "status_id": 1,
                "project_id": 11,      # Бета Платформа
                "it_role_id": 61,      # QA инженер
                "admin_manager_id": 41,  # Петрова М.А.
                "recruiter_id": 3,     # Анна Основная
            },
        )
    ).json()
    v2 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "S-102",
                "position_name": "Ядро платформы",
                "quantity": 1,
                "status_id": 1,
                "project_id": 10,      # Альфа Система
                "it_role_id": 60,      # Backend разработчик
                "admin_manager_id": 40,  # Иванов К.П.
                "recruiter_id": 4,     # Борис Сорекрутер
            },
        )
    ).json()
    v3 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "S-103",
                "position_name": "Ведущий аналитик",
                "quantity": 1,
                "status_id": 1,
                "block_id": 20,        # ИТ Блок (no project_id -> block fallback!)
                "it_role_id": None,
                "admin_manager_id": None,
                "recruiter_id": 5,     # Вера Делегат
            },
        )
    ).json()
    v4 = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={
                "vacancy_id": "S-104",
                "position_name": "Инженер данных",
                "quantity": 1,
                "status_id": 1,
                "project_id": None,
                "block_id": None,
                "it_role_id": None,
                "admin_manager_id": None,
                "recruiter_id": None,
            },
        )
    ).json()

    # Add 4 candidate events with varied dates, Russian Ё/Е/Я names, nulls in rejection/comment/etc.
    events_payloads = [
        {
            "vacancy_id": v1["id"],
            "candidate_name": "Яковлев Олег",
            "stage": "Проверка СБ",
            "event_date": "2026-10-15",
            "comment": "Бета комментарий",
            "owner_recruiter_id": 3,
            "sync_vacancy_card": True,
        },
        {
            "vacancy_id": v2["id"],
            "candidate_name": "Ёжиков Антон",
            "stage": "Отказ от оффера",
            "offer_rejection_reason": "Контроффер",
            "event_date": "2026-10-05",
            "comment": "Альфа комментарий",
            "owner_recruiter_id": 4,
            "sync_vacancy_card": True,
        },
        {
            "vacancy_id": v3["id"],
            "candidate_name": "Ермаков Виктор",
            "stage": "Выход",
            "event_date": "2026-10-25",
            "comment": None,
            "owner_recruiter_id": 5,
            "sync_vacancy_card": True,
        },
        {
            "vacancy_id": v4["id"],
            "candidate_name": "Алексеев Иван",
            "stage": "Отказ финалисту",
            "offer_rejection_reason": "Зарплата ниже ожиданий",
            "event_date": "2026-10-10",
            "comment": None,
            "owner_recruiter_id": None,
            "sync_vacancy_card": False,
        },
    ]
    for p in events_payloads:
        resp = await client.post("/api/events/candidates", headers=_hdr(1), json=p)
        assert resp.status_code == 201, resp.text

    # Add a weekly report (previous week) and vacancy update so history has CREATE, UPDATE, REPORT, CANDIDATE_EVENT, OFFER_REJECTION
    today = local_today()
    iso = today.isocalendar()
    rep_resp = await client.post(
        "/api/reports",
        headers=_hdr(1),
        json={
            "vacancy_id": v1["id"],
            "week_number": max(1, int(iso[1]) - 1),
            "year": int(iso[0]),
            "resumes_sent": 5,
            "candidates_agreed": 2,
            "interviews_conducted": 1,
        },
    )
    assert rep_resp.status_code == 201, rep_resp.text
    upd_resp = await client.patch(
        f"/api/vacancies/{v1['id']}",
        headers=_hdr(1),
        json={"position_name": "Архитектор систем (обн.)"},
    )
    assert upd_resp.status_code == 200

    # Spread history created_at timestamps deterministically so created_at asc/desc is strictly testable
    async with SessionLocal() as db:
        h_rows = (await db.execute(select(VacancyHistory).order_by(VacancyHistory.id.asc()))).scalars().all()
        base_dt = datetime(2026, 10, 1, 10, 0, 0, tzinfo=timezone.utc)
        for idx, h in enumerate(h_rows):
            h.created_at = base_dt + timedelta(minutes=idx * 10)
        await db.commit()

    # ---------- TAB 1: Финалисты и офферы (/api/events/candidates) ----------
    # 1. event_date asc / desc
    c_date_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "event_date", "sort_order": "asc"})).json()["items"]
    assert [x["event_date"] for x in c_date_asc] == ["2026-10-05", "2026-10-10", "2026-10-15", "2026-10-25"]

    c_date_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "event_date", "sort_order": "desc"})).json()["items"]
    assert [x["event_date"] for x in c_date_desc] == ["2026-10-25", "2026-10-15", "2026-10-10", "2026-10-05"]

    # 2. candidate_name asc / desc (Russian Ё sorts next to Е, before Ермаков and Яковлев!)
    c_name_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "candidate_name", "sort_order": "asc"})).json()["items"]
    assert [x["candidate_name"] for x in c_name_asc] == [
        "Алексеев Иван",
        "Ёжиков Антон",
        "Ермаков Виктор",
        "Яковлев Олег",
    ]
    c_name_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "candidate_name", "sort_order": "desc"})).json()["items"]
    assert [x["candidate_name"] for x in c_name_desc] == [
        "Яковлев Олег",
        "Ермаков Виктор",
        "Ёжиков Антон",
        "Алексеев Иван",
    ]

    # 3. position_name asc / desc
    c_pos_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "position_name", "sort_order": "asc"})).json()["items"]
    assert [x["position_name"] for x in c_pos_asc] == [
        "Архитектор систем",
        "Ведущий аналитик",
        "Инженер данных",
        "Ядро платформы",
    ]

    # 4. it_role_name asc & desc: NULLS LAST in BOTH directions!
    c_role_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "it_role_name", "sort_order": "asc"})).json()["items"]
    assert [x["it_role_name"] for x in c_role_asc] == ["Backend разработчик", "QA инженер", None, None]
    c_role_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "it_role_name", "sort_order": "desc"})).json()["items"]
    assert [x["it_role_name"] for x in c_role_desc] == ["QA инженер", "Backend разработчик", None, None]

    # 5. project_name asc & desc (including block fallback 'ИТ Блок' and NULLS LAST!)
    c_proj_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "project_name", "sort_order": "asc"})).json()["items"]
    assert [x["project_name"] or x["block_name"] for x in c_proj_asc] == ["Альфа Система", "Бета Платформа", "ИТ Блок", None]
    c_proj_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "project_name", "sort_order": "desc"})).json()["items"]
    assert [x["project_name"] or x["block_name"] for x in c_proj_desc] == ["ИТ Блок", "Бета Платформа", "Альфа Система", None]

    # 6. admin_manager_name asc & desc (NULLS LAST!)
    c_am_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "admin_manager_name", "sort_order": "asc"})).json()["items"]
    assert [x["admin_manager_name"] for x in c_am_asc] == ["Иванов К.П.", "Петрова М.А.", None, None]
    c_am_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "admin_manager_name", "sort_order": "desc"})).json()["items"]
    assert [x["admin_manager_name"] for x in c_am_desc] == ["Петрова М.А.", "Иванов К.П.", None, None]

    # 7. stage asc & desc
    c_stage_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "stage", "sort_order": "asc"})).json()["items"]
    assert [x["stage"] for x in c_stage_asc] == ["Выход", "Отказ от оффера", "Отказ финалисту", "Проверка СБ"]
    c_stage_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "stage", "sort_order": "desc"})).json()["items"]
    assert [x["stage"] for x in c_stage_desc] == ["Проверка СБ", "Отказ финалисту", "Отказ от оффера", "Выход"]

    # 8. offer_rejection_reason asc & desc (NULLS LAST!)
    c_rej_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "offer_rejection_reason", "sort_order": "asc"})).json()["items"]
    assert [x["offer_rejection_reason"] for x in c_rej_asc] == ["Зарплата ниже ожиданий", "Контроффер", None, None]
    c_rej_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "offer_rejection_reason", "sort_order": "desc"})).json()["items"]
    assert [x["offer_rejection_reason"] for x in c_rej_desc] == ["Контроффер", "Зарплата ниже ожиданий", None, None]

    # 9. owner_recruiter_name asc & desc (NULLS LAST!)
    c_rec_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "owner_recruiter_name", "sort_order": "asc"})).json()["items"]
    assert [x["owner_recruiter_name"] for x in c_rec_asc] == ["Анна Основная", "Борис Сорекрутер", "Вера Делегат", None]
    c_rec_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "owner_recruiter_name", "sort_order": "desc"})).json()["items"]
    assert [x["owner_recruiter_name"] for x in c_rec_desc] == ["Вера Делегат", "Борис Сорекрутер", "Анна Основная", None]

    # 10. comment asc & desc (NULLS LAST!)
    c_cmt_asc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "comment", "sort_order": "asc"})).json()["items"]
    assert [x["comment"] for x in c_cmt_asc] == ["Альфа комментарий", "Бета комментарий", None, None]
    c_cmt_desc = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "comment", "sort_order": "desc"})).json()["items"]
    assert [x["comment"] for x in c_cmt_desc] == ["Бета комментарий", "Альфа комментарий", None, None]

    # 11. Pagination consistency with sort_by
    p1 = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "candidate_name", "sort_order": "asc", "skip": 0, "limit": 2})).json()["items"]
    p2 = (await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "candidate_name", "sort_order": "asc", "skip": 2, "limit": 2})).json()["items"]
    assert [x["candidate_name"] for x in p1 + p2] == [x["candidate_name"] for x in c_name_asc]

    # 12. Invalid sort_by falls back safely without 500
    c_invalid = await client.get("/api/events/candidates", headers=_hdr(1), params={"sort_by": "nonexistent_col", "sort_order": "asc"})
    assert c_invalid.status_code == 200
    assert [x["event_date"] for x in c_invalid.json()["items"]] == ["2026-10-25", "2026-10-15", "2026-10-10", "2026-10-05"]

    # 13. Excel export preserves sort order
    cand_exp = await client.get("/api/events/candidates/export", headers=_hdr(1), params={"sort_by": "candidate_name", "sort_order": "asc"})
    assert cand_exp.status_code == 200
    wb_c = openpyxl.load_workbook(io.BytesIO(cand_exp.content))
    ws_c = wb_c.active
    c_hdrs = [ws_c.cell(1, col).value for col in range(1, ws_c.max_column + 1)]
    name_col = c_hdrs.index("ФИО кандидата") + 1
    assert [ws_c.cell(row, name_col).value for row in range(2, 6)] == [
        "Алексеев Иван",
        "Ёжиков Антон",
        "Ермаков Виктор",
        "Яковлев Олег",
    ]

    # ---------- TAB 2: Журнал событий (/api/events/history) ----------
    # 1. created_at asc & desc
    h_asc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "created_at", "sort_order": "asc"})).json()["items"]
    h_desc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "created_at", "sort_order": "desc"})).json()["items"]
    assert len(h_asc) >= 8
    assert [x["id"] for x in h_asc] == list(reversed([x["id"] for x in h_desc]))
    assert all(h_asc[i]["created_at"] <= h_asc[i + 1]["created_at"] for i in range(len(h_asc) - 1))

    # 2. action_type sorted by Russian UI label (Изменение < Кандидат / оффер < Отказ от оффера < Отчёт < Создание)
    ui_action_labels = {
        "CANDIDATE_EVENT": "Кандидат / оффер",
        "OFFER_REJECTION": "Отказ от оффера",
        "UPDATE": "Изменение",
        "REPORT": "Отчёт",
        "CREATE": "Создание",
        "DELETE": "Удаление",
        "DELEGATE": "Делегирование",
        "UNDELEGATE": "Отзыв делегирования",
    }
    h_act_asc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "action_type", "sort_order": "asc"})).json()["items"]
    labels_asc = [ui_action_labels[x["action_type"]].casefold().replace("ё", "е") for x in h_act_asc]
    assert labels_asc == sorted(labels_asc)
    h_act_desc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "action_type", "sort_order": "desc"})).json()["items"]
    labels_desc = [ui_action_labels[x["action_type"]].casefold().replace("ё", "е") for x in h_act_desc]
    assert labels_desc == sorted(labels_desc, reverse=True)

    # 3. vacancy_snapshot asc & desc
    h_vac_asc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "vacancy_snapshot", "sort_order": "asc"})).json()["items"]
    vac_vals = [x["vacancy_snapshot"].casefold().replace("ё", "е") for x in h_vac_asc if x["vacancy_snapshot"]]
    assert vac_vals == sorted(vac_vals)

    # 4. status_name_snapshot asc & desc
    h_st_asc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "status_name_snapshot", "sort_order": "asc"})).json()["items"]
    st_present = [x["status_name_snapshot"].casefold().replace("ё", "е") for x in h_st_asc if x["status_name_snapshot"]]
    assert st_present == sorted(st_present)
    # All None entries (if any) must be at the tail
    seen_none = False
    for x in h_st_asc:
        if not x["status_name_snapshot"]:
            seen_none = True
        else:
            assert not seen_none

    # 5. candidate_name_snapshot asc & desc (NULLS LAST in BOTH directions!)
    h_cand_asc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "candidate_name_snapshot", "sort_order": "asc"})).json()["items"]
    cand_present_asc = [x["candidate_name_snapshot"] for x in h_cand_asc if x["candidate_name_snapshot"]]
    cand_nulls_asc = [x["candidate_name_snapshot"] for x in h_cand_asc if not x["candidate_name_snapshot"]]
    assert len(cand_present_asc) >= 3 and len(cand_nulls_asc) >= 1
    assert [x["candidate_name_snapshot"] for x in h_cand_asc] == cand_present_asc + cand_nulls_asc
    assert [s.casefold().replace("ё", "е") for s in cand_present_asc] == sorted(s.casefold().replace("ё", "е") for s in cand_present_asc)

    h_cand_desc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "candidate_name_snapshot", "sort_order": "desc"})).json()["items"]
    cand_present_desc = [x["candidate_name_snapshot"] for x in h_cand_desc if x["candidate_name_snapshot"]]
    cand_nulls_desc = [x["candidate_name_snapshot"] for x in h_cand_desc if not x["candidate_name_snapshot"]]
    assert [x["candidate_name_snapshot"] for x in h_cand_desc] == cand_present_desc + cand_nulls_desc
    assert [s.casefold().replace("ё", "е") for s in cand_present_desc] == sorted((s.casefold().replace("ё", "е") for s in cand_present_desc), reverse=True)

    # 6. recruiter_author asc & desc (NULLS LAST in BOTH directions!)
    h_rec_asc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "recruiter_author", "sort_order": "asc"})).json()["items"]
    rec_present_asc = [x["recruiter_name_snapshot"] for x in h_rec_asc if x["recruiter_name_snapshot"]]
    rec_nulls_asc = [x["recruiter_name_snapshot"] for x in h_rec_asc if not x["recruiter_name_snapshot"]]
    assert len(rec_present_asc) >= 3 and len(rec_nulls_asc) >= 1
    assert [x["recruiter_name_snapshot"] for x in h_rec_asc] == rec_present_asc + rec_nulls_asc
    assert [s.casefold().replace("ё", "е") for s in rec_present_asc] == sorted(s.casefold().replace("ё", "е") for s in rec_present_asc)

    h_rec_desc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "recruiter_author", "sort_order": "desc"})).json()["items"]
    rec_present_desc = [x["recruiter_name_snapshot"] for x in h_rec_desc if x["recruiter_name_snapshot"]]
    rec_nulls_desc = [x["recruiter_name_snapshot"] for x in h_rec_desc if not x["recruiter_name_snapshot"]]
    assert [x["recruiter_name_snapshot"] for x in h_rec_desc] == rec_present_desc + rec_nulls_desc
    assert [s.casefold().replace("ё", "е") for s in rec_present_desc] == sorted((s.casefold().replace("ё", "е") for s in rec_present_desc), reverse=True)

    # 7. changes_parsed sorted by number of changed fields asc & desc
    h_chg_asc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "changes_parsed", "sort_order": "asc"})).json()["items"]
    chg_counts_asc = [len(x["changes_parsed"]) for x in h_chg_asc if x["changes_parsed"]]
    assert chg_counts_asc == sorted(chg_counts_asc)
    h_chg_desc = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "changes_parsed", "sort_order": "desc"})).json()["items"]
    chg_counts_desc = [len(x["changes_parsed"]) for x in h_chg_desc if x["changes_parsed"]]
    assert chg_counts_desc == sorted(chg_counts_desc, reverse=True)
    assert chg_counts_desc[0] > chg_counts_desc[-1]

    # 8. Pagination & filter+sort consistency on history
    hp1 = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "created_at", "sort_order": "asc", "skip": 0, "limit": 3})).json()["items"]
    hp2 = (await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "created_at", "sort_order": "asc", "skip": 3, "limit": 3})).json()["items"]
    assert [x["id"] for x in hp1 + hp2] == [x["id"] for x in h_asc[:6]]

    h_flt = (
        await client.get(
            "/api/events/history",
            headers=_hdr(1),
            params={"action_type": ["CANDIDATE_EVENT"], "sort_by": "candidate_name_snapshot", "sort_order": "asc"},
        )
    ).json()["items"]
    assert len(h_flt) >= 2
    assert all(x["action_type"] == "CANDIDATE_EVENT" for x in h_flt)
    flt_names = [x["candidate_name_snapshot"].casefold().replace("ё", "е") for x in h_flt]
    assert flt_names == sorted(flt_names)

    # 9. Invalid sort_by fallback on history
    h_invalid = await client.get("/api/events/history", headers=_hdr(1), params={"sort_by": "bad_col", "sort_order": "asc"})
    assert h_invalid.status_code == 200
    assert [x["id"] for x in h_invalid.json()["items"]] == [x["id"] for x in h_desc]

    # 10. History Excel export preserves sort order
    hist_exp = await client.get("/api/events/history/export", headers=_hdr(1), params={"sort_by": "created_at", "sort_order": "asc"})
    assert hist_exp.status_code == 200
    wb_h = openpyxl.load_workbook(io.BytesIO(hist_exp.content))
    ws_h = wb_h.active
    h_hdrs = [ws_h.cell(1, col).value for col in range(1, ws_h.max_column + 1)]
    dt_col = h_hdrs.index("Дата и время") + 1
    exported_dts = [ws_h.cell(row, dt_col).value for row in range(2, ws_h.max_row + 1)]
    assert len(exported_dts) == len(h_asc)
    parsed_dts = [datetime.strptime(s, "%d.%m.%Y %H:%M") for s in exported_dts]
    assert parsed_dts == sorted(parsed_dts)


@pytest.mark.asyncio
async def test_section3_report_automation_rejection_reset_comments_exit_date_and_transfer(cross_ctx):
    """End-to-end verification of Section 3 (items 3.2 - 3.9):
    - 3.2: Automated offer_made & offer_accepted without duplication, plus decrement on rejection.
    - 3.4: Rejection (Отказ от оффера / Отказ финалисту) resets vacancy to Открыта & latest-candidate is_active=False;
           active stages keep latest-candidate is_active=True for prefilled editing.
    - 3.5: Candidate comment appends to vacancy.comment, updates cleanly in-place, recruiter can still edit freely.
    - 3.6: Weekly finalists scoped strictly to added week; transferring candidate to another vacancy rolls back old
           vacancy (status/card/counts/comment) and applies to new vacancy; blocked on Hold/Отмена or no write access.
    - 3.7: sync_vacancy_card defaults to True on both create and update.
    - 3.8: exit_date ('Дата выхода') is optional, writes to vacancy.close_date, does NOT shift candidate out of
           selected report week; editing active Выход candidate to Отказ от оффера clears close_date & offer_accepted.
    - 3.9: Stage 'Отказ финалисту' in options (legacy 'Отказ / снят' normalized).
    """
    client: AsyncClient = cross_ctx["client"]
    today = local_today()
    iso = today.isocalendar()
    cur_week, cur_year = int(iso[1]), int(iso[0])
    prev_week = max(1, cur_week - 1)

    # 3.9: Check /api/events/options stages list
    opts = (await client.get("/api/events/options", headers=_hdr(1))).json()
    assert "Отказ финалисту" in opts["stages"]
    assert "Отказ / снят" not in opts["stages"]

    # Create vacancies for recruiter 3 (Анна) + a Hold vacancy + recruiter 6's vacancy
    v_main = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(3),
            json={
                "vacancy_id": "3001",
                "position_name": "Senior Python",
                "quantity": 1,
                "status_id": 1,
                "project_id": 10,
                "recruiter_id": 3,
                "comment": "Исходная заметка рекрутера",
            },
        )
    ).json()
    v_direct = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(3),
            json={"vacancy_id": "3002", "position_name": "Go Developer", "quantity": 1, "status_id": 1, "recruiter_id": 3},
        )
    ).json()
    v_target = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(3),
            json={"vacancy_id": "3003", "position_name": "Target Vacancy", "quantity": 1, "status_id": 1, "recruiter_id": 3, "comment": "Заметка целевой"},
        )
    ).json()
    v_hold = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={"vacancy_id": "3004", "position_name": "Hold Vacancy", "quantity": 1, "status_id": 8, "recruiter_id": 3},
        )
    ).json()
    v_other_rec = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(1),
            json={"vacancy_id": "3005", "position_name": "Foreign Vacancy", "quantity": 1, "status_id": 1, "recruiter_id": 6},
        )
    ).json()

    async def _get_week_report(vac_id: int, wk: int = cur_week, yr: int = cur_year):
        reps = (await client.get(f"/api/reports/vacancy/{vac_id}", headers=_hdr(1))).json()["items"]
        return next((r for r in reps if r["week_number"] == wk and r["year"] == yr), None)

    async def _get_vac_row(vac_id: int):
        items = (await client.get("/api/vacancies", headers=_hdr(1), params={"limit": 100})).json()["items"]
        return next(x for x in items if x["id"] == vac_id)

    # Initial latest-candidate is empty / inactive
    lat0 = (await client.get(f"/api/events/vacancies/{v_main['id']}/latest-candidate", headers=_hdr(3))).json()
    assert lat0 == {"event": None, "is_active": False}

    # --- 3.2 + 3.4 + 3.5 + 3.7 + 3.8 Step-by-step stage lifecycle on v_main ---
    # Step A: Add candidate on 'Проверка СБ' -> offer_made=0, offer_accepted=0, close_date=None, comment appended
    c1 = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_main["id"],
                "candidate_name": "Смирнов Алексей",
                "stage": "Проверка СБ",
                "source_id": 30,
                "salary_gross": 280000,
                "city_text": "Казань",
                "recommender_name": "Рекомендатель 1",
                "comment": "Проходит СБ",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert c1["exit_date"] is None
    assert c1["week_number"] == cur_week and c1["year"] == cur_year
    v_now = await _get_vac_row(v_main["id"])
    assert v_now["status"]["value"] == "Проверка СБ"
    assert v_now["close_date"] is None
    # Updated 3.5: candidate comment overwrites vacancy.comment (replaces previous text)
    assert v_now["comment"] == "Проходит СБ"
    assert v_now["offer_made"] == 0 and v_now["offer_accepted"] == 0 and v_now["offer_accepted_cnt"] == 0

    # latest-candidate must be active for prefilling
    lat1 = (await client.get(f"/api/events/vacancies/{v_main['id']}/latest-candidate", headers=_hdr(3))).json()
    assert lat1["is_active"] is True
    assert lat1["event"]["id"] == c1["id"]

    # Step B: Advance same candidate to 'Согласование фин условий' -> offer_made=1, offer_accepted=0
    assert (
        await client.patch(
            f"/api/events/candidates/{c1['id']}",
            headers=_hdr(3),
            json={"stage": "Согласование фин условий", "comment": "Согласуем 300к"},
        )
    ).status_code == 200
    wr = await _get_week_report(v_main["id"])
    assert wr["offer_made"] == 1 and wr["offer_accepted"] == 0
    v_now = await _get_vac_row(v_main["id"])
    assert v_now["status"]["value"] == "Согласование фин условий"
    assert v_now["offer_made"] == 1 and v_now["offer_accepted"] == 0 and v_now["offer_accepted_cnt"] == 0
    # Updated 3.5: Old candidate comment overwritten by latest comment
    assert v_now["comment"] == "Согласуем 300к"

    # Step C: Advance to 'Оффер' -> STILL offer_made=1, offer_accepted=0 (no duplication!)
    assert (await client.patch(f"/api/events/candidates/{c1['id']}", headers=_hdr(3), json={"stage": "Оффер"})).status_code == 200
    wr = await _get_week_report(v_main["id"])
    assert wr["offer_made"] == 1 and wr["offer_accepted"] == 0

    # Step D: Advance to 'Оффер принят' -> offer_made=1, offer_accepted=1
    assert (await client.patch(f"/api/events/candidates/{c1['id']}", headers=_hdr(3), json={"stage": "Оффер принят"})).status_code == 200
    wr = await _get_week_report(v_main["id"])
    assert wr["offer_made"] == 1 and wr["offer_accepted"] == 1

    # Step E: Advance to 'Подготовка документов' -> STILL offer_made=1, offer_accepted=1 (no duplication!)
    assert (await client.patch(f"/api/events/candidates/{c1['id']}", headers=_hdr(3), json={"stage": "Подготовка документов"})).status_code == 200
    wr = await _get_week_report(v_main["id"])
    assert wr["offer_made"] == 1 and wr["offer_accepted"] == 1

    # Step F: Advance to 'Выход' + set future exit_date ('Дата выхода') = 2027-01-20!
    # Must write to vacancy.close_date WITHOUT moving event out of cur_week!
    future_exit = "2027-01-20"
    upd_exit = await client.patch(
        f"/api/events/candidates/{c1['id']}",
        headers=_hdr(3),
        json={"stage": "Выход", "exit_date": future_exit},
    )
    assert upd_exit.status_code == 200
    assert upd_exit.json()["exit_date"] == future_exit
    assert upd_exit.json()["week_number"] == cur_week and upd_exit.json()["year"] == cur_year
    wr = await _get_week_report(v_main["id"])
    assert wr["offer_made"] == 1 and wr["offer_accepted"] == 1
    v_now = (await client.get(f"/api/vacancies/{v_main['id']}", headers=_hdr(3))).json()
    assert v_now["status"]["value"] == "Выход"
    assert v_now["close_date"] == future_exit

    # Saving report manual counters (PATCH without offer fields) must preserve offer_made=1, offer_accepted=1
    assert (
        await client.patch(
            f"/api/reports/{wr['id']}",
            headers=_hdr(3),
            json={"resumes_sent": 7, "candidates_agreed": 3, "interviews_conducted": 2, "interviews_planned": 1},
        )
    ).status_code == 200
    wr_after = await _get_week_report(v_main["id"])
    assert wr_after["resumes_sent"] == 7
    assert wr_after["offer_made"] == 1 and wr_after["offer_accepted"] == 1

    # 3.8 Excel export includes 'Дата выхода'
    exp_x = await client.get("/api/events/candidates/export", headers=_hdr(1), params={"vacancy_id": v_main["id"]})
    assert exp_x.status_code == 200
    wb_x = openpyxl.load_workbook(io.BytesIO(exp_x.content))
    ws_x = wb_x.active
    hdr_x = [ws_x.cell(1, col).value for col in range(1, ws_x.max_column + 1)]
    assert "Дата выхода" in hdr_x
    assert ws_x.cell(2, hdr_x.index("Дата выхода") + 1).value == "20.01.2027"

    # 3.6 Weekly finalists list shows candidate ONLY in cur_week, NOT in prev_week
    wk_cur_list = (await client.get("/api/events/candidates", headers=_hdr(3), params={"vacancy_id": v_main["id"], "week_number": cur_week, "year": cur_year})).json()["items"]
    wk_prev_list = (await client.get("/api/events/candidates", headers=_hdr(3), params={"vacancy_id": v_main["id"], "week_number": prev_week, "year": cur_year})).json()["items"]
    assert [x["id"] for x in wk_cur_list] == [c1["id"]]
    assert wk_prev_list == []

    # 3.8 #2: latest-candidate is STILL active (Выход), so recruiter can immediately switch to Отказ от оффера!
    lat_exit = (await client.get(f"/api/events/vacancies/{v_main['id']}/latest-candidate", headers=_hdr(3))).json()
    assert lat_exit["is_active"] is True and lat_exit["event"]["stage"] == "Выход"

    # Step G: Switch to 'Отказ от оффера' -> offer_accepted MUST drop 1 -> 0, offer_made stays 1,
    # vacancy resets to 'Открыта', active candidate fields & close_date cleared, latest-candidate is_active=False!
    assert (
        await client.patch(
            f"/api/events/candidates/{c1['id']}",
            headers=_hdr(3),
            json={"stage": "Отказ от оффера", "offer_rejection_reason": "Контроффер"},
        )
    ).status_code == 200
    wr = await _get_week_report(v_main["id"])
    assert wr["offer_made"] == 1 and wr["offer_accepted"] == 0
    assert wr["offer_rejection_reason"] == "Контроффер"
    v_now = await _get_vac_row(v_main["id"])
    assert v_now["status"]["value"] == "Открыта"
    assert v_now["candidate_name"] is None
    assert v_now["salary_gross"] is None
    assert v_now["city_text"] is None
    assert v_now["recommender_name"] is None
    assert v_now["source_id"] is None
    assert v_now["close_date"] is None
    assert v_now["offer_made"] == 1 and v_now["offer_accepted"] == 0 and v_now["offer_accepted_cnt"] == 0
    lat_rej = (await client.get(f"/api/events/vacancies/{v_main['id']}/latest-candidate", headers=_hdr(3))).json()
    assert lat_rej["is_active"] is False

    # Step H: Add 2nd candidate on same week jumping STRAIGHT to 'Подготовка документов' ->
    # total for week becomes offer_made=2, offer_accepted=1!
    c2 = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_main["id"],
                "candidate_name": "Кузнецов Дмитрий",
                "stage": "Подготовка документов",
                "salary_gross": 310000,
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    wr = await _get_week_report(v_main["id"])
    assert wr["offer_made"] == 2 and wr["offer_accepted"] == 1
    v_now = await _get_vac_row(v_main["id"])
    assert v_now["status"]["value"] == "Подготовка документов"
    assert v_now["candidate_name"] == "Кузнецов Дмитрий"
    assert v_now["offer_made"] == 2 and v_now["offer_accepted"] == 1 and v_now["offer_accepted_cnt"] == 1

    # --- Direct jump to 'Выход' + switch to 'Отказ финалисту' (and legacy alias 'Отказ / снят') on v_direct ---
    c_dir = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_direct["id"],
                "candidate_name": "Морозов Павел",
                "stage": "Выход",
                "exit_date": "2027-02-01",
                "comment": "Выходит 1 февраля",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    wr_d = await _get_week_report(v_direct["id"])
    assert wr_d["offer_made"] == 1 and wr_d["offer_accepted"] == 1
    assert (await client.get(f"/api/vacancies/{v_direct['id']}", headers=_hdr(3))).json()["close_date"] == "2027-02-01"

    # Switch to legacy 'Отказ / снят' -> normalized to 'Отказ финалисту':
    # sticky offer_made STAYS 1 (offer was already made!), offer_accepted drops 1 -> 0, vacancy -> 'Открыта'!
    upd_rej_fin = await client.patch(
        f"/api/events/candidates/{c_dir['id']}",
        headers=_hdr(3),
        json={"stage": "Отказ / снят", "offer_rejection_reason": "Отмена потребности"},
    )
    assert upd_rej_fin.status_code == 200
    assert upd_rej_fin.json()["stage"] == "Отказ финалисту"
    assert upd_rej_fin.json()["is_offer"] is True
    wr_d = await _get_week_report(v_direct["id"])
    assert wr_d["offer_made"] == 1 and wr_d["offer_accepted"] == 0
    # Finalist rejection reason must NOT pollute offer_rejection_reason on report or vacancy!
    assert wr_d["offer_rejection_reason"] is None
    v_d_now = await _get_vac_row(v_direct["id"])
    assert v_d_now["status"]["value"] == "Открыта"
    assert v_d_now["candidate_name"] is None and v_d_now["close_date"] is None
    assert v_d_now["offer_rejection_reason"] is None
    assert v_d_now["offer_made"] == 1 and v_d_now["offer_accepted"] == 0 and v_d_now["offer_accepted_cnt"] == 0
    assert (await client.get(f"/api/events/vacancies/{v_direct['id']}/latest-candidate", headers=_hdr(3))).json()["is_active"] is False

    # --- 3.6 Transfer candidate (c_tr) from v_direct to v_target ---
    c_tr = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_direct["id"],
                "candidate_name": "Переносимый Кандидат",
                "stage": "Выход",
                "salary_gross": 350000,
                "city_text": "Москва",
                "exit_date": "2027-03-01",
                "comment": "Ошибочно добавлен не туда",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert (await _get_week_report(v_direct["id"]))["offer_made"] == 2
    assert (await _get_week_report(v_direct["id"]))["offer_accepted"] == 1

    # Transfer to Hold vacancy -> 403
    assert (
        await client.patch(f"/api/events/candidates/{c_tr['id']}", headers=_hdr(3), json={"vacancy_id": v_hold["id"]})
    ).status_code == 403
    # Transfer to inaccessible recruiter's vacancy -> 403
    assert (
        await client.patch(f"/api/events/candidates/{c_tr['id']}", headers=_hdr(3), json={"vacancy_id": v_other_rec["id"]})
    ).status_code == 403

    # Valid transfer to v_target!
    tr_res = await client.patch(
        f"/api/events/candidates/{c_tr['id']}",
        headers=_hdr(3),
        json={"vacancy_id": v_target["id"]},
    )
    assert tr_res.status_code == 200, tr_res.text
    assert tr_res.json()["vacancy_id"] == v_target["id"]
    assert tr_res.json()["vacancy_code"] == v_target["vacancy_id"]

    # Old vacancy v_direct rolls back c_tr (c_dir's sticky offer_made=1 remains!)
    wr_old = await _get_week_report(v_direct["id"])
    assert wr_old["offer_made"] == 1 and wr_old["offer_accepted"] == 0
    v_old_now = await _get_vac_row(v_direct["id"])
    assert v_old_now["status"]["value"] == "Открыта"
    assert v_old_now["candidate_name"] is None and v_old_now["close_date"] is None
    assert v_old_now["offer_made"] == 1 and v_old_now["offer_accepted"] == 0 and v_old_now["offer_accepted_cnt"] == 0
    assert "Ошибочно добавлен не туда" not in (v_old_now["comment"] or "")

    # New vacancy v_target must receive candidate, status, close_date, overwritten comment, and offer counters!
    wr_new = await _get_week_report(v_target["id"])
    assert wr_new["offer_made"] == 1 and wr_new["offer_accepted"] == 1
    v_tgt_now = await _get_vac_row(v_target["id"])
    assert v_tgt_now["status"]["value"] == "Выход"
    assert v_tgt_now["candidate_name"] == "Переносимый Кандидат"
    assert v_tgt_now["salary_gross"] == 350000
    assert v_tgt_now["city_text"] == "Москва"
    assert v_tgt_now["close_date"] == "2027-03-01"
    assert v_tgt_now["comment"] == "Ошибочно добавлен не туда"
    assert v_tgt_now["offer_made"] == 1 and v_tgt_now["offer_accepted"] == 1 and v_tgt_now["offer_accepted_cnt"] == 1

    # 3.5 Recruiter can freely edit/delete parts of vacancy.comment
    assert (
        await client.patch(f"/api/vacancies/{v_target['id']}", headers=_hdr(3), json={"comment": "Только актуальная заметка"})
    ).status_code == 200
    assert (await client.get(f"/api/vacancies/{v_target['id']}", headers=_hdr(3))).json()["comment"] == "Только актуальная заметка"

    # Dashboards funnel & status counts remain 100% consistent!
    dash = (await client.get("/api/dashboards/metrics", headers=_hdr(1))).json()
    fmap = _extract_funnel_map(dash)
    assert fmap["Оффер сделан"] == 4  # v_main (2) + v_target (1) + v_direct (1 sticky)
    assert fmap["Оффер принят"] == 2  # v_main (1) + v_target (1) + v_direct (0)
    c6 = {x["status"]: x["value"] for x in dash["chart6_statuses"]}
    assert c6["Подготовка документов"] == 1
    assert c6["Выход"] == 1
    assert c6["Открыта"] == 2  # v_direct (rolled back) + v_other_rec
    assert c6["Hold"] == 1


@pytest.mark.asyncio
async def test_recruiter_rbac_owner_recruiter_hold_and_reassigned_vacancy(cross_ctx):
    """Verify recruiter access restrictions on candidate events:
    1. Recruiter cannot set or change owner_recruiter_id / co_recruiter_id on create or update (forced/preserved);
       Admin CAN change owner_recruiter_id.
    2. Editing a candidate event on a Hold / Отмена vacancy is blocked with HTTP 403.
    3. After a vacancy is reassigned from Recruiter A to Recruiter B, Recruiter A retains read-only visibility
       of their historical event but receives HTTP 403 on PATCH (cannot alter Recruiter B's vacancy).
    """
    client: AsyncClient = cross_ctx["client"]

    v = (
        await client.post(
            "/api/vacancies",
            headers=_hdr(3),
            json={"position_name": "RBAC Vacancy", "quantity": 1, "status_id": 1, "recruiter_id": 3},
        )
    ).json()

    # 1. Recruiter 3 tries to spoof owner_recruiter_id=4 and co_recruiter_id=6 on create -> server forces owner=3, co=None
    c_res = await client.post(
        "/api/events/candidates",
        headers=_hdr(3),
        json={
            "vacancy_id": v["id"],
            "candidate_name": "Тестовый Кандидат",
            "stage": "Оффер",
            "owner_recruiter_id": 4,
            "co_recruiter_id": 6,
        },
    )
    assert c_res.status_code == 201, c_res.text
    ev = c_res.json()
    assert ev["owner_recruiter_id"] == 3
    assert ev["co_recruiter_id"] is None

    # Recruiter 3 tries to change owner_recruiter_id=4 on PATCH -> ignored (stays 3), other fields update
    u_rec = await client.patch(
        f"/api/events/candidates/{ev['id']}",
        headers=_hdr(3),
        json={"owner_recruiter_id": 4, "co_recruiter_id": 6, "comment": "Правка рекрутера"},
    )
    assert u_rec.status_code == 200, u_rec.text
    assert u_rec.json()["owner_recruiter_id"] == 3
    assert u_rec.json()["co_recruiter_id"] is None
    assert u_rec.json()["comment"] == "Правка рекрутера"

    # Admin CAN change owner_recruiter_id
    u_adm = await client.patch(
        f"/api/events/candidates/{ev['id']}",
        headers=_hdr(2),
        json={"owner_recruiter_id": 4},
    )
    assert u_adm.status_code == 200
    assert u_adm.json()["owner_recruiter_id"] == 4
    # Restore to 3 for next assertions
    assert (await client.patch(f"/api/events/candidates/{ev['id']}", headers=_hdr(2), json={"owner_recruiter_id": 3})).status_code == 200

    # 2. Putting vacancy into Hold or Отмена blocks PATCH on existing candidate event with 403
    assert (await client.patch(f"/api/vacancies/{v['id']}", headers=_hdr(1), json={"status_id": 8})).status_code == 200
    assert (await client.patch(f"/api/events/candidates/{ev['id']}", headers=_hdr(3), json={"stage": "Выход"})).status_code == 403
    assert (await client.patch(f"/api/events/candidates/{ev['id']}", headers=_hdr(1), json={"stage": "Выход"})).status_code == 403

    assert (await client.patch(f"/api/vacancies/{v['id']}", headers=_hdr(1), json={"status_id": 9})).status_code == 200
    assert (await client.patch(f"/api/events/candidates/{ev['id']}", headers=_hdr(3), json={"stage": "Выход"})).status_code == 403

    # Reopen vacancy to Открыта (1)
    assert (await client.patch(f"/api/vacancies/{v['id']}", headers=_hdr(1), json={"status_id": 1})).status_code == 200

    # 3. Admin reassigns vacancy from Recruiter 3 -> Recruiter 4
    assert (await client.patch(f"/api/vacancies/{v['id']}", headers=_hdr(1), json={"recruiter_id": 4})).status_code == 200

    # Recruiter 3 still sees historical event in read list
    rec3_list = (await client.get("/api/events/candidates", headers=_hdr(3))).json()["items"]
    assert any(x["id"] == ev["id"] for x in rec3_list)

    # Recruiter 3 CANNOT edit event on reassigned vacancy (403!)
    assert (
        await client.patch(f"/api/events/candidates/{ev['id']}", headers=_hdr(3), json={"stage": "Выход"})
    ).status_code == 403

    # New owner Recruiter 4 CAN edit it (200!)
    assert (
        await client.patch(f"/api/events/candidates/{ev['id']}", headers=_hdr(4), json={"stage": "Выход"})
    ).status_code == 200


@pytest.mark.asyncio
async def test_preoffer_stage_order_sticky_offers_single_reason_and_finalist_rejection_chart(cross_ctx):
    """Comprehensive verification of the new confirmed product rules:
    1. Exact 10-stage order starting with 'Преоффер' + separate 'finalist_rejection_reasons' in /api/events/options.
    2. 'Преоффер' syncs vacancy.status='Преоффер', sets offer_made=1, shows in Dashboards
       (chart2_open_closed.open, chart6_statuses, recruiter_load_totals.preoffer, Excel export).
    3. Sticky offer_made:
       - Преоффер -> Проверка СБ -> Отказ финалисту keeps offer_made=1, offer_accepted=0.
       - Выход -> Отказ финалисту keeps offer_made=1, drops offer_accepted 1->0.
       - Проверка СБ (without Преоффер) -> Отказ финалисту stays offer_made=0, offer_accepted=0.
    4. Single-select rejection reason (list input collapses to single reason).
    5. Comment overwrite on vacancy (create/edit replaces old text, clear removes it).
    6. Strict Dashboard separation: chart_rejections (Отказ от оффера) vs chart_finalist_rejections
       (Отказ финалисту) with period & project filter support.
    """
    client: AsyncClient = cross_ctx["client"]

    # 1. Options order & finalist_rejection_reasons
    opts = (await client.get("/api/events/options", headers=_hdr(1))).json()
    assert opts["stages"] == [
        "Преоффер",
        "Проверка СБ",
        "Согласование фин условий",
        "Оффер",
        "Оффер принят",
        "Отказ от оффера",
        "Подготовка документов",
        "Выход",
        "Закрыта",
        "Отказ финалисту",
    ]
    assert opts["finalist_rejection_reasons"] == [
        "Не прошел проверку СБ",
        "Выбрали другого кандидата",
        "Отмена потребности",
    ]

    cur_week_info = (await client.get("/api/reports/current-week", headers=_hdr(3))).json()
    cur_week, cur_year = cur_week_info["week_number"], cur_week_info["year"]

    async def _get_vac_row(vac_id: int) -> dict:
        items = (await client.get("/api/vacancies?limit=100", headers=_hdr(1))).json()["items"]
        return next(x for x in items if x["id"] == vac_id)

    async def _get_week_report(vac_id: int) -> dict:
        reps = (await client.get(f"/api/reports/vacancy/{vac_id}", headers=_hdr(1))).json()["items"]
        return next(r for r in reps if r["week_number"] == cur_week and r["year"] == cur_year)

    # Create 4 vacancies for each scenario
    v_pre_active = (await client.post("/api/vacancies", headers=_hdr(3), json={"position_name": "Preoffer Active", "quantity": 1, "status_id": 1, "project_id": 10, "recruiter_id": 3, "comment": "Старая заметка"})).json()
    v_pre_sb_rej = (await client.post("/api/vacancies", headers=_hdr(3), json={"position_name": "Preoffer->SB->Fail", "quantity": 1, "status_id": 1, "project_id": 10, "recruiter_id": 3})).json()
    v_sb_only    = (await client.post("/api/vacancies", headers=_hdr(3), json={"position_name": "SB Only->Fail", "quantity": 1, "status_id": 1, "project_id": 11, "recruiter_id": 3})).json()
    v_offer_rej  = (await client.post("/api/vacancies", headers=_hdr(3), json={"position_name": "Offer Rejected", "quantity": 1, "status_id": 1, "project_id": 11, "recruiter_id": 3})).json()

    # 2. Scenario A: Active Преоффер + comment overwrite
    ev_pre = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_pre_active["id"],
                "candidate_name": "Антонов Антон",
                "stage": "Преоффер",
                "comment": "Озвучен преоффер 260к",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert ev_pre["stage"] == "Преоффер"
    assert ev_pre["is_offer"] is True
    v_a = await _get_vac_row(v_pre_active["id"])
    assert v_a["status"]["value"] == "Преоффер"
    assert v_a["offer_made"] == 1 and v_a["offer_accepted"] == 0
    assert v_a["comment"] == "Озвучен преоффер 260к"  # overwritten, old deleted!

    # Edit comment -> overwrites again; clear comment -> clears vacancy.comment
    assert (await client.patch(f"/api/events/candidates/{ev_pre['id']}", headers=_hdr(3), json={"comment": "Обновленный преоффер"})).status_code == 200
    assert (await _get_vac_row(v_pre_active["id"]))["comment"] == "Обновленный преоффер"
    assert (await client.patch(f"/api/events/candidates/{ev_pre['id']}", headers=_hdr(3), json={"comment": ""})).status_code == 200
    assert (await _get_vac_row(v_pre_active["id"]))["comment"] is None

    # 3. Scenario B: Преоффер -> Проверка СБ -> Отказ финалисту (sticky offer_made stays 1!)
    ev_b = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_pre_sb_rej["id"],
                "candidate_name": "Борисов Борис",
                "stage": "Преоффер",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert ev_b["is_offer"] is True
    assert (await _get_week_report(v_pre_sb_rej["id"]))["offer_made"] == 1

    # Move to Проверка СБ -> is_offer & offer_made STAY True / 1!
    upd_sb = (await client.patch(f"/api/events/candidates/{ev_b['id']}", headers=_hdr(3), json={"stage": "Проверка СБ"})).json()
    assert upd_sb["stage"] == "Проверка СБ"
    assert upd_sb["is_offer"] is True
    assert (await _get_week_report(v_pre_sb_rej["id"]))["offer_made"] == 1
    assert (await _get_vac_row(v_pre_sb_rej["id"]))["status"]["value"] == "Проверка СБ"

    # Move to Отказ финалисту (also testing single-reason normalization when list sent)
    upd_fail = (
        await client.patch(
            f"/api/events/candidates/{ev_b['id']}",
            headers=_hdr(3),
            json={
                "stage": "Отказ финалисту",
                "offer_rejection_reason": ["Не прошел проверку СБ", "Лишняя причина"],
            },
        )
    ).json()
    assert upd_fail["stage"] == "Отказ финалисту"
    assert upd_fail["is_offer"] is True
    assert upd_fail["offer_rejection_reason"] == "Не прошел проверку СБ"  # 1 candidate = 1 reason!
    wr_b = await _get_week_report(v_pre_sb_rej["id"])
    assert wr_b["offer_made"] == 1 and wr_b["offer_accepted"] == 0
    assert wr_b["offer_rejection_reason"] is None  # not offer rejection!
    v_b = await _get_vac_row(v_pre_sb_rej["id"])
    assert v_b["status"]["value"] == "Открыта"
    assert v_b["offer_made"] == 1 and v_b["offer_accepted"] == 0
    assert v_b["offer_rejection_reason"] is None

    # 4. Scenario C: Проверка СБ (NO Преоффер) -> Отказ финалисту -> offer_made MUST stay 0!
    ev_c = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_sb_only["id"],
                "candidate_name": "Васильев Василий",
                "stage": "Проверка СБ",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert ev_c["is_offer"] is False
    upd_c = (
        await client.patch(
            f"/api/events/candidates/{ev_c['id']}",
            headers=_hdr(3),
            json={"stage": "Отказ финалисту", "offer_rejection_reason": "Выбрали другого кандидата"},
        )
    ).json()
    assert upd_c["is_offer"] is False
    wr_c = await _get_week_report(v_sb_only["id"])
    assert wr_c["offer_made"] == 0 and wr_c["offer_accepted"] == 0

    # 5. Scenario D: Отказ от оффера (separate from finalist rejections!)
    ev_d = (
        await client.post(
            "/api/events/candidates",
            headers=_hdr(3),
            json={
                "vacancy_id": v_offer_rej["id"],
                "candidate_name": "Григорьев Григорий",
                "stage": "Отказ от оффера",
                "offer_rejection_reason": "Контроффер от текущего работодателя",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert ev_d["is_offer"] is True

    # 6. Dashboards verification: Преоффер on charts + recruiter_load + Excel + separated rejection charts!
    dash = (await client.get("/api/dashboards/metrics", headers=_hdr(1))).json()
    assert dash["chart2_open_closed"]["open"] == 4
    c6 = {x["status"]: x["value"] for x in dash["chart6_statuses"]}
    assert c6["Преоффер"] == 1
    assert c6["Открыта"] == 3
    assert dash["recruiter_load_totals"]["preoffer"] == 1
    assert dash["recruiter_load_totals"]["total_open"] == 4

    # Recruiter load Excel export includes 'Преоффер' column!
    xl_res = await client.get("/api/dashboards/export/recruiter-load", headers=_hdr(1))
    assert xl_res.status_code == 200
    wb_rl = openpyxl.load_workbook(io.BytesIO(xl_res.content))
    ws_rl = wb_rl.active
    rl_headers = [ws_rl.cell(2, c).value for c in range(1, ws_rl.max_column + 1)]
    assert "Преоффер" in rl_headers
    pre_col = rl_headers.index("Преоффер") + 1
    assert ws_rl.cell(3, pre_col).value == 1

    # Offer rejections chart has ONLY offer rejection, NOT finalist rejections
    offer_rej_map = {x["reason"]: x["value"] for x in dash["chart_rejections"]}
    assert offer_rej_map["Контроффер от текущего работодателя"] == 1
    assert "Не прошел проверку СБ" not in offer_rej_map
    assert "Выбрали другого кандидата" not in offer_rej_map

    # Finalist rejections chart has ALL 3 dictionary reasons with exact counts, NO offer rejection!
    fin_rej_map = {x["reason"]: x["value"] for x in dash["chart_finalist_rejections"]}
    assert fin_rej_map == {
        "Не прошел проверку СБ": 1,
        "Выбрали другого кандидата": 1,
        "Отмена потребности": 0,
    }
    assert "Контроффер от текущего работодателя" not in fin_rej_map

    # Project filter narrows chart_finalist_rejections accurately!
    dash_p10 = (await client.get("/api/dashboards/metrics?project_ids=10", headers=_hdr(1))).json()
    fin_p10 = {x["reason"]: x["value"] for x in dash_p10["chart_finalist_rejections"]}
    assert fin_p10 == {
        "Не прошел проверку СБ": 1,
        "Выбрали другого кандидата": 0,
        "Отмена потребности": 0,
    }

    # Period filter excludes events outside the range!
    dash_old = (await client.get("/api/dashboards/metrics?start_date=2020-01-01&end_date=2020-01-31", headers=_hdr(1))).json()
    fin_old = {x["reason"]: x["value"] for x in dash_old["chart_finalist_rejections"]}
    assert all(v == 0 for v in fin_old.values())
