import React, { useState, useEffect, useCallback } from 'react';
import {
  Drawer, Tag, Space, DatePicker, Spin, Input,
  Empty, Typography, Button, Tooltip, Collapse, theme, Tabs,
} from 'antd';
import {
  EditOutlined, ClockCircleOutlined, ReloadOutlined,
  RightOutlined, PlusOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import 'dayjs/locale/ru';
import { api } from '../App';
import { tokenStorage } from '../tokenStorage';
import useIsMobile from '../hooks/useIsMobile';
import CandidateEventModal, { getStageTagColor } from './CandidateEventModal';
import './VacancyHistoryDrawer.css';

dayjs.extend(isoWeek);
dayjs.locale('ru');

const { RangePicker } = DatePicker;
const { Text } = Typography;
const { Panel } = Collapse;

const ACTION_CONFIG = {
  CREATE:          { color: '#52c41a', label: 'Создание' },
  UPDATE:          { color: '#1677ff', label: 'Изменение' },
  DELETE:          { color: '#ff4d4f', label: 'Удаление' },
  DELEGATE:        { color: '#fa8c16', label: 'Делегирование' },
  UNDELEGATE:      { color: '#722ed1', label: 'Отзыв делег.' },
  REPORT:          { color: '#13c2c2', label: 'Отчёт' },
  OFFER_REJECTION: { color: '#fa541c', label: 'Отказ от оффера' },
  CANDIDATE_EVENT: { color: '#4f46e5', label: 'Кандидат / оффер' },
};
const getCfg = (t) => ACTION_CONFIG[t] || ACTION_CONFIG.UPDATE;

const formatFieldsCount = (n) => {
  if (!n) return '';
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return `${n} поле`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${n} поля`;
  return `${n} полей`;
};

const formatRecordsCount = (n) => {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return `${n} запись`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${n} записи`;
  return `${n} записей`;
};

export const DiffRow = ({ fieldName, change, isMobile, compact = false }) => {
  const { token } = theme.useToken();
  const empty = (v) => !v || v === '—';
  const gridCols = compact
    ? '135px minmax(72px, 1fr) 20px minmax(72px, 1fr)'
    : isMobile
      ? '120px minmax(0, 1fr) 24px minmax(0, 1fr)'
      : '190px minmax(0, 1fr) 32px minmax(0, 1fr)';
  const fontSize = compact ? 12 : 13;
  return (
    <div style={{
      display: 'grid',
      gridTemplateColumns: gridCols,
      gap: compact ? 8 : 12,
      alignItems: 'flex-start',
      padding: compact ? '4px 0' : '6px 0',
      borderBottom: `1px solid ${token.colorBorderSecondary}`,
      fontSize,
    }}>
      <Text type="secondary" style={{ fontSize, paddingTop: 1, wordBreak: 'break-word', color: token.colorTextSecondary }}>
        {fieldName}
      </Text>
      <div style={{ minWidth: 0, wordBreak: 'break-word', fontSize }}>
        {empty(change.old)
          ? <Text type="secondary" style={{ fontSize }}>пусто</Text>
          : <span style={{ background: token.colorErrorBg, color: token.colorError, padding: compact ? '1px 6px' : '2px 7px', borderRadius: 4, textDecoration: 'line-through', wordBreak: 'break-word', whiteSpace: 'pre-wrap', display: 'inline-block', fontSize }}>{change.old}</span>
        }
      </div>
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'flex-start', paddingTop: 1, color: token.colorTextSecondary, fontSize: compact ? 13 : 15, userSelect: 'none' }}>
        →
      </div>
      <div style={{ minWidth: 0, wordBreak: 'break-word', fontSize }}>
        {empty(change.new)
          ? <Text type="secondary" style={{ fontSize }}>очищено</Text>
          : <span style={{ background: token.colorSuccessBg, color: token.colorSuccess, padding: compact ? '1px 6px' : '2px 7px', borderRadius: 4, wordBreak: 'break-word', whiteSpace: 'pre-wrap', display: 'inline-block', fontSize }}>{change.new}</span>
        }
      </div>
    </div>
  );
};

const HistoryItem = ({ record }) => {
  const { token } = theme.useToken();
  const isMobile = useIsMobile();
  const cfg = getCfg(record.action_type);
  const entries = Object.entries(record.changes || {});
  const user = record.user;
  const userName = user?.full_name || 'Система';
  const roleLabel = user?.role_label ? ` (${user.role_label})` : '';
  const createdDate = dayjs(record.created_at);
  const timeShort = createdDate.format('HH:mm');
  const fullDateTime = `${createdDate.format('DD.MM.YYYY HH:mm')} · Неделя ${createdDate.isoWeek()}`;
  const fieldsLabel = formatFieldsCount(entries.length);
  const gridCols = isMobile ? '120px minmax(0, 1fr) 24px minmax(0, 1fr)' : '190px minmax(0, 1fr) 32px minmax(0, 1fr)';

  const statusTag = record.status_name_snapshot ? (
    <Tag
      color={getStageTagColor(record.status_name_snapshot)}
      style={{
        margin: 0,
        fontSize: 11,
        lineHeight: '18px',
        padding: '0 6px',
        border: 'none',
        flexShrink: 0,
      }}
    >
      {record.status_name_snapshot}
    </Tag>
  ) : null;

  const header = isMobile ? (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4, width: '100%', minWidth: 0 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
        <span style={{ width: 6, height: 6, borderRadius: '50%', background: cfg.color, flexShrink: 0 }} />
        <span style={{ fontSize: 13, fontWeight: 500, color: token.colorText }}>{cfg.label}</span>
        {statusTag}
        <span style={{ marginLeft: 'auto', fontSize: 12, color: token.colorTextTertiary, fontVariantNumeric: 'tabular-nums', flexShrink: 0 }}>
          {timeShort}
        </span>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', fontSize: 12, color: token.colorTextSecondary }}>
        {record.candidate_name_snapshot && (
          <span style={{ color: token.colorText, fontWeight: 500 }}>{record.candidate_name_snapshot}</span>
        )}
        <span>{userName}</span>
        {fieldsLabel && (
          <span style={{ marginLeft: 'auto', color: token.colorTextTertiary, fontVariantNumeric: 'tabular-nums' }}>
            {fieldsLabel}
          </span>
        )}
      </div>
    </div>
  ) : (
    <div style={{
      display: 'grid',
      gridTemplateColumns: '44px 148px minmax(0, 1fr) 168px 56px',
      columnGap: 12,
      alignItems: 'center',
      width: '100%',
      minWidth: 0,
      lineHeight: '20px',
    }}>
      <Tooltip title={fullDateTime}>
        <span style={{
          fontSize: 12,
          color: token.colorTextTertiary,
          fontVariantNumeric: 'tabular-nums',
          whiteSpace: 'nowrap',
        }}>
          {timeShort}
        </span>
      </Tooltip>

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
        <span style={{
          width: 6,
          height: 6,
          borderRadius: '50%',
          background: cfg.color,
          flexShrink: 0,
        }} />
        <span style={{
          fontSize: 13,
          fontWeight: 500,
          color: token.colorText,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        }}>
          {cfg.label}
        </span>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, overflow: 'hidden' }}>
        {record.candidate_name_snapshot && (
          <Tooltip title={record.candidate_name_snapshot}>
            <span style={{
              fontSize: 13,
              color: token.colorText,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
              minWidth: 0,
            }}>
              {record.candidate_name_snapshot}
            </span>
          </Tooltip>
        )}
        {statusTag}
        {!record.candidate_name_snapshot && !statusTag && (
          <span style={{ fontSize: 12, color: token.colorTextQuaternary }}>—</span>
        )}
      </div>

      <Tooltip title={roleLabel ? `${userName}${roleLabel}` : userName}>
        <span style={{
          fontSize: 12,
          color: token.colorTextSecondary,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
          display: 'block',
        }}>
          {userName}
        </span>
      </Tooltip>

      <span style={{
        fontSize: 12,
        color: token.colorTextTertiary,
        textAlign: 'right',
        fontVariantNumeric: 'tabular-nums',
        whiteSpace: 'nowrap',
        display: 'block',
      }}>
        {fieldsLabel}
      </span>
    </div>
  );

  if (entries.length === 0) {
    return (
      <div style={{
        padding: isMobile ? '8px' : '8px 8px 8px 28px',
        borderBottom: '1px solid var(--border-color)',
      }}>
        {header}
      </div>
    );
  }

  return (
    <Collapse
      ghost
      size="small"
      className="vhd-collapse"
      expandIcon={({ isActive }) => (
        <RightOutlined style={{ fontSize: 10, color: token.colorTextTertiary, transform: isActive ? 'rotate(90deg)' : 'none', transition: 'transform 0.15s ease' }} />
      )}
    >
      <Panel key="1" header={header}>
        <div style={{
          padding: '8px 12px',
          borderRadius: 6,
          background: token.colorFillAlter,
          border: `1px solid ${token.colorBorderSecondary}`,
        }}>
          <div style={{
            display: 'grid',
            gridTemplateColumns: gridCols,
            gap: 12,
            alignItems: 'center',
            paddingBottom: 6,
            marginBottom: 4,
            borderBottom: `1px solid ${token.colorBorderSecondary}`,
            fontSize: 12,
            color: token.colorTextSecondary,
            fontWeight: 500,
          }}>
            <span>Поле</span>
            <span>Было</span>
            <span style={{ textAlign: 'center', userSelect: 'none' }}>→</span>
            <span>Стало</span>
          </div>
          {entries.map(([field, change]) => (
            <DiffRow key={field} fieldName={field} change={change} isMobile={isMobile} />
          ))}
        </div>
      </Panel>
    </Collapse>
  );
};

const VacancyHistoryDrawer = ({ vacancy, open, onClose, onCandidateChanged }) => {
  const { token } = theme.useToken();
  const isMobile = useIsMobile();
  const [user] = useState(() => tokenStorage.getUser() || {});
  const [records, setRecords] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [eventOptions, setEventOptions] = useState({
    stages: [],
    recruiters: [],
    sources: [],
    rejection_reasons: [],
  });
  const [loading, setLoading] = useState(false);
  const [dateRange, setDateRange] = useState(null);
  const [searchText, setSearchText] = useState('');
  const [candModalOpen, setCandModalOpen] = useState(false);
  const [editingCandidate, setEditingCandidate] = useState(null);

  const fetchHistory = useCallback(async (range) => {
    if (!vacancy?.id) return;
    setLoading(true);
    try {
      const sp = new URLSearchParams();
      if (range && range[0] && range[1]) {
        sp.append('start_date', range[0].format('YYYY-MM-DD'));
        sp.append('end_date', range[1].format('YYYY-MM-DD'));
      }
      const [histRes, candRes, optRes] = await Promise.all([
        api.get(`/vacancies/${vacancy.id}/history?${sp.toString()}`),
        api.get(`/events/candidates?vacancy_id=${vacancy.id}&limit=100`).catch(() => ({ data: { items: [] } })),
        api.get('/events/options').catch(() => ({ data: null })),
      ]);
      setRecords(histRes.data || []);
      setCandidates(candRes.data?.items || []);
      if (optRes?.data) setEventOptions(optRes.data);
    } catch (error) {
      console.error('Failed to load history', error);
      setRecords([]);
    } finally {
      setLoading(false);
    }
  }, [vacancy?.id]);

  useEffect(() => {
    if (open && vacancy?.id) {
      setDateRange(null);
      setSearchText('');
      fetchHistory(null);
    }
    if (!open) {
      setRecords([]);
      setCandidates([]);
      setActiveTab('ALL');
    }
  }, [open, vacancy?.id, fetchHistory]);

  const handleRange = (range) => { setDateRange(range); fetchHistory(range); };

  const [activeTab, setActiveTab] = useState('ALL');

  const isOfferRejectionRecord = (r) => {
    if (r.action_type === 'OFFER_REJECTION') return true;
    if (r.changes) {
      const keys = Object.keys(r.changes);
      return keys.some(k => k.toLowerCase().includes('причина отказа') || k.toLowerCase().includes('rejection'));
    }
    return false;
  };

  const searchLower = searchText.trim().toLowerCase();

  const matchesSearchHistory = (r) => {
    if (!searchLower) return true;
    const vals = [
      r.candidate_name_snapshot,
      r.status_name_snapshot,
      r.user?.full_name,
      r.changes ? JSON.stringify(r.changes) : '',
    ];
    return vals.some((v) => v && String(v).toLowerCase().includes(searchLower));
  };

  const getFilteredRecords = (tab) => {
    let base = records;
    if (tab === 'OFFER_REJECTION') base = records.filter(isOfferRejectionRecord);
    else if (tab === 'UPDATE') base = records.filter(r => r.action_type === 'UPDATE');
    else if (tab === 'REPORT') base = records.filter(r => r.action_type === 'REPORT');
    else if (tab === 'CREATE') base = records.filter(r => r.action_type === 'CREATE');
    else if (tab !== 'ALL') base = records.filter(r => r.action_type === tab);
    return searchLower ? base.filter(matchesSearchHistory) : base;
  };

  const filteredCandidates = searchLower
    ? candidates.filter((c) =>
        [c.candidate_name, c.stage, c.offer_rejection_reason, c.owner_recruiter_name, c.comment]
          .some((v) => v && String(v).toLowerCase().includes(searchLower))
      )
    : candidates;

  const filteredRecords = getFilteredRecords(activeTab);

  const countAll = records.length;
  const countCandidates = candidates.length;
  const countUpdate = records.filter(r => r.action_type === 'UPDATE').length;
  const countReport = records.filter(r => r.action_type === 'REPORT').length;
  const countCreate = records.filter(r => r.action_type === 'CREATE').length;
  const countRejection = records.filter(isOfferRejectionRecord).length;

  const tabLabel = (label, count) => (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <span>{label}</span>
      {count > 0 && (
        <span style={{ fontSize: 12, color: token.colorTextTertiary, fontVariantNumeric: 'tabular-nums' }}>
          {count}
        </span>
      )}
    </span>
  );

  const tabItems = [
    { key: 'CANDIDATES', label: tabLabel('Кандидаты', countCandidates) },
    { key: 'ALL', label: tabLabel('Все', countAll) },
    { key: 'UPDATE', label: tabLabel('Изменения', countUpdate) },
    { key: 'REPORT', label: tabLabel('Отчёты', countReport) },
    { key: 'CREATE', label: tabLabel('Создание', countCreate) },
    { key: 'OFFER_REJECTION', label: tabLabel('Отказы от оффера', countRejection) },
  ];

  const grouped = filteredRecords.reduce((acc, r) => {
    const d = dayjs(r.created_at);
    const dayKey = d.format('YYYY-MM-DD');
    if (!acc[dayKey]) {
      acc[dayKey] = {
        label: d.format('D MMMM YYYY'),
        weekNum: d.isoWeek(),
        items: [],
      };
    }
    acc[dayKey].items.push(r);
    return acc;
  }, {});

  const getEmptyDesc = () => {
    if (dateRange) return 'Нет событий за выбранный период';
    if (activeTab === 'OFFER_REJECTION') return 'Причины отказа от оффера не зафиксированы';
    if (activeTab === 'REPORT') return 'Отчётов по вакансии пока нет';
    if (activeTab === 'UPDATE') return 'Изменений вакансии пока нет';
    if (activeTab === 'CREATE') return 'Событие создания не найдено';
    return 'История пуста';
  };

  return (
    <Drawer
      title={
        <Space size={8}>
          <ClockCircleOutlined style={{ color: token.colorTextSecondary }} />
          <span>История изменений</span>
          {vacancy && (
            <Text type="secondary" style={{ fontSize: 13, fontWeight: 400 }}>
              — {vacancy.position_name}{vacancy.vacancy_id ? ` (${vacancy.vacancy_id})` : ''}
            </Text>
          )}
        </Space>
      }
      open={open}
      onClose={onClose}
      width={isMobile ? '100%' : 900}
      destroyOnClose
      extra={
        <Space size={8}>
          {vacancy?.id && !['Hold', 'Отмена'].includes(vacancy?.status?.value || vacancy?.status_name || '') && (
            <Button
              size="small"
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => {
                setEditingCandidate(null);
                setCandModalOpen(true);
              }}
            >
              Кандидат
            </Button>
          )}
          <Tooltip title="Обновить">
            <Button
              icon={<ReloadOutlined />}
              size="small"
              loading={loading}
              onClick={() => fetchHistory(dateRange)}
            />
          </Tooltip>
        </Space>
      }
    >
      <div style={{
        marginBottom: 12,
        padding: '8px 12px',
        background: token.colorFillAlter,
        borderRadius: 8,
        border: `1px solid ${token.colorBorderSecondary}`,
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        flexWrap: 'wrap',
      }}>
        <Input.Search
          size="small"
          allowClear
          placeholder="Поиск"
          value={searchText}
          onChange={(e) => setSearchText(e.target.value)}
          style={{ width: isMobile ? '100%' : 220 }}
        />
        <RangePicker
          value={dateRange}
          onChange={handleRange}
          format="DD.MM.YYYY"
          placeholder={['С даты', 'По дату']}
          getPopupContainer={() => document.body}
          allowClear
          size="small"
        />
        {dateRange && <Button size="small" onClick={() => handleRange(null)}>Сбросить</Button>}
        {!loading && activeTab !== 'CANDIDATES' && filteredRecords.length > 0 && (
          <Text type="secondary" style={{ fontSize: 12, marginLeft: 'auto', fontVariantNumeric: 'tabular-nums' }}>
            {formatRecordsCount(filteredRecords.length)}
          </Text>
        )}
      </div>

      <Tabs
        activeKey={activeTab}
        onChange={setActiveTab}
        items={tabItems}
        size="small"
        style={{ marginBottom: 8 }}
      />

      <Spin spinning={loading}>
        {activeTab === 'CANDIDATES' ? (
          filteredCandidates.length === 0 ? (
            <Empty description="Нет зафиксированных финалистов" style={{ marginTop: 40 }} />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {filteredCandidates.map((ev) => (
                <div
                  key={ev.id}
                  style={{
                    padding: '10px 12px',
                    borderRadius: 8,
                    border: `1px solid ${token.colorBorderSecondary}`,
                    background: token.colorFillAlter,
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 4,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <Text strong style={{ fontSize: 13 }}>{ev.candidate_name}</Text>
                    <Tag color={getStageTagColor(ev.stage)} style={{ margin: 0, border: 'none' }}>{ev.stage}</Tag>
                    <div style={{ flex: 1 }} />
                    <Text type="secondary" style={{ fontSize: 12, fontVariantNumeric: 'tabular-nums' }}>
                      Нед. {ev.week_number}, {ev.year} · {ev.event_date ? dayjs(ev.event_date).format('DD.MM.YYYY') : ''}
                    </Text>
                    <Button
                      type="text"
                      size="small"
                      icon={<EditOutlined />}
                      onClick={() => {
                        setEditingCandidate(ev);
                        setCandModalOpen(true);
                      }}
                    />
                  </div>
                  <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', fontSize: 12 }}>
                    {ev.owner_recruiter_name && (
                      <Text type="secondary">Рекрутер: {ev.owner_recruiter_name}</Text>
                    )}
                    {ev.offer_rejection_reason && (
                      <Text style={{ color: token.colorErrorText }}>
                        Причина отказа: {ev.offer_rejection_reason}
                      </Text>
                    )}
                    {ev.comment && <Text type="secondary">{ev.comment}</Text>}
                  </div>
                </div>
              ))}
            </div>
          )
        ) : !loading && filteredRecords.length === 0 ? (
          <Empty
            description={getEmptyDesc()}
            style={{ marginTop: 40 }}
          />
        ) : (
          <div>
            {Object.entries(grouped).map(([dayKey, group], idx) => (
              <div key={dayKey}>
                <div style={{
                  display: 'flex',
                  alignItems: 'baseline',
                  justifyContent: 'space-between',
                  padding: idx === 0 ? '4px 8px 8px' : '20px 8px 8px',
                  borderBottom: '1px solid var(--border-color)',
                }}>
                  <span style={{ fontSize: 13, fontWeight: 600, color: token.colorText }}>
                    {group.label}
                  </span>
                  <span style={{
                    fontSize: 12,
                    color: token.colorTextTertiary,
                    fontVariantNumeric: 'tabular-nums',
                  }}>
                    Неделя {group.weekNum}
                  </span>
                </div>
                {group.items.map((r) => <HistoryItem key={r.id} record={r} />)}
              </div>
            ))}
          </div>
        )}
      </Spin>

      <CandidateEventModal
        open={candModalOpen}
        onCancel={() => {
          setCandModalOpen(false);
          setEditingCandidate(null);
        }}
        onSaved={() => {
          fetchHistory(dateRange);
          onCandidateChanged?.();
        }}
        initialEvent={editingCandidate}
        presetVacancy={editingCandidate ? null : vacancy}
        vacanciesOptions={eventOptions.vacancies || []}
        recruitersOptions={eventOptions.recruiters || []}
        sourcesOptions={eventOptions.sources || []}
        rejectionReasonsOptions={eventOptions.rejection_reasons || []}
        stagesOptions={eventOptions.stages || []}
        currentUser={user}
      />
    </Drawer>
  );
};

export default VacancyHistoryDrawer;
