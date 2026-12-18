import React, { useEffect, useRef, useState } from 'react';
import {
  Modal,
  Form,
  Input,
  InputNumber,
  Select,
  DatePicker,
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
  { value: 'Преоффер', label: 'Преоффер' },
  { value: 'Проверка СБ', label: 'Проверка СБ' },
  { value: 'Согласование фин условий', label: 'Согласование фин условий' },
  { value: 'Оффер', label: 'Оффер' },
  { value: 'Оффер принят', label: 'Оффер принят' },
  { value: 'Отказ от оффера', label: 'Отказ от оффера' },
  { value: 'Подготовка документов', label: 'Подготовка документов' },
  { value: 'Выход', label: 'Выход' },
  { value: 'Закрыта', label: 'Закрыта' },
  { value: 'Отказ финалисту', label: 'Отказ финалисту' },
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
    case 'Преоффер':
    case 'Согласование фин условий':
    case 'Проверка СБ':
      return 'gold';
    case 'Отказ от оффера':
    case 'Отказ финалисту':
    case 'Отказ / снят':
      return 'red';
    default:
      return 'default';
  }
};

const parseSingleReason = (val) => {
  if (!val) return undefined;
  if (Array.isArray(val)) {
    const first = val.find((item) => item && String(item).trim());
    return first ? String(first).trim() : undefined;
  }
  const s = String(val).trim();
  return s || undefined;
};

const isInternalTransferSource = (sourcesOptions, srcId) => {
  if (!srcId) return false;
  const src = (sourcesOptions || []).find((s) => s.id === srcId);
  const val = (src?.value || '').trim().toLowerCase();
  return val.includes('внутренний перевод');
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
  internalTransferOptions = [],
  rejectionReasonsOptions = [],
  finalistRejectionReasonsOptions = [],
  stagesOptions = CANDIDATE_STAGE_OPTIONS,
  currentUser = null,
  defaultEventDate = null,
  defaultRejectionReasons = null,
  reportWeek = null,
  fromReport = false,
}) => {
  const { token } = theme.useToken();
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const sourcesRef = useRef(sourcesOptions);
  sourcesRef.current = sourcesOptions;

  const selectedVacId = Form.useWatch('vacancy_id', form);
  const selectedStage = Form.useWatch('stage', form);
  const selectedSourceId = Form.useWatch('source_id', form);

  const isEdit = Boolean(initialEvent?.id);
  const isRecruiter = currentUser?.role === 'recruiter';
  const isOfferRejectionStage = (st) => st === 'Отказ от оффера';
  const isFinalistRejectionStage = (st) =>
    st === 'Отказ финалисту' || st === 'Отказ / снят' || st === 'Отказ кандидату';
  const isRejectionStage = (st) => isOfferRejectionStage(st) || isFinalistRejectionStage(st);
  const showRejectionReason = isRejectionStage(selectedStage);
  const isFinalistRejection = isFinalistRejectionStage(selectedStage);

  const showInternalTransfer = isInternalTransferSource(sourcesOptions, selectedSourceId);

  const stageItems = (stagesOptions || CANDIDATE_STAGE_OPTIONS).map((s) =>
    typeof s === 'string' ? { value: s, label: s } : s
  );

  const offerReasonItems = (rejectionReasonsOptions || []).map((r) =>
    typeof r === 'string' ? { value: r, label: r } : r
  );
  const finalistReasonItems = (finalistRejectionReasonsOptions || []).map((r) =>
    typeof r === 'string' ? { value: r, label: r } : r
  );
  const activeReasonItems = isFinalistRejection ? finalistReasonItems : offerReasonItems;

  const editableVacancySelectOptions = (vacanciesOptions || [])
    .filter((v) => {
      if (isEdit && v.id === initialEvent?.vacancy_id) return true;
      if (v.writable === false) return false;
      if (v.status_name === 'Hold' || v.status_name === 'Отмена') return false;
      return true;
    })
    .map((v) => ({
      value: v.id,
      label: `${v.vacancy_id ? `[${v.vacancy_id}] ` : ''}${v.position_name}${v.project_name ? ` — ${v.project_name}` : ''}`,
    }));

  const showVacancySelect =
    (!presetVacancy && !isEdit) || (isEdit && editableVacancySelectOptions.length > 0);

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
        internal_transfer_id:
          initialEvent.internal_transfer_id ??
          (isInternalTransferSource(sourcesRef.current, initialEvent.source_id)
            ? (presetVacancy?.internal_transfer_id ?? undefined)
            : undefined),
        salary_gross: initialEvent.salary_gross,
        owner_recruiter_id: initialEvent.owner_recruiter_id,
        stage:
          initialEvent.stage === 'Отказ / снят' || initialEvent.stage === 'Отказ кандидату'
            ? 'Отказ финалисту'
            : initialEvent.stage,
        offer_rejection_reason: parseSingleReason(initialEvent.offer_rejection_reason),
        exit_date: initialEvent.exit_date ? dayjs(initialEvent.exit_date) : null,
        comment: initialEvent.comment,
      });
      return;
    }

    const v = presetVacancy || null;
    const defaultOwner =
      currentUser?.role === 'recruiter'
        ? currentUser.id
        : v?.recruiter_id || currentUser?.id || undefined;
    const presetReason = parseSingleReason(defaultRejectionReasons);

    form.setFieldsValue({
      vacancy_id: v?.id,
      candidate_name: fromReport ? '' : (v?.candidate_name || ''),
      candidate_company: fromReport ? '' : (v?.candidate_company || ''),
      recommender_name: fromReport ? '' : (v?.recommender_name || ''),
      city_text: fromReport ? '' : (v?.city_text || v?.city?.value || ''),
      source_id: fromReport ? undefined : (v?.source_id || undefined),
      internal_transfer_id: fromReport ? undefined : (v?.internal_transfer_id || undefined),
      salary_gross: fromReport ? undefined : (v?.salary_gross || undefined),
      owner_recruiter_id: defaultOwner,
      stage: presetReason ? 'Отказ от оффера' : 'Оффер',
      offer_rejection_reason: presetReason,
      exit_date: null,
      comment: '',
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
    if (!form.getFieldValue('internal_transfer_id') && vac.internal_transfer_id) {
      patch.internal_transfer_id = vac.internal_transfer_id;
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
      const singleReason = isRejection ? parseSingleReason(values.offer_rejection_reason) : undefined;
      const payload = {
        candidate_name: values.candidate_name?.trim(),
        candidate_company: values.candidate_company?.trim() || null,
        recommender_name: values.recommender_name?.trim() || null,
        city_text: values.city_text?.trim() || null,
        source_id: values.source_id ?? null,
        internal_transfer_id: isInternalTransferSource(sourcesOptions, values.source_id)
          ? (values.internal_transfer_id ?? null)
          : null,
        salary_gross: values.salary_gross ?? null,
        ...(isRecruiter ? {} : { owner_recruiter_id: values.owner_recruiter_id ?? null }),
        stage: values.stage,
        offer_rejection_reason: singleReason || null,
        exit_date: values.exit_date ? values.exit_date.format('YYYY-MM-DD') : null,
        comment: values.comment?.trim() || null,
        sync_vacancy_card: true,
      };

      let saved;
      if (isEdit) {
        if (values.vacancy_id && values.vacancy_id !== initialEvent.vacancy_id) {
          payload.vacancy_id = values.vacancy_id;
        }
        if (reportWeek?.week && reportWeek?.year) {
          payload.report_week_number = reportWeek.week;
          payload.report_year = reportWeek.year;
        }
        const res = await api.patch(`/events/candidates/${initialEvent.id}`, payload);
        saved = res.data;
        message.success(
          payload.vacancy_id ? 'Кандидат перенесён и обновлён' : 'Запись обновлена'
        );
      } else {
        const createPayload = {
          vacancy_id: presetVacancy?.id ?? values.vacancy_id,
          ...payload,
        };
        if (reportWeek?.week && reportWeek?.year) {
          createPayload.report_week_number = reportWeek.week;
          createPayload.report_year = reportWeek.year;
        } else if (defaultEventDate) {
          createPayload.event_date = dayjs(defaultEventDate).format('YYYY-MM-DD');
        }
        const res = await api.post('/events/candidates', createPayload);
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
      title="Фиксация финалиста / оффера"
      open={open}
      onCancel={onCancel}
      onOk={handleOk}
      okText={isEdit ? 'Сохранить' : 'Добавить'}
      cancelText="Отмена"
      confirmLoading={saving}
      width={620}
      destroyOnClose
    >
      {!showVacancySelect && (presetVacancy || isEdit) && (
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
          if ('stage' in changed) {
            form.setFieldValue('offer_rejection_reason', undefined);
          }
          if ('source_id' in changed && !isInternalTransferSource(sourcesOptions, changed.source_id)) {
            form.setFieldValue('internal_transfer_id', undefined);
          }
        }}
      >
        {showVacancySelect && (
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
              options={editableVacancySelectOptions}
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
                allowClear={!isRecruiter}
                disabled={isRecruiter}
                showSearch
                optionFilterProp="label"
                placeholder={isRecruiter ? (currentUser?.full_name || 'Рекрутер') : 'Выберите рекрутера'}
                options={recruitersOptions.map((r) => ({
                  value: r.id,
                  label: r.full_name,
                }))}
              />
            </Form.Item>
          </Col>
          <Col xs={24} sm={12}>
            <Form.Item name="exit_date" label="Дата выхода">
              <DatePicker format="DD.MM.YYYY" style={{ width: '100%' }} allowClear placeholder="Выберите дату выхода" />
            </Form.Item>
          </Col>
        </Row>

        {showRejectionReason && (
          <Form.Item
            name="offer_rejection_reason"
            label={isFinalistRejection ? 'Причина отказа финалисту' : 'Причина отказа от оффера'}
          >
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="Выберите причину"
              options={activeReasonItems}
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

        {showInternalTransfer && (
          <Form.Item
            name="internal_transfer_id"
            label="Внутренний перевод"
            rules={[{ required: true, message: 'Выберите тип внутреннего перевода' }]}
          >
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              placeholder="Выберите тип внутреннего перевода"
              options={(internalTransferOptions || []).map((item) => ({
                value: item.id,
                label: item.value,
              }))}
            />
          </Form.Item>
        )}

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

        <Form.Item name="comment" label="Комментарий" style={{ marginBottom: 0 }}>
          <Input.TextArea rows={2} placeholder="Краткие детали по кандидату или офферу" />
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default CandidateEventModal;
