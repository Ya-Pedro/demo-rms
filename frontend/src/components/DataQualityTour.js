import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Space, Tour, Typography, theme } from 'antd';
import {
  CheckSquareOutlined,
  EditOutlined,
  FilterOutlined,
  QuestionCircleOutlined,
  SearchOutlined,
  TableOutlined,
} from '@ant-design/icons';

const { Text, Paragraph } = Typography;

const getDataQualityTourStorageKey = (userId) =>
  `rms_dq_tour_completed_u_${userId || 'anon'}`;

const DataQualityTour = ({ user, open, onClose }) => {
  const { token } = theme.useToken();
  const [stepIdx, setStepIdx] = useState(0);

  const makeStep = useCallback(
    (selector, icon, titleText, description) => ({
      target: () => document.querySelector(`[data-tour-dq="${selector}"]`) ?? null,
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
        'categories',
        <FilterOutlined />,
        'Категории проверок',
        'Здесь собраны проверки только по вашим вакансиям (где вы основной или дополнительный рекрутер) и только те, которые вы можете исправить самостоятельно. Справа показан общий счётчик затронутых вакансий, чекбокс «Скрыть пустые» и кнопка «Свернуть».'
      ),
      makeStep(
        'checks-panel',
        <CheckSquareOutlined />,
        'Список проверок',
        'Сверху каждого столбца отображаются проверки, по которым есть незаполненные поля или ошибки, ниже — проверки без расхождений. Нажмите на любую проверку, чтобы загрузить список вакансий в таблице ниже.'
      ),
      makeStep(
        'table',
        <TableOutlined />,
        'Таблица вакансий и исправление',
        'В столбце «Расхождение» указано, какое поле не заполнено или требует исправления. Нажмите на ID вакансии или иконку редактирования слева, чтобы открыть карточку. В закрытых вакансиях можно заполнить пустые поля и исправить выявленные расхождения — статус, даты и корректно заполненные поля защищены от изменений.'
      ),
      makeStep(
        'search',
        <SearchOutlined />,
        'Поиск внутри проверки',
        'Используйте строку поиска, чтобы быстро найти нужную вакансию по ID, названию или ИТ-блоку. После сохранения изменений строка сразу исчезнет из списка расхождений.'
      ),
      makeStep(
        'tour-btn',
        <QuestionCircleOutlined />,
        'Обучение завершено',
        'Вы всегда можете вернуться к этому обучению, нажав на кнопку со знаком вопроса на подвкладке «Контроль данных».'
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
        localStorage.setItem(getDataQualityTourStorageKey(user.id), '1');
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
          <EditOutlined style={{ fontSize: 12, color: token.colorTextTertiary }} />
          <Text type="secondary" style={{ fontSize: 12 }}>
            {current + 1} / {total}
          </Text>
        </Space>
      )}
    />
  );
};

export { getDataQualityTourStorageKey };
export default DataQualityTour;
