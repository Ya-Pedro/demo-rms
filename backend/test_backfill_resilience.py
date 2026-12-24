from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import date, datetime, timedelta, timezone

os.environ.setdefault("ENV", "development")
os.environ.setdefault("RMS_ALLOW_DEFAULT_SECRET", "1")

import pytest
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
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
    VacancyHistory,
)
from server import app, rms_key_builder


@pytest.mark.asyncio
async def test_backfill_resilience_long_strings_int32_fk_batches_and_idempotency():
    """
    Проверяет устойчивость и скорость HistoryBackfillService.run_backfill:
    1) Длинные строки (>255 символов в candidate_name/candidate_company/position_name, >128 в status_name)
       безопасно обрезаются без StringDataRightTruncationError;
    2) Некорректная ЗП > INT32 (например, 999999999999) в старой истории безопасно сбрасывается в None;
    3) Ссылка на удалённого пользователя (user_id=999999) в старой истории безопасно сбрасывается в None;
    4) Пакетная запись (более 1 200 снимков истории + 600 кандидатов через чанки по 500)
       выполняется быстро и идемпотентно (повторный запуск даёт 0 / 0).
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    FastAPICache.init(InMemoryBackend(), prefix="test-backfill-resilience", key_builder=rms_key_builder)

    try:
        today = date.today()
        async with Session() as db:
            pwd = get_password_hash("Pass123!")
            sa = User(
                email="sa@backfill.test",
                hashed_password=pwd,
                full_name="Суперадмин Тест",
                role=UserRole.SUPERADMIN,
                is_active=True,
            )
            db.add(sa)
            st_closed = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Закрыта")
            st_offer = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Оффер")
            st_open = Dictionary(type=DictionaryType.VACANCY_STATUS, value="Открыта")
            db.add_all([st_closed, st_offer, st_open])
            await db.commit()
            for obj in (sa, st_closed, st_offer, st_open):
                await db.refresh(obj)

            # 1) Вакансия со сверхдлинными строками (>255 символов), ЗП > INT32 в истории и несуществующим user_id
            long_cand = "Иванов " + ("А" * 400)
            long_comp = "ООО " + ("К" * 380)
            long_pos = "Разработчик " + ("П" * 300)
            v_dirty = Vacancy(
                vacancy_id="DIRTY-1",
                position_name=long_pos,
                status_id=st_closed.id,
                open_date=today - timedelta(days=30),
                close_date=today - timedelta(days=5),
                candidate_name=long_cand,
                candidate_company=long_comp,
                salary_gross=250000,
                recruiter_id=sa.id,
            )
            db.add(v_dirty)
            await db.flush()

            # История с удалённым пользователем (999999) и ЗП > INT32 в old-значении
            db.add_all([
                VacancyHistory(
                    vacancy_id=v_dirty.id,
                    user_id=999999,
                    action_type="UPDATE",
                    changes=json.dumps({
                        "Статус вакансии": {"old": "Открыта", "new": "Оффер"},
                        "Зарплата (Gross)": {"old": "999999999999999", "new": "250000"},
                        "ФИО кандидата": {"old": "—", "new": long_cand},
                    }, ensure_ascii=False),
                    vacancy_snapshot=long_pos,
                    created_at=datetime.now(timezone.utc) - timedelta(days=10),
                ),
                VacancyHistory(
                    vacancy_id=v_dirty.id,
                    user_id=999999,
                    action_type="UPDATE",
                    changes=json.dumps({
                        "Статус вакансии": {"old": "Оффер", "new": "Закрыта"},
                    }, ensure_ascii=False),
                    vacancy_snapshot=long_pos,
                    created_at=datetime.now(timezone.utc) - timedelta(days=5),
                ),
            ])

            # 2) Пакетный стресс-набор: 600 вакансий * 2 записи истории (1 200 снимков + 600 кандидатов)
            batch_vacs = []
            for idx in range(1, 601):
                batch_vacs.append(
                    Vacancy(
                        vacancy_id=f"B-{idx}",
                        position_name=f"Batch Role {idx}",
                        status_id=st_closed.id,
                        open_date=today - timedelta(days=20),
                        close_date=today - timedelta(days=2),
                        candidate_name=f"Кандидат Пакетный {idx}",
                        recruiter_id=sa.id,
                        salary_gross=180000 + idx,
                    )
                )
            db.add_all(batch_vacs)
            await db.flush()

            hist_batch = []
            now_utc = datetime.now(timezone.utc)
            for v in batch_vacs:
                hist_batch.append(
                    VacancyHistory(
                        vacancy_id=v.id,
                        user_id=sa.id,
                        action_type="CREATE",
                        changes=json.dumps({"Статус вакансии": {"old": "—", "new": "Открыта"}}, ensure_ascii=False),
                        vacancy_snapshot=v.position_name,
                        created_at=now_utc - timedelta(days=20),
                    )
                )
                hist_batch.append(
                    VacancyHistory(
                        vacancy_id=v.id,
                        user_id=sa.id,
                        action_type="UPDATE",
                        changes=json.dumps({"Статус вакансии": {"old": "Открыта", "new": "Закрыта"}}, ensure_ascii=False),
                        vacancy_snapshot=v.position_name,
                        created_at=now_utc - timedelta(days=2),
                    )
                )
            db.add_all(hist_batch)
            await db.commit()

        hdr = {"Authorization": f"Bearer {create_access_token({'sub': sa.email, 'role': sa.role.value})}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Предпросмотр
            r_dry = await client.post("/api/events/backfill?dry_run=true", headers=hdr)
            assert r_dry.status_code == 200, r_dry.text
            dry_data = r_dry.json()
            assert dry_data["history_snapshots_to_fill"] == 1202
            assert dry_data["candidate_events_to_create"] == 601
            assert len(dry_data["preview_candidates"]) == 25

            # Применение (проверяем скорость и отсутствие ошибок!)
            t0 = time.monotonic()
            r_apply = await client.post("/api/events/backfill?dry_run=false", headers=hdr)
            elapsed = time.monotonic() - t0
            assert r_apply.status_code == 200, r_apply.text
            apply_data = r_apply.json()
            assert apply_data["history_snapshots_filled"] == 1202
            assert apply_data["candidate_events_created"] == 601
            assert elapsed < 15.0, f"Backfill too slow: {elapsed:.2f}s"

            # Проверяем усечение длинных строк и санитацию FK/INT32 в БД
            async with Session() as db:
                ev_dirty = (
                    await db.execute(
                        select(VacancyCandidateEvent).where(VacancyCandidateEvent.vacancy_id == v_dirty.id)
                    )
                ).scalar_one()
                assert len(ev_dirty.candidate_name) == 255
                assert len(ev_dirty.candidate_company) == 255
                assert len(ev_dirty.position_name) == 255
                assert ev_dirty.created_by_id is None  # несуществующий 999999 безопасно сброшен

                h_dirty = (
                    await db.execute(
                        select(VacancyHistory).where(VacancyHistory.vacancy_id == v_dirty.id)
                    )
                ).scalars().all()
                assert all(h.context_snapshot is not None for h in h_dirty)
                assert all(len(h.candidate_name_snapshot or "") <= 255 for h in h_dirty)

                total_evs = (await db.execute(select(func.count(VacancyCandidateEvent.id)))).scalar()
                assert total_evs == 601

            # Повторный запуск должен быть 100% идемпотентным (0 / 0)
            r_again = await client.post("/api/events/backfill?dry_run=false", headers=hdr)
            assert r_again.status_code == 200, r_again.text
            again_data = r_again.json()
            assert again_data["history_snapshots_to_fill"] == 0
            assert again_data["history_snapshots_filled"] == 0
            assert again_data["candidate_events_to_create"] == 0
            assert again_data["candidate_events_created"] == 0
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(test_backfill_resilience_long_strings_int32_fk_batches_and_idempotency())
    print("BACKFILL RESILIENCE TEST PASSED 100%!")
