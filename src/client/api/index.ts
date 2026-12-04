import { http } from './http'
import type {
  AppSettings,
  AuthStatus,
  FocusEntry,
  FocusOpenTasks,
  FocusPairCreated,
  FocusPreview,
  FocusRun,
  FocusStatus,
  Health,
  ListItem,
  MeOut,
  SyncStats,
  TaskDetail,
  TaskRow,
} from './types'

export const api = {
  /** 登录态：未登录返回 authenticated=false（不是 401，前端启动时先问它） */
  me: () => http.get<MeOut>('/me'),
  login: (username: string, password: string) => http.post<MeOut>('/login', { username, password }),
  logout: () => http.post<{ ok: boolean }>('/logout'),

  health: () => http.get<Health>('/health'),

  authStatus: () => http.get<AuthStatus>('/auth/status'),
  authorizeUrl: () => http.get<{ url: string }>('/auth/authorize-url'),

  lists: () => http.get<ListItem[]>('/lists'),

  sync: () => http.post<SyncStats>('/sync'),

  tasks: () => http.get<TaskRow[]>('/tasks'),
  /** 读某个任务的详细描述：优先问滴答，拿不到退回本地镜像 */
  taskDetail: (taskId: string) =>
    http.get<TaskDetail>(`/tasks/${encodeURIComponent(taskId)}/detail`),
  /** 设置某个任务「还剩 N 天起才显示」；传 null 清除阈值 */
  setRevealDays: (taskId: string, revealDays: number | null) =>
    http.put<{ task_id: string; reveal_days: number | null }>(
      `/tasks/${encodeURIComponent(taskId)}/reveal-days`,
      { reveal_days: revealDays },
    ),

  /** 拖完无日期任务后提交它们的先后次序（从前往后的完整 id 列表） */
  setUndatedOrder: (ids: string[]) =>
    http.put<{ ids: string[] }>('/tasks/order', { ids }),

  settings: () => http.get<AppSettings>('/settings'),
  patchSettings: (patch: Partial<AppSettings>) => http.patch<AppSettings>('/settings', patch),

  focusStatus: () => http.get<FocusStatus>('/focus/status'),
  focusPreview: () => http.post<FocusPreview>('/focus/preview'),
  focusMigrate: () => http.post<FocusRun>('/focus/migrate'),

  /** 专注清单里还没配成对的任务（含昨天/前天遗留的） */
  focusTasks: () => http.get<FocusOpenTasks>('/focus/tasks'),
  /** 在专注清单里建一条任务；due 日期不限 */
  focusCreateTask: (body: { title: string; content?: string; due: string }) =>
    http.post<FocusEntry>('/focus/tasks', body),
  /** 给落单任务补一条同名任务，凑成一对 */
  focusPairTask: (taskId: string, due: string) =>
    http.post<FocusPairCreated>(`/focus/tasks/${encodeURIComponent(taskId)}/pair`, { due }),
}
