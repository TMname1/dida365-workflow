import { http } from './http'
import type {
  AppSettings,
  AuthStatus,
  FocusPreview,
  FocusRun,
  FocusStatus,
  Health,
  ListItem,
  SyncStats,
  TaskRow,
} from './types'

export const api = {
  health: () => http.get<Health>('/health'),

  authStatus: () => http.get<AuthStatus>('/auth/status'),
  authorizeUrl: () => http.get<{ url: string }>('/auth/authorize-url'),

  lists: () => http.get<ListItem[]>('/lists'),

  sync: () => http.post<SyncStats>('/sync'),

  tasks: () => http.get<TaskRow[]>('/tasks'),

  settings: () => http.get<AppSettings>('/settings'),
  patchSettings: (patch: Partial<AppSettings>) => http.patch<AppSettings>('/settings', patch),

  focusStatus: () => http.get<FocusStatus>('/focus/status'),
  focusPreview: () => http.post<FocusPreview>('/focus/preview'),
  focusMigrate: () => http.post<FocusRun>('/focus/migrate'),
}
