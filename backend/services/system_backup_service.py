from __future__ import annotations

import enum
import hashlib
import io
import json
import logging
import os
import zipfile
from datetime import date, datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import Boolean, Date, DateTime, Enum as SQLEnum, Integer, JSON, delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from middleware.audit import AuditLog
from models import (
    Dictionary,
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
from services.refresh_token import RefreshToken

logger = logging.getLogger(__name__)

BACKUP_FORMAT_VERSION = 1
ALLOWED_BACKUP_EMAIL = "yuliya.e.novikova@rt.ru"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024       # 100 MB compressed ZIP
MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024  # 500 MB uncompressed guard against zip bombs
INSERT_CHUNK_SIZE = 500

# Strict topological order respecting all foreign keys (parents before children).
# Deletion runs in exact reverse order.
BACKUP_TABLES: list[tuple[str, str, Any]] = [
    ("users", "Пользователи", User),
    ("dictionaries", "Справочники", Dictionary),
    ("system_settings", "Системные настройки", SystemSetting),
    ("vacancies", "Вакансии", Vacancy),
    ("weekly_reports", "Отчёты по неделям", WeeklyReport),
    ("vacancy_delegations", "Делегирования", VacancyDelegation),
    ("vacancy_history", "История изменений", VacancyHistory),
    ("vacancy_candidate_events", "Финалисты и офферы", VacancyCandidateEvent),
    ("notes", "Заметки", Note),
    ("integration_tokens", "API-токены", IntegrationToken),
    ("audit_log", "Журнал аудита", AuditLog),
]

BACKUP_TABLE_BY_NAME: dict[str, tuple[str, Any]] = {
    name: (label, model) for name, label, model in BACKUP_TABLES
}


def is_full_backup_allowed(user: Optional[User]) -> bool:
    if not user:
        return False
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role or "")
    email_val = (user.email or "").strip().lower()
    return role_val == UserRole.SUPERADMIN.value and email_val == ALLOWED_BACKUP_EMAIL


def _serialize_value(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, enum.Enum):
        return val.value
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return val


def _deserialize_value(col, raw: Any) -> Any:
    if raw is None:
        return None
    col_type = col.type

    if isinstance(col_type, SQLEnum):
        enum_cls = getattr(col_type, "enum_class", None)
        if enum_cls is not None:
            if isinstance(raw, enum_cls):
                return raw
            try:
                return enum_cls(raw)
            except ValueError:
                return enum_cls[str(raw).upper()]
        return raw

    if isinstance(col_type, DateTime):
        if isinstance(raw, datetime):
            return raw
        s = str(raw).strip()
        if not s:
            return None
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)

    if isinstance(col_type, Date):
        if isinstance(raw, date) and not isinstance(raw, datetime):
            return raw
        if isinstance(raw, datetime):
            return raw.date()
        s = str(raw).strip()
        if not s:
            return None
        return date.fromisoformat(s[:10])

    if isinstance(col_type, Boolean):
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)):
            return bool(raw)
        return str(raw).strip().lower() in ("true", "1", "yes")

    if isinstance(col_type, Integer):
        return int(raw)

    if isinstance(col_type, JSON):
        return raw

    return raw


class SystemBackupService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _is_postgres(self) -> bool:
        try:
            bind = self.db.get_bind()
            return bind is not None and bind.dialect.name == "postgresql"
        except Exception:
            return False

    async def _table_exists(self, table_name: str) -> bool:
        try:
            is_pg = await self._is_postgres()
            if is_pg:
                res = await self.db.execute(
                    text("SELECT to_regclass(:tname)"),
                    {"tname": f"public.{table_name}"},
                )
                return res.scalar_one_or_none() is not None
            res = await self.db.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name=:tname"),
                {"tname": table_name},
            )
            return res.scalar_one_or_none() is not None
        except Exception:
            return False

    async def get_summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        items: list[dict[str, Any]] = []
        total_records = 0

        for table_name, label, model in BACKUP_TABLES:
            if await self._table_exists(table_name):
                cnt = int((await self.db.execute(select(func.count()).select_from(model))).scalar() or 0)
            else:
                cnt = 0
            counts[table_name] = cnt
            total_records += cnt
            items.append({
                "key": table_name,
                "label": label,
                "count": cnt,
            })

        return {
            "app_version": os.environ.get("APP_VERSION", "v0.6.1"),
            "format_version": BACKUP_FORMAT_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_records": total_records,
            "counts": counts,
            "tables": items,
        }

    async def export_zip(self, current_user: User) -> tuple[bytes, str]:
        buf = io.BytesIO()
        exported_at = datetime.now(timezone.utc)
        app_version = os.environ.get("APP_VERSION", "v0.6.1")

        table_counts: dict[str, int] = {}
        checksums: dict[str, str] = {}

        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for table_name, _label, model in BACKUP_TABLES:
                tbl = model.__table__
                rows_out: list[dict[str, Any]] = []

                if await self._table_exists(table_name):
                    pk_cols = list(tbl.primary_key.columns)
                    stmt = select(tbl)
                    if pk_cols:
                        stmt = stmt.order_by(*pk_cols)
                    result = await self.db.execute(stmt)
                    col_names = [c.name for c in tbl.columns]
                    for row in result.mappings().all():
                        rows_out.append({
                            col_name: _serialize_value(row[col_name])
                            for col_name in col_names
                        })

                raw_bytes = json.dumps(rows_out, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                member_path = f"data/{table_name}.json"
                zf.writestr(member_path, raw_bytes)
                table_counts[table_name] = len(rows_out)
                checksums[member_path] = hashlib.sha256(raw_bytes).hexdigest()

            manifest = {
                "format_version": BACKUP_FORMAT_VERSION,
                "app_version": app_version,
                "exported_at": exported_at.isoformat(),
                "exported_by": {
                    "id": current_user.id,
                    "email": current_user.email,
                    "full_name": current_user.full_name,
                },
                "tables": [name for name, _, _ in BACKUP_TABLES],
                "table_counts": table_counts,
                "total_records": sum(table_counts.values()),
                "checksums": checksums,
            }
            zf.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
            )

        stamp = exported_at.strftime("%Y-%m-%d_%H-%M")
        filename = f"rms_full_backup_{stamp}.zip"
        return buf.getvalue(), filename

    def parse_and_validate_zip(self, zip_bytes: bytes) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
        if not zip_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Загруженный файл пуст",
            )
        if len(zip_bytes) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Размер архива превышает допустимый лимит (100 МБ)",
            )

        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), mode="r")
        except zipfile.BadZipFile:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Файл не является корректным ZIP-архивом",
            )

        with zf:
            total_uncompressed = 0
            names = zf.namelist()
            for info in zf.infolist():
                if info.filename.startswith("/") or ".." in info.filename.split("/"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Архив содержит недопустимые пути файлов",
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Распакованный размер архива превышает допустимый лимит",
                    )

            if "manifest.json" not in names:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="В архиве отсутствует файл manifest.json — это не резервная копия RMS",
                )

            try:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            except Exception:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Не удалось прочитать manifest.json из архива",
                )

            if not isinstance(manifest, dict):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Некорректный формат manifest.json",
                )

            fmt_ver = manifest.get("format_version")
            if fmt_ver != BACKUP_FORMAT_VERSION:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Неподдерживаемая версия формата архива: {fmt_ver}",
                )

            checksums = manifest.get("checksums") if isinstance(manifest.get("checksums"), dict) else {}
            parsed_tables: dict[str, list[dict[str, Any]]] = {}

            for table_name, _label, _model in BACKUP_TABLES:
                member_path = f"data/{table_name}.json"
                if member_path not in names:
                    # Allow optional audit_log / system_settings missing in synthetic backups,
                    # but core tables must exist.
                    if table_name in ("users", "dictionaries", "vacancies"):
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"В архиве отсутствует обязательный файл {member_path}",
                        )
                    parsed_tables[table_name] = []
                    continue

                raw = zf.read(member_path)
                expected_hash = checksums.get(member_path)
                if expected_hash:
                    actual_hash = hashlib.sha256(raw).hexdigest()
                    if actual_hash != expected_hash:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Нарушена контрольная сумма файла {member_path} — архив повреждён",
                        )

                try:
                    rows = json.loads(raw.decode("utf-8"))
                except Exception:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Ошибка чтения JSON в файле {member_path}",
                    )
                if not isinstance(rows, list):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Файл {member_path} должен содержать список записей",
                    )
                parsed_tables[table_name] = rows

        # Basic safety: archive must contain at least one active superadmin user
        users_rows = parsed_tables.get("users", [])
        if not users_rows:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="В архиве нет ни одного пользователя — восстановление отменено",
            )
        has_superadmin = any(
            str(u.get("role", "")).strip().lower() == UserRole.SUPERADMIN.value
            and u.get("is_active", True) is not False
            for u in users_rows
        )
        if not has_superadmin:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="В архиве отсутствует активный суперадминистратор — восстановление отменено",
            )

        return manifest, parsed_tables

    def build_preview(self, zip_bytes: bytes) -> dict[str, Any]:
        manifest, parsed_tables = self.parse_and_validate_zip(zip_bytes)
        tables_info = [
            {
                "key": table_name,
                "label": label,
                "count": len(parsed_tables.get(table_name, [])),
            }
            for table_name, label, _model in BACKUP_TABLES
        ]
        total_records = sum(item["count"] for item in tables_info)
        return {
            "valid": True,
            "format_version": manifest.get("format_version"),
            "app_version": manifest.get("app_version"),
            "exported_at": manifest.get("exported_at"),
            "exported_by": manifest.get("exported_by"),
            "total_records": total_records,
            "counts": {item["key"]: item["count"] for item in tables_info},
            "tables": tables_info,
        }

    async def restore_from_zip(self, zip_bytes: bytes, current_user: User) -> dict[str, Any]:
        manifest, parsed_tables = self.parse_and_validate_zip(zip_bytes)
        is_pg = await self._is_postgres()

        # Preserve the operator's active refresh tokens (matched by email so cross-instance ID changes work)
        restored_user_ids = {int(u["id"]) for u in parsed_tables.get("users", []) if u.get("id") is not None}
        operator_email_cf = (current_user.email or "").strip().lower()
        restored_operator_id = next(
            (
                int(u["id"])
                for u in parsed_tables.get("users", [])
                if u.get("id") is not None and str(u.get("email") or "").strip().lower() == operator_email_cf
            ),
            current_user.id if current_user.id in restored_user_ids else None,
        )
        preserved_refresh_rows: list[dict[str, Any]] = []
        has_refresh_tbl = await self._table_exists("refresh_tokens")
        if has_refresh_tbl and restored_operator_id is not None:
            rt_tbl = RefreshToken.__table__
            rt_res = await self.db.execute(
                select(rt_tbl).where(
                    rt_tbl.c.user_id == current_user.id,
                    rt_tbl.c.revoked == False,  # noqa: E712
                )
            )
            rt_cols = [c.name for c in rt_tbl.columns if c.name != "id"]
            for r in rt_res.mappings().all():
                row_copy = {c: r[c] for c in rt_cols}
                row_copy["user_id"] = restored_operator_id
                preserved_refresh_rows.append(row_copy)

        restored_counts: dict[str, int] = {}

        # Track restored PK sets to safely nullify any dangling nullable FK if ever encountered
        restored_pks: dict[str, set[int]] = {
            "users": restored_user_ids,
            "dictionaries": {int(d["id"]) for d in parsed_tables.get("dictionaries", []) if d.get("id") is not None},
            "vacancies": {int(v["id"]) for v in parsed_tables.get("vacancies", []) if v.get("id") is not None},
        }

        try:
            # 1. Clear tables in strict reverse dependency order inside the current transaction
            if has_refresh_tbl:
                await self.db.execute(delete(RefreshToken))
            for table_name, _label, model in reversed(BACKUP_TABLES):
                if await self._table_exists(table_name):
                    await self.db.execute(delete(model))
            await self.db.flush()

            # 2. Insert all tables in strict topological order preserving exact primary keys
            for table_name, _label, model in BACKUP_TABLES:
                if not await self._table_exists(table_name):
                    restored_counts[table_name] = 0
                    continue

                tbl = model.__table__
                raw_rows = parsed_tables.get(table_name, [])
                if not raw_rows:
                    restored_counts[table_name] = 0
                    continue

                valid_cols = {c.name: c for c in tbl.columns}
                # Identify nullable FKs to users / dictionaries / vacancies for defensive sanitization
                nullable_fk_targets: dict[str, str] = {}
                for col in tbl.columns:
                    if col.nullable and col.foreign_keys:
                        fk = next(iter(col.foreign_keys))
                        target_tbl = fk.column.table.name
                        if target_tbl in restored_pks:
                            nullable_fk_targets[col.name] = target_tbl

                prepared_rows: list[dict[str, Any]] = []
                for row in raw_rows:
                    if not isinstance(row, dict):
                        continue
                    item: dict[str, Any] = {}
                    for col_name, col_obj in valid_cols.items():
                        if col_name not in row:
                            continue
                        val = _deserialize_value(col_obj, row[col_name])
                        if (
                            val is not None
                            and col_name in nullable_fk_targets
                            and int(val) not in restored_pks[nullable_fk_targets[col_name]]
                        ):
                            val = None
                        item[col_name] = val
                    prepared_rows.append(item)

                for i in range(0, len(prepared_rows), INSERT_CHUNK_SIZE):
                    chunk = prepared_rows[i: i + INSERT_CHUNK_SIZE]
                    await self.db.execute(tbl.insert(), chunk)

                restored_counts[table_name] = len(prepared_rows)

            # 3. Re-insert preserved operator refresh tokens so current session stays valid
            if has_refresh_tbl and preserved_refresh_rows:
                await self.db.execute(RefreshToken.__table__.insert(), preserved_refresh_rows)

            await self.db.flush()

            # 4. Reset PostgreSQL auto-increment sequences so new inserts never collide on PK
            if is_pg:
                for table_name, _label, model in BACKUP_TABLES:
                    tbl = model.__table__
                    if "id" not in tbl.c or not isinstance(tbl.c["id"].type, Integer):
                        continue
                    if not await self._table_exists(table_name):
                        continue
                    await self.db.execute(
                        text(
                            f"SELECT setval("
                            f"pg_get_serial_sequence('{table_name}', 'id'), "
                            f"COALESCE((SELECT MAX(id) FROM {table_name}), 1), "
                            f"(SELECT COUNT(*) > 0 FROM {table_name})"
                            f")"
                        )
                    )
                if has_refresh_tbl:
                    await self.db.execute(
                        text(
                            "SELECT setval("
                            "pg_get_serial_sequence('refresh_tokens', 'id'), "
                            "COALESCE((SELECT MAX(id) FROM refresh_tokens), 1), "
                            "(SELECT COUNT(*) > 0 FROM refresh_tokens)"
                            ")"
                        )
                    )

            await self.db.commit()
        except HTTPException:
            await self.db.rollback()
            raise
        except Exception as exc:
            await self.db.rollback()
            logger.exception("Full system backup restore failed: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Ошибка при восстановлении данных (изменения отменены): {exc}",
            )

        # Reload dynamic SMTP settings from the restored database
        try:
            from email_service import load_smtp_settings_from_db
            await load_smtp_settings_from_db(self.db)
        except Exception as exc:
            logger.warning("Failed to reload SMTP settings after restore: %s", exc)

        # Clear FastAPICache namespaces so dashboards and cached endpoints serve fresh restored data
        try:
            from fastapi_cache import FastAPICache
            await FastAPICache.clear(namespace="dashboards")
            await FastAPICache.clear()
        except Exception:
            pass

        # Write a post-restore audit event (best effort)
        try:
            if await self._table_exists("audit_log"):
                self.db.add(
                    AuditLog(
                        action="SYSTEM_BACKUP_RESTORE",
                        user_id=current_user.id,
                        user_email=current_user.email,
                        user_role=current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role),
                        resource="system_backup",
                        method="POST",
                        path="/api/backup/import",
                        status_code=200,
                        details={
                            "source_exported_at": manifest.get("exported_at"),
                            "source_app_version": manifest.get("app_version"),
                            "restored_counts": restored_counts,
                        },
                    )
                )
                await self.db.commit()
        except Exception as exc:
            logger.warning("Failed to record restore audit log: %s", exc)

        tables_summary = [
            {
                "key": table_name,
                "label": label,
                "count": restored_counts.get(table_name, 0),
            }
            for table_name, label, _model in BACKUP_TABLES
        ]

        return {
            "status": "ok",
            "restored_at": datetime.now(timezone.utc).isoformat(),
            "source_exported_at": manifest.get("exported_at"),
            "source_app_version": manifest.get("app_version"),
            "total_records": sum(restored_counts.values()),
            "counts": restored_counts,
            "tables": tables_summary,
        }
