\
\
\
   
import asyncio
from fastapi import APIRouter, Depends, HTTPException, status, Query, BackgroundTasks, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from typing import Optional
from urllib.parse import urlparse

from database import get_db
from models import User, UserRole, Vacancy
from schemas import UserCreate, UserCreateWithPassword, UserUpdate, UserResponse, UserListResponse, CompleteTourRequest
from auth import get_current_user, get_current_active_admin, get_current_superadmin, get_password_hash, generate_random_password
from email_service import send_registration_email, send_password_reset_email

router = APIRouter(prefix="/users", tags=["Пользователи"])

@router.get("", response_model=UserListResponse)
async def get_users(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    skip: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1, le=10000),
    search: Optional[str] = None,
    role: Optional[UserRole] = None
):
\
\
\
\
\
\
       
    query = select(User)
    count_query = select(func.count(User.id))
    
                                       
    
    if search:
        search_filter = f"%{search}%"
        query = query.where(
            (User.email.ilike(search_filter)) | 
            (User.full_name.ilike(search_filter))
        )
        count_query = count_query.where(
            (User.email.ilike(search_filter)) | 
            (User.full_name.ilike(search_filter))
        )
    
    if role:
        query = query.where(User.role == role)
        count_query = count_query.where(User.role == role)
    
                     
    total_result = await db.execute(count_query)
    total = total_result.scalar()
    
               
    query = query.order_by(User.full_name.asc(), User.id.asc()).offset(skip).limit(limit)
    result = await db.execute(query)
    users = result.scalars().all()
    
    return UserListResponse(items=users, total=total)

@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    user_data: UserCreateWithPassword,
    background_tasks: BackgroundTasks,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_admin)
):
\
\
\
\
\
\
\
       
                                                                                                    
    if current_user.role == UserRole.RECRUITER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недостаточно прав для создания пользователей"
        )
    
                                    
    if current_user.role == UserRole.ADMIN and user_data.role == UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Администратор не может создавать суперадминистраторов"
        )
    
                                   
    email_clean = (user_data.email or "").strip().lower()
    existing = await db.execute(
        select(User).where(func.lower(func.trim(User.email)) == email_clean)
    )
    if existing.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пользователь с таким email уже существует"
        )
    
    if not user_data.password or len(user_data.password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пароль должен содержать минимум 6 символов"
        )
    
    password = user_data.password
    hashed_password = await asyncio.to_thread(get_password_hash, password)
    
                 
    new_user = User(
        email=email_clean,
        full_name=user_data.full_name,
        role=user_data.role,
        hashed_password=hashed_password,
        is_temporary_password=True
    )
    
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    
    # Динамически определяем базовый URL фронтенда из заголовков запроса
    base_url = None
    origin = request.headers.get("origin") or request.headers.get("referer")
    if origin:
        parsed = urlparse(origin)
        if parsed.scheme and parsed.netloc:
            base_url = f"{parsed.scheme}://{parsed.netloc}"

    # Отправляем официальное письмо о регистрации с учетными данными в фоне
    background_tasks.add_task(
        send_registration_email,
        email=new_user.email,
        full_name=new_user.full_name,
        password=password,
        base_url=base_url
    )

    return new_user

@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_admin)
):
                        
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден"
        )
    
                                  
    if current_user.role == UserRole.ADMIN and user.role == UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет доступа к этому пользователю"
        )
    
    return user

@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: int,
    user_data: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_admin)
):
                     
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден"
        )
    
                                  
    if current_user.role == UserRole.ADMIN and user.role == UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет доступа к этому пользователю"
        )
    
                                        
    if current_user.role == UserRole.ADMIN and user_data.role == UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Администратор не может назначать роль суперадминистратора"
        )
    
                                 
    update_data = user_data.model_dump(exclude_unset=True)
    if "email" in update_data and update_data["email"]:
        email_clean = update_data["email"].strip().lower()
        dup = await db.execute(
            select(User).where(
                func.lower(func.trim(User.email)) == email_clean,
                User.id != user_id,
            )
        )
        if dup.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Пользователь с таким email уже существует"
            )
        update_data["email"] = email_clean
    for field, value in update_data.items():
        setattr(user, field, value)
    
    await db.commit()
    await db.refresh(user)
    
    return user

@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_admin)
):
\
\
\
       
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден"
        )
    
    if user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя удалить самого себя"
        )
    
                                    
    if current_user.role == UserRole.ADMIN and user.role == UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет прав на удаление суперадминистратора"
        )
    
    vac_cnt = (
        await db.execute(
            select(func.count(Vacancy.id)).where(
                (Vacancy.recruiter_id == user_id) | (Vacancy.co_recruiter_id == user_id)
            )
        )
    ).scalar() or 0
    if vac_cnt > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя удалить пользователя, у которого есть активные вакансии. Сначала передайте их другому рекрутеру."
        )

    try:
        await db.delete(user)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя удалить пользователя, у которого есть активные вакансии. Сначала передайте их другому рекрутеру."
        )

@router.post("/{user_id}/reset-password-admin")
async def reset_password_admin(
    user_id: int,
    background_tasks: BackgroundTasks,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_superadmin)
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден"
        )
    
    if current_user.role == UserRole.ADMIN and user.role == UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет доступа к этому пользователю"
        )
        
    password = generate_random_password()
    hashed_password = get_password_hash(password)
    
    user.hashed_password = hashed_password
    user.is_temporary_password = True
    
    await db.commit()

    # Динамически определяем базовый URL
    origin = request.headers.get("origin") or request.headers.get("referer")
    base_url = None
    if origin:
        parsed = urlparse(origin)
        if parsed.scheme and parsed.netloc:
            base_url = f"{parsed.scheme}://{parsed.netloc}"

    background_tasks.add_task(
        send_password_reset_email,
        email=user.email,
        full_name=user.full_name,
        password=password,
        base_url=base_url
    )
    
    return {"new_password": password}

                                                                                

@router.post("/complete-tour", response_model=UserResponse)
async def complete_tour(
    data: CompleteTourRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
\
\
\
\
\
\
\
\
       
    if data.tour == "vacancies":
        current_user.is_vacancies_tour_completed = True
    elif data.tour == "reports":
        current_user.is_reports_tour_completed = True
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Допустимые значения tour: 'vacancies' | 'reports'",
        )

    await db.commit()
    await db.refresh(current_user)
    return current_user