import React, { useState, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Form, Input, Button, message, Spin, Modal, Alert } from 'antd';
import { UserOutlined, LockOutlined, MailOutlined, SafetyCertificateOutlined, CloseCircleOutlined } from '@ant-design/icons';
import { api, queryClient, APP_VERSION } from '../App';
import { tokenStorage } from '../tokenStorage';
import ChangePasswordModal from './ChangePasswordModal';

const cleanEmailInput = (value) =>
  typeof value === 'string' ? value.replace(/[\s\u200B-\u200D\uFEFF]+/g, '') : '';

const isTransientLoginError = (error) => {
  if (!error.response) return true;
  const st = error.response.status;
  return st === 502 || st === 503 || st === 504;
};

const postAuthWithRetry = async (url, payload, maxRetries = 2) => {
  let lastError;
  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    try {
      return await api.post(url, payload);
    } catch (err) {
      lastError = err;
      if (attempt < maxRetries && isTransientLoginError(err)) {
        await new Promise((r) => setTimeout(r, 350 * (attempt + 1)));
        continue;
      }
      throw err;
    }
  }
  throw lastError;
};

const LoginPage = () => {
  const navigate = useNavigate();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [forgotModalOpen, setForgotModalOpen] = useState(false);
  const [forceChangeOpen, setForceChangeOpen] = useState(false);
  const [loginError, setLoginError] = useState('');

  const [requires2fa, setRequires2fa] = useState(false);
  const [tempToken, setTempToken] = useState('');
  const [totpCode, setTotpCode] = useState('');
  const [twoFaLoading, setTwoFaLoading] = useState(false);

  const loginSubmittingRef = useRef(false);
  const twoFaSubmittingRef = useRef(false);

  React.useEffect(() => {
    document.documentElement.setAttribute('data-theme', 'light');
    document.documentElement.classList.remove('dark');
    return () => {
      const userTheme = localStorage.getItem('theme') === 'dark' ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', userTheme);
      if (userTheme === 'dark') {
        document.documentElement.classList.add('dark');
      } else {
        document.documentElement.classList.remove('dark');
      }
    };
  }, []);

  const onFinish = async (values) => {
    if (loginSubmittingRef.current) return;
    loginSubmittingRef.current = true;
    setLoading(true);
    setLoginError('');
    let keepLockedOnNavigate = false;
    try {
      const cleanEmail = cleanEmailInput(values.email).toLowerCase();
      const loginResponse = await postAuthWithRetry('/auth/login', {
        email: cleanEmail,
        password: values.password,
      });

      const data = loginResponse.data;

      if (data.requires_2fa) {
        setTempToken(data.temp_token);
        setRequires2fa(true);
        return;
      }

      keepLockedOnNavigate = await _finalizeLogin(data);
    } catch (error) {
      handleLoginError(error);
    } finally {
      if (!keepLockedOnNavigate) {
        setLoading(false);
        loginSubmittingRef.current = false;
      }
    }
  };

  const handleTwoFaSubmit = async () => {
    if (twoFaSubmittingRef.current) return;
    if (!totpCode || totpCode.length !== 6) {
      setLoginError('Введите 6-значный код из приложения-аутентификатора');
      return;
    }
    twoFaSubmittingRef.current = true;
    setTwoFaLoading(true);
    setLoginError('');
    let keepLockedOnNavigate = false;
    try {
      const resp = await postAuthWithRetry('/auth/2fa/verify', {
        temp_token: tempToken,
        code: totpCode,
      });
      keepLockedOnNavigate = await _finalizeLogin(resp.data);
    } catch (error) {
      handleLoginError(error);
    } finally {
      if (!keepLockedOnNavigate) {
        setTwoFaLoading(false);
        twoFaSubmittingRef.current = false;
      }
    }
  };

  const _finalizeLogin = async (data) => {
    const { access_token, refresh_token, is_temporary_password, user } = data;
    queryClient.clear();
    tokenStorage.clear();
    tokenStorage.setAccess(access_token);
    if (refresh_token) {
      tokenStorage.setRefresh(refresh_token);
    }

    if (user) {
      tokenStorage.setUser(user);
    }

    api.defaults.headers.common.Authorization = `Bearer ${access_token}`;

    if (is_temporary_password) {
      setForceChangeOpen(true);
      return false;
    }

    message.success('Вход выполнен');
    navigate('/');
    return true;
  };

  const handleLoginError = (error) => {
    if (!error.response) {
      if (error.code === 'ECONNABORTED') {
        setLoginError('Сервер не ответил вовремя. Попробуйте войти ещё раз.');
      } else {
        setLoginError('Нет соединения с сервером. Проверьте подключение или обновите страницу.');
      }
      return;
    }

    const st = error.response.status;
    const detail = typeof error.response?.data?.detail === 'string' ? error.response.data.detail : '';

    if (st === 401) {
      setLoginError(detail || 'Неверный email или пароль');
    } else if (st === 403) {
      setLoginError(detail || 'Учётная запись деактивирована. Обратитесь к администратору.');
    } else if (st === 429) {
      setLoginError(detail || 'Слишком много попыток входа. Подождите несколько минут.');
    } else if (st === 422) {
      setLoginError('Проверьте правильность формата email и пароля');
    } else if (st >= 500) {
      setLoginError(detail || 'Сервер временно недоступен. Попробуйте ещё раз через несколько секунд.');
    } else {
      setLoginError(detail || 'Ошибка авторизации');
    }
  };

  const handleForceChangeSuccess = async () => {
    setForceChangeOpen(false);

    try {
      const userResponse = await api.get('/auth/me');
      tokenStorage.setUser(userResponse.data);
    } catch {

    }
    message.success('Пароль обновлен');
    navigate('/');
  };

  return (
    <div className="login-container">
      <div className="login-card">
        <div className="login-logo">
          <h1>RMS</h1>
          <p>Система управления рекрутментом</p>
        </div>

        {}
        {loginError && (
          <Alert
            message="Ошибка входа"
            description={loginError}
            type="error"
            showIcon
            icon={<CloseCircleOutlined />}
            style={{ marginBottom: 16 }}
            data-testid="login-error-alert"
          />
        )}

        {}
        {!requires2fa && !forgotModalOpen && (
          <Spin spinning={loading}>
            <Form
              form={form}
              name="login"
              onFinish={onFinish}
              layout="vertical"
              size="large"
              preserve={true}
            >
              <Form.Item
                name="email"
                normalize={(v) => (typeof v === 'string' ? cleanEmailInput(v) : v)}
                rules={[
                  { required: true, message: 'Введите email' },
                  { type: 'email', message: 'Неверный формат email' },
                ]}
              >
                <Input
                  prefix={<UserOutlined />}
                  placeholder="Email"
                  autoComplete="username"
                  inputMode="email"
                  data-testid="login-email"
                />
              </Form.Item>

              <Form.Item
                name="password"
                rules={[{ required: true, message: 'Введите пароль' }]}
              >
                <Input.Password
                  prefix={<LockOutlined />}
                  placeholder="Пароль"
                  autoComplete="current-password"
                  data-testid="login-password"
                />
              </Form.Item>

              <Form.Item>
                <Button
                  type="primary"
                  htmlType="submit"
                  block
                  loading={loading}
                  disabled={loading}
                  data-testid="login-submit"
                >
                  Войти
                </Button>
              </Form.Item>
            </Form>
          </Spin>
        )}

        {}
        {requires2fa && (
          <div>
            <Alert
              message="Двухфакторная аутентификация"
              description="Введите 6-значный код из приложения-аутентификатора (Aladdin TOTP, Google Authenticator и др.)"
              type="info"
              showIcon
              icon={<SafetyCertificateOutlined />}
              style={{ marginBottom: 16 }}
            />
            <Input
              prefix={<SafetyCertificateOutlined />}
              placeholder="000000"
              maxLength={6}
              size="large"
              value={totpCode}
              onChange={(e) => setTotpCode(e.target.value.replace(/\D/g, ''))}
              onPressEnter={handleTwoFaSubmit}
              style={{ marginBottom: 12, letterSpacing: 8, textAlign: 'center', fontSize: 20 }}
              data-testid="totp-code-input"
            />
            <Button
              type="primary"
              block
              size="large"
              loading={twoFaLoading}
              disabled={twoFaLoading}
              onClick={handleTwoFaSubmit}
              data-testid="totp-submit"
            >
              Подтвердить
            </Button>
            <Button
              type="link"
              block
              style={{ marginTop: 8 }}
              onClick={() => { setRequires2fa(false); setTotpCode(''); setLoginError(''); }}
            >
              ← Назад
            </Button>
          </div>
        )}

        {!requires2fa && !forgotModalOpen && (
          <div style={{ textAlign: 'center' }}>
            <Button
              type="link"
              onClick={() => { setForgotModalOpen(true); setLoginError(''); }}
              style={{ padding: 0, fontSize: 13 }}
              data-testid="forgot-password-link"
            >
              Забыли пароль?
            </Button>
          </div>
        )}

        {forgotModalOpen && (
          <div>
            <div style={{ textAlign: 'center', padding: '20px 0' }}>
              <SafetyCertificateOutlined style={{ fontSize: 48, color: '#1890ff', marginBottom: 16 }} />
              <h3 style={{ marginBottom: 16 }}>Восстановление пароля</h3>
              <p style={{ color: '#595959', fontSize: 14 }}>
                В целях безопасности автоматический сброс пароля отключен. 
                <br /><br />
                Пожалуйста, обратитесь к <strong>Главному администратору</strong> вашей системы для получения нового временного пароля.
              </p>
            </div>
            <Button
              type="primary"
              block
              size="large"
              style={{ marginTop: 16 }}
              onClick={() => { setForgotModalOpen(false); }}
            >
              Понятно, вернуться к входу
            </Button>
          </div>
        )}
      </div>

      {}
      <ChangePasswordModal
        open={forceChangeOpen}
        onSuccess={handleForceChangeSuccess}
        forced={true}
        loginContext={true}
      />

      <div style={{
        position: 'fixed',
        bottom: 12,
        right: 16,
        fontSize: 12,
        color: '#475569',
        fontWeight: 500,
        background: 'rgba(255, 255, 255, 0.85)',
        border: '1px solid rgba(255, 255, 255, 0.5)',
        padding: '3px 8px',
        borderRadius: 4,
        boxShadow: '0 1px 3px rgba(0,0,0,0.08)',
        backdropFilter: 'blur(8px)',
      }}>
        RMS {APP_VERSION}
      </div>
    </div>
  );
};

export default LoginPage;