import React, { useContext, useMemo, useState } from 'react';
import { Checkbox, Popover, Tooltip } from 'antd';
import { AppstoreOutlined, FilterFilled } from '@ant-design/icons';
import { ThemeContext } from '../App';

/**
 * Единая карта логических групп столбцов по умолчанию для таблиц «Вакансии» и «Отчёты».
 * Для «Вакансий» суперадмин может переопределять блоки и виды глобально через API.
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

export const ALL_VACANCY_COLUMN_KEYS = COLUMN_GROUPS.flatMap((g) => g.keys.vacancies || []);

/**
 * Спокойная кураторская палитра цветов для подсветки блоков столбцов.
 */
export const BLOCK_COLOR_PALETTE = [
  '#6366f1', // индиго — Воронка найма
  '#ea580c', // терракота — Причины отказов
  '#0d9488', // бирюза — Данные кандидата
  '#2563eb', // синий — Команда и роль
  '#64748b', // сланец — Даты и реквизиты
  '#9333ea', // фиолетовый
  '#db2777', // розовый
  '#16a34a', // зелёный
  '#ca8a04', // янтарный
  '#0284c7', // голубой
];

export const DEFAULT_BLOCK_COLORS = {
  funnel:     '#6366f1',
  rejections: '#ea580c',
  candidate:  '#0d9488',
  org:        '#2563eb',
  meta:       '#64748b',
};

export const getBlockColor = (block, index = 0) => {
  if (block?.color && /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(block.color)) {
    return block.color;
  }
  if (block?.id && DEFAULT_BLOCK_COLORS[block.id]) {
    return DEFAULT_BLOCK_COLORS[block.id];
  }
  return BLOCK_COLOR_PALETTE[index % BLOCK_COLOR_PALETTE.length];
};

export const hexToTintRgba = (hex, alpha = 0.08) => {
  if (!hex || typeof hex !== 'string') return `rgba(100, 116, 139, ${alpha})`;
  let h = hex.replace('#', '').trim();
  if (h.length === 3) {
    h = h.split('').map((c) => c + c).join('');
  }
  if (h.length !== 6) return `rgba(100, 116, 139, ${alpha})`;
  const r = parseInt(h.slice(0, 2), 16);
  const g = parseInt(h.slice(2, 4), 16);
  const b = parseInt(h.slice(4, 6), 16);
  if (Number.isNaN(r) || Number.isNaN(g) || Number.isNaN(b)) {
    return `rgba(100, 116, 139, ${alpha})`;
  }
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
};

/**
 * Строит карту { [columnKey]: colorHex } для подсветки заголовков по блокам.
 */
export const buildColumnBlockColorMap = (customBlocks = null, tableType = 'vacancies') => {
  const map = {};
  if (Array.isArray(customBlocks)) {
    customBlocks.forEach((b, idx) => {
      const color = getBlockColor(b, idx);
      (b.keys || []).forEach((k) => {
        if (!map[k]) map[k] = color;
      });
    });
    return map;
  }
  const t = tableType === 'reports' ? 'reports' : 'vacancies';
  TOGGLEABLE_GROUPS.forEach((g, idx) => {
    const color = getBlockColor(g, idx);
    (g.keys[t] || []).forEach((k) => {
      if (!map[k]) map[k] = color;
    });
  });
  return map;
};

/**
 * Готовые виды (пресеты) таблицы по умолчанию (legacy формат для Отчётов).
 */
export const COLUMN_VIEW_PRESETS = [
  { id: 'all',       label: 'Все',       collapsed: [] },
  { id: 'work',      label: 'Рабочий',   collapsed: ['funnel', 'rejections', 'meta'] },
  { id: 'funnel',    label: 'Воронка',   collapsed: ['org', 'candidate', 'meta'] },
  { id: 'finalists', label: 'Финалисты', collapsed: ['funnel', 'org', 'meta'] },
];

/**
 * Конфигурация блоков и видов по умолчанию для таблицы «Вакансии».
 * Каждый вид (кроме встроенного «Все») хранит точный список отображаемых столбцов.
 */
export const getDefaultVacancyViewConfig = () => {
  const blocks = TOGGLEABLE_GROUPS.map((g, idx) => ({
    id: g.id,
    label: g.label,
    keys: [...(g.keys.vacancies || [])],
    color: getBlockColor(g, idx),
  }));

  const presets = COLUMN_VIEW_PRESETS
    .filter((p) => p.id !== 'all')
    .map((p) => {
      const hidden = getHiddenKeysByCollapsedGroups(p.collapsed, 'vacancies');
      return {
        id: p.id,
        label: p.label,
        columns: ALL_VACANCY_COLUMN_KEYS.filter((k) => !hidden.has(k)),
      };
    });

  return { blocks, presets };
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

/**
 * Вычисляет Set скрытых ключей столбцов из динамической конфигурации видов/блоков «Вакансий».
 */
export const resolveVacancyHiddenKeys = (viewState, viewConfig, allColumnKeys = ALL_VACANCY_COLUMN_KEYS) => {
  const allList = allColumnKeys && allColumnKeys.length > 0 ? allColumnKeys : ALL_VACANCY_COLUMN_KEYS;
  if (!viewState || viewState.mode === 'all') return new Set();

  if (viewState.mode === 'preset') {
    const preset = (viewConfig?.presets || []).find((p) => p.id === viewState.presetId);
    if (!preset) return new Set();
    const visibleSet = new Set(preset.columns || []);
    return new Set(allList.filter((k) => !visibleSet.has(k)));
  }

  if (viewState.mode === 'custom') {
    const allSet = new Set(allList);
    return new Set((viewState.hiddenKeys || []).filter((k) => allSet.has(k)));
  }

  return new Set();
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

export const loadVacancyViewState = (userId) => {
  const key = `rms_vacancy_view_state_${userId || 'anonymous'}`;
  try {
    const raw = localStorage.getItem(key);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object' && ['all', 'preset', 'custom'].includes(parsed.mode)) {
        return parsed;
      }
    }
  } catch {}

  // Миграция со старого ключа collapsedGroups (если был)
  const legacy = loadCollapsedGroups('rms_vacancy_collapsed_groups_', userId);
  if (legacy.length > 0) {
    const matched = COLUMN_VIEW_PRESETS.find((p) => p.id !== 'all' && _sameSet(p.collapsed, legacy));
    if (matched) return { mode: 'preset', presetId: matched.id };
    const hidden = Array.from(getHiddenKeysByCollapsedGroups(legacy, 'vacancies'));
    return { mode: 'custom', hiddenKeys: hidden };
  }
  return { mode: 'all' };
};

export const saveVacancyViewState = (userId, state) => {
  try {
    localStorage.setItem(`rms_vacancy_view_state_${userId || 'anonymous'}`, JSON.stringify(state || { mode: 'all' }));
  } catch {}
};

const _sameSet = (arrA, arrB) => {
  if (arrA.length !== arrB.length) return false;
  const setA = new Set(arrA);
  return arrB.every((x) => setA.has(x));
};

const _sameSetOfSets = (setA, setB) => {
  if (setA.size !== setB.size) return false;
  for (const x of setA) {
    if (!setB.has(x)) return false;
  }
  return true;
};

/**
 * Компактный, спокойный контрол вида таблицы + выпадающий список блоков столбцов.
 * Поддерживает как динамическую серверную конфигурацию (viewConfig + viewState для «Вакансий»),
 * так и статический режим (collapsedGroups для «Отчётов»).
 */
export const ColumnViewControls = ({
  tableType = 'vacancies',
  collapsedGroups = [],
  onChangeCollapsed,
  viewConfig = null,
  viewState = null,
  onChangeViewState = null,
  allColumnKeys = null,
  filteredInfo = {},
}) => {
  const { isDarkMode } = useContext(ThemeContext);
  const [popoverOpen, setPopoverOpen] = useState(false);

  const isDynamic = Boolean(viewConfig && onChangeViewState);
  const t = tableType === 'reports' ? 'reports' : 'vacancies';

  const effectiveAllKeys = useMemo(
    () => (allColumnKeys && allColumnKeys.length > 0 ? allColumnKeys : ALL_VACANCY_COLUMN_KEYS),
    [allColumnKeys]
  );
  const allKeySet = useMemo(() => new Set(effectiveAllKeys), [effectiveAllKeys]);

  // Активные блоки для отображения в поповере
  const blocks = useMemo(() => {
    if (isDynamic) {
      return (viewConfig.blocks || []).map((b, idx) => ({
        id: b.id,
        label: b.label,
        color: getBlockColor(b, idx),
        keys: (b.keys || []).filter((k) => allKeySet.has(k)),
      }));
    }
    return TOGGLEABLE_GROUPS.map((g, idx) => ({
      id: g.id,
      label: g.label,
      color: getBlockColor(g, idx),
      keys: g.keys[t] || [],
    }));
  }, [isDynamic, viewConfig, allKeySet, t]);

  // Активные виды для сегментного переключателя
  const presets = useMemo(() => {
    if (isDynamic) {
      return [
        { id: 'all', label: 'Все', isAll: true },
        ...(viewConfig.presets || []).map((p) => ({
          id: p.id,
          label: p.label,
          columns: (p.columns || []).filter((k) => allKeySet.has(k)),
        })),
      ];
    }
    return COLUMN_VIEW_PRESETS;
  }, [isDynamic, viewConfig, allKeySet]);

  const collapsedSet = useMemo(() => new Set(collapsedGroups || []), [collapsedGroups]);

  const hiddenSet = useMemo(() => {
    if (isDynamic) {
      return resolveVacancyHiddenKeys(viewState, viewConfig, effectiveAllKeys);
    }
    return getHiddenKeysByCollapsedGroups(collapsedGroups, t);
  }, [isDynamic, viewState, viewConfig, effectiveAllKeys, collapsedGroups, t]);

  const activePresetId = useMemo(() => {
    if (isDynamic) {
      if (hiddenSet.size === 0) return 'all';
      if (viewState?.mode === 'preset') {
        const exists = (viewConfig?.presets || []).some((p) => p.id === viewState.presetId);
        if (exists) return viewState.presetId;
      }
      const match = (viewConfig?.presets || []).find((p) => {
        const vis = new Set((p.columns || []).filter((k) => allKeySet.has(k)));
        const presetHidden = new Set(effectiveAllKeys.filter((k) => !vis.has(k)));
        return _sameSetOfSets(presetHidden, hiddenSet);
      });
      return match ? match.id : null;
    }
    const match = COLUMN_VIEW_PRESETS.find((p) => _sameSet(p.collapsed, collapsedGroups || []));
    return match ? match.id : null;
  }, [isDynamic, hiddenSet, viewState, viewConfig, allKeySet, effectiveAllKeys, collapsedGroups]);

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
    hiddenSet.forEach((k) => {
      if (activeFilterKeys.has(k)) cnt += 1;
    });
    return cnt;
  }, [hiddenSet, activeFilterKeys]);

  const blockStats = useMemo(() => {
    let fullyVisible = 0;
    blocks.forEach((b) => {
      if (b.keys.length === 0) {
        fullyVisible += 1;
        return;
      }
      const vis = b.keys.filter((k) => !hiddenSet.has(k)).length;
      if (vis === b.keys.length) fullyVisible += 1;
    });
    return { fullyVisible, total: blocks.length };
  }, [blocks, hiddenSet]);

  const hasHiddenAnything = hiddenSet.size > 0;

  const handleSelectPreset = (preset) => {
    if (isDynamic) {
      if (preset.isAll || preset.id === 'all') {
        onChangeViewState({ mode: 'all' });
      } else {
        onChangeViewState({ mode: 'preset', presetId: preset.id });
      }
      return;
    }
    onChangeCollapsed([...preset.collapsed]);
  };

  const handleResetAll = () => {
    if (isDynamic) {
      onChangeViewState({ mode: 'all' });
    } else {
      onChangeCollapsed([]);
    }
  };

  const handleToggleBlock = (block) => {
    if (!isDynamic) {
      const next = new Set(collapsedSet);
      if (next.has(block.id)) {
        next.delete(block.id);
      } else {
        next.add(block.id);
      }
      onChangeCollapsed(Array.from(next));
      return;
    }

    const keys = block.keys || [];
    if (keys.length === 0) return;
    const allVisibleNow = keys.every((k) => !hiddenSet.has(k));
    const nextHidden = new Set(hiddenSet);
    if (allVisibleNow) {
      keys.forEach((k) => nextHidden.add(k));
    } else {
      keys.forEach((k) => nextHidden.delete(k));
    }

    if (nextHidden.size === 0) {
      onChangeViewState({ mode: 'all' });
      return;
    }
    const matchedPreset = (viewConfig?.presets || []).find((p) => {
      const vis = new Set((p.columns || []).filter((k) => allKeySet.has(k)));
      const presetHidden = new Set(effectiveAllKeys.filter((k) => !vis.has(k)));
      return _sameSetOfSets(presetHidden, nextHidden);
    });
    if (matchedPreset) {
      onChangeViewState({ mode: 'preset', presetId: matchedPreset.id });
    } else {
      onChangeViewState({ mode: 'custom', hiddenKeys: Array.from(nextHidden) });
    }
  };

  const trackBg = isDarkMode ? 'rgba(255, 255, 255, 0.06)' : '#f1f5f9';
  const activeBg = isDarkMode ? '#21262d' : '#ffffff';
  const borderCol = isDarkMode ? 'rgba(240, 246, 252, 0.12)' : '#e2e8f0';
  const textPrimary = isDarkMode ? '#e6edf3' : '#0f172a';
  const textMuted = isDarkMode ? '#8b949e' : '#64748b';
  const accent = isDarkMode ? '#58a6ff' : '#4f46e5';

  const popoverContent = (
    <div style={{ width: 244 }}>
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
        {hasHiddenAnything && (
          <button
            type="button"
            onClick={handleResetAll}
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
        {blocks.map((block) => {
          const groupKeys = block.keys || [];
          const visCount = groupKeys.filter((k) => !hiddenSet.has(k)).length;
          const isAllVisible = groupKeys.length > 0 && visCount === groupKeys.length;
          const isPartial = visCount > 0 && visCount < groupKeys.length;
          const hiddenFiltersInGroup = groupKeys.filter(
            (k) => hiddenSet.has(k) && activeFilterKeys.has(k)
          ).length;

          return (
            <div
              key={block.id}
              role="menuitemcheckbox"
              aria-checked={isPartial ? 'mixed' : isAllVisible}
              tabIndex={0}
              onClick={() => handleToggleBlock(block)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  handleToggleBlock(block);
                }
              }}
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '6px 6px',
                borderRadius: 6,
                cursor: groupKeys.length > 0 ? 'pointer' : 'default',
                userSelect: 'none',
                opacity: groupKeys.length > 0 ? 1 : 0.55,
                transition: 'background-color 0.12s ease',
              }}
              onMouseEnter={(e) => {
                if (groupKeys.length === 0) return;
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
                  checked={isAllVisible}
                  indeterminate={isPartial}
                  disabled={groupKeys.length === 0}
                  onClick={(e) => e.stopPropagation()}
                  onChange={() => handleToggleBlock(block)}
                />
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: '50%',
                    backgroundColor: block.color,
                    flexShrink: 0,
                  }}
                />
                <span
                  style={{
                    fontSize: 13,
                    color: textPrimary,
                    fontWeight: 400,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {block.label}
                </span>
              </span>

              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                {hiddenFiltersInGroup > 0 && (
                  <Tooltip title={`Активных скрытых фильтров в блоке: ${hiddenFiltersInGroup}`}>
                    <FilterFilled style={{ fontSize: 11, color: accent }} />
                  </Tooltip>
                )}
                <span
                  style={{
                    fontSize: 12,
                    color: textMuted,
                    fontVariantNumeric: 'tabular-nums',
                    minWidth: 20,
                    textAlign: 'right',
                  }}
                >
                  {isPartial ? `${visCount}/${groupKeys.length}` : groupKeys.length}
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
        {presets.map((preset) => {
          const isActive = activePresetId === preset.id;
          return (
            <button
              key={preset.id}
              type="button"
              onClick={() => handleSelectPreset(preset)}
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

      {blocks.length > 0 && (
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
              border: `1px solid ${hasHiddenAnything ? `${accent}55` : borderCol}`,
              background: hasHiddenAnything
                ? (isDarkMode ? 'rgba(88, 166, 255, 0.1)' : 'rgba(79, 70, 229, 0.05)')
                : (isDarkMode ? '#161b22' : '#ffffff'),
              color: hasHiddenAnything ? accent : textPrimary,
              transition: 'border-color 0.12s ease, background-color 0.12s ease, color 0.12s ease',
            }}
          >
            <AppstoreOutlined style={{ fontSize: 13 }} />
            <span>Блоки</span>
            {hasHiddenAnything && (
              <span style={{ fontSize: 11, fontVariantNumeric: 'tabular-nums', opacity: 0.9 }}>
                {blockStats.fullyVisible}/{blockStats.total}
              </span>
            )}
            {hiddenFilterCount > 0 && (
              <FilterFilled style={{ fontSize: 10, color: accent }} />
            )}
          </button>
        </Popover>
      )}
    </div>
  );
};
