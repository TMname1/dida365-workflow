import type { TaskRow } from '@/api/types'

/** 到期日距 `today` 的天数；负数是逾期，0 是今天。日期都是 `YYYY-MM-DD`。 */
export function dayDiff(due: string, today: string): number {
  const oneDay = 24 * 60 * 60 * 1000
  const target = new Date(`${due}T00:00:00`).getTime()
  const base = new Date(`${today}T00:00:00`).getTime()
  return Math.round((target - base) / oneDay)
}

type Foldable = Pick<TaskRow, 'due' | 'reveal_days'>

/**
 * 是否该收进折叠区：剩余天数 **大于** 阈值才折叠。
 * 没有到期日（谈不上还剩几天）或没设阈值 → 一直显示。
 */
export function isFolded(task: Foldable, today: string): boolean {
  if (task.due === null || task.reveal_days === null) return false
  return dayDiff(task.due, today) > task.reveal_days
}

/** 列表的拆分结果：正常显示区 + 两个各自折叠的栏。 */
export interface SplitTasks {
  visible: TaskRow[]
  /** 没到显示时间的（还没勾掉） */
  pending: TaskRow[]
  /** 已勾选完成的 */
  done: TaskRow[]
}

/**
 * 按「显不显示」把任务分成三堆。
 *
 * 收进折叠区的条件有两个，逻辑一样（都不在主列表里，展开才能看到），
 * 但分属两个独立的折叠栏：
 * 1. 没到显示时间 —— 剩余天数大于阈值；
 * 2. 已勾选完成 —— 勾完就该让位。
 */
export function splitTasks(
  tasks: TaskRow[],
  today: string,
  isDone: (id: string) => boolean,
): SplitTasks {
  const visible: TaskRow[] = []
  const pending: TaskRow[] = []
  const done: TaskRow[] = []

  for (const task of tasks) {
    if (isDone(task.id)) done.push(task)
    else if (isFolded(task, today)) pending.push(task)
    else visible.push(task)
  }

  return { visible, pending, done }
}

/** 阈值输入框的解析结果：null = 清除阈值，'invalid' = 不合法。 */
export type RevealInput = number | null | 'invalid'

/**
 * 解析「还剩几天」输入框。
 *
 * 注意 `type="number"` 的 `v-model` 给出的是 **number**（清空时是空字符串），
 * 不是 string —— 所以入参按 unknown 处理，统一转字符串再判空。
 */
export function parseRevealDays(input: unknown, max = 365): RevealInput {
  const raw = String(input ?? '').trim()
  if (raw === '') return null
  const days = Number(raw)
  if (!Number.isInteger(days) || days < 0 || days > max) return 'invalid'
  return days
}
