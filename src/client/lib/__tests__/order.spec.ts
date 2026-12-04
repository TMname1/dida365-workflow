import { describe, expect, it } from 'vitest'

import { moveId } from '@/lib/order'

describe('moveId', () => {
  const ids = ['a', 'b', 'c', 'd']

  it('往后挪：插到目标行的后面', () => {
    expect(moveId(ids, 'a', 'c', true)).toEqual(['b', 'c', 'a', 'd'])
  })

  it('往前挪：插到目标行的前面', () => {
    expect(moveId(ids, 'd', 'b', false)).toEqual(['a', 'd', 'b', 'c'])
  })

  it('拖到末尾', () => {
    expect(moveId(ids, 'a', 'd', true)).toEqual(['b', 'c', 'd', 'a'])
  })

  it('拖到开头', () => {
    expect(moveId(ids, 'd', 'a', false)).toEqual(['d', 'a', 'b', 'c'])
  })

  it('原地不动时返回原数组（调用方靠引用相同判断"没变化"）', () => {
    expect(moveId(ids, 'b', 'a', true)).toBe(ids)
    expect(moveId(ids, 'b', 'c', false)).toBe(ids)
  })

  it('拖到自己身上不动', () => {
    expect(moveId(ids, 'b', 'b', true)).toBe(ids)
  })

  it('id 不在列表里时不动', () => {
    expect(moveId(ids, 'zzz', 'a', true)).toBe(ids)
    expect(moveId(ids, 'a', 'zzz', true)).toBe(ids)
  })

  it('只有一条时怎么拖都不动', () => {
    const one = ['a']
    expect(moveId(one, 'a', 'a', false)).toBe(one)
  })
})
