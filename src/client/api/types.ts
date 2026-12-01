export interface PlanItem {
  id: number | null
  task_id: string
  title: string
  date: string
  hours: number
  reason: string
  status: 'planned' | 'in_progress' | 'done' | 'skipped' | 'cancelled'
  locked: boolean
  /** 状态标签，由后端按字段事实给出：published / locked / in_progress / done / frozen */
  flags: string[]
  origin: string
  dida_task_id: string | null
}

export interface DayPlan {
  date: string
  capacity_hours: number
  limit_hours: number
  planned_hours: number
  status: string
}

export interface FutureItem {
  task_id: string
  title: string
  hours: number
  reason: string
}

export interface FutureDay {
  date: string
  items: FutureItem[]
}

export interface Unplanned {
  task_id: string
  title: string
  remaining_hours: number
  reason: string
}

export interface Unconfirmed {
  plan_item_id: number
  task_id: string
  date: string
  hours: number
  title: string
}

export interface Plan {
  date: string
  version: number
  risk_level: 'ok' | 'tight' | 'infeasible'
  advice: string
  items: PlanItem[]
  days: DayPlan[]
  unplanned: Unplanned[]
  unconfirmed: Unconfirmed[]
  planned_hours: number
  capacity_hours: number
  unchanged: boolean
  guard_triggered: boolean
}

export interface TaskRow {
  id: string
  title: string
  project_id: string
  due: string | null
  priority: number
  status: number
  tags: string[]
  estimate_hours: number | null
  spent_hours: number
  remaining_hours: number | null
  remaining_source: string
  progress: number | null
  items_total: number
  items_done: number
  in_schedule: boolean
  excluded_reason: string | null
}

export interface CapacityRow {
  date: string
  minutes: number
  hours: number
  source: 'explicit' | 'default'
}

export interface AppSettings {
  sched_tags: string[]
  plan_project_name: string
  default_daily_hours: number
  buffer_ratio: number
  infeasible_ratio: number
  max_task_day_hours: number
  min_slice_minutes: number
  horizon_days: number
  retention_days: number
  workday: string[]
  progress_mode: string
}

export interface Health {
  status: string
  db: string
  dida_configured: boolean
  token_ready: boolean
  version: string
}

export interface AuthStatus {
  configured: boolean
  token_ready: boolean
  expired: boolean
  redirect_uri: string
}

export interface SyncStats {
  projects: number
  fetched: number
  created: number
  updated: number
  completed: number
  deleted: number
  untagged: number
  stale: boolean
}
