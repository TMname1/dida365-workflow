import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api } from '@/api'
import { ApiError, todayIso } from '@/api/http'
import type { TaskRow } from '@/api/types'

const STORAGE_PREFIX = 'dida365:done:'
const FOCUS_PREFIX = 'dida365:focus:'
const CATEGORY_KEY = 'dida365:category'

/** 按有无到期日分类：全部 / 只看有日期 / 只看无日期 */
export type DueCategory = 'all' | 'due' | 'nodue'

/** 任务描述的三态：读取中 / 拿到（可能确实没有）/ 失败 */
export type TaskDetailState =
  | { status: 'loading' }
  | { status: 'ready'; content: string | null }
  | { status: 'error'; message: string }

function readCategory(): DueCategory {
  try {
    const raw = localStorage.getItem(CATEGORY_KEY)
    return raw === 'due' || raw === 'nodue' ? raw : 'all'
  } catch {
    return 'all'
  }
}

function writeCategory(value: DueCategory): void {
  try {
    localStorage.setItem(CATEGORY_KEY, value)
  } catch {
    // 写不进去就只在本次会话生效
  }
}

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

/**
 * 聚焦状态也只存在浏览器里，键里同样带日期 —— 第二天自动失效，
 * 不会出现"昨天聚焦的任务今天还压着别的任务"。
 */
function focusKey(day: string): string {
  return `${FOCUS_PREFIX}${day}`
}

function readFocus(day: string): string | null {
  try {
    for (let i = localStorage.length - 1; i >= 0; i -= 1) {
      const key = localStorage.key(i)
      if (key?.startsWith(FOCUS_PREFIX) && key !== focusKey(day)) {
        localStorage.removeItem(key)
      }
    }
    const raw = localStorage.getItem(focusKey(day))
    return raw ? raw : null
  } catch {
    return null
  }
}

function writeFocus(day: string, id: string | null): void {
  try {
    if (id === null) localStorage.removeItem(focusKey(day))
    else localStorage.setItem(focusKey(day), id)
  } catch {
    // 同上，写不进去就只在本次会话生效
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
  const category = ref<DueCategory>(readCategory())

  const day = todayIso()
  /** 当前聚焦的任务；null = 不聚焦，所有任务正常显示 */
  const focusedId = ref<string | null>(readFocus(day))
  /** 聚焦时按需拉来的描述，键是 task id；只在本次会话里缓存，重新同步后清空 */
  const details = ref<Record<string, TaskDetailState>>({})

  const doneCount = computed(() => tasks.value.filter((task) => doneIds.value.has(task.id)).length)

  function isDone(id: string): boolean {
    return doneIds.value.has(id)
  }

  function isFocused(id: string): boolean {
    return focusedId.value === id
  }

  /** 有任务聚焦、且不是这一条 → 该变暗 */
  function isDimmed(id: string): boolean {
    return focusedId.value !== null && focusedId.value !== id
  }

  /** 点一下聚焦，再点一下（或点它自己）取消聚焦。 */
  function toggleFocus(id: string): void {
    const next = focusedId.value === id ? null : id
    focusedId.value = next
    writeFocus(day, next)
  }

  function detailOf(id: string): TaskDetailState | undefined {
    return details.value[id]
  }

  /**
   * 聚焦时读一次描述。已有结果（含"确实没有"）就不再请求；
   * 失败的不缓存，重新聚焦或点一下错误行可以再试。
   */
  async function loadDetail(id: string): Promise<void> {
    const cached = details.value[id]
    if (cached && cached.status !== 'error') return

    details.value = { ...details.value, [id]: { status: 'loading' } }
    try {
      const detail = await api.taskDetail(id)
      details.value = { ...details.value, [id]: { status: 'ready', content: detail.content } }
    } catch (err) {
      details.value = {
        ...details.value,
        [id]: {
          status: 'error',
          message: err instanceof ApiError ? err.message : '读取描述失败',
        },
      }
    }
  }

  function clearFocus(): void {
    focusedId.value = null
    writeFocus(day, null)
  }

  function toggle(id: string): void {
    const next = new Set(doneIds.value)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    doneIds.value = next
    writeDone(day, next)
  }

  function setCategory(value: DueCategory): void {
    category.value = value
    writeCategory(value)
  }

  /** 设置/清除某个任务的显示阈值；成功后就地更新，不重新拉整个列表。 */
  async function setRevealDays(id: string, days: number | null): Promise<void> {
    const saved = await api.setRevealDays(id, days)
    const task = tasks.value.find((row) => row.id === id)
    if (task) task.reveal_days = saved.reveal_days
  }

  async function load(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const [rows, settings] = await Promise.all([api.tasks(), api.settings()])
      tasks.value = [...rows].sort(compareByDue)
      // 正文可能已经改过，旧缓存一律作废，等下次聚焦再读
      details.value = {}
      listId.value = settings.list_id
      filterTag.value = settings.filter_tag
      // 聚焦的任务可能已经完成/删掉了，留着会让整页都变暗
      if (focusedId.value !== null && !tasks.value.some((row) => row.id === focusedId.value)) {
        clearFocus()
      } else if (focusedId.value !== null) {
        // 缓存刚被清空，聚焦中的那条不会重新触发 watcher，这里补一次
        void loadDetail(focusedId.value)
      }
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
    category,
    focusedId,
    isDone,
    isFocused,
    isDimmed,
    toggle,
    toggleFocus,
    clearFocus,
    detailOf,
    loadDetail,
    setCategory,
    setRevealDays,
    load,
    refresh,
  }
})
