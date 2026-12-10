import io
import json
import os
import sqlite3
import sys
import tempfile
import types
from datetime import date, datetime, timedelta, timezone

import openpyxl
import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI, Header, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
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

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from auth import get_current_user
from database import Base, get_db
from models import (
    Dictionary,
    DictionaryType,
    User,
    UserRole,
    Vacancy,
    VacancyCandidateEvent,
    VacancyHistory,
)
from routers.delegation_router import router as delegation_router
from routers.events_router import router as events_router
from routers.reports_router import router as reports_router
from routers.vacancies_router import router as vacancies_router


@pytest_asyncio.fixture
async def test_ctx():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    SessionLocal = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with SessionLocal() as seed_db:
        superadmin = User(
            id=1,
            email="superadmin@test.local",
            hashed_password="x",
            full_name="Суперадмин Тест",
            role=UserRole.SUPERADMIN,
            is_active=True,
        )
        admin = User(
            id=2,
            email="admin@test.local",
            hashed_password="x",
            full_name="Админ Тест",
            role=UserRole.ADMIN,
            is_active=True,
        )
        rec_a = User(
            id=3,
            email="rec_a@test.local",
            hashed_password="x",
            full_name="Анна Рекрутер",
            role=UserRole.RECRUITER,
            is_active=True,
        )
        rec_b = User(
            id=4,
            email="rec_b@test.local",
            hashed_password="x",
            full_name="Борис Сорекрутер",
            role=UserRole.RECRUITER,
            is_active=True,
        )
        rec_c = User(
            id=5,
            email="rec_c@test.local",
            hashed_password="x",
            full_name="Вера Посторонняя",
            role=UserRole.RECRUITER,
            is_active=True,
        )
        seed_db.add_all([superadmin, admin, rec_a, rec_b, rec_c])

        dicts = [
            Dictionary(id=1, type=DictionaryType.VACANCY_STATUS, value="Открыта", sort_order=1),
            Dictionary(id=2, type=DictionaryType.VACANCY_STATUS, value="Согласование фин условий", sort_order=2),
            Dictionary(id=3, type=DictionaryType.VACANCY_STATUS, value="Проверка СБ", sort_order=3),
            Dictionary(id=4, type=DictionaryType.VACANCY_STATUS, value="Оффер", sort_order=4),
            Dictionary(id=5, type=DictionaryType.VACANCY_STATUS, value="Подготовка документов", sort_order=5),
            Dictionary(id=6, type=DictionaryType.VACANCY_STATUS, value="Выход", sort_order=6),
            Dictionary(id=7, type=DictionaryType.VACANCY_STATUS, value="Закрыта", sort_order=7),
            Dictionary(id=10, type=DictionaryType.PROJECT, value="Альфа Платформа", sort_order=1),
            Dictionary(id=11, type=DictionaryType.PROJECT, value="Бета Банкинг", sort_order=2),
            Dictionary(id=20, type=DictionaryType.BLOCK, value="ИТ Разработка", sort_order=1),
            Dictionary(id=30, type=DictionaryType.SOURCE, value="HeadHunter", sort_order=1),
            Dictionary(id=40, type=DictionaryType.ADMIN_MANAGER, value="Смирнов К.А.", sort_order=1),
        ]
        seed_db.add_all(dicts)
        await seed_db.commit()

    app = FastAPI()
    app.include_router(vacancies_router, prefix="/api")
    app.include_router(reports_router, prefix="/api")
    app.include_router(delegation_router, prefix="/api")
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


def test_alembic_0017_migration_roundtrip():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_path = tf.name
    old_db_url = os.environ.get("DATABASE_URL")
    try:
        conn = sqlite3.connect(db_path)
        conn.executescript("""
            CREATE TABLE users (id INTEGER PRIMARY KEY);
            CREATE TABLE vacancies (id INTEGER PRIMARY KEY);
            CREATE TABLE vacancy_history (
                id INTEGER PRIMARY KEY,
                vacancy_id INTEGER,
                user_id INTEGER,
                action_type VARCHAR(20) NOT NULL,
                changes TEXT,
                vacancy_snapshot VARCHAR(500),
                created_at DATETIME NOT NULL
            );
            CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);
            INSERT INTO alembic_version (version_num) VALUES ('0016_add_recommender_name');
        """)
        conn.close()

        os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
        cfg = AlembicConfig(os.path.join(BACKEND_DIR, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))

        alembic_command.upgrade(cfg, "head")
        conn = sqlite3.connect(db_path)
        vh_cols = {row[1] for row in conn.execute("PRAGMA table_info(vacancy_history)").fetchall()}
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {
            "context_snapshot",
            "candidate_name_snapshot",
            "recruiter_id_snapshot",
            "status_name_snapshot",
            "project_id_snapshot",
        }.issubset(vh_cols)
        assert "vacancy_candidate_events" in tables
        vce_cols = {row[1] for row in conn.execute("PRAGMA table_info(vacancy_candidate_events)").fetchall()}
        assert {"recommender_name", "city_text", "exit_date"}.issubset(vce_cols)
        conn.close()

        alembic_command.downgrade(cfg, "0016_add_recommender_name")
        conn = sqlite3.connect(db_path)
        tables_after = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        vh_cols_after = {row[1] for row in conn.execute("PRAGMA table_info(vacancy_history)").fetchall()}
        assert "vacancy_candidate_events" not in tables_after
        assert "context_snapshot" not in vh_cols_after
        conn.close()

        alembic_command.upgrade(cfg, "head")
    finally:
        if old_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_db_url
        if os.path.exists(db_path):
            os.remove(db_path)


def test_alembic_0020_migration_roundtrip():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_path = tf.name
    old_db_url = os.environ.get("DATABASE_URL")
    try:
        conn = sqlite3.connect(db_path)
        conn.executescript("""
            CREATE TABLE users (id INTEGER PRIMARY KEY);
            CREATE TABLE dictionaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type VARCHAR(64) NOT NULL,
                value VARCHAR(255) NOT NULL,
                description TEXT,
                sort_order INTEGER DEFAULT 0,
                is_active BOOLEAN DEFAULT 1,
                created_at DATETIME,
                updated_at DATETIME
            );
            INSERT INTO dictionaries (type, value, sort_order, is_active) VALUES ('VACANCY_STATUS', 'Открыта', 1, 1);
            CREATE TABLE vacancies (id INTEGER PRIMARY KEY, status_id INTEGER);
            CREATE TABLE vacancy_history (
                id INTEGER PRIMARY KEY,
                vacancy_id INTEGER,
                user_id INTEGER,
                action_type VARCHAR(20) NOT NULL,
                changes TEXT,
                vacancy_snapshot VARCHAR(500),
                created_at DATETIME NOT NULL
            );
            CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);
            INSERT INTO alembic_version (version_num) VALUES ('0016_add_recommender_name');
        """)
        conn.close()

        os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
        cfg = AlembicConfig(os.path.join(BACKEND_DIR, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))

        alembic_command.upgrade(cfg, "head")
        conn = sqlite3.connect(db_path)
        statuses = {
            row[0]
            for row in conn.execute(
                "SELECT value FROM dictionaries WHERE type = 'VACANCY_STATUS'"
            ).fetchall()
        }
        fin_reasons = [
            row[0]
            for row in conn.execute(
                "SELECT value FROM dictionaries WHERE type = 'FINALIST_REJECTION_REASON' ORDER BY sort_order"
            ).fetchall()
        ]
        assert "Преоффер" in statuses
        assert fin_reasons == [
            "Не прошел проверку СБ",
            "Выбрали другого кандидата",
            "Отмена потребности",
        ]
        conn.close()

        alembic_command.downgrade(cfg, "0019_cand_exit_date_stage")
        conn = sqlite3.connect(db_path)
        statuses_down = {
            row[0]
            for row in conn.execute(
                "SELECT value FROM dictionaries WHERE type = 'VACANCY_STATUS'"
            ).fetchall()
        }
        fin_down = conn.execute(
            "SELECT value FROM dictionaries WHERE type = 'FINALIST_REJECTION_REASON'"
        ).fetchall()
        assert "Преоффер" not in statuses_down
        assert fin_down == []
        conn.close()

        alembic_command.upgrade(cfg, "head")
        conn = sqlite3.connect(db_path)
        assert conn.execute(
            "SELECT COUNT(*) FROM dictionaries WHERE type = 'FINALIST_REJECTION_REASON'"
        ).fetchone()[0] == 3
        conn.close()
    finally:
        if old_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_db_url
        if os.path.exists(db_path):
            os.remove(db_path)


@pytest.mark.asyncio
async def test_multiple_offers_same_vacancy_and_week_preserved(test_ctx):
    client: AsyncClient = test_ctx["client"]
    h_rec_a = {"X-Test-User-Id": "3"}
    h_rec_b = {"X-Test-User-Id": "4"}

    # 1. Recruiter A creates a vacancy in Открыта
    res = await client.post(
        "/api/vacancies",
        headers=h_rec_a,
        json={
            "vacancy_id": "VAC-101",
            "position_name": "Backend Python Developer",
            "status_id": 1,
            "project_id": 10,
            "block_id": 20,
            "admin_manager_id": 40,
            "recruiter_id": 3,
            "co_recruiter_id": 4,
            "open_date": date.today().isoformat(),
        },
    )
    assert res.status_code == 201, res.text
    vac_id = res.json()["id"]

    # 2. Recruiter A puts Иванов Иван in Оффер
    res = await client.patch(
        f"/api/vacancies/{vac_id}",
        headers=h_rec_a,
        json={
            "status_id": 4,
            "candidate_name": "Иванов Иван",
            "candidate_company": "ТехКорп",
            "source_id": 30,
            "salary_gross": 280000,
            "offer_made": 1,
        },
    )
    assert res.status_code == 200, res.text

    ev_res = await client.get("/api/events/candidates", headers=h_rec_a, params={"vacancy_id": vac_id})
    assert ev_res.status_code == 200
    items = ev_res.json()["items"]
    assert len(items) == 1
    assert items[0]["candidate_name"] == "Иванов Иван"
    assert items[0]["stage"] == "Оффер"
    assert items[0]["is_offer"] is True
    assert items[0]["owner_recruiter_id"] == 3

    # 3. Иванов Иван declines offer -> updating vacancy updates SAME candidate event (no duplicate)
    res = await client.patch(
        f"/api/vacancies/{vac_id}",
        headers=h_rec_a,
        json={
            "status_id": 1,
            "offer_rejection_reason": "Контроффер, Низкая ЗП",
        },
    )
    assert res.status_code == 200
    items = (await client.get("/api/events/candidates", headers=h_rec_a, params={"vacancy_id": vac_id})).json()["items"]
    assert len(items) == 1
    assert items[0]["candidate_name"] == "Иванов Иван"
    assert items[0]["stage"] == "Отказ от оффера"
    assert items[0]["offer_rejection_reason"] == "Контроффер, Низкая ЗП"

    # 4. Same week: new candidate Петров Пётр reaches Оффер via vacancy card -> NEW row, Иванов stays preserved!
    res = await client.patch(
        f"/api/vacancies/{vac_id}",
        headers=h_rec_a,
        json={
            "status_id": 4,
            "candidate_name": "Петров Пётр",
            "offer_rejection_reason": "",
            "offer_made": 2,
        },
    )
    assert res.status_code == 200
    items = (await client.get("/api/events/candidates", headers=h_rec_a, params={"vacancy_id": vac_id})).json()["items"]
    assert len(items) == 2
    by_name = {x["candidate_name"]: x for x in items}
    assert by_name["Иванов Иван"]["stage"] == "Отказ от оффера"
    assert by_name["Иванов Иван"]["offer_rejection_reason"] == "Контроффер, Низкая ЗП"
    assert by_name["Петров Пётр"]["stage"] == "Оффер"

    # 5. Co-recruiter B records Сидоров Сергей via /api/events/candidates (accepted + synced to card)
    res = await client.post(
        "/api/events/candidates",
        headers=h_rec_b,
        json={
            "vacancy_id": vac_id,
            "candidate_name": "Сидоров Сергей",
            "stage": "Выход",
            "salary_gross": 310000,
            "sync_vacancy_card": True,
        },
    )
    assert res.status_code == 201, res.text
    ev3 = res.json()
    assert ev3["owner_recruiter_id"] == 4
    assert ev3["stage"] == "Выход"
    assert ev3["is_offer"] is True

    ev_list = (await client.get("/api/events/candidates", headers=h_rec_a, params={"vacancy_id": vac_id})).json()
    assert ev_list["total"] == 3
    assert ev_list["summary"]["offers"] == 3
    assert ev_list["summary"]["accepted"] == 1
    assert ev_list["summary"]["rejected"] == 1
    assert ev_list["summary"]["in_progress"] == 1

    # Verify vacancy card updated cleanly to Сидоров Сергей + status Выход
    vac_get = await client.get(f"/api/vacancies/{vac_id}", headers=h_rec_b)
    assert vac_get.status_code == 200
    assert vac_get.json()["candidate_name"] == "Сидоров Сергей"
    assert vac_get.json()["status"]["value"] == "Выход"

    # 6. Updating ONLY candidate_name on an event must log ONLY "Кандидат" diff (not unchanged Stage/Week/Owner)
    upd_only_name = await client.patch(
        f"/api/events/candidates/{ev3['id']}",
        headers=h_rec_b,
        json={"candidate_name": "Сидоров Сергей Обновлён"},
    )
    assert upd_only_name.status_code == 200, upd_only_name.text
    hist_ev = (
        await client.get(
            "/api/events/history",
            headers=h_rec_b,
            params={"vacancy_id": vac_id, "action_type": "CANDIDATE_EVENT"},
        )
    ).json()["items"]
    latest_cand_hist = hist_ev[0]
    assert latest_cand_hist["changes_parsed"] == {
        "Кандидат": {"old": "Сидоров Сергей", "new": "Сидоров Сергей Обновлён"},
    }
    assert latest_cand_hist["candidate_name_snapshot"] == "Сидоров Сергей Обновлён"
    assert latest_cand_hist["status_name_snapshot"] == "Выход"


@pytest.mark.asyncio
async def test_rbac_recruiter_vs_admin_and_delegation(test_ctx):
    client: AsyncClient = test_ctx["client"]
    h_admin = {"X-Test-User-Id": "2"}
    h_super = {"X-Test-User-Id": "1"}
    h_rec_a = {"X-Test-User-Id": "3"}
    h_rec_c = {"X-Test-User-Id": "5"}

    # Vacancy 1 belongs to Recruiter A
    v1 = (
        await client.post(
            "/api/vacancies",
            headers=h_rec_a,
            json={"vacancy_id": "VAC-A1", "position_name": "QA Lead", "status_id": 4, "project_id": 10, "recruiter_id": 3, "candidate_name": "Орлова Анна"},
        )
    ).json()
    # Vacancy 2 belongs to Recruiter C
    v2 = (
        await client.post(
            "/api/vacancies",
            headers=h_rec_c,
            json={"vacancy_id": "VAC-C2", "position_name": "DevOps Engineer", "status_id": 4, "project_id": 11, "recruiter_id": 5, "candidate_name": "Громов Олег"},
        )
    ).json()

    # Admin & Superadmin see both events
    admin_events = (await client.get("/api/events/candidates", headers=h_admin)).json()
    super_events = (await client.get("/api/events/candidates", headers=h_super)).json()
    assert admin_events["total"] == 2
    assert super_events["total"] == 2

    # Recruiter C sees ONLY Громов Олег and gets 403 trying to edit/create on Vacancy 1
    c_events = (await client.get("/api/events/candidates", headers=h_rec_c)).json()
    assert c_events["total"] == 1
    assert c_events["items"][0]["candidate_name"] == "Громов Олег"

    a_ev_id = [e["id"] for e in admin_events["items"] if e["vacancy_id"] == v1["id"]][0]
    assert (
        await client.patch(f"/api/events/candidates/{a_ev_id}", headers=h_rec_c, json={"comment": "hack"})
    ).status_code == 403
    assert (
        await client.post(
            "/api/events/candidates",
            headers=h_rec_c,
            json={"vacancy_id": v1["id"], "candidate_name": "Чужой", "stage": "Оффер"},
        )
    ).status_code == 403

    # Recruiter A delegates Vacancy 1 to Recruiter C
    del_res = await client.post(
        f"/api/vacancies/{v1['id']}/delegations",
        headers=h_rec_a,
        json={
            "delegated_to_id": 5,
            "start_date": date.today().isoformat(),
            "end_date": (date.today() + timedelta(days=5)).isoformat(),
        },
    )
    assert del_res.status_code == 200, del_res.text

    # Now Recruiter C sees both events + delegated vacancy history!
    c_events_after = (await client.get("/api/events/candidates", headers=h_rec_c)).json()
    assert c_events_after["total"] == 2
    assert (await client.get(f"/api/vacancies/{v1['id']}/history", headers=h_rec_c)).status_code == 200

    # Recruiter cannot call backfill
    assert (await client.post("/api/events/backfill?dry_run=true", headers=h_rec_a)).status_code == 403


@pytest.mark.asyncio
async def test_global_history_search_snapshots_reports_and_xlsx_export(test_ctx):
    client: AsyncClient = test_ctx["client"]
    h_admin = {"X-Test-User-Id": "2"}
    h_rec_a = {"X-Test-User-Id": "3"}

    iso = date.today().isocalendar()
    v1 = (
        await client.post(
            "/api/vacancies",
            headers=h_rec_a,
            json={"vacancy_id": "VAC-H1", "position_name": "Frontend React Dev", "status_id": 2, "project_id": 10, "recruiter_id": 3, "candidate_name": "Мельникова Дарья"},
        )
    ).json()

    # Update auto-created current week weekly report with offer_rejection_reason
    rep_list = await client.get(
        f"/api/reports/vacancy/{v1['id']}",
        headers=h_rec_a,
    )
    assert rep_list.status_code == 200, rep_list.text
    rep_id = rep_list.json()["items"][0]["id"]
    rep_res = await client.patch(
        f"/api/reports/{rep_id}",
        headers=h_rec_a,
        json={
            "resumes_sent": 3,
            "candidates_agreed": 2,
            "interviews_planned": 2,
            "interviews_conducted": 1,
            "offer_made": 1,
            "offer_accepted": 0,
            "offer_rejection_reason": "Выбрал другое предложение",
            "comment": "Кандидат ушел в финтех",
        },
    )
    assert rep_res.status_code == 200, rep_res.text

    # Verify /api/events/options works cleanly
    opt_res = await client.get("/api/events/options", headers=h_rec_a)
    assert opt_res.status_code == 200
    assert "Оффер" in opt_res.json()["stages"]
    assert any(v["id"] == v1["id"] for v in opt_res.json()["vacancies"])

    # Verify global history search finds Мельникова Дарья + OFFER_REJECTION
    hist_res = await client.get(
        "/api/events/history",
        headers=h_rec_a,
        params={"search": "мельникова", "action_type": "OFFER_REJECTION"},
    )
    assert hist_res.status_code == 200, hist_res.text
    hist_items = hist_res.json()["items"]
    assert len(hist_items) >= 1
    assert hist_items[0]["candidate_name_snapshot"] == "Мельникова Дарья"
    assert hist_items[0]["status_name_snapshot"] == "Отказ от оффера"
    assert hist_items[0]["context_snapshot"]["vacancy_code"] == v1["vacancy_id"]

    # Excel export checks (candidates + history)
    xlsx_cand = await client.get("/api/events/candidates/export", headers=h_admin)
    assert xlsx_cand.status_code == 200
    assert "spreadsheetml" in xlsx_cand.headers["content-type"]
    wb_cand = openpyxl.load_workbook(io.BytesIO(xlsx_cand.content))
    ws_cand = wb_cand.active
    assert ws_cand.max_row >= 2
    headers_cand = [ws_cand.cell(1, c).value for c in range(1, ws_cand.max_column + 1)]
    assert "ФИО кандидата" in headers_cand
    assert "Причина отказа" in headers_cand
    assert str(ws_cand.cell(1, 1).fill.fgColor.rgb).endswith("F5F5F5")
    assert ws_cand.cell(2, 1).fill.fill_type is None

    xlsx_hist = await client.get("/api/events/history/export", headers=h_admin)
    assert xlsx_hist.status_code == 200
    wb_hist = openpyxl.load_workbook(io.BytesIO(xlsx_hist.content))
    ws_hist = wb_hist.active
    assert ws_hist.max_row >= 2
    headers_hist = [ws_hist.cell(1, c).value for c in range(1, ws_hist.max_column + 1)]
    assert "Кандидат (на момент события)" in headers_hist
    assert str(ws_hist.cell(1, 1).fill.fgColor.rgb).endswith("F5F5F5")
    assert ws_hist.cell(2, 1).fill.fill_type is None

    # Deleting vacancy preserves candidate events & snapshots in history
    del_vac = await client.delete(f"/api/vacancies/{v1['id']}", headers=h_rec_a)
    assert del_vac.status_code == 204
    cand_after_del = (await client.get("/api/events/candidates", headers=h_rec_a)).json()
    assert any(c["candidate_name"] == "Мельникова Дарья" for c in cand_after_del["items"])
    del_hist = (
        await client.get("/api/events/history", headers=h_admin, params={"action_type": "DELETE"})
    ).json()
    assert len(del_hist["items"]) == 1
    assert del_hist["items"][0]["candidate_name_snapshot"] == "Мельникова Дарья"


@pytest.mark.asyncio
async def test_backfill_legacy_history_idempotent(test_ctx):
    client: AsyncClient = test_ctx["client"]
    SessionLocal = test_ctx["session_factory"]
    h_admin = {"X-Test-User-Id": "2"}

    async with SessionLocal() as db:
        vac = Vacancy(
            vacancy_id="VAC-OLD-99",
            position_name="Legacy Architect",
            status_id=4,  # Оффер
            project_id=10,
            block_id=20,
            admin_manager_id=40,
            recruiter_id=3,
            candidate_name="Новиков Николай",
            open_date=date(2026, 10, 1),
        )
        db.add(vac)
        await db.flush()

        t1 = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 10, 12, 14, 0, tzinfo=timezone.utc)
        t3 = datetime(2026, 10, 20, 16, 0, tzinfo=timezone.utc)

        db.add_all([
            VacancyHistory(
                vacancy_id=vac.id,
                user_id=3,
                action_type="UPDATE",
                changes=json.dumps({
                    "Статус вакансии": {"old": "Открыта", "new": "Оффер"},
                    "ФИО кандидата": {"old": "—", "new": "Стариков Стас"},
                }, ensure_ascii=False),
                vacancy_snapshot="Legacy Architect",
                created_at=t1,
            ),
            VacancyHistory(
                vacancy_id=vac.id,
                user_id=3,
                action_type="OFFER_REJECTION",
                changes=json.dumps({
                    "Причина отказа от оффера": {"old": "—", "new": "Низкая ЗП"},
                    "Неделя": {"old": "—", "new": "Неделя 42, 2026"},
                }, ensure_ascii=False),
                vacancy_snapshot="Legacy Architect",
                created_at=t2,
            ),
            VacancyHistory(
                vacancy_id=vac.id,
                user_id=3,
                action_type="UPDATE",
                changes=json.dumps({
                    "ФИО кандидата": {"old": "Стариков Стас", "new": "Новиков Николай"},
                    "Статус вакансии": {"old": "Открыта", "new": "Оффер"},
                }, ensure_ascii=False),
                vacancy_snapshot="Legacy Architect",
                created_at=t3,
            ),
        ])
        await db.commit()

    # Dry run shows what will be restored without mutating DB
    dry = await client.post("/api/events/backfill?dry_run=true", headers=h_admin)
    assert dry.status_code == 200, dry.text
    dry_data = dry.json()
    assert dry_data["dry_run"] is True
    assert dry_data["history_snapshots_to_fill"] == 3
    assert dry_data["candidate_events_to_create"] == 2
    assert dry_data["candidate_events_created"] == 0

    ev_before = (await client.get("/api/events/candidates", headers=h_admin)).json()
    assert ev_before["total"] == 0

    # Apply backfill
    apply1 = await client.post("/api/events/backfill?dry_run=false", headers=h_admin)
    assert apply1.status_code == 200, apply1.text
    a1 = apply1.json()
    assert a1["dry_run"] is False
    assert a1["history_snapshots_filled"] == 3
    assert a1["candidate_events_created"] == 2

    ev_after = (await client.get("/api/events/candidates", headers=h_admin)).json()
    assert ev_after["total"] == 2
    by_name = {e["candidate_name"]: e for e in ev_after["items"]}
    assert by_name["Стариков Стас"]["stage"] == "Отказ от оффера"
    assert by_name["Стариков Стас"]["offer_rejection_reason"] == "Низкая ЗП"
    assert by_name["Стариков Стас"]["is_migrated"] is True
    assert by_name["Новиков Николай"]["stage"] == "Оффер"
    assert by_name["Новиков Николай"]["is_migrated"] is True

    # Second run must be completely idempotent
    apply2 = await client.post("/api/events/backfill?dry_run=false", headers=h_admin)
    assert apply2.status_code == 200
    a2 = apply2.json()
    assert a2["history_snapshots_filled"] == 0
    assert a2["candidate_events_created"] == 0


@pytest.mark.asyncio
async def test_superadmin_history_delete_and_per_account_preferences(test_ctx):
    client: AsyncClient = test_ctx["client"]
    h_super = {"X-Test-User-Id": "1"}
    h_admin = {"X-Test-User-Id": "2"}
    h_rec = {"X-Test-User-Id": "3"}

    # Create 2 vacancies to generate several VacancyHistory entries
    v1 = (
        await client.post(
            "/api/vacancies",
            headers=h_super,
            json={"position_name": "DevOps 1", "status_id": 1, "recruiter_id": 3},
        )
    ).json()
    await client.patch(
        f"/api/vacancies/{v1['id']}",
        headers=h_super,
        json={"candidate_name": "Петров П."},
    )
    await client.patch(
        f"/api/vacancies/{v1['id']}",
        headers=h_super,
        json={"candidate_name": "Иванов И."},
    )

    hist = (await client.get("/api/events/history", headers=h_super)).json()
    assert hist["total"] >= 3
    ids = [row["id"] for row in hist["items"]]

    # History deletion endpoints are completely disabled for every role including SUPERADMIN
    for hdr in (h_rec, h_admin, h_super):
        assert (await client.delete(f"/api/events/history/{ids[0]}", headers=hdr)).status_code in (404, 405)
        assert (await client.post("/api/events/history/bulk-delete", headers=hdr, json={"ids": ids[:2]})).status_code in (404, 405)
    assert (await client.get("/api/events/history", headers=h_super)).json()["total"] == len(ids)

    # Per-account preferences: recruiter blocked (403), admin & superadmin isolated
    assert (
        await client.put(
            "/api/events/preferences",
            headers=h_rec,
            json={"candidates": {"showMigratedBadge": False}},
        )
    ).status_code == 403

    save_admin = await client.put(
        "/api/events/preferences",
        headers=h_admin,
        json={
            "candidates": {"showMigratedBadge": False, "showProjectSubline": False},
            "history": {"showProjectSubline": False},
        },
    )
    assert save_admin.status_code == 200
    assert (await client.get("/api/events/preferences", headers=h_admin)).json()["candidates"]["showMigratedBadge"] is False
    # Superadmin still has empty (independent account) prefs
    assert (await client.get("/api/events/preferences", headers=h_super)).json() == {}
