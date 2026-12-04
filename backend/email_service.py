from fastapi_mail import FastMail, MessageSchema, ConnectionConfig, MessageType
from pydantic import EmailStr
from typing import Optional
import os
import smtplib
import ssl
import logging
import aiosmtplib
from email_templates import (
    get_recruiter_weekly_reminder_html,
    get_registration_email_html,
    get_welcome_email_html,
    get_password_reset_email_html,
)

logger = logging.getLogger(__name__)

_DYNAMIC_SMTP_SETTINGS: dict[str, str] = {}


def get_smtp_setting(key: str, default: str = "") -> str:
    if key in _DYNAMIC_SMTP_SETTINGS and _DYNAMIC_SMTP_SETTINGS[key] is not None:
        return _DYNAMIC_SMTP_SETTINGS[key]
    return os.environ.get(key, default)


def set_dynamic_smtp_setting(key: str, val: str):
    _DYNAMIC_SMTP_SETTINGS[key] = val
    os.environ[key] = val


def update_env_file(key: str, value: str):
    """
    Обновляет или добавляет переменную в .env файл на диске, если он существует.
    """
    candidates = ["/app/.env", os.path.join(os.path.dirname(__file__), ".env")]
    for env_path in candidates:
        if os.path.exists(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
                found = False
                new_lines = []
                for line in lines:
                    stripped = line.strip()
                    if stripped.startswith(f"{key}=") or stripped.startswith(f"export {key}="):
                        new_lines.append(f"{key}={value}\n")
                        found = True
                    else:
                        new_lines.append(line)
                if not found:
                    new_lines.append(f"{key}={value}\n")
                with open(env_path, "w", encoding="utf-8") as f:
                    f.writelines(new_lines)
                logger.info(f"Updated {key} in {env_path}")
                break
            except Exception as e:
                logger.warning(f"Could not update {env_path}: {e}")


def _parse_bool_setting(key: str, default: bool) -> bool:
    raw = get_smtp_setting(key, "")
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() == "true"


def resolve_smtp_security(
    port: int,
    use_ssl: Optional[bool] = None,
    use_starttls: Optional[bool] = None,
    port_override: bool = False,
) -> tuple[bool, bool, bool]:
    """
    Определяет (use_ssl, use_starttls, allow_starttls_autodetect) по порту и настройкам SMTP.
    - Порт 465: SSL/TLS (без STARTTLS).
    - Порт 587: без SSL/TLS, по умолчанию STARTTLS (если явно не задано False).
    - Порт 25 и прочие: без принудительного STARTTLS; если SMTP_STARTTLS явно не отключен ("false"),
      используется автоопределение поддержки STARTTLS по EHLO (plain SMTP при отсутствии расширения).
    """
    explicit_starttls_raw = (
        "" if port_override else str(get_smtp_setting("SMTP_STARTTLS", "") or "").strip().lower()
    )

    if port == 465:
        resolved_ssl = True if use_ssl is None else use_ssl
        resolved_starttls = False
        allow_autodetect = False
    elif port == 587:
        resolved_ssl = False if use_ssl is None else use_ssl
        if use_starttls is not None:
            resolved_starttls = use_starttls
        else:
            resolved_starttls = False if explicit_starttls_raw == "false" else True
        allow_autodetect = False
    else:
        resolved_ssl = False if use_ssl is None else use_ssl
        if use_starttls is not None:
            resolved_starttls = use_starttls
        elif explicit_starttls_raw == "false":
            resolved_starttls = False
        elif explicit_starttls_raw == "true":
            resolved_starttls = True
        else:
            resolved_starttls = False
        allow_autodetect = (
            not resolved_ssl
            and use_starttls is not False
            and explicit_starttls_raw != "false"
        )
    return resolved_ssl, resolved_starttls, allow_autodetect


def check_smtp_connection(
    server: Optional[str] = None,
    port: Optional[int] = None,
    user: Optional[str] = None,
    pwd: Optional[str] = None,
    use_ssl: Optional[bool] = None,
    use_starttls: Optional[bool] = None,
) -> tuple[bool, str]:
    """
    Проверяет сетевое подключение, SSL/TLS рукопожатие и аутентификацию на SMTP сервере.
    Возвращает (успех: bool, сообщение_или_ошибка: str).
    """
    srv = (server or get_smtp_setting("SMTP_SERVER", "")).strip()
    saved_port = str(get_smtp_setting("SMTP_PORT", "") or "").strip()
    prt = int(port if port is not None else (saved_port or "587"))
    usr = (user if user is not None else get_smtp_setting("SMTP_USERNAME", "")).strip()
    password = (pwd if pwd is not None else get_smtp_setting("SMTP_PASSWORD", "")).strip()

    port_override = port is not None and bool(saved_port) and str(port) != saved_port
    use_ssl, use_starttls, allow_autodetect = resolve_smtp_security(
        prt, use_ssl=use_ssl, use_starttls=use_starttls, port_override=port_override
    )
    use_cred = _parse_bool_setting("SMTP_USE_CREDENTIALS", True)

    if not srv:
        return False, "SMTP сервер не настроен"

    # Если заглушка
    if use_cred and ("REPLACE_WITH" in password or not password):
        return False, "Пароль к почтовому сервису не задан"

    try:
        context = ssl.create_default_context()
        if not _parse_bool_setting("SMTP_VALIDATE_CERTS", True):
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE

        if use_ssl or prt == 465:
            with smtplib.SMTP_SSL(srv, prt, context=context, timeout=4) as s:
                if use_cred and usr and password:
                    s.login(usr, password)
                return True, "Связь с почтовым сервером установлена (авторизация успешна)"
        else:
            with smtplib.SMTP(srv, prt, timeout=4) as s:
                s.ehlo()
                has_starttls = s.has_extn("starttls")
                used_tls = False
                if allow_autodetect:
                    if has_starttls:
                        s.starttls(context=context)
                        s.ehlo()
                        used_tls = True
                    else:
                        logger.info(
                            "SMTP %s:%s не поддерживает STARTTLS, подключение в открытом канале",
                            srv,
                            prt,
                        )
                elif use_starttls:
                    s.starttls(context=context)
                    s.ehlo()
                    used_tls = True

                if use_cred and usr and password:
                    s.login(usr, password)
                channel_note = "STARTTLS" if used_tls else "открытый канал"
                return True, f"Связь с почтовым сервером установлена ({channel_note}, авторизация успешна)"
    except smtplib.SMTPAuthenticationError as e:
        err_text = e.smtp_error.decode("utf-8", errors="ignore") if hasattr(e, "smtp_error") and isinstance(e.smtp_error, bytes) else str(e)
        return False, f"Ошибка авторизации: неверный пароль или логин ({err_text})"
    except smtplib.SMTPConnectError as e:
        return False, f"Не удалось подключиться к {srv}:{prt}: {e}"
    except Exception as e:
        return False, f"Сбой подключения: {type(e).__name__}: {e}"


async def load_smtp_settings_from_db(db):
    """
    Загружает переопределенные системные настройки из БД при старте или запросе.
    """
    from models import SystemSetting
    from sqlalchemy import select
    try:
        res = await db.execute(select(SystemSetting).where(SystemSetting.key.like("SMTP_%")))
        rows = res.scalars().all()
        for r in rows:
            if r.value is not None:
                _DYNAMIC_SMTP_SETTINGS[r.key] = r.value
                os.environ[r.key] = r.value
    except Exception as e:
        logger.debug(f"Could not load smtp settings from DB: {e}")


def get_mail_config() -> ConnectionConfig:
    port = int(get_smtp_setting("SMTP_PORT", "587"))
    use_ssl, use_starttls, _ = resolve_smtp_security(port)
    mail_from = (
        get_smtp_setting("SMTP_FROM", "").strip()
        or get_smtp_setting("SMTP_USERNAME", "").strip()
        or "noreply@company.ru"
    )

    return ConnectionConfig(
        MAIL_USERNAME=get_smtp_setting("SMTP_USERNAME", ""),
        MAIL_PASSWORD=get_smtp_setting("SMTP_PASSWORD", ""),
        MAIL_FROM=mail_from,
        MAIL_PORT=port,
        MAIL_SERVER=get_smtp_setting("SMTP_SERVER", "smtp.company.ru"),
        MAIL_STARTTLS=use_starttls,
        MAIL_SSL_TLS=use_ssl,
        USE_CREDENTIALS=_parse_bool_setting("SMTP_USE_CREDENTIALS", True),
        VALIDATE_CERTS=_parse_bool_setting("SMTP_VALIDATE_CERTS", True),
        MAIL_FROM_NAME=get_smtp_setting("SMTP_FROM_NAME", "RMS"),
    )


async def probe_smtp_starttls(server: str, port: int, timeout: float = 4.0) -> Optional[bool]:
    """
    Проверяет через EHLO, рекламирует ли SMTP-сервер расширение STARTTLS.
    Возвращает True/False или None при сетевой недоступности.
    """
    client = aiosmtplib.SMTP(
        hostname=server,
        port=port,
        use_tls=False,
        start_tls=False,
        timeout=timeout,
    )
    try:
        await client.connect()
        await client.ehlo()
        return bool(client.supports_extension("starttls"))
    except Exception:
        return None
    finally:
        try:
            await client.quit()
        except Exception:
            client.close()


async def resolve_effective_mail_config() -> ConnectionConfig:
    """
    Возвращает ConnectionConfig с учётом EHLO-автоопределения STARTTLS для порта 25
    (если SMTP_STARTTLS явно не задан в "false").
    """
    base_conf = get_mail_config()
    _, _, allow_autodetect = resolve_smtp_security(base_conf.MAIL_PORT)
    if allow_autodetect:
        supports = await probe_smtp_starttls(base_conf.MAIL_SERVER, base_conf.MAIL_PORT)
        if supports is False:
            logger.info(
                "SMTP %s:%s не поддерживает STARTTLS по EHLO — отправка в открытом канале",
                base_conf.MAIL_SERVER,
                base_conf.MAIL_PORT,
            )
            return base_conf.model_copy(update={"MAIL_STARTTLS": False})
        if supports is True:
            return base_conf.model_copy(update={"MAIL_STARTTLS": True})
    return base_conf


async def send_via_fastmail(
    conf: ConnectionConfig,
    message: MessageSchema,
) -> ConnectionConfig:
    """
    Отправляет письмо через FastMail с защитой от принудительного STARTTLS на порту 25,
    если сервер не поддерживает STARTTLS. Возвращает фактически сработавший ConnectionConfig.
    """
    fm = FastMail(conf)
    try:
        await fm.send_message(message)
        return conf
    except Exception as exc:
        explicit_false = str(get_smtp_setting("SMTP_STARTTLS", "") or "").strip().lower() == "false"
        if (
            conf.MAIL_PORT not in (465, 587)
            and conf.MAIL_STARTTLS
            and not conf.MAIL_SSL_TLS
            and not explicit_false
            and "starttls" in str(exc).lower()
        ):
            logger.info(
                "SMTP %s:%s отклонил STARTTLS (%s) — повтор отправки в открытом канале",
                conf.MAIL_SERVER,
                conf.MAIL_PORT,
                exc,
            )
            plain_conf = conf.model_copy(update={"MAIL_STARTTLS": False})
            await FastMail(plain_conf).send_message(message)
            return plain_conf
        raise


def is_smtp_configured() -> bool:
    server = get_smtp_setting("SMTP_SERVER", "").strip()
    user = get_smtp_setting("SMTP_USERNAME", "").strip()
    pwd = get_smtp_setting("SMTP_PASSWORD", "").strip()
    use_cred = get_smtp_setting("SMTP_USE_CREDENTIALS", "True").lower() == "true"

    if not server:
        return False
    # Check default placeholders
    if "yandex" in server.lower() or "gmail" in server.lower():
        if "your_email" in user or "REPLACE_WITH" in pwd or not pwd:
            return False
    if use_cred and (not user or not pwd or "your_email" in user or "REPLACE_WITH" in pwd):
        return False
    return True


# Backward compatibility global conf
conf = get_mail_config()


async def send_registration_email(
    email: EmailStr,
    full_name: str,
    password: str,
    base_url: Optional[str] = None
) -> bool:
    if not is_smtp_configured():
        logger.warning("SMTP not configured. Printing registration credentials to console.")
        print("\n" + "=" * 55)
        print("[MOCK EMAIL] Регистрация в системе RMS")
        print(f"Кому: {email}")
        print(f"ФИО: {full_name}")
        print(f"Логин (Email): {email}")
        print(f"Временный пароль: {password}")
        print(f"Адрес системы: {base_url or 'http://rms-poc-sandbox.apps.stage.rt.ru/'}")
        print("=" * 55 + "\n")
        return False

    try:
        html_body = get_registration_email_html(
            full_name=full_name,
            email=email,
            password=password,
            base_url=base_url
        )

        message = MessageSchema(
            subject="Регистрация в системе RMS — Ваши учетные данные",
            recipients=[email],
            body=html_body,
            subtype=MessageType.html,
        )

        effective_conf = await resolve_effective_mail_config()
        await send_via_fastmail(effective_conf, message)
        logger.info(f"Registration email sent to {email}")
        return True

    except Exception as e:
        logger.error(f"Failed to send registration email to {email}: {str(e)}")
        print("\n" + "=" * 55)
        print(f"[EMAIL ERROR] Не удалось отправить письмо регистрации: {str(e)}")
        print("[MOCK EMAIL] Регистрация в системе RMS")
        print(f"Кому: {email}")
        print(f"Логин: {email}")
        print(f"Пароль: {password}")
        print("=" * 55 + "\n")
        return False


async def send_welcome_email(
    email: EmailStr,
    full_name: str,
    password: str,
    base_url: Optional[str] = None
) -> bool:
    return await send_registration_email(
        email=email,
        full_name=full_name,
        password=password,
        base_url=base_url
    )


async def send_password_reset_email(
    email: EmailStr,
    full_name: str,
    password: str,
    base_url: Optional[str] = None
) -> bool:
    if not is_smtp_configured():
        logger.warning(f"SMTP not configured. Printing reset credentials to console.")
        print("\n" + "=" * 55)
        print("[MOCK EMAIL] Сброс пароля в RMS")
        print(f"Кому: {email}")
        print(f"ФИО: {full_name}")
        print(f"Новый пароль: {password}")
        print(f"Адрес системы: {base_url or 'http://rms-poc-sandbox.apps.stage.rt.ru/'}")
        print("=" * 55 + "\n")
        return False

    try:
        html_body = get_password_reset_email_html(
            full_name=full_name,
            email=email,
            password=password,
            base_url=base_url
        )

        message = MessageSchema(
            subject="RMS - Сброс пароля",
            recipients=[email],
            body=html_body,
            subtype=MessageType.html,
        )

        effective_conf = await resolve_effective_mail_config()
        await send_via_fastmail(effective_conf, message)
        logger.info(f"Password reset email sent to {email}")
        return True

    except Exception as e:
        logger.error(f"Failed to send reset email to {email}: {str(e)}")
        print("\n" + "=" * 50)
        print(f"[EMAIL ERROR] Не удалось отправить email: {str(e)}")
        print(f"[MOCK EMAIL] Сброс пароля")
        print(f"Login: {email}")
        print(f"Новый пароль: {password}")
        print("=" * 50 + "\n")
        return False


async def send_recruiter_weekly_reminder(recipients: list[str], base_url: Optional[str] = None) -> dict:
    resolved_url = (base_url or os.environ.get("RMS_BASE_URL", "http://rms-poc-sandbox.apps.stage.rt.ru")).rstrip('/')
    subject = "Заполнение отчётности в RMS"
    text_content = (
        "Добрый день!\n\n"
        "Напоминаем о необходимости заполнить отчёт по вакансиям за текущую неделю.\n"
        "Срок заполнения — сегодня до 14.00 по мск.\n\n"
        f"Система: {resolved_url}/\n"
        "Инструкция по работе в системе: \\\\ks.rt.ru\\RT\\Общая\\Локальные\\БАЗА_ЗНАНИЙ\\Рекрутинг\\RMS в системе\n\n"
        "С уважением,\n"
        "Команда RMS"
    )

    html_content = get_recruiter_weekly_reminder_html(base_url=resolved_url)

    clean_recipients = [r.strip() for r in recipients if r and "@" in r]
    if not clean_recipients:
        logger.warning("No valid recipients provided for weekly reminder.")
        return {"sent": 0, "failed": 0, "recipients": [], "status": "no_recipients"}

    configured = is_smtp_configured()
    if not configured:
        logger.info(f"[MOCK EMAIL] Еженедельное напоминание рекрутерам (SMTP не настроен): {len(clean_recipients)} получателей")
        print("\n" + "=" * 60)
        print("[MOCK EMAIL] Еженедельное напоминание рекрутерам о заполнении отчета")
        print(f"Количество получателей: {len(clean_recipients)}")
        print(f"Получатели: {', '.join(clean_recipients)}")
        print(f"Тема: {subject}")
        print("-" * 60)
        print(text_content)
        print("=" * 60 + "\n")
        return {
            "sent": len(clean_recipients),
            "failed": 0,
            "mock": True,
            "recipients": clean_recipients,
            "status": "mock_sent",
        }

    conf = await resolve_effective_mail_config()

    sent_count = 0
    failed_recipients = []

    for email in clean_recipients:
        try:
            message = MessageSchema(
                subject=subject,
                recipients=[email],
                body=html_content,
                subtype=MessageType.html,
            )
            conf = await send_via_fastmail(conf, message)
            sent_count += 1
            logger.info(f"Weekly reminder email sent to {email}")
        except Exception as e:
            failed_recipients.append({"email": email, "error": str(e)})
            logger.error(f"Failed to send weekly reminder to {email}: {e}")

    return {
        "sent": sent_count,
        "failed": len(failed_recipients),
        "mock": False,
        "recipients": clean_recipients,
        "failed_recipients": failed_recipients,
        "status": "sent" if sent_count > 0 else "failed",
    }
