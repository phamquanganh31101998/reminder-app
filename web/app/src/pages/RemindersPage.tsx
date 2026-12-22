import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Reminder } from '../api.ts'
import { useAuth } from '../auth-context.ts'
import { formatDue, useLoad } from '../util.ts'

const STATUS_LABEL: Record<Reminder['status'], string> = {
  pending: '',
  queued: 'đang gửi',
  sent: 'đã nhắc',
  failed: 'gửi lỗi',
}

function ReminderItem({ r, tz }: { r: Reminder; tz: string }) {
  return (
    <Link to={`/reminders/${r.id}`} className="item">
      <div className="item-main">
        <div className="item-title">{r.title}</div>
        <div className="item-sub">
          {formatDue(r.due_at, r.all_day, tz)}
          {r.note && ` · ${r.note}`}
        </div>
      </div>
      {STATUS_LABEL[r.status] && (
        <span className={`badge ${r.status}`}>{STATUS_LABEL[r.status]}</span>
      )}
    </Link>
  )
}

export default function RemindersPage() {
  const { user } = useAuth()
  const tz = user!.timezone
  const { data, error, loading } = useLoad(() => api.listReminders(), [])
  const [showDone, setShowDone] = useState(false)

  const items = data?.items ?? []
  const upcoming = items.filter((r) => r.status === 'pending' || r.status === 'queued')
  // Đã nhắc / lỗi: mới nhất lên đầu.
  const done = items.filter((r) => r.status === 'sent' || r.status === 'failed').reverse()

  return (
    <>
      <header className="screen-header">
        <h1>Nhắc việc</h1>
      </header>

      {error && <p className="error">{error}</p>}
      {loading && !data && <p className="muted center">Đang tải…</p>}

      {data && upcoming.length === 0 && (
        <div className="empty">
          <div className="empty-icon">🎉</div>
          <p>Không có việc nào sắp tới.</p>
          <p className="muted">Bấm + để thêm.</p>
        </div>
      )}
      {upcoming.length > 0 && (
        <section className="list">
          {upcoming.map((r) => (
            <ReminderItem key={r.id} r={r} tz={tz} />
          ))}
        </section>
      )}

      {done.length > 0 && (
        <>
          <button className="link section-toggle" onClick={() => setShowDone((v) => !v)}>
            {showDone ? '▾' : '▸'} Đã nhắc ({done.length})
          </button>
          {showDone && (
            <section className="list faded">
              {done.map((r) => (
                <ReminderItem key={r.id} r={r} tz={tz} />
              ))}
            </section>
          )}
        </>
      )}

      <Link to="/new" className="fab" aria-label="Thêm nhắc việc">
        +
      </Link>
    </>
  )
}
