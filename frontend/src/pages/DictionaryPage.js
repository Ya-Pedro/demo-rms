import { tokenStorage } from '../tokenStorage';
import React, { useState, useEffect, useRef } from 'react';
import { Table, Button, Select, Space, Tag, Modal, Form, Input, InputNumber, message, Popconfirm, Alert, Checkbox, App } from 'antd';
import { PlusOutlined, EditOutlined, DeleteOutlined, LockOutlined } from '@ant-design/icons';
import { api } from '../App';
import useIsMobile from '../hooks/useIsMobile';

const DICTIONARY_TYPES = [
  { value: 'specialist_level', label: 'Уровень специалиста' },
  { value: 'vacancy_status', label: 'Статус вакансии' },
  { value: 'it_role', label: 'IT роль' },
  { value: 'project', label: 'Проект' },
  { value: 'source', label: 'Источник' },
  { value: 'employment_type', label: 'Вид занятости' },
  { value: 'replacement_type', label: 'Тип замены' },
  { value: 'feasibility', label: 'ТЭО проекта' },
  { value: 'block', label: 'Блок' },
  { value: 'admin_manager', label: 'Административный руководитель' },
  { value: 'internal_transfer', label: 'Внутренний перевод' },
  { value: 'offer_rejection_reason', label: 'Причина отказа от Оффера' },
  { value: 'finalist_rejection_reason', label: 'Причина отказа финалисту' },
];

const DictionaryPage = () => {
  const [form] = Form.useForm();
  const isMobile = useIsMobile();
  const { modal } = App.useApp();
  
  const [selectedType, setSelectedType] = useState('specialist_level');
  const [modalVisible, setModalVisible] = useState(false);
  const [editingItem, setEditingItem] = useState(null);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState([]);
  const [tableLoading, setTableLoading] = useState(false);
  const tableWrapRef = useRef(null);
  const [tableScrollY, setTableScrollY] = useState(540);

  useEffect(() => {
    if (isMobile) return undefined;
    const el = tableWrapRef.current;
    if (!el) return undefined;
    const recalc = () => {
      const wrapH = el.clientHeight;
      if (!wrapH) return;
      const titleEl = el.querySelector('.ant-table-title');
      const headEl = el.querySelector('.ant-table-thead');
      const titleH = titleEl ? titleEl.getBoundingClientRect().height : 0;
      const headH = headEl ? headEl.getBoundingClientRect().height : 40;
      const nextY = Math.max(220, Math.floor(wrapH - titleH - headH - 4));
      setTableScrollY((prev) => (Math.abs(prev - nextY) > 1 ? nextY : prev));
    };
    const rafId = requestAnimationFrame(recalc);
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(recalc) : null;
    if (ro) ro.observe(el);
    window.addEventListener('resize', recalc, { passive: true });
    return () => {
      cancelAnimationFrame(rafId);
      if (ro) ro.disconnect();
      window.removeEventListener('resize', recalc);
    };
  }, [data.length, selectedType, isMobile]);

  const user = tokenStorage.getUser() || {};
  const isAdmin = user.role === 'admin' || user.role === 'superadmin';

  React.useEffect(() => {
    loadData();
  }, [selectedType]);

  const loadData = async () => {
    setTableLoading(true);
    try {
      const response = await api.get('/dictionaries', {
        params: {
          type: selectedType,
          skip: 0,
          limit: 500,
          is_active: null,
        },
      });
      setData(response.data.items || []);
    } catch (error) {
      console.error('Failed to fetch dictionaries:', error);
      message.error('Ошибка загрузки справочника');
    } finally {
      setTableLoading(false);
    }
  };

  const columns = [
    {
      title: 'ID',
      dataIndex: 'id',
      width: 95,
      align: 'center',
      render: (id) => <span style={{ whiteSpace: 'nowrap', fontWeight: 500 }}>{id}</span>,
    },
    {
      title: 'Значение',
      dataIndex: 'value',
      ellipsis: true,
      render: (val) => <span style={{ fontWeight: 500 }}>{val}</span>,
    },
    {
      title: 'Описание',
      dataIndex: 'description',
      width: 220,
      ellipsis: true,
      render: (desc) => (
        <span style={{ color: '#8c8c8c' }} title={desc || ''}>
          {desc || '—'}
        </span>
      ),
    },
    {
      title: 'Порядок',
      dataIndex: 'sort_order',
      width: 100,
      align: 'center',
    },
    {
      title: 'Активен',
      dataIndex: 'is_active',
      width: 100,
      align: 'center',
      render: (val) => (
        <Tag color={val ? 'success' : 'default'}>
          {val ? 'Да' : 'Нет'}
        </Tag>
      ),
    },
  ];

  if (isAdmin) {
    columns.push({
      title: 'Действия',
      width: 100,
      align: 'center',
      render: (_, record) => (
        <Space size="small">
          <Button
            type="text"
            size="small"
            icon={<EditOutlined />}
            onClick={() => handleEdit(record)}
            data-testid={`edit-dict-${record.id}`}
          />
          <Popconfirm
            title="Удалить элемент навсегда?"
            description="Если значение используется в вакансиях — удаление будет запрещено."
            onConfirm={() => handleDelete(record.id)}
            okText="Удалить"
            okType="danger"
            cancelText="Отмена"
          >
            <Button
              type="text"
              size="small"
              danger
              icon={<DeleteOutlined />}
              data-testid={`delete-dict-${record.id}`}
            />
          </Popconfirm>
        </Space>
      ),
    });
  }

  const handleCreate = () => {
    if (!isAdmin) {
      message.warning('Только администраторы могут добавлять элементы справочника');
      return;
    }
    setEditingItem(null);
    form.resetFields();
    form.setFieldsValue({ type: selectedType, sort_order: 0 });
    setModalVisible(true);
  };

  const handleEdit = (record) => {
    if (!isAdmin) {
      message.warning('Только администраторы могут редактировать справочники');
      return;
    }
    setEditingItem(record);
    form.setFieldsValue(record);
    setModalVisible(true);
  };

  const handleSave = async () => {
    if (!isAdmin) {
      message.error('Недостаточно прав');
      return;
    }
    
    try {
      const values = await form.validateFields();
      setLoading(true);

      if (editingItem) {
        // При редактировании: проверяем дубликат среди других элементов (не считая себя)
        const trimmed = values.value.trim().toLowerCase();
        const duplicate = data.find(
          item => item.id !== editingItem.id && item.value.trim().toLowerCase() === trimmed
        );
        if (duplicate) {
          setLoading(false);
          modal.warning({
            title: 'Такое значение уже существует',
            content: `Элемент «${duplicate.value}» (ID: ${duplicate.id}) уже есть в этом справочнике. Измените значение на уникальное.`,
            okText: 'Понятно',
          });
          return;
        }
        await api.patch(`/dictionaries/${editingItem.id}`, {
          value: values.value,
          description: values.description,
          sort_order: values.sort_order,
          is_active: values.is_active,
        });
        message.success('Элемент обновлен');
      } else {
        // При создании: проверяем дубликат среди всех существующих элементов
        const trimmed = values.value.trim().toLowerCase();
        const duplicate = data.find(
          item => item.value.trim().toLowerCase() === trimmed
        );
        if (duplicate) {
          setLoading(false);
          modal.confirm({
            title: 'Такое значение уже существует',
            content: (
              <span>
                Элемент <b>«{duplicate.value}»</b> (ID: {duplicate.id}, активен: {duplicate.is_active ? 'да' : 'нет'}) уже есть в этом справочнике.
                <br /><br />
                Добавить дубликат всё равно?
              </span>
            ),
            okText: 'Нет, отменить',
            cancelText: 'Да, добавить',
            okType: 'primary',
            onOk() {},
            async onCancel() {
              setLoading(true);
              try {
                await api.post('/dictionaries', values);
                message.success('Элемент создан');
                setModalVisible(false);
                loadData();
              } catch (err) {
                message.error(err.response?.data?.detail || 'Ошибка сохранения');
              } finally {
                setLoading(false);
              }
            },
          });
          return;
        }
        await api.post('/dictionaries', values);
        message.success('Элемент создан');
      }

      setModalVisible(false);
      loadData();
    } catch (error) {
      console.error('Save error:', error);
      if (error.response?.status === 403) {
        message.error('Недостаточно прав для выполнения операции');
      } else {
        message.error(error.response?.data?.detail || 'Ошибка сохранения');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (id) => {
    if (!isAdmin) {
      message.error('Недостаточно прав');
      return;
    }
    
    try {
      await api.delete(`/dictionaries/${id}`);
      message.success('Элемент удалён');
      loadData();
    } catch (error) {
      if (error.response?.status === 403) {
        message.error('Недостаточно прав для выполнения операции');
      } else if (error.response?.status === 409) {
        message.error(error.response.data.detail || 'Элемент используется в вакансиях — удаление невозможно');
      } else {
        message.error('Ошибка удаления');
      }
    }
  };

  const getCurrentTypeLabel = () => {
    const type = DICTIONARY_TYPES.find(t => t.value === selectedType);
    return type?.label || selectedType;
  };

  return (
    <div
      data-testid="dictionary-page"
      style={
        isMobile
          ? undefined
          : { display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, height: '100%' }
      }
    >
      <div className="page-header" style={isMobile ? undefined : { marginBottom: 10, paddingBottom: 10, flexShrink: 0 }}>
        <h1>Справочники</h1>
        <Space>
          <span>Тип:</span>
          <Select
            value={selectedType}
            onChange={setSelectedType}
            options={DICTIONARY_TYPES}
            style={{ width: isMobile ? '100%' : 250 }}
            data-testid="dictionary-type-selector"
          />
          {isAdmin && (
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={handleCreate}
              data-testid="create-dictionary-button"
            >
              Добавить
            </Button>
          )}
        </Space>
      </div>

      {!isAdmin && (
        <Alert
          message="Режим просмотра"
          description="Только администраторы могут добавлять и редактировать справочники."
          type="info"
          showIcon
          icon={<LockOutlined />}
          style={{ marginBottom: 10, flexShrink: 0 }}
        />
      )}

      <div ref={tableWrapRef} style={isMobile ? undefined : { flex: 1, minHeight: 0, overflow: 'hidden' }}>
        <Table
          columns={columns}
          dataSource={data}
          rowKey="id"
          size="small"
          bordered
          loading={tableLoading}
          pagination={false}
          scroll={{ x: isMobile ? 600 : undefined, y: isMobile ? 'calc(100vh - 240px)' : tableScrollY }}
          title={() => <strong>{getCurrentTypeLabel()}</strong>}
        />
      </div>

      <Modal
        title={editingItem ? 'Редактирование элемента' : 'Новый элемент'}
        open={modalVisible}
        onCancel={() => setModalVisible(false)}
        onOk={handleSave}
        confirmLoading={loading}
        okText="Сохранить"
        cancelText="Отмена"
        width={isMobile ? '95vw' : undefined}
      >
        <Form form={form} layout="vertical" style={{ marginTop: 16 }}>
          <Form.Item
            name="type"
            label="Тип"
            rules={[{ required: true }]}
          >
            <Select options={DICTIONARY_TYPES} disabled={!!editingItem} />
          </Form.Item>
          <Form.Item
            name="value"
            label="Значение"
            rules={[{ required: true, message: 'Введите значение' }]}
          >
            <Input placeholder="Введите значение" data-testid="dictionary-value-input" />
          </Form.Item>
          <Form.Item name="description" label="Описание">
            <Input.TextArea rows={3} placeholder="Описание (необязательно)" />
          </Form.Item>
          <Form.Item name="sort_order" label="Порядок сортировки" initialValue={0}>
            <InputNumber min={0} style={{ width: '100%' }} />
          </Form.Item>
          {editingItem && (
            <Form.Item name="is_active" valuePropName="checked" label="Статус">
              <Checkbox>Активен</Checkbox>
            </Form.Item>
          )}
        </Form>
      </Modal>
    </div>
  );
};

export default DictionaryPage;