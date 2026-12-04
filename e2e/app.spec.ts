import { expect, test } from '@playwright/test'

/**
 * 冒烟：页面壳能不能正常渲染。
 *
 * 加了登录守卫之后，未登录访问 / 一定被 router.beforeEach 踢到 /login
 * （见 src/client/router/index.ts），所以这里断言的是登录页。
 * 这恰好也是"后端没起时也不白屏"的场景：auth.check() 里的 /api/me 失败会
 * 兜成未登录（见 src/client/stores/auth.ts），页面照常出卡片，而不是白屏。
 */
test('未登录访问 / 落到登录页（后端未启动也不白屏）', async ({ page }) => {
  await page.goto('/')

  // 守卫把 / 重定向到 /login，并把原地址记在 query 里
  await expect(page).toHaveURL(/\/login\?redirect=/)
  await expect(page.getByRole('heading', { name: '待办事项' })).toBeVisible()

  // 登录卡片该有的都在：两个输入框 + 提交按钮
  await expect(page.getByLabel('用户名')).toBeVisible()
  await expect(page.getByLabel('密码')).toBeVisible()
  await expect(page.getByRole('button', { name: '登录' })).toBeVisible()

  // meta.layout === 'bare' → 不渲染侧栏，三个入口一个都不该出现
  await expect(page.getByRole('link', { name: '待办', exact: true })).toHaveCount(0)
  await expect(page.getByRole('link', { name: '时间记录' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: '设置' })).toHaveCount(0)
})
