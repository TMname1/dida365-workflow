/**
 * 无日期任务的拖动排序：算新次序。
 *
 * 只处理"无日期"这一段 id —— 有到期日的任务由到期时间定位，不参与拖动，
 * 所以这里不需要知道它们的任何信息。
 */

/**
 * 把 `fromId` 挪到 `toId` 的前面（`after=false`）或后面（`after=true`），返回新数组。
 *
 * 以下情况原样返回（引用相同，调用方可以用 `next === ids` 判断"没变化"）：
 * - 两个 id 有一个不在列表里；
 * - 拖到自己身上；
 * - 挪完次序其实没变（比如往前一条的后面放）。
 */
export function moveId(ids: string[], fromId: string, toId: string, after: boolean): string[] {
  if (fromId === toId) return ids
  if (!ids.includes(fromId) || !ids.includes(toId)) return ids

  const rest = ids.filter((id) => id !== fromId)
  const anchor = rest.indexOf(toId)
  const cut = after ? anchor + 1 : anchor
  const next = [...rest.slice(0, cut), fromId, ...rest.slice(cut)]

  return next.every((id, index) => id === ids[index]) ? ids : next
}
