import React, { useContext, useMemo } from 'react';
import { Tooltip } from 'antd';
import { EyeInvisibleOutlined, FilterFilled } from '@ant-design/icons';
import { ThemeContext } from '../App';

/**
 * Единая карта логических групп столбцов для таблиц «Вакансии» и «Отчёты».
 * Группа `core` всегда остаётся видимой; остальные 5 групп сворачиваются в 1 клик.
 */
export const COLUMN_GROUPS = [
  {
    id: 'core',
    label: 'Основное',
    color: '#1677ff',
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
    label: 'Воронка',
    color: '#7c3aed',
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
    label: 'Отказы',
    color: '#ea580c',
    keys: {
      vacancies: ['offer_rejection_reason', 'finalist_rejection_reason'],
      reports: ['offer_rejection_reason', 'finalist_rejection_reason'],
    },
  },
  {
    id: 'candidate',
    label: 'Кандидат',
    color: '#0d9488',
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
    color: '#0284c7',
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
    color: '#64748b',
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

export const TOGGLEABLE_GROUP_IDS = COLUMN_GROUPS.filter((g) => !g.locked).map((g) => g.id);

/**
 * Готовые виды (пресеты) таблицы в 1 клик.
 * `collapsed` перечисляет группы, свёрнутые в данном пресете.
 */
export const COLUMN_VIEW_PRESETS = [
  {
    id: 'all',
    label: 'Все',
    collapsed: [],
  },
  {
    id: 'work',
    label: 'Рабочий',
    collapsed: ['funnel', 'rejections', 'meta'],
  },
  {
    id: 'funnel',
    label: 'Воронка',
    collapsed: ['org', 'candidate', 'meta'],
  },
  {
    id: 'finalists',
    label: 'Финалисты',
    collapsed: ['funnel', 'org', 'meta'],
  },
];

const _KEY_TO_GROUP_CACHE = { vacancies: null, reports: null };

const _getKeyMap = (tableType) => {
  const t = tableType === 'reports' ? 'reports' : 'vacancies';
  if (!_KEY_TO_GROUP_CACHE[t]) {
    const map = {};
    COLUMN_GROUPS.forEach((g) => {
      (g.keys[t] || []).forEach((k) => {
        map[k] = g;
      });
    });
    _KEY_TO_GROUP_CACHE[t] = map;
  }
  return _KEY_TO_GROUP_CACHE[t];
};

export const getColumnGroup = (colKey, tableType = 'vacancies') => {
  if (!colKey) return null;
  return _getKeyMap(tableType)[colKey] || null;
};

export const getColumnGroupColor = (colKey, tableType = 'vacancies') => {
  return getColumnGroup(colKey, tableType)?.color || null;
};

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

export const ColumnGroupBar = ({
  tableType = 'vacancies',
  collapsedGroups = [],
  onChangeCollapsed,
  filteredInfo = {},
}) => {
  const { isDarkMode } = useContext(ThemeContext);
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

  const handleToggleGroup = (groupId) => {
    const next = new Set(collapsedSet);
    if (next.has(groupId)) {
      next.delete(groupId);
    } else {
      next.add(groupId);
    }
    onChangeCollapsed(Array.from(next));
  };

  const borderColor = isDarkMode ? 'rgba(255,255,255,0.09)' : '#eaecf0';
  const barBg = isDarkMode ? 'rgba(255,255,255,0.02)' : '#fafbfc';
  const mutedText = isDarkMode ? '#8b949e' : '#64748b';
  const presetTrackBg = isDarkMode ? 'rgba(255,255,255,0.05)' : '#eef2f6';

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: 8,
        padding: '6px 12px',
        borderTop: `1px solid ${borderColor}`,
        borderBottom: `1px solid ${borderColor}`,
        background: barBg,
        flexShrink: 0,
      }}
    >
      {/* Готовые виды (пресеты) */}
      <div
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          background: presetTrackBg,
          padding: 2,
          borderRadius: 7,
          gap: 2,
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
                padding: '3px 10px',
                borderRadius: 5,
                fontSize: 12,
                lineHeight: '18px',
                fontWeight: isActive ? 600 : 500,
                background: isActive ? (isDarkMode ? '#1f2937' : '#ffffff') : 'transparent',
                color: isActive
                  ? (isDarkMode ? '#f8fafc' : '#111827')
                  : mutedText,
                boxShadow: isActive ? '0 1px 2px rgba(0,0,0,0.08)' : 'none',
                transition: 'all 0.15s ease',
              }}
            >
              {preset.label}
            </button>
          );
        })}
      </div>

      <div
        style={{
          width: 1,
          height: 18,
          background: borderColor,
          margin: '0 2px',
        }}
      />

      {/* Сворачиваемые блоки столбцов */}
      <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
        {COLUMN_GROUPS.filter((g) => !g.locked).map((group) => {
          const groupKeys = group.keys[t] || [];
          const isCollapsed = collapsedSet.has(group.id);
          const activeFiltersInGroup = groupKeys.filter((k) => activeFilterKeys.has(k)).length;

          const chip = (
            <button
              key={group.id}
              type="button"
              onClick={() => handleToggleGroup(group.id)}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                padding: '3px 9px',
                borderRadius: 999,
                fontSize: 12,
                lineHeight: '18px',
                fontWeight: 500,
                cursor: 'pointer',
                transition: 'all 0.15s ease',
                border: isCollapsed
                  ? `1px dashed ${isDarkMode ? 'rgba(255,255,255,0.18)' : '#cbd5e1'}`
                  : `1px solid ${group.color}40`,
                background: isCollapsed
                  ? 'transparent'
                  : (isDarkMode ? `${group.color}1f` : `${group.color}10`),
                color: isCollapsed
                  ? mutedText
                  : (isDarkMode ? '#e2e8f0' : '#1e293b'),
                opacity: isCollapsed ? 0.78 : 1,
              }}
            >
              <span
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: '50%',
                  background: group.color,
                  opacity: isCollapsed ? 0.35 : 1,
                  flexShrink: 0,
                }}
              />
              <span>{group.label}</span>
              <span
                style={{
                  fontSize: 11,
                  color: mutedText,
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                {groupKeys.length}
              </span>
              {isCollapsed && (
                <EyeInvisibleOutlined style={{ fontSize: 11, color: mutedText }} />
              )}
              {isCollapsed && activeFiltersInGroup > 0 && (
                <FilterFilled style={{ fontSize: 10, color: '#1677ff' }} />
              )}
            </button>
          );

          if (isCollapsed && activeFiltersInGroup > 0) {
            return (
              <Tooltip
                key={group.id}
                title={`В свёрнутом блоке активных фильтров: ${activeFiltersInGroup}`}
              >
                {chip}
              </Tooltip>
            );
          }

          return chip;
        })}
      </div>
    </div>
  );
};
