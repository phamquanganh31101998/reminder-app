import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, type Role } from '../api.ts'
import Pager from '../components/Pager.tsx'
import { errorText, formatTime, useLoad } from '../util.ts'

const SIZE = 20

export default function UsersPage() {
  const [q, setQ] = useState('')
  const [role, setRole] = useState('')
  const [status, setStatus] = useState('')
  const [telegram, setTelegram] = useState('')
  const [page, setPage] = useState(1)
  const [showCreate, setShowCreate] = useState(false)

  const { data, error, loading, reload } = useLoad(
    () => api.listUsers({ q, role, status, telegram, page, size: SIZE }),
    [q, role, status, telegram, page],
  )

  // Đổi bộ lọc thì quay về trang 1.
  const filter = (set: (v: string) => void) => (value: string) => {
    set(value)
    setPage(1)
  }

  return (
    <>
      <div className="page-header">
        <h2>Người dùng</h2>
        <button className="primary" onClick={() => setShowCreate((v) => !v)}>
          {showCreate ? 'Đóng' : '+ Tạo user'}
        </button>
      </div>

      {showCreate && (
        <CreateUserForm
          onCreated={() => {
            setShowCreate(false)
            reload()
          }}
        />
      )}

      <div className="filters">
        <input placeholder="Tìm email…" value={q} onChange={(e) => filter(setQ)(e.target.value)} />
        <select value={role} onChange={(e) => filter(setRole)(e.target.value)}>
          <option value="">Mọi role</option>
          <option value="admin">admin</option>
          <option value="user">user</option>
        </select>
        <select value={status} onChange={(e) => filter(setStatus)(e.target.value)}>
          <option value="">Đang hoạt động + bị khoá</option>
          <option value="active">Đang hoạt động</option>
          <option value="locked">Bị khoá</option>
          <option value="deleted">Đã xoá</option>
        </select>
        <select value={telegram} onChange={(e) => filter(setTelegram)(e.target.value)}>
          <option value="">Telegram: tất cả</option>
          <option value="true">Đã kết nối</option>
          <option value="false">Chưa kết nối</option>
        </select>
      </div>

      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>Email</th>
            <th>Role</th>
            <th>Trạng thái</th>
            <th>Telegram</th>
            <th>Tạo lúc</th>
            <th>Đăng nhập gần nhất</th>
          </tr>
        </thead>
        <tbody>
          {data?.items.map((u) => (
            <tr key={u.id}>
              <td>
                <Link to={`/users/${u.id}`}>{u.email}</Link>
              </td>
              <td>{u.role}</td>
              <td>
                {u.deleted_at ? (
                  <span className="badge gray">đã xoá</span>
                ) : u.is_active ? (
                  <span className="badge green">hoạt động</span>
                ) : (
                  <span className="badge red">bị khoá</span>
                )}
              </td>
              <td>{u.has_telegram ? '✅' : '—'}</td>
              <td>{formatTime(u.created_at)}</td>
              <td>{formatTime(u.last_login_at)}</td>
            </tr>
          ))}
          {data && data.items.length === 0 && (
            <tr>
              <td colSpan={6} className="muted">
                Không có user nào
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {loading && <p className="muted">Đang tải…</p>}
      {data && <Pager page={page} size={SIZE} total={data.total} onChange={setPage} />}
    </>
  )
}

function CreateUserForm({ onCreated }: { onCreated: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<Role>('user')
  const [timezone, setTimezone] = useState('Asia/Ho_Chi_Minh')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.createUser({ email, password, role, timezone })
      onCreated()
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="card inline-form" onSubmit={onSubmit}>
      <label>
        Email
        <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
      </label>
      <label>
        Mật khẩu (≥ 8 ký tự)
        <input
          type="password"
          minLength={8}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
      </label>
      <label>
        Role
        <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
          <option value="user">user</option>
          <option value="admin">admin</option>
        </select>
      </label>
      <label>
        Múi giờ
        <input value={timezone} onChange={(e) => setTimezone(e.target.value)} required />
      </label>
      <button className="primary" disabled={busy}>
        Tạo
      </button>
      {error && <p className="error">{error}</p>}
    </form>
  )
}
