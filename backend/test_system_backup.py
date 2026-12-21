from __future__ import annotations

import asyncio
import io
import json
import os
import zipfile
from datetime import date, datetime, timedelta, timezone

os.environ.setdefault("ENV", "development")
os.environ.setdefault("RMS_ALLOW_DEFAULT_SECRET", "1")

import pytest
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from auth import create_access_token, get_password_hash
from database import Base, get_db
from middleware.audit import AuditLog
from models import (
    Dictionary,
    DictionaryType,
    IntegrationToken,
    Note,
    SystemSetting,
    User,
    UserRole,
    Vacancy,
    VacancyCandidateEvent,
    VacancyDelegation,
    VacancyHistory,
    WeeklyReport,
)
from server import app, rms_key_builder
from services.refresh_token import RefreshToken


def _hdr(user: User) -> dict[str, str]:
    tok = create_access_token({"sub": user.email, "role": user.role.value})
    return {"Authorization": f"Bearer {tok}"}


@pytest.mark.asyncio
async def test_system_backup_strict_access_control():
    """Доступ к /api/backup/* разрешён СТРОГО superadmin с почтой Yuliya.e.novikova@rt.ru."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    FastAPICache.init(InMemoryBackend(), prefix="test-backup-acl", key_builder=rms_key_builder)

    try:
        async with Session() as db:
            pwd = get_password_hash("Pass123!")
            yuliya_sa = User(
                email="Yuliya.e.novikova@rt.ru",
                hashed_password=pwd,
                full_name="Новикова Юлия",
                role=UserRole.SUPERADMIN,
                is_active=True,
            )
            other_sa = User(
                email="irek.nasibullin@rt.ru",
                hashed_password=pwd,
                full_name="Другой Суперадмин",
                role=UserRole.SUPERADMIN,
                is_active=True,
            )
            admin_u = User(
                email="admin@rt.ru",
                hashed_password=pwd,
                full_name="Администратор",
                role=UserRole.ADMIN,
                is_active=True,
            )
            rec_u = User(
                email="rec@rt.ru",
                hashed_password=pwd,
                full_name="Рекрутер",
                role=UserRole.RECRUITER,
                is_active=True,
            )
            db.add_all([yuliya_sa, other_sa, admin_u, rec_u])
            await db.commit()
            for u in (yuliya_sa, other_sa, admin_u, rec_u):
                await db.refresh(u)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Без авторизации -> 401/403 (HTTPBearer возвращает 403)
            assert (await client.get("/api/backup/summary")).status_code in (401, 403)
            assert (await client.get("/api/backup/export")).status_code in (401, 403)

            # 2. Другой суперадмин, админ, рекрутер -> 403 на ВСЕХ эндпоинтах
            dummy_zip = b"PK\x05\x06" + b"\x00" * 18
            for forbidden_user in (other_sa, admin_u, rec_u):
                h = _hdr(forbidden_user)
                assert (await client.get("/api/backup/summary", headers=h)).status_code == 403
                assert (await client.get("/api/backup/export", headers=h)).status_code == 403
                assert (
                    await client.post(
                        "/api/backup/preview",
                        headers=h,
                        files={"file": ("b.zip", dummy_zip, "application/zip")},
                    )
                ).status_code == 403
                assert (
                    await client.post(
                        "/api/backup/import",
                        headers=h,
                        files={"file": ("b.zip", dummy_zip, "application/zip")},
                    )
                ).status_code == 403

            # 3. Разрешённый суперадмин Yuliya.e.novikova@rt.ru -> 200
            r_sum = await client.get("/api/backup/summary", headers=_hdr(yuliya_sa))
            assert r_sum.status_code == 200, r_sum.text
            assert r_sum.json()["counts"]["users"] == 4

            r_exp = await client.get("/api/backup/export", headers=_hdr(yuliya_sa))
            assert r_exp.status_code == 200
            assert "application/zip" in r_exp.headers["content-type"]

            # 4. Если у Yuliya.e.novikova@rt.ru роль понижена до ADMIN -> тоже 403!
            async with Session() as db:
                u_db = (await db.execute(select(User).where(User.id == yuliya_sa.id))).scalar_one()
                u_db.role = UserRole.ADMIN
                await db.commit()
            assert (await client.get("/api/backup/summary", headers=_hdr(yuliya_sa))).status_code == 403
            assert (await client.get("/api/backup/export", headers=_hdr(yuliya_sa))).status_code == 403
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_system_backup_full_roundtrip_all_tables_and_validation():
    """
    Полный цикл резервного копирования и восстановления:
    1) Заполняет ВСЕ 11 таблиц (пользователи, справочники, настройки, вакансии, отчёты по неделям,
       делегирования, история с context_snapshot, финалисты/офферы, заметки, API-токены, аудит) + refresh_tokens;
    2) Выгружает ZIP-архив, проверяет manifest.json и контрольные суммы SHA-256;
    3) Проверяет /api/backup/preview;
    4) Уничтожает/искажает данные в БД;
    5) Проверяет отклонение битых/поддельных архивов без изменения БД;
    6) Восстанавливает систему из ZIP через /api/backup/import;
    7) Проверяет побайтовое восстановление ВСЕХ 11 таблиц, сохранение refresh-токена оператора,
       корректный исторический отчёт и создание новой вакансии после восстановления.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    FastAPICache.init(InMemoryBackend(), prefix="test-backup-rt", key_builder=rms_key_builder)

    try:
        today = date.today()
        d_prev = today - timedelta(days=7)
        cur_yr, cur_wk, _ = today.isocalendar()
        prev_yr, prev_wk, _ = d_prev.isocalendar()

        async with Session() as db:
            pwd = get_password_hash("Pass123!")
            yuliya = User(
                email="yuliya.e.novikova@rt.ru",
                hashed_password=pwd,
                full_name="Новикова Юлия Евгеньевна",
                role=UserRole.SUPERADMIN,
                is_active=True,
                is_2fa_enabled=True,
                totp_secret="JBSWY3DPEHPK3PXP",
            )
            rec = User(
                email="recruiter@rt.ru",
                hashed_password=pwd,
                full_name="Рекрутер Тестовый",
                role=UserRole.RECRUITER,
                is_active=True,
            )
            db.add_all([yuliya, rec])
            await db.flush()

            st_open = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Открыта", sort_order=1)
            st_exit = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Выход", sort_order=2)
            st_offer = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Оффер", sort_order=3)
            src_hh = Dictionary(type=DictionaryType.SOURCE, value="hh", sort_order=1)
            proj = Dictionary(type=DictionaryType.PROJECT, value="Альфа-Проект", sort_order=1)
            fin_rej = Dictionary(type=DictionaryType.FINALIST_REJECTION_REASON, value="Отмена потребности", sort_order=1)
            db.add_all([st_open, st_exit, st_offer, src_hh, proj, fin_rej])
            await db.flush()

            setting = SystemSetting(
                key="events_ui_prefs:1",
                value=json.dumps({"compact": True}),
                description="UI prefs",
                updated_by=yuliya.email,
            )
            db.add(setting)

            vac = Vacancy(
                vacancy_id="9153",
                open_date=d_prev - timedelta(days=7),
                quantity=1,
                position_name="Senior Python Backend",
                status_id=st_exit.id,
                project_id=proj.id,
                source_id=src_hh.id,
                recruiter_id=rec.id,
                co_recruiter_id=yuliya.id,
                status_changed_at=today,
                candidate_name="Иванов Иван",
                salary_gross=310000,
                hold_days=4,
                offer_made=2,
                offer_accepted_cnt=1,
                comment="Сильный финалист",
            )
            db.add(vac)
            await db.flush()

            wr1 = WeeklyReport(
                vacancy_id=vac.id,
                week_number=prev_wk,
                year=prev_yr,
                week_start=d_prev - timedelta(days=d_prev.weekday()),
                resumes_sent=12,
                candidates_agreed=6,
                interviews_planned=4,
                interviews_conducted=3,
                offer_made=1,
                offer_accepted=0,
                comment="Отчёт прошлой недели",
                user_id=rec.id,
            )
            wr2 = WeeklyReport(
                vacancy_id=vac.id,
                week_number=cur_wk,
                year=cur_yr,
                week_start=today - timedelta(days=today.weekday()),
                resumes_sent=4,
                candidates_agreed=2,
                interviews_planned=1,
                interviews_conducted=1,
                offer_made=1,
                offer_accepted=1,
                comment="Текущая неделя",
                user_id=rec.id,
            )
            db.add_all([wr1, wr2])

            deleg = VacancyDelegation(
                vacancy_id=vac.id,
                delegated_to_id=yuliya.id,
                delegated_by_id=yuliya.id,
                start_date=d_prev,
                end_date=today + timedelta(days=7),
                is_active=True,
            )
            db.add(deleg)

            hist1 = VacancyHistory(
                vacancy_id=vac.id,
                user_id=rec.id,
                action_type="CANDIDATE_EVENT",
                changes=json.dumps({"Этап": {"old": "Оффер", "new": "Выход"}}, ensure_ascii=False),
                vacancy_snapshot="Senior Python Backend",
                context_snapshot=json.dumps(
                    {
                        "action_date": today.isoformat(),
                        "vacancy_card_diff": {
                            "Статус вакансии": {"old": "Оффер", "new": "Выход"},
                            "Дата изменения статуса": {
                                "old": d_prev.strftime("%d.%m.%Y"),
                                "new": today.strftime("%d.%m.%Y"),
                            },
                        },
                    },
                    ensure_ascii=False,
                ),
                candidate_name_snapshot="Иванов Иван",
                recruiter_id_snapshot=rec.id,
                status_name_snapshot="Выход",
                project_id_snapshot=proj.id,
                created_at=datetime.now(timezone.utc),
            )
            db.add(hist1)

            ev1 = VacancyCandidateEvent(
                vacancy_id=vac.id,
                vacancy_code="9153",
                position_name="Senior Python Backend",
                project_id=proj.id,
                project_name="Альфа-Проект",
                candidate_name="Иванов Иван",
                source_id=src_hh.id,
                source_name="hh",
                salary_gross=310000,
                owner_recruiter_id=rec.id,
                owner_recruiter_name=rec.full_name,
                stage="Выход",
                is_offer=True,
                event_date=d_prev,
                exit_date=today + timedelta(days=10),
                week_number=prev_wk,
                year=prev_yr,
                offer_made_week=prev_wk,
                offer_made_year=prev_yr,
                offer_accepted_week=cur_wk,
                offer_accepted_year=cur_yr,
                comment="Принял оффер",
                created_by_id=rec.id,
                created_by_name=rec.full_name,
            )
            db.add(ev1)

            note = Note(
                scope="admin_shared",
                data=[{"id": "n1", "title": "Важная заметка", "body": "Сохранить в архиве"}],
                updated_by_id=yuliya.id,
            )
            db.add(note)

            tok = IntegrationToken(
                name="HR BI",
                token="rms_live_backup_test_token_1234567890",
                description="BI интеграция",
                is_active=True,
                created_by_id=yuliya.id,
            )
            db.add(tok)

            audit = AuditLog(
                action="LOGIN_SUCCESS",
                user_id=yuliya.id,
                user_email=yuliya.email,
                user_role="superadmin",
                resource="auth",
                method="POST",
                path="/api/auth/login",
                status_code=200,
                details={"ip": "10.0.0.1"},
            )
            db.add(audit)

            rt = RefreshToken(
                token="operator_active_refresh_token_xyz123",
                user_id=yuliya.id,
                expires_at=datetime.now(timezone.utc) + timedelta(days=7),
                revoked=False,
                created_from_ip="127.0.0.1",
            )
            db.add(rt)

            await db.commit()
            for obj in (yuliya, rec, st_open, vac, ev1):
                await db.refresh(obj)

        h_yul = _hdr(yuliya)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Сводка перед экспортом
            sum_res = await client.get("/api/backup/summary", headers=h_yul)
            assert sum_res.status_code == 200, sum_res.text
            counts = sum_res.json()["counts"]
            assert counts == {
                "users": 2,
                "dictionaries": 6,
                "system_settings": 1,
                "vacancies": 1,
                "weekly_reports": 2,
                "vacancy_delegations": 1,
                "vacancy_history": 1,
                "vacancy_candidate_events": 1,
                "notes": 1,
                "integration_tokens": 1,
                "audit_log": 1,
            }

            # 2. Экспорт полного ZIP-архива
            exp_res = await client.get("/api/backup/export", headers=h_yul)
            assert exp_res.status_code == 200
            zip_bytes = exp_res.content
            assert len(zip_bytes) > 500
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                assert "manifest.json" in zf.namelist()
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                assert manifest["format_version"] == 1
                assert manifest["exported_by"]["email"] == "yuliya.e.novikova@rt.ru"
                assert manifest["table_counts"] == counts

            # 3. Предпросмотр архива
            prev_res = await client.post(
                "/api/backup/preview",
                headers=h_yul,
                files={"file": ("backup.zip", zip_bytes, "application/zip")},
            )
            assert prev_res.status_code == 200, prev_res.text
            prev_body = prev_res.json()
            assert prev_body["valid"] is True
            assert prev_body["total_records"] == sum(counts.values())
            assert prev_body["counts"] == counts

            # 4. Негативные проверки валидации (НЕ должны портить БД!)
            assert (
                await client.post(
                    "/api/backup/preview",
                    headers=h_yul,
                    files={"file": ("not_a_zip.txt", b"hello", "text/plain")},
                )
            ).status_code == 400
            assert (
                await client.post(
                    "/api/backup/import",
                    headers=h_yul,
                    files={"file": ("corrupt.zip", b"not zip bytes", "application/zip")},
                )
            ).status_code == 400

            # Подмена одного байта в data/vacancies.json -> контрольная сумма не совпадёт -> 400!
            tampered_buf = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as src_zf, zipfile.ZipFile(tampered_buf, "w") as dst_zf:
                for info in src_zf.infolist():
                    data_b = src_zf.read(info.filename)
                    if info.filename == "data/vacancies.json":
                        data_b = data_b + b" "
                    dst_zf.writestr(info.filename, data_b)
            tampered_res = await client.post(
                "/api/backup/import",
                headers=h_yul,
                files={"file": ("tampered.zip", tampered_buf.getvalue(), "application/zip")},
            )
            assert tampered_res.status_code == 400
            assert "контрольная сумма" in tampered_res.json()["detail"].lower()

            # Архив с path traversal -> 400
            evil_buf = io.BytesIO()
            with zipfile.ZipFile(evil_buf, "w") as ezf:
                ezf.writestr("../evil.json", b"{}")
            assert (
                await client.post(
                    "/api/backup/import",
                    headers=h_yul,
                    files={"file": ("evil.zip", evil_buf.getvalue(), "application/zip")},
                )
            ).status_code == 400

            # Архив без суперадминистраторов -> 400
            no_sa_buf = io.BytesIO()
            with zipfile.ZipFile(no_sa_buf, "w") as nzf:
                nzf.writestr("manifest.json", json.dumps({"format_version": 1, "checksums": {}}))
                nzf.writestr("data/users.json", json.dumps([{"id": 9, "email": "r@rt.ru", "role": "recruiter", "is_active": True}]))
                nzf.writestr("data/dictionaries.json", "[]")
                nzf.writestr("data/vacancies.json", "[]")
            assert (
                await client.post(
                    "/api/backup/import",
                    headers=h_yul,
                    files={"file": ("no_sa.zip", no_sa_buf.getvalue(), "application/zip")},
                )
            ).status_code == 400

            # 5. Полностью портим текущую БД (удаляем вакансии, отчёты, историю, кандидатов, заметки, токены; добавляем мусор)
            async with Session() as db:
                await db.execute(delete(IntegrationToken))
                await db.execute(delete(Note))
                await db.execute(delete(VacancyCandidateEvent))
                await db.execute(delete(VacancyHistory))
                await db.execute(delete(VacancyDelegation))
                await db.execute(delete(WeeklyReport))
                await db.execute(delete(Vacancy))
                await db.execute(delete(SystemSetting))
                db.add(Vacancy(vacancy_id="99999", position_name="Мусорная вакансия", status_id=st_open.id))
                await db.commit()

            mid_sum = (await client.get("/api/backup/summary", headers=h_yul)).json()["counts"]
            assert mid_sum["weekly_reports"] == 0
            assert mid_sum["vacancy_history"] == 0
            assert mid_sum["vacancy_candidate_events"] == 0
            assert mid_sum["notes"] == 0
            assert mid_sum["integration_tokens"] == 0

            # 6. Восстанавливаем всё из ZIP-архива!
            imp_res = await client.post(
                "/api/backup/import",
                headers=h_yul,
                files={"file": ("backup.zip", zip_bytes, "application/zip")},
            )
            assert imp_res.status_code == 200, imp_res.text
            imp_body = imp_res.json()
            assert imp_body["status"] == "ok"
            assert imp_body["counts"] == counts

            # 7. Проверяем полное восстановление всех 11 таблиц + refresh_token + post-restore аудит!
            async with Session() as db:
                v_all = (await db.execute(select(Vacancy))).scalars().all()
                assert len(v_all) == 1
                v_rest = v_all[0]
                assert v_rest.id == vac.id
                assert v_rest.vacancy_id == "9153"
                assert v_rest.position_name == "Senior Python Backend"
                assert v_rest.hold_days == 4
                assert v_rest.salary_gross == 310000
                assert v_rest.candidate_name == "Иванов Иван"

                wrs = (await db.execute(select(WeeklyReport).order_by(WeeklyReport.year, WeeklyReport.week_number))).scalars().all()
                assert len(wrs) == 2
                assert (wrs[0].resumes_sent, wrs[0].offer_made, wrs[0].comment) == (12, 1, "Отчёт прошлой недели")
                assert (wrs[1].resumes_sent, wrs[1].offer_accepted, wrs[1].comment) == (4, 1, "Текущая неделя")

                evs = (await db.execute(select(VacancyCandidateEvent))).scalars().all()
                assert len(evs) == 1
                assert evs[0].candidate_name == "Иванов Иван"
                assert evs[0].offer_made_week == prev_wk
                assert evs[0].offer_accepted_week == cur_wk
                assert evs[0].exit_date == today + timedelta(days=10)

                hists = (await db.execute(select(VacancyHistory))).scalars().all()
                assert len(hists) == 1
                assert "vacancy_card_diff" in (hists[0].context_snapshot or "")

                notes = (await db.execute(select(Note))).scalars().all()
                assert len(notes) == 1
                assert notes[0].data[0]["title"] == "Важная заметка"

                toks = (await db.execute(select(IntegrationToken))).scalars().all()
                assert len(toks) == 1
                assert toks[0].token == "rms_live_backup_test_token_1234567890"

                delegs = (await db.execute(select(VacancyDelegation))).scalars().all()
                assert len(delegs) == 1

                settings = (await db.execute(select(SystemSetting))).scalars().all()
                assert len(settings) == 1 and settings[0].key == "events_ui_prefs:1"

                audits = (await db.execute(select(AuditLog).order_by(AuditLog.id))).scalars().all()
                assert any(a.action == "LOGIN_SUCCESS" for a in audits)
                assert any(a.action == "SYSTEM_BACKUP_RESTORE" for a in audits)

                # Refresh-токен оператора сохранён!
                rts = (await db.execute(select(RefreshToken).where(RefreshToken.user_id == yuliya.id))).scalars().all()
                assert len(rts) == 1 and rts[0].token == "operator_active_refresh_token_xyz123"

            # 8. Проверяем, что исторический отчёт за прошлую неделю работает после восстановления (Оффер, не Выход!)
            rep_prev = (
                await client.get(
                    "/api/reports/all",
                    params={"year": prev_yr, "week_number": prev_wk, "search_vacancy_id": "9153"},
                    headers=h_yul,
                )
            ).json()["items"]
            assert len(rep_prev) == 1
            assert rep_prev[0]["status_name"] == "Оффер"
            assert rep_prev[0]["total_resumes_sent"] == 12

            # 9. Проверяем создание новой вакансии после восстановления (автоинкремент работает без коллизий!)
            r_new = await client.post(
                "/api/vacancies",
                headers=h_yul,
                json={"position_name": "Post-Restore Vacancy", "status_id": st_open.id, "quantity": 1},
            )
            assert r_new.status_code in (200, 201), r_new.text
            assert r_new.json()["id"] > vac.id
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(test_system_backup_strict_access_control())
    asyncio.run(test_system_backup_full_roundtrip_all_tables_and_validation())
    print("SYSTEM BACKUP TESTS PASSED 100%!")
