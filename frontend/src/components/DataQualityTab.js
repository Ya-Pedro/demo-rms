import React, { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import {
  Button,
  Checkbox,
  DatePicker,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Skeleton,
  Space,
  Spin,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
  theme,
} from 'antd';
import {
  CloseOutlined,
  DownOutlined,
  EditOutlined,
  FileTextOutlined,
  PlusOutlined,
  SearchOutlined,
  UpOutlined,
} from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import { api, ThemeContext } from '../App';
import { tokenStorage } from '../tokenStorage';
import CandidateEventModal, { getStageTagColor } from './CandidateEventModal';
import { getVacancyStatusToneClass } from './VacancyViewDrawer';
import { ResizableHeaderCell, clampColWidth } from './ColumnSettingsModal';
import useTableDragScroll from '../hooks/useTableDragScroll';

const TABLE_COMPONENTS = { header: { cell: ResizableHeaderCell } };

const DQ_COL_WIDTHS_KEY = 'rms_dq_col_widths_v3';
const DQ_PAGE_SIZE_KEY = 'rms_dq_page_size';
const ACTIONS_COL_WIDTH = 88;
const DEFAULT_DQ_COL_WIDTHS = {
  vacancy_id: 100,
  position_name: 320,
  block: 200,
  status: 150,
  recruiter: 220,
  detail: 320,
};

export const fetchDataQuality = async (filterQueryString) => {
  const qs = filterQueryString ? `?${filterQueryString}` : '';
  const res = await api.get(`/dashboards/data-quality${qs}`);
  return res.data;
};

dayjs.extend(isoWeek);

const { Text } = Typography;

const CATEGORY_META = [
  {
    key: 'critical',
    label: 'Критично',
    hint: 'Ломают графики и периоды',
    dot: '#dc2626',
    accentLight: '#dc2626',
    accentDark: '#f87171',
  },
  {
    key: 'metrics',
    label: 'Воронка и метрики',
    hint: 'Искажают конверсии и ЗП',
    dot: '#d97706',
    accentLight: '#d97706',
    accentDark: '#fbbf24',
  },
  {
    key: 'missing',
    label: 'Незаполненные поля',
    hint: 'Попадают в «Не указан»',
    dot: '#64748b',
    accentLight: '#475569',
    accentDark: '#94a3b8',
  },
];

const CATEGORY_DOT = {
  critical: '#dc2626',
  metrics: '#d97706',
  missing: '#64748b',
};

const REPORT_PRIMARY_CHECKS = new Set([
  'closed_without_offer_made',
  'funnel_order_violation',
  'candidate_sync_mismatch',
  'finalist_rejection_invalid',
  'offer_rejection_invalid',
]);

const DICT_TYPES = [
  'vacancy_status',
  'block',
  'project',
  'admin_manager',
  'source',
  'internal_transfer',
  'it_role',
  'specialist_level',
  'replacement_type',
  'employment_type',
  'feasibility',
  'offer_rejection_reason',
  'finalist_rejection_reason',
];

const RECRUITER_TERMINAL_VACANCY_SAFE_FIELDS = new Set([
  'block_id',
  'project_id',
  'it_role_id',
  'level_id',
  'employment_type_id',
  'replacement_type_id',
  'ex_employee_name',
  'feasibility_id',
  'unit_id',
  'iqhr_link',
  'admin_manager_id',
  'team_lead_text',
]);

const RECRUITER_CANDIDATE_FIELDS = new Set([
  'candidate_name',
  'candidate_company',
  'source_id',
  'internal_transfer_id',
  'salary_gross',
  'city_text',
  'recommender_name',
  'offer_rejection_reason',
  'finalist_rejection_reason',
]);

const RECRUITER_OPEN_LOCKED_FIELDS = new Set([
  'status_id',
  'quantity',
  'recruiter_id',
  'open_date',
  'status_changed_at',
  'close_date',
  ...RECRUITER_CANDIDATE_FIELDS,
]);

const TRACKED_VACANCY_FIELDS = [
  'position_name',
  'status_id',
  'quantity',
  'level_id',
  'it_role_id',
  'project_id',
  'block_id',
  'employment_type_id',
  'replacement_type_id',
  'ex_employee_name',
  'feasibility_id',
  'unit_id',
  'iqhr_link',
  'admin_manager_id',
  'team_lead_text',
  'recruiter_id',
  'co_recruiter_id',
  'open_date',
  'status_changed_at',
  'close_date',
  'candidate_name',
  'candidate_company',
  'source_id',
  'internal_transfer_id',
  'salary_gross',
  'city_text',
  'offer_rejection_reason',
  'finalist_rejection_reason',
];

const DATE_FIELDS = new Set(['open_date', 'close_date', 'status_changed_at']);

const normalizeFieldVal = (key, val) => {
  if (val === undefined || val === null || val === '') return null;
  if (DATE_FIELDS.has(key)) {
    if (dayjs.isDayjs(val)) return val.format('YYYY-MM-DD');
    return String(val);
  }
  if (typeof val === 'string') {
    const t = val.trim();
    return t || null;
  }
  return val;
};

// Единая цветовая палитра статусов вакансий (синхронизирована с вкладкой «Вакансии» / App.css --row-*)
const VACANCY_STATUS_TONE_KEY = {
  'Открыта':                  'open',
  'Преоффер':                 'beige',
  'Согласование фин условий': 'beige',
  'Проверка СБ':              'beige',
  'Проверка сб':              'beige',
  'Оффер':                    'lgreen',
  'Оффер принят':             'lgreen',
  'Подготовка документов':    'lgreen',
  'Выход':                    'lgreen',
  'Закрыта':                  'green',
  'Hold':                     'blue',
  'Отмена':                   'red',
};

const getVacancyStatusTagStyle = (statusLabel, isDarkMode) => {
  const tone = VACANCY_STATUS_TONE_KEY[statusLabel];
  switch (tone) {
    case 'open':
      return {
        background: 'var(--row-open)',
        color: 'var(--text-color)',
        border: '1px solid var(--border-color)',
      };
    case 'beige':
      return {
        background: 'var(--row-beige)',
        color: isDarkMode ? '#f3d5a5' : '#7c5319',
        border: `1px solid ${isDarkMode ? '#4a3d2b' : '#e6cfa8'}`,
      };
    case 'lgreen':
      return {
        background: 'var(--row-lgreen)',
        color: isDarkMode ? '#a5d6a7' : '#2e6b34',
        border: `1px solid ${isDarkMode ? '#2c4732' : '#c5e1c7'}`,
      };
    case 'green':
      return {
        background: 'var(--row-green)',
        color: isDarkMode ? '#81c784' : '#1b5e20',
        border: `1px solid ${isDarkMode ? '#2e5938' : '#81c784'}`,
      };
    case 'blue':
      return {
        background: 'var(--row-blue)',
        color: isDarkMode ? '#90caf9' : '#1565c0',
        border: `1px solid ${isDarkMode ? '#2b405c' : '#90caf9'}`,
      };
    case 'red':
      return {
        background: 'var(--row-red)',
        color: isDarkMode ? '#ef9a9a' : '#b71c1c',
        border: `1px solid ${isDarkMode ? '#592a2c' : '#ef9a9a'}`,
      };
    default:
      return {
        background: 'var(--table-header-bg)',
        color: 'var(--text-secondary)',
        border: '1px solid var(--border-color)',
      };
  }
};

function VacancyStatusTag({ status, fontSize = 12, style }) {
  const { isDarkMode } = useContext(ThemeContext);
  return (
    <Tag
      style={{
        margin: 0,
        fontSize,
        fontWeight: 500,
        ...getVacancyStatusTagStyle(status, isDarkMode),
        ...style,
      }}
    >
      {status}
    </Tag>
  );
}

const formatWeekLabel = (year, week) => {
  try {
    const ws = dayjs().year(year).isoWeek(week).startOf('isoWeek');
    const we = ws.add(6, 'day');
    return `Неделя ${week}, ${year} (${ws.format('DD.MM')} – ${we.format('DD.MM.YY')})`;
  } catch {
    return `Неделя ${week}, ${year}`;
  }
};

const buildWeekOptionsForVacancy = (reports = []) => {
  const map = new Map();
  const curWk = dayjs().isoWeek();
  const curYr = dayjs().year();

  for (let w = curWk; w >= 1; w -= 1) {
    const k = `${curYr}-${w}`;
    map.set(k, { value: k, year: curYr, week: w, hasReport: false });
  }
  reports.forEach((r) => {
    const k = `${r.year}-${r.week_number}`;
    map.set(k, { value: k, year: r.year, week: r.week_number, hasReport: true });
  });

  return Array.from(map.values())
    .sort((a, b) => (b.year - a.year) || (b.week - a.week))
    .map((item) => ({
      value: item.value,
      label: `${formatWeekLabel(item.year, item.week)}${item.hasReport ? ' · есть отчёт' : ''}`,
    }));
};

/* ============================================================================
 * Native «Редактирование вакансии» Drawer (reuses .vacancy-edit-drawer CSS)
 * ========================================================================== */
function NativeVacancyEditDrawer({
  open,
  vacancyDbId,
  vacancyIssues,
  dicts,
  users,
  refsLoading,
  onClose,
  onOpenReport,
  onDataChanged,
  isMobile,
}) {
  const { token } = theme.useToken();
  const [form] = Form.useForm();
  const currentUser = useMemo(() => tokenStorage.getUser(), []);
  const isRecruiter = currentUser?.role === 'recruiter';
  const isAdminOrSuper = currentUser?.role === 'admin' || currentUser?.role === 'superadmin';

  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [vacancy, setVacancy] = useState(null);
  const [events, setEvents] = useState([]);

  const initialSnapshotRef = useRef({});
  const [initialSnapshot, setInitialSnapshot] = useState({});
  const watchedStatusId = Form.useWatch('status_id', form);
  const watchedReplacementId = Form.useWatch('replacement_type_id', form);
  const watchedSourceId = Form.useWatch('source_id', form);

  const flaggedFields = useMemo(() => {
    const s = new Set();
    (vacancyIssues || []).forEach((iss) => {
      (iss.focus_fields || []).forEach((f) => s.add(f));
    });
    return s;
  }, [vacancyIssues]);

  const isVacancyClosed = vacancy?.status?.value === 'Закрыта';
  const isVacancyTerminalOrHold = ['Закрыта', 'Hold', 'Отмена'].includes(vacancy?.status?.value);
  const isRecruiterRestrictedStatus = isRecruiter && isVacancyTerminalOrHold;

  const isWatchedInternalTransfer = useMemo(() => {
    const src = (dicts.source || []).find((d) => d.id === watchedSourceId);
    return Boolean(src?.value && src.value.toLowerCase().includes('внутренний перевод'));
  }, [dicts.source, watchedSourceId]);

  const isFieldDisabled = useCallback(
    (fieldKey) => {
      if (isAdminOrSuper) return false;
      if (!isRecruiter) return true;

      // Поля финалиста / кандидата:
      // - на Отмена / Hold / Открыта и активных этапах — рекрутер не правит их напрямую в карточке вакансии
      // - на Закрыта — можно править СТРОГО только поля, по которым есть замечание Контроля данных
      if (RECRUITER_CANDIDATE_FIELDS.has(fieldKey)) {
        if (!isVacancyClosed) return true;
        if (flaggedFields.has(fieldKey)) return false;
        if (fieldKey === 'internal_transfer_id' && flaggedFields.has('source_id') && isWatchedInternalTransfer) {
          return false;
        }
        return true;
      }

      if (isVacancyTerminalOrHold) {
        if (!RECRUITER_TERMINAL_VACANCY_SAFE_FIELDS.has(fieldKey)) return true;
        const initVal = initialSnapshot[fieldKey];
        const wasEmpty = initVal === null || initVal === undefined || initVal === '';
        return !(wasEmpty || flaggedFields.has(fieldKey));
      }

      return RECRUITER_OPEN_LOCKED_FIELDS.has(fieldKey);
    },
    [
      isAdminOrSuper,
      isRecruiter,
      isVacancyClosed,
      isVacancyTerminalOrHold,
      initialSnapshot,
      flaggedFields,
      isWatchedInternalTransfer,
    ]
  );

  const hasEditableCandidateFields = useMemo(() => {
    if (isAdminOrSuper) return true;
    if (!isRecruiter || !isVacancyClosed) return false;
    return Array.from(RECRUITER_CANDIDATE_FIELDS).some((k) => !isFieldDisabled(k));
  }, [isAdminOrSuper, isRecruiter, isVacancyClosed, isFieldDisabled]);

  const readOnlyFinalistSummary = useMemo(() => {
    if (!vacancy) return { hasAny: false, rows: [] };
    const sourceLabel =
      (dicts.source || []).find((d) => d.id === vacancy.source_id)?.value ||
      vacancy.source?.value ||
      null;
    const transferLabel =
      (dicts.internal_transfer || []).find((d) => d.id === vacancy.internal_transfer_id)?.value ||
      vacancy.internal_transfer?.value ||
      null;
    const salaryLabel =
      vacancy.salary_gross !== null && vacancy.salary_gross !== undefined && Number(vacancy.salary_gross) > 0
        ? `${Number(vacancy.salary_gross).toLocaleString('ru-RU')} ₽`
        : null;
    const rows = [
      { label: 'ФИО кандидата', value: vacancy.candidate_name?.trim() || null },
      { label: 'Источник найма', value: sourceLabel },
      { label: 'Доход (Gross)', value: salaryLabel },
      { label: 'Компания', value: vacancy.candidate_company?.trim() || null },
      { label: 'Город', value: vacancy.city_text?.trim() || null },
      ...(transferLabel ? [{ label: 'Внутр. перевод', value: transferLabel }] : []),
      ...(vacancy.offer_rejection_reason ? [{ label: 'Отказ от оффера', value: vacancy.offer_rejection_reason }] : []),
      ...(vacancy.finalist_rejection_reason ? [{ label: 'Отказ финалисту', value: vacancy.finalist_rejection_reason }] : []),
    ].filter((r) => Boolean(r.value));
    return { hasAny: rows.length > 0 || events.length > 0, rows };
  }, [vacancy, dicts.source, dicts.internal_transfer, events.length]);

  const loadVacancy = useCallback(
    async (vacId) => {
      if (!vacId) return;
      setLoading(true);
      try {
        const [vacRes, evRes] = await Promise.all([
          api.get(`/vacancies/${vacId}`),
          api.get(`/events/candidates?vacancy_id=${vacId}&limit=100`).catch(() => ({ data: { items: [] } })),
        ]);
        const v = vacRes.data;
        setVacancy(v);
        setEvents(evRes?.data?.items || []);

        const initVals = {
          position_name: v.position_name || '',
          status_id: v.status_id ?? null,
          quantity: v.quantity ?? 1,
          level_id: v.level_id ?? null,
          it_role_id: v.it_role_id ?? null,
          project_id: v.project_id ?? null,
          block_id: v.block_id ?? null,
          employment_type_id: v.employment_type_id ?? null,
          replacement_type_id: v.replacement_type_id ?? null,
          ex_employee_name: v.ex_employee_name || '',
          feasibility_id: v.feasibility_id ?? null,
          unit_id: v.unit_id || '',
          iqhr_link: v.iqhr_link || '',
          admin_manager_id: v.admin_manager_id ?? null,
          team_lead_text: v.team_lead_text || '',
          recruiter_id: v.recruiter_id ?? null,
          co_recruiter_id: v.co_recruiter_id ?? null,
          open_date: v.open_date ? dayjs(v.open_date) : null,
          status_changed_at: v.status_changed_at ? dayjs(v.status_changed_at) : null,
          close_date: v.close_date ? dayjs(v.close_date) : null,
          candidate_name: v.candidate_name || '',
          candidate_company: v.candidate_company || '',
          source_id: v.source_id ?? null,
          internal_transfer_id: v.internal_transfer_id ?? null,
          salary_gross: v.salary_gross ?? null,
          city_text: v.city_text || '',
          offer_rejection_reason: v.offer_rejection_reason || null,
          finalist_rejection_reason: v.finalist_rejection_reason || null,
        };
        const snapObj = Object.fromEntries(
          TRACKED_VACANCY_FIELDS.map((k) => [k, normalizeFieldVal(k, initVals[k])])
        );
        initialSnapshotRef.current = snapObj;
        setInitialSnapshot(snapObj);
        form.setFieldsValue(initVals);
      } catch (err) {
        message.error(err?.response?.data?.detail || 'Не удалось загрузить вакансию');
      } finally {
        setLoading(false);
      }
    },
    [form]
  );

  useEffect(() => {
    if (!open || !vacancyDbId) return;
    if (vacancy?.id !== vacancyDbId) {
      setVacancy(null);
      form.resetFields();
    }
    loadVacancy(vacancyDbId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, vacancyDbId]);

  const handleSave = async () => {
    if (!vacancy) return;
    try {
      if (!isFieldDisabled('position_name')) {
        await form.validateFields(['position_name']);
      }
      const vals = form.getFieldsValue(TRACKED_VACANCY_FIELDS);
      const payload = {};
      TRACKED_VACANCY_FIELDS.forEach((k) => {
        if (isFieldDisabled(k)) return;
        const nextNorm = normalizeFieldVal(k, vals[k]);
        const prevNorm = initialSnapshotRef.current[k] ?? null;
        if (nextNorm !== prevNorm) {
          payload[k] = nextNorm;
        }
      });
      if (Object.keys(payload).length === 0) {
        message.info('Изменений нет');
        return;
      }
      if (isAdminOrSuper) {
        payload.from_data_quality = true;
      }
      setSaving(true);
      await api.patch(`/vacancies/${vacancy.id}`, payload);
      message.success('Вакансия сохранена');
      await loadVacancy(vacancy.id);
      onDataChanged?.();
    } catch (err) {
      if (err?.errorFields) return;
      const detail = err?.response?.data?.detail;
      message.error(typeof detail === 'string' ? detail : 'Ошибка сохранения вакансии');
    } finally {
      setSaving(false);
    }
  };

  const dictOpts = (type) => (dicts[type] || []).map((d) => ({ value: d.id, label: d.value }));
  const dictValOpts = (type) => (dicts[type] || []).map((d) => ({ value: d.value, label: d.value }));
  const userOpts = useMemo(
    () =>
      (users || []).map((u) => ({
        value: u.id,
        label: u.is_active === false ? `${u.full_name} (неакт.)` : u.full_name,
      })),
    [users]
  );

  const selectedStatusLabel = useMemo(() => {
    const found = (dicts.vacancy_status || []).find((d) => d.id === watchedStatusId);
    return found?.value || vacancy?.status?.value || '';
  }, [dicts.vacancy_status, watchedStatusId, vacancy]);

  const selectedStatusToneClass = getVacancyStatusToneClass(selectedStatusLabel);

  const showExEmployee = useMemo(() => {
    if (flaggedFields.has('ex_employee_name')) return true;
    if (vacancy?.ex_employee_name) return true;
    const rep = (dicts.replacement_type || []).find((d) => d.id === watchedReplacementId);
    return Boolean(rep?.value && rep.value.toLowerCase().includes('замен'));
  }, [dicts.replacement_type, watchedReplacementId, vacancy, flaggedFields]);

  const showInternalTransfer = useMemo(() => {
    if (flaggedFields.has('internal_transfer_id')) return true;
    if (vacancy?.internal_transfer_id) return true;
    const src = (dicts.source || []).find((d) => d.id === watchedSourceId);
    return Boolean(src?.value && src.value.toLowerCase().includes('внутренний перевод'));
  }, [dicts.source, watchedSourceId, vacancy, flaggedFields]);

  const footerDates = useMemo(() => {
    if (!vacancy) return [];
    const list = [];
    if (vacancy.open_date) list.push({ label: 'Открыта', value: dayjs(vacancy.open_date).format('DD.MM.YYYY') });
    if (vacancy.status_changed_at) {
      list.push({ label: 'Статус изменён', value: dayjs(vacancy.status_changed_at).format('DD.MM.YYYY') });
    }
    if (vacancy.close_date) {
      list.push({ label: 'Закрыта', value: dayjs(vacancy.close_date).format('DD.MM.YYYY'), isClosed: true });
    }
    return list;
  }, [vacancy]);

  const rowCls = (field, base = 'vd-prop-row') =>
    `${base}${flaggedFields.has(field) ? ' vd-row--flagged' : ''}`;

  return (
    <>
      <Drawer
        rootClassName="vacancy-edit-drawer"
        open={open}
        onClose={onClose}
        width={isMobile ? '100%' : 860}
        title={
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span style={{ fontWeight: 600 }}>Редактирование вакансии</span>
            {vacancy && (
              <span
                style={{
                  fontSize: 13,
                  fontWeight: 400,
                  color: token.colorTextTertiary,
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                #{vacancy.vacancy_id || vacancy.id}
              </span>
            )}
          </div>
        }
        extra={
          <Space size={8}>
            {vacancy && (isAdminOrSuper || !isVacancyTerminalOrHold) && (
              <Button icon={<FileTextOutlined />} onClick={() => onOpenReport?.(vacancy.id)}>
                Отчёт
              </Button>
            )}
            <Button onClick={onClose}>Отмена</Button>
            <Button type="primary" loading={saving} onClick={handleSave}>
              Сохранить
            </Button>
          </Space>
        }
        footer={
          footerDates.length > 0 ? (
            <div className="vd-footer-bar">
              {footerDates.map((item) => (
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
        {(loading || refsLoading) && !vacancy ? (
          <Skeleton active paragraph={{ rows: 10 }} />
        ) : (
          <Spin spinning={loading}>
            {(vacancyIssues || []).length > 0 && (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 4,
                  padding: '8px 12px',
                  marginBottom: 16,
                  borderRadius: 8,
                  background: token.colorFillAlter,
                  border: `1px solid ${token.colorBorderSecondary}`,
                  fontSize: 12.5,
                }}
              >
                {vacancyIssues.map((iss, idx) => (
                  <div key={`${iss.checkKey}-${idx}`} style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
                    <span
                      style={{
                        width: 6,
                        height: 6,
                        borderRadius: '50%',
                        background: CATEGORY_DOT[iss.category] || '#64748b',
                        flexShrink: 0,
                        transform: 'translateY(-1px)',
                      }}
                    />
                    <span>
                      <span style={{ fontWeight: 500, color: token.colorText }}>{iss.checkTitle}</span>
                      <span style={{ color: token.colorTextSecondary }}> — {iss.detail}</span>
                    </span>
                  </div>
                ))}
              </div>
            )}

            {isRecruiterRestrictedStatus && (
              <div
                data-testid="recruiter-closed-mode-banner"
                style={{
                  padding: '8px 12px',
                  marginBottom: 12,
                  borderRadius: 8,
                  background: token.colorInfoBg,
                  border: `1px solid ${token.colorInfoBorder}`,
                  fontSize: 12.5,
                  color: token.colorText,
                }}
              >
                {isVacancyClosed
                  ? hasEditableCandidateFields
                    ? 'Закрытая вакансия: можно заполнить пустые поля заявки и исправить отмеченные поля кандидата. Остальные поля, статус и даты заблокированы.'
                    : 'Закрытая вакансия: можно заполнить только пустые поля заявки. Данные кандидата, статус, даты и заполненные поля заблокированы.'
                  : `Вакансия в статусе «${vacancy?.status?.value}»: можно заполнить только пустые поля заявки. Данные кандидата, статус, даты и заполненные поля заблокированы.`}
              </div>
            )}

            <Form form={form} layout="vertical">
              <div className="vd-header-block">
                <Form.Item
                  name="position_name"
                  className="vd-title-item"
                  rules={[{ required: true, message: 'Укажите название вакансии' }]}
                >
                  <Input className="vd-title-input" placeholder="Название вакансии" disabled={isFieldDisabled('position_name')} />
                </Form.Item>

                <div className="vd-meta-bar">
                  <Form.Item name="status_id" className={flaggedFields.has('status_id') ? 'vd-row--flagged' : ''}>
                    <Select
                      className={`vd-status-select ${selectedStatusToneClass}`}
                      popupMatchSelectWidth={false}
                      style={{ minWidth: 168 }}
                      placeholder="Статус"
                      options={dictOpts('vacancy_status')}
                      allowClear={!isFieldDisabled('status_id')}
                      disabled={isFieldDisabled('status_id')}
                      optionRender={(option) => (
                        <span className={`vd-status-option ${getVacancyStatusToneClass(option.label)}`}>
                          <span className="vd-status-dot" />
                          <span>{option.label}</span>
                        </span>
                      )}
                      labelRender={({ label }) => (
                        <span className={`vd-status-option ${getVacancyStatusToneClass(label)}`}>
                          <span className="vd-status-dot" />
                          <span>{label}</span>
                        </span>
                      )}
                    />
                  </Form.Item>

                  <Form.Item
                    name="quantity"
                    className={flaggedFields.has('quantity') ? 'vd-row--flagged' : ''}
                    rules={[{ required: true, type: 'number', min: 1, message: 'Минимум 1' }]}
                  >
                    <InputNumber min={1} precision={0} style={{ width: 92 }} suffix="шт." disabled={isFieldDisabled('quantity')} />
                  </Form.Item>
                </div>
              </div>

              <div className="vd-columns">
                <div className="vd-col-left">
                  <div className="vd-section-title">Заявка</div>
                  <div className="vd-prop-list">
                    <div className={rowCls('level_id')}>
                      <span className="vd-prop-label">Уровень</span>
                      <Form.Item name="level_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('specialist_level')} allowClear={!isFieldDisabled('level_id')} disabled={isFieldDisabled('level_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('it_role_id')}>
                      <span className="vd-prop-label">ИТ-роль</span>
                      <Form.Item name="it_role_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('it_role')} allowClear={!isFieldDisabled('it_role_id')} showSearch optionFilterProp="label" disabled={isFieldDisabled('it_role_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('project_id')}>
                      <span className="vd-prop-label">Проект</span>
                      <Form.Item name="project_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('project')} allowClear={!isFieldDisabled('project_id')} showSearch optionFilterProp="label" disabled={isFieldDisabled('project_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('block_id')}>
                      <span className="vd-prop-label">Блок</span>
                      <Form.Item name="block_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('block')} allowClear={!isFieldDisabled('block_id')} showSearch optionFilterProp="label" disabled={isFieldDisabled('block_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('employment_type_id')}>
                      <span className="vd-prop-label">Вид занятости</span>
                      <Form.Item name="employment_type_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('employment_type')} allowClear={!isFieldDisabled('employment_type_id')} disabled={isFieldDisabled('employment_type_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('replacement_type_id')}>
                      <span className="vd-prop-label">Новая / замена</span>
                      <Form.Item name="replacement_type_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('replacement_type')} allowClear={!isFieldDisabled('replacement_type_id')} disabled={isFieldDisabled('replacement_type_id')} />
                      </Form.Item>
                    </div>

                    {showExEmployee && (
                      <div className={rowCls('ex_employee_name')}>
                        <span className="vd-prop-label">Бывший сотр.</span>
                        <Form.Item name="ex_employee_name">
                          <Input placeholder="ФИО бывшего сотрудника" allowClear={!isFieldDisabled('ex_employee_name')} disabled={isFieldDisabled('ex_employee_name')} />
                        </Form.Item>
                      </div>
                    )}

                    <div className={rowCls('feasibility_id')}>
                      <span className="vd-prop-label">ТЭО проекта</span>
                      <Form.Item name="feasibility_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('feasibility')} allowClear={!isFieldDisabled('feasibility_id')} showSearch optionFilterProp="label" disabled={isFieldDisabled('feasibility_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('unit_id')}>
                      <span className="vd-prop-label">ID ШЕ</span>
                      <Form.Item name="unit_id">
                        <Input placeholder="Не указан" disabled={isFieldDisabled('unit_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('iqhr_link')}>
                      <span className="vd-prop-label">Ссылка IQHR</span>
                      <Form.Item name="iqhr_link">
                        <Input placeholder="Ссылка или «нет»" disabled={isFieldDisabled('iqhr_link')} />
                      </Form.Item>
                    </div>
                  </div>
                </div>

                <div className="vd-col-right">
                  <div className="vd-section-title">Команда</div>
                  <div className="vd-prop-list">
                    <div className={rowCls('admin_manager_id')}>
                      <span className="vd-prop-label">Адм. руководитель</span>
                      <Form.Item name="admin_manager_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('admin_manager')} allowClear={!isFieldDisabled('admin_manager_id')} showSearch optionFilterProp="label" disabled={isFieldDisabled('admin_manager_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('team_lead_text')}>
                      <span className="vd-prop-label">Тимлид</span>
                      <Form.Item name="team_lead_text">
                        <Input placeholder="ФИО тимлида" disabled={isFieldDisabled('team_lead_text')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('recruiter_id')}>
                      <span className="vd-prop-label">Рекрутер</span>
                      <Form.Item name="recruiter_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={userOpts} allowClear={!isFieldDisabled('recruiter_id')} showSearch optionFilterProp="label" disabled={isFieldDisabled('recruiter_id')} />
                      </Form.Item>
                    </div>

                    <div className={rowCls('co_recruiter_id')}>
                      <span className="vd-prop-label">Доп. рекрутер</span>
                      <Form.Item name="co_recruiter_id">
                        <Select popupMatchSelectWidth={false} placeholder="Не указан" options={userOpts} allowClear={!isFieldDisabled('co_recruiter_id')} showSearch optionFilterProp="label" disabled={isFieldDisabled('co_recruiter_id')} />
                      </Form.Item>
                    </div>
                  </div>

                  <div className="vd-sub-group">
                    <div className="vd-prop-list">
                      <div className={rowCls('open_date')}>
                        <span className="vd-prop-label">Дата открытия</span>
                        <Form.Item name="open_date">
                          <DatePicker style={{ width: '100%' }} format="DD.MM.YYYY" disabled={isFieldDisabled('open_date')} />
                        </Form.Item>
                      </div>

                      <div className={rowCls('status_changed_at')}>
                        <span className="vd-prop-label">Дата изм. статуса</span>
                        <Form.Item name="status_changed_at">
                          <DatePicker style={{ width: '100%' }} format="DD.MM.YYYY" placeholder="Авто" disabled={isFieldDisabled('status_changed_at')} />
                        </Form.Item>
                      </div>

                      <div className={rowCls('close_date')}>
                        <span className="vd-prop-label">Дата закрытия</span>
                        <Form.Item name="close_date">
                          <DatePicker style={{ width: '100%' }} format="DD.MM.YYYY" disabled={isFieldDisabled('close_date')} />
                        </Form.Item>
                      </div>
                    </div>
                  </div>

                  {vacancy && (
                    <div className="vd-sub-group">
                      <div className="vd-prop-row vd-prop-row--top">
                        <span className="vd-prop-label">Комментарий</span>
                        <div className={`vd-comment-box ${vacancy.comment ? '' : 'vd-comment-box--empty'}`}>
                          {vacancy.comment || 'Нет комментария'}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {!hasEditableCandidateFields && !readOnlyFinalistSummary.hasAny ? (
                <div className="vd-finalist-empty" data-testid="dq-finalist-readonly-empty">
                  <span style={{ fontWeight: 600, color: 'var(--text-color)' }}>Финалист</span>
                  <span>Не назначен</span>
                </div>
              ) : (
              <div className="vd-finalist-card" data-testid={hasEditableCandidateFields ? 'dq-finalist-editable' : 'dq-finalist-readonly'}>
                <div className="vd-finalist-head">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-secondary)' }}>
                      {hasEditableCandidateFields ? 'Финалист и данные кандидата' : 'Финалист'}
                    </span>
                    {selectedStatusLabel && (
                      <VacancyStatusTag status={selectedStatusLabel} fontSize={11.5} />
                    )}
                  </div>
                </div>

                {hasEditableCandidateFields ? (
                <div className="vd-finalist-grid">
                  <div className={rowCls('candidate_name', 'vd-finalist-row vd-finalist-row--edit')}>
                    <span className="vd-prop-label">ФИО кандидата</span>
                    <Form.Item name="candidate_name">
                      <Input placeholder="Не указано" allowClear={!isFieldDisabled('candidate_name')} disabled={isFieldDisabled('candidate_name')} />
                    </Form.Item>
                  </div>

                  <div className={rowCls('source_id', 'vd-finalist-row vd-finalist-row--edit')}>
                    <span className="vd-prop-label">Источник найма</span>
                    <Form.Item name="source_id">
                      <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('source')} allowClear={!isFieldDisabled('source_id')} showSearch optionFilterProp="label" disabled={isFieldDisabled('source_id')} />
                    </Form.Item>
                  </div>

                  <div className={rowCls('salary_gross', 'vd-finalist-row vd-finalist-row--edit')}>
                    <span className="vd-prop-label">Доход (Gross), ₽</span>
                    <Form.Item name="salary_gross">
                      <InputNumber min={0} step={10000} style={{ width: '100%' }} placeholder="Не указан" disabled={isFieldDisabled('salary_gross')} />
                    </Form.Item>
                  </div>

                  <div className={rowCls('candidate_company', 'vd-finalist-row vd-finalist-row--edit')}>
                    <span className="vd-prop-label">Компания</span>
                    <Form.Item name="candidate_company">
                      <Input placeholder="Не указана" allowClear={!isFieldDisabled('candidate_company')} disabled={isFieldDisabled('candidate_company')} />
                    </Form.Item>
                  </div>

                  <div className={rowCls('city_text', 'vd-finalist-row vd-finalist-row--edit')}>
                    <span className="vd-prop-label">Город</span>
                    <Form.Item name="city_text">
                      <Input placeholder="Не указан" allowClear={!isFieldDisabled('city_text')} disabled={isFieldDisabled('city_text')} />
                    </Form.Item>
                  </div>

                  {showInternalTransfer && (
                    <div className={rowCls('internal_transfer_id', 'vd-finalist-row vd-finalist-row--edit')}>
                      <span className="vd-prop-label">Внутр. перевод</span>
                      <Form.Item name="internal_transfer_id">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictOpts('internal_transfer')} allowClear={!isFieldDisabled('internal_transfer_id')} disabled={isFieldDisabled('internal_transfer_id')} />
                      </Form.Item>
                    </div>
                  )}

                  {(flaggedFields.has('offer_rejection_reason') || vacancy?.offer_rejection_reason) && (
                    <div className={rowCls('offer_rejection_reason', 'vd-finalist-row vd-finalist-row--edit')}>
                      <span className="vd-prop-label">Отказ от оффера</span>
                      <Form.Item name="offer_rejection_reason">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictValOpts('offer_rejection_reason')} allowClear={!isFieldDisabled('offer_rejection_reason')} showSearch optionFilterProp="label" disabled={isFieldDisabled('offer_rejection_reason')} />
                      </Form.Item>
                    </div>
                  )}

                  {(flaggedFields.has('finalist_rejection_reason') || vacancy?.finalist_rejection_reason) && (
                    <div className={rowCls('finalist_rejection_reason', 'vd-finalist-row vd-finalist-row--edit')}>
                      <span className="vd-prop-label">Отказ финалисту</span>
                      <Form.Item name="finalist_rejection_reason">
                        <Select popupMatchSelectWidth={false} placeholder="Выберите" options={dictValOpts('finalist_rejection_reason')} allowClear={!isFieldDisabled('finalist_rejection_reason')} showSearch optionFilterProp="label" disabled={isFieldDisabled('finalist_rejection_reason')} />
                      </Form.Item>
                    </div>
                  )}
                </div>
                ) : readOnlyFinalistSummary.rows.length > 0 ? (
                <div className="vd-finalist-grid">
                  {readOnlyFinalistSummary.rows.map((row) => (
                    <div key={row.label} className="vd-finalist-row">
                      <span className="vd-prop-label">{row.label}</span>
                      <span className="vd-prop-static">{row.value}</span>
                    </div>
                  ))}
                </div>
                ) : null}

                {events.length > 0 && (
                  <div className="vd-other-candidates">
                    <div className="vd-other-candidates-title">
                      Записи в «Финалистах и офферах» ({events.length})
                    </div>
                    <div className="vd-other-candidates-list">
                      {events.map((ev) => {
                        const meta = [
                          ev.event_date ? dayjs(ev.event_date).format('DD.MM.YYYY') : null,
                          ev.offer_rejection_reason ? `Причина: ${ev.offer_rejection_reason}` : null,
                        ]
                          .filter(Boolean)
                          .join(' · ');
                        return (
                          <div
                            key={ev.id}
                            className="vd-other-candidate-item"
                            style={{ cursor: 'default' }}
                          >
                            <div style={{ display: 'flex', alignItems: 'baseline', flexWrap: 'wrap', gap: '2px 8px', minWidth: 0 }}>
                              <span style={{ fontWeight: 500, color: 'var(--text-color)' }}>
                                {ev.candidate_name}
                              </span>
                              {meta && <span className="vd-other-candidate-meta">{meta}</span>}
                            </div>
                            <Tag color={getStageTagColor(ev.stage)} style={{ margin: 0, border: 'none', fontSize: 11, flexShrink: 0 }}>
                              {ev.stage}
                            </Tag>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
              )}
            </Form>
          </Spin>
        )}
      </Drawer>
    </>
  );
}

/* ============================================================================
 * Native «Редактировать отчёт» Modal (matches DashboardPage.js report modal)
 * ========================================================================== */
function NativeReportEditModal({
  open,
  vacancyDbId,
  vacancyIssues,
  dicts,
  users,
  onClose,
  onOpenVacancy,
  onDataChanged,
  isMobile,
}) {
  const { token } = theme.useToken();
  const [form] = Form.useForm();
  const currentUser = useMemo(() => tokenStorage.getUser(), []);
  const isRecruiter = currentUser?.role === 'recruiter';
  const isAdminOrSuper = currentUser?.role === 'admin' || currentUser?.role === 'superadmin';

  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [vacancy, setVacancy] = useState(null);
  const [reports, setReports] = useState([]);
  const [events, setEvents] = useState([]);
  const [selectedReportId, setSelectedReportId] = useState(null);
  const [candModal, setCandModal] = useState({ open: false, initialEvent: null });

  const weekOptions = useMemo(() => {
    if (isRecruiter) {
      const curD = dayjs();
      const prevD = curD.subtract(1, 'week');
      const allowed = [
        { year: curD.isoWeekYear(), week: curD.isoWeek() },
        { year: prevD.isoWeekYear(), week: prevD.isoWeek() },
      ];
      return allowed.map(({ year, week }) => {
        const hasRep = (reports || []).some((r) => r.year === year && r.week_number === week);
        return {
          value: `${year}-${week}`,
          label: `${formatWeekLabel(year, week)}${hasRep ? ' · есть отчёт' : ''}`,
        };
      });
    }
    return buildWeekOptionsForVacancy(reports);
  }, [reports, isRecruiter]);

  const applyPeriodToForm = useCallback(
    (periodKey, repList) => {
      const [yr, wk] = String(periodKey || '').split('-').map(Number);
      const found = (repList || []).find((r) => r.year === yr && r.week_number === wk);
      if (found) {
        setSelectedReportId(found.id);
        form.setFieldsValue({
          week_period: periodKey,
          resumes_sent: found.resumes_sent ?? 0,
          candidates_agreed: found.candidates_agreed ?? 0,
          interviews_conducted: found.interviews_conducted ?? 0,
          interviews_planned: found.interviews_planned ?? 0,
          offer_made: found.offer_made ?? 0,
          offer_accepted: found.offer_accepted ?? 0,
          offer_rejection_reason: found.offer_rejection_reason || null,
        });
      } else {
        setSelectedReportId(null);
        form.setFieldsValue({
          week_period: periodKey,
          resumes_sent: 0,
          candidates_agreed: 0,
          interviews_conducted: 0,
          interviews_planned: 0,
          offer_made: 0,
          offer_accepted: 0,
          offer_rejection_reason: null,
        });
      }
    },
    [form]
  );

  const offerRejDictRef = useRef([]);
  offerRejDictRef.current = dicts.offer_rejection_reason || [];

  const loadBundle = useCallback(
    async (vacId, keepPeriodKey = null) => {
      if (!vacId) return;
      setLoading(true);
      try {
        const [vacRes, repRes, evRes] = await Promise.all([
          api.get(`/vacancies/${vacId}`),
          api.get(`/reports/vacancy/${vacId}?limit=100`).catch(() => ({ data: { items: [] } })),
          api.get(`/events/candidates?vacancy_id=${vacId}&limit=100`).catch(() => ({ data: { items: [] } })),
        ]);
        const v = vacRes.data;
        const repItems = repRes?.data?.items || [];
        setVacancy(v);
        setReports(repItems);
        setEvents(evRes?.data?.items || []);

        let initialKey = keepPeriodKey;
        if (!initialKey) {
          if (isRecruiter) {
            initialKey = `${dayjs().isoWeekYear()}-${dayjs().isoWeek()}`;
          } else if (repItems.length > 0) {
            const sorted = [...repItems].sort((a, b) => (b.year - a.year) || (b.week_number - a.week_number));
            const validOffReasons = new Set(
              (offerRejDictRef.current || []).map((d) => String(d.value || '').trim().toLowerCase())
            );
            const badReasonRep = sorted.find((r) => {
              if (!r.offer_rejection_reason || !String(r.offer_rejection_reason).trim()) return false;
              return String(r.offer_rejection_reason)
                .split(',')
                .some((tok) => tok.trim() && !validOffReasons.has(tok.trim().toLowerCase()));
            });
            const picked = badReasonRep || sorted[0];
            initialKey = `${picked.year}-${picked.week_number}`;
          } else {
            initialKey = `${dayjs().year()}-${dayjs().isoWeek()}`;
          }
        }
        applyPeriodToForm(initialKey, repItems);
      } catch (err) {
        message.error(err?.response?.data?.detail || 'Не удалось загрузить отчёты вакансии');
      } finally {
        setLoading(false);
      }
    },
    [applyPeriodToForm, isRecruiter]
  );

  useEffect(() => {
    if (!open || !vacancyDbId) return;
    loadBundle(vacancyDbId);
  }, [open, vacancyDbId, loadBundle]);

  const handleSave = async () => {
    if (!vacancy) return;
    try {
      const vals = await form.validateFields();
      const [yr, wk] = String(vals.week_period).split('-').map(Number);
      setSaving(true);
      const body = {
        resumes_sent: Number(vals.resumes_sent) || 0,
        candidates_agreed: Number(vals.candidates_agreed) || 0,
        interviews_conducted: Number(vals.interviews_conducted) || 0,
        interviews_planned: Number(vals.interviews_planned) || 0,
        ...(isAdminOrSuper
          ? {
              offer_made: Number(vals.offer_made) || 0,
              offer_accepted: Number(vals.offer_accepted) || 0,
              offer_rejection_reason: vals.offer_rejection_reason || null,
            }
          : {}),
      };
      if (selectedReportId) {
        await api.patch(`/reports/${selectedReportId}`, body);
      } else {
        await api.post('/reports', {
          vacancy_id: vacancy.id,
          week_number: wk,
          year: yr,
          ...body,
        });
      }
      message.success('Отчёт сохранён');
      await loadBundle(vacancy.id, vals.week_period);
      onDataChanged?.();
    } catch (err) {
      if (err?.errorFields) return;
      const detail = err?.response?.data?.detail;
      message.error(typeof detail === 'string' ? detail : 'Ошибка сохранения отчёта');
    } finally {
      setSaving(false);
    }
  };

  const vacStatus = vacancy?.status?.value || null;
  const isBlockedStatus = vacStatus === 'Hold' || vacStatus === 'Отмена' || (isRecruiter && vacStatus === 'Закрыта');
  const canEditCandidatesInReport = !isBlockedStatus;
  const watchedPeriod = Form.useWatch('week_period', form);
  const selectedReportWeekObj = useMemo(() => {
    if (!watchedPeriod) return null;
    const [yr, wk] = String(watchedPeriod).split('-').map(Number);
    return yr && wk ? { week: wk, year: yr } : null;
  }, [watchedPeriod]);

  const showOfferReasonField = useMemo(() => {
    if (!isAdminOrSuper) return false;
    if ((vacancyIssues || []).some((i) => i.checkKey === 'offer_rejection_invalid')) return true;
    const cur = reports.find((r) => r.id === selectedReportId);
    return Boolean(cur?.offer_rejection_reason);
  }, [isAdminOrSuper, vacancyIssues, reports, selectedReportId]);

  const offerReasonOpts = (dicts.offer_rejection_reason || []).map((d) => ({ value: d.value, label: d.value }));
  const vacMeta = [
    vacancy?.project?.value,
    vacancy?.admin_manager?.value ? `Адм. рук.: ${vacancy.admin_manager.value}` : null,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <>
      <Modal
        open={open}
        onCancel={onClose}
        width={isMobile ? '95vw' : 560}
        footer={
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, width: '100%' }}>
            <div>
              {vacancy && (
                <Button icon={<EditOutlined />} onClick={() => onOpenVacancy?.(vacancy.id)}>
                  Вакансия
                </Button>
              )}
            </div>
            <Space size={8}>
              <Button onClick={onClose}>Закрыть</Button>
              <Button
                type="primary"
                loading={saving}
                disabled={isBlockedStatus || loading}
                onClick={handleSave}
              >
                Сохранить
              </Button>
            </Space>
          </div>
        }
        title={
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, paddingRight: 24 }}>
            <span>{selectedReportId ? 'Редактировать отчёт' : 'Добавить отчёт'}</span>
            {selectedReportId && (
              <Tag color="processing" style={{ margin: 0, border: 'none', fontSize: 11, fontWeight: 500, lineHeight: '20px' }}>
                Есть отчёт
              </Tag>
            )}
          </div>
        }
      >
        <Spin spinning={loading}>
          {vacancy && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12, paddingTop: 4 }}>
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
                    <span style={{ color: token.colorTextSecondary, fontWeight: 400, marginRight: 6, fontSize: 13, fontVariantNumeric: 'tabular-nums' }}>
                      #{vacancy.vacancy_id || vacancy.id}
                    </span>
                    {vacancy.position_name}
                  </div>
                  {vacStatus && (
                    <VacancyStatusTag status={vacStatus} fontSize={11} style={{ flexShrink: 0 }} />
                  )}
                </div>
                {vacMeta && (
                  <div style={{ fontSize: 12, color: token.colorTextSecondary, marginTop: 4 }}>
                    {vacMeta}
                  </div>
                )}
              </div>

              {(vacancyIssues || []).length > 0 && (
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 4,
                    padding: '8px 12px',
                    borderRadius: 8,
                    border: `1px solid ${token.colorBorderSecondary}`,
                    background: token.colorBgContainer,
                    fontSize: 12,
                  }}
                >
                  {vacancyIssues.map((iss, idx) => (
                    <div key={`${iss.checkKey}-${idx}`} style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
                      <span
                        style={{
                          width: 6,
                          height: 6,
                          borderRadius: '50%',
                          background: CATEGORY_DOT[iss.category] || '#64748b',
                          flexShrink: 0,
                          transform: 'translateY(-1px)',
                        }}
                      />
                      <span>
                        <span style={{ fontWeight: 500 }}>{iss.checkTitle}:</span>{' '}
                        <span style={{ color: token.colorTextSecondary }}>{iss.detail}</span>
                      </span>
                    </div>
                  ))}
                </div>
              )}

              {isBlockedStatus && (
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
                  Для вакансии в статусе «{vacStatus}» редактирование отчётов заблокировано.
                </div>
              )}

              <Form form={form} layout="vertical" requiredMark={false}>
                <Form.Item
                  name="week_period"
                  label={<span style={{ fontSize: 13, fontWeight: 500 }}>Период</span>}
                  rules={[{ required: true, message: 'Выберите неделю' }]}
                  style={{ marginBottom: 12 }}
                >
                  <Select
                    options={weekOptions}
                    showSearch
                    optionFilterProp="label"
                    disabled={isBlockedStatus}
                    onChange={(val) => applyPeriodToForm(val, reports)}
                  />
                </Form.Item>

                <div
                  style={{
                    padding: '12px 14px',
                    borderRadius: 8,
                    border: `1px solid ${token.colorBorderSecondary}`,
                    background: token.colorBgContainer,
                    marginBottom: 12,
                  }}
                >
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: isMobile ? '1fr' : 'repeat(2, minmax(0, 1fr))',
                      gap: '10px 14px',
                    }}
                  >
                    <Form.Item name="resumes_sent" label={<span style={{ fontSize: 13 }}>Передано заказчику</span>} style={{ marginBottom: 0 }}>
                      <InputNumber min={0} disabled={isBlockedStatus} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item name="candidates_agreed" label={<span style={{ fontSize: 13 }}>Резюме одобрено</span>} style={{ marginBottom: 0 }}>
                      <InputNumber min={0} disabled={isBlockedStatus} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item name="interviews_conducted" label={<span style={{ fontSize: 13 }}>Собеседования (факт)</span>} style={{ marginBottom: 0 }}>
                      <InputNumber min={0} disabled={isBlockedStatus} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item name="interviews_planned" label={<span style={{ fontSize: 13 }}>Собеседования (план)</span>} style={{ marginBottom: 0 }}>
                      <InputNumber min={0} disabled={isBlockedStatus} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item name="offer_made" label={<span style={{ fontSize: 13 }}>Оффер сделан</span>} style={{ marginBottom: 0 }}>
                      <InputNumber min={0} disabled={!isAdminOrSuper || isBlockedStatus} style={{ width: '100%' }} />
                    </Form.Item>
                    <Form.Item name="offer_accepted" label={<span style={{ fontSize: 13 }}>Оффер принят</span>} style={{ marginBottom: 0 }}>
                      <InputNumber min={0} disabled={!isAdminOrSuper || isBlockedStatus} style={{ width: '100%' }} />
                    </Form.Item>
                  </div>

                  {showOfferReasonField && (
                    <Form.Item
                      name="offer_rejection_reason"
                      label={<span style={{ fontSize: 13 }}>Причина отказа от оффера</span>}
                      style={{ marginTop: 10, marginBottom: 0 }}
                    >
                      <Select
                        allowClear
                        showSearch
                        optionFilterProp="label"
                        disabled={isBlockedStatus}
                        options={offerReasonOpts}
                        placeholder="Выберите причину из справочника"
                      />
                    </Form.Item>
                  )}
                </div>

                <div
                  style={{
                    padding: '10px 14px',
                    borderRadius: 8,
                    border: `1px solid ${token.colorBorderSecondary}`,
                    background: token.colorFillAlter,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <Text style={{ fontSize: 13, fontWeight: 500 }}>Финалисты</Text>
                      <span
                        style={{
                          fontSize: 12,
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
                        {events.length}
                      </span>
                    </div>
                    {canEditCandidatesInReport && (
                      <Button
                        size="small"
                        icon={<PlusOutlined style={{ fontSize: 12 }} />}
                        style={{ fontSize: 13, fontWeight: 500, height: 28, padding: '0 10px' }}
                        onClick={() => setCandModal({ open: true, initialEvent: null })}
                      >
                        Добавить кандидата
                      </Button>
                    )}
                  </div>

                  {events.length > 0 && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 10 }}>
                      {events.map((ev) => (
                        <div
                          key={ev.id}
                          role={canEditCandidatesInReport ? 'button' : undefined}
                          tabIndex={canEditCandidatesInReport ? 0 : undefined}
                          onClick={() => canEditCandidatesInReport && setCandModal({ open: true, initialEvent: ev })}
                          onKeyDown={(e) => {
                            if (canEditCandidatesInReport && (e.key === 'Enter' || e.key === ' ')) {
                              e.preventDefault();
                              setCandModal({ open: true, initialEvent: ev });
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
                            cursor: canEditCandidatesInReport ? 'pointer' : 'default',
                          }}
                        >
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <Text ellipsis={{ tooltip: ev.candidate_name }} style={{ fontSize: 13, fontWeight: 500, display: 'block' }}>
                              {ev.candidate_name}
                            </Text>
                            {ev.offer_rejection_reason && (
                              <Text type="secondary" style={{ fontSize: 11.5 }}>
                                {ev.offer_rejection_reason}
                              </Text>
                            )}
                          </div>
                          <Space size={6} style={{ flexShrink: 0 }}>
                            <Tag color={getStageTagColor(ev.stage)} style={{ margin: 0, border: 'none', fontSize: 11, lineHeight: '19px' }}>
                              {ev.stage}
                            </Tag>
                            {canEditCandidatesInReport && <EditOutlined style={{ fontSize: 12, color: token.colorTextTertiary }} />}
                          </Space>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </Form>
            </div>
          )}
        </Spin>
      </Modal>

      <CandidateEventModal
        open={candModal.open}
        onCancel={() => setCandModal({ open: false, initialEvent: null })}
        onSaved={async () => {
          setCandModal({ open: false, initialEvent: null });
          const curPeriod = form.getFieldValue('week_period');
          if (vacancy?.id) await loadBundle(vacancy.id, curPeriod);
          onDataChanged?.();
        }}
        initialEvent={candModal.initialEvent}
        presetVacancy={vacancy}
        recruitersOptions={users}
        sourcesOptions={dicts.source || []}
        internalTransferOptions={dicts.internal_transfer || []}
        rejectionReasonsOptions={(dicts.offer_rejection_reason || []).map((d) => d.value)}
        finalistRejectionReasonsOptions={(dicts.finalist_rejection_reason || []).map((d) => d.value)}
        reportWeek={selectedReportWeekObj}
        fromReport
        currentUser={currentUser}
      />
    </>
  );
}

/* ============================================================================
 * Main Two-Pane «Контроль данных» Tab
 * ========================================================================== */
const DataQualityTab = React.memo(function DataQualityTab({ filterQueryString, isMobile, onDataChanged }) {
  const { isDarkMode } = useContext(ThemeContext);
  const { token } = theme.useToken();
  const currentUser = useMemo(() => tokenStorage.getUser(), []);
  const isRecruiter = currentUser?.role === 'recruiter';
  const isAdminOrSuper = currentUser?.role === 'admin' || currentUser?.role === 'superadmin';

  const [categoryFilter, setCategoryFilter] = useState(null); // null = all, or 'critical' | 'metrics' | 'missing'
  const [hideClean, setHideClean] = useState(true);
  const [checksCollapsed, setChecksCollapsed] = useState(false);
  const [selectedCheckKey, setSelectedCheckKey] = useState(null);
  const [search, setSearch] = useState('');
  const [sortState, setSortState] = useState({ field: null, order: null });
  const [page, setPage] = useState(1);
  const [tableContainerWidth, setTableContainerWidth] = useState(0);
  const [pageSize, setPageSize] = useState(() => {
    try {
      const saved = Number(localStorage.getItem(DQ_PAGE_SIZE_KEY));
      return [15, 30, 50].includes(saved) ? saved : 15;
    } catch {
      return 15;
    }
  });
  const [colWidths, setColWidths] = useState(() => {
    try {
      const raw = localStorage.getItem(DQ_COL_WIDTHS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {
          return { ...DEFAULT_DQ_COL_WIDTHS, ...parsed };
        }
      }
    } catch {
      // ignore storage errors
    }
    return { ...DEFAULT_DQ_COL_WIDTHS };
  });

  const tableWrapRef = useRef(null);
  const [tableWrapEl, setTableWrapEl] = useState(null);
  const bindTableWrapRef = useCallback((node) => {
    tableWrapRef.current = node;
    setTableWrapEl(node);
  }, []);
  const handleTableDragScroll = useTableDragScroll(tableWrapRef);

  useEffect(() => {
    if (!tableWrapEl) return undefined;
    const measure = () => {
      const w = Math.floor(tableWrapEl.clientWidth || 0);
      if (w > 0) setTableContainerWidth(w);
    };
    measure();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    if (ro) ro.observe(tableWrapEl);
    window.addEventListener('resize', measure, { passive: true });
    return () => {
      if (ro) ro.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [tableWrapEl]);

  const handleResizeColumn = useCallback((colKey, newWidth) => {
    const clamped = clampColWidth(newWidth, DEFAULT_DQ_COL_WIDTHS[colKey] || 140);
    setColWidths((prev) => {
      const next = { ...prev, [colKey]: clamped };
      try {
        localStorage.setItem(DQ_COL_WIDTHS_KEY, JSON.stringify(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }, []);

  // Native editors state
  const [editVacancyId, setEditVacancyId] = useState(null);
  const [editReportVacancyId, setEditReportVacancyId] = useState(null);

  // Shared reference data (loaded once on first modal/drawer open)
  const [dicts, setDicts] = useState({});
  const [users, setUsers] = useState([]);
  const [refsLoading, setRefsLoading] = useState(false);
  const refsLoadedRef = useRef(false);

  const ensureRefsLoaded = useCallback(async () => {
    if (refsLoadedRef.current) return;
    setRefsLoading(true);
    try {
      const [dictResList, usersRes] = await Promise.all([
        Promise.all(
          DICT_TYPES.map((t) => api.get(`/dictionaries/by-type/${t}`).catch(() => ({ data: [] })))
        ),
        api.get('/users?limit=1000').catch(() => ({ data: { items: [] } })),
      ]);
      const nextDicts = {};
      DICT_TYPES.forEach((t, idx) => {
        nextDicts[t] = dictResList[idx]?.data || [];
      });
      setDicts(nextDicts);
      setUsers(usersRes?.data?.items || []);
      refsLoadedRef.current = true;
    } finally {
      setRefsLoading(false);
    }
  }, []);

  const openVacancyEditor = useCallback(
    (vacId) => {
      ensureRefsLoaded();
      setEditReportVacancyId(null);
      setEditVacancyId(vacId);
    },
    [ensureRefsLoaded]
  );

  const openReportEditor = useCallback(
    (vacId) => {
      ensureRefsLoaded();
      setEditVacancyId(null);
      setEditReportVacancyId(vacId);
    },
    [ensureRefsLoaded]
  );

  const { data, isLoading, isFetching } = useQuery({
    queryKey: ['dashboard-data-quality', filterQueryString],
    queryFn: () => fetchDataQuality(filterQueryString),
    keepPreviousData: true,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const summary = data?.summary || {
    total_issues: 0,
    affected_vacancies: 0,
    checked_vacancies: 0,
    checks_with_issues: 0,
    total_checks: 24,
    by_category: { critical: 0, metrics: 0, missing: 0 },
  };

  const allChecks = useMemo(() => data?.checks || [], [data]);
  const visibleCategories = useMemo(
    () => CATEGORY_META.filter((cat) => allChecks.some((c) => c.category === cat.key)),
    [allChecks]
  );

  const leftPaneChecks = useMemo(() => {
    const filtered = allChecks.filter((chk) => {
      if (categoryFilter && chk.category !== categoryFilter) return false;
      if (hideClean && chk.count === 0) return false;
      return true;
    });
    return [...filtered].sort((a, b) => (a.count > 0 ? 0 : 1) - (b.count > 0 ? 0 : 1));
  }, [allChecks, categoryFilter, hideClean]);

  // Keep a valid check selected automatically
  useEffect(() => {
    if (leftPaneChecks.length === 0) {
      setSelectedCheckKey(null);
      return;
    }
    const stillVisible = leftPaneChecks.some((c) => c.key === selectedCheckKey);
    if (!stillVisible) {
      const firstWithIssues = leftPaneChecks.find((c) => c.count > 0) || leftPaneChecks[0];
      setSelectedCheckKey(firstWithIssues.key);
    }
  }, [leftPaneChecks, selectedCheckKey]);

  const activeCheck = useMemo(
    () => allChecks.find((c) => c.key === selectedCheckKey) || null,
    [allChecks, selectedCheckKey]
  );

  const filteredItems = useMemo(() => {
    if (!activeCheck) return [];
    const q = search.trim().toLowerCase();
    const list = activeCheck.items || [];
    if (!q) return list;
    return list.filter(
      (it) =>
        String(it.vacancy_id || '').toLowerCase().includes(q) ||
        String(it.id || '').includes(q) ||
        (it.position_name || '').toLowerCase().includes(q) ||
        (it.recruiter || '').toLowerCase().includes(q) ||
        (it.block || '').toLowerCase().includes(q) ||
        (it.status || '').toLowerCase().includes(q) ||
        (it.detail || '').toLowerCase().includes(q)
    );
  }, [activeCheck, search]);

  const getIssuesForVacancy = useCallback(
    (vacId) => {
      if (!vacId || !allChecks.length) return [];
      const out = [];
      allChecks.forEach((chk) => {
        (chk.items || []).forEach((it) => {
          if (it.id === vacId) {
            out.push({
              checkKey: chk.key,
              checkTitle: chk.title,
              category: chk.category,
              detail: it.detail,
              focus_fields: it.focus_fields || chk.focus_fields || [],
            });
          }
        });
      });
      return out;
    },
    [allChecks]
  );

  const editVacancyIssues = useMemo(
    () => getIssuesForVacancy(editVacancyId),
    [editVacancyId, getIssuesForVacancy]
  );

  const editReportIssues = useMemo(
    () => getIssuesForVacancy(editReportVacancyId),
    [editReportVacancyId, getIssuesForVacancy]
  );

  // Reset page when switching check, search, or filters
  useEffect(() => {
    setPage(1);
  }, [selectedCheckKey, search, filterQueryString]);

  // Clamp current page if items shrank after fixing rows
  useEffect(() => {
    const maxPage = Math.max(1, Math.ceil(filteredItems.length / pageSize));
    if (page > maxPage) {
      setPage(maxPage);
    }
  }, [filteredItems.length, page, pageSize]);

  const groupedChecks = useMemo(() => {
    if (categoryFilter) return [];
    const groups = [];
    CATEGORY_META.forEach((cat) => {
      const list = leftPaneChecks
        .filter((c) => c.category === cat.key)
        .sort((a, b) => (a.count > 0 ? 0 : 1) - (b.count > 0 ? 0 : 1));
      if (list.length > 0) groups.push({ ...cat, checks: list });
    });
    return groups;
  }, [leftPaneChecks, categoryFilter]);

  const isReportPrimary = activeCheck ? REPORT_PRIMARY_CHECKS.has(activeCheck.key) : false;

  const fixedColsSum = useMemo(
    () =>
      ACTIONS_COL_WIDTH +
      clampColWidth(colWidths.vacancy_id, DEFAULT_DQ_COL_WIDTHS.vacancy_id) +
      clampColWidth(colWidths.position_name, DEFAULT_DQ_COL_WIDTHS.position_name) +
      clampColWidth(colWidths.block, DEFAULT_DQ_COL_WIDTHS.block) +
      clampColWidth(colWidths.status, DEFAULT_DQ_COL_WIDTHS.status) +
      clampColWidth(colWidths.recruiter, DEFAULT_DQ_COL_WIDTHS.recruiter),
    [colWidths]
  );

  const effectiveDetailWidth = useMemo(() => {
    const minDetail = clampColWidth(colWidths.detail, DEFAULT_DQ_COL_WIDTHS.detail);
    if (tableContainerWidth > fixedColsSum + minDetail + 2) {
      return Math.floor(tableContainerWidth - fixedColsSum - 2);
    }
    return minDetail;
  }, [colWidths.detail, fixedColsSum, tableContainerWidth]);

  const tableColumns = useMemo(() => {
    const dataCols = [
      {
        title: 'Действия',
        key: 'actions',
        fixed: isMobile ? undefined : 'left',
        width: ACTIONS_COL_WIDTH,
        align: 'center',
        resizable: false,
        render: (_, rec) => {
          const canEditReport =
            isAdminOrSuper ||
            (rec.status !== 'Закрыта' && rec.status !== 'Hold' && rec.status !== 'Отмена');
          return (
            <Space size={4}>
              <Tooltip title={isRecruiter && rec.status === 'Закрыта' ? 'Дозаполнить вакансию' : 'Редактировать вакансию'}>
                <Button
                  type="text"
                  size="small"
                  icon={<EditOutlined />}
                  style={{ color: isReportPrimary && canEditReport ? token.colorTextSecondary : '#1677ff' }}
                  onClick={() => openVacancyEditor(rec.id)}
                  data-dq-action="vacancy"
                />
              </Tooltip>
              {canEditReport && (
                <Tooltip title="Редактировать отчёт и финалистов">
                  <Button
                    type="text"
                    size="small"
                    icon={<FileTextOutlined />}
                    style={{ color: isReportPrimary ? '#1677ff' : token.colorTextSecondary }}
                    onClick={() => openReportEditor(rec.id)}
                    data-dq-action="report"
                  />
                </Tooltip>
              )}
            </Space>
          );
        },
      },
      {
        title: 'ID',
        dataIndex: 'vacancy_id',
        key: 'vacancy_id',
        fixed: isMobile ? undefined : 'left',
        width: clampColWidth(colWidths.vacancy_id, DEFAULT_DQ_COL_WIDTHS.vacancy_id),
        sortOrder: sortState.field === 'vacancy_id' ? sortState.order : null,
        sorter: (a, b) => {
          const na = Number(a.vacancy_id);
          const nb = Number(b.vacancy_id);
          if (!Number.isNaN(na) && !Number.isNaN(nb)) return na - nb;
          return String(a.vacancy_id || '').localeCompare(String(b.vacancy_id || ''), 'ru');
        },
        render: (val, rec) => (
          <Button
            type="link"
            size="small"
            style={{ padding: 0, fontVariantNumeric: 'tabular-nums', fontWeight: 500, height: 'auto' }}
            onClick={() => openVacancyEditor(rec.id)}
          >
            #{val}
          </Button>
        ),
      },
      {
        title: 'Вакансия',
        dataIndex: 'position_name',
        key: 'position_name',
        width: clampColWidth(colWidths.position_name, DEFAULT_DQ_COL_WIDTHS.position_name),
        ellipsis: { showTitle: true },
        sortOrder: sortState.field === 'position_name' ? sortState.order : null,
        sorter: (a, b) => String(a.position_name || '').localeCompare(String(b.position_name || ''), 'ru'),
        render: (val) => (
          <span style={{ fontWeight: 500, color: 'var(--text-color)' }}>{val}</span>
        ),
      },
      {
        title: 'ИТ-блок',
        dataIndex: 'block',
        key: 'block',
        width: clampColWidth(colWidths.block, DEFAULT_DQ_COL_WIDTHS.block),
        ellipsis: { showTitle: true },
        sortOrder: sortState.field === 'block' ? sortState.order : null,
        sorter: (a, b) => String(a.block || '').localeCompare(String(b.block || ''), 'ru'),
        render: (val) => (
          <span style={{ color: val === '—' ? token.colorTextTertiary : 'var(--text-color)' }}>
            {val}
          </span>
        ),
      },
      {
        title: 'Статус',
        dataIndex: 'status',
        key: 'status',
        width: clampColWidth(colWidths.status, DEFAULT_DQ_COL_WIDTHS.status),
        ellipsis: true,
        sortOrder: sortState.field === 'status' ? sortState.order : null,
        sorter: (a, b) => String(a.status || '').localeCompare(String(b.status || ''), 'ru'),
        render: (val) => (
          <VacancyStatusTag status={val} fontSize={12} />
        ),
      },
      {
        title: 'Рекрутер',
        dataIndex: 'recruiter',
        key: 'recruiter',
        width: clampColWidth(colWidths.recruiter, DEFAULT_DQ_COL_WIDTHS.recruiter),
        ellipsis: { showTitle: true },
        sortOrder: sortState.field === 'recruiter' ? sortState.order : null,
        sorter: (a, b) => String(a.recruiter || '').localeCompare(String(b.recruiter || ''), 'ru'),
        render: (val) => (
          <span style={{ color: val === '—' ? token.colorTextTertiary : 'var(--text-color)' }}>
            {val}
          </span>
        ),
      },
      {
        title: 'Расхождение',
        dataIndex: 'detail',
        key: 'detail',
        width: effectiveDetailWidth,
        ellipsis: { showTitle: true },
        render: (val) => <span style={{ fontSize: 12.5, color: token.colorTextSecondary }}>{val}</span>,
      },
    ];

    return dataCols.map((col) => {
      if (col.resizable === false) return col;
      return {
        ...col,
        onHeaderCell: (c) => ({
          width: c.width,
          onResize: (w) => handleResizeColumn(col.key, w),
        }),
      };
    });
  }, [
    colWidths,
    effectiveDetailWidth,
    handleResizeColumn,
    isAdminOrSuper,
    isMobile,
    isRecruiter,
    isReportPrimary,
    openVacancyEditor,
    openReportEditor,
    sortState,
    token,
  ]);

  const totalTableWidth = useMemo(
    () => fixedColsSum + effectiveDetailWidth,
    [fixedColsSum, effectiveDetailWidth]
  );

  const handleTableChange = useCallback((_pagination, _filters, sorter) => {
    const s = Array.isArray(sorter) ? sorter[0] : sorter;
    if (s && s.order) {
      setSortState({ field: s.columnKey || s.field, order: s.order });
    } else {
      setSortState({ field: null, order: null });
    }
  }, []);

  const borderColor = 'var(--border-color)';
  const cardBg = 'var(--card-bg)';

  if (isLoading && !data) {
    return (
      <div style={{ background: cardBg, border: `1px solid ${borderColor}`, borderRadius: 10, padding: 20 }}>
        <Skeleton active paragraph={{ rows: 8 }} />
      </div>
    );
  }

  const renderCheckRow = (chk) => {
    const isSelected = chk.key === selectedCheckKey;
    const dotColor = chk.count === 0 ? '#16a34a' : CATEGORY_DOT[chk.category] || '#64748b';
    return (
      <button
        key={chk.key}
        type="button"
        className={`dq-check-item ${isSelected ? 'dq-check-item--active' : ''}`}
        onClick={() => {
          setSelectedCheckKey(chk.key);
          setSearch('');
        }}
      >
        <span style={{ display: 'flex', alignItems: 'center', gap: 9, minWidth: 0 }}>
          <span style={{ width: 6, height: 6, borderRadius: '50%', background: dotColor, flexShrink: 0 }} />
          <span
            style={{
              fontSize: 14,
              fontWeight: isSelected ? 600 : 400,
              color: isSelected ? '#1677ff' : 'var(--text-color)',
              lineHeight: 1.38,
            }}
          >
            {chk.title}
          </span>
        </span>
        <span
          style={{
            fontSize: 13.5,
            fontWeight: 600,
            fontVariantNumeric: 'tabular-nums',
            color: chk.count === 0 ? '#16a34a' : isSelected ? '#1677ff' : token.colorTextSecondary,
            flexShrink: 0,
            paddingLeft: 8,
          }}
        >
          {chk.count.toLocaleString('ru-RU')}
        </span>
      </button>
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {/* Top Panel: Clean underline category tabs + borderless readable checks list */}
      <div
        data-tour-dq="checks-panel"
        style={{
          background: cardBg,
          border: `1px solid ${borderColor}`,
          borderRadius: 10,
          overflow: 'hidden',
        }}
      >
        {/* Underline tab strip */}
        <div
          data-tour-dq="categories"
          style={{
            padding: '0 16px',
            borderBottom: checksCollapsed ? 'none' : `1px solid ${borderColor}`,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '0 20px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 20, flexWrap: 'wrap' }}>
            <button
              type="button"
              className={`dq-cat-tab ${categoryFilter === null ? 'dq-cat-tab--active' : ''}`}
              style={{ '--dq-tab-accent': '#1677ff' }}
              onClick={() => setCategoryFilter(null)}
            >
              <span>Все проверки</span>
              <span style={{ fontSize: 13.5, color: token.colorTextSecondary }}>
                {summary.total_issues.toLocaleString('ru-RU')}
              </span>
            </button>

            {visibleCategories.map((cat) => {
              const cnt = summary.by_category?.[cat.key] ?? 0;
              const active = categoryFilter === cat.key;
              const accent = isDarkMode ? cat.accentDark : cat.accentLight;
              return (
                <button
                  key={cat.key}
                  type="button"
                  className={`dq-cat-tab ${active ? 'dq-cat-tab--active' : ''}`}
                  style={{ '--dq-tab-accent': accent }}
                  onClick={() => setCategoryFilter((prev) => (prev === cat.key ? null : cat.key))}
                >
                  <span style={{ width: 7, height: 7, borderRadius: '50%', background: cat.dot, flexShrink: 0 }} />
                  <span>{cat.label}</span>
                  <span style={{ fontSize: 13.5, fontWeight: 600, color: cnt === 0 ? '#16a34a' : accent }}>
                    {cnt.toLocaleString('ru-RU')}
                  </span>
                </button>
              );
            })}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 16, padding: '6px 0', flexWrap: 'wrap' }}>
            <span style={{ fontSize: 13.5, color: token.colorTextSecondary, fontVariantNumeric: 'tabular-nums' }}>
              Затронуто:{' '}
              <b style={{ color: 'var(--text-color)' }}>{summary.affected_vacancies.toLocaleString('ru-RU')}</b> из{' '}
              {summary.checked_vacancies.toLocaleString('ru-RU')}
            </span>
            <Checkbox
              checked={hideClean}
              onChange={(e) => setHideClean(e.target.checked)}
              style={{ fontSize: 13.5 }}
            >
              Скрыть пустые
            </Checkbox>
            <Button
              type="text"
              size="small"
              icon={checksCollapsed ? <DownOutlined /> : <UpOutlined />}
              onClick={() => setChecksCollapsed((v) => !v)}
              style={{ fontSize: 13.5, color: token.colorTextSecondary }}
            >
              {checksCollapsed ? `Проверки (${leftPaneChecks.length})` : 'Свернуть'}
            </Button>
          </div>
        </div>

        {/* Clean borderless multi-column list (full untruncated check names) */}
        {!checksCollapsed && (
          <div style={{ padding: '10px 12px' }}>
            {leftPaneChecks.length === 0 ? (
              <div style={{ padding: '12px 0', textAlign: 'center', fontSize: 13, color: token.colorTextSecondary }}>
                Расхождений не найдено
              </div>
            ) : categoryFilter ? (
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: isMobile ? '1fr' : 'repeat(auto-fill, minmax(380px, 1fr))',
                  gap: '2px 24px',
                }}
              >
                {leftPaneChecks.map(renderCheckRow)}
              </div>
            ) : (
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: isMobile
                    ? '1fr'
                    : `repeat(${Math.min(3, groupedChecks.length)}, minmax(0, 1fr))`,
                  gap: isMobile ? 12 : 0,
                }}
              >
                {groupedChecks.map((grp, gIdx) => (
                  <div
                    key={grp.key}
                    style={{
                      padding: isMobile ? '0' : `2px ${gIdx < groupedChecks.length - 1 ? 14 : 4}px 2px ${gIdx === 0 ? 4 : 14}px`,
                      borderLeft: !isMobile && gIdx > 0 ? `1px solid ${borderColor}` : 'none',
                      borderTop: isMobile && gIdx > 0 ? `1px solid ${borderColor}` : 'none',
                      paddingTop: isMobile && gIdx > 0 ? 10 : 2,
                      minWidth: 0,
                    }}
                  >
                    <div
                      style={{
                        fontSize: 12.5,
                        fontWeight: 600,
                        color: token.colorTextTertiary,
                        padding: '0 10px 6px',
                      }}
                    >
                      {grp.label}
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                      {grp.checks.map(renderCheckRow)}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Main Full-Width Native RMS Bordered Table */}
      <div
        data-tour-dq="table"
        style={{
          width: '100%',
          background: cardBg,
          border: `1px solid ${borderColor}`,
          borderRadius: 10,
          overflow: 'hidden',
        }}
      >
        {activeCheck ? (
          <>
            <div
              style={{
                padding: '12px 16px',
                borderBottom: `1px solid ${borderColor}`,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: 10,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', minWidth: 0 }}>
                <span
                  style={{
                    width: 7,
                    height: 7,
                    borderRadius: '50%',
                    background:
                      activeCheck.count === 0
                        ? '#16a34a'
                        : CATEGORY_DOT[activeCheck.category] || '#64748b',
                    flexShrink: 0,
                  }}
                />
                <span style={{ fontSize: 14.5, fontWeight: 600, color: 'var(--text-color)' }}>
                  {activeCheck.title}
                </span>
                <span style={{ fontSize: 12.5, color: token.colorTextSecondary, fontVariantNumeric: 'tabular-nums' }}>
                  ({filteredItems.length})
                </span>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                {sortState.order && (
                  <Button
                    size="small"
                    icon={<CloseOutlined />}
                    onClick={() => setSortState({ field: null, order: null })}
                  >
                    Сбросить сортировку
                  </Button>
                )}
                <Input
                  data-tour-dq="search"
                  size="small"
                  allowClear
                  prefix={<SearchOutlined style={{ color: token.colorTextTertiary }} />}
                  placeholder="Поиск по ID, вакансии, блоку, рекрутеру"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  style={{ width: isMobile ? 200 : 260 }}
                />
                {isFetching && <Spin size="small" />}
              </div>
            </div>

            <div
              ref={bindTableWrapRef}
              onMouseDown={handleTableDragScroll}
              className="rms-drag-scroll-table dq-table-wrap"
            >
              <Table
                size="small"
                bordered
                rowKey="id"
                tableLayout="fixed"
                components={TABLE_COMPONENTS}
                columns={tableColumns}
                dataSource={filteredItems}
                onChange={handleTableChange}
                scroll={{ x: totalTableWidth }}
                locale={{ emptyText: 'По этой проверке расхождений нет' }}
                pagination={{
                  current: page,
                  pageSize,
                  showSizeChanger: true,
                  pageSizeOptions: ['15', '30', '50'],
                  showTotal: (total) => `Всего: ${total}`,
                  onChange: (nextPage, nextSize) => {
                    if (nextSize && nextSize !== pageSize) {
                      setPageSize(nextSize);
                      setPage(1);
                      try {
                        localStorage.setItem(DQ_PAGE_SIZE_KEY, String(nextSize));
                      } catch {
                        // ignore storage errors
                      }
                    } else {
                      setPage(nextPage);
                    }
                  },
                  style: { paddingRight: 16, marginBottom: 12 },
                }}
              />
            </div>
          </>
        ) : (
          <div style={{ padding: '48px 16px', textAlign: 'center', color: token.colorTextSecondary, fontSize: 14 }}>
            Расхождений не найдено
          </div>
        )}
      </div>

      {/* Native «Редактирование вакансии» Drawer */}
      <NativeVacancyEditDrawer
        open={Boolean(editVacancyId)}
        vacancyDbId={editVacancyId}
        vacancyIssues={editVacancyIssues}
        dicts={dicts}
        users={users}
        refsLoading={refsLoading}
        onClose={() => setEditVacancyId(null)}
        onOpenReport={(vacId) => openReportEditor(vacId)}
        onDataChanged={onDataChanged}
        isMobile={isMobile}
      />

      {/* Native «Редактировать отчёт» Modal */}
      <NativeReportEditModal
        open={Boolean(editReportVacancyId)}
        vacancyDbId={editReportVacancyId}
        vacancyIssues={editReportIssues}
        dicts={dicts}
        users={users}
        onClose={() => setEditReportVacancyId(null)}
        onOpenVacancy={(vacId) => openVacancyEditor(vacId)}
        onDataChanged={onDataChanged}
        isMobile={isMobile}
      />
    </div>
  );
});

export default DataQualityTab;
