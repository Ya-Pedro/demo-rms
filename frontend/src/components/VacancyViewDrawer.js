import React, { useMemo } from 'react';
import { Button, Drawer, Space, Tag, theme } from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { getStageTagColor } from './CandidateEventModal';

export const getVacancyStatusToneClass = (label) => {
  if (!label) return 'vd-status--neutral';
  switch (label) {
    case 'Открыта':
      return 'vd-status--open';
    case 'Закрыта':
    case 'Выход':
    case 'Подготовка документов':
    case 'Оффер принят':
      return 'vd-status--closed';
    case 'Преоффер':
    case 'Проверка СБ':
    case 'Согласование фин условий':
      return 'vd-status--amber';
    case 'Оффер':
    case 'Hold':
      return 'vd-status--blue';
    case 'Отмена':
    case 'Отказ от оффера':
    case 'Отказ финалисту':
      return 'vd-status--red';
    default:
      return 'vd-status--neutral';
  }
};

const CANDIDATE_STAGE_SET = new Set([
  'Преоффер',
  'Проверка СБ',
  'Согласование фин условий',
  'Оффер',
  'Оффер принят',
  'Подготовка документов',
  'Выход',
  'Закрыта',
]);

const cleanText = (val) => {
  if (val === null || val === undefined) return null;
  if (Array.isArray(val)) {
    const first = val.find((item) => item && String(item).trim());
    return first ? String(first).trim() : null;
  }
  const s = String(val).trim();
  return s || null;
};

const fmtDate = (val) => (val ? dayjs(val).format('DD.MM.YYYY') : null);

/**
 * Карточка просмотра вакансии (только для чтения) в том же стиле, что и «Редактирование вакансии».
 * Используется в разделе «Отчёты» по клику на ID вакансии + позволяет создать новую вакансию по шаблону.
 */
const VacancyViewDrawer = ({
  open,
  onClose,
  record,
  liveVacancy,
  activeCandidates = [],
  isMobile = false,
  onCreateFromTemplate,
}) => {
  const { token } = theme.useToken();

  const view = useMemo(() => {
    if (!record && !liveVacancy) return null;
    const live = liveVacancy || null;
    const rec = record || {};

    const code = live?.vacancy_id || rec.vacancy_ext_id || (live?.id || rec.vacancy_id ? String(live?.id || rec.vacancy_id) : '—');
    const title = cleanText(live?.position_name || rec.vacancy_name) || 'Без названия';
    const statusLabel = cleanText(live?.status?.value || live?.status_name || rec.status_name);
    const quantity = live?.quantity ?? rec.quantity ?? 1;

    const statusTagColor =
      statusLabel === 'Hold'
        ? 'orange'
        : statusLabel === 'Отмена'
          ? 'error'
          : statusLabel === 'Закрыта'
            ? 'success'
            : statusLabel === 'Открыта'
              ? 'default'
              : statusLabel
                ? getStageTagColor(statusLabel)
                : 'default';

    const openDateStr = fmtDate(live?.open_date || rec.open_date);
    const statusChangedStr = fmtDate(live?.status_changed_at || rec.status_changed_at);
    const closeDateStr = fmtDate(live?.close_date || rec.close_date);

    const footerDates = [];
    if (openDateStr) footerDates.push({ label: 'Открыта', value: openDateStr });
    if (statusChangedStr) footerDates.push({ label: 'Статус изменён', value: statusChangedStr });
    if (closeDateStr) footerDates.push({ label: 'Закрыта', value: closeDateStr, isClosed: true });

    const replacementType = cleanText(live?.replacement_type?.value || live?.replacement_type_name || rec.replacement_type_name);
    const exEmployee = cleanText(live?.ex_employee_name || rec.ex_employee_name);
    const showExEmployee = Boolean(
      exEmployee || (replacementType && replacementType.toLowerCase().includes('замен'))
    );

    const iqhrLink = cleanText(live?.iqhr_link || rec.iqhr_link);
    const isIqhrUrl = Boolean(iqhrLink && (iqhrLink.startsWith('http://') || iqhrLink.startsWith('https://')));

    const requestRows = [
      { label: 'Уровень', value: cleanText(live?.level?.value || live?.level_name || rec.level_name) },
      { label: 'ИТ-роль', value: cleanText(live?.it_role?.value || live?.it_role_name || rec.it_role_name) },
      { label: 'Проект', value: cleanText(live?.project?.value || live?.project_name || rec.project_name) },
      { label: 'Блок', value: cleanText(live?.block?.value || live?.block_name || rec.block_name) },
      { label: 'Вид занятости', value: cleanText(live?.employment_type?.value || live?.employment_type_name || rec.employment_type_name) },
      { label: 'Новая / замена', value: replacementType },
      ...(showExEmployee ? [{ label: 'Бывший сотр.', value: exEmployee }] : []),
      { label: 'ТЭО проекта', value: cleanText(live?.feasibility?.value || live?.feasibility_text || rec.feasibility_name) },
      { label: 'ID ШЕ', value: cleanText(live?.unit_id || rec.unit_id) },
      { label: 'Ссылка IQHR', value: iqhrLink, isUrl: isIqhrUrl },
    ];

    const teamRows = [
      { label: 'Адм. руководитель', value: cleanText(live?.admin_manager?.value || live?.admin_manager_name || rec.admin_manager_name) },
      { label: 'Тимлид', value: cleanText(live?.team_lead_text || rec.team_lead_name) },
      { label: 'Рекрутер', value: cleanText(live?.recruiter?.full_name || rec.recruiter_name) },
      { label: 'Доп. рекрутер', value: cleanText(live?.co_recruiter?.full_name || rec.co_recruiter_name) },
    ];

    const commentText = cleanText(live?.comment ?? rec.comment);

    const candidateName = cleanText(live?.candidate_name || rec.candidate_name);
    const sourceName = cleanText(live?.source?.value || live?.source_name || rec.source_name);
    const internalTransferName = cleanText(
      live?.internal_transfer?.value || live?.internal_transfer_name || rec.internal_transfer_name
    );
    const recommenderName = cleanText(live?.recommender_name || rec.recommender_name);
    const candidateCompany = cleanText(live?.candidate_company || rec.candidate_company);
    const cityText = cleanText(live?.city_text || live?.city_name || live?.city?.value || rec.city_name);
    const rawSalary = live?.salary_gross ?? rec.salary_gross;
    const salaryFormatted =
      rawSalary !== null && rawSalary !== undefined && rawSalary !== ''
        ? `${Number(rawSalary).toLocaleString('ru-RU')} ₽`
        : null;
    const offerRej = cleanText(live?.offer_rejection_reason ?? rec.offer_rejection_reason);
    const finalistRej = cleanText(live?.finalist_rejection_reason ?? rec.finalist_rejection_reason);

    const finalistStageLabel =
      statusLabel && CANDIDATE_STAGE_SET.has(statusLabel) ? statusLabel : null;

    const finalistRows = [];
    const pushRow = (label, value, alwaysWhenCandidate = false) => {
      if (value || (alwaysWhenCandidate && candidateName)) {
        finalistRows.push({ label, value: value || null });
      }
    };

    pushRow('Источник найма', sourceName, true);
    pushRow('Доход (Gross)', salaryFormatted, true);
    pushRow('Внутр. перевод', internalTransferName, false);
    pushRow('Город', cityText, true);
    pushRow('Рекомендатель', recommenderName, false);
    pushRow('Компания', candidateCompany, false);
    pushRow('Дата выхода', closeDateStr, false);
    pushRow('Отказ от оффера', offerRej, false);
    pushRow('Отказ финалисту', finalistRej, false);

    const hasAnyCandidateInfo = Boolean(
      candidateName ||
        sourceName ||
        internalTransferName ||
        recommenderName ||
        candidateCompany ||
        salaryFormatted ||
        cityText ||
        offerRej ||
        finalistRej
    );

    const template = {
      source_code: code,
      position_name: title === 'Без названия' ? '' : title,
      level_id: live?.level_id || live?.level?.id || null,
      level_name: cleanText(live?.level?.value || live?.level_name || rec.level_name),
      it_role_id: live?.it_role_id || live?.it_role?.id || null,
      it_role_name: cleanText(live?.it_role?.value || live?.it_role_name || rec.it_role_name),
      project_id: live?.project_id || live?.project?.id || null,
      project_name: cleanText(live?.project?.value || live?.project_name || rec.project_name),
      block_id: live?.block_id || live?.block?.id || null,
      block_name: cleanText(live?.block?.value || live?.block_name || rec.block_name),
      employment_type_id: live?.employment_type_id || live?.employment_type?.id || null,
      employment_type_name: cleanText(live?.employment_type?.value || live?.employment_type_name || rec.employment_type_name),
      replacement_type_id: live?.replacement_type_id || live?.replacement_type?.id || null,
      replacement_type_name: replacementType,
      feasibility_id: live?.feasibility_id || live?.feasibility?.id || null,
      feasibility_name: cleanText(live?.feasibility?.value || live?.feasibility_text || rec.feasibility_name),
      admin_manager_id: live?.admin_manager_id || live?.admin_manager?.id || null,
      admin_manager_name: cleanText(live?.admin_manager?.value || live?.admin_manager_name || rec.admin_manager_name),
      team_lead_text: cleanText(live?.team_lead_text || rec.team_lead_name) || '',
      recruiter_id: live?.recruiter_id || live?.recruiter?.id || null,
      recruiter_name: cleanText(live?.recruiter?.full_name || rec.recruiter_name),
      co_recruiter_id: live?.co_recruiter_id || live?.co_recruiter?.id || null,
      co_recruiter_name: cleanText(live?.co_recruiter?.full_name || rec.co_recruiter_name),
    };

    return {
      code,
      title,
      statusLabel,
      statusTagColor,
      quantity,
      footerDates,
      requestRows,
      teamRows,
      commentText,
      candidateName,
      finalistStageLabel,
      finalistRows,
      hasAnyCandidateInfo,
      template,
    };
  }, [record, liveVacancy]);

  return (
    <Drawer
      rootClassName="vacancy-edit-drawer"
      title={
        view ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span style={{ fontWeight: 600 }}>Карточка вакансии</span>
            <span
              style={{
                fontSize: 13,
                fontWeight: 400,
                color: token.colorTextTertiary,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              #{view.code}
            </span>
          </div>
        ) : (
          'Карточка вакансии'
        )
      }
      open={open}
      onClose={onClose}
      width={isMobile ? '100%' : 860}
      extra={
        <Space size={8}>
          {view && onCreateFromTemplate && (
            <Button
              type="primary"
              icon={<CopyOutlined />}
              onClick={() => onCreateFromTemplate(view.template)}
              data-testid="create-from-template-button"
            >
              Создать по шаблону
            </Button>
          )}
          <Button onClick={onClose}>Закрыть</Button>
        </Space>
      }
      footer={
        view?.footerDates?.length > 0 ? (
          <div className="vd-footer-bar">
            {view.footerDates.map((item) => (
              <span key={item.label} className="vd-footer-item">
                <span className="vd-footer-label">{item.label}</span>
                <span className={`vd-footer-val ${item.isClosed ? 'vd-footer-val--closed' : ''}`}>
                  {item.value}
                </span>
              </span>
            ))}
          </div>
        ) : null
      }
    >
      {view && (
        <>
          <div className="vd-header-block">
            <div className="vd-view-title">{view.title}</div>
            <div className="vd-meta-bar">
              {view.statusLabel && (
                <span
                  className={`vd-status-pill vd-status-pill--readonly ${getVacancyStatusToneClass(view.statusLabel)}`}
                >
                  <span className="vd-status-dot" />
                  <span>{view.statusLabel}</span>
                </span>
              )}
              <span className="vd-qty-chip">
                <span className="vd-qty-chip-label">Кол-во</span>
                <span className="vd-qty-chip-val">{view.quantity} шт.</span>
              </span>
            </div>
          </div>

          <div className="vd-columns">
            <div className="vd-col-left">
              <div className="vd-section-title">Заявка</div>
              <div className="vd-prop-list">
                {view.requestRows.map((row) => (
                  <div key={row.label} className="vd-prop-row">
                    <span className="vd-prop-label">{row.label}</span>
                    {row.isUrl ? (
                      <a
                        href={row.value}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="vd-prop-link"
                      >
                        {row.value}
                      </a>
                    ) : (
                      <span className={`vd-prop-static ${row.value ? '' : 'vd-prop-static--empty'}`}>
                        {row.value || '—'}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div className="vd-col-right">
              <div className="vd-section-title">Команда</div>
              <div className="vd-prop-list">
                {view.teamRows.map((row) => (
                  <div key={row.label} className="vd-prop-row">
                    <span className="vd-prop-label">{row.label}</span>
                    <span className={`vd-prop-static ${row.value ? '' : 'vd-prop-static--empty'}`}>
                      {row.value || '—'}
                    </span>
                  </div>
                ))}
              </div>

              <div className="vd-sub-group">
                <div className="vd-prop-row vd-prop-row--top">
                  <span className="vd-prop-label">Комментарий</span>
                  <div
                    className={`vd-comment-box ${view.commentText ? '' : 'vd-comment-box--empty'}`}
                  >
                    {view.commentText || 'Нет комментария'}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {view.hasAnyCandidateInfo ? (
            <div className="vd-finalist-card">
              <div className="vd-finalist-head">
                <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
                  <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-secondary)' }}>
                    Финалист
                  </span>
                  {view.candidateName && (
                    <span style={{ fontSize: 14, fontWeight: 600, color: 'var(--text-color)' }}>
                      {view.candidateName}
                    </span>
                  )}
                  {view.finalistStageLabel && (
                    <Tag
                      color={view.statusTagColor}
                      style={{ margin: 0, border: 'none', fontSize: 11.5 }}
                    >
                      {view.finalistStageLabel}
                    </Tag>
                  )}
                </div>
              </div>

              {view.finalistRows.length > 0 && (
                <div className="vd-finalist-grid">
                  {view.finalistRows.map((row) => (
                    <div key={row.label} className="vd-finalist-row">
                      <span className="vd-prop-label">{row.label}</span>
                      <span className={`vd-prop-static ${row.value ? '' : 'vd-prop-static--empty'}`}>
                        {row.value || '—'}
                      </span>
                    </div>
                  ))}
                </div>
              )}

              {activeCandidates.length > 1 && (() => {
                const others = activeCandidates.slice(1);
                return (
                  <div className="vd-other-candidates">
                    <div className="vd-other-candidates-title">
                      Также в работе ({others.length})
                    </div>
                    <div className="vd-other-candidates-list">
                      {others.map((cand) => {
                        const meta = [
                          cand.source_name,
                          cand.salary_gross ? `${Number(cand.salary_gross).toLocaleString('ru-RU')} ₽` : null,
                          cand.city_text,
                        ].filter(Boolean).join(' · ');
                        return (
                          <div key={cand.id} className="vd-other-candidate-item">
                            <div style={{ display: 'flex', alignItems: 'baseline', flexWrap: 'wrap', gap: '2px 8px', minWidth: 0 }}>
                              <span style={{ fontWeight: 500, color: 'var(--text-color)' }}>
                                {cand.candidate_name}
                              </span>
                              {meta && <span className="vd-other-candidate-meta">{meta}</span>}
                            </div>
                            <Tag
                              color={getStageTagColor(cand.stage)}
                              style={{ margin: 0, border: 'none', fontSize: 11, flexShrink: 0 }}
                            >
                              {cand.stage}
                            </Tag>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })()}
            </div>
          ) : (
            <div className="vd-finalist-empty">
              <span style={{ fontWeight: 600, color: 'var(--text-color)' }}>Финалист</span>
              <span>Не назначен</span>
            </div>
          )}
        </>
      )}
    </Drawer>
  );
};

export default VacancyViewDrawer;
