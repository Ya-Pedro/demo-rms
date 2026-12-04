import logging
import os
import asyncio
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import User, UserRole, SystemSetting
from auth import get_current_active_admin, get_current_user
from email_templates import (
    get_password_reset_email_html,
    get_recruiter_weekly_reminder_html,
    get_registration_email_html,
)
from email_service import (
    is_smtp_configured,
    send_recruiter_weekly_reminder,
    send_registration_email,
    get_smtp_setting,
    set_dynamic_smtp_setting,
    update_env_file,
    check_smtp_connection,
    load_smtp_settings_from_db,
    resolve_smtp_security,
    probe_smtp_starttls,
)
from services.scheduler_service import (
    run_weekly_reminder_job,
    get_scheduler,
    get_next_friday_13_msk,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["Уведомления"])

SMTP_MANAGER_EMAILS = {"yuliya.e.novikova@rt.ru", "irek.nasibullin@rt.ru"}


def require_smtp_manager(current_user: User = Depends(get_current_user)) -> User:
    if not current_user:
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    email = (current_user.email or "").strip().lower()
    if email not in SMTP_MANAGER_EMAILS:
        raise HTTPException(
            status_code=403,
            detail="Настройки почтового сервиса доступны только уполномоченным администраторам",
        )
    return current_user


class TestEmailRequest(BaseModel):
    recipient: EmailStr
    template: Optional[str] = "reminder"  # "reminder", "registration", "all"


class SmtpPasswordUpdateRequest(BaseModel):
    password: str
    username: Optional[str] = None
    from_email: Optional[str] = None
    server: Optional[str] = None
    port: Optional[int] = None


class SmtpTestConnectionRequest(BaseModel):
    password: Optional[str] = None
    username: Optional[str] = None
    server: Optional[str] = None
    port: Optional[int] = None


class SmtpSelfTestRequest(BaseModel):
    template: Optional[str] = "reminder"  # "reminder", "registration", "all"


@router.get("/preview/{template}", response_class=HTMLResponse)
async def preview_email_template(template: str, request: Request):
    """
    HTML-предпросмотр почтовых шаблонов RMS в едином стиле RMS.html.
    Доступные варианты template: reminder, weekly-reminder, registration, password-reset.
    """
    fwd_proto = request.headers.get("x-forwarded-proto")
    host = request.headers.get("host")
    if fwd_proto and host:
        base_url = f"{fwd_proto.split(',')[0].strip()}://{host}".rstrip("/")
    else:
        base_url = str(request.base_url).rstrip("/")

    key = template.strip().lower()
    demo_args = {
        "full_name": "Смирнов Алексей Викторович",
        "email": "a.smirnov@rt.ru",
        "base_url": base_url,
    }
    templates = {
        "reminder": lambda: get_recruiter_weekly_reminder_html(base_url=base_url),
        "weekly-reminder": lambda: get_recruiter_weekly_reminder_html(base_url=base_url),
        "get_recruiter_weekly_reminder_html": lambda: get_recruiter_weekly_reminder_html(base_url=base_url),
        "registration": lambda: get_registration_email_html(**demo_args, password="DemoPassword2026!"),
        "welcome": lambda: get_registration_email_html(**demo_args, password="DemoPassword2026!"),
        "get_registration_email_html": lambda: get_registration_email_html(**demo_args, password="DemoPassword2026!"),
        "password-reset": lambda: get_password_reset_email_html(**demo_args, password="ResetPassword2026!"),
        "password_reset": lambda: get_password_reset_email_html(**demo_args, password="ResetPassword2026!"),
        "reset": lambda: get_password_reset_email_html(**demo_args, password="ResetPassword2026!"),
        "get_password_reset_email_html": lambda: get_password_reset_email_html(**demo_args, password="ResetPassword2026!"),
    }
    renderer = templates.get(key)
    if renderer is None:
        raise HTTPException(
            status_code=404,
            detail="Неизвестный шаблон письма. Доступно: reminder, registration, password-reset",
        )
    return HTMLResponse(content=renderer())


@router.get("/status")
async def get_notification_status(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_admin),
):
    """
    Возвращает статус планировщика рассылок и настройки почты.
    Доступно администраторам и супер-администраторам.
    """
    scheduler = get_scheduler()
    scheduler_info = scheduler.get_status() if scheduler else None

    # Подсчет активных рекрутеров
    stmt = select(func.count(User.id)).where(
        User.role == UserRole.RECRUITER,
        User.is_active == True,
    )
    recruiters_count = (await db.execute(stmt)).scalar() or 0

    return {
        "smtp_configured": is_smtp_configured(),
        "active_recruiters_count": recruiters_count,
        "next_weekly_reminder_msk": get_next_friday_13_msk().isoformat(),
        "scheduler": scheduler_info,
    }


@router.get("/smtp-settings")
async def get_smtp_settings(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_smtp_manager),
):
    """
    Получить текущие настройки и статус подключения к SMTP.
    Доступно только Yuliya.e.novikova@rt.ru и супер-администраторам.
    """
    await load_smtp_settings_from_db(db)
    pwd = get_smtp_setting("SMTP_PASSWORD", "")
    has_pwd = bool(pwd and "REPLACE_WITH" not in pwd)

    if has_pwd:
        connected, conn_msg = await asyncio.to_thread(check_smtp_connection)
    else:
        connected, conn_msg = False, "Пароль к почтовому сервису не задан"

    res = await db.execute(select(SystemSetting).where(SystemSetting.key == "SMTP_PASSWORD"))
    setting_row = res.scalar_one_or_none()

    smtp_port = int(get_smtp_setting("SMTP_PORT", "587"))
    effective_ssl, effective_starttls, _ = resolve_smtp_security(smtp_port)

    return {
        "smtp_server": get_smtp_setting("SMTP_SERVER", "smtp.company.ru"),
        "smtp_port": smtp_port,
        "smtp_username": get_smtp_setting("SMTP_USERNAME", ""),
        "smtp_from": get_smtp_setting("SMTP_FROM", ""),
        "smtp_ssl_tls": effective_ssl,
        "smtp_starttls": effective_starttls,
        "password_configured": has_pwd,
        "is_smtp_configured": is_smtp_configured(),
        "connected": connected,
        "connection_message": conn_msg,
        "manager_email": current_user.email,
        "current_user_email": current_user.email,
        "updated_at": setting_row.updated_at.isoformat() if setting_row and setting_row.updated_at else None,
        "updated_by": setting_row.updated_by if setting_row else None,
    }


@router.post("/smtp-settings")
async def update_smtp_settings(
    body: SmtpPasswordUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_smtp_manager),
):
    """
    Обновить пароль (и при необходимости другие параметры) почтового сервера.
    Доступно только Yuliya.e.novikova@rt.ru и супер-администраторам.
    """
    new_pwd = body.password.strip()
    if not new_pwd:
        raise HTTPException(status_code=400, detail="Пароль не может быть пустым")

    srv = body.server or get_smtp_setting("SMTP_SERVER", "")
    prt = body.port or int(get_smtp_setting("SMTP_PORT", "465"))
    usr = body.username or get_smtp_setting("SMTP_USERNAME", "")

    connected, conn_msg = await asyncio.to_thread(
        check_smtp_connection, server=srv, port=prt, user=usr, pwd=new_pwd
    )

    async def _save_setting(k: str, v: str, desc: str):
        res = await db.execute(select(SystemSetting).where(SystemSetting.key == k))
        row = res.scalar_one_or_none()
        if not row:
            row = SystemSetting(key=k, value=v, description=desc, updated_by=current_user.email)
            db.add(row)
        else:
            row.value = v
            row.updated_by = current_user.email
            row.updated_at = func.now()
        set_dynamic_smtp_setting(k, v)
        update_env_file(k, v)

    await _save_setting("SMTP_PASSWORD", new_pwd, "Пароль SMTP сервиса")
    if body.username:
        await _save_setting("SMTP_USERNAME", body.username.strip(), "Логин SMTP сервиса")
    if body.from_email:
        await _save_setting("SMTP_FROM", body.from_email.strip(), "Адрес отправителя SMTP")
    if body.server:
        await _save_setting("SMTP_SERVER", body.server.strip(), "Хост SMTP сервера")
    if body.port:
        await _save_setting("SMTP_PORT", str(body.port), "Порт SMTP сервера")

    if body.port or prt == 25:
        if prt == 465:
            await _save_setting("SMTP_SSL_TLS", "True", "Использовать SSL/TLS")
            await _save_setting("SMTP_STARTTLS", "False", "Использовать STARTTLS")
        elif prt == 587:
            await _save_setting("SMTP_SSL_TLS", "False", "Использовать SSL/TLS")
            await _save_setting("SMTP_STARTTLS", "True", "Использовать STARTTLS")
        else:
            await _save_setting("SMTP_SSL_TLS", "False", "Использовать SSL/TLS")
            supports_starttls = await probe_smtp_starttls(srv, prt)
            starttls_flag = "True" if supports_starttls is True else "False"
            await _save_setting("SMTP_STARTTLS", starttls_flag, "Использовать STARTTLS")

    await db.commit()

    return {
        "success": True,
        "connected": connected,
        "message": conn_msg if connected else f"Пароль сохранен, но почтовый сервер сообщил: {conn_msg}",
    }


@router.post("/smtp-test-connection")
async def test_smtp_connection_endpoint(
    body: Optional[SmtpTestConnectionRequest] = None,
    current_user: User = Depends(require_smtp_manager),
):
    """
    Проверка связи с SMTP сервером с текущим или переданным паролем.
    """
    req = body or SmtpTestConnectionRequest()
    connected, conn_msg = await asyncio.to_thread(
        check_smtp_connection,
        server=req.server,
        port=req.port,
        user=req.username,
        pwd=req.password,
    )
    return {
        "connected": connected,
        "message": conn_msg,
    }


@router.post("/smtp-send-test")
async def send_self_test_email(
    request: Request,
    body: Optional[SmtpSelfTestRequest] = None,
    current_user: User = Depends(require_smtp_manager),
):
    """
    Отправка тестового письма исключительно на адрес текущего пользователя (Yuliya.e.novikova@rt.ru).
    """
    recipient = current_user.email
    origin = request.headers.get("origin") or request.headers.get("referer")
    base_url = None
    if origin:
        from urllib.parse import urlparse
        parsed = urlparse(origin)
        if parsed.scheme and parsed.netloc:
            base_url = f"{parsed.scheme}://{parsed.netloc}"

    template = (body.template if body and body.template else "reminder").lower()

    if not is_smtp_configured():
        raise HTTPException(
            status_code=400,
            detail="Почтовый сервис не настроен: пароль не задан. Сначала сохраните актуальный пароль.",
        )

    results = {}
    if template in ("registration", "all"):
        reg_res = await send_registration_email(
            email=recipient,
            full_name=current_user.full_name or "Юлия Новикова",
            password="DemoPassword2026!",
            base_url=base_url,
        )
        results["registration"] = {
            "status": "sent" if reg_res else "failed",
            "success": bool(reg_res),
        }

    if template in ("reminder", "all"):
        rem_res = await send_recruiter_weekly_reminder([recipient], base_url=base_url)
        results["reminder"] = rem_res
        if rem_res.get("failed", 0) > 0:
            failed_list = rem_res.get("failed_recipients", [])
            err_text = failed_list[0].get("error") if failed_list else "Ошибка отправки"
            raise HTTPException(
                status_code=400,
                detail=f"Не удалось отправить тестовое письмо: {err_text}",
            )

    return {
        "success": True,
        "recipient": recipient,
        "message": f"Тестовое письмо успешно отправлено на {recipient}",
        "template": template,
        "delivery": results,
    }


@router.post("/send-weekly-reminder")
async def trigger_weekly_reminder(
    current_user: User = Depends(get_current_active_admin),
):
    """
    Ручной запуск рассылки еженедельного напоминания рекрутерам.
    Позволяет администратору протестировать или внепланово разослать отбивку.
    """
    logger.info(f"Пользователь {current_user.email} инициировал ручную отправку еженедельного напоминания")
    result = await run_weekly_reminder_job(force=True)
    return result


@router.post("/test-email")
async def send_test_email(
    request: Request,
    body: TestEmailRequest,
    current_user: User = Depends(get_current_active_admin),
):
    """
    Тестовая отправка писем на конкретный указанный email.
    Параметр template: 'reminder' (напоминание в пятницу), 'registration' (письмо регистрации) или 'all' (оба письма).
    """
    logger.info(f"Тестовая отправка письма ({body.template}) на {body.recipient} от {current_user.email}")
    origin = request.headers.get("origin") or request.headers.get("referer")
    base_url = None
    if origin:
        from urllib.parse import urlparse
        parsed = urlparse(origin)
        if parsed.scheme and parsed.netloc:
            base_url = f"{parsed.scheme}://{parsed.netloc}"

    results = {}

    if body.template in ("registration", "all"):
        reg_res = await send_registration_email(
            email=body.recipient,
            full_name="Тестовый Пользователь",
            password="DemoPass123!",
            base_url=base_url,
        )
        results["registration"] = {
            "status": "sent" if reg_res else ("mock_printed" if not is_smtp_configured() else "failed"),
            "success": reg_res or (not is_smtp_configured()),
        }

    if body.template in ("reminder", "all"):
        rem_res = await send_recruiter_weekly_reminder([body.recipient], base_url=base_url)
        results["reminder"] = rem_res

    return {
        "success": True,
        "recipient": body.recipient,
        "template": body.template,
        "smtp_configured": is_smtp_configured(),
        "delivery": results,
    }
