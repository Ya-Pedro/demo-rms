import React, { useState, useEffect, useCallback } from 'react';
import {
  Modal,
  Segmented,
  Button,
  Upload,
  Checkbox,
  Alert,
  Typography,
  Space,
  Spin,
  message,
  notification,
  theme,
} from 'antd';
import {
  DownloadOutlined,
  UploadOutlined,
  InboxOutlined,
  CheckCircleOutlined,
  DeleteOutlined,
  ExclamationCircleOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api, queryClient } from '../App';

const { Text } = Typography;
const { Dragger } = Upload;

const extractErrorMessage = (err, fallback = 'Произошла ошибка') => {
  if (!err) return fallback;
  const detail = err.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (typeof d === 'string' ? d : d?.msg || JSON.stringify(d)))
      .join('; ');
  }
  if (detail && typeof detail === 'object') {
    return detail.message || detail.msg || JSON.stringify(detail);
  }
  return err.message || fallback;
};

const formatDateTime = (iso) => {
  if (!iso) return '—';
  const d = dayjs(iso);
  return d.isValid() ? d.format('DD.MM.YYYY HH:mm') : String(iso);
};

const formatFileSize = (bytes) => {
  if (!bytes && bytes !== 0) return '';
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} МБ`;
};

const TableCountsGrid = ({ tables, token }) => {
  if (!tables || !tables.length) return null;
  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
        gap: '6px 16px',
        padding: '12px 14px',
        borderRadius: 8,
        background: token.colorFillAlter,
        border: `1px solid ${token.colorBorderSecondary}`,
      }}
    >
      {tables.map((row) => (
        <div
          key={row.key}
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 8,
            fontSize: 13,
            lineHeight: '22px',
          }}
        >
          <Text type="secondary" ellipsis style={{ fontSize: 13 }}>
            {row.label}
          </Text>
          <Text strong style={{ fontVariantNumeric: 'tabular-nums', fontSize: 13 }}>
            {Number(row.count || 0).toLocaleString('ru-RU')}
          </Text>
        </div>
      ))}
    </div>
  );
};

const SystemBackupModal = ({ open, onClose }) => {
  const { token } = theme.useToken();
  const [mode, setMode] = useState('export');

  // Export state
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [summary, setSummary] = useState(null);
  const [exporting, setExporting] = useState(false);

  // Import state
  const [selectedFile, setSelectedFile] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [preview, setPreview] = useState(null);
  const [previewError, setPreviewError] = useState(null);
  const [confirmed, setConfirmed] = useState(false);
  const [importing, setImporting] = useState(false);

  const resetImportState = useCallback(() => {
    setSelectedFile(null);
    setPreview(null);
    setPreviewError(null);
    setConfirmed(false);
  }, []);

  const loadSummary = useCallback(async () => {
    setSummaryLoading(true);
    try {
      const res = await api.get('/backup/summary', { timeout: 120000 });
      setSummary(res.data);
    } catch (err) {
      message.error(extractErrorMessage(err, 'Не удалось получить сводку по базе данных'));
    } finally {
      setSummaryLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      setMode('export');
      resetImportState();
      loadSummary();
    }
  }, [open, loadSummary, resetImportState]);

  const handleExport = async () => {
    setExporting(true);
    try {
      const res = await api.get('/backup/export', {
        responseType: 'blob',
        timeout: 600000,
      });
      const headerFilename = res.headers?.['x-backup-filename'];
      const cd = res.headers?.['content-disposition'] || '';
      const cdMatch = cd.match(/filename="?([^";]+)"?/i);
      const filename =
        headerFilename ||
        (cdMatch ? cdMatch[1] : `rms_full_backup_${dayjs().format('YYYY-MM-DD_HH-mm')}.zip`);

      const blobUrl = window.URL.createObjectURL(new Blob([res.data], { type: 'application/zip' }));
      const a = document.createElement('a');
      a.href = blobUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(blobUrl);

      message.success(`Архив ${filename} сохранён`);
    } catch (err) {
      let errMsg = 'Не удалось выгрузить архив';
      if (err?.response?.data instanceof Blob) {
        try {
          const text = await err.response.data.text();
          const parsed = JSON.parse(text);
          if (parsed?.detail) errMsg = parsed.detail;
        } catch {
          // keep fallback
        }
      } else {
        errMsg = extractErrorMessage(err, errMsg);
      }
      message.error(errMsg);
    } finally {
      setExporting(false);
    }
  };

  const handleBeforeUpload = async (file) => {
    if (!file.name.toLowerCase().endsWith('.zip')) {
      message.error('Выберите файл архива в формате .zip');
      return Upload.LIST_IGNORE;
    }

    setSelectedFile(file);
    setPreview(null);
    setPreviewError(null);
    setConfirmed(false);
    setPreviewLoading(true);

    try {
      const formData = new FormData();
      formData.append('file', file);
      const res = await api.post('/backup/preview', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 300000,
      });
      setPreview(res.data);
    } catch (err) {
      setPreviewError(extractErrorMessage(err, 'Не удалось проверить архив'));
    } finally {
      setPreviewLoading(false);
    }

    return false;
  };

  const handleImport = async () => {
    if (!selectedFile || !preview || !confirmed) return;
    setImporting(true);
    try {
      const formData = new FormData();
      formData.append('file', selectedFile);
      const res = await api.post('/backup/import', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 600000,
      });

      queryClient.clear();
      notification.success({
        message: 'Данные системы восстановлены',
        description: `Загружено записей: ${Number(res.data?.total_records || 0).toLocaleString('ru-RU')}. Страница обновится автоматически.`,
        placement: 'topRight',
        duration: 4,
      });

      onClose();
      setTimeout(() => {
        window.location.reload();
      }, 900);
    } catch (err) {
      message.error(extractErrorMessage(err, 'Ошибка восстановления данных из архива'));
    } finally {
      setImporting(false);
    }
  };

  return (
    <Modal
      open={open}
      onCancel={() => {
        if (exporting || importing) return;
        onClose();
      }}
      maskClosable={!exporting && !importing}
      closable={!exporting && !importing}
      title="Экспорт и импорт данных"
      footer={null}
      width={540}
      destroyOnClose
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16, paddingTop: 4 }}>
        <Segmented
          block
          value={mode}
          disabled={exporting || importing}
          onChange={(val) => {
            setMode(val);
            if (val === 'export') {
              loadSummary();
            }
          }}
          options={[
            { label: 'Экспорт', value: 'export', icon: <DownloadOutlined /> },
            { label: 'Импорт', value: 'import', icon: <UploadOutlined /> },
          ]}
        />

        {mode === 'export' ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <Text type="secondary" style={{ fontSize: 13 }}>
              Выгружает полный снимок системы в один ZIP-архив: вакансии, отчёты по неделям,
              финалистов и офферы, историю изменений, журналы, справочники, пользователей,
              делегирования, заметки, API-токены и настройки.
            </Text>

            {summaryLoading ? (
              <div style={{ textAlign: 'center', padding: '28px 0' }}>
                <Spin size="small" />
              </div>
            ) : (
              summary && (
                <>
                  <TableCountsGrid tables={summary.tables} token={token} />
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      fontSize: 12,
                      color: token.colorTextSecondary,
                      padding: '0 2px',
                    }}
                  >
                    <span>
                      Всего записей:{' '}
                      <strong style={{ color: token.colorText }}>
                        {Number(summary.total_records || 0).toLocaleString('ru-RU')}
                      </strong>
                    </span>
                    <span>Версия {summary.app_version}</span>
                  </div>
                </>
              )
            )}

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
              <Button onClick={onClose} disabled={exporting}>
                Закрыть
              </Button>
              <Button
                type="primary"
                icon={<DownloadOutlined />}
                loading={exporting}
                disabled={summaryLoading}
                onClick={handleExport}
              >
                {exporting ? 'Формирование архива...' : 'Скачать архив (.zip)'}
              </Button>
            </div>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <Text type="secondary" style={{ fontSize: 13 }}>
              Загрузите ранее выгруженный ZIP-архив RMS. Система проверит целостность файлов
              и покажет содержимое перед восстановлением.
            </Text>

            {!selectedFile ? (
              <Dragger
                accept=".zip,application/zip"
                maxCount={1}
                showUploadList={false}
                beforeUpload={handleBeforeUpload}
                disabled={importing}
                style={{ padding: '8px 12px' }}
              >
                <p className="ant-upload-drag-icon" style={{ marginBottom: 8 }}>
                  <InboxOutlined style={{ fontSize: 32, color: token.colorPrimary }} />
                </p>
                <p style={{ margin: '0 0 4px', fontSize: 14, fontWeight: 500, color: token.colorText }}>
                  Нажмите или перетащите ZIP-архив сюда
                </p>
                <p style={{ margin: 0, fontSize: 12, color: token.colorTextSecondary }}>
                  Только резервная копия RMS (.zip, до 100 МБ)
                </p>
              </Dragger>
            ) : (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 10,
                  padding: '10px 12px',
                  borderRadius: 8,
                  border: `1px solid ${previewError ? token.colorErrorBorder : token.colorBorderSecondary}`,
                  background: token.colorFillAlter,
                }}
              >
                <Space size={8} style={{ minWidth: 0 }}>
                  {preview ? (
                    <CheckCircleOutlined style={{ color: token.colorSuccess, fontSize: 16 }} />
                  ) : previewError ? (
                    <ExclamationCircleOutlined style={{ color: token.colorError, fontSize: 16 }} />
                  ) : null}
                  <div style={{ minWidth: 0 }}>
                    <div
                      style={{
                        fontSize: 13,
                        fontWeight: 500,
                        color: token.colorText,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                        maxWidth: 370,
                      }}
                    >
                      {selectedFile.name}
                    </div>
                    <div style={{ fontSize: 12, color: token.colorTextSecondary }}>
                      {formatFileSize(selectedFile.size)}
                      {preview?.exported_at ? ` · выгружен ${formatDateTime(preview.exported_at)}` : ''}
                      {preview?.app_version ? ` · ${preview.app_version}` : ''}
                    </div>
                  </div>
                </Space>
                <Button
                  type="text"
                  size="small"
                  icon={<DeleteOutlined />}
                  disabled={importing || previewLoading}
                  onClick={resetImportState}
                />
              </div>
            )}

            {previewLoading && (
              <div style={{ textAlign: 'center', padding: '16px 0' }}>
                <Spin size="small" />
                <div style={{ fontSize: 12, color: token.colorTextSecondary, marginTop: 6 }}>
                  Проверка целостности архива...
                </div>
              </div>
            )}

            {previewError && (
              <Alert type="error" showIcon message={previewError} />
            )}

            {preview && !previewLoading && (
              <>
                <TableCountsGrid tables={preview.tables} token={token} />
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    fontSize: 12,
                    color: token.colorTextSecondary,
                    padding: '0 2px',
                  }}
                >
                  <span>
                    Всего в архиве:{' '}
                    <strong style={{ color: token.colorText }}>
                      {Number(preview.total_records || 0).toLocaleString('ru-RU')}
                    </strong>
                  </span>
                  {preview.exported_by?.email && (
                    <span>Автор: {preview.exported_by.email}</span>
                  )}
                </div>

                <Alert
                  type="warning"
                  showIcon
                  message="Текущие данные системы будут полностью заменены данными из архива"
                  description="Операция выполняется атомарно: при ошибке текущая база не пострадает. Перед импортом рекомендуем скачать свежий архив."
                />

                <Checkbox
                  checked={confirmed}
                  disabled={importing}
                  onChange={(e) => setConfirmed(e.target.checked)}
                >
                  <span style={{ fontSize: 13 }}>
                    Подтверждаю полную замену текущих данных из архива
                  </span>
                </Checkbox>
              </>
            )}

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
              <Button onClick={onClose} disabled={importing}>
                Отмена
              </Button>
              <Button
                type="primary"
                danger
                icon={<UploadOutlined />}
                loading={importing}
                disabled={!preview || !confirmed || previewLoading}
                onClick={handleImport}
              >
                {importing ? 'Восстановление...' : 'Восстановить данные'}
              </Button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
};

export default SystemBackupModal;
