import React, { useContext, useMemo, useState } from 'react';
import { Checkbox, Popover, Tooltip } from 'antd';
import { AppstoreOutlined, FilterFilled } from '@ant-design/icons';
import { ThemeContext } from '../App';

/**
 * Единая карта логических групп столбцов для таблиц «Вакансии» и «Отчёты».
 * Группа `core` всегда остаётся видимой; остальные 5 групп сворачиваются в 1 клик.
 */
export const COLUMN_GROUPS = [
  {
    id: 'core',
    label: 'Основное',
    locked: true,
    keys: {
      vacancies: [
        'vacancy_id', 'position_name', 'status_id', 'project_id', 'recruiter_id', 'comment',
      ],
      reports: [
        'vacancy_ext_id', 'vacancy_name', 'status_name', 'project_name', 'recruiter_name', 'comment',
      ],
    },
  },
  {
    id: 'funnel',
    label: 'Воронка найма',
    keys: {
      vacancies: [
        'resume_at_customer', 'resume_approved', 'interviews_fact',
        'interviews_plan', 'offer_made', 'offer_accepted',
      ],
      reports: [
        'total_resumes_sent', 'total_candidates_agreed', 'total_interviews_conducted',
        'total_interviews_planned', 'total_offer_made', 'total_offer_accepted',
      ],
    },
  },
  {
    id: 'rejections',
    label: 'Причины отказов',
    keys: {
      vacancies: ['offer_rejection_reason', 'finalist_rejection_reason'],
      reports: ['offer_rejection_reason', 'finalist_rejection_reason'],
    },
  },
  {
    id: 'candidate',
    label: 'Данные кандидата',
    keys: {
      vacancies: [
        'candidate_name', 'candidate_company', 'salary_gross',
        'city_text', 'source_id', 'recommender_name',
      ],
      reports: [
        'candidate_name', 'candidate_company', 'salary_gross',
        'city_name', 'source_name', 'recommender_name',
      ],
    },
  },
  {
    id: 'org',
    label: 'Команда и роль',
    keys: {
      vacancies: [
        'level_id', 'it_role_id', 'block_id',
        'admin_manager_id', 'team_lead_text', 'co_recruiter_id',
      ],
      reports: [
        'level_name', 'it_role_name', 'block_name',
        'customer', 'team_lead_name', 'co_recruiter_name',
      ],
    },
  },
  {
    id: 'meta',
    label: 'Даты и реквизиты',
    keys: {
      vacancies: [
        'open_date', 'status_changed_at', 'close_date', 'work_duration_days',
        'quantity', 'replacement_type_id', 'ex_employee_name',
        'internal_transfer_id', 'employment_type_id', 'feasibility_id',
        'unit_id', 'iqhr_link',
      ],
      reports: [
        'open_date', 'status_changed_at', 'close_date', 'work_duration_days',
        'quantity', 'replacement_type_name', 'ex_employee_name',
        'internal_transfer_name', 'employment_type_name', 'feasibility_name',
        'unit_id', 'iqhr_link', 'year', 'report_count',
        'first_report_date', 'last_updated',
      ],
    },
  },
];

export const TOGGLEABLE_GROUPS = COLUMN_GROUPS.filter((g) => !g.locked);
export const TOGGLEABLE_GROUP_IDS = TOGGLEABLE_GROUPS.map((g) => g.id);

/**
 * Готовые виды (пресеты) таблицы в 1 клик.
 */
export const COLUMN_VIEW_PRESETS = [
  { id: 'all',       label: 'Все',       collapsed: [] },
  { id: 'work',      label: 'Рабочий',   collapsed: ['funnel', 'rejections', 'meta'] },
  { id: 'funnel',    label: 'Воронка',   collapsed: ['org', 'candidate', 'meta'] },
  { id: 'finalists', label: 'Финалисты', collapsed: ['funnel', 'org', 'meta'] },
];

export const getHiddenKeysByCollapsedGroups = (collapsedGroups = [], tableType = 'vacancies') => {
  const hidden = new Set();
  if (!collapsedGroups || collapsedGroups.length === 0) return hidden;
  const t = tableType === 'reports' ? 'reports' : 'vacancies';
  const collapsedSet = new Set(collapsedGroups);
  COLUMN_GROUPS.forEach((g) => {
    if (!g.locked && collapsedSet.has(g.id)) {
      (g.keys[t] || []).forEach((k) => hidden.add(k));
    }
  });
  return hidden;
};

export const loadCollapsedGroups = (storagePrefix, userId) => {
  try {
    const raw = localStorage.getItem(`${storagePrefix}${userId || 'anonymous'}`);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const valid = new Set(TOGGLEABLE_GROUP_IDS);
    return parsed.filter((id) => valid.has(id));
  } catch {
    return [];
  }
};

export const saveCollapsedGroups = (storagePrefix, userId, groups) => {
  try {
    localStorage.setItem(`${storagePrefix}${userId || 'anonymous'}`, JSON.stringify(groups || []));
  } catch {}
};

const _sameSet = (arrA, arrB) => {
  if (arrA.length !== arrB.length) return false;
  const setA = new Set(arrA);
  return arrB.every((x) => setA.has(x));
};

/**
 * Компактный, спокойный контрол вида таблицы + выпадающий список блоков столбцов.
 * Встраивается прямо в строку тулбара без добавления второй панели и цветного шума.
 */
export const ColumnViewControls = ({
  tableType = 'vacancies',
  collapsedGroups = [],
  onChangeCollapsed,
  filteredInfo = {},
}) => {
  const { isDarkMode } = useContext(ThemeContext);
  const [popoverOpen, setPopoverOpen] = useState(false);

  const t = tableType === 'reports' ? 'reports' : 'vacancies';
  const collapsedSet = useMemo(() => new Set(collapsedGroups || []), [collapsedGroups]);

  const activePresetId = useMemo(() => {
    const match = COLUMN_VIEW_PRESETS.find((p) => _sameSet(p.collapsed, collapsedGroups || []));
    return match ? match.id : null;
  }, [collapsedGroups]);

  const activeFilterKeys = useMemo(() => {
    const keys = new Set();
    Object.entries(filteredInfo || {}).forEach(([k, v]) => {
      if (Array.isArray(v) ? v.length > 0 : Boolean(v)) {
        keys.add(k);
      }
    });
    return keys;
  }, [filteredInfo]);

  const hiddenFilterCount = useMemo(() => {
    let cnt = 0;
    TOGGLEABLE_GROUPS.forEach((g) => {
      if (!collapsedSet.has(g.id)) return;
      (g.keys[t] || []).forEach((k) => {
        if (activeFilterKeys.has(k)) cnt += 1;
      });
    });
    return cnt;
  }, [collapsedSet, activeFilterKeys, t]);

  const visibleBlockCount = TOGGLEABLE_GROUPS.length - collapsedSet.size;
  const hasHiddenBlocks = collapsedSet.size > 0;

  const handleToggleGroup = (groupId) => {
    const next = new Set(collapsedSet);
    if (next.has(groupId)) {
      next.delete(groupId);
    } else {
      next.add(groupId);
    }
    onChangeCollapsed(Array.from(next));
  };

  const trackBg = isDarkMode ? 'rgba(255, 255, 255, 0.06)' : '#f1f5f9';
  const activeBg = isDarkMode ? '#21262d' : '#ffffff';
  const borderCol = isDarkMode ? 'rgba(240, 246, 252, 0.12)' : '#e2e8f0';
  const textPrimary = isDarkMode ? '#e6edf3' : '#0f172a';
  const textMuted = isDarkMode ? '#8b949e' : '#64748b';
  const accent = isDarkMode ? '#58a6ff' : '#4f46e5';

  const popoverContent = (
    <div style={{ width: 224 }}>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          paddingBottom: 8,
          marginBottom: 4,
          borderBottom: `1px solid ${borderCol}`,
        }}
      >
        <span style={{ fontSize: 12, fontWeight: 600, color: textPrimary }}>
          Блоки столбцов
        </span>
        {hasHiddenBlocks && (
          <button
            type="button"
            onClick={() => onChangeCollapsed([])}
            style={{
              border: 'none',
              background: 'transparent',
              padding: 0,
              fontSize: 12,
              fontWeight: 500,
              color: accent,
              cursor: 'pointer',
            }}
          >
            Показать все
          </button>
        )}
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        {TOGGLEABLE_GROUPS.map((group) => {
          const groupKeys = group.keys[t] || [];
          const isVisible = !collapsedSet.has(group.id);
          const filtersInGroup = groupKeys.filter((k) => activeFilterKeys.has(k)).length;

          return (
            <div
              key={group.id}
              role="menuitemcheckbox"
              aria-checked={isVisible}
              tabIndex={0}
              onClick={() => handleToggleGroup(group.id)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  handleToggleGroup(group.id);
                }
              }}
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '6px 6px',
                borderRadius: 6,
                cursor: 'pointer',
                userSelect: 'none',
                transition: 'background-color 0.12s ease',
              }}
              onMouseEnter={(e) => {
                e.currentTarget.style.backgroundColor = isDarkMode
                  ? 'rgba(255,255,255,0.05)'
                  : '#f8fafc';
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.backgroundColor = 'transparent';
              }}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                <Checkbox
                  checked={isVisible}
                  onClick={(e) => e.stopPropagation()}
                  onChange={() => handleToggleGroup(group.id)}
                />
                <span style={{ fontSize: 13, color: textPrimary, fontWeight: 400 }}>
                  {group.label}
                </span>
              </span>

              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                {!isVisible && filtersInGroup > 0 && (
                  <Tooltip title={`Активных фильтров в блоке: ${filtersInGroup}`}>
                    <FilterFilled style={{ fontSize: 11, color: accent }} />
                  </Tooltip>
                )}
                <span
                  style={{
                    fontSize: 12,
                    color: textMuted,
                    fontVariantNumeric: 'tabular-nums',
                    minWidth: 16,
                    textAlign: 'right',
                  }}
                >
                  {groupKeys.length}
                </span>
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );

  return (
    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
      <div
        role="group"
        aria-label="Вид таблицы"
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          boxSizing: 'border-box',
          height: 26,
          background: trackBg,
          padding: 2,
          borderRadius: 6,
          gap: 2,
          border: `1px solid ${isDarkMode ? 'rgba(255,255,255,0.06)' : 'rgba(15,23,42,0.06)'}`,
        }}
      >
        {COLUMN_VIEW_PRESETS.map((preset) => {
          const isActive = activePresetId === preset.id;
          return (
            <button
              key={preset.id}
              type="button"
              onClick={() => onChangeCollapsed([...preset.collapsed])}
              style={{
                border: 'none',
                outline: 'none',
                cursor: 'pointer',
                padding: '0 10px',
                height: 20,
                borderRadius: 4,
                fontSize: 12,
                lineHeight: '20px',
                fontWeight: isActive ? 600 : 500,
                background: isActive ? activeBg : 'transparent',
                color: isActive ? textPrimary : textMuted,
                boxShadow: isActive ? '0 1px 2px rgba(15, 23, 42, 0.08)' : 'none',
                transition: 'background-color 0.12s ease, color 0.12s ease',
              }}
            >
              {preset.label}
            </button>
          );
        })}
      </div>

      <Popover
        content={popoverContent}
        trigger="click"
        placement="bottomLeft"
        open={popoverOpen}
        onOpenChange={setPopoverOpen}
        overlayInnerStyle={{ padding: '10px 12px', borderRadius: 8 }}
      >
        <button
          type="button"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 6,
            height: 26,
            padding: '0 10px',
            borderRadius: 6,
            fontSize: 12,
            fontWeight: 500,
            cursor: 'pointer',
            border: `1px solid ${hasHiddenBlocks ? `${accent}55` : borderCol}`,
            background: hasHiddenBlocks
              ? (isDarkMode ? 'rgba(88, 166, 255, 0.1)' : 'rgba(79, 70, 229, 0.05)')
              : (isDarkMode ? '#161b22' : '#ffffff'),
            color: hasHiddenBlocks ? accent : textPrimary,
            transition: 'border-color 0.12s ease, background-color 0.12s ease, color 0.12s ease',
          }}
        >
          <AppstoreOutlined style={{ fontSize: 13 }} />
          <span>Блоки</span>
          {hasHiddenBlocks && (
            <span style={{ fontSize: 11, fontVariantNumeric: 'tabular-nums', opacity: 0.9 }}>
              {visibleBlockCount}/{TOGGLEABLE_GROUPS.length}
            </span>
          )}
          {hiddenFilterCount > 0 && (
            <FilterFilled style={{ fontSize: 10, color: accent }} />
          )}
        </button>
      </Popover>
    </div>
  );
};
