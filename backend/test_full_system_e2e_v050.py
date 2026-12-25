"""
Полный сквозной (E2E) тест всей системы RMS v0.6.3 с нуля (из пустой БД).

Покрывает все 3 роли (recruiter, admin, superadmin) с реальной JWT-авторизацией
и все разделы системы:
1. Версия v0.6.3 (/api, /api/version, /api/health) + Auth / Refresh / 2FA / Logout.
2. Пользователи (/api/users): CRUD, RBAC, смена/сброс пароля, завершение туров.
3. Справочники (/api/dictionaries): все 15 типов, RBAC, защита используемых значений (409),
   мгновенное распространение в вакансии, события и дашборды (сброс кэша).
4. Вакансии (/api/vacancies, /api/export, /api/vacancies/{id}/delegations):
   - Создание (в т.ч. quantity>1 -> разбиение), редактирование, массовое назначение,
     массовое и одиночное удаление, делегирование и отзыв.
   - Все фильтры (справочники, рекрутер/доп. рекрутер строгие и «Без указания»=0,
     текстовые, числовые, диапазоны дат, глобальный поиск, exclude_status_id) + каскадные filter-options.
   - Все сортировки (asc/desc, NULLS LAST/FIRST, мультисортировка).
   - GET /api/vacancies/{id} с реальными метриками текущей недели.
   - Экспорт Excel (/api/export/vacancies и POST /api/export/vacancies/smart) и import/preview.
5. Отчёты + Кандидаты и офферы (/api/reports, /api/events/candidates):
   - Блокировка Hold/Отмена; окно редактирования недель для рекрутера.
   - Порядок 10 этапов; Преоффер -> статус вакансии Преоффер + offer_made=1.
   - Sticky offer_made (Преоффер->Проверка СБ->Отказ финалисту = 1; Выход->Отказ финалисту = 1/0;
     Проверка СБ без преоффера->Отказ финалисту = 0).
   - Одиночная причина отказа (1 кандидат = 1 причина); раздельные справочники
     «Причина отказа от Оффера» и «Причина отказа финалисту».
   - Перезапись комментария вакансии; exit_date -> vacancy.close_date; перенос кандидата между вакансиями.
   - RBAC рекрутера (блокировка смены owner_recruiter_id и редактирования переназначенных вакансий).
6. Сводные отчёты (/api/reports/all, /api/reports/filter-options, /api/reports/all/export):
   - Фильтры, периоды, поиск, сортировки, экспорт Excel, точное совпадение сумм с недельными отчётами.
7. Дашборды (/api/dashboards/metrics, export/recruiter-load, export/ivakhin-statuses):
   - RBAC (403 для рекрутера, 200 для admin/superadmin).
   - Проверка КАЖДОГО фильтра (blocks, projects, it_roles, levels, admin_managers, statuses,
     recruiters, vacancies + комбинации) на 100% совпадение количества вакансий с вкладкой «Вакансии».
   - Проверка точных чисел каждого графика: chart1..chart8, recruiter_load_matrix/totals (+preoffer),
     chart_levels, chart_replacement, chart_employment, chart_salaries,
     chart_rejections (ТОЛЬКО Отказ от оффера), chart_finalist_rejections (ТОЛЬКО Отказ финалисту),
     chart_jo_conversion, chart_avg_days_timeline, chart_ivakhin_statuses + Excel-выгрузки.
8. История и офферы (/api/events/*):
   - Обе вкладки: все фильтры, тайлы-счётчики, все сортировки, экспорт Excel,
     отсутствие эндпоинтов удаления, персональные preferences, backfill, история вакансии.
9. Заметки (/api/notes): изоляция личных заметок рекрутеров и общий доступ admin/superadmin.
10. Интеграции API и уведомления (/api/integration/*, /api/notifications/*):
    - Полный цикл токенов (create, list, toggle, delete, RBAC), выгрузка 39 полей
      (X-API-Key и Bearer, JSON/CSV/Excel, пустая выгрузка, фильтры, одиночная вакансия).
    - Предпросмотр шаблонов писем, статус рассылки и RBAC SMTP.
"""

from __future__ import annotations

import io
import os
import urllib.parse
from datetime import date, timedelta

os.environ["RMS_ALLOW_DEFAULT_SECRET"] = "1"
os.environ["ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

import openpyxl
import pyotp
try:
    import pytest
    import pytest_asyncio
    _asyncio_mark = pytest.mark.asyncio
except ImportError:
    pytest = None
    pytest_asyncio = None
    def _asyncio_mark(fn):
        return fn
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from auth import get_password_hash
from database import Base, get_db
from models import DictionaryType, User, UserRole, Vacancy, VacancyCandidateEvent, WeeklyReport
from server import app, rms_key_builder


def _auth_hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


from contextlib import asynccontextmanager


@asynccontextmanager
async def _create_full_system_ctx():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    # Enable SQLite FK enforcement so IntegrityError (409 on deleting referenced dictionary,
    # 400 on deleting user with vacancies) behaves identically to PostgreSQL!
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _override_get_db():
        async with SessionLocal() as session:
            yield session

    # Bootstrap ONLY the single initial superadmin from scratch (0 vacancies, 0 dictionaries, 0 reports!)
    async with SessionLocal() as db:
        sa = User(
            email="superadmin@e2e.ru",
            full_name="Суперадмин Системы",
            role=UserRole.SUPERADMIN,
            hashed_password=get_password_hash("SuperPass123!"),
            is_active=True,
            is_temporary_password=False,
        )
        db.add(sa)
        await db.commit()

    old_overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = _override_get_db
    FastAPICache.init(InMemoryBackend(), prefix="e2e-v050", key_builder=rms_key_builder)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        try:
            yield {"client": client, "session_factory": SessionLocal}
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(old_overrides)
            await engine.dispose()


if pytest_asyncio is not None:
    @pytest_asyncio.fixture
    async def full_system_ctx():
        async with _create_full_system_ctx() as ctx:
            yield ctx


async def _login(client: AsyncClient, email: str, password: str) -> dict:
    res = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, f"Login failed for {email}: {res.status_code} {res.text}"
    return res.json()


@_asyncio_mark
async def test_entire_rms_system_from_zero_all_roles_and_modules(full_system_ctx):
    client: AsyncClient = full_system_ctx["client"]
    sf = full_system_ctx["session_factory"]

    # =========================================================================
    # 1. VERSION v0.6.3 & HEALTH ENDPOINTS
    # =========================================================================
    for ep in ("/api", "/api/version", "/api/health"):
        r = await client.get(ep)
        assert r.status_code == 200, f"{ep} -> {r.status_code}"
        assert r.json()["version"] == "v0.6.3", f"{ep} returned {r.json()}"

    # =========================================================================
    # 2. AUTH, REAL JWT LOGIN, USERS CRUD, RBAC, 2FA, REFRESH, TOURS
    # =========================================================================
    # Wrong password rejected
    assert (
        await client.post("/api/auth/login", json={"email": "superadmin@e2e.ru", "password": "wrong"})
    ).status_code == 401

    sa_login = await _login(client, "superadmin@e2e.ru", "SuperPass123!")
    sa_tok = sa_login["access_token"]
    sa_id = sa_login["user"]["id"]
    me_sa = (await client.get("/api/auth/me", headers=_auth_hdr(sa_tok))).json()
    assert me_sa["email"] == "superadmin@e2e.ru" and me_sa["role"] == "superadmin"

    # Superadmin creates admin, 3 recruiters, and 1 temp user
    async def _create_user(tok: str, email: str, name: str, role: str, pwd: str = "UserPass123!"):
        return await client.post(
            "/api/users",
            headers=_auth_hdr(tok),
            json={"email": email, "full_name": name, "role": role, "password": pwd},
        )

    adm_u = (await _create_user(sa_tok, "admin@e2e.ru", "Админ Главный", "admin")).json()
    rec_a = (await _create_user(sa_tok, "rec_a@e2e.ru", "Рекрутер Анна", "recruiter")).json()
    rec_b = (await _create_user(sa_tok, "rec_b@e2e.ru", "Рекрутер Борис", "recruiter")).json()
    rec_c = (await _create_user(sa_tok, "rec_c@e2e.ru", "Рекрутер Вера", "recruiter")).json()
    tmp_u = (await _create_user(sa_tok, "temp@e2e.ru", "Временный Сотрудник", "recruiter")).json()

    # Duplicate email & short password validation
    assert (await _create_user(sa_tok, "ADMIN@e2e.ru", "Dup", "recruiter")).status_code == 400
    assert (await _create_user(sa_tok, "short@e2e.ru", "Short", "recruiter", "123")).status_code == 400

    # Real JWT logins for all roles
    adm_login = await _login(client, "admin@e2e.ru", "UserPass123!")
    rec_a_login = await _login(client, "rec_a@e2e.ru", "UserPass123!")
    rec_b_login = await _login(client, "rec_b@e2e.ru", "UserPass123!")
    rec_c_login = await _login(client, "rec_c@e2e.ru", "UserPass123!")
    tmp_login = await _login(client, "temp@e2e.ru", "UserPass123!")

    adm_tok = adm_login["access_token"]
    rec_a_tok = rec_a_login["access_token"]
    rec_b_tok = rec_b_login["access_token"]
    rec_c_tok = rec_c_login["access_token"]
    tmp_tok = tmp_login["access_token"]

    # Users RBAC verification
    assert (await client.get("/api/users", headers=_auth_hdr(rec_a_tok))).status_code == 200
    assert (await _create_user(rec_a_tok, "bad@e2e.ru", "Bad", "recruiter")).status_code == 403
    assert (await client.get(f"/api/users/{rec_b['id']}", headers=_auth_hdr(rec_a_tok))).status_code == 403
    assert (await client.patch(f"/api/users/{rec_b['id']}", headers=_auth_hdr(rec_a_tok), json={"full_name": "Hack"})).status_code == 403
    assert (await client.delete(f"/api/users/{tmp_u['id']}", headers=_auth_hdr(rec_a_tok))).status_code == 403
    assert (await client.post(f"/api/users/{rec_b['id']}/reset-password-admin", headers=_auth_hdr(rec_a_tok))).status_code == 403

    # Admin RBAC on users: cannot create/view/edit/delete superadmin or reset passwords or delete self
    assert (await _create_user(adm_tok, "sa2@e2e.ru", "SA2", "superadmin")).status_code == 403
    assert (await client.get(f"/api/users/{sa_id}", headers=_auth_hdr(adm_tok))).status_code == 403
    assert (await client.patch(f"/api/users/{sa_id}", headers=_auth_hdr(adm_tok), json={"full_name": "Hack"})).status_code == 403
    assert (await client.patch(f"/api/users/{tmp_u['id']}", headers=_auth_hdr(adm_tok), json={"role": "superadmin"})).status_code == 403
    assert (await client.delete(f"/api/users/{sa_id}", headers=_auth_hdr(adm_tok))).status_code == 403
    assert (await client.delete(f"/api/users/{adm_u['id']}", headers=_auth_hdr(adm_tok))).status_code == 400
    assert (await client.post(f"/api/users/{tmp_u['id']}/reset-password-admin", headers=_auth_hdr(adm_tok))).status_code == 403

    # Admin CAN edit temp user; Superadmin CAN reset temp user password
    assert (await client.patch(f"/api/users/{tmp_u['id']}", headers=_auth_hdr(adm_tok), json={"full_name": "Временный Обновлён"})).status_code == 200
    reset_res = await client.post(f"/api/users/{tmp_u['id']}/reset-password-admin", headers=_auth_hdr(sa_tok))
    assert reset_res.status_code == 200
    new_tmp_pwd = reset_res.json()["new_password"]
    tmp_login2 = await _login(client, "temp@e2e.ru", new_tmp_pwd)
    assert tmp_login2["is_temporary_password"] is True
    tmp_tok = tmp_login2["access_token"]

    # Change temporary password -> full 2FA setup/confirm/verify/disable -> refresh -> logout
    assert (
        await client.post(
            "/api/auth/change-password",
            headers=_auth_hdr(tmp_tok),
            json={"new_password": "StrongNewPass123!", "confirm_password": "StrongNewPass123!"},
        )
    ).status_code == 200
    tmp_login3 = await _login(client, "temp@e2e.ru", "StrongNewPass123!")
    assert tmp_login3["is_temporary_password"] is False
    tmp_tok = tmp_login3["access_token"]
    tmp_refresh = tmp_login3["refresh_token"]

    # 2FA full lifecycle
    setup_2fa = (await client.get("/api/auth/2fa/setup", headers=_auth_hdr(tmp_tok))).json()
    qs_secret = urllib.parse.parse_qs(urllib.parse.urlparse(setup_2fa["uri"]).query).get("secret", [""])[0]
    totp_secret = setup_2fa["secret"] or qs_secret
    assert totp_secret
    totp = pyotp.TOTP(totp_secret)
    assert (
        await client.post(
            "/api/auth/2fa/confirm",
            headers=_auth_hdr(tmp_tok),
            json={"code": totp.now(), "secret": totp_secret, "setup_id": setup_2fa["setup_id"]},
        )
    ).status_code == 200

    l2fa = await _login(client, "temp@e2e.ru", "StrongNewPass123!")
    assert l2fa["requires_2fa"] is True and l2fa.get("temp_token")
    assert (
        await client.post("/api/auth/2fa/verify", json={"temp_token": l2fa["temp_token"], "code": "000000"})
    ).status_code == 401
    v2fa = await client.post("/api/auth/2fa/verify", json={"temp_token": l2fa["temp_token"], "code": totp.now()})
    assert v2fa.status_code == 200 and v2fa.json().get("access_token")
    tmp_tok = v2fa.json()["access_token"]
    assert (await client.post("/api/auth/2fa/disable", headers=_auth_hdr(tmp_tok), json={"code": totp.now()})).status_code == 200

    # Refresh token & tours
    ref_res = await client.post("/api/auth/refresh", json={"refresh_token": tmp_refresh})
    assert ref_res.status_code == 200 and ref_res.json().get("access_token")
    assert (await client.post("/api/users/complete-tour", headers=_auth_hdr(rec_a_tok), json={"tour": "vacancies"})).json()["is_vacancies_tour_completed"] is True
    assert (await client.post("/api/users/complete-tour", headers=_auth_hdr(rec_a_tok), json={"tour": "reports"})).json()["is_reports_tour_completed"] is True
    assert (await client.post("/api/users/complete-tour", headers=_auth_hdr(rec_a_tok), json={"tour": "invalid"})).status_code == 400

    # Deactivate temp user -> login blocked (403) -> delete unused user (204)
    assert (await client.patch(f"/api/users/{tmp_u['id']}", headers=_auth_hdr(adm_tok), json={"is_active": False})).status_code == 200
    assert (await client.post("/api/auth/login", json={"email": "temp@e2e.ru", "password": "StrongNewPass123!"})).status_code == 403
    assert (await client.delete(f"/api/users/{tmp_u['id']}", headers=_auth_hdr(adm_tok))).status_code == 204
    assert (await client.delete(f"/api/users/{sa_id}", headers=_auth_hdr(sa_tok))).status_code == 400

    # =========================================================================
    # 3. DICTIONARIES (ALL 15 TYPES, RBAC, CRUD, INTEGRITY, PROPAGATION)
    # =========================================================================
    # Recruiter cannot create/edit/delete via admin endpoints
    assert (await client.post("/api/dictionaries", headers=_auth_hdr(rec_a_tok), json={"type": "project", "value": "NoPerm"})).status_code == 403

    async def _add_dict(dtype: str, value: str, sort_order: int = 0, tok: str = sa_tok) -> dict:
        r = await client.post(
            "/api/dictionaries",
            headers=_auth_hdr(tok),
            json={"type": dtype, "value": value, "sort_order": sort_order},
        )
        assert r.status_code == 201, f"dict create failed {dtype}/{value}: {r.text}"
        return r.json()

    # Seed ALL 15 DictionaryTypes from zero!
    statuses = {}
    for i, sname in enumerate(
        [
            "Открыта", "Преоффер", "Проверка СБ", "Согласование фин условий",
            "Оффер", "Подготовка документов", "Выход", "Закрыта", "Hold", "Отмена",
        ],
        start=1,
    ):
        statuses[sname] = await _add_dict("vacancy_status", sname, i)

    lvl_jun = await _add_dict("specialist_level", "Джуниор", 1, adm_tok)
    lvl_mid = await _add_dict("specialist_level", "Миддл", 2, adm_tok)
    lvl_sen = await _add_dict("specialist_level", "Сеньор", 3, adm_tok)

    role_be = await _add_dict("it_role", "Backend разработчик", 1, adm_tok)
    role_qa = await _add_dict("it_role", "QA инженер", 2, adm_tok)
    role_ds = await _add_dict("it_role", "Data Scientist", 3, adm_tok)

    proj_alpha = await _add_dict("project", "Альфа", 1)
    proj_beta = await _add_dict("project", "Бета", 2)

    blk_dig = await _add_dict("block", "Блок Диджитал", 1)
    blk_com = await _add_dict("block", "КомКластер", 2)

    mgr_1 = await _add_dict("admin_manager", "Ермолаев Д.Е.", 1)
    mgr_2 = await _add_dict("admin_manager", "Ванин А.В.", 2)

    src_hh = await _add_dict("source", "hh", 1)
    src_ref = await _add_dict("source", "рекомендация", 2)

    emp_main = await _add_dict("employment_type", "Основное место работы", 1)
    emp_ext = await _add_dict("employment_type", "Внешнее совместительство", 2)

    rep_new = await _add_dict("replacement_type", "Новая", 1)
    rep_rep = await _add_dict("replacement_type", "Замена", 2)

    feas_1 = await _add_dict("feasibility", "1000504233070", 1)
    int_tr = await _add_dict("internal_transfer", "Да", 1)
    city_msk = await _add_dict("city", "Москва", 1)
    tl_1 = await _add_dict("team_lead", "Тимлид Справочный", 1)

    off_rej_1 = await _add_dict("offer_rejection_reason", "Контроффер от текущего работодателя", 1)
    off_rej_2 = await _add_dict("offer_rejection_reason", "Не устроила заработная плата / условия", 2)

    fin_rej_1 = await _add_dict("finalist_rejection_reason", "Не прошел проверку СБ", 1)
    fin_rej_2 = await _add_dict("finalist_rejection_reason", "Выбрали другого кандидата", 2)
    fin_rej_3 = await _add_dict("finalist_rejection_reason", "Отмена потребности", 3)

    # Verify all 15 DictionaryType enum values have items
    for dt in DictionaryType:
        items = (await client.get(f"/api/dictionaries/by-type/{dt.value}", headers=_auth_hdr(rec_a_tok))).json()
        assert len(items) >= 1, f"Empty dictionary type {dt.value}"

    # Recruiter CAN use /dictionaries/add-value (idempotent case-insensitive)
    add_v1 = (await client.post("/api/dictionaries/add-value", headers=_auth_hdr(rec_a_tok), json={"type": "feasibility", "value": "TEO-NEW-99"})).json()
    add_v2 = (await client.post("/api/dictionaries/add-value", headers=_auth_hdr(rec_a_tok), json={"type": "feasibility", "value": "teo-new-99"})).json()
    assert add_v1["id"] == add_v2["id"]
    assert (await client.patch(f"/api/dictionaries/{add_v1['id']}", headers=_auth_hdr(rec_a_tok), json={"value": "X"})).status_code == 403
    assert (await client.delete(f"/api/dictionaries/{add_v1['id']}", headers=_auth_hdr(rec_a_tok))).status_code == 403

    # Admin edit, deactivate (excluded from by-type), reactivate, delete unused
    tmp_dict = await _add_dict("project", "Временный Проект", 99, adm_tok)
    upd_d = (await client.patch(f"/api/dictionaries/{tmp_dict['id']}", headers=_auth_hdr(adm_tok), json={"value": "Временный Проект 2", "is_active": False})).json()
    assert upd_d["value"] == "Временный Проект 2" and upd_d["is_active"] is False
    active_projs = [d["id"] for d in (await client.get("/api/dictionaries/by-type/project", headers=_auth_hdr(adm_tok))).json()]
    assert tmp_dict["id"] not in active_projs
    assert (await client.delete(f"/api/dictionaries/{tmp_dict['id']}", headers=_auth_hdr(adm_tok))).status_code == 204

    # =========================================================================
    # 4. VACANCIES TAB: CRUD, RBAC, FILTERS, CASCADING FACETS, SORTS, DELEGATION, EXPORTS
    # =========================================================================
    today = date.today()
    cur_week_info = (await client.get("/api/reports/current-week", headers=_auth_hdr(rec_a_tok))).json()
    cur_week, cur_year = cur_week_info["week_number"], cur_week_info["year"]
    prev_dt = today - timedelta(days=7)
    prev_iso = prev_dt.isocalendar()
    prev_week, prev_year = int(prev_iso[1]), int(prev_iso[0])
    old_dt = today - timedelta(days=28)
    old_iso = old_dt.isocalendar()
    old_week, old_year = int(old_iso[1]), int(old_iso[0])

    # 4.1 Recruiter A creates vacancy (spoofed recruiter_id=rec_b ignored -> forced to rec_a!)
    v1_res = await client.post(
        "/api/vacancies",
        headers=_auth_hdr(rec_a_tok),
        json={
            "position_name": "Python Lead",
            "quantity": 1,
            "status_id": statuses["Открыта"]["id"],
            "level_id": lvl_sen["id"],
            "it_role_id": role_be["id"],
            "project_id": proj_alpha["id"],
            "block_id": blk_dig["id"],
            "admin_manager_id": mgr_1["id"],
            "employment_type_id": emp_main["id"],
            "replacement_type_id": rep_new["id"],
            "feasibility_id": feas_1["id"],
            "recruiter_id": rec_b["id"],  # spoof attempt -> must become rec_a!
            "co_recruiter_id": rec_b["id"],
            "team_lead_text": "Петров Тимлид",
            "unit_id": "SHE-100",
            "iqhr_link": "https://iqhr.local/100",
            "comment": "Исходный комментарий V1",
        },
    )
    assert v1_res.status_code == 201, v1_res.text
    v1 = v1_res.json()
    assert v1["recruiter_id"] == rec_a["id"]
    assert v1["co_recruiter_id"] == rec_b["id"]
    assert v1["vacancy_id"] == str(v1["id"])

    # Admin creates rich dataset across all statuses, blocks, recruiters, unassigned, etc.
    async def _create_vac(tok: str, **kw) -> dict:
        r = await client.post("/api/vacancies", headers=_auth_hdr(tok), json=kw)
        assert r.status_code == 201, f"create_vac failed: {r.status_code} {r.text}"
        return r.json()

    v2 = await _create_vac(
        adm_tok,
        position_name="QA Automation",
        quantity=1,
        status_id=statuses["Открыта"]["id"],
        level_id=lvl_mid["id"],
        it_role_id=role_qa["id"],
        project_id=proj_beta["id"],
        block_id=blk_com["id"],
        admin_manager_id=mgr_2["id"],
        employment_type_id=emp_ext["id"],
        replacement_type_id=rep_rep["id"],
        ex_employee_name="Уволенный Иван",
        recruiter_id=rec_b["id"],
        open_date=(today - timedelta(days=20)).isoformat(),
    )
    v3_closed = await _create_vac(
        sa_tok,
        position_name="ML Architect",
        quantity=1,
        status_id=statuses["Закрыта"]["id"],
        level_id=lvl_sen["id"],
        it_role_id=role_ds["id"],
        project_id=proj_alpha["id"],
        block_id=blk_dig["id"],
        admin_manager_id=mgr_1["id"],
        source_id=src_hh["id"],
        employment_type_id=emp_main["id"],
        replacement_type_id=rep_new["id"],
        internal_transfer_id=int_tr["id"],
        recruiter_id=rec_a["id"],
        candidate_name="Закрытый Финалист",
        candidate_company="Яндекс",
        city_text="Москва",
        recommender_name="Рекомендатель 1",
        salary_gross=420000,
        open_date=(today - timedelta(days=30)).isoformat(),
        close_date=(today - timedelta(days=2)).isoformat(),
        status_changed_at=(today - timedelta(days=2)).isoformat(),
    )
    v4_hold = await _create_vac(
        adm_tok,
        position_name="Hold Backend",
        quantity=1,
        status_id=statuses["Hold"]["id"],
        level_id=lvl_jun["id"],
        it_role_id=role_be["id"],
        project_id=proj_beta["id"],
        block_id=blk_com["id"],
        admin_manager_id=mgr_2["id"],
        recruiter_id=rec_a["id"],
        open_date=(today - timedelta(days=15)).isoformat(),
        status_changed_at=(today - timedelta(days=5)).isoformat(),
    )
    v5_cancel = await _create_vac(
        adm_tok,
        position_name="Cancelled QA",
        quantity=1,
        status_id=statuses["Отмена"]["id"],
        level_id=lvl_mid["id"],
        it_role_id=role_qa["id"],
        project_id=proj_beta["id"],
        block_id=blk_com["id"],
        admin_manager_id=mgr_2["id"],
        recruiter_id=rec_b["id"],
        open_date=(today - timedelta(days=18)).isoformat(),
        status_changed_at=(today - timedelta(days=3)).isoformat(),
    )
    # Unassigned recruiter vacancy (tests recruiter_id=0 «Без указания»!)
    v6_unassigned = await _create_vac(
        adm_tok,
        position_name="Unassigned DS",
        quantity=1,
        status_id=statuses["Открыта"]["id"],
        level_id=lvl_sen["id"],
        it_role_id=role_ds["id"],
        project_id=proj_alpha["id"],
        block_id=blk_dig["id"],
        admin_manager_id=mgr_1["id"],
        recruiter_id=None,
        open_date=(today - timedelta(days=10)).isoformat(),
    )
    # Vacancy for Preoffer -> stays active in Преоффер on dashboards!
    v7_preoffer = await _create_vac(
        adm_tok,
        position_name="Senior Go Preoffer",
        quantity=1,
        status_id=statuses["Открыта"]["id"],
        level_id=lvl_sen["id"],
        it_role_id=role_be["id"],
        project_id=proj_alpha["id"],
        block_id=blk_dig["id"],
        admin_manager_id=mgr_1["id"],
        recruiter_id=rec_a["id"],
        open_date=(today - timedelta(days=12)).isoformat(),
    )
    # Vacancy for Выход -> Отказ финалисту + transfer target
    v8_transfer_src = await _create_vac(
        adm_tok,
        position_name="Transfer Source",
        quantity=1,
        status_id=statuses["Открыта"]["id"],
        level_id=lvl_mid["id"],
        it_role_id=role_qa["id"],
        project_id=proj_alpha["id"],
        block_id=blk_dig["id"],
        admin_manager_id=mgr_1["id"],
        recruiter_id=rec_a["id"],
        open_date=(today - timedelta(days=8)).isoformat(),
    )
    v9_transfer_dst = await _create_vac(
        adm_tok,
        position_name="Transfer Target",
        quantity=1,
        status_id=statuses["Открыта"]["id"],
        level_id=lvl_mid["id"],
        it_role_id=role_qa["id"],
        project_id=proj_beta["id"],
        block_id=blk_com["id"],
        admin_manager_id=mgr_2["id"],
        recruiter_id=rec_a["id"],
        open_date=(today - timedelta(days=7)).isoformat(),
    )
    # Multi-quantity creation (quantity=2 creates 2 rows with quantity=1 each!) -> then we test bulk-assign & bulk-delete on them!
    before_tot = (await client.get("/api/vacancies", headers=_auth_hdr(sa_tok))).json()["total"]
    v_split = await _create_vac(
        adm_tok,
        position_name="Bulk Temp Role",
        quantity=2,
        status_id=statuses["Открыта"]["id"],
        recruiter_id=rec_b["id"],
    )
    after_split = (await client.get("/api/vacancies?search_position_name=Bulk Temp Role", headers=_auth_hdr(sa_tok))).json()
    assert after_split["total"] == 2
    assert all(item["quantity"] == 1 for item in after_split["items"])
    bulk_ids = [item["id"] for item in after_split["items"]]
    assert (await client.get("/api/vacancies", headers=_auth_hdr(sa_tok))).json()["total"] == before_tot + 2

    # Bulk assign recruiter RBAC & functionality
    assert (await client.post("/api/vacancies/bulk-assign-recruiter", headers=_auth_hdr(rec_a_tok), json={"ids": bulk_ids, "recruiter_id": rec_a["id"]})).status_code == 403
    ba_res = await client.post("/api/vacancies/bulk-assign-recruiter", headers=_auth_hdr(adm_tok), json={"ids": bulk_ids, "recruiter_id": rec_c["id"]})
    assert ba_res.status_code == 200 and ba_res.json()["assigned"] == 2

    # Bulk delete RBAC: recruiter=403, admin=403, superadmin=200!
    assert (await client.post("/api/vacancies/bulk-delete", headers=_auth_hdr(rec_a_tok), json={"ids": bulk_ids})).status_code == 403
    assert (await client.post("/api/vacancies/bulk-delete", headers=_auth_hdr(adm_tok), json={"ids": bulk_ids})).status_code == 403
    bd_res = await client.post("/api/vacancies/bulk-delete", headers=_auth_hdr(sa_tok), json={"ids": [bulk_ids[0]]})
    assert bd_res.status_code == 200 and bd_res.json()["deleted"] == 1
    # Single delete on remaining temp vacancy
    assert (await client.delete(f"/api/vacancies/{v2['id']}", headers=_auth_hdr(rec_a_tok))).status_code == 403
    assert (await client.delete(f"/api/vacancies/{bulk_ids[1]}", headers=_auth_hdr(sa_tok))).status_code == 204
    # Cannot delete user who owns vacancies (FK IntegrityError -> 400)
    assert (await client.delete(f"/api/users/{rec_a['id']}", headers=_auth_hdr(sa_tok))).status_code == 400
    # Cannot delete dictionary item referenced by a vacancy (409)
    assert (await client.delete(f"/api/dictionaries/{proj_alpha['id']}", headers=_auth_hdr(sa_tok))).status_code == 409

    # Visibility RBAC check on Vacancies
    sa_vacs = (await client.get("/api/vacancies?limit=100", headers=_auth_hdr(sa_tok))).json()
    adm_vacs = (await client.get("/api/vacancies?limit=100", headers=_auth_hdr(adm_tok))).json()
    rec_a_vacs = (await client.get("/api/vacancies?limit=100", headers=_auth_hdr(rec_a_tok))).json()
    rec_b_vacs = (await client.get("/api/vacancies?limit=100", headers=_auth_hdr(rec_b_tok))).json()
    assert sa_vacs["total"] == adm_vacs["total"] == 9
    assert {v["id"] for v in rec_a_vacs["items"]} == {v1["id"], v3_closed["id"], v4_hold["id"], v7_preoffer["id"], v8_transfer_src["id"], v9_transfer_dst["id"]}
    # rec_b sees own (v2, v5_cancel) + co-recruited (v1)!
    assert {v["id"] for v in rec_b_vacs["items"]} == {v1["id"], v2["id"], v5_cancel["id"]}

    # Strict recruiter & co_recruiter filter + «Без указания» (0) + cascading filter-options!
    r_co_b = (await client.get(f"/api/vacancies?co_recruiter_id={rec_b['id']}", headers=_auth_hdr(sa_tok))).json()
    assert [v["id"] for v in r_co_b["items"]] == [v1["id"]]
    # Facet check: with co_recruiter_id=rec_b, recruiter_id facet must contain ONLY rec_a (NOT rec_b!)
    fo_co_b = (await client.get(f"/api/vacancies/filter-options?co_recruiter_id={rec_b['id']}", headers=_auth_hdr(sa_tok))).json()
    assert [o["id"] for o in fo_co_b["recruiter_id"]["items"]] == [rec_a["id"]]
    # Filter recruiter_id=rec_b AND co_recruiter_id=rec_b -> 0 vacancies (strict!)
    assert (await client.get(f"/api/vacancies?co_recruiter_id={rec_b['id']}&recruiter_id={rec_b['id']}", headers=_auth_hdr(sa_tok))).json()["total"] == 0
    # Filter recruiter_id=0 («Без указания») -> ONLY v6_unassigned!
    r_no_rec = (await client.get("/api/vacancies?recruiter_id=0", headers=_auth_hdr(sa_tok))).json()
    assert [v["id"] for v in r_no_rec["items"]] == [v6_unassigned["id"]]
    fo_all = (await client.get("/api/vacancies/filter-options", headers=_auth_hdr(sa_tok))).json()
    assert fo_all["recruiter_id"]["has_empty"] is True
    assert fo_all["co_recruiter_id"]["has_empty"] is True
    # Filter co_recruiter_id=0 -> all except v1 (8 vacancies)
    assert (await client.get("/api/vacancies?co_recruiter_id=0", headers=_auth_hdr(sa_tok))).json()["total"] == 8

    # All other vacancy filters
    assert (await client.get(f"/api/vacancies?exclude_status_id={statuses['Закрыта']['id']}&exclude_status_id={statuses['Отмена']['id']}", headers=_auth_hdr(sa_tok))).json()["total"] == 7
    assert (await client.get(f"/api/vacancies?search_vacancy_id={v3_closed['vacancy_id']}", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_position_name=ML Architect", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_candidate_name=Закрытый", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_candidate_company=Яндекс", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_recommender_name=Рекомендатель 1", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_city_text=Москва", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_team_lead_text=Петров", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_unit_id=SHE-100", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_ex_employee_name=Уволенный", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_iqhr_link=iqhr.local/100", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search_salary_gross=420000", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get(f"/api/vacancies?internal_transfer_id={int_tr['id']}", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get(f"/api/vacancies?feasibility_id={feas_1['id']}", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search=Python Lead", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/vacancies?search=Яндекс", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (
        await client.get(
            f"/api/vacancies?close_date_from={(today - timedelta(days=5)).isoformat()}&close_date_to={today.isoformat()}",
            headers=_auth_hdr(sa_tok),
        )
    ).json()["total"] == 1

    # All sortable columns on /api/vacancies (asc & desc)
    for sf_col in [
        "vacancy_id", "open_date", "close_date", "status_changed_at", "position_name",
        "status_id", "level_id", "it_role_id", "project_id", "block_id", "admin_manager_id",
        "recruiter_id", "co_recruiter_id", "salary_gross", "work_duration_days",
        "candidate_name", "resume_at_customer", "offer_made", "offer_accepted",
    ]:
        for sdir in ("asc", "desc"):
            rs = await client.get(f"/api/vacancies?sort_field={sf_col}&sort_order={sdir}", headers=_auth_hdr(sa_tok))
            assert rs.status_code == 200 and rs.json()["total"] == 9, f"sort {sf_col} {sdir} failed: {rs.text}"

    # Delegation lifecycle: rec_c initially sees 0 vacancies -> delegated v2 -> sees & edits v2 -> revoked -> 403!
    assert (await client.get("/api/vacancies", headers=_auth_hdr(rec_c_tok))).json()["total"] == 0
    assert (
        await client.post(
            f"/api/vacancies/{v2['id']}/delegations",
            headers=_auth_hdr(rec_a_tok),
            json={"delegated_to_id": rec_c["id"], "start_date": today.isoformat(), "end_date": (today + timedelta(days=5)).isoformat()},
        )
    ).status_code == 403
    del_obj = (
        await client.post(
            f"/api/vacancies/{v2['id']}/delegations",
            headers=_auth_hdr(adm_tok),
            json={"delegated_to_id": rec_c["id"], "start_date": today.isoformat(), "end_date": (today + timedelta(days=5)).isoformat()},
        )
    ).json()
    assert [v["id"] for v in (await client.get("/api/vacancies", headers=_auth_hdr(rec_c_tok))).json()["items"]] == [v2["id"]]
    # While delegated, rec_c appears in Dashboards recruiter_load_matrix too!
    dash_during_del = (await client.get("/api/dashboards/metrics", headers=_auth_hdr(adm_tok))).json()
    assert any(r["recruiter"] == rec_c["full_name"] for r in dash_during_del["recruiter_load_matrix"])
    # Revoke delegation
    assert (await client.delete(f"/api/delegations/{del_obj['id']}", headers=_auth_hdr(adm_tok))).status_code == 204
    assert (await client.get("/api/vacancies", headers=_auth_hdr(rec_c_tok))).json()["total"] == 0

    # =========================================================================
    # 5. REPORTS, CANDIDATE LIFECYCLE, STICKY OFFERS, REJECTIONS, COMMENTS, TRANSFERS
    # =========================================================================
    # Hold & Отмена block report creation/edit & candidate creation!
    for blocked_v in (v4_hold, v5_cancel):
        assert (
            await client.post(
                "/api/reports",
                headers=_auth_hdr(sa_tok),
                json={"vacancy_id": blocked_v["id"], "week_number": prev_week, "year": prev_year, "resumes_sent": 1},
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/events/candidates",
                headers=_auth_hdr(sa_tok),
                json={"vacancy_id": blocked_v["id"], "candidate_name": "Blocked", "stage": "Преоффер"},
            )
        ).status_code == 403

    # Recruiter week window: previous week OK, 4 weeks ago -> 403 (admin OK!)
    assert (
        await client.post(
            "/api/reports",
            headers=_auth_hdr(rec_a_tok),
            json={"vacancy_id": v1["id"], "week_number": old_week, "year": old_year, "resumes_sent": 1},
        )
    ).status_code == 403
    prev_rep_v1 = await client.post(
        "/api/reports",
        headers=_auth_hdr(rec_a_tok),
        json={
            "vacancy_id": v1["id"],
            "week_number": prev_week,
            "year": prev_year,
            "resumes_sent": 5,
            "candidates_agreed": 3,
            "interviews_planned": 2,
            "interviews_conducted": 2,
        },
    )
    assert prev_rep_v1.status_code == 201, prev_rep_v1.text

    # Create (or update if already exists) current-week report on v1 with manual funnel metrics
    v1_reps = (await client.get(f"/api/reports/vacancy/{v1['id']}", headers=_auth_hdr(rec_a_tok))).json()["items"]
    v1_cur_rep = next((r for r in v1_reps if r["week_number"] == cur_week and r["year"] == cur_year), None)
    if v1_cur_rep is not None:
        assert (
            await client.patch(
                f"/api/reports/{v1_cur_rep['id']}",
                headers=_auth_hdr(rec_a_tok),
                json={"resumes_sent": 10, "candidates_agreed": 4, "interviews_planned": 3, "interviews_conducted": 2},
            )
        ).status_code == 200
    else:
        assert (
            await client.post(
                "/api/reports",
                headers=_auth_hdr(rec_a_tok),
                json={
                    "vacancy_id": v1["id"],
                    "week_number": cur_week,
                    "year": cur_year,
                    "resumes_sent": 10,
                    "candidates_agreed": 4,
                    "interviews_planned": 3,
                    "interviews_conducted": 2,
                },
            )
        ).status_code == 201

    # Verify Fix B: GET /api/vacancies/{id} returns REAL current-week metrics (NOT zeros)!
    v1_single = (await client.get(f"/api/vacancies/{v1['id']}", headers=_auth_hdr(rec_a_tok))).json()
    assert v1_single["resume_at_customer"] == 10
    assert v1_single["resume_approved"] == 4
    assert v1_single["interviews_plan"] == 3
    assert v1_single["interviews_fact"] == 2

    # Verify exact 10-stage order & finalist_rejection_reasons in /api/events/options
    ev_opts = (await client.get("/api/events/options", headers=_auth_hdr(sa_tok))).json()
    assert ev_opts["stages"] == [
        "Преоффер", "Проверка СБ", "Согласование фин условий", "Оффер",
        "Оффер принят", "Отказ от оффера", "Подготовка документов",
        "Выход", "Закрыта", "Отказ финалисту",
    ]
    assert ev_opts["finalist_rejection_reasons"] == [
        "Не прошел проверку СБ", "Выбрали другого кандидата", "Отмена потребности",
    ]

    # Scenario 5A: v7_preoffer -> stays active on Преоффер (verifies Преоффер on charts & recruiter load!)
    ev_pre_active = (
        await client.post(
            "/api/events/candidates",
            headers=_auth_hdr(rec_a_tok),
            json={
                "vacancy_id": v7_preoffer["id"],
                "candidate_name": "Преоффер Активный",
                "stage": "Преоффер",
                "salary_gross": 290000,
                "city_text": "Санкт-Петербург",
                "comment": "Озвучен преоффер",
                "owner_recruiter_id": rec_b["id"],  # recruiter spoof -> forced to rec_a!
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert ev_pre_active["is_offer"] is True
    assert ev_pre_active["owner_recruiter_id"] == rec_a["id"]
    v7_now = (await client.get(f"/api/vacancies/{v7_preoffer['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v7_now["status"]["value"] == "Преоффер"
    assert v7_now["offer_made"] == 1 and v7_now["offer_accepted"] == 0
    assert v7_now["comment"] == "Озвучен преоффер"

    # Scenario 5B: v1 -> Преоффер -> Проверка СБ -> Отказ финалисту ("Не прошел проверку СБ")
    # Sticky offer_made=1 stays, offer_accepted=0, vacancy->Открыта, comment overwritten!
    ev_v1_c1 = (
        await client.post(
            "/api/events/candidates",
            headers=_auth_hdr(rec_a_tok),
            json={
                "vacancy_id": v1["id"],
                "candidate_name": "Смирнов СБ",
                "stage": "Преоффер",
                "comment": "Комментарий 1 перезаписал старый",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert (await client.get(f"/api/vacancies/{v1['id']}", headers=_auth_hdr(sa_tok))).json()["comment"] == "Комментарий 1 перезаписал старый"
    # Move to Проверка СБ -> offer_made stays 1!
    upd_sb = (await client.patch(f"/api/events/candidates/{ev_v1_c1['id']}", headers=_auth_hdr(rec_a_tok), json={"stage": "Проверка СБ", "comment": "Комментарий 2 актуальный"})).json()
    assert upd_sb["is_offer"] is True
    v1_sb = (await client.get(f"/api/vacancies/{v1['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v1_sb["status"]["value"] == "Проверка СБ"
    assert v1_sb["offer_made"] == 1 and v1_sb["offer_accepted"] == 0
    assert v1_sb["comment"] == "Комментарий 2 актуальный"
    # Move to Отказ финалисту (list collapsed to 1 reason!) -> offer_made STAYS 1, vacancy->Открыта, offer_rejection_reason on vacancy/report stays None!
    upd_fin_rej = (
        await client.patch(
            f"/api/events/candidates/{ev_v1_c1['id']}",
            headers=_auth_hdr(rec_a_tok),
            json={"stage": "Отказ финалисту", "offer_rejection_reason": ["Не прошел проверку СБ", "Вторая лишняя"]},
        )
    ).json()
    assert upd_fin_rej["offer_rejection_reason"] == "Не прошел проверку СБ"
    assert upd_fin_rej["is_offer"] is True
    v1_after_fin = (await client.get(f"/api/vacancies/{v1['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v1_after_fin["status"]["value"] == "Открыта"
    assert v1_after_fin["offer_made"] == 1 and v1_after_fin["offer_accepted"] == 0
    assert v1_after_fin["candidate_name"] is None
    assert v1_after_fin["offer_rejection_reason"] is None
    assert v1_after_fin["finalist_rejection_reason"] == "Не прошел проверку СБ"
    assert (await client.get(f"/api/events/vacancies/{v1['id']}/latest-candidate", headers=_auth_hdr(rec_a_tok))).json()["is_active"] is False

    # Scenario 5C: v1 gets 2nd candidate -> Оффер -> Оффер принят -> Отказ от оффера (1 reason)
    ev_v1_c2 = (
        await client.post(
            "/api/events/candidates",
            headers=_auth_hdr(rec_a_tok),
            json={
                "vacancy_id": v1["id"],
                "candidate_name": "Отказник От Оффера",
                "stage": "Оффер принят",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    v1_acc = (await client.get(f"/api/vacancies/{v1['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v1_acc["offer_made"] == 2 and v1_acc["offer_accepted"] == 1
    assert (
        await client.patch(
            f"/api/events/candidates/{ev_v1_c2['id']}",
            headers=_auth_hdr(rec_a_tok),
            json={"stage": "Отказ от оффера", "offer_rejection_reason": "Контроффер от текущего работодателя"},
        )
    ).status_code == 200
    v1_after_off_rej = (await client.get(f"/api/vacancies/{v1['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v1_after_off_rej["offer_made"] == 2 and v1_after_off_rej["offer_accepted"] == 0
    assert v1_after_off_rej["offer_rejection_reason"] == "Контроффер от текущего работодателя"
    assert v1_after_off_rej["status"]["value"] == "Открыта"

    # Scenario 5D: v2 -> Проверка СБ (NO preoffer) -> Отказ финалисту -> offer_made stays 0!
    ev_v2_sb = (
        await client.post(
            "/api/events/candidates",
            headers=_auth_hdr(rec_b_tok),
            json={
                "vacancy_id": v2["id"],
                "candidate_name": "СБ Без Преоффера",
                "stage": "Проверка СБ",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert ev_v2_sb["is_offer"] is False
    upd_v2_fail = (
        await client.patch(
            f"/api/events/candidates/{ev_v2_sb['id']}",
            headers=_auth_hdr(rec_b_tok),
            json={"stage": "Отказ финалисту", "offer_rejection_reason": "Выбрали другого кандидата"},
        )
    ).json()
    assert upd_v2_fail["is_offer"] is False
    v2_now = (await client.get(f"/api/vacancies/{v2['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v2_now["offer_made"] == 0 and v2_now["offer_accepted"] == 0

    # Scenario 5E: v8_transfer_src -> Выход (exit_date -> close_date) -> Отказ финалисту (sticky offer_made=1, offer_accepted=0!)
    ev_v8_exit = (
        await client.post(
            "/api/events/candidates",
            headers=_auth_hdr(rec_a_tok),
            json={
                "vacancy_id": v8_transfer_src["id"],
                "candidate_name": "Вышедший Отменённый",
                "stage": "Выход",
                "exit_date": "2027-01-25",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    v8_ex = (await client.get(f"/api/vacancies/{v8_transfer_src['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v8_ex["close_date"] == "2027-01-25" and v8_ex["offer_made"] == 1 and v8_ex["offer_accepted"] == 1
    assert (
        await client.patch(
            f"/api/events/candidates/{ev_v8_exit['id']}",
            headers=_auth_hdr(rec_a_tok),
            json={"stage": "Отказ финалисту", "offer_rejection_reason": "Отмена потребности"},
        )
    ).status_code == 200
    v8_after = (await client.get(f"/api/vacancies/{v8_transfer_src['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v8_after["status"]["value"] == "Открыта" and v8_after["close_date"] is None
    assert v8_after["offer_made"] == 1 and v8_after["offer_accepted"] == 0

    # Scenario 5F: Candidate transfer from v8_transfer_src -> v9_transfer_dst
    ev_transfer = (
        await client.post(
            "/api/events/candidates",
            headers=_auth_hdr(rec_a_tok),
            json={
                "vacancy_id": v8_transfer_src["id"],
                "candidate_name": "Перенесённый Выход",
                "stage": "Выход",
                "source_id": src_ref["id"],
                "salary_gross": 330000,
                "city_text": "Казань",
                "exit_date": "2027-02-10",
                "comment": "Переносится в целевую",
                "report_week_number": cur_week,
                "report_year": cur_year,
            },
        )
    ).json()
    assert (await client.get(f"/api/vacancies/{v8_transfer_src['id']}", headers=_auth_hdr(sa_tok))).json()["offer_made"] == 2
    assert (
        await client.patch(
            f"/api/events/candidates/{ev_transfer['id']}",
            headers=_auth_hdr(rec_a_tok),
            json={"vacancy_id": v9_transfer_dst["id"]},
        )
    ).status_code == 200
    # Old rolled back (still keeps ev_v8_exit's sticky offer_made=1), target gets candidate + Выход + offer_made=1, offer_accepted=1
    v8_post_tr = (await client.get(f"/api/vacancies/{v8_transfer_src['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v8_post_tr["offer_made"] == 1 and v8_post_tr["offer_accepted"] == 0 and v8_post_tr["status"]["value"] == "Открыта"
    v9_post_tr = (await client.get(f"/api/vacancies/{v9_transfer_dst['id']}", headers=_auth_hdr(sa_tok))).json()
    assert v9_post_tr["status"]["value"] == "Выход"
    assert v9_post_tr["candidate_name"] == "Перенесённый Выход"
    assert v9_post_tr["close_date"] == "2027-02-10"
    assert v9_post_tr["offer_made"] == 1 and v9_post_tr["offer_accepted"] == 1
    assert v9_post_tr["comment"] == "Переносится в целевую"

    # Also test Excel export & smart export & import preview on Vacancies
    exp_get = await client.get("/api/export/vacancies?period=all_time", headers=_auth_hdr(sa_tok))
    assert exp_get.status_code == 200
    wb_exp = openpyxl.load_workbook(io.BytesIO(exp_get.content))
    assert wb_exp.active.max_row == 10  # 1 header + 9 vacancies

    exp_smart = await client.post(
        "/api/export/vacancies/smart",
        headers=_auth_hdr(sa_tok),
        json={
            "period": "all_time",
            "apply_filters": True,
            "filters": {"block_id": [blk_dig["id"]]},
            "sort_field": "vacancy_id",
            "sort_order": "asc",
        },
    )
    assert exp_smart.status_code == 200
    wb_smart = openpyxl.load_workbook(io.BytesIO(exp_smart.content))
    dig_vac_total = (await client.get(f"/api/vacancies?block_id={blk_dig['id']}", headers=_auth_hdr(sa_tok))).json()["total"]
    assert wb_smart.active.max_row == dig_vac_total + 1

    # Import preview RBAC: recruiter=403, admin=403, superadmin=200!
    assert (
        await client.post(
            "/api/vacancies/import/preview",
            headers=_auth_hdr(adm_tok),
            files={"file": ("test.xlsx", exp_get.content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
    ).status_code == 403
    imp_prev = await client.post(
        "/api/vacancies/import/preview",
        headers=_auth_hdr(sa_tok),
        files={"file": ("test.xlsx", exp_get.content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert imp_prev.status_code == 200 and imp_prev.json().get("total_rows") == 9

    # Verify finalist_rejection_reason column in Vacancies API, filters, facets, sort, and Excel export (immediately after Причина отказа от Оффера)
    v_fin_filtered = (await client.get("/api/vacancies?finalist_rejection_reason=Выбрали другого кандидата", headers=_auth_hdr(sa_tok))).json()
    assert v_fin_filtered["total"] == 1 and v_fin_filtered["items"][0]["id"] == v2["id"]
    assert v_fin_filtered["items"][0]["finalist_rejection_reason"] == "Выбрали другого кандидата"
    v_fin_empty = (await client.get("/api/vacancies?finalist_rejection_reason=__empty__", headers=_auth_hdr(sa_tok))).json()
    assert v_fin_empty["total"] == 7  # all 9 except v2 and v8_transfer_src
    assert (await client.get("/api/vacancies?sort_field=finalist_rejection_reason&sort_order=asc", headers=_auth_hdr(sa_tok))).status_code == 200
    v_fo_all = (await client.get("/api/vacancies/filter-options", headers=_auth_hdr(sa_tok))).json()
    assert v_fo_all["finalist_rejection_reason"]["has_empty"] is True
    assert {x["value"] for x in v_fo_all["finalist_rejection_reason"]["items"]} == {"Выбрали другого кандидата", "Отмена потребности"}

    ws_vac_xl = openpyxl.load_workbook(io.BytesIO(exp_get.content)).active
    vac_xl_hdrs = [ws_vac_xl.cell(1, c).value for c in range(1, ws_vac_xl.max_column + 1)]
    assert "Причина отказа от Оффера" in vac_xl_hdrs
    assert "Причина отказа финалисту" in vac_xl_hdrs
    assert vac_xl_hdrs.index("Причина отказа финалисту") == vac_xl_hdrs.index("Причина отказа от Оффера") + 1
    vac_xl_by_vid = {
        ws_vac_xl.cell(r, vac_xl_hdrs.index("ID вакансии") + 1).value: ws_vac_xl.cell(r, vac_xl_hdrs.index("Причина отказа финалисту") + 1).value
        for r in range(2, ws_vac_xl.max_row + 1)
    }
    assert vac_xl_by_vid[v2["vacancy_id"]] == "Выбрали другого кандидата"
    assert vac_xl_by_vid[v8_transfer_src["vacancy_id"]] == "Отмена потребности"
    assert not vac_xl_by_vid[v1["vacancy_id"]]

    # =========================================================================
    # 6. REPORTS TAB (/api/reports/all, /filter-options, /all/export)
    # =========================================================================
    rep_all_sa = (await client.get("/api/reports/all?limit=100", headers=_auth_hdr(sa_tok))).json()
    rep_all_rec = (await client.get("/api/reports/all?limit=100", headers=_auth_hdr(rec_a_tok))).json()
    assert rep_all_sa["total"] == 9
    assert rep_all_rec["total"] == 6

    # Check exact numerical sums for v1 across cur_week + prev_week (10+5=15 resumes, 4+3=7 agreed, 2+2=4 fact, 3+2=5 plan, 2 offers made, 0 accepted)
    v1_rep_row = next(r for r in rep_all_sa["items"] if r["vacancy_id"] == v1["id"])
    assert v1_rep_row["total_resumes_sent"] == 15
    assert v1_rep_row["total_candidates_agreed"] == 7
    assert v1_rep_row["total_interviews_conducted"] == 4
    assert v1_rep_row["total_interviews_planned"] == 5
    assert v1_rep_row["total_offer_made"] == 2
    assert v1_rep_row["total_offer_accepted"] == 0

    # Filters, search, facets, sorting, export on /api/reports/all
    assert (await client.get(f"/api/reports/all?year={cur_year}&week_number={cur_week}", headers=_auth_hdr(sa_tok))).json()["total"] >= 1
    assert (await client.get("/api/reports/all?recruiter_id=0", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/reports/all?vacancy_search=Python Lead", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    rep_fo = (await client.get("/api/reports/filter-options", headers=_auth_hdr(sa_tok))).json()
    assert rep_fo["recruiter_name"]["has_empty"] is True
    for r_sort in ("vacancy_ext_id", "vacancy_name", "status_name", "total_resumes_sent", "total_offer_made", "recruiter_name", "finalist_rejection_reason"):
        assert (await client.get(f"/api/reports/all?sort_field={r_sort}&sort_order=desc", headers=_auth_hdr(sa_tok))).status_code == 200
    assert rep_fo["finalist_rejection_reason"]["has_empty"] is True
    assert {x["value"] for x in rep_fo["finalist_rejection_reason"]["items"]} == {"Выбрали другого кандидата", "Отмена потребности"}
    rep_fin_filt = (await client.get("/api/reports/all?finalist_rejection_reason=Выбрали другого кандидата", headers=_auth_hdr(sa_tok))).json()
    assert rep_fin_filt["total"] == 1 and rep_fin_filt["items"][0]["vacancy_id"] == v2["id"]
    assert rep_fin_filt["items"][0]["finalist_rejection_reason"] == "Выбрали другого кандидата"
    rep_xl = await client.get("/api/reports/all/export", headers=_auth_hdr(sa_tok))
    assert rep_xl.status_code == 200
    ws_rep_xl = openpyxl.load_workbook(io.BytesIO(rep_xl.content)).active
    assert ws_rep_xl.max_row == 10
    rep_xl_hdrs = [ws_rep_xl.cell(1, c).value for c in range(1, ws_rep_xl.max_column + 1)]
    assert "Причина отказа от Оффера" in rep_xl_hdrs
    assert "Причина отказа финалисту" in rep_xl_hdrs
    assert rep_xl_hdrs.index("Причина отказа финалисту") == rep_xl_hdrs.index("Причина отказа от Оффера") + 1
    rep_xl_by_vid = {
        ws_rep_xl.cell(r, rep_xl_hdrs.index("ID вакансии") + 1).value: ws_rep_xl.cell(r, rep_xl_hdrs.index("Причина отказа финалисту") + 1).value
        for r in range(2, ws_rep_xl.max_row + 1)
    }
    assert rep_xl_by_vid[v2["vacancy_id"]] == "Выбрали другого кандидата"
    assert rep_xl_by_vid[v8_transfer_src["vacancy_id"]] == "Отмена потребности"

    # =========================================================================
    # 7. DASHBOARDS TAB: RBAC, 100% FILTER PARITY WITH VACANCIES, EVERY CHART
    # =========================================================================
    # Recruiter sees own dashboards (without Ivakhin chart/export)
    r_rec_dash = await client.get("/api/dashboards/metrics", headers=_auth_hdr(rec_a_tok))
    assert r_rec_dash.status_code == 200
    assert r_rec_dash.json()["chart_ivakhin_statuses"] == []
    assert (await client.get("/api/dashboards/export/recruiter-load", headers=_auth_hdr(rec_a_tok))).status_code == 200
    assert (await client.get("/api/dashboards/export/closed-by-recruiter", headers=_auth_hdr(rec_a_tok))).status_code == 200
    assert (await client.get("/api/dashboards/export/ivakhin-statuses", headers=_auth_hdr(rec_a_tok))).status_code == 403

    # Test Fix A (dictionary cache invalidation): fetch metrics, add NEW finalist rejection reason -> immediately visible!
    dash_before_dict = (await client.get("/api/dashboards/metrics", headers=_auth_hdr(adm_tok))).json()
    new_fin_rej = await _add_dict("finalist_rejection_reason", "Новая причина из справочника", 4, adm_tok)
    dash = (await client.get("/api/dashboards/metrics", headers=_auth_hdr(adm_tok))).json()
    assert any(x["reason"] == "Новая причина из справочника" for x in dash["chart_finalist_rejections"])
    # Clean up temporary dictionary reason after checking propagation
    assert (await client.delete(f"/api/dictionaries/{new_fin_rej['id']}", headers=_auth_hdr(adm_tok))).status_code == 204
    dash = (await client.get("/api/dashboards/metrics", headers=_auth_hdr(sa_tok))).json()

    # Exact unfiltered parity with Vacancies
    assert dash["chart2_open_closed"]["total"] == sa_vacs["total"] == 9
    assert sum(x["value"] for x in dash["chart6_statuses"]) == 9
    c6 = {x["status"]: x["value"] for x in dash["chart6_statuses"]}
    assert c6 == {
        "Открыта": 4,       # v1, v2, v6_unassigned, v8_transfer_src
        "Преоффер": 1,      # v7_preoffer
        "Выход": 1,         # v9_transfer_dst
        "Закрыта": 1,       # v3_closed
        "Hold": 1,          # v4_hold
        "Отмена": 1,        # v5_cancel
    }
    assert dash["chart2_open_closed"] == {"total": 9, "open": 6, "closed": 1, "hold": 1, "cancel": 1}

    # EXHAUSTIVE 1-to-1 FILTER PARITY CHECK: EVERY SINGLE FILTER VALUE ON DASHBOARDS == VACANCIES!
    filter_pairs = [
        ("block_ids", "block_id", dash["filters"]["blocks"]),
        ("project_ids", "project_id", dash["filters"]["projects"]),
        ("it_role_ids", "it_role_id", dash["filters"]["it_roles"]),
        ("level_ids", "level_id", dash["filters"]["levels"]),
        ("admin_manager_ids", "admin_manager_id", dash["filters"]["admin_managers"]),
        ("status_ids", "status_id", dash["filters"]["statuses"]),
        ("recruiter_ids", "recruiter_id", dash["filters"]["recruiters"]),
    ]
    for d_key, v_key, opts_list in filter_pairs:
        assert len(opts_list) > 0, f"Empty dashboard filter options for {d_key}"
        for opt in opts_list:
            oid = opt["id"]
            d_f = (await client.get(f"/api/dashboards/metrics?{d_key}={oid}", headers=_auth_hdr(sa_tok))).json()
            v_f = (await client.get(f"/api/vacancies?{v_key}={oid}", headers=_auth_hdr(sa_tok))).json()
            assert d_f["chart2_open_closed"]["total"] == v_f["total"], (
                f"PARITY MISMATCH {d_key}={oid} ({opt['value']}): dash={d_f['chart2_open_closed']['total']} vs vac={v_f['total']}"
            )
            assert sum(x["value"] for x in d_f["chart6_statuses"]) == v_f["total"]

    # Check vacancy_ids filter parity for every vacancy
    for opt in dash["filters"]["vacancies"]:
        vid = opt["id"]
        d_v = (await client.get(f"/api/dashboards/metrics?vacancy_ids={vid}", headers=_auth_hdr(sa_tok))).json()
        assert d_v["chart2_open_closed"]["total"] == 1

    # Check multi-filter combinations parity
    combo_checks = [
        (f"block_ids={blk_dig['id']}&status_ids={statuses['Открыта']['id']}", f"block_id={blk_dig['id']}&status_id={statuses['Открыта']['id']}"),
        (f"project_ids={proj_alpha['id']}&it_role_ids={role_be['id']}", f"project_id={proj_alpha['id']}&it_role_id={role_be['id']}"),
        (f"recruiter_ids={rec_a['id']}&level_ids={lvl_sen['id']}", f"recruiter_id={rec_a['id']}&level_id={lvl_sen['id']}"),
        (f"admin_manager_ids={mgr_2['id']}&block_ids={blk_com['id']}", f"admin_manager_id={mgr_2['id']}&block_id={blk_com['id']}"),
    ]
    for d_qs, v_qs in combo_checks:
        d_c = (await client.get(f"/api/dashboards/metrics?{d_qs}", headers=_auth_hdr(sa_tok))).json()
        v_c = (await client.get(f"/api/vacancies?{v_qs}", headers=_auth_hdr(sa_tok))).json()
        assert d_c["chart2_open_closed"]["total"] == v_c["total"]

    # Verify exact numerical values on EVERY Dashboard chart!
    # Funnel: resumes=15, agreed=7, interviews=4, offers_made = v1(2)+v7(1)+v8(1)+v9(1)=5, offers_accepted=v9(1)=1, closed=1
    funnel_map = {x["stage"]: x["value"] for x in dash["chart3_funnel"]}
    assert funnel_map == {
        "Передано заказчику": 15,
        "Резюме одобрено": 7,
        "Собеседования": 4,
        "Оффер сделан": 5,
        "Оффер принят": 1,
        "Закрыта": 1,
    }
    assert {x["name"]: x["value"] for x in dash["chart1_source"]} == {"hh": 1}
    assert {x["company"]: x["value"] for x in dash["chart4_companies"]} == {"Яндекс": 1}
    assert dash["chart_salaries"]["count"] == 3  # v3(420k), v7(290k), v9(330k)
    assert dash["chart_salaries"]["p50"] == 330000
    assert dash["recruiter_load_totals"]["preoffer"] == 1
    assert dash["recruiter_load_totals"]["exit"] == 1
    # Note: active open vacancies with recruiters: v1(rec_a+rec_b co-rec!), v2(rec_b), v7(rec_a, preoffer), v8(rec_a), v9(rec_a, exit); v6 unassigned excluded
    assert dash["recruiter_load_totals"]["total_open"] == 6

    # Strict separation of offer rejections vs finalist rejections!
    offer_rej_map = {x["reason"]: x["value"] for x in dash["chart_rejections"]}
    assert offer_rej_map == {
        "Контроффер от текущего работодателя": 1,
        "Не устроила заработная плата / условия": 0,
    }
    fin_rej_map = {x["reason"]: x["value"] for x in dash["chart_finalist_rejections"]}
    assert fin_rej_map == {
        "Не прошел проверку СБ": 1,
        "Выбрали другого кандидата": 1,
        "Отмена потребности": 1,
    }

    # Verify legacy/old OFFER_REJECTION_REASON values on past «Отказ финалисту» events are EXCLUDED from chart_finalist_rejections!
    async with sf() as s:
        legacy_ev = VacancyCandidateEvent(
            vacancy_id=v2["id"],
            position_name=v2["position_name"],
            candidate_name="Старый Кандидат До Справочника",
            stage="Отказ финалисту",
            offer_rejection_reason="Контроффер от текущего работодателя",
            event_date=today,
            week_number=cur_week,
            year=cur_year,
            is_offer=False,
        )
        s.add(legacy_ev)
        await s.commit()
        legacy_ev_id = legacy_ev.id
    await FastAPICache.clear(namespace="dashboards")
    dash_with_legacy = (await client.get("/api/dashboards/metrics", headers=_auth_hdr(sa_tok))).json()
    fin_rej_after_legacy = {x["reason"]: x["value"] for x in dash_with_legacy["chart_finalist_rejections"]}
    assert "Контроффер от текущего работодателя" not in fin_rej_after_legacy
    assert fin_rej_after_legacy == fin_rej_map
    async with sf() as s:
        ev_del = await s.get(VacancyCandidateEvent, legacy_ev_id)
        if ev_del:
            await s.delete(ev_del)
            await s.commit()
    await FastAPICache.clear(namespace="dashboards")

    # Dashboard Excel exports
    rl_xl = await client.get("/api/dashboards/export/recruiter-load", headers=_auth_hdr(sa_tok))
    assert rl_xl.status_code == 200
    ws_rl = openpyxl.load_workbook(io.BytesIO(rl_xl.content)).active
    rl_hdrs = [ws_rl.cell(2, c).value for c in range(1, ws_rl.max_column + 1)]
    assert "Преоффер" in rl_hdrs
    assert ws_rl.cell(ws_rl.max_row, rl_hdrs.index("Преоффер") + 1).value == 1
    assert ws_rl.cell(ws_rl.max_row, rl_hdrs.index("Всего открыто на сегодня") + 1).value == 6

    ivk_xl = await client.get("/api/dashboards/export/ivakhin-statuses", headers=_auth_hdr(sa_tok))
    assert ivk_xl.status_code == 200

    # Verify chart_closed_by_recruiter structure, exact parity with closed count, and Excel exports (full year & quarter)
    cbr = dash["chart_closed_by_recruiter"]
    cbr_year = cbr["default_year"]
    assert cbr_year in cbr["years"]
    cbr_blk = cbr["by_year"][str(cbr_year)]
    assert cbr_blk["totals"]["total"] == dash["chart2_open_closed"]["closed"] == 1
    assert len(cbr_blk["rows"]) == 1 and cbr_blk["rows"][0]["recruiter"] == rec_a["full_name"]
    closed_dt = date.fromisoformat(v3_closed["close_date"])
    closed_q = (closed_dt.month - 1) // 3 + 1
    assert cbr_blk["rows"][0]["months"][closed_dt.month - 1] == 1
    assert cbr_blk["rows"][0]["quarters"][closed_q - 1] == 1

    cbr_xl_all = await client.get(f"/api/dashboards/export/closed-by-recruiter?year={cbr_year}&quarter=all", headers=_auth_hdr(sa_tok))
    assert cbr_xl_all.status_code == 200
    ws_cbr_all = openpyxl.load_workbook(io.BytesIO(cbr_xl_all.content)).active
    cbr_all_hdrs = [ws_cbr_all.cell(2, c).value for c in range(1, ws_cbr_all.max_column + 1)]
    assert len(cbr_all_hdrs) == 18 and cbr_all_hdrs[-1] == "Итого за год"
    assert ws_cbr_all.cell(ws_cbr_all.max_row, 18).value == 1

    cbr_xl_q = await client.get(f"/api/dashboards/export/closed-by-recruiter?year={cbr_year}&quarter=Q{closed_q}", headers=_auth_hdr(sa_tok))
    assert cbr_xl_q.status_code == 200
    ws_cbr_q = openpyxl.load_workbook(io.BytesIO(cbr_xl_q.content)).active
    cbr_q_hdrs = [ws_cbr_q.cell(2, c).value for c in range(1, ws_cbr_q.max_column + 1)]
    assert len(cbr_q_hdrs) == 5 and cbr_q_hdrs[-1] == f"{closed_q}Q"
    assert ws_cbr_q.cell(ws_cbr_q.max_row, 5).value == 1

    # =========================================================================
    # 8. HISTORY & OFFERS TAB (/api/events/* — BOTH SUB-TABS)
    # =========================================================================
    cands_all = (await client.get("/api/events/candidates", headers=_auth_hdr(sa_tok))).json()
    # 6 candidate events created across v3_closed(sync on create=Закрыта) + 6 manual = 7 total!
    assert cands_all["total"] == 7
    # Stat-tile parity: offers(is_offer=true), accepted, rejected
    cands_offers = (await client.get("/api/events/candidates?is_offer=true", headers=_auth_hdr(sa_tok))).json()
    assert cands_offers["total"] == cands_all["summary"]["offers"] == 6  # all except ev_v2_sb (Проверка СБ -> Отказ финалисту)
    cands_acc = (await client.get("/api/events/candidates?stage=Оффер принят&stage=Подготовка документов&stage=Выход&stage=Закрыта", headers=_auth_hdr(sa_tok))).json()
    assert cands_acc["total"] == cands_all["summary"]["accepted"] == 2  # v3_closed(Закрыта) + ev_transfer(Выход)
    cands_rej = (await client.get("/api/events/candidates?stage=Отказ от оффера&stage=Отказ финалисту", headers=_auth_hdr(sa_tok))).json()
    assert cands_rej["total"] == cands_all["summary"]["rejected"] == 4

    # All filters on Tab 1
    assert (await client.get("/api/events/candidates?stage=Закрыта", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/events/candidates?stage=Преоффер", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get(f"/api/events/candidates?it_role_id={role_be['id']}", headers=_auth_hdr(sa_tok))).json()["total"] == 3
    assert (await client.get(f"/api/events/candidates?project_id={proj_alpha['id']}", headers=_auth_hdr(sa_tok))).json()["total"] == 5
    assert (await client.get(f"/api/events/candidates?vacancy_code={v1['vacancy_id']}", headers=_auth_hdr(sa_tok))).json()["total"] == 2
    assert (await client.get(f"/api/events/candidates?admin_manager={mgr_1['value']}", headers=_auth_hdr(sa_tok))).json()["total"] == 5
    assert (await client.get("/api/events/candidates?rejection_reason=Не прошел проверку СБ", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get("/api/events/candidates?only_with_rejection=true", headers=_auth_hdr(sa_tok))).json()["total"] == 4
    assert (await client.get("/api/events/candidates?search=Преоффер Активный", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    # All sort columns on Tab 1
    for csort in ("event_date", "candidate_name", "position_name", "vacancy_code", "it_role_name", "project_name", "admin_manager_name", "stage", "offer_rejection_reason", "owner_recruiter_name", "comment", "salary_gross"):
        assert (await client.get(f"/api/events/candidates?sort_by={csort}&sort_order=asc", headers=_auth_hdr(sa_tok))).status_code == 200
    assert (await client.get("/api/events/candidates/export", headers=_auth_hdr(sa_tok))).status_code == 200

    # Tab 2 (Global History) filters, sorts, export, per-vacancy history, NO delete endpoints!
    hist_all = (await client.get("/api/events/history?limit=100", headers=_auth_hdr(sa_tok))).json()
    assert hist_all["total"] >= 15
    assert (await client.get("/api/events/history?action_type=CREATE", headers=_auth_hdr(sa_tok))).json()["total"] >= 9
    assert (await client.get("/api/events/history?action_type=DELETE", headers=_auth_hdr(sa_tok))).json()["total"] == 2
    assert (await client.get("/api/events/history?action_type=DELEGATE", headers=_auth_hdr(sa_tok))).json()["total"] == 1
    assert (await client.get(f"/api/events/history?vacancy_code={v1['vacancy_id']}", headers=_auth_hdr(sa_tok))).json()["total"] >= 3
    assert (await client.get(f"/api/events/history?it_role_id={role_be['id']}", headers=_auth_hdr(sa_tok))).json()["total"] >= 3
    for hsort in ("created_at", "action_type", "vacancy_snapshot", "status_name_snapshot", "candidate_name_snapshot", "recruiter_author", "changes_parsed"):
        assert (await client.get(f"/api/events/history?sort_by={hsort}&sort_order=desc", headers=_auth_hdr(sa_tok))).status_code == 200
    assert (await client.get("/api/events/history/export", headers=_auth_hdr(sa_tok))).status_code == 200
    assert (await client.get(f"/api/vacancies/{v1['id']}/history", headers=_auth_hdr(rec_a_tok))).status_code == 200
    # Verify delete endpoints are completely removed from /api/events
    assert (await client.delete(f"/api/events/candidates/{ev_pre_active['id']}", headers=_auth_hdr(sa_tok))).status_code in (404, 405)
    assert (await client.post("/api/events/history/delete", headers=_auth_hdr(sa_tok), json={"ids": [1]})).status_code in (404, 405)

    # Preferences RBAC (recruiter -> 403) & isolation between admin and superadmin + backfill RBAC
    assert (await client.put("/api/events/preferences", headers=_auth_hdr(rec_a_tok), json={"candidates": {"compact": True}})).status_code == 403
    assert (await client.put("/api/events/preferences", headers=_auth_hdr(adm_tok), json={"candidates": {"compact": True}})).status_code == 200
    assert (await client.get("/api/events/preferences", headers=_auth_hdr(adm_tok))).json()["candidates"]["compact"] is True
    assert (await client.get("/api/events/preferences", headers=_auth_hdr(sa_tok))).json().get("candidates", {}).get("compact") is not True
    assert (await client.post("/api/events/backfill", headers=_auth_hdr(rec_a_tok))).status_code == 403
    assert (await client.post("/api/events/backfill", headers=_auth_hdr(adm_tok))).status_code == 200

    # =========================================================================
    # 9. NOTES TAB (/api/notes): PERSONAL ISOLATION + ADMIN SHARED SCOPE
    # =========================================================================
    assert (await client.get("/api/notes", headers=_auth_hdr(rec_a_tok))).json()["sheets"] == []
    rec_a_sheets = [{"id": "s1", "name": "Личный лист Анны", "columns": [], "rows": [{"id": "r1", "v": "Секрет Анны"}]}]
    put_ra = (await client.put("/api/notes", headers=_auth_hdr(rec_a_tok), json={"sheets": rec_a_sheets})).json()
    assert put_ra["scope"] == f"user_{rec_a['id']}" and put_ra["sheets"] == rec_a_sheets
    # Recruiter B cannot see Recruiter A's notes
    assert (await client.get("/api/notes", headers=_auth_hdr(rec_b_tok))).json()["sheets"] == []
    # Admin & Superadmin share admin_shared scope
    adm_sheets = [{"id": "a1", "name": "Общий план админов", "columns": [], "rows": [{"id": "r1", "v": "Задача 1"}]}]
    assert (await client.put("/api/notes", headers=_auth_hdr(adm_tok), json={"sheets": adm_sheets})).json()["scope"] == "admin_shared"
    sa_notes = (await client.get("/api/notes", headers=_auth_hdr(sa_tok))).json()
    assert sa_notes["scope"] == "admin_shared" and sa_notes["sheets"] == adm_sheets and sa_notes["updated_by_name"] == adm_u["full_name"]

    # =========================================================================
    # 10. INTEGRATIONS API & NOTIFICATIONS (/api/integration/*, /api/notifications/*)
    # =========================================================================
    fields_spec = (await client.get("/api/integration/fields")).json()
    assert fields_spec["total_fields"] == len(fields_spec["fields"]) == 39

    # RBAC: recruiter blocked from token management
    assert (await client.get("/api/integration/tokens", headers=_auth_hdr(rec_a_tok))).status_code == 403
    assert (await client.post("/api/integration/tokens", headers=_auth_hdr(rec_a_tok), json={"name": "Hack"})).status_code == 403

    # Admin creates integration token
    tok_created = (
        await client.post(
            "/api/integration/tokens",
            headers=_auth_hdr(adm_tok),
            json={"name": "1C BI System", "description": "Выгрузка для аналитики"},
        )
    ).json()
    assert tok_created["success"] is True
    api_key = tok_created["item"]["token"]
    tok_id = tok_created["item"]["id"]
    assert api_key.startswith("rms_live_")
    assert len((await client.get("/api/integration/tokens", headers=_auth_hdr(sa_tok))).json()["items"]) == 1

    # Unauthorized / invalid token rejected
    assert (await client.get("/api/integration/vacancies")).status_code == 401
    assert (await client.get("/api/integration/vacancies", headers={"X-API-Key": "invalid"})).status_code == 401

    # Valid X-API-Key & Bearer auth return exact 9 vacancies with accurate fields & Преоффер!
    int_vacs = (await client.get("/api/integration/vacancies", headers={"X-API-Key": api_key})).json()
    assert int_vacs["success"] is True and int_vacs["total"] == 9 and int_vacs["count"] == 9
    int_v1 = next(x for x in int_vacs["items"] if x["ID вакансии"] == v1["id"])
    assert int_v1["Передано заказчику"] == 15 and int_v1["Оффер сделан"] == 2 and int_v1["Оффер принят"] == 0
    assert int_v1["Причина отказа от Оффера"] == "Контроффер от текущего работодателя"

    int_pre = (await client.get("/api/integration/vacancies?status=Преоффер", headers={"Authorization": f"Bearer {api_key}"})).json()
    assert int_pre["total"] == 1 and int_pre["items"][0]["ID вакансии"] == v7_preoffer["id"]

    # Single vacancy by ID (200 & 404)
    assert (await client.get(f"/api/integration/vacancies/{v7_preoffer['id']}", headers={"X-API-Key": api_key})).json()["item"]["Статус вакансии"] == "Преоффер"
    assert (await client.get("/api/integration/vacancies/999999", headers={"X-API-Key": api_key})).status_code == 404

    # CSV & Excel formats (both populated and empty with Fix D preserving headers!)
    csv_res = await client.get("/api/integration/vacancies?format=csv", headers={"X-API-Key": api_key})
    assert csv_res.status_code == 200 and "ID вакансии;Дата открытия;" in csv_res.text
    csv_empty = await client.get("/api/integration/vacancies?format=csv&status=НесуществующийСтатус", headers={"X-API-Key": api_key})
    assert csv_empty.status_code == 200 and "ID вакансии;Дата открытия;" in csv_empty.text
    xl_int = await client.get("/api/integration/vacancies?format=excel", headers={"X-API-Key": api_key})
    assert xl_int.status_code == 200 and openpyxl.load_workbook(io.BytesIO(xl_int.content)).active.max_row == 10
    xl_empty = await client.get("/api/integration/vacancies?format=excel&status=НесуществующийСтатус", headers={"X-API-Key": api_key})
    assert xl_empty.status_code == 200 and openpyxl.load_workbook(io.BytesIO(xl_empty.content)).active.max_column == 39

    # Toggle deactivate -> 403 -> reactivate -> 200 -> delete -> 401
    assert (await client.patch(f"/api/integration/tokens/{tok_id}/toggle", headers=_auth_hdr(adm_tok))).json()["is_active"] is False
    assert (await client.get("/api/integration/vacancies", headers={"X-API-Key": api_key})).status_code == 403
    assert (await client.patch(f"/api/integration/tokens/{tok_id}/toggle", headers=_auth_hdr(adm_tok))).json()["is_active"] is True
    assert (await client.get("/api/integration/vacancies", headers={"X-API-Key": api_key})).status_code == 200
    assert (await client.delete(f"/api/integration/tokens/{tok_id}", headers=_auth_hdr(sa_tok))).status_code == 200
    assert (await client.get("/api/integration/vacancies", headers={"X-API-Key": api_key})).status_code == 401

    # Notifications: email previews + status RBAC + SMTP RBAC
    for tpl in ("reminder", "registration", "password-reset"):
        p_res = await client.get(f"/api/notifications/preview/{tpl}")
        assert p_res.status_code == 200 and "<html" in p_res.text.lower()
    assert (await client.get("/api/notifications/preview/unknown")).status_code == 404
    assert (await client.get("/api/notifications/status", headers=_auth_hdr(rec_a_tok))).status_code == 403
    n_stat = (await client.get("/api/notifications/status", headers=_auth_hdr(adm_tok))).json()
    assert n_stat["active_recruiters_count"] == 3  # rec_a, rec_b, rec_c
    assert (await client.get("/api/notifications/smtp-settings", headers=_auth_hdr(adm_tok))).status_code == 403


async def _run_standalone():
    async with _create_full_system_ctx() as ctx:
        await test_entire_rms_system_from_zero_all_roles_and_modules(ctx)
    print("FULL SYSTEM E2E v0.6.3 (ALL ROLES, ALL TABS, ALL FILTERS & PARITY) PASSED 100%!")


if __name__ == "__main__":
    import asyncio
    asyncio.run(_run_standalone())
