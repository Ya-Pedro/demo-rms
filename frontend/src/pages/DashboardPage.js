import { tokenStorage } from '../tokenStorage';
import React, { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Button, Select, Space, Modal, Form, Input,
  InputNumber, DatePicker, message, Drawer, Checkbox, Spin, Tag, Tooltip, Typography, theme
} from 'antd';
import { PlusOutlined, CheckCircleOutlined, EditOutlined, LockOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import { api } from '../App';
import VacancyTable from './VacancyTable';
import useIsMobile from '../hooks/useIsMobile';
import CandidateEventModal, { getStageTagColor } from '../components/CandidateEventModal';
import { getVacancyStatusToneClass as getStatusToneClass } from '../components/VacancyViewDrawer';

dayjs.extend(isoWeek);

const { RangePicker } = DatePicker;

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const API_BASE = BACKEND_URL ? `${BACKEND_URL}/api` : '/api';
const EXPORT_PERIODS = [
  { value: 'all_time', label: 'За всё время' },
  { value: 'current_year', label: 'За текущий год' },
  { value: 'current_month', label: 'За текущий месяц' },
  { value: 'current_week', label: 'За текущую неделю' },
  { value: 'custom', label: 'Произвольный период' },
];

export const OFFER_REJECTION_REASONS = [
  { value: 'Контроффер от текущего работодателя', label: 'Контроффер от текущего работодателя' },
  { value: 'Не устроила заработная плата / условия', label: 'Не устроила заработная плата / условия' },
  { value: 'Не подошел проект / стек технологий', label: 'Не подошел проект / стек технологий' },
  { value: 'Личные / семейные обстоятельства', label: 'Личные / семейные обстоятельства' },
  { value: 'Выбрал другое предложение', label: 'Выбрал другое предложение' },
  { value: 'Не подошел формат работы (удаленка/офис)', label: 'Не подошел формат работы (удаленка/офис)' },
  { value: 'Отказ без объяснения причин', label: 'Отказ без объяснения причин' },
];

export const FINALIST_REJECTION_REASONS = [
  { value: 'Не прошел проверку СБ', label: 'Не прошел проверку СБ' },
  { value: 'Выбрали другого кандидата', label: 'Выбрали другого кандидата' },
  { value: 'Отмена потребности', label: 'Отмена потребности' },
];

const generateWeekOptions = () => {
  const options = [];
  const currentWeek = dayjs().isoWeek();
  const currentYear = dayjs().year();
  
  for (let w = currentWeek; w >= 1; w--) {
    const weekStart = dayjs().year(currentYear).isoWeek(w).startOf('isoWeek');
    const weekEnd = weekStart.add(6, 'day');
    options.push({
      value: `${currentYear}-${w}`,
      label: `Неделя ${w} (${weekStart.format('DD.MM')} - ${weekEnd.format('DD.MM.YY')})`,
      week: w,
      year: currentYear,
    });
  }
  
  return options;
};


/**
 * CreatableDictSelect — Select с возможностью добавить новое значение в словарь.
 * При вводе текста, которого нет в списке, показывает кнопку «Добавить».
 * После создания нового значения через API — добавляет его в локальный список и выбирает.
 *
 * Props:
 *  - options: [{ value: id, label: string }]
 *  - dictType: строка типа словаря (напр. 'feasibility')
 *  - onNewOption: fn(newOption: { value: id, label: string }) — callback после создания
 *  - value, onChange — стандартные props от Form.Item
 *  - ...rest — остальные props передаются в Select
 */
const CreatableDictSelect = ({ options = [], dictType, onNewOption, value, onChange, ...rest }) => {
  const [searchText, setSearchText] = useState('');
  const [adding, setAdding] = useState(false);

  const exactMatch = options.some(
    o => o.label.toLowerCase() === searchText.trim().toLowerCase()
  );
  const showAddBtn = searchText.trim().length > 0 && !exactMatch;

  const handleAdd = async () => {
    if (!searchText.trim()) return;
    setAdding(true);
    try {
      const res = await api.post('/dictionaries/add-value', {
        type: dictType,
        value: searchText.trim(),
      });
      const newOpt = { value: res.data.id, label: res.data.value };
      if (onNewOption) onNewOption(newOpt);
      onChange?.(res.data.id);
      setSearchText('');
      message.success(`Значение «${res.data.value}» добавлено в справочник`);
    } catch (e) {
      message.error('Не удалось добавить значение: ' + (e.response?.data?.detail || e.message));
    } finally {
      setAdding(false);
    }
  };

  const dropdownRender = (menu) => (
    <>
      {menu}
      {showAddBtn && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            padding: '4px 8px',
            borderTop: '1px solid #f0f0f0',
            gap: 8,
          }}
        >
          {adding ? (
            <Spin size="small" />
          ) : (
            <Button
              type="link"
              size="small"
              icon={<PlusOutlined />}
              onMouseDown={(e) => e.preventDefault()}
              onClick={handleAdd}
              style={{ padding: 0 }}
            >
              Добавить «{searchText.trim()}»
            </Button>
          )}
        </div>
      )}
    </>
  );

  return (
    <Select
      {...rest}
      popupMatchSelectWidth={false}
      value={value}
      onChange={(val) => {
        onChange?.(val);
        setSearchText('');
      }}
      showSearch
      allowClear
      onSearch={setSearchText}
      filterOption={(input, option) =>
        (option?.label ?? '').toLowerCase().includes(input.toLowerCase())
      }
      options={options}
      dropdownRender={dropdownRender}
    />
  );
};

const HighlightFormItem = ({ editing, ...props }) => {
  const isChildDisabled = React.isValidElement(props.children) && Boolean(props.children.props?.disabled);
  return (
    <Form.Item noStyle dependencies={[props.name]}>
      {({ getFieldValue }) => {
        const val = getFieldValue(props.name);
        const isEmpty =
          !isChildDisabled &&
          props.name !== 'vacancy_id' &&
          (val === undefined || val === null || val === '' || (Array.isArray(val) && val.length === 0));
        return (
          <Form.Item
            {...props}
            className={`${props.className || ''} ${isEmpty ? 'highlight-empty-field' : ''}`.trim()}
          >
            {props.children}
          </Form.Item>
        );
      }}
    </Form.Item>
  );
};

const DashboardPage = () => {
  const { token } = theme.useToken();
  const isMobile = useIsMobile();
  const location = useLocation();
  const navigate = useNavigate();
  const actionRef = useRef();
  const [form] = Form.useForm();
  const [reportForm] = Form.useForm();
  const watchedReplacementTypeId = Form.useWatch('replacement_type_id', form);
  const watchedStatusId = Form.useWatch('status_id', form);

  const [dictionaries, setDictionaries] = useState({});
  const [users, setUsers] = useState([]);
  const [dictsLoaded, setDictsLoaded] = useState(false);
  const [usersLoaded, setUsersLoaded] = useState(false);
  const [pendingTemplate, setPendingTemplate] = useState(
    () => location.state?.vacancyTemplate || null
  );
  const [drawerVisible, setDrawerVisible] = useState(false);
  const [editingVacancy, setEditingVacancy] = useState(null);
  const [loading, setLoading] = useState(false);
  const [tableKey, setTableKey] = useState(0);
  

  const [tableState, setTableState] = useState({ filters: {}, sorter: {} });

  const [reportModalVisible, setReportModalVisible] = useState(false);
  const [reportVacancy, setReportVacancy] = useState(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [weekOptions] = useState(generateWeekOptions());
  const [isReportWeekEditable, setIsReportWeekEditable] = useState(true);

  const [editingReportId, setEditingReportId] = useState(null);
  const [hasFilledReport, setHasFilledReport] = useState(false);

  const isReportFilled = (r) =>
    Boolean(
      r && (
        (r.resumes_sent || 0) > 0 ||
        (r.candidates_agreed || 0) > 0 ||
        (r.interviews_planned || 0) > 0 ||
        (r.interviews_conducted || 0) > 0 ||
        (r.offer_made || 0) > 0 ||
        (r.offer_accepted || 0) > 0 ||
        Boolean(r.offer_rejection_reason && String(r.offer_rejection_reason).trim()) ||
        Boolean(r.finalist_rejection_reason && String(r.finalist_rejection_reason).trim()) ||
        Boolean(r.updated_at)
      )
    );
  const [reportCandidateEvents, setReportCandidateEvents] = useState([]);
  const [editingActiveCandidates, setEditingActiveCandidates] = useState([]);
  const [eventVacancies, setEventVacancies] = useState([]);
  const [candModalState, setCandModalState] = useState({
    open: false,
    initialEvent: null,
    presetVacancy: null,
    defaultEventDate: null,
    defaultRejectionReasons: null,
    reportWeek: null,
    fromReport: false,
  });

  const [user, setUser] = useState(() => tokenStorage.getUser() || {});
  const isRecruiter  = user?.role === 'recruiter';
  const isSuperAdmin = user?.role === 'superadmin';
  const isAdmin      = user?.role === 'admin' || user?.role === 'superadmin';
  const statusChangedManualRef = useRef(false);

  const SUPERADMIN_MANUAL_STATUSES = useMemo(
    () => new Set(['Открыта', 'Hold', 'Отмена', 'Закрыта']),
    []
  );
  const TERMINAL_VACANCY_STATUSES = useMemo(
    () => new Set(['Отмена', 'Закрыта']),
    []
  );
  const CANDIDATE_STAGE_STATUSES = useMemo(
    () => new Set([
      'Преоффер',
      'Проверка СБ',
      'Согласование фин условий',
      'Оффер',
      'Оффер принят',
      'Подготовка документов',
      'Выход',
    ]),
    []
  );

  const reportVacancyStatus = reportVacancy?.status?.value || reportVacancy?.status_name || '';
  const isReportStatusBlocked = reportVacancyStatus === 'Hold' || reportVacancyStatus === 'Отмена';
  const isReportEditable = isReportWeekEditable && !isReportStatusBlocked;

  const statusFieldState = useMemo(() => {
    const allStatuses = dictionaries.vacancy_status || [];
    const pickOptions = (names) =>
      allStatuses
        .filter((d) => names.has(d.value))
        .map((d) => ({ value: d.id, label: d.value }));

    const curId = editingVacancy?.status_id;
    const curDict = curId ? allStatuses.find((d) => d.id === curId) : null;
    const curLabel = curDict?.value || editingVacancy?.status?.value || editingVacancy?.status_name || null;

    if (isSuperAdmin) {
      const options = pickOptions(SUPERADMIN_MANUAL_STATUSES);
      if (curId && !options.some((opt) => opt.value === curId) && curLabel) {
        options.unshift({ value: curId, label: curLabel, disabled: true });
      }
      return { options, disabled: false, allowClear: true, hint: null };
    }

    // Новая вакансия (рекрутер / админ): закрытие только через кандидата
    if (!editingVacancy) {
      return {
        options: pickOptions(new Set(['Открыта', 'Hold', 'Отмена'])),
        disabled: false,
        allowClear: true,
        hint: null,
      };
    }

    // Терминальные статусы: менять может только суперадмин
    if (curLabel && TERMINAL_VACANCY_STATUSES.has(curLabel)) {
      return {
        options: curId ? [{ value: curId, label: curLabel }] : [],
        disabled: true,
        allowClear: false,
        hint: `Статус «${curLabel}» может изменить только суперадминистратор`,
      };
    }

    // Кандидатские этапы: управление только через карточку кандидата в отчёте
    if (curLabel && CANDIDATE_STAGE_STATUSES.has(curLabel)) {
      return {
        options: curId ? [{ value: curId, label: curLabel }] : [],
        disabled: true,
        allowClear: false,
        hint: 'На вакансии активный кандидат — смена этапа и закрытие через «Отчёт → Кандидат». Для Hold/Отмены сначала зафиксируйте отказ',
      };
    }

    // Hold: можно поднять в Открыта или перевести в Отмена
    if (curLabel === 'Hold') {
      return {
        options: pickOptions(new Set(['Hold', 'Открыта', 'Отмена'])),
        disabled: false,
        allowClear: false,
        hint: null,
      };
    }

    // Открыта (или статус не указан): можно перевести в Hold или Отмена (Закрыта — только через кандидата)
    return {
      options: pickOptions(new Set(['Открыта', 'Hold', 'Отмена'])),
      disabled: false,
      allowClear: !curId,
      hint: null,
    };
  }, [
    dictionaries.vacancy_status,
    editingVacancy,
    isSuperAdmin,
    SUPERADMIN_MANUAL_STATUSES,
    TERMINAL_VACANCY_STATUSES,
    CANDIDATE_STAGE_STATUSES,
  ]);

  const showExEmployee = useMemo(() => {
    if (editingVacancy?.ex_employee_name) return true;
    if (!watchedReplacementTypeId) return false;
    const item = (dictionaries.replacement_type || []).find((d) => d.id === watchedReplacementTypeId);
    return Boolean(item?.value && item.value.toLowerCase().includes('замен'));
  }, [watchedReplacementTypeId, dictionaries.replacement_type, editingVacancy?.ex_employee_name]);

  const selectedStatusToneClass = useMemo(() => {
    const allStatuses = dictionaries.vacancy_status || [];
    const curLabel =
      allStatuses.find((d) => d.id === watchedStatusId)?.value ||
      (editingVacancy && watchedStatusId === editingVacancy.status_id
        ? (editingVacancy.status?.value || editingVacancy.status_name)
        : null);
    return getStatusToneClass(curLabel);
  }, [watchedStatusId, dictionaries.vacancy_status, editingVacancy]);

  const checkWeekEditable = useCallback((weekPeriod) => {
    if (!isRecruiter || !weekPeriod) return true;
    const currentWeek = dayjs().isoWeek();
    const currentYear = dayjs().year();
    const [year, week] = weekPeriod.split('-').map(Number);
    const selectedStart = dayjs().year(year).isoWeek(week).startOf('isoWeek');
    const currentStart = dayjs().year(currentYear).isoWeek(currentWeek).startOf('isoWeek');
    const diffDays = currentStart.diff(selectedStart, 'day');
    return diffDays <= 7;
  }, [isRecruiter]);

  const excludedStatuses = isRecruiter ? (dictionaries.vacancy_status || [])
    .filter(d => d.value === 'Закрыта' || d.value === 'Отмена')
    .map(d => d.id) : [];

  console.log("DEBUG DashboardPage:", {
    user_role: user?.role,
    isRecruiter,
    vacancy_status_exists: !!dictionaries.vacancy_status,
    vacancy_status_len: dictionaries.vacancy_status ? dictionaries.vacancy_status.length : 0,
    excludedStatuses
  });

  const handleVacanciesTourComplete = useCallback(async () => {
    try {
      const { completeTour } = await import('../api');
      const updatedUser = await completeTour('vacancies');
      setUser(updatedUser);
      tokenStorage.setUser(updatedUser);
    } catch (err) {
      console.error('[Tour] Не удалось сохранить флаг тура:', err);
    }
  }, []);

  useEffect(() => {
    loadDictionaries();
    loadUsers();
  }, []);

  useEffect(() => {
    if (location.state?.vacancyTemplate) {
      setPendingTemplate(location.state.vacancyTemplate);
      navigate(location.pathname, { replace: true, state: null });
    }
  }, [location.state, location.pathname, navigate]);

  const loadDictionaries = async () => {
    try {
      const types = [
        'specialist_level', 'vacancy_status', 'it_role', 'project',
        'source', 'employment_type', 'replacement_type', 'feasibility',
        'block', 'admin_manager', 'internal_transfer',
        'offer_rejection_reason', 'finalist_rejection_reason'
      ];
      const responses = await Promise.all(
        types.map(t => api.get(`/dictionaries/by-type/${t}`).catch(() => ({ data: [] })))
      );
      const results = {};
      types.forEach((type, idx) => {
        results[type] = responses[idx]?.data || [];
      });
      setDictionaries(results);
    } catch (error) {
      console.error('Failed to load dictionaries:', error);
    } finally {
      setDictsLoaded(true);
    }
  };

  const loadUsers = async () => {
    try {
      const response = await api.get('/users?limit=1000');
      setUsers(response.data.items || []);
    } catch (error) {
      console.error('Failed to load users:', error);
    } finally {
      setUsersLoaded(true);
    }
  };

  useEffect(() => {
    if (!pendingTemplate || !dictsLoaded || !usersLoaded) return;
    const tpl = pendingTemplate;
    setPendingTemplate(null);

    const resolveDictId = (dictKey, explicitId, fallbackName) => {
      const list = dictionaries[dictKey] || [];
      if (explicitId && list.some((d) => d.id === explicitId)) return explicitId;
      if (fallbackName) {
        const norm = String(fallbackName).trim().toLowerCase();
        const match = list.find((d) => d.value && d.value.trim().toLowerCase() === norm);
        if (match) return match.id;
      }
      return null;
    };

    const resolveUserId = (explicitId, fallbackName) => {
      if (explicitId && users.some((u) => u.id === explicitId)) return explicitId;
      if (fallbackName) {
        const norm = String(fallbackName).trim().toLowerCase();
        const match = users.find((u) => u.full_name && u.full_name.trim().toLowerCase() === norm);
        if (match) return match.id;
      }
      return null;
    };

    const openStatus = (dictionaries.vacancy_status || []).find((d) => d.value === 'Открыта');
    const resolvedRecruiterId = isRecruiter
      ? user?.id
      : resolveUserId(tpl.recruiter_id, tpl.recruiter_name);

    setEditingVacancy(null);
    setEditingActiveCandidates([]);
    statusChangedManualRef.current = false;
    form.resetFields();
    form.setFieldsValue({
      position_name: tpl.position_name || '',
      quantity: 1,
      open_date: dayjs(),
      status_changed_at: null,
      close_date: null,
      ...(openStatus ? { status_id: openStatus.id } : {}),
      level_id: resolveDictId('specialist_level', tpl.level_id, tpl.level_name),
      it_role_id: resolveDictId('it_role', tpl.it_role_id, tpl.it_role_name),
      project_id: resolveDictId('project', tpl.project_id, tpl.project_name),
      block_id: resolveDictId('block', tpl.block_id, tpl.block_name),
      employment_type_id: resolveDictId('employment_type', tpl.employment_type_id, tpl.employment_type_name),
      replacement_type_id: resolveDictId('replacement_type', tpl.replacement_type_id, tpl.replacement_type_name),
      feasibility_id: resolveDictId('feasibility', tpl.feasibility_id, tpl.feasibility_name),
      admin_manager_id: resolveDictId('admin_manager', tpl.admin_manager_id, tpl.admin_manager_name),
      team_lead_text: tpl.team_lead_text || '',
      recruiter_id: resolvedRecruiterId || null,
      co_recruiter_id: resolveUserId(tpl.co_recruiter_id, tpl.co_recruiter_name),
      unit_id: '',
      iqhr_link: '',
      ex_employee_name: '',
    });
    setDrawerVisible(true);
    message.info(
      tpl.source_code
        ? `Поля заполнены по шаблону вакансии #${tpl.source_code}`
        : 'Поля заполнены по шаблону'
    );
  }, [pendingTemplate, dictsLoaded, usersLoaded, dictionaries, users, isRecruiter, user?.id, form]);

  const rejectionReasonOptions = useMemo(() => {
    const fromDict = (dictionaries.offer_rejection_reason || []).map((d) => ({
      value: d.value,
      label: d.value,
    }));
    if (fromDict.length > 0) return fromDict;
    return OFFER_REJECTION_REASONS;
  }, [dictionaries.offer_rejection_reason]);

  const finalistRejectionReasonOptions = useMemo(() => {
    const fromDict = (dictionaries.finalist_rejection_reason || []).map((d) => ({
      value: d.value,
      label: d.value,
    }));
    if (fromDict.length > 0) return fromDict;
    return FINALIST_REJECTION_REASONS;
  }, [dictionaries.finalist_rejection_reason]);

  const handleCreate = () => {
    setEditingVacancy(null);
    setEditingActiveCandidates([]);
    statusChangedManualRef.current = false;
    form.resetFields();
    const openStatus = (dictionaries.vacancy_status || []).find((d) => d.value === 'Открыта');
    form.setFieldsValue({
      open_date: dayjs(),
      status_changed_at: null,
      quantity: 1,
      ...(openStatus ? { status_id: openStatus.id } : {}),
      ...(isRecruiter && user?.id ? { recruiter_id: user.id } : {}),
    });
    setDrawerVisible(true);
  };

  const handleStatusChange = (val) => {
    const nextFields = { status_id: val };
    if (!statusChangedManualRef.current) {
      if (editingVacancy) {
        if (val && val !== editingVacancy.status_id) {
          nextFields.status_changed_at = dayjs();
        } else {
          nextFields.status_changed_at = editingVacancy.status_changed_at
            ? dayjs(editingVacancy.status_changed_at)
            : null;
        }
      } else {
        nextFields.status_changed_at = val ? dayjs() : null;
      }
    }
    form.setFieldsValue(nextFields);
  };

  const handleEdit = (record) => {
    setEditingVacancy(record);
    statusChangedManualRef.current = false;
    form.resetFields();

    let rejectionReason = undefined;
    if (record.offer_rejection_reason) {
      if (Array.isArray(record.offer_rejection_reason)) {
        rejectionReason = record.offer_rejection_reason.find(Boolean) || undefined;
      } else {
        const cleaned = String(record.offer_rejection_reason).trim();
        rejectionReason = cleaned || undefined;
      }
    }

    let finalistRejectionReason = undefined;
    if (record.finalist_rejection_reason) {
      if (Array.isArray(record.finalist_rejection_reason)) {
        finalistRejectionReason = record.finalist_rejection_reason.find(Boolean) || undefined;
      } else {
        const cleaned = String(record.finalist_rejection_reason).trim();
        finalistRejectionReason = cleaned || undefined;
      }
    }

    form.setFieldsValue({
      ...record,
      open_date: record.open_date ? dayjs(record.open_date) : null,
      status_changed_at: record.status_changed_at ? dayjs(record.status_changed_at) : null,
      close_date: record.close_date ? dayjs(record.close_date) : null,
      source_id: record.source_id || record.source?.id || null,
      internal_transfer_id: record.internal_transfer_id || record.internal_transfer?.id || null,
      city_text: record.city_text || record.city_name || record.city?.value || '',
      candidate_name: record.candidate_name || '',
      recommender_name: record.recommender_name || '',
      salary_gross: record.salary_gross ?? null,

      resume_at_customer: record.resume_at_customer || 0,
      resume_approved:    record.resume_approved    || 0,
      interviews_fact:    record.interviews_fact    || 0,
      interviews_plan:    record.interviews_plan    || 0,
      offer_made:         record.offer_made         || 0,
      offer_accepted:     record.offer_accepted     || record.offer_accepted_cnt || 0,
      offer_rejection_reason: rejectionReason,
      finalist_rejection_reason: finalistRejectionReason,
      comment:            record.comment || '',
      feasibility_id:     record.feasibility_id || record.feasibility?.id || (
        (dictionaries.feasibility || []).find(d => 
          record.feasibility_text && d.value?.trim().toLowerCase() === record.feasibility_text.trim().toLowerCase()
        )?.id
      ) || null,
    });
    setDrawerVisible(true);
    setEditingActiveCandidates([]);
    if (record?.id) {
      api
        .get(`/events/vacancies/${record.id}/report-candidates`)
        .then((res) => setEditingActiveCandidates(res.data?.items || []))
        .catch(() => setEditingActiveCandidates([]));
    }
  };

  const handleSave = async () => {
    try {
      const values = await form.validateFields();
      setLoading(true);
      const payload = {
        ...values,
        quantity: values.quantity ?? 1,
        open_date: values.open_date ? values.open_date.format('YYYY-MM-DD') : null,
        status_changed_at: values.status_changed_at ? values.status_changed_at.format('YYYY-MM-DD') : null,
        close_date: values.close_date ? values.close_date.format('YYYY-MM-DD') : null,
      };
      delete payload.vacancy_id;
      delete payload.candidate_name;
      delete payload.candidate_company;
      delete payload.recommender_name;
      delete payload.source_id;
      delete payload.internal_transfer_id;
      delete payload.salary_gross;
      delete payload.city_text;
      delete payload.offer_rejection_reason;
      delete payload.finalist_rejection_reason;
      delete payload.comment;
      if (!showExEmployee) {
        delete payload.ex_employee_name;
      }
      if (editingVacancy) {
        delete payload.quantity;
        if (statusFieldState.disabled) {
          delete payload.status_id;
        }
      }

      // Ant Design Select allowClear/InputNumber устанавливает undefined при очистке;
      // JSON.stringify опускает ключи с undefined, поэтому явно приводим их к null
      const nullableEditFields = [
        'level_id', 'status_id', 'it_role_id', 'project_id',
        'employment_type_id', 'replacement_type_id',
        'block_id', 'feasibility_id', 'admin_manager_id', 'recruiter_id',
        'co_recruiter_id',
        'team_lead_text',
        'ex_employee_name', 'unit_id', 'iqhr_link',
      ];
      nullableEditFields.forEach((field) => {
        if (field === 'status_id' && editingVacancy && statusFieldState.disabled) {
          return;
        }
        if (field === 'ex_employee_name' && !showExEmployee) {
          return;
        }
        if (payload[field] === undefined || payload[field] === '') {
          payload[field] = null;
        }
      });

      if (!isAdmin) {
        delete payload.status_changed_at;
      }
      if (!isSuperAdmin) {
        delete payload.close_date;
      }

      if (isRecruiter) {
        if (editingVacancy) {
          delete payload.recruiter_id;
          delete payload.open_date;
        } else {
          payload.recruiter_id = user?.id;
          payload.open_date = payload.open_date || dayjs().format('YYYY-MM-DD');
        }
      }
      if (editingVacancy) {
        await api.patch(`/vacancies/${editingVacancy.id}`, payload);
        message.success('Вакансия обновлена');
      } else {
        await api.post('/vacancies', payload);
        message.success('Вакансия создана');
      }
      setDrawerVisible(false);
      actionRef.current?.reload();
    } catch (error) {
      console.error('Save error:', error);
      let detail = error.response?.data?.detail;
      if (Array.isArray(detail)) {
        detail = detail.map(d => d.msg || JSON.stringify(d)).join(', ');
      } else if (typeof detail === 'object' && detail !== null) {
        detail = JSON.stringify(detail);
      }
      message.error(detail || error.message || 'Ошибка сохранения');
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = (id) => {
    Modal.confirm({
      title: 'Удалить вакансию?',
      content: 'Это действие нельзя отменить.',
      okText: 'Удалить',
      okType: 'danger',
      cancelText: 'Отмена',
      onOk: async () => {
        try {
          await api.delete(`/vacancies/${id}`);
          message.success('Вакансия удалена');
          actionRef.current?.reload();
        } catch (error) {
          message.error(error.response?.data?.detail || 'Ошибка удаления');
        }
      },
    });
  };
  
  const vacancySummary = useMemo(() => {
    if (!editingVacancy) return null;
    const allStatuses = dictionaries.vacancy_status || [];
    const statusLabel =
      allStatuses.find((d) => d.id === editingVacancy.status_id)?.value ||
      editingVacancy.status?.value ||
      editingVacancy.status_name ||
      null;
    const statusTagColor =
      statusLabel === 'Hold'
        ? 'orange'
        : statusLabel === 'Отмена'
          ? 'error'
          : statusLabel === 'Закрыта'
            ? 'success'
            : statusLabel === 'Открыта'
              ? 'default'
              : statusLabel
                ? getStageTagColor(statusLabel)
                : 'default';

    const recruiterName =
      editingVacancy.recruiter?.full_name ||
      users.find((u) => u.id === editingVacancy.recruiter_id)?.full_name ||
      null;

    const sourceId = editingVacancy.source_id || editingVacancy.source?.id;
    const sourceName =
      editingVacancy.source?.value ||
      (dictionaries.source || []).find((d) => d.id === sourceId)?.value ||
      null;

    const itrId = editingVacancy.internal_transfer_id || editingVacancy.internal_transfer?.id;
    const internalTransferName =
      editingVacancy.internal_transfer?.value ||
      (dictionaries.internal_transfer || []).find((d) => d.id === itrId)?.value ||
      null;

    const salaryFormatted =
      editingVacancy.salary_gross !== null &&
      editingVacancy.salary_gross !== undefined &&
      editingVacancy.salary_gross !== ''
        ? `${Number(editingVacancy.salary_gross).toLocaleString('ru-RU')} ₽`
        : null;

    const cityText =
      editingVacancy.city_text ||
      editingVacancy.city_name ||
      editingVacancy.city?.value ||
      null;

    const candidateCompany = editingVacancy.candidate_company
      ? String(editingVacancy.candidate_company).trim() || null
      : null;

    const candidateName = editingVacancy.candidate_name
      ? String(editingVacancy.candidate_name).trim() || null
      : null;

    const recommenderName = editingVacancy.recommender_name
      ? String(editingVacancy.recommender_name).trim() || null
      : null;

    const normalizeReason = (val) => {
      if (!val) return null;
      if (Array.isArray(val)) return val.find(Boolean) || null;
      const cleaned = String(val).trim();
      return cleaned || null;
    };

    const fmtDate = (val) => (val ? dayjs(val).format('DD.MM.YYYY') : null);
    const openDateStr = fmtDate(editingVacancy.open_date);
    const statusChangedStr = fmtDate(editingVacancy.status_changed_at);
    const closeDateStr = fmtDate(editingVacancy.close_date);

    const footerDates = [];
    if (openDateStr) footerDates.push({ label: 'Открыта', value: openDateStr });
    if (statusChangedStr) footerDates.push({ label: 'Статус изменён', value: statusChangedStr });
    if (closeDateStr) footerDates.push({ label: 'Закрыта', value: closeDateStr, isClosed: true });

    const offerRej = normalizeReason(editingVacancy.offer_rejection_reason);
    const finalistRej = normalizeReason(editingVacancy.finalist_rejection_reason);

    const finalistStageLabel =
      statusLabel && (CANDIDATE_STAGE_STATUSES.has(statusLabel) || statusLabel === 'Закрыта')
        ? statusLabel
        : null;

    const finalistRows = [];
    const pushRow = (label, value, alwaysWhenCandidate = false) => {
      if (value || (alwaysWhenCandidate && candidateName)) {
        finalistRows.push({ label, value: value || null });
      }
    };

    pushRow('Источник найма', sourceName, true);
    pushRow('Доход (Gross)', salaryFormatted, true);
    pushRow('Внутр. перевод', internalTransferName, false);
    pushRow('Город', cityText, true);
    pushRow('Рекомендатель', recommenderName, false);
    pushRow('Компания', candidateCompany, false);
    pushRow('Дата выхода', closeDateStr, false);
    pushRow('Отказ от оффера', offerRej, false);
    pushRow('Отказ финалисту', finalistRej, false);

    const hasAnyCandidateInfo = Boolean(
      candidateName ||
        sourceName ||
        internalTransferName ||
        recommenderName ||
        candidateCompany ||
        salaryFormatted ||
        cityText ||
        offerRej ||
        finalistRej
    );

    const commentText = editingVacancy.comment
      ? String(editingVacancy.comment).trim() || null
      : null;

    return {
      code: editingVacancy.vacancy_id || String(editingVacancy.id),
      statusLabel,
      statusTagColor,
      recruiterName,
      footerDates,
      comment: commentText,
      candidateName,
      finalistStageLabel,
      finalistRows,
      hasAnyCandidateInfo,
    };
  }, [editingVacancy, dictionaries, users, CANDIDATE_STAGE_STATUSES]);

  const handleTableStateChange = useCallback((state) => {
    setTableState(state);
  }, []);

  const handleResetRequest = useCallback(() => {
    setTableKey(k => k + 1);
  }, []);

  const loadReportCandidates = useCallback(async (vacancyId, week, year) => {
    if (!vacancyId || !week || !year) {
      setReportCandidateEvents([]);
      return;
    }
    try {
      const res = await api.get(
        `/events/vacancies/${vacancyId}/report-candidates?week_number=${week}&year=${year}`
      );
      setReportCandidateEvents(res.data?.items || []);
    } catch {
      setReportCandidateEvents([]);
    }
  }, []);

  const loadEventVacancies = useCallback(async () => {
    try {
      const res = await api.get('/events/options');
      if (Array.isArray(res.data?.vacancies)) {
        setEventVacancies(res.data.vacancies);
      }
    } catch {
      // ignore options fetch failure
    }
  }, []);

  const handleOpenAddCandidateFromReport = () => {
    if (!reportVacancy || !isReportEditable) return;
    const periodVal = reportForm.getFieldValue('week_period') || '';
    const [yr, wk] = periodVal.split('-').map(Number);
    const curYr = dayjs().year();
    const curWk = dayjs().isoWeek();
    const defDate =
      yr === curYr && wk === curWk
        ? dayjs()
        : yr && wk
          ? dayjs().year(yr).isoWeek(wk).startOf('isoWeek').add(4, 'day')
          : dayjs();
    const reportWeekObj = yr && wk ? { week: wk, year: yr } : null;

    setCandModalState({
      open: true,
      initialEvent: null,
      presetVacancy: reportVacancy,
      defaultEventDate: defDate,
      defaultRejectionReasons: null,
      reportWeek: reportWeekObj,
      fromReport: true,
    });
  };

  const handleReportClick = async (vacancy) => {
    setReportVacancy(vacancy);
    setEditingReportId(null);
    setHasFilledReport(false);
    const currentWeek = dayjs().isoWeek();
    const currentYear = dayjs().year();
    const weekPeriod = `${currentYear}-${currentWeek}`;
    setIsReportWeekEditable(checkWeekEditable(weekPeriod));
    loadReportCandidates(vacancy.id, currentWeek, currentYear);
    loadEventVacancies();

    reportForm.resetFields();
    reportForm.setFieldsValue({
      week_period: weekPeriod,
      resumes_sent: 0,
      candidates_agreed: 0,
      interviews_planned: 0,
      interviews_conducted: 0,
      offer_made: 0,
      offer_accepted: 0,
    });
    setReportModalVisible(true);

    try {
      const res = await api.get(`/reports/vacancy/${vacancy.id}`);
      const reports = res.data.items || [];
      const existing = reports.find(r => r.week_number === currentWeek && r.year === currentYear && (!isRecruiter || !r.user_id || r.user_id === user?.id));
      if (existing) {
        setEditingReportId(existing.id);
        setHasFilledReport(isReportFilled(existing));
        reportForm.setFieldsValue({
          resumes_sent: existing.resumes_sent || 0,
          candidates_agreed: existing.candidates_agreed || 0,
          interviews_planned: existing.interviews_planned || 0,
          interviews_conducted: existing.interviews_conducted || 0,
          offer_made: existing.offer_made || 0,
          offer_accepted: existing.offer_accepted || 0,
        });
      }
    } catch {

    }
  };

  const handleWeekPeriodChange = async (value) => {
    if (!reportVacancy || !value) return;
    setIsReportWeekEditable(checkWeekEditable(value));
    try {
      const [year, week] = value.split('-').map(Number);
      loadReportCandidates(reportVacancy.id, week, year);
      const res = await api.get(`/reports/vacancy/${reportVacancy.id}`);
      const reports = res.data.items || [];
      const existing = reports.find(r => r.week_number === week && r.year === year && (!isRecruiter || !r.user_id || r.user_id === user?.id));
      if (existing) {
        const filled = isReportFilled(existing);
        setEditingReportId(existing.id);
        setHasFilledReport(filled);
        reportForm.setFieldsValue({
          resumes_sent: existing.resumes_sent || 0,
          candidates_agreed: existing.candidates_agreed || 0,
          interviews_planned: existing.interviews_planned || 0,
          interviews_conducted: existing.interviews_conducted || 0,
          offer_made: existing.offer_made || 0,
          offer_accepted: existing.offer_accepted || 0,
        });
        if (filled) {
          message.info('Найден существующий отчёт за эту неделю — данные загружены для редактирования');
        }
      } else {
        setEditingReportId(null);
        setHasFilledReport(false);
        reportForm.setFieldsValue({
          resumes_sent: 0,
          candidates_agreed: 0,
          interviews_planned: 0,
          interviews_conducted: 0,
          offer_made: 0,
          offer_accepted: 0,
        });
      }
    } catch {

    }
  };

  const handleReportSave = async () => {
    try {
      if (isReportStatusBlocked) {
        message.warning(`Для вакансии в статусе «${reportVacancyStatus}» редактирование отчёта заблокировано`);
        return;
      }
      if (!isReportWeekEditable) {
        message.warning('Рекрутер может редактировать отчеты только за текущую и предыдущую неделю');
        return;
      }
      const values = await reportForm.validateFields();
      setReportLoading(true);
      
      const [year, week] = values.week_period.split('-').map(Number);

      // offer_made и offer_accepted рассчитываются автоматически из финалистов;
      // администратор и суперадминистратор могут скорректировать их вручную (например, убрать задвоение)
      const payload = {
        resumes_sent: values.resumes_sent || 0,
        candidates_agreed: values.candidates_agreed || 0,
        interviews_planned: values.interviews_planned || 0,
        interviews_conducted: values.interviews_conducted || 0,
        ...(isAdmin
          ? {
              offer_made: values.offer_made ?? 0,
              offer_accepted: values.offer_accepted ?? 0,
            }
          : {}),
      };

      if (editingReportId) {
        await api.patch(`/reports/${editingReportId}`, payload);
        message.success('Отчёт обновлён.');
      } else {
        await api.post('/reports', {
          vacancy_id: reportVacancy.id,
          week_number: week,
          year: year,
          user_id: user?.id,
          ...payload,
        });
        message.success('Отчёт сохранён.');
      }

      setReportModalVisible(false);
      setEditingReportId(null);
      setHasFilledReport(false);

      actionRef.current?.reload();
    } catch (error) {
      console.error('Report save error:', error);
      message.error(error.response?.data?.detail || 'Ошибка сохранения отчёта');
    } finally {
      setReportLoading(false);
    }
  };

  return (
    <div data-testid="dashboard-page" style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', height: '100%' }}>
      <VacancyTable
        excludeStatusIds={excludedStatuses}
        actionRef={actionRef}
        tableKey={tableKey}
        dictionaries={dictionaries}
        users={users}
        user={user}
        onEdit={handleEdit}
        onDelete={handleDelete}
        onCreate={handleCreate}
        onReportClick={handleReportClick}
        onTableStateChange={handleTableStateChange}
        onResetRequest={handleResetRequest}
        onTourComplete={handleVacanciesTourComplete}
      />

      <Modal
        title={
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, paddingRight: 24 }}>
            <span>{hasFilledReport ? 'Редактировать отчёт' : 'Добавить отчёт'}</span>
            {hasFilledReport && isReportEditable && (
              <Tag
                color="processing"
                style={{ margin: 0, border: 'none', fontSize: 11, fontWeight: 500, lineHeight: '20px' }}
              >
                Есть отчёт
              </Tag>
            )}
          </div>
        }
        open={reportModalVisible}
        onCancel={() => { setReportModalVisible(false); setEditingReportId(null); setHasFilledReport(false); }}
        onOk={handleReportSave}
        okText="Сохранить"
        cancelText="Отмена"
        confirmLoading={reportLoading}
        okButtonProps={{ disabled: !isReportEditable }}
        width={isMobile ? '95vw' : 560}
        data-testid="report-modal"
      >
        {reportVacancy && (() => {
          const statusTagColor =
            reportVacancyStatus === 'Hold'
              ? 'orange'
              : reportVacancyStatus === 'Отмена'
                ? 'error'
                : reportVacancyStatus === 'Закрыта'
                  ? 'success'
                  : reportVacancyStatus === 'Открыта'
                    ? 'default'
                    : getStageTagColor(reportVacancyStatus);
          const vacancyMeta = [
            reportVacancy.project?.value,
            reportVacancy.admin_manager?.value
              ? `Адм. рук.: ${reportVacancy.admin_manager.value}`
              : null,
          ]
            .filter(Boolean)
            .join(' · ');

          return (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 14, paddingTop: 4 }}>
              <div
                style={{
                  padding: '10px 12px',
                  borderRadius: 8,
                  background: token.colorFillAlter,
                  border: `1px solid ${token.colorBorderSecondary}`,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 8 }}>
                  <div style={{ fontWeight: 600, fontSize: 14, lineHeight: 1.35, minWidth: 0 }}>
                    {reportVacancy.vacancy_id && (
                      <span
                        style={{
                          color: token.colorTextSecondary,
                          fontWeight: 400,
                          marginRight: 6,
                          fontSize: 13,
                          fontVariantNumeric: 'tabular-nums',
                        }}
                      >
                        #{reportVacancy.vacancy_id}
                      </span>
                    )}
                    {reportVacancy.position_name}
                  </div>
                  {reportVacancyStatus && (
                    <Tag
                      color={statusTagColor}
                      style={{ margin: 0, border: 'none', fontSize: 11, flexShrink: 0 }}
                    >
                      {reportVacancyStatus}
                    </Tag>
                  )}
                </div>
                {vacancyMeta && (
                  <div style={{ fontSize: 12, color: token.colorTextSecondary, marginTop: 4 }}>
                    {vacancyMeta}
                  </div>
                )}
              </div>

              {isReportStatusBlocked && (
                <div
                  style={{
                    padding: '8px 12px',
                    background: token.colorErrorBg,
                    border: `1px solid ${token.colorErrorBorder}`,
                    borderRadius: 8,
                    fontSize: 12.5,
                    color: token.colorErrorText,
                  }}
                >
                  Для вакансии в статусе «{reportVacancyStatus}» все поля отчёта заблокированы.
                </div>
              )}

              {!isReportStatusBlocked && !isReportWeekEditable && (
                <div
                  style={{
                    padding: '8px 12px',
                    background: token.colorErrorBg,
                    border: `1px solid ${token.colorErrorBorder}`,
                    borderRadius: 8,
                    fontSize: 12.5,
                    color: token.colorErrorText,
                  }}
                >
                  Отчёты старше предыдущей недели доступны только для просмотра.
                </div>
              )}

              <Form form={reportForm} layout="vertical" requiredMark={false}>
                <Form.Item
                  name="week_period"
                  label={<span style={{ fontSize: 13, fontWeight: 500 }}>Период</span>}
                  rules={[{ required: true, message: 'Выберите неделю' }]}
                  style={{ marginBottom: 14 }}
                >
                  <Select
                    options={weekOptions}
                    style={{ width: '100%' }}
                    data-testid="report-week-select"
                    disabled={isReportStatusBlocked}
                    showSearch
                    optionFilterProp="label"
                    onChange={handleWeekPeriodChange}
                  />
                </Form.Item>

                <div
                  style={{
                    padding: '12px 14px',
                    borderRadius: 8,
                    border: `1px solid ${token.colorBorderSecondary}`,
                    background: token.colorBgContainer,
                    marginBottom: 14,
                  }}
                >
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: isMobile ? '1fr' : 'repeat(2, minmax(0, 1fr))',
                      gap: '10px 14px',
                    }}
                  >
                    <Form.Item
                      name="resumes_sent"
                      label={<span style={{ fontSize: 13 }}>Передано заказчику</span>}
                      style={{ marginBottom: 0 }}
                    >
                      <InputNumber min={0} disabled={!isReportEditable} style={{ width: '100%' }} data-testid="report-resumes-sent" />
                    </Form.Item>
                    <Form.Item
                      name="candidates_agreed"
                      label={<span style={{ fontSize: 13 }}>Резюме одобрено</span>}
                      style={{ marginBottom: 0 }}
                    >
                      <InputNumber min={0} disabled={!isReportEditable} style={{ width: '100%' }} data-testid="report-candidates-agreed" />
                    </Form.Item>

                    <Form.Item
                      name="interviews_conducted"
                      label={<span style={{ fontSize: 13 }}>Собеседования (факт)</span>}
                      style={{ marginBottom: 0 }}
                    >
                      <InputNumber min={0} disabled={!isReportEditable} style={{ width: '100%' }} data-testid="report-interviews-conducted" />
                    </Form.Item>
                    <Form.Item
                      name="interviews_planned"
                      label={<span style={{ fontSize: 13 }}>Собеседования (план, след. нед.)</span>}
                      style={{ marginBottom: 0 }}
                    >
                      <InputNumber min={0} disabled={!isReportEditable} style={{ width: '100%' }} data-testid="report-interviews-planned" />
                    </Form.Item>

                    <Form.Item
                      name="offer_made"
                      label={
                        isAdmin ? (
                          <Tooltip title="Обычно считается автоматически из финалистов; администратор может скорректировать вручную">
                            <span style={{ fontSize: 13 }}>Оффер сделан</span>
                          </Tooltip>
                        ) : (
                          <span style={{ fontSize: 13 }}>Оффер сделан</span>
                        )
                      }
                      style={{ marginBottom: 0 }}
                    >
                      <InputNumber min={0} disabled={!isAdmin || !isReportEditable} style={{ width: '100%' }} data-testid="report-offer-made" />
                    </Form.Item>
                    <Form.Item
                      name="offer_accepted"
                      label={
                        isAdmin ? (
                          <Tooltip title="Обычно считается автоматически из финалистов; администратор может скорректировать вручную">
                            <span style={{ fontSize: 13 }}>Оффер принят</span>
                          </Tooltip>
                        ) : (
                          <span style={{ fontSize: 13 }}>Оффер принят</span>
                        )
                      }
                      style={{ marginBottom: 0 }}
                    >
                      <InputNumber min={0} disabled={!isAdmin || !isReportEditable} style={{ width: '100%' }} data-testid="report-offer-accepted" />
                    </Form.Item>
                  </div>
                </div>

                <div
                  style={{
                    padding: '10px 14px',
                    borderRadius: 8,
                    border: `1px solid ${token.colorBorderSecondary}`,
                    background: token.colorFillAlter,
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 8,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <Typography.Text style={{ fontSize: 13, fontWeight: 500 }}>
                        Финалисты
                      </Typography.Text>
                      <span
                        style={{
                          fontSize: 13,
                          fontWeight: 500,
                          color: token.colorTextSecondary,
                          background: token.colorBgContainer,
                          border: `1px solid ${token.colorBorderSecondary}`,
                          borderRadius: 10,
                          padding: '0 7px',
                          lineHeight: '20px',
                          fontVariantNumeric: 'tabular-nums',
                        }}
                      >
                        {reportCandidateEvents.length}
                      </span>
                    </div>
                    {isReportEditable && (
                      <Button
                        size="small"
                        icon={<PlusOutlined style={{ fontSize: 12 }} />}
                        style={{ fontSize: 13, fontWeight: 500, height: 28, padding: '0 10px' }}
                        onClick={handleOpenAddCandidateFromReport}
                        data-testid="add-candidate-from-report-btn"
                      >
                        Добавить кандидата
                      </Button>
                    )}
                  </div>

                  {reportCandidateEvents.length > 0 && (() => {
                    const curPeriod = reportForm.getFieldValue('week_period') || '';
                    const [selYr, selWk] = curPeriod.split('-').map(Number);
                    return (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 10 }}>
                      {reportCandidateEvents.map((ev) => {
                        const isCarryOver = Boolean(
                          selWk && selYr && (ev.week_number !== selWk || ev.year !== selYr)
                        );
                        return (
                        <div
                          key={ev.id}
                          role={isReportEditable ? 'button' : undefined}
                          tabIndex={isReportEditable ? 0 : undefined}
                          onClick={() => {
                            if (!isReportEditable) return;
                            const periodVal = reportForm.getFieldValue('week_period') || '';
                            const [yr, wk] = periodVal.split('-').map(Number);
                            setCandModalState({
                              open: true,
                              initialEvent: ev,
                              presetVacancy: reportVacancy,
                              defaultEventDate: null,
                              defaultRejectionReasons: null,
                              reportWeek: yr && wk ? { week: wk, year: yr } : null,
                              fromReport: true,
                            });
                          }}
                          onKeyDown={(e) => {
                            if (!isReportEditable) return;
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault();
                              const periodVal = reportForm.getFieldValue('week_period') || '';
                              const [yr, wk] = periodVal.split('-').map(Number);
                              setCandModalState({
                                open: true,
                                initialEvent: ev,
                                presetVacancy: reportVacancy,
                                defaultEventDate: null,
                                defaultRejectionReasons: null,
                                reportWeek: yr && wk ? { week: wk, year: yr } : null,
                                fromReport: true,
                              });
                            }
                          }}
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: 10,
                            padding: '6px 10px',
                            borderRadius: 6,
                            background: token.colorBgContainer,
                            border: `1px solid ${token.colorBorderSecondary}`,
                            cursor: isReportEditable ? 'pointer' : 'default',
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flex: 1 }}>
                            <Typography.Text
                              ellipsis={{ tooltip: ev.candidate_name }}
                              style={{ fontSize: 13, fontWeight: 500, minWidth: 0 }}
                            >
                              {ev.candidate_name}
                            </Typography.Text>
                            {isCarryOver && (
                              <span
                                style={{
                                  fontSize: 11,
                                  color: token.colorTextTertiary,
                                  whiteSpace: 'nowrap',
                                  flexShrink: 0,
                                  fontVariantNumeric: 'tabular-nums',
                                }}
                              >
                                с нед. {ev.week_number}
                              </span>
                            )}
                          </div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                            <Tag
                              color={getStageTagColor(ev.stage)}
                              style={{ margin: 0, border: 'none', fontSize: 11, lineHeight: '19px' }}
                            >
                              {ev.stage}
                            </Tag>
                            {isReportEditable && (
                              <EditOutlined style={{ fontSize: 12, color: token.colorTextTertiary }} />
                            )}
                          </div>
                        </div>
                        );
                      })}
                    </div>
                    );
                  })()}
                </div>
              </Form>
            </div>
          );
        })()}
      </Modal>

      {}
      <Drawer
        rootClassName="vacancy-edit-drawer"
        title={
          editingVacancy ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <span style={{ fontWeight: 600 }}>Редактирование вакансии</span>
              <span
                style={{
                  fontSize: 13,
                  fontWeight: 400,
                  color: token.colorTextTertiary,
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                #{editingVacancy.vacancy_id || editingVacancy.id}
              </span>
            </div>
          ) : (
            'Новая вакансия'
          )
        }
        open={drawerVisible}
        onClose={() => setDrawerVisible(false)}
        width={isMobile ? '100%' : 860}
        extra={
          <Space size={8}>
            <Button onClick={() => setDrawerVisible(false)}>Отмена</Button>
            <Button type="primary" onClick={handleSave} loading={loading} data-testid="save-vacancy-button">
              {editingVacancy ? 'Сохранить' : 'Создать'}
            </Button>
          </Space>
        }
        footer={
          editingVacancy && vacancySummary?.footerDates?.length > 0 ? (
            <div className="vd-footer-bar">
              {vacancySummary.footerDates.map((item) => (
                <span key={item.label} className="vd-footer-item">
                  <span className="vd-footer-label">{item.label}</span>
                  <span className={`vd-footer-val ${item.isClosed ? 'vd-footer-val--closed' : ''}`}>
                    {item.value}
                  </span>
                </span>
              ))}
            </div>
          ) : null
        }
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ open_date: dayjs(), quantity: 1 }}
          onValuesChange={(changedValues) => {
            if ('status_changed_at' in changedValues) {
              statusChangedManualRef.current = true;
            }
          }}
        >
          <div className="vd-header-block">
            <HighlightFormItem
              editing={!!editingVacancy}
              name="position_name"
              className="vd-title-item"
              rules={[{ required: true, message: 'Укажите название вакансии' }]}
            >
              <Input
                className="vd-title-input"
                placeholder="Например, Mobile-разработчик"
                data-testid="vacancy-position"
              />
            </HighlightFormItem>

            <div className="vd-meta-bar">
              {!statusFieldState.disabled ? (
                <HighlightFormItem editing={!!editingVacancy} name="status_id">
                  <Select
                    className={`vd-status-select ${selectedStatusToneClass}`}
                    popupMatchSelectWidth={false}
                    style={{ minWidth: 168 }}
                    placeholder="Статус"
                    onChange={handleStatusChange}
                    options={statusFieldState.options}
                    allowClear={statusFieldState.allowClear}
                    optionRender={(option) => (
                      <span className={`vd-status-option ${getStatusToneClass(option.label)}`}>
                        <span className="vd-status-dot" />
                        <span>{option.label}</span>
                      </span>
                    )}
                    labelRender={({ label }) => (
                      <span className={`vd-status-option ${getStatusToneClass(label)}`}>
                        <span className="vd-status-dot" />
                        <span>{label}</span>
                      </span>
                    )}
                  />
                </HighlightFormItem>
              ) : (
                vacancySummary?.statusLabel && (
                  <Tooltip title={statusFieldState.hint}>
                    <span className={`vd-status-pill ${getStatusToneClass(vacancySummary.statusLabel)}`}>
                      <span className="vd-status-dot" />
                      <span>{vacancySummary.statusLabel}</span>
                      <LockOutlined className="vd-status-lock" />
                    </span>
                  </Tooltip>
                )
              )}

              {!editingVacancy ? (
                <>
                  <Form.Item
                    name="quantity"
                    initialValue={1}
                    rules={[{ required: true, type: 'number', min: 1, message: 'Минимум 1' }]}
                  >
                    <InputNumber min={1} precision={0} style={{ width: 88 }} suffix="шт." />
                  </Form.Item>
                  <span className="vd-qty-chip">
                    <span className="vd-qty-chip-label">Открытие</span>
                    <span className="vd-qty-chip-val">{dayjs().format('DD.MM.YYYY')}</span>
                  </span>
                </>
              ) : (
                <span className="vd-qty-chip">
                  <span className="vd-qty-chip-label">Кол-во</span>
                  <span className="vd-qty-chip-val">{editingVacancy.quantity ?? 1} шт.</span>
                </span>
              )}
            </div>
          </div>

          <div className="vd-columns">
            <div className="vd-col-left">
              <div className="vd-section-title">Заявка</div>
              <div className="vd-prop-list">
                <div className="vd-prop-row">
                  <span className="vd-prop-label">Уровень</span>
                  <HighlightFormItem editing={!!editingVacancy} name="level_id">
                    <Select
                      popupMatchSelectWidth={false}
                      placeholder="Выберите"
                      options={(dictionaries.specialist_level || []).map((d) => ({ value: d.id, label: d.value }))}
                      allowClear
                    />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">ИТ-роль</span>
                  <HighlightFormItem editing={!!editingVacancy} name="it_role_id">
                    <Select
                      popupMatchSelectWidth={false}
                      placeholder="Выберите"
                      options={(dictionaries.it_role || []).map((d) => ({ value: d.id, label: d.value }))}
                      allowClear
                      showSearch
                      optionFilterProp="label"
                    />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">Проект</span>
                  <HighlightFormItem editing={!!editingVacancy} name="project_id">
                    <Select
                      popupMatchSelectWidth={false}
                      placeholder="Выберите"
                      options={(dictionaries.project || []).map((d) => ({ value: d.id, label: d.value }))}
                      allowClear
                      showSearch
                      optionFilterProp="label"
                    />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">Блок</span>
                  <HighlightFormItem editing={!!editingVacancy} name="block_id">
                    <Select
                      popupMatchSelectWidth={false}
                      placeholder="Выберите"
                      options={(dictionaries.block || []).map((d) => ({ value: d.id, label: d.value }))}
                      allowClear
                      showSearch
                      optionFilterProp="label"
                    />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">Вид занятости</span>
                  <HighlightFormItem editing={!!editingVacancy} name="employment_type_id">
                    <Select
                      popupMatchSelectWidth={false}
                      placeholder="Выберите"
                      options={(dictionaries.employment_type || []).map((d) => ({ value: d.id, label: d.value }))}
                      allowClear
                    />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">Новая / замена</span>
                  <HighlightFormItem editing={!!editingVacancy} name="replacement_type_id">
                    <Select
                      popupMatchSelectWidth={false}
                      placeholder="Выберите"
                      options={(dictionaries.replacement_type || []).map((d) => ({ value: d.id, label: d.value }))}
                      allowClear
                    />
                  </HighlightFormItem>
                </div>

                {showExEmployee && (
                  <div className="vd-prop-row">
                    <span className="vd-prop-label">Бывший сотр.</span>
                    <HighlightFormItem editing={!!editingVacancy} name="ex_employee_name">
                      <Input placeholder="ФИО бывшего сотрудника" />
                    </HighlightFormItem>
                  </div>
                )}

                <div className="vd-prop-row">
                  <span className="vd-prop-label">ТЭО проекта</span>
                  <HighlightFormItem editing={!!editingVacancy} name="feasibility_id">
                    <CreatableDictSelect
                      placeholder="Выберите или введите"
                      options={(dictionaries.feasibility || []).map((d) => ({ value: d.id, label: d.value }))}
                      dictType="feasibility"
                      onNewOption={(newOpt) => {
                        setDictionaries((prev) => ({
                          ...prev,
                          feasibility: [...(prev.feasibility || []), { id: newOpt.value, value: newOpt.label }],
                        }));
                      }}
                    />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">ID ШЕ</span>
                  <HighlightFormItem editing={!!editingVacancy} name="unit_id">
                    <Input placeholder="Не указан" />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">Ссылка IQHR</span>
                  <HighlightFormItem editing={!!editingVacancy} name="iqhr_link">
                    <Input placeholder="Ссылка или «нет»" />
                  </HighlightFormItem>
                </div>
              </div>
            </div>

            <div className="vd-col-right">
              <div className="vd-section-title">Команда</div>
              <div className="vd-prop-list">
                <div className="vd-prop-row">
                  <span className="vd-prop-label">Адм. руководитель</span>
                  <HighlightFormItem editing={!!editingVacancy} name="admin_manager_id">
                    <Select
                      popupMatchSelectWidth={false}
                      placeholder="Выберите"
                      options={(dictionaries.admin_manager || []).map((d) => ({ value: d.id, label: d.value }))}
                      allowClear
                      showSearch
                      optionFilterProp="label"
                    />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">Тимлид</span>
                  <HighlightFormItem editing={!!editingVacancy} name="team_lead_text">
                    <Input placeholder="ФИО тимлида" />
                  </HighlightFormItem>
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">Рекрутер</span>
                  {isRecruiter ? (
                    <div className="vd-prop-static">
                      {(editingVacancy ? vacancySummary?.recruiterName : user?.full_name) || '—'}
                    </div>
                  ) : (
                    <HighlightFormItem editing={!!editingVacancy} name="recruiter_id">
                      <Select
                        popupMatchSelectWidth={false}
                        options={users.map((u) => ({ value: u.id, label: u.full_name }))}
                        allowClear
                        showSearch
                        optionFilterProp="label"
                        placeholder="Выберите"
                      />
                    </HighlightFormItem>
                  )}
                </div>

                <div className="vd-prop-row">
                  <span className="vd-prop-label">Доп. рекрутер</span>
                  <Form.Item name="co_recruiter_id">
                    <Select
                      popupMatchSelectWidth={false}
                      options={users.map((u) => ({ value: u.id, label: u.full_name }))}
                      allowClear
                      showSearch
                      optionFilterProp="label"
                      placeholder="Не указан"
                    />
                  </Form.Item>
                </div>
              </div>

              {!isRecruiter && (
                <div className="vd-sub-group">
                  <div className="vd-prop-list">
                    <div className="vd-prop-row">
                      <span className="vd-prop-label">Дата открытия</span>
                      <HighlightFormItem editing={!!editingVacancy} name="open_date">
                        <DatePicker style={{ width: '100%' }} format="DD.MM.YYYY" />
                      </HighlightFormItem>
                    </div>

                    <div className="vd-prop-row">
                      <span className="vd-prop-label">Дата изм. статуса</span>
                      <HighlightFormItem editing={!!editingVacancy} name="status_changed_at">
                        <DatePicker
                          style={{ width: '100%' }}
                          format="DD.MM.YYYY"
                          placeholder="Авто"
                          data-testid="vacancy-status-changed-at"
                        />
                      </HighlightFormItem>
                    </div>

                    {isSuperAdmin && (
                      <div className="vd-prop-row">
                        <span className="vd-prop-label">Дата закрытия</span>
                        <HighlightFormItem editing={!!editingVacancy} name="close_date">
                          <DatePicker style={{ width: '100%' }} format="DD.MM.YYYY" />
                        </HighlightFormItem>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {editingVacancy && vacancySummary && (
                <div className="vd-sub-group">
                  <div className="vd-prop-row vd-prop-row--top">
                    <span className="vd-prop-label">Комментарий</span>
                    <div
                      className={`vd-comment-box ${vacancySummary.comment ? '' : 'vd-comment-box--empty'}`}
                    >
                      {vacancySummary.comment || 'Нет комментария'}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>

          {editingVacancy && vacancySummary && (
            vacancySummary.hasAnyCandidateInfo ? (
              <div className="vd-finalist-card">
                <div className="vd-finalist-head">
                  <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
                    <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-secondary)' }}>
                      Финалист
                    </span>
                    {vacancySummary.candidateName && (
                      <span style={{ fontSize: 14, fontWeight: 600, color: 'var(--text-color)' }}>
                        {vacancySummary.candidateName}
                      </span>
                    )}
                    {vacancySummary.finalistStageLabel && (
                      <Tag
                        color={vacancySummary.statusTagColor}
                        style={{ margin: 0, border: 'none', fontSize: 11.5 }}
                      >
                        {vacancySummary.finalistStageLabel}
                      </Tag>
                    )}
                  </div>
                </div>

                {vacancySummary.finalistRows.length > 0 && (
                  <div className="vd-finalist-grid">
                    {vacancySummary.finalistRows.map((row) => (
                      <div key={row.label} className="vd-finalist-row">
                        <span className="vd-prop-label">{row.label}</span>
                        <span className={`vd-prop-static ${row.value ? '' : 'vd-prop-static--empty'}`}>
                          {row.value || '—'}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                {editingActiveCandidates.length > 1 && (() => {
                  const others = editingActiveCandidates.slice(1);
                  return (
                    <div className="vd-other-candidates">
                      <div className="vd-other-candidates-title">
                        Также в работе ({others.length})
                      </div>
                      <div className="vd-other-candidates-list">
                        {others.map((cand) => {
                          const meta = [
                            cand.source_name,
                            cand.salary_gross ? `${Number(cand.salary_gross).toLocaleString('ru-RU')} ₽` : null,
                            cand.city_text,
                          ].filter(Boolean).join(' · ');
                          return (
                            <div key={cand.id} className="vd-other-candidate-item">
                              <div style={{ display: 'flex', alignItems: 'baseline', flexWrap: 'wrap', gap: '2px 8px', minWidth: 0 }}>
                                <span style={{ fontWeight: 500, color: 'var(--text-color)' }}>
                                  {cand.candidate_name}
                                </span>
                                {meta && <span className="vd-other-candidate-meta">{meta}</span>}
                              </div>
                              <Tag
                                color={getStageTagColor(cand.stage)}
                                style={{ margin: 0, border: 'none', fontSize: 11, flexShrink: 0 }}
                              >
                                {cand.stage}
                              </Tag>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })()}
              </div>
            ) : (
              <div className="vd-finalist-empty">
                <span style={{ fontWeight: 600, color: 'var(--text-color)' }}>Финалист</span>
                <span>Не назначен</span>
              </div>
            )
          )}
        </Form>
      </Drawer>

      <CandidateEventModal
        open={candModalState.open}
        onCancel={() =>
          setCandModalState({
            open: false,
            initialEvent: null,
            presetVacancy: null,
            defaultEventDate: null,
            defaultRejectionReasons: null,
            reportWeek: null,
            fromReport: false,
          })
        }
        onSaved={async () => {
          if (candModalState.fromReport && reportVacancy) {
            const periodVal = reportForm.getFieldValue('week_period') || '';
            const [yr, wk] = periodVal.split('-').map(Number);
            loadReportCandidates(reportVacancy.id, wk, yr);
            try {
              const [repRes, vacRes] = await Promise.all([
                api.get(`/reports/vacancy/${reportVacancy.id}`),
                api.get(`/vacancies/${reportVacancy.id}`),
              ]);
              if (vacRes.data) {
                setReportVacancy(vacRes.data);
              }
              const reports = repRes.data?.items || [];
              const existing = reports.find(
                (r) =>
                  r.week_number === wk &&
                  r.year === yr &&
                  (!isRecruiter || !r.user_id || r.user_id === user?.id)
              );
              if (existing) {
                setEditingReportId(existing.id);
                setHasFilledReport(isReportFilled(existing));
                reportForm.setFieldsValue({
                  offer_made: existing.offer_made || 0,
                  offer_accepted: existing.offer_accepted || 0,
                });
              } else {
                setEditingReportId(null);
                setHasFilledReport(false);
                reportForm.setFieldsValue({
                  offer_made: 0,
                  offer_accepted: 0,
                });
              }
            } catch {
              // ignore refresh errors
            }
          }
          actionRef.current?.reload();
        }}
        initialEvent={candModalState.initialEvent}
        presetVacancy={candModalState.presetVacancy}
        vacanciesOptions={eventVacancies}
        recruitersOptions={users}
        sourcesOptions={(dictionaries.source || []).map((d) => ({ id: d.id, value: d.value }))}
        internalTransferOptions={(dictionaries.internal_transfer || []).map((d) => ({ id: d.id, value: d.value }))}
        rejectionReasonsOptions={rejectionReasonOptions}
        finalistRejectionReasonsOptions={finalistRejectionReasonOptions}
        currentUser={user}
        defaultEventDate={candModalState.defaultEventDate}
        defaultRejectionReasons={candModalState.defaultRejectionReasons}
        reportWeek={candModalState.reportWeek}
        fromReport={candModalState.fromReport}
      />
    </div>
  );
};

export default DashboardPage;