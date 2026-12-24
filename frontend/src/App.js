import React, { useState, useEffect, useRef, useCallback, createContext, useMemo } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useNavigate, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ConfigProvider, App as AntApp, Layout, Menu, Button, Dropdown, Space, Avatar, message, Modal, Drawer, theme } from 'antd';
import {
  TableOutlined,
  UserOutlined,
  SettingOutlined,
  LogoutOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  KeyOutlined,
  FileTextOutlined,
  SafetyCertificateOutlined,
  BarChartOutlined,
  CloseOutlined,
  BulbOutlined,
  EditOutlined,
  ApiOutlined,
  MailOutlined,
  AuditOutlined,
  DatabaseOutlined,
} from '@ant-design/icons';

export const ThemeContext = createContext({
  isDarkMode: false,
  toggleTheme: () => {},
});
import ruRU from 'antd/locale/ru_RU';
import { useIsMobile } from './hooks/useIsMobile';
import dayjs from 'dayjs';
import 'dayjs/locale/ru';
import axios from 'axios';
import { tokenStorage } from './tokenStorage';

import LoginPage from './pages/LoginPage';
import DashboardPage from './pages/DashboardPage';
import DictionaryPage from './pages/DictionaryPage';
import UsersPage from './pages/UsersPage';
import ReportsPage from './pages/ReportsPage';
import EventsPage from './pages/EventsPage';
import DashboardsPage from './pages/DashboardsPage';
import NotesPage from './pages/NotesPage';
import IntegrationsPage from './pages/IntegrationsPage';
import ChangePasswordModal from './pages/ChangePasswordModal';
import TwoFactorSettings from './components/TwoFactorSettings';
import SmtpSettingsModal from './components/SmtpSettingsModal';
import SystemBackupModal from './components/SystemBackupModal';
import ErrorBoundary from './components/ErrorBoundary';

import './App.css';

dayjs.locale('ru');

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';

const idleMinutes = Number(process.env.REACT_APP_IDLE_TIMEOUT_MINUTES);
const IDLE_TIMEOUT_MS = (idleMinutes && idleMinutes >= 60 ? idleMinutes : 12 * 60) * 60 * 1000;

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

const PUBLIC_AUTH_ENDPOINTS = [
  '/auth/login',
  '/auth/2fa/verify',
  '/auth/refresh',
  '/auth/forgot-password',
];

const isPublicAuthRequest = (url = '') =>
  PUBLIC_AUTH_ENDPOINTS.some((endpoint) => url.includes(endpoint));

const api = axios.create({
  baseURL: BACKEND_URL ? `${BACKEND_URL}/api` : '/api',
  timeout: 120000,
});

api.interceptors.request.use((config) => {
  if (isPublicAuthRequest(config.url)) {
    if (config.headers) {
      if (typeof config.headers.delete === 'function') {
        config.headers.delete('Authorization');
      } else {
        delete config.headers.Authorization;
      }
    }
    return config;
  }
  const token = tokenStorage.getAccess();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
    config._sentWithToken = token;
  }
  return config;
});

let isRefreshing = false;
let failedQueue = [];

const processQueue = (error, token = null) => {
  failedQueue.forEach(({ resolve, reject }) => {
    if (error) {
      reject(error);
    } else {
      resolve(token);
    }
  });
  failedQueue = [];
};

const rawVersion = process.env.REACT_APP_VERSION || 'v0.6.2';
export const APP_VERSION = rawVersion.startsWith('v') ? rawVersion : `v${rawVersion}`;

const forceLogout = () => {
  if (window.location.pathname === '/login') return;
  delete api.defaults.headers.common.Authorization;
  queryClient.clear();
  tokenStorage.clear();
  window.location.href = '/login';
};

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;

    const isLoginPage = window.location.pathname === '/login';
    const isPublicAuth = isPublicAuthRequest(originalRequest?.url);

    const isTokenError = error.response?.status === 401;

    if (!isTokenError || isLoginPage || isPublicAuth) {
      return Promise.reject(error);
    }

    if (originalRequest._retry) {
      return Promise.reject(error);
    }

    // Если токен в storage уже обновился (другой вкладкой или свежим логином), повторяем с ним
    const currentAccess = tokenStorage.getAccess();
    if (originalRequest._sentWithToken && currentAccess && originalRequest._sentWithToken !== currentAccess) {
      originalRequest._retry = true;
      if (originalRequest.headers) {
        if (typeof originalRequest.headers.set === 'function') {
          originalRequest.headers.set('Authorization', `Bearer ${currentAccess}`);
        } else {
          originalRequest.headers.Authorization = `Bearer ${currentAccess}`;
        }
      }
      return api(originalRequest);
    }

    if (isRefreshing) {
      return new Promise((resolve, reject) => {
        failedQueue.push({ resolve, reject });
      })
        .then((newToken) => {
          if (originalRequest.headers) {
            if (typeof originalRequest.headers.set === 'function') {
              originalRequest.headers.set('Authorization', `Bearer ${newToken}`);
            } else {
              originalRequest.headers.Authorization = `Bearer ${newToken}`;
            }
          }
          return api(originalRequest);
        })
        .catch((err) => Promise.reject(err));
    }

    originalRequest._retry = true;
    isRefreshing = true;

    const refreshToken = tokenStorage.getRefresh();

    if (!refreshToken) {
      processQueue(error, null);
      isRefreshing = false;
      forceLogout();
      return Promise.reject(error);
    }

    try {
      const { data } = await axios.post(
        `${api.defaults.baseURL}/auth/refresh`,
        { refresh_token: refreshToken }
      );

      const newToken = data.access_token;
      tokenStorage.setAccess(newToken);

      if (data.refresh_token) {
        tokenStorage.setRefresh(data.refresh_token);
      }

      api.defaults.headers.common.Authorization = `Bearer ${newToken}`;

      processQueue(null, newToken);

      if (originalRequest.headers) {
        if (typeof originalRequest.headers.set === 'function') {
          originalRequest.headers.set('Authorization', `Bearer ${newToken}`);
        } else {
          originalRequest.headers.Authorization = `Bearer ${newToken}`;
        }
      }
      return api(originalRequest);

    } catch (refreshError) {
      processQueue(refreshError, null);
      if (refreshError.response && (refreshError.response.status === 401 || refreshError.response.status === 403)) {
        forceLogout();
      }
      return Promise.reject(refreshError);

    } finally {
      isRefreshing = false;
    }
  }
);

export { api };

const { Header, Sider, Content } = Layout;

const getThemeConfig = (isDark) => ({
  algorithm: isDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
  token: isDark ? {
    colorPrimary: '#58a6ff',
    colorInfo: '#58a6ff',
    colorSuccess: '#238636',
    colorWarning: '#d29922',
    colorError: '#f85149',
    colorTextBase: '#e6edf3',
    colorTextSecondary: '#8b949e',
    colorTextPlaceholder: 'rgba(255, 255, 255, 0.45)',
    colorBgBase: '#0d1117',
    colorBgLayout: '#0d1117',
    colorBgContainer: '#161b22',
    colorBgElevated: '#161b22',
    colorBorder: 'rgba(240, 246, 252, 0.1)',
    colorBorderSecondary: 'rgba(240, 246, 252, 0.06)',
    fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
    borderRadius: 6,
    boxShadow: 'none',
    boxShadowSecondary: '0 2px 8px rgba(0, 0, 0, 0.3)',
  } : {
    colorPrimary: '#4f46e5',
    colorInfo: '#3b82f6',
    colorSuccess: '#16a34a',
    colorWarning: '#d97706',
    colorError: '#dc2626',
    colorTextBase: '#0f172a',
    colorTextSecondary: '#475569',
    colorBgBase: '#ffffff',
    colorBgLayout: '#f8fafc',
    colorBorder: 'rgba(15, 23, 42, 0.08)',
    colorBorderSecondary: 'rgba(15, 23, 42, 0.04)',
    fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
    borderRadius: 6,
    wireframe: false,
    boxShadow: 'none',
    boxShadowSecondary: '0 2px 8px rgba(15, 23, 42, 0.04)',
  },
  components: isDark ? {
    Layout: {
      siderBg: '#161b22',
      headerBg: '#161b22',
    },
    Menu: {
      itemBg: 'transparent',
      itemSelectedBg: 'rgba(88, 166, 255, 0.12)',
      itemSelectedColor: '#58a6ff',
      itemHoverBg: 'rgba(240, 246, 252, 0.06)',
      itemBorderRadius: 6,
    },
    Table: {
      headerBg: '#161b22',
      headerColor: '#e6edf3',
      rowHoverBg: 'rgba(240, 246, 252, 0.04)',
      borderColor: 'rgba(240, 246, 252, 0.1)',
      headerBorderRadius: 6,
    },
    Card: {
      colorBgContainer: '#161b22',
      colorBorderSecondary: 'rgba(240, 246, 252, 0.1)',
      borderRadiusLG: 10,
    },
    Button: {
      borderRadius: 6,
      controlHeight: 36,
      controlHeightSM: 26,
      contentFontSizeSM: 12,
      fontWeight: 500,
    },
    Input: {
      borderRadius: 6,
      controlHeight: 36,
      controlHeightSM: 26,
      inputFontSizeSM: 12,
    },
    Select: {
      borderRadius: 6,
      controlHeight: 36,
      controlHeightSM: 26,
      fontSizeSM: 12,
    },
    DatePicker: {
      controlHeightSM: 26,
      inputFontSizeSM: 12,
    },
  } : {
    Layout: {
      siderBg: '#ffffff',
      headerBg: '#ffffff',
    },
    Menu: {
      itemBg: 'transparent',
      itemSelectedBg: 'rgba(79, 70, 229, 0.08)',
      itemSelectedColor: '#4f46e5',
      itemBorderRadius: 6,
      itemMarginInline: 8,
    },
    Table: {
      headerBg: '#f8fafc',
      headerColor: '#475569',
      rowHoverBg: '#f1f5f9',
      cellPaddingBlock: 12,
      borderColor: 'rgba(15, 23, 42, 0.08)',
      headerBorderRadius: 6,
    },
    Card: {
      borderRadiusLG: 10,
      boxShadow: 'none',
      colorBorderSecondary: 'rgba(15, 23, 42, 0.08)',
    },
    Button: {
      borderRadius: 6,
      controlHeight: 36,
      controlHeightSM: 26,
      contentFontSizeSM: 12,
      fontWeight: 500,
    },
    Input: {
      borderRadius: 6,
      controlHeight: 36,
      controlHeightSM: 26,
      inputFontSizeSM: 12,
      hoverBorderColor: '#4f46e5',
      activeBorderColor: '#4f46e5',
    },
    Select: {
      borderRadius: 6,
      controlHeight: 36,
      controlHeightSM: 26,
      fontSizeSM: 12,
    },
    DatePicker: {
      controlHeightSM: 26,
      inputFontSizeSM: 12,
    },
  }
});

const MainLayout = ({ children }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const isMobile = useIsMobile();
  const { isDarkMode, toggleTheme } = React.useContext(ThemeContext);
  const [user, setUser] = useState(null);
  const [changePasswordOpen, setChangePasswordOpen] = useState(false);
  const [twoFactorOpen, setTwoFactorOpen] = useState(false);
  const [smtpModalOpen, setSmtpModalOpen] = useState(false);
  const [backupModalOpen, setBackupModalOpen] = useState(false);

  const isSmtpManager = useMemo(() => {
    const email = (user?.email || '').trim().toLowerCase();
    return email === 'yuliya.e.novikova@rt.ru' || email === 'irek.nasibullin@rt.ru';
  }, [user]);

  const isFullBackupManager = useMemo(() => {
    const email = (user?.email || '').trim().toLowerCase();
    return user?.role === 'superadmin' && email === 'yuliya.e.novikova@rt.ru';
  }, [user]);

  const refreshUser = async () => {
    try {
      const resp = await api.get('/auth/me');
      const updated = resp.data;
      setUser(updated);
      tokenStorage.setUser(updated);
    } catch (e) {

    }
  };

  useEffect(() => {
    const storedUser = tokenStorage.getAccess() ? tokenStorage.getUser() : null;
    if (storedUser) {
      setUser(storedUser);
    } else if (tokenStorage.getAccess()) {
      refreshUser();
    }
  }, []);

  const getSelectedKey = () => {
    const path = location.pathname;
    if (path === '/dictionary') return 'dictionary';
    if (path === '/users') return 'users';
    if (path === '/reports') return 'reports';
    if (path === '/events') return 'events';
    if (path === '/notes') return 'notes';
    if (path === '/dashboards') return 'dashboards';
    if (path === '/integrations') return 'integrations';
    return 'dashboard';
  };

  const handleLogout = useCallback(() => {
    delete api.defaults.headers.common.Authorization;
    queryClient.clear();
    tokenStorage.clear();
    navigate('/login');
  }, [navigate]);

  const idleTimerRef = useRef(null);

  const resetIdleTimer = useCallback(() => {
    if (idleTimerRef.current) clearTimeout(idleTimerRef.current);
    idleTimerRef.current = setTimeout(() => {
      handleLogout();
    }, IDLE_TIMEOUT_MS);
  }, [handleLogout]);

  useEffect(() => {
    const events = ['mousemove', 'mousedown', 'keydown', 'touchstart', 'scroll', 'click'];
    events.forEach(e => window.addEventListener(e, resetIdleTimer, { passive: true }));
    window.addEventListener('focus', resetIdleTimer);
    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        resetIdleTimer();
      }
    };
    document.addEventListener('visibilitychange', handleVisibility);
    resetIdleTimer();

    return () => {
      events.forEach(e => window.removeEventListener(e, resetIdleTimer));
      window.removeEventListener('focus', resetIdleTimer);
      document.removeEventListener('visibilitychange', handleVisibility);
      if (idleTimerRef.current) clearTimeout(idleTimerRef.current);
    };
  }, [resetIdleTimer]);

  const isAdmin = user?.role === 'admin' || user?.role === 'superadmin';

  const menuItems = [
    {
      key: 'dashboard',
      icon: <TableOutlined />,
      label: 'Вакансии',
      onClick: () => navigate('/'),
    },
  ];

  menuItems.push({
    key: 'reports',
    icon: <FileTextOutlined />,
    label: 'Отчеты',
    onClick: () => navigate('/reports'),
  });

  menuItems.push({
    key: 'events',
    icon: <AuditOutlined />,
    label: 'История и офферы',
    onClick: () => navigate('/events'),
  });

  menuItems.push({
    key: 'notes',
    icon: <EditOutlined />,
    label: 'Заметки',
    onClick: () => navigate('/notes'),
  });

  if (isAdmin) {
    menuItems.push({
      key: 'dashboards',
      icon: <BarChartOutlined />,
      label: 'Дашборды',
      onClick: () => navigate('/dashboards'),
    });
  }

  if (isAdmin) {
    menuItems.push({
      key: 'dictionary',
      icon: <SettingOutlined />,
      label: 'Справочники',
      onClick: () => navigate('/dictionary'),
    });
  }

  if (isAdmin) {
    menuItems.push({
      key: 'users',
      icon: <UserOutlined />,
      label: 'Пользователи',
      onClick: () => navigate('/users'),
    });
  }

  if (isAdmin) {
    menuItems.push({
      key: 'integrations',
      icon: <ApiOutlined />,
      label: 'Интеграции API',
      onClick: () => navigate('/integrations'),
    });
  }

  const userMenuItems = [
    {
      key: 'profile',
      label: (
        <Space direction="vertical" size={0}>
          <span style={{ fontWeight: 500, color: isDarkMode ? '#ffffff' : '#0f172a' }}>{user?.full_name}</span>
          <span style={{ fontSize: 12, color: isDarkMode ? '#a3a3a3' : '#475569' }}>{user?.email}</span>
          <span style={{ fontSize: 11, color: isDarkMode ? '#58a6ff' : '#0050B3', fontWeight: 600 }}>
            {user?.role === 'superadmin' ? 'Суперадмин' : user?.role === 'admin' ? 'Админ' : 'Рекрутер'}
          </span>
        </Space>
      ),
      disabled: true,
    },
    { type: 'divider' },
    {
      key: 'theme',
      icon: <BulbOutlined />,
      label: isDarkMode ? 'Светлая тема' : 'Темная тема',
      onClick: toggleTheme,
    },
    {
      key: '2fa',
      icon: <SafetyCertificateOutlined />,
      label: user?.is_2fa_enabled ? '2FA: включена' : '2FA: настроить',
      onClick: () => setTwoFactorOpen(true),
    },
    ...(isSmtpManager ? [
      {
        key: 'change-password',
        icon: <KeyOutlined />,
        label: 'Сменить пароль',
        onClick: () => setChangePasswordOpen(true),
      },
      {
        key: 'smtp-settings',
        icon: <MailOutlined />,
        label: 'Пароль почты',
        onClick: () => setSmtpModalOpen(true),
      },
    ] : []),
    ...(isFullBackupManager ? [
      {
        key: 'system-backup',
        icon: <DatabaseOutlined />,
        label: 'Экспорт и импорт данных',
        onClick: () => setBackupModalOpen(true),
      },
    ] : []),
    {
      key: 'version',
      label: <span style={{ fontSize: 12, color: isDarkMode ? '#8b949e' : '#64748b' }}>Версия {APP_VERSION}</span>,
      disabled: true,
    },
    {
      key: 'logout',
      icon: <LogoutOutlined />,
      label: 'Выйти',
      onClick: handleLogout,
    },
  ];

  const isFullHeightTable = !isMobile && (
    location.pathname === '/' ||
    location.pathname === '/dashboard' ||
    location.pathname === '/reports' ||
    location.pathname === '/users' ||
    location.pathname === '/dictionary'
  );

  return (
    <Layout style={{
      ...(isFullHeightTable ? { height: '100vh', overflow: 'hidden' } : { minHeight: '100vh' }),
      background: 'var(--layout-bg)',
      display: 'flex',
      flexDirection: 'column',
    }}>
      <Header style={{ 
        position: 'sticky',
        top: 0,
        zIndex: 1000,
        width: '100%',
        height: 56,
        padding: isMobile ? '0 16px' : '0 32px', 
        background: 'var(--header-bg)', 
        display: 'flex', 
        alignItems: 'center', 
        justifyContent: 'space-between',
        borderBottom: '1px solid var(--border-color)',
        boxShadow: 'none',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 28, flex: 1 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            {isMobile && (
              <Button
                type="text"
                icon={<MenuUnfoldOutlined />}
                onClick={() => setMobileMenuOpen(true)}
                data-testid="sidebar-toggle"
              />
            )}
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginRight: 20 }}>
              <span style={{ 
                fontSize: 24, 
                fontWeight: 700, 
                background: 'linear-gradient(135deg, #4f46e5 0%, #ec4899 100%)',
                WebkitBackgroundClip: 'text',
                WebkitTextFillColor: 'transparent',
                letterSpacing: '-0.5px'
              }}>
                RMS
              </span>
              <span style={{
                fontSize: 11,
                fontWeight: 500,
                color: isDarkMode ? '#8b949e' : '#64748b',
                background: isDarkMode ? 'rgba(255, 255, 255, 0.06)' : 'rgba(15, 23, 42, 0.05)',
                padding: '2px 6px',
                borderRadius: 4,
                lineHeight: 1.2
              }}>
                {APP_VERSION}
              </span>
            </div>
          </div>
          
          {!isMobile && (
            <Menu
              mode="horizontal"
              selectedKeys={[getSelectedKey()]}
              items={menuItems}
              style={{ 
                background: 'transparent', 
                borderBottom: 0, 
                flex: 1,
                minWidth: 0,
                lineHeight: '54px',
                fontSize: 14,
                fontWeight: 500
              }}
            />
          )}
        </div>

        <Dropdown menu={{ items: userMenuItems }} placement="bottomRight">
          <Space style={{ cursor: 'pointer', paddingLeft: 16 }} data-testid="user-menu">
            <Avatar 
              size={36}
              style={{ background: 'linear-gradient(135deg, #4f46e5 0%, #ec4899 100%)' }} 
              icon={<UserOutlined />} 
            />
            {!isMobile && <span style={{ fontWeight: 500, color: 'var(--text-color)', fontSize: 14 }}>{user?.full_name}</span>}
          </Space>
        </Dropdown>
      </Header>

      {isMobile && (
        <Drawer
          placement="left"
          width={280}
          onClose={() => setMobileMenuOpen(false)}
          open={mobileMenuOpen}
          styles={{ body: { padding: 0 }, header: { padding: '16px 24px', borderBottom: 'none' } }}
          title={
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
              <span style={{ fontSize: 24, fontWeight: 700, background: 'linear-gradient(135deg, #4f46e5 0%, #ec4899 100%)', WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent', letterSpacing: '-0.5px' }}>
                RMS
              </span>
              <span style={{ fontSize: 12, fontWeight: 600, color: isDarkMode ? '#8b949e' : '#64748b' }}>
                {APP_VERSION}
              </span>
            </div>
          }
          closeIcon={<CloseOutlined style={{ fontSize: 18 }}/>}
        >
          <Menu
            mode="inline"
            selectedKeys={[getSelectedKey()]}
            items={menuItems}
            style={{ borderRight: 0, fontSize: 16, fontWeight: 500 }}
            onClick={() => setMobileMenuOpen(false)}
          />
        </Drawer>
      )}

      <Content style={{ 
        padding: isMobile ? '12px' : (isFullHeightTable ? '10px 16px' : '24px'), 
        width: '100%',
        maxWidth: '100%',
        margin: '0 auto',
        ...(isFullHeightTable
          ? { flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', overflow: 'hidden' }
          : { minHeight: 280 }),
      }}>
        {children}
      </Content>
      {isSmtpManager && (
        <ChangePasswordModal
          open={changePasswordOpen}
          onSuccess={() => setChangePasswordOpen(false)}
          forced={false}
        />
      )}
      <Modal
        open={twoFactorOpen}
        onCancel={() => setTwoFactorOpen(false)}
        footer={null}
        title="Двухфакторная аутентификация"
        width={560}
        destroyOnClose
      >
        <TwoFactorSettings
          user={user}
          onUpdate={() => {
            refreshUser();
          }}
        />
      </Modal>
      {isSmtpManager && (
        <SmtpSettingsModal
          open={smtpModalOpen}
          onClose={() => setSmtpModalOpen(false)}
          user={user}
        />
      )}
      {isFullBackupManager && (
        <SystemBackupModal
          open={backupModalOpen}
          onClose={() => setBackupModalOpen(false)}
        />
      )}
    </Layout>
  );
};

const ProtectedRoute = ({ children }) => {
  const token = tokenStorage.getAccess();
  
  if (!token) {
    return <Navigate to="/login" replace />;
  }
  
  return <MainLayout>{children}</MainLayout>;
};

function App() {
  const [isDarkMode, setIsDarkMode] = useState(() => localStorage.getItem('theme') === 'dark');

  const toggleTheme = useCallback(() => {
    setIsDarkMode(prev => {
      const next = !prev;
      localStorage.setItem('theme', next ? 'dark' : 'light');
      return next;
    });
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', isDarkMode ? 'dark' : 'light');
    if (isDarkMode) {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
  }, [isDarkMode]);

  const currentTheme = useMemo(() => getThemeConfig(isDarkMode), [isDarkMode]);

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ThemeContext.Provider value={{ isDarkMode, toggleTheme }}>
          <ConfigProvider locale={ruRU} theme={currentTheme}>
          <AntApp>
          <BrowserRouter>
            <Routes>
              <Route path="/login" element={
                <ConfigProvider theme={getThemeConfig(false)} locale={ruRU}>
                  <LoginPage />
                </ConfigProvider>
              } />
              <Route
                path="/"
                element={
                  <ProtectedRoute>
                    <DashboardPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/dashboard"
                element={
                  <ProtectedRoute>
                    <DashboardPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/dictionary"
                element={
                  <ProtectedRoute>
                    <DictionaryPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/users"
                element={
                  <ProtectedRoute>
                    <UsersPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/reports"
                element={
                  <ProtectedRoute>
                    <ReportsPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/events"
                element={
                  <ProtectedRoute>
                    <EventsPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/notes"
                element={
                  <ProtectedRoute>
                    <NotesPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/dashboards"
                element={
                  <ProtectedRoute>
                    <DashboardsPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/integrations"
                element={
                  <ProtectedRoute>
                    <IntegrationsPage />
                  </ProtectedRoute>
                }
              />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </BrowserRouter>
          </AntApp>
          </ConfigProvider>
        </ThemeContext.Provider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default App;