import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.ts'
import Pager from '../components/Pager.tsx'
import { formatTime, useLoad } from '../util.ts'

const SIZE = 50

export default function NotificationLogsPage() {
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const { data, error, loading, reload } = useLoad(
    () => api.notificationLogs({ kind, status, page, size: SIZE }),
    [kind, status, page],
  )

  return (
    <>
      <div className="page-header">
        <h2>Log thông báo</h2>
        <button onClick={() => reload()}>Tải lại</button>
      </div>
      <div className="filters">
        <select
          value={kind}
          onChange={(e) => {
            setKind(e.target.value)
            setPage(1)
          }}
        >
          <option value="">Mọi loại</option>
          <option value="reminder">reminder</option>
          <option value="test">test</option>
        </select>
        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value)
            setPage(1)
          }}
        >
          <option value="">Mọi kết quả</option>
          <option value="sent">sent</option>
          <option value="failed">failed</option>
        </select>
      </div>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>Lúc</th>
            <th>User</th>
            <th>Loại</th>
            <th>Kênh</th>
            <th>Kết quả</th>
            <th>Lỗi</th>
          </tr>
        </thead>
        <tbody>
          {data?.items.map((n) => (
            <tr key={n.id}>
              <td>{formatTime(n.created_at)}</td>
              <td>
                <Link to={`/users/${n.user_id}`}>{n.user_id.slice(0, 8)}…</Link>
              </td>
              <td>{n.kind}</td>
              <td>{n.channel_type ?? '—'}</td>
              <td>
                <span className={`badge ${n.status === 'sent' ? 'green' : 'red'}`}>{n.status}</span>
              </td>
              <td className="muted">{n.error ?? ''}</td>
            </tr>
          ))}
          {data && data.items.length === 0 && (
            <tr>
              <td colSpan={6} className="muted">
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
