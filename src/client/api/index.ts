import { http } from './http'
import type {
  AppSettings,
  AuthStatus,
  CapacityRow,
  FutureDay,
  Health,
  Plan,
  SyncStats,
  TaskRow,
} from './types'

export const api = {
  health: () => http.get<Health>('/health'),

  authStatus: () => http.get<AuthStatus>('/auth/status'),
  authorizeUrl: () => http.get<{ url: string }>('/auth/authorize-url'),

  sync: () => http.post<SyncStats>('/sync'),
  syncStatus: () => http.get<Record<string, unknown>>('/sync/status'),

  planToday: (day?: string) => http.get<Plan>(`/plan/today${day ? `?day=${day}` : ''}`),
  regenerate: (scope: 'all' | 'today' = 'all', force = false) =>
    http.post<Plan>('/plan/regenerate', { scope, force }),
  publish: () => http.post<{ created: number; skipped: number }>('/plan/publish'),
  future: () => http.get<FutureDay[]>('/plan/future'),
  lockItem: (id: number) => http.post<{ id: number; locked: boolean }>(`/plan/items/${id}/lock`),
  setItemStatus: (id: number, status: string) =>
    http.post<{ id: number; status: string }>(`/plan/items/${id}/status?status=${status}`),

  tasks: (scope: 'pool' | 'unestimated' | 'all' | 'done' = 'pool') =>
    http.get<TaskRow[]>(`/tasks?scope=${scope}`),
  setEstimate: (taskId: string, hours: number) =>
    http.patch<TaskRow>(`/tasks/${taskId}`, { estimate_hours: hours }),
  bulkEstimate: (items: { task_id: string; estimate_hours: number }[]) =>
    http.post<{ updated: number }>('/tasks/estimates/bulk', { items }),

  capacity: (from?: string, to?: string) => {
    const query = new URLSearchParams()
    if (from) query.set('from', from)
    if (to) query.set('to', to)
    return http.get<CapacityRow[]>(`/capacity?${query.toString()}`)
  },
  setCapacity: (day: string, minutes: number) =>
    http.put<CapacityRow>(`/capacity/${day}`, { minutes }),

  settings: () => http.get<AppSettings>('/settings'),
  patchSettings: (patch: Partial<AppSettings>) => http.patch<AppSettings>('/settings', patch),
}
