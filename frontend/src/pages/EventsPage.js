import React, { useCallback, useEffect, useState } from 'react';
import {
  Button,
  DatePicker,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  message,
  theme,
} from 'antd';
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  FileTextOutlined,
  HistoryOutlined,
  PlusCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  SyncOutlined,
  TeamOutlined,
  UserDeleteOutlined,
  UserSwitchOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../App';
import { tokenStorage } from '../tokenStorage';
import CandidateEventModal, { getStageTagColor } from '../components/CandidateEventModal';
import VacancyHistoryDrawer, { DiffRow } from '../components/VacancyHistoryDrawer';
import useIsMobile from '../hooks/useIsMobile';

const { Text } = Typography;
const { RangePicker } = DatePicker;

const ACTION_META = {
  CANDIDATE_EVENT: { color: 'blue', icon: <TeamOutlined />, label: 'Кандидат / оффер' },
  OFFER_REJECTION: { color: 'volcano', icon: <CloseCircleOutlined />, label: 'Отказ от оффера' },
  UPDATE: { color: 'processing', icon: <EditOutlined />, label: 'Изменение' },
  REPORT: { color: 'cyan', icon: <FileTextOutlined />, label: 'Отчёт' },
  CREATE: { color: 'success', icon: <PlusCircleOutlined />, label: 'Создание' },
  DELETE: { color: 'error', icon: <DeleteOutlined />, label: 'Удаление' },
  DELEGATE: { color: 'warning', icon: <UserSwitchOutlined />, label: 'Делегирование' },
  UNDELEGATE: { color: 'purple', icon: <UserDeleteOutlined />, label: 'Отзыв делегирования' },
};

const buildQueryString = (params) => {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '') return;
    if (Array.isArray(v)) {
      v.forEach((item) => {
        if (item !== undefined && item !== null && item !== '') {
          sp.append(k, String(item));
        }
      });
      return;
    }
    sp.append(k, String(v));
  });
  return sp.toString();
};

const formatSalary = (val) => {
  if (val === null || val === undefined || val === '') return null;
  return `${Number(val).toLocaleString('ru-RU')} ₽`;
};

const EventsPage = () => {
  const { token } = theme.useToken();
  const isMobile = useIsMobile();
  const [user] = useState(() => tokenStorage.getUser() || {});
  const isAdmin = user?.role === 'admin' || user?.role === 'superadmin';

  const [activeTab, setActiveTab] = useState('candidates');
  const [options, setOptions] = useState({
    stages: [],
    action_types: [],
    vacancies: [],
    recruiters: [],
    projects: [],
    sources: [],
    statuses: [],
    rejection_reasons: [],
  });

  // Candidates state
  const [candLoading, setCandLoading] = useState(false);
  const [candRows, setCandRows] = useState([]);
  const [candTotal, setCandTotal] = useState(0);
  const [candSummary, setCandSummary] = useState({
    total: 0,
    offers: 0,
    accepted: 0,
    rejected: 0,
    in_progress: 0,
  });
  const [candPage, setCandPage] = useState(1);
  const [candPageSize, setCandPageSize] = useState(25);
  const [candSearchInput, setCandSearchInput] = useState('');
  const [candFilters, setCandFilters] = useState({
    search: '',
    stage: [],
    project_id: undefined,
    vacancy_id: undefined,
    owner_recruiter_id: undefined,
    rejection_reason: undefined,
    dateRange: null,
  });

  // Global history state
  const [histLoading, setHistLoading] = useState(false);
  const [histRows, setHistRows] = useState([]);
  const [histTotal, setHistTotal] = useState(0);
  const [histPage, setHistPage] = useState(1);
  const [histPageSize, setHistPageSize] = useState(25);
  const [histSearchInput, setHistSearchInput] = useState('');
  const [histFilters, setHistFilters] = useState({
    search: '',
    action_type: [],
    status_name: undefined,
    project_id: undefined,
    vacancy_id: undefined,
    recruiter_id: undefined,
    dateRange: null,
  });

  // Modals & Drawers
  const [modalOpen, setModalOpen] = useState(false);
  const [editingEvent, setEditingEvent] = useState(null);
  const [historyDrawerVacancy, setHistoryDrawerVacancy] = useState(null);
  const [expandedHistRows, setExpandedHistRows] = useState({});
  const [exporting, setExporting] = useState(false);

  // Backfill modal (admin/superadmin only)
  const [backfillOpen, setBackfillOpen] = useState(false);
  const [backfillLoading, setBackfillLoading] = useState(false);
  const [backfillPreview, setBackfillPreview] = useState(null);

  const loadOptions = useCallback(async () => {
    try {
      const res = await api.get('/events/options');
      if (res.data) setOptions(res.data);
    } catch {
      // ignore initial options failure
    }
  }, []);

  useEffect(() => {
    loadOptions();
  }, [loadOptions]);

  // Debounce text searches
  useEffect(() => {
    const t = setTimeout(() => {
      setCandPage(1);
      setCandFilters((prev) =>
        prev.search === candSearchInput ? prev : { ...prev, search: candSearchInput }
      );
    }, 280);
    return () => clearTimeout(t);
  }, [candSearchInput]);

  useEffect(() => {
    const t = setTimeout(() => {
      setHistPage(1);
      setHistFilters((prev) =>
        prev.search === histSearchInput ? prev : { ...prev, search: histSearchInput }
      );
    }, 280);
    return () => clearTimeout(t);
  }, [histSearchInput]);

  const buildCandParams = useCallback(
    (includePaging = true) => {
      const params = {
        search: candFilters.search || undefined,
        stage: candFilters.stage,
        project_id: candFilters.project_id,
        vacancy_id: candFilters.vacancy_id,
        owner_recruiter_id: candFilters.owner_recruiter_id,
        rejection_reason: candFilters.rejection_reason,
        date_from: candFilters.dateRange?.[0]?.format('YYYY-MM-DD'),
        date_to: candFilters.dateRange?.[1]?.format('YYYY-MM-DD'),
      };
      if (includePaging) {
        params.skip = (candPage - 1) * candPageSize;
        params.limit = candPageSize;
      }
      return params;
    },
    [candFilters, candPage, candPageSize]
  );

  const buildHistParams = useCallback(
    (includePaging = true) => {
      const params = {
        search: histFilters.search || undefined,
        action_type: histFilters.action_type,
        status_name: histFilters.status_name,
        project_id: histFilters.project_id,
        vacancy_id: histFilters.vacancy_id,
        recruiter_id: histFilters.recruiter_id,
        date_from: histFilters.dateRange?.[0]?.format('YYYY-MM-DD'),
        date_to: histFilters.dateRange?.[1]?.format('YYYY-MM-DD'),
      };
      if (includePaging) {
        params.skip = (histPage - 1) * histPageSize;
        params.limit = histPageSize;
      }
      return params;
    },
    [histFilters, histPage, histPageSize]
  );

  const fetchCandidates = useCallback(async () => {
    setCandLoading(true);
    try {
      const qs = buildQueryString(buildCandParams(true));
      const res = await api.get(`/events/candidates${qs ? `?${qs}` : ''}`);
      setCandRows(res.data?.items || []);
      setCandTotal(res.data?.total || 0);
      setCandSummary(
        res.data?.summary || { total: 0, offers: 0, accepted: 0, rejected: 0, in_progress: 0 }
      );
    } catch (err) {
      message.error(err?.response?.data?.detail || 'Не удалось загрузить события');
    } finally {
      setCandLoading(false);
    }
  }, [buildCandParams]);

  const fetchHistory = useCallback(async () => {
    setHistLoading(true);
    try {
      const qs = buildQueryString(buildHistParams(true));
      const res = await api.get(`/events/history${qs ? `?${qs}` : ''}`);
      setHistRows(res.data?.items || []);
      setHistTotal(res.data?.total || 0);
    } catch (err) {
      message.error(err?.response?.data?.detail || 'Не удалось загрузить журнал');
    } finally {
      setHistLoading(false);
    }
  }, [buildHistParams]);

  useEffect(() => {
    if (activeTab === 'candidates') {
      fetchCandidates();
    } else {
      fetchHistory();
    }
  }, [activeTab, fetchCandidates, fetchHistory]);

  const handleDeleteEvent = async (id) => {
    try {
      await api.delete(`/events/candidates/${id}`);
      message.success('Запись удалена');
      fetchCandidates();
    } catch (err) {
      message.error(err?.response?.data?.detail || 'Ошибка удаления');
    }
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      const isCand = activeTab === 'candidates';
      const qs = buildQueryString(isCand ? buildCandParams(false) : buildHistParams(false));
      const url = `/events/${isCand ? 'candidates' : 'history'}/export${qs ? `?${qs}` : ''}`;
      const res = await api.get(url, { responseType: 'blob' });
      const blob = new Blob([res.data], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      const href = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = href;
      a.download = `${isCand ? 'rms_candidates_offers' : 'rms_history_log'}_${dayjs().format('YYYY-MM-DD')}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(href);
    } catch {
      message.error('Не удалось выгрузить Excel');
    } finally {
      setExporting(false);
    }
  };

  const openBackfillModal = async () => {
    setBackfillOpen(true);
    setBackfillLoading(true);
    setBackfillPreview(null);
    try {
      const res = await api.post('/events/backfill?dry_run=true');
      setBackfillPreview(res.data);
    } catch (err) {
      message.error(err?.response?.data?.detail || 'Ошибка предпросмотра');
      setBackfillOpen(false);
    } finally {
      setBackfillLoading(false);
    }
  };

  const applyBackfill = async () => {
    setBackfillLoading(true);
    try {
      const res = await api.post('/events/backfill?dry_run=false');
      const d = res.data || {};
      message.success(
        `Готово: снимков ${d.history_snapshots_filled || 0}, кандидатов ${d.candidate_events_created || 0}`
      );
      setBackfillOpen(false);
      fetchCandidates();
      if (activeTab === 'history') fetchHistory();
    } catch (err) {
      message.error(err?.response?.data?.detail || 'Ошибка переноса истории');
    } finally {
      setBackfillLoading(false);
    }
  };

  const resetCandFilters = () => {
    setCandSearchInput('');
    setCandPage(1);
    setCandFilters({
      search: '',
      stage: [],
      project_id: undefined,
      vacancy_id: undefined,
      owner_recruiter_id: undefined,
      rejection_reason: undefined,
      dateRange: null,
    });
  };

  const resetHistFilters = () => {
    setHistSearchInput('');
    setHistPage(1);
    setHistFilters({
      search: '',
      action_type: [],
      status_name: undefined,
      project_id: undefined,
      vacancy_id: undefined,
      recruiter_id: undefined,
      dateRange: null,
    });
  };

  const hasCandFilter =
    Boolean(candFilters.search) ||
    candFilters.stage.length > 0 ||
    candFilters.project_id !== undefined ||
    candFilters.vacancy_id !== undefined ||
    candFilters.owner_recruiter_id !== undefined ||
    candFilters.rejection_reason !== undefined ||
    Boolean(candFilters.dateRange);

  const hasHistFilter =
    Boolean(histFilters.search) ||
    histFilters.action_type.length > 0 ||
    histFilters.status_name !== undefined ||
    histFilters.project_id !== undefined ||
    histFilters.vacancy_id !== undefined ||
    histFilters.recruiter_id !== undefined ||
    Boolean(histFilters.dateRange);

  const openVacancyHistory = (vacId, code, positionName) => {
    if (!vacId) return;
    setHistoryDrawerVacancy({ id: vacId, vacancy_id: code, position_name: positionName });
  };

  const statTiles = [
    {
      key: 'all',
      label: 'Всего событий',
      value: candSummary.total || 0,
      color: token.colorText,
      active: candFilters.stage.length === 0,
      onClick: () => {
        setCandPage(1);
        setCandFilters((prev) => ({ ...prev, stage: [] }));
      },
    },
    {
      key: 'offers',
      label: 'Офферы',
      value: candSummary.offers || 0,
      color: token.colorPrimary,
      active:
        candFilters.stage.length === 1 && candFilters.stage[0] === 'Оффер',
      onClick: () => {
        setCandPage(1);
        setCandFilters((prev) => ({
          ...prev,
          stage: prev.stage.length === 1 && prev.stage[0] === 'Оффер' ? [] : ['Оффер'],
        }));
      },
    },
    {
      key: 'accepted',
      label: 'Принято / Выход',
      value: candSummary.accepted || 0,
      color: token.colorSuccess,
      active: candFilters.stage.includes('Оффер принят') && candFilters.stage.includes('Выход'),
      onClick: () => {
        const target = ['Оффер принят', 'Подготовка документов', 'Выход'];
        setCandPage(1);
        setCandFilters((prev) => ({
          ...prev,
          stage: prev.stage.length === 3 && prev.stage[0] === 'Оффер принят' ? [] : target,
        }));
      },
    },
    {
      key: 'rejected',
      label: 'Отказы',
      value: candSummary.rejected || 0,
      color: token.colorError,
      active: candFilters.stage.includes('Отказ от оффера'),
      onClick: () => {
        const target = ['Отказ от оффера', 'Отказ / снят'];
        setCandPage(1);
        setCandFilters((prev) => ({
          ...prev,
          stage: prev.stage.length === 2 && prev.stage[0] === 'Отказ от оффера' ? [] : target,
        }));
      },
    },
  ];

  const candidateColumns = [
    {
      title: 'Дата',
      dataIndex: 'event_date',
      key: 'event_date',
      width: 112,
      render: (val, r) => (
        <div>
          <div style={{ fontWeight: 500, fontSize: 13 }}>
            {val ? dayjs(val).format('DD.MM.YYYY') : '—'}
          </div>
          <Text type="secondary" style={{ fontSize: 11 }}>
            Нед. {r.week_number}, {r.year}
          </Text>
        </div>
      ),
    },
    {
      title: 'Кандидат',
      dataIndex: 'candidate_name',
      key: 'candidate_name',
      width: 210,
      render: (val, r) => (
        <div>
          <div style={{ fontWeight: 600, fontSize: 13 }}>{val}</div>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 2 }}>
            {r.candidate_company && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                {r.candidate_company}
              </Text>
            )}
            {r.salary_gross && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                {formatSalary(r.salary_gross)}
              </Text>
            )}
            {r.is_migrated && (
              <Tag style={{ margin: 0, fontSize: 10, lineHeight: '16px', padding: '0 4px' }}>
                из истории
              </Tag>
            )}
          </div>
        </div>
      ),
    },
    {
      title: 'Вакансия и проект',
      dataIndex: 'position_name',
      key: 'position_name',
      width: 230,
      render: (val, r) => (
        <div>
          <div style={{ fontWeight: 500, fontSize: 13 }}>
            {r.vacancy_code ? (
              <Text type="secondary" style={{ marginRight: 6, fontSize: 12 }}>
                #{r.vacancy_code}
              </Text>
            ) : null}
            {val}
          </div>
          {(r.project_name || r.block_name) && (
            <Text type="secondary" style={{ fontSize: 12 }}>
              {[r.project_name, r.block_name].filter(Boolean).join(' · ')}
            </Text>
          )}
        </div>
      ),
    },
    {
      title: 'Этап',
      dataIndex: 'stage',
      key: 'stage',
      width: 170,
      render: (val) => (
        <Tag color={getStageTagColor(val)} style={{ margin: 0 }}>
          {val}
        </Tag>
      ),
    },
    {
      title: 'Причина отказа',
      dataIndex: 'offer_rejection_reason',
      key: 'offer_rejection_reason',
      width: 220,
      render: (val) =>
        val ? (
          <Text style={{ fontSize: 12, color: token.colorErrorText }}>{val}</Text>
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
    {
      title: 'Ответственный',
      dataIndex: 'owner_recruiter_name',
      key: 'owner_recruiter_name',
      width: 170,
      render: (val, r) => (
        <div>
          <div style={{ fontSize: 13 }}>{val || '—'}</div>
          {r.co_recruiter_name && (
            <Text type="secondary" style={{ fontSize: 11 }}>
              Доп.: {r.co_recruiter_name}
            </Text>
          )}
        </div>
      ),
    },
    {
      title: 'Комментарий',
      dataIndex: 'comment',
      key: 'comment',
      ellipsis: { showTitle: false },
      render: (val) =>
        val ? (
          <Tooltip title={val}>
            <Text style={{ fontSize: 12 }}>{val}</Text>
          </Tooltip>
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
    {
      title: '',
      key: 'actions',
      width: 108,
      align: 'right',
      render: (_, r) => (
        <Space size={2}>
          {r.vacancy_id && (
            <Tooltip title="История вакансии">
              <Button
                type="text"
                size="small"
                icon={<HistoryOutlined />}
                onClick={() => openVacancyHistory(r.vacancy_id, r.vacancy_code, r.position_name)}
              />
            </Tooltip>
          )}
          <Tooltip title="Редактировать">
            <Button
              type="text"
              size="small"
              icon={<EditOutlined />}
              onClick={() => {
                setEditingEvent(r);
                setModalOpen(true);
              }}
            />
          </Tooltip>
          <Popconfirm
            title="Удалить запись?"
            okText="Удалить"
            cancelText="Нет"
            onConfirm={() => handleDeleteEvent(r.id)}
          >
            <Button type="text" size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const historyColumns = [
    {
      title: 'Дата',
      dataIndex: 'created_at',
      key: 'created_at',
      width: 128,
      render: (val) => (
        <Text style={{ fontSize: 12 }}>
          {val ? dayjs(val).format('DD.MM.YYYY HH:mm') : '—'}
        </Text>
      ),
    },
    {
      title: 'Событие',
      dataIndex: 'action_type',
      key: 'action_type',
      width: 175,
      render: (val) => {
        const meta = ACTION_META[val] || ACTION_META.UPDATE;
        return (
          <Tag color={meta.color} icon={meta.icon} style={{ margin: 0 }}>
            {meta.label}
          </Tag>
        );
      },
    },
    {
      title: 'Вакансия',
      dataIndex: 'vacancy_snapshot',
      key: 'vacancy_snapshot',
      width: 220,
      render: (val, r) => (
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 6 }}>
          <div>
            <div style={{ fontWeight: 500, fontSize: 13 }}>
              {r.vacancy_code ? (
                <Text type="secondary" style={{ marginRight: 6, fontSize: 12 }}>
                  #{r.vacancy_code}
                </Text>
              ) : null}
              {val || '—'}
            </div>
            {r.project_name && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                {r.project_name}
              </Text>
            )}
          </div>
          {r.vacancy_id && (
            <Tooltip title="Открыть историю вакансии">
              <Button
                type="text"
                size="small"
                icon={<HistoryOutlined />}
                onClick={() => openVacancyHistory(r.vacancy_id, r.vacancy_code, val)}
              />
            </Tooltip>
          )}
        </div>
      ),
    },
    {
      title: 'Статус (снимок)',
      dataIndex: 'status_name_snapshot',
      key: 'status_name_snapshot',
      width: 170,
      render: (val) =>
        val ? (
          <Tag color={getStageTagColor(val)} style={{ margin: 0 }}>
            {val}
          </Tag>
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
    {
      title: 'Кандидат (снимок)',
      dataIndex: 'candidate_name_snapshot',
      key: 'candidate_name_snapshot',
      width: 180,
      render: (val) => (val ? <Text strong style={{ fontSize: 12 }}>{val}</Text> : <Text type="secondary">—</Text>),
    },
    {
      title: 'Рекрутер / Автор',
      key: 'recruiter_author',
      width: 185,
      render: (_, r) => (
        <div>
          <div style={{ fontSize: 12 }}>{r.recruiter_name_snapshot || '—'}</div>
          {r.user?.full_name && (
            <Text type="secondary" style={{ fontSize: 11 }}>
              Изм.: {r.user.full_name}
            </Text>
          )}
        </div>
      ),
    },
    {
      title: 'Изменения',
      dataIndex: 'changes_parsed',
      key: 'changes_parsed',
      width: 440,
      render: (parsed, row) => {
        const entries = Object.entries(parsed || {});
        if (entries.length === 0) return <Text type="secondary">—</Text>;
        const isExpanded = Boolean(expandedHistRows[row.id]);
        const visible = isExpanded ? entries : entries.slice(0, 4);
        const hidden = entries.length - visible.length;
        return (
          <div style={{ minWidth: 360 }}>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: '135px minmax(72px, 1fr) 20px minmax(72px, 1fr)',
                gap: 8,
                paddingBottom: 3,
                borderBottom: `1px solid ${token.colorBorderSecondary}`,
                fontSize: 11,
                fontWeight: 600,
                color: token.colorTextSecondary,
              }}
            >
              <span>Поле</span>
              <span>Было</span>
              <span style={{ textAlign: 'center' }}>→</span>
              <span>Стало</span>
            </div>
            {visible.map(([field, diff]) => {
              const changeObj =
                typeof diff === 'object' && diff !== null
                  ? diff
                  : { old: '—', new: String(diff ?? '') };
              return <DiffRow key={field} fieldName={field} change={changeObj} compact />;
            })}
            {entries.length > 4 && (
              <Button
                type="link"
                size="small"
                style={{ padding: '4px 0 0', height: 'auto', fontSize: 12 }}
                onClick={() =>
                  setExpandedHistRows((prev) => ({
                    ...prev,
                    [row.id]: !prev[row.id],
                  }))
                }
              >
                {isExpanded ? 'Свернуть' : `Показать все (+${hidden})`}
              </Button>
            )}
          </div>
        );
      },
    },
  ];

  const cardSurface = {
    background: 'var(--card-bg)',
    border: '1px solid var(--border-color)',
    borderRadius: 10,
    padding: isMobile ? 12 : 16,
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div
        style={{
          ...cardSurface,
          padding: isMobile ? '10px 12px' : '10px 16px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 12,
        }}
      >
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          size="small"
          style={{ marginBottom: 0 }}
          tabBarStyle={{ margin: 0, borderBottom: 'none' }}
          items={[
            { key: 'candidates', label: 'Финалисты и офферы' },
            { key: 'history', label: 'Журнал событий' },
          ]}
        />

        <Space wrap size={8}>
          {isAdmin && (
            <Button icon={<SyncOutlined />} onClick={openBackfillModal}>
              Перенос из истории
            </Button>
          )}
          <Button icon={<DownloadOutlined />} loading={exporting} onClick={handleExport}>
            Excel
          </Button>
          <Button
            icon={<ReloadOutlined />}
            onClick={() => (activeTab === 'candidates' ? fetchCandidates() : fetchHistory())}
          />
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => {
              setEditingEvent(null);
              setModalOpen(true);
            }}
          >
            Добавить кандидата
          </Button>
        </Space>
      </div>

      {activeTab === 'candidates' ? (
        <>
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: isMobile ? 'repeat(2, minmax(0, 1fr))' : 'repeat(4, minmax(0, 1fr))',
              gap: 10,
            }}
          >
            {statTiles.map((tile) => (
              <button
                key={tile.key}
                type="button"
                onClick={tile.onClick}
                style={{
                  textAlign: 'left',
                  cursor: 'pointer',
                  background: 'var(--card-bg)',
                  border: tile.active
                    ? `1px solid ${token.colorPrimary}`
                    : '1px solid var(--border-color)',
                  borderRadius: 10,
                  padding: '12px 14px',
                  transition: 'border-color 0.15s ease',
                }}
              >
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 4 }}>
                  {tile.label}
                </div>
                <div style={{ fontSize: 22, fontWeight: 600, color: tile.color, lineHeight: 1.2 }}>
                  {tile.value}
                </div>
              </button>
            ))}
          </div>

          <div style={cardSurface}>
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: 8,
                marginBottom: 14,
                alignItems: 'center',
              }}
            >
              <Input.Search
                allowClear
                placeholder="Кандидат, вакансия, проект, причина..."
                value={candSearchInput}
                onChange={(e) => setCandSearchInput(e.target.value)}
                style={{ width: isMobile ? '100%' : 260 }}
              />
              <Select
                mode="multiple"
                allowClear
                maxTagCount="responsive"
                placeholder="Этап"
                style={{ width: isMobile ? '100%' : 210 }}
                value={candFilters.stage}
                onChange={(val) => {
                  setCandPage(1);
                  setCandFilters((prev) => ({ ...prev, stage: val || [] }));
                }}
                options={(options.stages || []).map((s) => ({ value: s, label: s }))}
              />
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="Проект"
                style={{ width: isMobile ? '100%' : 180 }}
                value={candFilters.project_id}
                onChange={(val) => {
                  setCandPage(1);
                  setCandFilters((prev) => ({ ...prev, project_id: val }));
                }}
                options={(options.projects || []).map((p) => ({ value: p.id, label: p.value }))}
              />
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="Вакансия"
                style={{ width: isMobile ? '100%' : 210 }}
                value={candFilters.vacancy_id}
                onChange={(val) => {
                  setCandPage(1);
                  setCandFilters((prev) => ({ ...prev, vacancy_id: val }));
                }}
                options={(options.vacancies || []).map((v) => ({
                  value: v.id,
                  label: `${v.vacancy_id ? `[${v.vacancy_id}] ` : ''}${v.position_name}`,
                }))}
              />
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="Рекрутер"
                style={{ width: isMobile ? '100%' : 185 }}
                value={candFilters.owner_recruiter_id}
                onChange={(val) => {
                  setCandPage(1);
                  setCandFilters((prev) => ({ ...prev, owner_recruiter_id: val }));
                }}
                options={(options.recruiters || []).map((r) => ({
                  value: r.id,
                  label: r.full_name,
                }))}
              />
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="Причина отказа"
                style={{ width: isMobile ? '100%' : 210 }}
                value={candFilters.rejection_reason}
                onChange={(val) => {
                  setCandPage(1);
                  setCandFilters((prev) => ({ ...prev, rejection_reason: val }));
                }}
                options={(options.rejection_reasons || []).map((r) => ({ value: r, label: r }))}
              />
              <RangePicker
                format="DD.MM.YYYY"
                placeholder={['С даты', 'По дату']}
                value={candFilters.dateRange}
                onChange={(val) => {
                  setCandPage(1);
                  setCandFilters((prev) => ({ ...prev, dateRange: val }));
                }}
                style={{ width: isMobile ? '100%' : 230 }}
              />
              {hasCandFilter && (
                <Button onClick={resetCandFilters}>Сбросить</Button>
              )}
            </div>

            <Table
              rowKey="id"
              size="small"
              loading={candLoading}
              dataSource={candRows}
              columns={candidateColumns}
              scroll={{ x: 1180 }}
              pagination={{
                current: candPage,
                pageSize: candPageSize,
                total: candTotal,
                showSizeChanger: true,
                pageSizeOptions: ['25', '50', '100'],
                showTotal: (t) => `Всего: ${t}`,
                onChange: (p, ps) => {
                  setCandPage(p);
                  setCandPageSize(ps);
                },
              }}
            />
          </div>
        </>
      ) : (
        <div style={cardSurface}>
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              gap: 8,
              marginBottom: 14,
              alignItems: 'center',
            }}
          >
            <Input.Search
              allowClear
              placeholder="Кандидат, вакансия, статус, изменение..."
              value={histSearchInput}
              onChange={(e) => setHistSearchInput(e.target.value)}
              style={{ width: isMobile ? '100%' : 270 }}
            />
            <Select
              mode="multiple"
              allowClear
              maxTagCount="responsive"
              placeholder="Тип события"
              style={{ width: isMobile ? '100%' : 210 }}
              value={histFilters.action_type}
              onChange={(val) => {
                setHistPage(1);
                setHistFilters((prev) => ({ ...prev, action_type: val || [] }));
              }}
              options={(options.action_types || []).map((a) => ({
                value: a.value,
                label: a.label,
              }))}
            />
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="Статус"
              style={{ width: isMobile ? '100%' : 190 }}
              value={histFilters.status_name}
              onChange={(val) => {
                setHistPage(1);
                setHistFilters((prev) => ({ ...prev, status_name: val }));
              }}
              options={(options.statuses || []).map((s) => ({ value: s, label: s }))}
            />
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="Проект"
              style={{ width: isMobile ? '100%' : 180 }}
              value={histFilters.project_id}
              onChange={(val) => {
                setHistPage(1);
                setHistFilters((prev) => ({ ...prev, project_id: val }));
              }}
              options={(options.projects || []).map((p) => ({ value: p.id, label: p.value }))}
            />
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="Вакансия"
              style={{ width: isMobile ? '100%' : 210 }}
              value={histFilters.vacancy_id}
              onChange={(val) => {
                setHistPage(1);
                setHistFilters((prev) => ({ ...prev, vacancy_id: val }));
              }}
              options={(options.vacancies || []).map((v) => ({
                value: v.id,
                label: `${v.vacancy_id ? `[${v.vacancy_id}] ` : ''}${v.position_name}`,
              }))}
            />
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="Рекрутер"
              style={{ width: isMobile ? '100%' : 185 }}
              value={histFilters.recruiter_id}
              onChange={(val) => {
                setHistPage(1);
                setHistFilters((prev) => ({ ...prev, recruiter_id: val }));
              }}
              options={(options.recruiters || []).map((r) => ({
                value: r.id,
                label: r.full_name,
              }))}
            />
            <RangePicker
              format="DD.MM.YYYY"
              placeholder={['С даты', 'По дату']}
              value={histFilters.dateRange}
              onChange={(val) => {
                setHistPage(1);
                setHistFilters((prev) => ({ ...prev, dateRange: val }));
              }}
              style={{ width: isMobile ? '100%' : 230 }}
            />
            {hasHistFilter && <Button onClick={resetHistFilters}>Сбросить</Button>}
          </div>

          <Table
            rowKey="id"
            size="small"
            loading={histLoading}
            dataSource={histRows}
            columns={historyColumns}
            scroll={{ x: 1460 }}
            pagination={{
              current: histPage,
              pageSize: histPageSize,
              total: histTotal,
              showSizeChanger: true,
              pageSizeOptions: ['25', '50', '100'],
              showTotal: (t) => `Всего: ${t}`,
              onChange: (p, ps) => {
                setHistPage(p);
                setHistPageSize(ps);
              },
            }}
          />
        </div>
      )}

      <CandidateEventModal
        open={modalOpen}
        onCancel={() => {
          setModalOpen(false);
          setEditingEvent(null);
        }}
        onSaved={() => {
          fetchCandidates();
          if (activeTab === 'history') fetchHistory();
        }}
        initialEvent={editingEvent}
        vacanciesOptions={options.vacancies || []}
        recruitersOptions={options.recruiters || []}
        sourcesOptions={options.sources || []}
        rejectionReasonsOptions={options.rejection_reasons || []}
        stagesOptions={options.stages || []}
        currentUser={user}
      />

      <VacancyHistoryDrawer
        vacancy={historyDrawerVacancy}
        open={Boolean(historyDrawerVacancy)}
        onClose={() => setHistoryDrawerVacancy(null)}
        onCandidateChanged={() => {
          fetchCandidates();
          if (activeTab === 'history') fetchHistory();
        }}
      />

      <Modal
        title="Перенос из существующей истории"
        open={backfillOpen}
        onCancel={() => setBackfillOpen(false)}
        onOk={applyBackfill}
        okText="Перенести"
        cancelText="Отмена"
        confirmLoading={backfillLoading}
        okButtonProps={{
          disabled:
            backfillLoading ||
            !backfillPreview ||
            ((backfillPreview.history_snapshots_to_fill || 0) === 0 &&
              (backfillPreview.candidate_events_to_create || 0) === 0),
        }}
        width={560}
      >
        {backfillLoading && !backfillPreview ? (
          <div style={{ padding: '20px 0', textAlign: 'center' }}>
            <Text type="secondary">Анализ истории...</Text>
          </div>
        ) : backfillPreview ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
                gap: 10,
              }}
            >
              <div
                style={{
                  padding: '10px 12px',
                  borderRadius: 8,
                  border: `1px solid ${token.colorBorderSecondary}`,
                  background: token.colorFillAlter,
                }}
              >
                <div style={{ fontSize: 12, color: token.colorTextSecondary }}>
                  Снимков истории к заполнению
                </div>
                <div style={{ fontSize: 20, fontWeight: 600 }}>
                  {backfillPreview.history_snapshots_to_fill || 0}
                </div>
              </div>
              <div
                style={{
                  padding: '10px 12px',
                  borderRadius: 8,
                  border: `1px solid ${token.colorBorderSecondary}`,
                  background: token.colorFillAlter,
                }}
              >
                <div style={{ fontSize: 12, color: token.colorTextSecondary }}>
                  Кандидатов к восстановлению
                </div>
                <div style={{ fontSize: 20, fontWeight: 600 }}>
                  {backfillPreview.candidate_events_to_create || 0}
                </div>
              </div>
            </div>

            {Array.isArray(backfillPreview.preview_candidates) &&
              backfillPreview.preview_candidates.length > 0 && (
                <div
                  style={{
                    maxHeight: 240,
                    overflowY: 'auto',
                    border: `1px solid ${token.colorBorderSecondary}`,
                    borderRadius: 8,
                    padding: 8,
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 6,
                  }}
                >
                  {backfillPreview.preview_candidates.map((item, idx) => (
                    <div
                      key={`${item.vacancy_id}-${item.candidate_name}-${idx}`}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 8,
                        fontSize: 12,
                        paddingBottom: 6,
                        borderBottom:
                          idx < backfillPreview.preview_candidates.length - 1
                            ? `1px solid ${token.colorBorderSecondary}`
                            : 'none',
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <Text strong>{item.candidate_name}</Text>
                        <Text type="secondary" style={{ marginLeft: 8 }}>
                          {item.position_name}
                        </Text>
                      </div>
                      <Tag color={getStageTagColor(item.stage)} style={{ margin: 0, flexShrink: 0 }}>
                        {item.stage}
                      </Tag>
                    </div>
                  ))}
                </div>
              )}

            {(backfillPreview.history_snapshots_to_fill || 0) === 0 &&
              (backfillPreview.candidate_events_to_create || 0) === 0 && (
                <Space size={6}>
                  <CheckCircleOutlined style={{ color: token.colorSuccess }} />
                  <Text type="secondary">Все доступные исторические записи уже перенесены.</Text>
                </Space>
              )}
          </div>
        ) : null}
      </Modal>
    </div>
  );
};

export default EventsPage;
