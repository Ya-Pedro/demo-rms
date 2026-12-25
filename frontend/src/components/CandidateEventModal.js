import React, { useEffect, useMemo, useRef, useState } from 'react';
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
  Spin,
  message,
  theme,
} from 'antd';
import dayjs from 'dayjs';
import { api } from '../App';

const { Text } = Typography;

const CLOSE_VAC_DICT_TYPES = [
  'block',
  'it_role',
  'specialist_level',
  'employment_type',
  'replacement_type',
  'project',
];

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
    case 'Оффер':
    case 'Оффер принят':
    case 'Подготовка документов':
      return 'green';
    case 'Hold':
      return 'blue';
    case 'Преоффер':
    case 'Согласование фин условий':
    case 'Проверка СБ':
    case 'Проверка сб':
      return 'gold';
    case 'Отмена':
    case 'Отказ от оффера':
    case 'Отказ финалисту':
    case 'Отказ / снят':
    case 'Отказ кандидату':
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

  const [closeCheck, setCloseCheck] = useState(null);
  const [closeCheckLoading, setCloseCheckLoading] = useState(false);
  const [vacDicts, setVacDicts] = useState({});
  const vacDictsLoadedRef = useRef(false);
  const [confirmClose, setConfirmClose] = useState(null);
  const [funnelTargets, setFunnelTargets] = useState({
    resumes_sent: 0,
    candidates_agreed: 0,
    interviews_conducted: 0,
  });

  const normalizeFunnelTargets = (raw, curF, reqF) => {
    const minS = (curF?.resumes_sent || 0) + (reqF?.resumes_sent || 0);
    const minA = (curF?.candidates_agreed || 0) + (reqF?.candidates_agreed || 0);
    const minI = (curF?.interviews_conducted || 0) + (reqF?.interviews_conducted || 0);
    const finalI = Math.max(minI, Number(raw?.interviews_conducted) || 0);
    const finalA = Math.max(minA, finalI, Number(raw?.candidates_agreed) || 0);
    const finalS = Math.max(minS, finalA, Number(raw?.resumes_sent) || 0);
    return {
      resumes_sent: finalS,
      candidates_agreed: finalA,
      interviews_conducted: finalI,
    };
  };

  const selectedVacId = Form.useWatch('vacancy_id', form);
  const selectedStage = Form.useWatch('stage', form);
  const selectedSourceId = Form.useWatch('source_id', form);
  const selectedVpReplacementId = Form.useWatch('vp_replacement_type_id', form);

  const isEdit = Boolean(initialEvent?.id);
  const isRecruiter = currentUser?.role === 'recruiter';
  const isClosingStage = selectedStage === 'Закрыта';
  const effectiveVacId = presetVacancy?.id ?? selectedVacId ?? initialEvent?.vacancy_id;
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
    if (!open) {
      setCloseCheck(null);
      setConfirmClose(null);
      return;
    }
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

  // При выборе этапа «Закрыта» запрашиваем проверку недостающих полей вакансии и состояния воронки
  useEffect(() => {
    if (!open || !isClosingStage || !effectiveVacId) {
      setCloseCheck(null);
      return undefined;
    }
    let cancelled = false;
    setCloseCheckLoading(true);
    (async () => {
      try {
        const res = await api.get(`/events/vacancies/${effectiveVacId}/close-check`);
        if (cancelled) return;
        const data = res.data;
        setCloseCheck(data);

        const missing = data?.missing_vacancy_fields || [];
        if (missing.length > 0 && !vacDictsLoadedRef.current) {
          const dictResponses = await Promise.all(
            CLOSE_VAC_DICT_TYPES.map((t) =>
              api.get(`/dictionaries/by-type/${t}`).catch(() => ({ data: [] }))
            )
          );
          if (cancelled) return;
          const nextDicts = {};
          CLOSE_VAC_DICT_TYPES.forEach((t, idx) => {
            nextDicts[t] = dictResponses[idx]?.data || [];
          });
          setVacDicts(nextDicts);
          vacDictsLoadedRef.current = true;
        }

        const vc = data?.vacancy || {};
        form.setFieldsValue({
          vp_block_id: vc.block_id ?? undefined,
          vp_it_role_id: vc.it_role_id ?? undefined,
          vp_level_id: vc.level_id ?? undefined,
          vp_employment_type_id: vc.employment_type_id ?? undefined,
          vp_replacement_type_id: vc.replacement_type_id ?? undefined,
          vp_ex_employee_name: vc.ex_employee_name || '',
          vp_project_id: vc.project_id ?? undefined,
        });
      } catch {
        if (!cancelled) setCloseCheck(null);
      } finally {
        if (!cancelled) setCloseCheckLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, isClosingStage, effectiveVacId, form]);

  const missingVacFieldsSet = useMemo(
    () => new Set(closeCheck?.missing_vacancy_fields || []),
    [closeCheck]
  );

  const showVpExEmployee = useMemo(() => {
    if (!isClosingStage) return false;
    if (missingVacFieldsSet.has('ex_employee_name')) return true;
    if (!missingVacFieldsSet.has('replacement_type_id')) return false;
    const rep = (vacDicts.replacement_type || []).find((d) => d.id === selectedVpReplacementId);
    return Boolean(rep?.value && rep.value.trim().toLowerCase() === 'замена');
  }, [isClosingStage, missingVacFieldsSet, vacDicts.replacement_type, selectedVpReplacementId]);

  const hasVisibleMissingVacFields = isClosingStage && (missingVacFieldsSet.size > 0 || showVpExEmployee);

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

  const executeSave = async (values, explicitFunnelAdj = null) => {
    try {
      setSaving(true);
      const isRejection = isRejectionStage(values.stage);
      const singleReason = isRejection ? parseSingleReason(values.offer_rejection_reason) : undefined;
      const isClose = values.stage === 'Закрыта';

      let vacancyPatch = null;
      if (isClose && hasVisibleMissingVacFields) {
        vacancyPatch = {};
        if (missingVacFieldsSet.has('block_id')) vacancyPatch.block_id = values.vp_block_id ?? null;
        if (missingVacFieldsSet.has('it_role_id')) vacancyPatch.it_role_id = values.vp_it_role_id ?? null;
        if (missingVacFieldsSet.has('level_id')) vacancyPatch.level_id = values.vp_level_id ?? null;
        if (missingVacFieldsSet.has('employment_type_id')) vacancyPatch.employment_type_id = values.vp_employment_type_id ?? null;
        if (missingVacFieldsSet.has('replacement_type_id')) vacancyPatch.replacement_type_id = values.vp_replacement_type_id ?? null;
        if (showVpExEmployee) vacancyPatch.ex_employee_name = values.vp_ex_employee_name?.trim() || null;
        if (missingVacFieldsSet.has('project_id')) vacancyPatch.project_id = values.vp_project_id ?? null;
      }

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
        ...(isClose ? { enforce_close_validation: true } : {}),
        ...(vacancyPatch ? { vacancy_patch: vacancyPatch } : {}),
        ...(isClose && explicitFunnelAdj ? { funnel_adjustment: explicitFunnelAdj } : {}),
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
          isClose
            ? 'Вакансия закрыта'
            : payload.vacancy_id
              ? 'Кандидат перенесён и обновлён'
              : 'Запись обновлена'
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
        message.success(isClose ? 'Вакансия закрыта' : 'Кандидат зафиксирован');
      }

      setConfirmClose(null);
      onSaved?.(saved);
      onCancel?.();
    } catch (err) {
      if (err?.errorFields) return;
      message.error(err?.response?.data?.detail || 'Не удалось сохранить запись');
    } finally {
      setSaving(false);
    }
  };

  const handleOk = async () => {
    try {
      const values = await form.validateFields();
      const isTransitionToClosed =
        values.stage === 'Закрыта' && initialEvent?.stage !== 'Закрыта';
      if (isTransitionToClosed) {
        const curF = closeCheck?.funnel?.current || {
          resumes_sent: 0,
          candidates_agreed: 0,
          interviews_conducted: 0,
        };
        const reqDelta = closeCheck?.funnel?.delta || {
          resumes_sent: 0,
          candidates_agreed: 0,
          interviews_conducted: 0,
        };
        setFunnelTargets({
          resumes_sent: (curF.resumes_sent || 0) + (reqDelta.resumes_sent || 0),
          candidates_agreed: (curF.candidates_agreed || 0) + (reqDelta.candidates_agreed || 0),
          interviews_conducted: (curF.interviews_conducted || 0) + (reqDelta.interviews_conducted || 0),
        });
        setConfirmClose({ values });
        return;
      }
      await executeSave(values, null);
    } catch (err) {
      if (err?.errorFields) return;
      message.error(err?.response?.data?.detail || 'Не удалось сохранить запись');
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
            <Form.Item
              name="exit_date"
              label="Дата выхода"
              rules={isClosingStage ? [{ required: true, message: 'Укажите дату выхода' }] : undefined}
            >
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
            <Form.Item
              name="source_id"
              label="Источник найма"
              rules={isClosingStage ? [{ required: true, message: 'Выберите источник найма' }] : undefined}
            >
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
            <Form.Item
              name="salary_gross"
              label="Совокупный доход (Gross)"
              rules={
                isClosingStage
                  ? [{ required: true, type: 'number', min: 1, message: 'Укажите зарплату (Gross)' }]
                  : undefined
              }
            >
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
            <Form.Item
              name="city_text"
              label="Город"
              rules={isClosingStage ? [{ required: true, whitespace: true, message: 'Укажите город' }] : undefined}
            >
              <Input placeholder="Например: Москва" />
            </Form.Item>
          </Col>
          <Col xs={24} sm={12}>
            <Form.Item name="recommender_name" label="ФИО рекомендателя">
              <Input placeholder="ФИО рекомендателя" />
            </Form.Item>
          </Col>
        </Row>

        <Form.Item
          name="candidate_company"
          label="Компания кандидата"
          rules={isClosingStage ? [{ required: true, whitespace: true, message: 'Укажите компанию кандидата' }] : undefined}
        >
          <Input placeholder="Откуда кандидат" />
        </Form.Item>

        {isClosingStage && (closeCheckLoading || hasVisibleMissingVacFields) && (
          <div
            data-testid="close-missing-vacancy-fields"
            style={{
              marginBottom: 14,
              padding: '10px 12px',
              borderRadius: 8,
              background: token.colorFillAlter,
              border: `1px solid ${token.colorBorderSecondary}`,
            }}
          >
            <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 8, color: token.colorText }}>
              Недостающие поля вакансии (обязательны для закрытия)
            </div>
            <Spin spinning={closeCheckLoading}>
              <Row gutter={12}>
                {missingVacFieldsSet.has('block_id') && (
                  <Col xs={24} sm={12}>
                    <Form.Item name="vp_block_id" label="ИТ-блок" rules={[{ required: true, message: 'Выберите ИТ-блок' }]} style={{ marginBottom: 10 }}>
                      <Select showSearch optionFilterProp="label" placeholder="Выберите ИТ-блок" options={(vacDicts.block || []).map((d) => ({ value: d.id, label: d.value }))} />
                    </Form.Item>
                  </Col>
                )}
                {missingVacFieldsSet.has('project_id') && (
                  <Col xs={24} sm={12}>
                    <Form.Item name="vp_project_id" label="Проект" rules={[{ required: true, message: 'Выберите проект' }]} style={{ marginBottom: 10 }}>
                      <Select showSearch optionFilterProp="label" placeholder="Выберите проект" options={(vacDicts.project || []).map((d) => ({ value: d.id, label: d.value }))} />
                    </Form.Item>
                  </Col>
                )}
                {missingVacFieldsSet.has('it_role_id') && (
                  <Col xs={24} sm={12}>
                    <Form.Item name="vp_it_role_id" label="ИТ-роль" rules={[{ required: true, message: 'Выберите ИТ-роль' }]} style={{ marginBottom: 10 }}>
                      <Select showSearch optionFilterProp="label" placeholder="Выберите ИТ-роль" options={(vacDicts.it_role || []).map((d) => ({ value: d.id, label: d.value }))} />
                    </Form.Item>
                  </Col>
                )}
                {missingVacFieldsSet.has('level_id') && (
                  <Col xs={24} sm={12}>
                    <Form.Item name="vp_level_id" label="Уровень" rules={[{ required: true, message: 'Выберите уровень' }]} style={{ marginBottom: 10 }}>
                      <Select placeholder="Выберите уровень" options={(vacDicts.specialist_level || []).map((d) => ({ value: d.id, label: d.value }))} />
                    </Form.Item>
                  </Col>
                )}
                {missingVacFieldsSet.has('employment_type_id') && (
                  <Col xs={24} sm={12}>
                    <Form.Item name="vp_employment_type_id" label="Вид занятости" rules={[{ required: true, message: 'Выберите вид занятости' }]} style={{ marginBottom: 10 }}>
                      <Select placeholder="Выберите вид занятости" options={(vacDicts.employment_type || []).map((d) => ({ value: d.id, label: d.value }))} />
                    </Form.Item>
                  </Col>
                )}
                {missingVacFieldsSet.has('replacement_type_id') && (
                  <Col xs={24} sm={12}>
                    <Form.Item name="vp_replacement_type_id" label="Тип вакансии (Новая / Замена)" rules={[{ required: true, message: 'Выберите тип вакансии' }]} style={{ marginBottom: 10 }}>
                      <Select placeholder="Выберите тип" options={(vacDicts.replacement_type || []).map((d) => ({ value: d.id, label: d.value }))} />
                    </Form.Item>
                  </Col>
                )}
                {showVpExEmployee && (
                  <Col xs={24} sm={12}>
                    <Form.Item name="vp_ex_employee_name" label="ФИО бывшего сотрудника" rules={[{ required: true, whitespace: true, message: 'Укажите ФИО бывшего сотрудника' }]} style={{ marginBottom: 10 }}>
                      <Input placeholder="ФИО бывшего сотрудника" />
                    </Form.Item>
                  </Col>
                )}
              </Row>
            </Spin>
          </div>
        )}

        <Form.Item name="comment" label="Комментарий" style={{ marginBottom: 0 }}>
          <Input.TextArea rows={2} placeholder="Краткие детали по кандидату или офферу" />
        </Form.Item>
      </Form>

      {/* Окно подтверждения закрытия вакансии с предпросмотром автовыравнивания воронки */}
      <Modal
        open={Boolean(confirmClose)}
        title="Подтверждение закрытия вакансии"
        okText="Подтвердить закрытие"
        cancelText="Назад"
        confirmLoading={saving}
        onCancel={() => setConfirmClose(null)}
        onOk={() => {
          if (!confirmClose?.values) return;
          let adj = null;
          if (closeCheck?.funnel?.needs_alignment) {
            const curF = closeCheck.funnel.current || {
              resumes_sent: 0,
              candidates_agreed: 0,
              interviews_conducted: 0,
            };
            const reqF = closeCheck.funnel.delta || {
              resumes_sent: 0,
              candidates_agreed: 0,
              interviews_conducted: 0,
            };
            const norm = normalizeFunnelTargets(funnelTargets, curF, reqF);
            adj = {
              resumes_sent: Math.max(0, norm.resumes_sent - (curF.resumes_sent || 0)),
              candidates_agreed: Math.max(0, norm.candidates_agreed - (curF.candidates_agreed || 0)),
              interviews_conducted: Math.max(0, norm.interviews_conducted - (curF.interviews_conducted || 0)),
            };
          }
          executeSave(confirmClose.values, adj);
        }}
        width={820}
        destroyOnClose
      >
        {confirmClose && (() => {
          const vals = confirmClose.values;
          const vacCode = activeVac?.vacancy_id || initialEvent?.vacancy_code || closeCheck?.vacancy?.vacancy_id || `#${effectiveVacId}`;
          const vacTitle = activeVac?.position_name || initialEvent?.position_name || closeCheck?.vacancy?.position_name || '';
          const exitStr = vals.exit_date ? vals.exit_date.format('DD.MM.YYYY') : '—';
          const funnel = closeCheck?.funnel;
          const curF = funnel?.current || { resumes_sent: 0, candidates_agreed: 0, interviews_conducted: 0 };
          const reqF = funnel?.delta || { resumes_sent: 0, candidates_agreed: 0, interviews_conducted: 0 };
          const normTargets = normalizeFunnelTargets(funnelTargets, curF, reqF);

          const funnelRows = [
            {
              key: 'resumes_sent',
              label: 'Передано заказчику',
              cur: curF.resumes_sent || 0,
              min: (curF.resumes_sent || 0) + (reqF.resumes_sent || 0),
              val: funnelTargets.resumes_sent,
              delta: Math.max(0, normTargets.resumes_sent - (curF.resumes_sent || 0)),
            },
            {
              key: 'candidates_agreed',
              label: 'Резюме одобрено',
              cur: curF.candidates_agreed || 0,
              min: (curF.candidates_agreed || 0) + (reqF.candidates_agreed || 0),
              val: funnelTargets.candidates_agreed,
              delta: Math.max(0, normTargets.candidates_agreed - (curF.candidates_agreed || 0)),
            },
            {
              key: 'interviews_conducted',
              label: 'Собеседования (факт)',
              cur: curF.interviews_conducted || 0,
              min: (curF.interviews_conducted || 0) + (reqF.interviews_conducted || 0),
              val: funnelTargets.interviews_conducted,
              delta: Math.max(0, normTargets.interviews_conducted - (curF.interviews_conducted || 0)),
            },
          ];

          const handleFunnelTargetChange = (fieldKey, rawVal) => {
            if (rawVal === null || rawVal === undefined || rawVal === '') {
              setFunnelTargets((prev) => ({ ...prev, [fieldKey]: null }));
              return;
            }
            const num = Math.max(0, Math.floor(Number(rawVal) || 0));
            setFunnelTargets((prev) => {
              const next = { ...prev, [fieldKey]: num };
              if (fieldKey === 'interviews_conducted') {
                if (typeof next.candidates_agreed === 'number' && next.candidates_agreed < num) {
                  next.candidates_agreed = num;
                }
                if (typeof next.resumes_sent === 'number' && next.resumes_sent < num) {
                  next.resumes_sent = num;
                }
              } else if (fieldKey === 'candidates_agreed') {
                if (typeof next.resumes_sent === 'number' && next.resumes_sent < num) {
                  next.resumes_sent = num;
                }
              }
              return next;
            });
          };

          const handleFunnelTargetBlur = () => {
            setFunnelTargets((prev) => normalizeFunnelTargets(prev, curF, reqF));
          };

          return (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16, paddingTop: 8 }}>
              <div style={{ fontSize: 14, lineHeight: 1.5, color: token.colorText }}>
                Закрыть вакансию <span style={{ fontWeight: 600 }}>№{vacCode}</span>
                {vacTitle ? ` «${vacTitle}»` : ''} кандидатом{' '}
                <span style={{ fontWeight: 600 }}>{vals.candidate_name?.trim()}</span> с датой выхода{' '}
                <span style={{ fontWeight: 600, fontVariantNumeric: 'tabular-nums' }}>{exitStr}</span>?
              </div>

              {funnel?.needs_alignment && (
                <div
                  data-testid="close-funnel-alignment-box"
                  style={{
                    borderRadius: 8,
                    border: `1px solid ${token.colorBorderSecondary}`,
                    background: token.colorBgContainer,
                    overflow: 'hidden',
                  }}
                >
                  <div
                    style={{
                      padding: '14px 16px',
                      background: token.colorFillQuaternary,
                      borderBottom: `1px solid ${token.colorBorderSecondary}`,
                    }}
                  >
                    <div style={{ fontSize: 15, fontWeight: 600, color: token.colorText, lineHeight: 1.4 }}>
                      Выравнивание воронки
                    </div>
                    <div style={{ fontSize: 13.5, color: token.colorTextSecondary, marginTop: 4, lineHeight: 1.5 }}>
                      {funnel.is_zero_funnel
                        ? 'В отчётах сейчас пусто — при закрытии добавится минимум по 1, при необходимости укажите реальный итог'
                        : 'Недостающая разница добавится в отчёт текущей недели — при необходимости скорректируйте итог'}
                    </div>
                  </div>

                  <div style={{ padding: '4px 16px 8px' }}>
                    <div
                      style={{
                        display: 'grid',
                        gridTemplateColumns: 'minmax(160px, 1fr) 64px 24px 116px 96px',
                        gap: 12,
                        alignItems: 'center',
                        padding: '8px 0',
                        borderBottom: `1px solid ${token.colorBorderSecondary}`,
                        fontSize: 12.5,
                        fontWeight: 500,
                        color: token.colorTextTertiary,
                      }}
                    >
                      <div>Этап воронки</div>
                      <div style={{ textAlign: 'right' }}>Было</div>
                      <div style={{ textAlign: 'center', color: token.colorTextQuaternary }}>→</div>
                      <div>Станет</div>
                      <div style={{ textAlign: 'right' }}>В отчёт</div>
                    </div>

                    {funnelRows.map((row, idx) => (
                      <div
                        key={row.key}
                        data-testid={`close-funnel-row-${row.key}`}
                        style={{
                          display: 'grid',
                          gridTemplateColumns: 'minmax(160px, 1fr) 64px 24px 116px 96px',
                          gap: 12,
                          alignItems: 'center',
                          padding: '10px 0',
                          borderBottom: idx < funnelRows.length - 1 ? `1px solid ${token.colorBorderSecondary}` : 'none',
                          fontVariantNumeric: 'tabular-nums',
                        }}
                      >
                        <div style={{ fontSize: 13.5, color: token.colorText }}>
                          {row.label}
                        </div>
                        <div style={{ fontSize: 13.5, color: token.colorTextSecondary, textAlign: 'right' }}>
                          {row.cur}
                        </div>
                        <div
                          style={{
                            fontSize: 14,
                            color: row.delta > 0 ? token.colorPrimary : token.colorTextQuaternary,
                            textAlign: 'center',
                            userSelect: 'none',
                          }}
                        >
                          →
                        </div>
                        <div>
                          <InputNumber
                            min={row.min}
                            precision={0}
                            size="middle"
                            style={{ width: '100%' }}
                            value={row.val}
                            onChange={(v) => handleFunnelTargetChange(row.key, v)}
                            onBlur={handleFunnelTargetBlur}
                            aria-label={row.label}
                          />
                        </div>
                        <div
                          style={{
                            fontSize: 13.5,
                            fontWeight: row.delta > 0 ? 600 : 400,
                            color: row.delta > 0 ? token.colorPrimary : token.colorTextQuaternary,
                            textAlign: 'right',
                          }}
                        >
                          {row.delta > 0 ? `+${row.delta}` : '—'}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          );
        })()}
      </Modal>
    </Modal>
  );
};

export default CandidateEventModal;
