import type { TaskRow } from '@/api/types'

/**
 * 把后端的扁平列表按 `parent_id` 折成树，再摊平成"一行一条"的渲染序列。
 *
 * 为什么摊平而不嵌套：DOM 还是一层 `<ul>`，现有拖拽、落点线、`space-y-2`
 * 全都不用改，缩进只靠 `depth` 控制。
 *
 * 三条硬规则（都有对应的测试）：
 * 1. 父任务不在本次数据里（已完成、被标签筛掉、在别的清单）→ 当顶级任务显示。
 *    宁可少缩进一层，也不能把任务藏起来——用户会以为任务丢了。
 * 2. 顶级任务保持后端给的顺序，子任务紧跟在父任务后面（DFS）。
 *    后端按到期日排序，子任务可能排在父任务前面，这里必须重排。
 * 3. 折叠只影响渲染，不影响数据：父任务折叠时，子孙不出现在结果里。
 */

/** 缩进上限：滴答本身最多 5 级，再深就只加缩进不加层级感了 */
export const MAX_DEPTH = 4

/** 扁平化后的一行 */
export interface TreeRow {
  task: TaskRow
  /** 0 = 顶级；1 = 直接子任务……（最多 MAX_DEPTH） */
  depth: number
  /** 直接子任务数；0 = 叶子，不画展开箭头 */
  childCount: number
  /** 有子任务且当前折叠：子孙不会出现在结果里 */
  collapsed: boolean
}

/**
 * @param tasks 后端给的扁平列表（顺序即优先级）
 * @param isCollapsed 某个父任务是否被用户折叠了
 */
export function buildRows(tasks: TaskRow[], isCollapsed: (id: string) => boolean): TreeRow[] {
  const byId = new Map<string, TaskRow>()
  for (const task of tasks) byId.set(task.id, task)

  const childrenOf = new Map<string, TaskRow[]>()
  const roots: TaskRow[] = []

  for (const task of tasks) {
    const parent = task.parent_id
    // 自引用也是脏数据，一并当顶级处理
    if (parent === null || parent === task.id || !byId.has(parent)) {
      roots.push(task)
      continue
    }
    const siblings = childrenOf.get(parent)
    if (siblings) siblings.push(task)
    else childrenOf.set(parent, [task])
  }

  const rows: TreeRow[] = []
  const seen = new Set<string>()

  /** 折叠时把整棵子树标记成"已处理"，不产出行——否则末尾的兜底逻辑会把它们当孤儿捞回来 */
  const markSubtree = (task: TaskRow): void => {
    if (seen.has(task.id)) return
    seen.add(task.id)
    for (const kid of childrenOf.get(task.id) ?? []) markSubtree(kid)
  }

  const walk = (task: TaskRow, depth: number): void => {
    // 脏数据里万一是环（A→B→A），靠它兜住，避免无限递归
    if (seen.has(task.id)) return
    seen.add(task.id)

    const kids = childrenOf.get(task.id) ?? []
    const collapsed = kids.length > 0 && isCollapsed(task.id)
    rows.push({
      task,
      depth: Math.min(depth, MAX_DEPTH),
      childCount: kids.length,
      collapsed,
    })
    if (collapsed) {
      for (const kid of kids) markSubtree(kid)
      return
    }
    for (const kid of kids) walk(kid, depth + 1)
  }

  for (const root of roots) walk(root, 0)
  // 环里的任务没有被任何顶级任务领到，兜底平铺——同样不能静默丢掉
  for (const task of tasks) {
    if (!seen.has(task.id)) walk(task, 0)
  }

  return rows
}
