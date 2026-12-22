import { useCallback, useEffect, useState } from 'react'

export function formatTime(value: string | null | undefined): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' })
}

export function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

interface LoadState<T> {
  key: string
  data: T | null
  error: string | null
}

/**
 * Gọi `fn` mỗi khi `deps` đổi (hoặc khi gọi `reload`).
 * Kết quả của lần gọi cũ về muộn sẽ bị bỏ qua (tránh hiển thị nhầm dữ liệu trang trước).
 */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [version, setVersion] = useState(0)
  const key = JSON.stringify([deps, version])
  const [state, setState] = useState<LoadState<T>>({ key: '', data: null, error: null })

  useEffect(() => {
    let stale = false
    fn().then(
      (data) => !stale && setState({ key, data, error: null }),
      (err) => !stale && setState((s) => ({ key, data: s.data, error: errorText(err) })),
    )
    return () => {
      stale = true
    }
    // `fn` là closure mới mỗi lần render; chỉ gọi lại khi deps/version đổi (nằm trong key).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  const reload = useCallback(() => setVersion((v) => v + 1), [])
  const setData = useCallback((data: T) => setState((s) => ({ ...s, data, error: null })), [])

  return { data: state.data, error: state.error, loading: state.key !== key, reload, setData }
}

/** Múi giờ của thiết bị, vd "Asia/Ho_Chi_Minh". */
export function deviceTimezone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Ho_Chi_Minh'
}

const pad = (n: number) => String(n).padStart(2, '0')

/** Date → "YYYY-MM-DDTHH:mm" theo giờ máy (giá trị cho <input type="datetime-local">). */
export function toLocalInput(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** Ngày (YYYY-MM-DD) của một thời điểm, tính theo múi giờ `tz`. */
export function dateInTimezone(iso: string, tz: string): string {
  // en-CA cho định dạng YYYY-MM-DD
  return new Date(iso).toLocaleDateString('en-CA', { timeZone: tz })
}

/** Hiển thị giờ hẹn của reminder, theo múi giờ của user. */
export function formatDue(iso: string, allDay: boolean, tz: string): string {
  const d = new Date(iso)
  const date = d.toLocaleDateString('vi-VN', {
    timeZone: tz,
    weekday: 'short',
    day: 'numeric',
    month: 'numeric',
  })
  if (allDay) return `${date} · cả ngày`
  const time = d.toLocaleTimeString('vi-VN', { timeZone: tz, hour: '2-digit', minute: '2-digit' })
  return `${time} · ${date}`
}

/**
 * Hai múi giờ có giống nhau trong thực tế không (vd "Asia/Saigon" là tên cũ của
 * "Asia/Ho_Chi_Minh"). So độ lệch giờ ở 2 thời điểm cách nhau nửa năm để tính cả giờ mùa hè.
 */
export function sameTimezone(a: string, b: string): boolean {
  if (a === b) return true
  const offset = (tz: string, d: Date) =>
    d.toLocaleString('en-US', { timeZone: tz, timeZoneName: 'longOffset' }).split(' ').pop()
  const now = new Date()
  const later = new Date(now.getTime() + 182 * 24 * 3600 * 1000)
  try {
    return offset(a, now) === offset(b, now) && offset(a, later) === offset(b, later)
  } catch {
    return false
  }
}
