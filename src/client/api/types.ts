export interface TaskRow {
  id: string
  title: string
  project_id: string
  due: string | null
  priority: number
  status: number
  tags: string[]
  is_all_day: boolean
}

export interface AppSettings {
  /** 要读取的滴答清单 ID；`*` 表示遍历全部清单 */
  list_id: string
  /** 只保留带这个标签的任务；空字符串表示不过滤 */
  filter_tag: string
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
  /** 已归档（滴答里的 closed）；选「全部清单」时会被跳过 */
  closed: boolean
}
