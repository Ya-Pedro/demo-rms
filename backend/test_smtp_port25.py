import asyncio
import base64
import datetime
import ipaddress
import os
import socketserver
import ssl
import tempfile
import threading
from types import SimpleNamespace

os.environ.setdefault("RMS_ALLOW_DEFAULT_SECRET", "1")

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import email_service
import send_test_email
from database import Base
from models import SystemSetting, UserRole
from routers.notifications_router import SmtpPasswordUpdateRequest, update_smtp_settings


def _generate_self_signed_cert(cert_dir: str) -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = os.path.join(cert_dir, "cert.pem")
    key_path = os.path.join(cert_dir, "key.pem")
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_path, "wb") as f:
        f.write(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption(),
            )
        )
    return cert_path, key_path


class FakeSmtpServer:
    """Локальный TCP SMTP сервер для проверки plain SMTP (как smtp.rt.ru:25) и STARTTLS."""

    def __init__(self, advertise_starttls: bool = False, allowed_sender: str = "RMS@rt.ru"):
        self.advertise_starttls = advertise_starttls
        self.allowed_sender = allowed_sender.lower()
        self.expected_user = "RMS@gd.rt.ru"
        self.expected_pass = "SuperSecret123!"
        self.messages: list[dict] = []
        self.starttls_used = False
        self._tmpdir = tempfile.TemporaryDirectory()
        self._ssl_ctx: ssl.SSLContext | None = None
        if advertise_starttls:
            cert_path, key_path = _generate_self_signed_cert(self._tmpdir.name)
            self._ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self._ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)

        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def _send(self, line: str):
                self.wfile.write((line + "\r\n").encode("utf-8"))
                self.wfile.flush()

            def _rebind_streams(self, sock):
                self.connection = sock
                self.rfile = sock.makefile("rb", -1)
                self.wfile = sock.makefile("wb", 0)

            def handle(self):
                self._send("220 fake-smtp.local ESMTP Ready")
                authed = False
                mail_from = None
                rcpt_to = []
                in_data = False
                data_lines = []

                while True:
                    raw = self.rfile.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", errors="ignore").rstrip("\r\n")

                    if in_data:
                        if line == ".":
                            in_data = False
                            if mail_from and outer.allowed_sender not in mail_from.lower():
                                self._send("550 5.7.60 SMTP; Client does not have permissions to send as this sender")
                            else:
                                outer.messages.append(
                                    {
                                        "mail_from": mail_from,
                                        "rcpt_to": list(rcpt_to),
                                        "body": "\n".join(data_lines),
                                    }
                                )
                                self._send("250 2.0.0 Ok: queued")
                            data_lines = []
                        else:
                            data_lines.append(line)
                        continue

                    upper = line.upper()
                    if upper.startswith("EHLO") or upper.startswith("HELO"):
                        caps = ["250-fake-smtp.local"]
                        if outer.advertise_starttls and not outer.starttls_used:
                            caps.append("250-STARTTLS")
                        caps.append("250 AUTH PLAIN LOGIN")
                        for c in caps:
                            self._send(c)
                    elif upper == "STARTTLS":
                        if not outer.advertise_starttls or outer._ssl_ctx is None:
                            self._send("502 5.5.1 Error: command not implemented")
                            continue
                        self._send("220 2.0.0 Ready to start TLS")
                        tls_sock = outer._ssl_ctx.wrap_socket(self.connection, server_side=True)
                        self._rebind_streams(tls_sock)
                        outer.starttls_used = True
                    elif upper.startswith("AUTH PLAIN"):
                        parts = line.split(" ", 2)
                        if len(parts) < 3:
                            self._send("334 ")
                            token = self.rfile.readline().decode("utf-8").strip()
                        else:
                            token = parts[2].strip()
                        decoded = base64.b64decode(token).split(b"\x00")
                        user = decoded[1].decode("utf-8") if len(decoded) >= 3 else ""
                        pwd = decoded[2].decode("utf-8") if len(decoded) >= 3 else ""
                        if user == outer.expected_user and pwd == outer.expected_pass:
                            authed = True
                            self._send("235 2.7.0 Authentication successful")
                        else:
                            self._send("535 5.7.8 Authentication credentials invalid")
                    elif upper.startswith("AUTH LOGIN"):
                        self._send("334 " + base64.b64encode(b"Username:").decode())
                        u = base64.b64decode(self.rfile.readline().strip()).decode()
                        self._send("334 " + base64.b64encode(b"Password:").decode())
                        p = base64.b64decode(self.rfile.readline().strip()).decode()
                        if u == outer.expected_user and p == outer.expected_pass:
                            authed = True
                            self._send("235 2.7.0 Authentication successful")
                        else:
                            self._send("535 5.7.8 Authentication credentials invalid")
                    elif upper.startswith("MAIL FROM:"):
                        if not authed:
                            self._send("530 5.7.0 Authentication required")
                            continue
                        mail_from = line[10:].strip()
                        rcpt_to = []
                        self._send("250 2.1.0 Ok")
                    elif upper.startswith("RCPT TO:"):
                        rcpt_to.append(line[8:].strip())
                        self._send("250 2.1.5 Ok")
                    elif upper == "DATA":
                        in_data = True
                        data_lines = []
                        self._send("354 End data with <CR><LF>.<CR><LF>")
                    elif upper == "QUIT":
                        self._send("221 2.0.0 Bye")
                        break
                    else:
                        self._send("250 Ok")

        class ReusableServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._server = ReusableServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._server.shutdown()
        self._server.server_close()
        self._tmpdir.cleanup()


def _reset_smtp_env(monkeypatch, port: int, starttls: str | None = None, validate_certs: str = "True"):
    email_service._DYNAMIC_SMTP_SETTINGS.clear()
    for k in (
        "SMTP_SERVER",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM",
        "SMTP_FROM_NAME",
        "SMTP_SSL_TLS",
        "SMTP_STARTTLS",
        "SMTP_USE_CREDENTIALS",
        "SMTP_VALIDATE_CERTS",
    ):
        monkeypatch.delenv(k, raising=False)

    monkeypatch.setenv("SMTP_SERVER", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", str(port))
    monkeypatch.setenv("SMTP_USERNAME", "RMS@gd.rt.ru")
    monkeypatch.setenv("SMTP_PASSWORD", "SuperSecret123!")
    monkeypatch.setenv("SMTP_FROM", "RMS@rt.ru")
    monkeypatch.setenv("SMTP_SSL_TLS", "False")
    monkeypatch.setenv("SMTP_USE_CREDENTIALS", "True")
    monkeypatch.setenv("SMTP_VALIDATE_CERTS", validate_certs)
    if starttls is not None:
        monkeypatch.setenv("SMTP_STARTTLS", starttls)


def test_resolve_smtp_security_matrix(monkeypatch):
    email_service._DYNAMIC_SMTP_SETTINGS.clear()
    monkeypatch.delenv("SMTP_STARTTLS", raising=False)

    # Порт 465 всегда SSL/TLS
    assert email_service.resolve_smtp_security(465) == (True, False, False)
    # Порт 587 по умолчанию использует STARTTLS
    assert email_service.resolve_smtp_security(587) == (False, True, False)
    # Порт 25 по умолчанию НЕ форсирует STARTTLS и включает автоопределение
    assert email_service.resolve_smtp_security(25) == (False, False, True)

    # Явный SMTP_STARTTLS="False" отключает STARTTLS и автоопределение для 25 и 587
    monkeypatch.setenv("SMTP_STARTTLS", "False")
    assert email_service.resolve_smtp_security(25) == (False, False, False)
    assert email_service.resolve_smtp_security(587) == (False, False, False)
    # Но при смене порта (port_override=True) старый флаг не мешает новому порту
    assert email_service.resolve_smtp_security(25, port_override=True) == (False, False, True)
    assert email_service.resolve_smtp_security(587, port_override=True) == (False, True, False)

    # Унаследованный в БД SMTP_STARTTLS="True" на порту 25 всё равно допускает plain fallback
    monkeypatch.setenv("SMTP_STARTTLS", "True")
    assert email_service.resolve_smtp_security(25) == (False, True, True)
    assert email_service.get_mail_config().MAIL_STARTTLS is True

    monkeypatch.delenv("SMTP_STARTTLS", raising=False)
    monkeypatch.setenv("SMTP_PORT", "25")
    cfg25 = email_service.get_mail_config()
    assert cfg25.MAIL_SSL_TLS is False
    assert cfg25.MAIL_STARTTLS is False


@pytest.mark.parametrize("starttls_setting", [None, "False", "True"])
def test_plain_smtp_send_and_check_without_starttls(monkeypatch, starttls_setting):
    with FakeSmtpServer(advertise_starttls=False) as srv:
        _reset_smtp_env(monkeypatch, port=srv.port, starttls=starttls_setting)

        ok, msg = email_service.check_smtp_connection()
        assert ok is True, msg
        assert "открытый канал" in msg

        sent_reg = asyncio.run(
            email_service.send_registration_email(
                email="irek.nasibullin@rt.ru",
                full_name="Ирек",
                password="TempPass1!",
            )
        )
        assert sent_reg is True

        sent_rem = asyncio.run(
            email_service.send_recruiter_weekly_reminder(["irek.nasibullin@rt.ru"])
        )
        assert sent_rem["sent"] == 1
        assert sent_rem["failed"] == 0

        assert len(srv.messages) == 2
        assert all("<RMS@rt.ru>" in m["mail_from"] or "RMS@rt.ru" in m["mail_from"] for m in srv.messages)

        # Проверка имени отправителя "RMS" (не "RMS Уведомления") и нового шаблона напоминания без картинок
        assert email_service.get_mail_config().MAIL_FROM_NAME == "RMS"
        from email import message_from_string
        from email.header import decode_header
        rem_mime = message_from_string(srv.messages[-1]["body"])
        from_hdr = "".join(
            part.decode(enc or "utf-8") if isinstance(part, bytes) else str(part)
            for part, enc in decode_header(rem_mime.get("From", ""))
        )
        assert "RMS <" in from_hdr and "Уведомлени" not in from_hdr
        rem_html = email_service.get_recruiter_weekly_reminder_html("https://rms.ittori.online")
        assert "Заполнение отчётности в RMS" in rem_html
        assert "Сегодня до 14.00 по мск" in rem_html
        assert "до конца рабочего дня" not in rem_html.lower()
        assert "<img" not in rem_html.lower()
        assert "\\\\ks.rt.ru\\<wbr>RT" in rem_html
        assert "https://rms.ittori.online/" in rem_html

        # Единый табличный стиль RMS.html без картинок для писем регистрации и сброса пароля
        reg_html = email_service.get_registration_email_html(
            full_name="Ирек",
            email="irek.nasibullin@rt.ru",
            password="TempPass1!",
            base_url="https://rms.ittori.online",
        )
        assert "Регистрация в системе RMS" in reg_html
        assert "#7700FF" in reg_html and "#3A4150" in reg_html
        assert "<img" not in reg_html.lower()
        assert "TempPass1!" in reg_html

        reset_html = email_service.get_password_reset_email_html(
            full_name="Ирек",
            email="irek.nasibullin@rt.ru",
            password="ResetPass1!",
            base_url="https://rms.ittori.online",
        )
        assert "Сброс пароля в RMS" in reset_html
        assert "#7700FF" in reset_html and "#3A4150" in reset_html
        assert "<img" not in reset_html.lower()
        assert "ResetPass1!" in reset_html

        # Проверка preview-эндпоинта уведомлений
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient
        from routers.notifications_router import router as notif_router

        preview_app = FastAPI()
        preview_app.include_router(notif_router, prefix="/api")

        async def _check_previews():
            async with AsyncClient(transport=ASGITransport(app=preview_app), base_url="https://rms.ittori.online") as ac:
                for slug, expected in (
                    ("reminder", "Сегодня до 14.00 по мск"),
                    ("registration", "Регистрация в системе RMS"),
                    ("password-reset", "Сброс пароля в RMS"),
                ):
                    resp = await ac.get(f"/api/notifications/preview/{slug}")
                    assert resp.status_code == 200
                    assert "text/html" in resp.headers.get("content-type", "")
                    assert expected in resp.text
                    assert "<img" not in resp.text.lower()
                bad = await ac.get("/api/notifications/preview/unknown")
                assert bad.status_code == 404

        asyncio.run(_check_previews())


def test_starttls_autodetect_and_explicit_false(monkeypatch):
    with FakeSmtpServer(advertise_starttls=True) as srv:
        # Без указания SMTP_STARTTLS (автоопределение по EHLO) должен включиться STARTTLS
        _reset_smtp_env(monkeypatch, port=srv.port, starttls=None, validate_certs="False")
        ok, msg = email_service.check_smtp_connection()
        assert ok is True, msg
        assert "STARTTLS" in msg
        assert srv.starttls_used is True

        srv.starttls_used = False
        sent = asyncio.run(
            email_service.send_password_reset_email(
                email="irek.nasibullin@rt.ru",
                full_name="Ирек",
                password="Reset123!",
            )
        )
        assert sent is True
        assert srv.starttls_used is True

        # Явный SMTP_STARTTLS=False должен оставаться в открытом канале даже если сервер умеет STARTTLS
        srv.starttls_used = False
        _reset_smtp_env(monkeypatch, port=srv.port, starttls="False", validate_certs="False")
        ok_plain, msg_plain = email_service.check_smtp_connection()
        assert ok_plain is True, msg_plain
        assert "открытый канал" in msg_plain
        assert srv.starttls_used is False


def test_send_test_email_cli_plain_channel(monkeypatch):
    with FakeSmtpServer(advertise_starttls=False) as srv:
        _reset_smtp_env(monkeypatch, port=srv.port, starttls="True")

        ok, msg = send_test_email.check_smtp_connection(debug=False)
        assert ok is True, msg
        assert "открытый канал" in msg

        ok_send, send_msg = send_test_email.send_raw_test_email("irek.nasibullin@rt.ru", debug=False)
        assert ok_send is True, send_msg
        assert len(srv.messages) == 1


def test_update_smtp_settings_port_switch_heals_flags(monkeypatch):
    monkeypatch.setattr("routers.notifications_router.update_env_file", lambda k, v: None)
    monkeypatch.setattr(email_service, "update_env_file", lambda k, v: None)

    async def _run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        with FakeSmtpServer(advertise_starttls=False) as srv:
            # Имитируем старый конфиг от Яндекс 465 + старый SMTP_STARTTLS=False
            _reset_smtp_env(monkeypatch, port=465, starttls="False")
            email_service.set_dynamic_smtp_setting("SMTP_SSL_TLS", "True")

            async with session_maker() as db:
                fake_user = SimpleNamespace(email="irek.nasibullin@rt.ru", role=UserRole.SUPERADMIN)
                res = await update_smtp_settings(
                    body=SmtpPasswordUpdateRequest(
                        password="SuperSecret123!",
                        username="RMS@gd.rt.ru",
                        from_email="RMS@rt.ru",
                        server="127.0.0.1",
                        port=srv.port,
                    ),
                    db=db,
                    current_user=fake_user,
                )
                assert res["connected"] is True, res

                rows = (await db.execute(select(SystemSetting))).scalars().all()
                saved = {r.key: r.value for r in rows}
                assert saved["SMTP_SSL_TLS"] == "False"
                assert saved["SMTP_STARTTLS"] == "False"
                assert saved["SMTP_PORT"] == str(srv.port)
                assert saved["SMTP_FROM"] == "RMS@rt.ru"

        await engine.dispose()

    asyncio.run(_run())
