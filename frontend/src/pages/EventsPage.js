import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Button,
  Checkbox,
  DatePicker,
  Divider,
  Input,
  Modal,
  Progress,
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
  QuestionCircleOutlined,
  ReloadOutlined,
  SettingOutlined,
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
import EventsTour, { getTourStorageKey } from '../components/EventsTour';
import { ResizableHeaderCell, clampColWidth } from '../components/ColumnSettingsModal';

const TABLE_COMPONENTS = { header: { cell: ResizableHeaderCell } };
import useIsMobile from '../hooks/useIsMobile';
import useTableDragScroll from '../hooks/useTableDragScroll';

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

const DEFAULT_VIEW_PREFS = {
  candidates: {
    columns: {
      event_date: true,
      candidate_name: true,
      position_name: true,
      it_role_name: true,
      project_name: true,
      admin_manager_name: true,
      stage: true,
      offer_rejection_reason: true,
      owner_recruiter_name: true,
      comment: true,
    },
    widths: {},
    showSummaryCards: true,
    showWeekSubline: true,
    showCandidateMeta: true,
    showMigratedBadge: true,
    showVacancyCode: true,
    showBlockSubline: true,
    showCoRecruiter: true,
  },
  history: {
    columns: {
      created_at: true,
      action_type: true,
      vacancy_snapshot: true,
      status_name_snapshot: true,
      candidate_name_snapshot: true,
      recruiter_author: true,
      changes_parsed: true,
    },
    widths: {},
    showVacancyCode: true,
    showProjectSubline: true,
    showAuthorSubline: true,
    showDiffHeader: true,
  },
};

const mergeViewPrefs = (raw) => ({
  candidates: {
    ...DEFAULT_VIEW_PREFS.candidates,
    ...(raw?.candidates || {}),
    columns: {
      ...DEFAULT_VIEW_PREFS.candidates.columns,
      ...(raw?.candidates?.columns || {}),
    },
    widths: {
      ...(raw?.candidates?.widths || {}),
    },
  },
  history: {
    ...DEFAULT_VIEW_PREFS.history,
    ...(raw?.history || {}),
    columns: {
      ...DEFAULT_VIEW_PREFS.history.columns,
      ...(raw?.history?.columns || {}),
    },
    widths: {
      ...(raw?.history?.widths || {}),
    },
  },
});

const EventsPage = () => {
  const { token } = theme.useToken();
  const isMobile = useIsMobile();
  const [user] = useState(() => tokenStorage.getUser() || {});
  const isAdmin = user?.role === 'admin' || user?.role === 'superadmin';
  const isRecruiter = user?.role === 'recruiter';
  const prefsStorageKey = `rms_events_prefs_u_${user?.id || 'anon'}`;
  const widthsStorageKey = `rms_events_col_widths_u_${user?.id || 'anon'}`;

  const [activeTab, setActiveTab] = useState('candidates');
  const [options, setOptions] = useState({
    stages: [],
    action_types: [],
    vacancies: [],
    recruiters: [],
    it_roles: [],
    projects: [],
    admin_managers: [],
    sources: [],
    statuses: [],
    rejection_reasons: [],
    finalist_rejection_reasons: [],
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
  const [candSort, setCandSort] = useState({ field: null, order: null });
  const [candSearchInput, setCandSearchInput] = useState('');
  const [candVacCodeInput, setCandVacCodeInput] = useState('');
  const [candFilters, setCandFilters] = useState({
    search: '',
    stage: [],
    is_offer: undefined,
    it_role_id: undefined,
    project_id: undefined,
    vacancy_id: undefined,
    vacancy_code: '',
    admin_manager: undefined,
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
  const [histSort, setHistSort] = useState({ field: null, order: null });
  const [histSearchInput, setHistSearchInput] = useState('');
  const [histVacCodeInput, setHistVacCodeInput] = useState('');
  const [histFilters, setHistFilters] = useState({
    search: '',
    action_type: [],
    status_name: undefined,
    it_role_id: undefined,
    project_id: undefined,
    vacancy_id: undefined,
    vacancy_code: '',
    admin_manager: undefined,
    recruiter_id: undefined,
    dateRange: null,
  });

  // Modals & Drawers
  const [modalOpen, setModalOpen] = useState(false);
  const [editingEvent, setEditingEvent] = useState(null);
  const [historyDrawerVacancy, setHistoryDrawerVacancy] = useState(null);
  const [expandedHistRows, setExpandedHistRows] = useState({});
  const [exporting, setExporting] = useState(false);

  // Horizontal drag-to-scroll (left mouse button) for Candidates & Offers table
  const candTableWrapRef = useRef(null);
  const handleCandTableMouseDown = useTableDragScroll(candTableWrapRef);

  // Per-account UI preferences (admin / superadmin)
  const [viewPrefs, setViewPrefs] = useState(() => {
    try {
      const saved = localStorage.getItem(prefsStorageKey);
      return saved ? mergeViewPrefs(JSON.parse(saved)) : mergeViewPrefs(null);
    } catch {
      return mergeViewPrefs(null);
    }
  });
  const [prefsModalOpen, setPrefsModalOpen] = useState(false);
  const [draftPrefs, setDraftPrefs] = useState(() => mergeViewPrefs(null));
  const [prefsSaving, setPrefsSaving] = useState(false);
  const [colWidths, setColWidths] = useState(() => {
    try {
      const saved = localStorage.getItem(widthsStorageKey);
      if (saved) {
        const parsed = JSON.parse(saved);
        return {
          candidates: parsed?.candidates || {},
          history: parsed?.history || {},
        };
      }
    } catch {
      // ignore
    }
    return { candidates: {}, history: {} };
  });

  // Recruiter tour
  const [tourOpen, setTourOpen] = useState(() => {
    if (!isRecruiter || user?.is_temporary_password !== false) return false;
    try {
      return !localStorage.getItem(getTourStorageKey(user?.id));
    } catch {
      return false;
    }
  });

  // Backfill modal (admin/superadmin only)
  const [backfillOpen, setBackfillOpen] = useState(false);
  const [backfillLoading, setBackfillLoading] = useState(false);
  const [backfillPreview, setBackfillPreview] = useState(null);
  const [backfillProgress, setBackfillProgress] = useState(null);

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

  useEffect(() => {
    if (!isAdmin) return;
    api
      .get('/events/preferences')
      .then((res) => {
        if (res.data && (res.data.candidates || res.data.history)) {
          const merged = mergeViewPrefs(res.data);
          setViewPrefs(merged);
          if (merged.candidates.widths || merged.history.widths) {
            setColWidths((prev) => ({
              candidates: { ...(merged.candidates.widths || {}), ...(prev.candidates || {}) },
              history: { ...(merged.history.widths || {}), ...(prev.history || {}) },
            }));
          }
          try {
            localStorage.setItem(prefsStorageKey, JSON.stringify(merged));
          } catch {
            // ignore
          }
        }
      })
      .catch(() => {});
  }, [isAdmin, prefsStorageKey]);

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

  useEffect(() => {
    const t = setTimeout(() => {
      setCandPage(1);
      setCandFilters((prev) =>
        prev.vacancy_code === candVacCodeInput
          ? prev
          : { ...prev, vacancy_code: candVacCodeInput }
      );
    }, 250);
    return () => clearTimeout(t);
  }, [candVacCodeInput]);

  useEffect(() => {
    const t = setTimeout(() => {
      setHistPage(1);
      setHistFilters((prev) =>
        prev.vacancy_code === histVacCodeInput
          ? prev
          : { ...prev, vacancy_code: histVacCodeInput }
      );
    }, 250);
    return () => clearTimeout(t);
  }, [histVacCodeInput]);

  const buildCandParams = useCallback(
    (includePaging = true) => {
      const params = {
        search: candFilters.search || undefined,
        stage: candFilters.stage,
        is_offer: candFilters.is_offer,
        it_role_id: candFilters.it_role_id,
        project_id: candFilters.project_id,
        vacancy_id: candFilters.vacancy_id,
        vacancy_code: candFilters.vacancy_code?.trim() || undefined,
        admin_manager: candFilters.admin_manager,
        owner_recruiter_id: candFilters.owner_recruiter_id,
        rejection_reason: candFilters.rejection_reason,
        date_from: candFilters.dateRange?.[0]?.format('YYYY-MM-DD'),
        date_to: candFilters.dateRange?.[1]?.format('YYYY-MM-DD'),
        sort_by: candSort.order ? candSort.field : undefined,
        sort_order:
          candSort.order === 'ascend'
            ? 'asc'
            : candSort.order === 'descend'
              ? 'desc'
              : undefined,
      };
      if (includePaging) {
        params.skip = (candPage - 1) * candPageSize;
        params.limit = candPageSize;
      }
      return params;
    },
    [candFilters, candPage, candPageSize, candSort]
  );

  const buildHistParams = useCallback(
    (includePaging = true) => {
      const params = {
        search: histFilters.search || undefined,
        action_type: histFilters.action_type,
        status_name: histFilters.status_name,
        it_role_id: histFilters.it_role_id,
        project_id: histFilters.project_id,
        vacancy_id: histFilters.vacancy_id,
        vacancy_code: histFilters.vacancy_code?.trim() || undefined,
        admin_manager: histFilters.admin_manager,
        recruiter_id: histFilters.recruiter_id,
        date_from: histFilters.dateRange?.[0]?.format('YYYY-MM-DD'),
        date_to: histFilters.dateRange?.[1]?.format('YYYY-MM-DD'),
        sort_by: histSort.order ? histSort.field : undefined,
        sort_order:
          histSort.order === 'ascend'
            ? 'asc'
            : histSort.order === 'descend'
              ? 'desc'
              : undefined,
      };
      if (includePaging) {
        params.skip = (histPage - 1) * histPageSize;
        params.limit = histPageSize;
      }
      return params;
    },
    [histFilters, histPage, histPageSize, histSort]
  );

  const hasCandFilter =
    Boolean(candFilters.search) ||
    candFilters.stage.length > 0 ||
    candFilters.is_offer !== undefined ||
    candFilters.it_role_id !== undefined ||
    candFilters.project_id !== undefined ||
    candFilters.vacancy_id !== undefined ||
    Boolean(candFilters.vacancy_code?.trim()) ||
    candFilters.admin_manager !== undefined ||
    candFilters.owner_recruiter_id !== undefined ||
    candFilters.rejection_reason !== undefined ||
    Boolean(candFilters.dateRange);

  const hasHistFilter =
    Boolean(histFilters.search) ||
    histFilters.action_type.length > 0 ||
    histFilters.status_name !== undefined ||
    histFilters.it_role_id !== undefined ||
    histFilters.project_id !== undefined ||
    histFilters.vacancy_id !== undefined ||
    Boolean(histFilters.vacancy_code?.trim()) ||
    histFilters.admin_manager !== undefined ||
    histFilters.recruiter_id !== undefined ||
    Boolean(histFilters.dateRange);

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

  const handleResizeColumn = useCallback(
    (tabKey, colKey, newWidth) => {
      const clamped = clampColWidth(newWidth, 140);
      setColWidths((prev) => {
        const next = {
          ...prev,
          [tabKey]: { ...(prev[tabKey] || {}), [colKey]: clamped },
        };
        try {
          localStorage.setItem(widthsStorageKey, JSON.stringify(next));
        } catch {
          // ignore
        }
        return next;
      });
    },
    [widthsStorageKey]
  );

  const openPrefsModal = () => {
    setDraftPrefs(
      mergeViewPrefs({
        candidates: { ...viewPrefs.candidates, widths: { ...(colWidths.candidates || {}) } },
        history: { ...viewPrefs.history, widths: { ...(colWidths.history || {}) } },
      })
    );
    setPrefsModalOpen(true);
  };

  const handleSavePrefs = async () => {
    setPrefsSaving(true);
    const merged = mergeViewPrefs(draftPrefs);
    try {
      await api.put('/events/preferences', merged);
      setViewPrefs(merged);
      const nextWidths = {
        candidates: { ...(merged.candidates.widths || {}) },
        history: { ...(merged.history.widths || {}) },
      };
      setColWidths(nextWidths);
      try {
        localStorage.setItem(prefsStorageKey, JSON.stringify(merged));
        localStorage.setItem(widthsStorageKey, JSON.stringify(nextWidths));
      } catch {
        // ignore
      }
      setPrefsModalOpen(false);
      message.success('Настройки отображения сохранены');
    } catch (err) {
      message.error(err?.response?.data?.detail || 'Не удалось сохранить настройки');
    } finally {
      setPrefsSaving(false);
    }
  };

  const handleResetPrefs = () => {
    setDraftPrefs(mergeViewPrefs(null));
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      const isCand = activeTab === 'candidates';
      const qs = buildQueryString(isCand ? buildCandParams(false) : buildHistParams(false));
      const url = `/events/${isCand ? 'candidates' : 'history'}/export${qs ? `?${qs}` : ''}`;
      const res = await api.get(url, { responseType: 'blob', timeout: 300000 });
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
    setBackfillProgress(null);
    try {
      const res = await api.post('/events/backfill?dry_run=true', null, { timeout: 300000 });
      setBackfillPreview(res.data);
    } catch (err) {
      const detail = err?.response?.data?.detail;
      const msg =
        (typeof detail === 'string' && detail) ||
        (err?.code === 'ECONNABORTED' ? 'Превышено время ожидания предпросмотра' : 'Ошибка предпросмотра');
      message.error(msg);
      setBackfillOpen(false);
    } finally {
      setBackfillLoading(false);
    }
  };

  const applyBackfill = async () => {
    setBackfillLoading(true);
    const snapTotal = backfillPreview?.history_snapshots_to_fill || 0;
    const evTotal = backfillPreview?.candidate_events_to_create || 0;
    let totalFilled = 0;
    let totalCreated = 0;
    setBackfillProgress({
      snapshotsDone: 0,
      snapshotsTotal: snapTotal,
      eventsDone: 0,
      eventsTotal: evTotal,
    });

    try {
      const BATCH_LIMIT = 800;
      const MAX_BATCHES = 500;
      for (let step = 0; step < MAX_BATCHES; step += 1) {
        const res = await api.post(
          `/events/backfill?dry_run=false&batch_limit=${BATCH_LIMIT}`,
          null,
          { timeout: 300000 }
        );
        const d = res.data || {};
        const stepFilled = d.history_snapshots_filled || 0;
        const stepCreated = d.candidate_events_created || 0;
        totalFilled += stepFilled;
        totalCreated += stepCreated;

        const nextSnapTotal = Math.max(snapTotal, totalFilled + (d.history_snapshots_remaining || 0));
        const nextEvTotal = Math.max(evTotal, totalCreated + (d.candidate_events_remaining || 0));
        setBackfillProgress({
          snapshotsDone: totalFilled,
          snapshotsTotal: nextSnapTotal,
          eventsDone: totalCreated,
          eventsTotal: nextEvTotal,
        });

        if (!d.has_more || (stepFilled === 0 && stepCreated === 0)) {
          break;
        }
      }

      message.success(
        `Готово: снимков ${totalFilled}, кандидатов ${totalCreated}`
      );
      setBackfillOpen(false);
      setBackfillProgress(null);
      fetchCandidates();
      if (activeTab === 'history') fetchHistory();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      const baseMsg =
        (typeof detail === 'string' && detail) ||
        (err?.code === 'ECONNABORTED'
          ? 'Превышено время ожидания ответа сервера'
          : 'Ошибка переноса истории');
      const partialNote =
        totalFilled > 0 || totalCreated > 0
          ? ` (успело перенестись: снимков ${totalFilled}, кандидатов ${totalCreated} — можно нажать «Перенести» повторно для продолжения)`
          : '';
      message.error(`${baseMsg}${partialNote}`, 8);
      if (totalFilled > 0 || totalCreated > 0) {
        fetchCandidates();
        if (activeTab === 'history') fetchHistory();
      }
    } finally {
      setBackfillLoading(false);
    }
  };

  const resetCandFilters = () => {
    setCandSearchInput('');
    setCandVacCodeInput('');
    setCandPage(1);
    setCandFilters({
      search: '',
      stage: [],
      is_offer: undefined,
      it_role_id: undefined,
      project_id: undefined,
      vacancy_id: undefined,
      vacancy_code: '',
      admin_manager: undefined,
      owner_recruiter_id: undefined,
      rejection_reason: undefined,
      dateRange: null,
    });
  };

  const resetHistFilters = () => {
    setHistSearchInput('');
    setHistVacCodeInput('');
    setHistPage(1);
    setHistFilters({
      search: '',
      action_type: [],
      status_name: undefined,
      it_role_id: undefined,
      project_id: undefined,
      vacancy_id: undefined,
      vacancy_code: '',
      admin_manager: undefined,
      recruiter_id: undefined,
      dateRange: null,
    });
  };

  const openVacancyHistory = (vacId, code, positionName) => {
    if (!vacId) return;
    setHistoryDrawerVacancy({ id: vacId, vacancy_id: code, position_name: positionName });
  };

  const acceptedTileStages = ['Оффер принят', 'Подготовка документов', 'Выход', 'Закрыта'];
  const rejectedTileStages = ['Отказ от оффера', 'Отказ финалисту'];
  const isSameStages = (cur, target) =>
    cur.length === target.length && target.every((s) => cur.includes(s));

  const statTiles = [
    {
      key: 'offers',
      label: 'Офферы',
      value: candSummary.offers || 0,
      color: token.colorPrimary,
      active: candFilters.is_offer === true && candFilters.stage.length === 0,
      onClick: () => {
        setCandPage(1);
        setCandFilters((prev) => ({
          ...prev,
          is_offer: prev.is_offer === true && prev.stage.length === 0 ? undefined : true,
          stage: [],
        }));
      },
    },
    {
      key: 'accepted',
      label: 'Принято / Выход',
      value: candSummary.accepted || 0,
      color: token.colorSuccess,
      active:
        isSameStages(candFilters.stage, acceptedTileStages) &&
        candFilters.is_offer === undefined,
      onClick: () => {
        setCandPage(1);
        setCandFilters((prev) => ({
          ...prev,
          is_offer: undefined,
          stage: isSameStages(prev.stage, acceptedTileStages) ? [] : acceptedTileStages,
        }));
      },
    },
    {
      key: 'rejected',
      label: 'Отказы',
      value: candSummary.rejected || 0,
      color: token.colorError,
      active:
        isSameStages(candFilters.stage, rejectedTileStages) &&
        candFilters.is_offer === undefined,
      onClick: () => {
        setCandPage(1);
        setCandFilters((prev) => ({
          ...prev,
          is_offer: undefined,
          stage: isSameStages(prev.stage, rejectedTileStages) ? [] : rejectedTileStages,
        }));
      },
    },
  ];

  const candPrefs = isAdmin ? viewPrefs.candidates : DEFAULT_VIEW_PREFS.candidates;
  const histPrefs = isAdmin ? viewPrefs.history : DEFAULT_VIEW_PREFS.history;

  const candidateColumnsAll = [
    {
      title: 'Дата',
      dataIndex: 'event_date',
      key: 'event_date',
      width: 108,
      render: (val, r) => (
        <div>
          <div style={{ fontWeight: 500, fontSize: 13, fontVariantNumeric: 'tabular-nums' }}>
            {val ? dayjs(val).format('DD.MM.YYYY') : '—'}
          </div>
          {candPrefs.showWeekSubline && (
            <Text type="secondary" style={{ fontSize: 11, fontVariantNumeric: 'tabular-nums' }}>
              Нед. {r.week_number}, {r.year}
            </Text>
          )}
        </div>
      ),
    },
    {
      title: 'Кандидат',
      dataIndex: 'candidate_name',
      key: 'candidate_name',
      width: 200,
      render: (val, r) => {
        const metaParts = candPrefs.showCandidateMeta
          ? [r.candidate_company, r.salary_gross ? formatSalary(r.salary_gross) : null].filter(Boolean)
          : [];
        return (
          <div>
            <div style={{ fontWeight: 500, fontSize: 13 }}>{val}</div>
            {(metaParts.length > 0 || (candPrefs.showMigratedBadge && r.is_migrated)) && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginTop: 2 }}>
                {metaParts.length > 0 && (
                  <Text type="secondary" style={{ fontSize: 11, fontVariantNumeric: 'tabular-nums' }}>
                    {metaParts.join(' · ')}
                  </Text>
                )}
                {candPrefs.showMigratedBadge && r.is_migrated && (
                  <Tag style={{ margin: 0, border: 'none', fontSize: 10, lineHeight: '16px', padding: '0 5px' }}>
                    из истории
                  </Tag>
                )}
              </div>
            )}
          </div>
        );
      },
    },
    {
      title: 'Вакансия',
      dataIndex: 'position_name',
      key: 'position_name',
      width: 215,
      render: (val, r) => (
        <div style={{ fontWeight: 500, fontSize: 13 }}>
          {candPrefs.showVacancyCode && r.vacancy_code ? (
            <Text type="secondary" style={{ marginRight: 6, fontSize: 12, fontWeight: 400, fontVariantNumeric: 'tabular-nums' }}>
              #{r.vacancy_code}
            </Text>
          ) : null}
          {val}
        </div>
      ),
    },
    {
      title: 'ИТ роль',
      dataIndex: 'it_role_name',
      key: 'it_role_name',
      width: 185,
      render: (val) =>
        val ? <Text style={{ fontSize: 13 }}>{val}</Text> : <Text type="secondary">—</Text>,
    },
    {
      title: 'Проект',
      dataIndex: 'project_name',
      key: 'project_name',
      width: 170,
      render: (val, r) => {
        const mainText = val || r.block_name;
        const showBlock =
          candPrefs.showBlockSubline !== false &&
          Boolean(val && r.block_name) &&
          r.block_name.trim().toLowerCase() !== val.trim().toLowerCase();
        if (!mainText) return <Text type="secondary">—</Text>;
        return (
          <div>
            <div style={{ fontSize: 13 }}>{mainText}</div>
            {showBlock && (
              <Text type="secondary" style={{ fontSize: 11 }}>
                {r.block_name}
              </Text>
            )}
          </div>
        );
      },
    },
    {
      title: 'Адм. руководитель',
      dataIndex: 'admin_manager_name',
      key: 'admin_manager_name',
      width: 185,
      render: (val) =>
        val ? <Text style={{ fontSize: 13 }}>{val}</Text> : <Text type="secondary">—</Text>,
    },
    {
      title: 'Этап',
      dataIndex: 'stage',
      key: 'stage',
      width: 195,
      render: (val) => (
        <Tag
          color={getStageTagColor(val)}
          style={{
            margin: 0,
            border: 'none',
            maxWidth: '100%',
            whiteSpace: 'normal',
            lineHeight: '18px',
            padding: '1px 8px',
          }}
        >
          {val}
        </Tag>
      ),
    },
    {
      title: 'Причина отказа',
      dataIndex: 'offer_rejection_reason',
      key: 'offer_rejection_reason',
      width: 195,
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
          {candPrefs.showCoRecruiter && r.co_recruiter_name && (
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
      width: 190,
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
      width: 68,
      fixed: isMobile ? undefined : 'right',
      align: 'right',
      render: (_, r) => {
        const vacOpt = (options.vacancies || []).find((v) => v.id === r.vacancy_id);
        const vacBlocked = vacOpt?.status_name === 'Hold' || vacOpt?.status_name === 'Отмена';
        // Для рекрутера единая точка входа по кандидатам — только через «Отчёт → Добавить / редактировать кандидата»
        const canEditRow = !vacBlocked && isAdmin;
        return (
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
            {canEditRow && (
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
            )}
          </Space>
        );
      },
    },
  ];

  const attachResizeAndSort = (cols, tabKey, sortState) =>
    cols.map((col) => {
      if (!col.key || col.key === 'actions') return col;
      const effectiveWidth = clampColWidth(colWidths[tabKey]?.[col.key], col.width || 140);
      const prevOnHeaderCell = col.onHeaderCell;
      return {
        ...col,
        width: effectiveWidth,
        sorter: true,
        sortDirections: ['ascend', 'descend'],
        sortOrder: sortState?.field === col.key ? sortState.order : null,
        onHeaderCell: (column) => ({
          ...(prevOnHeaderCell ? prevOnHeaderCell(column) : {}),
          width: column.width,
          onResize: (w) => handleResizeColumn(tabKey, col.key, w),
        }),
      };
    });

  const handleCandTableChange = (pagination, _filters, sorter, extra) => {
    if (extra?.action === 'sort') {
      const single = Array.isArray(sorter) ? sorter[0] : sorter;
      const nextOrder = single?.order || null;
      const nextField = nextOrder ? single?.columnKey || single?.field || null : null;
      setCandSort({ field: nextField, order: nextOrder });
      setCandPage(1);
      return;
    }
    if (pagination?.pageSize && pagination.pageSize !== candPageSize) {
      setCandPage(1);
      setCandPageSize(pagination.pageSize);
    } else if (pagination?.current) {
      setCandPage(pagination.current);
    }
  };

  const handleHistTableChange = (pagination, _filters, sorter, extra) => {
    if (extra?.action === 'sort') {
      const single = Array.isArray(sorter) ? sorter[0] : sorter;
      const nextOrder = single?.order || null;
      const nextField = nextOrder ? single?.columnKey || single?.field || null : null;
      setHistSort({ field: nextField, order: nextOrder });
      setHistPage(1);
      return;
    }
    if (pagination?.pageSize && pagination.pageSize !== histPageSize) {
      setHistPage(1);
      setHistPageSize(pagination.pageSize);
    } else if (pagination?.current) {
      setHistPage(pagination.current);
    }
  };

  const candidateColumns = attachResizeAndSort(
    candidateColumnsAll.filter(
      (col) => col.key === 'actions' || candPrefs.columns[col.key] !== false
    ),
    'candidates',
    candSort
  );
  const candScrollX = candidateColumns.reduce((sum, c) => sum + (Number(c.width) || 140), 0);

  const historyColumnsAll = [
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
          <Tag color={meta.color} icon={meta.icon} style={{ margin: 0, border: 'none' }}>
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
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ fontWeight: 500, fontSize: 13 }}>
              {histPrefs.showVacancyCode && r.vacancy_code ? (
                <Text type="secondary" style={{ marginRight: 6, fontSize: 12 }}>
                  #{r.vacancy_code}
                </Text>
              ) : null}
              {val || '—'}
            </div>
            {histPrefs.showProjectSubline && (r.it_role_name || r.project_name || r.admin_manager_name) && (
              <Text type="secondary" style={{ fontSize: 11 }}>
                {[r.it_role_name, r.project_name, r.admin_manager_name]
                  .filter(Boolean)
                  .join(' · ')}
              </Text>
            )}
          </div>
          {r.vacancy_id && (
            <Tooltip title="Открыть историю вакансии">
              <Button
                type="text"
                size="small"
                style={{ flexShrink: 0 }}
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
      width: 220,
      render: (val) =>
        val ? (
          <Tag
            color={getStageTagColor(val)}
            style={{
              margin: 0,
              border: 'none',
              maxWidth: '100%',
              whiteSpace: 'normal',
              lineHeight: '18px',
              padding: '1px 8px',
            }}
          >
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
          {histPrefs.showAuthorSubline && r.user?.full_name && (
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
      onHeaderCell: () => ({ 'data-tour-events': 'hist-changes-col' }),
      render: (parsed, row) => {
        const entries = Object.entries(parsed || {});
        if (entries.length === 0) return <Text type="secondary">—</Text>;
        const isExpanded = Boolean(expandedHistRows[row.id]);
        const visible = isExpanded ? entries : entries.slice(0, 4);
        const hidden = entries.length - visible.length;
        return (
          <div style={{ minWidth: 360 }}>
            {histPrefs.showDiffHeader && (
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
            )}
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

  const historyColumns = attachResizeAndSort(
    historyColumnsAll.filter(
      (col) => histPrefs.columns[col.key] !== false
    ),
    'history',
    histSort
  );
  const histScrollX = historyColumns.reduce((sum, c) => sum + (Number(c.width) || 140), 0);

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
        <div data-tour-events="tabs">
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
        </div>

        <Space wrap size={8}>
          {isAdmin && (
            <Tooltip title="Настройка столбцов и деталей">
              <Button icon={<SettingOutlined />} onClick={openPrefsModal}>
                Вид
              </Button>
            </Tooltip>
          )}
          {isAdmin && (
            <Button icon={<SyncOutlined />} onClick={openBackfillModal}>
              Перенос из истории
            </Button>
          )}
          <Button
            icon={<DownloadOutlined />}
            loading={exporting}
            onClick={handleExport}
            data-tour-events="export-btn"
          >
            Excel
          </Button>
          <Button
            icon={<ReloadOutlined />}
            onClick={() => (activeTab === 'candidates' ? fetchCandidates() : fetchHistory())}
          />
          {isRecruiter && (
            <Tooltip title="Обучение по разделу История и офферы">
              <Button
                icon={<QuestionCircleOutlined />}
                onClick={() => setTourOpen(true)}
                data-tour-events="tour-btn"
              />
            </Tooltip>
          )}
        </Space>
      </div>

      {activeTab === 'candidates' ? (
        <>
          {candPrefs.showSummaryCards && (
            <div
              data-tour-events="summary"
              style={{
                display: 'grid',
                gridTemplateColumns: isMobile ? 'repeat(2, minmax(0, 1fr))' : 'repeat(3, minmax(0, 1fr))',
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
                  <div style={{ fontSize: 22, fontWeight: 600, color: tile.color, lineHeight: 1.2, fontVariantNumeric: 'tabular-nums' }}>
                    {tile.value}
                  </div>
                </button>
              ))}
            </div>
          )}

          <div style={cardSurface}>
            <div
              data-tour-events="cand-filters"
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
                placeholder="ИТ роль"
                style={{ width: isMobile ? '100%' : 190 }}
                value={candFilters.it_role_id}
                onChange={(val) => {
                  setCandPage(1);
                  setCandFilters((prev) => ({ ...prev, it_role_id: val }));
                }}
                options={(options.it_roles || []).map((r) => ({ value: r.id, label: r.value }))}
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
              <Input
                allowClear
                placeholder="ID вакансии"
                value={candVacCodeInput}
                onChange={(e) => setCandVacCodeInput(e.target.value)}
                style={{ width: isMobile ? '100%' : 130 }}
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
                placeholder="Адм. руководитель"
                style={{ width: isMobile ? '100%' : 195 }}
                value={candFilters.admin_manager}
                onChange={(val) => {
                  setCandPage(1);
                  setCandFilters((prev) => ({ ...prev, admin_manager: val }));
                }}
                options={(options.admin_managers || []).map((m) => ({
                  value: m,
                  label: m,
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
                options={Array.from(
                  new Set([
                    ...(options.rejection_reasons || []),
                    ...(options.finalist_rejection_reasons || []),
                  ])
                ).map((r) => ({ value: r, label: r }))}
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

            <div
              ref={candTableWrapRef}
              data-tour-events="cand-table"
              className="rms-drag-scroll-table"
              onMouseDown={handleCandTableMouseDown}
            >
              <Table
                rowKey="id"
                size="small"
                loading={candLoading}
                dataSource={candRows}
                columns={candidateColumns}
                components={TABLE_COMPONENTS}
                scroll={{ x: candScrollX }}
                onChange={handleCandTableChange}
                pagination={{
                  current: candPage,
                  pageSize: candPageSize,
                  total: candTotal,
                  showSizeChanger: true,
                  pageSizeOptions: ['25', '50', '100'],
                  showTotal: (t) => `Всего: ${t}`,
                }}
              />
            </div>
          </div>
        </>
      ) : (
        <div style={cardSurface}>
          <div
            data-tour-events="hist-filters"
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
              placeholder="ИТ роль"
              style={{ width: isMobile ? '100%' : 190 }}
              value={histFilters.it_role_id}
              onChange={(val) => {
                setHistPage(1);
                setHistFilters((prev) => ({ ...prev, it_role_id: val }));
              }}
              options={(options.it_roles || []).map((r) => ({ value: r.id, label: r.value }))}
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
            <Input
              allowClear
              placeholder="ID вакансии"
              value={histVacCodeInput}
              onChange={(e) => setHistVacCodeInput(e.target.value)}
              style={{ width: isMobile ? '100%' : 130 }}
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
              placeholder="Адм. руководитель"
              style={{ width: isMobile ? '100%' : 195 }}
              value={histFilters.admin_manager}
              onChange={(val) => {
                setHistPage(1);
                setHistFilters((prev) => ({ ...prev, admin_manager: val }));
              }}
              options={(options.admin_managers || []).map((m) => ({
                value: m,
                label: m,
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

          <div data-tour-events="hist-table">
            <Table
              rowKey="id"
              size="small"
              loading={histLoading}
              dataSource={histRows}
              columns={historyColumns}
              components={TABLE_COMPONENTS}
              scroll={{ x: histScrollX }}
              onChange={handleHistTableChange}
              pagination={{
                current: histPage,
                pageSize: histPageSize,
                total: histTotal,
                showSizeChanger: true,
                pageSizeOptions: ['25', '50', '100'],
                showTotal: (t) => `Всего: ${t}`,
              }}
            />
          </div>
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
        internalTransferOptions={options.internal_transfers || []}
        rejectionReasonsOptions={options.rejection_reasons || []}
        finalistRejectionReasonsOptions={options.finalist_rejection_reasons || []}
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
        onCancel={() => {
          if (!backfillLoading) {
            setBackfillOpen(false);
            setBackfillProgress(null);
          }
        }}
        closable={!backfillLoading}
        maskClosable={!backfillLoading}
        onOk={applyBackfill}
        okText="Перенести"
        cancelText="Отмена"
        confirmLoading={backfillLoading}
        cancelButtonProps={{ disabled: backfillLoading }}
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

            {(backfillPreview.candidate_events_to_create || 0) >
              (backfillPreview.preview_candidates?.length || 0) && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                Показаны первые {backfillPreview.preview_candidates.length} из{' '}
                {backfillPreview.candidate_events_to_create} кандидатов — при переносе будут
                восстановлены все.
              </Text>
            )}

            {backfillLoading && backfillProgress && (
              <div
                style={{
                  padding: '10px 12px',
                  borderRadius: 8,
                  border: `1px solid ${token.colorBorderSecondary}`,
                  background: token.colorFillAlter,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                  <Text type="secondary">Выполняется перенос...</Text>
                  <Text style={{ fontVariantNumeric: 'tabular-nums' }}>
                    Снимки: {backfillProgress.snapshotsDone} / {backfillProgress.snapshotsTotal} · Кандидаты: {backfillProgress.eventsDone} / {backfillProgress.eventsTotal}
                  </Text>
                </div>
                <Progress
                  size="small"
                  percent={(() => {
                    const tot = (backfillProgress.snapshotsTotal || 0) + (backfillProgress.eventsTotal || 0);
                    const done = (backfillProgress.snapshotsDone || 0) + (backfillProgress.eventsDone || 0);
                    return tot > 0 ? Math.min(99, Math.round((done / tot) * 100)) : 0;
                  })()}
                  status="active"
                />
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

      <Modal
        title="Настройка отображения"
        open={prefsModalOpen}
        onCancel={() => setPrefsModalOpen(false)}
        width={560}
        footer={
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <Button onClick={handleResetPrefs}>Сбросить по умолчанию</Button>
            <Space>
              <Button onClick={() => setPrefsModalOpen(false)}>Отмена</Button>
              <Button type="primary" loading={prefsSaving} onClick={handleSavePrefs}>
                Сохранить
              </Button>
            </Space>
          </div>
        }
      >
        <Tabs
          defaultActiveKey={activeTab}
          size="small"
          items={[
            {
              key: 'candidates',
              label: 'Финалисты и офферы',
              children: (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <div>
                    <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
                      Столбцы
                    </Text>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 6 }}>
                      {[
                        ['event_date', 'Дата'],
                        ['candidate_name', 'Кандидат'],
                        ['position_name', 'Вакансия'],
                        ['it_role_name', 'ИТ роль'],
                        ['project_name', 'Проект'],
                        ['admin_manager_name', 'Адм. руководитель'],
                        ['stage', 'Этап'],
                        ['offer_rejection_reason', 'Причина отказа'],
                        ['owner_recruiter_name', 'Ответственный'],
                        ['comment', 'Комментарий'],
                      ].map(([k, label]) => (
                        <Checkbox
                          key={k}
                          checked={draftPrefs.candidates.columns[k] !== false}
                          onChange={(e) =>
                            setDraftPrefs((prev) => ({
                              ...prev,
                              candidates: {
                                ...prev.candidates,
                                columns: { ...prev.candidates.columns, [k]: e.target.checked },
                              },
                            }))
                          }
                        >
                          {label}
                        </Checkbox>
                      ))}
                    </div>
                  </div>
                  <Divider style={{ margin: '2px 0' }} />
                  <div>
                    <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
                      Дополнительные элементы
                    </Text>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                      {[
                        ['showSummaryCards', 'Карточки сводки сверху'],
                        ['showVacancyCode', 'Код вакансии (#ID)'],
                        ['showBlockSubline', 'Блок под проектом (если отличается)'],
                        ['showCandidateMeta', 'Компания и зарплата под кандидатом'],
                        ['showMigratedBadge', 'Метка «из истории» у перенесённых записей'],
                        ['showWeekSubline', 'Неделя под датой'],
                        ['showCoRecruiter', 'Дополнительный рекрутер под ответственным'],
                      ].map(([k, label]) => (
                        <Checkbox
                          key={k}
                          checked={draftPrefs.candidates[k] !== false}
                          onChange={(e) =>
                            setDraftPrefs((prev) => ({
                              ...prev,
                              candidates: { ...prev.candidates, [k]: e.target.checked },
                            }))
                          }
                        >
                          {label}
                        </Checkbox>
                      ))}
                    </div>
                  </div>
                </div>
              ),
            },
            {
              key: 'history',
              label: 'Журнал событий',
              children: (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <div>
                    <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
                      Столбцы
                    </Text>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 6 }}>
                      {[
                        ['created_at', 'Дата'],
                        ['action_type', 'Событие'],
                        ['vacancy_snapshot', 'Вакансия'],
                        ['status_name_snapshot', 'Статус (снимок)'],
                        ['candidate_name_snapshot', 'Кандидат (снимок)'],
                        ['recruiter_author', 'Рекрутер / Автор'],
                        ['changes_parsed', 'Изменения'],
                      ].map(([k, label]) => (
                        <Checkbox
                          key={k}
                          checked={draftPrefs.history.columns[k] !== false}
                          onChange={(e) =>
                            setDraftPrefs((prev) => ({
                              ...prev,
                              history: {
                                ...prev.history,
                                columns: { ...prev.history.columns, [k]: e.target.checked },
                              },
                            }))
                          }
                        >
                          {label}
                        </Checkbox>
                      ))}
                    </div>
                  </div>
                  <Divider style={{ margin: '2px 0' }} />
                  <div>
                    <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
                      Дополнительные элементы
                    </Text>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                      {[
                        ['showProjectSubline', 'ИТ роль и проект под вакансией'],
                        ['showVacancyCode', 'Код вакансии (#ID)'],
                        ['showAuthorSubline', 'Кто внёс изменение («Изм.: ...»)'],
                        ['showDiffHeader', 'Шапка таблицы «Поле / Было / Стало»'],
                      ].map(([k, label]) => (
                        <Checkbox
                          key={k}
                          checked={draftPrefs.history[k] !== false}
                          onChange={(e) =>
                            setDraftPrefs((prev) => ({
                              ...prev,
                              history: { ...prev.history, [k]: e.target.checked },
                            }))
                          }
                        >
                          {label}
                        </Checkbox>
                      ))}
                    </div>
                  </div>
                </div>
              ),
            },
          ]}
        />
      </Modal>

      <EventsTour
        user={user}
        open={tourOpen}
        activeTab={activeTab}
        onClose={() => setTourOpen(false)}
        onStepChange={(tabKey) => {
          if (tabKey === 'candidates' || tabKey === 'history') {
            setActiveTab(tabKey);
          }
        }}
      />
    </div>
  );
};

export default EventsPage;
