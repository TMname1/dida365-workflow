/**
 * API 基地址。
 *
 * 生产环境是**跨源**调用：前端静态产物在 Cloudflare Pages，后端跑在阿里云 ECS
 * 并经 Cloudflare Tunnel 暴露在另一个子域（见 README.deploy.md）。
 * 构建时由 .env.production 的 VITE_API_BASE 注入绝对地址。
 *
 * 本地开发不设这个变量，回退相对路径 /api，交给 vite.config.ts 的 proxy 转到 8000。
 */
function resolveBase(): string {
  const raw = (import.meta.env.VITE_API_BASE ?? '').trim().replace(/\/+$/, '')
  if (!raw) return '/api'
  // 允许只写 origin（https://todo-api.example.com），自动补 /api
  return raw.endsWith('/api') ? raw : `${raw}/api`
}

const BASE = resolveBase()

/**
 * 会话过期时由 main.ts 注册：清空登录态并跳登录页。
 * 用回调而不是直接 import router，避免 http → router → views → api → http 的循环依赖。
 */
let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(fn: () => void): void {
  unauthorizedHandler = fn
}

export class ApiError extends Error {
  code: string
  status: number
  details: Record<string, unknown>

  constructor(
    message: string,
    code: string,
    status: number,
    details: Record<string, unknown> = {},
  ) {
    super(message)
    this.code = code
    this.status = status
    this.details = details
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, {
    // 登录态是 HttpOnly Cookie。跨源部署（Pages ↔ Tunnel）必须用 'include'：
    // 'same-origin' 在跨源请求下根本不会带 Cookie，表现就是"密码正确但一直回登录页"。
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...init.headers },
    ...init,
  })
  const text = await resp.text()
  const payload = text ? JSON.parse(text) : null

  if (!resp.ok) {
    const error = payload?.error ?? {}
    // 401 只在"会话中途失效"时出现：登录接口自己失败也返回 401，
    // 但那时还没登录，跳登录页只会刷新表单，交给调用方处理。
    if (resp.status === 401 && path !== '/login' && unauthorizedHandler) {
      unauthorizedHandler()
    }
    throw new ApiError(
      error.message ?? `请求失败（${resp.status}）`,
      error.code ?? 'http_error',
      resp.status,
      error.details ?? {},
    )
  }
  return payload as T
}

export const http = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: 'POST',
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: 'PUT',
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  patch: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: 'PATCH',
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
}

/** 后端返回的日期是 ISO 字符串；转成"12/05"这类展示用短格式。 */
export function shortDate(iso: string): string {
  const [, month, day] = iso.split('-')
  return `${Number(month)}/${Number(day)}`
}

export function todayIso(): string {
  const now = new Date()
  const offset = now.getTimezoneOffset() * 60000
  return new Date(now.getTime() - offset).toISOString().slice(0, 10)
}

export function humanDate(iso: string): string {
  const date = new Date(`${iso}T00:00:00`)
  const weekday = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][date.getDay()]
  return `${date.getMonth() + 1}月${date.getDate()}日 · ${weekday}`
}
