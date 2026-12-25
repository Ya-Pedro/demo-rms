import React, { useContext } from 'react';
import { Tag } from 'antd';
import { ThemeContext } from '../App';

// Единая цветовая палитра статусов вакансий и этапов кандидатов
// Синхронизирована 1-в-1 с вкладкой «Вакансии» (VacancyTable.js / App.css --row-*)
export const VACANCY_STATUS_TONE_KEY = {
  'Открыта':                  'open',
  'Преоффер':                 'beige',
  'Согласование фин условий': 'beige',
  'Проверка СБ':              'beige',
  'Проверка сб':              'beige',
  'Оффер':                    'lgreen',
  'Оффер принят':             'lgreen',
  'Подготовка документов':    'lgreen',
  'Выход':                    'lgreen',
  'Закрыта':                  'green',
  'Hold':                     'blue',
  'Отмена':                   'red',
  'Отказ от оффера':          'red',
  'Отказ финалисту':          'red',
  'Отказ / снят':             'red',
  'Отказ кандидату':          'red',
};

export const getVacancyStatusTagStyle = (statusLabel, isDarkMode) => {
  const tone = VACANCY_STATUS_TONE_KEY[statusLabel];
  switch (tone) {
    case 'open':
      return {
        background: 'var(--row-open)',
        color: 'var(--text-color)',
        border: '1px solid var(--border-color)',
      };
    case 'beige':
      return {
        background: 'var(--row-beige)',
        color: isDarkMode ? '#f3d5a5' : '#7c5319',
        border: `1px solid ${isDarkMode ? '#4a3d2b' : '#e6cfa8'}`,
      };
    case 'lgreen':
      return {
        background: 'var(--row-lgreen)',
        color: isDarkMode ? '#a5d6a7' : '#2e6b34',
        border: `1px solid ${isDarkMode ? '#2c4732' : '#c5e1c7'}`,
      };
    case 'green':
      return {
        background: 'var(--row-green)',
        color: isDarkMode ? '#81c784' : '#1b5e20',
        border: `1px solid ${isDarkMode ? '#2e5938' : '#81c784'}`,
      };
    case 'blue':
      return {
        background: 'var(--row-blue)',
        color: isDarkMode ? '#90caf9' : '#1565c0',
        border: `1px solid ${isDarkMode ? '#2b405c' : '#90caf9'}`,
      };
    case 'red':
      return {
        background: 'var(--row-red)',
        color: isDarkMode ? '#ef9a9a' : '#b71c1c',
        border: `1px solid ${isDarkMode ? '#592a2c' : '#ef9a9a'}`,
      };
    default:
      return {
        background: 'var(--table-header-bg)',
        color: 'var(--text-secondary)',
        border: '1px solid var(--border-color)',
      };
  }
};

export default function VacancyStatusTag({ status, fontSize = 12, style }) {
  const { isDarkMode } = useContext(ThemeContext);
  if (!status) return null;
  return (
    <Tag
      style={{
        margin: 0,
        fontSize,
        fontWeight: 500,
        ...getVacancyStatusTagStyle(status, isDarkMode),
        ...style,
      }}
    >
      {status}
    </Tag>
  );
}
