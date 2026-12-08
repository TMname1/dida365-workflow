import { describe, expect, it } from 'vitest'

import type { TaskRow } from '@/api/types'
import { MAX_DEPTH, buildRows } from '@/lib/tree'

/** 只关心层级相关的字段，其余给个默认值 */
function row(id: string, parentId: string | null = null, due: string | null = null): TaskRow {
  return {
    id,
    title: id,
    project_id: 'p1',
    due,
    priority: 0,
    status: 0,
    tags: [],
    is_all_day: true,
    parent_id: parentId,
    reveal_days: null,
    sort_order: null,
  }
}

const none = () => false

describe('buildRows', () => {
  it('全是顶级任务时保持后端顺序', () => {
    const rows = buildRows([row('a'), row('b'), row('c')], none)
    expect(rows.map((r) => r.task.id)).toEqual(['a', 'b', 'c'])
    expect(rows.every((r) => r.depth === 0 && r.childCount === 0)).toBe(true)
  })

  it('子任务紧跟在父任务后面，即使后端把子任务排在前面', () => {
    // 后端按到期日排：子任务 12-08、父任务 12-10，子任务先出现
    const rows = buildRows(
      [row('child', 'parent', '2026-12-08'), row('parent', null, '2026-12-10')],
      none,
    )
    expect(rows.map((r) => r.task.id)).toEqual(['parent', 'child'])
    expect(rows.map((r) => r.depth)).toEqual([0, 1])
    expect(rows[0]!.childCount).toBe(1)
    expect(rows[1]!.childCount).toBe(0)
  })

  it('多层嵌套逐层加 depth', () => {
    const rows = buildRows([row('a'), row('b', 'a'), row('c', 'b'), row('d')], none)
    expect(rows.map((r) => [r.task.id, r.depth])).toEqual([
      ['a', 0],
      ['b', 1],
      ['c', 2],
      ['d', 0],
    ])
  })

  it('父任务不在本次数据里 → 当顶级任务显示，绝不隐藏', () => {
    // 父任务已完成 / 被标签筛掉时，node 的 parent_id 指向一条不存在的行
    const rows = buildRows([row('orphan', 'gone'), row('other')], none)
    expect(rows.map((r) => r.task.id)).toEqual(['orphan', 'other'])
    expect(rows[0]!.depth).toBe(0)
  })

  it('折叠父任务后子孙都不出现，但父任务自己还在', () => {
    const rows = buildRows([row('a'), row('b', 'a'), row('c', 'b')], (id) => id === 'a')
    expect(rows.map((r) => r.task.id)).toEqual(['a'])
    expect(rows[0]!.collapsed).toBe(true)
    expect(rows[0]!.childCount).toBe(1)
  })

  it('只折叠子任务时，父任务和它是展开状态', () => {
    const rows = buildRows([row('a'), row('b', 'a'), row('c', 'b')], (id) => id === 'b')
    expect(rows.map((r) => [r.task.id, r.collapsed])).toEqual([
      ['a', false],
      ['b', true],
    ])
  })

  it('自引用当顶级处理', () => {
    const rows = buildRows([row('a', 'a')], none)
    expect(rows.map((r) => [r.task.id, r.depth])).toEqual([['a', 0]])
  })

  it('数据里成环时不死循环，环里的任务兜底平铺', () => {
    const rows = buildRows([row('a', 'b'), row('b', 'a')], none)
    expect(rows).toHaveLength(2)
    expect(new Set(rows.map((r) => r.task.id))).toEqual(new Set(['a', 'b']))
  })

  it('缩进层数封顶，不随脏数据无限加深', () => {
    // a → b → c → d → e → f
    const chain = [row('a'), row('b', 'a'), row('c', 'b'), row('d', 'c'), row('e', 'd'), row('f', 'e')]
    const rows = buildRows(chain, none)
    expect(rows.map((r) => r.depth)).toEqual([0, 1, 2, 3, 4, MAX_DEPTH])
  })

  it('空列表返回空数组', () => {
    expect(buildRows([], none)).toEqual([])
  })
})
