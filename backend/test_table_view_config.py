import asyncio
import os

os.environ.setdefault("RMS_ALLOW_DEFAULT_SECRET", "1")

try:
    import pytest
    import pytest_asyncio
except ImportError:
    pytest = None
    pytest_asyncio = None

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from auth import create_access_token, get_password_hash
from database import Base, get_db
from models import User, UserRole
from server import app


async def _create_test_env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    async with session_factory() as db:
        pwd = get_password_hash("TestPass123!")
        db.add_all(
            [
                User(
                    email="super@test.local",
                    full_name="Суперадмин Тест",
                    hashed_password=pwd,
                    role=UserRole.SUPERADMIN,
                    is_active=True,
                ),
                User(
                    email="admin@test.local",
                    full_name="Админ Тест",
                    hashed_password=pwd,
                    role=UserRole.ADMIN,
                    is_active=True,
                ),
                User(
                    email="recruiter@test.local",
                    full_name="Рекрутер Тест",
                    hashed_password=pwd,
                    role=UserRole.RECRUITER,
                    is_active=True,
                ),
            ]
        )
        await db.commit()

    return engine


if pytest_asyncio is not None:
    @pytest_asyncio.fixture
    async def test_client():
        engine = await _create_test_env()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
        app.dependency_overrides.clear()
        await engine.dispose()


def _headers(email: str, role: str) -> dict:
    token = create_access_token({"sub": email, "role": role})
    return {"Authorization": f"Bearer {token}"}


async def _run_suite(test_client: AsyncClient):
    sa_h = _headers("super@test.local", "superadmin")
    ad_h = _headers("admin@test.local", "admin")
    rc_h = _headers("recruiter@test.local", "recruiter")

    # 1. Default GET returns config=None for all authenticated roles
    for h in (sa_h, ad_h, rc_h):
        res = await test_client.get("/api/vacancies/table-view-config", headers=h)
        assert res.status_code == 200, res.text
        assert res.json()["config"] is None

    # 2. Unauthenticated request is rejected (401 or 403 via HTTPBearer)
    unauth = await test_client.get("/api/vacancies/table-view-config")
    assert unauth.status_code in (401, 403)

    sample_payload = {
        "blocks": [
            {
                "id": "funnel",
                "label": "  Воронка найма  ",
                "keys": ["resume_at_customer", "offer_made", "resume_at_customer"],
                "color": "#6366f1",
            },
            {
                "id": "custom_dates",
                "label": "Сроки",
                "keys": ["open_date", "close_date"],
            },
        ],
        "presets": [
            {
                "id": "work",
                "label": "Рабочий",
                "columns": ["vacancy_id", "position_name", "status_id", "open_date", "vacancy_id"],
            },
            {
                "id": "custom_exec",
                "label": "Для руководства",
                "columns": ["vacancy_id", "position_name", "status_id", "offer_made"],
            },
        ],
    }

    # 3. Recruiter and Admin get 403 on PUT & DELETE
    for h in (rc_h, ad_h):
        put_res = await test_client.put("/api/vacancies/table-view-config", json=sample_payload, headers=h)
        assert put_res.status_code == 403
        del_res = await test_client.delete("/api/vacancies/table-view-config", headers=h)
        assert del_res.status_code == 403

    # 4. Superadmin saves config -> trims & deduplicates cleanly
    save_res = await test_client.put("/api/vacancies/table-view-config", json=sample_payload, headers=sa_h)
    assert save_res.status_code == 200, save_res.text
    saved = save_res.json()
    assert saved["updated_by"] == "super@test.local"
    assert saved["config"]["blocks"][0]["label"] == "Воронка найма"
    assert saved["config"]["blocks"][0]["color"] == "#6366f1"
    assert saved["config"]["blocks"][0]["keys"] == ["resume_at_customer", "offer_made"]
    assert saved["config"]["presets"][0]["columns"] == ["vacancy_id", "position_name", "status_id", "open_date"]
    assert saved["config"]["presets"][1]["id"] == "custom_exec"

    # 5. All roles immediately see the saved config on GET
    for h in (sa_h, ad_h, rc_h):
        get_res = await test_client.get("/api/vacancies/table-view-config", headers=h)
        assert get_res.status_code == 200
        cfg = get_res.json()["config"]
        assert len(cfg["blocks"]) == 2
        assert len(cfg["presets"]) == 2
        assert cfg["presets"][1]["label"] == "Для руководства"

    # 6. Validation: reserved preset id 'all', duplicate ids, empty labels
    bad_reserved = {
        "blocks": [],
        "presets": [{"id": "all", "label": "Все2", "columns": ["vacancy_id"]}],
    }
    assert (await test_client.put("/api/vacancies/table-view-config", json=bad_reserved, headers=sa_h)).status_code == 422

    bad_dup = {
        "blocks": [
            {"id": "dup", "label": "Блок 1", "keys": []},
            {"id": "dup", "label": "Блок 2", "keys": []},
        ],
        "presets": [],
    }
    assert (await test_client.put("/api/vacancies/table-view-config", json=bad_dup, headers=sa_h)).status_code == 422

    bad_empty = {
        "blocks": [{"id": "b1", "label": "   ", "keys": []}],
        "presets": [],
    }
    assert (await test_client.put("/api/vacancies/table-view-config", json=bad_empty, headers=sa_h)).status_code == 422

    bad_color = {
        "blocks": [{"id": "b1", "label": "Блок", "keys": [], "color": "not-a-hex"}],
        "presets": [],
    }
    assert (await test_client.put("/api/vacancies/table-view-config", json=bad_color, headers=sa_h)).status_code == 422

    # 7. Superadmin resets config via DELETE -> GET returns config=None
    reset_res = await test_client.delete("/api/vacancies/table-view-config", headers=sa_h)
    assert reset_res.status_code == 200
    assert reset_res.json()["config"] is None

    after_reset = await test_client.get("/api/vacancies/table-view-config", headers=rc_h)
    assert after_reset.status_code == 200
    assert after_reset.json()["config"] is None


if pytest is not None:
    @pytest.mark.asyncio
    async def test_table_view_config_rbac_and_crud(test_client: AsyncClient):
        await _run_suite(test_client)


if __name__ == "__main__":
    async def _main():
        engine = await _create_test_env()
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                await _run_suite(client)
            print("ALL TABLE VIEW CONFIG TESTS PASSED")
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(_main())
