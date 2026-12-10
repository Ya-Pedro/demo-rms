import React, { useEffect, useState } from 'react';
import {
  Modal,
  Form,
  Input,
  InputNumber,
  Select,
  DatePicker,
  Checkbox,
  Row,
  Col,
  Tag,
  Typography,
  message,
  theme,
} from 'antd';
import dayjs from 'dayjs';
import { api } from '../App';

const { Text } = Typography;

export const CANDIDATE_STAGE_OPTIONS = [
  { value: 'Согласование фин условий', label: 'Согласование фин условий' },
  { value: 'Проверка СБ', label: 'Проверка СБ' },
  { value: 'Оффер', label: 'Оффер' },
  { value: 'Оффер принят', label: 'Оффер принят' },
  { value: 'Отказ от оффера', label: 'Отказ от оффера' },
  { value: 'Подготовка документов', label: 'Подготовка документов' },
  { value: 'Выход', label: 'Выход' },
  { value: 'Закрыта', label: 'Закрыта' },
  { value: 'Отказ / снят', label: 'Отказ / снят' },
];

export const getStageTagColor = (stage) => {
  switch (stage) {
    case 'Выход':
    case 'Закрыта':
    case 'Оффер принят':
    case 'Подготовка документов':
      return 'green';
    case 'Оффер':
      return 'blue';
    case 'Согласование фин условий':
    case 'Проверка СБ':
      return 'gold';
    case 'Отказ от оффера':
    case 'Отказ / снят':
      return 'red';
    default:
      return 'default';
  }
};

const parseReasonArray = (val) => {
  if (!val) return [];
  if (Array.isArray(val)) return val.filter(Boolean);
  return String(val)
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
};

const CandidateEventModal = ({
  open,
  onCancel,
  onSaved,
  initialEvent = null,
  presetVacancy = null,
  vacanciesOptions = [],
  recruitersOptions = [],
  sourcesOptions = [],
  rejectionReasonsOptions = [],
  stagesOptions = CANDIDATE_STAGE_OPTIONS,
  currentUser = null,
  defaultEventDate = null,
  defaultRejectionReasons = null,
  fromReport = false,
}) => {
  const { token } = theme.useToken();
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);

  const selectedVacId = Form.useWatch('vacancy_id', form);
  const selectedStage = Form.useWatch('stage', form);

  const isEdit = Boolean(initialEvent?.id);
  const isRejectionStage = (st) => st === 'Отказ от оффера' || st === 'Отказ / снят';
  const showRejectionReason = isRejectionStage(selectedStage);

  const stageItems = (stagesOptions || CANDIDATE_STAGE_OPTIONS).map((s) =>
    typeof s === 'string' ? { value: s, label: s } : s
  );

  const reasonItems = (rejectionReasonsOptions || []).map((r) =>
    typeof r === 'string' ? { value: r, label: r } : r
  );

  useEffect(() => {
    if (!open) return;
    if (initialEvent) {
      form.setFieldsValue({
        vacancy_id: initialEvent.vacancy_id,
        candidate_name: initialEvent.candidate_name,
        candidate_company: initialEvent.candidate_company,
        recommender_name: initialEvent.recommender_name,
        city_text: initialEvent.city_text,
        source_id: initialEvent.source_id,
        salary_gross: initialEvent.salary_gross,
        owner_recruiter_id: initialEvent.owner_recruiter_id,
        stage: initialEvent.stage,
        offer_rejection_reason: parseReasonArray(initialEvent.offer_rejection_reason),
        event_date: initialEvent.event_date ? dayjs(initialEvent.event_date) : dayjs(),
        comment: initialEvent.comment,
        sync_vacancy_card: Boolean(fromReport),
      });
      return;
    }

    const v = presetVacancy || null;
    const defaultOwner =
      currentUser?.role === 'recruiter'
        ? currentUser.id
        : v?.recruiter_id || currentUser?.id || undefined;
    const presetReasons = parseReasonArray(defaultRejectionReasons);

    form.setFieldsValue({
      vacancy_id: v?.id,
      candidate_name: fromReport ? '' : (v?.candidate_name || ''),
      candidate_company: fromReport ? '' : (v?.candidate_company || ''),
      recommender_name: fromReport ? '' : (v?.recommender_name || ''),
      city_text: fromReport ? '' : (v?.city_text || v?.city?.value || ''),
      source_id: fromReport ? undefined : (v?.source_id || undefined),
      salary_gross: fromReport ? undefined : (v?.salary_gross || undefined),
      owner_recruiter_id: defaultOwner,
      stage: presetReasons.length > 0 ? 'Отказ от оффера' : 'Оффер',
      offer_rejection_reason: presetReasons,
      event_date: defaultEventDate ? dayjs(defaultEventDate) : dayjs(),
      comment: '',
      sync_vacancy_card: true,
    });
  }, [open, initialEvent, presetVacancy, currentUser, defaultEventDate, defaultRejectionReasons, fromReport, form]);

  const handleVacancyChange = (vacId) => {
    if (isEdit || presetVacancy) return;
    const vac = vacanciesOptions.find((v) => v.id === vacId);
    if (!vac) return;
    const patch = {};
    if (!form.getFieldValue('owner_recruiter_id')) {
      patch.owner_recruiter_id =
        currentUser?.role === 'recruiter'
          ? currentUser.id
          : vac.recruiter_id || undefined;
    }
    if (!form.getFieldValue('source_id') && vac.source_id) {
      patch.source_id = vac.source_id;
    }
    if (!form.getFieldValue('salary_gross') && vac.salary_gross) {
      patch.salary_gross = vac.salary_gross;
    }
    if (!form.getFieldValue('candidate_company') && vac.candidate_company) {
      patch.candidate_company = vac.candidate_company;
    }
    if (!form.getFieldValue('recommender_name') && vac.recommender_name) {
      patch.recommender_name = vac.recommender_name;
    }
    if (!form.getFieldValue('city_text') && vac.city_text) {
      patch.city_text = vac.city_text;
    }
    if (Object.keys(patch).length > 0) {
      form.setFieldsValue(patch);
    }
  };

  const handleOk = async () => {
    try {
      const values = await form.validateFields();
      setSaving(true);

      const isRejection = isRejectionStage(values.stage);
      const reasons = isRejection ? parseReasonArray(values.offer_rejection_reason) : [];
      const payload = {
        candidate_name: values.candidate_name?.trim(),
        candidate_company: values.candidate_company?.trim() || null,
        recommender_name: values.recommender_name?.trim() || null,
        city_text: values.city_text?.trim() || null,
        source_id: values.source_id ?? null,
        salary_gross: values.salary_gross ?? null,
        owner_recruiter_id: values.owner_recruiter_id ?? null,
        stage: values.stage,
        offer_rejection_reason: reasons.length > 0 ? reasons.join(', ') : null,
        event_date: values.event_date ? values.event_date.format('YYYY-MM-DD') : null,
        comment: values.comment?.trim() || null,
        sync_vacancy_card: Boolean(values.sync_vacancy_card),
      };

      let saved;
      if (isEdit) {
        const res = await api.patch(`/events/candidates/${initialEvent.id}`, payload);
        saved = res.data;
        message.success('Запись обновлена');
      } else {
        const res = await api.post('/events/candidates', {
          vacancy_id: presetVacancy?.id ?? values.vacancy_id,
          ...payload,
        });
        saved = res.data;
        message.success('Кандидат зафиксирован');
      }

      onSaved?.(saved);
      onCancel?.();
    } catch (err) {
      if (err?.errorFields) return;
      message.error(err?.response?.data?.detail || 'Не удалось сохранить запись');
    } finally {
      setSaving(false);
    }
  };

  const activeVac =
    presetVacancy ||
    vacanciesOptions.find((v) => v.id === (selectedVacId ?? initialEvent?.vacancy_id));

  return (
    <Modal
      title={isEdit ? 'Редактирование события' : 'Фиксация финалиста / оффера'}
      open={open}
      onCancel={onCancel}
      onOk={handleOk}
      okText={isEdit ? 'Сохранить' : 'Добавить'}
      cancelText="Отмена"
      confirmLoading={saving}
      width={620}
      destroyOnClose
    >
      {(presetVacancy || isEdit) && (
        <div
          style={{
            marginBottom: 14,
            padding: '8px 12px',
            borderRadius: 6,
            background: token.colorFillAlter,
            border: `1px solid ${token.colorBorderSecondary}`,
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            flexWrap: 'wrap',
          }}
        >
          <Tag style={{ margin: 0 }}>
            {activeVac?.vacancy_id || initialEvent?.vacancy_code || `#${activeVac?.id || initialEvent?.vacancy_id}`}
          </Tag>
          <Text strong style={{ fontSize: 13 }}>
            {activeVac?.position_name || initialEvent?.position_name}
          </Text>
          {(activeVac?.project_name || initialEvent?.project_name) && (
            <Text type="secondary" style={{ fontSize: 12 }}>
              {activeVac?.project_name || initialEvent?.project_name}
            </Text>
          )}
        </div>
      )}

      <Form
        form={form}
        layout="vertical"
        size="middle"
        onValuesChange={(changed) => {
          if ('stage' in changed && !isRejectionStage(changed.stage)) {
            form.setFieldValue('offer_rejection_reason', []);
          }
        }}
      >
        {!presetVacancy && !isEdit && (
          <Form.Item
            name="vacancy_id"
            label="Вакансия"
            rules={[{ required: true, message: 'Выберите вакансию' }]}
          >
            <Select
              showSearch
              optionFilterProp="label"
              placeholder="Выберите вакансию"
              onChange={handleVacancyChange}
              options={(vacanciesOptions || [])
                .filter((v) => v.writable !== false)
                .map((v) => ({
                  value: v.id,
                  label: `${v.vacancy_id ? `[${v.vacancy_id}] ` : ''}${v.position_name}${v.project_name ? ` — ${v.project_name}` : ''}`,
                }))}
            />
          </Form.Item>
        )}

        <Row gutter={12}>
          <Col xs={24} sm={12}>
            <Form.Item
              name="candidate_name"
              label="ФИО кандидата"
              rules={[{ required: true, message: 'Укажите ФИО кандидата' }]}
            >
              <Input placeholder="Например: Иванов Иван" />
            </Form.Item>
          </Col>
          <Col xs={24} sm={12}>
            <Form.Item
              name="stage"
              label="Этап"
              rules={[{ required: true, message: 'Выберите этап' }]}
            >
              <Select options={stageItems} placeholder="Выберите этап" />
            </Form.Item>
          </Col>
        </Row>

        <Row gutter={12}>
          <Col xs={24} sm={12}>
            <Form.Item name="owner_recruiter_id" label="Ответственный рекрутер">
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="Выберите рекрутера"
                options={recruitersOptions.map((r) => ({
                  value: r.id,
                  label: r.full_name,
                }))}
              />
            </Form.Item>
          </Col>
          <Col xs={24} sm={12}>
            <Form.Item name="event_date" label="Дата события">
              <DatePicker format="DD.MM.YYYY" style={{ width: '100%' }} allowClear={false} />
            </Form.Item>
          </Col>
        </Row>

        {showRejectionReason && (
          <Form.Item name="offer_rejection_reason" label="Причина отказа">
            <Select
              mode="tags"
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="Выберите или введите причину"
              options={reasonItems}
            />
          </Form.Item>
        )}

        <Row gutter={12}>
          <Col xs={24} sm={12}>
            <Form.Item name="source_id" label="Источник найма">
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="Источник найма"
                options={sourcesOptions.map((s) => ({ value: s.id, label: s.value }))}
              />
            </Form.Item>
          </Col>
          <Col xs={24} sm={12}>
            <Form.Item name="salary_gross" label="Совокупный доход (Gross)">
              <InputNumber
                min={0}
                step={5000}
                style={{ width: '100%' }}
                formatter={(v) => (v ? `${v}`.replace(/\B(?=(\d{3})+(?!\d))/g, ' ') : '')}
                parser={(v) => (v ? v.replace(/\s/g, '') : '')}
                placeholder="250 000"
              />
            </Form.Item>
          </Col>
        </Row>

        <Row gutter={12}>
          <Col xs={24} sm={12}>
            <Form.Item name="city_text" label="Город">
              <Input placeholder="Например: Москва" />
            </Form.Item>
          </Col>
          <Col xs={24} sm={12}>
            <Form.Item name="recommender_name" label="ФИО рекомендателя">
              <Input placeholder="ФИО рекомендателя" />
            </Form.Item>
          </Col>
        </Row>

        <Form.Item name="candidate_company" label="Компания кандидата">
          <Input placeholder="Откуда кандидат" />
        </Form.Item>

        <Form.Item name="comment" label="Комментарий" style={{ marginBottom: 8 }}>
          <Input.TextArea rows={2} placeholder="Краткие детали по кандидату или офферу" />
        </Form.Item>

        <Form.Item name="sync_vacancy_card" valuePropName="checked" style={{ marginBottom: 0 }}>
          <Checkbox>Обновить карточку вакансии текущим кандидатом и этапом</Checkbox>
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default CandidateEventModal;
