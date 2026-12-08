import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api.ts'
import Pager from '../components/Pager.tsx'
import { formatTime, useLoad } from '../util.ts'

const SIZE = 50

const ACTIONS = [
  'user.create',
  'user.role',
  'user.lock',
  'user.unlock',
  'user.reset_password',
  'user.delete',
  'settings.default.update',
  'settings.user.update',
  'notification.test',
  'cli.create_admin',
]

function UserLink({ id }: { id: string | null }) {
  return id ? <Link to={`/users/${id}`}>{id.slice(0, 8)}…</Link> : <span className="muted">—</span>
}

export default function AuditLogsPage() {
  const [params, setParams] = useSearchParams()
  const targetUserId = params.get('target_user_id') ?? ''
  const [action, setAction] = useState('')
  const [page, setPage] = useState(1)
  const { data, error, loading } = useLoad(
    () => api.auditLogs({ action, target_user_id: targetUserId, page, size: SIZE }),
    [action, targetUserId, page],
  )

  return (
    <>
      <h2>Audit log</h2>
      <p className="muted">Mọi hành động của admin. Không ghi mật khẩu hay nội dung reminder.</p>
      <div className="filters">
        <select
          value={action}
          onChange={(e) => {
            setAction(e.target.value)
            setPage(1)
          }}
        >
          <option value="">Mọi hành động</option>
          {ACTIONS.map((a) => (
            <option key={a}>{a}</option>
          ))}
        </select>
        {targetUserId && (
          <button onClick={() => setParams({})}>
            Đang lọc user {targetUserId.slice(0, 8)}… ✕
          </button>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>Lúc</th>
            <th>Admin</th>
            <th>Hành động</th>
            <th>User bị tác động</th>
            <th>Chi tiết</th>
          </tr>
        </thead>
        <tbody>
          {data?.items.map((a) => (
            <tr key={a.id}>
              <td>{formatTime(a.created_at)}</td>
              <td>
                <UserLink id={a.actor_id} />
              </td>
              <td>
                <code>{a.action}</code>
              </td>
              <td>
                <UserLink id={a.target_user_id} />
              </td>
              <td>{a.detail && <code className="detail">{JSON.stringify(a.detail)}</code>}</td>
            </tr>
          ))}
          {data && data.items.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">
                Chưa có log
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
