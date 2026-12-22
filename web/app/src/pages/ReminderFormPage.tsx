import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, type ReminderInput } from '../api.ts'
import { useAuth } from '../auth-context.ts'
import { dateInTimezone, errorText, toLocalInput } from '../util.ts'

/** Mặc định cho reminder mới: tròn giờ kế tiếp. */
function nextHour(): Date {
  const d = new Date()
  d.setHours(d.getHours() + 1, 0, 0, 0)
  return d
}

export default function ReminderFormPage() {
  const { id } = useParams()
  const isEdit = Boolean(id)
  const navigate = useNavigate()
  const { user } = useAuth()
  const tz = user!.timezone

  const [title, setTitle] = useState('')
  const [note, setNote] = useState('')
  const [allDay, setAllDay] = useState(false)
  const [dateTime, setDateTime] = useState(() => toLocalInput(nextHour()))
  const [date, setDate] = useState(() => toLocalInput(nextHour()).slice(0, 10))
  const [loaded, setLoaded] = useState(!isEdit)
  // Thời gian lúc mở form sửa: chỉ gửi giờ lên khi thực sự đổi. Gửi giờ = backend hiểu là
  // "đổi giờ" và lên lịch nhắc lại, kể cả với việc đã nhắc rồi mà user chỉ sửa tiêu đề.
  const [originalTime, setOriginalTime] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!id) return
    api
      .getReminder(id)
      .then((r) => {
        setTitle(r.title)
        setNote(r.note ?? '')
        setAllDay(r.all_day)
        if (r.all_day) {
          const d = dateInTimezone(r.due_at, tz)
          setDate(d)
          setOriginalTime(`date:${d}`)
        } else {
          const dt = toLocalInput(new Date(r.due_at))
          setDateTime(dt)
          setOriginalTime(`at:${dt}`)
        }
        setLoaded(true)
      })
      .catch((err) => setError(errorText(err)))
  }, [id, tz])

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    // datetime-local là giờ của máy, không kèm múi giờ → new Date() hiểu theo giờ máy,
    // toISOString() đổi ra UTC ("...Z") để gửi lên server kèm múi giờ rõ ràng.
    const body: ReminderInput = allDay
      ? { title, note: note || null, date }
      : { title, note: note || null, due_at: new Date(dateTime).toISOString() }
    setBusy(true)
    setError(null)
    try {
      if (id) {
        const timeNow = allDay ? `date:${date}` : `at:${dateTime}`
        const update: Partial<ReminderInput> =
          timeNow === originalTime ? { title, note: note || null } : body
        await api.updateReminder(id, update)
      } else {
        await api.createReminder(body)
      }
      navigate('/')
    } catch (err) {
      setError(errorText(err))
      setBusy(false)
    }
  }

  async function onDelete() {
    if (!id || !confirm('Xoá nhắc việc này?')) return
    setBusy(true)
    try {
      await api.deleteReminder(id)
      navigate('/')
    } catch (err) {
      setError(errorText(err))
      setBusy(false)
    }
  }

  return (
    <>
      <header className="screen-header">
        <button className="link" onClick={() => navigate(-1)}>
          ‹ Quay lại
        </button>
        <h1>{isEdit ? 'Sửa nhắc việc' : 'Nhắc việc mới'}</h1>
      </header>

      {!loaded && !error && <p className="muted center">Đang tải…</p>}
      {loaded && (
        <form className="card form" onSubmit={onSubmit}>
          <input
            placeholder="Việc cần nhắc"
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
            autoFocus={!isEdit}
            required
          />
          <textarea
            placeholder="Ghi chú (không bắt buộc)"
            value={note}
            maxLength={5000}
            rows={3}
            onChange={(e) => setNote(e.target.value)}
          />

          <label className="switch-row">
            <span>Cả ngày</span>
            <input
              type="checkbox"
              role="switch"
              checked={allDay}
              onChange={(e) => setAllDay(e.target.checked)}
            />
          </label>

          {allDay ? (
            <>
              <input type="date" value={date} onChange={(e) => setDate(e.target.value)} required />
              <p className="muted small">Nhắc vào giờ mặc định trong Cài đặt.</p>
            </>
          ) : (
            <input
              type="datetime-local"
              value={dateTime}
              onChange={(e) => setDateTime(e.target.value)}
              required
            />
          )}

          {error && <p className="error">{error}</p>}
          <button className="primary" disabled={busy}>
            {isEdit ? 'Lưu' : 'Thêm'}
          </button>
          {isEdit && (
            <button type="button" className="danger" disabled={busy} onClick={onDelete}>
              Xoá
            </button>
          )}
        </form>
      )}
      {error && !loaded && <p className="error">{error}</p>}
    </>
  )
}
