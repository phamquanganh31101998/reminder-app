import { Navigate, NavLink, Outlet, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth-context.ts'
import AuditLogsPage from './pages/AuditLogsPage.tsx'
import DefaultSettingsPage from './pages/DefaultSettingsPage.tsx'
import LoginPage from './pages/LoginPage.tsx'
import NotificationLogsPage from './pages/NotificationLogsPage.tsx'
import UserDetailPage from './pages/UserDetailPage.tsx'
import UsersPage from './pages/UsersPage.tsx'

function Layout() {
  const { user, logout } = useAuth()
  return (
    <div className="layout">
      <nav className="sidebar">
        <h1>Reminder Admin</h1>
        <NavLink to="/users">Người dùng</NavLink>
        <NavLink to="/settings">Cấu hình mặc định</NavLink>
        <NavLink to="/notification-logs">Log thông báo</NavLink>
        <NavLink to="/audit-logs">Audit log</NavLink>
        <div className="sidebar-footer">
          <div className="muted">{user?.email}</div>
          <button onClick={logout}>Đăng xuất</button>
        </div>
      </nav>
      <main className="content">
        <Outlet />
      </main>
    </div>
  )
}

function RequireAdmin() {
  const { user, loading } = useAuth()
  if (loading) return <p className="content">Đang tải…</p>
  return user ? <Layout /> : <Navigate to="/login" replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAdmin />}>
        <Route path="/users" element={<UsersPage />} />
        <Route path="/users/:id" element={<UserDetailPage />} />
        <Route path="/settings" element={<DefaultSettingsPage />} />
        <Route path="/notification-logs" element={<NotificationLogsPage />} />
        <Route path="/audit-logs" element={<AuditLogsPage />} />
        <Route path="*" element={<Navigate to="/users" replace />} />
      </Route>
    </Routes>
  )
}
