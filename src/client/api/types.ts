export interface TaskRow {
  id: string
  title: string
  project_id: string
  due: string | null
  priority: number
  status: number
  tags: string[]
  is_all_day: boolean
  /** 「还剩 N 天起才显示」；null = 不折叠，一直显示 */
  reveal_days: number | null
}

/** 聚焦任务时按需读取的详细描述；content 为 null = 滴答里没写描述 */
export interface TaskDetail {
  id: string
  content: string | null
}

export interface AppSettings {
  /** 要读取的滴答清单 ID；`*` 表示遍历全部清单 */
  list_id: string
  /** 只保留带这个标签的任务；空字符串表示不过滤 */
  filter_tag: string
  /** 放「开始/结束」成对任务的清单；每天 00:00 转成专注记录 */
  focus_list_id: string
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

/** 登录态：GET /api/me 的返回，也是登录接口的返回。 */
export interface MeOut {
  authenticated: boolean
  username: string | null
}

export interface SyncStats {
  /** 本次扫描了几个清单（选「全部清单」时是未归档清单数） */
  lists: number
  /** 因为已归档被跳过的清单数 */
  archived: number
  fetched: number
  created: number
  updated: number
  skipped: number
  removed: number
}

export interface ListItem {
  id: string
  name: string
  /** 所属分组（文件夹）；同一分组的清单共用这个 ID */
  group_id: string | null
}

/** 一对可迁移的任务：早的当开始、晚的当结束 */
export interface FocusPair {
  title: string
  start_at: string
  end_at: string
  minutes: number
  start_task_id: string
  end_task_id: string
}

/** 被护栏拦下的任务（会保留在清单里，不删） */
export interface FocusSkip {
  title: string
  task_id: string
  /** no_due_date / all_day / future / too_short / too_long / unpaired */
  reason: string
}

export interface FocusPreview {
  list_id: string
  web_token_ready: boolean
  pairs: FocusPair[]
  skipped: FocusSkip[]
}

export interface FocusStats {
  pairs: number
  recorded: number
  /** 被标记完成的任务条数（不删除，只是完成） */
  completed: number
  skipped: number
  failed: number
}

export interface FocusRun {
  /** ok / partial / running */
  status: string
  message: string | null
  stats: FocusStats | null
}

export interface FocusRow {
  title: string
  start_at: string
  end_at: string
  /** pending / recorded / done / failed */
  state: string
  focus_id: string
  last_error: string | null
}

export interface FocusStatus {
  /** never / running / ok / partial / error */
  status: string
  trigger: string | null
  started_at: string | null
  finished_at: string | null
  stats: FocusStats | null
  error: string | null
  web_token_ready: boolean
  focus_list_id: string
  recent: FocusRow[]
}

/** 专注清单里落单的一条任务：同名任务两两配对之后剩下的那条 */
export interface FocusOpenTask {
  task_id: string
  title: string
  due: string
  content: string
  is_all_day: boolean
}

export interface FocusOpenTasks {
  list_id: string
  list_name: string
  /** 配对时长的合法区间（分钟），与后端 focus_min/max_minutes 一致 */
  min_minutes: number
  max_minutes: number
  /** 后端此刻的本地时间，用它的日期当「今天」 */
  now: string
  tasks: FocusOpenTask[]
}

export interface FocusEntry {
  task_id: string
  title: string
  due: string
}

/** 补完配对的结果：新任务 + 这一对最终会写成的专注记录 */
export interface FocusPairCreated {
  created: FocusEntry
  title: string
  start_at: string
  end_at: string
  minutes: number
  /** true = 结束时间还没到，要等下一轮才合并成专注记录 */
  will_wait: boolean
}
