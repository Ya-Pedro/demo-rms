from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_db
from models import User
from services.system_backup_service import (
    SystemBackupService,
    is_full_backup_allowed,
)

router = APIRouter(prefix="/backup", tags=["Полный экспорт и импорт системы"])


def _require_full_backup_superadmin(
    current_user: User = Depends(get_current_user),
) -> User:
    if not is_full_backup_allowed(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Доступ к полному экспорту и импорту системы ограничен",
        )
    return current_user


@router.get("/summary")
async def get_backup_summary(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_full_backup_superadmin),
):
    """Сводка по количеству записей во всех таблицах системы перед выгрузкой."""
    svc = SystemBackupService(db)
    return await svc.get_summary()


@router.get("/export")
async def export_full_system_backup(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_full_backup_superadmin),
):
    """Полная выгрузка всех данных системы RMS в едином ZIP-архиве."""
    svc = SystemBackupService(db)
    zip_bytes, filename = await svc.export_zip(current_user)
    encoded_name = quote(filename)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{encoded_name}",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Backup-Filename": filename,
        },
    )


@router.post("/preview")
async def preview_full_system_backup(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_full_backup_superadmin),
):
    """Проверка ZIP-архива (целостность, контрольные суммы SHA-256) и предпросмотр содержимого."""
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Поддерживаются только ZIP-архивы (.zip)",
        )
    content = await file.read()
    svc = SystemBackupService(db)
    return svc.build_preview(content)


@router.post("/import")
async def import_full_system_backup(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_full_backup_superadmin),
):
    """Атомарное восстановление всех данных системы RMS из ZIP-архива."""
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Поддерживаются только ZIP-архивы (.zip)",
        )
    content = await file.read()
    svc = SystemBackupService(db)
    return await svc.restore_from_zip(content, current_user)
