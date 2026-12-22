import { Navigate, NavLink, Outlet, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth-context.ts'
import LoginPage from './pages/LoginPage.tsx'
import ReminderFormPage from './pages/ReminderFormPage.tsx'
import RemindersPage from './pages/RemindersPage.tsx'
import SettingsPage from './pages/SettingsPage.tsx'

function Layout() {
  return (
    <div className="app">
      <main className="screen">
        <Outlet />
      </main>
      <nav className="tabbar">
        <NavLink to="/" end>
          <span className="tab-icon">🗓</span>
          Nhắc việc
        </NavLink>
        <NavLink to="/settings">
          <span className="tab-icon">⚙️</span>
          Cài đặt
        </NavLink>
      </nav>
    </div>
  )
}

function RequireLogin() {
  const { user, loading } = useAuth()
  if (loading) return <p className="center muted">Đang tải…</p>
  return user ? <Layout /> : <Navigate to="/login" replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireLogin />}>
        <Route path="/" element={<RemindersPage />} />
        <Route path="/new" element={<ReminderFormPage />} />
        <Route path="/reminders/:id" element={<ReminderFormPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
