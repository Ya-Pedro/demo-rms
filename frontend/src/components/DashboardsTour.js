import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Space, Tour, Typography, theme } from 'antd';
import {
  AppstoreOutlined,
  BarChartOutlined,
  DollarOutlined,
  FilterOutlined,
  FunnelPlotOutlined,
  QuestionCircleOutlined,
  SettingOutlined,
  TeamOutlined,
} from '@ant-design/icons';

const { Text, Paragraph } = Typography;

const getDashboardsTourStorageKey = (userId) =>
  `rms_dashboards_tour_completed_u_${userId || 'anon'}`;

const DashboardsTour = ({ user, open, onClose }) => {
  const { token } = theme.useToken();
  const [stepIdx, setStepIdx] = useState(0);

  const makeStep = useCallback(
    (selector, icon, titleText, description) => ({
      target: () => document.querySelector(`[data-tour-dash="${selector}"]`) ?? null,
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

  const steps = useMemo(
    () => [
      makeStep(
        'filters',
        <FilterOutlined />,
        'Фильтры по вашим вакансиям',
        'На этой вкладке отображается аналитика только по вашим вакансиям (где вы указаны основным или дополнительным рекрутером). Используйте фильтры по периоду, ИТ-роли, уровню, проекту, ИТ-блоку, статусу, источнику найма, типу вакансии, виду занятости и ID — все графики пересчитываются сразу.'
      ),
      makeStep(
        'tabs',
        <AppstoreOutlined />,
        'Разделы дашбордов и «Контроль данных»',
        'Переключайтесь между группами графиков («Все», «Статусы и загрузка», «Воронка и конверсия», «Сроки и структура»). На отдельной подвкладке «Контроль данных» собраны ваши вакансии с незаполненными полями или расхождениями — там их можно быстро дозаполнить.'
      ),
      makeStep(
        'card-recruiter_load',
        <TeamOutlined />,
        'Загрузка и закрытые вакансии',
        'Таблица «Загрузка рекрутеров» показывает вашу текущую нагрузку по статусам (основные, дополнительные и делегированные вакансии). Ниже в таблице «Закрытые вакансии по рекрутерам» учитываются только вакансии, где вы основной рекрутер (без дублирования), с разбивкой по месяцам и кварталам.'
      ),
      makeStep(
        'card-funnel',
        <FunnelPlotOutlined />,
        'Воронка найма и конверсия',
        'Графики воронки, конверсии JO и причин отказов строятся по вашим еженедельным отчётам и карточкам финалистов за выбранный период. У каждого графика есть кнопка «Формула» с подробным описанием расчёта.'
      ),
      makeStep(
        'card-salary',
        <DollarOutlined />,
        'Зарплаты, источники и сроки закрытия',
        'Здесь собраны медианная зарплата (Gross), распределение по источникам найма, типам вакансий и видам занятости, а также динамика среднего срока закрытия в рабочих днях.'
      ),
      makeStep(
        'config-btn',
        <SettingOutlined />,
        'Настройка расположения графиков',
        'Нажмите на значок шестерёнки, чтобы менять порядок карточек и их ширину под свой экран. Раскладка сохраняется автоматически.'
      ),
      makeStep(
        'tour-btn',
        <QuestionCircleOutlined />,
        'Обучение завершено',
        'Вы всегда можете открыть этот обзор повторно, нажав на кнопку со знаком вопроса. На подвкладке «Контроль данных» эта кнопка запускает отдельное обучение по проверкам.'
      ),
    ],
    [makeStep]
  );

  useEffect(() => {
    if (open) {
      setStepIdx(0);
      setTimeout(() => window.dispatchEvent(new Event('resize')), 80);
    }
  }, [open]);

  const handleClose = useCallback(() => {
    try {
      if (user?.id) {
        localStorage.setItem(getDashboardsTourStorageKey(user.id), '1');
      }
    } catch {
      // ignore storage errors
    }
    onClose?.();
  }, [user?.id, onClose]);

  const handleStepChange = useCallback((nextStep) => {
    setStepIdx(nextStep);
    setTimeout(() => window.dispatchEvent(new Event('resize')), 60);
  }, []);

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
        <Space size={4}>
          <BarChartOutlined style={{ fontSize: 12, color: token.colorTextTertiary }} />
          <Text type="secondary" style={{ fontSize: 12 }}>
            {current + 1} / {total}
          </Text>
        </Space>
      )}
    />
  );
};

export { getDashboardsTourStorageKey };
export default DashboardsTour;
