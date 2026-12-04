import React, { useCallback, useEffect, useRef, useState } from 'react';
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

const EventsTour = ({ user, open, activeTab, onClose, onStepChange }) => {
  const { token } = theme.useToken();
  const [stepIdx, setStepIdx] = useState(0);
  const switchTimerRef = useRef(null);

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
      'hist-changes-col',
      <FileSearchOutlined />,
      'Подробные изменения «Было → Стало»',
      'В столбце «Изменения» все правки показаны по полям (Было → Стало), а в соседних столбцах сохранены статус и кандидат на момент события.'
    ),
    makeStep(
      'tour-btn',
      <QuestionCircleOutlined />,
      'Обучение завершено',
      'Вы всегда можете открыть этот обзор повторно, нажав на кнопку со знаком вопроса.'
    ),
  ];

  const syncTargetPosition = useCallback((idx) => {
    const selectors = [
      'tabs',
      'summary',
      'cand-filters',
      'cand-table',
      'add-btn',
      'export-btn',
      'hist-filters',
      'hist-changes-col',
      'tour-btn',
    ];
    const sel = selectors[idx];
    if (!sel) return;
    setTimeout(() => {
      const el = document.querySelector(`[data-tour-events="${sel}"]`);
      if (el && sel === 'hist-changes-col') {
        try {
          el.scrollIntoView({ behavior: 'auto', inline: 'end', block: 'center' });
        } catch {
          // ignore
        }
      }
      window.dispatchEvent(new Event('resize'));
    }, 60);
  }, []);

  useEffect(() => {
    if (!open) {
      if (switchTimerRef.current) clearTimeout(switchTimerRef.current);
      return;
    }
    setStepIdx(0);
    onStepChange?.('candidates');
    syncTargetPosition(0);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => {
    if (switchTimerRef.current) clearTimeout(switchTimerRef.current);
  }, []);

  const handleStepChange = useCallback(
    (nextStep) => {
      const targetTab = nextStep >= 6 && nextStep <= 7 ? 'history' : 'candidates';
      if (switchTimerRef.current) clearTimeout(switchTimerRef.current);

      if (targetTab !== activeTab) {
        onStepChange?.(targetTab);
        switchTimerRef.current = setTimeout(() => {
          setStepIdx(nextStep);
          syncTargetPosition(nextStep);
        }, 70);
      } else {
        setStepIdx(nextStep);
        syncTargetPosition(nextStep);
      }
    },
    [activeTab, onStepChange, syncTargetPosition]
  );

  const handleClose = useCallback(() => {
    if (switchTimerRef.current) clearTimeout(switchTimerRef.current);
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
      current={stepIdx}
      onClose={handleClose}
      onFinish={handleClose}
      onChange={handleStepChange}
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
