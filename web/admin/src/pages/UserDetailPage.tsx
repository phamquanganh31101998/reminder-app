import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type Role } from '../api.ts'
import { useAuth } from '../auth-context.ts'
import SettingsForm from '../components/SettingsForm.tsx'
import { errorText, formatTime, useLoad } from '../util.ts'

export default function UserDetailPage() {
  const { id = '' } = useParams()
  const { user: me } = useAuth()
  const navigate = useNavigate()
  const detail = useLoad(() => api.getUser(id), [id])
  const settings = useLoad(() => api.getUserSettings(id), [id])
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  // Chạy một hành động admin, báo kết quả và tải lại dữ liệu.
  async function run(action: () => Promise<unknown>, okText: string): Promise<boolean> {
    setBusy(true)
    setMessage(null)
    try {
      await action()
      setMessage({ ok: true, text: okText })
      detail.reload()
      return true
    } catch (err) {
      setMessage({ ok: false, text: errorText(err) })
      return false
    } finally {
      setBusy(false)
    }
  }

  if (detail.error) return <p className="error">{detail.error}</p>
  if (!detail.data) return <p className="muted">Đang tải…</p>

  const { user, deleted_at, channels, reminder_counts: counts, recent_notifications } = detail.data
  const isSelf = me?.id === user.id
  const deleted = deleted_at !== null
  const telegram = channels.find((c) => c.type === 'telegram' && c.verified_at)

  function onResetPassword() {
    const pw = prompt(`Mật khẩu mới cho ${user.email} (≥ 8 ký tự):`)
    if (!pw) return
    run(() => api.resetPassword(user.id, pw), 'Đã đặt lại mật khẩu, user bị đăng xuất khỏi mọi thiết bị')
  }

  function onDelete() {
    if (!confirm(`Xoá user ${user.email}? (xoá mềm: user không đăng nhập được nữa)`)) return
    run(() => api.deleteUser(user.id), 'Đã xoá').then((ok) => ok && navigate('/users'))
  }

  function onTest() {
    const text = prompt('Nội dung thông báo thử (để trống = mặc định):', '')
    if (text === null) return
    run(
      () => api.testNotification(user.id, text.trim() || undefined),
      'Đã đưa vào hàng đợi. Kết quả xem ở "Thông báo gần đây" (bấm Tải lại sau vài giây).',
    )
  }

  return (
    <>
      <p>
        <Link to="/users">← Danh sách user</Link>
      </p>
      <div className="page-header">
        <h2>{user.email}</h2>
        <button onClick={() => detail.reload()}>Tải lại</button>
      </div>

      <div className="grid">
        <section className="card">
          <h3>Thông tin</h3>
          <dl>
            <dt>Role</dt>
            <dd>
              <select
                value={user.role}
                disabled={busy || isSelf || deleted}
                onChange={(e) =>
                  run(() => api.setRole(user.id, e.target.value as Role), 'Đã đổi role')
                }
              >
                <option value="user">user</option>
                <option value="admin">admin</option>
              </select>
            </dd>
            <dt>Trạng thái</dt>
            <dd>
              {deleted ? (
                <span className="badge gray">đã xoá {formatTime(deleted_at)}</span>
              ) : user.is_active ? (
                <span className="badge green">hoạt động</span>
              ) : (
                <span className="badge red">bị khoá</span>
              )}
            </dd>
            <dt>Múi giờ</dt>
            <dd>{user.timezone}</dd>
            <dt>Tạo lúc</dt>
            <dd>{formatTime(user.created_at)}</dd>
            <dt>Đăng nhập gần nhất</dt>
            <dd>{formatTime(user.last_login_at)}</dd>
            <dt>Telegram</dt>
            <dd>{telegram ? `đã kết nối ${formatTime(telegram.verified_at)}` : 'chưa kết nối'}</dd>
          </dl>
        </section>

        <section className="card">
          <h3>Reminder (chỉ số lượng)</h3>
          <dl>
            <dt>Đang chờ</dt>
            <dd>{counts.pending}</dd>
            <dt>Trong hàng đợi</dt>
            <dd>{counts.queued}</dd>
            <dt>Đã gửi</dt>
            <dd>{counts.sent}</dd>
            <dt>Thất bại</dt>
            <dd>{counts.failed}</dd>
            <dt>Tổng</dt>
            <dd>
              <b>{counts.total}</b>
            </dd>
          </dl>
        </section>

        <section className="card">
          <h3>Hành động</h3>
          {isSelf && <p className="muted">Đây là tài khoản của bạn: không thể tự khoá/xoá/đổi role.</p>}
          <div className="actions">
            {user.is_active ? (
              <button
                disabled={busy || isSelf || deleted}
                onClick={() => run(() => api.lockUser(user.id), 'Đã khoá, user bị đăng xuất ngay')}
              >
                🔒 Khoá
              </button>
            ) : (
              <button
                disabled={busy || deleted}
                onClick={() => run(() => api.unlockUser(user.id), 'Đã mở khoá')}
              >
                🔓 Mở khoá
              </button>
            )}
            <button disabled={busy || deleted} onClick={onResetPassword}>
              🔑 Đặt lại mật khẩu
            </button>
            <button disabled={busy || deleted || !telegram} onClick={onTest}>
              🔔 Gửi thông báo thử
            </button>
            <button className="danger" disabled={busy || isSelf || deleted} onClick={onDelete}>
              🗑 Xoá
            </button>
          </div>
          {!telegram && <p className="muted">Gửi thử cần user đã kết nối Telegram.</p>}
          {message && <p className={message.ok ? 'ok' : 'error'}>{message.text}</p>}
        </section>
      </div>

      <h3>Cấu hình riêng</h3>
      {settings.error && <p className="error">{settings.error}</p>}
      {settings.data && !deleted && (
        <SettingsForm
          value={settings.data.effective}
          override={settings.data}
          onSave={async (patch) => settings.setData(await api.patchUserSettings(user.id, patch))}
        />
      )}

      <h3>Thông báo gần đây</h3>
      <table>
        <thead>
          <tr>
            <th>Lúc</th>
            <th>Loại</th>
            <th>Kênh</th>
            <th>Kết quả</th>
            <th>Lỗi</th>
          </tr>
        </thead>
        <tbody>
          {recent_notifications.map((n) => (
            <tr key={n.id}>
              <td>{formatTime(n.created_at)}</td>
              <td>{n.kind}</td>
              <td>{n.channel_type ?? '—'}</td>
              <td>
                <span className={`badge ${n.status === 'sent' ? 'green' : 'red'}`}>{n.status}</span>
              </td>
              <td className="muted">{n.error ?? ''}</td>
            </tr>
          ))}
          {recent_notifications.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">
                Chưa có thông báo nào
              </td>
            </tr>
          )}
        </tbody>
      </table>
      <p>
        <Link to={`/audit-logs?target_user_id=${user.id}`}>Xem audit log của user này →</Link>
      </p>
    </>
  )
}
