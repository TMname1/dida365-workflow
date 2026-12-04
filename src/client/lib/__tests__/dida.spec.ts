import { describe, expect, it } from 'vitest'

import { taskUrl } from '@/lib/dida'

describe('taskUrl', () => {
  it('拼出网页版「清单 + 任务」的深链接', () => {
    expect(taskUrl('64a1b2c3d4e5f6a7b8c9d0e1', 'ff00112233445566778899aa')).toBe(
      'https://dida365.com/webapp/#p/64a1b2c3d4e5f6a7b8c9d0e1/tasks/ff00112233445566778899aa',
    )
  })

  it('ID 里有特殊字符时做转义，避免链接被截断', () => {
    expect(taskUrl('a b', 'c#d')).toBe('https://dida365.com/webapp/#p/a%20b/tasks/c%23d')
  })
})
