"""
Комплексные тесты жизненного цикла статусов вакансий и блокировки причин отказа
в «Редактировании вакансии» для всех ролей (RECRUITER, ADMIN, SUPERADMIN).
"""
from datetime import date, timedelta
import os
import tempfile
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend

from server import app
from database import Base, get_db
from auth import get_password_hash, create_access_token
from models import (
    User,
    UserRole,
    Dictionary,
    DictionaryType,
    Vacancy,
    VacancyCandidateEvent,
)


@pytest_asyncio.fixture
async def lifecycle_ctx():
    FastAPICache.init(InMemoryBackend(), prefix="test-lifecycle")
    fd, db_path = tempfile.mkstemp(prefix="rms_lifecycle_", suffix=".db")
    os.close(fd)
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", echo=False)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    async with SessionLocal() as db:
        statuses = {}
        for name in [
            "Открыта",
            "Hold",
            "Отмена",
            "Закрыта",
            "Преоффер",
            "Проверка СБ",
            "Согласование фин условий",
            "Оффер",
            "Оффер принят",
            "Подготовка документов",
            "Выход",
        ]:
            d = Dictionary(type=DictionaryType.VACANCY_STATUS, value=name)
            db.add(d)
            statuses[name] = d

        proj = Dictionary(type=DictionaryType.PROJECT, value="Проект Тест")
        role = Dictionary(type=DictionaryType.IT_ROLE, value="Python Dev")
        src_hh = Dictionary(type=DictionaryType.SOURCE, value="hh")
        src_int = Dictionary(type=DictionaryType.SOURCE, value="внутренний перевод")
        itr_borup = Dictionary(type=DictionaryType.INTERNAL_TRANSFER, value="БОРУП.Перевод из ГК")
        itr_rtk = Dictionary(type=DictionaryType.INTERNAL_TRANSFER, value="Перевод внутри РТК ИТ")
        itr_inactive = Dictionary(type=DictionaryType.INTERNAL_TRANSFER, value="Архивный перевод", is_active=False)
        db.add_all([proj, role, src_hh, src_int, itr_borup, itr_rtk, itr_inactive])

        sa = User(
            email="sa@test.local",
            full_name="Суперадмин Тест",
            hashed_password=get_password_hash("TestPass123!"),
            role=UserRole.SUPERADMIN,
            is_active=True,
        )
        adm = User(
            email="adm@test.local",
            full_name="Админ Тест",
            hashed_password=get_password_hash("TestPass123!"),
            role=UserRole.ADMIN,
            is_active=True,
        )
        rec = User(
            email="rec@test.local",
            full_name="Рекрутер Тест",
            hashed_password=get_password_hash("TestPass123!"),
            role=UserRole.RECRUITER,
            is_active=True,
        )
        db.add_all([sa, adm, rec])
        await db.commit()

        status_ids = {name: d.id for name, d in statuses.items()}
        user_ids = {"sa": sa.id, "adm": adm.id, "rec": rec.id}
        headers = {
            "sa": {"Authorization": f"Bearer {create_access_token({'sub': sa.email, 'role': sa.role.value})}"},
            "adm": {"Authorization": f"Bearer {create_access_token({'sub': adm.email, 'role': adm.role.value})}"},
            "rec": {"Authorization": f"Bearer {create_access_token({'sub': rec.email, 'role': rec.role.value})}"},
        }

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield {
            "client": client,
            "SessionLocal": SessionLocal,
            "status_ids": status_ids,
            "user_ids": user_ids,
            "headers": headers,
            "proj_id": proj.id,
            "role_id": role.id,
            "src_hh_id": src_hh.id,
            "src_int_id": src_int.id,
            "itr_borup_id": itr_borup.id,
            "itr_rtk_id": itr_rtk.id,
            "itr_inactive_id": itr_inactive.id,
        }

    app.dependency_overrides.clear()
    await engine.dispose()
    if os.path.exists(db_path):
        os.remove(db_path)


@pytest.mark.asyncio
@pytest.mark.parametrize("actor", ["rec", "adm"])
async def test_non_superadmin_create_status_and_rejection_rules(lifecycle_ctx, actor):
    client = lifecycle_ctx["client"]
    hdr = lifecycle_ctx["headers"][actor]
    st = lifecycle_ctx["status_ids"]

    # Можно создать в Открыта, Hold, Отмена; переданные причины отказа игнорируются
    for ok_st in ("Открыта", "Hold", "Отмена"):
        r = await client.post(
            "/api/vacancies",
            headers=hdr,
            json={
                "position_name": f"Dev {ok_st}",
                "status_id": st[ok_st],
                "recruiter_id": lifecycle_ctx["user_ids"]["rec"],
                "offer_rejection_reason": "Не должна сохраниться",
                "finalist_rejection_reason": "Не должна сохраниться",
            },
        )
        assert r.status_code == 201, r.text
        data = r.json()
        assert data["status_id"] == st[ok_st]
        assert data["offer_rejection_reason"] is None
        assert data["finalist_rejection_reason"] is None

    # Нельзя создать в Закрыта или кандидатском этапе
    for bad_st in ("Закрыта", "Преоффер", "Проверка СБ", "Оффер", "Выход"):
        r = await client.post(
            "/api/vacancies",
            headers=hdr,
            json={
                "position_name": f"Bad {bad_st}",
                "status_id": st[bad_st],
                "recruiter_id": lifecycle_ctx["user_ids"]["rec"],
            },
        )
        assert r.status_code == 400, f"{actor} created vacancy with {bad_st}: {r.status_code} {r.text}"


@pytest.mark.asyncio
@pytest.mark.parametrize("actor", ["rec", "adm"])
async def test_non_superadmin_open_hold_cancel_closed_transitions(lifecycle_ctx, actor):
    client = lifecycle_ctx["client"]
    hdr = lifecycle_ctx["headers"][actor]
    st = lifecycle_ctx["status_ids"]

    # 1. Создаём вакансию в «Открыта»
    r_cr = await client.post(
        "/api/vacancies",
        headers=hdr,
        json={"position_name": "Backend Dev", "status_id": st["Открыта"], "recruiter_id": lifecycle_ctx["user_ids"]["rec"]},
    )
    assert r_cr.status_code == 201
    vid = r_cr.json()["id"]

    # Из «Открыта» нельзя вручную поставить Закрыта, кандидатский этап или очистить статус
    for bad_target in (st["Закрыта"], st["Проверка СБ"], st["Оффер"], None):
        r = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": bad_target})
        assert r.status_code == 400, f"Expected 400 for Открыта -> {bad_target}, got {r.status_code}"

    # Из «Открыта» можно перевести в «Hold»
    r_hold = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": st["Hold"]})
    assert r_hold.status_code == 200, r_hold.text
    assert r_hold.json()["status_id"] == st["Hold"]

    # Из «Hold» нельзя поставить Закрыта, кандидатский этап или очистить
    for bad_target in (st["Закрыта"], st["Оффер"], None):
        r = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": bad_target})
        assert r.status_code == 400

    # Из «Hold» можно поднять обратно в «Открыта»!
    r_open = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": st["Открыта"]})
    assert r_open.status_code == 200, r_open.text
    assert r_open.json()["status_id"] == st["Открыта"]

    # Из «Hold» также можно перевести в «Отмена»
    assert (await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": st["Hold"]})).status_code == 200
    r_cancel = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": st["Отмена"]})
    assert r_cancel.status_code == 200, r_cancel.text
    assert r_cancel.json()["status_id"] == st["Отмена"]

    # Из «Отмена» воскресить или поменять статус нельзя!
    for bad_target in (st["Открыта"], st["Hold"], st["Закрыта"], st["Проверка СБ"], None):
        r = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": bad_target})
        assert r.status_code == 400, f"Expected 400 for Отмена -> {bad_target}, got {r.status_code}"

    # Но редактировать другие поля (без смены статуса) можно
    r_upd_other = await client.patch(
        f"/api/vacancies/{vid}",
        headers=hdr,
        json={"status_id": st["Отмена"], "team_lead_text": "Иванов Тимлид"},
    )
    assert r_upd_other.status_code == 200, r_upd_other.text
    assert r_upd_other.json()["team_lead_text"] == "Иванов Тимлид"


@pytest.mark.asyncio
@pytest.mark.parametrize("actor", ["rec", "adm"])
async def test_active_candidate_blocks_manual_status_until_rejected(lifecycle_ctx, actor):
    client = lifecycle_ctx["client"]
    hdr = lifecycle_ctx["headers"][actor]
    st = lifecycle_ctx["status_ids"]

    r_cr = await client.post(
        "/api/vacancies",
        headers=hdr,
        json={"position_name": "QA Lead", "status_id": st["Открыта"], "recruiter_id": lifecycle_ctx["user_ids"]["rec"]},
    )
    assert r_cr.status_code == 201
    vid = r_cr.json()["id"]

    # Добавляем кандидата на этап «Проверка СБ» через карточку кандидата
    r_ev = await client.post(
        "/api/events/candidates",
        headers=hdr,
        json={
            "vacancy_id": vid,
            "candidate_name": "Петров Пётр",
            "stage": "Проверка СБ",
            "sync_vacancy_card": True,
        },
    )
    assert r_ev.status_code == 201, r_ev.text
    ev_id = r_ev.json()["id"]

    # Проверяем, что вакансия перешла в «Проверка СБ»
    v_now = (await client.get(f"/api/vacancies/{vid}", headers=hdr)).json()
    assert v_now["status_id"] == st["Проверка СБ"]
    assert v_now["candidate_name"] == "Петров Пётр"

    # Пока кандидат активен — нельзя вручную поставить Открыта, Hold, Отмена, Закрыта, другой этап, None
    for bad_target in (st["Открыта"], st["Hold"], st["Отмена"], st["Закрыта"], st["Оффер"], None):
        r = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": bad_target})
        assert r.status_code == 400, f"Expected 400 for Проверка СБ -> {bad_target}, got {r.status_code}"

    # Редактирование обычных полей без смены статуса разрешено
    r_note = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"team_lead_text": "Сидоров"})
    assert r_note.status_code == 200
    assert r_note.json()["status_id"] == st["Проверка СБ"]

    # Переводим кандидата в «Отказ финалисту» (причина «Отмена потребности»)
    r_rej = await client.patch(
        f"/api/events/candidates/{ev_id}",
        headers=hdr,
        json={
            "stage": "Отказ финалисту",
            "offer_rejection_reason": "Отмена потребности",
            "sync_vacancy_card": True,
        },
    )
    assert r_rej.status_code == 200, r_rej.text

    # Вакансия автоматически вернулась в «Открыта» с причиной отказа финалисту
    v_open = (await client.get(f"/api/vacancies/{vid}", headers=hdr)).json()
    assert v_open["status_id"] == st["Открыта"]
    assert v_open["candidate_name"] is None
    assert v_open["finalist_rejection_reason"] == "Отмена потребности"

    # Попытка подменить причины отказа через PATCH вакансии игнорируется!
    r_tamper = await client.patch(
        f"/api/vacancies/{vid}",
        headers=hdr,
        json={
            "offer_rejection_reason": "Поддельная причина оффера",
            "finalist_rejection_reason": "Поддельная причина финалиста",
        },
    )
    assert r_tamper.status_code == 200
    assert r_tamper.json()["offer_rejection_reason"] is None
    assert r_tamper.json()["finalist_rejection_reason"] == "Отмена потребности"

    # Теперь (когда вакансия в «Открыта») можно отменить или поставить на Hold
    r_can = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": st["Отмена"]})
    assert r_can.status_code == 200
    assert r_can.json()["status_id"] == st["Отмена"]


@pytest.mark.asyncio
async def test_close_two_week_old_candidate_and_terminal_lock(lifecycle_ctx):
    client = lifecycle_ctx["client"]
    hdr_rec = lifecycle_ctx["headers"]["rec"]
    hdr_adm = lifecycle_ctx["headers"]["adm"]
    hdr_sa = lifecycle_ctx["headers"]["sa"]
    st = lifecycle_ctx["status_ids"]
    SessionLocal = lifecycle_ctx["SessionLocal"]

    # Создаём вакансию в Открыта и добавляем кандидата 2 недели назад на этапе «Выход»
    r_cr = await client.post(
        "/api/vacancies",
        headers=hdr_rec,
        json={"position_name": "Go Developer", "status_id": st["Открыта"], "recruiter_id": lifecycle_ctx["user_ids"]["rec"]},
    )
    assert r_cr.status_code == 201
    vid = r_cr.json()["id"]

    two_weeks_ago = date.today() - timedelta(days=14)
    today = date.today()
    r_ev = await client.post(
        "/api/events/candidates",
        headers=hdr_rec,
        json={
            "vacancy_id": vid,
            "candidate_name": "Смирнов Алексей",
            "stage": "Выход",
            "event_date": two_weeks_ago.isoformat(),
            "exit_date": today.isoformat(),
            "sync_vacancy_card": True,
        },
    )
    assert r_ev.status_code == 201, r_ev.text
    ev_id = r_ev.json()["id"]

    # Спустя 2 недели latest-candidate всё ещё возвращает этого кандидата как активного
    r_latest = await client.get(f"/api/events/vacancies/{vid}/latest-candidate", headers=hdr_rec)
    assert r_latest.status_code == 200
    assert r_latest.json()["is_active"] is True
    assert r_latest.json()["event"]["id"] == ev_id
    assert r_latest.json()["event"]["stage"] == "Выход"

    # Вручную через редактирование вакансии рекрутер не может закрыть вакансию
    assert (await client.patch(f"/api/vacancies/{vid}", headers=hdr_rec, json={"status_id": st["Закрыта"]})).status_code == 400

    # Закрываем вакансию через карточку кандидата (Выход -> Закрыта)
    r_close = await client.patch(
        f"/api/events/candidates/{ev_id}",
        headers=hdr_rec,
        json={"stage": "Закрыта", "sync_vacancy_card": True},
    )
    assert r_close.status_code == 200, r_close.text

    v_closed = (await client.get(f"/api/vacancies/{vid}", headers=hdr_adm)).json()
    assert v_closed["status_id"] == st["Закрыта"]
    assert v_closed["close_date"] == today.isoformat()
    # Дата смены статуса должна быть сегодняшней, а не 2-недельной давности!
    assert v_closed["status_changed_at"] == today.isoformat()

    # После закрытия ни рекрутер, ни админ не могут вернуть вакансию в Открыта / Hold / Отмена
    # и не могут изменить close_date через редактирование вакансии
    for hdr in (hdr_rec, hdr_adm):
        for bad_target in (st["Открыта"], st["Hold"], st["Отмена"], None):
            r = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"status_id": bad_target})
            assert r.status_code == 400, f"Terminal Закрыта should block {bad_target}"
        r_cd = await client.patch(f"/api/vacancies/{vid}", headers=hdr, json={"close_date": "2025-01-01"})
        assert r_cd.status_code == 200
        assert r_cd.json()["close_date"] == today.isoformat()

    # А СУПЕРАДМИН может поправить close_date и исправить ошибочный статус Закрыта -> Открыта
    r_sa_cd = await client.patch(f"/api/vacancies/{vid}", headers=hdr_sa, json={"close_date": "2026-11-20"})
    assert r_sa_cd.status_code == 200, r_sa_cd.text
    assert r_sa_cd.json()["close_date"] == "2026-11-20"

    r_sa_reopen = await client.patch(f"/api/vacancies/{vid}", headers=hdr_sa, json={"status_id": st["Открыта"]})
    assert r_sa_reopen.status_code == 200, r_sa_reopen.text
    assert r_sa_reopen.json()["status_id"] == st["Открыта"]

    # Суперадмин также может поставить Отмена и затем вернуть Открыта
    assert (await client.patch(f"/api/vacancies/{vid}", headers=hdr_sa, json={"status_id": st["Отмена"]})).status_code == 200
    r_sa_revive = await client.patch(f"/api/vacancies/{vid}", headers=hdr_sa, json={"status_id": st["Открыта"]})
    assert r_sa_revive.status_code == 200
    assert r_sa_revive.json()["status_id"] == st["Открыта"]

    # И суперадмин может напрямую перевести вакансию с кандидатского этапа
    r_ev2 = await client.post(
        "/api/events/candidates",
        headers=hdr_sa,
        json={"vacancy_id": vid, "candidate_name": "Козлов Иван", "stage": "Проверка СБ", "sync_vacancy_card": True},
    )
    assert r_ev2.status_code == 201
    r_sa_override = await client.patch(f"/api/vacancies/{vid}", headers=hdr_sa, json={"status_id": st["Открыта"]})
    assert r_sa_override.status_code == 200
    assert r_sa_override.json()["status_id"] == st["Открыта"]


@pytest.mark.asyncio
async def test_candidate_internal_transfer_lifecycle_sync_clear_reject_transfer(lifecycle_ctx):
    client = lifecycle_ctx["client"]
    hdr_rec = lifecycle_ctx["headers"]["rec"]
    st = lifecycle_ctx["status_ids"]
    src_hh = lifecycle_ctx["src_hh_id"]
    src_int = lifecycle_ctx["src_int_id"]
    itr_borup = lifecycle_ctx["itr_borup_id"]
    itr_rtk = lifecycle_ctx["itr_rtk_id"]
    itr_inactive = lifecycle_ctx["itr_inactive_id"]

    # 1. /api/events/options отдаёт активные типы внутреннего перевода (без неактивных)
    opts = (await client.get("/api/events/options", headers=hdr_rec)).json()
    itr_ids = {x["id"] for x in opts["internal_transfers"]}
    assert {itr_borup, itr_rtk}.issubset(itr_ids)
    assert itr_inactive not in itr_ids

    # Создаём 2 вакансии в Открыта
    v1 = (await client.post(
        "/api/vacancies",
        headers=hdr_rec,
        json={"position_name": "Dev Transfer A", "status_id": st["Открыта"], "recruiter_id": lifecycle_ctx["user_ids"]["rec"]},
    )).json()
    v2 = (await client.post(
        "/api/vacancies",
        headers=hdr_rec,
        json={"position_name": "Dev Transfer B", "status_id": st["Открыта"], "recruiter_id": lifecycle_ctx["user_ids"]["rec"]},
    )).json()

    # 2. Создаём кандидата с источником «внутренний перевод» и типом «БОРУП.Перевод из ГК»
    r_ev = await client.post(
        "/api/events/candidates",
        headers=hdr_rec,
        json={
            "vacancy_id": v1["id"],
            "candidate_name": "Соколов Дмитрий",
            "stage": "Проверка СБ",
            "source_id": src_int,
            "internal_transfer_id": itr_borup,
            "sync_vacancy_card": True,
        },
    )
    assert r_ev.status_code == 201, r_ev.text
    ev = r_ev.json()
    assert ev["source_id"] == src_int
    assert ev["internal_transfer_id"] == itr_borup
    assert ev["internal_transfer_name"] == "БОРУП.Перевод из ГК"

    # Вакансия синхронизировала и source_id, и internal_transfer_id
    v1_now = (await client.get(f"/api/vacancies/{v1['id']}", headers=hdr_rec)).json()
    assert v1_now["source_id"] == src_int
    assert v1_now["internal_transfer_id"] == itr_borup

    # История изменений зафиксировала «Внутренний перевод»
    hist = (await client.get(f"/api/vacancies/{v1['id']}/history", headers=hdr_rec)).json()
    assert any("БОРУП.Перевод из ГК" in str(h.get("changes", "")) for h in hist)

    # 3. Меняем тип внутреннего перевода на «Перевод внутри РТК ИТ»
    r_upd = await client.patch(
        f"/api/events/candidates/{ev['id']}",
        headers=hdr_rec,
        json={"internal_transfer_id": itr_rtk, "sync_vacancy_card": True},
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["internal_transfer_id"] == itr_rtk
    assert r_upd.json()["internal_transfer_name"] == "Перевод внутри РТК ИТ"
    assert (await client.get(f"/api/vacancies/{v1['id']}", headers=hdr_rec)).json()["internal_transfer_id"] == itr_rtk

    # 4. Перенос кандидата с v1 на v2 переносит internal_transfer_id на v2 и очищает на v1
    r_tr = await client.patch(
        f"/api/events/candidates/{ev['id']}",
        headers=hdr_rec,
        json={"vacancy_id": v2["id"], "sync_vacancy_card": True},
    )
    assert r_tr.status_code == 200, r_tr.text
    v1_after = (await client.get(f"/api/vacancies/{v1['id']}", headers=hdr_rec)).json()
    v2_after = (await client.get(f"/api/vacancies/{v2['id']}", headers=hdr_rec)).json()
    assert v1_after["internal_transfer_id"] is None
    assert v1_after["source_id"] is None
    assert v2_after["internal_transfer_id"] == itr_rtk
    assert v2_after["source_id"] == src_int

    # 5. Смена источника с «внутренний перевод» на «hh» очищает internal_transfer_id и на событии, и на вакансии
    r_hh = await client.patch(
        f"/api/events/candidates/{ev['id']}",
        headers=hdr_rec,
        json={"source_id": src_hh, "sync_vacancy_card": True},
    )
    assert r_hh.status_code == 200, r_hh.text
    assert r_hh.json()["internal_transfer_id"] is None
    assert r_hh.json()["internal_transfer_name"] is None
    v2_hh = (await client.get(f"/api/vacancies/{v2['id']}", headers=hdr_rec)).json()
    assert v2_hh["source_id"] == src_hh
    assert v2_hh["internal_transfer_id"] is None

    # 6. Возвращаем внутренний перевод, затем ставим «Отказ финалисту» -> вакансия очищает internal_transfer_id
    assert (await client.patch(
        f"/api/events/candidates/{ev['id']}",
        headers=hdr_rec,
        json={"source_id": src_int, "internal_transfer_id": itr_borup, "sync_vacancy_card": True},
    )).status_code == 200
    assert (await client.get(f"/api/vacancies/{v2['id']}", headers=hdr_rec)).json()["internal_transfer_id"] == itr_borup

    r_rej = await client.patch(
        f"/api/events/candidates/{ev['id']}",
        headers=hdr_rec,
        json={"stage": "Отказ финалисту", "offer_rejection_reason": "Отмена потребности", "sync_vacancy_card": True},
    )
    assert r_rej.status_code == 200, r_rej.text
    v2_rej = (await client.get(f"/api/vacancies/{v2['id']}", headers=hdr_rec)).json()
    assert v2_rej["status_id"] == st["Открыта"]
    assert v2_rej["source_id"] is None
    assert v2_rej["internal_transfer_id"] is None

    # 7. Если источник НЕ «внутренний перевод», переданный internal_transfer_id при создании игнорируется (None)
    r_non_itr = await client.post(
        "/api/events/candidates",
        headers=hdr_rec,
        json={
            "vacancy_id": v1["id"],
            "candidate_name": "Морозов Павел",
            "stage": "Оффер",
            "source_id": src_hh,
            "internal_transfer_id": itr_borup,
            "sync_vacancy_card": True,
        },
    )
    assert r_non_itr.status_code == 201, r_non_itr.text
    assert r_non_itr.json()["internal_transfer_id"] is None
    assert (await client.get(f"/api/vacancies/{v1['id']}", headers=hdr_rec)).json()["internal_transfer_id"] is None

