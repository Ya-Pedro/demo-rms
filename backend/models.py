\
\
\
   
from sqlalchemy import (
    Column, Integer, String, Boolean, Date, DateTime, 
    ForeignKey, Text, Enum as SQLEnum, Numeric, JSON
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from database import Base
import enum
from datetime import date as _date
from typing import Optional

                                                                         
                                                        
                                                  
from services.holidays import calculate_working_days, compute_work_duration_days

class UserRole(str, enum.Enum):
    SUPERADMIN = "superadmin"
    ADMIN = "admin"
    RECRUITER = "recruiter"

class DictionaryType(str, enum.Enum):
    SPECIALIST_LEVEL = "specialist_level"                           
    VACANCY_STATUS = "vacancy_status"                           
    IT_ROLE = "it_role"                                 
    PROJECT = "project"                                            
    SOURCE = "source"                                          
    EMPLOYMENT_TYPE = "employment_type"                       
    REPLACEMENT_TYPE = "replacement_type"                    
    FEASIBILITY = "feasibility"                             
    BLOCK = "block"                                  
    ADMIN_MANAGER = "admin_manager"                                           
    TEAM_LEAD = "team_lead"                            
    INTERNAL_TRANSFER = "internal_transfer"                        
    CITY = "city"                                            
    OFFER_REJECTION_REASON = "offer_rejection_reason"                                            
    FINALIST_REJECTION_REASON = "finalist_rejection_reason"

class User(Base):
                                                         
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=False)
    role = Column(SQLEnum(UserRole), default=UserRole.RECRUITER, nullable=False, index=True)
    is_active = Column(Boolean, default=True)
    is_temporary_password = Column(Boolean, default=True)
                                                                                
    totp_secret = Column(String(64), nullable=True)                           
    is_2fa_enabled = Column(Boolean, default=False)                             
                                                                                
                                                                                          
    is_vacancies_tour_completed = Column(Boolean, nullable=False, default=False)
    is_reports_tour_completed   = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    
                   
    vacancies = relationship("Vacancy", back_populates="recruiter", foreign_keys="Vacancy.recruiter_id")

class Dictionary(Base):
                                                  
    __tablename__ = "dictionaries"
    
    id = Column(Integer, primary_key=True, index=True)
    type = Column(SQLEnum(DictionaryType), nullable=False, index=True)
    value = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    sort_order = Column(Integer, default=0)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

class Vacancy(Base):
\
\
       
    __tablename__ = "vacancies"
    
    id = Column(Integer, primary_key=True, index=True)
    
                                       
    vacancy_id = Column(String(50), nullable=True, index=True, comment="ID вакансии")
    
                             
    open_date = Column(Date, nullable=True, index=True, comment="Дата открытия")
    
                                  
    quantity = Column(Integer, default=1, comment="Кол-во вакансий")
    
                                         
    level_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True, index=True)
    
                                          
    position_name = Column(String(255), nullable=False, comment="Вакансия")
    
                                     
    status_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True, index=True)
    
                             
    it_role_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True, index=True)
    
                                                   
    admin_manager_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    
                                             
    team_lead_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    team_lead_text = Column(String(255), nullable=True, comment="Тимлид (текст)")
    
                                         
    project_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    
                                                                
    resume_at_customer = Column(Integer, default=0, comment="Передано заказчику")
    
                                                             
    resume_approved = Column(Integer, default=0, comment="Резюме одобрено")
    
                                                                        
    interviews_fact = Column(Integer, default=0, comment="Собеседования факт")
    interviews_plan = Column(Integer, default=0, comment="Собеседования план")
    
                                
    offer_made = Column(Integer, default=0, comment="Сделан оффер")
    
                                    
    city_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    city_text = Column(String(100), nullable=True, comment="Город выхода (текст)")
    
                                     
    source_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    
                                                                  
    internal_transfer_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    recommender_name = Column(Text, nullable=True, comment="ФИО рекомендателя")
    
                                       
    status_changed_at = Column(Date, nullable=True, comment="Дата изменения статуса")
    
                                       
    close_date = Column(Date, nullable=True, index=True, comment="Дата закрытия вакансии")
    
                                
    candidate_name = Column(Text, nullable=True, comment="ФИО кандидата")
    
                                                            
    candidate_company = Column(Text, nullable=True, comment="Компания кандидата")
    
                                   
    replacement_type_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    
                                                          
    ex_employee_name = Column(Text, nullable=True, comment="ФИО бывшего сотрудника")
    
                        
    unit_id = Column(String(50), nullable=True, comment="ID ШЕ")
    
                                    
    employment_type_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    
                                  
    feasibility_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    feasibility_text = Column(String(255), nullable=True, comment="ТЭО проекта (текст)")
    
                                            
    iqhr_link = Column(String(500), nullable=True, comment="Ссылка на заявку IQHR")
    
                         
    recruiter_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    co_recruiter_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    
                           
    block_id = Column(Integer, ForeignKey("dictionaries.id"), nullable=True)
    
                                                                                    
    hold_days = Column(Integer, default=0, comment="Дни в холде")
    
                                                        
    salary_gross = Column(Integer, nullable=True, comment="Зарплата кандидатов Gross")
    
                                                                               
    resumes_sent_cnt = Column(Integer, default=0, comment="Кол-во направленных резюме")
    candidates_agreed_cnt = Column(Integer, default=0, comment="Кол-во согласованных кандидатов")
    interviews_planned_cnt = Column(Integer, default=0, comment="Кол-во запланированных интервью")
    interviews_conducted_cnt = Column(Integer, default=0, comment="Кол-во проведенных интервью")
    offer_accepted_cnt = Column(Integer, default=0, comment="Кол-во принятых офферов")
    offer_rejection_reason = Column(Text, nullable=True, comment="Причина отказа от оффера")
    finalist_rejection_reason = Column(Text, nullable=True, comment="Причина отказа финалисту")
    comment = Column(Text, nullable=True, comment="Комментарий")
    
                                                                           
    counters_updated_at = Column(DateTime(timezone=True), nullable=True, comment="Когда последний раз обновлялись еженедельные счётчики")
    
                
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    
                   
    recruiter = relationship("User", back_populates="vacancies", foreign_keys=[recruiter_id])
    co_recruiter = relationship("User", foreign_keys=[co_recruiter_id])
    level = relationship("Dictionary", foreign_keys=[level_id])
    status = relationship("Dictionary", foreign_keys=[status_id])
    it_role = relationship("Dictionary", foreign_keys=[it_role_id])
    admin_manager = relationship("Dictionary", foreign_keys=[admin_manager_id])
    team_lead = relationship("Dictionary", foreign_keys=[team_lead_id])
    project = relationship("Dictionary", foreign_keys=[project_id])
    city = relationship("Dictionary", foreign_keys=[city_id])
    source = relationship("Dictionary", foreign_keys=[source_id])
    internal_transfer = relationship("Dictionary", foreign_keys=[internal_transfer_id])
    replacement_type = relationship("Dictionary", foreign_keys=[replacement_type_id])
    employment_type = relationship("Dictionary", foreign_keys=[employment_type_id])
    feasibility = relationship("Dictionary", foreign_keys=[feasibility_id])
    block = relationship("Dictionary", foreign_keys=[block_id])
    weekly_reports = relationship("WeeklyReport", back_populates="vacancy", cascade="all, delete-orphan")
    delegations = relationship(
        "VacancyDelegation",
        foreign_keys="VacancyDelegation.vacancy_id",
        back_populates="vacancy",
        cascade="all, delete-orphan",
    )
    
    @property
    def work_duration_days(self):
        from sqlalchemy import inspect as sa_inspect
        status_val = None
        try:
            state = sa_inspect(self)
            if "status" in state.dict and self.status is not None:
                status_val = getattr(self.status, "value", None)
        except Exception:
            status_val = None
        return compute_work_duration_days(
            open_date=self.open_date,
            close_date=self.close_date,
            hold_days=self.hold_days,
            status_value=status_val,
            status_changed_at=self.status_changed_at,
        )

    @property
    def feasibility_name(self):
        from sqlalchemy import inspect
        if self.feasibility_text and str(self.feasibility_text).strip():
            return str(self.feasibility_text).strip()
        state = inspect(self)
        if "feasibility" in state.dict and self.feasibility:
            return self.feasibility.value
        return None

class WeeklyReport(Base):
                                                               
    __tablename__ = "weekly_reports"
    
    id = Column(Integer, primary_key=True, index=True)
    vacancy_id = Column(Integer, ForeignKey("vacancies.id", ondelete="CASCADE"), nullable=False)
    
                   
    report_date = Column(DateTime(timezone=True), server_default=func.now(), comment="Точная дата сохранения")
    week_start = Column(Date, nullable=True, comment="Дата понедельника этой недели")
    week_number = Column(Integer, nullable=False, comment="Номер недели (1-52)")
    year = Column(Integer, nullable=False)
    
                    
    resumes_sent = Column(Integer, default=0, comment="Передано заказчику")
    candidates_agreed = Column(Integer, default=0, comment="Резюме одобрено")
    interviews_planned = Column(Integer, default=0, comment="Собеседования план")
    interviews_conducted = Column(Integer, default=0, comment="Собеседования факт")
    offer_made = Column(Integer, default=0, comment="Оффер сделан")
    offer_accepted = Column(Integer, default=0, comment="Оффер принят")
    offer_rejection_reason = Column(Text, nullable=True, comment="Причина отказа от оффера")
    finalist_rejection_reason = Column(Text, nullable=True, comment="Причина отказа финалисту")
    comment = Column(Text, nullable=True, comment="Комментарий")
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True, comment="Автор отчёта")

    vacancy = relationship("Vacancy", back_populates="weekly_reports")
    user = relationship("User", foreign_keys=[user_id])

                                                                                     
                                                                            
                                                                              
class VacancyDelegation(Base):
\
\
\
       
    __tablename__ = "vacancy_delegations"

    id = Column(Integer, primary_key=True, index=True)
    vacancy_id = Column(
        Integer, ForeignKey("vacancies.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    delegated_to_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    delegated_by_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )
    start_date = Column(Date, nullable=False, comment="Дата начала делегирования")
    end_date   = Column(Date, nullable=False, comment="Дата окончания делегирования")
    is_active  = Column(Boolean, default=True, nullable=False, comment="False = досрочно отозвано")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

                   
    vacancy      = relationship("Vacancy", foreign_keys=[vacancy_id], back_populates="delegations")
    delegated_to = relationship("User", foreign_keys=[delegated_to_id])
    delegated_by = relationship("User", foreign_keys=[delegated_by_id])

class VacancyHistory(Base):
                                     
    __tablename__ = "vacancy_history"

    id                      = Column(Integer, primary_key=True, index=True)
    vacancy_id              = Column(Integer, ForeignKey("vacancies.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id                 = Column(Integer, ForeignKey("users.id",     ondelete="SET NULL"), nullable=True, index=True)
    action_type             = Column(String(20), nullable=False, index=True)
    changes                 = Column(Text, nullable=True)
    vacancy_snapshot        = Column(String(500), nullable=True)
    context_snapshot        = Column(Text, nullable=True)
    candidate_name_snapshot = Column(String(255), nullable=True, index=True)
    recruiter_id_snapshot   = Column(Integer, nullable=True, index=True)
    status_name_snapshot    = Column(String(128), nullable=True, index=True)
    project_id_snapshot     = Column(Integer, nullable=True, index=True)
    created_at              = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    vacancy = relationship("Vacancy", foreign_keys=[vacancy_id])
    user    = relationship("User",    foreign_keys=[user_id])


class VacancyCandidateEvent(Base):
    """
    Персональный учёт кандидатов на финальных этапах (без перезаписи при смене кандидата).
    Хранит снимок контекста (вакансия, проект, рекрутер-владелец, источник, причина отказа).
    """
    __tablename__ = "vacancy_candidate_events"

    id                     = Column(Integer, primary_key=True, index=True)
    vacancy_id             = Column(Integer, ForeignKey("vacancies.id", ondelete="SET NULL"), nullable=True, index=True)

    # Снимок вакансии на момент события
    vacancy_code           = Column(String(50), nullable=True, index=True)
    position_name          = Column(String(255), nullable=False)
    project_id             = Column(Integer, nullable=True, index=True)
    project_name           = Column(String(255), nullable=True)
    block_id               = Column(Integer, nullable=True, index=True)
    block_name             = Column(String(255), nullable=True)
    admin_manager_name     = Column(String(255), nullable=True)

    # Снимок кандидата
    candidate_name         = Column(String(255), nullable=False, index=True)
    candidate_company      = Column(String(255), nullable=True)
    recommender_name       = Column(Text, nullable=True)
    city_text              = Column(String(255), nullable=True)
    source_id              = Column(Integer, nullable=True)
    source_name            = Column(String(255), nullable=True)
    internal_transfer_id   = Column(Integer, nullable=True)
    internal_transfer_name = Column(String(255), nullable=True)
    salary_gross           = Column(Integer, nullable=True)

    # Атрибуция владельца кандидата ("чей кандидат")
    owner_recruiter_id     = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    owner_recruiter_name   = Column(String(255), nullable=True)
    co_recruiter_id        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    co_recruiter_name      = Column(String(255), nullable=True)

    # Финальный этап, флаг оффера и персональная причина отказа
    stage                  = Column(String(64), nullable=False, index=True)
    is_offer               = Column(Boolean, default=False, nullable=False, index=True)
    offer_rejection_reason = Column(Text, nullable=True)

    # Даты и отчётная неделя
    event_date             = Column(Date, nullable=False, index=True)
    exit_date              = Column(Date, nullable=True, comment="Дата выхода кандидата")
    week_number            = Column(Integer, nullable=False, index=True)
    year                   = Column(Integer, nullable=False, index=True)
    offer_made_week        = Column(Integer, nullable=True)
    offer_made_year        = Column(Integer, nullable=True)
    offer_accepted_week    = Column(Integer, nullable=True)
    offer_accepted_year    = Column(Integer, nullable=True)
    rejected_week          = Column(Integer, nullable=True)
    rejected_year          = Column(Integer, nullable=True)

    # Аудит и перенос из истории
    comment                = Column(Text, nullable=True)
    created_by_id          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by_name        = Column(String(255), nullable=True)
    is_migrated            = Column(Boolean, default=False, nullable=False)
    legacy_history_id      = Column(Integer, nullable=True, unique=True)
    created_at             = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at             = Column(DateTime(timezone=True), onupdate=func.now())

    vacancy                = relationship("Vacancy", foreign_keys=[vacancy_id])
    owner_recruiter        = relationship("User", foreign_keys=[owner_recruiter_id])
    co_recruiter           = relationship("User", foreign_keys=[co_recruiter_id])
    created_by             = relationship("User", foreign_keys=[created_by_id])

    @property
    def it_role_id(self) -> Optional[int]:
        from sqlalchemy import inspect as sa_inspect
        try:
            state = sa_inspect(self)
            if "vacancy" in state.unloaded or self.vacancy is None:
                return None
            return self.vacancy.it_role_id
        except Exception:
            return None

    @property
    def it_role_name(self) -> Optional[str]:
        from sqlalchemy import inspect as sa_inspect
        try:
            state = sa_inspect(self)
            if "vacancy" in state.unloaded or self.vacancy is None:
                return None
            vac_state = sa_inspect(self.vacancy)
            if "it_role" in vac_state.unloaded or self.vacancy.it_role is None:
                return None
            return self.vacancy.it_role.value
        except Exception:
            return None

class Note(Base):
    """
    Заметки системы:
    - Для superadmin и admin заметки общие (scope = 'admin_shared')
    - Для recruiter заметки персональные (scope = 'user_{user_id}')
    """
    __tablename__ = "notes"

    id = Column(Integer, primary_key=True, index=True)
    scope = Column(String(64), unique=True, nullable=False, index=True)
    data = Column(JSON, nullable=False, default=list)
    updated_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    updated_by = relationship("User", foreign_keys=[updated_by_id])

class IntegrationToken(Base):
    """
    API-токены для интеграции с внешними системами.
    Создаются суперадминистраторами и администраторами системы.
    Внешние системы используют токен в заголовке X-API-Key или Bearer для выгрузки данных.
    """
    __tablename__ = "integration_tokens"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False) # Название системы, e.g. "1С:ЗУП", "HR BI", "Внутренний портал"
    token = Column(String(128), unique=True, index=True, nullable=False) # e.g. "rms_live_..."
    description = Column(String(255), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_used_at = Column(DateTime(timezone=True), nullable=True)

    created_by = relationship("User", foreign_keys=[created_by_id])

class SystemSetting(Base):
    """
    Системные настройки (например, динамические параметры SMTP, пароли интеграций).
    """
    __tablename__ = "system_settings"

    key = Column(String(128), primary_key=True, index=True)
    value = Column(Text, nullable=True)
    description = Column(String(255), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    updated_by = Column(String(255), nullable=True)

from middleware.audit import AuditLog                                         
from services.refresh_token import RefreshToken                                        