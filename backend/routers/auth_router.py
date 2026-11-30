\
\
\
\
\
\
\
\
\
\
\
\
\
\
\
   
import asyncio
import json
import logging
import re
import os
import hmac
import hashlib
import time
import secrets
from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from database import get_db
from models import User, UserRole
from schemas import (
    LoginRequest, Token, UserResponse,
    ChangePasswordRequest, ForgotPasswordRequest, ChangeOwnPasswordRequest,
    TwoFactorVerifyRequest, TwoFactorSetupResponse,
    TwoFactorConfirmRequest, TwoFactorDisableRequest,
)
from auth import (
    verify_password, create_access_token, get_current_user,
    get_password_hash, generate_random_password,
    set_active_session, remove_active_session, _invalidate_session_cache,
    _get_redis as _auth_get_redis,
)
from email_service import send_password_reset_email
from limiter import limiter, get_real_client_ip
from services.totp import generate_totp_secret, get_totp_uri, generate_qr_svg, verify_totp_code

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Аутентификация"])


async def _find_user_by_email(db: AsyncSession, raw_email: str) -> User | None:
    email_clean = (raw_email or "").strip().lower()
    if not email_clean:
        return None
    result = await db.execute(
        select(User)
        .where(func.lower(func.trim(User.email)) == email_clean)
        .order_by(User.is_active.desc(), User.id.asc())
    )
    return result.scalars().first()

                                                                                
                                                                  
                                            
_TEMP_TOKEN_SECRET = os.environ.get("SECRET_KEY", "dev-secret-key")
_TEMP_TOKEN_TTL = 300           

def _create_temp_token(user_id: int) -> str:
    ts = int(time.time())
    payload = f"{user_id}:{ts}"
    sig = hmac.new(_TEMP_TOKEN_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"

def _verify_temp_token(token: str) -> int | None:
                                                                       
    try:
        parts = token.split(":")
        if len(parts) != 3:
            return None
        user_id_str, ts_str, sig = parts
        payload = f"{user_id_str}:{ts_str}"
        expected_sig = hmac.new(_TEMP_TOKEN_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        if int(time.time()) - int(ts_str) > _TEMP_TOKEN_TTL:
            return None
        return int(user_id_str)
    except Exception:
        return None

def validate_password_strength(password: str) -> str | None:
\
\
\
\
\
\
\
\
       
    if len(password) < 8:
        return "Пароль должен быть не менее 8 символов"
    if not re.search(r'[A-ZА-ЯЁ]', password):
        return "Пароль должен содержать хотя бы одну заглавную букву"
    if not re.search(r'[!@#$%^&*()\-_=+\[\]{}|;:\'",.<>?/\\`~]', password):
        return "Пароль должен содержать хотя бы один спецсимвол (!@#$% и др.)"
    return None

def _get_client_ip(request: Request) -> str:
    return get_real_client_ip(request)

@router.post("/login")
@limiter.limit("120/minute")
async def login(
    login_data: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
\
\
\
\
\
\
\
       
    email_clean = (login_data.email or "").strip().lower()
    request.state.audit_user_email = email_clean
    fail_key = f"login_fails:{email_clean}"
    try:
        r = _get_redis_client()
        fails = r.get(fail_key)
        if fails and int(fails) >= 10:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Слишком много неудачных попыток входа для этого email. Подождите 5 минут."
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("Redis check login_fails error: %s", e)

    user = await _find_user_by_email(db, email_clean)
    password_ok = (
        await asyncio.to_thread(verify_password, login_data.password, user.hashed_password)
        if user
        else False
    )

    if not user or not password_ok:
        try:
            r = _get_redis_client()
            p = r.pipeline()
            p.incr(fail_key)
            p.expire(fail_key, 300)
            p.execute()
        except Exception as e:
            logger.warning("Redis incr login_fails error: %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный email или пароль",
            headers={"WWW-Authenticate": "Bearer"},
        )

    request.state.audit_user = user

    try:
        r = _get_redis_client()
        r.delete(fail_key)
    except Exception:
        pass

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Пользователь деактивирован"
        )

                                                                               
    if user.is_2fa_enabled:
        temp_token = _create_temp_token(user.id)
        return {
            "requires_2fa": True,
            "temp_token": temp_token,
        }

                                                                               
    return await _issue_tokens(db, user, request)

@router.post("/2fa/verify")
@limiter.limit("60/minute")
async def verify_2fa(
    data: TwoFactorVerifyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
\
\
\
\
       
    user_id = _verify_temp_token(data.temp_token)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Временный токен недействителен или истёк. Войдите заново.",
        )

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Пользователь не найден")

    if not verify_totp_code(user.totp_secret, data.code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный код двухфакторной аутентификации",
        )

    return await _issue_tokens(db, user, request)

async def _issue_tokens(db: AsyncSession, user: User, request: Request) -> dict:
\
\
\
\
\
\
\
\
\
       
    import secrets as _secrets
    from datetime import timedelta
    from services.refresh_token import create_refresh_token, revoke_all_user_tokens, ACCESS_TOKEN_EXPIRE_MINUTES as RT_EXPIRE
    client_ip = _get_client_ip(request)

                                                                                
    # revoke_all_user_tokens removed to support multi-tab

                                                                               
                                                                
                                                                               
    session_id = _secrets.token_hex(16)
    _invalidate_session_cache(user.id)   # сначала чистим старую запись из кэша
    set_active_session(user.id, session_id)  # потом записываем новую сессию (Redis + кэш)
    access_token = create_access_token(
        data={"sub": user.email, "role": user.role.value, "sid": session_id},
        expires_delta=timedelta(minutes=RT_EXPIRE),
    )
    refresh_token_val = await create_refresh_token(db, user.id, ip=client_ip)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token_val,
        "token_type": "bearer",
        "is_temporary_password": bool(user.is_temporary_password),
        "requires_2fa": False,
        "user": UserResponse.model_validate(user).model_dump(),
    }

                                                                              

                                                    
_TOTP_SETUP_TTL = 600

def _get_redis_client():
    return _auth_get_redis()

@router.get("/2fa/setup", response_model=TwoFactorSetupResponse)
async def setup_2fa(
    current_user: User = Depends(get_current_user),
):
\
\
\
\
\
\
\
       
    secret = generate_totp_secret()
    setup_id = secrets.token_hex(32)

                                             
    try:
        r = _get_redis_client()
        r.setex(f"totp_setup:{current_user.id}:{setup_id}", _TOTP_SETUP_TTL, secret)
    except Exception:
                                                                                 
        import logging as _log
        _log.getLogger(__name__).warning(
            "Redis недоступен для хранения TOTP-секрета. Секрет возвращается клиенту (небезопасно в prod)."
        )
        uri = get_totp_uri(secret, current_user.email)
        qr_svg = generate_qr_svg(secret, current_user.email)
        return TwoFactorSetupResponse(secret=secret, qr_svg=qr_svg, uri=uri, setup_id=setup_id)

    uri = get_totp_uri(secret, current_user.email)
    qr_svg = generate_qr_svg(secret, current_user.email)
                                                                        
    return TwoFactorSetupResponse(secret="", qr_svg=qr_svg, uri=uri, setup_id=setup_id)

class TwoFactorConfirmWithSecretRequest(TwoFactorConfirmRequest):
    secret: str = ""
    setup_id: str = ""

@router.post("/2fa/confirm")
@router.post("/2fa/activate")
async def activate_2fa(
    data: TwoFactorConfirmWithSecretRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
\
\
\
\
       
    secret = None

                                                        
    if data.setup_id:
        try:
            r = _get_redis_client()
            redis_key = f"totp_setup:{current_user.id}:{data.setup_id}"
            secret = r.get(redis_key)
            if secret:
                r.delete(redis_key)                               
        except Exception:
            pass

                                                             
    if not secret and data.secret:
        secret = data.secret

    if not secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Сессия настройки 2FA истекла. Начните настройку заново.",
        )

    if not verify_totp_code(secret, data.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Неверный код. Убедитесь что аутентификатор настроен правильно.",
        )
    current_user.totp_secret = secret
    current_user.is_2fa_enabled = True
    await db.commit()
    return {"message": "Двухфакторная аутентификация активирована"}

@router.post("/2fa/disable")
async def disable_2fa(
    data: TwoFactorDisableRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
\
\
       
    if not current_user.is_2fa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA не активирована",
        )
    if not verify_totp_code(current_user.totp_secret, data.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Неверный код двухфакторной аутентификации",
        )
    current_user.totp_secret = None
    current_user.is_2fa_enabled = False
    await db.commit()
    return {"message": "Двухфакторная аутентификация отключена"}

@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
                               
    return current_user

@router.post("/change-password")
async def change_password(
    data: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
\
\
\
       
    if data.new_password != data.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пароли не совпадают"
        )

    pwd_error = validate_password_strength(data.new_password)
    if pwd_error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=pwd_error
        )

    current_user.hashed_password = await asyncio.to_thread(get_password_hash, data.new_password)
    current_user.is_temporary_password = False
    await db.commit()

    return {"message": "Пароль успешно изменён"}

@router.post("/change-own-password")
async def change_own_password(
    data: ChangeOwnPasswordRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    user_email = (current_user.email or "").strip().lower()
    if user_email not in ("yuliya.e.novikova@rt.ru", "irek.nasibullin@rt.ru"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Смена пароля доступна только уполномоченным администраторам"
        )
                                                               
    if not await asyncio.to_thread(verify_password, data.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Неверный текущий пароль"
        )

    if data.new_password != data.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пароли не совпадают"
        )

    pwd_error = validate_password_strength(data.new_password)
    if pwd_error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=pwd_error
        )

    current_user.hashed_password = await asyncio.to_thread(get_password_hash, data.new_password)
    current_user.is_temporary_password = False
    await db.commit()

    return {"message": "Пароль успешно изменён"}

@router.post("/forgot-password")
@limiter.limit("5/15minute")
async def forgot_password(
    data: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
\
\
\
\
\
       
    user = await _find_user_by_email(db, data.email)

    if user and user.is_active:
        new_password = generate_random_password()
        user.hashed_password = await asyncio.to_thread(get_password_hash, new_password)
        user.is_temporary_password = True
        await db.commit()

        await send_password_reset_email(
            email=user.email,
            full_name=user.full_name,
            password=new_password
        )

    return {"message": "Если email зарегистрирован, новый пароль отправлен на почту"}

                                                                               
                         
                                                                               
from services.refresh_token import (
    create_refresh_token, validate_refresh_token,
    revoke_refresh_token, revoke_all_user_tokens,
    ACCESS_TOKEN_EXPIRE_MINUTES as RT_ACCESS_EXPIRE,
)
from datetime import timedelta
from pydantic import BaseModel as _BaseModel

class RefreshRequest(_BaseModel):
    refresh_token: str

@router.post("/refresh")
async def refresh_access_token(
    data: RefreshRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    rotated_key = f"rotated_refresh:{data.refresh_token}"
    inflight_key = f"refresh_inflight:{data.refresh_token}"

    async def _try_rotated_grace() -> dict | None:
        try:
            r = _get_redis_client()
            cached_raw = r.get(rotated_key)
            if not cached_raw:
                return None
            cached = json.loads(cached_raw)
            uid = cached.get("_user_id")
            if uid is not None:
                u_res = await db.execute(select(User).where(User.id == uid))
                u = u_res.scalar_one_or_none()
                if not u or not u.is_active:
                    return None
            return {
                "access_token": cached["access_token"],
                "refresh_token": cached["refresh_token"],
                "token_type": cached.get("token_type", "bearer"),
            }
        except Exception as exc:
            logger.warning("Redis rotated_refresh read error: %s", exc)
            return None

    async def _wait_for_rotated_grace() -> dict | None:
        grace = await _try_rotated_grace()
        if grace:
            return grace
        for _ in range(80):
            try:
                inflight = bool(_get_redis_client().exists(inflight_key))
            except Exception:
                inflight = False
            if not inflight:
                break
            await asyncio.sleep(0.025)
            grace = await _try_rotated_grace()
            if grace:
                return grace
        return await _try_rotated_grace()

    # Сначала проверяем grace-кэш (повторный или параллельный запрос уже ротированного токена)
    early_grace = await _try_rotated_grace()
    if early_grace:
        return early_grace

    token_obj = await validate_refresh_token(db, data.refresh_token)
    if not token_obj:
        grace = await _wait_for_rotated_grace()
        if grace:
            return grace
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh-токен недействителен или истёк",
        )

    result = await db.execute(select(User).where(User.id == token_obj.user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь деактивирован",
        )

    try:
        _get_redis_client().set(inflight_key, "1", ex=5, nx=True)
    except Exception:
        pass

    # Атомарный отзыв: победитель создаёт новый refresh и пишет grace-кэш; остальные ждут и получают его
    revoked_now = await revoke_refresh_token(db, data.refresh_token)
    if not revoked_now:
        grace = await _wait_for_rotated_grace()
        if grace:
            return grace
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh-токен недействителен или истёк",
        )

    try:
        new_session_id = secrets.token_hex(16)
        _invalidate_session_cache(user.id)
        set_active_session(user.id, new_session_id)
        new_access_token = create_access_token(
            data={"sub": user.email, "role": user.role.value, "sid": new_session_id},
            expires_delta=timedelta(minutes=RT_ACCESS_EXPIRE),
        )

        client_ip = _get_client_ip(request)
        new_refresh_token = await create_refresh_token(db, user.id, ip=client_ip)

        response_data = {
            "access_token": new_access_token,
            "refresh_token": new_refresh_token,
            "token_type": "bearer",
        }
        try:
            r = _get_redis_client()
            r.setex(rotated_key, 60, json.dumps({**response_data, "_user_id": user.id}))
        except Exception as exc:
            logger.warning("Redis rotated_refresh write error: %s", exc)
        return response_data
    finally:
        try:
            _get_redis_client().delete(inflight_key)
        except Exception:
            pass

@router.post("/logout")
async def logout(
    data: RefreshRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await revoke_refresh_token(db, data.refresh_token)
    try:
        from jose import jwt as _jwt
        from auth import SECRET_KEY as _SK, ALGORITHM as _ALG
        auth_hdr = request.headers.get("Authorization", "")
        if auth_hdr.startswith("Bearer "):
            payload = _jwt.decode(auth_hdr[7:].strip(), _SK, algorithms=[_ALG])
            sid = payload.get("sid")
            if sid:
                remove_active_session(current_user.id, sid)
    except Exception:
        pass
    return {"message": "Выход выполнен"}

@router.post("/logout-all")
async def logout_all(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from auth import clear_all_active_sessions
    count = await revoke_all_user_tokens(db, current_user.id)
    clear_all_active_sessions(current_user.id)
    return {"message": f"Все сессии завершены ({count})"}