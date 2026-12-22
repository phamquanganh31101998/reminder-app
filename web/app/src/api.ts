// Client gọi backend. Mọi request đi qua `/api` (xem vite.config.ts).
// Access token sống 15 phút; khi gặp 401 thì tự dùng refresh token lấy cặp token mới
// rồi gửi lại request đúng 1 lần.

const BASE = import.meta.env.VITE_API_BASE ?? '/api'
const STORAGE_KEY = 'reminder-app.tokens'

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

export type ReminderStatus = 'pending' | 'queued' | 'sent' | 'failed'

export interface Reminder {
  id: string
  title: string
  note: string | null
  due_at: string
  all_day: boolean
  fire_at: string
  status: ReminderStatus
  attempts: number
  sent_at: string | null
  created_at: string
  updated_at: string
}

/** Gửi `due_at` (giờ cụ thể, có múi giờ) HOẶC `date` (cả ngày, YYYY-MM-DD). */
export type ReminderInput = {
  title: string
  note?: string | null
} & ({ due_at: string; date?: never } | { date: string; due_at?: never })

export interface TelegramLink {
  code: string
  url: string | null
  expires_at: string
}

export interface PushSubscriptionInput {
  endpoint: string
  keys: { p256dh: string; auth: string }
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

// --- Các endpoint dùng trong app ---------------------------------------------

export const api = {
  login: (email: string, password: string) =>
    request<TokenPair>('POST', '/auth/login', { body: { email, password }, auth: false }),
  register: (email: string, password: string, timezone: string) =>
    request<User>('POST', '/auth/register', { body: { email, password, timezone }, auth: false }),
  logout: (refresh_token: string) =>
    request<void>('POST', '/auth/logout', { body: { refresh_token } }),
  me: () => request<User>('GET', '/me'),
  updateMe: (body: { timezone: string }) => request<User>('PATCH', '/me', { body }),

  listReminders: (query: Query = {}) =>
    request<Page<Reminder>>('GET', '/me/reminders', { query: { size: 200, ...query } }),
  getReminder: (id: string) => request<Reminder>('GET', `/me/reminders/${id}`),
  createReminder: (body: ReminderInput) =>
    request<Reminder>('POST', '/me/reminders', { body }),
  updateReminder: (id: string, body: Partial<ReminderInput>) =>
    request<Reminder>('PATCH', `/me/reminders/${id}`, { body }),
  deleteReminder: (id: string) => request<void>('DELETE', `/me/reminders/${id}`),

  getSettings: () => request<UserSettings>('GET', '/me/settings'),
  patchSettings: (body: SettingsPatch) =>
    request<UserSettings>('PATCH', '/me/settings', { body }),

  channels: () => request<Channel[]>('GET', '/me/channels'),
  deleteChannel: (id: string) => request<void>('DELETE', `/me/channels/${id}`),
  telegramLink: () => request<TelegramLink>('POST', '/me/telegram/link'),
  webPushConfig: () => request<{ public_key: string }>('GET', '/me/webpush/config'),
  subscribePush: (body: PushSubscriptionInput) =>
    request<Channel>('POST', '/me/webpush/subscriptions', { body }),
  unsubscribePush: (endpoint: string) =>
    request<void>('DELETE', '/me/webpush/subscriptions', { body: { endpoint } }),
  testNotification: () => request<{ queued: boolean }>('POST', '/me/test-notification', { body: {} }),
}
