import { describe, expect, it } from 'vitest'

import type { TaskRow } from '@/api/types'
import { dayDiff, isFolded, parseRevealDays, splitTasks } from '@/lib/due'

describe('dayDiff', () => {
  it('未来为正、今天为 0、逾期为负', () => {
    expect(dayDiff('2026-12-05', '2026-12-02')).toBe(3)
    expect(dayDiff('2026-12-02', '2026-12-02')).toBe(0)
    expect(dayDiff('2026-11-30', '2026-12-02')).toBe(-2)
  })

  it('跨月、跨年不出错', () => {
    expect(dayDiff('2027-01-01', '2026-12-31')).toBe(1)
    expect(dayDiff('2026-03-01', '2026-02-28')).toBe(1)
  })
})

describe('isFolded', () => {
  const today = '2026-12-02'

  it('剩余天数大于阈值才折叠', () => {
    expect(isFolded({ due: '2026-12-09', reveal_days: 7 }, today)).toBe(false)
    expect(isFolded({ due: '2026-12-10', reveal_days: 7 }, today)).toBe(true)
  })

  it('没设阈值 / 没有到期日一律显示', () => {
    expect(isFolded({ due: '2027-06-01', reveal_days: null }, today)).toBe(false)
    expect(isFolded({ due: null, reveal_days: 3 }, today)).toBe(false)
  })

  it('逾期和当天永远显示（负数、0 都小于等于任何阈值）', () => {
    expect(isFolded({ due: '2026-11-01', reveal_days: 0 }, today)).toBe(false)
    expect(isFolded({ due: '2026-12-02', reveal_days: 0 }, today)).toBe(false)
  })
})

describe('splitTasks', () => {
  const today = '2026-12-02'

  function make(id: string, due: string | null, reveal_days: number | null): TaskRow {
    return {
      id,
      title: id,
      project_id: 'p',
      due,
      priority: 0,
      status: 0,
      tags: [],
      is_all_day: false,
      parent_id: null,
      reveal_days,
      sort_order: null,
    }
  }

  it('勾选的和没到时间的分属两个折叠栏', () => {
    const rows = [
      make('today', '2026-12-02', null),
      make('far', '2026-12-20', 7),
      make('done', '2026-12-03', null),
    ]
    const done = new Set(['done'])
    const split = splitTasks(rows, today, (id) => done.has(id))

    expect(split.visible.map((t) => t.id)).toEqual(['today'])
    expect(split.pending.map((t) => t.id)).toEqual(['far'])
    expect(split.done.map((t) => t.id)).toEqual(['done'])
  })

  it('两个折叠栏各自保持原顺序，互不串栏', () => {
    const rows = [
      make('a-done', null, null),
      make('b-far', '2027-01-01', 0),
      make('c-done', '2026-12-05', null),
      make('d-far', '2026-12-31', 0),
    ]
    const done = new Set(['a-done', 'c-done'])
    const split = splitTasks(rows, today, (id) => done.has(id))

    expect(split.pending.map((t) => t.id)).toEqual(['b-far', 'd-far'])
    expect(split.done.map((t) => t.id)).toEqual(['a-done', 'c-done'])
    expect(split.visible).toEqual([])
  })

  it('没勾也没到时间就正常显示', () => {
    const rows = [make('plain', '2026-12-04', 7), make('nodue', null, null)]
    const split = splitTasks(rows, today, () => false)

    expect(split.visible.map((t) => t.id)).toEqual(['plain', 'nodue'])
    expect(split.pending).toEqual([])
    expect(split.done).toEqual([])
  })
})

describe('parseRevealDays', () => {
  it('数字类型的输入也要能用（type=number 的 v-model 给的是 number）', () => {
    expect(parseRevealDays(7)).toBe(7)
    expect(parseRevealDays(0)).toBe(0)
    expect(parseRevealDays('14')).toBe(14)
    expect(parseRevealDays(' 3 ')).toBe(3)
  })

  it('空值 = 清除阈值', () => {
    expect(parseRevealDays('')).toBeNull()
    expect(parseRevealDays(null)).toBeNull()
    expect(parseRevealDays(undefined)).toBeNull()
    expect(parseRevealDays('   ')).toBeNull()
  })

  it('越界、小数、乱填一律非法', () => {
    expect(parseRevealDays(366)).toBe('invalid')
    expect(parseRevealDays(-1)).toBe('invalid')
    expect(parseRevealDays(1.5)).toBe('invalid')
    expect(parseRevealDays('abc')).toBe('invalid')
    expect(parseRevealDays('1e3')).toBe('invalid')
  })
})
