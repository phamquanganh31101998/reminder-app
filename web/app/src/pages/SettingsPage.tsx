import { useEffect, useState, type FormEvent } from 'react'
import { api, type Settings, type SettingsPatch, type UserSettings } from '../api.ts'
import { useAuth } from '../auth-context.ts'
import {
  currentSubscription,
  disablePush,
  enablePush,
  isIOS,
  isStandalone,
  pushSupported,
} from '../push.ts'
import { deviceTimezone, errorText, sameTimezone, useLoad } from '../util.ts'

type Msg = { ok: boolean; text: string } | null

// --- Thông báo ----------------------------------------------------------------------

function PushSection({ onChange }: { onChange: () => void }) {
  const [enabled, setEnabled] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<Msg>(null)

  useEffect(() => {
    currentSubscription().then((sub) => setEnabled(sub !== null))
  }, [])

  // iPhone mở bằng Safari (chưa cài ra màn hình chính): chưa có Web Push.
  if (isIOS() && !isStandalone()) {
    return (
      <div className="row-block">
        <div className="row-title">Thông báo trên iPhone</div>
        <ol className="steps">
          <li>
            Bấm nút <b>Chia sẻ</b> <span className="ios-share">↑</span> ở thanh dưới Safari
          </li>
          <li>
            Chọn <b>Thêm vào MH chính</b> (Add to Home Screen)
          </li>
          <li>
            Mở app <b>Reminder</b> từ icon mới, vào Cài đặt → <b>Bật thông báo</b>
          </li>
        </ol>
        <p className="muted small">Cần iOS 16.4 trở lên.</p>
      </div>
    )
  }

  if (!pushSupported()) {
    return (
      <div className="row-block">
        <div className="row-title">Thông báo đẩy</div>
        <p className="muted small">
          {window.isSecureContext
            ? 'Trình duyệt này không hỗ trợ Web Push.'
            : 'Cần mở app qua HTTPS để bật thông báo.'}
        </p>
      </div>
    )
  }

  async function run(action: () => Promise<void>, on: boolean, text: string) {
    setBusy(true)
    setMsg(null)
    try {
      await action()
      setEnabled(on)
      setMsg({ ok: true, text })
      onChange()
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="row-block">
      <div className="row">
        <div>
          <div className="row-title">Thông báo trên thiết bị này</div>
          <div className="muted small">
            {enabled === null ? '…' : enabled ? 'Đang bật ✓' : 'Đang tắt'}
          </div>
        </div>
        {enabled ? (
          <button disabled={busy} onClick={() => run(disablePush, false, 'Đã tắt')}>
            Tắt
          </button>
        ) : (
          <button
            className="primary"
            disabled={busy || enabled === null}
            // Gọi thẳng trong onClick: iOS chỉ cho hỏi quyền trong cú bấm của người dùng.
            onClick={() => run(enablePush, true, 'Đã bật thông báo')}
          >
            Bật
          </button>
        )}
      </div>
      {msg && <p className={msg.ok ? 'ok small' : 'error small'}>{msg.text}</p>}
    </div>
  )
}

function NotificationsCard() {
  const channels = useLoad(() => api.channels(), [])
  const [msg, setMsg] = useState<Msg>(null)
  const telegram = channels.data?.find((c) => c.type === 'telegram' && c.verified_at)
  const devices = channels.data?.filter((c) => c.type === 'webpush').length ?? 0

  async function linkTelegram() {
    setMsg(null)
    // Mở cửa sổ trước (vẫn trong cú bấm) rồi mới gán link: Safari chặn window.open sau await.
    const win = window.open('', '_blank')
    try {
      const link = await api.telegramLink()
      if (!link.url) throw new Error('Server chưa cấu hình Telegram bot')
      if (win) win.location.href = link.url
      else window.location.href = link.url
      setMsg({ ok: true, text: 'Bấm Start trong Telegram, rồi quay lại đây.' })
    } catch (err) {
      win?.close()
      setMsg({ ok: false, text: errorText(err) })
    }
  }

  async function unlinkTelegram() {
    if (!telegram || !confirm('Ngắt kết nối Telegram?')) return
    await api.deleteChannel(telegram.id)
    channels.reload()
  }

  async function sendTest() {
    setMsg(null)
    try {
      await api.testNotification()
      setMsg({ ok: true, text: 'Đã gửi. Thông báo sẽ tới trong vài giây.' })
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) })
    }
  }

  return (
    <section className="card">
      <h2>Thông báo</h2>
      <PushSection onChange={channels.reload} />

      <div className="row-block">
        <div className="row">
          <div>
            <div className="row-title">Telegram</div>
            <div className="muted small">{telegram ? 'Đã kết nối ✓' : 'Chưa kết nối'}</div>
          </div>
          {telegram ? (
            <button onClick={unlinkTelegram}>Ngắt</button>
          ) : (
            <button onClick={linkTelegram}>Kết nối</button>
          )}
        </div>
        {!telegram && (
          <button className="link small" onClick={() => channels.reload()}>
            Đã bấm Start? Tải lại
          </button>
        )}
      </div>

      <div className="row-block">
        <div className="row">
          <div className="muted small">
            Đang nhận qua: {devices} thiết bị{telegram ? ' + Telegram' : ''}
          </div>
          <button disabled={!telegram && devices === 0} onClick={sendTest}>
            Gửi thử
          </button>
        </div>
        {msg && <p className={msg.ok ? 'ok small' : 'error small'}>{msg.text}</p>}
      </div>
    </section>
  )
}

// --- Cấu hình nhắc việc ---------------------------------------------------------------

type Editable = Omit<Settings, 'max_reminders'>

function ReminderSettingsCard({ data, onSaved }: { data: UserSettings; onSaved: (s: UserSettings) => void }) {
  const [form, setForm] = useState<Editable>(data.effective)
  const [msg, setMsg] = useState<Msg>(null)
  const [busy, setBusy] = useState(false)
  const customized = Object.keys(data.overrides).filter((k) => k !== 'max_reminders')

  const set = <K extends keyof Editable>(key: K, value: Editable[K]) => {
    setForm((f) => ({ ...f, [key]: value }))
    setMsg(null)
  }

  async function save(patch: SettingsPatch, okText: string) {
    setBusy(true)
    setMsg(null)
    try {
      const saved = await api.patchSettings(patch)
      onSaved(saved)
      setForm(saved.effective)
      setMsg({ ok: true, text: okText })
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) })
    } finally {
      setBusy(false)
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    // Chỉ gửi trường đã đổi so với giá trị đang áp dụng.
    const patch: Record<string, unknown> = {}
    for (const key of ['all_day_time', 'lead_minutes', 'quiet_hours'] as const) {
      if (JSON.stringify(form[key]) !== JSON.stringify(data.effective[key])) patch[key] = form[key]
    }
    if (Object.keys(patch).length === 0) return setMsg({ ok: true, text: 'Không có gì thay đổi' })
    save(patch as SettingsPatch, 'Đã lưu ✓')
  }

  function resetDefaults() {
    const patch = Object.fromEntries(customized.map((k) => [k, null])) as SettingsPatch
    save(patch, 'Đã dùng lại mặc định')
  }

  const q = form.quiet_hours
  return (
    <section className="card">
      <h2>Nhắc việc</h2>
      <form className="form" onSubmit={onSubmit}>
        <label className="field">
          <span>Giờ nhắc việc cả ngày</span>
          <input
            type="time"
            value={form.all_day_time}
            onChange={(e) => set('all_day_time', e.target.value)}
            required
          />
        </label>
        <label className="field">
          <span>Nhắc trước (phút)</span>
          <input
            type="number"
            inputMode="numeric"
            min={0}
            max={10080}
            value={form.lead_minutes}
            onChange={(e) => set('lead_minutes', Number(e.target.value))}
            required
          />
        </label>
        <label className="switch-row">
          <span>Giờ yên lặng</span>
          <input
            type="checkbox"
            role="switch"
            checked={q.enabled}
            onChange={(e) => set('quiet_hours', { ...q, enabled: e.target.checked })}
          />
        </label>
        {q.enabled && (
          <div className="time-range">
            <input
              type="time"
              value={q.start}
              onChange={(e) => set('quiet_hours', { ...q, start: e.target.value })}
            />
            <span>→</span>
            <input
              type="time"
              value={q.end}
              onChange={(e) => set('quiet_hours', { ...q, end: e.target.value })}
            />
          </div>
        )}
        <p className="muted small">
          Nhắc rơi vào giờ yên lặng sẽ được dời tới lúc hết giờ yên lặng. Tối đa{' '}
          {data.effective.max_reminders} việc đang chờ.
        </p>
        {msg && <p className={msg.ok ? 'ok small' : 'error small'}>{msg.text}</p>}
        <button className="primary" disabled={busy}>
          Lưu
        </button>
        {customized.length > 0 && (
          <button type="button" className="link" disabled={busy} onClick={resetDefaults}>
            Dùng lại cấu hình mặc định
          </button>
        )}
      </form>
    </section>
  )
}

// --- Tài khoản ----------------------------------------------------------------------------

function AccountCard() {
  const { user, logout, refreshUser } = useAuth()
  const device = deviceTimezone()
  const [busy, setBusy] = useState(false)

  async function useDeviceTimezone() {
    setBusy(true)
    try {
      await api.updateMe({ timezone: device })
      await refreshUser()
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card">
      <h2>Tài khoản</h2>
      <div className="row-block">
        <div className="row-title">{user?.email}</div>
        <div className="muted small">Múi giờ: {user?.timezone}</div>
        {user && !sameTimezone(user.timezone, device) && (
          <button className="link small" disabled={busy} onClick={useDeviceTimezone}>
            Đổi sang múi giờ của máy ({device})
          </button>
        )}
      </div>
      <button className="danger" onClick={logout}>
        Đăng xuất
      </button>
    </section>
  )
}

export default function SettingsPage() {
  const settings = useLoad(() => api.getSettings(), [])
  return (
    <>
      <header className="screen-header">
        <h1>Cài đặt</h1>
      </header>
      <NotificationsCard />
      {settings.error && <p className="error">{settings.error}</p>}
      {settings.data && <ReminderSettingsCard data={settings.data} onSaved={settings.setData} />}
      <AccountCard />
    </>
  )
}
