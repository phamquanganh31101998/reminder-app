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
