import React, { useContext, useEffect, useMemo, useRef, useState } from 'react';
import dayjs from 'dayjs';
import {
  Button,
  Checkbox,
  Col,
  DatePicker,
  Drawer,
  Form,
  Input,
  InputNumber,
  Row,
  Segmented,
  Select,
  Skeleton,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
  message,
  theme,
} from 'antd';
import {
  DownOutlined,
  EditOutlined,
  PlusOutlined,
  RightOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import { api, ThemeContext } from '../App';
import { tokenStorage } from '../tokenStorage';
import CandidateEventModal, { getStageTagColor } from './CandidateEventModal';

const { Text } = Typography;

const CATEGORY_DOT = {
  critical: '#dc2626',
  metrics: '#d97706',
  missing: '#64748b',
};

const DICT_TYPES = [
  'vacancy_status',
  'block',
  'source',
  'internal_transfer',
  'it_role',
  'specialist_level',
  'replacement_type',
  'employment_type',
  'offer_rejection_reason',
  'finalist_rejection_reason',
];

const VACANCY_FIELD_ORDER = [
  'status_id',
  'open_date',
  'close_date',
  'status_changed_at',
  'recruiter_id',
  'co_recruiter_id',
  'quantity',
  'block_id',
  'source_id',
  'internal_transfer_id',
  'it_role_id',
  'level_id',
  'replacement_type_id',
  'employment_type_id',
  'ex_employee_name',
  'candidate_name',
  'candidate_company',
  'salary_gross',
  'offer_rejection_reason',
  'finalist_rejection_reason',
];

const DATE_FIELDS = new Set(['open_date', 'close_date', 'status_changed_at']);

const normalizeFormVal = (key, val) => {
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

const toFormInitialValues = (v) => ({
  status_id: v.status_id ?? null,
  open_date: v.open_date ? dayjs(v.open_date) : null,
  close_date: v.close_date ? dayjs(v.close_date) : null,
  status_changed_at: v.status_changed_at ? dayjs(v.status_changed_at) : null,
  recruiter_id: v.recruiter_id ?? null,
  co_recruiter_id: v.co_recruiter_id ?? null,
  quantity: v.quantity ?? null,
  block_id: v.block_id ?? null,
  source_id: v.source_id ?? null,
  internal_transfer_id: v.internal_transfer_id ?? null,
  it_role_id: v.it_role_id ?? null,
  level_id: v.level_id ?? null,
  replacement_type_id: v.replacement_type_id ?? null,
  employment_type_id: v.employment_type_id ?? null,
  ex_employee_name: v.ex_employee_name || '',
  candidate_name: v.candidate_name || '',
  candidate_company: v.candidate_company || '',
  salary_gross: v.salary_gross ?? null,
  offer_rejection_reason: v.offer_rejection_reason || null,
  finalist_rejection_reason: v.finalist_rejection_reason || null,
});

function QuickFixDrawer({
  open,
  vacancyDbId,
  initialFocusFields,
  vacancyIssues,
  onClose,
  onDataChanged,
  isMobile,
}) {
  const { isDarkMode } = useContext(ThemeContext);
  const { token } = theme.useToken();
  const [form] = Form.useForm();
  const currentUser = useMemo(() => tokenStorage.getUser(), []);

  const [loading, setLoading] = useState(false);
  const [savingVacancy, setSavingVacancy] = useState(false);
  const [vacancy, setVacancy] = useState(null);
  const [reports, setReports] = useState([]);
  const [reportDrafts, setReportDrafts] = useState({});
  const [savingReportId, setSavingReportId] = useState(null);
  const [creatingReport, setCreatingReport] = useState(false);
  const [events, setEvents] = useState([]);

  const [dicts, setDicts] = useState({});
  const [users, setUsers] = useState([]);
  const refsLoadedRef = useRef(false);
  const initialSnapshotRef = useRef({});

  const [showAllFields, setShowAllFields] = useState(false);
  const [showReportsSection, setShowReportsSection] = useState(false);
  const [showCandidatesSection, setShowCandidatesSection] = useState(false);

  const [candModalOpen, setCandModalOpen] = useState(false);
  const [editingEvent, setEditingEvent] = useState(null);

  const allFocusFields = useMemo(() => {
    const s = new Set(initialFocusFields || []);
    (vacancyIssues || []).forEach((iss) => {
      (iss.focus_fields || []).forEach((f) => s.add(f));
    });
    return s;
  }, [initialFocusFields, vacancyIssues]);

  const focusedVacancyFields = useMemo(
    () => VACANCY_FIELD_ORDER.filter((f) => allFocusFields.has(f)),
    [allFocusFields]
  );

  const otherVacancyFields = useMemo(
    () => VACANCY_FIELD_ORDER.filter((f) => !allFocusFields.has(f)),
    [allFocusFields]
  );

  const loadReferenceData = async () => {
    if (refsLoadedRef.current) return;
    const [dictResList, usersRes] = await Promise.all([
      Promise.all(
        DICT_TYPES.map((t) =>
          api.get(`/dictionaries/by-type/${t}`).catch(() => ({ data: [] }))
        )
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
  };

  const loadVacancyBundle = async (vacId) => {
    if (!vacId) return;
    setLoading(true);
    try {
      await loadReferenceData();
      const [vacRes, repRes, evRes] = await Promise.all([
        api.get(`/vacancies/${vacId}`),
        api.get(`/reports/vacancy/${vacId}?limit=52`).catch(() => ({ data: { items: [] } })),
        api.get(`/events/candidates?vacancy_id=${vacId}&limit=100`).catch(() => ({ data: { items: [] } })),
      ]);
      const v = vacRes.data;
      setVacancy(v);
      const initVals = toFormInitialValues(v);
      initialSnapshotRef.current = Object.fromEntries(
        VACANCY_FIELD_ORDER.map((k) => [k, normalizeFormVal(k, initVals[k])])
      );
      form.setFieldsValue(initVals);

      const repItems = repRes?.data?.items || [];
      setReports(repItems);
      const drafts = {};
      repItems.forEach((r) => {
        drafts[r.id] = {
          resumes_sent: r.resumes_sent ?? 0,
          candidates_agreed: r.candidates_agreed ?? 0,
          interviews_conducted: r.interviews_conducted ?? 0,
          offer_made: r.offer_made ?? 0,
          offer_accepted: r.offer_accepted ?? 0,
          offer_rejection_reason: r.offer_rejection_reason || null,
        };
      });
      setReportDrafts(drafts);
      setEvents(evRes?.data?.items || []);
    } catch (err) {
      message.error(err?.response?.data?.detail || 'Не удалось загрузить данные вакансии');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!open || !vacancyDbId) return;
    if (vacancy?.id !== vacancyDbId) {
      setVacancy(null);
      form.resetFields();
    }
    setShowAllFields(focusedVacancyFields.length === 0);
    setShowReportsSection(allFocusFields.has('__reports__'));
    setShowCandidatesSection(allFocusFields.has('__candidates__'));
    loadVacancyBundle(vacancyDbId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, vacancyDbId]);

  const handleSaveVacancy = async () => {
    if (!vacancy) return;
    try {
      const vals = form.getFieldsValue(VACANCY_FIELD_ORDER);
      const payload = {};
      VACANCY_FIELD_ORDER.forEach((key) => {
        const nextNorm = normalizeFormVal(key, vals[key]);
        const prevNorm = initialSnapshotRef.current[key] ?? null;
        if (nextNorm !== prevNorm) {
          payload[key] = nextNorm;
        }
      });
      if (Object.keys(payload).length === 0) {
        message.info('Изменений нет');
        return;
      }
      setSavingVacancy(true);
      await api.patch(`/vacancies/${vacancy.id}`, payload);
      message.success('Вакансия обновлена');
      await loadVacancyBundle(vacancy.id);
      onDataChanged?.();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      message.error(typeof detail === 'string' ? detail : 'Ошибка сохранения вакансии');
    } finally {
      setSavingVacancy(false);
    }
  };

  const handleSaveReportRow = async (repId) => {
    const draft = reportDrafts[repId];
    if (!draft) return;
    setSavingReportId(repId);
    try {
      await api.patch(`/reports/${repId}`, {
        resumes_sent: Number(draft.resumes_sent) || 0,
        candidates_agreed: Number(draft.candidates_agreed) || 0,
        interviews_conducted: Number(draft.interviews_conducted) || 0,
        offer_made: Number(draft.offer_made) || 0,
        offer_accepted: Number(draft.offer_accepted) || 0,
        offer_rejection_reason: draft.offer_rejection_reason || null,
      });
      message.success('Отчёт обновлён');
      await loadVacancyBundle(vacancy.id);
      onDataChanged?.();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      message.error(typeof detail === 'string' ? detail : 'Ошибка сохранения отчёта');
    } finally {
      setSavingReportId(null);
    }
  };

  const handleCreateCurrentWeekReport = async () => {
    if (!vacancy) return;
    setCreatingReport(true);
    try {
      const cwRes = await api.get('/reports/current-week');
      const wk = cwRes.data?.week_number;
      const yr = cwRes.data?.year;
      await api.post('/reports', {
        vacancy_id: vacancy.id,
        week_number: wk,
        year: yr,
        resumes_sent: 0,
        candidates_agreed: 0,
        interviews_planned: 0,
        interviews_conducted: 0,
        offer_made: 0,
        offer_accepted: 0,
      });
      message.success(`Создан отчёт за неделю ${wk}/${yr}`);
      await loadVacancyBundle(vacancy.id);
      onDataChanged?.();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      message.error(typeof detail === 'string' ? detail : 'Не удалось создать отчёт');
    } finally {
      setCreatingReport(false);
    }
  };

  const updateReportDraft = (repId, field, value) => {
    setReportDrafts((prev) => ({
      ...prev,
      [repId]: {
        ...(prev[repId] || {}),
        [field]: value,
      },
    }));
  };

  const dictOptions = (type) =>
    (dicts[type] || []).map((d) => ({ value: d.id, label: d.value }));

  const dictValueOptions = (type) =>
    (dicts[type] || []).map((d) => ({ value: d.value, label: d.value }));

  const userOptions = useMemo(
    () =>
      (users || []).map((u) => ({
        value: u.id,
        label: u.is_active === false ? `${u.full_name} (неакт.)` : u.full_name,
      })),
    [users]
  );

  const renderField = (fieldKey, isFocused) => {
    const labelStyle = isFocused
      ? { color: '#1677ff', fontWeight: 600, fontSize: 12 }
      : { fontSize: 12 };
    const wrapStyle = isFocused
      ? {
          borderLeft: '2px solid #1677ff',
          paddingLeft: 10,
          marginBottom: 12,
        }
      : { marginBottom: 12 };

    const commonSelectProps = {
      allowClear: true,
      showSearch: true,
      optionFilterProp: 'label',
      size: 'small',
      style: { width: '100%' },
    };

    const meta = {
      status_id: {
        label: 'Статус вакансии',
        node: <Select {...commonSelectProps} options={dictOptions('vacancy_status')} />,
      },
      open_date: {
        label: 'Дата открытия',
        node: <DatePicker size="small" format="DD.MM.YYYY" style={{ width: '100%' }} />,
      },
      close_date: {
        label: 'Дата закрытия',
        node: <DatePicker size="small" format="DD.MM.YYYY" style={{ width: '100%' }} />,
      },
      status_changed_at: {
        label: 'Дата изменения статуса',
        node: <DatePicker size="small" format="DD.MM.YYYY" style={{ width: '100%' }} />,
      },
      recruiter_id: {
        label: 'Основной рекрутер',
        node: <Select {...commonSelectProps} options={userOptions} />,
      },
      co_recruiter_id: {
        label: 'Доп. рекрутер',
        node: <Select {...commonSelectProps} options={userOptions} />,
      },
      quantity: {
        label: 'Количество вакансий',
        node: <InputNumber size="small" min={1} style={{ width: '100%' }} />,
      },
      block_id: {
        label: 'ИТ-блок',
        node: <Select {...commonSelectProps} options={dictOptions('block')} />,
      },
      source_id: {
        label: 'Источник найма',
        node: <Select {...commonSelectProps} options={dictOptions('source')} />,
      },
      internal_transfer_id: {
        label: 'Внутренний перевод',
        node: <Select {...commonSelectProps} options={dictOptions('internal_transfer')} />,
      },
      it_role_id: {
        label: 'ИТ-роль',
        node: <Select {...commonSelectProps} options={dictOptions('it_role')} />,
      },
      level_id: {
        label: 'Уровень',
        node: <Select {...commonSelectProps} options={dictOptions('specialist_level')} />,
      },
      replacement_type_id: {
        label: 'Новая / Замена',
        node: <Select {...commonSelectProps} options={dictOptions('replacement_type')} />,
      },
      employment_type_id: {
        label: 'Вид занятости',
        node: <Select {...commonSelectProps} options={dictOptions('employment_type')} />,
      },
      ex_employee_name: {
        label: 'ФИО бывшего сотрудника',
        node: <Input size="small" allowClear />,
      },
      candidate_name: {
        label: 'ФИО кандидата',
        node: <Input size="small" allowClear />,
      },
      candidate_company: {
        label: 'Компания кандидата',
        node: <Input size="small" allowClear />,
      },
      salary_gross: {
        label: 'Зарплата (Gross), ₽',
        node: <InputNumber size="small" min={0} step={10000} style={{ width: '100%' }} />,
      },
      offer_rejection_reason: {
        label: 'Причина отказа от оффера',
        node: <Select {...commonSelectProps} options={dictValueOptions('offer_rejection_reason')} />,
      },
      finalist_rejection_reason: {
        label: 'Причина отказа финалисту',
        node: <Select {...commonSelectProps} options={dictValueOptions('finalist_rejection_reason')} />,
      },
    }[fieldKey];

    if (!meta) return null;
    return (
      <Col xs={24} sm={12} key={fieldKey}>
        <Form.Item
          name={fieldKey}
          label={<span style={labelStyle}>{meta.label}</span>}
          style={wrapStyle}
        >
          {meta.node}
        </Form.Item>
      </Col>
    );
  };

  const borderStyle = `1px solid ${token.colorBorderSecondary}`;
  const subtleBg = isDarkMode ? 'rgba(255,255,255,0.03)' : '#fafafa';

  return (
    <>
      <Drawer
        open={open}
        onClose={onClose}
        width={isMobile ? '100%' : 580}
        destroyOnClose={false}
        title={
          vacancy ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
              <span style={{ fontVariantNumeric: 'tabular-nums', color: '#8b949e', fontWeight: 500 }}>
                #{vacancy.vacancy_id || vacancy.id}
              </span>
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {vacancy.position_name}
              </span>
            </div>
          ) : (
            'Исправление данных'
          )
        }
        footer={
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <Button onClick={onClose}>Закрыть</Button>
            <Button type="primary" loading={savingVacancy} onClick={handleSaveVacancy}>
              Сохранить поля вакансии
            </Button>
          </div>
        }
      >
        {loading && !vacancy ? (
          <Skeleton active paragraph={{ rows: 8 }} />
        ) : (
          <Spin spinning={loading}>
            {(vacancyIssues || []).length > 0 && (
              <div
                style={{
                  border: borderStyle,
                  background: subtleBg,
                  borderRadius: 8,
                  padding: '10px 12px',
                  marginBottom: 16,
                }}
              >
                <div style={{ fontSize: 11, fontWeight: 600, color: '#8b949e', marginBottom: 6 }}>
                  Выявленные расхождения ({vacancyIssues.length})
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  {vacancyIssues.map((iss, idx) => (
                    <div
                      key={`${iss.checkKey}-${idx}`}
                      style={{ display: 'flex', alignItems: 'baseline', gap: 8, fontSize: 12 }}
                    >
                      <span
                        style={{
                          width: 6,
                          height: 6,
                          borderRadius: '50%',
                          background: CATEGORY_DOT[iss.category] || '#64748b',
                          flexShrink: 0,
                          marginTop: 5,
                        }}
                      />
                      <span>
                        <b style={{ fontWeight: 600 }}>{iss.checkTitle}:</b>{' '}
                        <span style={{ color: '#8b949e' }}>{iss.detail}</span>
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <Form form={form} layout="vertical" size="small">
              {focusedVacancyFields.length > 0 && (
                <Row gutter={12}>
                  {focusedVacancyFields.map((fk) => renderField(fk, true))}
                </Row>
              )}

              {otherVacancyFields.length > 0 && (
                <div style={{ marginTop: 4, marginBottom: 16 }}>
                  <Button
                    type="link"
                    size="small"
                    style={{ padding: 0, fontSize: 12 }}
                    onClick={() => setShowAllFields((v) => !v)}
                  >
                    {showAllFields
                      ? 'Скрыть остальные поля'
                      : `Показать остальные поля (${otherVacancyFields.length})`}
                  </Button>
                  {showAllFields && (
                    <Row gutter={12} style={{ marginTop: 10 }}>
                      {otherVacancyFields.map((fk) => renderField(fk, false))}
                    </Row>
                  )}
                </div>
              )}
            </Form>

            {/* Weekly Reports Section */}
            <div style={{ borderTop: borderStyle, paddingTop: 12, marginTop: 8 }}>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  cursor: 'pointer',
                  userSelect: 'none',
                  marginBottom: showReportsSection ? 10 : 0,
                }}
                onClick={() => setShowReportsSection((v) => !v)}
              >
                <Space size={6}>
                  {showReportsSection ? (
                    <DownOutlined style={{ fontSize: 10, color: '#8b949e' }} />
                  ) : (
                    <RightOutlined style={{ fontSize: 10, color: '#8b949e' }} />
                  )}
                  <Text strong style={{ fontSize: 13 }}>
                    Еженедельные отчёты ({reports.length})
                  </Text>
                </Space>
                <Button
                  size="small"
                  type="link"
                  icon={<PlusOutlined />}
                  loading={creatingReport}
                  onClick={(e) => {
                    e.stopPropagation();
                    setShowReportsSection(true);
                    handleCreateCurrentWeekReport();
                  }}
                >
                  Текущая неделя
                </Button>
              </div>

              {showReportsSection && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {reports.length === 0 ? (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      Отчётов по вакансии нет
                    </Text>
                  ) : (
                    reports.map((rep) => {
                      const d = reportDrafts[rep.id] || {};
                      return (
                        <div
                          key={rep.id}
                          style={{
                            border: borderStyle,
                            borderRadius: 8,
                            padding: '8px 10px',
                            background: subtleBg,
                          }}
                        >
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              marginBottom: 8,
                            }}
                          >
                            <Text style={{ fontSize: 12, fontWeight: 600 }}>
                              Нед. {rep.week_number} / {rep.year}
                            </Text>
                            <Button
                              size="small"
                              type="primary"
                              ghost
                              loading={savingReportId === rep.id}
                              onClick={() => handleSaveReportRow(rep.id)}
                            >
                              Сохранить отчёт
                            </Button>
                          </div>
                          <Row gutter={[8, 8]}>
                            <Col span={8}>
                              <div style={{ fontSize: 11, color: '#8b949e' }}>Передано</div>
                              <InputNumber
                                size="small"
                                min={0}
                                value={d.resumes_sent}
                                onChange={(val) => updateReportDraft(rep.id, 'resumes_sent', val)}
                                style={{ width: '100%' }}
                              />
                            </Col>
                            <Col span={8}>
                              <div style={{ fontSize: 11, color: '#8b949e' }}>Одобрено</div>
                              <InputNumber
                                size="small"
                                min={0}
                                value={d.candidates_agreed}
                                onChange={(val) => updateReportDraft(rep.id, 'candidates_agreed', val)}
                                style={{ width: '100%' }}
                              />
                            </Col>
                            <Col span={8}>
                              <div style={{ fontSize: 11, color: '#8b949e' }}>Собес. факт</div>
                              <InputNumber
                                size="small"
                                min={0}
                                value={d.interviews_conducted}
                                onChange={(val) => updateReportDraft(rep.id, 'interviews_conducted', val)}
                                style={{ width: '100%' }}
                              />
                            </Col>
                            <Col span={8}>
                              <div style={{ fontSize: 11, color: '#8b949e' }}>Оффер сделан</div>
                              <InputNumber
                                size="small"
                                min={0}
                                value={d.offer_made}
                                onChange={(val) => updateReportDraft(rep.id, 'offer_made', val)}
                                style={{ width: '100%' }}
                              />
                            </Col>
                            <Col span={8}>
                              <div style={{ fontSize: 11, color: '#8b949e' }}>Оффер принят</div>
                              <InputNumber
                                size="small"
                                min={0}
                                value={d.offer_accepted}
                                onChange={(val) => updateReportDraft(rep.id, 'offer_accepted', val)}
                                style={{ width: '100%' }}
                              />
                            </Col>
                            <Col span={24}>
                              <div style={{ fontSize: 11, color: '#8b949e' }}>Причина отказа от оффера</div>
                              <Select
                                size="small"
                                allowClear
                                showSearch
                                optionFilterProp="label"
                                value={d.offer_rejection_reason || undefined}
                                onChange={(val) =>
                                  updateReportDraft(rep.id, 'offer_rejection_reason', val ?? null)
                                }
                                options={dictValueOptions('offer_rejection_reason')}
                                style={{ width: '100%' }}
                              />
                            </Col>
                          </Row>
                        </div>
                      );
                    })
                  )}
                </div>
              )}
            </div>

            {/* Candidates / Finalists Section */}
            <div style={{ borderTop: borderStyle, paddingTop: 12, marginTop: 12 }}>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  cursor: 'pointer',
                  userSelect: 'none',
                  marginBottom: showCandidatesSection ? 10 : 0,
                }}
                onClick={() => setShowCandidatesSection((v) => !v)}
              >
                <Space size={6}>
                  {showCandidatesSection ? (
                    <DownOutlined style={{ fontSize: 10, color: '#8b949e' }} />
                  ) : (
                    <RightOutlined style={{ fontSize: 10, color: '#8b949e' }} />
                  )}
                  <Text strong style={{ fontSize: 13 }}>
                    Финалисты и офферы ({events.length})
                  </Text>
                </Space>
                <Button
                  size="small"
                  type="link"
                  icon={<PlusOutlined />}
                  onClick={(e) => {
                    e.stopPropagation();
                    setShowCandidatesSection(true);
                    setEditingEvent(null);
                    setCandModalOpen(true);
                  }}
                >
                  Добавить
                </Button>
              </div>

              {showCandidatesSection && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {events.length === 0 ? (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      Записей по кандидатам нет
                    </Text>
                  ) : (
                    events.map((ev) => (
                      <div
                        key={ev.id}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 8,
                          padding: '6px 10px',
                          border: borderStyle,
                          borderRadius: 6,
                          background: subtleBg,
                        }}
                      >
                        <div style={{ minWidth: 0 }}>
                          <div style={{ fontSize: 13, fontWeight: 500 }}>
                            {ev.candidate_name}{' '}
                            <Tag color={getStageTagColor(ev.stage)} style={{ marginLeft: 4 }}>
                              {ev.stage}
                            </Tag>
                          </div>
                          {ev.offer_rejection_reason && (
                            <div style={{ fontSize: 11, color: '#8b949e' }}>
                              Причина: {ev.offer_rejection_reason}
                            </div>
                          )}
                        </div>
                        <Button
                          size="small"
                          type="link"
                          icon={<EditOutlined />}
                          onClick={() => {
                            setEditingEvent(ev);
                            setCandModalOpen(true);
                          }}
                        >
                          Изменить
                        </Button>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          </Spin>
        )}
      </Drawer>

      <CandidateEventModal
        open={candModalOpen}
        onCancel={() => {
          setCandModalOpen(false);
          setEditingEvent(null);
        }}
        onSaved={async () => {
          setCandModalOpen(false);
          setEditingEvent(null);
          if (vacancy?.id) {
            await loadVacancyBundle(vacancy.id);
          }
          onDataChanged?.();
        }}
        initialEvent={editingEvent}
        presetVacancy={vacancy}
        recruitersOptions={users}
        sourcesOptions={dicts.source || []}
        internalTransferOptions={dicts.internal_transfer || []}
        rejectionReasonsOptions={(dicts.offer_rejection_reason || []).map((d) => d.value)}
        finalistRejectionReasonsOptions={(dicts.finalist_rejection_reason || []).map((d) => d.value)}
        currentUser={currentUser}
      />
    </>
  );
}

export default function DataQualityTab({ filterQueryString, isMobile, onDataChanged }) {
  const { isDarkMode } = useContext(ThemeContext);
  const { token } = theme.useToken();

  const [category, setCategory] = useState('all');
  const [search, setSearch] = useState('');
  const [onlyWithIssues, setOnlyWithIssues] = useState(true);
  const [expandedKeys, setExpandedKeys] = useState([]);
  const [autoExpandedOnce, setAutoExpandedOnce] = useState(false);

  const [drawerState, setDrawerState] = useState({
    open: false,
    vacancyDbId: null,
    focusFields: [],
  });

  const { data, isLoading, isFetching } = useQuery({
    queryKey: ['dashboard-data-quality', filterQueryString],
    queryFn: async () => {
      const sep = filterQueryString ? '&' : '';
      const res = await api.get(
        `/dashboards/data-quality?${filterQueryString}${sep}_t=${Date.now()}`
      );
      return res.data;
    },
    keepPreviousData: true,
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

  const normalizedSearch = search.trim().toLowerCase();

  const visibleChecks = useMemo(() => {
    const raw = data?.checks || [];
    return raw
      .filter((chk) => category === 'all' || chk.category === category)
      .map((chk) => {
        if (!normalizedSearch) return chk;
        const titleMatches =
          chk.title.toLowerCase().includes(normalizedSearch) ||
          (chk.impact || '').toLowerCase().includes(normalizedSearch);
        if (titleMatches) return chk;
        const matchedItems = (chk.items || []).filter((it) => {
          return (
            String(it.vacancy_id || '').toLowerCase().includes(normalizedSearch) ||
            String(it.id || '').includes(normalizedSearch) ||
            (it.position_name || '').toLowerCase().includes(normalizedSearch) ||
            (it.recruiter || '').toLowerCase().includes(normalizedSearch) ||
            (it.block || '').toLowerCase().includes(normalizedSearch) ||
            (it.status || '').toLowerCase().includes(normalizedSearch) ||
            (it.detail || '').toLowerCase().includes(normalizedSearch)
          );
        });
        return { ...chk, items: matchedItems, count: matchedItems.length };
      })
      .filter((chk) => (!onlyWithIssues ? true : chk.count > 0));
  }, [data, category, normalizedSearch, onlyWithIssues]);

  useEffect(() => {
    if (!autoExpandedOnce && visibleChecks.length > 0) {
      const firstWithIssues = visibleChecks.find((c) => c.count > 0);
      if (firstWithIssues) {
        setExpandedKeys([firstWithIssues.key]);
      }
      setAutoExpandedOnce(true);
    }
  }, [visibleChecks, autoExpandedOnce]);

  const toggleExpand = (key) => {
    setExpandedKeys((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    );
  };

  const activeVacancyIssues = useMemo(() => {
    if (!drawerState.vacancyDbId || !data?.checks) return [];
    const out = [];
    data.checks.forEach((chk) => {
      (chk.items || []).forEach((it) => {
        if (it.id === drawerState.vacancyDbId) {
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
  }, [drawerState.vacancyDbId, data]);

  const openQuickFix = (item, chk) => {
    setDrawerState({
      open: true,
      vacancyDbId: item.id,
      focusFields: item.focus_fields || chk.focus_fields || [],
    });
  };

  const columns = useMemo(
    () => [
      {
        title: 'ID',
        dataIndex: 'vacancy_id',
        key: 'vacancy_id',
        width: 74,
        render: (val) => (
          <span style={{ fontVariantNumeric: 'tabular-nums', color: '#8b949e', fontWeight: 500 }}>
            {val}
          </span>
        ),
      },
      {
        title: 'Вакансия',
        dataIndex: 'position_name',
        key: 'position_name',
        ellipsis: true,
        render: (val) => <span style={{ fontWeight: 500 }}>{val}</span>,
      },
      {
        title: 'Статус',
        dataIndex: 'status',
        key: 'status',
        width: 145,
        ellipsis: true,
      },
      {
        title: 'Рекрутер',
        dataIndex: 'recruiter',
        key: 'recruiter',
        width: 165,
        ellipsis: true,
      },
      {
        title: 'Деталь',
        dataIndex: 'detail',
        key: 'detail',
        render: (val) => <span style={{ color: '#8b949e', fontSize: 12 }}>{val}</span>,
      },
      {
        title: '',
        key: 'action',
        width: 96,
        align: 'right',
        render: (_, record) => (
          <Button
            type="link"
            size="small"
            style={{ padding: 0, fontSize: 12 }}
            onClick={() => openQuickFix(record, record.__chk)}
          >
            Исправить
          </Button>
        ),
      },
    ],
    []
  );

  const countPillStyle = (cat, count) => {
    if (count === 0) {
      return {
        color: '#16a34a',
        background: isDarkMode ? 'rgba(22,163,74,0.12)' : 'rgba(22,163,74,0.08)',
        borderColor: isDarkMode ? 'rgba(22,163,74,0.28)' : 'rgba(22,163,74,0.2)',
      };
    }
    if (cat === 'critical') {
      return {
        color: '#dc2626',
        background: isDarkMode ? 'rgba(220,38,38,0.14)' : 'rgba(220,38,38,0.07)',
        borderColor: isDarkMode ? 'rgba(220,38,38,0.32)' : 'rgba(220,38,38,0.22)',
      };
    }
    if (cat === 'metrics') {
      return {
        color: '#d97706',
        background: isDarkMode ? 'rgba(217,119,6,0.14)' : 'rgba(217,119,6,0.08)',
        borderColor: isDarkMode ? 'rgba(217,119,6,0.32)' : 'rgba(217,119,6,0.22)',
      };
    }
    return {
      color: token.colorTextSecondary,
      background: isDarkMode ? 'rgba(148,163,184,0.12)' : '#f1f5f9',
      borderColor: token.colorBorderSecondary,
    };
  };

  const borderColor = 'var(--border-color)';
  const cardBg = 'var(--card-bg)';
  const hoverBg = isDarkMode ? 'rgba(255,255,255,0.03)' : '#f8fafc';

  return (
    <div>
      {/* Compact control strip */}
      <div
        style={{
          background: cardBg,
          border: `1px solid ${borderColor}`,
          borderRadius: 10,
          padding: '10px 14px',
          marginBottom: 14,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 10,
        }}
      >
        <Segmented
          size="small"
          value={category}
          onChange={setCategory}
          options={[
            { value: 'all', label: `Все (${summary.total_issues})` },
            { value: 'critical', label: `Критично (${summary.by_category?.critical ?? 0})` },
            { value: 'metrics', label: `Метрики (${summary.by_category?.metrics ?? 0})` },
            { value: 'missing', label: `Пропуски (${summary.by_category?.missing ?? 0})` },
          ]}
        />

        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <Input
            size="small"
            allowClear
            prefix={<SearchOutlined style={{ color: '#8b949e' }} />}
            placeholder="Поиск по ID, вакансии, рекрутеру"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ width: isMobile ? 200 : 240 }}
          />
          <Checkbox
            checked={onlyWithIssues}
            onChange={(e) => setOnlyWithIssues(e.target.checked)}
            style={{ fontSize: 12 }}
          >
            Только с расхождениями
          </Checkbox>
          <span
            style={{
              fontSize: 12,
              color: '#8b949e',
              fontVariantNumeric: 'tabular-nums',
              whiteSpace: 'nowrap',
            }}
          >
            Вакансий: <b style={{ color: 'var(--text-color)' }}>{summary.affected_vacancies}</b> из{' '}
            {summary.checked_vacancies}
          </span>
          {isFetching && <Spin size="small" />}
        </div>
      </div>

      {/* Checks list */}
      {isLoading && !data ? (
        <div
          style={{
            background: cardBg,
            border: `1px solid ${borderColor}`,
            borderRadius: 10,
            padding: 16,
          }}
        >
          <Skeleton active paragraph={{ rows: 8 }} />
        </div>
      ) : visibleChecks.length === 0 ? (
        <div
          style={{
            background: cardBg,
            border: `1px solid ${borderColor}`,
            borderRadius: 10,
            padding: '32px 16px',
            textAlign: 'center',
            color: '#8b949e',
            fontSize: 13,
          }}
        >
          Расхождений не найдено
        </div>
      ) : (
        <div
          style={{
            background: cardBg,
            border: `1px solid ${borderColor}`,
            borderRadius: 10,
            overflow: 'hidden',
          }}
        >
          {visibleChecks.map((chk, idx) => {
            const isExpanded = expandedKeys.includes(chk.key);
            const pillStyle = countPillStyle(chk.category, chk.count);
            const rowsWithRef = isExpanded
              ? (chk.items || []).map((it) => ({ ...it, __chk: chk }))
              : [];

            return (
              <div
                key={chk.key}
                style={{
                  borderTop: idx === 0 ? 'none' : `1px solid ${borderColor}`,
                }}
              >
                <div
                  role="button"
                  tabIndex={0}
                  onClick={() => chk.count > 0 && toggleExpand(chk.key)}
                  onKeyDown={(e) => {
                    if ((e.key === 'Enter' || e.key === ' ') && chk.count > 0) {
                      e.preventDefault();
                      toggleExpand(chk.key);
                    }
                  }}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    padding: '10px 16px',
                    cursor: chk.count > 0 ? 'pointer' : 'default',
                    background: isExpanded ? hoverBg : 'transparent',
                    transition: 'background 0.12s ease',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                    <span style={{ width: 12, color: '#8b949e', fontSize: 10, flexShrink: 0 }}>
                      {chk.count > 0 ? (isExpanded ? <DownOutlined /> : <RightOutlined />) : null}
                    </span>
                    <span
                      style={{
                        width: 6,
                        height: 6,
                        borderRadius: '50%',
                        flexShrink: 0,
                        background: chk.count === 0 ? '#16a34a' : CATEGORY_DOT[chk.category] || '#64748b',
                      }}
                    />
                    <span
                      style={{
                        fontSize: 13,
                        fontWeight: 500,
                        color: 'var(--text-color)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {chk.title}
                    </span>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexShrink: 0 }}>
                    {!isMobile && (
                      <span style={{ fontSize: 12, color: '#8b949e', whiteSpace: 'nowrap' }}>
                        {chk.impact}
                      </span>
                    )}
                    <span
                      style={{
                        minWidth: 28,
                        textAlign: 'center',
                        fontSize: 12,
                        fontWeight: 600,
                        fontVariantNumeric: 'tabular-nums',
                        padding: '1px 8px',
                        borderRadius: 6,
                        border: `1px solid ${pillStyle.borderColor}`,
                        color: pillStyle.color,
                        background: pillStyle.background,
                      }}
                    >
                      {chk.count}
                    </span>
                  </div>
                </div>

                {isExpanded && chk.count > 0 && (
                  <div style={{ borderTop: `1px solid ${borderColor}`, padding: '4px 12px 10px' }}>
                    <Table
                      size="small"
                      rowKey="id"
                      columns={columns}
                      dataSource={rowsWithRef}
                      scroll={{ x: 640 }}
                      pagination={{
                        pageSize: 10,
                        size: 'small',
                        hideOnSinglePage: true,
                        showSizeChanger: false,
                      }}
                    />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <QuickFixDrawer
        open={drawerState.open}
        vacancyDbId={drawerState.vacancyDbId}
        initialFocusFields={drawerState.focusFields}
        vacancyIssues={activeVacancyIssues}
        onClose={() => setDrawerState({ open: false, vacancyDbId: null, focusFields: [] })}
        onDataChanged={onDataChanged}
        isMobile={isMobile}
      />
    </div>
  );
}
