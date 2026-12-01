import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api } from '@/api'
import { ApiError, todayIso } from '@/api/http'
import type { TaskRow } from '@/api/types'

const STORAGE_PREFIX = 'dida365:done:'

/** 勾选状态只存在浏览器里，键里带日期 —— 第二天打开自然就是全新的一天。 */
function storageKey(day: string): string {
  return `${STORAGE_PREFIX}${day}`
}

function readDone(day: string): Set<string> {
  try {
    // 顺手清掉别的日期的记录，等于"次日自动清空"
    for (let i = localStorage.length - 1; i >= 0; i -= 1) {
      const key = localStorage.key(i)
      if (key?.startsWith(STORAGE_PREFIX) && key !== storageKey(day)) {
        localStorage.removeItem(key)
      }
    }
    const raw = localStorage.getItem(storageKey(day))
    const parsed = raw ? (JSON.parse(raw) as unknown) : []
    return new Set(Array.isArray(parsed) ? parsed.filter((id) => typeof id === 'string') : [])
  } catch {
    return new Set()
  }
}

function writeDone(day: string, ids: Set<string>): void {
  try {
    localStorage.setItem(storageKey(day), JSON.stringify([...ids]))
  } catch {
    // 隐私模式等场景写不进去，忽略即可，功能退化为本次会话有效
  }
}

/** 到期时间升序；没有到期日的排最后；同一天按优先级降序。 */
export function compareByDue(a: TaskRow, b: TaskRow): number {
  if (a.due === b.due) return b.priority - a.priority
  if (a.due === null) return 1
  if (b.due === null) return -1
  return a.due < b.due ? -1 : 1
}

export const useTodayStore = defineStore('today', () => {
  const tasks = ref<TaskRow[]>([])
  const listId = ref('')
  const filterTag = ref('')
  const loading = ref(false)
  const error = ref<string | null>(null)
  const doneIds = ref<Set<string>>(new Set())

  const day = todayIso()

  /** 今天到期 + 已逾期（都不看标签）。 */
  const todayTasks = computed(() =>
    tasks.value.filter((task) => task.due !== null && task.due <= day),
  )
  /** 其余：未来的、或没有到期日但带标签的。 */
  const laterTasks = computed(() =>
    tasks.value.filter((task) => !(task.due !== null && task.due <= day)),
  )

  const doneCount = computed(
    () => tasks.value.filter((task) => doneIds.value.has(task.id)).length,
  )

  function isDone(id: string): boolean {
    return doneIds.value.has(id)
  }

  function toggle(id: string): void {
    const next = new Set(doneIds.value)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    doneIds.value = next
    writeDone(day, next)
  }

  async function load(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const [rows, settings] = await Promise.all([api.tasks(), api.settings()])
      tasks.value = [...rows].sort(compareByDue)
      listId.value = settings.list_id
      filterTag.value = settings.filter_tag
    } catch (err) {
      if (err instanceof ApiError && err.code === 'not_configured') {
        error.value = '尚未完成滴答授权，去设置页连接'
      } else if (err instanceof ApiError) {
        error.value = err.message
      } else {
        error.value = '无法连接后端，确认服务已启动'
      }
    } finally {
      loading.value = false
    }
  }

  /** 拉一次滴答最新数据，再刷新列表。 */
  async function refresh(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      await api.sync()
    } catch (err) {
      error.value =
        err instanceof ApiError ? err.message : '同步失败，检查设置里的清单 ID 与授权状态'
      loading.value = false
      return
    }
    await load()
  }

  doneIds.value = readDone(day)

  return {
    tasks,
    listId,
    filterTag,
    loading,
    error,
    doneCount,
    day,
    todayTasks,
    laterTasks,
    isDone,
    toggle,
    load,
    refresh,
  }
})
