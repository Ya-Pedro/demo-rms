

import React, { useState, useEffect, useCallback } from 'react';
import {
  Drawer, Tag, Space, DatePicker, Spin, Input,
  Empty, Typography, Button, Tooltip, Collapse, theme, Tabs,
} from 'antd';
import {
  EditOutlined, PlusCircleOutlined, DeleteOutlined,
  UserOutlined, ClockCircleOutlined, ReloadOutlined,
  UserSwitchOutlined, FileTextOutlined, UserDeleteOutlined,
  RightOutlined, CloseCircleOutlined, TeamOutlined, PlusOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import 'dayjs/locale/ru';
import { api } from '../App';
import { tokenStorage } from '../tokenStorage';
import useIsMobile from '../hooks/useIsMobile';
import CandidateEventModal, { getStageTagColor } from './CandidateEventModal';

dayjs.extend(isoWeek);
dayjs.locale('ru');

const { RangePicker } = DatePicker;
const { Text } = Typography;
const { Panel } = Collapse;

const ACTION_CONFIG = {
  CREATE:          { color: '#52c41a', icon: <PlusCircleOutlined />,   label: 'Создание',                  tagColor: 'success'    },
  UPDATE:          { color: '#1677ff', icon: <EditOutlined />,          label: 'Изменение',                 tagColor: 'processing' },
  DELETE:          { color: '#ff4d4f', icon: <DeleteOutlined />,        label: 'Удаление',                  tagColor: 'error'      },
  DELEGATE:        { color: '#fa8c16', icon: <UserSwitchOutlined />,    label: 'Делегирование',             tagColor: 'warning'    },
  UNDELEGATE:      { color: '#722ed1', icon: <UserDeleteOutlined />,    label: 'Отзыв делегирования',       tagColor: 'purple'     },
  REPORT:          { color: '#13c2c2', icon: <FileTextOutlined />,      label: 'Отчёт',                     tagColor: 'cyan'       },
  OFFER_REJECTION: { color: '#fa541c', icon: <CloseCircleOutlined />,  label: 'Причина отказа от оффера',  tagColor: 'volcano'    },
  CANDIDATE_EVENT: { color: '#4f46e5', icon: <TeamOutlined />,         label: 'Кандидат / оффер',          tagColor: 'blue'       },
};
const getCfg = (t) => ACTION_CONFIG[t] || ACTION_CONFIG.UPDATE;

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
          ? <Text type="secondary" style={{ fontStyle: 'italic', fontSize }}>пусто</Text>
          : <span style={{ background: token.colorErrorBg, color: token.colorError, padding: compact ? '1px 6px' : '2px 7px', borderRadius: 4, textDecoration: 'line-through', wordBreak: 'break-word', whiteSpace: 'pre-wrap', display: 'inline-block', fontSize }}>{change.old}</span>
        }
      </div>
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'flex-start', paddingTop: 1, color: token.colorTextSecondary, fontSize: compact ? 13 : 15, userSelect: 'none' }}>
        →
      </div>
      <div style={{ minWidth: 0, wordBreak: 'break-word', fontSize }}>
        {empty(change.new)
          ? <Text type="secondary" style={{ fontStyle: 'italic', fontSize }}>очищено</Text>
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
  const time = createdDate.format('DD.MM.YYYY HH:mm');
  const weekNum = createdDate.isoWeek();
  const gridCols = isMobile ? '120px minmax(0, 1fr) 24px minmax(0, 1fr)' : '190px minmax(0, 1fr) 32px minmax(0, 1fr)';

  const header = (
    <div style={{
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'space-between',
      flexWrap: 'wrap',
      rowGap: 4,
      columnGap: 8,
      width: '100%',
      minWidth: 0,
      lineHeight: '22px',
    }}>
      <div style={{
        display: 'flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: 6,
        minWidth: 0,
        flex: '1 1 auto',
      }}>
        <Tag
          color={cfg.tagColor}
          style={{ margin: 0, flexShrink: 0, fontSize: 12, padding: '1px 6px', lineHeight: '20px' }}
        >
          {cfg.icon}&nbsp;{cfg.label}
        </Tag>

        <Text style={{ fontSize: 13, fontWeight: 500, wordBreak: 'break-word' }}>
          <UserOutlined style={{ marginRight: 4, color: token.colorTextSecondary }} />
          {userName}<Text type="secondary" style={{ fontSize: 12 }}>{roleLabel}</Text>
        </Text>

        {record.candidate_name_snapshot && (
          <Tag style={{ margin: 0, fontSize: 11, lineHeight: '18px', maxWidth: '100%', whiteSpace: 'normal' }}>
            {record.candidate_name_snapshot}
          </Tag>
        )}

        {record.status_name_snapshot && (
          <Tag
            color={getStageTagColor(record.status_name_snapshot)}
            style={{ margin: 0, fontSize: 11, lineHeight: '18px', maxWidth: '100%', whiteSpace: 'normal' }}
          >
            {record.status_name_snapshot}
          </Tag>
        )}
      </div>

      <div style={{
        display: 'flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: 8,
        marginLeft: 'auto',
        flexShrink: 0,
        whiteSpace: 'nowrap',
      }}>
        <Tag
          color="default"
          style={{ margin: 0, flexShrink: 0, fontSize: 12, padding: '1px 6px', lineHeight: '20px' }}
        >
          Неделя {weekNum}
        </Tag>

        <Text type="secondary" style={{ fontSize: 12, flexShrink: 0 }}>
          <ClockCircleOutlined style={{ marginRight: 4 }} />{time}
        </Text>

        {entries.length > 0 && (
          <Text type="secondary" style={{ fontSize: 12, flexShrink: 0 }}>
            {entries.length} {entries.length === 1 ? 'поле' : entries.length < 5 ? 'поля' : 'полей'}
          </Text>
        )}
      </div>
    </div>
  );

  if (entries.length === 0) {
    return (
      <div style={{
        padding: '6px 10px',
        borderLeft: `3px solid ${cfg.color}`,
        borderRadius: 4,
        background: token.colorFillAlter,
        marginBottom: 3,
        overflow: 'hidden',
      }}>
        {header}
      </div>
    );
  }

  return (
    <Collapse
      ghost
      size="small"
      styles={{
        header: { alignItems: 'center', width: '100%' },
        title: { minWidth: 0, flex: '1 1 0%', overflow: 'hidden' },
      }}
      expandIcon={({ isActive }) => (
        <RightOutlined style={{ fontSize: 11, color: token.colorTextSecondary, transform: isActive ? 'rotate(90deg)' : 'none', transition: 'transform .2s' }} />
      )}
      style={{ marginBottom: 3 }}
    >
      <Panel
        key="1"
        header={header}
        style={{
          borderLeft: `3px solid ${cfg.color}`,
          borderRadius: 4,
          background: token.colorFillAlter,
          padding: 0,
          overflow: 'hidden',
        }}
      >
        <div style={{ padding: '4px 8px 6px 8px' }}>
          {entries.length > 0 && (
            <div style={{
              display: 'grid',
              gridTemplateColumns: gridCols,
              gap: 12,
              alignItems: 'center',
              padding: '6px 0',
              marginBottom: 4,
              borderBottom: `1px solid ${token.colorBorderSecondary}`,
              fontSize: 12,
              color: token.colorTextSecondary,
              fontWeight: 600,
            }}>
              <span>Поле</span>
              <span>Было</span>
              <span style={{ textAlign: 'center', userSelect: 'none' }}>→</span>
              <span>Стало</span>
            </div>
          )}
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

  const tabItems = [
    {
      key: 'CANDIDATES',
      label: (
        <span><TeamOutlined /> Кандидаты {countCandidates > 0 && <Tag color="blue" style={{ marginLeft: 4, borderRadius: 10, fontSize: 11 }}>{countCandidates}</Tag>}</span>
      ),
    },
    {
      key: 'ALL',
      label: (
        <span>Все {countAll > 0 && <Tag style={{ marginLeft: 4, borderRadius: 10, fontSize: 11 }}>{countAll}</Tag>}</span>
      ),
    },
    {
      key: 'UPDATE',
      label: (
        <span><EditOutlined /> Изменение {countUpdate > 0 && <Tag color="processing" style={{ marginLeft: 4, borderRadius: 10, fontSize: 11 }}>{countUpdate}</Tag>}</span>
      ),
    },
    {
      key: 'REPORT',
      label: (
        <span><FileTextOutlined /> Отчёт {countReport > 0 && <Tag color="cyan" style={{ marginLeft: 4, borderRadius: 10, fontSize: 11 }}>{countReport}</Tag>}</span>
      ),
    },
    {
      key: 'CREATE',
      label: (
        <span><PlusCircleOutlined /> Создание {countCreate > 0 && <Tag color="success" style={{ marginLeft: 4, borderRadius: 10, fontSize: 11 }}>{countCreate}</Tag>}</span>
      ),
    },
    {
      key: 'OFFER_REJECTION',
      label: (
        <span><CloseCircleOutlined /> Причина отказа от оффера {countRejection > 0 && <Tag color="volcano" style={{ marginLeft: 4, borderRadius: 10, fontSize: 11 }}>{countRejection}</Tag>}</span>
      ),
    },
  ];

  const grouped = filteredRecords.reduce((acc, r) => {
    const day = dayjs(r.created_at).format('D MMMM YYYY');
    (acc[day] = acc[day] || []).push(r);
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
        <Space>
          <ClockCircleOutlined style={{ color: token.colorPrimary }} />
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
          {vacancy?.id && (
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
            <Button icon={<ReloadOutlined />} size="small" loading={loading}
              onClick={() => fetchHistory(dateRange)} />
          </Tooltip>
        </Space>
      }
    >
      <div style={{
        marginBottom: 12, padding: '8px 12px',
        background: token.colorFillAlter, borderRadius: 6, border: `1px solid ${token.colorBorderSecondary}`,
        display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap',
      }}>
        <Input.Search
          size="small"
          allowClear
          placeholder="Поиск..."
          value={searchText}
          onChange={(e) => setSearchText(e.target.value)}
          style={{ width: isMobile ? '100%' : 200 }}
        />
        <Text type="secondary" style={{ fontSize: 12 }}>Период:</Text>
        <RangePicker
          value={dateRange} onChange={handleRange}
          format="DD.MM.YYYY" placeholder={['Начало', 'Конец']}
          getPopupContainer={() => document.body} allowClear size="small"
        />
        {dateRange && <Button size="small" onClick={() => handleRange(null)}>Сбросить</Button>}
        {!loading && activeTab !== 'CANDIDATES' && filteredRecords.length > 0 && (
          <Text type="secondary" style={{ fontSize: 12, marginLeft: 'auto' }}>
            {filteredRecords.length} {filteredRecords.length === 1 ? 'запись' : filteredRecords.length < 5 ? 'записи' : 'записей'}
          </Text>
        )}
      </div>

      <Tabs
        activeKey={activeTab}
        onChange={setActiveTab}
        items={tabItems}
        size="small"
        style={{ marginBottom: 12 }}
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
                    <Tag color={getStageTagColor(ev.stage)} style={{ margin: 0 }}>{ev.stage}</Tag>
                    <Tag style={{ margin: 0 }}>Нед. {ev.week_number}, {ev.year}</Tag>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {ev.event_date ? dayjs(ev.event_date).format('DD.MM.YYYY') : ''}
                    </Text>
                    <div style={{ flex: 1 }} />
                    <Space size={2}>
                      <Button
                        type="text"
                        size="small"
                        icon={<EditOutlined />}
                        onClick={() => {
                          setEditingCandidate(ev);
                          setCandModalOpen(true);
                        }}
                      />
                    </Space>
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
            {Object.entries(grouped).map(([day, items]) => (
              <div key={day}>
                <div style={{
                  fontSize: 13, fontWeight: 600, color: token.colorTextSecondary,
                  padding: '8px 0 4px', letterSpacing: 0.3,
                  borderBottom: `1px solid ${token.colorBorderSecondary}`, marginBottom: 6,
                }}>
                  {day}
                </div>
                {items.map((r) => <HistoryItem key={r.id} record={r} />)}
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