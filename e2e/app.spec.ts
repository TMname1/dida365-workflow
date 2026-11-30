import { expect, test } from '@playwright/test'

test('今日计划页可用（后端未启动时也不白屏）', async ({ page }) => {
  await page.goto('/')

  await expect(page.getByRole('heading', { name: '今日做什么' })).toBeVisible()
  await expect(page.getByText('今日计划', { exact: true })).toBeVisible()
  await expect(page.getByText('任务与估时', { exact: true })).toBeVisible()

  // 导航到任务页
  await page.getByRole('link', { name: '任务与估时' }).click()
  await expect(page.getByRole('heading', { name: '先填耗时，才排得动' })).toBeVisible()

  // 导航到设置页
  await page.getByRole('link', { name: '设置' }).click()
  await expect(page.getByRole('heading', { name: '连接与规则' })).toBeVisible()
})
