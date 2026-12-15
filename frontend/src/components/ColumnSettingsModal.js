import React, { useCallback, useRef, useState } from 'react';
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
  getGroupColor = null,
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
    const accentColor = getGroupColor ? getGroupColor(col.key) : null;
    if (!handleResize && !accentColor) return col;
    return {
      ...col,
      onHeaderCell: (c) => ({
        ...(handleResize ? { width: c.width, onResize: (width) => handleResize(col.key, width) } : {}),
        ...(accentColor ? { accentColor } : {}),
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

export const ResizableHeaderCell = (props) => {
  const { onResize, width, accentColor, onClick, ...restProps } = props;
  const [hovered, setHovered] = useState(false);
  const suppressClickRef = useRef(false);

  const accentStyle = accentColor
    ? { boxShadow: `inset 0 3px 0 0 ${accentColor}` }
    : {};

  if (!width) {
    return (
      <th
        {...restProps}
        style={{ ...restProps.style, ...accentStyle }}
        onClick={onClick}
      />
    );
  }

  const isSticky =
    restProps.style?.position === 'sticky' ||
    (restProps.className && restProps.className.includes('ant-table-cell-fix'));

  const cellStyle = {
    ...restProps.style,
    ...accentStyle,
    position: isSticky ? restProps.style?.position || 'sticky' : 'relative',
  };

  const handleHeaderClick = (e) => {
    if (suppressClickRef.current) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (onClick) onClick(e);
  };

  return (
    <th {...restProps} style={cellStyle} onClick={handleHeaderClick}>
      {restProps.children}
      <div
        style={{
          position: 'absolute',
          right: 0,
          top: 0,
          width: 8,
          height: '100%',
          cursor: 'col-resize',
          zIndex: 10,
          transition: 'background 0.2s',
          background: hovered ? 'rgba(0, 80, 179, 0.3)' : 'transparent',
        }}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        onClick={(e) => {
          e.stopPropagation();
        }}
        onMouseDown={(e) => {
          e.preventDefault();
          e.stopPropagation();
          suppressClickRef.current = true;
          const startX = e.clientX;
          const startWidth = width;

          const handleMouseMove = (moveEvent) => {
            const newWidth = Math.min(800, Math.max(80, startWidth + (moveEvent.clientX - startX)));
            onResize(newWidth);
          };

          const handleMouseUp = () => {
            document.removeEventListener('mousemove', handleMouseMove);
            document.removeEventListener('mouseup', handleMouseUp);
            setTimeout(() => {
              suppressClickRef.current = false;
            }, 0);
          };

          document.addEventListener('mousemove', handleMouseMove);
          document.addEventListener('mouseup', handleMouseUp);
        }}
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
