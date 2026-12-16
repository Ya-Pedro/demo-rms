import React, { useState, useEffect, useCallback, forwardRef, useImperativeHandle } from 'react';
import { Space, Tour, Typography, theme } from 'antd';
import {
  CommentOutlined,
  EditOutlined,
  FileTextOutlined,
  FilterOutlined,
  HistoryOutlined,
  PlusOutlined,
  QuestionCircleOutlined,
  ReloadOutlined,
  SettingOutlined,
  UserSwitchOutlined,
} from '@ant-design/icons';

const { Text, Paragraph } = Typography;

const RecruiterTour = forwardRef(function RecruiterTour({ user, onComplete }, ref) {
  const { token } = theme.useToken();
  const [open, setOpen] = useState(false);

  const makeStep = useCallback(
    (selector, icon, titleText, description) => ({
      target: () => document.querySelector(`[data-tour="${selector}"]`) ?? null,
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
      'create-btn',
      <PlusOutlined />,
      'Создание заявки',
      'Здесь вы создаёте новую заявку на подбор. Заполните должность, проект, даты и параметры поиска.'
    ),
    makeStep(
      'reset-filters-btn',
      <FilterOutlined />,
      'Фильтры, сортировка и сброс',
      'Используйте фильтры и сортировки прямо в заголовках столбцов (ширину столбцов можно менять перетаскиванием границы). Эта кнопка сбрасывает все активные фильтры и сортировки.'
    ),
    makeStep(
      'column-settings-btn',
      <SettingOutlined />,
      'Настройка столбцов',
      'Позволяет закрепить нужные столбцы слева, чтобы они оставались видимыми при горизонтальной прокрутке таблицы.'
    ),
    makeStep(
      'report-btn',
      <FileTextOutlined />,
      'Еженедельный отчёт',
      'Внесение показателей воронки за неделю и быстрая фиксация или обновление финалиста (этапы, закрытие вакансии, причины отказа) прямо внутри окна отчёта.'
    ),
    makeStep(
      'edit-btn',
      <EditOutlined />,
      'Редактирование вакансии',
      'Изменение статуса вакансии (Открыта ↔ Hold, Отмена) и её параметров. Закрытие вакансии, этапы кандидата, причины отказа, источник, город и доход вносятся через «Отчёт → Кандидат».'
    ),
    makeStep(
      'comment-btn',
      <CommentOutlined />,
      'Быстрый комментарий',
      'Открывает быстрое редактирование комментария по вакансии без открытия полной карточки.'
    ),
    makeStep(
      'history-btn',
      <HistoryOutlined />,
      'История изменений и кандидаты',
      'Показывает полную историю правок «Было → Стало», поиск по истории и отдельную вкладку «Кандидаты» со всеми финалистами и офферами по вакансии.'
    ),
    makeStep(
      'delegate-btn',
      <UserSwitchOutlined />,
      'Делегирование вакансии',
      'Временная передача доступа к вашей вакансии другому рекрутеру на выбранный период (например, на время отпуска).'
    ),
    makeStep(
      'reload-btn',
      <ReloadOutlined />,
      'Обновление данных',
      'Загружает актуальные данные из базы без перезагрузки страницы.'
    ),
    makeStep(
      'tour-btn',
      <QuestionCircleOutlined />,
      'Обучение завершено',
      'Нажмите эту кнопку в любой момент, чтобы снова посмотреть обучение по вкладке «Вакансии».'
    ),
  ];

  useEffect(() => {
    if (!user) return;
    if (user.role !== 'recruiter') return;
    if (user.is_temporary_password !== false) return;
    if (user.is_vacancies_tour_completed !== false) return;

    setOpen(true);
  }, [user]);

  const start = useCallback(() => setOpen(true), []);

  useEffect(() => {
    if (!open) return;
    const block = (e) => {
      if (e.target.closest('[data-tour]')) {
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

export default RecruiterTour;
