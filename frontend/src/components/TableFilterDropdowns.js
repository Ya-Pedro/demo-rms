import React from 'react';
import { Button, Checkbox, DatePicker, Input, Space } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import customParseFormat from 'dayjs/plugin/customParseFormat';

dayjs.extend(customParseFormat);

const getPopupContainer = () => document.body;

export const parseFilterDate = (str) => {
  if (!str) return null;
  const s = String(str).trim();
  if (!s) return null;
  const iso = dayjs(s, 'YYYY-MM-DD', true);
  if (iso.isValid()) return iso;
  const dmy2 = dayjs(s, 'DD.MM.YY', true);
  if (dmy2.isValid()) return dmy2;
  const dmy4 = dayjs(s, 'DD.MM.YYYY', true);
  if (dmy4.isValid()) return dmy4;
  return null;
};

/**
 * Date range filter dropdown with "Только пустые (без даты)" support.
 */
export const DateRangeFilterDropdown = ({ setSelectedKeys, selectedKeys, confirm, clearFilters }) => {
  const isEmptySelected = selectedKeys?.[0] === 'empty' || selectedKeys?.[0] === '__empty__';

  const parseRange = (keys) => {
    if (!keys || keys.length === 0 || isEmptySelected) return [null, null];
    const [from, to] = String(keys[0] || '').split('|');
    return [parseFilterDate(from), parseFilterDate(to)];
  };

  const handleCheckboxChange = (e) => {
    setSelectedKeys(e.target.checked ? ['empty'] : []);
  };

  const handleDateChange = (dates) => {
    if (dates && (dates[0] || dates[1])) {
      const f = dates[0] ? dates[0].format('YYYY-MM-DD') : '';
      const t = dates[1] ? dates[1].format('YYYY-MM-DD') : '';
      setSelectedKeys([`${f}|${t}`]);
    } else {
      setSelectedKeys([]);
    }
  };

  return (
    <div style={{ padding: '12px 16px', minWidth: 280 }}>
      <div style={{ marginBottom: 8, fontWeight: 500, fontSize: 13, color: 'var(--text-color)' }}>
        Выберите период
      </div>
      <DatePicker.RangePicker
        format="DD.MM.YYYY"
        placeholder={['Дата от', 'Дата до']}
        value={parseRange(selectedKeys)}
        disabled={isEmptySelected}
        allowEmpty={[true, true]}
        getPopupContainer={getPopupContainer}
        style={{ width: '100%', marginBottom: 10 }}
        onChange={handleDateChange}
        allowClear
      />
      <div style={{ marginBottom: 12 }}>
        <Checkbox checked={isEmptySelected} onChange={handleCheckboxChange}>
          <span
            style={{
              fontSize: 13,
              color: isEmptySelected ? '#1677ff' : 'inherit',
              fontWeight: isEmptySelected ? 600 : 400,
            }}
          >
            Только пустые (без даты)
          </span>
        </Checkbox>
      </div>
      <Space>
        <Button type="primary" onClick={() => confirm()} size="small" style={{ width: 80 }}>
          Найти
        </Button>
        <Button onClick={() => { clearFilters?.(); confirm(); }} size="small" style={{ width: 80 }}>
          Сброс
        </Button>
      </Space>
    </div>
  );
};

const EmptyAwareInputFilterDropdown = ({
  setSelectedKeys,
  selectedKeys,
  confirm,
  clearFilters,
  placeholder = 'Поиск...',
  inputType,
  inputWidth = 188,
  buttonWidth = 90,
}) => {
  const isEmptySelected = selectedKeys?.[0] === '__empty__';

  return (
    <div style={{ padding: 8 }}>
      <Input
        type={inputType}
        autoFocus
        disabled={isEmptySelected}
        placeholder={placeholder}
        value={isEmptySelected ? '' : (selectedKeys?.[0] ?? '')}
        onChange={e => setSelectedKeys(e.target.value !== '' ? [e.target.value] : [])}
        onPressEnter={() => confirm()}
        style={{ width: inputWidth, marginBottom: 8, display: 'block' }}
      />
      <div style={{ marginBottom: 8 }}>
        <Checkbox
          checked={isEmptySelected}
          onChange={e => setSelectedKeys(e.target.checked ? ['__empty__'] : [])}
        >
          <span
            style={{
              fontSize: 12,
              color: isEmptySelected ? '#1677ff' : 'inherit',
              fontWeight: isEmptySelected ? 600 : 400,
            }}
          >
            Только пустые
          </span>
        </Checkbox>
      </div>
      <Space>
        <Button type="primary" onClick={() => confirm()} size="small" style={{ width: buttonWidth }}>
          Найти
        </Button>
        <Button
          onClick={() => { clearFilters?.(); confirm(); }}
          size="small"
          style={{ width: buttonWidth }}
        >
          Сброс
        </Button>
      </Space>
    </div>
  );
};

export const createDateFilterDropdown = () => ({
  filterDropdown: (props) => <DateRangeFilterDropdown {...props} />,
  filterDropdownProps: { getPopupContainer },
});

export const createTextFilterDropdown = ({ width = 188, buttonWidth = 90, showSearchIcon = false } = {}) => ({
  filterDropdown: (props) => (
    <EmptyAwareInputFilterDropdown
      {...props}
      placeholder="Поиск..."
      inputWidth={width}
      buttonWidth={buttonWidth}
    />
  ),
  filterDropdownProps: { getPopupContainer },
  ...(showSearchIcon ? { filterIcon: filtered => <SearchOutlined style={{ color: filtered ? '#1890ff' : undefined }} /> } : {}),
});

export const createNumberFilterDropdown = ({
  width = 188,
  buttonWidth = 90,
  placeholder = 'Число...',
  inputType,
  showSearchIcon = false,
} = {}) => ({
  filterDropdown: (props) => (
    <EmptyAwareInputFilterDropdown
      {...props}
      placeholder={placeholder}
      inputType={inputType}
      inputWidth={width}
      buttonWidth={buttonWidth}
    />
  ),
  filterDropdownProps: { getPopupContainer },
  ...(showSearchIcon ? { filterIcon: filtered => <SearchOutlined style={{ color: filtered ? '#1890ff' : undefined }} /> } : {}),
});

/**
 * Builds Ant Design column `filters` array from backend interdependent facet options.
 * When `facet` is loaded, only matching values (plus `Без указания` if present) are shown.
 * Any currently-checked values remain visible so the user can always uncheck them.
 */
export const buildFacetColumnFilters = ({
  facet,
  fallbackItems = [],
  excludeIds = [],
  selectedValues = [],
  emptyValue = 0,
  emptyLabel = 'Без указания',
  alwaysShowEmpty = false,
}) => {
  const excludedSet = new Set(excludeIds || []);
  const selected = Array.isArray(selectedValues) ? selectedValues : [];

  if (!facet) {
    return [
      ...(fallbackItems || [])
        .filter(d => !excludedSet.has(d.id))
        .map(d => ({ text: d.value, value: d.id })),
      { text: emptyLabel, value: emptyValue },
    ];
  }

  const list = (facet.items || []).filter(d => !excludedSet.has(d.id));
  const seen = new Set(list.map(d => d.id));
  const fallbackMap = new Map((fallbackItems || []).map(d => [d.id, d.value]));

  for (const sel of selected) {
    if (sel !== emptyValue && !seen.has(sel) && !excludedSet.has(sel)) {
      list.push({ id: sel, value: fallbackMap.get(sel) ?? String(sel) });
      seen.add(sel);
    }
  }

  const filters = list.map(d => ({ text: d.value, value: d.id }));
  if (alwaysShowEmpty || facet.has_empty || selected.includes(emptyValue)) {
    filters.push({ text: emptyLabel, value: emptyValue });
  }
  return filters;
};
