\
\
\
   
from pydantic import BaseModel, EmailStr, ConfigDict, Field, model_validator, field_validator
from typing import Any, Dict, Optional, List, Union
from datetime import date, datetime
import re
from models import UserRole, DictionaryType


_ZERO_WIDTH_RE = re.compile(r"[\s\u200b-\u200d\ufeff]+")


def normalize_email_value(v):
    if isinstance(v, str):
        return _ZERO_WIDTH_RE.sub("", v).lower()
    return v

                                        
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"

class TokenData(BaseModel):
    email: Optional[str] = None
    role: Optional[str] = None

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, v):
        return normalize_email_value(v)

class TwoFactorVerifyRequest(BaseModel):
                                                    
    temp_token: str                                                   
    code: str                                           

class TwoFactorSetupResponse(BaseModel):
                                               
    secret: str                                                                                        
    qr_svg: str                                     
    uri: str                                              
    setup_id: str = ""                                                                     

class TwoFactorConfirmRequest(BaseModel):
                                                                                               
    code: str

class TwoFactorDisableRequest(BaseModel):
                                                                    
    code: str

                                        
class UserBase(BaseModel):
    email: EmailStr
    full_name: str
    role: UserRole = UserRole.RECRUITER

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, v):
        return normalize_email_value(v)

class UserCreate(BaseModel):
    email: EmailStr
    full_name: str
    role: UserRole = UserRole.RECRUITER

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, v):
        return normalize_email_value(v)

class UserCreateWithPassword(BaseModel):
                                                    
    email: EmailStr
    full_name: str
    role: UserRole = UserRole.RECRUITER
    password: str

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, v):
        return normalize_email_value(v)

class UserUpdate(BaseModel):
    email: Optional[EmailStr] = None
    full_name: Optional[str] = None
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, v):
        return normalize_email_value(v)

class ChangePasswordRequest(BaseModel):
    new_password: str
    confirm_password: str

class CompleteTourRequest(BaseModel):
                                               
    tour: str                           

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, v):
        return normalize_email_value(v)

class ChangeOwnPasswordRequest(BaseModel):
    current_password: str
    new_password: str
    confirm_password: str

class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    is_temporary_password: Optional[bool] = None
    is_2fa_enabled: Optional[bool] = None
    is_vacancies_tour_completed: Optional[bool] = None
    is_reports_tour_completed: Optional[bool] = None
    created_at: Optional[datetime] = None

class UserListResponse(BaseModel):
    items: List[UserResponse]
    total: int

                                              
class DictionaryBase(BaseModel):
    type: DictionaryType
    value: str
    description: Optional[str] = None
    sort_order: int = 0

class DictionaryCreate(DictionaryBase):
    pass

class DictionaryUpdate(BaseModel):
    value: Optional[str] = None
    description: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None

class DictionaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    type: DictionaryType
    value: str
    description: Optional[str] = None
    sort_order: int
    is_active: bool

class DictionaryListResponse(BaseModel):
    items: List[DictionaryResponse]
    total: int

                                           
class VacancyBase(BaseModel):
    vacancy_id: Optional[str] = None
    open_date: Optional[date] = None
    quantity: int = Field(default=1, ge=1)
    level_id: Optional[int] = None
    position_name: str
    status_id: Optional[int] = None
    it_role_id: Optional[int] = None
    admin_manager_id: Optional[int] = None
    team_lead_id: Optional[int] = None
    project_id: Optional[int] = None
                                                
    resume_at_customer: int = 0
    resume_approved: int = 0
    interviews_fact: int = 0
    interviews_plan: int = 0
    offer_made: int = 0
    city_id: Optional[int] = None
    city_text: Optional[str] = None
    team_lead_text: Optional[str] = None
    source_id: Optional[int] = None
    internal_transfer_id: Optional[int] = None
    recommender_name: Optional[str] = None
    status_changed_at: Optional[date] = None
    close_date: Optional[date] = None
    candidate_name: Optional[str] = None
    candidate_company: Optional[str] = None
    replacement_type_id: Optional[int] = None
    ex_employee_name: Optional[str] = None
    unit_id: Optional[str] = None
    employment_type_id: Optional[int] = None
    feasibility_id: Optional[int] = None
    feasibility_text: Optional[str] = None
    iqhr_link: Optional[str] = None
    recruiter_id: Optional[int] = None
    co_recruiter_id: Optional[int] = None
    block_id: Optional[int] = None
    hold_days: int = 0
    salary_gross: Optional[int] = None                          
    offer_accepted: int = 0
    offer_rejection_reason: Optional[Union[str, List[str]]] = None
    finalist_rejection_reason: Optional[Union[str, List[str]]] = None
    comment: Optional[str] = None

    @field_validator("offer_rejection_reason", "finalist_rejection_reason", mode="before")
    @classmethod
    def normalize_rejection_reason(cls, v):
        if isinstance(v, list):
            return ", ".join(str(item).strip() for item in v if str(item).strip()) or None
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v

class VacancyCreate(VacancyBase):
    pass

class VacancyUpdate(BaseModel):
    open_date: Optional[date] = None
    quantity: Optional[int] = Field(default=None, ge=1)
    level_id: Optional[int] = None
    position_name: Optional[str] = None
    status_id: Optional[int] = None
    it_role_id: Optional[int] = None
    admin_manager_id: Optional[int] = None
    team_lead_id: Optional[int] = None
    project_id: Optional[int] = None
    resume_at_customer: Optional[int] = None
    resume_approved: Optional[int] = None
    interviews_fact: Optional[int] = None
    interviews_plan: Optional[int] = None
    offer_made: Optional[int] = None
    offer_accepted: Optional[int] = None
    offer_rejection_reason: Optional[Union[str, List[str]]] = None
    finalist_rejection_reason: Optional[Union[str, List[str]]] = None
    comment: Optional[str] = None

    @field_validator("offer_rejection_reason", "finalist_rejection_reason", mode="before")
    @classmethod
    def normalize_rejection_reason(cls, v):
        if isinstance(v, list):
            return ", ".join(str(item).strip() for item in v if str(item).strip()) or None
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v
    city_id: Optional[int] = None
    city_text: Optional[str] = None
    team_lead_text: Optional[str] = None
    source_id: Optional[int] = None
    internal_transfer_id: Optional[int] = None
    recommender_name: Optional[str] = None
    status_changed_at: Optional[date] = None
    close_date: Optional[date] = None
    candidate_name: Optional[str] = None
    candidate_company: Optional[str] = None
    replacement_type_id: Optional[int] = None
    ex_employee_name: Optional[str] = None
    unit_id: Optional[str] = None
    employment_type_id: Optional[int] = None
    feasibility_id: Optional[int] = None
    feasibility_text: Optional[str] = None
    iqhr_link: Optional[str] = None
    recruiter_id: Optional[int] = None
    co_recruiter_id: Optional[int] = None
    block_id: Optional[int] = None
    hold_days: Optional[int] = None
    salary_gross: Optional[int] = None
    from_data_quality: Optional[bool] = None

    @field_validator(
        "quantity", "level_id", "status_id", "it_role_id", "admin_manager_id",
        "team_lead_id", "project_id", "city_id", "source_id",
        "internal_transfer_id", "replacement_type_id", "employment_type_id",
        "feasibility_id", "recruiter_id", "co_recruiter_id", "block_id",
        "hold_days", "salary_gross", "open_date", "status_changed_at", "close_date",
        mode="before",
    )
    @classmethod
    def _empty_str_to_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

class ActiveDelegationInfo(BaseModel):
                                                        
    model_config = ConfigDict(from_attributes=True)
    id: int
    delegated_to_id: int
    start_date: date
    end_date: date
    is_active: bool
    delegated_to: Optional[UserResponse] = None

class VacancyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    vacancy_id: Optional[str] = None
    open_date: Optional[date] = None
    quantity: int
    level_id: Optional[int] = None
    position_name: str
    status_id: Optional[int] = None
    it_role_id: Optional[int] = None
    admin_manager_id: Optional[int] = None
    team_lead_id: Optional[int] = None
    project_id: Optional[int] = None
    resume_at_customer: int = 0
    resume_approved: int = 0
    interviews_fact: int = 0
    interviews_plan: int = 0
    offer_made: int = 0
    offer_accepted: int = 0
    offer_accepted_cnt: int = 0
    offer_rejection_reason: Optional[str] = None
    finalist_rejection_reason: Optional[str] = None
    comment: Optional[str] = None
    city_id: Optional[int] = None
    city_text: Optional[str] = None
    team_lead_text: Optional[str] = None
    source_id: Optional[int] = None
    internal_transfer_id: Optional[int] = None
    recommender_name: Optional[str] = None
    status_changed_at: Optional[date] = None
    close_date: Optional[date] = None
    candidate_name: Optional[str] = None
    candidate_company: Optional[str] = None
    replacement_type_id: Optional[int] = None
    ex_employee_name: Optional[str] = None
    unit_id: Optional[str] = None
    employment_type_id: Optional[int] = None
    feasibility_id: Optional[int] = None
    feasibility_text: Optional[str] = None
    feasibility_name: Optional[str] = None
    iqhr_link: Optional[str] = None
    recruiter_id: Optional[int] = None
    co_recruiter_id: Optional[int] = None
    block_id: Optional[int] = None
    hold_days: int = 0
    salary_gross: Optional[int] = None                          
                                                             
    resumes_sent_cnt: int = 0
    candidates_agreed_cnt: int = 0
    interviews_planned_cnt: int = 0
    interviews_conducted_cnt: int = 0
    created_at: Optional[datetime] = None
    
                     
    recruiter: Optional[UserResponse] = None
    co_recruiter: Optional[UserResponse] = None
    level: Optional[DictionaryResponse] = None
    status: Optional[DictionaryResponse] = None
    it_role: Optional[DictionaryResponse] = None
    admin_manager: Optional[DictionaryResponse] = None
    team_lead: Optional[DictionaryResponse] = None
    project: Optional[DictionaryResponse] = None
    city: Optional[DictionaryResponse] = None
    source: Optional[DictionaryResponse] = None
    internal_transfer: Optional[DictionaryResponse] = None
    replacement_type: Optional[DictionaryResponse] = None
    employment_type: Optional[DictionaryResponse] = None
    feasibility: Optional[DictionaryResponse] = None
    block: Optional[DictionaryResponse] = None
    
                      
    work_duration_days: Optional[int] = None
    delegation: Optional[ActiveDelegationInfo] = None

class VacancyListResponse(BaseModel):
    items: List[VacancyResponse]
    total: int

class BulkDeleteRequest(BaseModel):
    ids: List[int] = []
    delete_all: bool = False

class BulkAssignRecruiterRequest(BaseModel):
    ids: Optional[List[int]] = None
    vacancy_ids: Optional[List[int]] = None
    recruiter_id: int

    @model_validator(mode="after")
    def populate_ids(self):
        if not self.ids and self.vacancy_ids:
            self.ids = self.vacancy_ids
        if not self.ids:
            self.ids = []
        return self

                                                 
class WeeklyReportBase(BaseModel):
    week_number: int
    year: int
    user_id: Optional[int] = None
    resumes_sent: int = 0
    candidates_agreed: int = 0
    interviews_planned: int = 0
    interviews_conducted: int = 0
    offer_made: int = 0
    offer_accepted: int = 0
    offer_rejection_reason: Optional[Union[str, List[str]]] = None
    finalist_rejection_reason: Optional[Union[str, List[str]]] = None
    comment: Optional[str] = None

    @field_validator("offer_rejection_reason", "finalist_rejection_reason", mode="before")
    @classmethod
    def normalize_rejection_reason(cls, v):
        if isinstance(v, list):
            return ", ".join(str(item).strip() for item in v if str(item).strip()) or None
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v

class WeeklyReportCreate(WeeklyReportBase):
    vacancy_id: int

class WeeklyReportUpdate(BaseModel):
    user_id: Optional[int] = None
    resumes_sent: Optional[int] = None
    candidates_agreed: Optional[int] = None
    interviews_planned: Optional[int] = None
    interviews_conducted: Optional[int] = None
    offer_made: Optional[int] = None
    offer_accepted: Optional[int] = None
    offer_rejection_reason: Optional[Union[str, List[str]]] = None
    finalist_rejection_reason: Optional[Union[str, List[str]]] = None
    comment: Optional[str] = None

    @field_validator("offer_rejection_reason", "finalist_rejection_reason", mode="before")
    @classmethod
    def normalize_rejection_reason(cls, v):
        if isinstance(v, list):
            return ", ".join(str(item).strip() for item in v if str(item).strip()) or None
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v

class WeeklyReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    vacancy_id: int
    user_id: Optional[int] = None
    week_number: int
    year: int
    report_date: Optional[datetime] = None
    week_start: Optional[date] = None
    resumes_sent: int
    candidates_agreed: int
    interviews_planned: int
    interviews_conducted: int
    offer_made: int
    offer_accepted: int = 0
    offer_rejection_reason: Optional[Union[str, List[str]]] = None
    finalist_rejection_reason: Optional[Union[str, List[str]]] = None
    comment: Optional[str] = None

    @field_validator("offer_rejection_reason", "finalist_rejection_reason", mode="before")
    @classmethod
    def normalize_rejection_reason(cls, v):
        if isinstance(v, list):
            return ", ".join(str(item).strip() for item in v if str(item).strip()) or None
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class WeeklyReportListResponse(BaseModel):
    items: List[WeeklyReportResponse]
    total: int

                                         
class ExportRequest(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    period: Optional[str] = None

                                                              
class TableFilter(BaseModel):
                                                 
    field: str
    value: Optional[List] = None

class TableSort(BaseModel):
                                          
    field: str
    order: str = "desc"

class SmartExportRequest(BaseModel):
                                                       
    period: Optional[str] = "all_time"
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    apply_filters: bool = False
    filters: Optional[dict] = None
    sort_field: Optional[str] = None
    sort_order: Optional[str] = "desc"
    search: Optional[str] = None

class NoteResponse(BaseModel):
    scope: str
    sheets: list
    updated_at: Optional[datetime] = None
    updated_by_name: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)

class NoteUpdateRequest(BaseModel):
    sheets: list


def _normalize_reason_field(v):
    if isinstance(v, list):
        for item in v:
            s = str(item).strip()
            if s:
                return s
        return None
    if isinstance(v, str):
        s = v.strip()
        return s if s else None
    return v


CANDIDATE_FINAL_STAGES = [
    "Преоффер",
    "Проверка СБ",
    "Согласование фин условий",
    "Оффер",
    "Оффер принят",
    "Отказ от оффера",
    "Подготовка документов",
    "Выход",
    "Закрыта",
    "Отказ финалисту",
]

OFFER_STAGES = {
    "Преоффер",
    "Согласование фин условий",
    "Оффер",
    "Оффер принят",
    "Отказ от оффера",
    "Подготовка документов",
    "Выход",
    "Закрыта",
}

REPORT_OFFER_MADE_STAGES = OFFER_STAGES


class CandidateEventCreate(BaseModel):
    vacancy_id: int
    candidate_name: str
    candidate_company: Optional[str] = None
    recommender_name: Optional[str] = None
    city_text: Optional[str] = None
    source_id: Optional[int] = None
    internal_transfer_id: Optional[int] = None
    salary_gross: Optional[int] = None
    owner_recruiter_id: Optional[int] = None
    co_recruiter_id: Optional[int] = None
    stage: str
    is_offer: Optional[bool] = None
    offer_rejection_reason: Optional[Union[str, List[str]]] = None
    event_date: Optional[date] = None
    exit_date: Optional[date] = None
    report_week_number: Optional[int] = None
    report_year: Optional[int] = None
    comment: Optional[str] = None
    sync_vacancy_card: bool = True
    vacancy_patch: Optional[Dict[str, Any]] = None
    funnel_adjustment: Optional[Dict[str, int]] = None
    enforce_close_validation: bool = False

    @field_validator("offer_rejection_reason", mode="before")
    @classmethod
    def _clean_reason(cls, v):
        return _normalize_reason_field(v)


class CandidateEventUpdate(BaseModel):
    vacancy_id: Optional[int] = None
    candidate_name: Optional[str] = None
    candidate_company: Optional[str] = None
    recommender_name: Optional[str] = None
    city_text: Optional[str] = None
    source_id: Optional[int] = None
    internal_transfer_id: Optional[int] = None
    salary_gross: Optional[int] = None
    owner_recruiter_id: Optional[int] = None
    co_recruiter_id: Optional[int] = None
    stage: Optional[str] = None
    is_offer: Optional[bool] = None
    offer_rejection_reason: Optional[Union[str, List[str]]] = None
    event_date: Optional[date] = None
    exit_date: Optional[date] = None
    report_week_number: Optional[int] = None
    report_year: Optional[int] = None
    comment: Optional[str] = None
    sync_vacancy_card: bool = True
    vacancy_patch: Optional[Dict[str, Any]] = None
    funnel_adjustment: Optional[Dict[str, int]] = None
    enforce_close_validation: bool = False

    @field_validator("offer_rejection_reason", mode="before")
    @classmethod
    def _clean_reason(cls, v):
        return _normalize_reason_field(v)


class CandidateEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vacancy_id: Optional[int] = None
    vacancy_code: Optional[str] = None
    position_name: str
    it_role_id: Optional[int] = None
    it_role_name: Optional[str] = None
    project_id: Optional[int] = None
    project_name: Optional[str] = None
    block_id: Optional[int] = None
    block_name: Optional[str] = None
    admin_manager_name: Optional[str] = None
    candidate_name: str
    candidate_company: Optional[str] = None
    recommender_name: Optional[str] = None
    city_text: Optional[str] = None
    source_id: Optional[int] = None
    source_name: Optional[str] = None
    internal_transfer_id: Optional[int] = None
    internal_transfer_name: Optional[str] = None
    salary_gross: Optional[int] = None
    owner_recruiter_id: Optional[int] = None
    owner_recruiter_name: Optional[str] = None
    co_recruiter_id: Optional[int] = None
    co_recruiter_name: Optional[str] = None
    stage: str
    is_offer: bool = False
    offer_rejection_reason: Optional[str] = None
    event_date: date
    exit_date: Optional[date] = None
    week_number: int
    year: int
    offer_made_week: Optional[int] = None
    offer_made_year: Optional[int] = None
    offer_accepted_week: Optional[int] = None
    offer_accepted_year: Optional[int] = None
    rejected_week: Optional[int] = None
    rejected_year: Optional[int] = None
    comment: Optional[str] = None
    created_by_id: Optional[int] = None
    created_by_name: Optional[str] = None
    is_migrated: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class EventsViewPreferencesRequest(BaseModel):
    candidates: Optional[dict] = None
    history: Optional[dict] = None