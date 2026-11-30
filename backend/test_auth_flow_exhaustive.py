"""
Исчерпывающий регрессионный тест-сьют авторизации RMS:
- регистронезависимый и пробелоустойчивый вход по email (включая mixed-case записи в БД);
- устойчивость /api/auth/login при падении Redis (без NameError/500 и slowapi fallback);
- конкурентный /api/auth/refresh из нескольких вкладок (grace-окно + атомарный отзыв);
- мультисессии, одиночный logout и logout-all;
- временный пароль и 2FA;
- аудит входа (user_email в audit_log) и конфиг Nginx.
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

os.environ["RMS_ALLOW_DEFAULT_SECRET"] = "1"
os.environ["SECRET_KEY"] = "test-auth-flow-secret-key-not-for-prod"
os.environ["ENV"] = "development"

_TMP_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_TMP_DB.close()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP_DB.name}"

import httpx
import pyotp
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

import auth as auth_mod
import database
import routers.auth_router as auth_router_mod
import server as server_mod
from database import Base, get_db
from middleware.audit import AuditLog
from models import User, UserRole
from services.refresh_token import ACCESS_TOKEN_EXPIRE_MINUTES


class FakePipeline:
    def __init__(self, r):
        self._r = r
        self._ops = []

    def incr(self, k):
        self._ops.append(("incr", k))
        return self

    def expire(self, k, ttl):
        self._ops.append(("expire", k, ttl))
        return self

    def sadd(self, k, *vals):
        self._ops.append(("sadd", k, vals))
        return self

    def execute(self):
        out = []
        for op in self._ops:
            if op[0] == "incr":
                cur = int(self._r.kv.get(op[1], "0")) + 1
                self._r.kv[op[1]] = str(cur)
                out.append(cur)
            elif op[0] == "expire":
                out.append(True)
            elif op[0] == "sadd":
                s = self._r.sets.setdefault(op[1], set())
                s.update(op[2])
                out.append(len(op[2]))
        return out


class FakeRedis:
    def __init__(self):
        self.kv = {}
        self.sets = {}
        self.broken = False

    def _guard(self):
        if self.broken:
            raise ConnectionError("Simulated Redis outage")

    def pipeline(self):
        self._guard()
        return FakePipeline(self)

    def get(self, k):
        self._guard()
        return self.kv.get(k)

    def set(self, k, val, ex=None, nx=False):
        self._guard()
        if nx and k in self.kv:
            return False
        self.kv[k] = val
        return True

    def setex(self, k, ttl, val):
        self._guard()
        self.kv[k] = val
        return True

    def delete(self, *keys):
        self._guard()
        for k in keys:
            self.kv.pop(k, None)
            self.sets.pop(k, None)
        return len(keys)

    def srem(self, k, *vals):
        self._guard()
        s = self.sets.get(k, set())
        for v in vals:
            s.discard(v)
        return 1

    def smembers(self, k):
        self._guard()
        return set(self.sets.get(k, set()))

    def sismember(self, k, v):
        self._guard()
        return v in self.sets.get(k, set())

    def exists(self, k):
        self._guard()
        return int(k in self.kv or (k in self.sets and len(self.sets[k]) > 0))


async def run_tests():
    engine = create_async_engine(os.environ["DATABASE_URL"], echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    database.engine = engine
    database.AsyncSessionLocal = async_session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with async_session() as s:
            yield s

    server_mod.app.dependency_overrides[get_db] = override_get_db
    FastAPICache.init(InMemoryBackend(), prefix="test-auth", key_builder=server_mod.rms_key_builder)

    fake_redis = FakeRedis()
    auth_mod._get_redis = lambda: fake_redis
    auth_router_mod._get_redis_client = lambda: fake_redis

    # Сидируем пользователей: mixed-case email, временный пароль, 2FA, неактивный, битый хэш
    async with async_session() as db:
        u_mixed = User(
            email="Yuliya.e.novikova@rt.ru",
            full_name="Новикова Юлия",
            role=UserRole.SUPERADMIN,
            hashed_password=auth_mod.get_password_hash("StrongPass!1"),
            is_active=True,
            is_temporary_password=False,
            is_2fa_enabled=False,
        )
        u_temp = User(
            email="temp.recruiter@rt.ru",
            full_name="Временный Пароль",
            role=UserRole.RECRUITER,
            hashed_password=auth_mod.get_password_hash("Temp123!"),
            is_active=True,
            is_temporary_password=True,
            is_2fa_enabled=False,
        )
        secret_2fa = pyotp.random_base32()
        u_2fa = User(
            email="sec.user@rt.ru",
            full_name="Пользователь 2FA",
            role=UserRole.ADMIN,
            hashed_password=auth_mod.get_password_hash("TwoFaPass!1"),
            is_active=True,
            is_temporary_password=False,
            is_2fa_enabled=True,
            totp_secret=secret_2fa,
        )
        u_inactive = User(
            email="blocked@rt.ru",
            full_name="Отключённый",
            role=UserRole.RECRUITER,
            hashed_password=auth_mod.get_password_hash("BlockedPass!1"),
            is_active=False,
        )
        u_corrupt = User(
            email="corrupt@rt.ru",
            full_name="Битый хэш",
            role=UserRole.RECRUITER,
            hashed_password="not-a-valid-bcrypt-hash",
            is_active=True,
        )
        db.add_all([u_mixed, u_temp, u_2fa, u_inactive, u_corrupt])
        await db.commit()

    transport = httpx.ASGITransport(app=server_mod.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Регистронезависимость + пробелы/невидимые символы в email при наличии mixed-case в БД
        for variant in [
            "yuliya.e.novikova@rt.ru",
            " Yuliya.E.Novikova@RT.RU\u200b ",
            "YULIYA.E.NOVIKOVA@rt.ru",
        ]:
            r = await client.post("/api/auth/login", json={"email": variant, "password": "StrongPass!1"})
            assert r.status_code == 200, f"Login failed for {variant!r}: {r.status_code} {r.text}"
            tok = r.json()["access_token"]
            me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
            assert me.status_code == 200, f"/auth/me failed for {variant!r}: {me.status_code} {me.text}"
            assert me.json()["email"] == "Yuliya.e.novikova@rt.ru"

        # 2. Неверный пароль и битый хэш должны возвращать 401, а не 500
        r_bad = await client.post("/api/auth/login", json={"email": "yuliya.e.novikova@rt.ru", "password": "wrong"})
        assert r_bad.status_code == 401
        r_corrupt = await client.post("/api/auth/login", json={"email": "corrupt@rt.ru", "password": "anything"})
        assert r_corrupt.status_code == 401
        r_inactive = await client.post("/api/auth/login", json={"email": "blocked@rt.ru", "password": "BlockedPass!1"})
        assert r_inactive.status_code == 403

        # 3. Устойчивость входа при падении Redis (нет NameError: logger и нет 500)
        fake_redis.broken = True
        r_no_redis = await client.post("/api/auth/login", json={"email": "yuliya.e.novikova@rt.ru", "password": "StrongPass!1"})
        assert r_no_redis.status_code == 200, f"Login crashed without Redis: {r_no_redis.status_code} {r_no_redis.text}"
        r_bad_no_redis = await client.post("/api/auth/login", json={"email": "yuliya.e.novikova@rt.ru", "password": "wrong"})
        assert r_bad_no_redis.status_code == 401
        fake_redis.broken = False

        # 4. Мультисессии и одиночный logout vs logout-all
        auth_mod._session_cache.clear()
        tab1 = (await client.post("/api/auth/login", json={"email": "yuliya.e.novikova@rt.ru", "password": "StrongPass!1"})).json()
        tab2 = (await client.post("/api/auth/login", json={"email": "yuliya.e.novikova@rt.ru", "password": "StrongPass!1"})).json()
        assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tab1['access_token']}"})).status_code == 200
        assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tab2['access_token']}"})).status_code == 200

        r_logout1 = await client.post(
            "/api/auth/logout",
            json={"refresh_token": tab1["refresh_token"]},
            headers={"Authorization": f"Bearer {tab1['access_token']}"},
        )
        assert r_logout1.status_code == 200
        assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tab2['access_token']}"})).status_code == 200

        # 5. Конкурентный /api/auth/refresh двумя одновременными запросами (с имитацией задержки БД 120мс)
        import services.refresh_token as rt_svc
        orig_create_rt = rt_svc.create_refresh_token
        async def slow_create_rt(db, uid, ip=None):
            await asyncio.sleep(0.12)
            return await orig_create_rt(db, uid, ip=ip)
        rt_svc.create_refresh_token = slow_create_rt
        try:
            r1, r2 = await asyncio.gather(
                client.post("/api/auth/refresh", json={"refresh_token": tab2["refresh_token"]}),
                client.post("/api/auth/refresh", json={"refresh_token": tab2["refresh_token"]}),
            )
        finally:
            rt_svc.create_refresh_token = orig_create_rt
        assert r1.status_code == 200, f"Concurrent refresh 1 failed: {r1.status_code} {r1.text}"
        assert r2.status_code == 200, f"Concurrent refresh 2 failed: {r2.status_code} {r2.text}"
        assert r1.json()["refresh_token"] == r2.json()["refresh_token"]

        # После сброса grace-окна старый refresh_token не должен приниматься
        fake_redis.kv.pop(f"rotated_refresh:{tab2['refresh_token']}", None)
        r_stale = await client.post("/api/auth/refresh", json={"refresh_token": tab2["refresh_token"]})
        assert r_stale.status_code == 401

        new_acc = r1.json()["access_token"]
        r_logout_all = await client.post("/api/auth/logout-all", headers={"Authorization": f"Bearer {new_acc}"})
        assert r_logout_all.status_code == 200
        assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_acc}"})).status_code == 401

        # 6. Защита от создания дубликата пользователя с другим регистром + нормализация email
        sup_tok = (await client.post("/api/auth/login", json={"email": "yuliya.e.novikova@rt.ru", "password": "StrongPass!1"})).json()["access_token"]
        r_dup = await client.post(
            "/api/users",
            headers={"Authorization": f"Bearer {sup_tok}"},
            json={
                "email": "YULIYA.E.NOVIKOVA@rt.ru",
                "full_name": "Дубликат",
                "role": "recruiter",
                "password": "Password123!",
            },
        )
        assert r_dup.status_code == 400
        r_create = await client.post(
            "/api/users",
            headers={"Authorization": f"Bearer {sup_tok}"},
            json={
                "email": " New.User@RT.RU ",
                "full_name": "Новый",
                "role": "recruiter",
                "password": "Password123!",
            },
        )
        assert r_create.status_code == 201, r_create.text
        assert r_create.json()["email"] == "new.user@rt.ru"

        # 7. Временный пароль + смена пароля
        r_tmp = await client.post("/api/auth/login", json={"email": "TEMP.RECRUITER@rt.ru", "password": "Temp123!"})
        assert r_tmp.status_code == 200
        assert r_tmp.json()["is_temporary_password"] is True
        tmp_tok = r_tmp.json()["access_token"]
        r_chg = await client.post(
            "/api/auth/change-password",
            headers={"Authorization": f"Bearer {tmp_tok}"},
            json={"new_password": "NewStrong!1", "confirm_password": "NewStrong!1"},
        )
        assert r_chg.status_code == 200
        r_relogin = await client.post("/api/auth/login", json={"email": "temp.recruiter@rt.ru", "password": "NewStrong!1"})
        assert r_relogin.status_code == 200
        assert r_relogin.json()["is_temporary_password"] is False

        # 8. 2FA поток
        r_2fa_1 = await client.post("/api/auth/login", json={"email": "SEC.USER@rt.ru", "password": "TwoFaPass!1"})
        assert r_2fa_1.status_code == 200
        assert r_2fa_1.json()["requires_2fa"] is True
        code = pyotp.TOTP(secret_2fa).now()
        r_2fa_2 = await client.post(
            "/api/auth/2fa/verify",
            json={"temp_token": r_2fa_1.json()["temp_token"], "code": code},
        )
        assert r_2fa_2.status_code == 200
        assert r_2fa_2.json()["access_token"]

        # 9. Брутфорс-блокировка (10 попыток) и сброс при успешном входе
        fake_redis.delete("login_fails:yuliya.e.novikova@rt.ru")
        for _ in range(10):
            rr = await client.post("/api/auth/login", json={"email": "yuliya.e.novikova@rt.ru", "password": "wrong"})
            assert rr.status_code == 401
        rr_lock = await client.post("/api/auth/login", json={"email": "yuliya.e.novikova@rt.ru", "password": "StrongPass!1"})
        assert rr_lock.status_code == 429

    # 10. Проверка записи user_email в audit_log (даём ensure_future завершиться)
    await asyncio.sleep(0.15)
    async with async_session() as db:
        audits = (
            await db.execute(
                select(AuditLog).where(AuditLog.path == "/api/auth/login")
            )
        ).scalars().all()
        assert len(audits) > 0
        assert all(a.user_email for a in audits), f"Found login audit without email: {[(a.action, a.user_email) for a in audits]}"

    # 11. Проверка Nginx конфига
    repo_nginx = Path(__file__).resolve().parent.parent / "frontend" / "nginx.conf"
    mnt_nginx = Path("/frontend/nginx.conf")
    nginx_path = repo_nginx if repo_nginx.exists() else mnt_nginx
    assert nginx_path.exists(), f"nginx.conf not found at {repo_nginx} or {mnt_nginx}"
    nginx_conf = nginx_path.read_text(encoding="utf-8")
    assert nginx_conf.count("limit_req_status 429;") == 4, "Each /api/auth/login location must return 429 instead of 503"
    assert "rate=30r/s" in nginx_conf
    assert nginx_conf.count("X-Forwarded-For") >= 8

    await engine.dispose()
    try:
        os.unlink(_TMP_DB.name)
    except OSError:
        pass

    print("ALL AUTH FLOW EXHAUSTIVE TESTS PASSED (100%)!")


if __name__ == "__main__":
    asyncio.run(run_tests())
