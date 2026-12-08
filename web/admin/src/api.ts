// Client gọi backend. Mọi request đi qua `/api` (xem vite.config.ts).
// Access token sống 15 phút; khi gặp 401 thì tự dùng refresh token lấy cặp token mới
// rồi gửi lại request đúng 1 lần.

const BASE = import.meta.env.VITE_API_BASE ?? '/api'
const STORAGE_KEY = 'reminder-admin.tokens'

// --- Kiểu dữ liệu (khớp với backend/app/schemas.py) -------------------------------

export type Role = 'admin' | 'user'

export interface TokenPair {
  access_token: string
  refresh_token: string
}

export interface User {
  id: string
  email: string
  role: Role
  is_active: boolean
  timezone: string
  created_at: string
  last_login_at: string | null
}

export interface UserListItem {
  id: string
  email: string
  role: Role
  is_active: boolean
  created_at: string
  last_login_at: string | null
  deleted_at: string | null
  has_telegram: boolean
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  size: number
}

export interface QuietHours {
  enabled: boolean
  start: string
  end: string
}

export interface Settings {
  all_day_time: string
  lead_minutes: number
  quiet_hours: QuietHours
  max_reminders: number
}

export type SettingKey = keyof Settings
export type SettingsPatch = { [K in SettingKey]?: Settings[K] | null }

export interface UserSettings {
  effective: Settings
  overrides: Partial<Settings>
  defaults: Settings
}

export interface Channel {
  id: string
  type: string
  verified_at: string | null
  created_at: string
}

export interface NotificationLog {
  id: string
  user_id: string
  reminder_id: string | null
  kind: 'reminder' | 'test'
  channel_type: string | null
  status: 'sent' | 'failed'
  error: string | null
  created_at: string
}

export interface ReminderCounts {
  pending: number
  queued: number
  sent: number
  failed: number
  total: number
}

export interface UserDetail {
  user: User
  deleted_at: string | null
  channels: Channel[]
  reminder_counts: ReminderCounts
  recent_notifications: NotificationLog[]
}

export interface AuditLog {
  id: string
  actor_id: string | null
  action: string
  target_user_id: string | null
  detail: Record<string, unknown> | null
  created_at: string
}

// --- Lưu token ------------------------------------------------------------------
// Đơn giản: localStorage. Đánh đổi: nếu trang bị XSS thì token bị lộ. Với app học tập
// chấp nhận được; bản "xịn" hơn sẽ để refresh token trong cookie httpOnly.

export function loadTokens(): TokenPair | null {
  const raw = localStorage.getItem(STORAGE_KEY)
  return raw ? (JSON.parse(raw) as TokenPair) : null
}

export function saveTokens(tokens: TokenPair | null): void {
  if (tokens) localStorage.setItem(STORAGE_KEY, JSON.stringify(tokens))
  else localStorage.removeItem(STORAGE_KEY)
}

// --- Gọi API --------------------------------------------------------------------

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type Query = Record<string, string | number | boolean | null | undefined>

function buildUrl(path: string, query?: Query): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value))
  }
  const qs = params.toString()
  return `${BASE}${path}${qs ? `?${qs}` : ''}`
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json()
    if (typeof body.detail === 'string') return body.detail
    if (Array.isArray(body.detail)) {
      // Lỗi validate (422) của FastAPI: [{loc, msg}, ...]
      return body.detail
        .map((d: { loc?: unknown[]; msg: string }) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg}`)
        .join('; ')
    }
  } catch {
    // body không phải JSON
  }
  return `${res.status} ${res.statusText}`
}

// Nhiều request cùng gặp 401 thì chỉ refresh 1 lần (refresh token bị xoay vòng,
// dùng lại token cũ sẽ bị backend coi là đánh cắp và thu hồi mọi phiên).
let refreshing: Promise<boolean> | null = null

async function refreshTokens(): Promise<boolean> {
  const tokens = loadTokens()
  if (!tokens) return false
  const res = await fetch(buildUrl('/auth/refresh'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: tokens.refresh_token }),
  })
  if (!res.ok) {
    saveTokens(null)
    return false
  }
  saveTokens(await res.json())
  return true
}

let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn
}

export async function request<T>(
  method: string,
  path: string,
  options: { body?: unknown; query?: Query; auth?: boolean } = {},
): Promise<T> {
  const { body, query, auth = true } = options

  const send = () => {
    const headers: Record<string, string> = {}
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    const tokens = loadTokens()
    if (auth && tokens) headers.Authorization = `Bearer ${tokens.access_token}`
    return fetch(buildUrl(path, query), {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  }

  let res = await send()
  if (res.status === 401 && auth && loadTokens()) {
    refreshing ??= refreshTokens().finally(() => {
      refreshing = null
    })
    if (await refreshing) res = await send()
  }
  if (res.status === 401 && auth) {
    saveTokens(null)
    onUnauthorized()
  }
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res))
  if (res.status === 204 || res.status === 202) {
    const text = await res.text()
    return (text ? JSON.parse(text) : undefined) as T
  }
  return (await res.json()) as T
}

// --- Các endpoint dùng trong admin ---------------------------------------------

export const api = {
  login: (email: string, password: string) =>
    request<TokenPair>('POST', '/auth/login', { body: { email, password }, auth: false }),
  logout: (refresh_token: string) =>
    request<void>('POST', '/auth/logout', { body: { refresh_token } }),
  me: () => request<User>('GET', '/me'),

  listUsers: (query: Query) => request<Page<UserListItem>>('GET', '/admin/users', { query }),
  createUser: (body: { email: string; password: string; role: Role; timezone: string }) =>
    request<User>('POST', '/admin/users', { body }),
  getUser: (id: string) => request<UserDetail>('GET', `/admin/users/${id}`),
  setRole: (id: string, role: Role) =>
    request<User>('PATCH', `/admin/users/${id}`, { body: { role } }),
  lockUser: (id: string) => request<User>('POST', `/admin/users/${id}/lock`),
  unlockUser: (id: string) => request<User>('POST', `/admin/users/${id}/unlock`),
  resetPassword: (id: string, new_password: string) =>
    request<void>('POST', `/admin/users/${id}/reset-password`, { body: { new_password } }),
  deleteUser: (id: string) => request<void>('DELETE', `/admin/users/${id}`),
  testNotification: (id: string, message?: string) =>
    request<{ queued: boolean }>('POST', `/admin/users/${id}/test-notification`, {
      body: message ? { message } : {},
    }),

  getDefaults: () => request<Settings>('GET', '/admin/settings'),
  patchDefaults: (body: SettingsPatch) => request<Settings>('PATCH', '/admin/settings', { body }),
  getUserSettings: (id: string) => request<UserSettings>('GET', `/admin/users/${id}/settings`),
  patchUserSettings: (id: string, body: SettingsPatch) =>
    request<UserSettings>('PATCH', `/admin/users/${id}/settings`, { body }),

  notificationLogs: (query: Query) =>
    request<Page<NotificationLog>>('GET', '/admin/notification-logs', { query }),
  auditLogs: (query: Query) => request<Page<AuditLog>>('GET', '/admin/audit-logs', { query }),
}
