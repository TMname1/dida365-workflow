import { describe, expect, it } from 'vitest'

import { shortDate, todayIso } from '../http'

describe('http helpers', () => {
  it('把 ISO 日期转成月/日', () => {
    expect(shortDate('2026-12-05')).toBe('12/5')
    expect(shortDate('2026-01-31')).toBe('1/31')
  })

  it('todayIso 返回本地日期而不是 UTC 日期', () => {
    const iso = todayIso()
    expect(iso).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    const now = new Date()
    const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000)
    expect(iso).toBe(local.toISOString().slice(0, 10))
  })
})
