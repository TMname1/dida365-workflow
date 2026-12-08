import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api } from '@/api'
import { ApiError, todayIso } from '@/api/http'
import type { TaskRow } from '@/api/types'
import { moveId } from '@/lib/order'

const STORAGE_PREFIX = 'dida365:done:'
const FOCUS_PREFIX = 'dida365:focus:'
const CATEGORY_KEY = 'dida365:category'
const COLLAPSED_KEY = 'dida365:collapsed'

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

/**
 * 父任务的展开/折叠状态。子树是"想看就展开"的东西，跟日期无关，
 * 所以键里**不带日期**，第二天不会自己弹开。
 */
function readCollapsed(): Set<string> {
  try {
    const raw = localStorage.getItem(COLLAPSED_KEY)
    const parsed = raw ? (JSON.parse(raw) as unknown) : []
    return new Set(Array.isArray(parsed) ? parsed.filter((id) => typeof id === 'string') : [])
  } catch {
    return new Set()
  }
}

function writeCollapsed(ids: Set<string>): void {
  try {
    localStorage.setItem(COLLAPSED_KEY, JSON.stringify([...ids]))
  } catch {
    // 同上
  }
}

/**
 * 任务列表的顺序只有一个真相：后端。
 *
 * 有到期日的按到期时间、优先级排；无日期的排在最后，按用户拖出来的 `sort_order` 排。
 * 前端不再二次排序，免得两套排序规则慢慢走偏（本地拖动也只重排无日期那一段）。
 */
export const useTodayStore = defineStore('today', () => {
  const tasks = ref<TaskRow[]>([])
  const listId = ref('')
  const filterTag = ref('')
  const loading = ref(false)
  const error = ref<string | null>(null)
  const doneIds = ref<Set<string>>(new Set())
  const category = ref<DueCategory>(readCategory())
  /** 被折叠的父任务 id；层级只在渲染时用，勾选/排序都不看它 */
  const collapsedIds = ref<Set<string>>(readCollapsed())

  const day = todayIso()
  /** 当前聚焦的任务；null = 不聚焦，所有任务正常显示 */
  const focusedId = ref<string | null>(readFocus(day))
  /** 聚焦时按需拉来的描述，键是 task id；只在本次会话里缓存，重新同步后清空 */
  const details = ref<Record<string, TaskDetailState>>({})

  /** 正在拖的任务 id；null = 没在拖 */
  const draggingId = ref<string | null>(null)
  /** 松手会插到哪条任务的前面/后面；null = 不在有效落点上 */
  const dropTarget = ref<{ id: string; after: boolean } | null>(null)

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

  /** 这个父任务当前是不是折叠的（只有带子任务的行才谈得上折叠） */
  function isCollapsed(id: string): boolean {
    return collapsedIds.value.has(id)
  }

  /** 展开/收起一个父任务的子树；状态存浏览器，刷新后保持不变 */
  function toggleCollapse(id: string): void {
    const next = new Set(collapsedIds.value)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    collapsedIds.value = next
    writeCollapsed(next)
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

  // —— 无日期任务的拖动排序 ——

  /**
   * 待提交的顺序。连续拖动时不逐个发请求，只保留最后一帧：
   * 串行发送能保证"最后拖的那次最后落库"，不会出现旧顺序盖掉新顺序。
   */
  let pendingOrder: string[] | null = null
  let savingOrder = false

  function queueOrder(ids: string[]): void {
    pendingOrder = ids
    void flushOrder()
  }

  async function flushOrder(): Promise<void> {
    if (savingOrder) return
    savingOrder = true
    try {
      while (pendingOrder !== null) {
        const ids = pendingOrder
        pendingOrder = null
        try {
          await api.setUndatedOrder(ids)
        } catch (err) {
          // 不回滚：回滚会让连续拖动跳来跳去，而且下一次同步反正以后端为准
          error.value =
            err instanceof ApiError ? err.message : '顺序没保存成功，刷新后会恢复成保存前的次序'
        }
      }
    } finally {
      savingOrder = false
    }
  }

  /**
   * 把一条无日期任务挪到另一条的前/后，本地先动，再异步落库。
   * 只重排"无日期"这一段，有日期的任务一律不动（它们由到期时间定位）。
   */
  function moveUndated(fromId: string, toId: string, after: boolean): void {
    const undated = tasks.value.filter((task) => task.due === null)
    const ids = undated.map((task) => task.id)
    const nextIds = moveId(ids, fromId, toId, after)
    if (nextIds === ids) return

    const byId = new Map(tasks.value.map((task) => [task.id, task] as const))
    const dated = tasks.value.filter((task) => task.due !== null)
    const reordered = nextIds
      .map((id) => byId.get(id))
      .filter((task): task is TaskRow => task !== undefined)

    // 顺序数组才是真相，sort_order 只是顺手对齐，方便下次同步后核对
    reordered.forEach((task, index) => {
      task.sort_order = index
    })
    tasks.value = [...dated, ...reordered]
    queueOrder(nextIds)
  }

  /** 开始拖某条任务（只有无日期的行会走到这里） */
  function beginDrag(id: string): void {
    draggingId.value = id
    dropTarget.value = null
  }

  /** 拖动经过某条任务：同一条同一侧不重复赋值，免得每帧都触发重渲染 */
  function hoverTarget(id: string, after: boolean): void {
    if (draggingId.value === null || id === draggingId.value) {
      if (dropTarget.value !== null) dropTarget.value = null
      return
    }
    const current = dropTarget.value
    if (current && current.id === id && current.after === after) return
    dropTarget.value = { id, after }
  }

  function cancelDrag(): void {
    draggingId.value = null
    dropTarget.value = null
  }

  /** 松手：把正在拖的那条插到目标的前/后 */
  function dropOn(id: string, after: boolean): void {
    const fromId = draggingId.value
    cancelDrag()
    if (fromId === null || fromId === id) return
    moveUndated(fromId, id, after)
  }

  async function load(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const [rows, settings] = await Promise.all([api.tasks(), api.settings()])
      // 顺序交给后端（到期时间 + 无日期的手动次序），这里不再二次排序
      tasks.value = rows
      // 折叠状态只留还在列表里的任务，免得键越攒越多
      const alive = new Set(rows.map((row) => row.id))
      if ([...collapsedIds.value].some((id) => !alive.has(id))) {
        const kept = new Set([...collapsedIds.value].filter((id) => alive.has(id)))
        collapsedIds.value = kept
        writeCollapsed(kept)
      }
      // 正文可能已经改过，旧缓存一律作废，等下次聚焦再读
      details.value = {}
      // 列表换了，拖动中的目标行可能已经不存在
      cancelDrag()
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
    draggingId,
    dropTarget,
    isDone,
    isFocused,
    isDimmed,
    toggle,
    toggleFocus,
    isCollapsed,
    toggleCollapse,
    clearFocus,
    detailOf,
    loadDetail,
    setCategory,
    setRevealDays,
    beginDrag,
    hoverTarget,
    cancelDrag,
    dropOn,
    load,
    refresh,
  }
})
