import React, { useCallback, useRef } from 'react';
import { Button, Checkbox, Modal, Tag, Tooltip } from 'antd';
import { ArrowDownOutlined, ArrowUpOutlined, PushpinOutlined } from '@ant-design/icons';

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
    if (!col.key || col.hideInSetting || !handleResize) return col;
    return {
      ...col,
      onHeaderCell: (c) => ({
        width: c.width,
        onResize: (width) => handleResize(col.key, width),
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
  const { onResize, width, onClick, className, ...restProps } = props;
  const suppressClickRef = useRef(false);

  if (!width || !onResize) {
    return <th {...restProps} className={className} onClick={onClick} />;
  }

  const mergedClassName = className ? `${className} rms-resizable-th` : 'rms-resizable-th';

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
    <th {...restProps} className={mergedClassName} onClick={handleHeaderClick}>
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

const ColumnSettingsModal = React.memo(
  ({ visible, onClose, onApply, localOrder, setLocalOrder, showReorder }) => {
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

    return (
      <Modal
        title="Настройка столбцов"
        open={visible}
        onCancel={onClose}
        onOk={onApply}
        okText="Применить"
        cancelText="Отмена"
        width={480}
        data-testid="columns-settings-modal"
        destroyOnClose
      >
        <div style={{ maxHeight: 450, overflowY: 'auto' }}>
          {localOrder.map((item, idx) => {
            const pinned = item.fixed && item.fixed !== 'none';
            return (
              <div
                key={item.key}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  padding: '5px 4px',
                  borderBottom: '1px solid #f0f0f0',
                  background: pinned ? '#f6ffed' : undefined,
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
                    whiteSpace: 'normal',
                    lineHeight: '1.2',
                    fontSize: 13,
                    fontWeight: pinned ? 500 : 400,
                    color: pinned ? PIN_COLOR[item.fixed] : undefined,
                  }}
                >
                  {item.label}
                </span>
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
      </Modal>
    );
  }
);

export default ColumnSettingsModal;
