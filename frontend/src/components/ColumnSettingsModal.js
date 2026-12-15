import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, Checkbox, Input, Modal, Popconfirm, Tabs, Tag, Tooltip, message } from 'antd';
import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  PlusOutlined,
  PushpinOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import {
  BLOCK_COLOR_PALETTE,
  getBlockColor,
  hexToTintRgba,
} from './ColumnGroupControls';

export const PIN_LABEL = { left: 'Слева', none: 'Нет' };
export const PIN_COLOR = { left: '#1890FF', none: undefined };

export const clampColWidth = (w, fallback = 80) => {
  const n = w || fallback;
  return Math.min(800, Math.max(80, n));
};

export const getColumnLabel = (col) => {
  if (!col) return '';
  if (typeof col.title === 'string') return col.title;
  if (React.isValidElement(col.title)) {
    const ch = col.title.props?.children;
    if (typeof ch === 'string' || typeof ch === 'number') return String(ch);
  }
  return String(col.key || '');
};

/**
 * Единая сборка колонок таблицы с корректным закреплением слева:
 * все колонки с fixed === 'left' располагаются сразу после служебных (hideInSetting)
 * до прокручиваемых столбцов. Благодаря этому закреплённый столбец остаётся
 * зафиксированным как при прокрутке вправо, так и при прокрутке влево.
 */
export const buildOrderedColumns = ({
  rawColumns,
  rawColMap,
  columnOrder,
  columnsStateMap = {},
  isAdmin = false,
  handleResize,
  disabledPinKeys = [],
  hiddenColumnKeys = null,
  columnColorMap = null,
}) => {
  const disabledSet = new Set(disabledPinKeys);
  const hiddenSet = hiddenColumnKeys instanceof Set ? hiddenColumnKeys : null;
  const alwaysPinned = rawColumns.filter((c) => c.hideInSetting);
  const settable = rawColumns.filter((c) => !c.hideInSetting);

  const leftFixed = [];
  const normal = [];

  const pushColumn = (col, showItem, explicitFixed, extraKey) => {
    if (isAdmin && showItem === false) return;
    if (hiddenSet && hiddenSet.has(col.key)) return;
    const key = col.key;
    const savedWidth =
      columnsStateMap[key]?.width ?? (extraKey ? columnsStateMap[extraKey]?.width : undefined);
    const widthVal = clampColWidth(savedWidth, col.width || 80);

    const rawFixed =
      explicitFixed !== undefined
        ? explicitFixed
        : (columnsStateMap[key]?.fixed ?? col.fixed);
    const fixedVal = !disabledSet.has(key) && rawFixed === 'left' ? 'left' : undefined;

    const prepared = { ...col, fixed: fixedVal, width: widthVal };
    if (fixedVal === 'left') {
      leftFixed.push(prepared);
    } else {
      normal.push(prepared);
    }
  };

  if (!columnOrder || columnOrder.length === 0) {
    settable.forEach((c) => {
      const s = columnsStateMap[c.key];
      const f = s && 'fixed' in s ? (s.fixed || 'none') : c.fixed;
      pushColumn(c, s?.show, f);
    });
  } else {
    const used = new Set();
    const orderedItems = [];
    columnOrder.forEach((item) => {
      const col = rawColMap[item.key];
      if (!col) {
        if (isAdmin && item.show === false) used.add(item.key);
        return;
      }
      used.add(col.key);
      used.add(item.key);
      const savedEntry = columnsStateMap[col.key] ?? columnsStateMap[item.key];
      const effectiveFixed = item.fixed
        ? item.fixed
        : savedEntry && 'fixed' in savedEntry
          ? (savedEntry.fixed || 'none')
          : undefined;
      orderedItems.push({ col, show: item.show, fixed: effectiveFixed, extraKey: item.key });
    });

    settable.forEach((c, idx) => {
      if (used.has(c.key)) return;
      const s = columnsStateMap[c.key];
      const f = s && 'fixed' in s ? (s.fixed || 'none') : c.fixed;
      let insertAt = orderedItems.length;
      for (let p = idx - 1; p >= 0; p--) {
        const prevKey = settable[p].key;
        const foundIdx = orderedItems.findIndex((it) => it.col.key === prevKey);
        if (foundIdx !== -1) {
          insertAt = foundIdx + 1;
          break;
        }
      }
      orderedItems.splice(insertAt, 0, { col: c, show: s?.show, fixed: f, extraKey: undefined });
      used.add(c.key);
    });

    orderedItems.forEach((it) => pushColumn(it.col, it.show, it.fixed, it.extraKey));
  }

  return [...alwaysPinned, ...leftFixed, ...normal].map((col) => {
    if (!col.key || col.hideInSetting) return col;
    const blockColor = columnColorMap ? (columnColorMap[col.key] || null) : null;
    if (!handleResize && !blockColor) return col;
    return {
      ...col,
      onHeaderCell: (c) => ({
        width: handleResize ? c.width : undefined,
        onResize: handleResize ? (width) => handleResize(col.key, width) : undefined,
        blockColor,
      }),
    };
  });
};

export const buildColumnSettingsOrderList = ({
  rawColumns,
  rawColMap,
  columnOrder,
  columnsStateMap = {},
  isAdmin = false,
  disabledPinKeys = [],
}) => {
  const disabledSet = new Set(disabledPinKeys);
  const settable = rawColumns.filter((c) => !c.hideInSetting && c.key);
  const orderList = [];

  const toItem = (col, showVal, fallbackFixed, extraKey) => {
    const rawFixed =
      columnsStateMap[col.key]?.fixed ||
      (extraKey ? columnsStateMap[extraKey]?.fixed : undefined) ||
      fallbackFixed ||
      'none';
    return {
      key: col.key,
      label: getColumnLabel(col),
      show: isAdmin ? showVal !== false : true,
      fixed: disabledSet.has(col.key) ? 'none' : rawFixed === 'left' ? 'left' : 'none',
    };
  };

  if (columnOrder && columnOrder.length > 0) {
    const used = new Set();
    columnOrder.forEach((item) => {
      const col = rawColMap[item.key];
      if (!col || col.hideInSetting) return;
      used.add(col.key);
      used.add(item.key);
      orderList.push(toItem(col, item.show, item.fixed, item.key));
    });

    settable.forEach((col, idx) => {
      if (used.has(col.key)) return;
      const newItem = toItem(col, columnsStateMap[col.key]?.show, col.fixed);
      let insertAt = orderList.length;
      for (let p = idx - 1; p >= 0; p--) {
        const prevKey = settable[p].key;
        const foundIdx = orderList.findIndex((it) => it.key === prevKey);
        if (foundIdx !== -1) {
          insertAt = foundIdx + 1;
          break;
        }
      }
      orderList.splice(insertAt, 0, newItem);
      used.add(col.key);
    });
  } else {
    settable.forEach((col) => {
      orderList.push(toItem(col, columnsStateMap[col.key]?.show, col.fixed));
    });
  }

  return orderList;
};

const measureAutoFitColumnWidth = (thEl, fallbackWidth = 120) => {
  if (!thEl) return fallbackWidth;
  const colIndex = thEl.cellIndex;
  const tableDom = thEl.closest('table');
  if (!tableDom || colIndex < 0) return fallbackWidth;

  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  if (!ctx) return fallbackWidth;

  const measureTextMaxLine = (text, font) => {
    if (!text) return 0;
    ctx.font = font;
    let maxW = 0;
    const lines = String(text).split(/\r?\n/);
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i].trim();
      if (!line) continue;
      const w = ctx.measureText(line).width;
      if (w > maxW) maxW = w;
    }
    return maxW;
  };

  // 1. Заголовок столбца + место под иконки сортировки/фильтра и padding
  const thStyle = window.getComputedStyle(thEl);
  const thFont = thStyle.font || `${thStyle.fontWeight} ${thStyle.fontSize} ${thStyle.fontFamily}`;
  const titleEl = thEl.querySelector('.ant-table-column-title') || thEl;
  const headerText = (titleEl.textContent || '').trim();
  const hasSorter = Boolean(thEl.querySelector('.ant-table-column-sorter'));
  const hasFilter = Boolean(thEl.querySelector('.ant-table-filter-trigger'));
  const thPad = (parseFloat(thStyle.paddingLeft) || 8) + (parseFloat(thStyle.paddingRight) || 8);
  const iconsExtra = (hasSorter ? 20 : 0) + (hasFilter ? 24 : 0);
  let ideal = measureTextMaxLine(headerText, thFont) + thPad + iconsExtra + 10;

  // 2. Все отрендеренные ячейки этого столбца (и в единой, и в split-таблице)
  const headerWrap = tableDom.closest('.ant-table-header');
  const bodyTable = headerWrap?.parentElement?.querySelector('.ant-table-body table') || tableDom;
  const rows = bodyTable.tBodies?.[0]?.rows;
  if (rows && rows.length > 0) {
    let tdFont = null;
    let tdPad = 20;
    for (let r = 0; r < rows.length; r += 1) {
      const row = rows[r];
      if (row.classList.contains('ant-table-measure-row') || row.classList.contains('ant-table-placeholder')) {
        continue;
      }
      const cell = row.cells[colIndex];
      if (!cell) continue;
      if (!tdFont) {
        const cs = window.getComputedStyle(cell);
        tdFont = cs.font || `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
        tdPad = (parseFloat(cs.paddingLeft) || 10) + (parseFloat(cs.paddingRight) || 10);
      }
      const text = (cell.innerText || cell.textContent || '').trim();
      if (!text || text === '-') continue;
      const tagExtra = cell.querySelector('.ant-tag') ? 24 : 0;
      const cellW = measureTextMaxLine(text, tdFont) + tdPad + tagExtra + 8;
      if (cellW > ideal) ideal = cellW;
    }
  }

  return Math.round(Math.min(600, Math.max(80, ideal)));
};

export const ResizableHeaderCell = (props) => {
  const { onResize, width, blockColor, onClick, className, style, ...restProps } = props;
  const suppressClickRef = useRef(false);

  const tintStyle = blockColor
    ? {
        ...style,
        '--col-block-color': blockColor,
        '--col-block-tint': hexToTintRgba(blockColor, 0.08),
        '--col-block-tint-dark': hexToTintRgba(blockColor, 0.14),
      }
    : style;

  const baseClassName = [className, blockColor ? 'rms-block-tinted' : '']
    .filter(Boolean)
    .join(' ') || undefined;

  if (!width || !onResize) {
    return <th {...restProps} className={baseClassName} style={tintStyle} onClick={onClick} />;
  }

  const mergedClassName = baseClassName ? `${baseClassName} rms-resizable-th` : 'rms-resizable-th';

  const handleHeaderClick = (e) => {
    if (suppressClickRef.current) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (onClick) onClick(e);
  };

  const handleMouseDown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    suppressClickRef.current = true;

    const handleEl = e.currentTarget;
    const thEl = handleEl.closest('th');
    const trEl = thEl ? thEl.parentElement : null;
    const tableDom = thEl ? thEl.closest('table') : null;
    const colIndex = thEl ? thEl.cellIndex : -1;

    // Собираем соответствующие <col> и <table> (работает и для единой, и для split-таблицы)
    const tables = [];
    if (tableDom && colIndex >= 0) {
      tables.push(tableDom);
      const headerWrap = tableDom.closest('.ant-table-header');
      const bodyTable = headerWrap?.parentElement?.querySelector('.ant-table-body table');
      if (bodyTable && bodyTable !== tableDom) {
        tables.push(bodyTable);
      }
    }

    const colTargets = tables
      .map((tbl) => ({
        tbl,
        col: tbl.querySelectorAll('colgroup > col')[colIndex] || null,
        startTblWidth: tbl.getBoundingClientRect().width,
        prevTblWidth: tbl.style.width,
        prevColWidth: null,
      }))
      .filter((item) => item.col);

    colTargets.forEach((item) => {
      item.prevColWidth = item.col.style.width;
    });

    // Если тянем закреплённую слева колонку, сдвигаем insetInlineStart у следующих закреплённых колонок
    const shiftedFixed = [];
    const isFixedStart =
      thEl &&
      (thEl.classList.contains('ant-table-cell-fix-start') ||
        thEl.classList.contains('ant-table-cell-fix-left'));

    if (isFixedStart && trEl && colIndex >= 0) {
      const siblingThs = Array.from(trEl.children);
      const nextFixedIndices = [];
      for (let i = colIndex + 1; i < siblingThs.length; i += 1) {
        const cell = siblingThs[i];
        if (
          cell.classList.contains('ant-table-cell-fix-start') ||
          cell.classList.contains('ant-table-cell-fix-left')
        ) {
          nextFixedIndices.push(i);
          shiftedFixed.push({
            el: cell,
            baseStart: parseFloat(cell.style.insetInlineStart || cell.style.left || '0') || 0,
            useInset: cell.style.insetInlineStart !== '',
          });
        }
      }
      if (nextFixedIndices.length > 0) {
        tables.forEach((tbl) => {
          const rows = tbl.tBodies?.[0]?.rows;
          if (!rows) return;
          for (let r = 0; r < rows.length; r += 1) {
            const cells = rows[r].cells;
            for (let k = 0; k < nextFixedIndices.length; k += 1) {
              const c = cells[nextFixedIndices[k]];
              if (c) {
                shiftedFixed.push({
                  el: c,
                  baseStart: parseFloat(c.style.insetInlineStart || c.style.left || '0') || 0,
                  useInset: c.style.insetInlineStart !== '',
                });
              }
            }
          }
        });
      }
    }

    const startX = e.clientX;
    const thRect = thEl ? thEl.getBoundingClientRect() : null;
    const baseWidth = Math.round(thRect?.width || width);
    const leftEdge = thRect ? thRect.left : startX - baseWidth;
    const tableWrap = thEl
      ? thEl.closest('.ant-table-content') || thEl.closest('.ant-table-container') || tableDom
      : null;
    const wrapRect = tableWrap ? tableWrap.getBoundingClientRect() : null;
    let latestClientX = startX;
    let moved = false;
    let rafId = null;

    handleEl.classList.add('rms-col-resize-handle--active');
    const prevCursor = document.body.style.cursor;
    const prevUserSelect = document.body.style.userSelect;
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';

    // Направляющая пунктирная линия и индикатор ширины как в Excel
    const guide = document.createElement('div');
    guide.className = 'rms-excel-resize-guide';
    const guideTop = wrapRect ? Math.max(0, wrapRect.top) : (thRect ? thRect.top : 0);
    const guideHeight = wrapRect
      ? Math.max(40, Math.min(wrapRect.height, window.innerHeight - guideTop))
      : Math.max(200, window.innerHeight - guideTop);
    guide.style.top = `${guideTop}px`;
    guide.style.height = `${guideHeight}px`;
    guide.style.transform = `translate3d(${Math.round(leftEdge + baseWidth)}px, 0, 0)`;

    const badge = document.createElement('div');
    badge.className = 'rms-excel-resize-badge';
    const badgeTop = Math.max(6, guideTop - 26);
    badge.style.top = `${badgeTop}px`;
    badge.textContent = `Ширина: ${baseWidth} px`;
    const positionBadge = (edgeX) => {
      const clampedX = Math.max(8, Math.min(window.innerWidth - 120, Math.round(edgeX) - 46));
      badge.style.transform = `translate3d(${clampedX}px, 0, 0)`;
    };
    positionBadge(leftEdge + baseWidth);

    document.body.appendChild(guide);
    document.body.appendChild(badge);

    const applyLiveWidth = () => {
      rafId = null;
      const nextWidth = Math.round(Math.min(800, Math.max(80, baseWidth + (latestClientX - startX))));
      const delta = nextWidth - baseWidth;
      for (let i = 0; i < colTargets.length; i += 1) {
        const { tbl, col, startTblWidth } = colTargets[i];
        col.style.width = `${nextWidth}px`;
        tbl.style.width = `${Math.round(startTblWidth + delta)}px`;
      }
      for (let i = 0; i < shiftedFixed.length; i += 1) {
        const item = shiftedFixed[i];
        if (item.useInset) {
          item.el.style.insetInlineStart = `${item.baseStart + delta}px`;
        } else {
          item.el.style.left = `${item.baseStart + delta}px`;
        }
      }
      const edgeX = thEl ? thEl.getBoundingClientRect().right : leftEdge + nextWidth;
      guide.style.transform = `translate3d(${Math.round(edgeX)}px, 0, 0)`;
      badge.textContent = `Ширина: ${nextWidth} px`;
      positionBadge(edgeX);
    };

    const handleMouseMove = (moveEvent) => {
      latestClientX = moveEvent.clientX;
      if (Math.abs(latestClientX - startX) > 1) {
        moved = true;
      }
      if (!moved) return;
      if (colTargets.length === 0) {
        const nextWidth = Math.round(Math.min(800, Math.max(80, baseWidth + (latestClientX - startX))));
        onResize(nextWidth);
        return;
      }
      if (rafId === null) {
        rafId = requestAnimationFrame(applyLiveWidth);
      }
    };

    const finishDrag = () => {
      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', finishDrag);
      window.removeEventListener('blur', finishDrag);
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
      if (guide.parentNode) guide.parentNode.removeChild(guide);
      if (badge.parentNode) badge.parentNode.removeChild(badge);
      handleEl.classList.remove('rms-col-resize-handle--active');
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevUserSelect;

      const finalWidth = Math.round(Math.min(800, Math.max(80, baseWidth + (latestClientX - startX))));
      if (moved && finalWidth !== width) {
        onResize(finalWidth);
      } else {
        colTargets.forEach(({ tbl, col, prevTblWidth, prevColWidth }) => {
          col.style.width = prevColWidth;
          tbl.style.width = prevTblWidth;
        });
        shiftedFixed.forEach((item) => {
          if (item.useInset) {
            item.el.style.insetInlineStart = `${item.baseStart}px`;
          } else {
            item.el.style.left = `${item.baseStart}px`;
          }
        });
      }
      setTimeout(() => {
        suppressClickRef.current = false;
      }, 0);
    };

    document.addEventListener('mousemove', handleMouseMove, { passive: true });
    document.addEventListener('mouseup', finishDrag);
    window.addEventListener('blur', finishDrag);
  };

  const handleDoubleClick = (e) => {
    e.preventDefault();
    e.stopPropagation();
    suppressClickRef.current = true;
    const thEl = e.currentTarget.closest('th');
    const idealWidth = measureAutoFitColumnWidth(thEl, width);
    if (idealWidth && idealWidth !== width) {
      onResize(idealWidth);
    }
    setTimeout(() => {
      suppressClickRef.current = false;
    }, 0);
  };

  return (
    <th {...restProps} className={mergedClassName} style={tintStyle} onClick={handleHeaderClick}>
      {restProps.children}
      <div
        className="rms-col-resize-handle"
        title="Потяните для изменения ширины · Двойной клик — автоподбор по содержимому"
        onClick={(e) => e.stopPropagation()}
        onMouseDown={handleMouseDown}
        onDoubleClick={handleDoubleClick}
      />
    </th>
  );
};

const DEFAULT_NEW_VIEW_CORE_KEYS = [
  'vacancy_id',
  'position_name',
  'status_id',
  'project_id',
  'recruiter_id',
  'comment',
];

const ColumnSettingsModal = React.memo(
  ({
    visible,
    onClose,
    onApply,
    localOrder,
    setLocalOrder,
    showReorder,
    canManageViews = false,
    viewConfigDraft = null,
    setViewConfigDraft = null,
    onResetViewConfig = null,
    savingViewConfig = false,
  }) => {
    const hasViewTabs = Boolean(canManageViews && viewConfigDraft && setViewConfigDraft);
    const [activeTab, setActiveTab] = useState('columns');
    const [selectedBlockId, setSelectedBlockId] = useState(null);
    const [selectedPresetId, setSelectedPresetId] = useState(null);
    const [blockColSearch, setBlockColSearch] = useState('');
    const [presetColSearch, setPresetColSearch] = useState('');

    useEffect(() => {
      if (!visible) return;
      setActiveTab('columns');
      setBlockColSearch('');
      setPresetColSearch('');
      setSelectedBlockId(viewConfigDraft?.blocks?.[0]?.id || null);
      setSelectedPresetId(viewConfigDraft?.presets?.[0]?.id || null);
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [visible]);

    useEffect(() => {
      if (!hasViewTabs) return;
      const blocks = viewConfigDraft?.blocks || [];
      if (selectedBlockId && !blocks.some((b) => b.id === selectedBlockId)) {
        setSelectedBlockId(blocks[0]?.id || null);
      } else if (!selectedBlockId && blocks.length > 0) {
        setSelectedBlockId(blocks[0].id);
      }
    }, [hasViewTabs, viewConfigDraft?.blocks, selectedBlockId]);

    useEffect(() => {
      if (!hasViewTabs) return;
      const presets = viewConfigDraft?.presets || [];
      if (selectedPresetId && !presets.some((p) => p.id === selectedPresetId)) {
        setSelectedPresetId(presets[0]?.id || null);
      } else if (!selectedPresetId && presets.length > 0) {
        setSelectedPresetId(presets[0].id);
      }
    }, [hasViewTabs, viewConfigDraft?.presets, selectedPresetId]);

    const moveUp = useCallback(
      (idx) => {
        if (idx <= 0) return;
        setLocalOrder((prev) => {
          const next = [...prev];
          [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
          return next;
        });
      },
      [setLocalOrder]
    );

    const moveDown = useCallback(
      (idx) => {
        setLocalOrder((prev) => {
          if (idx >= prev.length - 1) return prev;
          const next = [...prev];
          [next[idx], next[idx + 1]] = [next[idx + 1], next[idx]];
          return next;
        });
      },
      [setLocalOrder]
    );

    const toggleShow = useCallback(
      (idx) => {
        if (!showReorder) return;
        setLocalOrder((prev) => {
          const next = [...prev];
          next[idx] = { ...next[idx], show: !next[idx].show };
          return next;
        });
      },
      [setLocalOrder, showReorder]
    );

    const cyclePin = useCallback(
      (idx) => {
        setLocalOrder((prev) => {
          const next = [...prev];
          const cur = next[idx].fixed || 'none';
          const pins = ['none', 'left'];
          next[idx] = { ...next[idx], fixed: pins[(pins.indexOf(cur) + 1) % pins.length] };
          return next;
        });
      },
      [setLocalOrder]
    );

    const allColumnsMeta = useMemo(
      () => localOrder.map((item) => ({ key: item.key, label: item.label })),
      [localOrder]
    );

    const colKeyToBlocks = useMemo(() => {
      const map = {};
      if (!hasViewTabs) return map;
      (viewConfigDraft?.blocks || []).forEach((b, idx) => {
        const color = getBlockColor(b, idx);
        (b.keys || []).forEach((k) => {
          if (!map[k]) map[k] = [];
          map[k].push({ label: b.label, color });
        });
      });
      return map;
    }, [hasViewTabs, viewConfigDraft?.blocks]);

    // ─── Операции над блоками столбцов ──────────────────────────────────────
    const handleAddBlock = useCallback(() => {
      if (!setViewConfigDraft) return;
      const newId = `block_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
      setViewConfigDraft((prev) => {
        const existing = prev?.blocks || [];
        const usedColors = new Set(existing.map((b, i) => getBlockColor(b, i)));
        const nextColor =
          BLOCK_COLOR_PALETTE.find((c) => !usedColors.has(c)) ||
          BLOCK_COLOR_PALETTE[existing.length % BLOCK_COLOR_PALETTE.length];
        return {
          ...prev,
          blocks: [...existing, { id: newId, label: 'Новый блок', keys: [], color: nextColor }],
        };
      });
      setSelectedBlockId(newId);
    }, [setViewConfigDraft]);

    const handleChangeBlockColor = useCallback(
      (id, color) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          blocks: (prev?.blocks || []).map((b) => (b.id === id ? { ...b, color } : b)),
        }));
      },
      [setViewConfigDraft]
    );

    const handleDeleteBlock = useCallback(
      (id) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          blocks: (prev?.blocks || []).filter((b) => b.id !== id),
        }));
      },
      [setViewConfigDraft]
    );

    const handleMoveBlock = useCallback(
      (idx, delta) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => {
          const list = [...(prev?.blocks || [])];
          const nextIdx = idx + delta;
          if (nextIdx < 0 || nextIdx >= list.length) return prev;
          [list[idx], list[nextIdx]] = [list[nextIdx], list[idx]];
          return { ...prev, blocks: list };
        });
      },
      [setViewConfigDraft]
    );

    const handleRenameBlock = useCallback(
      (id, label) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          blocks: (prev?.blocks || []).map((b) => (b.id === id ? { ...b, label } : b)),
        }));
      },
      [setViewConfigDraft]
    );

    const handleToggleBlockColumn = useCallback(
      (blockId, colKey) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          blocks: (prev?.blocks || []).map((b) => {
            if (b.id !== blockId) return b;
            const exists = (b.keys || []).includes(colKey);
            const nextKeys = exists
              ? b.keys.filter((k) => k !== colKey)
              : [...(b.keys || []), colKey];
            return { ...b, keys: nextKeys };
          }),
        }));
      },
      [setViewConfigDraft]
    );

    const handleSetBlockColumns = useCallback(
      (blockId, keys) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          blocks: (prev?.blocks || []).map((b) => (b.id === blockId ? { ...b, keys: [...keys] } : b)),
        }));
      },
      [setViewConfigDraft]
    );

    // ─── Операции над видами (Рабочий, Воронка, Финалисты и т.д.) ───────────
    const handleAddPreset = useCallback(() => {
      if (!setViewConfigDraft) return;
      const newId = `view_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
      const availableSet = new Set(allColumnsMeta.map((c) => c.key));
      const starterCols = DEFAULT_NEW_VIEW_CORE_KEYS.filter((k) => availableSet.has(k));
      setViewConfigDraft((prev) => ({
        ...prev,
        presets: [...(prev?.presets || []), { id: newId, label: 'Новый вид', columns: starterCols }],
      }));
      setSelectedPresetId(newId);
    }, [setViewConfigDraft, allColumnsMeta]);

    const handleDeletePreset = useCallback(
      (id) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          presets: (prev?.presets || []).filter((p) => p.id !== id),
        }));
      },
      [setViewConfigDraft]
    );

    const handleMovePreset = useCallback(
      (idx, delta) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => {
          const list = [...(prev?.presets || [])];
          const nextIdx = idx + delta;
          if (nextIdx < 0 || nextIdx >= list.length) return prev;
          [list[idx], list[nextIdx]] = [list[nextIdx], list[idx]];
          return { ...prev, presets: list };
        });
      },
      [setViewConfigDraft]
    );

    const handleRenamePreset = useCallback(
      (id, label) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          presets: (prev?.presets || []).map((p) => (p.id === id ? { ...p, label } : p)),
        }));
      },
      [setViewConfigDraft]
    );

    const handleTogglePresetColumn = useCallback(
      (presetId, colKey) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          presets: (prev?.presets || []).map((p) => {
            if (p.id !== presetId) return p;
            const exists = (p.columns || []).includes(colKey);
            const nextCols = exists
              ? p.columns.filter((k) => k !== colKey)
              : [...(p.columns || []), colKey];
            return { ...p, columns: nextCols };
          }),
        }));
      },
      [setViewConfigDraft]
    );

    const handleTogglePresetBlock = useCallback(
      (presetId, blockKeys) => {
        if (!setViewConfigDraft || !blockKeys || blockKeys.length === 0) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          presets: (prev?.presets || []).map((p) => {
            if (p.id !== presetId) return p;
            const current = new Set(p.columns || []);
            const allIn = blockKeys.every((k) => current.has(k));
            if (allIn) {
              blockKeys.forEach((k) => current.delete(k));
            } else {
              blockKeys.forEach((k) => current.add(k));
            }
            return { ...p, columns: Array.from(current) };
          }),
        }));
      },
      [setViewConfigDraft]
    );

    const handleSetPresetColumns = useCallback(
      (presetId, cols) => {
        if (!setViewConfigDraft) return;
        setViewConfigDraft((prev) => ({
          ...prev,
          presets: (prev?.presets || []).map((p) =>
            p.id === presetId ? { ...p, columns: [...cols] } : p
          ),
        }));
      },
      [setViewConfigDraft]
    );

    const handleModalOk = () => {
      if (hasViewTabs && viewConfigDraft) {
        const emptyBlock = (viewConfigDraft.blocks || []).find((b) => !b.label || !b.label.trim());
        if (emptyBlock) {
          setActiveTab('blocks');
          setSelectedBlockId(emptyBlock.id);
          message.warning('Укажите название для каждого блока столбцов');
          return;
        }
        const emptyPreset = (viewConfigDraft.presets || []).find((p) => !p.label || !p.label.trim());
        if (emptyPreset) {
          setActiveTab('presets');
          setSelectedPresetId(emptyPreset.id);
          message.warning('Укажите название для каждого вида таблицы');
          return;
        }
      }
      onApply();
    };

    const renderColumnsTab = () => (
      <div style={{ maxHeight: 440, overflowY: 'auto' }}>
        {localOrder.map((item, idx) => {
          const pinned = item.fixed && item.fixed !== 'none';
          const colBlocks = colKeyToBlocks[item.key] || [];
          return (
            <div
              key={item.key}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                padding: '5px 6px',
                borderBottom: '1px solid var(--border-color, #f0f0f0)',
                background: pinned ? 'rgba(24, 144, 255, 0.06)' : undefined,
              }}
            >
              <Tooltip title={!showReorder ? 'Скрытие колонок доступно только администраторам' : undefined}>
                <Checkbox
                  checked={showReorder ? item.show !== false : true}
                  disabled={!showReorder}
                  onChange={() => toggleShow(idx)}
                />
              </Tooltip>
              <span
                style={{
                  flex: 1,
                  minWidth: 0,
                  whiteSpace: 'normal',
                  lineHeight: '1.25',
                  fontSize: 13,
                  fontWeight: pinned ? 500 : 400,
                  color: pinned ? PIN_COLOR[item.fixed] : 'var(--text-color)',
                }}
              >
                {item.label}
              </span>
              {hasViewTabs && colBlocks.length > 0 && (
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 5,
                    fontSize: 11,
                    color: 'var(--text-secondary)',
                    background: 'var(--table-header-bg)',
                    border: '1px solid var(--border-color)',
                    borderRadius: 4,
                    padding: '0 6px',
                    lineHeight: '18px',
                    maxWidth: 165,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                  title={colBlocks.map((b) => b.label).join(', ')}
                >
                  <span
                    style={{
                      width: 7,
                      height: 7,
                      borderRadius: '50%',
                      backgroundColor: colBlocks[0].color,
                      flexShrink: 0,
                    }}
                  />
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {colBlocks.map((b) => b.label).join(', ')}
                  </span>
                </span>
              )}
              {showReorder && (
                <>
                  <Tooltip title="Вверх">
                    <Button
                      type="text"
                      size="small"
                      icon={<ArrowUpOutlined />}
                      disabled={idx === 0}
                      onClick={() => moveUp(idx)}
                    />
                  </Tooltip>
                  <Tooltip title="Вниз">
                    <Button
                      type="text"
                      size="small"
                      icon={<ArrowDownOutlined />}
                      disabled={idx === localOrder.length - 1}
                      onClick={() => moveDown(idx)}
                    />
                  </Tooltip>
                </>
              )}
              <Tooltip title={`Закрепить (${PIN_LABEL[item.fixed || 'none']})`}>
                <Button
                  type="text"
                  size="small"
                  icon={<PushpinOutlined />}
                  onClick={() => cyclePin(idx)}
                  style={{
                    color: PIN_COLOR[item.fixed || 'none'],
                    fontWeight: pinned ? 700 : 400,
                  }}
                />
              </Tooltip>
              {pinned && (
                <Tag color={item.fixed === 'left' ? 'blue' : 'orange'} style={{ fontSize: 10, margin: 0 }}>
                  {PIN_LABEL[item.fixed]}
                </Tag>
              )}
            </div>
          );
        })}
      </div>
    );

    const renderBlocksTab = () => {
      const blocks = viewConfigDraft?.blocks || [];
      const selectedBlock = blocks.find((b) => b.id === selectedBlockId) || null;
      const selectedKeys = new Set(selectedBlock?.keys || []);
      const q = blockColSearch.trim().toLowerCase();
      const filteredCols = q
        ? allColumnsMeta.filter((c) => c.label.toLowerCase().includes(q))
        : allColumnsMeta;

      return (
        <div style={{ display: 'flex', gap: 12, height: 430 }}>
          {/* Список блоков */}
          <div
            style={{
              width: 235,
              flexShrink: 0,
              display: 'flex',
              flexDirection: 'column',
              border: '1px solid var(--border-color)',
              borderRadius: 6,
              overflow: 'hidden',
            }}
          >
            <div style={{ padding: 8, borderBottom: '1px solid var(--border-color)' }}>
              <Button
                size="small"
                type="dashed"
                block
                icon={<PlusOutlined />}
                onClick={handleAddBlock}
                data-testid="add-column-block-btn"
              >
                Добавить блок
              </Button>
            </div>
            <div style={{ flex: 1, overflowY: 'auto', padding: 6, display: 'flex', flexDirection: 'column', gap: 2 }}>
              {blocks.length === 0 ? (
                <div style={{ padding: 16, textAlign: 'center', fontSize: 12, color: 'var(--text-secondary)' }}>
                  Нет блоков. Добавьте первый блок столбцов.
                </div>
              ) : (
                blocks.map((block, idx) => {
                  const active = block.id === selectedBlockId;
                  const blockColor = getBlockColor(block, idx);
                  return (
                    <div
                      key={block.id}
                      onClick={() => setSelectedBlockId(block.id)}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 6,
                        padding: '6px 8px',
                        borderRadius: 6,
                        cursor: 'pointer',
                        background: active ? 'var(--table-header-bg)' : 'transparent',
                        border: active
                          ? '1px solid var(--accent-color, #4f46e5)'
                          : '1px solid transparent',
                      }}
                    >
                      <span
                        style={{
                          width: 8,
                          height: 8,
                          borderRadius: '50%',
                          backgroundColor: blockColor,
                          flexShrink: 0,
                        }}
                      />
                      <span
                        style={{
                          flex: 1,
                          minWidth: 0,
                          fontSize: 12.5,
                          fontWeight: active ? 600 : 400,
                          color: 'var(--text-color)',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                        title={block.label}
                      >
                        {block.label || 'Без названия'}
                      </span>
                      <span
                        style={{
                          fontSize: 11,
                          color: 'var(--text-secondary)',
                          fontVariantNumeric: 'tabular-nums',
                          marginRight: 2,
                        }}
                      >
                        {(block.keys || []).length}
                      </span>
                      <Button
                        type="text"
                        size="small"
                        icon={<ArrowUpOutlined style={{ fontSize: 11 }} />}
                        disabled={idx === 0}
                        onClick={(e) => {
                          e.stopPropagation();
                          handleMoveBlock(idx, -1);
                        }}
                        style={{ width: 20, height: 20, padding: 0 }}
                      />
                      <Button
                        type="text"
                        size="small"
                        icon={<ArrowDownOutlined style={{ fontSize: 11 }} />}
                        disabled={idx === blocks.length - 1}
                        onClick={(e) => {
                          e.stopPropagation();
                          handleMoveBlock(idx, 1);
                        }}
                        style={{ width: 20, height: 20, padding: 0 }}
                      />
                      <Popconfirm
                        title={`Удалить блок «${block.label || 'Без названия'}»?`}
                        okText="Удалить"
                        cancelText="Отмена"
                        onConfirm={(e) => {
                          e?.stopPropagation();
                          handleDeleteBlock(block.id);
                        }}
                        onCancel={(e) => e?.stopPropagation()}
                      >
                        <Button
                          type="text"
                          danger
                          size="small"
                          icon={<DeleteOutlined style={{ fontSize: 11 }} />}
                          onClick={(e) => e.stopPropagation()}
                          style={{ width: 20, height: 20, padding: 0 }}
                        />
                      </Popconfirm>
                    </div>
                  );
                })
              )}
            </div>
          </div>

          {/* Состав выбранного блока */}
          <div
            style={{
              flex: 1,
              minWidth: 0,
              display: 'flex',
              flexDirection: 'column',
              border: '1px solid var(--border-color)',
              borderRadius: 6,
              overflow: 'hidden',
            }}
          >
            {selectedBlock ? (
              <>
                <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--border-color)' }}>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 4 }}>
                    Название блока
                  </div>
                  <Input
                    size="small"
                    maxLength={64}
                    value={selectedBlock.label}
                    onChange={(e) => handleRenameBlock(selectedBlock.id, e.target.value)}
                    placeholder="Например: Воронка найма"
                    status={!selectedBlock.label?.trim() ? 'error' : undefined}
                  />
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 8 }}>
                    <span style={{ fontSize: 12, color: 'var(--text-secondary)', marginRight: 2 }}>
                      Цвет:
                    </span>
                    {BLOCK_COLOR_PALETTE.map((swatch) => {
                      const selIdx = blocks.findIndex((b) => b.id === selectedBlock.id);
                      const curColor = getBlockColor(selectedBlock, selIdx >= 0 ? selIdx : 0);
                      const isPicked = curColor.toLowerCase() === swatch.toLowerCase();
                      return (
                        <button
                          key={swatch}
                          type="button"
                          onClick={() => handleChangeBlockColor(selectedBlock.id, swatch)}
                          title={swatch}
                          style={{
                            width: 16,
                            height: 16,
                            borderRadius: '50%',
                            backgroundColor: swatch,
                            border: isPicked ? '2px solid var(--text-color)' : '2px solid transparent',
                            boxShadow: isPicked ? '0 0 0 1px var(--card-bg) inset' : 'none',
                            cursor: 'pointer',
                            padding: 0,
                          }}
                        />
                      );
                    })}
                  </div>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 8,
                      marginTop: 8,
                    }}
                  >
                    <Input
                      size="small"
                      allowClear
                      value={blockColSearch}
                      onChange={(e) => setBlockColSearch(e.target.value)}
                      placeholder="Поиск столбца..."
                      style={{ flex: 1 }}
                    />
                    <span
                      style={{
                        fontSize: 12,
                        color: 'var(--text-secondary)',
                        fontVariantNumeric: 'tabular-nums',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {selectedKeys.size} из {allColumnsMeta.length}
                    </span>
                    <Button
                      type="link"
                      size="small"
                      style={{ padding: 0, fontSize: 12 }}
                      onClick={() =>
                        handleSetBlockColumns(
                          selectedBlock.id,
                          selectedKeys.size === allColumnsMeta.length
                            ? []
                            : allColumnsMeta.map((c) => c.key)
                        )
                      }
                    >
                      {selectedKeys.size === allColumnsMeta.length ? 'Снять все' : 'Выбрать все'}
                    </Button>
                  </div>
                </div>
                <div style={{ flex: 1, overflowY: 'auto', padding: '6px 10px' }}>
                  {filteredCols.map((col) => {
                    const checked = selectedKeys.has(col.key);
                    return (
                      <div
                        key={col.key}
                        onClick={() => handleToggleBlockColumn(selectedBlock.id, col.key)}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 8,
                          padding: '5px 6px',
                          borderRadius: 4,
                          cursor: 'pointer',
                          userSelect: 'none',
                        }}
                      >
                        <Checkbox
                          checked={checked}
                          onClick={(e) => e.stopPropagation()}
                          onChange={() => handleToggleBlockColumn(selectedBlock.id, col.key)}
                        />
                        <span style={{ fontSize: 13, color: 'var(--text-color)' }}>{col.label}</span>
                      </div>
                    );
                  })}
                </div>
              </>
            ) : (
              <div
                style={{
                  flex: 1,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: 'var(--text-secondary)',
                  fontSize: 13,
                }}
              >
                Выберите блок слева или добавьте новый
              </div>
            )}
          </div>
        </div>
      );
    };

    const renderPresetsTab = () => {
      const presets = viewConfigDraft?.presets || [];
      const blocks = viewConfigDraft?.blocks || [];
      const selectedPreset = presets.find((p) => p.id === selectedPresetId) || null;
      const selectedColSet = new Set(selectedPreset?.columns || []);
      const q = presetColSearch.trim().toLowerCase();
      const filteredCols = q
        ? allColumnsMeta.filter((c) => c.label.toLowerCase().includes(q))
        : allColumnsMeta;

      return (
        <div style={{ display: 'flex', gap: 12, height: 430 }}>
          {/* Список видов */}
          <div
            style={{
              width: 235,
              flexShrink: 0,
              display: 'flex',
              flexDirection: 'column',
              border: '1px solid var(--border-color)',
              borderRadius: 6,
              overflow: 'hidden',
            }}
          >
            <div style={{ padding: 8, borderBottom: '1px solid var(--border-color)' }}>
              <Button
                size="small"
                type="dashed"
                block
                icon={<PlusOutlined />}
                onClick={handleAddPreset}
                data-testid="add-table-view-btn"
              >
                Добавить вид
              </Button>
            </div>
            <div style={{ flex: 1, overflowY: 'auto', padding: 6, display: 'flex', flexDirection: 'column', gap: 2 }}>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '6px 8px',
                  borderRadius: 6,
                  opacity: 0.65,
                  userSelect: 'none',
                }}
                title="Встроенный вид: отображает все столбцы"
              >
                <span style={{ fontSize: 12.5, fontWeight: 500, color: 'var(--text-color)' }}>Все</span>
                <span style={{ fontSize: 11, color: 'var(--text-secondary)', fontVariantNumeric: 'tabular-nums' }}>
                  {allColumnsMeta.length}
                </span>
              </div>

              {presets.map((preset, idx) => {
                const active = preset.id === selectedPresetId;
                return (
                  <div
                    key={preset.id}
                    onClick={() => setSelectedPresetId(preset.id)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 4,
                      padding: '6px 8px',
                      borderRadius: 6,
                      cursor: 'pointer',
                      background: active ? 'var(--table-header-bg)' : 'transparent',
                      border: active
                        ? '1px solid var(--accent-color, #4f46e5)'
                        : '1px solid transparent',
                    }}
                  >
                    <span
                      style={{
                        flex: 1,
                        minWidth: 0,
                        fontSize: 12.5,
                        fontWeight: active ? 600 : 400,
                        color: 'var(--text-color)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                      title={preset.label}
                    >
                      {preset.label || 'Без названия'}
                    </span>
                    <span
                      style={{
                        fontSize: 11,
                        color: 'var(--text-secondary)',
                        fontVariantNumeric: 'tabular-nums',
                        marginRight: 2,
                      }}
                    >
                      {(preset.columns || []).length}
                    </span>
                    <Button
                      type="text"
                      size="small"
                      icon={<ArrowUpOutlined style={{ fontSize: 11 }} />}
                      disabled={idx === 0}
                      onClick={(e) => {
                        e.stopPropagation();
                        handleMovePreset(idx, -1);
                      }}
                      style={{ width: 20, height: 20, padding: 0 }}
                    />
                    <Button
                      type="text"
                      size="small"
                      icon={<ArrowDownOutlined style={{ fontSize: 11 }} />}
                      disabled={idx === presets.length - 1}
                      onClick={(e) => {
                        e.stopPropagation();
                        handleMovePreset(idx, 1);
                      }}
                      style={{ width: 20, height: 20, padding: 0 }}
                    />
                    <Popconfirm
                      title={`Удалить вид «${preset.label || 'Без названия'}»?`}
                      okText="Удалить"
                      cancelText="Отмена"
                      onConfirm={(e) => {
                        e?.stopPropagation();
                        handleDeletePreset(preset.id);
                      }}
                      onCancel={(e) => e?.stopPropagation()}
                    >
                      <Button
                        type="text"
                        danger
                        size="small"
                        icon={<DeleteOutlined style={{ fontSize: 11 }} />}
                        onClick={(e) => e.stopPropagation()}
                        style={{ width: 20, height: 20, padding: 0 }}
                      />
                    </Popconfirm>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Настройка выбранного вида */}
          <div
            style={{
              flex: 1,
              minWidth: 0,
              display: 'flex',
              flexDirection: 'column',
              border: '1px solid var(--border-color)',
              borderRadius: 6,
              overflow: 'hidden',
            }}
          >
            {selectedPreset ? (
              <>
                <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--border-color)' }}>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 4 }}>
                    Название вида
                  </div>
                  <Input
                    size="small"
                    maxLength={64}
                    value={selectedPreset.label}
                    onChange={(e) => handleRenamePreset(selectedPreset.id, e.target.value)}
                    placeholder="Например: Рабочий"
                    status={!selectedPreset.label?.trim() ? 'error' : undefined}
                  />

                  {blocks.length > 0 && (
                    <div style={{ marginTop: 8 }}>
                      <div style={{ fontSize: 11, color: 'var(--text-secondary)', marginBottom: 4 }}>
                        Быстро добавить или убрать блоком:
                      </div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                        {blocks.map((block, bIdx) => {
                          const bKeys = block.keys || [];
                          const bColor = getBlockColor(block, bIdx);
                          const inCount = bKeys.filter((k) => selectedColSet.has(k)).length;
                          const allIn = bKeys.length > 0 && inCount === bKeys.length;
                          const someIn = inCount > 0 && inCount < bKeys.length;
                          return (
                            <button
                              key={block.id}
                              type="button"
                              disabled={bKeys.length === 0}
                              onClick={() => handleTogglePresetBlock(selectedPreset.id, bKeys)}
                              style={{
                                display: 'inline-flex',
                                alignItems: 'center',
                                gap: 5,
                                border: allIn
                                  ? `1px solid ${bColor}`
                                  : '1px solid var(--border-color)',
                                background: allIn
                                  ? hexToTintRgba(bColor, 0.1)
                                  : someIn
                                    ? 'var(--table-header-bg)'
                                    : 'transparent',
                                color: allIn ? bColor : 'var(--text-color)',
                                borderRadius: 4,
                                padding: '2px 7px',
                                fontSize: 11.5,
                                fontWeight: allIn ? 600 : 400,
                                cursor: bKeys.length > 0 ? 'pointer' : 'not-allowed',
                                opacity: bKeys.length > 0 ? 1 : 0.45,
                              }}
                            >
                              <span
                                style={{
                                  width: 7,
                                  height: 7,
                                  borderRadius: '50%',
                                  backgroundColor: bColor,
                                  flexShrink: 0,
                                }}
                              />
                              <span>
                                {block.label} {someIn ? `(${inCount}/${bKeys.length})` : `(${bKeys.length})`}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}>
                    <Input
                      size="small"
                      allowClear
                      value={presetColSearch}
                      onChange={(e) => setPresetColSearch(e.target.value)}
                      placeholder="Поиск столбца..."
                      style={{ flex: 1 }}
                    />
                    <span
                      style={{
                        fontSize: 12,
                        color: 'var(--text-secondary)',
                        fontVariantNumeric: 'tabular-nums',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {selectedColSet.size} из {allColumnsMeta.length}
                    </span>
                    <Button
                      type="link"
                      size="small"
                      style={{ padding: 0, fontSize: 12 }}
                      onClick={() =>
                        handleSetPresetColumns(
                          selectedPreset.id,
                          selectedColSet.size === allColumnsMeta.length
                            ? []
                            : allColumnsMeta.map((c) => c.key)
                        )
                      }
                    >
                      {selectedColSet.size === allColumnsMeta.length ? 'Снять все' : 'Выбрать все'}
                    </Button>
                  </div>
                </div>

                <div style={{ flex: 1, overflowY: 'auto', padding: '6px 10px' }}>
                  {filteredCols.map((col) => {
                    const checked = selectedColSet.has(col.key);
                    return (
                      <div
                        key={col.key}
                        onClick={() => handleTogglePresetColumn(selectedPreset.id, col.key)}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 8,
                          padding: '5px 6px',
                          borderRadius: 4,
                          cursor: 'pointer',
                          userSelect: 'none',
                        }}
                      >
                        <Checkbox
                          checked={checked}
                          onClick={(e) => e.stopPropagation()}
                          onChange={() => handleTogglePresetColumn(selectedPreset.id, col.key)}
                        />
                        <span style={{ fontSize: 13, color: 'var(--text-color)' }}>{col.label}</span>
                      </div>
                    );
                  })}
                </div>
              </>
            ) : (
              <div
                style={{
                  flex: 1,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: 'var(--text-secondary)',
                  fontSize: 13,
                }}
              >
                Выберите вид слева или добавьте новый
              </div>
            )}
          </div>
        </div>
      );
    };

    const footerContent = hasViewTabs ? (
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
        <div>
          {onResetViewConfig && (
            <Popconfirm
              title="Сбросить блоки и виды по умолчанию для всех пользователей?"
              okText="Сбросить"
              cancelText="Отмена"
              onConfirm={onResetViewConfig}
            >
              <Button size="small" icon={<UndoOutlined />} disabled={savingViewConfig}>
                Сбросить блоки и виды
              </Button>
            </Popconfirm>
          )}
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <Button onClick={onClose} disabled={savingViewConfig}>
            Отмена
          </Button>
          <Button type="primary" onClick={handleModalOk} loading={savingViewConfig}>
            Применить
          </Button>
        </div>
      </div>
    ) : undefined;

    return (
      <Modal
        title={hasViewTabs ? 'Настройка столбцов, блоков и видов' : 'Настройка столбцов'}
        open={visible}
        onCancel={onClose}
        onOk={handleModalOk}
        okText="Применить"
        cancelText="Отмена"
        confirmLoading={savingViewConfig}
        footer={footerContent}
        width={hasViewTabs ? 740 : 480}
        data-testid="columns-settings-modal"
        destroyOnClose
      >
        {hasViewTabs ? (
          <Tabs
            activeKey={activeTab}
            onChange={setActiveTab}
            size="small"
            items={[
              {
                key: 'columns',
                label: 'Столбцы',
                children: renderColumnsTab(),
              },
              {
                key: 'blocks',
                label: `Блоки (${(viewConfigDraft?.blocks || []).length})`,
                children: renderBlocksTab(),
              },
              {
                key: 'presets',
                label: `Виды (${(viewConfigDraft?.presets || []).length})`,
                children: renderPresetsTab(),
              },
            ]}
          />
        ) : (
          renderColumnsTab()
        )}
      </Modal>
    );
  }
);

export default ColumnSettingsModal;
