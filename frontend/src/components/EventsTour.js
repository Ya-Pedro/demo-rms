import React, { useCallback } from 'react';
import { Space, Tour, Typography, theme } from 'antd';
import {
  BarChartOutlined,
  DownloadOutlined,
  FileSearchOutlined,
  FilterOutlined,
  PlusOutlined,
  QuestionCircleOutlined,
  SearchOutlined,
  SwapOutlined,
  TeamOutlined,
} from '@ant-design/icons';

const { Text, Paragraph } = Typography;

const getTourStorageKey = (userId) => `rms_events_tour_completed_u_${userId || 'anon'}`;

const EventsTour = ({ user, open, onClose, onStepChange }) => {
  const { token } = theme.useToken();

  const makeStep = useCallback(
    (selector, icon, titleText, description) => ({
      target: () => document.querySelector(`[data-tour-events="${selector}"]`) ?? null,
      title: (
        <Space size={6} align="center">
          <span style={{ color: token.colorPrimary, display: 'inline-flex' }}>{icon}</span>
          <Text strong style={{ fontSize: 14 }}>
            {titleText}
          </Text>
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
      'tabs',
      <SwapOutlined />,
      'Два режима просмотра',
      'Переключайтесь между списком финалистов/офферов и сквозным журналом всех событий по доступным вам вакансиям.'
    ),
    makeStep(
      'summary',
      <BarChartOutlined />,
      'Сводка по этапам',
      'Показывает количество событий по вашим кандидатам и вакансиям. Нажмите на любую карточку, чтобы быстро отфильтровать таблицу.'
    ),
    makeStep(
      'cand-filters',
      <FilterOutlined />,
      'Поиск и фильтры финалистов',
      'Фильтруйте по ФИО кандидата, вакансии, проекту, этапу, рекрутеру, причине отказа и диапазону дат.'
    ),
    makeStep(
      'cand-table',
      <TeamOutlined />,
      'Таблица финалистов и офферов',
      'Каждый кандидат хранится отдельной строкой — при появлении нового финалиста прошлые офферы и отказы не затираются. По иконке часов открывается история вакансии.'
    ),
    makeStep(
      'add-btn',
      <PlusOutlined />,
      'Добавить кандидата',
      'Фиксация финалиста или оффера вручную с указанием ответственного рекрутера и возможностью сразу обновить карточку вакансии.'
    ),
    makeStep(
      'export-btn',
      <DownloadOutlined />,
      'Выгрузка в Excel',
      'Экспортирует текущую активную вкладку в Excel с учётом всех применённых фильтров.'
    ),
    makeStep(
      'hist-filters',
      <SearchOutlined />,
      'Фильтры журнала событий',
      'На вкладке «Журнал событий» доступен сквозной поиск сразу по всем вашим вакансиям: по фамилии кандидата, типу события, статусу и датам.'
    ),
    makeStep(
      'hist-table',
      <FileSearchOutlined />,
      'Подробные изменения «Было → Стало»',
      'В каждом событии сохранены статус, кандидат и рекрутер на момент изменения, а все отличия показаны в таблице по полям.'
    ),
    makeStep(
      'tour-btn',
      <QuestionCircleOutlined />,
      'Обучение завершено',
      'Вы всегда можете открыть этот обзор повторно, нажав на кнопку со знаком вопроса.'
    ),
  ];

  const handleClose = useCallback(() => {
    try {
      if (user?.id) {
        localStorage.setItem(getTourStorageKey(user.id), '1');
      }
    } catch {
      // ignore
    }
    onClose?.();
  }, [user?.id, onClose]);

  return (
    <Tour
      open={open}
      onClose={handleClose}
      onFinish={handleClose}
      onChange={(current) => {
        if (current >= 6 && current <= 7) {
          onStepChange?.('history');
        } else {
          onStepChange?.('candidates');
        }
      }}
      steps={steps}
      scrollIntoViewOptions={{ behavior: 'smooth', block: 'center' }}
      indicatorsRender={(current, total) => (
        <Text type="secondary" style={{ fontSize: 12 }}>
          {current + 1} / {total}
        </Text>
      )}
    />
  );
};

export { getTourStorageKey };
export default EventsTour;
