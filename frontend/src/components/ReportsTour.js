import React, { useState, useEffect, useCallback, forwardRef, useImperativeHandle } from 'react';
import { Space, Tour, Typography, theme } from 'antd';
import {
  CalendarOutlined,
  CheckSquareOutlined,
  ClearOutlined,
  DownloadOutlined,
  QuestionCircleOutlined,
  ReloadOutlined,
  SettingOutlined,
  TableOutlined,
} from '@ant-design/icons';

const { Text, Paragraph } = Typography;

const ReportsTour = forwardRef(function ReportsTour({ user, onComplete }, ref) {
  const { token } = theme.useToken();
  const [open, setOpen] = useState(false);

  const makeStep = useCallback(
    (selector, icon, titleText, description) => ({
      target: () => document.querySelector(`[data-tour-reports="${selector}"]`) ?? null,
      title: (
        <Space size={6} align="center">
          <span style={{ color: token.colorPrimary, display: 'inline-flex' }}>{icon}</span>
          <Text strong style={{ fontSize: 14 }}>{titleText}</Text>
        </Space>
      ),
      description: (
        <Paragraph style={{ margin: 0, fontSize: 13, color: token.colorTextSecondary, lineHeight: '1.6' }}>
          {description}
        </Paragraph>
      ),
    }),
    [token.colorPrimary, token.colorTextSecondary]
  );

  const steps = [
    makeStep(
      'filters',
      <CalendarOutlined />,
      'Фильтрация по периоду и ID',
      'Выберите год, месяц, конкретную неделю или произвольный диапазон дат, а также ищите по ID вакансии. Для применения нажмите «Применить».'
    ),
    makeStep(
      'only-active',
      <CheckSquareOutlined />,
      'Только с движениями за период',
      'Оставляет в таблице только те вакансии, по которым за выбранный период сдавались еженедельные отчёты или менялись показатели воронки.'
    ),
    makeStep(
      'reset-btn',
      <ClearOutlined />,
      'Сбросить всё',
      'Мгновенно очищает верхние фильтры периода, поиск по ID, галочку «Только с движениями» и все фильтры столбцов.'
    ),
    makeStep(
      'reload-btn',
      <ReloadOutlined />,
      'Обновление таблицы',
      'Перезагружает таблицу отчётов и фасетные фильтры с сервера без перезагрузки страницы.'
    ),
    makeStep(
      'export-btn',
      <DownloadOutlined />,
      'Экспорт в Excel',
      'Выгружает отчёты в Excel за выбранный период (текущий фильтр на экране, неделя, месяц, год, всё время или свои даты), учитывая галочку движений, фильтры и сортировку.'
    ),
    makeStep(
      'column-settings-btn',
      <SettingOutlined />,
      'Закрепление столбцов',
      'Позволяет закрепить нужные столбцы слева таблицы — они остаются зафиксированными на экране при горизонтальной прокрутке в любую сторону.'
    ),
    makeStep(
      'table',
      <TableOutlined />,
      'Таблица отчётов и фильтры столбцов',
      'Без фильтра периода цифры в воронке — сумма за всё время. При выборе периода отображается срез состояния и движения за период. В шапке колонок доступны поиск, сортировка и изменение ширины.'
    ),
    makeStep(
      'tour-btn',
      <QuestionCircleOutlined />,
      'Обучение завершено',
      'Нажмите эту кнопку в любой момент, чтобы снова открыть обучение по вкладке «Отчёты».'
    ),
  ];

  useEffect(() => {
    if (!user) return;
    if (user.role !== 'recruiter') return;
    if (user.is_temporary_password !== false) return;
    if (user.is_reports_tour_completed !== false) return;

    setOpen(true);
  }, [user]);

  const start = useCallback(() => setOpen(true), []);

  useEffect(() => {
    if (!open) return;
    const block = (e) => {
      if (e.target.closest('[data-tour-reports]')) {
        e.stopPropagation();
        e.preventDefault();
      }
    };
    document.addEventListener('click', block, true);
    return () => document.removeEventListener('click', block, true);
  }, [open]);

  const handleClose = useCallback(() => {
    setOpen(false);
    if (typeof onComplete === 'function') onComplete();
  }, [onComplete]);

  useImperativeHandle(ref, () => ({ start }), [start]);

  return (
    <Tour
      open={open}
      onClose={handleClose}
      onFinish={handleClose}
      steps={steps}
      scrollIntoViewOptions={{ behavior: 'smooth', block: 'center' }}
      indicatorsRender={(current, total) => (
        <Text type="secondary" style={{ fontSize: 12 }}>{current + 1} / {total}</Text>
      )}
    />
  );
});

export default ReportsTour;
