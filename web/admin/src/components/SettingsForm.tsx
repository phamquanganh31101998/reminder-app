import { useState, type FormEvent } from 'react'
import type { QuietHours, SettingKey, Settings, SettingsPatch } from '../api.ts'
import { errorText } from '../util.ts'

const KEYS: SettingKey[] = ['all_day_time', 'lead_minutes', 'quiet_hours', 'max_reminders']

const LABELS: Record<SettingKey, string> = {
  all_day_time: 'Giờ nhắc cho reminder cả ngày',
  lead_minutes: 'Nhắc trước (phút)',
  quiet_hours: 'Giờ yên lặng',
  max_reminders: 'Số reminder đang chờ tối đa',
}

function describe(key: SettingKey, s: Settings): string {
  if (key === 'quiet_hours') {
    const q = s.quiet_hours
    return q.enabled ? `${q.start} → ${q.end}` : 'tắt'
  }
  return String(s[key])
}

interface Props {
  /** Giá trị đang áp dụng. */
  value: Settings
  /**
   * Chỉ có ở trang user: các key user đang ghi đè và giá trị mặc định hệ thống.
   * Key nào bỏ tick "Ghi đè" sẽ gửi `null` để quay về mặc định.
   */
  override?: { overrides: Partial<Settings>; defaults: Settings }
  onSave: (patch: SettingsPatch) => Promise<void>
}

export default function SettingsForm({ value, override, onSave }: Props) {
  const [form, setForm] = useState<Settings>(value)
  const [enabled, setEnabled] = useState<Record<SettingKey, boolean>>(() =>
    Object.fromEntries(KEYS.map((k) => [k, !override || k in override.overrides])) as Record<
      SettingKey,
      boolean
    >,
  )
  // Trạng thái đã lưu trên server, để so sánh xem trường nào đổi.
  const [savedState, setSavedState] = useState({ form: value, enabled })
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)

  const set = <K extends SettingKey>(key: K, v: Settings[K]) => {
    setForm((f) => ({ ...f, [key]: v }))
    setSaved(false)
    setError(null)
  }
  const setQuiet = (patch: Partial<QuietHours>) =>
    set('quiet_hours', { ...form.quiet_hours, ...patch })

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    // Chỉ gửi những trường thực sự đổi (audit log gọn, không ghi đè nhầm).
    const patch: Record<string, unknown> = {}
    for (const key of KEYS) {
      const next = enabled[key] ? form[key] : null
      const prev = savedState.enabled[key] ? savedState.form[key] : null
      if (JSON.stringify(next) !== JSON.stringify(prev)) patch[key] = next
    }
    if (Object.keys(patch).length === 0) {
      setError('Không có thay đổi nào')
      return
    }
    setBusy(true)
    setError(null)
    try {
      await onSave(patch as SettingsPatch)
      setSavedState({ form, enabled })
      setSaved(true)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  const field = (key: SettingKey) => {
    const disabled = !enabled[key]
    switch (key) {
      case 'all_day_time':
        return (
          <input
            type="time"
            disabled={disabled}
            value={form.all_day_time}
            onChange={(e) => set('all_day_time', e.target.value)}
            required
          />
        )
      case 'lead_minutes':
        return (
          <input
            type="number"
            min={0}
            max={10080}
            disabled={disabled}
            value={form.lead_minutes}
            onChange={(e) => set('lead_minutes', Number(e.target.value))}
            required
          />
        )
      case 'max_reminders':
        return (
          <input
            type="number"
            min={1}
            max={10000}
            disabled={disabled}
            value={form.max_reminders}
            onChange={(e) => set('max_reminders', Number(e.target.value))}
            required
          />
        )
      case 'quiet_hours':
        return (
          <span className="row">
            <label className="checkbox">
              <input
                type="checkbox"
                disabled={disabled}
                checked={form.quiet_hours.enabled}
                onChange={(e) => setQuiet({ enabled: e.target.checked })}
              />
              Bật
            </label>
            <input
              type="time"
              disabled={disabled || !form.quiet_hours.enabled}
              value={form.quiet_hours.start}
              onChange={(e) => setQuiet({ start: e.target.value })}
            />
            →
            <input
              type="time"
              disabled={disabled || !form.quiet_hours.enabled}
              value={form.quiet_hours.end}
              onChange={(e) => setQuiet({ end: e.target.value })}
            />
          </span>
        )
    }
  }

  return (
    <form className="card settings-form" onSubmit={onSubmit}>
      <table>
        <thead>
          <tr>
            <th>Cấu hình</th>
            {override && <th>Ghi đè</th>}
            <th>Giá trị</th>
            {override && <th>Mặc định hệ thống</th>}
          </tr>
        </thead>
        <tbody>
          {KEYS.map((key) => (
            <tr key={key}>
              <td>{LABELS[key]}</td>
              {override && (
                <td>
                  <input
                    type="checkbox"
                    checked={enabled[key]}
                    onChange={(e) => {
                      setEnabled((s) => ({ ...s, [key]: e.target.checked }))
                      // Bỏ ghi đè → hiển thị lại giá trị mặc định.
                      if (!e.target.checked) set(key, override.defaults[key])
                      setSaved(false)
                    }}
                  />
                </td>
              )}
              <td>{field(key)}</td>
              {override && <td className="muted">{describe(key, override.defaults)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">
        Lưu xong, giờ gửi của các reminder đang chờ (chưa gửi lần nào) sẽ được tính lại.
      </p>
      <div className="row">
        <button className="primary" disabled={busy}>
          {busy ? 'Đang lưu…' : 'Lưu cấu hình'}
        </button>
        {saved && <span className="ok">Đã lưu ✓</span>}
        {error && <span className="error">{error}</span>}
      </div>
    </form>
  )
}
