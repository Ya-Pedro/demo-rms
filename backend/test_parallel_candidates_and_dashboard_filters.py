"""
Тесты множественных параллельных финалистов на вакансии:
1. Приоритет этапов на карточке вакансии (Закрыта > Выход > Подготовка документов >
   Оффер принят > Оффер > Согласование фин условий > Проверка СБ > Преоффер).
2. Перенос активных кандидатов из недели в неделю (/events/vacancies/{id}/report-candidates).
3. Межнедельный учёт offer_made и offer_accepted (без дублирования offer_made,
   зачисление offer_accepted в текущую неделю и списание обратно в 0 при отказе позже).
4. При отказе одного кандидата вакансия переключается на следующего активного;
   в «Открыта» возвращается только когда активных финалистов не осталось.
5. При переходе победителя в «Закрыта» всем остальным активным кандидатам
   автоматически проставляется «Отказ финалисту» -> «Выбрали другого кандидата».
6. Каскадные фильтры на Дашбордах: Источник найма (source_ids), Тип вакансии
   (replacement_type_ids), Вид занятости (employment_type_ids) + Excel-выгрузки.
"""
from datetime import date
import os
import tempfile
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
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
    WeeklyReport,
    VacancyCandidateEvent,
    VacancyHistory,
)


@pytest_asyncio.fixture
async def multi_ctx():
    FastAPICache.init(InMemoryBackend(), prefix="test-multi")
    fd, db_path = tempfile.mkstemp(prefix="rms_multi_", suffix=".db")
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
            "Подготовка документов",
            "Выход",
        ]:
            d = Dictionary(type=DictionaryType.VACANCY_STATUS, value=name)
            db.add(d)
            statuses[name] = d

        proj = Dictionary(type=DictionaryType.PROJECT, value="Проект Параллель")
        role = Dictionary(type=DictionaryType.IT_ROLE, value="Backend Dev")
        lvl = Dictionary(type=DictionaryType.SPECIALIST_LEVEL, value="Сеньор")
        blk = Dictionary(type=DictionaryType.BLOCK, value="Цифротех")

        src_hh = Dictionary(type=DictionaryType.SOURCE, value="hh")
        src_rec = Dictionary(type=DictionaryType.SOURCE, value="рекомендация")
        src_int = Dictionary(type=DictionaryType.SOURCE, value="внутренний перевод")

        rep_new = Dictionary(type=DictionaryType.REPLACEMENT_TYPE, value="Новая")
        rep_rep = Dictionary(type=DictionaryType.REPLACEMENT_TYPE, value="Замена")

        emp_main = Dictionary(type=DictionaryType.EMPLOYMENT_TYPE, value="Основное место работы")
        emp_ext = Dictionary(type=DictionaryType.EMPLOYMENT_TYPE, value="Внешнее совместительство")

        fin_r1 = Dictionary(type=DictionaryType.FINALIST_REJECTION_REASON, value="Не прошел проверку СБ")
        fin_r2 = Dictionary(type=DictionaryType.FINALIST_REJECTION_REASON, value="Выбрали другого кандидата")
        fin_r3 = Dictionary(type=DictionaryType.FINALIST_REJECTION_REASON, value="Отмена потребности")

        off_r1 = Dictionary(
            type=DictionaryType.OFFER_REJECTION_REASON,
            value="Контроффер от текущего работодателя",
        )

        db.add_all([
            proj, role, lvl, blk,
            src_hh, src_rec, src_int,
            rep_new, rep_rep,
            emp_main, emp_ext,
            fin_r1, fin_r2, fin_r3, off_r1,
        ])

        sa = User(
            email="sa_multi@test.local",
            full_name="Суперадмин",
            hashed_password=get_password_hash("Pass123!"),
            role=UserRole.SUPERADMIN,
            is_active=True,
        )
        adm = User(
            email="adm_multi@test.local",
            full_name="Админ",
            hashed_password=get_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            is_active=True,
        )
        rec = User(
            email="rec_multi@test.local",
            full_name="Рекрутер Галя",
            hashed_password=get_password_hash("Pass123!"),
            role=UserRole.RECRUITER,
            is_active=True,
        )
        db.add_all([sa, adm, rec])
        await db.commit()
        for obj in [
            *statuses.values(), proj, role, lvl, blk,
            src_hh, src_rec, src_int, rep_new, rep_rep, emp_main, emp_ext,
            sa, adm, rec,
        ]:
            await db.refresh(obj)

        ctx = {
            "session_factory": SessionLocal,
            "statuses": {k: v.id for k, v in statuses.items()},
            "proj_id": proj.id,
            "role_id": role.id,
            "lvl_id": lvl.id,
            "blk_id": blk.id,
            "sources": {"hh": src_hh.id, "rec": src_rec.id, "int": src_int.id},
            "replacements": {"new": rep_new.id, "rep": rep_rep.id},
            "employments": {"main": emp_main.id, "ext": emp_ext.id},
            "users": {"sa": sa, "adm": adm, "rec": rec},
            "headers": {
                "sa": {"Authorization": f"Bearer {create_access_token({'sub': sa.email, 'role': sa.role.value})}"},
                "adm": {"Authorization": f"Bearer {create_access_token({'sub': adm.email, 'role': adm.role.value})}"},
                "rec": {"Authorization": f"Bearer {create_access_token({'sub': rec.email, 'role': rec.role.value})}"},
            },
        }

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        ctx["client"] = client
        yield ctx

    app.dependency_overrides.clear()
    await engine.dispose()
    try:
        os.unlink(db_path)
    except OSError:
        pass


def _funnel_map(dash_json: dict) -> dict[str, int]:
    return {item["stage"]: int(item["value"]) for item in dash_json.get("chart3_funnel", [])}


@pytest.mark.asyncio
async def test_parallel_candidates_priority_carryover_cross_week_offers_and_auto_reject(multi_ctx):
    client = multi_ctx["client"]
    h_rec = multi_ctx["headers"]["rec"]
    h_adm = multi_ctx["headers"]["adm"]
    st = multi_ctx["statuses"]
    SessionLocal = multi_ctx["session_factory"]

    # 1. Создаём открытую вакансию V1
    r = await client.post(
        "/api/vacancies",
        headers=h_rec,
        json={
            "position_name": "Go Developer",
            "status_id": st["Открыта"],
            "open_date": "2026-12-01",
            "project_id": multi_ctx["proj_id"],
            "it_role_id": multi_ctx["role_id"],
            "level_id": multi_ctx["lvl_id"],
            "block_id": multi_ctx["blk_id"],
            "replacement_type_id": multi_ctx["replacements"]["new"],
            "employment_type_id": multi_ctx["employments"]["main"],
        },
    )
    assert r.status_code == 201, r.text
    v1_id = r.json()["id"]

    # 2. Неделя 50 (2026): добавляем 3 параллельных кандидатов
    #    - Кандидат А: Преоффер (prio 1, offer_made=1)
    #    - Кандидат Б: Оффер (prio 4, offer_made=1)
    #    - Кандидат В: Проверка СБ (prio 2, offer_made=0)
    ev_a = (
        await client.post(
            "/api/events/candidates",
            headers=h_rec,
            json={
                "vacancy_id": v1_id,
                "candidate_name": "Анна Преоффер",
                "stage": "Преоффер",
                "salary_gross": 200000,
                "source_id": multi_ctx["sources"]["hh"],
                "report_week_number": 50,
                "report_year": 2026,
            },
        )
    )
    assert ev_a.status_code == 201, ev_a.text
    ev_a = ev_a.json()
    assert ev_a["offer_made_week"] == 50 and ev_a["offer_made_year"] == 2026

    ev_b = (
        await client.post(
            "/api/events/candidates",
            headers=h_rec,
            json={
                "vacancy_id": v1_id,
                "candidate_name": "Борис Оффер",
                "stage": "Оффер",
                "salary_gross": 280000,
                "source_id": multi_ctx["sources"]["rec"],
                "report_week_number": 50,
                "report_year": 2026,
            },
        )
    )
    assert ev_b.status_code == 201, ev_b.text
    ev_b = ev_b.json()

    ev_c = (
        await client.post(
            "/api/events/candidates",
            headers=h_rec,
            json={
                "vacancy_id": v1_id,
                "candidate_name": "Виктор СБ",
                "stage": "Проверка СБ",
                "salary_gross": 220000,
                "report_week_number": 50,
                "report_year": 2026,
            },
        )
    )
    assert ev_c.status_code == 201, ev_c.text
    ev_c = ev_c.json()
    assert ev_c["offer_made_week"] is None
    assert ev_c["source_id"] is None  # не унаследовал источник от Бориса

    # На карточке вакансии должен отображаться наиболее продвинутый — Борис (Оффер, 280k)
    v1 = (await client.get(f"/api/vacancies/{v1_id}", headers=h_rec)).json()
    assert v1["candidate_name"] == "Борис Оффер"
    assert v1["status"]["value"] == "Оффер"
    assert v1["salary_gross"] == 280000
    assert v1["offer_accepted_cnt"] == 0
    rep_all = (await client.get("/api/reports/all", headers=h_rec)).json()["items"]
    r1 = next(x for x in rep_all if x["vacancy_id"] == v1_id)
    assert r1["total_offer_made"] == 2
    assert r1["total_offer_accepted"] == 0
    async with SessionLocal() as db:
        db_v1 = (await db.execute(select(Vacancy).where(Vacancy.id == v1_id))).scalar_one()
        assert db_v1.offer_made == 2
        assert db_v1.offer_accepted_cnt == 0

    # Список финалистов в Неделе 50 отсортирован по приоритету: [Борис, Виктор, Анна]
    rc50 = (
        await client.get(
            f"/api/events/vacancies/{v1_id}/report-candidates?week_number=50&year=2026",
            headers=h_rec,
        )
    ).json()
    assert rc50["active_count"] == 3
    assert rc50["leading_event_id"] == ev_b["id"]
    assert [x["candidate_name"] for x in rc50["items"]] == [
        "Борис Оффер",
        "Виктор СБ",
        "Анна Преоффер",
    ]

    # В Неделе 49 (до создания) — пусто; в Неделе 51 — все 3 активных тянутся!
    rc49 = (
        await client.get(
            f"/api/events/vacancies/{v1_id}/report-candidates?week_number=49&year=2026",
            headers=h_rec,
        )
    ).json()
    assert rc49["items"] == []

    rc51 = (
        await client.get(
            f"/api/events/vacancies/{v1_id}/report-candidates?week_number=51&year=2026",
            headers=h_rec,
        )
    ).json()
    assert [x["candidate_name"] for x in rc51["items"]] == [
        "Борис Оффер",
        "Виктор СБ",
        "Анна Преоффер",
    ]

    # 3. Неделя 51: Борис принимает оффер -> offer_made остаётся в Нед. 50 (не дублируется в 51),
    #    offer_accepted=1 засчитывается в Нед. 51!
    upd_b = await client.patch(
        f"/api/events/candidates/{ev_b['id']}",
        headers=h_rec,
        json={
            "stage": "Оффер принят",
            "report_week_number": 51,
            "report_year": 2026,
        },
    )
    assert upd_b.status_code == 200, upd_b.text
    upd_b_data = upd_b.json()
    assert upd_b_data["offer_made_week"] == 50
    assert upd_b_data["offer_accepted_week"] == 51

    async with SessionLocal() as db:
        wrs = {
            (w.week_number, w.year): (w.offer_made, w.offer_accepted)
            for w in (
                await db.execute(select(WeeklyReport).where(WeeklyReport.vacancy_id == v1_id))
            ).scalars().all()
        }
    assert wrs[(50, 2026)] == (2, 0), f"Неделя 50: {wrs}"
    assert wrs[(51, 2026)] == (0, 1), f"Неделя 51: {wrs}"

    # Продвижение Бориса в Выход в той же/следующей неделе не дублирует offer_accepted
    upd_b_exit = await client.patch(
        f"/api/events/candidates/{ev_b['id']}",
        headers=h_rec,
        json={
            "stage": "Выход",
            "exit_date": "2026-12-28",
            "report_week_number": 51,
            "report_year": 2026,
        },
    )
    assert upd_b_exit.status_code == 200
    v1 = (await client.get(f"/api/vacancies/{v1_id}", headers=h_rec)).json()
    assert v1["status"]["value"] == "Выход"
    assert v1["offer_accepted_cnt"] == 1
    # В Неделе 51 offer_made == 0 (оффер был на 50-й), offer_accepted == 1!
    v1_w51 = next(
        x for x in (
            await client.get("/api/vacancies?week_number=51&year=2026", headers=h_rec)
        ).json()["items"]
        if x["id"] == v1_id
    )
    assert v1_w51["offer_made"] == 0
    assert v1_w51["offer_accepted"] == 1
    async with SessionLocal() as db:
        db_v1 = (await db.execute(select(Vacancy).where(Vacancy.id == v1_id))).scalar_one()
        assert db_v1.offer_made == 2
        assert db_v1.offer_accepted_cnt == 1

    # 4. Неделя 52: Борис отказывается от оффера (сценарий Юлии!)
    #    - В Неделе 51 offer_accepted списывается 1 -> 0
    #    - В Неделе 52 offer_made=0, offer_accepted=0, записана причина отказа
    #    - В Неделе 50 offer_made=2 сохраняется!
    #    - Вакансия НЕ падает в «Открыта», а переключается на Виктора (Проверка СБ, prio 2 > Анна prio 1)!
    rej_b = await client.patch(
        f"/api/events/candidates/{ev_b['id']}",
        headers=h_rec,
        json={
            "stage": "Отказ от оффера",
            "offer_rejection_reason": "Контроффер от текущего работодателя",
            "report_week_number": 52,
            "report_year": 2026,
        },
    )
    assert rej_b.status_code == 200, rej_b.text
    rej_b_data = rej_b.json()
    assert rej_b_data["offer_made_week"] == 50
    assert rej_b_data["offer_accepted_week"] is None
    assert rej_b_data["rejected_week"] == 52

    async with SessionLocal() as db:
        wrs = {
            (w.week_number, w.year): (w.offer_made, w.offer_accepted, w.offer_rejection_reason)
            for w in (
                await db.execute(select(WeeklyReport).where(WeeklyReport.vacancy_id == v1_id))
            ).scalars().all()
        }
    assert wrs[(50, 2026)][:2] == (2, 0), wrs
    assert wrs[(51, 2026)][:2] == (0, 0), wrs
    assert wrs[(52, 2026)] == (0, 0, "Контроффер от текущего работодателя"), wrs

    v1 = (await client.get(f"/api/vacancies/{v1_id}", headers=h_rec)).json()
    assert v1["status"]["value"] == "Проверка СБ"
    assert v1["candidate_name"] == "Виктор СБ"
    assert v1["salary_gross"] == 220000
    assert v1["offer_accepted"] == 0
    assert v1["offer_accepted_cnt"] == 0
    async with SessionLocal() as db:
        db_v1 = (await db.execute(select(Vacancy).where(Vacancy.id == v1_id))).scalar_one()
        assert db_v1.offer_made == 2
        assert db_v1.offer_accepted_cnt == 0

    dash = (await client.get("/api/dashboards/metrics", headers=h_adm)).json()
    fmap = _funnel_map(dash)
    assert fmap["Оффер сделан"] == 2
    assert fmap["Оффер принят"] == 0

    # В Нед. 52 Борис виден (отказ в этой неделе), в Нед. 53 — только оставшиеся активные [Виктор, Анна]
    rc52 = (
        await client.get(
            f"/api/events/vacancies/{v1_id}/report-candidates?week_number=52&year=2026",
            headers=h_rec,
        )
    ).json()
    assert rc52["active_count"] == 2
    assert [x["candidate_name"] for x in rc52["items"]] == [
        "Виктор СБ",
        "Анна Преоффер",
        "Борис Оффер",
    ]

    rc53 = (
        await client.get(
            f"/api/events/vacancies/{v1_id}/report-candidates?week_number=53&year=2026",
            headers=h_rec,
        )
    ).json()
    assert rc53["active_count"] == 2
    assert [x["candidate_name"] for x in rc53["items"]] == [
        "Виктор СБ",
        "Анна Преоффер",
    ]

    # 5. Неделя 53: Виктор переходит в «Закрыта» ->
    #    - Анне автоматически ставится «Отказ финалисту» / «Выбрали другого кандидата»!
    #    - У Анны сохраняется offer_made в Нед. 50
    #    - У Виктора offer_made=1 и offer_accepted=1 засчитываются в Нед. 53
    #    - На дашборде «Причины отказа финалисту» появляется «Выбрали другого кандидата» = 1!
    close_c = await client.patch(
        f"/api/events/candidates/{ev_c['id']}",
        headers=h_rec,
        json={
            "stage": "Закрыта",
            "exit_date": "2026-12-30",
            "report_week_number": 53,
            "report_year": 2026,
        },
    )
    assert close_c.status_code == 200, close_c.text

    v1 = (await client.get(f"/api/vacancies/{v1_id}", headers=h_rec)).json()
    assert v1["status"]["value"] == "Закрыта"
    assert v1["candidate_name"] == "Виктор СБ"
    assert v1["close_date"] == "2026-12-30"
    assert v1["offer_accepted_cnt"] == 1  # Виктор(W53)
    rep_all_final = (await client.get("/api/reports/all", headers=h_rec)).json()["items"]
    r1_final = next(x for x in rep_all_final if x["vacancy_id"] == v1_id)
    assert r1_final["total_offer_made"] == 3  # Анна(W50) + Борис(W50) + Виктор(W53)
    assert r1_final["total_offer_accepted"] == 1
    async with SessionLocal() as db:
        db_v1 = (await db.execute(select(Vacancy).where(Vacancy.id == v1_id))).scalar_one()
        assert db_v1.offer_made == 3
        assert db_v1.offer_accepted_cnt == 1

    async with SessionLocal() as db:
        anna_ev = (
            await db.execute(
                select(VacancyCandidateEvent).where(VacancyCandidateEvent.id == ev_a["id"])
            )
        ).scalar_one()
        assert anna_ev.stage == "Отказ финалисту"
        assert anna_ev.offer_rejection_reason == "Выбрали другого кандидата"
        assert anna_ev.offer_made_week == 50
        assert anna_ev.rejected_week == 53

        wrs = {
            (w.week_number, w.year): (w.offer_made, w.offer_accepted)
            for w in (
                await db.execute(select(WeeklyReport).where(WeeklyReport.vacancy_id == v1_id))
            ).scalars().all()
        }
        assert wrs[(50, 2026)] == (2, 0), wrs
        assert wrs[(51, 2026)] == (0, 0), wrs
        assert wrs[(52, 2026)] == (0, 0), wrs
        assert wrs[(53, 2026)] == (1, 1), wrs

        hist_rows = (
            await db.execute(
                select(VacancyHistory).where(
                    VacancyHistory.vacancy_id == v1_id,
                    VacancyHistory.candidate_name_snapshot == "Анна Преоффер",
                )
            )
        ).scalars().all()
        assert any("Выбрали другого кандидата" in (h.changes or "") for h in hist_rows)

    dash_final = (await client.get("/api/dashboards/metrics", headers=h_adm)).json()
    fmap_final = _funnel_map(dash_final)
    assert fmap_final["Оффер сделан"] == 3
    assert fmap_final["Оффер принят"] == 1
    fin_rej_map = {
        x["reason"]: x["value"] for x in dash_final.get("chart_finalist_rejections", [])
    }
    assert fin_rej_map.get("Выбрали другого кандидата") == 1, fin_rej_map


@pytest.mark.asyncio
async def test_reopen_only_when_no_active_candidates_remain(multi_ctx):
    client = multi_ctx["client"]
    h_rec = multi_ctx["headers"]["rec"]
    st = multi_ctx["statuses"]

    v2_id = (
        await client.post(
            "/api/vacancies",
            headers=h_rec,
            json={"position_name": "QA Lead", "status_id": st["Открыта"], "open_date": "2026-12-01"},
        )
    ).json()["id"]

    ev1 = (
        await client.post(
            "/api/events/candidates",
            headers=h_rec,
            json={"vacancy_id": v2_id, "candidate_name": "Кандидат 1", "stage": "Оффер", "report_week_number": 50, "report_year": 2026},
        )
    ).json()
    ev2 = (
        await client.post(
            "/api/events/candidates",
            headers=h_rec,
            json={"vacancy_id": v2_id, "candidate_name": "Кандидат 2", "stage": "Преоффер", "report_week_number": 50, "report_year": 2026},
        )
    ).json()

    # Отказ Кандидату 1 -> остаётся Кандидат 2 (Преоффер), вакансия НЕ «Открыта»
    await client.patch(
        f"/api/events/candidates/{ev1['id']}",
        headers=h_rec,
        json={"stage": "Отказ от оффера", "offer_rejection_reason": "Контроффер от текущего работодателя", "report_week_number": 50, "report_year": 2026},
    )
    v2 = (await client.get(f"/api/vacancies/{v2_id}", headers=h_rec)).json()
    assert v2["status"]["value"] == "Преоффер"
    assert v2["candidate_name"] == "Кандидат 2"

    # Отказ Кандидату 2 -> активных не осталось -> вакансия возвращается в «Открыта»
    await client.patch(
        f"/api/events/candidates/{ev2['id']}",
        headers=h_rec,
        json={"stage": "Отказ финалисту", "offer_rejection_reason": "Не прошел проверку СБ", "report_week_number": 50, "report_year": 2026},
    )
    v2 = (await client.get(f"/api/vacancies/{v2_id}", headers=h_rec)).json()
    assert v2["status"]["value"] == "Открыта"
    assert v2["candidate_name"] is None
    assert v2["finalist_rejection_reason"] == "Не прошел проверку СБ"


@pytest.mark.asyncio
async def test_dashboard_filters_source_replacement_employment(multi_ctx):
    client = multi_ctx["client"]
    h_sa = multi_ctx["headers"]["sa"]
    st = multi_ctx["statuses"]
    src = multi_ctx["sources"]
    rep = multi_ctx["replacements"]
    emp = multi_ctx["employments"]

    # Создаём 3 вакансии с разными комбинациями Источник / Тип / Занятость
    vac_specs = [
        ("Vac A", st["Закрыта"], src["hh"], rep["new"], emp["main"], "2026-12-01", "2026-12-10"),
        ("Vac B", st["Закрыта"], src["rec"], rep["rep"], emp["main"], "2026-12-02", "2026-12-12"),
        ("Vac C", st["Открыта"], src["int"], rep["new"], emp["ext"], "2026-12-03", None),
    ]
    for name, status_id, source_id, rep_id, emp_id, open_d, close_d in vac_specs:
        r = await client.post(
            "/api/vacancies",
            headers=h_sa,
            json={
                "position_name": name,
                "status_id": status_id,
                "source_id": source_id,
                "replacement_type_id": rep_id,
                "employment_type_id": emp_id,
                "block_id": multi_ctx["blk_id"],
                "open_date": open_d,
                "close_date": close_d,
            },
        )
        assert r.status_code == 201, r.text

    # Без фильтров: все 3 вакансии и все опции в filters
    all_dash = (await client.get("/api/dashboards/metrics", headers=h_sa)).json()
    assert all_dash["chart2_open_closed"]["total"] == 3
    assert {o["id"] for o in all_dash["filters"]["sources"]} == {src["hh"], src["rec"], src["int"]}
    assert {o["id"] for o in all_dash["filters"]["replacement_types"]} == {rep["new"], rep["rep"]}
    assert {o["id"] for o in all_dash["filters"]["employment_types"]} == {emp["main"], emp["ext"]}

    # Фильтр по источнику hh -> 1 вакансия (Vac A), каскадно доступны только Новая и Основное
    by_src = (await client.get(f"/api/dashboards/metrics?source_ids={src['hh']}", headers=h_sa)).json()
    assert by_src["chart2_open_closed"]["total"] == 1
    assert by_src["chart2_open_closed"]["closed"] == 1
    assert {o["id"] for o in by_src["filters"]["replacement_types"]} == {rep["new"]}
    assert {o["id"] for o in by_src["filters"]["employment_types"]} == {emp["main"]}
    # В самом фильтре sources доступны все 3 (exclude_field="source")
    assert {o["id"] for o in by_src["filters"]["sources"]} == {src["hh"], src["rec"], src["int"]}

    # Фильтр по типу вакансии «Новая» -> 2 вакансии (Vac A + Vac C)
    by_rep = (await client.get(f"/api/dashboards/metrics?replacement_type_ids={rep['new']}", headers=h_sa)).json()
    assert by_rep["chart2_open_closed"]["total"] == 2
    assert {o["id"] for o in by_rep["filters"]["sources"]} == {src["hh"], src["int"]}

    # Фильтр по виду занятости «Внешнее совместительство» -> 1 вакансия (Vac C)
    by_emp = (await client.get(f"/api/dashboards/metrics?employment_type_ids={emp['ext']}", headers=h_sa)).json()
    assert by_emp["chart2_open_closed"]["total"] == 1
    assert by_emp["chart2_open_closed"]["open"] == 1
    assert {o["id"] for o in by_emp["filters"]["sources"]} == {src["int"]}

    # Комбинированный фильтр: Новая + Основное -> только Vac A
    by_combo = (
        await client.get(
            f"/api/dashboards/metrics?replacement_type_ids={rep['new']}&employment_type_ids={emp['main']}",
            headers=h_sa,
        )
    ).json()
    assert by_combo["chart2_open_closed"]["total"] == 1

    # Все 3 Excel-выгрузки дашборда принимают новые фильтры и возвращают 200 xlsx
    qs = f"source_ids={src['hh']}&replacement_type_ids={rep['new']}&employment_type_ids={emp['main']}"
    for ep in (
        "/api/dashboards/export/recruiter-load",
        "/api/dashboards/export/ivakhin-statuses",
        "/api/dashboards/export/closed-by-recruiter",
    ):
        resp = await client.get(f"{ep}?{qs}", headers=h_sa)
        assert resp.status_code == 200, f"{ep} -> {resp.status_code}"
        assert "spreadsheetml" in resp.headers.get("content-type", "")
